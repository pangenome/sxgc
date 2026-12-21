//! Journaled boundary-fragment range-native executor.
//!
//! This is the compiled production orchestration for the no-row-spool range
//! executor.  The helper is `range_fragment` (compiled into the same bundle as
//! `range_native`); it emits canonical fragments, chi witness fragments and
//! context tails directly from independent range scans.  All orchestration,
//! identity checks, journaling, adoption/refusal and publication live here.

use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::fs::{self, File};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::os::unix::fs::MetadataExt;
use std::os::unix::ffi::OsStrExt;
use std::os::unix::process::CommandExt;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::Instant;

const FORMAT: &str = "xsa-range-fragment-v4";
const LEGACY_FORMATS: [&str; 3] = [
    "xsa-range-fragment-v1",
    "xsa-range-fragment-v2",
    "xsa-range-fragment-v3",
];
const GROUP_LOG_FORMAT: &str = "xsa-range-fragment-group-log-v1";
const GROUP_HASH_MAX_WORKERS: usize = 8;
const GROUP_RECORD_BATCH: usize = 32;
// The private range-tail contract (journal v4): each range tail carries its m20
// partial and the shared document-map identity; the fold encodes m15 once.
const TAIL_CONTRACT: &str = "xsa-range-tail-v2";
const TAIL_V2_MAGIC: &[u8; 8] = b"XSAFRGT2";
// The range-native helper child runs the private exact chi-only writer: no
// local m1/m11/m12/m13 group container exists, so the group log records and
// resume verifies only the real outputs.  A journal or group record whose
// writer_mode differs (or an older journal without this field) refuses by
// name instead of ignoring missing group files.
const WRITER_MODE: &str = "chi-only";
const GROUP_FILE_KINDS: [&str; 3] = ["fragment", "chi", "tail"];

#[derive(Clone)]
struct Config {
    raw: PathBuf,
    map: PathBuf,
    columns: PathBuf,
    work: PathBuf,
    output: PathBuf,
    groups: u64,
    workers: u64,
    grant: u64,
    cap: u64,
    fold_credit: u64,
    lanes: u64,
    target: u64,
    expected_sha: Option<String>,
    expected_size: Option<u64>,
    allow_unpinned: bool,
    resume: bool,
    plan_only: bool,
    quiet: bool,
}

struct Layout {
    base: PathBuf,
    state: PathBuf,
    logs: PathBuf,
    plan: PathBuf,
    wire: PathBuf,
    carries: PathBuf,
    ranges: PathBuf,
    fragments: PathBuf,
    full: PathBuf,
    trailer: PathBuf,
    journal: PathBuf,
    group_log: PathBuf,
    chi_union: PathBuf,
    output: PathBuf,
}

impl Layout {
    fn new(work: &Path, output: &Path) -> Self {
        let base = work.join("range-fragment");
        Self {
            state: base.join("state"),
            logs: base.join("logs"),
            plan: base.join("range-plan.txt"),
            wire: base.join("wires"),
            carries: base.join("carries"),
            ranges: base.join("ranges.txt"),
            fragments: base.join("fragments"),
            full: base.join("full"),
            trailer: base.join("trailer"),
            journal: base.join("journal.json"),
            group_log: base.join("groups.ndjson"),
            chi_union: base.join("chi-union"),
            output: output.to_path_buf(),
            base,
        }
    }
    fn local_wire(&self, g: u64) -> PathBuf { self.wire.join(format!("local.{g}")) }
    fn carry(&self, g: u64) -> PathBuf { self.carries.join(format!("carry.{g}")) }
    fn fragment(&self, g: u64) -> PathBuf { self.fragments.join(format!("frag.{g}")) }
    fn full_range(&self, g: u64) -> PathBuf { self.full.join(format!("range.{g}")) }
    fn chi(&self, g: u64) -> PathBuf { self.full_range(g).join("chi") }
    fn tail(&self, g: u64) -> PathBuf { self.full_range(g).join("tail") }
    fn log(&self, name: &str) -> (PathBuf, PathBuf) {
        (self.logs.join(format!("{name}.stdout")), self.logs.join(format!("{name}.stderr")))
    }
}

fn io_err(msg: impl Into<String>) -> io::Error { io::Error::other(msg.into()) }

fn usage() -> io::Error {
    io_err("usage: xsa build --pfp RAW --docs-map MAP --range-native-internal COLUMNS \
        --range-native-work DIR --range-native-fragments [--output INDEX] \
        [--range-native-groups N] [--range-native-workers N] \
        [--range-native-grant BYTES] [--range-native-cap BYTES] \
        [--range-native-fold-credit BYTES] \
        [--range-native-expand-lanes N] [--range-native-target N] \
        [--range-native-resume|--range-native-plan] \
        [--expected-sha HEX --expected-size N | --allow-unpinned]")
}

fn parse_u64(s: &str) -> io::Result<u64> {
    if let Some(hex) = s.strip_prefix("0x") {
        return u64::from_str_radix(hex, 16).map_err(|_| io_err(format!("bad integer {s}")));
    }
    let split = s.find(|c: char| !c.is_ascii_digit()).unwrap_or(s.len());
    let (digits, suffix) = s.split_at(split);
    let base: u64 = digits.parse().map_err(|_| io_err(format!("bad integer {s}")))?;
    let scale = match suffix {
        "" | "B" => 1,
        "K" | "KB" | "KiB" => 1 << 10,
        "M" | "MB" | "MiB" => 1 << 20,
        "G" | "GB" | "GiB" => 1 << 30,
        "T" | "TB" | "TiB" => 1u64 << 40,
        _ => return Err(io_err(format!("bad integer suffix {s}"))),
    };
    base.checked_mul(scale).ok_or_else(|| io_err(format!("integer overflow {s}")))
}

