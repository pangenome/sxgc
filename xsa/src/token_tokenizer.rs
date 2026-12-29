//! Architecture B token-space index — W78B mode (a) exact built-in local
//! tokenizer component.
//!
//! Mode (a) (`builtin_tokenizer_local_validated_against_tier1`) tokenizes the
//! local raw corpus document content intervals with exactly one pinned
//! built-in implementation — the official `tokenizers` 0.22.2 crate (fixed
//! `onig` feature set, no runtime selection/plugin/env gate) — and validates
//! the result token-for-token (token IDs, byte spans, document boundaries,
//! content hashes, boundary bitvector/rank, SEP/TERM policy) against an
//! accepted local Tier-1 sidecar before any token-order container is
//! published. Any mismatch fails closed with a named refusal and publishes
//! nothing.
//!
//! Every bound input is read-only; the component never mutates Tier-1/Tier-2
//! or container assets, never writes a sidecar, and performs no network I/O
//! or cross-machine transfer. `validate_against_tier1` records pre/post
//! SHA-256 of every bound input it reads and reports every input hash check in
//! its evidence.
//!
//! Integration seam for W78A (`xsa token-build --input-mode builtin-tokenizer
//! --tokenizer TOKENIZER_JSON --tokenizer-config CONFIG_JSON
//! --validate-against-tier1 LOCAL_MANIFEST`):
//!
//! 1. `BuiltinTokenizer::open(tokenizer_json, tokenizer_config)` loads and
//!    policy-checks the bound tokenizer/config and computes the identity.
//! 2. `validate_against_tier1(manifest_path, raw_corpus_path, &tier1,
//!    &shard_ranges, on_doc)` validates the accepted Tier-1 reference and
//!    streams each document's token IDs/spans to `on_doc` in m15 ordinal
//!    order. The caller appends `SEP_ID` after each document and `TERM_ID`
//!    once per shard (the same policy is enforced and digested here by
//!    `ShardSequenceBuilder`), binds `identity` into the XSTK1 manifest, and
//!    publishes only after this function returns `Ok`.
//! 3. `ModeAValidationEvidence::to_json()` carries the exact hashes/counts
//!    the XSTK1 manifest and receipt bind (tokenizer/config/vocab/
//!    implementation identity, token stream/boundary/token-count hashes,
//!    per-shard SEP/TERM sequence digests, pre/post input hashes).

#![allow(dead_code)]

use crate::tier1::Tier1;
use anyhow::{anyhow, bail, ensure, Context, Result};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, HashMap};
use std::fs::File;
use std::io::Read;
use std::os::unix::fs::FileExt;
use std::path::{Path, PathBuf};
use std::time::Instant;
use tokenizers::pre_tokenizers::byte_level::ByteLevel;
use tokenizers::Tokenizer;

pub const VOCAB_SIZE: u32 = 100_278;
pub const CONTENT_MIN_ID: u32 = 0;
pub const CONTENT_MAX_ID: u32 = 100_277;
pub const SEP_ID: u32 = 100_278;
pub const TERM_ID: u32 = 100_279;
pub const ALPHABET_SIZE: u32 = 100_280;
pub const TOKEN_WIDTH_BITS: u32 = 17;
pub const EOS_ID: u32 = 100_257;
pub const PAD_ID: u32 = 100_277;
pub const BOUNDARY_ID: u32 = 100_278;
pub const GUARD_ID: u32 = 100_279;
pub const A3_POLICY: &str = "xsep_v1_flags1_last_partial_tail";
pub const A10_POLICY: &str = "xpm1_pile_seps_meta_v1";
pub const SEPARATOR_BYTE: u8 = 0x1e;

pub const IMPLEMENTATION_NAME: &str = "tokenizers";
pub const IMPLEMENTATION_VERSION: &str = "0.22.2";
pub const IMPLEMENTATION_FEATURES: &str = "onig";

pub const REFUSAL_TOKENIZER_HASH_MISMATCH: &str = "TOKEN_INDEX_TOKENIZER_HASH_MISMATCH";
pub const REFUSAL_TOKENIZER_IMPL_MISMATCH: &str = "TOKEN_INDEX_TOKENIZER_IMPL_MISMATCH";
pub const REFUSAL_TOKENIZER_POLICY_REFUSED: &str = "TOKEN_INDEX_TOKENIZER_POLICY_REFUSED";
pub const REFUSAL_TOKENIZER_MISMATCH: &str = "TOKEN_INDEX_TOKENIZER_MISMATCH";
pub const REFUSAL_INVALID_TOKEN_ID: &str = "TOKEN_INDEX_INVALID_TOKEN_ID";
pub const REFUSAL_TIER1_REFERENCE_REQUIRED: &str = "TOKEN_INDEX_TIER1_REFERENCE_REQUIRED";
pub const REFUSAL_NONLOCAL_INPUT_REFUSED: &str = "TOKEN_INDEX_NONLOCAL_INPUT_REFUSED";
pub const REFUSAL_RAW_CORPUS_REQUIRED: &str = "TOKEN_INDEX_RAW_CORPUS_REQUIRED";
pub const REFUSAL_DOCS_MAP_REQUIRED: &str = "TOKEN_INDEX_DOCS_MAP_REQUIRED";
pub const REFUSAL_LIMIT_BYTES_REFUSED: &str = "TOKEN_INDEX_LIMIT_BYTES_REFUSED";
pub const REFUSAL_DOCS_MAP_COVERAGE_REFUSED: &str = "TOKEN_INDEX_DOCS_MAP_COVERAGE_REFUSED";

const SOURCE_TEXT: &str = include_str!("token_tokenizer.rs");
const SCHEMA_EVIDENCE: &str = "w78b-builtin-tokenizer-mode-a-evidence-v1";
const HASH_CHUNK: usize = 1 << 20;

/// Embedded refusal code helper: every mode (a) refusal starts with its named
/// code so downstream gates and receipts classify fail-closed exits exactly.
fn refuse(code: &str, detail: impl std::fmt::Display) -> anyhow::Error {
    anyhow!("{code}: {detail}")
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

fn sha256_hex(bytes: &[u8]) -> String {
    let mut h = Sha256::new();
    h.update(bytes);
    hex(&h.finalize())
}

fn sha256_file(path: &Path, label: &str) -> Result<(u64, String)> {
    let mut file =
        File::open(path).with_context(|| format!("{label}: open {}", path.display()))?;
    let meta = file
        .metadata()
        .with_context(|| format!("{label}: stat {}", path.display()))?;
    ensure!(
        meta.is_file(),
        "{label}: {} is not a regular file",
        path.display()
    );
    let mut h = Sha256::new();
    let mut buf = vec![0u8; HASH_CHUNK];
    let mut total = 0u64;
    loop {
        let n = file
            .read(&mut buf)
            .with_context(|| format!("{label}: read {}", path.display()))?;
        if n == 0 {
            break;
        }
        total = total
            .checked_add(n as u64)
            .ok_or_else(|| anyhow!("{label}: size overflow"))?;
        h.update(&buf[..n]);
    }
    Ok((total, hex(&h.finalize())))
}

fn read_exact_at(file: &File, mut buf: &mut [u8], mut offset: u64, label: &str) -> Result<()> {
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

/// Local same-machine path rule: URL-like schemes and non-regular files are
/// refused with `TOKEN_INDEX_NONLOCAL_INPUT_REFUSED`; missing files use the
/// caller's binding code (tokenizer/config hash binding).
fn local_regular_file(path: &Path, label: &str, missing_code: &str) -> Result<PathBuf> {
    let s = path
        .to_str()
        .ok_or_else(|| refuse(REFUSAL_NONLOCAL_INPUT_REFUSED, format!("{label}: non-UTF-8 path")))?;
    let lower = s.to_ascii_lowercase();
    if lower.contains("://")
        || lower.starts_with("s3:")
        || lower.starts_with("http:")
        || lower.starts_with("https:")
        || lower.starts_with("gs:")
        || lower.starts_with("ssh:")
    {
        return Err(refuse(
            REFUSAL_NONLOCAL_INPUT_REFUSED,
            format!("{label} path {s:?} is not a local same-machine path"),
        ));
    }
    let canon = std::fs::canonicalize(path).map_err(|e| {
        refuse(
            missing_code,
            format!("{label} {}: {e}", path.display()),
        )
    })?;
    let meta = std::fs::metadata(&canon)
        .with_context(|| format!("{label}: stat {}", canon.display()))?;
    if !meta.is_file() {
        return Err(refuse(
            REFUSAL_NONLOCAL_INPUT_REFUSED,
            format!("{label} {} is not a regular local file", canon.display()),
        ));
    }
    Ok(canon)
}

/// Canonical JSON (sorted keys, no spaces), matching the Tier-1/Tier-2
/// receipts convention.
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

/// Python `json.dumps(s, ensure_ascii=True)` string quoting, needed to
/// reproduce Emender's `vocab_sha256` (`865b2fe9…` for the accepted OLMo
/// 275M tokenizer) exactly.
fn python_json_quote(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 2);
    out.push('"');
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\u{08}' => out.push_str("\\b"),
            '\u{0c}' => out.push_str("\\f"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c if (c as u32) < 0x7f => out.push(c),
            c if (c as u32) <= 0xffff => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => {
                let n = c as u32 - 0x10000;
                let hi = 0xd800 + (n >> 10);
                let lo = 0xdc00 + (n & 0x3ff);
                out.push_str(&format!("\\u{:04x}\\u{:04x}", hi, lo));
            }
        }
    }
    out.push('"');
    out
}

/// SHA-256 of the canonical sorted vocabulary JSON, matching
/// `hashlib.sha256(json.dumps(tok.get_vocab(), sort_keys=True,
/// separators=(",", ":")).encode())`.
fn vocabulary_sha256(vocab: &HashMap<String, u32>) -> String {
    let mut keys: Vec<&String> = vocab.keys().collect();
    keys.sort();
    let mut out = String::from("{");
    for (i, k) in keys.iter().enumerate() {
        if i != 0 {
            out.push(',');
        }
        out.push_str(&python_json_quote(k));
        out.push(':');
        out.push_str(&vocab[*k].to_string());
    }
    out.push('}');
    sha256_hex(out.as_bytes())
}

/// GPT-2 / `tokenizers` ByteLevel byte→Unicode letter mapping, inverted to
/// char→byte so every token ID's vocabulary spelling maps back to its exact
/// source bytes.
fn byte_level_decoder() -> HashMap<char, u8> {
    let mut dec = HashMap::with_capacity(256);
    let mut n = 0u32;
    for b in 0u8..=255 {
        let c = if (33..=126).contains(&b) || (161..=172).contains(&b) || (174..=255).contains(&b) {
            char::from_u32(b as u32).expect("ascii char")
        } else {
            let c = char::from_u32(256 + n).expect("byte-level char");
            n += 1;
            c
        };
        dec.insert(c, b);
    }
    dec
}

// ------------------------------------------------------------------ identity

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SpecialTokenPolicy {
    pub normalization: String,
    pub add_special_tokens: bool,
    pub stored_in_stream: bool,
    pub vocab_size: u32,
    pub content_min_id: u32,
    pub content_max_id: u32,
    pub eos_id: u32,
    pub pad_id: u32,
    pub boundary_id: u32,
    pub guard_id: u32,
    pub byte_fallback: String,
}

impl SpecialTokenPolicy {
    pub fn accepted() -> Self {
        Self {
            normalization: "none".to_string(),
            add_special_tokens: false,
            stored_in_stream: false,
            vocab_size: VOCAB_SIZE,
            content_min_id: CONTENT_MIN_ID,
            content_max_id: CONTENT_MAX_ID,
            eos_id: EOS_ID,
            pad_id: PAD_ID,
            boundary_id: BOUNDARY_ID,
            guard_id: GUARD_ID,
            byte_fallback: "exact byte-level decoder; token byte strings tile each document content interval".to_string(),
        }
    }

    pub fn to_json(&self) -> Value {
        json!({
            "add_special_tokens": self.add_special_tokens,
            "boundary_id": self.boundary_id,
            "byte_fallback": self.byte_fallback,
            "content_max_id": self.content_max_id,
            "content_min_id": self.content_min_id,
            "eos_id": self.eos_id,
            "guard_id": self.guard_id,
            "normalization": self.normalization,
            "pad_id": self.pad_id,
            "stored_in_stream": self.stored_in_stream,
            "vocab_size": self.vocab_size,
        })
    }
}

/// Exact tokenizer/config/vocabulary/implementation identity bound into the
/// XSTK1 manifest and receipt (Q10). `implementation_sha256` is the canonical
/// SHA-256 over the implementation name, pinned crate version, fixed feature
/// set, implementation source file hash, source commit, and compiled artifact
/// hash.
#[derive(Clone, Debug)]
pub struct TokenizerIdentity {
    pub tokenizer_json_path: String,
    pub tokenizer_sha256: String,
    pub tokenizer_bytes: u64,
    pub tokenizer_config_path: String,
    pub config_sha256: String,
    pub config_bytes: u64,
    pub vocab_size: u32,
    pub vocab_sha256: String,
    pub model_type: String,
    pub implementation: String,
    pub implementation_version: String,
    pub implementation_features: String,
    pub implementation_kind: String,
    pub source_file_sha256: String,
    pub source_git_commit: Option<String>,
    pub compiled_artifact_path: String,
    pub compiled_artifact_sha256: String,
    pub compiled_artifact_bytes: u64,
    pub implementation_sha256: String,
    pub special_token_policy: SpecialTokenPolicy,
}

impl TokenizerIdentity {
    pub fn to_json(&self) -> Value {
        let mut v = json!({
            "tokenizer_json_path": self.tokenizer_json_path,
            "tokenizer_sha256": self.tokenizer_sha256,
            "tokenizer_bytes": self.tokenizer_bytes,
            "tokenizer_config_path": self.tokenizer_config_path,
            "config_sha256": self.config_sha256,
            "config_bytes": self.config_bytes,
            "vocab_size": self.vocab_size,
            "vocab_sha256": self.vocab_sha256,
            "model_type": self.model_type,
            "implementation": self.implementation,
            "implementation_version": self.implementation_version,
            "implementation_features": self.implementation_features,
            "implementation_kind": self.implementation_kind,
            "source_file_sha256": self.source_file_sha256,
            "source_git_commit": self.source_git_commit,
            "compiled_artifact_path": self.compiled_artifact_path,
            "compiled_artifact_sha256": self.compiled_artifact_sha256,
            "compiled_artifact_bytes": self.compiled_artifact_bytes,
            "implementation_sha256": self.implementation_sha256,
            "special_token_policy": self.special_token_policy.to_json(),
        });
        v["schema"] = json!("w78b-builtin-tokenizer-identity-v1");
        v
    }
}

fn implementation_sha256(identity: &TokenizerIdentity) -> String {
    let v = json!({
        "compiled_artifact_sha256": identity.compiled_artifact_sha256,
        "implementation": identity.implementation,
        "implementation_features": identity.implementation_features,
        "implementation_version": identity.implementation_version,
        "source_file_sha256": identity.source_file_sha256,
        "source_git_commit": identity.source_git_commit,
    });
    sha256_hex(canonical_json(&v).as_bytes())
}

fn source_git_commit() -> Option<String> {
    let out = std::process::Command::new("git")
        .arg("-C")
        .arg(env!("CARGO_MANIFEST_DIR"))
        .args(["rev-parse", "HEAD"])
        .output()
        .ok()?;
    if !out.status.success() {
        return None;
    }
    let s = String::from_utf8(out.stdout).ok()?;
    let s = s.trim();
    if s.len() == 40 && s.chars().all(|c| c.is_ascii_hexdigit()) {
        Some(s.to_string())
    } else {
        None
    }
}

// ------------------------------------------------------------------- policy

fn require_bool(v: &Value, key: &str, expected: bool, what: &str) -> Result<()> {
    let got = v
        .get(key)
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what} missing {key}")))?;
    if got.as_bool() != Some(expected) {
        return Err(refuse(
            REFUSAL_TOKENIZER_POLICY_REFUSED,
            format!("{what}.{key} must be {expected}, got {got}"),
        ));
    }
    Ok(())
}

fn require_u64(v: &Value, key: &str, expected: u64, what: &str) -> Result<()> {
    let got = v
        .get(key)
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what} missing {key}")))?;
    if got.as_u64() != Some(expected) {
        return Err(refuse(
            REFUSAL_TOKENIZER_POLICY_REFUSED,
            format!("{what}.{key} must be {expected}, got {got}"),
        ));
    }
    Ok(())
}

fn require_str(v: &Value, key: &str, expected: &str, what: &str) -> Result<()> {
    let got = v
        .get(key)
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what} missing {key}")))?;
    if got.as_str() != Some(expected) {
        return Err(refuse(
            REFUSAL_TOKENIZER_POLICY_REFUSED,
            format!("{what}.{key} must be {expected:?}, got {got}"),
        ));
    }
    Ok(())
}

fn token_content_string(value: &Value) -> Option<&str> {
    if let Some(s) = value.as_str() {
        return Some(s);
    }
    value
        .as_object()
        .and_then(|o| o.get("content"))
        .and_then(Value::as_str)
}

