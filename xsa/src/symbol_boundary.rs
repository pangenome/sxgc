//! Boundary policy and `DocumentTable` contract for the one generic symbol
//! machine.
//!
//! Two boundary policies are declared here:
//!
//! * [`BoundaryPolicy::TokenStructural`] is the product token tape: content
//!   symbols below `sigma`, one `SEP` after every document (including empty
//!   documents), and one global `TERM` at the complete-corpus end. This is the
//!   contract `SymbolTape::from_symbols` already enforces; this module does not
//!   change that product constructor.
//! * [`BoundaryPolicy::TokenVirtualEnd`] is the additive token virtual-END
//!   policy: no `SEP`/`TERM` is inserted into the token tape. Public tokens
//!   `0..=100277` are encoded as codes `1..=100278`, code `0` is the single
//!   virtual END, and `DocumentTable` carries document bounds in content-token
//!   ordinals. The tape is `S = T_codes ++ [END]`, so the generic engine's
//!   `Q = rotate_left(reverse(S), 1) = reverse(T_codes) ++ [END]`: a BWT row
//!   symbol is the forward next token for a context occurrence (next-token
//!   query orientation preserved).
//! * [`BoundaryPolicy::ByteVirtualEnd`] is canonical byte suffix order over the
//!   raw byte stream: no `SEP` symbols are inserted into the ordered tape, one
//!   raw byte value is unused as the byte parser's END code, and a virtual END
//!   sentinel sorts below every real byte. In the lab symbol encoding below,
//!   symbol `0` is the virtual END and the present raw byte values map to
//!   `1..=h` in ascending raw-byte order (the SXI2 `CodeMap` order).
//!
//! The generic PFP/expansion engine expands suffixes of
//! `Q = rotate_left(reverse(S), 1)`. Canonical SXI2 byte order is suffix order
//! of the forward raw stream `T` followed by the virtual END (`T ++ [0]`), so
//! the lab byte tape construction stores `S = reverse(T_codes) ++ [0]`; then
//! `Q = T_codes ++ [0]` and the generic expansion permutation is directly a
//! permutation of raw byte offsets `0..=N` (the virtual END row is `N`). The
//! byte product path is not wired to this lab constructor.

#![allow(dead_code)]

use crate::bounded::DocsSpool;
use crate::symbol_expansion::{
    Alphabet, DocRow, SymbolTape, TOKEN_VIRTUAL_END_ALPHABET,
};
use anyhow::{bail, ensure, Result};
use std::fs::File;
use std::os::unix::fs::FileExt;
use std::path::{Path, PathBuf};

/// The declared boundary policy of a symbol tape.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum BoundaryPolicy {
    /// Token structural boundary: one `SEP` after every document including
    /// empty documents, one global `TERM` at the complete-corpus end.
    TokenStructural { sep_id: u32, term_id: u32 },
    /// Token virtual-END boundary: no inserted `SEP`/`TERM`; one virtual END
    /// code sorts below every content code. Public token `t` is encoded as
    /// content code `t + 1` (`content_min..=content_max`).
    TokenVirtualEnd {
        end_id: u32,
        content_min: u32,
        content_max: u32,
    },
    /// Byte virtual-END boundary: raw bytes with no inserted separator; one
    /// unused raw byte value is reserved as the byte parser's END code and the
    /// virtual END sentinel sorts below every real byte.
    ByteVirtualEnd { unused_end_byte: u8 },
}

/// Public token content ID bounds (unchanged externally by the virtual-END
/// adapter) and the fixed tape encoding `END = 0`, `token t -> code t + 1`.
pub const TOKEN_PUBLIC_CONTENT_MIN: u32 = 0;
pub const TOKEN_PUBLIC_CONTENT_MAX: u32 = 100_277;
pub const TOKEN_VIRTUAL_END_CODE: u32 = 0;
pub const TOKEN_VIRTUAL_END_CONTENT_MIN: u32 = 1;
pub const TOKEN_VIRTUAL_END_CONTENT_MAX: u32 = 100_278;

impl BoundaryPolicy {
    /// The fixed token virtual-END policy for the 17-bit token alphabet.
    pub const TOKEN_VIRTUAL_END: Self = Self::TokenVirtualEnd {
        end_id: TOKEN_VIRTUAL_END_CODE,
        content_min: TOKEN_VIRTUAL_END_CONTENT_MIN,
        content_max: TOKEN_VIRTUAL_END_CONTENT_MAX,
    };

    /// True for the additive token virtual-END policy.
    pub fn is_token_virtual_end(&self) -> bool {
        matches!(self, Self::TokenVirtualEnd { .. })
    }
}

/// Encode a public token ID `0..=100277` to its virtual-END tape content code.
pub fn encode_token_virtual_end_content(token: u32) -> Result<u32> {
    ensure!(
        token <= TOKEN_PUBLIC_CONTENT_MAX,
        "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: public token ID {token} outside 0..={TOKEN_PUBLIC_CONTENT_MAX}"
    );
    Ok(token + 1)
}

/// Decode a virtual-END tape content code back to its public token ID.
pub fn decode_token_virtual_end_content(code: u32) -> Result<u32> {
    ensure!(
        (TOKEN_VIRTUAL_END_CONTENT_MIN..=TOKEN_VIRTUAL_END_CONTENT_MAX).contains(&code),
        "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: tape code {code} is not a content token"
    );
    Ok(code - 1)
}

/// Lab byte alphabet for a virtual-END tape: symbol `0` is the virtual END and
/// the present raw byte codes occupy `1..=255`. `sep_id` is unused by this
/// policy (there is no separator symbol in the byte order).
pub const BYTE_VIRTUAL_END_ALPHABET: Alphabet = Alphabet {
    name: "byte_virtual_end256",
    sigma: 256,
    content_min: 1,
    content_max: 255,
    sep_id: 0,
    term_id: 0,
    levels: 8,
    word_bits: 8,
};

/// Next-token branch classification for a token virtual-END occurrence.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TokenVirtualEndBranch {
    /// Interior occurrence: next content code decodes to this public token ID.
    NextToken(u32),
    /// Occurrence ends at a document end: query reports the virtual SEP branch.
    DocEndVirtualSep,
}

/// Document boundaries shared by both alphabets. The coordinate space is the
/// policy's symbol order: raw byte offsets for `ByteVirtualEnd` (documents
/// cover `[start, end)` and the virtual END at `corpus_len` is outside every
/// document), content-token ordinals `0..=token_count` for `TokenVirtualEnd`
/// (empty documents allowed with `start == end`, contiguous starts/ends, the
/// virtual END at `corpus_len` is outside every document), and tape symbol
/// offsets for `TokenStructural` (document content covers `[start, end)`, the
/// SEP symbol is at `end`, and the next document starts at `end + 1`; empty
/// documents have `start == end`).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct DocumentTable {
    pub policy: BoundaryPolicy,
    pub starts: Vec<u64>,
    pub ends: Vec<u64>,
    pub corpus_len: u64,
}

impl DocumentTable {
    /// Build a byte document table from XSEP-style document starts: the first
    /// start is 0, starts are strictly increasing and all below `corpus_len`,
    /// and the last document ends at `corpus_len`. Document context is clamped
    /// at the table's ends; it never changes suffix order.
    pub fn from_byte_docs(corpus_len: u64, starts: &[u64], unused_end_byte: u8) -> Result<Self> {
        ensure!(
            corpus_len > 0,
            "SYMBOL_BOUNDARY_INVALID: raw byte tape is empty"
        );
        ensure!(
            !starts.is_empty() && starts[0] == 0,
            "SYMBOL_BOUNDARY_INVALID: byte document table must start at offset zero"
        );
        let mut ends = Vec::with_capacity(starts.len());
        for (i, &start) in starts.iter().enumerate() {
            let end = starts.get(i + 1).copied().unwrap_or(corpus_len);
            ensure!(
                start < end && end <= corpus_len,
                "SYMBOL_BOUNDARY_INVALID: byte document {i} has an invalid extent"
            );
            ends.push(end);
        }
        let table = Self {
            policy: BoundaryPolicy::ByteVirtualEnd { unused_end_byte },
            starts: starts.to_vec(),
            ends,
            corpus_len,
        };
        table.validate()?;
        Ok(table)
    }

    /// Build a token virtual-END document table from per-document content-token
    /// counts. Coordinate space is content-token ordinals `0..=token_count`;
    /// empty documents have `start == end` and the table is contiguous.
    pub fn from_token_virtual_counts(policy: BoundaryPolicy, doc_counts: &[u32]) -> Result<Self> {
        ensure!(
            policy.is_token_virtual_end(),
            "SYMBOL_BOUNDARY_INVALID: token virtual counts require a TokenVirtualEnd policy"
        );
        let mut starts = Vec::with_capacity(doc_counts.len());
        let mut ends = Vec::with_capacity(doc_counts.len());
        let mut at = 0u64;
        for (d, &cnt) in doc_counts.iter().enumerate() {
            starts.push(at);
            let end = at.checked_add(u64::from(cnt)).ok_or_else(|| {
                anyhow::anyhow!("TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: document extent overflow at {d}")
            })?;
            ends.push(end);
            at = end;
        }
        let table = Self {
            policy,
            starts,
            ends,
            corpus_len: at,
        };
        table.validate()?;
        Ok(table)
    }

    /// Build a token virtual-END document table from a disk docs spool.
    pub fn from_token_virtual_spool(policy: BoundaryPolicy, spool: &DocsSpool) -> Result<Self> {
        ensure!(
            policy.is_token_virtual_end(),
            "SYMBOL_BOUNDARY_INVALID: token virtual spool requires a TokenVirtualEnd policy"
        );
        let mut starts = Vec::new();
        let mut ends = Vec::new();
        let mut expect_first = 0u64;
        spool.for_each_row(|tf, cnt, empty, d| {
            ensure!(
                tf == expect_first,
                "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: document spool row {d} token_first {tf} != {expect_first}"
            );
            ensure!(
                empty == (cnt == 0),
                "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: document spool row {d} empty flag mismatch"
            );
            let end = tf.checked_add(u64::from(cnt)).ok_or_else(|| {
                anyhow::anyhow!("TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: document extent overflow at {d}")
            })?;
            starts.push(tf);
            ends.push(end);
            expect_first = end;
            Ok(())
        })?;
        ensure!(
            starts.len() as u64 == spool.doc_count && expect_first == spool.token_count,
            "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: document spool counts disagree with header"
        );
        let table = Self {
            policy,
            starts,
            ends,
            corpus_len: spool.token_count,
        };
        table.validate()?;
        Ok(table)
    }

    /// Build the token document table from the in-memory `SymbolTape` rows. The
    /// token policy is explicit and validates against the tape's symbol count.
    pub fn from_token_rows(
        policy: BoundaryPolicy,
        rows: &[DocRow],
        symbol_count: u64,
    ) -> Result<Self> {
        match policy {
            BoundaryPolicy::TokenStructural { sep_id, term_id } => {
                ensure!(sep_id != term_id, "SYMBOL_BOUNDARY_INVALID: SEP and TERM collide");
                ensure!(
                    !rows.is_empty() && symbol_count > 1,
                    "SYMBOL_BOUNDARY_INVALID: token document table is empty"
                );
                let starts: Vec<u64> = rows.iter().map(|r| r.content_start).collect();
                let ends: Vec<u64> = rows.iter().map(|r| r.content_end).collect();
                let table = Self {
                    policy,
                    starts,
                    ends,
                    corpus_len: symbol_count,
                };
                table.validate()?;
                Ok(table)
            }
            BoundaryPolicy::TokenVirtualEnd { .. } => {
                let starts: Vec<u64> = rows.iter().map(|r| r.content_start).collect();
                let ends: Vec<u64> = rows.iter().map(|r| r.content_end).collect();
                let token_count = ends.last().copied().unwrap_or(0);
                ensure!(
                    symbol_count == token_count + 1,
                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: virtual-END tape must add one END row"
                );
                let table = Self {
                    policy,
                    starts,
                    ends,
                    corpus_len: token_count,
                };
                table.validate()?;
                Ok(table)
            }
            BoundaryPolicy::ByteVirtualEnd { .. } => {
                bail!("SYMBOL_BOUNDARY_INVALID: token rows require a TokenVirtualEnd or TokenStructural policy")
            }
        }
    }

    /// Validate the boundary shape for this policy.
    pub fn validate(&self) -> Result<()> {
        ensure!(
            self.starts.len() == self.ends.len(),
            "SYMBOL_BOUNDARY_INVALID: document table length mismatch"
        );
        match self.policy {
            BoundaryPolicy::ByteVirtualEnd { unused_end_byte: _ } => {
                ensure!(
                    !self.starts.is_empty() && self.starts[0] == 0,
                    "SYMBOL_BOUNDARY_INVALID: byte document table must start at zero"
                );
                ensure!(
                    self.corpus_len > 0 && self.ends.last().copied() == Some(self.corpus_len),
                    "SYMBOL_BOUNDARY_INVALID: byte documents must end at corpus_len"
                );
                for i in 0..self.starts.len() {
                    ensure!(
                        self.starts[i] < self.ends[i],
                        "SYMBOL_BOUNDARY_INVALID: empty byte document {i}"
                    );
                    if i + 1 < self.starts.len() {
                        ensure!(
                            self.starts[i + 1] == self.ends[i],
                            "SYMBOL_BOUNDARY_INVALID: byte documents are not contiguous"
                        );
                    }
                }
            }
            BoundaryPolicy::TokenStructural { sep_id, term_id } => {
                ensure!(sep_id != term_id, "SYMBOL_BOUNDARY_INVALID: SEP and TERM collide");
                ensure!(
                    !self.starts.is_empty() && self.starts[0] == 0,
                    "SYMBOL_BOUNDARY_INVALID: first document must start at zero"
                );
                ensure!(
                    self.ends.last().copied().and_then(|e| e.checked_add(2))
                        == Some(self.corpus_len),
                    "SYMBOL_BOUNDARY_INVALID: token tape must end with SEP then TERM"
                );
                for i in 0..self.starts.len() {
                    ensure!(
                        self.starts[i] <= self.ends[i],
                        "SYMBOL_BOUNDARY_INVALID: token document {i} ends before it starts"
                    );
                    if i + 1 < self.starts.len() {
                        ensure!(
                            self.starts[i + 1] == self.ends[i] + 1,
                            "SYMBOL_BOUNDARY_INVALID: token SEP must sit between documents"
                        );
                    }
                }
            }
            BoundaryPolicy::TokenVirtualEnd {
                end_id,
                content_min,
                content_max,
            } => {
                ensure!(
                    end_id == TOKEN_VIRTUAL_END_CODE
                        && content_min == TOKEN_VIRTUAL_END_CONTENT_MIN
                        && content_max == TOKEN_VIRTUAL_END_CONTENT_MAX,
                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: token virtual-END policy encoding mismatch"
                );
                if self.starts.is_empty() {
                    ensure!(
                        self.corpus_len == 0 && self.ends.is_empty(),
                        "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: empty token document table must have zero corpus length"
                    );
                } else {
                    ensure!(
                        self.starts[0] == 0,
                        "SYMBOL_BOUNDARY_INVALID: first document must start at zero"
                    );
                    ensure!(
                        self.ends.last().copied() == Some(self.corpus_len),
                        "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: token documents must end at token_count"
                    );
                    for i in 0..self.starts.len() {
                        ensure!(
                            self.starts[i] <= self.ends[i] && self.ends[i] <= self.corpus_len,
                            "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: token document {i} has an invalid extent"
                        );
                        if i + 1 < self.starts.len() {
                            ensure!(
                                self.starts[i + 1] == self.ends[i],
                                "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: token documents are not contiguous"
                            );
                        }
                    }
                }
            }
        }
        Ok(())
    }

