//! Tier-1 tokenizer sidecar binding and sample-rows join.
//!
//! The sidecar manifest is bound fail-closed at startup: manifest schema and
//! canonical files-receipts checksum, the exact container/m15/seps/meta/docs/
//! tokenizer identity, the document policy, the boundary bitvector, and the
//! 17-bit token-ID stream. Boundary bits and token IDs are queried through
//! read-only mmaps; the token-ID stream is never loaded into the heap.
//!
//! This module only implements the read-only sample-rows join. It does not
//! build sidecars and does not change the byte container.

use crate::docstarts::{DocStarts, M15};
use crate::qlite::Reader;
use crate::sxi;
use anyhow::{anyhow, bail, ensure, Context, Result};
use memmap2::Mmap;
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::fs::File;
use std::io::{Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};

const SCHEMA: &str = "tokenizer-sidecar-tier1-manifest-v1";
const A3_POLICY: &str = "xsep_v1_flags1_last_partial_tail";
const A10_POLICY: &str = "xpm1_pile_seps_meta_v1";
const TOKEN_WIDTH_BITS: u32 = 17;
const VOCAB_SIZE: u64 = 100_278;
/// Rank checkpoints are one u64 every 512 bytes (~20 MB for a 10 GB corpus).
const RANK_BLOCK_BYTES: usize = 512;
const HASH_CHUNK: usize = 1 << 20;

pub const SENTINEL_U32: u32 = u32::MAX;
pub const SENTINEL_U64: u64 = u64::MAX;

#[allow(dead_code)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Tier1Status {
    Boundary,
    Interior,
    Framing,
    EmptyDoc,
    DocEnd,
    OutOfRange,
    CrossDoc,
}

impl Tier1Status {
    pub fn code(self) -> u32 {
        match self {
            Self::Boundary => 0,
            Self::Interior => 1,
            Self::Framing => 2,
            Self::EmptyDoc => 3,
            Self::DocEnd => 4,
            Self::OutOfRange => 5,
            Self::CrossDoc => 6,
        }
    }

    pub fn name(self) -> &'static str {
        match self {
            Self::Boundary => "BOUNDARY",
            Self::Interior => "INTERIOR",
            Self::Framing => "FRAMING",
            Self::EmptyDoc => "EMPTY_DOC",
            Self::DocEnd => "DOC_END",
            Self::OutOfRange => "OUT_OF_RANGE",
            Self::CrossDoc => "CROSS_DOC",
        }
    }
}

#[derive(Clone, Copy, Debug)]
pub struct SampleJoin {
    pub status: Tier1Status,
    pub token_id: u32,
    pub token_index_local: u64,
    pub token_global_index: u64,
    pub doc_token_count: u64,
}

impl SampleJoin {
    fn sentinel(status: Tier1Status) -> Self {
        Self {
            status,
            token_id: SENTINEL_U32,
            token_index_local: SENTINEL_U64,
            token_global_index: SENTINEL_U64,
            doc_token_count: SENTINEL_U64,
        }
    }
}

/// Per-document metadata the token-space view needs from the bounded sidecar.
#[derive(Clone, Copy, Debug)]
pub(crate) struct DocInfo {
    pub content_start: u64,
    pub content_end: u64,
    pub token_first: u64,
    pub token_count: u32,
}

pub struct Tier1 {
    manifest_sha256: String,
    tokenizer_path: String,
    tokenizer_sha256: String,
    tokenizer_vocab_sha256: Option<String>,
    tokenizer_implementation: Option<String>,
    tokenizer_implementation_version: Option<String>,
    tokenizer_model_size: Option<String>,
    policy_name: String,
    container_sha256: String,
    raw_sha256: String,
    m15_sha256: String,
    seps_sha256: String,
    meta_sha256: Option<String>,
    token_id_stream_sha256: String,
    docs_sha256: String,
    token_counts_sha256: String,
    n_docs: u64,
    text_len: u64,
    content_start: Vec<u64>,
    content_end: Vec<u64>,
    has_framing: Vec<u8>,
    token_first: Vec<u64>,
    token_counts: Vec<u32>,
    total_tokens: u64,
    vocab_size: u64,
    bits: Mmap,
    rank_checkpoints: Vec<u64>,
    ids: Option<Mmap>,
}

impl Tier1 {
    pub fn manifest_sha256(&self) -> &str {
        &self.manifest_sha256
    }

    #[allow(dead_code)]
    pub fn text_len(&self) -> u64 {
        self.text_len
    }

    #[allow(dead_code)]
    pub fn n_docs(&self) -> u64 {
        self.n_docs
    }

    pub(crate) fn tokenizer_path(&self) -> &str {
        &self.tokenizer_path
    }

    pub(crate) fn tokenizer_sha256(&self) -> &str {
        &self.tokenizer_sha256
    }

    pub(crate) fn tokenizer_vocab_sha256(&self) -> Option<&str> {
        self.tokenizer_vocab_sha256.as_deref()
    }

    pub(crate) fn tokenizer_implementation(&self) -> Option<&str> {
        self.tokenizer_implementation.as_deref()
    }

    pub(crate) fn tokenizer_implementation_version(&self) -> Option<&str> {
        self.tokenizer_implementation_version.as_deref()
    }

    pub(crate) fn tokenizer_model_size(&self) -> Option<&str> {
        self.tokenizer_model_size.as_deref()
    }

    pub(crate) fn policy_name(&self) -> &str {
        &self.policy_name
    }

    pub(crate) fn container_sha256(&self) -> &str {
        &self.container_sha256
    }

    pub(crate) fn raw_sha256(&self) -> &str {
        &self.raw_sha256
    }

    pub(crate) fn m15_sha256(&self) -> &str {
        &self.m15_sha256
    }

    pub(crate) fn seps_sha256(&self) -> &str {
        &self.seps_sha256
    }

    pub(crate) fn meta_sha256(&self) -> Option<&str> {
        self.meta_sha256.as_deref()
    }

    pub(crate) fn token_id_stream_sha256(&self) -> &str {
        &self.token_id_stream_sha256
    }

    pub(crate) fn docs_sha256(&self) -> &str {
        &self.docs_sha256
    }

    pub(crate) fn token_counts_sha256(&self) -> &str {
        &self.token_counts_sha256
    }

    pub(crate) fn total_tokens(&self) -> u64 {
        self.total_tokens
    }

    pub(crate) fn vocab_size(&self) -> u64 {
        self.vocab_size
    }

    pub(crate) fn doc_info(&self, doc_id: u64) -> Result<DocInfo> {
        ensure!(doc_id < self.n_docs, "tier1: doc id {doc_id} out of range");
        let i = doc_id as usize;
        Ok(DocInfo {
            content_start: self.content_start[i],
            content_end: self.content_end[i],
            token_first: self.token_first[i],
            token_count: self.token_counts[i],
        })
    }

    pub(crate) fn token_ids_at_global(&self, start: u64, count: usize) -> Result<Vec<u32>> {
        let mut out = Vec::with_capacity(count);
        for i in 0..count as u64 {
            let g = start
                .checked_add(i)
                .ok_or_else(|| anyhow!("tier1: token index overflow"))?;
            out.push(self.token_id_at(g)?);
        }
        Ok(out)
    }

    /// Sample-rows join domain: `pos` is a global raw byte offset and `docid`
    /// is the m15 ordinal (absent for the virtual END row). `pos >= text_len`
    /// is OUT_OF_RANGE, never DOC_END.
    pub fn sample_row_join(&self, pos: u64, docid: Option<u64>) -> Result<SampleJoin> {
        let status = if pos >= self.text_len {
            Tier1Status::OutOfRange
        } else {
            match docid {
                None => Tier1Status::OutOfRange,
                Some(d) => self.lookup_byte(d, pos)?,
            }
        };
        if status != Tier1Status::Boundary {
            return Ok(SampleJoin::sentinel(status));
        }
        let d = docid.expect("BOUNDARY requires a docid");
        let i = usize::try_from(d).map_err(|_| anyhow!("tier1: doc id {d} out of range"))?;
        ensure!(i < self.content_start.len(), "tier1: doc id {d} out of range");
        let count = u64::from(self.token_counts[i]);
        let first = self.token_first[i];
        let global = self.rank1(pos)?;
        ensure!(
            global >= first,
            "tier1: join rank1({pos})={global} < doc_token_first {first} for doc {d}"
        );
        let local = global - first;
        ensure!(
            local < count,
            "tier1: join local token index {local} out of doc_token_count {count} for doc {d}"
        );
        ensure!(
            global < self.total_tokens,
            "tier1: join global token index {global} out of total_tokens {}",
            self.total_tokens
        );
        let token_id = self.token_id_at(global)?;
        Ok(SampleJoin {
            status,
            token_id,
            token_index_local: local,
            token_global_index: global,
            doc_token_count: count,
        })
    }

    /// Document-scoped raw-byte lookup (generic contract; `pos >= text_len` is
    /// OUT_OF_RANGE and EMPTY_DOC/FRAMING follow the policy).
    pub fn lookup_byte(&self, doc_id: u64, pos: u64) -> Result<Tier1Status> {
        if doc_id >= self.n_docs {
            return Ok(Tier1Status::OutOfRange);
        }
        let i = doc_id as usize;
        let start = self.content_start[i];
        let end = self.content_end[i];
        let framing = self.has_framing[i] != 0;
        if framing && pos == end {
            return Ok(Tier1Status::Framing);
        }
        if start == end {
            return Ok(if pos == start {
                Tier1Status::EmptyDoc
            } else {
                Tier1Status::OutOfRange
            });
        }
        if pos == end {
            return Ok(if framing {
                Tier1Status::Framing
            } else {
                Tier1Status::DocEnd
            });
        }
        if pos < start || pos >= end {
            return Ok(Tier1Status::OutOfRange);
        }
        Ok(if self.bit_at(pos)? {
            Tier1Status::Boundary
        } else {
            Tier1Status::Interior
        })
    }

    /// Document-scoped content-boundary lookup (virtual content_end coordinate).
    #[allow(dead_code)]
    pub fn lookup_boundary(&self, doc_id: u64, pos: u64) -> Result<Tier1Status> {
        if doc_id >= self.n_docs {
            return Ok(Tier1Status::OutOfRange);
        }
        let i = doc_id as usize;
        let start = self.content_start[i];
        let end = self.content_end[i];
        if start == end {
            return Ok(if pos == start {
                Tier1Status::EmptyDoc
            } else {
                Tier1Status::OutOfRange
            });
        }
        if pos == end {
            return Ok(Tier1Status::DocEnd);
        }
        if pos < start || pos > end {
            return Ok(Tier1Status::OutOfRange);
        }
        Ok(if self.bit_at(pos)? {
            Tier1Status::Boundary
        } else {
            Tier1Status::Interior
        })
    }

    pub(crate) fn bit_at(&self, pos: u64) -> Result<bool> {
        ensure!(
            pos < self.text_len,
            "tier1: boundary bit position {pos} at/past text_len {}",
            self.text_len
        );
        let byte = (pos >> 3) as usize;
        ensure!(byte < self.bits.len(), "tier1: boundary bit position out of range");
        Ok((self.bits[byte] >> (pos & 7)) & 1 == 1)
    }

    pub(crate) fn rank1(&self, pos: u64) -> Result<u64> {
        ensure!(
            pos <= self.text_len,
            "tier1: rank position {pos} past text_len {}",
            self.text_len
        );
        let byte = (pos >> 3) as usize;
        ensure!(byte <= self.bits.len(), "tier1: rank position out of range");
        let block = byte / RANK_BLOCK_BYTES;
        ensure!(
            block < self.rank_checkpoints.len(),
            "tier1: rank checkpoint index out of range"
        );
        let mut sum = self.rank_checkpoints[block];
        let mut i = block * RANK_BLOCK_BYTES;
        while i + 8 <= byte {
            let word = u64::from_le_bytes(self.bits[i..i + 8].try_into().unwrap());
            sum += u64::from(word.count_ones());
            i += 8;
        }
        while i < byte {
            sum += u64::from(self.bits[i].count_ones());
            i += 1;
        }
        let rem = (pos & 7) as u32;
        if rem != 0 {
            ensure!(byte < self.bits.len(), "tier1: rank partial byte out of range");
            let mask = (1u8 << rem) - 1;
            sum += u64::from((self.bits[byte] & mask).count_ones());
        }
        Ok(sum)
    }

