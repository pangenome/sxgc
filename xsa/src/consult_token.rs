// ============================================================================
// `xsa consult` — XSTK2 token-alphabet path (same command as byte SXI2).
//
// The container self-describes the alphabet/policy: SXI2 is byte256; XSTK2 is
// token100280 with SEP after every document and one global TERM.  `qlite::
// consult_command` dispatches here only when the container header is XSTK2;
// the byte consult v3/v4 path is unchanged.
//
// Token rows are version 5 (`XSACONS1`, version=5, reserved=100280): the same
// bounded streaming row file, with u32 symbols (100280 > u8) and SEP included
// in the histogram (never TERM; no cross-document).  Positions are token
// boundaries: context = last <=left content tokens (cut at doc/SEP) and the
// answer is the exact next-symbol histogram from the one global symbol engine.
//
// Persistent online mode: `xsa consult --container INDEX.xstk2 --serve` opens
// the index once and speaks a little-endian framed protocol (`XTQC1`) with
// stateless context pointers (interval+depth+index tag).  Handshakes, queries,
// O(1) right-extension of a context pointer, and bounded locate are documented
// in CONSULT.md.
// ============================================================================

use crate::xstk2::{
    bytes32_to_hex, Xstk2Index, ALPHABET, CONTENT_MAX, SEP_ID, TERM_ID, VOCAB_SIZE,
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

/// True when the container header magic is XSTK2.  SXI2 and every other file
/// fall through to the unchanged byte path.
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
    if &magic != crate::xstk2::MAGIC_XSTK2 {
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
            "--cross-doc" => die_tok(
                "CONSULT_TOKEN_CROSS_DOC_REFUSED: XSTK2 token policy is exact no-cross: SEP closes every document and TERM is never a branch",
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
                die_tok("CONSULT_TOKEN_CACHE_GB_UNSUPPORTED: token controls use the XSTK2 mapped engine; --cache-gb is a byte-consult SXI2 control");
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
    }
}

pub(crate) fn token_consult_entry(args: &[String]) {
    let opts = parse_token_args(args);
    let index = Xstk2Index::open(&opts.container)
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

fn answer_from_query(q: &crate::xstk2::Xstk2Query) -> TokenAnswer {
    TokenAnswer {
        status: q.status,
        raw_support: q.raw_support,
        content_support: q.content_support,
        sep_count: q.sep_count,
        histogram: q.histogram.clone(),
    }
}

fn answer_from_ptr(index: &Xstk2Index, depth: u32, lo: u64, hi: u64) -> Result<TokenAnswer, String> {
    if depth == 0 || lo >= hi {
        return Ok(empty_answer());
    }
    let q = index.query_interval(lo, hi).map_err(|e| e.to_string())?;
    Ok(answer_from_query(&q))
}

fn filtered_answer(
    index: &Xstk2Index,
    ans: &TokenAnswer,
    depth: u32,
    lo: u64,
    hi: u64,
    source_doc: Option<u64>,
    doc_restrict: bool,
    doc_excl: bool,
    cap: u64,
) -> Result<TokenAnswer, String> {
    if !doc_restrict && !doc_excl {
        return Ok(ans.clone());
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
    if ans.raw_support > cap {
        return Err(format!(
            "CONSULT_TOKEN_DOC_SCOPE_REFUSED: context interval {} rows exceeds cap {cap}; raise --doc-restrict-cap/--boundary-cap or drop the document scope",
            ans.raw_support
        ));
    }
    let loc = index.locate_interval(lo, hi, u64::from(depth), ans.raw_support).map_err(|e| e.to_string())?;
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
    fn open(opts: &TokenOpts, index: &Xstk2Index) -> Self {
        let output = opts.output.as_ref().unwrap();
        let journal_path = format!("{output}.journal");
        let mut out_file = std::fs::OpenOptions::new()
            .create_new(true)
            .write(true)
            .open(output)
            .unwrap_or_else(|e| die_tok(&format!("create output {output}: {e}")));
        let header = {
            let mut h = Vec::with_capacity(16);
            h.extend_from_slice(TOKEN_CONSULT_MAGIC);
            h.extend_from_slice(&TOKEN_CONSULT_VERSION.to_le_bytes());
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
            "CONSULT_OPEN container={} container_bytes={} logical_index_sha256={} format=token_rows version={} alphabet={} vocab_size={} separator_id={} terminator_id={} docs={} tokens={} symbols={} population=in_index output={} windows={} windows_format=jsonl jobs={} chunk_rows={} left_default={} rss_gb_recorded={} exclude_source={} exclude_doc_source={} support_exclusion={} doc_restrict={} doc_restrict_cap={} boundary_mode=exact_no_cross policy=global_sep_after_each_doc_one_global_term terminator_in_histogram=0 sep_in_histogram=1 tokenizer_required_for_next_symbol=0",
            opts.container,
            std::fs::metadata(&opts.container).map(|m| m.len()).unwrap_or(0),
            logical,
            TOKEN_CONSULT_VERSION, ALPHABET, VOCAB_SIZE, SEP_ID, TERM_ID,
            h.doc_count, h.token_count, h.symbol_count,
            output,
            opts.windows.as_ref().unwrap(), opts.jobs, opts.chunk_rows, opts.left,
            opts.rss_gb, u8::from(opts.exclude_source), u8::from(opts.exclude_doc_source),
            excl, u8::from(opts.doc_restrict), opts.doc_restrict_cap,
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

fn token_batch(index: &Xstk2Index, opts: &TokenOpts) {
    let started = Instant::now();
    let windows_path = opts.windows.as_ref().unwrap();
    let f = File::open(windows_path)
        .unwrap_or_else(|e| die_tok(&format!("open windows {windows_path}: {e}")));
    let mut reader = BufReader::with_capacity(1 << 20, f);
    let mut writer = BatchWriter::open(opts, index);
    let mut line = Vec::new();
    let mut peak_rss = proc_rss_kb();

    eprintln!(
        "CONSULT_TOKEN_READY container={} alphabet={} docs={} tokens={} symbols={} logical_index_sha256={} format=token_rows version={} online=0",
        opts.container, ALPHABET, index.doc_count(), index.token_count(), index.symbol_count(),
        bytes32_to_hex(&index.header().identity.logical_index_sha256), TOKEN_CONSULT_VERSION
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
            let base_ans = answer_from_ptr(index, depth, lo, hi)
                .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_QUERY_REFUSED: {e}")));
            let doc_scope = if docid != DOCID_ABSENT { Some(docid) } else { None };
            let mut ans = filtered_answer(
                index, &base_ans, depth, lo, hi, doc_scope,
                opts.doc_restrict, opts.exclude_doc_source,
                if opts.doc_restrict { opts.doc_restrict_cap } else { opts.boundary_cap },
            ).unwrap_or_else(|e| die_tok(&e));
            let own = if own_tok == SEP_ID { Some(SEP_ID) } else { Some(own_tok) };
            if opts.exclude_source {
                apply_exclude_source(&mut ans, own);
            }
            let branches = branch_vec(&ans.histogram);
            // Fail-closed token row accounting: TERM never present, SEP pair
            // equals eof, every count positive, raw == sum(pairs).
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
            if ans.histogram.get(&SEP_ID).copied().unwrap_or(0) != ans.sep_count {
                die_tok("CONSULT_TOKEN_QUERY_INCONSISTENT: SEP branch != sep_count");
            }
            let mut flags = 0u16;
            if ans.sep_count > 0 { flags |= ROW_FLAG_EOF; }
            if truncated { flags |= ROW_FLAG_TRUNCATED; }
            if opts.exclude_source { flags |= ROW_FLAG_EXCLUDED; }
            if opts.doc_restrict { flags |= ROW_FLAG_RESTRICTED; }
            if opts.exclude_doc_source { flags |= ROW_FLAG_DOC_EXCLUDED; }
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
            writer.write_row(&rows_buf);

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
        "CONSULT_TOKEN_STATS positions={positions} output_bytes={output_bytes} rows_sha256={sha} peak_rss_kb={peak_rss} alphabet={ALPHABET} version={TOKEN_CONSULT_VERSION}"
    );
}

// ------------------------------------------------------------ online protocol

#[derive(Clone, Copy, Debug)]
struct TokenPtr {
    depth: u32,
    lo: u64,
    hi: u64,
}

fn index_tag(index: &Xstk2Index) -> u64 {
    let b = &index.header().identity.logical_index_sha256;
    u64::from_le_bytes(b[0..8].try_into().unwrap())
}

fn encode_ptr(index: &Xstk2Index, p: TokenPtr) -> [u8; 32] {
    let mut out = [0u8; 32];
    out[0..4].copy_from_slice(TOKEN_PTR_MAGIC);
    out[4..8].copy_from_slice(&p.depth.to_le_bytes());
    out[8..16].copy_from_slice(&p.lo.to_le_bytes());
    out[16..24].copy_from_slice(&p.hi.to_le_bytes());
    out[24..32].copy_from_slice(&index_tag(index).to_le_bytes());
    out
}

fn decode_ptr(index: &Xstk2Index, b: &[u8]) -> Result<TokenPtr, String> {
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

fn encode_answer_reply(index: &Xstk2Index, ptr: TokenPtr, ans: &TokenAnswer, ns: u64) -> Vec<u8> {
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

fn token_serve(index: &Xstk2Index, opts: &TokenOpts) {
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
    reply.extend_from_slice(&h.separator_count.to_le_bytes());
    reply.extend_from_slice(&h.global_terminator_count.to_le_bytes());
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
                if ptr.depth == 0 || ptr.lo >= ptr.hi || limit == 0 {
                    out.extend_from_slice(&0u64.to_le_bytes());
                    out.extend_from_slice(&(ptr.hi.saturating_sub(ptr.lo)).to_le_bytes());
                    out.extend_from_slice(&0u64.to_le_bytes());
                    out.extend_from_slice(&0u64.to_le_bytes());
                    out.extend_from_slice(&0u32.to_le_bytes());
                    out.extend_from_slice(&0u32.to_le_bytes());
                } else {
                    let loc = index.locate_interval(ptr.lo, ptr.hi, u64::from(ptr.depth), u64::from(limit))
                        .unwrap_or_else(|e| die_tok(&format!("CONSULT_TOKEN_LOCATE_REFUSED: {e}")));
                    out.extend_from_slice(&loc.rows_located.to_le_bytes());
                    out.extend_from_slice(&(ptr.hi - ptr.lo).to_le_bytes());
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
            other => die_tok(&format!(
                "CONSULT_TOKEN_PROTOCOL_UNKNOWN_OP: op 0x{other:02x}"
            )),
        }
    }
}
