//! XSTK2 v2 global token-space index container: writer, fail-closed reader,
//! and one-global-index query engine (W101 contract + 248 B span_binding).
//!
//! The index object model is one global sequence
//! `S = tokens(doc_0) SEP ... tokens(doc_{D-1}) SEP TERM`, one global suffix
//! order over `Q = rotate_left(reverse(S), 1)`, one global C table, one global
//! wavelet/FM structure, one global SA sample array, global `docs` and
//! `token_starts` tables, and an optional execution-range directory carrying
//! global base/carry metadata only (excluded from `logical_index_sha256` and
//! never consulted by query).  Historical sharded `XSTK1` files are refused by
//! name with no read/migration/fallback path, and `SXI2` byte containers are
//! mutually refused by name.

use crate::symbol_expansion::{ExecRange, GlobalIndexBuild, WaveletGlobal, SA_STRIDE};
use crate::tier1::Tier1;
use anyhow::{anyhow, bail, ensure, Context, Result};
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::fs::{File, OpenOptions};
use std::io::Read;
use std::path::Path;

use std::time::Instant;

pub const FORMAT_VERSION: u32 = 2;
pub const HEADER_BYTES: usize = 560;
pub const MEMBER_ENTRY_BYTES: usize = 72;
pub const FOOTER_BYTES: usize = 72;
pub const SPAN_BINDING_BYTES: usize = 248;
pub const VOCAB_SIZE: u32 = 100_278;
pub const CONTENT_MIN: u32 = 0;
pub const CONTENT_MAX: u32 = 100_277;
pub const SEP_ID: u32 = 100_278;
pub const TERM_ID: u32 = 100_279;
pub const ALPHABET: u32 = 100_280;
pub const WAVELET_LEVELS: u32 = 17;
pub const RANK_BLOCK_BITS: u32 = 512;
pub const GLOBAL_SUFFIX_CODEC_ID: u32 = 1;
pub const HASH_ID_SHA256: u32 = 1;
pub const POLICY_ID_A3: u32 = 1;
pub const POLICY_ID_A10: u32 = 2;
pub const INPUT_MODE_TIER1_SIDECAR: u32 = 1;
pub const INPUT_MODE_BUILTIN_DIRECT: u32 = 2;
pub const INPUT_MODE_BUILTIN_VALIDATED: u32 = 3;
pub const MEMBER_ID_MANIFEST: u32 = 1;
pub const MEMBER_ID_DOCS: u32 = 2;
pub const MEMBER_ID_TOKEN_STARTS: u32 = 3;
pub const MEMBER_ID_EXEC_RANGE_DIR: u32 = 4;
pub const MEMBER_ID_SPAN_BINDING: u32 = 5;
pub const MEMBER_ID_GLOBAL_C_TABLE: u32 = 32;
pub const MEMBER_ID_GLOBAL_WAVELET: u32 = 33;
pub const MEMBER_ID_GLOBAL_SA_SAMPLES: u32 = 34;
pub const CODEC_MANIFEST_JSON: u32 = 1;
pub const CODEC_DOCS16: u32 = 2;
pub const CODEC_TOKEN_STARTS16: u32 = 3;
pub const CODEC_EXEC_RANGE_DIR88: u32 = 4;
pub const CODEC_SPAN_BINDING: u32 = 5;
pub const CODEC_GLOBAL_C_TABLE: u32 = 6;
pub const CODEC_GLOBAL_WAVELET: u32 = 7;
pub const CODEC_GLOBAL_SA_SAMPLES: u32 = 8;
pub const MANIFEST_SCHEMA: &str = "xsa-token-space-index-manifest-v2";

pub const MAGIC_XSTK2: &[u8; 8] = b"XSTK2\0\0\0";
pub const MAGIC_DOCS: &[u8; 8] = b"XSTD2\0\0\0";
pub const MAGIC_TOKEN_STARTS: &[u8; 8] = b"XSTT2\0\0\0";
pub const MAGIC_EXEC_RANGE_DIR: &[u8; 8] = b"XSRD2\0\0\0";
pub const MAGIC_SPAN_BINDING: &[u8; 8] = b"XSPB2\0\0\0";
pub const MAGIC_C_TABLE: &[u8; 8] = b"XGTC2\0\0\0";
pub const MAGIC_WAVELET: &[u8; 8] = b"XGWV2\0\0\0";
pub const MAGIC_SA_SAMPLES: &[u8; 8] = b"XGSA2\0\0\0";

pub const R_SHARDED_XSTK1: &str = "TOKEN_INDEX_SHARDED_XSTK1_REFUSED";
pub const R_SHARD_STRUCTURE: &str = "TOKEN_INDEX_SHARD_STRUCTURE_FORBIDDEN";
pub const R_VERSION: &str = "TOKEN_INDEX_VERSION_UNSUPPORTED";
pub const R_UNSUPPORTED_MEMBER: &str = "TOKEN_INDEX_UNSUPPORTED_MEMBER";
pub const R_TERM_POLICY: &str = "TOKEN_INDEX_TERM_POLICY_INVALID";
pub const R_SEP_POLICY: &str = "TOKEN_INDEX_SEP_POLICY_INVALID";
pub const R_GLOBAL_TABLE: &str = "TOKEN_INDEX_GLOBAL_TABLE_INVALID";
pub const R_RANGE_DIR: &str = "TOKEN_INDEX_RANGE_DIR_INVALID";
pub const R_LOGICAL_DIGEST: &str = "TOKEN_INDEX_LOGICAL_DIGEST_MISMATCH";
pub const R_QUERY_INCONSISTENT: &str = "TOKEN_INDEX_QUERY_INCONSISTENT";
pub const R_SPAN_SOURCE_REQUIRED: &str = "TOKEN_INDEX_SPAN_SOURCE_REQUIRED";
pub const R_FORMAT_REFUSED: &str = "TOKEN_INDEX_FORMAT_REFUSED";
pub const R_MEMBER_SHA: &str = "TOKEN_INDEX_MEMBER_SHA_MISMATCH";
pub const R_FOOTER: &str = "TOKEN_INDEX_FOOTER_MISMATCH";
pub const R_HEADER: &str = "TOKEN_INDEX_HEADER_MISMATCH";
pub const R_TRUNCATED: &str = "TOKEN_INDEX_TRUNCATED";
pub const R_C_TABLE: &str = "TOKEN_INDEX_C_TABLE_MISMATCH";
pub const R_WAVELET: &str = "TOKEN_INDEX_WAVELET_INVALID";
pub const R_SA_SAMPLE: &str = "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE";
pub const R_MANIFEST: &str = "TOKEN_INDEX_MANIFEST_MISMATCH";
pub const R_IDENTITY: &str = "TOKEN_INDEX_IDENTITY_MISMATCH";

const IDENTITY_NAMES: [&str; 11] = [
    "tier1_manifest_sha256",
    "tokenizer_sha256",
    "container_sha256",
    "raw_sha256",
    "m15_sha256",
    "seps_sha256",
    "meta_sha256",
    "token_id_stream_sha256",
    "docs_sha256",
    "token_counts_sha256",
    "logical_index_sha256",
];

// ----------------------------------------------------------------- helpers

pub fn sha256_bytes(bytes: &[u8]) -> [u8; 32] {
    Sha256::digest(bytes).into()
}

pub fn bytes32_to_hex(bytes: &[u8; 32]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(64);
    for &b in bytes {
        out.push(HEX[(b >> 4) as usize] as char);
        out.push(HEX[(b & 15) as usize] as char);
    }
    out
}

pub fn sha256_hex(bytes: &[u8]) -> String {
    bytes32_to_hex(&sha256_bytes(bytes))
}

pub fn hex_to_bytes32(hex: &str, what: &str) -> Result<[u8; 32]> {
    let b = hex.as_bytes();
    ensure!(
        b.len() == 64,
        "{R_MANIFEST}: {what} must be 64 hex chars"
    );
    let mut out = [0u8; 32];
    for i in 0..32 {
        let hi = hex_nibble(b[2 * i])
            .ok_or_else(|| anyhow!("{R_MANIFEST}: {what} has non-hex digit"))?;
        let lo = hex_nibble(b[2 * i + 1])
            .ok_or_else(|| anyhow!("{R_MANIFEST}: {what} has non-hex digit"))?;
        out[i] = (hi << 4) | lo;
    }
    Ok(out)
}

fn hex_nibble(b: u8) -> Option<u8> {
    match b {
        b'0'..=b'9' => Some(b - b'0'),
        b'a'..=b'f' => Some(b - b'a' + 10),
        b'A'..=b'F' => Some(b - b'A' + 10),
        _ => None,
    }
}

pub fn canonical_json(value: &Value) -> String {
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

fn ru32(data: &[u8], off: usize) -> u32 {
    u32::from_le_bytes(data[off..off + 4].try_into().unwrap())
}

fn ru64(data: &[u8], off: usize) -> u64 {
    u64::from_le_bytes(data[off..off + 8].try_into().unwrap())
}

fn pu32(out: &mut [u8], off: usize, v: u32) {
    out[off..off + 4].copy_from_slice(&v.to_le_bytes());
}

fn pu64(out: &mut [u8], off: usize, v: u64) {
    out[off..off + 8].copy_from_slice(&v.to_le_bytes());
}

/// Bounded positional read filling `buf` from `off`.
fn pread_full(f: &File, mut off: u64, mut buf: &mut [u8]) -> Result<()> {
    use std::os::unix::fs::FileExt;
    while !buf.is_empty() {
        let n = f.read_at(buf, off)?;
        if n == 0 {
            bail!("{R_TRUNCATED}: short read at {off}");
        }
        off += n as u64;
        buf = &mut buf[n..];
    }
    Ok(())
}

fn read_region(f: &File, off: u64, len: u64) -> Result<Vec<u8>> {
    let n = usize::try_from(len).map_err(|_| anyhow!("{R_TRUNCATED}: region too large"))?;
    let mut buf = vec![0u8; n];
    pread_full(f, off, &mut buf)?;
    Ok(buf)
}

/// `true` when the byte range is all zero (streamed in bounded blocks).
fn region_is_zero(f: &File, off: u64, len: u64) -> Result<bool> {
    let mut buf = vec![0u8; 1 << 20];
    let mut done = 0u64;
    while done < len {
        let take = (len - done).min(buf.len() as u64) as usize;
        pread_full(f, off + done, &mut buf[..take])?;
        if buf[..take].iter().any(|&b| b != 0) {
            return Ok(false);
        }
        done += take as u64;
    }
    Ok(true)
}

/// Streaming `sha256` over a file region with bounded blocks.
fn sha256_file_region(f: &File, off: u64, len: u64) -> Result<[u8; 32]> {
    let mut h = Sha256::new();
    let mut buf = vec![0u8; 1 << 20];
    let mut done = 0u64;
    while done < len {
        let take = (len - done).min(buf.len() as u64) as usize;
        pread_full(f, off + done, &mut buf[..take])?;
        h.update(&buf[..take]);
        done += take as u64;
    }
    Ok(h.finalize().into())
}

fn align_up(v: u64, a: u64) -> u64 {
    (v + a - 1) / a * a
}

pub fn policy_name(id: u32) -> &'static str {
    match id {
        POLICY_ID_A3 => "xsep_v1_flags1_last_partial_tail",
        POLICY_ID_A10 => "xpm1_pile_seps_meta_v1",
        _ => "unknown",
    }
}

pub fn policy_id_from_name(name: &str) -> Result<u32> {
    match name {
        "xsep_v1_flags1_last_partial_tail" => Ok(POLICY_ID_A3),
        "xpm1_pile_seps_meta_v1" => Ok(POLICY_ID_A10),
        other => bail!("{R_MANIFEST}: unsupported policy {other:?}"),
    }
}

pub fn input_mode_name(id: u32) -> &'static str {
    match id {
        INPUT_MODE_TIER1_SIDECAR => "tier1_sidecar_local",
        INPUT_MODE_BUILTIN_DIRECT => "builtin_tokenizer_local_direct_sidecar_free",
        INPUT_MODE_BUILTIN_VALIDATED => "builtin_tokenizer_local_direct_validated_against_tier1",
        _ => "unknown",
    }
}

pub fn span_policy_name(id: u32) -> &'static str {
    match id {
        1 => "direct_bound_tokenizer",
        2 => "optional_tier1_sidecar",
        3 | 0 => "none",
        _ => "unknown",
    }
}

// --------------------------------------------------------------- structures

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Xstk2Identity {
    pub tier1_manifest_sha256: [u8; 32],
    pub tokenizer_sha256: [u8; 32],
    pub container_sha256: [u8; 32],
    pub raw_sha256: [u8; 32],
    pub m15_sha256: [u8; 32],
    pub seps_sha256: [u8; 32],
    pub meta_sha256: [u8; 32],
    pub token_id_stream_sha256: [u8; 32],
    pub docs_sha256: [u8; 32],
    pub token_counts_sha256: [u8; 32],
    pub logical_index_sha256: [u8; 32],
}

impl Default for Xstk2Identity {
    fn default() -> Self {
        Self {
            tier1_manifest_sha256: [0; 32],
            tokenizer_sha256: [0; 32],
            container_sha256: [0; 32],
            raw_sha256: [0; 32],
            m15_sha256: [0; 32],
            seps_sha256: [0; 32],
            meta_sha256: [0; 32],
            token_id_stream_sha256: [0; 32],
            docs_sha256: [0; 32],
            token_counts_sha256: [0; 32],
            logical_index_sha256: [0; 32],
        }
    }
}

impl Xstk2Identity {
    fn to_array(&self) -> [[u8; 32]; 11] {
        [
            self.tier1_manifest_sha256,
            self.tokenizer_sha256,
            self.container_sha256,
            self.raw_sha256,
            self.m15_sha256,
            self.seps_sha256,
            self.meta_sha256,
            self.token_id_stream_sha256,
            self.docs_sha256,
            self.token_counts_sha256,
            self.logical_index_sha256,
        ]
    }

    fn from_array(a: &[[u8; 32]; 11]) -> Self {
        Self {
            tier1_manifest_sha256: a[0],
            tokenizer_sha256: a[1],
            container_sha256: a[2],
            raw_sha256: a[3],
            m15_sha256: a[4],
            seps_sha256: a[5],
            meta_sha256: a[6],
            token_id_stream_sha256: a[7],
            docs_sha256: a[8],
            token_counts_sha256: a[9],
            logical_index_sha256: a[10],
        }
    }
}

#[derive(Clone, Debug)]
pub struct Xstk2Header {
    pub format_version: u32,
    pub flags: u32,
    pub header_bytes: u32,
    pub member_entry_bytes: u32,
    pub file_bytes: u64,
    pub member_directory_offset: u64,
    pub member_count: u32,
    pub vocab_size: u32,
    pub content_min: u32,
    pub content_max: u32,
    pub sep_id: u32,
    pub term_id: u32,
    pub alphabet: u32,
    pub wavelet_levels: u32,
    pub rank_block_bits: u32,
    pub sa_stride: u32,
    pub policy_id: u32,
    pub orientation_id: u32,
    pub hash_id: u32,
    pub input_mode_id: u32,
    pub doc_count: u64,
    pub token_count: u64,
    pub symbol_count: u64,
    pub separator_count: u64,
    pub global_terminator_count: u64,
    pub execution_range_count: u64,
    pub identity: Xstk2Identity,
    pub manifest_member_offset: u64,
    pub manifest_member_bytes: u64,
    pub manifest_member_sha256: [u8; 32],
    pub global_suffix_codec_id: u32,
}

