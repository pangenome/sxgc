// ============================================================================
// `xsa consult` — XSTK3 token-alphabet path (same command as byte SXI2).
//
// The container self-describes the alphabet/policy: SXI2 is byte256; XSTK3 is
// token100280 over a virtual-END tape with a DocumentTable and virtual SEP branch.  `qlite::
// consult_command` dispatches here only when the container header is XSTK3;
// the byte consult v3/v4 path is unchanged.
//
// Token rows are version 5 (`XSACONS1`, version=5, reserved=100280): the same
// bounded streaming row file, with u32 symbols (100280 > u8) and SEP included
// in the histogram (never TERM; no cross-document).  Positions are token
// boundaries: context = last <=left content tokens (cut at doc/SEP) and the
// answer is the exact next-symbol histogram from the one global symbol engine.
//
// Persistent online mode: `xsa consult --container INDEX.xstk3 --serve` opens
// the index once and speaks a little-endian framed protocol (`XTQC1`) with
// stateless context pointers (interval+depth+index tag).  Handshakes, queries,
// O(1) right-extension of a context pointer, and bounded locate are documented
// in CONSULT.md.
// ============================================================================

use crate::xstk3::{
    bytes32_to_hex, Xstk3Index, Xstk3Summary, ALPHABET, BOUNDARY_POLICY, CONTENT_MAX,
    INTERNAL_CONTENT_MAX, INTERNAL_END_CODE, INTERNAL_SIGMA, INTERNAL_SYMBOL_BIAS, MAGIC_XSTK3,
    REFUSED_XSTK2_MAGIC, SEP_ID, SUMMARY_CORE_BYTES, SUMMARY_TOPK_MAX, TERM_ID, VOCAB_SIZE,
    WORD_BITS,
};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, VecDeque};
use std::fs::File;
use std::io::{BufRead, BufReader, BufWriter, Read, Write};
use std::time::Instant;

const TOKEN_CONSULT_MAGIC: &[u8; 8] = b"XSACONS1";
const TOKEN_CONSULT_VERSION: u32 = 5;
const TOKEN_CTX_MAX: usize = 1024;
const TOKEN_WINDOW_LEN_MAX: usize = 1 << 20;
const TOKEN_WINDOW_LINE_MAX: usize = 64 << 20;
const ONLINE_PROTOCOL: &[u8; 5] = b"XTQC1";
const ONLINE_FRAME_MAX: usize = 16 << 20;
const ONLINE_MAX_DEPTH: usize = 1024;
const ONLINE_MAX_LOCATE: u32 = 65_536;
const TOKEN_PTR_MAGIC: &[u8; 4] = b"XTP1";
const DOCID_ABSENT: u64 = u64::MAX;
const ROW_FLAG_EOF: u16 = 1;
const ROW_FLAG_TRUNCATED: u16 = 2;
const ROW_FLAG_EXCLUDED: u16 = 4;
const ROW_FLAG_RESTRICTED: u16 = 8;
const ROW_FLAG_DOC_EXCLUDED: u16 = 32;

fn die_tok(msg: &str) -> ! {
    crate::die(&format!("consult: {msg}"))
}

fn hex_digest(g: &sha2::digest::Output<Sha256>) -> String {
    let mut b = [0u8; 32];
    b.copy_from_slice(&g[..]);
    bytes32_to_hex(&b)
}

/// True when the container header magic is XSTK3.  Superseded XSTK2 and
/// legacy XSTK1 magics also enter the token reader so they are refused by name;
/// SXI2 and every other file fall through to the unchanged byte path.
pub(crate) fn maybe_dispatch(args: &[String]) -> bool {
    let mut path: Option<&str> = None;
    let mut i = 0usize;
    while i < args.len() {
        if args[i] == "--container" {
            path = args.get(i + 1).map(|s| s.as_str());
            break;
        }
        if !args[i].starts_with('-') {
            path = Some(args[i].as_str());
            break;
        }
        i += 1;
    }
    let Some(path) = path else { return false };
    let mut f = match File::open(path) {
        Ok(f) => f,
        Err(_) => return false,
    };
    let mut magic = [0u8; 8];
    if f.read_exact(&mut magic).is_err() {
        return false;
    }
    if &magic != MAGIC_XSTK3
        && &magic != REFUSED_XSTK2_MAGIC
        && magic != crate::xstk3::refused_legacy_xstk1_magic()
    {
        return false;
    }
    token_consult_entry(args);
    true
}

// ------------------------------------------------------------------ args

#[derive(Debug, Clone)]
struct TokenOpts {
    container: String,
    serve: bool,
    windows: Option<String>,
    output: Option<String>,
    left: u32,
    jobs: usize,
    chunk_rows: u64,
    rss_gb: f64,
    exclude_source: bool,
    exclude_doc_source: bool,
    doc_restrict: bool,
    doc_restrict_cap: u64,
    boundary_cap: u64,
    summary: bool,
    top_k: u32,
}

fn parse_token_args(args: &[String]) -> TokenOpts {
    let mut container: Option<String> = None;
    let mut serve = false;
    let mut windows: Option<String> = None;
    let mut output: Option<String> = None;
    let mut left: u32 = TOKEN_CTX_MAX as u32;
    let mut jobs: usize = std::thread::available_parallelism()
        .map(|n| n.get())
        .unwrap_or(4)
        .min(16);
    let mut chunk_rows: u64 = 1 << 16;
    let mut rss_gb: f64 = 8.0;
    let mut exclude_source = false;
    let mut exclude_doc_source = false;
    let mut doc_restrict = false;
    let mut doc_restrict_cap: u64 = 1024;
    let mut boundary_cap: u64 = 8192;
    let mut summary = false;
    let mut top_k: u32 = 0;
    let mut i = 0usize;
    macro_rules! val {
        ($name:expr) => {{
            i += 1;
            match args.get(i) {
                Some(v) => v.clone(),
                None => die_tok(&format!("{0} needs a value", $name)),
            }
        }};
    }
    while i < args.len() {
        let a = args[i].as_str();
        match a {
            "--container" => container = Some(val!("--container")),
            "--serve" => serve = true,
            "--windows" => windows = Some(val!("--windows")),
            "--output" => output = Some(val!("--output")),
            "--left" => {
                let v = val!("--left");
                left = v.parse().unwrap_or_else(|_| die_tok(&format!("--left '{v}' is not a token count")));
            }
            "-j" | "--jobs" => {
                let v = val!("--jobs");
                jobs = v.parse().unwrap_or_else(|_| die_tok(&format!("--jobs '{v}' is not a count")));
            }
            "--chunk-rows" => {
                let v = val!("--chunk-rows");
                chunk_rows = v.parse().unwrap_or_else(|_| die_tok(&format!("--chunk-rows '{v}' is not a count")));
            }
            "--rss-gb" => {
                let v = val!("--rss-gb");
                rss_gb = v.parse().unwrap_or_else(|_| die_tok(&format!("--rss-gb '{v}' is not a number")));
            }
            "--exclude-source" => exclude_source = true,
            "--exclude-doc-source" => exclude_doc_source = true,
            "--doc-restrict" => doc_restrict = true,
            "--doc-restrict-cap" => {
                let v = val!("--doc-restrict-cap");
                doc_restrict_cap = v.parse().unwrap_or_else(|_| die_tok(&format!("--doc-restrict-cap '{v}' is not a count")));
            }
            "--boundary-cap" => {
                let v = val!("--boundary-cap");
                boundary_cap = v.parse().unwrap_or_else(|_| die_tok(&format!("--boundary-cap '{v}' is not a count")));
            }
            "--boundary-strict" | "--strict" => {}
            "--jsonl" => {}
            "--summary" | "--summary-rows" => summary = true,
            "--top-k" => {
                let v = val!("--top-k");
                top_k = v.parse().unwrap_or_else(|_| die_tok(&format!("--top-k '{v}' is not a count")));
            }
            "--cross-doc" => die_tok(
                "CONSULT_TOKEN_CROSS_DOC_REFUSED: XSTK3 token policy is exact no-cross: SEP closes every document and TERM is never a branch",
            ),
            "--rows-v4" => die_tok(
                "CONSULT_TOKEN_ROWS_V4_UNSUPPORTED: token consult rows are version 5 with u32 symbols; --rows-v4 is byte-v3/v4 only",
            ),
            "--resume" => die_tok(
                "CONSULT_TOKEN_RESUME_UNSUPPORTED: token consult v1 requires a new output; byte consult --resume semantics are unchanged",
            ),
            "--bin" | "--binary" => die_tok(
                "CONSULT_TOKEN_BINARY_WINDOWS_UNSUPPORTED: token windows are JSONL in v1 (token ids in token coordinates)",
            ),
            "--corpus" | "--docs" => {
                let name = a.to_string();
                let _ = val!("--corpus/--docs");
                die_tok(&format!(
                    "CONSULT_TOKEN_BYTE_SPAN_UNSUPPORTED: {name} is optional byte-span mapping only and is not needed for token next-symbol histograms; token rows v5 carry token coordinates"
                ));
            }
            "--cache-gb" => {
                let _ = val!("--cache-gb");
                die_tok("CONSULT_TOKEN_CACHE_GB_UNSUPPORTED: token controls use the XSTK3 mapped engine; --cache-gb is a byte-consult SXI2 control");
            }
            "--stateless" => die_tok("CONSULT_TOKEN_STATELESS_UNSUPPORTED: consult --serve is the token online mode"),
            other if other.starts_with('-') => die_tok(&format!("unknown option '{other}'")),
            other => {
                if container.is_none() {
                    container = Some(other.to_string());
                } else {
                    die_tok(&format!("unexpected positional argument '{other}'"));
                }
            }
        }
        i += 1;
    }
    let container = container.unwrap_or_else(|| die_tok("need a container (--container FILE)"));
    if jobs == 0 {
        die_tok("--jobs must be at least 1");
    }
    if chunk_rows == 0 {
        die_tok("--chunk-rows must be at least 1");
    }
    if left == 0 || left as usize > TOKEN_CTX_MAX {
        die_tok(&format!("--left must be in 1..={TOKEN_CTX_MAX} tokens"));
    }
    if !(rss_gb.is_finite() && rss_gb >= 1.0) {
        die_tok("--rss-gb must be a finite number >= 1");
    }
    if doc_restrict_cap == 0 || boundary_cap == 0 {
        die_tok("--doc-restrict-cap and --boundary-cap must be >= 1");
    }
    if top_k > SUMMARY_TOPK_MAX {
        die_tok(&format!(
            "CONSULT_TOKEN_SUMMARY_TOPK_REFUSED: --top-k {top_k} exceeds {SUMMARY_TOPK_MAX}"
        ));
    }
    if top_k > 0 && !summary {
        die_tok("CONSULT_TOKEN_SUMMARY_FLAG_REQUIRED: --top-k is only valid with --summary (v5 full histograms are never truncated)");
    }
    if summary && serve {
        die_tok("CONSULT_TOKEN_SUMMARY_SERVE_CONFLICT: --summary is a batch row format flag; use XTQC1 summary operations in --serve");
    }
    if serve && (windows.is_some() || output.is_some()) {
        die_tok("--serve is a persistent online session and does not take --windows/--output");
    }
    if !serve && (windows.is_none() || output.is_none()) {
        die_tok("need --windows FILE and --output FILE (or use --serve for the online pointer session)");
    }
    TokenOpts {
        container,
        serve,
        windows,
        output,
        left,
        jobs,
        chunk_rows,
        rss_gb,
        exclude_source,
        exclude_doc_source,
        doc_restrict,
        doc_restrict_cap,
        boundary_cap,
        summary,
        top_k,
    }
}

