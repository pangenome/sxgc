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
    SA_STRIDE, SEP_ID, TERM_ID, VOCAB_SIZE, WAVELET_LEVELS, ALPHABET, SHARD_CAP,
};
use crate::token_index::{MANIFEST_SCHEMA, TokenIndex};
use crate::token_tokenizer::{
    validate_content_token_ids, validate_manifest_tokenizer_binding, BuiltinTokenizer,
    DirectDocsMap, ModeAValidationEvidence, Packed17BitHasher, ShardDocRange,
};
use anyhow::{anyhow, bail, ensure, Context, Result};
use serde_json::{json, Map, Value};
use std::collections::BTreeMap;
use std::fs::{File, OpenOptions};
use std::io::{Read, Write};
use std::os::unix::fs::FileExt;
use std::path::{Path, PathBuf};
use std::time::Instant;

const USAGE: &str = "xsa token-build (--input-mode tier1-sidecar --tokenizer-sidecar MANIFEST | \
--input-mode builtin-tokenizer --tokenizer TOKENIZER_JSON --tokenizer-config CONFIG_JSON \
--corpus RAW --docs-map DIR [--validate-against-tier1 MANIFEST]) \
-o OUT.xstk [--container C] [-T SCRATCH] [-j N]";

const LANE: &str = "W98";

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
        "builtin-tokenizer" | "builtin_tokenizer_local_direct"
        | "builtin_tokenizer_local_validated_against_tier1" => {
            if a.manifest.is_some() {
                bail!(
                    "TOKEN_INDEX_INPUT_MODE_REQUIRED: mode builtin-tokenizer refuses --tokenizer-sidecar/--tier1-manifest; use --corpus/--docs-map (and optional --validate-against-tier1)"
                );
            }
            if a.tokenizer_json.is_none() {
                bail!("TOKEN_INDEX_TIER1_REFERENCE_REQUIRED: mode builtin-tokenizer needs --tokenizer TOKENIZER_JSON");
            }
            if a.tokenizer_config.is_none() {
                bail!("TOKEN_INDEX_TIER1_REFERENCE_REQUIRED: mode builtin-tokenizer needs --tokenizer-config CONFIG_JSON");
            }
            // Direct mode requires local raw corpus + docs map; an optional
            // sidecar validation reference may supply their bound paths when
            // the explicit flags are omitted, but the direct path never reads
            // the sidecar token stream for construction.
            if a.validate_against_tier1.is_none() {
                if a.corpus.is_none() {
                    bail!("TOKEN_INDEX_RAW_CORPUS_REQUIRED: mode builtin-tokenizer direct build needs --corpus RAW");
                }
                if a.docs_map.is_none() {
                    bail!("TOKEN_INDEX_DOCS_MAP_REQUIRED: mode builtin-tokenizer direct build needs --docs-map DIR");
                }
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

fn read_raw_at(file: &File, mut buf: &mut [u8], mut offset: u64, label: &str) -> Result<()> {
    while !buf.is_empty() {
        let n = file
            .read_at(buf, offset)
            .with_context(|| format!("{label}: read at offset {offset}"))?;
        if n == 0 {
            bail!(
                "{label}: short read at offset {offset} ({} bytes still needed)",
                buf.len()
            );
        }
        offset += n as u64;
        buf = &mut buf[n..];
    }
    Ok(())
}

/// Build and write one verified shard's core scratch members from an exact
/// virtual `S_s` sequence (content IDs, SEP after every doc, one TERM).
fn build_shard_from_sequence(
    scratch: &Scratch,
    journal_path: &Path,
    plan_hash: Option<&str>,
    shard_plan: &ShardPlan,
    s: Vec<u32>,
) -> Result<(ScratchShard, f64, f64)> {
    let sid = shard_plan.shard_id;
    let c_name = format!("shard_{sid:05}.c_table.bin");
    let w_name = format!("shard_{sid:05}.wavelet.bin");
    let sa_name = format!("shard_{sid:05}.sa_samples.bin");
    let c_path = scratch.path(&c_name);
    let w_path = scratch.path(&w_name);
    let sa_path = scratch.path(&sa_name);
    ensure!(
        s.len() as u64 == shard_plan.n_symbols,
        "TOKEN_INDEX_SHARD_DIR_MISMATCH: shard {sid} S_s length {} != planned {}",
        s.len(),
        shard_plan.n_symbols
    );
    let t_sa = Instant::now();
    let r: Vec<u32> = s.iter().rev().copied().collect();
    let (bwt, sa_r) = build_cyclic_bwt(&r)?;
    verify_bwt_inversion(&bwt, &s)?;
    drop(r);
    drop(s);
    let sa_ms = t_sa.elapsed().as_secs_f64() * 1e3;
    let t_core = Instant::now();
    let c_bytes = build_c_table_member(sid, shard_plan.n_symbols, &bwt)?;
    let w_bytes = build_wavelet_member(sid, shard_plan.n_symbols, &bwt)?;
    let sa_bytes = build_sa_samples_member(sid, shard_plan.n_symbols, &sa_r)?;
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
        journal_path,
        &json!({
            "phase": "shard_written",
            "plan_sha256": plan_hash,
            "shard_id": sid,
            "members": members_json,
        }),
    )?;
    let row = ShardDirRow {
        doc_start: shard_plan.doc_start,
        doc_count: shard_plan.doc_count,
        token_start: shard_plan.token_start,
        token_count: shard_plan.token_count,
        n_symbols: shard_plan.n_symbols,
        virtual_base: shard_plan.virtual_base,
        separator_count: shard_plan.separator_count,
        terminator_count: shard_plan.terminator_count,
        c_table_member_id: shard_member_id(sid, 0),
        wavelet_member_id: shard_member_id(sid, 1),
        sa_member_id: shard_member_id(sid, 2),
    };
    verify_scratch_shard_files(&c_path, &w_path, &sa_path, sid, &row)?;
    append_journal(
        journal_path,
        &json!({
            "phase": "shard_verified",
            "plan_sha256": plan_hash,
            "shard_id": sid,
            "members": members_json,
        }),
    )?;
    Ok((
        ScratchShard {
            c_path,
            w_path,
            sa_path,
            c_bytes: c_len,
            c_sha,
            w_bytes: w_len,
            w_sha,
            sa_bytes: sa_len,
            sa_sha,
        },
        sa_ms,
        core_ms,
    ))
}

struct CurrentShard {
    doc_start: u64,
    doc_count: u64,
    token_start: u64,
    token_count: u64,
    seq: Vec<u32>,
}

/// Online, bounded, one-shard-at-a-time shard assembler for the direct
/// tokenizer path. `push_doc` greedily fills the current document-disjoint
/// shard up to the `2^30` symbol cap and builds/drops it as soon as the next
/// document would overflow; only one shard's `S_s` is ever retained.
struct DirectShardStreamer<'a> {
    scratch: &'a Scratch,
    journal_path: &'a Path,
    plan_hash: Option<&'a str>,
    plan: Vec<ShardPlan>,
    shards: Vec<ScratchShard>,
    sequence_sha256: Vec<String>,
    cur: Option<CurrentShard>,
    next_virtual_base: u64,
    total_token_count: u64,
    shard_seq_ms: Vec<f64>,
}

