//! `xsa token-build`: local same-machine XSTK1 token-space index builder.
//!
//! W78A implements mode (b) `tier1-sidecar` only: it consumes an accepted
//! locally built Tier-1 sidecar package read-only via `Tier1::open`, streams
//! the local 17-bit token stream into one virtual `S_s` per document-disjoint
//! shard (SEP after every document including empty, one TERM per shard), builds
//! the token-order cyclic BWT/FM/wavelet core, and atomically publishes an
//! XSTK1 container. Mode (a) `builtin-tokenizer` refuses by name until W78B.
//!
//! No SXI2/byte-build code is touched; no Tier-1/Tier-2/container input is
//! modified; no token-chi member is built.

use crate::docstarts::{DocStarts, M15};
use crate::qlite::Reader;
use crate::tier1::Tier1;
use crate::token_index::{
    build_c_table_member, build_cyclic_bwt, build_docs_member, build_sa_samples_member,
    build_shard_dir_member, build_wavelet_member, bytes32_to_hex, canonical_json, hex_to_bytes32,
    member_name, plan_sha256, plan_shards, shard_member_id, sha256_bytes, sha256_hex,
    verify_bwt_inversion, verify_scratch_shard_files, write_container, DocRow, HeaderCore,
    MemberSource, ShardDirRow, ShardPlan, WriteMember, XstkIdentity, CODEC_C_TABLE,
    CODEC_DOCS16, CODEC_MANIFEST_JSON, CODEC_SA_SAMPLES, CODEC_SHARD_DIR80, CODEC_WAVELET,
    HEADER_BYTES, INPUT_MODE_BUILTIN, INPUT_MODE_BUILTIN_TOKENIZER, INPUT_MODE_TIER1,
    INPUT_MODE_TIER1_SIDECAR, MEMBER_ID_DOCS,
    MEMBER_ID_MANIFEST, MEMBER_ID_SHARD_DIR, POLICY_A10, POLICY_A3, POLICY_ID_A10, POLICY_ID_A3,
    SA_STRIDE, SEP_ID, TERM_ID, VOCAB_SIZE, WAVELET_LEVELS, ALPHABET,
};
use crate::token_index::{MANIFEST_SCHEMA, TokenIndex};
use crate::token_tokenizer::{
    BuiltinTokenizer, ModeAValidationEvidence, ShardDocRange,
};
use anyhow::{anyhow, bail, ensure, Context, Result};
use serde_json::{json, Map, Value};
use std::collections::BTreeMap;
use std::fs::{File, OpenOptions};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::time::Instant;

const USAGE: &str = "xsa token-build --input-mode tier1-sidecar --tokenizer-sidecar MANIFEST \
-o OUT.xstk [--container C] [--corpus FILE] [--docs-map DIR] [-T SCRATCH] [-j N]";

const LANE: &str = "W78A";

// ------------------------------------------------------------------- args

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum InputKind {
    Tier1Sidecar,
    BuiltinTokenizer,
}

struct Args {
    mode: InputKind,
    input_mode: Option<String>,
    input_mode_count: u32,
    manifest: Option<String>,
    container: Option<String>,
    corpus: Option<String>,
    docs_map: Option<String>,
    out: Option<String>,
    scratch: Option<String>,
    threads: usize,
    tokenizer_json: Option<String>,
    tokenizer_config: Option<String>,
    validate_against_tier1: Option<String>,
    emit_tier1: Option<String>,
    refresh_tier1: Option<String>,
}

fn next_arg(args: &[String], i: &mut usize, what: &str) -> Result<String> {
    *i += 1;
    args.get(*i)
        .cloned()
        .with_context(|| format!("token-build: {what} needs a value"))
}

fn parse_args(args: &[String]) -> Result<Option<Args>> {
    let mut a = Args {
        mode: InputKind::Tier1Sidecar,
        input_mode: None,
        input_mode_count: 0,
        manifest: None,
        container: None,
        corpus: None,
        docs_map: None,
        out: None,
        scratch: None,
        threads: 1,
        tokenizer_json: None,
        tokenizer_config: None,
        validate_against_tier1: None,
        emit_tier1: None,
        refresh_tier1: None,
    };
    let mut i = 0usize;
    while i < args.len() {
        let flag = args[i].as_str();
        match flag {
            "--input-mode" => {
                a.input_mode = Some(next_arg(args, &mut i, "--input-mode")?);
                a.input_mode_count += 1;
            }
            "--tokenizer-sidecar" | "--tier1-manifest" => {
                a.manifest = Some(next_arg(args, &mut i, flag)?);
            }
            "--container" => {
                a.container = Some(next_arg(args, &mut i, "--container")?);
            }
            "--corpus" => {
                a.corpus = Some(next_arg(args, &mut i, "--corpus")?);
            }
            "--docs-map" => {
                a.docs_map = Some(next_arg(args, &mut i, "--docs-map")?);
            }
            "-o" | "--out" => {
                a.out = Some(next_arg(args, &mut i, flag)?);
            }
            "-T" => {
                a.scratch = Some(next_arg(args, &mut i, "-T")?);
            }
            "-j" => {
                let v = next_arg(args, &mut i, "-j")?;
                a.threads = v
                    .parse::<usize>()
                    .with_context(|| format!("token-build: -j needs a positive integer, got {v:?}"))?;
                ensure!(a.threads >= 1, "token-build: -j must be >= 1");
            }
            "--tokenizer" => {
                a.tokenizer_json = Some(next_arg(args, &mut i, "--tokenizer")?);
            }
            "--tokenizer-config" => {
                a.tokenizer_config = Some(next_arg(args, &mut i, "--tokenizer-config")?);
            }
            "--validate-against-tier1" => {
                a.validate_against_tier1 = Some(next_arg(args, &mut i, flag)?);
            }
            "--emit-tier1" => {
                a.emit_tier1 = Some(next_arg(args, &mut i, "--emit-tier1")?);
            }
            "--refresh-tier1" => {
                a.refresh_tier1 = Some(next_arg(args, &mut i, "--refresh-tier1")?);
            }
            "--help" | "-h" => {
                println!("{USAGE}");
                return Ok(None);
            }
            other => bail!("token-build: unknown option {other}; {USAGE}"),
        }
        i += 1;
    }
    if a.emit_tier1.is_some() || a.refresh_tier1.is_some() {
        bail!(
            "TOKEN_INDEX_TIER1_EMIT_UNSUPPORTED_W78A: --emit-tier1/--refresh-tier1 are deferred to W78B"
        );
    }
    if a.input_mode_count != 1 {
        bail!("TOKEN_INDEX_INPUT_MODE_REQUIRED: exactly one --input-mode is required");
    }
    let mode = a.input_mode.clone().unwrap();
    match mode.as_str() {
        "tier1-sidecar" => {
            if a.tokenizer_json.is_some()
                || a.tokenizer_config.is_some()
                || a.validate_against_tier1.is_some()
            {
                bail!(
                    "TOKEN_INDEX_INPUT_MODE_REQUIRED: mode tier1-sidecar refuses --tokenizer/--tokenizer-config/--validate-against-tier1"
                );
            }
            if a.manifest.is_none() {
                bail!("TOKEN_INDEX_TIER1_REFERENCE_REQUIRED: mode tier1-sidecar needs --tokenizer-sidecar LOCAL_MANIFEST");
            }
            a.mode = InputKind::Tier1Sidecar;
        }
        "builtin-tokenizer" | "builtin_tokenizer_local_validated_against_tier1" => {
            if a.manifest.is_some() {
                bail!(
                    "TOKEN_INDEX_INPUT_MODE_REQUIRED: mode builtin-tokenizer refuses --tokenizer-sidecar/--tier1-manifest; use --validate-against-tier1"
                );
            }
            if a.tokenizer_json.is_none() {
                bail!("TOKEN_INDEX_TIER1_REFERENCE_REQUIRED: mode builtin-tokenizer needs --tokenizer TOKENIZER_JSON");
            }
            if a.tokenizer_config.is_none() {
                bail!("TOKEN_INDEX_TIER1_REFERENCE_REQUIRED: mode builtin-tokenizer needs --tokenizer-config CONFIG_JSON");
            }
            if a.validate_against_tier1.is_none() {
                bail!("TOKEN_INDEX_TIER1_REFERENCE_REQUIRED: mode builtin-tokenizer needs --validate-against-tier1 LOCAL_MANIFEST");
            }
            a.mode = InputKind::BuiltinTokenizer;
        }
        other => bail!("TOKEN_INDEX_INPUT_MODE_REQUIRED: unknown --input-mode {other:?}"),
    }
    if a.out.is_none() {
        bail!("token-build: -o/--out is required; {USAGE}");
    }
    Ok(Some(a))
}