pub(crate) fn token_consult_entry(args: &[String]) {
    let opts = parse_token_args(args);
    let index = Xstk3Index::open(&opts.container)
        .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_OPEN_REFUSED: {e}")));
    if opts.serve {
        token_serve(&index, &opts);
    } else {
        token_batch(&index, &opts);
    }
}

// ---------------------------------------------------------------- answers

#[derive(Debug, Clone)]
struct TokenAnswer {
    status: &'static str,
    raw_support: u64,
    content_support: u64,
    sep_count: u64,
    histogram: BTreeMap<u32, u64>,
}

fn empty_answer() -> TokenAnswer {
    TokenAnswer { status: "OFF_CORPUS", raw_support: 0, content_support: 0,
                  sep_count: 0, histogram: BTreeMap::new() }
}

fn status_code(s: &str) -> u8 {
    match s { "OFF_CORPUS" => 0, "FORCED" => 1, "FORK" => 2, _ => 0 }
}

fn valid_content_token(t: u32) -> bool {
    t <= CONTENT_MAX && (t as usize) < VOCAB_SIZE as usize
}

fn branch_vec(h: &BTreeMap<u32, u64>) -> Vec<(u32, u64)> {
    let mut v: Vec<(u32, u64)> = h.iter().map(|(&s, &c)| (s, c)).collect();
    v.sort_unstable_by(|a, b| b.1.cmp(&a.1).then(a.0.cmp(&b.0)));
    v
}

fn answer_from_query(q: &crate::xstk3::Xstk3Query) -> TokenAnswer {
    TokenAnswer {
        status: q.status,
        raw_support: q.raw_support,
        content_support: q.content_support,
        sep_count: q.sep_count,
        histogram: q.histogram.clone(),
    }
}

fn answer_from_ptr(index: &Xstk3Index, depth: u32, lo: u64, hi: u64) -> Result<TokenAnswer, String> {
    if depth == 0 || lo >= hi {
        return Ok(empty_answer());
    }
    let q = index
        .query_interval(lo, hi, u64::from(depth))
        .map_err(|e| e.to_string())?;
    Ok(answer_from_query(&q))
}

fn filtered_answer(
    index: &Xstk3Index,
    depth: u32,
    lo: u64,
    hi: u64,
    source_doc: Option<u64>,
    doc_restrict: bool,
    doc_excl: bool,
    cap: u64,
) -> Result<TokenAnswer, String> {
    if !doc_restrict && !doc_excl {
        return answer_from_ptr(index, depth, lo, hi)
            .map_err(|e| format!("CONSULT_TOKEN_QUERY_REFUSED: {e}"));
    }
    if depth == 0 || lo >= hi {
        return Ok(empty_answer());
    }
    let doc = source_doc.ok_or_else(|| {
        "CONSULT_TOKEN_DOC_SCOPE_REQUIRED: --doc-restrict/--exclude-doc-source need a valid index doc id in the window's 'doc' field".to_string()
    })?;
    if doc >= index.doc_count() {
        return Err(format!(
            "CONSULT_TOKEN_DOC_SCOPE_REQUIRED: window doc={doc} is not an index document (doc_count={})",
            index.doc_count()
        ));
    }
    if doc_restrict && doc_excl {
        return Ok(empty_answer());
    }
    let candidate_rows = hi - lo;
    if candidate_rows > cap {
        return Err(format!(
            "CONSULT_TOKEN_DOC_SCOPE_REFUSED: candidate context interval {candidate_rows} rows exceeds cap {cap}; raise --doc-restrict-cap/--boundary-cap or drop the document scope"
        ));
    }
    let loc = index
        .locate_interval(lo, hi, u64::from(depth), candidate_rows)
        .map_err(|e| e.to_string())?;
    let mut histogram: BTreeMap<u32, u64> = BTreeMap::new();
    for occ in &loc.occurrences {
        let keep = if doc_restrict { occ.doc_id == doc } else { occ.doc_id != doc };
        if keep {
            if occ.next_symbol == TERM_ID {
                return Err("CONSULT_TOKEN_QUERY_INCONSISTENT: TERM leaked from locate".into());
            }
            *histogram.entry(occ.next_symbol).or_insert(0) += 1;
        }
    }
    let raw: u64 = histogram.values().sum();
    let sep = histogram.get(&SEP_ID).copied().unwrap_or(0);
    let content = raw.saturating_sub(sep);
    Ok(TokenAnswer {
        status: if raw == 0 { "OFF_CORPUS" } else if histogram.len() == 1 { "FORCED" } else { "FORK" },
        raw_support: raw,
        content_support: content,
        sep_count: sep,
        histogram,
    })
}

fn apply_exclude_source(ans: &mut TokenAnswer, own: Option<u32>) {
    let Some(own) = own else { return };
    if own != SEP_ID && !valid_content_token(own) {
        return;
    }
    if let Some(c) = ans.histogram.get_mut(&own) {
        if *c > 0 {
            *c -= 1;
            if *c == 0 {
                ans.histogram.remove(&own);
            }
            ans.raw_support = ans.raw_support.saturating_sub(1);
            if own == SEP_ID {
                ans.sep_count = ans.sep_count.saturating_sub(1);
            } else {
                ans.content_support = ans.content_support.saturating_sub(1);
            }
            ans.status = if ans.raw_support == 0 {
                "OFF_CORPUS"
            } else if ans.histogram.len() == 1 {
                "FORCED"
            } else {
                "FORK"
            };
        }
    }
}

fn summarize_answer(ans: &TokenAnswer, top_k: u32) -> Xstk3Summary {
    Xstk3Summary::from_histogram(
        &ans.histogram,
        ans.raw_support,
        ans.content_support,
        ans.sep_count,
        top_k,
    )
    .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_SUMMARY_INCONSISTENT: {e}")))
}

// --------------------------------------------------------------- batch rows

#[derive(Debug, Clone)]
struct TokenWindow {
    doc: u64,
    base: Option<u64>,
    start: u64,
    left: u32,
    prefix: Vec<u32>,
    tokens: Vec<u32>,
}

fn json_u64_field(obj: &serde_json::Map<String, Value>, key: &str, path: &str) -> u64 {
    match obj.get(key) {
        Some(Value::Number(n)) => n.as_u64().unwrap_or_else(|| {
            die_tok(&format!("JSONL windows {path}: field '{key}' is not a non-negative integer"))
        }),
        Some(_) => die_tok(&format!("JSONL windows {path}: field '{key}' is not a number")),
        None => die_tok(&format!("JSONL windows {path}: window is missing required field '{key}'")),
    }
}

