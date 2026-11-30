//! `xsa build --pfp`: fresh construction, orchestrated natively in this process.
//! Rows flow through bounded Unix pipes; the only bytes following the rows are
//! the two metadata members. The stages are the bundled binaries; nothing in
//! this path is interpreted (no Python orchestrator, no script in the bundle).
use crate::{ctx, die, docstarts};
use std::ffi::OsString;
use std::fs::{self, File};
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::os::fd::{FromRawFd, OwnedFd};
use std::os::unix::ffi::OsStrExt;
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdout, Command as Process, Stdio};
use std::sync::atomic::{AtomicI32, Ordering};
use std::sync::mpsc;
use std::time::Instant;
use sha2::{Digest, Sha256};

pub const USAGE: &str = "xsa build --pfp RAW --docs-map DIR -o INDEX [-T TMPDIR] [-j THREADS] [-m SORT_MEMORY] [-K BANDS]";

const HELP: &str = "\
usage: xsa build --pfp [-h] [--input RAW] --docs-map DIR -o INDEX [-T DIR] [-j N]
                       [-m SIZE] [-K N] [-v] [RAW]

Build a document-aware v10 suffix index by prefix-free parsing.

positional arguments:
  RAW                   raw corpus

options:
  -h, --help            show this help message and exit
  --pfp                 selects this route (already in the command)
  --input RAW           raw corpus instead of positional RAW
  --docs-map DIR        XSEP map of the corpus (or of the same stream before
                        prefix truncation)
  -o, --output INDEX    new index; never overwrites
  -T, --tmpdir, --scratch DIR
                        scratch parent (default: TMPDIR or output directory)
  -j, --threads N       sort workers (default: up to 4)
  -m, --sort-memory SIZE
                        sort array budget, not total RSS (default: max(256M, 2 x
                        corpus bytes))
  -K, --bands N         band-parallel emission: the row stream is split into N
                        contiguous groups, each written beside its own context
                        worker and assembled into the one container (default: 1,
                        the single chain)
  -v, --verbose         print stage diagnostics and phase times to stderr
";

/// m11's sampled-SA stride exponent: the build configuration for the locate
/// anchors, one anchor per `2^k` run tails. Every content-path operation
/// (`sample`, `read`, `matches`) LF-walks from the nearest anchor, so this
/// exponent sets its per-position cost. 6 = 1/64 is the operator-approved
/// default (docs/sa_sample_density.md): it costs 6 % of the index and cuts the
/// mean walk per locate from ~512 runs to ~32. `XSA_SA_STRIDE` overrides it for
/// the fixture builds that measure one density against another; the public CLI
/// has no knob, and each container declares the value it used in m11's header.
pub const SA_STRIDE_DEFAULT: u8 = 6;
pub const SA_STRIDE_MIN: u8 = 4;
pub const SA_STRIDE_MAX: u8 = 10;

/// MemAvailable from /proc/meminfo, in bytes (None if unreadable).
fn mem_available_bytes() -> Option<u64> {
    let t = fs::read_to_string("/proc/meminfo").ok()?;
    let line = t.lines().find(|l| l.starts_with("MemAvailable:"))?;
    let kb: u64 = line.split_whitespace().nth(1)?.parse().ok()?;
    Some(kb * 1024)
}

fn sa_stride() -> Result<u8, Fail> {
    let Some(text) = std::env::var_os("XSA_SA_STRIDE") else {
        return Ok(SA_STRIDE_DEFAULT);
    };
    let text = text.to_string_lossy().into_owned();
    match text.parse::<u8>() {
        Ok(k) if (SA_STRIDE_MIN..=SA_STRIDE_MAX).contains(&k) => Ok(k),
        _ => Err(Fail::Usage(format!(
            "XSA_SA_STRIDE must be a decimal exponent in {SA_STRIDE_MIN}..={SA_STRIDE_MAX} \
             (m11 samples one run tail in 2^k); got '{text}'"
        ))),
    }
}

/// A construction failure, kept distinct so the exit code and the wording stay
/// the ones the previous orchestrator produced.
enum Fail {
    Help,
    Usage(String), // command line: exit 2 after printing usage
    Run(String),   // runtime: `build --pfp: <message>`, exit 1
    Signal(i32),   // SIGINT/SIGTERM/SIGHUP: exit 128+signal
}
impl From<String> for Fail {
    fn from(m: String) -> Self {
        Fail::Run(m)
    }
}

// SIGINT/SIGTERM/SIGHUP record the signal and return: the blocking stage wait is
// interrupted (no SA_RESTART), the stage group is cancelled, the scratch
// directories drop, and the process exits 128+signal.
static TERM_SIGNAL: AtomicI32 = AtomicI32::new(0);

extern "C" fn on_terminate(sig: libc::c_int) {
    TERM_SIGNAL.store(sig, Ordering::SeqCst);
}

fn install_signal_handlers() {
    unsafe {
        for sig in [libc::SIGINT, libc::SIGTERM, libc::SIGHUP] {
            let mut action: libc::sigaction = std::mem::zeroed();
            action.sa_sigaction = on_terminate as *const () as usize;
            action.sa_flags = 0;
            libc::sigemptyset(&mut action.sa_mask);
            libc::sigaction(sig, &action, std::ptr::null_mut());
        }
    }
}

fn check_signal() -> Result<(), Fail> {
    match TERM_SIGNAL.load(Ordering::SeqCst) {
        0 => Ok(()),
        sig => Err(Fail::Signal(sig)),
    }
}

pub fn command(args: &[OsString]) -> ! {
    install_signal_handlers();
    match run(args) {
        Ok(()) => std::process::exit(0),
        Err(Fail::Help) => {
            println!("{HELP}");
            std::process::exit(0)
        }
        Err(Fail::Usage(msg)) => {
            eprintln!("usage: {USAGE}");
            eprintln!("xsa build --pfp: error: {msg}");
            std::process::exit(2)
        }
        Err(Fail::Run(msg)) => die(&format!("build --pfp: {msg}")),
        Err(Fail::Signal(sig)) => std::process::exit(128 + sig),
    }
}

struct Options {
    corpus: PathBuf,
    docs_map: PathBuf,
    output: PathBuf,
    tmpdir: Option<PathBuf>,
    threads: usize,
    sort_memory: Option<u64>,
    bands: usize,
    verbose: bool,
    no_resume: bool,
}

/// One stage's receipt in `scratch/checkpoint.journal`: the objects it read (by
/// sha256), the objects it wrote (by sha256 and size), and the parameters that
/// change those bytes. A GRANT is deliberately absent - `-m`, `-j` and the
/// derived budgets change the schedule, never the bytes - so a reissue with a
/// different grant adopts the same output instead of refusing the resume.
struct Receipt {
    name: String,
    inputs: Vec<(String, String)>,       // path, sha256
    outputs: Vec<(String, String, u64)>, // path, sha256, size
    params: Vec<(String, String)>,
}

/// The append-only resume journal of the `--pfp` route, in the tape route's own
/// vocabulary and on-disk contract ([RESUME.md](../../RESUME.md)): the filesystem
/// is the journal - a stage output that is present and hashes to its receipt is
/// adopted; anything else re-runs THAT stage. The journal records only what a
/// stage proved about its own bytes, never a prediction of what will fit.
struct Journal {
    at: PathBuf,
    receipt: Vec<Receipt>,
}

fn sha256_file(path: &Path) -> Result<String, Fail> {
    let mut file = File::open(path).map_err(|e| format!("{}: {e}", path.display()))?;
    let mut h = Sha256::new();
    let mut buf = vec![0u8; 1 << 20];
    loop {
        let got = file.read(&mut buf).map_err(|e| format!("{}: {e}", path.display()))?;
        if got == 0 {
            break;
        }
        h.update(&buf[..got]);
    }
    Ok(format!("{:x}", h.finalize()))
}

