//! XSTK1 token-space index container: versioned separate container, fail-closed
//! open validation, and the token-order FM/wavelet query engine.
//!
//! The canonical byte container (`SXI2`) is untouched; XSTK1 is an optional
//! derived per-tokenizer index bound to exactly one Tier-1 manifest / tokenizer
//! / canonical container triple. `XSTK1` is not accepted by the SXI2 reader and
//! this module refuses `SXI2` by name.
//!
//! Container layout (little-endian):
//!   header  : fixed 520 B (all §5.2 fields; 512 was corrected to 520 because
//!             the enumerated field list sums to 520 B)
//!   payload : members, 8-byte aligned, in ascending member_id order
//!             1 manifest JSON, 2 docs, 3 shard_dir,
//!             16+8*s + {0 c_table, 1 wavelet, 2 sa_samples}
//!   directory: member_count * 72 B entries, ascending member_id
//!   footer  : 72 B magic copy + directory offset/bytes + member count +
//!             reserved + payload checksum + file bytes
//!
//! Per-shard core members keep the frozen Tier-2 payload layouts (17-level
//! wavelet matrix with 512-bit rank checkpoints; u64 SA_R samples at stride 64)
//! under new magics (`XSTW1`, `XSTS1`) so payload bytes can be compared with
//! the frozen Tier-2 files while payload regions stay byte-identical.

use crate::tier1::Tier1;
use crate::token_sa::suffix_array_u32;
use anyhow::{anyhow, bail, ensure, Context, Result};
use memmap2::Mmap;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::fs::File;
use std::path::Path;
use std::time::Instant;

pub(crate) const XSTK_MAGIC: &[u8; 8] = b"XSTK1\0\0\0";
pub(crate) const HEADER_BYTES: usize = 520;
pub(crate) const MEMBER_ENTRY_BYTES: usize = 72;
pub(crate) const FOOTER_BYTES: usize = 72;
pub(crate) const VOCAB_SIZE: u32 = 100_278;
pub(crate) const CONTENT_MIN: u32 = 0;
pub(crate) const CONTENT_MAX: u32 = 100_277;
pub(crate) const SEP_ID: u32 = 100_278;
pub(crate) const TERM_ID: u32 = 100_279;
pub(crate) const ALPHABET: u32 = 100_280;
pub(crate) const WAVELET_LEVELS: usize = 17;
pub(crate) const RANK_BLOCK_BITS: usize = 512;
pub(crate) const SA_STRIDE: usize = 64;
pub(crate) const SHARD_CAP: u64 = 1 << 30;
pub(crate) const POLICY_ID_A3: u32 = 1;
pub(crate) const POLICY_ID_A10: u32 = 2;
pub(crate) const ORIENTATION_ID_REVERSED: u32 = 1;
pub(crate) const HASH_ID_SHA256: u32 = 1;
pub(crate) const INPUT_MODE_TIER1_SIDECAR: u32 = 1;
pub(crate) const INPUT_MODE_BUILTIN_TOKENIZER: u32 = 2;
pub(crate) const MEMBER_ID_MANIFEST: u32 = 1;
pub(crate) const MEMBER_ID_DOCS: u32 = 2;
pub(crate) const MEMBER_ID_SHARD_DIR: u32 = 3;
pub(crate) const SHARD_MEMBER_BASE: u32 = 16;
pub(crate) const SHARD_MEMBER_STRIDE: u32 = 8;

pub(crate) const MAGIC_WAVELET: &[u8; 7] = b"XSTW1\0\0";
pub(crate) const MAGIC_SA_SAMPLES: &[u8; 7] = b"XSTS1\0\0";
pub(crate) const MAGIC_C_TABLE: &[u8; 7] = b"XSTC1\0\0";
pub(crate) const MAGIC_DOCS: &[u8; 7] = b"XSTD1\0\0";
pub(crate) const MAGIC_SHARD_DIR: &[u8; 7] = b"XSHD1\0\0";

pub(crate) const CODEC_MANIFEST_JSON: u32 = 1;
pub(crate) const CODEC_DOCS16: u32 = 2;
pub(crate) const CODEC_SHARD_DIR80: u32 = 3;
pub(crate) const CODEC_C_TABLE: u32 = 4;
pub(crate) const CODEC_WAVELET: u32 = 5;
pub(crate) const CODEC_SA_SAMPLES: u32 = 6;

pub const MANIFEST_SCHEMA: &str = "xsa-token-space-index-manifest-v1";
pub const POLICY_A3: &str = "xsep_v1_flags1_last_partial_tail";
pub const POLICY_A10: &str = "xpm1_pile_seps_meta_v1";
pub const INPUT_MODE_TIER1: &str = "tier1_sidecar_local";
pub const INPUT_MODE_BUILTIN: &str = "builtin_tokenizer_local_validated_against_tier1";

const DOCS_HEADER: usize = 31;
const SHARD_DIR_HEADER: usize = 23;
const C_TABLE_HEADER: usize = 31;
const WAVELET_HEADER: usize = 39;
const SA_HEADER: usize = 39;

// ------------------------------------------------------------------ helpers

pub(crate) fn sha256_bytes(bytes: &[u8]) -> [u8; 32] {
    let mut h = Sha256::new();
    h.update(bytes);
    h.finalize().into()
}

pub(crate) fn sha256_hex(bytes: &[u8]) -> String {
    bytes32_to_hex(&sha256_bytes(bytes))
}

pub(crate) fn bytes32_to_hex(bytes: &[u8; 32]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(64);
    for &b in bytes {
        out.push(HEX[(b >> 4) as usize] as char);
        out.push(HEX[(b & 15) as usize] as char);
    }
    out
}

