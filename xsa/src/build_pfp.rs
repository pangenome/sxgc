//! `xsa build --pfp`: fresh construction, orchestrated natively in this process.
//! Rows flow through bounded Unix pipes; the only bytes following the rows are
//! the two metadata members. The stages are the bundled binaries; nothing in
//! this path is interpreted (no Python orchestrator, no script in the bundle).
pub mod census;
pub(crate) mod columns;
mod forward;
mod m20;
mod typed;
use crate::{ctx, die, docstarts};
use crate::symbol_pfp::{run_pfp_chain_level, ChildParse, PfpChainHost};
use std::ffi::OsString;
use std::fs::{self, File};
use std::io::{self, Read, Seek, SeekFrom, Write};
use std::os::fd::{FromRawFd, OwnedFd};
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdout, Command as Process, Stdio};
use std::sync::atomic::{AtomicBool, AtomicI32, Ordering};
use std::sync::mpsc;
use std::time::Instant;
use sha2::{Digest, Sha256};

// Accepted worker and shard counts. The lane arrays themselves are dynamic;
// these are resource guards. Keep in sync with runtime/lane_limit.hpp: 256
// lanes reserve 512 MiB of rank-view budget, 2 GiB of virtual thread stacks,
// and O(K) transport buffers/descriptors. Wide Marks bitmaps are a separate
// capacity problem, not a reason to silently cap K at 64.
const MAX_WORKERS: usize = 256;
const MAX_SHARDS: usize = 256;

pub const USAGE: &str = "xsa build RAW --docs-map DIR -o INDEX [-T TMPDIR] [-j THREADS] [-m SORT_MEMORY] [--no-resume]\n       xsa build --pfp RAW --docs-map DIR -o INDEX [same PFP options]   (accepted compatibility alias; PFP is the default)\n       xsa build --agc ARCHIVE -o INDEX [PFP options]\n       xsa build --input FILE -o INDEX.sxi2 [PFP options]   (one document: the file's bytes verbatim)\n       xsa build --input DIR -o INDEX.sxi2 [PFP options]    (one document per regular file, ascending file-name byte order)\n       xsa build --dataset DIR -o INDEX.sxi2 [PFP options] (a validated canonical dataset dir)";

const HELP: &str = "\
usage: xsa build [-h] [--input RAW] --docs-map DIR -o INDEX [-T DIR] [-j N]
                       [-m SIZE] [-v] [RAW]

       xsa build --pfp [-h] [--input RAW] --docs-map DIR -o INDEX [-T DIR] [-j N]
                       [-m SIZE] [-v] [RAW]
                       (PFP is the default; --pfp is accepted for compatibility)

       xsa build --agc ARCHIVE -o INDEX [-T DIR] [-j N] [-m SIZE] [--shards N] [-v]
                       (non-raw compatibility adapter only; not a raw build type)

Build a document-aware v10 suffix index by prefix-free parsing.

positional arguments:
  RAW                   raw corpus

options:
  -h, --help            show this help message and exit
  --pfp                 selects this route (already the default; accepted for
                        compatibility).  Every RAW build runs the compiled
                        boundary-fragment range-native fast stack with the W47
                        one-expansion, compressed-chi, lookahead, paged-route and
                        wide-lane defaults, with no environment gate or internal
                        flag.  Explicit legacy controls (--shards/--scanners/
                        --consumers, --naming=typed, XSA_M20_LOOKUPS) are refused
                        by name for raw builds; only the --agc/--dataset/--input
                        compatibility adapters retain the legacy row pipe.
  --agc ARCHIVE         decode corpus.bin, seps.bin and names.tsv in scratch, then
                        build by PFP; supplies its own document map
  --input RAW           raw corpus instead of positional RAW
  --dataset DIR         build from a canonical dataset dir (corpus.bin, seps.bin,
                        names.tsv, MANIFEST.json): all four pieces are validated
                        against the manifest, then the unchanged PFP path runs
  --input FILE          with NO --docs-map: ONE document, the file's bytes
                        verbatim, name = basename, seps = [0]; no other ceremony
  --input DIR           with NO --docs-map: one document per regular file,
                        concatenated in ascending file-name BYTE order ('10' <
                        '2' < 'a'); depth 1 only: subdirectories, symlinks and
                        empty files are refused by name; names = file names.
                        Both lanes materialize the dataset in the scratch and
                        then run this same PFP path; plain bytes are the default
                        interpretation and no bytes are ever sniffed
  --docs-map DIR        XSEP map of the corpus (or of the same stream before
                        prefix truncation); the explicit raw contract with --pfp;
                        refused with --input FILE/DIR or --dataset (two sources
                        of document truth). When the map carries names.tsv, embed its
                        indexed names as m16; its count must match m15. No
                        names.tsv means no m16 on the explicit raw route.
  -o, --output INDEX    new index; never overwrites
  -T, --tmpdir, --scratch DIR
                        scratch parent (default: the -o directory, so the scratch
                        and the product are one filesystem; -v journals its
                        statvfs as PFP_SCRATCH free= used= projected=)
  -j, --threads N       worker/lane width (default: up to 4 for legacy stages;
                        the range-native default scales with corpus size up to
                        min(CPU affinity, 256), and the ordinary raw prep stages
                        scale with corpus size up to 32; 1..=256, limited by CPU
                        affinity)
  -m, --sort-memory SIZE
                        sort array budget, not total RSS (default: what the box
                        can give at THAT STAGE'S start - 3/4 of MemAvailable, and
                        of a cgroup memory.max when one exists; an explicit size
                        is an upper bound the stages respect, never a required
                        declaration)
  --vocab=buckets       experimental source/destination range-bucket vocab writer
  --naming=typed        retired legacy row-pipe naming for RAW builds (refused by
                        name); kept only for non-raw compatibility adapters
  --typed-scratch SIZE   typed-only scratch grant (default: max(65536, 2*RAW));
                        does not increase rank, rows or finish grants
  --naming=hash-split   experimental byte-phrase naming; ID recursion is unchanged
  --consumers C         retired legacy row-pipe control for RAW builds (refused by
                        name; non-raw compatibility adapters only)
  --scanners K          retired legacy row-pipe control for RAW builds (refused by
                        name; non-raw compatibility adapters only)
  --shards N            retired legacy row/shard control for RAW builds (refused by
                        name; non-raw compatibility adapters only)
  --range-summaries     retired legacy row/shard control for RAW builds (refused by
                        name; non-raw compatibility adapters only)
  --shard-concurrency C requested shard slots for grant division
                        (1..=256, C <= N, default: N); requires --shards N > 1;
                        the carry chain allows one group in flight
  --shard-memory SIZE   for --shards above 1: the memory share of ONE shard
                        child, overriding -m/C (which is the default). It can only
                        lower the concurrency: the driver refuses with numbers
                        rather than let C x share exceed -m
  -K, --bands N         DEPRECATED spelling of --shards; accepted, and warns once
  --band-concurrency C  DEPRECATED spelling of --shard-concurrency
  --band-memory SIZE    DEPRECATED spelling of --shard-memory
  --allow-stale-source  accept a checkout source digest mismatch and journal both digests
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

enum Source {
    Raw { corpus: PathBuf, docs_map: PathBuf },
    Agc(PathBuf),
    /// `--dataset DIR`: a pre-built canonical dataset, validated against its
    /// manifest before anything is built.
    Dataset(PathBuf),
    /// `--input FILE` with no --docs-map: one document, the file's bytes.
    InputFile(PathBuf),
    /// `--input DIR` with no --docs-map: one document per regular file.
    InputDir(PathBuf),
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Naming { Shipped, HashSplit, Typed }

struct Options {
    source: Source,
    output: PathBuf,
    tmpdir: Option<PathBuf>,
    threads: usize,
    threads_explicit: bool,
    sort_memory: Option<u64>,
    bands: usize,
    explicit_shards: bool,
    consumers: Option<usize>,
    scanners: Option<usize>,
    naming: Naming,
    typed_scratch: Option<u64>,
    bucket_vocab: bool,
    band_concurrency: Option<usize>,
    band_memory: Option<u64>,
    range_summaries: bool,
    verbose: bool,
    no_resume: bool,
    allow_stale_source: bool,
}

/// The ordinary single-stream build route.  The compiled boundary-fragment
/// range-native executor is the unconditional production builder for `xsa build
/// RAW --docs-map MAP`; the legacy row pipe remains only for the non-raw input
/// adapters that cannot enter the column route directly.
#[derive(Clone, Copy, PartialEq, Eq)]
enum BuildRoute {
    RangeFragment,
    Legacy,
}

/// Default range geometry (W56 promotion of the W47 width-256 stack).
///
/// The adaptive formula is unchanged in shape but the lane cap is raised from
/// 64 to min(affinity, 256).  The requested range count follows corpus size
/// (one range per 6.25 MB, capped at 512 so large corpora have enough fine
/// work items to balance the lane batch schedule and fit one range's ordered
/// slots in a lane arena), but it is an upper bound: the helper clamps it to
/// the Route job count and the coordinator adopts that actual count from the
/// plan.  Small archives therefore stay small (`groups=1`, `workers<=4`,
/// `lanes=1`); 100 GB on a 256-vCPU host selects 512 groups, 256 workers and
/// 256 lanes.  The grant is the operator's `-m` upper bound (or the box grant)
/// capped at 1 GiB per lane.
///
/// The Route target request is ~a hundred ordered jobs per corpus, capped at
/// 100,000,000 (the W47 request); the helper clamps the effective target to
/// 3/4 of the lane slot capacity (RANGE_NATIVE_PLAN_CAPACITY), so a band
/// always fits a lane arena and Route refinement does not take the deep
/// multiword path just above an artificial 10 MiB ceiling on large corpora.
///
/// Without an explicit `-j`, the range-native worker team and lane pool scale
/// with the planned range count and the CPU affinity, bounded by the fixed
/// min(affinity, 256) cap: `workers = clamp(max(4, groups), 1, min(affinity,
/// 256))` and `lanes = min(groups, workers, min(affinity, 256))`.  An explicit
/// `-j N` sets the worker team and the lane width together (still bounded by
/// the range count and the min(affinity, 256) cap).  The per-lane grant stays
/// the fixed budget (`min(-m or box grant, 1 GiB)`), so the pool memory is
/// bounded by `lanes * grant <= 256 GiB` and is never corpus-proportional
/// anonymous RAM.
const RANGE_FRAGMENT_BYTES_PER_GROUP: u64 = 6_250_000;
const RANGE_FRAGMENT_MAX_GROUPS: u64 = 512;
const RANGE_FRAGMENT_MAX_LANES: u64 = 256;
const RANGE_FRAGMENT_TARGET_DIVISOR: u64 = 100;
const RANGE_FRAGMENT_MIN_TARGET: u64 = 1 << 20;
const RANGE_FRAGMENT_MAX_TARGET: u64 = 100_000_000;
const RANGE_FRAGMENT_GRANT_CAP: u64 = 1 << 30;

struct RangeFragmentGeometry {
    groups: u64,
    lanes: u64,
    workers: u64,
    grant: u64,
    target: u64,
}

fn range_fragment_default_workers(groups: u64, cpus: usize) -> u64 {
    let cap = RANGE_FRAGMENT_MAX_LANES.min(cpus.max(1) as u64);
    groups.max(4.min(cap)).min(cap)
}

fn range_fragment_lanes(groups: u64, workers: u64, cpus: usize) -> u64 {
    let cap = RANGE_FRAGMENT_MAX_LANES.min(cpus.max(1) as u64);
    groups.min(workers).min(cap)
}

// Prep stages (parse, recursive ID parse, rank/lift, vocab) are bounded short
// stages beside the range-native helper. Their team scales with corpus size
// like the range geometry, but caps at 32: a wider prep team measured worse
// on a shared host (barrier spin) while 16-32 held the best wall/CPU balance.
const PREP_WORKERS_MAX: u64 = 32;

fn prep_default_workers(n: u64, cpus: usize) -> usize {
    let groups = (n / RANGE_FRAGMENT_BYTES_PER_GROUP).clamp(1, RANGE_FRAGMENT_MAX_GROUPS);
    let cap = PREP_WORKERS_MAX.min(cpus.max(1) as u64);
    groups.max(4.min(cap)).min(cap) as usize
}

fn range_fragment_geometry(n: u64, threads: usize, threads_explicit: bool, cpus: usize, grant: &Grant) -> RangeFragmentGeometry {
    let groups = (n / RANGE_FRAGMENT_BYTES_PER_GROUP).clamp(1, RANGE_FRAGMENT_MAX_GROUPS);
    let workers = if threads_explicit {
        threads.max(1) as u64
    } else {
        range_fragment_default_workers(groups, cpus)
    };
    RangeFragmentGeometry {
        groups,
        lanes: range_fragment_lanes(groups, workers, cpus),
        workers,
        grant: grant.at("emit").min(RANGE_FRAGMENT_GRANT_CAP),
        target: ((n + 1) / RANGE_FRAGMENT_TARGET_DIVISOR)
            .clamp(RANGE_FRAGMENT_MIN_TARGET, RANGE_FRAGMENT_MAX_TARGET),
    }
}

fn select_build_route(a: &Options, raw_source: bool, mode_requested: bool) -> Result<(BuildRoute, &'static str), Fail> {
    // Non-raw adapters (--agc/--dataset/--input FILE|DIR) materialize a dataset
    // and retain the compatibility row pipe; they are not a selectable raw build
    // type.  Every raw build is the range-native fast stack.
    if !raw_source { return Ok((BuildRoute::Legacy, "source_not_raw")); }
    if a.explicit_shards || a.bands > 1 {
        return Err(Fail::Run("raw builds run the unconditional range-native fast stack; --shards/--bands selects the retired legacy row pipe".into()));
    }
    if a.range_summaries {
        return Err(Fail::Run("raw builds run the unconditional range-native fast stack; --range-summaries selects the retired legacy row pipe".into()));
    }
    if a.scanners.is_some() {
        return Err(Fail::Run("raw builds run the unconditional range-native fast stack; --scanners selects the retired legacy row pipe".into()));
    }
    if a.consumers.is_some() {
        return Err(Fail::Run("raw builds run the unconditional range-native fast stack; --consumers selects the retired legacy row pipe".into()));
    }
    if mode_requested {
        return Err(Fail::Run("raw builds run the unconditional range-native fast stack; explicit XSA_M20_LOOKUPS selects the retired legacy row pipe".into()));
    }
    if a.naming == Naming::Typed {
        return Err(Fail::Run("raw builds run the unconditional range-native fast stack; --naming=typed selects the retired legacy row pipe".into()));
    }
    Ok((BuildRoute::RangeFragment, "default"))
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
/// is the journal: adoption requires a checked receipt for this invocation.
struct Journal {
    at: PathBuf,
    receipt: Vec<Receipt>,
    fused_pending: bool,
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
        let path_text = |p: &Path| p.to_str().map(str::to_owned).ok_or_else(|| format!("{name}: non-UTF-8 receipt path: {p:?}"));
        // Independent outputs hash concurrently: each file still contributes its
        // own exact path/sha/size, in receipt order.
        let entries: Vec<(String, String, u64)> = if outputs.len() > 1 {
            let hashed: Result<Vec<Result<(String, String, u64), Fail>>, Fail> = std::thread::scope(|scope| {
                let handles: Vec<_> = outputs
                    .iter()
                    .map(|path| {
                        let path_text = &path_text;
                        scope.spawn(move || {
                            let size = file_len(path)?;
                            let sha = sha256_file(path)?;
                            Ok((path_text(path)?, sha, size))
                        })
                    })
                    .collect();
                handles
                    .into_iter()
                    .map(|h| h.join().map_err(|_| Fail::Run(format!("{name}: output hash thread panicked"))))
                    .collect::<Result<Vec<_>, Fail>>()
            });
            hashed?.into_iter().collect::<Result<Vec<_>, Fail>>()?
        } else {
            outputs
                .iter()
                .map(|path| {
                    let size = file_len(path)?;
                    Ok((path_text(path)?, sha256_file(path)?, size))
                })
                .collect::<Result<Vec<_>, Fail>>()?
        };
        Ok(Receipt {
            name: name.to_string(),
            inputs: inputs.iter().map(|(p, s)| Ok((path_text(p)?, s.clone()))).collect::<Result<_, String>>()?,
            outputs: entries,
            params,
        })
    }
    /// Build a receipt for the single output whose exact digest the invoking
    /// producer just computed and whose metadata still names those bytes.
    fn build_verified_single_output(name: &str, outputs: &[PathBuf], inputs: &[(PathBuf, String)],
                                    params: Vec<(String, String)>, sha: &str, bytes: u64) -> Result<Receipt, Fail> {
        let path_text = |p: &Path| p.to_str().map(str::to_owned).ok_or_else(|| format!("{name}: non-UTF-8 receipt path: {p:?}"));
        let entries = outputs.iter().map(|path| Ok((path_text(path)?, sha.to_string(), bytes)))
            .collect::<Result<Vec<_>, String>>()?;
        Ok(Receipt {
            name: name.to_string(),
            inputs: inputs.iter().map(|(p, s)| Ok((path_text(p)?, s.clone()))).collect::<Result<_, String>>()?,
            outputs: entries,
            params,
        })
    }
    fn line(&self) -> String {
        // The sixth column distinguishes encoded fields from literal legacy '%'.
        let enc = |v: &str| {
            v.replace('%', "%25")
                .replace(';', "%3B")
                .replace('|', "%7C")
                .replace('=', "%3D")
                .replace('\t', "%09")
                .replace('\r', "%0D")
                .replace('\n', "%0A")
        };
        format!(
            "PFP_STAGE\t{}\t{}\t{}\t{}\tv2",
            enc(&self.name),
            self.params.iter().map(|(k, v)| format!("{}={}", enc(k), enc(v))).collect::<Vec<_>>().join(";"),
            self.inputs.iter().map(|(p, s)| format!("{s}|{}", enc(p))).collect::<Vec<_>>().join(";"),
            self.outputs.iter().map(|(p, s, z)| format!("{s}|{z}|{}", enc(p))).collect::<Vec<_>>().join(";")
        )
    }
    fn parse(text: &str) -> Option<Receipt> {
        let f: Vec<_> = text.split('\t').collect();
        let encoded = match f.as_slice() {
            ["PFP_STAGE", _, _, _, _, "v2"] => true,
            ["PFP_STAGE", _, _, _, _] => false,
            _ => return None,
        };
        let dec = |v: &str| -> Option<String> {
            if !encoded {
                return Some(v.to_owned());
            }
            let mut bytes = v.bytes();
            let mut out = Vec::new();
            while let Some(b) = bytes.next() {
                out.push(if b == b'%' {
                    u8::from_str_radix(std::str::from_utf8(&[bytes.next()?, bytes.next()?]).ok()?, 16).ok()?
                } else {
                    b
                });
            }
            String::from_utf8(out).ok()
        };
        let hash = |s: &str| (s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit())).then(|| s.to_owned());
        let items = |i: usize| (!f[i].is_empty()).then_some(f[i]).into_iter().flat_map(|field| field.split(';'));
        let r = Receipt {
            name: dec(f[1])?,
            params: items(2)
                .map(|v| {
                    let (k, v) = v.split_once('=')?;
                    Some((dec(k)?, dec(v)?))
                })
                .collect::<Option<_>>()?,
            inputs: items(3)
                .map(|v| {
                    let (h, p) = v.split_once('|')?;
                    Some((dec(p)?, hash(h)?))
                })
                .collect::<Option<_>>()?,
            outputs: items(4)
                .map(|v| {
                    let (h, v) = v.split_once('|')?;
                    let (z, p) = v.split_once('|')?;
                    Some((dec(p)?, hash(h)?, z.parse().ok()?))
                })
                .collect::<Option<_>>()?,
        };
        let mut keys = std::collections::HashSet::new();
        if r.name.is_empty()
            || r.params.iter().any(|(k, _)| k.is_empty() || !keys.insert(k))
            || r.inputs.iter().any(|(p, _)| p.is_empty())
            || r.outputs.iter().any(|(p, _, _)| p.is_empty())
        {
            return None;
        }
        Some(r)
    }
}

