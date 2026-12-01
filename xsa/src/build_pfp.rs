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
use std::sync::atomic::{AtomicBool, AtomicI32, Ordering};
use std::sync::mpsc;
use std::time::Instant;
use sha2::{Digest, Sha256};

pub const USAGE: &str = "xsa build --pfp RAW --docs-map DIR -o INDEX [-T TMPDIR] [-j THREADS] [-m SORT_MEMORY] [-K BANDS] [--band-concurrency C] [--band-memory SIZE] [--no-resume]";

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
                        scratch parent (default: the -o directory, so the scratch
                        and the product are one filesystem; -v journals its
                        statvfs as PFP_SCRATCH free= used= projected=)
  -j, --threads N       sort workers (default: up to 4)
  -m, --sort-memory SIZE
                        sort array budget, not total RSS (default: what the box
                        can give at THAT STAGE'S start - 3/4 of MemAvailable, and
                        of a cgroup memory.max when one exists; an explicit size
                        is an upper bound the stages respect, never a required
                        declaration)
  -K, --bands N         band-parallel emission: the row stream is split into N
                        contiguous groups, each written beside its own context
                        worker and assembled into the one container (default: 1,
                        the single chain)
  --band-concurrency C  for -K above 1: how many band children run at once
                        (C <= K). C=K uses the machine; C=1 walks the bands one
                        at a time, so peak memory is ONE band's however large K
                        is (default: K)
  --band-memory SIZE    for -K above 1: the memory share of ONE band child,
                        overriding -m/C (which is the default). It can only lower
                        the concurrency: the driver refuses with numbers rather
                        than let C x share exceed -m
  --no-resume           discard this build's checkpoint.journal and the stage
                        outputs it recorded, then build from zero (the file at -o
                        is never touched); without it the identical command
                        against the same -T adopts the stages the scratch proves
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

/// This process's cgroup v2 `memory.max`, when a limit actually binds. `max` and a
/// missing file both mean "no cgroup limit", never zero bytes.
fn cgroup_memory_max() -> Option<u64> {
    let cgroups = fs::read_to_string("/proc/self/cgroup").ok()?;
    let path = cgroups.lines().find_map(|l| l.strip_prefix("0::"))?;
    let at = Path::new("/sys/fs/cgroup").join(path.trim_start_matches('/')).join("memory.max");
    let text = fs::read_to_string(at).ok()?;
    let text = text.trim();
    if text == "max" {
        return None;
    }
    text.parse::<u64>().ok().filter(|bytes| *bytes > 0)
}

/// The last resort when neither /proc/meminfo nor a cgroup limit can be read: not
/// a predicted fit, just a floor so the stages are never handed zero bytes.
const MEMORY_FLOOR: u64 = 256 << 20;