/// Structural policy check for the bound tokenizer.json: byte-level BPE,
/// normalization `none`, no truncation/padding, no post-processor special
/// token insertion, `add_prefix_space=false`, `use_regex=false`, vocab
/// 100278, and all vocabulary spellings byte-level decodable.
fn validate_tokenizer_json_policy(root: &Value) -> Result<()> {
    let what = "tokenizer.json";
    ensure!(
        root.is_object(),
        "{}: root must be a JSON object",
        REFUSAL_TOKENIZER_POLICY_REFUSED
    );
    let version = root
        .get("version")
        .and_then(Value::as_str)
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what} missing version")))?;
    if version != "1.0" {
        return Err(refuse(
            REFUSAL_TOKENIZER_POLICY_REFUSED,
            format!("{what}.version {version:?} != \"1.0\""),
        ));
    }
    match root.get("normalizer") {
        None | Some(Value::Null) => {}
        Some(other) => {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("{what}.normalizer must be null (normalization none), got {other}"),
            ))
        }
    }
    match root.get("truncation") {
        None | Some(Value::Null) => {}
        Some(other) => {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("{what}.truncation must be null, got {other}"),
            ))
        }
    }
    match root.get("padding") {
        None | Some(Value::Null) => {}
        Some(other) => {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("{what}.padding must be null, got {other}"),
            ))
        }
    }

    // Post-processor must add no special tokens (add_special_tokens=false).
    let pp = root
        .get("post_processor")
        .and_then(Value::as_object)
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what} missing post_processor")))?;
    if pp.get("type").and_then(Value::as_str) != Some("TemplateProcessing") {
        return Err(refuse(
            REFUSAL_TOKENIZER_POLICY_REFUSED,
            format!("{what}.post_processor must be TemplateProcessing, got {}", pp.get("type").unwrap_or(&Value::Null)),
        ));
    }
    let specials = pp
        .get("special_tokens")
        .and_then(Value::as_object)
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what}.post_processor missing special_tokens")))?;
    if !specials.is_empty() {
        return Err(refuse(
            REFUSAL_TOKENIZER_POLICY_REFUSED,
            format!("{what}.post_processor.special_tokens must be empty (no special insertion), got {specials:?}"),
        ));
    }
    for key in ["single", "pair"] {
        if let Some(arr) = pp.get(key) {
            let items = arr
                .as_array()
                .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what}.post_processor.{key} must be an array")))?;
            for item in items {
                let obj = item.as_object().ok_or_else(|| {
                    refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what}.post_processor.{key} entry must be an object"))
                })?;
                if obj.len() != 1 || !obj.contains_key("Sequence") {
                    return Err(refuse(
                        REFUSAL_TOKENIZER_POLICY_REFUSED,
                        format!("{what}.post_processor.{key} inserts non-Sequence template entry {item}"),
                    ));
                }
            }
        }
    }

    // Pre-tokenizer: Split(Regex)+ByteLevel, add_prefix_space=false,
    // use_regex=false (byte-level tiling, no implicit prefix space).
    let pre = root
        .get("pre_tokenizer")
        .and_then(Value::as_object)
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what} missing pre_tokenizer")))?;
    if pre.get("type").and_then(Value::as_str) != Some("Sequence") {
        return Err(refuse(
            REFUSAL_TOKENIZER_POLICY_REFUSED,
            format!("{what}.pre_tokenizer must be Sequence"),
        ));
    }
    let parts = pre
        .get("pretokenizers")
        .and_then(Value::as_array)
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what}.pre_tokenizer missing pretokenizers")))?;
    if parts.len() != 2 {
        return Err(refuse(
            REFUSAL_TOKENIZER_POLICY_REFUSED,
            format!("{what}.pre_tokenizer must be Split+ByteLevel, got {} parts", parts.len()),
        ));
    }
    let split = parts[0]
        .as_object()
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what}.pre_tokenizer[0] must be object")))?;
    if split.get("type").and_then(Value::as_str) != Some("Split") {
        return Err(refuse(
            REFUSAL_TOKENIZER_POLICY_REFUSED,
            format!("{what}.pre_tokenizer[0] must be Split"),
        ));
    }
    let pat = split
        .get("pattern")
        .and_then(Value::as_object)
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what}.pre_tokenizer[0].pattern missing")))?;
    if pat.get("Regex").and_then(Value::as_str).map_or(true, str::is_empty) {
        return Err(refuse(
            REFUSAL_TOKENIZER_POLICY_REFUSED,
            format!("{what}.pre_tokenizer[0].pattern must be a non-empty Regex"),
        ));
    }
    if split.get("behavior").and_then(Value::as_str) != Some("Removed")
        || split.get("invert").and_then(Value::as_bool) != Some(true)
    {
        return Err(refuse(
            REFUSAL_TOKENIZER_POLICY_REFUSED,
            format!("{what}.pre_tokenizer[0] Split must be behavior=Removed invert=true"),
        ));
    }
    let bl = parts[1]
        .as_object()
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what}.pre_tokenizer[1] must be object")))?;
    if bl.get("type").and_then(Value::as_str) != Some("ByteLevel") {
        return Err(refuse(
            REFUSAL_TOKENIZER_POLICY_REFUSED,
            format!("{what}.pre_tokenizer[1] must be ByteLevel"),
        ));
    }
    if bl.get("add_prefix_space").and_then(Value::as_bool) != Some(false) {
        return Err(refuse(
            REFUSAL_TOKENIZER_POLICY_REFUSED,
            format!("{what}.pre_tokenizer[1].add_prefix_space must be false"),
        ));
    }
    if bl.get("use_regex").and_then(Value::as_bool) != Some(false) {
        return Err(refuse(
            REFUSAL_TOKENIZER_POLICY_REFUSED,
            format!("{what}.pre_tokenizer[1].use_regex must be false"),
        ));
    }

    // Decoder must be byte-level.
    let dec = root
        .get("decoder")
        .and_then(Value::as_object)
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what} missing decoder")))?;
    if dec.get("type").and_then(Value::as_str) != Some("ByteLevel") {
        return Err(refuse(
            REFUSAL_TOKENIZER_POLICY_REFUSED,
            format!("{what}.decoder must be ByteLevel"),
        ));
    }

    // BPE model policy and exact vocabulary shape.
    let model = root
        .get("model")
        .and_then(Value::as_object)
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what} missing model")))?;
    if model.get("type").and_then(Value::as_str) != Some("BPE") {
        return Err(refuse(
            REFUSAL_TOKENIZER_POLICY_REFUSED,
            format!("{what}.model.type must be BPE"),
        ));
    }
    match model.get("dropout") {
        None | Some(Value::Null) => {}
        Some(_) => {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("{what}.model.dropout must be null"),
            ))
        }
    }
    match model.get("unk_token") {
        None | Some(Value::Null) => {}
        Some(other) => {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("{what}.model.unk_token must be null, got {other}"),
            ))
        }
    }
    for key in ["fuse_unk", "byte_fallback", "ignore_merges"] {
        if let Some(v) = model.get(key) {
            if v.as_bool() != Some(false) {
                return Err(refuse(
                    REFUSAL_TOKENIZER_POLICY_REFUSED,
                    format!("{what}.model.{key} must be false, got {v}"),
                ));
            }
        }
    }
    for key in ["continuing_subword_prefix", "end_of_word_suffix"] {
        if let Some(v) = model.get(key) {
            if v.as_str() != Some("") {
                return Err(refuse(
                    REFUSAL_TOKENIZER_POLICY_REFUSED,
                    format!("{what}.model.{key} must be empty, got {v}"),
                ));
            }
        }
    }
    let vocab = model
        .get("vocab")
        .and_then(Value::as_object)
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what}.model.vocab missing")))?;
    if vocab.len() != VOCAB_SIZE as usize {
        return Err(refuse(
            REFUSAL_TOKENIZER_POLICY_REFUSED,
            format!("{what}.model.vocab has {} entries, want {VOCAB_SIZE}", vocab.len()),
        ));
    }
    let dec_map = byte_level_decoder();
    let mut seen = vec![false; VOCAB_SIZE as usize];
    for (spelling, id_v) in vocab {
        let id = id_v.as_u64().ok_or_else(|| {
            refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what}.model.vocab[{spelling:?}] id must be unsigned int"))
        })?;
        if id >= u64::from(VOCAB_SIZE) {
            return Err(refuse(
                REFUSAL_INVALID_TOKEN_ID,
                format!("{what}.model.vocab[{spelling:?}] id {id} >= vocab_size {VOCAB_SIZE}"),
            ));
        }
        if seen[id as usize] {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("{what}.model.vocab id {id} is duplicated"),
            ));
        }
        seen[id as usize] = true;
        if spelling.is_empty() {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("{what}.model.vocab id {id} has empty spelling"),
            ));
        }
        if !spelling.chars().all(|c| dec_map.contains_key(&c)) {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("{what}.model.vocab id {id} spelling {spelling:?} is not byte-level decodable"),
            ));
        }
    }
    if let Some(merges) = model.get("merges") {
        let arr = merges
            .as_array()
            .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what}.model.merges must be an array")))?;
        if arr.is_empty() {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("{what}.model.merges must not be empty"),
            ));
        }
    } else {
        return Err(refuse(
            REFUSAL_TOKENIZER_POLICY_REFUSED,
            format!("{what}.model.merges missing"),
        ));
    }

    // Added tokens must stay inside the content vocabulary; SEP/TERM are
    // virtual-only policy symbols and never appear as tokenizer tokens.
    if let Some(added) = root.get("added_tokens") {
        let arr = added
            .as_array()
            .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what}.added_tokens must be an array")))?;
        for a in arr {
            let obj = a
                .as_object()
                .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what}.added_tokens entry must be object")))?;
            let id = obj
                .get("id")
                .and_then(Value::as_u64)
                .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what}.added_tokens entry missing id")))?;
            if id >= u64::from(VOCAB_SIZE) {
                return Err(refuse(
                    REFUSAL_INVALID_TOKEN_ID,
                    format!("{what}.added_tokens id {id} >= vocab_size {VOCAB_SIZE} (SEP/TERM virtual only)"),
                ));
            }
            let content = obj
                .get("content")
                .and_then(Value::as_str)
                .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what}.added_tokens id {id} missing content")))?;
            if content.is_empty() {
                return Err(refuse(
                    REFUSAL_TOKENIZER_POLICY_REFUSED,
                    format!("{what}.added_tokens id {id} has empty content"),
                ));
            }
        }
    }
    Ok(())
}

/// Structural policy check for `tokenizer_config.json`: no prefix space, no
/// BOS insertion, and EOS/PAD declarations (content token IDs are checked
/// against the loaded tokenizer).
fn validate_tokenizer_config_policy(cfg: &Value) -> Result<()> {
    let what = "tokenizer_config.json";
    ensure!(
        cfg.is_object(),
        "{}: root must be a JSON object",
        REFUSAL_TOKENIZER_POLICY_REFUSED
    );
    require_bool(cfg, "add_prefix_space", false, what)?;
    if let Some(v) = cfg.get("clean_up_tokenization_spaces") {
        if v.as_bool() != Some(false) {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("{what}.clean_up_tokenization_spaces must be false, got {v}"),
            ));
        }
    }
    match cfg.get("bos_token") {
        None | Some(Value::Null) => {}
        Some(other) => {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("{what}.bos_token must be null (no BOS insertion), got {other}"),
            ))
        }
    }
    for key in ["eos_token", "pad_token"] {
        let v = cfg
            .get(key)
            .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("{what} missing {key}")))?;
        if token_content_string(v).is_none() {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("{what}.{key} must name a token, got {v}"),
            ));
        }
    }
    if let Some(v) = cfg.get("tokenizer_class") {
        if !v.is_string() {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("{what}.tokenizer_class must be a string, got {v}"),
            ));
        }
    }
    Ok(())
}

/// Validate the tokenizer/config/implementation/policy fields of an accepted
/// Tier-1 manifest against the built-in identity. Absent optional fields
/// (A3 declares model identity only; A10 declares vocab/implementation/
/// version) are allowed; present fields must match exactly.
pub fn validate_manifest_tokenizer_binding(
    identity: &TokenizerIdentity,
    manifest: &Value,
) -> Result<()> {
    let tok = manifest
        .get("tokenizer")
        .and_then(Value::as_object)
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, "manifest missing tokenizer object"))?;
    let m_sha = tok
        .get("sha256")
        .and_then(Value::as_str)
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_HASH_MISMATCH, "manifest tokenizer.sha256 missing"))?;
    if m_sha != identity.tokenizer_sha256 {
        return Err(refuse(
            REFUSAL_TOKENIZER_HASH_MISMATCH,
            format!(
                "manifest tokenizer.sha256 {m_sha} != local tokenizer.json {}",
                identity.tokenizer_sha256
            ),
        ));
    }
    if let Some(v) = tok.get("vocab_size") {
        let n = v
            .as_u64()
            .ok_or_else(|| refuse(REFUSAL_TOKENIZER_HASH_MISMATCH, "manifest tokenizer.vocab_size not u64"))?;
        if n != u64::from(VOCAB_SIZE) || n != u64::from(identity.vocab_size) {
            return Err(refuse(
                REFUSAL_TOKENIZER_HASH_MISMATCH,
                format!("manifest tokenizer.vocab_size {n} != {VOCAB_SIZE}"),
            ));
        }
    }
    if let Some(v) = manifest.get("vocab_size") {
        let n = v
            .as_u64()
            .ok_or_else(|| refuse(REFUSAL_TOKENIZER_HASH_MISMATCH, "manifest vocab_size not u64"))?;
        if n != u64::from(VOCAB_SIZE) {
            return Err(refuse(
                REFUSAL_TOKENIZER_HASH_MISMATCH,
                format!("manifest vocab_size {n} != {VOCAB_SIZE}"),
            ));
        }
    }
    if let Some(v) = tok.get("vocab_sha256").and_then(Value::as_str) {
        if v != identity.vocab_sha256 {
            return Err(refuse(
                REFUSAL_TOKENIZER_HASH_MISMATCH,
                format!("manifest tokenizer.vocab_sha256 {v} != local {}", identity.vocab_sha256),
            ));
        }
    }
    let mut config_checked = false;
    for key in ["config_sha256", "tokenizer_config_sha256"] {
        if let Some(v) = tok.get(key).and_then(Value::as_str) {
            config_checked = true;
            if v != identity.config_sha256 {
                return Err(refuse(
                    REFUSAL_TOKENIZER_HASH_MISMATCH,
                    format!("manifest tokenizer.{key} {v} != local config {}", identity.config_sha256),
                ));
            }
        }
    }
    if let Some(cfg) = tok.get("config").and_then(Value::as_object) {
        if let Some(v) = cfg.get("sha256").and_then(Value::as_str) {
            config_checked = true;
            if v != identity.config_sha256 {
                return Err(refuse(
                    REFUSAL_TOKENIZER_HASH_MISMATCH,
                    format!("manifest tokenizer.config.sha256 {v} != local config {}", identity.config_sha256),
                ));
            }
        }
    }
    if let Some(cfg) = manifest.get("tokenizer_config").and_then(Value::as_object) {
        if let Some(v) = cfg.get("sha256").and_then(Value::as_str) {
            config_checked = true;
            if v != identity.config_sha256 {
                return Err(refuse(
                    REFUSAL_TOKENIZER_HASH_MISMATCH,
                    format!("manifest tokenizer_config.sha256 {v} != local config {}", identity.config_sha256),
                ));
            }
        }
    }
    let _ = config_checked; // accepted A3 manifests omit an explicit config hash; cached exact sha is still recorded in identity/evidence.
    if let Some(v) = tok.get("implementation") {
        let s = v
            .as_str()
            .ok_or_else(|| refuse(REFUSAL_TOKENIZER_IMPL_MISMATCH, "manifest tokenizer.implementation not a string"))?;
        if s != IMPLEMENTATION_NAME {
            return Err(refuse(
                REFUSAL_TOKENIZER_IMPL_MISMATCH,
                format!("manifest tokenizer.implementation {s:?} != {IMPLEMENTATION_NAME:?}"),
            ));
        }
    }
    if let Some(v) = tok.get("implementation_version") {
        let s = v
            .as_str()
            .ok_or_else(|| refuse(REFUSAL_TOKENIZER_IMPL_MISMATCH, "manifest tokenizer.implementation_version not a string"))?;
        if s != IMPLEMENTATION_VERSION {
            return Err(refuse(
                REFUSAL_TOKENIZER_IMPL_MISMATCH,
                format!("manifest tokenizer.implementation_version {s:?} != {IMPLEMENTATION_VERSION:?}"),
            ));
        }
    }
    validate_manifest_special_token_policy(manifest)?;
    validate_manifest_framing_policy(manifest)?;
    Ok(())
}

pub fn validate_manifest_special_token_policy(manifest: &Value) -> Result<()> {
    let p = manifest
        .get("special_token_policy")
        .and_then(Value::as_object)
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, "manifest missing special_token_policy"))?;
    let what = "manifest.special_token_policy";
    require_bool(&Value::Object(p.clone()), "add_special_tokens", false, what)?;
    require_bool(&Value::Object(p.clone()), "stored_in_stream", false, what)?;
    require_str(&Value::Object(p.clone()), "normalization", "none", what)?;
    require_u64(&Value::Object(p.clone()), "boundary_id", u64::from(BOUNDARY_ID), what)?;
    require_u64(&Value::Object(p.clone()), "guard_id", u64::from(GUARD_ID), what)?;
    require_u64(&Value::Object(p.clone()), "eos_id", u64::from(EOS_ID), what)?;
    require_u64(&Value::Object(p.clone()), "pad_id", u64::from(PAD_ID), what)?;
    if let Some(v) = p.get("byte_fallback") {
        if !v.is_string() {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("{what}.byte_fallback must be a string, got {v}"),
            ));
        }
    }
    Ok(())
}

pub fn validate_manifest_framing_policy(manifest: &Value) -> Result<()> {
    let p = manifest
        .get("framing_policy")
        .and_then(Value::as_object)
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, "manifest missing framing_policy"))?;
    let name = p
        .get("name")
        .and_then(Value::as_str)
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, "manifest framing_policy.name missing"))?;
    if name != A3_POLICY && name != A10_POLICY {
        return Err(refuse(
            REFUSAL_TOKENIZER_POLICY_REFUSED,
            format!("manifest framing_policy.name {name:?} is not an accepted policy"),
        ));
    }
    require_bool(&Value::Object(p.clone()), "last_partial_tail", true, "manifest.framing_policy")?;
    if let Some(v) = p.get("separator_byte") {
        if v.as_u64() != Some(u64::from(SEPARATOR_BYTE)) {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("manifest framing_policy.separator_byte must be {SEPARATOR_BYTE}, got {v}"),
            ));
        }
    }
    if let Some(v) = p.get("m15_is_authority") {
        if v.as_bool() != Some(true) {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("manifest framing_policy.m15_is_authority must be true, got {v}"),
            ));
        }
    }
    Ok(())
}

// ------------------------------------------------------------- tokenization

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct TokenByteSpan {
    pub start: u64,
    pub end: u64,
}

#[derive(Clone, Debug)]
pub struct TokenizedDocument {
    pub ids: Vec<u32>,
    pub byte_spans: Vec<TokenByteSpan>,
}

impl TokenizedDocument {
    pub fn to_json(&self) -> Value {
        let spans: Vec<u64> = self
            .byte_spans
            .iter()
            .flat_map(|s| [s.start, s.end])
            .collect();
        json!({
            "ids": self.ids,
            "byte_spans": spans,
            "token_count": self.ids.len(),
        })
    }
}

pub struct BuiltinTokenizer {
    tokenizer: Tokenizer,
    identity: TokenizerIdentity,
    /// Flattened id -> exact ByteLevel-decoded token bytes table.
    token_byte_offsets: Vec<u32>,
    token_bytes: Vec<u8>,
}