fn parse_args(args: &[String]) -> io::Result<Config> {
    let mut raw = None;
    let mut map = None;
    let mut columns = None;
    let mut work = None;
    let mut output = None;
    let (mut groups, mut workers, mut grant, mut cap) = (64u64, 8u64, 1u64 << 30, 1u64 << 30);
    let mut fold_credit: Option<u64> = None;
    let mut lanes = 16u64;
    let mut target = 0u64;
    let (mut expected_sha, mut expected_size, mut allow_unpinned) = (None, None, false);
    let mut resume = false;
    let mut plan_only = false;
    let mut quiet = false;
    let mut i = 0;
    while i < args.len() {
        let key = args[i].as_str();
        if key == "--range-native-fragments" { i += 1; continue; }
        if key == "--range-native-resume" { resume = true; i += 1; continue; }
        if key == "--range-native-plan" { plan_only = true; i += 1; continue; }
        if key == "--range-native-quiet" { quiet = true; i += 1; continue; }
        if key == "--allow-unpinned" { allow_unpinned = true; i += 1; continue; }
        let value = args.get(i + 1).ok_or_else(usage)?;
        match key {
            "--pfp" => raw = Some(PathBuf::from(value)),
            "--docs-map" => map = Some(PathBuf::from(value)),
            "--range-native-internal" => columns = Some(PathBuf::from(value)),
            "--range-native-work" => work = Some(PathBuf::from(value)),
            "-o" | "--output" => output = Some(PathBuf::from(value)),
            "--range-native-groups" | "--groups" => groups = parse_u64(value)?,
            "--range-native-workers" | "--workers" => workers = parse_u64(value)?,
            "--range-native-grant" | "--grant" => grant = parse_u64(value)?,
            "--range-native-cap" | "--cap" => cap = parse_u64(value)?,
            "--range-native-fold-credit" => fold_credit = Some(parse_u64(value)?),
            "--range-native-expand-lanes" | "--expand-lanes" => lanes = parse_u64(value)?,
            "--range-native-target" | "--target" => target = parse_u64(value)?,
            "--range-native-stage-concurrency" | "--stage-concurrency" => {}
            "--expected-sha" => expected_sha = Some(value.clone()),
            "--expected-size" => expected_size = Some(parse_u64(value)?),
            "-j" | "--threads" => workers = parse_u64(value)?,
            "-m" | "--memory" => { grant = parse_u64(value)?; cap = grant; }
            _ => return Err(io_err(format!("range-fragment: unsupported option {key}"))),
        }
        i += 2;
    }
    let raw = raw.ok_or_else(usage)?;
    let map = map.ok_or_else(usage)?;
    let columns = columns.ok_or_else(usage)?;
    let work = work.ok_or_else(usage)?;
    let output = output.unwrap_or_else(|| work.join("range-fragment/index"));
    if groups < 1 || workers == 0 || grant == 0 || cap == 0 || lanes == 0 {
        return Err(io_err("range-fragment groups/workers/grant/cap/lanes out of range"));
    }
    let fold_credit = fold_credit.unwrap_or(grant);
    if fold_credit == 0 {
        return Err(io_err("range-fragment fold credit must be positive"));
    }
    if target == 0 {
        let n = fs::metadata(&raw).map_err(|e| io_err(format!("{}: {e}", raw.display())))?.len();
        // Coarse Route: hundreds of jobs for K=16..64, not tens of thousands.
        let want = n.saturating_add(1).div_ceil(8 * groups).max(1);
        target = want;
    }
    if !allow_unpinned && !plan_only && (expected_sha.is_none() || expected_size.is_none()) {
        return Err(io_err("range-fragment run/resume requires --expected-sha and --expected-size (or explicit --allow-unpinned)"));
    }
    if let Some(sha) = &expected_sha {
        if sha.len() != 64 || !sha.bytes().all(|b| b.is_ascii_hexdigit()) {
            return Err(io_err("range-fragment expected SHA-256 must be 64 hex digits"));
        }
    }
    Ok(Config { raw, map, columns, work, output, groups, workers, grant, cap, fold_credit, lanes, target,
        expected_sha, expected_size, allow_unpinned, resume, plan_only, quiet })
}

fn sha256_file(path: &Path) -> io::Result<String> {
    let mut f = File::open(path).map_err(|e| io_err(format!("{}: {e}", path.display())))?;
    let mut h = Sha256::new();
    let mut buf = vec![0u8; 1 << 20];
    loop {
        let n = f.read(&mut buf).map_err(|e| io_err(format!("{}: {e}", path.display())))?;
        if n == 0 { break; }
        h.update(&buf[..n]);
    }
    Ok(format!("{:x}", h.finalize()))
}

fn file_info(path: &Path) -> io::Result<Value> {
    let md = fs::metadata(path).map_err(|e| io_err(format!("{}: {e}", path.display())))?;
    if !md.is_file() { return Err(io_err(format!("{}: not a regular file", path.display()))); }
    Ok(json!({"path": path, "bytes": md.len(), "sha256": sha256_file(path)?}))
}

/// The plan records the actual range count chosen by the helper after clamping
/// the requested count to the Route job count.  The coordinator reads it back
/// from the same journaled file the helper wrote.
fn plan_range_count(path: &Path) -> io::Result<u64> {
    let text = fs::read_to_string(path).map_err(|e| io_err(format!("{}: {e}", path.display())))?;
    let mut lines = text.lines();
    if lines.next() != Some("XSAFRAGPLAN1") {
        return Err(io_err(format!("{}: bad plan magic", path.display())));
    }
    let header = lines.next().ok_or_else(|| io_err(format!("{}: missing plan header", path.display())))?;
    let fields: Vec<&str> = header.split_whitespace().collect();
    if fields.len() < 5 || fields[0] != "H" {
        return Err(io_err(format!("{}: malformed plan header", path.display())));
    }
    let ranges: u64 = fields[4]
        .parse()
        .map_err(|_| io_err(format!("{}: bad plan range count", path.display())))?;
    if ranges == 0 {
        return Err(io_err(format!("{}: zero plan ranges", path.display())));
    }
    Ok(ranges)
}

fn verify_record(record: &Value, expected: &Path, label: &str) -> io::Result<()> {
    let stored = record.get("path").and_then(Value::as_str)
        .ok_or_else(|| io_err(format!("range-fragment journal {label}: missing path")))?;
    if Path::new(stored) != expected {
        return Err(io_err(format!("range-fragment resume refused: {label} path {stored} != {}", expected.display())));
    }
    let bytes = record.get("bytes").and_then(Value::as_u64)
        .ok_or_else(|| io_err(format!("range-fragment journal {label}: missing byte count")))?;
    let sha = record.get("sha256").and_then(Value::as_str)
        .ok_or_else(|| io_err(format!("range-fragment journal {label}: missing SHA-256")))?;
    let md = fs::metadata(expected).map_err(|e|
        io_err(format!("range-fragment resume refused: {label} {}: {e}", expected.display())))?;
    if md.len() != bytes {
        return Err(io_err(format!(
            "range-fragment resume refused: {label} {} truncated/size changed (journal {bytes}, disk {})",
            expected.display(), md.len())));
    }
    let actual = sha256_file(expected)?;
    if actual != sha {
        return Err(io_err(format!(
            "range-fragment resume refused: {label} {} SHA-256 changed (journal {sha}, disk {actual})",
            expected.display())));
    }
    Ok(())
}

fn write_atomic(path: &Path, bytes: &[u8]) -> io::Result<()> {
    if let Some(parent) = path.parent() { fs::create_dir_all(parent)?; }
    let tmp = path.with_extension("tmp-range-fragment");
    {
        let mut f = File::create(&tmp).map_err(|e| io_err(format!("{}: {e}", tmp.display())))?;
        f.write_all(bytes).map_err(|e| io_err(format!("{}: {e}", tmp.display())))?;
        f.sync_all().map_err(|e| io_err(format!("{}: {e}", tmp.display())))?;
    }
    fs::rename(&tmp, path).map_err(|e| io_err(format!("{}: {e}", path.display())))?;
    if let Some(parent) = path.parent() {
        if let Ok(dir) = File::open(parent) { let _ = dir.sync_all(); }
    }
    Ok(())
}

fn write_journal(layout: &Layout, journal: &Value, stats: &mut JournalStats) -> io::Result<()> {
    let bytes = serde_json::to_vec_pretty(journal).map_err(|e| io_err(e.to_string()))?;
    write_atomic(&layout.journal, &bytes)?;
    stats.journal_json_writes += 1;
    stats.journal_json_bytes += bytes.len() as u64;
    Ok(())
}

#[derive(Default)]
struct JournalStats {
    journal_json_writes: u64,
    journal_json_bytes: u64,
    group_log_writes: u64,
    group_log_bytes: u64,
}

#[derive(Default)]
struct CoordinatorStats {
    journal: JournalStats,
    helper_ran: bool,
    helper_session_wall_s: f64,
    helper_exit_s: f64,
    helper_exit_wait_s: f64,
    group_hash_wall_s: f64,
    group_commit_wall_s: f64,
    group_verify_wall_s: f64,
    group_hash_workers: usize,
    group_hash_batches: u64,
    group_hash_files: u64,
    group_hash_bytes: u64,
    fold_wall_s: f64,
    assemble_wall_s: f64,
    hash_wall_s: f64,
}