impl Receipt {
    /// Hash the stage's own outputs after it exited 0. A receipt is written from
    /// bytes that exist, never from a formula.
    fn build(name: &str, outputs: &[PathBuf], inputs: &[(PathBuf, String)], params: Vec<(String, String)>) -> Result<Receipt, Fail> {
        let mut out = Vec::new();
        for path in outputs {
            let size = file_len(path)?;
            out.push((path.to_string_lossy().into_owned(), sha256_file(path)?, size));
        }
        Ok(Receipt {
            name: name.to_string(),
            inputs: inputs.iter().map(|(p, s)| (p.to_string_lossy().into_owned(), s.clone())).collect(),
            outputs: out,
            params,
        })
    }
    fn line(&self) -> String {
        let list = |v: Vec<String>| v.join(";");
        format!(
            "PFP_STAGE\t{}\t{}\t{}\t{}",
            self.name,
            list(self.params.iter().map(|(k, v)| format!("{k}={v}")).collect()),
            list(self.inputs.iter().map(|(p, s)| format!("{s}|{p}")).collect()),
            list(self.outputs.iter().map(|(p, s, z)| format!("{s}|{z}|{p}")).collect())
        )
    }
    fn parse(text: &str) -> Option<Receipt> {
        let f: Vec<&str> = text.split('\t').collect();
        if f.len() != 5 || f[0] != "PFP_STAGE" {
            return None;
        }
        let pair = |e: &str| e.split_once('=').map(|(k, v)| (k.to_string(), v.to_string()));
        let mut inputs = Vec::new();
        for e in f[3].split(';').filter(|e| !e.is_empty()) {
            let mut z = e.splitn(3, '|');
            inputs.push((z.next()?.to_string(), z.next()?.to_string()));
            let _ = z.next();
        }
        let mut outputs = Vec::new();
        for e in f[4].split(';').filter(|e| !e.is_empty()) {
            let mut z = e.splitn(3, '|');
            let sha = z.next()?.to_string();
            let size = z.next()?.parse::<u64>().ok()?;
            outputs.push((z.next()?.to_string(), sha, size));
        }
        Some(Receipt {
            name: f[1].to_string(),
            params: f[2].split(';').filter(|e| !e.is_empty()).filter_map(pair).collect(),
            inputs,
            outputs,
        })
    }
}

impl Journal {
    /// Open (or start) the journal. `--no-resume` discards the previous scratch
    /// wholesale, exactly as the tape route's `--no-resume` does.
    fn open(at: &Path, fresh: bool) -> Result<Journal, Fail> {
        let mut receipt = Vec::new();
        if !fresh {
            match fs::read_to_string(at) {
                Ok(text) => receipt.extend(text.lines().filter_map(Receipt::parse)),
                Err(e) if e.kind() == io::ErrorKind::NotFound => {}
                Err(e) => return Err(Fail::Run(format!("{}: {e}", at.display()))),
            }
        }
        Ok(Journal { at: at.to_path_buf(), receipt })
    }
    fn append(&mut self, r: Receipt) -> Result<(), Fail> {
        // One line per stage, published and fsynced before the next stage consumes
        // its output: a torn tail is never read as a receipt by `Receipt::parse`.
        let line = r.line();
        let mut f = fs::OpenOptions::new().create(true).append(true).open(&self.at).map_err(|e| format!("{}: {e}", self.at.display()))?;
        f.write_all(format!("{line}\n").as_bytes()).map_err(|e| format!("{}: {e}", self.at.display()))?;
        f.sync_data().map_err(|e| format!("{}: {e}", self.at.display()))?;
        self.receipt.push(r);
        Ok(())
    }
    /// Adopt a recorded stage only when every recorded input still hashes the same
    /// and every recorded output is on disk at its recorded size and sha. Anything
    /// else re-runs that stage alone, and the line names the object that proved the
    /// difference (`RESUME_REUSE_REFUSED`) instead of silently reusing stale bytes.
    fn adopt(&self, name: &str, current: &[(PathBuf, String)], params: &[(&str, String)], phases: &mut Phases) -> bool {
        let Some(r) = self.receipt.iter().rev().find(|r| r.name == name) else {
            phases.note(&format!("RESUME_RERUN stage={name} reason=no_receipt"));
            return false;
        };
        for (path, sha) in &r.inputs {
            match current.iter().find(|(p, _)| p.to_string_lossy() == path.as_str()) {
                None => {
                    phases.note(&format!("RESUME_REUSE_REFUSED stage={name} field=input_absent path={path}"));
                    return false;
                }
                Some((_, now)) if now != sha => {
                    phases.note(&format!("RESUME_REUSE_REFUSED stage={name} field=input_sha256 path={path} stored={sha} current={now}"));
                    return false;
                }
                Some(_) => {}
            }
        }
        for (path, sha, size) in &r.outputs {
            let p = Path::new(path);
            match fs::metadata(p) {
                Err(_) => {
                    phases.note(&format!("RESUME_REUSE_REFUSED stage={name} field=output_missing path={path}"));
                    return false;
                }
                Ok(m) if m.is_file() && m.len() == *size => {}
                Ok(m) => {
                    phases.note(&format!("RESUME_REUSE_REFUSED stage={name} field=output_size path={path} stored={size} current={}", m.len()));
                    return false;
                }
            }
            match sha256_file(p) {
                Ok(now) if now == *sha => {}
                Ok(now) => {
                    phases.note(&format!("RESUME_REUSE_REFUSED stage={name} field=output_sha256 path={path} stored={sha} current={now}"));
                    return false;
                }
                Err(_) => {
                    phases.note(&format!("RESUME_REUSE_REFUSED stage={name} field=output_unreadable path={path}"));
                    return false;
                }
            }
        }
        for (k, now) in params {
            match r.params.iter().find(|(pk, _)| pk == k) {
                Some((_, stored)) if stored != now => {
                    phases.note(&format!("RESUME_REUSE_REFUSED stage={name} field={k} stored={stored} current={now}"));
                    return false;
                }
                Some(_) => {}
                None => {
                    phases.note(&format!("RESUME_REUSE_REFUSED stage={name} field={k}_unrecorded"));
                    return false;
                }
            }
        }
        phases.note(&format!("RESUME_ADOPT stage={name} outputs={} bytes={}", r.outputs.len(), r.outputs.iter().map(|o| o.2).sum::<u64>()));
        true
    }
}

/// CPUs this process may run on, the quantity `-j` defaults from and is capped by.
fn affinity() -> usize {
    unsafe {
        let mut set: libc::cpu_set_t = std::mem::zeroed();
        if libc::sched_getaffinity(0, std::mem::size_of::<libc::cpu_set_t>(), &mut set) == 0 {
            let count = libc::CPU_COUNT_S(std::mem::size_of::<libc::cpu_set_t>(), &set);
            if count > 0 {
                return count as usize;
            }
        }
    }
    1
}

/// `1K`..`1T` are binary; the value is a sort-array budget, never a file offset.
fn byte_size(value: &str) -> Result<u64, String> {
    let bad = || "expected bytes or a K/M/G/T/P binary suffix".to_string();
    let upper = value.to_ascii_uppercase();
    let (digits, shift) = match upper.strip_suffix(|c: char| "KMGTP".contains(c)) {
        Some(rest) => {
            let suffix = upper.as_bytes()[rest.len()] as char;
            (rest, 10 * (" KMGTP".find(suffix).unwrap() as u32))
        }
        None => (upper.as_str(), 0),
    };
    if digits.is_empty() || digits.starts_with('0') || !digits.bytes().all(|b| b.is_ascii_digit()) {
        return Err(bad());
    }
    let n = digits.parse::<u128>().map_err(|_| bad())? << shift;
    if n >= 1 << 63 {
        return Err("size exceeds 64-bit file offsets".into());
    }
    Ok(n as u64)
}

