//! Architecture B token-space view over the canonical xsa byte container and a
//! bound Tier-1 tokenizer sidecar.
//!
//! One canonical byte container stays the index. A per-tokenizer Tier-1 sidecar
//! binds token IDs and token boundaries to exact byte spans. This module maps a
//! content-token pattern to its exact byte spelling, searches the canonical byte
//! FM-index, and filters every candidate byte occurrence by the sidecar's token
//! boundaries, token IDs, document content intervals and no-cross-document
//! policy before aggregating an exact next-symbol histogram (including `SEP`,
//! never `TERM`).
//!
//! Exact occurrence filtering is the default. There is no silent sampling,
//! shortlist, or truncation; `--exact-budget` is an explicit fail-closed cost
//! guard.

use crate::docstarts::{DocStarts, M15};
use crate::qlite::{Index, Reader};
use crate::tier1::{Tier1, Tier1Status};
use crate::token_build::{ensure_local_path, load_manifest_json, manifest_bound_path, sha256_file_prefix};
use crate::xstk3::{
    bytes32_to_hex, Xstk3DocRow, Xstk3Index, Xstk3Occurrence, BOUNDARY_POLICY, INTERNAL_CONTENT_MAX,
    INTERNAL_END_CODE, INTERNAL_SIGMA, INTERNAL_SYMBOL_BIAS, WORD_BITS,
};
use crate::token_tokenizer::{validate_content_token_ids, BuiltinTokenizer, DirectDocsMap, TokenizedDocument};
use anyhow::{anyhow, bail, ensure, Context, Result};
use rayon::prelude::*;
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, HashMap, VecDeque};
use std::fs::File;
use std::io::{BufRead, BufReader, Write};
use std::os::unix::fs::FileExt;
use std::sync::Arc;
use std::time::Instant;

pub(crate) const SEP_TOKEN: u32 = 100_278;
pub(crate) const TERM_TOKEN: u32 = 100_279;
/// Tier-1 contract vocabulary size; `Tier1::open` also enforces it. Used to
/// fail fast on invalid token IDs before reading the sidecar/container.
const CONTRACT_VOCAB_SIZE: u64 = 100_278;
const MAX_PATTERN_BYTES: usize = 65_536;
const MAX_PATTERN_TOKENS: usize = 65_536;
/// Same threshold as `xsa query`: small intervals are located serially; wide
/// intervals use the parallel locate kernel with identical row-order results.
const PARALLEL_LOCATE_MIN: u64 = 4096;
/// Bounded direct-span document cache: at most this many tokenized content
/// tokens are retained (one tokenized doc = 4 B id + 16 B span); eviction is
/// LRU. Cache state never changes query answers or span validation.
const SPAN_CACHE_MAX_TOKENS: u64 = 32 * 1024 * 1024;

const USAGE: &str = "xsa token-view (--container C --tokenizer-sidecar MANIFEST | --token-index OUT.xstk3 [--tokenizer-sidecar MANIFEST]) --patterns FILE \
[--op next-token|count|query|branch] [--patterns-format lines|jsonl] [--jsonl] \
[--limit N] [-k N] [--exact-budget N] [--repeat N] [-j N] [--docs-map DIR] [--corpus FILE]";

// ------------------------------------------------------------------ vocabulary

fn gpt2_byte_decoder() -> HashMap<char, u8> {
    // GPT-2 byte-level unicode alphabet (inverse of bytes_to_unicode).
    let mut bs: Vec<u32> = Vec::with_capacity(256);
    for b in 33u32..=126 {
        bs.push(b);
    }
    for b in 161u32..=172 {
        bs.push(b);
    }
    for b in 174u32..=255 {
        bs.push(b);
    }
    let mut cs = bs.clone();
    let mut n = 0u32;
    for b in 0..256u32 {
        if !bs.contains(&b) {
            bs.push(b);
            cs.push(256 + n);
            n += 1;
        }
    }
    let mut dec = HashMap::with_capacity(256);
    for (&b, &c) in bs.iter().zip(cs.iter()) {
        let ch = char::from_u32(c).expect("byte-level alphabet codepoint");
        dec.insert(ch, b as u8);
    }
    dec
}

fn decode_spelling(spelling: &str, dec: &HashMap<char, u8>) -> Result<Vec<u8>> {
    let mut out = Vec::with_capacity(spelling.len());
    for ch in spelling.chars() {
        let b = dec
            .get(&ch)
            .ok_or_else(|| anyhow!("tokenizer spelling contains a character outside the byte-level alphabet: {ch:?}"))?;
        out.push(*b);
    }
    Ok(out)
}

fn sha256_hex(bytes: &[u8]) -> String {
    let mut h = Sha256::new();
    h.update(bytes);
    let digest = h.finalize();
    let mut out = String::with_capacity(64);
    for b in digest {
        out.push_str(&format!("{b:02x}"));
    }
    out
}

struct TokenizerVocab {
    spellings: Vec<Vec<u8>>,
}

impl TokenizerVocab {
    fn load(path: &str, expected_sha: &str, vocab_size: u64) -> Result<Self> {
        let bytes = std::fs::read(path).with_context(|| format!("token-view: read tokenizer {path}"))?;
        let got = sha256_hex(&bytes);
        ensure!(
            got == expected_sha,
            "token-view: tokenizer {path} sha256 mismatch (got {got}, manifest {expected_sha})"
        );
        let root: Value = serde_json::from_slice(&bytes)
            .with_context(|| format!("token-view: parse tokenizer JSON {path}"))?;
        let vocab = root
            .get("model")
            .and_then(|m| m.get("vocab"))
            .and_then(Value::as_object)
            .ok_or_else(|| anyhow!("token-view: tokenizer.json has no model.vocab object"))?;
        let dec = gpt2_byte_decoder();
        let n = usize::try_from(vocab_size)
            .map_err(|_| anyhow!("token-view: vocab_size {vocab_size} does not fit usize"))?;
        let mut spellings: Vec<Option<Vec<u8>>> = vec![None; n];
        for (sp, idv) in vocab {
            let id_u64 = idv
                .as_u64()
                .ok_or_else(|| anyhow!("token-view: tokenizer vocab id is not an unsigned integer"))?;
            let id = usize::try_from(id_u64)
                .map_err(|_| anyhow!("token-view: tokenizer vocab id {id_u64} out of range"))?;
            ensure!(
                id < n,
                "token-view: tokenizer vocab id {id} >= vocab_size {vocab_size}"
            );
            let spelled = decode_spelling(sp, &dec)
                .with_context(|| format!("token-view: token {id} spelling decode failed"))?;
            ensure!(
                !spelled.is_empty(),
                "token-view: token {id} has an empty byte spelling"
            );
            ensure!(
                spellings[id].is_none(),
                "token-view: duplicate tokenizer vocab id {id}"
            );
            spellings[id] = Some(spelled);
        }
        if let Some(added) = root.get("added_tokens").and_then(Value::as_array) {
            for tok in added {
                let id_u64 = tok
                    .get("id")
                    .and_then(Value::as_u64)
                    .ok_or_else(|| anyhow!("token-view: added_tokens entry has no id"))?;
                let id = usize::try_from(id_u64)
                    .map_err(|_| anyhow!("token-view: added token id {id_u64} out of range"))?;
                ensure!(
                    id < n,
                    "token-view: added token id {id} >= vocab_size {vocab_size}"
                );
                let content = tok
                    .get("content")
                    .and_then(Value::as_str)
                    .ok_or_else(|| anyhow!("token-view: added_tokens entry {id} has no content"))?;
                let spelled = decode_spelling(content, &dec)
                    .with_context(|| format!("token-view: added token {id} spelling decode failed"))?;
                ensure!(
                    !spelled.is_empty(),
                    "token-view: added token {id} has an empty byte spelling"
                );
                match &spellings[id] {
                    Some(existing) => ensure!(
                        existing == &spelled,
                        "token-view: added token {id} spelling disagrees with model.vocab"
                    ),
                    None => spellings[id] = Some(spelled),
                }
            }
        }
        let mut out = Vec::with_capacity(n);
        for (id, slot) in spellings.into_iter().enumerate() {
            out.push(slot.ok_or_else(|| {
                anyhow!("token-view: tokenizer vocab missing id {id} (vocab_size {vocab_size})")
            })?);
        }
        Ok(Self { spellings: out })
    }

    fn get(&self, id: u32) -> Result<&[u8]> {
        self.spellings
            .get(id as usize)
            .map(|v| v.as_slice())
            .ok_or_else(|| anyhow!("token-view: INVALID_PATTERN: token id {id} has no spelling"))
    }

    fn len(&self) -> usize {
        self.spellings.len()
    }
}

// ---------------------------------------------------------------------- args

struct Args {
    container: Option<String>,
    token_index: Option<String>,
    manifest: Option<String>,
    patterns: String,
    patterns_format: String,
    op: String,
    limit: Option<u64>,
    top_k: Option<u64>,
    exact_budget: u64,
    repeat: u64,
    threads: usize,
    docs_map: Option<String>,
    corpus: Option<String>,
}

fn next_arg(args: &[String], i: &mut usize, what: &str) -> Result<String> {
    *i += 1;
    args.get(*i)
        .cloned()
        .with_context(|| format!("token-view: {what} needs a value"))
}

fn parse_args(args: &[String]) -> Result<Option<Args>> {
    let mut container = None;
    let mut token_index = None;
    let mut manifest = None;
    let mut patterns = None;
    let mut patterns_format = "lines".to_string();
    let mut op = "next-token".to_string();
    let mut limit = None;
    let mut top_k = None;
    let mut exact_budget = 0u64;
    let mut repeat = 1u64;
    let mut threads = 1usize;
    let mut docs_map = None;
    let mut corpus = None;
    let mut i = 0usize;
    while i < args.len() {
        let flag = args[i].as_str();
        match flag {
            "--container" => {
                container = Some(next_arg(args, &mut i, "--container")?);
            }
            "--token-index" => {
                token_index = Some(next_arg(args, &mut i, "--token-index")?);
            }
            "--tokenizer-sidecar" | "--tier1-manifest" => {
                manifest = Some(next_arg(args, &mut i, flag)?);
            }
            "--patterns" => {
                patterns = Some(next_arg(args, &mut i, "--patterns")?);
            }
            "--patterns-format" => {
                let v = next_arg(args, &mut i, "--patterns-format")?;
                ensure!(
                    v == "lines" || v == "jsonl",
                    "token-view: --patterns-format must be lines or jsonl"
                );
                patterns_format = v;
            }
            "--op" => {
                let v = next_arg(args, &mut i, "--op")?;
                ensure!(
                    matches!(v.as_str(), "next-token" | "count" | "query" | "branch"),
                    "token-view: --op must be next-token, count, query, or branch"
                );
                op = v;
            }
            "--jsonl" => {} // JSONL is the only output contract
            "--limit" => {
                let v = next_arg(args, &mut i, "--limit")?;
                limit = Some(v.parse::<u64>().with_context(|| {
                    format!("token-view: --limit needs a nonnegative integer, got {v:?}")
                })?);
            }
            "-k" => {
                let v = next_arg(args, &mut i, "-k")?;
                top_k = Some(v.parse::<u64>().with_context(|| {
                    format!("token-view: -k needs a nonnegative integer, got {v:?}")
                })?);
            }
            "--exact-budget" => {
                let v = next_arg(args, &mut i, "--exact-budget")?;
                exact_budget = v.parse::<u64>().with_context(|| {
                    format!("token-view: --exact-budget needs a nonnegative integer, got {v:?}")
                })?;
            }
            "--repeat" => {
                let v = next_arg(args, &mut i, "--repeat")?;
                repeat = v.parse::<u64>().with_context(|| {
                    format!("token-view: --repeat needs a positive integer, got {v:?}")
                })?;
                ensure!(repeat >= 1, "token-view: --repeat must be >= 1");
            }
            "-j" => {
                let v = next_arg(args, &mut i, "-j")?;
                threads = v.parse::<usize>().with_context(|| {
                    format!("token-view: -j needs a positive integer, got {v:?}")
                })?;
                ensure!(threads >= 1, "token-view: -j must be >= 1");
            }
            "--docs-map" => {
                docs_map = Some(next_arg(args, &mut i, "--docs-map")?);
            }
            "--corpus" => {
                corpus = Some(next_arg(args, &mut i, "--corpus")?);
            }
            "--help" | "-h" => {
                println!("{USAGE}");
                return Ok(None);
            }
            other => bail!("unknown option {other}; {USAGE}"),
        }
        i += 1;
    }
    if container.is_some() && token_index.is_some() {
        bail!("TOKEN_VIEW_SOURCE_CONFLICT: exactly one source selector is required (--container or --token-index), got both");
    }
    if container.is_none() && token_index.is_none() {
        bail!("TOKEN_VIEW_SOURCE_REQUIRED: exactly one source selector is required (--container or --token-index), got neither");
    }
    if container.is_some() && manifest.is_none() {
        bail!("TOKEN_VIEW_MANIFEST_REQUIRED: byte --container view needs --tokenizer-sidecar MANIFEST");
    }
    let patterns = patterns.context("--patterns is required")?;
    Ok(Some(Args {
        container,
        token_index,
        manifest,
        patterns,
        patterns_format,
        op,
        limit,
        top_k,
        exact_budget,
        repeat,
        threads,
        docs_map,
        corpus,
    }))
}

