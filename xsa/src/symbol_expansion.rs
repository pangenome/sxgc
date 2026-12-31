//! Generic symbol-tape suffix machinery shared by the token-space index path.
//!
//! One integer symbol tape plus a document table and one uniform boundary
//! policy: content symbols `< sigma`, one `SEP` after every document (including
//! empty documents), and one global `TERM` at the complete-corpus end.  The only
//! alphabet parameters are the symbol word width/range and the boundary symbol
//! values; there is no byte-vs-token ordering branch, codec chooser, scale
//! threshold, or direct suffix oracle in the builder.
//!
//! The builder consumes the generic PFP columns produced by the bundled
//! `pfp_parse ids` / `pfp_lift` stages (recursive parse to a trivial `m=1`
//! leaf, seeded leaf inverse, upward lift) and expands the owned dictionary
//! offsets into the full global suffix order by MSD radix prefix refinement on
//! the finite PFP representative window, successor phrase rank and position.

use crate::bounded::{
    charge_s2_lift_scratch, charge_s2_parse_scratch, check_s2_lift_workspace,
    packed_symbol_width, CapProfile, PFP_LIFT_SORT_GRANT_BYTES, PackedTape, PackedTapeWriter, PACKED_HEADER_BYTES,
    POSITION_LEAF_MAX, CAP_PROFILE_DEFAULT, S2_RSS_CREDIT,
    TAIL_RESIDENT_CREDIT_BYTES, TAIL_SCRATCH_CEILING_BYTES,
};
use crate::build_pfp::columns::{IDS_MAGIC, INV_MAGIC, TYPE_MAGIC, HEADER as COL_HEADER, width_for as col_width_for};
use crate::symbol_boundary::{BoundaryPolicy, ByteVirtualEndCodeMap, ByteVirtualEndRawBacking};
use crate::symbol_pfp::{run_pfp_chain_level, ChildParse, PfpChainHost};
use anyhow::{anyhow, bail, ensure, Context, Result};
use sha2::{Digest, Sha256};
use std::collections::VecDeque;
use std::fs::{self, File, OpenOptions};
use std::io::{Read, Seek, Write};
use std::os::unix::fs::FileExt;
use std::os::unix::io::AsRawFd;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::Arc;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::Instant;

pub const PFP_W: u64 = 8;
pub const SA_STRIDE: u64 = 64;
pub const RANK_BLOCK: u64 = 512;
pub const MAX_PFP_LEVELS: u32 = 20;
const PREFIX_CUTOFF: u64 = 64;
const SORT_LEAF: usize = 32;
const PFP_SORT_BYTES: u64 = 1 << 30;
/// Historical 4 GiB scratch floor for small tapes (A3/100 MB).
const PFP_SCRATCH_FLOOR_BYTES: u64 = 1 << 32;
/// `pfp_parse ids` streams the packed lower tape in bounded stripes (no
/// whole-N `u64[n]` decode array) and keeps only the bounded stripe buffers
/// plus the fixed 4 GiB resident ambiguous-tail credit live, independent of
/// `n`; the declared stage credit is the fixed 32 GiB dial.
/// Bounded anonymous controls (cut blocks, cursors, per-worker pages).
const PFP_FIXED_CONTROL_BYTES: u64 = 64 << 20;
/// Historical 2 GiB scratch floor for small-tape `pfp_lift` caps; the scratch
/// `cap` argument itself is the census-charged `charge_s2_lift_scratch`.
const LIFT_FREE_BYTES: u64 = PFP_LIFT_SORT_GRANT_BYTES;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Alphabet {
    pub name: &'static str,
    pub sigma: u32,
    pub content_min: u32,
    pub content_max: u32,
    pub sep_id: u32,
    pub term_id: u32,
    pub levels: u32,
    pub word_bits: u32,
}

pub const TOKEN_ALPHABET: Alphabet = Alphabet {
    name: "token100280",
    sigma: 100_280,
    content_min: 0,
    content_max: 100_277,
    sep_id: 100_278,
    term_id: 100_279,
    levels: 17,
    word_bits: 17,
};

/// Token virtual-END alphabet: public token ID `t` in `0..=100277` is encoded
/// as tape code `t + 1` (`1..=100278`), symbol `0` is the single virtual END,
/// and there is no `SEP` symbol in the ordered tape. `sep_id` is deliberately
/// outside the alphabet because the policy inserts no separator.
pub const TOKEN_VIRTUAL_END_ALPHABET: Alphabet = Alphabet {
    name: "token_virtual_end100279",
    sigma: 100_279,
    content_min: 1,
    content_max: 100_278,
    sep_id: u32::MAX,
    term_id: 0,
    levels: 17,
    word_bits: 17,
};

pub const BYTE_ALPHABET: Alphabet = Alphabet {
    name: "byte256",
    sigma: 256,
    content_min: 0,
    content_max: 253,
    sep_id: 254,
    term_id: 255,
    levels: 8,
    word_bits: 8,
};

/// Generic ordered-record stream schema (GOR v1): one logical record per
/// suffix rank `r = 0..n-1`, delivered in strictly ascending rank order.
pub const GOR_SCHEMA: &str = "xsa-ordered-record-v1";

/// Projection declared to the S3 ordered-record sink.  `need_p`/`need_lcp`
/// select the optional per-row position and adjacent-LCP leaf-spool columns;
/// `prefix_len` optionally adds the first `P` Q-symbol delta column (m20's
/// byte sideband uses `P = 9`).  The minimal projection
/// (`need_p=false, need_lcp=false, prefix_len=0`) writes no new bytes and
/// preserves the aggregate XSTK3 output exactly.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct RecordProjection {
    pub need_p: bool,
    pub need_lcp: bool,
    pub prefix_len: u8,
}

impl RecordProjection {
    /// Aggregate-only XSTK3 projection: no position, LCP or prefix columns.
    pub const XSTK3_MINIMAL: Self = Self {
        need_p: false,
        need_lcp: false,
        prefix_len: 0,
    };
    /// SXI2 per-row `(p, lcp, pred)` projection.
    pub const SXI2: Self = Self {
        need_p: true,
        need_lcp: true,
        prefix_len: 0,
    };

    pub fn is_minimal(&self) -> bool {
        !self.need_p && !self.need_lcp && self.prefix_len == 0
    }

    pub fn any_optional(&self) -> bool {
        !self.is_minimal()
    }

    /// Fail-closed projection validation: LCP and prefix deltas need the
    /// per-row position column, and prefix deltas need the exact LCP column.
    pub fn validate(&self) -> Result<()> {
        ensure!(
            !(self.need_lcp && !self.need_p),
            "ORDERED_RECORD_PROJECTION_INVALID: need_lcp requires need_p"
        );
        ensure!(
            !(self.prefix_len > 0 && !self.need_lcp),
            "ORDERED_RECORD_PROJECTION_INVALID: prefix_len requires need_lcp"
        );
        Ok(())
    }
}

/// One GOR v1 row.  `rank` is explicit for chunk APIs; `p` is a Q position in
/// `0..n`; `lcp` is the exact linear-suffix LCP with rank-1 (`0` at rank 0,
/// bounded by `n - max(p_prev, p)`); `pred` is the engine-alphabet BWT symbol
/// `Q[(p + n - 1) % n]`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct OrderedRow {
    pub rank: u64,
    pub p: u64,
    pub lcp: u64,
    pub pred: u32,
}

/// Ordered-record consumer sink.  `begin` declares the projection; `chunk`
/// receives a contiguous rank interval (rows are strictly increasing and the
/// first row's `rank` equals `first_rank`); `finish` closes the stream only
/// after exact rank/position/LCP validation.
pub trait OrderedRecordSink {
    fn begin(&mut self, n: u64, sigma: u32, projection: RecordProjection) -> Result<()>;
    fn chunk(&mut self, first_rank: u64, rows: &[OrderedRow]) -> Result<()>;
    fn finish(&mut self) -> Result<()>;
}

/// Built-in aggregate XSTK3 sink: the minimal projection is emitted by the
/// existing parallel rank-block merge directly to the packed BWT/SA-sample
/// outputs, so no per-row chunk is delivered.  This marker pins that contract
/// and refuses non-minimal projections.
#[derive(Clone, Copy, Debug, Default)]
pub struct Xstk3EmitSink;

impl OrderedRecordSink for Xstk3EmitSink {
    fn begin(&mut self, _n: u64, _sigma: u32, projection: RecordProjection) -> Result<()> {
        ensure!(
            projection.is_minimal(),
            "ORDERED_RECORD_PROJECTION_INVALID: Xstk3EmitSink requires the minimal projection"
        );
        Ok(())
    }
    fn chunk(&mut self, _first_rank: u64, _rows: &[OrderedRow]) -> Result<()> {
        bail!("ORDERED_RECORD_PROJECTION_INVALID: Xstk3EmitSink consumes aggregate rank-block output only")
    }
    fn finish(&mut self) -> Result<()> {
        Ok(())
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct DocRow {
    pub content_start: u64,
    pub content_end: u64,
    pub sep_pos: u64,
    pub token_first: u64,
    pub token_count: u64,
    pub empty: bool,
}

#[derive(Clone, Debug)]
pub struct SymbolTape {
    pub alphabet: Alphabet,
    /// Declared boundary policy of this tape.
    pub policy: BoundaryPolicy,
    /// In-memory symbol tape (`S` order); empty for the disk-backed product tape.
    pub symbols: Vec<u32>,
    /// In-memory document rows; empty when `spool` is used (product path).
    pub rows: Vec<DocRow>,
    /// Disk-backed global index-order column (`Q.ids`, `XSCIDS01`); product path.
    pub q_column: Option<PathBuf>,
    /// Disk-backed raw Q backing for the byte virtual-END adapter: read-only
    /// raw file plus dense present-byte map and virtual END at `n - 1`; no S/Q copy.
    pub raw_q: Option<ByteVirtualEndRawBacking>,
    /// Disk-backed document-row spool; product path.
    pub spool: Option<crate::bounded::DocsSpool>,
    pub doc_count: u64,
    pub token_count: u64,
    pub symbol_count: u64,
    pub separator_count: u64,
    pub global_terminator_count: u64,
}

impl SymbolTape {
    /// The unique terminal symbol of this tape under its policy.
    pub fn terminal_symbol(&self) -> u32 {
        match self.policy {
            BoundaryPolicy::TokenVirtualEnd { end_id, .. } => end_id,
            BoundaryPolicy::TokenStructural { .. } | BoundaryPolicy::ByteVirtualEnd { .. } => {
                self.alphabet.term_id
            }
        }
    }

    /// Validate the structural token boundary policy over a complete global
    /// tape: content symbols, one `SEP` after every document including empty
    /// documents, and one global `TERM` at the complete-corpus end.
    pub fn from_symbols(
        alphabet: Alphabet,
        symbols: Vec<u32>,
        doc_counts: Option<&[u32]>,
    ) -> Result<Self> {
        let policy = BoundaryPolicy::TokenStructural {
            sep_id: alphabet.sep_id,
            term_id: alphabet.term_id,
        };
        Self::from_symbols_with_policy(alphabet, policy, symbols, doc_counts)
    }

    /// Validate an in-memory tape under an explicit boundary policy.
    pub fn from_symbols_with_policy(
        alphabet: Alphabet,
        policy: BoundaryPolicy,
        symbols: Vec<u32>,
        doc_counts: Option<&[u32]>,
    ) -> Result<Self> {
        match policy {
            BoundaryPolicy::TokenStructural { sep_id, term_id } => {
                ensure!(
                    alphabet.sep_id == sep_id && alphabet.term_id == term_id,
                    "TOKEN_INDEX_SEP_POLICY_INVALID: structural alphabet disagrees with policy"
                );
                ensure!(
                    symbols.len() > 1,
                    "TOKEN_INDEX_GLOBAL_TABLE_INVALID: symbol tape too short"
                );
                let n = symbols.len() as u64;
                ensure!(
                    symbols[n as usize - 1] == alphabet.term_id,
                    "TOKEN_INDEX_TERM_POLICY_INVALID: tape must end with one global TERM"
                );
                let mut rows = Vec::new();
                let mut ds = 0u64;
                let mut token_first = 0u64;
                let mut seps = 0u64;
                let mut terms = 0u64;
                for (p, &v) in symbols.iter().enumerate() {
                    let p = p as u64;
                    if v == alphabet.sep_id {
                        let token_count = p - ds;
                        rows.push(DocRow {
                            content_start: ds,
                            content_end: p,
                            sep_pos: p,
                            token_first,
                            token_count,
                            empty: token_count == 0,
                        });
                        token_first += token_count;
                        seps += 1;
                        ds = p + 1;
                    } else if v == alphabet.term_id {
                        ensure!(
                            p + 1 == n,
                            "TOKEN_INDEX_TERM_POLICY_INVALID: TERM must be the single final symbol"
                        );
                        ensure!(
                            p > 0 && symbols[p as usize - 1] == alphabet.sep_id,
                            "TOKEN_INDEX_TERM_POLICY_INVALID: TERM must follow the final document SEP"
                        );
                        ensure!(
                            ds == p,
                            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: dangling tokens after final SEP before TERM"
                        );
                        terms += 1;
                    } else {
                        ensure!(
                            v >= alphabet.content_min && v <= alphabet.content_max,
                            "TOKEN_INDEX_SEP_POLICY_INVALID: invalid content symbol {v} at {p}"
                        );
                    }
                }
                ensure!(
                    terms == 1,
                    "TOKEN_INDEX_TERM_POLICY_INVALID: expected exactly one global TERM"
                );
                let doc_count = rows.len() as u64;
                ensure!(
                    seps == doc_count,
                    "TOKEN_INDEX_SEP_POLICY_INVALID: separator count must equal document count"
                );
                ensure!(
                    n == token_first + doc_count + 1,
                    "TOKEN_INDEX_GLOBAL_TABLE_INVALID: symbol count != token_count + doc_count + 1"
                );
                if let Some(counts) = doc_counts {
                    ensure!(
                        counts.len() as u64 == doc_count,
                        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: document counts length mismatch"
                    );
                    for (i, (&want, row)) in counts.iter().zip(rows.iter()).enumerate() {
                        ensure!(
                            u64::from(want) == row.token_count,
                            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: document count mismatch at {i}"
                        );
                    }
                }
                Ok(Self {
                    alphabet,
                    policy,
                    symbols,
                    rows,
                    q_column: None,
                    raw_q: None,
                    spool: None,
                    doc_count,
                    token_count: token_first,
                    symbol_count: n,
                    separator_count: seps,
                    global_terminator_count: terms,
                })
            }
            BoundaryPolicy::TokenVirtualEnd {
                end_id,
                content_min,
                content_max,
            } => {
                ensure!(
                    alphabet.term_id == end_id
                        && alphabet.content_min == content_min
                        && alphabet.content_max == content_max
                        && u64::from(content_max) + 1 == u64::from(alphabet.sigma),
                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: alphabet disagrees with virtual-END policy"
                );
                ensure!(
                    !symbols.is_empty(),
                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: symbol tape is empty"
                );
                let n = symbols.len() as u64;
                ensure!(
                    symbols[n as usize - 1] == end_id,
                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: tape must end with one virtual END"
                );
                let mut token_count = 0u64;
                let mut ends = 0u64;
                for (p, &v) in symbols.iter().enumerate() {
                    let p = p as u64;
                    if v == end_id {
                        ensure!(
                            p + 1 == n,
                            "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: virtual END must be the single final symbol"
                        );
                        ends += 1;
                    } else {
                        ensure!(
                            v >= content_min && v <= content_max,
                            "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: non-content symbol {v} at {p}"
                        );
                        token_count += 1;
                    }
                }
                ensure!(
                    ends == 1,
                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: expected exactly one virtual END"
                );
                ensure!(
                    n == token_count + 1,
                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: symbol count != token_count + 1"
                );
                let mut rows = Vec::new();
                let doc_count = match doc_counts {
                    Some(counts) => {
                        let mut at = 0u64;
                        for (d, &cnt) in counts.iter().enumerate() {
                            let end = at
                                .checked_add(u64::from(cnt))
                                .ok_or_else(|| anyhow!("TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: document extent overflow at {d}"))?;
                            rows.push(DocRow {
                                content_start: at,
                                content_end: end,
                                // Virtual document end coordinate: no SEP symbol exists in the tape.
                                sep_pos: end,
                                token_first: at,
                                token_count: u64::from(cnt),
                                empty: cnt == 0,
                            });
                            at = end;
                        }
                        ensure!(
                            at == token_count,
                            "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: document token sum {at} != token_count {token_count}"
                        );
                        counts.len() as u64
                    }
                    None => {
                        ensure!(
                            token_count == 0,
                            "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: virtual-END tape with content tokens needs document counts"
                        );
                        0
                    }
                };
                Ok(Self {
                    alphabet,
                    policy,
                    symbols,
                    rows,
                    q_column: None,
                    raw_q: None,
                    spool: None,
                    doc_count,
                    token_count,
                    symbol_count: n,
                    separator_count: 0,
                    global_terminator_count: 1,
                })
            }
            BoundaryPolicy::ByteVirtualEnd { .. } => {
                bail!("TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: byte virtual-END tapes are built by byte_virtual_end_tape")
            }
        }
    }

    /// Adopt a disk-backed product tape: `Q.ids` column plus document spool.
    /// The boundary policy is validated by one sequential scan of `Q` and the
    /// docs spool accounting; the global TERM is `Q[N-1]`.
    pub fn from_bounded(
        alphabet: Alphabet,
        q_column: PathBuf,
        spool: crate::bounded::DocsSpool,
    ) -> Result<Self> {
        let policy = BoundaryPolicy::TokenStructural {
            sep_id: alphabet.sep_id,
            term_id: alphabet.term_id,
        };
        Self::from_bounded_with_policy(alphabet, policy, q_column, spool)
    }

    /// Adopt a disk-backed tape under an explicit boundary policy.
    pub fn from_bounded_with_policy(
        alphabet: Alphabet,
        policy: BoundaryPolicy,
        q_column: PathBuf,
        spool: crate::bounded::DocsSpool,
    ) -> Result<Self> {
        match policy {
            BoundaryPolicy::TokenStructural { sep_id, term_id } => {
                ensure!(
                    alphabet.sep_id == sep_id && alphabet.term_id == term_id,
                    "TOKEN_INDEX_SEP_POLICY_INVALID: structural alphabet disagrees with policy"
                );
                ensure!(
                    spool.doc_count > 0,
                    "TOKEN_INDEX_GLOBAL_TABLE_INVALID: document spool is empty"
                );
                let n = spool
                    .token_count
                    .checked_add(spool.doc_count)
                    .and_then(|v| v.checked_add(1))
                    .ok_or_else(|| anyhow!("TOKEN_INDEX_GLOBAL_TABLE_INVALID: symbol count overflow"))?;
                let (mut seps, mut terms) = (0u64, 0u64);
                {
                    // Sequential bounded-block validation of the Q column boundary policy.
                    let f = File::open(&q_column).with_context(|| format!("open Q column {}", q_column.display()))?;
                    let mut head = [0u8; COL_HEADER as usize];
                    read_at_full(&f, 0, &mut head)?;
                    ensure!(
                        &head[0..8] == IDS_MAGIC,
                        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad Q column header in {}",
                        q_column.display()
                    );
                    let m = u64::from_le_bytes(head[8..16].try_into().unwrap());
                    let k = u64::from_le_bytes(head[16..24].try_into().unwrap());
                    let w = u64::from_le_bytes(head[24..32].try_into().unwrap());
                    let file_len = f.metadata()?.len();
                    ensure!(
                        (1..=8).contains(&w)
                            && w as u8 == col_width_for(k.saturating_sub(1))
                            && m == n
                            && k == u64::from(alphabet.sigma)
                            && file_len == COL_HEADER + n * w,
                        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad Q column geometry in {}",
                        q_column.display()
                    );
                    let w = w as usize;
                    let block_syms: u64 = 1 << 20;
                    let mut raw = vec![0u8; block_syms as usize * w];
                    let mut at = 0u64;
                    let mut last = 0u64;
                    while at < n {
                        let take = (n - at).min(block_syms);
                        read_at_full(&f, COL_HEADER + at * w as u64, &mut raw[..take as usize * w])?;
                        for chunk in raw[..take as usize * w].chunks_exact(w) {
                            let mut v = 0u64;
                            for (j, &b) in chunk.iter().enumerate() {
                                v |= u64::from(b) << (8 * j);
                            }
                            last = v;
                            if v == u64::from(alphabet.sep_id) {
                                seps += 1;
                            } else if v == u64::from(alphabet.term_id) {
                                terms += 1;
                            } else {
                                ensure!(
                                    v >= u64::from(alphabet.content_min)
                                        && v <= u64::from(alphabet.content_max),
                                    "TOKEN_INDEX_SEP_POLICY_INVALID: invalid content symbol {v} in Q"
                                );
                            }
                        }
                        at += take;
                    }
                    ensure!(
                        last == u64::from(alphabet.term_id),
                        "TOKEN_INDEX_TERM_POLICY_INVALID: Q must end with exactly one global TERM"
                    );
                }
                ensure!(
                    terms == 1,
                    "TOKEN_INDEX_TERM_POLICY_INVALID: expected exactly one global TERM"
                );
                ensure!(
                    seps == spool.doc_count,
                    "TOKEN_INDEX_SEP_POLICY_INVALID: separator count must equal document count"
                );
                let doc_count = spool.doc_count;
                let token_count = spool.token_count;
                Ok(Self {
                    alphabet,
                    policy,
                    symbols: Vec::new(),
                    rows: Vec::new(),
                    q_column: Some(q_column),
                    raw_q: None,
                    spool: Some(spool),
                    doc_count,
                    token_count,
                    symbol_count: n,
                    separator_count: seps,
                    global_terminator_count: terms,
                })
            }
            BoundaryPolicy::TokenVirtualEnd {
                end_id,
                content_min,
                content_max,
            } => {
                ensure!(
                    alphabet.term_id == end_id
                        && alphabet.content_min == content_min
                        && alphabet.content_max == content_max
                        && u64::from(content_max) + 1 == u64::from(alphabet.sigma),
                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: alphabet disagrees with virtual-END policy"
                );
                let doc_count = spool.doc_count;
                let token_count = spool.token_count;
                let n = token_count
                    .checked_add(1)
                    .ok_or_else(|| anyhow!("TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: symbol count overflow"))?;
                // Validate contiguous content-token document ordinals in the spool.
                let mut expect_first = 0u64;
                let mut seen_docs = 0u64;
                spool.for_each_row(|tf, cnt, empty, d| {
                    ensure!(
                        tf == expect_first,
                        "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: document spool row {d} token_first {tf} != {expect_first}"
                    );
                    ensure!(
                        empty == (cnt == 0),
                        "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: document spool row {d} empty flag mismatch"
                    );
                    expect_first = expect_first
                        .checked_add(u64::from(cnt))
                        .ok_or_else(|| anyhow!("TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: document token sum overflow"))?;
                    seen_docs += 1;
                    Ok(())
                })?;
                ensure!(
                    seen_docs == doc_count && expect_first == token_count,
                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: document spool counts disagree with header"
                );
                let mut ends = 0u64;
                let mut content = 0u64;
                {
                    let f = File::open(&q_column).with_context(|| format!("open Q column {}", q_column.display()))?;
                    let mut head = [0u8; COL_HEADER as usize];
                    read_at_full(&f, 0, &mut head)?;
                    ensure!(
                        &head[0..8] == IDS_MAGIC,
                        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad Q column header in {}",
                        q_column.display()
                    );
                    let m = u64::from_le_bytes(head[8..16].try_into().unwrap());
                    let k = u64::from_le_bytes(head[16..24].try_into().unwrap());
                    let w = u64::from_le_bytes(head[24..32].try_into().unwrap());
                    let file_len = f.metadata()?.len();
                    ensure!(
                        (1..=8).contains(&w)
                            && w as u8 == col_width_for(k.saturating_sub(1))
                            && m == n
                            && k == u64::from(alphabet.sigma)
                            && file_len == COL_HEADER + n * w,
                        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad Q column geometry in {}",
                        q_column.display()
                    );
                    let w = w as usize;
                    let block_syms: u64 = 1 << 20;
                    let mut raw = vec![0u8; block_syms as usize * w];
                    let mut at = 0u64;
                    let mut last = 0u64;
                    while at < n {
                        let take = (n - at).min(block_syms);
                        read_at_full(&f, COL_HEADER + at * w as u64, &mut raw[..take as usize * w])?;
                        for (i, chunk) in raw[..take as usize * w].chunks_exact(w).enumerate() {
                            let mut v = 0u64;
                            for (j, &b) in chunk.iter().enumerate() {
                                v |= u64::from(b) << (8 * j);
                            }
                            let idx = at + i as u64;
                            last = v;
                            if v == u64::from(end_id) {
                                ensure!(
                                    idx + 1 == n,
                                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: virtual END must be the single final Q symbol"
                                );
                                ends += 1;
                            } else {
                                ensure!(
                                    v >= u64::from(content_min) && v <= u64::from(content_max),
                                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: non-content symbol {v} in Q at {idx}"
                                );
                                content += 1;
                            }
                        }
                        at += take;
                    }
                    ensure!(
                        last == u64::from(end_id),
                        "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: Q must end with one virtual END"
                    );
                }
                ensure!(
                    ends == 1 && content == token_count,
                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: virtual END frequency {ends} or content frequency {content} mismatch"
                );
                Ok(Self {
                    alphabet,
                    policy,
                    symbols: Vec::new(),
                    rows: Vec::new(),
                    q_column: Some(q_column),
                    raw_q: None,
                    spool: Some(spool),
                    doc_count,
                    token_count,
                    symbol_count: n,
                    separator_count: 0,
                    global_terminator_count: 1,
                })
            }
            BoundaryPolicy::ByteVirtualEnd { .. } => {
                bail!("TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: byte virtual-END tapes are built by byte_virtual_end_tape")
            }
        }
    }

    /// Number of documents in the tape (memory rows or spool).
    pub fn row_count(&self) -> u64 {
        if let Some(sp) = &self.spool {
            sp.doc_count
        } else {
            self.doc_count
        }
    }

    /// Iterate document rows as `(doc_id, token_first, token_count, empty)`.
    pub fn for_each_row<F: FnMut(u64, u64, u32, bool) -> Result<()>>(&self, mut f: F) -> Result<()> {
        if let Some(sp) = &self.spool {
            sp.for_each_row(|tf, cnt, empty, d| f(d, tf, cnt, empty))?;
        } else {
            for (d, r) in self.rows.iter().enumerate() {
                f(d as u64, r.token_first, r.token_count as u32, r.empty)?;
            }
        }
        Ok(())
    }

    /// Load the global index-order tape `Q` into memory (test/small helper; the
    /// product streaming kernels read `Q` from the column file).
    pub fn load_q_symbols(&self) -> Result<Vec<u32>> {
        if let Some(raw) = &self.raw_q {
            ensure!(
                self.q_column.is_none() && self.symbols.is_empty(),
                "SYMBOL_BOUNDARY_INVALID: raw-backed byte tape must not also hold S or a Q column"
            );
            ensure!(
                self.symbol_count == raw.raw_len + 1,
                "SYMBOL_BOUNDARY_INVALID: raw-backed byte tape symbol count mismatch"
            );
            let f = File::open(&raw.raw_path)
                .with_context(|| format!("open raw {}", raw.raw_path.display()))?;
            let len = f.metadata()?.len();
            ensure!(
                len == raw.raw_len,
                "SYMBOL_BOUNDARY_INVALID: raw file {} is {len} bytes, backing says {}",
                raw.raw_path.display(),
                raw.raw_len
            );
            let mut out = Vec::with_capacity(self.symbol_count as usize);
            let mut buf = vec![0u8; 1 << 20];
            let mut off = 0u64;
            while off < raw.raw_len {
                let take = ((raw.raw_len - off) as usize).min(buf.len());
                read_at_full(&f, off, &mut buf[..take])?;
                for &b in &buf[..take] {
                    out.push(raw.map.code_unchecked(b));
                }
                off += take as u64;
            }
            out.push(self.terminal_symbol());
            ensure_q_terminal(self, out.last().copied().unwrap_or(u32::MAX))?;
            return Ok(out);
        }
        if let Some(path) = &self.q_column {
            let bytes = fs::read(path)
                .with_context(|| format!("read Q column {}", path.display()))?;
            ensure!(
                bytes.len() >= COL_HEADER as usize && &bytes[0..8] == IDS_MAGIC,
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad Q column header in {}",
                path.display()
            );
            let m = u64::from_le_bytes(bytes[8..16].try_into().unwrap());
            let k = u64::from_le_bytes(bytes[16..24].try_into().unwrap());
            let w = u64::from_le_bytes(bytes[24..32].try_into().unwrap());
            ensure!(
                (1..=8).contains(&w)
                    && w as u8 == col_width_for(k.saturating_sub(1))
                    && m == self.symbol_count
                    && k == u64::from(self.alphabet.sigma)
                    && bytes.len() as u64 == COL_HEADER + m * w,
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad Q column geometry in {}",
                path.display()
            );
            let mut out = Vec::with_capacity(m as usize);
            for i in 0..m {
                out.push(get_packed(&bytes, i, w as u8) as u32);
            }
            ensure_q_terminal(self, out.last().copied().unwrap_or(u32::MAX))?;
            Ok(out)
        } else {
            Ok(self.index_order_tape())
        }
    }

    /// Global index-order tape `Q = rotate_left(reverse(S), 1)`; the unique
    /// global TERM is Q[N-1].  Test/small-tape helper; the product builder
    /// streams Q into scratch without materialising this vector.
    pub fn index_order_tape(&self) -> Vec<u32> {
        if self.raw_q.is_some() {
            return self
                .load_q_symbols()
                .expect("raw-backed byte tape Q load failed");
        }
        let n = self.symbols.len();
        let mut q = Vec::with_capacity(n);
        for i in (0..n.saturating_sub(1)).rev() {
            q.push(self.symbols[i]);
        }
        q.push(self.terminal_symbol());
        q
    }

    /// Address one global symbol of `S` (in-memory tapes only).
    #[inline]
    pub fn symbol(&self, i: u64) -> Result<u32> {
        ensure!(
            i < self.symbols.len() as u64,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: symbol index {i} outside in-memory tape"
        );
        Ok(self.symbols[i as usize])
    }
}

/// Require the index-order tape `Q` to end at the policy's declared terminal
/// symbol: the structural global TERM or the token virtual END.
fn ensure_q_terminal(tape: &SymbolTape, last: u32) -> Result<()> {
    match tape.policy {
        BoundaryPolicy::TokenVirtualEnd { end_id, .. } => ensure!(
            last == end_id,
            "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: Q must end with one virtual END"
        ),
        BoundaryPolicy::TokenStructural { .. } | BoundaryPolicy::ByteVirtualEnd { .. } => ensure!(
            last == tape.alphabet.term_id,
            "TOKEN_INDEX_TERM_POLICY_INVALID: Q must end with one global TERM"
        ),
    }
    Ok(())
}

// ------------------------------------------------------------------ columns

/// Bounded `pread` filling the whole buffer from `off`.
pub(crate) fn read_at_full(f: &File, mut off: u64, mut buf: &mut [u8]) -> Result<()> {
    use std::os::unix::fs::FileExt;
    while !buf.is_empty() {
        let n = f.read_at(buf, off)?;
        if n == 0 {
            bail!("TOKEN_INDEX_TRUNCATED: short read at {off}");
        }
        off += n as u64;
        buf = &mut buf[n..];
    }
    Ok(())
}

/// Little-endian packed symbol load at a byte offset. Legal column widths
/// (1/2/4/5/8) compile to one fixed-width load; other widths keep the exact
/// byte loop for callers that have not validated a width yet.
#[inline]
fn read_packed_at(bytes: &[u8], at: usize, width: usize) -> u64 {
    match width {
        1 => u64::from(bytes[at]),
        2 => u64::from(u16::from_le_bytes(bytes[at..at + 2].try_into().unwrap())),
        4 => u64::from(u32::from_le_bytes(bytes[at..at + 4].try_into().unwrap())),
        5 => {
            let mut v = [0u8; 8];
            v[..5].copy_from_slice(&bytes[at..at + 5]);
            u64::from_le_bytes(v)
        }
        8 => u64::from_le_bytes(bytes[at..at + 8].try_into().unwrap()),
        w => {
            let mut v = 0u64;
            for j in 0..w {
                v |= u64::from(bytes[at + j]) << (8 * j);
            }
            v
        }
    }
}

fn get_packed(bytes: &[u8], i: u64, width: u8) -> u64 {
    let at = COL_HEADER as usize + i as usize * width as usize;
    read_packed_at(bytes, at, width as usize)
}

fn write_packed(out: &mut Vec<u8>, v: u64, width: u8) {
    for j in 0..width as usize {
        out.push(((v >> (8 * j)) & 0xff) as u8);
    }
}

/// `sha256` over the packed symbol tape as `u32` LE words (the accepted virtual
/// sequence digest), streamed in bounded blocks.
pub fn packed_tape_sequence_sha256(
    tape: &crate::bounded::PackedTape,
) -> Result<[u8; 32]> {
    let mut h = Sha256::new();
    let mut buf = Vec::new();
    let mut at = 0u64;
    while at < tape.n {
        let take = (tape.n - at).min(1 << 20);
        tape.read_block(at, take, &mut buf)?;
        for &s in &buf {
            h.update(s.to_le_bytes());
        }
        at += take;
    }
    Ok(h.finalize().into())
}

/// Stream `Q.ids` directly from the packed `S` tape (`Q = rotate_left(reverse(S), 1)`)
/// into the `XSCIDS01` column format, with a bounded block buffer.
pub fn write_q_ids_from_packed(path: &Path, tape: &crate::bounded::PackedTape, k: u64) -> Result<()> {
    ensure!(
        tape.n > 1,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: tape too short for Q.ids"
    );
    let terminal = tape.sigma.saturating_sub(1) as u32;
    write_q_ids_from_packed_with_term(path, tape, k, terminal)
}

/// Stream `Q.ids` from a packed `S` tape whose final `S` symbol is `terminal`
/// (the structural `TERM` or a virtual END code), reversing `S[0..n-1]` and
/// appending `terminal` exactly as `Q = rotate_left(reverse(S), 1)`.
pub fn write_q_ids_from_packed_with_term(
    path: &Path,
    tape: &crate::bounded::PackedTape,
    k: u64,
    terminal: u32,
) -> Result<()> {
    let width = col_width_for(k.saturating_sub(1));
    let n = tape.n;
    ensure!(n >= 1, "TOKEN_INDEX_GLOBAL_TABLE_INVALID: tape too short for Q.ids");
    let mut head = vec![0u8; COL_HEADER as usize];
    head[0..8].copy_from_slice(IDS_MAGIC);
    head[8..16].copy_from_slice(&n.to_le_bytes());
    head[16..24].copy_from_slice(&k.to_le_bytes());
    head[24..32].copy_from_slice(&(width as u64).to_le_bytes());
    let mut f = File::create(path).with_context(|| format!("create {}", path.display()))?;
    f.write_all(&head)?;
    let mut buf: Vec<u8> = Vec::with_capacity(1 << 20);
    let mut block: Vec<u32> = Vec::new();
    // S positions [0, n-1); Q emits them in reverse, then the declared terminal.
    let mut hi = n - 1;
    while hi > 0 {
        let take = hi.min(1 << 20);
        let lo = hi - take;
        tape.read_block(lo, take, &mut block)?;
        for &s in block.iter().rev() {
            write_packed(&mut buf, u64::from(s), width);
            if buf.len() >= (1 << 20) {
                f.write_all(&buf)?;
                buf.clear();
            }
        }
        hi = lo;
    }
    write_packed(&mut buf, u64::from(terminal), width);
    f.write_all(&buf)?;
    f.flush()?;
    Ok(())
}

/// Stream `Q.ids` (`Q = rotate_left(reverse(S), 1)`) into the existing
/// `XSCIDS01` column format with a bounded write buffer; no `4N` order tape or
/// `8N` `u64` temporary is allocated.
fn write_q_ids_column(path: &Path, tape: &SymbolTape, k: u64) -> Result<()> {
    let width = col_width_for(k.saturating_sub(1));
    let n = tape.symbol_count;
    ensure!(n >= 1, "TOKEN_INDEX_GLOBAL_TABLE_INVALID: tape too short for Q.ids");
    let mut head = vec![0u8; COL_HEADER as usize];
    head[0..8].copy_from_slice(IDS_MAGIC);
    head[8..16].copy_from_slice(&n.to_le_bytes());
    head[16..24].copy_from_slice(&k.to_le_bytes());
    head[24..32].copy_from_slice(&(width as u64).to_le_bytes());
    let mut f = File::create(path).with_context(|| format!("create {}", path.display()))?;
    f.write_all(&head)?;
    let mut buf: Vec<u8> = Vec::with_capacity(1 << 20);
    for i in (0..n - 1).rev() {
        let v = u64::from(tape.symbol(i)?);
        write_packed(&mut buf, v, width);
        if buf.len() >= (1 << 20) {
            f.write_all(&buf)?;
            buf.clear();
        }
    }
    write_packed(&mut buf, u64::from(tape.terminal_symbol()), width);
    f.write_all(&buf)?;
    f.flush()?;
    Ok(())
}

struct IdsColumn {
    m: u64,
    k: u64,
    ids: Vec<u64>,
}

fn read_ids_column(path: &Path) -> Result<IdsColumn> {
    let bytes = fs::read(path).with_context(|| format!("read ids column {}", path.display()))?;
    ensure!(
        bytes.len() >= COL_HEADER as usize && &bytes[0..8] == IDS_MAGIC,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad compact PFP ids header in {}",
        path.display()
    );
    let m = u64::from_le_bytes(bytes[8..16].try_into().unwrap());
    let k = u64::from_le_bytes(bytes[16..24].try_into().unwrap());
    let w = u64::from_le_bytes(bytes[24..32].try_into().unwrap());
    ensure!(
        (1..=8).contains(&w)
            && w as u8 == col_width_for(k.saturating_sub(1))
            && m > 0
            && k > 0
            && bytes.len() as u64 == 64 + m * w,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad compact PFP ids geometry in {}",
        path.display()
    );
    let mut ids = Vec::with_capacity(m as usize);
    for i in 0..m {
        ids.push(get_packed(&bytes, i, w as u8));
    }
    Ok(IdsColumn { m, k, ids })
}

struct TypeColumn {
    k: u64,
    m: u64,
    n: u64,
    terminal: u64,
    freqs: Vec<u64>,
    strides: Vec<u64>,
}

fn read_type_column(path: &Path) -> Result<TypeColumn> {
    let bytes = fs::read(path).with_context(|| format!("read typemeta {}", path.display()))?;
    ensure!(
        bytes.len() >= COL_HEADER as usize && &bytes[0..8] == TYPE_MAGIC,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad XSCTYP01 header in {}",
        path.display()
    );
    let k = u64::from_le_bytes(bytes[8..16].try_into().unwrap());
    let m = u64::from_le_bytes(bytes[16..24].try_into().unwrap());
    let n = u64::from_le_bytes(bytes[24..32].try_into().unwrap());
    let terminal = u64::from_le_bytes(bytes[32..40].try_into().unwrap());
    let fw = u64::from_le_bytes(bytes[40..48].try_into().unwrap());
    let sw = u64::from_le_bytes(bytes[48..56].try_into().unwrap());
    ensure!(
        k > 0
            && m > 0
            && n > 0
            && terminal < k
            && (1..=8).contains(&fw)
            && (1..=8).contains(&sw)
            && fw as u8 == col_width_for(m)
            && sw as u8 == col_width_for(n)
            && bytes.len() as u64 == 64 + k * (fw + sw),
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad XSCTYP01 geometry in {}",
        path.display()
    );
    let mut freqs = Vec::with_capacity(k as usize);
    let mut strides = Vec::with_capacity(k as usize);
    for i in 0..k {
        let at = 64usize + i as usize * fw as usize;
        let mut v = 0u64;
        for j in 0..fw as usize {
            v |= (bytes[at + j] as u64) << (8 * j);
        }
        freqs.push(v);
    }
    let base = 64usize + k as usize * fw as usize;
    for i in 0..k {
        let at = base + i as usize * sw as usize;
        let mut v = 0u64;
        for j in 0..sw as usize {
            v |= (bytes[at + j] as u64) << (8 * j);
        }
        strides.push(v);
    }
    Ok(TypeColumn {
        k,
        m,
        n,
        terminal,
        freqs,
        strides,
    })
}

struct InverseColumn {
    m: u64,
    ranks: Vec<u64>,
}

fn read_inverse_column(path: &Path) -> Result<InverseColumn> {
    let bytes = fs::read(path).with_context(|| format!("read inverse {}", path.display()))?;
    ensure!(
        bytes.len() >= COL_HEADER as usize && &bytes[0..8] == INV_MAGIC,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad compact PFP inverse header in {}",
        path.display()
    );
    let m = u64::from_le_bytes(bytes[8..16].try_into().unwrap());
    let w = u64::from_le_bytes(bytes[16..24].try_into().unwrap());
    ensure!(
        m > 0
            && (1..=8).contains(&w)
            && w as u8 == col_width_for(m)
            && bytes.len() as u64 == 64 + m * w,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad compact PFP inverse geometry in {}",
        path.display()
    );
    let mut ranks = Vec::with_capacity(m as usize);
    for i in 0..m {
        ranks.push(get_packed(&bytes, i, w as u8));
    }
    Ok(InverseColumn { m, ranks })
}

fn write_seed_inverse(path: &Path) -> Result<()> {
    let mut out = vec![0u8; COL_HEADER as usize];
    out[0..8].copy_from_slice(INV_MAGIC);
    out[8..16].copy_from_slice(&1u64.to_le_bytes());
    out[16..24].copy_from_slice(&1u64.to_le_bytes());
    out.push(1u8);
    fs::write(path, out).with_context(|| format!("write seed inverse {}", path.display()))
}

fn run_tool(bin: &Path, args: &[String], what: &str) -> Result<()> {
    let out = Command::new(bin)
        .args(args)
        .output()
        .with_context(|| format!("run {} {}: spawn failed", what, bin.display()))?;
    if !out.status.success() {
        let tail = String::from_utf8_lossy(&out.stderr);
        let tail: String = tail.chars().rev().take(2000).collect::<String>().chars().rev().collect();
        bail!(
            "TOKEN_SPACE_EXPANSION_STAGE_FAILED: {what} exited {}: {tail}",
            out.status
        );
    }
    // Forward the stage's own charged scratch ledger and tail diagnostics so
    // the build log/receipt carries the authoritative reported numbers.
    if !out.stderr.is_empty() {
        eprint!("{}", String::from_utf8_lossy(&out.stderr));
    }
    Ok(())
}

fn tool_root() -> Result<PathBuf> {
    crate::bundle::resolve().map_err(|e| anyhow!("TOKEN_SPACE_EXPANSION_STAGE_FAILED: bundled tools: {e}"))
}

fn ensure_scratch_dir(path: &Path) -> Result<()> {
    if path.exists() {
        ensure!(
            path.is_dir(),
            "TOKEN_SPACE_EXPANSION_STAGE_FAILED: scratch {} is not a directory",
            path.display()
        );
    } else {
        fs::create_dir_all(path)
            .with_context(|| format!("create scratch dir {}", path.display()))?;
    }
    Ok(())
}

/// Declared S2 naming-workspace grant for one `pfp_parse ids` level over `n`
/// packed lower symbols: the fixed 4 GiB ambiguous-tail resident credit plus
/// the bounded streaming controls.  This is the workspace budget passed to
/// `pfp_parse`; the projection is telemetry, never a fixed refusal cap.
fn pfp_naming_workspace_bytes(_n: u64) -> u64 {
    debug_assert!(TAIL_RESIDENT_CREDIT_BYTES + PFP_FIXED_CONTROL_BYTES <= S2_RSS_CREDIT);
    S2_RSS_CREDIT
}

/// Projected scratch/order-metadata allowance for one `pfp_parse ids` level
/// over `n` packed lower symbols with projected occurrence/dictionary counts
/// (includes the declared 24 GB ambiguous-tail projection term).  Telemetry
/// and physical-fit input only: there is no fixed parse scratch refusal cap.
fn pfp_parse_scratch_bytes(n: u64) -> u64 {
    let (m, k) = crate::bounded::projected_mk(n);
    let ledger = charge_s2_parse_scratch(n, m, k, 100_280);
    ledger.max(PFP_SCRATCH_FLOOR_BYTES)
}

fn pfp_stage_budgets(n: u64) -> (u64, u64) {
    (pfp_naming_workspace_bytes(n), pfp_parse_scratch_bytes(n))
}

/// Run the generic recursive PFP parse/lift chain on `Q` and return the P1
/// `parse.u64`, `typemeta` and lifted `inverse` paths plus level metadata.
pub fn run_pfp_chain(
    tape: &SymbolTape,
    scratch: &Path,
    workers: usize,
) -> Result<(PathBuf, u64)> {
    run_pfp_chain_with_profile(tape, scratch, workers, &CAP_PROFILE_DEFAULT)
}

/// Token front-end host for the shared recursive PFP chain: the L1
/// `pfp_parse ids` is run by `run_pfp_chain_with_profile`; the chain leaf
/// seeds the trivial `m = 1` inverse of the child parse and lifts it.
struct TokenPfpChain<'a> {
    parse_bin: &'a Path,
    lift_bin: &'a Path,
    root: &'a Path,
    workers: u64,
    workers_text: String,
    /// Active lower tape sizes, innermost last; a child parse of size `upper`
    /// becomes the next level's lower size.
    sizes: Vec<u64>,
    last_level: u32,
}

impl<'a> TokenPfpChain<'a> {
    fn run_lift(
        &self,
        lower_level: u32,
        upper_level: u32,
        lower: &Path,
        child_dir: &Path,
        out_inv: &Path,
    ) -> Result<()> {
        // Project the lift scratch allowance from the child census (wire
        // postings + the new packed inverse + header) and derive the workspace
        // grant passed as `memory` from the C++ View/control base formula.  No
        // fixed scratch/RSS refusal cap applies; the binary's own `fits()`
        // checks and the runner's cgroup/RLIMIT controls remain.
        let cc = crate::symbol_pfp::read_pfp_census(&child_dir.join("census"))
            .map_err(anyhow::Error::from)?;
        let lift_charge = charge_s2_lift_scratch(cc.lower, cc.owned);
        let (_lift_base, lift_memory) = check_s2_lift_workspace(
            cc.words,
            cc.upper,
            cc.max_id,
            self.workers,
            &format!("P{upper_level}->P{lower_level}"),
        )?;
        let lift_cap = lift_charge.max(LIFT_FREE_BYTES);
        run_tool(
            self.lift_bin,
            &[
                lower.to_string_lossy().into_owned(),
                child_dir.to_string_lossy().into_owned(),
                out_inv.to_string_lossy().into_owned(),
                self.workers_text.clone(),
                lift_memory.to_string(),
                lift_cap.to_string(),
            ],
            &format!("pfp_lift P{upper_level}->P{lower_level}"),
        )
    }
}

impl<'a> PfpChainHost for TokenPfpChain<'a> {
    type Error = anyhow::Error;
    type Outcome = ();
    type ChildState = ();

    fn adopt_level(&mut self, _level: u32, _tape: &Path, _inverse: &Path) -> Result<Option<()>> {
        Ok(None)
    }

    fn parse_child(&mut self, level: u32, tape: &Path, _inverse: &Path) -> Result<ChildParse> {
        let lower_size = *self.sizes.last().ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_STAGE_FAILED: missing lower tape size")
        })?;
        ensure!(
            level < MAX_PFP_LEVELS,
            "TOKEN_SPACE_EXPANSION_STAGE_FAILED: PFP recursion did not reach a trivial leaf within {MAX_PFP_LEVELS} levels (m={lower_size})"
        );
        let next = self.root.join(format!("l{}", level + 1));
        ensure_scratch_dir(&next)?;
        let (next_workspace, next_scratch) = pfp_stage_budgets(lower_size);
        run_tool(
            self.parse_bin,
            &[
                "ids".into(),
                tape.to_string_lossy().into_owned(),
                next.to_string_lossy().into_owned(),
                self.workers_text.clone(),
                next_workspace.to_string(),
                next_scratch.to_string(),
            ],
            &format!("pfp_parse P{}", level + 1),
        )?;
        let census = crate::symbol_pfp::read_pfp_census(&next.join("census"))
            .map_err(anyhow::Error::from)?;
        ensure!(
            census.is_valid(),
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: invalid PFP census at level {}",
            level + 1
        );
        self.sizes.push(census.upper);
        self.last_level = self.last_level.max(level + 1);
        Ok(ChildParse { census, dir: next })
    }

    fn descend(&mut self, _level: u32, _tape: &Path, child: &ChildParse) -> Result<bool> {
        Ok(child.census.upper > 1)
    }

    fn adopt_child(&mut self, _level: u32, _tape: &Path, _child: &ChildParse) -> Result<Option<()>> {
        Ok(None)
    }

    fn child_done(&mut self, _level: u32, _tape: &Path, _child: &ChildParse, _outcome: ()) -> Result<()> {
        Ok(())
    }

    fn lift(&mut self, level: u32, tape: &Path, inverse: &Path, child: &ChildParse, _state: ()) -> Result<()> {
        self.run_lift(level, level + 1, tape, &child.dir, inverse)?;
        self.sizes.pop();
        Ok(())
    }

    fn leaf(&mut self, level: u32, tape: &Path, inverse: &Path, child: &ChildParse) -> Result<()> {
        // One occurrence at the trivial leaf: seeded inverse rank 1, END rank 0.
        write_seed_inverse(&child.inverse())?;
        self.run_lift(level, level + 1, tape, &child.dir, inverse)?;
        self.sizes.pop();
        Ok(())
    }
}

pub fn run_pfp_chain_with_profile(
    tape: &SymbolTape,
    scratch: &Path,
    workers: usize,
    _profile: &CapProfile,
) -> Result<(PathBuf, u64)> {
    let alphabet = tape.alphabet;
    let n = tape.symbol_count;
    ensure!(
        n >= 1,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: tape too short for suffix order"
    );
    ensure!(
        workers >= 1 && workers <= 256,
        "TOKEN_SPACE_EXPANSION_STAGE_FAILED: workers must be 1..=256"
    );
    // Project the parse grants before writing Q.ids or allocating any corpus-
    // proportional temporary; physical free space was checked at S0.
    let (p1_workspace, p1_scratch) = pfp_stage_budgets(n);
    let root = scratch.join("symbol-expansion");
    ensure_scratch_dir(&root)?;
    let l1 = root.join("l1");
    ensure_scratch_dir(&l1)?;

    let tools = tool_root()?;
    let parse_bin = tools.join("pfp_parse");
    let lift_bin = tools.join("pfp_lift");
    let w = workers.to_string();
    // The byte virtual-END adapter feeds pfp_parse directly from the read-only
    // raw file through its dense present-byte map; no Q.ids column is written.
    let p1_args: Vec<String> = if let Some(raw) = &tape.raw_q {
        ensure!(
            tape.q_column.is_none() && tape.symbols.is_empty(),
            "SYMBOL_BOUNDARY_INVALID: raw-backed byte tape must not hold S or a Q column"
        );
        ensure!(
            raw.raw_len + 1 == n,
            "SYMBOL_BOUNDARY_INVALID: raw-backed byte tape symbol count mismatch"
        );
        vec![
            "ids-raw".into(),
            raw.raw_path.to_string_lossy().into_owned(),
            l1.to_string_lossy().into_owned(),
            w.clone(),
            p1_workspace.to_string(),
            p1_scratch.to_string(),
            raw.map.unused_end_byte().to_string(),
        ]
    } else {
        let qids = if let Some(pre) = &tape.q_column {
            // Product path: S1 already streamed Q.ids from the packed tape.
            pre.clone()
        } else {
            let qids = root.join("Q.ids");
            write_q_ids_column(&qids, tape, u64::from(alphabet.sigma))?;
            qids
        };
        vec![
            "ids".into(),
            qids.to_string_lossy().into_owned(),
            l1.to_string_lossy().into_owned(),
            w.clone(),
            p1_workspace.to_string(),
            p1_scratch.to_string(),
        ]
    };
    run_tool(&parse_bin, &p1_args, "pfp_parse P1")?;

    let l1_census = crate::symbol_pfp::read_pfp_census(&l1.join("census"))
        .map_err(anyhow::Error::from)?;
    ensure!(
        l1_census.is_valid(),
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: invalid PFP census at level 1"
    );
    let levels = if l1_census.upper == 1 {
        // One occurrence at the trivial leaf: seeded inverse rank 1, END rank 0.
        write_seed_inverse(&l1.join("inverse"))?;
        1u32
    } else {
        let mut host = TokenPfpChain {
            parse_bin: &parse_bin,
            lift_bin: &lift_bin,
            root: &root,
            workers: workers as u64,
            workers_text: w,
            sizes: vec![l1_census.upper],
            last_level: 1,
        };
        run_pfp_chain_level(&mut host, 1, &l1.join("parse.u64"), &l1.join("inverse"))?;
        host.last_level
    };
    Ok((l1, u64::from(levels)))
}

// -------------------------------------------------------- owned-offset expansion

#[derive(Clone, Copy)]
struct KeyCtx<'a> {
    s: &'a [u32],
    occ_of_pos: &'a [u64],
    occ_start: &'a [u64],
    rep_len: &'a [u64],
    succ: &'a [u64],
}

impl<'a> KeyCtx<'a> {
    #[inline]
    fn win_len(&self, p: u64) -> u64 {
        let occ = self.occ_of_pos[p as usize] as usize;
        self.occ_start[occ] + self.rep_len[occ] - p
    }

    fn cmp_from(&self, p: u64, q: u64, depth: u64) -> std::cmp::Ordering {
        use std::cmp::Ordering;
        if p == q {
            return Ordering::Equal;
        }
        let la = self.win_len(p);
        let lb = self.win_len(q);
        let mn = la.min(lb);
        let mut k = depth;
        while k < mn {
            let a = self.s[(p + k) as usize];
            let b = self.s[(q + k) as usize];
            if a != b {
                return a.cmp(&b);
            }
            k += 1;
        }
        if la != lb {
            return la.cmp(&lb);
        }
        let ia = self.occ_of_pos[p as usize] as usize;
        let ib = self.occ_of_pos[q as usize] as usize;
        let s1 = self.succ[ia];
        let s2 = self.succ[ib];
        if s1 != s2 {
            return s1.cmp(&s2);
        }
        p.cmp(&q)
    }

    fn cmp(&self, p: u64, q: u64) -> std::cmp::Ordering {
        self.cmp_from(p, q, 0)
    }
}

struct RefineWs {
    counts: Vec<u64>,
    touched: Vec<u32>,
    groups: Vec<(u32, usize, usize)>,
    tmp: Vec<u64>,
}

impl RefineWs {
    fn new(sigma: u32) -> Self {
        Self {
            counts: vec![0u64; sigma as usize + 2],
            touched: Vec::new(),
            groups: Vec::new(),
            tmp: Vec::new(),
        }
    }

    fn sort_slice(&mut self, slice: &mut [u64], ctx: &KeyCtx<'_>, sigma: u32) {
        let mut stack: Vec<(usize, usize, u64)> = Vec::new();
        if slice.len() > 1 {
            stack.push((0, slice.len(), 0));
        }
        while let Some((lo, hi, depth)) = stack.pop() {
            let len = hi - lo;
            if len <= 1 {
                continue;
            }
            if len <= SORT_LEAF || depth >= PREFIX_CUTOFF {
                slice[lo..hi].sort_unstable_by(|&a, &b| ctx.cmp(a, b));
                continue;
            }
            let key_of = |p: u64| -> u32 {
                let wl = ctx.win_len(p);
                if depth >= wl {
                    0
                } else {
                    ctx.s[p as usize + depth as usize] + 1
                }
            };
            self.touched.clear();
            for &p in &slice[lo..hi] {
                let k = key_of(p) as usize;
                if self.counts[k] == 0 {
                    self.touched.push(k as u32);
                }
                self.counts[k] += 1;
            }
            self.groups.clear();
            if self.touched.len() == 1 && self.touched[0] == 0 {
                // Every window in this group ended at `depth`: identical window.
                self.counts[0] = 0;
                self.touched.clear();
                slice[lo..hi].sort_unstable_by_key(|&p| {
                    let occ = ctx.occ_of_pos[p as usize] as usize;
                    (ctx.succ[occ], p)
                });
                continue;
            }
            self.touched.sort_unstable();
            let mut start = 0usize;
            for &k in &self.touched {
                let c = self.counts[k as usize] as usize;
                self.counts[k as usize] = start as u64;
                self.groups.push((k, start, c));
                start += c;
            }
            self.tmp.clear();
            self.tmp.resize(len, 0);
            for &p in &slice[lo..hi] {
                let k = key_of(p) as usize;
                let at = self.counts[k] as usize;
                self.tmp[at] = p;
                self.counts[k] += 1;
            }
            slice[lo..hi].copy_from_slice(&self.tmp);
            for &k in &self.touched {
                self.counts[k as usize] = 0;
            }
            // Refine each non-EOF key group further; EOF groups are identical
            // windows and are ordered by successor phrase rank then position.
            for &(k, gs, gc) in &self.groups {
                if gc <= 1 {
                    continue;
                }
                let a = lo + gs;
                let b = a + gc;
                if k == 0 {
                    slice[a..b].sort_unstable_by_key(|&p| {
                        let occ = ctx.occ_of_pos[p as usize] as usize;
                        (ctx.succ[occ], p)
                    });
                } else {
                    stack.push((a, b, depth + 1));
                }
            }
        }
    }
}

#[derive(Clone, Debug)]
pub struct ExpansionStats {
    pub pfp_levels: u64,
    pub parse_l1_m: u64,
    pub parse_l1_k: u64,
    pub owned_distinct_strides: u64,
    pub owned_offsets: u64,
    pub radix_symbol_buckets: u64,
    pub tie_groups_resolved: u64,
    pub expansion_wall_ms: f64,
    pub verification_wall_ms: f64,
    pub s4_wavelet_ms: f64,
    pub s4_decode_ms: f64,
    /// Retained `TOKEN_BUILD_STATS` schema field: the product path builds no
    /// LF extent and runs no LF walk, so this is always zero.
    pub s4_lf_ms: f64,
    /// Exact adjacency-LCP Q comparison calls and Q cache bytes fetched by the
    /// optional GOR projection (zero on the minimal XSTK3 projection).
    pub lcp_calls: u64,
    pub lcp_bytes: u64,
}

/// Expand the level-1 PFP parse/typemeta/lifted-inverse into the full global
/// suffix permutation of `Q` using MSD radix prefix refinement.  No direct
/// suffix oracle or leaf suffix sorter is invoked by the builder.
pub fn expand_owned_offsets(
    tape: &SymbolTape,
    pfp_dir: &Path,
    pfp_levels: u64,
    workers: usize,
) -> Result<(Vec<u64>, ExpansionStats)> {
    let t0 = Instant::now();
    let n = tape.symbol_count;
    // The PFP columns were built over the global index-order tape Q; the owned
    // offsets and window symbols are positions/symbols of that same tape.
    let q_symbols = tape.load_q_symbols()?;
    let symbols = &q_symbols;
    ensure!(
        symbols.len() as u64 == n,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: symbol tape length mismatch"
    );
    let parse = read_ids_column(&pfp_dir.join("parse.u64"))?;
    let ty = read_type_column(&pfp_dir.join("typemeta"))?;
    let pinv = read_inverse_column(&pfp_dir.join("inverse"))?;
    ensure!(
        ty.n == n && ty.m == parse.m && ty.k == parse.k && ty.terminal < ty.k,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: PFP geometry mismatch"
    );
    ensure!(
        pinv.m == parse.m,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: P1 inverse length mismatch"
    );
    // Inverse is a permutation of 1..=m (END rank 0 is unused for phrases).
    {
        let mut seen = vec![false; pinv.m as usize];
        for &r in &pinv.ranks {
            ensure!(
                r >= 1 && r <= pinv.m,
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: inverse rank {r} out of range"
            );
            ensure!(
                !seen[r as usize - 1],
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: inverse rank not a permutation"
            );
            seen[r as usize - 1] = true;
        }
    }
    let mut freq_sum = 0u64;
    let mut owned_distinct = 0u64;
    let mut total_stride = 0u64;
    let mut id_seen = vec![0u64; ty.k as usize];
    for id in 0..ty.k as usize {
        ensure!(
            ty.freqs[id] >= 1 && ty.strides[id] >= 1,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad PFP word census entry"
        );
        freq_sum = freq_sum
            .checked_add(ty.freqs[id])
            .ok_or_else(|| anyhow!("TOKEN_INDEX_GLOBAL_TABLE_INVALID: frequency sum overflow"))?;
        owned_distinct = owned_distinct
            .checked_add(ty.strides[id])
            .ok_or_else(|| anyhow!("TOKEN_INDEX_GLOBAL_TABLE_INVALID: owned stride sum overflow"))?;
        total_stride = total_stride
            .checked_add(
                ty.freqs[id]
                    .checked_mul(ty.strides[id])
                    .ok_or_else(|| anyhow!("TOKEN_INDEX_GLOBAL_TABLE_INVALID: stride product overflow"))?,
            )
            .ok_or_else(|| anyhow!("TOKEN_INDEX_GLOBAL_TABLE_INVALID: total stride overflow"))?;
    }
    ensure!(
        ty.freqs[ty.terminal as usize] == 1,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: repeated terminal word"
    );
    ensure!(
        freq_sum == parse.m,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: word frequency sum mismatch"
    );
    ensure!(
        total_stride == n,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: owned occurrence stride sum mismatch"
    );
    for &id in &parse.ids {
        ensure!(
            id < ty.k,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: parse id outside dictionary"
        );
        id_seen[id as usize] += 1;
    }
    for id in 0..ty.k as usize {
        ensure!(
            id_seen[id] == ty.freqs[id],
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: parse id frequency mismatch"
        );
    }
    let m = parse.m as usize;
    let mut occ_start = vec![0u64; m];
    let mut rep_len = vec![0u64; m];
    let mut succ = vec![0u64; m];
    let mut occ_of_pos = vec![u64::MAX; n as usize];
    let mut pos = 0u64;
    for occ in 0..m {
        let id = parse.ids[occ] as usize;
        let stride = ty.strides[id];
        let terminal = parse.ids[occ] == ty.terminal;
        ensure!(
            terminal == (occ + 1 == m),
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: terminal phrase must be the last occurrence"
        );
        let rl = if terminal { stride } else { stride + PFP_W };
        ensure!(
            pos.checked_add(stride).map(|v| v <= n).unwrap_or(false)
                && pos.checked_add(rl).map(|v| v <= n).unwrap_or(false),
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: occurrence extent overflow"
        );
        occ_start[occ] = pos;
        rep_len[occ] = rl;
        for d in 0..stride {
            let at = (pos + d) as usize;
            ensure!(
                occ_of_pos[at] == u64::MAX,
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: owned-offset overlap"
            );
            occ_of_pos[at] = occ as u64;
        }
        succ[occ] = if occ + 1 < m {
            pinv.ranks[occ + 1]
        } else {
            0
        };
        pos += stride;
    }
    ensure!(
        pos == n,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: owned-offset coverage mismatch"
    );
    ensure!(
        occ_of_pos.iter().all(|&o| o != u64::MAX),
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: uncovered owned offset"
    );

    let sigma = tape.alphabet.sigma;
    let mut sym_count = vec![0u64; sigma as usize];
    for &s in symbols {
        sym_count[s as usize] += 1;
    }
    let mut sym_base = vec![0u64; sigma as usize + 1];
    for s in 0..sigma as usize {
        sym_base[s + 1] = sym_base[s] + sym_count[s];
    }
    ensure!(
        sym_base[sigma as usize] == n,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: symbol bucket sum mismatch"
    );
    let mut order = vec![0u64; n as usize];
    {
        let mut cursor = sym_base[..sigma as usize].to_vec();
        for p in 0..n {
            let s = symbols[p as usize] as usize;
            order[cursor[s] as usize] = p;
            cursor[s] += 1;
        }
    }
    let ctx = KeyCtx {
        s: symbols,
        occ_of_pos: &occ_of_pos,
        occ_start: &occ_start,
        rep_len: &rep_len,
        succ: &succ,
    };
    // Execution-only lexical buckets: contiguous symbol intervals of the one
    // global order; grouping never changes the emitted permutation.
    let mut buckets: Vec<(usize, usize)> = Vec::new();
    let mut nonempty = 0u64;
    for s in 0..sigma as usize {
        let lo = sym_base[s] as usize;
        let hi = sym_base[s + 1] as usize;
        if hi > lo {
            nonempty += 1;
            buckets.push((lo, hi));
        }
    }
    // Split at bucket boundaries into disjoint mutable slices for parallel
    // refinement, then sort each leading-symbol bucket by radix prefix.
    let mut slices: Vec<&mut [u64]> = Vec::with_capacity(buckets.len());
    let mut rest: &mut [u64] = &mut order;
    for &(_lo, hi) in &buckets {
        let len = hi - _lo;
        let (bucket_slice, tail) = rest.split_at_mut(len);
        slices.push(bucket_slice);
        rest = tail;
    }
    debug_assert!(rest.is_empty());
    let pool_workers = workers.max(1).min(slices.len().max(1));
    if pool_workers <= 1 {
        for slice in slices.iter_mut() {
            let mut ws = RefineWs::new(sigma);
            ws.sort_slice(&mut **slice, &ctx, sigma);
        }
    } else {
        let pool = rayon::ThreadPoolBuilder::new()
            .num_threads(pool_workers)
            .build()
            .map_err(|e| {
                anyhow!("TOKEN_SPACE_EXPANSION_STAGE_FAILED: bounded leaf sort pool: {e}")
            })?;
        pool.install(move || {
            use rayon::prelude::*;
            slices.into_par_iter().for_each(|slice| {
                let mut ws = RefineWs::new(sigma);
                ws.sort_slice(slice, &ctx, sigma);
            });
        });
    }
    let expansion_wall_ms = t0.elapsed().as_secs_f64() * 1e3;

    let tv = Instant::now();
    let mut seen = vec![false; n as usize];
    for r in 0..n as usize {
        let p = order[r];
        ensure!(
            p < n && !seen[p as usize],
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: expansion is not a permutation"
        );
        seen[p as usize] = true;
        if r > 0 {
            ensure!(
                ctx.cmp(order[r - 1], p) == std::cmp::Ordering::Less,
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: expansion order not strict at row {r}"
            );
        }
    }
    let verification_wall_ms = tv.elapsed().as_secs_f64() * 1e3;
    let stats = ExpansionStats {
        pfp_levels,
        parse_l1_m: parse.m,
        parse_l1_k: parse.k,
        owned_distinct_strides: owned_distinct,
        owned_offsets: n,
        radix_symbol_buckets: nonempty,
        tie_groups_resolved: 0,
        expansion_wall_ms,
        verification_wall_ms,
        s4_wavelet_ms: 0.0,
        s4_decode_ms: 0.0,
        s4_lf_ms: 0.0,
        lcp_calls: 0,
        lcp_bytes: 0,
    };
    Ok((order, stats))
}

// -------------------------------------------------------------- wavelet matrix

#[derive(Clone, Debug)]
pub struct WaveletGlobal {
    pub n: u64,
    pub sigma: u32,
    pub levels: u32,
    pub zeros: Vec<u64>,
    packed: Vec<Vec<u8>>,
    rb: Vec<Vec<u64>>,
    nbytes: u64,
    nblocks: u64,
}

impl WaveletGlobal {
    #[cfg(test)]
    pub fn build(
        bwt: &[u32],
        alphabet: Alphabet,
        ranges: &[(u64, u64)],
    ) -> Result<(Self, Vec<[u8; 32]>, u64)> {
        let n = bwt.len() as u64;
        ensure!(n > 0, "TOKEN_INDEX_WAVELET_INVALID: empty/invalid BWT length");
        ensure!(
            !ranges.is_empty(),
            "TOKEN_INDEX_WAVELET_INVALID: execution ranges empty"
        );
        let nbytes = (n + 7) / 8;
        let nblocks = (n + RANK_BLOCK - 1) / RANK_BLOCK;
        let levels = alphabet.levels as usize;
        let mut zeros = vec![0u64; levels];
        let mut packed = vec![Vec::new(); levels];
        let mut rb = vec![Vec::new(); levels];
        let mut cur: Vec<u32> = bwt.to_vec();
        let mut next = vec![0u32; bwt.len()];
        let mut zbase_all: Vec<Vec<u64>> = Vec::with_capacity(levels);
        let mut obase_all: Vec<Vec<u64>> = Vec::with_capacity(levels);
        let mut lz_all: Vec<Vec<u64>> = Vec::with_capacity(levels);
        let mut lo_all: Vec<Vec<u64>> = Vec::with_capacity(levels);
        let mut chunks_total = 0u64;
        for lv in 0..levels {
            let bitpos = levels - 1 - lv;
            chunks_total += ranges.len() as u64;
            let mut local_zeros = vec![0u64; ranges.len()];
            let mut total_zeros = 0u64;
            for (c, &(lo, hi)) in ranges.iter().enumerate() {
                let mut z = 0u64;
                for p in lo..hi {
                    if ((cur[p as usize] >> bitpos) & 1u32) == 0 {
                        z += 1;
                    }
                }
                local_zeros[c] = z;
                total_zeros += z;
            }
            let mut zbase = vec![0u64; ranges.len()];
            let mut obase = vec![0u64; ranges.len()];
            let mut lz = vec![0u64; ranges.len()];
            let mut lo_v = vec![0u64; ranges.len()];
            let mut cz = 0u64;
            let mut co = 0u64;
            for (c, &(lo, hi)) in ranges.iter().enumerate() {
                zbase[c] = cz;
                obase[c] = total_zeros + co;
                let rows = hi - lo;
                let z = local_zeros[c];
                lz[c] = z;
                lo_v[c] = rows - z;
                cz += z;
                co += rows - z;
            }
            ensure!(
                cz == total_zeros && co == n - total_zeros,
                "TOKEN_INDEX_WAVELET_INVALID: range carry accounting mismatch"
            );
            zeros[lv] = total_zeros;
            zbase_all.push(zbase.clone());
            obase_all.push(obase.clone());
            lz_all.push(lz.clone());
            lo_all.push(lo_v.clone());
            let padded_len = (((nbytes + 7) / 8) * 8) as usize;
            let mut pk = vec![0u8; padded_len];
            let mut blocks = vec![0u64; nblocks as usize];
            let mut running_ones = 0u64;
            for (c, &(lo, hi)) in ranges.iter().enumerate() {
                let mut z = zbase[c];
                let mut o = obase[c];
                let mut local_z = 0u64;
                let mut local_o = 0u64;
                for p in lo..hi {
                    let sym = cur[p as usize];
                    let bit = (sym >> bitpos) & 1u32;
                    if p % RANK_BLOCK == 0 {
                        let b = (p / RANK_BLOCK) as usize;
                        ensure!(
                            b < blocks.len(),
                            "TOKEN_INDEX_WAVELET_INVALID: rank block overflow"
                        );
                        blocks[b] = running_ones;
                    }
                    if bit != 0 {
                        pk[(p >> 3) as usize] |= 1u8 << (p & 7);
                        next[o as usize] = sym;
                        o += 1;
                        local_o += 1;
                        running_ones += 1;
                    } else {
                        next[z as usize] = sym;
                        z += 1;
                        local_z += 1;
                    }
                }
                ensure!(
                    local_z == local_zeros[c] && local_o == (hi - lo) - local_zeros[c],
                    "TOKEN_INDEX_WAVELET_INVALID: chunk zero/one count mismatch"
                );
            }
            packed[lv] = pk;
            rb[lv] = blocks;
            std::mem::swap(&mut cur, &mut next);
        }
        let mut carry_digests = vec![[0u8; 32]; ranges.len()];
        for c in 0..ranges.len() {
            let mut buf: Vec<u8> = Vec::new();
            buf.extend_from_slice(b"XSTK3-RANGE-CARRY-V3");
            for lv in 0..levels {
                buf.extend_from_slice(&zbase_all[lv][c].to_le_bytes());
                buf.extend_from_slice(&obase_all[lv][c].to_le_bytes());
                buf.extend_from_slice(&lz_all[lv][c].to_le_bytes());
                buf.extend_from_slice(&lo_all[lv][c].to_le_bytes());
            }
            carry_digests[c] = Sha256::digest(&buf).into();
        }
        let w = Self {
            n,
            sigma: alphabet.sigma,
            levels: alphabet.levels,
            zeros,
            packed,
            rb,
            nbytes,
            nblocks,
        };
        let mut bad = 0u64;
        let mut checks = 0u64;
        w.validate_invariants(&mut bad, &mut checks)?;
        ensure!(
            bad == 0,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet invariants failed ({bad} bad)"
        );
        Ok((w, carry_digests, chunks_total))
    }

    pub fn from_member(
        b: &[u8],
        alphabet: Alphabet,
    ) -> Result<Self> {
        ensure!(
            b.len() >= 32,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet member too short"
        );
        ensure!(
            &b[0..8] == b"XGWV3\0\0\0",
            "TOKEN_INDEX_WAVELET_INVALID: bad wavelet magic"
        );
        let ver = u32::from_le_bytes(b[8..12].try_into().unwrap());
        let lv = u32::from_le_bytes(b[12..16].try_into().unwrap());
        let sig = u32::from_le_bytes(b[16..20].try_into().unwrap());
        let rbb = u32::from_le_bytes(b[20..24].try_into().unwrap());
        ensure!(
            ver == 3,
            "TOKEN_INDEX_VERSION_UNSUPPORTED: wavelet member version"
        );
        ensure!(
            lv == alphabet.levels && sig == alphabet.sigma && u64::from(rbb) == RANK_BLOCK,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet schema parameters"
        );
        let n = u64::from_le_bytes(b[24..32].try_into().unwrap());
        ensure!(
            n > 0,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet symbol_count zero"
        );
        let header = 32usize
            .checked_add(8usize.checked_mul(lv as usize).ok_or_else(|| {
                anyhow!("TOKEN_INDEX_WAVELET_INVALID: wavelet header extent overflow")
            })?)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_WAVELET_INVALID: wavelet header extent overflow"))?;
        ensure!(
            b.len() >= header,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet member too short"
        );
        let mut zeros = Vec::with_capacity(lv as usize);
        for i in 0..lv as usize {
            zeros.push(u64::from_le_bytes(
                b[32 + 8 * i..40 + 8 * i].try_into().unwrap(),
            ));
        }
        let nbytes = (n + 7) / 8;
        let nblocks = (n + RANK_BLOCK - 1) / RANK_BLOCK;
        let expected = (header as u64)
            .checked_add(u64::from(lv) * (nbytes + nblocks * 8))
            .ok_or_else(|| anyhow!("TOKEN_INDEX_WAVELET_INVALID: wavelet extent overflow"))?;
        ensure!(
            b.len() as u64 == expected,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet member extent"
        );
        let mut packed = Vec::with_capacity(lv as usize);
        let mut rb = Vec::with_capacity(lv as usize);
        let mut off = header;
        for _ in 0..lv as usize {
            let mut pk = b[off..off + nbytes as usize].to_vec();
            let padded = (((nbytes + 7) / 8) * 8) as usize;
            pk.resize(padded, 0);
            off += nbytes as usize;
            let mut blocks = Vec::with_capacity(nblocks as usize);
            for k in 0..nblocks as usize {
                blocks.push(u64::from_le_bytes(
                    b[off + 8 * k..off + 8 * k + 8].try_into().unwrap(),
                ));
            }
            off += nblocks as usize * 8;
            packed.push(pk);
            rb.push(blocks);
        }
        let w = Self {
            n,
            sigma: sig,
            levels: lv,
            zeros,
            packed,
            rb,
            nbytes,
            nblocks,
        };
        let mut bad = 0u64;
        let mut checks = 0u64;
        w.validate_invariants(&mut bad, &mut checks)?;
        ensure!(
            bad == 0,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet invariants failed ({bad} bad)"
        );
        Ok(w)
    }

    /// Streaming member reader: parse the wavelet member directly from its
    /// container file region into the one retained copy (bounded blocks; no
    /// whole-container buffer and no second wavelet copy).
    pub fn from_file_region(f: &File, off: u64, len: u64, alphabet: Alphabet) -> Result<Self> {
        ensure!(
            len >= 32,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet member too short"
        );
        let mut hdr = [0u8; 32];
        read_at_full(f, off, &mut hdr)?;
        ensure!(
            &hdr[0..8] == b"XGWV3\0\0\0",
            "TOKEN_INDEX_WAVELET_INVALID: bad wavelet magic"
        );
        let ver = u32::from_le_bytes(hdr[8..12].try_into().unwrap());
        let lv = u32::from_le_bytes(hdr[12..16].try_into().unwrap());
        let sig = u32::from_le_bytes(hdr[16..20].try_into().unwrap());
        let rbb = u32::from_le_bytes(hdr[20..24].try_into().unwrap());
        ensure!(
            ver == 3,
            "TOKEN_INDEX_VERSION_UNSUPPORTED: wavelet member version"
        );
        ensure!(
            lv == alphabet.levels && sig == alphabet.sigma && u64::from(rbb) == RANK_BLOCK,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet schema parameters"
        );
        let n = u64::from_le_bytes(hdr[24..32].try_into().unwrap());
        ensure!(
            n > 0,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet symbol_count zero"
        );
        let header = 32u64
            .checked_add(8u64.checked_mul(u64::from(lv)).ok_or_else(|| {
                anyhow!("TOKEN_INDEX_WAVELET_INVALID: wavelet header extent overflow")
            })?)
            .ok_or_else(|| anyhow!("TOKEN_INDEX_WAVELET_INVALID: wavelet header extent overflow"))?;
        ensure!(
            len >= header,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet member too short"
        );
        let mut zeros = Vec::with_capacity(lv as usize);
        for i in 0..lv as usize {
            let mut z = [0u8; 8];
            read_at_full(f, off + 32 + 8 * i as u64, &mut z)?;
            zeros.push(u64::from_le_bytes(z));
        }
        let nbytes = (n + 7) / 8;
        let nblocks = (n + RANK_BLOCK - 1) / RANK_BLOCK;
        let expected = header
            .checked_add(u64::from(lv) * (nbytes + nblocks * 8))
            .ok_or_else(|| anyhow!("TOKEN_INDEX_WAVELET_INVALID: wavelet extent overflow"))?;
        ensure!(
            len == expected,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet member extent"
        );
        let padded = (((nbytes + 7) / 8) * 8) as usize;
        let mut packed = Vec::with_capacity(lv as usize);
        let mut rb = Vec::with_capacity(lv as usize);
        let mut at = off + header;
        let mut raw = vec![0u8; 1 << 20];
        for _ in 0..lv as usize {
            let mut pk = vec![0u8; padded];
            read_at_full(f, at, &mut pk[..nbytes as usize])?;
            at += nbytes;
            let mut blocks = Vec::with_capacity(nblocks as usize);
            let mut left = nblocks * 8;
            while left > 0 {
                let take = left.min(raw.len() as u64) as usize;
                read_at_full(f, at, &mut raw[..take])?;
                for chunk in raw[..take].chunks_exact(8) {
                    blocks.push(u64::from_le_bytes(chunk.try_into().unwrap()));
                }
                at += take as u64;
                left -= take as u64;
            }
            ensure!(
                blocks.len() as u64 == nblocks,
                "TOKEN_INDEX_WAVELET_INVALID: wavelet rank block extent"
            );
            packed.push(pk);
            rb.push(blocks);
        }
        let w = Self {
            n,
            sigma: sig,
            levels: lv,
            zeros,
            packed,
            rb,
            nbytes,
            nblocks,
        };
        let mut bad = 0u64;
        let mut checks = 0u64;
        w.validate_invariants(&mut bad, &mut checks)?;
        ensure!(
            bad == 0,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet invariants failed ({bad} bad)"
        );
        Ok(w)
    }

    pub fn to_member(&self) -> Vec<u8> {
        let header = 32 + 8 * self.levels as usize;
        let mut out = Vec::with_capacity(
            header + self.levels as usize * (self.nbytes as usize + self.nblocks as usize * 8),
        );
        out.extend_from_slice(b"XGWV3\0\0\0");
        out.extend_from_slice(&3u32.to_le_bytes());
        out.extend_from_slice(&self.levels.to_le_bytes());
        out.extend_from_slice(&self.sigma.to_le_bytes());
        out.extend_from_slice(&(RANK_BLOCK as u32).to_le_bytes());
        out.extend_from_slice(&self.n.to_le_bytes());
        for &z in &self.zeros {
            out.extend_from_slice(&z.to_le_bytes());
        }
        for lv in 0..self.levels as usize {
            out.extend_from_slice(&self.packed[lv][..self.nbytes as usize]);
            for &v in &self.rb[lv] {
                out.extend_from_slice(&v.to_le_bytes());
            }
        }
        out
    }

    #[inline]
    fn bit_at_level(&self, lv: usize, idx: u64) -> u8 {
        (self.packed[lv][(idx >> 3) as usize] >> (idx & 7)) & 1
    }

    pub fn rank1(&self, lv: usize, pos: u64, steps: &mut u64) -> u64 {
        *steps += 1;
        if pos == 0 {
            return 0;
        }
        let mut pos = if pos > self.n { self.n } else { pos };
        let mut block = pos >> 9;
        let mut start = block << 9;
        if block >= self.nblocks {
            block = self.nblocks - 1;
            start = block << 9;
        }
        let base = self.rb[lv][block as usize];
        let rem = pos - start;
        if rem == 0 {
            return base;
        }
        let p = &self.packed[lv];
        let w0 = start >> 6;
        let w1 = pos >> 6;
        let mut ones = 0u64;
        for w in w0..w1 {
            let at = (w * 8) as usize;
            let mut v = 0u64;
            for j in 0..8 {
                if at + j < p.len() {
                    v |= (p[at + j] as u64) << (8 * j);
                }
            }
            ones += u64::from(v.count_ones());
        }
        let rem_bits = pos & 63;
        if rem_bits != 0 {
            let at = (w1 * 8) as usize;
            let mut v = 0u64;
            for j in 0..8 {
                if at + j < p.len() {
                    v |= (p[at + j] as u64) << (8 * j);
                }
            }
            let mask = if rem_bits == 64 {
                u64::MAX
            } else {
                (1u64 << rem_bits) - 1
            };
            ones += u64::from((v & mask).count_ones());
        }
        let _ = &mut pos;
        base + ones
    }

    pub fn rank_symbol(&self, sym: u32, pos: u64, steps: &mut u64) -> u64 {
        if pos == 0 || sym >= self.sigma {
            return 0;
        }
        let pos = if pos > self.n { self.n } else { pos };
        let mut l = 0u64;
        let mut r = pos;
        for lv in 0..self.levels as usize {
            let bit = (sym >> (self.levels as usize - 1 - lv)) & 1;
            let ol = self.rank1(lv, l, steps);
            let orr = self.rank1(lv, r, steps);
            if bit != 0 {
                l = self.zeros[lv] + ol;
                r = self.zeros[lv] + orr;
            } else {
                l -= ol;
                r -= orr;
            }
        }
        r - l
    }

    pub fn access(&self, idx: u64, steps: &mut u64) -> u32 {
        let mut pos = idx;
        let mut val = 0u32;
        for lv in 0..self.levels as usize {
            let bit = self.bit_at_level(lv, pos);
            val |= u32::from(bit) << (self.levels as usize - 1 - lv);
            let ones = self.rank1(lv, pos, steps);
            pos = if bit != 0 {
                self.zeros[lv] + ones
            } else {
                pos - ones
            };
        }
        val
    }

    /// Visit every present next-symbol leaf in `[lo,hi)` without building a
    /// BTreeMap.  Same traversal as `histogram`, streaming `(symbol, count)` to
    /// the callback in deterministic tree order (callers must not assume order).
    pub fn visit_histogram<F: FnMut(u32, u64)>(
        &self,
        lo: u64,
        hi: u64,
        steps: &mut u64,
        mut f: F,
    ) {
        if lo >= hi {
            return;
        }
        let mut stack: Vec<(u32, u64, u64, u32)> = vec![(0, lo, hi, 0)];
        while let Some((lv, l, r, val)) = stack.pop() {
            if l >= r {
                continue;
            }
            if lv as usize == self.levels as usize {
                f(val, r - l);
                continue;
            }
            let lv_us = lv as usize;
            let ol = self.rank1(lv_us, l, steps);
            let orr = self.rank1(lv_us, r, steps);
            let zl = l - ol;
            let zr = r - orr;
            let bitpos = self.levels as usize - 1 - lv_us;
            if zr > zl {
                stack.push((lv + 1, zl, zr, val));
            }
            if orr > ol {
                stack.push((
                    lv + 1,
                    self.zeros[lv_us] + ol,
                    self.zeros[lv_us] + orr,
                    val | (1u32 << bitpos),
                ));
            }
        }
    }

    pub fn histogram(&self, lo: u64, hi: u64, steps: &mut u64) -> std::collections::BTreeMap<u32, u64> {
        let mut out = std::collections::BTreeMap::new();
        if lo >= hi {
            return out;
        }
        let mut stack: Vec<(u32, u64, u64, u32)> = vec![(0, lo, hi, 0)];
        while let Some((lv, l, r, val)) = stack.pop() {
            if l >= r {
                continue;
            }
            if lv as usize == self.levels as usize {
                *out.entry(val).or_insert(0) += r - l;
                continue;
            }
            let lv_us = lv as usize;
            let ol = self.rank1(lv_us, l, steps);
            let orr = self.rank1(lv_us, r, steps);
            let zl = l - ol;
            let zr = r - orr;
            let bitpos = self.levels as usize - 1 - lv_us;
            if zr > zl {
                stack.push((lv + 1, zl, zr, val));
            }
            if orr > ol {
                stack.push((
                    lv + 1,
                    self.zeros[lv_us] + ol,
                    self.zeros[lv_us] + orr,
                    val | (1u32 << bitpos),
                ));
            }
        }
        out
    }

    /// Count set bits of one wavelet level in bit range `[start, end)`.
    /// `RANK_BLOCK` is 512 bits (64 bytes), so every block start is 8-byte
    /// aligned and the packed extent is padded to 8-byte words; whole words
    /// are counted with `count_ones` and only the final partial word is masked.
    fn count_ones_range(packed: &[u8], start: u64, end: u64) -> u64 {
        let mut ones = 0u64;
        let mut pos = start;
        while pos + 64 <= end {
            let at = (pos >> 3) as usize;
            let word = u64::from_le_bytes(packed[at..at + 8].try_into().unwrap());
            ones += u64::from(word.count_ones());
            pos += 64;
        }
        if pos < end {
            let at = (pos >> 3) as usize;
            let word = u64::from_le_bytes(packed[at..at + 8].try_into().unwrap());
            let rem = (end - pos) as u32;
            let mask = if rem >= 64 { u64::MAX } else { (1u64 << rem) - 1 };
            ones += u64::from((word & mask).count_ones());
        }
        ones
    }

    pub fn validate_invariants(&self, bad: &mut u64, checks: &mut u64) -> Result<()> {
        *bad = 0;
        *checks = 0;
        for lv in 0..self.levels as usize {
            if self.zeros[lv] > self.n {
                *bad += 1;
                continue;
            }
            let want_padded = (((self.nbytes + 7) / 8) * 8) as usize;
            if self.packed[lv].len() < want_padded {
                *bad += 1;
                continue;
            }
            let mut cum = 0u64;
            for b in 0..self.nblocks {
                if self.rb[lv][b as usize] != cum {
                    *bad += 1;
                }
                let start = b * RANK_BLOCK;
                let end = (start + RANK_BLOCK).min(self.n);
                cum += Self::count_ones_range(&self.packed[lv], start, end);
                *checks += 1;
            }
            if self.zeros[lv] != self.n - cum {
                *bad += 1;
            }
            if self.n % 8 != 0 {
                let mask = !((1u8 << (self.n % 8)) - 1u8);
                if self.packed[lv][self.nbytes as usize - 1] & mask != 0 {
                    *bad += 1;
                }
            }
        }
        Ok(())
    }
}

// ------------------------------------------------- streaming S4 kernels (W126)
//
// The builder streams the global BWT, the 17-level wavelet and the exact
// streaming BWT/wavelet round-trip verification with bounded anonymous memory:
// every large structure is a page-cache-backed scratch extent charged in the
// scratch ledger (never a whole-N in-RAM array).

const S4_BWT_WIDTH_MAX: u8 = 3;

/// Packed symbol width for the internal BWT scratch (`ceil(word_bits/8)` via
/// the sigma range; 1 B for bytes, 3 B for the 17-bit token alphabet).
fn bwt_symbol_width(sigma: u32) -> u8 {
    if sigma <= 0x100 {
        1
    } else if sigma <= 0x10000 {
        2
    } else {
        S4_BWT_WIDTH_MAX
    }
}
const STREAM_IO_BUF: usize = 1 << 20;

/// Bounded page-sized `pread` cache shared by all S3 rayon workers.  The
/// shard mutexes are per block-index stripe (no global lock); the cache holds
/// the whole extent when it is no larger than the declared slot budget and
/// otherwise evicts by direct-mapped block index.  Every slot is charged once
/// in `s3_resident_bytes` (`S3_READER_CACHE_BYTES`) against the S3 credit.
const S3_CACHE_BLOCK_BYTES: usize = 4096;
const S3_CACHE_SHARDS: usize = 256;
const S3_Q_CACHE_SLOTS: usize = 32768;
const S3_CACHE_SLOT_OVERHEAD: u64 = 8;
const S3_READER_CACHE_BYTES: u64 =
    (S3_CACHE_BLOCK_BYTES as u64 + S3_CACHE_SLOT_OVERHEAD) * S3_Q_CACHE_SLOTS as u64;

struct CacheShard {
    tags: Vec<u64>,
    data: Vec<u8>,
}

struct BoundedColumn {
    file: File,
    header: u64,
    width: usize,
    elems: u64,
    elems_per_block: u64,
    slots_per_shard: usize,
    shards: Vec<std::sync::Mutex<CacheShard>>,
}

impl BoundedColumn {
    fn from_file(
        file: File,
        header: u64,
        width: usize,
        elems: u64,
        max_slots: usize,
    ) -> Result<Self> {
        ensure!(
            (1..=8).contains(&width),
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: illegal bounded column width {width}"
        );
        let block_bytes = S3_CACHE_BLOCK_BYTES;
        let elems_per_block = (block_bytes / width) as u64;
        ensure!(
            elems_per_block > 0,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: zero bounded column block capacity"
        );
        let file_blocks = elems.div_ceil(elems_per_block) as usize;
        let total_slots = file_blocks.min(max_slots).max(1);
        let slots_per_shard = total_slots.div_ceil(S3_CACHE_SHARDS).max(1);
        let shards = (0..S3_CACHE_SHARDS)
            .map(|_| {
                std::sync::Mutex::new(CacheShard {
                    tags: vec![u64::MAX; slots_per_shard],
                    data: vec![0u8; slots_per_shard * block_bytes],
                })
            })
            .collect();
        Ok(Self {
            file,
            header,
            width,
            elems,
            elems_per_block,
            slots_per_shard,
            shards,
        })
    }

    fn open(
        path: &Path,
        header: u64,
        width: usize,
        elems: u64,
        max_slots: usize,
    ) -> Result<Self> {
        let file = File::open(path).with_context(|| format!("open {}", path.display()))?;
        Self::from_file(file, header, width, elems, max_slots)
    }

    #[inline]
    fn slot_of(&self, block: u64) -> (usize, usize) {
        let shard = (block as usize) & (S3_CACHE_SHARDS - 1);
        let local = (block as usize) / S3_CACHE_SHARDS;
        (shard, local % self.slots_per_shard)
    }

    #[allow(clippy::too_many_arguments)]
    fn load_block(
        sh: &mut CacheShard,
        file: &File,
        header: u64,
        width: usize,
        elems: u64,
        elems_per_block: u64,
        block_bytes: usize,
        slot: usize,
        block: u64,
    ) -> Result<()> {
        if sh.tags[slot] == block {
            return Ok(());
        }
        let start = block * elems_per_block;
        let nelem = elems.saturating_sub(start).min(elems_per_block) as usize;
        let bytes = nelem * width;
        let base = slot * block_bytes;
        read_at_full(
            file,
            header + start * width as u64,
            &mut sh.data[base..base + bytes],
        )?;
        sh.tags[slot] = block;
        Ok(())
    }

    fn get(&self, i: u64) -> Result<u64> {
        ensure!(
            i < self.elems,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bounded column index {i} outside extent {}",
            self.elems
        );
        let block = i / self.elems_per_block;
        let within = (i % self.elems_per_block) as usize;
        let (shard_idx, slot) = self.slot_of(block);
        let mut guard = self.shards[shard_idx].lock().unwrap();
        let sh = &mut *guard;
        Self::load_block(
            sh,
            &self.file,
            self.header,
            self.width,
            self.elems,
            self.elems_per_block,
            S3_CACHE_BLOCK_BYTES,
            slot,
            block,
        )?;
        let at = slot * S3_CACHE_BLOCK_BYTES + within * self.width;
        Ok(read_packed_at(&sh.data, at, self.width))
    }

    /// Copy one full bounded-column block (loaded through the shared cache)
    /// into a caller-owned `S3_CACHE_BLOCK_BYTES` buffer.  Used by the
    /// sequential per-worker Q cursor so all route blocks share Q page loads
    /// instead of issuing duplicate `pread`s of the same block.
    fn copy_block(&self, block: u64, out: &mut [u8]) -> Result<()> {
        ensure!(
            out.len() >= S3_CACHE_BLOCK_BYTES,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bounded column block buffer too small"
        );
        let start = block * self.elems_per_block;
        ensure!(
            start < self.elems,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bounded column block {block} outside extent {}",
            self.elems
        );
        let (shard_idx, slot) = self.slot_of(block);
        let mut guard = self.shards[shard_idx].lock().unwrap();
        let sh = &mut *guard;
        Self::load_block(
            sh,
            &self.file,
            self.header,
            self.width,
            self.elems,
            self.elems_per_block,
            S3_CACHE_BLOCK_BYTES,
            slot,
            block,
        )?;
        let nelem = self.elems.saturating_sub(start).min(self.elems_per_block) as usize;
        let bytes = nelem * self.width;
        out[..bytes].copy_from_slice(
            &sh.data[slot * S3_CACHE_BLOCK_BYTES..slot * S3_CACHE_BLOCK_BYTES + bytes],
        );
        Ok(())
    }

    fn fill(&self, start: u64, out: &mut [u32]) -> Result<()> {
        ensure!(
            start
                .checked_add(out.len() as u64)
                .map(|end| end <= self.elems)
                .unwrap_or(false),
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bounded column range {start}+{} outside extent {}",
            out.len(),
            self.elems
        );
        let mut done = 0usize;
        while done < out.len() {
            let idx = start + done as u64;
            let block = idx / self.elems_per_block;
            let within = (idx % self.elems_per_block) as usize;
            let take = (out.len() - done).min(self.elems_per_block as usize - within);
            let (shard_idx, slot) = self.slot_of(block);
            let mut guard = self.shards[shard_idx].lock().unwrap();
            let sh = &mut *guard;
            Self::load_block(
                sh,
                &self.file,
                self.header,
                self.width,
                self.elems,
                self.elems_per_block,
                S3_CACHE_BLOCK_BYTES,
                slot,
                block,
            )?;
            let mut at = slot * S3_CACHE_BLOCK_BYTES + within * self.width;
            for j in 0..take {
                out[done + j] = read_packed_at(&sh.data, at, self.width) as u32;
                at += self.width;
            }
            done += take;
        }
        Ok(())
    }
}

/// Fixed raw block cache for [`QSource::Raw`]: direct-mapped slots, bounded
/// independent of raw length; the raw file remains the only text copy.
struct RawQCache {
    tags: Vec<u64>,
    lens: Vec<usize>,
    data: Vec<u8>,
}

/// Read-only raw-backed Q source for a byte virtual-END tape:
/// `Q[i] = map(raw[i])` for `0 <= i < raw_len`, `Q[raw_len] = 0`.
/// Reads raw blocks through the fixed cache and never creates a `Q.ids` copy.
struct RawQSource {
    file: File,
    raw_len: u64,
    map: ByteVirtualEndCodeMap,
    cache: std::sync::Mutex<RawQCache>,
}

impl RawQSource {
    fn new(file: File, raw_len: u64, map: ByteVirtualEndCodeMap) -> Result<Self> {
        let slots = crate::bounded::BYTE_Q_CACHE_SLOTS;
        let block = crate::bounded::BYTE_Q_CACHE_BLOCK_BYTES;
        ensure!(
            raw_len > 0 && raw_len < (1u64 << 43),
            "SYMBOL_BOUNDARY_INVALID: raw byte length {raw_len} outside 1..2^43"
        );
        Ok(Self {
            file,
            raw_len,
            map,
            cache: std::sync::Mutex::new(RawQCache {
                tags: vec![u64::MAX; slots],
                lens: vec![0usize; slots],
                data: vec![0u8; slots * block],
            }),
        })
    }

    #[inline]
    fn n(&self) -> u64 {
        self.raw_len + 1
    }

    /// Load one raw block into the direct-mapped cache slot under the cache
    /// lock and return `(slot, valid_bytes)`; callers hold the same guard
    /// while reading the slot so another worker cannot evict it in between.
    fn load_block<'a>(
        &self,
        cache: &'a mut RawQCache,
        block_num: u64,
    ) -> Result<(usize, usize)> {
        let slots = crate::bounded::BYTE_Q_CACHE_SLOTS;
        let block_bytes = crate::bounded::BYTE_Q_CACHE_BLOCK_BYTES;
        let start = block_num
            .checked_mul(block_bytes as u64)
            .ok_or_else(|| anyhow!("SYMBOL_BOUNDARY_INVALID: raw Q block offset overflow"))?;
        ensure!(
            start < self.raw_len,
            "SYMBOL_BOUNDARY_INVALID: raw Q block {block_num} outside raw tape of {} bytes",
            self.raw_len
        );
        let take = (self.raw_len - start).min(block_bytes as u64) as usize;
        let slot = (block_num as usize) % slots;
        if cache.tags[slot] != block_num {
            read_at_full(
                &self.file,
                start,
                &mut cache.data[slot * block_bytes..slot * block_bytes + take],
            )?;
            cache.tags[slot] = block_num;
            cache.lens[slot] = take;
        }
        Ok((slot, cache.lens[slot]))
    }

    #[inline]
    fn get(&self, i: u64) -> Result<u32> {
        ensure!(
            i <= self.raw_len,
            "SYMBOL_BOUNDARY_INVALID: Q index {i} outside byte virtual-END tape of {} symbols",
            self.n()
        );
        if i == self.raw_len {
            return Ok(0);
        }
        let block_bytes = crate::bounded::BYTE_Q_CACHE_BLOCK_BYTES;
        let block_num = i / block_bytes as u64;
        let within = (i % block_bytes as u64) as usize;
        let mut cache = self.cache.lock().unwrap();
        let (slot, valid) = self.load_block(&mut cache, block_num)?;
        ensure!(
            within < valid,
            "SYMBOL_BOUNDARY_INVALID: raw Q cache short read at Q index {i}"
        );
        let raw = cache.data[slot * block_bytes + within];
        drop(cache);
        let code = self.map.code_unchecked(raw);
        ensure!(
            code != 0,
            "SYMBOL_BOUNDARY_INVALID: raw byte {raw} at Q index {i} is absent from the dense map"
        );
        Ok(code)
    }

    fn fill(&self, start: u64, out: &mut [u32]) -> Result<()> {
        let end = start
            .checked_add(out.len() as u64)
            .ok_or_else(|| anyhow!("SYMBOL_BOUNDARY_INVALID: Q range overflow"))?;
        ensure!(
            end <= self.n(),
            "SYMBOL_BOUNDARY_INVALID: Q range {start}..{end} outside byte virtual-END tape of {} symbols",
            self.n()
        );
        let block_bytes = crate::bounded::BYTE_Q_CACHE_BLOCK_BYTES;
        let mut done = 0usize;
        while done < out.len() {
            let i = start + done as u64;
            if i == self.raw_len {
                out[done] = 0;
                done += 1;
                continue;
            }
            let block_num = i / block_bytes as u64;
            let within = (i % block_bytes as u64) as usize;
            let mut cache = self.cache.lock().unwrap();
            let (slot, valid) = self.load_block(&mut cache, block_num)?;
            let take = (out.len() - done).min(valid - within);
            let base = slot * block_bytes + within;
            for j in 0..take {
                let raw = cache.data[base + j];
                let code = self.map.code_unchecked(raw);
                ensure!(
                    code != 0,
                    "SYMBOL_BOUNDARY_INVALID: raw byte {raw} at Q index {} is absent from the dense map",
                    i + j as u64
                );
                out[done + j] = code;
            }
            drop(cache);
            done += take;
        }
        Ok(())
    }

    /// Copy one raw block into a caller buffer (QCursor ring); returns the
    /// valid byte count in the block.
    fn copy_block(&self, block_num: u64, out: &mut [u8]) -> Result<usize> {
        let block_bytes = crate::bounded::BYTE_Q_CACHE_BLOCK_BYTES;
        ensure!(
            out.len() >= block_bytes,
            "SYMBOL_BOUNDARY_INVALID: raw Q block buffer too small"
        );
        let mut cache = self.cache.lock().unwrap();
        let (slot, valid) = self.load_block(&mut cache, block_num)?;
        out[..valid].copy_from_slice(&cache.data[slot * block_bytes..slot * block_bytes + valid]);
        Ok(valid)
    }

    #[inline]
    fn raw_byte_code(&self, block_byte: u8) -> u32 {
        self.map.code_unchecked(block_byte)
    }
}

/// Read-only symbol source for the global index-order tape `Q`.
enum QSource {
    Mem(Vec<u32>),
    Column(BoundedColumn),
    Raw(RawQSource),
}

impl QSource {
    fn open(tape: &SymbolTape) -> Result<Self> {
        if let Some(raw) = &tape.raw_q {
            ensure!(
                tape.q_column.is_none(),
                "SYMBOL_BOUNDARY_INVALID: raw-backed byte tape must not also hold a Q column"
            );
            ensure!(
                tape.symbol_count == raw.raw_len + 1,
                "SYMBOL_BOUNDARY_INVALID: raw-backed byte tape symbol count mismatch"
            );
            ensure!(
                tape.policy
                    == BoundaryPolicy::ByteVirtualEnd {
                        unused_end_byte: raw.map.unused_end_byte()
                    },
                "SYMBOL_BOUNDARY_INVALID: raw-backed byte tape policy differs from code map"
            );
            let f = File::open(&raw.raw_path)
                .with_context(|| format!("open raw {}", raw.raw_path.display()))?;
            let len = f.metadata()?.len();
            ensure!(
                len == raw.raw_len,
                "SYMBOL_BOUNDARY_INVALID: raw file {} is {len} bytes, backing says {}",
                raw.raw_path.display(),
                raw.raw_len
            );
            return Ok(QSource::Raw(RawQSource::new(
                f,
                raw.raw_len,
                raw.map.clone(),
            )?));
        }
        if let Some(path) = &tape.q_column {
            let f = File::open(path)
                .with_context(|| format!("open Q column {}", path.display()))?;
            let mut head = [0u8; COL_HEADER as usize];
            read_at_full(&f, 0, &mut head)?;
            ensure!(
                &head[0..8] == IDS_MAGIC,
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad Q column header in {}",
                path.display()
            );
            let m = u64::from_le_bytes(head[8..16].try_into().unwrap());
            let k = u64::from_le_bytes(head[16..24].try_into().unwrap());
            let w = u64::from_le_bytes(head[24..32].try_into().unwrap());
            let file_len = f.metadata()?.len();
            ensure!(
                (1..=8).contains(&w)
                    && w as u8 == col_width_for(k.saturating_sub(1))
                    && m == tape.symbol_count
                    && k == u64::from(tape.alphabet.sigma)
                    && file_len == COL_HEADER + m * w,
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad Q column geometry in {}",
                path.display()
            );
            Ok(QSource::Column(BoundedColumn::from_file(
                f,
                COL_HEADER,
                w as usize,
                m,
                S3_Q_CACHE_SLOTS,
            )?))
        } else {
            Ok(QSource::Mem(tape.index_order_tape()))
        }
    }

    #[inline]
    fn n(&self) -> u64 {
        match self {
            QSource::Mem(v) => v.len() as u64,
            QSource::Column(c) => c.elems,
            QSource::Raw(r) => r.n(),
        }
    }

    #[inline]
    fn symbol_bytes(&self) -> u64 {
        match self {
            QSource::Mem(_) => 4,
            QSource::Column(c) => c.width as u64,
            QSource::Raw(_) => 1,
        }
    }

    #[inline]
    fn get(&self, i: u64) -> Result<u32> {
        match self {
            QSource::Mem(v) => {
                ensure!(
                    i < v.len() as u64,
                    "TOKEN_INDEX_GLOBAL_TABLE_INVALID: Q symbol index {i} outside in-memory tape"
                );
                Ok(v[i as usize])
            }
            QSource::Column(c) => Ok(c.get(i)? as u32),
            QSource::Raw(r) => r.get(i),
        }
    }

    fn fill(&self, start: u64, out: &mut [u32]) -> Result<()> {
        match self {
            QSource::Mem(v) => {
                ensure!(
                    start
                        .checked_add(out.len() as u64)
                        .map(|end| end <= v.len() as u64)
                        .unwrap_or(false),
                    "TOKEN_INDEX_GLOBAL_TABLE_INVALID: Q symbol range {start}+{} outside in-memory tape",
                    out.len()
                );
                let lo = start as usize;
                out.copy_from_slice(&v[lo..lo + out.len()]);
                Ok(())
            }
            QSource::Column(c) => c.fill(start, out),
            QSource::Raw(r) => r.fill(start, out),
        }
    }
}

/// Bounded buffered writer at a monotone file offset (`write_all_at`).
struct BlockWriter {
    f: File,
    pos: u64,
    buf: Vec<u8>,
    cap: usize,
}

impl BlockWriter {
    fn new(f: File, start: u64, cap: usize) -> Self {
        Self { f, pos: start, buf: Vec::with_capacity(cap), cap }
    }
    fn write(&mut self, b: &[u8]) -> Result<()> {
        self.buf.extend_from_slice(b);
        if self.buf.len() >= self.cap {
            self.flush()?;
        }
        Ok(())
    }
    #[inline]
    fn write_byte(&mut self, b: u8) -> Result<()> {
        if self.buf.len() >= self.cap {
            self.flush()?;
        }
        self.buf.push(b);
        Ok(())
    }
    /// Append one packed little-endian value of `width` bytes (1..=8).
    #[inline]
    fn write_sym(&mut self, v: u64, width: usize) -> Result<()> {
        ensure!(
            (1..=8).contains(&width),
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: illegal packed value width {width}"
        );
        if self.buf.len() + width > self.cap {
            self.flush()?;
        }
        let b = v.to_le_bytes();
        self.buf.extend_from_slice(&b[..width]);
        Ok(())
    }
    fn flush(&mut self) -> Result<()> {
        if !self.buf.is_empty() {
            self.f.write_all_at(&self.buf, self.pos)?;
            self.pos += self.buf.len() as u64;
            self.buf.clear();
        }
        Ok(())
    }
}

/// One streaming S4 wavelet member file (final member layout; no in-RAM levels).
#[derive(Clone, Debug)]
pub struct WaveletFileRef {
    pub path: PathBuf,
    pub n: u64,
    pub sigma: u32,
    pub levels: u32,
    pub zeros: Vec<u64>,
    pub nbytes: u64,
    pub nblocks: u64,
    pub bytes: u64,
}

/// One streaming S3 SA-samples member file (XGSA3 layout).
#[derive(Clone, Debug)]
pub struct SamplesFileRef {
    pub path: PathBuf,
    pub n: u64,
    pub count: u64,
    pub bytes: u64,
}

/// Validate BWT symbol frequencies under the tape's declared boundary policy.
/// Structural token tapes carry one global TERM and one SEP per document.
/// Virtual-END tapes carry exactly one virtual END and every other symbol is a
/// content code inside the policy range; no SEP/TERM structural symbol exists in
/// the ordered tape.
fn ensure_bwt_policy_frequencies(
    policy: BoundaryPolicy,
    sigma: u32,
    counts: &[u64],
    doc_count: u64,
    n: u64,
) -> Result<()> {
    ensure!(
        counts.len() == sigma as usize,
        "TOKEN_INDEX_C_TABLE_MISMATCH: BWT counts extent mismatch"
    );
    match policy {
        BoundaryPolicy::TokenStructural { sep_id, term_id } => {
            ensure!(
                term_id < sigma && counts[term_id as usize] == 1,
                "TOKEN_INDEX_TERM_POLICY_INVALID: BWT must carry exactly one global TERM"
            );
            ensure!(
                sep_id < sigma && counts[sep_id as usize] == doc_count,
                "TOKEN_INDEX_SEP_POLICY_INVALID: BWT SEP frequency must equal doc_count"
            );
        }
        BoundaryPolicy::TokenVirtualEnd {
            end_id,
            content_min,
            content_max,
        } => {
            ensure!(
                content_min <= content_max && sigma == content_max.saturating_add(1),
                "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: virtual-END symbol range mismatch"
            );
            ensure!(
                end_id < sigma && counts[end_id as usize] == 1,
                "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: BWT must carry exactly one virtual END"
            );
            let mut content = 0u64;
            for (s, &c) in counts.iter().enumerate() {
                let s = s as u32;
                if s == end_id {
                    continue;
                }
                ensure!(
                    s >= content_min && s <= content_max,
                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: BWT symbol {s} is neither content nor virtual END"
                );
                content = content.checked_add(c).ok_or_else(|| {
                    anyhow!("TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: BWT content frequency overflow")
                })?;
            }
            ensure!(
                content == n.saturating_sub(1),
                "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: BWT content frequency {content} != n-1 ({n})"
            );
        }
        BoundaryPolicy::ByteVirtualEnd { .. } => {
            let end_id = 0u32;
            ensure!(
                end_id < sigma && counts[end_id as usize] == 1,
                "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: BWT must carry exactly one virtual END"
            );
            let mut content = 0u64;
            for (s, &c) in counts.iter().enumerate() {
                let s = s as u32;
                if s == end_id {
                    continue;
                }
                ensure!(
                    s >= 1 && s < sigma,
                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: BWT symbol {s} is neither content nor virtual END"
                );
                content = content.checked_add(c).ok_or_else(|| {
                    anyhow!("TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: BWT content frequency overflow")
                })?;
            }
            ensure!(
                content == n.saturating_sub(1),
                "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: BWT content frequency {content} != n-1 ({n})"
            );
        }
    }
    let total = counts.iter().try_fold(0u64, |acc, &c| acc.checked_add(c)).ok_or_else(|| {
        anyhow!("TOKEN_INDEX_C_TABLE_MISMATCH: BWT frequency total overflow")
    })?;
    ensure!(
        total == n,
        "TOKEN_INDEX_C_TABLE_MISMATCH: BWT frequency total {total} != {n}"
    );
    Ok(())
}

/// Streaming BWT/SA-sample emit (rank order; exact `BWT[r]=Q[p-1]`,
/// `SA[r%64]= (p+1) mod N`) plus the global C-table counts and BWT digest.
fn emit_bwt_and_samples(
    tape: &SymbolTape,
    sa_q: &[u64],
    q: &QSource,
    s4dir: &Path,
) -> Result<(PackedTape, SamplesFileRef, Vec<u64>, [u8; 32])> {
    let n = tape.symbol_count;
    let sigma = tape.alphabet.sigma as usize;
    ensure!(
        sa_q.len() as u64 == n,
        "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: SA_Q length mismatch"
    );
    let bwt_path = s4dir.join("bwt0.pak");
    let samples_path = s4dir.join("samples.bin");
    let sample_count = (n + SA_STRIDE - 1) / SA_STRIDE;
    // Samples member: XGSA3 header + u64 LE rows.
    let mut sf = OpenOptions::new()
        .create(true)
        .truncate(true)
        .read(true)
        .write(true)
        .open(&samples_path)?;
    {
        let mut h = [0u8; 32];
        h[0..8].copy_from_slice(b"XGSA3\0\0\0");
        h[8..12].copy_from_slice(&3u32.to_le_bytes());
        h[12..16].copy_from_slice(&(SA_STRIDE as u32).to_le_bytes());
        h[16..24].copy_from_slice(&n.to_le_bytes());
        h[24..32].copy_from_slice(&sample_count.to_le_bytes());
        sf.write_all_at(&h, 0)?;
    }
    let mut s_writer = BlockWriter::new(sf.try_clone()?, 32, STREAM_IO_BUF);
    let bwt_width = packed_symbol_width(tape.alphabet.word_bits);
    let mut bwt_writer = PackedTape::create(&bwt_path, u64::from(tape.alphabet.sigma), bwt_width, n)?;
    let mut counts = vec![0u64; sigma];
    let _ = POSITION_LEAF_MAX;
    let _ = TAIL_RESIDENT_CREDIT_BYTES;
    let _ = TAIL_SCRATCH_CEILING_BYTES;
    let mut seen: Vec<u64> = vec![0u64; ((n + 63) / 64) as usize];
    let mut bwt_hasher = Sha256::new();
    let mut hash_buf: Vec<u8> = Vec::with_capacity(1 << 20);
    for r in 0..n {
        let p = sa_q[r as usize];
        ensure!(
            p < n,
            "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: SA_R out of range"
        );
        let word = (p / 64) as usize;
        let bit = 1u64 << (p % 64);
        ensure!(
            seen[word] & bit == 0,
            "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: SA_Q is not a permutation"
        );
        seen[word] |= bit;
        let prev = if p == 0 { n - 1 } else { p - 1 };
        let sym = q.get(prev)?;
        ensure!(
            (sym as usize) < sigma,
            "TOKEN_INDEX_C_TABLE_MISMATCH: BWT symbol outside alphabet"
        );
        counts[sym as usize] += 1;
        bwt_writer.push(sym)?;
        hash_buf.extend_from_slice(&sym.to_le_bytes());
        if hash_buf.len() >= (1 << 20) {
            bwt_hasher.update(&hash_buf);
            hash_buf.clear();
        }
        if r % SA_STRIDE == 0 {
            let sa_r = (p + 1) % n;
            ensure!(
                sa_r < n,
                "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: SA_R out of range"
            );
            s_writer.write(&sa_r.to_le_bytes())?;
        }
    }
    if !hash_buf.is_empty() {
        bwt_hasher.update(&hash_buf);
    }
    s_writer.flush()?;
    drop(s_writer);
    sf.sync_all()?;
    let bwt = bwt_writer.finish()?;
    ensure_bwt_policy_frequencies(
        tape.policy,
        tape.alphabet.sigma,
        &counts,
        tape.doc_count,
        n,
    )?;
    let bwt_sha256: [u8; 32] = bwt_hasher.finalize().into();
    let samples = SamplesFileRef {
        path: samples_path,
        n,
        count: sample_count,
        bytes: 32 + sample_count * 8,
    };
    Ok((bwt, samples, counts, bwt_sha256))
}

/// Bounded S4 worker dial and per-stripe sequential I/O block: the per-worker
/// stripe buffers are a few MiB (charged against the fixed 16 GiB S4 stage
/// credit in `s4_resident_charge_bytes`) and `S4_WAVELET_BLOCK_SYMS` is a
/// multiple of `RANK_BLOCK`.
const S4_MAX_WORKERS: usize = 64;
const S4_WAVELET_BLOCK_SYMS: u64 = 1 << 19;
const S4_WORKER_BUFFER_BYTES: u64 = 16 << 20;

/// Fixed S4 resident charge for the bounded stripe/worker buffers, the
/// level-0 per-worker histograms and small controls.
fn s4_resident_charge_bytes(workers: usize, sigma: usize) -> u64 {
    let w = workers.clamp(1, S4_MAX_WORKERS) as u64;
    w * S4_WORKER_BUFFER_BYTES + w * sigma as u64 * 8 + (1 << 20)
}

/// Divide `[0, n)` into contiguous stripes whose interior boundaries are a
/// multiple of `RANK_BLOCK` (packed-bit bytes, rank blocks and packed symbols
/// stay aligned). Deterministic for a given `(n, stripe_syms)`.
fn s4_stripe_bounds(n: u64, stripe_syms: u64) -> Vec<u64> {
    let unit = stripe_syms.max(RANK_BLOCK).div_ceil(RANK_BLOCK) * RANK_BLOCK;
    let mut bounds = vec![0u64];
    let mut at = 0u64;
    while at < n {
        at = at.saturating_add(unit).min(n);
        bounds.push(at);
    }
    bounds
}

/// Default stripe length for `n` symbols across the bounded worker dial.
fn s4_default_stripe_syms(n: u64, workers: usize) -> u64 {
    let w = workers.clamp(1, S4_MAX_WORKERS) as u64;
    n.div_ceil(w)
        .max(RANK_BLOCK)
        .div_ceil(RANK_BLOCK)
        .saturating_mul(RANK_BLOCK)
}

/// One stripe plan: `[bounds[t], bounds[t + 1])` per stripe and the contiguous
/// execution-range segments each stripe covers.
struct S4StripePlan {
    bounds: Vec<u64>,
    seg_offsets: Vec<usize>,
    segs: Vec<(usize, u64, u64)>,
}

fn s4_plan_stripes(n: u64, ranges: &[(u64, u64)], stripe_syms: u64) -> Result<S4StripePlan> {
    let bounds = s4_stripe_bounds(n, stripe_syms);
    let stripes = bounds.len() - 1;
    let mut seg_offsets = Vec::with_capacity(stripes + 1);
    let mut segs: Vec<(usize, u64, u64)> = Vec::new();
    let mut r = 0usize;
    for t in 0..stripes {
        seg_offsets.push(segs.len());
        let (a, b) = (bounds[t], bounds[t + 1]);
        let mut p = a;
        while p < b {
            while r + 1 < ranges.len() && p >= ranges[r].1 {
                r += 1;
            }
            let hi = ranges[r].1.min(b);
            ensure!(
                hi > p,
                "TOKEN_INDEX_WAVELET_INVALID: stripe plan falls outside the execution ranges"
            );
            segs.push((r, p, hi));
            p = hi;
        }
    }
    seg_offsets.push(segs.len());
    Ok(S4StripePlan { bounds, seg_offsets, segs })
}

/// Decode a packed-symbol block (`width` LE bytes per symbol) into `syms`.
fn s4_decode_block(raw: &[u8], syms: &mut [u32], width: usize) {
    match width {
        1 => {
            for (d, &b) in syms.iter_mut().zip(raw.iter()) {
                *d = u32::from(b);
            }
        }
        2 => {
            for (d, c) in syms.iter_mut().zip(raw.chunks_exact(2)) {
                *d = u32::from(c[0]) | (u32::from(c[1]) << 8);
            }
        }
        3 => {
            for (d, c) in syms.iter_mut().zip(raw.chunks_exact(3)) {
                *d = u32::from(c[0]) | (u32::from(c[1]) << 8) | (u32::from(c[2]) << 16);
            }
        }
        _ => {
            for (d, c) in syms.iter_mut().zip(raw.chunks_exact(width)) {
                let mut v = 0u32;
                for (j, &b) in c.iter().enumerate() {
                    v |= u32::from(b) << (8 * j);
                }
                *d = v;
            }
        }
    }
}

/// Count the set bits of `pk` at bit offsets `[start, end)` (bit `i` is bit
/// `i & 7` of byte `i >> 3`).
#[inline]
fn s4_popcount_bits(pk: &[u8], start: usize, end: usize) -> u64 {
    if end <= start {
        return 0;
    }
    let mut ones = 0u64;
    let mut p = start;
    while p < end && (p & 7) != 0 {
        ones += u64::from((pk[p >> 3] >> (p & 7)) & 1);
        p += 1;
    }
    while p + 8 <= end {
        ones += u64::from(pk[p >> 3].count_ones());
        p += 8;
    }
    while p < end {
        ones += u64::from((pk[p >> 3] >> (p & 7)) & 1);
        p += 1;
    }
    ones
}

/// Stream the 17-level global wavelet matrix from the packed BWT scratch file
/// into its final member layout (ping-pong next-level BWT files, bounded
/// buffers; no whole-N level arrays and no whole BWT copy). Each level is two
/// bounded-block passes over its packed input split into `RANK_BLOCK`-aligned
/// stripes on the bounded S4 worker dial: pass 1 counts the per-segment zeros
/// (and the level-0 BWT histogram) and pass 2 emits the packed bitvector, the
/// rank blocks and the permuted next-level BWT to disjoint stripe offsets.
/// Member bytes, range carry digests and every exactness refusal are unchanged
/// from the single-threaded kernel.
fn build_wavelet_streaming(
    bwt: PackedTape,
    alphabet: Alphabet,
    ranges: &[(u64, u64)],
    s4dir: &Path,
    out_path: &Path,
    c_table: &[u64],
    workers: usize,
) -> Result<(WaveletFileRef, Vec<[u8; 32]>, u64)> {
    let stripe_syms = s4_default_stripe_syms(bwt.n, workers);
    build_wavelet_streaming_impl(bwt, alphabet, ranges, s4dir, out_path, c_table, stripe_syms)
}

fn build_wavelet_streaming_impl(
    bwt: PackedTape,
    alphabet: Alphabet,
    ranges: &[(u64, u64)],
    s4dir: &Path,
    out_path: &Path,
    c_table: &[u64],
    stripe_syms: u64,
) -> Result<(WaveletFileRef, Vec<[u8; 32]>, u64)> {
    let n = bwt.n;
    ensure!(n > 0, "TOKEN_INDEX_WAVELET_INVALID: empty/invalid BWT length");
    ensure!(!ranges.is_empty(), "TOKEN_INDEX_WAVELET_INVALID: execution ranges empty");
    {
        let mut prev = 0u64;
        for &(lo, hi) in ranges {
            ensure!(
                lo == prev && hi >= lo,
                "TOKEN_INDEX_WAVELET_INVALID: execution ranges must be contiguous"
            );
            prev = hi;
        }
        ensure!(prev == n, "TOKEN_INDEX_WAVELET_INVALID: execution ranges must cover N");
    }
    let sigma = alphabet.sigma as usize;
    let levels = alphabet.levels as usize;
    let width = packed_symbol_width(alphabet.word_bits) as usize;
    ensure!((1..=3).contains(&width), "TOKEN_INDEX_WAVELET_INVALID: unexpected BWT symbol width");
    ensure!(
        levels <= width * 8,
        "TOKEN_INDEX_WAVELET_INVALID: wavelet levels exceed the packed symbol width"
    );
    ensure!(
        c_table.len() == sigma + 1 && c_table[sigma] == n,
        "TOKEN_INDEX_C_TABLE_MISMATCH: C table does not match the BWT extent"
    );
    let nbytes = (n + 7) / 8;
    let nblocks = (n + RANK_BLOCK - 1) / RANK_BLOCK;
    let level_stride = nbytes + nblocks * 8;
    let header_bytes = 32u64 + 8 * levels as u64;
    let member_len = header_bytes + levels as u64 * level_stride;
    let out = OpenOptions::new()
        .create(true)
        .truncate(true)
        .read(true)
        .write(true)
        .open(out_path)?;
    out.set_len(member_len)?;
    let pp_a = s4dir.join("bwt_pp_a.pak");
    let pp_b = s4dir.join("bwt_pp_b.pak");
    let mut zeros = vec![0u64; levels];
    let mut zbase_all: Vec<Vec<u64>> = Vec::with_capacity(levels);
    let mut obase_all: Vec<Vec<u64>> = Vec::with_capacity(levels);
    let mut lz_all: Vec<Vec<u64>> = Vec::with_capacity(levels);
    let mut lo_all: Vec<Vec<u64>> = Vec::with_capacity(levels);
    let mut histogram = vec![0u64; sigma];
    let counts: Vec<u64> = (0..sigma).map(|s| c_table[s + 1] - c_table[s]).collect();
    let plan = s4_plan_stripes(n, ranges, stripe_syms)?;
    let stripes = plan.bounds.len() - 1;
    let n_ranges = ranges.len();
    let threads = stripes.min(S4_MAX_WORKERS).max(1);
    let per_thread = stripes.div_ceil(threads);
    let mut cur_path = bwt.path.clone();
    // Release the packed-BWT handle now: the level-0 input is reopened by path
    // below and the consumed extent is retired at the end of level 0.
    drop(bwt);
    for lv in 0..levels {
        let bitpos = (levels - 1 - lv) as u32;
        let cur_file = File::open(&cur_path)
            .with_context(|| format!("open {} level {lv} input", cur_path.display()))?;
        ensure!(
            cur_file.metadata()?.len() == PACKED_HEADER_BYTES + n * width as u64,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: packed tape extent mismatch at level {lv}"
        );
        // Pass 1 (parallel by stripe): per-segment zero counts plus the
        // level-0 BWT symbol histogram.
        struct Pass1Out {
            seg_zeros: Vec<u64>,
            hist: Vec<u64>,
        }
        let p1: Vec<Pass1Out> = std::thread::scope(|scope| -> Result<Vec<Pass1Out>> {
            let mut handles = Vec::new();
            for ti in 0..threads {
                let t_start = ti * per_thread;
                let t_end = ((ti + 1) * per_thread).min(stripes);
                if t_start >= t_end {
                    continue;
                }
                let cur_file = &cur_file;
                let plan = &plan;
                let seg_lo = plan.seg_offsets[t_start];
                let seg_hi = plan.seg_offsets[t_end];
                let segs = &plan.segs[seg_lo..seg_hi];
                let hist = if lv == 0 { vec![0u64; sigma] } else { Vec::new() };
                handles.push(scope.spawn(move || -> Result<Pass1Out> {
                    let mut hist = hist;
                    let mut seg_zeros = vec![0u64; segs.len()];
                    let mut raw = vec![0u8; S4_WAVELET_BLOCK_SYMS as usize * width];
                    let mut syms = vec![0u32; S4_WAVELET_BLOCK_SYMS as usize];
                    for (i, &(_, lo, hi)) in segs.iter().enumerate() {
                        let mut p = lo;
                        while p < hi {
                            let take = (hi - p).min(S4_WAVELET_BLOCK_SYMS);
                            let bytes = take as usize * width;
                            read_at_full(
                                cur_file,
                                PACKED_HEADER_BYTES + p * width as u64,
                                &mut raw[..bytes],
                            )?;
                            let block = &mut syms[..take as usize];
                            s4_decode_block(&raw[..bytes], block, width);
                            let mut z = 0u64;
                            if lv == 0 {
                                for &sym in block.iter() {
                                    ensure!(
                                        (sym as usize) < sigma,
                                        "TOKEN_INDEX_C_TABLE_MISMATCH: BWT symbol outside alphabet"
                                    );
                                    hist[sym as usize] += 1;
                                    z += u64::from((sym >> bitpos) & 1 == 0);
                                }
                            } else {
                                for &sym in block.iter() {
                                    z += u64::from((sym >> bitpos) & 1 == 0);
                                }
                            }
                            seg_zeros[i] += z;
                            p += take;
                        }
                    }
                    Ok(Pass1Out { seg_zeros, hist })
                }));
            }
            let mut outs = Vec::with_capacity(handles.len());
            for h in handles {
                let r = h.join().map_err(|_| {
                    anyhow!("TOKEN_INDEX_WAVELET_INVALID: wavelet pass-1 worker panicked")
                })?;
                outs.push(r?);
            }
            Ok(outs)
        })?;
        let mut seg_zeros = vec![0u64; plan.segs.len()];
        {
            let mut si = 0usize;
            for out in &p1 {
                seg_zeros[si..si + out.seg_zeros.len()].copy_from_slice(&out.seg_zeros);
                si += out.seg_zeros.len();
                if lv == 0 {
                    for (s, &c) in out.hist.iter().enumerate() {
                        histogram[s] += c;
                    }
                }
            }
            ensure!(
                si == plan.segs.len(),
                "TOKEN_INDEX_WAVELET_INVALID: stripe segment accounting mismatch"
            );
        }
        let mut stripe_zeros = vec![0u64; stripes];
        for t in 0..stripes {
            stripe_zeros[t] = seg_zeros[plan.seg_offsets[t]..plan.seg_offsets[t + 1]]
                .iter()
                .sum();
        }
        let total_zeros: u64 = stripe_zeros.iter().sum();
        // Stable partitions preserve the symbol multiset, so the C-table
        // multiplicities fix the level zero count exactly.
        let expect_zeros: u64 = (0..sigma)
            .filter(|&s| ((s as u32) >> bitpos) & 1 == 0)
            .map(|s| counts[s])
            .sum();
        ensure!(
            total_zeros == expect_zeros,
            "TOKEN_INDEX_WAVELET_INVALID: level zero count violates the C-table multiset lv={lv}"
        );
        let mut local_zeros = vec![0u64; n_ranges];
        for (si, &(ridx, _, _)) in plan.segs.iter().enumerate() {
            local_zeros[ridx] += seg_zeros[si];
        }
        let mut zbase = vec![0u64; n_ranges];
        let mut obase = vec![0u64; n_ranges];
        let mut lz = vec![0u64; n_ranges];
        let mut lo_v = vec![0u64; n_ranges];
        let mut cz = 0u64;
        let mut co = 0u64;
        for (c, &(lo, hi)) in ranges.iter().enumerate() {
            zbase[c] = cz;
            obase[c] = total_zeros + co;
            let rows = hi - lo;
            let z = local_zeros[c];
            lz[c] = z;
            lo_v[c] = rows - z;
            cz += z;
            co += rows - z;
        }
        ensure!(
            cz == total_zeros && co == n - total_zeros,
            "TOKEN_INDEX_WAVELET_INVALID: range carry accounting mismatch"
        );
        zeros[lv] = total_zeros;
        zbase_all.push(zbase);
        obase_all.push(obase);
        lz_all.push(lz);
        lo_all.push(lo_v);
        // Pass 2 (parallel by stripe): packed bitvector, rank blocks and the
        // permuted next-level BWT, written to disjoint stripe offsets.
        let level_off = header_bytes + lv as u64 * level_stride;
        let next_path = if lv % 2 == 0 { &pp_a } else { &pp_b };
        let next_file = if lv + 1 < levels {
            PackedTape::create_preallocated(next_path, u64::from(alphabet.sigma), width as u8, n)?;
            Some(OpenOptions::new().write(true).open(next_path)?)
        } else {
            None
        };
        let mut z_before = vec![0u64; stripes + 1];
        for t in 0..stripes {
            z_before[t + 1] = z_before[t] + stripe_zeros[t];
        }
        ensure!(
            z_before[stripes] == total_zeros,
            "TOKEN_INDEX_WAVELET_INVALID: level zero prefix accounting mismatch lv={lv}"
        );
        let ones_total: u64 = std::thread::scope(|scope| -> Result<u64> {
            let mut handles = Vec::new();
            for ti in 0..threads {
                let t_start = ti * per_thread;
                let t_end = ((ti + 1) * per_thread).min(stripes);
                if t_start >= t_end {
                    continue;
                }
                let cur_file = &cur_file;
                let out = &out;
                let next_file = next_file.as_ref();
                let plan = &plan;
                let z_before = &z_before;
                let seg_zeros = &seg_zeros;
                handles.push(scope.spawn(move || -> Result<u64> {
                    let mut raw = vec![0u8; S4_WAVELET_BLOCK_SYMS as usize * width];
                    let mut syms = vec![0u32; S4_WAVELET_BLOCK_SYMS as usize];
                    let mut ones_total = 0u64;
                    for t in t_start..t_end {
                        let (a, b) = (plan.bounds[t], plan.bounds[t + 1]);
                        let z_b = z_before[t];
                        let o_b = a - z_b;
                        let s_lo = plan.seg_offsets[t];
                        let s_hi = plan.seg_offsets[t + 1];
                        let stripe_segs = &plan.segs[s_lo..s_hi];
                        ensure!(
                            !stripe_segs.is_empty(),
                            "TOKEN_INDEX_WAVELET_INVALID: empty stripe plan lv={lv}"
                        );
                        let mut pk_w =
                            BlockWriter::new(out.try_clone()?, level_off + a / 8, 1 << 18);
                        let mut rb_w = BlockWriter::new(
                            out.try_clone()?,
                            level_off + nbytes + (a / RANK_BLOCK) * 8,
                            1 << 16,
                        );
                        let mut z_w = match next_file {
                            Some(f) => Some(BlockWriter::new(
                                f.try_clone()?,
                                PACKED_HEADER_BYTES + z_b * width as u64,
                                STREAM_IO_BUF,
                            )),
                            None => None,
                        };
                        let mut o_w = match next_file {
                            Some(f) => Some(BlockWriter::new(
                                f.try_clone()?,
                                PACKED_HEADER_BYTES + (total_zeros + o_b) * width as u64,
                                STREAM_IO_BUF,
                            )),
                            None => None,
                        };
                        let mut running_ones = o_b;
                        let mut seg_i = 0usize;
                        let mut seg_z = 0u64;
                        let mut seg_end = stripe_segs[0].2;
                        let mut at = a;
                        while at < b {
                            let take = (b - at).min(S4_WAVELET_BLOCK_SYMS);
                            let take_us = take as usize;
                            let bytes = take_us * width;
                            read_at_full(
                                cur_file,
                                PACKED_HEADER_BYTES + at * width as u64,
                                &mut raw[..bytes],
                            )?;
                            let block = &mut syms[..take_us];
                            s4_decode_block(&raw[..bytes], block, width);
                            let mut pk_byte = 0u8;
                            let mut pk_bits = 0u32;
                            for (i, &sym) in block.iter().enumerate() {
                                let pos = at + i as u64;
                                if pos & (RANK_BLOCK - 1) == 0 {
                                    rb_w.write(&running_ones.to_le_bytes())?;
                                }
                                if pos == seg_end {
                                    ensure!(
                                        seg_i + 1 < stripe_segs.len(),
                                        "TOKEN_INDEX_WAVELET_INVALID: stripe segment overflow lv={lv}"
                                    );
                                    ensure!(
                                        seg_z == seg_zeros[s_lo + seg_i],
                                        "TOKEN_INDEX_WAVELET_INVALID: chunk zero/one count mismatch lv={lv}"
                                    );
                                    seg_i += 1;
                                    seg_z = 0;
                                    seg_end = stripe_segs[seg_i].2;
                                }
                                if ((sym >> bitpos) & 1) != 0 {
                                    pk_byte |= 1u8 << pk_bits;
                                    running_ones += 1;
                                    if let Some(w) = o_w.as_mut() {
                                        w.write_sym(u64::from(sym), width)?;
                                    }
                                } else {
                                    seg_z += 1;
                                    if let Some(w) = z_w.as_mut() {
                                        w.write_sym(u64::from(sym), width)?;
                                    }
                                }
                                pk_bits += 1;
                                if pk_bits == 8 {
                                    pk_w.write_byte(pk_byte)?;
                                    pk_byte = 0;
                                    pk_bits = 0;
                                }
                            }
                            if pk_bits != 0 {
                                ensure!(
                                    b == n && at + take == n,
                                    "TOKEN_INDEX_WAVELET_INVALID: unaligned packed-bit block"
                                );
                                pk_w.write_byte(pk_byte)?;
                            }
                            at += take;
                        }
                        ensure!(
                            seg_i + 1 == stripe_segs.len() && seg_z == seg_zeros[s_hi - 1],
                            "TOKEN_INDEX_WAVELET_INVALID: chunk zero/one count mismatch lv={lv}"
                        );
                        ensure!(
                            running_ones == o_b + (b - a) - (z_before[t + 1] - z_b),
                            "TOKEN_INDEX_WAVELET_INVALID: level one count mismatch lv={lv}"
                        );
                        ones_total += running_ones - o_b;
                        pk_w.flush()?;
                        rb_w.flush()?;
                        if let Some(w) = z_w.as_mut() {
                            w.flush()?;
                        }
                        if let Some(w) = o_w.as_mut() {
                            w.flush()?;
                        }
                    }
                    Ok(ones_total)
                }));
            }
            let mut ones_total = 0u64;
            for h in handles {
                let r = h.join().map_err(|_| {
                    anyhow!("TOKEN_INDEX_WAVELET_INVALID: wavelet pass-2 worker panicked")
                })?;
                ones_total += r?;
            }
            Ok(ones_total)
        })?;
        ensure!(
            ones_total == n - total_zeros,
            "TOKEN_INDEX_WAVELET_INVALID: level one count mismatch lv={lv}"
        );
        drop(next_file);
        drop(cur_file);
        // Retire the consumed level input (the original BWT only after level 0).
        let _ = fs::remove_file(&cur_path);
        if lv + 1 < levels {
            cur_path = next_path.clone();
        }
    }
    let _ = fs::remove_file(&cur_path);
    // Backfill the member header (magic, schema, n, zeros).
    {
        let mut h = vec![0u8; header_bytes as usize];
        h[0..8].copy_from_slice(b"XGWV3\0\0\0");
        h[8..12].copy_from_slice(&3u32.to_le_bytes());
        h[12..16].copy_from_slice(&(levels as u32).to_le_bytes());
        h[16..20].copy_from_slice(&alphabet.sigma.to_le_bytes());
        h[20..24].copy_from_slice(&(RANK_BLOCK as u32).to_le_bytes());
        h[24..32].copy_from_slice(&n.to_le_bytes());
        for lv in 0..levels {
            h[32 + 8 * lv..40 + 8 * lv].copy_from_slice(&zeros[lv].to_le_bytes());
        }
        out.write_all_at(&h, 0)?;
        out.sync_all()?;
    }
    // Exact C table vs wavelet/BWT histogram cross-check.
    {
        let mut sum = 0u64;
        for s in 0..sigma {
            ensure!(
                c_table[s + 1] - c_table[s] == histogram[s],
                "TOKEN_INDEX_C_TABLE_MISMATCH: C table disagrees with global BWT frequencies"
            );
            sum += histogram[s];
        }
        ensure!(
            sum == n,
            "TOKEN_INDEX_C_TABLE_MISMATCH: wavelet histogram total != symbol_count"
        );
    }
    validate_wavelet_member_file(out_path, n, alphabet.sigma, levels as u32)?;
    // Range carry digests (identical definition to the in-memory reference).
    let mut carry_digests = vec![[0u8; 32]; n_ranges];
    for c in 0..n_ranges {
        let mut buf: Vec<u8> = Vec::new();
        buf.extend_from_slice(b"XSTK3-RANGE-CARRY-V3");
        for lv in 0..levels {
            buf.extend_from_slice(&zbase_all[lv][c].to_le_bytes());
            buf.extend_from_slice(&obase_all[lv][c].to_le_bytes());
            buf.extend_from_slice(&lz_all[lv][c].to_le_bytes());
            buf.extend_from_slice(&lo_all[lv][c].to_le_bytes());
        }
        carry_digests[c] = Sha256::digest(&buf).into();
    }
    let chunks_total = n_ranges as u64 * levels as u64;
    Ok((
        WaveletFileRef {
            path: out_path.to_path_buf(),
            n,
            sigma: alphabet.sigma,
            levels: levels as u32,
            zeros,
            nbytes,
            nblocks,
            bytes: member_len,
        },
        carry_digests,
        chunks_total,
    ))
}

/// Streamed structural validation of a wavelet member file (zeros, rank
/// blocks, padding bits), reading bounded blocks only.
fn validate_wavelet_member_file(path: &Path, n: u64, sigma: u32, levels: u32) -> Result<()> {
    let f = File::open(path)?;
    let len = f.metadata()?.len();
    let header = 32 + 8 * levels as u64;
    ensure!(len >= header, "TOKEN_INDEX_WAVELET_INVALID: wavelet member too short");
    let mut h = [0u8; 32];
    read_at_full(&f, 0, &mut h)?;
    ensure!(&h[0..8] == b"XGWV3\0\0\0", "TOKEN_INDEX_WAVELET_INVALID: bad wavelet magic");
    ensure!(u32::from_le_bytes(h[8..12].try_into().unwrap()) == 3, "TOKEN_INDEX_VERSION_UNSUPPORTED: wavelet member version");
    ensure!(u32::from_le_bytes(h[12..16].try_into().unwrap()) == levels, "TOKEN_INDEX_WAVELET_INVALID: wavelet levels");
    ensure!(u32::from_le_bytes(h[16..20].try_into().unwrap()) == sigma, "TOKEN_INDEX_WAVELET_INVALID: wavelet sigma");
    ensure!(u32::from_le_bytes(h[20..24].try_into().unwrap()) == RANK_BLOCK as u32, "TOKEN_INDEX_WAVELET_INVALID: wavelet rank block");
    ensure!(u64::from_le_bytes(h[24..32].try_into().unwrap()) == n, "TOKEN_INDEX_WAVELET_INVALID: wavelet n");
    let nbytes = (n + 7) / 8;
    let nblocks = (n + RANK_BLOCK - 1) / RANK_BLOCK;
    let level_stride = nbytes + nblocks * 8;
    ensure!(
        len == header + levels as u64 * level_stride,
        "TOKEN_INDEX_WAVELET_INVALID: wavelet member extent"
    );
    let mut zeros = vec![0u64; levels as usize];
    for lv in 0..levels as usize {
        let mut z = [0u8; 8];
        read_at_full(&f, 32 + 8 * lv as u64, &mut z)?;
        zeros[lv] = u64::from_le_bytes(z);
    }
    let mut pk_buf = vec![0u8; STREAM_IO_BUF];
    let mut rb_buf = vec![0u8; STREAM_IO_BUF];
    for lv in 0..levels as usize {
        let base = header + lv as u64 * level_stride;
        let mut cum = 0u64;
        let mut block = 0u64;
        while block < nblocks {
            // Bound the chunk by both the packed-bit buffer (8 bits per byte)
            // and the rank-block buffer (8 bytes per block).
            let max_blocks = ((STREAM_IO_BUF as u64 * 8) / RANK_BLOCK)
                .min((STREAM_IO_BUF / 8) as u64);
            let blocks_this = ((nblocks - block).min(max_blocks)) as usize;
            let rb_bytes = blocks_this * 8;
            read_at_full(&f, base + nbytes + block * 8, &mut rb_buf[..rb_bytes])?;
            let start = block * RANK_BLOCK;
            let end = (start + blocks_this as u64 * RANK_BLOCK).min(n);
            let pk_bytes = (((end - start) + 7) / 8) as usize;
            read_at_full(&f, base + start / 8, &mut pk_buf[..pk_bytes])?;
            for bi in 0..blocks_this {
                let stored = u64::from_le_bytes(rb_buf[8 * bi..8 * bi + 8].try_into().unwrap());
                ensure!(
                    stored == cum,
                    "TOKEN_INDEX_WAVELET_INVALID: wavelet rank block mismatch lv={lv} b={}",
                    block + bi as u64
                );
                let bstart = start + bi as u64 * RANK_BLOCK;
                let bend = (bstart + RANK_BLOCK).min(end);
                let rel_a = (bstart - start) as usize;
                let rel_b = (bend - start) as usize;
                cum += s4_popcount_bits(&pk_buf, rel_a, rel_b);
            }
            block += blocks_this as u64;
        }
        ensure!(
            zeros[lv] == n - cum,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet zeros mismatch lv={lv}"
        );
        if n % 8 != 0 {
            let mut last = [0u8; 1];
            read_at_full(&f, base + nbytes - 1, &mut last)?;
            let mask = !((1u8 << (n % 8)) - 1u8);
            ensure!(
                last[0] & mask == 0,
                "TOKEN_INDEX_WAVELET_INVALID: wavelet padding bits nonzero lv={lv}"
            );
        }
    }
    Ok(())
}

fn rev_bits(mut v: u32, bits: u32) -> u32 {
    let mut r = 0u32;
    for _ in 0..bits {
        r = (r << 1) | (v & 1);
        v >>= 1;
    }
    r
}

/// Streamed inverse wavelet-matrix decode back to the original BWT scratch file
/// (ping-pong; bounded buffers; the wavelet member is read over bounded
/// blocks). Each level decodes in `RANK_BLOCK`-aligned stripes on the bounded
/// S4 worker dial: the member rank blocks fix every stripe's zero/one source
/// offsets, every stored rank block is still checked against the actual one
/// counts, and the decoded bytes are identical to the single-threaded kernel.
fn inverse_wavelet_decode_to_bwt(
    member: &WaveletFileRef,
    c_table: &[u64],
    s4dir: &Path,
    workers: usize,
) -> Result<PathBuf> {
    let n = member.n;
    let sigma = member.sigma as usize;
    let levels = member.levels as usize;
    let width = bwt_symbol_width(member.sigma) as usize;
    ensure!(
        (1..=3).contains(&width),
        "TOKEN_INDEX_WAVELET_INVALID: unexpected BWT symbol width"
    );
    let header = 32 + 8 * levels as u64;
    let level_stride = member.nbytes + member.nblocks * 8;
    let dec_a = s4dir.join("bwt_dec_a.pak");
    let dec_b = s4dir.join("bwt_dec_b.pak");
    // Initial array: symbols sorted by bit-reversed value (final wavelet-matrix
    // order), filled from the C-table multiplicities.
    {
        let a = PackedTape::create_preallocated(&dec_a, u64::from(member.sigma), width as u8, n)?;
        drop(a);
        let mut pairs: Vec<(u32, u32)> = Vec::new();
        for s in 0..sigma {
            if c_table[s + 1] > c_table[s] {
                pairs.push((rev_bits(s as u32, levels as u32), s as u32));
            }
        }
        pairs.sort_unstable();
        let f = OpenOptions::new().write(true).open(&dec_a)?;
        let mut w = BlockWriter::new(f, PACKED_HEADER_BYTES, STREAM_IO_BUF);
        let tile_syms: usize = 1 << 16;
        let mut tile = vec![0u8; tile_syms * width];
        let mut at = 0u64;
        for &(_rv, s) in &pairs {
            let cnt = c_table[s as usize + 1] - c_table[s as usize];
            let fill = (cnt.min(tile_syms as u64)) as usize;
            let bytes = (s as u64).to_le_bytes();
            for j in 0..fill {
                tile[j * width..(j + 1) * width].copy_from_slice(&bytes[..width]);
            }
            let mut remaining = cnt;
            while fill > 0 && remaining >= fill as u64 {
                w.write(&tile[..fill * width])?;
                remaining -= fill as u64;
            }
            if remaining > 0 {
                w.write(&tile[..remaining as usize * width])?;
            }
            at += cnt;
        }
        ensure!(at == n, "TOKEN_INDEX_WAVELET_INVALID: bit-reversed symbol fill != n");
        w.flush()?;
    }
    let bounds = s4_stripe_bounds(n, s4_default_stripe_syms(n, workers));
    let stripes = bounds.len() - 1;
    let threads = stripes.min(S4_MAX_WORKERS).max(1);
    let per_thread = stripes.div_ceil(threads);
    let mf = File::open(&member.path)?;
    let mut in_path = dec_a.clone();
    let mut out_path = dec_b.clone();
    for lv in (0..levels).rev() {
        let base = header + lv as u64 * level_stride;
        let zc = member.zeros[lv];
        ensure!(
            zc <= n,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet zeros exceed n lv={lv}"
        );
        {
            PackedTape::create_preallocated(&out_path, u64::from(member.sigma), width as u8, n)?;
        }
        let in_file = File::open(&in_path)?;
        let out_file = OpenOptions::new().write(true).open(&out_path)?;
        let ones_total = std::thread::scope(|scope| -> Result<u64> {
            let mut handles = Vec::new();
            for ti in 0..threads {
                let t_start = ti * per_thread;
                let t_end = ((ti + 1) * per_thread).min(stripes);
                if t_start >= t_end {
                    continue;
                }
                let mf = &mf;
                let in_file = &in_file;
                let out_file = &out_file;
                let bounds = &bounds;
                handles.push(scope.spawn(move || -> Result<u64> {
                    const BLK: u64 = S4_WAVELET_BLOCK_SYMS;
                    let rb_per_block = (BLK as usize + RANK_BLOCK as usize - 1)
                        / RANK_BLOCK as usize;
                    let mut pk = vec![0u8; (BLK as usize / 8) + 8];
                    let mut rb = vec![0u8; rb_per_block * 8 + 8];
                    let mut zsrc = vec![0u8; BLK as usize * width];
                    let mut osrc = vec![0u8; BLK as usize * width];
                    let mut outbuf = vec![0u8; BLK as usize * width];
                    let mut ones_group = 0u64;
                    for t in t_start..t_end {
                        let (a, b) = (bounds[t], bounds[t + 1]);
                        let mut rb_start = [0u8; 8];
                        read_at_full(mf, base + member.nbytes + (a / RANK_BLOCK) * 8, &mut rb_start)?;
                        let stored = u64::from_le_bytes(rb_start);
                        ensure!(
                            stored <= a && a - stored <= zc,
                            "TOKEN_INDEX_WAVELET_INVALID: wavelet inverse chunk rank accounting mismatch lv={lv}"
                        );
                        let mut o = stored;
                        let mut at = a;
                        while at < b {
                            let take = (b - at).min(BLK);
                            let take_us = take as usize;
                            let pk_bytes = (take_us + 7) / 8;
                            read_at_full(mf, base + at / 8, &mut pk[..pk_bytes])?;
                            let bs = (at / RANK_BLOCK) as usize;
                            let nb = (((at + take + RANK_BLOCK - 1) / RANK_BLOCK) as usize) - bs;
                            read_at_full(
                                mf,
                                base + member.nbytes + bs as u64 * 8,
                                &mut rb[..nb * 8],
                            )?;
                            let o_at = o;
                            let mut o_run = o;
                            for j in 0..nb {
                                let stored_j =
                                    u64::from_le_bytes(rb[8 * j..8 * j + 8].try_into().unwrap());
                                ensure!(
                                    stored_j == o_run,
                                    "TOKEN_INDEX_WAVELET_INVALID: wavelet inverse chunk rank accounting mismatch lv={lv}"
                                );
                                let s0 = j * RANK_BLOCK as usize;
                                let s1 = ((j + 1) * RANK_BLOCK as usize).min(take_us);
                                o_run += s4_popcount_bits(&pk, s0, s1);
                            }
                            let block_ones = o_run - o_at;
                            let block_zeros = take - block_ones;
                            let z_at = at - o_at;
                            ensure!(
                                z_at + block_zeros <= zc && zc + o_at + block_ones <= n,
                                "TOKEN_INDEX_WAVELET_INVALID: wavelet inverse rank accounting mismatch lv={lv}"
                            );
                            if block_zeros > 0 {
                                read_at_full(
                                    in_file,
                                    PACKED_HEADER_BYTES + z_at * width as u64,
                                    &mut zsrc[..block_zeros as usize * width],
                                )?;
                            }
                            if block_ones > 0 {
                                read_at_full(
                                    in_file,
                                    PACKED_HEADER_BYTES + (zc + o_at) * width as u64,
                                    &mut osrc[..block_ones as usize * width],
                                )?;
                            }
                            let mut zi = 0usize;
                            let mut oi = 0usize;
                            for i in 0..take_us {
                                let bit = (pk[i >> 3] >> (i & 7)) & 1;
                                let src = if bit != 0 {
                                    let off = oi * width;
                                    oi += 1;
                                    &osrc[off..off + width]
                                } else {
                                    let off = zi * width;
                                    zi += 1;
                                    &zsrc[off..off + width]
                                };
                                outbuf[i * width..(i + 1) * width].copy_from_slice(src);
                            }
                            ensure!(
                                zi as u64 == block_zeros && oi as u64 == block_ones,
                                "TOKEN_INDEX_WAVELET_INVALID: wavelet inverse rank accounting mismatch lv={lv}"
                            );
                            out_file.write_all_at(
                                &outbuf[..take_us * width],
                                PACKED_HEADER_BYTES + at * width as u64,
                            )?;
                            o = o_run;
                            at += take;
                        }
                        ensure!(
                            o <= n - zc,
                            "TOKEN_INDEX_WAVELET_INVALID: wavelet inverse rank accounting mismatch lv={lv}"
                        );
                        ones_group += o - stored;
                    }
                    Ok(ones_group)
                }));
            }
            let mut ones_total = 0u64;
            for h in handles {
                let r = h.join().map_err(|_| {
                    anyhow!("TOKEN_INDEX_WAVELET_INVALID: wavelet inverse worker panicked")
                })?;
                ones_total += r?;
            }
            Ok(ones_total)
        })?;
        ensure!(
            ones_total == n - zc,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet inverse rank accounting mismatch lv={lv}"
        );
        drop(in_file);
        drop(out_file);
        // The consumed input file becomes the next output; swap.
        let old_in = in_path;
        in_path = out_path;
        out_path = old_in;
    }
    // `in_path` holds the decoded BWT; drop the unused scratch.
    let other = if in_path == dec_a { dec_b } else { dec_a };
    let _ = fs::remove_file(&other);
    let decoded = s4dir.join("bwt_decoded.pak");
    fs::rename(&in_path, &decoded)?;
    Ok(decoded)
}

/// Exact streaming BWT/wavelet round-trip verification over the decoded packed
/// BWT file: one sequential bounded-buffer pass decodes every row symbol,
/// validates the symbol range and the C-table frequency, and hashes the decoded
/// symbols as little-endian u32 words identically to the S3 BWT emit digest
/// (`bwt_sha256`). The digest must equal the S3 BWT digest and the single
/// global TERM C-table policy must hold. No LF extent is built.
fn verify_decoded_bwt_streaming(
    bwt_path: &Path,
    n: u64,
    sigma: u32,
    c_table: &[u64],
    policy: BoundaryPolicy,
    doc_count: u64,
    bwt_sha256: &[u8; 32],
) -> Result<()> {
    let sigma = sigma as usize;
    let width = bwt_symbol_width(sigma as u32) as usize;
    ensure!(
        (1..=3).contains(&width),
        "TOKEN_INDEX_WAVELET_INVALID: unexpected BWT symbol width"
    );
    ensure!(
        c_table.len() == sigma + 1 && c_table[sigma] == n,
        "TOKEN_INDEX_C_TABLE_MISMATCH: C table does not match the decoded BWT extent"
    );
    let f = File::open(bwt_path)?;
    let len = f.metadata()?.len();
    ensure!(
        len == PACKED_HEADER_BYTES + width as u64 * n,
        "TOKEN_INDEX_C_TABLE_MISMATCH: decoded BWT extent mismatch"
    );
    let mut counts = vec![0u64; sigma];
    let mut hasher = Sha256::new();
    let block_rows = (STREAM_IO_BUF / width).max(1);
    let mut raw = vec![0u8; block_rows * width];
    let mut syms: Vec<u32> = vec![0u32; block_rows];
    let mut hash_buf: Vec<u8> = Vec::with_capacity(4 * block_rows);
    let mut at = 0u64;
    while at < n {
        let take = (n - at).min(block_rows as u64) as usize;
        read_at_full(
            &f,
            PACKED_HEADER_BYTES + at * width as u64,
            &mut raw[..take * width],
        )?;
        s4_decode_block(&raw[..take * width], &mut syms[..take], width);
        hash_buf.clear();
        for &sym in &syms[..take] {
            ensure!(
                (sym as usize) < sigma,
                "TOKEN_INDEX_C_TABLE_MISMATCH: decoded BWT symbol outside alphabet"
            );
            counts[sym as usize] += 1;
            hash_buf.extend_from_slice(&sym.to_le_bytes());
        }
        hasher.update(&hash_buf);
        at += take as u64;
    }
    let got: [u8; 32] = hasher.finalize().into();
    ensure!(
        &got == bwt_sha256,
        "TOKEN_INDEX_C_TABLE_MISMATCH: decoded BWT digest disagrees with S3 BWT digest"
    );
    for s in 0..sigma {
        ensure!(
            counts[s] == c_table[s + 1] - c_table[s],
            "TOKEN_INDEX_C_TABLE_MISMATCH: decoded BWT symbol frequency disagrees with C table"
        );
    }
    ensure_bwt_policy_frequencies(policy, sigma as u32, &counts, doc_count, n)?;
    Ok(())
}

// ------------------------------------- streaming S3 MSD expansion + emit (W126)
//
// External-memory stable MSD distribution over the owned PFP windows: runs of
// ascending positions are represented as delta-varint scratch extents; large
// runs are split by symbol/successor digits into ordered child runs; small
// runs are refined in memory and emitted sequentially in final rank order
// (BWT + SA samples + structural permutation/count/order verification). No
// whole-N in-RAM `Q`/`occ_of_pos`/`order`/`SA_R` arrays and no streamed
// permutation bitmap: the only corpus-proportional resident structures are
// the occurrence prefix `occ_start`, materialized `succ` and the bounded leaf
// workspaces, all charged against the fixed S3 stage credit before allocation.

const S3_OCC_BLOCK: u64 = 4096;
/// Pre-gathered residual leaf window length (`PREFIX_CUTOFF + 1` symbols);
/// the whole-file `wcap` extent is retired and only depth-64 residual
/// comparator leaves gather windows.
const S3_WINDOW_SYMS: usize = (PREFIX_CUTOFF + 1) as usize;
/// Charged residual leaf workspace with 64-bit occurrence ids and windows:
/// original positions (8 B) + occurrence ids (8 B) + captured `sym_prev`
/// (4 B) + window length (8 B) + bounded window symbols (65 x 4 = 260 B) +
/// slot-order index (4 B) + sorted output positions/occ/symbols (20 B) plus
/// capacity slack, rounded to 384 B.  In S3-LAYERFLAT only the rare
/// depth-64 residual comparator leaves allocate this workspace; they are
/// resolved sequentially from one partition at a time.
const S3_LEAF_BYTES_PER_POS: u64 = 384;
/// Per-SortWs key table bytes: u64 counts + u32 touched keys + 24 B
/// (key, start, count) groups.
const S3_SORTWS_BYTES_PER_KEY: u64 = 8 + 4 + 24;

/// S3-LAYERFLAT flat layer engine geometry: bounded-fanout dense-id partition
/// fanout (`P = 2^12`), per-logical-partition chunk buffer, chunk frame header,
/// packed chunk-file header, shard reader buffer, in-partition record load
/// grain (a workspace grain, not a refusal cap), charged in-memory record
/// bytes and the chunk-file header magic.
const S3_FLAT_PART_BITS: u32 = 12;
const S3_FLAT_CHUNK_PAYLOAD: usize = 256 * 1024;
/// Direct single-parent child-shard writers use one small sequential buffer
/// per lane per active child kind; no per-bucket scatter buffers exist.
const S3_FLAT_DIRECT_BUF: usize = 64 * 1024;
const S3_FLAT_CHUNK_HDR: usize = 12;
const S3_FLAT_FILE_HDR: u64 = 16;
const S3_FLAT_SHARD_BUF: usize = 64 * 1024;
/// Consumed active-shard prefixes and route frames are punched in batches of
/// at least this many bytes; each punching reader holds at most this much
/// unpunctured scratch (or one frame when a frame is larger).
const S3_FLAT_SHARD_PUNCH_BATCH: u64 = 4 << 20;
/// Bound on pending non-contiguous punch ranges per reader; frames that are
/// separated by live frames of other streams cannot be coalesced, so flushing
/// at this cap keeps their pending metadata bounded as well.
const S3_FLAT_PUNCH_BATCH_RANGES: usize = 4096;
const S3_FLAT_PART_MAX_REC: usize = 32_000_000;
/// Bounded phase-block fanout for one S3 layer.  More blocks multiply route
/// files, child descriptors/payload extents, leaf spool files and route-sweep
/// shard overlap; higher worker dials use the per-task nested bucket/pblock
/// lanes inside these blocks instead.  This is a worker-dial geometry bound,
/// not an ordering or corpus-size branch.
const S3_FLAT_MAX_BLOCKS: usize = 32;
/// A single dense parent group larger than this grain is processed by the
/// streaming direct p-block child-shard path instead of an in-memory group
/// walk; both paths are the same exact grouping.
const S3_FLAT_SINGLE_PARENT_REC: u64 = 262_144;
/// `FlatRouteRec` itself (p, dense gid, prev_sym, packed bucket/child tag).
const S3_FLAT_REC_BYTES: u64 = 24;
/// Transient linear grouping workspace for one loaded record (u32 index
/// arrays) plus the per-worker 100k-bucket offset workspace charge.
const S3_FLAT_GROUP_ORDER_BYTES: u64 = 8;
/// Per-worker `flat_group_order` bucket-offset array (`u32` per bucket).
const S3_FLAT_GROUP_ORDER_BUCKET_BYTES: u64 = 4;
/// Per-worker single-parent direct mapping workspace: active slot/cgid,
/// leaf flags, singleton position/symbol, and plan counts per bucket.
const S3_FLAT_SINGLE_PARENT_BUCKET_BYTES: u64 = 32;
/// Charged per loaded in-partition record: record plus grouping order.
const S3_FLAT_LOADED_BYTES: u64 = S3_FLAT_REC_BYTES + S3_FLAT_GROUP_ORDER_BYTES;
const S3_FLAT_FILE_MAGIC: [u8; 8] = *b"XSFLAT01";
/// Spool merge reader buffer and the bounded maximum number of active layers
/// (64 one-stage Normal depths plus up to 7 Eof successor-byte stages per
/// Normal depth); the final k-way merge opens one spool per worker block per
/// layer, so its reader buffers are charged per worker against the resident
/// projection.
const S3_FLAT_SPOOL_MERGE_BUF: usize = 8 * 1024;
/// Sequential descriptor scan buffer for the parallel merge pre-pass (one per
/// scan worker, not per spool) and the per-worker symbol/sample decode grains.
const S3_FLAT_SPOOL_MERGE_SCAN_BUF: usize = 64 * 1024;
const S3_FLAT_MERGE_READ_SYMS: usize = 8 * 1024;
const S3_FLAT_MERGE_OUT_SYMS: usize = 32 * 1024;
const S3_FLAT_MERGE_SAMP_BUF_BYTES: usize = 64 * 1024;
const S3_FLAT_MAX_LAYERS: u64 = 640;
const S3_FLAT_SPOOL_MERGE_READER_BYTES: u64 = (S3_FLAT_SPOOL_MERGE_BUF as u64) + 128;
const S3_FLAT_SPOOL_MERGE_PER_WORKER_BYTES: u64 =
    S3_FLAT_MAX_LAYERS * 3 * S3_FLAT_SPOOL_MERGE_READER_BYTES;

/// Maximum distribution bucket count over every layer kind for `sigma`: the
/// one-stage Normal radix has `1 + sigma` buckets (bucket 0 Eof plus one per
/// symbol); Eof layers have 256.
fn flat_single_parent_buckets(sigma: u32) -> u64 {
    (1u64 + u64::from(sigma)).max(256)
}

/// Charged per-worker single-parent direct path workspace: O(buckets) mapping
/// arrays (no per-bucket chunk buffers) plus the bounded nested lane output
/// writer buffers (at most `S3_FLAT_MAX_BLOCKS` concurrent blocks per worker
/// dial sharing `workers` nested lanes).
fn flat_single_parent_worker_bytes(sigma: u32, workers: u64) -> u64 {
    let w = workers.max(1);
    flat_single_parent_buckets(sigma)
        .saturating_mul(S3_FLAT_SINGLE_PARENT_BUCKET_BYTES)
        .saturating_add(
            w.min(S3_FLAT_MAX_BLOCKS as u64)
                .saturating_mul((2 * S3_FLAT_DIRECT_BUF) as u64),
        )
}

/// Fixed S3 resident charge before any corpus-proportional allocation.  The
/// occurrence prefix, materialized sequential `succ` array, u64 block index,
/// transient inverse-validate bitset and the Q pread cache are charged once;
/// the retired global permutation bitmap is not charged.  S3-LAYERFLAT
/// replaces the per-parent route/segment/node descriptors and the per-worker
/// 65-symbol window pre-gather workspaces with: bounded-fanout partition chunk
/// buffers (`P` logical chunk buffers plus one root per-worker chunk buffer),
/// p-merge shard reader buffers (`4P` plus one per parallel route worker for
/// overlapping block shards), the per-worker loaded partition record workspace
/// bounded by `min(n, S3_FLAT_PART_MAX_REC)`, one bounded comparator leaf
/// workspace per concurrent leaf-emitting worker (at most `leaf_max`
/// positions, including the pre-gathered windows and precomputed successor
/// keys), the per-worker spool-merge reader buffers of the final emit merge,
/// the per-worker nested SortWs tables used by residual leaf refinement, one
/// bounded Q cursor ring per parallel route-sweep worker, the one-stage
/// 100k-bucket grouping offset workspace and the direct single-parent
/// mapping/writer workspace.  Pure sequential Q cursors read `Q` once per
/// layer in route-sweep order; leaf emission uses the compact carried
/// `prev_sym` and never reads Q.  No `wcap` cache/extent exists (window
/// lengths resolve from the resident occurrence prefix with a monotone
/// cursor).
fn s3_resident_bytes(
    n: u64,
    m: u64,
    sigma: u32,
    leaf_max: u64,
    workers: u64,
) -> u64 {
    let w = workers.max(1);
    let parts = 1u64 << S3_FLAT_PART_BITS.min(20);
    let partition_ws = n
        .min(S3_FLAT_PART_MAX_REC as u64)
        .saturating_mul(S3_FLAT_LOADED_BYTES);
    let leaf_workspace = w.saturating_mul(
        leaf_max.max(1).saturating_mul(S3_LEAF_BYTES_PER_POS),
    );
    let bucket_order = w.saturating_mul(
        flat_single_parent_buckets(sigma)
            .saturating_mul(S3_FLAT_GROUP_ORDER_BUCKET_BYTES),
    );
    let route_buf = parts
        .saturating_mul(S3_FLAT_CHUNK_PAYLOAD as u64)
        .saturating_add(w.saturating_mul(S3_FLAT_CHUNK_PAYLOAD as u64))
        .max(w.saturating_mul(flat_single_parent_worker_bytes(sigma, w)));
    let shard_buf = parts
        .saturating_mul(4 * S3_FLAT_SHARD_BUF as u64)
        .saturating_add(w.saturating_mul(S3_FLAT_SHARD_BUF as u64));
    (m + 1) * 8
        + m * 8
        + m.div_ceil(8)
        + n.div_ceil(S3_OCC_BLOCK) * 8
        + S3_READER_CACHE_BYTES
        + w.saturating_mul((S3_QCUR_RING * S3_CACHE_BLOCK_BYTES) as u64)
        + w.saturating_mul(partition_ws)
        + leaf_workspace
        + route_buf
        + shard_buf
        + bucket_order
        + w * (2 * sigma as u64 * S3_SORTWS_BYTES_PER_KEY
            + 4096
            + S3_FLAT_SPOOL_MERGE_PER_WORKER_BYTES)
}

fn mmap_readonly(path: &Path) -> Result<memmap2::Mmap> {
    let f = File::open(path).with_context(|| format!("open {}", path.display()))?;
    Ok(unsafe { memmap2::Mmap::map(&f)? })
}

struct IdsView {
    map: memmap2::Mmap,
    m: u64,
    k: u64,
    w: usize,
}

impl IdsView {
    fn open(path: &Path) -> Result<Self> {
        let map = mmap_readonly(path)?;
        ensure!(
            map.len() >= COL_HEADER as usize && &map[0..8] == IDS_MAGIC,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad compact PFP ids header in {}",
            path.display()
        );
        let m = u64::from_le_bytes(map[8..16].try_into().unwrap());
        let k = u64::from_le_bytes(map[16..24].try_into().unwrap());
        let w = u64::from_le_bytes(map[24..32].try_into().unwrap());
        ensure!(
            (1..=8).contains(&w)
                && w as u8 == col_width_for(k.saturating_sub(1))
                && m > 0
                && k > 0
                && map.len() as u64 == COL_HEADER + m * w,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad compact PFP ids geometry in {}",
            path.display()
        );
        Ok(Self { map, m, k, w: w as usize })
    }
    #[inline]
    fn id(&self, i: u64) -> u64 {
        let at = COL_HEADER as usize + i as usize * self.w;
        read_packed_at(&self.map, at, self.w)
    }
}

struct TypeView {
    map: memmap2::Mmap,
    k: u64,
    m: u64,
    n: u64,
    terminal: u64,
    fw: usize,
    sw: usize,
}

impl TypeView {
    fn open(path: &Path) -> Result<Self> {
        let map = mmap_readonly(path)?;
        ensure!(
            map.len() >= COL_HEADER as usize && &map[0..8] == TYPE_MAGIC,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad XSCTYP01 header in {}",
            path.display()
        );
        let k = u64::from_le_bytes(map[8..16].try_into().unwrap());
        let m = u64::from_le_bytes(map[16..24].try_into().unwrap());
        let n = u64::from_le_bytes(map[24..32].try_into().unwrap());
        let terminal = u64::from_le_bytes(map[32..40].try_into().unwrap());
        let fw = u64::from_le_bytes(map[40..48].try_into().unwrap());
        let sw = u64::from_le_bytes(map[48..56].try_into().unwrap());
        ensure!(
            k > 0
                && m > 0
                && n > 0
                && terminal < k
                && (1..=8).contains(&fw)
                && (1..=8).contains(&sw)
                && fw as u8 == col_width_for(m)
                && sw as u8 == col_width_for(n)
                && map.len() as u64 == COL_HEADER + k * (fw + sw),
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad XSCTYP01 geometry in {}",
            path.display()
        );
        Ok(Self { map, k, m, n, terminal, fw: fw as usize, sw: sw as usize })
    }
    #[inline]
    fn freq(&self, i: u64) -> u64 {
        let at = COL_HEADER as usize + i as usize * self.fw;
        read_packed_at(&self.map, at, self.fw)
    }
    #[inline]
    fn stride(&self, i: u64) -> u64 {
        let at = COL_HEADER as usize + self.k as usize * self.fw + i as usize * self.sw;
        read_packed_at(&self.map, at, self.sw)
    }
}

struct InvView {
    map: memmap2::Mmap,
    m: u64,
    w: usize,
}

impl InvView {
    /// Synthetic geometry check for the packed inverse column: the width is
    /// `col_width(m)` and the extent is the 64-byte header plus `m` values.
    fn geometry_ok(m: u64, w: u64, len: u64) -> bool {
        m > 0 && (1..=8).contains(&w) && w as u8 == col_width_for(m) && len == COL_HEADER + m * w
    }
    fn open(path: &Path) -> Result<Self> {
        let map = mmap_readonly(path)?;
        ensure!(
            map.len() >= COL_HEADER as usize && &map[0..8] == INV_MAGIC,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad compact PFP inverse header in {}",
            path.display()
        );
        let m = u64::from_le_bytes(map[8..16].try_into().unwrap());
        let w = u64::from_le_bytes(map[16..24].try_into().unwrap());
        ensure!(
            Self::geometry_ok(m, w, map.len() as u64),
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad compact PFP inverse geometry in {}",
            path.display()
        );
        Ok(Self { map, m, w: w as usize })
    }
    #[inline]
    fn rank(&self, i: u64) -> u64 {
        let at = COL_HEADER as usize + i as usize * self.w;
        read_packed_at(&self.map, at, self.w)
    }
}

/// Occurrence prefix index (`occ_start`, `5*m` design / `8*m` actual) with a
/// block index for O(log occurrences-per-block) `occ_of_pos`.  Built before any
/// run allocation and validated against the PFP columns.
struct OccIndex {
    occ_start: Vec<u64>,
    m: u64,
    terminal_occ: u64,
    block_occ: Vec<u64>,
    nb: u64,
}

impl OccIndex {
    fn build(
        n: u64,
        ids: &IdsView,
        ty: &TypeView,
    ) -> Result<(Self, u64)> {
        ensure!(
            ids.m == ty.m && ids.k == ty.k && ty.n == n,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: PFP geometry mismatch"
        );
        let m = ids.m;
        let k = ids.k;
        // Dictionary census validation with no k-sized resident vectors.
        let mut owned_distinct = 0u64;
        let mut total_stride = 0u64;
        let mut freq_sum = 0u64;
        for id in 0..k {
            let f = ty.freq(id);
            let s = ty.stride(id);
            ensure!(
                f >= 1 && s >= 1,
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad PFP word census entry"
            );
            freq_sum = freq_sum
                .checked_add(f)
                .ok_or_else(|| anyhow!("TOKEN_INDEX_GLOBAL_TABLE_INVALID: frequency sum overflow"))?;
            owned_distinct = owned_distinct
                .checked_add(s)
                .ok_or_else(|| anyhow!("TOKEN_INDEX_GLOBAL_TABLE_INVALID: owned stride sum overflow"))?;
            total_stride = total_stride
                .checked_add(f.checked_mul(s).ok_or_else(|| anyhow!("TOKEN_INDEX_GLOBAL_TABLE_INVALID: stride product overflow"))?)
                .ok_or_else(|| anyhow!("TOKEN_INDEX_GLOBAL_TABLE_INVALID: total stride overflow"))?;
        }
        ensure!(
            freq_sum == m,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: word frequency sum mismatch"
        );
        ensure!(
            total_stride == n,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: owned occurrence stride sum mismatch"
        );
        ensure!(
            ty.freq(ty.terminal) == 1,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: repeated terminal word"
        );
        // Every word has frequency >= 1 and the frequencies sum to m, so the
        // prefix array (m + 1 u64) is large enough to double as the per-word
        // parse-frequency counter before it is filled with occurrence starts.
        ensure!(
            k <= m,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: dictionary larger than occurrence count"
        );
        let mut occ_start: Vec<u64> = vec![0u64; m as usize + 1];
        for occ in 0..m {
            let id = ids.id(occ);
            ensure!(
                id < k,
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: parse id outside dictionary"
            );
            let terminal = id == ty.terminal;
            ensure!(
                terminal == (occ + 1 == m),
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: terminal phrase must be the last occurrence"
            );
            occ_start[id as usize] = occ_start[id as usize]
                .checked_add(1)
                .ok_or_else(|| anyhow!("TOKEN_INDEX_GLOBAL_TABLE_INVALID: parse id frequency overflow"))?;
        }
        for id in 0..k {
            ensure!(
                occ_start[id as usize] == ty.freq(id),
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: parse id frequency mismatch"
            );
        }
        occ_start[..k as usize].fill(0);
        let mut pos = 0u64;
        for occ in 0..m {
            let id = ids.id(occ);
            ensure!(
                id < k,
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: parse id outside dictionary"
            );
            let stride = ty.stride(id);
            let rl = if id == ty.terminal { stride } else { stride + PFP_W };
            ensure!(
                pos.checked_add(stride).map(|v| v <= n).unwrap_or(false)
                    && pos.checked_add(rl).map(|v| v <= n).unwrap_or(false),
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: occurrence extent overflow"
            );
            occ_start[occ as usize] = pos;
            pos += stride;
        }
        ensure!(
            pos == n,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: owned-offset coverage mismatch"
        );
        occ_start[m as usize] = n;
        let nb = n.div_ceil(S3_OCC_BLOCK);
        let mut block_occ: Vec<u64> = vec![0u64; nb as usize];
        {
            let mut o = 0u64;
            for b in 0..nb {
                let p = b * S3_OCC_BLOCK;
                while o + 1 <= m && occ_start[(o + 1) as usize] <= p {
                    o += 1;
                }
                block_occ[b as usize] = o;
            }
        }
        Ok((
            Self { occ_start, m, terminal_occ: m - 1, block_occ, nb },
            owned_distinct,
        ))
    }

    #[inline]
    fn win_len(&self, p: u64, occ: u64) -> u64 {
        let o = occ as usize;
        let end = self.occ_start[o + 1] + if occ == self.terminal_occ { 0 } else { PFP_W };
        end - p
    }

    /// Block-indexed occurrence lookup (independent cross-check of the
    /// monotone `OccCursor` used by the layer p-sweeps; unit tests compare the
    /// two).
    #[allow(dead_code)]
    #[inline]
    fn occ_of(&self, p: u64) -> u64 {
        let b = (p / S3_OCC_BLOCK) as usize;
        let mut l = self.block_occ[b];
        let mut r = if b + 1 < self.nb as usize {
            self.block_occ[b + 1]
        } else {
            self.m
        };
        while l < r {
            let mid = (l + r + 1) / 2;
            if self.occ_start[mid as usize] <= p {
                l = mid;
            } else {
                r = mid - 1;
            }
        }
        l
    }

    #[inline]
    fn succ(&self, occ: u64, succ: &[u64]) -> u64 {
        if occ.checked_add(1).map(|next| next < self.m).unwrap_or(false) {
            succ[occ as usize]
        } else {
            0
        }
    }
}

/// Monotone occurrence cursor for an ascending-`p` sweep.  `occ_start` is
/// resident, so a p-ordered sweep resolves the owning occurrence (and from it
/// `win_len`) in O(1) amortized without the retired `wcap` extent or a random
/// lookup.
struct OccCursor {
    occ: u64,
}

impl OccIndex {
    #[inline]
    fn cursor(&self) -> OccCursor {
        OccCursor { occ: 0 }
    }
    /// Advance the monotone cursor to the occurrence owning `p`.  `p` must be
    /// non-decreasing across calls and `< n` (callers validate tape positions
    /// before calling).  The resident block index jumps directly to the last
    /// occurrence starting at or before `p`'s 4096-symbol block, so sparse
    /// ascending leaf positions advance in bounded within-block steps instead
    /// of walking every intervening occurrence across the corpus.
    #[inline]
    fn advance(&self, cur: &mut OccCursor, p: u64) -> u64 {
        let b = (p / S3_OCC_BLOCK) as usize;
        let jump = self.block_occ.get(b).copied().unwrap_or(0);
        let mut o = cur.occ.max(jump);
        while o + 1 <= self.m && self.occ_start[(o + 1) as usize] <= p {
            o += 1;
        }
        cur.occ = o;
        o
    }
}

/// Bounded ring-buffered sequential cursor over the global Q symbol source.
/// One layer sweep visits positions in ascending `p`, so `p + depth` moves
/// monotonically within the bounded lookahead window of the sweep; the
/// four-block ring loads each touched 4 KiB Q block at most once per layer and
/// never performs the per-run random page gather of the retired distribution.
const S3_QCUR_RING: usize = 4;

struct QCursor<'a> {
    q: &'a QSource,
    tags: [u64; S3_QCUR_RING],
    data: Vec<u8>,
}

impl<'a> QCursor<'a> {
    fn new(q: &'a QSource) -> Self {
        Self {
            q,
            tags: [u64::MAX; S3_QCUR_RING],
            data: vec![0u8; S3_QCUR_RING * S3_CACHE_BLOCK_BYTES],
        }
    }
    /// Symbol preceding position `p` (`Q[p-1]`, wrapping to `Q[n-1]` for
    /// `p == 0`) served by the same ascending cursor: the sweep visits `p` in
    /// ascending order, so the lookback index also ascends and stays within
    /// one 4 KiB block of the forward digit cursor.
    #[inline]
    fn prev_of(&mut self, p: u64, n: u64) -> Result<u32> {
        let i = if p == 0 { n - 1 } else { p - 1 };
        self.get(i)
    }
    #[inline]
    fn get(&mut self, i: u64) -> Result<u32> {
        match self.q {
            QSource::Mem(v) => {
                ensure!(
                    i < v.len() as u64,
                    "TOKEN_INDEX_GLOBAL_TABLE_INVALID: Q symbol index {i} outside in-memory tape"
                );
                Ok(v[i as usize])
            }
            QSource::Column(c) => {
                ensure!(
                    i < c.elems,
                    "TOKEN_INDEX_GLOBAL_TABLE_INVALID: Q symbol index {i} outside Q extent {}",
                    c.elems
                );
                let block = i / c.elems_per_block;
                let within = (i % c.elems_per_block) as usize;
                let slot = (block as usize) % S3_QCUR_RING;
                if self.tags[slot] != block {
                    let base = slot * S3_CACHE_BLOCK_BYTES;
                    c.copy_block(block, &mut self.data[base..base + S3_CACHE_BLOCK_BYTES])?;
                    self.tags[slot] = block;
                }
                Ok(read_packed_at(
                    &self.data,
                    slot * S3_CACHE_BLOCK_BYTES + within * c.width,
                    c.width,
                ) as u32)
            }
            QSource::Raw(r) => {
                ensure!(
                    i <= r.raw_len,
                    "SYMBOL_BOUNDARY_INVALID: Q symbol index {i} outside byte virtual-END tape"
                );
                if i == r.raw_len {
                    return Ok(0);
                }
                let block_bytes = crate::bounded::BYTE_Q_CACHE_BLOCK_BYTES;
                let block = i / block_bytes as u64;
                let within = (i % block_bytes as u64) as usize;
                let slot = (block as usize) % S3_QCUR_RING;
                if self.tags[slot] != block {
                    let base = slot * S3_CACHE_BLOCK_BYTES;
                    let valid = r.copy_block(block, &mut self.data[base..base + S3_CACHE_BLOCK_BYTES])?;
                    ensure!(
                        valid > 0,
                        "SYMBOL_BOUNDARY_INVALID: raw Q block {block} short read"
                    );
                    self.tags[slot] = block;
                }
                let raw = self.data[slot * S3_CACHE_BLOCK_BYTES + within];
                let code = r.raw_byte_code(raw);
                ensure!(
                    code != 0,
                    "SYMBOL_BOUNDARY_INVALID: raw byte {raw} at Q index {i} is absent from the dense map"
                );
                Ok(code)
            }
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Hash)]
enum RunKind {
    /// One 17-bit Normal symbol digit per token depth: bucket 0 is the Eof
    /// destination (window exhausted) and buckets `1..=sigma` are the exact
    /// symbol digits in ascending order.  This one layer is lexicographically
    /// identical to the retired 9-bit-then-8-bit two-stage radix.
    Normal { depth: u64 },
    /// Succ-resolved Eof run: positions share a window of length `depth` (they
    /// exited a `Normal { depth }` run through its Eof bucket) and are ordered
    /// by successor phrase bytes then position.  `depth` is part of the kind
    /// so one Eof layer holds positions from a single depth and the carried
    /// `sym_prev` extent is bounded by `m` (at most one position per
    /// occurrence has `win_len == depth`).
    Eof { stage: u8, depth: u64 },
    /// Final Eof stage: all positions share the finite window of length
    /// `depth` and the same successor rank, and order by position.
    Emit { depth: u64 },
}

/// Common-prefix lower bound shared by every position in a leaf of `kind`
/// (within one dense group).  `Normal { depth, .. }` groups share Q[..depth];
/// `Eof`/`Emit` groups share their finite window of length `depth`.
fn leaf_known_prefix(kind: &RunKind) -> u64 {
    match kind {
        RunKind::Normal { depth, .. }
        | RunKind::Eof { depth, .. }
        | RunKind::Emit { depth } => *depth,
    }
}

/// Structural boundary hint for a leaf whose previous non-empty rank sibling
/// is under the same parent group.  A Normal split at `depth` separates
/// distinct non-Eof buckets at symbol index `depth`, so a `Normal` sibling is
/// an exact no-read LCP; Eof successor-byte splits share at least the parent
/// window `depth` and need the exact Q tail.  `first_exact` records the exact
/// no-read structural shortcut in the leaf descriptor.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
struct LeafBoundaryHint {
    first_known: u64,
    first_exact: bool,
}

fn sibling_boundary_hint(
    parent_kind: &RunKind,
    prev_bucket: usize,
    bucket: usize,
) -> LeafBoundaryHint {
    match parent_kind {
        RunKind::Normal { depth, .. } => LeafBoundaryHint {
            first_known: *depth,
            first_exact: prev_bucket != 0 && bucket != 0,
        },
        RunKind::Eof { depth, .. } => LeafBoundaryHint {
            first_known: *depth,
            first_exact: false,
        },
        RunKind::Emit { .. } => LeafBoundaryHint::default(),
    }
}

/// Distribution bucket count for one digit stage of `kind`.
fn layer_nbuckets(kind: &RunKind, sigma: u32) -> Result<usize> {
    match kind {
        RunKind::Normal { .. } => Ok(1usize
            .checked_add(sigma as usize)
            .ok_or_else(|| anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: Normal bucket count overflow"))?),
        RunKind::Eof { .. } => Ok(256),
        RunKind::Emit { .. } => {
            bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: Emit run is never distributed")
        }
    }
}

/// Streaming S3 context: resident occurrence prefix + materialized `succ`,
/// bounded Q source, and the scratch directory for S3-LAYERFLAT flat layer
/// chunk/spool files (`workdir`).  There is no `wcap` extent: `win_len`
/// resolves through the resident `occ_start` cursor.
struct S3Ctx {
    n: u64,
    m: u64,
    sigma: u32,
    workers: usize,
    terminal_occ: u64,
    q: QSource,
    occ: OccIndex,
    succ: Vec<u64>,
    workdir: PathBuf,
    leaf_max: u64,
    next_run_id: std::sync::atomic::AtomicU64,
    /// Declared ordered-record projection for leaf spool columns and sinks.
    projection: RecordProjection,
    /// Unique terminal code of the tape (`Q[n-1]`); the BWT terminal symbol.
    terminal_code: u32,
    /// Diagnostic exact-LCP work counters (`lcp_q` calls and Q symbol bytes
    /// fetched through the bounded source; no random-page counter claim).
    lcp_calls: AtomicU64,
    lcp_bytes: AtomicU64,
}

impl S3Ctx {
    fn next_seg_path(&self, tag: &str) -> PathBuf {
        let id = self.next_run_id.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        self.workdir.join(format!("{tag}{id}.bin"))
    }
    #[inline]
    fn succ(&self, occ: u64) -> u64 {
        self.occ.succ(occ, &self.succ)
    }
    /// Exact linear-suffix LCP through the bounded Q source.  `known` is a
    /// proven common-prefix lower bound; the result is bounded by
    /// `n - max(p, q)` and never reads past either suffix end.  Total Q
    /// comparison work is bounded by the sum of residual adjacent LCP lengths
    /// (worst-case O(n^2) on pathologically periodic text); there is no silent
    /// cap or sampling, and `lcp_calls`/`lcp_bytes` expose the work.
    fn lcp_q(&self, p: u64, q: u64, known: u64) -> Result<u64> {
        ensure!(
            p < self.n && q < self.n,
            "ORDERED_RECORD_POSITION_INVALID: LCP position {p}/{q} outside tape length {}",
            self.n
        );
        ensure!(
            p != q,
            "ORDERED_RECORD_POSITION_INVALID: duplicate suffix position {p} in LCP pair"
        );
        let limit = self.n - p.max(q);
        ensure!(
            known <= limit,
            "ORDERED_RECORD_POSITION_INVALID: LCP lower bound {known} exceeds suffix bound {limit} for positions {p},{q}"
        );
        self.lcp_calls
            .fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let step_bytes = self.q.symbol_bytes().saturating_mul(2);
        let mut k = known;
        while k < limit {
            self.lcp_bytes
                .fetch_add(step_bytes, std::sync::atomic::Ordering::Relaxed);
            let a = self.q.get(p + k)?;
            let b = self.q.get(q + k)?;
            if a != b {
                break;
            }
            k += 1;
        }
        Ok(k)
    }
    fn lcp_counter_calls(&self) -> u64 {
        self.lcp_calls.load(std::sync::atomic::Ordering::Relaxed)
    }
    fn lcp_counter_bytes(&self) -> u64 {
        self.lcp_bytes.load(std::sync::atomic::Ordering::Relaxed)
    }
    /// Exact total-order comparator on two owned-window positions through the
    /// bounded Q reader.  `start` is a prefix depth already known equal for
    /// both positions (the MSD run depth); `cmp_total` starts at zero for
    /// cross-leaf/independent checks.
    fn cmp_from(
        &self,
        p: u64,
        op: u64,
        q: u64,
        oq: u64,
        start: u64,
    ) -> Result<std::cmp::Ordering> {
        use std::cmp::Ordering;
        if p == q {
            return Ok(Ordering::Equal);
        }
        let wp = self.occ.win_len(p, op);
        let wq = self.occ.win_len(q, oq);
        let mn = wp.min(wq);
        let mut k = start;
        while k < mn {
            let a = self.q.get(p + k)?;
            let b = self.q.get(q + k)?;
            if a != b {
                return Ok(a.cmp(&b));
            }
            k += 1;
        }
        if wp != wq {
            return Ok(wp.cmp(&wq));
        }
        let sp = self.succ(op);
        let sq = self.succ(oq);
        if sp != sq {
            return Ok(sp.cmp(&sq));
        }
        Ok(p.cmp(&q))
    }
    fn cmp_total(&self, p: u64, op: u64, q: u64, oq: u64) -> Result<std::cmp::Ordering> {
        self.cmp_from(p, op, q, oq, 0)
    }
}

struct SortWs {
    counts: Vec<u64>,
    touched: Vec<u32>,
    groups: Vec<(u32, usize, usize)>,
    tmp_slots: Vec<u32>,
    tmp_key: Vec<u32>,
}

impl SortWs {
    fn new(sigma: usize) -> Self {
        Self {
            counts: vec![0u64; sigma + 2],
            touched: Vec::new(),
            groups: Vec::new(),
            tmp_slots: Vec::new(),
            tmp_key: Vec::new(),
        }
    }
}

/// Leaf-local pre-gathered view: original leaf-order arrays plus one bounded
/// window per position and the precomputed successor rank per slot.  Sorting
/// permutes only 32-bit slot indices, so the pre-gathered windows are never
/// copied by MSD partitions or comparator sorts and stay aligned with their
/// position/occurrence/sym_prev slots.
struct LeafView<'a> {
    pos: &'a [u64],
    succ_key: &'a [u64],
    wlen: &'a [u64],
    win: &'a [u32],
}

impl<'a> LeafView<'a> {
    #[inline]
    fn slot_window(&self, slot: u32, k: usize) -> u32 {
        self.win[slot as usize * S3_WINDOW_SYMS + k]
    }

    fn cmp_slots_err(
        &self,
        a: u32,
        b: u32,
        start: u64,
        ctx: &S3Ctx,
        err: &mut Option<anyhow::Error>,
    ) -> std::cmp::Ordering {
        use std::cmp::Ordering;
        if a == b {
            return Ordering::Equal;
        }
        let si = a as usize;
        let sj = b as usize;
        let p = self.pos[si];
        let q = self.pos[sj];
        if p == q {
            return Ordering::Equal;
        }
        let wp = self.wlen[si];
        let wq = self.wlen[sj];
        let limit = wp.min(wq);
        let local_limit = limit.min(S3_WINDOW_SYMS as u64);
        let mut k = start;
        while k < local_limit {
            let x = self.slot_window(a, k as usize);
            let y = self.slot_window(b, k as usize);
            if x != y {
                return x.cmp(&y);
            }
            k += 1;
        }
        if k < limit {
            // Only windows longer than the 65-symbol pre-gather whose shared
            // prefix also exceeds it need the bounded Q reader here.
            while k < limit {
                let x = match ctx.q.get(p + k) {
                    Ok(v) => v,
                    Err(e) => {
                        if err.is_none() {
                            *err = Some(e);
                        }
                        return Ordering::Equal;
                    }
                };
                let y = match ctx.q.get(q + k) {
                    Ok(v) => v,
                    Err(e) => {
                        if err.is_none() {
                            *err = Some(e);
                        }
                        return Ordering::Equal;
                    }
                };
                if x != y {
                    return x.cmp(&y);
                }
                k += 1;
            }
        }
        if wp != wq {
            return wp.cmp(&wq);
        }
        let sp = self.succ_key[si];
        let sq = self.succ_key[sj];
        if sp != sq {
            return sp.cmp(&sq);
        }
        p.cmp(&q)
    }

    fn cmp_slots(&self, a: u32, b: u32, start: u64, ctx: &S3Ctx) -> Result<std::cmp::Ordering> {
        let mut err = None;
        let ord = self.cmp_slots_err(a, b, start, ctx, &mut err);
        if let Some(e) = err {
            Err(e)
        } else {
            Ok(ord)
        }
    }
}

fn sort_by_succ_p(slots: &mut [u32], _ctx: &S3Ctx, view: &LeafView<'_>) -> Result<()> {
    if slots.len() <= 1 {
        return Ok(());
    }
    // Sort slot indices by the precomputed successor keys and positions; no
    // repeated random successor-array extraction inside the comparison sort
    // and no per-leaf key-decoration allocation.
    ensure!(
        view.succ_key.len() >= view.pos.len(),
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf successor key width mismatch"
    );
    slots.sort_unstable_by(|&a, &b| {
        let ia = a as usize;
        let ib = b as usize;
        (view.succ_key[ia], view.pos[ia]).cmp(&(view.succ_key[ib], view.pos[ib]))
    });
    for i in 1..slots.len() {
        let ia = slots[i - 1] as usize;
        let ib = slots[i] as usize;
        let a = (view.succ_key[ia], view.pos[ia]);
        let b = (view.succ_key[ib], view.pos[ib]);
        ensure!(
            a < b,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: expansion order not strict within leaf"
        );
    }
    Ok(())
}

fn comparator_sort(
    slots: &mut [u32],
    ctx: &S3Ctx,
    view: &LeafView<'_>,
    start: u64,
) -> Result<()> {
    let mut err: Option<anyhow::Error> = None;
    if slots.len() <= 8 {
        // In-place insertion order for tiny groups: the comparator is a strict
        // total order on distinct positions, so the result equals any other
        // exact sort without an allocation or radix overhead.
        for i in 1..slots.len() {
            let s = slots[i];
            let mut j = i;
            while j > 0 {
                let ord = view.cmp_slots_err(s, slots[j - 1], start, ctx, &mut err);
                if ord != std::cmp::Ordering::Less {
                    break;
                }
                slots[j] = slots[j - 1];
                j -= 1;
            }
            slots[j] = s;
        }
    } else {
        slots.sort_unstable_by(|&a, &b| view.cmp_slots_err(a, b, start, ctx, &mut err));
    }
    if let Some(e) = err {
        return Err(e);
    }
    Ok(())
}

/// Verify adjacent slots are strictly increasing with the exact comparator
/// starting at the shared prefix depth already established for the slice.
fn verify_cmp_from(
    slots: &[u32],
    ctx: &S3Ctx,
    view: &LeafView<'_>,
    start: u64,
) -> Result<()> {
    for i in 1..slots.len() {
        ensure!(
            view.cmp_slots(slots[i - 1], slots[i], start, ctx)? == std::cmp::Ordering::Less,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: expansion order not strict within leaf"
        );
    }
    Ok(())
}

/// Eof/Emit runs have identical finite windows (same content and length), so
/// the exact total order is (successor phrase rank, position).
fn verify_succ_p(pos: &[u64], occs: &[u64], ctx: &S3Ctx) -> Result<()> {
    for i in 1..pos.len() {
        let a = (ctx.succ(occs[i - 1]), pos[i - 1]);
        let b = (ctx.succ(occs[i]), pos[i]);
        ensure!(
            a < b,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: expansion order not strict within leaf"
        );
    }
    Ok(())
}

/// Exact adjacent LCP for a sorted slot slice sharing a known prefix lower
/// bound `known`; `lcp[i]` is the LCP of sorted slots `i-1` and `i` (index 0
/// is the caller's boundary placeholder and is left untouched).
fn fill_sorted_lcp(
    ctx: &S3Ctx,
    view: &LeafView<'_>,
    slots: &[u32],
    known: u64,
    lcp: &mut [u64],
) -> Result<()> {
    ensure!(
        lcp.len() == slots.len(),
        "ORDERED_RECORD_POSITION_INVALID: leaf LCP slice length mismatch"
    );
    for i in 1..slots.len() {
        let p = view.pos[slots[i - 1] as usize];
        let q = view.pos[slots[i] as usize];
        lcp[i] = ctx.lcp_q(p, q, known)?;
    }
    Ok(())
}

/// Stable MSD refinement with exact depth-local verification.  All positions
/// in a Normal{depth,..} run share the prefix of length `depth`, so the
/// comparator starting at `depth` is the exact full comparator for the slice.
/// Every adjacent pair in the leaf is verified at its tightest shared depth:
/// partition boundaries after each child is ordered, comparator base cases
/// and identical-window successor groups directly.  When `lcp` is `Some`,
/// each partition boundary gets its exact structural divergence depth without
/// a Q read (distinct non-Eof buckets differ at `depth`); only residual
/// comparator leaves and key-0/successor ties pay `lcp_q`.
fn sort_slice(
    slots: &mut [u32],
    depth: u64,
    ctx: &S3Ctx,
    view: &LeafView<'_>,
    ws: &mut SortWs,
    mut lcp: Option<&mut [u64]>,
) -> Result<()> {
    let len = slots.len();
    if len <= 1 {
        return Ok(());
    }
    if let Some(buf) = lcp.as_deref() {
        ensure!(
            buf.len() == len,
            "ORDERED_RECORD_POSITION_INVALID: leaf LCP slice length mismatch"
        );
    }
    if len <= SORT_LEAF || depth >= PREFIX_CUTOFF {
        comparator_sort(slots, ctx, view, depth)?;
        verify_cmp_from(slots, ctx, view, depth)?;
        if let Some(buf) = lcp.as_deref_mut() {
            fill_sorted_lcp(ctx, view, slots, depth, buf)?;
        }
        return Ok(());
    }
    ws.touched.clear();
    ws.tmp_key.resize(len, 0);
    for i in 0..len {
        let s = slots[i];
        let wl = view.wlen[s as usize];
        let key = if wl <= depth {
            0u32
        } else {
            let sym = view.slot_window(s, depth as usize);
            ensure!(
                sym < ctx.sigma,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: symbol outside alphabet in expansion"
            );
            sym + 1
        };
        ws.tmp_key[i] = key;
        if ws.counts[key as usize] == 0 {
            ws.touched.push(key);
        }
        ws.counts[key as usize] += 1;
    }
    ws.touched.sort_unstable();
    if ws.touched.len() == 1 {
        // Unary level: skip the stable copy and refine at the next depth.
        let k = ws.touched[0];
        ws.counts[k as usize] = 0;
        ws.touched.clear();
        if k == 0 {
            sort_by_succ_p(slots, ctx, view)?;
            if let Some(buf) = lcp.as_deref_mut() {
                fill_sorted_lcp(ctx, view, slots, depth, buf)?;
            }
            return Ok(());
        }
        return sort_slice(slots, depth + 1, ctx, view, ws, lcp);
    }
    let mut start = 0usize;
    ws.groups.clear();
    for &k in &ws.touched {
        let c = ws.counts[k as usize] as usize;
        ws.counts[k as usize] = start as u64;
        ws.groups.push((k, start, c));
        start += c;
    }
    ws.tmp_slots.resize(len, 0);
    for i in 0..len {
        let k = ws.tmp_key[i] as usize;
        let at = ws.counts[k] as usize;
        ws.tmp_slots[at] = slots[i];
        ws.counts[k] += 1;
    }
    slots.copy_from_slice(&ws.tmp_slots);
    for &k in &ws.touched {
        ws.counts[k as usize] = 0;
    }
    let groups = std::mem::take(&mut ws.groups);
    // The product LAYERFLAT residual path reaches this routine only at
    // `depth >= PREFIX_CUTOFF` (handled by the bounded comparator above), so
    // an inner rayon pool is disabled here; group refinement stays in the
    // owning worker lane and never starts a host-wide global rayon pool.
    let mut result = Ok(());
    let mut rest_slots: &mut [u32] = slots;
    let mut rest_lcp: Option<&mut [u64]> = lcp.as_deref_mut();
    for &(k, _gs, gc) in &groups {
        let (ss, next_slots) = rest_slots.split_at_mut(gc);
        rest_slots = next_slots;
        let cur_lcp = rest_lcp.take();
        let (ls, next_lcp) = match cur_lcp {
            Some(buf) => {
                let (a, b) = buf.split_at_mut(gc);
                (Some(a), Some(b))
            }
            None => (None, None),
        };
        rest_lcp = next_lcp;
        if gc <= 1 {
            continue;
        }
        let r = if k == 0 {
            match sort_by_succ_p(ss, ctx, view) {
                Ok(()) => {
                    if let Some(buf) = ls {
                        fill_sorted_lcp(ctx, view, ss, depth, buf)
                    } else {
                        Ok(())
                    }
                }
                Err(e) => Err(e),
            }
        } else {
            sort_slice(ss, depth + 1, ctx, view, ws, ls)
        };
        if let Err(e) = r {
            result = Err(e);
            break;
        }
    }
    ws.groups = groups;
    if result.is_err() {
        return result;
    }
    // Every group is ordered: verify the adjacent group boundaries at their
    // shared prefix depth and fill exact structural LCPs.
    let mut off = 0usize;
    let mut prev_last: Option<u32> = None;
    let mut prev_key: Option<u32> = None;
    for &(k, _gs, gc) in &ws.groups {
        let first = slots[off];
        let last = slots[off + gc - 1];
        if let Some(ps) = prev_last {
            if view.cmp_slots(ps, first, depth, ctx)? != std::cmp::Ordering::Less {
                return Err(anyhow!(
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: expansion order not strict within leaf"
                ));
            }
            if let Some(buf) = lcp.as_deref_mut() {
                let pk = prev_key.unwrap_or(0);
                if pk != 0 && k != 0 {
                    let pp = view.pos[ps as usize];
                    let fp = view.pos[first as usize];
                    let limit = ctx.n - pp.max(fp);
                    ensure!(
                        depth <= limit,
                        "ORDERED_RECORD_POSITION_INVALID: structural LCP {depth} exceeds suffix bound {limit}"
                    );
                    buf[off] = depth;
                } else {
                    let pp = view.pos[ps as usize];
                    let fp = view.pos[first as usize];
                    buf[off] = ctx.lcp_q(pp, fp, depth)?;
                }
            }
        }
        prev_last = Some(last);
        prev_key = Some(k);
        off += gc;
    }
    Ok(())
}

fn sort_leaf(
    kind: &RunKind,
    slots: &mut [u32],
    ctx: &S3Ctx,
    view: &LeafView<'_>,
    ws: &mut SortWs,
    lcp: Option<&mut [u64]>,
) -> Result<()> {
    match kind {
        RunKind::Eof { .. } | RunKind::Emit { .. } => {
            if slots.len() <= 1 {
                return Ok(());
            }
            sort_by_succ_p(slots, ctx, view)?;
            if let Some(buf) = lcp {
                fill_sorted_lcp(ctx, view, slots, leaf_known_prefix(kind), buf)?;
            }
            Ok(())
        }
        RunKind::Normal { depth, .. } => {
            sort_slice(slots, *depth, ctx, view, ws, lcp)
        }
    }
}

/// Byte width of the successor phrase rank for Eof-run MSD distribution
/// (`inv.rank` lies in `1..=m`): geometry-derived width, one uniform path for
/// every `m` (5 bytes once `m` exceeds 2^32).
fn s3_succ_bytes(m: u64) -> u8 {
    (((u64::BITS - m.max(1).leading_zeros()) + 7) / 8).clamp(1, 8) as u8
}

fn child_kind_of(kind: &RunKind, bucket: usize, succ_bytes: u8) -> Result<RunKind> {
    match kind {
        RunKind::Normal { depth } => {
            if bucket == 0 {
                Ok(RunKind::Eof { stage: 0, depth: *depth })
            } else {
                Ok(RunKind::Normal { depth: depth + 1 })
            }
        }
        RunKind::Eof { stage, depth } => {
            ensure!(
                *stage < succ_bytes,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: Eof distribution stage overflow"
            );
            if *stage + 1 == succ_bytes {
                Ok(RunKind::Emit { depth: *depth })
            } else {
                Ok(RunKind::Eof { stage: stage + 1, depth: *depth })
            }
        }
        RunKind::Emit { .. } => {
            bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: Emit run is never distributed")
        }
    }
}

// ---------------------------------------------------------------- S3-LAYERFLAT
//
// Flat p-ordered residue stream per layer: each active record is a
// delta-`p` varint plus a compact dense group id.  A layer sweep heap-merges
// the p-ordered active shards and writes route records to `P = 2^part_bits`
// logical partitions by the high bits of the dense parent id.  Partitions are
// processed in dense-id order; inside one partition the records are grouped by
// `(low parent id, bucket)` to assign dense child ids and rank bases in exact
// global lexicographic order.  There are no per-group inodes, descriptors or
// merge heaps.  Normal groups keep splitting until they are singletons or hit
// `PREFIX_CUTOFF=64` (the only residual comparator leaves that gather Q
// windows); Eof/Emit order by `(succ, p)`.  Every route record carries the
// sweep-captured `prev_sym = Q[p-1]` bit-packed beside the bucket and gid
// fields, so leaf emission never reads Q in dense-gid (scattered-position)
// order.  Leaves are written to per-layer rank-ordered spools and the final
// k-way merge emits BWT/SA-samples/counts/digest in exact rank order.

#[derive(Clone, Copy, Debug)]
struct FlatOpts {
    part_bits: u32,
    part_max_rec: usize,
    single_parent_rec: u64,
}

impl Default for FlatOpts {
    fn default() -> Self {
        Self {
            part_bits: S3_FLAT_PART_BITS,
            part_max_rec: S3_FLAT_PART_MAX_REC,
            single_parent_rec: S3_FLAT_SINGLE_PARENT_REC,
        }
    }
}

#[inline]
fn flat_bytes_for(max_value: u64) -> usize {
    if max_value == 0 {
        1
    } else {
        (((u64::BITS - max_value.leading_zeros()) + 7) / 8) as usize
    }
}

/// Exact bit width needed for values `0..=max_value`.
#[inline]
fn flat_bits_for(max_value: u64) -> usize {
    (u64::BITS - max_value.leading_zeros()) as usize
}

/// Bits needed to carry a BWT symbol (`0..sigma-1`) in a flat route record.
#[inline]
fn flat_prev_bits(sigma: u32) -> usize {
    flat_bits_for(u64::from(sigma.saturating_sub(1)))
}

#[inline]
fn flat_fits_bits(v: u64, bits: usize) -> bool {
    if bits >= 64 {
        true
    } else if bits == 0 {
        v == 0
    } else {
        (v >> bits) == 0
    }
}

/// Pack a short little-endian bitfield sequence into `out`, returning the
/// number of bytes written.  The fixed route-record fields total at most
/// 120 bits (24-bit bucket + 64-bit gid + 32-bit symbol).
fn flat_pack_fields(out: &mut [u8], fields: &[(u64, usize)]) -> Result<usize> {
    let mut acc = 0u128;
    let mut at = 0usize;
    for &(v, bits) in fields {
        ensure!(
            bits <= 64 && at + bits <= 128,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat route bitfield overflow"
        );
        ensure!(
            flat_fits_bits(v, bits),
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat route field {v} exceeds {bits} bits"
        );
        if bits > 0 {
            acc |= u128::from(v) << at;
            at += bits;
        }
    }
    let nbytes = (at + 7) / 8;
    ensure!(
        nbytes <= out.len(),
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat route bitfield exceeds output buffer"
    );
    for (i, b) in out.iter_mut().enumerate().take(nbytes) {
        *b = ((acc >> (8 * i)) & 0xff) as u8;
    }
    Ok(nbytes)
}

fn flat_unpack_fields(buf: &[u8], bits: &[usize], out: &mut [u64]) -> Result<()> {
    ensure!(
        bits.len() == out.len(),
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat route bitfield shape mismatch"
    );
    let total: usize = bits.iter().sum();
    ensure!(
        total <= 128,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat route bitfield overflow"
    );
    let nbytes = (total + 7) / 8;
    ensure!(
        buf.len() >= nbytes,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated flat route record"
    );
    let mut acc = 0u128;
    for (i, &b) in buf.iter().enumerate().take(nbytes) {
        acc |= u128::from(b) << (8 * i);
    }
    let mut at = 0usize;
    for (slot, &b) in out.iter_mut().zip(bits.iter()) {
        let mask: u128 = if b == 0 {
            0
        } else if b >= 64 {
            u128::from(u64::MAX)
        } else {
            (1u128 << b) - 1
        };
        *slot = if b == 0 { 0 } else { ((acc >> at) & mask) as u64 };
        at += b;
    }
    Ok(())
}

/// Exact bit width of one leaf-spool BWT symbol (`17` for the token alphabet).
/// Spool payloads pack symbols continuously LSB-first at this width
/// (`17/8 = 2.125 B/symbol`) instead of the byte-aligned 3 B fixed width; the
/// final BWT writer expands every symbol back to the existing packed format
/// byte-identically.
#[inline]
fn flat_spool_sym_bits(sigma: u32) -> usize {
    flat_prev_bits(sigma).max(1)
}

#[inline]
fn flat_gid_width(n: u64) -> usize {
    flat_bytes_for(n.saturating_sub(1))
}

#[inline]
fn encode_varint_into(out: &mut [u8], mut v: u64) -> usize {
    let mut n = 0usize;
    while v >= 0x80 {
        out[n] = (v as u8) | 0x80;
        v >>= 7;
        n += 1;
    }
    out[n] = v as u8;
    n + 1
}

fn write_varint_writer<W: Write>(w: &mut W, v: u64) -> Result<()> {
    let mut b = [0u8; 10];
    let n = encode_varint_into(&mut b, v);
    w.write_all(&b[..n])?;
    Ok(())
}

fn decode_varint_slice(buf: &[u8]) -> Result<(u64, usize)> {
    let mut v = 0u64;
    let mut shift = 0u32;
    let mut at = 0usize;
    loop {
        ensure!(
            at < buf.len(),
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated varint in flat layer record"
        );
        let b = buf[at];
        at += 1;
        v |= u64::from(b & 0x7f) << shift;
        if b & 0x80 == 0 {
            break;
        }
        shift += 7;
        ensure!(
            shift < 64,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: varint overflow in flat layer record"
        );
    }
    Ok((v, at))
}

#[inline]
fn put_packed(out: &mut [u8], v: u64, width: usize) -> usize {
    for j in 0..width {
        out[j] = ((v >> (8 * j)) & 0xff) as u8;
    }
    width
}

/// Small buffered sequential file reader for spool descriptors/payloads and
/// active descriptor streams.  All reads are sequential (no whole-file mmap).
struct BufFileReader {
    f: File,
    buf: Vec<u8>,
    pos: usize,
    len: usize,
    eof: bool,
    pos_abs: u64,
}

impl BufFileReader {
    fn open(path: &Path, cap: usize) -> Result<Self> {
        let f = File::open(path).with_context(|| format!("open {}", path.display()))?;
        Ok(Self {
            f,
            buf: vec![0u8; cap.max(1)],
            pos: 0,
            len: 0,
            eof: false,
            pos_abs: 0,
        })
    }
    fn open_at(path: &Path, cap: usize, skip: u64) -> Result<Self> {
        let mut f = File::open(path).with_context(|| format!("open {}", path.display()))?;
        f.seek(std::io::SeekFrom::Start(skip))?;
        Ok(Self {
            f,
            buf: vec![0u8; cap.max(1)],
            pos: 0,
            len: 0,
            eof: false,
            pos_abs: skip,
        })
    }
    fn refill(&mut self) -> Result<bool> {
        if self.eof {
            return Ok(false);
        }
        let n = self.f.read(&mut self.buf)?;
        if n == 0 {
            self.eof = true;
            self.pos = 0;
            self.len = 0;
            return Ok(false);
        }
        self.pos = 0;
        self.len = n;
        Ok(true)
    }
    #[inline]
    fn read_byte_opt(&mut self) -> Result<Option<u8>> {
        if self.pos >= self.len && !self.refill()? {
            return Ok(None);
        }
        let b = self.buf[self.pos];
        self.pos += 1;
        self.pos_abs += 1;
        Ok(Some(b))
    }
    #[inline]
    fn read_byte(&mut self) -> Result<u8> {
        self.read_byte_opt()?.ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated flat spool stream")
        })
    }
    fn read_varint(&mut self) -> Result<u64> {
        let first = self.read_byte()?;
        self.finish_varint(first)
    }
    fn read_varint_opt(&mut self) -> Result<Option<u64>> {
        let first = match self.read_byte_opt()? {
            Some(b) => b,
            None => return Ok(None),
        };
        self.finish_varint(first).map(Some)
    }
    fn finish_varint(&mut self, first: u8) -> Result<u64> {
        let mut v = u64::from(first & 0x7f);
        let mut shift = 7u32;
        if first & 0x80 != 0 {
            loop {
                let b = self.read_byte()?;
                v |= u64::from(b & 0x7f) << shift;
                if b & 0x80 == 0 {
                    break;
                }
                shift += 7;
                ensure!(
                    shift < 64,
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: varint overflow in flat spool"
                );
            }
        }
        Ok(v)
    }
    fn read_exact_into(&mut self, out: &mut [u8]) -> Result<()> {
        let mut i = 0usize;
        while i < out.len() {
            if self.pos >= self.len && !self.refill()? {
                bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated flat spool stream");
            }
            let take = (self.len - self.pos).min(out.len() - i);
            out[i..i + take].copy_from_slice(&self.buf[self.pos..self.pos + take]);
            self.pos += take;
            self.pos_abs += take as u64;
            i += take;
        }
        Ok(())
    }
    fn read_u64(&mut self) -> Result<u64> {
        let mut b = [0u8; 8];
        self.read_exact_into(&mut b)?;
        Ok(u64::from_le_bytes(b))
    }
}

/// Release the fully consumed 4 KiB-aligned blocks of a scratch extent with
/// `fallocate(PUNCH_HOLE | KEEP_SIZE)`.  Only blocks fully inside the consumed
/// range are punched; partial boundary blocks stay intact for neighbouring
/// frames/segments.  This keeps the live S3-LAYERFLAT scratch projection equal
/// to the unconsumed route/active/shard extents instead of the cumulative
/// layer extent.
fn punch_file_range(f: &File, start: u64, end: u64) {
    let a = (start + 4095) & !4095u64;
    let b = end & !4095u64;
    if b > a {
        unsafe {
            libc::fallocate(
                f.as_raw_fd(),
                libc::FALLOC_FL_PUNCH_HOLE | libc::FALLOC_FL_KEEP_SIZE,
                a as libc::off_t,
                (b - a) as libc::off_t,
            );
        }
    }
}

/// Per-reader consumed-frame punch accumulator.  A sequential stream's frames
/// are contiguous only when no other live stream interleaves frames in the
/// same packed chunk file; adjacent frame ranges are coalesced into one
/// `fallocate` while separated ranges are retained and flushed at the batch
/// threshold or reader drop so the unpunctured prefix stays bounded.
struct PunchBatch {
    ranges: Vec<(u64, u64)>,
    bytes: u64,
}

impl PunchBatch {
    fn new() -> Self {
        Self {
            ranges: Vec::new(),
            bytes: 0,
        }
    }
    #[inline]
    fn push(&mut self, f: &File, start: u64, end: u64) {
        if end <= start {
            return;
        }
        match self.ranges.last_mut() {
            Some(last) if start <= last.1 => {
                if end > last.1 {
                    self.bytes = self.bytes.saturating_add(end - last.1);
                    last.1 = end;
                }
            }
            _ => {
                self.ranges.push((start, end));
                self.bytes = self.bytes.saturating_add(end - start);
            }
        }
        if self.bytes >= S3_FLAT_SHARD_PUNCH_BATCH
            || self.ranges.len() >= S3_FLAT_PUNCH_BATCH_RANGES
        {
            self.flush(f);
        }
    }
    fn flush(&mut self, f: &File) {
        for (start, end) in self.ranges.drain(..) {
            punch_file_range(f, start, end);
        }
        self.bytes = 0;
    }
}

fn open_chunk_file(path: &Path) -> Result<File> {
    let f = OpenOptions::new()
        .read(true)
        .write(true)
        .open(path)
        .with_context(|| format!("open {}", path.display()))?;
    let mut hdr = [0u8; S3_FLAT_FILE_HDR as usize];
    read_at_full(&f, 0, &mut hdr)?;
    ensure!(
        &hdr[0..8] == &S3_FLAT_FILE_MAGIC,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: bad flat chunk file header in {}",
        path.display()
    );
    Ok(f)
}

/// Bounded first-read grain for a flat chunk frame.  Reading the whole
/// payload buffer for every frame over-read tiny frames (and copied adjacent
/// frames) by up to 32x on the route streams; the first read covers the
/// header plus a small payload prefix, then the exact remaining `plen` bytes
/// are read.  Returns `(next_off, payload_len)` and leaves the payload at
/// `buf[HDR..HDR+plen]`.
const S3_FLAT_CHUNK_FIRST_READ: usize = 8 * 1024;

fn load_chunk_frame(file: &File, off: u64, buf: &mut Vec<u8>, label: &str) -> Result<(u64, usize)> {
    let first = (S3_FLAT_CHUNK_HDR + S3_FLAT_CHUNK_PAYLOAD).min(S3_FLAT_CHUNK_FIRST_READ);
    if buf.len() < first {
        buf.resize(first, 0);
    }
    let mut got = 0usize;
    while got < first {
        let n = file.read_at(&mut buf[got..first], off + got as u64)?;
        if n == 0 {
            break;
        }
        got += n;
    }
    ensure!(
        got >= S3_FLAT_CHUNK_HDR,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated flat {label} chunk chain"
    );
    let next = u64::from_le_bytes(buf[0..8].try_into().unwrap());
    let plen = u32::from_le_bytes(buf[8..12].try_into().unwrap()) as usize;
    ensure!(
        plen > 0 && plen <= S3_FLAT_CHUNK_PAYLOAD,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: bad flat {label} chunk length {plen}"
    );
    let total = S3_FLAT_CHUNK_HDR + plen;
    if buf.len() < total {
        buf.resize(total, 0);
    }
    while got < total {
        let n = file.read_at(&mut buf[got..total], off + got as u64)?;
        if n == 0 {
            break;
        }
        got += n;
    }
    ensure!(
        got >= total,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated flat {label} chunk frame"
    );
    Ok((next, plen))
}

/// Packed bounded-fanout chunk file: one physical file holds `streams` logical
/// p-ordered streams.  Each stream is a chain of variable-length frames
/// `[next_off u64][len u32][payload]`; per-stream aggregation uses one bounded
/// in-memory buffer (`S3_FLAT_CHUNK_PAYLOAD`), never per-stream inodes or
/// per-group state.  Records are never split across frames.
struct FlatChunkWriter {
    file: File,
    file_len: u64,
    alloc: Option<Arc<AtomicU64>>,
    payload_cap: usize,
    heads: Vec<u64>,
    tails: Vec<u64>,
    bufs: Vec<Vec<u8>>,
    frames_written: Vec<u64>,
    last_frame: Vec<u64>,
}

impl FlatChunkWriter {
    fn new(path: &Path, streams: usize, payload_cap: usize) -> Result<Self> {
        ensure!(
            payload_cap >= 64,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat chunk payload too small"
        );
        let file = OpenOptions::new()
            .create(true)
            .truncate(true)
            .read(true)
            .write(true)
            .open(path)
            .with_context(|| format!("create {}", path.display()))?;
        let mut hdr = [0u8; S3_FLAT_FILE_HDR as usize];
        hdr[0..8].copy_from_slice(&S3_FLAT_FILE_MAGIC);
        file.write_all_at(&hdr, 0)?;
        Ok(Self {
            file,
            file_len: S3_FLAT_FILE_HDR,
            alloc: None,
            payload_cap,
            heads: vec![0u64; streams],
            tails: vec![0u64; streams],
            bufs: (0..streams).map(|_| Vec::new()).collect(),
            frames_written: vec![0u64; streams],
            last_frame: vec![0u64; streams],
        })
    }
    /// Open the same packed chunk file concurrently for one route-sweep block
    /// worker.  Frame extents are handed out by the shared bump allocator, so
    /// each worker owns its disjoint partition streams without a shared lock.
    fn open_shared(
        path: &Path,
        streams: usize,
        payload_cap: usize,
        alloc: Arc<AtomicU64>,
    ) -> Result<Self> {
        ensure!(
            payload_cap >= 64,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat chunk payload too small"
        );
        let file = OpenOptions::new()
            .read(true)
            .write(true)
            .open(path)
            .with_context(|| format!("open {}", path.display()))?;
        Ok(Self {
            file,
            file_len: 0,
            alloc: Some(alloc),
            payload_cap,
            heads: vec![0u64; streams],
            tails: vec![0u64; streams],
            bufs: (0..streams).map(|_| Vec::new()).collect(),
            frames_written: vec![0u64; streams],
            last_frame: vec![0u64; streams],
        })
    }
    fn flush_stream(&mut self, s: usize) -> Result<()> {
        if self.bufs[s].len() <= S3_FLAT_CHUNK_HDR {
            return Ok(());
        }
        let payload_len = self.bufs[s].len() - S3_FLAT_CHUNK_HDR;
        let frame_len = S3_FLAT_CHUNK_HDR as u64 + payload_len as u64;
        let off = match &self.alloc {
            Some(alloc) => alloc.fetch_add(frame_len, Ordering::Relaxed),
            None => {
                let off = self.file_len;
                self.file_len += frame_len;
                off
            }
        };
        let buf = &mut self.bufs[s];
        buf[0..8].copy_from_slice(&0u64.to_le_bytes());
        buf[8..12].copy_from_slice(&(payload_len as u32).to_le_bytes());
        self.file.write_all_at(&buf[..], off)?;
        if self.tails[s] != 0 {
            let next = off.to_le_bytes();
            self.file.write_all_at(&next, self.tails[s])?;
        } else {
            self.heads[s] = off;
        }
        self.tails[s] = off;
        self.frames_written[s] += 1;
        self.last_frame[s] = off;
        self.bufs[s].truncate(S3_FLAT_CHUNK_HDR);
        Ok(())
    }
    fn push(&mut self, s: usize, rec: &[u8]) -> Result<()> {
        ensure!(
            rec.len() <= self.payload_cap,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat layer record {} B exceeds chunk payload {} B",
            rec.len(),
            self.payload_cap
        );
        ensure!(
            s < self.heads.len(),
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat partition stream overflow"
        );
        if self.bufs[s].is_empty() {
            let mut buf = Vec::with_capacity(S3_FLAT_CHUNK_HDR + self.payload_cap);
            buf.resize(S3_FLAT_CHUNK_HDR, 0);
            self.bufs[s] = buf;
        }
        if self.bufs[s].len() - S3_FLAT_CHUNK_HDR + rec.len() > self.payload_cap {
            self.flush_stream(s)?;
        }
        self.bufs[s].extend_from_slice(rec);
        Ok(())
    }
    fn finish_with_tails(mut self) -> Result<(Vec<u64>, Vec<u64>)> {
        for s in 0..self.heads.len() {
            self.flush_stream(s)?;
        }
        Ok((
            std::mem::take(&mut self.heads),
            std::mem::take(&mut self.tails),
        ))
    }
    fn finish(self) -> Result<Vec<u64>> {
        Ok(self.finish_with_tails()?.0)
    }
}

/// Contiguous position-range slice of one route stream: the chunk-frame chain
/// segment, its record count, and the delta base needed to decode its first
/// record without walking the earlier stream.  Parallel single-parent count and
/// scatter workers consume these slices independently.
#[derive(Clone, Copy, Debug)]
struct FlatRoutePBlock {
    head: u64,
    tail: u64,
    count: u64,
    prev_p_base: u64,
    /// Index into the layer's route-file list (`usize::MAX` means the task's
    /// own split-file handle when the p-blocks come from a recursive split).
    file: usize,
}

#[inline]
fn flat_pblock_range(p: u64, n: u64, ranges: usize) -> usize {
    if ranges <= 1 || n == 0 {
        return 0;
    }
    let idx = (u128::from(p) * ranges as u128) / u128::from(n);
    (idx as usize).min(ranges - 1)
}

fn flat_single_pblock_ranges(count: u64, lanes: usize, single_parent_rec: u64) -> usize {
    if lanes <= 1 || count <= single_parent_rec {
        return 1;
    }
    let by_rec = count.div_ceil(single_parent_rec.max(1));
    usize::try_from(by_rec)
        .unwrap_or(usize::MAX)
        .clamp(2, lanes)
}

/// Tracks position-range frame segments for one logical route stream.  Every
/// position-range boundary flushes the current chunk frame so each p-block is a
/// self-contained contiguous frame subchain in the already-linked stream.
struct FlatPBlockTrack {
    ranges: usize,
    file: usize,
    range: usize,
    head: u64,
    frame_base: u64,
    count: u64,
    prev_p_base: u64,
    blocks: Vec<FlatRoutePBlock>,
}

impl FlatPBlockTrack {
    fn disabled() -> Self {
        Self {
            ranges: 0,
            file: 0,
            range: usize::MAX,
            head: 0,
            frame_base: 0,
            count: 0,
            prev_p_base: 0,
            blocks: Vec::new(),
        }
    }
    fn new(ranges: usize, file: usize) -> Self {
        Self {
            ranges: ranges.max(1),
            file,
            ..Self::disabled()
        }
    }
    #[inline]
    fn enabled(&self) -> bool {
        self.ranges > 1
    }
    fn push_record(
        &mut self,
        writer: &mut FlatChunkWriter,
        s: usize,
        p: u64,
        n: u64,
        prev_before: u64,
        rec: &[u8],
    ) -> Result<()> {
        if self.enabled() {
            let r = flat_pblock_range(p, n, self.ranges);
            if self.range != r {
                self.flush_segment(writer, s)?;
                self.range = r;
                self.frame_base = writer.frames_written[s];
                self.head = 0;
                self.count = 0;
                self.prev_p_base = prev_before;
            }
        }
        writer.push(s, rec)?;
        if self.enabled() {
            if self.head == 0 && writer.frames_written[s] > self.frame_base {
                self.head = writer.last_frame[s];
            }
            self.count += 1;
        }
        Ok(())
    }
    fn flush_segment(&mut self, writer: &mut FlatChunkWriter, s: usize) -> Result<()> {
        if !self.enabled() || self.count == 0 {
            return Ok(());
        }
        writer.flush_stream(s)?;
        if self.head == 0 && writer.frames_written[s] > self.frame_base {
            self.head = writer.last_frame[s];
        }
        ensure!(
            self.head != 0,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty flat p-block frame"
        );
        self.blocks.push(FlatRoutePBlock {
            head: self.head,
            tail: writer.tails[s],
            count: self.count,
            prev_p_base: self.prev_p_base,
            file: self.file,
        });
        self.head = 0;
        self.count = 0;
        Ok(())
    }
    fn finish(&mut self, writer: &mut FlatChunkWriter, s: usize) -> Result<Vec<FlatRoutePBlock>> {
        self.flush_segment(writer, s)?;
        Ok(std::mem::take(&mut self.blocks))
    }
}

const FLAT_ROUTE_BUCKET_BITS: u32 = 17;
const FLAT_ROUTE_BUCKET_MASK: u32 = (1 << FLAT_ROUTE_BUCKET_BITS) - 1;
const FLAT_ROUTE_SLOT_SHIFT: u32 = FLAT_ROUTE_BUCKET_BITS;
const FLAT_ROUTE_SLOT_MASK: u32 = 0b11;
const FLAT_ROUTE_LEAF_TAG: u32 = FLAT_ROUTE_SLOT_MASK;

#[derive(Clone, Copy, Debug)]
struct FlatRouteRec {
    p: u64,
    /// Dense parent gid while grouping; active groups overwrite this with the
    /// assigned dense child gid before the p-ordered payload write.
    gid: u64,
    /// BWT symbol `Q[p-1]` carried compactly in the route record so leaf
    /// emission never reads Q in dense-gid (scattered-position) order.
    prev_sym: u32,
    /// Packed 17-bit distribution bucket in the low bits and the 2-bit leaf /
    /// child-slot tag in the high bits, keeping the record at 24 B.
    bucket_slot: u32,
}

impl FlatRouteRec {
    #[inline]
    fn new(p: u64, gid: u64, prev_sym: u32, bucket: usize) -> Result<Self> {
        ensure!(
            bucket <= FLAT_ROUTE_BUCKET_MASK as usize,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route distribution bucket {bucket} exceeds {FLAT_ROUTE_BUCKET_BITS} bits"
        );
        Ok(Self {
            p,
            gid,
            prev_sym,
            bucket_slot: (bucket as u32) | (FLAT_ROUTE_LEAF_TAG << FLAT_ROUTE_SLOT_SHIFT),
        })
    }
    #[inline]
    fn bucket(&self) -> usize {
        (self.bucket_slot & FLAT_ROUTE_BUCKET_MASK) as usize
    }
    #[inline]
    fn tag(&self) -> u32 {
        (self.bucket_slot >> FLAT_ROUTE_SLOT_SHIFT) & FLAT_ROUTE_SLOT_MASK
    }
    #[inline]
    fn is_leaf(&self) -> bool {
        self.tag() == FLAT_ROUTE_LEAF_TAG
    }
    #[inline]
    fn child_slot(&self) -> Option<usize> {
        if self.is_leaf() {
            None
        } else {
            Some(self.tag() as usize)
        }
    }
    #[inline]
    fn set_child_slot(&mut self, ci: usize) -> Result<()> {
        ensure!(
            ci < FLAT_ROUTE_LEAF_TAG as usize,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: child kind table overflow"
        );
        self.bucket_slot = (self.bucket_slot & FLAT_ROUTE_BUCKET_MASK)
            | ((ci as u32) << FLAT_ROUTE_SLOT_SHIFT);
        Ok(())
    }
}

/// Bit-packed fixed-field layout for one layer's route records.  `delta-p`
/// remains a leading byte varint; `bucket`, the dense gid field and the BWT
/// symbol are packed into `fixed_bytes()` little-endian bytes.  At the 17-bit
/// token alphabet this keeps the Normal route record near the W13-A slim
/// width while still carrying the exact symbol sequentially read during the
/// route sweep (no leaf-local Q reads).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct RouteRecLayout {
    bucket_bits: usize,
    gid_bits: usize,
    prev_bits: usize,
}

impl RouteRecLayout {
    fn new(kind: &RunKind, sigma: u32, gid_bits: usize) -> Result<Self> {
        ensure!(
            gid_bits <= 64,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat route gid width {gid_bits} exceeds 64 bits"
        );
        let bucket_bits = match kind {
            RunKind::Emit { .. } => 0,
            _ => {
                let nb = layer_nbuckets(kind, sigma)?;
                flat_bits_for(nb.saturating_sub(1) as u64)
            }
        };
        ensure!(
            bucket_bits <= FLAT_ROUTE_BUCKET_BITS as usize,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat route bucket width {bucket_bits} exceeds packed 17-bit bucket field"
        );
        let prev_bits = flat_prev_bits(sigma);
        ensure!(
            bucket_bits + gid_bits + prev_bits <= 128,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat route record bitfield overflow"
        );
        Ok(Self {
            bucket_bits,
            gid_bits,
            prev_bits,
        })
    }
    #[inline]
    fn fixed_bytes(&self) -> usize {
        (self.bucket_bits + self.gid_bits + self.prev_bits + 7) / 8
    }
}

fn encode_route_rec(
    out: &mut [u8; 32],
    layout: RouteRecLayout,
    bucket: u32,
    delta: u64,
    gid_field: u64,
    prev_sym: u32,
) -> Result<usize> {
    let n = encode_varint_into(out, delta);
    let fixed = layout.fixed_bytes();
    ensure!(
        n + fixed <= out.len(),
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route record exceeds stack buffer"
    );
    let fields = [
        (u64::from(bucket), layout.bucket_bits),
        (gid_field, layout.gid_bits),
        (u64::from(prev_sym), layout.prev_bits),
    ];
    let packed = flat_pack_fields(&mut out[n..n + fixed], &fields)?;
    Ok(n + packed)
}

fn decode_route_slice(
    slice: &[u8],
    gid_base: u64,
    layout: RouteRecLayout,
    prev_p: u64,
) -> Result<(FlatRouteRec, usize)> {
    let (delta, at) = decode_varint_slice(slice)?;
    let fixed = layout.fixed_bytes();
    ensure!(
        at + fixed <= slice.len(),
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated flat route record"
    );
    let mut fields = [0u64; 3];
    flat_unpack_fields(
        &slice[at..at + fixed],
        &[layout.bucket_bits, layout.gid_bits, layout.prev_bits],
        &mut fields,
    )?;
    let bucket = usize::try_from(fields[0]).map_err(|_| {
        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: route distribution bucket overflow")
    })?;
    let p = prev_p.checked_add(delta).ok_or_else(|| {
        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat route position overflow")
    })?;
    let rec = FlatRouteRec::new(p, gid_base | fields[1], fields[2] as u32, bucket)?;
    Ok((rec, at + fixed))
}

/// Sequential reader over one logical p-ordered route stream.  `gid_base` and
/// `layout.gid_bits` decode either the top-level compact low-id field or a raw
/// recursive-partition absolute dense id.
struct FlatRouteReader {
    file: Arc<File>,
    cur_off: u64,
    buf: Vec<u8>,
    pos: usize,
    len: usize,
    left: u64,
    prev_p: u64,
    started: bool,
    gid_base: u64,
    layout: RouteRecLayout,
    punch: bool,
    punch_batch: PunchBatch,
}

impl FlatRouteReader {
    fn new(
        file: Arc<File>,
        head: u64,
        count: u64,
        gid_base: u64,
        layout: RouteRecLayout,
        punch: bool,
    ) -> Self {
        Self::new_at(file, head, count, gid_base, layout, punch, 0)
    }
    #[allow(clippy::too_many_arguments)]
    fn new_at(
        file: Arc<File>,
        head: u64,
        count: u64,
        gid_base: u64,
        layout: RouteRecLayout,
        punch: bool,
        prev_p_base: u64,
    ) -> Self {
        Self {
            file,
            cur_off: head,
            buf: Vec::new(),
            pos: 0,
            len: 0,
            left: count,
            prev_p: prev_p_base,
            started: false,
            gid_base,
            layout,
            punch,
            punch_batch: PunchBatch::new(),
        }
    }
    fn load_chunk(&mut self) -> Result<()> {
        ensure!(
            self.cur_off != 0,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated flat route chunk chain"
        );
        let off = self.cur_off;
        let (next, plen) = load_chunk_frame(&self.file, off, &mut self.buf, "route")?;
        if self.punch {
            self.punch_batch
                .push(&self.file, off, off + S3_FLAT_CHUNK_HDR as u64 + plen as u64);
        }
        self.pos = S3_FLAT_CHUNK_HDR;
        self.len = S3_FLAT_CHUNK_HDR + plen;
        self.cur_off = next;
        Ok(())
    }
    fn next(&mut self) -> Result<Option<FlatRouteRec>> {
        if self.left == 0 {
            return Ok(None);
        }
        if self.pos >= self.len {
            self.load_chunk()?;
        }
        let (rec, used) = decode_route_slice(
            &self.buf[self.pos..self.len],
            self.gid_base,
            self.layout,
            self.prev_p,
        )?;
        ensure!(
            used <= self.len - self.pos,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat route record crosses chunk frame"
        );
        if self.started {
            ensure!(
                rec.p > self.prev_p,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route stream positions are not ascending"
            );
        }
        self.started = true;
        self.prev_p = rec.p;
        self.pos += used;
        self.left -= 1;
        Ok(Some(rec))
    }
}

impl Drop for FlatRouteReader {
    fn drop(&mut self) {
        if self.punch {
            self.punch_batch.flush(&self.file);
        }
    }
}

#[derive(Clone, Debug)]
enum FlatShard {
    Implicit { n: u64 },
    File {
        ext: u32,
        off: u64,
        len: u64,
        count: u64,
        gid_lo: u64,
        gid_hi: u64,
        /// Folded block-local child gid base for the payload records in this
        /// segment: `gid` stored in the payload is block-local and route sweep
        /// adds this base when decoding.
        gid_base: u64,
    },
}

/// Dense active layer state: p-ordered shard payload extents plus a sequential
/// `(base gap varint, count varint)` descriptor stream in dense gid order.
/// Shard payload and descriptor extents are append-only worker files; route
/// sweep merges the p-ordered shards by position and the descriptor stream is
/// consumed in worker-block order, so no shared writer lock or per-group
/// resident array is needed.  Each fused worker block appends one payload
/// extent and one descriptor extent per active child kind per layer, so the
/// file count is bounded by the parallel worker count, not by group count.
/// `first_base` marks block-local descriptors whose first entry stores an
/// absolute base; the post-layer stitch supplies the global `prev_end`/gid
/// prefix while preserving exact rank bases and gaps.
#[derive(Clone, Copy, Debug)]
struct FlatDescExtRange {
    gid_start: u64,
    groups: u64,
    prev_end: u64,
    first_base: Option<u64>,
}

struct FlatActiveLayer {
    kind: RunKind,
    groups: u64,
    records: u64,
    pay_exts: Vec<PathBuf>,
    desc_exts: Vec<PathBuf>,
    desc_ranges: Vec<FlatDescExtRange>,
    shards: Vec<FlatShard>,
}

impl FlatActiveLayer {
    fn empty(kind: RunKind) -> Self {
        Self {
            kind,
            groups: 0,
            records: 0,
            pay_exts: Vec::new(),
            desc_exts: Vec::new(),
            desc_ranges: Vec::new(),
            shards: Vec::new(),
        }
    }
    fn create_root(n: u64, ctx: &S3Ctx) -> Result<Self> {
        let desc_path = ctx.next_seg_path("fd");
        let df = OpenOptions::new()
            .create(true)
            .truncate(true)
            .read(true)
            .write(true)
            .open(&desc_path)
            .with_context(|| format!("create {}", desc_path.display()))?;
        let mut w = std::io::BufWriter::with_capacity(1 << 20, df);
        write_varint_writer(&mut w, 0)?;
        write_varint_writer(&mut w, n)?;
        w.flush()?;
        Ok(Self {
            kind: RunKind::Normal { depth: 0 },
            groups: 1,
            records: n,
            pay_exts: Vec::new(),
            desc_exts: vec![desc_path],
            desc_ranges: vec![FlatDescExtRange {
                gid_start: 0,
                groups: 1,
                prev_end: 0,
                first_base: None,
            }],
            shards: vec![FlatShard::Implicit { n }],
        })
    }
    fn remove_files(&self) {
        for p in self.pay_exts.iter().chain(self.desc_exts.iter()) {
            let _ = fs::remove_file(p);
        }
    }
}

struct FlatChildShard {
    off: u64,
    len: u64,
    count: u64,
    gid_lo: u64,
    gid_hi: u64,
}

struct FlatChildExtResult {
    kind: RunKind,
    pay_path: PathBuf,
    desc_path: Option<PathBuf>,
    gid_start: u64,
    desc_prev_start: u64,
    groups: u64,
    records: u64,
    /// First active group's absolute rank base in a block-local descriptor
    /// extent; `None` for legacy/root extents whose first entry is a gap from
    /// `prev_end`.
    first_base: Option<u64>,
    /// Final active group rank end in a block-local descriptor extent.
    last_end: u64,
    /// Folded block-local gid base assigned by the post-layer stitch.
    gid_base: u64,
    shards: Vec<FlatChildShard>,
}

/// Append-only payload + descriptor extent writer for one child kind in one
/// parallel worker block.  Dense child gids are block-local (`0..G_b-1`) and
/// descriptors are written block-locally with an absolute first base; the
/// post-layer stitch assigns the global `gid_base`/prior end so one fused pass
/// yields exact global dense order and rank bases without a phase-A barrier.
struct FlatChildWriter {
    kind: RunKind,
    pay_path: PathBuf,
    desc_path: PathBuf,
    pay: Option<std::io::BufWriter<File>>,
    desc: Option<std::io::BufWriter<File>>,
    pay_logical: u64,
    desc_prev_end: u64,
    desc_prev_start: u64,
    next_gid: u64,
    gid_start: u64,
    target_groups: Option<u64>,
    target_end: Option<u64>,
    first_base: Option<u64>,
    groups: u64,
    records: u64,
    written: u64,
    shards: Vec<FlatChildShard>,
    shard_gid_lo: u64,
    shard_gid_hi: u64,
}

impl FlatChildWriter {
    fn open(
        kind: RunKind,
        pay_path: PathBuf,
        desc_path: PathBuf,
        next_gid: u64,
        desc_prev_end: u64,
        target_groups: u64,
        target_end: u64,
    ) -> Result<Self> {
        Self::open_with(
            kind,
            pay_path,
            desc_path,
            next_gid,
            desc_prev_end,
            Some(target_groups),
            Some(target_end),
        )
    }
    fn open_block_local(kind: RunKind, pay_path: PathBuf, desc_path: PathBuf) -> Result<Self> {
        Self::open_with(kind, pay_path, desc_path, 0, 0, None, None)
    }
    fn open_with(
        kind: RunKind,
        pay_path: PathBuf,
        desc_path: PathBuf,
        next_gid: u64,
        desc_prev_end: u64,
        target_groups: Option<u64>,
        target_end: Option<u64>,
    ) -> Result<Self> {
        let open = |p: &Path| -> Result<std::io::BufWriter<File>> {
            let f = OpenOptions::new()
                .create(true)
                .truncate(true)
                .read(true)
                .write(true)
                .open(p)
                .with_context(|| format!("create {}", p.display()))?;
            Ok(std::io::BufWriter::with_capacity(1 << 20, f))
        };
        Ok(Self {
            kind,
            pay_path: pay_path.clone(),
            desc_path: desc_path.clone(),
            pay: Some(open(&pay_path)?),
            desc: Some(open(&desc_path)?),
            pay_logical: 0,
            desc_prev_end,
            desc_prev_start: desc_prev_end,
            next_gid,
            gid_start: next_gid,
            target_groups,
            target_end,
            first_base: None,
            groups: 0,
            records: 0,
            written: 0,
            shards: Vec::new(),
            shard_gid_lo: u64::MAX,
            shard_gid_hi: 0,
        })
    }
    fn alloc_group(&mut self, base: u64, count: u64) -> Result<u64> {
        ensure!(
            count > 0,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty dense child group"
        );
        ensure!(
            base >= self.desc_prev_end,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: child group base {base} overlaps previous active end {}",
            self.desc_prev_end
        );
        let end = base.checked_add(count).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense child interval overflow")
        })?;
        let new_records = self.records.checked_add(count).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active record count overflow")
        })?;
        if self.first_base.is_none() {
            self.first_base = Some(base);
        }
        {
            let w = self
                .desc
                .as_mut()
                .ok_or_else(|| anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active descriptor writer closed"))?;
            write_varint_writer(w, base - self.desc_prev_end)?;
            write_varint_writer(w, count)?;
        }
        let gid = self.next_gid;
        self.next_gid = self.next_gid.checked_add(1).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense group id overflow")
        })?;
        self.groups = self.groups.checked_add(1).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense group count overflow")
        })?;
        if let Some(target_groups) = self.target_groups {
            ensure!(
                self.groups <= target_groups,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense child group count exceeds planned block groups"
            );
        }
        self.desc_prev_end = end;
        self.records = new_records;
        Ok(gid)
    }
    fn write_record(&mut self, delta: u64, gid: u64, gid_w: usize) -> Result<()> {
        ensure!(
            gid_w <= 8,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense gid width {gid_w} exceeds u64"
        );
        let gid_end = gid.checked_add(1).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense group id overflow")
        })?;
        self.shard_gid_lo = self.shard_gid_lo.min(gid);
        self.shard_gid_hi = self.shard_gid_hi.max(gid_end);
        let mut buf = [0u8; 24];
        let mut n = encode_varint_into(&mut buf, delta);
        n += put_packed(&mut buf[n..], gid, gid_w);
        let w = self
            .pay
            .as_mut()
            .ok_or_else(|| anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active payload writer closed"))?;
        w.write_all(&buf[..n])?;
        self.pay_logical += n as u64;
        ensure!(
            self.written < self.records,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: active payload write count exceeds allocated records"
        );
        self.written += 1;
        Ok(())
    }
    /// Credit records written through the direct single-parent raw shard path
    /// (payload lives in supplementary extents, while group/dense accounting
    /// stays on this block writer).
    fn note_external_records(&mut self, count: u64) -> Result<()> {
        let new_written = self.written.checked_add(count).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active payload write count overflow")
        })?;
        ensure!(
            new_written <= self.records,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: external active payload records {new_written} exceed allocated {}",
            self.records
        );
        self.written = new_written;
        Ok(())
    }
    fn push_shard(&mut self, off: u64, len: u64, count: u64) {
        self.shards.push(FlatChildShard {
            off,
            len,
            count,
            gid_lo: self.shard_gid_lo,
            gid_hi: self.shard_gid_hi,
        });
        self.shard_gid_lo = u64::MAX;
        self.shard_gid_hi = 0;
    }
    fn finish(mut self) -> Result<FlatChildExtResult> {
        ensure!(
            self.groups > 0,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty active child writer extent for {kind:?}",
            kind = self.kind
        );
        if let Some(target_groups) = self.target_groups {
            ensure!(
                self.groups == target_groups,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: block dense child group count {} != planned {} for {kind:?}",
                self.groups,
                target_groups,
                kind = self.kind
            );
        }
        if let Some(target_end) = self.target_end {
            ensure!(
                self.desc_prev_end == target_end,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: block dense child extent end {} != planned {} for {kind:?}",
                self.desc_prev_end,
                target_end,
                kind = self.kind
            );
        }
        ensure!(
            self.written == self.records,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: active child payload record count {} != allocated {} for {kind:?}",
            self.written,
            self.records,
            kind = self.kind
        );
        if let Some(mut w) = self.pay.take() {
            w.flush()?;
        }
        if let Some(mut w) = self.desc.take() {
            w.flush()?;
        }
        Ok(FlatChildExtResult {
            kind: self.kind,
            pay_path: self.pay_path,
            desc_path: Some(self.desc_path),
            gid_start: self.gid_start,
            desc_prev_start: self.desc_prev_start,
            groups: self.groups,
            records: self.records,
            first_base: self.first_base,
            last_end: self.desc_prev_end,
            gid_base: 0,
            shards: std::mem::take(&mut self.shards),
        })
    }
}

/// Sequential reader over one active shard: `(delta-p varint, local gid w_gid
/// LE)`.  The shard's folded `gid_base` turns the decoded block-local dense id
/// into the global dense child id.  All shards of one layer share a single
/// packed payload file handle.
struct FlatShardReader {
    file: Arc<File>,
    pos: u64,
    end: u64,
    buf: Vec<u8>,
    bpos: usize,
    blen: usize,
    prev_p: u64,
    started: bool,
    left: u64,
    gid_w: usize,
    gid_base: u64,
    punch_from: u64,
    punch: bool,
}

impl FlatShardReader {
    fn new(
        file: Arc<File>,
        off: u64,
        len: u64,
        count: u64,
        gid_w: usize,
        gid_base: u64,
    ) -> Self {
        Self {
            file,
            pos: off,
            end: off + len,
            // Sized lazily on the first refill to the smaller of the shard
            // remainder and the bounded reader buffer, so narrow/small shards
            // do not fault a full 64 KiB buffer per reader.
            buf: Vec::new(),
            bpos: 0,
            blen: 0,
            prev_p: 0,
            started: false,
            left: count,
            gid_w,
            gid_base,
            punch_from: (off + 4095) & !4095u64,
            punch: true,
        }
    }
    /// Disable hole-punching for a shard read concurrently by multiple route
    /// blocks; the shard remains live until the layer retires its extents.
    fn set_punch(&mut self, punch: bool) {
        self.punch = punch;
    }
    /// Ensure `need` bytes are buffered, compacting the unconsumed prefix and
    /// loading the next contiguous file block only when necessary.  Keeps the
    /// consumed-prefix hole-punch behavior exact.
    #[inline]
    fn ensure_bytes(&mut self, need: usize) -> Result<()> {
        if self.blen - self.bpos >= need {
            return Ok(());
        }
        if self.bpos > 0 {
            let rem = self.blen - self.bpos;
            self.buf.copy_within(self.bpos..self.blen, 0);
            self.bpos = 0;
            self.blen = rem;
        }
        if self.pos < self.end {
            if self.buf.len() < need {
                let target = (self.end - self.pos)
                    .min(S3_FLAT_SHARD_BUF as u64)
                    .min(usize::MAX as u64) as usize;
                let target = target.max(need);
                self.buf.resize(target, 0);
            }
            let space = self.buf.len() - self.blen;
            let want = (self.end - self.pos).min(space as u64) as usize;
            if want > 0 {
                read_at_full(
                    &self.file,
                    self.pos,
                    &mut self.buf[self.blen..self.blen + want],
                )?;
                let loaded_end = self.pos + want as u64;
                self.pos = loaded_end;
                self.blen += want;
                if self.punch {
                    let punch_end = loaded_end & !4095u64;
                    if punch_end >= self.punch_from + S3_FLAT_SHARD_PUNCH_BATCH {
                        punch_file_range(&self.file, self.punch_from, punch_end);
                        self.punch_from = punch_end;
                    }
                }
            }
        }
        Ok(())
    }
    #[inline]
    fn read_byte(&mut self) -> Result<u8> {
        if self.bpos >= self.blen {
            self.ensure_bytes(1)?;
            if self.bpos >= self.blen {
                bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated active shard");
            }
        }
        let b = self.buf[self.bpos];
        self.bpos += 1;
        Ok(b)
    }
    fn next(&mut self) -> Result<Option<(u64, u64)>> {
        if self.left == 0 {
            return Ok(None);
        }
        // Maximum bounded record width: 10-byte varint + up to 8-byte gid.
        const MAX_SHARD_REC: usize = 20;
        self.ensure_bytes(MAX_SHARD_REC)?;
        let (delta, gid) = if self.blen - self.bpos >= MAX_SHARD_REC {
            let base = self.bpos;
            let buf = &self.buf[base..self.blen];
            let mut at = 0usize;
            let mut delta = 0u64;
            let mut shift = 0u32;
            loop {
                let b = buf[at];
                at += 1;
                delta |= u64::from(b & 0x7f) << shift;
                if b & 0x80 == 0 {
                    break;
                }
                shift += 7;
                ensure!(
                    shift < 64,
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: varint overflow in active shard"
                );
            }
            ensure!(
                at + self.gid_w <= buf.len(),
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated active shard"
            );
            let mut gid = 0u64;
            for j in 0..self.gid_w {
                gid |= u64::from(buf[at + j]) << (8 * j);
            }
            at += self.gid_w;
            self.bpos = base + at;
            (delta, gid)
        } else {
            let mut delta = 0u64;
            let mut shift = 0u32;
            loop {
                let b = self.read_byte()?;
                delta |= u64::from(b & 0x7f) << shift;
                if b & 0x80 == 0 {
                    break;
                }
                shift += 7;
                ensure!(
                    shift < 64,
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: varint overflow in active shard"
                );
            }
            let mut gid = 0u64;
            for j in 0..self.gid_w {
                gid |= u64::from(self.read_byte()?) << (8 * j);
            }
            (delta, gid)
        };
        if self.started {
            ensure!(
                delta > 0,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: active shard positions are not ascending"
            );
        }
        let p = self.prev_p.checked_add(delta).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active shard position overflow")
        })?;
        let gid = gid.checked_add(self.gid_base).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active shard dense id overflow")
        })?;
        self.started = true;
        self.prev_p = p;
        self.left -= 1;
        Ok(Some((p, gid)))
    }
}

#[derive(Clone)]
struct FlatRouteShardSpan {
    ext: u32,
    off: u64,
    len: u64,
    count: u64,
    gid_lo: u64,
    gid_hi: u64,
    gid_base: u64,
    punch: bool,
}

struct FlatRouteBlockResult {
    k0: usize,
    heads: Vec<u64>,
    counts: Vec<u64>,
    pblocks: Vec<Vec<FlatRoutePBlock>>,
    seen: u64,
}

/// Exact distribution bucket for one active record at ascending position `p`.
#[inline]
fn flat_route_bucket(
    ctx: &S3Ctx,
    kind: &RunKind,
    succ_bytes: u8,
    nbuckets: usize,
    occ: u64,
    p: u64,
    qcur: &mut QCursor,
) -> Result<usize> {
    let bucket: usize = match kind {
        RunKind::Normal { depth } => {
            let wl = ctx.occ.win_len(p, occ);
            if wl <= *depth {
                0
            } else {
                let s = qcur.get(p + *depth)?;
                ensure!(
                    (s as usize) < ctx.sigma as usize,
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: symbol outside alphabet in expansion"
                );
                1 + s as usize
            }
        }
        RunKind::Eof { stage, .. } => {
            let succ = ctx.succ(occ);
            let shift = 8 * (u32::from(succ_bytes) - 1 - u32::from(*stage));
            ((succ >> shift) & 0xff) as usize
        }
        RunKind::Emit { .. } => {
            bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: Emit run is never distributed")
        }
    };
    ensure!(
        bucket < nbuckets,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: distribution bucket overflow"
    );
    Ok(bucket)
}

#[inline]
fn flat_shard_next_in_range(
    rd: &mut FlatShardReader,
    lo: u64,
    hi: u64,
) -> Result<Option<(u64, u64)>> {
    loop {
        match rd.next()? {
            Some((p, gid)) => {
                if gid >= lo && gid < hi {
                    return Ok(Some((p, gid)));
                }
            }
            None => return Ok(None),
        }
    }
}

/// Exact-order parallel route sweep block: merge only the active shards whose
/// dense-gid interval intersects this contiguous partition block.  The merged
/// p order is the serial global p order restricted to these partitions, so
/// each partition's route records are byte-identical and in exact order.
#[allow(clippy::too_many_arguments)]
fn flat_route_block(
    ctx: &S3Ctx,
    kind: &RunKind,
    succ_bytes: u8,
    nbuckets: usize,
    route_path: &Path,
    block_file: usize,
    pay_files: &[Arc<File>],
    spans: &[FlatRouteShardSpan],
    k0: usize,
    k1: usize,
    groups: u64,
    shift: u32,
    parts: usize,
    gid_w: usize,
    pblock_ranges_by_part: &[usize],
) -> Result<FlatRouteBlockResult> {
    ensure!(
        k0 < k1,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty flat route block"
    );
    let glo = (k0 as u64) << shift;
    let ghi = ((k1 as u64) << shift).min(groups);
    let block_parts = k1 - k0;
    let layout = RouteRecLayout::new(kind, ctx.sigma, shift as usize)?;
    let mut writer = FlatChunkWriter::new(route_path, block_parts, S3_FLAT_CHUNK_PAYLOAD)?;
    let mut readers: Vec<FlatShardReader> = Vec::with_capacity(spans.len());
    let mut cur_gid: Vec<u64> = Vec::with_capacity(spans.len());
    let mut heap: std::collections::BinaryHeap<std::cmp::Reverse<(u64, usize)>> =
        std::collections::BinaryHeap::new();
    for sp in spans {
        let pf = pay_files.get(sp.ext as usize).ok_or_else(|| {
            anyhow!(
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: active shard extent {} outside {}",
                sp.ext,
                pay_files.len()
            )
        })?;
        let mut rd = FlatShardReader::new(
            pf.clone(),
            sp.off,
            sp.len,
            sp.count,
            gid_w,
            sp.gid_base,
        );
        rd.set_punch(sp.punch);
        let idx = readers.len();
        cur_gid.push(0);
        if let Some((p, gid)) = flat_shard_next_in_range(&mut rd, glo, ghi)? {
            cur_gid[idx] = gid;
            heap.push(std::cmp::Reverse((p, idx)));
        }
        readers.push(rd);
    }
    let mut occ_cur = ctx.occ.cursor();
    let mut qcur = QCursor::new(&ctx.q);
    let mut occ_init = false;
    let mut last_p: Option<u64> = None;
    let mut seen = 0u64;
    let mut prev = vec![0u64; block_parts];
    let mut counts = vec![0u64; block_parts];
    let mut tracks: Vec<FlatPBlockTrack> = (k0..k1)
        .map(|k| {
            let klo = (k as u64) << shift;
            let khi = (((k as u64) + 1) << shift).min(groups);
            let ranges = pblock_ranges_by_part.get(k).copied().unwrap_or(0);
            if khi == klo + 1 && ranges > 1 {
                FlatPBlockTrack::new(ranges, block_file)
            } else {
                FlatPBlockTrack::disabled()
            }
        })
        .collect();
    loop {
        let (p, gid) = {
            let mut top = match heap.peek_mut() {
                Some(t) => t,
                None => break,
            };
            let std::cmp::Reverse((p, idx)) = *top;
            let gid = cur_gid[idx];
            match flat_shard_next_in_range(&mut readers[idx], glo, ghi)? {
                Some((np, ng)) => {
                    cur_gid[idx] = ng;
                    *top = std::cmp::Reverse((np, idx));
                }
                None => {
                    std::collections::binary_heap::PeekMut::pop(top);
                }
            }
            (p, gid)
        };
        ensure!(
            p < ctx.n,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: expansion is not a permutation"
        );
        if let Some(lp) = last_p {
            ensure!(
                p > lp,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: active layer positions are not disjoint ascending"
            );
        }
        last_p = Some(p);
        ensure!(
            gid < groups,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent id {gid} outside group count {groups}"
        );
        let occ = if occ_init {
            ctx.occ.advance(&mut occ_cur, p)
        } else {
            occ_init = true;
            occ_cur.occ = ctx.occ.occ_of(p);
            ctx.occ.advance(&mut occ_cur, p)
        };
        let bucket = flat_route_bucket(ctx, kind, succ_bytes, nbuckets, occ, p, &mut qcur)?;
        let prev_sym = qcur.prev_of(p, ctx.n)?;
        ensure!(
            (prev_sym as usize) < ctx.sigma as usize,
            "TOKEN_INDEX_C_TABLE_MISMATCH: BWT symbol outside alphabet"
        );
        let part = (gid >> shift) as usize;
        ensure!(
            part < parts,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense partition index {part} outside {parts}"
        );
        ensure!(
            part >= k0 && part < k1,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense partition index {part} outside route block {k0}..{k1}"
        );
        let ls = part - k0;
        let low = if shift == 0 { 0 } else { gid & ((1u64 << shift) - 1) };
        let prev_before = prev[ls];
        let delta = p - prev_before;
        prev[ls] = p;
        counts[ls] += 1;
        let mut buf = [0u8; 32];
        let n = encode_route_rec(
            &mut buf,
            layout,
            bucket as u32,
            delta,
            low,
            prev_sym,
        )?;
        tracks[ls].push_record(&mut writer, ls, p, ctx.n, prev_before, &buf[..n])?;
        seen += 1;
    }
    for rd in &readers {
        ensure!(
            rd.left == 0,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: active shard record count mismatch"
        );
    }
    let mut pblocks = Vec::with_capacity(block_parts);
    for ls in 0..block_parts {
        pblocks.push(tracks[ls].finish(&mut writer, ls)?);
    }
    let (heads, _tails) = writer.finish_with_tails()?;
    Ok(FlatRouteBlockResult {
        k0,
        heads,
        counts,
        pblocks,
        seen,
    })
}

/// Sequential dense-group descriptor reader over one or more append-only
/// descriptor extents `(base gap varint, count varint)`.  Extents are
/// concatenated in dense-id worker-block order; entries never cross an extent
/// boundary.  `open_at` starts at a block boundary so parallel workers read
/// disjoint dense-id ranges while keeping exact base gaps.  Block-local
/// descriptor extents carry an explicit absolute `first_base`; the first entry
/// of each such extent is decoded from that base while later entries remain
/// ordinary gaps from the current previous end.
struct FlatDescReader {
    exts: Vec<PathBuf>,
    prefixes: Vec<u64>,
    first_bases: Vec<Option<u64>>,
    cur: usize,
    rd: Option<BufFileReader>,
    prev_end: u64,
    next_gid: u64,
    end_gid: u64,
    at_extent_start: bool,
}

impl FlatDescReader {
    fn open_at(
        layer: &FlatActiveLayer,
        start_off: u64,
        prev_end: u64,
        next_gid: u64,
        end_gid: u64,
    ) -> Result<Self> {
        ensure!(
            layer.desc_ranges.len() == layer.desc_exts.len(),
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense descriptor extent metadata width {} != {}",
            layer.desc_ranges.len(),
            layer.desc_exts.len()
        );
        let mut prefixes = Vec::with_capacity(layer.desc_exts.len() + 1);
        let mut acc = 0u64;
        prefixes.push(0);
        for p in &layer.desc_exts {
            let sz = fs::metadata(p)
                .with_context(|| format!("stat {}", p.display()))?
                .len();
            acc = acc.checked_add(sz).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense descriptor extent overflow")
            })?;
            prefixes.push(acc);
        }
        ensure!(
            start_off <= acc,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense descriptor offset {start_off} beyond extent {acc}"
        );
        let mut cur = layer.desc_exts.len();
        let mut skip = 0u64;
        if start_off < acc {
            for i in 0..layer.desc_exts.len() {
                if start_off < prefixes[i + 1] {
                    cur = i;
                    skip = start_off - prefixes[i];
                    break;
                }
            }
        } else {
            ensure!(
                next_gid == end_gid,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense descriptor range starts past EOF"
            );
        }
        let rd = if cur < layer.desc_exts.len() {
            Some(BufFileReader::open_at(&layer.desc_exts[cur], 64 * 1024, skip)?)
        } else {
            None
        };
        let first_bases = layer.desc_ranges.iter().map(|m| m.first_base).collect();
        Ok(Self {
            exts: layer.desc_exts.clone(),
            prefixes,
            first_bases,
            cur,
            rd,
            prev_end,
            next_gid,
            end_gid,
            at_extent_start: cur < layer.desc_exts.len() && skip == 0,
        })
    }
    fn open(layer: &FlatActiveLayer) -> Result<Self> {
        Self::open_at(layer, 0, 0, 0, layer.groups)
    }
    fn offset(&self) -> u64 {
        match &self.rd {
            Some(rd) => self.prefixes[self.cur] + rd.pos_abs,
            None => *self.prefixes.last().unwrap_or(&0),
        }
    }
    fn read_byte_adv(&mut self) -> Result<Option<u8>> {
        loop {
            if let Some(rd) = self.rd.as_mut() {
                if let Some(b) = rd.read_byte_opt()? {
                    return Ok(Some(b));
                }
            }
            if self.cur + 1 >= self.exts.len() {
                return Ok(None);
            }
            self.cur += 1;
            self.at_extent_start = true;
            self.rd = Some(BufFileReader::open_at(&self.exts[self.cur], 64 * 1024, 0)?);
        }
    }
    fn read_varint_finish_adv(&mut self, first: u8) -> Result<u64> {
        let mut v = u64::from(first & 0x7f);
        let mut shift = 7u32;
        let mut b = first;
        while b & 0x80 != 0 {
            b = self.read_byte_adv()?.ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated dense parent descriptor")
            })?;
            v |= u64::from(b & 0x7f) << shift;
            shift += 7;
            ensure!(
                shift < 64,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: varint overflow in dense parent descriptor"
            );
        }
        Ok(v)
    }
    fn read_varint_adv(&mut self) -> Result<u64> {
        let first = self.read_byte_adv()?.ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated dense parent descriptor")
        })?;
        self.read_varint_finish_adv(first)
    }
    fn next_for_gid(&mut self, gid: u64) -> Result<(u64, u64)> {
        ensure!(
            gid == self.next_gid,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent descriptor gid {} != expected {}",
            gid,
            self.next_gid
        );
        ensure!(
            self.next_gid < self.end_gid,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent descriptor range overflow at gid {}",
            gid
        );
        let first_gap = self.read_byte_adv()?.ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated dense parent descriptor")
        })?;
        let entry_ext = self.cur;
        let at_extent_start = self.at_extent_start;
        self.at_extent_start = false;
        let gap = self.read_varint_finish_adv(first_gap)?;
        let count = self.read_varint_adv()?;
        ensure!(
            self.cur == entry_ext,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent descriptor crosses extent boundary"
        );
        ensure!(
            count > 0,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty dense parent group"
        );
        let base = if at_extent_start {
            if let Some(first_base) = self.first_bases[entry_ext] {
                ensure!(
                    gap == first_base,
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: block-local descriptor first gap {gap} != block base {first_base}"
                );
                ensure!(
                    first_base >= self.prev_end,
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: block-local descriptor first base {first_base} overlaps previous active end {}",
                    self.prev_end
                );
                first_base
            } else {
                self.prev_end.checked_add(gap).ok_or_else(|| {
                    anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent base overflow")
                })?
            }
        } else {
            self.prev_end.checked_add(gap).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent base overflow")
            })?
        };
        let end = base.checked_add(count).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent interval overflow")
        })?;
        self.prev_end = end;
        self.next_gid += 1;
        Ok((base, count))
    }
    fn finish(&mut self) -> Result<()> {
        ensure!(
            self.next_gid == self.end_gid,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent descriptor count {} != range end {}",
            self.next_gid,
            self.end_gid
        );
        Ok(())
    }
}

/// Absolute descriptor extent offset and prior group end at each top-level
/// dense-id partition boundary.  Built by one sequential descriptor scan so
/// parallel worker blocks can open independent dense-id ranges.
struct FlatDescPartIndex {
    offs: Vec<u64>,
    prev_ends: Vec<u64>,
    counts: Vec<u64>,
}

fn flat_scan_desc_partitions(
    layer: &FlatActiveLayer,
    parts: usize,
    shift: u32,
    groups: u64,
) -> Result<FlatDescPartIndex> {
    ensure!(
        layer.desc_ranges.len() == layer.desc_exts.len(),
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense descriptor extent metadata width {} != {}",
        layer.desc_ranges.len(),
        layer.desc_exts.len()
    );
    let mut prefixes = Vec::with_capacity(layer.desc_exts.len() + 1);
    let mut acc = 0u64;
    prefixes.push(0);
    for p in &layer.desc_exts {
        let sz = fs::metadata(p)
            .with_context(|| format!("stat {}", p.display()))?
            .len();
        acc = acc.checked_add(sz).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense descriptor extent overflow")
        })?;
        prefixes.push(acc);
    }
    let mut expected_gid = 0u64;
    for (j, meta) in layer.desc_ranges.iter().enumerate() {
        ensure!(
            meta.gid_start == expected_gid,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense descriptor extent {j} gid start {} != {expected_gid}",
            meta.gid_start
        );
        expected_gid = expected_gid.checked_add(meta.groups).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense descriptor group count overflow")
        })?;
    }
    ensure!(
        expected_gid == groups,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense descriptor extents cover {expected_gid} groups != {groups}"
    );
    struct ExtScan {
        counts: Vec<(usize, u64)>,
        events: Vec<(usize, u64, u64)>,
        prev_end: u64,
    }
    let scans: Vec<ExtScan> = std::thread::scope(|sc| -> Result<Vec<ExtScan>> {
        let mut handles = Vec::with_capacity(layer.desc_exts.len());
        for (j, path) in layer.desc_exts.iter().enumerate() {
            let meta = layer.desc_ranges[j];
            let prefix = prefixes[j];
            handles.push(sc.spawn(move || -> Result<ExtScan> {
                let mut rd = BufFileReader::open(path, 64 * 1024)?;
                let mut events = Vec::new();
                let mut counts: Vec<(usize, u64)> = Vec::new();
                let mut prev_end = meta.prev_end;
                let mut gid = meta.gid_start;
                let mut first_entry = true;
                for _ in 0..meta.groups {
                    let k = (gid >> shift) as usize;
                    ensure!(
                        k < parts,
                        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent partition index {k} outside {parts}"
                    );
                    if gid == (k as u64) << shift {
                        let abs_off = prefix.checked_add(rd.pos_abs).ok_or_else(|| {
                            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense descriptor offset overflow")
                        })?;
                        events.push((k, abs_off, prev_end));
                    }
                    let gap = rd.read_varint().map_err(|_| {
                        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated dense parent descriptor")
                    })?;
                    let count = rd.read_varint().map_err(|_| {
                        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated dense parent descriptor")
                    })?;
                    ensure!(
                        count > 0,
                        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty dense parent group"
                    );
                    let base = if first_entry {
                        if let Some(first_base) = meta.first_base {
                            ensure!(
                                gap == first_base,
                                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: block-local descriptor first gap {gap} != block base {first_base}"
                            );
                            ensure!(
                                first_base >= prev_end,
                                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: block-local descriptor first base {first_base} overlaps previous active end {prev_end}"
                            );
                            first_base
                        } else {
                            prev_end.checked_add(gap).ok_or_else(|| {
                                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent base overflow")
                            })?
                        }
                    } else {
                        prev_end.checked_add(gap).ok_or_else(|| {
                            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent base overflow")
                        })?
                    };
                    first_entry = false;
                    let end = base.checked_add(count).ok_or_else(|| {
                        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent interval overflow")
                    })?;
                    prev_end = end;
                    if let Some(last) = counts.last_mut() {
                        if last.0 == k {
                            last.1 = last.1.checked_add(count).ok_or_else(|| {
                                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense partition record count overflow")
                            })?;
                        } else {
                            counts.push((k, count));
                        }
                    } else {
                        counts.push((k, count));
                    }
                    gid += 1;
                }
                Ok(ExtScan {
                    counts,
                    events,
                    prev_end,
                })
            }));
        }
        let mut out = Vec::with_capacity(handles.len());
        for h in handles {
            out.push(h.join().map_err(|_| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense descriptor scan worker panicked")
            })??);
        }
        Ok(out)
    })?;
    let mut offs = vec![0u64; parts];
    let mut prev_ends = vec![0u64; parts];
    let mut counts = vec![0u64; parts];
    let mut seen = vec![false; parts];
    let mut prev_cursor = 0u64;
    let mut final_prev = 0u64;
    for (j, scan) in scans.into_iter().enumerate() {
        ensure!(
            layer.desc_ranges[j].prev_end == prev_cursor,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense descriptor extent {j} prior end {} != {prev_cursor}",
            layer.desc_ranges[j].prev_end
        );
        ensure!(
            scan.prev_end >= layer.desc_ranges[j].prev_end,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense descriptor extent {j} end regression"
        );
        prev_cursor = scan.prev_end;
        final_prev = scan.prev_end;
        for (k, off, prev) in scan.events {
            ensure!(
                k < parts,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent partition index {k} outside {parts}"
            );
            ensure!(
                !seen[k],
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: duplicate dense partition boundary {k}"
            );
            seen[k] = true;
            offs[k] = off;
            prev_ends[k] = prev;
        }
        for (k, count) in scan.counts {
            counts[k] = counts[k].checked_add(count).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense partition record count overflow")
            })?;
        }
    }
    for k in 0..parts {
        if counts[k] > 0 {
            ensure!(
                seen[k],
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: missing dense partition boundary {k}"
            );
        }
    }
    let _ = final_prev;
    Ok(FlatDescPartIndex {
        offs,
        prev_ends,
        counts,
    })
}

/// Per-layer rank-ordered leaf spool: run descriptor stream `(gap varint, len
/// varint)`, BWT-symbol payload and SA-sample payload.  Runs are appended in
/// strictly increasing base order and rank-adjacent leaves coalesce into one
/// run descriptor when no per-row boundary column is present; the final k-way
/// merge over layer spools emits exact rank order.
#[derive(Clone, Copy, Debug, Default)]
struct FlatPendingRun {
    base: u64,
    len: u64,
    first_p: u64,
    first_known: u64,
    first_exact: bool,
}

struct FlatSpoolInfo {
    desc_path: PathBuf,
    sym_path: PathBuf,
    samp_path: PathBuf,
    sym_bits: usize,
    pos_path: Option<PathBuf>,
    lcp_path: Option<PathBuf>,
    prefix_path: Option<PathBuf>,
    p_w: usize,
    prefix_sym_w: usize,
    projection: RecordProjection,
}

struct FlatLayerSpool {
    desc_path: PathBuf,
    sym_path: PathBuf,
    samp_path: PathBuf,
    desc_writer: Option<std::io::BufWriter<File>>,
    sym_writer: Option<std::io::BufWriter<File>>,
    samp_writer: Option<std::io::BufWriter<File>>,
    sym_bits: usize,
    sym_acc: u64,
    sym_nbits: u32,
    pos_path: Option<PathBuf>,
    lcp_path: Option<PathBuf>,
    prefix_path: Option<PathBuf>,
    pos_writer: Option<std::io::BufWriter<File>>,
    lcp_writer: Option<std::io::BufWriter<File>>,
    prefix_writer: Option<std::io::BufWriter<File>>,
    p_w: usize,
    prefix_sym_w: usize,
    projection: RecordProjection,
    sym_buf: Vec<u8>,
    samp_buf: Vec<u8>,
    pos_buf: Vec<u8>,
    lcp_buf: Vec<u8>,
    prefix_buf: Vec<u8>,
    pending: Option<FlatPendingRun>,
    last_end: u64,
    runs: u64,
}

fn open_spool_writer(p: &Path) -> Result<std::io::BufWriter<File>> {
    let f = OpenOptions::new()
        .create(true)
        .truncate(true)
        .read(true)
        .write(true)
        .open(p)
        .with_context(|| format!("create {}", p.display()))?;
    Ok(std::io::BufWriter::with_capacity(1 << 20, f))
}

impl FlatLayerSpool {
    fn new(ctx: &S3Ctx, sym_bits: usize) -> Result<Self> {
        ensure!(
            (1..=56).contains(&sym_bits),
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool symbol bit width {sym_bits} outside 1..=56"
        );
        let projection = ctx.projection;
        projection.validate()?;
        let desc_path = ctx.next_seg_path("ld");
        let sym_path = ctx.next_seg_path("ls");
        let samp_path = ctx.next_seg_path("la");
        let p_w = flat_bytes_for(ctx.n.saturating_sub(1));
        let prefix_sym_w = flat_bytes_for(u64::from(ctx.sigma.saturating_sub(1)));
        let (pos_path, pos_writer) = if projection.need_p {
            let p = ctx.next_seg_path("lp");
            let w = open_spool_writer(&p)?;
            (Some(p), Some(w))
        } else {
            (None, None)
        };
        let (lcp_path, lcp_writer) = if projection.need_lcp {
            let p = ctx.next_seg_path("ll");
            let w = open_spool_writer(&p)?;
            (Some(p), Some(w))
        } else {
            (None, None)
        };
        let (prefix_path, prefix_writer) = if projection.prefix_len > 0 {
            let p = ctx.next_seg_path("lx");
            let w = open_spool_writer(&p)?;
            (Some(p), Some(w))
        } else {
            (None, None)
        };
        Ok(Self {
            desc_path: desc_path.clone(),
            sym_path: sym_path.clone(),
            samp_path: samp_path.clone(),
            desc_writer: Some(open_spool_writer(&desc_path)?),
            sym_writer: Some(open_spool_writer(&sym_path)?),
            samp_writer: Some(open_spool_writer(&samp_path)?),
            sym_bits,
            sym_acc: 0,
            sym_nbits: 0,
            pos_path,
            lcp_path,
            prefix_path,
            pos_writer,
            lcp_writer,
            prefix_writer,
            p_w,
            prefix_sym_w,
            projection,
            sym_buf: Vec::new(),
            samp_buf: Vec::new(),
            pos_buf: Vec::new(),
            lcp_buf: Vec::new(),
            prefix_buf: Vec::new(),
            pending: None,
            last_end: 0,
            runs: 0,
        })
    }
    fn write_payload(&mut self, syms: &[u32], samples: &[u64]) -> Result<()> {
        self.sym_buf.clear();
        self.sym_buf
            .reserve(syms.len().saturating_mul(self.sym_bits).div_ceil(8) + 8);
        for &s in syms {
            ensure!(
                self.sym_bits >= 32 || (u64::from(s) >> self.sym_bits) == 0,
                "TOKEN_INDEX_C_TABLE_MISMATCH: BWT symbol outside alphabet"
            );
            self.sym_acc |= u64::from(s) << self.sym_nbits;
            self.sym_nbits += self.sym_bits as u32;
            while self.sym_nbits >= 8 {
                self.sym_buf.push((self.sym_acc & 0xff) as u8);
                self.sym_acc >>= 8;
                self.sym_nbits -= 8;
            }
        }
        self.sym_writer
            .as_mut()
            .ok_or_else(|| anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool writer closed"))?
            .write_all(&self.sym_buf)?;
        self.samp_buf.clear();
        for &v in samples {
            self.samp_buf.extend_from_slice(&v.to_le_bytes());
        }
        self.samp_writer
            .as_mut()
            .ok_or_else(|| anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool writer closed"))?
            .write_all(&self.samp_buf)?;
        Ok(())
    }
    /// Write the optional projection columns for one leaf run.  The first row
    /// stores placeholder `lcp[0] = 0`; its prefix payload is therefore the
    /// full `min(n-p, P)` prefix, while rows `i > 0` store only
    /// `m - min(lcp[i], m)` missing symbols (XSBAND01-equivalent delta).  The
    /// optional prefix column reads Q prefixes at leaf emission and is meant
    /// for the small-fixture/byte-m20 path; the preferred m20 supply is
    /// `m20::carry` over `(p, lcp)` rows without this column.
    fn write_optional_columns(
        &mut self,
        ctx: &S3Ctx,
        pos: &[u64],
        lcp: Option<&[u64]>,
    ) -> Result<()> {
        if !self.projection.any_optional() {
            return Ok(());
        }
        ensure!(
            self.projection.need_p && pos.len() > 0,
            "ORDERED_RECORD_PROJECTION_INVALID: optional leaf columns need positions"
        );
        for &p in pos {
            ensure!(
                p < ctx.n,
                "ORDERED_RECORD_POSITION_INVALID: leaf position {p} outside tape length {}",
                ctx.n
            );
        }
        self.pos_buf.clear();
        self.pos_buf.reserve(pos.len() * self.p_w);
        for &p in pos {
            let mut chunk = [0u8; 8];
            let n = put_packed(&mut chunk, p, self.p_w);
            self.pos_buf.extend_from_slice(&chunk[..n]);
        }
        self.pos_writer
            .as_mut()
            .ok_or_else(|| anyhow!("ORDERED_RECORD_PROJECTION_INVALID: leaf pos writer closed"))?
            .write_all(&self.pos_buf)?;
        if self.projection.need_lcp {
            let lcp = lcp.ok_or_else(|| {
                anyhow!("ORDERED_RECORD_PROJECTION_INVALID: LCP projection missing leaf LCP values")
            })?;
            ensure!(
                lcp.len() == pos.len(),
                "ORDERED_RECORD_PROJECTION_INVALID: leaf LCP length mismatch"
            );
            self.lcp_buf.clear();
            self.lcp_buf.reserve(lcp.len() * self.p_w);
            for &v in lcp {
                let mut chunk = [0u8; 8];
                let n = put_packed(&mut chunk, v, self.p_w);
                self.lcp_buf.extend_from_slice(&chunk[..n]);
            }
            self.lcp_writer
                .as_mut()
                .ok_or_else(|| anyhow!("ORDERED_RECORD_PROJECTION_INVALID: leaf lcp writer closed"))?
                .write_all(&self.lcp_buf)?;
        }
        if self.projection.prefix_len > 0 {
            let lcp = lcp.ok_or_else(|| {
                anyhow!("ORDERED_RECORD_PROJECTION_INVALID: prefix projection requires leaf LCP values")
            })?;
            let plen = u64::from(self.projection.prefix_len);
            self.prefix_buf.clear();
            let mut qbuf: Vec<u32> = Vec::new();
            for i in 0..pos.len() {
                let p = pos[i];
                let m = (ctx.n - p).min(plen) as usize;
                qbuf.resize(m, 0);
                if m > 0 {
                    ctx.q.fill(p, &mut qbuf[..m])?;
                }
                for &s in &qbuf {
                    ensure!(
                        (s as usize) < ctx.sigma as usize,
                        "TOKEN_INDEX_C_TABLE_MISMATCH: prefix symbol outside alphabet"
                    );
                }
                let shared = lcp[i].min(m as u64) as usize;
                for &s in &qbuf[shared..m] {
                    let mut chunk = [0u8; 8];
                    let n = put_packed(&mut chunk, u64::from(s), self.prefix_sym_w);
                    self.prefix_buf.extend_from_slice(&chunk[..n]);
                }
            }
            self.prefix_writer
                .as_mut()
                .ok_or_else(|| anyhow!("ORDERED_RECORD_PROJECTION_INVALID: leaf prefix writer closed"))?
                .write_all(&self.prefix_buf)?;
        }
        Ok(())
    }
    fn flush_pending(&mut self) -> Result<()> {
        if let Some(p) = self.pending.take() {
            ensure!(
                p.base >= self.last_end,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf run base {} overlaps previous end {}",
                p.base,
                self.last_end
            );
            let gap = p.base - self.last_end;
            let w = self
                .desc_writer
                .as_mut()
                .ok_or_else(|| anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool writer closed"))?;
            write_varint_writer(w, gap)?;
            write_varint_writer(w, p.len)?;
            if self.projection.any_optional() {
                let mut chunk = [0u8; 8];
                let n = put_packed(&mut chunk, p.first_p, self.p_w);
                w.write_all(&chunk[..n])?;
                write_varint_writer(w, p.first_known)?;
                w.write_all(&[u8::from(p.first_exact)])?;
            }
            self.last_end = p.base + p.len;
            self.runs += 1;
        }
        Ok(())
    }
    fn append_run(&mut self, base: u64, len: u64, syms: &[u32], samples: &[u64]) -> Result<()> {
        ensure!(
            self.projection.is_minimal(),
            "ORDERED_RECORD_PROJECTION_INVALID: projected leaf spool requires projected append"
        );
        ensure!(
            len > 0 && syms.len() as u64 == len,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty or mismatched leaf run"
        );
        if let Some(p) = self.pending {
            let pend_end = p.base + p.len;
            ensure!(
                base >= pend_end,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf run base {base} overlaps pending end {pend_end}"
            );
            if base == pend_end {
                self.write_payload(syms, samples)?;
                self.pending = Some(FlatPendingRun { base: p.base, len: p.len + len, ..p });
                return Ok(());
            }
            self.flush_pending()?;
        }
        ensure!(
            base >= self.last_end,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf run base {base} overlaps previous leaf end {}",
            self.last_end
        );
        self.write_payload(syms, samples)?;
        self.pending = Some(FlatPendingRun { base, len, ..FlatPendingRun::default() });
        Ok(())
    }
    /// Append one projected leaf run.  When only the position column is
    /// requested, adjacent runs coalesce and keep the first boundary fields;
    /// with LCP or prefix columns every leaf stays a distinct descriptor so
    /// its placeholder first-row LCP is resolved at the merge boundary.
    #[allow(clippy::too_many_arguments)]
    fn append_run_projected(
        &mut self,
        ctx: &S3Ctx,
        base: u64,
        len: u64,
        syms: &[u32],
        samples: &[u64],
        pos: &[u64],
        lcp: Option<&[u64]>,
        hint: LeafBoundaryHint,
    ) -> Result<()> {
        ensure!(
            self.projection.any_optional(),
            "ORDERED_RECORD_PROJECTION_INVALID: projected append on minimal spool"
        );
        ensure!(
            len > 0
                && syms.len() as u64 == len
                && pos.len() as u64 == len
                && self.projection.need_p,
            "ORDERED_RECORD_PROJECTION_INVALID: empty or mismatched projected leaf run"
        );
        let coalesce = !self.projection.need_lcp && self.projection.prefix_len == 0;
        if let Some(p) = self.pending {
            let pend_end = p.base + p.len;
            ensure!(
                base >= pend_end,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf run base {base} overlaps pending end {pend_end}"
            );
            if coalesce && base == pend_end {
                self.write_payload(syms, samples)?;
                self.write_optional_columns(ctx, pos, None)?;
                self.pending = Some(FlatPendingRun { base: p.base, len: p.len + len, ..p });
                return Ok(());
            }
            self.flush_pending()?;
        }
        ensure!(
            base >= self.last_end,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf run base {base} overlaps previous leaf end {}",
            self.last_end
        );
        self.write_payload(syms, samples)?;
        self.write_optional_columns(ctx, pos, lcp)?;
        self.pending = Some(FlatPendingRun {
            base,
            len,
            first_p: pos[0],
            first_known: hint.first_known,
            first_exact: hint.first_exact,
        });
        Ok(())
    }
    fn finish(mut self) -> Result<Option<FlatSpoolInfo>> {
        self.flush_pending()?;
        if self.sym_nbits > 0 {
            self.sym_buf.clear();
            self.sym_buf.push((self.sym_acc & 0xff) as u8);
            self.sym_nbits = 0;
            self.sym_acc = 0;
            self.sym_writer
                .as_mut()
                .ok_or_else(|| anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool writer closed"))?
                .write_all(&self.sym_buf)?;
        }
        if let Some(mut w) = self.desc_writer.take() {
            w.flush()?;
        }
        if let Some(mut w) = self.sym_writer.take() {
            w.flush()?;
        }
        if let Some(mut w) = self.samp_writer.take() {
            w.flush()?;
        }
        if let Some(mut w) = self.pos_writer.take() {
            w.flush()?;
        }
        if let Some(mut w) = self.lcp_writer.take() {
            w.flush()?;
        }
        if let Some(mut w) = self.prefix_writer.take() {
            w.flush()?;
        }
        if self.runs == 0 {
            let _ = fs::remove_file(&self.desc_path);
            let _ = fs::remove_file(&self.sym_path);
            let _ = fs::remove_file(&self.samp_path);
            if let Some(p) = &self.pos_path {
                let _ = fs::remove_file(p);
            }
            if let Some(p) = &self.lcp_path {
                let _ = fs::remove_file(p);
            }
            if let Some(p) = &self.prefix_path {
                let _ = fs::remove_file(p);
            }
            return Ok(None);
        }
        Ok(Some(FlatSpoolInfo {
            desc_path: self.desc_path,
            sym_path: self.sym_path,
            samp_path: self.samp_path,
            sym_bits: self.sym_bits,
            pos_path: self.pos_path,
            lcp_path: self.lcp_path,
            prefix_path: self.prefix_path,
            p_w: self.p_w,
            prefix_sym_w: self.prefix_sym_w,
            projection: self.projection,
        }))
    }
}

fn flat_leaf_singleton(
    ctx: &S3Ctx,
    leaf_total: &mut u64,
    base: u64,
    p: u64,
    prev_sym: u32,
    spool: &mut FlatLayerSpool,
    hint: LeafBoundaryHint,
) -> Result<()> {
    ensure!(
        p < ctx.n,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: expansion is not a permutation"
    );
    ensure!(
        (prev_sym as usize) < ctx.sigma as usize,
        "TOKEN_INDEX_C_TABLE_MISMATCH: BWT symbol outside alphabet"
    );
    let mut samples = [0u64; 1];
    let mut ns = 0usize;
    if base % SA_STRIDE == 0 {
        let sa_r = (p + 1) % ctx.n;
        ensure!(
            sa_r < ctx.n,
            "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: SA_R out of range"
        );
        samples[0] = sa_r;
        ns = 1;
    }
    if ctx.projection.any_optional() {
        let lcp_vals = [0u64; 1];
        let lcp_opt = if ctx.projection.need_lcp {
            Some(&lcp_vals[..])
        } else {
            None
        };
        spool.append_run_projected(
            ctx,
            base,
            1,
            &[prev_sym],
            &samples[..ns],
            &[p],
            lcp_opt,
            hint,
        )?;
    } else {
        spool.append_run(base, 1, &[prev_sym], &samples[..ns])?;
    }
    *leaf_total = leaf_total.checked_add(1).ok_or_else(|| {
        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf count overflow")
    })?;
    Ok(())
}

#[allow(clippy::too_many_arguments)]
fn flat_leaf_multi(
    ctx: &S3Ctx,
    leaf_total: &mut u64,
    kind: &RunKind,
    base: u64,
    positions: &[u64],
    prevs: &[u32],
    spool: &mut FlatLayerSpool,
    hint: LeafBoundaryHint,
) -> Result<()> {
    let len = positions.len();
    ensure!(
        len > 1 && prevs.len() == len,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: mismatched multi-position leaf"
    );
    ensure!(
        len <= u32::MAX as usize,
        "TOKEN_SPACE_EXPANSION_CREDIT_REFUSED: leaf run count {len} exceeds 32-bit slot index"
    );
    ensure!(
        len as u64 <= ctx.leaf_max.max(1),
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf run count {len} exceeds leaf_max {}",
        ctx.leaf_max.max(1)
    );
    for i in 0..len {
        ensure!(
            positions[i] < ctx.n,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: expansion is not a permutation"
        );
        ensure!(
            (prevs[i] as usize) < ctx.sigma as usize,
            "TOKEN_INDEX_C_TABLE_MISMATCH: BWT symbol outside alphabet"
        );
    }
    // Leaf groups arrive in ascending position order; resolve occurrences
    // monotonically from one occurrence-prefix cursor and precompute each
    // slot's successor rank once (sequential forward `succ` reads) instead of
    // binary-searching `occ_of` or touching `succ` inside every comparison.
    // The single u64-per-position vec holds occurrence ids while windows are
    // resolved and is then transformed in place into successor keys.
    let mut slot_keys = Vec::with_capacity(len);
    let mut occ_cur = ctx.occ.cursor();
    let mut prev_p: Option<u64> = None;
    for &p in positions {
        if let Some(pp) = prev_p {
            if p < pp {
                occ_cur = ctx.occ.cursor();
            }
        }
        slot_keys.push(ctx.occ.advance(&mut occ_cur, p));
        prev_p = Some(p);
    }
    let mut slots: Vec<u32> = (0..len as u32).collect();
    let mut lcp_vals: Vec<u64> = if ctx.projection.need_lcp {
        vec![0u64; len]
    } else {
        Vec::new()
    };
    match kind {
        RunKind::Eof { .. } | RunKind::Emit { .. } => {
            for key in slot_keys.iter_mut() {
                *key = ctx.succ(*key);
            }
            let view = LeafView {
                pos: positions,
                succ_key: &slot_keys,
                wlen: &[],
                win: &[],
            };
            sort_by_succ_p(&mut slots, ctx, &view)?;
            if ctx.projection.need_lcp {
                fill_sorted_lcp(
                    ctx,
                    &view,
                    &slots,
                    leaf_known_prefix(kind),
                    &mut lcp_vals,
                )?;
            }
        }
        RunKind::Normal { depth, .. } => {
            let mut wlen = vec![0u64; len];
            let mut windows = vec![0u32; len * S3_WINDOW_SYMS];
            for i in 0..len {
                let p = positions[i];
                let o = slot_keys[i];
                let wl = ctx.occ.win_len(p, o);
                ensure!(
                    wl >= *depth,
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: residual leaf window shorter than shared prefix"
                );
                wlen[i] = wl;
                let take = wl.min(S3_WINDOW_SYMS as u64) as usize;
                if take > 0 {
                    let start = i * S3_WINDOW_SYMS;
                    ctx.q.fill(p, &mut windows[start..start + take])?;
                }
            }
            for key in slot_keys.iter_mut() {
                *key = ctx.succ(*key);
            }
            let view = LeafView {
                pos: positions,
                succ_key: &slot_keys,
                wlen: &wlen,
                win: &windows,
            };
            let mut ws = SortWs::new(ctx.sigma as usize);
            let lcp_opt = if ctx.projection.need_lcp {
                Some(&mut lcp_vals[..])
            } else {
                None
            };
            sort_leaf(kind, &mut slots, ctx, &view, &mut ws, lcp_opt)?;
        }
    }
    let mut out_pos = Vec::with_capacity(len);
    let mut out_syms = Vec::with_capacity(len);
    for &s in &slots {
        let i = s as usize;
        out_pos.push(positions[i]);
        out_syms.push(prevs[i]);
    }
    // The exact sort above verifies strict total order on distinct positions,
    // so a duplicate position inside this leaf is refused by name; layer-wide
    // uniqueness follows from the strict p-ordered route stream and exact
    // bucket/child count accounting (no global bitmap).
    if ctx.projection.need_lcp {
        lcp_vals[0] = 0;
        for i in 1..len {
            let bound = ctx.n - out_pos[i - 1].max(out_pos[i]);
            ensure!(
                lcp_vals[i] <= bound,
                "ORDERED_RECORD_POSITION_INVALID: leaf LCP {} exceeds suffix bound {bound} at positions {}/{}",
                lcp_vals[i],
                out_pos[i - 1],
                out_pos[i]
            );
        }
    }
    let mut samples = Vec::new();
    for i in 0..len {
        let r = base + i as u64;
        if r % SA_STRIDE == 0 {
            let sa_r = (out_pos[i] + 1) % ctx.n;
            ensure!(
                sa_r < ctx.n,
                "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: SA_R out of range"
            );
            samples.push(sa_r);
        }
    }
    if ctx.projection.any_optional() {
        let lcp_opt = if ctx.projection.need_lcp {
            Some(&lcp_vals[..])
        } else {
            None
        };
        spool.append_run_projected(
            ctx,
            base,
            len as u64,
            &out_syms,
            &samples,
            &out_pos,
            lcp_opt,
            hint,
        )?;
    } else {
        spool.append_run(base, len as u64, &out_syms, &samples)?;
    }
    *leaf_total = leaf_total.checked_add(len as u64).ok_or_else(|| {
        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf count overflow")
    })?;
    Ok(())
}

/// Emit leaves may exceed `leaf_max` when many positions share one final
/// successor phrase.  Every Emit leaf group is one dense `(parent, bucket)`
/// group whose records already carry the same full successor rank and are
/// supplied in ascending position order, so oversized groups split exactly
/// into contiguous `leaf_max`-bounded runs without changing rank order.
#[allow(clippy::too_many_arguments)]
fn flat_leaf_multi_chunked(
    ctx: &S3Ctx,
    leaf_total: &mut u64,
    kind: &RunKind,
    base: u64,
    positions: &[u64],
    prevs: &[u32],
    spool: &mut FlatLayerSpool,
    hint: LeafBoundaryHint,
) -> Result<()> {
    let cap = usize::try_from(ctx.leaf_max.max(1))
        .unwrap_or(usize::MAX)
        .max(1);
    if positions.len() <= cap {
        return flat_leaf_multi(ctx, leaf_total, kind, base, positions, prevs, spool, hint);
    }
    ensure!(
        matches!(kind, RunKind::Emit { .. }),
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: non-Emit leaf count {} exceeds leaf_max {cap}",
        positions.len()
    );
    ensure!(
        positions.len() == prevs.len(),
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: mismatched multi-position leaf"
    );
    let mut off = 0usize;
    while off < positions.len() {
        let end = (off + cap).min(positions.len());
        let chunk_hint = if off == 0 {
            hint
        } else {
            LeafBoundaryHint {
                first_known: leaf_known_prefix(kind),
                first_exact: false,
            }
        };
        flat_leaf_multi(
            ctx,
            leaf_total,
            kind,
            base.checked_add(off as u64).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf run base overflow")
            })?,
            &positions[off..end],
            &prevs[off..end],
            spool,
            chunk_hint,
        )?;
        off = end;
    }
    Ok(())
}

fn flat_emit_leaf_from_order(
    ctx: &S3Ctx,
    leaf_total: &mut u64,
    kind: &RunKind,
    base: u64,
    recs: &[FlatRouteRec],
    group_order: &[u32],
    spool: &mut FlatLayerSpool,
    hint: LeafBoundaryHint,
) -> Result<()> {
    if group_order.len() == 1 {
        let r = &recs[group_order[0] as usize];
        return flat_leaf_singleton(
            ctx,
            leaf_total,
            base,
            r.p,
            r.prev_sym,
            spool,
            hint,
        );
    }
    let mut pos = Vec::with_capacity(group_order.len());
    let mut prev = Vec::with_capacity(group_order.len());
    for &idx in group_order {
        let r = &recs[idx as usize];
        pos.push(r.p);
        prev.push(r.prev_sym);
    }
    flat_leaf_multi_chunked(ctx, leaf_total, kind, base, &pos, &prev, spool, hint)
}

/// Exact layer-wide record accounting replacing the retired global permutation
/// bitmap: every active position at a layer is emitted exactly once as either a
/// leaf record or an active child payload record.  Together with the strict
/// ascending route-stream check and the final rank-spool `[0,n)` coverage check
/// this proves the emitted rank order is an exact permutation without an
/// `n/8` resident/ledger bitmap.
fn flat_check_layer_accounting(
    layer_records: u64,
    leaf_emitted: u64,
    active_records: u64,
) -> Result<()> {
    let total = leaf_emitted.checked_add(active_records).ok_or_else(|| {
        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: layer record accounting overflow")
    })?;
    ensure!(
        total == layer_records,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: layer leaf/active record accounting {leaf_emitted}+{active_records} != {layer_records}"
    );
    Ok(())
}

#[inline]
fn flat_is_leaf(kind: &RunKind, count: u64, leaf_max: u64) -> bool {
    match kind {
        // Emit groups always have identical successor windows; oversized
        // groups are emitted in leaf_max-bounded contiguous runs.
        RunKind::Emit { .. } => true,
        RunKind::Eof { .. } => count <= 1 || count <= leaf_max,
        // A depth-64 residual group is only a leaf when it fits leaf_max;
        // larger equal-prefix groups continue MSD distribution by the next
        // symbol (or reach Eof when the window ends) instead of exceeding the
        // bounded leaf workspace.
        RunKind::Normal { depth, .. } => {
            count <= 1 || (*depth >= PREFIX_CUTOFF && count <= leaf_max)
        }
    }
}

fn flat_partition_geometry(groups: u64, part_bits: u32) -> (u32, usize) {
    if groups <= 1 {
        return (0, 1);
    }
    let bits = u64::BITS - (groups - 1).leading_zeros();
    let pb = part_bits.min(bits).min(20);
    let shift = bits - pb;
    let parts = 1usize << pb;
    (shift, parts)
}

struct FlatRouteSweep {
    heads: Vec<u64>,
    pblocks: Vec<Vec<FlatRoutePBlock>>,
    files: Vec<Arc<PathBuf>>,
    part_file: Vec<usize>,
    counts: Vec<u64>,
}

struct FlatPartInfo {
    lo: u64,
    hi: u64,
    head: u64,
    count: u64,
    route_file: usize,
    pblocks: Vec<FlatRoutePBlock>,
}

/// Source of one dense-id range of route records inside a fused layer block:
/// the route file/head/count plus the dense parent base and any p-block splits.
struct FlatRangeSrc {
    file: Arc<File>,
    head: u64,
    count: u64,
    gid_base: u64,
    layout: RouteRecLayout,
    route_path: Option<Arc<PathBuf>>,
    file_idx: usize,
    pblocks: Vec<FlatRoutePBlock>,
}

/// Block-local active child writers for one fused phase block.
struct FlatBlockChildState {
    kinds: Vec<RunKind>,
    writers: Vec<Option<FlatChildWriter>>,
    extras: Vec<Vec<FlatChildExtResult>>,
}

impl FlatBlockChildState {
    fn new(kinds: Vec<RunKind>) -> Self {
        let n = kinds.len();
        Self {
            kinds,
            writers: (0..n).map(|_| None).collect(),
            extras: (0..n).map(|_| Vec::new()).collect(),
        }
    }
    fn len(&self) -> usize {
        self.kinds.len()
    }
    fn kind_index(&self, kind: &RunKind) -> Result<usize> {
        self.kinds.iter().position(|k| k == kind).ok_or_else(|| {
            anyhow!(
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: unplanned active child kind {kind:?}"
            )
        })
    }
    fn open_if_needed(&mut self, ctx: &S3Ctx, ci: usize) -> Result<()> {
        ensure!(
            ci < self.writers.len(),
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: child kind slot outside plan"
        );
        if self.writers[ci].is_none() {
            let pay_path = ctx.next_seg_path("fn");
            let desc_path = ctx.next_seg_path("fd");
            self.writers[ci] = Some(FlatChildWriter::open_block_local(
                self.kinds[ci].clone(),
                pay_path,
                desc_path,
            )?);
        }
        Ok(())
    }
    fn alloc_group(
        &mut self,
        ctx: &S3Ctx,
        ci: usize,
        base: u64,
        count: u64,
    ) -> Result<u64> {
        self.open_if_needed(ctx, ci)?;
        self.writers[ci]
            .as_mut()
            .expect("opened child writer")
            .alloc_group(base, count)
    }
    fn write_record(
        &mut self,
        ci: usize,
        delta: u64,
        gid: u64,
        gid_w: usize,
    ) -> Result<()> {
        let w = self
            .writers
            .get_mut(ci)
            .and_then(|w| w.as_mut())
            .ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: missing active child writer for slot {ci}")
            })?;
        w.write_record(delta, gid, gid_w)
    }
    fn note_external_records(&mut self, ci: usize, count: u64) -> Result<()> {
        let w = self
            .writers
            .get_mut(ci)
            .and_then(|w| w.as_mut())
            .ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: missing active child writer for slot {ci}")
            })?;
        w.note_external_records(count)
    }
    fn pay_logical(&self, ci: usize) -> u64 {
        self.writers
            .get(ci)
            .and_then(|w| w.as_ref())
            .map(|w| w.pay_logical)
            .unwrap_or(0)
    }
    fn push_shard(&mut self, ci: usize, off: u64, len: u64, count: u64) -> Result<()> {
        let w = self
            .writers
            .get_mut(ci)
            .and_then(|w| w.as_mut())
            .ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: missing active child writer for shard slot {ci}")
            })?;
        w.push_shard(off, len, count);
        Ok(())
    }
    fn add_extras(&mut self, exts: Vec<FlatChildExtResult>) -> Result<()> {
        for ext in exts {
            let ci = self.kind_index(&ext.kind)?;
            self.extras[ci].push(ext);
        }
        Ok(())
    }
    fn finish(mut self) -> Result<Vec<FlatBlockKindExts>> {
        let mut out = Vec::with_capacity(self.kinds.len());
        for ci in 0..self.kinds.len() {
            let main = match self.writers[ci].take() {
                Some(w) => Some(w.finish()?),
                None => None,
            };
            let extras = std::mem::take(&mut self.extras[ci]);
            ensure!(
                main.is_some() || extras.is_empty(),
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: supplementary child extent without descriptor extent"
            );
            out.push(FlatBlockKindExts {
                kind: self.kinds[ci].clone(),
                main,
                extras,
            });
        }
        Ok(out)
    }
}

struct FlatBlockKindExts {
    kind: RunKind,
    main: Option<FlatChildExtResult>,
    extras: Vec<FlatChildExtResult>,
}

struct FlatFusedBlockResult {
    kinds: Vec<FlatBlockKindExts>,
    spool: Option<FlatSpoolInfo>,
    leaf_total: u64,
}

fn flat_split_part_blocks(parts: &[FlatPartInfo], lanes: usize) -> Vec<(usize, usize)> {
    let weights: Vec<u64> = parts.iter().map(|p| p.count).collect();
    flat_split_part_blocks_weighted(parts, &weights, lanes)
}

/// Greedy contiguous block partition over parts, balancing supplied work
/// weights.  The process-layer caller supplies the structural cost weight and
/// the same block ranges drive route sweep and the fused grouping/emission
/// pass (one route file per block).
fn flat_split_part_blocks_weighted(
    parts: &[FlatPartInfo],
    weights: &[u64],
    lanes: usize,
) -> Vec<(usize, usize)> {
    let n = parts.len();
    if n == 0 {
        return Vec::new();
    }
    debug_assert_eq!(weights.len(), n);
    let lanes = lanes.max(1).min(n);
    let total: u64 = weights.iter().fold(0u64, |acc, &w| acc.saturating_add(w));
    let target = total.div_ceil(lanes as u64).max(1);
    let mut blocks = Vec::with_capacity(lanes);
    let mut start = 0usize;
    let mut acc = 0u64;
    for i in 0..n {
        if i > start
            && acc.saturating_add(weights[i]) > target
            && blocks.len() + 1 < lanes
        {
            blocks.push((start, i));
            start = i;
            acc = 0;
        }
        acc = acc.saturating_add(weights[i]);
    }
    blocks.push((start, n));
    blocks
}

fn flat_split_route_blocks(weights: &[u64], lanes: usize) -> Vec<(usize, usize)> {
    let n = weights.len();
    if n == 0 {
        return Vec::new();
    }
    let lanes = lanes.max(1).min(n);
    let total: u64 = weights.iter().fold(0u64, |acc, &w| acc.saturating_add(w));
    let target = total.div_ceil(lanes as u64).max(1);
    let mut blocks = Vec::with_capacity(lanes);
    let mut start = 0usize;
    let mut acc = 0u64;
    for i in 0..n {
        if i > start && acc.saturating_add(weights[i]) > target && blocks.len() + 1 < lanes {
            blocks.push((start, i));
            start = i;
            acc = 0;
        }
        acc = acc.saturating_add(weights[i]);
    }
    blocks.push((start, n));
    blocks
}

/// Per-task nested work lanes for a huge single-parent task.  A task is
/// eligible for parallel count/scatter work in proportion to its share of one
/// worker's slice of the active layer; small tasks stay on the owning fused
/// phase block worker (1 lane), while a task that alone exceeds the per-worker
/// layer share spreads across at most `max_lanes` lanes so the owning block
/// does not become a serial straggler.  This is a work-share geometry, not a
/// corpus-size threshold.
fn flat_task_lanes(count: u64, task_share: u64, max_lanes: usize) -> usize {
    if count == 0 || task_share == 0 || max_lanes <= 1 {
        return 1;
    }
    let want = count.div_ceil(task_share);
    usize::try_from(want).unwrap_or(usize::MAX).clamp(1, max_lanes)
}

fn flat_child_kind_candidates(
    parent_kind: &RunKind,
    sigma: u32,
    succ_bytes: u8,
) -> Result<Vec<RunKind>> {
    let nbuckets = layer_nbuckets(parent_kind, sigma)?;
    let mut kinds = Vec::new();
    for b in 0..nbuckets.min(2) {
        let ck = child_kind_of(parent_kind, b, succ_bytes)?;
        if !kinds.contains(&ck) {
            kinds.push(ck);
        }
    }
    ensure!(
        !kinds.is_empty(),
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: parent kind has no child bucket"
    );
    Ok(kinds)
}

/// Linear grouping order for one loaded in-partition route stream.  `recs` is
/// in strictly ascending `p` order (the route-stream invariant), so stable
/// counting by `gid` followed by stable counting by `bucket` per gid yields the
/// exact `(gid, bucket, p)` order of the retired comparison sort.  The input
/// slice is not reordered: the fused pass still writes active child payloads
/// in its original p order.  The transient index workspace is charged by
/// `S3_FLAT_GROUP_ORDER_BYTES` per record.
fn flat_group_order(
    recs: &[FlatRouteRec],
    lo: u64,
    hi: u64,
    nbuckets: usize,
) -> Result<Vec<u32>> {
    let len = recs.len();
    ensure!(
        len <= u32::MAX as usize,
        "TOKEN_SPACE_EXPANSION_CREDIT_REFUSED: loaded partition record count {len} exceeds 32-bit grouping index"
    );
    ensure!(
        lo < hi,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty dense parent range"
    );
    let ng_u64 = hi - lo;
    ensure!(
        ng_u64 <= len as u64,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: missing dense parent group {lo} in route range"
    );
    let ng = ng_u64 as usize;
    let mut gid_offsets = vec![0u32; ng];
    for i in 0..len {
        if i > 0 {
            ensure!(
                recs[i].p > recs[i - 1].p,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route stream positions are not ascending"
            );
        }
        let r = &recs[i];
        ensure!(
            r.gid >= lo && r.gid < hi,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent id {} outside range {}..{}",
            r.gid,
            lo,
            hi
        );
        gid_offsets[(r.gid - lo) as usize] += 1;
    }
    let mut acc = 0u32;
    for (gi, c) in gid_offsets.iter_mut().enumerate() {
        ensure!(
            *c > 0,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: missing dense parent group {} in route range",
            lo + gi as u64
        );
        acc = acc.checked_add(*c).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent count overflow")
        })?;
        *c = acc;
    }
    ensure!(
        acc as usize == len,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent count mismatch"
    );
    let mut order = vec![0u32; len];
    if len == 0 {
        return Ok(order);
    }
    // Stable scatter by gid from the reverse p-order identity; afterwards
    // `gid_offsets[gi]` is the start offset of gid `lo + gi`.
    for i in (0..len).rev() {
        let gi = (recs[i].gid - lo) as usize;
        let c = gid_offsets[gi];
        ensure!(
            c > 0,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent group order overflow"
        );
        gid_offsets[gi] = c - 1;
        order[(c - 1) as usize] = i as u32;
    }
    let mut max_slice = 0usize;
    for gi in 0..ng {
        let s = gid_offsets[gi] as usize;
        let e = if gi + 1 < ng {
            gid_offsets[gi + 1] as usize
        } else {
            len
        };
        ensure!(
            e > s,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: missing dense parent group {} in route range",
            lo + gi as u64
        );
        max_slice = max_slice.max(e - s);
    }
    let mut tmp = vec![0u32; max_slice];
    let mut bucket_offsets = vec![0u32; nbuckets];
    let mut touched: Vec<u32> = Vec::new();
    for gi in 0..ng {
        let s = gid_offsets[gi] as usize;
        let e = if gi + 1 < ng {
            gid_offsets[gi + 1] as usize
        } else {
            len
        };
        let n = e - s;
        if n <= 1 {
            continue;
        }
        touched.clear();
        for k in s..e {
            let b = recs[order[k] as usize].bucket();
            ensure!(
                b < nbuckets,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: distribution bucket overflow"
            );
            if bucket_offsets[b] == 0 {
                touched.push(b as u32);
            }
            bucket_offsets[b] += 1;
        }
        touched.sort_unstable();
        let mut end = 0u32;
        for &b in &touched {
            let c = bucket_offsets[b as usize];
            end = end.checked_add(c).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat group order overflow")
            })?;
            bucket_offsets[b as usize] = end;
        }
        for k in (s..e).rev() {
            let b = recs[order[k] as usize].bucket();
            let c = bucket_offsets[b];
            let c = c.checked_sub(1).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat group bucket order underflow")
            })?;
            bucket_offsets[b] = c;
            tmp[c as usize] = order[k];
        }
        order[s..e].copy_from_slice(&tmp[..n]);
        for &b in &touched {
            bucket_offsets[b as usize] = 0;
        }
    }
    Ok(order)
}

#[allow(clippy::too_many_arguments)]
fn flat_walk_loaded_groups<F>(
    ctx: &S3Ctx,
    parent_kind: &RunKind,
    desc: &mut FlatDescReader,
    lo: u64,
    hi: u64,
    recs: &mut [FlatRouteRec],
    succ_bytes: u8,
    mut on_group: F,
) -> Result<()>
where
    F: FnMut(&RunKind, u64, u64, bool, &mut [FlatRouteRec], &[u32], LeafBoundaryHint) -> Result<()>,
{
    let nbuckets = layer_nbuckets(parent_kind, ctx.sigma)?;
    let order = flat_group_order(recs, lo, hi, nbuckets)?;
    let mut current_gid = lo;
    let mut i = 0usize;
    while i < order.len() {
        let gid = recs[order[i] as usize].gid;
        ensure!(
            gid == current_gid,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: missing dense parent group {current_gid} in route range"
        );
        let (pbase, pcount) = desc.next_for_gid(gid)?;
        current_gid += 1;
        let mut gid_end = i + 1;
        while gid_end < order.len() && recs[order[gid_end] as usize].gid == gid {
            gid_end += 1;
        }
        let mut j = i;
        let mut sibling_off = 0u64;
        let mut prev_bucket: Option<usize> = None;
        while j < gid_end {
            let bucket = recs[order[j] as usize].bucket();
            ensure!(
                bucket < nbuckets,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: distribution bucket overflow"
            );
            let b_start = j;
            let mut b_end = j + 1;
            while b_end < gid_end
                && recs[order[b_end] as usize].bucket() == bucket
            {
                b_end += 1;
            }
            let cnt = (b_end - b_start) as u64;
            let ck = child_kind_of(parent_kind, bucket, succ_bytes)?;
            let cbase = pbase.checked_add(sibling_off).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: child base overflow")
            })?;
            let cend = cbase.checked_add(cnt).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: child extent overflow")
            })?;
            let pend = pbase.checked_add(pcount).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: parent extent overflow")
            })?;
            ensure!(
                cend <= pend,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: child interval exceeds parent"
            );
            let is_leaf = flat_is_leaf(&ck, cnt, ctx.leaf_max);
            let hint = match prev_bucket {
                Some(pb) => sibling_boundary_hint(parent_kind, pb, bucket),
                None => LeafBoundaryHint::default(),
            };
            on_group(
                &ck,
                cbase,
                cnt,
                is_leaf,
                recs,
                &order[b_start..b_end],
                hint,
            )?;
            prev_bucket = Some(bucket);
            sibling_off += cnt;
            j = b_end;
        }
        ensure!(
            sibling_off == pcount,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route record count {sibling_off} != parent count {pcount} for group {gid}"
        );
        i = gid_end;
    }
    ensure!(
        current_gid == hi,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: missing dense parent descriptors {}..{}",
        current_gid,
        hi
    );
    Ok(())
}

#[allow(clippy::too_many_arguments)]
fn flat_process_loaded_range(
    ctx: &S3Ctx,
    parent_kind: &RunKind,
    desc: &mut FlatDescReader,
    lo: u64,
    hi: u64,
    src: &FlatRangeSrc,
    succ_bytes: u8,
    gid_w: usize,
    children: &mut FlatBlockChildState,
    leaf_total: &mut u64,
    spool: &mut FlatLayerSpool,
) -> Result<()> {
    let mut rd = FlatRouteReader::new(
        src.file.clone(),
        src.head,
        src.count,
        src.gid_base,
        src.layout,
        true,
    );
    let mut recs = Vec::with_capacity(src.count as usize);
    while let Some(rec) = rd.next()? {
        ensure!(
            rec.gid >= lo && rec.gid < hi,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent id {} outside range {}..{}",
            rec.gid,
            lo,
            hi
        );
        recs.push(rec);
    }
    ensure!(
        recs.len() as u64 == src.count,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: shortened dense parent stream"
    );
    let mut leaf_emitted = 0u64;
    let mut active_alloc = vec![0u64; children.len()];
    flat_walk_loaded_groups(
        ctx,
        parent_kind,
        desc,
        lo,
        hi,
        &mut recs,
        succ_bytes,
        |ck, cbase, cnt, is_leaf, recs, group_order, hint| {
            if is_leaf {
                leaf_emitted = leaf_emitted
                    .checked_add(group_order.len() as u64)
                    .ok_or_else(|| anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf count overflow"))?;
                flat_emit_leaf_from_order(
                    ctx,
                    leaf_total,
                    ck,
                    cbase,
                    recs,
                    group_order,
                    spool,
                    hint,
                )?;
            } else {
                let ci = children.kind_index(ck)?;
                ensure!(
                    ci < FLAT_ROUTE_LEAF_TAG as usize,
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: child kind table overflow"
                );
                let cgid = children.alloc_group(ctx, ci, cbase, cnt)?;
                active_alloc[ci] = active_alloc[ci].checked_add(cnt).ok_or_else(|| {
                    anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active record accounting overflow")
                })?;
                for &idx in group_order {
                    let r = &mut recs[idx as usize];
                    r.gid = cgid;
                    r.set_child_slot(ci)?;
                }
            }
            Ok(())
        },
    )?;
    // `recs` stays in route-stream p order; active groups overwrote `gid`
    // with their block-local dense child gid, so no p-order restore is needed.
    let mut starts: Vec<Option<(u64, u64)>> = (0..children.len()).map(|_| None).collect();
    let mut prev_p = vec![0u64; children.len()];
    let mut written = vec![0u64; children.len()];
    for r in recs.iter() {
        let Some(ci) = r.child_slot() else {
            continue;
        };
        let ci = ci as usize;
        ensure!(
            ci < children.len(),
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: child kind slot outside plan"
        );
        let st = match &mut starts[ci] {
            Some(st) => st,
            None => {
                let start = children.pay_logical(ci);
                starts[ci] = Some((start, 0));
                starts[ci].as_mut().unwrap()
            }
        };
        let delta = r.p.checked_sub(prev_p[ci]).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active payload position underflow")
        })?;
        prev_p[ci] = r.p;
        st.1 += 1;
        written[ci] = written[ci].checked_add(1).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active record count overflow")
        })?;
        children.write_record(ci, delta, r.gid, gid_w)?;
    }
    let mut active_total = 0u64;
    for ci in 0..children.len() {
        ensure!(
            written[ci] == active_alloc[ci],
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: active child record write count {} != allocated {} in loaded task",
            written[ci],
            active_alloc[ci]
        );
        active_total = active_total.checked_add(active_alloc[ci]).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active record accounting overflow")
        })?;
    }
    flat_check_layer_accounting(src.count, leaf_emitted, active_total)?;
    for (ci, st) in starts.into_iter().enumerate() {
        if let Some((start, count)) = st {
            let len = children.pay_logical(ci) - start;
            ensure!(
                len > 0,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty active child shard"
            );
            children.push_shard(ci, start, len, count)?;
        }
    }
    Ok(())
}

#[derive(Debug)]
struct FlatPBlockCount {
    counts: Vec<u64>,
    first_p: u64,
    last_p_any: u64,
}

#[allow(clippy::too_many_arguments)]
fn flat_count_pblock(
    pblocks: &[FlatRoutePBlock],
    bi: usize,
    gid: u64,
    src: &FlatRangeSrc,
    nbuckets: usize,
    route_files: &[Arc<File>],
) -> Result<FlatPBlockCount> {
    let pb = pblocks[bi];
    ensure!(
        pb.head != 0 && pb.count > 0,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty flat route p-block"
    );
    let file = if src.route_path.is_some() {
        src.file.clone()
    } else {
        route_files
            .get(pb.file)
            .cloned()
            .ok_or_else(|| anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: route p-block file index {} outside route files", pb.file))?
    };
    let mut rd = FlatRouteReader::new_at(
        file,
        pb.head,
        pb.count,
        src.gid_base,
        src.layout,
        false,
        pb.prev_p_base,
    );
    let mut counts = vec![0u64; nbuckets];
    let mut first_p = 0u64;
    let mut last_any = 0u64;
    let mut seen = 0u64;
    while let Some(rec) = rd.next()? {
        ensure!(
            rec.gid == gid,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent id {} != single parent {gid}",
            rec.gid
        );
        let b = rec.bucket();
        ensure!(
            b < nbuckets,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: distribution bucket overflow"
        );
        if seen == 0 {
            first_p = rec.p;
        }
        last_any = rec.p;
        counts[b] = counts[b].checked_add(1).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: bucket record count overflow")
        })?;
        seen += 1;
    }
    ensure!(
        seen == pb.count,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route p-block record count {seen} != planned {}",
        pb.count
    );
    let next_head = if bi + 1 < pblocks.len() && pblocks[bi + 1].file == pb.file {
        pblocks[bi + 1].head
    } else {
        0
    };
    ensure!(
        rd.pos == rd.len,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat p-block route frame has trailing bytes"
    );
    ensure!(
        rd.cur_off == next_head,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat p-block route chunk chain mismatch"
    );
    Ok(FlatPBlockCount {
        counts,
        first_p,
        last_p_any: last_any,
    })
}

#[allow(clippy::too_many_arguments)]
fn flat_count_route_pblocks(
    pblocks: &[FlatRoutePBlock],
    gid: u64,
    src: &FlatRangeSrc,
    nbuckets: usize,
    lanes: usize,
    route_files: &[Arc<File>],
) -> Result<Vec<FlatPBlockCount>> {
    let weights: Vec<u64> = pblocks.iter().map(|pb| pb.count).collect();
    let ranges = flat_split_route_blocks(&weights, lanes);
    std::thread::scope(|sc| -> Result<Vec<FlatPBlockCount>> {
        let mut handles = Vec::with_capacity(ranges.len());
        for &(b0, b1) in &ranges {
            handles.push(sc.spawn(move || -> Result<Vec<FlatPBlockCount>> {
                let mut out = Vec::with_capacity(b1 - b0);
                for bi in b0..b1 {
                    out.push(flat_count_pblock(
                        pblocks, bi, gid, src, nbuckets, route_files,
                    )?);
                }
                Ok(out)
            }));
        }
        let mut out = Vec::new();
        for h in handles {
            out.extend(h.join().map_err(|_| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat p-block count worker panicked")
            })??);
        }
        Ok(out)
    })
}

fn flat_single_leaf_flags(
    ctx: &S3Ctx,
    parent_kind: &RunKind,
    succ_bytes: u8,
    counts: &[u64],
) -> Result<Vec<bool>> {
    let mut flags = Vec::with_capacity(counts.len());
    for (b, &cnt) in counts.iter().enumerate() {
        let leaf = if cnt == 0 {
            false
        } else {
            let ck = child_kind_of(parent_kind, b, succ_bytes)?;
            flat_is_leaf(&ck, cnt, ctx.leaf_max)
        };
        flags.push(leaf);
    }
    Ok(flags)
}

struct FlatDirectLaneResult {
    exts: Vec<FlatChildExtResult>,
    singletons: Vec<(u32, u64, u32)>,
    multis: Vec<(u32, u64, u32)>,
}

#[inline]
fn flat_direct_file(
    task_file: &Arc<File>,
    route_files: &[Arc<File>],
    task_fixed_file: bool,
    pb: &FlatRoutePBlock,
) -> Result<Arc<File>> {
    if task_fixed_file {
        Ok(task_file.clone())    } else {
        route_files.get(pb.file).cloned().ok_or_else(|| {
            anyhow!(
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route p-block file index {} outside route files",
                pb.file
            )
        })
    }
}

/// Direct single-parent scatter: read each route p-block once and write its
/// active records straight into per-lane p-ordered child payload extents.
/// Bucket→dense-child-gid mapping is already resolved into `active_slot` /
/// `active_cgid`, so there are no per-bucket chunk buffers and no 100k-way
/// heap.  Leaf buckets are collected by exact count: singleton leaves remain
/// O(nbuckets) tiny entries and multi-position leaves are grouped after the
/// lane join.
#[allow(clippy::too_many_arguments)]
fn flat_scatter_direct_pblocks(
    ctx: &S3Ctx,
    gid: u64,
    gid_base: u64,
    layout: RouteRecLayout,
    pblocks: &[FlatRoutePBlock],
    task_file: &Arc<File>,
    route_files: &[Arc<File>],
    task_fixed_file: bool,
    gid_w: usize,
    active_slot: &[u16],
    active_cgid: &[u64],
    leaf_flags: &[bool],
    counts: &[u64],
    child_kinds: &[RunKind],
    lanes: usize,
) -> Result<Vec<FlatDirectLaneResult>> {
    struct DirectWriter {
        ci: usize,
        path: PathBuf,
        writer: std::io::BufWriter<File>,
        written: u64,
        count: u64,
        gid_lo: u64,
        gid_hi: u64,
    }
    ensure!(
        !pblocks.is_empty(),
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty single-parent route p-block plan"
    );
    ensure!(
        active_slot.len() == active_cgid.len()
            && active_slot.len() == leaf_flags.len()
            && active_slot.len() == counts.len(),
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: single-parent direct mapping width mismatch"
    );
    ensure!(
        child_kinds.len() <= FLAT_ROUTE_LEAF_TAG as usize,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: child kind table overflow"
    );
    let weights: Vec<u64> = pblocks.iter().map(|pb| pb.count).collect();
    let ranges = flat_split_route_blocks(&weights, lanes.max(1));
    std::thread::scope(|sc| -> Result<Vec<FlatDirectLaneResult>> {
        let mut handles = Vec::with_capacity(ranges.len());
        for &(b0, b1) in &ranges {
            handles.push(sc.spawn(move || -> Result<FlatDirectLaneResult> {
                let mut writers: Vec<DirectWriter> = Vec::new();
                let mut prev_p_out = [0u64; FLAT_ROUTE_LEAF_TAG as usize];
                let mut started_out = [false; FLAT_ROUTE_LEAF_TAG as usize];
                let mut singletons: Vec<(u32, u64, u32)> = Vec::new();
                let mut multis: Vec<(u32, u64, u32)> = Vec::new();
                let mut last_p: Option<u64> = None;
                for bi in b0..b1 {
                    let pb = pblocks[bi];
                    ensure!(
                        pb.head != 0 && pb.count > 0,
                        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty flat route p-block"
                    );
                    let file = flat_direct_file(task_file, route_files, task_fixed_file, &pb)?;
                    let mut rd = FlatRouteReader::new_at(
                        file,
                        pb.head,
                        pb.count,
                        gid_base,
                        layout,
                        true,
                        pb.prev_p_base,
                    );
                    while let Some(rec) = rd.next()? {
                        ensure!(
                            rec.gid == gid,
                            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent id {} != single parent {gid}",
                            rec.gid
                        );
                        ensure!(
                            rec.p < ctx.n,
                            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: expansion is not a permutation"
                        );
                        if let Some(lp) = last_p {
                            ensure!(
                                rec.p > lp,
                                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: single-parent route positions are not disjoint ascending"
                            );
                        }
                        last_p = Some(rec.p);
                        let b = rec.bucket();
                        ensure!(
                            b < counts.len(),
                            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: distribution bucket overflow"
                        );
                        if leaf_flags[b] {
                            ensure!(
                                counts[b] > 0,
                                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty leaf bucket record"
                            );
                            if counts[b] == 1 {
                                singletons.push((b as u32, rec.p, rec.prev_sym));
                            } else {
                                multis.push((b as u32, rec.p, rec.prev_sym));
                            }
                        } else {
                            let slot = active_slot[b] as usize;
                            ensure!(
                                slot < child_kinds.len(),
                                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: active bucket child slot outside plan"
                            );
                            let ci = slot;
                            let cgid = active_cgid[b];
                            let wi = match writers.iter().position(|w| w.ci == ci) {
                                Some(wi) => wi,
                                None => {
                                    let path = ctx.next_seg_path("fp");
                                    let f = OpenOptions::new()
                                        .create(true)
                                        .truncate(true)
                                        .write(true)
                                        .open(&path)
                                        .with_context(|| format!("create {}", path.display()))?;
                                    writers.push(DirectWriter {
                                        ci,
                                        path,
                                        writer: std::io::BufWriter::with_capacity(
                                            S3_FLAT_DIRECT_BUF,
                                            f,
                                        ),
                                        written: 0,
                                        count: 0,
                                        gid_lo: u64::MAX,
                                        gid_hi: 0,
                                    });
                                    writers.len() - 1
                                }
                            };
                            let delta = if started_out[ci] {
                                let d = rec.p.checked_sub(prev_p_out[ci]).ok_or_else(|| {
                                    anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active child position underflow")
                                })?;
                                ensure!(
                                    d > 0,
                                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: active child positions are not ascending"
                                );
                                d
                            } else {
                                rec.p
                            };
                            started_out[ci] = true;
                            prev_p_out[ci] = rec.p;
                            let mut buf = [0u8; 24];
                            let mut n = encode_varint_into(&mut buf, delta);
                            n += put_packed(&mut buf[n..], cgid, gid_w);
                            let w = &mut writers[wi];
                            w.writer.write_all(&buf[..n])?;
                            w.written = w.written.checked_add(n as u64).ok_or_else(|| {
                                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active shard byte overflow")
                            })?;
                            w.count = w.count.checked_add(1).ok_or_else(|| {
                                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active shard record overflow")
                            })?;
                            w.gid_lo = w.gid_lo.min(cgid);
                            w.gid_hi = w.gid_hi.max(cgid.checked_add(1).ok_or_else(|| {
                                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense group id overflow")
                            })?);
                        }
                    }
                    let next_head = if bi + 1 < pblocks.len() && pblocks[bi + 1].file == pb.file
                    {
                        pblocks[bi + 1].head
                    } else {
                        0
                    };
                    ensure!(
                        rd.pos == rd.len,
                        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat p-block route frame has trailing bytes"
                    );
                    ensure!(
                        rd.cur_off == next_head,
                        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat p-block route chunk chain mismatch"
                    );
                }
                let mut exts = Vec::with_capacity(writers.len());
                for mut w in writers {
                    w.writer.flush()?;
                    ensure!(
                        w.written > 0 && w.count > 0 && w.gid_lo < w.gid_hi,
                        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty active child shard"
                    );
                    exts.push(FlatChildExtResult {
                        kind: child_kinds[w.ci].clone(),
                        pay_path: w.path,
                        desc_path: None,
                        gid_start: 0,
                        desc_prev_start: 0,
                        groups: 0,
                        records: 0,
                        first_base: None,
                        last_end: 0,
                        gid_base: 0,
                        shards: vec![FlatChildShard {
                            off: 0,
                            len: w.written,
                            count: w.count,
                            gid_lo: w.gid_lo,
                            gid_hi: w.gid_hi,
                        }],
                    });
                }
                Ok(FlatDirectLaneResult {
                    exts,
                    singletons,
                    multis,
                })
            }));
        }
        let mut out = Vec::with_capacity(handles.len());
        for h in handles {
            out.push(h.join().map_err(|_| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: single-parent direct shard worker panicked")
            })??);
        }
        Ok(out)
    })
}

#[allow(clippy::too_many_arguments)]
fn flat_process_single_range(
    ctx: &S3Ctx,
    parent_kind: &RunKind,
    desc: &mut FlatDescReader,
    gid: u64,
    src: &FlatRangeSrc,
    route_files: &[Arc<File>],
    succ_bytes: u8,
    gid_w: usize,
    children: &mut FlatBlockChildState,
    leaf_total: &mut u64,
    spool: &mut FlatLayerSpool,
    task_share: u64,
) -> Result<()> {
    let lanes = flat_task_lanes(src.count, task_share, ctx.workers);
    let (pbase, pcount) = desc.next_for_gid(gid)?;
    ensure!(
        src.count == pcount,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route record count {} != parent count {pcount} for group {gid}",
        src.count
    );
    let nbuckets = layer_nbuckets(parent_kind, ctx.sigma)?;
    let task_fixed_file = src.route_path.is_some();
    let task_file = match &src.route_path {
        Some(p) => Arc::new(open_chunk_file(p)?),
        None => src.file.clone(),
    };
    let mut owned_pblocks: Vec<FlatRoutePBlock> = Vec::new();
    let counts: Vec<u64>;
    let pblocks: &[FlatRoutePBlock];
    if lanes > 1 && src.pblocks.len() > 1 {
        ensure!(
            src.pblocks[0].head == src.head,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat route p-block head mismatch"
        );
        let mut planned = 0u64;
        for pb in &src.pblocks {
            ensure!(
                pb.head != 0 && pb.count > 0,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty flat route p-block"
            );
            planned = planned.checked_add(pb.count).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: route p-block count overflow")
            })?;
        }
        ensure!(
            planned == src.count,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route p-block count {planned} != parent count {}",
            src.count
        );
        let pcounts = flat_count_route_pblocks(
            &src.pblocks,
            gid,
            src,
            nbuckets,
            lanes,
            route_files,
        )?;
        ensure!(
            pcounts.len() == src.pblocks.len(),
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route p-block count pass result mismatch"
        );
        let mut total_counts = vec![0u64; nbuckets];
        let mut total = 0u64;
        let mut prev_last: Option<u64> = None;
        for pc in pcounts.iter() {
            ensure!(
                pc.counts.len() == nbuckets,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route p-block bucket table width mismatch"
            );
            if let Some(pl) = prev_last {
                ensure!(
                    pc.first_p > pl,
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route stream positions are not ascending"
                );
            }
            prev_last = Some(pc.last_p_any);
            for b in 0..nbuckets {
                let c = pc.counts[b];
                total_counts[b] = total_counts[b].checked_add(c).ok_or_else(|| {
                    anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: bucket record count overflow")
                })?;
                total = total.checked_add(c).ok_or_else(|| {
                    anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: bucket record count overflow")
                })?;
            }
        }
        ensure!(
            total == pcount && total == src.count,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: bucket record count {total} != parent count {pcount}"
        );
        counts = total_counts;
        pblocks = &src.pblocks;
    } else {
        let mut c = vec![0u64; nbuckets];
        let mut rd = FlatRouteReader::new(
            task_file.clone(),
            src.head,
            src.count,
            src.gid_base,
            src.layout,
            false,
        );
        let mut seen = 0u64;
        while let Some(rec) = rd.next()? {
            ensure!(
                rec.gid == gid,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent id {} != single parent {gid}",
                rec.gid
            );
            let b = rec.bucket();
            ensure!(
                b < nbuckets,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: distribution bucket overflow"
            );
            c[b] = c[b].checked_add(1).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: bucket record count overflow")
            })?;
            seen += 1;
        }
        ensure!(
            seen == src.count,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route record count {seen} != parent count {}",
            src.count
        );
        counts = c;
        owned_pblocks.push(FlatRoutePBlock {
            head: src.head,
            tail: 0,
            count: src.count,
            prev_p_base: 0,
            file: src.file_idx,
        });
        pblocks = &owned_pblocks;
    }
    ensure!(
        counts.len() == nbuckets,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: single-parent bucket count width mismatch"
    );
    let pend = pbase.checked_add(pcount).ok_or_else(|| {
        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: parent extent overflow")
    })?;
    let leaf_flags = flat_single_leaf_flags(ctx, parent_kind, succ_bytes, &counts)?;
    let mut active_slot = vec![u16::MAX; nbuckets];
    let mut active_cgid = vec![0u64; nbuckets];
    let mut has_singleton_leaf = false;
    let mut active_kind_records = vec![0u64; children.len()];
    let mut sibling_off = 0u64;
    for b in 0..nbuckets {
        let cnt = counts[b];
        if cnt == 0 {
            continue;
        }
        let ck = child_kind_of(parent_kind, b, succ_bytes)?;
        let cbase = pbase.checked_add(sibling_off).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: child base overflow")
        })?;
        let cend = cbase.checked_add(cnt).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: child extent overflow")
        })?;
        ensure!(
            cend <= pend,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: child interval exceeds parent"
        );
        if leaf_flags[b] {
            if cnt == 1 {
                has_singleton_leaf = true;
            }
        } else {
            let ci = children.kind_index(&ck)?;
            ensure!(
                ci < FLAT_ROUTE_LEAF_TAG as usize,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: child kind table overflow"
            );
            let cgid = children.alloc_group(ctx, ci, cbase, cnt)?;
            active_slot[b] = u16::try_from(ci).map_err(|_| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: child slot overflow")
            })?;
            active_cgid[b] = cgid;
            active_kind_records[ci] = active_kind_records[ci]
                .checked_add(cnt)
                .ok_or_else(|| {
                    anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active record accounting overflow")
                })?;
        }
        sibling_off += cnt;
    }
    ensure!(
        sibling_off == pcount,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: bucket record count {sibling_off} != parent count {pcount}"
    );
    let child_kinds: Vec<RunKind> = children.kinds.clone();
    let lane_results = flat_scatter_direct_pblocks(
        ctx,
        gid,
        src.gid_base,
        src.layout,
        pblocks,
        &task_file,
        route_files,
        task_fixed_file,
        gid_w,
        &active_slot,
        &active_cgid,
        &leaf_flags,
        &counts,
        &child_kinds,
        lanes,
    )?;
    let mut leaf_single_p = if has_singleton_leaf {
        vec![u64::MAX; nbuckets]
    } else {
        Vec::new()
    };
    let mut leaf_single_sym = if has_singleton_leaf {
        vec![0u32; nbuckets]
    } else {
        Vec::new()
    };
    let mut multi_leaves: std::collections::HashMap<u32, Vec<(u64, u32)>> =
        std::collections::HashMap::new();
    let mut direct_records_by_kind = vec![0u64; children.len()];
    let mut direct_exts: Vec<FlatChildExtResult> = Vec::new();
    for lr in lane_results {
        for ext in lr.exts {
            let ci = child_kinds
                .iter()
                .position(|k| k == &ext.kind)
                .ok_or_else(|| {
                    anyhow!(
                        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: unplanned direct child kind {:?}",
                        ext.kind
                    )
                })?;
            for sh in &ext.shards {
                direct_records_by_kind[ci] = direct_records_by_kind[ci]
                    .checked_add(sh.count)
                    .ok_or_else(|| {
                        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: direct record count overflow")
                    })?;
            }
            direct_exts.push(ext);
        }
        for (b, p, ps) in lr.singletons {
            let b = b as usize;
            ensure!(
                b < nbuckets && leaf_flags[b] && counts[b] == 1,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: single-parent singleton leaf bucket mismatch"
            );
            ensure!(
                leaf_single_p[b] == u64::MAX,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: single-parent leaf bucket record count mismatch"
            );
            leaf_single_p[b] = p;
            leaf_single_sym[b] = ps;
        }
        for (b, p, ps) in lr.multis {
            let b = b as usize;
            ensure!(
                b < nbuckets && leaf_flags[b] && counts[b] > 1,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: single-parent multi leaf bucket mismatch"
            );
            multi_leaves.entry(b as u32).or_default().push((p, ps));
        }
    }
    children.add_extras(direct_exts)?;
    let mut leaf_records = 0u64;
    let mut active_records = 0u64;
    for b in 0..nbuckets {
        if counts[b] == 0 || !leaf_flags[b] {
            continue;
        }
        if counts[b] == 1 {
            ensure!(
                !leaf_single_p.is_empty() && leaf_single_p[b] != u64::MAX,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: single-parent leaf bucket record count mismatch"
            );
            leaf_records = leaf_records.checked_add(1).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf count overflow")
            })?;
        } else {
            let got = multi_leaves.get(&(b as u32)).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: single-parent leaf bucket record count mismatch")
            })?;
            ensure!(
                got.len() as u64 == counts[b],
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: single-parent leaf bucket record count mismatch"
            );
            leaf_records = leaf_records.checked_add(got.len() as u64).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf count overflow")
            })?;
        }
    }
    for ci in 0..children.len() {
        ensure!(
            direct_records_by_kind[ci] == active_kind_records[ci],
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: direct active record count {} != allocated {} for {kind:?}",
            direct_records_by_kind[ci],
            active_kind_records[ci],
            kind = child_kinds[ci]
        );
        if active_kind_records[ci] > 0 {
            children.note_external_records(ci, active_kind_records[ci])?;
        }
        active_records = active_records
            .checked_add(direct_records_by_kind[ci])
            .ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active record accounting overflow")
            })?;
    }
    flat_check_layer_accounting(pcount, leaf_records, active_records)?;
    let mut sibling_off = 0u64;
    let mut prev_bucket: Option<usize> = None;
    for b in 0..nbuckets {
        let cnt = counts[b];
        if cnt == 0 {
            continue;
        }
        let hint = match prev_bucket {
            Some(pb) => sibling_boundary_hint(parent_kind, pb, b),
            None => LeafBoundaryHint::default(),
        };
        let cbase = pbase.checked_add(sibling_off).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: child base overflow")
        })?;
        if leaf_flags[b] {
            let ck = child_kind_of(parent_kind, b, succ_bytes)?;
            if cnt == 1 {
                let p = leaf_single_p[b];
                ensure!(
                    p != u64::MAX,
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: single-parent leaf bucket record count mismatch"
                );
                flat_leaf_singleton(
                    ctx,
                    leaf_total,
                    cbase,
                    p,
                    leaf_single_sym[b],
                    spool,
                    hint,
                )?;
            } else {
                let items = multi_leaves.remove(&(b as u32)).ok_or_else(|| {
                    anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: single-parent leaf bucket record count mismatch")
                })?;
                ensure!(
                    items.len() as u64 == cnt,
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: single-parent leaf bucket record count mismatch"
                );
                let mut pos = Vec::with_capacity(items.len());
                let mut prevs = Vec::with_capacity(items.len());
                for (p, ps) in items {
                    pos.push(p);
                    prevs.push(ps);
                }
                flat_leaf_multi_chunked(ctx, leaf_total, &ck, cbase, &pos, &prevs, spool, hint)?;
            }
        }
        sibling_off += cnt;
        prev_bucket = Some(b);
    }
    ensure!(
        multi_leaves.is_empty(),
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: unconsumed single-parent leaf buckets"
    );
    ensure!(
        sibling_off == pcount,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: bucket record count {sibling_off} != parent count {pcount}"
    );
    Ok(())
}

#[allow(clippy::too_many_arguments)]
fn flat_fused_range(
    ctx: &S3Ctx,
    parent_kind: &RunKind,
    succ_bytes: u8,
    desc: &mut FlatDescReader,
    lo: u64,
    hi: u64,
    src: FlatRangeSrc,
    opts: FlatOpts,
    full_gid_w: usize,
    children: &mut FlatBlockChildState,
    leaf_total: &mut u64,
    spool: &mut FlatLayerSpool,
    task_share: u64,
    route_files: &[Arc<File>],
) -> Result<()> {
    ensure!(
        lo < hi,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty dense parent range"
    );
    if src.count == 0 {
        return Ok(());
    }
    if hi - lo == 1 && src.count > opts.single_parent_rec {
        return flat_process_single_range(
            ctx,
            parent_kind,
            desc,
            lo,
            &src,
            route_files,
            succ_bytes,
            full_gid_w,
            children,
            leaf_total,
            spool,
            task_share,
        );
    }
    if src.count as usize <= opts.part_max_rec {
        return flat_process_loaded_range(
            ctx,
            parent_kind,
            desc,
            lo,
            hi,
            &src,
            succ_bytes,
            full_gid_w,
            children,
            leaf_total,
            spool,
        );
    }
    if hi - lo > 1 {
        let diff = lo ^ (hi - 1);
        let bit = 63 - diff.leading_zeros();
        let mask = (1u64 << bit).wrapping_sub(1);
        let mid = (lo & !mask) | (1u64 << bit);
        ensure!(
            mid > lo && mid < hi,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: bad dense-id split"
        );
        let sub_path = Arc::new(ctx.next_seg_path("fs"));
        let split_layout =
            RouteRecLayout::new(parent_kind, ctx.sigma, full_gid_w.saturating_mul(8))?;
        let mut w = FlatChunkWriter::new(&sub_path, 2, S3_FLAT_CHUNK_PAYLOAD)?;
        let lanes = flat_task_lanes(src.count, task_share, ctx.workers);
        let p_ranges = if lanes > 1 && src.count > opts.single_parent_rec {
            flat_single_pblock_ranges(src.count, lanes, opts.single_parent_rec)
        } else {
            0
        };
        let mut tracks = if p_ranges > 1 {
            vec![
                FlatPBlockTrack::new(p_ranges, usize::MAX),
                FlatPBlockTrack::new(p_ranges, usize::MAX),
            ]
        } else {
            vec![FlatPBlockTrack::disabled(), FlatPBlockTrack::disabled()]
        };
        let mut rd = FlatRouteReader::new(
            src.file.clone(),
            src.head,
            src.count,
            src.gid_base,
            src.layout,
            true,
        );
        let mut prev = [0u64; 2];
        let mut cnt = [0u64; 2];
        while let Some(rec) = rd.next()? {
            ensure!(
                rec.gid >= lo && rec.gid < hi,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent id {} outside range {}..{}",
                rec.gid,
                lo,
                hi
            );
            let s = if rec.gid < mid { 0usize } else { 1usize };
            let prev_before = prev[s];
            let delta = rec.p - prev_before;
            prev[s] = rec.p;
            cnt[s] += 1;
            let mut buf = [0u8; 32];
            let n = encode_route_rec(
                &mut buf,
                split_layout,
                rec.bucket() as u32,
                delta,
                rec.gid,
                rec.prev_sym,
            )?;
            tracks[s].push_record(&mut w, s, rec.p, ctx.n, prev_before, &buf[..n])?;
        }
        let mut pb_children: Vec<Vec<FlatRoutePBlock>> = Vec::with_capacity(2);
        if p_ranges > 1 {
            for s in 0..2 {
                pb_children.push(tracks[s].finish(&mut w, s)?);
            }
        } else {
            pb_children.push(Vec::new());
            pb_children.push(Vec::new());
        }
        let heads = w.finish()?;
        ensure!(
            cnt[0] > 0 && cnt[1] > 0,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty dense-id subpartition"
        );
        let sf = Arc::new(open_chunk_file(&sub_path)?);
        let mut pb_iter = pb_children.into_iter();
        let left_pblocks = pb_iter.next().unwrap();
        let right_pblocks = pb_iter.next().unwrap();
        let left = FlatRangeSrc {
            file: sf.clone(),
            head: heads[0],
            count: cnt[0],
            gid_base: 0,
            layout: split_layout,
            route_path: Some(sub_path.clone()),
            file_idx: usize::MAX,
            pblocks: left_pblocks,
        };
        flat_fused_range(
            ctx,
            parent_kind,
            succ_bytes,
            desc,
            lo,
            mid,
            left,
            opts,
            full_gid_w,
            children,
            leaf_total,
            spool,
            task_share,
            route_files,
        )?;
        let right = FlatRangeSrc {
            file: sf,
            head: heads[1],
            count: cnt[1],
            gid_base: 0,
            layout: split_layout,
            route_path: Some(sub_path.clone()),
            file_idx: usize::MAX,
            pblocks: right_pblocks,
        };
        flat_fused_range(
            ctx,
            parent_kind,
            succ_bytes,
            desc,
            mid,
            hi,
            right,
            opts,
            full_gid_w,
            children,
            leaf_total,
            spool,
            task_share,
            route_files,
        )?;
        let _ = fs::remove_file(sub_path.as_path());
        return Ok(());
    }
    flat_process_single_range(
        ctx,
        parent_kind,
        desc,
        lo,
        &src,
        route_files,
        succ_bytes,
        full_gid_w,
        children,
        leaf_total,
        spool,
        task_share,
    )
}

#[allow(clippy::too_many_arguments)]
fn flat_fused_block(
    ctx: &S3Ctx,
    parent_kind: &RunKind,
    succ_bytes: u8,
    route_files: &[Arc<File>],
    layer: &FlatActiveLayer,
    start_off: u64,
    start_prev_end: u64,
    start_gid: u64,
    end_gid: u64,
    parts: &[FlatPartInfo],
    kinds: &[RunKind],
    opts: FlatOpts,
    gid_w: usize,
    route_gid_bits: usize,
    task_share: u64,
) -> Result<FlatFusedBlockResult> {
    let mut desc = FlatDescReader::open_at(layer, start_off, start_prev_end, start_gid, end_gid)?;
    let mut children = FlatBlockChildState::new(kinds.to_vec());
    let mut spool = FlatLayerSpool::new(ctx, flat_spool_sym_bits(ctx.sigma))?;
    let mut leaf_total = 0u64;
    let layout = RouteRecLayout::new(parent_kind, ctx.sigma, route_gid_bits)?;
    for p in parts {
        let src = FlatRangeSrc {
            file: route_files.get(p.route_file).cloned().ok_or_else(|| {
                anyhow!(
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense partition route file index {} outside route files",
                    p.route_file
                )
            })?,
            head: p.head,
            count: p.count,
            gid_base: p.lo,
            layout,
            route_path: None,
            file_idx: p.route_file,
            pblocks: p.pblocks.clone(),
        };
        flat_fused_range(
            ctx,
            parent_kind,
            succ_bytes,
            &mut desc,
            p.lo,
            p.hi,
            src,
            opts,
            gid_w,
            &mut children,
            &mut leaf_total,
            &mut spool,
            task_share,
            route_files,
        )?;
    }
    desc.finish()?;
    let kind_exts = children.finish()?;
    let spool = spool.finish()?;
    Ok(FlatFusedBlockResult {
        kinds: kind_exts,
        spool,
        leaf_total,
    })
}

struct FlatEngineState<'a> {
    ctx: &'a S3Ctx,
    opts: FlatOpts,
    succ_bytes: u8,
    gid_w: usize,
    active: std::collections::HashMap<RunKind, FlatActiveLayer>,
    queue: VecDeque<RunKind>,
    spools: Vec<FlatSpoolInfo>,
    leaf_total: u64,
}

impl<'a> FlatEngineState<'a> {
    fn new(ctx: &'a S3Ctx, opts: FlatOpts) -> Result<Self> {
        let root = FlatActiveLayer::create_root(ctx.n, ctx)?;
        let root_kind = RunKind::Normal { depth: 0 };
        let mut active = std::collections::HashMap::new();
        active.insert(root_kind.clone(), root);
        let mut queue = VecDeque::new();
        queue.push_back(root_kind);
        Ok(Self {
            ctx,
            opts,
            succ_bytes: s3_succ_bytes(ctx.m),
            gid_w: flat_gid_width(ctx.n),
            active,
            queue,
            spools: Vec::new(),
            leaf_total: 0,
        })
    }
    fn ensure_active(&mut self, kind: &RunKind) -> Result<()> {
        if !self.active.contains_key(kind) {
            let st = FlatActiveLayer::empty(kind.clone());
            self.active.insert(kind.clone(), st);
            self.queue.push_back(kind.clone());
        }
        Ok(())
    }

    fn process_layer(&mut self, kind: &RunKind) -> Result<()> {
        let layer = self.active.remove(kind).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: missing queued active layer")
        })?;
        ensure!(
            layer.groups > 0 && layer.records > 0,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty active layer"
        );
        let groups = layer.groups;
        let (shift, parts_alloc) = flat_partition_geometry(groups, self.opts.part_bits);
        // Exact per-partition record counts come from one descriptor scan.  The
        // same balanced partition block ranges drive both the route sweep and
        // the single fused grouping/emission pass, so each worker block owns
        // its route file and outputs and no phase-A barrier exists between
        // grouping and emission.
        let desc_bounds = flat_scan_desc_partitions(&layer, parts_alloc, shift, groups)?;
        let mut desc_total = 0u64;
        let mut parts: Vec<FlatPartInfo> = Vec::new();
        for k in 0..parts_alloc {
            let lo = (k as u64) << shift;
            if lo >= groups {
                continue;
            }
            let hi = (lo + (1u64 << shift)).min(groups);
            let count = desc_bounds.counts[k];
            ensure!(
                count > 0,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty dense parent partition {k}"
            );
            ensure!(
                parts.len() == k,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: non-contiguous dense parent partition {k}"
            );
            desc_total = desc_total.checked_add(count).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense partition record count overflow")
            })?;
            parts.push(FlatPartInfo {
                lo,
                hi,
                head: 0,
                count,
                route_file: 0,
                pblocks: Vec::new(),
            });
        }
        ensure!(
            !parts.is_empty(),
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: active layer has no dense parent partition"
        );
        ensure!(
            desc_total == layer.records,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: descriptor partition record count {desc_total} != active record count {}",
            layer.records
        );
        let part_weights: Vec<u64> = parts
            .iter()
            .map(|p| {
                // A single dense parent group uses the streaming bucket
                // scatter/merge path rather than the loaded partition path;
                // weight it at 3/2 records for block balance (scheduling only).
                if p.hi - p.lo == 1 && p.count > self.opts.single_parent_rec {
                    p.count.saturating_add(p.count / 2)
                } else {
                    p.count
                }
            })
            .collect();
        let block_lanes = self.ctx.workers.max(1).min(S3_FLAT_MAX_BLOCKS);
        let block_ranges =
            flat_split_part_blocks_weighted(&parts, &part_weights, block_lanes);
        let mut sweep = self.route_sweep(
            kind,
            &layer,
            shift,
            parts_alloc,
            &desc_bounds.counts,
            &block_ranges,
        )?;
        ensure!(
            sweep.heads.len() == parts_alloc
                && sweep.pblocks.len() == parts_alloc
                && sweep.part_file.len() == parts_alloc
                && sweep.counts.len() == parts_alloc,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route p-block table width mismatch"
        );
        // The active payload extents are fully consumed by the p-sweep and
        // retired before partition processing; the descriptor extents are read
        // sequentially by the parallel worker blocks in dense-gid order.
        for p in &layer.pay_exts {
            let _ = fs::remove_file(p);
        }
        let route_paths = std::mem::take(&mut sweep.files);
        let route_files: Vec<Arc<File>> = route_paths
            .iter()
            .map(|p| open_chunk_file(p).map(Arc::new))
            .collect::<Result<Vec<_>>>()?;
        let route_gid_bits = shift as usize;
        for (k, part) in parts.iter_mut().enumerate() {
            let head = sweep.heads[k];
            ensure!(
                head != 0 && sweep.counts[k] == part.count,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty dense parent partition {k}"
            );
            part.head = head;
            part.route_file = sweep.part_file[k];
            ensure!(
                part.route_file < route_files.len(),
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense parent partition route file index outside route files"
            );
            part.pblocks = std::mem::take(&mut sweep.pblocks[k]);
        }
        let task_share = layer
            .records
            .div_ceil(self.ctx.workers.max(1) as u64)
            .max(1);
        let kinds = flat_child_kind_candidates(kind, self.ctx.sigma, self.succ_bytes)?;
        let results: Vec<FlatFusedBlockResult> =
            std::thread::scope(|sc| -> Result<Vec<FlatFusedBlockResult>> {
                let mut handles = Vec::with_capacity(block_ranges.len());
                for &(k0, k1) in &block_ranges {
                    let part_slice = &parts[k0..k1];
                    let start_off = desc_bounds.offs[k0];
                    let start_prev_end = desc_bounds.prev_ends[k0];
                    let start_gid = parts[k0].lo;
                    let end_gid = parts[k1 - 1].hi;
                    let route_ref = &route_files;
                    let layer_ref = &layer;
                    let kinds_ref = &kinds;
                    let ctx = self.ctx;
                    let parent_kind = kind;
                    let succ_bytes = self.succ_bytes;
                    let opts = self.opts;
                    let gid_w = self.gid_w;
                    handles.push(sc.spawn(move || {
                        flat_fused_block(
                            ctx,
                            parent_kind,
                            succ_bytes,
                            route_ref,
                            layer_ref,
                            start_off,
                            start_prev_end,
                            start_gid,
                            end_gid,
                            part_slice,
                            kinds_ref,
                            opts,
                            gid_w,
                            route_gid_bits,
                            task_share,
                        )
                    }));
                }
                let mut out = Vec::with_capacity(handles.len());
                for h in handles {
                    out.push(h.join().map_err(|_| {
                        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat partition worker panicked")
                    })??);
                }
                Ok(out)
            })?;
        ensure!(
            results.len() == block_ranges.len(),
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: fused phase block result count {} != {}",
            results.len(),
            block_ranges.len()
        );
        let mut per_kind_exts: Vec<Vec<FlatChildExtResult>> =
            (0..kinds.len()).map(|_| Vec::new()).collect();
        let mut running_gid = vec![0u64; kinds.len()];
        let mut running_prev = vec![0u64; kinds.len()];
        let mut layer_leaf_total = 0u64;
        for res in results {
            if let Some(info) = res.spool {
                self.spools.push(info);
            }
            layer_leaf_total = layer_leaf_total
                .checked_add(res.leaf_total)
                .ok_or_else(|| anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf count overflow"))?;
            ensure!(
                res.kinds.len() == kinds.len(),
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: fused phase block kind width {} != {}",
                res.kinds.len(),
                kinds.len()
            );
            for (ki, kres) in res.kinds.into_iter().enumerate() {
                ensure!(
                    kres.kind == kinds[ki],
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: fused phase child kind order mismatch"
                );
                if let Some(mut main) = kres.main {
                    let first_base = main.first_base.ok_or_else(|| {
                        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: block-local child extent missing first base for {:?}", kinds[ki])
                    })?;
                    let prev = running_prev[ki];
                    ensure!(
                        first_base >= prev,
                        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: child block first base {first_base} overlaps previous active end {prev} for {:?}",
                        kinds[ki]
                    );
                    ensure!(
                        main.desc_path.is_some() && main.groups > 0,
                        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: block-local child extent missing descriptor or groups for {:?}",
                        kinds[ki]
                    );
                    ensure!(
                        main.last_end > first_base,
                        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: block-local child extent end regression for {:?}",
                        kinds[ki]
                    );
                    let base = running_gid[ki];
                    let block_groups = main.groups;
                    for sh in &main.shards {
                        ensure!(
                            sh.gid_lo < sh.gid_hi && sh.gid_hi <= block_groups,
                            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: block-local child shard gid range {}..{} outside {} groups",
                            sh.gid_lo,
                            sh.gid_hi,
                            block_groups
                        );
                    }
                    for ex in &kres.extras {
                        ensure!(
                            ex.desc_path.is_none() && ex.groups == 0 && ex.records == 0,
                            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: supplementary child extent carries descriptor metadata"
                        );
                        for sh in &ex.shards {
                            ensure!(
                                sh.gid_lo < sh.gid_hi && sh.gid_hi <= block_groups,
                                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: supplementary child shard gid range {}..{} outside {} groups",
                                sh.gid_lo,
                                sh.gid_hi,
                                block_groups
                            );
                        }
                    }
                    main.gid_base = base;
                    main.gid_start = base;
                    main.desc_prev_start = prev;
                    running_gid[ki] = base.checked_add(block_groups).ok_or_else(|| {
                        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense group count overflow")
                    })?;
                    running_prev[ki] = main.last_end;
                    per_kind_exts[ki].push(main);
                    for mut ex in kres.extras {
                        ex.gid_base = base;
                        ex.gid_start = 0;
                        ex.desc_prev_start = 0;
                        per_kind_exts[ki].push(ex);
                    }
                } else {
                    ensure!(
                        kres.extras.is_empty(),
                        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: supplementary child extent without main extent"
                    );
                }
            }
        }
        self.leaf_total = self
            .leaf_total
            .checked_add(layer_leaf_total)
            .ok_or_else(|| anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf count overflow"))?;
        let mut active_records_total = 0u64;
        for ki in 0..kinds.len() {
            if running_gid[ki] > 0 {
                self.ensure_active(&kinds[ki])?;
            }
            let exts = std::mem::take(&mut per_kind_exts[ki]);
            let mut total_groups = 0u64;
            let mut total_records = 0u64;
            let mut shard_records = 0u64;
            if !exts.is_empty() {
                let st = self.active.get_mut(&kinds[ki]).ok_or_else(|| {
                    anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: missing active child state")
                })?;
                for ext in exts {
                    let ext_idx = st.pay_exts.len() as u32;
                    st.pay_exts.push(ext.pay_path);
                    if let Some(desc_path) = ext.desc_path {
                        ensure!(
                            ext.groups > 0,
                            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty active child descriptor extent"
                        );
                        st.desc_exts.push(desc_path);
                        st.desc_ranges.push(FlatDescExtRange {
                            gid_start: ext.gid_start,
                            groups: ext.groups,
                            prev_end: ext.desc_prev_start,
                            first_base: ext.first_base,
                        });
                    } else {
                        ensure!(
                            ext.groups == 0 && ext.records == 0 && ext.first_base.is_none(),
                            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: supplementary child extent carries descriptor metadata"
                        );
                    }
                    for sh in ext.shards {
                        let glo = sh.gid_lo.checked_add(ext.gid_base).ok_or_else(|| {
                            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active shard dense id overflow")
                        })?;
                        let ghi = sh.gid_hi.checked_add(ext.gid_base).ok_or_else(|| {
                            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active shard dense id overflow")
                        })?;
                        ensure!(
                            glo < ghi,
                            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty active shard dense id range"
                        );
                        st.shards.push(FlatShard::File {
                            ext: ext_idx,
                            off: sh.off,
                            len: sh.len,
                            count: sh.count,
                            gid_lo: glo,
                            gid_hi: ghi,
                            gid_base: ext.gid_base,
                        });
                        shard_records = shard_records.checked_add(sh.count).ok_or_else(|| {
                            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active shard record count overflow")
                        })?;
                    }
                    total_groups = total_groups.checked_add(ext.groups).ok_or_else(|| {
                        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense group count overflow")
                    })?;
                    total_records = total_records.checked_add(ext.records).ok_or_else(|| {
                        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active record count overflow")
                    })?;
                    st.groups = st.groups.checked_add(ext.groups).ok_or_else(|| {
                        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense group count overflow")
                    })?;
                    st.records = st.records.checked_add(ext.records).ok_or_else(|| {
                        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active record count overflow")
                    })?;
                }
                ensure!(
                    total_groups == running_gid[ki],
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: active child group count {total_groups} != stitched {} for {:?}",
                    running_gid[ki],
                    kinds[ki]
                );
                ensure!(
                    shard_records == total_records,
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: active shard record count {shard_records} != active records {total_records} for {:?}",
                    kinds[ki]
                );
                active_records_total = active_records_total.checked_add(total_records).ok_or_else(|| {
                    anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: active record count overflow")
                })?;
            } else {
                ensure!(
                    running_gid[ki] == 0,
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: stitched child groups {} without extents for {:?}",
                    running_gid[ki],
                    kinds[ki]
                );
            }
        }
        ensure!(
            active_records_total.checked_add(layer_leaf_total) == Some(layer.records),
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: active records {active_records_total} + leaves {layer_leaf_total} != active layer records {}",
            layer.records
        );
        for p in &layer.desc_exts {
            let _ = fs::remove_file(p);
        }
        for p in &route_paths {
            let _ = fs::remove_file(p.as_path());
        }
        Ok(())
    }

    #[allow(clippy::too_many_arguments)]
    fn route_sweep(
        &self,
        kind: &RunKind,
        layer: &FlatActiveLayer,
        shift: u32,
        parts: usize,
        expected_counts: &[u64],
        block_ranges: &[(usize, usize)],
    ) -> Result<FlatRouteSweep> {
        let ctx = self.ctx;
        let groups = layer.groups;
        let nbuckets = layer_nbuckets(kind, ctx.sigma)?;
        let layout = RouteRecLayout::new(kind, ctx.sigma, shift as usize)?;
        ensure!(
            expected_counts.len() == parts,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: expected partition count width {} != {parts}",
            expected_counts.len()
        );
        let mut heads_global = vec![0u64; parts];
        let mut pblocks_global: Vec<Vec<FlatRoutePBlock>> = vec![Vec::new(); parts];
        let has_file_shards = layer.shards.iter().any(|s| matches!(s, FlatShard::File { .. }));
        let pay_files: Vec<Arc<File>> = if has_file_shards {
            let mut fs = Vec::with_capacity(layer.pay_exts.len());
            for p in &layer.pay_exts {
                fs.push(Arc::new(
                    OpenOptions::new()
                        .read(true)
                        .write(true)
                        .open(p)
                        .with_context(|| format!("open active shards {}", p.display()))?,
                ));
            }
            fs
        } else {
            Vec::new()
        };
        let mut implicit_n: Option<u64> = None;
        for shard in &layer.shards {
            if let FlatShard::Implicit { n } = shard {
                ensure!(
                    layer.shards.len() == 1 && groups == 1,
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: implicit root shard must be the single root group"
                );
                implicit_n = Some(*n);
            }
        }
        ensure!(
            implicit_n.is_none() || !has_file_shards,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: mixed implicit and file active shards"
        );
        if let Some(n) = implicit_n {
            ensure!(
                parts >= 1 && shift == 0,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: implicit root partition geometry"
            );
            // A root below the single-parent grain follows the loaded-task
            // path, which reads the root partition stream from one file; only
            // the streaming single-parent path addresses per-lane p-block
            // files independently.
            let lanes = if n <= self.opts.single_parent_rec {
                1
            } else {
                ctx.workers.max(1).min(n.max(1) as usize)
            };
            let chunk = n.div_ceil(lanes as u64).max(1);
            let mut ranges: Vec<(u64, u64)> = Vec::new();
            let mut lo = 0u64;
            while lo < n {
                let hi = lo.saturating_add(chunk).min(n);
                ranges.push((lo, hi));
                lo = hi;
            }
            ensure!(
                !ranges.is_empty(),
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: implicit root shard count mismatch"
            );
            let chunk_results: Vec<(u64, u64, u64, PathBuf)> =
                std::thread::scope(|sc| -> Result<Vec<(u64, u64, u64, PathBuf)>> {
                    let mut handles = Vec::with_capacity(ranges.len());
                    for &(lo, hi) in &ranges {
                        let succ_bytes = self.succ_bytes;
                        handles.push(sc.spawn(move || -> Result<(u64, u64, u64, PathBuf)> {
                            // Each implicit root lane writes its own route
                            // file, so p-block scatter/count lanes read and
                            // punch disjoint files rather than one shared
                            // inode.
                            let path = ctx.next_seg_path("fr");
                            let mut writer =
                                FlatChunkWriter::new(&path, 1, S3_FLAT_CHUNK_PAYLOAD)?;
                            let mut occ_cur = ctx.occ.cursor();
                            let mut qcur = QCursor::new(&ctx.q);
                            let mut occ_init = false;
                            let mut prev_p = lo.saturating_sub(1);
                            let mut seen = 0u64;
                            for p in lo..hi {
                                ensure!(
                                    p < ctx.n,
                                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: expansion is not a permutation"
                                );
                                let occ = if occ_init {
                                    ctx.occ.advance(&mut occ_cur, p)
                                } else {
                                    occ_init = true;
                                    occ_cur.occ = ctx.occ.occ_of(p);
                                    ctx.occ.advance(&mut occ_cur, p)
                                };
                                let bucket = flat_route_bucket(
                                    ctx,
                                    kind,
                                    succ_bytes,
                                    nbuckets,
                                    occ,
                                    p,
                                    &mut qcur,
                                )?;
                                let prev_sym = qcur.prev_of(p, ctx.n)?;
                                ensure!(
                                    (prev_sym as usize) < ctx.sigma as usize,
                                    "TOKEN_INDEX_C_TABLE_MISMATCH: BWT symbol outside alphabet"
                                );
                                let delta = p - prev_p;
                                prev_p = p;
                                let mut buf = [0u8; 32];
                                let nb = encode_route_rec(
                                    &mut buf,
                                    layout,
                                    bucket as u32,
                                    delta,
                                    0,
                                    prev_sym,
                                )?;
                                writer.push(0, &buf[..nb])?;
                                seen += 1;
                            }
                            let (heads, tails) = writer.finish_with_tails()?;
                            ensure!(
                                seen > 0 && heads[0] != 0,
                                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty implicit root route chunk"
                            );
                            Ok((seen, heads[0], tails[0], path))
                        }));
                    }
                    let mut out = Vec::with_capacity(handles.len());
                    for h in handles {
                        out.push(h.join().map_err(|_| {
                            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat route sweep worker panicked")
                        })??);
                    }
                    Ok(out)
                })?;
            let mut files: Vec<Arc<PathBuf>> = Vec::with_capacity(chunk_results.len());
            let mut root_pblocks = Vec::with_capacity(chunk_results.len());
            let mut seen = 0u64;
            for (idx, (&(lo, _hi), (s, h, t, path))) in
                ranges.iter().zip(chunk_results.into_iter()).enumerate()
            {
                seen = seen.checked_add(s).ok_or_else(|| {
                    anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: route record count overflow")
                })?;
                files.push(Arc::new(path));
                root_pblocks.push(FlatRoutePBlock {
                    head: h,
                    tail: t,
                    count: s,
                    prev_p_base: lo.saturating_sub(1),
                    file: idx,
                });
            }
            heads_global[0] = root_pblocks[0].head;
            pblocks_global[0] = root_pblocks;
            ensure!(
                seen == expected_counts[0],
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: implicit root partition count mismatch"
            );
            ensure!(
                seen == layer.records,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route record count {seen} != active record count {}",
                layer.records
            );
            ensure!(
                seen == n,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: implicit root shard count mismatch"
            );
            let part_file = vec![0usize; parts];
            let mut counts = vec![0u64; parts];
            counts[0] = seen;
            return Ok(FlatRouteSweep {
                heads: heads_global,
                pblocks: pblocks_global,
                files,
                part_file,
                counts,
            });
        }

        // File-shard route sweep is partitioned into the same contiguous
        // dense-id partition blocks used by the fused phase pass (computed from
        // exact descriptor counts).  Each block merges only the shards
        // intersecting its dense-gid interval and writes its own route file, so
        // fused phase workers read and punch disjoint inodes.
        let mut spans: Vec<FlatRouteShardSpan> = Vec::with_capacity(layer.shards.len());
        for shard in &layer.shards {
            match shard {
                FlatShard::Implicit { .. } => {
                    bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: mixed implicit and file active shards")
                }
                FlatShard::File {
                    ext,
                    off,
                    len,
                    count,
                    gid_lo,
                    gid_hi,
                    gid_base,
                } => {
                    ensure!(
                        *count > 0,
                        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty active shard"
                    );
                    ensure!(
                        *gid_lo < *gid_hi && *gid_hi <= groups,
                        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: active shard dense id range {gid_lo}..{gid_hi} outside group count {groups}"
                    );
                    ensure!(
                        (*ext as usize) < pay_files.len(),
                        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: active shard extent {ext} outside {}",
                        pay_files.len()
                    );
                    spans.push(FlatRouteShardSpan {
                        ext: *ext,
                        off: *off,
                        len: *len,
                        count: *count,
                        gid_lo: *gid_lo,
                        gid_hi: *gid_hi,
                        gid_base: *gid_base,
                        punch: true,
                    });
                }
            }
        }
        let valid_parts = if groups == 0 {
            0
        } else {
            (((groups - 1) >> shift) as usize) + 1
        };
        ensure!(
            valid_parts <= parts,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense partition count {valid_parts} outside {parts}"
        );
        let mut cursor = 0usize;
        for &(k0, k1) in block_ranges {
            ensure!(
                k0 == cursor && k1 > k0 && k1 <= valid_parts,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route block range {k0}..{k1} does not partition {valid_parts}"
            );
            cursor = k1;
        }
        ensure!(
            cursor == valid_parts,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route block ranges do not cover {valid_parts} partitions"
        );
        let mut pblock_ranges_by_part = vec![0usize; valid_parts];
        for (k, &count) in expected_counts[..valid_parts].iter().enumerate() {
            let klo = (k as u64) << shift;
            let khi = (((k as u64) + 1) << shift).min(groups);
            if khi == klo + 1 && count > self.opts.single_parent_rec {
                let ranges = flat_single_pblock_ranges(
                    count,
                    ctx.workers.max(1),
                    self.opts.single_parent_rec,
                );
                if ranges > 1 {
                    pblock_ranges_by_part[k] = ranges;
                }
            }
        }
        let mut span_overlaps = vec![0usize; spans.len()];
        for (si, sp) in spans.iter().enumerate() {
            for &(b0, b1) in block_ranges {
                let blo = (b0 as u64) << shift;
                let bhi = ((b1 as u64) << shift).min(groups);
                if sp.gid_lo < bhi && sp.gid_hi > blo {
                    span_overlaps[si] += 1;
                }
            }
        }
        let mut block_spans: Vec<Vec<FlatRouteShardSpan>> = Vec::with_capacity(block_ranges.len());
        for &(k0, k1) in block_ranges {
            let blo = (k0 as u64) << shift;
            let bhi = ((k1 as u64) << shift).min(groups);
            let mut bs = Vec::new();
            for (si, sp) in spans.iter().enumerate() {
                if sp.gid_lo < bhi && sp.gid_hi > blo {
                    let mut owned = sp.clone();
                    owned.punch = span_overlaps[si] <= 1;
                    bs.push(owned);
                }
            }
            block_spans.push(bs);
        }
        let block_paths: Vec<PathBuf> = (0..block_ranges.len())
            .map(|_| ctx.next_seg_path("fr"))
            .collect();
        let results: Vec<FlatRouteBlockResult> =
            std::thread::scope(|sc| -> Result<Vec<FlatRouteBlockResult>> {
                let mut handles = Vec::with_capacity(block_ranges.len());
                let mut block_spans_iter = block_spans.into_iter();
                for (bi, &(k0, k1)) in block_ranges.iter().enumerate() {
                    let bspans = block_spans_iter.next().unwrap();
                    let route_ref = &block_paths[bi];
                    let pay_ref = &pay_files;
                    let succ_bytes = self.succ_bytes;
                    let gid_w = self.gid_w;
                    let pblock_ranges_ref = &pblock_ranges_by_part;
                    handles.push(sc.spawn(move || {
                        flat_route_block(
                            ctx,
                            kind,
                            succ_bytes,
                            nbuckets,
                            route_ref,
                            bi,
                            pay_ref,
                            &bspans,
                            k0,
                            k1,
                            groups,
                            shift,
                            parts,
                            gid_w,
                            pblock_ranges_ref,
                        )
                    }));
                }
                let mut out = Vec::with_capacity(handles.len());
                for h in handles {
                    out.push(h.join().map_err(|_| {
                        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat route sweep worker panicked")
                    })??);
                }
                Ok(out)
            })?;
        let files: Vec<Arc<PathBuf>> = block_paths.into_iter().map(Arc::new).collect();
        let mut part_file = vec![0usize; parts];
        let mut part_counts = vec![0u64; parts];
        let mut seen_total = 0u64;
        for (bi, res) in results.into_iter().enumerate() {
            let &(k0, k1) = &block_ranges[bi];
            ensure!(
                res.k0 == k0
                    && res.heads.len() == k1 - k0
                    && res.counts.len() == k1 - k0
                    && res.pblocks.len() == k1 - k0,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat route block shape mismatch"
            );
            for (off, (&head, &count)) in res
                .heads
                .iter()
                .zip(res.counts.iter())
                .enumerate()
            {
                let k = k0 + off;
                ensure!(
                    k < parts,
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense partition index {k} outside {parts}"
                );
                ensure!(
                    count == expected_counts[k],
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense partition record count mismatch at {k}"
                );
                heads_global[k] = head;
                part_counts[k] = count;
                part_file[k] = bi;
            }
            for (off, pbs) in res.pblocks.into_iter().enumerate() {
                let k = k0 + off;
                if k < parts {
                    pblocks_global[k] = pbs;
                }
            }
            seen_total = seen_total.checked_add(res.seen).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: route record count overflow")
            })?;
        }
        for k in 0..parts {
            ensure!(
                part_counts[k] == expected_counts[k],
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: dense partition expected count mismatch at {k}"
            );
        }
        ensure!(
            seen_total == layer.records,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route record count {seen_total} != active record count {}",
            layer.records
        );
        let total_parts: u64 = part_counts.iter().sum();
        ensure!(
            total_parts == seen_total,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: partition record count mismatch"
        );
        Ok(FlatRouteSweep {
            heads: heads_global,
            pblocks: pblocks_global,
            files,
            part_file,
            counts: part_counts,
        })
    }
}

/// Byte-source seam shared by the sequential reference merge reader and the
/// parallel block merge's shared-file reader so descriptor varint parsing is
/// one implementation with identical refusals.
trait SpoolStreamReader {
    fn spool_byte_opt(&mut self) -> Result<Option<u8>>;
    fn spool_finish_varint(&mut self, first: u8) -> Result<u64>;
    fn spool_read_exact(&mut self, out: &mut [u8]) -> Result<()>;
    fn spool_varint(&mut self) -> Result<u64> {
        let first = self.spool_byte_opt()?.ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated flat spool stream")
        })?;
        self.spool_finish_varint(first)
    }
    fn spool_varint_gor(&mut self) -> Result<u64> {
        let first = self.spool_byte_opt()?.ok_or_else(|| {
            anyhow!("ORDERED_RECORD_RANK_INVALID: truncated ordered leaf spool stream")
        })?;
        self.finish_varint_gor(first)
    }
    fn finish_varint_gor(&mut self, first: u8) -> Result<u64> {
        let mut v = u64::from(first & 0x7f);
        let mut shift = 7u32;
        if first & 0x80 != 0 {
            loop {
                let b = self.spool_byte_opt()?.ok_or_else(|| {
                    anyhow!("ORDERED_RECORD_RANK_INVALID: truncated ordered leaf spool stream")
                })?;
                v |= u64::from(b & 0x7f) << shift;
                if b & 0x80 == 0 {
                    break;
                }
                shift += 7;
                ensure!(
                    shift < 64,
                    "ORDERED_RECORD_RANK_INVALID: varint overflow in ordered leaf spool"
                );
            }
        }
        Ok(v)
    }
}

impl SpoolStreamReader for BufFileReader {
    fn spool_byte_opt(&mut self) -> Result<Option<u8>> {
        self.read_byte_opt()
    }
    fn spool_finish_varint(&mut self, first: u8) -> Result<u64> {
        self.finish_varint(first)
    }
    fn spool_read_exact(&mut self, out: &mut [u8]) -> Result<()> {
        self.read_exact_into(out)
    }
}

/// Read one leaf-spool descriptor `(gap varint, len varint)`; `None` is clean
/// EOF before the first byte.
fn read_spool_desc_entry<R: SpoolStreamReader>(
    rd: &mut R,
    prev_end: &mut u64,
) -> Result<Option<(u64, u64)>> {
    let first = match rd.spool_byte_opt()? {
        Some(b) => b,
        None => return Ok(None),
    };
    let gap = rd.spool_finish_varint(first)?;
    let len = rd.spool_varint()?;
    ensure!(
        len > 0,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty leaf spool run"
    );
    let base = prev_end.checked_add(gap).ok_or_else(|| {
        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool base overflow")
    })?;
    let end = base.checked_add(len).ok_or_else(|| {
        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool extent overflow")
    })?;
    *prev_end = end;
    Ok(Some((base, len)))
}

/// Extended leaf-spool descriptor (optional-column projection): `(gap, len,
/// first_p packed in `p_w` bytes, first_known varint, first_exact byte)`.
#[derive(Clone, Copy, Debug, Default)]
struct FlatSpoolDescEntry {
    base: u64,
    len: u64,
    first_p: u64,
    first_known: u64,
    first_exact: bool,
}

/// Read one optional-column leaf-spool descriptor.  Rank-stream structural
/// failures use the GOR refusal name (`ORDERED_RECORD_RANK_INVALID`).
fn read_spool_desc_entry_gor<R: SpoolStreamReader>(
    rd: &mut R,
    prev_end: &mut u64,
    p_w: usize,
    extended: bool,
) -> Result<Option<FlatSpoolDescEntry>> {
    let first = match rd.spool_byte_opt()? {
        Some(b) => b,
        None => return Ok(None),
    };
    let gap = rd.finish_varint_gor(first)?;
    let len = rd.spool_varint_gor()?;
    ensure!(
        len > 0,
        "ORDERED_RECORD_RANK_INVALID: empty ordered leaf spool run"
    );
    let base = prev_end.checked_add(gap).ok_or_else(|| {
        anyhow!("ORDERED_RECORD_RANK_INVALID: ordered leaf spool base overflow")
    })?;
    let end = base.checked_add(len).ok_or_else(|| {
        anyhow!("ORDERED_RECORD_RANK_INVALID: ordered leaf spool extent overflow")
    })?;
    let (first_p, first_known, first_exact) = if extended {
        ensure!(
            (1..=8).contains(&p_w),
            "ORDERED_RECORD_POSITION_INVALID: ordered descriptor position width {p_w}"
        );
        let mut buf = [0u8; 8];
        rd.spool_read_exact(&mut buf[..p_w])?;
        let first_p = read_packed_at(&buf, 0, p_w);
        let first_known = rd.spool_varint_gor()?;
        let flag = rd.spool_byte_opt()?.ok_or_else(|| {
            anyhow!("ORDERED_RECORD_POSITION_INVALID: truncated ordered descriptor exact flag")
        })?;
        ensure!(
            flag <= 1,
            "ORDERED_RECORD_POSITION_INVALID: ordered descriptor exact flag {flag}"
        );
        (first_p, first_known, flag == 1)
    } else {
        (0, 0, false)
    };
    *prev_end = end;
    Ok(Some(FlatSpoolDescEntry {
        base,
        len,
        first_p,
        first_known,
        first_exact,
    }))
}

/// Positional buffered reader over a shared `Arc<File>` (`pread`), so every
/// parallel rank block can read its slice of a spool via one process-wide file
/// descriptor without per-block descriptors or shared seek state.
struct SharedBufReader {
    f: Arc<File>,
    next_off: u64,
    buf: Vec<u8>,
    bpos: usize,
    blen: usize,
    eof: bool,
}

impl SharedBufReader {
    fn new(f: Arc<File>, start: u64, cap: usize) -> Self {
        Self {
            f,
            next_off: start,
            buf: vec![0u8; cap.max(1)],
            bpos: 0,
            blen: 0,
            eof: false,
        }
    }
    fn refill(&mut self) -> Result<bool> {
        if self.eof {
            return Ok(false);
        }
        let n = self.f.read_at(&mut self.buf, self.next_off)?;
        if n == 0 {
            self.eof = true;
            self.bpos = 0;
            self.blen = 0;
            return Ok(false);
        }
        self.next_off = self
            .next_off
            .checked_add(n as u64)
            .ok_or_else(|| anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool extent overflow"))?;
        self.bpos = 0;
        self.blen = n;
        Ok(true)
    }
    #[inline]
    fn read_byte_opt(&mut self) -> Result<Option<u8>> {
        if self.bpos >= self.blen && !self.refill()? {
            return Ok(None);
        }
        let b = self.buf[self.bpos];
        self.bpos += 1;
        Ok(Some(b))
    }
    fn finish_varint(&mut self, first: u8) -> Result<u64> {
        let mut v = u64::from(first & 0x7f);
        let mut shift = 7u32;
        if first & 0x80 != 0 {
            loop {
                let b = self.read_byte_opt()?.ok_or_else(|| {
                    anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated flat spool stream")
                })?;
                v |= u64::from(b & 0x7f) << shift;
                if b & 0x80 == 0 {
                    break;
                }
                shift += 7;
                ensure!(
                    shift < 64,
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: varint overflow in flat spool"
                );
            }
        }
        Ok(v)
    }
    fn read_exact_into(&mut self, out: &mut [u8]) -> Result<()> {
        let mut i = 0usize;
        while i < out.len() {
            if self.bpos >= self.blen && !self.refill()? {
                bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated flat spool stream");
            }
            let take = (self.blen - self.bpos).min(out.len() - i);
            out[i..i + take].copy_from_slice(&self.buf[self.bpos..self.bpos + take]);
            self.bpos += take;
            i += take;
        }
        Ok(())
    }
    fn advance(&mut self, n: u64) -> Result<()> {
        if n == 0 {
            return Ok(());
        }
        let buffered = (self.blen - self.bpos) as u64;
        if n <= buffered {
            self.bpos += n as usize;
            return Ok(());
        }
        let rem = n - buffered;
        self.bpos = 0;
        self.blen = 0;
        self.eof = false;
        self.next_off = self
            .next_off
            .checked_add(rem)
            .ok_or_else(|| anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool extent overflow"))?;
        Ok(())
    }
}

impl SpoolStreamReader for SharedBufReader {
    fn spool_byte_opt(&mut self) -> Result<Option<u8>> {
        self.read_byte_opt()
    }
    fn spool_finish_varint(&mut self, first: u8) -> Result<u64> {
        self.finish_varint(first)
    }
    fn spool_read_exact(&mut self, out: &mut [u8]) -> Result<()> {
        self.read_exact_into(out)
    }
}

/// Byte-source seam for the bit-packed leaf spool symbol stream.  Symbols are
/// packed continuously LSB-first at `sym_bits` bits each; a reader may start
/// at any bit offset (parallel rank-block starts are run-base bit offsets).
trait SpoolBitSource {
    fn next_spool_bit_byte(&mut self) -> Result<Option<u8>>;
    fn skip_spool_bytes(&mut self, n: u64) -> Result<()>;
}

impl SpoolBitSource for BufFileReader {
    fn next_spool_bit_byte(&mut self) -> Result<Option<u8>> {
        self.read_byte_opt()
    }
    fn skip_spool_bytes(&mut self, n: u64) -> Result<()> {
        let mut left = n;
        let mut scratch = [0u8; 8192];
        while left > 0 {
            let take = left.min(scratch.len() as u64) as usize;
            self.read_exact_into(&mut scratch[..take])?;
            left -= take as u64;
        }
        Ok(())
    }
}

impl SpoolBitSource for SharedBufReader {
    fn next_spool_bit_byte(&mut self) -> Result<Option<u8>> {
        self.read_byte_opt()
    }
    fn skip_spool_bytes(&mut self, n: u64) -> Result<()> {
        self.advance(n)
    }
}

struct SpoolBitReader<R> {
    inner: R,
    acc: u64,
    nbits: u32,
}

impl<R: SpoolBitSource> SpoolBitReader<R> {
    fn new(inner: R) -> Self {
        Self { inner, acc: 0, nbits: 0 }
    }
    fn with_bit_offset(inner: R, bit_off: u64) -> Result<Self> {
        let mut rd = Self::new(inner);
        rd.discard_bits(bit_off)?;
        Ok(rd)
    }
    fn fill(&mut self, need: u32) -> Result<()> {
        ensure!(
            need <= 56,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool bit read width {need} exceeds 56"
        );
        while self.nbits < need {
            let b = self.inner.next_spool_bit_byte()?.ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated flat spool stream")
            })?;
            self.acc |= u64::from(b) << self.nbits;
            self.nbits += 8;
        }
        Ok(())
    }
    fn read_bits(&mut self, bits: u32) -> Result<u64> {
        if bits == 0 {
            return Ok(0);
        }
        ensure!(
            bits <= 56,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool symbol width {bits} exceeds 56 bits"
        );
        self.fill(bits)?;
        let mask = (1u64 << bits) - 1;
        let v = self.acc & mask;
        self.acc >>= bits;
        self.nbits -= bits;
        Ok(v)
    }
    fn read_symbol(&mut self, bits: u32) -> Result<u32> {
        let v = self.read_bits(bits)?;
        u32::try_from(v).map_err(|_| {
            anyhow!("TOKEN_INDEX_C_TABLE_MISMATCH: BWT symbol outside alphabet")
        })
    }
    fn discard_bits(&mut self, mut bits: u64) -> Result<()> {
        let buffered = u64::from(self.nbits).min(bits);
        self.acc >>= buffered;
        self.nbits -= buffered as u32;
        bits -= buffered;
        if bits == 0 {
            return Ok(());
        }
        let whole = bits / 8;
        if whole > 0 {
            self.inner.skip_spool_bytes(whole)?;
        }
        let rem = (bits % 8) as u32;
        if rem > 0 {
            let b = self.inner.next_spool_bit_byte()?.ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated flat spool stream")
            })?;
            self.acc = u64::from(b) >> rem;
            self.nbits = 8 - rem;
        }
        Ok(())
    }
    /// Verify that a fully consumed continuous symbol stream has no trailing
    /// bytes and only zero-valued partial-byte padding bits.
    fn finish_zero_padded(&mut self) -> Result<()> {
        ensure!(
            self.nbits < 8 && self.acc == 0,
            "ORDERED_RECORD_RANK_INVALID: non-zero trailing leaf spool symbol bits"
        );
        ensure!(
            self.inner.next_spool_bit_byte()?.is_none(),
            "ORDERED_RECORD_RANK_INVALID: trailing ordered symbol column bytes"
        );
        Ok(())
    }
}

struct FlatSpoolSerialMergeState {
    desc: BufFileReader,
    sym: SpoolBitReader<BufFileReader>,
    samp: BufFileReader,
    sym_bits: usize,
    prev_end: u64,
    cur: Option<(u64, u64)>,
}

struct FlatSpoolBlockMergeState {
    desc: SharedBufReader,
    sym: SpoolBitReader<SharedBufReader>,
    samp: SharedBufReader,
    sym_bits: usize,
    prev_end: u64,
    cur: Option<(u64, u64)>,
}

/// Exact number of SA samples in a run interval `[base, end)`.
#[inline]
fn flat_spool_sample_count(base: u64, end: u64) -> u64 {
    end.div_ceil(SA_STRIDE) - base.div_ceil(SA_STRIDE)
}

/// Per-block start of one spool's descriptor/symbol/sample streams for the
/// parallel rank-block merge.  `desc_off` points at the first run whose
/// interval intersects the block; `prev_end`, `sym_off` and `samp_off` are the
/// exact decoder payload offsets before that run.
#[derive(Clone, Copy)]
struct FlatSpoolMergeStart {
    spool: usize,
    desc_off: u64,
    prev_end: u64,
    sym_bit_off: u64,
    samp_off: u64,
}

struct FlatSpoolMergeScanChunk {
    block_starts: Vec<Vec<FlatSpoolMergeStart>>,
    overflow_end: Option<u64>,
    oob: Option<(u64, u64)>,
}

/// One sequential descriptor scan per spool produces the exact start offset
/// for every rank block it intersects; the whole spool is still descriptor-
/// validated (base/len monotonic, overflow checks) exactly once.
fn flat_scan_spool_starts(
    spool_idx: usize,
    info: &FlatSpoolInfo,
    n: u64,
    ranges: &[(u64, u64)],
    out: &mut [Vec<FlatSpoolMergeStart>],
) -> Result<(Option<u64>, Option<(u64, u64)>)> {
    let mut rd = BufFileReader::open(&info.desc_path, S3_FLAT_SPOOL_MERGE_SCAN_BUF)?;
    let mut prev_end = 0u64;
    let mut sym_total = 0u64;
    let mut samp_total = 0u64;
    let mut started = vec![false; ranges.len()];
    let mut overflow_end: Option<u64> = None;
    let mut oob: Option<(u64, u64)> = None;
    loop {
        let desc_off = rd.pos_abs;
        let prev_end_before = prev_end;
        let Some((base, len)) = read_spool_desc_entry(&mut rd, &mut prev_end)? else {
            break;
        };
        let end = base.checked_add(len).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool extent overflow")
        })?;
        if end > n {
            if base < n {
                overflow_end = Some(overflow_end.map_or(end, |v: u64| v.max(end)));
            } else if oob.map_or(true, |(b, _): (u64, u64)| base < b) {
                oob = Some((base, len));
            }
        }
        if base < n {
            let mut b = ranges.partition_point(|&(_, bhi)| bhi <= base);
            while b < ranges.len() && ranges[b].0 < end {
                if !started[b] {
                    started[b] = true;
                    let sym_bit_off = sym_total
                        .checked_mul(info.sym_bits as u64)
                        .ok_or_else(|| {
                            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool extent overflow")
                        })?;
                    let samp_off = samp_total.checked_mul(8).ok_or_else(|| {
                        anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool extent overflow")
                    })?;
                    out[b].push(FlatSpoolMergeStart {
                        spool: spool_idx,
                        desc_off,
                        prev_end: prev_end_before,
                        sym_bit_off,
                        samp_off,
                    });
                }
                b += 1;
            }
        }
        sym_total = sym_total.checked_add(len).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool extent overflow")
        })?;
        samp_total = samp_total
            .checked_add(flat_spool_sample_count(base, end))
            .ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool extent overflow")
            })?;
    }
    Ok((overflow_end, oob))
}

fn flat_merge_flush_bwt(
    f: &File,
    width: usize,
    start_rank: u64,
    syms: &[u32],
    packed: &mut Vec<u8>,
) -> Result<()> {
    if syms.is_empty() {
        return Ok(());
    }
    packed.clear();
    packed.reserve(syms.len().saturating_mul(width));
    for &s in syms {
        let v = u64::from(s);
        for j in 0..width {
            packed.push(((v >> (8 * j)) & 0xff) as u8);
        }
    }
    let byte_off = PACKED_HEADER_BYTES
        .checked_add(start_rank.checked_mul(width as u64).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: emitted rank overflow")
        })?)
        .ok_or_else(|| anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: emitted rank overflow"))?;
    f.write_all_at(packed, byte_off)?;
    Ok(())
}

fn flat_merge_flush_samples(
    f: &File,
    samples_start: u64,
    start_index: u64,
    buf: &mut Vec<u8>,
) -> Result<()> {
    if buf.is_empty() {
        return Ok(());
    }
    let byte_off = samples_start
        .checked_add(start_index.checked_mul(8).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: emitted rank overflow")
        })?)
        .ok_or_else(|| anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: emitted rank overflow"))?;
    f.write_all_at(buf, byte_off)?;
    buf.clear();
    Ok(())
}

/// Exact sequential digest over the written rank-ordered packed BWT extent,
/// fed as the same little-endian `u32` symbol stream as the serial merge.
fn flat_hash_bwt_file(
    bwt_path: &Path,
    width: usize,
    n: u64,
    bwt_hasher: &mut Sha256,
    bwt_hash_buf: &mut Vec<u8>,
) -> Result<()> {
    ensure!(
        (1..=8).contains(&width),
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: packed symbol width {width}"
    );
    bwt_hash_buf.clear();
    let f = File::open(bwt_path).with_context(|| format!("open {}", bwt_path.display()))?;
    let chunk_syms = ((1usize << 20) / width).max(1);
    let mut raw = vec![0u8; chunk_syms * width];
    let mut at = 0u64;
    while at < n {
        let take = (n - at).min(chunk_syms as u64) as usize;
        let bytes = take * width;
        let byte_off = PACKED_HEADER_BYTES
            .checked_add(at.checked_mul(width as u64).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: emitted rank overflow")
            })?)
            .ok_or_else(|| anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: emitted rank overflow"))?;
        read_at_full(&f, byte_off, &mut raw[..bytes])?;
        for i in 0..take {
            let sym = read_packed_at(&raw[..bytes], i * width, width) as u32;
            bwt_hash_buf.extend_from_slice(&sym.to_le_bytes());
        }
        if bwt_hash_buf.len() >= (1 << 20) {
            bwt_hasher.update(&bwt_hash_buf[..]);
            bwt_hash_buf.clear();
        }
        at += take as u64;
    }
    if !bwt_hash_buf.is_empty() {
        bwt_hasher.update(&bwt_hash_buf[..]);
        bwt_hash_buf.clear();
    }
    Ok(())
}

/// One rank block worker: merges the spool runs intersecting `[lo, hi)` in
/// exact ascending rank order, writing packed BWT bytes and SA samples at
/// global offsets and returning this block's symbol counts.
#[allow(clippy::too_many_arguments)]
fn flat_emit_spool_block(
    n: u64,
    sigma: u32,
    spools: &[FlatSpoolInfo],
    desc_files: &[Arc<File>],
    sym_files: &[Arc<File>],
    samp_files: &[Arc<File>],
    starts: &[FlatSpoolMergeStart],
    lo: u64,
    hi: u64,
    bwt_path: &Path,
    bwt_width: usize,
    samples_file: &File,
    samples_start: u64,
) -> Result<Vec<u64>> {
    let bwt_f = OpenOptions::new()
        .read(true)
        .write(true)
        .open(bwt_path)
        .with_context(|| format!("open {}", bwt_path.display()))?;
    let mut states: Vec<FlatSpoolBlockMergeState> = Vec::with_capacity(starts.len());
    let mut heap: std::collections::BinaryHeap<std::cmp::Reverse<(u64, usize)>> =
        std::collections::BinaryHeap::new();
    for (idx, s) in starts.iter().enumerate() {
        let info = &spools[s.spool];
        let mut desc = SharedBufReader::new(
            desc_files[s.spool].clone(),
            s.desc_off,
            S3_FLAT_SPOOL_MERGE_BUF,
        );
        let mut prev_end = s.prev_end;
        let Some((base, len)) = read_spool_desc_entry(&mut desc, &mut prev_end)? else {
            bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty leaf spool heap entry");
        };
        let sym_byte_off = s.sym_bit_off / 8;
        let sym_rem_bits = (s.sym_bit_off % 8) as u32;
        let sym = SharedBufReader::new(
            sym_files[s.spool].clone(),
            sym_byte_off,
            S3_FLAT_SPOOL_MERGE_BUF,
        );
        let mut sym = SpoolBitReader::new(sym);
        sym.discard_bits(u64::from(sym_rem_bits))?;
        let samp = SharedBufReader::new(
            samp_files[s.spool].clone(),
            s.samp_off,
            S3_FLAT_SPOOL_MERGE_BUF,
        );
        states.push(FlatSpoolBlockMergeState {
            desc,
            sym,
            samp,
            sym_bits: info.sym_bits,
            prev_end,
            cur: Some((base, len)),
        });
        heap.push(std::cmp::Reverse((base, idx)));
    }
    let mut counts = vec![0u64; sigma as usize];
    let mut expected = lo;
    let mut next_sample_index = lo.div_ceil(SA_STRIDE);
    let expected_sample_end = hi.div_ceil(SA_STRIDE);
    let mut out_syms: Vec<u32> = Vec::with_capacity(S3_FLAT_MERGE_OUT_SYMS);
    let mut out_start_rank = 0u64;
    let mut packed: Vec<u8> = Vec::with_capacity(S3_FLAT_MERGE_OUT_SYMS * bwt_width);
    let mut samp_out: Vec<u8> = Vec::with_capacity(S3_FLAT_MERGE_SAMP_BUF_BYTES);
    let mut samp_start_index = 0u64;
    let mut samp_raw: Vec<u8> = vec![0u8; (S3_FLAT_MERGE_READ_SYMS / SA_STRIDE as usize + 4) * 8];
    while let Some(std::cmp::Reverse((base, idx))) = heap.pop() {
        let st = &mut states[idx];
        let (run_base, run_len) = st.cur.take().ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty leaf spool heap entry")
        })?;
        ensure!(
            run_base == base,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool heap base mismatch"
        );
        let run_end = run_base.checked_add(run_len).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool extent overflow")
        })?;
        let seg_start = run_base.max(lo);
        let seg_end = run_end.min(hi);
        ensure!(
            seg_start < seg_end && seg_start == expected,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool rank hole/overlap at rank {seg_start} (expected {expected})"
        );
        if seg_start > run_base {
            let skip_bits = (seg_start - run_base)
                .checked_mul(st.sym_bits as u64)
                .ok_or_else(|| {
                    anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool extent overflow")
                })?;
            st.sym.discard_bits(skip_bits)?;
            let skip_samps = flat_spool_sample_count(run_base, seg_start);
            st.samp.advance(skip_samps.checked_mul(8).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool extent overflow")
            })?)?;
        }
        let mut rank = seg_start;
        while rank < seg_end {
            let take = (seg_end - rank).min(S3_FLAT_MERGE_READ_SYMS as u64) as usize;
            let chunk_end = rank + take as u64;
            let ns = chunk_end.div_ceil(SA_STRIDE) - rank.div_ceil(SA_STRIDE);
            if ns > 0 {
                st.samp.read_exact_into(&mut samp_raw[..ns as usize * 8])?;
            }
            let mut sp = 0usize;
            for i in 0..take {
                let sym = st.sym.read_symbol(st.sym_bits as u32)?;
                ensure!(
                    (sym as usize) < sigma as usize,
                    "TOKEN_INDEX_C_TABLE_MISMATCH: BWT symbol outside alphabet"
                );
                let r = rank + i as u64;
                if r % SA_STRIDE == 0 {
                    let sa_r = read_packed_at(&samp_raw[..ns as usize * 8], sp * 8, 8);
                    sp += 1;
                    ensure!(
                        sa_r < n,
                        "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: SA_R out of range"
                    );
                    let si = r / SA_STRIDE;
                    ensure!(
                        si == next_sample_index,
                        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool sample rank hole/overlap at {si}"
                    );
                    next_sample_index += 1;
                    if samp_out.is_empty() {
                        samp_start_index = si;
                    }
                    samp_out.extend_from_slice(&sa_r.to_le_bytes());
                }
                counts[sym as usize] += 1;
                if out_syms.is_empty() {
                    out_start_rank = r;
                }
                out_syms.push(sym);
            }
            ensure!(
                sp == ns as usize,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool sample stream mismatch"
            );
            if out_syms.len() >= S3_FLAT_MERGE_OUT_SYMS {
                flat_merge_flush_bwt(&bwt_f, bwt_width, out_start_rank, &out_syms, &mut packed)?;
                out_syms.clear();
            }
            if samp_out.len() >= S3_FLAT_MERGE_SAMP_BUF_BYTES {
                flat_merge_flush_samples(
                    samples_file,
                    samples_start,
                    samp_start_index,
                    &mut samp_out,
                )?;
            }
            rank = chunk_end;
        }
        expected = seg_end;
        if run_end < hi {
            let next = read_spool_desc_entry(&mut st.desc, &mut st.prev_end)?;
            if let Some((nb, nlen)) = next {
                if nb < hi {
                    st.cur = Some((nb, nlen));
                    heap.push(std::cmp::Reverse((nb, idx)));
                } else {
                    st.cur = None;
                }
            } else {
                st.cur = None;
            }
        } else {
            st.cur = None;
        }
    }
    ensure!(
        expected == hi,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool rank hole/overlap at rank {hi} (expected {expected})"
    );
    ensure!(
        next_sample_index == expected_sample_end,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool sample rank hole/overlap at {next_sample_index} (expected {expected_sample_end})"
    );
    if !out_syms.is_empty() {
        flat_merge_flush_bwt(&bwt_f, bwt_width, out_start_rank, &out_syms, &mut packed)?;
        out_syms.clear();
    }
    flat_merge_flush_samples(samples_file, samples_start, samp_start_index, &mut samp_out)?;
    Ok(counts)
}

/// Sequential reference final spool merge (exact rank order, one reader per
/// spool fragment).  Retained for exact parallel-vs-serial tests; the product
/// path uses the rank-block parallel merge below.
#[cfg_attr(not(test), allow(dead_code))]
#[allow(clippy::too_many_arguments)]
fn flat_emit_spools_serial(
    ctx: &S3Ctx,
    spools: &[FlatSpoolInfo],
    bwt_writer: &mut PackedTapeWriter,
    samples_writer: &mut BlockWriter,
    counts: &mut [u64],
    bwt_hasher: &mut Sha256,
    bwt_hash_buf: &mut Vec<u8>,
) -> Result<()> {
    let n = ctx.n;
    let sigma = ctx.sigma;
    let mut states: Vec<FlatSpoolSerialMergeState> = Vec::with_capacity(spools.len());
    let mut heap: std::collections::BinaryHeap<std::cmp::Reverse<(u64, usize)>> =
        std::collections::BinaryHeap::new();
    for info in spools {
        let mut desc = BufFileReader::open(&info.desc_path, S3_FLAT_SPOOL_MERGE_BUF)?;
        let mut prev_end = 0u64;
        let cur = read_spool_desc_entry(&mut desc, &mut prev_end)?;
        let sym = SpoolBitReader::new(BufFileReader::open(
            &info.sym_path,
            S3_FLAT_SPOOL_MERGE_BUF,
        )?);
        let samp = BufFileReader::open(&info.samp_path, S3_FLAT_SPOOL_MERGE_BUF)?;
        let idx = states.len();
        if let Some((base, _)) = cur {
            heap.push(std::cmp::Reverse((base, idx)));
        }
        states.push(FlatSpoolSerialMergeState {
            desc,
            sym,
            samp,
            sym_bits: info.sym_bits,
            prev_end,
            cur,
        });
    }
    let mut global_rank = 0u64;
    let mut sym_chunk: Vec<u32> = Vec::with_capacity(4096);
    while let Some(std::cmp::Reverse((base, idx))) = heap.pop() {
        let st = &mut states[idx];
        let (base_cur, len) = st.cur.take().ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty leaf spool heap entry")
        })?;
        ensure!(
            base_cur == base && base == global_rank,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool rank hole/overlap at rank {base} (expected {global_rank})"
        );
        let mut remaining = len;
        let mut local = 0u64;
        while remaining > 0 {
            let chunk = remaining.min(4096) as usize;
            sym_chunk.clear();
            for _ in 0..chunk {
                let sym = st.sym.read_symbol(st.sym_bits as u32)?;
                ensure!(
                    (sym as usize) < sigma as usize,
                    "TOKEN_INDEX_C_TABLE_MISMATCH: BWT symbol outside alphabet"
                );
                let r = global_rank + local;
                if r % SA_STRIDE == 0 {
                    let sa_r = st.samp.read_u64()?;
                    ensure!(
                        sa_r < n,
                        "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: SA_R out of range"
                    );
                    samples_writer.write(&sa_r.to_le_bytes())?;
                }
                counts[sym as usize] += 1;
                bwt_hash_buf.extend_from_slice(&sym.to_le_bytes());
                if bwt_hash_buf.len() >= (1 << 20) {
                    bwt_hasher.update(&bwt_hash_buf[..]);
                    bwt_hash_buf.clear();
                }
                sym_chunk.push(sym);
                local += 1;
            }
            bwt_writer.push_all(&sym_chunk)?;
            remaining -= chunk as u64;
        }
        global_rank += len;
        let next = read_spool_desc_entry(&mut st.desc, &mut st.prev_end)?;
        if let Some((nb, _)) = next {
            st.cur = next;
            heap.push(std::cmp::Reverse((nb, idx)));
        } else {
            st.cur = None;
        }
    }
    ensure!(
        global_rank == n,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: emitted rank count {global_rank} != {n}"
    );
    for st in &states {
        ensure!(
            st.cur.is_none(),
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: unconsumed leaf spool entries"
        );
    }
    for info in spools {
        let _ = fs::remove_file(&info.desc_path);
        let _ = fs::remove_file(&info.sym_path);
        let _ = fs::remove_file(&info.samp_path);
    }
    Ok(())
}

/// Rank-block parallel final spool merge.  Rank blocks are aligned to
/// `SA_STRIDE` so each block owns whole SA sample slots; a sequential-descriptor
/// pre-pass (one scan per spool, parallel across spools) records exact start
/// offsets, then each block merges its intersecting runs at exact global BWT
/// and sample offsets, returns per-block counts for exact reduction, and the
/// final BWT digest is computed in a sequential chunked pass over the written
/// rank-ordered bytes.  Rank-hole/overlap/sample-range/symbol-alphabet checks
/// are identical to the serial reference; `bwt_hash_buf` is left empty because
/// this function feeds every symbol to `bwt_hasher` before returning.
#[allow(clippy::too_many_arguments)]
fn flat_emit_spools(
    ctx: &S3Ctx,
    spools: &[FlatSpoolInfo],
    bwt_writer: &mut PackedTapeWriter,
    samples_writer: &mut BlockWriter,
    counts: &mut [u64],
    bwt_hasher: &mut Sha256,
    bwt_hash_buf: &mut Vec<u8>,
) -> Result<()> {
    let t_all = Instant::now();
    let n = ctx.n;
    let sigma = ctx.sigma;
    let workers = ctx.workers.max(1);
    let sample_count = n.div_ceil(SA_STRIDE);
    let blocks = workers.min(sample_count.max(1) as usize);
    let mut ranges: Vec<(u64, u64)> = Vec::with_capacity(blocks);
    for b in 0..blocks {
        let s0 = (sample_count as u128 * b as u128 / blocks as u128) as u64;
        let s1 = (sample_count as u128 * (b as u128 + 1) / blocks as u128) as u64;
        let lo = s0.checked_mul(SA_STRIDE).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool extent overflow")
        })?;
        let hi = if b + 1 == blocks {
            n
        } else {
            s1.checked_mul(SA_STRIDE).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool extent overflow")
            })?
        };
        ranges.push((lo, hi));
    }
    let mut desc_files: Vec<Arc<File>> = Vec::with_capacity(spools.len());
    let mut sym_files: Vec<Arc<File>> = Vec::with_capacity(spools.len());
    let mut samp_files: Vec<Arc<File>> = Vec::with_capacity(spools.len());
    for info in spools {
        desc_files.push(Arc::new(
            File::open(&info.desc_path)
                .with_context(|| format!("open {}", info.desc_path.display()))?,
        ));
        sym_files.push(Arc::new(
            File::open(&info.sym_path)
                .with_context(|| format!("open {}", info.sym_path.display()))?,
        ));
        samp_files.push(Arc::new(
            File::open(&info.samp_path)
                .with_context(|| format!("open {}", info.samp_path.display()))?,
        ));
    }
    let t_scan = Instant::now();
    let mut block_starts: Vec<Vec<FlatSpoolMergeStart>> =
        (0..blocks).map(|_| Vec::new()).collect();
    let mut overflow_end: Option<u64> = None;
    let mut oob: Option<(u64, u64)> = None;
    if !spools.is_empty() {
        let scan_lanes = workers.min(spools.len());
        let chunk_len = spools.len().div_ceil(scan_lanes).max(1);
        let jobs: Vec<(usize, usize)> = (0..spools.len())
            .step_by(chunk_len)
            .map(|s| (s, (s + chunk_len).min(spools.len())))
            .collect();
        let chunk_results: Vec<FlatSpoolMergeScanChunk> =
            std::thread::scope(|sc| -> Result<Vec<FlatSpoolMergeScanChunk>> {
                let mut handles = Vec::with_capacity(jobs.len());
                for &(s, e) in &jobs {
                    let ranges_ref = &ranges;
                    let spools_ref = spools;
                    handles.push(sc.spawn(move || -> Result<FlatSpoolMergeScanChunk> {
                        let mut block_starts: Vec<Vec<FlatSpoolMergeStart>> = (0..ranges_ref.len())
                            .map(|_| Vec::new())
                            .collect();
                        let mut overflow_end: Option<u64> = None;
                        let mut oob: Option<(u64, u64)> = None;
                        for si in s..e {
                            let (oe, ob) = flat_scan_spool_starts(
                                si,
                                &spools_ref[si],
                                n,
                                ranges_ref,
                                &mut block_starts,
                            )?;
                            if let Some(oe) = oe {
                                overflow_end =
                                    Some(overflow_end.map_or(oe, |v: u64| v.max(oe)));
                            }
                            if let Some(ob) = ob {
                                if oob.map_or(true, |(b, _): (u64, u64)| ob.0 < b) {
                                    oob = Some(ob);
                                }
                            }
                        }
                        Ok(FlatSpoolMergeScanChunk {
                            block_starts,
                            overflow_end,
                            oob,
                        })
                    }));
                }
                let mut out = Vec::with_capacity(handles.len());
                for h in handles {
                    out.push(h.join().map_err(|_| {
                        anyhow!(
                            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat spool merge scan worker panicked"
                        )
                    })??);
                }
                Ok(out)
            })?;
        for ch in chunk_results {
            for (b, mut v) in ch.block_starts.into_iter().enumerate() {
                block_starts[b].append(&mut v);
            }
            if let Some(oe) = ch.overflow_end {
                overflow_end = Some(overflow_end.map_or(oe, |v: u64| v.max(oe)));
            }
            if let Some(ob) = ch.oob {
                if oob.map_or(true, |(b, _): (u64, u64)| ob.0 < b) {
                    oob = Some(ob);
                }
            }
        }
    }
    let scan_ms = t_scan.elapsed().as_secs_f64() * 1e3;
    let spool_states: u64 = block_starts.iter().map(|v| v.len() as u64).sum();
    bwt_writer.preallocate(n)?;
    samples_writer.flush()?;
    let samples_start = samples_writer.pos;
    let bwt_path = bwt_writer.path.clone();
    let bwt_width = bwt_writer.width as usize;
    let t_merge = Instant::now();
    let block_results: Vec<Vec<u64>> = {
        let samples_file = &samples_writer.f;
        std::thread::scope(|sc| -> Result<Vec<Vec<u64>>> {
            let mut handles = Vec::with_capacity(blocks);
            for (b, &(lo, hi)) in ranges.iter().enumerate() {
                let starts = &block_starts[b];
                let spools_ref = spools;
                let desc_ref = &desc_files;
                let sym_ref = &sym_files;
                let samp_ref = &samp_files;
                let bwt_path_ref = &bwt_path;
                handles.push(sc.spawn(move || {
                    flat_emit_spool_block(
                        n,
                        sigma,
                        spools_ref,
                        desc_ref,
                        sym_ref,
                        samp_ref,
                        starts,
                        lo,
                        hi,
                        bwt_path_ref,
                        bwt_width,
                        samples_file,
                        samples_start,
                    )
                }));
            }
            let mut out = Vec::with_capacity(handles.len());
            for h in handles {
                out.push(h.join().map_err(|_| {
                    anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat spool merge worker panicked")
                })??);
            }
            Ok(out)
        })?
    };
    let merge_ms = t_merge.elapsed().as_secs_f64() * 1e3;
    if let Some(end) = overflow_end {
        bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: emitted rank count {end} != {n}");
    }
    if let Some((base, len)) = oob {
        if base == n {
            let end = n.checked_add(len).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool extent overflow")
            })?;
            bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: emitted rank count {end} != {n}");
        }
        bail!(
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf spool rank hole/overlap at rank {base} (expected {n})"
        );
    }
    for local in block_results {
        ensure!(
            local.len() == counts.len(),
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: flat spool merge count length mismatch"
        );
        for (c, d) in counts.iter_mut().zip(local) {
            *c += d;
        }
    }
    let t_digest = Instant::now();
    flat_hash_bwt_file(&bwt_path, bwt_width, n, bwt_hasher, bwt_hash_buf)?;
    let digest_ms = t_digest.elapsed().as_secs_f64() * 1e3;
    samples_writer.pos = samples_start
        .checked_add(sample_count.checked_mul(8).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: emitted rank overflow")
        })?)
        .ok_or_else(|| anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: emitted rank overflow"))?;
    samples_writer.buf.clear();
    for info in spools {
        let _ = fs::remove_file(&info.desc_path);
        let _ = fs::remove_file(&info.sym_path);
        let _ = fs::remove_file(&info.samp_path);
    }
    eprintln!(
        "TOKEN_SPACE_EXPANSION_MERGE blocks={} spools={} states={} symbols={} scan_ms={:.3} merge_ms={:.3} digest_ms={:.3} wall_ms={:.3}",
        blocks,
        spools.len(),
        spool_states,
        n,
        scan_ms,
        merge_ms,
        digest_ms,
        t_all.elapsed().as_secs_f64() * 1e3,
    );
    Ok(())
}

/// Exact fail-closed GOR v1 stream validator.  Tracks contiguous rank,
/// permutation membership (through the caller's reused permutation bitmap when
/// supplied), suffix-bound LCP, and the unique terminal BWT symbol at p == 0.
struct GorStreamValidator<'a> {
    n: u64,
    sigma: u32,
    terminal_code: u32,
    projection: RecordProjection,
    expected_rank: u64,
    prev_p: Option<u64>,
    perm: Option<&'a mut [AtomicU64]>,
    terminal_seen: u64,
    p_zero_seen: bool,
}

impl<'a> GorStreamValidator<'a> {
    fn new(
        n: u64,
        sigma: u32,
        terminal_code: u32,
        projection: RecordProjection,
        perm: Option<&'a mut [AtomicU64]>,
    ) -> Self {
        Self {
            n,
            sigma,
            terminal_code,
            projection,
            expected_rank: 0,
            prev_p: None,
            perm,
            terminal_seen: 0,
            p_zero_seen: false,
        }
    }
    fn validate_row(&mut self, row: &OrderedRow) -> Result<()> {
        ensure!(
            row.rank == self.expected_rank,
            "ORDERED_RECORD_RANK_INVALID: rank {} (expected {})",
            row.rank,
            self.expected_rank
        );
        ensure!(
            row.p < self.n,
            "ORDERED_RECORD_POSITION_INVALID: position {} outside tape length {}",
            row.p,
            self.n
        );
        if let Some(perm) = self.perm.as_deref_mut() {
            let word = (row.p / 64) as usize;
            ensure!(
                word < perm.len(),
                "ORDERED_RECORD_POSITION_INVALID: position {} outside permutation bitmap",
                row.p
            );
            let bit = 1u64 << (row.p % 64);
            let old = perm[word].fetch_and(!bit, Ordering::Relaxed);
            ensure!(
                old & bit != 0,
                "ORDERED_RECORD_POSITION_INVALID: duplicate or missing position {} in ordered stream",
                row.p
            );
        }
        ensure!(
            (row.pred as usize) < self.sigma as usize,
            "TOKEN_INDEX_C_TABLE_MISMATCH: BWT symbol outside alphabet"
        );
        if self.expected_rank == 0 {
            ensure!(
                row.p == self.n.saturating_sub(1),
                "ORDERED_RECORD_POSITION_INVALID: rank 0 position {} != n-1 {}",
                row.p,
                self.n.saturating_sub(1)
            );
            ensure!(
                row.lcp == 0,
                "ORDERED_RECORD_POSITION_INVALID: rank 0 LCP {} != 0",
                row.lcp
            );
        }
        if let Some(prev_p) = self.prev_p {
            let bound = self.n - prev_p.max(row.p);
            ensure!(
                row.lcp <= bound,
                "ORDERED_RECORD_POSITION_INVALID: LCP {} exceeds suffix bound {bound} for positions {prev_p}/{}",
                row.lcp,
                row.p
            );
        } else {
            ensure!(
                row.lcp == 0,
                "ORDERED_RECORD_POSITION_INVALID: first-row LCP {} != 0",
                row.lcp
            );
        }
        if !self.projection.need_lcp {
            ensure!(
                row.lcp == 0,
                "ORDERED_RECORD_PROJECTION_INVALID: LCP present without need_lcp"
            );
        }
        if row.p == 0 {
            ensure!(
                row.pred == self.terminal_code,
                "ORDERED_RECORD_POSITION_INVALID: p=0 predecessor {} != terminal code {}",
                row.pred,
                self.terminal_code
            );
            self.p_zero_seen = true;
        }
        if row.pred == self.terminal_code {
            ensure!(
                row.p == 0,
                "ORDERED_RECORD_POSITION_INVALID: terminal BWT symbol {} at p={} (expected p=0)",
                self.terminal_code,
                row.p
            );
            self.terminal_seen = self.terminal_seen.checked_add(1).ok_or_else(|| {
                anyhow!("ORDERED_RECORD_POSITION_INVALID: terminal BWT count overflow")
            })?;
        }
        self.prev_p = Some(row.p);
        self.expected_rank = self.expected_rank.checked_add(1).ok_or_else(|| {
            anyhow!("ORDERED_RECORD_RANK_INVALID: ordered rank overflow")
        })?;
        Ok(())
    }
    fn finish(self) -> Result<()> {
        ensure!(
            self.expected_rank == self.n,
            "ORDERED_RECORD_RANK_INVALID: emitted ordered rank count {} != {}",
            self.expected_rank,
            self.n
        );
        ensure!(
            self.terminal_seen == 1 && self.p_zero_seen,
            "ORDERED_RECORD_POSITION_INVALID: terminal BWT symbol count {} (p=0 seen {})",
            self.terminal_seen,
            self.p_zero_seen
        );
        if let Some(perm) = self.perm {
            ensure!(
                perm.iter().all(|w| w.load(Ordering::Relaxed) == 0),
                "ORDERED_RECORD_POSITION_INVALID: ordered stream does not cover the full permutation"
            );
        }
        Ok(())
    }
}

fn remove_flat_spool_files(info: &FlatSpoolInfo) {
    let _ = fs::remove_file(&info.desc_path);
    let _ = fs::remove_file(&info.sym_path);
    let _ = fs::remove_file(&info.samp_path);
    if let Some(p) = &info.pos_path {
        let _ = fs::remove_file(p);
    }
    if let Some(p) = &info.lcp_path {
        let _ = fs::remove_file(p);
    }
    if let Some(p) = &info.prefix_path {
        let _ = fs::remove_file(p);
    }
}

/// Read one packed prefix-column symbol; truncation is a sideband decode
/// mismatch (`SXI2_SIDEBAND_INVALID`).
fn read_gor_prefix_symbol(pipe: &mut BufFileReader, width: usize, sigma: u32) -> Result<u32> {
    let mut buf = [0u8; 8];
    pipe.read_exact_into(&mut buf[..width]).map_err(|e| {
        anyhow!("SXI2_SIDEBAND_INVALID: truncated ordered prefix column: {e}")
    })?;
    let s = read_packed_at(&buf, 0, width) as u32;
    ensure!(
        (s as usize) < sigma as usize,
        "SXI2_SIDEBAND_INVALID: prefix symbol outside alphabet"
    );
    Ok(s)
}

struct FlatOrderedSpoolState {
    desc: BufFileReader,
    sym: SpoolBitReader<BufFileReader>,
    samp: BufFileReader,
    pos: Option<BufFileReader>,
    lcp: Option<BufFileReader>,
    prefix: Option<BufFileReader>,
    sym_bits: usize,
    p_w: usize,
    prefix_sym_w: usize,
    projection: RecordProjection,
    prev_end: u64,
    cur: Option<FlatSpoolDescEntry>,
}

const GOR_CHUNK_ROWS: usize = 4096;

/// Ordered sequential GOR merge over optional-column leaf spools.  Processes
/// clusters in exact global rank order with bounded per-spool readers and one
/// bounded row chunk; computes each leaf-boundary LCP from the previous row's
/// exact `p` and the descriptor's structural lower bound/exact flag, validates
/// every row, and writes the same packed BWT/sample/count/digest outputs.
#[allow(clippy::too_many_arguments)]
fn flat_emit_spools_ordered(
    ctx: &S3Ctx,
    spools: &[FlatSpoolInfo],
    mut perm: Option<&mut [AtomicU64]>,
    bwt_writer: &mut PackedTapeWriter,
    samples_writer: &mut BlockWriter,
    counts: &mut [u64],
    bwt_hasher: &mut Sha256,
    bwt_hash_buf: &mut Vec<u8>,
    sink: &mut dyn OrderedRecordSink,
) -> Result<()> {
    let projection = ctx.projection;
    projection.validate()?;
    ensure!(
        projection.any_optional() && projection.need_p,
        "ORDERED_RECORD_PROJECTION_INVALID: ordered sink requires a position projection"
    );
    let n = ctx.n;
    let sigma = ctx.sigma;
    let p_w = flat_bytes_for(n.saturating_sub(1));
    let prefix_len = usize::from(projection.prefix_len);
    ensure!(
        counts.len() == sigma as usize,
        "TOKEN_INDEX_C_TABLE_MISMATCH: counts length mismatch"
    );
    sink.begin(n, sigma, projection)?;
    let mut states: Vec<FlatOrderedSpoolState> = Vec::with_capacity(spools.len());
    let mut heap: std::collections::BinaryHeap<std::cmp::Reverse<(u64, usize)>> =
        std::collections::BinaryHeap::new();
    let sym_bits = flat_spool_sym_bits(sigma);
    for (idx, info) in spools.iter().enumerate() {
        ensure!(
            info.projection == projection
                && info.p_w == p_w
                && info.sym_bits == sym_bits,
            "ORDERED_RECORD_PROJECTION_INVALID: spool projection mismatch"
        );
        let open_opt = |p: &Option<PathBuf>| -> Result<Option<BufFileReader>> {
            match p {
                Some(path) => Ok(Some(BufFileReader::open(path, S3_FLAT_SPOOL_MERGE_BUF)?)),
                None => Ok(None),
            }
        };
        let mut desc = BufFileReader::open(&info.desc_path, S3_FLAT_SPOOL_MERGE_BUF)?;
        let mut prev_end = 0u64;
        let cur = read_spool_desc_entry_gor(&mut desc, &mut prev_end, p_w, true)?;
        let sym = SpoolBitReader::new(BufFileReader::open(
            &info.sym_path,
            S3_FLAT_SPOOL_MERGE_BUF,
        )?);
        let samp = BufFileReader::open(&info.samp_path, S3_FLAT_SPOOL_MERGE_BUF)?;
        let pos = open_opt(&info.pos_path)?;
        let lcp = open_opt(&info.lcp_path)?;
        let prefix = open_opt(&info.prefix_path)?;
        let st = FlatOrderedSpoolState {
            desc,
            sym,
            samp,
            pos,
            lcp,
            prefix,
            sym_bits: info.sym_bits,
            p_w: info.p_w,
            prefix_sym_w: info.prefix_sym_w,
            projection: info.projection,
            prev_end,
            cur,
        };
        if let Some(entry) = &st.cur {
            heap.push(std::cmp::Reverse((entry.base, idx)));
        }
        states.push(st);
    }
    let mut validator = GorStreamValidator::new(
        n,
        sigma,
        ctx.terminal_code,
        projection,
        perm.as_deref_mut(),
    );
    let mut rows: Vec<OrderedRow> = Vec::with_capacity(GOR_CHUNK_ROWS);
    let mut sym_chunk: Vec<u32> = Vec::with_capacity(GOR_CHUNK_ROWS);
    let mut rows_first_rank = 0u64;
    let mut expected_rank = 0u64;
    let mut global_prev_p: Option<u64> = None;
    let mut prev_global_prefix: Vec<u32> = Vec::new();
    let mut val_buf = [0u8; 8];
    while let Some(std::cmp::Reverse((base, idx))) = heap.pop() {
        let st = &mut states[idx];
        let entry = st.cur.take().ok_or_else(|| {
            anyhow!("ORDERED_RECORD_RANK_INVALID: empty ordered leaf spool heap entry")
        })?;
        ensure!(
            entry.base == base,
            "ORDERED_RECORD_RANK_INVALID: ordered leaf spool heap base mismatch"
        );
        ensure!(
            entry.base == expected_rank,
            "ORDERED_RECORD_RANK_INVALID: ordered rank hole/overlap at rank {} (expected {expected_rank})",
            entry.base
        );
        let run_end = entry
            .base
            .checked_add(entry.len)
            .ok_or_else(|| anyhow!("ORDERED_RECORD_RANK_INVALID: ordered leaf spool extent overflow"))?;
        ensure!(
            run_end <= n,
            "ORDERED_RECORD_RANK_INVALID: ordered leaf spool run end {run_end} exceeds {n}"
        );
        let mut prev_run_p: Option<u64> = None;
        for i in 0..entry.len {
            let rank = entry.base + i;
            let sym = {
                let sym = st.sym.read_symbol(st.sym_bits as u32)?;
                ensure!(
                    (sym as usize) < sigma as usize,
                    "TOKEN_INDEX_C_TABLE_MISMATCH: BWT symbol outside alphabet"
                );
                sym
            };
            let p = if projection.need_p {
                let pr = st.pos.as_mut().ok_or_else(|| {
                    anyhow!("ORDERED_RECORD_PROJECTION_INVALID: missing leaf position column")
                })?;
                pr.read_exact_into(&mut val_buf[..st.p_w])?;
                let p = read_packed_at(&val_buf, 0, st.p_w);
                ensure!(
                    p < n,
                    "ORDERED_RECORD_POSITION_INVALID: ordered row position {p} outside tape length {n}"
                );
                p
            } else {
                0
            };
            if i == 0 {
                ensure!(
                    p == entry.first_p,
                    "ORDERED_RECORD_POSITION_INVALID: descriptor first_p {} != row position {p} at rank {rank}",
                    entry.first_p
                );
            }
            let mut lcp = 0u64;
            if projection.need_lcp {
                let lr = st.lcp.as_mut().ok_or_else(|| {
                    anyhow!("ORDERED_RECORD_PROJECTION_INVALID: missing leaf LCP column")
                })?;
                lr.read_exact_into(&mut val_buf[..st.p_w])?;
                let stored = read_packed_at(&val_buf, 0, st.p_w);
                if i == 0 {
                    ensure!(
                        stored == 0,
                        "ORDERED_RECORD_POSITION_INVALID: leaf first-row LCP placeholder {stored} != 0 at rank {rank}"
                    );
                    if expected_rank == 0 {
                        lcp = 0;
                    } else {
                        let prev_p = global_prev_p.ok_or_else(|| {
                            anyhow!("ORDERED_RECORD_POSITION_INVALID: missing previous row before rank {rank}")
                        })?;
                        let limit = n - prev_p.max(p);
                        ensure!(
                            entry.first_known <= limit,
                            "ORDERED_RECORD_POSITION_INVALID: boundary LCP lower bound {} exceeds suffix bound {limit} for positions {prev_p}/{p}",
                            entry.first_known
                        );
                        lcp = if entry.first_exact {
                            entry.first_known
                        } else {
                            ctx.lcp_q(prev_p, p, entry.first_known)?
                        };
                    }
                } else {
                    let prev_p = prev_run_p.ok_or_else(|| {
                        anyhow!("ORDERED_RECORD_POSITION_INVALID: missing within-leaf previous position at rank {rank}")
                    })?;
                    let limit = n - prev_p.max(p);
                    ensure!(
                        stored <= limit,
                        "ORDERED_RECORD_POSITION_INVALID: leaf LCP {stored} exceeds suffix bound {limit} for positions {prev_p}/{p}"
                    );
                    lcp = stored;
                }
            }
            if projection.prefix_len > 0 {
                let pipe = st.prefix.as_mut().ok_or_else(|| {
                    anyhow!("ORDERED_RECORD_PROJECTION_INVALID: missing leaf prefix column")
                })?;
                let m = (n - p).min(prefix_len as u64) as usize;
                let mut cur_prefix: Vec<u32> = Vec::with_capacity(m);
                if i == 0 {
                    for _ in 0..m {
                        cur_prefix.push(read_gor_prefix_symbol(
                            pipe,
                            st.prefix_sym_w,
                            sigma,
                        )?);
                    }
                    if expected_rank > 0 && projection.need_lcp {
                        let shared = (lcp as usize)
                            .min(m)
                            .min(prev_global_prefix.len());
                        ensure!(
                            cur_prefix[..shared] == prev_global_prefix[..shared],
                            "SXI2_SIDEBAND_INVALID: leaf-start prefix disagrees with boundary LCP at rank {rank}"
                        );
                    }
                } else {
                    let shared = (lcp as usize).min(m);
                    ensure!(
                        shared <= prev_global_prefix.len(),
                        "SXI2_SIDEBAND_INVALID: prefix carry shorter than shared LCP at rank {rank}"
                    );
                    cur_prefix.extend_from_slice(&prev_global_prefix[..shared]);
                    for _ in shared..m {
                        cur_prefix.push(read_gor_prefix_symbol(
                            pipe,
                            st.prefix_sym_w,
                            sigma,
                        )?);
                    }
                }
                prev_global_prefix = cur_prefix;
            }
            if rank % SA_STRIDE == 0 {
                let sa_r = st.samp.read_u64()?;
                ensure!(
                    sa_r < n,
                    "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: SA_R out of range"
                );
                if projection.need_p {
                    let expect = (p + 1) % n;
                    ensure!(
                        sa_r == expect,
                        "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: SA_R sample {sa_r} != expected {expect} at rank {rank}"
                    );
                }
                samples_writer.write(&sa_r.to_le_bytes())?;
            }
            let row = OrderedRow {
                rank,
                p,
                lcp,
                pred: sym,
            };
            validator.validate_row(&row)?;
            counts[sym as usize] += 1;
            bwt_hash_buf.extend_from_slice(&sym.to_le_bytes());
            if bwt_hash_buf.len() >= (1 << 20) {
                bwt_hasher.update(&bwt_hash_buf);
                bwt_hash_buf.clear();
            }
            if rows.is_empty() {
                rows_first_rank = rank;
            }
            rows.push(row);
            sym_chunk.push(sym);
            prev_run_p = Some(p);
            global_prev_p = Some(p);
            expected_rank += 1;
            if rows.len() >= GOR_CHUNK_ROWS {
                sink.chunk(rows_first_rank, &rows)?;
                bwt_writer.push_all(&sym_chunk)?;
                rows.clear();
                sym_chunk.clear();
            }
        }
        expected_rank = entry
            .base
            .checked_add(entry.len)
            .ok_or_else(|| anyhow!("ORDERED_RECORD_RANK_INVALID: ordered rank overflow"))?;
        let next = read_spool_desc_entry_gor(&mut st.desc, &mut st.prev_end, p_w, true)?;
        if let Some(ne) = next {
            st.cur = Some(ne);
            heap.push(std::cmp::Reverse((ne.base, idx)));
        } else {
            st.cur = None;
        }
    }
    if !rows.is_empty() {
        sink.chunk(rows_first_rank, &rows)?;
        bwt_writer.push_all(&sym_chunk)?;
        rows.clear();
        sym_chunk.clear();
    }
    validator.finish()?;
    ensure!(
        expected_rank == n,
        "ORDERED_RECORD_RANK_INVALID: emitted ordered rank count {expected_rank} != {n}"
    );
    for st in &mut states {
        ensure!(
            st.cur.is_none(),
            "ORDERED_RECORD_RANK_INVALID: unconsumed ordered leaf spool entries"
        );
        ensure!(
            st.desc.read_byte_opt()?.is_none(),
            "ORDERED_RECORD_RANK_INVALID: trailing ordered descriptor bytes"
        );
        st.sym.finish_zero_padded()?;
        ensure!(
            st.samp.read_byte_opt()?.is_none(),
            "ORDERED_RECORD_RANK_INVALID: trailing ordered sample column bytes"
        );
        if let Some(r) = st.pos.as_mut() {
            ensure!(
                r.read_byte_opt()?.is_none(),
                "ORDERED_RECORD_RANK_INVALID: trailing ordered position column bytes"
            );
        }
        if let Some(r) = st.lcp.as_mut() {
            ensure!(
                r.read_byte_opt()?.is_none(),
                "ORDERED_RECORD_RANK_INVALID: trailing ordered LCP column bytes"
            );
        }
        if let Some(r) = st.prefix.as_mut() {
            ensure!(
                r.read_byte_opt()?.is_none(),
                "SXI2_SIDEBAND_INVALID: trailing ordered prefix column bytes"
            );
        }
    }
    sink.finish()?;
    for info in spools {
        remove_flat_spool_files(info);
    }
    eprintln!(
        "TOKEN_SPACE_EXPANSION_ORDERED n={n} sigma={sigma} rows={n} lcp_calls={} lcp_bytes={} prefix_len={}",
        ctx.lcp_counter_calls(),
        ctx.lcp_counter_bytes(),
        projection.prefix_len
    );
    Ok(())
}

/// Extend/replace the final spool emit with the ordered-record sink seam.
/// The built-in minimal XSTK3 projection keeps the existing parallel
/// rank-block merge and aggregate output byte-for-byte; any optional
/// projection routes through the ordered pending sink path.
#[allow(clippy::too_many_arguments)]
fn flat_emit_spools_with_sink(
    ctx: &S3Ctx,
    spools: &[FlatSpoolInfo],
    bwt_writer: &mut PackedTapeWriter,
    samples_writer: &mut BlockWriter,
    counts: &mut [u64],
    bwt_hasher: &mut Sha256,
    bwt_hash_buf: &mut Vec<u8>,
    sink: &mut dyn OrderedRecordSink,
) -> Result<()> {
    flat_emit_spools_with_sink_perm(
        ctx,
        spools,
        None,
        bwt_writer,
        samples_writer,
        counts,
        bwt_hasher,
        bwt_hash_buf,
        sink,
    )
}

#[allow(clippy::too_many_arguments)]
fn flat_emit_spools_with_sink_perm(
    ctx: &S3Ctx,
    spools: &[FlatSpoolInfo],
    perm: Option<&mut [AtomicU64]>,
    bwt_writer: &mut PackedTapeWriter,
    samples_writer: &mut BlockWriter,
    counts: &mut [u64],
    bwt_hasher: &mut Sha256,
    bwt_hash_buf: &mut Vec<u8>,
    sink: &mut dyn OrderedRecordSink,
) -> Result<()> {
    ctx.projection.validate()?;
    if ctx.projection.is_minimal() {
        sink.begin(ctx.n, ctx.sigma, ctx.projection)?;
        flat_emit_spools(
            ctx,
            spools,
            bwt_writer,
            samples_writer,
            counts,
            bwt_hasher,
            bwt_hash_buf,
        )?;
        sink.finish()?;
        return Ok(());
    }
    flat_emit_spools_ordered(
        ctx,
        spools,
        perm,
        bwt_writer,
        samples_writer,
        counts,
        bwt_hasher,
        bwt_hash_buf,
        sink,
    )
}

#[allow(clippy::too_many_arguments)]
fn flat_expand_and_emit(
    ctx: &S3Ctx,
    opts: FlatOpts,
    bwt_writer: &mut PackedTapeWriter,
    samples_writer: &mut BlockWriter,
    counts: &mut [u64],
    bwt_hasher: &mut Sha256,
    bwt_hash_buf: &mut Vec<u8>,
    mut sink: Option<&mut dyn OrderedRecordSink>,
) -> Result<()> {
    let mut eng = FlatEngineState::new(ctx, opts)?;
    while let Some(kind) = eng.queue.pop_front() {
        eng.process_layer(&kind)?;
    }
    ensure!(
        eng.active.is_empty(),
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: unprocessed active layer state remains"
    );
    ensure!(
        eng.leaf_total == ctx.n,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: emitted rank count {} != {}",
        eng.leaf_total,
        ctx.n
    );
    // Exact structural permutation proof: the root implicit sweep covers
    // 0..n once, every layer's route stream is strictly p-ascending and every
    // active record is exactly accounted as a leaf or active child record
    // (`flat_check_layer_accounting`), every leaf sort verifies strict
    // position order, and the final rank spool merge requires exact `[0,n)`
    // coverage.  No global n-bit permutation bitmap is allocated or charged.
    if let Some(sink) = sink.as_deref_mut() {
        flat_emit_spools_with_sink(
            ctx,
            &eng.spools,
            bwt_writer,
            samples_writer,
            counts,
            bwt_hasher,
            bwt_hash_buf,
            sink,
        )
    } else {
        ensure!(
            ctx.projection.is_minimal(),
            "ORDERED_RECORD_PROJECTION_INVALID: ordered projection requires an ordered sink"
        );
        flat_emit_spools(
            ctx,
            &eng.spools,
            bwt_writer,
            samples_writer,
            counts,
            bwt_hasher,
            bwt_hash_buf,
        )
    }
}

/// Streaming S3: layer-synchronous p-ordered MSD expansion + sequential
/// BWT/SA-sample emit.  Each distribution layer heap-merges the active p-sorted
/// parent runs into one globally ascending-`p` sweep served by a monotone
/// occurrence cursor and a bounded sequential Q cursor (no `wcap` extent, no
/// per-run random Q page gather), writes per-parent p-ordered route streams,
/// and stably partitions them into packed child segments.  Returns the packed
/// BWT, SA-samples member file, symbol counts and the BWT digest checked
/// against the decoded wavelet BWT.  The Q column and PFP column directory are
/// retired at the end (phase inputs deleted as outputs complete).
pub fn expand_streaming(
    tape: &SymbolTape,
    pfp_dir: &Path,
    pfp_levels: u64,
    workers: usize,
    scratch: &Path,
) -> Result<StreamedOrder> {
    expand_streaming_with_profile(tape, pfp_dir, pfp_levels, workers, scratch, &CAP_PROFILE_DEFAULT)
}

/// Run the generic S3-LAYERFLAT ordered-record projection through a declared
/// sink (GOR v1).  The minimal XSTK3 projection preserves the aggregate output
/// byte-for-byte; optional projections deliver exact `(rank, p, lcp, pred)`
/// chunks and still emit identical BWT/samples/counts/digest.
pub fn expand_streaming_ordered(
    tape: &SymbolTape,
    pfp_dir: &Path,
    pfp_levels: u64,
    workers: usize,
    scratch: &Path,
    projection: RecordProjection,
    sink: &mut dyn OrderedRecordSink,
) -> Result<StreamedOrder> {
    expand_streaming_impl_with_opts_projection(
        tape,
        pfp_dir,
        pfp_levels,
        workers,
        scratch,
        POSITION_LEAF_MAX,
        &CAP_PROFILE_DEFAULT,
        FlatOpts::default(),
        projection,
        Some(sink),
    )
}

fn expand_streaming_with_profile(
    tape: &SymbolTape,
    pfp_dir: &Path,
    pfp_levels: u64,
    workers: usize,
    scratch: &Path,
    profile: &CapProfile,
) -> Result<StreamedOrder> {
    expand_streaming_impl_with_profile(
        tape,
        pfp_dir,
        pfp_levels,
        workers,
        scratch,
        POSITION_LEAF_MAX,
        profile,
    )
}

#[cfg_attr(not(test), allow(dead_code))]
fn expand_streaming_impl(
    tape: &SymbolTape,
    pfp_dir: &Path,
    pfp_levels: u64,
    workers: usize,
    scratch: &Path,
    leaf_max: u64,
) -> Result<StreamedOrder> {
    expand_streaming_impl_with_profile(
        tape,
        pfp_dir,
        pfp_levels,
        workers,
        scratch,
        leaf_max,
        &CAP_PROFILE_DEFAULT,
    )
}

fn expand_streaming_impl_with_profile(
    tape: &SymbolTape,
    pfp_dir: &Path,
    pfp_levels: u64,
    workers: usize,
    scratch: &Path,
    leaf_max: u64,
    profile: &CapProfile,
) -> Result<StreamedOrder> {
    expand_streaming_impl_with_opts(
        tape,
        pfp_dir,
        pfp_levels,
        workers,
        scratch,
        leaf_max,
        profile,
        FlatOpts::default(),
    )
}

#[cfg_attr(not(test), allow(dead_code))]
#[allow(clippy::too_many_arguments)]
fn expand_streaming_impl_with_opts(
    tape: &SymbolTape,
    pfp_dir: &Path,
    pfp_levels: u64,
    workers: usize,
    scratch: &Path,
    leaf_max: u64,
    profile: &CapProfile,
    opts: FlatOpts,
) -> Result<StreamedOrder> {
    expand_streaming_impl_with_opts_projection(
        tape,
        pfp_dir,
        pfp_levels,
        workers,
        scratch,
        leaf_max,
        profile,
        opts,
        RecordProjection::XSTK3_MINIMAL,
        None,
    )
}

/// Testable GOR projection entry: runs the same S3-LAYERFLAT expansion with a
/// declared ordered-record projection and optional consumer sink.
#[cfg_attr(not(test), allow(dead_code))]
#[allow(clippy::too_many_arguments)]
fn expand_streaming_impl_with_opts_projection(
    tape: &SymbolTape,
    pfp_dir: &Path,
    pfp_levels: u64,
    workers: usize,
    scratch: &Path,
    leaf_max: u64,
    profile: &CapProfile,
    opts: FlatOpts,
    projection: RecordProjection,
    sink: Option<&mut dyn OrderedRecordSink>,
) -> Result<StreamedOrder> {
    projection.validate()?;
    ensure!(
        projection.is_minimal() || sink.is_some(),
        "ORDERED_RECORD_PROJECTION_INVALID: ordered projection requires an ordered sink"
    );
    let terminal_code = tape.terminal_symbol();
    let t0 = Instant::now();
    let n = tape.symbol_count;
    let alphabet = tape.alphabet;
    let sigma = alphabet.sigma;
    let ids = IdsView::open(&pfp_dir.join("parse.u64"))?;
    let ty = TypeView::open(&pfp_dir.join("typemeta"))?;
    let inv = InvView::open(&pfp_dir.join("inverse"))?;
    let m = ids.m;
    let k = ids.k;
    ensure!(
        pfp_dir.join("parse.u64").exists() && inv.m == m,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: P1 inverse length mismatch"
    );
    // Project the S3 resident charge and ledger before any corpus-proportional
    // allocation (including the materialized `succ` array, transient
    // inverse-validate bitset, flat partition/shard workspaces and shared
    // bounded caches). These are telemetry/physical-fit projections only: no
    // fixed stage or scratch cap refuses the attempt; the runner's cgroup/RLIMIT
    // controls enforce memory and S0 checked the physical disk fit.
    let w = workers.max(1) as u64;
    let (q_source, raw_q_resident_bytes) = if tape.raw_q.is_some() {
        ("raw", crate::bounded::BYTE_Q_SOURCE_RESIDENT_BYTES)
    } else if tape.q_column.is_some() {
        ("column", 0)
    } else {
        ("mem", 0)
    };
    let resident = s3_resident_bytes(n, m, sigma, leaf_max, w) + raw_q_resident_bytes;
    let ledger = if tape.raw_q.is_some() {
        crate::bounded::charge_byte_adapter_stage_ledger(n, tape.doc_count, m, k)
    } else {
        crate::bounded::charge_stage_ledger(n, tape.doc_count, m, k, u64::from(sigma))
    };
    eprintln!(
        "TOKEN_SPACE_EXPANSION_RESIDENT stage=S3 charge_bytes={resident} ledger_s3_bytes={} ledger_peak_bytes={} ledger_peak_stage={} q_source={} raw_q_resident_bytes={} n={n} m={m} k={k} workers={w} policy={}",
        ledger.s3,
        ledger.peak,
        ledger.peak_stage(),
        q_source,
        raw_q_resident_bytes,
        profile.name
    );
    // Inverse is a permutation of 1..=m (END rank 0 is unused for phrases).
    // Materialize the single sequential u64 `succ` array (succ[occ] =
    // inv.rank(occ+1), terminal 0) so S3 has no random inverse mapping and
    // can close the InvView mapping immediately.
    let mut succ = vec![0u64; m as usize];
    {
        let seen_bits = m.div_ceil(8) as usize;
        let mut seen = vec![0u8; seen_bits];
        for i in 0..m {
            let r = inv.rank(i);
            ensure!(
                r >= 1 && r <= m,
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: inverse rank {r} out of range"
            );
            let at = ((r - 1) / 8) as usize;
            let bit = 1u8 << ((r - 1) % 8);
            ensure!(
                seen[at] & bit == 0,
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: inverse rank not a permutation"
            );
            seen[at] |= bit;
            if i > 0 {
                succ[(i - 1) as usize] = r;
            }
        }
    }
    drop(inv);
    let s3dir = scratch.join("s3");
    fs::create_dir_all(&s3dir)?;
    let (occ, owned_distinct) = OccIndex::build(n, &ids, &ty)?;
    let terminal_occ = m - 1;
    drop(ids);
    drop(ty);
    // S3-LAYERFLAT prelude ordering: once `occ_start` and `succ` are resident
    // the PFP L1 columns (`parse.u64`, `typemeta`, lifted `inverse`) are
    // derived scratch that no later S3/S4/S5 stage reads.  Delete only those
    // three files (no other level/product asset is touched) before the flat
    // phase allocates its layer scratch, freeing the 1 TB ~151 GB / 100 GB
    // ~13 GB L1 extent from the live scratch projection.  This runs after the
    // PFP chain's l1 directory is no longer needed by any consumer.
    for name in ["parse.u64", "typemeta", "inverse"] {
        let path = pfp_dir.join(name);
        match fs::remove_file(&path) {
            Ok(()) => {}
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
            Err(e) => {
                return Err(e).with_context(|| {
                    format!("retire PFP L1 scratch {}", path.display())
                });
            }
        }
    }
    // Q symbol source over the bounded pread cache (no whole-file mmap and no
    // sequential whole-file warmup that would fill a capped page cache).
    let q = QSource::open(tape)?;
    ensure!(
        q.n() == n,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: Q length mismatch"
    );
    ensure_q_terminal(tape, q.get(n - 1)?)?;
    // Output writers: packed BWT + XGSA3 SA samples member.
    let bwt_path = s3dir.join("bwt0.pak");
    let samples_path = s4_samples_path(scratch);
    fs::create_dir_all(samples_path.parent().unwrap())?;
    let sample_count = (n + SA_STRIDE - 1) / SA_STRIDE;
    {
        let sf = OpenOptions::new()
            .create(true)
            .truncate(true)
            .read(true)
            .write(true)
            .open(&samples_path)?;
        let mut h = [0u8; 32];
        h[0..8].copy_from_slice(b"XGSA3\0\0\0");
        h[8..12].copy_from_slice(&3u32.to_le_bytes());
        h[12..16].copy_from_slice(&(SA_STRIDE as u32).to_le_bytes());
        h[16..24].copy_from_slice(&n.to_le_bytes());
        h[24..32].copy_from_slice(&sample_count.to_le_bytes());
        sf.write_all_at(&h, 0)?;
    }
    let mut samples_writer = BlockWriter::new(
        OpenOptions::new().read(true).write(true).open(&samples_path)?,
        32,
        STREAM_IO_BUF,
    );
    let bwt_width = packed_symbol_width(alphabet.word_bits);
    let mut bwt_writer = PackedTape::create(&bwt_path, u64::from(sigma), bwt_width, n)?;
    let mut counts = vec![0u64; sigma as usize];
    let mut bwt_hasher = Sha256::new();
    let mut bwt_hash_buf: Vec<u8> = Vec::with_capacity(1 << 20);
    let flat_dir = s3dir.join("flat");
    fs::create_dir_all(&flat_dir)?;
    let ctx = S3Ctx {
        n,
        m,
        sigma,
        workers: workers.max(1),
        terminal_occ,
        q,
        occ,
        succ,
        workdir: flat_dir.clone(),
        leaf_max,
        next_run_id: std::sync::atomic::AtomicU64::new(1),
        projection,
        terminal_code,
        lcp_calls: AtomicU64::new(0),
        lcp_bytes: AtomicU64::new(0),
    };
    flat_expand_and_emit(
        &ctx,
        opts,
        &mut bwt_writer,
        &mut samples_writer,
        &mut counts,
        &mut bwt_hasher,
        &mut bwt_hash_buf,
        sink,
    )?;
    let lcp_calls = ctx.lcp_counter_calls();
    let lcp_bytes = ctx.lcp_counter_bytes();
    if !bwt_hash_buf.is_empty() {
        bwt_hasher.update(&bwt_hash_buf);
    }
    samples_writer.flush()?;
    let bwt = bwt_writer.finish()?;
    let bwt_sha256: [u8; 32] = bwt_hasher.finalize().into();
    ensure_bwt_policy_frequencies(tape.policy, alphabet.sigma, &counts, tape.doc_count, n)?;
    let expansion_wall_ms = t0.elapsed().as_secs_f64() * 1e3;
    let radix_symbol_buckets = counts.iter().filter(|&&c| c > 0).count() as u64;
    // Retire the S3 intermediate extents and any temporary Q input. The
    // raw-backed byte adapter reads the immutable raw file in place, so there
    // is no Q.ids temporary and the raw file is never deleted here.
    drop(ctx);
    if let Some(qids) = &tape.q_column {
        let _ = fs::remove_file(qids);
    } else if tape.raw_q.is_none() {
        let _ = fs::remove_file(scratch.join("symbol-expansion").join("Q.ids"));
    }
    let _ = fs::remove_dir_all(scratch.join("symbol-expansion"));
    let _ = fs::remove_dir_all(&flat_dir);
    let _ = fs::remove_dir_all(s3dir.join("runs"));
    let _ = fs::remove_dir_all(s3dir.join("route"));
    let samples = SamplesFileRef {
        path: samples_path,
        n,
        count: sample_count,
        bytes: 32 + sample_count * 8,
    };
    let stats = ExpansionStats {
        pfp_levels,
        parse_l1_m: m,
        parse_l1_k: k,
        owned_distinct_strides: owned_distinct,
        owned_offsets: n,
        radix_symbol_buckets,
        tie_groups_resolved: 0,
        expansion_wall_ms,
        verification_wall_ms: 0.0,
        s4_wavelet_ms: 0.0,
        s4_decode_ms: 0.0,
        s4_lf_ms: 0.0,
        lcp_calls,
        lcp_bytes,
    };
    Ok(StreamedOrder { bwt, samples, counts, bwt_sha256, stats })
}

fn s4_samples_path(scratch: &Path) -> PathBuf {
    scratch.join("s4").join("samples_s3.bin")
}

pub struct StreamedOrder {
    pub bwt: PackedTape,
    pub samples: SamplesFileRef,
    pub counts: Vec<u64>,
    pub bwt_sha256: [u8; 32],
    pub stats: ExpansionStats,
}


// ---------------------------------------------------------- global index build

#[derive(Clone, Debug)]
pub struct ExecRange {
    pub range_index: u64,
    pub global_row_start: u64,
    pub global_row_end: u64,
    pub global_base: u64,
    pub global_run_base: u64,
    pub carry_sha: [u8; 32],
}

#[cfg(test)]
#[derive(Clone, Debug)]
pub struct GlobalIndexBuildReference {
    pub c_table: Vec<u64>,
    pub wavelet: WaveletGlobal,
    pub sa_samples: Vec<u64>,
    pub ranges: Vec<ExecRange>,
    pub range_count: u64,
    pub wavelet_chunks_total: u64,
    pub bwt_sha256: [u8; 32],
}

/// Reference in-memory BWT/wavelet/LF/SA index over `Q` from a full suffix
/// permutation. Test oracle only: the product builder uses the streaming
/// file-backed kernels below (no whole-N in-RAM arrays).
#[cfg(test)]
pub fn build_global_index_reference(
    tape: &SymbolTape,
    sa_q: &[u64],
    exec_range_ranks: u64,
) -> Result<GlobalIndexBuildReference> {
    let n = tape.symbol_count;
    ensure!(
        sa_q.len() as u64 == n,
        "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: SA_Q length mismatch"
    );
    {
        let mut seen = vec![false; n as usize];
        for &p in sa_q {
            ensure!(
                p < n && !seen[p as usize],
                "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: SA_Q is not a permutation"
            );
            seen[p as usize] = true;
        }
    }
    let alphabet = tape.alphabet;
    let q = tape.load_q_symbols()?;
    let mut bwt = vec![0u32; n as usize];
    let mut ranges: Vec<(u64, u64)> = Vec::new();
    if exec_range_ranks == 0 || exec_range_ranks >= n {
        ranges.push((0, n));
    } else {
        let mut lo = 0u64;
        while lo < n {
            let hi = (lo + exec_range_ranks).min(n);
            ranges.push((lo, hi));
            lo = hi;
        }
    }
    for &(lo, hi) in &ranges {
        for r in lo..hi {
            let s = sa_q[r as usize];
            let prev = if s == 0 { n - 1 } else { s - 1 };
            bwt[r as usize] = q[prev as usize];
        }
    }
    let sigma = alphabet.sigma as usize;
    let mut counts = vec![0u64; sigma];
    for &sym in &bwt {
        ensure!(
            (sym as usize) < sigma,
            "TOKEN_INDEX_C_TABLE_MISMATCH: BWT symbol outside alphabet"
        );
        counts[sym as usize] += 1;
    }
    ensure_bwt_policy_frequencies(tape.policy, alphabet.sigma, &counts, tape.doc_count, n)?;
    let mut c_table = vec![0u64; sigma + 1];
    for i in 0..sigma {
        c_table[i + 1] = c_table[i]
            .checked_add(counts[i])
            .ok_or_else(|| anyhow!("TOKEN_INDEX_C_TABLE_MISMATCH: C table overflow"))?;
    }
    ensure!(
        c_table[sigma] == n,
        "TOKEN_INDEX_C_TABLE_MISMATCH: C table total mismatch"
    );
    // BWT inversion must reproduce the canonical S exactly.
    {
        let mut seen_sym = vec![0u64; sigma];
        let mut lf = vec![0u64; n as usize];
        for r in 0..n as usize {
            let sym = bwt[r] as usize;
            lf[r] = c_table[sym] + seen_sym[sym];
            seen_sym[sym] += 1;
        }
        let mut row = c_table[alphabet.term_id as usize];
        let mut rev = vec![0u32; n as usize];
        rev[0] = alphabet.term_id;
        for i in (1..n as usize).rev() {
            rev[i] = bwt[row as usize];
            row = lf[row as usize];
        }
        for i in 0..n as usize {
            ensure!(
                rev[i] == q[(i + n as usize - 1) % n as usize],
                "TOKEN_INDEX_C_TABLE_MISMATCH: global BWT inversion failed at {i}"
            );
        }
    }
    let (wavelet, carry_digests, wavelet_chunks_total) =
        WaveletGlobal::build(&bwt, alphabet, &ranges)?;
    // Cross-check C frequencies against the wavelet's global symbol histogram.
    {
        let mut steps = 0u64;
        let hist = wavelet.histogram(0, n, &mut steps);
        let mut sum = 0u64;
        for (&sym, &cnt) in &hist {
            ensure!(
                (sym as usize) < sigma,
                "TOKEN_INDEX_WAVELET_INVALID: wavelet histogram symbol outside alphabet"
            );
            ensure!(
                c_table[sym as usize + 1] - c_table[sym as usize] == cnt,
                "TOKEN_INDEX_C_TABLE_MISMATCH: C table disagrees with global BWT frequencies"
            );
            sum += cnt;
        }
        ensure!(
            sum == n,
            "TOKEN_INDEX_C_TABLE_MISMATCH: wavelet histogram total != symbol_count"
        );
    }
    let mut sa_samples = vec![0u64; ((n + SA_STRIDE - 1) / SA_STRIDE) as usize];
    for r in 0..n {
        if r % SA_STRIDE == 0 {
            let sa_r = (sa_q[r as usize] + 1) % n;
            ensure!(
                sa_r < n,
                "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: SA_R out of range"
            );
            sa_samples[(r / SA_STRIDE) as usize] = sa_r;
        }
    }
    let mut exec_ranges = Vec::new();
    let range_count = if exec_range_ranks > 0 {
        for (i, &(lo, hi)) in ranges.iter().enumerate() {
            exec_ranges.push(ExecRange {
                range_index: i as u64,
                global_row_start: lo,
                global_row_end: hi,
                global_base: lo,
                global_run_base: (lo + SA_STRIDE - 1) / SA_STRIDE,
                carry_sha: carry_digests[i],
            });
        }
        ranges.len() as u64
    } else {
        0
    };
    let bwt_sha256: [u8; 32] = Sha256::digest(
        &bwt.iter().flat_map(|s| s.to_le_bytes()).collect::<Vec<u8>>(),
    )
    .into();
    Ok(GlobalIndexBuildReference {
        c_table,
        wavelet,
        sa_samples,
        ranges: exec_ranges,
        range_count,
        wavelet_chunks_total,
        bwt_sha256,
    })
}

// --------------------------------------------- streaming global index build

#[derive(Clone, Debug)]
pub struct GlobalIndexBuild {
    pub c_table: Vec<u64>,
    pub wavelet: WaveletFileRef,
    pub samples: SamplesFileRef,
    pub ranges: Vec<ExecRange>,
    pub range_count: u64,
    pub wavelet_chunks_total: u64,
    pub bwt_sha256: [u8; 32],
}

/// Wall milliseconds of the two S4 self-check sub-phases.
#[derive(Clone, Copy, Debug, Default)]
pub struct S4Timings {
    pub wavelet_ms: f64,
    pub decode_ms: f64,
}

/// Build one global reversed-cyclic BWT/wavelet/FM/C/SA index over `Q` from the
/// full global suffix permutation `sa_q` with bounded anonymous memory: BWT and
/// SA samples are emitted sequentially in rank order, the wavelet is streamed
/// level by level from the packed BWT scratch, the decoded BWT is verified
/// against the S3 BWT digest in one sequential pass, and all large extents are
/// page-cache-backed scratch charged in the scratch ledger.
///
/// Execution ranges are contiguous global-rank intervals carrying only global
/// base/carry metadata (range-size invariant, excluded from the logical digest).
/// The wavelet level passes and the inverse decode run on the bounded S4 worker
/// dial (`workers`); the fixed S4 resident charge for those buffers is checked
/// against the 16 GiB S4 stage credit before allocation.
fn finish_global_index(
    tape: &SymbolTape,
    bwt: PackedTape,
    samples: SamplesFileRef,
    counts: Vec<u64>,
    bwt_sha256: [u8; 32],
    exec_range_ranks: u64,
    scratch: &Path,
    workers: usize,
) -> Result<(GlobalIndexBuild, S4Timings)> {
    finish_global_index_with_profile(
        tape,
        bwt,
        samples,
        counts,
        bwt_sha256,
        exec_range_ranks,
        scratch,
        workers,
        &CAP_PROFILE_DEFAULT,
    )
}

fn finish_global_index_with_profile(
    tape: &SymbolTape,
    bwt: PackedTape,
    samples: SamplesFileRef,
    counts: Vec<u64>,
    bwt_sha256: [u8; 32],
    exec_range_ranks: u64,
    scratch: &Path,
    workers: usize,
    profile: &CapProfile,
) -> Result<(GlobalIndexBuild, S4Timings)> {
    let n = tape.symbol_count;
    let alphabet = tape.alphabet;
    let sigma = alphabet.sigma as usize;
    let resident = s4_resident_charge_bytes(workers, sigma);
    eprintln!(
        "TOKEN_SPACE_EXPANSION_RESIDENT stage=S4 charge_bytes={resident} workers={workers} policy={}",
        profile.name
    );
    let s4dir = scratch.join("s4");
    fs::create_dir_all(&s4dir)?;
    let mut c_table = vec![0u64; sigma + 1];
    for i in 0..sigma {
        c_table[i + 1] = c_table[i]
            .checked_add(counts[i])
            .ok_or_else(|| anyhow!("TOKEN_INDEX_C_TABLE_MISMATCH: C table overflow"))?;
    }
    ensure!(
        c_table[sigma] == n,
        "TOKEN_INDEX_C_TABLE_MISMATCH: C table total mismatch"
    );
    let mut ranges: Vec<(u64, u64)> = Vec::new();
    if exec_range_ranks == 0 || exec_range_ranks >= n {
        ranges.push((0, n));
    } else {
        let mut lo = 0u64;
        while lo < n {
            let hi = (lo + exec_range_ranks).min(n);
            ranges.push((lo, hi));
            lo = hi;
        }
    }
    let wavelet_path = s4dir.join("wavelet.bin");
    let t_wavelet = Instant::now();
    let (wavelet, carry_digests, wavelet_chunks_total) =
        build_wavelet_streaming(bwt, alphabet, &ranges, &s4dir, &wavelet_path, &c_table, workers)?;
    let wavelet_ms = t_wavelet.elapsed().as_secs_f64() * 1e3;
    // Streaming single-cycle LF-walk self-check over the wavelet member: decode
    // the wavelet back to BWT, convert the decoded BWT to the packed LF extent
    // in place, then walk the one LF cycle and compare the reconstructed
    // reverse sequence digest with the stored Q digest.
    // Streaming BWT/wavelet round-trip self-check: decode the wavelet back to
    // the packed BWT and verify the decoded BWT digest, symbol range/
    // frequency and TERM C-table policy against the S3 BWT certificate.
    let t_decode = Instant::now();
    let decoded_bwt = inverse_wavelet_decode_to_bwt(&wavelet, &c_table, &s4dir, workers)?;
    verify_decoded_bwt_streaming(
        &decoded_bwt,
        n,
        alphabet.sigma,
        &c_table,
        tape.policy,
        tape.doc_count,
        &bwt_sha256,
    )?;
    let decode_ms = t_decode.elapsed().as_secs_f64() * 1e3;
    let timings = S4Timings {
        wavelet_ms,
        decode_ms,
    };
    let _ = fs::remove_file(&decoded_bwt);
    let _ = fs::remove_file(s4dir.join("bwt_pp_a.pak"));
    let _ = fs::remove_file(s4dir.join("bwt_pp_b.pak"));
    let mut exec_ranges = Vec::new();
    let range_count = if exec_range_ranks > 0 {
        for (i, &(lo, hi)) in ranges.iter().enumerate() {
            exec_ranges.push(ExecRange {
                range_index: i as u64,
                global_row_start: lo,
                global_row_end: hi,
                global_base: lo,
                global_run_base: (lo + SA_STRIDE - 1) / SA_STRIDE,
                carry_sha: carry_digests[i],
            });
        }
        ranges.len() as u64
    } else {
        0
    };
    Ok((
        GlobalIndexBuild {
            c_table,
            wavelet,
            samples,
            ranges: exec_ranges,
            range_count,
            wavelet_chunks_total,
            bwt_sha256,
        },
        timings,
    ))
}

/// Build one global reversed-cyclic BWT/wavelet/FM/C/SA index over `Q` from an
/// explicit suffix permutation (small/reference path; the product pipeline
/// emits the BWT/samples directly from the streaming S3 expansion kernel).
pub fn build_global_index(
    tape: &SymbolTape,
    sa_q: &[u64],
    exec_range_ranks: u64,
    scratch: &Path,
) -> Result<GlobalIndexBuild> {
    let n = tape.symbol_count;
    let alphabet = tape.alphabet;
    let s4dir = scratch.join("s4");
    fs::create_dir_all(&s4dir)?;
    let q = QSource::open(tape)?;
    ensure!(
        q.n() == n,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: Q length mismatch"
    );
    ensure_q_terminal(tape, q.get(n - 1)?)?;
    let (bwt, samples, counts, bwt_sha256) = emit_bwt_and_samples(tape, sa_q, &q, &s4dir)?;
    drop(q);
    if let Some(qids) = &tape.q_column {
        let _ = fs::remove_file(qids);
    } else if tape.raw_q.is_none() {
        let _ = fs::remove_file(scratch.join("symbol-expansion").join("Q.ids"));
    }
    let _ = fs::remove_dir_all(scratch.join("symbol-expansion"));
    let (build, _timings) = finish_global_index(
        tape,
        bwt,
        samples,
        counts,
        bwt_sha256,
        exec_range_ranks,
        scratch,
        1,
    )?;
    Ok(build)
}

/// Full generic symbol pipeline: PFP parse recursion + lift, owned-offset
/// prefix-radix expansion, and one streaming global BWT/wavelet/FM/C/SA index.
pub fn build_generic_global_index(
    tape: &SymbolTape,
    scratch: &Path,
    workers: usize,
    exec_range_ranks: u64,
) -> Result<(GlobalIndexBuild, ExpansionStats)> {
    build_generic_global_index_with_profile(
        tape,
        scratch,
        workers,
        exec_range_ranks,
        &CAP_PROFILE_DEFAULT,
    )
}

/// Profile-selected generic symbol pipeline: every stage budget check uses the
/// explicit cap profile (default wraps the accepted provisional caps).
pub fn build_generic_global_index_with_profile(
    tape: &SymbolTape,
    scratch: &Path,
    workers: usize,
    exec_range_ranks: u64,
    profile: &CapProfile,
) -> Result<(GlobalIndexBuild, ExpansionStats)> {
    let (l1, levels) = run_pfp_chain_with_profile(tape, scratch, workers, profile)?;
    let order = expand_streaming_with_profile(tape, &l1, levels, workers, scratch, profile)?;
    let (build, timings) = finish_global_index_with_profile(
        tape,
        order.bwt,
        order.samples,
        order.counts,
        order.bwt_sha256,
        exec_range_ranks,
        scratch,
        workers,
        profile,
    )?;
    let mut stats = order.stats;
    stats.s4_wavelet_ms = timings.wavelet_ms;
    stats.s4_decode_ms = timings.decode_ms;
    Ok((build, stats))
}


/// Test-visible `sha256` helper (exact `Sha256::digest` bytes).
pub(crate) fn sha256_bytes_for_test(bytes: &[u8]) -> [u8; 32] {
    Sha256::digest(bytes).into()
}

pub fn sha256_hex(bytes: &[u8]) -> String {
    let d = Sha256::digest(bytes);
    let mut s = String::with_capacity(64);
    for b in d {
        s.push_str(&format!("{b:02x}"));
    }
    s
}

pub fn read_u32_le_tape(path: &Path) -> Result<Vec<u32>> {
    let mut f = File::open(path).with_context(|| format!("open tape {}", path.display()))?;
    let mut bytes = Vec::new();
    f.read_to_end(&mut bytes)
        .with_context(|| format!("read tape {}", path.display()))?;
    ensure!(
        bytes.len() % 4 == 0,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: tape {} is not u32 LE",
        path.display()
    );
    let mut out = Vec::with_capacity(bytes.len() / 4);
    for chunk in bytes.chunks_exact(4) {
        out.push(u32::from_le_bytes(chunk.try_into().unwrap()));
    }
    Ok(out)
}

pub fn write_u32_le_tape(path: &Path, symbols: &[u32]) -> Result<()> {
    let mut f = File::create(path).with_context(|| format!("create tape {}", path.display()))?;
    let mut buf = Vec::with_capacity(4 * 4096);
    for &s in symbols {
        buf.extend_from_slice(&s.to_le_bytes());
        if buf.len() >= 4 * 4096 {
            f.write_all(&buf)?;
            buf.clear();
        }
    }
    f.write_all(&buf)?;
    f.flush()?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn write_test_column(path: &Path, magic: &[u8; 8], fields: &[(usize, u64)], payload: &[u8]) {
        let mut buf = vec![0u8; COL_HEADER as usize];
        buf[0..8].copy_from_slice(magic);
        for &(at, v) in fields {
            buf[at..at + 8].copy_from_slice(&v.to_le_bytes());
        }
        buf.extend_from_slice(payload);
        fs::write(path, buf).unwrap();
    }

    fn naive_sa_q(tape: &SymbolTape) -> Vec<u64> {
        let q = tape.index_order_tape();
        let n = q.len();
        let mut sa: Vec<usize> = (0..n).collect();
        sa.sort_by(|&a, &b| q[a..].cmp(&q[b..]));
        sa.into_iter().map(|v| v as u64).collect()
    }

    #[test]
    fn symbol_tape_boundary_policy_is_uniform_for_both_alphabets() {
        for alpha in [BYTE_ALPHABET, TOKEN_ALPHABET] {
            let s = vec![
                1,
                alpha.content_max,
                alpha.sep_id,
                alpha.sep_id,
                2,
                alpha.sep_id,
                alpha.term_id,
            ];
            let tape = SymbolTape::from_symbols(alpha, s.clone(), Some(&[2, 0, 1])).unwrap();
            assert_eq!(tape.doc_count, 3);
            assert_eq!(tape.token_count, 3);
            assert_eq!(tape.symbol_count, 7);
            assert_eq!(tape.separator_count, 3);
            assert_eq!(tape.global_terminator_count, 1);
            assert!(tape.rows[1].empty);
            assert_eq!(tape.rows[1].content_start, tape.rows[1].content_end);
            assert_eq!(tape.rows[2].token_first, 2);
            let bad = vec![1, alpha.sep_id, alpha.term_id, alpha.term_id];
            assert!(SymbolTape::from_symbols(alpha, bad, None).is_err());
            let bad = vec![alpha.term_id + 1, alpha.sep_id, alpha.term_id];
            assert!(SymbolTape::from_symbols(alpha, bad, None).is_err());
            let bad = vec![1, alpha.sep_id, alpha.term_id];
            assert!(SymbolTape::from_symbols(alpha, bad, Some(&[2])).is_err());
        }
    }

    #[test]
    fn global_index_is_generic_and_range_invariant_for_byte_and_token_alphabets() {
        for alpha in [BYTE_ALPHABET, TOKEN_ALPHABET] {
            let s = vec![
                1,
                2,
                3,
                1,
                alpha.sep_id,
                alpha.sep_id,
                2,
                1,
                2,
                alpha.sep_id,
                alpha.term_id,
            ];
            let tape =
                SymbolTape::from_symbols(alpha, s, Some(&[4, 0, 3])).unwrap();
            let sa_q = naive_sa_q(&tape);
            let d0 = tempfile::tempdir().unwrap();
            let d1 = tempfile::tempdir().unwrap();
            let whole = build_global_index(&tape, &sa_q, 0, d0.path()).unwrap();
            let split = build_global_index(&tape, &sa_q, 2, d1.path()).unwrap();
            assert_eq!(whole.range_count, 0);
            assert!(split.range_count > 1);
            assert_eq!(whole.c_table, split.c_table);
            // Range-size invariance: identical wavelet member and SA samples.
            let w0 = fs::read(&whole.wavelet.path).unwrap();
            let w1 = fs::read(&split.wavelet.path).unwrap();
            assert_eq!(w0, w1);
            let s0 = fs::read(&whole.samples.path).unwrap();
            let s1 = fs::read(&split.samples.path).unwrap();
            assert_eq!(s0, s1);
            assert_eq!(whole.bwt_sha256, split.bwt_sha256);
            // The streamed wavelet member is byte-identical to the independent
            // in-memory reference build over the same BWT.
            let q = tape.load_q_symbols().unwrap();
            let n = tape.symbol_count;
            let mut bwt = vec![0u32; n as usize];
            for r in 0..n {
                let p = sa_q[r as usize];
                let prev = if p == 0 { n - 1 } else { p - 1 };
                bwt[r as usize] = q[prev as usize];
            }
            let reference = WaveletGlobal::build(&bwt, alpha, &[(0, n)]).unwrap().0;
            assert_eq!(reference.to_member(), w0);
            assert_eq!(
                whole.c_table[alpha.term_id as usize + 1]
                    - whole.c_table[alpha.term_id as usize],
                1
            );
            assert_eq!(
                whole.c_table[alpha.sep_id as usize + 1]
                    - whole.c_table[alpha.sep_id as usize],
                3
            );
            assert!(split.ranges.iter().all(|r| r.global_base == r.global_row_start));
            // SA samples member rows = (p+1) mod N every 64th rank.
            let expect_samples: Vec<u64> = (0..((n + 63) / 64) as usize)
                .map(|k| (sa_q[k * 64] + 1) % n)
                .collect();
            let mut raw = s0[32..].chunks_exact(8).map(|c| u64::from_le_bytes(c.try_into().unwrap())).collect::<Vec<u64>>();
            raw.truncate(expect_samples.len());
            assert_eq!(raw, expect_samples);
            if alpha.sigma == TOKEN_ALPHABET.sigma {
                // The XSTK2 member reader pins the 17-level token header.
                let loaded = WaveletGlobal::from_member(&w0, alpha).unwrap();
                let mut steps = 0u64;
                let hist = loaded.histogram(0, n, &mut steps);
                for sym in 0..=alpha.term_id {
                    let count = hist.get(&sym).copied().unwrap_or(0);
                    assert_eq!(
                        whole.c_table[sym as usize + 1] - whole.c_table[sym as usize],
                        count
                    );
                }
            }
        }
    }

    #[test]
    fn wavelet_from_file_region_matches_member_bytes() {
        let alpha = TOKEN_ALPHABET;
        let s = vec![
            1, 2, 3, 1, alpha.sep_id, alpha.sep_id, 2, 1, 2, alpha.sep_id, alpha.term_id,
        ];
        let tape = SymbolTape::from_symbols(alpha, s, Some(&[4, 0, 3])).unwrap();
        let sa_q = naive_sa_q(&tape);
        let dir = tempfile::tempdir().unwrap();
        let build = build_global_index(&tape, &sa_q, 0, dir.path()).unwrap();
        let member = fs::read(&build.wavelet.path).unwrap();
        let path = dir.path().join("wavelet.bin");
        std::fs::write(&path, &member).unwrap();
        let f = File::open(&path).unwrap();
        // The streaming reader parses the same bytes into the one retained copy.
        let streamed = WaveletGlobal::from_file_region(&f, 0, member.len() as u64, alpha).unwrap();
        assert_eq!(streamed.to_member(), member);
        // A short region is refused by name.
        let e = WaveletGlobal::from_file_region(&f, 0, member.len() as u64 - 1, alpha)
            .unwrap_err()
            .to_string();
        assert!(e.contains("TOKEN_INDEX_WAVELET_INVALID"), "{e}");
    }

    #[test]
    fn wavelet_count_ones_range_and_invariants_detect_corruption_exactly() {
        // Compare the word-popcount range counter with the naive per-bit
        // definition over full blocks plus a partial final block.
        let n = 1100u64;
        let nbytes = ((n + 7) / 8) as usize;
        let padded = ((nbytes + 7) / 8) * 8;
        let mut packed = vec![0u8; padded];
        let mut x = 0x1234_5678_9abc_def0u64;
        for p in 0..n {
            x ^= x << 13;
            x ^= x >> 7;
            x ^= x << 17;
            if x & 1 != 0 {
                packed[(p >> 3) as usize] |= 1u8 << (p & 7);
            }
        }
        for b in 0..((n + RANK_BLOCK - 1) / RANK_BLOCK) {
            let start = b * RANK_BLOCK;
            let end = (start + RANK_BLOCK).min(n);
            let mut naive = 0u64;
            for p in start..end {
                naive += u64::from((packed[(p >> 3) as usize] >> (p & 7)) & 1);
            }
            assert_eq!(WaveletGlobal::count_ones_range(&packed, start, end), naive);
        }
        // A valid wavelet passes validation; a corrupted rank block or a
        // nonzero padding bit beyond n is still detected.
        let bwt: Vec<u32> = (0..n)
            .map(|i| {
                let v = (i * 7 + i / 11) % 1000;
                if (i % 13) == 0 {
                    TOKEN_ALPHABET.sep_id
                } else {
                    v as u32
                }
            })
            .collect();
        let mut w = WaveletGlobal::build(&bwt, TOKEN_ALPHABET, &[(0, n)])
            .unwrap()
            .0;
        let (mut bad, mut checks) = (0u64, 0u64);
        w.validate_invariants(&mut bad, &mut checks).unwrap();
        assert_eq!(bad, 0);
        assert_eq!(checks, w.nblocks * u64::from(w.levels));
        let saved = w.rb[0][1];
        w.rb[0][1] = saved + 1;
        w.validate_invariants(&mut bad, &mut checks).unwrap();
        assert!(bad > 0);
        w.rb[0][1] = saved;
        let last = (n / 8) as usize;
        assert_ne!(n % 8, 0);
        w.packed[0][last] |= 0x80;
        w.validate_invariants(&mut bad, &mut checks).unwrap();
        assert!(bad > 0);
    }

    #[test]
    fn pfp_stage_projections_are_declared_and_never_refuse() {
        // The streaming decode keeps the fixed 4 GiB ambiguous-tail resident
        // credit plus bounded controls live; the declared S2 workspace stays
        // the 32 GiB projection for every tape, including 100 GB.
        for n in [835_804u64, 24_270_243, 2_455_979_819, 24_559_852_098] {
            let workspace = pfp_naming_workspace_bytes(n);
            assert_eq!(workspace, S2_RSS_CREDIT);
            assert!(
                TAIL_RESIDENT_CREDIT_BYTES + PFP_FIXED_CONTROL_BYTES <= workspace,
                "n={n}"
            );
        }
        // The parse scratch projection still includes the declared 24 GB tail
        // projection term for every tape.
        assert!(pfp_parse_scratch_bytes(835_804) >= TAIL_SCRATCH_CEILING_BYTES);
        let scratch = pfp_parse_scratch_bytes(2_455_979_819);
        assert!(scratch >= TAIL_SCRATCH_CEILING_BYTES);
        assert_eq!(pfp_stage_budgets(2_455_979_819), (S2_RSS_CREDIT, scratch));
    }

    #[test]
    fn pfp_stage_projections_above_retired_caps_still_admit() {
        // No symbol count pushes the stage projection past a fixed refusal cap;
        // projections are telemetry and the cgroup/RLIMIT controls plus the S0
        // physical disk fit are the only limits.
        assert_eq!(pfp_naming_workspace_bytes(u64::MAX), S2_RSS_CREDIT);
        let scratch = pfp_parse_scratch_bytes(u64::MAX);
        assert!(scratch >= TAIL_SCRATCH_CEILING_BYTES);
        let (workspace, budgets_scratch) = pfp_stage_budgets(u64::MAX);
        assert_eq!(workspace, S2_RSS_CREDIT);
        assert_eq!(budgets_scratch, scratch);
    }

    fn expected_bwt_samples(tape: &SymbolTape, sa: &[u64]) -> (Vec<u32>, Vec<u64>) {
        let q = tape.index_order_tape();
        let n = q.len() as u64;
        let bwt = sa
            .iter()
            .map(|&p| q[if p == 0 { n as usize - 1 } else { p as usize - 1 }])
            .collect();
        let samples = (0..((n + 63) / 64))
            .map(|k| (sa[(k * 64) as usize] + 1) % n)
            .collect();
        (bwt, samples)
    }

    #[test]
    fn streaming_expansion_matches_naive_order_in_memory_and_external() {
        let alpha = TOKEN_ALPHABET;
        let s = vec![
            1, 2, 3, 1, 2, 3, alpha.sep_id, alpha.sep_id, 1, 2, 3, 1, 2, 3, alpha.sep_id,
            2, 1, 2, 1, alpha.sep_id, alpha.term_id,
        ];
        let tape = SymbolTape::from_symbols(alpha, s, Some(&[6, 0, 6, 4])).unwrap();
        let scratch_ref = tempfile::tempdir().unwrap();
        let (l1r, levelsr) = run_pfp_chain(&tape, scratch_ref.path(), 1).unwrap();
        let (expected, _) = expand_owned_offsets(&tape, &l1r, levelsr, 1).unwrap();
        let (exp_bwt, exp_samples) = expected_bwt_samples(&tape, &expected);
        for workers in [2usize, 3] {
        for leaf_max in [POSITION_LEAF_MAX, 8u64, 4u64, 2u64] {
            let scratch = tempfile::tempdir().unwrap();
            let (l1, levels) = run_pfp_chain(&tape, scratch.path(), 1).unwrap();
            let order = expand_streaming_impl(&tape, &l1, levels, workers, scratch.path(), leaf_max).unwrap();
            for name in ["parse.u64", "typemeta", "inverse"] {
                assert!(
                    !l1.join(name).exists(),
                    "S3-LAYERFLAT prelude must retire PFP L1 scratch {name}"
                );
            }
            let mut got_bwt = Vec::new();
            order.bwt.for_each_block(1024, |_, syms| {
                got_bwt.extend_from_slice(syms);
                Ok(())
            }).unwrap();
            assert_eq!(got_bwt, exp_bwt, "bwt mismatch leaf_max={leaf_max}");
            let sb = fs::read(&order.samples.path).unwrap();
            assert_eq!(&sb[0..8], b"XGSA3\0\0\0");
            assert_eq!(u64::from_le_bytes(sb[16..24].try_into().unwrap()), tape.symbol_count);
            let got_samples: Vec<u64> = sb[32..]
                .chunks_exact(8)
                .map(|c| u64::from_le_bytes(c.try_into().unwrap()))
                .collect();
            assert_eq!(got_samples, exp_samples, "samples mismatch leaf_max={leaf_max}");
            assert_eq!(order.bwt_sha256, {
                let mut b = Vec::new();
                for s in &exp_bwt { b.extend_from_slice(&s.to_le_bytes()); }
                <[u8; 32]>::from(Sha256::digest(&b))
            });
        }
        }
    }

    fn synthetic_s3_ctx_with(
        dir: &Path,
        q: Vec<u32>,
        n: u64,
        occ_start: Vec<u64>,
        succ: Vec<u64>,
        leaf_max: u64,
    ) -> S3Ctx {
        let m = (occ_start.len() - 1) as u64;
        assert_eq!(succ.len() as u64, m);
        let terminal_occ = m - 1;
        let nb = n.div_ceil(S3_OCC_BLOCK);
        let mut block_occ = vec![0u64; nb as usize];
        let mut o = 0u64;
        for b in 0..nb {
            let p = b * S3_OCC_BLOCK;
            while o + 1 <= m && occ_start[(o + 1) as usize] <= p {
                o += 1;
            }
            block_occ[b as usize] = o;
        }
        let workdir = dir.join("runs");
        fs::create_dir_all(&workdir).unwrap();
        let occ = OccIndex { occ_start, m, terminal_occ, block_occ, nb };
        S3Ctx {
            n,
            m,
            sigma: TOKEN_ALPHABET.sigma,
            workers: 1,
            terminal_occ,
            q: QSource::Mem(q),
            occ,
            succ,
            workdir,
            leaf_max,
            next_run_id: std::sync::atomic::AtomicU64::new(1),
            projection: RecordProjection::XSTK3_MINIMAL,
            terminal_code: TOKEN_ALPHABET.term_id,
            lcp_calls: AtomicU64::new(0),
            lcp_bytes: AtomicU64::new(0),
        }
    }

    #[test]
    fn flat_partition_forced_small_fanout_and_record_grain_matches_reference() {
        // Forced tiny partition fanout (P=2/4) and tiny in-partition record
        // grain exercise the bounded-fanout dense-id split and the
        // direct single-parent p-block child-shard path on the same exact
        // reference output.
        let alpha = TOKEN_ALPHABET;
        let mut s: Vec<u32> = Vec::new();
        for round in 0..4u32 {
            for h in 1..=40u32 {
                s.push(h * 256 + ((round * 7 + h) % 200));
            }
            s.push(alpha.sep_id);
        }
        s.push(alpha.term_id);
        let docs: Vec<u32> = vec![40; 4];
        let tape = SymbolTape::from_symbols(alpha, s, Some(&docs)).unwrap();
        let scratch_ref = tempfile::tempdir().unwrap();
        let (l1r, levelsr) = run_pfp_chain(&tape, scratch_ref.path(), 1).unwrap();
        let (expected, _) = expand_owned_offsets(&tape, &l1r, levelsr, 1).unwrap();
        let (exp_bwt, exp_samples) = expected_bwt_samples(&tape, &expected);
        let exp_digest: [u8; 32] = <[u8; 32]>::from(Sha256::digest(
            exp_bwt.iter().flat_map(|s| s.to_le_bytes()).collect::<Vec<u8>>(),
        ));
        let opts = [
            FlatOpts { part_bits: 1, part_max_rec: 4, single_parent_rec: 4 },
            FlatOpts { part_bits: 2, part_max_rec: 8, single_parent_rec: 3 },
            FlatOpts { part_bits: 1, part_max_rec: 64, single_parent_rec: u64::MAX },
        ];
        for &o in &opts {
            for leaf_max in [2u64, 3, 8] {
                let scratch = tempfile::tempdir().unwrap();
                let (l1, levels) = run_pfp_chain(&tape, scratch.path(), 1).unwrap();
                let order = expand_streaming_impl_with_opts(
                    &tape,
                    &l1,
                    levels,
                    1,
                    scratch.path(),
                    leaf_max,
                    &CAP_PROFILE_DEFAULT,
                    o,
                )
                .unwrap();
                let mut got_bwt = Vec::new();
                order
                    .bwt
                    .for_each_block(1024, |_, syms| {
                        got_bwt.extend_from_slice(syms);
                        Ok(())
                    })
                    .unwrap();
                assert_eq!(got_bwt, exp_bwt, "bwt mismatch opts={o:?} leaf_max={leaf_max}");
                let sb = fs::read(&order.samples.path).unwrap();
                let got_samples: Vec<u64> = sb[32..]
                    .chunks_exact(8)
                    .map(|c| u64::from_le_bytes(c.try_into().unwrap()))
                    .collect();
                assert_eq!(
                    got_samples, exp_samples,
                    "samples mismatch opts={o:?} leaf_max={leaf_max}"
                );
                assert_eq!(order.bwt_sha256, exp_digest);
            }
        }
    }

    #[test]
    fn flat_parallel_partition_blocks_match_serial_exact() {
        // Multiple contiguous worker blocks process independent dense-id
        // partition ranges; dense child ids, layer spool bases and the final
        // rank order must match the single-block exact reference bit-for-bit.
        let alpha = TOKEN_ALPHABET;
        let mut s: Vec<u32> = Vec::new();
        for round in 0..5u32 {
            for h in 1..=48u32 {
                s.push(h * 256 + ((round * 13 + h * 7) % 240));
            }
            s.push(alpha.sep_id);
        }
        s.push(alpha.term_id);
        let docs: Vec<u32> = vec![48; 5];
        let tape = SymbolTape::from_symbols(alpha, s, Some(&docs)).unwrap();
        let scratch_ref = tempfile::tempdir().unwrap();
        let (l1r, levelsr) = run_pfp_chain(&tape, scratch_ref.path(), 1).unwrap();
        let (expected, _) = expand_owned_offsets(&tape, &l1r, levelsr, 1).unwrap();
        let (exp_bwt, exp_samples) = expected_bwt_samples(&tape, &expected);
        let exp_digest: [u8; 32] = <[u8; 32]>::from(Sha256::digest(
            exp_bwt.iter().flat_map(|s| s.to_le_bytes()).collect::<Vec<u8>>(),
        ));
        let opts = [
            FlatOpts { part_bits: 2, part_max_rec: 4, single_parent_rec: 3 },
            FlatOpts { part_bits: 3, part_max_rec: 8, single_parent_rec: 4 },
        ];
        for &o in &opts {
            for leaf_max in [2u64, 3, 8] {
                let mut reference: Option<(Vec<u32>, Vec<u64>, [u8; 32])> = None;
                for workers in [1usize, 2, 4, 16] {
                    let scratch = tempfile::tempdir().unwrap();
                    let (l1, levels) = run_pfp_chain(&tape, scratch.path(), 1).unwrap();
                    let order = expand_streaming_impl_with_opts(
                        &tape,
                        &l1,
                        levels,
                        workers,
                        scratch.path(),
                        leaf_max,
                        &CAP_PROFILE_DEFAULT,
                        o,
                    )
                    .unwrap();
                    let mut got_bwt = Vec::new();
                    order
                        .bwt
                        .for_each_block(1024, |_, syms| {
                            got_bwt.extend_from_slice(syms);
                            Ok(())
                        })
                        .unwrap();
                    assert_eq!(
                        got_bwt, exp_bwt,
                        "parallel bwt mismatch opts={o:?} leaf_max={leaf_max} workers={workers}"
                    );
                    let sb = fs::read(&order.samples.path).unwrap();
                    let got_samples: Vec<u64> = sb[32..]
                        .chunks_exact(8)
                        .map(|c| u64::from_le_bytes(c.try_into().unwrap()))
                        .collect();
                    assert_eq!(
                        got_samples, exp_samples,
                        "parallel samples mismatch opts={o:?} leaf_max={leaf_max} workers={workers}"
                    );
                    assert_eq!(order.bwt_sha256, exp_digest);
                    if let Some((ref_bwt, ref_samples, ref_digest)) = &reference {
                        assert_eq!(&got_bwt, ref_bwt);
                        assert_eq!(&got_samples, ref_samples);
                        assert_eq!(&order.bwt_sha256, ref_digest);
                    } else {
                        reference = Some((got_bwt, got_samples, order.bwt_sha256));
                    }
                }
            }
        }
    }


    #[test]
    fn flat_fused_phase_tiny_fanout_mixed_kinds_workers_one_two_four_sixteen_exact() {
        // Tiny partition/record grains force dense-id splits and single-parent
        // bucket segments; high-digit-spread tokens produce mixed Normal/Eof
        // child kinds with many empty buckets.  All worker counts must match
        // the owned-offset reference in exact BWT/sample/digest order.
        let alpha = TOKEN_ALPHABET;
        let mut s: Vec<u32> = Vec::new();
        for round in 0..3u32 {
            for h in 1..=24u32 {
                s.push(h * 256 + ((round * 11 + h * 3) % 180));
            }
            s.push(alpha.sep_id);
        }
        s.push(alpha.term_id);
        let docs: Vec<u32> = vec![24; 3];
        let tape = SymbolTape::from_symbols(alpha, s, Some(&docs)).unwrap();
        let scratch_ref = tempfile::tempdir().unwrap();
        let (l1r, levelsr) = run_pfp_chain(&tape, scratch_ref.path(), 1).unwrap();
        let (expected, _) = expand_owned_offsets(&tape, &l1r, levelsr, 1).unwrap();
        let (exp_bwt, exp_samples) = expected_bwt_samples(&tape, &expected);
        let exp_digest: [u8; 32] = <[u8; 32]>::from(Sha256::digest(
            exp_bwt.iter().flat_map(|s| s.to_le_bytes()).collect::<Vec<u8>>(),
        ));
        let opts = FlatOpts {
            part_bits: 2,
            part_max_rec: 4,
            single_parent_rec: 3,
        };
        let mut reference: Option<(Vec<u32>, Vec<u64>, [u8; 32])> = None;
        for workers in [1usize, 2, 4, 16] {
            let scratch = tempfile::tempdir().unwrap();
            let (l1, levels) = run_pfp_chain(&tape, scratch.path(), 1).unwrap();
            let order = expand_streaming_impl_with_opts(
                &tape,
                &l1,
                levels,
                workers,
                scratch.path(),
                3,
                &CAP_PROFILE_DEFAULT,
                opts,
            )
            .unwrap();
            let mut got_bwt = Vec::new();
            order
                .bwt
                .for_each_block(1024, |_, syms| {
                    got_bwt.extend_from_slice(syms);
                    Ok(())
                })
                .unwrap();
            assert_eq!(got_bwt, exp_bwt, "bwt mismatch workers={workers}");
            let sb = fs::read(&order.samples.path).unwrap();
            let got_samples: Vec<u64> = sb[32..]
                .chunks_exact(8)
                .map(|c| u64::from_le_bytes(c.try_into().unwrap()))
                .collect();
            assert_eq!(got_samples, exp_samples, "samples mismatch workers={workers}");
            assert_eq!(order.bwt_sha256, exp_digest);
            if let Some((rb, rs, rd)) = &reference {
                assert_eq!(&got_bwt, rb);
                assert_eq!(&got_samples, rs);
                assert_eq!(&order.bwt_sha256, rd);
            } else {
                reference = Some((got_bwt, got_samples, order.bwt_sha256));
            }
        }
    }

    #[test]
    fn flat_desc_extent_boundaries_and_multi_spool_rank_merge_exact() {
        // Descriptor extents are concatenated in dense-id block order: a block
        // reader opened at an extent boundary must see the exact base gaps and
        // prior group end from the previous block.
        let dir = tempfile::tempdir().unwrap();
        let ctx = synthetic_s3_ctx_with(dir.path(), vec![], 0, vec![0], vec![], 4);
        let kind = RunKind::Normal { depth: 0 };
        let mut cw0 = FlatChildWriter::open(
            kind.clone(),
            ctx.next_seg_path("fn"),
            ctx.next_seg_path("fd"),
            0,
            0,
            2,
            13,
        )
        .unwrap();
        assert_eq!(cw0.alloc_group(10, 2).unwrap(), 0);
        assert_eq!(cw0.alloc_group(12, 1).unwrap(), 1);
        // Descriptor geometry fixture: credit the allocated records without
        // writing a payload; production writers satisfy the same exact count.
        cw0.note_external_records(3).unwrap();
        let e0 = cw0.finish().unwrap();
        let e0_desc = e0.desc_path.clone().unwrap();
        let size0 = fs::metadata(&e0_desc).unwrap().len();
        let mut cw1 = FlatChildWriter::open(
            kind.clone(),
            ctx.next_seg_path("fn"),
            ctx.next_seg_path("fd"),
            2,
            13,
            2,
            24,
        )
        .unwrap();
        assert_eq!(cw1.alloc_group(20, 3).unwrap(), 2);
        assert_eq!(cw1.alloc_group(23, 1).unwrap(), 3);
        cw1.note_external_records(4).unwrap();
        let e1 = cw1.finish().unwrap();
        let e1_desc = e1.desc_path.clone().unwrap();
        let layer = FlatActiveLayer {
            kind: kind.clone(),
            groups: 4,
            records: 7,
            pay_exts: vec![e0.pay_path, e1.pay_path],
            desc_exts: vec![e0_desc, e1_desc],
            desc_ranges: vec![
                FlatDescExtRange {
                    gid_start: 0,
                    groups: 2,
                    prev_end: 0,
                    first_base: None,
                },
                FlatDescExtRange {
                    gid_start: 2,
                    groups: 2,
                    prev_end: 13,
                    first_base: None,
                },
            ],
            shards: Vec::new(),
        };
        let idx = flat_scan_desc_partitions(&layer, 2, 1, 4).unwrap();
        assert_eq!(idx.offs[0], 0);
        assert_eq!(idx.prev_ends[0], 0);
        assert_eq!(idx.offs[1], size0);
        assert_eq!(idx.prev_ends[1], 13);
        let mut rd0 = FlatDescReader::open_at(&layer, idx.offs[0], idx.prev_ends[0], 0, 2).unwrap();
        assert_eq!(rd0.next_for_gid(0).unwrap(), (10, 2));
        assert_eq!(rd0.next_for_gid(1).unwrap(), (12, 1));
        rd0.finish().unwrap();
        let mut rd1 = FlatDescReader::open_at(&layer, idx.offs[1], idx.prev_ends[1], 2, 4).unwrap();
        assert_eq!(rd1.next_for_gid(2).unwrap(), (20, 3));
        assert_eq!(rd1.next_for_gid(3).unwrap(), (23, 1));
        rd1.finish().unwrap();
        layer.remove_files();

        // Two rank-ordered spool fragments with interleaved bases merge into
        // one exact global rank order with SA samples at the stride ranks.
        let dir2 = tempfile::tempdir().unwrap();
        let mctx = synthetic_s3_ctx_with(dir2.path(), vec![], 6, vec![0], vec![], 4);
        let sym_bits = flat_spool_sym_bits(mctx.sigma);
        let mut sa = FlatLayerSpool::new(&mctx, sym_bits).unwrap();
        sa.append_run(0, 1, &[1], &[5]).unwrap();
        sa.append_run(4, 2, &[5, 6], &[]).unwrap();
        let ia = sa.finish().unwrap().unwrap();
        let mut sb = FlatLayerSpool::new(&mctx, sym_bits).unwrap();
        sb.append_run(1, 3, &[2, 3, 4], &[]).unwrap();
        let ib = sb.finish().unwrap().unwrap();
        let bwt_path = dir2.path().join("bwt.pak");
        let samp_path = dir2.path().join("samp.bin");
        let samp_f = OpenOptions::new()
            .create(true)
            .truncate(true)
            .read(true)
            .write(true)
            .open(&samp_path)
            .unwrap();
        let mut samples_writer = BlockWriter::new(samp_f, 0, 1024);
        let mut bwt_writer =
            PackedTape::create(&bwt_path, u64::from(TOKEN_ALPHABET.sigma), 3, 7).unwrap();
        let mut counts = vec![0u64; TOKEN_ALPHABET.sigma as usize];
        let mut hasher = Sha256::new();
        let mut hash_buf = Vec::new();
        flat_emit_spools_serial(
            &mctx,
            &[ia, ib],
            &mut bwt_writer,
            &mut samples_writer,
            &mut counts,
            &mut hasher,
            &mut hash_buf,
        )
        .unwrap();
        samples_writer.flush().unwrap();
        let mut expect_hash = Vec::new();
        for s in [1u32, 2, 3, 4, 5, 6] {
            expect_hash.extend_from_slice(&s.to_le_bytes());
            assert_eq!(counts[s as usize], 1);
        }
        assert_eq!(hash_buf, expect_hash);
        let samp_bytes = fs::read(&samp_path).unwrap();
        assert_eq!(samp_bytes, 5u64.to_le_bytes().to_vec());
    }

    #[test]
    fn flat_deep_sweep_long_prefix_residual_matches_reference() {
        // Periodic token tapes produce long PFP owned windows (>64 symbols), so
        // the flat MSD sweep runs past PREFIX_CUTOFF=64 and resolves the
        // residual groups with the exact comparator; output must still match
        // the owned-offset reference bit-for-bit.
        let alpha = TOKEN_ALPHABET;
        let patterns: Vec<Vec<u32>> = vec![
            (0..300u32).map(|i| 1 + (i % 2)).collect(),
            (0..360u32).map(|i| 1 + (i % 3)).collect(),
            (0..320u32).map(|i| 1 + ((i * 7 + i / 11) % 4)).collect(),
        ];
        let mut saw_deep = false;
        for pat in &patterns {
            let mut s = pat.clone();
            s.push(alpha.sep_id);
            s.push(alpha.term_id);
            let tape = SymbolTape::from_symbols(alpha, s, Some(&[pat.len() as u32])).unwrap();
            let scratch_ref = tempfile::tempdir().unwrap();
            let (l1r, levelsr) = run_pfp_chain(&tape, scratch_ref.path(), 1).unwrap();
            let mut max_wl = 0u64;
            {
                let ids = IdsView::open(&l1r.join("parse.u64")).unwrap();
                let ty = TypeView::open(&l1r.join("typemeta")).unwrap();
                let (occ, _) = OccIndex::build(tape.symbol_count, &ids, &ty).unwrap();
                for p in 0..tape.symbol_count {
                    let o = occ.occ_of(p);
                    max_wl = max_wl.max(occ.win_len(p, o));
                }
            }
            if max_wl > PREFIX_CUTOFF {
                saw_deep = true;
            }
            let (expected, _) = expand_owned_offsets(&tape, &l1r, levelsr, 1).unwrap();
            let (exp_bwt, exp_samples) = expected_bwt_samples(&tape, &expected);
            let exp_digest: [u8; 32] = <[u8; 32]>::from(Sha256::digest(
                exp_bwt.iter().flat_map(|s| s.to_le_bytes()).collect::<Vec<u8>>(),
            ));
            for opts in [
                FlatOpts::default(),
                FlatOpts { part_bits: 1, part_max_rec: 8, single_parent_rec: 4 },
            ] {
                let scratch = tempfile::tempdir().unwrap();
                let (l1, levels) = run_pfp_chain(&tape, scratch.path(), 1).unwrap();
                let order = expand_streaming_impl_with_opts(
                    &tape,
                    &l1,
                    levels,
                    1,
                    scratch.path(),
                    2,
                    &CAP_PROFILE_DEFAULT,
                    opts,
                )
                .unwrap();
                let mut got_bwt = Vec::new();
                order
                    .bwt
                    .for_each_block(1024, |_, syms| {
                        got_bwt.extend_from_slice(syms);
                        Ok(())
                    })
                    .unwrap();
                assert_eq!(got_bwt, exp_bwt, "deep bwt mismatch opts={opts:?} max_wl={max_wl}");
                let sb = fs::read(&order.samples.path).unwrap();
                let got_samples: Vec<u64> = sb[32..]
                    .chunks_exact(8)
                    .map(|c| u64::from_le_bytes(c.try_into().unwrap()))
                    .collect();
                assert_eq!(got_samples, exp_samples, "deep samples mismatch opts={opts:?}");
                assert_eq!(order.bwt_sha256, exp_digest);
            }
        }
        assert!(
            saw_deep,
            "periodic tape patterns did not reach win_len > PREFIX_CUTOFF=64"
        );
    }

    #[test]
    fn flat_group_order_matches_exact_gid_bucket_p_comparison() {
        // p-ordered route records are grouped linearly by gid then bucket; the
        // result must be byte-for-byte the (gid, bucket, p) comparison order.
        let lo = 100u64;
        let ng = 37u64;
        let hi = lo + ng;
        let nbuckets = 17usize;
        let mut recs = Vec::new();
        let mut p = 0u64;
        for i in 0..512u64 {
            p += 1 + (i % 5);
            let gid = lo + ((i * 11 + i / 7) % ng);
            let bucket = (i * 7 + i / 3) % nbuckets as u64;
            recs.push(FlatRouteRec::new(p, gid, (i % 100_280) as u32, bucket as usize).unwrap());
        }
        // Make every dense gid present while keeping strict p order.
        for gi in 0..ng {
            if !recs.iter().any(|r| r.gid == lo + gi) {
                recs.push(
                    FlatRouteRec::new(p, lo + gi, 1, (gi % nbuckets as u64) as usize).unwrap(),
                );
                p += 1;
            }
        }
        let order = flat_group_order(&recs, lo, hi, nbuckets).unwrap();
        let mut expect: Vec<u32> = (0..recs.len() as u32).collect();
        expect.sort_unstable_by_key(|&i| {
            let r = recs[i as usize];
            (r.gid, r.bucket(), r.p)
        });
        assert_eq!(order, expect);
        for w in order.windows(2) {
            let a = recs[w[0] as usize];
            let b = recs[w[1] as usize];
            let ka = (a.gid, a.bucket(), a.p);
            let kb = (b.gid, b.bucket(), b.p);
            assert!(ka < kb, "group order not exact: {ka:?} !< {kb:?}");
        }
        // Non-ascending p input is refused by name.
        let mut bad = recs.clone();
        bad.swap(0, 1);
        let e = flat_group_order(&bad, lo, hi, nbuckets).unwrap_err().to_string();
        assert!(e.contains("positions are not ascending"), "{e}");
        // A missing dense gid in the loaded range is refused by name.
        let mut missing = recs.clone();
        for r in missing.iter_mut() {
            if r.gid == lo + 5 {
                r.gid = lo + 6;
            }
        }
        let e = flat_group_order(&missing, lo, hi, nbuckets)
            .unwrap_err()
            .to_string();
        assert!(e.contains("missing dense parent group"), "{e}");
    }

    #[test]
    fn flat_group_order_single_gid_and_one_record_per_gid() {
        let nbuckets = 9usize;
        // One gid with many records and unordered buckets.
        let mut recs = Vec::new();
        let mut p = 0u64;
        for i in 0..64u64 {
            p += 1 + (i % 3);
            recs.push(
                FlatRouteRec::new(p, 7, 2, ((i * 5 + 1) % nbuckets as u64) as usize).unwrap(),
            );
        }
        let order = flat_group_order(&recs, 7, 8, nbuckets).unwrap();
        let mut expect: Vec<u32> = (0..recs.len() as u32).collect();
        expect.sort_unstable_by_key(|&i| {
            let r = recs[i as usize];
            (r.gid, r.bucket(), r.p)
        });
        assert_eq!(order, expect);
        // One record per gid in scrambled gid order; p stays ascending.
        let ng = 32u64;
        let lo = 10u64;
        let mut recs = Vec::new();
        for i in 0..ng {
            recs.push(
                FlatRouteRec::new(
                    i,
                    lo + ((i * 13) % ng),
                    3,
                    (i % nbuckets as u64) as usize,
                )
                .unwrap(),
            );
        }
        let order = flat_group_order(&recs, lo, lo + ng, nbuckets).unwrap();
        let mut expect: Vec<u32> = (0..recs.len() as u32).collect();
        expect.sort_unstable_by_key(|&i| {
            let r = recs[i as usize];
            (r.gid, r.bucket(), r.p)
        });
        assert_eq!(order, expect);
    }

    #[test]
    fn flat_chunk_frame_refuses_truncated_and_bad_length() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("bad.bin");
        let mut raw = vec![0u8; S3_FLAT_FILE_HDR as usize];
        raw[0..8].copy_from_slice(&S3_FLAT_FILE_MAGIC);
        let mut frame = Vec::new();
        frame.extend_from_slice(&0u64.to_le_bytes());
        frame.extend_from_slice(&100u32.to_le_bytes());
        frame.extend_from_slice(&[0u8; 4]);
        fs::write(&path, [&raw[..], &frame[..]].concat()).unwrap();
        let f = Arc::new(open_chunk_file(&path).unwrap());
        let layout = RouteRecLayout::new(&RunKind::Normal { depth: 0 }, 100_280, 0).unwrap();
        let mut rd = FlatRouteReader::new(
            f.clone(),
            S3_FLAT_FILE_HDR,
            1,
            0,
            layout,
            false,
        );
        let e = rd.next().unwrap_err().to_string();
        assert!(e.contains("truncated flat route chunk frame"), "{e}");
        // A zero/invalid frame length is refused by name.
        frame[8..12].copy_from_slice(&0u32.to_le_bytes());
        fs::write(&path, [&raw[..], &frame[..]].concat()).unwrap();
        let f = Arc::new(open_chunk_file(&path).unwrap());
        let mut rd = FlatRouteReader::new(
            f,
            S3_FLAT_FILE_HDR,
            1,
            0,
            layout,
            false,
        );
        let e = rd.next().unwrap_err().to_string();
        assert!(e.contains("bad flat route chunk length"), "{e}");
    }

    #[test]
    fn flat_block_local_descriptor_stitch_preserves_global_bases_and_gaps() {
        // Block-local writers allocate dense child gids from 0 and encode the
        // first descriptor entry as an absolute block base.  The post-layer
        // stitch supplies the global gid prefix and prior end; readers opened
        // at an extent start, mid-extent partition boundary and through the
        // full layer must all recover the exact global rank bases and gaps.
        let dir = tempfile::tempdir().unwrap();
        let ctx = synthetic_s3_ctx_with(dir.path(), vec![], 0, vec![0], vec![], 4);
        let kind = RunKind::Normal { depth: 0 };
        let mut cw0 = FlatChildWriter::open_block_local(
            kind.clone(),
            ctx.next_seg_path("fn"),
            ctx.next_seg_path("fd"),
        )
        .unwrap();
        assert_eq!(cw0.alloc_group(10, 2).unwrap(), 0);
        assert_eq!(cw0.alloc_group(13, 1).unwrap(), 1);
        assert_eq!(cw0.alloc_group(20, 2).unwrap(), 2);
        assert_eq!(cw0.alloc_group(25, 1).unwrap(), 3);
        // Descriptor geometry fixture: credit the allocated records without
        // writing a payload; production writers satisfy the same exact count.
        cw0.note_external_records(6).unwrap();
        let e0 = cw0.finish().unwrap();
        assert_eq!(e0.first_base, Some(10));
        assert_eq!(e0.groups, 4);
        assert_eq!(e0.last_end, 26);
        let e0_desc = e0.desc_path.clone().unwrap();
        let mut cw1 = FlatChildWriter::open_block_local(
            kind.clone(),
            ctx.next_seg_path("fn"),
            ctx.next_seg_path("fd"),
        )
        .unwrap();
        assert_eq!(cw1.alloc_group(30, 4).unwrap(), 0);
        assert_eq!(cw1.alloc_group(35, 2).unwrap(), 1);
        cw1.note_external_records(6).unwrap();
        let e1 = cw1.finish().unwrap();
        assert_eq!(e1.first_base, Some(30));
        assert_eq!(e1.groups, 2);
        assert_eq!(e1.last_end, 37);
        let e1_desc = e1.desc_path.clone().unwrap();
        let desc_vars = |p: &Path| -> Vec<u64> {
            let raw = fs::read(p).unwrap();
            let mut out = Vec::new();
            let mut at = 0usize;
            while at < raw.len() {
                let (v, used) = decode_varint_slice(&raw[at..]).unwrap();
                out.push(v);
                at += used;
            }
            out
        };
        assert_eq!(desc_vars(&e0_desc), vec![10, 2, 1, 1, 6, 2, 3, 1]);
        assert_eq!(desc_vars(&e1_desc), vec![30, 4, 1, 2]);
        let size0 = fs::metadata(&e0_desc).unwrap().len();
        let layer = FlatActiveLayer {
            kind: kind.clone(),
            groups: 6,
            records: 12,
            pay_exts: vec![e0.pay_path, e1.pay_path],
            desc_exts: vec![e0_desc, e1_desc],
            desc_ranges: vec![
                FlatDescExtRange {
                    gid_start: 0,
                    groups: 4,
                    prev_end: 0,
                    first_base: e0.first_base,
                },
                FlatDescExtRange {
                    gid_start: 4,
                    groups: 2,
                    prev_end: 26,
                    first_base: e1.first_base,
                },
            ],
            shards: Vec::new(),
        };
        // Shift 1 gives partition boundaries at gid 0, 2 (`mid-extent`) and
        // 4 (`extent start`).
        let idx = flat_scan_desc_partitions(&layer, 3, 1, 6).unwrap();
        assert_eq!(idx.offs[0], 0);
        assert_eq!(idx.prev_ends[0], 0);
        assert_eq!(idx.offs[1], 4);
        assert_eq!(idx.prev_ends[1], 14);
        assert_eq!(idx.offs[2], size0);
        assert_eq!(idx.prev_ends[2], 26);
        let mut rd0 = FlatDescReader::open_at(&layer, idx.offs[0], idx.prev_ends[0], 0, 2).unwrap();
        assert_eq!(rd0.next_for_gid(0).unwrap(), (10, 2));
        assert_eq!(rd0.next_for_gid(1).unwrap(), (13, 1));
        rd0.finish().unwrap();
        let mut rd1 = FlatDescReader::open_at(&layer, idx.offs[1], idx.prev_ends[1], 2, 4).unwrap();
        assert_eq!(rd1.next_for_gid(2).unwrap(), (20, 2));
        assert_eq!(rd1.next_for_gid(3).unwrap(), (25, 1));
        rd1.finish().unwrap();
        let mut rd2 = FlatDescReader::open_at(&layer, idx.offs[2], idx.prev_ends[2], 4, 6).unwrap();
        assert_eq!(rd2.next_for_gid(4).unwrap(), (30, 4));
        assert_eq!(rd2.next_for_gid(5).unwrap(), (35, 2));
        rd2.finish().unwrap();
        let mut all = FlatDescReader::open(&layer).unwrap();
        for (gid, expect) in [(0u64, (10u64, 2u64)), (1, (13, 1)), (2, (20, 2)), (3, (25, 1)), (4, (30, 4)), (5, (35, 2))] {
            assert_eq!(all.next_for_gid(gid).unwrap(), expect);
        }
        all.finish().unwrap();
        layer.remove_files();
    }

    #[test]
    fn flat_partition_p_stability_and_chunk_chain_roundtrip() {
        // Records appended in p order to each logical stream must decode back
        // in the same per-stream order across multiple chunk frames.
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("chunks.bin");
        let mut w = FlatChunkWriter::new(&path, 2, 64).unwrap();
        let kind = RunKind::Normal { depth: 0 };
        let layout = RouteRecLayout::new(&kind, 100_280, 16).unwrap();
        let mut expect: [Vec<(u64, u64, u32, u32)>; 2] = [Vec::new(), Vec::new()];
        let mut prev = [0u64; 2];
        for p in 0..400u64 {
            let s = ((p * 37 + 11) % 2) as usize;
            let gid = (p * 5 + 3) % 19;
            let bucket = if p % 3 == 0 { 100_280u32 } else { ((p * 3) % 7) as u32 };
            let sym = ((p * 13) % 100_280) as u32;
            let delta = p - prev[s];
            prev[s] = p;
            let mut buf = [0u8; 32];
            let n = encode_route_rec(&mut buf, layout, bucket, delta, gid, sym).unwrap();
            w.push(s, &buf[..n]).unwrap();
            expect[s].push((p, gid, bucket, sym));
        }
        let heads = w.finish().unwrap();
        let f = Arc::new(open_chunk_file(&path).unwrap());
        for s in 0..2 {
            let mut rd = FlatRouteReader::new(
                f.clone(),
                heads[s],
                expect[s].len() as u64,
                0,
                layout,
                true,
            );
            let mut got = Vec::new();
            while let Some(r) = rd.next().unwrap() {
                got.push((r.p, r.gid, r.bucket() as u32, r.prev_sym));
            }
            assert_eq!(got, expect[s], "stream {s} p-stability");
        }
    }

    #[test]
    fn flat_route_record_compact_fields_carry_prev_for_normal_and_eof() {
        // Normal uses the one-stage 17-bit symbol bucket (bucket_bits=17);
        // prev_sym (17 bits) and the dense gid stay bit-packed in the same
        // fixed fields, and the in-memory record remains exactly 24 B.
        let sigma = 100_280u32;
        assert_eq!(std::mem::size_of::<FlatRouteRec>(), 24);
        for (kind, gid_bits, expected_bytes, expected_fixed) in [
            (RunKind::Normal { depth: 2 }, 5usize, 6usize, 5usize),
            (RunKind::Normal { depth: 2 }, 0usize, 6usize, 5usize),
            (RunKind::Eof { stage: 1, depth: 2 }, 3usize, 5usize, 4usize),
        ] {
            let layout = RouteRecLayout::new(&kind, sigma, gid_bits).unwrap();
            assert_eq!(layout.prev_bits, 17);
            assert_eq!(layout.fixed_bytes(), expected_fixed);
            let mut buf = [0u8; 32];
            let gid_field = if gid_bits == 0 {
                0
            } else if gid_bits < 4 {
                3
            } else {
                13
            };
            let bucket = match kind {
                RunKind::Normal { .. } => 100_280u32,
                _ => 9u32,
            };
            let n = encode_route_rec(&mut buf, layout, bucket, 5, gid_field, 777).unwrap();
            assert_eq!(n, 1 + layout.fixed_bytes());
            assert_eq!(n, expected_bytes);
            let (rec, used) = decode_route_slice(&buf[..n], 64, layout, 10).unwrap();
            assert_eq!(used, n);
            assert_eq!(rec.p, 15);
            assert_eq!(rec.gid, 64 | gid_field);
            assert_eq!(rec.bucket(), bucket as usize);
            assert_eq!(rec.prev_sym, 777);
            assert!(rec.is_leaf());
        }
    }

    #[test]
    fn flat_one_stage_normal_radix_buckets_and_child_kinds_are_exact() {
        let sigma = TOKEN_ALPHABET.sigma;
        let normal = RunKind::Normal { depth: 3 };
        assert_eq!(layer_nbuckets(&normal, sigma).unwrap(), 1 + sigma as usize);
        assert_eq!(
            layer_nbuckets(&RunKind::Eof { stage: 0, depth: 3 }, sigma).unwrap(),
            256
        );
        assert_eq!(
            child_kind_of(&normal, 0, 5).unwrap(),
            RunKind::Eof { stage: 0, depth: 3 }
        );
        assert_eq!(
            child_kind_of(&normal, 1, 5).unwrap(),
            RunKind::Normal { depth: 4 }
        );
        assert_eq!(
            child_kind_of(&normal, sigma as usize, 5).unwrap(),
            RunKind::Normal { depth: 4 }
        );
        // Eof successor-byte stages and Emit semantics are unchanged.
        assert_eq!(
            child_kind_of(&RunKind::Eof { stage: 0, depth: 3 }, 17, 5).unwrap(),
            RunKind::Eof { stage: 1, depth: 3 }
        );
        assert_eq!(
            child_kind_of(&RunKind::Eof { stage: 4, depth: 3 }, 255, 5).unwrap(),
            RunKind::Emit { depth: 3 }
        );
        assert_eq!(flat_spool_sym_bits(sigma), 17);
        assert_eq!(flat_spool_sym_bits(100_279), 17);
        assert_eq!(flat_spool_sym_bits(256), 8);
    }

    #[test]
    fn flat_spool_17_bit_symbols_pack_continuously_and_roundtrip_exact() {
        let dir = tempfile::tempdir().unwrap();
        let n = 7u64;
        let ctx = synthetic_s3_ctx_with(
            dir.path(),
            vec![1u32; n as usize],
            n,
            vec![0, n],
            vec![0],
            4,
        );
        let sym_bits = flat_spool_sym_bits(ctx.sigma);
        assert_eq!(sym_bits, 17);
        let syms = [100_279u32, 0, 65_536, 1, 100_278, 65_535, 100_279];
        let mut spool = FlatLayerSpool::new(&ctx, sym_bits).unwrap();
        spool.append_run(0, 3, &syms[..3], &[5]).unwrap();
        spool.append_run(3, 4, &syms[3..], &[]).unwrap();
        let info = spool.finish().unwrap().unwrap();
        assert_eq!(info.sym_bits, 17);
        let raw = fs::read(&info.sym_path).unwrap();
        assert_eq!(raw.len(), (syms.len() * sym_bits).div_ceil(8));
        let mut expect = vec![0u8; raw.len()];
        for (i, &s) in syms.iter().enumerate() {
            for j in 0..sym_bits {
                if (s as u64 >> j) & 1 != 0 {
                    let bit = i * sym_bits + j;
                    expect[bit / 8] |= 1u8 << (bit % 8);
                }
            }
        }
        assert_eq!(raw, expect, "continuous 17-bit LSB-first spool layout");
        let mut rd = SpoolBitReader::new(BufFileReader::open(&info.sym_path, 1024).unwrap());
        let got: Vec<u32> = (0..syms.len())
            .map(|_| rd.read_symbol(sym_bits as u32).unwrap())
            .collect();
        assert_eq!(got, syms);
        let _ = fs::remove_file(&info.desc_path);
        let _ = fs::remove_file(&info.sym_path);
        let _ = fs::remove_file(&info.samp_path);
    }

    #[test]
    fn flat_layer_accounting_and_child_writer_writes_are_exact_without_bitmap() {
        assert!(flat_check_layer_accounting(10, 4, 6).is_ok());
        let e = flat_check_layer_accounting(10, 4, 5)
            .unwrap_err()
            .to_string();
        assert!(e.contains("layer leaf/active record accounting"), "{e}");
        let e = flat_check_layer_accounting(10, 4, 7)
            .unwrap_err()
            .to_string();
        assert!(e.contains("layer leaf/active record accounting"), "{e}");

        let dir = tempfile::tempdir().unwrap();
        let ctx = synthetic_s3_ctx_with(dir.path(), vec![], 4, vec![0, 4], vec![0], 4);
        let mut cw = FlatChildWriter::open(
            RunKind::Normal { depth: 0 },
            ctx.next_seg_path("fn"),
            ctx.next_seg_path("fd"),
            0,
            0,
            1,
            2,
        )
        .unwrap();
        assert_eq!(cw.alloc_group(0, 2).unwrap(), 0);
        cw.write_record(0, 0, 1).unwrap();
        let e = match cw.finish() {
            Ok(_) => panic!("expected active payload record count refusal"),
            Err(e) => e.to_string(),
        };
        assert!(e.contains("active child payload record count 1 != allocated 2"), "{e}");
    }

    #[test]
    fn s3_wide_bucket_single_parent_workspace_has_no_per_bucket_chunk_buffers() {
        let sigma = TOKEN_ALPHABET.sigma;
        assert_eq!(flat_single_parent_buckets(sigma), 100_281);
        let worker = flat_single_parent_worker_bytes(sigma, 16);
        assert!(worker < 8_000_000, "worker={worker}");
        assert!(worker >= 100_281 * 32);
        // The retired per-bucket scatter path charged one 64 KiB buffer per
        // bucket (~6.4 GiB per worker); the direct mapping charge is orders
        // of magnitude smaller.
        assert!(worker < 100_281 * 64 * 1024 / 100);
        assert_eq!(
            flat_single_parent_worker_bytes(sigma, 1),
            100_281 * 32 + 2 * 64 * 1024
        );
        assert_eq!(
            flat_single_parent_worker_bytes(sigma, 32),
            100_281 * 32 + 32 * 2 * 64 * 1024
        );
    }

    #[test]
    fn flat_route_sweep_carries_prev_for_normal_and_eof() {
        let n = 32u64;
        let q: Vec<u32> = (0..n)
            .map(|i| ((i * 29 + 7) % 900) as u32 + 1)
            .collect();
        for kind in [
            RunKind::Normal { depth: 0 },
            RunKind::Eof { stage: 0, depth: 2 },
        ] {
            let dir = tempfile::tempdir().unwrap();
            let ctx = synthetic_s3_ctx_with(dir.path(), q.clone(), n, vec![0, n], vec![0], 4);
            let gid_w = flat_gid_width(n);
            let pay_path = ctx.next_seg_path("fp");
            let mut pay: Vec<u8> = Vec::new();
            let mut prev_p = 0u64;
            for p in 0..n {
                let delta = if p == 0 { 0 } else { p - prev_p };
                let mut buf = [0u8; 24];
                let mut len = encode_varint_into(&mut buf, delta);
                len += put_packed(&mut buf[len..], 0, gid_w);
                pay.extend_from_slice(&buf[..len]);
                prev_p = p;
            }
            fs::write(&pay_path, &pay).unwrap();
            let layer = FlatActiveLayer {
                kind: kind.clone(),
                groups: 1,
                records: n,
                pay_exts: vec![pay_path],
                desc_exts: Vec::new(),
                desc_ranges: Vec::new(),
                shards: vec![FlatShard::File {
                    ext: 0,
                    off: 0,
                    len: pay.len() as u64,
                    count: n,
                    gid_lo: 0,
                    gid_hi: 1,
                    gid_base: 0,
                }],
            };
            let eng = FlatEngineState::new(&ctx, FlatOpts::default()).unwrap();
            let expected_counts = [n];
            let sweep = eng
                .route_sweep(&kind, &layer, 0, 1, &expected_counts, &[(0, 1)])
                .unwrap();
            let heads = sweep.heads;
            assert_eq!(sweep.counts[0], n);
            let file = Arc::new(open_chunk_file(&sweep.files[0]).unwrap());
            let layout = RouteRecLayout::new(&kind, ctx.sigma, 0).unwrap();
            let mut rd = FlatRouteReader::new(
                file,
                heads[0],
                sweep.counts[0],
                0,
                layout,
                false,
            );
            let mut p_seen = 0u64;
            while let Some(rec) = rd.next().unwrap() {
                assert_eq!(rec.p, p_seen);
                let expected_prev = q[((p_seen + n - 1) % n) as usize];
                assert_eq!(rec.prev_sym, expected_prev);
                p_seen += 1;
            }
            assert_eq!(p_seen, n);
        }
    }

    #[test]
    fn flat_parallel_route_sweep_blocks_match_exact_per_partition_streams() {
        // Multi-shard active layer whose dense-gid shard intervals straddle
        // contiguous route partition blocks: every partition stream must decode
        // to the exact expected route records in ascending p order with exact
        // delta continuity and exact encoded record bytes, for any worker block
        // split including the single-block case.
        let dir = tempfile::tempdir().unwrap();
        let n = 64u64;
        let q: Vec<u32> = (0..n)
            .map(|i| ((i * 37 + 11) % 1000) as u32 + 1)
            .collect();
        let kind = RunKind::Normal { depth: 0 };
        let (shift, parts) = flat_partition_geometry(8, 2);
        assert_eq!((shift, parts), (1, 4));
        let intervals = [(0u64, 3u64), (3, 6), (6, 8)];
        for workers in [1usize, 3, 4] {
            let ctx = {
                let mut c = synthetic_s3_ctx_with(
                    dir.path(),
                    q.clone(),
                    n,
                    vec![0, n],
                    vec![0],
                    4,
                );
                c.workers = workers;
                c
            };
            let gid_w = flat_gid_width(ctx.n);
            let nbuckets = layer_nbuckets(&kind, ctx.sigma).unwrap();
            let pay_path = ctx.next_seg_path("fp");
            let mut pay: Vec<u8> = Vec::new();
            let mut shards: Vec<FlatShard> = Vec::new();
            for &(glo, ghi) in &intervals {
                let off = pay.len() as u64;
                let mut count = 0u64;
                let mut prev_p = 0u64;
                let mut started = false;
                for p in 0..n {
                    let gid = p % 8;
                    if gid >= glo && gid < ghi {
                        let delta = if started { p - prev_p } else { p };
                        let mut buf = [0u8; 24];
                        let mut len = encode_varint_into(&mut buf, delta);
                        len += put_packed(&mut buf[len..], gid, gid_w);
                        pay.extend_from_slice(&buf[..len]);
                        prev_p = p;
                        started = true;
                        count += 1;
                    }
                }
                shards.push(FlatShard::File {
                    ext: 0,
                    off,
                    len: pay.len() as u64 - off,
                    count,
                    gid_lo: glo,
                    gid_hi: ghi,
                    gid_base: 0,
                });
            }
            fs::write(&pay_path, &pay).unwrap();
            let layer = FlatActiveLayer {
                kind: kind.clone(),
                groups: 8,
                records: n,
                pay_exts: vec![pay_path],
                desc_exts: Vec::new(),
                desc_ranges: Vec::new(),
                shards,
            };
            let layout = RouteRecLayout::new(&kind, ctx.sigma, shift as usize).unwrap();
            let mut expected: Vec<Vec<(u64, u64, u32, u32)>> = vec![Vec::new(); parts];
            let mut expected_raw: Vec<Vec<u8>> = vec![Vec::new(); parts];
            let mut part_prev = vec![0u64; parts];
            for p in 0..n {
                let gid = p % 8;
                let part = (gid >> shift) as usize;
                let bucket = 1usize + q[p as usize] as usize;
                assert!(bucket < nbuckets);
                let low = if shift == 0 { 0 } else { gid & ((1u64 << shift) - 1) };
                let delta = p - part_prev[part];
                part_prev[part] = p;
                let prev_sym = q[((p + n - 1) % n) as usize];
                let mut buf = [0u8; 32];
                let len = encode_route_rec(
                    &mut buf,
                    layout,
                    bucket as u32,
                    delta,
                    low,
                    prev_sym,
                )
                .unwrap();
                expected_raw[part].extend_from_slice(&buf[..len]);
                expected[part].push((p, gid, bucket as u32, prev_sym));
            }
            let eng = FlatEngineState::new(&ctx, FlatOpts::default()).unwrap();
            let expected_counts: Vec<u64> =
                expected.iter().map(|v| v.len() as u64).collect();
            let fake_parts: Vec<FlatPartInfo> = (0..parts)
                .map(|k| FlatPartInfo {
                    lo: (k as u64) << shift,
                    hi: (((k + 1) as u64) << shift).min(8),
                    head: 1,
                    count: expected_counts[k],
                    route_file: 0,
                    pblocks: Vec::new(),
                })
                .collect();
            let block_ranges = flat_split_part_blocks(&fake_parts, workers);
            let sweep = eng
                .route_sweep(
                    &kind,
                    &layer,
                    shift,
                    parts,
                    &expected_counts,
                    &block_ranges,
                )
                .unwrap();
            let heads = sweep.heads.clone();
            assert!(
                sweep.pblocks.iter().all(|pbs| pbs.is_empty()),
                "multi-gid partitions do not produce p-blocks"
            );
            for k in 0..parts {
                assert_eq!(sweep.counts[k], expected[k].len() as u64, "workers={workers} partition {k}");
                let file = Arc::new(open_chunk_file(&sweep.files[sweep.part_file[k]]).unwrap());
                let mut raw = Vec::new();
                let mut off = heads[k];
                while off != 0 {
                    let mut hdr = [0u8; S3_FLAT_CHUNK_HDR];
                    read_at_full(&file, off, &mut hdr).unwrap();
                    let next = u64::from_le_bytes(hdr[0..8].try_into().unwrap());
                    let plen = u32::from_le_bytes(hdr[8..12].try_into().unwrap()) as usize;
                    let mut buf = vec![0u8; plen];
                    read_at_full(&file, off + S3_FLAT_CHUNK_HDR as u64, &mut buf).unwrap();
                    raw.extend_from_slice(&buf);
                    off = next;
                }
                assert_eq!(
                    raw, expected_raw[k],
                    "workers={workers} partition {k} exact route record bytes"
                );
                let mut rd = FlatRouteReader::new(
                    file.clone(),
                    heads[k],
                    sweep.counts[k],
                    (k as u64) << shift,
                    layout,
                    false,
                );
                let mut got = Vec::new();
                while let Some(rec) = rd.next().unwrap() {
                    got.push((rec.p, rec.gid, rec.bucket() as u32, rec.prev_sym));
                }
                assert_eq!(got, expected[k], "workers={workers} partition {k} decoded order");
            }
        }
    }

    #[test]
    fn flat_single_leaf_flags_match_child_leaf_kinds() {
        let dir = tempfile::tempdir().unwrap();
        let ctx = synthetic_s3_ctx_with(dir.path(), vec![], 16, vec![0, 16], vec![0], 4);
        let kind = RunKind::Normal { depth: 0 };
        let nbuckets = layer_nbuckets(&kind, ctx.sigma).unwrap();
        let mut counts = vec![0u64; nbuckets];
        counts[0] = 1; // Eof destination, singleton leaf.
        counts[1] = 1; // Normal destination, singleton leaf.
        counts[2] = 2; // Normal destination, active child.
        let flags = flat_single_leaf_flags(&ctx, &kind, 1, &counts).unwrap();
        assert!(flags[0]);
        assert!(flags[1]);
        assert!(!flags[2]);
        assert!(flags.iter().skip(3).all(|&f| !f));

        // The final Eof stage maps every non-empty bucket to Emit, which is
        // always a leaf regardless of count.
        let eof_kind = RunKind::Eof { stage: 0, depth: 0 };
        let enb = layer_nbuckets(&eof_kind, ctx.sigma).unwrap();
        let mut ecounts = vec![0u64; enb];
        ecounts[7] = 100;
        let eflags = flat_single_leaf_flags(&ctx, &eof_kind, 1, &ecounts).unwrap();
        assert!(eflags[7]);
        assert!(eflags.iter().enumerate().all(|(b, &f)| b == 7 || !f));
    }

    #[test]
    fn flat_single_parent_route_sweep_pblocks_decode_exact_ranges() {
        // A file-shard layer with one huge dense parent produces position-range
        // p-blocks from the route block worker; each p-block frame subchain
        // decodes independently with its own delta base in exact ascending p.
        let dir = tempfile::tempdir().unwrap();
        let n = 64u64;
        let q: Vec<u32> = (0..n)
            .map(|i| ((i * 37 + 11) % 1000) as u32 + 1)
            .collect();
        let kind = RunKind::Normal { depth: 0 };
        let opts = FlatOpts {
            part_bits: 0,
            part_max_rec: 4,
            single_parent_rec: 4,
        };
        let ctx = {
            let mut c = synthetic_s3_ctx_with(
                dir.path(),
                q.clone(),
                n,
                vec![0, n],
                vec![0],
                4,
            );
            c.workers = 4;
            c
        };
        let gid_w = flat_gid_width(ctx.n);
        let pay_path = ctx.next_seg_path("fp");
        let mut pay: Vec<u8> = Vec::new();
        let mut prev_p = 0u64;
        let mut started = false;
        for p in 0..n {
            let delta = if started { p - prev_p } else { p };
            prev_p = p;
            started = true;
            let mut buf = [0u8; 24];
            let mut len = encode_varint_into(&mut buf, delta);
            len += put_packed(&mut buf[len..], 0, gid_w);
            pay.extend_from_slice(&buf[..len]);
        }
        fs::write(&pay_path, &pay).unwrap();
        let layer = FlatActiveLayer {
            kind: kind.clone(),
            groups: 1,
            records: n,
            pay_exts: vec![pay_path],
            desc_exts: Vec::new(),
            desc_ranges: Vec::new(),
            shards: vec![FlatShard::File {
                ext: 0,
                off: 0,
                len: pay.len() as u64,
                count: n,
                gid_lo: 0,
                gid_hi: 1,
                gid_base: 0,
            }],
        };
        let eng = FlatEngineState::new(&ctx, opts).unwrap();
        let expected_counts = [n];
        let sweep = eng
            .route_sweep(&kind, &layer, 0, 1, &expected_counts, &[(0, 1)])
            .unwrap();
        assert_eq!(sweep.counts[0], n);
        let pbs = &sweep.pblocks[0];
        assert!(pbs.len() >= 2 && pbs.len() <= 4, "pblocks={}", pbs.len());
        assert_eq!(pbs[0].head, sweep.heads[0]);
        let file = Arc::new(open_chunk_file(&sweep.files[0]).unwrap());
        let layout = RouteRecLayout::new(&kind, ctx.sigma, 0).unwrap();
        let mut total = 0u64;
        let mut expect_p = 0u64;
        for (i, pb) in pbs.iter().enumerate() {
            total += pb.count;
            let pfile = Arc::new(open_chunk_file(&sweep.files[pb.file]).unwrap());
            let mut rd = FlatRouteReader::new_at(
                pfile,
                pb.head,
                pb.count,
                0,
                layout,
                false,
                pb.prev_p_base,
            );
            let mut got = 0u64;
            while let Some(rec) = rd.next().unwrap() {
                assert_eq!(rec.gid, 0);
                assert_eq!(rec.p, expect_p, "p-block {i} exact position");
                expect_p += 1;
                got += 1;
            }
            assert_eq!(got, pb.count);
            assert_eq!(rd.pos, rd.len);
            let next = if i + 1 < pbs.len() && pbs[i + 1].file == pb.file {
                pbs[i + 1].head
            } else {
                0
            };
            assert_eq!(rd.cur_off, next);
            assert!(pb.tail >= pb.head);
        }
        assert_eq!(total, n);
        assert_eq!(expect_p, n);
        // A corrupt p-block record count is refused by name.
        let bad = [FlatRoutePBlock { count: n + 1, ..pbs[0] }];
        let src = FlatRangeSrc {
            file: file.clone(),
            head: sweep.heads[0],
            count: n,
            gid_base: 0,
            layout,
            route_path: None,
            file_idx: 0,
            pblocks: bad.to_vec(),
        };
        let route_files = [file.clone()];
        let nbuckets = layer_nbuckets(&kind, ctx.sigma).unwrap();
        let e = flat_count_pblock(&bad, 0, 0, &src, nbuckets, &route_files)
            .unwrap_err()
            .to_string();
        assert!(e.contains("TOKEN_SPACE_EXPANSION_ORDER_INVALID"), "{e}");
    }

    #[test]
    fn flat_huge_single_parent_pblocks_workers_one_vs_many_exact() {
        // One forced partition covers every dense group so the recursive
        // dense-id split reaches huge single parent tasks; compare the single
        // worker serial path against several p-block worker lanes bit-for-bit.
        let alpha = TOKEN_ALPHABET;
        let mut s: Vec<u32> = Vec::new();
        for round in 0..4u32 {
            for h in 1..=32u32 {
                s.push(h * 256 + ((round * 11 + h * 5) % 200));
            }
            s.push(alpha.sep_id);
        }
        s.push(alpha.term_id);
        let docs: Vec<u32> = vec![32; 4];
        let tape = SymbolTape::from_symbols(alpha, s, Some(&docs)).unwrap();
        let scratch_ref = tempfile::tempdir().unwrap();
        let (l1r, levelsr) = run_pfp_chain(&tape, scratch_ref.path(), 1).unwrap();
        let (expected, _) = expand_owned_offsets(&tape, &l1r, levelsr, 1).unwrap();
        let (exp_bwt, exp_samples) = expected_bwt_samples(&tape, &expected);
        let exp_digest: [u8; 32] = <[u8; 32]>::from(Sha256::digest(
            exp_bwt.iter().flat_map(|s| s.to_le_bytes()).collect::<Vec<u8>>(),
        ));
        let opts = FlatOpts {
            part_bits: 0,
            part_max_rec: 4,
            single_parent_rec: 4,
        };
        let mut reference: Option<(Vec<u32>, Vec<u64>, [u8; 32])> = None;
        for workers in [1usize, 4, 8] {
            let scratch = tempfile::tempdir().unwrap();
            let (l1, levels) = run_pfp_chain(&tape, scratch.path(), 1).unwrap();
            let order = expand_streaming_impl_with_opts(
                &tape,
                &l1,
                levels,
                workers,
                scratch.path(),
                8,
                &CAP_PROFILE_DEFAULT,
                opts,
            )
            .unwrap();
            let mut got_bwt = Vec::new();
            order
                .bwt
                .for_each_block(1024, |_, syms| {
                    got_bwt.extend_from_slice(syms);
                    Ok(())
                })
                .unwrap();
            assert_eq!(got_bwt, exp_bwt, "bwt mismatch workers={workers}");
            let sb = fs::read(&order.samples.path).unwrap();
            let got_samples: Vec<u64> = sb[32..]
                .chunks_exact(8)
                .map(|c| u64::from_le_bytes(c.try_into().unwrap()))
                .collect();
            assert_eq!(got_samples, exp_samples, "samples mismatch workers={workers}");
            assert_eq!(order.bwt_sha256, exp_digest);
            if let Some((rb, rs, rd)) = &reference {
                assert_eq!(&got_bwt, rb);
                assert_eq!(&got_samples, rs);
                assert_eq!(&order.bwt_sha256, rd);
            } else {
                reference = Some((got_bwt, got_samples, order.bwt_sha256));
            }
        }
    }

    #[test]
    fn flat_dense_id_geometry_and_descriptors_past_u32() {
        // Synthetic dense group counts past 2^32: geometry and descriptor
        // arithmetic stay 64-bit (no u64 composite overflow, no u32 truncation).
        let groups = (1u64 << 33) + 7;
        let (shift, parts) = flat_partition_geometry(groups, 12);
        assert_eq!(parts, 4096);
        let max_gid = groups - 1;
        assert!((max_gid >> shift) < parts as u64);
        let w_low = if shift == 0 { 0 } else { ((shift + 7) / 8) as usize };
        let low = max_gid & ((1u64 << shift) - 1);
        assert!(low < (1u64 << (8 * w_low)));
        assert_eq!(flat_gid_width(1u64 << 40), 5);
        assert_eq!(flat_partition_geometry(1, 12), (0, 1));
        assert_eq!(flat_partition_geometry(2, 1), (0, 2));
        // Descriptor stream carries large bases/counts exactly.
        let dir = tempfile::tempdir().unwrap();
        let ctx = synthetic_s3_ctx_with(dir.path(), vec![], 0, vec![0], vec![], 4);
        let pay_path = ctx.next_seg_path("fn");
        let desc_path = ctx.next_seg_path("fd");
        let mut cw = FlatChildWriter::open(
            RunKind::Normal { depth: 0 },
            pay_path,
            desc_path,
            0,
            0,
            3,
            5_000_000_000 + 4_294_967_297 + 1_000_000_123,
        )
        .unwrap();
        assert_eq!(cw.alloc_group(0, 5_000_000_000).unwrap(), 0);
        assert_eq!(cw.alloc_group(5_000_000_000, 4_294_967_297).unwrap(), 1);
        assert_eq!(
            cw.alloc_group(5_000_000_000 + 4_294_967_297, 1_000_000_123)
                .unwrap(),
            2
        );
        cw.note_external_records(5_000_000_000 + 4_294_967_297 + 1_000_000_123)
            .unwrap();
        let res = cw.finish().unwrap();
        let desc_path = res.desc_path.clone().unwrap();
        let layer = FlatActiveLayer {
            kind: RunKind::Normal { depth: 0 },
            groups: 3,
            records: 0,
            pay_exts: vec![res.pay_path],
            desc_exts: vec![desc_path],
            desc_ranges: vec![FlatDescExtRange {
                gid_start: 0,
                groups: 3,
                prev_end: 0,
                first_base: None,
            }],
            shards: Vec::new(),
        };
        let mut rd = FlatDescReader::open(&layer).unwrap();
        assert_eq!(rd.next_for_gid(0).unwrap(), (0, 5_000_000_000));
        assert_eq!(
            rd.next_for_gid(1).unwrap(),
            (5_000_000_000, 4_294_967_297)
        );
        assert_eq!(
            rd.next_for_gid(2).unwrap(),
            (5_000_000_000 + 4_294_967_297, 1_000_000_123)
        );
        rd.finish().unwrap();
        layer.remove_files();
    }

    #[test]
    fn flat_eof_emit_leaves_resolve_without_q_access() {
        // Empty Q proves Eof/Emit leaf ordering uses the carried sym_prev and
        // the resident succ array only.
        let dir = tempfile::tempdir().unwrap();
        let ctx = synthetic_s3_ctx_with(
            dir.path(),
            vec![],
            8,
            vec![0, 4, 8],
            vec![2, 1],
            4,
        );
        let mut leaf_total = 0u64;
        let mut spool = FlatLayerSpool::new(&ctx, flat_spool_sym_bits(ctx.sigma)).unwrap();
        flat_leaf_multi(
            &ctx,
            &mut leaf_total,
            &RunKind::Eof { stage: 0, depth: 4 },
            0,
            &[3, 7],
            &[111, 222],
            &mut spool,
            LeafBoundaryHint::default(),
        )
        .unwrap();
        assert_eq!(leaf_total, 2);
        let _ = spool.finish().unwrap();

        // Emit leaf: positions in one occurrence share a successor rank and
        // order by position; still zero Q access.
        let dir2 = tempfile::tempdir().unwrap();
        let ctx2 = synthetic_s3_ctx_with(
            dir2.path(),
            vec![],
            8,
            vec![0, 4, 8],
            vec![5, 5],
            4,
        );
        let mut leaf_total2 = 0u64;
        let mut spool2 = FlatLayerSpool::new(&ctx2, flat_spool_sym_bits(ctx2.sigma)).unwrap();
        flat_leaf_multi(
            &ctx2,
            &mut leaf_total2,
            &RunKind::Emit { depth: 4 },
            0,
            &[1, 3],
            &[77, 88],
            &mut spool2,
            LeafBoundaryHint::default(),
        )
        .unwrap();
        assert_eq!(leaf_total2, 2);
        let _ = spool2.finish().unwrap();
    }

    #[test]
    fn flat_leaf_max_chunks_emit_and_bounds_depth64_normal_leaf() {
        let dir = tempfile::tempdir().unwrap();
        let ctx = synthetic_s3_ctx_with(dir.path(), vec![], 8, vec![0, 8], vec![0], 2);
        assert!(flat_is_leaf(&RunKind::Normal { depth: PREFIX_CUTOFF - 1 }, 1, 2));
        assert!(!flat_is_leaf(&RunKind::Normal { depth: PREFIX_CUTOFF - 1 }, 2, 2));
        assert!(flat_is_leaf(&RunKind::Normal { depth: PREFIX_CUTOFF }, 2, 2));
        assert!(!flat_is_leaf(&RunKind::Normal { depth: PREFIX_CUTOFF }, 3, 2));
        assert!(flat_is_leaf(&RunKind::Emit { depth: 1 }, 5, 2));

        let mut leaf_total = 0u64;
        let mut spool = FlatLayerSpool::new(&ctx, flat_spool_sym_bits(ctx.sigma)).unwrap();
        flat_leaf_multi_chunked(
            &ctx,
            &mut leaf_total,
            &RunKind::Emit { depth: 2 },
            0,
            &[1, 3, 5, 7],
            &[11, 22, 33, 44],
            &mut spool,
            LeafBoundaryHint::default(),
        )
        .unwrap();
        assert_eq!(leaf_total, 4);
        let info = spool.finish().unwrap().unwrap();
        let mut desc = BufFileReader::open(&info.desc_path, 1024).unwrap();
        let mut prev_end = 0u64;
        assert_eq!(
            read_spool_desc_entry(&mut desc, &mut prev_end).unwrap(),
            Some((0, 4))
        );
        let mut sym = SpoolBitReader::new(BufFileReader::open(&info.sym_path, 1024).unwrap());
        let mut got = Vec::new();
        for _ in 0..4 {
            got.push(sym.read_symbol(info.sym_bits as u32).unwrap());
        }
        assert_eq!(got, vec![11, 22, 33, 44]);
        let _ = fs::remove_file(&info.desc_path);
        let _ = fs::remove_file(&info.sym_path);
        let _ = fs::remove_file(&info.samp_path);

        let dir2 = tempfile::tempdir().unwrap();
        let ctx2 = synthetic_s3_ctx_with(dir2.path(), vec![], 8, vec![0, 8], vec![0], 2);
        let mut leaf_total2 = 0u64;
        let mut spool2 = FlatLayerSpool::new(&ctx2, flat_spool_sym_bits(ctx2.sigma)).unwrap();
        let e = flat_leaf_multi_chunked(
            &ctx2,
            &mut leaf_total2,
            &RunKind::Eof { stage: 0, depth: 4 },
            0,
            &[1, 3, 5],
            &[11, 22, 33],
            &mut spool2,
            LeafBoundaryHint::default(),
        )
        .unwrap_err()
        .to_string();
        assert!(e.contains("non-Emit leaf count 3 exceeds leaf_max 2"), "{e}");
    }

    #[test]
    fn flat_depth64_residual_long_prefix_matches_exact_comparator() {
        // Two windows sharing 84 symbols (> PREFIX_CUTOFF=64) and differing at
        // offset 84 force the residual depth-64 comparator both through the
        // 65-symbol window and through the bounded Q tail fallback.
        let dir = tempfile::tempdir().unwrap();
        let n = 200u64;
        let mut q = vec![1u32; n as usize];
        q[84] = 5;
        q[104] = 3;
        let ctx = synthetic_s3_ctx_with(
            dir.path(),
            q.clone(),
            n,
            vec![0, n],
            vec![0],
            4,
        );
        let mut leaf_total = 0u64;
        let mut spool = FlatLayerSpool::new(&ctx, flat_spool_sym_bits(ctx.sigma)).unwrap();
        flat_leaf_multi(
            &ctx,
            &mut leaf_total,
            &RunKind::Normal { depth: PREFIX_CUTOFF },
            0,
            &[0, 20],
            &[q[199], q[19]],
            &mut spool,
            LeafBoundaryHint::default(),
        )
        .unwrap();
        assert_eq!(leaf_total, 2);
        let info = spool.finish().unwrap().unwrap();
        let mut sym = SpoolBitReader::new(BufFileReader::open(&info.sym_path, 1024).unwrap());
        let first = sym.read_symbol(info.sym_bits as u32).unwrap();
        let second = sym.read_symbol(info.sym_bits as u32).unwrap();
        // p=20 has Q[104]=3 < Q[84]=5 for p=0, so p=20 is first.
        assert_eq!(first, q[19]);
        assert_eq!(second, q[199]);
        let _ = fs::remove_file(&info.desc_path);
        let _ = fs::remove_file(&info.sym_path);
        let _ = fs::remove_file(&info.samp_path);
    }

    #[test]
    fn flat_duplicate_position_refusal_and_leaf_spool_order_holes() {
        let dir = tempfile::tempdir().unwrap();
        let ctx = synthetic_s3_ctx_with(
            dir.path(),
            vec![1u32; 8],
            8,
            vec![0, 8],
            vec![0],
            4,
        );
        let mut leaf_total = 0u64;
        let mut spool = FlatLayerSpool::new(&ctx, flat_spool_sym_bits(ctx.sigma)).unwrap();
        flat_leaf_singleton(&ctx, &mut leaf_total, 0, 3, 1, &mut spool, LeafBoundaryHint::default())
            .unwrap();
        // Out-of-range position still refuses by name without any bitmap.
        let e = flat_leaf_singleton(&ctx, &mut leaf_total, 1, 8, 1, &mut spool, LeafBoundaryHint::default())
            .unwrap_err()
            .to_string();
        assert!(e.contains("expansion is not a permutation"), "{e}");
        // Duplicate positions inside one multi leaf are refused by the exact
        // strict-order verification (no global permutation bitmap).
        let e = flat_leaf_multi(
            &ctx,
            &mut leaf_total,
            &RunKind::Normal { depth: 0 },
            1,
            &[3, 3],
            &[1, 1],
            &mut spool,
            LeafBoundaryHint::default(),
        )
        .unwrap_err()
        .to_string();
        assert!(e.contains("not strict within leaf"), "{e}");
        let _ = spool.finish().unwrap();

        // Spool coalesces rank-adjacent leaves and keeps base gaps exact.
        let dir2 = tempfile::tempdir().unwrap();
        let ctx2 = synthetic_s3_ctx_with(
            dir2.path(),
            vec![1u32; 8],
            8,
            vec![0, 8],
            vec![0],
            4,
        );
        let mut spool2 = FlatLayerSpool::new(&ctx2, flat_spool_sym_bits(ctx2.sigma)).unwrap();
        spool2.append_run(0, 2, &[1, 2], &[6]).unwrap();
        spool2.append_run(2, 1, &[3], &[]).unwrap();
        spool2.append_run(5, 1, &[4], &[]).unwrap();
        let info = spool2.finish().unwrap().unwrap();
        let mut desc = BufFileReader::open(&info.desc_path, 1024).unwrap();
        let mut prev_end = 0u64;
        assert_eq!(read_spool_desc_entry(&mut desc, &mut prev_end).unwrap(), Some((0, 3)));
        assert_eq!(read_spool_desc_entry(&mut desc, &mut prev_end).unwrap(), Some((5, 1)));
        assert_eq!(read_spool_desc_entry(&mut desc, &mut prev_end).unwrap(), None);
        // A spool covering ranks 0..2 and 5..6 has a rank hole; the final
        // merge refuses by name.
        let bwt_path = dir2.path().join("bwt.pak");
        let samp_path = dir2.path().join("samp.bin");
        let samp_f = OpenOptions::new()
            .create(true)
            .truncate(true)
            .read(true)
            .write(true)
            .open(&samp_path)
            .unwrap();
        let mut samples_writer = BlockWriter::new(samp_f, 0, 1024);
        let mut bwt_writer =
            PackedTape::create(&bwt_path, u64::from(TOKEN_ALPHABET.sigma), 3, 7).unwrap();
        let mut counts = vec![0u64; TOKEN_ALPHABET.sigma as usize];
        let mut hasher = Sha256::new();
        let mut hash_buf = Vec::new();
        let merge_ctx = synthetic_s3_ctx_with(
            dir2.path(),
            vec![1u32; 7],
            7,
            vec![0, 7],
            vec![0],
            4,
        );
        let e = flat_emit_spools(
            &merge_ctx,
            &[info],
            &mut bwt_writer,
            &mut samples_writer,
            &mut counts,
            &mut hasher,
            &mut hash_buf,
        )
        .unwrap_err()
        .to_string();
        assert!(e.contains("rank hole/overlap"), "{e}");
    }

    fn flat_merge_test_sym(r: u64, sigma: u32) -> u32 {
        ((r.wrapping_mul(104_729).wrapping_add(65_521)) % u64::from(sigma)) as u32
    }

    fn flat_merge_test_sa(r: u64, n: u64) -> u64 {
        (r.wrapping_mul(7).wrapping_add(11)) % n
    }

    fn append_merge_test_run(
        spool: &mut FlatLayerSpool,
        base: u64,
        len: u64,
        n: u64,
        sigma: u32,
    ) {
        let syms: Vec<u32> = (0..len)
            .map(|i| flat_merge_test_sym(base + i, sigma))
            .collect();
        let samples: Vec<u64> = (base..base + len)
            .filter(|r| r % SA_STRIDE == 0)
            .map(|r| flat_merge_test_sa(r, n))
            .collect();
        spool.append_run(base, len, &syms, &samples).unwrap();
    }

    fn build_merge_test_spools(
        dir: &Path,
        n: u64,
        runs: &[Vec<(u64, u64)>],
    ) -> (S3Ctx, Vec<FlatSpoolInfo>) {
        let ctx = synthetic_s3_ctx_with(dir, vec![], n, vec![0, n], vec![0], 4);
        let sym_bits = flat_spool_sym_bits(ctx.sigma);
        let mut spools = Vec::new();
        for sp_runs in runs {
            let mut spool = FlatLayerSpool::new(&ctx, sym_bits).unwrap();
            for &(base, len) in sp_runs {
                append_merge_test_run(&mut spool, base, len, n, ctx.sigma);
            }
            if let Some(info) = spool.finish().unwrap() {
                spools.push(info);
            }
        }
        (ctx, spools)
    }

    fn run_merge_test_arm(
        dir: &Path,
        n: u64,
        runs: &[Vec<(u64, u64)>],
        workers: usize,
        parallel: bool,
    ) -> (Vec<u8>, Vec<u8>, Vec<u64>, [u8; 32], bool) {
        let (mut ctx, spools) = build_merge_test_spools(dir, n, runs);
        ctx.workers = workers;
        let bwt_path = dir.join("bwt_merge_test.pak");
        let samp_path = dir.join("samp_merge_test.bin");
        fs::write(&samp_path, vec![0u8; 32]).unwrap();
        let samp_f = OpenOptions::new()
            .read(true)
            .write(true)
            .open(&samp_path)
            .unwrap();
        let mut samples_writer = BlockWriter::new(samp_f, 32, 1024);
        let mut bwt_writer = PackedTape::create(
            &bwt_path,
            u64::from(TOKEN_ALPHABET.sigma),
            3,
            n,
        )
        .unwrap();
        let mut counts = vec![0u64; TOKEN_ALPHABET.sigma as usize];
        let mut hasher = Sha256::new();
        let mut hash_buf = Vec::new();
        if parallel {
            flat_emit_spools(
                &ctx,
                &spools,
                &mut bwt_writer,
                &mut samples_writer,
                &mut counts,
                &mut hasher,
                &mut hash_buf,
            )
            .unwrap();
        } else {
            flat_emit_spools_serial(
                &ctx,
                &spools,
                &mut bwt_writer,
                &mut samples_writer,
                &mut counts,
                &mut hasher,
                &mut hash_buf,
            )
            .unwrap();
            if !hash_buf.is_empty() {
                hasher.update(&hash_buf[..]);
            }
        }
        samples_writer.flush().unwrap();
        let bwt = bwt_writer.finish().unwrap();
        let bwt_bytes = fs::read(&bwt.path).unwrap();
        let samp_bytes = fs::read(&samp_path).unwrap();
        let hash_buf_empty = hash_buf.is_empty();
        let digest: [u8; 32] = hasher.finalize().into();
        (bwt_bytes, samp_bytes, counts, digest, hash_buf_empty)
    }

    fn merge_test_refusal(
        dir: &Path,
        n: u64,
        runs: &[Vec<(u64, u64)>],
        workers: usize,
        parallel: bool,
    ) -> String {
        let (mut ctx, spools) = build_merge_test_spools(dir, n, runs);
        ctx.workers = workers;
        let bwt_path = dir.join("bwt_merge_refusal.pak");
        let samp_path = dir.join("samp_merge_refusal.bin");
        fs::write(&samp_path, vec![0u8; 32]).unwrap();
        let samp_f = OpenOptions::new()
            .read(true)
            .write(true)
            .open(&samp_path)
            .unwrap();
        let mut samples_writer = BlockWriter::new(samp_f, 32, 1024);
        let mut bwt_writer = PackedTape::create(
            &bwt_path,
            u64::from(TOKEN_ALPHABET.sigma),
            3,
            n,
        )
        .unwrap();
        let mut counts = vec![0u64; TOKEN_ALPHABET.sigma as usize];
        let mut hasher = Sha256::new();
        let mut hash_buf = Vec::new();
        let res = if parallel {
            flat_emit_spools(
                &ctx,
                &spools,
                &mut bwt_writer,
                &mut samples_writer,
                &mut counts,
                &mut hasher,
                &mut hash_buf,
            )
        } else {
            flat_emit_spools_serial(
                &ctx,
                &spools,
                &mut bwt_writer,
                &mut samples_writer,
                &mut counts,
                &mut hasher,
                &mut hash_buf,
            )
        };
        match res {
            Err(e) => e.to_string(),
            Ok(()) => panic!("expected merge refusal"),
        }
    }

    #[test]
    fn flat_parallel_spool_merge_matches_serial_exact_across_blocks() {
        // Runs interleave across three spools and cross all SA_STRIDE-aligned
        // rank-block boundaries, exercising clipped run prefixes/suffixes and
        // multi-block spans at exact global BWT/sample offsets.
        let n = 260u64;
        let runs = vec![
            vec![(0, 70), (130, 80), (230, 30)],
            vec![(70, 55), (210, 20)],
            vec![(125, 5)],
        ];
        let sigma = TOKEN_ALPHABET.sigma;
        let dir = tempfile::tempdir().unwrap();
        let (sb, ss, sc, sd, _) = run_merge_test_arm(dir.path(), n, &runs, 1, false);
        let mut exp_payload = Vec::new();
        let mut exp_counts = vec![0u64; sigma as usize];
        let mut exp_hash_bytes = Vec::new();
        for r in 0..n {
            let sym = flat_merge_test_sym(r, sigma);
            exp_payload.extend_from_slice(&sym.to_le_bytes()[..3]);
            exp_counts[sym as usize] += 1;
            exp_hash_bytes.extend_from_slice(&sym.to_le_bytes());
        }
        let exp_digest: [u8; 32] = Sha256::digest(&exp_hash_bytes).into();
        assert_eq!(&sb[PACKED_HEADER_BYTES as usize..], &exp_payload[..]);
        let exp_samples: Vec<u8> = (0..n)
            .step_by(SA_STRIDE as usize)
            .flat_map(|r| flat_merge_test_sa(r, n).to_le_bytes())
            .collect();
        assert_eq!(&ss[32..], &exp_samples[..]);
        assert_eq!(sc, exp_counts);
        assert_eq!(sd, exp_digest);
        for workers in [1usize, 2, 3, 5, 16] {
            let d = tempfile::tempdir().unwrap();
            let (pb, ps, pc, pd, hash_empty) =
                run_merge_test_arm(d.path(), n, &runs, workers, true);
            assert_eq!(pb, sb, "bwt bytes differ workers={workers}");
            assert_eq!(ps, ss, "samples differ workers={workers}");
            assert_eq!(pc, exp_counts, "counts differ workers={workers}");
            assert_eq!(pd, exp_digest, "digest differs workers={workers}");
            assert!(hash_empty, "parallel merge must leave hash_buf empty");
        }
    }

    #[test]
    fn flat_parallel_spool_merge_rank_hole_and_overflow_refusals() {
        // Multi-block rank hole: blocks 1 ([64,128)) has no run.
        let hole = vec![vec![(0, 64), (128, 72)]];
        for parallel in [false, true] {
            let d = tempfile::tempdir().unwrap();
            let e = merge_test_refusal(d.path(), 200, &hole, 4, parallel);
            assert!(e.contains("rank hole/overlap"), "hole parallel={parallel}: {e}");
        }
        // Multi-block cross-spool overlap spanning a block boundary.
        let overlap = vec![vec![(0, 130)], vec![(120, 80)]];
        for parallel in [false, true] {
            let d = tempfile::tempdir().unwrap();
            let e = merge_test_refusal(d.path(), 200, &overlap, 4, parallel);
            assert!(e.contains("rank hole/overlap"), "overlap parallel={parallel}: {e}");
        }
        // A run extending past n must refuse with the exact serial rank count.
        let overflow = vec![vec![(0, 135)]];
        for parallel in [false, true] {
            let d = tempfile::tempdir().unwrap();
            let e = merge_test_refusal(d.path(), 130, &overflow, 3, parallel);
            assert!(
                e.contains("emitted rank count 135 != 130"),
                "overflow parallel={parallel}: {e}"
            );
        }
    }

    #[test]
    fn occ_cursor_matches_occ_of_and_win_len_without_wcap() {
        let occ_start = vec![0u64, 3, 7, 10, 15];
        let occ = OccIndex { occ_start, m: 4, terminal_occ: 3, block_occ: vec![0, 3], nb: 2 };
        let n = 15u64;
        let mut cur = occ.cursor();
        for p in 0..n {
            let o = occ.advance(&mut cur, p);
            let expected = (0..occ.m)
                .filter(|&x| occ.occ_start[x as usize] <= p)
                .max()
                .unwrap();
            assert_eq!(o, expected, "cursor occ p={p}");
            let expect_wl = occ.occ_start[(expected + 1) as usize]
                + if expected == occ.terminal_occ { 0 } else { PFP_W }
                - p;
            assert_eq!(occ.win_len(p, o), expect_wl, "win_len p={p}");
        }
        let mut cur2 = occ.cursor();
        for p in 0..n {
            let o = occ.advance(&mut cur2, p);
            assert_eq!(occ.occ_of(p), o, "occ_of vs cursor p={p}");
        }
    }

    #[test]
    fn s3_q_cursor_ring_matches_column_across_block_boundaries() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("q.col");
        let elems = 4096u64;
        let vals: Vec<u32> = (0..elems).map(|i| ((i * 37 + 11) % 100_280) as u32).collect();
        let mut payload = Vec::new();
        for v in &vals {
            payload.extend_from_slice(&v.to_le_bytes());
        }
        write_test_column(&path, IDS_MAGIC, &[(8, elems), (16, 100_280), (24, 4)], &payload);
        let col = BoundedColumn::from_file(
            File::open(&path).unwrap(),
            COL_HEADER,
            4,
            elems,
            S3_Q_CACHE_SLOTS,
        )
        .unwrap();
        let q = QSource::Column(col);
        let mut cur = QCursor::new(&q);
        // Ascending sweep with a bounded lookahead and one-symbol lookback:
        // the exact access shape of a layer p-sweep across 4 KiB block edges.
        for p in 0..elems {
            assert_eq!(cur.get(p).unwrap(), vals[p as usize], "p={p}");
            if p + 1 < elems {
                assert_eq!(cur.get(p + 1).unwrap(), vals[p as usize + 1], "lookahead p={p}");
            }
            if p > 0 {
                assert_eq!(cur.get(p - 1).unwrap(), vals[p as usize - 1], "lookback p={p}");
            }
        }
    }

    #[test]
    fn streaming_expansion_multi_layer_child_id_beyond_u16_matches_reference() {
        // 300 distinct first-symbol high-byte groups repeated five times: with
        // leaf_max=2 the depth-0 and depth-1 one-stage Normal layers each hold
        // >256 parents, so child identities span multiple dense layers and
        // wide buckets are forced.
        let alpha = TOKEN_ALPHABET;
        let mut s: Vec<u32> = Vec::new();
        for _round in 0..5 {
            for h in 1..=300u32 {
                s.push(h * 256 + 1);
            }
        }
        s.push(alpha.sep_id);
        s.push(alpha.term_id);
        let tape = SymbolTape::from_symbols(alpha, s, None).unwrap();
        let scratch_ref = tempfile::tempdir().unwrap();
        let (l1r, levelsr) = run_pfp_chain(&tape, scratch_ref.path(), 1).unwrap();
        let (expected, _) = expand_owned_offsets(&tape, &l1r, levelsr, 1).unwrap();
        let (exp_bwt, exp_samples) = expected_bwt_samples(&tape, &expected);
        let exp_digest = <[u8; 32]>::from(Sha256::digest(
            exp_bwt.iter().flat_map(|s| s.to_le_bytes()).collect::<Vec<u8>>(),
        ));
        for workers in [2usize, 3] {
            for leaf_max in [2u64, 3u64, 8u64] {
                let scratch = tempfile::tempdir().unwrap();
                let (l1, levels) = run_pfp_chain(&tape, scratch.path(), 1).unwrap();
                let order =
                    expand_streaming_impl(&tape, &l1, levels, workers, scratch.path(), leaf_max)
                        .unwrap();
                let mut got_bwt = Vec::new();
                order
                    .bwt
                    .for_each_block(1024, |_, syms| {
                        got_bwt.extend_from_slice(syms);
                        Ok(())
                    })
                    .unwrap();
                assert_eq!(got_bwt, exp_bwt, "bwt mismatch leaf_max={leaf_max}");
                let sb = fs::read(&order.samples.path).unwrap();
                let got_samples: Vec<u64> = sb[32..]
                    .chunks_exact(8)
                    .map(|c| u64::from_le_bytes(c.try_into().unwrap()))
                    .collect();
                assert_eq!(got_samples, exp_samples, "samples mismatch leaf_max={leaf_max}");
                assert_eq!(order.bwt_sha256, exp_digest);
            }
        }
    }

    #[test]
    fn s3_resident_projection_covers_bounded_flat_workspaces() {
        // Declared S3 workspace projection (telemetry, not a refusal cap).
        let credit = crate::bounded::S3_RSS_CREDIT;
        let a10 = s3_resident_bytes(
            2_455_979_819,
            79_406_147,
            TOKEN_ALPHABET.sigma,
            POSITION_LEAF_MAX,
            16,
        );
        assert!(a10 <= credit, "A10 S3 resident charge {a10} > {credit}");
        let (pm, _pk) = crate::bounded::projected_mk(24_559_852_098);
        let projected = s3_resident_bytes(
            24_559_852_098,
            pm,
            TOKEN_ALPHABET.sigma,
            POSITION_LEAF_MAX,
            16,
        );
        // The declared 32 GiB value is a telemetry projection, not an
        // admission cap; the per-worker bounded leaf workspace pushes the
        // 100 GB charge above it while staying far below the 512 GiB cgroup
        // attempt limit.  A10 still fits the declared projection.
        assert!(projected > credit, "100GB projected charge {projected} <= {credit}");
        assert!(projected < 100_000_000_000, "100GB projected charge {projected} unbounded");
        // S3-LAYERFLAT per-worker scaling covers the bounded comparator leaf
        // workspace (including pre-gathered windows and precomputed successor
        // keys), the nested residual-leaf SortWs tables, the parallel partition
        // loaded-record workspace, the per-worker final spool-merge reader
        // buffers and per-worker chunk/shard reader buffers; the partition route
        // chunk buffers and shard reader workspaces are charged as 4P + w.
        let one = s3_resident_bytes(0, 0, TOKEN_ALPHABET.sigma, POSITION_LEAF_MAX, 1);
        let sixteen = s3_resident_bytes(0, 0, TOKEN_ALPHABET.sigma, POSITION_LEAF_MAX, 16);
        let per_worker = 2 * TOKEN_ALPHABET.sigma as u64 * S3_SORTWS_BYTES_PER_KEY
            + 4096
            + S3_FLAT_SPOOL_MERGE_PER_WORKER_BYTES
            + POSITION_LEAF_MAX * S3_LEAF_BYTES_PER_POS
            + S3_FLAT_CHUNK_PAYLOAD as u64
            + S3_FLAT_SHARD_BUF as u64
            + flat_single_parent_buckets(TOKEN_ALPHABET.sigma)
                * S3_FLAT_GROUP_ORDER_BUCKET_BYTES
            + (S3_QCUR_RING * S3_CACHE_BLOCK_BYTES) as u64;
        assert_eq!(sixteen - one, 15 * per_worker);
        let per_worker_n1 = per_worker + S3_FLAT_LOADED_BYTES;
        assert_eq!(
            s3_resident_bytes(1, 1, TOKEN_ALPHABET.sigma, POSITION_LEAF_MAX, 16)
                - s3_resident_bytes(1, 1, TOKEN_ALPHABET.sigma, POSITION_LEAF_MAX, 1),
            15 * per_worker_n1
        );
    }

    #[test]
    fn s3_resident_1tb_accounting_has_no_k_vector_and_exceeds_default_projection() {
        // Synthetic 1 TB linear projection counts (m and k both past u32).
        let n = 245_114_326_870u64;
        let m = 7_925_043_000u64;
        let k = 7_205_311_300u64;
        assert!(m > u64::from(u32::MAX) - 1 && k > u64::from(u32::MAX) - 1);
        let sigma = TOKEN_ALPHABET.sigma;
        let w = 16u64;
        let charge = s3_resident_bytes(n, m, sigma, POSITION_LEAF_MAX, w);
        assert_eq!(charge, 160_204_024_215);
        let parts = 1u64 << S3_FLAT_PART_BITS.min(20);
        let expected = (m + 1) * 8
            + m * 8
            + m.div_ceil(8)
            + n.div_ceil(S3_OCC_BLOCK) * 8
            + S3_READER_CACHE_BYTES
            + w * (S3_QCUR_RING * S3_CACHE_BLOCK_BYTES) as u64
            + w * (S3_FLAT_PART_MAX_REC as u64) * S3_FLAT_LOADED_BYTES
            + w * POSITION_LEAF_MAX * S3_LEAF_BYTES_PER_POS
            + (parts * S3_FLAT_CHUNK_PAYLOAD as u64
                + w * S3_FLAT_CHUNK_PAYLOAD as u64)
                .max(w * flat_single_parent_worker_bytes(sigma, w))
            + parts * 4 * S3_FLAT_SHARD_BUF as u64
            + w * S3_FLAT_SHARD_BUF as u64
            + w * flat_single_parent_buckets(sigma)
                * S3_FLAT_GROUP_ORDER_BUCKET_BYTES
            + w * (2 * sigma as u64 * S3_SORTWS_BYTES_PER_KEY
                + 4096
                + S3_FLAT_SPOOL_MERGE_PER_WORKER_BYTES);
        assert_eq!(charge, expected);
        // The u64 block index, materialized succ, flat partition/shard
        // workspaces and bounded reader caches are all charged at 1 TB; this
        // exceeds the declared 32 GiB telemetry projection but is not a fixed
        // admission refusal.
        assert!(charge > crate::bounded::S3_RSS_CREDIT);
        // Boundary just past u32::MAX-1 also charges without truncation.
        let past = s3_resident_bytes(n, u64::from(u32::MAX), sigma, POSITION_LEAF_MAX, w);
        let past_plus = s3_resident_bytes(n, u64::from(u32::MAX) + 1, sigma, POSITION_LEAF_MAX, w);
        let seen_delta = (u64::from(u32::MAX) + 1).div_ceil(8) - u64::from(u32::MAX).div_ceil(8);
        assert_eq!(past_plus - past, 8 + 8 + seen_delta);
    }

    #[test]
    fn s3_1tb_resident_charge_is_bounded_under_512gib() {
        // Synthetic 1 TB Pile-prefix geometry: the full projected working set
        // (occurrence prefix + u64 succ + inverse-validate bitset + block
        // index + shared Q pread cache + sequential Q cursor + flat
        // partition/shard/loaded-record workspaces + one-stage 100k-bucket
        // grouping offsets + direct single-parent mapping/writers + one
        // sequential residual comparator leaf + residual SortWs tables) stays
        // well under the 512 GiB cgroup attempt cap with no fixed product
        // stage refusal; no global permutation bitmap is charged.
        let n = 245_114_326_870u64;
        let m = 7_925_043_000u64;
        let sigma = TOKEN_ALPHABET.sigma;
        let w = 16u64;
        let charge = s3_resident_bytes(n, m, sigma, POSITION_LEAF_MAX, w);
        let gib512 = 512u64 * 1024 * 1024 * 1024;
        assert!(charge < gib512, "1 TB S3 resident charge {charge} >= 512 GiB");
        assert!(charge < 200_000_000_000, "1 TB S3 resident charge {charge} not comfortably bounded");
        assert!(charge > crate::bounded::S3_RSS_CREDIT, "1 TB S3 charge {charge} exceeds the declared 32 GiB telemetry projection");
        // Each concurrently leaf-emitting worker holds at most one bounded
        // leaf workspace; its per-position charge covers the 65-symbol window
        // array plus position/occurrence/successor/sort transients.
        let residual_total = POSITION_LEAF_MAX * S3_LEAF_BYTES_PER_POS;
        assert!(
            residual_total >= POSITION_LEAF_MAX * (S3_WINDOW_SYMS as u64 * 4)
        );
        // The in-partition loaded record workspace is bounded by the grain and
        // the flat record layout constant matches the charged size.
        assert_eq!(std::mem::size_of::<FlatRouteRec>(), S3_FLAT_REC_BYTES as usize);
        assert!(S3_FLAT_LOADED_BYTES >= S3_FLAT_REC_BYTES + S3_FLAT_GROUP_ORDER_BYTES);
        // Caches are fixed-size and independent of n/m/workers.
        assert!(S3_READER_CACHE_BYTES <= 200 * 1024 * 1024);
    }

    #[test]
    fn bounded_column_cache_serves_blocks_windows_and_cross_block_ranges() {
        // Width-4 column spanning several 4 KiB blocks: fill() must stitch
        // contiguous windows across block boundaries and get() must agree with
        // the raw packed bytes for every entry, including when the slot budget
        // is smaller than the file (direct-mapped eviction path).
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("q.col");
        let mut payload = Vec::new();
        let elems = 70_000u64;
        for i in 0..elems {
            let v = ((i * 37) % 100_280) as u32;
            payload.extend_from_slice(&v.to_le_bytes());
        }
        write_test_column(&path, IDS_MAGIC, &[(8, elems), (16, 100_280), (24, 4)], &payload);
        for max_slots in [1usize, 4, 64, 4096] {
            let col = BoundedColumn::open(&path, COL_HEADER, 4, elems, max_slots).unwrap();
            for i in [0u64, 1, 1022, 1023, 1024, 1025, 2048, 65_536, elems - 1] {
                let expect = ((i * 37) % 100_280) as u64;
                assert_eq!(col.get(i).unwrap(), expect, "max_slots={max_slots} i={i}");
            }
            let mut out = [0u32; 66];
            for start in [0u64, 1019, 1020, 1021, 1022, 1023, elems - 66] {
                col.fill(start, &mut out).unwrap();
                for (j, &got) in out.iter().enumerate() {
                    let i = start + j as u64;
                    let expect = ((i * 37) % 100_280) as u32;
                    assert_eq!(got, expect, "max_slots={max_slots} start={start} j={j}");
                }
            }
        }
    }

    #[test]
    fn leaf_view_long_window_tail_falls_back_to_bounded_q_exactly() {
        // Two 65+ symbol windows whose pre-gathered 65-symbol prefixes are
        // equal: the comparator must read the tail through the bounded Q
        // reader and still pick the exact first differing symbol.
        let dir = tempfile::tempdir().unwrap();
        let mut qv = vec![1u32; 100];
        qv[95] = 2;
        let occ = OccIndex {
            occ_start: vec![0, 97],
            m: 1,
            terminal_occ: 0,
            block_occ: vec![0],
            nb: 1,
        };
        let ctx = S3Ctx {
            n: 100,
            m: 1,
            sigma: 100_280,
            workers: 1,
            terminal_occ: 0,
            q: QSource::Mem(qv),
            occ,
            succ: vec![0],
            workdir: dir.path().to_path_buf(),
            leaf_max: 4,
            next_run_id: std::sync::atomic::AtomicU64::new(1),
            projection: RecordProjection::XSTK3_MINIMAL,
            terminal_code: TOKEN_ALPHABET.term_id,
            lcp_calls: AtomicU64::new(0),
            lcp_bytes: AtomicU64::new(0),
        };
        let pos = [0u64, 30u64];
        let succ_key = [0u64, 0u64];
        let wlen = [97u64, 67u64];
        let win = vec![1u32; 2 * S3_WINDOW_SYMS];
        let view = LeafView {
            pos: &pos,
            succ_key: &succ_key,
            wlen: &wlen,
            win: &win,
        };
        assert_eq!(view.cmp_slots(0, 1, 0, &ctx).unwrap(), std::cmp::Ordering::Less);
        assert_eq!(view.cmp_slots(1, 0, 0, &ctx).unwrap(), std::cmp::Ordering::Greater);
        // Equal windows through the shorter length fall back to length order
        // (97 > 67) without touching the bounded tail beyond that length.
        let ctx_eq = S3Ctx {
            n: 100,
            m: 1,
            sigma: 100_280,
            workers: 1,
            terminal_occ: 0,
            q: QSource::Mem(vec![1u32; 100]),
            occ: OccIndex {
                occ_start: vec![0, 97],
                m: 1,
                terminal_occ: 0,
                block_occ: vec![0],
                nb: 1,
            },
            succ: vec![0],
            workdir: dir.path().to_path_buf(),
            leaf_max: 4,
            next_run_id: std::sync::atomic::AtomicU64::new(1),
            projection: RecordProjection::XSTK3_MINIMAL,
            terminal_code: TOKEN_ALPHABET.term_id,
            lcp_calls: AtomicU64::new(0),
            lcp_bytes: AtomicU64::new(0),
        };
        assert_eq!(view.cmp_slots(0, 1, 0, &ctx_eq).unwrap(), std::cmp::Ordering::Greater);
    }

    #[test]
    fn occ_index_u64_geometry_arithmetic_stays_64_bit() {
        let occ = OccIndex {
            occ_start: vec![5_000_000_000, 5_000_000_100],
            m: 1,
            terminal_occ: 0,
            block_occ: vec![4_294_967_296, 4_294_967_296],
            nb: 2,
        };
        assert_eq!(occ.win_len(4_999_999_990, 0), 110);
        // `occ_of` returns the u64 block position without 32-bit truncation
        // when the block range is empty (l == r).
        assert_eq!(occ.occ_of(1234), 4_294_967_296);
        // Terminal occurrence ids past u32 return successor rank 0 without
        // indexing the materialized succ array; overflowed ids also return 0.
        let big = OccIndex {
            occ_start: vec![0, 1],
            m: 4_294_967_297,
            terminal_occ: 4_294_967_296,
            block_occ: vec![0],
            nb: 1,
        };
        let succ = vec![7u64];
        assert_eq!(big.succ(4_294_967_296, &succ), 0);
        assert_eq!(big.succ(0, &succ), 7);
        assert_eq!(big.succ(u64::MAX, &succ), 0);
    }

    #[test]
    fn occ_index_build_reuses_prefix_for_census_and_reads_strides_from_typeview() {
        // Tiny census: m=4, k=3, n=15; terminal word id 2 is the last
        // occurrence and carries the 8-symbol window tail.
        let dir = tempfile::tempdir().unwrap();
        let ids_path = dir.path().join("parse.u64");
        write_test_column(&ids_path, IDS_MAGIC, &[(8, 4), (16, 3), (24, 1)], &[0, 1, 0, 2]);
        let ty_path = dir.path().join("typemeta");
        write_test_column(
            &ty_path,
            TYPE_MAGIC,
            &[(8, 3), (16, 4), (24, 15), (32, 2), (40, 1), (48, 1)],
            &[2, 1, 1, 2, 3, 8],
        );
        let ids = IdsView::open(&ids_path).unwrap();
        let ty = TypeView::open(&ty_path).unwrap();
        let (occ, owned) = OccIndex::build(15, &ids, &ty).unwrap();
        assert_eq!(owned, 13);
        assert_eq!(occ.occ_start, vec![0, 2, 5, 7, 15]);
        assert_eq!(occ.block_occ, vec![0]);
        assert_eq!(occ.occ_of(0), 0);
        assert_eq!(occ.occ_of(3), 1);
        assert_eq!(occ.occ_of(7), 3);
        assert_eq!(occ.win_len(0, 0), 10);
        assert_eq!(occ.win_len(5, 2), 10);
        assert_eq!(occ.win_len(7, 3), 8);
        // A parse frequency mismatch is still refused by name.
        write_test_column(&ids_path, IDS_MAGIC, &[(8, 4), (16, 3), (24, 1)], &[0, 0, 0, 2]);
        let ids_bad = IdsView::open(&ids_path).unwrap();
        let e = OccIndex::build(15, &ids_bad, &ty).err().unwrap().to_string();
        assert!(e.contains("parse id frequency mismatch"), "{e}");
    }

    #[test]
    fn packed_width_five_reads_and_writes_roundtrip() {
        let bytes = [0x78u8, 0x56, 0x34, 0x12, 0x9a];
        let value = 0x9a_1234_5678u64;
        assert_eq!(read_packed_at(&bytes, 0, 5), value);
        let mut out = Vec::new();
        write_packed(&mut out, value, 5);
        assert_eq!(out, bytes);
        // IdsView accepts a width-5 geometry (k past u32) and reads 5 B ids.
        let dir = tempfile::tempdir().unwrap();
        let ids_path = dir.path().join("parse.u64");
        let k = u64::from(u32::MAX) + 5;
        assert_eq!(col_width_for(k - 1), 5);
        let id0 = u64::from(u32::MAX);
        let id1 = (1u64 << 32) + 1;
        let mut payload = Vec::new();
        payload.extend_from_slice(&id0.to_le_bytes()[..5]);
        payload.extend_from_slice(&id1.to_le_bytes()[..5]);
        write_test_column(&ids_path, IDS_MAGIC, &[(8, 2), (16, k), (24, 5)], &payload);
        let ids = IdsView::open(&ids_path).unwrap();
        assert_eq!(ids.id(0), id0);
        assert_eq!(ids.id(1), id1);
        // BlockWriter width-5 path writes the same little-endian value.
        let bw_path = dir.path().join("packed5.bin");
        let f = File::create(&bw_path).unwrap();
        let mut w = BlockWriter::new(f.try_clone().unwrap(), 0, 16);
        w.write_sym(value, 5).unwrap();
        w.flush().unwrap();
        assert_eq!(fs::read(&bw_path).unwrap(), bytes);
    }

    #[test]
    fn typeview_width_five_and_inv_geometry_accept_u64_geometry() {
        // TypeView needs one row (k=1), so m/n past u32::MAX-1 exercise the
        // 5-byte frequency/stride column widths without a huge allocation.
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("typemeta");
        let m = u64::from(u32::MAX) + 10;
        let n = u64::from(u32::MAX) + 20;
        let k = 1u64;
        assert_eq!(col_width_for(m), 5);
        assert_eq!(col_width_for(n), 5);
        let mut payload = Vec::new();
        payload.extend_from_slice(&m.to_le_bytes()[..5]);
        payload.extend_from_slice(&n.to_le_bytes()[..5]);
        write_test_column(
            &path,
            TYPE_MAGIC,
            &[(8, k), (16, m), (24, n), (32, 0), (40, 5), (48, 5)],
            &payload,
        );
        let ty = TypeView::open(&path).unwrap();
        assert_eq!((ty.k, ty.m, ty.n, ty.terminal), (k, m, n, 0));
        assert_eq!(ty.freq(0), m);
        assert_eq!(ty.stride(0), n);
        // Width 4 is refused once m/n cross u32::MAX-1.
        write_test_column(
            &path,
            TYPE_MAGIC,
            &[(8, k), (16, m), (24, n), (32, 0), (40, 4), (48, 5)],
            &payload,
        );
        let e = TypeView::open(&path).err().unwrap().to_string();
        assert!(e.contains("bad XSCTYP01 geometry"), "{e}");
        // InvView geometry accepts (and requires) the width-5 extent for m past u32.
        let mim = u64::from(u32::MAX) + 1;
        assert_eq!(col_width_for(mim), 5);
        let inv_len = COL_HEADER + mim * 5;
        assert!(InvView::geometry_ok(mim, 5, inv_len));
        assert!(!InvView::geometry_ok(mim, 4, COL_HEADER + mim * 4));
        assert!(!InvView::geometry_ok(mim, 5, inv_len - 1));
        assert!(!InvView::geometry_ok(0, 1, COL_HEADER));
    }

    #[test]
    fn pfp_lift_cpp_base_matches_geometry_mirror() {
        // Drift guard: run the bundled pfp_lift on a real two-level chain and
        // compare the C++ `base=` diagnostic to the Rust mirror of lift.cpp's
        // View/control allocation formula.  A change to either side breaks this.
        let alpha = TOKEN_ALPHABET;
        let mut s: Vec<u32> = Vec::new();
        let mut x = 0x1234_5678u32;
        for _doc in 0..8 {
            for _ in 0..1024 {
                x = x.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
                s.push(1 + (x % 2000));
            }
            s.push(alpha.sep_id);
        }
        s.push(alpha.term_id);
        let tape = SymbolTape::from_symbols(alpha, s, Some(&[1024; 8])).unwrap();
        let dir = tempfile::tempdir().unwrap();
        let (l1, levels) = run_pfp_chain(&tape, dir.path(), 4).unwrap();
        assert!(levels >= 2, "expected a recursive child census, got {levels}");
        let root = l1.parent().unwrap();
        let child = root.join("l2");
        let cc = crate::symbol_pfp::read_pfp_census(&child.join("census")).unwrap();
        let workers = 4u64;
        let (base, memory) = check_s2_lift_workspace(cc.words, cc.upper, cc.max_id, workers, "test").unwrap();
        let cap = charge_s2_lift_scratch(cc.lower, cc.owned).max(LIFT_FREE_BYTES);
        let out = dir.path().join("probe.inverse");
        let tools = tool_root().unwrap();
        let output = Command::new(tools.join("pfp_lift"))
            .arg(l1.join("parse.u64"))
            .arg(&child)
            .arg(&out)
            .arg(workers.to_string())
            .arg(memory.to_string())
            .arg(cap.to_string())
            .output()
            .unwrap();
        assert!(
            output.status.success(),
            "pfp_lift failed: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let log = String::from_utf8_lossy(&output.stderr);
        let line = log
            .lines()
            .find(|l| l.starts_with("PFP_LIFT lower="))
            .expect("PFP_LIFT diagnostic line");
        let field = |name: &str| -> u64 {
            let key = format!("{name}=");
            line.split_whitespace()
                .find_map(|kv| kv.strip_prefix(&key)?.parse().ok())
                .unwrap_or_else(|| panic!("missing {name} in {line}"))
        };
        assert_eq!(field("base"), base, "Rust mirror vs C++ lift.cpp base drifted");
        assert_eq!(field("memory"), memory);
        assert_eq!(fs::read(&out).unwrap(), fs::read(l1.join("inverse")).unwrap());
    }

    #[test]
    fn pfp_chain_parallel_parse_and_lift_match_serial() {
        let alpha = TOKEN_ALPHABET;
        let mut s: Vec<u32> = Vec::new();
        let mut x = 0x1234_5678u32;
        for _doc in 0..8 {
            for _ in 0..512 {
                x = x.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
                s.push(1 + (x % 6));
            }
            s.push(alpha.sep_id);
        }
        s.push(alpha.term_id);
        let tape = SymbolTape::from_symbols(alpha, s, Some(&[512; 8])).unwrap();
        let dir_serial = tempfile::tempdir().unwrap();
        let dir_parallel = tempfile::tempdir().unwrap();
        let (l1_serial, levels_serial) = run_pfp_chain(&tape, dir_serial.path(), 1).unwrap();
        let (l1_parallel, levels_parallel) = run_pfp_chain(&tape, dir_parallel.path(), 4).unwrap();
        assert_eq!(levels_serial, levels_parallel);
        assert!(levels_serial >= 2);
        for level in 1..=levels_serial {
            let a = l1_serial.parent().unwrap().join(format!("l{level}"));
            let b = l1_parallel.parent().unwrap().join(format!("l{level}"));
            for name in ["parse.u64", "typemeta", "census", "inverse"] {
                assert_eq!(
                    fs::read(a.join(name)).unwrap(),
                    fs::read(b.join(name)).unwrap(),
                    "level {level} {name} must match serial parse/lift"
                );
            }
        }
    }

    /// The pre-refactor token chain, kept verbatim as a differential oracle on
    /// a small fixture: iterative `pfp_parse ids` to an `m = 1` census, seeded
    /// leaf inverse, then upward `pfp_lift`.
    fn legacy_token_pfp_cascade(tape: &SymbolTape, scratch: &Path, workers: usize) -> Result<u64> {
        let alphabet = tape.alphabet;
        let n = tape.symbol_count;
        ensure!(
            n > 1,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: tape too short for suffix order"
        );
        let (p1_workspace, p1_scratch) = pfp_stage_budgets(n);
        let root = scratch.join("symbol-expansion");
        ensure_scratch_dir(&root)?;
        let qids = root.join("Q.ids");
        write_q_ids_column(&qids, tape, u64::from(alphabet.sigma))?;
        let tools = tool_root()?;
        let parse_bin = tools.join("pfp_parse");
        let lift_bin = tools.join("pfp_lift");
        let w = workers.to_string();
        let l1 = root.join("l1");
        ensure_scratch_dir(&l1)?;
        run_tool(
            &parse_bin,
            &[
                "ids".into(),
                qids.to_string_lossy().into_owned(),
                l1.to_string_lossy().into_owned(),
                w.clone(),
                p1_workspace.to_string(),
                p1_scratch.to_string(),
            ],
            "pfp_parse P1",
        )?;
        let mut levels = vec![l1];
        let mut level = 1u32;
        loop {
            let c = crate::symbol_pfp::read_pfp_census(&levels.last().unwrap().join("census"))
                .map_err(anyhow::Error::from)?;
            ensure!(
                c.is_valid(),
                "TOKEN_INDEX_GLOBAL_TABLE_INVALID: invalid PFP census at level {level}"
            );
            if c.upper == 1 {
                break;
            }
            ensure!(
                level < MAX_PFP_LEVELS,
                "TOKEN_SPACE_EXPANSION_STAGE_FAILED: PFP recursion did not reach a trivial leaf within {MAX_PFP_LEVELS} levels (m={})",
                c.upper
            );
            let next = root.join(format!("l{}", level + 1));
            ensure_scratch_dir(&next)?;
            let parse_path = levels.last().unwrap().join("parse.u64");
            let (next_workspace, next_scratch) = pfp_stage_budgets(c.upper);
            run_tool(
                &parse_bin,
                &[
                    "ids".into(),
                    parse_path.to_string_lossy().into_owned(),
                    next.to_string_lossy().into_owned(),
                    w.clone(),
                    next_workspace.to_string(),
                    next_scratch.to_string(),
                ],
                &format!("pfp_parse P{}", level + 1),
            )?;
            levels.push(next);
            level += 1;
        }
        write_seed_inverse(&levels.last().unwrap().join("inverse"))?;
        for i in (0..levels.len().saturating_sub(1)).rev() {
            let lower = levels[i].join("parse.u64");
            let child = &levels[i + 1];
            let out_inv = levels[i].join("inverse");
            let cc = crate::symbol_pfp::read_pfp_census(&child.join("census"))
                .map_err(anyhow::Error::from)?;
            let lift_charge = charge_s2_lift_scratch(cc.lower, cc.owned);
            let (_lift_base, lift_memory) = check_s2_lift_workspace(
                cc.words,
                cc.upper,
                cc.max_id,
                workers as u64,
                &format!("P{}->P{}", i + 2, i + 1),
            )?;
            let lift_cap = lift_charge.max(LIFT_FREE_BYTES);
            run_tool(
                &lift_bin,
                &[
                    lower.to_string_lossy().into_owned(),
                    child.to_string_lossy().into_owned(),
                    out_inv.to_string_lossy().into_owned(),
                    w.clone(),
                    lift_memory.to_string(),
                    lift_cap.to_string(),
                ],
                &format!("pfp_lift P{}->P{}", i + 2, i + 1),
            )?;
        }
        Ok(u64::from(level))
    }

    #[test]
    fn token_pfp_chain_matches_legacy_cascade_on_small_fixture() {
        let alpha = TOKEN_ALPHABET;
        let mut s: Vec<u32> = Vec::new();
        let mut x = 0x1234_5678u32;
        for _doc in 0..8 {
            for _ in 0..512 {
                x = x.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
                s.push(1 + (x % 2000));
            }
            s.push(alpha.sep_id);
        }
        s.push(alpha.term_id);
        let tape = SymbolTape::from_symbols(alpha, s, Some(&[512; 8])).unwrap();
        let new_dir = tempfile::tempdir().unwrap();
        let old_dir = tempfile::tempdir().unwrap();
        let (l1_new, levels_new) = run_pfp_chain(&tape, new_dir.path(), 2).unwrap();
        let levels_old = legacy_token_pfp_cascade(&tape, old_dir.path(), 2).unwrap();
        assert_eq!(levels_new, levels_old);
        assert!(levels_new >= 2, "expected a recursive chain, got {levels_new}");
        let new_root = new_dir.path().join("symbol-expansion");
        let old_root = old_dir.path().join("symbol-expansion");
        assert_eq!(l1_new, new_root.join("l1"));
        for level in 1..=levels_new {
            for name in ["parse.u64", "typemeta", "census", "inverse"] {
                let a = new_root.join(format!("l{level}")).join(name);
                let b = old_root.join(format!("l{level}")).join(name);
                assert_eq!(
                    fs::read(&a).unwrap(),
                    fs::read(&b).unwrap(),
                    "level {level} {name} must match the pre-refactor cascade"
                );
            }
        }
    }

    #[test]
    fn generic_pfp_owned_offset_expansion_matches_naive_suffix_order() {
        let alpha = TOKEN_ALPHABET;
        let s = vec![
            1, 2, 3, 1, 2, 3, alpha.sep_id, alpha.sep_id, 1, 2, 3, 1, 2, 3, alpha.sep_id,
            alpha.term_id,
        ];
        let tape = SymbolTape::from_symbols(alpha, s, Some(&[6, 0, 6])).unwrap();
        let expected = naive_sa_q(&tape);
        let scratch = tempfile::tempdir().unwrap();
        let (l1, levels) = run_pfp_chain(&tape, scratch.path(), 1).unwrap();
        let (order, stats) = expand_owned_offsets(&tape, &l1, levels, 1).unwrap();
        assert_eq!(levels > 0, true);
        assert_eq!(stats.owned_offsets, tape.symbol_count);
        assert_eq!(order, expected);
    }

    #[test]
    fn s4_popcount_bits_matches_bit_scan_across_boundaries() {
        let mut pk = vec![0u8; 64];
        let mut state = 7u64;
        for b in pk.iter_mut() {
            state = state
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            *b = (state >> 33) as u8;
        }
        let bits: Vec<u8> = (0..pk.len() * 8)
            .map(|i| (pk[i >> 3] >> (i & 7)) & 1)
            .collect();
        for start in [0usize, 1, 7, 8, 63, 64, 512] {
            for len in [0usize, 1, 7, 8, 499, 512] {
                let end = (start + len).min(pk.len() * 8);
                let expect: u64 = bits[start..end].iter().map(|&b| u64::from(b)).sum();
                assert_eq!(
                    s4_popcount_bits(&pk, start, end),
                    expect,
                    "start={start} end={end}"
                );
            }
        }
    }

    #[test]
    fn s4_resident_charge_stays_within_stage_credit_for_the_full_worker_dial() {
        for sigma in [256u32, 100_280] {
            for workers in [1usize, 8, 16, 32, 64, 256] {
                let charge = s4_resident_charge_bytes(workers, sigma as usize);
                assert!(
                    charge <= crate::bounded::S4_RSS_CREDIT,
                    "sigma={sigma} workers={workers} charge={charge}"
                );
            }
        }
        // The stripe plan never produces an interior boundary off RANK_BLOCK
        // and stays bounded by the worker dial for a 100 GB symbol count.
        let bounds = s4_stripe_bounds(24_559_852_098, s4_default_stripe_syms(24_559_852_098, 16));
        assert!(bounds.len() <= 34, "stripes={}", bounds.len());
        assert_eq!(*bounds.first().unwrap(), 0);
        assert_eq!(*bounds.last().unwrap(), 24_559_852_098);
        for w in bounds.windows(2) {
            assert!(w[1] > w[0]);
            if w[1] < 24_559_852_098 {
                assert_eq!(w[1] % RANK_BLOCK, 0);
            }
        }
    }

    #[test]
    fn streaming_wavelet_stripe_plan_matches_reference_bytes_and_carry() {
        for alpha in [BYTE_ALPHABET, TOKEN_ALPHABET] {
            let mut s: Vec<u32> = Vec::new();
            let mut doc_tokens: Vec<u32> = Vec::new();
            let mut state = 0x1234_5678u32;
            for _ in 0..70 {
                doc_tokens.push(32u32);
                for _ in 0..32 {
                    state = state.wrapping_mul(1664525).wrapping_add(1013904223);
                    let sym = if state % 3 == 0 {
                        (state >> 8) % 100
                    } else {
                        (state >> 8) % 8
                    };
                    s.push(sym.min(alpha.content_max));
                }
                s.push(alpha.sep_id);
            }
            s.push(alpha.term_id);
            let tape = SymbolTape::from_symbols(alpha, s, Some(&doc_tokens)).unwrap();
            let n = tape.symbol_count;
            assert!(n > 2048, "n={n}");
            let sa_q = naive_sa_q(&tape);
            let q = tape.index_order_tape();
            let mut bwt = vec![0u32; n as usize];
            for r in 0..n as usize {
                let p = sa_q[r] as usize;
                let prev = if p == 0 { n as usize - 1 } else { p - 1 };
                bwt[r] = q[prev];
            }
            let sigma = alpha.sigma as usize;
            let mut counts = vec![0u64; sigma];
            for &sym in &bwt {
                counts[sym as usize] += 1;
            }
            let mut c_table = vec![0u64; sigma + 1];
            for si in 0..sigma {
                c_table[si + 1] = c_table[si] + counts[si];
            }
            let width = packed_symbol_width(alpha.word_bits);
            let mut hash_bytes = Vec::new();
            for &sym in &bwt {
                hash_bytes.extend_from_slice(&sym.to_le_bytes());
            }
            let bwt_sha256: [u8; 32] = Sha256::digest(&hash_bytes).into();
            let dir = tempfile::tempdir().unwrap();
            let bwt_path = dir.path().join("bwt0.pak");
            {
                let mut w = PackedTape::create(&bwt_path, u64::from(alpha.sigma), width, n).unwrap();
                for &sym in &bwt {
                    w.push(sym).unwrap();
                }
                w.finish().unwrap();
            }
            for (tag, range_ranks) in [("whole", 0u64), ("r512", 512u64), ("r300", 300u64)] {
                let ranges: Vec<(u64, u64)> = if range_ranks == 0 || range_ranks >= n {
                    vec![(0, n)]
                } else {
                    let mut v = Vec::new();
                    let mut lo = 0u64;
                    while lo < n {
                        let hi = (lo + range_ranks).min(n);
                        v.push((lo, hi));
                        lo = hi;
                    }
                    v
                };
                let (reference, ref_carry, ref_chunks) =
                    WaveletGlobal::build(&bwt, alpha, &ranges).unwrap();
                let ref_member = reference.to_member();
                for stripe_syms in [512u64, 1024, 2048] {
                    let s4dir = dir.path().join(format!("s4_{tag}_{stripe_syms}"));
                    fs::create_dir_all(&s4dir).unwrap();
                    let out_path = s4dir.join("wavelet.bin");
                    let bwt_copy = s4dir.join("bwt0.pak");
                    fs::copy(&bwt_path, &bwt_copy).unwrap();
                    assert!(s4_stripe_bounds(n, stripe_syms).len() >= 3);
                    let tape_in = PackedTape::open(&bwt_copy, None).unwrap();
                    let (wref, carry, chunks) = build_wavelet_streaming_impl(
                        tape_in,
                        alpha,
                        &ranges,
                        &s4dir,
                        &out_path,
                        &c_table,
                        stripe_syms,
                    )
                    .unwrap();
                    let member = fs::read(&out_path).unwrap();
                    assert_eq!(
                        member, ref_member,
                        "member mismatch {tag} stripe={stripe_syms} {}",
                        alpha.name
                    );
                    assert_eq!(
                        carry, ref_carry,
                        "carry mismatch {tag} stripe={stripe_syms} {}",
                        alpha.name
                    );
                    assert_eq!(chunks, ref_chunks);
                    assert_eq!(wref.bytes, member.len() as u64);
                    let decoded =
                        inverse_wavelet_decode_to_bwt(&wref, &c_table, &s4dir, 4).unwrap();
                    let got = fs::read(&decoded).unwrap();
                    let mut expect = Vec::new();
                    expect.extend_from_slice(&got[..PACKED_HEADER_BYTES as usize]);
                    for &sym in &bwt {
                        let b = (sym as u64).to_le_bytes();
                        expect.extend_from_slice(&b[..width as usize]);
                    }
                    assert_eq!(
                        got, expect,
                        "inverse mismatch {tag} stripe={stripe_syms} {}",
                        alpha.name
                    );
                    verify_decoded_bwt_streaming(
                        &decoded,
                        n,
                        alpha.sigma,
                        &c_table,
                        tape.policy,
                        tape.doc_count,
                        &bwt_sha256,
                    )
                    .unwrap();
                }
            }
        }
    }

    #[test]
    fn corrupt_decoded_bwt_or_wavelet_member_refuses_with_c_table_mismatch() {
        let alpha = TOKEN_ALPHABET;
        let s = vec![
            1,
            2,
            3,
            1,
            alpha.sep_id,
            alpha.sep_id,
            2,
            1,
            2,
            alpha.sep_id,
            alpha.term_id,
        ];
        let tape = SymbolTape::from_symbols(alpha, s, Some(&[4, 0, 3])).unwrap();
        let sa_q = naive_sa_q(&tape);
        let q = tape.index_order_tape();
        let n = tape.symbol_count;
        let mut bwt = vec![0u32; n as usize];
        for r in 0..n as usize {
            let p = sa_q[r] as usize;
            let prev = if p == 0 { n as usize - 1 } else { p - 1 };
            bwt[r] = q[prev];
        }
        let sigma = alpha.sigma as usize;
        let mut counts = vec![0u64; sigma];
        for &sym in &bwt {
            counts[sym as usize] += 1;
        }
        let mut c_table = vec![0u64; sigma + 1];
        for si in 0..sigma {
            c_table[si + 1] = c_table[si] + counts[si];
        }
        let mut hash_bytes = Vec::new();
        for &sym in &bwt {
            hash_bytes.extend_from_slice(&sym.to_le_bytes());
        }
        let bwt_sha256: [u8; 32] = Sha256::digest(&hash_bytes).into();
        let width = bwt_symbol_width(alpha.sigma) as usize;
        let dir = tempfile::tempdir().unwrap();
        let ranges = vec![(0u64, n)];
        let write_bwt = |path: &Path, syms: &[u32]| {
            let mut w =
                PackedTape::create(path, u64::from(alpha.sigma), width as u8, n).unwrap();
            for &sym in syms {
                w.push(sym).unwrap();
            }
            w.finish().unwrap();
        };
        let build_member = |bwt: &[u32], tag: &str| -> PathBuf {
            let d = dir.path().join(tag);
            fs::create_dir_all(&d).unwrap();
            let bwt_path = d.join("bwt0.pak");
            write_bwt(&bwt_path, bwt);
            let tape_in = PackedTape::open(&bwt_path, None).unwrap();
            let (wref, _carry, _chunks) = build_wavelet_streaming_impl(
                tape_in,
                alpha,
                &ranges,
                &d,
                &d.join("wavelet.bin"),
                &c_table,
                512,
            )
            .unwrap();
            inverse_wavelet_decode_to_bwt(&wref, &c_table, &d, 4).unwrap()
        };
        // The exact decoded round trip passes the digest/frequency/TERM check.
        let decoded = build_member(&bwt, "valid");
        verify_decoded_bwt_streaming(
            &decoded,
            n,
            alpha.sigma,
            &c_table,
            tape.policy,
            tape.doc_count,
            &bwt_sha256,
        )
        .unwrap();
        // Corrupt a decoded BWT symbol to another in-alphabet symbol.
        let mut raw = fs::read(&decoded).unwrap();
        let alt = if bwt[0] == alpha.sep_id { 1u32 } else { alpha.sep_id };
        let alt_b = alt.to_le_bytes();
        raw[PACKED_HEADER_BYTES as usize..PACKED_HEADER_BYTES as usize + width]
            .copy_from_slice(&alt_b[..width]);
        let corrupt = dir.path().join("bwt_corrupt.pak");
        fs::write(&corrupt, &raw).unwrap();
        let e = verify_decoded_bwt_streaming(
            &corrupt,
            n,
            alpha.sigma,
            &c_table,
            tape.policy,
            tape.doc_count,
            &bwt_sha256,
        )
        .unwrap_err()
        .to_string();
        assert!(e.contains("TOKEN_INDEX_C_TABLE_MISMATCH"), "{e}");
        // Corrupt a decoded symbol outside the alphabet.
        let mut raw = fs::read(&decoded).unwrap();
        let bad_b = 0x00FF_FFFFu32.to_le_bytes();
        raw[PACKED_HEADER_BYTES as usize..PACKED_HEADER_BYTES as usize + width]
            .copy_from_slice(&bad_b[..width]);
        let corrupt = dir.path().join("bwt_bad_symbol.pak");
        fs::write(&corrupt, &raw).unwrap();
        let e = verify_decoded_bwt_streaming(
            &corrupt,
            n,
            alpha.sigma,
            &c_table,
            tape.policy,
            tape.doc_count,
            &bwt_sha256,
        )
        .unwrap_err()
        .to_string();
        assert!(e.contains("TOKEN_INDEX_C_TABLE_MISMATCH"), "{e}");
        // A structurally valid wavelet member for a different BWT with the same
        // C table decodes cleanly and is refused by the digest comparison.
        let mut wrong = bwt.clone();
        let swap_at = (1..wrong.len()).find(|&k| wrong[k] != wrong[0]).unwrap();
        wrong.swap(0, swap_at);
        let decoded_wrong = build_member(&wrong, "wrong");
        let e = verify_decoded_bwt_streaming(
            &decoded_wrong,
            n,
            alpha.sigma,
            &c_table,
            tape.policy,
            tape.doc_count,
            &bwt_sha256,
        )
        .unwrap_err()
        .to_string();
        assert!(e.contains("TOKEN_INDEX_C_TABLE_MISMATCH"), "{e}");
    }

    #[derive(Default)]
    struct GorCollectSink {
        seen: Option<(u64, u32, RecordProjection)>,
        next_rank: u64,
        chunks: usize,
        rows: Vec<OrderedRow>,
        finished: bool,
    }

    impl OrderedRecordSink for GorCollectSink {
        fn begin(&mut self, n: u64, sigma: u32, projection: RecordProjection) -> Result<()> {
            anyhow::ensure!(self.seen.is_none(), "duplicate begin");
            self.seen = Some((n, sigma, projection));
            self.next_rank = 0;
            self.chunks = 0;
            self.rows.clear();
            self.finished = false;
            Ok(())
        }
        fn chunk(&mut self, first_rank: u64, rows: &[OrderedRow]) -> Result<()> {
            anyhow::ensure!(first_rank == self.next_rank, "chunk rank gap");
            for (i, row) in rows.iter().enumerate() {
                anyhow::ensure!(
                    row.rank == first_rank + i as u64,
                    "row rank not contiguous in chunk"
                );
            }
            self.rows.extend_from_slice(rows);
            self.next_rank += rows.len() as u64;
            self.chunks += 1;
            Ok(())
        }
        fn finish(&mut self) -> Result<()> {
            anyhow::ensure!(self.seen.is_some(), "finish before begin");
            self.finished = true;
            Ok(())
        }
    }

    fn naive_ordered_oracle(q: &[u32]) -> (Vec<u64>, Vec<u64>, Vec<u32>) {
        let n = q.len();
        let mut sa: Vec<usize> = (0..n).collect();
        sa.sort_by(|&a, &b| q[a..].cmp(&q[b..]));
        let mut lcp = vec![0u64; n];
        for r in 1..n {
            let a = sa[r - 1];
            let b = sa[r];
            let limit = n - a.max(b);
            let mut k = 0usize;
            while k < limit && q[a + k] == q[b + k] {
                k += 1;
            }
            lcp[r] = k as u64;
        }
        let pred = sa
            .iter()
            .map(|&p| q[(p + n - 1) % n])
            .collect::<Vec<u32>>();
        (sa.into_iter().map(|p| p as u64).collect(), lcp, pred)
    }

    fn streamed_bwt_syms(order: &StreamedOrder) -> Vec<u32> {
        let mut bwt = Vec::new();
        order
            .bwt
            .for_each_block(1024, |_, syms| {
                bwt.extend_from_slice(syms);
                Ok(())
            })
            .unwrap();
        bwt
    }

    fn streamed_sample_rows(order: &StreamedOrder) -> Vec<u64> {
        let raw = fs::read(&order.samples.path).unwrap();
        raw[32..]
            .chunks_exact(8)
            .map(|c| u64::from_le_bytes(c.try_into().unwrap()))
            .collect()
    }

    #[allow(clippy::too_many_arguments)]
    fn run_gor_arm(
        tape: &SymbolTape,
        workers: usize,
        leaf_max: u64,
        opts: FlatOpts,
        projection: RecordProjection,
        sink: Option<&mut dyn OrderedRecordSink>,
    ) -> (tempfile::TempDir, StreamedOrder) {
        let scratch = tempfile::tempdir().unwrap();
        let (l1, levels) = run_pfp_chain(tape, scratch.path(), 1).unwrap();
        let order = expand_streaming_impl_with_opts_projection(
            tape,
            &l1,
            levels,
            workers,
            scratch.path(),
            leaf_max,
            &CAP_PROFILE_DEFAULT,
            opts,
            projection,
            sink,
        )
        .unwrap();
        (scratch, order)
    }

    fn assert_gor_projection_oracle(tape: &SymbolTape) {
        let q = tape.index_order_tape();
        let n = q.len() as u64;
        let (oracle_p, oracle_lcp, oracle_pred) = naive_ordered_oracle(&q);
        for (workers, leaf_max, opts) in [
            (1usize, 2u64, FlatOpts::default()),
            (2usize, 1u64, FlatOpts::default()),
            (
                2usize,
                3u64,
                FlatOpts {
                    part_bits: 2,
                    part_max_rec: 4,
                    single_parent_rec: 3,
                },
            ),
        ] {
            let (_s0, base) =
                run_gor_arm(tape, workers, leaf_max, opts, RecordProjection::XSTK3_MINIMAL, None);
            let base_bwt = streamed_bwt_syms(&base);
            let base_samples = streamed_sample_rows(&base);

            let mut builtin = Xstk3EmitSink;
            let (_s1, min_projected) = run_gor_arm(
                tape,
                workers,
                leaf_max,
                opts,
                RecordProjection::XSTK3_MINIMAL,
                Some(&mut builtin),
            );
            assert_eq!(streamed_bwt_syms(&min_projected), base_bwt);
            assert_eq!(streamed_sample_rows(&min_projected), base_samples);
            assert_eq!(min_projected.counts, base.counts);
            assert_eq!(min_projected.bwt_sha256, base.bwt_sha256);
            assert!(min_projected.stats.lcp_calls == 0);

            for prefix_len in [0u8, 4u8] {
                let projection = RecordProjection {
                    need_p: true,
                    need_lcp: true,
                    prefix_len,
                };
                let mut sink = GorCollectSink::default();
                let (_s2, projected) = run_gor_arm(
                    tape,
                    workers,
                    leaf_max,
                    opts,
                    projection,
                    Some(&mut sink),
                );
                assert!(sink.finished);
                assert_eq!(sink.seen.unwrap().0, n);
                assert_eq!(sink.rows.len() as u64, n);
                assert!(sink.chunks > 0);
                for r in 0..n as usize {
                    let row = sink.rows[r];
                    assert_eq!(row.rank, r as u64);
                    assert_eq!(row.p, oracle_p[r], "p mismatch rank {r}");
                    assert_eq!(row.lcp, oracle_lcp[r], "lcp mismatch rank {r}");
                    assert_eq!(row.pred, oracle_pred[r], "pred mismatch rank {r}");
                }
                assert_eq!(streamed_bwt_syms(&projected), base_bwt);
                assert_eq!(streamed_sample_rows(&projected), base_samples);
                assert_eq!(projected.counts, base.counts);
                assert_eq!(projected.bwt_sha256, base.bwt_sha256);
                assert!(projected.stats.lcp_calls > 0);
            }

            // Position-only projection exercises the coalescing column path
            // without LCP/prefix columns.
            let mut sink = GorCollectSink::default();
            let (_s3, pos_only) = run_gor_arm(
                tape,
                workers,
                leaf_max,
                opts,
                RecordProjection {
                    need_p: true,
                    need_lcp: false,
                    prefix_len: 0,
                },
                Some(&mut sink),
            );
            assert!(sink.finished);
            assert_eq!(sink.rows.len() as u64, n);
            for r in 0..n as usize {
                let row = sink.rows[r];
                assert_eq!(row.rank, r as u64);
                assert_eq!(row.p, oracle_p[r]);
                assert_eq!(row.lcp, 0);
                assert_eq!(row.pred, oracle_pred[r]);
            }
            assert_eq!(streamed_bwt_syms(&pos_only), base_bwt);
            assert_eq!(streamed_sample_rows(&pos_only), base_samples);
            assert_eq!(pos_only.counts, base.counts);
            assert_eq!(pos_only.bwt_sha256, base.bwt_sha256);
        }
    }

    #[test]
    fn gor_projection_minimal_byte_identical_and_sxi2_rows_match_naive_oracle() {
        use crate::symbol_boundary::{byte_virtual_end_tape, token_virtual_end_tape};
        let tokens = vec![
            0u32, 1, 2, 1, 2, 1, 0, 2, 1, 2, 1, 2, 3, 1, 2, 1, 2, 1, 0, 2, 1, 2,
        ];
        let doc_counts = vec![6u32, 0, 8, 8];
        let (token_tape, _) = token_virtual_end_tape(&tokens, &doc_counts).unwrap();
        assert_gor_projection_oracle(&token_tape);

        let raw = b"abracadabra!abracadabra?abracadabra";
        let (byte_tape, _) =
            byte_virtual_end_tape(raw, &[0, 12, 24], 255).unwrap();
        assert_gor_projection_oracle(&byte_tape);
    }

    #[test]
    fn gor_stream_validator_refuses_bad_rank_position_lcp_and_duplicate() {
        let projection = RecordProjection::SXI2;
        let make_perm = |n: u64| -> Vec<AtomicU64> {
            let mut v: Vec<AtomicU64> = (0..n.div_ceil(64))
                .map(|_| AtomicU64::new(0))
                .collect();
            for p in 0..n {
                v[(p / 64) as usize].fetch_or(1u64 << (p % 64), Ordering::Relaxed);
            }
            v
        };
        let mut perm = make_perm(4);
        let mut v = GorStreamValidator::new(4, 256, 0, projection, Some(&mut perm));
        for row in [
            OrderedRow { rank: 0, p: 3, lcp: 0, pred: 5 },
            OrderedRow { rank: 1, p: 1, lcp: 1, pred: 6 },
            OrderedRow { rank: 2, p: 0, lcp: 2, pred: 0 },
            OrderedRow { rank: 3, p: 2, lcp: 1, pred: 7 },
        ] {
            v.validate_row(&row).unwrap();
        }
        v.finish().unwrap();

        let mut perm = make_perm(4);
        let mut v = GorStreamValidator::new(4, 256, 0, projection, Some(&mut perm));
        let e = v
            .validate_row(&OrderedRow { rank: 1, p: 3, lcp: 0, pred: 5 })
            .unwrap_err()
            .to_string();
        assert!(e.contains("ORDERED_RECORD_RANK_INVALID"), "{e}");

        let mut perm = make_perm(4);
        let mut v = GorStreamValidator::new(4, 256, 0, projection, Some(&mut perm));
        let e = v
            .validate_row(&OrderedRow { rank: 0, p: 4, lcp: 0, pred: 5 })
            .unwrap_err()
            .to_string();
        assert!(e.contains("ORDERED_RECORD_POSITION_INVALID"), "{e}");

        let mut perm = make_perm(4);
        let mut v = GorStreamValidator::new(4, 256, 0, projection, Some(&mut perm));
        v.validate_row(&OrderedRow { rank: 0, p: 3, lcp: 0, pred: 5 })
            .unwrap();
        let e = v
            .validate_row(&OrderedRow { rank: 1, p: 1, lcp: 2, pred: 6 })
            .unwrap_err()
            .to_string();
        assert!(e.contains("ORDERED_RECORD_POSITION_INVALID"), "{e}");

        let mut perm = make_perm(4);
        let mut v = GorStreamValidator::new(4, 256, 0, projection, Some(&mut perm));
        v.validate_row(&OrderedRow { rank: 0, p: 3, lcp: 0, pred: 5 })
            .unwrap();
        let e = v
            .validate_row(&OrderedRow { rank: 1, p: 3, lcp: 0, pred: 6 })
            .unwrap_err()
            .to_string();
        assert!(e.contains("ORDERED_RECORD_POSITION_INVALID"), "{e}");

        let mut perm = make_perm(4);
        let mut v = GorStreamValidator::new(4, 256, 0, projection, Some(&mut perm));
        v.validate_row(&OrderedRow { rank: 0, p: 3, lcp: 0, pred: 5 })
            .unwrap();
        let e = v.finish().unwrap_err().to_string();
        assert!(e.contains("ORDERED_RECORD_RANK_INVALID"), "{e}");

        let mut perm = make_perm(4);
        let mut v = GorStreamValidator::new(4, 256, 0, projection, Some(&mut perm));
        let e = v
            .validate_row(&OrderedRow { rank: 0, p: 3, lcp: 0, pred: 0 })
            .unwrap_err()
            .to_string();
        assert!(
            e.contains("ORDERED_RECORD_POSITION_INVALID") || e.contains("rank 0"),
            "{e}"
        );
    }

    fn gor_test_perm(n: u64) -> Vec<AtomicU64> {
        let mut v: Vec<AtomicU64> = (0..n.div_ceil(64))
            .map(|_| AtomicU64::new(0))
            .collect();
        for p in 0..n {
            v[(p / 64) as usize].fetch_or(1u64 << (p % 64), Ordering::Relaxed);
        }
        v
    }

    fn synthetic_projected_ctx(dir: &Path, q: Vec<u32>, projection: RecordProjection) -> S3Ctx {
        let n = q.len() as u64;
        let mut ctx = synthetic_s3_ctx_with(dir, q, n, vec![0, n], vec![0], 4);
        ctx.projection = projection;
        ctx.terminal_code = 0;
        ctx
    }

    #[allow(clippy::too_many_arguments)]
    fn merge_projected_spools(
        dir: &Path,
        ctx: &S3Ctx,
        spools: &[FlatSpoolInfo],
        perm: Option<&mut [AtomicU64]>,
        sink: &mut dyn OrderedRecordSink,
    ) -> Result<(Vec<u8>, Vec<u8>, Vec<u64>, [u8; 32])> {
        let bwt_path = dir.join("bwt_projected.pak");
        let samp_path = dir.join("samp_projected.bin");
        fs::write(&samp_path, vec![0u8; 32]).unwrap();
        let samp_f = OpenOptions::new()
            .read(true)
            .write(true)
            .open(&samp_path)
            .unwrap();
        let mut samples_writer = BlockWriter::new(samp_f, 32, 1024);
        let mut bwt_writer =
            PackedTape::create(&bwt_path, u64::from(ctx.sigma), 3, ctx.n).unwrap();
        let mut counts = vec![0u64; ctx.sigma as usize];
        let mut hasher = Sha256::new();
        let mut hash_buf = Vec::new();
        let res = if let Some(perm) = perm {
            flat_emit_spools_with_sink_perm(
                ctx,
                spools,
                Some(perm),
                &mut bwt_writer,
                &mut samples_writer,
                &mut counts,
                &mut hasher,
                &mut hash_buf,
                sink,
            )
        } else {
            flat_emit_spools_with_sink(
                ctx,
                spools,
                &mut bwt_writer,
                &mut samples_writer,
                &mut counts,
                &mut hasher,
                &mut hash_buf,
                sink,
            )
        };
        res?;
        samples_writer.flush().unwrap();
        let bwt = bwt_writer.finish().unwrap();
        if !hash_buf.is_empty() {
            hasher.update(&hash_buf);
        }
        let digest: [u8; 32] = hasher.finalize().into();
        let bwt_bytes = fs::read(&bwt.path).unwrap();
        let samp_bytes = fs::read(&samp_path).unwrap();
        Ok((bwt_bytes, samp_bytes, counts, digest))
    }

    #[allow(clippy::too_many_arguments)]
    fn build_projected_spool_run(
        ctx: &S3Ctx,
        base: u64,
        pos: &[u64],
        preds: &[u32],
        lcp: &[u64],
        samples: Vec<u64>,
        hint: LeafBoundaryHint,
        spool: &mut FlatLayerSpool,
    ) {
        let lcp_opt = if ctx.projection.need_lcp {
            Some(lcp)
        } else {
            None
        };
        spool
            .append_run_projected(
                ctx,
                base,
                pos.len() as u64,
                preds,
                &samples,
                pos,
                lcp_opt,
                hint,
            )
            .unwrap();
    }

    fn spool_rank_samples(base: u64, len: u64, pos: &[u64], n: u64) -> Vec<u64> {
        (0..len)
            .filter(|i| (base + i) % SA_STRIDE == 0)
            .map(|i| (pos[i as usize] + 1) % n)
            .collect()
    }

    #[test]
    fn gor_projection_validation_refuses_bad_combinations() {
        let e = RecordProjection {
            need_p: false,
            need_lcp: true,
            prefix_len: 0,
        }
        .validate()
        .unwrap_err()
        .to_string();
        assert!(e.contains("ORDERED_RECORD_PROJECTION_INVALID"), "{e}");
        let e = RecordProjection {
            need_p: true,
            need_lcp: false,
            prefix_len: 9,
        }
        .validate()
        .unwrap_err()
        .to_string();
        assert!(e.contains("ORDERED_RECORD_PROJECTION_INVALID"), "{e}");
        RecordProjection::SXI2.validate().unwrap();
        let mut builtin = Xstk3EmitSink;
        let e = builtin
            .begin(10, 256, RecordProjection::SXI2)
            .unwrap_err()
            .to_string();
        assert!(e.contains("ORDERED_RECORD_PROJECTION_INVALID"), "{e}");
        // The minimal projection is accepted by the built-in aggregate sink.
        builtin
            .begin(10, 256, RecordProjection::XSTK3_MINIMAL)
            .unwrap();
        builtin.finish().unwrap();
    }

    #[test]
    fn gor_ordered_merge_boundary_prefix_and_refusals() {
        let q = vec![1u32, 2, 1, 2, 1, 2, 1, 3, 1, 2, 1, 0];
        let n = q.len() as u64;
        let (sa, lcp, pred) = naive_ordered_oracle(&q);
        let split = (1..n as usize)
            .find(|&r| lcp[r] > 0)
            .expect("fixture needs a positive boundary LCP");
        assert!(split > 1, "fixture split rank {split}");
        let projection = RecordProjection {
            need_p: true,
            need_lcp: true,
            prefix_len: 4,
        };

        // Build two leaf runs in one spool; the second descriptor carries an
        // exact structural boundary LCP hint so the merge must not call lcp_q.
        let dir = tempfile::tempdir().unwrap();
        let ctx = synthetic_projected_ctx(dir.path(), q.clone(), projection);
        let mut spool = FlatLayerSpool::new(&ctx, flat_spool_sym_bits(ctx.sigma)).unwrap();
        let mut lcp_a = lcp[..split].to_vec();
        lcp_a[0] = 0;
        let mut lcp_b = lcp[split..].to_vec();
        lcp_b[0] = 0;
        build_projected_spool_run(
            &ctx,
            0,
            &sa[..split],
            &pred[..split],
            &lcp_a,
            spool_rank_samples(0, split as u64, &sa[..split], n),
            LeafBoundaryHint::default(),
            &mut spool,
        );
        build_projected_spool_run(
            &ctx,
            split as u64,
            &sa[split..],
            &pred[split..],
            &lcp_b,
            spool_rank_samples(split as u64, (n as usize - split) as u64, &sa[split..], n),
            LeafBoundaryHint {
                first_known: lcp[split],
                first_exact: true,
            },
            &mut spool,
        );
        let info = spool.finish().unwrap().unwrap();
        let prefix_bytes = fs::read(info.prefix_path.as_ref().unwrap()).unwrap();
        // Independent decode of the stored XSBAND01-equivalent delta column:
        // each run's first row carries the full prefix; later rows carry only
        // the missing symbols beyond the exact shared lcp.
        let sym_w = info.prefix_sym_w;
        let mut at = 0usize;
        let mut decoded = Vec::new();
        for (base, run_lcp, run_pos) in [
            (0usize, &lcp_a, &sa[..split]),
            (split, &lcp_b, &sa[split..]),
        ] {
            let mut prev_prefix: Vec<u32> = Vec::new();
            for (i, &p) in run_pos.iter().enumerate() {
                let m = ((n - p).min(4)) as usize;
                let shared = if i == 0 {
                    0
                } else {
                    (run_lcp[i] as usize).min(m)
                };
                let mut cur = Vec::with_capacity(m);
                if i == 0 {
                    for _ in 0..m {
                        cur.push(read_packed_at(&prefix_bytes, at, sym_w) as u32);
                        at += sym_w;
                    }
                } else {
                    cur.extend_from_slice(&prev_prefix[..shared]);
                    for _ in shared..m {
                        cur.push(read_packed_at(&prefix_bytes, at, sym_w) as u32);
                        at += sym_w;
                    }
                }
                assert_eq!(
                    cur,
                    q[p as usize..p as usize + m].to_vec(),
                    "prefix column mismatch base={base} i={i}"
                );
                prev_prefix = cur;
            }
            decoded.push(base);
        }
        assert_eq!(at, prefix_bytes.len(), "prefix column trailing bytes");

        let mut sink = GorCollectSink::default();
        let (bwt_bytes, samp_bytes, counts, digest) =
            merge_projected_spools(dir.path(), &ctx, &[info], None, &mut sink).unwrap();
        assert!(sink.finished);
        assert_eq!(sink.rows.len() as u64, n);
        for (r, row) in sink.rows.iter().enumerate() {
            assert_eq!(row.rank, r as u64);
            assert_eq!(row.p, sa[r]);
            assert_eq!(row.lcp, lcp[r]);
            assert_eq!(row.pred, pred[r]);
        }
        // The exact structural boundary hint avoids any boundary Q read.
        assert_eq!(ctx.lcp_counter_calls(), 0);
        assert_eq!(counts.iter().sum::<u64>(), n);
        let _ = (bwt_bytes, samp_bytes, digest);

        // Corrupt the second run's stored leaf-start prefix symbol in its
        // shared boundary region; the merge must refuse by name.
        let dir2 = tempfile::tempdir().unwrap();
        let ctx2 = synthetic_projected_ctx(dir2.path(), q.clone(), projection);
        let mut spool2 = FlatLayerSpool::new(&ctx2, flat_spool_sym_bits(ctx2.sigma)).unwrap();
        build_projected_spool_run(
            &ctx2,
            0,
            &sa[..split],
            &pred[..split],
            &lcp_a,
            spool_rank_samples(0, split as u64, &sa[..split], n),
            LeafBoundaryHint::default(),
            &mut spool2,
        );
        build_projected_spool_run(
            &ctx2,
            split as u64,
            &sa[split..],
            &pred[split..],
            &lcp_b,
            spool_rank_samples(split as u64, (n as usize - split) as u64, &sa[split..], n),
            LeafBoundaryHint {
                first_known: lcp[split],
                first_exact: true,
            },
            &mut spool2,
        );
        let info2 = spool2.finish().unwrap().unwrap();
        let mut pbytes = fs::read(info2.prefix_path.as_ref().unwrap()).unwrap();
        let mut run_a_bytes = 0usize;
        for i in 0..split {
            let p = sa[i];
            let m = ((n - p).min(4)) as usize;
            let shared = if i == 0 {
                0
            } else {
                (lcp_a[i] as usize).min(m)
            };
            run_a_bytes += (m - shared) * sym_w;
        }
        let expected_sym = q[sa[split] as usize];
        let corrupt_sym = if expected_sym == 1 { 2u32 } else { 1u32 };
        for j in 0..sym_w {
            pbytes[run_a_bytes + j] = ((corrupt_sym >> (8 * j)) & 0xff) as u8;
        }
        fs::write(info2.prefix_path.as_ref().unwrap(), &pbytes).unwrap();
        let mut sink2 = GorCollectSink::default();
        let e = merge_projected_spools(dir2.path(), &ctx2, &[info2], None, &mut sink2)
            .unwrap_err()
            .to_string();
        assert!(e.contains("SXI2_SIDEBAND_INVALID"), "{e}");

        // Truncated prefix column is refused by name.
        let dir3 = tempfile::tempdir().unwrap();
        let ctx3 = synthetic_projected_ctx(dir3.path(), q.clone(), projection);
        let mut spool3 = FlatLayerSpool::new(&ctx3, flat_spool_sym_bits(ctx3.sigma)).unwrap();
        build_projected_spool_run(
            &ctx3,
            0,
            &sa,
            &pred,
            &lcp,
            spool_rank_samples(0, n, &sa, n),
            LeafBoundaryHint::default(),
            &mut spool3,
        );
        let info3 = spool3.finish().unwrap().unwrap();
        let p3 = info3.prefix_path.as_ref().unwrap();
        let plen = fs::metadata(p3).unwrap().len();
        fs::write(p3, &fs::read(p3).unwrap()[..plen as usize - 1]).unwrap();
        let mut sink3 = GorCollectSink::default();
        let e = merge_projected_spools(dir3.path(), &ctx3, &[info3], None, &mut sink3)
            .unwrap_err()
            .to_string();
        assert!(e.contains("SXI2_SIDEBAND_INVALID"), "{e}");

        // Stored non-boundary LCP over the suffix bound is refused by name.
        let dir4 = tempfile::tempdir().unwrap();
        let p4 = RecordProjection::SXI2;
        let ctx4 = synthetic_projected_ctx(dir4.path(), q.clone(), p4);
        let mut spool4 = FlatLayerSpool::new(&ctx4, flat_spool_sym_bits(ctx4.sigma)).unwrap();
        build_projected_spool_run(
            &ctx4,
            0,
            &sa,
            &pred,
            &lcp,
            spool_rank_samples(0, n, &sa, n),
            LeafBoundaryHint::default(),
            &mut spool4,
        );
        let info4 = spool4.finish().unwrap().unwrap();
        let lcp_path = info4.lcp_path.as_ref().unwrap();
        let mut lbytes = fs::read(lcp_path).unwrap();
        let pw = info4.p_w;
        let mut bad = [0u8; 8];
        let nb = put_packed(&mut bad, n, pw);
        lbytes[pw..pw + nb].copy_from_slice(&bad[..nb]);
        fs::write(lcp_path, &lbytes).unwrap();
        let mut sink4 = GorCollectSink::default();
        let e = merge_projected_spools(dir4.path(), &ctx4, &[info4], None, &mut sink4)
            .unwrap_err()
            .to_string();
        assert!(e.contains("ORDERED_RECORD_POSITION_INVALID"), "{e}");

        // Duplicate position in the ordered stream is refused by name through
        // the reused permutation bitmap.
        let dir5 = tempfile::tempdir().unwrap();
        let ctx5 = synthetic_projected_ctx(dir5.path(), q.clone(), RecordProjection::SXI2);
        let mut spool5 = FlatLayerSpool::new(&ctx5, flat_spool_sym_bits(ctx5.sigma)).unwrap();
        build_projected_spool_run(
            &ctx5,
            0,
            &sa,
            &pred,
            &lcp,
            spool_rank_samples(0, n, &sa, n),
            LeafBoundaryHint::default(),
            &mut spool5,
        );
        let info5 = spool5.finish().unwrap().unwrap();
        let pos_path = info5.pos_path.as_ref().unwrap();
        let mut pos_bytes = fs::read(pos_path).unwrap();
        let pw = info5.p_w;
        let mut dup = [0u8; 8];
        let nb = put_packed(&mut dup, sa[0], pw);
        pos_bytes[pw..pw + nb].copy_from_slice(&dup[..nb]);
        fs::write(pos_path, &pos_bytes).unwrap();
        let mut perm = gor_test_perm(n);
        let mut sink5 = GorCollectSink::default();
        let e = merge_projected_spools(
            dir5.path(),
            &ctx5,
            &[info5],
            Some(&mut perm),
            &mut sink5,
        )
        .unwrap_err()
        .to_string();
        assert!(e.contains("ORDERED_RECORD_POSITION_INVALID"), "{e}");

        // Rank hole: only ranks 0..split are present in the spool.
        let dir6 = tempfile::tempdir().unwrap();
        let ctx6 = synthetic_projected_ctx(dir6.path(), q.clone(), RecordProjection::SXI2);
        let mut spool6 = FlatLayerSpool::new(&ctx6, flat_spool_sym_bits(ctx6.sigma)).unwrap();
        let mut lcp_hole = lcp[..split].to_vec();
        lcp_hole[0] = 0;
        build_projected_spool_run(
            &ctx6,
            0,
            &sa[..split],
            &pred[..split],
            &lcp_hole,
            spool_rank_samples(0, split as u64, &sa[..split], n),
            LeafBoundaryHint::default(),
            &mut spool6,
        );
        let info6 = spool6.finish().unwrap().unwrap();
        let mut sink6 = GorCollectSink::default();
        let e = merge_projected_spools(dir6.path(), &ctx6, &[info6], None, &mut sink6)
            .unwrap_err()
            .to_string();
        assert!(e.contains("ORDERED_RECORD_RANK_INVALID"), "{e}");
    }

    #[test]
    fn gor_projection_long_prefix_residual_matches_oracle() {
        use crate::symbol_boundary::token_virtual_end_tape;
        let len = 140usize;
        let pat: Vec<u32> = (0..len as u32).map(|i| 1 + (i % 3)).collect();
        let doc_counts = vec![len as u32];
        let (tape, _) = token_virtual_end_tape(&pat, &doc_counts).unwrap();
        let q = tape.index_order_tape();
        let n = q.len() as u64;
        let (oracle_p, oracle_lcp, oracle_pred) = naive_ordered_oracle(&q);
        let projection = RecordProjection {
            need_p: true,
            need_lcp: true,
            prefix_len: 2,
        };
        let mut sink = GorCollectSink::default();
        let (_scratch, order) = run_gor_arm(
            &tape,
            2,
            2,
            FlatOpts::default(),
            projection,
            Some(&mut sink),
        );
        assert!(sink.finished);
        assert_eq!(sink.rows.len() as u64, n);
        for (r, row) in sink.rows.iter().enumerate() {
            assert_eq!(row.rank, r as u64);
            assert_eq!(row.p, oracle_p[r], "long residual p rank {r}");
            assert_eq!(row.lcp, oracle_lcp[r], "long residual lcp rank {r}");
            assert_eq!(row.pred, oracle_pred[r], "long residual pred rank {r}");
        }
        assert!(order.stats.lcp_calls > 0);
    }
}