fn parse_token_array(v: &Value, field: &str, path: &str, allow_sep: bool,
                     max_len: usize) -> Vec<u32> {
    let arr = v.as_array().unwrap_or_else(|| {
        die_tok(&format!("JSONL token windows {path}: field '{field}' must be an array of token ids"))
    });
    if arr.len() > max_len {
        die_tok(&format!("JSONL token windows {path}: '{field}' length {} exceeds {max_len}",
                         arr.len()));
    }
    let mut out = Vec::with_capacity(arr.len());
    for (i, x) in arr.iter().enumerate() {
        let t = x.as_u64().unwrap_or_else(|| {
            die_tok(&format!("JSONL token windows {path}: {field}[{i}] is not a non-negative integer"))
        });
        if t > u64::from(u32::MAX) {
            die_tok(&format!("JSONL token windows {path}: {field}[{i}]={t} exceeds u32 token range"));
        }
        let t = t as u32;
        if t == TERM_ID {
            die_tok(&format!("JSONL token windows {path}: {field}[{i}]=TERM({TERM_ID}) is forbidden"));
        }
        if t == SEP_ID {
            if !allow_sep {
                die_tok(&format!("JSONL token windows {path}: {field}[{i}]=SEP({SEP_ID}) is not a context content token"));
            }
        } else if !valid_content_token(t) {
            die_tok(&format!("JSONL token windows {path}: {field}[{i}]={t} is outside content alphabet 0..={CONTENT_MAX}"));
        }
        out.push(t);
    }
    out
}

fn parse_token_window(line: &[u8], path: &str, default_left: u32) -> TokenWindow {
    let v: Value = serde_json::from_slice(line).unwrap_or_else(|e| {
        die_tok(&format!("JSONL token windows {path}: unparsable window line: {e}"))
    });
    let obj = v.as_object().unwrap_or_else(|| {
        die_tok(&format!("JSONL token windows {path}: a window must be a JSON object"))
    });
    let doc = json_u64_field(obj, "doc", path);
    let start = match obj.get("start") {
        None => 0,
        Some(_) => json_u64_field(obj, "start", path),
    };
    let base = match obj.get("base") {
        None => None,
        Some(_) => Some(json_u64_field(obj, "base", path)),
    };
    let left = match obj.get("left") {
        None => default_left,
        Some(_) => {
            let x = json_u64_field(obj, "left", path);
            u32::try_from(x).unwrap_or(u32::MAX)
        }
    };
    if left == 0 || left as usize > TOKEN_CTX_MAX {
        die_tok(&format!("JSONL token windows {path}: left={left} outside 1..={TOKEN_CTX_MAX}"));
    }
    let prefix = match obj.get("prefix") {
        None => Vec::new(),
        Some(v) => parse_token_array(v, "prefix", path, false, TOKEN_WINDOW_LEN_MAX),
    };
    let tokens_v = obj.get("tokens").unwrap_or_else(|| {
        die_tok(&format!("JSONL token windows {path}: window is missing required field 'tokens' (token id array in token coordinates)"))
    });
    let tokens = parse_token_array(tokens_v, "tokens", path, true, TOKEN_WINDOW_LEN_MAX);
    if tokens.is_empty() {
        die_tok(&format!("JSONL token windows {path}: 'tokens' must have length >= 1"));
    }
    TokenWindow { doc, base, start, left, prefix, tokens }
}

fn encode_token_row(
    out: &mut Vec<u8>,
    ctxlen: u16,
    flags: u16,
    doc: u64,
    off: u64,
    width: u64,
    eof: u64,
    branches: &[(u32, u64)],
    docid: u64,
    base: u64,
    depth: u64,
) {
    out.clear();
    out.extend_from_slice(&(branches.len() as u32).to_le_bytes());
    out.extend_from_slice(&ctxlen.to_le_bytes());
    out.extend_from_slice(&flags.to_le_bytes());
    out.extend_from_slice(&doc.to_le_bytes());
    out.extend_from_slice(&off.to_le_bytes());
    out.extend_from_slice(&width.to_le_bytes());
    out.extend_from_slice(&eof.to_le_bytes());
    for &(sym, cnt) in branches {
        out.extend_from_slice(&sym.to_le_bytes());
        out.extend_from_slice(&cnt.to_le_bytes());
    }
    out.extend_from_slice(&docid.to_le_bytes());
    out.extend_from_slice(&base.to_le_bytes());
    out.extend_from_slice(&depth.to_le_bytes());
}

fn encode_token_summary_row(
    out: &mut Vec<u8>,
    ctxlen: u16,
    flags: u16,
    doc: u64,
    off: u64,
    sum: &Xstk3Summary,
    docid: u64,
    base: u64,
    depth: u64,
) {
    out.clear();
    out.extend_from_slice(&(sum.top_k.len() as u32).to_le_bytes());
    out.extend_from_slice(&ctxlen.to_le_bytes());
    out.extend_from_slice(&flags.to_le_bytes());
    out.extend_from_slice(&doc.to_le_bytes());
    out.extend_from_slice(&off.to_le_bytes());
    out.extend_from_slice(&sum.raw_support.to_le_bytes());
    out.extend_from_slice(&sum.sep_count.to_le_bytes());
    out.extend_from_slice(&sum.content_support.to_le_bytes());
    out.extend_from_slice(&sum.distinct_support.to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&sum.entropy_bits_q32_32.to_le_bytes());
    out.extend_from_slice(&sum.top1_count.to_le_bytes());
    out.extend_from_slice(&sum.top2_count.to_le_bytes());
    out.extend_from_slice(&sum.singleton_count.to_le_bytes());
    out.extend_from_slice(&sum.simpson_q32_32.to_le_bytes());
    out.extend_from_slice(&sum.sum_count_sq_lo.to_le_bytes());
    out.extend_from_slice(&sum.sum_count_sq_hi.to_le_bytes());
    out.extend_from_slice(&sum.boundary_fraction_q32_32.to_le_bytes());
    out.extend_from_slice(&0u64.to_le_bytes());
    for &(sym, cnt) in &sum.top_k {
        out.extend_from_slice(&sym.to_le_bytes());
        out.extend_from_slice(&cnt.to_le_bytes());
    }
    out.extend_from_slice(&docid.to_le_bytes());
    out.extend_from_slice(&base.to_le_bytes());
    out.extend_from_slice(&depth.to_le_bytes());
    debug_assert_eq!(out.len(), 128 + 12 * sum.top_k.len() + 24);
}

struct BatchWriter {
    out: BufWriter<File>,
    journal: File,
    hasher: Sha256,
    output_bytes: u64,
    positions: u64,
    windows_done: u64,
    windows_bytes_done: u64,
    commits: u64,
    rows_since_commit: u64,
    chunk_rows: u64,
}

impl BatchWriter {
    fn open(opts: &TokenOpts, index: &Xstk3Index) -> Self {
        let output = opts.output.as_ref().unwrap();
        let row_version: u32 = if opts.summary { 6 } else { TOKEN_CONSULT_VERSION };
        let row_format = if opts.summary { "token_summary_rows" } else { "token_rows" };
        let journal_path = format!("{output}.journal");
        let mut out_file = std::fs::OpenOptions::new()
            .create_new(true)
            .write(true)
            .open(output)
            .unwrap_or_else(|e| die_tok(&format!("create output {output}: {e}")));
        let header = {
            let mut h = Vec::with_capacity(16);
            h.extend_from_slice(TOKEN_CONSULT_MAGIC);
            h.extend_from_slice(&row_version.to_le_bytes());
            h.extend_from_slice(&ALPHABET.to_le_bytes());
            h
        };
        out_file.write_all(&header)
            .unwrap_or_else(|e| die_tok(&format!("write header {output}: {e}")));
        out_file.sync_data().unwrap_or_else(|e| die_tok(&format!("fsync {output}: {e}")));
        let journal = std::fs::OpenOptions::new()
            .create(true)
            .write(true)
            .truncate(true)
            .open(&journal_path)
            .unwrap_or_else(|e| die_tok(&format!("open journal {journal_path}: {e}")));
        let h = &index.header();
        let logical = bytes32_to_hex(&h.identity.logical_index_sha256);
        let excl = match (opts.exclude_source, opts.exclude_doc_source) {
            (false, false) => "none",
            (true, false) => "position",
            (false, true) => "document",
            (true, true) => "position+document",
        };
        let open_line = format!(
            "CONSULT_OPEN container={} container_bytes={} logical_index_sha256={} format={row_format} version={row_version} alphabet={} vocab_size={} separator_id={} terminator_id={} docs={} tokens={} symbols={} population=in_index output={} windows={} windows_format=jsonl jobs={} chunk_rows={} left_default={} rss_gb_recorded={} exclude_source={} exclude_doc_source={} support_exclusion={} doc_restrict={} doc_restrict_cap={} boundary_mode=exact_no_cross policy={} virtual_end_count=1 stored_separator_count=0 stored_terminator_count=0 internal_end_code={} internal_symbol_bias={} internal_sigma={} internal_content_max={} word_bits={} terminator_in_histogram=0 sep_in_histogram=1 tokenizer_required_for_next_symbol=0 summary_rows={} top_k={}",
            opts.container,
            std::fs::metadata(&opts.container).map(|m| m.len()).unwrap_or(0),
            logical,
            ALPHABET, VOCAB_SIZE, SEP_ID, TERM_ID,
            h.doc_count, h.token_count, h.symbol_count,
            output,
            opts.windows.as_ref().unwrap(), opts.jobs, opts.chunk_rows, opts.left,
            opts.rss_gb, u8::from(opts.exclude_source), u8::from(opts.exclude_doc_source),
            excl, u8::from(opts.doc_restrict), opts.doc_restrict_cap,
            BOUNDARY_POLICY, INTERNAL_END_CODE, INTERNAL_SYMBOL_BIAS, INTERNAL_SIGMA,
            INTERNAL_CONTENT_MAX, WORD_BITS,
            u8::from(opts.summary), opts.top_k,
        );
        let mut me = BatchWriter {
            out: BufWriter::with_capacity(1 << 20, out_file),
            journal,
            hasher: Sha256::new(),
            output_bytes: header.len() as u64,
            positions: 0,
            windows_done: 0,
            windows_bytes_done: 0,
            commits: 0,
            rows_since_commit: 0,
            chunk_rows: opts.chunk_rows,
        };
        me.journal_line(&open_line);
        me
    }
    fn journal_line(&mut self, s: &str) {
        let mut b = s.as_bytes().to_vec();
        b.push(b'\n');
        self.journal.write_all(&b)
            .unwrap_or_else(|e| die_tok(&format!("journal write: {e}")));
        self.journal.sync_data()
            .unwrap_or_else(|e| die_tok(&format!("journal fsync: {e}")));
    }
    fn write_row(&mut self, row: &[u8]) {
        self.out.write_all(row).unwrap_or_else(|e| die_tok(&format!("write row: {e}")));
        self.hasher.update(row);
        self.output_bytes += row.len() as u64;
        self.positions += 1;
        self.rows_since_commit += 1;
        if self.rows_since_commit >= self.chunk_rows {
            self.commit();
        }
    }
    fn commit(&mut self) {
        if self.rows_since_commit == 0 {
            return;
        }
        self.out.flush().unwrap_or_else(|e| die_tok(&format!("flush output: {e}")));
        if let Some(f) = self.out.get_ref().try_clone().ok() {
            f.sync_data().unwrap_or_else(|e| die_tok(&format!("fsync output: {e}")));
        }
        self.commits += 1;
        let line = format!(
            "CONSULT_COMMIT seq={} positions_done={} windows_done={} windows_bytes_done={} output_bytes={} rows_sha256={}",
            self.commits, self.positions, self.windows_done, self.windows_bytes_done,
            self.output_bytes, hex_digest(&self.hasher.clone().finalize())
        );
        self.journal_line(&line);
        self.rows_since_commit = 0;
    }
    fn finish(mut self, started: Instant, rss_peak_kb: u64) -> (u64, u64, String) {
        self.commit();
        self.out.flush().unwrap_or_else(|e| die_tok(&format!("flush output: {e}")));
        if let Some(f) = self.out.get_ref().try_clone().ok() {
            f.sync_data().unwrap_or_else(|e| die_tok(&format!("fsync output: {e}")));
        }
        let sha = hex_digest(&self.hasher.clone().finalize());
        let secs = started.elapsed().as_secs_f64();
        let line = format!(
            "CONSULT_DONE positions={} windows={} seconds={:.3} positions_per_s={:.1} output_bytes={} rows_sha256={} commits={} peak_rss_kb={} peak_rss_gb={:.3}",
            self.positions, self.windows_done, secs,
            if secs > 0.0 { self.positions as f64 / secs } else { 0.0 },
            self.output_bytes, sha, self.commits, rss_peak_kb,
            rss_peak_kb as f64 / (1024.0 * 1024.0)
        );
        self.journal_line(&line);
        (self.positions, self.output_bytes, sha)
    }
}