pub(crate) fn hex_to_bytes32(hex: &str, what: &str) -> Result<[u8; 32]> {
    let b = hex.as_bytes();
    if b.len() != 64 {
        bail!("TOKEN_INDEX_HEADER_MISMATCH: {what} must be 64 hex chars");
    }
    let mut out = [0u8; 32];
    for i in 0..32 {
        let hi = hex_nibble(b[2 * i])
            .ok_or_else(|| anyhow!("TOKEN_INDEX_HEADER_MISMATCH: {what} has non-hex digit"))?;
        let lo = hex_nibble(b[2 * i + 1])
            .ok_or_else(|| anyhow!("TOKEN_INDEX_HEADER_MISMATCH: {what} has non-hex digit"))?;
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

pub(crate) fn canonical_json(value: &Value) -> String {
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

fn align_up(v: u64, a: u64) -> u64 {
    (v + a - 1) / a * a
}

pub(crate) fn member_name(member_id: u32) -> Option<String> {
    match member_id {
        MEMBER_ID_MANIFEST => Some("manifest".to_string()),
        MEMBER_ID_DOCS => Some("docs".to_string()),
        MEMBER_ID_SHARD_DIR => Some("shard_dir".to_string()),
        id if id >= SHARD_MEMBER_BASE && (id - SHARD_MEMBER_BASE) % SHARD_MEMBER_STRIDE < 3 => {
            let s = (id - SHARD_MEMBER_BASE) / SHARD_MEMBER_STRIDE;
            let k = (id - SHARD_MEMBER_BASE) % SHARD_MEMBER_STRIDE;
            let suffix = match k {
                0 => "c_table",
                1 => "wavelet",
                2 => "sa_samples",
                _ => unreachable!(),
            };
            Some(format!("shard_{s:05}.{suffix}"))
        }
        _ => None,
    }
}

pub(crate) fn shard_member_id(shard_id: u32, kind: u32) -> u32 {
    SHARD_MEMBER_BASE + SHARD_MEMBER_STRIDE * shard_id + kind
}

// ------------------------------------------------------------- shard planner

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ShardPlan {
    pub shard_id: u32,
    pub doc_start: u64,
    pub doc_count: u64,
    pub token_start: u64,
    pub token_count: u64,
    pub n_symbols: u64,
    pub virtual_base: u64,
    pub separator_count: u64,
    pub terminator_count: u64,
}

/// Deterministic greedy document-disjoint shard plan, cap `2^30` symbols in
/// m15 ordinal order (A3 = 1 shard; A10 = 3 shards with frozen virtual bases).
pub fn plan_shards(token_counts: &[u32]) -> Result<Vec<ShardPlan>> {
    let mut shards: Vec<ShardPlan> = Vec::new();
    let mut cur: Option<ShardPlan> = None;
    let mut token_cursor = 0u64;
    for (doc, &count_u32) in token_counts.iter().enumerate() {
        let count = u64::from(count_u32);
        if count + 2 > SHARD_CAP {
            bail!(
                "TOKEN_INDEX_DOC_EXCEEDS_SHARD_CAP: doc {doc} tokens={count} + SEP + TERM exceeds 2^30"
            );
        }
        let need_new = match &cur {
            None => true,
            Some(s) => s.n_symbols + count + 1 > SHARD_CAP,
        };
        if need_new {
            if let Some(s) = cur.take() {
                shards.push(s);
            }
            let n_symbols = count + 2;
            cur = Some(ShardPlan {
                shard_id: shards.len() as u32,
                doc_start: doc as u64,
                doc_count: 1,
                token_start: token_cursor,
                token_count: count,
                n_symbols,
                virtual_base: 0,
                separator_count: 1,
                terminator_count: 1,
            });
        } else {
            let s = cur.as_mut().unwrap();
            s.doc_count += 1;
            s.token_count += count;
            s.n_symbols += count + 1;
            s.separator_count += 1;
        }
        token_cursor += count;
    }
    if let Some(s) = cur.take() {
        shards.push(s);
    }
    let mut vb = 0u64;
    for s in shards.iter_mut() {
        s.virtual_base = vb;
        vb = vb
            .checked_add(s.n_symbols)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_SHARD_DIR_MISMATCH: virtual_base overflow"))?;
    }
    Ok(shards)
}

pub(crate) fn plan_sha256(plan: &[ShardPlan]) -> String {
    let v_rows: Vec<Value> = plan
        .iter()
        .map(|s| {
            json!({
                "shard_id": s.shard_id,
                "doc_start": s.doc_start,
                "doc_count": s.doc_count,
                "token_start": s.token_start,
                "token_count": s.token_count,
                "n_symbols": s.n_symbols,
                "virtual_base": s.virtual_base,
                "separator_count": s.separator_count,
                "terminator_count": s.terminator_count,
            })
        })
        .collect();
    sha256_hex(canonical_json(&Value::Array(v_rows)).as_bytes())
}

// ------------------------------------------------------------------- header

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct XstkIdentity {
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
}

#[derive(Clone, Debug)]
pub struct XstkHeader {
    pub header_version: u32,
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
    pub shard_count: u64,
    pub n_symbols_total: u64,
    pub separator_count: u64,
    pub terminator_count: u64,
    pub identity: XstkIdentity,
    pub manifest_member_offset: u64,
    pub manifest_member_bytes: u64,
    pub manifest_member_sha256: [u8; 32],
}

pub(crate) fn pack_header(h: &XstkHeader) -> [u8; HEADER_BYTES] {
    let mut o = [0u8; HEADER_BYTES];
    o[0..8].copy_from_slice(XSTK_MAGIC);
    pu32(&mut o, 8, h.header_version);
    pu32(&mut o, 12, h.flags);
    pu32(&mut o, 16, h.header_bytes);
    pu32(&mut o, 20, h.member_entry_bytes);
    pu64(&mut o, 24, h.file_bytes);
    pu64(&mut o, 32, h.member_directory_offset);
    pu32(&mut o, 40, h.member_count);
    pu32(&mut o, 44, 0);
    pu32(&mut o, 48, h.vocab_size);
    pu32(&mut o, 52, h.content_min);
    pu32(&mut o, 56, h.content_max);
    pu32(&mut o, 60, h.sep_id);
    pu32(&mut o, 64, h.term_id);
    pu32(&mut o, 68, h.alphabet);
    pu32(&mut o, 72, h.wavelet_levels);
    pu32(&mut o, 76, h.rank_block_bits);
    pu32(&mut o, 80, h.sa_stride);
    pu32(&mut o, 84, h.policy_id);
    pu32(&mut o, 88, h.orientation_id);
    pu32(&mut o, 92, h.hash_id);
    pu32(&mut o, 96, h.input_mode_id);
    pu64(&mut o, 100, h.doc_count);
    pu64(&mut o, 108, h.token_count);
    pu64(&mut o, 116, h.shard_count);
    pu64(&mut o, 124, h.n_symbols_total);
    pu64(&mut o, 132, h.separator_count);
    pu64(&mut o, 140, h.terminator_count);
    let ids = [
        h.identity.tier1_manifest_sha256,
        h.identity.tokenizer_sha256,
        h.identity.container_sha256,
        h.identity.raw_sha256,
        h.identity.m15_sha256,
        h.identity.seps_sha256,
        h.identity.meta_sha256,
        h.identity.token_id_stream_sha256,
        h.identity.docs_sha256,
        h.identity.token_counts_sha256,
    ];
    for (i, id) in ids.iter().enumerate() {
        o[148 + 32 * i..148 + 32 * (i + 1)].copy_from_slice(id);
    }
    pu64(&mut o, 468, h.manifest_member_offset);
    pu64(&mut o, 476, h.manifest_member_bytes);
    o[484..516].copy_from_slice(&h.manifest_member_sha256);
    pu32(&mut o, 516, 0);
    o
}

fn parse_header(o: &[u8]) -> Result<XstkHeader> {
    if o.len() < 4 || &o[0..4] == b"SXI2" {
        bail!("TOKEN_INDEX_FORMAT_REFUSED: SXI2 is a byte container, not an XSTK1 token index");
    }
    if o.len() < HEADER_BYTES {
        bail!("TOKEN_INDEX_TRUNCATED: shorter than {HEADER_BYTES}-byte header");
    }
    if &o[0..8] != XSTK_MAGIC {
        bail!("TOKEN_INDEX_HEADER_MISMATCH: bad XSTK1 magic");
    }
    let header_version = ru32(o, 8);
    if header_version != 1 {
        bail!("TOKEN_INDEX_UNSUPPORTED_VERSION: header_version={header_version} (want 1)");
    }
    let flags = ru32(o, 12);
    ensure!(flags == 0, "TOKEN_INDEX_HEADER_MISMATCH: flags={flags} (want 0)");
    let header_bytes = ru32(o, 16);
    ensure!(
        header_bytes as usize == HEADER_BYTES,
        "TOKEN_INDEX_HEADER_MISMATCH: header_bytes={header_bytes} (want {HEADER_BYTES})"
    );
    let member_entry_bytes = ru32(o, 20);
    ensure!(
        member_entry_bytes as usize == MEMBER_ENTRY_BYTES,
        "TOKEN_INDEX_HEADER_MISMATCH: member_entry_bytes={member_entry_bytes} (want {MEMBER_ENTRY_BYTES})"
    );
    let file_bytes = ru64(o, 24);
    let member_directory_offset = ru64(o, 32);
    let member_count = ru32(o, 40);
    ensure!(
        ru32(o, 44) == 0,
        "TOKEN_INDEX_HEADER_MISMATCH: reserved0 nonzero"
    );
    let header = XstkHeader {
        header_version,
        flags,
        header_bytes,
        member_entry_bytes,
        file_bytes,
        member_directory_offset,
        member_count,
        vocab_size: ru32(o, 48),
        content_min: ru32(o, 52),
        content_max: ru32(o, 56),
        sep_id: ru32(o, 60),
        term_id: ru32(o, 64),
        alphabet: ru32(o, 68),
        wavelet_levels: ru32(o, 72),
        rank_block_bits: ru32(o, 76),
        sa_stride: ru32(o, 80),
        policy_id: ru32(o, 84),
        orientation_id: ru32(o, 88),
        hash_id: ru32(o, 92),
        input_mode_id: ru32(o, 96),
        doc_count: ru64(o, 100),
        token_count: ru64(o, 108),
        shard_count: ru64(o, 116),
        n_symbols_total: ru64(o, 124),
        separator_count: ru64(o, 132),
        terminator_count: ru64(o, 140),
        identity: XstkIdentity {
            tier1_manifest_sha256: o[148..180].try_into().unwrap(),
            tokenizer_sha256: o[180..212].try_into().unwrap(),
            container_sha256: o[212..244].try_into().unwrap(),
            raw_sha256: o[244..276].try_into().unwrap(),
            m15_sha256: o[276..308].try_into().unwrap(),
            seps_sha256: o[308..340].try_into().unwrap(),
            meta_sha256: o[340..372].try_into().unwrap(),
            token_id_stream_sha256: o[372..404].try_into().unwrap(),
            docs_sha256: o[404..436].try_into().unwrap(),
            token_counts_sha256: o[436..468].try_into().unwrap(),
        },
        manifest_member_offset: ru64(o, 468),
        manifest_member_bytes: ru64(o, 476),
        manifest_member_sha256: o[484..516].try_into().unwrap(),
    };
    ensure!(
        ru32(o, 516) == 0,
        "TOKEN_INDEX_HEADER_MISMATCH: reserved2 nonzero"
    );
    ensure!(
        header.vocab_size == VOCAB_SIZE
            && header.content_min == CONTENT_MIN
            && header.content_max == CONTENT_MAX
            && header.sep_id == SEP_ID
            && header.term_id == TERM_ID
            && header.alphabet == ALPHABET
            && header.wavelet_levels as usize == WAVELET_LEVELS
            && header.rank_block_bits as usize == RANK_BLOCK_BITS
            && header.sa_stride as usize == SA_STRIDE,
        "TOKEN_INDEX_HEADER_MISMATCH: symbol policy constants disagree"
    );
    ensure!(
        header.policy_id == POLICY_ID_A3 || header.policy_id == POLICY_ID_A10,
        "TOKEN_INDEX_HEADER_MISMATCH: unknown policy_id {}",
        header.policy_id
    );
    ensure!(
        header.orientation_id == ORIENTATION_ID_REVERSED,
        "TOKEN_INDEX_HEADER_MISMATCH: orientation_id={}",
        header.orientation_id
    );
    ensure!(
        header.hash_id == HASH_ID_SHA256,
        "TOKEN_INDEX_HEADER_MISMATCH: hash_id={}",
        header.hash_id
    );
    ensure!(
        header.input_mode_id == INPUT_MODE_TIER1_SIDECAR
            || header.input_mode_id == INPUT_MODE_BUILTIN_TOKENIZER,
        "TOKEN_INDEX_HEADER_MISMATCH: input_mode_id={}",
        header.input_mode_id
    );
    Ok(header)
}

fn require_hex32(v: &Value, what: &str) -> Result<String> {
    let s = v
        .as_str()
        .ok_or_else(|| anyhow!("TOKEN_INDEX_DIRECT_BINDING_MISMATCH: {what} missing/not string"))?;
    let _ = hex_to_bytes32(s, what)?;
    Ok(s.to_string())
}

/// Fail-closed validation of the direct sidecar-free binding block whenever a
/// manifest carries one. The direct binding is bound into the header through
/// `manifest_member_sha256` and must agree field-for-field with the binary
/// identity and counts; config/vocab hashes are bound here (and transitively
/// by the header manifest hash).
fn validate_direct_binding(manifest: &Value, header: &XstkHeader, shard_dir: &[ShardDirRow]) -> Result<()> {
    let Some(db) = manifest.get("direct_binding") else {
        let im = manifest.get("input_mode").and_then(Value::as_str).unwrap_or("");
        if im == "builtin_tokenizer_local_direct" {
            bail!("TOKEN_INDEX_DIRECT_BINDING_MISMATCH: direct input_mode manifest is missing direct_binding");
        }
        return Ok(());
    };
    if db.is_null() {
        let im = manifest.get("input_mode").and_then(Value::as_str).unwrap_or("");
        if im == "builtin_tokenizer_local_direct" {
            bail!("TOKEN_INDEX_DIRECT_BINDING_MISMATCH: direct input_mode manifest has null direct_binding");
        }
        return Ok(());
    }
    let obj = db
        .as_object()
        .ok_or_else(|| anyhow!("TOKEN_INDEX_DIRECT_BINDING_MISMATCH: direct_binding must be an object"))?;
    ensure!(
        obj.get("schema").and_then(Value::as_str) == Some("sxgc-arch-b-token-index-direct-binding-v1"),
        "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: direct_binding schema mismatch"
    );
    let raw = obj
        .get("raw_corpus")
        .and_then(Value::as_object)
        .ok_or_else(|| anyhow!("TOKEN_INDEX_DIRECT_BINDING_MISMATCH: raw_corpus missing"))?;
    let raw_path = raw.get("path").and_then(Value::as_str).unwrap_or("");
    ensure!(
        !raw_path.is_empty(),
        "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: raw_corpus.path missing"
    );
    let raw_bytes = raw
        .get("bytes")
        .and_then(Value::as_u64)
        .ok_or_else(|| anyhow!("TOKEN_INDEX_DIRECT_BINDING_MISMATCH: raw_corpus.bytes missing"))?;
    let raw_sha = require_hex32(
        raw.get("sha256").unwrap_or(&Value::Null),
        "raw_corpus.sha256",
    )?;
    ensure!(
        raw_sha == bytes32_to_hex(&header.identity.raw_sha256),
        "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: raw_corpus.sha256 disagrees with header"
    );

    let dm = obj
        .get("docs_map")
        .and_then(Value::as_object)
        .ok_or_else(|| anyhow!("TOKEN_INDEX_DIRECT_BINDING_MISMATCH: docs_map missing"))?;
    let seps_path = dm.get("seps_path").and_then(Value::as_str).unwrap_or("");
    ensure!(
        !seps_path.is_empty(),
        "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: docs_map.seps_path missing"
    );
    let seps_sha = require_hex32(
        dm.get("seps_sha256").unwrap_or(&Value::Null),
        "docs_map.seps_sha256",
    )?;
    ensure!(
        seps_sha == bytes32_to_hex(&header.identity.seps_sha256),
        "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: docs_map.seps_sha256 disagrees with header"
    );
    let meta_hex = bytes32_to_hex(&header.identity.meta_sha256);
    match dm.get("meta_sha256") {
        None | Some(Value::Null) => ensure!(
            header.identity.meta_sha256 == [0u8; 32],
            "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: docs_map meta null but header nonzero"
        ),
        Some(v) => {
            let s = require_hex32(v, "docs_map.meta_sha256")?;
            ensure!(
                s == meta_hex,
                "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: docs_map.meta_sha256 disagrees with header"
            );
        }
    }
    ensure!(
        dm.get("doc_count").and_then(Value::as_u64) == Some(header.doc_count)
            && dm.get("corpus_bytes").and_then(Value::as_u64) == Some(raw_bytes),
        "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: docs_map counts disagree with header/raw"
    );
    ensure!(
        dm.get("policy_id").and_then(Value::as_u64) == Some(header.policy_id as u64)
            && dm.get("policy").and_then(Value::as_str)
                == manifest.get("policy").and_then(Value::as_str),
        "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: docs_map policy disagrees with manifest/header"
    );
    let tok = obj
        .get("tokenizer")
        .and_then(Value::as_object)
        .ok_or_else(|| anyhow!("TOKEN_INDEX_DIRECT_BINDING_MISMATCH: tokenizer missing"))?;
    let tokenizer_sha = require_hex32(
        tok.get("sha256").unwrap_or(&Value::Null),
        "tokenizer.sha256",
    )?;
    let config_sha = require_hex32(
        tok.get("config_sha256").unwrap_or(&Value::Null),
        "tokenizer.config_sha256",
    )?;
    let vocab_sha = require_hex32(
        tok.get("vocab_sha256").unwrap_or(&Value::Null),
        "tokenizer.vocab_sha256",
    )?;
    ensure!(
        tokenizer_sha == bytes32_to_hex(&header.identity.tokenizer_sha256)
            && tok.get("vocab_size").and_then(Value::as_u64) == Some(u64::from(VOCAB_SIZE)),
        "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: tokenizer binding disagrees with header"
    );
    for key in ["path", "config_path", "implementation", "implementation_version"] {
        ensure!(
            tok.get(key).and_then(Value::as_str).map_or(false, |s| !s.is_empty()),
            "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: tokenizer.{key} missing"
        );
    }
    if let Some(mt) = manifest.get("tokenizer").and_then(Value::as_object) {
        ensure!(
            mt.get("sha256").and_then(Value::as_str) == Some(tokenizer_sha.as_str())
                && mt.get("config_sha256").and_then(Value::as_str) == Some(config_sha.as_str())
                && mt.get("vocab_sha256").and_then(Value::as_str) == Some(vocab_sha.as_str()),
            "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: manifest tokenizer block disagrees with direct_binding"
        );
    }

    match obj.get("container") {
        None | Some(Value::Null) => ensure!(
            header.identity.container_sha256 == [0u8; 32],
            "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: container null but header nonzero"
        ),
        Some(c) => {
            let co = c
                .as_object()
                .ok_or_else(|| anyhow!("TOKEN_INDEX_DIRECT_BINDING_MISMATCH: container must be object/null"))?;
            let sha = require_hex32(co.get("sha256").unwrap_or(&Value::Null), "container.sha256")?;
            ensure!(
                !co.get("path").and_then(Value::as_str).unwrap_or("").is_empty()
                    && sha == bytes32_to_hex(&header.identity.container_sha256),
                "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: container binding disagrees with header"
            );
        }
    }
    let docs_sha = require_hex32(obj.get("docs_sha256").unwrap_or(&Value::Null), "docs_sha256")?;
    ensure!(
        docs_sha == bytes32_to_hex(&header.identity.docs_sha256),
        "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: docs_sha256 disagrees with header"
    );
    let stream_sha = require_hex32(
        obj.get("token_id_stream_sha256_recomputed").unwrap_or(&Value::Null),
        "token_id_stream_sha256_recomputed",
    )?;
    ensure!(
        stream_sha == bytes32_to_hex(&header.identity.token_id_stream_sha256),
        "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: token_id_stream_sha256 disagrees with header"
    );
    let counts_sha = require_hex32(
        obj.get("token_counts_sha256_recomputed").unwrap_or(&Value::Null),
        "token_counts_sha256_recomputed",
    )?;
    ensure!(
        counts_sha == bytes32_to_hex(&header.identity.token_counts_sha256),
        "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: token_counts_sha256 disagrees with header"
    );
    if let Some(dp) = obj.get("docs_policy").and_then(Value::as_object) {
        ensure!(
            dp.get("doc_count").and_then(Value::as_u64) == Some(header.doc_count)
                && dp.get("token_count").and_then(Value::as_u64) == Some(header.token_count)
                && dp.get("separator_count").and_then(Value::as_u64) == Some(header.separator_count)
                && dp.get("terminator_count").and_then(Value::as_u64) == Some(header.terminator_count)
                && dp.get("policy_id").and_then(Value::as_u64) == Some(header.policy_id as u64),
            "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: docs_policy disagrees with header"
        );
    }
    ensure!(
        shard_dir.len() as u64 == header.shard_count,
        "TOKEN_INDEX_DIRECT_BINDING_MISMATCH: shard count disagrees with header"
    );
    Ok(())
}

// ----------------------------------------------------------- member directory

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct DirEntry {
    pub member_id: u32,
    pub codec: u32,
    pub flags: u32,
    pub reserved: u32,
    pub offset: u64,
    pub bytes: u64,
    pub count: u64,
    pub sha256: [u8; 32],
}

fn pack_dir_entry(e: &DirEntry) -> [u8; MEMBER_ENTRY_BYTES] {
    let mut o = [0u8; MEMBER_ENTRY_BYTES];
    pu32(&mut o, 0, e.member_id);
    pu32(&mut o, 4, e.codec);
    pu32(&mut o, 8, e.flags);
    pu32(&mut o, 12, e.reserved);
    pu64(&mut o, 16, e.offset);
    pu64(&mut o, 24, e.bytes);
    pu64(&mut o, 32, e.count);
    o[40..72].copy_from_slice(&e.sha256);
    o
}

fn parse_dir_entry(o: &[u8]) -> DirEntry {
    DirEntry {
        member_id: ru32(o, 0),
        codec: ru32(o, 4),
        flags: ru32(o, 8),
        reserved: ru32(o, 12),
        offset: ru64(o, 16),
        bytes: ru64(o, 24),
        count: ru64(o, 32),
        sha256: o[40..72].try_into().unwrap(),
    }
}

// -------------------------------------------------------------- docs member

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct DocRow {
    pub token_first_global: u64,
    pub token_count: u32,
    pub empty: bool,
}

pub(crate) fn build_docs_member(docs: &[DocRow], token_count: u64) -> Vec<u8> {
    let mut out = Vec::with_capacity(DOCS_HEADER + 16 * docs.len());
    out.extend_from_slice(MAGIC_DOCS);
    out.extend_from_slice(&1u32.to_le_bytes());
    out.extend_from_slice(&16u32.to_le_bytes());
    out.extend_from_slice(&(docs.len() as u64).to_le_bytes());
    out.extend_from_slice(&token_count.to_le_bytes());
    for d in docs {
        out.extend_from_slice(&d.token_first_global.to_le_bytes());
        out.extend_from_slice(&d.token_count.to_le_bytes());
        out.extend_from_slice(&u32::from(d.empty).to_le_bytes());
    }
    out
}

fn parse_docs_member(data: &[u8]) -> Result<(Vec<DocRow>, u64)> {
    if data.len() < DOCS_HEADER || &data[0..7] != MAGIC_DOCS {
        bail!("TOKEN_INDEX_DOCS_INVALID: bad docs header magic/size");
    }
    let version = ru32(data, 7);
    let row_bytes = ru32(data, 11);
    let doc_count = ru64(data, 15);
    let token_count = ru64(data, 23);
    ensure!(
        version == 1,
        "TOKEN_INDEX_UNSUPPORTED_VERSION: docs version {version}"
    );
    ensure!(
        row_bytes == 16,
        "TOKEN_INDEX_DOCS_INVALID: row_bytes={row_bytes} (want 16)"
    );
    let expect = DOCS_HEADER as u64 + doc_count * 16;
    ensure!(
        data.len() as u64 == expect,
        "TOKEN_INDEX_DOCS_INVALID: docs bytes {} != {expect}",
        data.len()
    );
    let mut rows = Vec::with_capacity(doc_count as usize);
    let mut running = 0u64;
    for i in 0..doc_count as usize {
        let off = DOCS_HEADER + 16 * i;
        let first = ru64(data, off);
        let cnt = ru32(data, off + 8);
        let flags = ru32(data, off + 12);
        ensure!(
            first == running,
            "TOKEN_INDEX_DOCS_INVALID: doc {i} token_first_global {first} != {running}"
        );
        ensure!(
            flags & !1 == 0,
            "TOKEN_INDEX_DOCS_INVALID: doc {i} has unknown flags {flags:#x}"
        );
        let empty = flags & 1 != 0;
        ensure!(
            empty == (cnt == 0),
            "TOKEN_INDEX_DOCS_INVALID: doc {i} empty flag {empty} disagrees with token_count {cnt}"
        );
        running = running
            .checked_add(u64::from(cnt))
            .ok_or_else(|| anyhow!("TOKEN_INDEX_DOCS_INVALID: token count overflow"))?;
        rows.push(DocRow {
            token_first_global: first,
            token_count: cnt,
            empty,
        });
    }
    ensure!(
        running == token_count,
        "TOKEN_INDEX_DOCS_INVALID: docs token sum {running} != token_count {token_count}"
    );
    Ok((rows, token_count))
}

// ---------------------------------------------------------- shard_dir member

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ShardDirRow {
    pub doc_start: u64,
    pub doc_count: u64,
    pub token_start: u64,
    pub token_count: u64,
    pub n_symbols: u64,
    pub virtual_base: u64,
    pub separator_count: u64,
    pub terminator_count: u64,
    pub c_table_member_id: u32,
    pub wavelet_member_id: u32,
    pub sa_member_id: u32,
}

pub(crate) fn build_shard_dir_member(rows: &[ShardDirRow]) -> Vec<u8> {
    let mut out = Vec::with_capacity(SHARD_DIR_HEADER + 80 * rows.len());
    out.extend_from_slice(MAGIC_SHARD_DIR);
    out.extend_from_slice(&1u32.to_le_bytes());
    out.extend_from_slice(&80u32.to_le_bytes());
    out.extend_from_slice(&(rows.len() as u64).to_le_bytes());
    for r in rows {
        out.extend_from_slice(&r.doc_start.to_le_bytes());
        out.extend_from_slice(&r.doc_count.to_le_bytes());
        out.extend_from_slice(&r.token_start.to_le_bytes());
        out.extend_from_slice(&r.token_count.to_le_bytes());
        out.extend_from_slice(&r.n_symbols.to_le_bytes());
        out.extend_from_slice(&r.virtual_base.to_le_bytes());
        out.extend_from_slice(&r.separator_count.to_le_bytes());
        out.extend_from_slice(&r.terminator_count.to_le_bytes());
        out.extend_from_slice(&r.c_table_member_id.to_le_bytes());
        out.extend_from_slice(&r.wavelet_member_id.to_le_bytes());
        out.extend_from_slice(&r.sa_member_id.to_le_bytes());
        out.extend_from_slice(&0u32.to_le_bytes());
    }
    out
}

fn parse_shard_dir_member(data: &[u8]) -> Result<Vec<ShardDirRow>> {
    if data.len() < SHARD_DIR_HEADER || &data[0..7] != MAGIC_SHARD_DIR {
        bail!("TOKEN_INDEX_SHARD_DIR_MISMATCH: bad shard_dir header");
    }
    let version = ru32(data, 7);
    let row_bytes = ru32(data, 11);
    let shard_count = ru64(data, 15);
    ensure!(
        version == 1,
        "TOKEN_INDEX_UNSUPPORTED_VERSION: shard_dir version {version}"
    );
    ensure!(
        row_bytes == 80,
        "TOKEN_INDEX_SHARD_DIR_MISMATCH: row_bytes={row_bytes} (want 80)"
    );
    let expect = SHARD_DIR_HEADER as u64 + shard_count * 80;
    ensure!(
        data.len() as u64 == expect,
        "TOKEN_INDEX_SHARD_DIR_MISMATCH: shard_dir bytes {} != {expect}",
        data.len()
    );
    let mut rows = Vec::with_capacity(shard_count as usize);
    for i in 0..shard_count as usize {
        let off = SHARD_DIR_HEADER + 80 * i;
        let r = ShardDirRow {
            doc_start: ru64(data, off),
            doc_count: ru64(data, off + 8),
            token_start: ru64(data, off + 16),
            token_count: ru64(data, off + 24),
            n_symbols: ru64(data, off + 32),
            virtual_base: ru64(data, off + 40),
            separator_count: ru64(data, off + 48),
            terminator_count: ru64(data, off + 56),
            c_table_member_id: ru32(data, off + 64),
            wavelet_member_id: ru32(data, off + 68),
            sa_member_id: ru32(data, off + 72),
        };
        ensure!(
            ru32(data, off + 76) == 0,
            "TOKEN_INDEX_SHARD_DIR_MISMATCH: shard {i} reserved nonzero"
        );
        ensure!(
            r.c_table_member_id == shard_member_id(i as u32, 0)
                && r.wavelet_member_id == shard_member_id(i as u32, 1)
                && r.sa_member_id == shard_member_id(i as u32, 2),
            "TOKEN_INDEX_SHARD_DIR_MISMATCH: shard {i} member ids disagree"
        );
        rows.push(r);
    }
    Ok(rows)
}

// ------------------------------------------------------------------ wavelet

pub(crate) struct Wavelet<'a> {
    data: &'a [u8],
    pub n: u64,
    pub zeros: [u64; WAVELET_LEVELS],
    level_off: [usize; WAVELET_LEVELS],
    nbytes: usize,
    nblocks: usize,
}

impl<'a> Wavelet<'a> {
    pub(crate) fn open(data: &'a [u8], shard_id: u32, n: u64) -> Result<Self> {
        if data.len() < WAVELET_HEADER || &data[0..7] != MAGIC_WAVELET {
            bail!("TOKEN_INDEX_WAVELET_INVALID: bad wavelet header magic/size");
        }
        let version = ru32(data, 7);
        let sid = ru32(data, 11);
        let wn = ru64(data, 15);
        let sigma = ru32(data, 23);
        let levels = ru32(data, 27);
        let rank_block = ru32(data, 31);
        let stride = ru32(data, 35);
        ensure!(
            version == 1,
            "TOKEN_INDEX_UNSUPPORTED_VERSION: wavelet version {version}"
        );
        ensure!(
            sid == shard_id && wn == n,
            "TOKEN_INDEX_WAVELET_INVALID: shard_id/N mismatch (got {sid}/{wn}, want {shard_id}/{n})"
        );
        ensure!(
            sigma == ALPHABET
                && levels as usize == WAVELET_LEVELS
                && rank_block as usize == RANK_BLOCK_BITS
                && stride as usize == SA_STRIDE,
            "TOKEN_INDEX_WAVELET_INVALID: schema parameters disagree"
        );
        let mut zeros = [0u64; WAVELET_LEVELS];
        for (lv, z) in zeros.iter_mut().enumerate() {
            *z = ru64(data, WAVELET_HEADER + 8 * lv);
        }
        let nbytes = ((n + 7) / 8) as usize;
        let nblocks = ((n + RANK_BLOCK_BITS as u64 - 1) / RANK_BLOCK_BITS as u64) as usize;
        let level_size = nbytes
            .checked_add(nblocks.checked_mul(4).ok_or_else(|| {
                anyhow!("TOKEN_INDEX_WAVELET_INVALID: rank block size overflow")
            })?)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_WAVELET_INVALID: level size overflow"))?;
        let total = WAVELET_HEADER + WAVELET_LEVELS * 8 + WAVELET_LEVELS * level_size;
        ensure!(
            data.len() == total,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet bytes {} != {total}",
            data.len()
        );
        let mut level_off = [0usize; WAVELET_LEVELS];
        for lv in 0..WAVELET_LEVELS {
            level_off[lv] = WAVELET_HEADER + WAVELET_LEVELS * 8 + lv * level_size;
        }
        Ok(Self {
            data,
            n,
            zeros,
            level_off,
            nbytes,
            nblocks,
        })
    }

    fn bit_at_level(&self, lv: usize, idx: u64) -> u8 {
        let off = self.level_off[lv] + (idx >> 3) as usize;
        (self.data[off] >> (idx & 7)) & 1
    }

    fn rank1_raw(&self, lv: usize, pos: u64) -> u64 {
        if pos == 0 {
            return 0;
        }
        let pos = pos.min(self.n);
        let mut block = (pos >> 9) as usize;
        let mut start = (block as u64) << 9;
        if block >= self.nblocks {
            block = self.nblocks - 1;
            start = (block as u64) << 9;
        }
        let base = u64::from(ru32(
            self.data,
            self.level_off[lv] + self.nbytes + 4 * block,
        ));
        let rem = pos - start;
        if rem == 0 {
            return base;
        }
        let byte_off = self.level_off[lv] + (start >> 3) as usize;
        let full = (rem / 8) as usize;
        let rem_bits = (rem % 8) as u32;
        let mut ones = 0u64;
        for j in 0..full {
            ones += u64::from(self.data[byte_off + j].count_ones());
        }
        if rem_bits != 0 {
            let mask = (1u8 << rem_bits) - 1;
            ones += u64::from((self.data[byte_off + full] & mask).count_ones());
        }
        base + ones
    }

    fn rank1(&self, lv: usize, pos: u64, steps: &mut u64) -> u64 {
        *steps += 1;
        self.rank1_raw(lv, pos)
    }

    pub(crate) fn rank_symbol(&self, sym: u32, pos: u64, steps: &mut u64) -> u64 {
        if pos == 0 || sym >= ALPHABET {
            return 0;
        }
        let pos = pos.min(self.n);
        let mut l = 0u64;
        let mut r = pos;
        for lv in 0..WAVELET_LEVELS {
            let bit = (sym >> (WAVELET_LEVELS - 1 - lv)) & 1;
            let ol = self.rank1(lv, l, steps);
            let orr = self.rank1(lv, r, steps);
            if bit == 1 {
                l = self.zeros[lv] + ol;
                r = self.zeros[lv] + orr;
            } else {
                l -= ol;
                r -= orr;
            }
        }
        r - l
    }

    pub(crate) fn histogram(&self, lo: u64, hi: u64, steps: &mut u64) -> BTreeMap<u32, u64> {
        let mut out = BTreeMap::new();
        if lo >= hi {
            return out;
        }
        let mut stack: Vec<(usize, u64, u64, u32)> = vec![(0, lo, hi, 0)];
        while let Some((lv, l, r, val)) = stack.pop() {
            if l >= r {
                continue;
            }
            if lv == WAVELET_LEVELS {
                *out.entry(val).or_insert(0) += r - l;
                continue;
            }
            let ol = self.rank1(lv, l, steps);
            let orr = self.rank1(lv, r, steps);
            let zl = l - ol;
            let zr = r - orr;
            let bitpos = (WAVELET_LEVELS - 1 - lv) as u32;
            if zr > zl {
                stack.push((lv + 1, zl, zr, val));
            }
            if orr > ol {
                stack.push((
                    lv + 1,
                    self.zeros[lv] + ol,
                    self.zeros[lv] + orr,
                    val | (1u32 << bitpos),
                ));
            }
        }
        out
    }

    pub(crate) fn access(&self, idx: u64, steps: &mut u64) -> u32 {
        let mut pos = idx;
        let mut val = 0u32;
        for lv in 0..WAVELET_LEVELS {
            let bit = u32::from(self.bit_at_level(lv, pos));
            val |= bit << (WAVELET_LEVELS - 1 - lv);
            let ones = self.rank1(lv, pos, steps);
            pos = if bit == 1 {
                self.zeros[lv] + ones
            } else {
                pos - ones
            };
        }
        val
    }

    fn validate_invariants(&self) -> Result<()> {
        for lv in 0..WAVELET_LEVELS {
            ensure!(
                self.zeros[lv] <= self.n,
                "TOKEN_INDEX_WAVELET_INVALID: level {lv} zeros {} > N {}",
                self.zeros[lv],
                self.n
            );
            // Tail padding bits beyond N must be zero.
            let tail_bits = (self.n % 8) as u32;
            if tail_bits != 0 {
                let last = self.data[self.level_off[lv] + self.nbytes - 1];
                let mask = !((1u8 << tail_bits) - 1);
                ensure!(
                    last & mask == 0,
                    "TOKEN_INDEX_WAVELET_INVALID: level {lv} bit padding nonzero"
                );
            }
            let rb_off = self.level_off[lv] + self.nbytes;
            let mut cum = 0u64;
            for b in 0..self.nblocks {
                let rb = u64::from(ru32(self.data, rb_off + 4 * b));
                ensure!(
                    rb == cum,
                    "TOKEN_INDEX_WAVELET_INVALID: level {lv} rank block {b} is {rb}, expected {cum}"
                );
                let start_bit = (b as u64) * RANK_BLOCK_BITS as u64;
                let end_bit = (start_bit + RANK_BLOCK_BITS as u64).min(self.n);
                let start_byte = (start_bit / 8) as usize;
                let end_byte = ((end_bit + 7) / 8) as usize;
                let mut ones = 0u64;
                for j in start_byte..end_byte {
                    let mut byte = self.data[self.level_off[lv] + j];
                    if j + 1 == end_byte {
                        let rem = (end_bit % 8) as u32;
                        if rem != 0 {
                            byte &= (1u8 << rem) - 1;
                        }
                    }
                    ones += u64::from(byte.count_ones());
                }
                cum += ones;
            }
            let total_ones = self.n - self.zeros[lv];
            ensure!(
                cum == total_ones,
                "TOKEN_INDEX_WAVELET_INVALID: level {lv} ones {cum} != N-zeros {total_ones}"
            );
        }
        Ok(())
    }
}

// ----------------------------------------------------------------- C / SA

fn parse_c_table(data: &[u8], shard_id: u32, n: u64) -> Result<Vec<u64>> {
    if data.len() < C_TABLE_HEADER || &data[0..7] != MAGIC_C_TABLE {
        bail!("TOKEN_INDEX_C_TABLE_MISMATCH: bad c_table header magic/size");
    }
    let version = ru32(data, 7);
    let sid = ru32(data, 11);
    let cn = ru64(data, 15);
    let sigma = ru32(data, 23);
    let reserved = ru32(data, 27);
    ensure!(
        version == 1,
        "TOKEN_INDEX_UNSUPPORTED_VERSION: c_table version {version}"
    );
    ensure!(
        sid == shard_id && cn == n,
        "TOKEN_INDEX_C_TABLE_MISMATCH: shard_id/N mismatch"
    );
    ensure!(
        sigma == ALPHABET,
        "TOKEN_INDEX_C_TABLE_MISMATCH: sigma={sigma} (want {ALPHABET})"
    );
    ensure!(
        reserved == 0,
        "TOKEN_INDEX_C_TABLE_MISMATCH: reserved nonzero"
    );
    let expect = C_TABLE_HEADER as u64 + (u64::from(sigma) + 1) * 8;
    ensure!(
        data.len() as u64 == expect,
        "TOKEN_INDEX_C_TABLE_MISMATCH: c_table bytes {} != {expect}",
        data.len()
    );
    let mut c = Vec::with_capacity(sigma as usize + 1);
    for i in 0..=sigma as usize {
        c.push(ru64(data, C_TABLE_HEADER + 8 * i));
    }
    ensure!(c[0] == 0, "TOKEN_INDEX_C_TABLE_MISMATCH: C[0] != 0");
    for i in 1..c.len() {
        ensure!(
            c[i] >= c[i - 1],
            "TOKEN_INDEX_C_TABLE_MISMATCH: C not monotone at {i}"
        );
    }
    ensure!(
        c[sigma as usize] == n,
        "TOKEN_INDEX_C_TABLE_MISMATCH: C[sigma] {} != N {n}",
        c[sigma as usize]
    );
    Ok(c)
}

fn parse_sa_samples(data: &[u8], shard_id: u32, n: u64) -> Result<()> {
    if data.len() < SA_HEADER || &data[0..7] != MAGIC_SA_SAMPLES {
        bail!("TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: bad sa_samples header magic/size");
    }
    let version = ru32(data, 7);
    let sid = ru32(data, 11);
    let sn = ru64(data, 15);
    let stride = ru32(data, 23);
    let reserved = ru32(data, 27);
    let count = ru64(data, 31);
    ensure!(
        version == 1,
        "TOKEN_INDEX_UNSUPPORTED_VERSION: sa_samples version {version}"
    );
    ensure!(
        sid == shard_id && sn == n && stride as usize == SA_STRIDE && reserved == 0,
        "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: sa_samples header mismatch"
    );
    let want = (n + SA_STRIDE as u64 - 1) / SA_STRIDE as u64;
    ensure!(
        count == want,
        "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: count {count} != {want}"
    );
    let expect = SA_HEADER as u64 + count * 8;
    ensure!(
        data.len() as u64 == expect,
        "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: sa_samples bytes {} != {expect}",
        data.len()
    );
    for k in 0..count as usize {
        let v = ru64(data, SA_HEADER + 8 * k);
        ensure!(
            v < n,
            "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: sample {k} value {v} >= N {n}"
        );
    }
    Ok(())
}

// -------------------------------------------------------------- writer

pub(crate) enum MemberSource {
    Bytes(Vec<u8>),
    File(std::path::PathBuf),
}

pub(crate) struct WriteMember {
    pub member_id: u32,
    pub codec: u32,
    pub count: u64,
    pub source: MemberSource,
}

pub(crate) struct HeaderCore {
    pub policy_id: u32,
    pub input_mode_id: u32,
    pub doc_count: u64,
    pub token_count: u64,
    pub shard_count: u64,
    pub n_symbols_total: u64,
    pub separator_count: u64,
    pub terminator_count: u64,
    pub identity: XstkIdentity,
}

fn sha256_file_stream(path: &Path) -> Result<(u64, [u8; 32])> {
    use std::io::Read;
    let mut f = File::open(path)
        .with_context(|| format!("TOKEN_INDEX_MEMBER_IO: open scratch {}", path.display()))?;
    let mut h = Sha256::new();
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

fn member_len_sha(m: &WriteMember) -> Result<(u64, [u8; 32])> {
    match &m.source {
        MemberSource::Bytes(b) => Ok((b.len() as u64, sha256_bytes(b))),
        MemberSource::File(p) => sha256_file_stream(p),
    }
}

/// Write a complete XSTK1 container deterministically to `partial_path`.
/// Every member's SHA-256 and the payload checksum are computed here; the
/// caller supplies the manifest member with matching receipts.
pub(crate) fn write_container(
    partial_path: &Path,
    core: &HeaderCore,
    mut members: Vec<WriteMember>,
) -> Result<(u64, Vec<(u32, u64, [u8; 32])>)> {
    members.sort_by_key(|m| m.member_id);
    ensure!(
        members.iter().any(|m| m.member_id == MEMBER_ID_MANIFEST),
        "TOKEN_INDEX_MANIFEST_MISMATCH: missing manifest member"
    );
    let meta: Vec<(u64, [u8; 32])> = members
        .iter()
        .map(member_len_sha)
        .collect::<Result<Vec<_>>>()?;
    // Layout pass: header, aligned members, aligned directory, footer.
    let mut offset = HEADER_BYTES as u64;
    let mut entries: Vec<DirEntry> = Vec::with_capacity(members.len());
    for (m, (bytes, sha)) in members.iter().zip(meta.iter()) {
        offset = align_up(offset, 8);
        entries.push(DirEntry {
            member_id: m.member_id,
            codec: m.codec,
            flags: 0,
            reserved: 0,
            offset,
            bytes: *bytes,
            count: m.count,
            sha256: *sha,
        });
        offset += *bytes;
    }
    let directory_offset = align_up(offset, 8);
    let directory_bytes = (entries.len() as u64) * MEMBER_ENTRY_BYTES as u64;
    let file_bytes = directory_offset + directory_bytes + FOOTER_BYTES as u64;
    let manifest_entry = entries
        .iter()
        .find(|e| e.member_id == MEMBER_ID_MANIFEST)
        .unwrap();
    let header = XstkHeader {
        header_version: 1,
        flags: 0,
        header_bytes: HEADER_BYTES as u32,
        member_entry_bytes: MEMBER_ENTRY_BYTES as u32,
        file_bytes,
        member_directory_offset: directory_offset,
        member_count: entries.len() as u32,
        vocab_size: VOCAB_SIZE,
        content_min: CONTENT_MIN,
        content_max: CONTENT_MAX,
        sep_id: SEP_ID,
        term_id: TERM_ID,
        alphabet: ALPHABET,
        wavelet_levels: WAVELET_LEVELS as u32,
        rank_block_bits: RANK_BLOCK_BITS as u32,
        sa_stride: SA_STRIDE as u32,
        policy_id: core.policy_id,
        orientation_id: ORIENTATION_ID_REVERSED,
        hash_id: HASH_ID_SHA256,
        input_mode_id: core.input_mode_id,
        doc_count: core.doc_count,
        token_count: core.token_count,
        shard_count: core.shard_count,
        n_symbols_total: core.n_symbols_total,
        separator_count: core.separator_count,
        terminator_count: core.terminator_count,
        identity: core.identity.clone(),
        manifest_member_offset: manifest_entry.offset,
        manifest_member_bytes: manifest_entry.bytes,
        manifest_member_sha256: manifest_entry.sha256,
    };
    let manifest_idx = members
        .iter()
        .position(|m| m.member_id == MEMBER_ID_MANIFEST)
        .unwrap();
    let manifest_bytes = match &members[manifest_idx].source {
        MemberSource::Bytes(b) => b.clone(),
        _ => bail!("TOKEN_INDEX_MANIFEST_MISMATCH: manifest member must be in-memory bytes"),
    };
    let payload_checksum = {
        let manifest_val: Value = serde_json::from_slice(&manifest_bytes)
            .context("TOKEN_INDEX_MANIFEST_MISMATCH: manifest is not JSON")?;
        let receipts = manifest_val
            .get("members")
            .and_then(Value::as_object)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_MANIFEST_MISMATCH: manifest lacks members"))?;
        // Fail closed before publish: receipts must describe the exact members.
        let mut expected = serde_json::Map::new();
        for e in &entries {
            if e.member_id == MEMBER_ID_MANIFEST {
                continue;
            }
            expected.insert(
                member_name(e.member_id).unwrap(),
                json!({"bytes": e.bytes, "sha256": bytes32_to_hex(&e.sha256)}),
            );
        }
        ensure!(
            *receipts == expected,
            "TOKEN_INDEX_MANIFEST_MISMATCH: manifest receipts disagree with packed members"
        );
        let checksum = sha256_hex(canonical_json(&Value::Object(receipts.clone())).as_bytes());
        ensure!(
            manifest_val
                .get("checksum")
                .and_then(|c| c.get("value"))
                .and_then(Value::as_str)
                == Some(checksum.as_str()),
            "TOKEN_INDEX_MANIFEST_MISMATCH: manifest checksum field disagrees with receipts"
        );
        hex_to_bytes32(&checksum, "payload_checksum")?
    };

    let tmp = partial_path.to_path_buf();
    {
        let mut f = File::create(&tmp)
            .with_context(|| format!("TOKEN_INDEX_MEMBER_IO: create {}", tmp.display()))?;
        use std::io::Write;
        let header_bytes = pack_header(&header);
        f.write_all(&header_bytes)?;
        let mut pos = HEADER_BYTES as u64;
        for (m, e) in members.iter().zip(entries.iter()) {
            while pos < e.offset {
                f.write_all(&[0u8])?;
                pos += 1;
            }
            match &m.source {
                MemberSource::Bytes(b) => {
                    f.write_all(b)?;
                    pos += b.len() as u64;
                }
                MemberSource::File(p) => {
                    use std::io::Read;
                    let mut src = File::open(p).with_context(|| {
                        format!("TOKEN_INDEX_MEMBER_IO: open scratch {}", p.display())
                    })?;
                    let mut h = Sha256::new();
                    let mut buf = vec![0u8; 1 << 20];
                    let mut copied = 0u64;
                    loop {
                        let n = src.read(&mut buf)?;
                        if n == 0 {
                            break;
                        }
                        h.update(&buf[..n]);
                        f.write_all(&buf[..n])?;
                        copied += n as u64;
                    }
                    let got: [u8; 32] = h.finalize().into();
                    ensure!(
                        copied == e.bytes && got == e.sha256,
                        "TOKEN_INDEX_MEMBER_IO: scratch {} changed while packing", p.display()
                    );
                    pos += copied;
                }
            }
            ensure!(pos == e.offset + e.bytes, "TOKEN_INDEX_MEMBER_IO: offset slip");
        }
        while pos < directory_offset {
            f.write_all(&[0u8])?;
            pos += 1;
        }
        for e in &entries {
            f.write_all(&pack_dir_entry(e))?;
        }
        pos += directory_bytes;
        // Footer: 72 B.
        let mut foot = [0u8; FOOTER_BYTES];
        foot[0..8].copy_from_slice(XSTK_MAGIC);
        pu64(&mut foot, 8, directory_offset);
        pu64(&mut foot, 16, directory_bytes);
        pu32(&mut foot, 24, entries.len() as u32);
        pu32(&mut foot, 28, 0);
        foot[32..64].copy_from_slice(&payload_checksum);
        pu64(&mut foot, 64, file_bytes);
        f.write_all(&foot)?;
        pos += FOOTER_BYTES as u64;
        ensure!(pos == file_bytes, "TOKEN_INDEX_MEMBER_IO: final size mismatch");
        f.flush()?;
        f.sync_all()?;
    }
    let out = entries
        .iter()
        .map(|e| (e.member_id, e.bytes, e.sha256))
        .collect();
    Ok((file_bytes, out))
}

// ------------------------------------------------------------------- reader

struct ShardData {
    plan: ShardDirRow,
    c_table: Vec<u64>,
    wavelet_off: usize,
    wavelet_bytes: usize,
    sa_off: usize,
}

pub struct TokenIndex {
    mmap: Mmap,
    header: XstkHeader,
    manifest: Value,
    entries: Vec<DirEntry>,
    docs: Vec<DocRow>,
    shard_dir: Vec<ShardDirRow>,
    shards: Vec<ShardData>,
    open_ms: f64,
}

fn member_slice<'a>(mmap: &'a [u8], e: &DirEntry) -> &'a [u8] {
    &mmap[e.offset as usize..(e.offset + e.bytes) as usize]
}

impl TokenIndex {
    pub fn open(path: &str) -> Result<Self> {
        let t0 = Instant::now();
        let file = File::open(path).with_context(|| format!("token-index: open {path}"))?;
        let meta = file
            .metadata()
            .with_context(|| format!("token-index: stat {path}"))?;
        ensure!(meta.is_file(), "token-index: {path} is not a regular file");
        let len = meta.len();
        ensure!(
            len >= (HEADER_BYTES + FOOTER_BYTES) as u64,
            "TOKEN_INDEX_TRUNCATED: {path} is {len} bytes"
        );
        // SAFETY: read-only map of a published immutable container.
        let mmap = unsafe { Mmap::map(&file) }
            .with_context(|| format!("token-index: mmap {path}"))?;
        if mmap.len() >= 4 && &mmap[0..4] == b"SXI2" {
            bail!("TOKEN_INDEX_FORMAT_REFUSED: {path} is an SXI2 byte container, not an XSTK1 token index");
        }
        let header = parse_header(&mmap[..HEADER_BYTES])?;
        ensure!(
            header.file_bytes == len,
            "TOKEN_INDEX_HEADER_MISMATCH: header file_bytes {} != actual {len}",
            header.file_bytes
        );
        let dir_off = header.member_directory_offset;
        ensure!(
            dir_off % 8 == 0,
            "TOKEN_INDEX_FOOTER_MISMATCH: directory offset {dir_off} not 8-aligned"
        );
        let dir_bytes = header.member_count as u64 * MEMBER_ENTRY_BYTES as u64;
        ensure!(
            dir_off + dir_bytes + FOOTER_BYTES as u64 == len,
            "TOKEN_INDEX_FOOTER_MISMATCH: directory end does not meet footer"
        );
        let foot = &mmap[len as usize - FOOTER_BYTES..];
        ensure!(
            &foot[0..8] == XSTK_MAGIC,
            "TOKEN_INDEX_FOOTER_MISMATCH: bad footer magic"
        );
        let foot_dir_off = ru64(foot, 8);
        let foot_dir_bytes = ru64(foot, 16);
        let foot_member_count = ru32(foot, 24);
        ensure!(
            foot_dir_off == dir_off
                && foot_dir_bytes == dir_bytes
                && foot_member_count == header.member_count
                && ru32(foot, 28) == 0
                && ru64(foot, 64) == len,
            "TOKEN_INDEX_FOOTER_MISMATCH: footer disagrees with header"
        );
        let footer_checksum: [u8; 32] = foot[32..64].try_into().unwrap();
        // Directory entries: sorted ascending by member_id, aligned and packed.
        let mut entries: Vec<DirEntry> = Vec::with_capacity(header.member_count as usize);
        for i in 0..header.member_count as usize {
            let off = (dir_off as usize) + i * MEMBER_ENTRY_BYTES;
            let e = parse_dir_entry(&mmap[off..off + MEMBER_ENTRY_BYTES]);
            ensure!(
                e.flags == 0 && e.reserved == 0,
                "TOKEN_INDEX_HEADER_MISMATCH: member {} flags/reserved nonzero",
                e.member_id
            );
            ensure!(
                member_name(e.member_id).is_some(),
                "TOKEN_INDEX_HEADER_MISMATCH: unknown member_id {}",
                e.member_id
            );
            if let Some(prev) = entries.last() {
                ensure!(
                    e.member_id > prev.member_id,
                    "TOKEN_INDEX_HEADER_MISMATCH: directory not sorted/unique at member {}",
                    e.member_id
                );
            }
            ensure!(
                e.offset % 8 == 0,
                "TOKEN_INDEX_HEADER_MISMATCH: member {} offset not aligned",
                e.member_id
            );
            ensure!(
                e.offset >= HEADER_BYTES as u64 && e.offset + e.bytes <= dir_off,
                "TOKEN_INDEX_HEADER_MISMATCH: member {} outside payload",
                e.member_id
            );
            entries.push(e);
        }
        // Exact expected member set for the header's shard count.
        let mut want_ids: Vec<u32> = vec![MEMBER_ID_MANIFEST, MEMBER_ID_DOCS, MEMBER_ID_SHARD_DIR];
        for s in 0..header.shard_count as u32 {
            for k in 0..3 {
                want_ids.push(shard_member_id(s, k));
            }
        }
        want_ids.sort_unstable();
        let have_ids: Vec<u32> = entries.iter().map(|e| e.member_id).collect();
        ensure!(
            have_ids == want_ids,
            "TOKEN_INDEX_HEADER_MISMATCH: member set {have_ids:?} != expected {want_ids:?}"
        );
        // Packed offsets: first member at header end; only alignment zero gaps.
        let mut cursor = HEADER_BYTES as u64;
        for e in &entries {
            let want = align_up(cursor, 8);
            ensure!(
                e.offset == want,
                "TOKEN_INDEX_HEADER_MISMATCH: member {} offset {} != packed {want}",
                e.member_id,
                e.offset
            );
            for &b in &mmap[cursor as usize..e.offset as usize] {
                ensure!(
                    b == 0,
                    "TOKEN_INDEX_HEADER_MISMATCH: nonzero alignment padding before member {}",
                    e.member_id
                );
            }
            cursor = e.offset + e.bytes;
        }
        let want_dir_off = align_up(cursor, 8);
        ensure!(
            want_dir_off == dir_off,
            "TOKEN_INDEX_HEADER_MISMATCH: directory offset {dir_off} != packed {want_dir_off}"
        );
        for &b in &mmap[cursor as usize..dir_off as usize] {
            ensure!(
                b == 0,
                "TOKEN_INDEX_HEADER_MISMATCH: nonzero padding before directory"
            );
        }
        // Fail-closed member SHA-256 verification.
        for e in &entries {
            let got = sha256_bytes(member_slice(&mmap, e));
            ensure!(
                got == e.sha256,
                "TOKEN_INDEX_MEMBER_SHA_MISMATCH: member {} ({}) sha256 mismatch",
                e.member_id,
                member_name(e.member_id).unwrap_or_default()
            );
        }
        let entry_of = |id: u32| -> &DirEntry {
            entries.iter().find(|e| e.member_id == id).expect("validated member set")
        };
        let manifest_entry = entry_of(MEMBER_ID_MANIFEST);
        ensure!(
            manifest_entry.offset == header.manifest_member_offset
                && manifest_entry.bytes == header.manifest_member_bytes
                && manifest_entry.sha256 == header.manifest_member_sha256,
            "TOKEN_INDEX_HEADER_MISMATCH: header manifest locator disagrees with directory"
        );
        let manifest_bytes = member_slice(&mmap, manifest_entry);
        let manifest: Value = serde_json::from_slice(manifest_bytes)
            .context("TOKEN_INDEX_MANIFEST_MISMATCH: manifest JSON parse failed")?;
        ensure!(
            manifest.get("schema").and_then(Value::as_str) == Some(MANIFEST_SCHEMA),
            "TOKEN_INDEX_MANIFEST_MISMATCH: manifest schema mismatch"
        );
        ensure!(
            manifest.get("format_version").and_then(Value::as_u64) == Some(1),
            "TOKEN_INDEX_UNSUPPORTED_VERSION: manifest format_version"
        );
        // Payload checksum over canonical member receipts.
        let receipts = manifest
            .get("members")
            .and_then(Value::as_object)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_MANIFEST_MISMATCH: manifest members missing"))?;
        let got_checksum = hex_to_bytes32(
            &sha256_hex(canonical_json(&Value::Object(receipts.clone())).as_bytes()),
            "payload_checksum",
        )?;
        ensure!(
            got_checksum == footer_checksum,
            "TOKEN_INDEX_FOOTER_MISMATCH: payload checksum disagrees with manifest receipts"
        );
        // Receipts must match every non-manifest directory entry exactly.
        let mut expected_receipts = serde_json::Map::new();
        for e in &entries {
            if e.member_id == MEMBER_ID_MANIFEST {
                continue;
            }
            let name = member_name(e.member_id).unwrap();
            expected_receipts.insert(
                name,
                json!({"bytes": e.bytes, "sha256": bytes32_to_hex(&e.sha256)}),
            );
        }
        ensure!(
            *receipts == expected_receipts,
            "TOKEN_INDEX_MANIFEST_MISMATCH: member receipts disagree with directory"
        );
        // Manifest checksum field.
        ensure!(
            manifest
                .get("checksum")
                .and_then(|c| c.get("value"))
                .and_then(Value::as_str)
                == Some(bytes32_to_hex(&got_checksum).as_str()),
            "TOKEN_INDEX_MANIFEST_MISMATCH: manifest checksum field disagrees"
        );
        // Manifest <-> header agreement.
        ensure!(
            manifest.get("input_mode_id").and_then(Value::as_u64) == Some(header.input_mode_id as u64)
                && manifest.get("policy_id").and_then(Value::as_u64) == Some(header.policy_id as u64)
                && manifest.get("header_bytes").and_then(Value::as_u64) == Some(header.header_bytes as u64)
                && manifest.get("orientation_id").and_then(Value::as_u64) == Some(header.orientation_id as u64),
            "TOKEN_INDEX_MANIFEST_MISMATCH: manifest/header id fields disagree"
        );
        let counts_obj = manifest
            .get("counts")
            .and_then(Value::as_object)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_MANIFEST_MISMATCH: manifest counts missing"))?;
        let count_field = |k: &str| -> Result<u64> {
            counts_obj
                .get(k)
                .and_then(Value::as_u64)
                .ok_or_else(|| anyhow!("TOKEN_INDEX_MANIFEST_MISMATCH: counts.{k} missing"))
        };
        ensure!(
            count_field("doc_count")? == header.doc_count
                && count_field("token_count")? == header.token_count
                && count_field("shard_count")? == header.shard_count
                && count_field("n_symbols_total")? == header.n_symbols_total
                && count_field("separator_count")? == header.separator_count
                && count_field("terminator_count")? == header.terminator_count,
            "TOKEN_INDEX_MANIFEST_MISMATCH: manifest counts disagree with header"
        );
        let manifest_identity = manifest
            .get("header_identity")
            .and_then(Value::as_object)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_MANIFEST_MISMATCH: header_identity missing"))?;
        let id_field = |k: &str| -> Result<String> {
            manifest_identity
                .get(k)
                .and_then(Value::as_str)
                .map(str::to_string)
                .ok_or_else(|| anyhow!("TOKEN_INDEX_MANIFEST_MISMATCH: header_identity.{k} missing"))
        };
        let h = &header.identity;
        ensure!(
            id_field("tier1_manifest_sha256")? == bytes32_to_hex(&h.tier1_manifest_sha256)
                && id_field("tokenizer_sha256")? == bytes32_to_hex(&h.tokenizer_sha256)
                && id_field("container_sha256")? == bytes32_to_hex(&h.container_sha256)
                && id_field("raw_sha256")? == bytes32_to_hex(&h.raw_sha256)
                && id_field("m15_sha256")? == bytes32_to_hex(&h.m15_sha256)
                && id_field("seps_sha256")? == bytes32_to_hex(&h.seps_sha256)
                && id_field("token_id_stream_sha256")? == bytes32_to_hex(&h.token_id_stream_sha256)
                && id_field("docs_sha256")? == bytes32_to_hex(&h.docs_sha256)
                && id_field("token_counts_sha256")? == bytes32_to_hex(&h.token_counts_sha256),
            "TOKEN_INDEX_MANIFEST_MISMATCH: manifest identity disagrees with header"
        );
        let meta_zero = h.meta_sha256 == [0u8; 32];
        match manifest_identity.get("meta_sha256") {
            None | Some(Value::Null) => ensure!(
                meta_zero,
                "TOKEN_INDEX_MANIFEST_MISMATCH: manifest meta null but header nonzero"
            ),
            Some(v) => ensure!(
                v.as_str() == Some(bytes32_to_hex(&h.meta_sha256).as_str()),
                "TOKEN_INDEX_MANIFEST_MISMATCH: manifest meta_sha256 disagrees with header"
            ),
        }

        // Docs and shard_dir members.
        let (docs, docs_token_count) = parse_docs_member(member_slice(&mmap, entry_of(MEMBER_ID_DOCS)))?;
        ensure!(
            docs.len() as u64 == header.doc_count && docs_token_count == header.token_count,
            "TOKEN_INDEX_DOCS_INVALID: docs counts disagree with header"
        );
        let shard_dir = parse_shard_dir_member(member_slice(&mmap, entry_of(MEMBER_ID_SHARD_DIR)))?;
        ensure!(
            shard_dir.len() as u64 == header.shard_count,
            "TOKEN_INDEX_SHARD_DIR_MISMATCH: shard count disagrees with header"
        );
        validate_shard_plan(&shard_dir, &docs, &header)?;
        validate_manifest_shard_plan(&manifest, &shard_dir)?;
        validate_direct_binding(&manifest, &header, &shard_dir)?;

        // Per-shard core members.
        let mut shards = Vec::with_capacity(shard_dir.len());
        for (s, plan) in shard_dir.iter().enumerate() {
            let c_entry = entry_of(plan.c_table_member_id);
            let w_entry = entry_of(plan.wavelet_member_id);
            let sa_entry = entry_of(plan.sa_member_id);
            let c_table = parse_c_table(
                member_slice(&mmap, c_entry),
                s as u32,
                plan.n_symbols,
            )?;
            let wdata = member_slice(&mmap, w_entry);
            let wavelet = Wavelet::open(wdata, s as u32, plan.n_symbols)?;
            wavelet.validate_invariants()?;
            parse_sa_samples(member_slice(&mmap, sa_entry), s as u32, plan.n_symbols)?;
            validate_c_against_wavelet(&c_table, &wavelet, plan)?;
            shards.push(ShardData {
                plan: plan.clone(),
                c_table,
                wavelet_off: w_entry.offset as usize,
                wavelet_bytes: w_entry.bytes as usize,
                sa_off: sa_entry.offset as usize,
            });
        }
        let open_ms = t0.elapsed().as_secs_f64() * 1e3;
        Ok(Self {
            mmap,
            header,
            manifest,
            entries,
            docs,
            shard_dir,
            shards,
            open_ms,
        })
    }

    pub fn header(&self) -> &XstkHeader {
        &self.header
    }

    pub fn manifest(&self) -> &Value {
        &self.manifest
    }

    pub fn open_ms(&self) -> f64 {
        self.open_ms
    }

    pub fn shard_count(&self) -> u64 {
        self.shards.len() as u64
    }

    pub(crate) fn vocab_size(&self) -> u64 {
        u64::from(self.header.vocab_size)
    }

    pub(crate) fn doc_row(&self, doc_id: u64) -> Result<DocRow> {
        self.docs
            .get(doc_id as usize)
            .cloned()
            .ok_or_else(|| anyhow!("TOKEN_INDEX_QUERY_INCONSISTENT: doc_id {doc_id} outside docs table"))
    }

    pub(crate) fn is_direct_binding(&self) -> bool {
        self.header.identity.tier1_manifest_sha256 == [0u8; 32]
            && self.manifest.get("direct_binding").is_some_and(|v| !v.is_null())
    }

    /// Validate the index against an optional Tier-1 sidecar supplied for
    /// byte-span mapping/verification. Direct-built indexes (zero
    /// tier1_manifest identity) compare only the common content bindings.
    pub fn validate_sidecar_compat(&self, tier1: &Tier1) -> Result<()> {
        let h = &self.header.identity;
        if h.tier1_manifest_sha256 != [0u8; 32] {
            return self.validate_identity(tier1);
        }
        let cmp = |field: &str, got: [u8; 32], want: &str| -> Result<()> {
            let got_hex = bytes32_to_hex(&got);
            ensure!(
                got_hex == want,
                "TOKEN_INDEX_IDENTITY_MISMATCH: {field} index {got_hex} != tier1 {want}"
            );
            Ok(())
        };
        cmp("tokenizer_sha256", h.tokenizer_sha256, tier1.tokenizer_sha256())?;
        if h.container_sha256 != [0u8; 32] {
            cmp("container_sha256", h.container_sha256, tier1.container_sha256())?;
        }
        cmp("raw_sha256", h.raw_sha256, tier1.raw_sha256())?;
        cmp("seps_sha256", h.seps_sha256, tier1.seps_sha256())?;
        match tier1.meta_sha256() {
            None => ensure!(
                h.meta_sha256 == [0u8; 32],
                "TOKEN_INDEX_IDENTITY_MISMATCH: index metasha nonzero but tier1 meta null"
            ),
            Some(s) => cmp("meta_sha256", h.meta_sha256, s)?,
        }
        cmp(
            "token_id_stream_sha256",
            h.token_id_stream_sha256,
            tier1.token_id_stream_sha256(),
        )?;
        cmp(
            "token_counts_sha256",
            h.token_counts_sha256,
            tier1.token_counts_sha256(),
        )?;
        let want_policy_id = match tier1.policy_name() {
            POLICY_A3 => POLICY_ID_A3,
            POLICY_A10 => POLICY_ID_A10,
            other => bail!("TOKEN_INDEX_IDENTITY_MISMATCH: tier1 policy {other:?} unknown"),
        };
        ensure!(
            self.header.policy_id == want_policy_id
                && self.manifest.get("policy").and_then(Value::as_str) == Some(tier1.policy_name())
                && self.header.vocab_size as u64 == tier1.vocab_size()
                && self.header.doc_count == tier1.n_docs()
                && self.header.token_count == tier1.total_tokens(),
            "TOKEN_INDEX_IDENTITY_MISMATCH: direct index binding disagrees with optional Tier-1 sidecar"
        );
        Ok(())
    }

    pub fn member_bytes(&self, id: u32) -> Option<&[u8]> {
        self.entries
            .iter()
            .find(|e| e.member_id == id)
            .map(|e| member_slice(&self.mmap, e))
    }

    fn wavelet_of(&self, shard_idx: usize) -> Result<Wavelet<'_>> {
        let s = &self.shards[shard_idx];
        Wavelet::open(
            &self.mmap[s.wavelet_off..s.wavelet_off + s.wavelet_bytes],
            shard_idx as u32,
            s.plan.n_symbols,
        )
    }

    fn sa_sample(&self, shard_idx: usize, k: u64) -> u64 {
        let s = &self.shards[shard_idx];
        ru64(&self.mmap, s.sa_off + SA_HEADER + 8 * k as usize)
    }

    /// Fail-closed binding against the opened Tier-1 sidecar and its
    /// manifest/tokenizer/container/raw/m15/seps/meta/token-stream/docs hashes.
    pub fn validate_identity(&self, tier1: &Tier1) -> Result<()> {
        let h = &self.header.identity;
        let cmp = |field: &str, got: [u8; 32], want: &str| -> Result<()> {
            let got_hex = bytes32_to_hex(&got);
            ensure!(
                got_hex == want,
                "TOKEN_INDEX_IDENTITY_MISMATCH: {field} index {got_hex} != tier1 {want}"
            );
            Ok(())
        };
        cmp("tier1_manifest_sha256", h.tier1_manifest_sha256, tier1.manifest_sha256())?;
        cmp("tokenizer_sha256", h.tokenizer_sha256, tier1.tokenizer_sha256())?;
        cmp("container_sha256", h.container_sha256, tier1.container_sha256())?;
        cmp("raw_sha256", h.raw_sha256, tier1.raw_sha256())?;
        cmp("m15_sha256", h.m15_sha256, tier1.m15_sha256())?;
        cmp("seps_sha256", h.seps_sha256, tier1.seps_sha256())?;
        match tier1.meta_sha256() {
            None => ensure!(
                h.meta_sha256 == [0u8; 32],
                "TOKEN_INDEX_IDENTITY_MISMATCH: index metasha nonzero but tier1 meta null"
            ),
            Some(s) => cmp("meta_sha256", h.meta_sha256, s)?,
        }
        cmp(
            "token_id_stream_sha256",
            h.token_id_stream_sha256,
            tier1.token_id_stream_sha256(),
        )?;
        cmp("docs_sha256", h.docs_sha256, tier1.docs_sha256())?;
        cmp(
            "token_counts_sha256",
            h.token_counts_sha256,
            tier1.token_counts_sha256(),
        )?;
        let want_policy_id = match tier1.policy_name() {
            POLICY_A3 => POLICY_ID_A3,
            POLICY_A10 => POLICY_ID_A10,
            other => bail!("TOKEN_INDEX_IDENTITY_MISMATCH: tier1 policy {other:?} unknown"),
        };
        ensure!(
            self.header.policy_id == want_policy_id,
            "TOKEN_INDEX_IDENTITY_MISMATCH: policy_id {} != {want_policy_id}",
            self.header.policy_id
        );
        ensure!(
            self.manifest.get("policy").and_then(Value::as_str) == Some(tier1.policy_name()),
            "TOKEN_INDEX_IDENTITY_MISMATCH: manifest policy disagrees with tier1"
        );
        ensure!(
            self.header.vocab_size as u64 == tier1.vocab_size(),
            "TOKEN_INDEX_IDENTITY_MISMATCH: vocab_size disagrees with tier1"
        );
        ensure!(
            self.header.doc_count == tier1.n_docs(),
            "TOKEN_INDEX_IDENTITY_MISMATCH: doc_count {} != tier1 {}",
            self.header.doc_count,
            tier1.n_docs()
        );
        ensure!(
            self.header.token_count == tier1.total_tokens(),
            "TOKEN_INDEX_IDENTITY_MISMATCH: token_count {} != tier1 {}",
            self.header.token_count,
            tier1.total_tokens()
        );
        ensure!(
            self.header.separator_count == self.header.doc_count
                && self.header.terminator_count == self.header.shard_count
                && self.header.n_symbols_total
                    == self.header.token_count + self.header.doc_count + self.header.shard_count,
            "TOKEN_INDEX_IDENTITY_MISMATCH: summary counts inconsistent"
        );
        ensure!(
            self.manifest
                .get("tokenizer")
                .and_then(|t| t.get("sha256"))
                .and_then(Value::as_str)
                == Some(tier1.tokenizer_sha256()),
            "TOKEN_INDEX_IDENTITY_MISMATCH: manifest tokenizer sha disagrees with tier1"
        );
        Ok(())
    }

    /// Exact FM backward search per shard and aggregate next-symbol histogram.
    pub fn search(&self, pattern: &[u32]) -> Result<IndexQuery> {
        let mut per_shard = Vec::with_capacity(self.shards.len());
        let mut histogram: BTreeMap<u32, u64> = BTreeMap::new();
        let mut raw_support = 0u64;
        let mut wavelet_rank_steps = 0u64;
        for (sidx, shard) in self.shards.iter().enumerate() {
            let w = self.wavelet_of(sidx)?;
            let n = shard.plan.n_symbols;
            let mut lo = 0u64;
            let mut hi = n;
            for &t in pattern {
                ensure!(
                    (t as usize) < shard.c_table.len(),
                    "TOKEN_INDEX_C_TABLE_MISMATCH: symbol {t} outside c_table"
                );
                let c = shard.c_table[t as usize];
                let rlo = w.rank_symbol(t, lo, &mut wavelet_rank_steps);
                let rhi = w.rank_symbol(t, hi, &mut wavelet_rank_steps);
                lo = c + rlo;
                hi = c + rhi;
                if lo >= hi {
                    lo = 0;
                    hi = 0;
                    break;
                }
            }
            let support = hi - lo;
            if support > 0 {
                ensure!(
                    lo < hi && hi <= n,
                    "TOKEN_INDEX_QUERY_INCONSISTENT: interval [{lo},{hi}) outside [0,{n})"
                );
                let shard_hist = w.histogram(lo, hi, &mut wavelet_rank_steps);
                let mut shard_sum = 0u64;
                for (&sym, &count) in &shard_hist {
                    ensure!(
                        sym != TERM_ID,
                        "TOKEN_INDEX_QUERY_INCONSISTENT: TERM leaked into next-symbol histogram"
                    );
                    ensure!(
                        sym == SEP_ID || (sym as u64) < u64::from(VOCAB_SIZE),
                        "TOKEN_INDEX_QUERY_INCONSISTENT: symbol {sym} outside alphabet"
                    );
                    ensure!(
                        count > 0,
                        "TOKEN_INDEX_QUERY_INCONSISTENT: zero histogram count"
                    );
                    *histogram.entry(sym).or_insert(0) += count;
                    shard_sum += count;
                }
                ensure!(
                    shard_sum == support,
                    "TOKEN_INDEX_QUERY_INCONSISTENT: shard histogram sum {shard_sum} != support {support}"
                );
            }
            raw_support += support;
            per_shard.push(ShardHit {
                shard_index: sidx,
                shard_id: sidx as u32,
                lo,
                hi,
                support,
            });
        }
        let sep_count = histogram.get(&SEP_ID).copied().unwrap_or(0);
        let content_support = raw_support - sep_count;
        let hist_sum: u64 = histogram.values().sum();
        ensure!(
            hist_sum == raw_support
                && content_support + sep_count == raw_support
                && histogram.keys().filter(|&&k| k != SEP_ID).all(|&k| (k as u64) < u64::from(VOCAB_SIZE)),
            "TOKEN_INDEX_QUERY_INCONSISTENT: aggregate accounting mismatch"
        );
        let distinct_symbols = histogram.len();
        let status = if raw_support == 0 {
            "OFF_CORPUS"
        } else if distinct_symbols == 1 {
            "FORCED"
        } else {
            "FORK"
        };
        Ok(IndexQuery {
            status,
            raw_support,
            content_support,
            sep_count,
            histogram,
            per_shard,
            distinct_symbols,
            wavelet_rank_steps,
        })
    }

    fn vstart_in_shard(&self, plan: &ShardDirRow, k: u64) -> Result<u64> {
        let doc = &self.docs[(plan.doc_start + k) as usize];
        ensure!(
            doc.token_first_global >= plan.token_start,
            "TOKEN_INDEX_DOCS_INVALID: doc token_first below shard token_start"
        );
        Ok(doc.token_first_global - plan.token_start + k)
    }

    fn doc_for_local_pos(
        &self,
        plan: &ShardDirRow,
        p_local: u64,
        depth: u64,
    ) -> Result<(u64, u64, DocRow)> {
        ensure!(
            plan.doc_count > 0,
            "TOKEN_INDEX_QUERY_INCONSISTENT: empty shard has no documents"
        );
        let mut lo = 0u64;
        let mut hi = plan.doc_count;
        while lo + 1 < hi {
            let mid = lo + (hi - lo) / 2;
            if self.vstart_in_shard(plan, mid)? <= p_local {
                lo = mid;
            } else {
                hi = mid;
            }
        }
        let k = lo;
        let vs = self.vstart_in_shard(plan, k)?;
        let doc_id = plan.doc_start + k;
        let doc = self.docs[doc_id as usize].clone();
        ensure!(
            vs <= p_local,
            "TOKEN_INDEX_QUERY_INCONSISTENT: doc binary search failed"
        );
        let local_off = p_local - vs;
        ensure!(
            local_off < u64::from(doc.token_count),
            "TOKEN_INDEX_QUERY_INCONSISTENT: occurrence at SEP/non-content position"
        );
        ensure!(
            local_off + depth <= u64::from(doc.token_count),
            "TOKEN_INDEX_QUERY_INCONSISTENT: occurrence crosses document boundary"
        );
        Ok((doc_id, local_off, doc))
    }

    /// Locate at most `limit` occurrence rows (output cap only; never changes
    /// exact support) using SA stride-64 samples and LF walks.
    pub fn locate_occurrences(
        &self,
        pattern: &[u32],
        iq: &IndexQuery,
        limit: u64,
    ) -> Result<LocateResult> {
        let depth = pattern.len() as u64;
        let mut occurrences = Vec::new();
        let mut rows_located = 0u64;
        let mut token_lf_steps = 0u64;
        let mut max_token_lf_steps = 0u64;
        let mut rank_steps = 0u64;
        'outer: for hit in &iq.per_shard {
            if hit.support == 0 {
                continue;
            }
            let shard = &self.shards[hit.shard_index];
            let plan = &shard.plan;
            let n = plan.n_symbols;
            let w = self.wavelet_of(hit.shard_index)?;
            for row in hit.lo..hit.hi {
                if rows_located >= limit {
                    break 'outer;
                }
                // Walk LF from `row` until a sampled row (row % 64 == 0).
                let mut cur = row;
                let mut steps = 0u64;
                let mut guard = 0u64;
                while cur % SA_STRIDE as u64 != 0 {
                    let sym = w.access(cur, &mut rank_steps);
                    ensure!(
                        (sym as usize) < shard.c_table.len(),
                        "TOKEN_INDEX_C_TABLE_MISMATCH: symbol {sym} outside c_table"
                    );
                    let lf = shard.c_table[sym as usize] + w.rank_symbol(sym, cur, &mut rank_steps);
                    ensure!(
                        lf < n,
                        "TOKEN_INDEX_QUERY_INCONSISTENT: LF({cur})={lf} >= N {n}"
                    );
                    cur = lf;
                    steps += 1;
                    guard += 1;
                    ensure!(
                        guard <= n,
                        "TOKEN_INDEX_QUERY_INCONSISTENT: LF walk exceeded N without sample"
                    );
                }
                let sample = self.sa_sample(hit.shard_index, cur / SA_STRIDE as u64);
                ensure!(
                    sample < n,
                    "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: sample value {sample} >= N {n}"
                );
                let sa_r = (sample + steps) % n;
                ensure!(
                    sa_r >= 1 && sa_r + depth <= n,
                    "TOKEN_INDEX_QUERY_INCONSISTENT: SA_R {sa_r} + depth {depth} out of range N {n}"
                );
                let p_local = n - sa_r - depth;
                let (doc_id, local_off, doc) =
                    self.doc_for_local_pos(plan, p_local, depth)?;
                let next_symbol = w.access(row, &mut rank_steps);
                ensure!(
                    next_symbol != TERM_ID,
                    "TOKEN_INDEX_QUERY_INCONSISTENT: TERM next symbol at row {row}"
                );
                let ends_doc = local_off + depth == u64::from(doc.token_count);
                let end_is_doc_end = next_symbol == SEP_ID;
                ensure!(
                    end_is_doc_end == ends_doc,
                    "TOKEN_INDEX_QUERY_INCONSISTENT: next symbol {next_symbol} disagrees with doc end {ends_doc}"
                );
                occurrences.push(IndexOccurrence {
                    shard_index: hit.shard_index,
                    shard_id: hit.shard_id,
                    row,
                    doc_id,
                    token_index_local: local_off,
                    token_global_index: doc.token_first_global + local_off,
                    next_symbol,
                    end_is_doc_end,
                });
                rows_located += 1;
                token_lf_steps += steps;
                max_token_lf_steps = max_token_lf_steps.max(steps);
            }
        }
        Ok(LocateResult {
            occurrences,
            rows_located,
            token_lf_steps,
            max_token_lf_steps,
            wavelet_rank_steps: rank_steps,
        })
    }
}

