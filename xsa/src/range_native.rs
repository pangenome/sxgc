//! Private, journaled range-native executor.  This is the compiled production
//! orchestration for the no-row-spool prototype: the only row bytes are the
//! pipes between `range_native exec`, `xsa stream-context`, and `xsa_finish`.
//! No Python/interpreter is used at runtime.
//!
//! The mode lives in its own `range-native/` directory and journal so it can
//! never adopt or overwrite direct row-route artifacts.  It is private and
//! opt-in; it does not change `xsa build` defaults or any existing mode.

use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::fs::{self, File};
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::net::{UnixListener, UnixStream};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::time::Duration;
use std::sync::mpsc::{self, SyncSender};

const FORMAT: &str = "xsa-range-native-v1";
const PLAN_HEADER: usize = 8 + 14 * 8;
const JOB_DISK: usize = 19 * 8;
const GROUP_DISK: usize = 7 * 8;
const SEG_DISK: usize = 3 * 8;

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
    stage_concurrency: u64,
    expand_lanes: u64,
    expected_sha: Option<String>,
    expected_size: Option<u64>,
    allow_unpinned: bool,
    resume: bool,
    plan_only: bool,
}

#[derive(Clone, Debug)]
struct Group {
    first_row: u64,
    rows: u64,
    first_run: u64,
    runs: u64,
    intended_row: u64,
    fresh: bool,
}

struct Layout {
    base: PathBuf,
    state: PathBuf,
    logs: PathBuf,
    plan: PathBuf,
    bands: PathBuf,
    wires: PathBuf,
    carries: PathBuf,
    trailer: PathBuf,
    journal: PathBuf,
    output: PathBuf,
}

impl Layout {
    fn new(work: &Path, output: &Path) -> Self {
        let base = work.join("range-native");
        Self {
            state: base.join("state"),
            logs: base.join("logs"),
            plan: base.join("range-plan.bin"),
            bands: base.join("bands.json"),
            wires: base.join("wires"),
            carries: base.join("carries"),
            trailer: base.join("trailer"),
            journal: base.join("journal.json"),
            output: output.to_path_buf(),
            base,
        }
    }
    fn group_dir(&self, g: u64) -> PathBuf { self.base.join(format!("final-{g}")) }
    fn wire(&self, g: u64) -> PathBuf { self.wires.join(format!("summary.{g}")) }
    fn carry(&self, g: u64) -> PathBuf { self.carries.join(format!("carry.{g}")) }
}

fn io_err(msg: impl Into<String>) -> io::Error { io::Error::other(msg.into()) }


fn child_usage() -> (f64, u64, u64) {
    unsafe {
        let mut ru: libc::rusage = std::mem::zeroed();
        if libc::getrusage(libc::RUSAGE_CHILDREN, &mut ru) != 0 {
            return (0.0, 0, 0);
        }
        let cpu = ru.ru_utime.tv_sec as f64 + ru.ru_utime.tv_usec as f64 / 1e6
            + ru.ru_stime.tv_sec as f64 + ru.ru_stime.tv_usec as f64 / 1e6;
        (cpu, ru.ru_inblock as u64, ru.ru_oublock as u64)
    }
}

struct StageMark {
    started: std::time::Instant,
    cpu: f64,
    read: u64,
    write: u64,
}

impl StageMark {
    fn now() -> Self {
        let (cpu, read, write) = child_usage();
        Self { started: std::time::Instant::now(), cpu, read, write }
    }
    fn report(&self, label: &str) {
        let (cpu, read, write) = child_usage();
        let read_units = read.saturating_sub(self.read);
        let write_units = write.saturating_sub(self.write);
        eprintln!(
            "RANGE_NATIVE_STAGE {label} wall_s={:.6} child_cpu_s={:.6} child_read_512_units={} child_write_512_units={} child_read_bytes={} child_write_bytes={}",
            self.started.elapsed().as_secs_f64(),
            (cpu - self.cpu).max(0.0),
            read_units, write_units,
            read_units.saturating_mul(512), write_units.saturating_mul(512));
    }
}