// ------------------------------------------------------------- path checks

pub(crate) fn ensure_local_path(path: &str, what: &str) -> Result<()> {
    ensure!(
        !path.is_empty(),
        "TOKEN_INDEX_NONLOCAL_INPUT_REFUSED: empty {what} path"
    );
    ensure!(
        !path.starts_with("//") && !path.contains("://"),
        "TOKEN_INDEX_NONLOCAL_INPUT_REFUSED: {what} {path:?} is not a local same-machine path"
    );
    Ok(())
}

pub(crate) fn load_manifest_json(path: &str) -> Result<Value> {
    let bytes = std::fs::read(path).with_context(|| format!("token-build: read manifest {path}"))?;
    serde_json::from_slice(&bytes).with_context(|| format!("token-build: parse manifest JSON {path}"))
}

pub(crate) fn manifest_bound_path(root: &Value, pointer: &str, what: &str) -> Result<String> {
    root.pointer(pointer)
        .and_then(Value::as_str)
        .map(str::to_string)
        .ok_or_else(|| anyhow!("token-build: manifest is missing {what} ({pointer})"))
}

fn collect_bound_paths(v: &Value, out: &mut Vec<String>) {
    match v {
        Value::Object(map) => {
            for (k, val) in map {
                let is_path_key = matches!(
                    k.as_str(),
                    "path" | "file" | "documents_file" | "token_counts_file" | "content_sha256_file"
                ) || k.ends_with("_file");
                if is_path_key {
                    if let Some(s) = val.as_str() {
                        out.push(s.to_string());
                    }
                } else {
                    collect_bound_paths(val, out);
                }
            }
        }
        Value::Array(items) => {
            for item in items {
                collect_bound_paths(item, out);
            }
        }
        _ => {}
    }
}

fn check_write_not_in_bound(path: &Path, bound: &[String], label: &str) -> Result<()> {
    let cwd = std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."));
    let abs = if path.is_absolute() {
        path.to_path_buf()
    } else {
        cwd.join(path)
    };
    let parent = abs.parent().unwrap_or(&abs);
    let parent_canon = std::fs::canonicalize(parent).unwrap_or_else(|_| parent.to_path_buf());
    let cand_canon = if abs.exists() {
        std::fs::canonicalize(&abs).unwrap_or_else(|_| abs.clone())
    } else {
        parent_canon.join(abs.file_name().unwrap_or_default())
    };
    for bp in bound {
        let bpath = Path::new(bp);
        if !bpath.exists() {
            continue;
        }
        let bp_canon = std::fs::canonicalize(bpath).unwrap_or_else(|_| bpath.to_path_buf());
        ensure!(
            cand_canon != bp_canon,
            "TOKEN_INDEX_OUTPUT_PATH_REFUSED: {label} {path:?} equals bound input {bp}"
        );
        if let Some(bp_parent) = bp_canon.parent() {
            ensure!(
                parent_canon != bp_parent,
                "TOKEN_INDEX_OUTPUT_PATH_REFUSED: {label} {path:?} is inside bound input directory {}",
                bp_parent.display()
            );
        }
    }
    Ok(())
}

// ------------------------------------------------------------- sys helpers

fn proc_status_kb(key: &str) -> u64 {
    std::fs::read_to_string("/proc/self/status")
        .ok()
        .and_then(|s| {
            s.lines().find_map(|line| {
                line.strip_prefix(key).and_then(|rest| {
                    rest.trim()
                        .split_whitespace()
                        .next()
                        .and_then(|n| n.parse::<u64>().ok())
                })
            })
        })
        .unwrap_or(0)
}

fn loadavg() -> String {
    std::fs::read_to_string("/proc/loadavg")
        .map(|s| s.split_whitespace().take(3).collect::<Vec<_>>().join(","))
        .unwrap_or_else(|_| "n/a".to_string())
}

// ------------------------------------------------------------- scratch IO

fn atomic_write_file(path: &Path, bytes: &[u8]) -> Result<()> {
    let tmp = path.with_extension("partial");
    {
        let mut f = File::create(&tmp)
            .with_context(|| format!("token-build: create {}", tmp.display()))?;
        f.write_all(bytes)?;
        f.flush()?;
        f.sync_all()?;
    }
    std::fs::rename(&tmp, path)
        .with_context(|| format!("token-build: rename {} -> {}", tmp.display(), path.display()))?;
    Ok(())
}

fn append_journal(path: &Path, value: &Value) -> Result<()> {
    let mut f = OpenOptions::new()
        .create(true)
        .append(true)
        .open(path)
        .with_context(|| format!("token-build: open journal {}", path.display()))?;
    writeln!(f, "{}", serde_json::to_string(value)?)?;
    Ok(())
}

struct Scratch {
    dir: PathBuf,
    _temp: Option<tempfile::TempDir>,
}

impl Scratch {
    fn path(&self, name: &str) -> PathBuf {
        self.dir.join(name)
    }

    fn cleanup_created(&self) {
        if let Ok(rd) = std::fs::read_dir(&self.dir) {
            for e in rd.flatten() {
                let name = e.file_name().to_string_lossy().to_string();
                if name == "journal.jsonl"
                    || (name.starts_with("shard_")
                        && (name.ends_with(".c_table.bin")
                            || name.ends_with(".wavelet.bin")
                            || name.ends_with(".sa_samples.bin")
                            || name.ends_with(".partial")))
                {
                    let _ = std::fs::remove_file(e.path());
                }
            }
        }
    }
}

struct ScratchShard {
    c_path: PathBuf,
    w_path: PathBuf,
    sa_path: PathBuf,
    c_bytes: u64,
    c_sha: [u8; 32],
    w_bytes: u64,
    w_sha: [u8; 32],
    sa_bytes: u64,
    sa_sha: [u8; 32],
}

struct ResumeShard {
    members: BTreeMap<String, (PathBuf, u64, [u8; 32])>,
}

fn parse_journal(path: &Path) -> Result<Option<Vec<Value>>> {
    if !path.exists() {
        return Ok(None);
    }
    let text = match std::fs::read_to_string(path) {
        Ok(t) => t,
        Err(_) => return Ok(None),
    };
    let mut out = Vec::new();
    for line in text.lines() {
        let line = line.trim();
        if line.is_empty() {
            continue;
        }
        match serde_json::from_str::<Value>(line) {
            Ok(v) => out.push(v),
            Err(_) => return Ok(None),
        }
    }
    Ok(Some(out))
}

fn sha256_file(path: &Path) -> Result<(u64, [u8; 32])> {
    let mut f = File::open(path).with_context(|| format!("token-build: open {}", path.display()))?;
    let mut h = sha2::Sha256::new();
    use sha2::Digest;
    let mut buf = vec![0u8; 1 << 20];
    let mut total = 0u64;
    loop {
        let n = f.read(&mut buf)?;
        if n == 0 {
            break;
        }
        h.update(&buf[..n]);
        total += n as u64;
    }
    Ok((total, h.finalize().into()))
}

fn sha256_u32le(ids: &[u32]) -> String {
    use sha2::Digest;
    let mut h = sha2::Sha256::new();
    for &id in ids {
        h.update(id.to_le_bytes());
    }
    let digest: [u8; 32] = h.finalize().into();
    bytes32_to_hex(&digest)
}