#[derive(Clone, Debug)]
pub struct ShardHit {
    pub shard_index: usize,
    pub shard_id: u32,
    pub lo: u64,
    pub hi: u64,
    pub support: u64,
}

pub struct IndexQuery {
    pub status: &'static str,
    pub raw_support: u64,
    pub content_support: u64,
    pub sep_count: u64,
    pub histogram: BTreeMap<u32, u64>,
    pub per_shard: Vec<ShardHit>,
    pub distinct_symbols: usize,
    pub wavelet_rank_steps: u64,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct IndexOccurrence {
    pub shard_index: usize,
    pub shard_id: u32,
    pub row: u64,
    pub doc_id: u64,
    pub token_index_local: u64,
    pub token_global_index: u64,
    pub next_symbol: u32,
    pub end_is_doc_end: bool,
}

pub struct LocateResult {
    pub occurrences: Vec<IndexOccurrence>,
    pub rows_located: u64,
    pub token_lf_steps: u64,
    pub max_token_lf_steps: u64,
    pub wavelet_rank_steps: u64,
}

/// Verify scratch shard member files for resume with the same header/size/
/// SHA-256/invariant checks used at container open.
pub(crate) fn verify_scratch_shard_files(
    c_table_path: &Path,
    wavelet_path: &Path,
    sa_path: &Path,
    shard_id: u32,
    plan: &ShardDirRow,
) -> Result<()> {
    let c_data = std::fs::read(c_table_path)
        .with_context(|| format!("scratch c_table {}", c_table_path.display()))?;
    let w_data = std::fs::read(wavelet_path)
        .with_context(|| format!("scratch wavelet {}", wavelet_path.display()))?;
    let sa_data = std::fs::read(sa_path)
        .with_context(|| format!("scratch sa_samples {}", sa_path.display()))?;
    let c = parse_c_table(&c_data, shard_id, plan.n_symbols)?;
    let w = Wavelet::open(&w_data, shard_id, plan.n_symbols)?;
    w.validate_invariants()?;
    parse_sa_samples(&sa_data, shard_id, plan.n_symbols)?;
    validate_c_against_wavelet(&c, &w, plan)?;
    Ok(())
}

fn validate_shard_plan(
    shard_dir: &[ShardDirRow],
    docs: &[DocRow],
    header: &XstkHeader,
) -> Result<()> {
    ensure!(
        !shard_dir.is_empty() || docs.is_empty(),
        "TOKEN_INDEX_SHARD_DIR_MISMATCH: documents present without shards"
    );
    let mut doc_cursor = 0u64;
    let mut token_cursor = 0u64;
    let mut virtual_cursor = 0u64;
    let mut n_total = 0u64;
    let mut sep_total = 0u64;
    let mut term_total = 0u64;
    for (s, r) in shard_dir.iter().enumerate() {
        ensure!(
            r.doc_start == doc_cursor,
            "TOKEN_INDEX_SHARD_DIR_MISMATCH: shard {s} doc_start {} != {doc_cursor}",
            r.doc_start
        );
        ensure!(
            r.token_start == token_cursor,
            "TOKEN_INDEX_SHARD_DIR_MISMATCH: shard {s} token_start {} != {token_cursor}",
            r.token_start
        );
        ensure!(
            r.virtual_base == virtual_cursor,
            "TOKEN_INDEX_SHARD_DIR_MISMATCH: shard {s} virtual_base {} != {virtual_cursor}",
            r.virtual_base
        );
        ensure!(
            r.terminator_count == 1 && r.separator_count == r.doc_count,
            "TOKEN_INDEX_SHARD_DIR_MISMATCH: shard {s} sep/term counts wrong"
        );
        ensure!(
            r.n_symbols == r.token_count + r.doc_count + 1,
            "TOKEN_INDEX_SHARD_DIR_MISMATCH: shard {s} n_symbols formula wrong"
        );
        ensure!(
            r.n_symbols <= SHARD_CAP,
            "TOKEN_INDEX_SHARD_DIR_MISMATCH: shard {s} n_symbols {} exceeds 2^30",
            r.n_symbols
        );
        ensure!(
            r.doc_count > 0,
            "TOKEN_INDEX_SHARD_DIR_MISMATCH: shard {s} has zero documents"
        );
        // Documents tile [0, doc_count) and token counts agree.
        let mut shard_tokens = 0u64;
        for d in r.doc_start..r.doc_start + r.doc_count {
            let doc = docs
                .get(d as usize)
                .ok_or_else(|| anyhow!("TOKEN_INDEX_SHARD_DIR_MISMATCH: doc {d} out of range"))?;
            ensure!(
                doc.token_first_global == r.token_start + shard_tokens,
                "TOKEN_INDEX_SHARD_DIR_MISMATCH: shard {s} doc {d} token_first disagrees"
            );
            shard_tokens += u64::from(doc.token_count);
        }
        ensure!(
            shard_tokens == r.token_count,
            "TOKEN_INDEX_SHARD_DIR_MISMATCH: shard {s} doc token sum {shard_tokens} != {}",
            r.token_count
        );
        doc_cursor += r.doc_count;
        token_cursor += r.token_count;
        virtual_cursor += r.n_symbols;
        n_total += r.n_symbols;
        sep_total += r.separator_count;
        term_total += r.terminator_count;
    }
    ensure!(
        doc_cursor == header.doc_count
            && token_cursor == header.token_count
            && n_total == header.n_symbols_total
            && virtual_cursor == header.n_symbols_total
            && sep_total == header.separator_count
            && term_total == header.terminator_count,
        "TOKEN_INDEX_SHARD_DIR_MISMATCH: shard totals disagree with header"
    );
    Ok(())
}

fn validate_manifest_shard_plan(manifest: &Value, shard_dir: &[ShardDirRow]) -> Result<()> {
    let plan_v = manifest
        .get("shard_plan")
        .and_then(Value::as_array)
        .ok_or_else(|| anyhow!("TOKEN_INDEX_MANIFEST_MISMATCH: shard_plan missing"))?;
    ensure!(
        plan_v.len() == shard_dir.len(),
        "TOKEN_INDEX_MANIFEST_MISMATCH: shard_plan length disagrees"
    );
    for (s, (v, r)) in plan_v.iter().zip(shard_dir.iter()).enumerate() {
        let f = |k: &str| -> Result<u64> {
            v.get(k)
                .and_then(Value::as_u64)
                .ok_or_else(|| anyhow!("TOKEN_INDEX_MANIFEST_MISMATCH: shard_plan[{s}].{k}"))
        };
        ensure!(
            f("shard_id")? == s as u64
                && f("doc_start")? == r.doc_start
                && f("doc_count")? == r.doc_count
                && f("token_start")? == r.token_start
                && f("token_count")? == r.token_count
                && f("n_symbols")? == r.n_symbols
                && f("virtual_base")? == r.virtual_base
                && f("separator_count")? == r.separator_count
                && f("terminator_count")? == r.terminator_count,
            "TOKEN_INDEX_MANIFEST_MISMATCH: shard_plan[{s}] disagrees with shard_dir"
        );
        ensure!(
            v.get("chi").map(Value::is_null).unwrap_or(true),
            "TOKEN_INDEX_MANIFEST_MISMATCH: shard_plan[{s}].chi must be null in v1"
        );
    }
    Ok(())
}

fn validate_c_against_wavelet(
    c: &[u64],
    wavelet: &Wavelet<'_>,
    plan: &ShardDirRow,
) -> Result<()> {
    let term_freq = c[TERM_ID as usize + 1] - c[TERM_ID as usize];
    let sep_freq = c[SEP_ID as usize + 1] - c[SEP_ID as usize];
    let content_total = c[VOCAB_SIZE as usize] - c[0];
    ensure!(
        term_freq == 1,
        "TOKEN_INDEX_C_TABLE_MISMATCH: TERM freq {term_freq} != 1"
    );
    ensure!(
        sep_freq == plan.separator_count,
        "TOKEN_INDEX_C_TABLE_MISMATCH: SEP freq {sep_freq} != separator_count {}",
        plan.separator_count
    );
    ensure!(
        content_total == plan.token_count,
        "TOKEN_INDEX_C_TABLE_MISMATCH: content freq sum {content_total} != token_count {}",
        plan.token_count
    );
    let mut steps = 0u64;
    let hist = wavelet.histogram(0, wavelet.n, &mut steps);
    for sym in 0..ALPHABET {
        let freq = c[sym as usize + 1] - c[sym as usize];
        let got = hist.get(&sym).copied().unwrap_or(0);
        ensure!(
            freq == got,
            "TOKEN_INDEX_C_TABLE_MISMATCH: symbol {sym} C freq {freq} != wavelet freq {got}"
        );
    }
    Ok(())
}

// ---------------------------------------------------------- build helpers

/// Build the C table bytes for a BWT (symbol frequencies cumulative).
pub(crate) fn build_c_table_member(shard_id: u32, n: u64, bwt: &[u32]) -> Result<Vec<u8>> {
    let mut counts = vec![0u64; ALPHABET as usize];
    for &sym in bwt {
        ensure!(
            sym < ALPHABET,
            "TOKEN_INDEX_INVALID_TOKEN_ID: BWT symbol {sym} outside alphabet"
        );
        counts[sym as usize] += 1;
    }
    let mut c = Vec::with_capacity(ALPHABET as usize + 1);
    let mut acc = 0u64;
    c.push(0u64);
    for &cnt in &counts {
        acc += cnt;
        c.push(acc);
    }
    ensure!(acc == n, "TOKEN_INDEX_C_TABLE_MISMATCH: C total {acc} != N {n}");
    let mut out = Vec::with_capacity(C_TABLE_HEADER + 8 * c.len());
    out.extend_from_slice(MAGIC_C_TABLE);
    out.extend_from_slice(&1u32.to_le_bytes());
    out.extend_from_slice(&shard_id.to_le_bytes());
    out.extend_from_slice(&n.to_le_bytes());
    out.extend_from_slice(&ALPHABET.to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    for v in c {
        out.extend_from_slice(&v.to_le_bytes());
    }
    Ok(out)
}

/// Build the wavelet member bytes for a BWT, matching the frozen Tier-2
/// payload layout exactly under the new `XSTW1` magic.
pub(crate) fn build_wavelet_member(shard_id: u32, n: u64, bwt: &[u32]) -> Result<Vec<u8>> {
    ensure!(bwt.len() as u64 == n, "wavelet input length mismatch");
    let mut counts = vec![0u64; ALPHABET as usize];
    for &sym in bwt {
        ensure!(
            sym < ALPHABET,
            "TOKEN_INDEX_INVALID_TOKEN_ID: BWT symbol {sym} outside alphabet"
        );
        counts[sym as usize] += 1;
    }
    let mut zeros = [0u64; WAVELET_LEVELS];
    for (lv, z) in zeros.iter_mut().enumerate() {
        let bit = WAVELET_LEVELS - 1 - lv;
        let mut ones = 0u64;
        for (sym, &cnt) in counts.iter().enumerate() {
            if ((sym >> bit) & 1) == 1 {
                ones += cnt;
            }
        }
        *z = n - ones;
    }
    let nbytes = ((n + 7) / 8) as usize;
    let nblocks = ((n + RANK_BLOCK_BITS as u64 - 1) / RANK_BLOCK_BITS as u64) as usize;
    let mut out = Vec::with_capacity(
        WAVELET_HEADER + WAVELET_LEVELS * 8 + WAVELET_LEVELS * (nbytes + 4 * nblocks),
    );
    out.extend_from_slice(MAGIC_WAVELET);
    out.extend_from_slice(&1u32.to_le_bytes());
    out.extend_from_slice(&shard_id.to_le_bytes());
    out.extend_from_slice(&n.to_le_bytes());
    out.extend_from_slice(&ALPHABET.to_le_bytes());
    out.extend_from_slice(&(WAVELET_LEVELS as u32).to_le_bytes());
    out.extend_from_slice(&(RANK_BLOCK_BITS as u32).to_le_bytes());
    out.extend_from_slice(&(SA_STRIDE as u32).to_le_bytes());
    for z in zeros {
        out.extend_from_slice(&z.to_le_bytes());
    }
    let mut cur: Vec<u32> = bwt.to_vec();
    let mut next: Vec<u32> = vec![0u32; bwt.len()];
    for lv in 0..WAVELET_LEVELS {
        let bit = WAVELET_LEVELS - 1 - lv;
        // Packed LSB-first bitvector.
        let mut packed = vec![0u8; nbytes];
        for (i, &sym) in cur.iter().enumerate() {
            if (sym >> bit) & 1 == 1 {
                packed[i >> 3] |= 1u8 << (i & 7);
            }
        }
        // Cumulative rank blocks every 512 bits (u32 ones before each block).
        let mut rb = Vec::with_capacity(nblocks * 4);
        let mut cum = 0u32;
        for b in 0..nblocks {
            rb.extend_from_slice(&cum.to_le_bytes());
            let start_bit = (b as u64) * RANK_BLOCK_BITS as u64;
            let end_bit = (start_bit + RANK_BLOCK_BITS as u64).min(n);
            let start_byte = (start_bit / 8) as usize;
            let end_byte = ((end_bit + 7) / 8) as usize;
            let mut ones = 0u32;
            for j in start_byte..end_byte {
                let mut byte = packed[j];
                if j + 1 == end_byte {
                    let rem = (end_bit % 8) as u32;
                    if rem != 0 {
                        byte &= (1u8 << rem) - 1;
                    }
                }
                ones += byte.count_ones();
            }
            cum += ones;
        }
        out.extend_from_slice(&packed);
        out.extend_from_slice(&rb);
        // Stable partition into zeros then ones for the next level.
        let mut zi = 0usize;
        let mut oi = zeros[lv] as usize;
        for &sym in &cur {
            if ((sym >> bit) & 1) == 1 {
                next[oi] = sym;
                oi += 1;
            } else {
                next[zi] = sym;
                zi += 1;
            }
        }
        debug_assert_eq!(zi, zeros[lv] as usize);
        debug_assert_eq!(oi, cur.len());
        std::mem::swap(&mut cur, &mut next);
    }
    Ok(out)
}

/// Build the SA sample member bytes: u64 `SA_R[64*k]` in local R coordinates.
pub(crate) fn build_sa_samples_member(shard_id: u32, n: u64, sa_r: &[u32]) -> Result<Vec<u8>> {
    ensure!(
        sa_r.len() as u64 == n,
        "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: sa_r length mismatch"
    );
    let count = (n + SA_STRIDE as u64 - 1) / SA_STRIDE as u64;
    let mut out = Vec::with_capacity(SA_HEADER + 8 * count as usize);
    out.extend_from_slice(MAGIC_SA_SAMPLES);
    out.extend_from_slice(&1u32.to_le_bytes());
    out.extend_from_slice(&shard_id.to_le_bytes());
    out.extend_from_slice(&n.to_le_bytes());
    out.extend_from_slice(&(SA_STRIDE as u32).to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&count.to_le_bytes());
    for k in 0..count as usize {
        let v = u64::from(sa_r[k * SA_STRIDE]);
        ensure!(
            v < n,
            "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: sample {k} value {v} >= N {n}"
        );
        out.extend_from_slice(&v.to_le_bytes());
    }
    Ok(out)
}

/// Build the cyclic BWT of `R_s = reverse(S_s)` (TERM at local 0) and return
/// `(bwt, sa_r)` where `sa_r[i]` is the rotation start in `R_s`.
pub(crate) fn build_cyclic_bwt(r: &[u32]) -> Result<(Vec<u32>, Vec<u32>)> {
    let n = r.len();
    ensure!(n > 0, "TOKEN_INDEX_WAVELET_INVALID: empty shard sequence");
    ensure!(
        r[0] == TERM_ID && r.iter().filter(|&&x| x == TERM_ID).count() == 1,
        "TOKEN_INDEX_INVALID_TOKEN_ID: R must start with unique TERM"
    );
    // Q = rotate_left(R, 1): TERM becomes the last symbol.
    let mut q: Vec<u32> = Vec::with_capacity(n);
    q.extend_from_slice(&r[1..]);
    q.push(TERM_ID);
    let sa_q = suffix_array_u32(&q);
    ensure!(sa_q.len() == n, "SA-IS returned wrong length");
    let mut sa_r = Vec::with_capacity(n);
    let mut bwt = Vec::with_capacity(n);
    for &s in &sa_q {
        let s = s as usize;
        let prev = if s == 0 { n - 1 } else { s - 1 };
        bwt.push(q[prev]);
        sa_r.push(((s + 1) % n) as u32);
    }
    Ok((bwt, sa_r))
}

/// Verify BWT inversion reproduces `R` and reversing reproduces `S`.
pub(crate) fn verify_bwt_inversion(bwt: &[u32], s: &[u32]) -> Result<()> {
    let n = bwt.len();
    ensure!(n == s.len() && n > 0, "BWT inversion size mismatch");
    let mut counts = vec![0u64; ALPHABET as usize];
    for &c in bwt {
        ensure!(
            c < ALPHABET,
            "TOKEN_INDEX_INVALID_TOKEN_ID: BWT symbol outside alphabet"
        );
        counts[c as usize] += 1;
    }
    ensure!(
        counts[TERM_ID as usize] == 1,
        "TOKEN_INDEX_INVALID_TOKEN_ID: BWT must carry exactly one TERM"
    );
    let mut c = vec![0u64; ALPHABET as usize + 1];
    for i in 0..ALPHABET as usize {
        c[i + 1] = c[i] + counts[i];
    }
    let mut seen = vec![0u64; ALPHABET as usize];
    let mut lf = vec![0u32; n];
    for i in 0..n {
        let sym = bwt[i] as usize;
        lf[i] = (c[sym] + seen[sym]) as u32;
        seen[sym] += 1;
    }
    // Row whose F symbol is TERM is the rotation starting at R[0] (TERM).
    let start_row = c[TERM_ID as usize] as usize;
    let mut row = start_row;
    let mut r = vec![0u32; n];
    r[0] = TERM_ID;
    for i in (1..n).rev() {
        r[i] = bwt[row];
        row = lf[row] as usize;
    }
    for i in 0..n {
        ensure!(
            r[i] == s[n - 1 - i],
            "TOKEN_INDEX_WAVELET_INVALID: BWT inversion failed at R[{i}]"
        );
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn lcg(state: &mut u64) -> u32 {
        *state = state
            .wrapping_mul(6364136223846793005)
            .wrapping_add(1442695040888963407);
        (*state >> 33) as u32
    }

    #[test]
    fn plan_shards_greedy_document_disjoint() {
        // Small counts fit in one shard.
        let p = plan_shards(&[2, 0, 3, 1]).unwrap();
        assert_eq!(p.len(), 1);
        assert_eq!(p[0].doc_start, 0);
        assert_eq!(p[0].doc_count, 4);
        assert_eq!(p[0].token_count, 6);
        assert_eq!(p[0].n_symbols, 6 + 4 + 1);
        assert_eq!(p[0].virtual_base, 0);
        assert_eq!(p[0].separator_count, 4);
        assert_eq!(p[0].terminator_count, 1);
        // A doc that cannot fit alone in a shard refuses by name.
        let err = plan_shards(&[u32::MAX]).unwrap_err().to_string();
        assert!(err.contains("TOKEN_INDEX_DOC_EXCEEDS_SHARD_CAP"), "{err}");
    }

    #[test]
    fn plan_shards_caps_at_2p30() {
        // Force several shards with synthetic counts near the cap without
        // allocating large vectors: total tokens in a shard <= 2^30 - docs - 1.
        let cap = SHARD_CAP;
        let almost = (cap - 10) as u32;
        let plan = plan_shards(&[almost, 100, almost]).unwrap();
        assert_eq!(plan.len(), 3);
        assert_eq!(plan[0].doc_count, 1);
        assert_eq!(plan[1].doc_count, 1);
        assert_eq!(plan[2].doc_count, 1);
        assert_eq!(plan[0].virtual_base, 0);
        assert_eq!(plan[1].virtual_base, plan[0].n_symbols);
        assert_eq!(plan[2].virtual_base, plan[0].n_symbols + plan[1].n_symbols);
        for s in &plan {
            assert!(s.n_symbols <= cap);
        }
    }

    #[test]
    fn cyclic_bwt_and_inversion_on_small_sequence() {
        // S = [1,2, SEP, 3, SEP, TERM] (two docs, one empty token doc)
        let s = vec![1u32, 2, SEP_ID, 3, SEP_ID, TERM_ID];
        let r: Vec<u32> = s.iter().rev().copied().collect();
        let (bwt, sa_r) = build_cyclic_bwt(&r).unwrap();
        // Naive cyclic BWT oracle.
        let n = r.len();
        let mut rows: Vec<(Vec<u32>, u32)> = (0..n)
            .map(|start| {
                let mut rot = Vec::with_capacity(n);
                for k in 0..n {
                    rot.push(r[(start + k) % n]);
                }
                (rot, start as u32)
            })
            .collect();
        rows.sort();
        for (i, (_, start)) in rows.iter().enumerate() {
            assert_eq!(sa_r[i], *start);
            let prev = ((start + n as u32 - 1) % n as u32) as usize;
            assert_eq!(bwt[i], r[prev]);
        }
        verify_bwt_inversion(&bwt, &s).unwrap();
    }

    #[test]
    fn wavelet_histogram_and_access_match_naive() {
        let mut state = 0xdead_beef_1234_5678u64;
        let n = 300usize;
        let bwt: Vec<u32> = (0..n)
            .map(|_| match lcg(&mut state) % 4 {
                0 => 0,
                1 => 1,
                2 => SEP_ID,
                _ => TERM_ID,
            })
            .collect();
        let wbytes = build_wavelet_member(0, n as u64, &bwt).unwrap();
        let w = Wavelet::open(&wbytes, 0, n as u64).unwrap();
        w.validate_invariants().unwrap();
        let mut steps = 0u64;
        for (i, &sym) in bwt.iter().enumerate() {
            assert_eq!(w.access(i as u64, &mut steps), sym, "access {i}");
        }
        let mut naive: BTreeMap<u32, u64> = BTreeMap::new();
        for &sym in &bwt[17..203] {
            *naive.entry(sym).or_insert(0) += 1;
        }
        let got = w.histogram(17, 203, &mut steps);
        assert_eq!(got, naive);
        for sym in [0u32, 1, SEP_ID, TERM_ID] {
            let cnt = bwt.iter().filter(|&&x| x == sym).count() as u64;
            assert_eq!(w.rank_symbol(sym, n as u64, &mut steps), cnt);
        }
    }

    #[test]
    fn c_table_matches_bwt_counts() {
        let bwt = vec![3u32, 1, SEP_ID, 1, TERM_ID, 3];
        let n = bwt.len() as u64;
        let cbytes = build_c_table_member(0, n, &bwt).unwrap();
        let c = parse_c_table(&cbytes, 0, n).unwrap();
        assert_eq!(c[0], 0);
        assert_eq!(*c.last().unwrap(), n);
        for sym in [1u32, 3, SEP_ID, TERM_ID] {
            let want = bwt.iter().filter(|&&x| x == sym).count() as u64;
            assert_eq!(c[sym as usize + 1] - c[sym as usize], want);
        }
    }

    #[test]
    fn docs_and_shard_dir_roundtrip_and_validation() {
        let docs = vec![
            DocRow { token_first_global: 0, token_count: 2, empty: false },
            DocRow { token_first_global: 2, token_count: 0, empty: true },
            DocRow { token_first_global: 2, token_count: 1, empty: false },
        ];
        let dbytes = build_docs_member(&docs, 3);
        let (parsed, tc) = parse_docs_member(&dbytes).unwrap();
        assert_eq!(parsed, docs);
        assert_eq!(tc, 3);
        let rows = vec![ShardDirRow {
            doc_start: 0,
            doc_count: 3,
            token_start: 0,
            token_count: 3,
            n_symbols: 7,
            virtual_base: 0,
            separator_count: 3,
            terminator_count: 1,
            c_table_member_id: 16,
            wavelet_member_id: 17,
            sa_member_id: 18,
        }];
        let sbytes = build_shard_dir_member(&rows);
        let parsed_rows = parse_shard_dir_member(&sbytes).unwrap();
        assert_eq!(parsed_rows, rows);
    }

    #[test]
    fn sa_samples_roundtrip() {
        let n = 10u64;
        let sa_r: Vec<u32> = (0..n as u32).rev().collect();
        let bytes = build_sa_samples_member(0, n, &sa_r).unwrap();
        parse_sa_samples(&bytes, 0, n).unwrap();
        let count = (n + 63) / 64;
        assert_eq!(count, 1);
        assert_eq!(ru64(&bytes, SA_HEADER), u64::from(sa_r[0]));
    }
}