// ------------------------------------------------------------------- patterns

fn load_patterns(path: &str, format: &str) -> Result<Vec<Vec<u32>>> {
    let file = File::open(path).with_context(|| format!("token-view: open --patterns {path}"))?;
    let reader = BufReader::new(file);
    let mut patterns = Vec::new();
    for (lineno, line) in reader.lines().enumerate() {
        let line = line.with_context(|| format!("token-view: read {path} line {}", lineno + 1))?;
        let trimmed = line.trim();
        if trimmed.is_empty() || trimmed.starts_with('#') {
            continue;
        }
        let ids: Vec<u32> = if format == "jsonl" {
            let value: Value = serde_json::from_str(trimmed)
                .with_context(|| format!("token-view: INVALID_PATTERN: {path}:{} is not JSON", lineno + 1))?;
            let arr = value
                .as_array()
                .or_else(|| value.get("pattern").and_then(Value::as_array))
                .ok_or_else(|| {
                    anyhow!(
                        "token-view: INVALID_PATTERN: {path}:{} needs a pattern array",
                        lineno + 1
                    )
                })?;
            arr.iter()
                .map(|x| {
                    let n = x.as_u64().ok_or_else(|| {
                        anyhow!(
                            "token-view: INVALID_PATTERN: {path}:{} token is not a nonnegative integer",
                            lineno + 1
                        )
                    })?;
                    u32::try_from(n).map_err(|_| {
                        anyhow!(
                            "token-view: INVALID_PATTERN: {path}:{} token {n} is outside u32",
                            lineno + 1
                        )
                    })
                })
                .collect::<Result<Vec<_>>>()?
        } else {
            trimmed
                .split(|c: char| c == ',' || c.is_whitespace())
                .filter(|s| !s.is_empty())
                .map(|s| {
                    s.parse::<u32>().map_err(|_| {
                        anyhow!(
                            "token-view: INVALID_PATTERN: {path}:{} token {s:?} is not a u32 token id",
                            lineno + 1
                        )
                    })
                })
                .collect::<Result<Vec<_>>>()?
        };
        ensure!(
            !ids.is_empty(),
            "token-view: INVALID_PATTERN: {path}:{} is an empty token pattern",
            lineno + 1
        );
        patterns.push(ids);
    }
    ensure!(
        !patterns.is_empty(),
        "token-view: {path}: pattern file holds 0 patterns"
    );
    Ok(patterns)
}

fn validate_pattern(pattern: &[u32], vocab_size: u64) -> Result<()> {
    ensure!(
        !pattern.is_empty(),
        "token-view: INVALID_PATTERN: empty token pattern"
    );
    ensure!(
        pattern.len() <= MAX_PATTERN_TOKENS,
        "token-view: INVALID_PATTERN: token depth {} exceeds {MAX_PATTERN_TOKENS}",
        pattern.len()
    );
    for &t in pattern {
        ensure!(
            t != SEP_TOKEN && t != TERM_TOKEN && (t as u64) < vocab_size,
            "token-view: INVALID_PATTERN: token id {t} is not a content token (content ids are 0..{})",
            vocab_size - 1
        );
    }
    Ok(())
}

// ---------------------------------------------------------------- query engine

#[derive(Clone, Debug, PartialEq, Eq)]
struct Occurrence {
    pos: u64,
    end: u64,
    doc_id: u64,
    token_global_index: u64,
    token_index_local: u64,
    next_symbol: u32,
    end_is_doc_end: bool,
}

#[derive(Clone, Debug, Default)]
struct IndexQueryInfo {
    global_interval_rows: u64,
    global_lo: u64,
    global_hi: u64,
    distinct_symbols: usize,
    wavelet_rank_steps: u64,
    sa_samples_used: u64,
    token_lf_steps: u64,
    max_token_lf_steps: u64,
    document_table_touches: u64,
}

struct TokenStats {
    status: &'static str,
    raw_support: u64,
    content_support: u64,
    sep_count: u64,
    histogram: BTreeMap<u32, u64>,
    vocab_size: u64,
    byte_interval_width: u64,
    byte_spelling_len: usize,
    rows_located: u64,
    lf_steps: u64,
    max_lf_steps: u64,
    rejected_start: u64,
    rejected_end: u64,
    rejected_token_mismatch: u64,
    rejected_cross_doc: u64,
    rejected_out_of_range: u64,
    sidecar_rank_calls: u64,
    sidecar_token_reads: u64,
    occurrences: Vec<Occurrence>,
    truncated: bool,
    query_us: u64,
    index_info: Option<IndexQueryInfo>,
}

fn status_for(raw_support: u64, distinct: usize) -> &'static str {
    if raw_support == 0 {
        "OFF_CORPUS"
    } else if distinct == 1 {
        "FORCED"
    } else {
        "FORK"
    }
}

fn query_token_pattern(
    index: &Index,
    doc_starts: &DocStarts,
    tier1: &Tier1,
    vocab: &TokenizerVocab,
    pattern: &[u32],
    exact_budget: u64,
    collect_limit: Option<u64>,
    threads: usize,
) -> Result<TokenStats> {
    let text_len = tier1.text_len();
    let depth = pattern.len() as u64;
    let mut byte_pat: Vec<u8> = Vec::new();
    let mut cum: Vec<usize> = Vec::with_capacity(pattern.len() + 1);
    cum.push(0);
    for &t in pattern {
        let spelled = vocab.get(t)?;
        ensure!(
            byte_pat.len() + spelled.len() <= MAX_PATTERN_BYTES,
            "token-view: INVALID_PATTERN: token pattern byte spelling exceeds {MAX_PATTERN_BYTES} bytes"
        );
        byte_pat.extend_from_slice(spelled);
        cum.push(byte_pat.len());
    }
    ensure!(
        !byte_pat.is_empty(),
        "token-view: INVALID_PATTERN: empty byte spelling"
    );

    let t_query = Instant::now();
    let sigma = index.reader.sigma;
    let present: [bool; 256] = std::array::from_fn(|b| {
        let symbol = sigma[b] as usize;
        symbol != 0 && index.total[symbol] != 0
    });
    let (lo, hi) = if byte_pat.iter().any(|&b| !present[b as usize]) {
        (0u64, 0u64)
    } else {
        let mut work: Vec<u8> = byte_pat.iter().map(|&b| sigma[b as usize]).collect();
        work.reverse();
        let mut cx = index.ctx();
        cx.search(&work)
    };
    let width = hi.saturating_sub(lo);
    if exact_budget > 0 && width > exact_budget {
        bail!(
            "token-view: EXACT_BUDGET_EXCEEDED byte_interval_width={width} \
             exact_budget={exact_budget} (raise --exact-budget; exact path never silently samples)"
        );
    }

    let mut rows_located = 0u64;
    let mut lf_steps = 0u64;
    let mut max_lf_steps = 0u64;
    let positions: Vec<u64> = if width == 0 {
        Vec::new()
    } else if threads > 1 && width >= PARALLEL_LOCATE_MIN {
        let (positions, steps, max_steps, _blocks) = index.locate_range(lo, hi);
        rows_located = width;
        lf_steps = steps;
        max_lf_steps = max_steps;
        positions
    } else {
        let mut cx = index.ctx();
        let mut out = Vec::with_capacity(width as usize);
        for row in lo..hi {
            let (p, st) = cx.locate_steps(row);
            out.push(p);
            lf_steps += st;
            max_lf_steps = max_lf_steps.max(st);
            rows_located += 1;
        }
        out
    };

    let mut histogram: BTreeMap<u32, u64> = BTreeMap::new();
    let mut raw_support = 0u64;
    let mut occurrences: Vec<Occurrence> = Vec::new();
    let mut truncated = false;
    let mut rejected_start = 0u64;
    let mut rejected_end = 0u64;
    let mut rejected_token_mismatch = 0u64;
    let mut rejected_cross_doc = 0u64;
    let mut rejected_out_of_range = 0u64;
    let mut sidecar_rank_calls = 0u64;
    let mut sidecar_token_reads = 0u64;

    let collect_cap = collect_limit.unwrap_or(u64::MAX);
    for &pos in &positions {
        let end = match pos.checked_add(byte_pat.len() as u64) {
            Some(e) => e,
            None => {
                rejected_out_of_range += 1;
                continue;
            }
        };
        if pos >= text_len || end > text_len {
            rejected_out_of_range += 1;
            continue;
        }
        let (doc_id, doc_start) = doc_starts.rank_start(pos);
        let info = tier1.doc_info(doc_id)?;
        if info.content_start != doc_start {
            bail!(
                "token-view: fail-closed: m15 doc {doc_id} start {doc_start} disagrees with sidecar content_start {}",
                info.content_start
            );
        }
        if tier1.lookup_byte(doc_id, pos)? != Tier1Status::Boundary {
            rejected_start += 1;
            continue;
        }
        if end > info.content_end {
            rejected_cross_doc += 1;
            continue;
        }
        let g = tier1.rank1(pos)?;
        sidecar_rank_calls += 1;
        let doc_tokens_end = info.token_first + u64::from(info.token_count);
        if g < info.token_first || g + depth > doc_tokens_end {
            rejected_cross_doc += 1;
            continue;
        }
        let ids = tier1.token_ids_at_global(g, pattern.len())?;
        sidecar_token_reads += pattern.len() as u64;
        if ids.as_slice() != pattern {
            rejected_token_mismatch += 1;
            continue;
        }
        // Internal token boundaries must align with the cumulative token byte
        // offsets (both sides of every token in the context).
        let mut internal_bad = false;
        for i in 1..pattern.len() {
            let off = match pos.checked_add(cum[i] as u64) {
                Some(o) => o,
                None => {
                    internal_bad = true;
                    break;
                }
            };
            if off >= info.content_end {
                internal_bad = true;
                break;
            }
            if !tier1.bit_at(off)? {
                internal_bad = true;
                break;
            }
            sidecar_rank_calls += 1;
            if tier1.rank1(off)? != g + i as u64 {
                internal_bad = true;
                break;
            }
        }
        if internal_bad {
            rejected_end += 1;
            continue;
        }
        let (next_symbol, end_is_doc_end) = if end == info.content_end {
            if g + depth != doc_tokens_end {
                rejected_end += 1;
                continue;
            }
            (SEP_TOKEN, true)
        } else {
            if end >= info.content_end {
                rejected_end += 1;
                continue;
            }
            if !tier1.bit_at(end)? {
                rejected_end += 1;
                continue;
            }
            sidecar_rank_calls += 1;
            if tier1.rank1(end)? != g + depth {
                rejected_end += 1;
                continue;
            }
            if g + depth >= doc_tokens_end {
                rejected_end += 1;
                continue;
            }
            let nv = tier1.token_ids_at_global(g + depth, 1)?;
            sidecar_token_reads += 1;
            ensure!(nv.len() == 1, "token-view: fail-closed: next token read returned wrong length");
            let nv = nv[0];
            ensure!(
                nv != TERM_TOKEN && nv != SEP_TOKEN && (nv as u64) < tier1.vocab_size(),
                "token-view: fail-closed: next token id {nv} is not a content token"
            );
            (nv, false)
        };
        raw_support += 1;
        *histogram.entry(next_symbol).or_insert(0) += 1;
        if (occurrences.len() as u64) < collect_cap {
            occurrences.push(Occurrence {
                pos,
                end,
                doc_id,
                token_global_index: g,
                token_index_local: g - info.token_first,
                next_symbol,
                end_is_doc_end,
            });
        } else {
            truncated = true;
        }
    }

    // All-vocabulary mass accounting: raw_support == content_support + sep_count
    // == sum(histogram); TERM must never appear.
    let mut sep_count = 0u64;
    let mut content_support = 0u64;
    for (&symbol, &count) in &histogram {
        ensure!(
            symbol != TERM_TOKEN,
            "token-view: fail-closed: TERM={TERM_TOKEN} leaked into the next-symbol histogram"
        );
        if symbol == SEP_TOKEN {
            sep_count += count;
        } else {
            ensure!(
                (symbol as u64) < tier1.vocab_size(),
                "token-view: fail-closed: next symbol {symbol} is out of vocabulary"
            );
            content_support += count;
        }
    }
    let hist_sum: u64 = histogram.values().sum();
    ensure!(
        hist_sum == raw_support && content_support + sep_count == raw_support,
        "token-view: fail-closed: accounting mismatch raw_support={raw_support} \
         content_support={content_support} sep_count={sep_count} hist_sum={hist_sum}"
    );
    let status = status_for(raw_support, histogram.len());
    let query_us = t_query.elapsed().as_micros() as u64;
    Ok(TokenStats {
        status,
        raw_support,
        content_support,
        sep_count,
        histogram,
        vocab_size: tier1.vocab_size(),
        byte_interval_width: width,
        byte_spelling_len: byte_pat.len(),
        rows_located,
        lf_steps,
        max_lf_steps,
        rejected_start,
        rejected_end,
        rejected_token_mismatch,
        rejected_cross_doc,
        rejected_out_of_range,
        sidecar_rank_calls,
        sidecar_token_reads,
        occurrences,
        truncated,
        query_us,
        index_info: None,
    })
}