fn parse(args: &[OsString]) -> Result<Options, Fail> {
    let usage = |m: String| Fail::Usage(m);
    let mut pfp = false;
    let mut corpus: Option<PathBuf> = None;
    let mut input: Option<PathBuf> = None;
    let mut docs_map = None;
    let mut output = None;
    let mut tmpdir = None;
    let mut threads = None;
    let mut sort_memory = None;
    let mut bands = 1usize;
    let mut verbose = false;
    let mut i = 0;
    while i < args.len() {
        let arg = &args[i];
        // A non-UTF-8 argument can only be a path value, never a flag.
        let text = arg.to_str().unwrap_or("");
        if !text.starts_with('-') || text == "-" {
            if corpus.replace(PathBuf::from(arg)).is_some() {
                return Err(usage(format!("unrecognized arguments: {text}")));
            }
            if input.is_some() {
                return Err(usage("argument RAW: not allowed with argument --input".into()));
            }
            i += 1;
            continue;
        }
        let (name, inline) = if let Some(rest) = text.strip_prefix("--") {
            match rest.split_once('=') {
                Some((n, v)) => (format!("--{n}"), Some(OsString::from(v))),
                None => (text.to_string(), None),
            }
        } else if text.len() > 2 {
            (text[..2].to_string(), Some(OsString::from(&text[2..])))
        } else {
            (text.to_string(), None)
        };
        let mut value = |flag: &str| -> Result<OsString, Fail> {
            if let Some(v) = inline.clone() {
                return Ok(v);
            }
            i += 1;
            args.get(i).cloned().ok_or_else(|| usage(format!("argument {flag}: expected one argument")))
        };
        match name.as_str() {
            "-h" | "--help" => return Err(Fail::Help),
            "--pfp" => pfp = true,
            "--input" => {
                let v = value("--input")?;
                if corpus.is_some() {
                    return Err(usage("argument --input: not allowed with argument RAW".into()));
                }
                input = Some(PathBuf::from(v));
            }
            "--docs-map" => docs_map = Some(PathBuf::from(value("--docs-map")?)),
            "-o" | "--output" => output = Some(PathBuf::from(value("-o/--output")?)),
            "-T" | "--tmpdir" | "--scratch" => tmpdir = Some(PathBuf::from(value(&name)?)),
            "-j" | "--threads" => {
                let v = value(&name)?;
                let v = v.to_string_lossy();
                let n = v.trim().parse::<i64>().map_err(|_| usage(format!("argument -j/--threads: invalid int value: '{v}'")))?;
                threads = Some(n);
            }
            "-m" | "--sort-memory" => {
                let v = value(&name)?;
                let v = v.to_string_lossy();
                sort_memory = Some(byte_size(&v).map_err(|m| usage(format!("argument -m/--sort-memory: {m}")))?);
            }
            "-K" | "--bands" => {
                let v = value(&name)?;
                let v = v.to_string_lossy();
                let n = v.trim().parse::<i64>().map_err(|_| usage(format!("argument -K/--bands: invalid int value: '{v}'")))?;
                if !(1..=64).contains(&n) {
                    return Err(usage(format!("argument -K/--bands: {n} is not 1..64 bands")));
                }
                bands = n as usize;
            }
            "-v" | "--verbose" => verbose = true,
            _ => return Err(usage(format!("unrecognized arguments: {text}"))),
        }
        i += 1;
    }
    let mut missing: Vec<&str> = Vec::new();
    if !pfp {
        missing.push("--pfp");
    }
    if docs_map.is_none() {
        missing.push("--docs-map");
    }
    if output.is_none() {
        missing.push("-o/--output");
    }
    if !missing.is_empty() {
        return Err(usage(format!("the following arguments are required: {}", missing.join(", "))));
    }
    let corpus = match (input, corpus) {
        (Some(i), _) => i,
        (None, Some(c)) => c,
        (None, None) => return Err(usage("one of the arguments RAW --input is required".into())),
    };
    let cpus = affinity();
    let threads = match threads {
        Some(n) if n >= 1 && n <= (64usize.min(cpus)) as i64 => n as usize,
        Some(_) => return Err(usage("thread count exceeds available CPUs or the 64-worker limit".into())),
        None => 4.min(cpus),
    };
    Ok(Options {
        corpus,
        docs_map: docs_map.unwrap(),
        output: output.unwrap(),
        tmpdir,
        threads,
        no_resume: false,
        sort_memory,
        bands,
        verbose,
    })
}
/// Where the stages write: the terminal stage's stdout and every stage's stderr
/// go to the parent's stderr with `-v`, otherwise to one unlinked-by-cleanup log
/// whose tail is forwarded when a stage fails.
enum Log {
    Inherit,
    File(File),
}

fn dup_stderr() -> Result<Stdio, Fail> {
    let fd = unsafe { libc::dup(libc::STDERR_FILENO) };
    if fd < 0 {
        return Err(Fail::Run(format!("duplicate stderr: {}", io::Error::last_os_error())));
    }
    Ok(Stdio::from(unsafe { OwnedFd::from_raw_fd(fd) }))
}

impl Log {
    fn stderr(&self) -> Result<Stdio, Fail> {
        match self {
            Log::Inherit => Ok(Stdio::inherit()),
            Log::File(f) => Ok(Stdio::from(f.try_clone().map_err(|e| format!("duplicate log: {e}"))?)),
        }
    }
    // The last stage's stdout goes where its stderr goes, so a verbose run keeps
    // the stage output on stderr and a silent run leaves stdout untouched.
    fn stdout(&self) -> Result<Stdio, Fail> {
        match self {
            Log::Inherit => dup_stderr(),
            Log::File(f) => Ok(Stdio::from(f.try_clone().map_err(|e| format!("duplicate log: {e}"))?)),
        }
    }
}

fn exit_code(status: libc::c_int) -> i32 {
    if libc::WIFEXITED(status) {
        libc::WEXITSTATUS(status)
    } else if libc::WIFSIGNALED(status) {
        -libc::WTERMSIG(status)
    } else {
        -1
    }
}