    pub(crate) fn token_id_at(&self, global_index: u64) -> Result<u32> {
        let value = self.raw_token_id_at(global_index)?;
        ensure!(
            u64::from(value) < self.vocab_size,
            "tier1: token_id {value} >= manifest vocab_size {}",
            self.vocab_size
        );
        Ok(value)
    }

    /// Read the raw 17-bit stored token ID without the vocabulary guard, so a
    /// caller that needs a named refusal (for example a stored SEP/TERM) can
    /// distinguish it from a read error. Never used by the byte-path view.
    pub(crate) fn raw_token_id_at(&self, global_index: u64) -> Result<u32> {
        ensure!(
            global_index < self.total_tokens,
            "tier1: token global index {global_index} out of range (total {})",
            self.total_tokens
        );
        let bit0 = global_index
            .checked_mul(u64::from(TOKEN_WIDTH_BITS))
            .ok_or_else(|| anyhow!("tier1: token index bit offset overflow"))?;
        let bit1 = bit0
            .checked_add(u64::from(TOKEN_WIDTH_BITS))
            .ok_or_else(|| anyhow!("tier1: token index bit offset overflow"))?;
        let byte0 = (bit0 >> 3) as usize;
        let byte1 = ((bit1 + 7) >> 3) as usize;
        let ids = self
            .ids
            .as_ref()
            .ok_or_else(|| anyhow!("tier1: token id stream is empty"))?;
        ensure!(byte1 <= ids.len(), "tier1: token id stream read out of range");
        let mut acc = 0u64;
        for (j, &b) in ids[byte0..byte1].iter().enumerate() {
            acc |= u64::from(b) << (8 * j);
        }
        let value = ((acc >> (bit0 & 7)) & ((1u64 << TOKEN_WIDTH_BITS) - 1)) as u32;
        Ok(value)
    }

    /// Position (0-based bit coordinate) of the `k`-th set bit of the boundary
    /// bitvector. Read-only accessor for token-index byte-span mapping.
    pub(crate) fn select1(&self, k: u64) -> Result<u64> {
        ensure!(
            k < self.total_tokens,
            "tier1: select1 rank {k} out of range (total {})",
            self.total_tokens
        );
        let nblocks = (self.bits.len() + RANK_BLOCK_BYTES - 1) / RANK_BLOCK_BYTES;
        ensure!(
            nblocks > 0 && !self.rank_checkpoints.is_empty(),
            "tier1: select1 on empty boundary bitvector"
        );
        // Largest block whose starting cumulative rank is <= k.
        let avail = nblocks.min(self.rank_checkpoints.len());
        let mut lo = 0usize;
        let mut hi = avail;
        while lo + 1 < hi {
            let mid = lo + (hi - lo) / 2;
            if self.rank_checkpoints[mid] <= k {
                lo = mid;
            } else {
                hi = mid;
            }
        }
        let block = lo;
        let mut remaining = k - self.rank_checkpoints[block];
        let start_byte = block * RANK_BLOCK_BYTES;
        let end_byte = (start_byte + RANK_BLOCK_BYTES).min(self.bits.len());
        let mut i = start_byte;
        while i < end_byte {
            if i + 8 <= end_byte {
                let word = u64::from_le_bytes(self.bits[i..i + 8].try_into().unwrap());
                let cnt = u64::from(word.count_ones());
                if remaining < cnt {
                    // Find the `remaining`-th set bit in this 64-bit word.
                    let mut w = word;
                    for _ in 0..remaining {
                        w &= w - 1;
                    }
                    let bit = w.trailing_zeros() as u64;
                    return Ok(((i as u64) * 8) + bit);
                }
                remaining -= cnt;
                i += 8;
            } else {
                let byte = self.bits[i];
                let cnt = u64::from(byte.count_ones());
                if remaining < cnt {
                    let mut b = byte;
                    for _ in 0..remaining {
                        b &= b - 1;
                    }
                    let bit = b.trailing_zeros() as u64;
                    return Ok(((i as u64) * 8) + bit);
                }
                remaining -= cnt;
                i += 1;
            }
        }
        bail!("tier1: select1 rank {k} not found in boundary bitvector");
    }
}

// --------------------------------------------------------------- manifest IO

fn canonical_json(value: &Value) -> String {
    match value {
        Value::Object(map) => {
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            let mut out = String::from("{");
            for (i, k) in keys.iter().enumerate() {
                if i != 0 {
                    out.push(',');
                }
                out.push_str(&serde_json::to_string(k).expect("json key"));
                out.push(':');
                out.push_str(&canonical_json(&map[*k]));
            }
            out.push('}');
            out
        }
        Value::Array(items) => {
            let mut out = String::from("[");
            for (i, item) in items.iter().enumerate() {
                if i != 0 {
                    out.push(',');
                }
                out.push_str(&canonical_json(item));
            }
            out.push(']');
            out
        }
        _ => serde_json::to_string(value).expect("json value"),
    }
}

fn sha256_hex(bytes: &[u8]) -> String {
    let mut h = Sha256::new();
    h.update(bytes);
    hex(&h.finalize())
}

fn hex(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for &b in bytes {
        out.push(HEX[(b >> 4) as usize] as char);
        out.push(HEX[(b & 15) as usize] as char);
    }
    out
}

fn stream_file_sha(
    path: &str,
    label: &str,
    expected_bytes: Option<u64>,
    mut on_chunk: impl FnMut(&[u8]),
) -> Result<(u64, String)> {
    let mut file = File::open(path).with_context(|| format!("tier1: open {label} {path}"))?;
    let meta = file
        .metadata()
        .with_context(|| format!("tier1: stat {label} {path}"))?;
    ensure!(meta.is_file(), "tier1: {label} {path} is not a regular file");
    if let Some(want) = expected_bytes {
        ensure!(
            meta.len() == want,
            "tier1: {label} {path} has {} bytes, manifest says {want} (missing/truncated/trailing)",
            meta.len()
        );
    }
    let mut h = Sha256::new();
    let mut buf = vec![0u8; HASH_CHUNK];
    let mut total = 0u64;
    loop {
        let n = file
            .read(&mut buf)
            .with_context(|| format!("tier1: read {label} {path}"))?;
        if n == 0 {
            break;
        }
        total = total
            .checked_add(n as u64)
            .ok_or_else(|| anyhow!("tier1: {label} size overflow"))?;
        h.update(&buf[..n]);
        on_chunk(&buf[..n]);
    }
    if let Some(want) = expected_bytes {
        ensure!(total == want, "tier1: {label} {path} changed size while reading");
    }
    Ok((total, hex(&h.finalize())))
}

fn field<'a>(v: &'a Value, key: &str, what: &str) -> Result<&'a Value> {
    v.get(key)
        .ok_or_else(|| anyhow!("tier1 manifest: missing {what}.{key}"))
}

fn as_u64(v: &Value, what: &str) -> Result<u64> {
    v.as_u64()
        .ok_or_else(|| anyhow!("tier1 manifest: {what} must be an unsigned integer"))
}

fn as_u32(v: &Value, what: &str) -> Result<u32> {
    let n = as_u64(v, what)?;
    u32::try_from(n).map_err(|_| anyhow!("tier1 manifest: {what} does not fit u32"))
}

fn as_str(v: &Value, what: &str) -> Result<String> {
    v.as_str()
        .map(str::to_owned)
        .ok_or_else(|| anyhow!("tier1 manifest: {what} must be a string"))
}

fn as_bool(v: &Value, what: &str) -> Result<bool> {
    v.as_bool()
        .ok_or_else(|| anyhow!("tier1 manifest: {what} must be a boolean"))
}

fn u64_field(v: &Value, key: &str, what: &str) -> Result<u64> {
    as_u64(field(v, key, what)?, &format!("{what}.{key}"))
}

fn u32_field(v: &Value, key: &str, what: &str) -> Result<u32> {
    as_u32(field(v, key, what)?, &format!("{what}.{key}"))
}

fn str_field(v: &Value, key: &str, what: &str) -> Result<String> {
    as_str(field(v, key, what)?, &format!("{what}.{key}"))
}

fn bool_field(v: &Value, key: &str, what: &str) -> Result<bool> {
    as_bool(field(v, key, what)?, &format!("{what}.{key}"))
}

fn opt_u64(v: &Value, key: &str, what: &str) -> Result<Option<u64>> {
    match v.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(x) => Ok(Some(as_u64(x, &format!("{what}.{key}"))?)),
    }
}

fn opt_str(v: &Value, key: &str, what: &str) -> Result<Option<String>> {
    match v.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(x) => Ok(Some(as_str(x, &format!("{what}.{key}"))?)),
    }
}

fn opt_bool(v: &Value, key: &str, what: &str) -> Result<Option<bool>> {
    match v.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(x) => Ok(Some(as_bool(x, &format!("{what}.{key}"))?)),
    }
}

fn canonical_path(path: &str, what: &str) -> Result<PathBuf> {
    std::fs::canonicalize(path).with_context(|| format!("tier1: {what} path {path}"))
}

#[derive(Clone)]
struct FileDecl {
    bytes: u64,
    sha256: String,
    name: String,
}

fn stat_file(path: &str, what: &str) -> Result<u64> {
    let meta = std::fs::metadata(path).with_context(|| format!("tier1: stat {what} {path}"))?;
    ensure!(meta.is_file(), "tier1: {what} {path} is not a regular file");
    Ok(meta.len())
}

fn verify_known_file(
    path: &str,
    label: &str,
    expected_bytes: Option<u64>,
    expected_sha: &str,
    verified: &mut HashMap<PathBuf, (u64, String)>,
) -> Result<()> {
    let key = canonical_path(path, label)?;
    if let Some((bytes, sha)) = verified.get(&key) {
        if let Some(want) = expected_bytes {
            ensure!(*bytes == want, "tier1: {label} {path} bytes mismatch");
        }
        ensure!(
            sha == expected_sha,
            "tier1: {label} {path} sha256 mismatch (got {sha}, manifest {expected_sha})"
        );
        return Ok(());
    }
    let (bytes, sha) = stream_file_sha(path, label, expected_bytes, |_| {})?;
    ensure!(
        sha == expected_sha,
        "tier1: {label} {path} sha256 mismatch (got {sha}, manifest {expected_sha})"
    );
    verified.insert(key, (bytes, sha));
    Ok(())
}

fn bind_top_file(
    path: &str,
    label: &str,
    bytes: u64,
    sha: &str,
    declared: &HashMap<PathBuf, FileDecl>,
    verified: &mut HashMap<PathBuf, (u64, String)>,
) -> Result<()> {
    let key = canonical_path(path, label)?;
    if let Some(rec) = declared.get(&key) {
        ensure!(
            rec.bytes == bytes && rec.sha256 == sha,
            "tier1: {label} fields disagree with files receipt '{}'",
            rec.name
        );
    }
    verify_known_file(path, label, Some(bytes), sha, verified)
}

fn mmap_readonly(path: &str, label: &str) -> Result<Mmap> {
    let file = File::open(path).with_context(|| format!("tier1: open {label} {path}"))?;
    // SAFETY: the file is verified and mapped read-only; no writer mutates it.
    unsafe { Mmap::map(&file).with_context(|| format!("tier1: mmap {label} {path}")) }
}

// ----------------------------------------------------------- boundary stats

struct BoundaryStats {
    ones: u64,
    byte_idx: u64,
    block_pos: usize,
    checkpoints: Vec<u64>,
}

impl BoundaryStats {
    fn new() -> Self {
        Self {
            ones: 0,
            byte_idx: 0,
            block_pos: 0,
            checkpoints: vec![0],
        }
    }

    fn update(&mut self, mut chunk: &[u8]) {
        while !chunk.is_empty() {
            let take = (RANK_BLOCK_BYTES - self.block_pos).min(chunk.len());
            let (now, rest) = chunk.split_at(take);
            self.ones += popcount_bytes(now);
            self.byte_idx += take as u64;
            self.block_pos += take;
            chunk = rest;
            if self.block_pos == RANK_BLOCK_BYTES {
                self.checkpoints.push(self.ones);
                self.block_pos = 0;
            }
        }
    }
}