// --------------------------------------------------------------------- output

fn json_hist(hist: &BTreeMap<u32, u64>) -> String {
    let mut out = String::from("{");
    for (i, (token, count)) in hist.iter().enumerate() {
        if i != 0 {
            out.push(',');
        }
        out.push_str(&format!("\"{token}\":{count}"));
    }
    out.push('}');
    out
}

fn occurrences_json(occurrences: &[Occurrence]) -> String {
    let mut out = String::from("[");
    for (i, o) in occurrences.iter().enumerate() {
        if i != 0 {
            out.push(',');
        }
        out.push_str(&format!(
            "{{\"pos\":{},\"end\":{},\"doc_id\":{},\"token_global_index\":{},\
             \"token_index_local\":{},\"next_symbol\":{},\"end_is_doc_end\":{}}}",
            o.pos,
            o.end,
            o.doc_id,
            o.token_global_index,
            o.token_index_local,
            o.next_symbol,
            o.end_is_doc_end
        ));
    }
    out.push(']');
    out
}

fn branch_entries(hist: &BTreeMap<u32, u64>, top_k: Option<u64>) -> (Vec<(u32, u64)>, u64, bool) {
    let mut entries: Vec<(u32, u64)> = hist.iter().map(|(&t, &c)| (t, c)).collect();
    entries.sort_by(|a, b| b.1.cmp(&a.1).then(a.0.cmp(&b.0)));
    let total: u64 = entries.iter().map(|&(_, c)| c).sum();
    let take = match top_k {
        Some(k) => (k.min(entries.len() as u64)) as usize,
        None => entries.len(),
    };
    let truncated = take < entries.len();
    let emitted = entries[..take].to_vec();
    let emitted_sum: u64 = emitted.iter().map(|&(_, c)| c).sum();
    (emitted, total - emitted_sum, truncated)
}

fn emit_record(
    out: &mut impl Write,
    pattern_id: usize,
    pattern: &[u32],
    op: &str,
    stats: &TokenStats,
    query_us_cold: u64,
    query_us_warm: u64,
    top_k: Option<u64>,
) -> Result<()> {
    let pattern_list: Vec<String> = pattern.iter().map(|t| t.to_string()).collect();
    let mut line = format!(
        "{{\"type\":\"token_view\",\"op\":\"{op}\",\"pattern_id\":{pattern_id},\
         \"pattern\":[{}],\"status\":\"{}\",\"raw_support\":{},\"content_support\":{},\
         \"sep_count\":{},\"vocab_size\":{},\"byte_interval_width\":{},\"byte_spelling_len\":{},\
         \"rows_located\":{},\"lf_steps\":{},\"max_lf_steps\":{},\"rejected_start\":{},\
         \"rejected_end\":{},\"rejected_token_mismatch\":{},\"rejected_cross_doc\":{},\
         \"rejected_out_of_range\":{},\"sidecar_rank_calls\":{},\"sidecar_token_reads\":{},\
         \"query_us_cold\":{query_us_cold},\"query_us_warm\":{query_us_warm}",
        pattern_list.join(","),
        stats.status,
        stats.raw_support,
        stats.content_support,
        stats.sep_count,
        stats.vocab_size,
        stats.byte_interval_width,
        stats.byte_spelling_len,
        stats.rows_located,
        stats.lf_steps,
        stats.max_lf_steps,
        stats.rejected_start,
        stats.rejected_end,
        stats.rejected_token_mismatch,
        stats.rejected_cross_doc,
        stats.rejected_out_of_range,
        stats.sidecar_rank_calls,
        stats.sidecar_token_reads,
    );
    match op {
        "next-token" => {
            line.push_str(&format!(
                ",\"next_symbol_histogram\":{}",
                json_hist(&stats.histogram)
            ));
        }
        "branch" => {
            let (emitted, other, truncated) = branch_entries(&stats.histogram, top_k);
            let items: Vec<String> = emitted
                .iter()
                .map(|&(t, c)| format!("{{\"token\":{t},\"count\":{c}}}"))
                .collect();
            line.push_str(&format!(
                ",\"branches\":[{}],\"other\":{},\"truncated\":{}",
                items.join(","),
                other,
                truncated
            ));
        }
        "query" => {
            line.push_str(&format!(
                ",\"occurrences\":{},\"taken\":{},\"truncated\":{}",
                occurrences_json(&stats.occurrences),
                stats.occurrences.len(),
                stats.truncated
            ));
        }
        "count" => {}
        _ => unreachable!("validated --op"),
    }
    line.push('}');
    writeln!(out, "{line}")?;
    Ok(())
}

// ------------------------------------------------------------------ sys stats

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

fn open_fd_count() -> u64 {
    std::fs::read_dir("/proc/self/fd")
        .map(|d| d.count() as u64)
        .unwrap_or(0)
}

// ------------------------------------------------------------------- command

// ------------------------------------------------------- token-index source

/// Bounded LRU cache of tokenized documents for direct byte-span resolution.
/// Keyed by immutable `doc_id`; entries are shared `Arc`s so parallel workers
/// never clone token/span vectors. Eviction is deterministic by last-use
/// order and bounded by token count; a document larger than the whole
/// budget is not cached.
struct SpanDocCache {
    entries: HashMap<u64, Arc<TokenizedDocument>>,
    order: VecDeque<u64>,
    total_tokens: u64,
    max_tokens: u64,
}

impl SpanDocCache {
    fn new(max_tokens: u64) -> Self {
        Self {
            entries: HashMap::new(),
            order: VecDeque::new(),
            total_tokens: 0,
            max_tokens,
        }
    }

    fn get(&mut self, doc_id: u64) -> Option<Arc<TokenizedDocument>> {
        let tok = self.entries.get(&doc_id)?.clone();
        if let Some(pos) = self.order.iter().position(|&d| d == doc_id) {
            self.order.remove(pos);
        }
        self.order.push_back(doc_id);
        Some(tok)
    }

    fn insert(&mut self, doc_id: u64, doc: Arc<TokenizedDocument>) {
        let tokens = doc.ids.len() as u64;
        if tokens > self.max_tokens {
            return;
        }
        if let Some(old) = self.entries.insert(doc_id, doc) {
            self.total_tokens -= old.ids.len() as u64;
            if let Some(pos) = self.order.iter().position(|&d| d == doc_id) {
                self.order.remove(pos);
            }
        }
        self.order.push_back(doc_id);
        self.total_tokens += tokens;
        while self.total_tokens > self.max_tokens {
            let Some(oldest) = self.order.pop_front() else {
                break;
            };
            if let Some(old) = self.entries.remove(&oldest) {
                self.total_tokens -= old.ids.len() as u64;
            }
        }
    }
}

struct DirectSpanMapper {
    raw_file: File,
    raw_path: String,
    raw_extent: u64,
    docs_map: DirectDocsMap,
    tokenizer: BuiltinTokenizer,
    cache: SpanDocCache,
    docs_tokenized: u64,
    tokens_read: u64,
}

/// Outcome of resolving all occurrences of one document group. `Err` carries
/// the occurrence index of the first failure in that group so callers can
/// report the same first failing occurrence as the serial path.
enum DocGroupOutcome {
    Ok {
        doc: TokenizedDocument,
        spans: Vec<(usize, (u64, u64))>,
    },
    Err {
        at: usize,
        err: anyhow::Error,
    },
}

