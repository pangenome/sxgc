//! `xsa token-build`: local same-machine global XSTK3 token-space index builder.
//!
//! The build consumes one global SymbolTape (content token IDs + SEP after
//! every document including empty documents + one global TERM at the
//! complete-corpus end), runs the generic PFP parse recursion/lift and shared
//! owned-offset prefix-radix expansion (`symbol_expansion`), builds one global
//! reversed-cyclic BWT/wavelet/FM/C/SA index, and atomically publishes one
//! XSTK3 v3 container (XSTK3 v3 contract, 248 B span_binding).  There is no sharded
//! direct-SA path, no per-shard terminator, no codec chooser and no fallback.
//! Historical sharded XSTK1 files are refused by the reader by name.

use crate::bounded::{DocsSpoolWriter, PackedTape, PackedTapeWriter, S1ParallelPlan};
use crate::docstarts::{DocStarts, M15};
use crate::qlite::Reader;
use crate::symbol_expansion::{
    build_generic_global_index, packed_tape_sequence_sha256, write_q_ids_from_packed_with_term,
    SymbolTape, TOKEN_VIRTUAL_END_ALPHABET,
};
use crate::symbol_boundary::{
    encode_token_virtual_end_content, token_virtual_end_tape_from_spool, TOKEN_VIRTUAL_END_CODE,
};
use crate::tier1::Tier1;
use crate::token_tokenizer::{
    validate_content_token_ids, validate_manifest_tokenizer_binding, BuiltinTokenizer,
    BuiltinTokenizerLane, DirectDocsMap, ModeAValidationEvidence, Packed17BitHasher,
};
use crate::xstk3::{
    bytes32_to_hex, hex_to_bytes32, policy_id_from_name, write_xstk3_file, SpanBindingInput,
    Xstk3Identity, Xstk3Index, Xstk3WriteRequest, BOUNDARY_POLICY, INPUT_MODE_BUILTIN_DIRECT,
    INPUT_MODE_BUILTIN_VALIDATED, INPUT_MODE_TIER1_SIDECAR, INTERNAL_CONTENT_MAX,
    INTERNAL_END_CODE, INTERNAL_SIGMA, INTERNAL_SYMBOL_BIAS, WORD_BITS,
};
use anyhow::{anyhow, bail, ensure, Context, Result};
use serde_json::{json, Map, Value};
use sha2::Digest;
use std::collections::BTreeMap;
use std::fs::{File, OpenOptions};
use std::io::{Read, Write};
use std::os::unix::fs::FileExt;
use std::path::{Path, PathBuf};
use std::sync::{Condvar, Mutex};
use std::time::Instant;

const USAGE: &str = "xsa token-build (--input-mode tier1-sidecar --tokenizer-sidecar MANIFEST | \
--input-mode builtin-tokenizer --tokenizer TOKENIZER_JSON --tokenizer-config CONFIG_JSON \
--corpus RAW --docs-map DIR [--limit-bytes N] [--validate-against-tier1 MANIFEST]) \
-o OUT.xstk3 [--container C] [-T SCRATCH] [-j N] [--exec-range-ranks N]";

