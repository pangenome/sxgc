//! XSTK3 v3 global token-space index container: writer, fail-closed reader,
//! and one-global-index query engine with a virtual-END token tape and a
//! content-token-ordinal `DocumentTable`.
//!
//! The index object model is one global content-only sequence
//! `S = T_codes ++ [END]` (`END = 0`, public token `t` -> internal code `t+1`)
//! and one global suffix order over `Q = rotate_left(reverse(S), 1) =
//! reverse(T_codes) ++ [END]`.  Document boundaries live only in the required
//! `docs` DocumentTable member (content-token ordinals, empty documents
//! allowed); there is no stored SEP or TERM symbol and no `token_starts`
//! member.  Every exact query answer validates candidate interval rows against
//! `DocumentTable` using the context depth and classifies document ends as the
//! virtual SEP branch `100278`; public TERM `100279` is retired.  Optional
//! execution-range metadata is global-only and excluded from the logical
//! digest.  Historical sharded `XSTK1` and superseded `XSTK2` files are refused
//! by name with no read/migration/fallback path, and `SXI2` byte containers are
//! mutually refused by name.

use crate::symbol_boundary::{BoundaryPolicy, DocumentTable};
use crate::symbol_expansion::{
    ExecRange, GlobalIndexBuild, WaveletGlobal, TOKEN_VIRTUAL_END_ALPHABET, SA_STRIDE,
};
use crate::tier1::Tier1;
use anyhow::{anyhow, bail, ensure, Context, Result};
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::fs::{File, OpenOptions};
use std::io::Read;
use std::path::Path;

use std::time::Instant;

pub const FORMAT_VERSION: u32 = 3;
pub const HEADER_BYTES: usize = 560;
pub const MEMBER_ENTRY_BYTES: usize = 72;
pub const FOOTER_BYTES: usize = 72;
pub const SPAN_BINDING_BYTES: usize = 248;
/// Public token vocabulary (content tokens `0..=100277`).
pub const VOCAB_SIZE: u32 = 100_278;
pub const CONTENT_MIN: u32 = 0;
pub const CONTENT_MAX: u32 = 100_277;
/// Public virtual SEP branch (never stored in the tape/C/wavelet).
pub const SEP_ID: u32 = 100_278;
/// Public TERM id, retired: never stored, accepted, or output.
pub const TERM_ID: u32 = 100_279;
/// Frozen public token-space schema/row-header/HELLO marker.
pub const ALPHABET: u32 = 100_280;
pub const PUBLIC_TOKEN_SPACE: u32 = 100_280;
/// Internal virtual-END tape mapping: `END=0`, content token `t -> t+1`.
pub const INTERNAL_END_CODE: u32 = 0;
pub const INTERNAL_SYMBOL_BIAS: u32 = 1;
pub const INTERNAL_SIGMA: u32 = 100_279;
pub const INTERNAL_CONTENT_MAX: u32 = 100_278;
pub const WORD_BITS: u32 = 17;
pub const WAVELET_LEVELS: u32 = 17;
pub const RANK_BLOCK_BITS: u32 = 512;
pub const ORIENTATION_ID: u32 = 3;
pub const BOUNDARY_POLICY_ID: u32 = 1;
pub const BOUNDARY_POLICY: &str = "token_virtual_end_document_table_v1";
pub const GLOBAL_SUFFIX_CODEC_ID: u32 = 1;
pub const GLOBAL_SUFFIX_CODEC: &str = "global_bwt_wavelet_fm_v3";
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
pub const MANIFEST_SCHEMA: &str = "xsa-token-space-index-manifest-v3";
pub const CONTAINER_SCHEMA: &str = "xsa-token-space-index-container-v3";

pub const MAGIC_XSTK3: &[u8; 8] = b"XSTK3\0\0\0";
pub const MAGIC_DOCS: &[u8; 8] = b"XSTD3\0\0\0";
pub const MAGIC_EXEC_RANGE_DIR: &[u8; 8] = b"XSRD3\0\0\0";
pub const MAGIC_SPAN_BINDING: &[u8; 8] = b"XSPB3\0\0\0";
pub const MAGIC_C_TABLE: &[u8; 8] = b"XGTC3\0\0\0";
pub const MAGIC_WAVELET: &[u8; 8] = b"XGWV3\0\0\0";
pub const MAGIC_SA_SAMPLES: &[u8; 8] = b"XGSA3\0\0\0";
/// Exact superseded XSTK2 magics, refused by name (never parsed).
pub const REFUSED_XSTK2_MAGIC: &[u8; 8] = b"XSTK2\0\0\0";
pub const REFUSED_XSTK2_MEMBER_MAGICS: [&[u8; 8]; 7] = [
    b"XSTD2\0\0\0", b"XSTT2\0\0\0", b"XSRD2\0\0\0", b"XSPB2\0\0\0",
    b"XGTC2\0\0\0", b"XGWV2\0\0\0", b"XGSA2\0\0\0",
];
pub const REFUSED_TOKEN_STARTS_MAGIC: &[u8; 8] = b"XSTT2\0\0\0";

pub const R_SHARDED_XSTK1: &str = "TOKEN_INDEX_SHARDED_XSTK1_REFUSED";
pub const R_SHARD_STRUCTURE: &str = "TOKEN_INDEX_SHARD_STRUCTURE_FORBIDDEN";
pub const R_SUPERSEDED_XSTK2: &str = "TOKEN_INDEX_SUPERSEDED_XSTK2_REFUSED";
pub const R_TOKEN_STARTS_FORBIDDEN: &str = "TOKEN_INDEX_TOKEN_STARTS_FORBIDDEN";
pub const R_TERM_RETIRED: &str = "TOKEN_INDEX_TERM_RETIRED_REFUSED";
pub const R_VERSION: &str = "TOKEN_INDEX_VERSION_UNSUPPORTED";
pub const R_UNSUPPORTED_MEMBER: &str = "TOKEN_INDEX_UNSUPPORTED_MEMBER";
pub const R_TERM_POLICY: &str = "TOKEN_INDEX_TERM_POLICY_INVALID";
pub const R_SEP_POLICY: &str = "TOKEN_INDEX_SEP_POLICY_INVALID";
pub const R_VIRTUAL_END_POLICY: &str = "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID";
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
pub struct Xstk3Identity {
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

impl Default for Xstk3Identity {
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

impl Xstk3Identity {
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
pub struct Xstk3Header {
    pub format_version: u32,
    pub flags: u32,
    pub header_bytes: u32,
    pub member_entry_bytes: u32,
    pub file_bytes: u64,
    pub member_directory_offset: u64,
    pub member_count: u32,
    pub public_token_space: u32,
    pub vocab_size: u32,
    pub content_min: u32,
    pub content_max: u32,
    pub public_sep_id: u32,
    pub internal_end_code: u32,
    pub internal_symbol_bias: u32,
    pub internal_sigma: u32,
    pub internal_content_max: u32,
    pub wavelet_levels: u32,
    pub rank_block_bits: u32,
    pub sa_stride: u32,
    pub policy_id: u32,
    pub orientation_id: u32,
    pub hash_id: u32,
    pub input_mode_id: u32,
    pub global_suffix_codec_id: u32,
    pub boundary_policy_id: u32,
    pub doc_count: u64,
    pub token_count: u64,
    pub symbol_count: u64,
    pub virtual_end_count: u64,
    pub execution_range_count: u64,
    pub identity: Xstk3Identity,
    pub manifest_member_offset: u64,
    pub manifest_member_bytes: u64,
    pub manifest_member_sha256: [u8; 32],
    pub word_bits: u32,
}

impl Xstk3Header {
    fn put(&self) -> Vec<u8> {
        let mut out = vec![0u8; HEADER_BYTES];
        out[0..8].copy_from_slice(MAGIC_XSTK3);
        pu32(&mut out, 8, self.format_version);
        pu32(&mut out, 12, self.flags);
        pu32(&mut out, 16, self.header_bytes);
        pu32(&mut out, 20, self.member_entry_bytes);
        pu64(&mut out, 24, self.file_bytes);
        pu64(&mut out, 32, self.member_directory_offset);
        pu32(&mut out, 40, self.member_count);
        pu32(&mut out, 44, self.public_token_space);
        pu32(&mut out, 48, self.vocab_size);
        pu32(&mut out, 52, self.content_min);
        pu32(&mut out, 56, self.content_max);
        pu32(&mut out, 60, self.public_sep_id);
        pu32(&mut out, 64, self.internal_end_code);
        pu32(&mut out, 68, self.internal_symbol_bias);
        pu32(&mut out, 72, self.internal_sigma);
        pu32(&mut out, 76, self.internal_content_max);
        pu32(&mut out, 80, self.wavelet_levels);
        pu32(&mut out, 84, self.rank_block_bits);
        pu32(&mut out, 88, self.sa_stride);
        pu32(&mut out, 92, self.policy_id);
        pu32(&mut out, 96, self.orientation_id);
        pu32(&mut out, 100, self.hash_id);
        pu32(&mut out, 104, self.input_mode_id);
        pu32(&mut out, 108, self.global_suffix_codec_id);
        pu32(&mut out, 112, self.boundary_policy_id);
        pu64(&mut out, 116, self.doc_count);
        pu64(&mut out, 124, self.token_count);
        pu64(&mut out, 132, self.symbol_count);
        pu64(&mut out, 140, self.virtual_end_count);
        pu64(&mut out, 148, self.execution_range_count);
        let ids = self.identity.to_array();
        for (i, id) in ids.iter().enumerate() {
            out[156 + 32 * i..156 + 32 * (i + 1)].copy_from_slice(id);
        }
        pu64(&mut out, 508, self.manifest_member_offset);
        pu64(&mut out, 516, self.manifest_member_bytes);
        out[524..556].copy_from_slice(&self.manifest_member_sha256);
        pu32(&mut out, 556, self.word_bits);
        out
    }