impl DirectSpanMapper {
    fn open(
        index: &Xstk3Index,
        corpus_assert: Option<&str>,
        docs_map_assert: Option<&str>,
    ) -> Result<Self> {
        let db = index
            .manifest()
            .get("direct_binding")
            .and_then(Value::as_object)
            .ok_or_else(|| {
                anyhow!("TOKEN_INDEX_DIRECT_BINDING_MISMATCH: index manifest has no direct_binding")
            })?;
        let raw_obj = db
            .get("raw_corpus")
            .and_then(Value::as_object)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_DIRECT_BINDING_MISMATCH: raw_corpus missing"))?;
        let bound_raw = raw_obj
            .get("path")
            .and_then(Value::as_str)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_DIRECT_BINDING_MISMATCH: raw_corpus.path missing"))?;
        if let Some(c) = corpus_assert {
            ensure_local_path(c, "--corpus")?;
            let c_canon = std::fs::canonicalize(c).unwrap_or_else(|_| std::path::PathBuf::from(c));
            let r_canon = std::fs::canonicalize(bound_raw)
                .unwrap_or_else(|_| std::path::PathBuf::from(bound_raw));
            ensure!(
                c_canon == r_canon,
                "TOKEN_INDEX_IDENTITY_MISMATCH: --corpus assertion {c} disagrees with direct binding raw corpus {bound_raw}"
            );
        }
        ensure_local_path(bound_raw, "raw corpus")?;
        let raw_canon = std::fs::canonicalize(bound_raw)
            .with_context(|| format!("token-view: canonicalize raw corpus {bound_raw}"))?;
        ensure!(
            raw_canon.is_file(),
            "TOKEN_INDEX_RAW_CORPUS_REQUIRED: raw corpus {} is not a regular file",
            raw_canon.display()
        );
        let raw_meta = std::fs::metadata(&raw_canon)?;
        let raw_file_bytes = raw_meta.len();
        let want_raw_bytes = raw_obj
            .get("bytes")
            .and_then(Value::as_u64)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_DIRECT_BINDING_MISMATCH: raw_corpus.bytes missing"))?;
        let prefix_bound = raw_obj.get("prefix_bytes").and_then(Value::as_u64);
        let file_field = raw_obj.get("file_bytes").and_then(Value::as_u64);
        let raw_extent = match prefix_bound {
            Some(pb) => {
                ensure!(
                    pb == want_raw_bytes,
                    "TOKEN_INDEX_IDENTITY_MISMATCH: raw_corpus.prefix_bytes {pb} != raw_corpus.bytes {want_raw_bytes}"
                );
                match file_field {
                    Some(fb) if fb == pb => ensure!(
                        raw_file_bytes == fb,
                        "TOKEN_INDEX_IDENTITY_MISMATCH: raw corpus {} bytes {raw_file_bytes} != bound file_bytes {fb}",
                        raw_canon.display()
                    ),
                    Some(fb) => {
                        ensure!(
                            fb >= pb,
                            "TOKEN_INDEX_IDENTITY_MISMATCH: raw_corpus.file_bytes {fb} < prefix_bytes {pb}"
                        );
                        ensure!(
                            raw_file_bytes >= pb,
                            "TOKEN_INDEX_IDENTITY_MISMATCH: raw corpus {} bytes {raw_file_bytes} < bound prefix_bytes {pb}",
                            raw_canon.display()
                        );
                    }
                    None => ensure!(
                        raw_file_bytes >= pb,
                        "TOKEN_INDEX_IDENTITY_MISMATCH: raw corpus {} bytes {raw_file_bytes} < bound prefix_bytes {pb}",
                        raw_canon.display()
                    ),
                }
                pb
            }
            None => {
                ensure!(
                    raw_file_bytes == want_raw_bytes,
                    "TOKEN_INDEX_IDENTITY_MISMATCH: raw corpus {} bytes {raw_file_bytes} disagrees with direct binding bytes {want_raw_bytes}",
                    raw_canon.display()
                );
                want_raw_bytes
            }
        };
        let want_raw_sha = raw_obj
            .get("sha256")
            .and_then(Value::as_str)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_DIRECT_BINDING_MISMATCH: raw_corpus.sha256 missing"))?;
        ensure!(
            want_raw_sha == bytes32_to_hex(&index.header().identity.raw_sha256),
            "TOKEN_INDEX_IDENTITY_MISMATCH: raw_corpus.sha256 disagrees with header identity raw_sha256"
        );
        let raw_sha = bytes32_to_hex(&sha256_file_prefix(&raw_canon, raw_extent)?.1);
        ensure!(
            raw_sha == want_raw_sha,
            "TOKEN_INDEX_IDENTITY_MISMATCH: raw corpus {} extent [0,{raw_extent}) sha256 {raw_sha} disagrees with direct binding {want_raw_sha}",
            raw_canon.display()
        );

        let dm_obj = db
            .get("docs_map")
            .and_then(Value::as_object)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_DIRECT_BINDING_MISMATCH: docs_map missing"))?;
        let seps_path = dm_obj
            .get("seps_path")
            .and_then(Value::as_str)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_DIRECT_BINDING_MISMATCH: docs_map.seps_path missing"))?;
        let meta_path = dm_obj.get("meta_path").and_then(Value::as_str);
        let map_limit = prefix_bound.map(|_| raw_extent);
        let docs_map = if let Some(d) = docs_map_assert {
            ensure_local_path(d, "--docs-map")?;
            let d_canon = std::fs::canonicalize(d).unwrap_or_else(|_| std::path::PathBuf::from(d));
            let seps_canon = std::fs::canonicalize(seps_path)
                .unwrap_or_else(|_| std::path::PathBuf::from(seps_path));
            ensure!(
                d_canon.join("seps.bin") == seps_canon,
                "TOKEN_INDEX_IDENTITY_MISMATCH: --docs-map assertion {d} disagrees with direct binding docs map {seps_path}"
            );
            DirectDocsMap::open_limited(&raw_canon, &d_canon, map_limit)?
        } else {
            let meta_p = meta_path.map(std::path::PathBuf::from);
            DirectDocsMap::open_paths_limited(
                &raw_canon,
                std::path::Path::new(seps_path),
                meta_p.as_deref(),
                map_limit,
            )?
        };
        let want_seps = dm_obj.get("seps_sha256").and_then(Value::as_str).unwrap_or("");
        let want_meta = dm_obj.get("meta_sha256").and_then(Value::as_str);
        ensure!(
            docs_map.seps_sha256 == want_seps
                && docs_map.meta_sha256.as_deref() == want_meta
                && docs_map.doc_count == index.header().doc_count
                && docs_map.text_len == raw_extent
                && docs_map.policy == index.manifest().get("policy").and_then(Value::as_str).unwrap_or(""),
            "TOKEN_INDEX_IDENTITY_MISMATCH: docs map hashes/counts disagree with direct binding or index"
        );
        if let Some(v) = dm_obj.get("map_corpus_bytes").and_then(Value::as_u64) {
            ensure!(
                v == docs_map.map_corpus_bytes,
                "TOKEN_INDEX_IDENTITY_MISMATCH: docs_map.map_corpus_bytes {v} disagrees with opened map corpus {}",
                docs_map.map_corpus_bytes
            );
        }
        if let Some(v) = dm_obj.get("text_len").and_then(Value::as_u64) {
            ensure!(
                v == raw_extent,
                "TOKEN_INDEX_IDENTITY_MISMATCH: docs_map.text_len {v} disagrees with bound raw extent {raw_extent}"
            );
        }
        if let Some(v) = dm_obj.get("map_doc_count").and_then(Value::as_u64) {
            ensure!(
                v == docs_map.map_doc_count,
                "TOKEN_INDEX_IDENTITY_MISMATCH: docs_map.map_doc_count {v} disagrees with opened map {}",
                docs_map.map_doc_count
            );
        }
        if let Some(v) = dm_obj.get("last_partial_tail").and_then(Value::as_bool) {
            ensure!(
                v == docs_map.last_partial_tail,
                "TOKEN_INDEX_IDENTITY_MISMATCH: docs_map.last_partial_tail {v} disagrees with opened map {}",
                docs_map.last_partial_tail
            );
        }

        let tok = db
            .get("tokenizer")
            .and_then(Value::as_object)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_DIRECT_BINDING_MISMATCH: tokenizer missing"))?;
        let tok_path = tok
            .get("path")
            .and_then(Value::as_str)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_DIRECT_BINDING_MISMATCH: tokenizer.path missing"))?;
        let cfg_path = tok
            .get("config_path")
            .and_then(Value::as_str)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_DIRECT_BINDING_MISMATCH: tokenizer.config_path missing"))?;
        ensure_local_path(tok_path, "tokenizer")?;
        ensure_local_path(cfg_path, "tokenizer config")?;
        let tokenizer = BuiltinTokenizer::open(std::path::Path::new(tok_path), std::path::Path::new(cfg_path))?;
        let tid = tokenizer.identity();
        ensure!(
            tid.tokenizer_sha256 == tok.get("sha256").and_then(Value::as_str).unwrap_or("")
                && tid.config_sha256 == tok.get("config_sha256").and_then(Value::as_str).unwrap_or("")
                && tid.vocab_sha256 == tok.get("vocab_sha256").and_then(Value::as_str).unwrap_or("")
                && tid.vocab_size == index.header().vocab_size
                && tid.source_file_sha256 == tok.get("source_file_sha256").and_then(Value::as_str).unwrap_or(""),
            "TOKEN_INDEX_TOKENIZER_HASH_MISMATCH: bound tokenizer/config/vocab disagrees with direct binding"
        );
        ensure!(
            tid.implementation == tok.get("implementation").and_then(Value::as_str).unwrap_or("")
                && tid.implementation_version
                    == tok.get("implementation_version").and_then(Value::as_str).unwrap_or("")
                && tid.implementation_features
                    == tok.get("implementation_features").and_then(Value::as_str).unwrap_or(""),
            "TOKEN_INDEX_TOKENIZER_IMPL_MISMATCH: bound tokenizer implementation disagrees with direct binding"
        );
        let raw_file = File::open(&raw_canon)
            .with_context(|| format!("token-view: open raw corpus {}", raw_canon.display()))?;
        Ok(Self {
            raw_file,
            raw_path: raw_canon.to_string_lossy().into_owned(),
            raw_extent,
            docs_map,
            tokenizer,
            cache: SpanDocCache::new(SPAN_CACHE_MAX_TOKENS),
            docs_tokenized: 0,
            tokens_read: 0,
        })
    }

    fn read_doc_bytes(&self, start: u64, end: u64) -> Result<Vec<u8>> {
        ensure!(end >= start, "TOKEN_INDEX_QUERY_INCONSISTENT: reversed doc interval");
        ensure!(
            end <= self.raw_extent,
            "TOKEN_INDEX_QUERY_INCONSISTENT: doc interval end {end} beyond bound raw extent {}",
            self.raw_extent
        );
        let len = (end - start) as usize;
        let mut buf = vec![0u8; len];
        let mut off = start;
        let mut done = 0usize;
        while done < len {
            let n = self
                .raw_file
                .read_at(&mut buf[done..], off)
                .with_context(|| format!("token-view: read raw corpus at {off}"))?;
            if n == 0 {
                bail!(
                    "TOKEN_INDEX_QUERY_INCONSISTENT: raw corpus short read at {off} in {}",
                    self.raw_path
                );
            }
            done += n;
            off += n as u64;
        }
        Ok(buf)
    }