    pub fn doc_count(&self) -> usize {
        self.starts.len()
    }

    /// `(start, end)` of document `doc`.
    pub fn doc_bounds(&self, doc: u64) -> Option<(u64, u64)> {
        let i = usize::try_from(doc).ok()?;
        Some((*self.starts.get(i)?, *self.ends.get(i)?))
    }

    /// Document owning symbol position `pos` and the remaining symbols before
    /// that document's end. Positions at a SEP, TERM, token virtual END, or
    /// the byte virtual END are outside any document (`None`); context is
    /// clamped at document ends.
    pub fn locate(&self, pos: u64) -> Option<(u64, u64)> {
        let next = self.starts.partition_point(|&s| s <= pos);
        let doc = next.checked_sub(1)?;
        if pos < self.ends[doc] {
            Some((doc as u64, self.ends[doc] - pos))
        } else {
            None
        }
    }

    /// True when `pos` is a document end coordinate (including empty-document
    /// ends and the final document end at `corpus_len`).
    pub fn is_document_end(&self, pos: u64) -> bool {
        self.ends.binary_search(&pos).is_ok()
    }

    /// NO-CROSS: true iff `[pos, pos + depth)` lies wholly inside one document.
    /// The virtual END position is outside every document and a depth-0 span is
    /// not an occurrence. Document boundaries clamp context; they never change
    /// suffix order.
    pub fn contains_interval(&self, pos: u64, depth: u64) -> bool {
        depth > 0 && self.locate(pos).is_some_and(|(_, remaining)| depth <= remaining)
    }

    /// Context depth clamped at the containing document's end (`NO-CROSS`):
    /// `min(depth, end_d - pos)`. `None` at a SEP, TERM, virtual END or any
    /// position outside every document.
    pub fn clamp_document_context(&self, pos: u64, depth: u64) -> Option<u64> {
        self.locate(pos).map(|(_, remaining)| remaining.min(depth))
    }

    /// Classify the virtual next-token branch of a token virtual-END occurrence
    /// `[pattern_start, pattern_end)`. The occurrence must lie inside one
    /// document (NO-CROSS); a document end is reported as the virtual SEP branch
    /// (same logical `end_is_doc_end` semantics as the structural policy, with no
    /// `SEP` symbol in the tape), otherwise `next_tape_code` must be a content
    /// code and is decoded to its public token ID.
    pub fn classify_token_virtual_end_branch(
        &self,
        pattern_start: u64,
        pattern_end: u64,
        next_tape_code: u32,
    ) -> Result<TokenVirtualEndBranch> {
        let (end_id, content_min, content_max) = match self.policy {
            BoundaryPolicy::TokenVirtualEnd {
                end_id,
                content_min,
                content_max,
            } => (end_id, content_min, content_max),
            _ => bail!(
                "SYMBOL_BOUNDARY_INVALID: branch classification requires a TokenVirtualEnd policy"
            ),
        };
        ensure!(
            pattern_start < pattern_end,
            "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: empty or reversed occurrence interval [{pattern_start},{pattern_end})"
        );
        let (doc, _) = self.locate(pattern_start).ok_or_else(|| {
            anyhow::anyhow!(
                "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: occurrence start {pattern_start} is outside every document"
            )
        })?;
        let (_, doc_end) = self
            .doc_bounds(doc)
            .ok_or_else(|| anyhow::anyhow!("TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: missing document {doc}"))?;
        ensure!(
            pattern_end <= doc_end,
            "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: occurrence [{pattern_start},{pattern_end}) crosses document boundary at {doc_end}"
        );
        if pattern_end == doc_end {
            return Ok(TokenVirtualEndBranch::DocEndVirtualSep);
        }
        ensure!(
            next_tape_code != end_id,
            "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: virtual END {end_id} cannot follow an interior content position"
        );
        ensure!(
            next_tape_code >= content_min && next_tape_code <= content_max,
            "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: next tape code {next_tape_code} is not a content token"
        );
        Ok(TokenVirtualEndBranch::NextToken(next_tape_code - content_min))
    }

    /// Validate a constructed tape against this policy's basic shape.
    pub fn validate_tape(&self, tape: &SymbolTape) -> Result<()> {
        match self.policy {
            BoundaryPolicy::TokenStructural { sep_id, term_id } => {
                ensure!(
                    tape.policy == self.policy,
                    "SYMBOL_BOUNDARY_INVALID: tape policy differs from document table"
                );
                ensure!(
                    tape.symbol_count == self.corpus_len,
                    "SYMBOL_BOUNDARY_INVALID: tape symbol count differs from document table"
                );
                ensure!(
                    tape.alphabet.sep_id == sep_id && tape.alphabet.term_id == term_id,
                    "SYMBOL_BOUNDARY_INVALID: token alphabet disagrees with policy"
                );
                ensure!(
                    tape.separator_count == self.doc_count() as u64,
                    "SYMBOL_BOUNDARY_INVALID: token SEP count differs from document count"
                );
                ensure!(
                    tape.global_terminator_count == 1,
                    "SYMBOL_BOUNDARY_INVALID: token tape needs one global TERM"
                );
            }
            BoundaryPolicy::TokenVirtualEnd {
                end_id,
                content_min,
                content_max,
            } => {
                ensure!(
                    tape.policy == self.policy,
                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: tape policy differs from document table"
                );
                ensure!(
                    tape.alphabet.term_id == end_id
                        && tape.alphabet.content_min == content_min
                        && tape.alphabet.content_max == content_max
                        && u64::from(content_max) + 1 == u64::from(tape.alphabet.sigma),
                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: token alphabet disagrees with virtual-END policy"
                );
                ensure!(
                    tape.token_count == self.corpus_len,
                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: tape token count differs from document table"
                );
                ensure!(
                    tape.doc_count == self.doc_count() as u64,
                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: tape document count differs from document table"
                );
                ensure!(
                    tape.symbol_count == self.corpus_len + 1,
                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: token tape must add one virtual END row"
                );
                ensure!(
                    tape.separator_count == 0,
                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: token virtual-END tape inserts no SEP"
                );
                ensure!(
                    tape.global_terminator_count == 1,
                    "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: token virtual-END tape needs one END sentinel"
                );
                if !tape.symbols.is_empty() {
                    ensure!(
                        tape.symbols.last().copied() == Some(end_id),
                        "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: token virtual-END tape must end at END"
                    );
                    let mut ends = 0u64;
                    for (p, &v) in tape.symbols.iter().enumerate() {
                        if v == end_id {
                            ensure!(
                                p + 1 == tape.symbols.len(),
                                "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: virtual END must be the single final symbol"
                            );
                            ends += 1;
                        } else {
                            ensure!(
                                v >= content_min && v <= content_max,
                                "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: non-content symbol {v} in token virtual-END tape"
                            );
                        }
                    }
                    ensure!(
                        ends == 1,
                        "TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID: token virtual-END tape has more than one END"
                    );
                }
            }
            BoundaryPolicy::ByteVirtualEnd { unused_end_byte } => {
                ensure!(
                    tape.policy == self.policy,
                    "SYMBOL_BOUNDARY_INVALID: tape policy differs from document table"
                );
                ensure!(
                    tape.alphabet == BYTE_VIRTUAL_END_ALPHABET,
                    "SYMBOL_BOUNDARY_INVALID: byte tape alphabet mismatch"
                );
                ensure!(
                    tape.symbol_count == self.corpus_len + 1,
                    "SYMBOL_BOUNDARY_INVALID: byte tape must add one virtual END row"
                );
                ensure!(
                    tape.token_count == self.corpus_len,
                    "SYMBOL_BOUNDARY_INVALID: byte tape token count differs from document table"
                );
                ensure!(
                    tape.doc_count == self.doc_count() as u64,
                    "SYMBOL_BOUNDARY_INVALID: byte tape document count differs from document table"
                );
                ensure!(
                    tape.separator_count == 0,
                    "SYMBOL_BOUNDARY_INVALID: byte virtual-END tape inserts no SEP"
                );
                ensure!(
                    tape.global_terminator_count == 1,
                    "SYMBOL_BOUNDARY_INVALID: byte virtual-END tape needs one END sentinel"
                );
                ensure!(
                    tape.alphabet.term_id == 0,
                    "SYMBOL_BOUNDARY_INVALID: byte virtual END must be symbol zero"
                );
                if let Some(raw) = &tape.raw_q {
                    ensure!(
                        tape.symbols.is_empty(),
                        "SYMBOL_BOUNDARY_INVALID: raw-backed byte tape must not hold an S vector"
                    );
                    ensure!(
                        tape.q_column.is_none(),
                        "SYMBOL_BOUNDARY_INVALID: raw-backed byte tape must not hold a Q column"
                    );
                    ensure!(
                        raw.raw_len == self.corpus_len,
                        "SYMBOL_BOUNDARY_INVALID: raw-backed byte tape length differs from document table"
                    );
                    ensure!(
                        raw.map.unused_end_byte() == unused_end_byte,
                        "SYMBOL_BOUNDARY_INVALID: raw-backed byte code map END byte mismatch"
                    );
                    ensure!(
                        raw.map.content_codes() >= 1 && raw.map.content_codes() <= 255,
                        "SYMBOL_BOUNDARY_INVALID: raw-backed byte code map content codes out of range"
                    );
                } else {
                    ensure!(
                        tape.symbols.last().copied() == Some(0),
                        "SYMBOL_BOUNDARY_INVALID: byte virtual-END tape must end at END"
                    );
                    ensure!(
                        tape.symbols.iter().filter(|&&s| s == 0).count() == 1,
                        "SYMBOL_BOUNDARY_INVALID: byte virtual-END tape has more than one END"
                    );
                }
            }
        }
        Ok(())
    }
}

/// Dense order-preserving byte-to-code map for a byte virtual-END tape:
/// symbol `0` is the single virtual END; present raw byte values map in
/// ascending raw-byte order to codes `1..=h`; absent raw byte values have no
/// content code. This is the SXI2 `CodeMap` order embedding for every symbol
/// that can appear in the ordered tape (`CorpusCodes` additionally assigns
/// absent bytes unused codes above `h`, which never occur in BWT/C/wavelet/SA).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ByteVirtualEndCodeMap {
    raw_code: [u8; 256],
    code_raw: [u8; 256],
    content_codes: u8,
    unused_end_byte: u8,
}

impl ByteVirtualEndCodeMap {
    /// Build the map from a raw byte slice (one histogram pass, no copy kept).
    pub fn from_raw(raw: &[u8], unused_end_byte: u8) -> Result<Self> {
        ensure!(
            !raw.is_empty(),
            "SYMBOL_BOUNDARY_INVALID: raw byte tape is empty"
        );
        let mut present = [false; 256];
        for &b in raw {
            present[b as usize] = true;
        }
        Self::from_present(present, unused_end_byte)
    }

    /// Build the map from an already-computed present-byte histogram.
    pub fn from_present(present: [bool; 256], unused_end_byte: u8) -> Result<Self> {
        ensure!(
            present.iter().any(|&p| p),
            "SYMBOL_BOUNDARY_INVALID: raw byte tape is empty"
        );
        ensure!(
            !present[unused_end_byte as usize],
            "SYMBOL_BOUNDARY_INVALID: unused END byte {unused_end_byte} occurs in raw tape"
        );
        ensure!(
            present.iter().filter(|&&p| p).count() <= 255,
            "SYMBOL_BOUNDARY_INVALID: all 256 raw byte values present, SXI2 v10 needs an absent END code"
        );
        let mut raw_code = [0u8; 256];
        let mut code_raw = [0u8; 256];
        let mut next = 1u32;
        for (b, &seen) in present.iter().enumerate() {
            if seen {
                ensure!(
                    next < 256,
                    "SYMBOL_BOUNDARY_INVALID: too many content byte values"
                );
                raw_code[b] = next as u8;
                code_raw[next as usize] = b as u8;
                next += 1;
            }
        }
        Ok(Self {
            raw_code,
            code_raw,
            content_codes: (next - 1) as u8,
            unused_end_byte,
        })
    }

    /// Number of dense content codes `h` (`1..=h`); `0` is always the END.
    pub fn content_codes(&self) -> u32 {
        u32::from(self.content_codes)
    }

    pub fn unused_end_byte(&self) -> u8 {
        self.unused_end_byte
    }

    /// Dense code of a present raw byte.
    pub fn code(&self, raw: u8) -> Result<u32> {
        let code = self.raw_code[raw as usize];
        ensure!(
            code != 0,
            "SYMBOL_BOUNDARY_INVALID: raw byte {raw} is not present in the tape"
        );
        Ok(u32::from(code))
    }

    /// Raw byte of a dense content code `1..=h`.
    pub fn raw(&self, code: u32) -> Result<u8> {
        ensure!(
            code >= 1 && code <= u32::from(self.content_codes),
            "SYMBOL_BOUNDARY_INVALID: code {code} is not a content byte"
        );
        Ok(self.code_raw[code as usize])
    }

    /// SXI2 row-43 predecessor byte for a BWT code: END code `0` maps to the
    /// structural END sentinel `256`; content codes map to their raw byte.
    pub fn predecessor_raw(&self, code: u32) -> Result<u16> {
        if code == 0 {
            return Ok(256);
        }
        Ok(u16::from(self.raw(code)?))
    }

    /// Dense code for a raw byte already proven present in the backing raw
    /// file by [`Self::from_raw`]/[`Self::from_file`]. A missing byte maps to
    /// `0`, which callers treat as `SYMBOL_BOUNDARY_INVALID`.
    #[inline]
    pub(crate) fn code_unchecked(&self, raw: u8) -> u32 {
        u32::from(self.raw_code[raw as usize])
    }

    /// Build the map from a raw file in one bounded sequential present-byte
    /// scan; returns the map and raw byte length. No raw copy is retained.
    pub fn from_file(path: &Path, unused_end_byte: u8) -> Result<(Self, u64)> {
        let file = File::open(path)?;
        let len = file.metadata()?.len();
        ensure!(
            len > 0,
            "SYMBOL_BOUNDARY_INVALID: raw byte tape is empty"
        );
        let present = scan_present_bytes(&file, len)?;
        let map = Self::from_present(present, unused_end_byte)?;
        Ok((map, len))
    }
}

fn xsep_u32(bytes: &[u8], off: usize) -> u32 {
    u32::from_le_bytes(bytes[off..off + 4].try_into().unwrap())
}