fn usage() -> io::Error {
    io_err("usage: xsa range-native plan|run|resume --raw RAW --map MAP --columns DIR --work DIR \
 [--output INDEX] [--groups N] [--workers N] [--grant BYTES] [--cap BYTES] [--stage-concurrency N] [--expand-lanes N] \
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
    let (mode, rest) = args.split_first().ok_or_else(usage)?;
    if !matches!(mode.as_str(), "plan" | "run" | "resume") {
        return Err(usage());
    }
    let (mut raw, mut map, mut columns, mut work, mut output) =
        (None, None, None, None, None);
    let (mut groups, mut workers, mut grant, mut cap) = (64, 8, 1u64 << 30, 1u64 << 30);
    let mut stage_concurrency = 0u64;
    let mut expand_lanes = 16u64;
    let (mut expected_sha, mut expected_size, mut allow_unpinned) = (None, None, false);
    let mut i = 0;
    while i < rest.len() {
        let key = rest[i].as_str();
        if key == "--allow-unpinned" {
            allow_unpinned = true;
            i += 1;
            continue;
        }
        let value = rest.get(i + 1).ok_or_else(usage)?;
        match key {
            "--raw" => raw = Some(PathBuf::from(value)),
            "--map" => map = Some(PathBuf::from(value)),
            "--columns" => columns = Some(PathBuf::from(value)),
            "--work" => work = Some(PathBuf::from(value)),
            "--output" => output = Some(PathBuf::from(value)),
            "--groups" => groups = parse_u64(value)?,
            "--workers" => workers = parse_u64(value)?,
            "--grant" => grant = parse_u64(value)?,
            "--cap" => cap = parse_u64(value)?,
            "--stage-concurrency" => stage_concurrency = parse_u64(value)?,
            "--expand-lanes" => expand_lanes = parse_u64(value)?,
            "--expected-sha" => expected_sha = Some(value.clone()),
            "--expected-size" => expected_size = Some(parse_u64(value)?),
            _ => return Err(usage()),
        }
        i += 2;
    }
    let work = work.ok_or_else(usage)?;
    let output = output.unwrap_or_else(|| work.join("range-native/index"));
    let stage_concurrency = if stage_concurrency == 0 { groups } else { stage_concurrency };
    let cfg = Config {
        raw: raw.ok_or_else(usage)?,
        map: map.ok_or_else(usage)?,
        columns: columns.ok_or_else(usage)?,
        work,
        output,
        groups,
        workers,
        grant,
        cap,
        stage_concurrency,
        expand_lanes,
        expected_sha,
        expected_size,
        allow_unpinned,
        resume: mode == "resume",
        plan_only: mode == "plan",
    };
    if cfg.groups < 2 || cfg.workers == 0 || cfg.grant == 0 || cfg.cap == 0 || cfg.expand_lanes == 0 {
        return Err(io_err("range-native groups/workers/grant/cap/expand-lanes out of range"));
    }
    if !cfg.allow_unpinned && (!cfg.plan_only || cfg.resume)
        && (cfg.expected_sha.is_none() || cfg.expected_size.is_none())
    {
        return Err(io_err("range-native run/resume requires --expected-sha and --expected-size (or explicit --allow-unpinned)"));
    }
    if let Some(sha) = &cfg.expected_sha {
        if sha.len() != 64 || !sha.bytes().all(|b| b.is_ascii_hexdigit()) {
            return Err(io_err("range-native expected SHA-256 must be 64 hex digits"));
        }
    }
    Ok(cfg)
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

fn verify_record(record: &Value, expected: &Path, label: &str) -> io::Result<()> {
    let stored = record.get("path").and_then(Value::as_str)
        .ok_or_else(|| io_err(format!("range-native journal {label}: missing path")))?;
    if Path::new(stored) != expected {
        return Err(io_err(format!("range-native resume refused: {label} path {stored} != {}", expected.display())));
    }
    let bytes = record.get("bytes").and_then(Value::as_u64)
        .ok_or_else(|| io_err(format!("range-native journal {label}: missing byte count")))?;
    let sha = record.get("sha256").and_then(Value::as_str)
        .ok_or_else(|| io_err(format!("range-native journal {label}: missing SHA-256")))?;
    let md = fs::metadata(expected).map_err(|e|
        io_err(format!("range-native resume refused: {label} {}: {e}", expected.display())))?;
    if !md.is_file() || md.len() != bytes {
        return Err(io_err(format!(
            "range-native resume refused: {label} {} truncated/size changed (journal {bytes}, disk {})",
            expected.display(), md.len())));
    }
    let actual = sha256_file(expected)?;
    if actual != sha {
        return Err(io_err(format!(
            "range-native resume refused: {label} {} SHA-256 changed (journal {sha}, disk {actual})",
            expected.display())));
    }
    Ok(())
}

fn write_atomic(path: &Path, bytes: &[u8]) -> io::Result<()> {
    if let Some(parent) = path.parent() { fs::create_dir_all(parent)?; }
    let tmp = path.with_extension("tmp-range-native");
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

fn artifact_map(paths: &[PathBuf]) -> io::Result<Value> {
    let mut out = Vec::new();
    for p in paths { out.push(file_info(p)?); }
    Ok(Value::Array(out))
}

fn verify_artifact_array(value: Option<&Value>, expected: &[PathBuf], label: &str) -> io::Result<bool> {
    let Some(value) = value else { return Ok(false); };
    let arr = value.as_array().ok_or_else(|| io_err(format!("range-native journal {label}: expected array")))?;
    if arr.len() != expected.len() {
        return Err(io_err(format!("range-native resume refused: {label} count {} != {}", arr.len(), expected.len())));
    }
    for (record, path) in arr.iter().zip(expected) {
        verify_record(record, path, label)?;
    }
    Ok(true)
}

fn record_digest(value: &Value) -> String {
    let bytes = serde_json::to_vec(value).unwrap_or_default();
    format!("{:x}", Sha256::digest(&bytes))
}

fn u64_at(data: &[u8], off: usize) -> io::Result<u64> {
    let bytes = data.get(off..off + 8).ok_or_else(|| io_err("range-native plan truncated"))?;
    Ok(u64::from_le_bytes(bytes.try_into().unwrap()))
}

fn read_plan(path: &Path, raw_bytes: u64) -> io::Result<(u64, u64, Vec<Group>)> {
    let data = fs::read(path).map_err(|e| io_err(format!("{}: {e}", path.display())))?;
    if data.len() < PLAN_HEADER || &data[..8] != b"XSRNGN01" {
        return Err(io_err(format!("{}: range-native plan magic/header", path.display())));
    }
    let version = u64_at(&data, 8)?;
    let n = u64_at(&data, 16)?;
    let jobs = u64_at(&data, 24)?;
    let groups = u64_at(&data, 32)?;
    let segments = u64_at(&data, 40)?;
    let expected = PLAN_HEADER as u128 + jobs as u128 * JOB_DISK as u128
        + groups as u128 * GROUP_DISK as u128 + segments as u128 * SEG_DISK as u128;
    if version != 1 || n != raw_bytes || groups < 2 || expected != data.len() as u128 {
        return Err(io_err(format!(
            "{}: range-native plan identity/extent (version={version} n={n} jobs={jobs} groups={groups} segments={segments} bytes={})",
            path.display(), data.len())));
    }
    let off = PLAN_HEADER + jobs as usize * JOB_DISK;
    let mut out = Vec::with_capacity(groups as usize);
    for g in 0..groups as usize {
        let at = off + g * GROUP_DISK;
        out.push(Group {
            first_row: u64_at(&data, at)?,
            rows: u64_at(&data, at + 8)?,
            first_run: u64_at(&data, at + 16)?,
            runs: u64_at(&data, at + 24)?,
            intended_row: u64_at(&data, at + 32)?,
            fresh: u64_at(&data, at + 48)? != 0,
        });
    }
    Ok((n, jobs, out))
}

fn input_identity(cfg: &Config) -> io::Result<Value> {
    let raw = file_info(&cfg.raw)?;
    let seps = file_info(&cfg.map.join("seps.bin"))?;
    let mut columns = serde_json::Map::new();
    for name in ["parse.u64", "typemeta", "vocab", "inverse", "histogram"] {
        columns.insert(name.into(), file_info(&cfg.columns.join(name))?);
    }
    Ok(json!({
        "raw": raw,
        "map_seps": seps,
        "columns": columns,
        "workers": cfg.workers,
        "grant": cfg.grant,
        "cap": cfg.cap,
        "groups": cfg.groups,
    }))
}

fn make_command(program: &Path) -> Command { Command::new(program) }

fn log_paths(layout: &Layout, stem: &str) -> (PathBuf, PathBuf) {
    (layout.logs.join(format!("{stem}.stdout")), layout.logs.join(format!("{stem}.stderr")))
}

fn spawn_logged(mut cmd: Command, stdout: &Path, stderr: &Path) -> io::Result<Child> {
    if let Some(parent) = stdout.parent() { fs::create_dir_all(parent)?; }
    let out = File::create(stdout).map_err(|e| io_err(format!("{}: {e}", stdout.display())))?;
    let err = File::create(stderr).map_err(|e| io_err(format!("{}: {e}", stderr.display())))?;
    cmd.stdout(Stdio::from(out)).stderr(Stdio::from(err));
    cmd.spawn().map_err(|e| io_err(format!("spawn {}: {e}", cmd.get_program().to_string_lossy())))
}

/// Bounded fold tail list: one tail path per line in group order, with magic and
/// count, so the fold command takes one bounded path instead of every tail.
fn write_fold_tail_list(dir: &Path, tails: &[PathBuf]) -> io::Result<tempfile::NamedTempFile> {
    let mut f = tempfile::NamedTempFile::new_in(dir)
        .map_err(|e| io_err(format!("fold tail list in {}: {e}", dir.display())))?;
    f.write_all(b"XSAFOLDLIST1\n")?;
    f.write_all(format!("{}\n", tails.len()).as_bytes())?;
    for tail in tails {
        let bytes = tail.as_os_str().as_bytes();
        if bytes.contains(&b'\n') {
            return Err(io_err(format!("fold tail path contains newline: {}", tail.display())));
        }
        f.write_all(bytes)?;
        f.write_all(b"\n")?;
    }
    f.as_file().sync_all()?;
    Ok(f)
}

fn run_logged(cmd: Command, stdout: &Path, stderr: &Path, what: &str) -> io::Result<()> {
    let status = spawn_logged(cmd, stdout, stderr)?.wait()?;
    if !status.success() {
        let tail = fs::read_to_string(stderr).unwrap_or_default();
        let tail = tail.lines().rev().take(8).collect::<Vec<_>>().into_iter().rev().collect::<Vec<_>>().join("\n");
        return Err(io_err(format!("range-native {what} failed ({status}): {tail}")));
    }
    Ok(())
}

fn helper_plancheck(helper: &Path, cfg: &Config, layout: &Layout) -> io::Result<()> {
    let mut cmd = make_command(helper);
    cmd.arg("plancheck").arg(&cfg.raw).arg(&cfg.columns)
        .arg(cfg.workers.to_string()).arg(cfg.grant.to_string()).arg(cfg.cap.to_string())
        .arg(&layout.plan);
    let (out, err) = log_paths(layout, "plancheck");
    run_logged(cmd, &out, &err, "plan validation")
}

fn helper_wirecheck(helper: &Path, _cfg: &Config, layout: &Layout, g: u64) -> io::Result<()> {
    let mut cmd = make_command(helper);
    cmd.arg("wirecheck").arg(&layout.plan).arg(g.to_string()).arg(layout.wire(g));
    let (out, err) = log_paths(layout, &format!("wirecheck-{g}"));
    run_logged(cmd, &out, &err, &format!("Wire {g} validation"))
}

fn build_wires_digest(dir: &Path, groups: u64) -> io::Result<String> {
    let mut h = Sha256::new();
    for g in 0..groups {
        let path = dir.join(format!("summary.{g}"));
        h.update(fs::read(&path).map_err(|e| io_err(format!("{}: {e}", path.display())))?);
    }
    Ok(format!("{:x}", h.finalize()))
}

fn groups_digest(records: &Value) -> String { record_digest(records) }

fn write_bands(layout: &Layout, groups: &[Group], n: u64) -> io::Result<()> {
    // xsa_finish's intentionally tiny manifest reader is order-sensitive:
    // first_row, rows, first_run, fresh must appear in that order within each
    // group.  serde_json::Map sorts keys, so write this flat manifest in the
    // canonical order explicitly rather than going through a JSON map.
    let mut text = format!(
        "{{\"rows\":{},\"runs\":null,\"m1_block_runs\":1024,\"sinks\":{},\"bands\":{},\"moved_cuts\":null,\"max_rows_moved\":null,\"groups\":[",
        n + 1, groups.len(), groups.len());
    for (g, group) in groups.iter().enumerate() {
        let mut f = File::open(layout.wire(g as u64))?;
        let mut header = [0u8; 88];
        f.read_exact(&mut header)?;
        let first_byte = u64::from_le_bytes(header[80..88].try_into().unwrap());
        if g > 0 { text.push(','); }
        text.push_str(&format!(
            "{{\"first_row\":{},\"rows\":{},\"first_run\":{},\"runs\":{},\"intended_row\":{},\"first_byte\":{},\"fresh\":{}}}",
            group.first_row, group.rows, group.first_run, group.runs,
            group.intended_row, first_byte, group.fresh));
    }
    text.push_str("]}\n");
    write_atomic(&layout.bands, text.as_bytes())
}

static CHILD_PIDS: Mutex<Vec<u32>> = Mutex::new(Vec::new());

fn spawn_tracked(cmd: &mut Command) -> io::Result<Child> {
    let child = cmd.spawn()?;
    CHILD_PIDS.lock().unwrap().push(child.id());
    Ok(child)
}

fn wait_tracked(child: &mut Child) -> io::Result<std::process::ExitStatus> {
    let pid = child.id();
    let status = child.wait();
    CHILD_PIDS.lock().unwrap().retain(|p| *p != pid);
    status
}

fn kill_tracked_children() {
    let pids = CHILD_PIDS.lock().unwrap().clone();
    for pid in pids {
        unsafe { libc::kill(pid as i32, libc::SIGKILL); }
    }
}

struct GroupWorker {
    g: u64,
    sender: Option<SyncSender<Vec<u8>>>,
    input: Option<std::thread::JoinHandle<io::Result<()>>>,
    output: Option<std::thread::JoinHandle<io::Result<()>>>,
    pids: Vec<u32>,
}

impl GroupWorker {
    fn finish(mut self) -> io::Result<()> {
        self.sender.take();
        let input = self.input.take().expect("input thread").join()
            .map_err(|_| io_err(format!("group {} input thread panicked", self.g)))?;
        let output = self.output.take().expect("output thread").join()
            .map_err(|_| io_err(format!("group {} output thread panicked", self.g)))?;
        input?;
        output
    }

    fn abort(mut self) {
        self.sender.take();
        for pid in &self.pids {
            unsafe { libc::kill(*pid as i32, libc::SIGKILL); }
        }
        if let Some(input) = self.input.take() { let _ = input.join(); }
        if let Some(output) = self.output.take() { let _ = output.join(); }
    }
}

fn copy_exact<R: Read, W: Write>(reader: &mut R, mut writer: Option<&mut W>, mut bytes: u64) -> io::Result<()> {
    let mut buf = vec![0u8; 1 << 20];
    while bytes > 0 {
        let want = (bytes.min(buf.len() as u64)) as usize;
        reader.read_exact(&mut buf[..want]).map_err(|e| io_err(format!("row stream: {e}")))?;
        if let Some(writer) = writer.as_deref_mut() {
            writer.write_all(&buf[..want]).map_err(|e| io_err(format!("row consumer: {e}")))?;
        }
        bytes -= want as u64;
    }
    Ok(())
}

#[allow(clippy::too_many_arguments)]
fn spawn_group_worker(
    xsa: &Path,
    xsa_finish: &Path,
    cfg: &Config,
    layout: &Layout,
    groups: &[Group],
    g: u64,
) -> io::Result<GroupWorker> {
    let gp = &groups[g as usize];
    let wd = layout.group_dir(g);
    if wd.exists() { fs::remove_dir_all(&wd)?; }
    fs::create_dir_all(wd.join("scratch"))?;
    let group_path = wd.join("group");
    let carry_path = wd.join("carry");
    let chi_path = wd.join("chi");
    let tail_path = wd.join("tail");
    let mut ctx = make_command(xsa);
    ctx.arg("stream-context").arg(&cfg.raw).arg(&cfg.map)
        .env("XSA_CTX_ROWS", format!("{}:{}", gp.first_row, gp.first_row + gp.rows))
        .env("XSA_M20_LOOKUPS", "direct")
        .env_remove("XSA_PFP_ROW_FUNNEL")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped());
    let ctx_stderr = File::create(wd.join("context.stderr"))?;
    ctx.stderr(Stdio::from(ctx_stderr));
    let mut ctx = spawn_tracked(&mut ctx).map_err(|e| io_err(format!("group {g} context: {e}")))?;
    let ctx_pid = ctx.id();
    let mut ctx_stdin = ctx.stdin.take().ok_or_else(|| io_err("context stdin"))?;
    let mut ctx_out = ctx.stdout.take().ok_or_else(|| io_err("context stdout"))?;

    let mut writer = make_command(xsa_finish);
    writer.arg("--from-rows").arg(cfg.columns.join("histogram"))
        .arg(wd.join("scratch")).arg(&group_path)
        .arg("--rows").arg(format!("{}:{}", gp.first_row, gp.first_row + gp.rows))
        .arg("--carry-out").arg(&carry_path)
        .arg("--chi-fragment").arg(&chi_path);
    if g > 0 { writer.arg("--carry-in").arg(layout.carry(g)); }
    if g + 1 < groups.len() as u64 { writer.arg("--end-boundary").arg("fresh"); }
    writer.stdin(Stdio::piped());
    let writer_stdout = File::create(wd.join("writer.stdout"))?;
    let writer_stderr = File::create(wd.join("writer.stderr"))?;
    writer.stdout(Stdio::from(writer_stdout)).stderr(Stdio::from(writer_stderr));
    let mut writer = spawn_tracked(&mut writer).map_err(|e| io_err(format!("group {g} writer: {e}")))?;
    let writer_pid = writer.id();
    let mut writer_in = writer.stdin.take().ok_or_else(|| io_err("writer stdin"))?;

    let (tx, rx) = mpsc::sync_channel::<Vec<u8>>(1);
    let input = std::thread::spawn(move || -> io::Result<()> {
        for chunk in rx {
            ctx_stdin.write_all(&chunk).map_err(|e| io_err(format!("group {g} context input: {e}")))?;
        }
        drop(ctx_stdin);
        Ok(())
    });
    let rows = gp.rows;
    let output = std::thread::spawn(move || -> io::Result<()> {
        let io_result = (|| -> io::Result<()> {
            copy_exact(&mut ctx_out, Some(&mut writer_in), rows.saturating_mul(12))?;
            drop(writer_in);
            let mut tail = Vec::new();
            ctx_out.read_to_end(&mut tail).map_err(|e| io_err(format!("group {g} context tail: {e}")))?;
            fs::write(&tail_path, &tail)?;
            Ok(())
        })();
        let ctx_status = wait_tracked(&mut ctx)?;
        let writer_status = wait_tracked(&mut writer)?;
        if let Err(e) = io_result { return Err(e); }
        if !ctx_status.success() || !writer_status.success() {
            let read = |name: &str| fs::read_to_string(wd.join(name)).unwrap_or_default();
            return Err(io_err(format!(
                "group {g} failed: context={ctx_status} writer={writer_status}\ncontext: {}\nwriter: {}",
                read("context.stderr").lines().rev().take(4).collect::<Vec<_>>().join(" | "),
                read("writer.stderr").lines().rev().take(4).collect::<Vec<_>>().join(" | "))));
        }
        Ok(())
    });
    Ok(GroupWorker { g, sender: Some(tx), input: Some(input), output: Some(output),
                     pids: vec![ctx_pid, writer_pid] })
}

struct MuxChunk {
    group: u64,
    seq: u64,
    job_bytes: u64,
    offset: u64,
    bytes: u64,
}

fn read_mux_chunk<R: Read>(reader: &mut R) -> io::Result<(MuxChunk, Vec<u8>)> {
    let mut header = [0u8; 40];
    reader.read_exact(&mut header).map_err(|e| io_err(format!("exec-mux frame header: {e}")))?;
    let group = u64::from_le_bytes(header[0..8].try_into().unwrap());
    let seq = u64::from_le_bytes(header[8..16].try_into().unwrap());
    let job_bytes = u64::from_le_bytes(header[16..24].try_into().unwrap());
    let offset = u64::from_le_bytes(header[24..32].try_into().unwrap());
    let bytes = u64::from_le_bytes(header[32..40].try_into().unwrap());
    if job_bytes % 12 != 0 || offset % 12 != 0 || bytes % 12 != 0 || bytes > (16 << 20)
        || offset.saturating_add(bytes) > job_bytes
    {
        return Err(io_err(format!("exec-mux bad chunk group={group} seq={seq} job_bytes={job_bytes} offset={offset} bytes={bytes}")));
    }
    let mut payload = vec![0u8; bytes as usize];
    reader.read_exact(&mut payload).map_err(|e| io_err(format!("exec-mux chunk payload: {e}")))?;
    Ok((MuxChunk { group, seq, job_bytes, offset, bytes }, payload))
}

struct PendingJob {
    bytes: u64,
    data: Vec<u8>,
    received: u64,
}

struct SlotPool {
    limit: usize,
    used: Mutex<usize>,
    ready: Condvar,
}

struct SlotPermit {
    pool: Arc<SlotPool>,
}

impl Drop for SlotPermit {
    fn drop(&mut self) {
        let mut used = self.pool.used.lock().unwrap();
        *used = used.saturating_sub(1);
        self.pool.ready.notify_one();
    }
}

fn acquire_slot(pool: &Arc<SlotPool>, abort: &AtomicBool) -> Option<SlotPermit> {
    let mut used = pool.used.lock().unwrap();
    while *used >= pool.limit {
        if abort.load(Ordering::SeqCst) { return None; }
        let waited = pool.ready.wait_timeout(used, Duration::from_millis(50)).unwrap();
        used = waited.0;
    }
    if abort.load(Ordering::SeqCst) { return None; }
    *used += 1;
    Some(SlotPermit { pool: pool.clone() })
}

#[allow(clippy::too_many_arguments)]
fn run_exec_stream(
    helper: &Path,
    xsa: &Path,
    xsa_finish: &Path,
    cfg: &Config,
    layout: &Layout,
    groups: &[Group],
    missing: &[u64],
    plan_sha: &str,
    wires_digest: &str,
    concurrency: usize,
) -> io::Result<Vec<(u64, Value)>> {
    let socket_dir = layout.state.join("mux-sockets");
    if socket_dir.exists() { fs::remove_dir_all(&socket_dir)?; }
    fs::create_dir_all(&socket_dir)?;
    let mut listeners = Vec::new();
    for g in 0..groups.len() {
        let path = socket_dir.join(g.to_string());
        let listener = UnixListener::bind(&path)
            .map_err(|e| io_err(format!("bind {}: {e}", path.display())))?;
        listener.set_nonblocking(true)?;
        listeners.push(Some(listener));
    }
    let control_path = socket_dir.join("control");
    let control_listener = UnixListener::bind(&control_path)
        .map_err(|e| io_err(format!("bind {}: {e}", control_path.display())))?;
    control_listener.set_nonblocking(true)?;

    let mut gen = make_command(helper);
    gen.arg("exec-mux").arg(&cfg.raw).arg(&cfg.columns)
        .arg(cfg.workers.to_string()).arg(cfg.grant.to_string()).arg(cfg.cap.to_string())
        .arg(&layout.plan).arg(concurrency.to_string()).arg(&socket_dir)
        .env("RANGE_NATIVE_EXPAND_LANES", cfg.expand_lanes.to_string())
        .env("RANGE_NATIVE_POSTINGS", layout.state.join("postings.exec-mux"))
        .env_remove("XSA_PFP_ROW_FUNNEL")
        .stdout(Stdio::null());
    let exec_stderr = File::create(layout.logs.join("exec-mux.stderr"))?;
    gen.stderr(Stdio::from(exec_stderr));
    let mut gen = spawn_tracked(&mut gen).map_err(|e| io_err(format!("exec-mux: {e}")))?;
    let helper_pid = gen.id();
    let (helper_tx, helper_rx) = mpsc::channel();
    std::thread::spawn(move || {
        let status = wait_tracked(&mut gen);
        let _ = helper_tx.send(status);
    });

    let abort = Arc::new(AtomicBool::new(false));
    let control = {
        let mut control = None;
        let started = std::time::Instant::now();
        loop {
            if let Ok(status) = helper_rx.try_recv() {
                return Err(match status {
                    Ok(status) => io_err(format!("exec-mux exited before control connection: {status}")),
                    Err(e) => io_err(format!("exec-mux wait failed: {e}")),
                });
            }
            match control_listener.accept() {
                Ok((stream, _)) => { control = Some(stream); break; }
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => {
                    if started.elapsed() > Duration::from_secs(30) {
                        kill_tracked_children();
                        return Err(io_err("exec-mux control connection timed out"));
                    }
                    std::thread::sleep(Duration::from_millis(10));
                }
                Err(e) => return Err(io_err(format!("accept control socket: {e}"))),
            }
        }
        Arc::new(Mutex::new(Some(control.unwrap())))
    };
    let pool = Arc::new(SlotPool { limit: concurrency.max(1), used: Mutex::new(0), ready: Condvar::new() });
    let (done_tx, done_rx) = mpsc::channel::<(u64, io::Result<Option<Value>>)>();

    for g in 0..groups.len() as u64 {
        let listener = listeners[g as usize].take().unwrap();
        let (xsa, xsa_finish, cfg, layout, groups) =
            (xsa.to_path_buf(), xsa_finish.to_path_buf(), cfg.clone(), Layout::new(&cfg.work, &cfg.output), groups.to_vec());
        let pool = pool.clone();
        let control = control.clone();
        let abort = abort.clone();
        let done = done_tx.clone();
        let plan_sha = plan_sha.to_string();
        let wires_digest = wires_digest.to_string();
        let needed = missing.binary_search(&g).is_ok();
        std::thread::spawn(move || {
            let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| -> io::Result<Option<Value>> {
                if !needed {
                    // Validated groups are not executed: no context, no
                    // helper token, and no artifact rewrite.
                    return Ok(None);
                }
                let Some(_permit) = acquire_slot(&pool, &abort) else { return Ok(None); };
                if abort.load(Ordering::SeqCst) { return Ok(None); }
                {
                    let mut control = control.lock().unwrap();
                    let stream = control.as_mut().ok_or_else(|| io_err("control socket closed"))?;
                    stream.write_all(&g.to_le_bytes())?;
                }
                // A group only opens its data socket after it has a slot and
                // has told the helper it exists.  Poll so an aborted helper or
                // a dead producer cannot leave this thread in accept forever.
                let mut stream = loop {
                    if abort.load(Ordering::SeqCst) { return Ok(None); }
                    match listener.accept() {
                        Ok((stream, _)) => break stream,
                        Err(e) if e.kind() == io::ErrorKind::WouldBlock => {
                            std::thread::sleep(Duration::from_millis(10));
                        }
                        Err(e) => return Err(io_err(format!("group {g} socket accept: {e}"))),
                    }
                };
                stream.set_nonblocking(false)?;
                let mut worker = spawn_group_worker(&xsa, &xsa_finish, &cfg, &layout, &groups, g)?;
                let sender = worker.sender.take().ok_or_else(|| io_err("group sender"))?;
                let frame_result = (|| -> io::Result<()> {
                    let expected = groups[g as usize].rows.saturating_mul(12);
                    let mut received = 0u64;
                    let mut next_seq = 0u64;
                    let mut pending: BTreeMap<u64, PendingJob> = BTreeMap::new();
                    // C++ keeps one job per group in flight, so sequence order
                    // is already exact.  Usually `pending` therefore holds only
                    // the job currently being delivered, not later jobs.
                    while received < expected {
                        let (chunk, payload) = read_mux_chunk(&mut stream)?;
                        if chunk.group != g {
                            return Err(io_err(format!("exec-mux chunk for group {} arrived on group {g}", chunk.group)));
                        }
                        let entry = pending.entry(chunk.seq).or_insert_with(|| PendingJob {
                            bytes: chunk.job_bytes,
                            data: vec![0u8; chunk.job_bytes as usize],
                            received: 0,
                        });
                        if entry.bytes != chunk.job_bytes {
                            return Err(io_err(format!("exec-mux chunk job size changed for group {g} seq {}", chunk.seq)));
                        }
                        let end = chunk.offset.saturating_add(chunk.bytes);
                        if end > entry.bytes || entry.received.saturating_add(chunk.bytes) > entry.bytes {
                            return Err(io_err(format!("exec-mux chunk overflow for group {g} seq {}", chunk.seq)));
                        }
                        entry.data[chunk.offset as usize..end as usize].copy_from_slice(&payload);
                        entry.received += chunk.bytes;
                        while let Some(done) = pending.get(&next_seq) {
                            if done.received != done.bytes { break; }
                            let done = pending.remove(&next_seq).unwrap();
                            sender.send(done.data).map_err(|e| io_err(format!("group {g} context channel: {e}")))?;
                            received = received.saturating_add(done.bytes);
                            next_seq += 1;
                        }
                    }
                    Ok(())
                })();
                drop(sender);
                if let Err(e) = frame_result {
                    worker.abort();
                    return Err(e);
                }
                worker.finish()?;
                let wd = layout.group_dir(g);
                let paths = [wd.join("group"), wd.join("carry"), wd.join("chi"), wd.join("tail")];
                Ok(Some(json!({
                    "basis_plan_sha256": plan_sha,
                    "basis_wires_sha256": wires_digest,
                    "artifacts": artifact_map(&paths)?,
                })))
            }));
            let result = match result {
                Ok(value) => value,
                Err(_) => Err(io_err(format!("group {g} worker panicked"))),
            };
            let _ = done.send((g, result));
        });
    }
    drop(done_tx);
    let mut records = Vec::new();
    let mut first_error = None;
    let mut helper_status = None;
    let mut aborted = false;
    let mut last_progress = std::time::Instant::now();
    loop {
        match done_rx.recv_timeout(Duration::from_millis(100)) {
            Ok((g, result)) => {
                last_progress = std::time::Instant::now();
                match result {
                    Ok(Some(record)) => {
                        records.push((g, record));
                        eprintln!("RANGE_NATIVE_GROUP_DONE group={g} completed_slots={}/{}",
                                  records.len(), missing.len());
                    }
                    Ok(None) => {}
                    Err(e) => {
                        eprintln!("RANGE_NATIVE_GROUP_ERROR group={g}: {e}");
                        if first_error.is_none() { first_error = Some(e); }
                        aborted = true;
                        abort.store(true, Ordering::SeqCst);
                        kill_tracked_children();
                    }
                }
            }
            Err(mpsc::RecvTimeoutError::Timeout) => {}
            Err(mpsc::RecvTimeoutError::Disconnected) => break,
        }
        if let Ok(status) = helper_rx.try_recv() {
            if !status.as_ref().is_ok_and(|s| s.success()) {
                eprintln!("RANGE_NATIVE_HELPER_STOP status={status:?}");
                aborted = true;
                abort.store(true, Ordering::SeqCst);
                kill_tracked_children();
            }
            helper_status = Some(status);
        }
        if aborted && last_progress.elapsed() > Duration::from_secs(20) {
            if first_error.is_none() {
                first_error = Some(io_err("exec-mux cancellation did not reap all group workers"));
            }
            kill_tracked_children();
            break;
        }
    }
    abort.store(true, Ordering::SeqCst);
    drop(control);
    if aborted { kill_tracked_children(); }
    let status = match helper_status {
        Some(status) => status,
        None => match helper_rx.recv_timeout(Duration::from_secs(10)) {
            Ok(status) => status,
            Err(_) => {
                unsafe { libc::kill(helper_pid as i32, libc::SIGKILL); }
                kill_tracked_children();
                Err(io_err("exec-mux did not exit after group workers stopped"))
            }
        },
    }?;
    let _ = fs::remove_dir_all(&socket_dir);
    if let Some(e) = first_error { return Err(e); }
    if !status.success() {
        let tail = fs::read_to_string(layout.logs.join("exec-mux.stderr")).unwrap_or_default();
        return Err(io_err(format!("exec-mux failed ({status}): {}",
            tail.lines().rev().take(6).collect::<Vec<_>>().join(" | "))));
    }
    records.sort_by_key(|(g, _)| *g);
    Ok(records)
}