impl<'a> DirectShardStreamer<'a> {
    fn new(scratch: &'a Scratch, journal_path: &'a Path, plan_hash: Option<&'a str>) -> Self {
        Self {
            scratch,
            journal_path,
            plan_hash,
            plan: Vec::new(),
            shards: Vec::new(),
            sequence_sha256: Vec::new(),
            cur: None,
            next_virtual_base: 0,
            total_token_count: 0,
            shard_seq_ms: Vec::new(),
        }
    }

    fn push_doc(&mut self, doc_id: u64, ids: &[u32]) -> Result<()> {
        validate_content_token_ids(ids)?;
        let count = ids.len() as u64;
        if count + 2 > SHARD_CAP {
            bail!(
                "TOKEN_INDEX_DOC_EXCEEDS_SHARD_CAP: doc {doc_id} tokens={count} + SEP + TERM exceeds 2^30"
            );
        }
        if let Some(cur) = &self.cur {
            // `cur.seq.len() + 1` reserves the shard's single TERM.
            if cur.seq.len() as u64 + 1 + count + 1 > SHARD_CAP {
                self.finish_current(0)?;
            }
        }
        if self.cur.is_none() {
            self.cur = Some(CurrentShard {
                doc_start: doc_id,
                doc_count: 0,
                token_start: self.total_token_count,
                token_count: 0,
                seq: Vec::new(),
            });
        }
        let cur = self.cur.as_mut().expect("current shard");
        ensure!(
            cur.doc_start + cur.doc_count == doc_id,
            "TOKEN_INDEX_SHARD_DIR_MISMATCH: streaming shard doc cursor {} != doc {doc_id}",
            cur.doc_start + cur.doc_count
        );
        cur.seq.extend_from_slice(ids);
        cur.seq.push(SEP_ID);
        cur.doc_count += 1;
        cur.token_count += count;
        self.total_token_count += count;
        Ok(())
    }

    fn finish_current(&mut self, _next_doc: u64) -> Result<()> {
        let Some(mut cur) = self.cur.take() else {
            return Ok(());
        };
        cur.seq.push(TERM_ID);
        let n_symbols = cur.seq.len() as u64;
        ensure!(
            n_symbols <= SHARD_CAP,
            "TOKEN_INDEX_SHARD_DIR_MISMATCH: shard {} exceeds 2^30 symbols",
            self.plan.len()
        );
        let shard_id = self.plan.len() as u32;
        let plan = ShardPlan {
            shard_id,
            doc_start: cur.doc_start,
            doc_count: cur.doc_count,
            token_start: cur.token_start,
            token_count: cur.token_count,
            n_symbols,
            virtual_base: self.next_virtual_base,
            separator_count: cur.doc_count,
            terminator_count: 1,
        };
        self.next_virtual_base = self
            .next_virtual_base
            .checked_add(n_symbols)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_SHARD_DIR_MISMATCH: virtual_base overflow"))?;
        let seq_sha = sha256_u32le(&cur.seq);
        let t_seq = Instant::now();
        let (sc, sa_ms, core_ms) =
            build_shard_from_sequence(self.scratch, self.journal_path, self.plan_hash, &plan, cur.seq)?;
        let seq_ms = t_seq.elapsed().as_secs_f64() * 1e3;
        eprintln!(
            "TOKEN_BUILD_SHARD shard={shard_id} source=stream doc_count={} token_count={} \
             n_symbols={} seq_ms={seq_ms:.2} sa_bwt_ms={sa_ms:.2} core_ms={core_ms:.2} \
             c_bytes={} wavelet_bytes={} sa_bytes={}",
            plan.doc_count,
            plan.token_count,
            plan.n_symbols,
            sc.c_bytes,
            sc.w_bytes,
            sc.sa_bytes
        );
        self.sequence_sha256.push(seq_sha);
        self.shard_seq_ms.push(seq_ms);
        self.plan.push(plan);
        self.shards.push(sc);
        Ok(())
    }

    fn finish(mut self) -> Result<(Vec<ShardPlan>, Vec<ScratchShard>, Vec<String>, u64)> {
        self.finish_current(u64::MAX)?;
        Ok((
            self.plan,
            self.shards,
            self.sequence_sha256,
            self.total_token_count,
        ))
    }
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
    let out_path_str = a.out.clone().unwrap();
    let is_builtin = a.mode == InputKind::BuiltinTokenizer;
    let validation_manifest = if is_builtin {
        a.validate_against_tier1.clone()
    } else {
        None
    };
    let sidecar_manifest_path: Option<String> = match a.mode {
        InputKind::Tier1Sidecar => a.manifest.clone(),
        InputKind::BuiltinTokenizer => validation_manifest.clone(),
    };
    let manifest_arg_label = if a.mode == InputKind::BuiltinTokenizer {
        "--validate-against-tier1"
    } else {
        "--tokenizer-sidecar"
    };

