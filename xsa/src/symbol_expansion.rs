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
    check_s2_lift_workspace_for_profile, packed_symbol_width, CapProfile, PFP_LIFT_SORT_GRANT_BYTES,
    PackedTape, PackedTapeWriter, PACKED_HEADER_BYTES, POSITION_LEAF_MAX, CAP_PROFILE_DEFAULT,
    STAGE_RSS_CREDIT_BYTES, TAIL_RESIDENT_CREDIT_BYTES, TAIL_SCRATCH_CEILING_BYTES,
};
use crate::build_pfp::columns::{IDS_MAGIC, INV_MAGIC, TYPE_MAGIC, HEADER as COL_HEADER, width_for as col_width_for};
use anyhow::{anyhow, bail, ensure, Context, Result};
use rayon::prelude::*;
use sha2::{Digest, Sha256};
use std::collections::VecDeque;
use std::fs::{self, File, OpenOptions};
use std::io::{Read, Write};
use std::os::unix::fs::FileExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::Arc;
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
    pub content_max: u32,
    pub sep_id: u32,
    pub term_id: u32,
    pub levels: u32,
    pub word_bits: u32,
}

pub const TOKEN_ALPHABET: Alphabet = Alphabet {
    name: "token100280",
    sigma: 100_280,
    content_max: 100_277,
    sep_id: 100_278,
    term_id: 100_279,
    levels: 17,
    word_bits: 17,
};

pub const BYTE_ALPHABET: Alphabet = Alphabet {
    name: "byte256",
    sigma: 256,
    content_max: 253,
    sep_id: 254,
    term_id: 255,
    levels: 8,
    word_bits: 8,
};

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
    /// In-memory symbol tape (`S` order); empty for the disk-backed product tape.
    pub symbols: Vec<u32>,
    /// In-memory document rows; empty when `spool` is used (product path).
    pub rows: Vec<DocRow>,
    /// Disk-backed global index-order column (`Q.ids`, `XSCIDS01`); product path.
    pub q_column: Option<PathBuf>,
    /// Disk-backed document-row spool; product path.
    pub spool: Option<crate::bounded::DocsSpool>,
    pub doc_count: u64,
    pub token_count: u64,
    pub symbol_count: u64,
    pub separator_count: u64,
    pub global_terminator_count: u64,
}