impl BuiltinTokenizer {
    /// Load and policy-check the bound tokenizer.json + tokenizer_config.json,
    /// build the exact byte table for all `0..=100277` content IDs, and
    /// compute the Q10 implementation/config/vocab identity. Fail-closed;
    /// local same-machine regular files only.
    pub fn open(tokenizer_json: &Path, tokenizer_config: &Path) -> Result<Self> {
        let tok_path = local_regular_file(
            tokenizer_json,
            "tokenizer.json",
            REFUSAL_TOKENIZER_HASH_MISMATCH,
        )?;
        let cfg_path = local_regular_file(
            tokenizer_config,
            "tokenizer_config.json",
            REFUSAL_TOKENIZER_HASH_MISMATCH,
        )?;
        let tok_bytes = std::fs::read(&tok_path).map_err(|e| {
            refuse(
                REFUSAL_TOKENIZER_HASH_MISMATCH,
                format!("tokenizer.json {}: {e}", tok_path.display()),
            )
        })?;
        let cfg_bytes = std::fs::read(&cfg_path).map_err(|e| {
            refuse(
                REFUSAL_TOKENIZER_HASH_MISMATCH,
                format!("tokenizer_config.json {}: {e}", cfg_path.display()),
            )
        })?;
        let tokenizer_sha256 = sha256_hex(&tok_bytes);
        let config_sha256 = sha256_hex(&cfg_bytes);
        let tok_json: Value = serde_json::from_slice(&tok_bytes).map_err(|e| {
            refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("tokenizer.json is not valid JSON: {e}"),
            )
        })?;
        let cfg_json: Value = serde_json::from_slice(&cfg_bytes).map_err(|e| {
            refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("tokenizer_config.json is not valid JSON: {e}"),
            )
        })?;
        validate_tokenizer_json_policy(&tok_json)?;
        validate_tokenizer_config_policy(&cfg_json)?;

        let tokenizer = Tokenizer::from_file(&tok_path).map_err(|e| {
            refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("tokenizers failed to load {}: {e}", tok_path.display()),
            )
        })?;

        // Exact vocabulary shape and content-ID bijection.
        let vocab = tokenizer.get_vocab(true);
        if vocab.len() != VOCAB_SIZE as usize {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("tokenizer vocab has {} entries, want {VOCAB_SIZE}", vocab.len()),
            ));
        }
        let mut seen = vec![false; VOCAB_SIZE as usize];
        for (spelling, &id) in &vocab {
            if id >= VOCAB_SIZE {
                return Err(refuse(
                    REFUSAL_INVALID_TOKEN_ID,
                    format!("tokenizer vocab[{spelling:?}] id {id} >= vocab_size {VOCAB_SIZE}"),
                ));
            }
            if seen[id as usize] {
                return Err(refuse(
                    REFUSAL_TOKENIZER_POLICY_REFUSED,
                    format!("tokenizer vocab id {id} duplicated"),
                ));
            }
            seen[id as usize] = true;
        }
        if !seen.iter().all(|&s| s) {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("tokenizer vocab does not cover all content IDs 0..={CONTENT_MAX_ID}"),
            ));
        }

        // ByteLevel alphabet must match the canonical GPT-2 byte table.
        let alphabet = ByteLevel::alphabet();
        let dec_map = byte_level_decoder();
        if alphabet.len() != 256 || dec_map.len() != 256 {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!(
                    "ByteLevel alphabet size {} != 256 or decoder {}",
                    alphabet.len(),
                    dec_map.len()
                ),
            ));
        }
        if !alphabet.iter().all(|c| dec_map.contains_key(c)) {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                "ByteLevel alphabet disagrees with canonical byte decoder",
            ));
        }

        // id -> exact token bytes; every content token must be non-empty and
        // byte-level decodable so byte spans are exact for arbitrary UTF-8.
        let mut token_byte_offsets: Vec<u32> = Vec::with_capacity(VOCAB_SIZE as usize + 1);
        let mut token_bytes: Vec<u8> = Vec::new();
        token_byte_offsets.push(0);
        for id in 0..VOCAB_SIZE {
            let spelling = tokenizer
                .id_to_token(id)
                .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, format!("tokenizer missing id {id}")))?;
            let start = token_bytes.len();
            for c in spelling.chars() {
                let b = dec_map.get(&c).ok_or_else(|| {
                    refuse(
                        REFUSAL_TOKENIZER_POLICY_REFUSED,
                        format!("token id {id} spelling {spelling:?} has non-byte-level char {c:?}"),
                    )
                })?;
                token_bytes.push(*b);
            }
            if token_bytes.len() == start {
                return Err(refuse(
                    REFUSAL_TOKENIZER_POLICY_REFUSED,
                    format!("token id {id} has zero byte length"),
                ));
            }
            let end = u32::try_from(token_bytes.len())
                .map_err(|_| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, "token byte table exceeds u32"))?;
            token_byte_offsets.push(end);
        }

        // Config token declarations must resolve to the accepted content IDs;
        // EOS/PAD are ordinary content tokens, never inserted or stripped.
        let eos_str = token_content_string(cfg_json.get("eos_token").unwrap_or(&Value::Null))
            .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, "tokenizer_config eos_token missing"))?;
        if tokenizer.token_to_id(eos_str) != Some(EOS_ID) {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("tokenizer_config eos_token {eos_str:?} does not resolve to EOS {EOS_ID}"),
            ));
        }
        let pad_str = token_content_string(cfg_json.get("pad_token").unwrap_or(&Value::Null))
            .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, "tokenizer_config pad_token missing"))?;
        if tokenizer.token_to_id(pad_str) != Some(PAD_ID) {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("tokenizer_config pad_token {pad_str:?} does not resolve to PAD {PAD_ID}"),
            ));
        }

        let vocab_sha256 = vocabulary_sha256(&vocab);
        let model_type = tok_json
            .get("model")
            .and_then(|m| m.get("type"))
            .and_then(Value::as_str)
            .unwrap_or("unknown")
            .to_string();

        let source_file_sha256 = sha256_hex(SOURCE_TEXT.as_bytes());
        let exe_path = std::env::current_exe()
            .map_err(|e| refuse(REFUSAL_TOKENIZER_IMPL_MISMATCH, format!("current_exe: {e}")))?;
        let (exe_bytes, exe_sha) = sha256_file(&exe_path, "compiled artifact")
            .map_err(|e| refuse(REFUSAL_TOKENIZER_IMPL_MISMATCH, format!("compiled artifact: {e}")))?;
        let mut identity = TokenizerIdentity {
            tokenizer_json_path: tok_path.to_string_lossy().into_owned(),
            tokenizer_sha256,
            tokenizer_bytes: tok_bytes.len() as u64,
            tokenizer_config_path: cfg_path.to_string_lossy().into_owned(),
            config_sha256,
            config_bytes: cfg_bytes.len() as u64,
            vocab_size: VOCAB_SIZE,
            vocab_sha256,
            model_type,
            implementation: IMPLEMENTATION_NAME.to_string(),
            implementation_version: IMPLEMENTATION_VERSION.to_string(),
            implementation_features: IMPLEMENTATION_FEATURES.to_string(),
            implementation_kind: "pinned_official_crate".to_string(),
            source_file_sha256,
            source_git_commit: source_git_commit(),
            compiled_artifact_path: exe_path.to_string_lossy().into_owned(),
            compiled_artifact_sha256: exe_sha,
            compiled_artifact_bytes: exe_bytes,
            implementation_sha256: String::new(),
            special_token_policy: SpecialTokenPolicy::accepted(),
            };
        identity.implementation_sha256 = implementation_sha256(&identity);
        Ok(Self {
            tokenizer,
            identity,
            token_byte_offsets,
            token_bytes,
        })
    }

    pub fn identity(&self) -> &TokenizerIdentity {
        &self.identity
    }

    pub fn token_bytes(&self, id: u32) -> Result<&[u8]> {
        if id >= VOCAB_SIZE {
            return Err(refuse(
                REFUSAL_INVALID_TOKEN_ID,
                format!("token id {id} outside content range 0..={CONTENT_MAX_ID}"),
            ));
        }
        let start = self.token_byte_offsets[id as usize] as usize;
        let end = self.token_byte_offsets[id as usize + 1] as usize;
        Ok(&self.token_bytes[start..end])
    }

    /// Tokenize one document's content bytes with the pinned built-in
    /// tokenizer and derive exact byte spans from the ByteLevel vocabulary.
    /// `add_special_tokens=false`; normalization `none`; every token byte
    /// string must tile the document bytes exactly (byte-roundtrip proof).
    pub fn tokenize_bytes(&self, doc_bytes: &[u8]) -> Result<TokenizedDocument> {
        self.tokenize_bytes_with(&self.tokenizer, doc_bytes)
    }

    /// One independent S1 parallel lane: the pinned crate `Tokenizer` is cloned
    /// (its internal BPE cache starts fresh and stays bounded per lane) while
    /// the immutable identity and byte tables are shared by reference.  The
    /// tokenization code path is `tokenize_bytes_with`, the same one the
    /// sequential front-end uses, so lane and parent produce identical IDs.
    pub fn lane(&self) -> BuiltinTokenizerLane<'_> {
        BuiltinTokenizerLane {
            tokenizer: self.tokenizer.clone(),
            parent: self,
        }
    }

    fn tokenize_bytes_with(
        &self,
        tokenizer: &Tokenizer,
        doc_bytes: &[u8],
    ) -> Result<TokenizedDocument> {
        // The accepted reference tokenizer API takes UTF-8 text; invalid
        // UTF-8 bytes fail closed rather than being silently normalized.
        let text = std::str::from_utf8(doc_bytes).map_err(|e| {
            refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!(
                    "document bytes are not valid UTF-8 (byte {}): {e}; byte-level policy requires exact UTF-8 tiling",
                    e.valid_up_to()
                ),
            )
        })?;
        let encoding = tokenizer.encode(text, false).map_err(|e| {
            refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("tokenizers encode failed: {e}"),
            )
        })?;
        let ids = encoding.get_ids();
        let mut out_ids = Vec::with_capacity(ids.len());
        let mut spans = Vec::with_capacity(ids.len());
        let mut pos = 0u64;
        let total = doc_bytes.len() as u64;
        for (i, &id) in ids.iter().enumerate() {
            if id >= VOCAB_SIZE {
                return Err(refuse(
                    REFUSAL_INVALID_TOKEN_ID,
                    format!(
                        "token index {i} emitted id {id} outside content range 0..={CONTENT_MAX_ID} (SEP/TERM are virtual only)"
                    ),
                ));
            }
            let tb = self.token_bytes(id)?;
            let end = pos
                .checked_add(tb.len() as u64)
                .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, "token span overflow"))?;
            if end > total {
                return Err(refuse(
                    REFUSAL_TOKENIZER_POLICY_REFUSED,
                    format!(
                        "token {i} (id {id}, {} bytes) overruns document length {total} at byte {pos}",
                        tb.len()
                    ),
                ));
            }
            if &doc_bytes[pos as usize..end as usize] != tb {
                return Err(refuse(
                    REFUSAL_TOKENIZER_POLICY_REFUSED,
                    format!(
                        "token {i} (id {id}) byte spelling does not match document bytes at [{pos},{end})"
                    ),
                ));
            }
            out_ids.push(id);
            spans.push(TokenByteSpan { start: pos, end });
            pos = end;
        }
        if pos != total {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!(
                    "token byte strings cover {pos} bytes of a {total}-byte document (gap/overlap/tiling mismatch)"
                ),
            ));
        }
        Ok(TokenizedDocument {
            ids: out_ids,
            byte_spans: spans,
        })
    }
}

/// One independent S1 parallel tokenization lane: an owned clone of the pinned
/// crate `Tokenizer` (fresh bounded BPE cache) over the shared immutable
/// identity and byte tables of the opened `BuiltinTokenizer`.
pub struct BuiltinTokenizerLane<'a> {
    tokenizer: Tokenizer,
    parent: &'a BuiltinTokenizer,
}

impl BuiltinTokenizerLane<'_> {
    /// Tokenize one document exactly like `BuiltinTokenizer::tokenize_bytes`.
    pub fn tokenize_bytes(&self, doc_bytes: &[u8]) -> Result<TokenizedDocument> {
        self.parent.tokenize_bytes_with(&self.tokenizer, doc_bytes)
    }
}