fn xsep_u64(bytes: &[u8], off: usize) -> u64 {
    u64::from_le_bytes(bytes[off..off + 8].try_into().unwrap())
}

/// Decode the document starts of an XSEP v1 `seps.bin` image that begin inside
/// a `corpus_len` byte raw text. A covering map (`corpus_bytes >= corpus_len`)
/// is accepted and truncated at the raw prefix exactly like the product
/// document map: starts are absolute offsets from byte 0, and the first start
/// at or past `corpus_len` ends this text's document set. The whole map is
/// validated fail-closed (`XSEP` magic/version/stride/layout/base=0, monotone
/// nonduplicate starts, anchors).
pub fn xsep_byte_document_starts(xsep: &[u8], corpus_len: u64) -> Result<Vec<u64>> {
    ensure!(
        corpus_len > 0,
        "SYMBOL_BOUNDARY_INVALID: raw byte tape is empty"
    );
    ensure!(
        xsep.len() >= 48 && &xsep[..4] == b"XSEP",
        "SYMBOL_BOUNDARY_INVALID: xsep map is not an XSEP file"
    );
    ensure!(
        xsep_u32(xsep, 4) == 1,
        "SYMBOL_BOUNDARY_INVALID: xsep version is not 1"
    );
    let stride = u64::from(xsep_u32(xsep, 12));
    ensure!(
        (1..=4096).contains(&stride),
        "SYMBOL_BOUNDARY_INVALID: xsep anchor stride {stride} is not 1..=4096"
    );
    let docs = xsep_u64(xsep, 16);
    let corpus_bytes = xsep_u64(xsep, 24);
    let anchors = xsep_u64(xsep, 32);
    let base = xsep_u64(xsep, 40);
    ensure!(
        docs >= 1 && docs <= u64::from(u32::MAX),
        "SYMBOL_BOUNDARY_INVALID: xsep doc_count {docs} is not 1..=u32::MAX"
    );
    ensure!(
        corpus_bytes >= corpus_len,
        "SYMBOL_BOUNDARY_INVALID: xsep covers corpus_bytes={corpus_bytes}, less than raw text {corpus_len}"
    );
    ensure!(
        anchors == docs.div_ceil(stride)
            && xsep.len() as u64 == 48 + 4 * docs + 8 * anchors,
        "SYMBOL_BOUNDARY_INVALID: xsep counts or file length do not match the v1 layout"
    );
    ensure!(
        base == 0,
        "SYMBOL_BOUNDARY_INVALID: xsep base field {base} is not 0"
    );
    let deltas_off = 48usize;
    let anchors_off = 48 + 4 * docs as usize;
    let mut start = 0u64;
    let mut starts = Vec::new();
    for i in 0..docs {
        let delta = u64::from(xsep_u32(xsep, deltas_off + 4 * i as usize));
        if i > 0 && delta == 0 {
            bail!("SYMBOL_BOUNDARY_INVALID: xsep document {i} has the same start as its predecessor");
        }
        if i == 0 && delta != 0 {
            bail!("SYMBOL_BOUNDARY_INVALID: xsep first document does not start at byte zero");
        }
        start = start
            .checked_add(delta)
            .ok_or_else(|| anyhow::anyhow!("SYMBOL_BOUNDARY_INVALID: xsep start overflow at document {i}"))?;
        ensure!(
            start < corpus_bytes,
            "SYMBOL_BOUNDARY_INVALID: xsep document {i} starts at {start}, at or past corpus_bytes={corpus_bytes}"
        );
        if i % stride == 0 {
            let anchor = xsep_u64(xsep, anchors_off + 8 * (i / stride) as usize);
            ensure!(
                anchor == start,
                "SYMBOL_BOUNDARY_INVALID: xsep anchor {} says {anchor}, delta stream says {start}",
                i / stride
            );
        }
        if start < corpus_len {
            starts.push(start);
        }
    }
    ensure!(
        !starts.is_empty() && starts[0] == 0,
        "SYMBOL_BOUNDARY_INVALID: xsep provides no document start for the raw text"
    );
    Ok(starts)
}

/// One bounded sequential present-byte scan over a raw file.
fn scan_present_bytes(file: &File, len: u64) -> Result<[bool; 256]> {
    let mut present = [false; 256];
    let mut buf = vec![0u8; 1 << 20];
    let mut off = 0u64;
    while off < len {
        let take = ((len - off) as usize).min(buf.len());
        read_file_at_full(file, off, &mut buf[..take])?;
        for &b in &buf[..take] {
            present[b as usize] = true;
        }
        off += take as u64;
    }
    Ok(present)
}

/// Read the whole file into `buf` from `off` with bounded `pread` calls.
fn read_file_at_full(file: &File, mut off: u64, mut buf: &mut [u8]) -> Result<()> {
    while !buf.is_empty() {
        let n = file.read_at(buf, off)?;
        ensure!(n > 0, "SYMBOL_BOUNDARY_INVALID: short raw read at offset {off}");
        off += n as u64;
        buf = &mut buf[n..];
    }
    Ok(())
}

/// No-copy prototype source for the generic index-order tape
/// `Q = T_codes ++ [END]` of a `ByteVirtualEnd` tape.
///
/// `Q[i]` is the dense code of raw byte `i` for `0 <= i < raw_len` and the
/// virtual END code `0` at `i == raw_len`. The raw bytes remain the only copy
/// of the text: the source holds either a borrowed raw slice or an open raw
/// file, the fixed 256-entry code map, and one fixed-size block cache; it
/// never materializes `Q.ids`, an `S` symbol vector, or a second raw copy.
/// Reads are in raw storage order (ascending raw offset == ascending `Q`
/// index), and the file-backed form keeps only a fixed cache independent of
/// `raw_len`.
pub const BYTE_VIRTUAL_END_Q_BLOCK_BYTES: usize = 4096;
pub const BYTE_VIRTUAL_END_Q_CACHE_SLOTS: usize = 16;

enum RawQBacking<'a> {
    Slice(&'a [u8]),
    File { file: File },
}

pub struct ByteVirtualEndRawQ<'a> {
    backing: RawQBacking<'a>,
    raw_len: u64,
    map: ByteVirtualEndCodeMap,
    cache: Vec<Vec<u8>>,
    cache_tag: Vec<u64>,
    cache_len: Vec<usize>,
    block_reads: u64,
    bytes_read: u64,
}

impl<'a> ByteVirtualEndRawQ<'a> {
    fn from_map_and_docs(
        backing: RawQBacking<'a>,
        raw_len: u64,
        map: ByteVirtualEndCodeMap,
        xsep: &[u8],
        unused_end_byte: u8,
    ) -> Result<(Self, DocumentTable)> {
        let starts = xsep_byte_document_starts(xsep, raw_len)?;
        let docs = DocumentTable::from_byte_docs(raw_len, &starts, unused_end_byte)?;
        let (cache, cache_tag, cache_len) = match backing {
            RawQBacking::File { .. } => (
                (0..BYTE_VIRTUAL_END_Q_CACHE_SLOTS)
                    .map(|_| vec![0u8; BYTE_VIRTUAL_END_Q_BLOCK_BYTES])
                    .collect(),
                vec![u64::MAX; BYTE_VIRTUAL_END_Q_CACHE_SLOTS],
                vec![0usize; BYTE_VIRTUAL_END_Q_CACHE_SLOTS],
            ),
            RawQBacking::Slice(_) => (Vec::new(), Vec::new(), Vec::new()),
        };
        Ok((
            Self {
                backing,
                raw_len,
                map,
                cache,
                cache_tag,
                cache_len,
                block_reads: 0,
                bytes_read: 0,
            },
            docs,
        ))
    }

    /// Borrow a raw byte slice as the only text copy (lab/fixture form).
    pub fn from_bytes(raw: &'a [u8], xsep: &[u8], unused_end_byte: u8) -> Result<(Self, DocumentTable)> {
        ensure!(
            !raw.is_empty(),
            "SYMBOL_BOUNDARY_INVALID: raw byte tape is empty"
        );
        let map = ByteVirtualEndCodeMap::from_raw(raw, unused_end_byte)?;
        Self::from_map_and_docs(
            RawQBacking::Slice(raw),
            raw.len() as u64,
            map,
            xsep,
            unused_end_byte,
        )
    }

    /// Open an immutable raw file in place (product form): one bounded
    /// sequential present-byte scan builds the map, then only the fixed block
    /// cache is read on demand; no raw copy or Q column is created.
    pub fn from_file(path: &Path, xsep: &[u8], unused_end_byte: u8) -> Result<(Self, DocumentTable)> {
        let file = File::open(path)?;
        let len = file.metadata()?.len();
        ensure!(
            len > 0,
            "SYMBOL_BOUNDARY_INVALID: raw byte tape is empty"
        );
        let present = scan_present_bytes(&file, len)?;
        let map = ByteVirtualEndCodeMap::from_present(present, unused_end_byte)?;
        Self::from_map_and_docs(
            RawQBacking::File { file },
            len,
            map,
            xsep,
            unused_end_byte,
        )
    }

    /// Total `Q` symbols: `raw_len` content codes plus the virtual END.
    pub fn n(&self) -> u64 {
        self.raw_len + 1
    }

    pub fn raw_len(&self) -> u64 {
        self.raw_len
    }

    pub fn code_map(&self) -> &ByteVirtualEndCodeMap {
        &self.map
    }

    /// Number of bounded raw blocks read from the backing file.
    pub fn block_reads(&self) -> u64 {
        self.block_reads
    }

    /// Bytes read from the backing file through the block cache.
    pub fn bytes_read(&self) -> u64 {
        self.bytes_read
    }

    /// Fixed resident bytes of the source representation (code map + cache).
    pub fn resident_bytes(&self) -> u64 {
        (std::mem::size_of::<Self>()
            + self.cache.iter().map(Vec::capacity).sum::<usize>()
            + self.cache_tag.capacity() * std::mem::size_of::<u64>()
            + self.cache_len.capacity() * std::mem::size_of::<usize>()) as u64
    }

    fn load_block(&mut self, block: u64) -> Result<usize> {
        let slot = (block as usize) % self.cache.len();
        if self.cache_tag[slot] == block {
            return Ok(self.cache_len[slot]);
        }
        let start = block * BYTE_VIRTUAL_END_Q_BLOCK_BYTES as u64;
        let take = (self.raw_len - start).min(BYTE_VIRTUAL_END_Q_BLOCK_BYTES as u64) as usize;
        let Self {
            backing,
            cache,
            cache_tag,
            cache_len,
            block_reads,
            bytes_read,
            ..
        } = self;
        let RawQBacking::File { file } = backing else {
            bail!("SYMBOL_BOUNDARY_INVALID: raw block cache requires a file backing");
        };
        read_file_at_full(file, start, &mut cache[slot][..take])?;
        cache_tag[slot] = block;
        cache_len[slot] = take;
        *block_reads += 1;
        *bytes_read += take as u64;
        Ok(take)
    }

    fn raw_byte(&mut self, off: u64) -> Result<u8> {
        ensure!(
            off < self.raw_len,
            "SYMBOL_BOUNDARY_INVALID: raw byte offset {off} outside raw tape of {} bytes",
            self.raw_len
        );
        if matches!(self.backing, RawQBacking::Slice(_)) {
            let raw = match &self.backing {
                RawQBacking::Slice(raw) => *raw,
                RawQBacking::File { .. } => unreachable!(),
            };
            return Ok(raw[off as usize]);
        }
        let block = off / BYTE_VIRTUAL_END_Q_BLOCK_BYTES as u64;
        let valid = self.load_block(block)?;
        let within = (off % BYTE_VIRTUAL_END_Q_BLOCK_BYTES as u64) as usize;
        ensure!(
            within < valid,
            "SYMBOL_BOUNDARY_INVALID: raw block cache short read at {off}"
        );
        let slot = (block as usize) % self.cache.len();
        Ok(self.cache[slot][within])
    }

    /// Address one `Q` symbol without materializing the tape.
    pub fn get(&mut self, i: u64) -> Result<u32> {
        ensure!(
            i <= self.raw_len,
            "SYMBOL_BOUNDARY_INVALID: Q index {i} outside byte virtual-END tape of {} symbols",
            self.n()
        );
        if i == self.raw_len {
            return Ok(0);
        }
        let raw = self.raw_byte(i)?;
        Ok(self.map.code_unchecked(raw))
    }

    /// Fill a contiguous `Q` range; the file-backed form reads raw blocks in
    /// storage order through the fixed cache.
    pub fn fill(&mut self, start: u64, out: &mut [u32]) -> Result<()> {
        let end = start
            .checked_add(out.len() as u64)
            .ok_or_else(|| anyhow::anyhow!("SYMBOL_BOUNDARY_INVALID: Q range overflow"))?;
        ensure!(
            end <= self.n(),
            "SYMBOL_BOUNDARY_INVALID: Q range {start}..{end} outside byte virtual-END tape of {} symbols",
            self.n()
        );
        let mut done = 0usize;
        while done < out.len() {
            let i = start + done as u64;
            if i == self.raw_len {
                out[done] = 0;
                done += 1;
                continue;
            }
            if matches!(self.backing, RawQBacking::Slice(_)) {
                let raw = match &self.backing {
                    RawQBacking::Slice(raw) => *raw,
                    RawQBacking::File { .. } => unreachable!(),
                };
                let take = (out.len() - done).min((self.raw_len - i) as usize);
                let lo = i as usize;
                for j in 0..take {
                    out[done + j] = self.map.code_unchecked(raw[lo + j]);
                }
                done += take;
                continue;
            }
            let block = i / BYTE_VIRTUAL_END_Q_BLOCK_BYTES as u64;
            let valid = self.load_block(block)?;
            let within = (i % BYTE_VIRTUAL_END_Q_BLOCK_BYTES as u64) as usize;
            let take = (out.len() - done).min(valid - within);
            let slot = (block as usize) % self.cache.len();
            for j in 0..take {
                out[done + j] = self.map.code_unchecked(self.cache[slot][within + j]);
            }
            done += take;
        }
        Ok(())
    }

    /// Fill raw bytes from the same no-copy source (LCP sideband / m20 context
    /// lookahead), bounded by the same fixed cache.
    pub fn fill_raw(&mut self, start: u64, out: &mut [u8]) -> Result<()> {
        let end = start
            .checked_add(out.len() as u64)
            .ok_or_else(|| anyhow::anyhow!("SYMBOL_BOUNDARY_INVALID: raw range overflow"))?;
        ensure!(
            end <= self.raw_len,
            "SYMBOL_BOUNDARY_INVALID: raw range {start}..{end} outside raw tape of {} bytes",
            self.raw_len
        );
        let mut done = 0usize;
        while done < out.len() {
            let i = start + done as u64;
            if matches!(self.backing, RawQBacking::Slice(_)) {
                let raw = match &self.backing {
                    RawQBacking::Slice(raw) => *raw,
                    RawQBacking::File { .. } => unreachable!(),
                };
                let take = out.len() - done;
                out[done..].copy_from_slice(&raw[i as usize..i as usize + take]);
                done += take;
                continue;
            }
            let block = i / BYTE_VIRTUAL_END_Q_BLOCK_BYTES as u64;
            let valid = self.load_block(block)?;
            let within = (i % BYTE_VIRTUAL_END_Q_BLOCK_BYTES as u64) as usize;
            let take = (out.len() - done).min(valid - within);
            let slot = (block as usize) % self.cache.len();
            out[done..done + take]
                .copy_from_slice(&self.cache[slot][within..within + take]);
            done += take;
        }
        Ok(())
    }