impl Journal {
    fn read(at: &Path) -> Result<(Vec<Receipt>, bool), Fail> {
        let text = match fs::read_to_string(at) {
            Ok(text) => text,
            Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok((Vec::new(), false)),
            Err(e) => return Err(format!("{}: {e}", at.display()).into()),
        };
        let mut receipts = Vec::new();
        let mut pending = false;
        for (i, line) in text.split_inclusive('\n').enumerate() {
            if line.starts_with("PFP_BEGIN") {
                if line != "PFP_BEGIN\trows+emit\n" {
                    return Err(format!("RESUME_REUSE_REFUSED field=unreadable_begin journal={} line={}", at.display(), i + 1).into());
                }
                pending = true;
                continue;
            }
            if !line.starts_with("PFP_STAGE") {
                if !line.ends_with('\n') {
                    return Err(format!("RESUME_REUSE_REFUSED field=torn_journal_tail journal={} line={}", at.display(), i + 1).into());
                }
                continue;
            }
            receipts.push(line.strip_suffix('\n').and_then(Receipt::parse).ok_or_else(|| {
                format!(
                    "RESUME_REUSE_REFUSED stage={} field=unreadable_receipt journal={} line={} (use --no-resume to discard)",
                    line.split('\t').nth(1).unwrap_or("unknown").trim_end(),
                    at.display(),
                    i + 1
                )
            })?);
            if receipts.last().unwrap().name == "emit" {
                pending = false;
            }
        }
        Ok((receipts, pending))
    }
    /// Open the journal. `--no-resume` discards the previous checkpoint, exactly
    /// as the tape route does. No object from the discarded attempt is adopted.
    fn open(at: &Path, fresh: bool) -> Result<(Journal, usize), Fail> {
        if fresh {
            // Only discard inside the locked, keyed scratch. Never unlink a path
            // supplied by a damaged (or legacy, ambiguously delimited) receipt.
            let mut stale = 0;
            for e in fs::read_dir(at.parent().unwrap()).map_err(|e| e.to_string())? {
                let e = e.map_err(|e| e.to_string())?;
                if e.file_name() == "lock" {
                    continue;
                }
                let p = e.path();
                if e.file_type().map_err(|e| e.to_string())?.is_dir() { fs::remove_dir_all(&p) } else { fs::remove_file(&p) }
                    .map_err(|e| format!("{}: {e}", p.display()))?;
                stale += 1;
            }
            return Ok((Journal { at: at.to_owned(), receipt: Vec::new(), fused_pending: false }, stale));
        }
        let (receipt, fused_pending) = Self::read(at)?;
        Ok((Journal { at: at.to_owned(), receipt, fused_pending }, 0))
    }
    fn last(&self, name: &str) -> Option<&Receipt> {
        if let Some(r) = self.receipt.iter().rev().find(|r| r.name == name) {
            return Some(r);
        }
        let old = pre_rename_label(name)?;
        let r = self.receipt.iter().rev().find(|r| r.name == old)?;
        resume_note(&format!("RESUME_LEGACY_LABEL stage={name} receipt={old} reason=scratch_written_before_the_shards_rename"));
        Some(r)
    }
    fn append(&mut self, r: Receipt) -> Result<(), Fail> {
        self.append_with_note(r, "")
    }
    fn append_with_note(&mut self, r: Receipt, note: &str) -> Result<(), Fail> {
        // One line per stage, published and fsynced before the next stage consumes
        // its output: a torn tail is never read as a receipt by `Receipt::parse`.
        let line = r.line();
        let mut f = fs::OpenOptions::new().create(true).append(true).open(&self.at).map_err(|e| format!("{}: {e}", self.at.display()))?;
        f.write_all(format!("{note}{line}\n").as_bytes()).map_err(|e| format!("{}: {e}", self.at.display()))?;
        f.sync_data().map_err(|e| format!("{}: {e}", self.at.display()))?;
        self.receipt.push(r);
        Ok(())
    }
    /// Compare the invocation's complete object lists, not just the subset
    /// a receipt happens to contain. A missing receipt is fresh work only
    /// when no output of this invocation already exists.
    fn adopt(&self, name: &str, inputs: &[(PathBuf, String)], outputs: &[PathBuf], params: &[(String, String)]) -> Result<bool, Fail> {
        let Some(r) = self.last(name) else {
            if let Some(p) = outputs.iter().find(|p| p.exists()) {
                return Err(format!("RESUME_REUSE_REFUSED stage={name} field=no_receipt path={}", p.display()).into());
            }
            return Ok(false);
        };
        // These are requested implementation/split options, not evidence of
        // corruption. A different explicit choice is a different invocation.
        let option_keys: &[&str] = match name {
            "parse" => &["naming"],
            "vocab" => &["writer"],
            "emit" | "shards" => &["m20_lookups", "shards", "sa_stride", "scanners", "range_native"],
            "rows" => &["scanners", "cut_inside_run"],
            n if n.starts_with("shard.") || n.starts_with("shard-") => &["shards", "sa_stride", "sideband"],
            _ => &[],
        };
        for &key in option_keys {
            let value =
                |p: &[(String, String)]| p.iter().find(|(k, _)| k == key || (key == "shards" && k == "bands")).map(|(_, v)| v.clone());
            let old = value(&r.params);
            let now = value(params);
            if old != now && (old.is_some() || matches!(key, "writer" | "naming" | "m20_lookups" | "scanners" | "cut_inside_run" | "sideband" | "range_native")) {
                resume_note(&format!("RESUME_OPTION_CHANGED stage={name} field={key} stored={old:?} current={now:?}"));
                return Ok(false);
            }
        }
        if matches!(name, "emit" | "shards")
            && r.params.iter().any(|(k, _)| k == "names_count") != params.iter().any(|(k, _)| k == "names_count") {
            return Ok(false); // adding/removing the optional document names member
        }
        for (p, h) in inputs {
            let old = r
                .inputs
                .iter()
                .find(|(path, _)| Path::new(path) == p)
                .ok_or_else(|| format!("RESUME_REUSE_REFUSED stage={name} field=input_unrecorded path={}", p.display()))?;
            if &old.1 != h {
                return Err(
                    format!("RESUME_INPUT_CHANGED stage={name} path={} stored_sha256={} current_sha256={h}", p.display(), old.1).into()
                );
            }
        }
        if r.inputs.len() != inputs.len() {
            return Err(format!("RESUME_REUSE_REFUSED stage={name} field=input_set").into());
        }
        for p in outputs {
            if !r.outputs.iter().any(|(path, _, _)| Path::new(path) == p) {
                return Err(format!("RESUME_REUSE_REFUSED stage={name} field=output_unrecorded path={}", p.display()).into());
            }
        }
        if r.outputs.len() != outputs.len() {
            return Err(format!("RESUME_REUSE_REFUSED stage={name} field=output_set").into());
        }
        self.check_outputs_params(name, r, params)?;
        report_adopt(self, name);
        Ok(true)
    }
    fn check_outputs_params(&self, name: &str, r: &Receipt, params: &[(String, String)]) -> Result<(), String> {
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
                    return Err(format!("RESUME_REUSE_REFUSED stage={name} field=output_sha256 path={path} stored={sha} current={now}"))
                }
                Err(_) => return Err(format!("RESUME_REUSE_REFUSED stage={name} field=output_unreadable path={path}")),
            }
        }
        for (k, now) in params {
            // The split's count was recorded under the pre-rename key `bands`; the
            // same number under either spelling is the same parameter.
            let alias = if k == "shards" { Some("bands") } else { None };
            let recorded = r.params.iter().find(|(pk, _)| pk == k).or_else(|| alias.and_then(|a| r.params.iter().find(|(pk, _)| pk == a)));
            match recorded.map(|(_, v)| v.as_str()) {
                Some(stored) if stored != now.as_str() => {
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

/// The sha256 this journal's receipt already proved for one exact output path.
/// Every writer of a receipt hashed those bytes after the stage exited, and an
/// adopted receipt re-hashed them in `check_outputs_params`; callers reuse that
/// proof instead of reading the same file again in the same invocation.
fn receipt_output_sha(journal: &Journal, name: &str, path: &Path) -> Result<String, Fail> {
    journal
        .last(name)
        .and_then(|r| r.outputs.iter().find(|(p, _, _)| Path::new(p) == path).map(|(_, sha, _)| sha.clone()))
        .ok_or_else(|| Fail::Run(format!("missing {name} output receipt path={}", path.display())))
}

/// The stage label a receipt carried BEFORE the shards rename: the split's stages
/// were `bands`, `band-rows`, `band.<k>` and `band-trailer`. A scratch written then
/// is still adopted (RESUME_LEGACY_LABEL says so by name) rather than read as if its
/// receipts were absent - a rename is not a reason to rebuild the stream.
fn pre_rename_label(name: &str) -> Option<String> {
    match name {
        "shards" => Some("bands".into()),
        "shard-rows" => Some("band-rows".into()),
        "shard-trailer" => Some("band-trailer".into()),
        _ => name.strip_prefix("shard.").map(|k| format!("band.{k}")),
    }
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

/// A pre-rename spelling of a flag still works, and says once which flag it is now:
/// scripts and notes written before the shards rename name `-K`/`--bands`, and a
/// silent alias would keep the old vocabulary alive.
fn deprecated_spelling(line: &str) {
    eprintln!("xsa: {line}");
}

fn parse(args: &[OsString]) -> Result<Options, Fail> {
    let usage = |m: String| Fail::Usage(m);
    let mut pfp = false;
    let mut corpus: Option<PathBuf> = None;
    let mut input: Option<PathBuf> = None;
    let mut agc = None;
    let mut dataset: Option<PathBuf> = None;
    let mut docs_map = None;
    let mut output = None;
    let mut tmpdir = None;
    let mut threads = None;
    let mut sort_memory = None;
    let mut bands = 1usize;
    let mut explicit_shards = false;
    let mut consumers = None;
    let mut scanners = None;
    let mut naming = Naming::Shipped;
    let mut typed_scratch = None;
    let mut bucket_vocab = false;
    let mut band_concurrency = None;
    let mut band_memory = None;
    let mut range_summaries = false;
    let mut verbose = false;
    let mut no_resume = false;
    let mut allow_stale_source = false;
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
            "--agc" => {
                if agc.replace(PathBuf::from(value("--agc")?)).is_some() {
                    return Err(usage("supply only one --agc archive".into()));
                }
            }
            "--dataset" => {
                if dataset.replace(PathBuf::from(value("--dataset")?)).is_some() {
                    return Err(usage("supply only one --dataset directory".into()));
                }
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
            "--scanners" => {
                scanners = Some(value("--scanners")?.to_str().and_then(|v| v.parse::<usize>().ok())
                    .filter(|n| (2..=MAX_WORKERS.min(affinity())).contains(n))
                    .ok_or_else(|| usage(format!("--scanners exceeds available CPUs or is outside 2..={MAX_WORKERS}")))?);
            }
            "--vocab" => {
                if value("--vocab")? != "buckets" {
                    return Err(usage("--vocab expects buckets (omit for shipped vocab)".into()));
                }
                bucket_vocab = true;
            }
            "--naming" => {
                if naming != Naming::Shipped { return Err(usage("supply only one --naming option".into())); }
                naming = match value("--naming")?.to_str() {
                    Some("hash-split") => Naming::HashSplit,
                    Some("typed") => Naming::Typed,
                    _ => return Err(usage("--naming expects hash-split or typed (omit for shipped naming)".into())),
                };
            }
            "--typed-scratch" => {
                let v = value("--typed-scratch")?;
                typed_scratch = Some(byte_size(&v.to_string_lossy()).map_err(|m| usage(format!("--typed-scratch: {m}")))?);
            }
            "--consumers" => {
                let v = value("--consumers")?;
                let c = v.to_str().and_then(|s| s.parse::<usize>().ok())
                    .filter(|n| (1..=MAX_WORKERS.min(affinity())).contains(n)).ok_or_else(|| usage(format!("--consumers exceeds available CPUs or is outside 1..={MAX_WORKERS}")))?;
                consumers = Some(c);
            }
            "--shards" | "-K" | "--bands" => {
                if name != "--shards" {
                    deprecated_spelling("--bands/-K is now --shards");
                }
                let v = value("--shards")?;
                let v = v.to_string_lossy();
                let n = v.trim().parse::<i64>().map_err(|_| usage(format!("argument --shards: invalid int value: '{v}'")))?;
                if !(1..=MAX_SHARDS as i64).contains(&n) {
                    return Err(usage(format!("argument --shards: {n} is not 1..={MAX_SHARDS} shards")));
                }
                bands = n as usize;
                explicit_shards = true;
            }
            "--shard-concurrency" | "--band-concurrency" => {
                if name != "--shard-concurrency" {
                    deprecated_spelling("--band-concurrency is now --shard-concurrency");
                }
                let v = value("--shard-concurrency")?;
                let v = v.to_string_lossy();
                let n = v.trim().parse::<i64>().map_err(|_| usage(format!("argument --shard-concurrency: invalid int value: '{v}'")))?;
                if !(1..=MAX_SHARDS as i64).contains(&n) {
                    return Err(usage(format!("argument --shard-concurrency: {n} is not 1..={MAX_SHARDS} shards in flight")));
                }
                band_concurrency = Some(n as usize);
            }
            "--shard-memory" | "--band-memory" => {
                if name != "--shard-memory" {
                    deprecated_spelling("--band-memory is now --shard-memory");
                }
                let v = value("--shard-memory")?;
                let v = v.to_string_lossy();
                band_memory = Some(byte_size(&v).map_err(|m| usage(format!("argument --shard-memory: {m}")))?);
            }
            "--range-summaries" if inline.is_none() => range_summaries = true,
            "--no-resume" => no_resume = true,
            "--allow-stale-source" if inline.is_none() => allow_stale_source = true,
            "-v" | "--verbose" => verbose = true,
            _ => return Err(usage(format!("unrecognized arguments: {text}"))),
        }
        i += 1;
    }
    if naming == Naming::Typed {
        for (flag, present) in [("--agc", agc.is_some()), ("--input", input.is_some()), ("--dataset", dataset.is_some()), ("--vocab=buckets", bucket_vocab)] {
            if present { return Err(usage(format!("--naming=typed requires --pfp RAW and cannot be used with {flag}"))); }
        }
    } else if typed_scratch.is_some() { return Err(usage("--typed-scratch requires --naming=typed".into())); }
    let mut missing: Vec<&str> = Vec::new();
    if agc.is_some() {
        if pfp || input.is_some() || corpus.is_some() {
            return Err(usage("--agc is mutually exclusive with --pfp, --input and positional RAW".into()));
        }
        if docs_map.is_some() {
            return Err(usage("--agc supplies its own document map: --docs-map is not allowed".into()));
        }
        if dataset.is_some() {
            return Err(usage("--agc and --dataset are mutually exclusive".into()));
        }
    }
    if dataset.is_some() {
        if corpus.is_some() {
            return Err(usage("--dataset supplies its own corpus: positional RAW is not allowed with --dataset".into()));
        }
        if input.is_some() {
            return Err(usage("--dataset and --input are two sources of documents; pass one".into()));
        }
        if docs_map.is_some() {
            return Err(usage(
                "--dataset and --docs-map are two sources of document truth: --dataset DIR carries its \
                 own seps.bin; pass either --dataset DIR or RAW --docs-map DIR".into(),
            ));
        }
    }
    if input.is_some() && docs_map.is_some() && !pfp {
        return Err(usage(format!(
            "--input {} and --docs-map {} are two sources of document truth: the explicit raw \
             contract is RAW --docs-map DIR (or --pfp --input RAW --docs-map DIR); without \
             that, --input FILE|DIR defines its own documents and --docs-map must not be passed",
            input.as_ref().unwrap().display(),
            docs_map.as_ref().unwrap().display()
        )));
    }
    // THE DEGENERATE LANE: --input with NO --docs-map is the document source
    // itself (one document for a file, one per file for a directory). With
    // --docs-map the input is the explicit raw corpus instead - and a directory
    // there is refused, because it would name its own documents next to the
    // map's: two sources of document truth never take silent precedence.
    let degenerate = agc.is_none() && dataset.is_none() && docs_map.is_none() && input.is_some();
    if docs_map.is_none() && agc.is_none() && dataset.is_none() && !degenerate {
        missing.push("--docs-map");
    }
    if output.is_none() {
        missing.push("-o/--output");
    }
    if !missing.is_empty() {
        return Err(usage(format!("the following arguments are required: {}", missing.join(", "))));
    }
    let source = match (agc, dataset, docs_map, input, corpus) {
        (Some(path), ..) => Source::Agc(path),
        (None, Some(dir), ..) => Source::Dataset(dir),
        (None, None, Some(map), Some(p), _) => {
            if p.is_dir() {
                return Err(usage(format!(
                    "--input {} is a directory and --docs-map {} are two sources of document truth: \
                     pass --input DIR alone (one document per file) or RAW --docs-map DIR",
                    p.display(),
                    map.display()
                )));
            }
            Source::Raw { corpus: p, docs_map: map }
        }
        (None, None, Some(map), None, Some(raw)) => Source::Raw { corpus: raw, docs_map: map },
        (None, None, None, Some(p), _) => {
            let md = fs::metadata(&p)
                .map_err(|e| Fail::Usage(format!("--input {}: {e}", p.display())))?;
            if md.is_dir() {
                Source::InputDir(p)
            } else if md.is_file() {
                Source::InputFile(p)
            } else {
                return Err(usage(format!(
                    "--input {} is neither a regular file nor a directory",
                    p.display()
                )));
            }
        }
        // Positional RAW or nothing, with no map and no other lane: the
        // `missing` list above has already refused both.
        _ => return Err(usage("one of the arguments RAW --input is required".into())),
    };
    let cpus = affinity();
    let threads_explicit = threads.is_some();
    let threads = match threads {
        Some(n) if n >= 1 && n <= (MAX_WORKERS.min(cpus)) as i64 => n as usize,
        Some(_) => return Err(usage(format!("thread count exceeds available CPUs or the {MAX_WORKERS}-worker limit"))),
        None => 4.min(cpus),
    };
    if bands > 1 && consumers.is_some() {
        return Err(usage("--consumers selects the unsharded stream; omit it with --shards > 1".into()));
    }
    if bands <= 1 && (band_concurrency.is_some() || band_memory.is_some()) {
        return Err(usage("--shard-concurrency/--shard-memory require --shards N > 1".into()));
    }
    if scanners.is_some() && (consumers.is_some() || bands > 1 || band_concurrency.is_some() || band_memory.is_some()) {
        return Err(usage("--scanners cannot be combined with consumer or shard scheduling".into()));
    }
    if range_summaries {
        if bands <= 1 {
            return Err(usage(
                "--range-summaries requires --shards N > 1: a single shard has no cross-range carry to build"
                    .into(),
            ));
        }
        if consumers.is_some() || scanners.is_some() {
            return Err(usage(
                "--range-summaries is only for the --shards N > 1 row-split route; it cannot be combined with --consumers or --scanners"
                    .into(),
            ));
        }
    }
    Ok(Options {
        scanners,
        naming,
        typed_scratch,
        bucket_vocab,
        consumers,
        source,
        output: output.unwrap(),
        tmpdir,
        threads,
        threads_explicit,
        no_resume,
        allow_stale_source,
        sort_memory,
        bands,
        explicit_shards,
        band_concurrency,
        band_memory,
        range_summaries,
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
    let started = Instant::now();
    let mut result = spawn_stages(commands, log, &mut children, &mut previous, input);
    if result.is_ok() {
        result = wait_stages(commands, &mut children, started);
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

fn wait_stages(commands: &[Vec<OsString>], children: &mut [Option<Child>], started: Instant) -> Result<(), Fail> {
    loop {
        check_signal()?;
        if children.iter().all(|c| c.is_none()) {
            return Ok(());
        }
        let mut status: libc::c_int = 0;
        let mut usage = std::mem::MaybeUninit::<libc::rusage>::uninit();
        let pid = unsafe { libc::wait4(-1, &mut status, 0, usage.as_mut_ptr()) };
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
        // pfp_rows is the first child; wall starts just before pipeline spawn.
        // wait4 accounts every producer thread without a /proc sampling race.
        let producer = Path::new(&commands[index][0]).file_name().is_some_and(|s| s=="pfp_rows");
        let fused = commands[index].get(1).is_some_and(|s| s=="stream-finish");
        let byte_parse = (commands[index].len() == 6
            || commands[index].get(1).is_some_and(|s| s == "--naming=hash-split"))
            && Path::new(&commands[index][0]).file_name().is_some_and(|s| s == "pfp_parse");
        if producer || fused || byte_parse {
            let u = unsafe { usage.assume_init() };
            let cpu = (u.ru_utime.tv_sec+u.ru_stime.tv_sec) as f64 +
                (u.ru_utime.tv_usec+u.ru_stime.tv_usec) as f64*1e-6;
            let wall = started.elapsed().as_secs_f64();
            resume_note(&format!("PFP_CHILD_USAGE stage={} cpu_s={cpu:.6} pipeline_elapsed_s={wall:.6} cores={:.3} peak_rss_kib={}",
                                if producer {"pfp_rows"} else if byte_parse {"pfp_parse"} else {"stream-finish"}, cpu/wall, u.ru_maxrss));
        }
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

/// One seam: packed P (width(k) IDs) -> packed one-based inverse(P), END rank
/// zero. Both columns are versioned (XSCIDS01/XSCINV01); legacy u64 columns
/// refuse by name.
///
/// `free` excludes *all* live ancestor columns. The child directory lives until
/// the lift is over: references point into P, never into copied text.
#[allow(clippy::too_many_arguments)]
fn rank_tape(
    phases: &mut Phases,
    journal: &mut Journal,
    tools: &Path,
    tape: &Path,
    tape_sha: &str,
    alphabet: u64,
    inverse: &Path,
    workers: &str,
    memory: u64,
    free: u64,
    level: u32,
) -> Result<Option<(String, u64)>, Fail> {
    let mut host = BytePfpChain {
        phases,
        journal,
        tools,
        workers: workers.to_owned(),
        memory,
        top_tape_sha: tape_sha.to_owned(),
        top_alphabet: alphabet,
        top_free: free,
        prepared: None,
        stack: Vec::new(),
    };
    let outcome = run_pfp_chain_level(&mut host, level, tape, inverse)?;
    debug_assert!(host.stack.is_empty());
    debug_assert!(host.prepared.is_none());
    Ok(outcome)
}

struct BytePrepared {
    level: u32,
    tape: PathBuf,
    inverse: PathBuf,
    alphabet: u64,
    n: u64,
    size: u64,
    free: u64,
    params: Vec<(String, String)>,
    ins: Vec<(PathBuf, String)>,
    leaf: String,
}

struct ByteLevelState {
    pre: BytePrepared,
    ranker: PathBuf,
    required: u64,
    kernel_fits: bool,
    dir: PathBuf,
    q: PathBuf,
    qi: PathBuf,
    qmeta: PathBuf,
    census_path: PathBuf,
    q_sha: String,
    qmeta_sha: String,
    census_sha: String,
    census: crate::symbol_pfp::PfpCensus,
    child_bytes: u64,
    child_inv_size: u64,
    lift_bytes: u64,
    child_rank: String,
    lift: String,
    should_descend: bool,
}

/// Byte front-end host for the shared recursive PFP chain. The L1 byte-mode
/// parse (and its unused END byte) happens before `rank_tape`; the declared
/// byte seam is the direct `stream_rank inverse` leaf and its memory/free
/// constrained descend decision. All receipts, phase notes and limits are the
/// unchanged `build --pfp` ones.
struct BytePfpChain<'a> {
    phases: &'a mut Phases,
    journal: &'a mut Journal,
    tools: &'a Path,
    workers: String,
    memory: u64,
    top_tape_sha: String,
    top_alphabet: u64,
    top_free: u64,
    prepared: Option<BytePrepared>,
    stack: Vec<ByteLevelState>,
}

impl<'a> PfpChainHost for BytePfpChain<'a> {
    type Error = Fail;
    type Outcome = Option<(String, u64)>;
    type ChildState = ();

    fn adopt_level(
        &mut self,
        level: u32,
        tape: &Path,
        inverse: &Path,
    ) -> Result<Option<Self::Outcome>, Fail> {
        // A fresh level receipt already proved the composite output digest for
        // this exact file; the caller reuses it instead of hashing it again.
        let (tape_sha, alphabet, free) = if level == 1 {
            (self.top_tape_sha.clone(), self.top_alphabet, self.top_free)
        } else {
            let parent = self
                .stack
                .last()
                .ok_or_else(|| Fail::Run("PFP internal: missing parent level".into()))?;
            if parent.pre.level + 1 != level {
                return Err(Fail::Run("PFP internal: non-contiguous PFP level".into()));
            }
            (parent.q_sha.clone(), parent.census.words, parent.pre.free - parent.child_bytes)
        };
        let tape_h = columns::read_ids(tape).map_err(|e| format!("{}: {e}", tape.display()))?;
        let size = file_len(tape)?;
        let n = tape_h.m;
        if alphabet == 0 || alphabet != tape_h.k || alphabet > n || size != columns::ids_size(&tape_h) {
            return Err(Fail::Run("invalid lexical ID tape".into()));
        }
        let out_size = columns::inv_size(n);
        if out_size > free {
            return Err(Fail::Run(format!("P{level} inverse needs {out_size} bytes, {free} free")));
        }
        let params = vec![
            ("id_phrase_order".into(), "whole_u64".into()),
            ("tape_format".into(), "XSCIDS01".into()),
            ("inverse_format".into(), "XSCINV01".into()),
        ];
        let ins = vec![(tape.to_owned(), tape_sha.clone())];
        let leaf = format!("leaf.{level}");
        if self.journal.last(&leaf).is_some()
            && self.journal.adopt(&leaf, &ins, &[inverse.to_owned()], &params)?
        {
            return Ok(Some(None));
        }
        self.prepared = Some(BytePrepared {
            level,
            tape: tape.to_owned(),
            inverse: inverse.to_owned(),
            alphabet,
            n,
            size,
            free,
            params,
            ins,
            leaf,
        });
        Ok(None)
    }

    fn parse_child(
        &mut self,
        _level: u32,
        _tape: &Path,
        _inverse: &Path,
    ) -> Result<ChildParse, Fail> {
        let pre = self
            .prepared
            .take()
            .ok_or_else(|| Fail::Run("PFP internal: missing prepared level".into()))?;
        let ranker = self.tools.join("stream_rank");
        let plan = Process::new(&ranker)
            .arg("plan")
            .arg(pre.n.to_string())
            .arg(&self.workers)
            .output()
            .map_err(|e| Fail::Run(format!("{} plan: {e}", ranker.display())))?;
        let required = match parse_plan(&plan.stdout) {
            Some(bound) if plan.status.success() => bound,
            _ => {
                let tail = &plan.stderr[plan.stderr.len().saturating_sub(512)..];
                return Err(Fail::Run(format!("invalid P{} kernel plan: {:?}", pre.level, String::from_utf8_lossy(tail))));
            }
        };
        let kernel_fits = required <= self.memory;

        // Measure the ACTUAL next dictionary for every tape: a shorter Q alone is
        // not a work saving, so owned offsets are counted as well.
        let parse_name = format!("id-parse.{}", pre.level);
        // Forced census for every tape: no alphabet-size or tape-size branch. The
        // recursive parse/lift decision below is purely data/census driven.
        let dir = pre.inverse.parent().unwrap().join(format!("level-{}", pre.level));
        let q = dir.join("parse.u64");
        let qi = dir.join("inverse");
        let qmeta = dir.join("typemeta");
        let census_path = dir.join("census");
        let columns = [q.clone(), qmeta.clone(), census_path.clone()];
        if !self.journal.adopt(&parse_name, &pre.ins, &columns, &pre.params)? {
            fs::create_dir(&dir).map_err(|e| format!("{}: {e}", dir.display()))?;
            self.phases.run(
                &format!("parse P{}", pre.level),
                &[vec![
                    tool(self.tools, "pfp_parse"),
                    "ids".into(),
                    path_arg(&pre.tape),
                    path_arg(&dir),
                    self.workers.clone().into(),
                    self.memory.to_string().into(),
                    pre.free.to_string().into(),
                ]],
            )?;
            self.journal.append(Receipt::build(&parse_name, &columns, &pre.ins, pre.params.clone())?)?;
        }
        let q_sha = receipt_output_sha(self.journal, &parse_name, &q)?;
        let qmeta_sha = receipt_output_sha(self.journal, &parse_name, &qmeta)?;
        let census_sha = receipt_output_sha(self.journal, &parse_name, &census_path)?;
        let census_bytes = fs::read(&census_path).map_err(|e| format!("census: {e}"))?;
        let census = crate::symbol_pfp::PfpCensus::from_bytes(&census_bytes)
            .map_err(|_| Fail::Run("bad recursive parse census".into()))?;
        let (lower, m, k, owned) = (census.lower, census.upper, census.words, census.owned);
        let qh = columns::read_ids(&q).map_err(|e| format!("{}: {e}", q.display()))?;
        let mh = columns::read_type(&qmeta).map_err(|e| format!("{}: {e}", qmeta.display()))?;
        let q_size = file_len(&q)?;
        let meta_size = file_len(&qmeta)?;
        let child_bytes = q_size + meta_size + 40;
        let child_inv_size = columns::inv_size(m);
        if !(lower == pre.n
            && 0 < k
            && k <= m
            && m <= pre.n
            && k <= owned
            && owned <= pre.n
            && qh.m == m
            && qh.k == k
            && q_size == columns::ids_size(&qh)
            && mh.k == k
            && mh.m == m
            && mh.n == lower
            && mh.terminal < k
            && meta_size == columns::type_size(&mh))
        {
            return Err(Fail::Run("bad recursive parse census".into()));
        }
        let lift_bytes = child_bytes + child_inv_size + pre.size + 16 * owned;
        let use_lift = m >= 2 && 2 * m <= pre.n && (!kernel_fits || owned + m < pre.n) && lift_bytes <= pre.free;
        self.phases.note(&format!(
            "PFP_CENSUS level={} lower={} upper={} words={} owned={} \
             direct_bytes={} lift_scratch={} free={} descend={}",
            pre.level, pre.n, m, k, owned, required, lift_bytes, pre.free, u8::from(use_lift)
        ));
        let child_rank = format!("rank.{}", pre.level + 1);
        let lift = format!("lift.{}", pre.level);
        let descended = self.journal.last(&lift).is_some() || self.journal.last(&child_rank).is_some()
            || self.journal.last(&format!("leaf.{}", pre.level + 1)).is_some()
            || self.journal.last(&format!("id-parse.{}", pre.level + 1)).is_some();
        let should_descend = use_lift || descended;
        self.stack.push(ByteLevelState {
            pre,
            ranker,
            required,
            kernel_fits,
            dir: dir.clone(),
            q,
            qi,
            qmeta,
            census_path,
            q_sha,
            qmeta_sha,
            census_sha,
            census,
            child_bytes,
            child_inv_size,
            lift_bytes,
            child_rank,
            lift,
            should_descend,
        });
        Ok(ChildParse { census, dir })
    }

    fn descend(&mut self, _level: u32, _tape: &Path, _child: &ChildParse) -> Result<bool, Fail> {
        Ok(self
            .stack
            .last()
            .ok_or_else(|| Fail::Run("PFP internal: missing level state".into()))?
            .should_descend)
    }

    fn adopt_child(
        &mut self,
        _level: u32,
        _tape: &Path,
        _child: &ChildParse,
    ) -> Result<Option<Self::ChildState>, Fail> {
        let (child_inputs, child_rank, qi, params) = {
            let state = self
                .stack
                .last()
                .ok_or_else(|| Fail::Run("PFP internal: missing level state".into()))?;
            (
                [(state.q.clone(), state.q_sha.clone())],
                state.child_rank.clone(),
                state.qi.clone(),
                state.pre.params.clone(),
            )
        };
        if self.journal.last(&child_rank).is_some()
            && self.journal.adopt(&child_rank, &child_inputs, std::slice::from_ref(&qi), &params)?
        {
            Ok(Some(()))
        } else {
            Ok(None)
        }
    }

    fn child_done(
        &mut self,
        _level: u32,
        _tape: &Path,
        _child: &ChildParse,
        outcome: Self::Outcome,
    ) -> Result<(), Fail> {
        let (child_inputs, child_rank, qi, params) = {
            let state = self
                .stack
                .last()
                .ok_or_else(|| Fail::Run("PFP internal: missing level state".into()))?;
            (
                [(state.q.clone(), state.q_sha.clone())],
                state.child_rank.clone(),
                state.qi.clone(),
                state.pre.params.clone(),
            )
        };
        let receipt = match outcome {
            Some((sha, bytes)) => Receipt::build_verified_single_output(
                &child_rank,
                std::slice::from_ref(&qi),
                &child_inputs,
                params,
                &sha,
                bytes,
            )?,
            None => Receipt::build(&child_rank, std::slice::from_ref(&qi), &child_inputs, params)?,
        };
        self.journal.append(receipt)?;
        Ok(())
    }

    fn lift(
        &mut self,
        level: u32,
        _tape: &Path,
        inverse: &Path,
        _child: &ChildParse,
        _state: Self::ChildState,
    ) -> Result<Self::Outcome, Fail> {
        let (
            child_rank,
            qi,
            subtree,
            ins,
            q,
            q_sha,
            qmeta,
            qmeta_sha,
            census_path,
            census_sha,
            lift_name,
            tape,
            dir,
            params,
            free_arg,
        ) = {
            let state = self
                .stack
                .last()
                .ok_or_else(|| Fail::Run("PFP internal: missing level state".into()))?;
            (
                state.child_rank.clone(),
                state.qi.clone(),
                state.dir.join(format!("level-{}", level + 1)),
                state.pre.ins.clone(),
                state.q.clone(),
                state.q_sha.clone(),
                state.qmeta.clone(),
                state.qmeta_sha.clone(),
                state.census_path.clone(),
                state.census_sha.clone(),
                state.lift.clone(),
                state.pre.tape.clone(),
                state.dir.clone(),
                state.pre.params.clone(),
                state.pre.free - state.child_bytes - state.child_inv_size,
            )
        };
        let qi_sha = receipt_output_sha(self.journal, &child_rank, &qi)?;
        if subtree.exists() {
            fs::remove_dir_all(&subtree).map_err(|e| e.to_string())?;
        }
        let mut lift_inputs = ins;
        lift_inputs.push((q, q_sha));
        lift_inputs.push((qmeta, qmeta_sha));
        lift_inputs.push((census_path, census_sha));
        lift_inputs.push((qi, qi_sha));
        let out = [inverse.to_owned()];
        if self.journal.adopt(&lift_name, &lift_inputs, &out, &params)? {
            self.stack.pop();
            return Ok(None);
        }
        self.phases.run(
            &format!("lift P{}->P{level}", level + 1),
            &[vec![
                tool(self.tools, "pfp_lift"),
                path_arg(&tape),
                path_arg(&dir),
                path_arg(inverse),
                self.workers.clone().into(),
                self.memory.to_string().into(),
                free_arg.to_string().into(),
            ]],
        )?;
        let receipt = Receipt::build(&lift_name, &out, &lift_inputs, params)?;
        let fresh = receipt.outputs.first().map(|(_, sha, bytes)| (sha.clone(), *bytes));
        self.journal.append(receipt)?;
        self.stack.pop();
        Ok(fresh)
    }

    fn leaf(
        &mut self,
        level: u32,
        _tape: &Path,
        inverse: &Path,
        _child: &ChildParse,
    ) -> Result<Self::Outcome, Fail> {
        let state = self
            .stack
            .last()
            .ok_or_else(|| Fail::Run("PFP internal: missing level state".into()))?;
        if !state.kernel_fits {
            return Err(Fail::Run(format!(
                "P{level} direct rank needs {} array bytes; next census {}->{}, \
                 lift needs {} scratch bytes ({} free)",
                state.required, state.pre.n, state.census.upper, state.lift_bytes, state.pre.free
            )));
        }
        // Keep the measured trial until leaf completion unless the original
        // scratch cap requires retirement before allocating the direct inverse.
        if state.pre.size + state.child_bytes > state.pre.free {
            fs::remove_dir_all(&state.dir).map_err(|e| e.to_string())?;
        }
        let leaf_name = state.pre.leaf.clone();
        let ins = state.pre.ins.clone();
        let params = state.pre.params.clone();
        let out = [inverse.to_owned()];
        if self.journal.adopt(&leaf_name, &ins, &out, &params)? {
            self.stack.pop();
            return Ok(None);
        }
        let n = state.pre.n;
        let alphabet = state.pre.alphabet;
        let required = state.required;
        let ranker = state.ranker.clone();
        let tape = state.pre.tape.clone();
        self.phases.note(&format!("PFP_LEAF level={level} symbols={n} alphabet={alphabet} array_bound={required}"));
        self.phases.run(
            &format!("rank P{level}"),
            &[vec![
                ranker.into_os_string(),
                "inverse".into(),
                path_arg(&tape),
                path_arg(inverse),
                self.workers.clone().into(),
                self.memory.to_string().into(),
            ]],
        )?;
        let receipt = Receipt::build(&leaf_name, &out, &ins, params)?;
        let fresh = receipt.outputs.first().map(|(_, sha, bytes)| (sha.clone(), *bytes));
        self.journal.append(receipt)?;
        self.stack.pop();
        Ok(fresh)
    }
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
    let groups = text.find("\"groups\":").ok_or_else(|| bad("no shard list".into()))?;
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
            "the row producer split the stream into {} shard(s) over {total} rows, but --shards {bands} asks for \
             {bands}: this stream is too small to split on the {M1_BLOCK}-run m1 block grid, so the groups could \
             not concatenate",
            split.len()
        )));
    }
    let mut covered = 0u64;
    for (band, b) in split.iter().enumerate() {
        if b.rows == 0 {
            return Err(bad(format!("shard {band} is empty ({total} rows split into {bands} shards)")));
        }
        if b.first_row != covered {
            return Err(bad(format!("shard {band} starts at row {}, not at {covered}: the shards are not a cover", b.first_row)));
        }
        covered += b.rows;
    }
    if covered != total {
        return Err(bad(format!("the shards cover {covered} rows, the stream is {total}")));
    }
    Ok(split)
}

/// The run grid a band cut must land on, named once for the refusals.
const M1_BLOCK: u64 = 1024;

/// The column spools `parse`, `rank` and `vocab` own: the only files of the scratch that a
/// re-run of the row producer keeps, because another stage's receipt proves them.
const PFP_COLUMNS: &[&str] = &["parse.u64", "typemeta", "inverse", "histogram", "vocab"];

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

// ------------------------------------------------------------ the running fold
//
// A BAND'S CONTEXT PARTIAL IS NOT 1/K OF THE TRIE. The context trie is keyed by
// TEXT POSITION, so every band touches nearly every node and its partial is
// approximately the WHOLE trie holding 1/K of the counts. Keeping all K of them
// and folding once at assemble therefore costs K x one trie, and it does not get
// cheaper as K grows (measured at 100 MB, -m 1G: 206,887,295 B of scratch with
// no `bands/` at all, and 7,583,147,259 B at K=2 and 7,583,742,561 B at K=8, of
// which `bands/` was ~6.17 GB both times).
//
// So each band is folded IN AS IT IS PROVED: band k's partial joins a running
// accumulator (`ctx::FoldAcc`, an XSLICE02 partial itself) and is then unlinked,
// which leaves one accumulator plus one live partial whatever K is. The
// accumulator is tens of GB at 100 GB of input, so it is a SCRATCH FILE
// (`fold.acc.<k>`) resumed once per band, never a value held across bands.
//
// THE LEDGER is what makes that auditable: one fsynced line per folded band
// naming the tail bytes it came from and the accumulator it produced. A band
// whose partial was unlinked is ADOPTED only if the ledger claims it, so a
// resumed run can never silently drop a band's contribution to the trie.
const FOLD_LEDGER: &str = "fold.ledger";
/// The range-summary route folds the same compact partials as a balanced tree;
/// its ledger and accumulator are content-addressed and replaced atomically.
const BALANCED_FOLD_LEDGER: &str = "fold.balanced.ledger";
/// Bound on concurrent fold merges for >64 bands (W53 S5).
const BALANCED_FOLD_WORKERS: usize = 16;
const BALANCED_FOLD_ACC_PREFIX: &str = "fold.balanced.";
/// The document map every band's tail carries, kept once for the trailer. It is
/// the trailer's own trailing bytes verbatim: 8-byte document count, 8-byte map
/// length, the map.
const FOLD_DOCS: &str = "fold.docs";

/// The private range-tail contract. A v2 tail carries only the range's m20
/// partial and the shared document-map identity (document count, text length
/// and a digest of the document starts): the full m15 member is encoded once by
/// the fold from the one corpus map, never repeated in every range's tail.
const TAIL_CONTRACT_V2: &str = "xsa-range-tail-v2";
const RANGE_TAIL_V2_MAGIC: &[u8; 8] = b"XSAFRGT2";

fn starts_identity(starts: impl Iterator<Item = u64>) -> (u64, [u8; 32]) {
    let mut digest = Sha256::new();
    let mut docs = 0u64;
    for s in starts {
        digest.update(s.to_le_bytes());
        docs += 1;
    }
    (docs, digest.finalize().into())
}

/// Split a private range-tail v2: magic, m20 partial and the document-map
/// identity. The caller checks the identity against the map the fold encoded.
fn tail_parts_v2<'a>(
    bytes: &'a [u8],
    band: usize,
    path: &Path,
) -> io::Result<(&'a [u8], u64, u64, [u8; 32])> {
    let bad = |what: String| {
        io::Error::other(format!(
            "RANGE_FOLD_REFUSED tail={} shard={band} reason={what} (expected contract {TAIL_CONTRACT_V2})",
            path.display()
        ))
    };
    if bytes.len() < 16 || &bytes[..8] != RANGE_TAIL_V2_MAGIC {
        return Err(bad("tail_contract_not_v2".into()));
    }
    let len = u64::from_le_bytes(bytes[8..16].try_into().unwrap());
    let payload_at = 16usize;
    let end = usize::try_from(len)
        .ok()
        .and_then(|l| payload_at.checked_add(l))
        .ok_or_else(|| bad(format!("payload_length_overflow m20_len={len}")))?;
    let need = end
        .checked_add(48)
        .ok_or_else(|| bad(format!("tail_length_overflow m20_len={len}")))?;
    if need > bytes.len() {
        return Err(bad(format!(
            "truncated m20_len={len} bytes={} expected={need}",
            bytes.len()
        )));
    }
    if bytes.len() != need {
        return Err(bad(format!(
            "trailing_bytes total={} expected={need}",
            bytes.len()
        )));
    }
    let payload = &bytes[payload_at..end];
    if payload.len() < 32 {
        return Err(bad(format!("m20_payload_too_short bytes={}", payload.len())));
    }
    let docs = u64::from_le_bytes(bytes[end..end + 8].try_into().unwrap());
    let text_len = u64::from_le_bytes(bytes[end + 8..end + 16].try_into().unwrap());
    let mut starts_sha = [0u8; 32];
    starts_sha.copy_from_slice(&bytes[end + 16..end + 48]);
    Ok((payload, docs, text_len, starts_sha))
}

/// Encode the shared document map's m15 member exactly once for the final
/// trailer, and bind it to the document-starts identity every range tail names.
fn encode_m15_once(map: &str, text_len: u64) -> io::Result<(u64, [u8; 32], docstarts::Encoded)> {
    let source = docstarts::Source::DocsMap(map.to_owned());
    let (docs, starts_sha) = starts_identity(docstarts::StartsIter::open(&source, Some(text_len)));
    let m15 = docstarts::encode(
        &mut docstarts::StartsIter::open(&source, Some(text_len)),
        text_len,
        docstarts::SAMPLE_STRIDE,
        Some(docs),
    );
    if m15.docs != docs {
        return Err(io::Error::other(format!(
            "RANGE_FOLD_REFUSED reason=document_starts_count map={map} starts={docs} m15_docs={}",
            m15.docs
        )));
    }
    Ok((docs, starts_sha, m15))
}

fn fold_acc_name(band: usize) -> String {
    format!("fold.acc.{band}")
}

/// One band's context trailer split into the two things the fold needs: this
/// band's XSLICE02 partial, and the document map (with its count and length
/// header) that every band carries identically because they all read one corpus
/// map.
fn tail_parts<'a>(bytes: &'a [u8], band: usize) -> Result<(&'a [u8], &'a [u8]), Fail> {
    let short = |what: String| Fail::Run(format!("shard {band} context trailer {what}"));
    if bytes.len() < 24 {
        return Err(short(format!("is {} bytes, under its 8-byte payload length", bytes.len())));
    }
    let len = u64::from_le_bytes(bytes[..8].try_into().unwrap()) as usize;
    if bytes.len() < 24 + len {
        return Err(short(format!("claims a {len}-byte payload in {} bytes", bytes.len())));
    }
    let m15_len = u64::from_le_bytes(bytes[16 + len..24 + len].try_into().unwrap()) as usize;
    if bytes.len() != 24 + len + m15_len {
        return Err(short(format!(
            "is {} bytes; 8 + {len} payload + 16 + {m15_len} documents needs {}",
            bytes.len(),
            24 + len + m15_len
        )));
    }
    Ok((&bytes[8..8 + len], &bytes[8 + len..]))
}

/// Merge every shard's compact context partial as a balanced tree. Leaf bytes
/// are validated before any accumulator is published; the final accumulator and
/// its all-shard ledger are written to unique content-addressed files and the
/// ledger is renamed into place last. If a break happens before that rename,
/// every tail still exists and a resume simply performs this deterministic
/// fold again; it cannot adopt a half-written prefix as the whole trie.
fn balanced_fold(
    tmp: &Path,
    bands: usize,
    tail_of: &dyn Fn(usize) -> PathBuf,
    credit: u64,
    durable_acc: bool,
    trailer_out: Option<&Path>,
) -> Result<BalancedFoldResult, Fail> {
    if bands == 0 {
        return Err(Fail::Run("BALANCED_FOLD_REFUSED reason=no_shards".into()));
    }
    let mut engine = BoundedFold::new(tmp, credit, "BALANCED_FOLD_REFUSED")?;
    let mut level: Vec<FoldSlot> = Vec::with_capacity(bands);
    let mut docs: Option<Vec<u8>> = None;
    let mut meta: Vec<(u64, String, String)> = Vec::with_capacity(bands);
    for band in 0..bands {
        let at = tail_of(band);
        let bytes = fs::read(&at).map_err(|e| format!("{}: {e}", at.display()))?;
        if bytes.len() >= 8 && &bytes[..8] == RANGE_TAIL_V2_MAGIC {
            return Err(Fail::Run(format!(
                "BALANCED_FOLD_REFUSED shard={band} reason=tail_contract_v2_requires_map path={}",
                at.display()
            )));
        }
        let (payload, tail_docs) = tail_parts(&bytes, band)?;
        if let Some(keep) = &docs {
            if keep.as_slice() != tail_docs {
                return Err(Fail::Run(format!(
                    "BALANCED_FOLD_REFUSED shard={band} reason=document_map_differs"
                )));
            }
        } else {
            docs = Some(tail_docs.to_vec());
        }
        let tail_sha = format!("{:x}", Sha256::digest(&bytes));
        let payload_sha = format!("{:x}", Sha256::digest(payload));
        let rows = payload_rows(payload);
        meta.push((rows, tail_sha, payload_sha));
        level.push(engine.leaf_slot(band, payload, rows)?);
    }
    let docs = docs.expect("a balanced fold has a document map");
    finish_balanced_fold(tmp, engine, level, meta, &docs, durable_acc, trailer_out)
}

/// The declared accumulator credit of a fold when the caller did not pass one.
/// It is the same 1 GiB cap the lane grant uses; `range-fold --credit` and the
/// range-native coordinators can lower or raise it explicitly.  The fold never
/// silently exceeds it: a merge whose operands do not fit is a named refusal.
pub const BALANCED_FOLD_CREDIT: u64 = 1 << 30;
const FOLD_SPILL_PREFIX: &str = "fold.spill.";
const FOLD_TAIL_LIST_MAGIC: &[u8] = b"XSAFOLDLIST1";
/// A bounded transport list may name at most this many tails.  The Pile target
/// is 32,698; the limit is a named overflow guard, not a corpus projection.
const FOLD_MAX_TAILS: usize = 1 << 20;

/// One accumulator in the balanced tree: resident (charged against the declared
/// credit) or spilled to a child temp file under the fold temp directory.  The
/// spilled form is an XSLICE02 partial this type wrote or a tail payload in that
/// same format, so resuming it is the ordinary accumulator round trip.
enum FoldSlot {
    Mem { acc: ctx::FoldAcc, heap: u64 },
    Disk { path: PathBuf, bytes: u64, heap: u64, rows: u64 },
}

impl FoldSlot {
    fn heap(&self) -> u64 {
        match self {
            FoldSlot::Mem { heap, .. } | FoldSlot::Disk { heap, .. } => *heap,
        }
    }
    fn rows(&self) -> u64 {
        match self {
            FoldSlot::Mem { acc, .. } => acc.rows(),
            FoldSlot::Disk { rows, .. } => *rows,
        }
    }
}

#[derive(Default)]
struct FoldStats {
    credit: u64,
    resident_heap: u64,
    max_resident_heap: u64,
    spill_bytes_written: u64,
    spill_bytes_read: u64,
    spill_files_written: u64,
    spill_files_deleted: u64,
    spill_live_bytes: u64,
    spill_peak_bytes: u64,
    max_workers_used: usize,
    merges: usize,
}

/// A bounded balanced fold over XSLICE02 accumulators.  `credit` is the declared
/// heap budget for resident accumulators and for the operands of one concurrent
/// merge batch.  When storing a result would exceed it the accumulator is
/// spilled to `tmp/fold.spill.*`; the spill file is deleted as soon as its child
/// is consumed (or the final accumulator is harvested).  The merge tree order is
/// the same adjacent-pair reduction as before, so the final accumulator and the
/// trailer bytes are independent of the credit and of spill scheduling.
struct BoundedFold {
    tmp: PathBuf,
    refuse: &'static str,
    stats: FoldStats,
    spill_seq: u64,
}

impl BoundedFold {
    fn new(tmp: &Path, credit: u64, refuse: &'static str) -> Result<BoundedFold, Fail> {
        if credit == 0 {
            return Err(Fail::Run(format!("{refuse} reason=credit_invalid credit=0")));
        }
        // A resumed build's scratch may hold spill files from an interrupted fold.
        // They are transient and never journaled; only the original tails and the
        // durable final accumulator are adopted, so stale spill files are removed.
        if let Ok(rd) = fs::read_dir(tmp) {
            for entry in rd.flatten() {
                if entry.file_name().to_string_lossy().starts_with(FOLD_SPILL_PREFIX) {
                    let _ = fs::remove_file(entry.path());
                }
            }
        }
        Ok(BoundedFold {
            tmp: tmp.to_path_buf(),
            refuse,
            stats: FoldStats { credit, ..FoldStats::default() },
            spill_seq: 0,
        })
    }

    fn refuse(&self, msg: String) -> Fail {
        Fail::Run(format!("{} {msg}", self.refuse))
    }

    fn spill_path(&mut self, tag: &str) -> Result<PathBuf, Fail> {
        self.spill_seq = self
            .spill_seq
            .checked_add(1)
            .ok_or_else(|| self.refuse("reason=overflow field=spill_seq".into()))?;
        Ok(self.tmp.join(format!("{FOLD_SPILL_PREFIX}{:08}.{tag}.acc", self.spill_seq)))
    }

    fn write_spill_bytes(&mut self, tag: &str, bytes: &[u8], heap: u64, rows: u64) -> Result<FoldSlot, Fail> {
        let path = self.spill_path(tag)?;
        fs::write(&path, bytes).map_err(|e| Fail::Run(format!("{}: {e}", path.display())))?;
        let n = bytes.len() as u64;
        self.stats.spill_bytes_written = self
            .stats
            .spill_bytes_written
            .checked_add(n)
            .ok_or_else(|| self.refuse("reason=overflow field=spill_bytes_written".into()))?;
        self.stats.spill_files_written += 1;
        self.stats.spill_live_bytes = self.stats.spill_live_bytes.saturating_add(n);
        self.stats.spill_peak_bytes = self.stats.spill_peak_bytes.max(self.stats.spill_live_bytes);
        Ok(FoldSlot::Disk { path, bytes: n, heap, rows })
    }

    fn spill_acc(&mut self, tag: &str, acc: ctx::FoldAcc) -> Result<FoldSlot, Fail> {
        let heap = acc.heap_bytes();
        let rows = acc.rows();
        let bytes = acc.encode();
        drop(acc);
        self.write_spill_bytes(tag, &bytes, heap, rows)
    }

    fn spill_slot(&mut self, slot: &mut FoldSlot, tag: &str) -> Result<u64, Fail> {
        if !matches!(slot, FoldSlot::Mem { .. }) {
            return Ok(0);
        }
        let placeholder = FoldSlot::Disk { path: PathBuf::new(), bytes: 0, heap: 0, rows: 0 };
        let old = std::mem::replace(slot, placeholder);
        let (acc, heap) = match old {
            FoldSlot::Mem { acc, heap } => (acc, heap),
            _ => unreachable!(),
        };
        let spilled = self.spill_acc(tag, acc)?;
        self.stats.resident_heap = self
            .stats
            .resident_heap
            .checked_sub(heap)
            .ok_or_else(|| self.refuse("reason=overflow field=resident_heap_sub".into()))?;
        *slot = spilled;
        Ok(heap)
    }

    /// A validated tail payload becomes a resident accumulator if the declared
    /// credit can hold it, otherwise the payload bytes are spilled directly (the
    /// payload is already an XSLICE02 partial, so no decode/re-encode is needed).
    fn leaf_slot(&mut self, band: usize, payload: &[u8], rows: u64) -> Result<FoldSlot, Fail> {
        let estimate = ctx::FoldAcc::estimate_heap_bytes(payload).ok_or_else(|| {
            self.refuse(format!("reason=resume_failed shard={band} field=tail_payload partial=invalid"))
        })?;
        if estimate > self.stats.credit {
            return Err(self.refuse(format!(
                "reason=credit_exceeded shard={band} heap={estimate} credit={}",
                self.stats.credit
            )));
        }
        if self.stats.resident_heap.saturating_add(estimate) <= self.stats.credit {
            let acc = ctx::FoldAcc::resume(payload).ok_or_else(|| {
                self.refuse(format!("reason=resume_failed shard={band} field=accumulator"))
            })?;
            if acc.rows() != rows {
                return Err(self.refuse(format!(
                    "reason=row_sum shard={band} accumulator={} shards={rows}",
                    acc.rows()
                )));
            }
            let heap = acc.heap_bytes();
            if heap > self.stats.credit {
                return Err(self.refuse(format!(
                    "reason=credit_exceeded shard={band} heap={heap} credit={}",
                    self.stats.credit
                )));
            }
            if self.stats.resident_heap.saturating_add(heap) <= self.stats.credit {
                self.stats.resident_heap = self.stats.resident_heap.saturating_add(heap);
                self.stats.max_resident_heap = self.stats.max_resident_heap.max(self.stats.resident_heap);
                return Ok(FoldSlot::Mem { acc, heap });
            }
            return self.spill_acc(&format!("leaf{band}"), acc);
        }
        self.write_spill_bytes(&format!("leaf{band}"), payload, estimate, rows)
    }

    fn spill_room(
        &mut self,
        pending: &mut [Option<FoldSlot>],
        next: &mut [FoldSlot],
        carry: &mut Option<FoldSlot>,
        batch_end: usize,
        need_free: &mut u64,
        level: usize,
    ) -> Result<(), Fail> {
        let mut candidates: Vec<(u64, u8, usize)> = Vec::new();
        for (idx, slot) in pending.iter().enumerate().skip(batch_end) {
            if let Some(FoldSlot::Mem { heap, .. }) = slot {
                candidates.push((*heap, 0, idx));
            }
        }
        for (idx, slot) in next.iter().enumerate() {
            if let FoldSlot::Mem { heap, .. } = slot {
                candidates.push((*heap, 1, idx));
            }
        }
        if let Some(FoldSlot::Mem { heap, .. }) = carry {
            candidates.push((*heap, 2, 0));
        }
        candidates.sort_by(|a, b| b.0.cmp(&a.0).then(a.1.cmp(&b.1)).then(a.2.cmp(&b.2)));
        for (_, which, idx) in candidates {
            if *need_free == 0 {
                break;
            }
            let tag = format!("l{level}s{which}_{idx}");
            let freed = match which {
                0 => self.spill_slot(pending[idx].as_mut().expect("pending slot"), &tag)?,
                1 => self.spill_slot(&mut next[idx], &tag)?,
                _ => self.spill_slot(carry.as_mut().expect("carry slot"), &tag)?,
            };
            *need_free = need_free.saturating_sub(freed);
        }
        Ok(())
    }

    fn reduce(&mut self, mut slots: Vec<FoldSlot>) -> Result<FoldSlot, Fail> {
        if slots.is_empty() {
            return Err(self.refuse("reason=no_shards".into()));
        }
        let mut level = 0usize;
        while slots.len() > 1 {
            level += 1;
            let mut carry = if slots.len() % 2 == 1 { slots.pop() } else { None };
            let mut pending: Vec<Option<FoldSlot>> = slots.into_iter().map(Some).collect();
            let mut next: Vec<FoldSlot> = Vec::with_capacity(pending.len().div_ceil(2) + usize::from(carry.is_some()));
            let mut i = 0usize;
            while i < pending.len() {
                let mut batch: Vec<(usize, usize)> = Vec::new();
                let mut batch_need = 0u64;
                while batch.len() < BALANCED_FOLD_WORKERS && i + 2 * batch.len() < pending.len() {
                    let li = i + 2 * batch.len();
                    let ui = li + 1;
                    let lh = pending[li].as_ref().expect("pending lower").heap();
                    let uh = pending[ui].as_ref().expect("pending upper").heap();
                    let need = lh
                        .checked_add(uh)
                        .ok_or_else(|| self.refuse("reason=overflow field=merge_need".into()))?;
                    if need > self.stats.credit {
                        return Err(self.refuse(format!(
                            "reason=credit_exceeded level={level} pair={} need={need} credit={}",
                            batch.len(),
                            self.stats.credit
                        )));
                    }
                    if !batch.is_empty() && batch_need.saturating_add(need) > self.stats.credit {
                        break;
                    }
                    batch_need = batch_need.saturating_add(need);
                    batch.push((li, ui));
                }
                let batch_end = i + 2 * batch.len();
                let mut batch_disk_need = 0u64;
                for &(li, ui) in &batch {
                    for idx in [li, ui] {
                        if let FoldSlot::Disk { heap, .. } = pending[idx].as_ref().expect("pending operand") {
                            batch_disk_need = batch_disk_need.saturating_add(*heap);
                        }
                    }
                }
                if self.stats.resident_heap.saturating_add(batch_disk_need) > self.stats.credit {
                    let mut need_free = self
                        .stats
                        .resident_heap
                        .saturating_add(batch_disk_need)
                        .saturating_sub(self.stats.credit);
                    self.spill_room(&mut pending, &mut next, &mut carry, batch_end, &mut need_free, level)?;
                }
                if self.stats.resident_heap.saturating_add(batch_disk_need) > self.stats.credit {
                    return Err(self.refuse(format!(
                        "reason=credit_exceeded level={level} pair={} need={batch_need} credit={}",
                        batch.len(),
                        self.stats.credit
                    )));
                }
                let mut inputs: Vec<(FoldSlot, FoldSlot)> = Vec::with_capacity(batch.len());
                let mut mem_heaps: Vec<u64> = Vec::with_capacity(batch.len());
                for &(li, ui) in &batch {
                    let lower = pending[li].take().expect("pending lower taken");
                    let upper = pending[ui].take().expect("pending upper taken");
                    let mut mem = 0u64;
                    if let FoldSlot::Mem { heap, .. } = &lower { mem = mem.saturating_add(*heap); }
                    if let FoldSlot::Mem { heap, .. } = &upper { mem = mem.saturating_add(*heap); }
                    mem_heaps.push(mem);
                    inputs.push((lower, upper));
                }
                let refuse = self.refuse;
                let credit = self.stats.credit;
                let outcomes: Vec<Result<MergeOutcome, Fail>> = std::thread::scope(|scope| {
                    let mut handles = Vec::with_capacity(inputs.len());
                    for (lower, upper) in inputs {
                        handles.push(scope.spawn(move || merge_pair(lower, upper, refuse, credit)));
                    }
                    handles
                        .into_iter()
                        .map(|h| {
                            h.join().unwrap_or_else(|_| {
                                Err(Fail::Run(format!("{refuse} reason=merge_thread_panicked")))
                            })
                        })
                        .collect()
                });
                self.stats.max_workers_used = self.stats.max_workers_used.max(batch.len());
                for (pair_idx, outcome) in outcomes.into_iter().enumerate() {
                    let out = outcome?;
                    self.stats.resident_heap = self
                        .stats
                        .resident_heap
                        .checked_sub(mem_heaps[pair_idx])
                        .ok_or_else(|| self.refuse("reason=overflow field=resident_heap_release".into()))?;
                    for (path, bytes) in out.consumed {
                        fs::remove_file(&path)
                            .map_err(|e| Fail::Run(format!("{}: {e}", path.display())))?;
                        self.stats.spill_bytes_read = self
                            .stats
                            .spill_bytes_read
                            .checked_add(bytes)
                            .ok_or_else(|| self.refuse("reason=overflow field=spill_bytes_read".into()))?;
                        self.stats.spill_live_bytes = self
                            .stats
                            .spill_live_bytes
                            .checked_sub(bytes)
                            .ok_or_else(|| self.refuse("reason=overflow field=spill_live_sub".into()))?;
                        self.stats.spill_files_deleted += 1;
                    }
                    self.stats.merges += 1;
                    if self.stats.resident_heap.saturating_add(out.heap) <= self.stats.credit {
                        self.stats.resident_heap = self.stats.resident_heap.saturating_add(out.heap);
                        self.stats.max_resident_heap = self.stats.max_resident_heap.max(self.stats.resident_heap);
                        next.push(FoldSlot::Mem { acc: out.acc, heap: out.heap });
                    } else {
                        let tag = format!("l{level}o{}", next.len());
                        next.push(self.spill_acc(&tag, out.acc)?);
                    }
                }
                i = batch_end;
            }
            if let Some(c) = carry {
                next.push(c);
            }
            slots = next;
        }
        Ok(slots.pop().expect("a bounded fold has one accumulator"))
    }
}

struct MergeOutcome {
    acc: ctx::FoldAcc,
    heap: u64,
    consumed: Vec<(PathBuf, u64)>,
}

fn load_slot(
    slot: FoldSlot,
    refuse: &'static str,
    credit: u64,
) -> Result<(ctx::FoldAcc, Option<(PathBuf, u64)>), Fail> {
    match slot {
        FoldSlot::Mem { acc, .. } => Ok((acc, None)),
        FoldSlot::Disk { path, bytes, rows, .. } => {
            let raw = fs::read(&path).map_err(|e| {
                Fail::Run(format!(
                    "{refuse} reason=resume_failed shard=spill path={} stored={bytes} err={e}",
                    path.display()
                ))
            })?;
            if raw.len() as u64 != bytes {
                return Err(Fail::Run(format!(
                    "{refuse} reason=resume_failed shard=spill path={} stored={bytes} current={}",
                    path.display(),
                    raw.len()
                )));
            }
            let acc = ctx::FoldAcc::resume(&raw).ok_or_else(|| {
                Fail::Run(format!(
                    "{refuse} reason=resume_failed shard=spill path={} field=accumulator",
                    path.display()
                ))
            })?;
            if acc.rows() != rows {
                return Err(Fail::Run(format!(
                    "{refuse} reason=resume_failed shard=spill path={} field=rows stored={rows} current={}",
                    path.display(),
                    acc.rows()
                )));
            }
            let heap = acc.heap_bytes();
            if heap > credit {
                return Err(Fail::Run(format!(
                    "{refuse} reason=credit_exceeded shard=spill path={} heap={heap} credit={credit}",
                    path.display()
                )));
            }
            drop(raw);
            Ok((acc, Some((path, bytes))))
        }
    }
}

fn merge_pair(
    lower: FoldSlot,
    upper: FoldSlot,
    refuse: &'static str,
    credit: u64,
) -> Result<MergeOutcome, Fail> {
    let (mut acc, lower_consumed) = load_slot(lower, refuse, credit)?;
    let (ups, upper_consumed) = load_slot(upper, refuse, credit)?;
    let rows = acc
        .rows()
        .checked_add(ups.rows())
        .ok_or_else(|| Fail::Run(format!("{refuse} reason=overflow field=merge_rows")))?;
    acc.fold_window(ups);
    if acc.rows() != rows {
        return Err(Fail::Run(format!(
            "{refuse} reason=row_sum accumulator={} shards={rows}",
            acc.rows()
        )));
    }
    let heap = acc.heap_bytes();
    if heap > credit {
        return Err(Fail::Run(format!(
            "{refuse} reason=credit_exceeded shard=merge heap={heap} credit={credit}"
        )));
    }
    let mut consumed = Vec::new();
    if let Some(c) = lower_consumed { consumed.push(c); }
    if let Some(c) = upper_consumed { consumed.push(c); }
    Ok(MergeOutcome { acc, heap, consumed })
}

/// Fold validated partials as a bounded balanced tree, then write the
/// accumulator, the one document-map block and the ledger.
struct BalancedFoldResult {
    stats: FoldStats,
    acc: ctx::FoldAcc,
}

fn finish_balanced_fold(
    tmp: &Path,
    mut engine: BoundedFold,
    level: Vec<FoldSlot>,
    meta: Vec<(u64, String, String)>,
    docs: &[u8],
    durable_acc: bool,
    trailer_out: Option<&Path>,
) -> Result<BalancedFoldResult, Fail> {
    let bands = level.len();
    if bands == 0 {
        return Err(Fail::Run(format!("{} reason=no_shards", engine.refuse)));
    }
    if bands != meta.len() {
        return Err(engine.refuse(format!(
            "reason=overflow field=shards level={bands} meta={}",
            meta.len()
        )));
    }
    let final_slot = engine.reduce(level)?;
    let acc = match final_slot {
        FoldSlot::Mem { acc, .. } => acc,
        disk @ FoldSlot::Disk { .. } => {
            let (acc, consumed) = load_slot(disk, engine.refuse, engine.stats.credit)?;
            if let Some((path, bytes)) = consumed {
                fs::remove_file(&path).map_err(|e| Fail::Run(format!("{}: {e}", path.display())))?;
                engine.stats.spill_bytes_read = engine
                    .stats
                    .spill_bytes_read
                    .checked_add(bytes)
                    .ok_or_else(|| engine.refuse("reason=overflow field=spill_bytes_read".into()))?;
                engine.stats.spill_live_bytes = engine
                    .stats
                    .spill_live_bytes
                    .checked_sub(bytes)
                    .ok_or_else(|| engine.refuse("reason=overflow field=spill_live_sub".into()))?;
                engine.stats.spill_files_deleted += 1;
            }
            acc
        }
    };
    let mut rows = 0u64;
    for (band_rows, _, _) in &meta {
        rows = rows
            .checked_add(*band_rows)
            .ok_or_else(|| engine.refuse("reason=overflow field=row_sum".into()))?;
    }
    if acc.rows() != rows {
        return Err(engine.refuse(format!("reason=row_sum accumulator={} shards={rows}", acc.rows())));
    }
    if engine.stats.spill_live_bytes != 0 || engine.stats.spill_files_deleted != engine.stats.spill_files_written {
        return Err(engine.refuse(format!(
            "reason=spill_cleanup live_bytes={} written={} deleted={}",
            engine.stats.spill_live_bytes,
            engine.stats.spill_files_written,
            engine.stats.spill_files_deleted
        )));
    }
    // A standalone range-fold emits its member bytes from this same
    // accumulator. Both the partial serialization and the member emission only
    // read the tree, so they run concurrently; a durable band fold keeps the
    // sequential accumulator-first order for its later trailer stage.
    let emit_trailer = if durable_acc { None } else { trailer_out };
    let (acc_bytes, acc_len, acc_sha, acc_heap) = if let Some(out) = emit_trailer {
        let acc_ref = &acc;
        let refuse = engine.refuse;
        std::thread::scope(|scope| -> Result<(Vec<u8>, u64, String, u64), Fail> {
            let handle = scope.spawn(move || -> Result<(), Fail> {
                let merged = acc_ref.finish_ref();
                write_trailer_bytes(&merged, docs, out)
            });
            let acc_bytes = acc.encode();
            let acc_len = acc_bytes.len() as u64;
            let acc_heap = acc.heap_bytes();
            let acc_sha = format!("{:x}", Sha256::digest(&acc_bytes));
            handle
                .join()
                .map_err(|_| Fail::Run(format!("{refuse} reason=trailer_thread_panicked")))??;
            Ok((acc_bytes, acc_len, acc_sha, acc_heap))
        })?
    } else {
        let acc_bytes = acc.encode();
        let acc_len = acc_bytes.len() as u64;
        let acc_heap = acc.heap_bytes();
        let acc_sha = format!("{:x}", Sha256::digest(&acc_bytes));
        (acc_bytes, acc_len, acc_sha, acc_heap)
    };
    let acc_name = format!("{BALANCED_FOLD_ACC_PREFIX}{acc_sha}.acc");
    let acc_path = tmp.join(&acc_name);
    // A persistent band fold publishes the content-addressed accumulator for a
    // later trailer stage; the standalone range-fold commands consume the same
    // final FoldAcc in memory and must not write and re-read it from the
    // ephemeral temp directory.
    if durable_acc {
        write_durable(&acc_path, &acc_bytes)?;
    }
    write_durable(&tmp.join(FOLD_DOCS), docs)?;

    let mut cumulative = 0u64;
    let mut ledger = String::new();
    for (band, (band_rows, tail_sha, payload_sha)) in meta.iter().enumerate() {
        cumulative = cumulative
            .checked_add(*band_rows)
            .ok_or_else(|| engine.refuse("reason=overflow field=ledger_rows".into()))?;
        ledger.push_str(&FoldClaim {
            band,
            rows: *band_rows,
            tail_sha256: tail_sha.clone(),
            payload_sha256: payload_sha.clone(),
            acc_file: acc_name.clone(),
            acc_bytes: acc_len,
            acc_sha256: acc_sha.clone(),
            acc_rows: cumulative,
        }
        .line());
        ledger.push('\n');
    }
    let staged = tmp.join("fold.balanced.ledger.tmp");
    write_durable(&staged, ledger.as_bytes())?;
    fs::rename(&staged, tmp.join(BALANCED_FOLD_LEDGER))
        .map_err(|e| format!("{}: {e}", tmp.join(BALANCED_FOLD_LEDGER).display()))?;
    fsync_dir(tmp)?;
    eprintln!(
        "build --pfp: BALANCED_FOLD shards={bands} merges={} rows={rows} acc_bytes={} acc_sha256={acc_sha} \
         workers_cap={BALANCED_FOLD_WORKERS} workers_used={} acc_heap_bytes={acc_heap} credit_bytes={} \
         resident_peak_bytes={} spill_files={} spill_files_deleted={} spill_bytes={} spill_bytes_read={} \
         spill_peak_bytes={}",
        engine.stats.merges,
        acc_len,
        engine.stats.max_workers_used,
        engine.stats.credit,
        engine.stats.max_resident_heap,
        engine.stats.spill_files_written,
        engine.stats.spill_files_deleted,
        engine.stats.spill_bytes_written,
        engine.stats.spill_bytes_read,
        engine.stats.spill_peak_bytes,
    );
    drop(acc_bytes);
    Ok(BalancedFoldResult { stats: engine.stats, acc })
}

/// One line of the fold ledger: which band went in, the bytes it contributed, and
/// the accumulator that came out of folding it. The shas are of the files as they
/// were read and written, not of a formula.
struct FoldClaim {
    band: usize,
    rows: u64,
    tail_sha256: String,
    payload_sha256: String,
    acc_file: String,
    acc_bytes: u64,
    acc_sha256: String,
    acc_rows: u64,
}

impl FoldClaim {
    fn line(&self) -> String {
        format!(
            "PFP_FOLD\t{}\t{}\t{}\t{}\t{}\t{}\t{}\t{}",
            self.band,
            self.rows,
            self.tail_sha256,
            self.payload_sha256,
            self.acc_file,
            self.acc_bytes,
            self.acc_sha256,
            self.acc_rows
        )
    }
    fn parse(text: &str) -> Option<FoldClaim> {
        let f: Vec<&str> = text.split('\t').collect();
        if f.len() != 9 || f[0] != "PFP_FOLD" {
            return None;
        }
        Some(FoldClaim {
            band: f[1].parse().ok()?,
            rows: f[2].parse().ok()?,
            tail_sha256: f[3].to_string(),
            payload_sha256: f[4].to_string(),
            acc_file: f[5].to_string(),
            acc_bytes: f[6].parse().ok()?,
            acc_sha256: f[7].to_string(),
            acc_rows: f[8].parse().ok()?,
        })
    }
}

/// THE ACCUMULATOR AND ITS LEDGER, opened from the scratch and advanced one band
/// at a time. Every refusal here is by band name: a band whose contribution the
/// accumulator does not claim is never quietly assumed in, and a fold is never
/// applied twice (folding a range into itself is the `CONTEXT_TRIE: merge: the
/// lower chain is not the tail of its vector` failure).
struct BandFold {
    tmp: PathBuf,
    docs: PathBuf,
    ledger: PathBuf,
    claims: Vec<FoldClaim>,
}

impl BandFold {
    fn open(tmp: &Path) -> Result<BandFold, Fail> {
        let balanced = tmp.join(BALANCED_FOLD_LEDGER);
        let ledger = if balanced.is_file() { balanced } else { tmp.join(FOLD_LEDGER) };
        let claims = match fs::read_to_string(&ledger) {
            Ok(text) => {
                let mut out: Vec<FoldClaim> = Vec::new();
                for line in text.lines().filter(|l| !l.is_empty()) {
                    let c = FoldClaim::parse(line).ok_or_else(|| {
                        Fail::Run(format!("FOLD_LEDGER_REFUSED field=line path={} text='{line}'", ledger.display()))
                    })?;
                    // The accumulator is a PREFIX of the bands: no gaps, no reordering.
                    if c.band != out.len() {
                        return Err(Fail::Run(format!(
                            "FOLD_LEDGER_REFUSED shard={} reason=not_prefix folded={} path={}",
                            c.band,
                            out.len(),
                            ledger.display()
                        )));
                    }
                    let rows: u64 = out.iter().map(|p| p.rows).sum::<u64>() + c.rows;
                    if rows != c.acc_rows {
                        return Err(Fail::Run(format!(
                            "FOLD_LEDGER_REFUSED shard={} reason=rows field=acc_rows stored={} shards_sum={rows}",
                            c.band, c.acc_rows
                        )));
                    }
                    out.push(c);
                }
                out
            }
            Err(e) if e.kind() == io::ErrorKind::NotFound => Vec::new(),
            Err(e) => return Err(Fail::Run(format!("{}: {e}", ledger.display()))),
        };
        if let Some(last) = claims.last() {
            let at = tmp.join(&last.acc_file);
            let len = fs::metadata(&at).map(|m| m.len()).unwrap_or(0);
            if len != last.acc_bytes {
                return Err(Fail::Run(format!(
                    "FOLD_LEDGER_REFUSED shard={} reason=accumulator_size path={} stored={} current={len}",
                    last.band,
                    at.display(),
                    last.acc_bytes
                )));
            }
        }
        Ok(BandFold { tmp: tmp.to_path_buf(), docs: tmp.join(FOLD_DOCS), ledger, claims })
    }

    /// What the ledger says band `band` contributed to the accumulator.
    fn claim(&self, band: usize) -> Option<&FoldClaim> {
        self.claims.iter().find(|c| c.band == band)
    }

    /// The accumulator a resume reads: the file the last ledger line names.
    fn acc(&self) -> Option<PathBuf> {
        self.claims.last().map(|c| self.tmp.join(&c.acc_file))
    }

    /// THE FOLD, for band `band` in band order. Called once per band, after the
    /// band's fragment is committed and its receipt is in the journal.
    ///
    /// Three dispositions, all decided from the ledger:
    ///  - the band's tail is gone and the ledger claims the band: the accumulator
    ///    already holds it (adoption). Nothing to read, nothing to fold.
    ///  - the band's tail is gone and the ledger does not claim it: REFUSED by
    ///    name. A resumed run must not lose a band's contribution to the trie.
    ///  - the band's tail is on disk: it is the seed (band 0 - `FoldAcc::start`
    ///    ALREADY holds it, so it is never folded into itself) or the next band to
    ///    fold in. Then the tail is unlinked, because the accumulator has it.
    fn absorb(&mut self, band: usize, tail: &Path) -> Result<(), Fail> {
        if !tail.is_file() {
            return match self.claim(band) {
                Some(c) => {
                    eprintln!(
                        "build --pfp: FOLD_ADOPT shard={band} rows={} acc_rows={} tail={} reason=accumulator_already_holds_it",
                        c.rows, c.acc_rows, c.tail_sha256
                    );
                    Ok(())
                }
                None => Err(Fail::Run(format!(
                    "FOLD_LEDGER_REFUSED shard={band} reason=partial_absent_and_not_in_accumulator \
                     folded={} path={} (adopting this band would drop its contribution to the context trie; \
                     re-run the band, or --no-resume to rebuild from zero)",
                    self.claims.len(),
                    tail.display()
                ))),
            };
        }
        let bytes = fs::read(tail).map_err(|e| format!("{}: {e}", tail.display()))?;
        let (payload, docs) = tail_parts(&bytes, band)?;
        let tail_sha = format!("{:x}", Sha256::digest(&bytes));
        let payload_sha = format!("{:x}", Sha256::digest(payload));
        // The map is one corpus map or this is not a band split of one stream.
        match fs::read(&self.docs) {
            Ok(kept) if kept != docs => {
                return Err(Fail::Run(format!(
                    "shard {band} context trailer reports {} document bytes, the fold's {}: the shards did not read \
                     one corpus map",
                    docs.len(),
                    kept.len()
                )))
            }
            Ok(_) => {}
            Err(e) if e.kind() == io::ErrorKind::NotFound => {
                write_durable(&self.docs, docs)?;
            }
            Err(e) => return Err(Fail::Run(format!("{}: {e}", self.docs.display()))),
        }
        // A BAND THE ACCUMULATOR ALREADY HOLDS IS NEVER FOLDED AGAIN. A re-run band
        // re-writes its tail (its fragment was deleted, the rows did not change), so
        // the bytes must be the ones the ledger recorded; anything else means the
        // accumulator below it is stale and cannot be repaired band by band.
        if let Some(c) = self.claim(band) {
            if c.payload_sha256 != payload_sha {
                return Err(Fail::Run(format!(
                    "FOLD_LEDGER_REFUSED shard={band} reason=folded_partial_differs stored={} current={payload_sha} \
                     (the accumulator holds a different partial for this band; --no-resume rebuilds from zero)",
                    c.payload_sha256
                )));
            }
            fs::remove_file(tail).map_err(|e| format!("{}: {e}", tail.display()))?;
            eprintln!(
                "build --pfp: FOLD_KEEP shard={band} rows={} tail_sha256={tail_sha} reason=accumulator_already_holds_it",
                c.rows
            );
            return Ok(());
        }
        if band != self.claims.len() {
            return Err(Fail::Run(format!(
                "FOLD_LEDGER_REFUSED shard={band} reason=accumulator_does_not_reach_it folded={} (shards fold in \
                 shard order into one accumulator; the shards below this one have not been folded)",
                self.claims.len()
            )));
        }
        {
            let mut acc = match self.acc() {
                None => {
                    // THE SEED RULE: band 0's partial IS the accumulator - `start`
                    // already holds it - so band 0 is never folded into the
                    // accumulator it seeded. Folding it again is the fold of a range
                    // against itself and the shape law refuses it.
                    ctx::FoldAcc::start(payload)
                }
                Some(at) => {
                    let last = self.claims.last().expect("an accumulator has a ledger line");
                    let bytes = fs::read(&at).map_err(|e| format!("{}: {e}", at.display()))?;
                    let sha = format!("{:x}", Sha256::digest(&bytes));
                    if sha != last.acc_sha256 {
                        return Err(Fail::Run(format!(
                            "FOLD_LEDGER_REFUSED shard={band} reason=accumulator_sha field={} stored={} current={sha}",
                            at.display(),
                            last.acc_sha256
                        )));
                    }
                    let mut acc = ctx::FoldAcc::resume(&bytes).ok_or_else(|| {
                        Fail::Run(format!("FOLD_LEDGER_REFUSED shard={band} reason=accumulator_unreadable path={}", at.display()))
                    })?;
                    drop(bytes);
                    if acc.rows() != last.acc_rows {
                        return Err(Fail::Run(format!(
                            "FOLD_LEDGER_REFUSED shard={band} reason=accumulator_rows stored={} current={}",
                            last.acc_rows,
                            acc.rows()
                        )));
                    }
                    acc.fold(payload);
                    acc
                }
            };
            let rows = acc.rows();
            let encoded = acc.encode();
            let name = fold_acc_name(band);
            let acc_sha = format!("{:x}", Sha256::digest(&encoded));
            write_durable(&self.tmp.join(&name), &encoded)?;
            let claim = FoldClaim {
                band,
                rows: payload_rows(payload),
                tail_sha256: tail_sha.clone(),
                payload_sha256: payload_sha.clone(),
                acc_file: name,
                acc_bytes: encoded.len() as u64,
                acc_sha256: acc_sha,
                acc_rows: rows,
            };
            drop(encoded);
            // THE LEDGER LINE GOES IN BEFORE THE TAIL DOES: the accumulator's name,
            // length and sha are on disk before the only other copy of this band's
            // partial is removed, so a break here costs re-running the fold of one
            // band, never its contribution.
            let mut f = fs::OpenOptions::new()
                .create(true)
                .append(true)
                .open(&self.ledger)
                .map_err(|e| format!("{}: {e}", self.ledger.display()))?;
            f.write_all(format!("{}\n", claim.line()).as_bytes())
                .and_then(|()| f.sync_data())
                .map_err(|e| format!("{}: {e}", self.ledger.display()))?;
            eprintln!(
                "build --pfp: FOLD shard={band} rows={} acc_rows={rows} acc_bytes={} tail_sha256={} payload_sha256={}",
                claim.rows, claim.acc_bytes, tail_sha, payload_sha
            );
            self.claims.push(claim);
        }
        // The accumulator holds this band now, so this band's partial is dead weight
        // (it is ~a whole trie at large K): that unlink IS the space saving.
        fs::remove_file(tail).map_err(|e| format!("{}: {e}", tail.display()))?;
        // Only the accumulator a resume would read is kept.
        for band_done in 0..band {
            let _ = fs::remove_file(self.tmp.join(fold_acc_name(band_done)));
        }
        Ok(())
    }

    /// The ledger's claim on a band must agree with that band's receipt: the rows
    /// the receipt was written for are the rows the ledger says went in. This is
    /// the tie between the fold and the journal, and it is what an adopted band is
    /// checked against.
    fn check_receipt(&self, journal: &Journal, band: usize) -> Result<(), Fail> {
        let Some(c) = self.claim(band) else { return Ok(()) };
        let Some(r) = journal.last(&format!("shard.{band}")) else {
            return Err(Fail::Run(format!(
                "FOLD_LEDGER_REFUSED shard={band} reason=no_receipt rows={} (the accumulator claims a shard the \
                 journal has no receipt for)",
                c.rows
            )));
        };
        let Some((_, stored)) = r.params.iter().find(|(k, _)| k == "rows") else {
            return Err(Fail::Run(format!("FOLD_LEDGER_REFUSED shard={band} reason=receipt_has_no_rows")));
        };
        if stored.parse::<u64>().ok() != Some(c.rows) {
            return Err(Fail::Run(format!(
                "FOLD_LEDGER_REFUSED shard={band} reason=receipt_rows receipt={stored} ledger={}",
                c.rows
            )));
        }
        Ok(())
    }
}

/// The rows a partial holds, read from its own header rather than assumed.
fn payload_rows(payload: &[u8]) -> u64 {
    u64::from_le_bytes(payload[24..32].try_into().expect("a partial carries its row count"))
}

/// Write a file and its directory entry before anything names it.
fn write_durable(at: &Path, bytes: &[u8]) -> Result<(), Fail> {
    let mut f = File::create(at).map_err(|e| format!("{}: {e}", at.display()))?;
    f.write_all(bytes).and_then(|()| f.sync_data()).map_err(|e| format!("{}: {e}", at.display()))?;
    if let Some(dir) = at.parent() {
        fsync_dir(dir)?;
    }
    Ok(())
}

/// The trailer `xsa_finish --assemble` attaches: the member payload and the
/// document map every band carried.
///
/// THE MEMBER IS EMITTED FROM THE ACCUMULATOR, not from a fold of K partials. The
/// accumulator is a PARTIAL (it has to be, to be foldable again), so the member is
/// emitted once here by `FoldAcc::finish` - the same single emission the K = 1
/// route performs, which is why the bytes are identical.
fn write_trailer_bytes(merged: &[u8], map: &[u8], out: &Path) -> Result<(), Fail> {
    let mut f = File::create(out).map_err(|e| format!("{}: {e}", out.display()))?;
    f.write_all(&(merged.len() as u64).to_le_bytes()).map_err(|e| format!("{}: {e}", out.display()))?;
    f.write_all(merged).map_err(|e| format!("{}: {e}", out.display()))?;
    f.write_all(map).map_err(|e| format!("{}: {e}", out.display()))?;
    f.sync_data().map_err(|e| format!("{}: {e}", out.display()))?;
    Ok(())
}

fn write_trailer(merged: &[u8], docs: &Path, out: &Path) -> Result<(), Fail> {
    let map = fs::read(docs).map_err(|e| format!("{}: {e}", docs.display()))?;
    write_trailer_bytes(merged, &map, out)
}

fn assemble_trailer(acc: &Path, docs: &Path, out: &Path) -> Result<(), Fail> {
    let bytes = fs::read(acc).map_err(|e| format!("{}: {e}", acc.display()))?;
    let folded = ctx::FoldAcc::resume(&bytes)
        .ok_or_else(|| Fail::Run(format!("FOLD_LEDGER_REFUSED reason=accumulator_unreadable path={}", acc.display())))?;
    drop(bytes);
    let merged = folded.finish();
    write_trailer(&merged, docs, out)
}

/// THE SHARD TREE'S DIRECTORY NAME. The split was called a "band" until this
/// rename, so a scratch written before it holds `bands/<k>/` and its receipts name
/// paths under that tree. A tree that already exists is REUSED under its own name
/// (RESUME_LEGACY_DIR, `-v`) instead of being re-partitioned under a new one: the
/// rename changes no byte of any file, so it is no reason to rebuild the stream. A
/// scratch with no tree yet gets `shards/`.
fn shard_root(tmp: &Path) -> &'static str {
    if tmp.join("shards").is_dir() || !tmp.join("bands").is_dir() {
        return "shards";
    }
    static NOTE: std::sync::Once = std::sync::Once::new();
    NOTE.call_once(|| {
        resume_note(
            "RESUME_LEGACY_DIR dir=bands reused=1 new_name=shards \
             reason=scratch_written_before_the_shards_rename",
        )
    });
    "bands"
}

/// One band's private directory under the scratch: its fragment, its own carry,
/// its trailer partial and the spool of its own writer. Nothing another band
/// writes lives here, so a band that dies leaves exactly one directory of
/// partial work and no band's proof names a file in it.
fn band_fragment_dir(tmp: &Path, band: usize) -> PathBuf {
    tmp.join(shard_root(tmp)).join(band.to_string())
}

/// THE PLAN FOR -K. `K` is the SPLIT: it fixes the durability unit (which
/// fragments exist to re-make), the merge arity, and each band's row count. `C`
/// is how many band children may run at once: it fixes the memory and CPU
/// pressure, and it is the only quantity a grant may lower. They are separate
/// numbers on purpose - C=1 walks a 100 GB build's bands one at a time on a
/// modest grant (trading time for memory) without changing what is durable.
///
/// The law is C x share <= the total `-m` grant. A band is two children (its
/// context worker and its writer) and the writers stay a chain (each waits for
/// the previous band's carry), so the slots the grant is divided over are C+1. That
/// division SIZES C and nothing else: there is no address-space limit on a child
/// (`address_space_limit=none` in the SHARD_PROCESSES line), because a limit that
/// binds converts "this band does not fit" into an opaque allocation abort.
struct BandPlan {
    concurrent: usize, // context workers in flight
    per_child: u64,    // one band child's SHARE of the grant: a schedule number
}

fn band_plan(bands: usize, requested: Option<usize>, per_child: Option<u64>, total: u64) -> Result<BandPlan, Fail> {
    let asked = requested.unwrap_or(bands);
    if asked < 1 || asked > bands {
        return Err(Fail::Usage(format!("--shard-concurrency {asked} is not 1..={bands} (shards in flight cannot exceed the --shards split)")));
    }
    let slots = asked + 1; // C contexts plus the one chained writer
    let per_child = match per_child {
        Some(g) if g > 0 => g,
        Some(_) => return Err(Fail::Usage("--shard-memory must be a positive size".into())),
        None => total / slots as u64,
    };
    if per_child == 0 {
        return Err(Fail::Run(format!(
            "SHARD_GRANT_REFUSED shards={bands} concurrency={asked} total_grant={total}: dividing the grant over \
             {slots} shard children gives 0 bytes each; raise -m or lower --band-concurrency"
        )));
    }
    // A per-band override can only LOWER the concurrency. It never raises it, and
    // it is never allowed to push C x grant past the total grant silently.
    let fits = (total / per_child) as usize;
    if fits < 2 {
        return Err(Fail::Run(format!(
            "SHARD_GRANT_REFUSED shards={bands} per_child_share={per_child} total_grant={total}: one shard's two \
             children alone would exceed the total grant ({per_child} x 2 > {total}), so there is no concurrency \
             that keeps C x share <= the total; raise -m or lower --band-memory"
        )));
    }
    let concurrent = asked.min(fits - 1).max(1);
    if concurrent != asked {
        eprintln!(
            "build --pfp: SHARD_GRANT_REDUCED shards={bands} asked_concurrency={asked} concurrency={concurrent} \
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

/// THE SHARD-PARALLEL PRODUCT. `--shards K` splits the ordered row stream into K
/// contiguous rank groups. A SHARD IS AN INDEPENDENT JOB; THE RADIX BINS INSIDE A
/// SHARD ARE ITS SORT BUCKETS - DO NOT CALL EITHER OF THEM BANDS. The producer cuts
/// where the byte changes and on the m1 block grid, and writes each group's rows to
/// its own file, then runs each shard's context and writer as CHILD PROCESSES
/// over that file. Each writer supplies the next writer's carry. There is no
/// state-only prepass or per-child address-space limit.
///
/// THE SHARDS ARE PROCESSES, not threads of one arena. Each shard owns
/// `shards/<k>/` (its fragment, its carry, its trailer partial, its writer spool)
/// and its own share of the `-m` grant, so (a) peak memory is C bands' peaks
/// instead of the whole split's, (b) a band that runs out of memory says so from
/// its own code path (an allocation abort, an exit status), which the driver
/// reports by band, stage, status and signal, and (c) a band's exit status is its
/// own. The driver reports every child's peak RSS from its own rusage, so the
/// independence claim is measured rather than asserted. K=1 never comes here: the
/// single chain above is its own path.
///
/// NO WRITER SHARES A CHI BITMAP. Each band appends the text positions IT
/// selected to its own fragment (`bands/<k>/chi`) and `--assemble` places every
/// fragment into one bitmap, rescans it once and encodes m5 from it. The old
/// design had all K writers OR into one SHARED_FILE, which was only safe because
/// the writers were serialized: a set is `bits[v>>3] |= mask`, a read-modify-write
/// of a byte two processes can share, so two writers touching one byte at once
/// lose a witness. Band k+1 starts as band k's writer is reaped because it still
/// needs band k's CARRY; ownership of the chi fragments is what will let the
/// writers overlap once the carries are chained ahead of them.
///
/// A BREAK COSTS ONE BAND. Every sub-stage here has its own receipt, so a reissue
/// adopts the row split, the prepass carries, each finished band and the trailer
/// that nothing has changed, and refuses damaged completed work:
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
    context_nav: &Path,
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
    range_summaries: bool,
    sideband: bool,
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
    let chi_frag = |band: usize| band_fragment_dir(tmp, band).join("chi");
    let carry_out = |band: usize| band_fragment_dir(tmp, band).join("carry");
    let tail_of = |band: usize| band_fragment_dir(tmp, band).join("tail");
    // RANGE SUMMARIES (opt-in): the producer's bounded per-range checkpoints and
    // the carry files the summary-only prepass materializes from them. They are
    // stage artifacts under the scratch, not a new public format.
    let summary_dir = tmp.join("range-summaries");
    let summary = |band: usize| summary_dir.join(format!("summary.{band}"));
    let summary_glob = summary_dir.join("summary.%d");
    let summary_carry_dir = tmp.join("summary-carries");
    let summary_carry = |band: usize| summary_carry_dir.join(format!("carry.{band}"));
    // The private per-shard LCP sideband. It is a peer of rows.<k>: emitted by
    // pfp_rows' own forward path, hashed into shard-rows, and consumed by the
    // matching shard context. It is never a later row-file repack.
    let sideband_glob = tmp.join("sideband.%d");
    let sideband_file = |band: usize| tmp.join(format!("sideband.{band}"));
    if range_summaries {
        fs::create_dir_all(&summary_dir).map_err(|e| format!("{}: {e}", summary_dir.display()))?;
        fs::create_dir_all(&summary_carry_dir)
            .map_err(|e| format!("{}: {e}", summary_carry_dir.display()))?;
    }
    for band in 0..bands {
        let dir = band_fragment_dir(tmp, band);
        fs::create_dir_all(&dir).map_err(|e| format!("{}: {e}", dir.display()))?;
    }
    // The two parameters every band sub-stage shares: only these change the bytes
    // of a split (the grants change the schedule, as everywhere else).
    let mut band_params = vec![
        ("shards".to_string(), bands.to_string()),
        ("sa_stride".to_string(), sa_stride.to_string()),
    ];
    // Default builds keep their historical receipt shape; the opt-in artifact
    // adds the parameter and the per-shard outputs/inputs below.
    if sideband {
        band_params.push(("sideband".to_string(), "1".to_string()));
    }
    if range_summaries {
        band_params.push(("range_summaries".to_string(), "1".to_string()));
    }
    // THE ROW SPLIT. rows.<k> is the one artifact every band's two workers read,
    // so adoption has to keep it for a band to re-run alone.
    let mut outs = vec![manifest.clone()];
    outs.extend((0..bands).map(rows));
    if sideband {
        outs.extend((0..bands).map(sideband_file));
    }
    if range_summaries {
        outs.extend((0..bands).map(summary));
    }
    if !journal.adopt("shard-rows", ins, &outs, &band_params)? {
        let mut cmd = vec![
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
        ];
        if range_summaries {
            // The producer already forwards every row; the tracker snapshots the
            // exact sweep/sample/boundary state at each cut while it does so.
            cmd.push("--band-summary-glob".into());
            cmd.push(path_arg(&summary_glob));
            cmd.push("--band-summary-histogram".into());
            cmd.push(path_arg(hist));
        }
        if sideband {
            cmd.push("--band-sideband-glob".into());
            cmd.push(path_arg(&sideband_glob));
        }
        phases.run("rows", &[cmd])?;
        journal.append(Receipt::build("shard-rows", &outs, ins, band_params.clone())?)?;
    }
    let split = band_split(&manifest, bands)?;
    // ONE SUMMARY-ONLY PREPASS. No row file is opened: continuity, the corpus
    // extent, every range's row/run prefix, the sample state and the cumulative
    // m13 repair list are validated from O(ranges) summary bytes, and carry.<k>
    // becomes the authenticated carry-in of range k.
    if range_summaries {
        let mut pre_inputs = vec![
            (manifest.clone(), sha256_file(&manifest)?),
            (hist.to_path_buf(), sha256_file(hist)?),
        ];
        let mut cmd = vec![
            tool(tools, "xsa_finish"),
            "--summary-prepass".into(),
            path_arg(&manifest),
        ];
        for band in 0..bands {
            let path = summary(band);
            pre_inputs.push((path.clone(), sha256_file(&path)?));
            cmd.push(path_arg(&path));
        }
        let pre_outputs: Vec<PathBuf> = (1..bands).map(summary_carry).collect();
        cmd.push("--carries-out".into());
        cmd.push(path_arg(&summary_carry_dir));
        cmd.push("--histogram".into());
        cmd.push(path_arg(hist));
        if !journal.adopt("shard-summary-prepass", &pre_inputs, &pre_outputs, &band_params)? {
            phases.run("summary-prepass", &[cmd])?;
            journal.append(Receipt::build(
                "shard-summary-prepass",
                &pre_outputs,
                &pre_inputs,
                band_params.clone(),
            )?)?;
        }
        let summary_bytes: u64 = (0..bands).map(|b| file_len(&summary(b))).sum::<Result<_,_>>()?;
        let carry_bytes: u64 = pre_outputs.iter().map(|p| file_len(p)).sum::<Result<_,_>>()?;
        eprintln!(
            "build --pfp: RANGE_SUMMARY_PREPASS ranges={bands} summaries={bands} carries={} \
             summary_bytes={summary_bytes} carry_bytes={carry_bytes} source=summary-only rows_read=0",
            pre_outputs.len()
        );
    }
    // Whether the run at band k's END continues into the band after it. The last
    // band ends the stream.
    let end_of = |band: usize| match split.get(band + 1) {
        Some(next) if next.fresh => "fresh",
        Some(_) => "continue",
        None => "end",
    };
    // THE UNION IS BUILT AT ASSEMBLE, from the bands' fragments. It is scratch, not
    // a receipt input, so a dead attempt's copy is simply replaced.
    let chi_union = tmp.join("chi.union");
    let mut rerun: Vec<usize> = Vec::new();
    // What one band's writer must produce, what it read, and what makes its bytes
    // change: its own range, and whether the run at its END continues into the
    // band that follows (a continued run is closed there, with its length).
    let band_spec = |band: usize| -> Result<(Vec<(String, String)>, Vec<PathBuf>, Vec<(PathBuf, String)>), Fail> {
        let b = split[band];
        let (first_row, count) = (b.first_row, b.rows);
        let mut params = band_params.clone();
        params.push(("first_row".to_string(), first_row.to_string()));
        params.push(("rows".to_string(), count.to_string()));
        params.push(("end_boundary".to_string(), end_of(band).to_string()));
        // The band's context TRAILER is deliberately absent: it is folded into the
        // running accumulator and unlinked as soon as its fold is durable, so a
        // receipt that named it would re-run the band on every resume. What proves
        // the band's partial is in the member is the fold ledger, checked against
        // this receipt's `rows` (BandFold::check_receipt).
        let outs = vec![frag(band), chi_frag(band), carry_out(band)];
        let mut inputs = ins.to_vec();
        inputs.push((rows(band), sha256_file(&rows(band))?));
        if sideband {
            inputs.push((sideband_file(band), sha256_file(&sideband_file(band))?));
        }
        if band > 0 {
            let carry_in = if range_summaries { summary_carry(band) } else { carry_out(band - 1) };
            inputs.push((carry_in.clone(), sha256_file(&carry_in)?));
        }
        Ok((params, outs, inputs))
    };
    // A BAND'S CARRY IS PRODUCED BY THE BAND BEFORE IT, DURING THE RUN, so the
    // inputs that decide whether band k may be adopted do not all exist when the
    // split is planned: band k-1's carry appears only when band k-1's writer
    // ends. Adoption is therefore resolved LAZILY, at each band's own turn, in
    // run order. A predecessor carry that is not on disk yet means "not
    // adoptable, run this band" - never an error, and never a receipt: a receipt
    // only ever names shas that were observed.
    // One band's two children, built at its turn: the context worker echoes the
    // band's rows and keeps its trailer, the writer turns the same rows into the
    // band's fragment. The writer does not read the context's trailer (the group
    // route merges it at assemble), so neither waits on the other.
    let band_stages = |band: usize| -> (Stage, Stage) {
        let (first_row, count) = (split[band].first_row, split[band].rows);
        let mut ctx_env = vec![("XSA_CTX_ROWS", format!("{first_row}:{}", first_row + count).into())];
        if sideband {
            ctx_env.push(("XSA_CTX_SIDEBAND", path_arg(&sideband_file(band))));
            ctx_env.push(("XSA_M20_LOOKUPS", "sideband".into()));
        }
        let ctx = Stage {
            label: format!("shard {band} context"),
            argv: vec![path_arg(exe), "stream-context".into(), path_arg(raw), path_arg(docs_map), path_arg(context_nav)],
            rows: rows(band),
            echo: 12 * count,
            stdout: Sink::Tail,
            env: ctx_env,
        };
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
            "--chi-fragment".into(),
            path_arg(&chi_frag(band)),
        ];
        // The band's END boundary is the next band's: a run that continues across it
        // stays open here and the next band's writer closes it whole.
        if end_of(band) != "end" {
            argv.push("--end-boundary".into());
            argv.push(end_of(band).into());
        }
        if band > 0 {
            argv.push("--carry-in".into());
            let carry_in = if range_summaries { summary_carry(band) } else { carry_out(band - 1) };
            argv.push(path_arg(&carry_in));
        }
        let writer = Stage {
            label: format!("shard {band} writer"),
            argv,
            rows: rows(band),
            echo: 0,
            stdout: Sink::Log,
            env: vec![("XSA_SA_STRIDE", sa_stride.to_string().into())],
        };
        (ctx, writer)
    };
    // ---------------------------------------------------------- the band driver
    // ONE PROCESS PER BAND, IN RUN ORDER. Every child below is a stage binary with
    // its own address space and its own exit status; nothing in this loop shares an
    // arena with a band. What the children run is exactly what they ran before this
    // driver existed (`stream-context` over the band's row file with XSA_CTX_ROWS,
    // and `xsa_finish --from-rows` with the band's range, carry-in, carry-out and
    // end boundary).
    //
    // The BANDS advance in order because band k's writer starts from band k-1's
    // carry: that is the same wire the prepass used to build ahead of time, now
    // resolved as the run goes. A band's own two children still run side by side.
    let mut peaks: Vec<(u64, u64)> = (0..bands).map(|_| (0u64, 0u64)).collect();
    let mut fold = BandFold::open(tmp)?;
    if !fold.claims.is_empty() {
        eprintln!(
            "build --pfp: FOLD_LEDGER folded={} acc={} acc_rows={} acc_bytes={}",
            fold.claims.len(),
            fold.claims.last().map(|c| c.acc_file.clone()).unwrap_or_default(),
            fold.claims.last().map(|c| c.acc_rows).unwrap_or(0),
            fold.claims.last().map(|c| c.acc_bytes).unwrap_or(0)
        );
    }
    let plan = band_plan(bands, concurrency, per_band_override, mem)?;
    if range_summaries {
        eprintln!(
            "build --pfp: SHARD_PROCESSES shards={bands} concurrency={} per_child_share={} total_grant={mem} \
             address_space_limit=none shards_in_flight={} reason=summary_carries schedule=concurrent",
            plan.concurrent, plan.per_child, plan.concurrent
        );
    } else {
        eprintln!(
            "build --pfp: SHARD_PROCESSES shards={bands} concurrency={} per_child_share={} total_grant={mem} \
             address_space_limit=none shards_in_flight=1 reason=carry_chain",
            plan.concurrent, plan.per_child
        );
    }
    let (tx, rx) = mpsc::channel::<(usize, io::Result<Vec<u8>>)>();
    let mut failure: Option<Fail> = None;
    let mut adopted = 0usize;
    let started = Instant::now();
    if range_summaries {
        // Every carry-in is already materialized, so the ranges have no order
        // dependency left. Plan them all up front and run up to the grant's
        // concurrency, publishing each band's receipt as its two children prove it.
        match summary_band_driver(
            journal,
            &mut fold,
            phases,
            &tx,
            &rx,
            &split,
            &plan,
            mem,
            &band_stages,
            &band_spec,
            &tail_of,
        ) {
            Ok(run) => {
                peaks = run.peaks;
                rerun = run.rerun;
                adopted = run.adopted;
                failure = run.failure;
            }
            Err(fail) => failure = Some(fail),
        }
    } else {
        for band in 0..bands {
            if let Err(fail) = check_signal() {
                failure = Some(fail);
                break;
            }
            let (params, outs, inputs) = band_spec(band)?;
            if journal.adopt(&format!("shard.{band}"), &inputs, &outs, &params)? {
                adopted += 1;
                // An adopted band's partial was unlinked after its fold, so this is
                // where the ledger proves the accumulator still holds it.
                if let Err(fail) = fold.check_receipt(journal, band).and_then(|()| fold.absorb(band, &tail_of(band))) {
                    failure = Some(fail);
                    break;
                }
                continue;
            }
            rerun.push(band);
            let (ctx, writer) = band_stages(band);
            // (pid, is_writer): the band's two children are never more than these two.
            let mut live: Vec<(libc::pid_t, bool)> = Vec::new();
            let mut tail_bytes: Option<io::Result<Vec<u8>>> = None;
            match spawn_stage(&ctx, &phases.log, &tx, band) {
                Ok(child) => live.push((child.id() as libc::pid_t, false)),
                Err(fail) => failure = Some(fail),
            }
            if failure.is_none() {
                match spawn_stage(&writer, &phases.log, &tx, band) {
                    Ok(child) => live.push((child.id() as libc::pid_t, true)),
                    Err(fail) => failure = Some(fail),
                }
            }
            while failure.is_none() && !live.is_empty() {
                let (pid, status, peak_kb) = match reap_measured() {
                    Ok(v) => v,
                    Err(e) => {
                        failure = Some(Fail::Run(format!("wait for shard children: {e}")));
                        break;
                    }
                };
                let Some(at) = live.iter().position(|c| c.0 == pid) else { continue };
                let (_, is_writer) = live.remove(at);
                let wall = started.elapsed().as_secs_f64();
                let stage = if is_writer { &writer } else { &ctx };
                let code = exit_code(status);
                if code != 0 {
                    // A BAND THAT DIES SAYS SO BY NAME. No child here carries an
                    // address-space limit, so nothing converts "this band does not fit"
                    // into a limit the driver guessed: the death is the child's own, and
                    // the driver names the band, the stage, the exit status and the
                    // signal. An allocation abort or an OOM kill is called that
                    // (SHARD_ALLOC_FAILED), never left as a bare -6. The bands already
                    // proved have their fragments, trailers and receipts on disk, so
                    // reissuing the identical command adopts them.
                    let why = match code < 0 {
                        true => format!("signal={}", -code),
                        false => format!("exit={code}"),
                    };
                    eprintln!(
                        "build --pfp: SHARD_REFUSAL shard={band} stage={} {why} rows={} per_child_share={} \
                         total_grant={mem} wall={wall:.3}s peak_kb={peak_kb}",
                        stage.label, split[band].rows, plan.per_child
                    );
                    if let Some(sig) = allocation_signal(code) {
                        eprintln!(
                            "build --pfp: SHARD_ALLOC_FAILED shard={band} stage={} exit={code} signal={sig} \
                             memory_enforced=none adopted_shards={adopted} pending_shards={}",
                            stage.label,
                            bands - band - 1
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
                } else {
                    peaks[band].0 = peak_kb;
                    let got = loop {
                        match rx.recv() {
                            Ok((index, v)) if index == band => break v,
                            Ok(_) => continue,
                            Err(_) => {
                                break Err(io::Error::new(io::ErrorKind::BrokenPipe, "shard context output reader is gone"))
                            }
                        }
                    };
                    tail_bytes = Some(got);
                }
            }
            if failure.is_some() {
                for (pid, _) in live.iter() {
                    unsafe { libc::kill(*pid, libc::SIGKILL) };
                }
                for (pid, _) in live.drain(..) {
                    let mut status: libc::c_int = 0;
                    unsafe { libc::waitpid(pid, &mut status, 0) };
                }
                break;
            }
            let tail = match tail_bytes.take() {
                Some(v) => v,
                None => Err(io::Error::new(io::ErrorKind::BrokenPipe, "shard context output reader is gone")),
            };
            // A BAND IS PUBLISHED THE MOMENT IT IS PROVED, not at the end of the
            // split: another band's failure then cannot cost this one its receipt,
            // and the identical command adopts it. Both of its inputs exist now - the
            // row file from the split and the predecessor's carry from the run - so
            // this is the first moment their shas can be observed.
            let at = tail_of(band);
            let published = tail
                .map_err(|e| Fail::Run(format!("shard {band} context: {e}")))
                .and_then(|tail| fs::write(&at, &tail).map_err(|e| Fail::Run(format!("{}: {e}", at.display()))))
                .and_then(|()| Receipt::build(&format!("shard.{band}"), &outs, &inputs, params))
                .and_then(|r| journal.append(r));
            if let Err(fail) = published {
                failure = Some(fail);
                break;
            }
            // THE FOLD, the moment the band is proved: its fragment is committed and its
            // receipt is in the journal, so its partial can join the accumulator and the
            // partial itself can go. Folding here rather than at assemble is what keeps
            // K partials of a whole trie off the disk.
            if let Err(fail) = fold.check_receipt(journal, band).and_then(|()| fold.absorb(band, &tail_of(band))) {
                failure = Some(fail);
                break;
            }
            eprintln!(
                "build --pfp: SHARD_PEAK shard={band} rows={} ctx_kb={} writer_kb={} shard_kb={}",
                split[band].rows,
                peaks[band].0,
                peaks[band].1,
                peaks[band].0 + peaks[band].1
            );
        }
    }
    // The measurement the independence claim rests on: one peak per BAND CHILD
    // from its own rusage, and their sum against the declared total.
    let sum_kb: u64 = rerun.iter().map(|&b| peaks[b].0 + peaks[b].1).sum();
    let max_band_kb: u64 = rerun.iter().map(|&b| peaks[b].0 + peaks[b].1).max().unwrap_or(0);
    eprintln!(
        "build --pfp: SHARD_MEMORY shards={bands} concurrency={} per_child_share={} total_grant={mem} \
         max_shard_kb={max_band_kb} shard_peak_sum_kb={sum_kb} rerun={} adopted={adopted}",
        plan.concurrent,
        plan.per_child,
        rerun.len()
    );
    drop(tx);
    if let Some(fail) = failure {
        phases.report_failure(&fail);
        return Err(fail);
    }
    // The trailer is emitted from the FOLDED ACCUMULATOR, once: it is a sub-stage of
    // its own so an adopted band's unchanged accumulator does not emit the member
    // again. Its inputs are the accumulator, its ledger and the document map, which
    // are the bytes it was built from (the band tails they replaced are consumed).
    if fold.claims.len() != bands {
        let fail = Fail::Run(format!(
            "FOLD_LEDGER_REFUSED shards={bands} folded={} (the accumulator does not hold every shard, so there is no \
             member to emit)",
            fold.claims.len()
        ));
        phases.report_failure(&fail);
        return Err(fail);
    }
    let trailer = tmp.join("trailer");
    let acc = fold.acc().expect("every shard is folded");
    let trailer_inputs = vec![
        (acc.clone(), sha256_file(&acc)?),
        (fold.ledger.clone(), sha256_file(&fold.ledger)?),
        (fold.docs.clone(), sha256_file(&fold.docs)?),
    ];
    if !journal.adopt("shard-trailer", &trailer_inputs, std::slice::from_ref(&trailer), &band_params)? {
        let merged_at = Instant::now();
        assemble_trailer(&acc, &fold.docs, &trailer)?;
        phases.note(&format!("build --pfp: trailers {:.3}s", merged_at.elapsed().as_secs_f64()));
        journal.append(Receipt::build("shard-trailer", &[trailer.clone()], &trailer_inputs, band_params.clone())?)?;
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
    for band in 0..bands {
        assemble.push("--chi".into());
        assemble.push(path_arg(&chi_frag(band)));
    }
    assemble.push("--grant".into());
    assemble.push(mem.to_string().into());
    assemble.push("--chi-union".into());
    assemble.push(path_arg(&chi_union));
    assemble.push("--trailer".into());
    assemble.push(path_arg(&trailer));
    phases.run("assemble", &[assemble])
}

/// The result of the summary-scheduled band run: the same per-band measurements
/// and dispositions the ordinary carry-chain loop reports.
struct SummaryBandRun {
    peaks: Vec<(u64, u64)>,
    rerun: Vec<usize>,
    adopted: usize,
    failure: Option<Fail>,
}

/// Receive one band's context trailer, retaining any other band's message that
/// arrives first. The context stdout reader thread sends exactly one message
/// per spawned context, indexed by band.
fn take_band_tail(
    rx: &mpsc::Receiver<(usize, io::Result<Vec<u8>>)>,
    pending: &mut [Option<io::Result<Vec<u8>>>],
    band: usize,
) -> io::Result<Vec<u8>> {
    loop {
        if let Some(v) = pending[band].take() {
            return v;
        }
        match rx.recv() {
            Ok((index, v)) => pending[index] = Some(v),
            Err(_) => {
                return Err(io::Error::new(
                    io::ErrorKind::BrokenPipe,
                    "shard context output reader is gone",
                ))
            }
        }
    }
}

/// THE SUMMARY-SCHEDULED BAND DRIVER. The summary prepass has already written
/// every range's carry-in, so there is no carry chain: each band's writer and
/// context may start as soon as a slot is free. Bands are still published in
/// completion order (one receipt each) and folded in range order, exactly as
/// the ordinary loop does. A band is adopted only after its own row file, its
/// summary-derived carry-in and all three of its outputs pass the journal.
#[allow(clippy::too_many_arguments)]
fn summary_band_driver(
    journal: &mut Journal,
    fold: &mut BandFold,
    phases: &mut Phases,
    tx: &mpsc::Sender<(usize, io::Result<Vec<u8>>)>,
    rx: &mpsc::Receiver<(usize, io::Result<Vec<u8>>)>,
    split: &[Band],
    plan: &BandPlan,
    total_grant: u64,
    band_stages: &dyn Fn(usize) -> (Stage, Stage),
    band_spec: &dyn Fn(usize) -> Result<(Vec<(String, String)>, Vec<PathBuf>, Vec<(PathBuf, String)>), Fail>,
    tail_of: &dyn Fn(usize) -> PathBuf,
) -> Result<SummaryBandRun, Fail> {
    let bands = split.len();
    let started = Instant::now();
    let mut peaks: Vec<(u64, u64)> = (0..bands).map(|_| (0u64, 0u64)).collect();
    let mut rerun: Vec<usize> = Vec::new();
    let mut specs = Vec::with_capacity(bands);
    for band in 0..bands {
        specs.push(band_spec(band)?);
    }
    let mut adopted_band = vec![false; bands];
    let mut adopted = 0usize;
    let mut pending = Vec::new();
    for band in 0..bands {
        let (params, outs, inputs) = &specs[band];
        if journal.adopt(&format!("shard.{band}"), inputs, outs, params)? {
            adopted_band[band] = true;
            adopted += 1;
        } else {
            pending.push(band);
        }
    }
    let mut stages: Vec<Option<(Stage, Stage)>> = (0..bands).map(|_| None).collect();
    for &band in &pending {
        stages[band] = Some(band_stages(band));
    }
    let mut tails: Vec<Option<io::Result<Vec<u8>>>> = (0..bands).map(|_| None).collect();
    let mut ctx_done = vec![false; bands];
    let mut writer_done = vec![false; bands];
    let mut published = vec![false; bands];
    for band in 0..bands {
        published[band] = adopted_band[band];
    }
    let mut finished = adopted;
    let mut live: Vec<(libc::pid_t, usize, bool)> = Vec::new();
    let mut active = 0usize;
    let mut next = 0usize;
    let mut failure: Option<Fail> = None;
    while failure.is_none() && finished < bands {
        if let Err(fail) = check_signal() {
            failure = Some(fail);
            break;
        }
        while failure.is_none() && active < plan.concurrent && next < pending.len() {
            let band = pending[next];
            next += 1;
            active += 1;
            let (ctx, writer) = stages[band].as_ref().expect("scheduled band has stages");
            match spawn_stage(ctx, &phases.log, tx, band) {
                Ok(child) => live.push((child.id() as libc::pid_t, band, false)),
                Err(fail) => failure = Some(fail),
            }
            if failure.is_none() {
                match spawn_stage(writer, &phases.log, tx, band) {
                    Ok(child) => live.push((child.id() as libc::pid_t, band, true)),
                    Err(fail) => failure = Some(fail),
                }
            }
        }
        if failure.is_some() {
            break;
        }
        if live.is_empty() {
            failure = Some(Fail::Run(format!(
                "RANGE_SUMMARY_SCHEDULER_STALLED bands={bands} finished={finished} pending={}",
                pending.len() - next
            )));
            break;
        }
        let (pid, status, peak_kb) = match reap_measured() {
            Ok(v) => v,
            Err(e) => {
                failure = Some(Fail::Run(format!("wait for shard children: {e}")));
                break;
            }
        };
        let Some(at) = live.iter().position(|c| c.0 == pid) else { continue };
        let (_, band, is_writer) = live.remove(at);
        let (ctx, writer) = stages[band].as_ref().expect("running band has stages");
        let stage = if is_writer { writer } else { ctx };
        let code = exit_code(status);
        let wall = started.elapsed().as_secs_f64();
        if code != 0 {
            let why = match code < 0 {
                true => format!("signal={}", -code),
                false => format!("exit={code}"),
            };
            eprintln!(
                "build --pfp: SHARD_REFUSAL shard={band} stage={} {why} rows={} per_child_share={} \
                 total_grant={} wall={wall:.3}s peak_kb={peak_kb}",
                stage.label, split[band].rows, plan.per_child, total_grant
            );
            if let Some(sig) = allocation_signal(code) {
                eprintln!(
                    "build --pfp: SHARD_ALLOC_FAILED shard={band} stage={} exit={code} signal={sig} \
                     memory_enforced=none adopted_shards={adopted} pending_shards={}",
                    stage.label,
                    bands - band - 1
                );
            }
            let name = Path::new(&stage.argv[0])
                .file_name()
                .map(|n| n.to_string_lossy().into_owned())
                .unwrap_or_default();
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
            let got = take_band_tail(rx, &mut tails, band);
            tails[band] = Some(got);
            ctx_done[band] = true;
        }
        if ctx_done[band] && writer_done[band] && !published[band] {
            let tail = tails[band].take().unwrap_or_else(|| {
                Err(io::Error::new(io::ErrorKind::BrokenPipe, "shard context output reader is gone"))
            });
            let (params, outs, inputs) = &specs[band];
            let at = tail_of(band);
            let published_now = tail
                .map_err(|e| Fail::Run(format!("shard {band} context: {e}")))
                .and_then(|tail| {
                    fs::write(&at, &tail).map_err(|e| Fail::Run(format!("{}: {e}", at.display())))
                })
                .and_then(|()| Receipt::build(&format!("shard.{band}"), outs, inputs, params.clone()))
                .and_then(|r| journal.append(r));
            if let Err(fail) = published_now {
                failure = Some(fail);
                break;
            }
            published[band] = true;
            finished += 1;
            active -= 1;
            rerun.push(band);
            eprintln!(
                "build --pfp: SHARD_PEAK shard={band} rows={} ctx_kb={} writer_kb={} shard_kb={}",
                split[band].rows,
                peaks[band].0,
                peaks[band].1,
                peaks[band].0 + peaks[band].1
            );
        }
    }
    if failure.is_some() {
        for (pid, _, _) in live.iter() {
            unsafe { libc::kill(*pid, libc::SIGKILL) };
        }
        for (pid, _, _) in live.drain(..) {
            let mut status: libc::c_int = 0;
            unsafe { libc::waitpid(pid, &mut status, 0) };
        }
    } else {
        // The fold is ordered even when the writers were not. Range summaries
        // let us merge the same compact partials as a balanced tree: leaves are
        // independent, and level pairs merge concurrently. The ledger is
        // written only after the complete accumulator is durable, so a break
        // re-runs a deterministic fold rather than inventing a prefix.
        let schedule_wall = started.elapsed().as_secs_f64();
        let fold_started = Instant::now();
        let tmp = fold.tmp.clone();
        let mut balanced_ok = true;
        if let Err(fail) = balanced_fold(&tmp, bands, tail_of, total_grant, true, None) {
            failure = Some(fail);
            balanced_ok = false;
        }
        if balanced_ok {
            match BandFold::open(&tmp) {
                Ok(reopened) => {
                    *fold = reopened;
                    for band in 0..bands {
                        if let Err(fail) = fold.check_receipt(journal, band) {
                            failure = Some(fail);
                            break;
                        }
                    }
                }
                Err(fail) => failure = Some(fail),
            }
        }
        eprintln!(
            "build --pfp: FOLD_TOTAL shards={bands} schedule_wall={schedule_wall:.6}s fold_wall={:.6}s mode=balanced",
            fold_started.elapsed().as_secs_f64()
        );
    }
    Ok(SummaryBandRun { peaks, rerun, adopted, failure })
}

/// The decoder owns a separate, content-checked stage. Keep its lock until PFP
/// has finished reading: another adapter must not replace these inputs mid-build.
fn agc_source(archive: &Path, parent: &Path, fresh: bool) -> Result<(PathBuf, PathBuf, File), Fail> {
    let archive = fs::canonicalize(archive).map_err(|e| format!("{}: {e}", archive.display()))?;
    if !archive.is_file() {
        return Err(Fail::Usage("--agc requires a regular archive file".into()));
    }
    let key = format!("{:x}", Sha256::digest(archive.as_os_str().as_bytes()));
    let dir = parent.join(format!(".xsa-agc-{}", &key[..16]));
    fs::create_dir_all(&dir).map_err(|e| format!("{}: {e}", dir.display()))?;
    let dir = fs::canonicalize(&dir).map_err(|e| format!("{}: {e}", dir.display()))?;
    let lock = lock_scratch(&dir)?;
    let (mut journal, _) = Journal::open(&dir.join("checkpoint.journal"), fresh)?;
    let inputs = [(archive.clone(),sha256_file(&archive)?)];
    let outputs = crate::agc_adapter::FILES.map(|f| dir.join(f));
    if !journal.adopt("agc", &inputs, &outputs, &[])? {
        let at = Instant::now();
        let result = crate::agc_adapter::decode(&archive, &dir, || TERM_SIGNAL.load(Ordering::Relaxed) != 0);
        check_signal()?;
        let (docs, bytes) = result.map_err(|e| format!("AGC {}: {e:#}", archive.display()))?;
        let seconds = format!("{:.3}", at.elapsed().as_secs_f64());
        let receipt = Receipt::build("agc", &outputs, &inputs, vec![
            ("contigs".into(), docs.to_string()), ("decode_seconds".into(), seconds.clone()),
        ])?;
        resume_note(&format!("AGC_ADAPTER archive={} contigs={docs} corpus_bytes={bytes} separators_stripped={docs} names_count={docs} names={} decode_seconds={seconds} bytes_written={}",
            archive.display(), dir.join("names.tsv").display(), receipt.outputs.iter().map(|o| o.2).sum::<u64>()));
        journal.append(receipt)?;
    }
    Ok((dir.join("corpus.bin"), dir, lock))
}

/// The degenerate/dataset lane's materializer: `--input FILE` or `--input DIR`
/// becomes the canonical dataset (corpus.bin + seps.bin + names.tsv +
/// MANIFEST.json) inside the scratch parent, with its own resume receipt like
/// the AGC decoder's. The lock is held until PFP has finished reading.
fn input_dataset_source(
    input: &Path,
    dir_input: bool,
    parent: &Path,
    fresh: bool,
) -> Result<(PathBuf, PathBuf, File, Option<(String, crate::corpus::DatasetInfo)>), Fail> {
    let abs = fs::canonicalize(input).map_err(|e| format!("--input {}: {e}", input.display()))?;
    if dir_input {
        if !abs.is_dir() {
            return Err(Fail::Usage(format!("--input {} is not a directory", abs.display())));
        }
    } else if !abs.is_file() {
        return Err(Fail::Usage(format!("--input {} is not a regular file", abs.display())));
    }
    let key = format!("{:x}", Sha256::digest(abs.as_os_str().as_bytes()));
    let dir = parent.join(format!(".xsa-dataset-{}", &key[..16]));
    fs::create_dir_all(&dir).map_err(|e| format!("{}: {e}", dir.display()))?;
    let dir = fs::canonicalize(&dir).map_err(|e| format!("{}: {e}", dir.display()))?;
    let lock = lock_scratch(&dir)?;
    let (mut journal, _) = Journal::open(&dir.join("checkpoint.journal"), fresh)?;
    let outputs = crate::corpus::DATASET_FILES.map(|f| dir.join(f));
    let mut current = Vec::new();
    if journal.last("dataset").is_some() {
        let paths = if dir_input {
            fs::read_dir(&abs).and_then(|es| es.map(|e| e.map(|e| e.path())).collect()).map_err(|e| e.to_string())?
        } else { vec![abs.clone()] };
        for path in paths { current.push((path.clone(),sha256_file(&path)?)); }
    }
    let fresh_info = if journal.adopt("dataset", &current, &outputs, &[])? { None } else {
        for f in crate::corpus::DATASET_FILES {
            let _ = fs::remove_file(dir.join(f));
        }
        let at = Instant::now();
        let result = if dir_input {
            crate::corpus::materialize_dir_dataset(&abs, &dir)
        } else {
            crate::corpus::materialize_file_dataset(&abs, &dir)
        };
        check_signal()?;
        let info = result.map_err(Fail::Run)?;
        let seconds = format!("{:.3}", at.elapsed().as_secs_f64());
        let inputs: Vec<(PathBuf, String)> = info
            .sources
            .iter()
            .map(|(p, s, _)| (PathBuf::from(p), s.clone()))
            .collect();
        let receipt = Receipt::build("dataset", &outputs, &inputs, vec![
            ("kind".into(), info.kind.clone()),
            ("docs".into(), info.doc_count.to_string()),
            ("names".into(), info.names_count.to_string()),
            ("corpus_bytes".into(), info.corpus_bytes.to_string()),
            ("materialize_seconds".into(), seconds.clone()),
        ])?;
        resume_note(&format!(
            "DATASET dir={} kind={} docs={} names={} corpus_bytes={} corpus_sha256={} sources={} materialize_seconds={seconds}",
            dir.display(),
            info.kind,
            info.doc_count,
            info.names_count,
            info.corpus_bytes,
            info.corpus_sha256,
            info.sources.len(),
        ));
        journal.append(receipt)?;
        Some((info.corpus_sha256.clone(), info))
    };
    Ok((dir.join("corpus.bin"), dir, lock, fresh_info))
}

fn run(args: &[OsString]) -> Result<(), Fail> {
    let a = parse(args)?;
    if a.no_resume && fs::symlink_metadata(&a.output).is_ok() {
        return Err(Fail::Usage(format!("output exists: {} (--no-resume never discards the public product)",a.output.display())));
    }
    let mode_requested = std::env::var_os("XSA_M20_LOOKUPS").is_some();
    let mut m20_mode = m20::Mode::get().map_err(|e| Fail::Usage(e.to_string()))?;
    // Shard context has an exact, sequential sideband produced with the row
    // split. Make it the default shape there; an explicit XSA_M20_LOOKUPS
    // (including direct) remains the A/B control.
    if !mode_requested && a.bands > 1 && a.consumers.is_none() && a.scanners.is_none() {
        m20_mode = m20::Mode::Sideband;
    }
    if matches!(m20_mode, m20::Mode::Profile | m20::Mode::Bucket)
        && (a.bands != 1 || a.consumers.is_some() || a.scanners.is_some())
    {
        return Err(Fail::Usage("XSA_M20_LOOKUPS=profile/bucket requires the single pipe (no consumers, scanners or shards)".into()));
    }
    if m20_mode == m20::Mode::Carry
        && (a.bands <= 1 || a.consumers.is_some() || a.scanners.is_some())
    {
        return Err(Fail::Usage("XSA_M20_LOOKUPS=carry requires shard ranges (no consumers or scanners)".into()));
    }
    if m20_mode == m20::Mode::Sideband {
        if a.bands <= 1 || a.consumers.is_some() || a.scanners.is_some() {
            return Err(Fail::Usage("XSA_M20_LOOKUPS=sideband requires --shards N > 1 (no consumers or scanners)".into()));
        }
        // The per-shard artifacts live under this build's scratch and are
        // journaled with shard-rows; no operator-supplied path is needed.
    }
    let launch = crate::identity::Launch::check(true, a.allow_stale_source).map_err(|e| Fail::Run(format!("{e:#}")))?;
    if a.verbose { launch.record(io::stderr().lock()).map_err(|e| e.to_string())?; }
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
    let mut workers = a.threads.to_string();
    let publish_parent = match a.output.parent() {
        Some(p) if !p.as_os_str().is_empty() => p.to_path_buf(),
        _ => PathBuf::from("."),
    };
    // THE SCRATCH IS THE OUTPUT'S OWN FILESYSTEM. A bare invocation names no scratch
    // path: -o's directory is derived, and the product is published into it by hard
    // link, so the scratch and the product are one filesystem by construction rather
    // than by a declaration the operator has to make correctly.
    let tmp_parent = a.tmpdir.clone().unwrap_or_else(|| publish_parent.clone());
    RESUME_VERBOSE.store(a.verbose, Ordering::Relaxed);
    let raw_source = matches!(a.source, Source::Raw { .. });
    let (build_route, route_reason) = select_build_route(&a, raw_source, mode_requested)?;
    let use_range_fragments = build_route == BuildRoute::RangeFragment;
    resume_note(&format!(
        "BUILD_ROUTE name={} reason={route_reason}",
        if use_range_fragments { "range-fragment" } else { "legacy" }
    ));
    // The dataset lane's proof, journaled into the build's own journal below.
    let mut dataset_note: Option<(PathBuf, crate::corpus::DatasetInfo)> = None;
    let mut corpus_sha_pre: Option<String> = None;
    let names_required = !raw_source;
    let (corpus, docs_map, _source_lock) = match a.source {
        Source::Raw { corpus, docs_map } => (corpus, docs_map, None),
        Source::Agc(path) => {
            let (corpus, map, lock) = agc_source(&path, &tmp_parent, a.no_resume)?;
            (corpus, map, Some(lock))
        }
        Source::Dataset(dir) => {
            let info = crate::corpus::validate_dataset(&dir).map_err(Fail::Run)?;
            corpus_sha_pre = Some(info.corpus_sha256.clone());
            dataset_note = Some((dir.clone(), info));
            (dir.join("corpus.bin"), dir, None)
        }
        Source::InputFile(path) => {
            let (corpus, map, lock, info) = input_dataset_source(&path, false, &tmp_parent, a.no_resume)?;
            if let Some((sha, info)) = info {
                corpus_sha_pre = Some(sha);
                dataset_note = Some((map.clone(), info));
            }
            (corpus, map, Some(lock))
        }
        Source::InputDir(path) => {
            let (corpus, map, lock, info) = input_dataset_source(&path, true, &tmp_parent, a.no_resume)?;
            if let Some((sha, info)) = info {
                corpus_sha_pre = Some(sha);
                dataset_note = Some((map.clone(), info));
            }
            (corpus, map, Some(lock))
        }
    };
    let raw = fs::canonicalize(&corpus).map_err(|e| format!("{}: {e}", corpus.display()))?;
    let metadata = fs::metadata(&raw).map_err(|e| format!("{}: {e}", raw.display()))?;
    let n = metadata.len();
    if !metadata.is_file() || n == 0 || n >= 1 << 43 {
        return Err(Fail::Usage("corpus must be a nonempty regular file shorter than 2^43 bytes".into()));
    }
    // Ordinary raw builds (the range-fragment route) let prep stages use the
    // bounded adaptive team; an explicit -j keeps its exact width and non-raw
    // legacy adapters keep the historical 4-worker default.
    if raw_source && !a.threads_explicit {
        workers = prep_default_workers(n, affinity()).to_string();
    }
    if !docs_map.join("seps.bin").is_file() {
        return Err(Fail::Usage("--docs-map must contain seps.bin".into()));
    }
    // Logical planning, NOT a filesystem quota. Include the open key/inverse
    // pair, bitmap, histogram and room for allocation rounding on native files.
    let budget = 65536.max(2 * n);
    let reserve = 16384.max(n / 8);
    // This path never resumes or imports experimental finish settings.
    std::env::remove_var("XSA_FINISH_SPOOL");
    let tools = match std::env::var_os("XSA_PFP_TOOLS") {
        Some(dir) => PathBuf::from(dir),
        None => crate::bundle::resolve()?,
    };
    let exe = std::env::current_exe().map_err(|e| format!("current executable: {e}"))?;

    let tmp = scratch_dir(&tmp_parent, &raw, &docs_map, &a.output, a.bands);
    fs::create_dir_all(&tmp).map_err(|e| format!("scratch {}: {e}", tmp.display()))?;
    for path in [&raw, &docs_map, &tmp] {
        if path.to_str().is_none() { return Err(Fail::Usage(format!("cannot record non-UTF-8 checkpoint path: {path:?}"))); }
    }
    let _scratch_lock = lock_scratch(&tmp)?;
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
    let tape = cols.join("parse.u64");
    let typemeta = cols.join("typemeta");
    let hist = cols.join("histogram");
    let inv = cols.join("inverse");
    // The product is built INSIDE the scratch and hard-linked to -o, so a re-run
    // rewrites the bytes the next attempt adopts, never the operator's file.
    let index = tmp.join("index");
    // The columns are this route's resume spools: with this set, the row producer
    // keeps parse.u64/typemeta/inverse instead of unlinking them, so re-running
    // one stage never has to re-parse the corpus to get its own input back.
    std::env::set_var("XSA_PFP_KEEP_COLUMNS", "1");

    let journal_at = tmp.join("checkpoint.journal");
    let (mut journal, stale) = Journal::open(&journal_at, a.no_resume)?;
    if journal.fused_pending || (journal.last("emit").is_none() && tmp.join(PFP_EMIT_CHECKPOINT).exists()) {
        return Err(format!("RESUME_REUSE_REFUSED stage=rows+emit field=durable_container_prefix_missing checkpoint={} (use --no-resume)",tmp.join(PFP_EMIT_CHECKPOINT).display()).into());
    }
    let record = fs::OpenOptions::new().create(true).append(true).open(&journal_at)
        .map_err(|e| format!("{}: {e}", journal_at.display()))?;
    launch.record(record).map_err(|e| format!("{}: {e}", journal_at.display()))?;
    // The finisher records its actual witness backing (including mmap fallback).
    std::env::set_var("XSA_CHECKPOINT_JOURNAL", &journal_at);
    fs::create_dir_all(&cols).map_err(|e| format!("{}: {e}", cols.display()))?;
    columns::refuse_legacy_columns(&cols)?;
    // THE DATASET LANE'S JOURNAL RECORD: the run's own receipt of the manifest
    // it validated (A1) or materialized (A2) - the manifest's sha as the input,
    // and the values the four pieces agreed on as the parameters. Nothing is
    // adopted from this line; it is the record of the document truth.
    if let Some((ds_dir, info)) = &dataset_note {
        let manifest = ds_dir.join("MANIFEST.json");
        let manifest_id = sha256_file(&manifest)?;
        journal.append(Receipt::build(
            "dataset",
            &[],
            &[(manifest, manifest_id)],
            vec![
                ("kind".into(), info.kind.clone()),
                ("docs".into(), info.doc_count.to_string()),
                ("names".into(), info.names_count.to_string()),
                ("corpus_bytes".into(), info.corpus_bytes.to_string()),
                ("corpus_sha256".into(), info.corpus_sha256.clone()),
            ],
        )?)?;
    }
    if a.no_resume {
        resume_note(&format!("RESUME_DISCARDED journal={} scratch_entries={stale}", journal_at.display()));
    }
    let map_seps = docs_map.join("seps.bin");
    let map_id = sha256_file(&map_seps)?;
    let sa_stride = sa_stride()?;

    let typed = a.naming == Naming::Typed;
    let vocab = cols.join("vocab");
    let mut parse_out = vec![tape.clone(), typemeta.clone(), hist.clone()];
    if typed { parse_out.push(vocab.clone()); }
    let rank_out = vec![inv.clone()];
    // What the emit stage's receipt names. On the band route that is the whole
    // assembled container AND every band's finished fragment and the merged
    // trailer. A changed completed fragment is an integrity failure.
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
    let emit_name = if a.bands > 1 { "shards" } else { "emit" };
    // Only what changes the bytes is recorded. The memory grant and the thread
    // count are absent on purpose: they change the schedule, not the product, so
    // reissuing with a different -m or -j adopts the same stage outputs.
    // An explicitly requested naming experiment must not adopt a fused parse
    // and report it as a measurement. Keep the default receipt unchanged.
    let typed_bin = tools.join("typed_tape");
    let parse_params = match a.naming {
        Naming::Shipped => vec![
            ("tape_format".into(), "XSCIDS01".into()),
            ("typemeta_format".into(), "XSCTYP01".into()),
        ],
        Naming::HashSplit => vec![
            ("naming".into(), "hash-split".into()),
            ("tape_format".into(), "XSCIDS01".into()),
            ("typemeta_format".into(), "XSCTYP01".into()),
        ],
        Naming::Typed => vec![("naming".into(), "typed".into()), ("typed_sha256".into(), sha256_file(&typed_bin)?)],
    };
    // A typed parse owns FOUR files, including vocab. Never overwrite a
    // different ownership unit in place while a downstream receipt survives.
    if journal.last("parse").is_some_and(|r| r.params.iter().any(|(k,v)| k == "naming" && v == "typed") != typed) {
        return Err("RESUME_REUSE_REFUSED stage=parse field=naming typed ownership differs; use fresh scratch".to_string().into());
    }
    // A legacy recursive inverse may have been induced from phrases compared
    // at byte offset 2 instead of after two u64 IDs. Its SHA certifies those
    // bytes, not their order. The byte parse columns themselves are unaffected.
    let rank_params = vec![
        ("id_phrase_order".to_string(), "whole_u64".to_string()),
        ("tape_format".to_string(), "XSCIDS01".to_string()),
        ("inverse_format".to_string(), "XSCINV01".to_string()),
    ];
    let mut emit_params = vec![
        ("shards".to_string(), a.bands.to_string()),
        ("sa_stride".to_string(), sa_stride.to_string()),
    ];
    if a.range_summaries {
        emit_params.push(("range_summaries".into(), "1".into()));
    }

    if !use_range_fragments
        && (m20_mode != m20::Mode::Direct
            || journal.last(emit_name).is_some_and(|r| r.params.iter().any(|(k, _)| k == "m20_lookups")))
    {
        emit_params.push(("m20_lookups".into(), m20_mode.name().into()));
    }

    let names_path = docs_map.join("names.tsv");
    let names = match fs::symlink_metadata(&names_path) {
        Err(e) if e.kind() == io::ErrorKind::NotFound && !names_required => None,
        Err(e) => return Err(Fail::Run(format!("{}: {e}", names_path.display()))),
        Ok(_) if !names_path.is_file() => return Err(Fail::Run(format!("{} is not a regular names.tsv file", names_path.display()))),
        Ok(_) => {
            let tsv = crate::docnames::NamesTsv::read(&names_path)?;
            emit_params.push(("names_count".into(), tsv.count.to_string()));
            emit_params.push(("names_bytes".into(), tsv.member_bytes().to_string()));
            Some(tsv)
        }
    };
    let index_name = index.to_string_lossy().into_owned();
    let last_product = journal.receipt.iter().rev().find(|r| matches!(r.name.as_str(), "emit" | "shards" | "bands"));
    let route_changed = last_product.is_some_and(|r| (r.name == "emit") != (a.bands == 1));
    let product_at_output = match fs::symlink_metadata(&a.output) {
        Err(_) => None,
        Ok(_) => {
            let recorded = last_product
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
    // A later receipt proves the earlier stage was not fresh work. Never
    // fill a hole in a checkpoint by overwriting its surviving evidence.
    for (prior, later) in [("parse", "rank"), ("rank", "vocab"), ("vocab", "emit"), ("vocab", "shards"), ("vocab", "rows"), ("vocab", "shard-rows")] {
        if journal.last(prior).is_none() && journal.last(later).is_some() {
            return Err(format!("RESUME_REUSE_REFUSED stage={prior} field=no_receipt downstream={later}").into());
        }
    }
    // Old rank_tape used anonymous level directories and never receipted
    // their outputs. A leftover tree is not evidence that rank never ran.
    if journal.last("rank").is_none() {
        for e in fs::read_dir(&cols).map_err(|e| e.to_string())? {
            let e = e.map_err(|e| e.to_string())?;
            let name = e.file_name();
            if name.as_bytes().starts_with(b"level-") && (name != "level-1" || journal.last("id-parse.1").is_none()) {
                return Err(format!("RESUME_REUSE_REFUSED stage=id-parse.1 field=unreceipted_level path={}",e.path().display()).into());
            }
        }
    }
    // A fresh typed scanner hashes exactly the bytes it sees. On reissue RAW
    // must be authenticated independently before any typed receipt is adopted.
    let mut parse_inputs = Vec::new();
    // An ordinary fresh parse has no receipt to validate, so its raw-input
    // digest is computed on a private thread while the parse stage runs; the
    // receipt is built only after both finish, from the same bytes.
    let mut raw_hash: Option<std::thread::JoinHandle<Result<String, Fail>>> = None;
    let parse_stored = journal.last("parse").is_some();
    if !typed || parse_stored {
        match &corpus_sha_pre {
            Some(sha) => parse_inputs.push((raw.clone(), sha.clone())),
            None if !typed && !parse_stored => {
                let source = raw.clone();
                raw_hash = Some(std::thread::spawn(move || sha256_file(&source)));
                parse_inputs.push((raw.clone(), String::new()));
            }
            None => parse_inputs.push((raw.clone(), sha256_file(&raw)?)),
        }
    }
    let parse_stage = (|| -> Result<bool, Fail> {
        if journal.adopt("parse", &parse_inputs, &parse_out, &parse_params)? {
            return Ok(false);
        }
        let parse_dir = tmp.join("parse-work");
        if parse_dir.exists() { return Err(format!("RESUME_REUSE_REFUSED stage=parse field=incomplete_workspace path={}", parse_dir.display()).into()); }
        fs::create_dir(&parse_dir).map_err(|e| e.to_string())?;
        if typed {
            let projected = typed::project(&mut phases, &typed_bin, &raw, &parse_dir, n, &journal_at, budget, a.typed_scratch, grant.at("typed"));
            match projected {
                Ok(sha) => parse_inputs.push((raw.clone(), sha)),
                Err(e) => { fs::remove_dir_all(&parse_dir).map_err(|e| e.to_string())?; return Err(e); }
            }
        } else {
            let mut cmd = vec![tool(&tools, "pfp_parse")];
            if a.naming == Naming::HashSplit { cmd.push("--naming=hash-split".into()); }
            cmd.extend([path_arg(&raw), path_arg(&parse_dir), workers.clone().into(),
                        grant.at("parse").to_string().into(), budget.to_string().into()]);
            phases.run("parse", &[cmd])?;
        }
        for dst in &parse_out {
            let src = parse_dir.join(dst.file_name().unwrap());
            if typed { File::open(&src).and_then(|f| f.sync_all()).map_err(|e| e.to_string())?; }
            fs::rename(src, dst).map_err(|e| e.to_string())?;
        }
        if typed { File::open(&cols).and_then(|d| d.sync_all()).map_err(|e| e.to_string())?; }
        fs::remove_dir_all(parse_dir).map_err(|e| e.to_string())?;
        Ok(true)
    })();
    let hashed = if parse_stage.is_ok() {
        match raw_hash.take() {
            Some(h) => Some(h.join().map_err(|_| Fail::Run("parse: input hash thread panicked".into()))??),
            None => None,
        }
    } else {
        None
    };
    if parse_stage? {
        if let Some(sha) = hashed { parse_inputs[0].1 = sha; }
        journal.append(Receipt::build("parse", &parse_out, &parse_inputs, parse_params.clone())?)?;
    }
    let raw_id = &parse_inputs[0].1;
    // The bitmap can open before the row producer retires its inputs.
    let bitmap = (n + 8) / 8;
    let tape_len = file_len(&tape)?;
    let typemeta_len = file_len(&typemeta)?;
    let ids_h = columns::read_ids(&tape).map_err(|e| format!("{}: {e}", tape.display()))?;
    let meta_h = columns::read_type(&typemeta).map_err(|e| format!("{}: {e}", typemeta.display()))?;
    if ids_h.k != meta_h.k || ids_h.m != meta_h.m || meta_h.n != n
        || tape_len != columns::ids_size(&ids_h) || typemeta_len != columns::type_size(&meta_h)
    {
        return Err(Fail::Run(format!(
            "PFP_COLUMN_REFUSED name=parse.u64+typemeta field=geometry n={} tape_m={} tape_k={} meta_m={} meta_k={} meta_n={}",
            n, ids_h.m, ids_h.k, meta_h.m, meta_h.k, meta_h.n
        )));
    }
    let projected_inv = columns::inv_size(ids_h.m);
    if tape_len + typemeta_len + projected_inv + 2048 + bitmap > budget - reserve {
        return Err(Fail::Run("PFP columns, inverse and v10 bitmap exceed scratch budget".into()));
    }
    let tape_sha = receipt_output_sha(&journal, "parse", &tape)?;
    let typemeta_sha = receipt_output_sha(&journal, "parse", &typemeta)?;
    let hist_sha = receipt_output_sha(&journal, "parse", &hist)?;
    let rank_inputs = [(tape.clone(), tape_sha.clone()), (typemeta.clone(), typemeta_sha.clone())];
    // A completed leaf/lift can predate the composite rank receipt by one
    // journal append. Validate that child rather than deleting its inverse.
    let rank_ok = if journal.last("rank").is_none() && (journal.last("leaf.1").is_some() || journal.last("lift.1").is_some()) { false }
        else { journal.adopt("rank", &rank_inputs, &rank_out, &rank_params)? };
    if !rank_ok {
        if typed { typed::downstream(&tmp, &journal_at, budget, a.typed_scratch, file_len(&vocab)?)?; }
        let free = budget - reserve - tape_len - typemeta_len - file_len(&hist)?;
        let fresh = rank_tape(&mut phases, &mut journal, &tools, &tape, &tape_sha, meta_h.k, &inv, &workers, grant.at("rank"), free, 1)?;
        let receipt = match fresh {
            Some((sha, bytes)) => Receipt::build_verified_single_output("rank", &rank_out, &rank_inputs, rank_params, &sha, bytes)?,
            None => Receipt::build("rank", &rank_out, &rank_inputs, rank_params)?,
        };
        journal.append(receipt)?;
    }
    // The composite receipt is now durable: it subsumes the recursive tree.
    let inv_sha = receipt_output_sha(&journal, "rank", &inv)?;
    let levels = cols.join("level-1");
    if levels.exists() { fs::remove_dir_all(levels).map_err(|e| e.to_string())?; }
    // The type table is not a rank input. Materialize after the recursive rank
    // workspaces retire, without changing their grant or census decision.
    let k = meta_h.k;
    // The ordinary vocab writer scatters payload through a corpus-sized
    // destination. Below the measured non-resident regime that is the cheaper
    // shape; at scale the bucket writer is both faster (10 GB: 373.686 s ->
    // 102.87 s) and exact. Select it by the corpus size, not by a stale default.
    let bucket_estimate = n.saturating_mul(186) / 100; // measured 1.85082 bytes/corpus byte, rounded up
    let bucket_fits = bucket_estimate <= grant.at("vocab");
    let bucket_vocab = !typed && (a.bucket_vocab || (n >= (8u64 << 30) && bucket_fits));
    if bucket_vocab && !a.bucket_vocab {
        eprintln!(
            "build --pfp: VOCAB_WRITER buckets reason=nonresident_destination estimate={bucket_estimate} grant={}",
            grant.at("vocab")
        );
    } else if !a.bucket_vocab && n >= (8u64 << 30) {
        eprintln!(
            "build --pfp: VOCAB_WRITER ordinary reason=bucket_workspace_exceeds_grant estimate={bucket_estimate} grant={}",
            grant.at("vocab")
        );
    }
    let mut vocab_params = vec![
        ("k".to_string(), k.to_string()),
        ("typemeta_format".into(), "XSCTYP01".into()),
    ];
    if bucket_vocab { vocab_params.push(("writer".into(), "buckets".into())); }
    let inputs = [(raw.clone(), raw_id.clone()), (tape.clone(), tape_sha.clone()), (typemeta.clone(), typemeta_sha.clone())];
    if typed { vocab_params.extend_from_slice(&parse_params); }
    // Only the typed parse receipt can vouch for vocab before the vocab
    // receipt exists (e.g. an interrupted recursive lift). Once banked,
    // validate the ordinary vocab dependency set, not just its output hash.
    let vocab_missing = journal.last("vocab").is_none();
    if (typed && vocab_missing) || !journal.adopt("vocab", &inputs, std::slice::from_ref(&vocab), &vocab_params)? {
        if typed && !vocab_missing {
            return Err("RESUME_REUSE_REFUSED stage=vocab field=writer (typed parse owns vocab)".to_string().into());
        }
        if !typed {
            if vocab.exists() {
                fs::remove_file(&vocab).map_err(|e| format!("{}: {e}", vocab.display()))?;
            }
            let mode = if bucket_vocab { "vocab-buckets" } else { "vocab" };
            let mut cmd = vec![tool(&tools, "pfp_parse"), mode.into(), path_arg(&raw), path_arg(&cols)];
            cmd.push(grant.at("vocab").to_string().into());
            cmd.push(workers.clone().into());
            phases.run("vocab", &[cmd])?;
        }
        // The ordinary writer leaves its bytes dirty in the page cache; sync
        // the file while the receipt digest is computed from those same bytes,
        // and append the receipt only after both have finished.
        let vocab_sync = !typed;
        let vocab_for_sync = vocab.clone();
        let synced = if vocab_sync {
            Some(std::thread::spawn(move || -> Result<(), Fail> {
                let f = File::open(&vocab_for_sync).map_err(|e| format!("{}: {e}", vocab_for_sync.display()))?;
                f.sync_data().map_err(|e| format!("sync {}: {e}", vocab_for_sync.display()))?;
                Ok(())
            }))
        } else {
            None
        };
        let receipt = Receipt::build("vocab", std::slice::from_ref(&vocab), &inputs, vocab_params)?;
        if let Some(h) = synced {
            h.join().map_err(|_| Fail::Run("vocab: sync thread panicked".into()))??;
        }
        let (_, sha, bytes) = &receipt.outputs[0];
        let note = format!("PFP_VOCAB k={k} bytes={bytes} sha={sha}");
        phases.note(&note);
        journal.append_with_note(receipt, &format!("{note}\n"))?;
    }
    let (_, vocab_sha, vocab_bytes) = journal.last("vocab").and_then(|r| r.outputs.first()).cloned()
        .ok_or_else(|| Fail::Run("missing vocab output receipt".into()))?;
    let prepared = start.elapsed().as_secs_f64();
    // The posting cap is advisory. Price the live type table too; an
    // over-budget posting reports the overage, not a fictitious fit.
    let nav_bytes = forward::nav_bytes(n, ids_h.m);
    let cap = (budget - reserve - 2048 - bitmap).saturating_sub(vocab_bytes + nav_bytes).max(1);
    // The bytes this stage reads, by sha. Both routes record them, and the band
    // route hands them to `band-rows`, because a row split is only as good as the
    // columns it was ordered from.
    let mut emit_ins = vec![
        (raw.clone(), raw_id.clone()),
        (map_seps.clone(), map_id.clone()),
        (hist.clone(), hist_sha.clone()),
        (tape.clone(), tape_sha.clone()),
        (typemeta.clone(), typemeta_sha.clone()),
        (vocab.clone(), vocab_sha.clone()),
        (inv.clone(), inv_sha.clone()),
    ];
    if let Some(tsv) = &names { emit_ins.push((names_path.clone(), tsv.sha256.clone())); }
    if let Some(k) = a.scanners { emit_params.push(("scanners".into(), k.to_string())); }
    let fused = a.bands == 1 && a.scanners.is_none();
    // Old single-stream receipts already certify the joint output. Record
    // the durability unit explicitly on new ones without invalidating them.
    if fused {
        if use_range_fragments {
            emit_params.push(("range_native".into(), "fragments".into()));
            emit_params.push(("m20_lookups".into(), "sideband".into()));
            emit_params.push(("unit".into(), "range-fragment".into()));
        } else if journal.last(emit_name).is_none_or(|r| r.params.iter().any(|(k,_)| k == "unit")) {
            emit_params.push(("unit".into(), "rows+emit".into()));
        }
    }
    let range_dir = tmp.join("scan-ranges");
    let mut range_files = Vec::new();
    let mut range_params = Vec::new();
    if let Some(k) = a.scanners {
        range_files.push(range_dir.join("ranges.json"));
        range_files.extend((0..k).map(|i| range_dir.join(format!("rows.{i}"))));
        range_params.push(("scanners".into(), k.to_string()));
        if std::env::var("XSA_PFP_CUT_INSIDE_RUN").as_deref() == Ok("1") {
            range_params.push(("cut_inside_run".into(), "1".into()));
        }
    }
    let rows_ins: Vec<_> = emit_ins.iter().filter(|(p,_)| p != &map_seps && p != &hist && p != &names_path).cloned().collect();
    // Once the container is sealed its receipt subsumes the retired scanner
    // spools. Cross-check their recorded hashes; never recreate them to adopt.
    let base_inputs = emit_ins.len();
    if let Some(r) = journal.last("rows").filter(|r| !range_files.is_empty() && r.params == range_params) {
        for p in &range_files {
            let (_,h,_) = r.outputs.iter().find(|(path,_,_)| Path::new(path) == p).ok_or_else(||
                format!("RESUME_REUSE_REFUSED stage=rows field=output_unrecorded path={}",p.display()))?;
            emit_ins.push((p.clone(),h.clone()));
        }
    }
    let shard_files: Vec<_> = if a.bands > 1 {
        (0..a.bands).flat_map(|i| ["group", "carry", "chi"].map(|n| band_fragment_dir(&tmp,i).join(n)))
            .chain([tmp.join("trailer")]).collect()
    } else { Vec::new() };
    if a.bands > 1 && !route_changed && journal.last(emit_name).is_some_and(|r| r.params.iter().any(|(k,v)| (k=="shards" || k=="bands") && v==&a.bands.to_string())) {
        for p in &shard_files { emit_ins.push((p.clone(),sha256_file(p)?)); }
    }
    let emit_ok = if route_changed || (journal.last(emit_name).is_none() && !index.exists()) { false }
        else { journal.adopt(emit_name, &emit_ins, &emit_out, &emit_params)? };
    if fused && emit_ok {
        let unit = emit_params.iter().find(|(k,_)| k == "unit").map(|(_,v)| v.as_str()).unwrap_or("legacy-container");
        resume_note(&format!("RESUME_UNIT stage=emit unit={unit}"));
    }
    let rows_adopted = !emit_ok && a.scanners.is_some() && journal.adopt("rows", &rows_ins, &range_files, &range_params)?;
    let mut published_product: Option<crate::range_fragment::PublishedProduct> = None;
    if !emit_ok {
        if typed { typed::downstream(&tmp, &journal_at, budget, a.typed_scratch, vocab_bytes)?; }
        if use_range_fragments {
            let mut keep: Vec<&str> = PFP_COLUMNS.to_vec();
            keep.extend_from_slice(&["range-fragment-work", "index"]);
            retire_working_set(&tmp, &keep)?;
            let geometry = range_fragment_geometry(n, a.threads, a.threads_explicit, affinity(), &grant);
            let fold_credit = grant.at("fold");
            let work = tmp.join("range-fragment-work");
            let mut rf: Vec<String> = vec![
                "--pfp".into(), raw.to_string_lossy().into_owned(),
                "--docs-map".into(), docs_map.to_string_lossy().into_owned(),
                "--range-native-internal".into(), cols.to_string_lossy().into_owned(),
                "--range-native-work".into(), work.to_string_lossy().into_owned(),
                "--range-native-fragments".into(),
                "--range-native-groups".into(), geometry.groups.to_string(),
                "--range-native-workers".into(), geometry.workers.to_string(),
                "--range-native-expand-lanes".into(), geometry.lanes.to_string(),
                "--range-native-target".into(), geometry.target.to_string(),
                "--range-native-grant".into(), geometry.grant.to_string(),
                "--range-native-cap".into(), geometry.grant.to_string(),
                "--range-native-fold-credit".into(), fold_credit.to_string(),
                "-o".into(), index.to_string_lossy().into_owned(),
                "--allow-unpinned".into(),
            ];
            if !a.verbose { rf.push("--range-native-quiet".into()); }
            if work.join("range-fragment/journal.json").exists() {
                rf.push("--range-native-resume".into());
            }
            let verified = crate::range_fragment::VerifiedInputs {
                raw: (file_len(&raw)?, raw_id.to_string()),
                map_seps: (file_len(&map_seps)?, map_id.clone()),
                columns: [
                    (file_len(&tape)?, tape_sha.clone()),
                    (file_len(&typemeta)?, typemeta_sha.clone()),
                    (file_len(&vocab)?, vocab_sha.clone()),
                    (file_len(&inv)?, inv_sha.clone()),
                    (file_len(&hist)?, hist_sha.clone()),
                ],
            };
            published_product = crate::range_fragment::internal_build_command_verified(&rf, verified)
                .map_err(|e| Fail::Run(format!("range-fragment: {e}")))?;
        } else {
        if fused && !emit_params.iter().any(|(k,_)| k == "unit") { emit_params.push(("unit".into(), "rows+emit".into())); }
        if m20_mode == m20::Mode::Bucket {
            let workspace = m20::workspace(n as usize + 1) as u64;
            let scratch = 15 * (n + 1); // selectors + results, after retiring requests bucket by bucket
            let grant = grant.at("m20");
            let free = free_bytes(&tmp).ok_or_else(|| Fail::Run("m20: cannot determine scratch free bytes".into()))?;
            phases.note(&format!("M20_BUCKET_PLAN rows={} workspace={workspace} grant={grant} scratch={scratch} free={free}", n + 1));
            if workspace > grant || scratch > free {
                return Err(Fail::Run(format!("m20 bucket workspace {workspace} (grant {grant}), additional scratch {scratch} (free {free}): does not fit")));
            }
        }
        if a.bands == 1 {
            let mut keep = PFP_COLUMNS.to_vec();
            if a.scanners.is_some() { keep.push("scan-ranges"); }
            retire_working_set(&tmp, &keep)?;
        }
        let context_nav = forward::prepare(&cols, n as usize)?;
        phases.note(&format!("PFP_CONTEXT_NAV bytes={nav_bytes} occurrences={} raw_content_bytes=0", ids_h.m));
        if a.bands > 1 {
            // NOTHING is retired wholesale here: the row split, the carries, each
            // finished band and the trailer are separate sub-stage receipts, and
            // retiring them would throw away exactly the work adoption exists to
            // keep. `band_product` continues at the first unstarted shard,
            // and `--no-resume` (which discards the journal and the outputs it
            // names) is what makes it start over.
            band_product(
                &mut phases,
                &mut journal,
                &tools,
                &exe,
                &raw,
                &docs_map,
                context_nav.path(),
                &hist,
                &tmp,
                &index,
                a.bands,
                a.band_concurrency,
                a.band_memory,
                &workers,
                grant.at("shards"),
                cap,
                sa_stride,
                a.range_summaries,
                m20_mode == m20::Mode::Sideband,
                &emit_ins[..base_inputs],
            )?;
            emit_ins.truncate(base_inputs);
            for p in &shard_files { emit_ins.push((p.clone(),sha256_file(p)?)); }
        } else if let Some(k) = a.scanners {
            if !rows_adopted {
                if range_dir.exists() { fs::remove_dir_all(&range_dir).map_err(|e| e.to_string())?; }
                fs::create_dir(&range_dir).map_err(|e| e.to_string())?;
                phases.run("rows", &[vec![tool(&tools, "pfp_rows"), path_arg(&raw), path_arg(&cols),
                    workers.clone().into(), grant.at("emit").to_string().into(), cap.to_string().into(),
                    "--band-sinks".into(), k.to_string().into(), "--band-sink-glob".into(),
                    path_arg(&range_dir.join("rows.%d")), "--band-manifest".into(), path_arg(&range_files[0])]])?;
                journal.append(Receipt::build("rows", &range_files, &rows_ins, range_params)?)?;
            } else {
                // Only the scanner finisher's private temporaries are replayed.
                // The complete, hash-checked rows are its restart boundary.
                for e in fs::read_dir(&range_dir).map_err(|e| e.to_string())? {
                    let p = e.map_err(|e| e.to_string())?.path();
                    if !range_files.contains(&p) { fs::remove_file(p).map_err(|e| e.to_string())?; }
                }
            }
            emit_ins.truncate(base_inputs);
            emit_ins.extend(journal.last("rows").unwrap().outputs.iter().map(|(p,h,_)| (PathBuf::from(p),h.clone())));
            phases.run(emit_name, &[vec![path_arg(&exe), "range-finish".into(), path_arg(&raw),
                path_arg(&docs_map), path_arg(&hist), path_arg(&range_dir), path_arg(&index),
                k.to_string().into(), sa_stride.to_string().into(), path_arg(context_nav.path()), grant.at("range-finish").to_string().into()]])?;
        } else {
            // EMIT AND FINISH IN ONE PASS. Emit's product is the ordered row stream
            // and the container writer consumes it exactly once, so the stream is
            // piped from the producer's stdout into the writer's stdin: no copy of it
            // is ever written to the scratch. The container being filled is the only
            // durable artifact, and the stage's mid-way record is METADATA ONLY - one
            // fsynced line per committed range boundary (range, rows, seam), tens of
            // kilobytes at 100 GB instead of 12 bytes per ordered row.
            //
            // An interrupted stage is refused: the record names a
            // position, not a durable prefix of the container (`durable=none` in the
            // line), because naming one needs the container writer to append, fsync,
            // record `container_offset` + the prefix's sha256 and truncate-and-continue
            // on reissue. What the writer holds in memory at a range boundary, and why
            // m5 and m11/m12/m13 block that, is written above `finish_row_stream` in
            // xsa/runtime/bit6/stream_finish.hpp. Bands (-K>=2) bound a break to one
            // band in the meantime.
            let mut log = fs::OpenOptions::new().append(true).open(&journal.at).map_err(|e| e.to_string())?;
            log.write_all(b"PFP_BEGIN\trows+emit\n").and_then(|_| log.sync_data()).map_err(|e| e.to_string())?;
            let witness_budget = tmp.join("witness.reserve");
            let checkpoint = tmp.join(PFP_EMIT_CHECKPOINT);
            let _ = fs::remove_file(&checkpoint);
            resume_note(&format!(
                "RESUME_EMIT_ONE_PASS rows={} checkpoint={} row_bytes_on_disk=0 durable_prefix=none",
                n + 1,
                checkpoint.display()
            ));
            let mut pipeline = vec![vec![
                tool(&tools, "pfp_rows"),
                path_arg(&raw),
                path_arg(&cols),
                workers.clone().into(),
                grant.at("emit").to_string().into(),
                cap.to_string().into(),
                "--checkpoint".into(),
                path_arg(&checkpoint),
                "--witness-budget-file".into(),
                path_arg(&witness_budget),
            ]];
            if let Some(c) = a.consumers {
                phases.note(&format!("build --pfp: stream-finish consumers={c} sa_stride={sa_stride}"));
                pipeline.push(vec![exe.into_os_string(), "stream-finish".into(), path_arg(&raw),
                    path_arg(&docs_map), path_arg(&hist), path_arg(&tmp.join("stream")),
                    path_arg(&index), path_arg(&witness_budget), c.to_string().into(), sa_stride.to_string().into(), path_arg(context_nav.path())]);
            } else {
                pipeline.push(vec![exe.into_os_string(), "stream-context".into(), path_arg(&raw), path_arg(&docs_map), path_arg(context_nav.path())]);
                pipeline.push(vec![tool(&tools, "xsa_finish"), "--from-rows".into(), path_arg(&hist),
                    path_arg(&tmp.join("stream")), path_arg(&index), "--witness-budget-file".into(), path_arg(&witness_budget)]);
            }
            phases.run(emit_name, &pipeline)?;
            fs::remove_file(&witness_budget).map_err(|e| format!("{}: {e}", witness_budget.display()))?;
        }
        }
        if let Some(tsv) = names {
            crate::docnames::append(&index, &names_path, &tsv)?;
            phases.note(&format!("DOCNAMES member=16 count={} bytes={}", tsv.count, tsv.member_bytes()));

        }
        let verified_emit = match published_product.as_ref() {
            Some(p) if emit_out.len() == 1 => p.verified_sha(&emit_out[0]),
            _ => None,
        };
        let emit_receipt = match verified_emit {
            Some((sha, bytes)) => Receipt::build_verified_single_output(emit_name, &emit_out, &emit_ins, emit_params.clone(), sha, bytes)?,
            None => Receipt::build(emit_name, &emit_out, &emit_ins, emit_params.clone())?,
        };
        journal.append(emit_receipt)?;
        // The mid-stage record is a position, not a product: once the receipt names
        // the container it has no further use beyond reporting how far emit got.
        if fused {
            let _ = fs::remove_file(tmp.join(PFP_EMIT_CHECKPOINT));
        }
    }
    if a.scanners.is_some() && range_dir.exists() { fs::remove_dir_all(&range_dir).map_err(|e| e.to_string())?; }
    drop(phases);
    // The product this plan builds, by its own bytes. The range-fragment
    // producer already hashed the container it published here; reuse that
    // digest only while this inode/size/mtime/ctime still names those bytes.
    let product = match published_product.as_ref().and_then(|p| p.verified_sha(&index)) {
        Some((sha, _)) => sha.to_string(),
        None => sha256_file(&index)?,
    };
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
        if starts.len() >= u32::MAX as usize {
            die("document map has more documents than a u32 document id can address");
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

// Same prefix and document-clamp operation in the legacy pipe and fused callback.
fn context_position(trie: &mut ctx::Builder, text: &forward::Prefix, docs: &Docs, p: usize) {
    let rem = text.len() - p;
    let (doc, avail) = if rem == 0 { (0, u64::MAX) } else { docs.at(p) };
    trie.feed(text.at(p), rem as u64, avail, doc);
}

// Mirrors rowfinish::{Frame,ContextTrailer,ContextHooks} in stream_finish.hpp.
#[repr(C)]
struct RowFrame { pos: u32, lcp: u32, tag: u32 }
#[repr(C)]
struct ContextTrailer { m20: *const u8, m20_size: usize, m15: *const u8, m15_size: usize, docs: u64 }
#[repr(C)]
struct ContextHooks {
    state: *mut std::ffi::c_void,
    rows: unsafe extern "C" fn(*mut std::ffi::c_void, u64, *const RowFrame, usize),
    finish: unsafe extern "C" fn(*mut std::ffi::c_void, *mut ContextTrailer),
    source: *const std::ffi::c_void,
    encode: unsafe extern "C" fn(*const std::ffi::c_void, u64, *const RowFrame, usize) -> *mut std::ffi::c_void,
    join: unsafe extern "C" fn(*mut std::ffi::c_void, u64, usize, *mut std::ffi::c_void),
}
extern "C" {
    fn xsa_finish_ranges(hist: *const libc::c_char, dir: *const libc::c_char, out: *const libc::c_char,
        scanners: u32, stride: u32, grant: u64, hooks: *const ContextHooks) -> libc::c_int;
    fn xsa_finish_context(hist: *const libc::c_char, scratch: *const libc::c_char, out: *const libc::c_char,
        budget: *const libc::c_char, stride: u32, consumers: u32, hooks: *const ContextHooks) -> libc::c_int;
}
struct ContextSource { text: forward::Prefix, docs: Docs }
struct FusedContext<'a> {
    input: &'a ContextSource, trie: Option<ctx::Builder>, rows: u64, m20: Vec<u8>, m15: Vec<u8>,
    forest: Vec<Option<ctx::FoldAcc>>,
}
impl<'a> FusedContext<'a> {
    fn new(input: &'a ContextSource, serial: bool) -> Self {
        Self { input, trie: serial.then(context_builder), rows: 0, m20: vec![], m15: vec![], forest: vec![] }
    }
    fn hooks(&mut self) -> ContextHooks {
        ContextHooks { state: (self as *mut Self).cast(), rows: fused_rows, finish: fused_finish,
            source: (self.input as *const ContextSource).cast(), encode: encode_context_window, join: join_context_window }
    }
}
fn context_builder() -> ctx::Builder {
    let mut trie = ctx::Builder::new(8, 1000, 1000);
    trie.set_source(ctx::SOURCE_IN_BUILD, 0); trie.set_boundary_aware();
    trie
}
fn feed_batch(source: &ContextSource, trie: &mut ctx::Builder, batch: &[RowFrame]) {
    for row in batch {
        let p = row.pos as usize | (((row.tag as usize >> 9) & 2047) << 32);
        if p > source.text.len() { die("stream-finish: row position exceeds mapped corpus"); }
        context_position(trie, &source.text, &source.docs, p);
    }
}
unsafe extern "C" fn fused_rows(state: *mut std::ffi::c_void, first: u64, batch: *const RowFrame, len: usize) {
    let f = &mut *state.cast::<FusedContext>();
    if first != f.rows { die("stream-finish: noncontiguous row batch"); }
    feed_batch(f.input,f.trie.as_mut().unwrap(),std::slice::from_raw_parts(batch,len));
    f.rows += len as u64;
}
unsafe extern "C" fn encode_context_window(source: *const std::ffi::c_void, first: u64, batch: *const RowFrame,
                                           len: usize) -> *mut std::ffi::c_void {
    let input = &*source.cast::<ContextSource>();
    let mut trie = context_builder(); trie.set_window(first);
    feed_batch(input,&mut trie,std::slice::from_raw_parts(batch,len));
    Box::into_raw(Box::new(trie.finish_window(len as u64,input.text.len() as u64))).cast()
}
unsafe extern "C" fn join_context_window(state: *mut std::ffi::c_void, first: u64, len: usize, part: *mut std::ffi::c_void) {
    let f = &mut *state.cast::<FusedContext>();
    let mut upper = *Box::from_raw(part.cast::<ctx::FoldAcc>());
    if f.rows != first || upper.rows()!=len as u64 { die("stream-finish: context windows are not a cover"); }
    f.rows += len as u64;
    for slot in &mut f.forest {
        match slot.take() {
            None => { *slot=Some(upper); return; }
            Some(mut lower) => { lower.fold_window(upper); upper=lower; }
        }
    }
    f.forest.push(Some(upper));
}
unsafe extern "C" fn fused_finish(state: *mut std::ffi::c_void, trailer: *mut ContextTrailer) {
    let f = &mut *state.cast::<FusedContext>();
    let n = f.input.text.len() as u64;
    if f.rows != n+1 { die("stream-finish: missing context rows"); }
    f.m20 = if f.forest.is_empty() {
        f.trie.take().unwrap().finish(f.rows, n).0
    } else {
        let mut parts = f.forest.drain(..).rev().flatten();
        let mut lower = parts.next().unwrap();
        for upper in parts { lower.fold_window(upper); }
        lower.finish()
    };
    let count = f.input.docs.starts.len()-1;
    let m15 = docstarts::encode(&mut f.input.docs.starts[..count].iter().copied(), n,
                                docstarts::SAMPLE_STRIDE, Some(count as u64));
    f.m15 = m15.bytes;
    *trailer = ContextTrailer { m20: f.m20.as_ptr(), m20_size: f.m20.len(), m15: f.m15.as_ptr(),
                                m15_size: f.m15.len(), docs: m15.docs };
}

/// Private argv: RAW MAP HIST SCRATCH OUT WITNESS_BUDGET C STRIDE. Native code
/// reads the producer pipe exactly once. Both memory owners live until it returns.
pub fn stream_finish(args: &[String]) -> io::Result<()> {
    let (args, nav) = if args.len() == 9 { (&args[..8], args.get(8)) } else { (args, None) };
    let [raw, map, hist, scratch, out, budget, consumers, stride] = args else {
        return Err(io::Error::other("stream-finish requires RAW MAP HIST SCRATCH OUT WITNESS_BUDGET C STRIDE"));
    };
    let stride = stride.parse::<u8>().ok().filter(|k| (SA_STRIDE_MIN..=SA_STRIDE_MAX).contains(k))
        .ok_or_else(|| io::Error::other("invalid stream-finish m11 stride"))?;
    let c = consumers.parse::<u32>().ok().filter(|c| (1..=MAX_SHARDS as u32).contains(c))
        .ok_or_else(|| io::Error::other(format!("stream-finish requires 1..={MAX_SHARDS} consumers")))?;
    let text = forward::Prefix::open(raw, nav)?;
    let docs = Docs::load(map, text.len());
    let source = ContextSource { text, docs };
    let mut state = FusedContext::new(&source, c==1);
    let hooks = state.hooks();
    let paths: Vec<_> = [hist,scratch,out,budget].iter().map(|p| std::ffi::CString::new(p.as_bytes()))
        .collect::<Result<_,_>>()?;
    let rc = unsafe { xsa_finish_context(paths[0].as_ptr(),paths[1].as_ptr(),paths[2].as_ptr(),
                                         paths[3].as_ptr(),stride.into(),c, &hooks) };
    if rc != 0 { return Err(io::Error::other(format!("row finisher returned {rc}"))); }
    Ok(())
}

/// The workers borrow one immutable text navigator and map. Only the calling
/// thread joins their context windows and encodes the document starts.
pub fn range_finish(args: &[String]) -> io::Result<()> {
    let [raw, map, hist, dir, out, k, stride, nav, grant] = args else {
        return Err(io::Error::other("range-finish requires RAW MAP HIST DIR OUT K STRIDE NAV GRANT"));
    };
    let grant=grant.parse::<u64>().map_err(io::Error::other)?;
    let k = k.parse::<u32>().ok().filter(|n| (2..=MAX_WORKERS.min(affinity()) as u32).contains(n))
        .ok_or_else(|| io::Error::other("invalid range-finish scanner count"))?;
    let stride = stride.parse::<u8>().ok().filter(|s| (SA_STRIDE_MIN..=SA_STRIDE_MAX).contains(s))
        .ok_or_else(|| io::Error::other("invalid range-finish m11 stride"))?;
    let text = forward::Prefix::open(raw, Some(nav))?;
    let docs = Docs::load(map, text.len());
    let source = ContextSource { text, docs };
    let mut state = FusedContext::new(&source, false);
    let hooks = state.hooks();
    let paths = [hist, dir, out].iter().map(|p| std::ffi::CString::new(p.as_bytes())).collect::<Result<Vec<_>, _>>()?;
    let rc = unsafe { xsa_finish_ranges(paths[0].as_ptr(), paths[1].as_ptr(), paths[2].as_ptr(), k, stride.into(), grant, &hooks) };
    if rc != 0 { return Err(io::Error::other(format!("range finisher returned {rc}"))); }
    Ok(())
}

/// Private lab helper: fold independent stream-context tails into the exact
/// trailer the range assembler consumes.  This is the same bounded balanced fold
/// and assemble_trailer production code, exposed only to make the range-native
/// prototype's no-row-spool experiment independently checkable.
///
/// With `--map MAP --text-len N` the tails are the private range-tail contract
/// (`xsa-range-tail-v2`): each carries only its m20 partial and the shared
/// document-map identity; the m15 member is encoded once here from MAP. Without
/// the pair, the legacy per-tail m20+m15 trailer contract is folded unchanged.
/// `--tail-list FILE` supplies the tail paths from a bounded list file instead of
/// argv; `--credit BYTES` declares the accumulator credit.
pub fn fold_command(args: &[String]) -> io::Result<()> {
    let mut map: Option<String> = None;
    let mut text_len: Option<u64> = None;
    let mut tail_list: Option<PathBuf> = None;
    let mut credit = BALANCED_FOLD_CREDIT;
    let mut positional: Vec<PathBuf> = Vec::new();
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--map" => {
                i += 1;
                map = Some(args
                    .get(i)
                    .ok_or_else(|| io::Error::other("range-fold: --map needs a directory"))?
                    .clone());
            }
            "--text-len" => {
                i += 1;
                let v = args
                    .get(i)
                    .ok_or_else(|| io::Error::other("range-fold: --text-len needs a value"))?;
                text_len = Some(
                    v.parse::<u64>()
                        .map_err(|_| io::Error::other(format!("range-fold: bad --text-len {v}")))?,
                );
            }
            "--tail-list" => {
                i += 1;
                tail_list = Some(PathBuf::from(
                    args.get(i)
                        .ok_or_else(|| io::Error::other("range-fold: --tail-list needs a file"))?,
                ));
            }
            "--credit" => {
                i += 1;
                let v = args
                    .get(i)
                    .ok_or_else(|| io::Error::other("range-fold: --credit needs a byte count"))?;
                credit = v.parse::<u64>().map_err(|_| {
                    io::Error::other(format!("RANGE_FOLD_REFUSED reason=credit_invalid value={v}"))
                })?;
            }
            a if a.starts_with("--") => {
                return Err(io::Error::other(format!("range-fold: unsupported option {a}")));
            }
            a => positional.push(PathBuf::from(a)),
        }
        i += 1;
    }
    if credit == 0 {
        return Err(io::Error::other("RANGE_FOLD_REFUSED reason=credit_invalid credit=0"));
    }
    if positional.is_empty() {
        return Err(io::Error::other(
            "range-fold [--map MAP --text-len N] [--credit BYTES] [--tail-list FILE] OUT_TRAILER [TAIL...]",
        ));
    }
    let out = positional[0].clone();
    let argv_tails = &positional[1..];
    let tails: Vec<PathBuf>;
    let from_list;
    if let Some(list) = tail_list {
        if !argv_tails.is_empty() {
            return Err(io::Error::other(
                "RANGE_FOLD_REFUSED reason=tail_list_mixed_with_argv (give tails either in --tail-list or in argv, not both)",
            ));
        }
        tails = read_tail_list(&list)?;
        from_list = true;
    } else {
        if argv_tails.is_empty() {
            return Err(io::Error::other(
                "range-fold [--map MAP --text-len N] [--credit BYTES] [--tail-list FILE] OUT_TRAILER [TAIL...]",
            ));
        }
        tails = argv_tails.to_vec();
        from_list = false;
    }
    let argv_bytes: usize = args.iter().map(|a| a.len().saturating_add(1)).sum();
    eprintln!(
        "RANGE_FOLD_TRANSPORT tails={} source={} argv_tail_paths={} argv_bytes={argv_bytes} credit_bytes={credit}",
        tails.len(),
        if from_list { "list" } else { "argv" },
        if from_list { 0 } else { tails.len() },
    );
    let result = match (map, text_len) {
        (None, None) => fold_legacy(&out, &tails, credit),
        (Some(map), Some(text_len)) => fold_range_tail_v2(&out, &tails, &map, text_len, credit),
        _ => Err(io::Error::other(
            "range-fold: --map and --text-len must be given together",
        )),
    };
    result
}

/// The bounded tail-list transport: one path per line in band order, with a magic
/// line and an explicit count above them.  The count is the truncation/trailing
/// guard: a short, long or overflowing list refuses by name before any tail is
/// opened, so a Pile-scale fold never depends on the argv size limit.
fn read_tail_list(path: &Path) -> io::Result<Vec<PathBuf>> {
    let bytes = fs::read(path).map_err(|e| {
        io::Error::other(format!(
            "RANGE_FOLD_REFUSED reason=tail_list_missing path={} err={e}",
            path.display()
        ))
    })?;
    let refuse = |msg: String| io::Error::other(format!("RANGE_FOLD_REFUSED {msg}"));
    if !bytes.ends_with(b"\n") {
        return Err(refuse(format!("reason=tail_list_truncated path={} field=final_newline", path.display())));
    }
    let mut lines = bytes.split(|&b| b == b'\n');
    if lines.next() != Some(FOLD_TAIL_LIST_MAGIC) {
        return Err(refuse(format!("reason=tail_list_bad_magic path={}", path.display())));
    }
    let count_line = lines
        .next()
        .ok_or_else(|| refuse(format!("reason=tail_list_truncated path={} field=count", path.display())))?;
    let count_text = std::str::from_utf8(count_line)
        .map_err(|_| refuse(format!("reason=overflow field=tail_count path={} non_utf8=1", path.display())))?;
    let count: u64 = count_text.parse().map_err(|_| {
        refuse(format!(
            "reason=overflow field=tail_count path={} value={count_text}",
            path.display()
        ))
    })?;
    if count > FOLD_MAX_TAILS as u64 {
        return Err(refuse(format!(
            "reason=overflow field=tail_count path={} count={count} max={FOLD_MAX_TAILS}",
            path.display()
        )));
    }
    let count = count as usize;
    let mut out: Vec<PathBuf> = Vec::with_capacity(count);
    for band in 0..count {
        let line = lines
            .next()
            .ok_or_else(|| refuse(format!("reason=tail_list_truncated path={} shard={band} need={count}", path.display())))?;
        if line.is_empty() {
            return Err(refuse(format!("reason=tail_list_empty_path path={} shard={band}", path.display())));
        }
        out.push(PathBuf::from(OsString::from_vec(line.to_vec())));
    }
    for extra in lines {
        if !extra.is_empty() {
            return Err(refuse(format!(
                "reason=tail_list_trailing path={} shard={count} extra_bytes={}",
                path.display(),
                extra.len()
            )));
        }
    }
    if out.is_empty() {
        return Err(refuse(format!("reason=no_shards path={} count=0", path.display())));
    }
    Ok(out)
}

fn fold_fail_text(f: Fail) -> String {
    match f {
        Fail::Help => "help".to_string(),
        Fail::Usage(m) | Fail::Run(m) => m,
        Fail::Signal(sig) => format!("signal {sig}"),
    }
}

fn fold_legacy(out: &Path, tails: &[PathBuf], credit: u64) -> io::Result<()> {
    let tmp = tempfile::tempdir().map_err(io::Error::other)?;
    let _folded = balanced_fold(tmp.path(), tails.len(), &|band| tails[band].clone(), credit, false, Some(out))
        .map_err(|e| io::Error::other(fold_fail_text(e)))?;
    eprintln!("RANGE_FOLD tails={} out={} bytes={} credit_bytes={credit}", tails.len(), out.display(),
              fs::metadata(out).map(|m| m.len()).unwrap_or(0));
    Ok(())
}

fn fold_range_tail_v2(
    out: &Path,
    tails: &[PathBuf],
    map: &str,
    text_len: u64,
    credit: u64,
) -> io::Result<()> {
    let (docs, starts_sha, m15) = encode_m15_once(map, text_len)?;
    let tmp = tempfile::tempdir().map_err(io::Error::other)?;
    let mut engine = BoundedFold::new(tmp.path(), credit, "RANGE_FOLD_REFUSED")
        .map_err(|e| io::Error::other(fold_fail_text(e)))?;
    let mut level: Vec<FoldSlot> = Vec::with_capacity(tails.len());
    let mut meta: Vec<(u64, String, String)> = Vec::with_capacity(tails.len());
    for (band, tail) in tails.iter().enumerate() {
        let bytes = fs::read(tail).map_err(|e| io::Error::other(format!("{}: {e}", tail.display())))?;
        let (payload, tail_docs, tail_text_len, tail_sha) = tail_parts_v2(&bytes, band, tail)?;
        if tail_docs != docs || tail_text_len != text_len || tail_sha != starts_sha {
            return Err(io::Error::other(format!(
                "RANGE_FOLD_REFUSED tail={} shard={band} reason=document_map_identity_differs \
                 tail_docs={tail_docs} tail_text_len={tail_text_len} map_docs={docs} map_text_len={text_len}",
                tail.display()
            )));
        }
        let rows = payload_rows(payload);
        meta.push((
            rows,
            format!("{:x}", Sha256::digest(&bytes)),
            format!("{:x}", Sha256::digest(payload)),
        ));
        level.push(engine.leaf_slot(band, payload, rows).map_err(|e| io::Error::other(fold_fail_text(e)))?);
    }
    let mut docs_block = Vec::with_capacity(16 + m15.bytes.len());
    docs_block.extend_from_slice(&m15.docs.to_le_bytes());
    docs_block.extend_from_slice(&(m15.bytes.len() as u64).to_le_bytes());
    docs_block.extend_from_slice(&m15.bytes);
    let folded = finish_balanced_fold(tmp.path(), engine, level, meta, &docs_block, false, Some(out))
        .map_err(|e| io::Error::other(fold_fail_text(e)))?;
    let stats = folded.stats;
    eprintln!(
        "RANGE_FOLD tails={} out={} bytes={} contract={TAIL_CONTRACT_V2} credit_bytes={} \
         workers_used={} spill_files={} spill_files_deleted={} spill_bytes={} spill_peak_bytes={}",
        tails.len(),
        out.display(),
        fs::metadata(out).map(|m| m.len()).unwrap_or(0),
        stats.credit,
        stats.max_workers_used,
        stats.spill_files_written,
        stats.spill_files_deleted,
        stats.spill_bytes_written,
        stats.spill_peak_bytes,
    );
    Ok(())
}

pub fn context(raw: &str, map: &str, nav: Option<&String>) -> io::Result<()> {
    let text = forward::Prefix::open(raw, nav)?;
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
    // A range build writes a COMPACT MERGEABLE PARTIAL: `set_window` retains
    // every supported node plus the two boundary paths, so the partial is
    // O(member + boundary) rather than the whole trie. `FoldAcc::fold` merges
    // these with window semantics, and the final `finish` is the one-shot member
    // byte stream. With XSA_CTX_MERGE_IN=<partial> the adjacent lower range's
    // partial is merged in first, so the two ranges together yield the same
    // combined member payload the full-slice route produced; `merge_slices`
    // folds with the compact semantics now too.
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
        trie.set_window(first_row);
    }
    let mut input = io::stdin().lock();
    let mut output = io::stdout().lock();
    let mut packet = vec![0u8; 32768 * 12];
    let mode = m20::Mode::get()?;
    if matches!(mode, m20::Mode::Profile | m20::Mode::Bucket) && range.is_some() {
        return Err(io::Error::other("m20 profile/bucket requires the complete rank stream"));
    }
    if mode == m20::Mode::Carry && range.is_none() {
        return Err(io::Error::other("m20 carry requires a shard row range"));
    }
    let dir = nav.and_then(|p| Path::new(p).parent());
    let tail_contract = std::env::var("XSA_CTX_TAIL").ok();
    let tail_v2 = match tail_contract.as_deref() {
        None | Some("") => false,
        Some(TAIL_CONTRACT_V2) => true,
        Some(other) => {
            return Err(io::Error::other(format!(
                "stream-context: unsupported XSA_CTX_TAIL {other} (expected {TAIL_CONTRACT_V2})"
            )))
        }
    };
    if tail_v2 {
        if range.is_none() {
            return Err(io::Error::other(format!(
                "stream-context: XSA_CTX_TAIL {TAIL_CONTRACT_V2} requires XSA_CTX_ROWS"
            )));
        }
        if !matches!(mode, m20::Mode::Direct | m20::Mode::Sideband) {
            return Err(io::Error::other(format!(
                "stream-context: XSA_CTX_TAIL {TAIL_CONTRACT_V2} supports only direct/sideband lookups"
            )));
        }
    }
    let mut buckets = if mode == m20::Mode::Bucket {
        Some(m20::Buckets::new(dir.ok_or_else(|| io::Error::other("m20 buckets require product navigation"))?, n + 1)?)
    } else { None };
    let mut profile = m20::Profile::default();
    let mut left: usize = left_hint as usize;
    let entry = std::time::Instant::now();
    let (mut read_s, mut feed_s, mut write_s) = if mode == m20::Mode::Carry {
        let c = m20::carry(
            &mut input,
            &mut output,
            &text,
            &docs,
            &mut trie,
            left_hint as usize,
            dir.ok_or_else(|| io::Error::other("carry requires product navigation"))?,
            None,
        )?;
        eprintln!(
            "CARRY_TIME rows={} buckets={} requests={} answer_bytes={} read={:.6} write={:.6} bucket={:.6} replay={:.6}",
            left_hint, c.buckets, c.requests, c.answer_bytes, c.read_s, c.write_s, c.bucket_s, c.replay_s
        );
        left = 0;
        (c.read_s, c.bucket_s + c.replay_s, c.write_s)
    } else if mode == m20::Mode::Sideband {
        let fd_env = std::env::var_os("XSA_CTX_SIDEBAND_FD");
        let path = std::env::var_os("XSA_CTX_SIDEBAND")
            .or_else(|| std::env::var_os("XSA_PFP_SIDEBAND"));
        if path.is_none() && fd_env.is_none() {
            return Err(io::Error::other(
                "sideband requires XSA_CTX_SIDEBAND_FD, XSA_CTX_SIDEBAND or XSA_PFP_SIDEBAND",
            ));
        }
        let path = path.unwrap_or_else(|| std::ffi::OsString::new());
        let s = m20::sideband(
            &mut input,
            &mut output,
            &docs,
            &mut trie,
            n,
            left_hint as usize,
            Path::new(&path),
            !tail_v2,
        )?;
        eprintln!(
            "SIDEBAND_TIME rows={} bytes={} read={:.6} feed={:.6} write={:.6} text_at_calls=0",
            s.rows, s.bytes, s.read_s, s.feed_s, s.write_s
        );
        left = 0;
        (s.read_s, s.feed_s, s.write_s)
    } else {
        let (mut read_s, mut feed_s, mut write_s) = (0.0f64, 0.0f64, 0.0f64);
        while left > 0 {
            let take = left.min(packet.len() / 12);
            let bytes = &mut packet[..12 * take];
            let t = std::time::Instant::now();
            input.read_exact(bytes)?;
            read_s += t.elapsed().as_secs_f64();
            let t = std::time::Instant::now();
            let positions = bytes.chunks_exact(12).map(|r| {
                let tag = u32::from_le_bytes(r[8..12].try_into().unwrap());
                let p = u32::from_le_bytes(r[..4].try_into().unwrap()) as usize
                    | (((tag as usize >> 9) & 2047) << 32);
                if p > n { return Err(io::Error::new(io::ErrorKind::InvalidData, "row position exceeds corpus")); }
                Ok(p)
            });
            match mode {
                m20::Mode::Direct => for p in positions { context_position(&mut trie, &text, &docs, p?); },
                m20::Mode::Bucket => {
                    let bucket = buckets.as_mut().unwrap();
                    for p in positions { bucket.request(p?)?; }
                }
                m20::Mode::Profile => profile.packet(positions, &text, &docs, &mut trie)?,
                m20::Mode::Carry | m20::Mode::Sideband => unreachable!(),
            }
            feed_s += t.elapsed().as_secs_f64();
            if !tail_v2 {
                let t = std::time::Instant::now();
                output.write_all(bytes)?;
                write_s += t.elapsed().as_secs_f64();
            }
            left -= take;
        }
        if input.read(&mut [0])? != 0 {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "extra ordered rows",
            ));
        }
        (read_s, feed_s, write_s)
    };
    if let Some(buckets) = buckets {
        let t = Instant::now();
        buckets.finish(dir.unwrap(), &text, &docs, &mut trie, feed_s)?;
        feed_s += t.elapsed().as_secs_f64();
    } else if mode == m20::Mode::Profile {
        profile.report(left_hint, feed_s);
    }
    let payload = if range.is_some() {
        let part = trie.finish_window(left_hint, n as u64);
        match std::env::var_os("XSA_CTX_MERGE_IN") {
            // `merge_slices` folds with the compact `FoldAcc::fold` semantics and
            // emits the combined member, so a compact upper window is valid here.
            Some(path) => ctx::merge_slices(&std::fs::read(&path)?, &part.encode()),
            None => part.encode(),
        }
    } else {
        trie.finish(left_hint, n as u64).0
    };
    if tail_v2 {
        let count = docs.starts.len() - 1;
        let (id_docs, starts_sha) = starts_identity(docs.starts[..count].iter().copied());
        if id_docs != count as u64 {
            return Err(io::Error::other("stream-context: document starts identity count"));
        }
        output.write_all(RANGE_TAIL_V2_MAGIC)?;
        output.write_all(&(payload.len() as u64).to_le_bytes())?;
        output.write_all(&payload)?;
        drop(payload);
        output.write_all(&id_docs.to_le_bytes())?;
        output.write_all(&(n as u64).to_le_bytes())?;
        output.write_all(&starts_sha)?;
    } else {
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
    }
    eprintln!(
        "STREAM_CONTEXT_TIME total={:.6} read={:.6} feed={:.6} write={:.6} tail={:.6} rows={} first={}",
        entry.elapsed().as_secs_f64(), read_s, feed_s, write_s,
        entry.elapsed().as_secs_f64() - read_s - feed_s - write_s, left_hint, first_row
    );
    output.flush()
}

#[cfg(test)]
mod receipt_tests {
    use super::*;

    #[test]
    fn receipt_round_trip_and_legacy_percent() {
        let field = "semicolon;quote\"percent%3Bbar|equals=tab\tline\n";
        let h = "1".repeat(64);
        let r = Receipt {
            name: field.into(),
            params: vec![(field.into(), field.into())],
            inputs: vec![(field.into(), h.clone())],
            outputs: vec![(field.into(), h.clone(), 7)],
        };
        let read = Receipt::parse(&r.line()).unwrap();
        assert_eq!((read.name, read.params, read.inputs, read.outputs), (r.name, r.params, r.inputs, r.outputs));
        let legacy = Receipt::parse(&format!("PFP_STAGE\tvocab\tk=1\t{h}|p%3B\t{h}|7|o%3B")).unwrap();
        assert_eq!((legacy.inputs[0].0.as_str(), legacy.outputs[0].0.as_str()), ("p%3B", "o%3B"));
    }

    #[test]
    fn range_fragment_geometry_scales_with_corpus_and_affinity() {
        assert_eq!(range_fragment_default_workers(1, 256), 4);
        assert_eq!(range_fragment_lanes(1, 4, 256), 1);
        assert_eq!(range_fragment_default_workers(16, 256), 16);
        assert_eq!(range_fragment_lanes(16, 16, 256), 16);
        assert_eq!(range_fragment_default_workers(160, 256), 160);
        assert_eq!(range_fragment_lanes(160, 160, 256), 160);
        assert_eq!(range_fragment_default_workers(512, 256), 256);
        assert_eq!(range_fragment_lanes(512, 256, 256), 256);
        assert_eq!(range_fragment_default_workers(512, 8), 8);
        assert_eq!(range_fragment_lanes(512, 8, 8), 8);
        assert_eq!(range_fragment_lanes(160, 4, 256), 4);
        assert_eq!(range_fragment_lanes(512, 128, 256), 128);

        let grant = Grant(Some(1 << 30));
        let g = |n| range_fragment_geometry(n, 4, false, 256, &grant);
        // A tiny archive stays small: one range, at most four workers, one lane.
        let tiny = g(1_000);
        assert_eq!((tiny.groups, tiny.workers, tiny.lanes, tiny.grant, tiny.target),
                   (1, 4, 1, 1 << 30, 1 << 20));
        let small = g(100_000_503);
        assert_eq!((small.groups, small.workers, small.lanes, small.grant, small.target),
                   (16, 16, 16, 1 << 30, 1 << 20));
        let oneg = g(1_000_000_665);
        assert_eq!((oneg.groups, oneg.workers, oneg.lanes, oneg.grant, oneg.target),
                   (160, 160, 160, 1 << 30, 10_000_006));
        let teng = g(10_000_000_000);
        assert_eq!((teng.groups, teng.workers, teng.lanes, teng.grant, teng.target),
                   (512, 256, 256, 1 << 30, 100_000_000));
        // W47 full 100 GB on 256 visible CPUs: groups 512, workers/lanes 256,
        // 100,000,000 target request (clamped by capacity in the helper).
        let hundredg = g(100_000_000_000);
        assert_eq!((hundredg.groups, hundredg.workers, hundredg.lanes, hundredg.grant, hundredg.target),
                   (512, 256, 256, 1 << 30, 100_000_000));
        // An explicit -j sets the worker team and the lane width together.
        let expl = range_fragment_geometry(10_000_000_000, 32, true, 256, &grant);
        assert_eq!((expl.workers, expl.lanes), (32, 32));
    }
}