/// Content token IDs are `0..=100277`; SEP/TERM (100278/100279) and any ID
/// `>=100278` are refused by name.
pub fn validate_content_token_ids(ids: &[u32]) -> Result<()> {
    for (i, &id) in ids.iter().enumerate() {
        if id > CONTENT_MAX_ID {
            return Err(refuse(
                REFUSAL_INVALID_TOKEN_ID,
                format!(
                    "token index {i} has id {id} outside content range 0..={CONTENT_MAX_ID} (SEP={SEP_ID}, TERM={TERM_ID} virtual only)"
                ),
            ));
        }
    }
    Ok(())
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct GlobalSequenceStats {
    pub doc_count: u64,
    pub token_count: u64,
    pub separator_count: u64,
    pub global_terminator_count: u64,
    pub n_symbols: u64,
    pub sequence_sha256: String,
}

impl GlobalSequenceStats {
    pub fn to_json(&self) -> Value {
        json!({
            "doc_count": self.doc_count,
            "token_count": self.token_count,
            "separator_count": self.separator_count,
            "global_terminator_count": self.global_terminator_count,
            "n_symbols": self.n_symbols,
            "sequence_sha256": self.sequence_sha256,
        })
    }
}

/// Global virtual token-space sequence builder: every content document
/// contributes its content token IDs followed by one virtual `SEP=100278`
/// (including empty documents), and the complete corpus ends with exactly one
/// global virtual `TERM=100279`. `sequence_sha256` is the SHA-256 of the
/// little-endian `u32` virtual symbol stream in this order.
pub struct GlobalSequenceBuilder {
    hasher: Sha256,
    doc_count: u64,
    token_count: u64,
    separator_count: u64,
    n_symbols: u64,
}

impl GlobalSequenceBuilder {
    pub fn new() -> Self {
        Self {
            hasher: Sha256::new(),
            doc_count: 0,
            token_count: 0,
            separator_count: 0,
            n_symbols: 0,
        }
    }

    pub fn push_document(&mut self, ids: &[u32]) -> Result<()> {
        validate_content_token_ids(ids)?;
        for &id in ids {
            self.hasher.update(id.to_le_bytes());
        }
        self.hasher.update(SEP_ID.to_le_bytes());
        self.doc_count += 1;
        self.token_count += ids.len() as u64;
        self.separator_count += 1;
        self.n_symbols += ids.len() as u64 + 1;
        Ok(())
    }

    pub fn finish(mut self) -> GlobalSequenceStats {
        self.hasher.update(TERM_ID.to_le_bytes());
        self.n_symbols += 1;
        let sequence_sha256 = hex(&self.hasher.finalize());
        GlobalSequenceStats {
            doc_count: self.doc_count,
            token_count: self.token_count,
            separator_count: self.separator_count,
            global_terminator_count: 1,
            n_symbols: self.n_symbols,
            sequence_sha256,
        }
    }
}

impl Default for GlobalSequenceBuilder {
    fn default() -> Self {
        Self::new()
    }
}

// ------------------------------------------------------------- direct docs map

/// Direct (sidecar-free) document map parsed from an XSEP v1 `seps.bin` plus
/// optional XPM1 `meta.bin` under the declared A3/A10 framing policy. Doc
/// intervals come only from the declared map; framing bytes are validated at
/// every non-last content end and never inferred from content bytes.
#[derive(Debug)]
pub struct DirectDocsMap {
    pub seps_path: String,
    pub seps_bytes: u64,
    pub seps_sha256: String,
    pub meta_path: Option<String>,
    pub meta_bytes: Option<u64>,
    pub meta_sha256: Option<String>,
    pub policy: String,
    /// Full declared map document count (XSEP/XPM1 header).
    pub map_doc_count: u64,
    /// Full declared map corpus extent (XSEP/XPM1 header bytes).
    pub map_corpus_bytes: u64,
    /// Indexed prefix document count (`start < text_len` for a limited open).
    pub doc_count: u64,
    /// Indexed prefix byte extent: `--limit-bytes N`, or the exact raw length.
    pub text_len: u64,
    pub content_start: Vec<u64>,
    pub content_end: Vec<u64>,
    pub separator_count: u64,
    pub last_partial_tail: bool,
}

fn xsep_u32(b: &[u8], o: usize) -> u32 {
    u32::from_le_bytes(b[o..o + 4].try_into().unwrap())
}
fn xsep_u64(b: &[u8], o: usize) -> u64 {
    u64::from_le_bytes(b[o..o + 8].try_into().unwrap())
}

impl DirectDocsMap {
    /// Open a `--docs-map DIR` (must contain `seps.bin`; optional `meta.bin`
    /// selects the A10 XPM1 policy, its absence selects the A3 policy). This
    /// exact open requires the map's declared corpus extent to equal the raw
    /// file length.
    pub fn open(raw_path: &Path, docs_map_dir: &Path) -> Result<Self> {
        Self::open_limited(raw_path, docs_map_dir, None)
    }

    /// Open with an explicit indexed raw prefix extent `limit`. `None` keeps
    /// the legacy exact-open contract (`map_corpus_bytes == raw_len`). With
    /// `Some(N)` the map may cover the prefix (`map_corpus_bytes >= N`) and
    /// the raw file may be larger (`raw_len >= N`); only documents whose start
    /// is below `N` are parsed and validated, and no raw byte at or past `N`
    /// is read. `last_partial_tail` is true iff the last included document's
    /// declared full content end is at or beyond `N`.
    pub fn open_limited(
        raw_path: &Path,
        docs_map_dir: &Path,
        limit: Option<u64>,
    ) -> Result<Self> {
        let dir_meta = std::fs::metadata(docs_map_dir)
            .with_context(|| format!("docs-map: stat {}", docs_map_dir.display()))?;
        if !dir_meta.is_dir() {
            return Err(refuse(
                REFUSAL_DOCS_MAP_REQUIRED,
                format!("docs-map {} is not a directory", docs_map_dir.display()),
            ));
        }
        let seps = docs_map_dir.join("seps.bin");
        let meta = docs_map_dir.join("meta.bin");
        let meta_opt = if meta.exists() { Some(meta) } else { None };
        Self::open_paths_limited(raw_path, &seps, meta_opt.as_deref(), limit)
    }

    pub fn open_paths(raw_path: &Path, seps_path: &Path, meta_path: Option<&Path>) -> Result<Self> {
        Self::open_paths_limited(raw_path, seps_path, meta_path, None)
    }

    pub fn open_paths_limited(
        raw_path: &Path,
        seps_path: &Path,
        meta_path: Option<&Path>,
        limit: Option<u64>,
    ) -> Result<Self> {
        let raw_path = local_regular_file(raw_path, "raw corpus", REFUSAL_RAW_CORPUS_REQUIRED)?;
        let seps_path = local_regular_file(seps_path, "docs map seps.bin", REFUSAL_DOCS_MAP_REQUIRED)?;
        let raw_len = std::fs::metadata(&raw_path)
            .with_context(|| format!("raw corpus: stat {}", raw_path.display()))?
            .len();
        let seps_bytes_len = std::fs::metadata(&seps_path)
            .with_context(|| format!("docs-map: stat seps {}", seps_path.display()))?
            .len();
        let seps_file = File::open(&seps_path)
            .with_context(|| format!("docs-map: open seps {}", seps_path.display()))?;

        // ---- XSEP v1 header/shape --------------------------------------
        const XSEP_HEADER: usize = 48;
        let mut seps_header = [0u8; XSEP_HEADER];
        if seps_bytes_len < XSEP_HEADER as u64 {
            return Err(refuse(
                REFUSAL_DOCS_MAP_REQUIRED,
                format!("docs-map seps.bin {} is not an XSEP v1 file", seps_path.display()),
            ));
        }
        read_exact_at(&seps_file, &mut seps_header, 0, "docs map seps.bin header")?;
        if &seps_header[..4] != b"XSEP" {
            return Err(refuse(
                REFUSAL_DOCS_MAP_REQUIRED,
                format!("docs-map seps.bin {} is not an XSEP v1 file", seps_path.display()),
            ));
        }
        let version = xsep_u32(&seps_header, 4);
        let flags = xsep_u32(&seps_header, 8);
        let stride = u64::from(xsep_u32(&seps_header, 12));
        let doc_count = xsep_u64(&seps_header, 16);
        let corpus_bytes = xsep_u64(&seps_header, 24);
        let anchor_count = xsep_u64(&seps_header, 32);
        let base = xsep_u64(&seps_header, 40);
        ensure!(
            version == 1,
            "{}: unsupported XSEP version {version}",
            REFUSAL_DOCS_MAP_REQUIRED
        );
        ensure!(
            flags == 1,
            "{}: XSEP flags={flags} (accepted policy requires flags=1)",
            REFUSAL_DOCS_MAP_REQUIRED
        );
        ensure!(
            stride == 64,
            "{}: XSEP stride={stride} (accepted policy requires stride=64)",
            REFUSAL_DOCS_MAP_REQUIRED
        );
        ensure!(
            doc_count > 0,
            "{}: XSEP doc_count=0",
            REFUSAL_DOCS_MAP_REQUIRED
        );
        ensure!(
            anchor_count == doc_count.div_ceil(stride),
            "{}: XSEP anchor_count {anchor_count} != ceil({doc_count}/{stride})",
            REFUSAL_DOCS_MAP_REQUIRED
        );
        let need = (XSEP_HEADER as u64)
            .checked_add(4u64.checked_mul(doc_count).ok_or_else(|| anyhow!("XSEP size overflow"))?)
            .and_then(|x| x.checked_add(8u64.checked_mul(anchor_count)?))
            .ok_or_else(|| anyhow!("XSEP size overflow"))?;
        ensure!(
            seps_bytes_len == need,
            "{}: XSEP length {seps_bytes_len} != {need}",
            REFUSAL_DOCS_MAP_REQUIRED
        );
        let text_len = match limit {
            Some(n) => {
                ensure!(
                    n >= 1 && n <= (1u64 << 43) - 1,
                    "{}: --limit-bytes {n} outside 1..={}",
                    REFUSAL_LIMIT_BYTES_REFUSED,
                    (1u64 << 43) - 1
                );
                ensure!(
                    n <= raw_len,
                    "{}: --limit-bytes {n} exceeds raw corpus bytes {raw_len}",
                    REFUSAL_LIMIT_BYTES_REFUSED
                );
                ensure!(
                    corpus_bytes >= n,
                    "{}: docs-map corpus_bytes {corpus_bytes} < requested prefix {n}; a map covering the prefix is required",
                    REFUSAL_DOCS_MAP_COVERAGE_REFUSED
                );
                n
            }
            None => {
                ensure!(
                    corpus_bytes == raw_len,
                    "{}: docs-map corpus_bytes {corpus_bytes} != raw corpus bytes {raw_len}",
                    REFUSAL_DOCS_MAP_REQUIRED
                );
                raw_len
            }
        };
        ensure!(
            base == 0,
            "{}: XSEP base={base} (first document must start at offset 0)",
            REFUSAL_DOCS_MAP_REQUIRED
        );

        let n = usize::try_from(doc_count)
            .map_err(|_| refuse(REFUSAL_DOCS_MAP_REQUIRED, "doc_count does not fit usize"))?;
        let deltas_off = XSEP_HEADER as u64;
        let anchors_off = deltas_off
            .checked_add(
                4u64.checked_mul(doc_count)
                    .ok_or_else(|| anyhow!("XSEP size overflow"))?,
            )
            .ok_or_else(|| anyhow!("XSEP size overflow"))?;
        let mut starts: Vec<u64> = Vec::new();
        let mut next_start: Option<u64> = None;
        let mut cur = base;
        let mut prev: Option<u64> = None;
        for i in 0..n {
            let mut db = [0u8; 4];
            read_exact_at(
                &seps_file,
                &mut db,
                deltas_off + 4u64 * (i as u64),
                "docs map seps.bin delta",
            )?;
            let delta = u64::from(u32::from_le_bytes(db));
            if i > 0 {
                ensure!(
                    delta > 0,
                    "{}: XSEP doc {i} has zero delta",
                    REFUSAL_DOCS_MAP_REQUIRED
                );
            }
            cur = cur
                .checked_add(delta)
                .ok_or_else(|| refuse(REFUSAL_DOCS_MAP_REQUIRED, "XSEP start overflow"))?;
            let last_map = i + 1 == n;
            ensure!(
                cur < corpus_bytes || (last_map && cur == corpus_bytes),
                "{}: XSEP doc {i} start {cur} outside map corpus {corpus_bytes}",
                REFUSAL_DOCS_MAP_REQUIRED
            );
            if let Some(p) = prev {
                ensure!(
                    cur > p,
                    "{}: XSEP doc {i} start not strictly increasing",
                    REFUSAL_DOCS_MAP_REQUIRED
                );
            }
            prev = Some(cur);
            let include = limit.is_none() || cur < text_len;
            if include {
                if (i as u64) % stride == 0 {
                    let j = (i as u64) / stride;
                    let mut ab = [0u8; 8];
                    read_exact_at(
                        &seps_file,
                        &mut ab,
                        anchors_off + 8u64 * j,
                        "docs map seps.bin anchor",
                    )?;
                    let anchor = u64::from_le_bytes(ab);
                    ensure!(
                        anchor == cur,
                        "{}: XSEP anchor {j} says {anchor}, delta stream {cur}",
                        REFUSAL_DOCS_MAP_REQUIRED
                    );
                }
                starts.push(cur);
            } else {
                next_start = Some(cur);
                break;
            }
        }
        ensure!(
            !starts.is_empty(),
            "{}: docs map admits no document below prefix {text_len}",
            REFUSAL_DOCS_MAP_REQUIRED
        );
        let included = starts.len();
        let (hashed_seps_bytes, seps_sha256) =
            sha256_file(&seps_path, "docs map seps.bin")?;
        ensure!(
            hashed_seps_bytes == seps_bytes_len,
            "{}: seps.bin size changed while opening (stat {seps_bytes_len}, read {hashed_seps_bytes})",
            REFUSAL_DOCS_MAP_REQUIRED
        );

        let raw_file = File::open(&raw_path)
            .with_context(|| format!("raw corpus: open {}", raw_path.display()))?;
        let mut full_end: Vec<u64> = Vec::with_capacity(included);
        let meta_opt: Option<(String, u64, String)>;
        let policy: String;

        if let Some(meta_path_in) = meta_path {
            let meta_path_str =
                local_regular_file(meta_path_in, "docs map meta.bin", REFUSAL_DOCS_MAP_REQUIRED)?;
            let meta_bytes_len = std::fs::metadata(&meta_path_str)
                .with_context(|| format!("docs-map: stat meta {}", meta_path_str.display()))?
                .len();
            let meta_file = File::open(&meta_path_str)
                .with_context(|| format!("docs-map: open meta {}", meta_path_str.display()))?;
            const XPM1_HEADER: usize = 68;
            const XPM1_ROW: usize = 34;
            if meta_bytes_len < XPM1_HEADER as u64 {
                return Err(refuse(
                    REFUSAL_DOCS_MAP_REQUIRED,
                    format!("docs-map meta.bin {} is not an XPM1 v1 file", meta_path_str.display()),
                ));
            }
            let mut mh = [0u8; XPM1_HEADER];
            read_exact_at(&meta_file, &mut mh, 0, "docs map meta.bin header")?;
            if &mh[..4] != b"XPM1" {
                return Err(refuse(
                    REFUSAL_DOCS_MAP_REQUIRED,
                    format!("docs-map meta.bin {} is not an XPM1 v1 file", meta_path_str.display()),
                ));
            }
            let m_ver = xsep_u32(&mh, 4);
            let m_docs = xsep_u64(&mh, 8);
            let m_corpus = xsep_u64(&mh, 16);
            let m_shards = xsep_u64(&mh, 24);
            let m_names = xsep_u64(&mh, 32);
            let name_payload = xsep_u64(&mh, 40);
            let shard_payload = xsep_u64(&mh, 48);
            let row_bytes = xsep_u32(&mh, 56);
            let partial_tail = xsep_u64(&mh, 60) != 0;
            ensure!(
                m_ver == 1,
                "{}: unsupported XPM1 version {m_ver}",
                REFUSAL_DOCS_MAP_REQUIRED
            );
            ensure!(
                m_docs == doc_count,
                "{}: XPM1 doc_count {m_docs} != XSEP {doc_count}",
                REFUSAL_DOCS_MAP_REQUIRED
            );
            ensure!(
                m_corpus == corpus_bytes,
                "{}: XPM1 corpus_bytes {m_corpus} != XSEP map corpus {corpus_bytes}",
                REFUSAL_DOCS_MAP_REQUIRED
            );
            ensure!(
                row_bytes as usize == XPM1_ROW,
                "{}: XPM1 row_bytes {row_bytes} != {XPM1_ROW}",
                REFUSAL_DOCS_MAP_REQUIRED
            );
            if limit.is_none() {
                ensure!(
                    partial_tail,
                    "{}: XPM1 partial_tail must be true for the A10 exact policy",
                    REFUSAL_DOCS_MAP_REQUIRED
                );
            }
            let rows_off = (XPM1_HEADER as u64)
                .checked_add(name_payload)
                .and_then(|x| x.checked_add(6u64.checked_mul(m_names)?))
                .and_then(|x| x.checked_add(shard_payload))
                .and_then(|x| x.checked_add(6u64.checked_mul(m_shards)?))
                .ok_or_else(|| refuse(REFUSAL_DOCS_MAP_REQUIRED, "XPM1 offset overflow"))?;
            let expect_len = rows_off
                .checked_add(
                    (XPM1_ROW as u64)
                        .checked_mul(m_docs)
                        .ok_or_else(|| anyhow!("XPM1 size overflow"))?,
                )
                .ok_or_else(|| anyhow!("XPM1 size overflow"))?;
            ensure!(
                meta_bytes_len == expect_len,
                "{}: XPM1 length {meta_bytes_len} != {expect_len}",
                REFUSAL_DOCS_MAP_REQUIRED
            );
            let (hashed_meta_bytes, meta_sha256) =
                sha256_file(&meta_path_str, "docs map meta.bin")?;
            ensure!(
                hashed_meta_bytes == meta_bytes_len,
                "{}: meta.bin size changed while opening (stat {meta_bytes_len}, read {hashed_meta_bytes})",
                REFUSAL_DOCS_MAP_REQUIRED
            );
            for i in 0..included {
                let mut row = [0u8; XPM1_ROW];
                read_exact_at(
                    &meta_file,
                    &mut row,
                    rows_off + (XPM1_ROW as u64) * (i as u64),
                    "docs map meta.bin row",
                )?;
                let off = xsep_u64(&row, 0);
                let len = xsep_u64(&row, 8);
                ensure!(
                    off == starts[i],
                    "{}: XPM1 row {i} offset {off} != XSEP start {}",
                    REFUSAL_DOCS_MAP_REQUIRED,
                    starts[i]
                );
                let end = off
                    .checked_add(len)
                    .ok_or_else(|| refuse(REFUSAL_DOCS_MAP_REQUIRED, "XPM1 content_end overflow"))?;
                if i + 1 < included {
                    ensure!(
                        end.checked_add(1)
                            .ok_or_else(|| refuse(REFUSAL_DOCS_MAP_REQUIRED, "XPM1 framing overflow"))?
                            == starts[i + 1],
                        "{}: XPM1 doc {i} end {end} + 1 != next start {}",
                        REFUSAL_DOCS_MAP_REQUIRED,
                        starts[i + 1]
                    );
                } else if let Some(ns) = next_start {
                    ensure!(
                        end.checked_add(1)
                            .ok_or_else(|| refuse(REFUSAL_DOCS_MAP_REQUIRED, "XPM1 framing overflow"))?
                            == ns,
                        "{}: XPM1 doc {i} end {end} + 1 != next start {ns}",
                        REFUSAL_DOCS_MAP_REQUIRED
                    );
                } else if partial_tail {
                    ensure!(
                        end == corpus_bytes,
                        "{}: XPM1 last doc end {end} != map corpus bytes {corpus_bytes}",
                        REFUSAL_DOCS_MAP_REQUIRED
                    );
                } else {
                    ensure!(
                        end.checked_add(1)
                            .ok_or_else(|| refuse(REFUSAL_DOCS_MAP_REQUIRED, "XPM1 framing overflow"))?
                            == corpus_bytes,
                        "{}: XPM1 last doc end {end} + 1 != map corpus bytes {corpus_bytes}",
                        REFUSAL_DOCS_MAP_REQUIRED
                    );
                }
                full_end.push(end);
            }
            policy = A10_POLICY.to_string();
            meta_opt = Some((
                meta_path_str.to_string_lossy().into_owned(),
                meta_bytes_len,
                meta_sha256,
            ));
        } else {
            for i in 0..included {
                let end = if i + 1 < included {
                    starts[i + 1] - 1
                } else if let Some(ns) = next_start {
                    ns - 1
                } else {
                    corpus_bytes
                };
                ensure!(
                    end >= starts[i],
                    "{}: A3 doc {i} content_end {end} < start {}",
                    REFUSAL_DOCS_MAP_REQUIRED,
                    starts[i]
                );
                if i + 1 < included {
                    ensure!(
                        end + 1 == starts[i + 1],
                        "{}: A3 doc {i} tiling mismatch",
                        REFUSAL_DOCS_MAP_REQUIRED
                    );
                } else if next_start.is_some() {
                    ensure!(
                        end + 1 == next_start.unwrap(),
                        "{}: A3 doc {i} tiling mismatch",
                        REFUSAL_DOCS_MAP_REQUIRED
                    );
                } else {
                    ensure!(
                        end == corpus_bytes,
                        "{}: A3 last doc end {end} != map corpus bytes {corpus_bytes}",
                        REFUSAL_DOCS_MAP_REQUIRED
                    );
                }
                full_end.push(end);
            }
            policy = A3_POLICY.to_string();
            meta_opt = None;
        }

        let last_partial_tail = full_end[included - 1] >= text_len;
        let content_end: Vec<u64> = full_end
            .into_iter()
            .map(|end| end.min(text_len))
            .collect();

        // Validate declared framing bytes only inside the indexed prefix.
        let mut one = [0u8; 1];
        for i in 0..included {
            if content_end[i] < text_len {
                read_exact_at(
                    &raw_file,
                    &mut one,
                    content_end[i],
                    "raw doc framing byte",
                )?;
                ensure!(
                    one[0] == SEPARATOR_BYTE,
                    "{}: doc {i} declared framing byte at {} is {:#04x}, expected 0x1e (never inferred from content)",
                    REFUSAL_TOKENIZER_POLICY_REFUSED,
                    content_end[i],
                    one[0]
                );
            }
        }

        let (meta_path, meta_bytes, meta_sha256) = match meta_opt {
            Some((p, b, s)) => (Some(p), Some(b), Some(s)),
            None => (None, None, None),
        };
        Ok(Self {
            seps_path: seps_path.to_string_lossy().into_owned(),
            seps_bytes: seps_bytes_len,
            seps_sha256,
            meta_path,
            meta_bytes,
            meta_sha256,
            policy,
            map_doc_count: doc_count,
            map_corpus_bytes: corpus_bytes,
            doc_count: included as u64,
            text_len,
            content_start: starts,
            content_end,
            separator_count: (included as u64).saturating_sub(1),
            last_partial_tail,
        })
    }

    /// A3 policy has no XPM1 meta; A10 policy has both seps.bin and meta.bin.
    pub fn has_meta(&self) -> bool {
        self.meta_path.is_some()
    }

    pub fn policy_id(&self) -> u32 {
        if self.policy == A10_POLICY {
            crate::xstk3::POLICY_ID_A10
        } else {
            crate::xstk3::POLICY_ID_A3
        }
    }
}

// ---------------------------------------------------------------- streaming

/// Incremental 17-bit LSB-first packed token-ID stream hasher matching the
/// Tier-1 `token_id_stream` encoding exactly (17*k bit offset, LSB-first).
/// Emitted bytes are staged in a fixed 64-byte block so one SHA-256 update
/// covers many token IDs without changing the byte sequence or digest.
pub(crate) struct Packed17BitHasher {
    hasher: Sha256,
    acc: u64,
    bits_in_acc: u32,
    bytes_flushed: u64,
    block: [u8; 64],
    block_len: usize,
}

impl Packed17BitHasher {
    pub(crate) fn new() -> Self {
        Self {
            hasher: Sha256::new(),
            acc: 0,
            bits_in_acc: 0,
            bytes_flushed: 0,
            block: [0u8; 64],
            block_len: 0,
        }
    }

    #[inline]
    fn emit(&mut self, byte: u8) {
        self.block[self.block_len] = byte;
        self.block_len += 1;
        self.bytes_flushed += 1;
        if self.block_len == self.block.len() {
            self.hasher.update(self.block);
            self.block_len = 0;
        }
    }

    fn flush_block(&mut self) {
        if self.block_len > 0 {
            self.hasher.update(&self.block[..self.block_len]);
            self.block_len = 0;
        }
    }

    pub(crate) fn push(&mut self, id: u32) -> Result<()> {
        if id > CONTENT_MAX_ID {
            return Err(refuse(
                REFUSAL_INVALID_TOKEN_ID,
                format!("token id {id} outside content range 0..={CONTENT_MAX_ID}"),
            ));
        }
        self.acc |= u64::from(id) << self.bits_in_acc;
        self.bits_in_acc += TOKEN_WIDTH_BITS;
        while self.bits_in_acc >= 8 {
            self.emit((self.acc & 0xff) as u8);
            self.acc >>= 8;
            self.bits_in_acc -= 8;
        }
        Ok(())
    }

    pub(crate) fn finish(mut self) -> String {
        if self.bits_in_acc > 0 {
            self.emit((self.acc & 0xff) as u8);
            self.acc = 0;
            self.bits_in_acc = 0;
        }
        self.flush_block();
        hex(&self.hasher.finalize())
    }
}

/// Incremental LSB-first boundary bitvector hasher: one bit per raw corpus
/// byte, `1` exactly at content token starts, zero-padded to `ceil(text_len/8)`.
struct LsbBitStreamHasher {
    hasher: Sha256,
    cur_byte: u8,
    bit_in_byte: u8,
    bits_written: u64,
    total_bits: u64,
    bytes_flushed: u64,
}

impl LsbBitStreamHasher {
    fn new(total_bits: u64) -> Self {
        Self {
            hasher: Sha256::new(),
            cur_byte: 0,
            bit_in_byte: 0,
            bits_written: 0,
            total_bits,
            bytes_flushed: 0,
        }
    }

    fn emit_zeros(&mut self, mut n: u64) -> Result<()> {
        while n > 0 {
            if self.bit_in_byte == 0 && n >= 8 {
                let bytes = (n / 8).min(8192) as usize;
                let zeros = vec![0u8; bytes];
                self.hasher.update(&zeros);
                self.bytes_flushed += bytes as u64;
                self.bits_written += bytes as u64 * 8;
                n -= bytes as u64 * 8;
                continue;
            }
            let take = n.min(u64::from(8 - self.bit_in_byte));
            self.bit_in_byte += take as u8;
            self.bits_written += take;
            n -= take;
            if self.bit_in_byte == 8 {
                self.hasher.update([self.cur_byte]);
                self.bytes_flushed += 1;
                self.cur_byte = 0;
                self.bit_in_byte = 0;
            }
        }
        Ok(())
    }

    fn advance_to_and_set(&mut self, pos: u64) -> Result<()> {
        if pos < self.bits_written {
            return Err(refuse(
                REFUSAL_TOKENIZER_MISMATCH,
                format!(
                    "boundary token start {pos} is behind bit writer at {} (non-monotone spans)",
                    self.bits_written
                ),
            ));
        }
        if pos >= self.total_bits {
            return Err(refuse(
                REFUSAL_TOKENIZER_MISMATCH,
                format!("boundary token start {pos} >= text_len {}", self.total_bits),
            ));
        }
        self.emit_zeros(pos - self.bits_written)?;
        self.cur_byte |= 1u8 << self.bit_in_byte;
        self.bit_in_byte += 1;
        self.bits_written += 1;
        if self.bit_in_byte == 8 {
            self.hasher.update([self.cur_byte]);
            self.bytes_flushed += 1;
            self.cur_byte = 0;
            self.bit_in_byte = 0;
        }
        Ok(())
    }

    fn finish(mut self) -> Result<String> {
        if self.bits_written > self.total_bits {
            return Err(refuse(
                REFUSAL_TOKENIZER_MISMATCH,
                format!(
                    "boundary bit writer wrote {} bits, text_len has {}",
                    self.bits_written, self.total_bits
                ),
            ));
        }
        self.emit_zeros(self.total_bits - self.bits_written)?;
        if self.bit_in_byte != 0 {
            self.hasher.update([self.cur_byte]);
            self.bytes_flushed += 1;
            self.cur_byte = 0;
            self.bit_in_byte = 0;
        }
        let want_bytes = self.total_bits.div_ceil(8);
        if self.bytes_flushed != want_bytes {
            return Err(refuse(
                REFUSAL_TOKENIZER_MISMATCH,
                format!(
                    "boundary bitvector wrote {} bytes, expected {want_bytes}",
                    self.bytes_flushed
                ),
            ));
        }
        Ok(hex(&self.hasher.finalize()))
    }
}

#[cfg(target_os = "linux")]
fn rusage_self() -> (f64, f64, u64) {
    unsafe {
        let mut ru: libc::rusage = std::mem::zeroed();
        if libc::getrusage(libc::RUSAGE_SELF, &mut ru) == 0 {
            (
                ru.ru_utime.tv_sec as f64 + ru.ru_utime.tv_usec as f64 / 1e6,
                ru.ru_stime.tv_sec as f64 + ru.ru_stime.tv_usec as f64 / 1e6,
                ru.ru_maxrss.max(0) as u64,
            )
        } else {
            (0.0, 0.0, 0)
        }
    }
}

#[cfg(not(target_os = "linux"))]
fn rusage_self() -> (f64, f64, u64) {
    (0.0, 0.0, 0)
}

// ------------------------------------------------------- mode (a) validation

#[derive(Clone, Debug)]
pub struct DocTokenOutput<'a> {
    pub doc_id: u64,
    pub content_start: u64,
    pub content_end: u64,
    pub framing_offset: Option<u64>,
    pub token_global_first: u64,
    pub ids: &'a [u32],
    pub spans: &'a [TokenByteSpan],
}

#[derive(Clone, Debug)]
pub struct InputHashCheck {
    pub label: String,
    pub path: String,
    pub bytes_pre: u64,
    pub sha256_pre: String,
    pub bytes_post: u64,
    pub sha256_post: String,
    pub unchanged: bool,
}

impl InputHashCheck {
    fn to_json(&self) -> Value {
        json!({
            "label": self.label,
            "path": self.path,
            "bytes_pre": self.bytes_pre,
            "sha256_pre": self.sha256_pre,
            "bytes_post": self.bytes_post,
            "sha256_post": self.sha256_post,
            "unchanged": self.unchanged,
        })
    }
}

#[derive(Clone, Debug)]
pub struct ModeAValidationEvidence {
    pub identity: TokenizerIdentity,
    pub tier1_manifest_path: String,
    pub tier1_manifest_sha256: String,
    pub raw_corpus_path: String,
    pub raw_corpus_sha256: String,
    pub raw_corpus_bytes: u64,
    pub framing_policy: String,
    pub doc_count: u64,
    pub token_count: u64,
    pub content_bytes: u64,
    pub framing_bytes_validated: u64,
    pub empty_docs: u64,
    pub last_partial_tail: bool,
    pub max_doc_bytes: u64,
    pub token_id_stream_sha256_manifest: String,
    pub token_id_stream_sha256_recomputed: String,
    pub boundary_bitvector_sha256_manifest: String,
    pub boundary_bitvector_sha256_recomputed: String,
    pub token_counts_sha256_manifest: String,
    pub token_counts_sha256_recomputed: String,
    pub content_hashes_verified: u64,
    pub boundary_rank_checks: u64,
    pub byte_roundtrip_docs: u64,
    pub no_cross_document_token: bool,
    pub sequence: GlobalSequenceStats,
    pub n_symbols_total: u64,
    pub separator_count: u64,
    pub global_terminator_count: u64,
    pub sequence_sha256: String,
    pub input_hashes: Vec<InputHashCheck>,
    pub wall_sec: f64,
    pub cpu_user_sec: f64,
    pub cpu_sys_sec: f64,
    pub max_rss_kb: u64,
}

