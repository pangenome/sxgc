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
    charge_s2_parse_scratch, STAGE_RSS_CREDIT_BYTES, TAIL_RESIDENT_CREDIT_BYTES,
    TAIL_SCRATCH_CEILING_BYTES,
};
use crate::build_pfp::columns::{IDS_MAGIC, INV_MAGIC, TYPE_MAGIC, HEADER as COL_HEADER, width_for as col_width_for};
use anyhow::{anyhow, bail, ensure, Context, Result};
use rayon::prelude::*;
use sha2::{Digest, Sha256};
use std::fs::{self, File};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::Command;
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
/// Fixed lift sort/free credits (2 GiB each; the scratch `cap` argument is the
/// census-charged S2 scratch allowance passed from the Rust planner).
const LIFT_SORT_BYTES: u64 = 1 << 31;
const LIFT_FREE_BYTES: u64 = 1 << 31;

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

fn get_packed(bytes: &[u8], i: u64, width: u8) -> u64 {
    let at = COL_HEADER as usize + i as usize * width as usize;
    let mut v = 0u64;
    for j in 0..width as usize {
        v |= (bytes[at + j] as u64) << (8 * j);
    }
    v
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
fn pfp_naming_workspace_bytes(_n: u64) -> Result<u64> {
    let need = TAIL_RESIDENT_CREDIT_BYTES.saturating_add(PFP_FIXED_CONTROL_BYTES);
    ensure!(
        need <= STAGE_RSS_CREDIT_BYTES,
        "TOKEN_SPACE_EXPANSION_WORKSPACE_REFUSED: fixed streaming charge {need} B exceeds {} B stage credit",
        STAGE_RSS_CREDIT_BYTES
    );
    Ok(STAGE_RSS_CREDIT_BYTES)
}

/// Charged scratch/order-metadata allowance (`cap`) for one `pfp_parse ids`
/// level over `n` packed lower symbols with projected occurrence/dictionary
/// counts: ambiguous tails are capped at the declared 24 GB ceiling, and the
/// whole parse scratch ledger is checked against the accepted 256 GB cap.
fn pfp_parse_scratch_bytes(n: u64) -> Result<u64> {
    let (m, k) = crate::bounded::projected_mk(n);
    let ledger = charge_s2_parse_scratch(n, m, k, 100_280);
    ensure!(
        ledger <= crate::bounded::SCRATCH_LEDGER_CAP_BYTES,
        "TOKEN_SPACE_EXPANSION_SCRATCH_REFUSED: n={n} parse scratch {ledger} B > {} B cap",
        crate::bounded::SCRATCH_LEDGER_CAP_BYTES
    );
    Ok(ledger.max(PFP_SCRATCH_FLOOR_BYTES))
}

fn pfp_stage_budgets(n: u64) -> Result<(u64, u64)> {
    Ok((pfp_naming_workspace_bytes(n)?, pfp_parse_scratch_bytes(n)?))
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
    let (p1_workspace, p1_scratch) = pfp_stage_budgets(n)?;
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
        let (next_workspace, next_scratch) = pfp_stage_budgets(c.m)?;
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
        // the new packed inverse + header), never a silent fixed cap.
        let cc = read_census(&child.join("census"))?;
        let inv_w = u64::from(col_width_for(cc.n.saturating_sub(1)));
        let lift_charge = cc
            .owned
            .saturating_mul(16)
            .saturating_add(COL_HEADER)
            .saturating_add(cc.n.saturating_mul(inv_w));
        ensure!(
            lift_charge <= crate::bounded::SCRATCH_LEDGER_CAP_BYTES,
            "TOKEN_SPACE_EXPANSION_SCRATCH_REFUSED: lift P{}->P{} charge {lift_charge} B > {} B cap",
            i + 2,
            i + 1,
            crate::bounded::SCRATCH_LEDGER_CAP_BYTES
        );
        let lift_cap = lift_charge.max(LIFT_FREE_BYTES);
        run_tool(
            &lift_bin,
            &[
                lower.to_string_lossy().into_owned(),
                child.to_string_lossy().into_owned(),
                out_inv.to_string_lossy().into_owned(),
                w.clone(),
                LIFT_SORT_BYTES.to_string(),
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
                let mut ones = 0u64;
                for p in start..end {
                    ones += u64::from(self.bit_at_level(lv, p));
                }
                cum += ones;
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

#[derive(Clone, Debug)]
pub struct GlobalIndexBuild {
    pub c_table: Vec<u64>,
    pub wavelet: WaveletGlobal,
    pub sa_samples: Vec<u64>,
    pub ranges: Vec<ExecRange>,
    pub range_count: u64,
    pub wavelet_chunks_total: u64,
    pub bwt_sha256: [u8; 32],
}

/// Build one global reversed-cyclic BWT/wavelet/FM/C/SA index over `Q` from the
/// full global suffix permutation `sa_q`.  Execution ranges are contiguous
/// global-rank intervals carrying only global base/carry metadata.
pub fn build_global_index(
    tape: &SymbolTape,
    sa_q: &[u64],
    exec_range_ranks: u64,
) -> Result<GlobalIndexBuild> {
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
    Ok(GlobalIndexBuild {
        c_table,
        wavelet,
        sa_samples,
        ranges: exec_ranges,
        range_count,
        wavelet_chunks_total,
        bwt_sha256,
    })
}

/// Full generic symbol pipeline: PFP parse recursion + lift, owned-offset
/// prefix-radix expansion, and one global BWT/wavelet/FM/C/SA index.
pub fn build_generic_global_index(
    tape: &SymbolTape,
    scratch: &Path,
    workers: usize,
    exec_range_ranks: u64,
) -> Result<(GlobalIndexBuild, ExpansionStats)> {
    let (l1, levels) = run_pfp_chain(tape, scratch, workers)?;
    let (sa_q, stats) = expand_owned_offsets(tape, &l1, levels, workers)?;
    let build = build_global_index(tape, &sa_q, exec_range_ranks)?;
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
            let whole = build_global_index(&tape, &sa_q, 0).unwrap();
            let split = build_global_index(&tape, &sa_q, 2).unwrap();
            assert_eq!(whole.range_count, 0);
            assert!(split.range_count > 1);
            assert_eq!(whole.c_table, split.c_table);
            assert_eq!(whole.sa_samples, split.sa_samples);
            assert_eq!(whole.wavelet.to_member(), split.wavelet.to_member());
            assert_eq!(whole.bwt_sha256, split.bwt_sha256);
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
            let mut steps = 0u64;
            let hist = whole.wavelet.histogram(0, tape.symbol_count, &mut steps);
            for sym in 0..=alpha.term_id {
                let count = hist.get(&sym).copied().unwrap_or(0);
                assert_eq!(
                    whole.c_table[sym as usize + 1] - whole.c_table[sym as usize],
                    count
                );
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
        let build = build_global_index(&tape, &sa_q, 0).unwrap();
        let member = build.wavelet.to_member();
        let dir = tempfile::tempdir().unwrap();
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
}