    /// Cyclic `Q` predecessor code for the row whose suffix position is
    /// `suffix_pos` (rank-order BWT symbol before `Q[suffix_pos]`): END code `0`
    /// for position 0, else `Q[suffix_pos - 1]` (so the virtual END suffix at
    /// `raw_len` gets the last raw byte).
    pub fn bwt_predecessor_code(&mut self, suffix_pos: u64) -> Result<u32> {
        ensure!(
            suffix_pos <= self.raw_len,
            "SYMBOL_BOUNDARY_INVALID: suffix position {suffix_pos} outside byte virtual-END tape of {} symbols",
            self.n()
        );
        if suffix_pos == 0 {
            return Ok(0);
        }
        self.get(suffix_pos - 1)
    }

    /// SXI2 row-43 predecessor byte (`raw[p-1]` for `p > 0`, END sentinel `256`
    /// for `p == 0`).
    pub fn predecessor_raw_byte(&mut self, suffix_pos: u64) -> Result<u16> {
        let code = self.bwt_predecessor_code(suffix_pos)?;
        self.map.predecessor_raw(code)
    }
}

/// Disk-backed raw Q backing for a byte virtual-END `SymbolTape`: the raw file
/// is the only text copy, the dense present-byte map is 512 B, and the virtual
/// END is implicit at `Q[n-1]`. No `Q.ids` column and no `S` vector are stored.
#[derive(Clone, Debug)]
pub struct ByteVirtualEndRawBacking {
    pub raw_path: PathBuf,
    pub raw_len: u64,
    pub map: ByteVirtualEndCodeMap,
}

impl SymbolTape {
    /// Build a disk-backed byte virtual-END tape over a read-only raw file and
    /// its validated `DocumentTable`. The tape holds no S vector and no Q
    /// column; the generic engine reads `Q[i] = map(raw[i])` and `Q[L] = 0`
    /// through `QSource::Raw`.
    pub fn byte_virtual_end_raw(
        raw_path: &Path,
        unused_end_byte: u8,
        docs: &DocumentTable,
    ) -> Result<Self> {
        let (map, raw_len) = ByteVirtualEndCodeMap::from_file(raw_path, unused_end_byte)?;
        Self::byte_virtual_end_raw_with_map(raw_path, raw_len, map, docs)
    }

    fn byte_virtual_end_raw_with_map(
        raw_path: &Path,
        raw_len: u64,
        map: ByteVirtualEndCodeMap,
        docs: &DocumentTable,
    ) -> Result<Self> {
        ensure!(
            raw_len > 0 && raw_len < (1u64 << 43),
            "SYMBOL_BOUNDARY_INVALID: raw byte length {raw_len} outside 1..2^43"
        );
        ensure!(
            docs.policy
                == BoundaryPolicy::ByteVirtualEnd {
                    unused_end_byte: map.unused_end_byte()
                },
            "SYMBOL_BOUNDARY_INVALID: byte document table policy differs from raw backing"
        );
        ensure!(
            docs.corpus_len == raw_len,
            "SYMBOL_BOUNDARY_INVALID: byte document table covers {} bytes, raw file has {raw_len}",
            docs.corpus_len
        );
        docs.validate()?;
        let tape = SymbolTape {
            alphabet: BYTE_VIRTUAL_END_ALPHABET,
            policy: BoundaryPolicy::ByteVirtualEnd {
                unused_end_byte: map.unused_end_byte(),
            },
            symbols: Vec::new(),
            rows: Vec::new(),
            q_column: None,
            raw_q: Some(ByteVirtualEndRawBacking {
                raw_path: raw_path.to_path_buf(),
                raw_len,
                map,
            }),
            spool: None,
            doc_count: docs.doc_count() as u64,
            token_count: raw_len,
            symbol_count: raw_len + 1,
            separator_count: 0,
            global_terminator_count: 1,
        };
        docs.validate_tape(&tape)?;
        Ok(tape)
    }
}

/// Build a disk-backed byte virtual-END tape and `DocumentTable` directly from
/// a raw file and an XSEP v1 map: one bounded present-byte scan derives the
/// dense map; no Q.ids, S vector, or raw copy is created.
pub fn byte_virtual_end_tape_from_file(
    raw_path: &Path,
    xsep: &[u8],
    unused_end_byte: u8,
) -> Result<(SymbolTape, DocumentTable)> {
    let (map, raw_len) = ByteVirtualEndCodeMap::from_file(raw_path, unused_end_byte)?;
    let starts = xsep_byte_document_starts(xsep, raw_len)?;
    let docs = DocumentTable::from_byte_docs(raw_len, &starts, unused_end_byte)?;
    let tape = SymbolTape::byte_virtual_end_raw_with_map(raw_path, raw_len, map, &docs)?;
    Ok((tape, docs))
}

/// Build the lab byte-virtual-END `SymbolTape` from raw bytes and a document
/// start table. No `SEP` symbol is inserted into the ordered tape and the
/// virtual END is present once at position `L` of `Q = raw ++ [END]` (stored in
/// `S` reversed so the generic engine's `Q` is the canonical forward tape).
/// Returns the tape and its `DocumentTable`; the byte product path is not wired
/// to this constructor.
pub fn byte_virtual_end_tape(
    raw: &[u8],
    doc_starts: &[u64],
    unused_end_byte: u8,
) -> Result<(SymbolTape, DocumentTable)> {
    let map = ByteVirtualEndCodeMap::from_raw(raw, unused_end_byte)?;
    let docs = DocumentTable::from_byte_docs(raw.len() as u64, doc_starts, unused_end_byte)?;
    // S = reverse(T_codes) ++ [END] so Q = rotate_left(reverse(S), 1) is the
    // canonical forward tape T_codes ++ [END].
    let mut symbols = Vec::with_capacity(raw.len() + 1);
    for &b in raw.iter().rev() {
        symbols.push(map.code_unchecked(b));
    }
    symbols.push(0);
    let tape = SymbolTape {
        alphabet: BYTE_VIRTUAL_END_ALPHABET,
        policy: BoundaryPolicy::ByteVirtualEnd { unused_end_byte },
        symbols,
        rows: Vec::new(),
        q_column: None,
        raw_q: None,
        spool: None,
        doc_count: docs.doc_count() as u64,
        token_count: raw.len() as u64,
        symbol_count: raw.len() as u64 + 1,
        separator_count: 0,
        global_terminator_count: 1,
    };
    docs.validate_tape(&tape)?;
    Ok((tape, docs))
}

/// Build the lab byte-virtual-END tape and `DocumentTable` directly from raw
/// bytes, an XSEP v1 `seps.bin` image (covering maps are truncated at the raw
/// prefix), and the byte value reserved as the parser's unused END code.
pub fn byte_virtual_end_tape_from_xsep(
    raw: &[u8],
    xsep: &[u8],
    unused_end_byte: u8,
) -> Result<(SymbolTape, DocumentTable)> {
    let starts = xsep_byte_document_starts(xsep, raw.len() as u64)?;
    byte_virtual_end_tape(raw, &starts, unused_end_byte)
}

/// Build the additive token virtual-END `SymbolTape` from public token IDs
/// (`0..=100277`) and per-document content-token counts. Tape encoding inserts
/// no `SEP`/`TERM`: public token `t` becomes content code `t + 1`
/// (`1..=100278`), code `0` is the single virtual END, and the in-memory tape
/// is `S = T_codes ++ [END]`. Because the generic engine expands suffixes of
/// `Q = rotate_left(reverse(S), 1) = reverse(T_codes) ++ [END]`, a BWT row
/// symbol is the forward next token for a context occurrence; the next-token
/// query orientation is preserved. `DocumentTable` coordinates are
/// content-token ordinals `0..=token_count`; empty documents are allowed with
/// `start == end`.
pub fn token_virtual_end_tape(
    tokens: &[u32],
    doc_counts: &[u32],
) -> Result<(SymbolTape, DocumentTable)> {
    let policy = BoundaryPolicy::TOKEN_VIRTUAL_END;
    let mut symbols = Vec::with_capacity(tokens.len() + 1);
    for &t in tokens {
        symbols.push(encode_token_virtual_end_content(t)?);
    }
    symbols.push(TOKEN_VIRTUAL_END_CODE);
    let tape = SymbolTape::from_symbols_with_policy(
        TOKEN_VIRTUAL_END_ALPHABET,
        policy,
        symbols,
        Some(doc_counts),
    )?;
    let docs = DocumentTable::from_token_virtual_counts(policy, doc_counts)?;
    docs.validate_tape(&tape)?;
    Ok((tape, docs))
}