    fn doc_bounds(&self, doc_id: u64) -> Result<(u64, u64)> {
        let di = doc_id as usize;
        let doc_start = *self
            .docs_map
            .content_start
            .get(di)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_QUERY_INCONSISTENT: doc {} outside docs map", doc_id))?;
        let doc_end = *self
            .docs_map
            .content_end
            .get(di)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_QUERY_INCONSISTENT: doc {} outside docs map", doc_id))?;
        ensure!(
            doc_start <= doc_end && doc_end <= self.raw_extent,
            "TOKEN_INDEX_QUERY_INCONSISTENT: doc {} interval [{doc_start},{doc_end}) outside bound raw extent {}",
            doc_id,
            self.raw_extent
        );
        Ok((doc_start, doc_end))
    }

    fn tokenize_doc(
        &self,
        doc_id: u64,
        doc_row: &Xstk3DocRow,
        doc_start: u64,
        doc_end: u64,
    ) -> Result<TokenizedDocument> {
        let buf = self.read_doc_bytes(doc_start, doc_end)?;
        let tok = self.tokenizer.tokenize_bytes(&buf)?;
        validate_content_token_ids(&tok.ids)?;
        ensure!(
            tok.ids.len() as u64 == u64::from(doc_row.token_count),
            "TOKEN_INDEX_DIRECT_SPAN_MISMATCH: doc {} tokenizer produced {} tokens, docs table says {}",
            doc_id,
            tok.ids.len(),
            doc_row.token_count
        );
        Ok(tok)
    }

    fn map_occurrence_in_doc(
        pattern: &[u32],
        occ: &Xstk3Occurrence,
        tok: &TokenizedDocument,
        doc_row: &Xstk3DocRow,
        doc_start: u64,
        doc_end: u64,
    ) -> Result<(u64, u64)> {
        let depth = pattern.len() as u64;
        ensure!(
            occ.token_index_local < u64::from(doc_row.token_count)
                && occ.token_index_local + depth <= u64::from(doc_row.token_count)
                && occ.token_global_index == doc_row.token_first_global + occ.token_index_local,
            "TOKEN_INDEX_QUERY_INCONSISTENT: occurrence local/global offset disagrees with docs table"
        );
        let lo = occ.token_index_local as usize;
        let hi = lo + pattern.len();
        ensure!(
            tok.ids[lo..hi] == *pattern,
            "TOKEN_INDEX_QUERY_INCONSISTENT: direct tokenizer ids at global {} disagree with pattern",
            occ.token_global_index
        );
        let expected_next = if occ.end_is_doc_end {
            ensure!(
                hi == tok.ids.len(),
                "TOKEN_INDEX_QUERY_INCONSISTENT: occurrence marked doc-end before last token"
            );
            SEP_TOKEN
        } else {
            ensure!(
                hi < tok.ids.len(),
                "TOKEN_INDEX_QUERY_INCONSISTENT: occurrence next token missing at doc end"
            );
            tok.ids[hi]
        };
        ensure!(
            occ.next_symbol != TERM_TOKEN
                && occ.next_symbol == expected_next
                && (occ.next_symbol == SEP_TOKEN) == occ.end_is_doc_end,
            "TOKEN_INDEX_QUERY_INCONSISTENT: next symbol disagrees with direct tokenization"
        );
        let span_start = tok.byte_spans[lo].start;
        let span_end = tok.byte_spans[hi - 1].end;
        let pos = doc_start
            .checked_add(span_start)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_QUERY_INCONSISTENT: byte start overflow"))?;
        let end = doc_start
            .checked_add(span_end)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_QUERY_INCONSISTENT: byte end overflow"))?;
        ensure!(
            pos < end && end <= doc_end,
            "TOKEN_INDEX_QUERY_INCONSISTENT: direct byte span [{pos},{end}) outside doc content_end {doc_end}"
        );
        if occ.end_is_doc_end {
            ensure!(
                end == doc_end,
                "TOKEN_INDEX_QUERY_INCONSISTENT: doc-end occurrence byte end {end} != content_end {doc_end}"
            );
        }
        Ok((pos, end))
    }

    fn map_doc_occurrences(
        pattern: &[u32],
        occurrences: &[Xstk3Occurrence],
        idxs: &[usize],
        tok: &TokenizedDocument,
        doc_row: &Xstk3DocRow,
        doc_start: u64,
        doc_end: u64,
    ) -> (Vec<(usize, (u64, u64))>, Option<(usize, anyhow::Error)>) {
        let mut out = Vec::with_capacity(idxs.len());
        for &i in idxs {
            match Self::map_occurrence_in_doc(pattern, &occurrences[i], tok, doc_row, doc_start, doc_end) {
                Ok(span) => out.push((i, span)),
                Err(err) => return (out, Some((i, err))),
            }
        }
        (out, None)
    }

    fn resolve_miss(
        &self,
        index: &Xstk3Index,
        pattern: &[u32],
        occurrences: &[Xstk3Occurrence],
        doc_id: u64,
        idxs: &[usize],
    ) -> DocGroupOutcome {
        let first = idxs[0];
        if doc_id >= index.header().doc_count {
            return DocGroupOutcome::Err {
                at: first,
                err: anyhow!(
                    "TOKEN_INDEX_QUERY_INCONSISTENT: doc {} outside index doc_count {}",
                    doc_id,
                    index.header().doc_count
                ),
            };
        }
        let doc_row = match index.doc_row(doc_id) {
            Ok(r) => r,
            Err(err) => return DocGroupOutcome::Err { at: first, err },
        };
        let (doc_start, doc_end) = match self.doc_bounds(doc_id) {
            Ok(v) => v,
            Err(err) => return DocGroupOutcome::Err { at: first, err },
        };
        let doc = match self.tokenize_doc(doc_id, &doc_row, doc_start, doc_end) {
            Ok(doc) => doc,
            Err(err) => return DocGroupOutcome::Err { at: first, err },
        };
        let (spans, failed) =
            Self::map_doc_occurrences(pattern, occurrences, idxs, &doc, &doc_row, doc_start, doc_end);
        if let Some((at, err)) = failed {
            return DocGroupOutcome::Err { at, err };
        }
        DocGroupOutcome::Ok { doc, spans }
    }

    /// Resolve byte spans for every located occurrence. Occurrences are grouped
    /// by document so each document is tokenized once per call; the bounded
    /// cross-call cache reuses recent documents, and independent documents are
    /// re-tokenized in parallel up to the configured `-j` worker count. Every
    /// occurrence is still validated against the exact tokenizer ids, token
    /// counts, next symbol and byte span contract; errors select the same first
    /// failing occurrence as the serial row order.
    fn resolve_occurrences(
        &mut self,
        index: &Xstk3Index,
        pattern: &[u32],
        occurrences: &[Xstk3Occurrence],
        threads: usize,
    ) -> Result<Vec<(u64, u64)>> {
        if occurrences.is_empty() {
            return Ok(Vec::new());
        }
        let mut groups: HashMap<u64, Vec<usize>> = HashMap::new();
        let mut group_order: Vec<u64> = Vec::new();
        for (i, occ) in occurrences.iter().enumerate() {
            if !groups.contains_key(&occ.doc_id) {
                group_order.push(occ.doc_id);
            }
            groups.entry(occ.doc_id).or_default().push(i);
        }
        let mut hits: Vec<(u64, Arc<TokenizedDocument>, Vec<usize>)> = Vec::new();
        let mut misses: Vec<(u64, Vec<usize>)> = Vec::new();
        for doc_id in group_order {
            let idxs = groups.remove(&doc_id).expect("grouped doc");
            match self.cache.get(doc_id) {
                Some(tok) => hits.push((doc_id, tok, idxs)),
                None => misses.push((doc_id, idxs)),
            }
        }
        let mut resolved: Vec<Option<(u64, u64)>> = vec![None; occurrences.len()];
        let mut errors: Vec<(usize, anyhow::Error)> = Vec::new();
        for (doc_id, tok, idxs) in hits {
            let first = idxs[0];
            let doc_row = match index.doc_row(doc_id) {
                Ok(r) => r,
                Err(err) => {
                    errors.push((first, err));
                    continue;
                }
            };
            let (doc_start, doc_end) = match self.doc_bounds(doc_id) {
                Ok(v) => v,
                Err(err) => {
                    errors.push((first, err));
                    continue;
                }
            };
            let (spans, failed) =
                Self::map_doc_occurrences(pattern, occurrences, &idxs, &tok, &doc_row, doc_start, doc_end);
            for (i, span) in spans {
                resolved[i] = Some(span);
            }
            if let Some((at, err)) = failed {
                errors.push((at, err));
            }
        }
        let outcomes: Vec<(u64, DocGroupOutcome)> = {
            let mapper: &DirectSpanMapper = &*self;
            let resolve = |(doc_id, idxs): &(u64, Vec<usize>)| {
                let outcome = mapper.resolve_miss(index, pattern, occurrences, *doc_id, idxs);
                (*doc_id, outcome)
            };
            if threads > 1 {
                misses.par_iter().map(resolve).collect()
            } else {
                misses.iter().map(resolve).collect()
            }
        };
        for (doc_id, outcome) in outcomes {
            match outcome {
                DocGroupOutcome::Ok { doc, spans } => {
                    self.docs_tokenized += 1;
                    self.tokens_read += doc.ids.len() as u64;
                    self.cache.insert(doc_id, Arc::new(doc));
                    for (i, span) in spans {
                        resolved[i] = Some(span);
                    }
                }
                DocGroupOutcome::Err { at, err } => errors.push((at, err)),
            }
        }
        if let Some((_, err)) = errors.into_iter().min_by_key(|(at, _)| *at) {
            return Err(err);
        }
        Ok(resolved
            .into_iter()
            .map(|span| span.expect("every located occurrence resolved"))
            .collect())
    }
}

enum SpanSource {
    Tier1(Tier1),
    Direct(DirectSpanMapper),
}

impl SpanSource {
    fn label(&self) -> &'static str {
        match self {
            SpanSource::Tier1(_) => "tier1_sidecar",
            SpanSource::Direct(_) => "direct_tokenizer",
        }
    }

    fn direct_stats(&self) -> (u64, u64) {
        match self {
            SpanSource::Direct(d) => (d.docs_tokenized, d.tokens_read),
            SpanSource::Tier1(_) => (0, 0),
        }
    }
}