impl ModeAValidationEvidence {
    pub fn to_json(&self) -> Value {
        json!({
            "schema": SCHEMA_EVIDENCE,
            "implementation_identity": self.identity.to_json(),
            "tier1_manifest_path": self.tier1_manifest_path,
            "tier1_manifest_sha256": self.tier1_manifest_sha256,
            "raw_corpus_path": self.raw_corpus_path,
            "raw_corpus_sha256": self.raw_corpus_sha256,
            "raw_corpus_bytes": self.raw_corpus_bytes,
            "framing_policy": self.framing_policy,
            "doc_count": self.doc_count,
            "token_count": self.token_count,
            "content_bytes": self.content_bytes,
            "framing_bytes_validated": self.framing_bytes_validated,
            "empty_docs": self.empty_docs,
            "last_partial_tail": self.last_partial_tail,
            "max_doc_bytes": self.max_doc_bytes,
            "token_id_stream_sha256_manifest": self.token_id_stream_sha256_manifest,
            "token_id_stream_sha256_recomputed": self.token_id_stream_sha256_recomputed,
            "boundary_bitvector_sha256_manifest": self.boundary_bitvector_sha256_manifest,
            "boundary_bitvector_sha256_recomputed": self.boundary_bitvector_sha256_recomputed,
            "token_counts_sha256_manifest": self.token_counts_sha256_manifest,
            "token_counts_sha256_recomputed": self.token_counts_sha256_recomputed,
            "content_hashes_verified": self.content_hashes_verified,
            "boundary_rank_checks": self.boundary_rank_checks,
            "byte_roundtrip_docs": self.byte_roundtrip_docs,
            "no_cross_document_token": self.no_cross_document_token,
            "sequence": self.sequence.to_json(),
            "n_symbols_total": self.n_symbols_total,
            "separator_count": self.separator_count,
            "global_terminator_count": self.global_terminator_count,
            "sequence_sha256": self.sequence_sha256,
            "input_hashes": self.input_hashes.iter().map(|h| h.to_json()).collect::<Vec<_>>(),
            "wall_sec": self.wall_sec,
            "cpu_user_sec": self.cpu_user_sec,
            "cpu_sys_sec": self.cpu_sys_sec,
            "max_rss_kb": self.max_rss_kb,
        })
    }
}

enum ContentHashSource {
    JsonRows {
        path: String,
        rows: Vec<Value>,
    },
    Binary {
        path: String,
        file: File,
        bytes: u64,
    },
}

impl ContentHashSource {
    fn expected_sha256(&self, doc_id: u64, buf: &mut [u8; 32]) -> Result<Option<String>> {
        match self {
            Self::JsonRows { rows, .. } => {
                let row = &rows[doc_id as usize];
                let s = row.get("sha256").and_then(Value::as_str).ok_or_else(|| {
                    refuse(
                        REFUSAL_TOKENIZER_POLICY_REFUSED,
                        format!("per-document row {doc_id} has no sha256 content hash"),
                    )
                })?;
                Ok(Some(s.to_string()))
            }
            Self::Binary { file, bytes, path } => {
                let off = doc_id
                    .checked_mul(32)
                    .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, "content hash offset overflow"))?;
                if off + 32 > *bytes {
                    return Err(refuse(
                        REFUSAL_TOKENIZER_POLICY_REFUSED,
                        format!("content hash file {path} is shorter than doc_id {doc_id} row"),
                    ));
                }
                read_exact_at(file, buf, off, "content_sha256")?;
                Ok(Some(hex(buf)))
            }
        }
    }
}

fn open_content_hash_source(root: &Value, n_docs: u64) -> Result<ContentHashSource> {
    let pd = root
        .get("per_document")
        .and_then(Value::as_object)
        .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, "manifest missing per_document"))?;
    if let Some(v) = pd.get("content_sha256_file").and_then(Value::as_str) {
        let path = local_regular_file(
            Path::new(v),
            "per_document.content_sha256_file",
            REFUSAL_TOKENIZER_HASH_MISMATCH,
        )?;
        let file = File::open(&path).with_context(|| format!("content_sha256: open {}", path.display()))?;
        let meta = file
            .metadata()
            .with_context(|| format!("content_sha256: stat {}", path.display()))?;
        let want = n_docs
            .checked_mul(32)
            .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, "content hash size overflow"))?;
        if meta.len() != want {
            return Err(refuse(
                REFUSAL_TOKENIZER_HASH_MISMATCH,
                format!(
                    "content_sha256 file {} has {} bytes, expected 32*{}={want}",
                    path.display(),
                    meta.len(),
                    n_docs
                ),
            ));
        }
        return Ok(ContentHashSource::Binary {
            path: path.to_string_lossy().into_owned(),
            file,
            bytes: meta.len(),
        });
    }
    let v = pd
        .get("file")
        .or_else(|| pd.get("documents_file"))
        .and_then(Value::as_str)
        .ok_or_else(|| {
            refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                "manifest per_document has no documents/content_sha256 file; content hashes required for mode (a) validation",
            )
        })?;
    let path = local_regular_file(
        Path::new(v),
        "per_document.documents",
        REFUSAL_TOKENIZER_HASH_MISMATCH,
    )?;
    if path
        .extension()
        .and_then(|e| e.to_str())
        .map(|e| e.eq_ignore_ascii_case("json"))
        .unwrap_or(false)
        || v.to_ascii_lowercase().ends_with(".json")
    {
        let raw = std::fs::read(&path)
            .with_context(|| format!("per_document.documents: read {}", path.display()))?;
        let rows: Vec<Value> = serde_json::from_slice(&raw).map_err(|e| {
            refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("per_document.documents {} is not a JSON array: {e}", path.display()),
            )
        })?;
        if rows.len() as u64 != n_docs {
            return Err(refuse(
                REFUSAL_TOKENIZER_MISMATCH,
                format!("per_document.documents has {} rows, expected {n_docs}", rows.len()),
            ));
        }
        return Ok(ContentHashSource::JsonRows {
            path: path.to_string_lossy().into_owned(),
            rows,
        });
    }
    Err(refuse(
        REFUSAL_TOKENIZER_POLICY_REFUSED,
        format!(
            "manifest per_document file {} is neither JSON documents nor a declared content_sha256 file",
            path.display()
        ),
    ))
}


fn collect_bound_input_paths(
    root: &Value,
    manifest_path: &Path,
    identity: &TokenizerIdentity,
    raw_path: &Path,
) -> Result<Vec<(String, PathBuf)>> {
    let mut found: Vec<(String, PathBuf)> = Vec::new();
    let mut push = |label: &str, p: &Path| -> Result<()> {
        let canon = std::fs::canonicalize(p)
            .with_context(|| format!("bound input {label}: resolve {}", p.display()))?;
        let meta = std::fs::metadata(&canon)
            .with_context(|| format!("bound input {label}: stat {}", canon.display()))?;
        ensure!(
            meta.is_file(),
            "bound input {label}: {} is not a regular file",
            canon.display()
        );
        if !found.iter().any(|(_, q)| q == &canon) {
            found.push((label.to_string(), canon));
        }
        Ok(())
    };
    push("tier1_manifest", manifest_path)?;
    push("tokenizer_json", Path::new(&identity.tokenizer_json_path))?;
    push("tokenizer_config", Path::new(&identity.tokenizer_config_path))?;
    push("raw_corpus", raw_path)?;
    // A3 stores the XSEP seps file directly at `map.path`; A10 stores
    // `map.path` as the docs-map directory and the XSEP file at `map.seps.path`.
    let seps_pointer = if root.pointer("/map/seps").is_some() {
        "/map/seps/path"
    } else {
        "/map/path"
    };
    for (key, ptrs) in [
        ("container", vec!["/container/path"]),
        ("seps", vec![seps_pointer]),
        ("meta", vec!["/map/meta/path"]),
        ("token_id_stream", vec!["/token_id_stream/path"]),
        ("boundary_bitvector", vec!["/boundary_bitvector/path"]),
        (
            "per_document",
            vec![
                "/per_document/file",
                "/per_document/documents_file",
                "/per_document/token_counts_file",
                "/per_document/content_sha256_file",
            ],
        ),
    ] {
        for ptr in ptrs {
            if let Some(p) = root.pointer(ptr).and_then(Value::as_str) {
                push(key, Path::new(p))?;
            } else if key == "seps" {
                return Err(refuse(
                    REFUSAL_TOKENIZER_POLICY_REFUSED,
                    format!("manifest {ptr} missing for bound seps input"),
                ));
            }
        }
    }
    if let Some(files) = root.get("files").and_then(Value::as_object) {
        for (name, rec) in files {
            if let Some(p) = rec.get("path").and_then(Value::as_str) {
                push(name, Path::new(p))?;
            }
        }
    }
    Ok(found)
}

impl BuiltinTokenizer {
    /// Mode (a) exact token-for-token validation against an accepted local
    /// Tier-1 reference. The caller must already have opened `tier1` through
    /// `Tier1::open` fail-closed (which bound the container/raw/m15/seps/meta,
    /// tokenizer hash, token-id stream, boundary bitvector, docs and counts).
    ///
    /// This pass re-checks the tokenizer/config/implementation/policy binding,
    /// raw corpus identity, and every document in m15 ordinal order:
    /// - tokenizes each content interval with the pinned built-in tokenizer;
    /// - compares every token ID at every global index to the Tier-1 stream;
    /// - derives exact byte spans from ByteLevel vocabulary spellings and
    ///   proves byte-roundtrip tiling for every document;
    /// - checks boundary bitvector/rank at every token start, doc end, empty
    ///   doc and framing byte, and recomputes exact stream/bitvector/token-count
    ///   SHA-256 values against the accepted manifest;
    /// - verifies per-document content SHA-256 hashes and framing bytes
    ///   (never inferring framing from content bytes);
    /// - assembles the global SEP/TERM policy (SEP after every document
    ///   including empty, one global TERM at complete-corpus end) and digests
    ///   the virtual symbol stream;
    /// - records pre/post hashes of every bound input (no mutation).
    ///
    /// Any mismatch refuses by name before `Ok` is returned. `on_doc` receives
    /// each validated document in order so the caller can fill its global
    /// symbol tape in the same pass.
    pub fn validate_against_tier1<F>(
        &self,
        manifest_path: &Path,
        raw_corpus_path: Option<&Path>,
        tier1: &Tier1,
        mut on_doc: F,
    ) -> Result<ModeAValidationEvidence>
    where
        F: FnMut(&DocTokenOutput<'_>) -> Result<()>,
    {
        let wall_start = Instant::now();
        let (cpu_u0, cpu_s0, _) = rusage_self();

        // ---- manifest binding -------------------------------------------
        let manifest_canon = local_regular_file(
            manifest_path,
            "Tier-1 manifest",
            REFUSAL_TIER1_REFERENCE_REQUIRED,
        )?;
        let manifest_bytes = std::fs::read(&manifest_canon)
            .with_context(|| format!("manifest: read {}", manifest_canon.display()))?;
        let manifest_sha = sha256_hex(&manifest_bytes);
        if manifest_sha != tier1.manifest_sha256() {
            return Err(refuse(
                REFUSAL_TOKENIZER_MISMATCH,
                format!(
                    "manifest sha256 {manifest_sha} != opened Tier-1 manifest {}",
                    tier1.manifest_sha256()
                ),
            ));
        }
        let root: Value = serde_json::from_slice(&manifest_bytes).map_err(|e| {
            refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                format!("manifest JSON parse failed: {e}"),
            )
        })?;
        validate_manifest_tokenizer_binding(&self.identity, &root)?;
        if tier1.tokenizer_sha256() != self.identity.tokenizer_sha256 {
            return Err(refuse(
                REFUSAL_TOKENIZER_HASH_MISMATCH,
                format!(
                    "opened Tier-1 tokenizer sha {} != built-in tokenizer {}",
                    tier1.tokenizer_sha256(),
                    self.identity.tokenizer_sha256
                ),
            ));
        }
        if tier1.vocab_size() != u64::from(VOCAB_SIZE) {
            return Err(refuse(
                REFUSAL_TOKENIZER_HASH_MISMATCH,
                format!(
                    "opened Tier-1 vocab_size {} != {VOCAB_SIZE}",
                    tier1.vocab_size()
                ),
            ));
        }

        // ---- raw corpus identity ----------------------------------------
        let raw_manifest_path = root
            .pointer("/raw_corpus/path")
            .and_then(Value::as_str)
            .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, "manifest raw_corpus.path missing"))?;
        let raw_manifest_bytes = root
            .pointer("/raw_corpus/bytes")
            .and_then(Value::as_u64)
            .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, "manifest raw_corpus.bytes missing"))?;
        let raw_manifest_sha = root
            .pointer("/raw_corpus/sha256")
            .and_then(Value::as_str)
            .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, "manifest raw_corpus.sha256 missing"))?
            .to_string();
        let raw_path = local_regular_file(
            raw_corpus_path.unwrap_or(Path::new(raw_manifest_path)),
            "raw corpus",
            REFUSAL_TOKENIZER_HASH_MISMATCH,
        )?;
        let raw_meta = std::fs::metadata(&raw_path)
            .with_context(|| format!("raw corpus: stat {}", raw_path.display()))?;
        if raw_meta.len() != raw_manifest_bytes {
            return Err(refuse(
                REFUSAL_TOKENIZER_HASH_MISMATCH,
                format!(
                    "raw corpus {} has {} bytes, manifest raw_corpus.bytes {raw_manifest_bytes}",
                    raw_path.display(),
                    raw_meta.len()
                ),
            ));
        }

        // ---- required manifest fields -----------------------------------
        if root
            .pointer("/token_id_stream/path")
            .and_then(Value::as_str)
            .is_none()
        {
            return Err(refuse(
                REFUSAL_TOKENIZER_POLICY_REFUSED,
                "manifest token_id_stream.path missing",
            ));
        }
        let stream_sha_manifest = root
            .pointer("/token_id_stream/sha256")
            .and_then(Value::as_str)
            .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, "manifest token_id_stream.sha256 missing"))?
            .to_string();
        let stream_tokens_manifest = root
            .pointer("/token_id_stream/tokens")
            .and_then(Value::as_u64)
            .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, "manifest token_id_stream.tokens missing"))?;
        let bits_sha_manifest = root
            .pointer("/boundary_bitvector/sha256")
            .and_then(Value::as_str)
            .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, "manifest boundary_bitvector.sha256 missing"))?
            .to_string();
        let counts_sha_manifest = root
            .pointer("/per_document/token_counts_sha256")
            .and_then(Value::as_str)
            .ok_or_else(|| {
                refuse(
                    REFUSAL_TOKENIZER_POLICY_REFUSED,
                    "manifest per_document.token_counts_sha256 missing",
                )
            })?
            .to_string();
        let framing_policy = root
            .pointer("/framing_policy/name")
            .and_then(Value::as_str)
            .ok_or_else(|| refuse(REFUSAL_TOKENIZER_POLICY_REFUSED, "manifest framing_policy.name missing"))?
            .to_string();
        let last_partial_tail = root
            .pointer("/framing_policy/last_partial_tail")
            .and_then(Value::as_bool)
            .unwrap_or(false);

        let n_docs = tier1.n_docs();
        let text_len = tier1.text_len();

        // ---- bound-input pre-hashes (no mutation evidence) --------------
        let bound = collect_bound_input_paths(&root, &manifest_canon, &self.identity, &raw_path)?;
        let mut pre_hashes: BTreeMap<String, (String, u64, String)> = BTreeMap::new();
        for (label, path) in &bound {
            let key = path.to_string_lossy().into_owned();
            let (bytes, sha) = sha256_file(path, &format!("bound input {label}"))?;
            pre_hashes.insert(key, (label.clone(), bytes, sha));
        }
        let raw_sha_pre = pre_hashes
            .get(&raw_path.to_string_lossy().into_owned())
            .map(|x| x.2.clone())
            .ok_or_else(|| refuse(REFUSAL_TOKENIZER_MISMATCH, "raw corpus missing from bound input hashes"))?;
        if raw_sha_pre != raw_manifest_sha {
            return Err(refuse(
                REFUSAL_TOKENIZER_HASH_MISMATCH,
                format!(
                    "raw corpus sha256 {raw_sha_pre} != manifest raw_corpus.sha256 {raw_manifest_sha}"
                ),
            ));
        }

        // ---- content-hash source ----------------------------------------
        let content_hashes = open_content_hash_source(&root, n_docs)?;

        // ---- per-document streaming validation --------------------------
        let raw_file = File::open(&raw_path)
            .with_context(|| format!("raw corpus: open {}", raw_path.display()))?;
        let mut doc_buf: Vec<u8> = Vec::new();
        let mut ids_hasher = Packed17BitHasher::new();
        let mut bit_hasher = LsbBitStreamHasher::new(text_len);
        let mut counts_hasher = Sha256::new();
        let mut sequence_builder = GlobalSequenceBuilder::new();

        let mut total_tokens: u64 = 0;
        let mut content_bytes_total: u64 = 0;
        let mut framing_bytes_validated: u64 = 0;
        let mut empty_docs: u64 = 0;
        let mut max_doc_bytes: u64 = 0;
        let mut content_hashes_verified: u64 = 0;
        let mut boundary_rank_checks: u64 = 0;
        let mut prev_end: Option<u64> = None;
        let mut content_hash_buf = [0u8; 32];

        for doc_id in 0..n_docs {
            let info = tier1.doc_info(doc_id)?;
            let start = info.content_start;
            let end = info.content_end;
            if end < start || end > text_len {
                return Err(refuse(
                    REFUSAL_TOKENIZER_MISMATCH,
                    format!("doc {doc_id} interval [{start},{end}) outside text_len {text_len}"),
                ));
            }
            if doc_id == 0 {
                if start != 0 {
                    return Err(refuse(
                        REFUSAL_TOKENIZER_MISMATCH,
                        format!("doc 0 content_start {start} != 0"),
                    ));
                }
            } else if let Some(pe) = prev_end {
                if start != pe + 1 {
                    return Err(refuse(
                        REFUSAL_TOKENIZER_MISMATCH,
                        format!(
                            "doc {doc_id} content_start {start} != previous content_end {pe} + 1 framing byte"
                        ),
                    ));
                }
            }
            let framing_offset = if doc_id + 1 < n_docs {
                if end >= text_len {
                    return Err(refuse(
                        REFUSAL_TOKENIZER_MISMATCH,
                        format!("doc {doc_id} non-last content_end {end} has no room for framing byte"),
                    ));
                }
                let mut b = [0u8; 1];
                read_exact_at(&raw_file, &mut b, end, "raw framing byte")?;
                if b[0] != SEPARATOR_BYTE {
                    return Err(refuse(
                        REFUSAL_TOKENIZER_POLICY_REFUSED,
                        format!(
                            "doc {doc_id} declared framing byte at {end} is {:#04x}, expected 0x1e (never inferred from content)",
                            b[0]
                        ),
                    ));
                }
                framing_bytes_validated += 1;
                Some(end)
            } else {
                if end != text_len {
                    return Err(refuse(
                        REFUSAL_TOKENIZER_MISMATCH,
                        format!("last doc {doc_id} content_end {end} != text_len {text_len}"),
                    ));
                }
                None
            };
            prev_end = Some(end);

            let len = end - start;
            if len > max_doc_bytes {
                max_doc_bytes = len;
            }
            doc_buf.resize(len as usize, 0);
            if len > 0 {
                read_exact_at(&raw_file, &mut doc_buf, start, "raw doc content")?;
            }
            let doc_bytes = &doc_buf[..len as usize];

            // Content hash against the accepted per-document directory.
            let expected_hash = content_hashes.expected_sha256(doc_id, &mut content_hash_buf)?;
            if let Some(want) = expected_hash {
                let got = sha256_hex(doc_bytes);
                if got != want {
                    return Err(refuse(
                        REFUSAL_TOKENIZER_MISMATCH,
                        format!(
                            "doc {doc_id} content sha256 {got} != accepted {want} (content mismatch)"
                        ),
                    ));
                }
                content_hashes_verified += 1;
            }

            // Exact built-in tokenization + byte-roundtrip tiling.
            let tokenized = self.tokenize_bytes(doc_bytes)?;
            if tokenized.ids.len() as u64 != u64::from(info.token_count) {
                return Err(refuse(
                    REFUSAL_TOKENIZER_MISMATCH,
                    format!(
                        "doc {doc_id} token count {} != accepted Tier-1 token_count {}",
                        tokenized.ids.len(),
                        info.token_count
                    ),
                ));
            }
            if tokenized.ids.len() != tokenized.byte_spans.len() {
                return Err(refuse(
                    REFUSAL_TOKENIZER_MISMATCH,
                    format!("doc {doc_id} ids/spans length mismatch"),
                ));
            }

            // Token-for-token equality at every global index.
            let accepted_ids = tier1.token_ids_at_global(info.token_first, tokenized.ids.len())?;
            if accepted_ids != tokenized.ids {
                let first_diff = accepted_ids
                    .iter()
                    .zip(tokenized.ids.iter())
                    .position(|(a, b)| a != b)
                    .unwrap_or(0);
                return Err(refuse(
                    REFUSAL_TOKENIZER_MISMATCH,
                    format!(
                        "doc {doc_id} token mismatch at local {first_diff} (global {}): built-in {} != accepted {}",
                        info.token_first + first_diff as u64,
                        tokenized.ids.get(first_diff).copied().unwrap_or(0),
                        accepted_ids.get(first_diff).copied().unwrap_or(0)
                    ),
                ));
            }

            // Boundary bitvector/rank, spans, empty docs, framing bits.
            if start == end {
                empty_docs += 1;
                if info.token_count != 0 || !tokenized.ids.is_empty() {
                    return Err(refuse(
                        REFUSAL_TOKENIZER_MISMATCH,
                        format!("empty doc {doc_id} has {} accepted tokens", info.token_count),
                    ));
                }
                if start < text_len && tier1.bit_at(start)? {
                    return Err(refuse(
                        REFUSAL_TOKENIZER_MISMATCH,
                        format!("empty doc {doc_id} has boundary bit set at {start}"),
                    ));
                }
                if tier1.rank1(start)? != info.token_first {
                    return Err(refuse(
                        REFUSAL_TOKENIZER_MISMATCH,
                        format!(
                            "empty doc {doc_id} rank1({start})={} != token_first {}",
                            tier1.rank1(start)?,
                            info.token_first
                        ),
                    ));
                }
                boundary_rank_checks += 1;
            } else {
                for (li, span) in tokenized.byte_spans.iter().enumerate() {
                    if span.start >= span.end || span.end > len {
                        return Err(refuse(
                            REFUSAL_TOKENIZER_MISMATCH,
                            format!(
                                "doc {doc_id} token {li} invalid span [{},{}] / len {len}",
                                span.start, span.end
                            ),
                        ));
                    }
                    let abs = start + span.start;
                    if !tier1.bit_at(abs)? {
                        return Err(refuse(
                            REFUSAL_TOKENIZER_MISMATCH,
                            format!("doc {doc_id} token {li} start {abs} is not an accepted boundary bit"),
                        ));
                    }
                    let want_rank = info.token_first + li as u64;
                    let got_rank = tier1.rank1(abs)?;
                    if got_rank != want_rank {
                        return Err(refuse(
                            REFUSAL_TOKENIZER_MISMATCH,
                            format!(
                                "doc {doc_id} token {li} rank1({abs})={got_rank} != {want_rank} (boundary spans mismatch)"
                            ),
                        ));
                    }
                    bit_hasher.advance_to_and_set(abs)?;
                    boundary_rank_checks += 1;
                }
                if tier1.rank1(end)? != info.token_first + u64::from(info.token_count) {
                    return Err(refuse(
                        REFUSAL_TOKENIZER_MISMATCH,
                        format!(
                            "doc {doc_id} rank1({end})={} != token_first {} + token_count {}",
                            tier1.rank1(end)?,
                            info.token_first,
                            info.token_count
                        ),
                    ));
                }
                boundary_rank_checks += 1;
                if doc_id + 1 < n_docs {
                    if tier1.bit_at(end)? {
                        return Err(refuse(
                            REFUSAL_TOKENIZER_MISMATCH,
                            format!("doc {doc_id} framing byte {end} has boundary bit set"),
                        ));
                    }
                    if tier1.rank1(end + 1)? != info.token_first + u64::from(info.token_count) {
                        return Err(refuse(
                            REFUSAL_TOKENIZER_MISMATCH,
                            format!("doc {doc_id} rank past framing byte changed"),
                        ));
                    }
                    boundary_rank_checks += 1;
                }
            }

            // Stream / counts / virtual-sequence accounting.
            for &id in &tokenized.ids {
                ids_hasher.push(id)?;
            }
            counts_hasher.update(info.token_count.to_le_bytes());
            total_tokens += tokenized.ids.len() as u64;
            content_bytes_total += len;

            // Global sequence bookkeeping: every document contributes one SEP
            // (including empty documents); one global TERM is appended once.
            sequence_builder.push_document(&tokenized.ids)?;

            let output = DocTokenOutput {
                doc_id,
                content_start: start,
                content_end: end,
                framing_offset,
                token_global_first: info.token_first,
                ids: &tokenized.ids,
                spans: &tokenized.byte_spans,
            };
            on_doc(&output)?;
        }
        let sequence = sequence_builder.finish();

        // ---- final hashes vs accepted manifest --------------------------
        let recomputed_ids_sha = ids_hasher.finish();
        if recomputed_ids_sha != stream_sha_manifest {
            return Err(refuse(
                REFUSAL_TOKENIZER_MISMATCH,
                format!(
                    "recomputed 17-bit token stream sha256 {recomputed_ids_sha} != accepted {stream_sha_manifest}"
                ),
            ));
        }
        if total_tokens != stream_tokens_manifest {
            return Err(refuse(
                REFUSAL_TOKENIZER_MISMATCH,
                format!(
                    "recomputed token count {total_tokens} != accepted token_id_stream.tokens {stream_tokens_manifest}"
                ),
            ));
        }
        let recomputed_bits_sha = bit_hasher.finish()?;
        if recomputed_bits_sha != bits_sha_manifest {
            return Err(refuse(
                REFUSAL_TOKENIZER_MISMATCH,
                format!(
                    "recomputed boundary bitvector sha256 {recomputed_bits_sha} != accepted {bits_sha_manifest}"
                ),
            ));
        }
        let recomputed_counts_sha = hex(&counts_hasher.finalize());
        if recomputed_counts_sha != counts_sha_manifest {
            return Err(refuse(
                REFUSAL_TOKENIZER_MISMATCH,
                format!(
                    "recomputed token_counts sha256 {recomputed_counts_sha} != accepted {counts_sha_manifest}"
                ),
            ));
        }

        let n_symbols_total = sequence.n_symbols;
        let separator_count = sequence.separator_count;
        let global_terminator_count = sequence.global_terminator_count;
        let want_symbols = total_tokens + n_docs + 1;
        if n_symbols_total != want_symbols
            || separator_count != n_docs
            || global_terminator_count != 1
        {
            return Err(refuse(
                REFUSAL_TOKENIZER_MISMATCH,
                format!(
                    "SEP/TERM accounting mismatch: n_symbols={n_symbols_total} (want {want_symbols}), separators={separator_count} (want {n_docs}), global_terminators={global_terminator_count} (want 1)"
                ),
            ));
        }
        let sequence_sha256 = sequence.sequence_sha256.clone();

        // ---- post hashes: every bound input unchanged -------------------
        let mut input_hashes: Vec<InputHashCheck> = Vec::with_capacity(bound.len());
        for (label, path) in &bound {
            let key = path.to_string_lossy().into_owned();
            let (bytes_pre, sha_pre, stored_label) = pre_hashes
                .get(&key)
                .map(|(l, b, s)| (*b, s.clone(), l.clone()))
                .unwrap_or((0, String::new(), label.clone()));
            let (bytes_post, sha_post) = sha256_file(path, &format!("post bound input {label}"))?;
            let unchanged = bytes_pre == bytes_post && sha_pre == sha_post;
            if !unchanged {
                return Err(refuse(
                    REFUSAL_TOKENIZER_MISMATCH,
                    format!(
                        "bound input {stored_label} {} changed during validation (pre {sha_pre}/{bytes_pre}B, post {sha_post}/{bytes_post}B)",
                        path.display()
                    ),
                ));
            }
            input_hashes.push(InputHashCheck {
                label: stored_label,
                path: key,
                bytes_pre,
                sha256_pre: sha_pre,
                bytes_post,
                sha256_post: sha_post,
                unchanged,
            });
        }

        let (cpu_u1, cpu_s1, max_rss_kb) = rusage_self();
        let wall_sec = wall_start.elapsed().as_secs_f64();
        Ok(ModeAValidationEvidence {
            identity: self.identity.clone(),
            tier1_manifest_path: manifest_canon.to_string_lossy().into_owned(),
            tier1_manifest_sha256: manifest_sha,
            raw_corpus_path: raw_path.to_string_lossy().into_owned(),
            raw_corpus_sha256: raw_manifest_sha,
            raw_corpus_bytes: raw_manifest_bytes,
            framing_policy,
            doc_count: n_docs,
            token_count: total_tokens,
            content_bytes: content_bytes_total,
            framing_bytes_validated,
            empty_docs,
            last_partial_tail,
            max_doc_bytes,
            token_id_stream_sha256_manifest: stream_sha_manifest,
            token_id_stream_sha256_recomputed: recomputed_ids_sha,
            boundary_bitvector_sha256_manifest: bits_sha_manifest,
            boundary_bitvector_sha256_recomputed: recomputed_bits_sha,
            token_counts_sha256_manifest: counts_sha_manifest,
            token_counts_sha256_recomputed: recomputed_counts_sha,
            content_hashes_verified,
            boundary_rank_checks,
            byte_roundtrip_docs: n_docs,
            no_cross_document_token: true,
            sequence,
            n_symbols_total,
            separator_count,
            global_terminator_count,
            sequence_sha256,
            input_hashes,
            wall_sec,
            cpu_user_sec: (cpu_u1 - cpu_u0).max(0.0),
            cpu_sys_sec: (cpu_s1 - cpu_s0).max(0.0),
            max_rss_kb,
        })
    }
}