impl SymbolTape {
    /// Validate the one uniform boundary policy over a complete global tape.
    /// Document counts, when supplied, must agree with the tape's SEP rows.
    pub fn from_symbols(
        alphabet: Alphabet,
        symbols: Vec<u32>,
        doc_counts: Option<&[u32]>,
    ) -> Result<Self> {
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
                    v <= alphabet.content_max,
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
            symbols,
            rows,
            q_column: None,
            spool: None,
            doc_count,
            token_count: token_first,
            symbol_count: n,
            separator_count: seps,
            global_terminator_count: terms,
        })
    }

    /// Adopt a disk-backed product tape: `Q.ids` column plus document spool.
    /// The boundary policy is validated by one sequential scan of `Q` and the
    /// docs spool accounting; the global TERM is `Q[N-1]`.
    pub fn from_bounded(
        alphabet: Alphabet,
        q_column: PathBuf,
        spool: crate::bounded::DocsSpool,
    ) -> Result<Self> {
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
                            v <= u64::from(alphabet.content_max),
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
            symbols: Vec::new(),
            rows: Vec::new(),
            q_column: Some(q_column),
            spool: Some(spool),
            doc_count,
            token_count,
            symbol_count: n,
            separator_count: seps,
            global_terminator_count: terms,
        })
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
            ensure!(
                out.last().copied() == Some(self.alphabet.term_id),
                "TOKEN_INDEX_TERM_POLICY_INVALID: Q must end with one global TERM"
            );
            Ok(out)
        } else {
            Ok(self.index_order_tape())
        }
    }

    /// Global index-order tape `Q = rotate_left(reverse(S), 1)`; the unique
    /// global TERM is Q[N-1].  Test/small-tape helper; the product builder
    /// streams Q into scratch without materialising this vector.
    pub fn index_order_tape(&self) -> Vec<u32> {
        let n = self.symbols.len();
        let mut q = Vec::with_capacity(n);
        for i in (0..n - 1).rev() {
            q.push(self.symbols[i]);
        }
        q.push(self.alphabet.term_id);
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
    let width = col_width_for(k.saturating_sub(1));
    let n = tape.n;
    ensure!(n > 1, "TOKEN_INDEX_GLOBAL_TABLE_INVALID: tape too short for Q.ids");
    let mut head = vec![0u8; COL_HEADER as usize];
    head[0..8].copy_from_slice(IDS_MAGIC);
    head[8..16].copy_from_slice(&n.to_le_bytes());
    head[16..24].copy_from_slice(&k.to_le_bytes());
    head[24..32].copy_from_slice(&(width as u64).to_le_bytes());
    let mut f = File::create(path).with_context(|| format!("create {}", path.display()))?;
    f.write_all(&head)?;
    let mut buf: Vec<u8> = Vec::with_capacity(1 << 20);
    let mut block: Vec<u32> = Vec::new();
    // S positions [0, n-1); Q emits them in reverse, then the global TERM.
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
    write_packed(&mut buf, u64::from(tape.sigma.saturating_sub(1) as u32), width);
    // The last symbol of S is always the unique global TERM (sigma-1).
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
    ensure!(n > 1, "TOKEN_INDEX_GLOBAL_TABLE_INVALID: tape too short for Q.ids");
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
    write_packed(&mut buf, u64::from(tape.alphabet.term_id), width);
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

#[derive(Clone, Copy, Debug)]
struct Census {
    n: u64,
    m: u64,
    k: u64,
    owned: u64,
    max_id: u64,
}

fn read_census(path: &Path) -> Result<Census> {
    let b = fs::read(path).with_context(|| format!("read census {}", path.display()))?;
    ensure!(
        b.len() == 40,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad PFP census extent in {}",
        path.display()
    );
    let word = |i: usize| u64::from_le_bytes(b[8 * i..8 * i + 8].try_into().unwrap());
    Ok(Census {
        n: word(0),
        m: word(1),
        k: word(2),
        owned: word(3),
        max_id: word(4),
    })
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

/// Naming-workspace (RSS) stage credit for one `pfp_parse ids` level over `n`
/// packed lower symbols.  The streaming decode keeps only bounded stripe
/// buffers plus the fixed 4 GiB resident ambiguous-tail credit live, so the
/// charge is independent of `n` (S2 design) and the declared credit is the
/// fixed 32 GiB stage dial.  Refuses by name if the fixed charge ever exceeds
/// the stage credit.
fn pfp_naming_workspace_bytes_for_profile(_n: u64, profile: &CapProfile) -> Result<u64> {
    let need = TAIL_RESIDENT_CREDIT_BYTES.saturating_add(PFP_FIXED_CONTROL_BYTES);
    ensure!(
        need <= profile.s2_rss_credit,
        "TOKEN_SPACE_EXPANSION_WORKSPACE_REFUSED: fixed streaming charge {need} B exceeds {} B S2 stage credit (cap_profile={})",
        profile.s2_rss_credit,
        profile.name
    );
    Ok(profile.s2_rss_credit)
}

fn pfp_naming_workspace_bytes(n: u64) -> Result<u64> {
    pfp_naming_workspace_bytes_for_profile(n, &CAP_PROFILE_DEFAULT)
}

/// Charged scratch/order-metadata allowance (`cap`) for one `pfp_parse ids`
/// level over `n` packed lower symbols with projected occurrence/dictionary
/// counts: ambiguous tails are capped at the declared 24 GB ceiling, and the
/// whole parse scratch ledger is checked against the selected profile's cap.
fn pfp_parse_scratch_bytes_for_profile(n: u64, profile: &CapProfile) -> Result<u64> {
    let (m, k) = crate::bounded::projected_mk(n);
    let ledger = charge_s2_parse_scratch(n, m, k, 100_280);
    ensure!(
        ledger <= profile.scratch_ledger_cap_bytes,
        "TOKEN_SPACE_EXPANSION_SCRATCH_REFUSED: n={n} parse scratch {ledger} B > {} B cap (cap_profile={})",
        profile.scratch_ledger_cap_bytes,
        profile.name
    );
    Ok(ledger.max(PFP_SCRATCH_FLOOR_BYTES))
}

fn pfp_parse_scratch_bytes(n: u64) -> Result<u64> {
    pfp_parse_scratch_bytes_for_profile(n, &CAP_PROFILE_DEFAULT)
}

fn pfp_stage_budgets_for_profile(n: u64, profile: &CapProfile) -> Result<(u64, u64)> {
    Ok((
        pfp_naming_workspace_bytes_for_profile(n, profile)?,
        pfp_parse_scratch_bytes_for_profile(n, profile)?,
    ))
}

fn pfp_stage_budgets(n: u64) -> Result<(u64, u64)> {
    pfp_stage_budgets_for_profile(n, &CAP_PROFILE_DEFAULT)
}

/// Charged ambiguous-tail check before the C++ gather allocates anything:
/// resident credit is fixed at 4 GiB and the spilled extent is capped at the
/// declared 24 GB ceiling.
fn pfp_tail_credit_check(volume: u64) -> Result<()> {
    ensure!(
        volume <= TAIL_SCRATCH_CEILING_BYTES,
        "TOKEN_SPACE_EXPANSION_TAIL_CREDIT_REFUSED: tail volume {volume} B > {} B ceiling (resident credit {} B)",
        TAIL_SCRATCH_CEILING_BYTES,
        TAIL_RESIDENT_CREDIT_BYTES
    );
    Ok(())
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

pub fn run_pfp_chain_with_profile(
    tape: &SymbolTape,
    scratch: &Path,
    workers: usize,
    profile: &CapProfile,
) -> Result<(PathBuf, u64)> {
    let alphabet = tape.alphabet;
    let n = tape.symbol_count;
    ensure!(
        n > 1,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: tape too short for suffix order"
    );
    ensure!(
        workers >= 1 && workers <= 256,
        "TOKEN_SPACE_EXPANSION_STAGE_FAILED: workers must be 1..=256"
    );
    // Charge the parse grants before writing Q.ids or allocating any corpus-
    // proportional temporary, so too-large tapes fail closed here.
    let (p1_workspace, p1_scratch) = pfp_stage_budgets_for_profile(n, profile)?;
    let root = scratch.join("symbol-expansion");
    ensure_scratch_dir(&root)?;
    let qids = if let Some(pre) = &tape.q_column {
        // Product path: S1 already streamed Q.ids from the packed tape.
        pre.clone()
    } else {
        let qids = root.join("Q.ids");
        write_q_ids_column(&qids, tape, u64::from(alphabet.sigma))?;
        qids
    };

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
        let c = read_census(&levels.last().unwrap().join("census"))?;
        ensure!(
            c.n > 0 && c.m > 0 && c.k > 0 && c.k <= c.m && c.m <= c.n && c.owned <= c.n,
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: invalid PFP census at level {level}"
        );
        if c.m == 1 {
            break;
        }
        ensure!(
            level < MAX_PFP_LEVELS,
            "TOKEN_SPACE_EXPANSION_STAGE_FAILED: PFP recursion did not reach a trivial leaf within {MAX_PFP_LEVELS} levels (m={})",
            c.m
        );
        let next = root.join(format!("l{}", level + 1));
        ensure_scratch_dir(&next)?;
        let parse_path = levels.last().unwrap().join("parse.u64");
        let (next_workspace, next_scratch) = pfp_stage_budgets_for_profile(c.m, profile)?;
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
    // One occurrence at the trivial leaf: seeded inverse rank 1, END rank 0.
    write_seed_inverse(&levels.last().unwrap().join("inverse"))?;
    for i in (0..levels.len().saturating_sub(1)).rev() {
        let lower = levels[i].join("parse.u64");
        let child = &levels[i + 1];
        let out_inv = levels[i].join("inverse");
        // Charged lift scratch allowance from the child census (wire postings +
        // the new packed inverse + header), never a silent fixed cap.  The
        // workspace grant passed as `memory` mirrors the C++ View/control base
        // formula from the same census and is charged against the S2 RSS
        // credit; current caps stay fail-closed.
        let cc = read_census(&child.join("census"))?;
        let lift_charge = charge_s2_lift_scratch(cc.n, cc.owned);
        ensure!(
            lift_charge <= profile.scratch_ledger_cap_bytes,
            "TOKEN_SPACE_EXPANSION_SCRATCH_REFUSED: lift P{}->P{} charge {lift_charge} B > {} B cap (cap_profile={})",
            i + 2,
            i + 1,
            profile.scratch_ledger_cap_bytes,
            profile.name
        );
        let (_lift_base, lift_memory) = check_s2_lift_workspace_for_profile(
            profile,
            cc.k,
            cc.m,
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
    let l1_dir = levels.into_iter().next().unwrap();
    Ok((l1_dir, u64::from(level)))
}

// -------------------------------------------------------- owned-offset expansion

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
    slices.into_par_iter().for_each(|slice| {
        let mut ws = RefineWs::new(sigma);
        ws.sort_slice(slice, &ctx, sigma);
    });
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
    };
    let _ = workers;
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
            buf.extend_from_slice(b"XSTK2-RANGE-CARRY-V2");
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
            b.len() >= 168,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet member too short"
        );
        ensure!(
            &b[0..8] == b"XGWV2\0\0\0",
            "TOKEN_INDEX_WAVELET_INVALID: bad wavelet magic"
        );
        let ver = u32::from_le_bytes(b[8..12].try_into().unwrap());
        let lv = u32::from_le_bytes(b[12..16].try_into().unwrap());
        let sig = u32::from_le_bytes(b[16..20].try_into().unwrap());
        let rbb = u32::from_le_bytes(b[20..24].try_into().unwrap());
        ensure!(
            ver == 2,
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
        let mut zeros = Vec::with_capacity(lv as usize);
        for i in 0..lv as usize {
            zeros.push(u64::from_le_bytes(
                b[32 + 8 * i..40 + 8 * i].try_into().unwrap(),
            ));
        }
        let nbytes = (n + 7) / 8;
        let nblocks = (n + RANK_BLOCK - 1) / RANK_BLOCK;
        let expected = 168u64
            .checked_add(u64::from(lv) * (nbytes + nblocks * 8))
            .ok_or_else(|| anyhow!("TOKEN_INDEX_WAVELET_INVALID: wavelet extent overflow"))?;
        ensure!(
            b.len() as u64 == expected,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet member extent"
        );
        let mut packed = Vec::with_capacity(lv as usize);
        let mut rb = Vec::with_capacity(lv as usize);
        let mut off = 168usize;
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
            len >= 168,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet member too short"
        );
        let mut hdr = [0u8; 168];
        read_at_full(f, off, &mut hdr)?;
        ensure!(
            &hdr[0..8] == b"XGWV2\0\0\0",
            "TOKEN_INDEX_WAVELET_INVALID: bad wavelet magic"
        );
        let ver = u32::from_le_bytes(hdr[8..12].try_into().unwrap());
        let lv = u32::from_le_bytes(hdr[12..16].try_into().unwrap());
        let sig = u32::from_le_bytes(hdr[16..20].try_into().unwrap());
        let rbb = u32::from_le_bytes(hdr[20..24].try_into().unwrap());
        ensure!(
            ver == 2,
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
        let mut zeros = Vec::with_capacity(lv as usize);
        for i in 0..lv as usize {
            zeros.push(u64::from_le_bytes(
                hdr[32 + 8 * i..40 + 8 * i].try_into().unwrap(),
            ));
        }
        let nbytes = (n + 7) / 8;
        let nblocks = (n + RANK_BLOCK - 1) / RANK_BLOCK;
        let expected = 168u64
            .checked_add(u64::from(lv) * (nbytes + nblocks * 8))
            .ok_or_else(|| anyhow!("TOKEN_INDEX_WAVELET_INVALID: wavelet extent overflow"))?;
        ensure!(
            len == expected,
            "TOKEN_INDEX_WAVELET_INVALID: wavelet member extent"
        );
        let padded = (((nbytes + 7) / 8) * 8) as usize;
        let mut packed = Vec::with_capacity(lv as usize);
        let mut rb = Vec::with_capacity(lv as usize);
        let mut at = off + 168;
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
        let mut out = Vec::with_capacity(
            168 + self.levels as usize * (self.nbytes as usize + self.nblocks as usize * 8),
        );
        out.extend_from_slice(b"XGWV2\0\0\0");
        out.extend_from_slice(&2u32.to_le_bytes());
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
const S3_CACHE_SHARDS: usize = 64;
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

/// Read-only symbol source for the global index-order tape `Q`.
enum QSource {
    Mem(Vec<u32>),
    Column(BoundedColumn),
}

impl QSource {
    fn open(tape: &SymbolTape) -> Result<Self> {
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

/// One streaming S3 SA-samples member file (XGSA2 layout).
#[derive(Clone, Debug)]
pub struct SamplesFileRef {
    pub path: PathBuf,
    pub n: u64,
    pub count: u64,
    pub bytes: u64,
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
    // Samples member: XGSA2 header + u64 LE rows.
    let mut sf = OpenOptions::new()
        .create(true)
        .truncate(true)
        .read(true)
        .write(true)
        .open(&samples_path)?;
    {
        let mut h = [0u8; 32];
        h[0..8].copy_from_slice(b"XGSA2\0\0\0");
        h[8..12].copy_from_slice(&2u32.to_le_bytes());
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
    ensure!(
        counts[tape.alphabet.term_id as usize] == 1,
        "TOKEN_INDEX_TERM_POLICY_INVALID: BWT must carry exactly one global TERM"
    );
    ensure!(
        counts[tape.alphabet.sep_id as usize] == tape.doc_count,
        "TOKEN_INDEX_SEP_POLICY_INVALID: BWT SEP frequency must equal doc_count"
    );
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
const S4_MAX_WORKERS: usize = 32;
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
        h[0..8].copy_from_slice(b"XGWV2\0\0\0");
        h[8..12].copy_from_slice(&2u32.to_le_bytes());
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
        buf.extend_from_slice(b"XSTK2-RANGE-CARRY-V2");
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
    ensure!(&h[0..8] == b"XGWV2\0\0\0", "TOKEN_INDEX_WAVELET_INVALID: bad wavelet magic");
    ensure!(u32::from_le_bytes(h[8..12].try_into().unwrap()) == 2, "TOKEN_INDEX_VERSION_UNSUPPORTED: wavelet member version");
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
    term_id: u32,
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
    let term = term_id as usize;
    ensure!(
        term + 1 < c_table.len() && c_table[term] == n - 1 && c_table[term + 1] == n,
        "TOKEN_INDEX_TERM_POLICY_INVALID: single global TERM row mismatch"
    );
    Ok(())
}

// ------------------------------------- streaming S3 MSD expansion + emit (W126)
//
// External-memory stable MSD distribution over the owned PFP windows: runs of
// ascending positions are represented as delta-varint scratch extents; large
// runs are split by symbol/successor digits into ordered child runs; small
// runs are refined in memory and emitted sequentially in final rank order
// (BWT + SA samples + permutation/strict-order verification). No whole-N
// in-RAM `Q`/`occ_of_pos`/`order`/`SA_R` arrays: the only corpus-proportional
// resident structures are the occurrence prefix `occ_start`, the streamed
// permutation bitmap and the bounded leaf workspaces, all charged against the
// fixed S3 stage credit before allocation.

const S3_OCC_BLOCK: u64 = 4096;
/// Pre-gathered leaf window length: `PREFIX_CUTOFF + 1` symbols plus one
/// captured `sym_prev` per position (the whole-file `wcap` extent is retired).
const S3_WINDOW_SYMS: usize = (PREFIX_CUTOFF + 1) as usize;
/// Charged per-worker leaf workspace with 64-bit occurrence ids and aligned
/// pre-gathered windows: original positions (8 B) + occurrence ids (8 B) +
/// captured `sym_prev` (4 B) + full window length (8 B) + bounded window
/// symbols (65 x 4 = 260 B) + slot-order index (4 B) + partition key/slot
/// temporaries (8 B) + sorted output positions/occ/symbols (20 B) = 320 B,
/// rounded to 384 B with Vec capacity slack; the transient SortWs count/group
/// tables are charged separately below.  Comparisons read these leaf-local
/// windows; only the rare both-windows->65 tail falls back to the bounded Q
/// reader.
const S3_LEAF_BYTES_PER_POS: u64 = 384;
/// Per-SortWs key table bytes: u64 counts + u32 touched keys + 24 B
/// (key, start, count) groups.
const S3_SORTWS_BYTES_PER_KEY: u64 = 8 + 4 + 24;
/// Minimum slice size for nested parallel group refinement within one leaf.
/// A grain choice (not a corpus-size branch): smaller slices stay local.
#[cfg(not(test))]
const S3_PAR_SORT_MIN: usize = 65536;
#[cfg(test)]
const S3_PAR_SORT_MIN: usize = 8;

/// Fixed S3 resident charge before any corpus-proportional allocation.  Each
/// configured worker owns one leaf workspace (positions, occurrence ids,
/// captured `sym_prev`, pre-gathered windows/slot order, partition
/// temporaries, nested group workspace) plus outer/inner SortWs count/group
/// tables and the per-bucket stable partition buffers plus the route reader
/// streaming buffer.  One layer's per-parent sweep state (route/segment
/// buffers and merge-heap entries) plus its per-(parent,bucket) sweep-time
/// route statistics are charged for the bounded active parent count
/// `n / (leaf_max + 1)`, and one layer's child node descriptors are charged
/// for `(parents + 1) * max_buckets`.  The occurrence prefix,
/// materialized sequential `succ` array, u64 block index, permutation bitmap,
/// transient inverse-validate bitset, the Q pread cache and the sequential Q
/// cursor ring are charged once.  No `wcap` cache/extent exists (window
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
    let parents = s3_parent_bound(n, leaf_max);
    let buckets = s3_max_buckets(sigma);
    (m + 1) * 8
        + m * 8
        + m.div_ceil(8)
        + n.div_ceil(S3_OCC_BLOCK) * 8
        + n.div_ceil(64) * 8
        + S3_READER_CACHE_BYTES
        + (S3_QCUR_RING * S3_CACHE_BLOCK_BYTES) as u64
        + parents * (S3_ROUTE_BUF as u64 + S3_SEG_BUF as u64 + S3_HEAP_BYTES)
        + parents * buckets * S3_ROUTE_STATS_BYTES
        + w * (leaf_max * S3_LEAF_BYTES_PER_POS
            + 2 * sigma as u64 * S3_SORTWS_BYTES_PER_KEY
            + buckets * S3_PART_BUF as u64
            + S3_ROUTERD_BUF
            + 4096)
        + (parents + 1) * buckets * S3_NODE_BYTES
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
    /// before calling).
    #[inline]
    fn advance(&self, cur: &mut OccCursor, p: u64) -> u64 {
        let mut o = cur.occ;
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
                    let start = block * c.elems_per_block;
                    let nelem = c.elems.saturating_sub(start).min(c.elems_per_block) as usize;
                    let base = slot * S3_CACHE_BLOCK_BYTES;
                    read_at_full(
                        &c.file,
                        c.header + start * c.width as u64,
                        &mut self.data[base..base + nelem * c.width],
                    )?;
                    self.tags[slot] = block;
                }
                Ok(read_packed_at(
                    &self.data,
                    slot * S3_CACHE_BLOCK_BYTES + within * c.width,
                    c.width,
                ) as u32)
            }
        }
    }
}

/// Per-parent route stream write buffer; `S3_ROUTE_BUF` bytes per parent.
const S3_ROUTE_BUF: usize = 1024;
/// Per-parent segment merge pread buffer.
const S3_SEG_BUF: usize = 1024;
/// Per-bucket stable partition buffer.
const S3_PART_BUF: usize = 8 * 1024;
/// Charged node/child descriptor bound per node.
const S3_NODE_BYTES: u64 = 64;
/// Charged per-(parent,bucket) sweep-time route statistics (child occurrence
/// count, child segment delta-byte length and last child position: 3 x u64 =
/// 24 B): accumulated during the p-ordered sweep so `partition_parent` needs
/// no count pass and writes children in one scatter pass.
const S3_ROUTE_STATS_BYTES: u64 = 24;
/// Charged merge-heap entry (position + parent index).
const S3_HEAP_BYTES: u64 = 24;
/// Per-worker route-reader streaming buffer charged in `s3_resident_bytes`.
const S3_ROUTERD_BUF: u64 = 64 * 1024;

/// Maximum distribution bucket count for one symbol-digit stage (stage 0 uses
/// the high 8 bits of the symbol, stage 1 the low 8 bits).
#[inline]
fn s3_max_buckets(sigma: u32) -> u64 {
    1 + (((sigma.saturating_sub(1)) >> 8) as u64 + 1)
}

/// Worst-case active parent-run count for one layer (every run has count >
/// `leaf_max`, so at most `n / (leaf_max + 1)` runs are distributed).
#[inline]
fn s3_parent_bound(n: u64, leaf_max: u64) -> u64 {
    (n / leaf_max.saturating_add(1)).max(1)
}

#[inline]
fn varint_len(mut v: u64) -> u64 {
    let mut n = 1u64;
    while v >= 0x80 {
        n += 1;
        v >>= 7;
    }
    n
}

#[inline]
fn push_varint(buf: &mut Vec<u8>, mut v: u64) {
    while v >= 0x80 {
        buf.push((v as u8) | 0x80);
        v >>= 7;
    }
    buf.push(v as u8);
}

/// Scratch segment file handle: the backing file is removed when the last
/// node/reader reference drops, so retired layer extents leave no residue.
struct SegFile {
    path: PathBuf,
}

impl Drop for SegFile {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.path);
    }
}

/// Sequential delta-varint segment reader over a bounded byte range of one
/// packed segment file.  Positions are ascending: the first delta is the
/// absolute position (`prev` starts at 0) and later deltas add to it.  Parent
/// run files (`punch = true`, base 0) release their consumed prefix with
/// `fallocate(PUNCH_HOLE | KEEP_SIZE)` as the sweep advances, so the live
/// parent+route extent stays within `s3_resident_bytes`' charged bound.
struct SegReader {
    file: File,
    base: u64,
    end: u64,
    pos: u64,
    buf: Vec<u8>,
    bpos: usize,
    blen: usize,
    prev: u64,
    left: u64,
    punched: u64,
    punch: bool,
}

impl SegReader {
    fn open(path: &Path, off: u64, len: u64, count: u64, punch: bool) -> Result<Self> {
        let file = File::open(path).with_context(|| format!("open segment {}", path.display()))?;
        let file_len = file.metadata()?.len();
        ensure!(
            off.checked_add(len).map(|e| e <= file_len).unwrap_or(false),
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: segment range {off}+{len} outside {} ({file_len} B)",
            path.display()
        );
        Ok(Self {
            file,
            base: off,
            end: off + len,
            pos: off,
            buf: vec![0u8; S3_SEG_BUF],
            bpos: 0,
            blen: 0,
            prev: 0,
            left: count,
            punched: off,
            punch: punch && off == 0,
        })
    }
    #[inline]
    fn read_byte(&mut self) -> Result<u8> {
        if self.bpos >= self.blen {
            if self.pos >= self.end {
                bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated segment extent");
            }
            let want = (self.end - self.pos).min(S3_SEG_BUF as u64) as usize;
            read_at_full(&self.file, self.pos, &mut self.buf[..want])?;
            self.bpos = 0;
            self.blen = want;
            self.punch_consumed(self.pos);
            self.pos += want as u64;
        }
        let b = self.buf[self.bpos];
        self.bpos += 1;
        Ok(b)
    }
    fn punch_consumed(&mut self, upto: u64) {
        if !self.punch {
            return;
        }
        let aligned = upto & !4095u64;
        if aligned > self.punched {
            let len = aligned - self.punched;
            unsafe {
                libc::fallocate(
                    std::os::unix::io::AsRawFd::as_raw_fd(&self.file),
                    libc::FALLOC_FL_PUNCH_HOLE | libc::FALLOC_FL_KEEP_SIZE,
                    self.punched as libc::off_t,
                    len as libc::off_t,
                );
            }
            self.punched = aligned;
        }
    }
    fn next(&mut self) -> Result<Option<u64>> {
        if self.left == 0 {
            return Ok(None);
        }
        let mut v = 0u64;
        let mut shift = 0u32;
        loop {
            let b = self.read_byte()?;
            v |= u64::from(b & 0x7f) << shift;
            if b & 0x80 == 0 {
                break;
            }
            shift += 7;
            ensure!(
                shift < 64,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: varint overflow in segment"
            );
        }
        let p = self
            .prev
            .checked_add(v)
            .ok_or_else(|| anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: position overflow in segment"))?;
        self.prev = p;
        self.left -= 1;
        Ok(Some(p))
    }
}

/// One per-parent p-ordered route stream during a layer sweep: records are
/// `(bucket: u16 LE, delta-p varint[, sym_prev u32 LE])` where the delta is
/// relative to the parent's previous position (first record's delta is the
/// absolute position) and the trailing `sym_prev` field is present exactly for
/// the buckets whose child kind is succ-resolved (`Eof`/`Emit`), so
/// `partition_parent` can carry `Q[p-1]` into those leaves without a Q read.
struct ParentRoute {
    path: PathBuf,
    file: Option<File>,
    buf: Vec<u8>,
    prev: u64,
}

impl ParentRoute {
    fn new(path: PathBuf) -> Self {
        Self { path, file: None, buf: Vec::with_capacity(S3_ROUTE_BUF), prev: 0 }
    }
    #[inline]
    fn push(&mut self, bucket: u16, p: u64, prev_sym: Option<u32>) -> Result<()> {
        let d = p - self.prev;
        self.prev = p;
        self.buf.extend_from_slice(&bucket.to_le_bytes());
        push_varint(&mut self.buf, d);
        if let Some(v) = prev_sym {
            self.buf.extend_from_slice(&v.to_le_bytes());
        }
        if self.buf.len() >= S3_ROUTE_BUF {
            self.flush()?;
        }
        Ok(())
    }
    fn flush(&mut self) -> Result<()> {
        if self.buf.is_empty() {
            return Ok(());
        }
        if self.file.is_none() {
            self.file = Some(
                OpenOptions::new()
                    .create(true)
                    .truncate(true)
                    .write(true)
                    .open(&self.path)?,
            );
        }
        self.file.as_mut().unwrap().write_all(&self.buf)?;
        self.buf.clear();
        Ok(())
    }
    fn finish(mut self) -> Result<()> {
        self.flush()
    }
}

/// Sequential reader over one parent's route stream.
struct RouteReader {
    f: File,
    pos: u64,
    end: u64,
    buf: Vec<u8>,
    bpos: usize,
    blen: usize,
    prev: u64,
    left: u64,
}

impl RouteReader {
    fn open(path: &Path, count: u64) -> Result<Self> {
        let f = File::open(path).with_context(|| format!("open route {}", path.display()))?;
        let end = f.metadata()?.len();
        Ok(Self {
            f,
            pos: 0,
            end,
            buf: vec![0u8; S3_ROUTERD_BUF as usize],
            bpos: 0,
            blen: 0,
            prev: 0,
            left: count,
        })
    }
    #[inline]
    fn read_byte(&mut self) -> Result<u8> {
        if self.bpos >= self.blen {
            if self.pos >= self.end {
                bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: truncated route stream");
            }
            let want = (self.end - self.pos).min(self.buf.len() as u64) as usize;
            read_at_full(&self.f, self.pos, &mut self.buf[..want])?;
            self.bpos = 0;
            self.blen = want;
            self.pos += want as u64;
        }
        let b = self.buf[self.bpos];
        self.bpos += 1;
        Ok(b)
    }
    /// Read the trailing `sym_prev` field of the record just returned by
    /// `next` (present only for succ-resolved child buckets).
    fn read_prev_u32(&mut self) -> Result<u32> {
        let mut b = [0u8; 4];
        for x in b.iter_mut() {
            *x = self.read_byte()?;
        }
        Ok(u32::from_le_bytes(b))
    }
    fn next(&mut self) -> Result<Option<(u16, u64)>> {
        if self.left == 0 {
            return Ok(None);
        }
        let lo = self.read_byte()?;
        let hi = self.read_byte()?;
        let bucket = u16::from_le_bytes([lo, hi]);
        let mut v = 0u64;
        let mut shift = 0u32;
        loop {
            let b = self.read_byte()?;
            v |= u64::from(b & 0x7f) << shift;
            if b & 0x80 == 0 {
                break;
            }
            shift += 7;
            ensure!(
                shift < 64,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: varint overflow in route stream"
            );
        }
        let p = self
            .prev
            .checked_add(v)
            .ok_or_else(|| anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: route position overflow"))?;
        self.prev = p;
        self.left -= 1;
        Ok(Some((bucket, p)))
    }
}

/// Work-list node in final-rank order: a run still to distribute at some
/// `(kind)` layer or a resolved leaf whose exact-order output is emitted in
/// list order.  `file == None` is the implicit root position range `0..n`.
#[derive(Clone)]
enum Node {
    Run {
        kind: RunKind,
        file: Option<Arc<SegFile>>,
        off: u64,
        len: u64,
        count: u64,
    },
    Leaf {
        kind: RunKind,
        file: Option<Arc<SegFile>>,
        off: u64,
        len: u64,
        count: u64,
    },
}

/// One nonempty child bucket produced by the stable partition of a parent's
/// p-ordered route stream.  Children are returned in bucket order so the
/// ordered node list keeps the exact lexicographic MSD order.
struct ChildDesc {
    kind: RunKind,
    file: Arc<SegFile>,
    off: u64,
    len: u64,
    count: u64,
}

/// Flush one bucket's partition buffer to its packed leaf-file region or its
/// parent's packed run-file region (children are laid out contiguously in
/// bucket order, so each child keeps its ascending-p exact record stream).
fn flush_child_bucket(
    b: usize,
    buf: &mut Vec<u8>,
    is_leaf_b: &[bool],
    leaf_file: Option<&(File, Arc<SegFile>)>,
    leaf_write_pos: &mut [u64],
    run_file: Option<&(File, Arc<SegFile>)>,
    run_write_pos: &mut [u64],
) -> Result<()> {
    if buf.is_empty() {
        return Ok(());
    }
    if is_leaf_b[b] {
        let (f, _) = leaf_file.expect("leaf file exists for leaf bucket");
        let off = leaf_write_pos[b];
        f.write_all_at(buf, off)?;
        leaf_write_pos[b] = off + buf.len() as u64;
    } else {
        let (f, _) = run_file.expect("run file exists for run bucket");
        let off = run_write_pos[b];
        f.write_all_at(buf, off)?;
        run_write_pos[b] = off + buf.len() as u64;
    }
    buf.clear();
    Ok(())
}

#[derive(Clone, Debug, PartialEq, Eq)]
enum RunKind {
    Normal { depth: u64, stage: u8 },
    /// Succ-resolved Eof run: positions share a window of length `depth` (they
    /// exited a `Normal { depth, stage: 0 }` run through its Eof bucket) and
    /// are ordered by successor phrase bytes then position.  `depth` is part of
    /// the kind so one Eof layer holds positions from a single depth and the
    /// carried `sym_prev` extent is bounded by `m` (at most one position per
    /// occurrence has `win_len == depth`).
    Eof { stage: u8, depth: u64 },
    Emit,
}

/// Per-(parent,bucket) sweep-time route statistics accumulated during the
/// p-ordered sweep: child occurrence count, exact child-segment delta-varint
/// byte length and last position seen for the child.  `partition_parent`
/// derives child kinds, leaf/run boundaries, offsets and the carried
/// `sym_prev` extent from these in a single scatter pass (no count pass).
#[derive(Clone)]
struct RouteStats {
    counts: Vec<u64>,
    bytes: Vec<u64>,
    prev_p: Vec<u64>,
}

impl RouteStats {
    fn new(nbuckets: usize) -> Self {
        Self {
            counts: vec![0u64; nbuckets],
            bytes: vec![0u64; nbuckets],
            prev_p: vec![0u64; nbuckets],
        }
    }
}

/// Distribution bucket count for one digit stage of `kind`.
fn layer_nbuckets(kind: &RunKind, sigma: u32) -> Result<usize> {
    match kind {
        RunKind::Normal { stage, .. } => {
            if *stage == 0 {
                Ok(1 + (((sigma.saturating_sub(1)) >> 8) as usize + 1))
            } else {
                Ok(1 + 256)
            }
        }
        RunKind::Eof { .. } => Ok(256),
        RunKind::Emit => {
            bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: Emit run is never distributed")
        }
    }
}

/// Route-record buckets that carry a trailing `sym_prev` u32 field: every
/// child of an `Eof` run is succ-resolved (`Eof`/`Emit`), and the Eof bucket
/// (0) of a `Normal { stage: 0 }` run is the `Eof` child.  Succ-resolved
/// leaves never gather Q windows, so `Q[p-1]` is captured once from the
/// ascending sweep cursor and carried to the leaf.
#[inline]
fn route_has_prev(kind: &RunKind, bucket: usize) -> bool {
    match kind {
        RunKind::Eof { .. } => true,
        RunKind::Normal { stage: 0, .. } => bucket == 0,
        _ => false,
    }
}

/// Child kinds whose leaf records carry a trailing `sym_prev` u32.
#[inline]
fn child_carries_prev(ck: &RunKind) -> bool {
    matches!(ck, RunKind::Eof { .. } | RunKind::Emit)
}

/// Streaming S3 context: resident occurrence prefix + materialized `succ`,
/// bounded Q source, and scratch directories for packed child segments
/// (`workdir`) and per-parent route streams (`route_dir`).  There is no
/// `wcap` extent: `win_len` resolves through the resident `occ_start` cursor.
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
    route_dir: PathBuf,
    leaf_max: u64,
    next_run_id: std::sync::atomic::AtomicU64,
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
/// window per position.  Sorting permutes only 32-bit slot indices, so the
/// pre-gathered windows are never copied by MSD partitions or comparator
/// sorts and stay aligned with their position/occurrence/sym_prev slots.
struct LeafView<'a> {
    pos: &'a [u64],
    occ: &'a [u64],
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
        let sp = ctx.succ(self.occ[si]);
        let sq = ctx.succ(self.occ[sj]);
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

fn sort_by_succ_p(slots: &mut [u32], ctx: &S3Ctx, view: &LeafView<'_>) -> Result<()> {
    slots.sort_unstable_by_key(|&s| {
        let i = s as usize;
        (ctx.succ(view.occ[i]), view.pos[i])
    });
    for i in 1..slots.len() {
        let ia = slots[i - 1] as usize;
        let ib = slots[i] as usize;
        let a = (ctx.succ(view.occ[ia]), view.pos[ia]);
        let b = (ctx.succ(view.occ[ib]), view.pos[ib]);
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

/// Stable MSD refinement with exact depth-local verification.  All positions
/// in a Normal{depth,..} run share the prefix of length `depth`, so the
/// comparator starting at `depth` is the exact full comparator for the slice.
/// Every adjacent pair in the leaf is verified at its tightest shared depth:
/// partition boundaries after each child is ordered, comparator base cases
/// and identical-window successor groups directly.
fn sort_slice(
    slots: &mut [u32],
    lo: usize,
    hi: usize,
    depth: u64,
    ctx: &S3Ctx,
    view: &LeafView<'_>,
    ws: &mut SortWs,
) -> Result<()> {
    let len = hi - lo;
    if len <= 1 {
        return Ok(());
    }
    if len <= SORT_LEAF || depth >= PREFIX_CUTOFF {
        comparator_sort(&mut slots[lo..hi], ctx, view, depth)?;
        return verify_cmp_from(&slots[lo..hi], ctx, view, depth);
    }
    ws.touched.clear();
    ws.tmp_key.resize(len, 0);
    for i in 0..len {
        let s = slots[lo + i];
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
            return sort_by_succ_p(&mut slots[lo..hi], ctx, view);
        }
        return sort_slice(slots, lo, hi, depth + 1, ctx, view, ws);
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
        ws.tmp_slots[at] = slots[lo + i];
        ws.counts[k] += 1;
    }
    slots[lo..hi].copy_from_slice(&ws.tmp_slots);
    for &k in &ws.touched {
        ws.counts[k as usize] = 0;
    }
    let groups = std::mem::take(&mut ws.groups);
    let use_parallel = len >= S3_PAR_SORT_MIN
        && groups.len() > 1
        && rayon::current_num_threads() > 1;
    let mut result = Ok(());
    if use_parallel {
        // Refine disjoint key groups concurrently on the bounded worker pool;
        // each group is still verified and boundary-checked exactly.  Release
        // the parent partition scratch before spawning inner workspaces.
        ws.tmp_slots = Vec::new();
        ws.tmp_key = Vec::new();
        let sigma = ctx.sigma as usize;
        {
            let mut slices: Vec<&mut [u32]> = Vec::with_capacity(groups.len());
            let mut rest: &mut [u32] = &mut slots[lo..hi];
            for &(_k, _gs, gc) in &groups {
                let (a, b) = rest.split_at_mut(gc);
                slices.push(a);
                rest = b;
            }
            result = slices
                .into_par_iter()
                .zip(groups.par_iter())
                .map_init(
                    || SortWs::new(sigma),
                    |lws, (ss, &(k, _gs, gc))| -> Result<()> {
                        if gc <= 1 {
                            return Ok(());
                        }
                        if k == 0 {
                            sort_by_succ_p(ss, ctx, view)
                        } else {
                            sort_slice(ss, 0, gc, depth + 1, ctx, view, lws)
                        }
                    },
                )
                .collect::<Result<Vec<()>>>()
                .map(|_| ());
        }
    } else {
        for &(k, gs, gc) in &groups {
            if gc <= 1 {
                continue;
            }
            let a = lo + gs;
            let b = a + gc;
            let r = if k == 0 {
                sort_by_succ_p(&mut slots[a..b], ctx, view)
            } else {
                sort_slice(slots, a, b, depth + 1, ctx, view, ws)
            };
            if let Err(e) = r {
                result = Err(e);
                break;
            }
        }
    }
    ws.groups = groups;
    if result.is_err() {
        return result;
    }
    // Every group is ordered: verify the adjacent group boundaries at their
    // shared prefix depth.
    let mut prev: Option<u32> = None;
    for &(_k, gs, gc) in &ws.groups {
        let a = lo + gs;
        let b = a + gc;
        if let Some(ps) = prev {
            if view.cmp_slots(ps, slots[a], depth, ctx)? != std::cmp::Ordering::Less {
                return Err(anyhow!(
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: expansion order not strict within leaf"
                ));
            }
        }
        prev = Some(slots[b - 1]);
    }
    Ok(())
}

fn sort_leaf(
    kind: &RunKind,
    slots: &mut [u32],
    ctx: &S3Ctx,
    view: &LeafView<'_>,
    ws: &mut SortWs,
) -> Result<()> {
    match kind {
        RunKind::Eof { .. } | RunKind::Emit => {
            if slots.len() <= 1 {
                return Ok(());
            }
            sort_by_succ_p(slots, ctx, view)
        }
        RunKind::Normal { depth, .. } => {
            sort_slice(slots, 0, slots.len(), *depth, ctx, view, ws)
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
        RunKind::Normal { depth, stage } => {
            if *stage == 0 {
                if bucket == 0 {
                    Ok(RunKind::Eof { stage: 0, depth: *depth })
                } else {
                    Ok(RunKind::Normal { depth: *depth, stage: 1 })
                }
            } else {
                Ok(RunKind::Normal { depth: depth + 1, stage: 0 })
            }
        }
        RunKind::Eof { stage, depth } => {
            ensure!(
                *stage < succ_bytes,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: Eof distribution stage overflow"
            );
            if *stage + 1 == succ_bytes {
                Ok(RunKind::Emit)
            } else {
                Ok(RunKind::Eof { stage: stage + 1, depth: *depth })
            }
        }
        RunKind::Emit => bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: Emit run is never distributed"),
    }
}

/// Discover one layer's routes: heap-merge the p-sorted parent run segments in
/// globally ascending `p` order (or walk the implicit root range directly) and
/// write each position's child bucket to its parent's p-ordered route stream.
/// A single monotone occurrence cursor (`occ_start`) and one sequential Q
/// cursor serve the whole layer, so `Q[p+depth]` and `win_len` never do per-run
/// random page gathers; Eof stages read only the materialized `succ` array for
/// the bucket and capture `sym_prev` from the same sequential Q cursor for
/// their succ-resolved children.  Per-(parent,bucket) counts and child-segment
/// byte lengths are accumulated during the sweep so `partition_parent` needs
/// no count pass.
fn write_layer_routes(
    kind: &RunKind,
    parents: &[Node],
    routes: &mut [ParentRoute],
    stats: &mut [RouteStats],
    ctx: &S3Ctx,
    succ_bytes: u8,
) -> Result<()> {
    let nbuckets = layer_nbuckets(kind, ctx.sigma)?;
    ensure!(
        routes.len() == parents.len() && stats.len() == parents.len(),
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: layer route/statistic arity mismatch"
    );
    struct Stream {
        rd: Option<SegReader>,
        implicit: Option<u64>,
        count: u64,
        emitted: u64,
    }
    let mut streams: Vec<Stream> = Vec::with_capacity(parents.len());
    for node in parents {
        let (file, off, len, count) = match node {
            Node::Run { file, off, len, count, .. } => (file, *off, *len, *count),
            _ => bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: layer contains a non-run node"),
        };
        match file {
            None => streams.push(Stream { rd: None, implicit: Some(0), count, emitted: 0 }),
            Some(sf) => streams.push(Stream {
                rd: Some(SegReader::open(&sf.path, off, len, count, true)?),
                implicit: None,
                count,
                emitted: 0,
            }),
        }
    }
    use std::cmp::Reverse;
    use std::collections::BinaryHeap;
    let mut heap: BinaryHeap<Reverse<(u64, usize)>> = BinaryHeap::new();
    // A single implicit parent (the root range `0..n`) walks `p` directly with
    // no merge heap; every other layer heap-merges the p-sorted parent runs.
    let mut single: Option<u64> =
        if streams.len() == 1 && streams[0].rd.is_none() && streams[0].implicit.is_some() {
            Some(0)
        } else {
            None
        };
    if single.is_none() {
        for (i, s) in streams.iter_mut().enumerate() {
            if let Some(rd) = s.rd.as_mut() {
                if let Some(p) = rd.next()? {
                    heap.push(Reverse((p, i)));
                }
            } else if let Some(p) = s.implicit {
                if p < ctx.n {
                    heap.push(Reverse((p, i)));
                }
            }
        }
    }
    let mut occ_cur = ctx.occ.cursor();
    let mut qcur = QCursor::new(&ctx.q);
    let mut last_p: Option<u64> = None;
    loop {
        let cur_single = single;
        let (p, i) = match cur_single {
            Some(p) => {
                if p >= ctx.n {
                    break;
                }
                single = Some(p + 1);
                (p, 0usize)
            }
            None => match heap.pop() {
                Some(Reverse((p, i))) => (p, i),
                None => break,
            },
        };
        ensure!(
            p < ctx.n,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: expansion is not a permutation"
        );
        if let Some(lp) = last_p {
            ensure!(
                p > lp,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: parent runs are not disjoint ascending positions"
            );
        }
        last_p = Some(p);
        let occ = ctx.occ.advance(&mut occ_cur, p);
        let bucket: usize = match kind {
            RunKind::Normal { depth, stage } => {
                let wl = ctx.occ.win_len(p, occ);
                if wl <= *depth {
                    0
                } else {
                    let s = qcur.get(p + *depth)?;
                    ensure!(
                        s < ctx.sigma,
                        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: symbol outside alphabet in expansion"
                    );
                    if *stage == 0 {
                        1 + (s >> 8) as usize
                    } else {
                        1 + (s & 0xff) as usize
                    }
                }
            }
            RunKind::Eof { stage, .. } => {
                let succ = ctx.succ(occ);
                let shift = 8 * (u32::from(succ_bytes) - 1 - u32::from(*stage));
                ((succ >> shift) & 0xff) as usize
            }
            RunKind::Emit => {
                bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: Emit run is never distributed")
            }
        };
        ensure!(
            bucket < nbuckets && bucket <= u16::MAX as usize,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: distribution bucket overflow"
        );
        let prev_sym = if route_has_prev(kind, bucket) {
            Some(qcur.prev_of(p, ctx.n)?)
        } else {
            None
        };
        routes[i].push(bucket as u16, p, prev_sym)?;
        {
            let st = &mut stats[i];
            let d = p - st.prev_p[bucket];
            st.prev_p[bucket] = p;
            st.counts[bucket] += 1;
            st.bytes[bucket] += varint_len(d);
        }
        streams[i].emitted += 1;
        if single.is_none() {
            let s = &mut streams[i];
            if let Some(rd) = s.rd.as_mut() {
                if let Some(np) = rd.next()? {
                    heap.push(Reverse((np, i)));
                }
            } else if let Some(imp) = s.implicit.as_mut() {
                *imp += 1;
                if *imp < ctx.n {
                    heap.push(Reverse((*imp, i)));
                }
            }
        }
    }
    for s in &streams {
        ensure!(
            s.emitted == s.count,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: run length mismatch"
        );
        if let Some(rd) = &s.rd {
            ensure!(
                rd.left == 0,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: run length mismatch"
            );
        }
    }
    for (st, node) in stats.iter().zip(parents.iter()) {
        let count = match node {
            Node::Run { count, .. } => *count,
            _ => bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: layer contains a non-run node"),
        };
        let routed: u64 = st.counts.iter().sum();
        ensure!(
            routed == count,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route record count {routed} != parent count {count}"
        );
    }
    Ok(())
}

/// Partition one parent's p-ordered route stream by child bucket into bounded
/// packed child segments using the sweep-time counts and byte lengths (one
/// stable scatter pass, no count pass): leaf children are packed into one
/// shared leaf file per parent and run children into one shared run file per
/// parent, both laid out contiguously in bucket order.  Succ-resolved leaf
/// records (`Eof`/`Emit`) carry the sweep-captured `sym_prev` u32 so their
/// resolution never touches Q; run children drop it (a later Eof sweep
/// recaptures `sym_prev` sequentially for its own layer).
fn partition_parent(
    parent_kind: &RunKind,
    route: &Path,
    count: u64,
    succ_bytes: u8,
    ctx: &S3Ctx,
    stats: &RouteStats,
) -> Result<Vec<ChildDesc>> {
    let nbuckets = layer_nbuckets(parent_kind, ctx.sigma)?;
    ensure!(
        stats.counts.len() == nbuckets && stats.bytes.len() == nbuckets,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route statistics bucket arity mismatch"
    );
    let counts = &stats.counts;
    let mut kinds: Vec<Option<RunKind>> = vec![None; nbuckets];
    let mut is_leaf_b = vec![false; nbuckets];
    let mut child_bytes = vec![0u64; nbuckets];
    let mut leaf_file: Option<(File, Arc<SegFile>)> = None;
    let mut run_file: Option<(File, Arc<SegFile>)> = None;
    let mut leaf_offsets = vec![0u64; nbuckets];
    let mut leaf_write_pos = vec![0u64; nbuckets];
    let mut run_offsets = vec![0u64; nbuckets];
    let mut run_write_pos = vec![0u64; nbuckets];
    let mut leaf_len = 0u64;
    let mut run_len = 0u64;
    for b in 0..nbuckets {
        if counts[b] == 0 {
            continue;
        }
        let ck = child_kind_of(parent_kind, b, succ_bytes)?;
        let is_leaf = ck == RunKind::Emit || counts[b] <= 1 || counts[b] <= ctx.leaf_max;
        let prev_bytes = if is_leaf && child_carries_prev(&ck) {
            4u64.checked_mul(counts[b]).ok_or_else(|| {
                anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: sym_prev carry length overflow")
            })?
        } else {
            0
        };
        child_bytes[b] = stats.bytes[b].checked_add(prev_bytes).ok_or_else(|| {
            anyhow!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: child segment length overflow")
        })?;
        if is_leaf {
            if leaf_file.is_none() {
                let path = ctx.next_seg_path("lf");
                let f = OpenOptions::new()
                    .create(true)
                    .truncate(true)
                    .read(true)
                    .write(true)
                    .open(&path)?;
                leaf_file = Some((f, Arc::new(SegFile { path })));
            }
            leaf_offsets[b] = leaf_len;
            leaf_write_pos[b] = leaf_len;
            leaf_len += child_bytes[b];
        } else {
            if run_file.is_none() {
                let path = ctx.next_seg_path("rn");
                let f = OpenOptions::new()
                    .create(true)
                    .truncate(true)
                    .read(true)
                    .write(true)
                    .open(&path)?;
                run_file = Some((f, Arc::new(SegFile { path })));
            }
            run_offsets[b] = run_len;
            run_write_pos[b] = run_len;
            run_len += child_bytes[b];
        }
        is_leaf_b[b] = is_leaf;
        kinds[b] = Some(ck);
    }
    {
        let mut rr = RouteReader::open(route, count)?;
        let mut prev = vec![0u64; nbuckets];
        let mut bufs: Vec<Vec<u8>> = vec![Vec::new(); nbuckets];
        let mut seen = 0u64;
        while let Some((b, p)) = rr.next()? {
            let b = b as usize;
            ensure!(
                b < nbuckets,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: distribution bucket overflow"
            );
            ensure!(
                p < ctx.n,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: expansion is not a permutation"
            );
            ensure!(
                p >= prev[b],
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: child run positions are not ascending"
            );
            let d = p - prev[b];
            prev[b] = p;
            let prev_sym = if route_has_prev(parent_kind, b) {
                Some(rr.read_prev_u32()?)
            } else {
                None
            };
            if bufs[b].capacity() == 0 {
                bufs[b] = Vec::with_capacity(S3_PART_BUF);
            }
            push_varint(&mut bufs[b], d);
            if is_leaf_b[b] && child_carries_prev(kinds[b].as_ref().unwrap()) {
                let v = prev_sym.expect("carried sym_prev present in route record");
                ensure!(
                    (v as usize) < ctx.sigma as usize,
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: carried sym_prev outside alphabet"
                );
                bufs[b].extend_from_slice(&v.to_le_bytes());
            }
            seen += 1;
            if bufs[b].len() >= S3_PART_BUF {
                flush_child_bucket(
                    b,
                    &mut bufs[b],
                    &is_leaf_b,
                    leaf_file.as_ref(),
                    &mut leaf_write_pos,
                    run_file.as_ref(),
                    &mut run_write_pos,
                )?;
            }
        }
        ensure!(
            seen == count,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: route record count {seen} != parent count {count}"
        );
        for b in 0..nbuckets {
            if counts[b] > 0 {
                flush_child_bucket(
                    b,
                    &mut bufs[b],
                    &is_leaf_b,
                    leaf_file.as_ref(),
                    &mut leaf_write_pos,
                    run_file.as_ref(),
                    &mut run_write_pos,
                )?;
            }
        }
    }
    let mut descs = Vec::new();
    for b in 0..nbuckets {
        if counts[b] == 0 {
            continue;
        }
        let ck = kinds[b].clone().unwrap();
        if is_leaf_b[b] {
            ensure!(
                leaf_write_pos[b] == leaf_offsets[b] + child_bytes[b],
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: child leaf segment extent mismatch"
            );
            let (_f, arc) = leaf_file.as_ref().unwrap();
            descs.push(ChildDesc {
                kind: ck,
                file: arc.clone(),
                off: leaf_offsets[b],
                len: child_bytes[b],
                count: counts[b],
            });
        } else {
            ensure!(
                run_write_pos[b] == run_offsets[b] + child_bytes[b],
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: child run segment extent mismatch"
            );
            let (_f, arc) = run_file.as_ref().unwrap();
            descs.push(ChildDesc {
                kind: ck,
                file: arc.clone(),
                off: run_offsets[b],
                len: child_bytes[b],
                count: counts[b],
            });
        }
    }
    if leaf_file.is_some() {
        ensure!(
            leaf_len > 0,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty leaf segment file"
        );
    }
    if run_file.is_some() {
        ensure!(
            run_len > 0,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty run segment file"
        );
    }
    drop(leaf_file);
    drop(run_file);
    let _ = fs::remove_file(route);
    Ok(descs)
}

/// Process one layer: route the parent runs in a global ascending-`p` sweep
/// (accumulating per-(parent,bucket) counts/bytes), stably scatter every
/// parent route stream into packed child segments in parallel, and return each
/// parent's children in bucket order.
fn process_layer(
    kind: &RunKind,
    parents: Vec<Node>,
    ctx: &S3Ctx,
    pool: &rayon::ThreadPool,
) -> Result<Vec<Vec<Node>>> {
    let succ_bytes = s3_succ_bytes(ctx.m);
    let p_count = parents.len();
    ensure!(
        p_count > 0,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: empty distribution layer"
    );
    let nbuckets = layer_nbuckets(kind, ctx.sigma)?;
    let mut counts: Vec<u64> = Vec::with_capacity(p_count);
    let mut routes: Vec<ParentRoute> = Vec::with_capacity(p_count);
    let mut route_paths: Vec<PathBuf> = Vec::with_capacity(p_count);
    let mut stats: Vec<RouteStats> = Vec::with_capacity(p_count);
    for (i, node) in parents.iter().enumerate() {
        match node {
            Node::Run { count, .. } => counts.push(*count),
            _ => bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: layer contains a non-run node"),
        }
        let path = ctx.route_dir.join(format!("r{i}.rt"));
        routes.push(ParentRoute::new(path.clone()));
        route_paths.push(path);
        stats.push(RouteStats::new(nbuckets));
    }
    write_layer_routes(kind, &parents, &mut routes, &mut stats, ctx, succ_bytes)?;
    for r in routes {
        r.finish()?;
    }
    drop(parents);
    let descs: Vec<Vec<ChildDesc>> = pool.install(|| {
        route_paths
            .par_iter()
            .enumerate()
            .map(|(i, path)| partition_parent(kind, path, counts[i], succ_bytes, ctx, &stats[i]))
            .collect::<Result<Vec<_>>>()
    })?;
    drop(stats);
    let mut out = Vec::with_capacity(descs.len());
    for pd in descs {
        let mut children = Vec::with_capacity(pd.len());
        for d in pd {
            let is_leaf = d.kind == RunKind::Emit || d.count <= 1 || d.count <= ctx.leaf_max;
            if is_leaf {
                children.push(Node::Leaf {
                    kind: d.kind,
                    file: Some(d.file),
                    off: d.off,
                    len: d.len,
                    count: d.count,
                });
            } else {
                children.push(Node::Run {
                    kind: d.kind,
                    file: Some(d.file),
                    off: d.off,
                    len: d.len,
                    count: d.count,
                });
            }
        }
        out.push(children);
    }
    Ok(out)
}

struct LeafOut {
    positions: Vec<u64>,
    syms: Vec<u32>,
    first: (u64, u64),
    last: (u64, u64),
}

#[inline]
fn capture_sym_prev(ctx: &S3Ctx, p: u64) -> Result<u32> {
    let prev = if p == 0 { ctx.n - 1 } else { p - 1 };
    ctx.q.get(prev)
}

/// Read a leaf node's ascending-`p` records.  Succ-resolved leaves
/// (`Eof`/`Emit`) carry a trailing `sym_prev` u32 per record captured by the
/// p-ordered sweep, so no Q access is needed; `Normal` leaves carry positions
/// only and gather their windows (including `sym_prev`) from the bounded Q
/// source.
fn read_leaf_entries(node: &Node, _ctx: &S3Ctx) -> Result<(Vec<u64>, Vec<u32>)> {
    let (kind, file, off, len, count) = match node {
        Node::Leaf { kind, file, off, len, count } => (kind.clone(), file, *off, *len, *count),
        _ => bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: expected a leaf node"),
    };
    let carries_prev = child_carries_prev(&kind);
    let mut out = Vec::with_capacity(count as usize);
    let mut prevs = if carries_prev { Vec::with_capacity(count as usize) } else { Vec::new() };
    match file {
        None => {
            ensure!(
                !carries_prev,
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: implicit root leaf cannot carry sym_prev"
            );
            for p in 0..count {
                out.push(p);
            }
        }
        Some(sf) => {
            let mut rd = SegReader::open(&sf.path, off, len, count, false)?;
            while let Some(p) = rd.next()? {
                if carries_prev {
                    let mut b = [0u8; 4];
                    for x in b.iter_mut() {
                        *x = rd.read_byte()?;
                    }
                    prevs.push(u32::from_le_bytes(b));
                }
                out.push(p);
            }
        }
    }
    ensure!(
        out.len() as u64 == count,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: leaf run count mismatch"
    );
    Ok((out, prevs))
}

/// Resolve one leaf exactly: read its ascending-`p` positions, join occurrence
/// ids with the monotone resident cursor, capture `sym_prev`/windows, and sort
/// with the exact `sort_slice`/`LeafView` comparator (`SORT_LEAF=32`,
/// `PREFIX_CUTOFF=64`; equal-window groups use `(succ, p)`).
fn process_leaf(node: &Node, ctx: &S3Ctx) -> Result<LeafOut> {
    let (kind, count) = match node {
        Node::Leaf { kind, count, .. } => (kind.clone(), *count),
        _ => bail!("TOKEN_SPACE_EXPANSION_ORDER_INVALID: expected a leaf node"),
    };
    let (positions, prevs) = read_leaf_entries(node, ctx)?;
    for &p in &positions {
        ensure!(
            p < ctx.n,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: expansion is not a permutation"
        );
    }
    let mut oc = ctx.occ.cursor();
    let mut occs = Vec::with_capacity(positions.len());
    for &p in &positions {
        occs.push(ctx.occ.advance(&mut oc, p));
    }
    let carried = child_carries_prev(&kind);
    if kind == RunKind::Emit || count <= 1 {
        let syms: Vec<u32> = if carried {
            ensure!(
                prevs.len() == positions.len(),
                "TOKEN_SPACE_EXPANSION_ORDER_INVALID: carried sym_prev count mismatch"
            );
            prevs
        } else {
            let mut syms: Vec<u32> = Vec::with_capacity(positions.len());
            for &p in &positions {
                syms.push(capture_sym_prev(ctx, p)?);
            }
            syms
        };
        if kind == RunKind::Emit {
            verify_succ_p(&positions, &occs, ctx)?;
        }
        let first = (positions[0], occs[0]);
        let last = (*positions.last().unwrap(), *occs.last().unwrap());
        return Ok(LeafOut { positions, syms, first, last });
    }
    let len = positions.len();
    ensure!(
        len <= u32::MAX as usize,
        "TOKEN_SPACE_EXPANSION_CREDIT_REFUSED: leaf run count {len} exceeds 32-bit slot index"
    );
    let mut sym_prev = vec![0u32; len];
    let eof_leaf = matches!(kind, RunKind::Eof { .. });
    let mut wlen: Vec<u64> = Vec::new();
    let mut windows: Vec<u32> = Vec::new();
    if eof_leaf {
        ensure!(
            carried && prevs.len() == len,
            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: Eof leaf sym_prev carry count mismatch"
        );
        sym_prev = prevs;
    } else {
        wlen = vec![0u64; len];
        windows = vec![0u32; len * S3_WINDOW_SYMS];
        let mut gather = [0u32; S3_WINDOW_SYMS + 1];
        for i in 0..len {
            let p = positions[i];
            let o = occs[i];
            let wl = ctx.occ.win_len(p, o);
            wlen[i] = wl;
            let take = wl.min(S3_WINDOW_SYMS as u64) as usize;
            let base = i * S3_WINDOW_SYMS;
            if p == 0 {
                sym_prev[i] = ctx.q.get(ctx.n - 1)?;
                if take > 0 {
                    ctx.q.fill(0, &mut windows[base..base + take])?;
                }
            } else {
                ctx.q.fill(p - 1, &mut gather[..take + 1])?;
                sym_prev[i] = gather[0];
                windows[base..base + take].copy_from_slice(&gather[1..take + 1]);
            }
        }
    }
    let view = LeafView { pos: &positions, occ: &occs, wlen: &wlen, win: &windows };
    let mut slots: Vec<u32> = (0..len as u32).collect();
    let mut ws = SortWs::new(ctx.sigma as usize);
    sort_leaf(&kind, &mut slots, ctx, &view, &mut ws)?;
    let mut out_pos: Vec<u64> = Vec::with_capacity(len);
    let mut out_occ: Vec<u64> = Vec::with_capacity(len);
    let mut out_sym: Vec<u32> = Vec::with_capacity(len);
    for &s in &slots {
        let i = s as usize;
        out_pos.push(positions[i]);
        out_occ.push(occs[i]);
        out_sym.push(sym_prev[i]);
    }
    let first = (out_pos[0], out_occ[0]);
    let last = (*out_pos.last().unwrap(), *out_occ.last().unwrap());
    Ok(LeafOut { positions: out_pos, syms: out_sym, first, last })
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
    // Charged fixed S3 resident credit before any corpus-proportional
    // allocation (including the materialized `succ` array, transient
    // inverse-validate bitset, leaf windows and shared bounded caches).
    let w = workers.max(1) as u64;
    let resident = s3_resident_bytes(n, m, sigma, leaf_max, w);
    ensure!(
        resident <= profile.s3_rss_credit,
        "TOKEN_SPACE_EXPANSION_CREDIT_REFUSED: streaming S3 resident charge {resident} B > {} B stage credit (n={n} m={m} k={k} workers={w} cap_profile={})",
        profile.s3_rss_credit,
        profile.name
    );
    let ledger = crate::bounded::charge_stage_ledger(n, tape.doc_count, m, k, u64::from(sigma));
    ensure!(
        ledger.peak <= profile.scratch_ledger_cap_bytes,
        "TOKEN_SPACE_EXPANSION_SCRATCH_REFUSED: stage {} ledger {} B > {} B cap (n={n} m={m} k={k} cap_profile={})",
        ledger.peak_stage(),
        ledger.peak,
        profile.scratch_ledger_cap_bytes,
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
    // Q symbol source over the bounded pread cache (no whole-file mmap and no
    // sequential whole-file warmup that would fill a capped page cache).
    let q = QSource::open(tape)?;
    ensure!(
        q.n() == n,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: Q length mismatch"
    );
    ensure!(
        q.get(n - 1)? == alphabet.term_id,
        "TOKEN_INDEX_TERM_POLICY_INVALID: Q must end with one global TERM"
    );
    // Output writers: packed BWT + XGSA2 SA samples member.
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
        h[0..8].copy_from_slice(b"XGSA2\0\0\0");
        h[8..12].copy_from_slice(&2u32.to_le_bytes());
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
    let perm_bits: Vec<std::sync::atomic::AtomicU64> = (0..n.div_ceil(64))
        .map(|_| std::sync::atomic::AtomicU64::new(0))
        .collect();
    let pdf_dir = s3dir.join("runs");
    fs::create_dir_all(&pdf_dir)?;
    let route_dir = s3dir.join("route");
    fs::create_dir_all(&route_dir)?;
    let ctx = S3Ctx {
        n,
        m,
        sigma,
        workers: workers.max(1),
        terminal_occ,
        q,
        occ,
        succ,
        workdir: pdf_dir,
        route_dir,
        leaf_max,
        next_run_id: std::sync::atomic::AtomicU64::new(1),
    };
    let pool = rayon::ThreadPoolBuilder::new()
        .num_threads(workers.max(1))
        .build()
        .map_err(|e| anyhow!("TOKEN_SPACE_EXPANSION_STAGE_FAILED: S3 worker pool: {e}"))?;
    let mut nodes: VecDeque<Node> = VecDeque::new();
    let root_kind = RunKind::Normal { depth: 0, stage: 0 };
    if n <= leaf_max {
        nodes.push_back(Node::Leaf { kind: root_kind, file: None, off: 0, len: n, count: n });
    } else {
        nodes.push_back(Node::Run { kind: root_kind, file: None, off: 0, len: n, count: n });
    }
    let mut global_rank = 0u64;
    let mut prev_last: Option<(u64, u64)> = None;
    let mut emitted_dup_check = 0u64;
    let batch_cap = workers.max(1);
    loop {
        // Emit the maximal leading leaf prefix of the ordered node list in
        // parallel batches, preserving exact rank order.
        loop {
            let mut batch: Vec<Node> = Vec::new();
            while batch.len() < batch_cap {
                match nodes.front() {
                    Some(Node::Leaf { .. }) => {
                        if let Some(nd) = nodes.pop_front() {
                            batch.push(nd);
                        }
                    }
                    _ => break,
                }
            }
            if batch.is_empty() {
                break;
            }
            let outs: Vec<LeafOut> = pool.install(|| {
                batch
                    .par_iter()
                    .map(|nd| process_leaf(nd, &ctx))
                    .collect::<Result<Vec<_>>>()
            })?;
            drop(batch);
            for leaf in outs {
                if let Some((lp, lo)) = prev_last {
                    ensure!(
                        ctx.cmp_total(lp, lo, leaf.first.0, leaf.first.1)?
                            == std::cmp::Ordering::Less,
                        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: expansion order not strict across leaf boundary at rank {global_rank}"
                    );
                }
                prev_last = Some(leaf.last);
                let len = leaf.positions.len();
                ensure!(
                    leaf.syms.len() == len,
                    "TOKEN_SPACE_EXPANSION_ORDER_INVALID: captured BWT symbol count {}/{} mismatch",
                    leaf.syms.len(),
                    len
                );
                // Streamed permutation bitmap: atomic bit set on disjoint
                // words for large leaves, sequential for tiny leaves; either
                // way a duplicate position refuses by name before any
                // BWT/sample byte is emitted.
                if len >= 8192 {
                    let dup = leaf.positions.par_iter().any(|&p| {
                        let word = &perm_bits[(p / 64) as usize];
                        let bit = 1u64 << (p % 64);
                        word.fetch_or(bit, std::sync::atomic::Ordering::Relaxed) & bit != 0
                    });
                    ensure!(
                        !dup,
                        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: expansion is not a permutation"
                    );
                } else {
                    for &p in &leaf.positions {
                        let word = &perm_bits[(p / 64) as usize];
                        let bit = 1u64 << (p % 64);
                        ensure!(
                            word.fetch_or(bit, std::sync::atomic::Ordering::Relaxed) & bit == 0,
                            "TOKEN_SPACE_EXPANSION_ORDER_INVALID: expansion is not a permutation"
                        );
                    }
                }
                for &sym in &leaf.syms {
                    ensure!(
                        (sym as usize) < sigma as usize,
                        "TOKEN_INDEX_C_TABLE_MISMATCH: BWT symbol outside alphabet"
                    );
                }
                bwt_writer.push_all(&leaf.syms)?;
                bwt_hash_buf.reserve(len * 4);
                for &sym in &leaf.syms {
                    bwt_hash_buf.extend_from_slice(&sym.to_le_bytes());
                }
                if bwt_hash_buf.len() >= (1 << 20) {
                    bwt_hasher.update(&bwt_hash_buf);
                    bwt_hash_buf.clear();
                }
                for &sym in &leaf.syms {
                    counts[sym as usize] += 1;
                }
                // SA samples: `(p + 1) mod n` for every rank multiple of
                // SA_STRIDE; step directly to those ranks.
                let mut idx = ((SA_STRIDE - (global_rank % SA_STRIDE)) % SA_STRIDE) as usize;
                while idx < len {
                    let p = leaf.positions[idx];
                    let sa_r = (p + 1) % n;
                    ensure!(
                        sa_r < n,
                        "TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE: SA_R out of range"
                    );
                    samples_writer.write(&sa_r.to_le_bytes())?;
                    idx += SA_STRIDE as usize;
                }
                emitted_dup_check += len as u64;
                global_rank += len as u64;
            }
        }
        // Pick the layer of the first pending run in final-rank order.
        let next_kind = nodes.iter().find_map(|nd| match nd {
            Node::Run { kind, .. } => Some(kind.clone()),
            _ => None,
        });
        let Some(kind) = next_kind else {
            break;
        };
        // Extract all runs of this layer in node order and substitute their
        // bucket-ordered children at the same list positions.
        let old: Vec<Node> = nodes.drain(..).collect();
        let mut template: Vec<Option<Node>> = Vec::with_capacity(old.len());
        let mut parents: Vec<Node> = Vec::new();
        for nd in old {
            if matches!(&nd, Node::Run { kind: k, .. } if *k == kind) {
                parents.push(nd);
                template.push(None);
            } else {
                template.push(Some(nd));
            }
        }
        let children = process_layer(&kind, parents, &ctx, &pool)?;
        let mut child_iter = children.into_iter();
        let mut rebuilt: VecDeque<Node> = VecDeque::with_capacity(template.len() + 16);
        for t in template {
            match t {
                Some(nd) => rebuilt.push_back(nd),
                None => {
                    let cs = child_iter.next().expect("one child vector per parent");
                    for c in cs {
                        rebuilt.push_back(c);
                    }
                }
            }
        }
        nodes = rebuilt;
    }
    ensure!(
        global_rank == n && emitted_dup_check == n,
        "TOKEN_SPACE_EXPANSION_ORDER_INVALID: emitted rank count {} != {n}",
        global_rank
    );
    if !bwt_hash_buf.is_empty() {
        bwt_hasher.update(&bwt_hash_buf);
    }
    let mut samples_writer = samples_writer;
    samples_writer.flush()?;
    let bwt = bwt_writer.finish()?;
    let bwt_sha256: [u8; 32] = bwt_hasher.finalize().into();
    ensure!(
        counts[alphabet.term_id as usize] == 1,
        "TOKEN_INDEX_TERM_POLICY_INVALID: BWT must carry exactly one global TERM"
    );
    ensure!(
        counts[alphabet.sep_id as usize] == tape.doc_count,
        "TOKEN_INDEX_SEP_POLICY_INVALID: BWT SEP frequency must equal doc_count"
    );
    let expansion_wall_ms = t0.elapsed().as_secs_f64() * 1e3;
    let radix_symbol_buckets = counts.iter().filter(|&&c| c > 0).count() as u64;
    // Retire the S3 intermediate extents and the PFP/Q inputs.
    let qids = tape
        .q_column
        .clone()
        .unwrap_or_else(|| scratch.join("symbol-expansion").join("Q.ids"));
    drop(ctx);
    let _ = fs::remove_file(&qids);
    let _ = fs::remove_dir_all(scratch.join("symbol-expansion"));
    let _ = fs::remove_dir_all(&s3dir.join("runs"));
    let _ = fs::remove_dir_all(&s3dir.join("route"));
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
    ensure!(
        counts[alphabet.term_id as usize] == 1,
        "TOKEN_INDEX_TERM_POLICY_INVALID: BWT must carry exactly one global TERM"
    );
    ensure!(
        counts[alphabet.sep_id as usize] == tape.doc_count,
        "TOKEN_INDEX_SEP_POLICY_INVALID: BWT SEP frequency must equal doc_count"
    );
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
    ensure!(
        resident <= profile.s4_rss_credit,
        "TOKEN_SPACE_EXPANSION_CREDIT_REFUSED: S4 resident charge {resident} B > {} B stage credit (workers={workers} cap_profile={})",
        profile.s4_rss_credit,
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
        alphabet.term_id,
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
    ensure!(
        q.get(n - 1)? == alphabet.term_id,
        "TOKEN_INDEX_TERM_POLICY_INVALID: Q must end with one global TERM"
    );
    let (bwt, samples, counts, bwt_sha256) = emit_bwt_and_samples(tape, sa_q, &q, &s4dir)?;
    drop(q);
    let qids = tape
        .q_column
        .clone()
        .unwrap_or_else(|| scratch.join("symbol-expansion").join("Q.ids"));
    let _ = fs::remove_file(&qids);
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
    fn pfp_naming_workspace_is_charged_bounded_and_preserves_small_tape_floor() {
        // The streaming decode charges a fixed resident credit (4 GiB tail
        // credit + bounded controls) independent of n; the declared stage
        // credit stays the fixed 32 GiB dial for every tape, including 100 GB.
        for n in [835_804u64, 24_270_243, 2_455_979_819, 24_559_852_098] {
            let workspace = pfp_naming_workspace_bytes(n).unwrap();
            assert_eq!(workspace, STAGE_RSS_CREDIT_BYTES);
            assert!(
                TAIL_RESIDENT_CREDIT_BYTES + PFP_FIXED_CONTROL_BYTES <= workspace,
                "n={n}"
            );
        }
        // The parse scratch allowance still charges the declared 24 GB tail
        // ceiling (a conservative upper bound on the single-group spill) for
        // every tape.
        assert!(pfp_parse_scratch_bytes(835_804).unwrap() >= TAIL_SCRATCH_CEILING_BYTES);
        let scratch = pfp_parse_scratch_bytes(2_455_979_819).unwrap();
        assert!(scratch >= TAIL_SCRATCH_CEILING_BYTES);
        assert!(scratch <= crate::bounded::SCRATCH_LEDGER_CAP_BYTES);
        assert_eq!(pfp_stage_budgets(2_455_979_819).unwrap(), (STAGE_RSS_CREDIT_BYTES, scratch));
        // The tail ceiling is charged before allocation and refuses above it.
        pfp_tail_credit_check(21_299_072_720).unwrap();
        let e = pfp_tail_credit_check(TAIL_SCRATCH_CEILING_BYTES + 1).unwrap_err().to_string();
        assert!(e.contains("TOKEN_SPACE_EXPANSION_TAIL_CREDIT_REFUSED"), "{e}");
    }

    #[test]
    fn pfp_naming_workspace_refuses_above_explicit_cap() {
        // The streaming workspace charge never scales with n, so no symbol
        // count can push it past the fixed 32 GiB stage credit; the scratch
        // ledger and tail ceiling remain the fail-closed refusals with names.
        assert_eq!(pfp_naming_workspace_bytes(u64::MAX).unwrap(), STAGE_RSS_CREDIT_BYTES);
        let scratch_over = pfp_parse_scratch_bytes(u64::MAX).unwrap_err().to_string();
        assert!(scratch_over.contains("TOKEN_SPACE_EXPANSION_SCRATCH_REFUSED"), "{scratch_over}");
        let tail_over = pfp_tail_credit_check(TAIL_SCRATCH_CEILING_BYTES + 1).unwrap_err().to_string();
        assert!(tail_over.contains("TOKEN_SPACE_EXPANSION_TAIL_CREDIT_REFUSED"), "{tail_over}");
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
            let mut got_bwt = Vec::new();
            order.bwt.for_each_block(1024, |_, syms| {
                got_bwt.extend_from_slice(syms);
                Ok(())
            }).unwrap();
            assert_eq!(got_bwt, exp_bwt, "bwt mismatch leaf_max={leaf_max}");
            let sb = fs::read(&order.samples.path).unwrap();
            assert_eq!(&sb[0..8], b"XGSA2\0\0\0");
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

    fn synthetic_s3_ctx(dir: &Path, q: Vec<u32>, occ_start: Vec<u64>) -> S3Ctx {
        let n = q.len() as u64;
        let m = (occ_start.len() - 1) as u64;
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
        let route_dir = dir.join("route");
        fs::create_dir_all(&workdir).unwrap();
        fs::create_dir_all(&route_dir).unwrap();
        let occ = OccIndex { occ_start, m, terminal_occ, block_occ, nb };
        let succ = vec![0u64; m as usize];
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
            route_dir,
            leaf_max: 2,
            next_run_id: std::sync::atomic::AtomicU64::new(1),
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

    /// S3 context whose Q source is empty: any `Q` access errors, so a leaf
    /// that resolves exactly proves it performed zero Q reads.
    fn s3_ctx_without_q(dir: &Path, n: u64, occ_start: Vec<u64>, succ: Vec<u64>) -> S3Ctx {
        let m = (occ_start.len() - 1) as u64;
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
        let route_dir = dir.join("route");
        fs::create_dir_all(&workdir).unwrap();
        fs::create_dir_all(&route_dir).unwrap();
        let occ = OccIndex { occ_start, m, terminal_occ, block_occ, nb };
        S3Ctx {
            n,
            m,
            sigma: TOKEN_ALPHABET.sigma,
            workers: 1,
            terminal_occ,
            q: QSource::Mem(Vec::new()),
            occ,
            succ,
            workdir,
            route_dir,
            leaf_max: 4,
            next_run_id: std::sync::atomic::AtomicU64::new(1),
        }
    }

    fn write_prev_leaf_segment(
        dir: &Path,
        name: &str,
        records: &[(u64, u32)],
    ) -> (Arc<SegFile>, u64, u64) {
        let path = dir.join(name);
        let mut bytes = Vec::new();
        let mut prev = 0u64;
        for &(p, sym) in records {
            push_varint(&mut bytes, p - prev);
            prev = p;
            bytes.extend_from_slice(&sym.to_le_bytes());
        }
        fs::write(&path, &bytes).unwrap();
        (Arc::new(SegFile { path }), bytes.len() as u64, records.len() as u64)
    }

    #[test]
    fn succ_resolved_leaves_resolve_without_q_access() {
        // Eof leaf ordered by (succ, p) and Emit leaf ordered by p: both read
        // sym_prev from the carried record field, so the empty Q source proves
        // zero Q reads in the leaf path.
        let dir = tempfile::tempdir().unwrap();
        let ctx = s3_ctx_without_q(dir.path(), 8, vec![0, 4, 8], vec![2, 1]);
        let (file, len, count) = write_prev_leaf_segment(dir.path(), "eof.seg", &[(3, 111), (7, 222)]);
        let eof_leaf = Node::Leaf {
            kind: RunKind::Eof { stage: 0, depth: 4 },
            file: Some(file),
            off: 0,
            len,
            count,
        };
        let out = process_leaf(&eof_leaf, &ctx).unwrap();
        assert_eq!(out.positions, vec![7, 3]);
        assert_eq!(out.syms, vec![222, 111]);
        assert_eq!(out.first, (7, 1));
        assert_eq!(out.last, (3, 0));

        // Emit leaf: both positions share one occurrence (so one successor
        // rank) and order by position; the terminal occurrence's successor is
        // always 0, so keep both positions inside occurrence 0.
        let dir2 = tempfile::tempdir().unwrap();
        let ctx2 = s3_ctx_without_q(dir2.path(), 8, vec![0, 4, 8], vec![5, 5]);
        let (file2, len2, count2) =
            write_prev_leaf_segment(dir2.path(), "emit.seg", &[(1, 77), (3, 88)]);
        let emit_leaf = Node::Leaf {
            kind: RunKind::Emit,
            file: Some(file2),
            off: 0,
            len: len2,
            count: count2,
        };
        let out2 = process_leaf(&emit_leaf, &ctx2).unwrap();
        assert_eq!(out2.positions, vec![1, 3]);
        assert_eq!(out2.syms, vec![77, 88]);
    }

    #[test]
    fn layer_partition_carries_sym_prev_for_succ_resolved_children() {
        // occ_start [0,5,12]: occ 0 (non-terminal) window 13-p, occ 1
        // (terminal) window 12-p, so position 11 has win_len 1 and exits a
        // Normal depth-1 stage-0 run through the Eof bucket.  The Eof child is
        // a leaf (count 1) carrying Q[10]; the 11-position Normal child is a
        // run carrying no sym_prev field.
        let dir = tempfile::tempdir().unwrap();
        let q: Vec<u32> = (0..12).map(|i| 1 + (i as u32 % 3)).collect();
        let occ_start = vec![0u64, 5, 12];
        let ctx = synthetic_s3_ctx(dir.path(), q.clone(), occ_start.clone());
        let kind = RunKind::Normal { depth: 1, stage: 0 };
        let parents = vec![Node::Run {
            kind: kind.clone(),
            file: None,
            off: 0,
            len: 0,
            count: 12,
        }];
        let succ_bytes = s3_succ_bytes(ctx.m);
        let nbuckets = layer_nbuckets(&kind, ctx.sigma).unwrap();
        let route_path = ctx.route_dir.join("r0.rt");
        let mut routes = vec![ParentRoute::new(route_path.clone())];
        let mut stats = vec![RouteStats::new(nbuckets)];
        write_layer_routes(&kind, &parents, &mut routes, &mut stats, &ctx, succ_bytes).unwrap();
        for r in routes {
            r.finish().unwrap();
        }
        let descs = partition_parent(&kind, &route_path, 12, succ_bytes, &ctx, &stats[0]).unwrap();
        assert_eq!(descs.len(), 2);
        assert_eq!(descs[0].kind, RunKind::Eof { stage: 0, depth: 1 });
        assert_eq!(descs[0].count, 1);
        assert_eq!(descs[0].len, 1 + 4, "delta 11 varint + carried sym_prev u32");
        assert_eq!(descs[1].kind, RunKind::Normal { depth: 1, stage: 1 });
        assert_eq!(descs[1].count, 11);
        assert_eq!(descs[1].len, 11, "delta-only child segment (no sym_prev)");
        let leaf = Node::Leaf {
            kind: descs[0].kind.clone(),
            file: Some(descs[0].file.clone()),
            off: descs[0].off,
            len: descs[0].len,
            count: descs[0].count,
        };
        let no_q = s3_ctx_without_q(dir.path(), 12, occ_start.clone(), vec![1, 2]);
        let out = process_leaf(&leaf, &no_q).unwrap();
        assert_eq!(out.positions, vec![11]);
        assert_eq!(out.syms, vec![q[10]]);

        // An Eof-kind run on its last succ byte produces Emit leaves
        // unconditionally (even with count > leaf_max) carrying sym_prev,
        // including the p == 0 wrap to Q[n-1].
        let dir3 = tempfile::tempdir().unwrap();
        let q3: Vec<u32> = (0..12).map(|i| 1 + (i as u32 % 3)).collect();
        let ctx3 = synthetic_s3_ctx(dir3.path(), q3.clone(), occ_start.clone());
        let eof_kind = RunKind::Eof { stage: 0, depth: 1 };
        assert_eq!(s3_succ_bytes(ctx3.m), 1);
        let parents3 = vec![Node::Run {
            kind: eof_kind.clone(),
            file: None,
            off: 0,
            len: 0,
            count: 12,
        }];
        let route_path3 = ctx3.route_dir.join("r0.rt");
        let mut routes3 = vec![ParentRoute::new(route_path3.clone())];
        let mut stats3 = vec![RouteStats::new(layer_nbuckets(&eof_kind, ctx3.sigma).unwrap())];
        write_layer_routes(&eof_kind, &parents3, &mut routes3, &mut stats3, &ctx3, 1).unwrap();
        for r in routes3 {
            r.finish().unwrap();
        }
        let descs3 = partition_parent(&eof_kind, &route_path3, 12, 1, &ctx3, &stats3[0]).unwrap();
        assert_eq!(descs3.len(), 1);
        assert_eq!(descs3[0].kind, RunKind::Emit);
        assert_eq!(descs3[0].count, 12);
        let emit_leaf = Node::Leaf {
            kind: descs3[0].kind.clone(),
            file: Some(descs3[0].file.clone()),
            off: descs3[0].off,
            len: descs3[0].len,
            count: descs3[0].count,
        };
        let no_q3 = s3_ctx_without_q(dir3.path(), 12, occ_start, vec![0, 0]);
        let out3 = process_leaf(&emit_leaf, &no_q3).unwrap();
        let expect_syms: Vec<u32> =
            (0..12u64).map(|p| q3[if p == 0 { 11 } else { (p - 1) as usize }]).collect();
        assert_eq!(out3.positions, (0..12u64).collect::<Vec<_>>());
        assert_eq!(out3.syms, expect_syms);
        assert_eq!(descs3[0].len, 12 + 12 * 4);
    }

    #[test]
    fn sym_prev_carry_is_restricted_to_succ_resolved_buckets() {
        assert!(route_has_prev(&RunKind::Normal { depth: 0, stage: 0 }, 0));
        assert!(!route_has_prev(&RunKind::Normal { depth: 0, stage: 0 }, 1));
        assert!(!route_has_prev(&RunKind::Normal { depth: 0, stage: 1 }, 0));
        assert!(route_has_prev(&RunKind::Eof { stage: 0, depth: 3 }, 7));
        assert!(child_carries_prev(&RunKind::Eof { stage: 1, depth: 3 }));
        assert!(child_carries_prev(&RunKind::Emit));
        assert!(!child_carries_prev(&RunKind::Normal { depth: 2, stage: 0 }));
    }

    #[test]
    fn s3_route_log_stable_partition_matches_old_distribution_order() {
        // 300 parents at one layer (composite child ids parent_idx * 393
        // exceed 2^16); the stable route-log partition must reproduce the old
        // distribute_run order: children in bucket order, each child's
        // positions ascending-p in parent input order.
        let dir = tempfile::tempdir().unwrap();
        let n = 4096u64;
        let q: Vec<u32> = (0..n)
            .map(|i| (((i * 977 + 13) % 300) * 256 + 1) as u32)
            .collect();
        let ctx = synthetic_s3_ctx(dir.path(), q.clone(), vec![0, n]);
        let kind = RunKind::Normal { depth: 0, stage: 0 };
        let succ_bytes = s3_succ_bytes(ctx.m);
        let parents_n = 300usize;
        let mut parents = Vec::new();
        let mut parent_pos: Vec<Vec<u64>> = Vec::new();
        for i in 0..parents_n {
            let ps: Vec<u64> = (0..n).filter(|p| (*p as usize) % parents_n == i).collect();
            let path = dir.path().join(format!("parent{i}.seg"));
            let mut bytes = Vec::new();
            let mut prev = 0u64;
            for &p in &ps {
                push_varint(&mut bytes, p - prev);
                prev = p;
            }
            fs::write(&path, &bytes).unwrap();
            parents.push(Node::Run {
                kind: kind.clone(),
                file: Some(Arc::new(SegFile { path })),
                off: 0,
                len: bytes.len() as u64,
                count: ps.len() as u64,
            });
            parent_pos.push(ps);
        }
        let route_paths: Vec<PathBuf> =
            (0..parents_n).map(|i| ctx.route_dir.join(format!("r{i}.rt"))).collect();
        let mut routes: Vec<ParentRoute> =
            route_paths.iter().cloned().map(ParentRoute::new).collect();
        let nbuckets = layer_nbuckets(&kind, ctx.sigma).unwrap();
        let mut stats: Vec<RouteStats> =
            (0..parents_n).map(|_| RouteStats::new(nbuckets)).collect();
        write_layer_routes(&kind, &parents, &mut routes, &mut stats, &ctx, succ_bytes).unwrap();
        for r in routes {
            r.finish().unwrap();
        }
        let mut saw_big_child_id = false;
        for i in 0..parents_n {
            let descs = partition_parent(
                &kind,
                &route_paths[i],
                parent_pos[i].len() as u64,
                succ_bytes,
                &ctx,
                &stats[i],
            )
            .unwrap();
            let mut expected: Vec<(usize, Vec<u64>)> = Vec::new();
            for b in 0..nbuckets {
                let ps: Vec<u64> = parent_pos[i]
                    .iter()
                    .copied()
                    .filter(|&p| b == 1 + (q[p as usize] >> 8) as usize)
                    .collect();
                if !ps.is_empty() {
                    expected.push((b, ps));
                }
            }
            assert_eq!(descs.len(), expected.len(), "parent {i} child count");
            for (d, (b, ps)) in descs.iter().zip(expected.iter()) {
                assert_eq!(d.kind, child_kind_of(&kind, *b, succ_bytes).unwrap());
                assert_eq!(d.count, ps.len() as u64);
                if i * nbuckets + *b > 65_535 {
                    saw_big_child_id = true;
                }
                let mut rd =
                    SegReader::open(&d.file.path, d.off, d.len, d.count, false).unwrap();
                let mut got = Vec::new();
                while let Some(p) = rd.next().unwrap() {
                    got.push(p);
                }
                assert_eq!(&got, ps, "parent {i} bucket {b} stable ascending-p order");
            }
        }
        assert!(saw_big_child_id, "test must exercise composite child ids > 2^16");
    }

    #[test]
    fn streaming_expansion_multi_layer_child_id_beyond_u16_matches_reference() {
        // 300 distinct first-symbol high-byte groups repeated five times: with
        // leaf_max=2 the depth-0 stage-1 and depth-1 stage-0 layers each hold
        // >256 parents, so the composite child identity parent_idx * 393
        // exceeds 2^16 and multiple depth/stage layers are forced.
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
    fn s3_resident_credit_covers_bounded_worker_workspaces() {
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
        assert!(projected <= credit, "100GB projected charge {projected} > {credit}");
        // Worker scaling charges the leaf workspace plus outer/inner SortWs
        // tables, the per-bucket stable partition buffers and the route-reader
        // streaming buffer.
        let one = s3_resident_bytes(0, 0, 0, POSITION_LEAF_MAX, 1);
        let sixteen = s3_resident_bytes(0, 0, 0, POSITION_LEAF_MAX, 16);
        let buckets = s3_max_buckets(0);
        assert_eq!(
            sixteen - one,
            15 * (POSITION_LEAF_MAX * S3_LEAF_BYTES_PER_POS
                + buckets * S3_PART_BUF as u64
                + S3_ROUTERD_BUF
                + 4096)
        );
        // The shared bounded Q cache, sequential Q cursor and layer directory
        // descriptors are charged once (worker count does not duplicate them).
        assert_eq!(sixteen - one, s3_resident_bytes(1, 1, 0, POSITION_LEAF_MAX, 16)
            - s3_resident_bytes(1, 1, 0, POSITION_LEAF_MAX, 1));
    }

    #[test]
    fn s3_resident_1tb_accounting_has_no_k_vector_and_refuses_32gib_credit() {
        // Synthetic 1 TB linear projection counts (m and k both past u32).
        let n = 245_114_326_870u64;
        let m = 7_925_043_000u64;
        let k = 7_205_311_300u64;
        assert!(m > u64::from(u32::MAX) - 1 && k > u64::from(u32::MAX) - 1);
        let sigma = TOKEN_ALPHABET.sigma;
        let w = 16u64;
        let charge = s3_resident_bytes(n, m, sigma, POSITION_LEAF_MAX, w);
        let parents = s3_parent_bound(n, POSITION_LEAF_MAX);
        let buckets = s3_max_buckets(sigma);
        let expected = (m + 1) * 8
            + m * 8
            + m.div_ceil(8)
            + n.div_ceil(S3_OCC_BLOCK) * 8
            + n.div_ceil(64) * 8
            + S3_READER_CACHE_BYTES
            + (S3_QCUR_RING * S3_CACHE_BLOCK_BYTES) as u64
            + parents * (S3_ROUTE_BUF as u64 + S3_SEG_BUF as u64 + S3_HEAP_BYTES)
            + parents * buckets * S3_ROUTE_STATS_BYTES
            + w * (POSITION_LEAF_MAX * S3_LEAF_BYTES_PER_POS
                + 2 * sigma as u64 * S3_SORTWS_BYTES_PER_KEY
                + buckets * S3_PART_BUF as u64
                + S3_ROUTERD_BUF
                + 4096)
            + (parents + 1) * buckets * S3_NODE_BYTES;
        assert_eq!(charge, expected);
        // The u64 block index, materialized succ, leaf windows and bounded
        // reader caches are all charged at 1 TB, and the fixed 32 GiB credit
        // still fails closed by name at the call site (the u32 caps are gone,
        // the cap is not relaxed).
        assert!(charge > crate::bounded::S3_RSS_CREDIT);
        // Boundary just past u32::MAX-1 also charges without truncation.
        let past = s3_resident_bytes(n, u64::from(u32::MAX), sigma, POSITION_LEAF_MAX, w);
        let past_plus = s3_resident_bytes(n, u64::from(u32::MAX) + 1, sigma, POSITION_LEAF_MAX, w);
        let seen_delta = (u64::from(u32::MAX) + 1).div_ceil(8) - u64::from(u32::MAX).div_ceil(8);
        assert_eq!(past_plus - past, 8 + 8 + seen_delta);
    }

    #[test]
    fn s3_1tb_resident_charge_is_bounded_under_512gib() {
        // Synthetic 1 TB Pile-prefix geometry: the full charged working set
        // (occurrence prefix + u64 succ + inverse-validate bitset + block
        // index + permutation bitmap + shared Q pread cache + sequential Q
        // cursor + per-layer sweep/route/partition buffers + node descriptors
        // + 16 leaf window workspaces) stays well under a 512 GiB cgroup even
        // before a reviewed 1 TB credit profile exists.
        let n = 245_114_326_870u64;
        let m = 7_925_043_000u64;
        let sigma = TOKEN_ALPHABET.sigma;
        let w = 16u64;
        let charge = s3_resident_bytes(n, m, sigma, POSITION_LEAF_MAX, w);
        let gib512 = 512u64 * 1024 * 1024 * 1024;
        assert!(charge < gib512, "1 TB S3 resident charge {charge} >= 512 GiB");
        assert!(charge < 200_000_000_000, "1 TB S3 resident charge {charge} not comfortably bounded");
        assert!(charge > crate::bounded::S3_RSS_CREDIT, "32 GiB fail-closed credit must still refuse 1 TB");
        // Leaf windows dominate the per-worker term: the charged window+metadata
        // workspace is explicitly carried in S3_LEAF_BYTES_PER_POS.
        let leaf_total = w * POSITION_LEAF_MAX * S3_LEAF_BYTES_PER_POS;
        assert!(leaf_total >= w * POSITION_LEAF_MAX * (S3_WINDOW_SYMS as u64 * 4));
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
            route_dir: dir.path().to_path_buf(),
            leaf_max: 4,
            next_run_id: std::sync::atomic::AtomicU64::new(1),
        };
        let pos = [0u64, 30u64];
        let occs = [0u64, 0u64];
        let wlen = [97u64, 67u64];
        let win = vec![1u32; 2 * S3_WINDOW_SYMS];
        let view = LeafView {
            pos: &pos,
            occ: &occs,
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
            route_dir: dir.path().to_path_buf(),
            leaf_max: 4,
            next_run_id: std::sync::atomic::AtomicU64::new(1),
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
        let cc = read_census(&child.join("census")).unwrap();
        let workers = 4u64;
        let (base, memory) = check_s2_lift_workspace(cc.k, cc.m, cc.max_id, workers, "test").unwrap();
        let cap = charge_s2_lift_scratch(cc.n, cc.owned).max(LIFT_FREE_BYTES);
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
                        alpha.term_id,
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
            alpha.term_id,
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
            alpha.term_id,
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
            alpha.term_id,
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
            alpha.term_id,
            &bwt_sha256,
        )
        .unwrap_err()
        .to_string();
        assert!(e.contains("TOKEN_INDEX_C_TABLE_MISMATCH"), "{e}");
    }
}