    // ------------------------------------------------- path and mode preflight
    ensure_local_path(&out_path_str, "-o output")?;
    if let Some(m) = &sidecar_manifest_path {
        ensure_local_path(m, manifest_arg_label)?;
        ensure!(
            Path::new(m).is_file(),
            "TOKEN_INDEX_TIER1_REFERENCE_REQUIRED: {manifest_arg_label} {m} does not exist"
        );
    }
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
    if a.container.is_some() {
        ensure_local_path(a.container.as_deref().unwrap(), "--container")?;
    }

    let sidecar_manifest_json: Option<Value> = match &sidecar_manifest_path {
        Some(p) => Some(load_manifest_json(p)?),
        None => None,
    };

    let mut container_for_binding: Option<String> = None;
    let mut container_for_open: Option<String> = None;
    let raw_path: String;
    let docs_map_dir: Option<String>;

    if a.mode == InputKind::Tier1Sidecar {
        let mj = sidecar_manifest_json.as_ref().unwrap();
        let container_from_manifest =
            manifest_bound_path(mj, "/container/path", "container.path")?;
        ensure_local_path(&container_from_manifest, "container")?;
        let container_path = match &a.container {
            Some(c) => {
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
        container_for_open = Some(container_path.clone());
        container_for_binding = Some(container_path);
        let rp = manifest_bound_path(mj, "/raw_corpus/path", "raw_corpus.path")?;
        ensure_local_path(&rp, "raw_corpus")?;
        raw_path = a.corpus.clone().unwrap_or(rp);
        docs_map_dir = a.docs_map.clone();
    } else {
        // Direct builtin-tokenizer mode: raw corpus + docs map are the
        // required local inputs. When an optional validation sidecar is
        // supplied, omitted --corpus/--docs-map fall back to the sidecar
        // manifest's bound local paths (never to its token stream).
        let mj_opt = sidecar_manifest_json.as_ref();
        let raw = match &a.corpus {
            Some(c) => c.clone(),
            None => {
                let mj = mj_opt.ok_or_else(|| {
                    anyhow!("TOKEN_INDEX_RAW_CORPUS_REQUIRED: mode builtin-tokenizer direct build needs --corpus RAW")
                })?;
                manifest_bound_path(mj, "/raw_corpus/path", "raw_corpus.path")?
            }
        };
        ensure_local_path(&raw, "raw_corpus")?;
        ensure!(
            Path::new(&raw).is_file(),
            "TOKEN_INDEX_RAW_CORPUS_REQUIRED: raw corpus {raw} does not exist"
        );
        let dm = match &a.docs_map {
            Some(d) => d.clone(),
            None => {
                let mj = mj_opt.ok_or_else(|| {
                    anyhow!("TOKEN_INDEX_DOCS_MAP_REQUIRED: mode builtin-tokenizer direct build needs --docs-map DIR")
                })?;
                manifest_bound_path(mj, "/map/path", "map.path")?
            }
        };
        ensure_local_path(&dm, "--docs-map")?;
        let dm_path = Path::new(&dm);
        let dm_dir = if dm_path.is_file() {
            dm_path
                .parent()
                .filter(|p| !p.as_os_str().is_empty())
                .map(|p| p.to_string_lossy().into_owned())
                .unwrap_or_else(|| dm.clone())
        } else {
            dm.clone()
        };
        raw_path = raw;
        docs_map_dir = Some(dm_dir);

        if let Some(c) = &a.container {
            ensure!(
                Path::new(c).is_file(),
                "token-build: --container {c} does not exist"
            );
            if let Some(mj) = mj_opt {
                let c_from = manifest_bound_path(mj, "/container/path", "container.path")?;
                let c_canon = std::fs::canonicalize(c).unwrap_or_else(|_| PathBuf::from(c));
                let m_canon = std::fs::canonicalize(&c_from)
                    .unwrap_or_else(|_| PathBuf::from(&c_from));
                ensure!(
                    c_canon == m_canon,
                    "TOKEN_INDEX_IDENTITY_MISMATCH: --container assertion {c} disagrees with validation sidecar container {c_from}"
                );
            }
            container_for_binding = Some(c.clone());
            container_for_open = Some(c.clone());
        } else if let Some(mj) = mj_opt {
            let c = manifest_bound_path(mj, "/container/path", "container.path")?;
            container_for_open = Some(c.clone());
            container_for_binding = Some(c);
        }
    }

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
    if let Some(mj) = &sidecar_manifest_json {
        collect_bound_paths(mj, &mut bound_paths);
    }
    if let Some(m) = &sidecar_manifest_path {
        bound_paths.push(m.clone());
    }
    bound_paths.push(raw_path.clone());
    if let Some(d) = &docs_map_dir {
        let dp = Path::new(d);
        bound_paths.push(d.clone());
        bound_paths.push(dp.join("seps.bin").to_string_lossy().into_owned());
        bound_paths.push(dp.join("meta.bin").to_string_lossy().into_owned());
    }
    if let Some(t) = &a.tokenizer_json {
        bound_paths.push(t.clone());
    }
    if let Some(t) = &a.tokenizer_config {
        bound_paths.push(t.clone());
    }
    if let Some(c) = &container_for_binding {
        bound_paths.push(c.clone());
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

    // ------------------------------------------------------------ shared state
    let mut tier1_opt: Option<Tier1> = None;
    let mut builtin_opt: Option<BuiltinTokenizer> = None;
    let mut docs_map_opt: Option<DirectDocsMap> = None;
    let mut mode_a_evidence: Option<ModeAValidationEvidence> = None;
    let mut input_mode_id: u32;
    let mut input_mode_str: String;
    let mut mode_label: String;
    let mut validation_reference: String;
    let mut policy_name: String;
    let mut n_docs: u64 = 0;
    let mut token_count: u64 = 0;
    let mut docs_rows: Vec<DocRow> = Vec::new();
    let mut plan: Vec<ShardPlan> = Vec::new();
    let mut scratch_shards: Vec<ScratchShard> = Vec::new();
    let mut identity_before_tier1: Option<Vec<String>> = None;
    let mut direct_input_pre: Vec<(String, String, u64, [u8; 32])> = Vec::new();
    let mut direct_stream_sha: Option<String> = None;
    let mut direct_counts_sha: Option<String> = None;
    let mut direct_raw_sha: Option<String> = None;
    let mut direct_raw_bytes: Option<u64> = None;
    let mut tier1_open_ms = 0.0f64;

    if a.mode == InputKind::Tier1Sidecar {
        let manifest_path = sidecar_manifest_path.clone().unwrap();
        let container_path = container_for_open.clone().unwrap();
        let tier1 = open_tier1(
            &manifest_path,
            &container_path,
            &raw_path,
            a.docs_map.as_deref(),
        )?;
        let identity_before = identity_tuple(&tier1);
        tier1_open_ms = t0.elapsed().as_secs_f64() * 1e3;
        n_docs = tier1.n_docs();
        token_count = tier1.total_tokens();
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
        plan = plan_shards(&token_counts)?;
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
            "TOKEN_BUILD_OPEN source=tier1_sidecar_local manifest={} container={} policy={} \
             tier1_manifest_sha256={} tokenizer_sha256={} docs={} tokens={} \
             tier1_open_ms={tier1_open_ms:.1}",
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
                    "input_mode_id": INPUT_MODE_TIER1_SIDECAR,
                    "policy": tier1.policy_name(),
                    "threads": a.threads,
                }),
            )?;
        }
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
            let s = build_shard_sequence(&tier1, shard_plan)?;
            let seq_ms = t_seq.elapsed().as_secs_f64() * 1e3;
            let n_symbols = shard_plan.n_symbols;
            let (c_bytes, w_bytes, sa_bytes) = {
                let (sc, sa_ms, core_ms) =
                    build_shard_from_sequence(&scratch, &journal_path, Some(&plan_hash), shard_plan, s)?;
                eprintln!(
                    "TOKEN_BUILD_SHARD shard={sid} source=built doc_count={} token_count={} \
                     n_symbols={n_symbols} seq_ms={seq_ms:.2} sa_bwt_ms={sa_ms:.2} core_ms={core_ms:.2} \
                     c_bytes={} wavelet_bytes={} sa_bytes={}",
                    shard_plan.doc_count,
                    shard_plan.token_count,
                    sc.c_bytes,
                    sc.w_bytes,
                    sc.sa_bytes
                );
                (sc.c_bytes, sc.w_bytes, sc.sa_bytes)
            };
            let _ = (c_bytes, w_bytes, sa_bytes);
            // Reuse the scratch files just verified by build_shard_from_sequence.
            let c_path = scratch.path(&format!("shard_{sid:05}.c_table.bin"));
            let w_path = scratch.path(&format!("shard_{sid:05}.wavelet.bin"));
            let sa_path = scratch.path(&format!("shard_{sid:05}.sa_samples.bin"));
            let (c_len, c_sha) = sha256_file(&c_path)?;
            let (w_len, w_sha) = sha256_file(&w_path)?;
            let (sa_len, sa_sha) = sha256_file(&sa_path)?;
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
        input_mode_id = INPUT_MODE_TIER1_SIDECAR;
        input_mode_str = INPUT_MODE_TIER1.to_string();
        mode_label = INPUT_MODE_TIER1.to_string();
        validation_reference = "tier1_sidecar_local:Tier1::open".to_string();
        policy_name = tier1.policy_name().to_string();
        identity_before_tier1 = Some(identity_before);
        tier1_opt = Some(tier1);
    } else {
        // ------------------------------------------------ mode (a): built-in tokenizer
        let tok_json = a.tokenizer_json.as_deref().unwrap();
        let tok_cfg = a.tokenizer_config.as_deref().unwrap();
        let builtin = BuiltinTokenizer::open(Path::new(tok_json), Path::new(tok_cfg))?;
        let dm_dir = docs_map_dir.as_deref().unwrap();
        let docs_map = DirectDocsMap::open(Path::new(&raw_path), Path::new(dm_dir))?;
        let raw_canon = std::fs::canonicalize(&raw_path).unwrap_or_else(|_| PathBuf::from(&raw_path));
        let (raw_bytes, raw_sha_arr) = sha256_file(&raw_canon)?;
        let raw_sha = bytes32_to_hex(&raw_sha_arr);
        direct_raw_sha = Some(raw_sha.clone());
        direct_raw_bytes = Some(raw_bytes);
        direct_input_pre.push((
            "raw_corpus".to_string(),
            raw_canon.to_string_lossy().into_owned(),
            raw_bytes,
            raw_sha_arr,
        ));
        for (label, path) in [
            ("tokenizer_json", PathBuf::from(&builtin.identity().tokenizer_json_path)),
            (
                "tokenizer_config",
                PathBuf::from(&builtin.identity().tokenizer_config_path),
            ),
            ("seps", PathBuf::from(&docs_map.seps_path)),
        ] {
            let (b, s) = sha256_file(&path)?;
            direct_input_pre.push((label.to_string(), path.to_string_lossy().into_owned(), b, s));
        }
        if let Some(mp) = &docs_map.meta_path {
            let (b, s) = sha256_file(Path::new(mp))?;
            direct_input_pre.push(("meta".to_string(), mp.clone(), b, s));
        }
        let mut container_binding_json = Value::Null;
        if let Some(cp) = &container_for_binding {
            let c_canon = std::fs::canonicalize(cp).unwrap_or_else(|_| PathBuf::from(cp));
            let (b, s) = sha256_file(&c_canon)?;
            direct_input_pre.push((
                "container".to_string(),
                c_canon.to_string_lossy().into_owned(),
                b,
                s,
            ));
            container_binding_json = json!({
                "path": c_canon.to_string_lossy().into_owned(),
                "bytes": b,
                "sha256": bytes32_to_hex(&s),
            });
        }

        if let Some(manifest_path) = validation_manifest.clone() {
            // Optional verification against an accepted local Tier-1 sidecar:
            // the build still tokenizes the direct raw corpus + docs map; the
            // sidecar is only a read-only exact reference.
            let mj = sidecar_manifest_json.as_ref().unwrap();
            validate_manifest_tokenizer_binding(builtin.identity(), mj)?;
            let container_path = container_for_open.clone().unwrap();
            let tier1 = open_tier1(
                &manifest_path,
                &container_path,
                &raw_path,
                docs_map_dir.as_deref(),
            )?;
            tier1_open_ms = t0.elapsed().as_secs_f64() * 1e3;
            // Bind direct docs map/raw/tokenizer exactly to the sidecar.
            ensure!(
                docs_map.policy == tier1.policy_name()
                    && docs_map.doc_count == tier1.n_docs()
                    && docs_map.text_len == tier1.text_len(),
                "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: docs-map policy/doc_count/text_len disagrees with validation sidecar"
            );
            ensure!(
                docs_map.seps_sha256 == tier1.seps_sha256()
                    && docs_map.meta_sha256.as_deref() == tier1.meta_sha256()
                    && raw_sha == tier1.raw_sha256()
                    && builtin.identity().tokenizer_sha256 == tier1.tokenizer_sha256(),
                "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: direct raw/docs-map/tokenizer hashes disagree with validation sidecar"
            );
            n_docs = tier1.n_docs();
            token_count = tier1.total_tokens();
            let mut token_counts: Vec<u32> = Vec::with_capacity(n_docs as usize);
            let mut running = 0u64;
            for d in 0..n_docs {
                let info = tier1.doc_info(d)?;
                ensure!(
                    info.token_first == running,
                    "TOKEN_INDEX_DOCS_INVALID: doc {d} token_first {} != running {running}",
                    info.token_first
                );
                let di = d as usize;
                ensure!(
                    docs_map.content_start[di] == info.content_start
                        && docs_map.content_end[di] == info.content_end,
                    "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: doc {d} direct intervals [{}, {}) disagree with validation sidecar [{}, {})",
                    docs_map.content_start[di],
                    docs_map.content_end[di],
                    info.content_start,
                    info.content_end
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
            plan = plan_shards(&token_counts)?;
            let plan_hash = plan_sha256(&plan);
            let ranges: Vec<ShardDocRange> = plan
                .iter()
                .map(|s| ShardDocRange {
                    doc_start: s.doc_start,
                    doc_count: s.doc_count,
                })
                .collect();
            let mut streamer =
                DirectShardStreamer::new(&scratch, &journal_path, Some(plan_hash.as_str()));
            let ev = builtin.validate_against_tier1(
                Path::new(&manifest_path),
                Some(Path::new(&raw_path)),
                &tier1,
                &ranges,
                |out| streamer.push_doc(out.doc_id, out.ids),
            )?;
            let (stream_plan, stream_shards, stream_seq_shas, stream_tokens) = streamer.finish()?;
            ensure!(
                stream_tokens == token_count && stream_plan == plan,
                "TOKEN_INDEX_TOKENIZER_MISMATCH: streaming shard plan disagrees with sidecar plan"
            );
            ensure!(
                ev.shards.len() == stream_plan.len()
                    && ev.shards.iter().zip(stream_plan.iter()).zip(stream_seq_shas.iter()).all(
                        |((sh, sp), sha)| sh.shard_id == u64::from(sp.shard_id)
                            && sh.doc_count == sp.doc_count
                            && sh.token_count == sp.token_count
                            && sh.n_symbols == sp.n_symbols
                            && &sh.sequence_sha256 == sha
                    ),
                "TOKEN_INDEX_TOKENIZER_MISMATCH: streaming shard digests disagree with ShardSequenceBuilder"
            );
            direct_stream_sha = Some(ev.token_id_stream_sha256_recomputed.clone());
            direct_counts_sha = Some(ev.token_counts_sha256_recomputed.clone());
            eprintln!(
                "TOKEN_BUILD_DIRECT raw={} raw_sha256={} docs_map={} seps_sha256={} meta_sha256={} \
                 policy={} tokenizer_sha256={} config_sha256={} vocab_sha256={} validation_sidecar={}",
                raw_canon.display(),
                raw_sha,
                dm_dir,
                docs_map.seps_sha256,
                docs_map.meta_sha256.as_deref().unwrap_or("none"),
                docs_map.policy,
                builtin.identity().tokenizer_sha256,
                builtin.identity().config_sha256,
                builtin.identity().vocab_sha256,
                manifest_path
            );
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
            scratch_shards = stream_shards;
            input_mode_id = INPUT_MODE_BUILTIN_TOKENIZER;
            input_mode_str = INPUT_MODE_BUILTIN.to_string();
            mode_label = "builtin_tokenizer_local_validated_against_tier1".to_string();
            validation_reference =
                "builtin_tokenizer_local_validated_against_tier1:validate_against_tier1".to_string();
            policy_name = tier1.policy_name().to_string();
            identity_before_tier1 = Some(identity_tuple(&tier1));
            mode_a_evidence = Some(ev);
            tier1_opt = Some(tier1);
        } else {
            // Sidecar-free direct streaming build: tokenize local raw docs,
            // greedily fill/finalize one document-disjoint 2^30 shard at a
            // time, and never retain all shard sequences.
            let n = docs_map.doc_count;
            let mut raw_file = File::open(&raw_canon)
                .with_context(|| format!("raw corpus: open {}", raw_canon.display()))?;
            let mut doc_buf: Vec<u8> = Vec::new();
            let mut ids_hasher = Packed17BitHasher::new();
            let mut counts_hasher = sha2::Sha256::new();
            use sha2::Digest;
            let mut running = 0u64;
            let mut streamer = DirectShardStreamer::new(&scratch, &journal_path, None);
            let t_tok = Instant::now();
            docs_rows.reserve(n as usize);
            for doc_id in 0..n {
                let start = docs_map.content_start[doc_id as usize];
                let end = docs_map.content_end[doc_id as usize];
                let len = end - start;
                doc_buf.resize(len as usize, 0);
                if len > 0 {
                    read_raw_at(&raw_file, &mut doc_buf, start, "raw doc content")?;
                }
                let tokenized = builtin.tokenize_bytes(&doc_buf[..len as usize])?;
                validate_content_token_ids(&tokenized.ids)?;
                let tok_count = u32::try_from(tokenized.ids.len())
                    .map_err(|_| anyhow!("TOKEN_INDEX_INVALID_TOKEN_ID: doc {doc_id} token count exceeds u32"))?;
                for &id in &tokenized.ids {
                    ids_hasher.push(id)?;
                }
                counts_hasher.update(tok_count.to_le_bytes());
                docs_rows.push(DocRow {
                    token_first_global: running,
                    token_count: tok_count,
                    empty: tok_count == 0,
                });
                streamer.push_doc(doc_id, &tokenized.ids)?;
                running += u64::from(tok_count);
            }
            let tokenize_ms = t_tok.elapsed().as_secs_f64() * 1e3;
            let (stream_plan, stream_shards, _seq_shas, stream_tokens) = streamer.finish()?;
            ensure!(
                !stream_plan.is_empty(),
                "token-build: empty document corpus is not supported"
            );
            ensure!(
                stream_tokens == running,
                "TOKEN_INDEX_DOCS_INVALID: streamed tokens {stream_tokens} != doc sum {running}"
            );
            n_docs = n;
            token_count = running;
            plan = stream_plan;
            scratch_shards = stream_shards;
            let stream_hex = ids_hasher.finish();
            let counts_digest: [u8; 32] = counts_hasher.finalize().into();
            let counts_hex = bytes32_to_hex(&counts_digest);
            direct_stream_sha = Some(stream_hex.clone());
            direct_counts_sha = Some(counts_hex.clone());
            let plan_hash = plan_sha256(&plan);
            append_journal(
                &journal_path,
                &json!({
                    "phase": "planned",
                    "plan_mode": "streaming_online",
                    "plan_sha256": plan_hash,
                    "shard_count": plan.len(),
                    "n_symbols_total": plan.iter().map(|s| s.n_symbols).sum::<u64>(),
                    "input_mode_id": INPUT_MODE_BUILTIN_TOKENIZER,
                    "policy": docs_map.policy,
                    "threads": a.threads,
                }),
            )?;
            eprintln!(
                "TOKEN_BUILD_OPEN source={} raw={} raw_sha256={} docs_map={} seps_sha256={} \
                 meta_sha256={} policy={} tokenizer_sha256={} config_sha256={} vocab_sha256={} \
                 implementation={} implementation_version={} implementation_sha256={} docs={} tokens={}",
                "builtin_tokenizer_local_direct",
                raw_canon.display(),
                raw_sha,
                dm_dir,
                docs_map.seps_sha256,
                docs_map.meta_sha256.as_deref().unwrap_or("none"),
                docs_map.policy,
                builtin.identity().tokenizer_sha256,
                builtin.identity().config_sha256,
                builtin.identity().vocab_sha256,
                builtin.identity().implementation,
                builtin.identity().implementation_version,
                builtin.identity().implementation_sha256,
                n,
                token_count
            );
            eprintln!(
                "TOKEN_BUILD_PLAN shards={} docs={} tokens={} n_symbols_total={} plan_sha256={plan_hash} \
                 virtual_bases={} plan_mode=streaming_online",
                plan.len(),
                n,
                token_count,
                plan.iter().map(|s| s.n_symbols).sum::<u64>(),
                plan.iter()
                    .map(|s| format!("{}:{}", s.shard_id, s.virtual_base))
                    .collect::<Vec<_>>()
                    .join(",")
            );
            eprintln!(
                "TOKEN_BUILD_DIRECT_TOKENIZE docs={} content_bytes={} tokens={} tokenize_ms={tokenize_ms:.2} \
                 token_id_stream_sha256={stream_hex} token_counts_sha256={counts_hex}",
                n,
                raw_bytes,
                token_count
            );
            input_mode_id = INPUT_MODE_BUILTIN_TOKENIZER;
            input_mode_str = "builtin_tokenizer_local_direct".to_string();
            mode_label = "builtin_tokenizer_local_direct".to_string();
            validation_reference =
                "builtin_tokenizer_local_direct:streaming_builtin_tokenizer".to_string();
            policy_name = docs_map.policy.clone();
        }
        // keep the direct binding inputs for manifest/query; tokenizer identity
        // stays owned by builtin_opt until manifest construction.
        docs_map_opt = Some(docs_map);
        builtin_opt = Some(builtin);
        // Save container binding JSON via a temporary side channel: we build
        // direct_binding at manifest time; store container json in a thread-local
        // free way by attaching to docs_map? Recompute below from container_for_binding.
        let _ = container_binding_json;
    }

    // ------------------------------------------------- shard directory rows etc.
    let plan_hash = plan_sha256(&plan);
    let shard_count = plan.len() as u64;
    let n_symbols_total: u64 = plan.iter().map(|s| s.n_symbols).sum();
    ensure!(
        n_symbols_total == token_count + n_docs + shard_count,
        "TOKEN_INDEX_SHARD_DIR_MISMATCH: n_symbols_total formula mismatch"
    );
    ensure!(
        scratch_shards.len() == plan.len(),
        "TOKEN_INDEX_SHARD_DIR_MISMATCH: scratch shard count {} != plan {}",
        scratch_shards.len(),
        plan.len()
    );
    let max_shard_symbols = plan.iter().map(|s| s.n_symbols).max().unwrap_or(0);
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

    let docs_bytes = build_docs_member(&docs_rows, token_count);
    let docs_sha = sha256_bytes(&docs_bytes);
    let shard_dir_bytes = build_shard_dir_member(&shard_dir_rows);
    let shard_dir_sha = sha256_bytes(&shard_dir_bytes);

    // --------------------------------------------------------- identity binding
    let hex32 = |v: &str, what: &str| -> Result<String> {
        let _ = hex_to_bytes32(v, what)?;
        Ok(v.to_string())
    };
    let (policy_id, policy_name_for_header) = match policy_name.as_str() {
        POLICY_A3 => (POLICY_ID_A3, policy_name.clone()),
        POLICY_A10 => (POLICY_ID_A10, policy_name.clone()),
        _ => bail!("TOKEN_INDEX_IDENTITY_MISMATCH: unsupported policy {policy_name:?}"),
    };
    let _ = policy_name_for_header;

    let identity: XstkIdentity;
    let identity_hex: Value;
    if let Some(tier1) = &tier1_opt {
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
        identity = XstkIdentity {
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
        identity_hex = json!({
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
        });
    } else {
        let builtin = builtin_opt.as_ref().expect("builtin tokenizer");
        let docs_map = docs_map_opt.as_ref().expect("direct docs map");
        let raw_hex = direct_raw_sha.clone().unwrap();
        let tokenizer_hex = builtin.identity().tokenizer_sha256.clone();
        let stream_hex = direct_stream_sha.clone().unwrap();
        let counts_hex = direct_counts_sha.clone().unwrap();
        let docs_hex = bytes32_to_hex(&docs_sha);
        let (container_hex, _container_bytes) = if let Some(cp) = &container_for_binding {
            let c_canon = std::fs::canonicalize(cp).unwrap_or_else(|_| PathBuf::from(cp));
            let (b, s) = sha256_file(&c_canon)?;
            (bytes32_to_hex(&s), b)
        } else {
            ("0".repeat(64), 0u64)
        };
        let meta_hex_opt = docs_map.meta_sha256.clone();
        identity = XstkIdentity {
            tier1_manifest_sha256: [0u8; 32],
            tokenizer_sha256: hex_to_bytes32(&tokenizer_hex, "tokenizer_sha256")?,
            container_sha256: hex_to_bytes32(&container_hex, "container_sha256")?,
            raw_sha256: hex_to_bytes32(&raw_hex, "raw_sha256")?,
            m15_sha256: [0u8; 32],
            seps_sha256: hex_to_bytes32(&docs_map.seps_sha256, "seps_sha256")?,
            meta_sha256: match &meta_hex_opt {
                Some(m) => hex_to_bytes32(m, "meta_sha256")?,
                None => [0u8; 32],
            },
            token_id_stream_sha256: hex_to_bytes32(&stream_hex, "token_id_stream_sha256")?,
            docs_sha256: docs_sha,
            token_counts_sha256: hex_to_bytes32(&counts_hex, "token_counts_sha256")?,
        };
        identity_hex = json!({
            "tier1_manifest_sha256": "0".repeat(64),
            "tokenizer_sha256": tokenizer_hex,
            "container_sha256": container_hex,
            "raw_sha256": raw_hex,
            "m15_sha256": "0".repeat(64),
            "seps_sha256": docs_map.seps_sha256,
            "meta_sha256": meta_hex_opt,
            "token_id_stream_sha256": stream_hex,
            "docs_sha256": docs_hex,
            "token_counts_sha256": counts_hex,
        });
    }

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

    // --------------------------------------------------------- manifest blocks
    let tokenizer_block = if let Some(builtin) = &builtin_opt {
        let tid = builtin.identity();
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
            "model_size": tier1_opt
                .as_ref()
                .and_then(|t| t.tokenizer_model_size())
                .map(str::to_string),
            "special_token_policy": tid.special_token_policy.to_json(),
        })
    } else {
        let tier1 = tier1_opt.as_ref().expect("tier1 sidecar");
        json!({
            "path_basename": basename(tier1.tokenizer_path()),
            "sha256": tier1.tokenizer_sha256(),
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
    let direct_binding = if let Some(builtin) = &builtin_opt {
        let tid = builtin.identity();
        let docs_map = docs_map_opt.as_ref().expect("direct docs map");
        let raw_canon = std::fs::canonicalize(&raw_path)
            .unwrap_or_else(|_| PathBuf::from(&raw_path));
        let container_binding = match &container_for_binding {
            Some(cp) => {
                if let Some(tier1) = &tier1_opt {
                    let c_canon = std::fs::canonicalize(cp)
                        .unwrap_or_else(|_| PathBuf::from(cp));
                    let bytes = std::fs::metadata(&c_canon)
                        .map(|m| m.len())
                        .unwrap_or(0);
                    json!({
                        "path": c_canon.to_string_lossy().into_owned(),
                        "bytes": bytes,
                        "sha256": tier1.container_sha256(),
                    })
                } else {
                    let c_canon = std::fs::canonicalize(cp)
                        .unwrap_or_else(|_| PathBuf::from(cp));
                    let (bytes, sha) = sha256_file(&c_canon)?;
                    json!({
                        "path": c_canon.to_string_lossy().into_owned(),
                        "bytes": bytes,
                        "sha256": bytes32_to_hex(&sha),
                    })
                }
            }
            None => Value::Null,
        };
        let stream_hex = direct_stream_sha
            .clone()
            .or_else(|| {
                identity_hex
                    .get("token_id_stream_sha256")
                    .and_then(Value::as_str)
                    .map(str::to_string)
            })
            .unwrap();
        let counts_hex = direct_counts_sha
            .clone()
            .or_else(|| {
                identity_hex
                    .get("token_counts_sha256")
                    .and_then(Value::as_str)
                    .map(str::to_string)
            })
            .unwrap();
        json!({
            "schema": "sxgc-arch-b-token-index-direct-binding-v1",
            "raw_corpus": {
                "path": raw_canon.to_string_lossy().into_owned(),
                "bytes": direct_raw_bytes.unwrap_or(0),
                "sha256": direct_raw_sha.clone().unwrap_or_default(),
            },
            "container": container_binding,
            "docs_map": {
                "seps_path": docs_map.seps_path,
                "seps_bytes": docs_map.seps_bytes,
                "seps_sha256": docs_map.seps_sha256,
                "meta_path": docs_map.meta_path,
                "meta_bytes": docs_map.meta_bytes,
                "meta_sha256": docs_map.meta_sha256,
                "doc_count": docs_map.doc_count,
                "corpus_bytes": docs_map.text_len,
                "policy": docs_map.policy,
                "policy_id": docs_map.policy_id(),
                "last_partial_tail": docs_map.last_partial_tail,
                "separator_count": docs_map.doc_count,
                "terminator_count": shard_count,
            },
            "tokenizer": {
                "path": tid.tokenizer_json_path,
                "sha256": tid.tokenizer_sha256,
                "bytes": tid.tokenizer_bytes,
                "config_path": tid.tokenizer_config_path,
                "config_sha256": tid.config_sha256,
                "config_bytes": tid.config_bytes,
                "vocab_sha256": tid.vocab_sha256,
                "vocab_size": tid.vocab_size,
                "model_type": tid.model_type,
                "implementation": tid.implementation,
                "implementation_version": tid.implementation_version,
                "implementation_features": tid.implementation_features,
                "implementation_kind": tid.implementation_kind,
                "implementation_sha256": tid.implementation_sha256,
                "source_file_sha256": tid.source_file_sha256,
                "source_git_commit": tid.source_git_commit,
                "compiled_artifact_sha256": tid.compiled_artifact_sha256,
                "compiled_artifact_bytes": tid.compiled_artifact_bytes,
                "special_token_policy": tid.special_token_policy.to_json(),
            },
            "docs_policy": {
                "policy": docs_map.policy,
                "policy_id": docs_map.policy_id(),
                "doc_count": docs_map.doc_count,
                "token_count": token_count,
                "separator_count": docs_map.doc_count,
                "terminator_count": shard_count,
                "separator_byte": 30,
                "last_partial_tail": true,
            },
            "token_id_stream_sha256_recomputed": stream_hex,
            "token_counts_sha256_recomputed": counts_hex,
            "docs_sha256": identity_hex.get("docs_sha256").and_then(Value::as_str).unwrap_or(""),
            "docs_member_sha256": bytes32_to_hex(&docs_sha),
        })
    } else {
        Value::Null
    };
    let lane = LANE;
    let manifest_value = json!({
        "schema": MANIFEST_SCHEMA,
        "format_version": 1,
        "header_bytes": HEADER_BYTES,
        "build_tool": {
            "name": "xsa token-build",
            "package_version": env!("CARGO_PKG_VERSION"),
            "lane": lane,
        },
        "input_mode": input_mode_str,
        "input_mode_id": input_mode_id,
        "local_pipeline": {
            "same_machine": true,
            "cross_machine_transfer": false,
            "tier1_origin": if tier1_opt.is_some() { "accepted_local" } else { "local_direct_tokenization" },
            "validation_reference": validation_reference,
        },
        "tokenizer": tokenizer_block,
        "direct_binding": direct_binding,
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
        "header_identity": identity_hex,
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
    if let Some(tier1) = &tier1_opt {
        idx.validate_identity(tier1)?;
    }
    let index_validation_ms = t_val.elapsed().as_secs_f64() * 1e3;
    drop(idx);

    // Pre/post bound input identity: no mutation.
    if let Some(tier1) = &tier1_opt {
        let manifest_path = sidecar_manifest_path.clone().unwrap();
        let container_path = container_for_open.clone().unwrap();
        let tier1_after = open_tier1(
            &manifest_path,
            &container_path,
            &raw_path,
            docs_map_dir.as_deref(),
        )
        .map_err(|e| anyhow!("TOKEN_INDEX_INPUT_MUTATED: post-build Tier-1 revalidation failed: {e}"))?;
        let identity_after = identity_tuple(&tier1_after);
        ensure!(
            identity_before_tier1.as_ref().unwrap() == &identity_after,
            "TOKEN_INDEX_INPUT_MUTATED: bound Tier-1/index inputs changed during the build"
        );
        ensure!(
            identity_token_stream(&identity) == tier1.token_id_stream_sha256(),
            "TOKEN_INDEX_INPUT_MUTATED: identity drift on tier-1 token stream"
        );
    }
    if builtin_opt.is_some() {
        for (label, path, bytes_pre, sha_pre) in &direct_input_pre {
            let (bytes_post, sha_post) = sha256_file(Path::new(path))?;
            ensure!(
                *bytes_pre == bytes_post && *sha_pre == sha_post,
                "TOKEN_INDEX_INPUT_MUTATED: bound direct input {label} {path} changed during the build (pre {}/{bytes_pre}B, post {}/{bytes_post}B)",
                bytes32_to_hex(sha_pre),
                bytes32_to_hex(&sha_post)
            );
        }
    }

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
         shards={} docs={} tokens={} n_symbols_total={} max_shard_symbols={max_shard_symbols} \
         plan_sha256={plan_hash} scratch_peak_bytes={scratch_peak_bytes} pack_ms={pack_ms:.2} \
         index_validation_ms={index_validation_ms:.2} loadavg={} tier1_open_ms={tier1_open_ms:.1} \
         input_mode={} policy={} streaming_per_shard=true",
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
        policy_name,
    );
    println!(
        "xsa token-build: wrote {out_path_str} ({file_bytes} B, {shard_count} shard(s), \
         {n_docs} docs, {token_count} tokens, {n_symbols_total} symbols)"
    );

    scratch.cleanup_created();
    Ok(())
}

fn identity_token_stream(identity: &XstkIdentity) -> String {
    bytes32_to_hex(&identity.token_id_stream_sha256)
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