fn validate_or_initialize_journal(cfg: &Config, layout: &Layout) -> io::Result<Value> {
    let identity = input_identity(cfg)?;
    if cfg.resume {
        let bytes = fs::read(&layout.journal).map_err(|e|
            io_err(format!("range-native resume refused: {}: {e}", layout.journal.display())))?;
        let journal: Value = serde_json::from_slice(&bytes).map_err(|e|
            io_err(format!("range-native resume refused: {}: corrupt journal: {e}", layout.journal.display())))?;
        if journal.get("format").and_then(Value::as_str) != Some(FORMAT) {
            return Err(io_err("range-native resume refused: journal format"));
        }
        if journal.get("identity") != Some(&identity) {
            return Err(io_err("range-native resume refused: raw/map/columns/geometry identity changed"));
        }
        return Ok(journal);
    }
    if layout.base.exists() {
        let mut entries = fs::read_dir(&layout.base)?;
        if entries.next().is_some() {
            return Err(io_err(format!(
                "range-native fresh mode refuses non-empty {}; use resume or a fresh work directory",
                layout.base.display())));
        }
    }
    fs::create_dir_all(&layout.state)?;
    fs::create_dir_all(&layout.logs)?;
    fs::create_dir_all(&layout.wires)?;
    fs::create_dir_all(&layout.carries)?;
    Ok(json!({"format": FORMAT, "identity": identity, "state": "initialized"}))
}