// -------------------------------------------------------------------- tests

#[cfg(test)]
mod tests {
    use super::*;
    use crate::docstarts::DocStarts;
    use crate::qlite::Reader;

    fn accepted_paths() -> Option<(PathBuf, PathBuf)> {
        let tok = std::env::var("W78B_TOKENIZER_JSON").unwrap_or_else(|_| {
            "/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json".to_string()
        });
        let cfg = std::env::var("W78B_TOKENIZER_CONFIG").unwrap_or_else(|_| {
            "/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json".to_string()
        });
        if Path::new(&tok).exists() && Path::new(&cfg).exists() {
            Some((PathBuf::from(tok), PathBuf::from(cfg)))
        } else {
            None
        }
    }

    fn accepted_a3_manifest() -> PathBuf {
        PathBuf::from(std::env::var("W78B_A3_MANIFEST").unwrap_or_else(|_| {
            "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tokenizer_sidecar_a3/manifest.json".to_string()
        }))
    }

    fn accepted_a10_manifest() -> PathBuf {
        PathBuf::from(
            "/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tokenizer_sidecar_a10/manifest.json",
        )
    }

    fn path_string(path: &Path) -> String {
        path.to_string_lossy().into_owned()
    }

    fn synthetic_identity(tok_json: &Path, tok_cfg: &Path) -> TokenizerIdentity {
        TokenizerIdentity {
            tokenizer_json_path: path_string(tok_json),
            tokenizer_sha256: "0".repeat(64),
            tokenizer_bytes: 0,
            tokenizer_config_path: path_string(tok_cfg),
            config_sha256: "0".repeat(64),
            config_bytes: 0,
            vocab_size: VOCAB_SIZE,
            vocab_sha256: "0".repeat(64),
            model_type: "synthetic-test".to_string(),
            implementation: IMPLEMENTATION_NAME.to_string(),
            implementation_version: IMPLEMENTATION_VERSION.to_string(),
            implementation_features: IMPLEMENTATION_FEATURES.to_string(),
            implementation_kind: "synthetic-test".to_string(),
            source_file_sha256: "0".repeat(64),
            source_git_commit: None,
            compiled_artifact_path: String::new(),
            compiled_artifact_sha256: "0".repeat(64),
            compiled_artifact_bytes: 0,
            implementation_sha256: "0".repeat(64),
            special_token_policy: SpecialTokenPolicy::accepted(),
        }
    }