fn report_coordinator(cfg: &Config, stats: &CoordinatorStats, post_helper_tail_s: f64,
                      total_wall_s: f64) {
    if cfg.quiet { return; }
    let journal_writes = stats.journal.journal_json_writes + stats.journal.group_log_writes;
    let journal_bytes = stats.journal.journal_json_bytes + stats.journal.group_log_bytes;
    eprintln!(
        "RANGE_FRAG_COORDINATOR helper_ran={} helper_session_wall_s={:.6} helper_exit_s={:.6} \
         helper_exit_wait_s={:.6} group_hash_wall_s={:.6} group_commit_wall_s={:.6} \
         group_verify_wall_s={:.6} group_hash_workers={} group_hash_batches={} group_hash_files={} \
         group_hash_bytes={} journal_writes={journal_writes} journal_bytes={journal_bytes} \
         journal_json_writes={} journal_json_bytes={} group_log_writes={} group_log_bytes={} \
         fold_wall_s={:.6} assemble_wall_s={:.6} hash_wall_s={:.6} post_helper_tail_s={:.6} \
         total_wall_s={:.6}",
        stats.helper_ran as u8, stats.helper_session_wall_s, stats.helper_exit_s,
        stats.helper_exit_wait_s, stats.group_hash_wall_s, stats.group_commit_wall_s,
        stats.group_verify_wall_s, stats.group_hash_workers, stats.group_hash_batches,
        stats.group_hash_files, stats.group_hash_bytes, stats.journal.journal_json_writes,
        stats.journal.journal_json_bytes, stats.journal.group_log_writes,
        stats.journal.group_log_bytes, stats.fold_wall_s, stats.assemble_wall_s,
        stats.hash_wall_s, post_helper_tail_s, total_wall_s);
}

fn record_digest(value: &Value) -> String {
    let bytes = serde_json::to_vec(value).unwrap_or_default();
    format!("{:x}", Sha256::digest(&bytes))
}

/// Hashes whose exact bytes were already verified by the invoking build in this
/// same run (raw and seps freshly, compact columns by receipt construction or
/// resume re-hash). `internal_build_command_verified` uses them only when the
/// file's current metadata still matches; otherwise it re-reads the file.
pub struct VerifiedInputs {
    pub raw: (u64, String),
    pub map_seps: (u64, String),
    pub columns: [(u64, String); 5],
}

fn file_info_or_verified(path: &Path, verified: Option<&(u64, String)>) -> io::Result<Value> {
    let md = fs::metadata(path).map_err(|e| io_err(format!("{}: {e}", path.display())))?;
    if !md.is_file() { return Err(io_err(format!("{}: not a regular file", path.display()))); }
    match verified {
        Some((bytes, sha)) if *bytes == md.len() => Ok(json!({"path": path, "bytes": md.len(), "sha256": sha})),
        _ => Ok(json!({"path": path, "bytes": md.len(), "sha256": sha256_file(path)?})),
    }
}

fn input_identity(cfg: &Config, verified: Option<&VerifiedInputs>) -> io::Result<Value> {
    // Independent inputs hash concurrently; each file still yields the exact
    // same path/bytes/sha256 entry in the same order and is fully re-read.
    let mut paths = vec![cfg.raw.clone(), cfg.map.join("seps.bin")];
    for name in ["parse.u64", "typemeta", "vocab", "inverse", "histogram"] {
        paths.push(cfg.columns.join(name));
    }
    let values: Vec<Value> = if let Some(v) = verified {
        let expected = [
            Some(&v.raw), Some(&v.map_seps),
            Some(&v.columns[0]), Some(&v.columns[1]), Some(&v.columns[2]), Some(&v.columns[3]), Some(&v.columns[4]),
        ];
        let mut out = Vec::with_capacity(paths.len());
        for (i, path) in paths.iter().enumerate() {
            out.push(file_info_or_verified(path, expected.get(i).copied().flatten())?);
        }
        out
    } else {
        let results: Vec<io::Result<Value>> = std::thread::scope(|scope| {
            let handles: Vec<_> = paths.iter().map(|path| scope.spawn(move || file_info(path))).collect();
            handles.into_iter().map(|h| h.join().unwrap_or_else(|_| Err(io_err("input identity hash thread panicked")))).collect()
        });
        let mut collected = Vec::with_capacity(results.len());
        for result in results {
            collected.push(result?);
        }
        collected
    };
    let mut it = values.into_iter();
    let raw = it.next().expect("raw identity");
    let seps = it.next().expect("seps identity");
    let mut columns = serde_json::Map::new();
    for name in ["parse.u64", "typemeta", "vocab", "inverse", "histogram"] {
        columns.insert(name.into(), it.next().expect("column identity"));
    }
    Ok(json!({
        "raw": raw, "map_seps": seps, "columns": columns,
        "workers": cfg.workers, "grant": cfg.grant, "cap": cfg.cap,
        "groups": cfg.groups, "lanes": cfg.lanes, "target": cfg.target,
    }))
}

/// Write the bounded fold tail list: one path per line in band order, under the
/// range-fragment state directory so the fold invocation passes one bounded path
/// argument instead of every tail path in argv.  It is a transient transport file.
fn write_fold_tail_list(dir: &Path, tails: &[PathBuf]) -> io::Result<tempfile::NamedTempFile> {
    let mut f = tempfile::NamedTempFile::new_in(dir)
        .map_err(|e| io_err(format!("fold tail list in {}: {e}", dir.display())))?;
    f.write_all(b"XSAFOLDLIST1\n").map_err(|e| io_err(format!("fold tail list: {e}")))?;
    f.write_all(format!("{}\n", tails.len()).as_bytes())
        .map_err(|e| io_err(format!("fold tail list: {e}")))?;
    for tail in tails {
        let bytes = tail.as_os_str().as_bytes();
        if bytes.contains(&b'\n') {
            return Err(io_err(format!("fold tail path contains newline: {}", tail.display())));
        }
        f.write_all(bytes).and_then(|()| f.write_all(b"\n"))
            .map_err(|e| io_err(format!("fold tail list: {e}")))?;
    }
    f.as_file().sync_all().map_err(|e| io_err(format!("fold tail list sync: {e}")))?;
    Ok(f)
}

fn run_logged(mut cmd: Command, stdout: &Path, stderr: &Path, what: &str) -> io::Result<()> {
    let out = File::create(stdout).map_err(|e| io_err(format!("{}: {e}", stdout.display())))?;
    let err = File::create(stderr).map_err(|e| io_err(format!("{}: {e}", stderr.display())))?;
    unsafe {
        cmd.pre_exec(|| {
            if libc::setpgid(0, 0) != 0 { return Err(io::Error::last_os_error()); }
            Ok(())
        });
    }
    let mut child = cmd.stdout(out).stderr(err).spawn()
        .map_err(|e| io_err(format!("run {what}: {e}")))?;
    let pid = child.id();
    let status = child.wait().map_err(|e| io_err(format!("wait {what}: {e}")))?;
    if !status.success() {
        unsafe { libc::kill(-(pid as i32), libc::SIGKILL); }
        let tail = fs::read_to_string(stderr).unwrap_or_default();
        let tail: String = tail.chars().rev().take(4000).collect::<String>().chars().rev().collect();
        return Err(io_err(format!("{what} failed ({status}): {tail}")));
    }
    Ok(())
}

fn stderr_tail(path: &Path) -> String {
    let tail = fs::read_to_string(path).unwrap_or_default();
    tail.chars().rev().take(4000).collect::<String>().chars().rev().collect()
}