fn popcount_bytes(mut bytes: &[u8]) -> u64 {
    let mut ones = 0u64;
    while bytes.len() >= 8 {
        let word = u64::from_le_bytes(bytes[..8].try_into().unwrap());
        ones += u64::from(word.count_ones());
        bytes = &bytes[8..];
    }
    for &b in bytes {
        ones += u64::from(b.count_ones());
    }
    ones
}

// --------------------------------------------------------------- manifest

struct Seps {
    bytes: u64,
    flags: u32,
    stride: u64,
    doc_count: u64,
    corpus_bytes: u64,
    anchor_count: u64,
    starts: Vec<u64>,
}

fn parse_xsep(path: &str) -> Result<Seps> {
    let raw = std::fs::read(path).with_context(|| format!("tier1: read seps {path}"))?;
    parse_xsep_bytes(&raw).with_context(|| format!("tier1: invalid XSEP seps file {path}"))
}

fn parse_xsep_bytes(b: &[u8]) -> Result<Seps> {
    const HEADER: usize = 48;
    ensure!(b.len() >= HEADER, "XSEP file shorter than 48-byte header");
    ensure!(&b[..4] == b"XSEP", "not an XSEP file");
    let u32_at = |o: usize| u32::from_le_bytes(b[o..o + 4].try_into().unwrap());
    let u64_at = |o: usize| u64::from_le_bytes(b[o..o + 8].try_into().unwrap());
    let version = u32_at(4);
    let flags = u32_at(8);
    let stride = u64::from(u32_at(12));
    let doc_count = u64_at(16);
    let corpus_bytes = u64_at(24);
    let anchor_count = u64_at(32);
    let base = u64_at(40);
    ensure!(version == 1, "XSEP version {version} is not 1");
    ensure!(stride > 0 && stride <= 4096, "XSEP stride {stride} out of range");
    ensure!(doc_count > 0, "XSEP doc_count is 0");
    ensure!(
        anchor_count == doc_count.div_ceil(stride),
        "XSEP anchor_count {anchor_count} != ceil({doc_count}/{stride})"
    );
    let need = (HEADER as u64)
        .checked_add(4u64.checked_mul(doc_count).ok_or_else(|| anyhow!("XSEP size overflow"))?)
        .and_then(|x| x.checked_add(8u64.checked_mul(anchor_count)?))
        .ok_or_else(|| anyhow!("XSEP size overflow"))?;
    ensure!(
        b.len() as u64 == need,
        "XSEP length {} != {need} (truncated or trailing)",
        b.len()
    );
    let deltas_off = HEADER;
    let anchors_off = deltas_off + 4 * doc_count as usize;
    let mut starts = Vec::with_capacity(doc_count as usize);
    let mut start = base;
    for i in 0..doc_count as usize {
        let delta = u64::from(u32_at(deltas_off + 4 * i));
        start = start
            .checked_add(delta)
            .ok_or_else(|| anyhow!("XSEP start overflow at doc {i}"))?;
        if i > 0 {
            ensure!(
                delta > 0,
                "XSEP doc {i} has zero delta (starts not strictly increasing)"
            );
        }
        starts.push(start);
    }
    for j in 0..anchor_count as usize {
        let anchor = u64_at(anchors_off + 8 * j);
        let expected = starts[j * stride as usize];
        ensure!(
            anchor == expected,
            "XSEP anchor {j} says {anchor}, delta stream says {expected}"
        );
    }
    Ok(Seps {
        bytes: b.len() as u64,
        flags,
        stride,
        doc_count,
        corpus_bytes,
        anchor_count,
        starts,
    })
}

struct Xpm1 {
    bytes: u64,
    version: u32,
    doc_count: u64,
    corpus_bytes: u64,
    shard_count: u64,
    name_count: u64,
    row_bytes: u32,
    partial_tail: bool,
    internal_nonzero: u64,
    lengths: Vec<u64>,
}

fn parse_xpm1(path: &str, starts: &[u64]) -> Result<Xpm1> {
    let raw = std::fs::read(path).with_context(|| format!("tier1: read meta.bin {path}"))?;
    parse_xpm1_bytes(&raw, starts).with_context(|| format!("tier1: invalid XPM1 meta file {path}"))
}

fn parse_xpm1_bytes(b: &[u8], starts: &[u64]) -> Result<Xpm1> {
    const HEADER: usize = 68;
    const ROW: usize = 34;
    ensure!(b.len() >= HEADER, "XPM1 file shorter than 68-byte header");
    ensure!(&b[..4] == b"XPM1", "not an XPM1 file");
    let u32_at = |o: usize| u32::from_le_bytes(b[o..o + 4].try_into().unwrap());
    let u64_at = |o: usize| u64::from_le_bytes(b[o..o + 8].try_into().unwrap());
    let version = u32_at(4);
    ensure!(version == 1, "XPM1 version {version} is not 1");
    let doc_count = u64_at(8);
    let corpus_bytes = u64_at(16);
    let shard_count = u64_at(24);
    let name_count = u64_at(32);
    let name_payload = u64_at(40);
    let shard_payload = u64_at(48);
    let row_bytes = u32_at(56);
    let partial_tail = u64_at(60) != 0;
    ensure!(row_bytes as usize == ROW, "XPM1 row_bytes {row_bytes} != 34");
    let rows_off = (HEADER as u64)
        .checked_add(name_payload)
        .and_then(|x| x.checked_add(6u64.checked_mul(name_count)?))
        .and_then(|x| x.checked_add(shard_payload))
        .and_then(|x| x.checked_add(6u64.checked_mul(shard_count)?))
        .ok_or_else(|| anyhow!("XPM1 header offset overflow"))?;
    let expect_len = rows_off
        .checked_add((ROW as u64).checked_mul(doc_count).ok_or_else(|| anyhow!("XPM1 size overflow"))?)
        .ok_or_else(|| anyhow!("XPM1 size overflow"))?;
    ensure!(
        b.len() as u64 == expect_len,
        "XPM1 length {} != {expect_len} (truncated or trailing)",
        b.len()
    );
    ensure!(
        doc_count as usize == starts.len(),
        "XPM1 doc_count {} != seps docs {}",
        doc_count,
        starts.len()
    );
    let mut lengths = Vec::with_capacity(doc_count as usize);
    let mut internal_nonzero = 0u64;
    for i in 0..doc_count as usize {
        let row = rows_off as usize + ROW * i;
        let off = u64_at(row);
        let len = u64_at(row + 8);
        let internal = u32_at(row + 30);
        ensure!(
            off == starts[i],
            "XPM1 row {i} offset {off} != XSEP start {}",
            starts[i]
        );
        if internal != 0 {
            internal_nonzero += 1;
        }
        lengths.push(len);
    }
    Ok(Xpm1 {
        bytes: b.len() as u64,
        version,
        doc_count,
        corpus_bytes,
        shard_count,
        name_count,
        row_bytes,
        partial_tail,
        internal_nonzero,
        lengths,
    })
}

fn xpm1_offsets_and_validate(meta: &Xpm1, starts: &[u64], text_len: u64) -> Result<()> {
    // Re-read row offsets from the already-validated file is avoided by
    // checking tiling from starts and lengths: starts must be strictly
    // increasing and each non-last interval is followed by one framing byte.
    ensure!(
        meta.doc_count as usize == starts.len(),
        "XPM1 doc_count {} != seps docs {}",
        meta.doc_count,
        starts.len()
    );
    ensure!(
        meta.corpus_bytes == text_len,
        "XPM1 corpus_bytes {} != text_len {text_len}",
        meta.corpus_bytes
    );
    let mut sum_len: u128 = 0;
    for i in 0..starts.len() {
        let len = meta.lengths[i];
        sum_len += u128::from(len);
        let end = starts[i]
            .checked_add(len)
            .ok_or_else(|| anyhow!("XPM1 content_end overflow at doc {i}"))?;
        if i + 1 < starts.len() {
            let next = starts[i + 1];
            let framed = end
                .checked_add(1)
                .ok_or_else(|| anyhow!("XPM1 framing offset overflow at doc {i}"))?;
            ensure!(
                framed == next,
                "XPM1 doc {i} content end {end} + 1 != next start {next} (tiling mismatch)"
            );
        } else {
            ensure!(
                end == text_len,
                "XPM1 last doc content end {end} != text_len {text_len}"
            );
        }
    }
    let expect_sum = u128::from(text_len)
        .checked_sub(starts.len().saturating_sub(1) as u128)
        .ok_or_else(|| anyhow!("XPM1 content/framing sum underflow"))?;
    ensure!(
        sum_len == expect_sum,
        "XPM1 content/framing sum mismatch (content {sum_len}, expected {expect_sum})"
    );
    Ok(())
}

fn parse_u32_at(b: &[u8], off: usize) -> u32 {
    u32::from_le_bytes(b[off..off + 4].try_into().unwrap())
}
fn parse_u64_at(b: &[u8], off: usize) -> u64 {
    u64::from_le_bytes(b[off..off + 8].try_into().unwrap())
}