impl Xstk2Header {
    fn put(&self) -> Vec<u8> {
        let mut out = vec![0u8; HEADER_BYTES];
        out[0..8].copy_from_slice(MAGIC_XSTK2);
        pu32(&mut out, 8, self.format_version);
        pu32(&mut out, 12, self.flags);
        pu32(&mut out, 16, self.header_bytes);
        pu32(&mut out, 20, self.member_entry_bytes);
        pu64(&mut out, 24, self.file_bytes);
        pu64(&mut out, 32, self.member_directory_offset);
        pu32(&mut out, 40, self.member_count);
        pu32(&mut out, 44, 0);
        pu32(&mut out, 48, self.vocab_size);
        pu32(&mut out, 52, self.content_min);
        pu32(&mut out, 56, self.content_max);
        pu32(&mut out, 60, self.sep_id);
        pu32(&mut out, 64, self.term_id);
        pu32(&mut out, 68, self.alphabet);
        pu32(&mut out, 72, self.wavelet_levels);
        pu32(&mut out, 76, self.rank_block_bits);
        pu32(&mut out, 80, self.sa_stride);
        pu32(&mut out, 84, self.policy_id);
        pu32(&mut out, 88, self.orientation_id);
        pu32(&mut out, 92, self.hash_id);
        pu32(&mut out, 96, self.input_mode_id);
        pu64(&mut out, 100, self.doc_count);
        pu64(&mut out, 108, self.token_count);
        pu64(&mut out, 116, self.symbol_count);
        pu64(&mut out, 124, self.separator_count);
        pu64(&mut out, 132, self.global_terminator_count);
        pu64(&mut out, 140, self.execution_range_count);
        let ids = self.identity.to_array();
        for (i, id) in ids.iter().enumerate() {
            out[148 + 32 * i..148 + 32 * (i + 1)].copy_from_slice(id);
        }
        pu64(&mut out, 500, self.manifest_member_offset);
        pu64(&mut out, 508, self.manifest_member_bytes);
        out[516..548].copy_from_slice(&self.manifest_member_sha256);
        pu32(&mut out, 548, 0);
        pu32(&mut out, 552, self.global_suffix_codec_id);
        pu32(&mut out, 556, 0);
        out
    }

    fn parse(b: &[u8]) -> Self {
        let mut ids = [[0u8; 32]; 11];
        for (i, id) in ids.iter_mut().enumerate() {
            id.copy_from_slice(&b[148 + 32 * i..148 + 32 * (i + 1)]);
        }
        Self {
            format_version: ru32(b, 8),
            flags: ru32(b, 12),
            header_bytes: ru32(b, 16),
            member_entry_bytes: ru32(b, 20),
            file_bytes: ru64(b, 24),
            member_directory_offset: ru64(b, 32),
            member_count: ru32(b, 40),
            vocab_size: ru32(b, 48),
            content_min: ru32(b, 52),
            content_max: ru32(b, 56),
            sep_id: ru32(b, 60),
            term_id: ru32(b, 64),
            alphabet: ru32(b, 68),
            wavelet_levels: ru32(b, 72),
            rank_block_bits: ru32(b, 76),
            sa_stride: ru32(b, 80),
            policy_id: ru32(b, 84),
            orientation_id: ru32(b, 88),
            hash_id: ru32(b, 92),
            input_mode_id: ru32(b, 96),
            doc_count: ru64(b, 100),
            token_count: ru64(b, 108),
            symbol_count: ru64(b, 116),
            separator_count: ru64(b, 124),
            global_terminator_count: ru64(b, 132),
            execution_range_count: ru64(b, 140),
            identity: Xstk2Identity::from_array(&ids),
            manifest_member_offset: ru64(b, 500),
            manifest_member_bytes: ru64(b, 508),
            manifest_member_sha256: b[516..548].try_into().unwrap(),
            global_suffix_codec_id: ru32(b, 552),
        }
    }
}

#[derive(Clone, Debug)]
struct DirEntry {
    member_id: u32,
    codec: u32,
    flags: u32,
    reserved: u32,
    offset: u64,
    bytes: u64,
    count: u64,
    sha256: [u8; 32],
}

fn put_dir_entry(out: &mut Vec<u8>, e: &DirEntry) {
    out.extend_from_slice(&e.member_id.to_le_bytes());
    out.extend_from_slice(&e.codec.to_le_bytes());
    out.extend_from_slice(&e.flags.to_le_bytes());
    out.extend_from_slice(&e.reserved.to_le_bytes());
    out.extend_from_slice(&e.offset.to_le_bytes());
    out.extend_from_slice(&e.bytes.to_le_bytes());
    out.extend_from_slice(&e.count.to_le_bytes());
    out.extend_from_slice(&e.sha256);
}

#[derive(Clone, Debug)]
pub struct Xstk2DocRow {
    pub token_first_global: u64,
    pub token_count: u32,
    pub empty: bool,
    pub content_start: u64,
    pub content_end: u64,
    pub sep_pos: u64,
}

impl Xstk2DocRow {
    pub fn token_end(&self) -> u64 {
        self.token_first_global + u64::from(self.token_count)
    }
}

#[derive(Clone, Debug)]
pub struct SpanBindingInput {
    pub span_policy_id: u32,
    pub tokenizer_sha256: [u8; 32],
    pub config_sha256: [u8; 32],
    pub vocab_sha256: [u8; 32],
    pub raw_sha256: [u8; 32],
    pub seps_sha256: [u8; 32],
    pub meta_sha256: [u8; 32],
    pub tier1_manifest_sha256: [u8; 32],
}

pub struct Xstk2WriteRequest<'a> {
    pub tape: &'a crate::symbol_expansion::SymbolTape,
    pub global_index: &'a GlobalIndexBuild,
    pub identity: Xstk2Identity,
    pub policy_id: u32,
    pub input_mode_id: u32,
    pub exec_range_ranks: u64,
    pub span_binding: Option<SpanBindingInput>,
    pub manifest_extra: Map<String, Value>,
    pub build_tool: Value,
}

pub struct Xstk2WriteSummary {
    pub file_bytes: u64,
    pub member_count: u32,
    pub logical_index_sha256: [u8; 32],
    pub docs_sha256: [u8; 32],
    pub token_counts_sha256: [u8; 32],
    pub file_sha256: [u8; 32],
}

fn make_docs_member(tape: &crate::symbol_expansion::SymbolTape) -> Result<Vec<u8>> {
    let rows = tape.row_count();
    let mut out = Vec::with_capacity(32 + (rows as usize).saturating_mul(16));
    out.extend_from_slice(MAGIC_DOCS);
    out.extend_from_slice(&FORMAT_VERSION.to_le_bytes());
    out.extend_from_slice(&16u32.to_le_bytes());
    out.extend_from_slice(&tape.doc_count.to_le_bytes());
    out.extend_from_slice(&tape.token_count.to_le_bytes());
    tape.for_each_row(|_d, token_first, token_count, empty| {
        out.extend_from_slice(&token_first.to_le_bytes());
        out.extend_from_slice(&token_count.to_le_bytes());
        out.extend_from_slice(&(u32::from(empty)).to_le_bytes());
        Ok(())
    })?;
    Ok(out)
}

fn make_token_starts_member(tape: &crate::symbol_expansion::SymbolTape) -> Result<Vec<u8>> {
    let rows = tape.row_count();
    let mut out = Vec::with_capacity(32 + (rows as usize).saturating_mul(16));
    out.extend_from_slice(MAGIC_TOKEN_STARTS);
    out.extend_from_slice(&FORMAT_VERSION.to_le_bytes());
    out.extend_from_slice(&16u32.to_le_bytes());
    out.extend_from_slice(&tape.doc_count.to_le_bytes());
    out.extend_from_slice(&tape.token_count.to_le_bytes());
    tape.for_each_row(|d, token_first, _token_count, _empty| {
        out.extend_from_slice(&token_first.to_le_bytes());
        out.extend_from_slice(&(token_first + d).to_le_bytes());
        Ok(())
    })?;
    Ok(out)
}

fn make_c_table_member(c: &[u64], n: u64) -> Vec<u8> {
    let mut out = Vec::with_capacity(24 + c.len() * 8);
    out.extend_from_slice(MAGIC_C_TABLE);
    out.extend_from_slice(&FORMAT_VERSION.to_le_bytes());
    out.extend_from_slice(&ALPHABET.to_le_bytes());
    out.extend_from_slice(&n.to_le_bytes());
    for &v in c {
        out.extend_from_slice(&v.to_le_bytes());
    }
    out
}

fn make_sa_member(samples: &[u64], n: u64) -> Vec<u8> {
    let mut out = Vec::with_capacity(32 + samples.len() * 8);
    out.extend_from_slice(MAGIC_SA_SAMPLES);
    out.extend_from_slice(&FORMAT_VERSION.to_le_bytes());
    out.extend_from_slice(&(SA_STRIDE as u32).to_le_bytes());
    out.extend_from_slice(&n.to_le_bytes());
    out.extend_from_slice(&(samples.len() as u64).to_le_bytes());
    for &v in samples {
        out.extend_from_slice(&v.to_le_bytes());
    }
    out
}

fn make_range_dir_member(rows: &[ExecRange], n: u64) -> Vec<u8> {
    let mut out = Vec::with_capacity(32 + rows.len() * 88);
    out.extend_from_slice(MAGIC_EXEC_RANGE_DIR);
    out.extend_from_slice(&FORMAT_VERSION.to_le_bytes());
    out.extend_from_slice(&88u32.to_le_bytes());
    out.extend_from_slice(&(rows.len() as u64).to_le_bytes());
    out.extend_from_slice(&n.to_le_bytes());
    for r in rows {
        out.extend_from_slice(&r.range_index.to_le_bytes());
        out.extend_from_slice(&r.global_row_start.to_le_bytes());
        out.extend_from_slice(&r.global_row_end.to_le_bytes());
        out.extend_from_slice(&r.global_base.to_le_bytes());
        out.extend_from_slice(&r.global_run_base.to_le_bytes());
        out.extend_from_slice(&0u64.to_le_bytes());
        out.extend_from_slice(&r.carry_sha);
        out.extend_from_slice(&0u32.to_le_bytes());
        out.extend_from_slice(&0u32.to_le_bytes());
    }
    out
}

fn make_span_binding_member(s: &SpanBindingInput, doc_count: u64) -> Vec<u8> {
    let mut out = Vec::with_capacity(SPAN_BINDING_BYTES);
    out.extend_from_slice(MAGIC_SPAN_BINDING);
    out.extend_from_slice(&FORMAT_VERSION.to_le_bytes());
    out.extend_from_slice(&s.span_policy_id.to_le_bytes());
    out.extend_from_slice(&doc_count.to_le_bytes());
    for h in [
        s.tokenizer_sha256,
        s.config_sha256,
        s.vocab_sha256,
        s.raw_sha256,
        s.seps_sha256,
        s.meta_sha256,
    ] {
        out.extend_from_slice(&h);
    }
    out.extend_from_slice(&s.tier1_manifest_sha256);
    debug_assert_eq!(out.len(), SPAN_BINDING_BYTES);
    out
}

fn compute_logical_digest(
    h: &Xstk2Header,
    dir: &[(u32, u64, [u8; 32])],
) -> [u8; 32] {
    let mut buf = Vec::new();
    buf.extend_from_slice(b"XSTK2-LOGICAL-V2");
    for v in [
        h.vocab_size,
        h.content_min,
        h.content_max,
        h.sep_id,
        h.term_id,
        h.alphabet,
        h.policy_id,
        h.orientation_id,
        h.global_suffix_codec_id,
    ] {
        buf.extend_from_slice(&v.to_le_bytes());
    }
    for v in [
        h.doc_count,
        h.token_count,
        h.symbol_count,
        h.separator_count,
        h.global_terminator_count,
    ] {
        buf.extend_from_slice(&v.to_le_bytes());
    }
    for idx in [1usize, 3, 5, 7, 8, 9] {
        buf.extend_from_slice(&h.identity.to_array()[idx]);
    }
    for mid in [
        MEMBER_ID_DOCS,
        MEMBER_ID_TOKEN_STARTS,
        MEMBER_ID_GLOBAL_C_TABLE,
        MEMBER_ID_GLOBAL_WAVELET,
        MEMBER_ID_GLOBAL_SA_SAMPLES,
    ] {
        let (_, bytes, sha) = dir
            .iter()
            .find(|(id, _, _)| *id == mid)
            .expect("validated logical member set");
        buf.extend_from_slice(&mid.to_le_bytes());
        buf.extend_from_slice(&bytes.to_le_bytes());
        buf.extend_from_slice(sha);
    }
    sha256_bytes(&buf)
}

/// Exact historical sharded manifest field names refused by name in the
/// logical/index/format layer.  This is a refusal list, not a format or code path.
const REFUSED_SHARDED_MANIFEST_FIELDS: [&str; 8] = ["shard_count", "shard_dir", "shard_plan", "shard_cap", "shards", "virtual_base", "per_shard_term", "terminator_count"];

fn refuses_sharded_manifest_key(key: &str) -> bool {
    let lower = key.to_ascii_lowercase();
    REFUSED_SHARDED_MANIFEST_FIELDS.iter().any(|f| lower == *f)
}

/// Metadata of one container member (bytes and SHA-256 computed incrementally
/// from the streaming source, never from a whole-member buffer).
struct MemberMeta {
    id: u32,
    codec: u32,
    count: u64,
    bytes: u64,
    sha256: [u8; 32],
}

/// Sequential output stream over the container `.partial` file with incrementally
/// updated SHA-256 (no whole-container buffer).
struct OutStream {
    w: std::io::BufWriter<File>,
    h: sha2::Sha256,
    pos: u64,
}

impl OutStream {
    fn new(f: File) -> Self {
        Self { w: std::io::BufWriter::with_capacity(1 << 20, f), h: sha2::Sha256::new(), pos: 0 }
    }
    fn write(&mut self, b: &[u8]) -> Result<()> {
        use std::io::Write as _;
        self.w.write_all(b)?;
        self.h.update(b);
        self.pos += b.len() as u64;
        Ok(())
    }
    fn zeros(&mut self, mut n: u64) -> Result<()> {
        let z = [0u8; 4096];
        while n > 0 {
            let take = n.min(z.len() as u64) as usize;
            self.write(&z[..take])?;
            n -= take as u64;
        }
        Ok(())
    }
    fn finish(mut self) -> Result<([u8; 32], u64)> {
        use std::io::Write as _;
        self.w.flush()?;
        let f = self.w.into_inner().map_err(|e| anyhow!("{R_FOOTER}: flush failed: {e}"))?;
        f.sync_all()?;
        Ok((self.h.finalize().into(), self.pos))
    }
}