// A single helper process owns one Engine/Route build across the plan, Wires
// and replay stages.  The coordinator keeps journaling and artifact checks:
// commands on stdin select the next stage after the journal record is durable.
struct Session {
    child: std::process::Child,
    stdin: Option<std::process::ChildStdin>,
    out: BufReader<std::process::ChildStdout>,
    stdout_log: File,
    stderr_path: PathBuf,
    finished: bool,
}

impl Session {
    fn spawn(mut cmd: Command, stdout_path: &Path, stderr_path: &Path) -> io::Result<Self> {
        let stdout_log = File::create(stdout_path)
            .map_err(|e| io_err(format!("{}: {e}", stdout_path.display())))?;
        let stderr_log = File::create(stderr_path)
            .map_err(|e| io_err(format!("{}: {e}", stderr_path.display())))?;
        unsafe {
            cmd.pre_exec(|| {
                if libc::setpgid(0, 0) != 0 { return Err(io::Error::last_os_error()); }
                Ok(())
            });
        }
        let mut child = cmd.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(stderr_log)
            .spawn().map_err(|e| io_err(format!("run range-fragment session: {e}")))?;
        let stdin = child.stdin.take()
            .ok_or_else(|| io_err("range-fragment session stdin pipe"))?;
        let stdout = child.stdout.take()
            .ok_or_else(|| io_err("range-fragment session stdout pipe"))?;
        Ok(Session { child, stdin: Some(stdin), out: BufReader::new(stdout), stdout_log,
                     stderr_path: stderr_path.to_path_buf(), finished: false })
    }
    fn send(&mut self, line: &str) -> io::Result<()> {
        let stdin = self.stdin.as_mut()
            .ok_or_else(|| io_err("range-fragment session stdin closed"))?;
        writeln!(stdin, "{line}").map_err(|e| io_err(format!("range-fragment session write: {e}")))?;
        stdin.flush().map_err(|e| io_err(format!("range-fragment session flush: {e}")))?;
        Ok(())
    }
    fn fail(&mut self, msg: String, what: &str) -> io::Error {
        unsafe { libc::kill(-(self.child.id() as i32), libc::SIGKILL); }
        let status = self.child.wait();
        self.finished = true;
        let _ = self.stdout_log.flush();
        let tail = stderr_tail(&self.stderr_path);
        let st = match status { Ok(s) => format!(" ({s})"), Err(_) => String::new() };
        io_err(format!("{what} failed: {msg}{st}: {tail}"))
    }
    fn stage(&mut self, want: &str, what: &str) -> io::Result<()> {
        let mut line = String::new();
        loop {
            line.clear();
            let n = self.out.read_line(&mut line)
                .map_err(|e| io_err(format!("{what} read: {e}")))?;
            if n == 0 {
                return Err(self.fail(format!("helper session ended before {want} stage"), what));
            }
            let _ = self.stdout_log.write_all(line.as_bytes());
            let _ = self.stdout_log.flush();
            let text = line.trim();
            if let Some(rest) = text.strip_prefix("RANGE_FRAG_STAGE ") {
                if rest.trim() == want { return Ok(()); }
                return Err(self.fail(
                    format!("helper reported stage {} while {want} was expected", rest.trim()), what));
            }
        }
    }
    fn finish(&mut self, what: &str) -> io::Result<()> {
        self.stdin.take();
        let status = self.child.wait().map_err(|e| io_err(format!("{what} wait: {e}")))?;
        self.finished = true;
        if !status.success() {
            unsafe { libc::kill(-(self.child.id() as i32), libc::SIGKILL); }
            let tail = stderr_tail(&self.stderr_path);
            return Err(io_err(format!("{what} failed ({status}): {tail}")));
        }
        Ok(())
    }
}

impl Drop for Session {
    fn drop(&mut self) {
        if !self.finished {
            unsafe { libc::kill(-(self.child.id() as i32), libc::SIGKILL); }
            let _ = self.child.wait();
        }
    }
}

fn check_group_basis(records: &[Option<Value>], plan_sha: &str,
                     wires_digest: &str) -> io::Result<()> {
    for (g, rec) in records.iter().enumerate() {
        if let Some(rec) = rec {
            if rec.get("basis_plan_sha256").and_then(Value::as_str) != Some(plan_sha)
                || rec.get("basis_wires_sha256").and_then(Value::as_str) != Some(wires_digest) {
                return Err(io_err(format!(
                    "range-fragment resume refused: group {g} belongs to different plan/Wires")));
            }
        }
    }
    Ok(())
}

fn verify_wires(journal: &Value, layout: &Layout, groups: u64) -> io::Result<bool> {
    let Some(w) = journal.get("wires") else { return Ok(false); };
    verify_record(w.get("ranges").ok_or_else(|| io_err("range-fragment journal wires: missing ranges"))?, &layout.ranges, "Wires ranges")?;
    let locals = w.get("local").and_then(Value::as_array)
        .ok_or_else(|| io_err("range-fragment journal wires: local not array"))?;
    let carries = w.get("carries").and_then(Value::as_array)
        .ok_or_else(|| io_err("range-fragment journal wires: carries not array"))?;
    if locals.len() != groups as usize || carries.len() != groups as usize {
        return Err(io_err("range-fragment resume refused: Wires count mismatch"));
    }
    for g in 0..groups {
        verify_record(&locals[g as usize], &layout.local_wire(g), &format!("Wires local.{g}"))?;
        verify_record(&carries[g as usize], &layout.carry(g), &format!("Wires carry.{g}"))?;
    }
    Ok(true)
}

fn validate_group_record(g: u64, rec: &Value) -> io::Result<()> {
    let mode = rec.get("writer_mode").and_then(Value::as_str).ok_or_else(||
        io_err(format!("range-fragment resume refused: group {g} missing writer_mode (expected {WRITER_MODE})")))?;
    if mode != WRITER_MODE {
        return Err(io_err(format!(
            "range-fragment resume refused: group {g} writer_mode {mode} != {WRITER_MODE}")));
    }
    if rec.get("group").is_some() {
        return Err(io_err(format!(
            "range-fragment resume refused: group {g} writer_mode {WRITER_MODE} has no group artifact")));
    }
    Ok(())
}

fn verify_tail_contract(g: u64, path: &Path) -> io::Result<()> {
    let mut f = File::open(path).map_err(|e| io_err(format!(
        "range-fragment resume refused: group {g} tail {}: {e}", path.display())))?;
    let mut head = [0u8; 8];
    f.read_exact(&mut head).map_err(|e| io_err(format!(
        "range-fragment resume refused: group {g} tail {} shorter than its contract header: {e}",
        path.display())))?;
    if &head != TAIL_V2_MAGIC {
        return Err(io_err(format!(
            "range-fragment resume refused: group {g} tail {} has an incompatible contract (expected {TAIL_CONTRACT} magic XSAFRGT2)",
            path.display())));
    }
    Ok(())
}