fn proc_rss_kb() -> u64 {
    let s = std::fs::read_to_string("/proc/self/status").unwrap_or_default();
    for line in s.lines() {
        if let Some(rest) = line.strip_prefix("VmRSS:") {
            return rest.split_whitespace().next().and_then(|x| x.parse().ok()).unwrap_or(0);
        }
    }
    0
}
fn proc_hwm_kb() -> u64 {
    let s = std::fs::read_to_string("/proc/self/status").unwrap_or_default();
    for line in s.lines() {
        if let Some(rest) = line.strip_prefix("VmHWM:") {
            return rest.split_whitespace().next().and_then(|x| x.parse().ok()).unwrap_or(0);
        }
    }
    0
}

fn token_batch(index: &Xstk3Index, opts: &TokenOpts) {
    let started = Instant::now();
    let windows_path = opts.windows.as_ref().unwrap();
    let f = File::open(windows_path)
        .unwrap_or_else(|e| die_tok(&format!("open windows {windows_path}: {e}")));
    let mut reader = BufReader::with_capacity(1 << 20, f);
    let mut writer = BatchWriter::open(opts, index);
    let mut line = Vec::new();
    let mut peak_rss = proc_rss_kb();

    eprintln!(
        "CONSULT_TOKEN_READY container={} alphabet={} docs={} tokens={} symbols={} logical_index_sha256={} format={} version={} online=0",
        opts.container, ALPHABET, index.doc_count(), index.token_count(), index.symbol_count(),
        bytes32_to_hex(&index.header().identity.logical_index_sha256),
        if opts.summary { "token_summary_rows" } else { "token_rows" },
        if opts.summary { 6 } else { TOKEN_CONSULT_VERSION }
    );

    let mut rows_buf: Vec<u8> = Vec::with_capacity(1024);
    loop {
        line.clear();
        let n = reader.read_until(b'\n', &mut line)
            .unwrap_or_else(|e| die_tok(&format!("read windows {windows_path}: {e}")));
        if n == 0 {
            break;
        }
        if line.len() > TOKEN_WINDOW_LINE_MAX {
            die_tok(&format!(
                "CONSULT_TOKEN_WINDOW_TOO_LINE_LONG: line {} bytes exceeds {TOKEN_WINDOW_LINE_MAX}",
                line.len()
            ));
        }
        if line.last() != Some(&b'\n') {
            die_tok(&format!(
                "JSONL token windows {windows_path}: last line has no trailing newline (torn window set refused)"
            ));
        }
        let line_no_nl = &line[..line.len() - 1];
        if line_no_nl.iter().all(|b| b.is_ascii_whitespace()) {
            writer.windows_bytes_done += n as u64;
            continue;
        }
        let win = parse_token_window(line_no_nl, windows_path, opts.left);
        // Resolve the token-coordinate base. A valid index doc supplies its
        // content_start; a non-index doc may state an explicit base (or 0).
        let (docid, resolved_base) = if win.doc < index.doc_count() {
            let row = index.doc_row(win.doc)
                .unwrap_or_else(|e| die_tok(&format!("doc_row({}): {e}", win.doc)));
            if let Some(b) = win.base {
                if b != row.content_start {
                    die_tok(&format!(
                        "CONSULT_TOKEN_BASE_MISMATCH: window doc={} base={} disagrees with index doc content_start={}",
                        win.doc, b, row.content_start
                    ));
                }
            }
            (win.doc, row.content_start)
        } else {
            (DOCID_ABSENT, win.base.unwrap_or(0))
        };

        // Rolling bounded context of the last <=left content tokens. SEP in
        // `tokens` is a document-end position and resets the context.
        let mut ctx: VecDeque<u32> = VecDeque::with_capacity(win.left as usize + 1);
        let mut truncated = false;
        let prefix_start = win.prefix.len().saturating_sub(win.left as usize);
        if prefix_start > 0 {
            truncated = true;
        }
        for &t in &win.prefix[prefix_start..] {
            ctx.push_back(t);
        }
        let mut ctx_ptr: Option<(u64, u64, u32)> = {
            // pointer segment for current context when no sliding drop happened
            let mut lo = 0u64;
            let mut hi = index.header().symbol_count;
            for &t in &ctx {
                match index.extend_interval(lo, hi, t) {
                    Ok((nlo, nhi, _)) => { lo = nlo; hi = nhi; }
                    Err(e) => die_tok(&format!("CONSULT_TOKEN_QUERY_REFUSED: {e}")),
                }
            }
            Some((lo, hi, ctx.len() as u32))
        };

        let mut next_off = resolved_base.checked_add(win.start).unwrap_or_else(|| {
            die_tok("token coordinate base+start overflow")
        });
        for (i, &own_tok) in win.tokens.iter().enumerate() {
            // The current context pointer (recompute after a left-window slide).
            let (lo, hi, depth) = match ctx_ptr {
                Some((l, h, d)) if d as usize == ctx.len() => (l, h, d),
                _ => {
                    let mut lo = 0u64;
                    let mut hi = index.header().symbol_count;
                    for &t in &ctx {
                        let (nlo, nhi, _) = index.extend_interval(lo, hi, t)
                            .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_QUERY_REFUSED: {e}")));
                        lo = nlo;
                        hi = nhi;
                    }
                    ctx_ptr = Some((lo, hi, ctx.len() as u32));
                    (lo, hi, ctx.len() as u32)
                }
            };
            let plain_summary = opts.summary
                && !opts.exclude_source
                && !opts.doc_restrict
                && !opts.exclude_doc_source;
            if plain_summary {
                let sum = if depth == 0 || lo >= hi {
                    let empty = BTreeMap::new();
                    Xstk3Summary::from_histogram(&empty, 0, 0, 0, opts.top_k)
                        .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_SUMMARY_INCONSISTENT: {e}")))
                } else {
                    index
                        .summarize_interval(lo, hi, u64::from(depth), opts.top_k)
                        .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_SUMMARY_REFUSED: {e}")))
                };
                let mut flags = 0u16;
                if sum.sep_count > 0 { flags |= ROW_FLAG_EOF; }
                if truncated { flags |= ROW_FLAG_TRUNCATED; }
                encode_token_summary_row(
                    &mut rows_buf,
                    depth.min(u32::from(u16::MAX)) as u16,
                    flags,
                    win.doc,
                    next_off,
                    &sum,
                    docid,
                    resolved_base,
                    win.start + i as u64,
                );
                writer.write_row(&rows_buf);
            } else {
                let doc_scope = if docid != DOCID_ABSENT { Some(docid) } else { None };
                let mut ans = filtered_answer(
                    index, depth, lo, hi, doc_scope,
                    opts.doc_restrict, opts.exclude_doc_source,
                    if opts.doc_restrict { opts.doc_restrict_cap } else { opts.boundary_cap },
                ).unwrap_or_else(|e| die_tok(&e));
                let own = if own_tok == SEP_ID { Some(SEP_ID) } else { Some(own_tok) };
                if opts.exclude_source {
                    apply_exclude_source(&mut ans, own);
                }
                let branches = if opts.summary { Vec::new() } else { branch_vec(&ans.histogram) };
                if ans.histogram.get(&SEP_ID).copied().unwrap_or(0) != ans.sep_count {
                    die_tok("CONSULT_TOKEN_QUERY_INCONSISTENT: SEP branch != sep_count");
                }
                if !opts.summary {
                    let mut sum = 0u64;
                    for &(sym, cnt) in &branches {
                        if sym == TERM_ID {
                            die_tok("CONSULT_TOKEN_QUERY_INCONSISTENT: TERM leaked into histogram");
                        }
                        if cnt == 0 {
                            die_tok("CONSULT_TOKEN_QUERY_INCONSISTENT: zero branch count");
                        }
                        sum += cnt;
                    }
                    if sum != ans.raw_support {
                        die_tok(&format!(
                            "CONSULT_TOKEN_QUERY_INCONSISTENT: branch sum {sum} != raw_support {}",
                            ans.raw_support
                        ));
                    }
                }
                let mut flags = 0u16;
                if ans.sep_count > 0 { flags |= ROW_FLAG_EOF; }
                if truncated { flags |= ROW_FLAG_TRUNCATED; }
                if opts.exclude_source { flags |= ROW_FLAG_EXCLUDED; }
                if opts.doc_restrict { flags |= ROW_FLAG_RESTRICTED; }
                if opts.exclude_doc_source { flags |= ROW_FLAG_DOC_EXCLUDED; }
                if opts.summary {
                    let sum = summarize_answer(&ans, opts.top_k);
                    encode_token_summary_row(
                        &mut rows_buf,
                        depth.min(u32::from(u16::MAX)) as u16,
                        flags,
                        win.doc,
                        next_off,
                        &sum,
                        docid,
                        resolved_base,
                        win.start + i as u64,
                    );
                } else {
                    encode_token_row(
                        &mut rows_buf,
                        depth.min(u32::from(u16::MAX)) as u16,
                        flags,
                        win.doc,
                        next_off,
                        ans.raw_support,
                        ans.sep_count,
                        &branches,
                        docid,
                        resolved_base,
                        win.start + i as u64,
                    );
                }
                writer.write_row(&rows_buf);
            }

            // Advance the rolling context by consuming this window's position token.
            if own_tok == SEP_ID {
                ctx.clear();
                truncated = false;
                ctx_ptr = Some((0, index.header().symbol_count, 0));
            } else {
                ctx.push_back(own_tok);
                if ctx.len() > win.left as usize {
                    ctx.pop_front();
                    truncated = true;
                    ctx_ptr = None;
                } else if let Some((l, h, d)) = ctx_ptr {
                    if d as usize + 1 == ctx.len() {
                        match index.extend_interval(l, h, own_tok) {
                            Ok((nl, nh, _)) => ctx_ptr = Some((nl, nh, ctx.len() as u32)),
                            Err(e) => die_tok(&format!("CONSULT_TOKEN_QUERY_REFUSED: {e}")),
                        }
                    } else {
                        ctx_ptr = None;
                    }
                }
            }
            next_off += 1;
            if writer.positions % 8192 == 0 {
                peak_rss = peak_rss.max(proc_rss_kb());
            }
        }
        writer.windows_done += 1;
        writer.windows_bytes_done += n as u64;
    }
    peak_rss = peak_rss.max(proc_hwm_kb());
    let (positions, output_bytes, sha) = writer.finish(started, peak_rss);
    eprintln!(
        "CONSULT_TOKEN_STATS positions={positions} output_bytes={output_bytes} rows_sha256={sha} peak_rss_kb={peak_rss} alphabet={ALPHABET} version={}",
        if opts.summary { 6 } else { TOKEN_CONSULT_VERSION }
    );
}