pub fn command(args: &[String]) -> io::Result<()> {
    let cfg = parse_args(args)?;
    let bundle = crate::bundle::resolve().map_err(io_err)?;
    let helper = bundle.join("range_native");
    let xsa_finish = bundle.join("xsa_finish");
    let xsa = std::env::current_exe().map_err(|e| io_err(format!("current xsa: {e}")))?;
    if !helper.is_file() || !xsa_finish.is_file() {
        return Err(io_err(format!("range-native bundle missing helper: {} / {}", helper.display(), xsa_finish.display())));
    }
    if !cfg.raw.is_file() || !cfg.map.join("seps.bin").is_file() {
        return Err(io_err("range-native raw or map/seps.bin missing"));
    }
    for name in ["parse.u64", "typemeta", "vocab", "inverse", "histogram"] {
        if !cfg.columns.join(name).is_file() {
            return Err(io_err(format!("range-native column {}: missing", cfg.columns.join(name).display())));
        }
    }
    let layout = Layout::new(&cfg.work, &cfg.output);
    let mut journal = validate_or_initialize_journal(&cfg, &layout)?;
    let mut stage = StageMark::now();
    fs::create_dir_all(&layout.state)?;
    fs::create_dir_all(&layout.logs)?;
    fs::create_dir_all(&layout.wires)?;
    fs::create_dir_all(&layout.carries)?;

    // PLAN: absent on a fresh run, journaled and fully validated before any
    // Wires/groups can be adopted.  A plan is never silently replaced.
    let plan_record = if cfg.resume {
        let record = journal.get("plan").cloned().ok_or_else(||
            io_err("range-native resume refused: range-plan.bin is not journaled"))?;
        verify_record(&record, &layout.plan, "range-plan.bin")?;
        Some(record)
    } else {
        let mut cmd = make_command(&helper);
        cmd.arg("plan").arg(&cfg.raw).arg(&cfg.columns)
            .arg(cfg.workers.to_string()).arg(cfg.grant.to_string()).arg(cfg.cap.to_string())
            .arg(&layout.plan).arg(cfg.groups.to_string())
            .env("RANGE_NATIVE_EXPAND_LANES", cfg.expand_lanes.to_string())
            .env("RANGE_NATIVE_POSTINGS", layout.state.join("postings.plan"))
            .env_remove("XSA_PFP_ROW_FUNNEL");
        let (out, err) = log_paths(&layout, "plan");
        run_logged(cmd, &out, &err, "plan")?;
        let _ = fs::remove_file(layout.state.join("postings.plan"));
        let _ = fs::remove_file(layout.state.join("postings.plan.tmp"));
        Some(file_info(&layout.plan)?)
    };
    let (n, jobs, groups) = read_plan(&layout.plan, cfg.raw.metadata()?.len())?;
    if groups.len() as u64 != cfg.groups {
        return Err(io_err(format!("range-native plan has {} groups, requested {}", groups.len(), cfg.groups)));
    }
    let group_paths: Vec<PathBuf> = (0..groups.len() as u64).map(|g| layout.wire(g)).collect();
    if !cfg.resume {
        helper_plancheck(&helper, &cfg, &layout)?;
        journal["plan"] = plan_record.clone().unwrap();
        journal["state"] = json!("planned");
        write_journal(&layout, &journal)?;
    } else {
        helper_plancheck(&helper, &cfg, &layout)?;
    }
    stage.report("plan");
    if cfg.plan_only {
        println!("RANGE_NATIVE_PLAN_READY path={} jobs={jobs} groups={} bytes={}",
                 layout.plan.display(), groups.len(), fs::metadata(&layout.plan)?.len());
        return Ok(());
    }
    stage = StageMark::now();

    // Wires: if journaled, every Wires file must still be present and exact.
    // A fresh Wires scan builds the Route/Planner once and makes one ordered
    // pass over the global row stream; it never re-expands boundary jobs.
    let wires_were_recorded = verify_artifact_array(journal.get("wires"), &group_paths, "Wires")?;
    let plan_sha = plan_record.as_ref().unwrap().get("sha256").and_then(Value::as_str).unwrap().to_string();
    if wires_were_recorded {
        let recorded_plan = journal.get("wires_plan_sha256").and_then(Value::as_str).unwrap_or("");
        if recorded_plan != plan_sha {
            return Err(io_err("range-native resume refused: Wires belong to a different plan"));
        }
        for g in 0..groups.len() as u64 { helper_wirecheck(&helper, &cfg, &layout, g)?; }
        eprintln!("RANGE_NATIVE_ADOPT Wires groups={} bytes={}", groups.len(),
                  group_paths.iter().map(|p| fs::metadata(p).map(|m| m.len()).unwrap_or(0)).sum::<u64>());
    } else {
        if cfg.resume { eprintln!("RANGE_NATIVE_REBUILD Wires (no validated journal record)"); }
        let scans_dir = layout.state.join("wire-scans");
        if scans_dir.exists() { fs::remove_dir_all(&scans_dir)?; }
        fs::create_dir_all(&scans_dir)?;
        let scan_glob = scans_dir.join("scan.%d");
        let mut cmd = make_command(&helper);
        cmd.arg("wire-all").arg(&cfg.raw).arg(&cfg.columns)
            .arg(cfg.workers.to_string()).arg(cfg.grant.to_string()).arg(cfg.cap.to_string())
            .arg(&layout.plan).arg(&scan_glob)
            .env("RANGE_NATIVE_EXPAND_LANES", cfg.expand_lanes.to_string())
            .env("RANGE_NATIVE_POSTINGS", layout.state.join("postings.wire-all"))
            .env_remove("XSA_PFP_ROW_FUNNEL");
        let (out, err) = log_paths(&layout, "wire-all");
        eprintln!("RANGE_NATIVE_WIRES_START groups={} shared_route_builds=1 expansion_lanes={}", groups.len(), cfg.expand_lanes);
        run_logged(cmd, &out, &err, "shared Wires scan")?;
        let _ = fs::remove_file(layout.state.join("postings.wire-all"));
        let mut cmd = make_command(&helper);
        cmd.arg("compose").arg(&layout.plan).arg(layout.wires.join("summary.%d"));
        for g in 0..groups.len() as u64 { cmd.arg(scans_dir.join(format!("scan.{g}"))); }
        let (out, err) = log_paths(&layout, "compose");
        run_logged(cmd, &out, &err, "Wires compose")?;
        for g in 0..groups.len() as u64 { helper_wirecheck(&helper, &cfg, &layout, g)?; }
        let _ = fs::remove_dir_all(&scans_dir);
        let records = artifact_map(&group_paths)?;
        journal["wires"] = records;
        journal["wires_plan_sha256"] = json!(plan_sha);
        journal["state"] = json!("wires");
        write_journal(&layout, &journal)?;
        eprintln!("RANGE_NATIVE_WIRES groups={} bytes={} shared_route_builds=1 boundary_job_reexpansions=0",
                  groups.len(), group_paths.iter().map(|p| fs::metadata(p).map(|m| m.len()).unwrap_or(0)).sum::<u64>());
    }
    stage.report("wires");
    let wires_digest = build_wires_digest(&layout.wires, groups.len() as u64)?;

    stage = StageMark::now();
    // Summary-only carry prepass.  Carries are journaled against the exact
    // Wires digest and cannot silently switch to row replay.
    let carry_paths: Vec<PathBuf> = (1..groups.len() as u64).map(|g| layout.carry(g)).collect();
    let carries_were_recorded = verify_artifact_array(journal.get("carries"), &carry_paths, "carries")?;
    if carries_were_recorded {
        if journal.get("carries_wires_sha256").and_then(Value::as_str) != Some(&wires_digest) {
            return Err(io_err("range-native resume refused: carries belong to different Wires"));
        }
        eprintln!("RANGE_NATIVE_ADOPT carries count={}", carry_paths.len());
    } else {
        let mut cmd = make_command(&xsa_finish);
        cmd.arg("--summary-prepass").arg(&layout.bands);
        for g in 0..groups.len() as u64 { cmd.arg(layout.wire(g)); }
        cmd.arg("--carries-out").arg(&layout.carries).arg("--histogram").arg(cfg.columns.join("histogram"));
        let (out, err) = log_paths(&layout, "summary-prepass");
        write_bands(&layout, &groups, n)?;
        run_logged(cmd, &out, &err, "summary-only carry prepass")?;
        for path in &carry_paths {
            if !path.is_file() || fs::metadata(path)?.len() == 0 {
                return Err(io_err(format!("range-native summary prepass did not produce {}", path.display())));
            }
        }
        journal["carries"] = artifact_map(&carry_paths)?;
        journal["carries_wires_sha256"] = json!(wires_digest);
        journal["state"] = json!("carries");
        write_journal(&layout, &journal)?;
    }
    write_bands(&layout, &groups, n)?;
    stage.report("carries");

    // FINAL GROUPS.  Journaled groups are fully re-hashed before adoption; a
    // group with a record is never silently regenerated.  Only groups with no
    // completion record are executed.
    let mut group_records = journal.get("group_records").and_then(Value::as_object).cloned().unwrap_or_default();
    let mut missing = Vec::new();
    for g in 0..groups.len() as u64 {
        let wd = layout.group_dir(g);
        let expected = [wd.join("group"), wd.join("carry"), wd.join("chi"), wd.join("tail")];
        if let Some(record) = group_records.get(&g.to_string()) {
            if record.get("basis_wires_sha256").and_then(Value::as_str) != Some(&wires_digest)
                || record.get("basis_plan_sha256").and_then(Value::as_str) != Some(&plan_sha)
            {
                return Err(io_err(format!("range-native resume refused: group {g} belongs to different plan/Wires")));
            }
            verify_artifact_array(record.get("artifacts"), &expected, &format!("group {g}"))?;
        } else {
            missing.push(g);
        }
    }
    stage = StageMark::now();
    if !missing.is_empty() {
        let concurrency = cfg.stage_concurrency.max(1).min(groups.len() as u64) as usize;
        eprintln!("RANGE_NATIVE_FINAL_START missing={} concurrency={concurrency} shared_route_builds=1 boundary_job_reexpansions=0", missing.len());
        let records = run_exec_stream(&helper, &xsa, &xsa_finish, &cfg, &layout, &groups,
                                      &missing, &plan_sha, &wires_digest, concurrency)?;
        for (g, record) in records {
            group_records.insert(g.to_string(), record);
            journal["group_records"] = Value::Object(group_records.clone());
            journal["state"] = json!(format!("groups {}/{}", group_records.len(), groups.len()));
            write_journal(&layout, &journal)?;
            eprintln!("RANGE_NATIVE_GROUP_RECORDED group={g} completed={}/{}", group_records.len(), groups.len());
        }
    } else {
        eprintln!("RANGE_NATIVE_ADOPT groups count={} (validated)", groups.len());
    }
    stage.report("final_groups");

    // Fold only after every group record and artifact is validated.
    stage = StageMark::now();
    let mut group_basis = Vec::new();
    for g in 0..groups.len() as u64 {
        group_basis.push(group_records.get(&g.to_string()).cloned().ok_or_else(||
            io_err(format!("range-native journal missing group {g} after execution")))?);
    }
    let group_set_digest = groups_digest(&Value::Array(group_basis));
    if let Some(record) = journal.get("trailer") {
        verify_record(record, &layout.trailer, "trailer")?;
        if record.get("basis_groups_sha256").and_then(Value::as_str) != Some(&group_set_digest) {
            return Err(io_err("range-native resume refused: trailer belongs to different groups"));
        }
    } else {
        let tail_paths: Vec<PathBuf> = (0..groups.len() as u64)
            .map(|g| layout.group_dir(g).join("tail"))
            .collect();
        let tail_list = write_fold_tail_list(&layout.state, &tail_paths)?;
        let mut cmd = make_command(&xsa);
        cmd.arg("range-fold")
            .arg("--credit").arg(cfg.grant.to_string())
            .arg("--tail-list").arg(tail_list.path())
            .arg(&layout.trailer);
        let (out, err) = log_paths(&layout, "fold");
        run_logged(cmd, &out, &err, "balanced trailer fold")?;
        drop(tail_list);
        let mut record = file_info(&layout.trailer)?;
        record["basis_groups_sha256"] = json!(group_set_digest);
        journal["trailer"] = record;
        journal["state"] = json!("trailer");
        write_journal(&layout, &journal)?;
    }

    stage.report("fold");
    stage = StageMark::now();
    // Assemble to a private temp name, verify the canonical pin, publish, and
    // only then journal the index.  Existing public bytes are never trusted
    // unless the journal record matches them.
    let expected_sha = cfg.expected_sha.as_deref();
    let expected_size = cfg.expected_size;
    if let Some(record) = journal.get("index") {
        verify_record(record, &layout.output, "index")?;
        if let (Some(sha), Some(size)) = (expected_sha, expected_size) {
            let actual = sha256_file(&layout.output)?;
            if actual != sha || fs::metadata(&layout.output)?.len() != size {
                return Err(io_err("range-native resume refused: journaled index does not match canonical pin"));
            }
        }
        if record.get("basis_groups_sha256").and_then(Value::as_str) != Some(&group_set_digest)
            || record.get("basis_trailer_sha256").and_then(Value::as_str)
                != journal.get("trailer").and_then(|r| r.get("sha256")).and_then(Value::as_str)
        {
            return Err(io_err("range-native resume refused: index belongs to different groups/trailer"));
        }
        stage.report("assemble_or_adopt");
        println!("RANGE_NATIVE_ADOPT index path={} bytes={}", layout.output.display(), fs::metadata(&layout.output)?.len());
        return Ok(());
    }
    if let Some(parent) = layout.output.parent() { fs::create_dir_all(parent)?; }
    let tmp = layout.output.with_extension("tmp-range-native");
    let _ = fs::remove_file(&tmp);
    let mut cmd = make_command(&xsa_finish);
    cmd.arg("--assemble").arg(&tmp);
    for g in 0..groups.len() as u64 { cmd.arg(layout.group_dir(g).join("group")); }
    for g in 0..groups.len() as u64 {
        cmd.arg("--carry").arg(layout.group_dir(g).join("carry"));
    }
    for g in 0..groups.len() as u64 {
        cmd.arg("--chi").arg(layout.group_dir(g).join("chi"));
    }
    cmd.arg("--grant").arg(cfg.grant.to_string())
        .arg("--chi-union").arg(layout.base.join("chi.union"))
        .arg("--trailer").arg(&layout.trailer);
    let (out, err) = log_paths(&layout, "assemble");
    run_logged(cmd, &out, &err, "container assembly")?;
    let bytes = fs::metadata(&tmp)?.len();
    let digest = sha256_file(&tmp)?;
    if let Some(size) = expected_size {
        if bytes != size {
            let _ = fs::remove_file(&tmp);
            return Err(io_err(format!("range-native container size {bytes} != expected {size}")));
        }
    }
    if let Some(sha) = expected_sha {
        if digest != sha {
            let _ = fs::remove_file(&tmp);
            return Err(io_err(format!("range-native container SHA-256 {digest} != expected {sha}")));
        }
    }
    fs::rename(&tmp, &layout.output).map_err(|e| io_err(format!("publish {}: {e}", layout.output.display())))?;
    if let Some(parent) = layout.output.parent() {
        if let Ok(dir) = File::open(parent) { let _ = dir.sync_all(); }
    }
    let mut record = file_info(&layout.output)?;
    record["basis_groups_sha256"] = json!(group_set_digest);
    record["basis_trailer_sha256"] = json!(journal.get("trailer").and_then(|r| r.get("sha256")).and_then(Value::as_str).unwrap_or(""));
    journal["index"] = record;
    journal["state"] = json!("complete");
    write_journal(&layout, &journal)?;
    stage.report("assemble_or_adopt");
    println!("RANGE_NATIVE_DONE index={} bytes={bytes} sha256={digest} groups={} plan_jobs={jobs} plan_bytes={}",
             layout.output.display(), groups.len(), fs::metadata(&layout.plan)?.len());
    Ok(())
}