fn verify_groups(journal: &Value, layout: &Layout, groups: u64) -> io::Result<Vec<Option<Value>>> {
    let (out, log_present) = read_group_log(layout, groups)?;
    if let Some(summary) = journal.get("groups") {
        if !log_present {
            return Err(io_err(format!(
                "range-fragment resume refused: journal groups log {} missing while {groups} groups are journaled",
                layout.group_log.display())));
        }
        let obj = summary.as_object().ok_or_else(|| io_err(
            "range-fragment journal groups: expected committed count/digest object"))?;
        let count = obj.get("count").and_then(Value::as_u64)
            .ok_or_else(|| io_err("range-fragment journal groups: missing count"))?;
        if count != groups {
            return Err(io_err(format!("range-fragment resume refused: groups count {count} != {groups}")));
        }
        let recorded = out.iter().filter(|rec| rec.is_some()).count() as u64;
        if recorded != groups {
            return Err(io_err(format!(
                "range-fragment resume refused: journal groups log {} records {recorded} of {groups} committed groups",
                layout.group_log.display())));
        }
        let expected = obj.get("sha256").and_then(Value::as_str)
            .ok_or_else(|| io_err("range-fragment journal groups: missing SHA-256"))?;
        let actual = record_digest(&json!(&out));
        if actual != expected {
            return Err(io_err(format!(
                "range-fragment resume refused: journal groups log {} set digest changed (journal {expected}, log {actual})",
                layout.group_log.display())));
        }
    }
    let tasks: Vec<(u64, usize)> = out.iter().enumerate()
        .filter(|(_, rec)| rec.is_some())
        .flat_map(|(g, _)| (0..GROUP_FILE_KINDS.len()).map(move |kind| (g as u64, kind)))
        .collect();
    let checks = parallel_map(tasks.len(), GROUP_HASH_MAX_WORKERS, |i| {
        let (g, kind) = tasks[i];
        let rec = out[g as usize].as_ref().expect("recorded group");
        let name = GROUP_FILE_KINDS[kind];
        let value = rec.get(name)
            .ok_or_else(|| io_err(format!("range-fragment journal group: missing {name}")))?;
        let path = group_file_path(layout, g, kind);
        if name == "tail" { verify_tail_contract(g, &path)?; }
        verify_record(value, &path, &format!("group {g} {name}"))
    });
    for check in checks { check?; }
    Ok(out)
}

fn read_group_log(layout: &Layout, groups: u64) -> io::Result<(Vec<Option<Value>>, bool)> {
    let path = &layout.group_log;
    let mut out: Vec<Option<Value>> = vec![None; groups as usize];
    let file = match File::open(path) {
        Ok(f) => f,
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok((out, false)),
        Err(e) => return Err(io_err(format!(
            "range-fragment resume refused: journal groups log {}: {e}", path.display()))),
    };
    let mut reader = BufReader::new(file);
    let mut line = String::new();
    let mut lineno = 0u64;
    loop {
        line.clear();
        let n = reader.read_line(&mut line).map_err(|e| io_err(format!(
            "range-fragment resume refused: journal groups log {}: {e}", path.display())))?;
        if n == 0 { break; }
        lineno += 1;
        let text = line.trim_end_matches(|c| c == '\n' || c == '\r');
        let fail = |what: String| io_err(format!(
            "range-fragment resume refused: journal groups log {}: line {lineno} {what}", path.display()));
        if text.is_empty() { return Err(fail("empty".into())); }
        let entry: Value = serde_json::from_str(text).map_err(|e| fail(format!("corrupt: {e}")))?;
        let g = entry.get("g").and_then(Value::as_u64)
            .ok_or_else(|| fail("missing range id".into()))?;
        if g >= groups {
            return Err(fail(format!("range {g} outside 0..{groups}")));
        }
        if out[g as usize].is_some() {
            return Err(fail(format!("duplicate record for group {g}")));
        }
        let digest = entry.get("digest").and_then(Value::as_str)
            .ok_or_else(|| fail("missing record digest".into()))?;
        let record = entry.get("record")
            .ok_or_else(|| fail("missing record".into()))?;
        if !record.is_object() {
            return Err(fail(format!("group {g} record is not an object")));
        }
        validate_group_record(g, record)?;
        let actual = record_digest(record);
        if actual != digest {
            return Err(fail(format!(
                "group {g} record digest changed (recorded {digest}, actual {actual})")));
        }
        out[g as usize] = Some(record.clone());
    }
    Ok((out, true))
}

fn append_group_records(layout: &Layout, records: &[(u64, Value)], stats: &mut JournalStats) -> io::Result<()> {
    if records.is_empty() { return Ok(()); }
    let mut buf = Vec::new();
    for (g, record) in records {
        let line = json!({"g": g, "digest": record_digest(record), "record": record});
        serde_json::to_writer(&mut buf, &line)
            .map_err(|e| io_err(format!("range-fragment journal groups log: {e}")))?;
        buf.push(b'\n');
    }
    let existed = layout.group_log.exists();
    let mut f = fs::OpenOptions::new().create(true).append(true).open(&layout.group_log)
        .map_err(|e| io_err(format!("{}: {e}", layout.group_log.display())))?;
    f.write_all(&buf).map_err(|e| io_err(format!("{}: {e}", layout.group_log.display())))?;
    f.sync_all().map_err(|e| io_err(format!("{}: {e}", layout.group_log.display())))?;
    if !existed {
        if let Some(parent) = layout.group_log.parent() {
            if let Ok(dir) = File::open(parent) { let _ = dir.sync_all(); }
        }
    }
    stats.group_log_writes += 1;
    stats.group_log_bytes += buf.len() as u64;
    Ok(())
}

fn bounded_workers(tasks: usize, cap: usize) -> usize {
    if tasks == 0 { 0 } else { cap.max(1).min(tasks) }
}

fn parallel_map<T: Send>(tasks: usize, cap: usize, f: impl Fn(usize) -> T + Sync) -> Vec<T> {
    if tasks == 0 { return Vec::new(); }
    let workers = bounded_workers(tasks, cap);
    let next = AtomicUsize::new(0);
    let (tx, rx) = std::sync::mpsc::channel::<(usize, T)>();
    let out = std::thread::scope(|scope| {
        for _ in 0..workers {
            let tx = tx.clone();
            let next = &next;
            let f = &f;
            scope.spawn(move || loop {
                let i = next.fetch_add(1, Ordering::Relaxed);
                if i >= tasks { break; }
                if tx.send((i, f(i))).is_err() { break; }
            });
        }
        drop(tx);
        let mut out: Vec<Option<T>> = (0..tasks).map(|_| None).collect();
        for (i, value) in rx { out[i] = Some(value); }
        out
    });
    out.into_iter().map(|value| value.expect("bounded task result")).collect()
}

fn group_file_path(layout: &Layout, g: u64, kind: usize) -> PathBuf {
    match kind {
        0 => layout.fragment(g),
        1 => layout.chi(g),
        2 => layout.tail(g),
        _ => unreachable!("group file kind"),
    }
}

struct GroupBatchHash {
    records: Vec<(u64, Value)>,
    files: u64,
    bytes: u64,
    workers: usize,
}

fn hash_group_batch(layout: &Layout, batch: &[u64], plan_sha: &str, wires_sha: &str)
    -> io::Result<GroupBatchHash> {
    let tasks: Vec<(u64, usize)> = batch.iter()
        .flat_map(|&g| (0..GROUP_FILE_KINDS.len()).map(move |kind| (g, kind)))
        .collect();
    let workers = bounded_workers(tasks.len(), GROUP_HASH_MAX_WORKERS);
    let mut infos = parallel_map(tasks.len(), GROUP_HASH_MAX_WORKERS, |i| {
        let (g, kind) = tasks[i];
        file_info(&group_file_path(layout, g, kind))
    }).into_iter();
    let mut records = Vec::with_capacity(batch.len());
    let mut files = 0u64;
    let mut bytes = 0u64;
    for &g in batch {
        let mut rec = serde_json::Map::new();
        rec.insert("writer_mode".into(), json!(WRITER_MODE));
        for name in GROUP_FILE_KINDS.iter() {
            let info = infos.next().expect("group file task")?;
            bytes += info.get("bytes").and_then(Value::as_u64).unwrap_or(0);
            files += 1;
            rec.insert((*name).into(), info);
        }
        rec.insert("basis_plan_sha256".into(), json!(plan_sha));
        rec.insert("basis_wires_sha256".into(), json!(wires_sha));
        records.push((g, Value::Object(rec)));
    }
    Ok(GroupBatchHash { records, files, bytes, workers })
}