fn query_token_pattern_index(
    index: &Xstk3Index,
    span_source: Option<&mut SpanSource>,
    pattern: &[u32],
    op: &str,
    exact_budget: u64,
    collect_limit: Option<u64>,
    threads: usize,
) -> Result<TokenStats> {
    let t_query = Instant::now();
    let depth = pattern.len() as u64;
    let (cand_lo, cand_hi, fm_steps) = index.search_interval(pattern)?;
    let candidate_rows = cand_hi.saturating_sub(cand_lo);
    if op == "query" && exact_budget > 0 && candidate_rows > exact_budget {
        bail!(
            "token-view: EXACT_BUDGET_EXCEEDED candidate_rows={candidate_rows} \
             exact_budget={exact_budget} (raise --exact-budget; exact token-index query checks \
             candidate interval rows before validation and never silently samples)"
        );
    }
    let iq = index.query_interval(cand_lo, cand_hi, depth)?;
    let mut occurrences: Vec<Occurrence> = Vec::new();
    let mut rows_located = 0u64;
    let mut truncated = false;
    let mut sidecar_rank_calls = 0u64;
    let mut sidecar_token_reads = 0u64;
    let mut token_lf_steps = iq.token_lf_steps;
    let mut max_token_lf_steps = iq.max_token_lf_steps;
    let mut sa_samples_used = iq.sa_samples_used;
    let mut document_table_touches = iq.document_table_touches;
    let mut wavelet_rank_steps = iq.wavelet_rank_steps + fm_steps;
    if op == "query" {
        let mut span_source = span_source
            .ok_or_else(|| anyhow!("TOKEN_INDEX_SPAN_SOURCE_REQUIRED: --op query needs byte-span mapping"))?;
        let lim = collect_limit.unwrap_or(u64::MAX);
        let loc = index.locate_occurrences(pattern, &iq, lim)?;
        rows_located = loc.rows_located;
        truncated = loc.truncated;
        token_lf_steps += loc.token_lf_steps;
        max_token_lf_steps = max_token_lf_steps.max(loc.max_token_lf_steps);
        sa_samples_used += loc.sa_samples_used;
        document_table_touches += loc.document_table_touches;
        wavelet_rank_steps += loc.wavelet_rank_steps;
        match &mut *span_source {
            SpanSource::Tier1(tier1) => {
                for occ in &loc.occurrences {
                    ensure!(
                        occ.next_symbol != TERM_TOKEN,
                        "TOKEN_INDEX_QUERY_INCONSISTENT: TERM next symbol in occurrence"
                    );
                    ensure!(
                        (occ.next_symbol == SEP_TOKEN) == occ.end_is_doc_end,
                        "TOKEN_INDEX_QUERY_INCONSISTENT: next symbol disagrees with end_is_doc_end"
                    );
                    let info = tier1.doc_info(occ.doc_id)?;
                    ensure!(
                        occ.token_index_local < u64::from(info.token_count)
                            && occ.token_index_local + depth <= u64::from(info.token_count),
                        "TOKEN_INDEX_QUERY_INCONSISTENT: occurrence local offset out of document"
                    );
                    let g = occ.token_global_index;
                    ensure!(
                        g >= info.token_first && g - info.token_first == occ.token_index_local,
                        "TOKEN_INDEX_QUERY_INCONSISTENT: token_global_index disagrees with Tier-1 doc table"
                    );
                    let pos = tier1.select1(g)?;
                    sidecar_rank_calls += 1;
                    ensure!(
                        tier1.bit_at(pos)?,
                        "TOKEN_INDEX_QUERY_INCONSISTENT: select1({g})={pos} is not a boundary bit"
                    );
                    let rank = tier1.rank1(pos)?;
                    sidecar_rank_calls += 1;
                    ensure!(
                        rank == g,
                        "TOKEN_INDEX_QUERY_INCONSISTENT: rank1(select1({g})={pos})={rank}"
                    );
                    ensure!(
                        pos >= info.content_start && pos < info.content_end,
                        "TOKEN_INDEX_QUERY_INCONSISTENT: byte start {pos} outside doc content [{},{})",
                        info.content_start,
                        info.content_end
                    );
                    let end = if occ.end_is_doc_end {
                        info.content_end
                    } else {
                        let e = tier1.select1(g + depth)?;
                        sidecar_rank_calls += 1;
                        e
                    };
                    ensure!(
                        pos < end && end <= info.content_end,
                        "TOKEN_INDEX_QUERY_INCONSISTENT: byte span [{pos},{end}) outside doc content_end {}",
                        info.content_end
                    );
                    let ids = tier1.token_ids_at_global(g, pattern.len())?;
                    sidecar_token_reads += pattern.len() as u64;
                    ensure!(
                        ids.as_slice() == pattern,
                        "TOKEN_INDEX_QUERY_INCONSISTENT: Tier-1 token ids at global {g} disagree with pattern"
                    );
                    occurrences.push(Occurrence {
                        pos,
                        end,
                        doc_id: occ.doc_id,
                        token_global_index: occ.token_global_index,
                        token_index_local: occ.token_index_local,
                        next_symbol: occ.next_symbol,
                        end_is_doc_end: occ.end_is_doc_end,
                    });
                }
            }
            SpanSource::Direct(direct) => {
                let spans = direct.resolve_occurrences(index, pattern, &loc.occurrences, threads)?;
                for (occ, (pos, end)) in loc.occurrences.iter().zip(spans.into_iter()) {
                    ensure!(
                        occ.next_symbol != TERM_TOKEN,
                        "TOKEN_INDEX_QUERY_INCONSISTENT: TERM next symbol in occurrence"
                    );
                    ensure!(
                        (occ.next_symbol == SEP_TOKEN) == occ.end_is_doc_end,
                        "TOKEN_INDEX_QUERY_INCONSISTENT: next symbol disagrees with end_is_doc_end"
                    );
                    occurrences.push(Occurrence {
                        pos,
                        end,
                        doc_id: occ.doc_id,
                        token_global_index: occ.token_global_index,
                        token_index_local: occ.token_index_local,
                        next_symbol: occ.next_symbol,
                        end_is_doc_end: occ.end_is_doc_end,
                    });
                }
            }
        }
    }
    let index_info = IndexQueryInfo {
        global_interval_rows: iq.candidate_rows,
        global_lo: iq.lo,
        global_hi: iq.hi,
        distinct_symbols: iq.distinct_symbols,
        wavelet_rank_steps,
        sa_samples_used,
        token_lf_steps,
        max_token_lf_steps,
        document_table_touches,
    };
    let query_us = t_query.elapsed().as_micros() as u64;
    Ok(TokenStats {
        status: iq.status,
        raw_support: iq.raw_support,
        content_support: iq.content_support,
        sep_count: iq.sep_count,
        histogram: iq.histogram,
        vocab_size: index.vocab_size(),
        byte_interval_width: 0,
        byte_spelling_len: 0,
        rows_located,
        lf_steps: 0,
        max_lf_steps: 0,
        rejected_start: 0,
        rejected_end: 0,
        rejected_token_mismatch: 0,
        rejected_cross_doc: 0,
        rejected_out_of_range: 0,
        sidecar_rank_calls,
        sidecar_token_reads,
        occurrences,
        truncated,
        query_us,
        index_info: Some(index_info),
    })
}