/// Adopt a disk-backed token virtual-END tape from its `Q.ids` column (the
/// generic order tape `reverse(T_codes) ++ [END]`) and docs spool. The spool
/// rows carry contiguous content-token ordinals; no `SEP` symbol is present.
pub fn token_virtual_end_tape_from_spool(
    q_column: PathBuf,
    spool: DocsSpool,
) -> Result<(SymbolTape, DocumentTable)> {
    let policy = BoundaryPolicy::TOKEN_VIRTUAL_END;
    let docs = DocumentTable::from_token_virtual_spool(policy, &spool)?;
    let tape = SymbolTape::from_bounded_with_policy(
        TOKEN_VIRTUAL_END_ALPHABET,
        policy,
        q_column,
        spool,
    )?;
    docs.validate_tape(&tape)?;
    Ok((tape, docs))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use crate::bounded::{packed_symbol_width, DocsSpoolWriter, PackedTape};
    use crate::build_pfp::columns::IDS_MAGIC;
    use crate::symbol_expansion::{
        build_generic_global_index, build_global_index, build_global_index_reference,
        expand_owned_offsets, run_pfp_chain, write_q_ids_from_packed_with_term, SymbolTape,
        WaveletGlobal, TOKEN_ALPHABET, TOKEN_VIRTUAL_END_ALPHABET,
    };
    use sha2::{Digest, Sha256};
    use std::process::Command;

    /// Independent direct suffix-order oracle (prefix-doubling cyclic sort over
    /// `Q`, whose unique minimum END is at the end, so cyclic-shift order equals
    /// suffix order). Test verification only; never called by a builder.
    fn direct_suffix_order_reference(q: &[u32]) -> Vec<u64> {
        let n = q.len();
        assert!(n > 0);
        let maxv = q.iter().copied().max().unwrap_or(0) as usize;
        let mut count = vec![0usize; maxv + 1];
        for &v in q {
            count[v as usize] += 1;
        }
        for i in 1..count.len() {
            count[i] += count[i - 1];
        }
        let mut order: Vec<usize> = vec![0; n];
        for i in (0..n).rev() {
            let v = q[i] as usize;
            count[v] -= 1;
            order[count[v]] = i;
        }
        let mut class = vec![0usize; n];
        for i in 1..n {
            class[order[i]] = class[order[i - 1]]
                + usize::from(q[order[i]] != q[order[i - 1]]);
        }
        let mut shifted = vec![0usize; n];
        let mut next_class = vec![0usize; n];
        let mut span = 1usize;
        while span < n {
            for i in 0..n {
                shifted[i] = (order[i] + n - span) % n;
            }
            let classes = class[order[n - 1]] + 1;
            let mut cnt = vec![0usize; classes];
            for &x in &shifted {
                cnt[class[x]] += 1;
            }
            for i in 1..classes {
                cnt[i] += cnt[i - 1];
            }
            for i in (0..n).rev() {
                let x = shifted[i];
                let c = class[x];
                cnt[c] -= 1;
                order[cnt[c]] = x;
            }
            next_class[order[0]] = 0;
            for i in 1..n {
                let cur = (class[order[i]], class[(order[i] + span) % n]);
                let prev = (class[order[i - 1]], class[(order[i - 1] + span) % n]);
                next_class[order[i]] = next_class[order[i - 1]] + usize::from(cur != prev);
            }
            class.copy_from_slice(&next_class);
            span *= 2;
        }
        order.into_iter().map(|v| v as u64).collect()
    }

    fn naive_suffix_order(q: &[u32]) -> Vec<u64> {
        let mut order: Vec<usize> = (0..q.len()).collect();
        order.sort_by(|&a, &b| q[a..].cmp(&q[b..]));
        order.into_iter().map(|v| v as u64).collect()
    }

    fn byte_fixture(len: usize) -> Vec<u8> {
        let mut raw = Vec::with_capacity(len);
        let mut state = 0x1234_5678u32;
        for i in 0..len {
            if i < 255 {
                raw.push(i as u8);
            } else {
                state = state.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
                let b = match i % 13 {
                    0 => ((i / 17) % 251) as u8,
                    1 => 0,
                    2 => 10,
                    _ => ((state >> 16) % 255) as u8,
                };
                raw.push(b);
            }
        }
        raw
    }

    /// Build a valid XSEP v1 `seps.bin` image for tests.
    fn xsep_bytes(starts: &[u64], stride: u64, corpus_bytes: u64) -> Vec<u8> {
        assert!(!starts.is_empty() && starts[0] == 0);
        assert!(starts.windows(2).all(|w| w[1] > w[0]));
        let docs = starts.len() as u64;
        let anchors = docs.div_ceil(stride);
        let mut out = Vec::with_capacity(48 + 4 * starts.len() + 8 * anchors as usize);
        out.extend_from_slice(b"XSEP");
        out.extend_from_slice(&1u32.to_le_bytes());
        out.extend_from_slice(&1u32.to_le_bytes());
        out.extend_from_slice(&(stride as u32).to_le_bytes());
        out.extend_from_slice(&docs.to_le_bytes());
        out.extend_from_slice(&corpus_bytes.to_le_bytes());
        out.extend_from_slice(&anchors.to_le_bytes());
        out.extend_from_slice(&0u64.to_le_bytes());
        for i in 0..starts.len() {
            let delta = if i == 0 { 0 } else { starts[i] - starts[i - 1] };
            out.extend_from_slice(&(delta as u32).to_le_bytes());
        }
        for i in (0..starts.len()).step_by(stride as usize) {
            out.extend_from_slice(&starts[i].to_le_bytes());
        }
        out
    }

    /// Independent raw-byte suffix oracle: raw byte `b` maps to `b + 1` and the
    /// virtual END to `0`, so this order oracle does not use the dense
    /// present-byte code map under test (order embedding preserves and reflects
    /// raw byte order). The unique minimum END at the end makes cyclic-shift
    /// order equal finite suffix order over `raw ++ [END]`.
    fn raw_byte_virtual_end_order_oracle(raw: &[u8]) -> Vec<u64> {
        let mut q: Vec<u32> = raw.iter().map(|&b| u32::from(b) + 1).collect();
        q.push(0);
        direct_suffix_order_reference(&q)
    }

    /// Independent BWT expectation from the raw-byte order oracle and SXI2
    /// `CodeMap` semantics: END code `0` at suffix position 0, else the code of
    /// `raw[p-1]` (including the virtual END row at `p == raw.len()`).
    fn expected_byte_bwt_codes(
        raw: &[u8],
        order: &[u64],
        map: &ByteVirtualEndCodeMap,
    ) -> Vec<u32> {
        order
            .iter()
            .map(|&p| {
                if p == 0 {
                    0
                } else {
                    map.code(raw[p as usize - 1]).unwrap()
                }
            })
            .collect()
    }

    /// Invert a cyclic BWT with one unique minimum END at Q[n-1] back to the
    /// full suffix permutation: row 0 is the END suffix p=n-1 and LF steps
    /// visit p = n-2, n-3, ..., 0. Independent of S3 order internals.
    fn lf_order_from_bwt(bwt: &[u32], n: u64, sigma: u32) -> Vec<u64> {
        assert_eq!(bwt.len() as u64, n);
        let mut counts = vec![0u64; sigma as usize];
        for &s in bwt {
            assert!((s as usize) < counts.len());
            counts[s as usize] += 1;
        }
        let mut c = vec![0u64; sigma as usize + 1];
        for s in 0..sigma as usize {
            c[s + 1] = c[s] + counts[s];
        }
        let mut occ = vec![0u64; sigma as usize];
        let mut lf = vec![0u64; n as usize];
        for (r, &s) in bwt.iter().enumerate() {
            lf[r] = c[s as usize] + occ[s as usize];
            occ[s as usize] += 1;
        }
        assert_eq!(c[0], 0);
        assert_eq!(counts[0], 1, "unique END symbol must occur once");
        let mut sa = vec![0u64; n as usize];
        let mut row = 0usize;
        sa[0] = n - 1;
        for step in 1..n as usize {
            row = lf[row] as usize;
            sa[row] = (n - 1 - step as u64) as u64;
        }
        assert_eq!(lf[row], 0, "LF of q position 0 must close at the END row");
        sa
    }

    fn naive_adjacent_lcp(q: &[u32], sa: &[u64]) -> Vec<u64> {
        let n = q.len();
        let mut lcp = vec![0u64; n];
        for r in 1..n {
            let a = sa[r - 1] as usize;
            let b = sa[r] as usize;
            let mut h = 0usize;
            while a + h < n && b + h < n && q[a + h] == q[b + h] {
                h += 1;
            }
            lcp[r] = h as u64;
        }
        lcp
    }

    fn kasai_lcp(q: &[u32], sa: &[u64]) -> Vec<u64> {
        let n = sa.len();
        let mut rank = vec![0usize; n];
        for (r, &p) in sa.iter().enumerate() {
            assert!((p as usize) < n, "SA position {p} outside tape of {n}");
            rank[p as usize] = r;
        }
        let mut lcp = vec![0u64; n];
        let mut h = 0usize;
        for p in 0..n {
            let r = rank[p];
            if r == 0 {
                lcp[0] = 0;
                h = 0;
                continue;
            }
            let prev = sa[r - 1] as usize;
            while p + h < n && prev + h < n && q[p + h] == q[prev + h] {
                h += 1;
            }
            lcp[r] = h as u64;
            if h > 0 {
                h -= 1;
            }
        }
        lcp
    }

    fn assert_byte_virtual_end_generic_index(
        raw: &[u8],
        xsep: &[u8],
        unused_end_byte: u8,
        workers: usize,
        check_split_range: bool,
    ) {
        let len = raw.len() as u64;
        let (tape, docs) = byte_virtual_end_tape_from_xsep(raw, xsep, unused_end_byte).unwrap();
        assert_eq!(tape.symbol_count, len + 1);
        assert_eq!(tape.token_count, len);
        assert_eq!(tape.doc_count, docs.doc_count() as u64);
        assert_eq!(tape.separator_count, 0);
        assert_eq!(tape.global_terminator_count, 1);
        assert_eq!(docs.corpus_len, len);
        docs.validate_tape(&tape).unwrap();

        let map = ByteVirtualEndCodeMap::from_raw(raw, unused_end_byte).unwrap();
        let q = tape.load_q_symbols().unwrap();
        assert_eq!(q.len() as u64, len + 1);
        assert_eq!(tape.symbols.len() as u64, len + 1);
        for (i, &b) in raw.iter().enumerate() {
            assert_eq!(q[i], map.code(b).unwrap());
            assert_eq!(
                tape.symbols[i],
                q[len as usize - 1 - i],
                "S must be reverse(T_codes) ++ [END]"
            );
        }
        assert_eq!(tape.symbols[len as usize], 0);
        assert_eq!(q[len as usize], 0);
        assert_eq!(q.iter().filter(|&&s| s == 0).count(), 1);
        assert!(
            q[..len as usize]
                .iter()
                .all(|&s| s >= 1 && s <= map.content_codes()),
            "no SEP/TERM or absent-byte code may occur in byte virtual-END Q"
        );

        let oracle = raw_byte_virtual_end_order_oracle(raw);
        assert_eq!(oracle.len() as u64, len + 1);
        assert_eq!(oracle[0], len, "virtual END suffix row must sort first");
        let scratch_order = tempfile::tempdir().unwrap();
        let (l1, levels) = run_pfp_chain(&tape, scratch_order.path(), workers).unwrap();
        let (order, stats) = expand_owned_offsets(&tape, &l1, levels, workers).unwrap();
        assert_eq!(order, oracle, "all-N generic suffix order differs from raw oracle");
        assert_eq!(stats.owned_offsets, len + 1);

        let scratch = tempfile::tempdir().unwrap();
        let (full, full_stats) = build_generic_global_index(&tape, scratch.path(), workers, 0).unwrap();
        assert_eq!(full_stats.owned_offsets, len + 1);
        let exp_bwt = expected_byte_bwt_codes(raw, &oracle, &map);
        let exp_bwt_digest: [u8; 32] = Sha256::digest(
            exp_bwt
                .iter()
                .flat_map(|s| s.to_le_bytes())
                .collect::<Vec<u8>>(),
        )
        .into();
        assert_eq!(full.bwt_sha256, exp_bwt_digest, "S3 BWT digest != raw oracle");

        let wavelet_bytes = fs::read(&full.wavelet.path).unwrap();
        let wavelet = WaveletGlobal::from_member(&wavelet_bytes, BYTE_VIRTUAL_END_ALPHABET).unwrap();
        let mut steps = 0u64;
        let got_bwt: Vec<u32> = (0..len + 1)
            .map(|i| wavelet.access(i, &mut steps))
            .collect();
        assert_eq!(got_bwt, exp_bwt, "wavelet BWT != raw oracle BWT on all N rows");
        // S3-LAYERFLAT's produced BWT + unique END is inverted by LF back to
        // the full suffix order; the adjacent LCP oracle derived from that
        // order must equal the direct raw suffix oracle LCP on all N rows.
        let s3_sa = lf_order_from_bwt(&got_bwt, len + 1, BYTE_VIRTUAL_END_ALPHABET.sigma);
        assert_eq!(
            s3_sa, oracle,
            "S3-LAYERFLAT BWT/LF suffix order differs from direct raw oracle"
        );
        let q_dense = tape.load_q_symbols().unwrap();
        let oracle_lcp = kasai_lcp(&q_dense, &oracle);
        let s3_lcp = kasai_lcp(&q_dense, &s3_sa);
        assert_eq!(s3_lcp, oracle_lcp, "S3-LAYERFLAT adjacent LCP differs from raw oracle");
        assert_eq!(s3_lcp[0], 0);
        assert_eq!(oracle_lcp[0], 0);
        for r in 1..oracle_lcp.len() {
            let bound = len - oracle[r - 1].max(oracle[r]);
            assert!(
                s3_lcp[r] <= bound,
                "row43 LCP bound violated at row {r}: {} > {bound}",
                s3_lcp[r]
            );
        }
        let decoded_pred: Vec<u16> = got_bwt
            .iter()
            .map(|&code| map.predecessor_raw(code).unwrap())
            .collect();
        let exp_pred: Vec<u16> = oracle
            .iter()
            .map(|&p| {
                if p == 0 {
                    256
                } else {
                    u16::from(raw[p as usize - 1])
                }
            })
            .collect();
        assert_eq!(decoded_pred, exp_pred, "predecessor raw bytes differ from oracle");

        let sigma = BYTE_VIRTUAL_END_ALPHABET.sigma as usize;
        assert_eq!(full.c_table.len(), sigma + 1);
        assert_eq!(full.c_table[0], 0);
        assert_eq!(full.c_table[1], 1, "END frequency must be exactly one");
        let mut exp_counts = vec![0u64; sigma];
        for &code in &exp_bwt {
            exp_counts[code as usize] += 1;
        }
        for s in 0..sigma {
            assert_eq!(
                full.c_table[s + 1] - full.c_table[s],
                exp_counts[s],
                "C table frequency mismatch at symbol {s}"
            );
        }
        assert_eq!(full.c_table[sigma], len + 1);

        let samples_bytes = fs::read(&full.samples.path).unwrap();
        assert_eq!(&samples_bytes[..8], b"XGSA3\0\0\0");
        assert_eq!(u64::from_le_bytes(samples_bytes[16..24].try_into().unwrap()), len + 1);
        let sample_count = ((len + 1 + 63) / 64) as usize;
        assert_eq!(
            u64::from_le_bytes(samples_bytes[24..32].try_into().unwrap()),
            sample_count as u64
        );
        assert_eq!(samples_bytes.len(), 32 + sample_count * 8);
        let got_samples: Vec<u64> = samples_bytes[32..]
            .chunks_exact(8)
            .map(|c| u64::from_le_bytes(c.try_into().unwrap()))
            .collect();
        let exp_samples: Vec<u64> = (0..sample_count)
            .map(|k| (oracle[k * 64] + 1) % (len + 1))
            .collect();
        assert_eq!(got_samples, exp_samples, "SA samples differ from raw oracle");

        let (reference, _, _) = WaveletGlobal::build(
            &exp_bwt,
            BYTE_VIRTUAL_END_ALPHABET,
            &[(0, len + 1)],
        )
        .unwrap();
        assert_eq!(wavelet_bytes, reference.to_member(), "wavelet member bytes");

        if check_split_range {
            let split_scratch = tempfile::tempdir().unwrap();
            let (split, _) = build_generic_global_index(&tape, split_scratch.path(), workers, 4096).unwrap();
            assert!(split.range_count > 0);
            assert_eq!(split.c_table, full.c_table);
            assert_eq!(split.bwt_sha256, full.bwt_sha256);
            assert_eq!(fs::read(&split.wavelet.path).unwrap(), wavelet_bytes);
            assert_eq!(fs::read(&split.samples.path).unwrap(), samples_bytes);
        }
    }

    fn sparse_byte_fixture(len: usize) -> Vec<u8> {
        const ALPHA: [u8; 10] = [0x00, 0x01, 0x1e, 0x41, 0x61, 0x62, 0x6e, 0x7f, 0xc3, 0xfe];
        const MOTIF: [u8; 12] = [
            0x62, 0x61, 0x6e, 0x61, 0x6e, 0x61, 0x1e, 0x00, 0xfe, 0x7f, 0x41, 0x41,
        ];
        let mut raw = Vec::with_capacity(len);
        raw.extend_from_slice(&ALPHA);
        let mut state = 0x9e37_79b9u32;
        while raw.len() < len {
            let at = raw.len();
            if at % 251 < MOTIF.len() {
                raw.push(MOTIF[at % 251]);
            } else {
                state = state.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
                raw.push(ALPHA[((state >> 16) as usize) % ALPHA.len()]);
            }
        }
        raw
    }

    fn dense_byte_fixture(len: usize) -> Vec<u8> {
        let mut raw: Vec<u8> = (0..=254u8).collect();
        let mut state = 0x1234_5678u32;
        while raw.len() < len {
            state = state.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
            raw.push(((state >> 16) % 255) as u8);
        }
        raw.truncate(len);
        raw
    }

    #[test]
    fn boundary_policies_document_table_is_generic_over_token_and_byte() {
        let alpha = TOKEN_ALPHABET;
        let s = vec![
            7,
            8,
            alpha.sep_id,
            alpha.sep_id,
            9,
            10,
            11,
            alpha.sep_id,
            alpha.term_id,
        ];
        let tape = SymbolTape::from_symbols(alpha, s, Some(&[2, 0, 3])).unwrap();
        let policy = BoundaryPolicy::TokenStructural {
            sep_id: alpha.sep_id,
            term_id: alpha.term_id,
        };
        let docs = DocumentTable::from_token_rows(policy, &tape.rows, tape.symbol_count).unwrap();
        assert_eq!(docs.doc_count(), 3);
        assert_eq!(docs.doc_bounds(0), Some((0, 2)));
        assert_eq!(docs.doc_bounds(1), Some((3, 3)));
        assert_eq!(docs.locate(0), Some((0, 2)));
        assert_eq!(docs.locate(2), None); // SEP position
        assert_eq!(docs.locate(3), None); // empty document has no content position
        docs.validate_tape(&tape).unwrap();

        let raw = b"ababa\x00ca\x00".to_vec();
        let starts = [0u64, 2, 6];
        let (byte_tape, byte_docs) = byte_virtual_end_tape(&raw, &starts, 0xff).unwrap();
        assert_eq!(
            byte_docs.policy,
            BoundaryPolicy::ByteVirtualEnd { unused_end_byte: 0xff }
        );
        assert_eq!(byte_docs.doc_count(), 3);
        assert_eq!(byte_docs.doc_bounds(0), Some((0, 2)));
        assert_eq!(byte_docs.doc_bounds(2), Some((6, 9)));
        assert_eq!(byte_docs.locate(0), Some((0, 2)));
        assert_eq!(byte_docs.locate(1), Some((0, 1)));
        assert_eq!(byte_docs.locate(2), Some((1, 4)));
        assert_eq!(byte_docs.locate(9), None); // virtual END position
        assert_eq!(byte_tape.symbol_count, raw.len() as u64 + 1);
        assert_eq!(byte_tape.separator_count, 0);
        assert_eq!(byte_tape.global_terminator_count, 1);
        byte_docs.validate_tape(&byte_tape).unwrap();
        // No SEP inserted: present raw bytes map in ascending order to codes
        // 1..=h and only the final virtual END is code 0.
        let q = byte_tape.load_q_symbols().unwrap();
        assert_eq!(q.len(), raw.len() + 1);
        assert_eq!(*q.last().unwrap(), 0);
        let mut present = [false; 256];
        for &b in &raw {
            present[b as usize] = true;
        }
        let mut code = [0u32; 256];
        let mut next = 1u32;
        for (b, seen) in present.iter().enumerate() {
            if *seen {
                code[b] = next;
                next += 1;
            }
        }
        let expected: Vec<u32> = raw.iter().map(|&b| code[b as usize]).collect();
        assert_eq!(&q[..raw.len()], expected.as_slice());
        assert!(byte_virtual_end_tape(&raw, &starts, 0x00).is_err());
    }

    #[test]
    fn byte_virtual_end_generic_order_matches_direct_suffix_oracle() {
        // Verify the oracle itself on a tiny suffix set first.
        let tiny = vec![2u32, 1, 2, 0];
        let tiny_order = direct_suffix_order_reference(&tiny);
        assert_eq!(tiny_order, naive_suffix_order(&tiny));
        assert_eq!(
            kasai_lcp(&tiny, &tiny_order),
            naive_adjacent_lcp(&tiny, &tiny_order),
            "adjacent LCP oracle must match naive comparison"
        );

        let raw = byte_fixture(1_000_003);
        assert!(raw.iter().all(|&b| b != 0xff));
        let len = raw.len() as u64;
        let mut starts = vec![0u64];
        for d in 1..37u64 {
            starts.push(d * len / 37);
        }
        let (tape, docs) = byte_virtual_end_tape(&raw, &starts, 0xff).unwrap();
        assert_eq!(tape.symbol_count, len + 1);
        assert_eq!(docs.corpus_len, len);
        assert_eq!(docs.locate(len), None);

        let scratch = tempfile::tempdir().unwrap();
        let (l1, levels) = run_pfp_chain(&tape, scratch.path(), 4).unwrap();
        let (order, stats) = expand_owned_offsets(&tape, &l1, levels, 4).unwrap();
        let q = tape.load_q_symbols().unwrap();
        assert_eq!(q.len() as u64, len + 1);
        assert_eq!(*q.last().unwrap(), 0);
        assert_eq!(q.iter().filter(|&&s| s == 0).count(), 1);
        let oracle = direct_suffix_order_reference(&q);
        assert_eq!(stats.owned_offsets, len + 1);
        assert_eq!(order, oracle, "generic expansion order differs from direct byte suffix oracle");
        assert_eq!(order[0], len, "virtual END row must be first");
    }

    #[test]
    fn byte_virtual_end_xsep_contract_and_missing_byte_edges_are_explicit() {
        // Empty raw text is not a valid SXI2 byte virtual-END tape.
        let e = byte_virtual_end_tape(&[], &[0], 0xff).unwrap_err().to_string();
        assert!(e.contains("SYMBOL_BOUNDARY_INVALID"), "{e}");
        let e = ByteVirtualEndCodeMap::from_raw(&[], 0xff).unwrap_err().to_string();
        assert!(e.contains("SYMBOL_BOUNDARY_INVALID"), "{e}");
        let e = xsep_byte_document_starts(&xsep_bytes(&[0], 1, 0), 0)
            .unwrap_err()
            .to_string();
        assert!(e.contains("SYMBOL_BOUNDARY_INVALID"), "{e}");

        // Sparse raw bytes: absent byte values get no content code; present
        // bytes map in ascending raw order to 1..=h; raw byte 0 is code 1, not END.
        let raw = [0x00u8, 0x41, 0xfe, 0x00, 0x7f, 0x41, 0x01, 0xfe, 0x00];
        let xsep = xsep_bytes(&[0, 3, 7], 2, raw.len() as u64);
        for unused in [0x80u8, 0xff] {
            let map = ByteVirtualEndCodeMap::from_raw(&raw, unused).unwrap();
            assert_eq!(map.content_codes(), 5);
            assert_eq!(map.code(0x00).unwrap(), 1);
            assert_eq!(map.code(0x01).unwrap(), 2);
            assert_eq!(map.code(0x41).unwrap(), 3);
            assert_eq!(map.code(0x7f).unwrap(), 4);
            assert_eq!(map.code(0xfe).unwrap(), 5);
            assert_eq!(map.raw(1).unwrap(), 0x00);
            assert_eq!(map.raw(5).unwrap(), 0xfe);
            assert!(map.code(0x80).is_err());
            assert_eq!(map.unused_end_byte(), unused);
            assert_eq!(map.predecessor_raw(0).unwrap(), 256);
            assert_eq!(map.predecessor_raw(1).unwrap(), 0);
            let (tape, docs) = byte_virtual_end_tape_from_xsep(&raw, &xsep, unused).unwrap();
            let q = tape.load_q_symbols().unwrap();
            assert_eq!(q, vec![1, 3, 5, 1, 4, 3, 2, 5, 1, 0]);
            assert_eq!(q.iter().filter(|&&s| s == 0).count(), 1);
            assert_eq!(docs.starts, vec![0, 3, 7]);
            assert_eq!(docs.ends, vec![3, 7, 9]);
            docs.validate_tape(&tape).unwrap();
        }
        let (tape_a, _) = byte_virtual_end_tape(&raw, &[0, 3, 7], 0x80).unwrap();
        let (tape_b, _) = byte_virtual_end_tape(&raw, &[0, 3, 7], 0xff).unwrap();
        assert_eq!(
            tape_a.load_q_symbols().unwrap(),
            tape_b.load_q_symbols().unwrap(),
            "the missing END byte choice must not change suffix order"
        );

        // Choosing a byte present in raw as END is refused, and all 256 values
        // present means no absent END byte exists.
        let e = byte_virtual_end_tape(&raw, &[0], 0x41).unwrap_err().to_string();
        assert!(e.contains("unused END byte"), "{e}");
        let all: Vec<u8> = (0..=255u8).collect();
        for b in [0u8, 1, 0x80, 0xff] {
            let e = byte_virtual_end_tape(&all, &[0], b).unwrap_err().to_string();
            assert!(e.contains("unused END byte") || e.contains("all 256"), "{e}");
        }

        // XSEP validation and covering-map prefix semantics.
        let text = b"0123456789";
        let covering = xsep_bytes(&[0, 3, 7, 12], 2, 20);
        assert_eq!(
            xsep_byte_document_starts(&covering, text.len() as u64).unwrap(),
            vec![0, 3, 7]
        );
        let (tape, docs) = byte_virtual_end_tape_from_xsep(text, &covering, 0xff).unwrap();
        assert_eq!(docs.starts, vec![0, 3, 7]);
        assert_eq!(docs.ends, vec![3, 7, 10]);
        assert_eq!(tape.symbol_count, 11);
        for bad in [
            Vec::new(),
            b"XSEP".to_vec(),
            {
                let mut x = covering.clone();
                x[16] = 0; // zero documents
                x
            },
            xsep_bytes(&[0, 5], 1, 8), // covers less than the raw text
            {
                let mut x = covering.clone();
                x[48 + 4] = 0; // duplicate start for document 1
                x
            },
            {
                let mut x = covering.clone();
                x[48 + 4 * 4] ^= 1; // anchor disagrees with the delta stream
                x
            },
        ] {
            let e = byte_virtual_end_tape_from_xsep(text, &bad, 0xff)
                .unwrap_err()
                .to_string();
            assert!(e.contains("SYMBOL_BOUNDARY_INVALID"), "{e}");
        }
        for starts in [&[][..], &[1][..], &[0, 0, 5][..], &[0, 10][..]] {
            let e = DocumentTable::from_byte_docs(10, starts, 0xff)
                .unwrap_err()
                .to_string();
            assert!(e.contains("SYMBOL_BOUNDARY_INVALID"), "{starts:?}: {e}");
        }
    }

    #[test]
    fn byte_virtual_end_full_generic_index_matches_direct_oracle() {
        let raw = sparse_byte_fixture(32_768);
        let extra = raw.len() as u64 + 100;
        let xsep = xsep_bytes(
            &[0, 511, 4096, 4097, 12000, 20000, extra],
            3,
            raw.len() as u64 + 4096,
        );
        // Present bytes are a sparse subset; the unused END byte is absent.
        assert_byte_virtual_end_generic_index(&raw, &xsep, 0x80, 2, true);
    }

    #[test]
    fn byte_virtual_end_missing_byte_and_tiny_fixtures_match_direct_oracle() {
        // Dense 255 present bytes: only 0xff is absent; raw byte 0 is a content
        // code (1), not the virtual END (0).
        let dense = dense_byte_fixture(4096);
        let xd = xsep_bytes(&[0, 1000, 2500], 2, dense.len() as u64);
        assert_byte_virtual_end_generic_index(&dense, &xd, 0xff, 2, false);
        // Single raw byte value 0x00.
        let one = vec![0x00u8];
        let x1 = xsep_bytes(&[0], 1, 1);
        assert_byte_virtual_end_generic_index(&one, &x1, 0xff, 1, false);
        // All-identical raw bytes and several documents (maximal equal prefixes).
        let same = vec![0x41u8; 317];
        let xs = xsep_bytes(&[0, 100, 201], 2, 317);
        assert_byte_virtual_end_generic_index(&same, &xs, 0xff, 2, false);
        // Prefix-heavy sparse text with byte 0 present among missing byte values.
        let pre = b"\x00\x00\x01\x00\x00\x00\x01\x41\x00\x00\x01\x00\x7f".to_vec();
        let xp = xsep_bytes(&[0, 5, 10], 2, pre.len() as u64);
        assert_byte_virtual_end_generic_index(&pre, &xp, 0x80, 1, false);
    }

    #[test]
    fn byte_virtual_end_document_context_is_no_cross_and_order_independent() {
        let mut raw = Vec::new();
        for _ in 0..220 {
            raw.extend_from_slice(b"abababa");
            raw.push(0x1e);
        }
        let pattern = b"aba";
        let starts_a = [0u64, 3, 10, 700, 1400];
        let starts_b = [0u64, 1, 8, 600, 1500];
        let xa = xsep_bytes(&starts_a, 2, raw.len() as u64);
        let xb = xsep_bytes(&starts_b, 2, raw.len() as u64);
        let (tape_a, docs_a) = byte_virtual_end_tape_from_xsep(&raw, &xa, 0xff).unwrap();
        let (tape_b, docs_b) = byte_virtual_end_tape_from_xsep(&raw, &xb, 0xff).unwrap();

        // Documents clamp context only; suffix order/index members are unchanged.
        let oracle = raw_byte_virtual_end_order_oracle(&raw);
        let d0 = tempfile::tempdir().unwrap();
        let d1 = tempfile::tempdir().unwrap();
        let (idx_a, _) = build_generic_global_index(&tape_a, d0.path(), 2, 0).unwrap();
        let (idx_b, _) = build_generic_global_index(&tape_b, d1.path(), 2, 0).unwrap();
        assert_eq!(idx_a.bwt_sha256, idx_b.bwt_sha256);
        assert_eq!(idx_a.c_table, idx_b.c_table);
        assert_eq!(
            fs::read(&idx_a.wavelet.path).unwrap(),
            fs::read(&idx_b.wavelet.path).unwrap()
        );
        assert_eq!(
            fs::read(&idx_a.samples.path).unwrap(),
            fs::read(&idx_b.samples.path).unwrap()
        );
        let scratch = tempfile::tempdir().unwrap();
        let (l1, levels) = run_pfp_chain(&tape_a, scratch.path(), 2).unwrap();
        let (order, _) = expand_owned_offsets(&tape_a, &l1, levels, 2).unwrap();
        assert_eq!(order, oracle);

        let len = raw.len() as u64;
        let plen = pattern.len() as u64;
        for docs in [&docs_a, &docs_b] {
            assert!(!docs.contains_interval(0, 0));
            assert!(docs.contains_interval(0, 1));
            let mut valid = 0u64;
            for p in 0..=len - plen {
                let hit = &raw[p as usize..(p + plen) as usize] == pattern;
                if hit {
                    valid += u64::from(docs.contains_interval(p, plen));
                }
            }
            let mut per_doc = 0u64;
            for d in 0..docs.doc_count() {
                let (s, e) = docs.doc_bounds(d as u64).unwrap();
                let mut p = s;
                while p + plen <= e {
                    if &raw[p as usize..(p + plen) as usize] == pattern {
                        per_doc += 1;
                    }
                    p += 1;
                }
                assert_eq!(docs.locate(s), Some((d as u64, e - s)));
                assert_eq!(
                    docs.clamp_document_context(s, 9),
                    Some((e - s).min(9))
                );
                assert_eq!(
                    docs.clamp_document_context(e - 1, 9),
                    Some(1)
                );
                assert!(docs.is_document_end(e));
                if (d as u64) + 1 < docs.doc_count() as u64 {
                    let next_end = docs.doc_bounds(d as u64 + 1).unwrap().1;
                    assert_eq!(docs.locate(e), Some((d as u64 + 1, next_end - e)));
                } else {
                    assert_eq!(docs.locate(e), None);
                    assert_eq!(docs.clamp_document_context(e, 9), None);
                }
            }
            let all = (0..=len - plen)
                .filter(|&p| &raw[p as usize..(p + plen) as usize] == pattern)
                .count() as u64;
            assert_eq!(valid, per_doc, "NO-CROSS valid count must equal per-document scan");
            assert!(valid < all, "fixture must contain cross-boundary pseudo-occurrences");
            assert_eq!(docs.locate(len), None);
            assert!(!docs.contains_interval(len, 1));
            assert_eq!(docs.clamp_document_context(len, 9), None);
            assert!(docs.is_document_end(len));
        }
    }

    #[test]
    fn byte_virtual_end_no_copy_raw_q_source_matches_tape_and_is_bounded() {
        let raw = sparse_byte_fixture(90_000);
        let unused = 0x80;
        let xsep = xsep_bytes(
            &[0, 1000, 30_000, 60_000, raw.len() as u64 + 64],
            4,
            raw.len() as u64 + 512,
        );
        let (tape, docs) = byte_virtual_end_tape_from_xsep(&raw, &xsep, unused).unwrap();
        let q = tape.load_q_symbols().unwrap();
        let map = ByteVirtualEndCodeMap::from_raw(&raw, unused).unwrap();
        let (mut src, docs_b) = ByteVirtualEndRawQ::from_bytes(&raw, &xsep, unused).unwrap();
        assert_eq!(docs_b, docs);
        assert_eq!(src.n(), tape.symbol_count);
        assert_eq!(src.raw_len(), raw.len() as u64);
        assert_eq!(src.code_map(), &map);
        for i in 0..q.len() as u64 {
            assert_eq!(src.get(i).unwrap(), q[i as usize]);
        }
        assert!(src.get(q.len() as u64).is_err());
        let mut fill = vec![u32::MAX; 64];
        for start in [
            0usize,
            4080,
            4095,
            4096,
            10_000,
            raw.len() - 64,
            raw.len() - 63,
        ] {
            src.fill(start as u64, &mut fill).unwrap();
            assert_eq!(&fill[..], &q[start..start + fill.len()]);
        }
        let oracle = raw_byte_virtual_end_order_oracle(&raw);
        let exp_bwt = expected_byte_bwt_codes(&raw, &oracle, &map);
        for (r, &p) in oracle.iter().enumerate() {
            assert_eq!(src.bwt_predecessor_code(p).unwrap(), exp_bwt[r]);
            let pred = src.predecessor_raw_byte(p).unwrap();
            let exp = if p == 0 {
                256
            } else {
                u16::from(raw[p as usize - 1])
            };
            assert_eq!(pred, exp);
        }
        let mut raw_out = vec![0u8; 77];
        for start in [0usize, 4095, raw.len() - 77] {
            src.fill_raw(start as u64, &mut raw_out).unwrap();
            assert_eq!(&raw_out[..], &raw[start..start + 77]);
        }

        // File-backed form: bounded block cache, no raw copy held.
        let dir = tempfile::tempdir().unwrap();
        let empty_path = dir.path().join("empty.bin");
        fs::write(&empty_path, b"").unwrap();
        let e = ByteVirtualEndRawQ::from_file(&empty_path, &xsep, unused)
            .err()
            .unwrap()
            .to_string();
        assert!(e.contains("raw byte tape is empty"), "{e}");
        let path = dir.path().join("raw.bin");
        fs::write(&path, &raw).unwrap();
        let (mut file_src, docs_f) = ByteVirtualEndRawQ::from_file(&path, &xsep, unused).unwrap();
        assert_eq!(docs_f, docs);
        assert_eq!(file_src.n(), tape.symbol_count);
        let mut got = vec![0u32; q.len()];
        file_src.fill(0, &mut got).unwrap();
        assert_eq!(got, q);
        let blocks =
            (raw.len() + BYTE_VIRTUAL_END_Q_BLOCK_BYTES - 1) / BYTE_VIRTUAL_END_Q_BLOCK_BYTES;
        assert_eq!(file_src.block_reads(), blocks as u64);
        assert_eq!(file_src.bytes_read(), raw.len() as u64);
        let resident = file_src.resident_bytes();
        assert!(resident > 0 && resident < 128 * 1024, "resident={resident}");

        // Resident footprint is independent of raw length, and a fit-in-cache
        // second pass is served without touching the file again.
        let small = sparse_byte_fixture(20_000);
        let xs = xsep_bytes(&[0, 5000, 12_000], 2, small.len() as u64);
        let path_small = dir.path().join("small.bin");
        fs::write(&path_small, &small).unwrap();
        let (mut small_src, _) = ByteVirtualEndRawQ::from_file(&path_small, &xs, unused).unwrap();
        assert_eq!(small_src.resident_bytes(), resident);
        let mut first = vec![0u32; small.len() + 1];
        small_src.fill(0, &mut first).unwrap();
        let reads = small_src.block_reads();
        let bytes = small_src.bytes_read();
        assert_eq!(reads, ((small.len() + 4095) / 4096) as u64);
        assert_eq!(bytes, small.len() as u64);
        let mut second = vec![0u32; small.len() + 1];
        small_src.fill(0, &mut second).unwrap();
        assert_eq!(first, second);
        assert_eq!(small_src.block_reads(), reads, "cached second pass must not reread");
        assert_eq!(small_src.bytes_read(), bytes);
    }

    fn tree_contains_file_named(root: &Path, name: &str) -> bool {
        let Ok(rd) = fs::read_dir(root) else { return false };
        for entry in rd.flatten() {
            let path = entry.path();
            if path.is_dir() {
                if tree_contains_file_named(&path, name) {
                    return true;
                }
            } else if entry.file_name() == name {
                return true;
            }
        }
        false
    }

    #[test]
    fn byte_virtual_end_raw_disk_tape_and_qsource_pipeline_use_no_qids_copy() {
        // Larger than the fixed 16 x 4 KiB raw block cache, so the pipeline
        // exercises cache eviction and block-spanning QSource::Raw reads.
        let raw = sparse_byte_fixture(140_000);
        let unused = 0x80;
        let len = raw.len() as u64;
        let xsep = xsep_bytes(&[0, 511, 4096, 4097, 12000, 20000, len + 100], 3, len + 4096);
        let (mem_tape, mem_docs) = byte_virtual_end_tape_from_xsep(&raw, &xsep, unused).unwrap();
        let dir = tempfile::tempdir().unwrap();
        let raw_path = dir.path().join("raw.bin");
        fs::write(&raw_path, &raw).unwrap();
        let raw_sha = Sha256::digest(&raw);
        let (disk_tape, disk_docs) = byte_virtual_end_tape_from_file(&raw_path, &xsep, unused).unwrap();
        assert_eq!(disk_docs, mem_docs);
        assert!(disk_tape.raw_q.is_some());
        assert!(disk_tape.symbols.is_empty());
        assert!(disk_tape.q_column.is_none());
        disk_docs.validate_tape(&disk_tape).unwrap();
        assert_eq!(
            disk_tape.load_q_symbols().unwrap(),
            mem_tape.load_q_symbols().unwrap()
        );
        // The disk-backed SymbolTape constructor accepts the same DocumentTable.
        let ctor_tape = SymbolTape::byte_virtual_end_raw(&raw_path, unused, &disk_docs).unwrap();
        assert_eq!(
            ctor_tape.load_q_symbols().unwrap(),
            mem_tape.load_q_symbols().unwrap()
        );
        let bad_docs = DocumentTable::from_byte_docs(len, &[0, 3], 0x81).unwrap();
        let e = SymbolTape::byte_virtual_end_raw(&raw_path, unused, &bad_docs)
            .unwrap_err()
            .to_string();
        assert!(e.contains("SYMBOL_BOUNDARY_INVALID"), "{e}");

        // Raw-backed PFP chain: no Q.ids file is created and the raw file stays
        // the immutable input.
        let scratch = tempfile::tempdir().unwrap();
        let (l1, levels) = run_pfp_chain(&disk_tape, scratch.path(), 2).unwrap();
        assert!(
            !tree_contains_file_named(scratch.path(), "Q.ids"),
            "raw-backed pfp_parse path must not create a Q.ids copy"
        );
        let (order, stats) = expand_owned_offsets(&disk_tape, &l1, levels, 2).unwrap();
        assert_eq!(stats.owned_offsets, len + 1);
        assert_eq!(order, raw_byte_virtual_end_order_oracle(&raw));
        assert_eq!(fs::read(&raw_path).unwrap(), raw);
        assert_eq!(Sha256::digest(fs::read(&raw_path).unwrap()), raw_sha);

        // Full generic S3/S4 index over QSource::Raw equals the in-memory lab
        // tape (which writes its Q.ids temporary) bit-for-bit.
        let scratch_mem = tempfile::tempdir().unwrap();
        let (mem_idx, _) = build_generic_global_index(&mem_tape, scratch_mem.path(), 2, 0).unwrap();
        let scratch_disk = tempfile::tempdir().unwrap();
        let (disk_idx, _) = build_generic_global_index(&disk_tape, scratch_disk.path(), 2, 0).unwrap();
        assert_eq!(disk_idx.bwt_sha256, mem_idx.bwt_sha256);
        assert_eq!(disk_idx.c_table, mem_idx.c_table);
        assert_eq!(
            fs::read(&disk_idx.wavelet.path).unwrap(),
            fs::read(&mem_idx.wavelet.path).unwrap()
        );
        assert_eq!(
            fs::read(&disk_idx.samples.path).unwrap(),
            fs::read(&mem_idx.samples.path).unwrap()
        );
        assert_eq!(fs::read(&raw_path).unwrap(), raw, "generic index must not delete or alter raw");
        assert!(!tree_contains_file_named(scratch_disk.path(), "Q.ids"));
    }

    #[test]
    fn byte_virtual_end_s3_layerflat_all_n_order_lcp_bwt_matches_direct_oracle() {
        let raw = byte_fixture(1_000_003);
        assert!(raw.iter().all(|&b| b != 0xff));
        let len = raw.len() as u64;
        let mut starts = vec![0u64];
        for d in 1..37u64 {
            starts.push(d * len / 37);
        }
        let xsep = xsep_bytes(&starts, 4, len);
        let (tape, docs) = byte_virtual_end_tape_from_xsep(&raw, &xsep, 0xff).unwrap();
        let map = ByteVirtualEndCodeMap::from_raw(&raw, 0xff).unwrap();
        let scratch = tempfile::tempdir().unwrap();
        let (full, stats) = build_generic_global_index(&tape, scratch.path(), 4, 0).unwrap();
        assert_eq!(stats.owned_offsets, len + 1);
        let oracle = raw_byte_virtual_end_order_oracle(&raw);
        assert_eq!(oracle[0], len, "virtual END suffix row must sort first");
        let exp_bwt = expected_byte_bwt_codes(&raw, &oracle, &map);
        let exp_digest: [u8; 32] = Sha256::digest(
            exp_bwt.iter().flat_map(|s| s.to_le_bytes()).collect::<Vec<u8>>(),
        )
        .into();
        assert_eq!(full.bwt_sha256, exp_digest, "S3-LAYERFLAT BWT digest != raw oracle");
        let wavelet_bytes = fs::read(&full.wavelet.path).unwrap();
        let wavelet = WaveletGlobal::from_member(&wavelet_bytes, BYTE_VIRTUAL_END_ALPHABET).unwrap();
        let mut steps = 0u64;
        let got_bwt: Vec<u32> = (0..len + 1).map(|i| wavelet.access(i, &mut steps)).collect();
        assert_eq!(got_bwt, exp_bwt, "S3-LAYERFLAT BWT symbols differ on all N rows");
        let s3_sa = lf_order_from_bwt(&got_bwt, len + 1, BYTE_VIRTUAL_END_ALPHABET.sigma);
        assert_eq!(
            s3_sa, oracle,
            "S3-LAYERFLAT all-N suffix order differs from direct raw oracle"
        );
        let q = tape.load_q_symbols().unwrap();
        let oracle_lcp = kasai_lcp(&q, &oracle);
        let s3_lcp = kasai_lcp(&q, &s3_sa);
        assert_eq!(s3_lcp, oracle_lcp, "S3-LAYERFLAT all-N adjacent LCP differs from oracle");
        assert_eq!(s3_lcp[0], 0);
        for r in 1..s3_lcp.len() {
            let bound = len - oracle[r - 1].max(oracle[r]);
            assert!(s3_lcp[r] <= bound, "row43 LCP bound at row {r}: {} > {bound}", s3_lcp[r]);
        }
        docs.validate_tape(&tape).unwrap();
    }

    #[test]
    fn byte_virtual_end_pfp_parse_raw_q_columns_match_ids_on_equivalent_q() {
        let raw = sparse_byte_fixture(32_768);
        let unused = 0x80;
        let map = ByteVirtualEndCodeMap::from_raw(&raw, unused).unwrap();
        let n = raw.len() as u64 + 1;
        assert_eq!(n, 32_769);
        let dir = tempfile::tempdir().unwrap();
        let raw_path = dir.path().join("raw.bin");
        fs::write(&raw_path, &raw).unwrap();
        let parse_bin = crate::bundle::resolve().unwrap().join("pfp_parse");
        let workspace = crate::bounded::S2_RSS_CREDIT;
        let cap = 1u64 << 34;
        let raw_dir = dir.path().join("raw-q");
        fs::create_dir(&raw_dir).unwrap();
        let run = |args: &[String]| -> std::process::Output {
            Command::new(&parse_bin).args(args).output().unwrap()
        };
        let out = run(&[
            "ids-raw".into(),
            raw_path.to_string_lossy().into_owned(),
            raw_dir.to_string_lossy().into_owned(),
            "1".into(),
            workspace.to_string(),
            cap.to_string(),
            unused.to_string(),
        ]);
        assert!(
            out.status.success(),
            "ids-raw failed: {}",
            String::from_utf8_lossy(&out.stderr)
        );
        assert!(!tree_contains_file_named(&raw_dir, "Q.ids"));
        // An END byte present in the raw text is refused by name.
        let bad_dir = dir.path().join("bad-raw-q");
        fs::create_dir(&bad_dir).unwrap();
        let bad = run(&[
            "ids-raw".into(),
            raw_path.to_string_lossy().into_owned(),
            bad_dir.to_string_lossy().into_owned(),
            "1".into(),
            workspace.to_string(),
            cap.to_string(),
            "0".into(),
        ]);
        assert!(!bad.status.success());
        assert!(
            String::from_utf8_lossy(&bad.stderr).contains("unused END byte occurs in raw text"),
            "{}",
            String::from_utf8_lossy(&bad.stderr)
        );

        // Equivalent XSCIDS01 column over Q = T_codes ++ [END] (width 1, k=256).
        let q_path = dir.path().join("Q.ids");
        let mut q_bytes = vec![0u8; 64];
        q_bytes[0..8].copy_from_slice(IDS_MAGIC);
        q_bytes[8..16].copy_from_slice(&n.to_le_bytes());
        q_bytes[16..24].copy_from_slice(&256u64.to_le_bytes());
        q_bytes[24..32].copy_from_slice(&1u64.to_le_bytes());
        for &b in &raw {
            q_bytes.push(map.code(b).unwrap() as u8);
        }
        q_bytes.push(0);
        fs::write(&q_path, &q_bytes).unwrap();
        let ids_dir = dir.path().join("ids");
        fs::create_dir(&ids_dir).unwrap();
        let out = run(&[
            "ids".into(),
            q_path.to_string_lossy().into_owned(),
            ids_dir.to_string_lossy().into_owned(),
            "1".into(),
            workspace.to_string(),
            cap.to_string(),
        ]);
        assert!(
            out.status.success(),
            "ids failed: {}",
            String::from_utf8_lossy(&out.stderr)
        );
        for name in ["parse.u64", "typemeta", "census"] {
            let a = fs::read(raw_dir.join(name)).unwrap();
            let b = fs::read(ids_dir.join(name)).unwrap();
            assert_eq!(a, b, "pfp_parse raw-Q {name} differs from ids on equivalent Q");
            assert_eq!(
                Sha256::digest(&a),
                Sha256::digest(&b),
                "pfp_parse raw-Q {name} SHA differs from ids on equivalent Q"
            );
        }
    }

    fn token_virtual_fixture() -> (Vec<u32>, Vec<u32>) {
        let doc_counts = vec![7u32, 0, 13, 1, 0, 29, 64, 3];
        let mut tokens = Vec::new();
        let mut state = 0x9e37_79b9u32;
        for (d, &count) in doc_counts.iter().enumerate() {
            for j in 0..count {
                state = state.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
                let t = if d == 0 && j == 0 {
                    0
                } else if d == 2 && j == 0 {
                    TOKEN_PUBLIC_CONTENT_MAX
                } else {
                    (state >> 16) % 9
                };
                tokens.push(t);
            }
        }
        (tokens, doc_counts)
    }

    #[test]
    fn token_virtual_end_tape_encoding_and_documents_are_explicit() {
        let tokens = vec![0u32, 5, TOKEN_PUBLIC_CONTENT_MAX, 0];
        let doc_counts = vec![2u32, 0, 2];
        let (tape, docs) = token_virtual_end_tape(&tokens, &doc_counts).unwrap();
        assert_eq!(tape.alphabet, TOKEN_VIRTUAL_END_ALPHABET);
        assert_eq!(tape.policy, BoundaryPolicy::TOKEN_VIRTUAL_END);
        assert_eq!(tape.alphabet.sigma, 100_279);
        assert_eq!(tape.alphabet.content_min, 1);
        assert_eq!(tape.alphabet.content_max, 100_278);
        assert_eq!(tape.alphabet.word_bits, 17);
        assert_eq!(tape.alphabet.term_id, 0);
        // Public token 0 -> code 1, max token -> 100278, END -> code 0 only.
        assert_eq!(tape.symbols, vec![1, 6, 100_278, 1, 0]);
        assert_eq!(tape.separator_count, 0);
        assert_eq!(tape.global_terminator_count, 1);
        assert_eq!(tape.token_count, 4);
        assert_eq!(tape.symbol_count, 5);
        assert_eq!(tape.symbols.iter().filter(|&&s| s == 0).count(), 1);
        assert!(!tape.symbols.contains(&100_279));
        // S = T_codes ++ [END], so Q = reverse(T_codes) ++ [END].
        assert_eq!(tape.index_order_tape(), vec![1, 100_278, 6, 1, 0]);
        // DocumentTable coordinates are content-token ordinals 0..=token_count.
        assert_eq!(docs.corpus_len, 4);
        assert_eq!(docs.starts, vec![0, 2, 2]);
        assert_eq!(docs.ends, vec![2, 2, 4]);
        assert_eq!(docs.doc_bounds(1), Some((2, 2)));
        assert_eq!(docs.locate(0), Some((0, 2)));
        assert_eq!(docs.locate(2), Some((2, 2)));
        assert_eq!(docs.locate(4), None);
        assert!(docs.is_document_end(2));
        assert!(!docs.is_document_end(3));
        docs.validate_tape(&tape).unwrap();
        assert_eq!(encode_token_virtual_end_content(0).unwrap(), 1);
        assert_eq!(encode_token_virtual_end_content(TOKEN_PUBLIC_CONTENT_MAX).unwrap(), 100_278);
        assert_eq!(decode_token_virtual_end_content(1).unwrap(), 0);
        assert_eq!(decode_token_virtual_end_content(100_278).unwrap(), TOKEN_PUBLIC_CONTENT_MAX);
        assert!(encode_token_virtual_end_content(TOKEN_PUBLIC_CONTENT_MAX + 1).is_err());
        assert!(decode_token_virtual_end_content(0).is_err());
        assert!(decode_token_virtual_end_content(100_279).is_err());
        // Adversarial tape shapes are refused by name.
        for bad in [
            vec![1u32, 2, 0, 0],      // duplicate END
            vec![1, 0, 2, 0],         // END not final
            vec![1, 2, 3],            // missing END
            vec![1, 100_279, 0],      // out-of-range legacy TERM code
        ] {
            let counts = vec![bad.len() as u32 - 1];
            let e = SymbolTape::from_symbols_with_policy(
                TOKEN_VIRTUAL_END_ALPHABET,
                BoundaryPolicy::TOKEN_VIRTUAL_END,
                bad,
                Some(&counts),
            )
            .unwrap_err()
            .to_string();
            assert!(e.contains("TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID"), "{e}");
        }
        let e = token_virtual_end_tape(&[0, 1], &[1]).unwrap_err().to_string();
        assert!(e.contains("TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID"), "{e}");
        let empty_doc = token_virtual_end_tape(&[0], &[0, 1]).unwrap();
        assert_eq!(empty_doc.1.starts, vec![0, 0]);
        assert_eq!(empty_doc.1.ends, vec![0, 1]);
        empty_doc.1.validate_tape(&empty_doc.0).unwrap();
        let e = token_virtual_end_tape(&[], &[0, 0, 0]).unwrap();
        assert_eq!(e.0.symbol_count, 1);
        assert_eq!(e.0.symbols, vec![0]);
        assert_eq!(e.1.doc_count(), 3);
        assert_eq!(e.1.starts, vec![0, 0, 0]);
        assert_eq!(e.1.ends, vec![0, 0, 0]);
        e.1.validate_tape(&e.0).unwrap();
        assert_eq!(e.1.locate(0), None);
        let empty = token_virtual_end_tape(&[], &[]).unwrap();
        assert_eq!(empty.0.symbol_count, 1);
        assert_eq!(empty.0.token_count, 0);
        assert_eq!(empty.0.doc_count, 0);
        assert_eq!(empty.1.doc_count(), 0);
        assert_eq!(empty.1.corpus_len, 0);
    }

    #[test]
    fn token_virtual_end_generic_order_matches_direct_suffix_oracle() {
        let (tokens, doc_counts) = token_virtual_fixture();
        let (tape, docs) = token_virtual_end_tape(&tokens, &doc_counts).unwrap();
        let q = tape.load_q_symbols().unwrap();
        let n = q.len() as u64;
        assert_eq!(n, tokens.len() as u64 + 1);
        assert_eq!(q, tape.index_order_tape());
        assert_eq!(q.last().copied(), Some(TOKEN_VIRTUAL_END_CODE));
        assert_eq!(q.iter().filter(|&&s| s == TOKEN_VIRTUAL_END_CODE).count(), 1);
        let oracle = direct_suffix_order_reference(&q);
        assert_eq!(oracle[0], n - 1, "virtual END row sorts first");
        let scratch = tempfile::tempdir().unwrap();
        let (l1, levels) = run_pfp_chain(&tape, scratch.path(), 2).unwrap();
        let (order, stats) = expand_owned_offsets(&tape, &l1, levels, 2).unwrap();
        assert_eq!(stats.owned_offsets, n);
        assert_eq!(order, oracle, "token virtual-END generic order differs from oracle");
        docs.validate_tape(&tape).unwrap();
        // The streaming global index accepts the virtual policy (BWT/C/wavelet/SA)
        // and is range-size invariant like the structural policy.
        let d0 = tempfile::tempdir().unwrap();
        let d1 = tempfile::tempdir().unwrap();
        let whole = build_global_index(&tape, &oracle, 0, d0.path()).unwrap();
        let split = build_global_index(&tape, &oracle, 5, d1.path()).unwrap();
        assert_eq!(whole.c_table, split.c_table);
        assert_eq!(whole.bwt_sha256, split.bwt_sha256);
        assert_eq!(whole.wavelet.bytes, split.wavelet.bytes);
        assert_eq!(
            fs::read(&whole.wavelet.path).unwrap(),
            fs::read(&split.wavelet.path).unwrap()
        );
        assert_eq!(whole.c_table[1] - whole.c_table[0], 1);
        assert_eq!(whole.c_table[whole.c_table.len() - 1], n);
        assert_eq!(whole.c_table[whole.c_table.len() - 1] - whole.c_table[1], n - 1);
        // The in-memory reference index (C table, BWT inversion, wavelet)
        // accepts the same virtual-END policy.
        let reference = build_global_index_reference(&tape, &oracle, 5).unwrap();
        assert_eq!(reference.c_table, whole.c_table);
        assert_eq!(reference.bwt_sha256, whole.bwt_sha256);
        // The full generic pipeline (PFP recursion + S3-LAYERFLAT streaming
        // expansion + S4 wavelet/C/SA) accepts the virtual policy unchanged.
        let dfull = tempfile::tempdir().unwrap();
        let (full, full_stats) =
            build_generic_global_index(&tape, dfull.path(), 2, 5).unwrap();
        assert_eq!(full_stats.owned_offsets, n);
        assert_eq!(full.c_table, whole.c_table);
        assert_eq!(full.bwt_sha256, whole.bwt_sha256);
        assert_eq!(full.samples.bytes, split.samples.bytes);
        assert_eq!(
            fs::read(&full.wavelet.path).unwrap(),
            fs::read(&split.wavelet.path).unwrap()
        );
    }

    #[test]
    fn token_virtual_end_bwt_rows_are_forward_next_tokens() {
        let tokens = vec![0u32, 5, 5, 7, 0, 9];
        let doc_counts = vec![3u32, 0, 2, 1];
        let (tape, docs) = token_virtual_end_tape(&tokens, &doc_counts).unwrap();
        let q = tape.index_order_tape();
        let n = q.len() as u64;
        let m = tokens.len() as u64;
        let sa = direct_suffix_order_reference(&q);
        let bwt: Vec<u32> = sa
            .iter()
            .map(|&p| q[if p == 0 { n as usize - 1 } else { p as usize - 1 }])
            .collect();
        let rank_of = |pos: u64| sa.iter().position(|&x| x == pos).unwrap();
        // Q position m - e is the reversed prefix context ending at token e;
        // its BWT row symbol is the forward next token C[e] (or END at e = m).
        for e in 0..m {
            let p = m - e;
            let sym = bwt[rank_of(p)];
            assert_eq!(
                sym,
                tokens[e as usize] + 1,
                "row for context ending at {e} must hold forward next token"
            );
            assert_ne!(sym, TOKEN_VIRTUAL_END_CODE);
        }
        assert_eq!(bwt[rank_of(0)], TOKEN_VIRTUAL_END_CODE);
        assert_eq!(bwt.iter().filter(|&&s| s == TOKEN_VIRTUAL_END_CODE).count(), 1);
        // The tape has no SEP: at a doc end the raw BWT row symbol is the next
        // document's first token, while the classifier reports the virtual
        // document-end SEP branch for query accounting.
        let doc0_end = 3u64;
        let raw_next = bwt[rank_of(m - doc0_end)];
        assert_eq!(raw_next, tokens[doc0_end as usize] + 1);
        assert_eq!(
            docs.classify_token_virtual_end_branch(0, doc0_end, raw_next).unwrap(),
            TokenVirtualEndBranch::DocEndVirtualSep
        );
        assert_eq!(
            docs.classify_token_virtual_end_branch(0, 1, tape.symbols[1]).unwrap(),
            TokenVirtualEndBranch::NextToken(tokens[1])
        );
        // Last document end is also the complete virtual-END boundary.
        assert_eq!(
            docs.classify_token_virtual_end_branch(5, 6, TOKEN_VIRTUAL_END_CODE).unwrap(),
            TokenVirtualEndBranch::DocEndVirtualSep
        );
        let e = docs
            .classify_token_virtual_end_branch(1, 4, tape.symbols[4])
            .unwrap_err()
            .to_string();
        assert!(e.contains("TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID"), "{e}");
        let e = docs
            .classify_token_virtual_end_branch(1, 2, TOKEN_VIRTUAL_END_CODE)
            .unwrap_err()
            .to_string();
        assert!(e.contains("TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID"), "{e}");
        let e = docs
            .classify_token_virtual_end_branch(0, 1, 100_279)
            .unwrap_err()
            .to_string();
        assert!(e.contains("TOKEN_INDEX_VIRTUAL_END_POLICY_INVALID"), "{e}");
    }

    #[test]
    fn token_virtual_end_duplicate_contexts_and_token_zero_vs_end() {
        let tokens = vec![0u32, 0, 1, 0, 0, 1, 0, 2, 0, 0, 1, 0, 2];
        let doc_counts = vec![6u32, 0, 7];
        let (tape, docs) = token_virtual_end_tape(&tokens, &doc_counts).unwrap();
        assert_eq!(tape.symbols[0], 1, "public token 0 is code 1, not END");
        assert_eq!(tape.symbols[tape.symbols.len() - 1], 0);
        let q = tape.index_order_tape();
        let oracle = direct_suffix_order_reference(&q);
        let mut check = oracle.clone();
        check.sort_unstable();
        assert_eq!(check, (0..q.len() as u64).collect::<Vec<_>>());
        assert_eq!(oracle[0], q.len() as u64 - 1);
        // Duplicate token patterns keep distinct suffix rows (unique END).
        let scratch = tempfile::tempdir().unwrap();
        let (l1, levels) = run_pfp_chain(&tape, scratch.path(), 1).unwrap();
        let (order, _) = expand_owned_offsets(&tape, &l1, levels, 1).unwrap();
        assert_eq!(order, oracle);
        assert!(
            docs.classify_token_virtual_end_branch(0, 6, tape.symbols[6]).unwrap()
                == TokenVirtualEndBranch::DocEndVirtualSep
        );
    }

    #[test]
    fn token_virtual_end_disk_spool_tape_matches_in_memory() {
        let tokens = vec![0u32, 3, 3, TOKEN_PUBLIC_CONTENT_MAX, 0];
        let doc_counts = vec![2u32, 0, 3];
        let (mem_tape, mem_docs) = token_virtual_end_tape(&tokens, &doc_counts).unwrap();
        let dir = tempfile::tempdir().unwrap();
        let s_path = dir.path().join("S.pak");
        let width = packed_symbol_width(TOKEN_VIRTUAL_END_ALPHABET.word_bits);
        {
            let mut w = PackedTape::create(
                &s_path,
                u64::from(TOKEN_VIRTUAL_END_ALPHABET.sigma),
                width,
                mem_tape.symbol_count,
            )
            .unwrap();
            for &s in &mem_tape.symbols {
                w.push(s).unwrap();
            }
            w.finish().unwrap();
        }
        let s_tape = PackedTape::open(&s_path, None).unwrap();
        let q_path = dir.path().join("Q.ids");
        write_q_ids_from_packed_with_term(
            &q_path,
            &s_tape,
            u64::from(TOKEN_VIRTUAL_END_ALPHABET.sigma),
            TOKEN_VIRTUAL_END_CODE,
        )
        .unwrap();
        let d_path = dir.path().join("docs.spool");
        let (spool, _counts_sha) = {
            let mut w = DocsSpoolWriter::create(&d_path).unwrap();
            let mut first = 0u64;
            for &c in &doc_counts {
                w.push(first, c, c == 0).unwrap();
                first += u64::from(c);
            }
            w.finish().unwrap()
        };
        let (disk_tape, disk_docs) =
            token_virtual_end_tape_from_spool(q_path, spool).unwrap();
        assert_eq!(disk_docs, mem_docs);
        assert_eq!(disk_tape.policy, mem_tape.policy);
        assert_eq!(disk_tape.symbol_count, mem_tape.symbol_count);
        assert_eq!(disk_tape.token_count, mem_tape.token_count);
        assert_eq!(disk_tape.doc_count, mem_tape.doc_count);
        assert_eq!(disk_tape.separator_count, 0);
        assert_eq!(disk_tape.global_terminator_count, 1);
        assert_eq!(disk_tape.load_q_symbols().unwrap(), mem_tape.index_order_tape());
        disk_docs.validate_tape(&disk_tape).unwrap();
    }

    #[test]
    fn token_virtual_end_all_empty_corpus_builds_and_indexes() {
        for doc_counts in [Vec::<u32>::new(), vec![0u32, 0, 0]] {
            let (tape, docs) = token_virtual_end_tape(&[], &doc_counts).unwrap();
            assert_eq!(tape.symbol_count, 1);
            assert_eq!(docs.locate(0), None);
            let scratch = tempfile::tempdir().unwrap();
            let (build, stats) =
                build_generic_global_index(&tape, scratch.path(), 1, 0).unwrap();
            assert_eq!(stats.owned_offsets, 1);
            assert_eq!(build.c_table.len(), 100_280);
            assert_eq!(build.c_table[0], 0);
            assert_eq!(build.c_table[1], 1);
            assert_eq!(build.c_table[100_279], 1);
            docs.validate_tape(&tape).unwrap();
        }
    }

}