    fn parse(b: &[u8]) -> Self {
        let mut ids = [[0u8; 32]; 11];
        for (i, id) in ids.iter_mut().enumerate() {
            id.copy_from_slice(&b[156 + 32 * i..156 + 32 * (i + 1)]);
        }
        Self {
            format_version: ru32(b, 8),
            flags: ru32(b, 12),
            header_bytes: ru32(b, 16),
            member_entry_bytes: ru32(b, 20),
            file_bytes: ru64(b, 24),
            member_directory_offset: ru64(b, 32),
            member_count: ru32(b, 40),
            public_token_space: ru32(b, 44),
            vocab_size: ru32(b, 48),
            content_min: ru32(b, 52),
            content_max: ru32(b, 56),
            public_sep_id: ru32(b, 60),
            internal_end_code: ru32(b, 64),
            internal_symbol_bias: ru32(b, 68),
            internal_sigma: ru32(b, 72),
            internal_content_max: ru32(b, 76),
            wavelet_levels: ru32(b, 80),
            rank_block_bits: ru32(b, 84),
            sa_stride: ru32(b, 88),
            policy_id: ru32(b, 92),
            orientation_id: ru32(b, 96),
            hash_id: ru32(b, 100),
            input_mode_id: ru32(b, 104),
            global_suffix_codec_id: ru32(b, 108),
            boundary_policy_id: ru32(b, 112),
            doc_count: ru64(b, 116),
            token_count: ru64(b, 124),
            symbol_count: ru64(b, 132),
            virtual_end_count: ru64(b, 140),
            execution_range_count: ru64(b, 148),
            identity: Xstk3Identity::from_array(&ids),
            manifest_member_offset: ru64(b, 508),
            manifest_member_bytes: ru64(b, 516),
            manifest_member_sha256: b[524..556].try_into().unwrap(),
            word_bits: ru32(b, 556),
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
pub struct Xstk3DocRow {
    pub token_first_global: u64,
    pub token_count: u32,
    pub empty: bool,
    pub content_start: u64,
    pub content_end: u64,
    pub sep_pos: u64,
}

impl Xstk3DocRow {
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

pub struct Xstk3WriteRequest<'a> {
    pub tape: &'a crate::symbol_expansion::SymbolTape,
    pub global_index: &'a GlobalIndexBuild,
    pub identity: Xstk3Identity,
    pub policy_id: u32,
    pub input_mode_id: u32,
    pub exec_range_ranks: u64,
    pub span_binding: Option<SpanBindingInput>,
    pub manifest_extra: Map<String, Value>,
    pub build_tool: Value,
}

#[derive(Debug)]
pub struct Xstk3WriteSummary {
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

fn make_c_table_member(c: &[u64], n: u64) -> Vec<u8> {
    let mut out = Vec::with_capacity(24 + c.len() * 8);
    out.extend_from_slice(MAGIC_C_TABLE);
    out.extend_from_slice(&FORMAT_VERSION.to_le_bytes());
    out.extend_from_slice(&INTERNAL_SIGMA.to_le_bytes());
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
    h: &Xstk3Header,
    dir: &[(u32, u64, [u8; 32])],
) -> [u8; 32] {
    let mut buf = Vec::new();
    buf.extend_from_slice(b"XSTK3-LOGICAL-V3");
    for v in [
        h.public_token_space,
        h.vocab_size,
        h.content_min,
        h.content_max,
        h.public_sep_id,
        h.internal_end_code,
        h.internal_symbol_bias,
        h.internal_sigma,
        h.internal_content_max,
        h.wavelet_levels,
        h.rank_block_bits,
        h.sa_stride,
        h.policy_id,
        h.orientation_id,
        h.boundary_policy_id,
        h.hash_id,
        h.global_suffix_codec_id,
    ] {
        buf.extend_from_slice(&v.to_le_bytes());
    }
    for v in [
        h.doc_count,
        h.token_count,
        h.symbol_count,
        h.virtual_end_count,
    ] {
        buf.extend_from_slice(&v.to_le_bytes());
    }
    for idx in [1usize, 3, 5, 7, 8, 9] {
        buf.extend_from_slice(&h.identity.to_array()[idx]);
    }
    for mid in [
        MEMBER_ID_DOCS,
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

/// Exact historical sharded and retired XSTK2 manifest field names refused by
/// name in the logical/index/format layer.  This is a refusal list, not a
/// format or code path.
const REFUSED_SHARDED_MANIFEST_FIELDS: [&str; 12] = ["shard_count", "shard_dir", "shard_plan", "shard_cap", "shards", "virtual_base", "per_shard_term", "terminator_count", "global_terminator_count", "separator_count", "token_starts", "global_sep_positions_sha256"];

fn refuses_sharded_manifest_key(key: &str) -> bool {
    let lower = key.to_ascii_lowercase();
    REFUSED_SHARDED_MANIFEST_FIELDS.iter().any(|f| lower == *f)
}

/// Recursively refuse retired/sharded manifest keys at any nesting depth.
fn manifest_refused_key(v: &Value) -> Option<String> {
    match v {
        Value::Object(map) => {
            for (k, val) in map {
                if refuses_sharded_manifest_key(k) {
                    return Some(k.clone());
                }
                if let Some(found) = manifest_refused_key(val) {
                    return Some(found);
                }
            }
            None
        }
        Value::Array(items) => items.iter().find_map(manifest_refused_key),
        _ => None,
    }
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

/// Hash the docs DocumentTable and per-doc content-token counts in one bounded
/// pass over the document rows (no whole-member buffers).  There is no
/// token_starts or stored-SEP-position digest in XSTK3.
fn hash_row_members(
    tape: &crate::symbol_expansion::SymbolTape,
) -> Result<([u8; 32], [u8; 32])> {
    use sha2::Digest as _;
    let mut hd = sha2::Sha256::new();
    hd.update(docs_header_bytes(tape));
    let mut hc = sha2::Sha256::new();
    tape.for_each_row(|_d, token_first, token_count, empty| {
        let mut row = [0u8; 16];
        row[0..8].copy_from_slice(&token_first.to_le_bytes());
        row[8..12].copy_from_slice(&token_count.to_le_bytes());
        row[12..16].copy_from_slice(&(u32::from(empty)).to_le_bytes());
        hd.update(&row);
        hc.update(token_count.to_le_bytes());
        Ok(())
    })?;
    Ok((hd.finalize().into(), hc.finalize().into()))
}

fn build_manifest_from_meta(
    h: &Xstk3Header,
    members: &[MemberMeta],
    req: &Xstk3WriteRequest<'_>,
    span_policy_id: u32,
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
    let mut global_tables = Map::new();
    for mid in [
        MEMBER_ID_DOCS,
        MEMBER_ID_GLOBAL_C_TABLE,
        MEMBER_ID_GLOBAL_WAVELET,
        MEMBER_ID_GLOBAL_SA_SAMPLES,
    ] {
        if let Some(m) = members.iter().find(|m| m.id == mid) {
            global_tables.insert(
                mid.to_string(),
                json!({
                    "bytes": m.bytes,
                    "codec": m.codec,
                    "count": m.count,
                    "sha256": bytes32_to_hex(&m.sha256),
                }),
            );
        }
    }
    let mut root = Map::new();
    root.insert("manifest_schema".into(), json!(MANIFEST_SCHEMA));
    root.insert("format_version".into(), json!(FORMAT_VERSION));
    root.insert("container_schema".into(), json!(CONTAINER_SCHEMA));
    root.insert("container_magic".into(), json!("XSTK3"));
    root.insert("docs_magic".into(), json!("XSTD3"));
    root.insert("exec_range_dir_magic".into(), json!("XSRD3"));
    root.insert("span_binding_magic".into(), json!("XSPB3"));
    root.insert("global_c_table_magic".into(), json!("XGTC3"));
    root.insert("global_wavelet_magic".into(), json!("XGWV3"));
    root.insert("global_sa_samples_magic".into(), json!("XGSA3"));
    root.insert("header_bytes".into(), json!(HEADER_BYTES));
    root.insert("member_entry_bytes".into(), json!(MEMBER_ENTRY_BYTES));
    root.insert("footer_bytes".into(), json!(FOOTER_BYTES));
    root.insert("build_tool".into(), req.build_tool.clone());
    root.insert("global_suffix_codec_id".into(), json!(h.global_suffix_codec_id));
    root.insert("global_suffix_codec".into(), json!(GLOBAL_SUFFIX_CODEC));
    root.insert("policy_id".into(), json!(h.policy_id));
    root.insert("policy".into(), json!(policy_name(h.policy_id)));
    root.insert("orientation_id".into(), json!(h.orientation_id));
    root.insert("orientation".into(), json!("token_reversed_virtual_end_cyclic_bwt"));
    root.insert("input_mode_id".into(), json!(h.input_mode_id));
    root.insert("input_mode".into(), json!(input_mode_name(h.input_mode_id)));
    root.insert("hash_id".into(), json!(h.hash_id));
    root.insert("public_token_space".into(), json!(h.public_token_space));
    root.insert("vocab_size".into(), json!(h.vocab_size));
    root.insert("content_min".into(), json!(h.content_min));
    root.insert("content_max".into(), json!(h.content_max));
    root.insert("public_sep_id".into(), json!(h.public_sep_id));
    root.insert("internal_end_code".into(), json!(h.internal_end_code));
    root.insert("internal_symbol_bias".into(), json!(h.internal_symbol_bias));
    root.insert("internal_sigma".into(), json!(h.internal_sigma));
    root.insert("internal_content_max".into(), json!(h.internal_content_max));
    root.insert("word_bits".into(), json!(h.word_bits));
    root.insert("wavelet_levels".into(), json!(h.wavelet_levels));
    root.insert("rank_block_bits".into(), json!(h.rank_block_bits));
    root.insert("sa_stride".into(), json!(h.sa_stride));
    root.insert("boundary_policy_id".into(), json!(h.boundary_policy_id));
    root.insert("boundary_policy".into(), json!(BOUNDARY_POLICY));
    root.insert("retired_term_id".into(), json!(TERM_ID));
    root.insert(
        "retired_term_policy".into(),
        json!("retired_never_stored_never_accepted_never_output"),
    );
    root.insert(
        "public_alphabet".into(),
        json!({
            "public_token_space": h.public_token_space,
            "vocab_size": h.vocab_size,
            "content_min": h.content_min,
            "content_max": h.content_max,
            "public_sep_id": h.public_sep_id,
            "virtual_sep_branch": h.public_sep_id,
        }),
    );
    root.insert(
        "internal_alphabet".into(),
        json!({
            "end_code": h.internal_end_code,
            "symbol_bias": h.internal_symbol_bias,
            "sigma": h.internal_sigma,
            "content_max": h.internal_content_max,
            "word_bits": h.word_bits,
        }),
    );
    root.insert("no_cross_document".into(), json!(true));
    root.insert(
        "document_table".into(),
        json!("docs member XSTD3: DocumentTable content-token ordinals [start_d,end_d), contiguous, empty documents allowed, no token_starts member"),
    );
    root.insert("virtual_sep_branch".into(), json!(h.public_sep_id));
    root.insert(
        "all_empty_edge".into(),
        json!("valid: S=[END=0], N=1, C[1]=1, one SA sample, every content query OFF_CORPUS"),
    );
    root.insert("doc_count".into(), json!(h.doc_count));
    root.insert("token_count".into(), json!(h.token_count));
    root.insert("symbol_count".into(), json!(h.symbol_count));
    root.insert("virtual_end_count".into(), json!(h.virtual_end_count));
    root.insert("stored_separators".into(), json!(0));
    root.insert("stored_terminators".into(), json!(0));
    root.insert("execution_range_count".into(), json!(h.execution_range_count));
    root.insert("identity_hashes".into(), Value::Object(ids));
    root.insert("global_tables".into(), Value::Object(global_tables));
    root.insert("logical_index_sha256".into(), json!(bytes32_to_hex(&h.identity.logical_index_sha256)));
    root.insert("member_receipts".into(), Value::Object(receipts));
    root.insert("span_source_policy".into(), json!(span_policy_name(span_policy_id)));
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
        if let Some(found) = manifest_refused_key(v) {
            bail!("{R_SHARD_STRUCTURE}: forbidden manifest nested field {found}");
        }
        ensure!(
            !root.contains_key(k),
            "{R_MANIFEST}: manifest extra key {k} collides with a required field"
        );
        root.insert(k.clone(), v.clone());
    }
    if let Some(found) = manifest_refused_key(&Value::Object(root.clone())) {
        bail!("{R_SHARD_STRUCTURE}: forbidden manifest field {found}");
    }
    Ok(canonical_json(&Value::Object(root)).into_bytes())
}

/// Streaming container pack/publish writer: writes the complete XSTK3 container
/// directly to `out_path` (the `.partial` path) in the deterministic layout with
/// 8-byte aligned members, incrementally hashing each member and the canonical
/// logical digest.  No whole-container `Vec<u8>` and no whole wavelet member
/// copy are materialised; `docs` DocumentTable streams from the document rows
/// and the wavelet member / SA samples stream from their scratch files.  There
/// is no `token_starts` member and no stored SEP/TERM symbol.
pub fn write_xstk3_file(
    req: &Xstk3WriteRequest<'_>,
    out_path: &Path,
) -> Result<Xstk3WriteSummary> {
    let tape = req.tape;
    let gi = req.global_index;
    let policy = BoundaryPolicy::TOKEN_VIRTUAL_END;
    ensure!(
        tape.alphabet == TOKEN_VIRTUAL_END_ALPHABET && tape.policy == policy,
        "{R_HEADER}: XSTK3 v3 token virtual-END alphabet/policy required"
    );
    let docs_table = if let Some(sp) = &tape.spool {
        DocumentTable::from_token_virtual_spool(policy, sp)?
    } else {
        DocumentTable::from_token_rows(policy, &tape.rows, tape.symbol_count)?
    };
    docs_table.validate_tape(tape)?;
    ensure!(
        tape.doc_count >= 1,
        "{R_GLOBAL_TABLE}: XSTK3 requires at least one document row"
    );
    ensure!(
        tape.symbol_count == tape.token_count + 1,
        "{R_GLOBAL_TABLE}: symbol_count must equal token_count + 1"
    );
    ensure!(
        gi.c_table.len() == INTERNAL_SIGMA as usize + 1,
        "{R_C_TABLE}: C table length mismatch"
    );
    ensure!(
        gi.c_table[0] == 0
            && gi.c_table[INTERNAL_SIGMA as usize] == tape.symbol_count
            && gi.c_table[1] - gi.c_table[0] == 1
            && gi.c_table[INTERNAL_SIGMA as usize] - gi.c_table[1] == tape.token_count,
        "{R_C_TABLE}: C table virtual-END accounting mismatch"
    );
    ensure!(
        gi.samples.n == tape.symbol_count
            && gi.samples.count == (tape.symbol_count + SA_STRIDE - 1) / SA_STRIDE,
        "{R_SA_SAMPLE}: SA sample count mismatch"
    );
    ensure!(
        gi.wavelet.n == tape.symbol_count
            && gi.wavelet.levels == WAVELET_LEVELS
            && gi.wavelet.sigma == INTERNAL_SIGMA,
        "{R_WAVELET}: wavelet member geometry mismatch"
    );
    // Pass 1: hash every streamed member without materialising it.
    let (docs_sha, token_counts_sha) = hash_row_members(tape)?;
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
        MemberMeta { id: MEMBER_ID_GLOBAL_C_TABLE, codec: CODEC_GLOBAL_C_TABLE, count: u64::from(INTERNAL_SIGMA) + 1, bytes: c_bytes.len() as u64, sha256: c_sha },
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
        !metas.iter().any(|m| (16..=31).contains(&m.id) || m.id == MEMBER_ID_TOKEN_STARTS),
        "{R_SHARD_STRUCTURE}: forbidden member id in new container"
    );
    ensure!(
        metas.len() + 1 >= 5,
        "{R_GLOBAL_TABLE}: XSTK3 container requires at least 5 members"
    );
    let mut h = Xstk3Header {
        format_version: FORMAT_VERSION,
        flags: 0,
        header_bytes: HEADER_BYTES as u32,
        member_entry_bytes: MEMBER_ENTRY_BYTES as u32,
        file_bytes: 0,
        member_directory_offset: 0,
        member_count: 0,
        public_token_space: PUBLIC_TOKEN_SPACE,
        vocab_size: VOCAB_SIZE,
        content_min: CONTENT_MIN,
        content_max: CONTENT_MAX,
        public_sep_id: SEP_ID,
        internal_end_code: INTERNAL_END_CODE,
        internal_symbol_bias: INTERNAL_SYMBOL_BIAS,
        internal_sigma: INTERNAL_SIGMA,
        internal_content_max: INTERNAL_CONTENT_MAX,
        wavelet_levels: WAVELET_LEVELS,
        rank_block_bits: RANK_BLOCK_BITS,
        sa_stride: SA_STRIDE as u32,
        policy_id: req.policy_id,
        orientation_id: ORIENTATION_ID,
        hash_id: HASH_ID_SHA256,
        input_mode_id: req.input_mode_id,
        global_suffix_codec_id: GLOBAL_SUFFIX_CODEC_ID,
        boundary_policy_id: BOUNDARY_POLICY_ID,
        doc_count: tape.doc_count,
        token_count: tape.token_count,
        symbol_count: tape.symbol_count,
        virtual_end_count: 1,
        execution_range_count: gi.range_count,
        identity,
        manifest_member_offset: 0,
        manifest_member_bytes: 0,
        manifest_member_sha256: [0; 32],
        word_bits: WORD_BITS,
    };
    ensure!(
        h.virtual_end_count == 1 && h.symbol_count == h.token_count + 1,
        "{R_VIRTUAL_END_POLICY}: global boundary policy not satisfied"
    );
    ensure!(
        (h.policy_id == POLICY_ID_A3 || h.policy_id == POLICY_ID_A10)
            && (1..=3).contains(&h.input_mode_id),
        "{R_HEADER}: policy/input_mode id invalid"
    );
    let dir_small: Vec<(u32, u64, [u8; 32])> = metas
        .iter()
        .map(|m| (m.id, m.bytes, m.sha256))
        .collect();
    h.identity.logical_index_sha256 = compute_logical_digest(&h, &dir_small);
    let manifest_bytes = build_manifest_from_meta(&h, &metas, req, span_policy_id)?;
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
    footer.extend_from_slice(MAGIC_XSTK3);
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
    Ok(Xstk3WriteSummary {
        file_bytes: h.file_bytes,
        member_count: h.member_count,
        logical_index_sha256: h.identity.logical_index_sha256,
        docs_sha256: h.identity.docs_sha256,
        token_counts_sha256: h.identity.token_counts_sha256,
        file_sha256: file_sha,
    })
}

/// Test/small helper: stream the container to a temp file and return its bytes.
pub fn build_xstk3_bytes(req: Xstk3WriteRequest<'_>) -> Result<(Vec<u8>, Xstk3WriteSummary)> {
    let dir = tempfile::tempdir()?;
    let path = dir.path().join("container.xstk3");
    let summary = write_xstk3_file(&req, &path)?;
    let bytes = std::fs::read(&path)?;
    Ok((bytes, summary))
}

// ------------------------------------------------------------------ reader

pub struct Xstk3Index {
    header: Xstk3Header,
    manifest: Value,
    entries: Vec<DirEntry>,
    docs: Vec<Xstk3DocRow>,
    doc_table: DocumentTable,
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
pub(crate) fn refused_legacy_xstk1_magic() -> [u8; 8] { let refused_xstk1_magic: [u8; 8] = *b"XSTK1\0\0\0"; refused_xstk1_magic }

fn check_sharded_member_magic(bytes: &[u8]) -> Result<()> {
    ensure!(
        !legacy_magic_refused(bytes),
        "{R_SHARD_STRUCTURE}: historical sharded XSTK1 member magic refused"
    );
    Ok(())
}

/// Fail-closed member magic refusal: XSTT2/token_starts is forbidden, any
/// other XSTK2 member magic is superseded, and legacy sharded magics stay
/// refused by their historical names.
fn check_member_magic_refusal(first: &[u8]) -> Result<()> {
    if first.len() >= 8 && first[0..8] == *REFUSED_TOKEN_STARTS_MAGIC {
        bail!("{R_TOKEN_STARTS_FORBIDDEN}: token_starts member magic XSTT2 is forbidden in XSTK3");
    }
    if first.len() >= 8
        && REFUSED_XSTK2_MEMBER_MAGICS
            .iter()
            .any(|m| first[0..8] == m[..])
    {
        bail!("{R_SUPERSEDED_XSTK2}: superseded XSTK2 member magic refused; no read/migration/fallback");
    }
    check_sharded_member_magic(first)
}

impl Xstk3Index {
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
                "{R_FORMAT_REFUSED}: {path} is an SXI2 byte container, not an XSTK3 global token index"
            );
        }
        if head.len() >= 8 && head[0..8] == *REFUSED_XSTK2_MAGIC {
            bail!(
                "{R_SUPERSEDED_XSTK2}: {path} is a superseded XSTK2 v2 token index; XSTK3 refuses XSTK2 by name with no read/migration/fallback"
            );
        }
        if head.len() >= 8 && head[0..8] == refused_legacy_xstk1_magic() {
            bail!(
                "{R_SHARDED_XSTK1}: legacy sharded XSTK1 magic refused; no read/migration/fallback"
            );
        }
        if legacy_magic_refused(&head) {
            bail!("{R_SHARD_STRUCTURE}: historical sharded XSTK1 magic refused");
        }
        ensure!(
            file_len >= HEADER_BYTES as u64,
            "{R_TRUNCATED}: container shorter than 560 B header"
        );
        let hbytes = read_region(&file, 0, HEADER_BYTES as u64)?;
        ensure!(
            &hbytes[0..8] == MAGIC_XSTK3,
            "{R_VERSION}: bad magic; expected XSTK3"
        );
        let ver = ru32(&hbytes, 8);
        if ver == 1 {
            bail!("{R_SHARDED_XSTK1}: format_version 1 is sharded XSTK1; refused");
        }
        if ver == 2 {
            bail!("{R_SUPERSEDED_XSTK2}: format_version 2 is superseded XSTK2; refused");
        }
        ensure!(ver == FORMAT_VERSION, "{R_VERSION}: format_version must be 3");
        ensure!(ru32(&hbytes, 12) == 0, "{R_VERSION}: flags must be 0 in v3");
        ensure!(
            ru32(&hbytes, 16) == HEADER_BYTES as u32,
            "{R_VERSION}: header_bytes must be 560"
        );
        ensure!(
            ru32(&hbytes, 20) == MEMBER_ENTRY_BYTES as u32,
            "{R_VERSION}: member_entry_bytes must be 72"
        );
        let h = Xstk3Header::parse(&hbytes[..HEADER_BYTES]);
        ensure!(
            h.public_token_space == PUBLIC_TOKEN_SPACE
                && h.vocab_size == VOCAB_SIZE
                && h.content_min == CONTENT_MIN
                && h.content_max == CONTENT_MAX
                && h.public_sep_id == SEP_ID
                && h.internal_end_code == INTERNAL_END_CODE
                && h.internal_symbol_bias == INTERNAL_SYMBOL_BIAS
                && h.internal_sigma == INTERNAL_SIGMA
                && h.internal_content_max == INTERNAL_CONTENT_MAX
                && h.word_bits == WORD_BITS,
            "{R_HEADER}: public/internal alphabet fields disagree with XSTK3 v3"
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
            h.orientation_id == ORIENTATION_ID,
            "{R_HEADER}: orientation_id must be 3 (token_reversed_virtual_end_cyclic_bwt)"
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
            h.boundary_policy_id == BOUNDARY_POLICY_ID,
            "{R_HEADER}: boundary_policy_id must be 1 (token_virtual_end_document_table_v1)"
        );
        ensure!(
            h.virtual_end_count == 1,
            "{R_VIRTUAL_END_POLICY}: virtual_end_count must be exactly 1"
        );
        ensure!(
            h.doc_count >= 1,
            "{R_GLOBAL_TABLE}: doc_count must be nonzero"
        );
        ensure!(
            h.token_count < u64::MAX && h.symbol_count == h.token_count + 1,
            "{R_GLOBAL_TABLE}: symbol_count != token_count + 1"
        );
        ensure!(
            h.file_bytes == file_len,
            "{R_HEADER}: file_bytes disagrees with actual file size"
        );
        let dir_off = h.member_directory_offset;
        let dir_bytes = u64::from(h.member_count) * MEMBER_ENTRY_BYTES as u64;
        ensure!(
            h.member_count >= 5 && h.member_count <= 64,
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
            &fbuf[0..8] == MAGIC_XSTK3,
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
            if e.member_id == MEMBER_ID_TOKEN_STARTS {
                bail!("{R_TOKEN_STARTS_FORBIDDEN}: member id 3 (token_starts) is forbidden in XSTK3");
            }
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
            let member_end = e
                .offset
                .checked_add(e.bytes)
                .ok_or_else(|| anyhow!("{R_TRUNCATED}: member extent overflow"))?;
            ensure!(
                member_end <= dir_off,
                "{R_TRUNCATED}: member extends past payload region"
            );
            if e.offset > prev_end {
                ensure!(
                    region_is_zero(&file, prev_end, e.offset - prev_end)?,
                    "{R_FOOTER}: nonzero member alignment padding"
                );
            }
            prev_end = member_end;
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
        // preserved) and old-format/sharded member magic refusal.
        for e in &entries {
            ensure!(
                sha256_file_region(&file, e.offset, e.bytes)? == e.sha256,
                "{R_MEMBER_SHA}: member sha256 mismatch id {}",
                e.member_id
            );
            let first = read_region(&file, e.offset, e.bytes.min(8))?;
            check_member_magic_refusal(&first)?;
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
        // ---- docs DocumentTable member (XSTD3, content-token ordinals)
        let mut docs = Vec::new();
        let doc_table: DocumentTable;
        {
            let bv = member(MEMBER_ID_DOCS)?;
            let b = bv.as_slice();
            ensure!(b.len() >= 32, "{R_GLOBAL_TABLE}: docs member too short");
            if &b[0..8] == REFUSED_TOKEN_STARTS_MAGIC {
                bail!("{R_TOKEN_STARTS_FORBIDDEN}: XSTT2 token_starts magic refused");
            }
            ensure!(
                &b[0..8] == MAGIC_DOCS,
                "{R_GLOBAL_TABLE}: bad docs member magic (expected XSTD3)"
            );
            let v = ru32(b, 8);
            if v == 1 {
                bail!("{R_SHARDED_XSTK1}: docs member version 1 is sharded XSTK1");
            }
            if v == 2 {
                bail!("{R_SUPERSEDED_XSTK2}: docs member version 2 is superseded XSTK2");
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
            let mut starts = Vec::with_capacity(dc as usize);
            let mut ends = Vec::with_capacity(dc as usize);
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
                starts.push(token_first);
                let end = token_first
                    .checked_add(u64::from(cnt))
                    .ok_or_else(|| anyhow!("{R_GLOBAL_TABLE}: docs extent overflow"))?;
                ends.push(end);
                let virtual_start = token_first.checked_add(d).ok_or_else(|| {
                    anyhow!("{R_GLOBAL_TABLE}: derived virtual content start overflow")
                })?;
                let virtual_end = virtual_start
                    .checked_add(u64::from(cnt))
                    .ok_or_else(|| anyhow!("{R_GLOBAL_TABLE}: derived virtual content end overflow"))?;
                docs.push(Xstk3DocRow {
                    token_first_global: token_first,
                    token_count: cnt,
                    empty: cnt == 0,
                    content_start: virtual_start,
                    content_end: virtual_end,
                    sep_pos: virtual_end,
                });
                counts_bytes.extend_from_slice(&cnt.to_le_bytes());
                expect_first = end;
                sum += u64::from(cnt);
            }
            ensure!(
                sum == h.token_count && expect_first == h.token_count,
                "{R_GLOBAL_TABLE}: docs token sum != token_count"
            );
            ensure!(
                sha256_bytes(&counts_bytes) == h.identity.token_counts_sha256,
                "{R_IDENTITY}: token_counts_sha256 disagrees with docs token counts"
            );
            let table = DocumentTable {
                policy: BoundaryPolicy::TOKEN_VIRTUAL_END,
                starts,
                ends,
                corpus_len: tc,
            };
            table
                .validate()
                .map_err(|e| anyhow!("{R_GLOBAL_TABLE}: docs DocumentTable invalid: {e}"))?;
            ensure!(
                table.doc_count() as u64 == dc && table.corpus_len == tc,
                "{R_GLOBAL_TABLE}: docs DocumentTable geometry mismatch"
            );
            doc_table = table;
        }
        // ---- global C table (XGTC3, sigma+1 entries, END code 0 freq 1)
        let mut c_table = Vec::new();
        {
            let bv = member(MEMBER_ID_GLOBAL_C_TABLE)?;
            let b = bv.as_slice();
            ensure!(b.len() >= 24, "{R_C_TABLE}: C table member too short");
            ensure!(
                &b[0..8] == MAGIC_C_TABLE,
                "{R_C_TABLE}: bad C table magic (expected XGTC3)"
            );
            let v = ru32(b, 8);
            if v == 1 {
                bail!("{R_SHARDED_XSTK1}: C table version 1");
            }
            if v == 2 {
                bail!("{R_SUPERSEDED_XSTK2}: C table version 2 is superseded XSTK2");
            }
            ensure!(v == FORMAT_VERSION, "{R_VERSION}: C table member version");
            ensure!(
                ru32(b, 12) == INTERNAL_SIGMA,
                "{R_C_TABLE}: C table sigma must be 100279"
            );
            ensure!(
                ru64(b, 16) == h.symbol_count,
                "{R_C_TABLE}: C table symbol_count mismatch"
            );
            ensure!(
                b.len() as u64 == 24 + (u64::from(INTERNAL_SIGMA) + 1) * 8,
                "{R_C_TABLE}: C table extent"
            );
            c_table.reserve(INTERNAL_SIGMA as usize + 1);
            for i in 0..=INTERNAL_SIGMA as usize {
                c_table.push(ru64(b, 24 + 8 * i));
            }
            ensure!(
                c_table[0] == 0 && c_table[INTERNAL_SIGMA as usize] == h.symbol_count,
                "{R_C_TABLE}: C table bounds"
            );
            for s in 0..INTERNAL_SIGMA as usize {
                ensure!(
                    c_table[s] <= c_table[s + 1],
                    "{R_C_TABLE}: C table not monotone"
                );
            }
            ensure!(
                c_table[1] - c_table[0] == 1,
                "{R_C_TABLE}: C table END code 0 frequency != 1"
            );
            ensure!(
                c_table[INTERNAL_SIGMA as usize] - c_table[1] == h.token_count,
                "{R_C_TABLE}: C table content frequency != token_count"
            );
        }
        // ---- wavelet (streamed directly from the container file region)
        let we = entry_of(MEMBER_ID_GLOBAL_WAVELET)?;
        let wavelet = WaveletGlobal::from_file_region(
            &file,
            we.offset,
            we.bytes,
            TOKEN_VIRTUAL_END_ALPHABET,
        )?;
        ensure!(
            wavelet.n == h.symbol_count,
            "{R_WAVELET}: wavelet symbol_count mismatch"
        );
        ensure!(
            wavelet.levels == WAVELET_LEVELS && wavelet.sigma == INTERNAL_SIGMA,
            "{R_WAVELET}: wavelet schema mismatch"
        );
        {
            let mut steps = 0u64;
            let hist = wavelet.histogram(0, h.symbol_count, &mut steps);
            let mut sum = 0u64;
            for (&sym, &cnt) in &hist {
                if sym == TERM_ID {
                    bail!("{R_TERM_RETIRED}: wavelet carries retired TERM symbol {sym}");
                }
                ensure!(
                    sym < INTERNAL_SIGMA,
                    "{R_WAVELET}: wavelet histogram symbol {sym} outside internal alphabet"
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
        // ---- SA samples (XGSA3, stride 64, count ceil(N/64))
        let mut samples = Vec::new();
        {
            let bv = member(MEMBER_ID_GLOBAL_SA_SAMPLES)?;
            let b = bv.as_slice();
            ensure!(b.len() >= 32, "{R_SA_SAMPLE}: SA samples member too short");
            ensure!(
                &b[0..8] == MAGIC_SA_SAMPLES,
                "{R_SA_SAMPLE}: bad SA samples magic (expected XGSA3)"
            );
            let v = ru32(b, 8);
            if v == 1 {
                bail!("{R_SHARDED_XSTK1}: SA samples version 1");
            }
            if v == 2 {
                bail!("{R_SUPERSEDED_XSTK2}: SA samples version 2 is superseded XSTK2");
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
        // ---- optional exec_range_dir (never read by query; excluded from logical digest)
        if h.execution_range_count > 0 {
            let bv = member(MEMBER_ID_EXEC_RANGE_DIR)?;
            let b = bv.as_slice();
            ensure!(b.len() >= 32, "{R_RANGE_DIR}: exec_range_dir too short");
            ensure!(
                &b[0..8] == MAGIC_EXEC_RANGE_DIR,
                "{R_RANGE_DIR}: bad exec_range_dir magic (expected XSRD3)"
            );
            let v = ru32(b, 8);
            if v == 1 {
                bail!("{R_SHARDED_XSTK1}: exec_range_dir version 1");
            }
            if v == 2 {
                bail!("{R_SUPERSEDED_XSTK2}: exec_range_dir version 2 is superseded XSTK2");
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
        // ---- optional span_binding (XSPB3, 248 B exact)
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
                "{R_UNSUPPORTED_MEMBER}: span_binding member too short (field list requires 248 B)"
            );
            ensure!(
                &b[0..8] == MAGIC_SPAN_BINDING,
                "{R_UNSUPPORTED_MEMBER}: bad span_binding magic (expected XSPB3)"
            );
            let v = ru32(b, 8);
            if v == 1 {
                bail!("{R_SHARDED_XSTK1}: span_binding version 1");
            }
            if v == 2 {
                bail!("{R_SUPERSEDED_XSTK2}: span_binding version 2 is superseded XSTK2");
            }
            ensure!(v == FORMAT_VERSION, "{R_VERSION}: span_binding version");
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
        // ---- manifest agreement (canonical JSON schema v3)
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
            need_str("container_schema")? == CONTAINER_SCHEMA,
            "{R_MANIFEST}: container_schema must be {CONTAINER_SCHEMA}"
        );
        ensure!(
            need_str("container_magic")? == "XSTK3"
                && need_str("docs_magic")? == "XSTD3"
                && need_str("exec_range_dir_magic")? == "XSRD3"
                && need_str("span_binding_magic")? == "XSPB3"
                && need_str("global_c_table_magic")? == "XGTC3"
                && need_str("global_wavelet_magic")? == "XGWV3"
                && need_str("global_sa_samples_magic")? == "XGSA3"
                && need_num("header_bytes")? == HEADER_BYTES as u64
                && need_num("member_entry_bytes")? == MEMBER_ENTRY_BYTES as u64
                && need_num("footer_bytes")? == FOOTER_BYTES as u64,
            "{R_MANIFEST}: manifest container/member magic and layout bindings disagree"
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
                && need_num("hash_id")? == u64::from(h.hash_id)
                && need_num("boundary_policy_id")? == u64::from(h.boundary_policy_id),
            "{R_MANIFEST}: manifest id fields disagree with header"
        );
        ensure!(
            need_str("global_suffix_codec")? == GLOBAL_SUFFIX_CODEC
                && need_str("boundary_policy")? == BOUNDARY_POLICY
                && need_str("orientation")? == "token_reversed_virtual_end_cyclic_bwt",
            "{R_MANIFEST}: manifest policy/codec/orientation names disagree"
        );
        ensure!(
            need_num("retired_term_id")? == u64::from(TERM_ID)
                && need_num("virtual_sep_branch")? == u64::from(SEP_ID)
                && need_num("stored_separators")? == 0
                && need_num("stored_terminators")? == 0
                && obj.get("no_cross_document").and_then(Value::as_bool) == Some(true),
            "{R_MANIFEST}: manifest virtual-END/NO-CROSS policy disagrees"
        );
        ensure!(
            need_num("public_token_space")? == u64::from(h.public_token_space)
                && need_num("vocab_size")? == u64::from(h.vocab_size)
                && need_num("content_min")? == u64::from(h.content_min)
                && need_num("content_max")? == u64::from(h.content_max)
                && need_num("public_sep_id")? == u64::from(h.public_sep_id)
                && need_num("internal_end_code")? == u64::from(h.internal_end_code)
                && need_num("internal_symbol_bias")? == u64::from(h.internal_symbol_bias)
                && need_num("internal_sigma")? == u64::from(h.internal_sigma)
                && need_num("internal_content_max")? == u64::from(h.internal_content_max)
                && need_num("word_bits")? == u64::from(h.word_bits),
            "{R_MANIFEST}: manifest alphabet fields disagree with header"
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
                && need_num("virtual_end_count")? == h.virtual_end_count
                && need_num("execution_range_count")? == h.execution_range_count,
            "{R_MANIFEST}: manifest counts disagree with header"
        );
        let pub_alpha = obj
            .get("public_alphabet")
            .and_then(Value::as_object)
            .ok_or_else(|| anyhow!("{R_MANIFEST}: manifest public_alphabet block missing"))?;
        ensure!(
            pub_alpha.get("public_token_space").and_then(Value::as_u64) == Some(u64::from(h.public_token_space))
                && pub_alpha.get("vocab_size").and_then(Value::as_u64) == Some(u64::from(h.vocab_size))
                && pub_alpha.get("content_min").and_then(Value::as_u64) == Some(u64::from(h.content_min))
                && pub_alpha.get("content_max").and_then(Value::as_u64) == Some(u64::from(h.content_max))
                && pub_alpha.get("public_sep_id").and_then(Value::as_u64) == Some(u64::from(h.public_sep_id))
                && pub_alpha.get("virtual_sep_branch").and_then(Value::as_u64) == Some(u64::from(h.public_sep_id)),
            "{R_MANIFEST}: manifest public_alphabet block disagrees with header"
        );
        let int_alpha = obj
            .get("internal_alphabet")
            .and_then(Value::as_object)
            .ok_or_else(|| anyhow!("{R_MANIFEST}: manifest internal_alphabet block missing"))?;
        ensure!(
            int_alpha.get("end_code").and_then(Value::as_u64) == Some(u64::from(h.internal_end_code))
                && int_alpha.get("symbol_bias").and_then(Value::as_u64) == Some(u64::from(h.internal_symbol_bias))
                && int_alpha.get("sigma").and_then(Value::as_u64) == Some(u64::from(h.internal_sigma))
                && int_alpha.get("content_max").and_then(Value::as_u64) == Some(u64::from(h.internal_content_max))
                && int_alpha.get("word_bits").and_then(Value::as_u64) == Some(u64::from(h.word_bits)),
            "{R_MANIFEST}: manifest internal_alphabet block disagrees with header"
        );
        ensure!(
            !need_str("document_table")?.is_empty() && !need_str("all_empty_edge")?.is_empty(),
            "{R_MANIFEST}: manifest DocumentTable/all-empty statements missing"
        );
        ensure!(
            need_str("retired_term_policy")?.contains("retired"),
            "{R_MANIFEST}: manifest retired TERM policy missing"
        );
        ensure!(
            need_str("span_source_policy")? == span_policy_name(span_policy),
            "{R_MANIFEST}: manifest span_source_policy disagrees with span_binding"
        );
        if let Some(found) = manifest_refused_key(&manifest) {
            bail!("{R_SHARD_STRUCTURE}: forbidden/retired manifest field {found}");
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
        let global_tables = obj
            .get("global_tables")
            .and_then(Value::as_object)
            .ok_or_else(|| anyhow!("{R_MANIFEST}: manifest global_tables missing"))?;
        for mid in [
            MEMBER_ID_DOCS,
            MEMBER_ID_GLOBAL_C_TABLE,
            MEMBER_ID_GLOBAL_WAVELET,
            MEMBER_ID_GLOBAL_SA_SAMPLES,
        ] {
            let e = entry_of(mid)?;
            let r = global_tables
                .get(&mid.to_string())
                .and_then(Value::as_object)
                .ok_or_else(|| anyhow!("{R_MANIFEST}: manifest global_tables missing member {mid}"))?;
            ensure!(
                r.get("bytes").and_then(Value::as_u64) == Some(e.bytes)
                    && r.get("codec").and_then(Value::as_u64) == Some(u64::from(e.codec))
                    && r.get("count").and_then(Value::as_u64) == Some(e.count)
                    && r.get("sha256")
                        .and_then(Value::as_str)
                        .and_then(|s| hex_to_bytes32(s, "global_tables").ok())
                        == Some(e.sha256),
                "{R_MANIFEST}: manifest global_tables entry disagrees for member {mid}"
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
            doc_table,
            c_table,
            wavelet,
            samples,
            span_policy,
            span_hashes,
            span_tier1,
            open_ms,
        })
    }

    pub fn header(&self) -> &Xstk3Header {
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

    pub fn doc_row(&self, doc_id: u64) -> Result<Xstk3DocRow> {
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
                && h.virtual_end_count == 1
                && h.symbol_count == h.token_count + 1,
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
    /// a public content token maps it to internal code `t+1` and performs one
    /// generic FM step; depth is tracked by the caller.
    pub fn root_interval(&self) -> (u64, u64) {
        (0, self.header.symbol_count)
    }

    /// Append one public content token to a context interval. The internal
    /// adapter mapping is `public token t -> internal code t+1`; SEP/TERM are
    /// never context tokens.
    pub fn extend_interval(&self, lo: u64, hi: u64, token: u32) -> Result<(u64, u64, u64)> {
        ensure!(
            token <= CONTENT_MAX,
            "{R_QUERY_INCONSISTENT}: token {token} is not a public content token (0..={CONTENT_MAX})"
        );
        self.extend_interval_internal(lo, hi, token + INTERNAL_SYMBOL_BIAS)
    }

    /// Append one internal tape code to a context interval (generic global FM
    /// step). Codes are `0..=100278`; TERM `100279` is retired and refused.
    fn extend_interval_internal(&self, lo: u64, hi: u64, code: u32) -> Result<(u64, u64, u64)> {
        let n = self.header.symbol_count;
        ensure!(
            lo <= hi && hi <= n,
            "{R_QUERY_INCONSISTENT}: context interval [{lo},{hi}) outside symbol_count {n}"
        );
        if code == TERM_ID {
            bail!("{R_TERM_RETIRED}: TERM {code} is retired and never a stored symbol or context token");
        }
        ensure!(
            code < INTERNAL_SIGMA,
            "{R_QUERY_INCONSISTENT}: internal code {code} outside internal alphabet 0..={}",
            INTERNAL_SIGMA - 1
        );
        let mut steps = 0u64;
        let c = self.c_table[code as usize];
        let rlo = self.wavelet.rank_symbol(code, lo, &mut steps);
        let rhi = self.wavelet.rank_symbol(code, hi, &mut steps);
        let nlo = c + rlo;
        let nhi = c + rhi;
        ensure!(
            nlo <= nhi && nhi <= n,
            "{R_QUERY_INCONSISTENT}: extended interval [{nlo},{nhi}) outside symbol_count {n}"
        );
        Ok((nlo, nhi, steps))
    }

    /// One global FM backward search for a public content-token pattern,
    /// returning the candidate interval `[lo,hi)` and FM rank steps without
    /// performing DocumentTable validation.  Callers that apply an exact budget
    /// check candidate rows before validating.
    pub fn search_interval(&self, pattern: &[u32]) -> Result<(u64, u64, u64)> {
        let mut lo = 0u64;
        let mut hi = self.header.symbol_count;
        let mut steps = 0u64;
        for &t in pattern {
            let (nlo, nhi, st) = self.extend_interval(lo, hi, t)?;
            steps += st;
            lo = nlo;
            hi = nhi;
            if lo >= hi {
                return Ok((0, 0, steps));
            }
        }
        Ok((lo, hi, steps))
    }

    /// Validate candidate rows in `[lo,hi)` at known context `depth` and
    /// return the semantic XSTK3 next-symbol histogram.  Every valid row is
    /// located via SA samples/LF and classified against the DocumentTable:
    /// cross-document pseudo-rows are excluded, a document-end occurrence is
    /// the virtual SEP branch `100278`, and interior occurrences decode the
    /// stored next content code `c -> public c-1`.  No row is sampled, capped,
    /// or silently skipped; invalid/leaked symbols fail closed.
    pub fn query_interval(
        &self,
        lo: u64,
        hi: u64,
        depth: u64,
    ) -> Result<Xstk3Query> {
        let n = self.header.symbol_count;
        ensure!(
            lo <= hi && hi <= n,
            "{R_QUERY_INCONSISTENT}: interval [{lo},{hi}) outside symbol_count {n}"
        );
        if depth == 0 || lo >= hi {
            return Ok(Xstk3Query {
                status: "OFF_CORPUS",
                raw_support: 0,
                content_support: 0,
                sep_count: 0,
                histogram: BTreeMap::new(),
                distinct_symbols: 0,
                candidate_rows: 0,
                valid_rows: 0,
                wavelet_rank_steps: 0,
                sa_samples_used: 0,
                token_lf_steps: 0,
                max_token_lf_steps: 0,
                document_table_touches: 0,
                lo: 0,
                hi: 0,
            });
        }
        let mut cost = ScanCost::default();
        cost.candidate_rows = hi - lo;
        let mut histogram: BTreeMap<u32, u64> = BTreeMap::new();
        for row in lo..hi {
            if let Some(c) = self.classify_row(row, depth, &mut cost)? {
                ensure!(
                    c.next_symbol != TERM_ID,
                    "{R_QUERY_INCONSISTENT}: TERM leaked into next-symbol histogram"
                );
                *histogram.entry(c.next_symbol).or_insert(0) += 1;
            }
        }
        let mut raw_support = 0u64;
        let mut content_support = 0u64;
        let mut sep_count = 0u64;
        for (&sym, &cnt) in &histogram {
            ensure!(cnt > 0, "{R_QUERY_INCONSISTENT}: zero histogram count");
            ensure!(
                sym != TERM_ID,
                "{R_QUERY_INCONSISTENT}: TERM leaked into next-symbol histogram"
            );
            if sym == SEP_ID {
                sep_count += cnt;
            } else {
                ensure!(
                    sym <= CONTENT_MAX,
                    "{R_QUERY_INCONSISTENT}: non-content non-SEP next symbol {sym}"
                );
                content_support += cnt;
            }
            raw_support += cnt;
        }
        ensure!(
            content_support + sep_count == raw_support && raw_support <= cost.candidate_rows,
            "{R_QUERY_INCONSISTENT}: histogram accounting mismatch"
        );
        let distinct_symbols = histogram.len();
        let status = if raw_support == 0 {
            "OFF_CORPUS"
        } else if distinct_symbols == 1 {
            "FORCED"
        } else {
            "FORK"
        };
        Ok(Xstk3Query {
            status,
            raw_support,
            content_support,
            sep_count,
            histogram,
            distinct_symbols,
            candidate_rows: cost.candidate_rows,
            valid_rows: raw_support,
            wavelet_rank_steps: cost.wavelet_rank_steps,
            sa_samples_used: cost.sa_samples_used,
            token_lf_steps: cost.token_lf_steps,
            max_token_lf_steps: cost.max_token_lf_steps,
            document_table_touches: cost.document_table_touches,
            lo,
            hi,
        })
    }

    /// Exact fixed-size summary over the full validated next-symbol histogram at
    /// an existing interval with known context depth.  All fields are computed
    /// over valid rows only (including virtual SEP, never TERM); optional top-k
    /// is deterministic (-count, symbol asc).
    pub fn summarize_interval(
        &self,
        lo: u64,
        hi: u64,
        depth: u64,
        top_k: u32,
    ) -> Result<Xstk3Summary> {
        ensure!(
            top_k <= SUMMARY_TOPK_MAX,
            "{R_QUERY_INCONSISTENT}: summary top_k {top_k} exceeds {SUMMARY_TOPK_MAX}"
        );
        let n = self.header.symbol_count;
        ensure!(
            lo <= hi && hi <= n,
            "{R_QUERY_INCONSISTENT}: interval [{lo},{hi}) outside symbol_count {n}"
        );
        if depth == 0 || lo >= hi {
            let empty = BTreeMap::new();
            return Xstk3Summary::from_histogram(&empty, 0, 0, 0, top_k);
        }
        let mut cost = ScanCost::default();
        cost.candidate_rows = hi - lo;
        let mut histogram: BTreeMap<u32, u64> = BTreeMap::new();
        for row in lo..hi {
            if let Some(c) = self.classify_row(row, depth, &mut cost)? {
                *histogram.entry(c.next_symbol).or_insert(0) += 1;
            }
        }
        let mut acc = SummaryAcc::new(top_k);
        let mut raw_support = 0u64;
        let mut sep_count = 0u64;
        for (&sym, &cnt) in &histogram {
            raw_support += cnt;
            if sym == SEP_ID {
                sep_count += cnt;
            }
            acc.add(sym, cnt)?;
        }
        ensure!(
            raw_support <= cost.candidate_rows,
            "{R_QUERY_INCONSISTENT}: summary support exceeds candidate rows"
        );
        acc.finish(raw_support, raw_support - sep_count, sep_count)
    }

    /// Exact count of one public next-symbol branch (content or virtual SEP at
    /// an interval with known depth) plus the exact validated raw support.
    /// TERM and symbols above SEP are refused; empty/depth-0 returns (0,0).
    pub fn count_interval_symbol(
        &self,
        lo: u64,
        hi: u64,
        depth: u64,
        symbol: u32,
    ) -> Result<(u64, u64)> {
        let n = self.header.symbol_count;
        ensure!(
            lo <= hi && hi <= n,
            "{R_QUERY_INCONSISTENT}: interval [{lo},{hi}) outside symbol_count {n}"
        );
        if symbol == TERM_ID || symbol > SEP_ID {
            bail!(
                "{R_QUERY_INCONSISTENT}: count symbol {symbol} is not a content token or SEP"
            );
        }
        if depth == 0 || lo >= hi {
            return Ok((0, 0));
        }
        let mut cost = ScanCost::default();
        cost.candidate_rows = hi - lo;
        let mut count = 0u64;
        let mut raw_support = 0u64;
        for row in lo..hi {
            if let Some(c) = self.classify_row(row, depth, &mut cost)? {
                raw_support += 1;
                if c.next_symbol == symbol {
                    count += 1;
                }
            }
        }
        ensure!(
            count <= raw_support && raw_support <= cost.candidate_rows,
            "{R_QUERY_INCONSISTENT}: count accounting mismatch"
        );
        Ok((count, raw_support))
    }

    /// One global FM backward search and one validated next-symbol histogram.
    pub fn search(&self, pattern: &[u32]) -> Result<Xstk3Query> {
        let (lo, hi, steps) = self.search_interval(pattern)?;
        let mut q = self.query_interval(lo, hi, pattern.len() as u64)?;
        q.wavelet_rank_steps += steps;
        Ok(q)
    }

    /// Locate at most `limit` valid occurrences via global SA samples, LF, and
    /// DocumentTable validation.
    pub fn locate_occurrences(
        &self,
        pattern: &[u32],
        iq: &Xstk3Query,
        limit: u64,
    ) -> Result<LocateResult> {
        self.locate_interval(iq.lo, iq.hi, pattern.len() as u64, limit)
    }

    /// Locate valid occurrences of an existing interval with known context
    /// depth.  The full candidate interval is validated to obtain the exact
    /// semantic support; `limit` bounds emitted occurrences only.  Cross-doc
    /// pseudo-rows are excluded, document ends are classified as virtual SEP,
    /// and `rows_located` counts valid returned occurrences.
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
        let mut valid_support = 0u64;
        let mut cost = ScanCost::default();
        cost.candidate_rows = hi - lo;
        for row in lo..hi {
            if let Some(c) = self.classify_row(row, depth, &mut cost)? {
                valid_support += 1;
                if (occurrences.len() as u64) < limit {
                    occurrences.push(Xstk3Occurrence {
                        row,
                        doc_id: c.doc_id,
                        token_index_local: c.token_index_local,
                        token_global_index: c.token_global_index,
                        next_symbol: c.next_symbol,
                        end_is_doc_end: c.end_is_doc_end,
                    });
                }
            }
        }
        let rows_located = occurrences.len() as u64;
        Ok(LocateResult {
            occurrences,
            rows_located,
            valid_support,
            token_lf_steps: cost.token_lf_steps,
            max_token_lf_steps: cost.max_token_lf_steps,
            wavelet_rank_steps: cost.wavelet_rank_steps,
            sa_samples_used: cost.sa_samples_used,
            document_table_touches: cost.document_table_touches,
            truncated: valid_support > rows_located,
            candidate_rows: hi - lo,
        })
    }

    /// Reconstruct the forward content-token start ordinal `p` of one candidate
    /// row at known `depth` and classify its document validity and semantic
    /// next symbol against the DocumentTable.  Returns `Ok(None)` only for a
    /// cross-document pseudo-occurrence (excluded); any index/bounds/symbol
    /// inconsistency fails closed.
    fn classify_row(
        &self,
        row: u64,
        depth: u64,
        cost: &mut ScanCost,
    ) -> Result<Option<ClassifiedRow>> {
        let n = self.header.symbol_count;
        let t = self.header.token_count;
        ensure!(
            depth >= 1,
            "{R_QUERY_INCONSISTENT}: row validation requires depth >= 1"
        );
        let mut cur = row;
        let mut steps = 0u64;
        while cur % SA_STRIDE != 0 {
            let sym = self.wavelet.access(cur, &mut cost.wavelet_rank_steps);
            if sym == TERM_ID {
                bail!("{R_TERM_RETIRED}: retired TERM symbol {sym} in wavelet row {cur}");
            }
            ensure!(
                sym < INTERNAL_SIGMA,
                "{R_QUERY_INCONSISTENT}: internal symbol {sym} outside alphabet at row {cur}"
            );
            let lf = self.c_table[sym as usize]
                + self.wavelet.rank_symbol(sym, cur, &mut cost.wavelet_rank_steps);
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
        cost.sa_samples_used += 1;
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
        ensure!(
            p < t,
            "{R_QUERY_INCONSISTENT}: reconstructed occurrence start {p} outside content [0,{t})"
        );
        let pattern_end = p
            .checked_add(depth)
            .ok_or_else(|| anyhow!("{R_QUERY_INCONSISTENT}: occurrence end overflow"))?;
        ensure!(
            pattern_end <= t,
            "{R_QUERY_INCONSISTENT}: occurrence end {pattern_end} past token_count {t}"
        );
        let (doc_id, remaining) = self.doc_table.locate(p).ok_or_else(|| {
            anyhow!("{R_QUERY_INCONSISTENT}: occurrence start {p} outside every document")
        })?;
        cost.document_table_touches += 1;
        cost.token_lf_steps += steps;
        cost.max_token_lf_steps = cost.max_token_lf_steps.max(steps);
        if depth > remaining {
            // Cross-document pseudo-occurrence created by the content-only tape:
            // excluded from every public semantic answer.
            return Ok(None);
        }
        let (doc_start, _doc_end) = self.doc_table.doc_bounds(doc_id).ok_or_else(|| {
            anyhow!("{R_QUERY_INCONSISTENT}: missing document {doc_id}")
        })?;
        let ends = depth == remaining;
        let raw = self.wavelet.access(row, &mut cost.wavelet_rank_steps);
        let next_symbol = if ends {
            if pattern_end == t {
                ensure!(
                    raw == INTERNAL_END_CODE,
                    "{R_QUERY_INCONSISTENT}: final document end row {row} predecessor {raw} != virtual END"
                );
            } else {
                ensure!(
                    raw >= 1 && raw <= INTERNAL_CONTENT_MAX,
                    "{R_QUERY_INCONSISTENT}: document-end row {row} predecessor {raw} is not content or virtual END"
                );
            }
            SEP_ID
        } else {
            if raw == TERM_ID {
                bail!("{R_TERM_RETIRED}: retired TERM symbol {raw} at row {row}");
            }
            ensure!(
                raw >= 1 && raw <= INTERNAL_CONTENT_MAX,
                "{R_QUERY_INCONSISTENT}: interior row {row} predecessor {raw} is not a content code"
            );
            raw - INTERNAL_SYMBOL_BIAS
        };
        ensure!(
            next_symbol != TERM_ID,
            "{R_QUERY_INCONSISTENT}: TERM next symbol at row {row}"
        );
        Ok(Some(ClassifiedRow {
            doc_id,
            token_index_local: p - doc_start,
            token_global_index: p,
            next_symbol,
            end_is_doc_end: ends,
        }))
    }
}

#[derive(Clone, Copy, Debug, Default)]
struct ScanCost {
    candidate_rows: u64,
    wavelet_rank_steps: u64,
    sa_samples_used: u64,
    token_lf_steps: u64,
    max_token_lf_steps: u64,
    document_table_touches: u64,
}

#[derive(Clone, Copy, Debug)]
struct ClassifiedRow {
    doc_id: u64,
    token_index_local: u64,
    token_global_index: u64,
    next_symbol: u32,
    end_is_doc_end: bool,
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
pub struct Xstk3Summary {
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
    fn finish(self, raw_support: u64, content_support: u64, sep_count: u64) -> Result<Xstk3Summary> {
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
        Ok(Xstk3Summary {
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

impl Xstk3Summary {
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
pub struct Xstk3Query {
    pub status: &'static str,
    pub raw_support: u64,
    pub content_support: u64,
    pub sep_count: u64,
    pub histogram: BTreeMap<u32, u64>,
    pub distinct_symbols: usize,
    pub candidate_rows: u64,
    pub valid_rows: u64,
    pub wavelet_rank_steps: u64,
    pub sa_samples_used: u64,
    pub token_lf_steps: u64,
    pub max_token_lf_steps: u64,
    pub document_table_touches: u64,
    pub lo: u64,
    pub hi: u64,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Xstk3Occurrence {
    pub row: u64,
    pub doc_id: u64,
    pub token_index_local: u64,
    pub token_global_index: u64,
    pub next_symbol: u32,
    pub end_is_doc_end: bool,
}

pub struct LocateResult {
    pub occurrences: Vec<Xstk3Occurrence>,
    pub rows_located: u64,
    pub valid_support: u64,
    pub token_lf_steps: u64,
    pub max_token_lf_steps: u64,
    pub wavelet_rank_steps: u64,
    pub sa_samples_used: u64,
    pub document_table_touches: u64,
    pub truncated: bool,
    pub candidate_rows: u64,
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::symbol_boundary::token_virtual_end_tape;
    use crate::symbol_expansion::{build_global_index, SymbolTape};
    use std::io::Write;

    fn naive_q_order(q: &[u32]) -> Vec<u64> {
        let mut sa: Vec<usize> = (0..q.len()).collect();
        sa.sort_by(|&a, &b| q[a..].cmp(&q[b..]));
        sa.into_iter().map(|v| v as u64).collect()
    }

    fn make_identity() -> Xstk3Identity {
        let mut id = Xstk3Identity::default();
        id.tokenizer_sha256[0] = 1;
        id.raw_sha256[0] = 2;
        id.seps_sha256[0] = 3;
        id.token_id_stream_sha256[0] = 4;
        id
    }

    fn span_binding_for(id: &Xstk3Identity) -> SpanBindingInput {
        SpanBindingInput {
            span_policy_id: 1,
            tokenizer_sha256: id.tokenizer_sha256,
            config_sha256: [5; 32],
            vocab_sha256: [6; 32],
            raw_sha256: id.raw_sha256,
            seps_sha256: id.seps_sha256,
            meta_sha256: [0; 32],
            tier1_manifest_sha256: [0; 32],
        }
    }

    fn build_container_with(
        tokens: &[u32],
        doc_counts: &[u32],
        exec_range_ranks: u64,
        span: bool,
    ) -> Result<(Xstk3Index, Vec<u8>, Xstk3WriteSummary)> {
        let (tape, docs) = token_virtual_end_tape(tokens, doc_counts)?;
        docs.validate_tape(&tape)?;
        let q = tape.index_order_tape();
        let sa = naive_q_order(&q);
        let s4 = tempfile::tempdir().unwrap();
        let gi = build_global_index(&tape, &sa, exec_range_ranks, s4.path())?;
        let out = tempfile::tempdir().unwrap();
        let path = out.path().join("t.xstk3");
        let identity = make_identity();
        let sb = if span { Some(span_binding_for(&identity)) } else { None };
        let req = Xstk3WriteRequest {
            tape: &tape,
            global_index: &gi,
            identity,
            policy_id: POLICY_ID_A3,
            input_mode_id: INPUT_MODE_BUILTIN_DIRECT,
            exec_range_ranks,
            span_binding: sb,
            manifest_extra: Map::new(),
            build_tool: json!({"name": "xsa token-build", "lane": "test"}),
        };
        let summary = write_xstk3_file(&req, &path)?;
        let bytes = std::fs::read(&path)?;
        let idx = Xstk3Index::open(path.to_str().unwrap())?;
        Ok((idx, bytes, summary))
    }

    fn build_container(
        tokens: &[u32],
        doc_counts: &[u32],
    ) -> (Xstk3Index, Vec<u8>, Xstk3WriteSummary) {
        build_container_with(tokens, doc_counts, 0, false).unwrap()
    }

    /// Independent NO-CROSS semantic oracle over the same content/doc table:
    /// the expected old-XSTK2 next-symbol histogram for a content pattern.
    fn oracle_hist(
        tokens: &[u32],
        doc_counts: &[u32],
        pattern: &[u32],
    ) -> BTreeMap<u32, u64> {
        let mut out = BTreeMap::new();
        let depth = pattern.len() as u64;
        let mut start = 0u64;
        for &cnt in doc_counts {
            let end = start + u64::from(cnt);
            if cnt as usize >= pattern.len() && !pattern.is_empty() {
                let last = end - depth + 1;
                let mut p = start;
                while p < last {
                    let s = p as usize;
                    if tokens[s..s + pattern.len()] == *pattern {
                        let next = if p + depth == end {
                            SEP_ID
                        } else {
                            tokens[(p + depth) as usize]
                        };
                        *out.entry(next).or_insert(0) += 1;
                    }
                    p += 1;
                }
            }
            start = end;
        }
        out
    }

    fn oracle_query(tokens: &[u32], doc_counts: &[u32], pattern: &[u32]) -> Xstk3Query {
        let hist = oracle_hist(tokens, doc_counts, pattern);
        let raw: u64 = hist.values().sum();
        let sep = hist.get(&SEP_ID).copied().unwrap_or(0);
        Xstk3Query {
            status: if raw == 0 { "OFF_CORPUS" } else if hist.len() == 1 { "FORCED" } else { "FORK" },
            raw_support: raw,
            content_support: raw - sep,
            sep_count: sep,
            distinct_symbols: hist.len(),
            histogram: hist,
            candidate_rows: 0,
            valid_rows: 0,
            wavelet_rank_steps: 0,
            sa_samples_used: 0,
            token_lf_steps: 0,
            max_token_lf_steps: 0,
            document_table_touches: 0,
            lo: 0,
            hi: 0,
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
        assert!(refuses_sharded_manifest_key("global_terminator_count"));
        assert!(refuses_sharded_manifest_key("separator_count"));
        assert!(refuses_sharded_manifest_key("token_starts"));
        assert!(refuses_sharded_manifest_key("global_sep_positions_sha256"));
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
        assert_eq!(&bytes[0..8], b"XSPB3\0\0\0");
        assert_eq!(ru32(&bytes, 8), 3);
        assert_eq!(ru32(&bytes, 12), 1);
        assert_eq!(ru64(&bytes, 16), 7);
        assert_eq!(MAGIC_XSTK3, b"XSTK3\0\0\0");
        assert_eq!(MAGIC_DOCS, b"XSTD3\0\0\0");
        assert_eq!(MAGIC_C_TABLE, b"XGTC3\0\0\0");
        assert_eq!(MAGIC_WAVELET, b"XGWV3\0\0\0");
        assert_eq!(MAGIC_SA_SAMPLES, b"XGSA3\0\0\0");
        assert_eq!(BOUNDARY_POLICY, "token_virtual_end_document_table_v1");
        assert_eq!(MANIFEST_SCHEMA, "xsa-token-space-index-manifest-v3");
    }

    #[test]
    fn xstk3_writer_reader_roundtrip_and_global_query() {
        let tokens = vec![0u32, 5, 5, 7, 0, 9, 100_277, 5];
        let doc_counts = vec![3u32, 0, 3, 2];
        let (idx, bytes, summary) = build_container(&tokens, &doc_counts);
        assert_eq!(summary.member_count, 5);
        assert_eq!(&bytes[0..8], b"XSTK3\0\0\0");
        let h = idx.header();
        assert_eq!(h.format_version, 3);
        assert_eq!(h.header_bytes, 560);
        assert_eq!(h.doc_count, 4);
        assert_eq!(h.token_count, 8);
        assert_eq!(h.symbol_count, 9);
        assert_eq!(h.virtual_end_count, 1);
        assert_eq!(h.internal_end_code, 0);
        assert_eq!(h.internal_symbol_bias, 1);
        assert_eq!(h.internal_sigma, 100_279);
        assert_eq!(h.internal_content_max, 100_278);
        assert_eq!(h.word_bits, 17);
        assert_eq!(h.orientation_id, 3);
        assert_eq!(h.boundary_policy_id, 1);
        assert_eq!(idx.doc_count(), 4);
        assert_eq!(idx.doc_row(1).unwrap().content_start, 4);
        assert_eq!(idx.doc_row(1).unwrap().token_first_global, 3);
        // Pattern [5]: interior in doc0 (next 5), doc0-end (SEP), doc3-end (SEP).
        let q = idx.search(&[5]).unwrap();
        let oq = oracle_query(&tokens, &doc_counts, &[5]);
        assert_eq!(q.status, oq.status);
        assert_eq!(q.raw_support, 3);
        assert_eq!(q.content_support, 1);
        assert_eq!(q.sep_count, 2);
        assert_eq!(q.histogram, oq.histogram);
        assert_eq!(q.histogram.get(&5).copied(), Some(1));
        assert_eq!(q.histogram.get(&SEP_ID).copied(), Some(2));
        assert_eq!(q.histogram.get(&TERM_ID), None);
        assert_eq!(q.candidate_rows, q.hi - q.lo);
        assert!(q.valid_rows <= q.candidate_rows);
        assert!(q.document_table_touches > 0);
        // Pattern [5,7] only occurs across doc0's end into doc2 (doc1 empty):
        // the cross-document pseudo-occurrence is excluded.
        let cross = idx.search(&[5, 7]).unwrap();
        assert_eq!(cross.status, "OFF_CORPUS");
        assert_eq!(cross.raw_support, 0);
        assert!(cross.histogram.is_empty());
        assert!(cross.candidate_rows >= 1);
        assert_eq!(cross.valid_rows, 0);
        // Locate excludes pseudo rows and reports semantic occurrence fields.
        let loc = idx.locate_occurrences(&[5], &q, 10).unwrap();
        assert_eq!(loc.rows_located, 3);
        assert_eq!(loc.valid_support, 3);
        assert_eq!(loc.occurrences.len(), 3);
        assert_eq!(loc.occurrences[0].doc_id, 0);
        assert_eq!(loc.occurrences[0].token_index_local, 1);
        assert_eq!(loc.occurrences[0].next_symbol, 5);
        assert!(!loc.occurrences[0].end_is_doc_end);
        assert_eq!(loc.occurrences[1].doc_id, 0);
        assert_eq!(loc.occurrences[1].token_index_local, 2);
        assert_eq!(loc.occurrences[1].next_symbol, SEP_ID);
        assert!(loc.occurrences[1].end_is_doc_end);
        assert_eq!(loc.occurrences[2].doc_id, 3);
        assert_eq!(loc.occurrences[2].token_index_local, 1);
        assert_eq!(loc.occurrences[2].next_symbol, SEP_ID);
        assert!(loc.occurrences[2].end_is_doc_end);
        // Limit bounds emitted occurrences, not exact validation.
        let lim = idx.locate_occurrences(&[5], &q, 1).unwrap();
        assert_eq!(lim.rows_located, 1);
        assert_eq!(lim.valid_support, 3);
        assert!(lim.truncated);
        // All-token and pattern parity against the independent oracle.
        let vocab_patterns: Vec<Vec<u32>> = vec![
            vec![0],
            vec![5],
            vec![7],
            vec![9],
            vec![100_277],
            vec![0, 5],
            vec![5, 5],
            vec![5, 7],
            vec![7, 0],
            vec![0, 9],
            vec![100_277, 5],
            vec![5, 5, 7],
        ];
        for p in &vocab_patterns {
            let got = idx.search(p).unwrap();
            let want = oracle_query(&tokens, &doc_counts, p);
            assert_eq!(got.status, want.status, "status {p:?}");
            assert_eq!(got.raw_support, want.raw_support, "raw {p:?}");
            assert_eq!(got.content_support, want.content_support, "content {p:?}");
            assert_eq!(got.sep_count, want.sep_count, "sep {p:?}");
            assert_eq!(got.histogram, want.histogram, "hist {p:?}");
            assert_eq!(got.histogram.get(&TERM_ID), None);
            for sym in got.histogram.keys() {
                assert!(*sym <= SEP_ID, "leaked internal/out-of-contract symbol {sym}");
            }
        }
    }

    #[test]
    fn max_token_and_virtual_sep_are_distinct_public_keys() {
        let tokens = vec![100_277u32, 100_277, 5];
        let doc_counts = vec![2u32, 1];
        let (idx, _, _) = build_container(&tokens, &doc_counts);
        let q = idx.search(&[100_277]).unwrap();
        // p0 interior next public 100277; p1 doc0 end -> virtual SEP.
        assert_eq!(q.histogram.get(&100_277).copied(), Some(1));
        assert_eq!(q.histogram.get(&SEP_ID).copied(), Some(1));
        assert_eq!(q.histogram.get(&TERM_ID), None);
        assert_eq!(q.raw_support, 2);
        assert_eq!(q.status, "FORK");
        let loc = idx.locate_occurrences(&[100_277], &q, 10).unwrap();
        let nxt: Vec<(u32, bool)> = loc
            .occurrences
            .iter()
            .map(|o| (o.next_symbol, o.end_is_doc_end))
            .collect();
        assert_eq!(nxt, vec![(100_277, false), (SEP_ID, true)]);
        // token 0 maps to internal code 1, not END code 0.
        let tokens = vec![0u32, 1, 0];
        let doc_counts = vec![3u32];
        let (idx, _, _) = build_container(&tokens, &doc_counts);
        let q = idx.search(&[0]).unwrap();
        assert_eq!(q.histogram.get(&1).copied(), Some(1));
        assert_eq!(q.histogram.get(&SEP_ID).copied(), Some(1));
        assert_eq!(q.histogram.get(&TERM_ID), None);
        assert_eq!(q.histogram.get(&0).copied(), None);
    }

    #[test]
    fn cross_document_pseudo_occurrences_mixed_support_and_locate_exclusion() {
        let tokens = vec![7u32, 1, 2, 1, 2, 4, 1, 2];
        let doc_counts = vec![2u32, 4, 2];
        // Pattern [1,2]: p1 is doc0-end -> doc1 start (cross-doc pseudo);
        // p3 is valid interior in doc1 (next 4); p6 is valid doc2 end (SEP).
        let (idx, _, _) = build_container(&tokens, &doc_counts);
        let q = idx.search(&[1, 2]).unwrap();
        let want = oracle_query(&tokens, &doc_counts, &[1, 2]);
        assert_eq!(want.histogram.get(&4).copied(), Some(1));
        assert_eq!(want.histogram.get(&SEP_ID).copied(), Some(1));
        assert_eq!(q.histogram, want.histogram);
        assert_eq!(q.raw_support, 2);
        assert_eq!(q.status, "FORK");
        assert!(q.candidate_rows >= 3, "candidate includes hidden pseudo row");
        let loc = idx.locate_occurrences(&[1, 2], &q, 10).unwrap();
        assert_eq!(loc.rows_located, 2);
        assert_eq!(loc.valid_support, 2);
        for occ in &loc.occurrences {
            assert!(
                occ.doc_id == 1 || occ.doc_id == 2,
                "cross-doc pseudo occurrence leaked: {occ:?}"
            );
        }
        // Pure pseudo pattern -> OFF_CORPUS.
        let tokens = vec![7u32, 9, 8, 6];
        let doc_counts = vec![2u32, 2];
        let (idx, _, _) = build_container(&tokens, &doc_counts);
        let q = idx.search(&[9, 8]).unwrap();
        assert_eq!(q.status, "OFF_CORPUS");
        assert_eq!(q.raw_support, 0);
        assert!(q.candidate_rows >= 1);
        assert_eq!(q.valid_rows, 0);
        let loc = idx.locate_occurrences(&[9, 8], &q, 10).unwrap();
        assert_eq!(loc.occurrences.len(), 0);
        assert_eq!(loc.valid_support, 0);
        // Duplicate contexts/suffixes keep distinct valid rows.
        let tokens = vec![0u32, 0, 1, 0, 0, 1, 0, 2];
        let doc_counts = vec![4u32, 0, 4];
        let (idx, _, _) = build_container(&tokens, &doc_counts);
        for p in [vec![0], vec![0, 0], vec![0, 1], vec![1, 0], vec![0, 2]] {
            let q = idx.search(&p).unwrap();
            let want = oracle_query(&tokens, &doc_counts, &p);
            assert_eq!(q.histogram, want.histogram, "duplicate pattern {p:?}");
            assert_eq!(q.raw_support, want.raw_support);
        }
    }

    #[test]
    fn empty_documents_and_all_empty_edge() {
        let tokens = vec![3u32, 4, 5, 6];
        let doc_counts = vec![0u32, 2, 0, 0, 2, 0];
        let (idx, _, _) = build_container(&tokens, &doc_counts);
        assert_eq!(idx.doc_count(), 6);
        assert_eq!(idx.doc_row(0).unwrap().empty, true);
        assert_eq!(idx.doc_row(1).unwrap().token_first_global, 0);
        assert_eq!(idx.doc_row(1).unwrap().content_start, 1);
        assert_eq!(idx.doc_row(4).unwrap().token_first_global, 2);
        assert_eq!(idx.doc_row(4).unwrap().content_start, 6);
        for p in [vec![3], vec![4], vec![5], vec![6], vec![3, 4], vec![4, 5]] {
            let q = idx.search(&p).unwrap();
            let want = oracle_query(&tokens, &doc_counts, &p);
            assert_eq!(q.histogram, want.histogram, "empty-doc pattern {p:?}");
            assert_eq!(q.raw_support, want.raw_support);
            assert_eq!(q.status, want.status);
        }
        let q = idx.search(&[4]).unwrap();
        let loc = idx.locate_occurrences(&[4], &q, 10).unwrap();
        for o in &loc.occurrences {
            assert!(o.doc_id == 1, "locate must never return an empty doc: {o:?}");
        }
        // All-empty corpus: N=1, S=[END], C[1]=1, one SA sample.
        let (idx, _, summary) = build_container(&[], &[0, 0, 0]);
        let h = idx.header();
        assert_eq!(h.doc_count, 3);
        assert_eq!(h.token_count, 0);
        assert_eq!(h.symbol_count, 1);
        assert_eq!(h.virtual_end_count, 1);
        assert!(summary.logical_index_sha256 != [0u8; 32]);
        assert_eq!(idx.c_table.len(), INTERNAL_SIGMA as usize + 1);
        assert_eq!(idx.c_table[0], 0);
        assert_eq!(idx.c_table[1], 1);
        assert_eq!(idx.c_table[INTERNAL_SIGMA as usize], 1);
        assert_eq!(idx.samples, vec![0]);
        for d in 0..3 {
            let r = idx.doc_row(d).unwrap();
            assert_eq!(r.token_first_global, 0);
            assert_eq!(r.token_count, 0);
            assert!(r.empty);
        }
        let q = idx.search(&[0]).unwrap();
        assert_eq!(q.status, "OFF_CORPUS");
        assert_eq!(q.raw_support, 0);
        let root_empty = idx.query_interval(0, 1, 0).unwrap();
        assert_eq!(root_empty.status, "OFF_CORPUS");
        assert_eq!(root_empty.raw_support, 0);
        assert!(root_empty.histogram.is_empty());
        assert_eq!(idx.count_interval_symbol(0, 1, 0, 0).unwrap(), (0, 0));
        let s = idx.summarize_interval(0, 1, 0, 8).unwrap();
        assert_eq!(s.status, "OFF_CORPUS");
        assert_eq!(s.raw_support, 0);
        assert_eq!(s.entropy_bits_q32_32, 0);
        let loc = idx.locate_interval(0, 0, 1, 10).unwrap();
        assert_eq!(loc.occurrences.len(), 0);
        // TERM remains refused on count/context.
        assert!(idx.count_interval_symbol(0, 1, 0, TERM_ID).is_err());
        assert!(idx.extend_interval(0, 1, TERM_ID).is_err());
        // doc_count == 0 is refused by the writer.
        let (tape, _) = token_virtual_end_tape(&[], &[]).unwrap();
        let sa = naive_q_order(&tape.index_order_tape());
        let s4 = tempfile::tempdir().unwrap();
        let gi = build_global_index(&tape, &sa, 0, s4.path()).unwrap();
        let out = tempfile::tempdir().unwrap();
        let path = out.path().join("zero.xstk3");
        let req = Xstk3WriteRequest {
            tape: &tape,
            global_index: &gi,
            identity: make_identity(),
            policy_id: POLICY_ID_A3,
            input_mode_id: INPUT_MODE_BUILTIN_DIRECT,
            exec_range_ranks: 0,
            span_binding: None,
            manifest_extra: Map::new(),
            build_tool: json!({"name": "xsa token-build", "lane": "test"}),
        };
        let e = write_xstk3_file(&req, &path).unwrap_err().to_string();
        assert!(e.contains(R_GLOBAL_TABLE), "{e}");
    }

    #[test]
    fn pointer_depth_is_mandatory_and_root_is_empty() {
        let tokens = vec![1u32, 2, 2, 3, 4];
        let doc_counts = vec![2u32, 3];
        let (idx, _, _) = build_container(&tokens, &doc_counts);
        let (lo, hi, _) = idx.search_interval(&[2]).unwrap();
        let depth1 = idx.query_interval(lo, hi, 1).unwrap();
        let want = oracle_query(&tokens, &doc_counts, &[2]);
        assert_eq!(depth1.histogram, want.histogram);
        // Depth 0 root/empty is always empty even with a non-empty interval.
        let d0 = idx.query_interval(lo, hi, 0).unwrap();
        assert_eq!(d0.status, "OFF_CORPUS");
        assert_eq!(d0.raw_support, 0);
        assert!(d0.histogram.is_empty());
        assert_eq!(idx.query_interval(0, idx.symbol_count(), 0).unwrap().raw_support, 0);
        let s0 = idx.summarize_interval(lo, hi, 0, 8).unwrap();
        assert_eq!(s0.raw_support, 0);
        assert_eq!(idx.count_interval_symbol(lo, hi, 0, 2).unwrap(), (0, 0));
        // The same interval classified with the wrong depth does not silently
        // reproduce the depth-1 answer.
        match idx.query_interval(lo, hi, 2) {
            Ok(q2) => {
                assert_ne!(
                    (q2.raw_support, q2.histogram.clone()),
                    (depth1.raw_support, depth1.histogram.clone()),
                    "depth must be semantically mandatory"
                );
            }
            Err(e) => assert!(e.to_string().contains(R_QUERY_INCONSISTENT), "{e}"),
        }
        // The depth-1 answer for this fixture has a doc-end SEP branch and a
        // content branch; the depth-2 misclassification excludes the doc-start
        // occurrence as a cross-document pseudo row.
        assert_eq!(depth1.histogram.get(&SEP_ID).copied(), Some(1));
        assert_eq!(depth1.histogram.get(&3).copied(), Some(1));
        assert_eq!(depth1.raw_support, 2);
        // Summary equals the exact full-histogram summary of validated rows.
        let top = idx.summarize_interval(lo, hi, 1, 8).unwrap();
        let want_sum = {
            let h = oracle_hist(&tokens, &doc_counts, &[2]);
            let raw: u64 = h.values().sum();
            let sep = h.get(&SEP_ID).copied().unwrap_or(0);
            Xstk3Summary::from_histogram(&h, raw, raw - sep, sep, 8).unwrap()
        };
        assert_eq!(top, want_sum);
        // Count content/SEP exact, TERM/out-of-range refused.
        let hist = &want.histogram;
        for sym in [0u32, 1, 2, 3, 4, SEP_ID] {
            let got = idx.count_interval_symbol(lo, hi, 1, sym).unwrap();
            assert_eq!(got.0, hist.get(&sym).copied().unwrap_or(0), "count {sym}");
            assert_eq!(got.1, want.raw_support);
        }
        assert!(idx.count_interval_symbol(lo, hi, 1, TERM_ID).is_err());
        assert!(idx.count_interval_symbol(lo, hi, 1, SEP_ID + 1).is_err());
        // Top-k tie order is (-count, symbol asc) including SEP when ranked.
        let tokens = vec![0u32, 5, 1];
        let doc_counts = vec![3u32];
        let (idx, _, _) = build_container(&tokens, &doc_counts);
        let lo = idx.search_interval(&[0]).unwrap().0;
        let hi = idx.search_interval(&[0]).unwrap().1;
        let s = idx.summarize_interval(lo, hi, 1, 8).unwrap();
        assert_eq!(s.top_k, vec![(5, 1)]);
        let tokens = vec![5u32, 1, 5, 2, 5];
        let doc_counts = vec![5u32];
        let (idx, _, _) = build_container(&tokens, &doc_counts);
        let (lo, hi, _) = idx.search_interval(&[5]).unwrap();
        let s = idx.summarize_interval(lo, hi, 1, 8).unwrap();
        assert_eq!(s.top_k, vec![(1, 1), (2, 1), (SEP_ID, 1)]);
    }

    #[test]
    fn range_and_span_binding_are_excluded_from_logical_identity() {
        let tokens = vec![2u32, 4, 2, 4, 2, 9, 2];
        let doc_counts = vec![3u32, 0, 4];
        let (i0, b0, s0) = build_container_with(&tokens, &doc_counts, 0, false).unwrap();
        let (i1, b1, s1) = build_container_with(&tokens, &doc_counts, 2, false).unwrap();
        let (i2, b2, s2) = build_container_with(&tokens, &doc_counts, 0, true).unwrap();
        assert_eq!(s0.logical_index_sha256, s1.logical_index_sha256);
        assert_eq!(s0.logical_index_sha256, s2.logical_index_sha256);
        assert_eq!(s0.docs_sha256, s1.docs_sha256);
        assert_eq!(s0.token_counts_sha256, s2.token_counts_sha256);
        assert_eq!(i0.header().identity.logical_index_sha256, i1.header().identity.logical_index_sha256);
        assert_eq!(i0.header().identity.logical_index_sha256, i2.header().identity.logical_index_sha256);
        assert_ne!(b0, b1, "range metadata changes container bytes");
        assert_ne!(b0, b2, "span binding changes container bytes");
        for p in [vec![2], vec![2, 4], vec![4, 2], vec![9]] {
            assert_eq!(i0.search(&p).unwrap().histogram, i1.search(&p).unwrap().histogram);
            assert_eq!(i0.search(&p).unwrap().histogram, i2.search(&p).unwrap().histogram);
        }
        // Writer rejects a sharded/retired manifest key, including nested.
        let (tape, _) = token_virtual_end_tape(&tokens, &doc_counts).unwrap();
        let sa = naive_q_order(&tape.index_order_tape());
        let s4 = tempfile::tempdir().unwrap();
        let gi = build_global_index(&tape, &sa, 0, s4.path()).unwrap();
        let out = tempfile::tempdir().unwrap();
        let path = out.path().join("bad.xstk3");
        let mut extra = Map::new();
        extra.insert("nested".into(), json!({"separator_count": 1}));
        let req = Xstk3WriteRequest {
            tape: &tape,
            global_index: &gi,
            identity: make_identity(),
            policy_id: POLICY_ID_A3,
            input_mode_id: INPUT_MODE_BUILTIN_DIRECT,
            exec_range_ranks: 0,
            span_binding: None,
            manifest_extra: extra,
            build_tool: json!({"name": "xsa token-build", "lane": "test"}),
        };
        let e = write_xstk3_file(&req, &path).unwrap_err().to_string();
        assert!(e.contains(R_SHARD_STRUCTURE), "{e}");
    }

    #[test]
    fn open_refuses_old_formats_and_forbidden_members_by_name() {
        let tokens = vec![1u32, 2, 3, 4];
        let doc_counts = vec![2u32, 2];
        let (idx, bytes, _) = build_container(&tokens, &doc_counts);
        assert_eq!(idx.doc_count(), 2);
        let dir = tempfile::tempdir().unwrap();
        let write_bad = |name: &str, b: &[u8]| -> String {
            let p = dir.path().join(name);
            std::fs::write(&p, b).unwrap();
            Xstk3Index::open(p.to_str().unwrap()).err().unwrap().to_string()
        };
        // Superseded XSTK2 container magic and version 2 refused by name.
        let mut b = bytes.clone();
        b[0..8].copy_from_slice(REFUSED_XSTK2_MAGIC);
        assert!(write_bad("xstk2.xstk3", &b).contains(R_SUPERSEDED_XSTK2));
        let mut b = bytes.clone();
        b[8..12].copy_from_slice(&2u32.to_le_bytes());
        assert!(write_bad("xstk2v.xstk3", &b).contains(R_SUPERSEDED_XSTK2));
        // Superseded old member magic refused and XSTT2 forbidden by name.
        let mut b = bytes.clone();
        b[0..8].copy_from_slice(&refused_legacy_xstk1_magic());
        assert!(write_bad("xstk1.xstk3", &b).contains(R_SHARDED_XSTK1));
        let mut b = bytes.clone();
        b[0..4].copy_from_slice(b"SXI2");
        assert!(write_bad("sxi2.xstk3", &b).contains(R_FORMAT_REFUSED));
        // Truncated container.
        let b = bytes[..100].to_vec();
        assert!(write_bad("trunc.xstk3", &b).contains(R_TRUNCATED));
        // doc_count=0 / corrupted header fixed constants refused.
        let mut b = bytes.clone();
        b[44..48].copy_from_slice(&0u32.to_le_bytes());
        assert!(write_bad("alpha.xstk3", &b).contains(R_HEADER));
        let mut b = bytes.clone();
        b[64..68].copy_from_slice(&99u32.to_le_bytes());
        assert!(write_bad("endcode.xstk3", &b).contains(R_HEADER));
        // SHA mismatch on a member is caught fail-closed.
        let mut b = bytes.clone();
        let docs_off = member_offsets(&bytes)[&MEMBER_ID_DOCS];
        b[docs_off as usize + 40] ^= 0xff;
        assert!(write_bad("sha.xstk3", &b).contains(R_MEMBER_SHA));
        // Logical digest mismatch is caught after all members parse.
        let mut b = bytes.clone();
        let dir_off = ru64(&b, 32) as usize;
        b[dir_off] ^= 0xff;
        assert!(write_bad("dir.xstk3", &b).contains(R_FOOTER) || write_bad("dir2.xstk3", &b).contains(R_UNSUPPORTED_MEMBER));
        // Optional span binding is present iff supplied; 248 B accepted.
        let (idx2, bytes2, _) = build_container_with(&tokens, &doc_counts, 0, true).unwrap();
        assert_eq!(idx2.span_policy(), 1);
        assert_eq!(idx2.span_hashes().is_some(), true);
        let offs = member_offsets(&bytes2);
        assert!(offs.contains_key(&MEMBER_ID_SPAN_BINDING));
        // Mutate the span member id to the forbidden token_starts id 3 and fix
        // the directory payload checksum: id 3 is refused by name.
        let mut b = bytes2.clone();
        let dir_off = ru64(&b, 32) as usize;
        let mc = ru32(&b, 40) as usize;
        for i in 0..mc {
            let o = dir_off + i * MEMBER_ENTRY_BYTES;
            if ru32(&b, o) == MEMBER_ID_SPAN_BINDING {
                b[o..o + 4].copy_from_slice(&MEMBER_ID_TOKEN_STARTS.to_le_bytes());
                b[o + 4..o + 8].copy_from_slice(&CODEC_TOKEN_STARTS16.to_le_bytes());
            }
        }
        let foff = b.len() - FOOTER_BYTES;
        let checksum = sha256_bytes(&b[dir_off..dir_off + mc * MEMBER_ENTRY_BYTES]);
        b[foff + 32..foff + 64].copy_from_slice(&checksum);
        assert!(write_bad("tokstarts.xstk3", &b).contains(R_TOKEN_STARTS_FORBIDDEN));
        // Mutate the span member magic to XSTT2 and fix directory sha/checksum.
        let mut b = bytes2.clone();
        let span_off = offs[&MEMBER_ID_SPAN_BINDING];
        b[span_off as usize..span_off as usize + 8].copy_from_slice(REFUSED_TOKEN_STARTS_MAGIC);
        let dir_off = ru64(&b, 32) as usize;
        let mc = ru32(&b, 40) as usize;
        let span_sha = sha256_bytes(&b[span_off as usize..span_off as usize + 248]);
        for i in 0..mc {
            let o = dir_off + i * MEMBER_ENTRY_BYTES;
            if ru32(&b, o) == MEMBER_ID_SPAN_BINDING {
                b[o + 40..o + 72].copy_from_slice(&span_sha);
            }
        }
        let foff = b.len() - FOOTER_BYTES;
        let checksum = sha256_bytes(&b[dir_off..dir_off + mc * MEMBER_ENTRY_BYTES]);
        b[foff + 32..foff + 64].copy_from_slice(&checksum);
        assert!(write_bad("spanxstt2.xstk3", &b).contains(R_TOKEN_STARTS_FORBIDDEN));
        // Mutate span magic to old XSPB2 and fix directory sha/checksum ->
        // superseded XSTK2 refused by name.
        let mut b = bytes2.clone();
        b[span_off as usize..span_off as usize + 8].copy_from_slice(b"XSPB2\0\0\0");
        let span_sha = sha256_bytes(&b[span_off as usize..span_off as usize + 248]);
        for i in 0..mc {
            let o = dir_off + i * MEMBER_ENTRY_BYTES;
            if ru32(&b, o) == MEMBER_ID_SPAN_BINDING {
                b[o + 40..o + 72].copy_from_slice(&span_sha);
            }
        }
        let foff = b.len() - FOOTER_BYTES;
        let checksum = sha256_bytes(&b[dir_off..dir_off + mc * MEMBER_ENTRY_BYTES]);
        b[foff + 32..foff + 64].copy_from_slice(&checksum);
        assert!(write_bad("spanxstk2.xstk3", &b).contains(R_SUPERSEDED_XSTK2));
    }

    fn member_offsets(bytes: &[u8]) -> std::collections::BTreeMap<u32, u64> {
        let dir_off = ru64(bytes, 32) as usize;
        let mc = ru32(bytes, 40) as usize;
        let mut out = std::collections::BTreeMap::new();
        for i in 0..mc {
            let o = dir_off + i * MEMBER_ENTRY_BYTES;
            out.insert(ru32(bytes, o), ru64(bytes, o + 16));
        }
        out
    }
}