// ------------------------------------------------------------ online protocol

#[derive(Clone, Copy, Debug)]
struct TokenPtr {
    depth: u32,
    lo: u64,
    hi: u64,
}

fn index_tag(index: &Xstk3Index) -> u64 {
    let b = &index.header().identity.logical_index_sha256;
    u64::from_le_bytes(b[0..8].try_into().unwrap())
}

fn encode_ptr(index: &Xstk3Index, p: TokenPtr) -> [u8; 32] {
    let mut out = [0u8; 32];
    out[0..4].copy_from_slice(TOKEN_PTR_MAGIC);
    out[4..8].copy_from_slice(&p.depth.to_le_bytes());
    out[8..16].copy_from_slice(&p.lo.to_le_bytes());
    out[16..24].copy_from_slice(&p.hi.to_le_bytes());
    out[24..32].copy_from_slice(&index_tag(index).to_le_bytes());
    out
}

fn decode_ptr(index: &Xstk3Index, b: &[u8]) -> Result<TokenPtr, String> {
    if b.len() != 32 || &b[0..4] != TOKEN_PTR_MAGIC {
        return Err("CONSULT_TOKEN_PROTOCOL_BAD_POINTER: expected 32-byte XTP1 pointer".into());
    }
    let depth = u32::from_le_bytes(b[4..8].try_into().unwrap());
    let lo = u64::from_le_bytes(b[8..16].try_into().unwrap());
    let hi = u64::from_le_bytes(b[16..24].try_into().unwrap());
    let tag = u64::from_le_bytes(b[24..32].try_into().unwrap());
    if tag != index_tag(index) {
        return Err("CONSULT_TOKEN_PROTOCOL_PTR_INDEX_MISMATCH: pointer belongs to a different index".into());
    }
    if depth as usize > ONLINE_MAX_DEPTH {
        return Err(format!("CONSULT_TOKEN_DEPTH_REFUSED: pointer depth {depth} exceeds {ONLINE_MAX_DEPTH}"));
    }
    let n = index.header().symbol_count;
    if lo > hi || hi > n {
        return Err(format!("CONSULT_TOKEN_PROTOCOL_BAD_POINTER: interval [{lo},{hi}) outside N={n}"));
    }
    Ok(TokenPtr { depth, lo, hi })
}

fn read_frame(input: &mut impl Read) -> Option<Vec<u8>> {
    let mut hdr = [0u8; 4];
    let n = input.read(&mut hdr[..1]).unwrap_or_else(|e| die_tok(&format!("read frame: {e}")));
    if n == 0 {
        return None;
    }
    input.read_exact(&mut hdr[1..]).unwrap_or_else(|e| {
        die_tok(&format!("CONSULT_TOKEN_PROTOCOL_TRUNCATED: frame header: {e}"))
    });
    let len = u32::from_le_bytes(hdr) as usize;
    if len > ONLINE_FRAME_MAX {
        die_tok(&format!(
            "CONSULT_TOKEN_PROTOCOL_FRAME_TOO_LARGE: {len} > {ONLINE_FRAME_MAX}"
        ));
    }
    let mut data = vec![0u8; len];
    input.read_exact(&mut data).unwrap_or_else(|e| {
        die_tok(&format!("CONSULT_TOKEN_PROTOCOL_TRUNCATED: frame body: {e}"))
    });
    Some(data)
}

fn write_frame(out: &mut impl Write, payload: &[u8]) {
    out.write_all(&(payload.len() as u32).to_le_bytes())
        .unwrap_or_else(|e| die_tok(&format!("write reply frame: {e}")));
    out.write_all(payload)
        .unwrap_or_else(|e| die_tok(&format!("write reply payload: {e}")));
    out.flush().unwrap_or_else(|e| die_tok(&format!("flush reply: {e}")));
}

fn encode_answer_reply(index: &Xstk3Index, ptr: TokenPtr, ans: &TokenAnswer, ns: u64) -> Vec<u8> {
    let branches = branch_vec(&ans.histogram);
    let mut out = Vec::with_capacity(76 + 12 * branches.len());
    out.push(0x81);
    out.push(status_code(ans.status));
    out.extend_from_slice(&0u16.to_le_bytes());
    out.extend_from_slice(&encode_ptr(index, ptr));
    out.extend_from_slice(&ans.raw_support.to_le_bytes());
    out.extend_from_slice(&ans.content_support.to_le_bytes());
    out.extend_from_slice(&ans.sep_count.to_le_bytes());
    out.extend_from_slice(&(branches.len() as u32).to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&ns.to_le_bytes());
    for (sym, cnt) in branches {
        out.extend_from_slice(&sym.to_le_bytes());
        out.extend_from_slice(&cnt.to_le_bytes());
    }
    out
}

fn parse_top_k_byte(b: u8) -> u32 {
    let k = u32::from(b);
    if k > SUMMARY_TOPK_MAX {
        die_tok(&format!(
            "CONSULT_TOKEN_SUMMARY_TOPK_REFUSED: top_k {k} exceeds {SUMMARY_TOPK_MAX}"
        ));
    }
    k
}