fn validate_or_init(cfg: &Config, layout: &Layout, verified: Option<&VerifiedInputs>) -> io::Result<Value> {
    let identity = input_identity(cfg, verified)?;
    if cfg.resume {
        let bytes = fs::read(&layout.journal)
            .map_err(|e| io_err(format!("range-fragment resume refused: {}: {e}", layout.journal.display())))?;
        let journal: Value = serde_json::from_slice(&bytes)
            .map_err(|e| io_err(format!("range-fragment resume refused: {}: corrupt journal: {e}", layout.journal.display())))?;
        let format = journal.get("format").and_then(Value::as_str);
        if let Some(old) = format.filter(|f| LEGACY_FORMATS.contains(f)) {
            return Err(io_err(format!(
                "range-fragment resume refused: journal format {old} is incompatible with {FORMAT}; use a fresh work directory")));
        }
        if format != Some(FORMAT) {
            return Err(io_err(format!(
                "range-fragment resume refused: journal format (expected {FORMAT}, writer_mode {WRITER_MODE})")));
        }
        match journal.get("writer_mode").and_then(Value::as_str) {
            Some(mode) if mode == WRITER_MODE => {}
            Some(mode) => return Err(io_err(format!(
                "range-fragment resume refused: journal writer_mode {mode} != {WRITER_MODE}"))),
            None => return Err(io_err(format!(
                "range-fragment resume refused: journal writer_mode missing (expected {WRITER_MODE})"))),
        }
        let expected_log = json!({"path": &layout.group_log, "format": GROUP_LOG_FORMAT});
        if journal.get("group_log") != Some(&expected_log) {
            return Err(io_err(format!(
                "range-fragment resume refused: journal groups log contract {} expected {GROUP_LOG_FORMAT}",
                layout.group_log.display())));
        }
        match journal.get("tail_contract").and_then(Value::as_str) {
            Some(contract) if contract == TAIL_CONTRACT => {}
            Some(contract) => return Err(io_err(format!(
                "range-fragment resume refused: journal tail_contract {contract} != {TAIL_CONTRACT}"))),
            None => return Err(io_err(format!(
                "range-fragment resume refused: journal tail_contract missing (expected {TAIL_CONTRACT})"))),
        }
        if journal.get("identity") != Some(&identity) {
            return Err(io_err("range-fragment resume refused: raw/map/columns/geometry identity changed"));
        }
        return Ok(journal);
    }
    if layout.base.exists() {
        let mut entries = fs::read_dir(&layout.base)?;
        if entries.next().is_some() {
            return Err(io_err(format!(
                "range-fragment fresh mode refuses non-empty {}; use resume or a fresh work directory",
                layout.base.display())));
        }
    }
    for p in [&layout.state, &layout.logs, &layout.wire, &layout.carries, &layout.fragments, &layout.full] {
        fs::create_dir_all(p)?;
    }
    Ok(json!({
        "format": FORMAT,
        "writer_mode": WRITER_MODE,
        "tail_contract": TAIL_CONTRACT,
        "identity": identity,
        "group_log": {"path": &layout.group_log, "format": GROUP_LOG_FORMAT},
        "state": "initialized",
    }))
}