    fn write_test_file(path: &Path, bytes: &[u8]) {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent).expect("create parent");
        }
        std::fs::write(path, bytes).unwrap_or_else(|e| panic!("write {}: {e}", path.display()));
    }

    fn bound_label_paths(bound: &[(String, PathBuf)], label: &str) -> Vec<PathBuf> {
        bound
            .iter()
            .filter(|(l, _)| l == label)
            .map(|(_, p)| p.clone())
            .collect()
    }

    fn assert_bound_inputs_regular_unique(bound: &[(String, PathBuf)]) {
        let mut seen = std::collections::HashSet::new();
        for (label, path) in bound {
            assert!(
                seen.insert(path.clone()),
                "duplicate bound input {label} {}",
                path.display()
            );
            let meta = std::fs::metadata(path)
                .unwrap_or_else(|e| panic!("stat {label} {}: {e}", path.display()));
            assert!(
                meta.is_file(),
                "bound input {label} {} is not a regular file",
                path.display()
            );
        }
    }

    fn assert_bound_input_hashes_unchanged(bound: &[(String, PathBuf)]) {
        let mut pre = BTreeMap::new();
        for (label, path) in bound {
            let (bytes, sha) = sha256_file(path, &format!("bound input {label}")).expect("pre hash");
            pre.insert(path.clone(), (bytes, sha));
        }
        for (label, path) in bound {
            let (bytes, sha) =
                sha256_file(path, &format!("post bound input {label}")).expect("post hash");
            assert_eq!(
                pre.get(path),
                Some(&(bytes, sha)),
                "bound input {label} {} changed during read-only hashing",
                path.display()
            );
        }
    }

    fn fixture_path() -> PathBuf {
        Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("tests/fixtures/w78b_tokenizer_edge_fixtures_v1.json")
    }

    fn hex_decode(s: &str) -> Vec<u8> {
        assert!(s.len() % 2 == 0, "odd hex length");
        (0..s.len())
            .step_by(2)
            .map(|i| u8::from_str_radix(&s[i..i + 2], 16).expect("hex"))
            .collect()
    }

    fn spans_from_flat(v: &Value) -> Vec<TokenByteSpan> {
        let arr = v.as_array().expect("spans array");
        assert!(arr.len() % 2 == 0);
        arr.chunks(2)
            .map(|pair| TokenByteSpan {
                start: pair[0].as_u64().expect("span start"),
                end: pair[1].as_u64().expect("span end"),
            })
            .collect()
    }

    fn load_fixture() -> Value {
        let p = fixture_path();
        let raw = std::fs::read(&p).unwrap_or_else(|e| panic!("read fixture {}: {e}", p.display()));
        serde_json::from_slice(&raw).expect("fixture JSON")
    }

    /// Historical W78B fixture JSON key (read-only test comparison).
    const HISTORICAL_FIXTURE_TERM_KEY: &str = "terminator_count";

    fn run_edge_fixture_suite(fixture: &Value) -> Result<Value> {
        let (tok_path, cfg_path) = accepted_paths()
            .ok_or_else(|| anyhow!("accepted tokenizer/config assets unavailable for fixture suite"))?;
        let builtin = BuiltinTokenizer::open(&tok_path, &cfg_path)?;
        let cases = fixture["content_cases"]
            .as_array()
            .ok_or_else(|| anyhow!("fixture missing content_cases"))?;
        let mut results = Vec::new();
        let mut total_tokens = 0u64;
        let mut total_docs = 0u64;
        for case in cases {
            let name = case["name"].as_str().ok_or_else(|| anyhow!("case name"))?;
            let docs = case["docs"].as_array().ok_or_else(|| anyhow!("case docs"))?;
            let expected_docs = case["expected_docs"]
                .as_array()
                .ok_or_else(|| anyhow!("case expected_docs"))?;
            if docs.len() != expected_docs.len() {
                return Err(anyhow!("case {name}: docs/expected_docs length mismatch"));
            }
            let mut builder = GlobalSequenceBuilder::new();
            let mut first = 0u64;
            for (di, (doc_v, exp_v)) in docs.iter().zip(expected_docs.iter()).enumerate() {
                let hex_s = doc_v["hex"].as_str().ok_or_else(|| anyhow!("doc hex"))?;
                let bytes = hex_decode(hex_s);
                let got = builtin.tokenize_bytes(&bytes)?;
                let expected_ids: Vec<u32> = exp_v["ids"]
                    .as_array()
                    .ok_or_else(|| anyhow!("expected ids"))?
                    .iter()
                    .map(|x| x.as_u64().expect("id") as u32)
                    .collect();
                if got.ids != expected_ids {
                    return Err(anyhow!(
                        "case {name} doc {di}: token IDs differ from frozen reference (got {} want {})",
                        got.ids.len(),
                        expected_ids.len()
                    ));
                }
                let expected_spans = spans_from_flat(&exp_v["byte_spans"]);
                if got.byte_spans != expected_spans {
                    return Err(anyhow!("case {name} doc {di}: byte spans differ from frozen reference"));
                }
                if exp_v["token_count"].as_u64() != Some(got.ids.len() as u64) {
                    return Err(anyhow!("case {name} doc {di}: token_count mismatch"));
                }
                if exp_v["token_index_first"].as_u64() != Some(first) {
                    return Err(anyhow!("case {name} doc {di}: token_index_first mismatch"));
                }
                first += got.ids.len() as u64;
                builder.push_document(&got.ids)?;
                total_tokens += got.ids.len() as u64;
                total_docs += 1;
            }
            let stats = builder.finish();
            if case["separator_count"].as_u64() != Some(stats.separator_count)
                || case[HISTORICAL_FIXTURE_TERM_KEY].as_u64() != Some(stats.global_terminator_count)
                || case["n_symbols"].as_u64() != Some(stats.n_symbols)
                || case["sequence_sha256"].as_str() != Some(stats.sequence_sha256.as_str())
            {
                return Err(anyhow!(
                    "case {name}: SEP/TERM sequence stats differ from frozen reference (got {})",
                    stats.sequence_sha256
                ));
            }
            results.push(json!({
                "name": name,
                "doc_count": stats.doc_count,
                "token_count": stats.token_count,
                "separator_count": stats.separator_count,
                "global_terminator_count": stats.global_terminator_count,
                "n_symbols": stats.n_symbols,
                "sequence_sha256": stats.sequence_sha256,
                "exact_ids_and_spans": true,
            }));
        }
        Ok(json!({
            "schema": "w78b-edge-fixture-suite-result-v1",
            "fixture_path": fixture_path().to_string_lossy(),
            "fixture_sha256": sha256_file(&fixture_path(), "fixture")?.1,
            "content_case_count": cases.len(),
            "content_cases": results,
            "total_docs": total_docs,
            "total_tokens": total_tokens,
        }))
    }

    fn apply_json_pointer_mutation(value: &mut Value, pointer: &str, replacement: &Value) -> Result<()> {
        let tokens: Vec<&str> = pointer.trim_start_matches('/').split('/').collect();
        let mut cur = value;
        for (i, tok) in tokens.iter().enumerate() {
            if i + 1 == tokens.len() {
                let obj = cur
                    .as_object_mut()
                    .ok_or_else(|| anyhow!("pointer {pointer}: parent not object"))?;
                obj.insert((*tok).to_string(), replacement.clone());
                return Ok(());
            }
            cur = cur
                .get_mut(*tok)
                .ok_or_else(|| anyhow!("pointer {pointer}: missing {tok}"))?;
        }
        Ok(())
    }

    fn run_refusal_fixture_suite(fixture: &Value) -> Result<Value> {
        let (tok_path, cfg_path) = accepted_paths()
            .ok_or_else(|| anyhow!("accepted tokenizer/config assets unavailable for refusal suite"))?;
        let builtin = BuiltinTokenizer::open(&tok_path, &cfg_path)?;
        let identity = builtin.identity().clone();
        let mut results = Vec::new();

        // Tokenization refusal cases (invalid UTF-8 bytes): fail closed.
        for case in fixture["tokenize_refusal_cases"]
            .as_array()
            .ok_or_else(|| anyhow!("fixture missing tokenize_refusal_cases"))?
        {
            let name = case["name"].as_str().ok_or_else(|| anyhow!("refusal case name"))?;
            let want_code = case["expected_code"].as_str().ok_or_else(|| anyhow!("expected_code"))?;
            let bytes = hex_decode(case["hex"].as_str().ok_or_else(|| anyhow!("refusal hex"))?);
            let err = builtin
                .tokenize_bytes(&bytes)
                .err()
                .ok_or_else(|| anyhow!("refusal case {name}: invalid bytes were accepted"))?;
            let msg = err.to_string();
            if !msg.starts_with(want_code) {
                return Err(anyhow!(
                    "refusal case {name}: got error {msg:?}, expected code {want_code}"
                ));
            }
            results.push(json!({"name": name, "kind": "tokenize", "expected_code": want_code, "got_code": want_code, "refused": true}));
        }

        // Binding / tokenizer / config refusal cases.
        let expectation_template = fixture["binding_expectation"].clone();
        let tmp = tempfile::tempdir().context("tempdir")?;
        let tok_raw = std::fs::read(&tok_path).context("read tokenizer")?;
        let cfg_raw = std::fs::read(&cfg_path).context("read tokenizer_config")?;
        let tok_json: Value = serde_json::from_slice(&tok_raw).context("parse tokenizer")?;
        let cfg_json: Value = serde_json::from_slice(&cfg_raw).context("parse tokenizer_config")?;

        for case in fixture["binding_refusal_cases"]
            .as_array()
            .ok_or_else(|| anyhow!("fixture missing binding_refusal_cases"))?
        {
            let name = case["name"].as_str().ok_or_else(|| anyhow!("binding case name"))?;
            let want_code = case["expected_code"].as_str().ok_or_else(|| anyhow!("expected_code"))?;
            let kind = case["kind"].as_str().ok_or_else(|| anyhow!("kind"))?;
            let err_msg: String;
            match kind {
                "tokenize_invalid_utf8" => {
                    let bytes = hex_decode(case["hex"].as_str().ok_or_else(|| anyhow!("hex"))?);
                    let err = builtin.tokenize_bytes(&bytes).err().ok_or_else(|| anyhow!("{name}: invalid UTF-8 accepted"))?;
                    err_msg = err.to_string();
                }
                "mutate_config_pointer" => {
                    let mut cfg = cfg_json.clone();
                    apply_json_pointer_mutation(&mut cfg, case["pointer"].as_str().ok_or_else(|| anyhow!("pointer"))?, &case["value"])?;
                    let p = tmp.path().join(format!("cfg_{name}.json"));
                    std::fs::write(&p, serde_json::to_vec(&cfg)?)?;
                    let err = BuiltinTokenizer::open(&tok_path, &p).err().ok_or_else(|| anyhow!("{name}: mutated config accepted"))?;
                    err_msg = err.to_string();
                }
                "mutate_tokenizer_pointer" => {
                    let mut tok = tok_json.clone();
                    apply_json_pointer_mutation(&mut tok, case["pointer"].as_str().ok_or_else(|| anyhow!("pointer"))?, &case["value"])?;
                    let p = tmp.path().join(format!("tok_{name}.json"));
                    std::fs::write(&p, serde_json::to_vec(&tok)?)?;
                    let err = BuiltinTokenizer::open(&p, &cfg_path).err().ok_or_else(|| anyhow!("{name}: mutated tokenizer accepted"))?;
                    err_msg = err.to_string();
                }
                "corrupt_tokenizer_json" => {
                    let p = tmp.path().join(format!("corrupt_tok_{name}.json"));
                    std::fs::write(&p, b"{not valid json")?;
                    let err = BuiltinTokenizer::open(&p, &cfg_path).err().ok_or_else(|| anyhow!("{name}: corrupt tokenizer accepted"))?;
                    err_msg = err.to_string();
                }
                "corrupt_config_json" => {
                    let p = tmp.path().join(format!("corrupt_cfg_{name}.json"));
                    std::fs::write(&p, b"{not valid json")?;
                    let err = BuiltinTokenizer::open(&tok_path, &p).err().ok_or_else(|| anyhow!("{name}: corrupt config accepted"))?;
                    err_msg = err.to_string();
                }
                "tokenizer_hash_mismatch" => {
                    // Valid JSON, same semantics, extra trailing whitespace ->
                    // different bytes/hash; binding vs accepted manifest refuses.
                    let p = tmp.path().join(format!("hash_tok_{name}.json"));
                    let mut bytes = tok_raw.clone();
                    bytes.push(b'\n');
                    std::fs::write(&p, &bytes)?;
                    let other = BuiltinTokenizer::open(&p, &cfg_path)?;
                    let mut manifest = expectation_template.clone();
                    apply_json_pointer_mutation(&mut manifest, case["pointer"].as_str().ok_or_else(|| anyhow!("pointer"))?, &case["value"])?;
                    let err = validate_manifest_tokenizer_binding(other.identity(), &manifest)
                        .err()
                        .ok_or_else(|| anyhow!("{name}: hash mismatch accepted"))?;
                    err_msg = err.to_string();
                }
                "manifest_pointer" => {
                    let mut manifest = expectation_template.clone();
                    apply_json_pointer_mutation(&mut manifest, case["pointer"].as_str().ok_or_else(|| anyhow!("pointer"))?, &case["value"])?;
                    let err = validate_manifest_tokenizer_binding(&identity, &manifest)
                        .err()
                        .ok_or_else(|| anyhow!("{name}: mutated manifest accepted"))?;
                    err_msg = err.to_string();
                }
                "config_hash_mismatch" => {
                    let p = tmp.path().join(format!("hash_cfg_{name}.json"));
                    let mut bytes = cfg_raw.clone();
                    bytes.push(b'\n');
                    std::fs::write(&p, &bytes)?;
                    let other = BuiltinTokenizer::open(&tok_path, &p)?;
                    let err = validate_manifest_tokenizer_binding(other.identity(), &expectation_template)
                        .err()
                        .ok_or_else(|| anyhow!("{name}: config hash mismatch accepted"))?;
                    err_msg = err.to_string();
                }
                "nonlocal_path" => {
                    let bad = Path::new(case["path"].as_str().ok_or_else(|| anyhow!("path"))?);
                    let err = BuiltinTokenizer::open(bad, &cfg_path).err().ok_or_else(|| anyhow!("{name}: nonlocal path accepted"))?;
                    err_msg = err.to_string();
                }
                "missing_tokenizer" => {
                    let bad = tmp.path().join(format!("missing_tok_{name}.json"));
                    let err = BuiltinTokenizer::open(&bad, &cfg_path).err().ok_or_else(|| anyhow!("{name}: missing tokenizer accepted"))?;
                    err_msg = err.to_string();
                }
                other => return Err(anyhow!("unknown binding refusal kind {other}")),
            }
            if !err_msg.starts_with(want_code) {
                return Err(anyhow!(
                    "binding refusal case {name}: got error {err_msg:?}, expected code {want_code}"
                ));
            }
            results.push(json!({
                "name": name,
                "kind": kind,
                "expected_code": want_code,
                "refused": true,
                "exact_code_match": true,
            }));
        }
        Ok(json!({
            "schema": "w78b-binding-refusal-suite-result-v1",
            "count": results.len(),
            "cases": results,
            "all_pass": true,
        }))
    }

    #[test]
    fn implementation_identity_records_pinned_crate_and_hashes() {
        let Some((tok_path, cfg_path)) = accepted_paths() else {
            eprintln!("skip: accepted tokenizer assets unavailable");
            return;
        };
        let builtin = BuiltinTokenizer::open(&tok_path, &cfg_path).expect("open builtin tokenizer");
        let id = builtin.identity();
        assert_eq!(id.implementation, "tokenizers");
        assert_eq!(id.implementation_version, "0.22.2");
        assert_eq!(id.implementation_features, "onig");
        assert_eq!(id.vocab_size, VOCAB_SIZE);
        assert_eq!(id.tokenizer_sha256, "18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300");
        assert_eq!(id.config_sha256, "61ee5d6512841da94f3a8efbea2865d9436d414efaabe900a389741ab2b2537a");
        assert_eq!(id.vocab_sha256, "865b2fe998843435177058318fe61ebac2db3ab2fe15324ebb5c01a6dec9fe85");
        assert_eq!(id.source_file_sha256.len(), 64);
        assert_eq!(id.compiled_artifact_sha256.len(), 64);
        assert_eq!(id.implementation_sha256.len(), 64);
        assert!(id.source_file_sha256.chars().all(|c| c.is_ascii_hexdigit()));
        assert!(id.compiled_artifact_sha256.chars().all(|c| c.is_ascii_hexdigit()));
        assert_eq!(
            id.implementation_sha256,
            implementation_sha256(id),
            "implementation hash must be deterministic from identity fields"
        );
        assert_eq!(id.special_token_policy, SpecialTokenPolicy::accepted());
    }

    #[test]
    fn edge_fixture_suite_matches_frozen_reference_exactly() {
        if accepted_paths().is_none() {
            eprintln!("skip: accepted tokenizer assets unavailable");
            return;
        }
        let fixture = load_fixture();
        let result = run_edge_fixture_suite(&fixture).expect("edge fixture suite");
        assert_eq!(result["content_case_count"].as_u64().unwrap() as usize, fixture["content_cases"].as_array().unwrap().len());
        eprintln!(
            "edge fixture suite PASS: {} cases, {} docs, {} tokens",
            result["content_case_count"], result["total_docs"], result["total_tokens"]
        );
    }

    #[test]
    fn binding_and_refusal_fixture_suite_fails_closed_by_name() {
        if accepted_paths().is_none() {
            eprintln!("skip: accepted tokenizer assets unavailable");
            return;
        }
        let fixture = load_fixture();
        let result = run_refusal_fixture_suite(&fixture).expect("refusal suite");
        assert!(result["count"].as_u64().unwrap() > 0);
        eprintln!("binding/refusal fixture suite PASS: {} cases", result["count"]);
    }

    #[test]
    fn invalid_token_ids_and_sep_term_policy_refused() {
        assert!(validate_content_token_ids(&[0, 1, CONTENT_MAX_ID]).is_ok());
        for bad in [SEP_ID, TERM_ID, VOCAB_SIZE + 1, u32::MAX] {
            let err = validate_content_token_ids(&[1, bad]).unwrap_err().to_string();
            assert!(err.starts_with(REFUSAL_INVALID_TOKEN_ID), "got {err}");
        }
        let mut b = GlobalSequenceBuilder::new();
        b.push_document(&[]).unwrap();
        b.push_document(&[1, 2]).unwrap();
        let s = b.finish();
        assert_eq!(s.doc_count, 2);
        assert_eq!(s.token_count, 2);
        assert_eq!(s.separator_count, 2);
        assert_eq!(s.global_terminator_count, 1);
        assert_eq!(s.n_symbols, 5);
        let mut b = GlobalSequenceBuilder::new();
        let err = b.push_document(&[SEP_ID]).unwrap_err().to_string();
        assert!(err.starts_with(REFUSAL_INVALID_TOKEN_ID));
    }

    #[test]
    fn sample_row_invalid_utf8_and_special_token_looking_text_are_exact() {
        let Some((tok_path, cfg_path)) = accepted_paths() else {
            eprintln!("skip: accepted tokenizer assets unavailable");
            return;
        };
        let builtin = BuiltinTokenizer::open(&tok_path, &cfg_path).expect("open");
        let err = builtin.tokenize_bytes(b"\xff\xfe").unwrap_err().to_string();
        assert!(err.starts_with(REFUSAL_TOKENIZER_POLICY_REFUSED), "{err}");
        let doc = b"a<|endoftext|>b";
        let t = builtin.tokenize_bytes(doc).expect("tokenize special-looking");
        assert_eq!(t.ids.first().copied(), Some(64)); // 'a'
        assert!(t.ids.contains(&EOS_ID)); // ordinary content token, not stripped
        assert_eq!(t.byte_spans.first(), Some(&TokenByteSpan { start: 0, end: 1 }));
        assert_eq!(t.byte_spans.last().map(|s| s.end), Some(doc.len() as u64));
    }

    #[test]
    fn a3_tier1_mode_a_validation_exact_if_assets_present() {
        let Some((tok_path, cfg_path)) = accepted_paths() else {
            eprintln!("skip: accepted tokenizer assets unavailable");
            return;
        };
        let manifest = accepted_a3_manifest();
        if !manifest.exists() {
            eprintln!("skip: A3 Tier-1 manifest unavailable");
            return;
        }
        let m: Value = serde_json::from_slice(&std::fs::read(&manifest).unwrap()).unwrap();
        let container = m["container"]["path"].as_str().unwrap();
        let raw = m["raw_corpus"]["path"].as_str().unwrap();
        let reader = Reader::open(container).map_err(anyhow::Error::msg).expect("SXI2 open");
        let ds = DocStarts::from_container(&reader);
        let corpus_len = std::fs::metadata(raw).unwrap().len();
        let tier1 = Tier1::open(
            manifest.to_str().unwrap(),
            container,
            &reader,
            &ds,
            None,
            Some(raw),
            Some(corpus_len),
        )
        .expect("Tier1::open");
        let builtin = BuiltinTokenizer::open(&tok_path, &cfg_path).expect("open builtin");
        let n_docs = tier1.n_docs();
        let evidence = builtin
            .validate_against_tier1(&manifest, Some(Path::new(raw)), &tier1, |_| Ok(()))
            .expect("mode (a) validation");
        assert_eq!(evidence.doc_count, 2209);
        assert_eq!(evidence.token_count, 833594);
        assert_eq!(evidence.content_bytes, 3_956_451 - 2208);
        assert_eq!(evidence.framing_bytes_validated, 2208);
        assert_eq!(evidence.empty_docs, 0);
        assert!(evidence.last_partial_tail);
        assert_eq!(
            evidence.token_id_stream_sha256_recomputed,
            "90aa05fe59104a73282a5f4f37547d4d31fccc4e08598a40f497eda6e8e47672"
        );
        assert_eq!(
            evidence.boundary_bitvector_sha256_recomputed,
            "a3bf3813d6b2e1e5839600a90bd21c5ef8e50c3410796a4f718019df5a767dfb"
        );
        assert_eq!(
            evidence.token_counts_sha256_recomputed,
            "96af9eec4f83d3172164e00392888939921813e4eb4008f6a413a5ac149447ff"
        );
        assert_eq!(evidence.content_hashes_verified, 2209);
        assert_eq!(evidence.sequence.doc_count, 2209);
        assert_eq!(evidence.sequence.global_terminator_count, 1);
        assert_eq!(evidence.separator_count, 2209);
        assert_eq!(evidence.global_terminator_count, 1);
        assert_eq!(evidence.n_symbols_total, 833594 + 2209 + 1);
        assert!(evidence.no_cross_document_token);
        assert!(evidence.input_hashes.iter().all(|h| h.unchanged));
        assert!(m.pointer("/map/seps").is_none(), "A3 manifest has no nested map.seps");
        let expected_a3_seps =
            std::fs::canonicalize(m.pointer("/map/path").and_then(Value::as_str).unwrap()).unwrap();
        let seps_inputs: Vec<&InputHashCheck> = evidence
            .input_hashes
            .iter()
            .filter(|h| h.label == "seps")
            .collect();
        assert_eq!(seps_inputs.len(), 1, "A3 flat map.path must bind exactly one seps input");
        assert_eq!(PathBuf::from(&seps_inputs[0].path), expected_a3_seps);
        let mut bound_paths = std::collections::HashSet::new();
        for h in &evidence.input_hashes {
            assert!(
                bound_paths.insert(h.path.clone()),
                "duplicate bound input path {}",
                h.path
            );
            assert!(
                std::fs::metadata(&h.path).map(|md| md.is_file()).unwrap_or(false),
                "bound input {} is not a regular file",
                h.path
            );
        }
        assert_eq!(
            evidence.identity.tokenizer_sha256,
            "18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300"
        );
        assert_eq!(
            evidence.identity.vocab_sha256,
            "865b2fe998843435177058318fe61ebac2db3ab2fe15324ebb5c01a6dec9fe85"
        );
        eprintln!(
            "A3 mode (a) PASS: docs={} tokens={} stream_sha={} bits_sha={} seq_sha={} wall={:.3}s rss={}KB",
            evidence.doc_count,
            evidence.token_count,
            evidence.token_id_stream_sha256_recomputed,
            evidence.boundary_bitvector_sha256_recomputed,
            evidence.sequence_sha256,
            evidence.wall_sec,
            evidence.max_rss_kb
        );
    }

    #[test]
    fn manifest_bound_input_paths_bind_a3_flat_seps_and_a10_nested_seps_read_only() {
        let tmp = tempfile::tempdir().context("tempdir").unwrap();
        let root = tmp.path();
        let raw = root.join("raw.bin");
        let tok = root.join("tokenizer.json");
        let cfg = root.join("tokenizer_config.json");
        let container = root.join("container.sxi2");
        let stream = root.join("token_ids.bin");
        let bits = root.join("boundary_bits.bin");
        let a3_seps = root.join("a3_map/seps.bin");
        let docs = root.join("documents.bin");
        let counts = root.join("token_counts.u32");
        let content_sha = root.join("content_sha256.bin");
        let extra = root.join("extra.bin");
        let a10_dir = root.join("pilemap10");
        let a10_seps = a10_dir.join("seps.bin");
        let a10_meta = a10_dir.join("meta.bin");
        for path in [
            &raw, &tok, &cfg, &container, &stream, &bits, &a3_seps, &docs, &counts,
            &content_sha, &extra, &a10_seps, &a10_meta,
        ] {
            write_test_file(path, path.to_string_lossy().as_bytes());
        }
        let manifest_a3 = root.join("a3_manifest.json");
        let manifest_a10 = root.join("a10_manifest.json");
        write_test_file(&manifest_a3, b"{}");
        write_test_file(&manifest_a10, b"{}");
        let identity = synthetic_identity(&tok, &cfg);

        let a3_root = json!({
            "container": {"path": path_string(&container)},
            "raw_corpus": {"path": path_string(&raw)},
            "tokenizer": {"path": path_string(&tok)},
            "token_id_stream": {"path": path_string(&stream)},
            "boundary_bitvector": {"path": path_string(&bits)},
            "map": {"path": path_string(&a3_seps)},
            "per_document": {"file": path_string(&docs)},
            "files": {
                "documents": {"path": path_string(&docs)},
                "external_docid_map": {"path": path_string(&extra)},
                "token_id_stream": {"path": path_string(&stream)},
            },
        });
        let a3_bound = collect_bound_input_paths(&a3_root, &manifest_a3, &identity, &raw)
            .expect("A3 bound inputs");
        assert_eq!(
            bound_label_paths(&a3_bound, "seps"),
            vec![std::fs::canonicalize(&a3_seps).unwrap()]
        );
        assert!(bound_label_paths(&a3_bound, "meta").is_empty());
        assert_bound_inputs_regular_unique(&a3_bound);
        assert_bound_input_hashes_unchanged(&a3_bound);

        let a10_root = json!({
            "container": {"path": path_string(&container)},
            "raw_corpus": {"path": path_string(&raw)},
            "tokenizer": {"path": path_string(&tok)},
            "token_id_stream": {"path": path_string(&stream)},
            "boundary_bitvector": {"path": path_string(&bits)},
            "map": {
                "path": path_string(&a10_dir),
                "seps": {"path": path_string(&a10_seps)},
                "meta": {"path": path_string(&a10_meta)},
            },
            "per_document": {
                "documents_file": path_string(&docs),
                "token_counts_file": path_string(&counts),
                "content_sha256_file": path_string(&content_sha),
            },
            "files": {
                "documents": {"path": path_string(&docs)},
                "content_sha256": {"path": path_string(&content_sha)},
                "token_counts": {"path": path_string(&counts)},
                "token_id_stream": {"path": path_string(&stream)},
            },
        });
        let a10_bound = collect_bound_input_paths(&a10_root, &manifest_a10, &identity, &raw)
            .expect("A10 bound inputs");
        assert_eq!(
            bound_label_paths(&a10_bound, "seps"),
            vec![std::fs::canonicalize(&a10_seps).unwrap()]
        );
        assert_eq!(
            bound_label_paths(&a10_bound, "meta"),
            vec![std::fs::canonicalize(&a10_meta).unwrap()]
        );
        let a10_dir_canon = std::fs::canonicalize(&a10_dir).unwrap();
        assert!(
            !a10_bound.iter().any(|(_, p)| p == &a10_dir_canon),
            "A10 map.path directory must not be bound as a file input"
        );
        assert_bound_inputs_regular_unique(&a10_bound);
        assert_bound_input_hashes_unchanged(&a10_bound);
    }

    #[test]
    fn manifest_bound_input_paths_fail_closed_on_missing_or_directory_inputs() {
        let tmp = tempfile::tempdir().context("tempdir").unwrap();
        let root = tmp.path();
        let raw = root.join("raw.bin");
        let tok = root.join("tokenizer.json");
        let cfg = root.join("tokenizer_config.json");
        let container = root.join("container.sxi2");
        let stream = root.join("token_ids.bin");
        let bits = root.join("boundary_bits.bin");
        let map_dir = root.join("pilemap10");
        let seps = map_dir.join("seps.bin");
        let meta = map_dir.join("meta.bin");
        for path in [&raw, &tok, &cfg, &container, &stream, &bits, &seps, &meta] {
            write_test_file(path, path.to_string_lossy().as_bytes());
        }
        let manifest = root.join("manifest.json");
        write_test_file(&manifest, b"{}");
        let identity = synthetic_identity(&tok, &cfg);
        let base = |map: Value| {
            json!({
                "container": {"path": path_string(&container)},
                "raw_corpus": {"path": path_string(&raw)},
                "tokenizer": {"path": path_string(&tok)},
                "token_id_stream": {"path": path_string(&stream)},
                "boundary_bitvector": {"path": path_string(&bits)},
                "map": map,
                "per_document": {},
                "files": {},
            })
        };

        let flat_dir = base(json!({"path": path_string(&map_dir)}));
        let err = collect_bound_input_paths(&flat_dir, &manifest, &identity, &raw)
            .unwrap_err()
            .to_string();
        assert!(
            err.contains("bound input seps") && err.contains("not a regular file"),
            "{err}"
        );

        let nested_missing_on_disk = base(json!({
            "path": path_string(&map_dir),
            "seps": {"path": path_string(&map_dir.join("missing_seps.bin"))},
            "meta": {"path": path_string(&meta)},
        }));
        let err = collect_bound_input_paths(&nested_missing_on_disk, &manifest, &identity, &raw)
            .unwrap_err()
            .to_string();
        assert!(
            err.contains("bound input seps") && err.contains("resolve"),
            "{err}"
        );

        let nested_path_missing = base(json!({
            "path": path_string(&map_dir),
            "seps": {},
            "meta": {"path": path_string(&meta)},
        }));
        let err = collect_bound_input_paths(&nested_path_missing, &manifest, &identity, &raw)
            .unwrap_err()
            .to_string();
        assert!(
            err.starts_with(REFUSAL_TOKENIZER_POLICY_REFUSED)
                && err.contains("/map/seps/path missing"),
            "{err}"
        );

        let nested_dir = base(json!({
            "path": path_string(&map_dir),
            "seps": {"path": path_string(&map_dir)},
            "meta": {"path": path_string(&meta)},
        }));
        let err = collect_bound_input_paths(&nested_dir, &manifest, &identity, &raw)
            .unwrap_err()
            .to_string();
        assert!(
            err.contains("bound input seps") && err.contains("not a regular file"),
            "{err}"
        );
    }

    #[test]
    fn a10_manifest_bound_input_paths_preflight_if_assets_present() {
        let Some((tok_path, cfg_path)) = accepted_paths() else {
            eprintln!("skip: accepted tokenizer assets unavailable");
            return;
        };
        let manifest = accepted_a10_manifest();
        if !manifest.exists() {
            eprintln!("skip: A10 Tier-1 manifest unavailable");
            return;
        }
        let root: Value =
            serde_json::from_slice(&std::fs::read(&manifest).unwrap()).expect("A10 manifest JSON");
        let raw_path = PathBuf::from(
            root.pointer("/raw_corpus/path")
                .and_then(Value::as_str)
                .expect("raw_corpus.path"),
        );
        let identity = synthetic_identity(&tok_path, &cfg_path);
        let bound = collect_bound_input_paths(&root, &manifest, &identity, &raw_path)
            .expect("A10 bound inputs");
        let seps_expected = std::fs::canonicalize(
            root.pointer("/map/seps/path")
                .and_then(Value::as_str)
                .expect("map.seps.path"),
        )
        .unwrap();
        let meta_expected = std::fs::canonicalize(
            root.pointer("/map/meta/path")
                .and_then(Value::as_str)
                .expect("map.meta.path"),
        )
        .unwrap();
        let map_dir = std::fs::canonicalize(
            root.pointer("/map/path")
                .and_then(Value::as_str)
                .expect("map.path"),
        )
        .unwrap();
        assert_eq!(bound_label_paths(&bound, "seps"), vec![seps_expected.clone()]);
        assert_eq!(bound_label_paths(&bound, "meta"), vec![meta_expected.clone()]);
        assert!(
            !bound.iter().any(|(_, p)| p == &map_dir),
            "A10 map.path directory must not be a bound file input"
        );
        assert_bound_inputs_regular_unique(&bound);
        let (seps_bytes, seps_sha) =
            sha256_file(&seps_expected, "bound input seps").expect("hash A10 seps.bin");
        assert_eq!(
            seps_sha,
            root.pointer("/map/seps/sha256").and_then(Value::as_str).unwrap()
        );
        assert_eq!(
            seps_bytes,
            root.pointer("/map/seps/bytes").and_then(Value::as_u64).unwrap()
        );
        let (meta_bytes, meta_sha) =
            sha256_file(&meta_expected, "bound input meta").expect("hash A10 meta.bin");
        assert_eq!(
            meta_sha,
            root.pointer("/map/meta/sha256").and_then(Value::as_str).unwrap()
        );
        assert_eq!(
            meta_bytes,
            root.pointer("/map/meta/bytes").and_then(Value::as_u64).unwrap()
        );
    }

    #[test]
    fn w78b_evidence_report_when_requested() {
        let Ok(out_path) = std::env::var("W78B_EVIDENCE_OUT") else {
            return;
        };
        let Some((tok_path, cfg_path)) = accepted_paths() else {
            panic!("accepted tokenizer assets unavailable for evidence report");
        };
        let fixture = load_fixture();
        let total_t0 = Instant::now();
        let (u0, s0, _) = rusage_self();
        let builtin = BuiltinTokenizer::open(&tok_path, &cfg_path).expect("open builtin");
        let open_wall = total_t0.elapsed().as_secs_f64();
        let edge = run_edge_fixture_suite(&fixture).expect("edge fixture suite");
        let refusal = run_refusal_fixture_suite(&fixture).expect("refusal suite");

        let manifest = accepted_a3_manifest();
        assert!(
            manifest.exists(),
            "A3 Tier-1 manifest missing; evidence report requires accepted local assets"
        );
        let m: Value = serde_json::from_slice(&std::fs::read(&manifest).unwrap()).unwrap();
        let container = m["container"]["path"].as_str().unwrap();
        let raw = m["raw_corpus"]["path"].as_str().unwrap();
        let reader = Reader::open(container).map_err(anyhow::Error::msg).expect("SXI2 open");
        let ds = DocStarts::from_container(&reader);
        let corpus_len = std::fs::metadata(raw).unwrap().len();
        let tier1 = Tier1::open(
            manifest.to_str().unwrap(),
            container,
            &reader,
            &ds,
            None,
            Some(raw),
            Some(corpus_len),
        )
        .expect("Tier1::open");
        let n_docs = tier1.n_docs();
        let a3_evidence = builtin
            .validate_against_tier1(&manifest, Some(Path::new(raw)), &tier1, |_| Ok(()))
            .expect("A3 mode (a) validation");
        let (u1, s1, max_rss_kb) = rusage_self();
        let report = json!({
            "schema": "w78b-tokenizer-evidence-report-v1",
            "implementation_identity": builtin.identity().to_json(),
            "edge_fixture_suite": edge,
            "binding_refusal_suite": refusal,
            "a3_mode_a_validation": a3_evidence.to_json(),
            "timings": {
                "open_wall_sec": open_wall,
                "total_wall_sec": total_t0.elapsed().as_secs_f64(),
                "total_cpu_user_sec": (u1 - u0).max(0.0),
                "total_cpu_sys_sec": (s1 - s0).max(0.0),
                "max_rss_kb": max_rss_kb,
            },
        });
        std::fs::write(&out_path, serde_json::to_vec_pretty(&report).unwrap())
            .unwrap_or_else(|e| panic!("write evidence {out_path}: {e}"));
        eprintln!("wrote evidence report {out_path}");
    }

    #[test]
    fn packed17_hasher_block_staging_matches_bytewise_stream_digest() {
        // Reference: emit the 17-bit LSB-first byte stream one sha256 update
        // per byte, exactly the accepted Tier-1 encoding.
        let ids: Vec<u32> = (0..1000u32)
            .map(|i| match i % 7 {
                0 => 0,
                1 => CONTENT_MAX_ID,
                2 => 42,
                _ => (i * 7919) % VOCAB_SIZE,
            })
            .collect();
        let mut hasher = Packed17BitHasher::new();
        for &id in &ids {
            hasher.push(id).unwrap();
        }
        let got = hasher.finish();
        let mut h = Sha256::new();
        let mut acc: u64 = 0;
        let mut bits: u32 = 0;
        for &id in &ids {
            acc |= u64::from(id) << bits;
            bits += TOKEN_WIDTH_BITS;
            while bits >= 8 {
                h.update([(acc & 0xff) as u8]);
                acc >>= 8;
                bits -= 8;
            }
        }
        if bits > 0 {
            h.update([(acc & 0xff) as u8]);
        }
        let want = hex(&h.finalize());
        assert_eq!(got, want);
        // Invalid IDs still refuse by name.
        let mut bad = Packed17BitHasher::new();
        let e = bad.push(SEP_ID).unwrap_err().to_string();
        assert!(e.contains(REFUSAL_INVALID_TOKEN_ID), "{e}");
    }

    #[test]
    fn tokenizer_lanes_match_parent_and_each_other_if_assets_present() {
        let Some((tok_path, cfg_path)) = accepted_paths() else {
            eprintln!("skip: accepted tokenizer assets unavailable");
            return;
        };
        let builtin = BuiltinTokenizer::open(&tok_path, &cfg_path).expect("open builtin tokenizer");
        let lane_a = builtin.lane();
        let lane_b = builtin.lane();
        let docs: Vec<&str> = vec![
            "",
            "The quick brown fox jumps over the lazy dog.\n",
            "café — naïve; αβγδ\n",
            "  spaces\t\ttabs and\n\nnewlines ",
            "a '.'.join(str(x) for x in range(10))\n",
        ];
        for doc in docs {
            let parent = builtin.tokenize_bytes(doc.as_bytes()).expect("parent");
            let a = lane_a.tokenize_bytes(doc.as_bytes()).expect("lane a");
            let b = lane_b.tokenize_bytes(doc.as_bytes()).expect("lane b");
            assert_eq!(a.ids, parent.ids, "lane ids diverge from parent");
            assert_eq!(a.byte_spans, parent.byte_spans, "lane spans diverge");
            assert_eq!(b.ids, parent.ids, "second lane ids diverge");
        }
        // Invalid UTF-8 fails closed on a lane with the same named refusal.
        let e = lane_a
            .tokenize_bytes(b"\xff\xfe")
            .unwrap_err()
            .to_string();
        assert!(e.contains(REFUSAL_TOKENIZER_POLICY_REFUSED), "{e}");
    }

    fn xsep_bytes(starts: &[u64], corpus_bytes: u64) -> Vec<u8> {
        let doc_count = starts.len() as u64;
        let anchor_count = doc_count.div_ceil(64);
        let mut out = Vec::new();
        out.extend_from_slice(b"XSEP");
        out.extend_from_slice(&1u32.to_le_bytes());
        out.extend_from_slice(&1u32.to_le_bytes());
        out.extend_from_slice(&64u32.to_le_bytes());
        out.extend_from_slice(&doc_count.to_le_bytes());
        out.extend_from_slice(&corpus_bytes.to_le_bytes());
        out.extend_from_slice(&anchor_count.to_le_bytes());
        out.extend_from_slice(&0u64.to_le_bytes());
        let mut prev = 0u64;
        for &s in starts {
            out.extend_from_slice(&((s - prev) as u32).to_le_bytes());
            prev = s;
        }
        for &s in starts.iter().step_by(64) {
            out.extend_from_slice(&s.to_le_bytes());
        }
        out
    }

    fn xpm1_bytes(rows: &[(u64, u64)], corpus_bytes: u64, partial_tail: bool) -> Vec<u8> {
        let mut out = Vec::new();
        out.extend_from_slice(b"XPM1");
        out.extend_from_slice(&1u32.to_le_bytes());
        out.extend_from_slice(&(rows.len() as u64).to_le_bytes());
        out.extend_from_slice(&corpus_bytes.to_le_bytes());
        out.extend_from_slice(&0u64.to_le_bytes()); // shard_count
        out.extend_from_slice(&0u64.to_le_bytes()); // name_count
        out.extend_from_slice(&0u64.to_le_bytes()); // name_payload
        out.extend_from_slice(&0u64.to_le_bytes()); // shard_payload
        out.extend_from_slice(&34u32.to_le_bytes());
        out.extend_from_slice(&u64::from(partial_tail).to_le_bytes());
        for &(off, len) in rows {
            out.extend_from_slice(&off.to_le_bytes());
            out.extend_from_slice(&len.to_le_bytes());
            out.extend_from_slice(&0u16.to_le_bytes());
            out.extend_from_slice(&0u32.to_le_bytes());
            out.extend_from_slice(&0u64.to_le_bytes());
            out.extend_from_slice(&0u32.to_le_bytes());
        }
        out
    }

    fn prefix_fixture(with_meta: bool, partial_tail: bool) -> (tempfile::TempDir, PathBuf, PathBuf) {
        let dir = tempfile::tempdir().unwrap();
        let raw = dir.path().join("raw");
        let mut bytes = Vec::new();
        let docs = [b"aaaaa".as_slice(), b"bbbbbbbb", b"ccc", b"dddddd"];
        let mut starts = Vec::new();
        let mut rows = Vec::new();
        for (i, d) in docs.iter().enumerate() {
            starts.push(bytes.len() as u64);
            let off = bytes.len() as u64;
            bytes.extend_from_slice(d);
            rows.push((off, d.len() as u64));
            if i + 1 < docs.len() || partial_tail {
                if i + 1 < docs.len() {
                    bytes.push(SEPARATOR_BYTE);
                }
            }
        }
        // The full pile-style map owns a separator after every document.
        if !partial_tail {
            bytes.push(SEPARATOR_BYTE);
        }
        std::fs::write(&raw, &bytes).unwrap();
        let map = dir.path().join("map");
        std::fs::create_dir_all(&map).unwrap();
        std::fs::write(map.join("seps.bin"), xsep_bytes(&starts, bytes.len() as u64)).unwrap();
        if with_meta {
            std::fs::write(
                map.join("meta.bin"),
                xpm1_bytes(&rows, bytes.len() as u64, partial_tail),
            )
            .unwrap();
        }
        (dir, raw, map)
    }

    #[test]
    fn direct_docs_map_limited_prefix_contract_and_refusals() {
        let (_dir, raw, map) = prefix_fixture(true, false);
        // N cuts inside doc 1 ([6,14)): start<10 => docs 0 and 1; end=10.
        let m = DirectDocsMap::open_limited(&raw, &map, Some(10)).unwrap();
        assert_eq!(m.map_doc_count, 4);
        assert_eq!(m.map_corpus_bytes, 26);
        assert_eq!(m.doc_count, 2);
        assert_eq!(m.text_len, 10);
        assert_eq!(m.content_start, vec![0, 6]);
        assert_eq!(m.content_end, vec![5, 10]);
        assert!(m.last_partial_tail);
        // N == next doc start: doc 0 complete and owns the 0x1E at 5.
        let m = DirectDocsMap::open_limited(&raw, &map, Some(6)).unwrap();
        assert_eq!(m.doc_count, 1);
        assert_eq!(m.content_end, vec![5]);
        assert!(!m.last_partial_tail);
        // N == doc 0 text end: the separator at 5 is outside the prefix.
        let m = DirectDocsMap::open_limited(&raw, &map, Some(5)).unwrap();
        assert_eq!(m.doc_count, 1);
        assert_eq!(m.content_end, vec![5]);
        assert!(m.last_partial_tail);
        // Exact full corpus with a partial_tail=false XPM1 map is accepted
        // only through the limited open.
        let m = DirectDocsMap::open_limited(&raw, &map, Some(26)).unwrap();
        assert_eq!(m.doc_count, 4);
        assert_eq!(m.content_end, vec![5, 14, 18, 25]);
        assert!(!m.last_partial_tail);
        assert!(DirectDocsMap::open(&raw, &map).is_err());

        let e = DirectDocsMap::open_limited(&raw, &map, Some(0)).unwrap_err().to_string();
        assert!(e.contains(REFUSAL_LIMIT_BYTES_REFUSED), "{e}");
        let e = DirectDocsMap::open_limited(&raw, &map, Some(27)).unwrap_err().to_string();
        assert!(e.contains(REFUSAL_LIMIT_BYTES_REFUSED), "{e}");

        // A map covering less than the requested prefix refuses by name.
        let short = _dir.path().join("short_map");
        std::fs::create_dir_all(&short).unwrap();
        std::fs::write(short.join("seps.bin"), xsep_bytes(&[0, 6], 15)).unwrap();
        let e = DirectDocsMap::open_limited(&raw, &short, Some(20)).unwrap_err().to_string();
        assert!(e.contains(REFUSAL_DOCS_MAP_COVERAGE_REFUSED), "{e}");
    }

    #[test]
    fn direct_docs_map_a3_covering_prefix_and_no_read_past_n() {
        let (dir, raw, map) = prefix_fixture(false, false);
        let m = DirectDocsMap::open_limited(&raw, &map, Some(15)).unwrap();
        assert_eq!(m.doc_count, 2);
        assert_eq!(m.content_end, vec![5, 14]);
        assert!(!m.last_partial_tail);
        let m = DirectDocsMap::open_limited(&raw, &map, Some(16)).unwrap();
        assert_eq!(m.doc_count, 3);
        assert_eq!(m.content_end, vec![5, 14, 16]);
        assert!(m.last_partial_tail);
        let m = DirectDocsMap::open_limited(&raw, &map, Some(26)).unwrap();
        assert_eq!(m.doc_count, 4);
        assert_eq!(m.content_end, vec![5, 14, 18, 26]);
        assert!(m.last_partial_tail);

        // Corrupt the framing byte at offset 5: N=5 never reads it, N=6 must fail.
        let mut bytes = std::fs::read(&raw).unwrap();
        bytes[5] = 0x00;
        std::fs::write(&raw, &bytes).unwrap();
        assert!(DirectDocsMap::open_limited(&raw, &map, Some(5)).is_ok());
        let e = DirectDocsMap::open_limited(&raw, &map, Some(6)).unwrap_err().to_string();
        assert!(e.contains(REFUSAL_TOKENIZER_POLICY_REFUSED), "{e}");

        // Corrupt a meta row beyond N: only included rows are inspected.
        let (_d2, raw2, map2) = prefix_fixture(true, false);
        let mpath = map2.join("meta.bin");
        let mut meta = std::fs::read(&mpath).unwrap();
        let row2 = 68 + 34 * 2;
        meta[row2..row2 + 8].copy_from_slice(&999u64.to_le_bytes());
        std::fs::write(&mpath, &meta).unwrap();
        let m = DirectDocsMap::open_limited(&raw2, &map2, Some(10)).unwrap();
        assert_eq!(m.doc_count, 2);
        assert!(DirectDocsMap::open_limited(&raw2, &map2, Some(16)).is_err());
        drop(dir);
    }

    #[test]
    fn direct_docs_map_legacy_exact_open_unchanged() {
        let (_dir, raw, map) = prefix_fixture(true, true);
        let m = DirectDocsMap::open(&raw, &map).unwrap();
        assert_eq!(m.doc_count, 4);
        assert_eq!(m.text_len, 25);
        assert_eq!(m.content_start, vec![0, 6, 15, 19]);
        assert_eq!(m.content_end, vec![5, 14, 18, 25]);
        assert!(m.last_partial_tail);
        assert_eq!(m.separator_count, 3);
    }
}