/// Hidden `xsa build --pfp` entry for the experimental range-native executor.
/// This keeps the implementation inside the xsa build's private/opt-in surface
/// instead of a second public product command.  Normal builds never see these
/// flags; the caller supplies the already-validated PFP column directory.
pub fn internal_build_command(args: &[String]) -> io::Result<()> {
    let mut raw = None;
    let mut map = None;
    let mut columns = None;
    let mut work = None;
    let mut output = None;
    let mut mode = "run";
    let mut pass: Vec<String> = Vec::new();
    let mut i = 0;
    while i < args.len() {
        let key = args[i].as_str();
        if key == "--range-native-resume" { mode = "resume"; i += 1; continue; }
        if key == "--range-native-plan" { mode = "plan"; i += 1; continue; }
        if key == "--allow-unpinned" { pass.push(key.into()); i += 1; continue; }
        let value = args.get(i + 1).ok_or_else(||
            io_err("xsa build --pfp --range-native-internal COLUMNS --range-native-work DIR [--range-native-resume|--range-native-plan] ..."))?;
        match key {
            "--pfp" => raw = Some(value.clone()),
            "--docs-map" => map = Some(value.clone()),
            "--range-native-internal" => columns = Some(value.clone()),
            "--range-native-work" => work = Some(value.clone()),
            "-o" | "--output" => output = Some(value.clone()),
            "--groups" | "--range-native-groups" => { pass.push("--groups".into()); pass.push(value.clone()); }
            "--workers" | "--range-native-workers" => { pass.push("--workers".into()); pass.push(value.clone()); }
            "--grant" | "--range-native-grant" => { pass.push("--grant".into()); pass.push(value.clone()); }
            "--cap" | "--range-native-cap" => { pass.push("--cap".into()); pass.push(value.clone()); }
            "--stage-concurrency" | "--range-native-stage-concurrency" => {
                pass.push("--stage-concurrency".into()); pass.push(value.clone());
            }
            "--expand-lanes" | "--range-native-expand-lanes" => {
                pass.push("--expand-lanes".into()); pass.push(value.clone());
            }
            "--expected-sha" => { pass.push(key.into()); pass.push(value.clone()); }
            "--expected-size" => { pass.push(key.into()); pass.push(value.clone()); }
            "-j" | "--threads" => { pass.push("--workers".into()); pass.push(value.clone()); }
            "-m" | "--memory" => {
                pass.push("--grant".into()); pass.push(value.clone());
                pass.push("--cap".into()); pass.push(value.clone());
            }
            _ => return Err(io_err(format!(
                "xsa build --pfp --range-native-internal: unsupported option {key}; supply raw/map/columns/work explicitly"))),
        }
        i += 2;
    }
    let raw = raw.ok_or_else(|| io_err("range-native internal mode needs --pfp RAW"))?;
    let map = map.ok_or_else(|| io_err("range-native internal mode needs --docs-map MAP"))?;
    let columns = columns.ok_or_else(|| io_err("range-native internal mode needs --range-native-internal COLUMNS"))?;
    let work = work.ok_or_else(|| io_err("range-native internal mode needs --range-native-work DIR"))?;
    let mut argv = vec![mode.to_string(), "--raw".into(), raw, "--map".into(), map,
                        "--columns".into(), columns, "--work".into(), work];
    if let Some(output) = output { argv.push("--output".into()); argv.push(output); }
    argv.extend(pass);
    command(&argv)
}