impl Tier1 {
    /// Validate and bind a Tier-1 sidecar manifest against the opened
    /// container, its m15 document starts, the optional docs-map directory,
    /// and the optional raw corpus path. Fails closed before any caller
    /// header/ready line is emitted.
    pub fn open(
        manifest_path: &str,
        container_path: &str,
        reader: &Reader,
        doc_starts: &DocStarts,
        docs_map: Option<&Path>,
        corpus_path: Option<&str>,
        corpus_len: Option<u64>,
    ) -> Result<Self> {
        let manifest_bytes = std::fs::read(manifest_path)
            .with_context(|| format!("tier1: read manifest {manifest_path}"))?;
        let manifest_sha256 = sha256_hex(&manifest_bytes);
        let root: Value = serde_json::from_slice(&manifest_bytes)
            .with_context(|| format!("tier1: parse manifest JSON {manifest_path}"))?;
        ensure!(
            root.as_object().is_some(),
            "tier1: manifest root must be a JSON object"
        );
        let schema = str_field(&root, "schema", "manifest")?;
        ensure!(
            schema == SCHEMA,
            "tier1: unsupported manifest schema {schema:?} (want {SCHEMA})"
        );
        if let Some(magic) = opt_str(&root, "magic", "manifest")? {
            ensure!(
                magic == "XST1M001",
                "tier1: unsupported manifest magic {magic:?}"
            );
        }

        // Canonical files-receipts checksum, before opening any sidecar file.
        let files_v = field(&root, "files", "manifest")?;
        let files_obj = files_v
            .as_object()
            .ok_or_else(|| anyhow!("tier1 manifest: files must be an object"))?;
        ensure!(!files_obj.is_empty(), "tier1 manifest: files map is empty");
        let checksum = field(&root, "checksum", "manifest")?;
        let alg = str_field(checksum, "algorithm", "checksum")?;
        ensure!(
            alg == "sha256",
            "tier1 manifest: unsupported checksum algorithm {alg:?}"
        );
        let expect_checksum = str_field(checksum, "value", "checksum")?;
        let canonical_files = canonical_json(files_v);
        let got_checksum = sha256_hex(canonical_files.as_bytes());
        ensure!(
            got_checksum == expect_checksum,
            "tier1: manifest files-receipts checksum mismatch (got {got_checksum}, manifest {expect_checksum})"
        );

        // Extract and validate manifest receipts (stat only, hashing later so
        // cheap policy refusals stay fast).
        let mut declared: HashMap<PathBuf, FileDecl> = HashMap::new();
        for (name, rec) in files_obj {
            ensure!(
                rec.is_object(),
                "tier1 manifest: files[{name:?}] must be an object"
            );
            let path = str_field(rec, "path", &format!("files[{name}]"))?;
            let bytes = u64_field(rec, "bytes", &format!("files[{name}]"))?;
            let sha = str_field(rec, "sha256", &format!("files[{name}]"))?;
            let actual = stat_file(&path, &format!("files[{name}]"))?;
            ensure!(
                actual == bytes,
                "tier1: files[{name}] {path} has {actual} bytes, manifest says {bytes} (missing/truncated/trailing)"
            );
            let key = canonical_path(&path, &format!("files[{name}]"))?;
            if let Some(prev) = declared.get(&key) {
                ensure!(
                    prev.bytes == bytes && prev.sha256 == sha,
                    "tier1 manifest: duplicate files entry {path} with conflicting receipts"
                );
            } else {
                declared.insert(
                    key,
                    FileDecl {
                        bytes,
                        sha256: sha,
                        name: name.clone(),
                    },
                );
            }
        }

        // Top-level manifest fields.
        let container_v = field(&root, "container", "manifest")?;
        let container_manifest_path = str_field(container_v, "path", "container")?;
        let container_bytes = u64_field(container_v, "bytes", "container")?;
        let container_sha = str_field(container_v, "sha256", "container")?;
        let container_version = u32_field(container_v, "version", "container")?;
        let container_flags = u64_field(container_v, "flags", "container")?;

        let m15_v = field(&root, "m15", "manifest")?;
        let m15_bytes = u64_field(m15_v, "bytes", "m15")?;
        let m15_crc32 = u32_field(m15_v, "crc32", "m15")?;
        let m15_doc_count = u64_field(m15_v, "doc_count", "m15")?;
        let m15_sha = str_field(m15_v, "raw_member_sha256", "m15")?;
        let raw_v = field(&root, "raw_corpus", "manifest")?;
        let raw_bytes = u64_field(raw_v, "bytes", "raw_corpus")?;
        let raw_sha = str_field(raw_v, "sha256", "raw_corpus")?;
        let raw_path = str_field(raw_v, "path", "raw_corpus")?;
        let m15_text_len = opt_u64(m15_v, "text_len", "m15")?.unwrap_or(raw_bytes);
        ensure!(
            m15_text_len == raw_bytes,
            "tier1: manifest raw_corpus.bytes {raw_bytes} != m15.text_len {m15_text_len}"
        );
        let text_len = raw_bytes;

        let tokenizer_v = field(&root, "tokenizer", "manifest")?;
        let tokenizer_path = str_field(tokenizer_v, "path", "tokenizer")?;
        let tokenizer_sha = str_field(tokenizer_v, "sha256", "tokenizer")?;
        let tokenizer_vocab_sha256 = opt_str(tokenizer_v, "vocab_sha256", "tokenizer")?;
        let tokenizer_implementation = opt_str(tokenizer_v, "implementation", "tokenizer")?;
        let tokenizer_implementation_version =
            opt_str(tokenizer_v, "implementation_version", "tokenizer")?;
        let tokenizer_model_size = opt_str(tokenizer_v, "model_size", "tokenizer")?;
        let tokenizer_vocab = opt_u64(tokenizer_v, "vocab_size", "tokenizer")?;
        let top_vocab = opt_u64(&root, "vocab_size", "manifest")?;
        if let (Some(a), Some(b)) = (tokenizer_vocab, top_vocab) {
            ensure!(
                a == b,
                "tier1 manifest: tokenizer.vocab_size {a} != manifest.vocab_size {b}"
            );
        }
        let vocab_size = top_vocab
            .or(tokenizer_vocab)
            .ok_or_else(|| anyhow!("tier1 manifest: missing vocab_size"))?;
        ensure!(
            vocab_size == VOCAB_SIZE,
            "tier1 manifest: vocab_size {vocab_size} != required {VOCAB_SIZE}"
        );
        if let Some(stp) = root.get("special_token_policy").and_then(Value::as_object) {
            if let Some(v) = stp.get("boundary_id") {
                ensure!(
                    as_u64(v, "special_token_policy.boundary_id")? == VOCAB_SIZE,
                    "tier1 manifest: special_token_policy.boundary_id must be {VOCAB_SIZE}"
                );
            }
            if let Some(v) = stp.get("guard_id") {
                ensure!(
                    as_u64(v, "special_token_policy.guard_id")? == VOCAB_SIZE + 1,
                    "tier1 manifest: special_token_policy.guard_id must be {}",
                    VOCAB_SIZE + 1
                );
            }
        }

        let bits_v = field(&root, "boundary_bitvector", "manifest")?;
        let bits_path = str_field(bits_v, "path", "boundary_bitvector")?;
        let bits_bytes = u64_field(bits_v, "bytes", "boundary_bitvector")?;
        let bits_sha = str_field(bits_v, "sha256", "boundary_bitvector")?;
        let bits_length = u64_field(bits_v, "bits_length", "boundary_bitvector")?;
        let bits_ones = u64_field(bits_v, "ones", "boundary_bitvector")?;
        let bits_encoding = str_field(bits_v, "encoding", "boundary_bitvector")?;
        ensure!(
            bits_length == text_len,
            "tier1: boundary bits_length {bits_length} != text_len {text_len}"
        );
        let bits_need = bits_length
            .checked_add(7)
            .map(|x| x / 8)
            .ok_or_else(|| anyhow!("tier1: boundary bits size overflow"))?;
        ensure!(
            bits_bytes == bits_need,
            "tier1: boundary_bitvector.bytes {bits_bytes} != ceil({bits_length}/8)={bits_need}"
        );
        ensure!(
            bits_encoding.contains("LSB-first"),
            "tier1: unsupported boundary bitvector encoding {bits_encoding:?}"
        );

        let stream_v = field(&root, "token_id_stream", "manifest")?;
        let stream_path = str_field(stream_v, "path", "token_id_stream")?;
        let stream_bytes = u64_field(stream_v, "bytes", "token_id_stream")?;
        let stream_sha = str_field(stream_v, "sha256", "token_id_stream")?;
        let stream_tokens = u64_field(stream_v, "tokens", "token_id_stream")?;
        let stream_width = u32_field(stream_v, "width_bits", "token_id_stream")?;
        let stream_encoding = str_field(stream_v, "encoding", "token_id_stream")?;
        ensure!(
            stream_width == TOKEN_WIDTH_BITS,
            "tier1: token_id_stream.width_bits {stream_width} != {TOKEN_WIDTH_BITS}"
        );
        ensure!(
            stream_encoding.contains("LSB-first"),
            "tier1: unsupported token_id_stream encoding {stream_encoding:?}"
        );
        let stream_need = stream_tokens
            .checked_mul(u64::from(TOKEN_WIDTH_BITS))
            .and_then(|x| x.checked_add(7))
            .map(|x| x / 8)
            .ok_or_else(|| anyhow!("tier1: token id stream size overflow"))?;
        ensure!(
            stream_bytes == stream_need,
            "tier1: token_id_stream.bytes {stream_bytes} != ceil(17*{stream_tokens}/8)={stream_need}"
        );

        let policy_v = field(&root, "framing_policy", "manifest")?;
        ensure!(
            policy_v.is_object(),
            "tier1 manifest: framing_policy must be an object"
        );
        let policy_name = str_field(policy_v, "name", "framing_policy")?;
        ensure!(
            policy_name == A3_POLICY || policy_name == A10_POLICY,
            "tier1: unknown framing policy {policy_name:?}"
        );
        if let Some(b) = opt_bool(policy_v, "m15_is_authority", "framing_policy")? {
            ensure!(b, "tier1: framing_policy.m15_is_authority must be true");
        }
        if let Some(sep) = opt_u64(policy_v, "separator_byte", "framing_policy")? {
            ensure!(
                sep == 30,
                "tier1: framing_policy.separator_byte {sep} != 30"
            );
        }
        let ds_obj = root.get("document_structure").and_then(Value::as_object);
        let ds_meta_sha: Option<String> = match ds_obj.and_then(|d| d.get("meta_sha256")) {
            None | Some(Value::Null) => None,
            Some(v) => Some(as_str(v, "document_structure.meta_sha256")?),
        };
        if let Some(ds) = ds_obj {
            if let Some(v) = ds.get("authority") {
                ensure!(
                    v.as_str() == Some("m15"),
                    "tier1: document_structure.authority must be m15"
                );
            }
            if let Some(v) = ds.get("raw_member_sha256") {
                ensure!(
                    v.as_str() == Some(m15_sha.as_str()),
                    "tier1: document_structure.raw_member_sha256 disagrees with m15"
                );
            }
            if let Some(v) = ds.get("doc_count") {
                ensure!(
                    as_u64(v, "document_structure.doc_count")? == m15_doc_count,
                    "tier1: document_structure.doc_count disagrees with m15"
                );
            }
            if let Some(v) = ds.get("text_len") {
                ensure!(
                    as_u64(v, "document_structure.text_len")? == text_len,
                    "tier1: document_structure.text_len disagrees with m15"
                );
            }
        }

        let map_v = field(&root, "map", "manifest")?;
        ensure!(map_v.is_object(), "tier1 manifest: map must be an object");

        enum Policy {
            A3 {
                seps_path: String,
                seps_bytes: u64,
                seps_sha: String,
                seps_flags: u32,
                seps_stride: u64,
                seps_doc_count: u64,
            },
            A10 {
                seps_path: String,
                seps_bytes: u64,
                seps_sha: String,
                seps_flags: u32,
                seps_stride: u64,
                seps_doc_count: u64,
                meta_path: String,
                meta_bytes: u64,
                meta_sha: String,
                meta_doc_count: u64,
                meta_corpus_bytes: u64,
                meta_row_bytes: u32,
                meta_partial_tail: bool,
            },
        }

        let policy = if policy_name == A3_POLICY {
            ensure!(
                ds_meta_sha.is_none(),
                "tier1: A3 policy requires document_structure.meta_sha256=null"
            );
            ensure!(
                map_v.get("meta").is_none() || map_v.get("meta").is_some_and(Value::is_null),
                "tier1: A3 policy map must not carry XPM1 meta"
            );
            ensure!(
                map_v.get("seps").is_none(),
                "tier1: A3 policy map must be flat (no nested map.seps)"
            );
            if let Some(v) = policy_v.get("meta_format") {
                let _ = v;
                bail!("tier1: A3 policy must not carry A10 meta_format");
            }
            if let Some(v) = policy_v.get("meta_partial_tail") {
                let _ = v;
                bail!("tier1: A3 policy must not carry A10 meta_partial_tail");
            }
            if let Some(v) = policy_v.get("a3_flags_only_policy_reused") {
                if v.as_bool() != Some(true) {
                    bail!("tier1: A3 policy cannot claim A3-policy reuse is false");
                }
            }
            let ok = bool_field(policy_v, "last_partial_tail", "framing_policy")?;
            ensure!(
                ok,
                "tier1: A3 policy requires framing_policy.last_partial_tail=true"
            );
            let seps_path = str_field(map_v, "path", "map")?;
            let seps_bytes = u64_field(map_v, "bytes", "map")?;
            let seps_sha = str_field(map_v, "sha256", "map")?;
            let seps_flags = u32_field(map_v, "flags", "map")?;
            let seps_stride = match opt_u64(map_v, "stride", "map")?.or(opt_u64(
                map_v,
                "anchor_stride",
                "map",
            )?) {
                Some(s) => s,
                None => bail!("tier1: map needs stride or anchor_stride"),
            };
            let seps_doc_count = u64_field(map_v, "doc_count", "map")?;
            if let Some(cb) = opt_u64(map_v, "corpus_bytes", "map")? {
                ensure!(
                    cb == text_len,
                    "tier1: map.corpus_bytes {cb} != text_len {text_len}"
                );
            }
            if let Some(v) = opt_str(map_v, "magic", "map")? {
                ensure!(v == "XSEP", "tier1: map.magic {v:?} != \"XSEP\"");
            }
            if let Some(v) = opt_u64(map_v, "version", "map")? {
                ensure!(v == 1, "tier1: map.version {v} != 1");
            }
            Policy::A3 {
                seps_path,
                seps_bytes,
                seps_sha,
                seps_flags,
                seps_stride,
                seps_doc_count,
            }
        } else {
            let last_partial = bool_field(policy_v, "last_partial_tail", "framing_policy")?;
            ensure!(
                last_partial,
                "tier1: A10 policy requires framing_policy.last_partial_tail=true"
            );
            let meta_partial = bool_field(policy_v, "meta_partial_tail", "framing_policy")?;
            ensure!(
                meta_partial,
                "tier1: A10 policy requires framing_policy.meta_partial_tail=true"
            );
            match policy_v.get("a3_flags_only_policy_reused") {
                Some(v) if v.as_bool() == Some(false) => {}
                _ => bail!("tier1: A10 policy requires framing_policy.a3_flags_only_policy_reused=false"),
            }
            if let Some(v) = opt_str(policy_v, "meta_format", "framing_policy")? {
                ensure!(
                    v == "XPM1 v1",
                    "tier1: A10 policy meta_format {v:?} != \"XPM1 v1\""
                );
            }
            if let Some(v) = opt_u64(policy_v, "xsep_flags", "framing_policy")? {
                ensure!(v == 1, "tier1: A10 policy xsep_flags {v} != 1");
            }
            if let Some(v) = opt_u64(policy_v, "xsep_stride", "framing_policy")? {
                ensure!(v == 64, "tier1: A10 policy xsep_stride {v} != 64");
            }
            let meta_sha_ds = ds_meta_sha
                .as_ref()
                .ok_or_else(|| anyhow!("tier1: A10 policy requires non-null document_structure.meta_sha256"))?;
            let seps_v = map_v
                .get("seps")
                .ok_or_else(|| anyhow!("tier1: A10 policy requires map.seps"))?;
            let meta_v = map_v
                .get("meta")
                .ok_or_else(|| anyhow!("tier1: A10 policy requires map.meta"))?;
            ensure!(
                seps_v.is_object() && meta_v.is_object(),
                "tier1: A10 map.seps/map.meta must be objects"
            );
            let seps_path = str_field(seps_v, "path", "map.seps")?;
            let seps_bytes = u64_field(seps_v, "bytes", "map.seps")?;
            let seps_sha = str_field(seps_v, "sha256", "map.seps")?;
            let seps_flags = u32_field(seps_v, "flags", "map.seps")?;
            let seps_stride = u64_field(seps_v, "stride", "map.seps")?;
            let seps_doc_count = u64_field(seps_v, "doc_count", "map.seps")?;
            ensure!(seps_flags == 1, "tier1: A10 map.seps.flags {seps_flags} != 1");
            ensure!(seps_stride == 64, "tier1: A10 map.seps.stride {seps_stride} != 64");
            ensure!(
                seps_doc_count == m15_doc_count,
                "tier1: A10 map.seps.doc_count {seps_doc_count} != m15.doc_count {m15_doc_count}"
            );
            if let Some(cb) = opt_u64(seps_v, "corpus_bytes", "map.seps")? {
                ensure!(cb == text_len, "tier1: map.seps.corpus_bytes {cb} != text_len {text_len}");
            }
            if let Some(v) = opt_str(seps_v, "magic", "map.seps")? {
                ensure!(v == "XSEP", "tier1: map.seps.magic {v:?} != \"XSEP\"");
            }
            if let Some(v) = opt_u64(seps_v, "version", "map.seps")? {
                ensure!(v == 1, "tier1: map.seps.version {v} != 1");
            }
            let meta_path = str_field(meta_v, "path", "map.meta")?;
            let meta_bytes = u64_field(meta_v, "bytes", "map.meta")?;
            let meta_sha = str_field(meta_v, "sha256", "map.meta")?;
            let meta_partial_rec = bool_field(meta_v, "partial_tail", "map.meta")?;
            let meta_doc_count = u64_field(meta_v, "doc_count", "map.meta")?;
            let meta_corpus_bytes = u64_field(meta_v, "corpus_bytes", "map.meta")?;
            let meta_row_bytes = u32_field(meta_v, "row_bytes", "map.meta")?;
            ensure!(
                meta_sha_ds == &meta_sha,
                "tier1: document_structure.meta_sha256 disagrees with map.meta.sha256"
            );
            ensure!(meta_partial_rec, "tier1: map.meta.partial_tail must be true");
            ensure!(meta_row_bytes == 34, "tier1: map.meta.row_bytes {meta_row_bytes} != 34");
            ensure!(
                meta_doc_count == m15_doc_count,
                "tier1: map.meta.doc_count {meta_doc_count} != m15.doc_count {m15_doc_count}"
            );
            ensure!(
                meta_corpus_bytes == text_len,
                "tier1: map.meta.corpus_bytes {meta_corpus_bytes} != text_len {text_len}"
            );
            if let Some(v) = opt_str(meta_v, "magic", "map.meta")? {
                ensure!(v == "XPM1", "tier1: map.meta.magic {v:?} != \"XPM1\"");
            }
            if let Some(v) = opt_u64(meta_v, "version", "map.meta")? {
                ensure!(v == 1, "tier1: map.meta.version {v} != 1");
            }
            Policy::A10 {
                seps_path,
                seps_bytes,
                seps_sha,
                seps_flags,
                seps_stride,
                seps_doc_count,
                meta_path,
                meta_bytes,
                meta_sha,
                meta_doc_count,
                meta_corpus_bytes,
                meta_row_bytes,
                meta_partial_tail: meta_partial_rec,
            }
        };

        // Container canonical path, size, version, flags (hash checked later).
        let cli_canon = canonical_path(container_path, "container")?;
        let man_canon = canonical_path(&container_manifest_path, "manifest container")?;
        ensure!(
            cli_canon == man_canon,
            "tier1: container canonical path {cli_canon:?} != manifest container path {man_canon:?}"
        );
        let actual_container_bytes = stat_file(container_path, "container")?;
        ensure!(
            actual_container_bytes == container_bytes,
            "tier1: container has {actual_container_bytes} bytes, manifest says {container_bytes}"
        );
        ensure!(
            reader.version == container_version,
            "tier1: container version {} != manifest version {container_version}",
            reader.version
        );
        ensure!(
            reader.flags == container_flags,
            "tier1: container flags {} != manifest flags {container_flags}",
            reader.flags
        );

        // m15 binding against the reader/member raw bytes.
        let m15_member = reader
            .members
            .iter()
            .find(|m| m.id == M15)
            .ok_or_else(|| anyhow!("tier1: container has no m15 document starts"))?;
        let m15_raw = reader
            .member_bytes(M15)
            .ok_or_else(|| anyhow!("tier1: container m15 bytes unavailable"))?;
        ensure!(
            m15_member.bytes == m15_bytes && m15_raw.len() as u64 == m15_bytes,
            "tier1: m15 bytes {} != manifest m15.bytes {m15_bytes}",
            m15_member.bytes
        );
        ensure!(
            m15_member.count == m15_doc_count,
            "tier1: m15 doc_count {} != manifest {}",
            m15_member.count,
            m15_doc_count
        );
        let actual_m15_crc = sxi::crc32_of(m15_raw);
        ensure!(
            actual_m15_crc == m15_crc32,
            "tier1: m15 crc32 {actual_m15_crc:#x} != manifest {m15_crc32:#x}"
        );
        ensure!(
            m15_member.checksum == actual_m15_crc,
            "tier1: m15 directory crc32 {:#x} != raw crc32 {actual_m15_crc:#x}",
            m15_member.checksum
        );
        let actual_m15_sha = sha256_hex(m15_raw);
        ensure!(
            actual_m15_sha == m15_sha,
            "tier1: m15 raw sha256 {actual_m15_sha} != manifest {m15_sha}"
        );
        ensure!(
            doc_starts.docs == m15_doc_count,
            "tier1: DocStarts docs {} != m15.doc_count {m15_doc_count}",
            doc_starts.docs
        );
        ensure!(
            doc_starts.text_len == text_len && doc_starts.text_len + 1 == reader.n,
            "tier1: m15 text_len {} does not match container text {text_len}",
            doc_starts.text_len
        );

        // Tokenizer exact file identity (not in files receipts).
        let (_, actual_tokenizer_sha) =
            stream_file_sha(&tokenizer_path, "tokenizer", None, |_| {})?;
        ensure!(
            actual_tokenizer_sha == tokenizer_sha,
            "tier1: tokenizer {tokenizer_path} sha256 mismatch (got {actual_tokenizer_sha}, manifest {tokenizer_sha})"
        );

        // Verify top-level file sizes early (missing/truncated/trailing).
        let _ = stat_file(&bits_path, "boundary_bitvector")?;
        let _ = stat_file(&stream_path, "token_id_stream")?;
        ensure!(
            stat_file(&bits_path, "boundary_bitvector")? == bits_bytes,
            "tier1: boundary_bitvector size mismatch"
        );
        ensure!(
            stat_file(&stream_path, "token_id_stream")? == stream_bytes,
            "tier1: token_id_stream size mismatch"
        );

        // Parse seps (and XPM1 meta for A10), verify hashes and policy fields.
        let mut verified: HashMap<PathBuf, (u64, String)> = HashMap::new();
        let (seps_path, seps_bytes, seps_sha, _seps_flags_man, seps_stride_man, seps_docs_man) =
            match &policy {
                Policy::A3 {
                    seps_path,
                    seps_bytes,
                    seps_sha,
                    seps_flags,
                    seps_stride,
                    seps_doc_count,
                } => (
                    seps_path.clone(),
                    *seps_bytes,
                    seps_sha.clone(),
                    *seps_flags,
                    *seps_stride,
                    *seps_doc_count,
                ),
                Policy::A10 {
                    seps_path,
                    seps_bytes,
                    seps_sha,
                    seps_flags,
                    seps_stride,
                    seps_doc_count,
                    ..
                } => (
                    seps_path.clone(),
                    *seps_bytes,
                    seps_sha.clone(),
                    *seps_flags,
                    *seps_stride,
                    *seps_doc_count,
                ),
            };
        bind_top_file(
            &seps_path,
            "seps.bin",
            seps_bytes,
            &seps_sha,
            &declared,
            &mut verified,
        )?;
        let seps = parse_xsep(&seps_path)?;
        ensure!(
            seps.bytes == seps_bytes,
            "tier1: seps.bin size {} != manifest {seps_bytes}",
            seps.bytes
        );
        ensure!(
            seps.flags == 1,
            "tier1: seps.bin flags {} != 1",
            seps.flags
        );
        ensure!(
            seps.flags == _seps_flags_man,
            "tier1: seps.bin flags {} != manifest {}",
            seps.flags,
            _seps_flags_man
        );
        ensure!(
            seps.stride == seps_stride_man,
            "tier1: seps.bin stride {} != manifest {seps_stride_man}",
            seps.stride
        );
        ensure!(
            seps.doc_count == seps_docs_man && seps.doc_count == m15_doc_count,
            "tier1: seps.bin doc_count {} != manifest/m15 {m15_doc_count}",
            seps.doc_count
        );
        ensure!(
            seps.corpus_bytes == text_len,
            "tier1: seps.bin corpus_bytes {} != text_len {text_len}",
            seps.corpus_bytes
        );
        if let Some(anchor_count) = match &policy {
            Policy::A3 { .. } => opt_u64(map_v, "anchor_count", "map")?,
            Policy::A10 { .. } => {
                let sv = map_v.get("seps").ok_or_else(|| anyhow!("tier1: map.seps missing"))?;
                opt_u64(sv, "anchor_count", "map.seps")?
            }
        } {
            ensure!(
                anchor_count == seps.anchor_count,
                "tier1: manifest anchor_count {anchor_count} != seps.bin {}",
                seps.anchor_count
            );
        }
        ensure!(
            seps.starts.len() as u64 == m15_doc_count,
            "tier1: seps starts count mismatch"
        );
        for (i, &start) in seps.starts.iter().enumerate() {
            let m15_start = doc_starts.select(i as u64);
            ensure!(
                start == m15_start,
                "tier1: seps doc {i} start {start} != m15 start {m15_start}"
            );
        }
        let n_docs = m15_doc_count;
        if let Some(v) = opt_u64(policy_v, "framing_bytes_validated", "framing_policy")? {
            ensure!(
                v == n_docs.saturating_sub(1),
                "tier1: framing_policy.framing_bytes_validated {v} != {}",
                n_docs.saturating_sub(1)
            );
        }
        if let Some(v) = opt_u64(policy_v, "separator_count", "framing_policy")? {
            ensure!(
                v == n_docs.saturating_sub(1),
                "tier1: framing_policy.separator_count {v} != {}",
                n_docs.saturating_sub(1)
            );
        }
        if let Some(ds) = ds_obj {
            if let Some(v) = ds.get("meta_partial_tail") {
                ensure!(
                    as_bool(v, "document_structure.meta_partial_tail")?,
                    "tier1: document_structure.meta_partial_tail must be true"
                );
            }
        }

        // Optional --docs-map directory binding.
        if let Some(dir) = docs_map {
            let map_seps = dir.join("seps.bin");
            let map_seps_s = map_seps
                .to_str()
                .ok_or_else(|| anyhow!("tier1: --docs-map path is not UTF-8"))?;
            verify_known_file(
                map_seps_s,
                "--docs-map seps.bin",
                Some(seps_bytes),
                &seps_sha,
                &mut verified,
            )?;
            if matches!(policy, Policy::A10 { .. }) {
                let (meta_bytes, meta_sha) = match &policy {
                    Policy::A10 {
                        meta_bytes, meta_sha, ..
                    } => (*meta_bytes, meta_sha.clone()),
                    _ => unreachable!(),
                };
                let map_meta = dir.join("meta.bin");
                let map_meta_s = map_meta
                    .to_str()
                    .ok_or_else(|| anyhow!("tier1: --docs-map path is not UTF-8"))?;
                verify_known_file(
                    map_meta_s,
                    "--docs-map meta.bin",
                    Some(meta_bytes),
                    &meta_sha,
                    &mut verified,
                )?;
            }
        }

        // Parse XPM1 meta for A10, else derive A3 content ends.
        let content_start = seps.starts.clone();
        let mut content_end = Vec::with_capacity(seps.starts.len());
        let mut has_framing = vec![0u8; seps.starts.len()];
        match &policy {
            Policy::A3 { .. } => {
                for i in 0..seps.starts.len() {
                    let end = if i + 1 < seps.starts.len() {
                        seps.starts[i + 1]
                            .checked_sub(1)
                            .ok_or_else(|| anyhow!("tier1: A3 content_end underflow"))?
                    } else {
                        text_len
                    };
                    ensure!(
                        end >= seps.starts[i],
                        "tier1: A3 doc {i} content_end {end} < content_start {}",
                        seps.starts[i]
                    );
                    content_end.push(end);
                    if i + 1 < seps.starts.len() {
                        has_framing[i] = 1;
                    }
                }
            }
            Policy::A10 {
                meta_path,
                meta_bytes,
                meta_sha,
                meta_doc_count,
                meta_corpus_bytes,
                meta_row_bytes,
                meta_partial_tail,
                ..
            } => {
                bind_top_file(
                    meta_path,
                    "meta.bin",
                    *meta_bytes,
                    meta_sha,
                    &declared,
                    &mut verified,
                )?;
                let meta = parse_xpm1(meta_path, &seps.starts)?;
                ensure!(
                    meta.bytes == *meta_bytes,
                    "tier1: meta.bin size {} != manifest {meta_bytes}",
                    meta.bytes
                );
                ensure!(
                    meta.version == 1,
                    "tier1: meta.bin XPM1 version {} != 1",
                    meta.version
                );
                ensure!(
                    meta.row_bytes == *meta_row_bytes && meta.row_bytes == 34,
                    "tier1: meta.bin row_bytes {} != 34",
                    meta.row_bytes
                );
                ensure!(
                    meta.partial_tail == *meta_partial_tail && meta.partial_tail,
                    "tier1: meta.bin partial_tail mismatch"
                );
                ensure!(
                    meta.doc_count == *meta_doc_count && meta.doc_count == n_docs,
                    "tier1: meta.bin doc_count {} != manifest/m15 {n_docs}",
                    meta.doc_count
                );
                ensure!(
                    meta.corpus_bytes == *meta_corpus_bytes && meta.corpus_bytes == text_len,
                    "tier1: meta.bin corpus_bytes {} != text_len {text_len}",
                    meta.corpus_bytes
                );
                xpm1_offsets_and_validate(&meta, &seps.starts, text_len)?;
                let map_meta = match map_v.get("meta").and_then(Value::as_object) {
                    Some(o) => o,
                    None => bail!("tier1: A10 map.meta missing"),
                };
                if let Some(v) = map_meta.get("shard_count") {
                    ensure!(
                        as_u64(v, "map.meta.shard_count")? == meta.shard_count,
                        "tier1: map.meta.shard_count disagrees with meta.bin"
                    );
                }
                if let Some(v) = map_meta.get("name_count") {
                    ensure!(
                        as_u64(v, "map.meta.name_count")? == meta.name_count,
                        "tier1: map.meta.name_count disagrees with meta.bin"
                    );
                }
                if let Some(v) = map_meta.get("internal_nonzero_rows_ignored") {
                    ensure!(
                        as_u64(v, "map.meta.internal_nonzero_rows_ignored")?
                            == meta.internal_nonzero,
                        "tier1: map.meta.internal_nonzero_rows_ignored disagrees with meta.bin"
                    );
                }
                if let Some(z) = opt_u64(
                    &root.get("document_structure").cloned().unwrap_or(Value::Null),
                    "zero_length_docs",
                    "document_structure",
                )? {
                    let zeros = meta.lengths.iter().filter(|&&l| l == 0).count() as u64;
                    ensure!(
                        z == zeros,
                        "tier1: document_structure.zero_length_docs {z} != {zeros}"
                    );
                }
                for i in 0..seps.starts.len() {
                    let end = seps.starts[i]
                        .checked_add(meta.lengths[i])
                        .ok_or_else(|| anyhow!("tier1: content_end overflow at doc {i}"))?;
                    content_end.push(end);
                    if i + 1 < seps.starts.len() {
                        has_framing[i] = 1;
                    }
                }
            }
        }

        // Per-document documents and token counts.
        let pd_v = field(&root, "per_document", "manifest")?;
        ensure!(
            pd_v.is_object(),
            "tier1 manifest: per_document must be an object"
        );
        let pd_format = opt_str(pd_v, "format", "per_document")?;
        if let Some(f) = &pd_format {
            ensure!(
                f == "json-documents-v1" || f == "bin32-docrows-v1",
                "tier1: unknown per_document.format {f:?}"
            );
        }
        let documents_schema = opt_str(pd_v, "documents_schema", "per_document")?;
        let is_bin32 = match &documents_schema {
            Some(s) => {
                ensure!(
                    s.starts_with("32-byte LE rows"),
                    "tier1: unknown per_document.documents_schema {s:?}"
                );
                true
            }
            None => false,
        };
        if pd_format.as_deref() == Some("bin32-docrows-v1") && !is_bin32 {
            bail!("tier1: per_document.format says bin32-docrows-v1 but documents_schema is absent");
        }
        if pd_format.as_deref() == Some("json-documents-v1") && is_bin32 {
            bail!("tier1: per_document.format says json-documents-v1 but documents_schema is binary");
        }
        if matches!(policy, Policy::A10 { .. }) && !is_bin32 {
            bail!("tier1: A10 policy requires binary 32-byte per_document rows");
        }
        if let Some(dc) = opt_u64(pd_v, "doc_count", "per_document")? {
            ensure!(dc == n_docs, "tier1: per_document.doc_count {dc} != {n_docs}");
        }

        let mut token_counts: Vec<u32> = Vec::with_capacity(n_docs as usize);
        let mut token_first: Vec<u64> = Vec::with_capacity(n_docs as usize);
        let mut running_first: u64 = 0;
        let mut docs_sha_identity = String::new();
        let mut counts_sha_identity = String::new();

        if is_bin32 {
            let docs_path = str_field(pd_v, "documents_file", "per_document")?;
            let docs_bytes = u64_field(pd_v, "documents_bytes", "per_document")?;
            let docs_sha = str_field(pd_v, "documents_sha256", "per_document")?;
            let counts_path = str_field(pd_v, "token_counts_file", "per_document")?;
            let counts_bytes = u64_field(pd_v, "token_counts_bytes", "per_document")?;
            let counts_sha = str_field(pd_v, "token_counts_sha256", "per_document")?;
            ensure!(
                docs_bytes == (n_docs as u64).checked_mul(32).ok_or_else(|| anyhow!("tier1: docs size overflow"))?,
                "tier1: per_document.documents_bytes {docs_bytes} != 32*{n_docs}"
            );
            ensure!(
                counts_bytes == (n_docs as u64).checked_mul(4).ok_or_else(|| anyhow!("tier1: counts size overflow"))?,
                "tier1: per_document.token_counts_bytes {counts_bytes} != 4*{n_docs}"
            );
            bind_top_file(
                &docs_path,
                "documents.bin",
                docs_bytes,
                &docs_sha,
                &declared,
                &mut verified,
            )?;
            bind_top_file(
                &counts_path,
                "token_counts.u32",
                counts_bytes,
                &counts_sha,
                &declared,
                &mut verified,
            )?;
            let docs_map = mmap_readonly(&docs_path, "documents.bin")?;
            let counts_map = mmap_readonly(&counts_path, "token_counts.u32")?;
            docs_sha_identity = docs_sha.clone();
            counts_sha_identity = counts_sha.clone();
            ensure!(
                docs_map.len() as u64 == docs_bytes && counts_map.len() as u64 == counts_bytes,
                "tier1: documents/counts mmap size mismatch"
            );
            let mut counts_hasher = Sha256::new();
            for i in 0..n_docs as usize {
                let row = &docs_map[32 * i..32 * (i + 1)];
                let start = parse_u64_at(row, 0);
                let end = parse_u64_at(row, 8);
                let first = parse_u64_at(row, 16);
                let count = parse_u32_at(row, 24);
                let flags = row[28];
                ensure!(
                    start == content_start[i] && end == content_end[i],
                    "tier1: documents.bin doc {i} interval [{start},{end}) != policy [{}, {})",
                    content_start[i],
                    content_end[i]
                );
                ensure!(
                    first == running_first,
                    "tier1: documents.bin doc {i} token_index_first {first} != cumulative {running_first}"
                );
                let file_count = parse_u32_at(&counts_map, 4 * i);
                ensure!(
                    count == file_count,
                    "tier1: documents.bin doc {i} token_count {count} != token_counts file {file_count}"
                );
                let expected_flags = u8::from(content_start[i] == content_end[i])
                    | (u8::from(i + 1 == n_docs as usize) << 1)
                    | (has_framing[i] << 2);
                ensure!(
                    flags == expected_flags,
                    "tier1: documents.bin doc {i} flags {flags} != policy {expected_flags}"
                );
                running_first = running_first
                    .checked_add(u64::from(count))
                    .ok_or_else(|| anyhow!("tier1: total token count overflow"))?;
                counts_hasher.update(count.to_le_bytes());
                token_counts.push(count);
                token_first.push(first);
            }
            let got_counts_sha = hex(&counts_hasher.finalize());
            ensure!(
                got_counts_sha == counts_sha,
                "tier1: token_counts_sha256 mismatch (docs counts {got_counts_sha}, manifest {counts_sha})"
            );
        } else {
            let docs_path = str_field(pd_v, "file", "per_document")?;
            let docs_bytes = u64_field(pd_v, "bytes", "per_document")?;
            let docs_sha = str_field(pd_v, "sha256", "per_document")?;
            let counts_sha = str_field(pd_v, "token_counts_sha256", "per_document")?;
            bind_top_file(
                &docs_path,
                "documents.json",
                docs_bytes,
                &docs_sha,
                &declared,
                &mut verified,
            )?;
            let docs_map = mmap_readonly(&docs_path, "documents.json")?;
            docs_sha_identity = docs_sha.clone();
            counts_sha_identity = counts_sha.clone();
            ensure!(
                docs_map.len() as u64 == docs_bytes,
                "tier1: documents.json size mismatch"
            );
            let rows: Value = serde_json::from_slice(&docs_map)
                .with_context(|| format!("tier1: parse documents JSON {docs_path}"))?;
            let rows = rows
                .as_array()
                .ok_or_else(|| anyhow!("tier1: documents JSON must be an array"))?;
            ensure!(
                rows.len() == n_docs as usize,
                "tier1: documents JSON has {} rows, manifest/m15 has {n_docs}",
                rows.len()
            );
            let mut counts_hasher = Sha256::new();
            for (i, row) in rows.iter().enumerate() {
                ensure!(
                    row.is_object(),
                    "tier1: documents JSON row {i} is not an object"
                );
                let doc_id = u64_field(row, "doc_id", &format!("documents[{i}]"))?;
                ensure!(
                    doc_id == i as u64,
                    "tier1: documents JSON doc_id {doc_id} != ordinal {i}"
                );
                let start = u64_field(row, "content_start", &format!("documents[{i}]"))?;
                let end = u64_field(row, "content_end", &format!("documents[{i}]"))?;
                ensure!(
                    start == content_start[i] && end == content_end[i],
                    "tier1: documents JSON doc {i} interval [{start},{end}) != policy [{}, {})",
                    content_start[i],
                    content_end[i]
                );
                let framing = match row.get("framing_offset") {
                    None | Some(Value::Null) => None,
                    Some(v) => Some(as_u64(v, &format!("documents[{i}].framing_offset"))?),
                };
                let expected_framing = if has_framing[i] != 0 {
                    Some(end)
                } else {
                    None
                };
                ensure!(
                    framing == expected_framing,
                    "tier1: documents JSON doc {i} framing_offset {framing:?} != policy {expected_framing:?}"
                );
                if let Some(bytes) = opt_u64(row, "bytes", &format!("documents[{i}]"))? {
                    ensure!(
                        bytes == end - start,
                        "tier1: documents JSON doc {i} bytes {bytes} != content length {}",
                        end - start
                    );
                }
                let first = u64_field(row, "token_index_first", &format!("documents[{i}]"))?;
                ensure!(
                    first == running_first,
                    "tier1: documents JSON doc {i} token_index_first {first} != cumulative {running_first}"
                );
                let count_u64 = u64_field(row, "token_count", &format!("documents[{i}]"))?;
                let count = u32::try_from(count_u64)
                    .map_err(|_| anyhow!("tier1: documents JSON doc {i} token_count exceeds u32"))?;
                if start == end {
                    ensure!(
                        count == 0,
                        "tier1: documents JSON empty doc {i} has token_count {count}"
                    );
                }
                running_first = running_first
                    .checked_add(u64::from(count))
                    .ok_or_else(|| anyhow!("tier1: total token count overflow"))?;
                counts_hasher.update(count.to_le_bytes());
                token_counts.push(count);
                token_first.push(first);
            }
            let got_counts_sha = hex(&counts_hasher.finalize());
            ensure!(
                got_counts_sha == counts_sha,
                "tier1: token_counts_sha256 mismatch (docs counts {got_counts_sha}, manifest {counts_sha})"
            );
        }
        let total_tokens = running_first;
        ensure!(
            total_tokens == stream_tokens && total_tokens == bits_ones,
            "tier1: total token count {total_tokens} != token_id_stream.tokens {stream_tokens} / boundary_bitvector.ones {bits_ones}"
        );
        if let Some(ds) = ds_obj {
            if let Some(v) = ds.get("seps_sha256") {
                ensure!(
                    v.as_str() == Some(seps_sha.as_str()),
                    "tier1: document_structure.seps_sha256 disagrees with seps binding"
                );
            }
        }
        // Optional per-document content SHA directory (A10).
        if let Some(content_sha_file) = opt_str(pd_v, "content_sha256_file", "per_document")? {
            let content_bytes = u64_field(pd_v, "content_sha256_bytes", "per_document")?;
            let content_sha = str_field(pd_v, "content_sha256_sha256", "per_document")?;
            ensure!(
                content_bytes == n_docs.checked_mul(32).ok_or_else(|| anyhow!("tier1: content sha size overflow"))?,
                "tier1: content_sha256_bytes {content_bytes} != 32*{n_docs}"
            );
            bind_top_file(
                &content_sha_file,
                "content_sha256.bin",
                content_bytes,
                &content_sha,
                &declared,
                &mut verified,
            )?;
        }

        // Container exact bytes/SHA-256 (streamed; only after cheap policy and
        // document checks so malformed manifests refuse quickly).
        verify_known_file(
            container_path,
            "container",
            Some(container_bytes),
            &container_sha,
            &mut verified,
        )?;

        // Raw corpus: when --corpus is passed verify exact length and SHA;
        // without it never read the raw file, but manifest bytes must equal m15
        // text_len (checked above).
        if let Some(cpath) = corpus_path {
            let actual = corpus_len.unwrap_or(stat_file(cpath, "--corpus")?);
            ensure!(
                actual == raw_bytes,
                "tier1: --corpus {cpath} has {actual} bytes, manifest raw_corpus.bytes {raw_bytes}"
            );
            let (_, got_raw_sha) = stream_file_sha(cpath, "--corpus", Some(raw_bytes), |_| {})?;
            ensure!(
                got_raw_sha == raw_sha,
                "tier1: --corpus {cpath} sha256 mismatch (got {got_raw_sha}, manifest {raw_sha})"
            );
            let _ = raw_path;        }

        // Boundary bitvector: tail pad, streaming SHA, popcount, rank checkpoints.
        if bits_bytes > 0 && (text_len & 7) != 0 {
            let mut f = File::open(&bits_path)
                .with_context(|| format!("tier1: open boundary_bitvector {bits_path}"))?;
            f.seek(SeekFrom::Start(bits_bytes - 1))
                .with_context(|| format!("tier1: seek boundary_bitvector {bits_path}"))?;
            let mut last = [0u8; 1];
            f.read_exact(&mut last)
                .with_context(|| format!("tier1: read boundary_bitvector tail {bits_path}"))?;
            let rem = (text_len & 7) as u8;
            let mask = (1u8 << rem) - 1;
            ensure!(
                last[0] & !mask == 0,
                "tier1: boundary_bitvector tail pad bits are nonzero"
            );
        }
        let bits_key = canonical_path(&bits_path, "boundary_bitvector")?;
        if let Some(rec) = declared.get(&bits_key) {
            ensure!(
                rec.bytes == bits_bytes && rec.sha256 == bits_sha,
                "tier1: boundary_bitvector fields disagree with files receipt '{}'",
                rec.name
            );
        }
        let mut stats = BoundaryStats::new();
        let (read_bits_bytes, actual_bits_sha) = stream_file_sha(
            &bits_path,
            "boundary_bitvector",
            Some(bits_bytes),
            |chunk| stats.update(chunk),
        )?;
        ensure!(read_bits_bytes == bits_bytes, "tier1: boundary bitvector size changed");
        ensure!(
            actual_bits_sha == bits_sha,
            "tier1: boundary_bitvector sha256 mismatch (got {actual_bits_sha}, manifest {bits_sha})"
        );
        ensure!(
            stats.ones == bits_ones,
            "tier1: boundary bitvector popcount {} != manifest ones {bits_ones}",
            stats.ones
        );
        ensure!(
            stats.ones == total_tokens,
            "tier1: boundary bitvector popcount {} != total token count {total_tokens}",
            stats.ones
        );
        verified.insert(bits_key, (read_bits_bytes, actual_bits_sha));

        // Token-ID stream: streaming SHA only; never loaded into heap.
        bind_top_file(
            &stream_path,
            "token_id_stream",
            stream_bytes,
            &stream_sha,
            &declared,
            &mut verified,
        )?;

        // Verify every remaining files receipt (e.g. external docid map).
        for (key, rec) in &declared {
            let path = key
                .to_str()
                .ok_or_else(|| anyhow!("tier1: non-UTF8 sidecar path"))?;
            if let Some((bytes, sha)) = verified.get(key) {
                ensure!(
                    *bytes == rec.bytes && sha == &rec.sha256,
                    "tier1: files receipt '{}' disagrees with verified {path}",
                    rec.name
                );
            } else {
                verify_known_file(path, &rec.name, Some(rec.bytes), &rec.sha256, &mut verified)?;
            }
        }

        // Read-only mmaps for queries.
        let bits = mmap_readonly(&bits_path, "boundary_bitvector")?;
        ensure!(
            bits.len() as u64 == bits_bytes,
            "tier1: boundary_bitvector mmap size mismatch"
        );
        if bits_bytes > 0 && (text_len & 7) != 0 {
            let rem = (text_len & 7) as u8;
            let mask = (1u8 << rem) - 1;
            ensure!(
                bits[bits.len() - 1] & !mask == 0,
                "tier1: boundary_bitvector tail pad bits are nonzero"
            );
        }
        let ids = if stream_bytes == 0 {
            None
        } else {
            let m = mmap_readonly(&stream_path, "token_id_stream")?;
            ensure!(
                m.len() as u64 == stream_bytes,
                "tier1: token_id_stream mmap size mismatch"
            );
            Some(m)
        };

        let (seps_sha_identity, meta_sha_identity) = match &policy {
            Policy::A3 { seps_sha, .. } => (seps_sha.clone(), None),
            Policy::A10 {
                seps_sha, meta_sha, ..
            } => (seps_sha.clone(), Some(meta_sha.clone())),
        };

        Ok(Self {
            manifest_sha256,
            tokenizer_path,
            tokenizer_sha256: tokenizer_sha,
            tokenizer_vocab_sha256,
            tokenizer_implementation,
            tokenizer_implementation_version,
            tokenizer_model_size,
            policy_name,
            container_sha256: container_sha,
            raw_sha256: raw_sha,
            m15_sha256: m15_sha,
            seps_sha256: seps_sha_identity,
            meta_sha256: meta_sha_identity,
            token_id_stream_sha256: stream_sha,
            docs_sha256: docs_sha_identity,
            token_counts_sha256: counts_sha_identity,
            n_docs,
            text_len,
            content_start,
            content_end,
            has_framing,
            token_first,
            token_counts,
            total_tokens,
            vocab_size,
            bits,
            rank_checkpoints: stats.checkpoints,
            ids,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn status_codes_and_names_match_contract() {
        let all = [
            (Tier1Status::Boundary, 0, "BOUNDARY"),
            (Tier1Status::Interior, 1, "INTERIOR"),
            (Tier1Status::Framing, 2, "FRAMING"),
            (Tier1Status::EmptyDoc, 3, "EMPTY_DOC"),
            (Tier1Status::DocEnd, 4, "DOC_END"),
            (Tier1Status::OutOfRange, 5, "OUT_OF_RANGE"),
            (Tier1Status::CrossDoc, 6, "CROSS_DOC"),
        ];
        for (s, code, name) in all {
            assert_eq!(s.code(), code);
            assert_eq!(s.name(), name);
        }
        let j = SampleJoin::sentinel(Tier1Status::Framing);
        assert_eq!(j.token_id, SENTINEL_U32);
        assert_eq!(j.token_index_local, SENTINEL_U64);
        assert_eq!(j.token_global_index, SENTINEL_U64);
        assert_eq!(j.doc_token_count, SENTINEL_U64);
    }

    #[test]
    fn canonical_json_sorts_keys_and_has_no_spaces() {
        let v: Value = serde_json::from_str(
            r#"{"b":{"z":1,"a":2},"a":[{"y":3,"x":4}]}"#,
        )
        .unwrap();
        assert_eq!(
            canonical_json(&v),
            r#"{"a":[{"x":4,"y":3}],"b":{"a":2,"z":1}}"#
        );
    }

    #[test]
    fn boundary_stats_checkpoints_are_per_512_bytes() {
        let mut stats = BoundaryStats::new();
        let mut data = vec![0u8; 1024];
        data[0] = 1;
        data[511] = 0xff;
        data[512] = 0x01;
        data[1023] = 0x80;
        stats.update(&data[..300]);
        stats.update(&data[300..700]);
        stats.update(&data[700..]);
        assert_eq!(stats.byte_idx, 1024);
        assert_eq!(stats.checkpoints.len(), 3);
        assert_eq!(stats.checkpoints[0], 0);
        assert_eq!(stats.checkpoints[1], 9); // 1 + 8 bits in first 512 bytes
        assert_eq!(stats.checkpoints[2], 11); // + 1 bit at 512 and 1 at 1023
        assert_eq!(stats.ones, 11);
    }

    #[test]
    fn xsep_and_xpm1_parsers_validate_layout() {
        // Minimal XSEP v1: 2 docs at 0 and 4, flags=1 stride=64 anchors=1 base=0.
        let mut b = Vec::new();
        b.extend_from_slice(b"XSEP");
        b.extend_from_slice(&1u32.to_le_bytes());
        b.extend_from_slice(&1u32.to_le_bytes());
        b.extend_from_slice(&64u32.to_le_bytes());
        b.extend_from_slice(&2u64.to_le_bytes()); // doc_count
        b.extend_from_slice(&6u64.to_le_bytes()); // corpus_bytes
        b.extend_from_slice(&1u64.to_le_bytes()); // anchors
        b.extend_from_slice(&0u64.to_le_bytes()); // base
        b.extend_from_slice(&0u32.to_le_bytes());
        b.extend_from_slice(&4u32.to_le_bytes());
        b.extend_from_slice(&0u64.to_le_bytes());
        let seps = parse_xsep_bytes(&b).unwrap();
        assert_eq!(seps.starts, vec![0, 4]);
        assert_eq!(seps.flags, 1);
        assert_eq!(seps.stride, 64);
        assert_eq!(seps.doc_count, 2);
        // trailing byte refused
        let mut extra = b.clone();
        extra.push(0);
        assert!(parse_xsep_bytes(&extra).is_err());
    }

    fn pack_bits(text_len: u64, positions: &[u64]) -> Vec<u8> {
        let mut bytes = vec![0u8; ((text_len + 7) / 8) as usize];
        for &p in positions {
            bytes[(p >> 3) as usize] |= 1u8 << (p & 7);
        }
        bytes
    }

    fn pack_ids(ids: &[u32]) -> Vec<u8> {
        let nbits = 17 * ids.len();
        let mut bytes = vec![0u8; (nbits + 7) / 8];
        for (k, &id) in ids.iter().enumerate() {
            let bit0 = 17 * k;
            for j in 0..17 {
                if (id >> j) & 1 != 0 {
                    let bit = bit0 + j;
                    bytes[bit >> 3] |= 1u8 << (bit & 7);
                }
            }
        }
        bytes
    }

    fn synthetic_tier1(
        text_len: u64,
        starts: &[u64],
        ends: &[u64],
        framing: &[u8],
        counts: &[u32],
        first: &[u64],
        token_ids: &[u32],
        bit_positions: &[u64],
    ) -> (tempfile::TempDir, Tier1) {
        let dir = tempfile::tempdir().unwrap();
        let bits_bytes = pack_bits(text_len, bit_positions);
        let ids_bytes = pack_ids(token_ids);
        let bits_path = dir.path().join("bits.bin");
        let ids_path = dir.path().join("ids.bin");
        std::fs::write(&bits_path, &bits_bytes).unwrap();
        std::fs::write(&ids_path, &ids_bytes).unwrap();
        let mut stats = BoundaryStats::new();
        stats.update(&bits_bytes);
        let bits = {
            let f = File::open(&bits_path).unwrap();
            unsafe { Mmap::map(&f).unwrap() }
        };
        let ids = if ids_bytes.is_empty() {
            None
        } else {
            let f = File::open(&ids_path).unwrap();
            Some(unsafe { Mmap::map(&f).unwrap() })
        };
        let total = counts.iter().map(|&c| u64::from(c)).sum();
        let tier1 = Tier1 {
            manifest_sha256: "test-manifest".to_string(),
            tokenizer_path: String::new(),
            tokenizer_sha256: String::new(),
            tokenizer_vocab_sha256: None,
            tokenizer_implementation: None,
            tokenizer_implementation_version: None,
            tokenizer_model_size: None,
            policy_name: A3_POLICY.to_string(),
            container_sha256: String::new(),
            raw_sha256: String::new(),
            m15_sha256: String::new(),
            seps_sha256: String::new(),
            meta_sha256: None,
            token_id_stream_sha256: String::new(),
            docs_sha256: String::new(),
            token_counts_sha256: String::new(),
            n_docs: starts.len() as u64,
            text_len,
            content_start: starts.to_vec(),
            content_end: ends.to_vec(),
            has_framing: framing.to_vec(),
            token_first: first.to_vec(),
            token_counts: counts.to_vec(),
            total_tokens: total,
            vocab_size: VOCAB_SIZE,
            bits,
            rank_checkpoints: stats.checkpoints,
            ids,
        };
        (dir, tier1)
    }

    #[test]
    fn join_and_lookup_semantics_include_empty_last_tail_and_framing() {
        // A10-style layout: docs 1 and 2 are adjacent empty docs with framing
        // bytes at 4 and 5; doc 0/3 have non-last framing at 3/10; doc 4 is a
        // last partial tail [11,12) with no framing byte.
        let starts = [0u64, 4, 5, 6, 11];
        let ends = [3u64, 4, 5, 10, 12];
        let framing = [1u8, 1, 1, 1, 0];
        let counts = [2u32, 0, 0, 2, 1];
        let first = [0u64, 2, 2, 2, 4];
        let ids = [10u32, 11, 12, 13, 14];
        let (_dir, t1) = synthetic_tier1(
            12,
            &starts,
            &ends,
            &framing,
            &counts,
            &first,
            &ids,
            &[0, 1, 6, 8, 11],
        );

        let j = t1.sample_row_join(0, Some(0)).unwrap();
        assert_eq!(
            (j.status, j.token_id, j.token_index_local, j.token_global_index, j.doc_token_count),
            (Tier1Status::Boundary, 10, 0, 0, 2)
        );
        let j = t1.sample_row_join(1, Some(0)).unwrap();
        assert_eq!(
            (j.status, j.token_id, j.token_index_local, j.token_global_index, j.doc_token_count),
            (Tier1Status::Boundary, 11, 1, 1, 2)
        );
        let j = t1.sample_row_join(2, Some(0)).unwrap();
        assert_eq!(j.status, Tier1Status::Interior);
        assert_eq!((j.token_id, j.token_index_local), (SENTINEL_U32, SENTINEL_U64));
        // Framing byte at non-last content_end: raw lookup and sample join are
        // FRAMING; content-boundary lookup is DOC_END.
        assert_eq!(t1.lookup_byte(0, 3).unwrap(), Tier1Status::Framing);
        assert_eq!(t1.lookup_boundary(0, 3).unwrap(), Tier1Status::DocEnd);
        assert_eq!(t1.sample_row_join(3, Some(0)).unwrap().status, Tier1Status::Framing);
        // Empty Pile documents: raw framing byte wins in lookup_byte and sample
        // join; document-boundary lookup is EMPTY_DOC.
        for d in [1u64, 2] {
            let pos = starts[d as usize];
            assert_eq!(t1.lookup_byte(d, pos).unwrap(), Tier1Status::Framing);
            assert_eq!(t1.lookup_boundary(d, pos).unwrap(), Tier1Status::EmptyDoc);
            let j = t1.sample_row_join(pos, Some(d)).unwrap();
            assert_eq!(j.status, Tier1Status::Framing);
            assert_eq!(j.token_id, SENTINEL_U32);
            assert_eq!(j.token_index_local, SENTINEL_U64);
            assert_eq!(j.token_global_index, SENTINEL_U64);
            assert_eq!(j.doc_token_count, SENTINEL_U64);
        }
        // Internal byte 7 is ordinary content (INTERIOR), never inferred as
        // framing from raw 0x1e bytes.
        assert_eq!(t1.sample_row_join(7, Some(3)).unwrap().status, Tier1Status::Interior);
        assert_eq!(t1.lookup_byte(3, 10).unwrap(), Tier1Status::Framing);
        assert_eq!(t1.lookup_boundary(3, 10).unwrap(), Tier1Status::DocEnd);
        let j = t1.sample_row_join(8, Some(3)).unwrap();
        assert_eq!(
            (j.status, j.token_id, j.token_index_local, j.token_global_index, j.doc_token_count),
            (Tier1Status::Boundary, 13, 1, 3, 2)
        );
        // Last partial tail: text_len is DOC_END for document-scoped lookups
        // and OUT_OF_RANGE (with sentinel tail) in the sample-rows domain.
        assert_eq!(t1.lookup_byte(4, 12).unwrap(), Tier1Status::DocEnd);
        assert_eq!(t1.lookup_boundary(4, 12).unwrap(), Tier1Status::DocEnd);
        let j = t1.sample_row_join(12, Some(4)).unwrap();
        assert_eq!(j.status, Tier1Status::OutOfRange);
        assert_eq!(
            (j.token_id, j.token_index_local, j.token_global_index, j.doc_token_count),
            (SENTINEL_U32, SENTINEL_U64, SENTINEL_U64, SENTINEL_U64)
        );
        assert_eq!(t1.sample_row_join(12, None).unwrap().status, Tier1Status::OutOfRange);
        assert_eq!(t1.sample_row_join(13, None).unwrap().status, Tier1Status::OutOfRange);
        // Last doc content start is BOUNDARY with token metadata.
        let j = t1.sample_row_join(11, Some(4)).unwrap();
        assert_eq!(
            (j.status, j.token_id, j.token_index_local, j.token_global_index, j.doc_token_count),
            (Tier1Status::Boundary, 14, 0, 4, 1)
        );
        assert_eq!(t1.sample_row_join(0, None).unwrap().status, Tier1Status::OutOfRange);
        assert_eq!(t1.sample_row_join(0, Some(99)).unwrap().status, Tier1Status::OutOfRange);
    }

    #[test]
    fn token_id_out_of_vocab_fails_closed() {
        let (_dir, mut t1) = synthetic_tier1(
            4,
            &[0],
            &[4],
            &[0],
            &[1],
            &[0],
            &[VOCAB_SIZE as u32],
            &[0],
        );
        assert!(t1.sample_row_join(0, Some(0)).is_err());
        t1.vocab_size = VOCAB_SIZE + 1;
        assert_eq!(t1.sample_row_join(0, Some(0)).unwrap().token_id, VOCAB_SIZE as u32);
    }

    #[test]
    fn a3_real_probes_if_manifest_present() {
        const MANIFEST: &str =
            "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tokenizer_sidecar_a3/manifest.json";
        if !std::path::Path::new(MANIFEST).exists() {
            return;
        }
        let m: Value = serde_json::from_slice(&std::fs::read(MANIFEST).unwrap()).unwrap();
        let container = m["container"]["path"].as_str().unwrap();
        let raw = m["raw_corpus"]["path"].as_str().unwrap();
        let reader = Reader::open(container).map_err(anyhow::Error::msg).unwrap();
        let ds = DocStarts::from_container(&reader);
        let corpus_len = std::fs::metadata(raw).unwrap().len();
        let t1 = Tier1::open(MANIFEST, container, &reader, &ds, None, Some(raw), Some(corpus_len))
            .unwrap();
        assert_eq!(t1.text_len(), 3_956_451);
        assert_eq!(t1.n_docs(), 2_209);
        let j = t1.sample_row_join(0, Some(0)).unwrap();
        assert_eq!(
            (j.status, j.token_id, j.token_index_local, j.token_global_index, j.doc_token_count),
            (Tier1Status::Boundary, 2, 0, 0, 342)
        );
        assert_eq!(t1.sample_row_join(2, Some(0)).unwrap().status, Tier1Status::Interior);
        assert_eq!(t1.lookup_byte(0, 1852).unwrap(), Tier1Status::Framing);
        assert_eq!(t1.lookup_boundary(0, 1852).unwrap(), Tier1Status::DocEnd);
        assert_eq!(t1.sample_row_join(1852, Some(0)).unwrap().status, Tier1Status::Framing);
        let j = t1.sample_row_join(1875, Some(1)).unwrap();
        assert_eq!(
            (j.status, j.token_id, j.token_index_local, j.token_global_index, j.doc_token_count),
            (Tier1Status::Boundary, 279, 5, 347, 279)
        );
        assert_eq!(t1.lookup_byte(2208, 3_956_451).unwrap(), Tier1Status::DocEnd);
        assert_eq!(t1.lookup_boundary(2208, 3_956_451).unwrap(), Tier1Status::DocEnd);
        assert_eq!(
            t1.sample_row_join(3_956_451, Some(2208)).unwrap().status,
            Tier1Status::OutOfRange
        );
        assert_eq!(
            t1.sample_row_join(3_956_452, None).unwrap().status,
            Tier1Status::OutOfRange
        );
        assert_eq!(
            t1.sample_row_join(3_956_427, Some(2208)).unwrap().status,
            Tier1Status::Interior
        );
    }
}