fn summary_for_ptr(index: &Xstk3Index, ptr: TokenPtr, top_k: u32) -> Xstk3Summary {
    if ptr.depth == 0 || ptr.lo >= ptr.hi {
        let empty = BTreeMap::new();
        Xstk3Summary::from_histogram(&empty, 0, 0, 0, top_k)
            .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_SUMMARY_INCONSISTENT: {e}")))
    } else {
        index
            .summarize_interval(ptr.lo, ptr.hi, u64::from(ptr.depth), top_k)
            .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_SUMMARY_REFUSED: {e}")))
    }
}

fn encode_summary_reply(
    index: &Xstk3Index,
    ptr: TokenPtr,
    sum: &Xstk3Summary,
    top_k: u32,
    query_ns: u64,
) -> Vec<u8> {
    let mut out = Vec::with_capacity(140 + 12 * sum.top_k.len());
    out.push(0x85);
    out.push(1);
    out.extend_from_slice(&(top_k as u16).to_le_bytes());
    out.extend_from_slice(&encode_ptr(index, ptr));
    out.extend_from_slice(&sum.encode_core(query_ns));
    for &(sym, cnt) in &sum.top_k {
        out.extend_from_slice(&sym.to_le_bytes());
        out.extend_from_slice(&cnt.to_le_bytes());
    }
    out
}

fn encode_ladder_reply(
    index: &Xstk3Index,
    entries: &[(u32, TokenPtr, Xstk3Summary, u64)],
    top_k: u32,
) -> Vec<u8> {
    let mut total = 8usize;
    for (_, _, sum, _) in entries {
        total += 140 + 12 * sum.top_k.len();
    }
    let mut out = Vec::with_capacity(total);
    out.push(0x86);
    out.push(1);
    out.extend_from_slice(&(entries.len() as u16).to_le_bytes());
    out.extend_from_slice(&(top_k as u16).to_le_bytes());
    out.extend_from_slice(&0u16.to_le_bytes());
    for (depth, ptr, sum, ns) in entries {
        out.extend_from_slice(&depth.to_le_bytes());
        out.extend_from_slice(&encode_ptr(index, *ptr));
        out.extend_from_slice(&sum.encode_core(*ns));
        for &(sym, cnt) in &sum.top_k {
            out.extend_from_slice(&sym.to_le_bytes());
            out.extend_from_slice(&cnt.to_le_bytes());
        }
    }
    out
}

fn subtract_own_symbol(hist: &mut BTreeMap<u32, u64>, own: u32) {
    if let Some(c) = hist.get_mut(&own) {
        if *c > 0 {
            *c -= 1;
            if *c == 0 {
                hist.remove(&own);
            }
        }
    }
}

fn summary_from_filtered_hist(
    hist: &BTreeMap<u32, u64>,
    top_k: u32,
) -> Xstk3Summary {
    let raw: u64 = hist.values().sum();
    let sep = hist.get(&SEP_ID).copied().unwrap_or(0);
    let content = raw.saturating_sub(sep);
    Xstk3Summary::from_histogram(hist, raw, content, sep, top_k)
        .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_SUMMARY_INCONSISTENT: {e}")))
}

fn summarize_scoped(
    index: &Xstk3Index,
    opts: &TokenOpts,
    ptr: TokenPtr,
    top_k: u32,
    doc_id: u64,
    own_symbol: u32,
    flags: u8,
) -> (Xstk3Summary, u64) {
    if flags & !7 != 0 {
        die_tok(&format!(
            "CONSULT_TOKEN_SCOPE_FLAGS_REFUSED: flags 0x{flags:02x} use only bits 0(own),1(doc_restrict),2(exclude_doc)"
        ));
    }
    let excl_own = flags & 1 != 0;
    let doc_restrict = flags & 2 != 0;
    let doc_excl = flags & 4 != 0;
    if excl_own && (own_symbol == TERM_ID || own_symbol > SEP_ID) {
        die_tok(&format!(
            "CONSULT_TOKEN_INVALID_PATTERN: own symbol {own_symbol} is not content or SEP"
        ));
    }
    if (doc_restrict || doc_excl) && doc_id >= index.doc_count() {
        die_tok(&format!(
            "CONSULT_TOKEN_DOC_SCOPE_REQUIRED: doc_id {doc_id} is not an index document (doc_count={})",
            index.doc_count()
        ));
    }
    let t0 = Instant::now();
    let sum = if ptr.depth == 0 || ptr.lo >= ptr.hi {
        let empty = BTreeMap::new();
        Xstk3Summary::from_histogram(&empty, 0, 0, 0, top_k)
            .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_SUMMARY_INCONSISTENT: {e}")))
    } else if doc_restrict && doc_excl {
        let empty = BTreeMap::new();
        Xstk3Summary::from_histogram(&empty, 0, 0, 0, top_k)
            .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_SUMMARY_INCONSISTENT: {e}")))
    } else if doc_restrict || doc_excl {
        let candidate_rows = ptr.hi - ptr.lo;
        let cap = if doc_restrict { opts.doc_restrict_cap } else { opts.boundary_cap };
        if candidate_rows > cap {
            die_tok(&format!(
                "CONSULT_TOKEN_DOC_SCOPE_REFUSED: candidate context interval {candidate_rows} rows exceeds cap {cap}; raise --doc-restrict-cap/--boundary-cap or drop the document scope"
            ));
        }
        let loc = index
            .locate_interval(ptr.lo, ptr.hi, u64::from(ptr.depth), candidate_rows)
            .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_QUERY_REFUSED: {e}")));
        let mut hist: BTreeMap<u32, u64> = BTreeMap::new();
        for occ in &loc.occurrences {
            let keep = if doc_restrict { occ.doc_id == doc_id } else { occ.doc_id != doc_id };
            if keep {
                if occ.next_symbol == TERM_ID {
                    die_tok("CONSULT_TOKEN_QUERY_INCONSISTENT: TERM leaked from locate");
                }
                *hist.entry(occ.next_symbol).or_insert(0) += 1;
            }
        }
        if excl_own {
            subtract_own_symbol(&mut hist, own_symbol);
        }
        summary_from_filtered_hist(&hist, top_k)
    } else if excl_own {
        let q = index
            .query_interval(ptr.lo, ptr.hi, u64::from(ptr.depth))
            .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_QUERY_REFUSED: {e}")));
        let mut hist = q.histogram;
        subtract_own_symbol(&mut hist, own_symbol);
        summary_from_filtered_hist(&hist, top_k)
    } else {
        index
            .summarize_interval(ptr.lo, ptr.hi, u64::from(ptr.depth), top_k)
            .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_SUMMARY_REFUSED: {e}")))
    };
    (sum, t0.elapsed().as_nanos() as u64)
}

fn encode_count_reply(
    index: &Xstk3Index,
    ptr: TokenPtr,
    symbol: u32,
    count: u64,
    raw_support: u64,
    query_ns: u64,
) -> Vec<u8> {
    let mut out = Vec::with_capacity(68);
    out.push(0x89);
    out.push(1);
    out.extend_from_slice(&0u16.to_le_bytes());
    out.extend_from_slice(&encode_ptr(index, ptr));
    out.extend_from_slice(&symbol.to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&count.to_le_bytes());
    out.extend_from_slice(&raw_support.to_le_bytes());
    out.extend_from_slice(&query_ns.to_le_bytes());
    debug_assert_eq!(out.len(), 68);
    out
}