fn basename(path: &str) -> String {
    Path::new(path)
        .file_name()
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_else(|| path.to_string())
}

fn resume_candidates(
    journal: &Option<Vec<Value>>,
    plan_hash: &str,
    shard_dir: &[ShardDirRow],
    scratch: &Scratch,
) -> Result<BTreeMap<u32, ResumeShard>> {
    let mut out = BTreeMap::new();
    let Some(records) = journal else {
        return Ok(out);
    };
    let planned = records
        .iter()
        .find(|v| v.get("phase").and_then(Value::as_str) == Some("planned"));
    let Some(planned) = planned else {
        return Ok(out);
    };
    if planned.get("plan_sha256").and_then(Value::as_str) != Some(plan_hash) {
        bail!("TOKEN_INDEX_SCRATCH_PLAN_MISMATCH: scratch journal plan digest disagrees with the current shard plan");
    }
    // Last shard_verified record per shard wins.
    let mut last: BTreeMap<u32, &Value> = BTreeMap::new();
    for v in records {
        if v.get("phase").and_then(Value::as_str) == Some("shard_verified") {
            if let Some(s) = v.get("shard_id").and_then(Value::as_u64) {
                last.insert(s as u32, v);
            }
        }
    }
    for (sid, rec) in last {
        let Some(row) = shard_dir.get(sid as usize) else {
            continue;
        };
        let Some(members) = rec.get("members").and_then(Value::as_object) else {
            continue;
        };
        let mut parsed: BTreeMap<String, (PathBuf, u64, [u8; 32])> = BTreeMap::new();
        let mut ok = true;
        for kind in ["c_table", "wavelet", "sa_samples"] {
            let Some(m) = members.get(kind).and_then(Value::as_object) else {
                ok = false;
                break;
            };
            let (Some(file), Some(bytes), Some(sha_hex)) = (
                m.get("file").and_then(Value::as_str),
                m.get("bytes").and_then(Value::as_u64),
                m.get("sha256").and_then(Value::as_str),
            ) else {
                ok = false;
                break;
            };
            let path = scratch.path(file);
            if !path.exists() {
                ok = false;
                break;
            }
            match (sha256_file(&path), hex_to_bytes32(sha_hex, &format!("scratch {kind}"))) {
                (Ok((got_bytes, got_sha)), Ok(want_sha)) => {
                    if got_bytes != bytes || got_sha != want_sha {
                        ok = false;
                        break;
                    }
                    parsed.insert(kind.to_string(), (path, bytes, want_sha));
                }
                _ => {
                    ok = false;
                    break;
                }
            }
        }
        if ok {
            let c = parsed.get("c_table").unwrap();
            let w = parsed.get("wavelet").unwrap();
            let sa = parsed.get("sa_samples").unwrap();
            if verify_scratch_shard_files(&c.0, &w.0, &sa.0, sid, row).is_err() {
                ok = false;
            }
        }
        if ok {
            out.insert(sid, ResumeShard { members: parsed });
        } else {
            // Corrupt/partial scratch for this shard is deleted and rebuilt.
            for name in [
                format!("shard_{sid:05}.c_table.bin"),
                format!("shard_{sid:05}.wavelet.bin"),
                format!("shard_{sid:05}.sa_samples.bin"),
            ] {
                let _ = std::fs::remove_file(scratch.path(&name));
            }
        }
    }
    Ok(out)
}

// ------------------------------------------------------------------- build

fn build_shard_sequence(tier1: &Tier1, plan: &ShardPlan) -> Result<Vec<u32>> {
    ensure!(
        plan.doc_count > 0,
        "TOKEN_INDEX_SHARD_DIR_MISMATCH: planned shard without documents"
    );
    let mut s: Vec<u32> = Vec::with_capacity(plan.n_symbols as usize);
    let mut token_cursor = plan.token_start;
    for d in plan.doc_start..plan.doc_start + plan.doc_count {
        let info = tier1.doc_info(d)?;
        ensure!(
            info.token_first == token_cursor,
            "TOKEN_INDEX_DOCS_INVALID: doc {d} token_first {} != plan cursor {token_cursor}",
            info.token_first
        );
        for k in 0..u64::from(info.token_count) {
            let global = info.token_first + k;
            let id = tier1.raw_token_id_at(global)?;
            ensure!(
                id < VOCAB_SIZE,
                "TOKEN_INDEX_INVALID_TOKEN_ID: stored token id {id} at global index {global} is not a content token (0..{})",
                VOCAB_SIZE - 1
            );
            s.push(id);
        }
        token_cursor += u64::from(info.token_count);
        s.push(SEP_ID);
    }
    s.push(TERM_ID);
    ensure!(
        token_cursor == plan.token_start + plan.token_count,
        "TOKEN_INDEX_SHARD_DIR_MISMATCH: shard {} token cursor {token_cursor} != planned end {}",
        plan.shard_id,
        plan.token_start + plan.token_count
    );
    ensure!(
        s.len() as u64 == plan.n_symbols,
        "TOKEN_INDEX_SHARD_DIR_MISMATCH: shard {} S_s length {} != planned {}",
        plan.shard_id,
        s.len(),
        plan.n_symbols
    );
    Ok(s)
}

fn identity_tuple(t: &Tier1) -> Vec<String> {
    vec![
        t.manifest_sha256().to_string(),
        t.tokenizer_sha256().to_string(),
        t.container_sha256().to_string(),
        t.raw_sha256().to_string(),
        t.m15_sha256().to_string(),
        t.seps_sha256().to_string(),
        t.meta_sha256().unwrap_or_default().to_string(),
        t.token_id_stream_sha256().to_string(),
        t.docs_sha256().to_string(),
        t.token_counts_sha256().to_string(),
    ]
}

fn open_tier1(
    manifest: &str,
    container: &str,
    raw: &str,
    docs_map: Option<&str>,
) -> Result<Tier1> {
    let reader = Reader::open(container).map_err(anyhow::Error::msg)?;
    ensure!(
        reader.members.iter().any(|m| m.id == M15),
        "token-build: --tokenizer-sidecar requires embedded m15 document starts in the container"
    );
    let doc_starts = DocStarts::from_container(&reader);
    Tier1::open(
        manifest,
        container,
        &reader,
        &doc_starts,
        docs_map.map(Path::new),
        Some(raw),
        None,
    )
}