fn sha256_file_path(path: &Path) -> Result<(u64, [u8; 32])> {
    let mut f = File::open(path).with_context(|| format!("open member source {}", path.display()))?;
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

fn stream_file_into(out: &mut OutStream, path: &Path, expect_bytes: u64, expect_sha: &[u8; 32], what: &str) -> Result<()> {
    let mut f = File::open(path).with_context(|| format!("open member source {}", path.display()))?;
    let mut h = sha2::Sha256::new();
    let mut buf = vec![0u8; 1 << 20];
    let mut total = 0u64;
    loop {
        let n = f.read(&mut buf)?;
        if n == 0 {
            break;
        }
        h.update(&buf[..n]);
        out.write(&buf[..n])?;
        total += n as u64;
    }
    let sha: [u8; 32] = h.finalize().into();
    ensure!(
        total == expect_bytes && &sha == expect_sha,
        "{R_MEMBER_SHA}: streamed {what} member bytes/digest changed during pack"
    );
    Ok(())
}

fn docs_header_bytes(tape: &crate::symbol_expansion::SymbolTape) -> [u8; 32] {
    let mut h = [0u8; 32];
    h[0..8].copy_from_slice(MAGIC_DOCS);
    h[8..12].copy_from_slice(&FORMAT_VERSION.to_le_bytes());
    h[12..16].copy_from_slice(&16u32.to_le_bytes());
    h[16..24].copy_from_slice(&tape.doc_count.to_le_bytes());
    h[24..32].copy_from_slice(&tape.token_count.to_le_bytes());
    h
}

fn token_starts_header_bytes(tape: &crate::symbol_expansion::SymbolTape) -> [u8; 32] {
    let mut h = [0u8; 32];
    h[0..8].copy_from_slice(MAGIC_TOKEN_STARTS);
    h[8..12].copy_from_slice(&FORMAT_VERSION.to_le_bytes());
    h[12..16].copy_from_slice(&16u32.to_le_bytes());
    h[16..24].copy_from_slice(&tape.doc_count.to_le_bytes());
    h[24..32].copy_from_slice(&tape.token_count.to_le_bytes());
    h
}

/// Hash the docs/token-starts/counts/sep streams in one bounded pass over the
/// document rows (no whole-member buffers).
fn hash_row_members(
    tape: &crate::symbol_expansion::SymbolTape,
) -> Result<([u8; 32], [u8; 32], [u8; 32], [u8; 32])> {
    use sha2::Digest as _;
    let mut hd = sha2::Sha256::new();
    hd.update(docs_header_bytes(tape));
    let mut ht = sha2::Sha256::new();
    ht.update(token_starts_header_bytes(tape));
    let mut hc = sha2::Sha256::new();
    let mut hs = sha2::Sha256::new();
    tape.for_each_row(|d, token_first, token_count, empty| {
        let mut row = [0u8; 16];
        row[0..8].copy_from_slice(&token_first.to_le_bytes());
        row[8..12].copy_from_slice(&token_count.to_le_bytes());
        row[12..16].copy_from_slice(&(u32::from(empty)).to_le_bytes());
        hd.update(&row);
        let mut ts = [0u8; 16];
        ts[0..8].copy_from_slice(&token_first.to_le_bytes());
        ts[8..16].copy_from_slice(&(token_first + d).to_le_bytes());
        ht.update(&ts);
        hc.update(token_count.to_le_bytes());
        let sep_pos = token_first + d + u64::from(token_count);
        hs.update(sep_pos.to_le_bytes());
        Ok(())
    })?;
    Ok((hd.finalize().into(), ht.finalize().into(), hc.finalize().into(), hs.finalize().into()))
}

fn build_manifest_from_meta(
    h: &Xstk2Header,
    members: &[MemberMeta],
    req: &Xstk2WriteRequest<'_>,
    span_policy_id: u32,
    sep_positions_sha256: [u8; 32],
) -> Result<Vec<u8>> {
    let mut ids = Map::new();
    let arr = h.identity.to_array();
    for (i, name) in IDENTITY_NAMES.iter().enumerate() {
        ids.insert((*name).to_string(), json!(bytes32_to_hex(&arr[i])));
    }
    let mut receipts = Map::new();
    for m in members {
        receipts.insert(
            m.id.to_string(),
            json!({
                "bytes": m.bytes,
                "codec": m.codec,
                "count": m.count,
                "sha256": bytes32_to_hex(&m.sha256),
            }),
        );
    }
    let mut root = Map::new();
    root.insert("manifest_schema".into(), json!(MANIFEST_SCHEMA));
    root.insert("format_version".into(), json!(FORMAT_VERSION));
    root.insert("build_tool".into(), req.build_tool.clone());
    root.insert("global_suffix_codec_id".into(), json!(h.global_suffix_codec_id));
    root.insert("global_suffix_codec".into(), json!("global_bwt_wavelet_fm_v1"));
    root.insert("policy_id".into(), json!(h.policy_id));
    root.insert("policy".into(), json!(policy_name(h.policy_id)));
    root.insert("orientation_id".into(), json!(h.orientation_id));
    root.insert("orientation".into(), json!("global_reversed_complete_corpus_cyclic_bwt"));
    root.insert("input_mode_id".into(), json!(h.input_mode_id));
    root.insert("input_mode".into(), json!(input_mode_name(h.input_mode_id)));
    root.insert("hash_id".into(), json!(h.hash_id));
    root.insert("vocab_size".into(), json!(h.vocab_size));
    root.insert("content_min".into(), json!(h.content_min));
    root.insert("content_max".into(), json!(h.content_max));
    root.insert("sep_id".into(), json!(h.sep_id));
    root.insert("term_id".into(), json!(h.term_id));
    root.insert("alphabet".into(), json!(h.alphabet));
    root.insert("wavelet_levels".into(), json!(h.wavelet_levels));
    root.insert("rank_block_bits".into(), json!(h.rank_block_bits));
    root.insert("sa_stride".into(), json!(h.sa_stride));
    root.insert("doc_count".into(), json!(h.doc_count));
    root.insert("token_count".into(), json!(h.token_count));
    root.insert("symbol_count".into(), json!(h.symbol_count));
    root.insert("separator_count".into(), json!(h.separator_count));
    root.insert("global_terminator_count".into(), json!(h.global_terminator_count));
    root.insert("execution_range_count".into(), json!(h.execution_range_count));
    root.insert("identity_hashes".into(), Value::Object(ids));
    root.insert("logical_index_sha256".into(), json!(bytes32_to_hex(&h.identity.logical_index_sha256)));
    root.insert("member_receipts".into(), Value::Object(receipts));
    root.insert("span_source_policy".into(), json!(span_policy_name(span_policy_id)));
    root.insert("global_sep_positions_sha256".into(), json!(bytes32_to_hex(&sep_positions_sha256)));
    if h.execution_range_count > 0 {
        root.insert(
            "execution_range_policy".into(),
            json!({
                "execution_only": true,
                "output_invariant": true,
                "semantic_shards": false,
                "per_range_indexes": false,
                "per_range_terminators": 0,
                "kind": "contiguous_global_rank_interval_credit",
                "range_ranks": req.exec_range_ranks,
            }),
        );
    }
    for (k, v) in &req.manifest_extra {
        ensure!(
            !refuses_sharded_manifest_key(k),
            "{R_SHARD_STRUCTURE}: forbidden manifest field {k}"
        );
        ensure!(
            !root.contains_key(k),
            "{R_MANIFEST}: manifest extra key {k} collides with a required field"
        );
        root.insert(k.clone(), v.clone());
    }
    Ok(canonical_json(&Value::Object(root)).into_bytes())
}

/// Streaming container pack/publish writer: writes the complete XSTK2 container
/// directly to `out_path` (the `.partial` path) in the deterministic layout with
/// 8-byte aligned members, incrementally hashing each member and the canonical
/// logical digest. No whole-container `Vec<u8>` and no whole wavelet member copy
/// are materialised; `docs`/`token_starts` stream from the document rows and the
/// wavelet member / SA samples stream from their scratch files.
pub fn write_xstk2_file(
    req: &Xstk2WriteRequest<'_>,
    out_path: &Path,
) -> Result<Xstk2WriteSummary> {
    let tape = req.tape;
    let gi = req.global_index;
    ensure!(
        tape.alphabet == crate::symbol_expansion::TOKEN_ALPHABET,
        "{R_HEADER}: XSTK2 v2 token alphabet required"
    );
    ensure!(
        gi.c_table.len() == ALPHABET as usize + 1,
        "{R_C_TABLE}: C table length mismatch"
    );
    ensure!(
        gi.samples.n == tape.symbol_count
            && gi.samples.count == (tape.symbol_count + SA_STRIDE - 1) / SA_STRIDE,
        "{R_SA_SAMPLE}: SA sample count mismatch"
    );
    ensure!(
        gi.wavelet.n == tape.symbol_count
            && gi.wavelet.levels == WAVELET_LEVELS
            && gi.wavelet.sigma == ALPHABET,
        "{R_WAVELET}: wavelet member geometry mismatch"
    );
    // Pass 1: hash every streamed member without materialising it.
    let (docs_sha, token_starts_sha, token_counts_sha, sep_positions_sha) = hash_row_members(tape)?;
    ensure!(
        req.identity.docs_sha256 == [0u8; 32] || req.identity.docs_sha256 == docs_sha,
        "{R_IDENTITY}: docs_sha256 disagrees with global docs member"
    );
    ensure!(
        req.identity.token_counts_sha256 == [0u8; 32]
            || req.identity.token_counts_sha256 == token_counts_sha,
        "{R_IDENTITY}: token_counts_sha256 disagrees with global docs counts"
    );
    let mut identity = req.identity;
    identity.docs_sha256 = docs_sha;
    identity.token_counts_sha256 = token_counts_sha;
    let docs_bytes = 32 + tape.row_count() * 16;
    let token_starts_bytes = 32 + tape.row_count() * 16;
    let c_bytes = make_c_table_member(&gi.c_table, tape.symbol_count);
    let c_sha = sha256_bytes(&c_bytes);
    let (wavelet_file_bytes, wavelet_sha) = sha256_file_path(&gi.wavelet.path)?;
    ensure!(
        wavelet_file_bytes == gi.wavelet.bytes,
        "{R_WAVELET}: wavelet member file extent mismatch"
    );
    let (samples_file_bytes, samples_sha) = sha256_file_path(&gi.samples.path)?;
    ensure!(
        samples_file_bytes == gi.samples.bytes,
        "{R_SA_SAMPLE}: SA samples member file extent mismatch"
    );
    let range_bytes = if gi.range_count > 0 {
        Some(make_range_dir_member(&gi.ranges, tape.symbol_count))
    } else {
        None
    };
    let span_policy_id = req
        .span_binding
        .as_ref()
        .map(|s| s.span_policy_id)
        .unwrap_or(3);
    let span_bytes = if let Some(sb) = &req.span_binding {
        ensure!(
            sb.span_policy_id >= 1 && sb.span_policy_id <= 3,
            "{R_UNSUPPORTED_MEMBER}: invalid span_policy_id"
        );
        Some(make_span_binding_member(sb, tape.doc_count))
    } else {
        None
    };
    let mut metas: Vec<MemberMeta> = vec![
        MemberMeta { id: MEMBER_ID_DOCS, codec: CODEC_DOCS16, count: tape.doc_count, bytes: docs_bytes, sha256: docs_sha },
        MemberMeta { id: MEMBER_ID_TOKEN_STARTS, codec: CODEC_TOKEN_STARTS16, count: tape.doc_count, bytes: token_starts_bytes, sha256: token_starts_sha },
        MemberMeta { id: MEMBER_ID_GLOBAL_C_TABLE, codec: CODEC_GLOBAL_C_TABLE, count: u64::from(ALPHABET) + 1, bytes: c_bytes.len() as u64, sha256: c_sha },
        MemberMeta { id: MEMBER_ID_GLOBAL_WAVELET, codec: CODEC_GLOBAL_WAVELET, count: u64::from(WAVELET_LEVELS), bytes: wavelet_file_bytes, sha256: wavelet_sha },
        MemberMeta { id: MEMBER_ID_GLOBAL_SA_SAMPLES, codec: CODEC_GLOBAL_SA_SAMPLES, count: gi.samples.count, bytes: samples_file_bytes, sha256: samples_sha },
    ];
    if let Some(rb) = &range_bytes {
        metas.push(MemberMeta {
            id: MEMBER_ID_EXEC_RANGE_DIR,
            codec: CODEC_EXEC_RANGE_DIR88,
            count: gi.range_count,
            bytes: rb.len() as u64,
            sha256: sha256_bytes(rb),
        });
    }
    if let Some(sb) = &span_bytes {
        metas.push(MemberMeta {
            id: MEMBER_ID_SPAN_BINDING,
            codec: CODEC_SPAN_BINDING,
            count: 0,
            bytes: sb.len() as u64,
            sha256: sha256_bytes(sb),
        });
    }
    metas.sort_by_key(|m| m.id);
    ensure!(
        !metas.iter().any(|m| (16..=31).contains(&m.id)),
        "{R_SHARD_STRUCTURE}: legacy member id in new container"
    );
    let mut h = Xstk2Header {
        format_version: FORMAT_VERSION,
        flags: 0,
        header_bytes: HEADER_BYTES as u32,
        member_entry_bytes: MEMBER_ENTRY_BYTES as u32,
        file_bytes: 0,
        member_directory_offset: 0,
        member_count: 0,
        vocab_size: VOCAB_SIZE,
        content_min: CONTENT_MIN,
        content_max: CONTENT_MAX,
        sep_id: SEP_ID,
        term_id: TERM_ID,
        alphabet: ALPHABET,
        wavelet_levels: WAVELET_LEVELS,
        rank_block_bits: RANK_BLOCK_BITS,
        sa_stride: SA_STRIDE as u32,
        policy_id: req.policy_id,
        orientation_id: 1,
        hash_id: HASH_ID_SHA256,
        input_mode_id: req.input_mode_id,
        doc_count: tape.doc_count,
        token_count: tape.token_count,
        symbol_count: tape.symbol_count,
        separator_count: tape.separator_count,
        global_terminator_count: tape.global_terminator_count,
        execution_range_count: gi.range_count,
        identity,
        manifest_member_offset: 0,
        manifest_member_bytes: 0,
        manifest_member_sha256: [0; 32],
        global_suffix_codec_id: GLOBAL_SUFFIX_CODEC_ID,
    };
    ensure!(
        h.global_terminator_count == 1 && h.separator_count == h.doc_count,
        "{R_TERM_POLICY}: global boundary policy not satisfied"
    );
    ensure!(
        h.symbol_count == h.token_count + h.doc_count + 1,
        "{R_GLOBAL_TABLE}: symbol_count accounting mismatch"
    );
    let dir_small: Vec<(u32, u64, [u8; 32])> = metas
        .iter()
        .map(|m| (m.id, m.bytes, m.sha256))
        .collect();
    h.identity.logical_index_sha256 = compute_logical_digest(&h, &dir_small);
    let manifest_bytes = build_manifest_from_meta(&h, &metas, req, span_policy_id, sep_positions_sha)?;
    let manifest_sha = sha256_bytes(&manifest_bytes);
    metas.push(MemberMeta {
        id: MEMBER_ID_MANIFEST,
        codec: CODEC_MANIFEST_JSON,
        count: 1,
        bytes: manifest_bytes.len() as u64,
        sha256: manifest_sha,
    });
    metas.sort_by_key(|m| m.id);
    let mut dir: Vec<DirEntry> = Vec::with_capacity(metas.len());
    let mut off = HEADER_BYTES as u64;
    for m in &metas {
        dir.push(DirEntry {
            member_id: m.id,
            codec: m.codec,
            flags: 0,
            reserved: 0,
            offset: off,
            bytes: m.bytes,
            count: m.count,
            sha256: m.sha256,
        });
        off += m.bytes;
        off = align_up(off, 8);
    }
    h.member_count = dir.len() as u32;
    h.member_directory_offset = off;
    let dir_bytes = dir.len() as u64 * MEMBER_ENTRY_BYTES as u64;
    h.file_bytes = off + dir_bytes + FOOTER_BYTES as u64;
    let manifest_entry = dir
        .iter()
        .find(|e| e.member_id == MEMBER_ID_MANIFEST)
        .expect("manifest member");
    h.manifest_member_offset = manifest_entry.offset;
    h.manifest_member_bytes = manifest_entry.bytes;
    h.manifest_member_sha256 = manifest_entry.sha256;
    let mut dir_raw = Vec::with_capacity(dir.len() * MEMBER_ENTRY_BYTES);
    for e in &dir {
        put_dir_entry(&mut dir_raw, e);
    }
    let payload_checksum = sha256_bytes(&dir_raw);
    let f = OpenOptions::new()
        .create(true)
        .truncate(true)
        .read(true)
        .write(true)
        .open(out_path)
        .with_context(|| format!("token-build: create {}", out_path.display()))?;
    let mut out = OutStream::new(f);
    out.write(&h.put())?;
    for (m, e) in metas.iter().zip(dir.iter()) {
        debug_assert_eq!(out.pos, e.offset);
        match m.id {
            MEMBER_ID_MANIFEST => out.write(&manifest_bytes)?,
            MEMBER_ID_DOCS => {
                out.write(&docs_header_bytes(tape))?;
                let mut row = [0u8; 16];
                tape.for_each_row(|_d, token_first, token_count, empty| {
                    row[0..8].copy_from_slice(&token_first.to_le_bytes());
                    row[8..12].copy_from_slice(&token_count.to_le_bytes());
                    row[12..16].copy_from_slice(&(u32::from(empty)).to_le_bytes());
                    out.write(&row)?;
                    Ok(())
                })?;
            }
            MEMBER_ID_TOKEN_STARTS => {
                out.write(&token_starts_header_bytes(tape))?;
                let mut row = [0u8; 16];
                tape.for_each_row(|d, token_first, _token_count, _empty| {
                    row[0..8].copy_from_slice(&token_first.to_le_bytes());
                    row[8..16].copy_from_slice(&(token_first + d).to_le_bytes());
                    out.write(&row)?;
                    Ok(())
                })?;
            }
            MEMBER_ID_EXEC_RANGE_DIR => {
                out.write(range_bytes.as_ref().expect("range member"))?;
            }
            MEMBER_ID_SPAN_BINDING => {
                out.write(span_bytes.as_ref().expect("span member"))?;
            }
            MEMBER_ID_GLOBAL_C_TABLE => out.write(&c_bytes)?,
            MEMBER_ID_GLOBAL_WAVELET => {
                stream_file_into(&mut out, &gi.wavelet.path, m.bytes, &m.sha256, "wavelet")?;
            }
            MEMBER_ID_GLOBAL_SA_SAMPLES => {
                stream_file_into(&mut out, &gi.samples.path, m.bytes, &m.sha256, "sa_samples")?;
            }
            other => bail!("{R_UNSUPPORTED_MEMBER}: unexpected member id {other}"),
        }
        let pad = align_up(out.pos, 8) - out.pos;
        if pad > 0 {
            out.zeros(pad)?;
        }
    }
    debug_assert_eq!(out.pos, h.member_directory_offset);
    out.write(&dir_raw)?;
    let mut footer = Vec::with_capacity(FOOTER_BYTES);
    footer.extend_from_slice(MAGIC_XSTK2);
    footer.extend_from_slice(&h.member_directory_offset.to_le_bytes());
    footer.extend_from_slice(&dir_bytes.to_le_bytes());
    footer.extend_from_slice(&h.member_count.to_le_bytes());
    footer.extend_from_slice(&0u32.to_le_bytes());
    footer.extend_from_slice(&payload_checksum);
    footer.extend_from_slice(&h.file_bytes.to_le_bytes());
    out.write(&footer)?;
    ensure!(
        out.pos == h.file_bytes,
        "{R_FOOTER}: packed file extent mismatch"
    );
    let (file_sha, written) = out.finish()?;
    ensure!(written == h.file_bytes, "{R_FOOTER}: packed file extent mismatch");
    Ok(Xstk2WriteSummary {
        file_bytes: h.file_bytes,
        member_count: h.member_count,
        logical_index_sha256: h.identity.logical_index_sha256,
        docs_sha256: h.identity.docs_sha256,
        token_counts_sha256: h.identity.token_counts_sha256,
        file_sha256: file_sha,
    })
}

/// Test/small helper: stream the container to a temp file and return its bytes.
pub fn build_xstk2_bytes(req: Xstk2WriteRequest<'_>) -> Result<(Vec<u8>, Xstk2WriteSummary)> {
    let dir = tempfile::tempdir()?;
    let path = dir.path().join("container.xstk2");
    let summary = write_xstk2_file(&req, &path)?;
    let bytes = std::fs::read(&path)?;
    Ok((bytes, summary))
}

// ------------------------------------------------------------------ reader

pub struct Xstk2Index {
    header: Xstk2Header,
    manifest: Value,
    entries: Vec<DirEntry>,
    docs: Vec<Xstk2DocRow>,
    c_table: Vec<u64>,
    wavelet: WaveletGlobal,
    samples: Vec<u64>,
    span_policy: u32,
    span_hashes: Option<[[u8; 32]; 6]>,
    span_tier1: [u8; 32],
    open_ms: f64,
}

/// Exact historical sharded member/container magics refused by name; these
/// bytes are never parsed as an index (fail-closed refusal adapter only).
const REFUSED_LEGACY_SHARDED_MAGICS: [&[u8]; 6] = [b"XSTW1\0\0", b"XSTS1\0\0", b"XSTC1\0\0", b"XSTD1\0\0", b"XSHD1\0\0", b"XSTK1\0\0"];

fn legacy_magic_refused(bytes: &[u8]) -> bool {
    bytes.len() >= 7 && REFUSED_LEGACY_SHARDED_MAGICS.iter().any(|m| bytes.starts_with(m))
}

/// Exact historical XSTK1 container magic, used only to refuse it by name.
fn refused_legacy_xstk1_magic() -> [u8; 8] { let refused_xstk1_magic: [u8; 8] = *b"XSTK1\0\0\0"; refused_xstk1_magic }

fn check_sharded_member_magic(bytes: &[u8]) -> Result<()> {
    ensure!(
        !legacy_magic_refused(bytes),
        "{R_SHARD_STRUCTURE}: historical sharded XSTK1 member magic refused"
    );
    Ok(())
}

impl Xstk2Index {
    pub fn open(path: &str) -> Result<Self> {
        let t0 = Instant::now();
        let file = File::open(path).with_context(|| format!("token-index: open {path}"))?;
        let file_len = file
            .metadata()
            .with_context(|| format!("token-index: stat {path}"))?
            .len();
        // Streaming open: header, directory, member digests and the wavelet
        // member are read over bounded `pread` blocks; the whole container is
        // never materialised in one buffer, and the wavelet is parsed straight
        // into its one retained copy.
        let head_len = file_len.min(8) as usize;
        let head = read_region(&file, 0, head_len as u64)?;
        if head.len() >= 4 && &head[0..4] == b"SXI2" {
            bail!(
                "{R_FORMAT_REFUSED}: {path} is an SXI2 byte container, not an XSTK2 global token index"
            );
        }
        if head.len() >= 8 && head[0..8] == refused_legacy_xstk1_magic() {
            bail!(
                "{R_SHARDED_XSTK1}: legacy sharded XSTK1 magic refused; no read/migration/fallback"
            );
        }
        ensure!(
            file_len >= HEADER_BYTES as u64,
            "{R_TRUNCATED}: container shorter than 560 B header"
        );
        let hbytes = read_region(&file, 0, HEADER_BYTES as u64)?;
        ensure!(
            &hbytes[0..8] == MAGIC_XSTK2,
            "{R_VERSION}: bad magic; expected XSTK2"
        );
        let ver = ru32(&hbytes, 8);
        if ver == 1 {
            bail!("{R_SHARDED_XSTK1}: format_version 1 is sharded XSTK1; refused");
        }
        ensure!(ver == FORMAT_VERSION, "{R_VERSION}: format_version must be 2");
        ensure!(ru32(&hbytes, 12) == 0, "{R_VERSION}: flags must be 0 in v2");
        ensure!(
            ru32(&hbytes, 16) == HEADER_BYTES as u32,
            "{R_VERSION}: header_bytes must be 560"
        );
        ensure!(
            ru32(&hbytes, 20) == MEMBER_ENTRY_BYTES as u32,
            "{R_VERSION}: member_entry_bytes must be 72"
        );
        let h = Xstk2Header::parse(&hbytes[..HEADER_BYTES]);
        ensure!(
            ru32(&hbytes, 44) == 0 && ru32(&hbytes, 548) == 0 && ru32(&hbytes, 556) == 0,
            "{R_HEADER}: reserved header field nonzero"
        );
        ensure!(
            h.vocab_size == VOCAB_SIZE
                && h.content_min == CONTENT_MIN
                && h.content_max == CONTENT_MAX
                && h.sep_id == SEP_ID
                && h.term_id == TERM_ID
                && h.alphabet == ALPHABET,
            "{R_HEADER}: alphabet/symbol policy fields disagree with XSTK2 v2"
        );
        ensure!(
            h.wavelet_levels == WAVELET_LEVELS
                && h.rank_block_bits == RANK_BLOCK_BITS
                && h.sa_stride == SA_STRIDE as u32,
            "{R_HEADER}: wavelet/codec schema parameters disagree"
        );
        ensure!(
            h.policy_id == POLICY_ID_A3 || h.policy_id == POLICY_ID_A10,
            "{R_VERSION}: policy_id must be 1 or 2"
        );
        ensure!(
            h.hash_id == HASH_ID_SHA256,
            "{R_VERSION}: hash_id must be SHA-256 (1)"
        );
        ensure!(
            (1..=3).contains(&h.input_mode_id),
            "{R_VERSION}: input_mode_id must be 1,2,3"
        );
        ensure!(
            h.global_suffix_codec_id != 2,
            "{R_UNSUPPORTED_MEMBER}: global_suffix_codec_id=2 is a candidate not enabled"
        );
        ensure!(
            h.global_suffix_codec_id == GLOBAL_SUFFIX_CODEC_ID,
            "{R_VERSION}: global_suffix_codec_id must be 1"
        );
        ensure!(
            h.orientation_id == 1,
            "{R_HEADER}: orientation_id must match codec 1 global reversed cyclic"
        );
        ensure!(
            h.global_terminator_count == 1,
            "{R_TERM_POLICY}: global_terminator_count must be exactly 1"
        );
        ensure!(
            h.separator_count == h.doc_count,
            "{R_SEP_POLICY}: separator_count must equal doc_count"
        );
        ensure!(h.doc_count > 0, "{R_GLOBAL_TABLE}: doc_count must be nonzero");
        ensure!(
            h.symbol_count == h.token_count + h.doc_count + 1,
            "{R_GLOBAL_TABLE}: symbol_count != token_count + doc_count + 1"
        );
        ensure!(
            h.file_bytes == file_len,
            "{R_HEADER}: file_bytes disagrees with actual file size"
        );
        let dir_off = h.member_directory_offset;
        let dir_bytes = u64::from(h.member_count) * MEMBER_ENTRY_BYTES as u64;
        ensure!(
            h.member_count > 0 && h.member_count <= 64,
            "{R_FOOTER}: member_count out of range"
        );
        ensure!(
            dir_off >= HEADER_BYTES as u64
                && dir_off + dir_bytes + FOOTER_BYTES as u64 == h.file_bytes,
            "{R_FOOTER}: directory/footer extent disagrees with header"
        );
        let foff = h.file_bytes - FOOTER_BYTES as u64;
        let fbuf = read_region(&file, foff, FOOTER_BYTES as u64)?;
        ensure!(
            &fbuf[0..8] == MAGIC_XSTK2,
            "{R_FOOTER}: footer magic mismatch"
        );
        ensure!(
            ru64(&fbuf, 8) == dir_off
                && ru64(&fbuf, 16) == dir_bytes
                && ru32(&fbuf, 24) == h.member_count
                && ru32(&fbuf, 28) == 0
                && ru64(&fbuf, 64) == h.file_bytes,
            "{R_FOOTER}: footer disagrees with header"
        );
        let dir_raw = read_region(&file, dir_off, dir_bytes)?;
        let checksum = sha256_bytes(&dir_raw);
        ensure!(
            checksum == fbuf[32..64],
            "{R_FOOTER}: payload checksum over member receipts mismatch"
        );
        let mut entries: Vec<DirEntry> = Vec::with_capacity(h.member_count as usize);
        let mut prev_end = HEADER_BYTES as u64;
        let mut prev_id = 0u32;
        for i in 0..h.member_count as usize {
            let o = i * MEMBER_ENTRY_BYTES;
            let e = DirEntry {
                member_id: ru32(&dir_raw, o),
                codec: ru32(&dir_raw, o + 4),
                flags: ru32(&dir_raw, o + 8),
                reserved: ru32(&dir_raw, o + 12),
                offset: ru64(&dir_raw, o + 16),
                bytes: ru64(&dir_raw, o + 24),
                count: ru64(&dir_raw, o + 32),
                sha256: dir_raw[o + 40..o + 72].try_into().unwrap(),
            };
            if i > 0 {
                ensure!(
                    e.member_id > prev_id,
                    "{R_FOOTER}: directory not strictly sorted by member_id"
                );
            }
            prev_id = e.member_id;
            if (16..=31).contains(&e.member_id) {
                bail!(
                    "{R_SHARD_STRUCTURE}: legacy sharded member id range 16..31 refused"
                );
            }
            ensure!(
                e.flags == 0 && e.reserved == 0,
                "{R_UNSUPPORTED_MEMBER}: member entry flags/reserved nonzero"
            );
            let want_codec = match e.member_id {
                MEMBER_ID_MANIFEST => CODEC_MANIFEST_JSON,
                MEMBER_ID_DOCS => CODEC_DOCS16,
                MEMBER_ID_TOKEN_STARTS => CODEC_TOKEN_STARTS16,
                MEMBER_ID_EXEC_RANGE_DIR => CODEC_EXEC_RANGE_DIR88,
                MEMBER_ID_SPAN_BINDING => CODEC_SPAN_BINDING,
                MEMBER_ID_GLOBAL_C_TABLE => CODEC_GLOBAL_C_TABLE,
                MEMBER_ID_GLOBAL_WAVELET => CODEC_GLOBAL_WAVELET,
                MEMBER_ID_GLOBAL_SA_SAMPLES => CODEC_GLOBAL_SA_SAMPLES,
                _ => bail!(
                    "{R_UNSUPPORTED_MEMBER}: unknown member id {}",
                    e.member_id
                ),
            };
            ensure!(
                e.codec == want_codec,
                "{R_UNSUPPORTED_MEMBER}: member codec mismatch for id {}",
                e.member_id
            );
            let aligned_prev = align_up(prev_end, 8);
            ensure!(
                e.offset == aligned_prev,
                "{R_FOOTER}: member offset not packed/aligned ascending"
            );
            ensure!(
                e.offset + e.bytes <= dir_off,
                "{R_TRUNCATED}: member extends past payload region"
            );
            if e.offset > prev_end {
                ensure!(
                    region_is_zero(&file, prev_end, e.offset - prev_end)?,
                    "{R_FOOTER}: nonzero member alignment padding"
                );
            }
            prev_end = e.offset + e.bytes;
            entries.push(e);
        }
        ensure!(
            align_up(prev_end, 8) == dir_off,
            "{R_FOOTER}: trailing unlisted payload bytes"
        );
        if dir_off > prev_end {
            ensure!(
                region_is_zero(&file, prev_end, dir_off - prev_end)?,
                "{R_FOOTER}: nonzero trailing padding"
            );
        }
        // Member hashes (streamed over bounded blocks, whole-file digest order
        // preserved) and historical sharded magic refusal.
        for e in &entries {
            ensure!(
                sha256_file_region(&file, e.offset, e.bytes)? == e.sha256,
                "{R_MEMBER_SHA}: member sha256 mismatch id {}",
                e.member_id
            );
            let first = read_region(&file, e.offset, e.bytes.min(8))?;
            check_sharded_member_magic(&first)?;
        }
        let entry_of = |id: u32| -> Result<&DirEntry> {
            entries
                .iter()
                .find(|e| e.member_id == id)
                .ok_or_else(|| anyhow!("{R_UNSUPPORTED_MEMBER}: required member missing id {id}"))
        };
        let member = |id: u32| -> Result<Vec<u8>> {
            let e = entry_of(id)?;
            read_region(&file, e.offset, e.bytes)
        };
        for id in [
            MEMBER_ID_MANIFEST,
            MEMBER_ID_DOCS,
            MEMBER_ID_TOKEN_STARTS,
            MEMBER_ID_GLOBAL_C_TABLE,
            MEMBER_ID_GLOBAL_WAVELET,
            MEMBER_ID_GLOBAL_SA_SAMPLES,
        ] {
            entry_of(id)?;
        }
        if h.execution_range_count > 0 {
            entry_of(MEMBER_ID_EXEC_RANGE_DIR)?;
        } else {
            ensure!(
                !entries.iter().any(|e| e.member_id == MEMBER_ID_EXEC_RANGE_DIR),
                "{R_RANGE_DIR}: exec_range_dir present but execution_range_count == 0"
            );
        }
        let manifest_entry = entry_of(MEMBER_ID_MANIFEST)?;
        ensure!(
            h.manifest_member_offset == manifest_entry.offset
                && h.manifest_member_bytes == manifest_entry.bytes
                && h.manifest_member_sha256 == manifest_entry.sha256,
            "{R_MANIFEST}: header manifest receipt disagrees with directory"
        );
        ensure!(
            h.identity.docs_sha256 == entry_of(MEMBER_ID_DOCS)?.sha256,
            "{R_IDENTITY}: header docs_sha256 disagrees with docs member sha256"
        );
        // ---- docs table
        let mut docs = Vec::new();
        {
            let bv = member(MEMBER_ID_DOCS)?;
            let b = bv.as_slice();
            ensure!(b.len() >= 32, "{R_GLOBAL_TABLE}: docs member too short");
            ensure!(
                &b[0..8] == MAGIC_DOCS,
                "{R_GLOBAL_TABLE}: bad docs member magic"
            );
            let v = ru32(b, 8);
            if v == 1 {
                bail!("{R_SHARDED_XSTK1}: docs member version 1 is sharded XSTK1");
            }
            ensure!(v == FORMAT_VERSION, "{R_VERSION}: docs member version");
            ensure!(ru32(b, 12) == 16, "{R_GLOBAL_TABLE}: docs row_bytes must be 16");
            let dc = ru64(b, 16);
            let tc = ru64(b, 24);
            ensure!(
                dc == h.doc_count && tc == h.token_count,
                "{R_GLOBAL_TABLE}: docs header counts mismatch"
            );
            ensure!(
                b.len() as u64 == 32 + dc * 16,
                "{R_GLOBAL_TABLE}: docs member extent"
            );
            let mut expect_first = 0u64;
            let mut sum = 0u64;
            let mut counts_bytes = Vec::with_capacity(dc as usize * 4);
            for d in 0..dc {
                let o = 32 + d as usize * 16;
                let token_first = ru64(b, o);
                let cnt = ru32(b, o + 8);
                let fl = ru32(b, o + 12);
                ensure!(
                    token_first == expect_first,
                    "{R_GLOBAL_TABLE}: docs token_first not tiled"
                );
                ensure!(
                    fl & !1u32 == 0,
                    "{R_GLOBAL_TABLE}: docs flags other bits nonzero"
                );
                ensure!(
                    ((fl & 1) != 0) == (cnt == 0),
                    "{R_GLOBAL_TABLE}: docs empty flag disagrees with count"
                );
                docs.push(Xstk2DocRow {
                    token_first_global: token_first,
                    token_count: cnt,
                    empty: cnt == 0,
                    content_start: 0,
                    content_end: 0,
                    sep_pos: 0,
                });
                counts_bytes.extend_from_slice(&cnt.to_le_bytes());
                expect_first += u64::from(cnt);
                sum += u64::from(cnt);
            }
            ensure!(
                sum == h.token_count,
                "{R_GLOBAL_TABLE}: docs token sum != token_count"
            );
            ensure!(
                sha256_bytes(&counts_bytes) == h.identity.token_counts_sha256,
                "{R_IDENTITY}: token_counts_sha256 disagrees with docs token counts"
            );
        }
        // ---- token_starts table
        let sep_positions_sha: [u8; 32];
        {
            let bv = member(MEMBER_ID_TOKEN_STARTS)?;
            let b = bv.as_slice();
            ensure!(
                b.len() >= 32,
                "{R_GLOBAL_TABLE}: token_starts member too short"
            );
            ensure!(
                &b[0..8] != MAGIC_EXEC_RANGE_DIR && !legacy_magic_refused(b),
                "{R_SHARD_STRUCTURE}: shard directory magic where token_starts belongs (refused)"
            );
            ensure!(
                &b[0..8] == MAGIC_TOKEN_STARTS,
                "{R_GLOBAL_TABLE}: bad token_starts magic"
            );
            let v = ru32(b, 8);
            if v == 1 {
                bail!("{R_SHARDED_XSTK1}: token_starts version 1");
            }
            ensure!(v == FORMAT_VERSION, "{R_VERSION}: token_starts member version");
            ensure!(
                ru32(b, 12) == 16,
                "{R_GLOBAL_TABLE}: token_starts row_bytes must be 16"
            );
            let dc = ru64(b, 16);
            let tc = ru64(b, 24);
            ensure!(
                dc == h.doc_count && tc == h.token_count,
                "{R_GLOBAL_TABLE}: token_starts header counts mismatch"
            );
            ensure!(
                b.len() as u64 == 32 + dc * 16,
                "{R_GLOBAL_TABLE}: token_starts member extent"
            );
            let mut expect_v = 0u64;
            let mut seps_bytes = Vec::with_capacity(dc as usize * 8);
            for d in 0..dc as usize {
                let o = 32 + d * 16;
                let tf = ru64(b, o);
                let vs = ru64(b, o + 8);
                ensure!(
                    tf == docs[d].token_first_global,
                    "{R_GLOBAL_TABLE}: token_starts token_first disagrees with docs"
                );
                ensure!(
                    vs == tf + d as u64,
                    "{R_GLOBAL_TABLE}: virtual_start_global != token_first_global + doc_id"
                );
                ensure!(
                    vs == expect_v,
                    "{R_GLOBAL_TABLE}: token_starts rows do not tile virtual axis"
                );
                let cnt = u64::from(docs[d].token_count);
                ensure!(
                    vs + cnt + 1 <= h.symbol_count,
                    "{R_GLOBAL_TABLE}: token_starts overruns symbol_count"
                );
                docs[d].content_start = vs;
                docs[d].content_end = vs + cnt;
                docs[d].sep_pos = vs + cnt;
                expect_v = vs + cnt + 1;
                seps_bytes.extend_from_slice(&(vs + cnt).to_le_bytes());
            }
            ensure!(
                expect_v == h.symbol_count - 1,
                "{R_GLOBAL_TABLE}: token_starts final virtual position != TERM position"
            );
            ensure!(
                docs.last().unwrap().content_end == h.symbol_count - 2,
                "{R_TERM_POLICY}: final SEP/TERM placement invalid"
            );
            // Header identity seps_sha256 binds the local docs-map/Tier-1
            // input identity; the global SEP-position table digest is recorded
            // and validated in the manifest.
            sep_positions_sha = sha256_bytes(&seps_bytes);
        }
        // ---- C table
        let mut c_table = Vec::new();
        {
            let bv = member(MEMBER_ID_GLOBAL_C_TABLE)?;
            let b = bv.as_slice();
            ensure!(b.len() >= 24, "{R_C_TABLE}: C table member too short");
            ensure!(
                &b[0..8] == MAGIC_C_TABLE,
                "{R_C_TABLE}: bad C table magic"
            );
            let v = ru32(b, 8);
            if v == 1 {
                bail!("{R_SHARDED_XSTK1}: C table version 1");
            }
            ensure!(v == FORMAT_VERSION, "{R_VERSION}: C table member version");
            ensure!(
                ru32(b, 12) == ALPHABET,
                "{R_C_TABLE}: C table sigma must be 100280"
            );
            ensure!(
                ru64(b, 16) == h.symbol_count,
                "{R_C_TABLE}: C table symbol_count mismatch"
            );
            ensure!(
                b.len() as u64 == 24 + (u64::from(ALPHABET) + 1) * 8,
                "{R_C_TABLE}: C table extent"
            );
            c_table.reserve(ALPHABET as usize + 1);
            for i in 0..=ALPHABET as usize {
                c_table.push(ru64(b, 24 + 8 * i));
            }
            ensure!(
                c_table[0] == 0 && c_table[ALPHABET as usize] == h.symbol_count,
                "{R_C_TABLE}: C table bounds"
            );
            for s in 0..ALPHABET as usize {
                ensure!(
                    c_table[s] <= c_table[s + 1],
                    "{R_C_TABLE}: C table not monotone"
                );
            }
            ensure!(
                c_table[TERM_ID as usize + 1] - c_table[TERM_ID as usize] == 1,
                "{R_TERM_POLICY}: C table TERM frequency != 1"
            );
            ensure!(
                c_table[SEP_ID as usize + 1] - c_table[SEP_ID as usize] == h.doc_count,
                "{R_SEP_POLICY}: C table SEP frequency != doc_count"
            );
            ensure!(
                c_table[CONTENT_MAX as usize + 1] - c_table[0] == h.token_count,
                "{R_C_TABLE}: C table content frequency != token_count"
            );
        }
        // ---- wavelet (streamed directly from the container file region)
        let we = entry_of(MEMBER_ID_GLOBAL_WAVELET)?;
        let wavelet = WaveletGlobal::from_file_region(
            &file,
            we.offset,
            we.bytes,
            crate::symbol_expansion::TOKEN_ALPHABET,
        )?;
        ensure!(
            wavelet.n == h.symbol_count,
            "{R_WAVELET}: wavelet symbol_count mismatch"
        );
        {
            let mut steps = 0u64;
            let hist = wavelet.histogram(0, h.symbol_count, &mut steps);
            let mut sum = 0u64;
            for (&sym, &cnt) in &hist {
                ensure!(
                    sym < ALPHABET,
                    "{R_WAVELET}: wavelet histogram symbol outside alphabet"
                );
                ensure!(
                    c_table[sym as usize + 1] - c_table[sym as usize] == cnt,
                    "{R_C_TABLE}: C table disagrees with global BWT frequencies"
                );
                sum += cnt;
            }
            ensure!(
                sum == h.symbol_count,
                "{R_C_TABLE}: wavelet histogram total != symbol_count"
            );
        }
        // ---- SA samples
        let mut samples = Vec::new();
        {
            let bv = member(MEMBER_ID_GLOBAL_SA_SAMPLES)?;
            let b = bv.as_slice();
            ensure!(b.len() >= 32, "{R_SA_SAMPLE}: SA samples member too short");
            ensure!(
                &b[0..8] == MAGIC_SA_SAMPLES,
                "{R_SA_SAMPLE}: bad SA samples magic"
            );
            let v = ru32(b, 8);
            if v == 1 {
                bail!("{R_SHARDED_XSTK1}: SA samples version 1");
            }
            ensure!(v == FORMAT_VERSION, "{R_VERSION}: SA samples member version");
            ensure!(
                ru32(b, 12) as u64 == SA_STRIDE,
                "{R_SA_SAMPLE}: SA stride must be 64"
            );
            let n = ru64(b, 16);
            let cnt = ru64(b, 24);
            let want_cnt = (h.symbol_count + SA_STRIDE - 1) / SA_STRIDE;
            ensure!(
                n == h.symbol_count && cnt == want_cnt,
                "{R_SA_SAMPLE}: SA samples count/symbol mismatch"
            );
            ensure!(
                b.len() as u64 == 32 + cnt * 8,
                "{R_SA_SAMPLE}: SA samples extent"
            );
            samples.reserve(cnt as usize);
            let mut seen = vec![0u8; ((h.symbol_count + 7) / 8) as usize];
            for k in 0..cnt as usize {
                let s = ru64(b, 32 + 8 * k);
                ensure!(
                    s < h.symbol_count,
                    "{R_SA_SAMPLE}: SA sample >= symbol_count"
                );
                let byte = &mut seen[(s >> 3) as usize];
                let mask = 1u8 << (s & 7);
                ensure!(
                    (*byte & mask) == 0,
                    "{R_SA_SAMPLE}: duplicate SA sample position"
                );
                *byte |= mask;
                samples.push(s);
            }
        }
        // ---- optional exec_range_dir (never read by query)
        if h.execution_range_count > 0 {
            let bv = member(MEMBER_ID_EXEC_RANGE_DIR)?;
            let b = bv.as_slice();
            ensure!(b.len() >= 32, "{R_RANGE_DIR}: exec_range_dir too short");
            ensure!(
                &b[0..8] == MAGIC_EXEC_RANGE_DIR,
                "{R_RANGE_DIR}: bad exec_range_dir magic"
            );
            let v = ru32(b, 8);
            if v == 1 {
                bail!("{R_SHARDED_XSTK1}: exec_range_dir version 1");
            }
            ensure!(v == FORMAT_VERSION, "{R_VERSION}: exec_range_dir version");
            ensure!(
                ru32(b, 12) == 88,
                "{R_RANGE_DIR}: exec_range_dir row_bytes must be 88"
            );
            let rc = ru64(b, 16);
            let n = ru64(b, 24);
            ensure!(
                rc == h.execution_range_count && n == h.symbol_count,
                "{R_RANGE_DIR}: exec_range_dir count/symbol mismatch"
            );
            ensure!(
                b.len() as u64 == 32 + rc * 88,
                "{R_RANGE_DIR}: exec_range_dir extent"
            );
            let mut expect = 0u64;
            for r in 0..rc {
                let o = 32 + r as usize * 88;
                let range_index = ru64(b, o);
                let start = ru64(b, o + 8);
                let end = ru64(b, o + 16);
                let base = ru64(b, o + 24);
                let run_base = ru64(b, o + 32);
                let reserved0 = ru64(b, o + 40);
                let carry: [u8; 32] = b[o + 48..o + 80].try_into().unwrap();
                let flags = ru32(b, o + 80);
                let reserved1 = ru32(b, o + 84);
                ensure!(range_index == r, "{R_RANGE_DIR}: range_index not sequential");
                ensure!(
                    start == expect,
                    "{R_RANGE_DIR}: ranges do not tile globally from 0"
                );
                ensure!(
                    end > start,
                    "{R_RANGE_DIR}: empty/inverted range"
                );
                ensure!(
                    end <= h.symbol_count,
                    "{R_RANGE_DIR}: range end past symbol_count"
                );
                ensure!(
                    base == start,
                    "{R_RANGE_DIR}: global_base != global_row_start"
                );
                let want_run = (start + SA_STRIDE - 1) / SA_STRIDE;
                ensure!(
                    run_base == want_run,
                    "{R_RANGE_DIR}: global_run_base != global SA sample base"
                );
                ensure!(
                    reserved0 == 0 && flags == 0 && reserved1 == 0,
                    "{R_RANGE_DIR}: range row flags/reserved nonzero"
                );
                ensure!(
                    carry != [0u8; 32],
                    "{R_RANGE_DIR}: range carry digest zero"
                );
                expect = end;
            }
            ensure!(
                expect == h.symbol_count,
                "{R_RANGE_DIR}: ranges do not cover [0,symbol_count)"
            );
        }
        // ---- optional span_binding (248 B exact)
        let mut span_policy = 3u32;
        let mut span_hashes: Option<[[u8; 32]; 6]> = None;
        let mut span_tier1 = [0u8; 32];
        if entries.iter().any(|e| e.member_id == MEMBER_ID_SPAN_BINDING) {
            let bv = member(MEMBER_ID_SPAN_BINDING)?;
            let b = bv.as_slice();
            ensure!(
                !b.starts_with(b"XSPB1\0\0"),
                "{R_VERSION}: span_binding version 1 refused"
            );
            ensure!(
                b.len() >= SPAN_BINDING_BYTES,
                "{R_UNSUPPORTED_MEMBER}: span_binding member too short"
            );
            ensure!(
                &b[0..8] == MAGIC_SPAN_BINDING,
                "{R_UNSUPPORTED_MEMBER}: bad span_binding magic"
            );
            ensure!(
                ru32(b, 8) == FORMAT_VERSION,
                "{R_VERSION}: span_binding version"
            );
            ensure!(
                b.len() == SPAN_BINDING_BYTES,
                "{R_UNSUPPORTED_MEMBER}: span_binding extent (field list requires 248 B)"
            );
            span_policy = ru32(b, 12);
            ensure!(
                (1..=3).contains(&span_policy),
                "{R_UNSUPPORTED_MEMBER}: span_policy_id invalid"
            );
            ensure!(
                ru64(b, 16) == h.doc_count,
                "{R_UNSUPPORTED_MEMBER}: span_binding doc_count mismatch"
            );
            let mut hashes = [[0u8; 32]; 6];
            for i in 0..6 {
                hashes[i].copy_from_slice(&b[24 + 32 * i..24 + 32 * (i + 1)]);
            }
            span_tier1.copy_from_slice(&b[24 + 6 * 32..24 + 7 * 32]);
            if span_policy == 1 || span_policy == 2 {
                ensure!(
                    hashes[0] == h.identity.tokenizer_sha256,
                    "{R_IDENTITY}: span_binding tokenizer hash mismatch"
                );
                ensure!(
                    hashes[3] == h.identity.raw_sha256,
                    "{R_IDENTITY}: span_binding raw hash mismatch"
                );
                ensure!(
                    hashes[4] == h.identity.seps_sha256,
                    "{R_IDENTITY}: span_binding seps hash mismatch"
                );
                ensure!(
                    hashes[0] != [0; 32]
                        && hashes[1] != [0; 32]
                        && hashes[2] != [0; 32]
                        && hashes[3] != [0; 32],
                    "{R_IDENTITY}: span_binding required hash is zero"
                );
            }
            ensure!(
                span_policy != 2
                    || span_tier1 == [0; 32]
                    || h.identity.tier1_manifest_sha256 == [0; 32]
                    || span_tier1 == h.identity.tier1_manifest_sha256,
                "{R_IDENTITY}: span_binding tier1 manifest hash mismatch"
            );
            span_hashes = Some(hashes);
        }
        // ---- manifest agreement
        let manifest: Value = {
            let bv = member(MEMBER_ID_MANIFEST)?;
            let b = bv.as_slice();
            let text = std::str::from_utf8(b)
                .map_err(|_| anyhow!("{R_MANIFEST}: manifest is not UTF-8"))?;
            serde_json::from_str(text)
                .map_err(|e| anyhow!("{R_MANIFEST}: manifest JSON parse failed: {e}"))?
        };
        let obj = manifest
            .as_object()
            .ok_or_else(|| anyhow!("{R_MANIFEST}: manifest is not an object"))?;
        let need_str = |k: &str| -> Result<&str> {
            obj.get(k)
                .and_then(Value::as_str)
                .ok_or_else(|| anyhow!("{R_MANIFEST}: manifest missing string {k}"))
        };
        let need_num = |k: &str| -> Result<u64> {
            obj.get(k)
                .and_then(Value::as_u64)
                .ok_or_else(|| anyhow!("{R_MANIFEST}: manifest missing number {k}"))
        };
        ensure!(
            need_str("manifest_schema")? == MANIFEST_SCHEMA,
            "{R_MANIFEST}: manifest_schema must be {MANIFEST_SCHEMA}"
        );
        ensure!(
            need_num("format_version")? == u64::from(FORMAT_VERSION),
            "{R_MANIFEST}: manifest format_version"
        );
        ensure!(
            need_num("global_suffix_codec_id")? == u64::from(h.global_suffix_codec_id)
                && need_num("policy_id")? == u64::from(h.policy_id)
                && need_num("orientation_id")? == u64::from(h.orientation_id)
                && need_num("input_mode_id")? == u64::from(h.input_mode_id)
                && need_num("hash_id")? == u64::from(h.hash_id),
            "{R_MANIFEST}: manifest id fields disagree with header"
        );
        ensure!(
            need_num("vocab_size")? == u64::from(h.vocab_size)
                && need_num("content_min")? == u64::from(h.content_min)
                && need_num("content_max")? == u64::from(h.content_max)
                && need_num("sep_id")? == u64::from(h.sep_id)
                && need_num("term_id")? == u64::from(h.term_id)
                && need_num("alphabet")? == u64::from(h.alphabet),
            "{R_MANIFEST}: manifest symbol policy disagrees with header"
        );
        ensure!(
            need_num("wavelet_levels")? == u64::from(h.wavelet_levels)
                && need_num("rank_block_bits")? == u64::from(h.rank_block_bits)
                && need_num("sa_stride")? == u64::from(h.sa_stride),
            "{R_MANIFEST}: manifest codec parameters disagree with header"
        );
        ensure!(
            need_num("doc_count")? == h.doc_count
                && need_num("token_count")? == h.token_count
                && need_num("symbol_count")? == h.symbol_count
                && need_num("separator_count")? == h.separator_count
                && need_num("global_terminator_count")? == h.global_terminator_count
                && need_num("execution_range_count")? == h.execution_range_count,
            "{R_MANIFEST}: manifest counts disagree with header"
        );
        ensure!(
            need_str("span_source_policy")? == span_policy_name(span_policy),
            "{R_MANIFEST}: manifest span_source_policy disagrees with span_binding"
        );
        for k in obj.keys() {
            ensure!(
                !refuses_sharded_manifest_key(k),
                "{R_SHARD_STRUCTURE}: forbidden sharded manifest field {k}"
            );
        }
        if h.execution_range_count > 0 {
            let erp = obj
                .get("execution_range_policy")
                .and_then(Value::as_object)
                .ok_or_else(|| anyhow!("{R_RANGE_DIR}: manifest execution_range_policy missing"))?;
            let get_bool = |k: &str| -> Result<bool> {
                erp.get(k)
                    .and_then(Value::as_bool)
                    .ok_or_else(|| anyhow!("{R_RANGE_DIR}: execution_range_policy missing {k}"))
            };
            ensure!(
                get_bool("execution_only")?
                    && get_bool("output_invariant")?
                    && !get_bool("semantic_shards")?
                    && !get_bool("per_range_indexes")?,
                "{R_RANGE_DIR}: manifest execution_range_policy violates execution-only global rules"
            );
            ensure!(
                erp.get("per_range_terminators").and_then(Value::as_u64) == Some(0),
                "{R_RANGE_DIR}: manifest per_range_terminators must be 0"
            );
        } else {
            ensure!(
                obj.get("execution_range_policy").is_none(),
                "{R_RANGE_DIR}: execution_range_policy present without exec_range_dir"
            );
        }
        let ids_map = obj
            .get("identity_hashes")
            .and_then(Value::as_object)
            .ok_or_else(|| anyhow!("{R_MANIFEST}: manifest identity_hashes missing"))?;
        let id_arr = h.identity.to_array();
        for (i, name) in IDENTITY_NAMES.iter().enumerate() {
            let v = ids_map
                .get(*name)
                .and_then(Value::as_str)
                .ok_or_else(|| anyhow!("{R_MANIFEST}: manifest identity missing {name}"))?;
            ensure!(
                hex_to_bytes32(v, name)? == id_arr[i],
                "{R_IDENTITY}: manifest identity_hashes.{name} disagrees with header"
            );
        }
        if let Some(v) = manifest.get("global_sep_positions_sha256").and_then(Value::as_str) {
            ensure!(
                hex_to_bytes32(v, "global_sep_positions_sha256")? == sep_positions_sha,
                "{R_GLOBAL_TABLE}: global SEP-position table digest mismatch"
            );
        }
        let lid = need_str("logical_index_sha256")?;
        ensure!(
            hex_to_bytes32(lid, "logical_index_sha256")? == h.identity.logical_index_sha256,
            "{R_IDENTITY}: manifest logical_index_sha256 disagrees with header"
        );
        let receipts = obj
            .get("member_receipts")
            .and_then(Value::as_object)
            .ok_or_else(|| anyhow!("{R_MANIFEST}: manifest member_receipts missing"))?;
        ensure!(
            receipts.len() + 1 == entries.len(),
            "{R_MANIFEST}: manifest member_receipts count must exclude manifest itself"
        );
        for e in &entries {
            if e.member_id == MEMBER_ID_MANIFEST {
                continue;
            }
            let r = receipts
                .get(&e.member_id.to_string())
                .and_then(Value::as_object)
                .ok_or_else(|| anyhow!("{R_MANIFEST}: manifest missing receipt for member {}", e.member_id))?;
            ensure!(
                r.get("bytes").and_then(Value::as_u64) == Some(e.bytes)
                    && r.get("codec").and_then(Value::as_u64) == Some(u64::from(e.codec))
                    && r.get("count").and_then(Value::as_u64) == Some(e.count)
                    && r.get("sha256")
                        .and_then(Value::as_str)
                        .and_then(|s| hex_to_bytes32(s, "receipt").ok())
                        == Some(e.sha256),
                "{R_MANIFEST}: manifest receipt disagrees with directory for member {}",
                e.member_id
            );
        }
        // ---- canonical logical digest
        let dir_small: Vec<(u32, u64, [u8; 32])> = entries
            .iter()
            .map(|e| (e.member_id, e.bytes, e.sha256))
            .collect();
        let logical = compute_logical_digest(&h, &dir_small);
        ensure!(
            logical == h.identity.logical_index_sha256,
            "{R_LOGICAL_DIGEST}: computed logical_index_sha256 disagrees with header"
        );
        let open_ms = t0.elapsed().as_secs_f64() * 1e3;
        Ok(Self {
            header: h,
            manifest,
            entries,
            docs,
            c_table,
            wavelet,
            samples,
            span_policy,
            span_hashes,
            span_tier1,
            open_ms,
        })
    }

    pub fn header(&self) -> &Xstk2Header {
        &self.header
    }

    pub fn manifest(&self) -> &Value {
        &self.manifest
    }

    pub fn open_ms(&self) -> f64 {
        self.open_ms
    }

    pub fn vocab_size(&self) -> u64 {
        u64::from(self.header.vocab_size)
    }

    pub fn doc_count(&self) -> u64 {
        self.header.doc_count
    }

    pub fn token_count(&self) -> u64 {
        self.header.token_count
    }

    pub fn symbol_count(&self) -> u64 {
        self.header.symbol_count
    }

    pub fn span_policy(&self) -> u32 {
        self.span_policy
    }

    pub fn span_hashes(&self) -> Option<&[[u8; 32]; 6]> {
        self.span_hashes.as_ref()
    }

    pub fn span_tier1_sha256(&self) -> [u8; 32] {
        self.span_tier1
    }

    pub fn has_span_binding(&self) -> bool {
        self.span_hashes.is_some()
    }

    pub fn is_direct_binding(&self) -> bool {
        self.header.identity.tier1_manifest_sha256 == [0u8; 32]
            && self.manifest.get("direct_binding").is_some_and(|v| !v.is_null())
    }

    pub fn doc_row(&self, doc_id: u64) -> Result<Xstk2DocRow> {
        self.docs
            .get(doc_id as usize)
            .cloned()
            .ok_or_else(|| anyhow!("{R_QUERY_INCONSISTENT}: doc_id {doc_id} outside global docs table"))
    }

    pub fn validate_identity(&self, tier1: &Tier1) -> Result<()> {
        let h = &self.header;
        let cmp = |field: &str, got: [u8; 32], want: &str| -> Result<()> {
            let got_hex = bytes32_to_hex(&got);
            ensure!(
                got_hex == want,
                "{R_IDENTITY}: {field} index {got_hex} != tier1 {want}"
            );
            Ok(())
        };
        cmp("tier1_manifest_sha256", h.identity.tier1_manifest_sha256, tier1.manifest_sha256())?;
        cmp("tokenizer_sha256", h.identity.tokenizer_sha256, tier1.tokenizer_sha256())?;
        if h.identity.container_sha256 != [0u8; 32] {
            cmp("container_sha256", h.identity.container_sha256, tier1.container_sha256())?;
        }
        cmp("raw_sha256", h.identity.raw_sha256, tier1.raw_sha256())?;
        cmp("m15_sha256", h.identity.m15_sha256, tier1.m15_sha256())?;
        cmp("seps_sha256", h.identity.seps_sha256, tier1.seps_sha256())?;
        match tier1.meta_sha256() {
            None => ensure!(
                h.identity.meta_sha256 == [0u8; 32],
                "{R_IDENTITY}: index metasha nonzero but tier1 meta null"
            ),
            Some(s) => cmp("meta_sha256", h.identity.meta_sha256, s)?,
        }
        cmp(
            "token_id_stream_sha256",
            h.identity.token_id_stream_sha256,
            tier1.token_id_stream_sha256(),
        )?;
        cmp(
            "token_counts_sha256",
            h.identity.token_counts_sha256,
            tier1.token_counts_sha256(),
        )?;
        let want_policy = policy_id_from_name(tier1.policy_name())?;
        ensure!(
            h.policy_id == want_policy
                && self.manifest.get("policy").and_then(Value::as_str) == Some(tier1.policy_name())
                && u64::from(h.vocab_size) == tier1.vocab_size()
                && h.doc_count == tier1.n_docs()
                && h.token_count == tier1.total_tokens()
                && h.separator_count == h.doc_count
                && h.global_terminator_count == 1
                && h.symbol_count == h.token_count + h.doc_count + 1,
            "{R_IDENTITY}: identity binding disagrees with optional Tier-1 sidecar"
        );
        ensure!(
            self.manifest
                .get("tokenizer")
                .and_then(|t| t.get("sha256"))
                .and_then(Value::as_str)
                == Some(tier1.tokenizer_sha256()),
            "{R_IDENTITY}: manifest tokenizer sha disagrees with tier1"
        );
        Ok(())
    }

    pub fn validate_sidecar_compat(&self, tier1: &Tier1) -> Result<()> {
        let h = &self.header;
        if h.identity.tier1_manifest_sha256 != [0u8; 32] {
            return self.validate_identity(tier1);
        }
        let cmp = |field: &str, got: [u8; 32], want: &str| -> Result<()> {
            let got_hex = bytes32_to_hex(&got);
            ensure!(
                got_hex == want,
                "{R_IDENTITY}: {field} index {got_hex} != tier1 {want}"
            );
            Ok(())
        };
        cmp("tokenizer_sha256", h.identity.tokenizer_sha256, tier1.tokenizer_sha256())?;
        if h.identity.container_sha256 != [0u8; 32] {
            cmp("container_sha256", h.identity.container_sha256, tier1.container_sha256())?;
        }
        cmp("raw_sha256", h.identity.raw_sha256, tier1.raw_sha256())?;
        cmp("seps_sha256", h.identity.seps_sha256, tier1.seps_sha256())?;
        match tier1.meta_sha256() {
            None => ensure!(
                h.identity.meta_sha256 == [0u8; 32],
                "{R_IDENTITY}: index metasha nonzero but tier1 meta null"
            ),
            Some(s) => cmp("meta_sha256", h.identity.meta_sha256, s)?,
        }
        cmp(
            "token_id_stream_sha256",
            h.identity.token_id_stream_sha256,
            tier1.token_id_stream_sha256(),
        )?;
        cmp(
            "token_counts_sha256",
            h.identity.token_counts_sha256,
            tier1.token_counts_sha256(),
        )?;
        ensure!(
            h.policy_id == policy_id_from_name(tier1.policy_name())?
                && self.manifest.get("policy").and_then(Value::as_str) == Some(tier1.policy_name())
                && u64::from(h.vocab_size) == tier1.vocab_size()
                && h.doc_count == tier1.n_docs()
                && h.token_count == tier1.total_tokens(),
            "{R_IDENTITY}: direct index binding disagrees with optional Tier-1 sidecar"
        );
        Ok(())
    }

    /// Root interval `[0,N)` for the empty context. Extending this interval by
    /// a token performs one FM step; this is the shared symbol-engine primitive
    /// used by both `search` and the consult online pointers.
    pub fn root_interval(&self) -> (u64, u64) {
        (0, self.header.symbol_count)
    }

    /// Append one token to a context interval (the generic global symbol-engine
    /// FM step). Returns `(new_lo, new_hi, wavelet_rank_steps)`. The token must
    /// be inside the index alphabet; callers that require content-only patterns
    /// validate SEP/TERM before calling.
    pub fn extend_interval(&self, lo: u64, hi: u64, token: u32) -> Result<(u64, u64, u64)> {
        let n = self.header.symbol_count;
        ensure!(
            lo <= hi && hi <= n,
            "{R_QUERY_INCONSISTENT}: context interval [{lo},{hi}) outside symbol_count {n}"
        );
        ensure!(
            (token as usize) < self.c_table.len(),
            "{R_C_TABLE}: symbol {token} outside global C table"
        );
        let mut steps = 0u64;
        let c = self.c_table[token as usize];
        let rlo = self.wavelet.rank_symbol(token, lo, &mut steps);
        let rhi = self.wavelet.rank_symbol(token, hi, &mut steps);
        let nlo = c + rlo;
        let nhi = c + rhi;
        ensure!(
            nlo <= nhi && nhi <= n,
            "{R_QUERY_INCONSISTENT}: extended interval [{nlo},{nhi}) outside symbol_count {n}"
        );
        Ok((nlo, nhi, steps))
    }

    /// Exact next-symbol branch histogram at an existing global interval. This
    /// is the one generic symbol answer for byte/token alphabets; XSTK2 fixes
    /// the token global policy (SEP = document end, one global TERM never in a
    /// histogram, no crossing document boundary for content-only contexts).
    pub fn query_interval(&self, lo: u64, hi: u64) -> Result<Xstk2Query> {
        let n = self.header.symbol_count;
        ensure!(
            lo <= hi && hi <= n,
            "{R_QUERY_INCONSISTENT}: interval [{lo},{hi}) outside symbol_count {n}"
        );
        let support = hi - lo;
        if support == 0 {
            return Ok(Xstk2Query {
                status: "OFF_CORPUS",
                raw_support: 0,
                content_support: 0,
                sep_count: 0,
                histogram: BTreeMap::new(),
                distinct_symbols: 0,
                wavelet_rank_steps: 0,
                lo: 0,
                hi: 0,
            });
        }
        let mut steps = 0u64;
        let histogram = self.wavelet.histogram(lo, hi, &mut steps);
        let mut hist_sum = 0u64;
        let mut content_support = 0u64;
        let mut sep_count = 0u64;
        for (&sym, &cnt) in &histogram {
            ensure!(cnt > 0, "{R_QUERY_INCONSISTENT}: zero histogram count");
            ensure!(
                sym != TERM_ID,
                "{R_QUERY_INCONSISTENT}: TERM leaked into next-symbol histogram"
            );
            ensure!(
                sym < ALPHABET,
                "{R_QUERY_INCONSISTENT}: histogram symbol {sym} outside alphabet"
            );
            hist_sum += cnt;
            if sym == SEP_ID {
                sep_count += cnt;
            } else {
                ensure!(
                    sym <= CONTENT_MAX,
                    "{R_QUERY_INCONSISTENT}: non-content non-SEP next symbol {sym}"
                );
                content_support += cnt;
            }
        }
        ensure!(
            hist_sum == support && content_support + sep_count == support,
            "{R_QUERY_INCONSISTENT}: histogram accounting mismatch"
        );
        let distinct_symbols = histogram.len();
        let status = if support == 0 {
            "OFF_CORPUS"
        } else if distinct_symbols == 1 {
            "FORCED"
        } else {
            "FORK"
        };
        Ok(Xstk2Query {
            status,
            raw_support: support,
            content_support,
            sep_count,
            histogram,
            distinct_symbols,
            wavelet_rank_steps: steps,
            lo,
            hi,
        })
    }

    /// Exact fixed-size summary of the next-symbol histogram at an existing
    /// interval.  All fields are computed over the FULL histogram (including
    /// SEP, never TERM); optional top-k is deterministic (-count, symbol asc).
    /// The wavelet traversal streams leaves directly (no BTreeMap allocation).
    pub fn summarize_interval(&self, lo: u64, hi: u64, top_k: u32) -> Result<Xstk2Summary> {
        ensure!(
            top_k <= SUMMARY_TOPK_MAX,
            "{R_QUERY_INCONSISTENT}: summary top_k {top_k} exceeds {SUMMARY_TOPK_MAX}"
        );
        let n = self.header.symbol_count;
        ensure!(
            lo <= hi && hi <= n,
            "{R_QUERY_INCONSISTENT}: interval [{lo},{hi}) outside symbol_count {n}"
        );
        if lo >= hi {
            let empty = BTreeMap::new();
            return Xstk2Summary::from_histogram(&empty, 0, 0, 0, top_k);
        }
        let raw_support = hi - lo;
        let mut steps = 0u64;
        let mut acc = SummaryAcc::new(top_k);
        let mut err: Option<anyhow::Error> = None;
        self.wavelet.visit_histogram(lo, hi, &mut steps, |sym, cnt| {
            if err.is_none() {
                if let Err(e) = acc.add(sym, cnt) {
                    err = Some(e);
                }
            }
        });
        if let Some(e) = err {
            return Err(e);
        }
        let sep_count = acc.sep;
        acc.finish(raw_support, raw_support.saturating_sub(sep_count), sep_count)
    }

    /// Exact count of one next-symbol branch at an existing interval, in one
    /// wavelet rank-symbol query (O(WAVELET_LEVELS) rank steps; no histogram
    /// materialization).  SEP is allowed; TERM is never a branch and is refused.
    pub fn count_interval_symbol(&self, lo: u64, hi: u64, symbol: u32) -> Result<u64> {
        let n = self.header.symbol_count;
        ensure!(
            lo <= hi && hi <= n,
            "{R_QUERY_INCONSISTENT}: interval [{lo},{hi}) outside symbol_count {n}"
        );
        ensure!(
            symbol < ALPHABET,
            "{R_QUERY_INCONSISTENT}: count symbol {symbol} outside alphabet"
        );
        ensure!(
            symbol != TERM_ID,
            "{R_QUERY_INCONSISTENT}: TERM is never a next-symbol branch"
        );
        if lo >= hi {
            return Ok(0);
        }
        let mut steps = 0u64;
        let a = self.wavelet.rank_symbol(symbol, lo, &mut steps);
        let b = self.wavelet.rank_symbol(symbol, hi, &mut steps);
        Ok(b.saturating_sub(a))
    }

    /// One global FM backward search and one global next-symbol histogram.
    pub fn search(&self, pattern: &[u32]) -> Result<Xstk2Query> {
        let mut lo = 0u64;
        let mut hi = self.header.symbol_count;
        let mut steps = 0u64;
        for &t in pattern {
            ensure!(
                (t as usize) < self.c_table.len(),
                "{R_C_TABLE}: symbol {t} outside global C table"
            );
            let (nlo, nhi, st) = self.extend_interval(lo, hi, t)?;
            steps += st;
            lo = nlo;
            hi = nhi;
            if lo >= hi {
                lo = 0;
                hi = 0;
                break;
            }
        }
        if lo >= hi {
            let mut q = self.query_interval(0, 0)?;
            q.wavelet_rank_steps = steps;
            return Ok(q);
        }
        let mut q = self.query_interval(lo, hi)?;
        q.wavelet_rank_steps += steps;
        Ok(q)
    }

    /// Locate at most `limit` global occurrences via global SA samples and LF.
    pub fn locate_occurrences(
        &self,
        pattern: &[u32],
        iq: &Xstk2Query,
        limit: u64,
    ) -> Result<LocateResult> {
        self.locate_interval(iq.lo, iq.hi, pattern.len() as u64, limit)
    }

    /// Locate at most `limit` occurrences of an existing interval with known
    /// context depth. This is the pointer-mode counterpart of
    /// `locate_occurrences`; it performs the same exact SA-sample/LF walk and
    /// document-boundary checks without requiring the context tokens again.
    pub fn locate_interval(
        &self,
        lo: u64,
        hi: u64,
        depth: u64,
        limit: u64,
    ) -> Result<LocateResult> {
        let n = self.header.symbol_count;
        ensure!(
            lo <= hi && hi <= n,
            "{R_QUERY_INCONSISTENT}: interval [{lo},{hi}) outside symbol_count {n}"
        );
        ensure!(
            depth >= 1,
            "{R_QUERY_INCONSISTENT}: locate requires a non-empty context (depth >= 1)"
        );
        let mut occurrences = Vec::new();
        let mut rows_located = 0u64;
        let mut token_lf_steps = 0u64;
        let mut max_token_lf_steps = 0u64;
        let mut rank_steps = 0u64;
        let mut sa_samples_used = 0u64;
        for row in lo..hi {
            if rows_located >= limit {
                break;
            }
            let mut cur = row;
            let mut steps = 0u64;
            while cur % SA_STRIDE != 0 {
                let sym = self.wavelet.access(cur, &mut rank_steps);
                ensure!(
                    (sym as usize) < self.c_table.len(),
                    "{R_C_TABLE}: symbol {sym} outside global C table"
                );
                let lf = self.c_table[sym as usize]
                    + self.wavelet.rank_symbol(sym, cur, &mut rank_steps);
                ensure!(
                    lf < n,
                    "{R_QUERY_INCONSISTENT}: LF({cur})={lf} >= N {n}"
                );
                cur = lf;
                steps += 1;
                ensure!(
                    steps <= n,
                    "{R_QUERY_INCONSISTENT}: LF walk exceeded N without sample"
                );
            }
            let sample = self.samples[(cur / SA_STRIDE) as usize];
            sa_samples_used += 1;
            ensure!(
                sample < n,
                "{R_SA_SAMPLE}: sample value {sample} >= N {n}"
            );
            let sa_r = (sample + steps) % n;
            ensure!(
                sa_r.checked_add(depth).map(|v| v <= n).unwrap_or(false),
                "{R_QUERY_INCONSISTENT}: SA_R {sa_r} + depth {depth} out of range N {n}"
            );
            let p = n - sa_r - depth;
            let mut dlo = 0usize;
            let mut dhi = self.docs.len();
            while dlo + 1 < dhi {
                let mid = (dlo + dhi) / 2;
                if self.docs[mid].content_start <= p {
                    dlo = mid;
                } else {
                    dhi = mid;
                }
            }
            let d = &self.docs[dlo];
            ensure!(
                p >= d.content_start && p < d.content_end,
                "{R_QUERY_INCONSISTENT}: occurrence outside document content"
            );
            ensure!(
                p + depth <= d.content_end,
                "{R_QUERY_INCONSISTENT}: occurrence crosses document boundary"
            );
            let next_symbol = self.wavelet.access(row, &mut rank_steps);
            ensure!(
                next_symbol != TERM_ID,
                "{R_QUERY_INCONSISTENT}: TERM next symbol at row {row}"
            );
            let ends = p + depth == d.content_end;
            ensure!(
                (next_symbol == SEP_ID) == ends,
                "{R_QUERY_INCONSISTENT}: next symbol {next_symbol} disagrees with document end {ends}"
            );
            if !ends {
                ensure!(
                    next_symbol <= CONTENT_MAX,
                    "{R_QUERY_INCONSISTENT}: non-SEP non-content next symbol {next_symbol}"
                );
            }
            occurrences.push(Xstk2Occurrence {
                row,
                doc_id: dlo as u64,
                token_index_local: p - d.content_start,
                token_global_index: d.token_first_global + (p - d.content_start),
                next_symbol,
                end_is_doc_end: ends,
            });
            rows_located += 1;
            token_lf_steps += steps;
            max_token_lf_steps = max_token_lf_steps.max(steps);
        }
        Ok(LocateResult {
            occurrences,
            rows_located,
            token_lf_steps,
            max_token_lf_steps,
            wavelet_rank_steps: rank_steps,
            sa_samples_used,
            truncated: rows_located < hi - lo,
        })
    }
}

pub const SUMMARY_CORE_BYTES: usize = 104;
pub const SUMMARY_TOPK_MAX: u32 = 64;
/// ln(2) in Q48 fixed point: round(ln(2) * 2^48).
const LN2_Q48: u128 = 195_103_586_505_167;

/// Deterministic integer log2 in Q48 fixed point.  `x` is in [1,2) after
/// normalization; ln(x) is computed with the atanh series in Q48 (u128
/// intermediates stay below 2^96), then divided by precomputed ln(2).  This is
/// the same algorithm a client can reproduce exactly for parity tests.
pub fn log2_q48(k: u64) -> u128 {
    if k <= 1 {
        return 0;
    }
    let e = 63 - k.leading_zeros() as usize;
    let pow2 = 1u128 << e;
    let num = k as u128 - pow2;
    let den = k as u128 + pow2;
    let z = (num << 48) / den;
    let z2 = (z * z) >> 48;
    let mut term = z;
    let mut sum = 0u128;
    let mut n = 1u64;
    while term > 0 && n < 300 {
        sum += term / n as u128;
        term = (term * z2) >> 48;
        n += 2;
    }
    let ln = sum * 2;
    let frac = (ln << 48) / LN2_Q48;
    ((e as u128) << 48) + frac
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Xstk2Summary {
    pub status: &'static str,
    pub raw_support: u64,
    pub content_support: u64,
    pub sep_count: u64,
    pub distinct_support: u32,
    /// Full-histogram Shannon entropy in bits, Q32.32 fixed point (floor).
    pub entropy_bits_q32_32: u64,
    pub top1_count: u64,
    pub top2_count: u64,
    pub singleton_count: u64,
    /// sum(c_i^2)/N^2 in Q32.32 fixed point.
    pub simpson_q32_32: u64,
    /// Exact numerator sum(c_i^2) as u128 split into low/high u64.
    pub sum_count_sq_lo: u64,
    pub sum_count_sq_hi: u64,
    /// sep_count/raw_support in Q32.32 fixed point.
    pub boundary_fraction_q32_32: u64,
    /// Present branches in deterministic (-count, symbol asc) order, len <= top_k.
    pub top_k: Vec<(u32, u64)>,
}

struct SummaryAcc {
    sum: u64,
    sep: u64,
    distinct: u32,
    top1: u64,
    top2: u64,
    singleton: u64,
    sum_sq: u128,
    ent_sum: u128,
    k: usize,
    top: Vec<(u32, u64)>,
}

impl SummaryAcc {
    fn new(top_k: u32) -> Self {
        Self {
            sum: 0,
            sep: 0,
            distinct: 0,
            top1: 0,
            top2: 0,
            singleton: 0,
            sum_sq: 0,
            ent_sum: 0,
            k: top_k as usize,
            top: Vec::with_capacity((top_k as usize).min(64)),
        }
    }
    fn add(&mut self, sym: u32, cnt: u64) -> Result<()> {
        ensure!(cnt > 0, "{R_QUERY_INCONSISTENT}: zero histogram count");
        ensure!(
            sym != TERM_ID,
            "{R_QUERY_INCONSISTENT}: TERM leaked into summary histogram"
        );
        ensure!(
            sym < ALPHABET,
            "{R_QUERY_INCONSISTENT}: summary symbol {sym} outside alphabet"
        );
        self.sum = self
            .sum
            .checked_add(cnt)
            .ok_or_else(|| anyhow!("{R_QUERY_INCONSISTENT}: summary support overflow"))?;
        if sym == SEP_ID {
            self.sep = self
                .sep
                .checked_add(cnt)
                .ok_or_else(|| anyhow!("{R_QUERY_INCONSISTENT}: summary SEP overflow"))?;
        } else {
            ensure!(
                sym <= CONTENT_MAX,
                "{R_QUERY_INCONSISTENT}: non-content non-SEP summary symbol {sym}"
            );
        }
        self.distinct = self.distinct.saturating_add(1);
        if cnt == 1 {
            self.singleton += 1;
        }
        if cnt > self.top1 {
            self.top2 = self.top1;
            self.top1 = cnt;
        } else if cnt > self.top2 {
            self.top2 = cnt;
        }
        self.sum_sq += (cnt as u128) * (cnt as u128);
        self.ent_sum += (cnt as u128) * log2_q48(cnt);
        if self.k > 0 {
            let pos = self.top.partition_point(|x: &(u32, u64)| {
                x.1 > cnt || (x.1 == cnt && x.0 < sym)
            });
            if pos < self.k {
                self.top.insert(pos, (sym, cnt));
                if self.top.len() > self.k {
                    self.top.pop();
                }
            }
        }
        Ok(())
    }
    fn finish(self, raw_support: u64, content_support: u64, sep_count: u64) -> Result<Xstk2Summary> {
        ensure!(
            self.sum == raw_support
                && self.sep == sep_count
                && content_support + sep_count == raw_support,
            "{R_QUERY_INCONSISTENT}: summary accounting mismatch raw={raw_support} content={content_support} sep={sep_count} hist_sum={} sep_actual={}",
            self.sum,
            self.sep
        );
        let (entropy_bits_q32_32, simpson_q32_32, boundary_fraction_q32_32) = if raw_support == 0 {
            (0, 0, 0)
        } else {
            let n = raw_support as u128;
            let l_n = log2_q48(raw_support);
            let mean = self.ent_sum / n;
            let h = l_n.saturating_sub(mean);
            let ent = (h >> 16) as u64; // Q48 -> Q32
            let simpson = ((self.sum_sq << 32) / (n * n)) as u64;
            let boundary = (((sep_count as u128) << 32) / n) as u64;
            (ent, simpson, boundary)
        };
        let status = if raw_support == 0 {
            "OFF_CORPUS"
        } else if self.distinct == 1 {
            "FORCED"
        } else {
            "FORK"
        };
        Ok(Xstk2Summary {
            status,
            raw_support,
            content_support,
            sep_count,
            distinct_support: self.distinct,
            entropy_bits_q32_32,
            top1_count: self.top1,
            top2_count: self.top2,
            singleton_count: self.singleton,
            simpson_q32_32,
            sum_count_sq_lo: self.sum_sq as u64,
            sum_count_sq_hi: (self.sum_sq >> 64) as u64,
            boundary_fraction_q32_32,
            top_k: self.top,
        })
    }
}

impl Xstk2Summary {
    pub fn from_histogram(
        hist: &BTreeMap<u32, u64>,
        raw_support: u64,
        content_support: u64,
        sep_count: u64,
        top_k: u32,
    ) -> Result<Self> {
        ensure!(
            top_k <= SUMMARY_TOPK_MAX,
            "{R_QUERY_INCONSISTENT}: summary top_k {top_k} exceeds {SUMMARY_TOPK_MAX}"
        );
        let mut acc = SummaryAcc::new(top_k);
        for (&sym, &cnt) in hist {
            acc.add(sym, cnt)?;
        }
        acc.finish(raw_support, content_support, sep_count)
    }

    pub fn encode_core(&self, query_ns: u64) -> [u8; SUMMARY_CORE_BYTES] {
        let mut b = [0u8; SUMMARY_CORE_BYTES];
        b[0] = match self.status {
            "OFF_CORPUS" => 0,
            "FORCED" => 1,
            _ => 2,
        };
        b[2..4].copy_from_slice(&(self.top_k.len() as u16).to_le_bytes());
        b[4..8].copy_from_slice(&self.distinct_support.to_le_bytes());
        b[8..16].copy_from_slice(&self.raw_support.to_le_bytes());
        b[16..24].copy_from_slice(&self.content_support.to_le_bytes());
        b[24..32].copy_from_slice(&self.sep_count.to_le_bytes());
        b[32..40].copy_from_slice(&self.entropy_bits_q32_32.to_le_bytes());
        b[40..48].copy_from_slice(&self.top1_count.to_le_bytes());
        b[48..56].copy_from_slice(&self.top2_count.to_le_bytes());
        b[56..64].copy_from_slice(&self.singleton_count.to_le_bytes());
        b[64..72].copy_from_slice(&self.simpson_q32_32.to_le_bytes());
        b[72..80].copy_from_slice(&self.sum_count_sq_lo.to_le_bytes());
        b[80..88].copy_from_slice(&self.sum_count_sq_hi.to_le_bytes());
        b[88..96].copy_from_slice(&self.boundary_fraction_q32_32.to_le_bytes());
        b[96..104].copy_from_slice(&query_ns.to_le_bytes());
        b
    }
}

#[derive(Clone, Debug)]
pub struct Xstk2Query {
    pub status: &'static str,
    pub raw_support: u64,
    pub content_support: u64,
    pub sep_count: u64,
    pub histogram: BTreeMap<u32, u64>,
    pub distinct_symbols: usize,
    pub wavelet_rank_steps: u64,
    pub lo: u64,
    pub hi: u64,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Xstk2Occurrence {
    pub row: u64,
    pub doc_id: u64,
    pub token_index_local: u64,
    pub token_global_index: u64,
    pub next_symbol: u32,
    pub end_is_doc_end: bool,
}

pub struct LocateResult {
    pub occurrences: Vec<Xstk2Occurrence>,
    pub rows_located: u64,
    pub token_lf_steps: u64,
    pub max_token_lf_steps: u64,
    pub wavelet_rank_steps: u64,
    pub sa_samples_used: u64,
    pub truncated: bool,
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::symbol_expansion::{build_global_index, SymbolTape, TOKEN_ALPHABET};
    use std::io::Write;

    fn small_tape_and_index() -> (SymbolTape, GlobalIndexBuild, tempfile::TempDir) {
        let s = vec![
            1,
            2,
            3,
            100_278,
            100_278,
            2,
            3,
            100_278,
            100_279,
        ];
        let tape = SymbolTape::from_symbols(TOKEN_ALPHABET, s, Some(&[3, 0, 2])).unwrap();
        let q = tape.index_order_tape();
        let mut sa: Vec<usize> = (0..q.len()).collect();
        sa.sort_by(|&a, &b| q[a..].cmp(&q[b..]));
        let sa_q: Vec<u64> = sa.into_iter().map(|v| v as u64).collect();
        let dir = tempfile::tempdir().unwrap();
        let gi = build_global_index(&tape, &sa_q, 0, dir.path()).unwrap();
        (tape, gi, dir)
    }

    fn small_request<'a>(
        tape: &'a SymbolTape,
        gi: &'a GlobalIndexBuild,
        extra: Map<String, Value>,
    ) -> Xstk2WriteRequest<'a> {
        let mut id = Xstk2Identity::default();
        id.tokenizer_sha256[0] = 1;
        id.raw_sha256[0] = 2;
        id.seps_sha256[0] = 3;
        id.token_id_stream_sha256[0] = 4;
        Xstk2WriteRequest {
            tape,
            global_index: gi,
            identity: id,
            policy_id: POLICY_ID_A3,
            input_mode_id: INPUT_MODE_BUILTIN_DIRECT,
            exec_range_ranks: 0,
            span_binding: None,
            manifest_extra: extra,
            build_tool: json!({"name": "xsa token-build", "lane": "test"}),
        }
    }

    #[test]
    fn refusal_names_and_span_binding_size_are_exact() {
        assert_eq!(policy_name(POLICY_ID_A3), "xsep_v1_flags1_last_partial_tail");
        assert_eq!(policy_id_from_name(policy_name(POLICY_ID_A10)).unwrap(), POLICY_ID_A10);
        assert_eq!(span_policy_name(1), "direct_bound_tokenizer");
        assert!(refuses_sharded_manifest_key("shard_count"));
        assert!(refuses_sharded_manifest_key("shard_dir"));
        assert!(refuses_sharded_manifest_key("virtual_base"));
        assert!(refuses_sharded_manifest_key("terminator_count"));
        assert!(!refuses_sharded_manifest_key("global_terminator_count"));
        assert!(!refuses_sharded_manifest_key("token_count"));
        let sb = SpanBindingInput {
            span_policy_id: 1,
            tokenizer_sha256: [1; 32],
            config_sha256: [2; 32],
            vocab_sha256: [3; 32],
            raw_sha256: [4; 32],
            seps_sha256: [5; 32],
            meta_sha256: [0; 32],
            tier1_manifest_sha256: [0; 32],
        };
        let bytes = make_span_binding_member(&sb, 7);
        assert_eq!(bytes.len(), 248);
        assert_eq!(&bytes[0..8], b"XSPB2\0\0\0");
        assert_eq!(ru32(&bytes, 8), 2);
        assert_eq!(ru32(&bytes, 12), 1);
        assert_eq!(ru64(&bytes, 16), 7);
    }

    #[test]
    fn xstk2_writer_reader_roundtrip_and_global_query() {
        let (tape, gi, _s4dir) = small_tape_and_index();
        let req = small_request(&tape, &gi, Map::new());
        let (bytes, summary) = build_xstk2_bytes(req).unwrap();
        assert_eq!(summary.member_count, 6);
        assert_eq!(summary.logical_index_sha256.len(), 32);
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("small.xstk2");
        std::fs::File::create(&path)
            .unwrap()
            .write_all(&bytes)
            .unwrap();
        let idx = Xstk2Index::open(path.to_str().unwrap()).unwrap();
        assert_eq!(idx.header().format_version, 2);
        assert_eq!(idx.header().doc_count, 3);
        assert_eq!(idx.header().token_count, 5);
        assert_eq!(idx.header().symbol_count, 9);
        assert_eq!(idx.header().separator_count, 3);
        assert_eq!(idx.header().global_terminator_count, 1);
        assert_eq!(idx.manifest().get("global_sep_positions_sha256").is_some(), true);
        let q = idx.search(&[2]).unwrap();
        assert_eq!(q.raw_support, 2);
        assert_eq!(q.status, "FORCED");
        assert_eq!(q.histogram.get(&3).copied(), Some(2));
        assert_eq!(q.content_support, 2);
        assert_eq!(q.sep_count, 0);
        let loc = idx.locate_occurrences(&[2], &q, 10).unwrap();
        assert_eq!(loc.occurrences.len(), 2);
        assert_eq!(loc.occurrences[0].doc_id, 0);
        assert_eq!(loc.occurrences[0].token_index_local, 1);
        assert_eq!(loc.occurrences[1].doc_id, 2);
        assert_eq!(loc.occurrences[1].token_index_local, 0);
        assert_eq!(loc.occurrences[0].next_symbol, 3);
        assert_eq!(loc.occurrences[0].end_is_doc_end, false);

        // Historical sharded XSTK1 and SXI2 magic refusal by name.
        let bad1 = dir.path().join("xstk1.xstk2");
        let mut b1 = bytes.clone();
        b1[0..8].copy_from_slice(&refused_legacy_xstk1_magic());
        std::fs::write(&bad1, b1).unwrap();
        let e = Xstk2Index::open(bad1.to_str().unwrap()).err().unwrap().to_string();
        assert!(e.contains(R_SHARDED_XSTK1), "{e}");
        let bad2 = dir.path().join("sxi2.xstk2");
        let mut b2 = bytes.clone();
        b2[0..4].copy_from_slice(b"SXI2");
        std::fs::write(&bad2, b2).unwrap();
        let e = Xstk2Index::open(bad2.to_str().unwrap()).err().unwrap().to_string();
        assert!(e.contains(R_FORMAT_REFUSED), "{e}");
    }
}