fn internal_command(args: &[String], verified: Option<VerifiedInputs>) -> io::Result<Option<PublishedProduct>> {
    let t0 = Instant::now();
    let cfg = parse_args(args)?;
    let bundle = crate::bundle::resolve().map_err(io_err)?;
    let helper = bundle.join("range_fragment");
    let xsa_finish = bundle.join("xsa_finish");
    let xsa = std::env::current_exe().map_err(|e| io_err(format!("current xsa: {e}")))?;
    if !helper.is_file() || !xsa_finish.is_file() {
        return Err(io_err(format!("range-fragment bundle missing helper: {} / {}", helper.display(), xsa_finish.display())));
    }
    if !cfg.raw.is_file() || !cfg.map.join("seps.bin").is_file() {
        return Err(io_err("range-fragment raw or map/seps.bin missing"));
    }
    for name in ["parse.u64", "typemeta", "vocab", "inverse", "histogram"] {
        if !cfg.columns.join(name).is_file() {
            return Err(io_err(format!("range-fragment column {}: missing", cfg.columns.join(name).display())));
        }
    }
    let layout = Layout::new(&cfg.work, &cfg.output);
    let mut journal = validate_or_init(&cfg, &layout, verified.as_ref())?;
    let mut groups = cfg.groups;
    let mut stats = CoordinatorStats::default();
    let mut t_helper_exit: Option<Instant> = None;
    fs::create_dir_all(&layout.state)?;
    fs::create_dir_all(&layout.logs)?;
    fs::create_dir_all(&layout.wire)?;
    fs::create_dir_all(&layout.carries)?;

    let start_session = || -> io::Result<Session> {
        let mut cmd = Command::new(&helper);
        cmd.arg("run-native").arg(&cfg.raw).arg(&cfg.columns).arg(&cfg.map)
            .arg(cfg.workers.to_string()).arg(cfg.grant.to_string()).arg(cfg.cap.to_string())
            .arg(cfg.lanes.to_string()).arg(&layout.plan).arg(&layout.ranges)
            .arg(&layout.base).arg(&xsa_finish).arg(&xsa)
            .env("XSA_RANGE_FRAGMENT_SESSION", "1")
            .env("XSA_RANGE_DIRECT_M1_TMP", layout.output.with_extension("tmp-range-fragment"))
            .env("RANGE_NATIVE_PLAN_TARGET", cfg.target.to_string())
            .env("BOUNDARY_M20_SIDEBAND", "1");
        cmd.env_remove("XSA_M20_LOOKUPS");
        cmd.env_remove("XSA_CTX_SIDEBAND");
        cmd.env_remove("XSA_CTX_SIDEBAND_FD");
        let (out, err) = layout.log("stages");
        Session::spawn(cmd, &out, &err)
    };

    // PLAN: verify adoption first; never run a producer on a corrupted artifact.
    let plan_record = if cfg.resume {
        let record = journal.get("plan").cloned()
            .ok_or_else(|| io_err("range-fragment resume refused: range-plan.txt is not journaled"))?;
        verify_record(&record, &layout.plan, "range-plan.txt")?;
        groups = plan_range_count(&layout.plan)?;
        if let Some(recorded) = journal.get("ranges").and_then(Value::as_u64) {
            if recorded != groups {
                return Err(io_err("range-fragment resume refused: journal range count differs from plan"));
            }
        }
        Some(record)
    } else { None };
    let mut plan_sha = plan_record.as_ref()
        .and_then(|r| r.get("sha256")).and_then(Value::as_str).unwrap_or("").to_string();
    if cfg.resume && !cfg.quiet {
        eprintln!("RANGE_FRAG_PLAN path={} sha256={plan_sha}", layout.plan.display());
    }
    if cfg.plan_only {
        if plan_record.is_none() {
            let t_session = Instant::now();
            let mut sess = start_session()?;
            sess.send(&format!("plan {}", cfg.groups))?;
            sess.stage("plan", "range-fragment plan")?;
            let rec = file_info(&layout.plan)?;
            plan_sha = rec.get("sha256").and_then(Value::as_str).unwrap_or("").to_string();
            groups = plan_range_count(&layout.plan)?;
            journal["plan"] = rec;
            journal["ranges"] = json!(groups);
            journal["state"] = json!("plan");
            write_journal(&layout, &journal, &mut stats.journal)?;
            if !cfg.quiet {
                eprintln!("RANGE_FRAG_PLAN path={} sha256={plan_sha}", layout.plan.display());
            }
            let t_finish = Instant::now();
            sess.finish("range-fragment plan")?;
            stats.helper_ran = true;
            stats.helper_session_wall_s = t_session.elapsed().as_secs_f64();
            stats.helper_exit_wait_s = t_finish.elapsed().as_secs_f64();
            stats.helper_exit_s = t0.elapsed().as_secs_f64();
            t_helper_exit = Some(Instant::now());
            if !cfg.quiet {
                eprintln!("RANGE_FRAG_HELPER_EXIT helper_session_wall_s={:.6} helper_exit_s={:.6} helper_exit_wait_s={:.6}",
                          stats.helper_session_wall_s, stats.helper_exit_s, stats.helper_exit_wait_s);
            }
        }
        let post_helper_tail_s = t_helper_exit.map(|t| t.elapsed().as_secs_f64()).unwrap_or(0.0);
        report_coordinator(&cfg, &stats, post_helper_tail_s, t0.elapsed().as_secs_f64());
        return Ok(None);
    }

    // WIRES + compact/full carries, then groups.  All journaled artifacts are
    // checked before a session is started.
    let wires_ok = if cfg.resume { verify_wires(&journal, &layout, groups)? } else { false };
    let mut wires_digest = if wires_ok {
        if !cfg.quiet {
            eprintln!("RANGE_FRAG_ADOPT wires count={groups}");
        }
        Some(record_digest(journal.get("wires").unwrap_or(&Value::Null)))
    } else { None };
    let t_verify = Instant::now();
    let mut group_records = if plan_record.is_some() {
        verify_groups(&journal, &layout, groups)?
    } else {
        Vec::new()
    };
    stats.group_verify_wall_s = t_verify.elapsed().as_secs_f64();
    if let Some(d) = wires_digest.as_deref() {
        check_group_basis(&group_records, &plan_sha, d)?;
    }
    let need_plan = plan_record.is_none();
    let mut missing: Vec<u64> = if plan_record.is_some() {
        (0..groups).filter(|g| group_records[*g as usize].is_none()).collect()
    } else { Vec::new() };

    if need_plan || !wires_ok || !missing.is_empty() {
        let t_session = Instant::now();
        let mut sess = start_session()?;
        if need_plan {
            sess.send(&format!("plan {}", cfg.groups))?;
            sess.stage("plan", "range-fragment plan")?;
            let rec = file_info(&layout.plan)?;
            plan_sha = rec.get("sha256").and_then(Value::as_str).unwrap_or("").to_string();
            groups = plan_range_count(&layout.plan)?;
            journal["plan"] = rec;
            journal["ranges"] = json!(groups);
            journal["state"] = json!("plan");
            write_journal(&layout, &journal, &mut stats.journal)?;
            if !cfg.quiet {
                eprintln!("RANGE_FRAG_PLAN path={} sha256={plan_sha}", layout.plan.display());
            }
            group_records = vec![None; groups as usize];
            missing = (0..groups).collect();
        }
        if !wires_ok {
            sess.send("wires")?;
            sess.stage("wires", "range-fragment wires")?;
            let mut locals = Vec::new();
            let mut carries = Vec::new();
            for g in 0..groups {
                locals.push(file_info(&layout.local_wire(g))?);
                carries.push(file_info(&layout.carry(g))?);
            }
            let ranges = file_info(&layout.ranges)?;
            let w = json!({"ranges": ranges, "local": locals, "carries": carries,
                           "basis_plan_sha256": plan_sha});
            journal["wires"] = w;
            journal["state"] = json!("wires");
            write_journal(&layout, &journal, &mut stats.journal)?;
            wires_digest = Some(record_digest(journal.get("wires").unwrap_or(&Value::Null)));
            check_group_basis(&group_records, &plan_sha, wires_digest.as_deref().unwrap())?;
            missing = (0..groups)
                .filter(|g| group_records[*g as usize].is_none()).collect();
        }
        let t_finish;
        if !missing.is_empty() {
            let mut line = String::from("run");
            for g in &missing { line.push(' '); line.push_str(&g.to_string()); }
            sess.send(&line)?;
            sess.stage("run", "range-fragment run")?;
            t_finish = Instant::now();
            sess.finish("range-fragment run")?;
        } else {
            t_finish = Instant::now();
            sess.finish("range-fragment session")?;
        }
        stats.helper_ran = true;
        stats.helper_session_wall_s = t_session.elapsed().as_secs_f64();
        stats.helper_exit_wait_s = t_finish.elapsed().as_secs_f64();
        stats.helper_exit_s = t0.elapsed().as_secs_f64();
        t_helper_exit = Some(Instant::now());
        if !cfg.quiet {
            eprintln!("RANGE_FRAG_HELPER_EXIT helper_session_wall_s={:.6} helper_exit_s={:.6} helper_exit_wait_s={:.6}",
                      stats.helper_session_wall_s, stats.helper_exit_s, stats.helper_exit_wait_s);
        }
    }

    // RANGE FRAGMENTS / CHI / CONTEXT TAILS
    if !missing.is_empty() {
        for batch in missing.chunks(GROUP_RECORD_BATCH) {
            let t_hash = Instant::now();
            let hashed = hash_group_batch(&layout, batch, &plan_sha,
                                          wires_digest.as_deref().unwrap_or(""))?;
            stats.group_hash_wall_s += t_hash.elapsed().as_secs_f64();
            stats.group_hash_batches += 1;
            stats.group_hash_workers = stats.group_hash_workers.max(hashed.workers);
            stats.group_hash_files += hashed.files;
            stats.group_hash_bytes += hashed.bytes;
            let t_commit = Instant::now();
            append_group_records(&layout, &hashed.records, &mut stats.journal)?;
            stats.group_commit_wall_s += t_commit.elapsed().as_secs_f64();
            let mut done = group_records.iter().filter(|x| x.is_some()).count();
            for (g, rec) in hashed.records {
                group_records[g as usize] = Some(rec);
                done += 1;
                if !cfg.quiet {
                    eprintln!("RANGE_FRAG_RANGE_RECORDED range={g} completed={done}/{groups}");
                }
            }
        }
    } else if !cfg.quiet {
        eprintln!("RANGE_FRAG_ADOPT groups count={groups} (validated)");
    }
    for g in 0..groups {
        if group_records[g as usize].is_none() {
            return Err(io_err(format!("range-fragment journal missing range {g} after execution")));
        }
    }
    let group_set_digest = record_digest(&json!(&group_records));
    let groups_commit = json!({"count": groups, "sha256": group_set_digest});
    if journal.get("groups") != Some(&groups_commit) {
        journal["groups"] = groups_commit;
        journal["state"] = json!(format!("groups {groups}/{groups}"));
        write_journal(&layout, &journal, &mut stats.journal)?;
    }

    // TRAILER
    if let Some(record) = journal.get("trailer") {
        verify_record(record, &layout.trailer, "trailer")?;
        if record.get("basis_groups_sha256").and_then(Value::as_str) != Some(group_set_digest.as_str()) {
            return Err(io_err("range-fragment resume refused: trailer belongs to different groups"));
        }
    } else {
        let tail_paths: Vec<PathBuf> = (0..groups).map(|g| layout.tail(g)).collect();
        let tail_list = write_fold_tail_list(&layout.state, &tail_paths)?;
        let mut cmd = Command::new(&xsa);
        cmd.arg("range-fold")
            .arg("--map").arg(&cfg.map)
            .arg("--text-len").arg(fs::metadata(&cfg.raw)?.len().to_string())
            .arg("--credit").arg(cfg.fold_credit.to_string())
            .arg("--tail-list").arg(tail_list.path())
            .arg(&layout.trailer);
        let (out, err) = layout.log("fold");
        let t_fold = Instant::now();
        run_logged(cmd, &out, &err, "range-fragment balanced trailer fold")?;
        drop(tail_list);
        stats.fold_wall_s += t_fold.elapsed().as_secs_f64();
        let mut record = file_info(&layout.trailer)?;
        record["basis_groups_sha256"] = json!(group_set_digest);
        journal["trailer"] = record;
        journal["state"] = json!("trailer");
        write_journal(&layout, &journal, &mut stats.journal)?;
    }

    // ASSEMBLE / PUBLISH
    let expected_sha = cfg.expected_sha.as_deref();
    let expected_size = cfg.expected_size;
    if let Some(record) = journal.get("index") {
        verify_record(record, &layout.output, "index")?;
        if let (Some(sha), Some(size)) = (expected_sha, expected_size) {
            // verify_record just proved the disk object equals this journal record;
            // compare the recorded identity (no second full-file hash pass).
            let stored_sha = record.get("sha256").and_then(Value::as_str).unwrap_or("");
            let stored_bytes = record.get("bytes").and_then(Value::as_u64).unwrap_or(u64::MAX);
            if stored_sha != sha || stored_bytes != size {
                return Err(io_err("range-fragment resume refused: journaled index does not match canonical pin (sha/size)"));
            }
        }
        if record.get("basis_groups_sha256").and_then(Value::as_str) != Some(group_set_digest.as_str())
            || record.get("basis_trailer_sha256").and_then(Value::as_str)
                != journal.get("trailer").and_then(|r| r.get("sha256")).and_then(Value::as_str) {
            return Err(io_err("range-fragment resume refused: index belongs to different groups/trailer"));
        }
        if !cfg.quiet {
            println!("RANGE_FRAG_ADOPT index path={} bytes={}", layout.output.display(), fs::metadata(&layout.output)?.len());
        }
        let post_helper_tail_s = t_helper_exit.map(|t| t.elapsed().as_secs_f64()).unwrap_or(0.0);
        report_coordinator(&cfg, &stats, post_helper_tail_s, t0.elapsed().as_secs_f64());
        let bytes = record.get("bytes").and_then(Value::as_u64).unwrap_or(u64::MAX);
        let sha256 = record.get("sha256").and_then(Value::as_str).unwrap_or("").to_string();
        let stamp = FileStamp::of(&fs::metadata(&layout.output)?);
        return Ok(Some(PublishedProduct { path: layout.output.clone(), bytes, sha256, stamp }));
    }
    if let Some(parent) = layout.output.parent() { fs::create_dir_all(parent)?; }
    let tmp = layout.output.with_extension("tmp-range-fragment");
    let _ = fs::remove_file(&tmp);
    let mut cmd = Command::new(&helper);
    cmd.arg("assemble-native").arg(&cfg.columns).arg(cfg.grant.to_string())
        .arg(cfg.lanes.to_string()).arg(&layout.ranges).arg(&layout.base)
        .arg(&tmp).arg(&layout.trailer);
    let (out, err) = layout.log("assemble");
    let t_assemble = Instant::now();
    run_logged(cmd, &out, &err, "range-fragment container assembly")?;
    let assemble_s = t_assemble.elapsed().as_secs_f64();
    stats.assemble_wall_s = assemble_s;
    let bytes = fs::metadata(&tmp)?.len();
    let t_hash = Instant::now();
    let digest = sha256_file(&tmp)?;
    let hash_s = t_hash.elapsed().as_secs_f64();
    stats.hash_wall_s = hash_s;
    if !cfg.quiet {
        eprintln!("RANGE_FRAG_ASSEMBLE_HASH bytes={bytes} assemble_wall_s={assemble_s:.6} hash_wall_s={hash_s:.6}");
    }
    if let Some(size) = expected_size {
        if bytes != size {
            let _ = fs::remove_file(&tmp);
            return Err(io_err(format!("range-fragment container size {bytes} != expected {size}")));
        }
    }
    if let Some(sha) = expected_sha {
        if digest != sha {
            let _ = fs::remove_file(&tmp);
            return Err(io_err(format!("range-fragment container SHA-256 {digest} != expected {sha}")));
        }
    }
    fs::rename(&tmp, &layout.output).map_err(|e| io_err(format!("publish {}: {e}", layout.output.display())))?;
    if let Some(parent) = layout.output.parent() {
        if let Ok(dir) = File::open(parent) { let _ = dir.sync_all(); }
    }
    let mut record = json!({"path": &layout.output, "bytes": bytes, "sha256": digest});
    record["basis_groups_sha256"] = json!(group_set_digest);
    record["basis_trailer_sha256"] = json!(journal.get("trailer").and_then(|r| r.get("sha256")).and_then(Value::as_str).unwrap_or(""));
    journal["index"] = record;
    journal["state"] = json!("complete");
    write_journal(&layout, &journal, &mut stats.journal)?;
    if !cfg.quiet {
        println!("RANGE_FRAG_DONE index={} bytes={bytes} sha256={digest} ranges={groups} plan_sha256={plan_sha}",
                 layout.output.display());
    }
    let post_helper_tail_s = t_helper_exit.map(|t| t.elapsed().as_secs_f64()).unwrap_or(0.0);
    report_coordinator(&cfg, &stats, post_helper_tail_s, t0.elapsed().as_secs_f64());
    let stamp = FileStamp::of(&fs::metadata(&layout.output)?);
    Ok(Some(PublishedProduct { path: layout.output.clone(), bytes, sha256: digest, stamp }))
}