fn token_serve(index: &Xstk3Index, opts: &TokenOpts) {
    let mut input = std::io::stdin().lock();
    let stdout = std::io::stdout();
    let mut output = BufWriter::new(stdout.lock());
    let h = index.header();
    let logical = bytes32_to_hex(&h.identity.logical_index_sha256);
    eprintln!(
        "CONSULT_TOKEN_READY container={} alphabet={} vocab_size={} separator_id={} terminator_id={} docs={} tokens={} symbols={} logical_index_sha256={} online=1 protocol=XTQC1 max_depth={} max_locate={}",
        opts.container, ALPHABET, VOCAB_SIZE, SEP_ID, TERM_ID,
        h.doc_count, h.token_count, h.symbol_count, logical,
        ONLINE_MAX_DEPTH, ONLINE_MAX_LOCATE
    );
    let root = TokenPtr { depth: 0, lo: 0, hi: h.symbol_count };
    let hello = read_frame(&mut input).unwrap_or_else(|| {
        die_tok("CONSULT_TOKEN_PROTOCOL_HELLO_REQUIRED: EOF before XTQC1 HELLO")
    });
    if hello.as_slice() != ONLINE_PROTOCOL {
        die_tok("CONSULT_TOKEN_PROTOCOL_HELLO_REQUIRED: first frame must be literal XTQC1");
    }
    let mut reply = Vec::with_capacity(133);
    reply.extend_from_slice(ONLINE_PROTOCOL);
    reply.extend_from_slice(&ALPHABET.to_le_bytes());
    reply.extend_from_slice(&VOCAB_SIZE.to_le_bytes());
    reply.extend_from_slice(&SEP_ID.to_le_bytes());
    reply.extend_from_slice(&TERM_ID.to_le_bytes());
    reply.extend_from_slice(&h.doc_count.to_le_bytes());
    reply.extend_from_slice(&h.token_count.to_le_bytes());
    reply.extend_from_slice(&h.symbol_count.to_le_bytes());
    // XSTK3 has no stored SEP/TERM symbols: both stored counts derive zero.
    reply.extend_from_slice(&0u64.to_le_bytes());
    reply.extend_from_slice(&0u64.to_le_bytes());
    reply.extend_from_slice(&h.identity.logical_index_sha256);
    reply.extend_from_slice(&(ONLINE_MAX_DEPTH as u32).to_le_bytes());
    reply.extend_from_slice(&ONLINE_MAX_LOCATE.to_le_bytes());
    reply.extend_from_slice(&encode_ptr(index, root));
    write_frame(&mut output, &reply);

    while let Some(frame) = read_frame(&mut input) {
        if frame.is_empty() {
            die_tok("CONSULT_TOKEN_PROTOCOL_EMPTY_FRAME");
        }
        let op = frame[0];
        match op {
            0x01 => {
                // QUERY explicit context tokens: [op][u32 depth][depth*u32 token]
                if frame.len() < 5 {
                    die_tok("CONSULT_TOKEN_PROTOCOL_BAD_QUERY: short header");
                }
                let depth = u32::from_le_bytes(frame[1..5].try_into().unwrap());
                if depth as usize > ONLINE_MAX_DEPTH {
                    die_tok(&format!(
                        "CONSULT_TOKEN_DEPTH_REFUSED: context depth {depth} exceeds {ONLINE_MAX_DEPTH}"
                    ));
                }
                let want = 5 + 4 * depth as usize;
                if frame.len() != want {
                    die_tok(&format!(
                        "CONSULT_TOKEN_PROTOCOL_BAD_QUERY: frame len {} != {want}",
                        frame.len()
                    ));
                }
                let t0 = Instant::now();
                let mut lo = 0u64;
                let mut hi = h.symbol_count;
                for i in 0..depth as usize {
                    let t = u32::from_le_bytes(frame[5 + 4 * i..9 + 4 * i].try_into().unwrap());
                    if !valid_content_token(t) {
                        die_tok(&format!(
                            "CONSULT_TOKEN_INVALID_PATTERN: token {t} is not a content token (0..={CONTENT_MAX})"
                        ));
                    }
                    let (nl, nh, _) = index.extend_interval(lo, hi, t)
                        .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_QUERY_REFUSED: {e}")));
                    lo = nl;
                    hi = nh;
                }
                let ptr = TokenPtr { depth, lo, hi };
                let ans = answer_from_ptr(index, depth, lo, hi)
                    .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_QUERY_REFUSED: {e}")));
                let ns = t0.elapsed().as_nanos() as u64;
                write_frame(&mut output, &encode_answer_reply(index, ptr, &ans, ns));
            }
            0x02 => {
                // EXTEND: [op][32B ptr][u32 token] -> new ptr + histogram
                if frame.len() != 1 + 32 + 4 {
                    die_tok("CONSULT_TOKEN_PROTOCOL_BAD_EXTEND: frame length must be 37");
                }
                let t0 = Instant::now();
                let mut ptr = decode_ptr(index, &frame[1..33])
                    .unwrap_or_else(|e| die_tok(&e));
                let t = u32::from_le_bytes(frame[33..37].try_into().unwrap());
                if !valid_content_token(t) {
                    die_tok(&format!(
                        "CONSULT_TOKEN_INVALID_PATTERN: token {t} is not a content token (0..={CONTENT_MAX})"
                    ));
                }
                if ptr.depth as usize >= ONLINE_MAX_DEPTH {
                    die_tok(&format!(
                        "CONSULT_TOKEN_DEPTH_REFUSED: extending pointer depth {} exceeds {ONLINE_MAX_DEPTH}",
                        ptr.depth
                    ));
                }
                let (nl, nh, _) = index.extend_interval(ptr.lo, ptr.hi, t)
                    .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_QUERY_REFUSED: {e}")));
                ptr = TokenPtr { depth: ptr.depth + 1, lo: nl, hi: nh };
                let ans = answer_from_ptr(index, ptr.depth, ptr.lo, ptr.hi)
                    .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_QUERY_REFUSED: {e}")));
                let ns = t0.elapsed().as_nanos() as u64;
                write_frame(&mut output, &encode_answer_reply(index, ptr, &ans, ns));
            }
            0x03 => {
                // BRANCH: [op][32B ptr]
                if frame.len() != 33 {
                    die_tok("CONSULT_TOKEN_PROTOCOL_BAD_BRANCH: frame length must be 33");
                }
                let t0 = Instant::now();
                let ptr = decode_ptr(index, &frame[1..33]).unwrap_or_else(|e| die_tok(&e));
                let ans = answer_from_ptr(index, ptr.depth, ptr.lo, ptr.hi)
                    .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_QUERY_REFUSED: {e}")));
                let ns = t0.elapsed().as_nanos() as u64;
                write_frame(&mut output, &encode_answer_reply(index, ptr, &ans, ns));
            }
            0x04 => {
                // LOCATE: [op][32B ptr][u32 limit]
                if frame.len() != 1 + 32 + 4 {
                    die_tok("CONSULT_TOKEN_PROTOCOL_BAD_LOCATE: frame length must be 37");
                }
                let ptr = decode_ptr(index, &frame[1..33]).unwrap_or_else(|e| die_tok(&e));
                let limit = u32::from_le_bytes(frame[33..37].try_into().unwrap());
                if limit > ONLINE_MAX_LOCATE {
                    die_tok(&format!(
                        "CONSULT_TOKEN_LOCATE_LIMIT_REFUSED: limit {limit} exceeds {ONLINE_MAX_LOCATE}"
                    ));
                }
                let mut out = Vec::new();
                out.push(0x84);
                out.push(0);
                out.extend_from_slice(&0u16.to_le_bytes());
                out.extend_from_slice(&encode_ptr(index, ptr));
                if ptr.depth == 0 || ptr.lo >= ptr.hi {
                    out.extend_from_slice(&0u64.to_le_bytes());
                    out.extend_from_slice(&0u64.to_le_bytes());
                    out.extend_from_slice(&0u64.to_le_bytes());
                    out.extend_from_slice(&0u64.to_le_bytes());
                    out.extend_from_slice(&0u32.to_le_bytes());
                    out.extend_from_slice(&0u32.to_le_bytes());
                } else {
                    let loc = index.locate_interval(ptr.lo, ptr.hi, u64::from(ptr.depth), u64::from(limit))
                        .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_LOCATE_REFUSED: {e}")));
                    out.extend_from_slice(&loc.rows_located.to_le_bytes());
                    out.extend_from_slice(&loc.valid_support.to_le_bytes());
                    out.extend_from_slice(&loc.token_lf_steps.to_le_bytes());
                    out.extend_from_slice(&loc.max_token_lf_steps.to_le_bytes());
                    out.extend_from_slice(&(loc.occurrences.len() as u32).to_le_bytes());
                    out.extend_from_slice(&0u32.to_le_bytes());
                    for occ in &loc.occurrences {
                        if occ.next_symbol == TERM_ID {
                            die_tok("CONSULT_TOKEN_QUERY_INCONSISTENT: TERM occurrence");
                        }
                        if (occ.next_symbol == SEP_ID) != occ.end_is_doc_end {
                            die_tok("CONSULT_TOKEN_QUERY_INCONSISTENT: SEP/end mismatch");
                        }
                        out.extend_from_slice(&occ.row.to_le_bytes());
                        out.extend_from_slice(&occ.doc_id.to_le_bytes());
                        out.extend_from_slice(&occ.token_global_index.to_le_bytes());
                        out.extend_from_slice(&occ.token_index_local.to_le_bytes());
                        out.extend_from_slice(&occ.next_symbol.to_le_bytes());
                        out.extend_from_slice(&(u32::from(occ.end_is_doc_end)).to_le_bytes());
                    }
                }
                write_frame(&mut output, &out);
            }
            0x05 => {
                // SUMMARY_PTR: [op][32B ptr][u8 top_k] -> 0x85 summary + ptr
                if frame.len() != 1 + 32 + 1 {
                    die_tok("CONSULT_TOKEN_PROTOCOL_BAD_SUMMARY_PTR: frame length must be 34");
                }
                let top_k = parse_top_k_byte(frame[33]);
                let ptr = decode_ptr(index, &frame[1..33]).unwrap_or_else(|e| die_tok(&e));
                let t0 = Instant::now();
                let sum = summary_for_ptr(index, ptr, top_k);
                let ns = t0.elapsed().as_nanos() as u64;
                write_frame(&mut output, &encode_summary_reply(index, ptr, &sum, top_k, ns));
            }
            0x06 => {
                // SUMMARY_QUERY: [op][u32 depth][depth*u32 token][u8 top_k]
                if frame.len() < 6 {
                    die_tok("CONSULT_TOKEN_PROTOCOL_BAD_SUMMARY_QUERY: short header");
                }
                let depth = u32::from_le_bytes(frame[1..5].try_into().unwrap());
                if depth as usize > ONLINE_MAX_DEPTH {
                    die_tok(&format!(
                        "CONSULT_TOKEN_DEPTH_REFUSED: context depth {depth} exceeds {ONLINE_MAX_DEPTH}"
                    ));
                }
                let want = 1 + 4 + 4 * depth as usize + 1;
                if frame.len() != want {
                    die_tok(&format!(
                        "CONSULT_TOKEN_PROTOCOL_BAD_SUMMARY_QUERY: frame len {} != {want}",
                        frame.len()
                    ));
                }
                let top_k = parse_top_k_byte(frame[want - 1]);
                let t0 = Instant::now();
                let mut lo = 0u64;
                let mut hi = h.symbol_count;
                for i in 0..depth as usize {
                    let t = u32::from_le_bytes(frame[5 + 4 * i..9 + 4 * i].try_into().unwrap());
                    if !valid_content_token(t) {
                        die_tok(&format!(
                            "CONSULT_TOKEN_INVALID_PATTERN: token {t} is not a content token (0..={CONTENT_MAX})"
                        ));
                    }
                    let (nl, nh, _) = index.extend_interval(lo, hi, t)
                        .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_QUERY_REFUSED: {e}")));
                    lo = nl;
                    hi = nh;
                }
                let ptr = TokenPtr { depth, lo, hi };
                let sum = summary_for_ptr(index, ptr, top_k);
                let ns = t0.elapsed().as_nanos() as u64;
                write_frame(&mut output, &encode_summary_reply(index, ptr, &sum, top_k, ns));
            }
            0x07 => {
                // EXTEND_SUMMARY: [op][32B ptr][u32 token][u8 top_k]
                if frame.len() != 1 + 32 + 4 + 1 {
                    die_tok("CONSULT_TOKEN_PROTOCOL_BAD_EXTEND_SUMMARY: frame length must be 38");
                }
                let mut ptr = decode_ptr(index, &frame[1..33]).unwrap_or_else(|e| die_tok(&e));
                let t = u32::from_le_bytes(frame[33..37].try_into().unwrap());
                let top_k = parse_top_k_byte(frame[37]);
                if !valid_content_token(t) {
                    die_tok(&format!(
                        "CONSULT_TOKEN_INVALID_PATTERN: token {t} is not a content token (0..={CONTENT_MAX})"
                    ));
                }
                if ptr.depth as usize >= ONLINE_MAX_DEPTH {
                    die_tok(&format!(
                        "CONSULT_TOKEN_DEPTH_REFUSED: extending pointer depth {} exceeds {ONLINE_MAX_DEPTH}",
                        ptr.depth
                    ));
                }
                let t0 = Instant::now();
                let (nl, nh, _) = index.extend_interval(ptr.lo, ptr.hi, t)
                    .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_QUERY_REFUSED: {e}")));
                ptr = TokenPtr { depth: ptr.depth + 1, lo: nl, hi: nh };
                let sum = summary_for_ptr(index, ptr, top_k);
                let ns = t0.elapsed().as_nanos() as u64;
                write_frame(&mut output, &encode_summary_reply(index, ptr, &sum, top_k, ns));
            }
            0x08 => {
                // LADDER_SUMMARY: [op][u32 ctx_len][ctx tokens][u32 ndepths][depths][u8 top_k]
                if frame.len() < 14 {
                    die_tok("CONSULT_TOKEN_PROTOCOL_BAD_LADDER_SUMMARY: short header");
                }
                let ctx_len = u32::from_le_bytes(frame[1..5].try_into().unwrap());
                if ctx_len as usize > ONLINE_MAX_DEPTH {
                    die_tok(&format!(
                        "CONSULT_TOKEN_DEPTH_REFUSED: ladder context length {ctx_len} exceeds {ONLINE_MAX_DEPTH}"
                    ));
                }
                let mut off = 5usize;
                let ctx_end = off + 4 * ctx_len as usize;
                if frame.len() < ctx_end + 5 {
                    die_tok("CONSULT_TOKEN_PROTOCOL_BAD_LADDER_SUMMARY: truncated context/depths");
                }
                let mut ctx: Vec<u32> = Vec::with_capacity(ctx_len as usize);
                for i in 0..ctx_len as usize {
                    let t = u32::from_le_bytes(frame[off + 4 * i..off + 4 * i + 4].try_into().unwrap());
                    if !valid_content_token(t) {
                        die_tok(&format!(
                            "CONSULT_TOKEN_INVALID_PATTERN: token {t} is not a content token (0..={CONTENT_MAX})"
                        ));
                    }
                    ctx.push(t);
                }
                off = ctx_end;
                let ndepths = u32::from_le_bytes(frame[off..off + 4].try_into().unwrap()) as usize;
                off += 4;
                if ndepths == 0 || ndepths > 64 {
                    die_tok(&format!(
                        "CONSULT_TOKEN_LADDER_DEPTHS_REFUSED: ndepths {ndepths} outside 1..=64"
                    ));
                }
                if frame.len() != off + 4 * ndepths + 1 {
                    die_tok(&format!(
                        "CONSULT_TOKEN_PROTOCOL_BAD_LADDER_SUMMARY: frame len {} != {}",
                        frame.len(),
                        off + 4 * ndepths + 1
                    ));
                }
                let top_k = parse_top_k_byte(frame[frame.len() - 1]);
                let mut depths: Vec<u32> = Vec::with_capacity(ndepths);
                for i in 0..ndepths {
                    let d = u32::from_le_bytes(frame[off + 4 * i..off + 4 * i + 4].try_into().unwrap());
                    if d == 0 || d > ctx_len {
                        die_tok(&format!(
                            "CONSULT_TOKEN_LADDER_DEPTHS_REFUSED: depth {d} outside 1..={ctx_len}"
                        ));
                    }
                    if let Some(&prev) = depths.last() {
                        if d <= prev {
                            die_tok(&format!(
                                "CONSULT_TOKEN_LADDER_DEPTHS_REFUSED: depths must be strictly increasing ({prev} -> {d})"
                            ));
                        }
                    }
                    depths.push(d);
                }
                let mut entries: Vec<(u32, TokenPtr, Xstk3Summary, u64)> = Vec::with_capacity(ndepths);
                for &d in &depths {
                    let t0 = Instant::now();
                    let mut lo = 0u64;
                    let mut hi = h.symbol_count;
                    let suffix_start = ctx_len as usize - d as usize;
                    for &t in &ctx[suffix_start..] {
                        let (nl, nh, _) = index.extend_interval(lo, hi, t)
                            .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_QUERY_REFUSED: {e}")));
                        lo = nl;
                        hi = nh;
                    }
                    let ptr = TokenPtr { depth: d, lo, hi };
                    let sum = summary_for_ptr(index, ptr, top_k);
                    let ns = t0.elapsed().as_nanos() as u64;
                    entries.push((d, ptr, sum, ns));
                }
                write_frame(&mut output, &encode_ladder_reply(index, &entries, top_k));
            }
            0x09 => {
                // COUNT_PTR: [op][32B ptr][u32 symbol] -> exact next-symbol count
                if frame.len() != 1 + 32 + 4 {
                    die_tok("CONSULT_TOKEN_PROTOCOL_BAD_COUNT: frame length must be 37");
                }
                let ptr = decode_ptr(index, &frame[1..33]).unwrap_or_else(|e| die_tok(&e));
                let symbol = u32::from_le_bytes(frame[33..37].try_into().unwrap());
                if symbol == TERM_ID || symbol > SEP_ID {
                    die_tok(&format!(
                        "CONSULT_TOKEN_COUNT_SYMBOL_REFUSED: symbol {symbol} is not a content token or SEP"
                    ));
                }
                let t0 = Instant::now();
                let (count, raw_support) = if ptr.depth == 0 || ptr.lo >= ptr.hi {
                    (0u64, 0u64)
                } else {
                    let (c, raw) = index
                        .count_interval_symbol(ptr.lo, ptr.hi, u64::from(ptr.depth), symbol)
                        .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_COUNT_REFUSED: {e}")));
                    if c > raw {
                        die_tok(&format!(
                            "CONSULT_TOKEN_COUNT_INCONSISTENT: count {c} exceeds raw_support {raw}"
                        ));
                    }
                    (c, raw)
                };
                let ns = t0.elapsed().as_nanos() as u64;
                write_frame(
                    &mut output,
                    &encode_count_reply(index, ptr, symbol, count, raw_support, ns),
                );
            }
            0x0A => {
                // SUMMARY_PTR_SCOPED: [op][32B ptr][u64 doc_id][u32 own][u8 flags][u8 top_k][u16 res]
                if frame.len() != 1 + 32 + 8 + 4 + 1 + 1 + 2 {
                    die_tok("CONSULT_TOKEN_PROTOCOL_BAD_SCOPED_SUMMARY: frame length must be 49");
                }
                let ptr = decode_ptr(index, &frame[1..33]).unwrap_or_else(|e| die_tok(&e));
                let doc_id = u64::from_le_bytes(frame[33..41].try_into().unwrap());
                let own = u32::from_le_bytes(frame[41..45].try_into().unwrap());
                let flags = frame[45];
                let top_k = parse_top_k_byte(frame[46]);
                let reserved = u16::from_le_bytes(frame[47..49].try_into().unwrap());
                if reserved != 0 {
                    die_tok("CONSULT_TOKEN_PROTOCOL_BAD_SCOPED_SUMMARY: reserved field must be zero");
                }
                let (sum, ns) = summarize_scoped(index, opts, ptr, top_k, doc_id, own, flags);
                write_frame(&mut output, &encode_summary_reply(index, ptr, &sum, top_k, ns));
            }
            other => die_tok(&format!(
                "CONSULT_TOKEN_PROTOCOL_UNKNOWN_OP: op 0x{other:02x}"
            )),
        }
    }
}
