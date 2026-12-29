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
use std::path::PathBuf;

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
            BoundaryPolicy::ByteVirtualEnd { unused_end_byte: _ } => {
                ensure!(
                    tape.policy == self.policy,
                    "SYMBOL_BOUNDARY_INVALID: tape policy differs from document table"
                );
                ensure!(
                    tape.symbol_count == self.corpus_len + 1,
                    "SYMBOL_BOUNDARY_INVALID: byte tape must add one virtual END row"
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
        Ok(())
    }
}

/// Build the lab byte-virtual-END `SymbolTape` from raw bytes and a document
/// start table. No `SEP` symbol is inserted into the ordered tape and the
/// virtual END is present once at position `N` of `Q = raw ++ [END]` (stored in
/// `S` reversed so the generic engine's `Q` is the canonical forward tape).
/// Returns the tape and its `DocumentTable`; the byte product path is not wired
/// to this constructor.
pub fn byte_virtual_end_tape(
    raw: &[u8],
    doc_starts: &[u64],
    unused_end_byte: u8,
) -> Result<(SymbolTape, DocumentTable)> {
    ensure!(
        !raw.is_empty(),
        "SYMBOL_BOUNDARY_INVALID: raw byte tape is empty"
    );
    let mut present = [false; 256];
    for &b in raw {
        present[b as usize] = true;
    }
    ensure!(
        !present[unused_end_byte as usize],
        "SYMBOL_BOUNDARY_INVALID: unused END byte {unused_end_byte} occurs in raw tape"
    );
    let mut raw_code = [0u32; 256];
    let mut next_code = 1u32;
    for (b, seen) in present.iter().enumerate() {
        if *seen {
            raw_code[b] = next_code;
            next_code += 1;
        }
    }
    ensure!(
        next_code <= 256,
        "SYMBOL_BOUNDARY_INVALID: too many content byte values"
    );
    let docs = DocumentTable::from_byte_docs(raw.len() as u64, doc_starts, unused_end_byte)?;
    // S = reverse(T_codes) ++ [END] so Q = rotate_left(reverse(S), 1) is the
    // canonical forward tape T_codes ++ [END].
    let mut symbols = Vec::with_capacity(raw.len() + 1);
    for &b in raw.iter().rev() {
        symbols.push(raw_code[b as usize]);
    }
    symbols.push(0);
    let tape = SymbolTape {
        alphabet: BYTE_VIRTUAL_END_ALPHABET,
        policy: BoundaryPolicy::ByteVirtualEnd { unused_end_byte },
        symbols,
        rows: Vec::new(),
        q_column: None,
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
    use crate::symbol_expansion::{
        build_generic_global_index, build_global_index, build_global_index_reference,
        expand_owned_offsets, run_pfp_chain, write_q_ids_from_packed_with_term, SymbolTape,
        TOKEN_ALPHABET, TOKEN_VIRTUAL_END_ALPHABET,
    };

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
        assert_eq!(direct_suffix_order_reference(&tiny), naive_suffix_order(&tiny));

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