/// The published product's identity and file stamp. The invoking build hashes
/// the same file again only when the metadata no longer matches these bytes.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct FileStamp {
    dev: u64,
    ino: u64,
    len: u64,
    mtime: i64,
    mtime_ns: i64,
    ctime: i64,
    ctime_ns: i64,
}

impl FileStamp {
    fn of(meta: &fs::Metadata) -> Self {
        Self {
            dev: meta.dev(),
            ino: meta.ino(),
            len: meta.len(),
            mtime: meta.mtime(),
            mtime_ns: meta.mtime_nsec(),
            ctime: meta.ctime(),
            ctime_ns: meta.ctime_nsec(),
        }
    }
}

pub struct PublishedProduct {
    path: PathBuf,
    bytes: u64,
    sha256: String,
    stamp: FileStamp,
}

impl PublishedProduct {
    /// The exact digest for `path` only while its metadata still names the
    /// inode this command hashed and published.
    pub fn verified_sha(&self, path: &Path) -> Option<(&str, u64)> {
        if self.path.as_path() != path { return None; }
        let meta = fs::metadata(path).ok()?;
        if FileStamp::of(&meta) != self.stamp { return None; }
        Some((&self.sha256, self.bytes))
    }
}

pub fn internal_build_command(args: &[String]) -> io::Result<()> {
    internal_command(args, None).map(|_| ())
}

/// Build entry for a caller in the same process that already proved every
/// input hash; the direct internal-command path keeps hashing from bytes.
/// Returns the published product identity so the caller can reuse the digest
/// it just computed instead of re-reading the container twice.
pub fn internal_build_command_verified(args: &[String], verified: VerifiedInputs)
    -> io::Result<Option<PublishedProduct>> {
    internal_command(args, Some(verified))
}