fn command_token_index(
    a: &Args,
    token_index_path: &str,
    patterns: &[Vec<u32>],
    rss_start_kb: u64,
) -> Result<()> {
    let t0 = Instant::now();
    ensure_local_path(token_index_path, "--token-index")?;
    if let Some(c) = &a.corpus {
        ensure_local_path(c, "--corpus")?;
    }
    if let Some(d) = &a.docs_map {
        ensure_local_path(d, "--docs-map")?;
    }
    let t_idx = Instant::now();
    let index = Xstk3Index::open(token_index_path)?;
    let index_open_validation_ms = t_idx.elapsed().as_secs_f64() * 1e3;
    let vocab_size = index.vocab_size();
    for (pid, pattern) in patterns.iter().enumerate() {
        validate_pattern(pattern, vocab_size)
            .with_context(|| format!("token-view: pattern_id {pid}"))?;
    }

    let mut tier1_opt: Option<Tier1> = None;
    let mut sidecar_validation_ms = 0.0f64;
    if let Some(mpath) = a.manifest.as_deref() {
        ensure_local_path(mpath, "--tokenizer-sidecar")?;
        let manifest_json = load_manifest_json(mpath)?;
        let container_from_manifest =
            manifest_bound_path(&manifest_json, "/container/path", "container.path")?;
        let container_path = match &a.container {
            Some(c) => {
                ensure_local_path(c, "--container")?;
                let c_canon =
                    std::fs::canonicalize(c).unwrap_or_else(|_| std::path::PathBuf::from(c));
                let m_canon = std::fs::canonicalize(&container_from_manifest)
                    .unwrap_or_else(|_| std::path::PathBuf::from(&container_from_manifest));
                ensure!(
                    c_canon == m_canon,
                    "TOKEN_INDEX_IDENTITY_MISMATCH: --container assertion {c} disagrees with Tier-1 manifest container {container_from_manifest}"
                );
                c.clone()
            }
            None => container_from_manifest,
        };
        let reader = Reader::open(&container_path).map_err(anyhow::Error::msg)?;
        ensure!(
            reader.members.iter().any(|m| m.id == M15),
            "--tokenizer-sidecar requires embedded m15 document starts in the container"
        );
        let doc_starts = DocStarts::from_container(&reader);
        let corpus_len = match &a.corpus {
            Some(path) => Some(
                std::fs::metadata(path)
                    .with_context(|| format!("token-view: stat --corpus {path}"))?
                    .len(),
            ),
            None => None,
        };
        let tier1 = Tier1::open(
            mpath,
            &container_path,
            &reader,
            &doc_starts,
            a.docs_map.as_deref().map(std::path::Path::new),
            a.corpus.as_deref(),
            corpus_len,
        )?;
        sidecar_validation_ms = t0.elapsed().as_secs_f64() * 1e3;
        index.validate_sidecar_compat(&tier1)?;
        tier1_opt = Some(tier1);
    } else if let Some(c) = &a.container {
        ensure_local_path(c, "--container")?;
        let bound_container = index
            .manifest()
            .get("direct_binding")
            .and_then(|d| d.get("container"))
            .and_then(|c| c.get("path"))
            .and_then(Value::as_str);
        match bound_container {
            Some(p) => {
                let c_canon =
                    std::fs::canonicalize(c).unwrap_or_else(|_| std::path::PathBuf::from(c));
                let p_canon =
                    std::fs::canonicalize(p).unwrap_or_else(|_| std::path::PathBuf::from(p));
                ensure!(
                    c_canon == p_canon,
                    "TOKEN_INDEX_IDENTITY_MISMATCH: --container assertion {c} disagrees with direct binding container {p}"
                );
            }
            None => bail!(
                "TOKEN_INDEX_IDENTITY_MISMATCH: --container assertion {c} supplied but the direct index binds no container"
            ),
        }
    }

    let tier1_manifest_str = tier1_opt
        .as_ref()
        .map(|t| t.manifest_sha256().to_string())
        .unwrap_or_else(|| "none".to_string());
    let tokenizer_str = tier1_opt
        .as_ref()
        .map(|t| t.tokenizer_sha256().to_string())
        .unwrap_or_else(|| {
            index
                .manifest()
                .get("header_identity")
                .and_then(|h| h.get("tokenizer_sha256"))
                .and_then(Value::as_str)
                .unwrap_or("unknown")
                .to_string()
        });

    let mut span_source: Option<SpanSource> = if a.op == "query" {
        if let Some(tier1) = tier1_opt.take() {
            Some(SpanSource::Tier1(tier1))
        } else if index.is_direct_binding() {
            Some(SpanSource::Direct(DirectSpanMapper::open(
                &index,
                a.corpus.as_deref(),
                a.docs_map.as_deref(),
            )?))
        } else {
            bail!("TOKEN_INDEX_SPAN_SOURCE_REQUIRED: --op query needs --tokenizer-sidecar MANIFEST or a direct-bound XSTK3 index");
        }
    } else {
        drop(tier1_opt.take());
        None
    };
    let span_source_label = span_source
        .as_ref()
        .map(SpanSource::label)
        .unwrap_or("none");

    if a.threads > 1 {
        let _ = rayon::ThreadPoolBuilder::new()
            .num_threads(a.threads)
            .build_global();
    }
    let startup_ms = t0.elapsed().as_secs_f64() * 1e3;
    eprintln!(
        "TOKEN_VIEW_OPEN source=token_index token_index={} format=xstk3 header_version={} \
         header_bytes={} logical_index_sha256={} docs={} tokens={} symbols={} \
         virtual_end_count={} stored_separator_count=0 stored_terminator_count=0 \
         boundary_policy={} internal_end_code={} internal_symbol_bias={} internal_sigma={} \
         internal_content_max={} word_bits={} execution_range_count={} \
         tier1_manifest_sha256={} tokenizer_sha256={} \
         vocab_size={} sidecar_validation_ms={sidecar_validation_ms:.1} \
         index_open_validation_ms={index_open_validation_ms:.1} startup_ms={startup_ms:.1} \
         direct_binding={} span_source={span_source_label}",
        token_index_path,
        index.header().format_version,
        index.header().header_bytes,
        crate::xstk3::bytes32_to_hex(&index.header().identity.logical_index_sha256),
        index.header().doc_count,
        index.header().token_count,
        index.header().symbol_count,
        index.header().virtual_end_count,
        BOUNDARY_POLICY,
        INTERNAL_END_CODE,
        INTERNAL_SYMBOL_BIAS,
        INTERNAL_SIGMA,
        INTERNAL_CONTENT_MAX,
        WORD_BITS,
        index.header().execution_range_count,
        tier1_manifest_str,
        tokenizer_str,
        vocab_size,
        index.is_direct_binding(),
    );
    let collect_limit = if a.op == "query" { a.limit } else { None };
    let mut results: Vec<Option<TokenStats>> = (0..patterns.len()).map(|_| None).collect();
    let mut cold_us: Vec<u64> = vec![0; patterns.len()];
    let mut warm_sum: Vec<u64> = vec![0; patterns.len()];
    let mut warm_cnt: Vec<u64> = vec![0; patterns.len()];
    for pass in 0..a.repeat {
        for (pid, pattern) in patterns.iter().enumerate() {
            let stats = query_token_pattern_index(
                &index,
                span_source.as_mut(),
                pattern,
                &a.op,
                a.exact_budget,
                collect_limit,
                a.threads,
            )
            .with_context(|| format!("token-view: pattern_id {pid}"))?;
            if pass == 0 {
                cold_us[pid] = stats.query_us;
            } else {
                warm_sum[pid] += stats.query_us;
                warm_cnt[pid] += 1;
                if let Some(first) = &results[pid] {
                    ensure!(
                        first.status == stats.status
                            && first.raw_support == stats.raw_support
                            && first.content_support == stats.content_support
                            && first.sep_count == stats.sep_count
                            && first.histogram == stats.histogram
                            && (a.op != "query"
                                || (first.occurrences == stats.occurrences
                                    && first.rows_located == stats.rows_located
                                    && first.truncated == stats.truncated)),
                        "token-view: non-deterministic answer for pattern_id {pid} on repeat pass {pass}"
                    );
                }
            }
            results[pid] = Some(stats);
        }
    }
    let stdout = std::io::stdout();
    let mut out = std::io::BufWriter::new(stdout.lock());
    for (pid, stats) in results.iter().enumerate() {
        let stats = stats.as_ref().expect("computed for every pattern");
        let warm = if warm_cnt[pid] > 0 {
            warm_sum[pid] / warm_cnt[pid]
        } else {
            cold_us[pid]
        };
        emit_record(
            &mut out,
            pid,
            &patterns[pid],
            &a.op,
            stats,
            cold_us[pid],
            warm,
            a.top_k,
        )?;
        if let Some(info) = &stats.index_info {
            eprintln!(
                "TOKEN_VIEW_INDEX_QUERY pattern_id={pid} op={} global_index_queries=1 \
                 global_interval_rows={} global_interval={}:{} distinct_symbols={} \
                 wavelet_rank_steps={} sa_samples_used={} token_lf_steps={} \
                 max_token_lf_steps={} document_table_touches={} rows_located={} support={} \
                 sidecar_rank_calls={} sidecar_token_reads={} query_us_cold={} query_us_warm={warm} \
                 range_dir_consulted=false span_source={span_source_label}",
                a.op,
                info.global_interval_rows,
                info.global_lo,
                info.global_hi,
                info.distinct_symbols,
                info.wavelet_rank_steps,
                info.sa_samples_used,
                info.token_lf_steps,
                info.max_token_lf_steps,
                info.document_table_touches,
                stats.rows_located,
                stats.raw_support,
                stats.sidecar_rank_calls,
                stats.sidecar_token_reads,
                cold_us[pid],
            );
        }
    }
    out.flush()?;
    let total_query_ms: f64 = cold_us.iter().map(|&u| u as f64 / 1000.0).sum();
    let global_interval_rows_sum: u64 = results
        .iter()
        .filter_map(|s| s.as_ref())
        .filter_map(|s| s.index_info.as_ref().map(|i| i.global_interval_rows))
        .sum();
    let rank_steps_sum: u64 = results
        .iter()
        .filter_map(|s| s.as_ref())
        .filter_map(|s| s.index_info.as_ref().map(|i| i.wavelet_rank_steps))
        .sum();
    let token_lf_sum: u64 = results
        .iter()
        .filter_map(|s| s.as_ref())
        .filter_map(|s| s.index_info.as_ref().map(|i| i.token_lf_steps))
        .sum();
    let hist_symbols_sum: u64 = results
        .iter()
        .filter_map(|s| s.as_ref())
        .filter_map(|s| s.index_info.as_ref().map(|i| i.distinct_symbols as u64))
        .sum();
    let rows_located_sum: u64 = results
        .iter()
        .filter_map(|s| s.as_ref())
        .map(|s| s.rows_located)
        .sum();
    let sidecar_rank_sum: u64 = results
        .iter()
        .filter_map(|s| s.as_ref())
        .map(|s| s.sidecar_rank_calls)
        .sum();
    let sidecar_reads_sum: u64 = results
        .iter()
        .filter_map(|s| s.as_ref())
        .map(|s| s.sidecar_token_reads)
        .sum();
    let (direct_docs, direct_tokens) = span_source
        .as_ref()
        .map(|s| s.direct_stats())
        .unwrap_or((0, 0));
    eprintln!(
        "TOKEN_VIEW_STATS source=token_index patterns={} repeat={} query_total_ms={total_query_ms:.2} \
         global_index_queries_sum={} global_interval_rows_sum={global_interval_rows_sum} \
         wavelet_rank_steps_sum={rank_steps_sum} \
         token_lf_steps_sum={token_lf_sum} histogram_symbols_sum={hist_symbols_sum} \
         rows_located_sum={rows_located_sum} sidecar_rank_calls_sum={sidecar_rank_sum} \
         sidecar_token_reads_sum={sidecar_reads_sum} index_open_validation_ms={index_open_validation_ms:.1} \
         rss_start_kb={rss_start_kb} max_rss_kb={} rss_end_kb={} open_fds={} span_source={span_source_label} \
         direct_docs_tokenized={direct_docs} direct_tokens_read={direct_tokens}",
        patterns.len(),
        a.repeat,
        patterns.len(),
        proc_status_kb("VmHWM:"),
        proc_status_kb("VmRSS:"),
        open_fd_count()
    );
    Ok(())
}