const LANE: &str = "W104";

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
    limit_bytes: Option<u64>,
    emit_tier1: Option<String>,
    refresh_tier1: Option<String>,
    exec_range_ranks: u64,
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
        limit_bytes: None,
        emit_tier1: None,
        refresh_tier1: None,
        exec_range_ranks: 0,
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
            "--exec-range-ranks" => {
                let v = next_arg(args, &mut i, "--exec-range-ranks")?;
                a.exec_range_ranks = v
                    .parse::<u64>()
                    .with_context(|| format!("token-build: --exec-range-ranks needs a nonnegative integer, got {v:?}"))?;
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
            "--limit-bytes" => {
                let v = next_arg(args, &mut i, "--limit-bytes")?;
                let n = v.parse::<u64>().map_err(|_| {
                    anyhow!(
                        "TOKEN_INDEX_LIMIT_BYTES_REFUSED: --limit-bytes needs a positive byte count, got {v:?}"
                    )
                })?;
                ensure!(
                    n >= 1 && n <= (1u64 << 43) - 1,
                    "TOKEN_INDEX_LIMIT_BYTES_REFUSED: --limit-bytes {n} outside 1..={}",
                    (1u64 << 43) - 1
                );
                a.limit_bytes = Some(n);
            }
            "--emit-tier1" => {
                a.emit_tier1 = Some(next_arg(args, &mut i, "--emit-tier1")?);
            }
            "--refresh-tier1" => {
                a.refresh_tier1 = Some(next_arg(args, &mut i, "--refresh-tier1")?);
            }
            "--cap-profile" => {
                let name = next_arg(args, &mut i, "--cap-profile")?;
                bail!(
                    "TOKEN_INDEX_CAP_PROFILE_RETIRED: --cap-profile {name:?} is retired; the operator resource policy uses no fixed caps (physical disk fit + cgroup/RLIMIT enforcement, see docs/resource-policy.md)"
                );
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
            "TOKEN_INDEX_TIER1_EMIT_UNSUPPORTED: --emit-tier1/--refresh-tier1 are not part of XSTK3"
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
            if a.limit_bytes.is_some() {
                bail!(
                    "TOKEN_INDEX_LIMIT_BYTES_REFUSED: --limit-bytes is only valid with --input-mode builtin-tokenizer --corpus/--docs-map"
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
}

fn sha256_file(path: &Path) -> Result<(u64, [u8; 32])> {
    let mut f = File::open(path).with_context(|| format!("token-build: open {}", path.display()))?;
    let mut h = sha2::Sha256::new();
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

/// SHA-256 of exactly `bytes` leading bytes (`[0, bytes)`) of a local raw
/// file: the prefix extent hash for `--limit-bytes` builds/queries, without
/// reading the rest of a larger file.
pub(crate) fn sha256_file_prefix(path: &Path, bytes: u64) -> Result<(u64, [u8; 32])> {
    let mut f = File::open(path).with_context(|| format!("token-build: open {}", path.display()))?;
    let mut h = sha2::Sha256::new();
    let mut buf = vec![0u8; 1 << 20];
    let mut total = 0u64;
    let mut left = bytes;
    while left > 0 {
        let want = std::cmp::min(left, buf.len() as u64) as usize;
        let n = f.read(&mut buf[..want])?;
        if n == 0 {
            bail!(
                "token-build: raw corpus {} ended at {total} B, short of prefix extent {bytes} B",
                path.display()
            );
        }
        h.update(&buf[..n]);
        total += n as u64;
        left -= n as u64;
    }
    Ok((total, h.finalize().into()))
}

fn basename(path: &str) -> String {
    Path::new(path)
        .file_name()
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_else(|| path.to_string())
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

/// Read a document content interval into a lane-reused buffer.
fn read_raw_doc_into(file: &File, start: u64, end: u64, buf: &mut Vec<u8>) -> Result<()> {
    ensure!(end >= start, "TOKEN_INDEX_QUERY_INCONSISTENT: reversed doc interval");
    let len = (end - start) as usize;
    buf.clear();
    buf.resize(len, 0);
    let mut off = start;
    let mut done = 0usize;
    while done < len {
        let n = file
            .read_at(&mut buf[done..], off)
            .with_context(|| format!("raw corpus: read at {off}"))?;
        ensure!(
            n > 0,
            "TOKEN_INDEX_RAW_CORPUS_REQUIRED: raw corpus short read at {off}"
        );
        done += n;
        off += n as u64;
    }
    Ok(())
}

/// Charged S1 lane plan for a direct build: exact largest document interval
/// and total content bytes from the docs map, charged against `S1_RSS_CREDIT`
/// before any lane tokenizer clone or window buffer is allocated.
fn s1_parallel_plan(docs_map: &DirectDocsMap, threads: usize) -> Result<S1ParallelPlan> {
    let mut max_doc_bytes = 0u64;
    let mut total_bytes = 0u64;
    for d in 0..docs_map.doc_count as usize {
        let len = docs_map.content_end[d].saturating_sub(docs_map.content_start[d]);
        max_doc_bytes = max_doc_bytes.max(len);
        total_bytes = total_bytes.saturating_add(len);
    }
    crate::bounded::plan_s1_parallel(max_doc_bytes, total_bytes, threads as u64)
}

/// Observed S1 parallel front-end bounds (bounded-window evidence).
#[derive(Clone, Debug, Default, PartialEq, Eq)]
struct S1FrontEndStats {
    lanes: usize,
    emitted_docs: u64,
    max_window_bytes: u64,
    max_window_docs: u64,
    max_buffered_docs: u64,
    max_buffered_bytes: u64,
    max_in_flight_doc_bytes: u64,
}

/// Shared state of the bounded S1 front-end window.
struct S1FrontEndState {
    /// Admitted, not yet dispatched documents keyed `(doc_bytes, doc_id)`: the
    /// dispatcher takes the largest document that fits the in-flight byte
    /// budget (LPT), so a single huge document never stalls the tail.
    candidates: BTreeMap<(u64, u64), ()>,
    /// Admitted-not-emitted document bytes and count: the bounded lookahead.
    window_bytes: u64,
    window_docs: u64,
    /// Corpus bytes of documents currently tokenizing, bounded by
    /// `plan.in_flight_doc_budget_bytes`.
    in_flight_doc_bytes: u64,
    next_admit: u64,
    results: BTreeMap<u64, Vec<u32>>,
    buffered_docs: u64,
    buffered_bytes: u64,
    /// Smallest-ordinal document failure (deterministic first refusal).
    error: Option<(u64, anyhow::Error)>,
    /// Lane construction failure (no document ordinal).
    fatal: Option<anyhow::Error>,
    cancelled: bool,
    stats: S1FrontEndStats,
}

impl Default for S1FrontEndState {
    fn default() -> Self {
        Self {
            candidates: BTreeMap::new(),
            window_bytes: 0,
            window_docs: 0,
            in_flight_doc_bytes: 0,
            next_admit: 0,
            results: BTreeMap::new(),
            buffered_docs: 0,
            buffered_bytes: 0,
            error: None,
            fatal: None,
            cancelled: false,
            stats: S1FrontEndStats::default(),
        }
    }
}

/// Bounded parallel S1 tokenization front-end in one code path: `plan.lanes`
/// worker threads each own an independent tokenizer lane (`make_lane`) and one
/// reused document buffer; the calling thread admits documents into a bounded
/// lookahead window (`plan.window_bytes`, `plan.window_docs`), dispatches the
/// largest in-window document first, and emits completed token-ID vectors to
/// `emit` strictly in ascending document ordinal order.  Buffered out-of-order
/// results are bounded by the window; in-flight document transients are bounded
/// by the per-lane charge already checked against `S1_RSS_CREDIT`.  The first
/// failing document by ordinal is the deterministic refusal returned.
fn tokenize_documents_ordered<L, M, T, E>(
    plan: &S1ParallelPlan,
    raw_file: &File,
    docs_map: &DirectDocsMap,
    make_lane: M,
    tokenize: T,
    mut emit: E,
) -> Result<S1FrontEndStats>
where
    L: Send,
    M: Fn() -> Result<L> + Sync,
    T: Fn(&L, &[u8]) -> Result<Vec<u32>> + Sync,
    E: FnMut(u64, &[u32]) -> Result<()>,
{
    let n_docs = docs_map.doc_count;
    let lanes = plan.lanes.max(1) as usize;
    let doc_len = |d: u64| docs_map.content_end[d as usize] - docs_map.content_start[d as usize];
    let state = Mutex::new(S1FrontEndState::default());
    let work_cv = Condvar::new();
    let result_cv = Condvar::new();

    let outcome: Result<()> = std::thread::scope(|scope| {
        for _ in 0..lanes {
            scope.spawn(|| {
                let lane = match make_lane() {
                    Ok(l) => l,
                    Err(e) => {
                        let mut st = state.lock().unwrap();
                        if st.fatal.is_none() {
                            st.fatal = Some(e);
                        }
                        result_cv.notify_all();
                        work_cv.notify_all();
                        return;
                    }
                };
                let mut buf: Vec<u8> = Vec::new();
                loop {
                    let doc_id = {
                        let mut st = state.lock().unwrap();
                        loop {
                            if st.cancelled {
                                return;
                            }
                            // Largest admitted document that fits the remaining
                            // in-flight byte budget; the plan guarantees the
                            // budget covers `max_doc_bytes`, so with nothing in
                            // flight the largest candidate always fits.
                            let budget_left = plan
                                .in_flight_doc_budget_bytes
                                .saturating_sub(st.in_flight_doc_bytes);
                            let pick = st
                                .candidates
                                .range(..=(budget_left, u64::MAX))
                                .next_back()
                                .map(|(k, _)| *k);
                            if let Some(key) = pick {
                                st.candidates.remove(&key);
                                st.in_flight_doc_bytes += key.0;
                                st.stats.max_in_flight_doc_bytes =
                                    st.stats.max_in_flight_doc_bytes.max(st.in_flight_doc_bytes);
                                break key.1;
                            }
                            if st.next_admit >= n_docs && st.window_docs == 0 {
                                return;
                            }
                            st = work_cv.wait(st).unwrap();
                        }
                    };
                    let res = read_raw_doc_into(
                        raw_file,
                        docs_map.content_start[doc_id as usize],
                        docs_map.content_end[doc_id as usize],
                        &mut buf,
                    )
                    .and_then(|()| tokenize(&lane, &buf));
                    let mut st = state.lock().unwrap();
                    if st.cancelled {
                        return;
                    }
                    let doc_bytes = doc_len(doc_id);
                    st.in_flight_doc_bytes -= doc_bytes;
                    match res {
                        Ok(ids) => {
                            let bytes = (ids.len() as u64).saturating_mul(4);
                            if st.buffered_bytes + bytes > plan.window_id_credit_bytes {
                                // Declared window token-ID credit exceeded: fail
                                // closed at this document's ordinal rather than
                                // buffering past the charged bound.
                                let e = anyhow!(
                                    "TOKEN_INDEX_RSS_CREDIT_REFUSED: S1 window buffered token IDs {} + {} B > declared window credit {} B (doc {doc_id} density above the declared bound)",
                                    st.buffered_bytes,
                                    bytes,
                                    plan.window_id_credit_bytes
                                );
                                let earlier = st.error.as_ref().map_or(false, |(eid, _)| *eid <= doc_id);
                                if !earlier {
                                    st.error = Some((doc_id, e));
                                }
                            } else {
                                st.buffered_docs += 1;
                                st.buffered_bytes += bytes;
                                st.stats.max_buffered_docs = st.stats.max_buffered_docs.max(st.buffered_docs);
                                st.stats.max_buffered_bytes = st.stats.max_buffered_bytes.max(st.buffered_bytes);
                                st.results.insert(doc_id, ids);
                            }
                        }
                        Err(e) => {
                            let earlier = st.error.as_ref().map_or(false, |(eid, _)| *eid <= doc_id);
                            if !earlier {
                                st.error = Some((doc_id, e));
                            }
                        }
                    }
                    work_cv.notify_all();
                    result_cv.notify_all();
                }
            });
        }

        // Emitter: bounded admission + strict ordinal drain into `emit`.
        let mut next_emit = 0u64;
        loop {
            let (doc_id, ids) = {
                let mut st = state.lock().unwrap();
                if st.error.is_none() && st.fatal.is_none() {
                    while st.next_admit < n_docs && st.window_docs < plan.window_docs {
                        let len = doc_len(st.next_admit);
                        if st.window_docs > 0 && st.window_bytes + len > plan.window_bytes {
                            break;
                        }
                        let id = st.next_admit;
                        st.candidates.insert((len, id), ());
                        st.window_bytes += len;
                        st.window_docs += 1;
                        st.next_admit += 1;
                        st.stats.max_window_bytes = st.stats.max_window_bytes.max(st.window_bytes);
                        st.stats.max_window_docs = st.stats.max_window_docs.max(st.window_docs);
                    }
                    work_cv.notify_all();
                }
                loop {
                    if let Some(e) = st.fatal.take() {
                        st.cancelled = true;
                        work_cv.notify_all();
                        return Err(e);
                    }
                    if let Some((eid, _)) = &st.error {
                        if *eid == next_emit {
                            let (_, e) = st.error.take().unwrap();
                            st.cancelled = true;
                            work_cv.notify_all();
                            return Err(e);
                        }
                    }
                    if next_emit >= n_docs {
                        st.cancelled = true;
                        work_cv.notify_all();
                        return Ok(());
                    }
                    if let Some(ids) = st.results.remove(&next_emit) {
                        let len = doc_len(next_emit);
                        st.window_bytes -= len;
                        st.window_docs -= 1;
                        st.buffered_docs -= 1;
                        st.buffered_bytes -= (ids.len() as u64).saturating_mul(4);
                        break (next_emit, ids);
                    }
                    st = result_cv.wait(st).unwrap();
                }
            };
            if let Err(e) = emit(doc_id, &ids) {
                let mut st = state.lock().unwrap();
                st.cancelled = true;
                work_cv.notify_all();
                return Err(e);
            }
            next_emit += 1;
        }
    });
    outcome?;
    let mut stats = state.into_inner().unwrap().stats;
    stats.lanes = lanes;
    stats.emitted_docs = n_docs;
    Ok(stats)
}

/// The product sidecar-free direct front-end: parallel document tokenization
/// with per-lane pinned-tokenizer clones, emitted in exact document order.
fn tokenize_direct_parallel(
    raw_file: &File,
    docs_map: &DirectDocsMap,
    builtin: &BuiltinTokenizer,
    plan: &S1ParallelPlan,
    emit: impl FnMut(u64, &[u32]) -> Result<()>,
) -> Result<S1FrontEndStats> {
    tokenize_documents_ordered(
        plan,
        raw_file,
        docs_map,
        || Ok(builtin.lane()),
        |lane: &BuiltinTokenizerLane<'_>, buf: &[u8]| Ok(lane.tokenize_bytes(buf)?.ids),
        emit,
    )
}


/// S1 streaming front-end: one packed symbol tape (`S`, 3 B/symbol) plus a
/// docs-row spool written sequentially as documents are tokenized. No
/// corpus-proportional anonymous buffer is held; `finish` streams the reverse
/// `Q` pass, retires `S`, and returns the disk-backed `SymbolTape`.
struct ProductTapeSink {
    s_writer: PackedTapeWriter,
    docs_writer: DocsSpoolWriter,
    ids_hasher: Packed17BitHasher,
    running_tokens: u64,
    doc_count: u64,
}

struct ProductTapeParts {
    tape: SymbolTape,
    token_id_stream_sha256: String,
    token_counts_sha256: String,
    sequence_sha256: [u8; 32],
    token_count: u64,
    doc_count: u64,
}

impl ProductTapeSink {
    fn create(scratch_dir: &Path) -> Result<Self> {
        let s_path = scratch_dir.join("S.pak");
        let d_path = scratch_dir.join("docs.spool");
        Ok(Self {
            s_writer: PackedTape::create(
                &s_path,
                u64::from(TOKEN_VIRTUAL_END_ALPHABET.sigma),
                crate::bounded::packed_symbol_width(TOKEN_VIRTUAL_END_ALPHABET.word_bits),
                0,
            )?,
            docs_writer: DocsSpoolWriter::create(&d_path)?,
            ids_hasher: Packed17BitHasher::new(),
            running_tokens: 0,
            doc_count: 0,
        })
    }

    fn push_doc(&mut self, ids: &[u32], expect_count: Option<u32>) -> Result<u32> {
        validate_content_token_ids(ids)?;
        let tok_count = u32::try_from(ids.len()).map_err(|_| {
            anyhow!("TOKEN_INDEX_INVALID_TOKEN_ID: doc {} token count exceeds u32", self.doc_count)
        })?;
        if let Some(want) = expect_count {
            ensure!(
                want == tok_count,
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: doc {} token count {tok_count} != expected {want}",
                self.doc_count
            );
        }
        for &id in ids {
            self.ids_hasher.push(id)?;
            // XSTK3 virtual-END internal mapping: public content token t -> code t+1.
            self.s_writer.push(encode_token_virtual_end_content(id)?)?;
        }
        self.docs_writer
            .push(self.running_tokens, tok_count, tok_count == 0)?;
        self.running_tokens += u64::from(tok_count);
        self.doc_count += 1;
        Ok(tok_count)
    }

    fn finish(mut self, scratch_dir: &Path) -> Result<ProductTapeParts> {
        // XSTK3 stores one virtual END sentinel (code 0) at S[N-1]; no SEP/TERM
        // symbol is inserted anywhere in the content tape.
        self.s_writer.push(TOKEN_VIRTUAL_END_CODE)?;
        let s_path = self.s_writer.path.clone();
        let s_tape = self.s_writer.finish()?;
        let sequence_sha256 = packed_tape_sequence_sha256(&s_tape)?;
        let (spool, counts_sha) = self.docs_writer.finish()?;
        let token_id_stream_sha256 = self.ids_hasher.finish();
        let q_column = scratch_dir.join("Q.ids");
        write_q_ids_from_packed_with_term(
            &q_column,
            &s_tape,
            u64::from(TOKEN_VIRTUAL_END_ALPHABET.sigma),
            TOKEN_VIRTUAL_END_CODE,
        )?;
        drop(s_tape);
        let _ = std::fs::remove_file(&s_path);
        let (tape, _docs) = token_virtual_end_tape_from_spool(q_column, spool)?;
        Ok(ProductTapeParts {
            token_count: tape.token_count,
            doc_count: tape.doc_count,
            tape,
            token_id_stream_sha256,
            token_counts_sha256: crate::bounded::hex32(&counts_sha),
            sequence_sha256,
        })
    }
}

/// S0 charged-budget gate: charge the selected cap profile from the
/// projected or actual symbol count *before* any corpus-proportional allocation.
/// S0 resource projection and physical-fit check: project scratch/output and
/// declared workspaces before any corpus-proportional allocation, then require
/// actual free space on the target scratch/output filesystem(s) to clear the
/// documented 110% margin.  There are no fixed output/scratch/RSS/wall caps.
fn s0_budget_check(
    n: u64,
    docs: u64,
    workers: usize,
    scratch_dir: &Path,
    out_path: &Path,
    phase: &str,
) -> Result<crate::bounded::ResourceProjection> {
    let (m, k) = crate::bounded::projected_mk(n);
    let d = crate::bounded::check_resource_fit(
        n,
        docs,
        m,
        k,
        u64::from(TOKEN_VIRTUAL_END_ALPHABET.sigma),
        workers as u64,
        scratch_dir,
        out_path,
    )?;
    let declared_max_credit = d
        .stage_credits
        .iter()
        .map(|(_, credit)| *credit)
        .max()
        .unwrap_or(0);
    let free_min = d.scratch_free_bytes.min(d.output_free_bytes);
    eprintln!(
        "TOKEN_BUILD_BUDGET phase={phase} resource_policy={} s0_fit=true n={n} docs={docs} proj_m={m} proj_k={k} \
         output_projection_bytes={} scratch_peak_bytes={} peak_stage={} declared_max_stage_credit_bytes={} \
         projected_tree_rss_bytes={} projected_wall_s={} scratch_free_required_bytes={} output_free_required_bytes={} \
         scratch_free_bytes={} output_free_bytes={} free_safety_margin_pct={} free_required_bytes={} free_bytes={} \
         fixed_output_cap_bytes=none fixed_scratch_cap_bytes=none fixed_stage_rss_cap_bytes=none \
         fixed_tree_rss_cap_bytes=none fixed_wall_cap_s=none no_fixed_caps=true",
        d.policy,
        d.projected_output_bytes,
        d.ledger.peak,
        d.peak_stage,
        declared_max_credit,
        d.projected_tree_rss_bytes,
        d.projected_wall_s,
        d.scratch_free_bytes_required,
        d.output_free_bytes_required,
        d.scratch_free_bytes,
        d.output_free_bytes,
        crate::bounded::FREE_SPACE_SAFETY_MARGIN_PCT,
        d.free_bytes_required,
        free_min,
    );
    Ok(d)
}

fn hex_or_zero(v: Option<&str>, what: &str) -> Result<[u8; 32]> {
    match v {
        Some(s) => hex_to_bytes32(s, what),
        None => Ok([0u8; 32]),
    }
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
    if let Some(s) = a.scratch.as_deref() {
        ensure_local_path(s, "-T scratch")?;
    }
    if let Some(c) = a.corpus.as_deref() {
        ensure_local_path(c, "--corpus")?;
    }
    if let Some(d) = a.docs_map.as_deref() {
        ensure_local_path(d, "--docs-map")?;
    }
    if let Some(c) = a.container.as_deref() {
        ensure_local_path(c, "--container")?;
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
                c.clone()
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
                let m_canon = std::fs::canonicalize(&c_from).unwrap_or_else(|_| PathBuf::from(&c_from));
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
        if !sp.exists() {
            std::fs::create_dir_all(&sp)
                .with_context(|| format!("token-build: create scratch {s}"))?;
        }
        ensure!(
            sp.is_dir(),
            "token-build: -T scratch {s} exists and is not a directory"
        );
    }

    let scratch = match &a.scratch {
        Some(s) => Scratch {
            dir: PathBuf::from(s),
            _temp: None,
        },
        None => {
            let td = tempfile::Builder::new()
                .prefix(".xstk3-scratch-")
                .tempdir_in(out_parent)
                .with_context(|| {
                    format!("token-build: create local scratch in {}", out_parent.display())
                })?;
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
    let mut identity_before_tier1: Option<Vec<String>> = None;
    let mut direct_input_pre: Vec<(String, String, u64, [u8; 32], Option<u64>)> = Vec::new();
    let mut product_parts: Option<ProductTapeParts> = None;
    let mut input_mode_id: u32;
    let mut input_mode_str: String;
    let mut policy_name: String;
    let mut validation_reference: String;
    let mut direct_stream_sha: Option<String> = None;
    let mut direct_counts_sha: Option<String> = None;
    let mut direct_raw_sha: Option<String> = None;
    let mut direct_raw_bytes: Option<u64> = None;
    let mut direct_raw_file_bytes: Option<u64> = None;
    let mut tier1_open_ms = 0.0f64;
    let mut tokenize_ms = 0.0f64;
    let mut direct_rederive = false;

    if a.mode == InputKind::Tier1Sidecar {
        let manifest_path = sidecar_manifest_path.clone().unwrap();
        let container_path = container_for_open.clone().unwrap();
        let tier1 = open_tier1(&manifest_path, &container_path, &raw_path, a.docs_map.as_deref())?;
        let identity_before = identity_tuple(&tier1);
        tier1_open_ms = t0.elapsed().as_secs_f64() * 1e3;
        let n_docs = tier1.n_docs();
        let token_count = tier1.total_tokens();
        // S0: project resource use from the exact sidecar counts and check
        // physical free space before any corpus-proportional allocation.
        s0_budget_check(
            token_count.saturating_add(1),
            n_docs,
            a.threads,
            &scratch.dir,
            &out_path,
            "pre_tokenize_tier1_sidecar",
        )?;
        let mut sink = ProductTapeSink::create(&scratch.dir)?;
        for d in 0..n_docs {
            let info = tier1.doc_info(d)?;
            ensure!(
                info.token_first == sink.running_tokens,
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: doc {d} token_first {} != running {}",
                info.token_first,
                sink.running_tokens
            );
            let ids = tier1.token_ids_at_global(info.token_first, info.token_count as usize)?;
            sink.push_doc(&ids, Some(info.token_count))?;
        }
        ensure!(
            sink.running_tokens == token_count,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: doc token sum {} != tier1 total_tokens {token_count}",
            sink.running_tokens
        );
        let parts = sink.finish(&scratch.dir)?;
        ensure!(
            parts.token_id_stream_sha256 == tier1.token_id_stream_sha256()
                && parts.token_counts_sha256 == tier1.token_counts_sha256(),
            "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: streamed S1 tape digests disagree with accepted Tier-1 sidecar"
        );
        let stream_sha_ok = parts.token_id_stream_sha256.clone();
        let counts_sha_ok = parts.token_counts_sha256.clone();
        product_parts = Some(parts);
        direct_stream_sha = Some(stream_sha_ok);
        direct_counts_sha = Some(counts_sha_ok);
        input_mode_id = INPUT_MODE_TIER1_SIDECAR;
        input_mode_str = "tier1_sidecar_local".to_string();
        validation_reference = "tier1_sidecar_local:Tier1::open".to_string();
        policy_name = tier1.policy_name().to_string();
        identity_before_tier1 = Some(identity_before);
        eprintln!(
            "TOKEN_BUILD_OPEN source=tier1_sidecar_local format=xstk3_v3 manifest={} container={} \
             policy={} tier1_manifest_sha256={} tokenizer_sha256={} docs={} tokens={} \
             tier1_open_ms={tier1_open_ms:.1}",
            manifest_path,
            container_path,
            tier1.policy_name(),
            tier1.manifest_sha256(),
            tier1.tokenizer_sha256(),
            n_docs,
            token_count
        );
        tier1_opt = Some(tier1);
    } else {
        let tok_json = a.tokenizer_json.as_deref().unwrap();
        let tok_cfg = a.tokenizer_config.as_deref().unwrap();
        let builtin = BuiltinTokenizer::open(Path::new(tok_json), Path::new(tok_cfg))?;
        let dm_dir = docs_map_dir.as_deref().unwrap();
        if let (Some(n), Some(mj)) = (a.limit_bytes, sidecar_manifest_json.as_ref()) {
            let raw_manifest_bytes = mj.pointer("/raw_corpus/bytes").and_then(Value::as_u64);
            let m15_text_len = mj.pointer("/m15/text_len").and_then(Value::as_u64);
            let map_corpus = mj
                .pointer("/map/corpus_bytes")
                .and_then(Value::as_u64)
                .or_else(|| mj.pointer("/map/seps/corpus_bytes").and_then(Value::as_u64))
                .or_else(|| mj.pointer("/map/meta/corpus_bytes").and_then(Value::as_u64));
            let raw_file_len = std::fs::metadata(&raw_path).map(|m| m.len()).unwrap_or(0);
            ensure!(
                raw_manifest_bytes == Some(n)
                    && m15_text_len.map_or(true, |v| v == n)
                    && map_corpus.map_or(true, |v| v == n)
                    && raw_file_len == n,
                "TOKEN_INDEX_LIMIT_BYTES_REFUSED: --limit-bytes {n} and --validate-against-tier1 bind different extents (raw_corpus.bytes={raw_manifest_bytes:?}, m15.text_len={m15_text_len:?}, map.corpus_bytes={map_corpus:?}, raw_file_bytes={raw_file_len}); Tier-1 validation requires the same extent and no staged prefix"
            );
        }
        let docs_map = DirectDocsMap::open_limited(Path::new(&raw_path), Path::new(dm_dir), a.limit_bytes)?;
        let raw_canon = std::fs::canonicalize(&raw_path).unwrap_or_else(|_| PathBuf::from(&raw_path));
        let raw_file_bytes = std::fs::metadata(&raw_canon)
            .with_context(|| format!("raw corpus: stat {}", raw_canon.display()))?
            .len();
        let raw_extent = docs_map.text_len;
        let raw_prefix_mode = a.limit_bytes.is_some();
        let (raw_hashed_bytes, raw_sha_arr) = if raw_prefix_mode {
            sha256_file_prefix(&raw_canon, raw_extent)?
        } else {
            sha256_file(&raw_canon)?
        };
        ensure!(
            raw_hashed_bytes == raw_extent,
            "TOKEN_INDEX_RAW_CORPUS_REQUIRED: raw corpus {} hashed {raw_hashed_bytes} B but docs-map extent is {raw_extent} B",
            raw_canon.display()
        );
        let raw_sha = bytes32_to_hex(&raw_sha_arr);
        direct_raw_sha = Some(raw_sha.clone());
        direct_raw_bytes = Some(raw_extent);
        direct_raw_file_bytes = Some(raw_file_bytes);
        direct_input_pre.push((
            "raw_corpus".to_string(),
            raw_canon.to_string_lossy().into_owned(),
            raw_extent,
            raw_sha_arr,
            if raw_prefix_mode { Some(raw_extent) } else { None },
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
            direct_input_pre.push((label.to_string(), path.to_string_lossy().into_owned(), b, s, None));
        }
        if let Some(mp) = &docs_map.meta_path {
            let (b, s) = sha256_file(Path::new(mp))?;
            direct_input_pre.push(("meta".to_string(), mp.clone(), b, s, None));
        }
        if let Some(cp) = &container_for_binding {
            let c_canon = std::fs::canonicalize(cp).unwrap_or_else(|_| PathBuf::from(cp));
            let (b, s) = sha256_file(&c_canon)?;
            direct_input_pre.push((
                "container".to_string(),
                c_canon.to_string_lossy().into_owned(),
                b,
                s,
                None,
            ));
        }
        let n_docs = docs_map.doc_count;
        // S0: charge the accepted caps before tokenization.  Token count is
        // projected from the docs-map content bytes at the accepted A10
        // density; the actual symbol count is re-charged after tokenization.
        {
            let proj_tokens = ((docs_map.text_len as u128) * 2_454_373_233u128 / 10_000_000_000u128) as u64;
            let n_proj = proj_tokens.saturating_add(1);
            s0_budget_check(
                n_proj,
                n_docs,
                a.threads,
                &scratch.dir,
                &out_path,
                "pre_tokenize_direct_projection",
            )?;
        }
        if let Some(manifest_path) = validation_manifest.clone() {
            let mj = sidecar_manifest_json.as_ref().unwrap();
            validate_manifest_tokenizer_binding(builtin.identity(), mj)?;
            ensure!(
                docs_map.map_corpus_bytes == docs_map.text_len,
                "TOKEN_INDEX_LIMIT_BYTES_REFUSED: --validate-against-tier1 docs map covers {} bytes but the selected extent is {}; Tier-1 validation requires an exact map",
                docs_map.map_corpus_bytes,
                docs_map.text_len
            );
            let container_path = container_for_open.clone().unwrap();
            let tier1 = open_tier1(
                &manifest_path,
                &container_path,
                &raw_path,
                docs_map_dir.as_deref(),
            )?;
            tier1_open_ms = t0.elapsed().as_secs_f64() * 1e3;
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
            let sink_cell = std::cell::RefCell::new(ProductTapeSink::create(&scratch.dir)?);
            let t_tok = Instant::now();
            let ev = builtin.validate_against_tier1(
                Path::new(&manifest_path),
                Some(Path::new(&raw_path)),
                &tier1,
                |out| {
                    let info = tier1.doc_info(out.doc_id)?;
                    sink_cell.borrow_mut().push_doc(out.ids, Some(info.token_count))?;
                    Ok(())
                },
            )?;
            tokenize_ms = t_tok.elapsed().as_secs_f64() * 1e3;
            let sink = sink_cell.into_inner();
            ensure!(
                sink.doc_count == n_docs && sink.running_tokens == tier1.total_tokens(),
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: validation sequence count mismatch"
            );
            let parts = sink.finish(&scratch.dir)?;
            ensure!(
                parts.doc_count == ev.doc_count
                    && parts.token_count == ev.token_count
                    && parts.token_id_stream_sha256 == ev.token_id_stream_sha256_recomputed
                    && parts.token_counts_sha256 == ev.token_counts_sha256_recomputed,
                "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: streamed XSTK3 S1 tape digests disagree with validation evidence"
            );
            direct_stream_sha = Some(ev.token_id_stream_sha256_recomputed.clone());
            direct_counts_sha = Some(ev.token_counts_sha256_recomputed.clone());
            product_parts = Some(parts);
            input_mode_id = INPUT_MODE_BUILTIN_VALIDATED;
            input_mode_str =
                "builtin_tokenizer_local_direct_validated_against_tier1".to_string();
            validation_reference =
                "builtin_tokenizer_local_direct_validated_against_tier1:validate_against_tier1"
                    .to_string();
            policy_name = tier1.policy_name().to_string();
            identity_before_tier1 = Some(identity_tuple(&tier1));
            mode_a_evidence = Some(ev);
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
            direct_rederive = true;
            tier1_opt = Some(tier1);
        } else {
            // Sidecar-free direct tokenization into one packed global SymbolTape
            // through the bounded parallel S1 front-end (per-lane pinned
            // tokenizer clones; exact ordinal emission order).
            let raw_file = File::open(&raw_canon)
                .with_context(|| format!("raw corpus: open {}", raw_canon.display()))?;
            let mut sink = ProductTapeSink::create(&scratch.dir)?;
            let plan = s1_parallel_plan(&docs_map, a.threads)?;
            eprintln!(
                "TOKEN_BUILD_S1_LANES lanes={} requested_lanes={} max_doc_bytes={} window_bytes={} \
                 window_docs={} in_flight_doc_budget_bytes={} window_id_credit_bytes={} \
                 declared_credit_bytes={} s1_rss_credit_bytes={} \
                 lane_tokenizer_credit_bytes={} lane_doc_credit_per_byte={} parallel=true",
                plan.lanes,
                plan.requested_lanes,
                plan.max_doc_bytes,
                plan.window_bytes,
                plan.window_docs,
                plan.in_flight_doc_budget_bytes,
                plan.window_id_credit_bytes,
                plan.declared_credit_bytes,
                crate::bounded::S1_RSS_CREDIT,
                crate::bounded::S1_LANE_TOKENIZER_CREDIT_BYTES,
                crate::bounded::S1_LANE_DOC_CREDIT_PER_BYTE,
            );
            let t_tok = Instant::now();
            let s1_stats = tokenize_direct_parallel(&raw_file, &docs_map, &builtin, &plan, |_doc_id, ids| {
                sink.push_doc(ids, None).map(|_| ())
            })?;
            tokenize_ms = t_tok.elapsed().as_secs_f64() * 1e3;
            ensure!(
                sink.doc_count == n_docs,
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: parallel S1 emitted {} docs != docs-map {n_docs}",
                sink.doc_count
            );
            eprintln!(
                "TOKEN_BUILD_S1_STATS lanes={} emitted_docs={} max_window_bytes={} max_window_docs={} \
                 max_buffered_docs={} max_buffered_bytes={} max_in_flight_doc_bytes={} \
                 tokenize_ms={tokenize_ms:.2} parallel=true",
                s1_stats.lanes,
                s1_stats.emitted_docs,
                s1_stats.max_window_bytes,
                s1_stats.max_window_docs,
                s1_stats.max_buffered_docs,
                s1_stats.max_buffered_bytes,
                s1_stats.max_in_flight_doc_bytes,
            );
            let final_tokens = sink.running_tokens;
            let parts = sink.finish(&scratch.dir)?;
            direct_stream_sha = Some(parts.token_id_stream_sha256.clone());
            direct_counts_sha = Some(parts.token_counts_sha256.clone());
            product_parts = Some(parts);
            input_mode_id = INPUT_MODE_BUILTIN_DIRECT;
            input_mode_str = "builtin_tokenizer_local_direct_sidecar_free".to_string();
            validation_reference =
                "builtin_tokenizer_local_direct:streaming_builtin_tokenizer".to_string();
            policy_name = docs_map.policy.clone();
            eprintln!(
                "TOKEN_BUILD_OPEN source=builtin_tokenizer_local_direct format=xstk3_v3 raw={} \
                 raw_sha256={} docs_map={} seps_sha256={} meta_sha256={} policy={} tokenizer_sha256={} \
                 config_sha256={} vocab_sha256={} docs={} tokens={} tokenize_ms={tokenize_ms:.2}",
                raw_canon.display(),
                raw_sha,
                dm_dir,
                docs_map.seps_sha256,
                docs_map.meta_sha256.as_deref().unwrap_or("none"),
                docs_map.policy,
                builtin.identity().tokenizer_sha256,
                builtin.identity().config_sha256,
                builtin.identity().vocab_sha256,
                n_docs,
                final_tokens
            );
        }
        docs_map_opt = Some(docs_map);
        builtin_opt = Some(builtin);
    }

    let parts = product_parts
        .take()
        .ok_or_else(|| anyhow!("token-build: tokenization produced no bounded tape"))?;
    let _ = (parts.token_count, parts.doc_count);
    let xstk3_sequence_sha256 = parts.sequence_sha256;
    let tape = parts.tape;
    let n_docs = tape.doc_count;
    let token_count = tape.token_count;
    let symbol_count = tape.symbol_count;
    // S0 re-project and re-check physical free space on the actual symbol
    // count before the PFP/expansion stages.
    s0_budget_check(
        symbol_count,
        n_docs,
        a.threads,
        &scratch.dir,
        &out_path,
        "post_tokenize_actual",
    )?;
    let policy_id = policy_id_from_name(&policy_name)?;

    // ----------------------------------------------------------- identity binding
    let (identity, identity_hex) = if let Some(tier1) = &tier1_opt {
        let tier1_manifest_hex = tier1.manifest_sha256().to_string();
        let tokenizer_hex = tier1.tokenizer_sha256().to_string();
        let container_hex = tier1.container_sha256().to_string();
        let raw_hex = tier1.raw_sha256().to_string();
        let m15_hex = tier1.m15_sha256().to_string();
        let seps_hex = tier1.seps_sha256().to_string();
        let meta_hex_opt: Option<String> = tier1.meta_sha256().map(str::to_string);
        let stream_hex = direct_stream_sha
            .clone()
            .unwrap_or_else(|| tier1.token_id_stream_sha256().to_string());
        let counts_hex = direct_counts_sha
            .clone()
            .unwrap_or_else(|| tier1.token_counts_sha256().to_string());
        let id = Xstk3Identity {
            tier1_manifest_sha256: hex_to_bytes32(&tier1_manifest_hex, "tier1_manifest_sha256")?,
            tokenizer_sha256: hex_to_bytes32(&tokenizer_hex, "tokenizer_sha256")?,
            container_sha256: hex_to_bytes32(&container_hex, "container_sha256")?,
            raw_sha256: hex_to_bytes32(&raw_hex, "raw_sha256")?,
            m15_sha256: hex_to_bytes32(&m15_hex, "m15_sha256")?,
            seps_sha256: hex_to_bytes32(&seps_hex, "seps_sha256")?,
            meta_sha256: hex_or_zero(meta_hex_opt.as_deref(), "meta_sha256")?,
            token_id_stream_sha256: hex_to_bytes32(&stream_hex, "token_id_stream_sha256")?,
            docs_sha256: [0u8; 32],
            token_counts_sha256: hex_to_bytes32(&counts_hex, "token_counts_sha256")?,
            logical_index_sha256: [0u8; 32],
        };
        let ih = json!({
            "tier1_manifest_sha256": tier1_manifest_hex,
            "tokenizer_sha256": tokenizer_hex,
            "container_sha256": container_hex,
            "raw_sha256": raw_hex,
            "m15_sha256": m15_hex,
            "seps_sha256": seps_hex,
            "meta_sha256": meta_hex_opt,
            "token_id_stream_sha256": stream_hex,
            "token_counts_sha256": counts_hex,
        });
        (id, ih)
    } else {
        let builtin = builtin_opt.as_ref().expect("builtin tokenizer");
        let docs_map = docs_map_opt.as_ref().expect("direct docs map");
        let raw_hex = direct_raw_sha.clone().unwrap();
        let tokenizer_hex = builtin.identity().tokenizer_sha256.clone();
        let stream_hex = direct_stream_sha.clone().unwrap();
        let counts_hex = direct_counts_sha.clone().unwrap();
        let container_hex = if let Some(cp) = &container_for_binding {
            let c_canon = std::fs::canonicalize(cp).unwrap_or_else(|_| PathBuf::from(cp));
            let (_, s) = sha256_file(&c_canon)?;
            bytes32_to_hex(&s)
        } else {
            "0".repeat(64)
        };
        let meta_hex_opt = docs_map.meta_sha256.clone();
        let id = Xstk3Identity {
            tier1_manifest_sha256: [0u8; 32],
            tokenizer_sha256: hex_to_bytes32(&tokenizer_hex, "tokenizer_sha256")?,
            container_sha256: hex_to_bytes32(&container_hex, "container_sha256")?,
            raw_sha256: hex_to_bytes32(&raw_hex, "raw_sha256")?,
            m15_sha256: [0u8; 32],
            seps_sha256: hex_to_bytes32(&docs_map.seps_sha256, "seps_sha256")?,
            meta_sha256: hex_or_zero(meta_hex_opt.as_deref(), "meta_sha256")?,
            token_id_stream_sha256: hex_to_bytes32(&stream_hex, "token_id_stream_sha256")?,
            docs_sha256: [0u8; 32],
            token_counts_sha256: hex_to_bytes32(&counts_hex, "token_counts_sha256")?,
            logical_index_sha256: [0u8; 32],
        };
        let ih = json!({
            "tier1_manifest_sha256": "0".repeat(64),
            "tokenizer_sha256": tokenizer_hex,
            "container_sha256": container_hex,
            "raw_sha256": raw_hex,
            "m15_sha256": "0".repeat(64),
            "seps_sha256": docs_map.seps_sha256,
            "meta_sha256": meta_hex_opt,
            "token_id_stream_sha256": stream_hex,
            "token_counts_sha256": counts_hex,
        });
        (id, ih)
    };

    // ------------------------------------------------------- generic expansion
    append_journal(
        &journal_path,
        &json!({
            "phase": "planned",
            "format": "xstk3_v3",
            "doc_count": n_docs,
            "token_count": token_count,
            "symbol_count": symbol_count,
            "virtual_end_count": 1,
            "stored_separators": 0,
            "stored_terminators": 0,
            "boundary_policy": BOUNDARY_POLICY,
            "internal_end_code": INTERNAL_END_CODE,
            "internal_symbol_bias": INTERNAL_SYMBOL_BIAS,
            "internal_sigma": INTERNAL_SIGMA,
            "internal_content_max": INTERNAL_CONTENT_MAX,
            "word_bits": WORD_BITS,
            "exec_range_ranks": a.exec_range_ranks,
            "input_mode_id": input_mode_id,
            "policy": policy_name,
            "threads": a.threads,
        }),
    )?;
    eprintln!(
        "TOKEN_BUILD_PLAN format=xstk3_v3 docs={} tokens={} symbol_count={} \
         virtual_end_count=1 boundary_policy={} internal_end_code={} internal_symbol_bias={} \
         internal_sigma={} word_bits={} exec_range_ranks={} expansion=generic_pfp_prefix_radix",
        n_docs, token_count, symbol_count, BOUNDARY_POLICY, INTERNAL_END_CODE,
        INTERNAL_SYMBOL_BIAS, INTERNAL_SIGMA, WORD_BITS, a.exec_range_ranks
    );
    let t_exp = Instant::now();
    let (global_index, exp_stats) = build_generic_global_index(
        &tape,
        &scratch.dir,
        a.threads,
        a.exec_range_ranks,
    )?;
    let expansion_total_ms = t_exp.elapsed().as_secs_f64() * 1e3;

    // ------------------------------------------------------------- manifest extras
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
            let mut obj = ev
                .to_json()
                .as_object()
                .cloned()
                .unwrap_or_default();
            for k in [
                "sequence",
                "n_symbols_total",
                "separator_count",
                "global_terminator_count",
                "sequence_sha256",
            ] {
                obj.remove(k);
            }
            obj.insert(
                "xstk3_sequence_sha256".into(),
                json!(crate::bounded::hex32(&xstk3_sequence_sha256)),
            );
            obj.insert("symbol_count".into(), json!(symbol_count));
            obj.insert("virtual_end_count".into(), json!(1));
            obj.insert("stored_separators".into(), json!(0));
            obj.insert("stored_terminators".into(), json!(0));
            obj.insert("boundary_policy".into(), json!(BOUNDARY_POLICY));
            obj.insert("internal_end_code".into(), json!(INTERNAL_END_CODE));
            obj.insert("internal_symbol_bias".into(), json!(INTERNAL_SYMBOL_BIAS));
            obj.insert("internal_sigma".into(), json!(INTERNAL_SIGMA));
            obj.insert("internal_content_max".into(), json!(INTERNAL_CONTENT_MAX));
            obj.insert("word_bits".into(), json!(WORD_BITS));
            Value::Object(obj)
        }
    };
    let direct_binding = if let Some(builtin) = &builtin_opt {
        let tid = builtin.identity();
        let docs_map = docs_map_opt.as_ref().expect("direct docs map");
        let raw_canon =
            std::fs::canonicalize(&raw_path).unwrap_or_else(|_| PathBuf::from(&raw_path));
        let container_binding = match &container_for_binding {
            Some(cp) => {
                if let Some(tier1) = &tier1_opt {
                    let c_canon =
                        std::fs::canonicalize(cp).unwrap_or_else(|_| PathBuf::from(cp));
                    let bytes = std::fs::metadata(&c_canon).map(|m| m.len()).unwrap_or(0);
                    json!({
                        "path": c_canon.to_string_lossy().into_owned(),
                        "bytes": bytes,
                        "sha256": tier1.container_sha256(),
                    })
                } else {
                    let c_canon =
                        std::fs::canonicalize(cp).unwrap_or_else(|_| PathBuf::from(cp));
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
        let mut db = json!({
            "schema": "sxgc-arch-b-token-index-direct-binding-v1",
            "raw_corpus": {
                "path": raw_canon.to_string_lossy().into_owned(),
                "bytes": direct_raw_bytes.unwrap_or(0),
                "sha256": direct_raw_sha.clone().unwrap_or_default(),
                "file_bytes": direct_raw_file_bytes.unwrap_or(0),
                "prefix_bytes": direct_raw_bytes.unwrap_or(0),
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
                "map_doc_count": docs_map.map_doc_count,
                "corpus_bytes": docs_map.map_corpus_bytes,
                "map_corpus_bytes": docs_map.map_corpus_bytes,
                "text_len": docs_map.text_len,
                "policy": docs_map.policy,
                "policy_id": policy_id,
                "last_partial_tail": docs_map.last_partial_tail,
                "boundary_policy": BOUNDARY_POLICY,
                "virtual_end_count": 1,
                "stored_separators": 0,
                "stored_terminators": 0,
                "internal_end_code": INTERNAL_END_CODE,
                "internal_symbol_bias": INTERNAL_SYMBOL_BIAS,
                "internal_sigma": INTERNAL_SIGMA,
                "internal_content_max": INTERNAL_CONTENT_MAX,
                "word_bits": WORD_BITS,
                "symbol_count": symbol_count,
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
                "policy_id": policy_id,
                "doc_count": docs_map.doc_count,
                "token_count": token_count,
                "boundary_policy": BOUNDARY_POLICY,
                "virtual_end_count": 1,
                "stored_separators": 0,
                "stored_terminators": 0,
                "internal_end_code": INTERNAL_END_CODE,
                "internal_symbol_bias": INTERNAL_SYMBOL_BIAS,
                "internal_sigma": INTERNAL_SIGMA,
                "internal_content_max": INTERNAL_CONTENT_MAX,
                "word_bits": WORD_BITS,
                "separator_byte": 30,
                "last_partial_tail": docs_map.last_partial_tail,
            },
            "token_id_stream_sha256_recomputed": direct_stream_sha.clone().unwrap_or_default(),
            "token_counts_sha256_recomputed": direct_counts_sha.clone().unwrap_or_default(),
            "docs_sha256": identity_hex.get("docs_sha256").and_then(Value::as_str).unwrap_or(""),
        });
        // Legacy exact builds keep the original manifest shape byte-for-byte;
        // prefix fields appear only when --limit-bytes selects a prefix extent.
        if a.limit_bytes.is_none() {
            if let Some(raw) = db.get_mut("raw_corpus").and_then(Value::as_object_mut) {
                raw.remove("file_bytes");
                raw.remove("prefix_bytes");
            }
            if let Some(dm) = db.get_mut("docs_map").and_then(Value::as_object_mut) {
                dm.remove("map_doc_count");
                dm.remove("map_corpus_bytes");
                dm.remove("text_len");
            }
        }
        db
    } else {
        Value::Null
    };
    let span_binding = if let Some(builtin) = &builtin_opt {
        let tid = builtin.identity();
        let docs_map = docs_map_opt.as_ref().expect("direct docs map");
        Some(SpanBindingInput {
            span_policy_id: 1,
            tokenizer_sha256: identity.tokenizer_sha256,
            config_sha256: hex_to_bytes32(&tid.config_sha256, "config_sha256")?,
            vocab_sha256: hex_to_bytes32(&tid.vocab_sha256, "vocab_sha256")?,
            raw_sha256: identity.raw_sha256,
            seps_sha256: identity.seps_sha256,
            meta_sha256: hex_or_zero(docs_map.meta_sha256.as_deref(), "meta_sha256")?,
            tier1_manifest_sha256: identity.tier1_manifest_sha256,
        })
    } else {
        None
    };

    let mut extra = Map::new();
    extra.insert("tokenizer".into(), tokenizer_block);
    extra.insert("local_pipeline".into(), json!({
        "same_machine": true,
        "cross_machine_transfer": false,
        "tier1_origin": if tier1_opt.is_some() { "accepted_local" } else { "local_direct_tokenization" },
        "validation_reference": validation_reference,
    }));
    extra.insert("direct_binding".into(), direct_binding);
    extra.insert("mode_a_validation".into(), mode_a_validation);
    if let Some(tier1) = &tier1_opt {
        extra.insert("tier1_validation_reference".into(), json!({
            "role": "optional_read_only_reference_not_required_for_order",
            "manifest_path": sidecar_manifest_path.clone().unwrap_or_default(),
            "manifest_sha256": tier1.manifest_sha256(),
            "docs_sha256": tier1.docs_sha256(),
            "tokenizer_sha256": tier1.tokenizer_sha256(),
            "policy": tier1.policy_name(),
        }));
    }
    extra.insert("build_provenance".into(), {
        let mut provenance = json!({
            "expansion_engine": "generic_symbol_pfp_recursive_lift_owned_offset_prefix_radix",
            "pfp_levels": exp_stats.pfp_levels,
            "parse_l1_m": exp_stats.parse_l1_m,
            "parse_l1_k": exp_stats.parse_l1_k,
            "owned_distinct_strides": exp_stats.owned_distinct_strides,
            "owned_offsets": exp_stats.owned_offsets,
            "radix_symbol_buckets": exp_stats.radix_symbol_buckets,
            "wavelet_chunks_total": global_index.wavelet_chunks_total,
            "xstk3_sequence_sha256": crate::bounded::hex32(&xstk3_sequence_sha256),
            "boundary_policy": BOUNDARY_POLICY,
            "virtual_end_count": 1,
            "stored_separators": 0,
            "stored_terminators": 0,
            "internal_end_code": INTERNAL_END_CODE,
            "internal_symbol_bias": INTERNAL_SYMBOL_BIAS,
            "internal_sigma": INTERNAL_SIGMA,
            "internal_content_max": INTERNAL_CONTENT_MAX,
            "word_bits": WORD_BITS,
            "direct_suffix_oracle_in_builder": false,
        });
        provenance
    });

    // --------------------------------------------------------- pack XSTK3 file
    let t_pack = Instant::now();
    let partial_path = PathBuf::from(format!("{out_path_str}.partial"));
    let summary = write_xstk3_file(
        &Xstk3WriteRequest {
            tape: &tape,
            global_index: &global_index,
            identity,
            policy_id,
            input_mode_id,
            exec_range_ranks: a.exec_range_ranks,
            span_binding,
            manifest_extra: extra,
            build_tool: json!({
                "name": "xsa token-build",
                "package_version": env!("CARGO_PKG_VERSION"),
                "lane": LANE,
            }),
        },
        &partial_path,
    )?;
    let pack_ms = t_pack.elapsed().as_secs_f64() * 1e3;
    append_journal(
        &journal_path,
        &json!({
            "phase": "container_packed",
            "partial": partial_path.display().to_string(),
            "file_bytes": summary.file_bytes,
            "logical_index_sha256": bytes32_to_hex(&summary.logical_index_sha256),
        }),
    )?;

    // Fail-closed open validation of the packed .partial container before publish.
    let t_val = Instant::now();
    let partial_str = partial_path.to_string_lossy().to_string();
    let idx = Xstk3Index::open(&partial_str)?;
    if let Some(tier1) = &tier1_opt {
        if input_mode_id == INPUT_MODE_TIER1_SIDECAR {
            idx.validate_identity(tier1)?;
        } else {
            idx.validate_sidecar_compat(tier1)?;
        }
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
    }
    if builtin_opt.is_some() {
        for (label, path, bytes_pre, sha_pre, prefix_bytes) in &direct_input_pre {
            let (bytes_post, sha_post) = match prefix_bytes {
                Some(n) => sha256_file_prefix(Path::new(path), *n).map_err(|e| {
                    anyhow!(
                        "TOKEN_INDEX_INPUT_MUTATED: bound direct input {label} {path} changed/truncated during the build: {e}"
                    )
                })?,
                None => sha256_file(Path::new(path))?,
            };
            ensure!(
                *bytes_pre == bytes_post && *sha_pre == sha_post,
                "TOKEN_INDEX_INPUT_MUTATED: bound direct input {label} {path} changed during the build (pre {}/{bytes_pre}B, post {}/{bytes_post}B)",
                bytes32_to_hex(sha_pre),
                bytes32_to_hex(&sha_post)
            );
        }
    }
    let _ = direct_rederive;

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
            "out": out_path_str,
            "bytes": summary.file_bytes,
            "sha256": bytes32_to_hex(&out_sha),
        }),
    )?;

    let wall_s = t0.elapsed().as_secs_f64();
    let range_count = global_index.range_count;
    eprintln!(
        "TOKEN_BUILD_STATS out={} out_bytes={} out_sha256={} logical_index_sha256={} wall_s={wall_s:.3} \
         peak_rss_kb={} rss_start_kb={rss_start_kb} rss_end_kb={} threads={} docs={} tokens={} \
         symbol_count={} virtual_end_count=1 stored_separators=0 stored_terminators=0 \
         boundary_policy={} internal_end_code={} internal_symbol_bias={} internal_sigma={} word_bits={} \
         execution_range_count={} \
         exec_range_ranks={} pfp_levels={} expansion_total_ms={expansion_total_ms:.2} \
         expansion_ms={:.2} verification_ms={:.2} pack_ms={pack_ms:.2} \
         index_validation_ms={index_validation_ms:.2} tokenize_ms={tokenize_ms:.2} \
         s4_wavelet_ms={:.2} s4_decode_ms={:.2} s4_lf_ms={:.2} \
         tier1_open_ms={tier1_open_ms:.1} loadavg={} input_mode={} policy={} \
         direct_suffix_oracle_in_builder=false",
        out_path_str,
        summary.file_bytes,
        bytes32_to_hex(&out_sha),
        bytes32_to_hex(&summary.logical_index_sha256),
        proc_status_kb("VmHWM:"),
        proc_status_kb("VmRSS:"),
        a.threads,
        n_docs,
        token_count,
        symbol_count,
        BOUNDARY_POLICY,
        INTERNAL_END_CODE,
        INTERNAL_SYMBOL_BIAS,
        INTERNAL_SIGMA,
        WORD_BITS,
        range_count,
        a.exec_range_ranks,
        exp_stats.pfp_levels,
        exp_stats.expansion_wall_ms,
        exp_stats.verification_wall_ms,
        exp_stats.s4_wavelet_ms,
        exp_stats.s4_decode_ms,
        exp_stats.s4_lf_ms,
        loadavg(),
        input_mode_str,
        policy_name,
    );
    println!(
        "xsa token-build: wrote {out_path_str} ({} B, XSTK3 v3, {n_docs} docs, \
         {token_count} tokens, {symbol_count} symbols, logical_index_sha256 {})",
        summary.file_bytes,
        bytes32_to_hex(&summary.logical_index_sha256)
    );
    if let Some(_temp) = &scratch._temp {
        // tempdir cleans itself on drop
    }
    Ok(())
}


#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicU64, Ordering};

    /// Synthetic corpus + docs map for the ordered front-end tests: document
    /// `i` has `lens[i]` bytes of deterministic content.
    fn synthetic_docs(lens: &[usize]) -> (tempfile::TempDir, PathBuf, DirectDocsMap) {
        let dir = tempfile::tempdir().unwrap();
        let raw = dir.path().join("raw");
        let mut bytes = Vec::new();
        let mut starts = Vec::new();
        let mut ends = Vec::new();
        for (i, &len) in lens.iter().enumerate() {
            starts.push(bytes.len() as u64);
            for j in 0..len {
                bytes.push(((i + j) % 251) as u8);
            }
            ends.push(bytes.len() as u64);
        }
        std::fs::write(&raw, &bytes).unwrap();
        let map = DirectDocsMap {
            seps_path: "synthetic".to_string(),
            seps_bytes: 0,
            seps_sha256: "0".repeat(64),
            meta_path: None,
            meta_bytes: None,
            meta_sha256: None,
            policy: "xsep_v1_flags1_last_partial_tail".to_string(),
            map_doc_count: lens.len() as u64,
            map_corpus_bytes: bytes.len() as u64,
            doc_count: lens.len() as u64,
            text_len: bytes.len() as u64,
            content_start: starts,
            content_end: ends,
            separator_count: lens.len() as u64,
            last_partial_tail: true,
        };
        (dir, raw, map)
    }

    #[test]
    fn parallel_frontend_emits_exact_ordinal_order_with_bounded_window() {
        let mut lens: Vec<usize> = vec![0, 5, 3, 64, 4096, 17, 1];
        lens.extend((0..150).map(|i| 1 + (i * 37) % 513));
        lens.push(60_000);
        let (_dir, raw, map) = synthetic_docs(&lens);
        let raw_file = File::open(&raw).unwrap();
        let total: u64 = lens.iter().map(|&l| l as u64).sum();
        let max_doc = *lens.iter().max().unwrap() as u64;
        let charged = crate::bounded::plan_s1_parallel(max_doc, total, 4).unwrap();
        // Imposed small window (3 docs) exercises rolling admission and bounds.
        let plan = S1ParallelPlan {
            lanes: 4,
            requested_lanes: 4,
            max_doc_bytes: max_doc,
            window_bytes: 2 * max_doc,
            window_docs: 3,
            in_flight_doc_budget_bytes: max_doc * 4,
            window_id_credit_bytes: 4 * 2 * max_doc,
            declared_credit_bytes: charged.declared_credit_bytes,
        };
        let in_flight = AtomicU64::new(0);
        let max_in_flight = AtomicU64::new(0);
        let mut emitted: Vec<(u64, Vec<u32>)> = Vec::new();
        let stats = tokenize_documents_ordered(
            &plan,
            &raw_file,
            &map,
            || Ok(()),
            |(), buf: &[u8]| {
                let cur = in_flight.fetch_add(buf.len() as u64, Ordering::SeqCst)
                    + buf.len() as u64;
                max_in_flight.fetch_max(cur, Ordering::SeqCst);
                in_flight.fetch_sub(buf.len() as u64, Ordering::SeqCst);
                Ok(buf.iter().map(|&b| u32::from(b)).collect())
            },
            |doc_id, ids| {
                emitted.push((doc_id, ids.to_vec()));
                Ok(())
            },
        )
        .unwrap();
        assert_eq!(stats.lanes, 4);
        assert_eq!(stats.emitted_docs, map.doc_count);
        assert_eq!(emitted.len(), lens.len());
        for (i, (doc_id, ids)) in emitted.iter().enumerate() {
            assert_eq!(*doc_id, i as u64, "emission must be strictly ordinal");
            let want: Vec<u32> = (0..lens[i]).map(|j| u32::from(((i + j) % 251) as u8)).collect();
            assert_eq!(ids, &want, "doc {i} ids");
        }
        assert!(stats.max_window_bytes <= plan.window_bytes, "{}", stats.max_window_bytes);
        assert!(stats.max_window_docs <= plan.window_docs, "{}", stats.max_window_docs);
        assert_eq!(stats.max_window_docs, plan.window_docs);
        assert!(stats.max_buffered_docs <= plan.window_docs);
        assert!(stats.max_buffered_bytes <= plan.window_id_credit_bytes);
        assert!(max_in_flight.load(Ordering::SeqCst) <= plan.in_flight_doc_budget_bytes);
        assert!(stats.max_in_flight_doc_bytes <= plan.in_flight_doc_budget_bytes);
        assert!(stats.max_in_flight_doc_bytes >= max_doc);
    }

    #[test]
    fn parallel_frontend_enforces_window_id_credit_by_name() {
        let lens = vec![64usize; 40];
        let (_dir, raw, map) = synthetic_docs(&lens);
        let raw_file = File::open(&raw).unwrap();
        let charged = crate::bounded::plan_s1_parallel(64, 64 * 40, 4).unwrap();
        // Deliberately tiny window token-ID credit: 1 doc's worst-case ids at
        // 4 B/token exceeds it after the first buffered document.
        let plan = S1ParallelPlan {
            lanes: 4,
            requested_lanes: 4,
            max_doc_bytes: 64,
            window_bytes: 64 * 8,
            window_docs: 8,
            in_flight_doc_budget_bytes: 64 * 4,
            window_id_credit_bytes: 64 * 4 + 4,
            declared_credit_bytes: charged.declared_credit_bytes,
        };
        let e = tokenize_documents_ordered(
            &plan,
            &raw_file,
            &map,
            || Ok(()),
            |(), buf: &[u8]| Ok((0..buf.len() * 4).map(|i| i as u32).collect()),
            |_doc_id, _ids| Ok(()),
        )
        .unwrap_err()
        .to_string();
        assert!(e.contains("TOKEN_INDEX_RSS_CREDIT_REFUSED"), "{e}");
        assert!(e.contains("S1 window buffered token IDs"), "{e}");
    }

    #[test]
    fn parallel_frontend_reports_earliest_ordinal_failure() {
        let lens = vec![10usize; 30];
        let (_dir, raw, map) = synthetic_docs(&lens);
        let mut bytes = std::fs::read(&raw).unwrap();
        bytes[map.content_start[7] as usize + 3] = 0xEE;
        bytes[map.content_start[19] as usize + 4] = 0xED;
        std::fs::write(&raw, &bytes).unwrap();
        let raw_file = File::open(&raw).unwrap();
        let mut plan = crate::bounded::plan_s1_parallel(10, 300, 4).unwrap();
        // The fake tokenizer emits one 4-byte ID per byte: charge the worst-case
        // window token-ID bound so the test exercises the ordering/error path.
        plan.window_id_credit_bytes = 4 * 300;
        let mut emitted = 0u64;
        let e = tokenize_documents_ordered(
            &plan,
            &raw_file,
            &map,
            || Ok(()),
            |(), buf: &[u8]| {
                if buf.contains(&0xEE) {
                    bail!("FAKE_EARLIER_REFUSAL: 0xee");
                }
                if buf.contains(&0xED) {
                    bail!("FAKE_LATER_REFUSAL: 0xed");
                }
                Ok(buf.iter().map(|&b| u32::from(b)).collect())
            },
            |_doc_id, _ids| {
                emitted += 1;
                Ok(())
            },
        )
        .unwrap_err()
        .to_string();
        assert!(e.contains("FAKE_EARLIER_REFUSAL"), "{e}");
        assert!(emitted <= 7, "emitted={emitted}");
    }

    #[test]
    fn parallel_frontend_propagates_emit_failure_and_stops() {
        let lens = vec![8usize; 20];
        let (_dir, raw, map) = synthetic_docs(&lens);
        let raw_file = File::open(&raw).unwrap();
        let mut plan = crate::bounded::plan_s1_parallel(8, 160, 4).unwrap();
        plan.window_id_credit_bytes = 4 * 160;
        let emitted = AtomicU64::new(0);
        let e = tokenize_documents_ordered(
            &plan,
            &raw_file,
            &map,
            || Ok(()),
            |(), buf: &[u8]| Ok(buf.iter().map(|&b| u32::from(b)).collect()),
            |doc_id, _ids| {
                if doc_id == 3 {
                    bail!("FAKE_EMIT_FAILURE");
                }
                emitted.fetch_add(1, Ordering::SeqCst);
                Ok(())
            },
        )
        .unwrap_err()
        .to_string();
        assert!(e.contains("FAKE_EMIT_FAILURE"), "{e}");
        assert_eq!(emitted.load(Ordering::SeqCst), 3);
    }

    #[test]
    fn parallel_frontend_lane_setup_failure_is_returned() {
        let lens = vec![8usize; 8];
        let (_dir, raw, map) = synthetic_docs(&lens);
        let raw_file = File::open(&raw).unwrap();
        let plan = crate::bounded::plan_s1_parallel(8, 64, 2).unwrap();
        let e = tokenize_documents_ordered::<(), _, _, _>(
            &plan,
            &raw_file,
            &map,
            || bail!("FAKE_LANE_SETUP_FAILURE"),
            |(), buf: &[u8]| Ok(buf.iter().map(|&b| u32::from(b)).collect()),
            |_doc_id, _ids| Ok(()),
        )
        .unwrap_err()
        .to_string();
        assert!(e.contains("FAKE_LANE_SETUP_FAILURE"), "{e}");
    }

    #[test]
    fn parallel_direct_frontend_digests_equal_sequential_if_tokenizer_present() {
        let tok = PathBuf::from("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json");
        let cfg = PathBuf::from("/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json");
        if !tok.exists() || !cfg.exists() {
            return;
        }
        let builtin = BuiltinTokenizer::open(&tok, &cfg).unwrap();
        let texts: Vec<String> = (0..24)
            .map(|i| match i % 5 {
                0 => String::new(),
                1 => format!("The quick brown fox jumps over the lazy dog. {i}\n"),
                2 => format!("café — naïve; αβγδ {i}\n").repeat(1 + i % 3),
                3 => "a '.'.join(str(x) for x in range(10))\n".repeat(4 + i),
                _ => format!("  leading spaces\t\ttabs and\n\nnewlines {i} ").repeat(2),
            })
            .collect();
        let lens: Vec<usize> = texts.iter().map(|t| t.len()).collect();
        let (dir, raw, map) = synthetic_docs(&lens);
        let mut bytes = Vec::new();
        for t in &texts {
            bytes.extend_from_slice(t.as_bytes());
        }
        std::fs::write(&raw, &bytes).unwrap();
        // Sequential reference sink.
        let seq_dir = dir.path().join("seq");
        std::fs::create_dir_all(&seq_dir).unwrap();
        let mut sink_seq = ProductTapeSink::create(&seq_dir).unwrap();
        for t in &texts {
            let tokenized = builtin.tokenize_bytes(t.as_bytes()).unwrap();
            sink_seq.push_doc(&tokenized.ids, None).unwrap();
        }
        let seq = sink_seq.finish(&seq_dir).unwrap();
        // Bounded parallel direct front-end, 4 lanes.
        let par_dir = dir.path().join("par");
        std::fs::create_dir_all(&par_dir).unwrap();
        let mut sink_par = ProductTapeSink::create(&par_dir).unwrap();
        let plan = s1_parallel_plan(&map, 4).unwrap();
        let raw_file = File::open(&raw).unwrap();
        let stats = tokenize_direct_parallel(&raw_file, &map, &builtin, &plan, |_doc_id, ids| {
            sink_par.push_doc(ids, None).map(|_| ())
        })
        .unwrap();
        assert_eq!(stats.emitted_docs, texts.len() as u64);
        assert!(stats.max_window_bytes <= plan.window_bytes);
        assert!(stats.max_window_docs <= plan.window_docs);
        let par = sink_par.finish(&par_dir).unwrap();
        assert_eq!(par.token_count, seq.token_count);
        assert_eq!(par.doc_count, seq.doc_count);
        assert_eq!(par.token_id_stream_sha256, seq.token_id_stream_sha256);
        assert_eq!(par.token_counts_sha256, seq.token_counts_sha256);
        assert_eq!(par.sequence_sha256, seq.sequence_sha256);
    }

    #[test]
    fn product_tape_sink_streams_packed_tape_q_and_docs_spool() {
        let dir = tempfile::tempdir().unwrap();
        let mut sink = ProductTapeSink::create(dir.path()).unwrap();
        sink.push_doc(&[1, 2, 3], Some(3)).unwrap();
        sink.push_doc(&[], Some(0)).unwrap();
        sink.push_doc(&[4, 5], Some(2)).unwrap();
        let parts = sink.finish(dir.path()).unwrap();
        let tape = parts.tape;
        assert_eq!(tape.doc_count, 3);
        assert_eq!(tape.token_count, 5);
        assert_eq!(tape.alphabet, TOKEN_VIRTUAL_END_ALPHABET);
        assert_eq!(tape.symbol_count, 6);
        assert_eq!(tape.separator_count, 0);
        assert_eq!(tape.global_terminator_count, 1);
        // XSTK3 virtual-END mapping: public t -> internal t+1, no SEP/TERM
        // stored; S = [2,3,4,5,6,END=0], Q = rotate_left(reverse(S),1).
        let q = tape.load_q_symbols().unwrap();
        assert_eq!(q, vec![6, 5, 4, 3, 2, 0]);
        let mut rows = Vec::new();
        tape.for_each_row(|d, tf, c, e| {
            rows.push((d, tf, c, e));
            Ok(())
        })
        .unwrap();
        assert_eq!(
            rows,
            vec![(0, 0, 3, false), (1, 3, 0, true), (2, 3, 2, false)]
        );
        // S tape was retired after the streamed Q pass.
        assert!(!dir.path().join("S.pak").exists());
        assert!(dir.path().join("Q.ids").exists());
        // Sequence digest is sha256 of the internal virtual-END tape S.
        let s_full = [2u32, 3, 4, 5, 6, 0];
        let mut bytes = Vec::new();
        for v in s_full {
            bytes.extend_from_slice(&v.to_le_bytes());
        }
        let want: [u8; 32] = crate::symbol_expansion::sha256_bytes_for_test(&bytes);
        assert_eq!(parts.sequence_sha256, want);
        // Counts digest is sha256 over per-doc u32 token counts.
        let counts: Vec<u8> = [3u32, 0, 2].iter().flat_map(|c| c.to_le_bytes()).collect();
        let want_c = crate::bounded::hex32(&crate::symbol_expansion::sha256_bytes_for_test(&counts));
        assert_eq!(parts.token_counts_sha256, want_c);
        // Expected doc count mismatch fails closed.
        let mut sink2 = ProductTapeSink::create(dir.path()).unwrap();
        let e = sink2.push_doc(&[1, 2], Some(3)).unwrap_err().to_string();
        assert!(e.contains("TOKEN_INDEX_GLOBAL_TABLE_INVALID"), "{e}");
        // Out-of-range content id is refused by the token validator.
        let e = sink2.push_doc(&[100_278], None).unwrap_err().to_string();
        assert!(e.contains("INVALID_TOKEN_ID"), "{e}");
    }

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
            "/tmp/o.xstk3".to_string(),
        ];
        assert!(parse_args(&base).unwrap().is_some());
        assert!(!USAGE.contains("--cap-profile"));
        let missing = vec!["-o".to_string(), "/tmp/o.xstk3".to_string()];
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
            "/tmp/o.xstk3".to_string(),
        ];
        let parsed = parse_args(&builtin_ok).unwrap().unwrap();
        assert_eq!(parsed.mode, InputKind::BuiltinTokenizer);
        let builtin_missing = vec![
            "--input-mode".to_string(),
            "builtin-tokenizer".to_string(),
            "-o".to_string(),
            "/tmp/o.xstk3".to_string(),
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
            "/tmp/o.xstk3".to_string(),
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
            "/tmp/o.xstk3".to_string(),
        ];
        let e = parse_args(&cross).err().unwrap().to_string();
        assert!(e.contains("TOKEN_INDEX_INPUT_MODE_REQUIRED"), "{e}");
        let builtin_limit = vec![
            "--input-mode".to_string(),
            "builtin-tokenizer".to_string(),
            "--tokenizer".to_string(),
            "/tmp/t.json".to_string(),
            "--tokenizer-config".to_string(),
            "/tmp/c.json".to_string(),
            "--corpus".to_string(),
            "/tmp/raw".to_string(),
            "--docs-map".to_string(),
            "/tmp/map".to_string(),
            "--limit-bytes".to_string(),
            "123".to_string(),
            "-o".to_string(),
            "/tmp/o.xstk3".to_string(),
        ];
        let parsed = parse_args(&builtin_limit).unwrap().unwrap();
        assert_eq!(parsed.limit_bytes, Some(123));
        let mut zero_limit = builtin_limit.clone();
        zero_limit[11] = "0".to_string();
        let e = parse_args(&zero_limit).err().unwrap().to_string();
        assert!(e.contains("TOKEN_INDEX_LIMIT_BYTES_REFUSED"), "{e}");
        let mut tier1_limit = base.clone();
        tier1_limit.extend(["--limit-bytes".to_string(), "123".to_string()]);
        let e = parse_args(&tier1_limit).err().unwrap().to_string();
        assert!(e.contains("TOKEN_INDEX_LIMIT_BYTES_REFUSED"), "{e}");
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
            "/tmp/o.xstk3".to_string(),
        ];
        let e = parse_args(&cross_a).err().unwrap().to_string();
        assert!(e.contains("TOKEN_INDEX_INPUT_MODE_REQUIRED"), "{e}");
        // The versioned cap-profile selector is retired: no fixed caps exist.
        for retired in ["xstk2-1tb-v1", "xstk2-default-v1", "xstk2-1tb-v2"] {
            let mut cap = base.clone();
            cap.extend(["--cap-profile".to_string(), retired.to_string()]);
            let e = parse_args(&cap).err().unwrap().to_string();
            assert!(e.contains("TOKEN_INDEX_CAP_PROFILE_RETIRED"), "{e}");
            assert!(e.contains(retired), "{e}");
            assert!(e.contains("no fixed caps"), "{e}");
        }
        // A missing value is refused by the option parser.
        let mut missing = base.clone();
        missing.push("--cap-profile".to_string());
        let e = parse_args(&missing).err().unwrap().to_string();
        assert!(e.contains("--cap-profile needs a value"), "{e}");
    }
}
