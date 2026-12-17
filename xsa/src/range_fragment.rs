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
use std::os::unix::process::CommandExt;
use std::process::{Command, Stdio};
use std::time::Instant;

const FORMAT: &str = "xsa-range-fragment-v2";
// The range-native helper child runs the private exact chi-only writer: no
// local m1/m11/m12/m13 group container exists, so it is not journaled or
// adopted.  A journal whose writer_mode differs (or an older journal without
// this field) refuses by name instead of ignoring missing group files.
const WRITER_MODE: &str = "chi-only";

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
            chi_union: base.join("chi-union"),
            output: output.to_path_buf(),
            base,
        }
    }
    fn local_wire(&self, g: u64) -> PathBuf { self.wire.join(format!("local.{g}")) }
    fn carry(&self, g: u64) -> PathBuf { self.carries.join(format!("carry.{g}")) }
    fn full_carry(&self, g: u64) -> PathBuf { self.carries.join(format!("full.{g}")) }
    fn fragment(&self, g: u64) -> PathBuf { self.fragments.join(format!("frag.{g}")) }
    fn full_range(&self, g: u64) -> PathBuf { self.full.join(format!("range.{g}")) }
    fn chi(&self, g: u64) -> PathBuf { self.full_range(g).join("chi") }
    fn tail(&self, g: u64) -> PathBuf { self.full_range(g).join("tail") }
    fn chi_carry(&self, g: u64) -> PathBuf { self.full_range(g).join("chi-carry") }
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
    Ok(Config { raw, map, columns, work, output, groups, workers, grant, cap, lanes, target,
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

fn write_journal(layout: &Layout, journal: &Value) -> io::Result<()> {
    let bytes = serde_json::to_vec_pretty(journal).map_err(|e| io_err(e.to_string()))?;
    write_atomic(&layout.journal, &bytes)
}

fn record_digest(value: &Value) -> String {
    let bytes = serde_json::to_vec(value).unwrap_or_default();
    format!("{:x}", Sha256::digest(&bytes))
}

fn input_identity(cfg: &Config) -> io::Result<Value> {
    let raw = file_info(&cfg.raw)?;
    let seps = file_info(&cfg.map.join("seps.bin"))?;
    let mut columns = serde_json::Map::new();
    for name in ["parse.u64", "phrases.ref", "vocab", "inverse", "histogram"] {
        columns.insert(name.into(), file_info(&cfg.columns.join(name))?);
    }
    Ok(json!({
        "raw": raw, "map_seps": seps, "columns": columns,
        "workers": cfg.workers, "grant": cfg.grant, "cap": cfg.cap,
        "groups": cfg.groups, "lanes": cfg.lanes, "target": cfg.target,
    }))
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
    let fulls = w.get("full_carries").and_then(Value::as_array)
        .ok_or_else(|| io_err("range-fragment journal wires: full_carries not array"))?;
    if locals.len() != groups as usize || carries.len() != groups as usize || fulls.len() != groups as usize {
        return Err(io_err("range-fragment resume refused: Wires count mismatch"));
    }
    for g in 0..groups {
        verify_record(&locals[g as usize], &layout.local_wire(g), &format!("Wires local.{g}"))?;
        verify_record(&carries[g as usize], &layout.carry(g), &format!("Wires carry.{g}"))?;
        verify_record(&fulls[g as usize], &layout.full_carry(g), &format!("Wires full.{g}"))?;
    }
    Ok(true)
}

fn verify_groups(journal: &Value, layout: &Layout, groups: u64) -> io::Result<Vec<Option<Value>>> {
    let mut out = vec![None; groups as usize];
    let Some(groups_val) = journal.get("groups") else { return Ok(out); };
    let arr = groups_val.as_array().ok_or_else(|| io_err("range-fragment journal groups: expected array"))?;
    if arr.len() != groups as usize {
        return Err(io_err(format!("range-fragment resume refused: groups count {} != {groups}", arr.len())));
    }
    for (g, rec) in arr.iter().enumerate() {
        if rec.is_null() { continue; }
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
        verify_record(rec.get("fragment").ok_or_else(|| io_err("range-fragment journal group: missing fragment"))?,
                      &layout.fragment(g as u64), &format!("group {g} fragment"))?;
        verify_record(rec.get("chi").ok_or_else(|| io_err("range-fragment journal group: missing chi"))?,
                      &layout.chi(g as u64), &format!("group {g} chi"))?;
        verify_record(rec.get("tail").ok_or_else(|| io_err("range-fragment journal group: missing tail"))?,
                      &layout.tail(g as u64), &format!("group {g} tail"))?;
        verify_record(rec.get("chi_carry").ok_or_else(|| io_err("range-fragment journal group: missing chi_carry"))?,
                      &layout.chi_carry(g as u64), &format!("group {g} chi_carry"))?;
        out[g] = Some(rec.clone());
    }
    Ok(out)
}

fn group_record(layout: &Layout, g: u64, plan_sha: &str, wires_sha: &str) -> io::Result<Value> {
    Ok(json!({
        "writer_mode": WRITER_MODE,
        "fragment": file_info(&layout.fragment(g))?,
        "chi": file_info(&layout.chi(g))?,
        "tail": file_info(&layout.tail(g))?,
        "chi_carry": file_info(&layout.chi_carry(g))?,
        "basis_plan_sha256": plan_sha,
        "basis_wires_sha256": wires_sha,
    }))
}

fn validate_or_init(cfg: &Config, layout: &Layout) -> io::Result<Value> {
    let identity = input_identity(cfg)?;
    if cfg.resume {
        let bytes = fs::read(&layout.journal)
            .map_err(|e| io_err(format!("range-fragment resume refused: {}: {e}", layout.journal.display())))?;
        let journal: Value = serde_json::from_slice(&bytes)
            .map_err(|e| io_err(format!("range-fragment resume refused: {}: corrupt journal: {e}", layout.journal.display())))?;
        if journal.get("format").and_then(Value::as_str) != Some(FORMAT) {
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
    Ok(json!({"format": FORMAT, "writer_mode": WRITER_MODE, "identity": identity, "state": "initialized"}))
}

fn internal_command(args: &[String]) -> io::Result<()> {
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
    for name in ["parse.u64", "phrases.ref", "vocab", "inverse", "histogram"] {
        if !cfg.columns.join(name).is_file() {
            return Err(io_err(format!("range-fragment column {}: missing", cfg.columns.join(name).display())));
        }
    }
    let layout = Layout::new(&cfg.work, &cfg.output);
    let mut journal = validate_or_init(&cfg, &layout)?;
    let mut groups = cfg.groups;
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
            let mut sess = start_session()?;
            sess.send(&format!("plan {}", cfg.groups))?;
            sess.stage("plan", "range-fragment plan")?;
            let rec = file_info(&layout.plan)?;
            plan_sha = rec.get("sha256").and_then(Value::as_str).unwrap_or("").to_string();
            groups = plan_range_count(&layout.plan)?;
            journal["plan"] = rec;
            journal["ranges"] = json!(groups);
            journal["state"] = json!("plan");
            write_journal(&layout, &journal)?;
            if !cfg.quiet {
                eprintln!("RANGE_FRAG_PLAN path={} sha256={plan_sha}", layout.plan.display());
            }
            sess.finish("range-fragment plan")?;
        }
        return Ok(());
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
    let mut group_records = if plan_record.is_some() {
        verify_groups(&journal, &layout, groups)?
    } else {
        Vec::new()
    };
    if let Some(d) = wires_digest.as_deref() {
        check_group_basis(&group_records, &plan_sha, d)?;
    }
    let need_plan = plan_record.is_none();
    let mut missing: Vec<u64> = if plan_record.is_some() {
        (0..groups).filter(|g| group_records[*g as usize].is_none()).collect()
    } else { Vec::new() };

    if need_plan || !wires_ok || !missing.is_empty() {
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
            write_journal(&layout, &journal)?;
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
            let mut fulls = Vec::new();
            for g in 0..groups {
                locals.push(file_info(&layout.local_wire(g))?);
                carries.push(file_info(&layout.carry(g))?);
                fulls.push(file_info(&layout.full_carry(g))?);
            }
            let ranges = file_info(&layout.ranges)?;
            let w = json!({"ranges": ranges, "local": locals, "carries": carries,
                           "full_carries": fulls, "basis_plan_sha256": plan_sha});
            journal["wires"] = w;
            journal["state"] = json!("wires");
            write_journal(&layout, &journal)?;
            wires_digest = Some(record_digest(journal.get("wires").unwrap_or(&Value::Null)));
            check_group_basis(&group_records, &plan_sha, wires_digest.as_deref().unwrap())?;
            missing = (0..groups)
                .filter(|g| group_records[*g as usize].is_none()).collect();
        }
        if !missing.is_empty() {
            let mut line = String::from("run");
            for g in &missing { line.push(' '); line.push_str(&g.to_string()); }
            sess.send(&line)?;
            sess.stage("run", "range-fragment run")?;
            sess.finish("range-fragment run")?;
        } else {
            sess.finish("range-fragment session")?;
        }
    }

    // RANGE FRAGMENTS / CHI / CONTEXT TAILS
    if !missing.is_empty() {
        for g in &missing {
            let rec = group_record(&layout, *g, &plan_sha, wires_digest.as_deref().unwrap_or(""))?;
            group_records[*g as usize] = Some(rec);
            let done = group_records.iter().filter(|x| x.is_some()).count();
            journal["groups"] = json!(&group_records);
            journal["state"] = json!(format!("groups {done}/{groups}"));
            write_journal(&layout, &journal)?;
            if !cfg.quiet {
                eprintln!("RANGE_FRAG_RANGE_RECORDED range={g} completed={done}/{groups}");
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
    journal["groups"] = json!(&group_records);
    write_journal(&layout, &journal)?;
    let group_set_digest = record_digest(journal.get("groups").unwrap_or(&Value::Null));

    // TRAILER
    if let Some(record) = journal.get("trailer") {
        verify_record(record, &layout.trailer, "trailer")?;
        if record.get("basis_groups_sha256").and_then(Value::as_str) != Some(group_set_digest.as_str()) {
            return Err(io_err("range-fragment resume refused: trailer belongs to different groups"));
        }
    } else {
        let mut cmd = Command::new(&xsa);
        cmd.arg("range-fold").arg(&layout.trailer);
        for g in 0..groups { cmd.arg(layout.tail(g)); }
        let (out, err) = layout.log("fold");
        run_logged(cmd, &out, &err, "range-fragment balanced trailer fold")?;
        let mut record = file_info(&layout.trailer)?;
        record["basis_groups_sha256"] = json!(group_set_digest);
        journal["trailer"] = record;
        journal["state"] = json!("trailer");
        write_journal(&layout, &journal)?;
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
        return Ok(());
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
    let bytes = fs::metadata(&tmp)?.len();
    let t_hash = Instant::now();
    let digest = sha256_file(&tmp)?;
    let hash_s = t_hash.elapsed().as_secs_f64();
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
    write_journal(&layout, &journal)?;
    if !cfg.quiet {
        println!("RANGE_FRAG_DONE index={} bytes={bytes} sha256={digest} ranges={groups} plan_sha256={plan_sha}",
                 layout.output.display());
    }
    Ok(())
}

pub fn internal_build_command(args: &[String]) -> io::Result<()> {
    internal_command(args)
}
