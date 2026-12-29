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

use crate::symbol_expansion::{Alphabet, DocRow, SymbolTape};
use anyhow::{bail, ensure, Result};

/// The declared boundary policy of a symbol tape.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum BoundaryPolicy {
    /// Token structural boundary: one `SEP` after every document including
    /// empty documents, one global `TERM` at the complete-corpus end.
    TokenStructural { sep_id: u32, term_id: u32 },
    /// Byte virtual-END boundary: raw bytes with no inserted separator; one
    /// unused raw byte value is reserved as the byte parser's END code and the
    /// virtual END sentinel sorts below every real byte.
    ByteVirtualEnd { unused_end_byte: u8 },
}

/// Lab byte alphabet for a virtual-END tape: symbol `0` is the virtual END and
/// the present raw byte codes occupy `1..=255`. `sep_id` is unused by this
/// policy (there is no separator symbol in the byte order).
pub const BYTE_VIRTUAL_END_ALPHABET: Alphabet = Alphabet {
    name: "byte_virtual_end256",
    sigma: 256,
    content_max: 255,
    sep_id: 0,
    term_id: 0,
    levels: 8,
    word_bits: 8,
};

/// Document boundaries shared by both alphabets. The coordinate space is the
/// policy's symbol order: raw byte offsets for `ByteVirtualEnd` (documents
/// cover `[start, end)` and the virtual END at `corpus_len` is outside every
/// document), and tape symbol offsets for `TokenStructural` (document content
/// covers `[start, end)`, the SEP symbol is at `end`, and the next document
/// starts at `end + 1`; empty documents have `start == end`).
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
            BoundaryPolicy::ByteVirtualEnd { .. } => {
                bail!("SYMBOL_BOUNDARY_INVALID: token rows require a TokenStructural policy")
            }
        }
    }

    /// Validate the boundary shape for this policy.
    pub fn validate(&self) -> Result<()> {
        ensure!(
            !self.starts.is_empty() && self.starts.len() == self.ends.len(),
            "SYMBOL_BOUNDARY_INVALID: document table length mismatch"
        );
        ensure!(
            self.starts[0] == 0,
            "SYMBOL_BOUNDARY_INVALID: first document must start at zero"
        );
        match self.policy {
            BoundaryPolicy::ByteVirtualEnd { unused_end_byte: _ } => {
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
    /// that document's end. Positions at a SEP, TERM, or the byte virtual END
    /// are outside any document (`None`); context is clamped at document ends.
    pub fn locate(&self, pos: u64) -> Option<(u64, u64)> {
        let next = self.starts.partition_point(|&s| s <= pos);
        let doc = next.checked_sub(1)?;
        if pos < self.ends[doc] {
            Some((doc as u64, self.ends[doc] - pos))
        } else {
            None
        }
    }

    /// Validate a constructed tape against this policy's basic shape.
    pub fn validate_tape(&self, tape: &SymbolTape) -> Result<()> {
        match self.policy {
            BoundaryPolicy::TokenStructural { sep_id, term_id } => {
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
            BoundaryPolicy::ByteVirtualEnd { unused_end_byte: _ } => {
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

#[cfg(test)]
mod tests {
    use super::*;
    use crate::symbol_expansion::{
        expand_owned_offsets, run_pfp_chain, SymbolTape, TOKEN_ALPHABET,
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
}