/// WHAT THE BOX CAN GIVE, read at the moment a stage starts: three quarters of
/// MemAvailable, and three quarters of a cgroup `memory.max` when one exists. This
/// is a grant, not a prediction of what the corpus needs - no bytes-per-position
/// constant enters it.
fn grant_from_box() -> (u64, String) {
    let (given, source) = match (mem_available_bytes(), cgroup_memory_max()) {
        (Some(a), Some(c)) => (a.min(c), format!("min(memavailable={a},cgroup_memory_max={c})")),
        (Some(a), None) => (a, format!("memavailable={a} cgroup_memory_max=none")),
        (None, Some(c)) => (c, format!("memavailable=unreadable cgroup_memory_max={c}")),
        (None, None) => (0, "memavailable=unreadable cgroup_memory_max=none".to_string()),
    };
    if given == 0 {
        return (MEMORY_FLOOR, format!("{source} unreadable floor={MEMORY_FLOOR}"));
    }
    let bytes = given.saturating_mul(3) / 4;
    (bytes, format!("{source} of_which_3_4={bytes}"))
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

/// THE MEMORY A STAGE STARTS WITH. `-m` is the operator's upper bound and wins;
/// without it the number is READ FROM THE BOX AT THE STAGE'S START, because
/// MemAvailable moves during a long run. Nothing is enforced by an address-space
/// limit: the only memory control is how many band children are in flight (C) plus
/// the stages' own spill/shrink logic, so a stage that cannot fit refuses from its
/// own code path instead of dying on a limit this driver guessed.
struct Grant(Option<u64>);

impl Grant {
    fn at(&self, stage: &str) -> u64 {
        let (bytes, source, discovered) = match self.0 {
            Some(m) => (m, "-m".to_string(), 0),
            None => {
                let (bytes, source) = grant_from_box();
                (bytes, source, 1)
            }
        };
        resume_note(&format!("PFP_GRANT stage={stage} bytes={bytes} source={source} discovered={discovered}"));
        bytes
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
    band_concurrency: Option<usize>,
    band_memory: Option<u64>,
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
            // sha|path: the path is the remainder, so a path may contain '|'.
            let (sha, path) = e.split_once('|')?;
            inputs.push((path.to_string(), sha.to_string()));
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
    fn read(at: &Path) -> Result<Vec<Receipt>, Fail> {
        match fs::read_to_string(at) {
            Ok(text) => Ok(text.lines().filter_map(Receipt::parse).collect()),
            Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(Vec::new()),
            Err(e) => Err(Fail::Run(format!("{}: {e}", at.display()))),
        }
    }
    /// Open the journal. `--no-resume` discards the previous checkpoint, exactly
    /// as the tape route's `--no-resume` does: the records go, and with them the
    /// claim on every stage output they name (the caller unlinks those), so
    /// nothing stale can be adopted by the attempt that follows.
    fn open(at: &Path, fresh: bool) -> Result<(Journal, Vec<PathBuf>), Fail> {
        let previous = Journal::read(at)?;
        if fresh {
            let mut stale = Vec::new();
            for r in &previous {
                for (path, _, _) in &r.outputs {
                    stale.push(PathBuf::from(path));
                }
            }
            match fs::remove_file(at) {
                Ok(()) => {}
                Err(e) if e.kind() == io::ErrorKind::NotFound => {}
                Err(e) => return Err(Fail::Run(format!("{}: {e}", at.display()))),
            }
            return Ok((Journal { at: at.to_path_buf(), receipt: Vec::new() }, stale));
        }
        Ok((Journal { at: at.to_path_buf(), receipt: previous }, Vec::new()))
    }
    fn last(&self, name: &str) -> Option<&Receipt> {
        self.receipt.iter().rev().find(|r| r.name == name)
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
    /// The filesystem's verdict on one stage: adopt it, or say by name why it must
    /// run again. A stage is adopted when every recorded input still hashes the
    /// same and every recorded output is on disk at its recorded size and sha; a
    /// missing or corrupt output re-runs THAT stage alone. An input under the
    /// scratch root that is simply GONE is a consumed spool, not a difference - the
    /// stage that unlinked it only does so after its own output is durable, so the
    /// output, not the spool, is the proof. A difference is named
    /// (`RESUME_INPUT_CHANGED`, then `RESUME_REUSE_REFUSED`) and never silently
    /// reused. Grants (`-m`, `-j`) are absent from the records on purpose.
    fn verdict(&self, name: &str, params: &[(String, String)], scratch: &Path) -> Result<(), String> {
        let Some(r) = self.last(name) else {
            return Err(format!("RESUME_RERUN stage={name} reason=no_receipt"));
        };
        for (path, sha) in &r.inputs {
            let p = Path::new(path);
            if !p.is_file() {
                if p.starts_with(scratch) {
                    resume_note(&format!("RESUME_INPUT_CONSUMED stage={name} path={path}"));
                    continue;
                }
                return Err(format!("RESUME_RERUN stage={name} reason=input_absent path={path}"));
            }
            match sha256_file(p) {
                Ok(now) if &now == sha => {}
                Ok(now) => {
                    resume_note(&format!(
                        "RESUME_INPUT_CHANGED stage={name} path={path} stored_sha256={sha} current_sha256={now}"
                    ));
                    return Err(format!(
                        "RESUME_REUSE_REFUSED stage={name} field=input_sha256 path={path} stored={sha} current={now}"
                    ));
                }
                Err(_) => return Err(format!("RESUME_RERUN stage={name} reason=input_unreadable path={path}")),
            }
        }
        for (path, sha, size) in &r.outputs {
            let p = Path::new(path);
            match fs::metadata(p) {
                Err(_) => return Err(format!("RESUME_REUSE_REFUSED stage={name} field=output_missing path={path}")),
                Ok(m) if m.is_file() && m.len() == *size => {}
                Ok(m) => {
                    return Err(format!(
                        "RESUME_REUSE_REFUSED stage={name} field=output_size path={path} stored={size} current={}",
                        m.len()
                    ))
                }
            }
            match sha256_file(p) {
                Ok(now) if &now == sha => {}
                Ok(now) => {
                    return Err(format!(
                        "RESUME_REUSE_REFUSED stage={name} field=output_sha256 path={path} stored={sha} current={now}"
                    ))
                }
                Err(_) => return Err(format!("RESUME_REUSE_REFUSED stage={name} field=output_unreadable path={path}")),
            }
        }
        for (k, now) in params {
            match r.params.iter().find(|(pk, _)| pk == k) {
                Some((_, stored)) if stored != now => {
                    return Err(format!("RESUME_REUSE_REFUSED stage={name} field={k} stored={stored} current={now}"))
                }
                Some(_) => {}
                None => return Err(format!("RESUME_REUSE_REFUSED stage={name} field={k}_unrecorded")),
            }
        }
        Ok(())
    }
}

/// The resume journal is `-v` only: a quiet build writes nothing to stdout or
/// stderr, and these lines exist for the operator reissuing the command. They are
/// the per-stage record of what the scratch proved, so they are printed once per
/// attempt when asked for - never as a prediction.
static RESUME_VERBOSE: AtomicBool = AtomicBool::new(false);

fn resume_note(line: &str) {
    if RESUME_VERBOSE.load(Ordering::Relaxed) {
        eprintln!("{line}");
    }
}

/// Print one stage's disposition. These lines are the per-stage journal the
/// operator and the gates read, so they are printed once per attempt when `-v`
/// is given.
fn report_adopt(journal: &Journal, name: &str) {
    let r = journal.last(name).expect("an adopted stage has a receipt");
    resume_note(&format!(
        "RESUME_ADOPT stage={name} outputs={} bytes={}",
        r.outputs.len(),
        r.outputs.iter().map(|o| o.2).sum::<u64>()
    ));
}

/// A stage that has no mid-way checkpoint says so by name before it runs again:
/// its unit of work is a row range the native stage owns from its first row, so a
/// partial run is never presented as a finished one.
fn report_rerun(name: &str, reason: &str) {
    resume_note(reason);
    resume_note(&format!("RESUME_STAGE_NOT_RESUMABLE stage={name} reason=mid_stage_boundary unit=rows"));
}

/// The emit stage is the one stage that does hold a mid-stage checkpoint: its row
/// sink and the records that certify a prefix of it. A re-run of emit therefore
/// adopts the committed prefix instead of replaying the ordered walk.
fn report_rerun_emit(name: &str, reason: &str) {
    resume_note(reason);
    resume_note(&format!("RESUME_EMIT_MID_STAGE stage={name} unit=ranges checkpoint=<scratch>/emit.checkpoint metadata_only=true"));
}

/// The scratch directory of this build, derived from the parts of the command
/// that change what is built (never from `-m`/`-j`, and never from the band
/// COUNT): reissuing the identical command lands in the same directory and
/// adopts what it proves.
///
/// Only the CORPUS and its DOCUMENT MAP are in the key. Deliberately not in it:
/// `-m`, `-j`, the band COUNT, and the OUTPUT PATH - none of them changes a byte
/// of parse or rank, and folding any of them in throws away the banked work the
/// journal exists to preserve. That cost us twice tonight: once when K went 1 -> 8
/// and the parse had to re-run, once when the output path moved. Band receipts
/// live under band.<k> inside this one directory, so a different K adopts parse
/// and rank and re-partitions only the band stages.
fn scratch_dir(parent: &Path, raw: &Path, map: &Path, _output: &Path, _bands: usize) -> PathBuf {
    let mut h = Sha256::new();
    for part in [raw, map] {
        h.update(part.as_os_str().as_bytes());
        h.update([0u8]);
    }
    let key = format!("{:x}", h.finalize());
    parent.join(format!(".xsa-pfp-{}", &key[..16]))
}

/// The persistent scratch lock: a surviving stage of an earlier attempt still
/// owns the directory, so a second build must not adopt it from underneath.
fn lock_scratch(dir: &Path) -> Result<File, Fail> {
    use std::os::fd::AsRawFd;
    let at = dir.join("lock");
    let f = fs::OpenOptions::new()
        .create(true)
        .truncate(false)
        .read(true)
        .write(true)
        .open(&at)
        .map_err(|e| format!("{}: {e}", at.display()))?;
    if unsafe { libc::flock(f.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } != 0 {
        return Err(Fail::Run(format!(
            "{}: another build owns this scratch directory (stop the surviving stages of the earlier attempt \
             before restarting; do not delete the lock inode)",
            dir.display()
        )));
    }
    Ok(f)
}

/// Retire the working set of a stage that is about to run again, keeping only the
/// column spools an adopted earlier stage owns. A re-run must not meet an artifact
/// of the attempt it replaces - the posting payload refuses to be created over an
/// existing one, and a stale row group would be folded as if it were this attempt's.
fn retire_working_set(scratch: &Path, keep: &[&str]) -> Result<(), Fail> {
    let mut stale: Vec<PathBuf> = Vec::new();
    let entries = fs::read_dir(scratch).map_err(|e| format!("{}: {e}", scratch.display()))?;
    for entry in entries {
        let path = entry.map_err(|e| format!("{}: {e}", scratch.display()))?.path();
        match path.file_name().and_then(|n| n.to_str()) {
            // `keep` names this re-run's own inputs (an adopted spool, or the emit
            // stage's mid-stage row journal); everything else of the replaced attempt goes.
            Some(name) if keep.contains(&name) => {}
            Some("checkpoint.journal" | "lock" | "errors.log" | "columns") => {}
            _ => stale.push(path),
        }
    }
    let cols = scratch.join("columns");
    if let Ok(entries) = fs::read_dir(&cols) {
        for entry in entries {
            let path = entry.map_err(|e| format!("{}: {e}", cols.display()))?.path();
            let name = path.file_name().and_then(|n| n.to_str()).unwrap_or_default();
            if !keep.contains(&name) {
                stale.push(path);
            }
        }
    }
    for path in &stale {
        let gone = match fs::symlink_metadata(path) {
            Err(_) => continue,
            Ok(m) if m.is_dir() => fs::remove_dir_all(path),
            Ok(_) => fs::remove_file(path),
        };
        gone.map_err(|e| format!("{}: {e}", path.display()))?;
    }
    Ok(())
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
    let mut band_concurrency = None;
    let mut band_memory = None;
    let mut verbose = false;
    let mut no_resume = false;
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
            "--band-concurrency" => {
                let v = value(&name)?;
                let v = v.to_string_lossy();
                let n = v.trim().parse::<i64>().map_err(|_| usage(format!("argument --band-concurrency: invalid int value: '{v}'")))?;
                if !(1..=64).contains(&n) {
                    return Err(usage(format!("argument --band-concurrency: {n} is not 1..64 bands in flight")));
                }
                band_concurrency = Some(n as usize);
            }
            "--band-memory" => {
                let v = value(&name)?;
                let v = v.to_string_lossy();
                band_memory = Some(byte_size(&v).map_err(|m| usage(format!("argument --band-memory: {m}")))?);
            }
            "--no-resume" => no_resume = true,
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
        no_resume,
        sort_memory,
        bands,
        band_concurrency,
        band_memory,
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
    pipeline_from(commands, log, None)
}

/// The same chain, with the first stage's stdin taken from a FILE instead of the
/// parent. The emit stage does not use it: its rows are piped straight into the
/// container writer in one pass, so the stream is never a file.
fn pipeline_from(commands: &[Vec<OsString>], log: &Log, input: Option<&Path>) -> Result<(), Fail> {
    let mut children: Vec<Option<Child>> = commands.iter().map(|_| None).collect();
    let mut previous: Option<ChildStdout> = None;
    let mut result = spawn_stages(commands, log, &mut children, &mut previous, input);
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
    input: Option<&Path>,
) -> Result<(), Fail> {
    for (i, argv) in commands.iter().enumerate() {
        let mut c = Process::new(&argv[0]);
        c.args(&argv[1..]);
        match previous.take() {
            Some(out) => c.stdin(Stdio::from(out)),
            None => match input {
                Some(path) => {
                    let f = File::open(path).map_err(|e| Fail::Run(format!("{}: {e}", path.display())))?;
                    c.stdin(Stdio::from(f))
                }
                None => c.stdin(Stdio::null()),
            },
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
            return Err(Fail::Run(format!("{name} {arg} {}", describe_code(code))));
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
        self.run_from(name, commands, None)
    }
    fn run_from(&mut self, name: &str, commands: &[Vec<OsString>], input: Option<&Path>) -> Result<(), Fail> {
        check_signal()?;
        let start = Instant::now();
        if let Err(fail) = pipeline_from(commands, &self.log, input) {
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

/// Spawn one band stage. No address-space limit is installed: the child is bounded
/// by the work it was given (its row range) and by its own spill/shrink logic, so a
/// band that runs out of memory reports that itself (an exit status or a signal the
/// driver names) instead of being killed by a limit derived from a prediction.
fn spawn_stage(
    s: &Stage,
    log: &Log,
    tx: &mpsc::Sender<(usize, io::Result<Vec<u8>>)>,
    index: usize,
) -> Result<Child, Fail> {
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

/// The column spools `parse` and `rank` own: the only files of the scratch that a
/// re-run of the row producer keeps, because another stage's receipt proves them.
const PFP_COLUMNS: &[&str] = &["parse.u64", "phrases.ref", "inverse", "histogram"];

/// The emit stage's mid-stage record: METADATA ONLY, one fsynced line per committed
/// range boundary (range, rows, seam). The ordered row stream itself is transient -
/// emit writes it and the container writer reads it in one pass - so there is no
/// row file to keep, or to lose.
const PFP_EMIT_CHECKPOINT: &str = "emit.checkpoint";

/// Free bytes on the filesystem holding `dir` (None when it cannot be read).
fn free_bytes(dir: &Path) -> Option<u64> {
    let c = std::ffi::CString::new(dir.as_os_str().as_bytes()).ok()?;
    let mut st: libc::statvfs = unsafe { std::mem::zeroed() };
    if unsafe { libc::statvfs(c.as_ptr(), &mut st) } != 0 {
        return None;
    }
    Some(st.f_bavail as u64 * st.f_frsize as u64)
}

/// The K context workers each built the range-local XSLICE02 partial for their
/// own rows and, because they all read the same corpus map, the same document
/// starts. Merging the partials in band order is the m20 payload the single
/// chain builds over the whole stream (ctx::merge_slices, byte-identical); the
/// trailer is the one `xsa_finish --assemble` attaches.
///
/// The tails are FILES, not memory, because a band's trailer is part of what
/// adoption keeps: a band that re-runs rewrites its own `<received>/tail.<k>`
/// and the merge re-reads every tail from disk, so no band's context worker has
/// to run again to rebuild a trailer that has not changed.
fn merge_trailers(tails: &[PathBuf], out: &Path) -> Result<(), Fail> {
    let mut partials: Vec<Vec<u8>> = Vec::new();
    let (mut docs, mut m15): (u64, Vec<u8>) = (0, Vec::new());
    for (band, path) in tails.iter().enumerate() {
        let tail = fs::read(path).map_err(|e| format!("{}: {e}", path.display()))?;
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
        // Collect every band's partial and fold ONCE at the retained-tree level.
        // `merge_slices` is binary and RETURNS A MEMBER (min_support applied,
        // document summaries written), so feeding its output back in as a merge
        // input is invalid - that is what made K=3 fail with "not a row-slice
        // trie partial". `merge_partials` decodes all K partials and emits the
        // member once at the end.
        partials.push(payload.to_vec());
    }
    let refs: Vec<&[u8]> = partials.iter().map(|p| p.as_slice()).collect();
    let merged = ctx::merge_partials(&refs);
    let mut trailer = Vec::with_capacity(8 + merged.len() + 16 + m15.len());
    trailer.extend((merged.len() as u64).to_le_bytes());
    trailer.extend(&merged);
    trailer.extend(docs.to_le_bytes());
    trailer.extend((m15.len() as u64).to_le_bytes());
    trailer.extend(&m15);
    fs::write(out, &trailer).map_err(|e| format!("{}: {e}", out.display()))?;
    Ok(())
}

/// One band sub-stage's disposition. A band is a self-contained job, so the unit
/// of adoption is the same as the unit of loss: the filesystem says whether this
/// band's row file, its received carry and the three files its own writers made
/// are still the bytes they were, and anything else re-runs THAT band alone.
fn band_stage_adopt(journal: &Journal, name: &str, params: &[(String, String)], scratch: &Path) -> bool {
    match journal.verdict(name, params, scratch) {
        Ok(()) => {
            report_adopt(journal, name);
            true
        }
        Err(why) => {
            resume_note(&why);
            resume_note(&format!("RESUME_RERUN stage={name} unit=band reason=scratch_does_not_prove_it"));
            false
        }
    }
}

/// One band's private directory under the scratch: its fragment, its own carry,
/// its trailer partial and the spool of its own writer. Nothing another band
/// writes lives here, so a band that dies leaves exactly one directory of
/// partial work and no band's proof names a file in it.
fn band_fragment_dir(tmp: &Path, band: usize) -> PathBuf {
    tmp.join("bands").join(band.to_string())
}

/// THE PLAN FOR -K. `K` is the SPLIT: it fixes the durability unit (which
/// fragments exist to re-make), the merge arity, and each band's row count. `C`
/// is how many band children may run at once: it fixes the memory and CPU
/// pressure, and it is the only quantity a grant may lower. They are separate
/// numbers on purpose - C=1 walks a 100 GB build's bands one at a time on a
/// modest grant (trading time for memory) without changing what is durable.
///
/// The law is C x share <= the total `-m` grant. A band is two children (its
/// context worker and its writer) and the writers stay a chain (they OR into one
/// shared chi bitmap), so the slots the grant is divided over are C+1. That
/// division SIZES C and nothing else: there is no address-space limit on a child
/// (`address_space_limit=none` in the BAND_PROCESSES line), because a limit that
/// binds converts "this band does not fit" into an opaque allocation abort.
struct BandPlan {
    concurrent: usize, // context workers in flight
    per_child: u64,    // one band child's SHARE of the grant: a schedule number
}

fn band_plan(bands: usize, requested: Option<usize>, per_child: Option<u64>, total: u64) -> Result<BandPlan, Fail> {
    let asked = requested.unwrap_or(bands);
    if asked < 1 || asked > bands {
        return Err(Fail::Usage(format!("--band-concurrency {asked} is not 1..={bands} (bands in flight cannot exceed the -K split)")));
    }
    let slots = asked + 1; // C contexts plus the one chained writer
    let per_child = match per_child {
        Some(g) if g > 0 => g,
        Some(_) => return Err(Fail::Usage("--band-memory must be a positive size".into())),
        None => total / slots as u64,
    };
    if per_child == 0 {
        return Err(Fail::Run(format!(
            "BAND_GRANT_REFUSED bands={bands} concurrency={asked} total_grant={total}: dividing the grant over \
             {slots} band children gives 0 bytes each; raise -m or lower --band-concurrency"
        )));
    }
    // A per-band override can only LOWER the concurrency. It never raises it, and
    // it is never allowed to push C x grant past the total grant silently.
    let fits = (total / per_child) as usize;
    if fits < 2 {
        return Err(Fail::Run(format!(
            "BAND_GRANT_REFUSED bands={bands} per_child_share={per_child} total_grant={total}: one band's two \
             children alone would exceed the total grant ({per_child} x 2 > {total}), so there is no concurrency \
             that keeps C x share <= the total; raise -m or lower --band-memory"
        )));
    }
    let concurrent = asked.min(fits - 1).max(1);
    if concurrent != asked {
        eprintln!(
            "build --pfp: BAND_GRANT_REDUCED bands={bands} asked_concurrency={asked} concurrency={concurrent} \
             per_child_share={per_child} total_grant={total} reason=concurrency_x_share_would_exceed_total"
        );
    }
    Ok(BandPlan { concurrent, per_child })
}

/// A death that means "the memory ran out", NAMED. Rust aborts when an allocation
/// fails (SIGABRT), the kernel OOM killer sends SIGKILL, and a stage that walks off
/// its own arena faults. Anything else is the stage's own refusal and is reported
/// with the exit status it gave.
fn allocation_signal(code: i32) -> Option<&'static str> {
    match -code {
        libc::SIGABRT => Some("SIGABRT"),
        libc::SIGKILL => Some("SIGKILL"),
        libc::SIGSEGV => Some("SIGSEGV"),
        _ => None,
    }
}

/// One child's exit, spelled out: the status AND, when it died on a signal, which
/// one - an allocation abort is never reported as a bare -6.
fn describe_code(code: i32) -> String {
    match allocation_signal(code) {
        Some(sig) => format!("exited {code} (signal {sig}: the stage's own allocation failed)"),
        None if code < 0 => format!("exited {code} (signal {})", -code),
        None => format!("exited {code}"),
    }
}

/// Reap ANY child with its own resource accounting: `wait4` returns the rusage of
/// the process that exited, so a band's peak resident set is a MEASUREMENT of that
/// band, not a share of the driver's tree. Returns (pid, exit status, peak KiB).
fn reap_measured() -> Result<(libc::pid_t, libc::c_int, u64), io::Error> {
    loop {
        let mut status: libc::c_int = 0;
        let mut usage: libc::rusage = unsafe { std::mem::zeroed() };
        let pid = unsafe { libc::wait4(-1, &mut status, 0, &mut usage) };
        if pid < 0 {
            let e = io::Error::last_os_error();
            if e.kind() == io::ErrorKind::Interrupted {
                continue; // the caller's check_signal sees the signal
            }
            return Err(e);
        }
        return Ok((pid, status, usage.ru_maxrss.max(0) as u64));
    }
}

/// THE BAND-PARALLEL PRODUCT. `--bands K` splits the ordered row stream into K
/// contiguous rank groups (the producer cuts where the byte changes and on the
/// m1 block grid, and writes each group's rows to its own file), turns those
/// files into the K carried states with ONE state-only prepass, then runs each
/// band's work as CHILD PROCESSES of its own: its context worker beside its
/// writer, over the same row file. No child carries an address-space limit; the
/// grant only decides how many run at once.
///
/// THE BANDS ARE PROCESSES, not threads of one arena. Each band owns
/// `bands/<k>/` (its fragment, its carry, its trailer partial, its writer spool)
/// and its own share of the `-m` grant, so (a) peak memory is C bands' peaks
/// instead of the whole split's, (b) a band that runs out of memory says so from
/// its own code path (an allocation abort, an exit status), which the driver
/// reports by band, stage, status and signal, and (c) a band's exit status is its
/// own. The driver reports every child's peak RSS from its own rusage, so the
/// independence claim is measured rather than asserted. K=1 never comes here: the
/// single chain above is its own path.
///
/// THE WRITERS ARE A CHAIN, not a race: each group ORs its witnesses into the
/// one shared chi bitmap and the group that ends the stream encodes m5 from that
/// bitmap's UNION (WitnessBitmap::rescan in xsa_finish.cpp), so no band writer
/// may encode m5 while another band is still adding positions. Band k+1 starts
/// as band k's writer is reaped; the contexts read rows only and all start at
/// once.
///
/// A BREAK COSTS ONE BAND. Every sub-stage here has its own receipt, so a reissue
/// adopts the row split, the prepass carries, each finished band and the trailer
/// that nothing has changed, and re-runs only what the scratch no longer proves:
/// the row files keep the ordering (rows.<k> is what a band's writer and context
/// both read), a band's own three files are its receipt's outputs, and the shared
/// chi bitmap is only ever OR'd-into, so the witnesses an adopted band already
/// contributed are still in the union when the last band re-encodes m5.
#[allow(clippy::too_many_arguments)]
fn band_product(
    phases: &mut Phases,
    journal: &mut Journal,
    tools: &Path,
    exe: &Path,
    raw: &Path,
    docs_map: &Path,
    hist: &Path,
    tmp: &Path,
    index: &Path,
    bands: usize,
    concurrency: Option<usize>,
    per_band_override: Option<u64>,
    workers: &str,
    mem: u64,
    cap: u64,
    sa_stride: u8,
    ins: &[(PathBuf, String)],
) -> Result<(), Fail> {
    let glob = tmp.join("rows.%d");
    eprintln!(
        "build --pfp: m11 sampled-SA stride 1/{} (XSA_SA_STRIDE={sa_stride})",
        1u32 << sa_stride
    );
    let manifest = tmp.join("bands.json");
    let rows = |band: usize| tmp.join(format!("rows.{band}"));
    let frag = |band: usize| band_fragment_dir(tmp, band).join("group");
    let carry_out = |band: usize| band_fragment_dir(tmp, band).join("carry");
    let tail_of = |band: usize| band_fragment_dir(tmp, band).join("tail");
    let received = tmp.join("received");
    for band in 0..bands {
        let dir = band_fragment_dir(tmp, band);
        fs::create_dir_all(&dir).map_err(|e| format!("{}: {e}", dir.display()))?;
    }
    fs::create_dir_all(&received).map_err(|e| format!("{}: {e}", received.display()))?;
    // The two parameters every band sub-stage shares: only these change the bytes
    // of a split (the grants change the schedule, as everywhere else).
    let band_params = vec![
        ("bands".to_string(), bands.to_string()),
        ("sa_stride".to_string(), sa_stride.to_string()),
    ];
    let path_of = |band: usize, dir: &Path, stem: &str| dir.join(format!("{stem}.{band}"));
    // THE ROW SPLIT. rows.<k> is the one artifact every band's two workers and the
    // prepass read, so adoption has to keep it for a band to re-run alone.
    if !band_stage_adopt(journal, "band-rows", &band_params, tmp) {
        // A split being re-made must not meet the union of the one it replaces:
        // chi.shared is only ever OR'd into, never zeroed by a writer.
        let _ = fs::remove_file(tmp.join("chi.shared"));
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
        let mut outs = vec![manifest.clone()];
        for band in 0..bands {
            outs.push(rows(band));
        }
        journal.append(Receipt::build("band-rows", &outs, ins, band_params.clone())?)?;
    }
    let split = band_split(&manifest, bands)?;
    // Whether the run at band k's END continues into the band after it. The last
    // band ends the stream.
    let end_of = |band: usize| match split.get(band + 1) {
        Some(next) if next.fresh => "fresh",
        Some(_) => "continue",
        None => "end",
    };
    // The carried state each band RECEIVES, from one sequential state-only pass
    // over the band row files (band 0 starts cold). This pass also refuses a cut
    // that is off the m1 block grid, before any writer exists.
    if !band_stage_adopt(journal, "band-carries", &band_params, tmp) {
        let mut prepass = vec![tool(tools, "xsa_finish"), "--carry-prepass".into(), path_arg(&manifest)];
        for band in 0..bands {
            prepass.push(path_arg(&rows(band)));
        }
        prepass.push("--carries-out".into());
        prepass.push(path_arg(&received));
        prepass.push("--histogram".into());
        prepass.push(path_arg(hist));
        let mut carried_in = Vec::new();
        for band in 0..bands {
            carried_in.push((rows(band), sha256_file(&rows(band))?));
        }
        let mut outs = Vec::new();
        for band in 1..bands {
            outs.push(path_of(band, &received, "carry"));
        }
        phases.run("carries", &[prepass])?;
        journal.append(Receipt::build("band-carries", &outs, &carried_in, band_params.clone())?)?;
    }
    let bitmap = tmp.join("chi.shared"); // the union: OR'd into by every band, never truncated
    let mut ready = Vec::new();
    let mut chain = Vec::new();
    let mut rerun: Vec<usize> = Vec::new();
    // What one band's writer must produce, what it read, and what makes its bytes
    // change: its own range, and whether the run at its END continues into the
    // band that follows (a continued run is closed there, with its length).
    let band_spec = |band: usize| -> Result<(Vec<(String, String)>, Vec<PathBuf>, Vec<(PathBuf, String)>), Fail> {
        let b = split[band];
        let (first_row, count) = (b.first_row, b.rows);
        let params = vec![
            band_params[0].clone(),
            band_params[1].clone(),
            ("first_row".to_string(), first_row.to_string()),
            ("rows".to_string(), count.to_string()),
            ("end_boundary".to_string(), end_of(band).to_string()),
        ];
        let outs = vec![frag(band), carry_out(band), tail_of(band)];
        let mut inputs = vec![(rows(band), sha256_file(&rows(band))?)];
        if band > 0 {
            let carry_in = path_of(band, &received, "carry");
            inputs.push((carry_in.clone(), sha256_file(&carry_in)?));
        }
        Ok((params, outs, inputs))
    };
    for band in 0..bands {
        let (first_row, count) = (split[band].first_row, split[band].rows);
        let (params, _outs, _ins) = band_spec(band)?;
        if band_stage_adopt(journal, &format!("band.{band}"), &params, tmp) {
            continue;
        }
        rerun.push(band);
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
            path_arg(&band_fragment_dir(tmp, band).join("scratch")),
            path_arg(&frag(band)),
            "--rows".into(),
            format!("{first_row}:{}", first_row + count).into(),
            "--carry-out".into(),
            path_arg(&carry_out(band)),
            "--chi-shared".into(),
            path_arg(&bitmap),
        ];
        // The band's END boundary is the next band's: a run that continues across it
        // stays open here and the next band's writer closes it whole.
        if end_of(band) != "end" {
            argv.push("--end-boundary".into());
            argv.push(end_of(band).into());
        }
        if band > 0 {
            argv.push("--carry-in".into());
            argv.push(path_arg(&path_of(band, &received, "carry")));
        }
        chain.push(Stage {
            label: format!("band {band} writer"),
            argv,
            rows: rows(band),
            echo: 0,
            stdout: Sink::Log,
            env: vec![("XSA_SA_STRIDE", sa_stride.to_string().into())],
        });
    }
    // ---------------------------------------------------------- the band driver
    // ONE PROCESS PER BAND, C IN FLIGHT. Every child below is a stage binary with
    // its own address space and its own exit status; nothing in this loop shares an
    // arena with a band. What the children run is exactly what they ran before this
    // driver existed (`stream-context` over the band's row file with XSA_CTX_ROWS,
    // and `xsa_finish --from-rows` with the band's range, carry-in, carry-out and
    // end boundary).
    let mut peaks: Vec<(u64, u64)> = (0..bands).map(|_| (0u64, 0u64)).collect();
    if !rerun.is_empty() {
        let plan = band_plan(bands, concurrency, per_band_override, mem)?;
        eprintln!(
            "build --pfp: BAND_PROCESSES bands={bands} concurrency={} per_child_share={} total_grant={mem} \
             address_space_limit=none rerun={} adopted={}",
            plan.concurrent,
            plan.per_child,
            rerun.len(),
            bands - rerun.len()
        );
        let (tx, rx) = mpsc::channel::<(usize, io::Result<Vec<u8>>)>();
        let mut tails_at: Vec<Option<io::Result<Vec<u8>>>> = (0..ready.len() + chain.len()).map(|_| None).collect();
        let mut tail_bytes: Vec<Option<Vec<u8>>> = (0..bands).map(|_| None).collect();
        let mut writer_done = vec![false; bands];
        // (pid, position in `rerun`/`ready`/`chain`, is_writer)
        let mut live: Vec<(libc::pid_t, usize, bool)> = Vec::new();
        let (mut next_ctx, mut next_writer, mut ctx_live) = (0usize, 0usize, 0usize);
        let mut failure: Option<Fail> = None;
        let started = Instant::now();
        while failure.is_none() && (!live.is_empty() || next_ctx < ready.len() || next_writer < chain.len()) {
            if let Err(fail) = check_signal() {
                failure = Some(fail);
                break;
            }
            while failure.is_none() && ctx_live < plan.concurrent && next_ctx < ready.len() {
                match spawn_stage(&ready[next_ctx], &phases.log, &tx, next_ctx) {
                    Ok(child) => {
                        live.push((child.id() as libc::pid_t, next_ctx, false));
                        ctx_live += 1;
                        next_ctx += 1;
                    }
                    Err(fail) => failure = Some(fail),
                }
            }
            // The WRITERS remain a chain: they OR their witnesses into one shared
            // chi bitmap, and only the band that ends the stream encodes m5 from
            // its union (WitnessBitmap::rescan). The contexts read rows only, so
            // they are the ones the concurrency knob multiplies.
            if failure.is_none() && !live.iter().any(|c| c.2) && next_writer < chain.len() {
                match spawn_stage(&chain[next_writer], &phases.log, &tx, ready.len() + next_writer) {
                    Ok(child) => {
                        live.push((child.id() as libc::pid_t, next_writer, true));
                        next_writer += 1;
                    }
                    Err(fail) => failure = Some(fail),
                }
            }
            if failure.is_some() {
                break;
            }
            if live.is_empty() {
                continue;
            }
            let (pid, status, peak_kb) = match reap_measured() {
                Ok(v) => v,
                Err(e) => {
                    failure = Some(Fail::Run(format!("wait for band children: {e}")));
                    break;
                }
            };
            let Some(at) = live.iter().position(|c| c.0 == pid) else { continue };
            let (_, slot, is_writer) = live.remove(at);
            let band = rerun[slot];
            let wall = started.elapsed().as_secs_f64();
            let stage = if is_writer { &chain[slot] } else { &ready[slot] };
            let code = exit_code(status);
            if !is_writer {
                ctx_live -= 1;
            }
            if code != 0 {
                // A BAND THAT DIES SAYS SO BY NAME. No child here carries an
                // address-space limit, so nothing converts "this band does not fit"
                // into a limit the driver guessed: the death is the child's own, and
                // the driver names the band, the stage, the exit status and the
                // signal. An allocation abort or an OOM kill is called that
                // (BAND_ALLOC_FAILED), never left as a bare -6. The other bands'
                // fragments, trailers and receipts are already on disk, so reissuing
                // the identical command adopts them.
                let why = match code < 0 {
                    true => format!("signal={}", -code),
                    false => format!("exit={code}"),
                };
                eprintln!(
                    "build --pfp: BAND_REFUSAL band={band} stage={} {why} rows={} per_child_share={} \
                     total_grant={mem} wall={wall:.3}s peak_kb={peak_kb}",
                    stage.label, split[band].rows, plan.per_child
                );
                if let Some(sig) = allocation_signal(code) {
                    eprintln!(
                        "build --pfp: BAND_ALLOC_FAILED band={band} stage={} exit={code} signal={sig} \
                         memory_enforced=none adopted_bands={} pending_bands={}",
                        stage.label,
                        bands - rerun.len(),
                        rerun.iter().filter(|b| !writer_done[**b]).count()
                    );
                }
                let name = Path::new(&stage.argv[0]).file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
                let arg = stage.argv.get(1).map(|a| a.to_string_lossy().into_owned()).unwrap_or_default();
                failure = Some(Fail::Run(format!("{name} {arg} {}", describe_code(code))));
                break;
            }
            phases.note(&format!("build --pfp: {} {wall:.3}s", stage.label));
            if is_writer {
                peaks[band].1 = peak_kb;
                writer_done[band] = true;
            } else {
                peaks[band].0 = peak_kb;
                let got = loop {
                    match tails_at[slot].take() {
                        Some(v) => break v,
                        None => match rx.recv() {
                            Ok((index, v)) => {
                                if let Some(cell) = tails_at.get_mut(index) {
                                    *cell = Some(v);
                                }
                            }
                            Err(_) => {
                                break Err(io::Error::new(io::ErrorKind::BrokenPipe, "band context output reader is gone"))
                            }
                        },
                    }
                };
                match got {
                    Ok(bytes) => tail_bytes[band] = Some(bytes),
                    Err(e) => {
                        failure = Some(Fail::Run(format!("{}: {e}", stage.label)));
                        break;
                    }
                }
            }
            // A BAND IS PUBLISHED THE MOMENT IT IS PROVED, not at the end of the
            // split: another band's failure then cannot cost this one its receipt,
            // and the identical command adopts it.
            if writer_done[band] {
                let Some(tail) = tail_bytes[band].take() else { continue };
                let (params, outs, inputs) = match band_spec(band) {
                    Ok(v) => v,
                    Err(fail) => {
                        failure = Some(fail);
                        break;
                    }
                };
                let at = tail_of(band);
                let published = fs::write(&at, &tail)
                    .map_err(|e| Fail::Run(format!("{}: {e}", at.display())))
                    .and_then(|()| Receipt::build(&format!("band.{band}"), &outs, &inputs, params))
                    .and_then(|r| journal.append(r));
                if let Err(fail) = published {
                    failure = Some(fail);
                    break;
                }
                eprintln!(
                    "build --pfp: BAND_PEAK band={band} rows={} ctx_kb={} writer_kb={} band_kb={}",
                    split[band].rows,
                    peaks[band].0,
                    peaks[band].1,
                    peaks[band].0 + peaks[band].1
                );
            }
        }
        if failure.is_none() && (!live.is_empty() || next_ctx < ready.len() || next_writer < chain.len()) {
            failure = Some(Fail::Run("the band driver stopped with band children outstanding".into()));
        }
        if failure.is_some() {
            for (pid, _, _) in live.iter() {
                unsafe { libc::kill(*pid, libc::SIGKILL) };
            }
            for (pid, _, _) in live.drain(..) {
                let mut status: libc::c_int = 0;
                unsafe { libc::waitpid(pid, &mut status, 0) };
            }
        }
        drop(tx);
        // The measurement the independence claim rests on: one peak per BAND CHILD
        // from its own rusage, and their sum against the declared total.
        let ran: Vec<usize> = rerun.clone();
        let sum_kb: u64 = ran.iter().map(|&b| peaks[b].0 + peaks[b].1).sum();
        let max_band_kb: u64 = ran.iter().map(|&b| peaks[b].0 + peaks[b].1).max().unwrap_or(0);
        eprintln!(
            "build --pfp: BAND_MEMORY bands={bands} concurrency={} per_child_share={} total_grant={mem} \
             max_band_kb={max_band_kb} band_peak_sum_kb={sum_kb}",
            plan.concurrent, plan.per_child
        );
        if let Some(fail) = failure {
            phases.report_failure(&fail);
            return Err(fail);
        }
    }
    // The trailer joins the K context partials; it is a sub-stage of its own so an
    // adopted band's unchanged partial does not pay the merge again.
    let trailer = tmp.join("trailer");
    if !band_stage_adopt(journal, "band-trailer", &band_params, tmp) {
        let merged_at = Instant::now();
        let mut tail_files = Vec::new();
        let mut tail_inputs = Vec::new();
        for band in 0..bands {
            let tail = tail_of(band);
            tail_inputs.push((tail.clone(), sha256_file(&tail)?));
            tail_files.push(tail);
        }
        merge_trailers(&tail_files, &trailer)?;
        phases.note(&format!("build --pfp: trailers {:.3}s", merged_at.elapsed().as_secs_f64()));
        journal.append(Receipt::build("band-trailer", &[trailer.clone()], &tail_inputs, band_params.clone())?)?;
    }
    // The assembler never clobbers, so the container it is about to rebuild is
    // unlinked here. It is a scratch artifact: the operator's file at -o is a
    // HARD LINK to this inode, and dropping this name leaves that link intact.
    let _ = fs::remove_file(index);
    let mut assemble = vec![tool(tools, "xsa_finish"), "--assemble".into(), path_arg(index)];
    for band in 0..bands {
        assemble.push(path_arg(&frag(band)));
    }
    for band in 0..bands {
        assemble.push("--carry".into());
        assemble.push(path_arg(&carry_out(band)));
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
    // THE MEMORY IS DISCOVERED, NOT DECLARED. `-m` is optional: without it each
    // stage asks the box what it can give at the moment that stage starts
    // (three quarters of MemAvailable, and of a cgroup memory.max when one exists),
    // because availability moves during a long run. An explicit -m is an upper
    // bound the stages respect, never a required declaration. Note what is NOT here:
    // no multiple of the input length and no bytes-per-position constant. The
    // indivisible two-symbol cell needs slots proportional to the dictionary, not to
    // n (a 1 GB Pile slice needs ~13x n), so a predicted default would be wrong by
    // an order of magnitude on exactly the corpora we care about.
    let grant = Grant(a.sort_memory);
    let workers = a.threads.to_string();
    // Logical planning, NOT a filesystem quota. Include the open key/inverse
    // pair, bitmap, histogram and room for allocation rounding on native files.
    let budget = 65536.max(2 * n);
    let reserve = 16384.max(n / 8);
    let publish_parent = match a.output.parent() {
        Some(p) if !p.as_os_str().is_empty() => p.to_path_buf(),
        _ => PathBuf::from("."),
    };
    // THE SCRATCH IS THE OUTPUT'S OWN FILESYSTEM. A bare invocation names no scratch
    // path: -o's directory is derived, and the product is published into it by hard
    // link, so the scratch and the product are one filesystem by construction rather
    // than by a declaration the operator has to make correctly.
    let tmp_parent = a.tmpdir.clone().unwrap_or_else(|| publish_parent.clone());
    // This path never resumes or imports experimental finish settings.
    std::env::remove_var("XSA_FINISH_SPOOL");
    let tools = match std::env::var_os("XSA_PFP_TOOLS") {
        Some(dir) => PathBuf::from(dir),
        None => crate::bundle::resolve()?,
    };
    let exe = std::env::current_exe().map_err(|e| format!("current executable: {e}"))?;

    let tmp = scratch_dir(&tmp_parent, &raw, &a.docs_map, &a.output, a.bands);
    fs::create_dir_all(&tmp).map_err(|e| format!("scratch {}: {e}", tmp.display()))?;
    let _scratch_lock = lock_scratch(&tmp)?;
    RESUME_VERBOSE.store(a.verbose, Ordering::Relaxed);
    // WHAT THE SCRATCH HAS, read from the filesystem itself (statvfs), not predicted
    // from the knobs: `free` is what an unprivileged writer can still write there,
    // `used` is what this scratch already holds (a resume's adopted stages), and
    // `projected` is the logical cap the columns and the v10 bitmap are priced at
    // below. A scratch shorter than its projection does not refuse - the stages spill,
    // refine and shrink instead - because only the filesystem is genuinely unable to
    // adapt: an ENOSPC is the refusal.
    let free = free_bytes(&tmp).unwrap_or(0);
    let used = crate::scratchgov::sample(&tmp).live();
    resume_note(&format!(
        "PFP_SCRATCH free={free} used={used} projected={budget} path={}",
        tmp.display()
    ));
    if free < budget {
        resume_note(&format!(
            "PFP_SCRATCH_SHORT free={free} projected={budget} note=stages spill/shrink; only ENOSPC refuses"
        ));
    }
    let cols = tmp.join("columns");
    fs::create_dir_all(&cols).map_err(|e| format!("{}: {e}", cols.display()))?;
    let tape = cols.join("parse.u64");
    let refs = cols.join("phrases.ref");
    let hist = cols.join("histogram");
    let inv = cols.join("inverse");
    // The product is built INSIDE the scratch and hard-linked to -o, so a re-run
    // rewrites the bytes the next attempt adopts, never the operator's file.
    let index = tmp.join("index");
    // The columns are this route's resume spools: with this set, the row producer
    // keeps parse.u64/phrases.ref/inverse instead of unlinking them, so re-running
    // one stage never has to re-parse the corpus to get its own input back.
    std::env::set_var("XSA_PFP_KEEP_COLUMNS", "1");

    let journal_at = tmp.join("checkpoint.journal");
    let (mut journal, stale) = Journal::open(&journal_at, a.no_resume)?;
    for path in &stale {
        let _ = fs::remove_file(path);
    }
    if a.no_resume {
        resume_note(&format!("RESUME_DISCARDED journal={} stage_outputs={}", journal_at.display(), stale.len()));
        // The mid-stage emit record is not a receipt, so `Journal::open` cannot name
        // it: --no-resume discards it here.
        let _ = fs::remove_file(tmp.join(PFP_EMIT_CHECKPOINT));
    }
    let raw_id = sha256_file(&raw)?;
    let map_seps = a.docs_map.join("seps.bin");
    let map_id = sha256_file(&map_seps)?;
    let sa_stride = sa_stride()?;

    let parse_out = vec![tape.clone(), refs.clone(), hist.clone()];
    let rank_out = vec![inv.clone()];
    // What the emit stage's receipt names. On the band route that is the whole
    // assembled container AND every band's finished fragment and the merged
    // trailer: a fragment that is gone is what makes the stage re-run, and it is
    // band_product's own per-band receipts that then decide which bands really do.
    let emit_out = match a.bands > 1 {
        false => vec![index.clone()],
        true => {
            let mut outs = vec![index.clone()];
            for band in 0..a.bands {
                outs.push(band_fragment_dir(&tmp, band).join("group"));
            }
            outs.push(tmp.join("trailer"));
            outs
        }
    };
    let emit_name = if a.bands > 1 { "bands" } else { "emit" };
    // Only what changes the bytes is recorded. The memory grant and the thread
    // count are absent on purpose: they change the schedule, not the product, so
    // reissuing with a different -m or -j adopts the same stage outputs.
    let no_params: Vec<(String, String)> = Vec::new();
    let emit_params = vec![
        ("bands".to_string(), a.bands.to_string()),
        ("sa_stride".to_string(), sa_stride.to_string()),
    ];

    let index_name = index.to_string_lossy().into_owned();
    let product_at_output = match fs::symlink_metadata(&a.output) {
        Err(_) => None,
        Ok(_) => {
            let recorded = journal
                .last(emit_name)
                .and_then(|r| r.outputs.iter().find(|o| o.0 == index_name).map(|o| o.1.clone()));
            let have = sha256_file(&a.output)?;
            match recorded {
                Some(sha) if sha == have => Some(have),
                _ => {
                    return Err(Fail::Usage(format!(
                        "output exists: {} (this scratch records no identical product; refusing to overwrite it - \
                         give a new -o, or --no-resume to discard the scratch)",
                        a.output.display()
                    )))
                }
            }
        }
    };

    let errors = fs::OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(true)
        .open(tmp.join("errors.log"))
        .map_err(|e| format!("create stage log: {e}"))?;
    let log = match a.verbose {
        true => Log::Inherit,
        false => Log::File(errors.try_clone().map_err(|e| format!("duplicate stage log: {e}"))?),
    };
    let mut phases = Phases { verbose: a.verbose, log, errors: if a.verbose { None } else { Some(errors) } };

    let start = Instant::now();
    // What does the filesystem already prove? One verdict per stage, taken in plan
    // order and AFTER the previous stage has settled, because a stage's inputs are
    // the bytes its producer just wrote: a parse that re-derives identical columns
    // leaves the rank receipt true, and a parse whose bytes differ names them
    // (RESUME_INPUT_CHANGED) and takes the rank and the row producer with it.
    let parse_ok = match journal.verdict("parse", &no_params, &tmp) {
        Ok(()) => {
            report_adopt(&journal, "parse");
            true
        }
        Err(why) => {
            report_rerun("parse", &why);
            false
        }
    };
    if !parse_ok {
        // A re-run never inherits the bytes of the attempt it replaces: pfp_parse
        // (rightly) refuses a column directory that is not empty, so the whole
        // directory is retired rather than its three recorded files.
        fs::remove_dir_all(&cols).map_err(|e| format!("{}: {e}", cols.display()))?;
        fs::create_dir_all(&cols).map_err(|e| format!("{}: {e}", cols.display()))?;
        phases.run(
            "parse",
            &[vec![
                tool(&tools, "pfp_parse"),
                path_arg(&raw),
                path_arg(&cols),
                workers.clone().into(),
                grant.at("parse").to_string().into(),
                // The parse owns the scratch alone: the key/inverse pair and the v10
                // bitmap the reserve is for do not exist yet. Grant it the whole 2 N
                // cap and let it price its own peak composition (spilled runs and
                // columns are live together) instead of inventing a fit check here.
                budget.to_string().into(),
            ]],
        )?;
        journal.append(Receipt::build("parse", &parse_out, &[(raw.clone(), raw_id.clone())], no_params.clone())?)?;
    }
    // The bitmap can open before the row producer retires its inputs.
    let bitmap = (n + 8) / 8;
    let tape_len = file_len(&tape)?;
    let refs_len = file_len(&refs)?;
    if 2 * tape_len + refs_len + 2048 + bitmap > budget - reserve {
        return Err(Fail::Run("PFP columns, inverse and v10 bitmap exceed scratch budget".into()));
    }
    let rank_ok = match journal.verdict("rank", &no_params, &tmp) {
        Ok(()) => {
            report_adopt(&journal, "rank");
            true
        }
        Err(why) => {
            report_rerun("rank", &why);
            false
        }
    };
    if !rank_ok {
        for path in &rank_out {
            let _ = fs::remove_file(path);
        }
        let free = budget - reserve - tape_len - refs_len - file_len(&hist)?;
        rank_tape(&mut phases, &tools, &tape, refs_len / 24, &inv, &workers, grant.at("rank"), free, 1)?;
        let ins = vec![(tape.clone(), sha256_file(&tape)?), (refs.clone(), sha256_file(&refs)?)];
        journal.append(Receipt::build("rank", &rank_out, &ins, no_params.clone())?)?;
    }
    let prepared = start.elapsed().as_secs_f64();
    // pfp_rows closes its inputs before opening its posting file. Count the
    // histogram and simultaneous chi bitmap.
    let cap = budget - reserve - 2048 - bitmap;
    let emit_ok = match journal.verdict(emit_name, &emit_params, &tmp) {
        Ok(()) => {
            report_adopt(&journal, emit_name);
            true
        }
        Err(why) => {
            report_rerun_emit(emit_name, &why);
            false
        }
    };
    // The bytes this stage reads, by sha. Both routes record them, and the band
    // route hands them to `band-rows`, because a row split is only as good as the
    // columns it was ordered from.
    let emit_ins = vec![
        (raw.clone(), raw_id.clone()),
        (map_seps.clone(), map_id.clone()),
        (hist.clone(), sha256_file(&hist)?),
        (tape.clone(), sha256_file(&tape)?),
        (refs.clone(), sha256_file(&refs)?),
        (inv.clone(), sha256_file(&inv)?),
    ];
    if !emit_ok {
        if a.bands > 1 {
            // NOTHING is retired wholesale here: the row split, the carries, each
            // finished band and the trailer are separate sub-stage receipts, and
            // retiring them would throw away exactly the work adoption exists to
            // keep. `band_product` re-runs only what the scratch no longer proves,
            // and `--no-resume` (which discards the journal and the outputs it
            // names) is what makes it start over.
            band_product(
                &mut phases,
                &mut journal,
                &tools,
                &exe,
                &raw,
                &a.docs_map,
                &hist,
                &tmp,
                &index,
                a.bands,
                a.band_concurrency,
                a.band_memory,
                &workers,
                grant.at("bands"),
                cap,
                sa_stride,
                &emit_ins,
            )?;
        } else {
            let keep: Vec<&str> = PFP_COLUMNS.to_vec();
            retire_working_set(&tmp, &keep)?;
            // EMIT AND FINISH IN ONE PASS. Emit's product is the ordered row stream
            // and the container writer consumes it exactly once, so the stream is
            // piped from the producer's stdout into the writer's stdin: no copy of it
            // is ever written to the scratch. The container being filled is the only
            // durable artifact, and the stage's mid-way record is METADATA ONLY - one
            // fsynced line per committed range boundary (range, rows, seam), tens of
            // kilobytes at 100 GB instead of 12 bytes per ordered row.
            //
            // A break inside this stage therefore still re-runs it: the record names a
            // position, not a durable prefix of the container (`durable=none` in the
            // line), because naming one needs the container writer to append, fsync,
            // record `container_offset` + the prefix's sha256 and truncate-and-continue
            // on reissue. What the writer holds in memory at a range boundary, and why
            // m5 and m11/m12/m13 block that, is written above `finish_row_stream` in
            // xsa/runtime/bit6/stream_finish.hpp. Bands (-K>=2) bound a break to one
            // band in the meantime.
            let checkpoint = tmp.join(PFP_EMIT_CHECKPOINT);
            let _ = fs::remove_file(&checkpoint);
            resume_note(&format!(
                "RESUME_EMIT_ONE_PASS rows={} checkpoint={} row_bytes_on_disk=0 durable_prefix=none",
                n + 1,
                checkpoint.display()
            ));
            phases.run(
                emit_name,
                &[
                    vec![
                        tool(&tools, "pfp_rows"),
                        path_arg(&raw),
                        path_arg(&cols),
                        workers.clone().into(),
                        grant.at("emit").to_string().into(),
                        cap.to_string().into(),
                        "--checkpoint".into(),
                        path_arg(&checkpoint),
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
        journal.append(Receipt::build(emit_name, &emit_out, &emit_ins, emit_params.clone())?)?;
        // The mid-stage record is a position, not a product: once the receipt names
        // the container it has no further use beyond reporting how far emit got.
        if a.bands == 1 {
            let _ = fs::remove_file(tmp.join(PFP_EMIT_CHECKPOINT));
        }
    }
    drop(phases);
    // The product this plan builds, by its own bytes.
    let product = sha256_file(&index)?;
    match product_at_output {
        Some(have) if have == product => {
            resume_note(&format!("BUILD_ALREADY_DONE container={product} path={}", a.output.display()));
        }
        Some(have) => {
            // The file at -o is somebody's product, but not this plan's: the input
            // changed (the refusal above named it), so the stale bytes are refused
            // rather than overwritten.
            return Err(Fail::Run(format!(
                "OUTPUT_DIFFERS path={} product_sha256={product} current_sha256={have} (this plan builds a \
                 different product than the file at -o; refusing to overwrite it - give a new -o)",
                a.output.display()
            )));
        }
        None => {
            // Same filesystem, atomic no-replace. No partial product at the public
            // name, even if an upstream worker fails after emitting its last packet.
            fs::hard_link(&index, &a.output).map_err(|e| {
                format!(
                    "publish {} from {}: {e} (the product is published by link, so -T must be on the output's \
                     filesystem)",
                    a.output.display(),
                    index.display()
                )
            })?;
            fsync_dir(&publish_parent)?;
            resume_note(&format!("BUILD_DONE container={product} path={}", a.output.display()));
        }
    }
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