/// Pipe bounded kernel buffers only: each stage's stdout is handed to the next
/// stage as stdin, so the parent holds no upstream read end and a failing
/// downstream stage reaches its writer as EPIPE. Any failed stage cancels peers.
fn pipeline(commands: &[Vec<OsString>], log: &Log) -> Result<(), Fail> {
    let mut children: Vec<Option<Child>> = commands.iter().map(|_| None).collect();
    let mut previous: Option<ChildStdout> = None;
    let mut result = spawn_stages(commands, log, &mut children, &mut previous);
    if result.is_ok() {
        result = wait_stages(commands, &mut children);
    }
    drop(previous);
    for slot in children.iter_mut() {
        if let Some(mut child) = slot.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
    result
}

fn spawn_stages(
    commands: &[Vec<OsString>],
    log: &Log,
    children: &mut [Option<Child>],
    previous: &mut Option<ChildStdout>,
) -> Result<(), Fail> {
    for (i, argv) in commands.iter().enumerate() {
        let mut c = Process::new(&argv[0]);
        c.args(&argv[1..]);
        match previous.take() {
            Some(out) => c.stdin(Stdio::from(out)),
            None => c.stdin(Stdio::null()),
        };
        if i + 1 < commands.len() {
            c.stdout(Stdio::piped());
        } else {
            c.stdout(log.stdout()?);
        }
        c.stderr(log.stderr()?);
        let mut child = c.spawn().map_err(|e| Fail::Run(format!("{}: {e}", argv[0].to_string_lossy())))?;
        if i + 1 < commands.len() {
            *previous = child.stdout.take();
        }
        children[i] = Some(child);
    }
    Ok(())
}

fn wait_stages(commands: &[Vec<OsString>], children: &mut [Option<Child>]) -> Result<(), Fail> {
    loop {
        check_signal()?;
        if children.iter().all(|c| c.is_none()) {
            return Ok(());
        }
        let mut status: libc::c_int = 0;
        let pid = unsafe { libc::waitpid(-1, &mut status, 0) };
        if pid < 0 {
            let e = io::Error::last_os_error();
            if e.kind() == io::ErrorKind::Interrupted {
                continue; // check_signal at the top of the loop
            }
            return Err(Fail::Run(format!("wait for stages: {e}")));
        }
        let index = children.iter().position(|c| c.as_ref().is_some_and(|c| c.id() as libc::pid_t == pid));
        let Some(index) = index else { continue };
        children[index] = None;
        let code = exit_code(status);
        if code != 0 {
            // Same shape as before: the stage binary's name and its first argument.
            let name = Path::new(&commands[index][0]).file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
            let arg = commands[index].get(1).map(|a| a.to_string_lossy().into_owned()).unwrap_or_default();
            return Err(Fail::Run(format!("{name} {arg} exited {code}")));
        }
    }
}

/// Phase driver: times each stage group, journals the phase lines, and forwards
/// the tail of the stage log when a group fails without `-v`.
struct Phases {
    verbose: bool,
    log: Log,
    errors: Option<File>,
}

impl Phases {
    fn note(&self, message: &str) {
        if self.verbose {
            eprintln!("{message}");
        }
    }
    fn run(&mut self, name: &str, commands: &[Vec<OsString>]) -> Result<(), Fail> {
        check_signal()?;
        let start = Instant::now();
        if let Err(fail) = pipeline(commands, &self.log) {
            self.report_failure(&fail);
            return Err(fail);
        }
        let elapsed = start.elapsed().as_secs_f64();
        self.note(&format!("build --pfp: {name} {elapsed:.3}s"));
        Ok(())
    }
    fn report_failure(&mut self, fail: &Fail) {
        if let (Some(errors), Fail::Run(_)) = (self.errors.as_mut(), fail) {
            let _ = forward_log_tail(errors);
        }
    }
    /// A stage group whose members run beside each other: every `ready` stage is
    /// started at once, and the `chain` stages one at a time, each as its
    /// predecessor is reaped. Each member's own wall is reported when it ends;
    /// any failed member cancels the rest. Returns the `Sink::Tail` bytes in
    /// stage order (ready first, then chain).
    fn concurrent(&mut self, ready: &[Stage], chain: &[Stage]) -> Result<Vec<Vec<u8>>, Fail> {
        check_signal()?;
        let start = Instant::now();
        let stages: Vec<&Stage> = ready.iter().chain(chain.iter()).collect();
        let mut children: Vec<Option<Child>> = (0..stages.len()).map(|_| None).collect();
        let (tx, rx) = mpsc::channel();
        let mut failure: Option<Fail> = None;
        let mut next = 0usize; // chain members started so far
        for i in 0..stages.len().min(ready.len() + usize::from(!chain.is_empty())) {
            match spawn_stage(stages[i], &self.log, &tx, i) {
                Ok(child) => children[i] = Some(child),
                Err(fail) => {
                    failure = Some(fail);
                    break;
                }
            }
            if i >= ready.len() {
                next = 1;
            }
        }
        while failure.is_none() && children.iter().any(|c| c.is_some()) {
            let mut status: libc::c_int = 0;
            let pid = unsafe { libc::waitpid(-1, &mut status, 0) };
            if pid < 0 {
                let e = io::Error::last_os_error();
                if e.kind() == io::ErrorKind::Interrupted {
                    if let Err(fail) = check_signal() {
                        failure = Some(fail);
                    }
                    continue;
                }
                failure = Some(Fail::Run(format!("wait for stages: {e}")));
                break;
            }
            let Some(index) = children.iter().position(|c| c.as_ref().is_some_and(|c| c.id() as libc::pid_t == pid)) else { continue };
            children[index] = None;
            let wall = start.elapsed().as_secs_f64();
            let code = exit_code(status);
            if code != 0 {
                // Same shape as a pipeline stage's failure.
                let name = Path::new(&stages[index].argv[0]).file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
                let arg = stages[index].argv.get(1).map(|a| a.to_string_lossy().into_owned()).unwrap_or_default();
                self.note(&format!("build --pfp: {} exited {code} after {wall:.3}s", stages[index].label));
                failure = Some(Fail::Run(format!("{name} {arg} exited {code}")));
                break;
            }
            self.note(&format!("build --pfp: {} {wall:.3}s", stages[index].label));
            if index >= ready.len() && next < chain.len() {
                let i = ready.len() + next;
                next += 1;
                match spawn_stage(stages[i], &self.log, &tx, i) {
                    Ok(child) => children[i] = Some(child),
                    Err(fail) => failure = Some(fail),
                }
            }
        }
        for slot in children.iter_mut() {
            if let Some(mut child) = slot.take() {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
        drop(tx);
        let mut tails: Vec<Vec<u8>> = (0..stages.len()).map(|_| Vec::new()).collect();
        for (index, result) in rx {
            match result {
                Ok(bytes) => tails[index] = bytes,
                Err(e) if failure.is_none() => {
                    failure = Some(Fail::Run(format!("{}: {e}", stages[index].label)));
                }
                Err(_) => {}
            }
        }
        match failure {
            None => Ok(tails),
            Some(fail) => {
                self.report_failure(&fail);
                Err(fail)
            }
        }
    }
}

fn forward_log_tail(errors: &mut File) -> io::Result<()> {
    let end = errors.stream_position()?;
    errors.seek(SeekFrom::Start(end.saturating_sub(4096)))?;
    let mut tail = Vec::new();
    errors.read_to_end(&mut tail)?;
    let mut stderr = io::stderr().lock();
    stderr.write_all(&tail)?;
    stderr.flush()
}

// ------------------------------------------------------- band-parallel emission

/// One member of a stage group that runs beside its siblings. Both a band's
/// group writer and its context worker take the band's ROW FILE on stdin; the
/// context worker echoes those rows before its trailer, so its stdout is drained
/// here (`echo` = 12 bytes per row) and only the trailer is kept.
struct Stage {
    label: String,
    argv: Vec<OsString>,
    rows: PathBuf,
    echo: u64,
    stdout: Sink,
    env: Vec<(&'static str, OsString)>,
}

enum Sink {
    Log,  // the stage log, or the parent's stderr with -v (the writer's choice)
    Tail, // piped, drained, and kept as the stage's trailer bytes
}

fn spawn_stage(s: &Stage, log: &Log, tx: &mpsc::Sender<(usize, io::Result<Vec<u8>>)>, index: usize) -> Result<Child, Fail> {
    let mut c = Process::new(&s.argv[0]);
    c.args(&s.argv[1..]);
    let input = File::open(&s.rows).map_err(|e| Fail::Run(format!("{}: {e}", s.rows.display())))?;
    c.stdin(Stdio::from(input));
    match s.stdout {
        Sink::Log => c.stdout(log.stdout()?),
        Sink::Tail => c.stdout(Stdio::piped()),
    };
    for (key, value) in &s.env {
        c.env(key, value);
    }
    c.stderr(log.stderr()?);
    let mut child = c.spawn().map_err(|e| Fail::Run(format!("{}: {e}", s.argv[0].to_string_lossy())))?;
    if let Sink::Tail = s.stdout {
        let mut out = child.stdout.take().expect("piped stage stdout");
        let echo = s.echo;
        let tx = tx.clone();
        std::thread::spawn(move || {
            let mut discard = vec![0u8; 1 << 20];
            let mut left = echo;
            let mut tail = Vec::new();
            let result = (|| -> io::Result<()> {
                while left > 0 {
                    let take = left.min(discard.len() as u64) as usize;
                    out.read_exact(&mut discard[..take])?;
                    left -= take as u64;
                }
                out.read_to_end(&mut tail)?;
                Ok(())
            })();
            let _ = tx.send((index, result.map(|()| tail)));
        });
    }
    Ok(child)
}

fn tool(tools: &Path, name: &str) -> OsString {
    tools.join(name).into_os_string()
}

fn path_arg(path: &Path) -> OsString {
    path.as_os_str().to_owned()
}

fn file_len(path: &Path) -> Result<u64, Fail> {
    Ok(fs::metadata(path).map_err(|e| format!("{}: {e}", path.display()))?.len())
}

/// One seam: P (LE u64 IDs) -> one-based inverse(P), END rank zero.
///
/// `free` excludes *all* live ancestor columns. The child directory lives until
/// the lift is over: references point into P, never into copied text.
#[allow(clippy::too_many_arguments)]
fn rank_tape(
    phases: &mut Phases,
    tools: &Path,
    tape: &Path,
    alphabet: u64,
    inverse: &Path,
    workers: &str,
    memory: u64,
    free: u64,
    level: u32,
) -> Result<(), Fail> {
    let size = file_len(tape)?;
    let n = size / 8;
    if alphabet == 0 || alphabet > n || size != 8 * n {
        return Err(Fail::Run("invalid lexical ID tape".into()));
    }
    if size > free {
        return Err(Fail::Run(format!("P{level} inverse needs {size} bytes, {free} free")));
    }
    let ranker = tools.join("stream_rank");
    let plan = Process::new(&ranker)
        .arg("plan")
        .arg(n.to_string())
        .arg(workers)
        .output()
        .map_err(|e| Fail::Run(format!("{} plan: {e}", ranker.display())))?;
    let required = match parse_plan(&plan.stdout) {
        Some(bound) if plan.status.success() => bound,
        _ => {
            let tail = &plan.stderr[plan.stderr.len().saturating_sub(512)..];
            return Err(Fail::Run(format!("invalid P{level} kernel plan: {:?}", String::from_utf8_lossy(tail))));
        }
    };
    let kernel_fits = required <= memory;

    // No repeated first symbol means no repeated block, and tiny tapes are
    // cheaper as leaves. Otherwise measure the ACTUAL next dictionary. A
    // shorter Q alone is not a work saving: count owned offsets as well.
    if n >= 16 && (!kernel_fits || alphabet < n) {
        let child = tempfile::Builder::new()
            .prefix("level-")
            .tempdir_in(inverse.parent().unwrap_or_else(|| Path::new(".")))
            .map_err(|e| format!("create parse level: {e}"))?;
        let dir = child.path();
        let q = dir.join("parse.u64");
        let qi = dir.join("inverse");
        phases.run(
            &format!("parse P{level}"),
            &[vec![
                tool(tools, "pfp_parse"),
                "ids".into(),
                path_arg(tape),
                path_arg(dir),
                workers.into(),
                memory.to_string().into(),
                free.to_string().into(),
            ]],
        )?;
        let census = fs::read(dir.join("census")).map_err(|e| format!("census: {e}"))?;
        if census.len() != 40 {
            return Err(Fail::Run("bad recursive parse census".into()));
        }
        let word = |i: usize| u64::from_le_bytes(census[8 * i..8 * i + 8].try_into().unwrap());
        let (lower, m, k, owned) = (word(0), word(1), word(2), word(3));
        let child_bytes = 8 * m + 24 * k + 40;
        if !(lower == n
            && 0 < k
            && k <= m
            && m <= n
            && k <= owned
            && owned <= n
            && file_len(&q)? == 8 * m
            && file_len(&dir.join("phrases.ref"))? == 24 * k)
        {
            return Err(Fail::Run("bad recursive parse census".into()));
        }
        let lift_bytes = child_bytes + 8 * m + size + 16 * owned;
        let use_lift = m >= 2 && 2 * m <= n && (!kernel_fits || owned + m < n) && lift_bytes <= free;
        phases.note(&format!(
            "PFP_CENSUS level={level} lower={n} upper={m} words={k} owned={owned} \
             direct_bytes={required} lift_scratch={lift_bytes} free={free} descend={}",
            u8::from(use_lift)
        ));
        if use_lift {
            rank_tape(phases, tools, &q, k, &qi, workers, memory, free - child_bytes, level + 1)?;
            phases.run(
                &format!("lift P{}->P{level}", level + 1),
                &[vec![
                    tool(tools, "pfp_lift"),
                    path_arg(tape),
                    path_arg(dir),
                    path_arg(inverse),
                    workers.into(),
                    memory.to_string().into(),
                    (free - child_bytes - 8 * m).to_string().into(),
                ]],
            )?;
            return Ok(());
        }
        if !kernel_fits {
            return Err(Fail::Run(format!(
                "P{level} direct rank needs {required} array bytes; next census {n}->{m}, \
                 lift needs {lift_bytes} scratch bytes ({free} free)"
            )));
        }
        // Unselected trial retired BEFORE allocating the direct inverse.
    }
    if !kernel_fits {
        return Err(Fail::Run(format!("P{level} direct rank needs {required} array bytes, grant {memory}")));
    }
    phases.note(&format!("PFP_LEAF level={level} symbols={n} alphabet={alphabet} array_bound={required}"));
    phases.run(
        &format!("rank P{level}"),
        &[vec![
            ranker.into_os_string(),
            "inverse".into(),
            path_arg(tape),
            path_arg(inverse),
            workers.into(),
            memory.to_string().into(),
        ]],
    )
}

/// `stream_rank plan` prints exactly one decimal line and nothing else.
fn parse_plan(stdout: &[u8]) -> Option<u64> {
    let digits = stdout.strip_suffix(b"\n")?.strip_prefix(b"parse64_array_bound=")?;
    if digits.is_empty() || !digits.iter().all(|b| b.is_ascii_digit()) {
        return None;
    }
    std::str::from_utf8(digits).ok()?.parse().ok()
}

fn fsync_dir(dir: &Path) -> Result<(), Fail> {
    let name = std::ffi::CString::new(dir.as_os_str().as_bytes()).map_err(|e| format!("{}: {e}", dir.display()))?;
    let fd = unsafe { libc::open(name.as_ptr(), libc::O_RDONLY | libc::O_DIRECTORY) };
    if fd < 0 {
        return Err(Fail::Run(format!("open {}: {}", dir.display(), io::Error::last_os_error())));
    }
    let rc = unsafe { libc::fsync(fd) };
    unsafe { libc::close(fd) };
    if rc != 0 {
        return Err(Fail::Run(format!("fsync {}: {}", dir.display(), io::Error::last_os_error())));
    }
    Ok(())
}

/// One band of the split: the rows it owns, the global index of the run containing
/// its first row, and whether that run starts there (`fresh`) or continues the run
/// the band before it left open.
#[derive(Clone, Copy)]
struct Band {
    first_row: u64,
    rows: u64,
    fresh: bool,
}

/// The bands `pfp_rows --band-sinks` wrote, in rank order. The producer decides the
/// cut; this only checks that what it wrote is a contiguous cover of the corpus in
/// the number of bands that was asked for.
fn band_split(manifest: &Path, bands: usize) -> Result<Vec<Band>, Fail> {
    let text = fs::read_to_string(manifest).map_err(|e| format!("{}: {e}", manifest.display()))?;
    let bad = |what: String| Fail::Run(format!("{}: {what}", manifest.display()));
    let groups = text.find("\"groups\":").ok_or_else(|| bad("no band list".into()))?;
    let number = |object: &str, key: &str| -> Option<u64> {
        let key = format!("\"{key}\":");
        let from = object.find(&key)? + key.len();
        object[from..].chars().take_while(|c| c.is_ascii_digit()).collect::<String>().parse().ok()
    };
    let total = number(&text, "rows").unwrap_or(0);
    let mut split = Vec::new();
    for object in text[groups..].split('{').skip(1) {
        let first_row = number(object, "first_row").ok_or_else(|| bad("group without first_row".into()))?;
        let rows = number(object, "rows").ok_or_else(|| bad("group without rows".into()))?;
        let fresh = match object.find("\"fresh\":") {
            Some(at) => match &object[at + 8..] {
                rest if rest.starts_with("true") => true,
                rest if rest.starts_with("false") => false,
                _ => return Err(bad("group with a non-boolean fresh".into())),
            },
            None => return Err(bad("group without fresh".into())),
        };
        split.push(Band { first_row, rows, fresh });
    }
    if split.len() != bands {
        return Err(bad(format!(
            "the row producer split the stream into {} band(s) over {total} rows, but --bands {bands} asks for \
             {bands}: this stream is too small to split on the {M1_BLOCK}-run m1 block grid, so the groups could \
             not concatenate",
            split.len()
        )));
    }
    let mut covered = 0u64;
    for (band, b) in split.iter().enumerate() {
        if b.rows == 0 {
            return Err(bad(format!("band {band} is empty ({total} rows split into {bands} bands)")));
        }
        if b.first_row != covered {
            return Err(bad(format!("band {band} starts at row {}, not at {covered}: the bands are not a cover", b.first_row)));
        }
        covered += b.rows;
    }
    if covered != total {
        return Err(bad(format!("the bands cover {covered} rows, the stream is {total}")));
    }
    Ok(split)
}

/// The run grid a band cut must land on, named once for the refusals.
const M1_BLOCK: u64 = 1024;

/// The K context workers each built the range-local XSLICE02 partial for their
/// own rows and, because they all read the same corpus map, the same document
/// starts. Merging the partials in band order is the m20 payload the single
/// chain builds over the whole stream (ctx::merge_slices, byte-identical); the
/// trailer is the one `xsa_finish --assemble` attaches.
fn merge_trailers(tails: &[Vec<u8>], out: &Path) -> Result<(), Fail> {
    let mut merged: Vec<u8> = Vec::new();
    let (mut docs, mut m15): (u64, Vec<u8>) = (0, Vec::new());
    for (band, tail) in tails.iter().enumerate() {
        let short = |what: String| Fail::Run(format!("band {band} context trailer {what}"));
        if tail.len() < 24 {
            return Err(short(format!("is {} bytes, under its 8-byte payload length", tail.len())));
        }
        let len = u64::from_le_bytes(tail[..8].try_into().unwrap()) as usize;
        if tail.len() < 24 + len {
            return Err(short(format!("claims a {len}-byte payload in {} bytes", tail.len())));
        }
        let count = u64::from_le_bytes(tail[8 + len..16 + len].try_into().unwrap());
        let m15_len = u64::from_le_bytes(tail[16 + len..24 + len].try_into().unwrap()) as usize;
        if tail.len() != 24 + len + m15_len {
            return Err(short(format!(
                "is {} bytes; 8 + {len} payload + 16 + {m15_len} documents needs {}",
                tail.len(),
                24 + len + m15_len
            )));
        }
        let map = &tail[24 + len..];
        if band == 0 {
            docs = count;
            m15 = map.to_vec();
        } else if count != docs || map != m15.as_slice() {
            return Err(short(format!(
                "reports {count} documents and {} map bytes, band 0 reports {docs} and {}: the bands did not read \
                 one corpus map",
                map.len(),
                m15.len()
            )));
        }
        let payload = &tail[8..8 + len];
        if band == 0 {
            merged = payload.to_vec();
        } else {
            merged = ctx::merge_slices(&merged, payload);
        }
    }
    let mut trailer = Vec::with_capacity(8 + merged.len() + 16 + m15.len());
    trailer.extend((merged.len() as u64).to_le_bytes());
    trailer.extend(&merged);
    trailer.extend(docs.to_le_bytes());
    trailer.extend((m15.len() as u64).to_le_bytes());
    trailer.extend(&m15);
    fs::write(out, &trailer).map_err(|e| format!("{}: {e}", out.display()))?;
    Ok(())
}

/// THE BAND-PARALLEL PRODUCT. `--bands K` splits the ordered row stream into K
/// contiguous rank groups (the producer cuts where the byte changes and on the
/// m1 block grid, and writes each group's rows to its own file), turns those
/// files into the K carried states with ONE state-only prepass, then runs each
/// group's writer beside its own context worker over the same row file. The K
/// group containers, their carries and the merged context trailer assemble into
/// the container the single chain writes.
///
/// THE WRITERS ARE A CHAIN, not a race: each group ORs its witnesses into the
/// one shared chi bitmap and the group that ends the stream encodes m5 from that
/// bitmap's UNION (WitnessBitmap::rescan in xsa_finish.cpp), so no band writer
/// may encode m5 while another band is still adding positions. Band k+1 starts
/// as band k's writer is reaped; the contexts read rows only and all start at
/// once.
#[allow(clippy::too_many_arguments)]
fn band_product(
    phases: &mut Phases,
    tools: &Path,
    exe: &Path,
    raw: &Path,
    docs_map: &Path,
    hist: &Path,
    tmp: &Path,
    index: &Path,
    bands: usize,
    workers: &str,
    mem: u64,
    cap: u64,
) -> Result<(), Fail> {
    let glob = tmp.join("rows.%d");
    // The m11 sampling density is ONE build decision: every band writer gets the
    // same exponent, and the assembler then refuses any group that disagrees.
    let sa_stride = sa_stride()?;
    eprintln!(
        "build --pfp: m11 sampled-SA stride 1/{} (XSA_SA_STRIDE={sa_stride})",
        1u32 << sa_stride
    );
    let manifest = tmp.join("bands.json");
    let rows = |band: usize| tmp.join(format!("rows.{band}"));
    let groups = tmp.join("groups");
    let carried = tmp.join("carried");
    let received = tmp.join("received");
    for dir in [&groups, &carried, &received] {
        fs::create_dir(dir).map_err(|e| format!("{}: {e}", dir.display()))?;
    }
    phases.run(
        "rows",
        &[vec![
            tool(tools, "pfp_rows"),
            path_arg(raw),
            path_arg(&tmp.join("columns")),
            workers.into(),
            mem.to_string().into(),
            cap.to_string().into(),
            "--band-sinks".into(),
            bands.to_string().into(),
            "--band-sink-glob".into(),
            path_arg(&glob),
            "--band-manifest".into(),
            path_arg(&manifest),
        ]],
    )?;
    let split = band_split(&manifest, bands)?;
    // The carried state each band RECEIVES, from one sequential state-only pass
    // over the band row files (band 0 starts cold). This pass also refuses a cut
    // that is off the m1 block grid, before any writer exists.
    let mut prepass = vec![tool(tools, "xsa_finish"), "--carry-prepass".into(), path_arg(&manifest)];
    for band in 0..bands {
        prepass.push(path_arg(&rows(band)));
    }
    prepass.push("--carries-out".into());
    prepass.push(path_arg(&received));
    prepass.push("--histogram".into());
    prepass.push(path_arg(hist));
    phases.run("carries", &[prepass])?;

    let bitmap = tmp.join("chi.shared"); // fresh scratch: the union starts empty
    let mut ready = Vec::with_capacity(bands);
    let mut chain = Vec::with_capacity(bands);
    for (band, b) in split.iter().enumerate() {
        let (first_row, count) = (b.first_row, b.rows);
        ready.push(Stage {
            label: format!("band {band} context"),
            argv: vec![path_arg(exe), "stream-context".into(), path_arg(raw), path_arg(docs_map)],
            rows: rows(band),
            echo: 12 * count,
            stdout: Sink::Tail,
            env: vec![("XSA_CTX_ROWS", format!("{first_row}:{}", first_row + count).into())],
        });
        let mut argv = vec![
            tool(tools, "xsa_finish"),
            "--from-rows".into(),
            path_arg(hist),
            path_arg(&tmp.join(format!("scratch.{band}"))),
            path_arg(&groups.join(format!("group.{band}"))),
            "--rows".into(),
            format!("{first_row}:{}", first_row + count).into(),
            "--carry-out".into(),
            path_arg(&carried.join(format!("carry.{band}"))),
            "--chi-shared".into(),
            path_arg(&bitmap),
        ];
        // The band's END boundary is the next band's: a run that continues across it
        // stays open here and the next band's writer closes it whole.
        if let Some(next) = split.get(band + 1) {
            argv.push("--end-boundary".into());
            argv.push(if next.fresh { "fresh" } else { "continue" }.into());
        }
        if band > 0 {
            argv.push("--carry-in".into());
            argv.push(path_arg(&received.join(format!("carry.{band}"))));
        }
        chain.push(Stage { label: format!("band {band} writer"), argv, rows: rows(band), echo: 0, stdout: Sink::Log, env: vec![("XSA_SA_STRIDE", sa_stride.to_string().into())] });
    }
    let tails = phases.concurrent(&ready, &chain)?;
    let trailers = Instant::now();
    let trailer = tmp.join("trailer");
    // The first `bands` members of the group are the context workers, in band order.
    merge_trailers(&tails[..bands], &trailer)?;
    phases.note(&format!("build --pfp: trailers {:.3}s", trailers.elapsed().as_secs_f64()));

    let mut assemble = vec![tool(tools, "xsa_finish"), "--assemble".into(), path_arg(index)];
    for band in 0..bands {
        assemble.push(path_arg(&groups.join(format!("group.{band}"))));
    }
    for band in 0..bands {
        assemble.push("--carry".into());
        assemble.push(path_arg(&carried.join(format!("carry.{band}"))));
    }
    assemble.push("--trailer".into());
    assemble.push(path_arg(&trailer));
    phases.run("assemble", &[assemble])
}

fn run(args: &[OsString]) -> Result<(), Fail> {
    let a = parse(args)?;
    let raw = fs::canonicalize(&a.corpus).map_err(|e| format!("{}: {e}", a.corpus.display()))?;
    let metadata = fs::metadata(&raw).map_err(|e| format!("{}: {e}", raw.display()))?;
    let n = metadata.len();
    if !metadata.is_file() || n == 0 || n >= 1 << 43 {
        return Err(Fail::Usage("corpus must be a nonempty regular file shorter than 2^43 bytes".into()));
    }
    if !a.docs_map.join("seps.bin").is_file() {
        return Err(Fail::Usage("--docs-map must contain seps.bin".into()));
    }
    if fs::symlink_metadata(&a.output).is_ok() {
        return Err(Fail::Usage(format!("output exists: {}", a.output.display())));
    }
    // The one memory dial's default. It is deliberately NOT a multiple of the
    // input length: the indivisible two-symbol cell needs slots proportional to
    // the dictionary, not to n, and on real text a 1 GB Pile slice needs ~13x n
    // (>2 GB, ~21.2M cells against 3.6M at 2 GB). A prediction like `2*n` is
    // therefore wrong by an order of magnitude on exactly the corpora we care
    // about, and it fails at the front door before any work is done. Every other
    // stage now spills, refines or shrinks instead of refusing, so the honest
    // default is the room the box can actually give: three quarters of
    // MemAvailable, floored at 256 MiB. An explicit -m always wins.
    let mem = a.sort_memory.unwrap_or_else(|| {
        let avail = mem_available_bytes().unwrap_or(0);
        (256 << 20).max(avail.saturating_mul(3) / 4)
    });
    let workers = a.threads.to_string();
    // Logical planning, NOT a filesystem quota. Include the open key/inverse
    // pair, bitmap, histogram and room for allocation rounding on native files.
    let budget = 65536.max(2 * n);
    let reserve = 16384.max(n / 8);
    let tmp_parent = a
        .tmpdir
        .clone()
        .or_else(|| std::env::var_os("TMPDIR").map(PathBuf::from).filter(|p| !p.as_os_str().is_empty()))
        .unwrap_or_else(|| match a.output.parent() {
            Some(p) if !p.as_os_str().is_empty() => p.to_path_buf(),
            _ => PathBuf::from("."),
        });
    let publish_parent = match a.output.parent() {
        Some(p) if !p.as_os_str().is_empty() => p.to_path_buf(),
        _ => PathBuf::from("."),
    };
    // This path never resumes or imports experimental finish settings.
    std::env::remove_var("XSA_FINISH_SPOOL");
    let tools = match std::env::var_os("XSA_PFP_TOOLS") {
        Some(dir) => PathBuf::from(dir),
        None => crate::bundle::resolve()?,
    };
    let exe = std::env::current_exe().map_err(|e| format!("current executable: {e}"))?;

    let scratch = tempfile::Builder::new()
        .prefix(".xsa-pfp-")
        .tempdir_in(&tmp_parent)
        .map_err(|e| format!("scratch in {}: {e}", tmp_parent.display()))?;
    let stage = tempfile::Builder::new()
        .prefix(".xsa-publish-")
        .tempdir_in(&publish_parent)
        .map_err(|e| format!("staging in {}: {e}", publish_parent.display()))?;
    let tmp = scratch.path();
    let cols = tmp.join("columns");
    fs::create_dir(&cols).map_err(|e| format!("{}: {e}", cols.display()))?;
    let tape = cols.join("parse.u64");
    let refs = cols.join("phrases.ref");
    let hist = cols.join("histogram");
    let inv = cols.join("inverse");
    let index = stage.path().join("index");

    let errors = fs::OpenOptions::new()
        .read(true)
        .write(true)
        .create_new(true)
        .open(tmp.join("errors.log"))
        .map_err(|e| format!("create stage log: {e}"))?;
    let log = match a.verbose {
        true => Log::Inherit,
        false => Log::File(errors.try_clone().map_err(|e| format!("duplicate stage log: {e}"))?),
    };
    let mut phases = Phases { verbose: a.verbose, log, errors: if a.verbose { None } else { Some(errors) } };

    let start = Instant::now();
    phases.run(
        "parse",
        &[vec![
            tool(&tools, "pfp_parse"),
            path_arg(&raw),
            path_arg(&cols),
            workers.clone().into(),
            mem.to_string().into(),
            // The parse owns the scratch alone: the key/inverse pair and the v10
            // bitmap the reserve is for do not exist yet. Grant it the whole 2 N
            // cap and let it price its own peak composition (spilled runs and
            // columns are live together) instead of inventing a fit check here.
            budget.to_string().into(),
        ]],
    )?;
    // The bitmap can open before the row producer retires its inputs.
    let bitmap = (n + 8) / 8;
    let tape_len = file_len(&tape)?;
    let refs_len = file_len(&refs)?;
    if 2 * tape_len + refs_len + 2048 + bitmap > budget - reserve {
        return Err(Fail::Run("PFP columns, inverse and v10 bitmap exceed scratch budget".into()));
    }
    let free = budget - reserve - tape_len - refs_len - file_len(&hist)?;
    rank_tape(&mut phases, &tools, &tape, refs_len / 24, &inv, &workers, mem, free, 1)?;
    let prepared = start.elapsed().as_secs_f64();
    // pfp_rows closes AND unlinks tape, inverse and refs before opening its
    // posting file. Count the histogram and simultaneous chi bitmap.
    let cap = budget - reserve - 2048 - bitmap;
    if a.bands > 1 {
        band_product(&mut phases, &tools, &exe, &raw, &a.docs_map, &hist, tmp, &index, a.bands, &workers, mem, cap)?;
    } else {
            phases.run(
            "stream+finish",
            &[
                vec![
                    tool(&tools, "pfp_rows"),
                    path_arg(&raw),
                    path_arg(&cols),
                    workers.clone().into(),
                    mem.to_string().into(),
                    cap.to_string().into(),
                ],
                vec![exe.into_os_string(), "stream-context".into(), path_arg(&raw), path_arg(&a.docs_map)],
                vec![
                    tool(&tools, "xsa_finish"),
                    "--from-rows".into(),
                    path_arg(&hist),
                    path_arg(&tmp.join("stream")),
                    path_arg(&index),
                ],
            ],
        )?;
    }
    drop(phases);
    // Same filesystem, atomic no-replace. No partial product at the public name,
    // even if an upstream worker fails after emitting its last packet.
    fs::hard_link(&index, &a.output).map_err(|e| format!("publish {}: {e}", a.output.display()))?;
    fsync_dir(&publish_parent)?;
    if a.verbose {
        let size = file_len(&a.output)?;
        eprintln!(
            "build --pfp: {} ({size} bytes); raw-to-prepared {prepared:.3}s",
            a.output.display()
        );
    }
    Ok(())
}

// One coarse entry per 16 KiB keeps the random doc lookup to a small local
// bisect. Absolute starts are authoritative; never interpret a byte as a cut.
struct Docs {
    starts: Vec<u64>, // includes the exclusive text end
    pages: Vec<u32>,
}
impl Docs {
    const PAGE: usize = 16384;
    fn load(path: &str, n: usize) -> Self {
        let source = docstarts::Source::DocsMap(path.to_owned());
        let mut starts: Vec<_> = docstarts::StartsIter::open(&source, Some(n as u64)).collect();
        if starts.first() != Some(&0) {
            die("document map must start at byte zero");
        }
        let mut pages = Vec::with_capacity(n.div_ceil(Self::PAGE) + 1);
        let mut doc = 0;
        for base in (0..n).step_by(Self::PAGE) {
            while doc + 1 < starts.len() && starts[doc + 1] <= base as u64 {
                doc += 1;
            }
            pages.push(doc as u32);
        }
        pages.push((starts.len() - 1) as u32);
        starts.push(n as u64);
        Self { starts, pages }
    }
    fn at(&self, p: usize) -> (u32, u64) {
        let page = p / Self::PAGE;
        let (lo, hi) = (self.pages[page] as usize, self.pages[page + 1] as usize);
        let doc = lo + self.starts[lo + 1..hi + 1].partition_point(|&s| s <= p as u64);
        (doc as u32, self.starts[doc + 1] - p as u64)
    }
}

pub fn context(raw: &str, map: &str) -> io::Result<()> {
    let file = File::open(raw)?;
    let text = unsafe { memmap2::Mmap::map(&file)? }; // writer has closed the corpus
    let n = text.len();
    let docs = Docs::load(map, n);
    let mut trie = ctx::Builder::new(8, 1000, 1000);
    trie.set_source(ctx::SOURCE_IN_BUILD, 0);
    trie.set_boundary_aware();
    // A group of a split row stream carries its own trailer, so the count it
    // should expect is the group's row count, not the whole stream's. Default
    // unchanged: the whole stream is n+1 rows including the END row.
    //   XSA_CTX_ROWS=<rows>       the group's row count
    //   XSA_CTX_ROWS=<A>:<B>      the global rank range it covers
    // A range build retains the trie and writes a MERGEABLE PARTIAL (I1); with
    // XSA_CTX_MERGE_IN=<partial> the adjacent lower range's partial is merged in
    // first, so the two ranges together yield the payload of the whole range.
    let range = std::env::var("XSA_CTX_ROWS").ok();
    let bad = |v: &str| io::Error::new(io::ErrorKind::InvalidData, format!("XSA_CTX_ROWS={v}"));
    let (first_row, left_hint) = match range.as_deref() {
        Some(v) => match v.split_once(':') {
            Some((a, b)) => {
                let (a, b) = (a.parse::<u64>().map_err(|_| bad(v))?, b.parse::<u64>().map_err(|_| bad(v))?);
                if b < a {
                    return Err(bad(v));
                }
                (a, b - a)
            }
            None => (0, v.parse::<u64>().map_err(|_| bad(v))?),
        },
        None => (0, n as u64 + 1),
    };
    if range.is_some() {
        trie.set_first_row(first_row);
        trie.set_slice();
    }
    let mut input = io::stdin().lock();
    let mut output = io::stdout().lock();
    let mut packet = vec![0u8; 32768 * 12];
    let mut left: usize = left_hint as usize;
    let entry = std::time::Instant::now();
    let (mut read_s, mut feed_s, mut write_s) = (0.0f64, 0.0f64, 0.0f64);
    while left > 0 {
        let take = left.min(packet.len() / 12);
        let bytes = &mut packet[..12 * take];
        let t = std::time::Instant::now();
        input.read_exact(bytes)?;
        read_s += t.elapsed().as_secs_f64();
        let t = std::time::Instant::now();
        for r in bytes.chunks_exact(12) {
            let tag = u32::from_le_bytes(r[8..12].try_into().unwrap());
            let p = u32::from_le_bytes(r[..4].try_into().unwrap()) as usize
                | (((tag as usize >> 9) & 2047) << 32);
            if p > n {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidData,
                    "row position exceeds corpus",
                ));
            }
            let rem = n - p;
            let (doc, avail) = if rem == 0 { (0, u64::MAX) } else { docs.at(p) };
            trie.feed(&text[p..p + rem.min(9)], rem as u64, avail, doc);
        }
        feed_s += t.elapsed().as_secs_f64();
        let t = std::time::Instant::now();
        output.write_all(bytes)?;
        write_s += t.elapsed().as_secs_f64();
        left -= take;
    }
    if input.read(&mut [0])? != 0 {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "extra ordered rows",
        ));
    }
    let payload = if range.is_some() {
        let part = trie.finish_slice(left_hint, n as u64);
        match std::env::var_os("XSA_CTX_MERGE_IN") {
            Some(path) => ctx::merge_slices(&std::fs::read(&path)?, &part),
            None => part,
        }
    } else {
        trie.finish(left_hint, n as u64).0
    };
    output.write_all(&(payload.len() as u64).to_le_bytes())?;
    output.write_all(&payload)?;
    drop(payload);
    let count = docs.starts.len() - 1;
    let m15 = docstarts::encode(
        &mut docs.starts[..count].iter().copied(),
        n as u64,
        docstarts::SAMPLE_STRIDE,
        Some(count as u64),
    );
    output.write_all(&m15.docs.to_le_bytes())?;
    output.write_all(&(m15.bytes.len() as u64).to_le_bytes())?;
    output.write_all(&m15.bytes)?;
    eprintln!(
        "STREAM_CONTEXT_TIME total={:.6} read={:.6} feed={:.6} write={:.6} tail={:.6} rows={} first={}",
        entry.elapsed().as_secs_f64(), read_s, feed_s, write_s,
        entry.elapsed().as_secs_f64() - read_s - feed_s - write_s, left_hint, first_row
    );
    output.flush()
}