pub(crate) fn command(args: &[String]) -> Result<()> {
    let t0 = Instant::now();
    let rss_start_kb = proc_status_kb("VmRSS:");
    let a = match parse_args(args)? {
        Some(a) => a,
        None => return Ok(()),
    };
    let manifest_path = match a.mode {
        InputKind::Tier1Sidecar => a.manifest.clone().unwrap(),
        InputKind::BuiltinTokenizer => a.validate_against_tier1.clone().unwrap(),
    };
    let out_path_str = a.out.clone().unwrap();
    let (mode_label, input_mode_id, input_mode_str, validation_reference) = match a.mode {
        InputKind::Tier1Sidecar => (
            INPUT_MODE_TIER1,
            INPUT_MODE_TIER1_SIDECAR,
            INPUT_MODE_TIER1,
            "tier1_sidecar_local:Tier1::open",
        ),
        InputKind::BuiltinTokenizer => (
            INPUT_MODE_BUILTIN,
            INPUT_MODE_BUILTIN_TOKENIZER,
            INPUT_MODE_BUILTIN,
            "builtin_tokenizer_local_validated_against_tier1:validate_against_tier1",
        ),
    };
    let manifest_arg_label = if a.mode == InputKind::BuiltinTokenizer {
        "--validate-against-tier1"
    } else {
        "--tokenizer-sidecar"
    };
    ensure_local_path(&manifest_path, manifest_arg_label)?;
    ensure_local_path(&out_path_str, "-o output")?;
    if a.mode == InputKind::BuiltinTokenizer {
        ensure_local_path(a.tokenizer_json.as_deref().unwrap(), "--tokenizer")?;
        ensure_local_path(a.tokenizer_config.as_deref().unwrap(), "--tokenizer-config")?;
    }
    if a.scratch.is_some() {
        ensure_local_path(a.scratch.as_deref().unwrap(), "-T scratch")?;
    }
    if a.corpus.is_some() {
        ensure_local_path(a.corpus.as_deref().unwrap(), "--corpus")?;
    }
    if a.docs_map.is_some() {
        ensure_local_path(a.docs_map.as_deref().unwrap(), "--docs-map")?;
    }
    ensure!(
        Path::new(&manifest_path).is_file(),
        "TOKEN_INDEX_TIER1_REFERENCE_REQUIRED: {manifest_arg_label} {manifest_path} does not exist"
    );
    let manifest_json = load_manifest_json(&manifest_path)?;
    let container_from_manifest =
        manifest_bound_path(&manifest_json, "/container/path", "container.path")?;
    ensure_local_path(&container_from_manifest, "container")?;
    let container_path = match &a.container {
        Some(c) => {
            ensure_local_path(c, "--container")?;
            let c_canon = std::fs::canonicalize(c).unwrap_or_else(|_| PathBuf::from(c));
            let m_canon = std::fs::canonicalize(&container_from_manifest)
                .unwrap_or_else(|_| PathBuf::from(&container_from_manifest));
            ensure!(
                c_canon == m_canon,
                "TOKEN_INDEX_IDENTITY_MISMATCH: --container assertion {c} disagrees with Tier-1 manifest container {container_from_manifest}"
            );
            container_from_manifest
        }
        None => container_from_manifest,
    };
    let raw_path = manifest_bound_path(&manifest_json, "/raw_corpus/path", "raw_corpus.path")?;
    ensure_local_path(&raw_path, "raw_corpus")?;
    let raw_for_open = match &a.corpus {
        Some(c) => c.clone(),
        None => raw_path,
    };
    // Output path: no overwrite; never inside a bound input tree.
    let out_path = PathBuf::from(&out_path_str);
    if out_path.exists() {
        bail!("TOKEN_INDEX_OUTPUT_EXISTS: {out_path_str} already exists");
    }
    let out_parent = out_path
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .unwrap_or_else(|| Path::new("."));
    ensure!(
        out_parent.is_dir(),
        "token-build: output directory {} does not exist",
        out_parent.display()
    );
    let mut bound_paths = Vec::new();
    collect_bound_paths(&manifest_json, &mut bound_paths);
    bound_paths.push(manifest_path.clone());
    bound_paths.push(container_path.clone());
    if let Some(t) = &a.tokenizer_json {
        bound_paths.push(t.clone());
    }
    if let Some(t) = &a.tokenizer_config {
        bound_paths.push(t.clone());
    }
    check_write_not_in_bound(&out_path, &bound_paths, "output")?;
    if let Some(s) = &a.scratch {
        let sp = PathBuf::from(s);
        check_write_not_in_bound(&sp, &bound_paths, "scratch")?;
        if sp.exists() {
            ensure!(
                sp.is_dir(),
                "token-build: -T scratch {s} exists and is not a directory"
            );
        } else {
            std::fs::create_dir_all(&sp)
                .with_context(|| format!("token-build: create scratch {s}"))?;
        }
    }

    let scratch = match &a.scratch {
        Some(s) => Scratch {
            dir: PathBuf::from(s),
            _temp: None,
        },
        None => {
            let td = tempfile::Builder::new()
                .prefix(".xstk-scratch-")
                .tempdir_in(out_parent)
                .with_context(|| format!("token-build: create local scratch in {}", out_parent.display()))?;
            Scratch {
                dir: td.path().to_path_buf(),
                _temp: Some(td),
            }
        }
    };
    let journal_path = scratch.path("journal.jsonl");

    // Open and validate the accepted local Tier-1 sidecar (fail-closed).
    let tier1 = open_tier1(
        &manifest_path,
        &container_path,
        &raw_for_open,
        a.docs_map.as_deref(),
    )?;
    let identity_before = identity_tuple(&tier1);
    let tier1_open_ms = t0.elapsed().as_secs_f64() * 1e3;
    let n_docs = tier1.n_docs();
    let token_count = tier1.total_tokens();
    let mut docs_rows: Vec<DocRow> = Vec::with_capacity(n_docs as usize);
    let mut token_counts: Vec<u32> = Vec::with_capacity(n_docs as usize);
    let mut running = 0u64;
    for d in 0..n_docs {
        let info = tier1.doc_info(d)?;
        ensure!(
            info.token_first == running,
            "TOKEN_INDEX_DOCS_INVALID: doc {d} token_first {} != running {running}",
            info.token_first
        );
        running += u64::from(info.token_count);
        docs_rows.push(DocRow {
            token_first_global: info.token_first,
            token_count: info.token_count,
            empty: info.token_count == 0,
        });
        token_counts.push(info.token_count);
    }
    ensure!(
        running == token_count,
        "TOKEN_INDEX_DOCS_INVALID: doc token sum {running} != tier1 total_tokens {token_count}"
    );
    let plan = plan_shards(&token_counts)?;
    ensure!(!plan.is_empty(), "token-build: empty document corpus is not supported");
    let plan_hash = plan_sha256(&plan);
    let shard_count = plan.len() as u64;
    let n_symbols_total: u64 = plan.iter().map(|s| s.n_symbols).sum();
    ensure!(
        n_symbols_total == token_count + n_docs + shard_count,
        "TOKEN_INDEX_SHARD_DIR_MISMATCH: n_symbols_total formula mismatch"
    );
    let shard_dir_rows: Vec<ShardDirRow> = plan
        .iter()
        .map(|s| ShardDirRow {
            doc_start: s.doc_start,
            doc_count: s.doc_count,
            token_start: s.token_start,
            token_count: s.token_count,
            n_symbols: s.n_symbols,
            virtual_base: s.virtual_base,
            separator_count: s.separator_count,
            terminator_count: s.terminator_count,
            c_table_member_id: shard_member_id(s.shard_id, 0),
            wavelet_member_id: shard_member_id(s.shard_id, 1),
            sa_member_id: shard_member_id(s.shard_id, 2),
        })
        .collect();

    eprintln!(
        "TOKEN_BUILD_OPEN source={} manifest={} container={} policy={} \
         tier1_manifest_sha256={} tokenizer_sha256={} docs={} tokens={} \
         tier1_open_ms={tier1_open_ms:.1}",
        mode_label,
        manifest_path,
        container_path,
        tier1.policy_name(),
        tier1.manifest_sha256(),
        tier1.tokenizer_sha256(),
        n_docs,
        token_count
    );
    eprintln!(
        "TOKEN_BUILD_PLAN shards={} docs={} tokens={} n_symbols_total={} plan_sha256={plan_hash} \
         virtual_bases={}",
        shard_count,
        n_docs,
        token_count,
        n_symbols_total,
        plan.iter()
            .map(|s| format!("{}:{}", s.shard_id, s.virtual_base))
            .collect::<Vec<_>>()
            .join(",")
    );

    // Mode (a): exact built-in tokenizer, validated token-for-token against
    // the accepted local Tier-1 reference before any token-order member exists.
    let mut mode_a_evidence: Option<ModeAValidationEvidence> = None;
    let mut mode_a_sequences: Option<Vec<Vec<u32>>> = None;
    if a.mode == InputKind::BuiltinTokenizer {
        let tok_json = a.tokenizer_json.as_deref().unwrap();
        let tok_cfg = a.tokenizer_config.as_deref().unwrap();
        let builtin = BuiltinTokenizer::open(Path::new(tok_json), Path::new(tok_cfg))?;
        let ranges: Vec<ShardDocRange> = plan
            .iter()
            .map(|s| ShardDocRange {
                doc_start: s.doc_start,
                doc_count: s.doc_count,
            })
            .collect();
        let mut sequences: Vec<Vec<u32>> = plan
            .iter()
            .map(|s| Vec::with_capacity(s.n_symbols as usize))
            .collect();
        let mut shard_idx = 0usize;
        let mut docs_in_shard = 0u64;
        let ev = builtin.validate_against_tier1(
            Path::new(&manifest_path),
            Some(Path::new(&raw_for_open)),
            &tier1,
            &ranges,
            |out| {
                while shard_idx < plan.len()
                    && out.doc_id >= plan[shard_idx].doc_start + plan[shard_idx].doc_count
                {
                    ensure!(
                        docs_in_shard == plan[shard_idx].doc_count,
                        "TOKEN_INDEX_TOKENIZER_MISMATCH: shard {shard_idx} saw {docs_in_shard} docs, expected {}",
                        plan[shard_idx].doc_count
                    );
                    shard_idx += 1;
                    docs_in_shard = 0;
                }
                ensure!(
                    shard_idx < plan.len(),
                    "TOKEN_INDEX_TOKENIZER_MISMATCH: doc {} outside planned shards",
                    out.doc_id
                );
                ensure!(
                    out.doc_id >= plan[shard_idx].doc_start,
                    "TOKEN_INDEX_TOKENIZER_MISMATCH: doc {} below shard {shard_idx} start",
                    out.doc_id
                );
                let seq = &mut sequences[shard_idx];
                for &id in out.ids {
                    ensure!(
                        id < VOCAB_SIZE,
                        "TOKEN_INDEX_INVALID_TOKEN_ID: mode (a) produced token id {id} at doc {}",
                        out.doc_id
                    );
                    seq.push(id);
                }
                seq.push(SEP_ID);
                docs_in_shard += 1;
                Ok(())
            },
        )?;
        for (s, seq) in plan.iter().zip(sequences.iter_mut()) {
            seq.push(TERM_ID);
            ensure!(
                seq.len() as u64 == s.n_symbols,
                "TOKEN_INDEX_TOKENIZER_MISMATCH: shard {} sequence length {} != planned {}",
                s.shard_id,
                seq.len(),
                s.n_symbols
            );
        }
        ensure!(
            ev.identity.tokenizer_sha256 == tier1.tokenizer_sha256(),
            "TOKEN_INDEX_TOKENIZER_HASH_MISMATCH: evidence tokenizer sha {} != Tier-1 {}",
            ev.identity.tokenizer_sha256,
            tier1.tokenizer_sha256()
        );
        ensure!(
            ev.tier1_manifest_sha256 == tier1.manifest_sha256()
                && ev.token_id_stream_sha256_recomputed == tier1.token_id_stream_sha256()
                && ev.token_counts_sha256_recomputed == tier1.token_counts_sha256()
                && ev.boundary_bitvector_sha256_recomputed
                    == ev.boundary_bitvector_sha256_manifest,
            "TOKEN_INDEX_TOKENIZER_MISMATCH: mode (a) evidence hashes disagree with Tier-1"
        );
        ensure!(
            ev.doc_count == n_docs
                && ev.token_count == token_count
                && ev.n_symbols_total == n_symbols_total
                && ev.separator_count == n_docs
                && ev.terminator_count == shard_count
                && ev.shards.len() == plan.len(),
            "TOKEN_INDEX_TOKENIZER_MISMATCH: mode (a) evidence totals disagree"
        );
        for (sidx, ((s, sh), seq)) in plan
            .iter()
            .zip(ev.shards.iter())
            .zip(sequences.iter())
            .enumerate()
        {
            ensure!(
                sh.shard_id == sidx as u64
                    && sh.doc_count == s.doc_count
                    && sh.token_count == s.token_count
                    && sh.separator_count == s.separator_count
                    && sh.terminator_count == s.terminator_count
                    && sh.n_symbols == s.n_symbols,
                "TOKEN_INDEX_TOKENIZER_MISMATCH: shard {sidx} evidence counts disagree"
            );
            ensure!(
                sha256_u32le(seq) == sh.sequence_sha256,
                "TOKEN_INDEX_TOKENIZER_MISMATCH: shard {sidx} virtual sequence digest disagrees with ShardSequenceBuilder"
            );
        }
        eprintln!(
            "TOKEN_BUILD_MODE_A tokenizer_sha256={} config_sha256={} vocab_sha256={} \
             implementation={} implementation_version={} implementation_sha256={} \
             validation_wall_sec={:.3} content_hashes_verified={} boundary_rank_checks={} \
             byte_roundtrip_docs={}",
            ev.identity.tokenizer_sha256,
            ev.identity.config_sha256,
            ev.identity.vocab_sha256,
            ev.identity.implementation,
            ev.identity.implementation_version,
            ev.identity.implementation_sha256,
            ev.wall_sec,
            ev.content_hashes_verified,
            ev.boundary_rank_checks,
            ev.byte_roundtrip_docs
        );
        eprintln!(
            "TOKEN_BUILD_MODE_A_EVIDENCE {}",
            serde_json::to_string(&ev.to_json())?
        );
        mode_a_evidence = Some(ev);
        mode_a_sequences = Some(sequences);
    }

    // Resume: journal must exist with matching plan (foreign plan refuses).
    let journal = parse_journal(&journal_path)?;
    let resume = resume_candidates(&journal, &plan_hash, &shard_dir_rows, &scratch)?;
    if journal.is_none() || !journal_path.exists() {
        append_journal(
            &journal_path,
            &json!({
                "phase": "planned",
                "plan_sha256": plan_hash,
                "shard_count": shard_count,
                "n_symbols_total": n_symbols_total,
                "input_mode_id": input_mode_id,
                "policy": tier1.policy_name(),
                "threads": a.threads,
            }),
        )?;
    }

    let mut scratch_shards: Vec<ScratchShard> = Vec::with_capacity(plan.len());
    for (sid, shard_plan) in plan.iter().enumerate() {
        let c_name = format!("shard_{sid:05}.c_table.bin");
        let w_name = format!("shard_{sid:05}.wavelet.bin");
        let sa_name = format!("shard_{sid:05}.sa_samples.bin");
        let c_path = scratch.path(&c_name);
        let w_path = scratch.path(&w_name);
        let sa_path = scratch.path(&sa_name);
        if let Some(r) = resume.get(&(sid as u32)) {
            let c = r.members.get("c_table").unwrap();
            let w = r.members.get("wavelet").unwrap();
            let sa = r.members.get("sa_samples").unwrap();
            scratch_shards.push(ScratchShard {
                c_path: c.0.clone(),
                w_path: w.0.clone(),
                sa_path: sa.0.clone(),
                c_bytes: c.1,
                c_sha: c.2,
                w_bytes: w.1,
                w_sha: w.2,
                sa_bytes: sa.1,
                sa_sha: sa.2,
            });
            eprintln!(
                "TOKEN_BUILD_SHARD shard={sid} source=resume doc_count={} token_count={} \
                 n_symbols={} c_bytes={} wavelet_bytes={} sa_bytes={}",
                shard_plan.doc_count,
                shard_plan.token_count,
                shard_plan.n_symbols,
                c.1,
                w.1,
                sa.1
            );
            continue;
        }
        let t_seq = Instant::now();
        let s = if let Some(seqs) = &mode_a_sequences {
            seqs[sid].clone()
        } else {
            build_shard_sequence(&tier1, shard_plan)?
        };
        let seq_ms = t_seq.elapsed().as_secs_f64() * 1e3;
        let t_sa = Instant::now();
        let r: Vec<u32> = s.iter().rev().copied().collect();
        let (bwt, sa_r) = build_cyclic_bwt(&r)?;
        verify_bwt_inversion(&bwt, &s)?;
        drop(r);
        drop(s);
        let sa_ms = t_sa.elapsed().as_secs_f64() * 1e3;
        let t_core = Instant::now();
        let c_bytes = build_c_table_member(sid as u32, shard_plan.n_symbols, &bwt)?;
        let w_bytes = build_wavelet_member(sid as u32, shard_plan.n_symbols, &bwt)?;
        let sa_bytes = build_sa_samples_member(sid as u32, shard_plan.n_symbols, &sa_r)?;
        drop(sa_r);
        drop(bwt);
        let core_ms = t_core.elapsed().as_secs_f64() * 1e3;
        let c_sha = sha256_bytes(&c_bytes);
        let w_sha = sha256_bytes(&w_bytes);
        let sa_sha = sha256_bytes(&sa_bytes);
        let c_len = c_bytes.len() as u64;
        let w_len = w_bytes.len() as u64;
        let sa_len = sa_bytes.len() as u64;
        atomic_write_file(&c_path, &c_bytes)?;
        atomic_write_file(&w_path, &w_bytes)?;
        atomic_write_file(&sa_path, &sa_bytes)?;
        drop(c_bytes);
        drop(w_bytes);
        drop(sa_bytes);
        let members_json = json!({
            "c_table": {"file": c_name, "bytes": c_len, "sha256": bytes32_to_hex(&c_sha)},
            "wavelet": {"file": w_name, "bytes": w_len, "sha256": bytes32_to_hex(&w_sha)},
            "sa_samples": {"file": sa_name, "bytes": sa_len, "sha256": bytes32_to_hex(&sa_sha)},
        });
        append_journal(
            &journal_path,
            &json!({
                "phase": "shard_written",
                "plan_sha256": plan_hash,
                "shard_id": sid,
                "members": members_json,
            }),
        )?;
        // Verify the just-written scratch members before journaling verified.
        verify_scratch_shard_files(
            &c_path,
            &w_path,
            &sa_path,
            sid as u32,
            &shard_dir_rows[sid],
        )?;
        append_journal(
            &journal_path,
            &json!({
                "phase": "shard_verified",
                "plan_sha256": plan_hash,
                "shard_id": sid,
                "members": members_json,
            }),
        )?;
        eprintln!(
            "TOKEN_BUILD_SHARD shard={sid} source=built doc_count={} token_count={} \
             n_symbols={} seq_ms={seq_ms:.2} sa_bwt_ms={sa_ms:.2} core_ms={core_ms:.2} \
             c_bytes={c_len} wavelet_bytes={w_len} sa_bytes={sa_len}",
            shard_plan.doc_count,
            shard_plan.token_count,
            shard_plan.n_symbols,
        );
        scratch_shards.push(ScratchShard {
            c_path,
            w_path,
            sa_path,
            c_bytes: c_len,
            c_sha,
            w_bytes: w_len,
            w_sha,
            sa_bytes: sa_len,
            sa_sha,
        });
    }

    // Build docs/shard_dir members and manifest.
    let docs_bytes = build_docs_member(&docs_rows, token_count);
    let docs_sha = sha256_bytes(&docs_bytes);
    let shard_dir_bytes = build_shard_dir_member(&shard_dir_rows);
    let shard_dir_sha = sha256_bytes(&shard_dir_bytes);

    let policy_name = tier1.policy_name().to_string();
    let (policy_id, policy_ok) = match policy_name.as_str() {
        POLICY_A3 => (POLICY_ID_A3, true),
        POLICY_A10 => (POLICY_ID_A10, true),
        _ => (0, false),
    };
    ensure!(
        policy_ok,
        "TOKEN_INDEX_IDENTITY_MISMATCH: unsupported tier1 policy {policy_name:?}"
    );
    let hex32 = |v: &str, what: &str| -> Result<String> {
        let _ = hex_to_bytes32(v, what)?;
        Ok(v.to_string())
    };
    let tier1_manifest_hex = hex32(tier1.manifest_sha256(), "tier1_manifest_sha256")?;
    let tokenizer_hex = hex32(tier1.tokenizer_sha256(), "tokenizer_sha256")?;
    let container_hex = hex32(tier1.container_sha256(), "container_sha256")?;
    let raw_hex = hex32(tier1.raw_sha256(), "raw_sha256")?;
    let m15_hex = hex32(tier1.m15_sha256(), "m15_sha256")?;
    let seps_hex = hex32(tier1.seps_sha256(), "seps_sha256")?;
    let token_stream_hex = hex32(tier1.token_id_stream_sha256(), "token_id_stream_sha256")?;
    let docs_hex = hex32(tier1.docs_sha256(), "docs_sha256")?;
    let counts_hex = hex32(tier1.token_counts_sha256(), "token_counts_sha256")?;
    let meta_hex_opt: Option<String> = match tier1.meta_sha256() {
        Some(m) => Some(hex32(m, "meta_sha256")?),
        None => None,
    };
    let identity = XstkIdentity {
        tier1_manifest_sha256: hex_to_bytes32(&tier1_manifest_hex, "tier1_manifest_sha256")?,
        tokenizer_sha256: hex_to_bytes32(&tokenizer_hex, "tokenizer_sha256")?,
        container_sha256: hex_to_bytes32(&container_hex, "container_sha256")?,
        raw_sha256: hex_to_bytes32(&raw_hex, "raw_sha256")?,
        m15_sha256: hex_to_bytes32(&m15_hex, "m15_sha256")?,
        seps_sha256: hex_to_bytes32(&seps_hex, "seps_sha256")?,
        meta_sha256: match &meta_hex_opt {
            Some(m) => hex_to_bytes32(m, "meta_sha256")?,
            None => [0u8; 32],
        },
        token_id_stream_sha256: hex_to_bytes32(&token_stream_hex, "token_id_stream_sha256")?,
        docs_sha256: hex_to_bytes32(&docs_hex, "docs_sha256")?,
        token_counts_sha256: hex_to_bytes32(&counts_hex, "token_counts_sha256")?,
    };

    // Member receipts (all members except the manifest itself).
    let mut receipts = Map::new();
    receipts.insert(
        "docs".to_string(),
        json!({"bytes": docs_bytes.len() as u64, "sha256": bytes32_to_hex(&docs_sha)}),
    );
    receipts.insert(
        "shard_dir".to_string(),
        json!({"bytes": shard_dir_bytes.len() as u64, "sha256": bytes32_to_hex(&shard_dir_sha)}),
    );
    let mut shard_plan_json = Vec::with_capacity(plan.len());
    for (s, sc) in plan.iter().zip(scratch_shards.iter()) {
        let (c_name, w_name, sa_name) = (
            member_name(shard_member_id(s.shard_id, 0)).unwrap(),
            member_name(shard_member_id(s.shard_id, 1)).unwrap(),
            member_name(shard_member_id(s.shard_id, 2)).unwrap(),
        );
        receipts.insert(
            c_name.clone(),
            json!({"bytes": sc.c_bytes, "sha256": bytes32_to_hex(&sc.c_sha)}),
        );
        receipts.insert(
            w_name.clone(),
            json!({"bytes": sc.w_bytes, "sha256": bytes32_to_hex(&sc.w_sha)}),
        );
        receipts.insert(
            sa_name.clone(),
            json!({"bytes": sc.sa_bytes, "sha256": bytes32_to_hex(&sc.sa_sha)}),
        );
        shard_plan_json.push(json!({
            "shard_id": s.shard_id,
            "doc_start": s.doc_start,
            "doc_count": s.doc_count,
            "token_start": s.token_start,
            "token_count": s.token_count,
            "n_symbols": s.n_symbols,
            "virtual_base": s.virtual_base,
            "separator_count": s.separator_count,
            "terminator_count": s.terminator_count,
            "chi": Value::Null,
            "members": {
                "c_table": {"bytes": sc.c_bytes, "sha256": bytes32_to_hex(&sc.c_sha)},
                "wavelet": {"bytes": sc.w_bytes, "sha256": bytes32_to_hex(&sc.w_sha)},
                "sa_samples": {"bytes": sc.sa_bytes, "sha256": bytes32_to_hex(&sc.sa_sha)},
            },
        }));
    }
    let receipts_value = Value::Object(receipts);
    let checksum = sha256_hex(canonical_json(&receipts_value).as_bytes());

    let tokenizer_block = if let Some(ev) = &mode_a_evidence {
        let tid = &ev.identity;
        json!({
            "path_basename": basename(&tid.tokenizer_json_path),
            "config_basename": basename(&tid.tokenizer_config_path),
            "sha256": tid.tokenizer_sha256,
            "vocab_sha256": tid.vocab_sha256,
            "vocab_size": tid.vocab_size,
            "config_sha256": tid.config_sha256,
            "implementation": tid.implementation,
            "implementation_version": tid.implementation_version,
            "implementation_features": tid.implementation_features,
            "implementation_kind": tid.implementation_kind,
            "implementation_sha256": tid.implementation_sha256,
            "model_type": tid.model_type,
            "model_size": tier1.tokenizer_model_size(),
            "special_token_policy": tid.special_token_policy.to_json(),
        })
    } else {
        json!({
            "path_basename": basename(tier1.tokenizer_path()),
            "sha256": tokenizer_hex.clone(),
            "vocab_sha256": tier1.tokenizer_vocab_sha256(),
            "vocab_size": tier1.vocab_size(),
            "config_sha256": Value::Null,
            "implementation": tier1.tokenizer_implementation(),
            "implementation_version": tier1.tokenizer_implementation_version(),
            "implementation_sha256": Value::Null,
            "model_size": tier1.tokenizer_model_size(),
            "special_token_policy": {
                "normalization": "none",
                "add_special_tokens": false,
                "byte_fallback": "exact byte-level decoder; tiling required",
                "eos_id": 100257,
                "pad_id": 100277,
                "boundary_id": 100278,
                "guard_id": 100279,
                "stored_in_stream": false,
                "eos_ordinary_content": true,
                "pad_ordinary_content": true,
            },
        })
    };
    let mode_a_validation = match &mode_a_evidence {
        None => Value::Null,
        Some(ev) => {
            let tid = &ev.identity;
            json!({
                "schema": "sxgc-arch-b-token-index-mode-a-validation-v1",
                "implementation_identity": {
                    "implementation": tid.implementation,
                    "implementation_version": tid.implementation_version,
                    "implementation_features": tid.implementation_features,
                    "implementation_kind": tid.implementation_kind,
                    "implementation_sha256": tid.implementation_sha256,
                    "source_file_sha256": tid.source_file_sha256,
                    "source_git_commit": tid.source_git_commit,
                    "compiled_artifact_sha256": tid.compiled_artifact_sha256,
                    "compiled_artifact_bytes": tid.compiled_artifact_bytes,
                },
                "tokenizer_sha256": ev.identity.tokenizer_sha256,
                "config_sha256": ev.identity.config_sha256,
                "vocab_sha256": ev.identity.vocab_sha256,
                "vocab_size": ev.identity.vocab_size,
                "model_type": ev.identity.model_type,
                "special_token_policy": ev.identity.special_token_policy.to_json(),
                "framing_policy": ev.framing_policy,
                "token_id_stream_sha256_recomputed": ev.token_id_stream_sha256_recomputed,
                "boundary_bitvector_sha256_recomputed": ev.boundary_bitvector_sha256_recomputed,
                "token_counts_sha256_recomputed": ev.token_counts_sha256_recomputed,
                "content_hashes_verified": ev.content_hashes_verified,
                "boundary_rank_checks": ev.boundary_rank_checks,
                "byte_roundtrip_docs": ev.byte_roundtrip_docs,
                "no_cross_document_token": ev.no_cross_document_token,
                "shards": ev.shards.iter().map(|s| s.to_json()).collect::<Vec<_>>(),
                "n_symbols_total": ev.n_symbols_total,
                "separator_count": ev.separator_count,
                "terminator_count": ev.terminator_count,
                "sequence_sha256": ev.sequence_sha256,
            })
        }
    };
    let manifest_value = json!({
        "schema": MANIFEST_SCHEMA,
        "format_version": 1,
        "header_bytes": HEADER_BYTES,
        "build_tool": {
            "name": "xsa token-build",
            "package_version": env!("CARGO_PKG_VERSION"),
            "lane": LANE,
        },
        "input_mode": input_mode_str,
        "input_mode_id": input_mode_id,
        "local_pipeline": {
            "same_machine": true,
            "cross_machine_transfer": false,
            "tier1_origin": "accepted_local",
            "validation_reference": validation_reference,
        },
        "tokenizer": tokenizer_block,
        "local_tier1_emit": Value::Null,
        "mode_a_validation": mode_a_validation,
        "policy": policy_name,
        "policy_id": policy_id,
        "symbol_policy": {
            "vocab_size": VOCAB_SIZE,
            "content_min": 0,
            "content_max": VOCAB_SIZE - 1,
            "sep_id": SEP_ID,
            "term_id": TERM_ID,
            "alphabet": ALPHABET,
        },
        "orientation": "reversed_shard_sequence_R_shard",
        "orientation_id": 1,
        "hash_id": 1,
        "wavelet_levels": WAVELET_LEVELS,
        "rank_block_bits": 512,
        "sa_stride": SA_STRIDE,
        "counts": {
            "doc_count": n_docs,
            "token_count": token_count,
            "shard_count": shard_count,
            "n_symbols_total": n_symbols_total,
            "separator_count": n_docs,
            "terminator_count": shard_count,
        },
        "header_identity": {
            "tier1_manifest_sha256": tier1_manifest_hex,
            "tokenizer_sha256": tokenizer_hex,
            "container_sha256": container_hex,
            "raw_sha256": raw_hex,
            "m15_sha256": m15_hex,
            "seps_sha256": seps_hex,
            "meta_sha256": meta_hex_opt,
            "token_id_stream_sha256": token_stream_hex,
            "docs_sha256": docs_hex,
            "token_counts_sha256": counts_hex,
        },
        "shard_plan": shard_plan_json,
        "members": receipts_value,
        "checksum": {
            "algorithm": "sha256",
            "over": "canonical JSON of member receipts (sorted keys, no spaces)",
            "value": checksum,
        },
    });
    let manifest_bytes = canonical_json(&manifest_value).into_bytes();

    // Pack the deterministic container into a .partial file.
    let partial_path = PathBuf::from(format!("{out_path_str}.partial"));
    let core = HeaderCore {
        policy_id,
        input_mode_id,
        doc_count: n_docs,
        token_count,
        shard_count,
        n_symbols_total,
        separator_count: n_docs,
        terminator_count: shard_count,
        identity: identity.clone(),
    };
    let mut members: Vec<WriteMember> = Vec::new();
    members.push(WriteMember {
        member_id: MEMBER_ID_MANIFEST,
        codec: CODEC_MANIFEST_JSON,
        count: 1,
        source: MemberSource::Bytes(manifest_bytes),
    });
    members.push(WriteMember {
        member_id: MEMBER_ID_DOCS,
        codec: CODEC_DOCS16,
        count: n_docs,
        source: MemberSource::Bytes(docs_bytes.clone()),
    });
    members.push(WriteMember {
        member_id: MEMBER_ID_SHARD_DIR,
        codec: CODEC_SHARD_DIR80,
        count: shard_count,
        source: MemberSource::Bytes(shard_dir_bytes.clone()),
    });
    for (s, sc) in plan.iter().zip(scratch_shards.iter()) {
        members.push(WriteMember {
            member_id: shard_member_id(s.shard_id, 0),
            codec: CODEC_C_TABLE,
            count: u64::from(ALPHABET) + 1,
            source: MemberSource::File(sc.c_path.clone()),
        });
        members.push(WriteMember {
            member_id: shard_member_id(s.shard_id, 1),
            codec: CODEC_WAVELET,
            count: WAVELET_LEVELS as u64,
            source: MemberSource::File(sc.w_path.clone()),
        });
        members.push(WriteMember {
            member_id: shard_member_id(s.shard_id, 2),
            codec: CODEC_SA_SAMPLES,
            count: (s.n_symbols + SA_STRIDE as u64 - 1) / SA_STRIDE as u64,
            source: MemberSource::File(sc.sa_path.clone()),
        });
    }
    let t_pack = Instant::now();
    let (file_bytes, packed_entries) = write_container(&partial_path, &core, members)?;
    let pack_ms = t_pack.elapsed().as_secs_f64() * 1e3;
    append_journal(
        &journal_path,
        &json!({
            "phase": "container_packed",
            "plan_sha256": plan_hash,
            "partial": partial_path.display().to_string(),
            "file_bytes": file_bytes,
            "members": packed_entries.len(),
        }),
    )?;

    // Fail-closed validation of the packed .partial container before publish.
    let t_val = Instant::now();
    let partial_str = partial_path.to_string_lossy().to_string();
    let idx = TokenIndex::open(&partial_str)?;
    idx.validate_identity(&tier1)?;
    let index_validation_ms = t_val.elapsed().as_secs_f64() * 1e3;
    drop(idx);

    // Pre/post bound input hashes: re-open Tier1 and require identical identity.
    let tier1_after = open_tier1(
        &manifest_path,
        &container_path,
        &raw_for_open,
        a.docs_map.as_deref(),
    )
    .map_err(|e| anyhow!("TOKEN_INDEX_INPUT_MUTATED: post-build Tier-1 revalidation failed: {e}"))?;
    let identity_after = identity_tuple(&tier1_after);
    ensure!(
        identity_before == identity_after,
        "TOKEN_INDEX_INPUT_MUTATED: bound Tier-1/index inputs changed during the build"
    );

    // Atomic publish without overwrite; then remove the .partial file.
    match std::fs::hard_link(&partial_path, &out_path) {
        Ok(()) => {}
        Err(e) => {
            if out_path.exists() {
                bail!("TOKEN_INDEX_OUTPUT_EXISTS: {out_path_str} already exists");
            }
            return Err(e).with_context(|| {
                format!("token-build: publish {} -> {out_path_str}", partial_path.display())
            });
        }
    }
    let _ = std::fs::remove_file(&partial_path);
    if let Ok(dirf) = File::open(out_parent) {
        let _ = dirf.sync_all();
    }
    let out_sha = sha256_file(&out_path)?.1;
    append_journal(
        &journal_path,
        &json!({
            "phase": "published",
            "plan_sha256": plan_hash,
            "out": out_path_str,
            "bytes": file_bytes,
            "sha256": bytes32_to_hex(&out_sha),
        }),
    )?;

    let scratch_peak_bytes: u64 = scratch_shards
        .iter()
        .map(|s| s.c_bytes + s.w_bytes + s.sa_bytes)
        .sum::<u64>()
        + docs_bytes.len() as u64
        + shard_dir_bytes.len() as u64;
    let wall_s = t0.elapsed().as_secs_f64();
    eprintln!(
        "TOKEN_BUILD_STATS out={} out_bytes={} out_sha256={} wall_s={wall_s:.3} \
         peak_rss_kb={} rss_start_kb={rss_start_kb} rss_end_kb={} threads={} \
         shards={} docs={} tokens={} n_symbols_total={} plan_sha256={plan_hash} \
         scratch_peak_bytes={scratch_peak_bytes} pack_ms={pack_ms:.2} \
         index_validation_ms={index_validation_ms:.2} loadavg={} tier1_open_ms={tier1_open_ms:.1} \
         input_mode={} policy={}",
        out_path_str,
        file_bytes,
        bytes32_to_hex(&out_sha),
        proc_status_kb("VmHWM:"),
        proc_status_kb("VmRSS:"),
        a.threads,
        shard_count,
        n_docs,
        token_count,
        n_symbols_total,
        loadavg(),
        input_mode_str,
        tier1.policy_name(),
    );
    println!(
        "xsa token-build: wrote {out_path_str} ({file_bytes} B, {shard_count} shard(s), \
         {n_docs} docs, {token_count} tokens, {n_symbols_total} symbols)"
    );

    scratch.cleanup_created();
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn local_path_guard_refuses_remote_schemes() {
        assert!(ensure_local_path("/tmp/foo", "input").is_ok());
        assert!(ensure_local_path("relative/path", "input").is_ok());
        let e = ensure_local_path("s3://bucket/key", "input").unwrap_err().to_string();
        assert!(e.contains("TOKEN_INDEX_NONLOCAL_INPUT_REFUSED"), "{e}");
        let e = ensure_local_path("//host/share/file", "input").unwrap_err().to_string();
        assert!(e.contains("TOKEN_INDEX_NONLOCAL_INPUT_REFUSED"), "{e}");
    }

    #[test]
    fn parse_args_modes_and_cross_mode_flags() {
        let base = vec![
            "--input-mode".to_string(),
            "tier1-sidecar".to_string(),
            "--tokenizer-sidecar".to_string(),
            "/tmp/m.json".to_string(),
            "-o".to_string(),
            "/tmp/o.xstk".to_string(),
        ];
        assert!(parse_args(&base).unwrap().is_some());
        let missing = vec!["-o".to_string(), "/tmp/o.xstk".to_string()];
        let e = parse_args(&missing).err().unwrap().to_string();
        assert!(e.contains("TOKEN_INDEX_INPUT_MODE_REQUIRED"), "{e}");
        let builtin_ok = vec![
            "--input-mode".to_string(),
            "builtin-tokenizer".to_string(),
            "--tokenizer".to_string(),
            "/tmp/t.json".to_string(),
            "--tokenizer-config".to_string(),
            "/tmp/c.json".to_string(),
            "--validate-against-tier1".to_string(),
            "/tmp/m.json".to_string(),
            "-o".to_string(),
            "/tmp/o.xstk".to_string(),
        ];
        let parsed = parse_args(&builtin_ok).unwrap().unwrap();
        assert_eq!(parsed.mode, InputKind::BuiltinTokenizer);
        let builtin_missing = vec![
            "--input-mode".to_string(),
            "builtin-tokenizer".to_string(),
            "-o".to_string(),
            "/tmp/o.xstk".to_string(),
        ];
        let e = parse_args(&builtin_missing).err().unwrap().to_string();
        assert!(e.contains("TOKEN_INDEX_TIER1_REFERENCE_REQUIRED"), "{e}");
        let both = vec![
            "--input-mode".to_string(),
            "tier1-sidecar".to_string(),
            "--input-mode".to_string(),
            "builtin-tokenizer".to_string(),
            "--tokenizer-sidecar".to_string(),
            "/tmp/m.json".to_string(),
            "-o".to_string(),
            "/tmp/o.xstk".to_string(),
        ];
        let e = parse_args(&both).err().unwrap().to_string();
        assert!(e.contains("TOKEN_INDEX_INPUT_MODE_REQUIRED"), "{e}");
        let cross = vec![
            "--input-mode".to_string(),
            "tier1-sidecar".to_string(),
            "--tokenizer-sidecar".to_string(),
            "/tmp/m.json".to_string(),
            "--tokenizer".to_string(),
            "/tmp/t.json".to_string(),
            "-o".to_string(),
            "/tmp/o.xstk".to_string(),
        ];
        let e = parse_args(&cross).err().unwrap().to_string();
        assert!(e.contains("TOKEN_INDEX_INPUT_MODE_REQUIRED"), "{e}");
        let cross_a = vec![
            "--input-mode".to_string(),
            "builtin-tokenizer".to_string(),
            "--tokenizer-sidecar".to_string(),
            "/tmp/m.json".to_string(),
            "--tokenizer".to_string(),
            "/tmp/t.json".to_string(),
            "--tokenizer-config".to_string(),
            "/tmp/c.json".to_string(),
            "--validate-against-tier1".to_string(),
            "/tmp/m.json".to_string(),
            "-o".to_string(),
            "/tmp/o.xstk".to_string(),
        ];
        let e = parse_args(&cross_a).err().unwrap().to_string();
        assert!(e.contains("TOKEN_INDEX_INPUT_MODE_REQUIRED"), "{e}");
    }
}