pub(crate) fn command(args: &[String]) -> Result<()> {
    let t0 = Instant::now();
    let rss_start_kb = proc_status_kb("VmRSS:");
    let a = match parse_args(args)? {
        Some(a) => a,
        None => return Ok(()),
    };
    let patterns = load_patterns(&a.patterns, &a.patterns_format)?;
    // Fail fast on invalid token IDs (content ids are 0..CONTRACT_VOCAB_SIZE-1;
    // SEP/TERM are virtual) before reading the sidecar/container. The same
    // validation runs again against the manifest-declared vocab_size after
    // `Tier1::open`.
    for (pid, pattern) in patterns.iter().enumerate() {
        validate_pattern(pattern, CONTRACT_VOCAB_SIZE)
            .with_context(|| format!("token-view: pattern_id {pid}"))?;
    }
    if let Some(token_index_path) = a.token_index.clone() {
        return command_token_index(&a, &token_index_path, &patterns, rss_start_kb);
    }
    let container = a.container.clone().expect("source selector validated");
    let reader = Reader::open(&container).map_err(anyhow::Error::msg)?;
    ensure!(
        reader.members.iter().any(|m| m.id == M15),
        "--tokenizer-sidecar requires embedded m15 document starts in the container"
    );
    let members: Vec<String> = reader.members.iter().map(|m| format!("m{}", m.id)).collect();
    let (reader_n, reader_r, reader_version) = (reader.n, reader.r, reader.version);
    let doc_starts = DocStarts::from_container(&reader);
    let corpus_len = match &a.corpus {
        Some(path) => Some(
            std::fs::metadata(path)
                .with_context(|| format!("token-view: stat --corpus {path}"))?
                .len(),
        ),
        None => None,
    };
    let manifest_path = a.manifest.as_deref().expect("byte path requires manifest");
    let tier1 = Tier1::open(
        manifest_path,
        &container,
        &reader,
        &doc_starts,
        a.docs_map.as_deref().map(std::path::Path::new),
        a.corpus.as_deref(),
        corpus_len,
    )?;
    let validation_ms = t0.elapsed().as_secs_f64() * 1e3;

    let t_vocab = Instant::now();
    let vocab = TokenizerVocab::load(
        tier1.tokenizer_path(),
        tier1.tokenizer_sha256(),
        tier1.vocab_size(),
    )?;
    ensure!(
        vocab.len() as u64 == tier1.vocab_size(),
        "token-view: tokenizer vocab size {} != manifest vocab_size {}",
        vocab.len(),
        tier1.vocab_size()
    );
    let vocab_load_ms = t_vocab.elapsed().as_secs_f64() * 1e3;

    for (pid, pattern) in patterns.iter().enumerate() {
        validate_pattern(pattern, tier1.vocab_size())
            .with_context(|| format!("token-view: pattern_id {pid}"))?;
    }

    if a.threads > 1 {
        let _ = rayon::ThreadPoolBuilder::new()
            .num_threads(a.threads)
            .build_global();
    }
    let t_index = Instant::now();
    let index = Index::open(reader, a.threads).map_err(anyhow::Error::msg)?;
    let index_build_ms = t_index.elapsed().as_secs_f64() * 1e3;
    let startup_ms = t0.elapsed().as_secs_f64() * 1e3;

    eprintln!(
        "TOKEN_VIEW_OPEN container={} format=sxi2-v10 version={reader_version} n={reader_n} \
         runs={reader_r} members={} tier1_manifest_sha256={} tokenizer_sha256={} vocab_size={} \
         sidecar_validation_ms={validation_ms:.1} vocab_load_ms={vocab_load_ms:.1} \
         index_build_ms={index_build_ms:.1} startup_ms={startup_ms:.1}",
        container,
        members.join(","),
        tier1.manifest_sha256(),
        tier1.tokenizer_sha256(),
        tier1.vocab_size()
    );

    let collect_limit = if a.op == "query" { a.limit } else { None };
    let mut results: Vec<Option<TokenStats>> = (0..patterns.len()).map(|_| None).collect();
    let mut cold_us: Vec<u64> = vec![0; patterns.len()];
    let mut warm_sum: Vec<u64> = vec![0; patterns.len()];
    let mut warm_cnt: Vec<u64> = vec![0; patterns.len()];
    for pass in 0..a.repeat {
        for (pid, pattern) in patterns.iter().enumerate() {
            let stats = query_token_pattern(
                &index,
                &doc_starts,
                &tier1,
                &vocab,
                pattern,
                a.exact_budget,
                collect_limit,
                a.threads,
            )
            .with_context(|| format!("token-view: pattern_id {pid}"))?;
            if pass == 0 {
                cold_us[pid] = stats.query_us;
            } else {
                warm_sum[pid] += stats.query_us;
                warm_cnt[pid] += 1;
                if let Some(first) = &results[pid] {
                    ensure!(
                        first.status == stats.status
                            && first.raw_support == stats.raw_support
                            && first.content_support == stats.content_support
                            && first.sep_count == stats.sep_count
                            && first.histogram == stats.histogram,
                        "token-view: non-deterministic answer for pattern_id {pid} on repeat pass {pass}"
                    );
                }
            }
            results[pid] = Some(stats);
        }
    }

    let stdout = std::io::stdout();
    let mut out = std::io::BufWriter::new(stdout.lock());
    for (pid, stats) in results.iter().enumerate() {
        let stats = stats.as_ref().expect("computed for every pattern");
        let warm = if warm_cnt[pid] > 0 {
            warm_sum[pid] / warm_cnt[pid]
        } else {
            cold_us[pid]
        };
        emit_record(
            &mut out,
            pid,
            &patterns[pid],
            &a.op,
            stats,
            cold_us[pid],
            warm,
            a.top_k,
        )?;
    }
    out.flush()?;

    let total_query_ms: f64 = cold_us.iter().map(|&u| u as f64 / 1000.0).sum();
    eprintln!(
        "TOKEN_VIEW_STATS patterns={} repeat={} query_total_ms={total_query_ms:.2} \
         rss_start_kb={rss_start_kb} max_rss_kb={} rss_end_kb={} open_fds={}",
        patterns.len(),
        a.repeat,
        proc_status_kb("VmHWM:"),
        proc_status_kb("VmRSS:"),
        open_fd_count()
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn gpt2_byte_decoder_has_256_entries_and_known_pairs() {
        let dec = gpt2_byte_decoder();
        assert_eq!(dec.len(), 256);
        assert_eq!(dec.get(&'!'), Some(&33));
        assert_eq!(dec.get(&'A'), Some(&65));
        assert_eq!(dec.get(&'Ġ'), Some(&32));
        assert_eq!(dec.get(&'Ċ'), Some(&10));
        assert_eq!(dec.get(&'ĉ'), Some(&9));
    }

    #[test]
    fn decode_spelling_maps_byte_level_unicode() {
        let dec = gpt2_byte_decoder();
        assert_eq!(decode_spelling("ĠA", &dec).unwrap(), b" A");
        assert_eq!(decode_spelling("!", &dec).unwrap(), b"!");
        assert!(decode_spelling("☃", &dec).is_err());
    }

    #[test]
    fn status_rule_matches_contract() {
        assert_eq!(status_for(0, 0), "OFF_CORPUS");
        assert_eq!(status_for(1, 1), "FORCED");
        assert_eq!(status_for(5, 1), "FORCED");
        assert_eq!(status_for(5, 2), "FORK");
    }

    #[test]
    fn load_patterns_lines_and_jsonl() {
        let dir = tempfile::tempdir().unwrap();
        let p = dir.path().join("pat.txt");
        std::fs::write(&p, "# comment\n\n220 3113,22627\n12,8201\n").unwrap();
        let got = load_patterns(p.to_str().unwrap(), "lines").unwrap();
        assert_eq!(got, vec![vec![220, 3113, 22627], vec![12, 8201]]);

        let j = dir.path().join("pat.jsonl");
        std::fs::write(&j, "[1,2,3]\n{\"pattern\":[4,5]}\n").unwrap();
        let got = load_patterns(j.to_str().unwrap(), "jsonl").unwrap();
        assert_eq!(got, vec![vec![1, 2, 3], vec![4, 5]]);

        let bad = dir.path().join("bad.txt");
        std::fs::write(&bad, "1 x 3\n").unwrap();
        assert!(load_patterns(bad.to_str().unwrap(), "lines").is_err());
    }

    #[test]
    fn validate_pattern_rejects_invalid_tokens() {
        let vs = 100_278u64;
        assert!(validate_pattern(&[220], vs).is_ok());
        assert!(validate_pattern(&[], vs).is_err());
        assert!(validate_pattern(&[SEP_TOKEN], vs).is_err());
        assert!(validate_pattern(&[TERM_TOKEN], vs).is_err());
        assert!(validate_pattern(&[100_278], vs).is_err());
    }

    fn doc_tok(ids: &[u32]) -> TokenizedDocument {
        TokenizedDocument {
            ids: ids.to_vec(),
            byte_spans: ids
                .iter()
                .map(|_| crate::token_tokenizer::TokenByteSpan { start: 0, end: 1 })
                .collect(),
        }
    }

    #[test]
    fn span_doc_cache_is_bounded_lru_and_never_stores_oversized_docs() {
        let mut cache = SpanDocCache::new(10);
        assert!(cache.get(1).is_none());
        cache.insert(1, Arc::new(doc_tok(&[1; 4])));
        cache.insert(2, Arc::new(doc_tok(&[1; 4])));
        cache.insert(3, Arc::new(doc_tok(&[1; 4])));
        assert_eq!(cache.entries.len(), 2);
        assert_eq!(cache.total_tokens, 8);
        assert!(cache.get(1).is_none());
        // Touch 2 so 3 becomes the least-recently used entry.
        assert!(cache.get(2).is_some());
        cache.insert(4, Arc::new(doc_tok(&[1; 4])));
        assert!(cache.get(3).is_none());
        assert!(cache.get(2).is_some());
        assert!(cache.get(4).is_some());
        assert_eq!(cache.total_tokens, 8);
        // A document larger than the whole cache budget is never retained.
        cache.insert(5, Arc::new(doc_tok(&[1; 11])));
        assert!(!cache.entries.contains_key(&5));
        assert_eq!(cache.total_tokens, 8);
        assert!(cache.total_tokens <= cache.max_tokens);
    }

    #[test]
    fn map_occurrence_in_doc_maps_exact_span_and_refuses_mismatch() {
        let pattern = [8u32];
        let mut tok = TokenizedDocument {
            ids: vec![7, 8, 9],
            byte_spans: vec![
                crate::token_tokenizer::TokenByteSpan { start: 0, end: 2 },
                crate::token_tokenizer::TokenByteSpan { start: 2, end: 5 },
                crate::token_tokenizer::TokenByteSpan { start: 5, end: 6 },
            ],
        };
        let row = Xstk3DocRow {
            token_first_global: 100,
            token_count: 3,
            empty: false,
            content_start: 0,
            content_end: 0,
            sep_pos: 0,
        };
        let occ = Xstk3Occurrence {
            row: 0,
            doc_id: 0,
            token_index_local: 1,
            token_global_index: 101,
            next_symbol: 9,
            end_is_doc_end: false,
        };
        let span = DirectSpanMapper::map_occurrence_in_doc(&pattern, &occ, &tok, &row, 1000, 1006)
            .unwrap();
        assert_eq!(span, (1002, 1005));

        let pattern_doc_end = [9u32];
        let occ_doc_end = Xstk3Occurrence {
            token_index_local: 2,
            token_global_index: 102,
            next_symbol: SEP_TOKEN,
            end_is_doc_end: true,
            ..occ.clone()
        };
        let span_end =
            DirectSpanMapper::map_occurrence_in_doc(&pattern_doc_end, &occ_doc_end, &tok, &row, 1000, 1006)
                .unwrap();
        assert_eq!(span_end, (1005, 1006));

        let bad_next = Xstk3Occurrence {
            next_symbol: 7,
            ..occ.clone()
        };
        let e = DirectSpanMapper::map_occurrence_in_doc(&pattern, &bad_next, &tok, &row, 1000, 1006)
            .unwrap_err()
            .to_string();
        assert!(e.contains("next symbol disagrees with direct tokenization"), "{e}");

        tok.ids[1] = 42;
        let e = DirectSpanMapper::map_occurrence_in_doc(&pattern, &occ, &tok, &row, 1000, 1006)
            .unwrap_err()
            .to_string();
        assert!(e.contains("direct tokenizer ids at global 101 disagree with pattern"), "{e}");
    }

    #[test]
    fn map_occurrence_in_doc_confines_spans_to_prefix_extent() {
        let tok = TokenizedDocument {
            ids: vec![7, 8, 9],
            byte_spans: vec![
                crate::token_tokenizer::TokenByteSpan { start: 0, end: 2 },
                crate::token_tokenizer::TokenByteSpan { start: 2, end: 5 },
                crate::token_tokenizer::TokenByteSpan { start: 5, end: 6 },
            ],
        };
        let row = Xstk3DocRow {
            token_first_global: 100,
            token_count: 3,
            empty: false,
            content_start: 0,
            content_end: 0,
            sep_pos: 0,
        };
        let base = Xstk3Occurrence {
            row: 0,
            doc_id: 0,
            token_index_local: 0,
            token_global_index: 100,
            next_symbol: 8,
            end_is_doc_end: false,
        };
        // The prefix map truncates this document's content_end at N=1003:
        // the first token's span ends at 1002 and is inside, the second token's
        // span ends at 1005 and is refused past the prefix extent.
        let ok = DirectSpanMapper::map_occurrence_in_doc(&[7u32], &base, &tok, &row, 1000, 1003)
            .unwrap();
        assert_eq!(ok, (1000, 1002));
        let occ8 = Xstk3Occurrence {
            token_index_local: 1,
            token_global_index: 101,
            next_symbol: 9,
            ..base.clone()
        };
        let e = DirectSpanMapper::map_occurrence_in_doc(&[8u32], &occ8, &tok, &row, 1000, 1003)
            .unwrap_err()
            .to_string();
        assert!(e.contains("outside doc content_end 1003"), "{e}");
        // A doc-end occurrence on the prefix-truncated final document is
        // refused because its byte span crosses N=1003.
        let occ_end = Xstk3Occurrence {
            token_index_local: 2,
            token_global_index: 102,
            next_symbol: SEP_TOKEN,
            end_is_doc_end: true,
            ..base
        };
        let e = DirectSpanMapper::map_occurrence_in_doc(&[9u32], &occ_end, &tok, &row, 1000, 1003)
            .unwrap_err()
            .to_string();
        assert!(e.contains("outside doc content_end 1003"), "{e}");
    }

    #[test]
    fn branch_entries_tie_order_and_other_accounting() {
        let mut h = BTreeMap::new();
        h.insert(10u32, 2u64);
        h.insert(20u32, 5u64);
        h.insert(SEP_TOKEN, 1u64);
        let (emitted, other, truncated) = branch_entries(&h, Some(2));
        assert_eq!(emitted, vec![(20, 5), (10, 2)]);
        assert_eq!(other, 1);
        assert!(truncated);
        let (all, other, truncated) = branch_entries(&h, None);
        assert_eq!(all.len(), 3);
        assert_eq!(other, 0);
        assert!(!truncated);
    }
}
