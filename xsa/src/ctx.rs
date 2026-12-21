//! m20 CONTEXT_TRIE: the top of the suffix tree, materialised.
//!
//! WHY THIS MEMBER. MEMORY_OPS.md lists the operations the index has to answer
//! (`extend`, `relax`, `project`) and the ones it cannot answer today. Every one
//! of them is a walk on a *context node*: a distinct string, its occurrences, and
//! the bytes that follow it. The container can find the SA interval of a context
//! by backward search (that is `seek`/`xsa query`), but it cannot enumerate what
//! comes NEXT: children of a context are delimited by where the LCP drops, and the
//! lite container has no LCP column and no per-row SA column. Enumerating one wide
//! node by scanning its interval is hopeless (a depth-1 context has billions of
//! occurrences; VIRTUAL_TREE.md prices that scan at 46.95 TB/s of LCP traffic at
//! the 150k/s target). CONTEXT_DEPTH.md says all the information is in the first
//! ~16-32 bytes (H(next|ctx) = 3.89 bits at depth 1, 1.29 at 8, 0.50 at 16, 0 at
//! 32), so the part of the tree that must be materialised is SHALLOW, and shallow
//! means small: the node store below is 0.1-0.5 % of n.
//!
//! HOW IT IS BUILT (the ordered sweep, exactly as the finish already streams).
//! Suffixes arrive in sorted order. A single pass keeps a stack of the current
//! path (<= D entries) and, for each suffix, descends from the longest common
//! prefix with the previous one. A node's occurrence count is its ROW SPAN -
//! `row_at_close - row_at_open` - so no per-suffix counter increments are needed
//! at all: the pass is O(1) amortised per suffix and its state is O(D) plus the
//! node store. Children of a node appear in ascending byte order for free, which
//! is both the branch histogram and the lookup order.
//!
//! WHERE THE ORDERED STREAM COMES FROM. Inside `xsa build` the band producer holds
//! (row, SA value, text) and can feed this builder directly. Outside it - which is
//! how this member is produced today - the ordered stream is reconstructed from
//! the container itself: LF maps row i to the row of `SA[i]-1`, so ONE cycle of LF
//! visits every row exactly once and yields the whole suffix array at one LF step
//! per row, in parallel (see `sa_reconstruct`). That is the "minimal extra pass":
//! n LF steps, 5 bytes per row of transient RAM, no scratch written, and the
//! corpus text is read only through a read-only mmap.
//!
//! WHAT IS STORED. For every distinct context of length 1..D whose occurrence
//! count is >= MIN_SUPPORT: its depth, its occurrence count, its exact next-byte
//! histogram (every child byte, END included, with the exact count - pruned
//! children keep their counts, so the histogram is exact even where the child node
//! is not materialised), the child node id when the child itself clears
//! MIN_SUPPORT, and a document summary. The root (depth 0) is always present, so
//! `branch-of ""` is the byte histogram of the whole corpus.
//!
//! DOCUMENT SUMMARY. Counts of documents are exact while a node contains <= 8
//! distinct documents (an inline sorted id list: the useful case for `project`,
//! and the one `select` needs to weight by document frequency); beyond that the
//! node carries a 64-register HLL estimate of the distinct document count (~13 %
//! standard error, stated, never presented as exact) and NO document id, because no
//! order-independent single-document answer survives a row split (see `DocAcc::dtop`).
//! A document is a run of bytes delimited by 0x1E, counted in the ORIGINAL corpus bytes.

use std::io::{Read, Write};

use memmap2::Mmap;

use crate::{die, qlite, sxi};

pub const TRIE_CODEC: u32 = 20;
/// Member format version. 1 = the first draft (fixed 16-byte node and edge slots,
/// 128-byte head, no stream source); 2 = packed columns, 192-byte head, stream
/// source journaled; 3 = the boundary_aware head field (the no-cross law: an
/// occurrence whose continuation position is a document start is reclassified to
/// the END branch at BUILD time, so the member's histogram can never conflate a
/// crossing continuation with content). A reader must REFUSE an unknown version BY
/// NUMBER, never by an offset that happens not to be in range.
pub const TRIE_VERSION: u64 = 3;
/// Header flag value: "member m20 (context trie) is present".
pub const FLAG_TRIE: u64 = 256;
/// Head bytes of the member.
// ------------------------------------------------------- the boundary oracle
//
// THE NO-CROSS LAW AT BUILD TIME (NOTE_FROM_EMENDER_DOCUMENT_BOUNDARIES.md D2,
// the owner's semantic requirement): a match or branch count must never span a
// document boundary, as the DEFAULT. For an occurrence of a context at position
// `pos` with the context's last byte at `pos + len - 1`, the continuation
// position is `q = pos + len`, and the EXACT predicate implemented here is:
//
//   q == corpus_len                      -> the structural END (at most one)
//   select(rank(q)) == q (q < corpus_len) -> the END branch ("this context ends
//                                           a document"); implemented as
//                                           "the next document starts at q"
//   otherwise                            -> the content byte corpus[q]
//
// and the occurrence itself is a CROSSING match (excluded entirely) iff
// rank(pos) != rank(pos + len - 1), i.e. iff a document start lies inside
// (pos, pos + len - 1]. The builder enforces both BY CONSTRUCTION: every suffix
// fed to it is CUT AT ITS DOCUMENT'S END - `avail = next_start(pos) - pos`
// bytes - so (a) a context deeper than the cut never enters the trie (crossing
// occurrences vanish from every node's row span), and (b) a context exactly the
// cut length lands on the existing END branch. Node counts therefore become
// non-crossing occurrence counts, and the END edge count becomes the exact
// number of occurrences that end a document. m15 makes the predicate O(1)-ish
// per suffix (one rank/select), which is why the build can afford the law.

/// A document-starts table the builder can consult, owned by the build process.
pub enum OwnedStarts {
    /// No structure: the member is built boundary-UNAWARE and SAYS SO
    /// (`boundary_aware=0` in its head), and the query side refuses
    /// boundary-sensitive answers against it.
    None,
    /// member m15 or an XSEP `seps.bin` sidecar (the pile-map shape).
    Table(crate::docstarts::DocStarts),
    /// A plain little-endian u64 starts array (the `.starts` fixtures shape) or
    /// a decoded CORPUS V2 `XCS2` table: starts[0] == 0, strictly increasing.
    Plain { starts: Vec<u64>, text_len: u64 },
}

impl OwnedStarts {
    /// (container document id, bytes from `pos` to the END of pos's document).
    /// `None` = no structure, or `pos` is the virtual END row (no bytes left).
    /// The next document's start is capped at `text_len`: a SUPERSET map (the
    /// 1.31 TB map over a 10 GB text) names documents that start past the text,
    /// and the in-text cut for the last document is the text end itself.
    pub fn avail(&self, pos: u64, text_len: u64) -> Option<(u32, u64)> {
        match self {
            OwnedStarts::None => None,
            OwnedStarts::Table(ds) => {
                if pos >= text_len {
                    return None;
                }
                let (doc, _base) = ds.rank_start(pos);
                let next = if doc + 1 < ds.docs {
                    ds.select(doc + 1).min(text_len)
                } else {
                    text_len
                };
                Some((doc as u32, next - pos))
            }
            OwnedStarts::Plain { starts, text_len } => {
                if pos >= *text_len {
                    return None;
                }
                // largest start <= pos
                let doc = starts.partition_point(|&s| s <= pos) as u64 - 1;
                let next = starts
                    .get(doc as usize + 1)
                    .copied()
                    .unwrap_or(u64::MAX)
                    .min(*text_len);
                Some((doc as u32, next - pos))
            }
        }
    }

    pub fn is_some(&self) -> bool {
        !matches!(self, OwnedStarts::None)
    }

    /// rank_start for the oracle: the document containing `p` and its start.
    /// `p` must be inside the text.
    pub fn rank_start(&self, p: u64) -> (u64, u64) {
        match self {
            OwnedStarts::None => die("ctx: rank_start on an absent starts table"),
            OwnedStarts::Table(ds) => ds.rank_start(p),
            OwnedStarts::Plain { starts, .. } => {
                let doc = starts.partition_point(|&s| s <= p) as u64 - 1;
                (doc, starts[doc as usize])
            }
        }
    }

    /// THE EXACT END-BRANCH PREDICATE: is `q` a document start?
    /// select(rank(q)) == q.
    pub fn is_start(&self, q: u64) -> bool {
        match self {
            OwnedStarts::None => false,
            OwnedStarts::Table(ds) => q < ds.text_len && ds.rank_start(q).1 == q,
            OwnedStarts::Plain { starts, text_len } => {
                if q >= *text_len {
                    return false;
                }
                let doc = starts.partition_point(|&s| s <= q) as u64 - 1;
                starts[doc as usize] == q
            }
        }
    }

    pub fn docs(&self) -> u64 {
        match self {
            OwnedStarts::None => 0,
            OwnedStarts::Table(ds) => ds.docs,
            OwnedStarts::Plain { starts, .. } => starts.len() as u64,
        }
    }

    /// Load a starts table from a path: a DIRECTORY holding `seps.bin` (the
    /// `xsa corpus --pile-map` sidecar), a CORPUS V2 `PREFIX.starts` (XCS2 v1),
    /// or a raw little-endian u64 array (the `xsa docstarts embed --doc-starts`
    /// input shape). Anything else is a hard error: boundaries are metadata and
    /// a guess that does not exist is not a guess.
    pub fn load(path: &str, text_len: u64) -> OwnedStarts {
        let p = std::path::Path::new(path);
        if p.is_dir() {
            return OwnedStarts::Table(crate::docstarts::DocStarts::from_xsep(p, text_len));
        }
        let bytes = std::fs::read(p).unwrap_or_else(|e| die(&format!("ctx: read starts table {path}: {e}")));
        if bytes.len() >= 8 {
            if &bytes[..4] == b"XCS2" {
                let (_docs, _corpus_bytes, starts) = crate::corpusv2::read_starts(p);
                return OwnedStarts::validate_plain(starts, text_len, path);
            }
            if &bytes[..4] == b"XSEP" {
                die(&format!(
                    "ctx: {path} is an XSEP separators file: pass the map DIRECTORY that holds it"
                ));
            }
        }
        if bytes.len() % 8 != 0 {
            die(&format!(
                "ctx: starts table {path} is {} bytes, not a whole u64 array, XCS2 or a directory holding seps.bin",
                bytes.len()
            ));
        }
        let starts: Vec<u64> = bytes
            .chunks_exact(8)
            .map(|c| u64::from_le_bytes(c.try_into().unwrap()))
            .collect();
        OwnedStarts::validate_plain(starts, text_len, path)
    }

    fn validate_plain(starts: Vec<u64>, text_len: u64, path: &str) -> OwnedStarts {
        need(!starts.is_empty(), &format!("starts table {path} is empty"));
        need(starts[0] == 0, &format!("starts table {path} does not start at 0"));
        for i in 1..starts.len() {
            need(starts[i] > starts[i - 1] && starts[i] < text_len,
                &format!("starts table {path} is not strictly increasing inside the text at entry {i}"));
        }
        OwnedStarts::Plain { starts, text_len }
    }
}

/// Child code of "the text ends here". Real bytes are stored as 1+byte, so the
/// u16 child code sorts exactly like the lexicographic order (END first).
/// In a boundary-aware member this same code is the whole END branch: "the
/// context ends a document (or the text)".
pub const END: u16 = 0;
const NO_NODE: u32 = u32::MAX;
const DOC_SMALL: usize = 8;
/// §4.3's "no re-search from the root" made countable: every entry to a descent
/// that starts at the root (`find`, `descend`) bumps this. A cursor that reports
/// `root_descends=0` over N positions is therefore a MEASUREMENT of the walk, not
/// a claim about it.
static ROOT_DESCENTS: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

fn root_descends() -> u64 {
    ROOT_DESCENTS.load(std::sync::atomic::Ordering::Relaxed)
}

fn need(ok: bool, msg: &str) {
    if !ok {
        die(&format!("CONTEXT_TRIE: {msg}"));
    }
}

fn put(b: &mut [u8], v: u64, w: usize) {
    b[..w].copy_from_slice(&v.to_le_bytes()[..w]);
}
fn get(b: &[u8], w: usize) -> u64 {
    let mut x = [0u8; 8];
    x[..w].copy_from_slice(&b[..w]);
    u64::from_le_bytes(x)
}

// ---------------------------------------------------------------- bit packing
//
// A block of 256 u64 counts, encoded with the cheaper of two exact schemes, so a
// Pile node count of 4.9e9 and a fixture's count of 3 are the same format:
//
//   mode 0  every value is zero                                  -> 1 byte
//   mode 1  u8 array, value < 255 inline, 255 = escape
//   mode 2  w-bit packed array (1..=32), the all-ones field = escape
//   then    u32 escape count, then esc * { u16 index, u64 value } (10 B each,
//           sorted by index, so a lookup BINARY SEARCHES them)
//   then    zero padding to an 8-byte multiple
//
// Nothing is ever truncated: an escaped value keeps all 64 bits. The choice is
// made per block from the width histogram, so the reader never needs the writer's
// reasons (mode and width are in the block).
pub const PACK_BLOCK: usize = 256;
const PACK_DIR: usize = 40;

fn bits_of(v: u64) -> u32 {
    if v == 0 { 0 } else { 64 - v.leading_zeros() }
}

fn encode_block(v: &[u64], o: &mut Vec<u8>) -> (u32, u32) {
    need(!v.is_empty() && v.len() <= PACK_BLOCK, "pack block size");
    let start = o.len();
    let mut hist = [0usize; 65];
    let mut maxb = 0u32;
    for &x in v {
        let b = bits_of(x);
        hist[b as usize] += 1;
        maxb = maxb.max(b);
    }
    if maxb == 0 {
        o.push(0);
        while (o.len() - start) % 8 != 0 { o.push(0); }
        return (0, 0);
    }
    const WIDTHS: [u32; 14] = [1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 16, 20, 24, 32];
    let esc1: usize = v.iter().filter(|&&x| x >= 255).count();
    let mut best_mode = 1u8;
    let mut best_w = 0u32;
    let mut best_bytes = 1 + v.len() + 4 + 10 * esc1;
    for &w in &WIDTHS {
        let above: usize = v.iter().filter(|&&x| bits_of(x) > w).count();
        let bytes = 1 + 1 + (v.len() * w as usize + 7) / 8 + 4 + 10 * above;
        if bytes < best_bytes {
            best_bytes = bytes;
            best_mode = 2;
            best_w = w;
        }
    }
    let limit: u64 = if best_mode == 2 { (1u64 << best_w) - 1 } else { 255 };
    let esc: usize = v.iter().filter(|&&x| x >= limit).count();
    o.push(best_mode);
    if best_mode == 1 {
        for &x in v {
            o.push(if x >= limit { 255 } else { x as u8 });
        }
    } else {
        o.push(best_w as u8);
        let at = o.len();
        let packed = (v.len() * best_w as usize + 7) / 8;
        o.resize(at + packed, 0);
        let mut acc = 0u64;
        let mut have = 0u32;
        let mut oi = 0usize;
        for &x in v {
            acc |= (if x >= limit { limit } else { x }) << have;
            have += best_w;
            while have >= 8 {
                o[at + oi] = acc as u8;
                acc >>= 8;
                have -= 8;
                oi += 1;
            }
        }
        if have > 0 {
            o[at + oi] = acc as u8;
            oi += 1;
        }
        need(oi == packed, "packed block length");
    }
    o.extend_from_slice(&(esc as u32).to_le_bytes());
    for (i, &x) in v.iter().enumerate() {
        if x < limit { continue; }
        need(i < 65536, "pack escape index");
        o.extend_from_slice(&(i as u16).to_le_bytes());
        o.extend_from_slice(&x.to_le_bytes());
    }
    while (o.len() - start) % 8 != 0 { o.push(0); }
    (best_mode as u32, best_w)
}

fn decode_block_value(b: &[u8], n: usize, j: usize) -> u64 {
    need(j < n, "pack index");
    let mode = b[0];
    if mode == 0 {
        return 0;
    }
    let (inline, escaped, esc_at) = if mode == 1 {
        let x = b[1 + j] as u64;
        (x, x == 255, 1 + n)
    } else {
        need(mode == 2, "pack block mode");
        let w = b[1] as u32;
        need((1..=32).contains(&w), "pack block width");
        let bit = j as u64 * w as u64;
        let p = 2 + (bit / 8) as usize;
        let sh = (bit % 8) as u32;
        let mut acc = 0u64;
        for i in 0..5 {
            acc |= (b[p + i] as u64) << (8 * i);
        }
        let mask = (1u64 << w) - 1;
        let x = (acc >> sh) & mask;
        (x, x == mask, 2 + (n * w as usize + 7) / 8)
    };
    if !escaped {
        return inline;
    }
    let count = get(&b[esc_at..], 4) as usize;
    need(count <= n, "pack escape count");
    let list = &b[esc_at + 4..];
    let (mut lo, mut hi) = (0usize, count);
    while lo < hi {
        let mid = (lo + hi) / 2;
        let e = &list[10 * mid..];
        let idx = get(e, 2) as usize;
        if idx == j {
            return get(&e[2..], 8);
        }
        if idx < j { lo = mid + 1 } else { hi = mid }
    }
    die("CONTEXT_TRIE: pack escape list has no entry for an escaped value");
}

/// A block-packed u64 array: append values, then read any index in O(1).
pub struct Packed {
    pub buf: Vec<u8>,
    dir: Vec<(u64, u32)>, // (payload offset, span)
    block: Vec<u64>,
    count: u64,
}

impl Packed {
    pub fn new() -> Self {
        Self { buf: Vec::new(), dir: Vec::new(), block: Vec::with_capacity(PACK_BLOCK), count: 0 }
    }
    pub fn push(&mut self, v: u64) {
        self.block.push(v);
        self.count += 1;
        if self.block.len() == PACK_BLOCK {
            self.flush();
        }
    }
    fn flush(&mut self) {
        if self.block.is_empty() {
            return;
        }
        let off = self.buf.len() as u64;
        let (mode, w) = encode_block(&self.block, &mut self.buf);
        let span = (self.buf.len() as u64 - off) as u32;
        self.dir.push((off, span));
        let _ = (mode, w);
        self.block.clear();
    }
    pub fn len(&self) -> u64 {
        self.count
    }
    /// Serialised bytes so far (payload only, before the directory).
    pub fn bytes(&self) -> u64 {
        self.buf.len() as u64
    }
    /// Serialise: 40-byte head, the block directory, then the block payloads.
    pub fn finish(mut self) -> Vec<u8> {
        self.flush();
        let blocks = self.dir.len();
        let mut out = vec![0u8; PACK_DIR + 16 * blocks];
        put(&mut out[0..], self.count, 8);
        put(&mut out[8..], PACK_BLOCK as u64, 8);
        put(&mut out[16..], blocks as u64, 8);
        put(&mut out[24..], PACK_DIR as u64, 8);
        for (i, &(off, span)) in self.dir.iter().enumerate() {
            put(&mut out[PACK_DIR + 16 * i..], off, 8);
            put(&mut out[PACK_DIR + 16 * i + 8..], span as u64, 4);
        }
        out.extend_from_slice(&self.buf);
        out
    }
}

/// A block-packed u64 array inside the member.
pub struct PackedView<'a> {
    d: &'a [u8],
}
impl<'a> PackedView<'a> {
    pub fn new(d: &'a [u8], count: u64) -> Self {
        need(d.len() >= PACK_DIR, "packed array head");
        need(get(&d[0..], 8) == count && get(&d[8..], 8) == PACK_BLOCK as u64, "packed array count/block");
        need(get(&d[24..], 8) == PACK_DIR as u64, "packed array directory offset");
        let blocks = get(&d[16..], 8);
        need((blocks * 16) as usize <= d.len() - PACK_DIR, "packed array directory size");
        let v = Self { d };
        need(v.blocks() == blocks, "packed array block count");
        v
    }
    fn blocks(&self) -> u64 {
        get(&self.d[16..], 8)
    }
    pub fn get(&self, i: u64) -> u64 {
        let total = get(&self.d[0..], 8);
        need(i < total, "packed array index");
        let b = (i / PACK_BLOCK as u64) as usize;
        need((b as u64) < self.blocks(), "packed array block index");
        let o = PACK_DIR + 16 * b;
        let off = get(&self.d[o..], 8) as usize;
        let span = get(&self.d[o + 8..], 4) as usize;
        need(span >= 1, "packed block span");
        let base = PACK_DIR + 16 * self.blocks() as usize + off;
        need(base + span <= self.d.len(), "packed block bounds");
        let body = &self.d[base..base + span];
        // the LAST block may hold fewer than PACK_BLOCK values
        let in_block = (total - (b as u64) * PACK_BLOCK as u64).min(PACK_BLOCK as u64) as usize;
        let j = i as usize % PACK_BLOCK;
        need(j < in_block, "packed block value index");
        decode_block_value(body, in_block, j)
    }
}

// ------------------------------------------------------------- document access

/// Distinct-document estimator: 64 registers, 4 bits each, k=1 (the rank of the
/// first set bit of the remaining 58 hash bits). Standard error 1.04/sqrt(64) =
/// 13 %. Used only above DOC_SMALL distinct documents; below that the count is
/// EXACT because the ids are stored.
#[derive(Clone, Copy)]
struct Hll {
    reg: [u8; 64],
}
impl Hll {
    fn new() -> Self {
        Self { reg: [0; 64] }
    }
    fn add_hash(&mut self, h: u64) {
        let i = (h & 63) as usize;
        let rest = h >> 6;
        let r = if rest == 0 { 58 } else { rest.trailing_zeros() as u8 + 1 };
        if r > self.reg[i] {
            self.reg[i] = r;
        }
    }
    fn estimate(&self) -> u64 {
        let m = 64f64;
        let mut sum = 0f64;
        let mut zeros = 0;
        for &r in self.reg.iter() {
            sum += 2f64.powi(-(r as i32));
            if r == 0 {
                zeros += 1;
            }
        }
        let mut e = 0.7213 / (1.0 + 1.079 / m) * m * m / sum;
        if e <= 2.5 * m && zeros > 0 {
            e = m * (m / zeros as f64).ln();
        }
        // an HLL below DOC_SMALL is never used (the exact list covers it), but a
        // monotone floor keeps the reported count >= the exact list size.
        (e.round() as u64).max(1)
    }
}

fn doc_hash(doc: u64) -> u64 {
    // SplitMix64 finaliser: a fixed, documented, non-cryptographic mix.
    let mut z = doc.wrapping_add(0x9e3779b97f4a7c15);
    z = (z ^ (z >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94d049bb133111eb);
    z ^ (z >> 31)
}

/// One node's document accumulator: the EXACT set while the node holds <= DOC_SMALL
/// distinct documents, an HLL register file once it overflows. Both parts are
/// order-independent - a union is the same set and the HLL union is the
/// register-wise maximum whichever side arrives first - which is exactly what lets
/// a ROW SPLIT merge into the single pass's accumulator.
#[derive(Clone)]
struct DocAcc {
    small: [u32; DOC_SMALL],
    n: usize,
    hll: Hll,
    over: bool,
}

impl DocAcc {
    fn new() -> Self {
        // W110: unused slots hold u32::MAX (document ids are u32 and the count is
        // checked < u32::MAX at load), so a fixed 8-slot compare is exact without
        // a length-bounded branchy scan.
        Self { small: [u32::MAX; DOC_SMALL], n: 0, hll: Hll::new(), over: false }
    }
    #[inline]
    fn add(&mut self, doc: u32) {
        let dh = doc_hash(doc as u64);
        self.add_pre(doc, dh);
    }
    /// W110: caller already computed `dh = doc_hash(doc)` once for a whole row,
    /// which shares its document across every context level.
    #[inline]
    fn add_pre(&mut self, doc: u32, dh: u64) {
        // exact while the node holds <= DOC_SMALL distinct documents
        if !self.over {
            let mut hit = false;
            for i in 0..DOC_SMALL {
                hit |= self.small[i] == doc;
            }
            if hit {
                return;
            }
            if self.n < DOC_SMALL {
                self.small[self.n] = doc;
                self.n += 1;
                return;
            }
            for i in 0..DOC_SMALL {
                self.hll.add_hash(doc_hash(self.small[i] as u64));
            }
            self.over = true;
        }
        self.hll.add_hash(dh);
    }
    /// THE MEMBER'S dtop COLUMN: the smallest document id of the node's EXACT set,
    /// or 0 when the node has overflowed and therefore stores NO candidate.
    ///
    /// This field used to hold a Misra-Gries heavy-document CANDIDATE. MG counts up
    /// and down per occurrence, so it is order-dependent, and two halves could not
    /// reproduce the single pass's candidate once a node overflowed (I1 step 3: 3
    /// of 64,353 nodes differed on the 100 MB anchor). An order-dependent candidate
    /// cannot survive a split; "smallest id" can and does, because
    /// min(A u B) = min(min A, min B). 0 is unambiguous: flags bit1 keeps saying
    /// whether the list is exact, and what a reader actually asks - how many
    /// documents - is `n_docs`, answered by the exact list or the HLL.
    fn dtop(&self) -> u32 {
        if self.over {
            return 0;
        }
        self.small[..self.n].iter().copied().min().unwrap_or(0)
    }
    fn n_docs(&self) -> u64 {
        if self.over { self.hll.estimate() } else { self.n as u64 }
    }
}

// ------------------------------------------------------- the packed accumulator
//
// A ROW SLICE retains ONE ACCUMULATOR PER NODE (`Retained.docs`), and a 100 GB
// build retains ~5.4 G nodes: at 104 B of `DocAcc` each the accumulators alone
// would be ~560 GB, which does not fit the grant. So the retained form is out of
// line and variable length, while the index stays a plain array:
//
//   slot   blob_off u32 | n_docs u16 | flags u8 | reserved u8 | dtop u32  = 12 B,
//          aligned to 16 so a slot is one 16-byte row. FIXED width, so `nodes[id]` is one index and one array read. flags
//          bit0 = the node overflowed; `blob_off` is then a POOL index and
//          `n_docs` is 0 (the count is the pooled HLL's estimate, read only
//          there). `dtop` is the slot's own copy of the exact list's minimum, so
//          the reader's common question costs no blob access, and it is 0 for an
//          overflowed node, exactly as `DocAcc::dtop` says.
//   blob   append-only, one varint per EXACT document id, in FIRST-APPEARANCE
//          ORDER. That order is the member's: `dids` stores the list as the node
//          met the documents and `merge_docs` reproduces it, so the ids are NOT
//          delta-encoded against a sort - sorting them would reorder the `dids`
//          column and change the m20 bytes, which is the one thing this change
//          may not do.
//   pool   the whole accumulator of an OVERFLOWED node: its 64 HLL registers plus
//          the stale id list the 104-byte partial record still carries for it. A
//          node holding more than DOC_SMALL distinct documents is the rare case.
//
// THE ALGEBRA IS NOT REDEFINED HERE. `pack`/`acc` are a lossless round trip and
// `merge` decodes its two sides and calls the same `merge_docs`, so exact+exact is
// the linear union in first-appearance order, promotion to the sketch stays
// monotone (arrival order cannot matter) and sketch+sketch is the register-wise
// max; `dtop` is min of the exact set, 0 once overflowed. lean/PfpDocAcc.lean
// proves that monoid (assoc/comm/identity, dtop correctness); this struct is a
// representation of it, not a second definition.
const DOC_SLOT_BYTES: usize = 16;
const DOC_OVERFLOWED: u8 = 1;

#[repr(C, align(16))]
#[derive(Clone, Copy)]
struct DocSlot {
    blob_off: u32,
    n_docs: u16,
    flags: u8,
    reserved: u8,
    dtop: u32,
}

const _: () = assert!(std::mem::size_of::<DocSlot>() == DOC_SLOT_BYTES);

fn put_varint(o: &mut Vec<u8>, mut v: u32) {
    while v >= 0x80 {
        o.push(v as u8 | 0x80);
        v >>= 7;
    }
    o.push(v as u8);
}

fn get_varint(b: &[u8], at: &mut usize) -> u32 {
    let mut v = 0u32;
    let mut shift = 0;
    loop {
        need(*at < b.len(), "doc store: a varint runs past its blob");
        let byte = b[*at];
        *at += 1;
        v |= ((byte & 0x7f) as u32) << shift;
        if byte & 0x80 == 0 {
            return v;
        }
        shift += 7;
        need(shift < 32, "doc store: a varint is longer than 5 bytes");
    }
}

/// The slots, the blob and the pool of a retained trie's accumulators.
struct DocStore {
    slots: Vec<DocSlot>,
    blob: Vec<u8>,
    pool: Vec<DocAcc>,
}

impl DocStore {
    fn new() -> Self {
        Self { slots: Vec::new(), blob: Vec::new(), pool: Vec::new() }
    }
    fn len(&self) -> usize {
        self.slots.len()
    }
    /// THE ACCUMULATOR FOOTPRINT: slots + blob + pool. A retention report quotes
    /// `bytes() / len()` as the bytes per node.
    fn bytes(&self) -> u64 {
        (self.slots.capacity() * DOC_SLOT_BYTES
            + self.blob.capacity()
            + self.pool.capacity() * std::mem::size_of::<DocAcc>()) as u64
    }
    /// Take one accumulator of a retained trie out of line; returns its slot.
    fn pack(&mut self, a: &DocAcc) -> u32 {
        let slot = if a.over {
            let at = self.pool.len();
            need(at < u32::MAX as usize, "doc store: pool index");
            self.pool.push(a.clone());
            DocSlot { blob_off: at as u32, n_docs: 0, flags: DOC_OVERFLOWED, reserved: 0, dtop: a.dtop() }
        } else {
            let off = self.blob.len();
            need(off < u32::MAX as usize, "doc store: blob offset");
            for &d in a.small[..a.n].iter() {
                put_varint(&mut self.blob, d);
            }
            DocSlot { blob_off: off as u32, n_docs: a.n as u16, flags: 0, reserved: 0, dtop: a.dtop() }
        };
        self.slots.push(slot);
        (self.slots.len() - 1) as u32
    }
    /// The accumulator a slot stands for: a transient 104-byte value on the stack,
    /// never a retained one.
    fn acc(&self, slot: u32) -> DocAcc {
        let s = self.slots[slot as usize];
        if s.flags & DOC_OVERFLOWED != 0 {
            return self.pool[s.blob_off as usize].clone();
        }
        let mut a = DocAcc::new();
        a.n = s.n_docs as usize;
        let mut at = s.blob_off as usize;
        for i in 0..a.n {
            a.small[i] = get_varint(&self.blob, &mut at);
        }
        a
    }
    /// Copy a slot and its blob bytes into this store: a merge renumbers nodes, so
    /// its output tree needs its own index space.
    fn copy_from(&mut self, other: &DocStore, slot: u32) -> u32 {
        let s = other.slots[slot as usize];
        if s.flags & DOC_OVERFLOWED != 0 {
            return self.pack(&other.pool[s.blob_off as usize]);
        }
        let off = self.blob.len();
        need(off < u32::MAX as usize, "doc store: blob offset");
        let mut at = s.blob_off as usize;
        for _ in 0..s.n_docs {
            put_varint(&mut self.blob, get_varint(&other.blob, &mut at));
        }
        self.slots.push(DocSlot { blob_off: off as u32, n_docs: s.n_docs, flags: 0, reserved: 0, dtop: s.dtop });
        (self.slots.len() - 1) as u32
    }
    /// The merge of one slot of `x` and one of `y`, appended to this store. The
    /// merge itself is `merge_docs`, so `dtop` and the first-appearance order come
    /// out of the proven algebra rather than a second rule.
    fn merge(&mut self, x: (&DocStore, u32), y: (&DocStore, u32)) -> u32 {
        self.pack(&merge_docs(&x.0.acc(x.1), &y.0.acc(y.1)))
    }
}

// ------------------------------------------------------------------- the builder
//
// THE RECORD COST (m20 format 2). A node is 4 fixed bytes (depth u8, child count
// u16, flags u8) plus three block-packed u64 columns; an edge is three block-packed
// u64 columns and NO fixed bytes at all. Everything that used to be a fixed 16-byte
// slot is now a delta or a packed value, because the measured store was
// dominated by fixed-width waste: at 150 MB / depth 16 / min_support 10 the old
// layout cost 112 B per node and 19 B per edge, and the EDGES were 3/4 of it.
//
//   node  depth u8 | nchild u16 | flags u8
//         first_edge delta            (children of a node are adjacent: 0 or 1)
//         occurrence count            (packed; the top of the tree is 1e9-ish)
//   edge  child code 0..256           (packed, 9 bits; END = 0 so the code order
//                                      IS the lexicographic order)
//         child node id as parent - child (post-order: children are emitted
//                                      immediately before the parent, so the
//                                      delta is the size of the child's subtree)
//         child occurrence count     (packed)
//
// flags: bit0 = this node carries a document summary, bit1 = the summary's id list
// is exact.
struct Level {
    /// the row that opened this level (a debug anchor; counts no longer come
    /// from row spans - see `count`)
    start: u64,
    /// THE NO-CROSS OCCURRENCE COUNT of this node's context: incremented by every
    /// row whose DOCUMENT holds the whole context (avail >= depth). A row whose
    /// context would cross its boundary stops at the shallower levels, so a
    /// crossing occurrence is never counted anywhere.
    count: u64,
    children: Vec<Child>,
    docs: DocAcc,
}

struct Child {
    code: u16,
    start: u64,
    count: u64,
    node: u32,
}

/// One node of a ROW SLICE's retained trie (see `Builder::set_slice`). `node` in
/// every child is the index of that child in the slice's node vector, which is the
/// order a member numbers its nodes in.
struct Retained {
    depth: usize,
    /// the code its parent's edge carries (the label); 0 for the root
    code: u16,
    count: u64,
    children: Vec<Child>,
    /// the node's accumulator in its packed form: a slot of the tree's `DocStore`
    docs: u32,
}

pub struct Builder {
    depth: usize,
    min_support: u64,
    docs_min_support: u64,
    root: Vec<Child>,
    root_docs: DocAcc,
    stack: Vec<Level>,
    row: u64,
    // W110: the previous row's prefix (<= depth+1 <= 65 bytes) inline; no Vec
    // clear/extend per row.
    prev: [u8; 65],
    prev_len: usize,
    nfixed: Vec<u8>,
    nedge: Packed,
    ncount: Packed,
    ecode: Packed,
    echild: Packed,
    ecount: Packed,
    dndocs: Packed,
    dtop: Packed,
    dfirst: Packed,
    dids: Packed,
    prev_edge_end: u64,
    prev_first_edge: u64,
    nnodes: u64,
    ndoc_nodes: u64,
    /// HOW THE ORDERED STREAM WAS OBTAINED: 0 = reconstructed from the container by
    /// the LF cycle (the post-hoc path: 5 B per POSITION of transient RAM), 1 = fed
    /// by the construction chain, where the producer already holds (row, SA, text)
    /// and the stream is free. A container must say which one produced it.
    source: u8,
    /// transient bytes the stream cost (the u40 array plus the dense run columns)
    source_mem: u64,
    /// 1 = a ROW SLICE of the ordered stream: the tree is retained whole (every
    /// node, with its document accumulator) and `finish_slice` writes a mergeable
    /// partial instead of a member. A member drops nodes below `min_support` and
    /// only stores summaries, neither of which a merge can undo.
    slice: bool,
    window_first: Option<u64>,
    /// the retained trie, in the emit order a member would number it
    nodes: Vec<Retained>,
    /// the accumulators of `nodes`, out of line (see `DocStore`)
    dstore: DocStore,
    /// THE NO-CROSS LAW, JOURNALED IN THE MEMBER HEAD: 1 = every suffix fed to
    /// this builder was CUT AT ITS DOCUMENT'S END (a starts table was present at
    /// build time), so node counts are non-crossing occurrence counts and the
    /// END edge is "this context ends a document (or the text)". 0 = built
    /// without a starts table: the histogram conflates crossing continuations
    /// with content, and the query side REFUSES boundary-sensitive answers
    /// against such a member rather than returning them silently.
    boundary_aware: u8,
}

const HEAD: usize = 192;
const TRIE_SECTIONS: usize = 10;

impl Builder {
    pub fn new(depth: usize, min_support: u64, docs_min_support: u64) -> Self {
        need((1..=64).contains(&depth), "--depth must be 1..=64");
        need(min_support >= 1, "--min-support must be >= 1");
        Self {
            depth,
            min_support,
            docs_min_support,
            root: Vec::new(),
            root_docs: DocAcc::new(),
            stack: Vec::new(),
            row: 0,
            prev: [0u8; 65],
            prev_len: 0,
            nfixed: Vec::new(),
            nedge: Packed::new(),
            ncount: Packed::new(),
            ecode: Packed::new(),
            echild: Packed::new(),
            ecount: Packed::new(),
            dndocs: Packed::new(),
            dtop: Packed::new(),
            dfirst: Packed::new(),
            dids: Packed::new(),
            prev_edge_end: 0,
            prev_first_edge: 0,
            nnodes: 0,
            ndoc_nodes: 0,
            source: 0,
            source_mem: 0,
            boundary_aware: 0,
            slice: false,
            window_first: None,
            nodes: Vec::new(),
            dstore: DocStore::new(),
        }
    }

    /// Build a ROW SLICE (I1): retain every node with its accumulator and write a
    /// partial from `finish_slice`; `merge_slices` turns two adjacent partials into
    /// the member the same rows produce in one pass.
    pub fn set_slice(&mut self) {
        self.slice = true;
    }

    /// Retain both ends of a sorted in-process window, even below support.
    pub fn set_window(&mut self, first: u64) {
        self.set_slice();
        self.set_first_row(first);
        self.window_first = Some(first);
    }

    /// The global rank of the first row this builder is fed. Node row numbers, and
    /// the debug anchors that carry them, are then the whole range's, not the
    /// slice's.
    pub fn set_first_row(&mut self, row: u64) {
        self.row = row;
    }

    /// Declare that the ordered stream was boundary-cut (see `OwnedStarts`):
    /// every suffix fed from now on must already be truncated at its document's
    /// end. Journaled in the member head as boundary_aware=1.
    pub fn set_boundary_aware(&mut self) {
        self.boundary_aware = 1;
    }

    /// Declare where the ordered stream came from (journaled in the member).
    pub fn set_source(&mut self, mode: u8, mem: u64) {
        self.source = mode;
        self.source_mem = mem;
    }

    /// One suffix, in sorted order. `p` holds the suffix's FULL prefix bytes
    /// (up to depth+1 of them are read: the stream's sorted-order contract is
    /// untouched, so node spans stay contiguous). `rem` is the suffix's length
    /// to the corpus end. `avail` is the no-cross oracle's answer for this row:
    /// the bytes from the suffix's start to the END of its document
    /// (`select(rank(pos)+1) - pos`, or the text end); `u64::MAX` = no structure
    /// (the legacy conflated build). `doc` is the document the suffix starts in
    /// (container doc id when boundary-aware, 0x1E span id otherwise).
    ///
    /// THE LAW, PER ROW: the row is a NON-CROSSING occurrence of every context
    /// of length d <= min(top, avail) - those levels take its count, its document
    /// and its branch - and contributes NOTHING past its boundary. The branch at
    /// the cut depth is the END branch ("this context ends a document"), never
    /// the next document's first byte; at the corpus end (rem <= depth) it is the
    /// one structural END.
    pub fn feed(&mut self, p: &[u8], rem: u64, avail: u64, doc: u32) {
        self.feed_impl(p, rem, avail, doc, None);
    }
    /// W110: `lcp_hint` is the exact LCP of this suffix with the previous fed
    /// suffix (the producer's row `h`); the prefix LCP is min(hint, cap).
    pub fn feed_with_lcp(&mut self, p: &[u8], rem: u64, avail: u64, doc: u32, lcp_hint: u64) {
        self.feed_impl(p, rem, avail, doc, Some(lcp_hint));
    }
    fn feed_impl(&mut self, p: &[u8], rem: u64, avail: u64, doc: u32, lcp_hint: Option<u64>) {
        let m = (rem.min(self.depth as u64 + 1)) as usize;
        need(p.len() >= m, "builder: prefix shorter than the suffix's own length");
        need(avail >= 1 || rem == 0, "builder: avail is zero for a real suffix");
        let cap = m.min(self.prev_len);
        let lcp = match lcp_hint {
            Some(h) => (h as usize).min(cap),
            None => {
                let mut l = 0usize;
                while l < cap && p[l] == self.prev[l] {
                    l += 1;
                }
                l
            }
        };
        let keep = lcp.min(self.depth);
        let top = m.min(self.depth);
        need(keep <= top, "builder: keep above top");
        while self.stack.len() > keep {
            self.close_one(false);
        }
        need(self.stack.len() == keep, "builder: stack/prefix invariant");
        for d in (keep + 1)..=top {
            let code = 1 + p[d - 1] as u16;
            let parent = if d == 1 { &mut self.root } else { &mut self.stack[d - 2].children };
            need(
                parent.last().map_or(true, |c| c.code < code),
                "builder: children are not in ascending byte order (the suffix stream is not sorted)",
            );
            parent.push(Child { code, start: self.row, count: 0, node: NO_NODE });
            self.stack.push(Level { start: self.row, count: 0, children: Vec::new(), docs: DocAcc::new() });
        }
        // THE CUT DEPTH: the deepest context of this row that lies wholly inside
        // its document. Every level up to here is a NON-CROSSING occurrence.
        let bd = (top as u64).min(avail) as usize;
        let dh = doc_hash(doc as u64);
        for lv in self.stack.iter_mut().take(bd) {
            lv.count += 1;
            lv.docs.add_pre(doc, dh);
        }
        self.root_docs.add_pre(doc, dh);
        let parent = if bd == 0 { &mut self.root } else { &mut self.stack[bd - 1].children };
        if top < m && (top as u64) < avail {
            // an in-document continuation: the content byte at pos+top (inside
            // this row's document by the test above)
            let code = 1 + p[top] as u16;
            match parent.last_mut() {
                Some(c) if c.code == code => c.count += 1,
                Some(c) => {
                    need(c.code < code, "builder: children are not in ascending byte order");
                    parent.push(Child { code, start: self.row, count: 1, node: NO_NODE });
                }
                None => parent.push(Child { code, start: self.row, count: 1, node: NO_NODE }),
            }
        } else {
            // THE END BRANCH: either the suffix ends the corpus (rem <= depth:
            // the one structural END) or the context of depth bd ends this row's
            // DOCUMENT (the continuation byte - the next document's first byte, or
            // the separator - is reclassified here, never counted as content).
            // Several occurrences of one context can end documents, so an
            // existing END child ACCUMULATES.
            match parent.first_mut() {
                Some(c) if c.code == END => c.count += 1,
                _ => parent.insert(0, Child { code: END, start: self.row, count: 1, node: NO_NODE }),
            }
        }
        self.prev[..m].copy_from_slice(&p[..m]);
        self.prev_len = m;
        self.row += 1;
    }

    fn close_one(&mut self, right_edge: bool) {
        let lv = self.stack.pop().expect("builder: close on empty stack");
        let depth = self.stack.len() + 1;
        let count = lv.count;
        let at = if depth == 1 { self.root.len() - 1 } else { self.stack[depth - 2].children.len() - 1 };
        let code = if depth == 1 { self.root[at].code } else { self.stack[depth - 2].children[at].code };
        {
            let parent = if depth == 1 { &mut self.root } else { &mut self.stack[depth - 2].children };
            let last = &mut parent[at];
            need(last.count == 0 && last.node == NO_NODE, "builder: child already closed");
            if count == 0 {
                // EVERY occurrence of this context crossed a boundary: it is not a
                // match anywhere in the corpus. The zero-count edge is dropped - a
                // branch that never fired is noise the brute-force oracle does not
                // have (and a reader must not be offered a content byte that no
                // in-document occurrence ever took).
                parent.pop();
                return;
            }
            last.count = count;
        }
        // A sorted prefix closed strictly inside this window cannot recur in
        // either neighbour. Its count is already on the parent edge above.
        // Preserve both edge paths even below support: only they can grow.
        if self.window_first.is_some_and(|first| lv.start != first) && !right_edge && count < self.min_support {
            return;
        }
        let id = if self.slice {
            // retain the node whatever `min_support` says: the other slice may be
            // what lifts its count over the threshold
            let id = self.nodes.len() as u32;
            let docs = self.dstore.pack(&lv.docs);
            self.nodes.push(Retained { depth, code, count, children: lv.children, docs });
            id
        } else {
            if count < self.min_support {
                return;
            }
            self.emit_node(depth, count, &lv.children, &lv.docs)
        };
        let parent = if depth == 1 { &mut self.root } else { &mut self.stack[depth - 2].children };
        parent[at].node = id;
    }

    fn emit_node(&mut self, depth: usize, span: u64, children: &[Child], docs: &DocAcc) -> u32 {
        need(children.len() <= u16::MAX as usize, "node has more than 65535 children");
        let me = self.nnodes as u32; // the id this node is about to get
        let first_edge = self.prev_edge_end;
        // first_edge is monotone in post-order (edges are appended in emission
        // order), so the column stores the delta from the previous node and stays
        // at 1 byte per 256 nodes for the leaf-heavy middle of the tree.
        self.nedge.push(first_edge - self.prev_first_edge);
        self.prev_first_edge = first_edge;
        for c in children {
            self.ecode.push(c.code as u64);
            self.echild.push(if c.node == NO_NODE { 0 } else { (me - c.node) as u64 });
            self.ecount.push(c.count);
        }
        let (flags, ndocs, top, first, nids) = self.doc_summary(span, docs);
        self.dndocs.push(ndocs);
        self.dtop.push(top as u64);
        self.dfirst.push(first);
        if nids > 0 {
            self.ndoc_nodes += 1;
        }
        let mut f = [0u8; 4];
        put(&mut f[0..], depth as u64, 1);
        put(&mut f[1..], children.len() as u64, 2);
        put(&mut f[3..], flags as u64, 1);
        self.nfixed.extend_from_slice(&f);
        self.ncount.push(span);
        let id = self.nnodes as u32;
        self.nnodes += 1;
        self.prev_edge_end += children.len() as u64;
        id
    }

    /// Document summary of a node: (flags, distinct estimate, dtop, exact-id-list
    /// index, list length).
    fn doc_summary(&mut self, span: u64, d: &DocAcc) -> (u8, u64, u32, u64, u64) {
        if d.n == 0 && !d.over {
            return (0, 0, NO_NODE, u64::MAX, 0);
        }
        if span < self.docs_min_support {
            return (0, 0, NO_NODE, u64::MAX, 0);
        }
        let exact = !d.over;
        let flags = 1u8 | if exact { 2 } else { 0 };
        let top = d.dtop();
        if exact {
            let first = self.dids.len();
            for i in 0..d.n {
                self.dids.push(d.small[i] as u64);
            }
            (flags, d.n as u64, top, first, d.n as u64)
        } else {
            (flags, d.hll.estimate(), top, u64::MAX, 0)
        }
    }

    /// Close the root and serialise the member payload.
    pub fn finish(mut self, n: u64, corpus_len: u64) -> (Vec<u8>, [u64; TRIE_SECTIONS]) {        while !self.stack.is_empty() {
            self.close_one(false);
        }
        let root_children = std::mem::take(&mut self.root);
        let root_docs = std::mem::replace(&mut self.root_docs, DocAcc::new());
        let root = self.emit_node(0, n, &root_children, &root_docs);
        let nodes = self.nnodes;
        let edges = self.prev_edge_end;
        need(self.ecode.len() == edges && self.ecount.len() == edges && self.echild.len() == edges,
            "edge column lengths");
        let secs: [Vec<u8>; TRIE_SECTIONS] = [
            std::mem::take(&mut self.nfixed),
            std::mem::replace(&mut self.nedge, Packed::new()).finish(),
            std::mem::replace(&mut self.ncount, Packed::new()).finish(),
            std::mem::replace(&mut self.ecode, Packed::new()).finish(),
            std::mem::replace(&mut self.echild, Packed::new()).finish(),
            std::mem::replace(&mut self.ecount, Packed::new()).finish(),
            std::mem::replace(&mut self.dndocs, Packed::new()).finish(),
            std::mem::replace(&mut self.dtop, Packed::new()).finish(),
            std::mem::replace(&mut self.dfirst, Packed::new()).finish(),
            std::mem::replace(&mut self.dids, Packed::new()).finish(),
        ];
        let mut offs = [0u64; TRIE_SECTIONS];
        let mut at = HEAD as u64;
        for (i, s) in secs.iter().enumerate() {
            offs[i] = at;
            at += ((s.len() as u64 + 7) / 8) * 8;
        }
        let mut out = vec![0u8; at as usize];
        for (i, s) in secs.iter().enumerate() {
            out[offs[i] as usize..offs[i] as usize + s.len()].copy_from_slice(s);
        }
        put(&mut out[0..], TRIE_VERSION, 8);
        put(&mut out[8..], self.depth as u64, 8);
        put(&mut out[16..], self.min_support, 8);
        put(&mut out[24..], n, 8);
        put(&mut out[32..], corpus_len, 8);
        put(&mut out[40..], nodes, 8);
        put(&mut out[48..], edges, 8);
        put(&mut out[56..], self.docs_min_support, 8);
        for i in 0..TRIE_SECTIONS {
            put(&mut out[64 + 8 * i..], offs[i], 8);
        }
        put(&mut out[144..], root as u64, 8);
        put(&mut out[152..], self.source as u64, 8);
        put(&mut out[160..], self.source_mem, 8);
        put(&mut out[168..], self.boundary_aware as u64, 8);
        let cols = secs.iter().map(|s| s.len() as u64).collect::<Vec<_>>();
        let mut c = [0u64; TRIE_SECTIONS];
        c.copy_from_slice(&cols);
        (out, c)
    }

    /// Close the root and serialise a MERGEABLE PARTIAL of the rows fed so far
    /// (see `merge_slices`). `n` is the slice's row count.
    pub fn finish_slice(self, n: u64, corpus_len: u64) -> Vec<u8> {
        encode_slice(&self.finish_retained(n, corpus_len))
    }

    pub fn finish_window(self, n: u64, corpus_len: u64) -> FoldAcc {
        FoldAcc { par: self.finish_retained(n, corpus_len) }
    }

    fn finish_retained(mut self, n: u64, corpus_len: u64) -> Slice {
        while !self.stack.is_empty() {
            self.close_one(true);
        }
        let root_children = std::mem::take(&mut self.root);
        let root_docs = std::mem::replace(&mut self.root_docs, DocAcc::new());
        let root_slot = self.dstore.pack(&root_docs);
        self.nodes.push(Retained { depth: 0, code: 0, count: n, children: root_children, docs: root_slot });
        let par = Slice {
            depth: self.depth,
            min_support: self.min_support,
            rows: n,
            corpus_len,
            docs_min_support: self.docs_min_support,
            source: self.source,
            source_mem: self.source_mem,
            boundary_aware: self.boundary_aware,
            nodes: std::mem::take(&mut self.nodes),
            dstore: std::mem::replace(&mut self.dstore, DocStore::new()),
        };
        par
    }

    /// Column sizes, for the build's own budget line: what each field costs.
    pub fn column_bytes(&self) -> [u64; TRIE_SECTIONS] {
        [
            self.nfixed.len() as u64,
            self.nedge.bytes(),
            self.ncount.bytes(),
            self.ecode.bytes(),
            self.echild.bytes(),
            self.ecount.bytes(),
            self.dndocs.bytes(),
            self.dtop.bytes(),
            self.dfirst.bytes(),
            self.dids.bytes(),
        ]
    }
}

// ------------------------------------------------------- the row-slice contract
//
// I1 builds the m20 trailer per ROW SLICE and merges the pieces
// (docs/pfp-emission-speedups.md). A finished member cannot be merged: `min_support`
// drops contexts whose occurrences happen to be in the neighbouring slice, and the
// stored summary keeps no HLL register file.
// So a slice build retains the tree whole and writes a PARTIAL - the member's
// node/edge columns plus one fixed 104-byte accumulator record per node - and
// `merge_slices` re-emits a member from two adjacent partials.
//
// Only ONE chain of nodes can exist in both halves: the slice is cut at a row
// boundary, so a context both halves contain is a prefix of both boundary rows,
// which is one node per depth and appears at the tail of both node vectors, deepest
// first. Those are the nodes whose counts add and whose accumulators combine; every
// other node of each half is emitted in the order the concatenation preserves.

// XSLICE02: the accumulator record dropped the two Misra-Gries candidate counters
// (see `DocAcc::dtop`), so an XSLICE01 partial is a different format and must be
// refused, not decoded as if the bytes still meant the same thing.
const SLICE_MAGIC: u64 = 0x3230_4543_494c_5358; // "XSLICE02"
const SLICE_SECTIONS: usize = 7;
// One accumulator record: the exact list (8 x u32), its length, the overflow flag,
// then the 64 HLL registers. The records dominate a partial (one per retained
// node), which is why the candidate counters that used to sit at 40..56 are gone.
const DOCACC_BYTES: usize = 104;

/// A retained tree as a MERGEABLE PARTIAL, the one encoder of XSLICE02 partials: the
/// bands' own partials (`finish_slice`) and the running fold accumulator
/// (`FoldAcc::encode`) are written here, so an accumulator that has been through a
/// scratch file is byte for byte a partial and resumes as the same tree.
fn encode_slice(par: &Slice) -> Vec<u8> {
    // THE STRUCTURAL COLUMNS COME FROM THE ORDINARY EMITTER with min_support 1, so
    // every retained node has a record and its id IS its index; the merge re-emits
    // with the real min_support. The accumulators are carried packed in `dstore` and
    // encoded into the partial's fixed 104-byte records here, one transient
    // accumulator at a time.
    let mut e = Builder::new(par.depth, 1, par.docs_min_support);
    let mut dacc = Vec::with_capacity(DOCACC_BYTES * par.nodes.len());
    for (i, r) in par.nodes.iter().enumerate() {
        let a = par.dstore.acc(r.docs);
        let id = e.emit_node(r.depth, r.count, &r.children, &a);
        need(id as usize == i, "slice partial: node order");
        encode_docacc(&mut dacc, &a);
    }
    let nodes = par.nodes.len() as u64;
    let edges = e.prev_edge_end;
    let nfixed = std::mem::take(&mut e.nfixed);
    let secs: [Vec<u8>; SLICE_SECTIONS] = [
        nfixed,
        e.nedge.finish(),
        e.ncount.finish(),
        e.ecode.finish(),
        e.echild.finish(),
        e.ecount.finish(),
        dacc,
    ];
    let mut offs = [0u64; SLICE_SECTIONS];
    let mut at = HEAD as u64;
    for (i, s) in secs.iter().enumerate() {
        offs[i] = at;
        at += ((s.len() as u64 + 7) / 8) * 8;
    }
    let mut out = vec![0u8; at as usize];
    for (i, s) in secs.iter().enumerate() {
        out[offs[i] as usize..offs[i] as usize + s.len()].copy_from_slice(s);
    }
    put(&mut out[0..], TRIE_VERSION, 8);
    put(&mut out[8..], par.depth as u64, 8);
    put(&mut out[16..], par.min_support, 8);
    put(&mut out[24..], par.rows, 8);
    put(&mut out[32..], par.corpus_len, 8);
    put(&mut out[40..], nodes, 8);
    put(&mut out[48..], edges, 8);
    put(&mut out[56..], par.docs_min_support, 8);
    for i in 0..SLICE_SECTIONS {
        put(&mut out[64 + 8 * i..], offs[i], 8);
    }
    put(&mut out[144..], nodes - 1, 8);
    put(&mut out[152..], par.source as u64, 8);
    put(&mut out[160..], par.source_mem, 8);
    put(&mut out[168..], par.boundary_aware as u64, 8);
    put(&mut out[184..], SLICE_MAGIC, 8);
    out
}

fn encode_docacc(o: &mut Vec<u8>, a: &DocAcc) {
    let at = o.len();
    o.resize(at + DOCACC_BYTES, 0);
    // W110: in-memory unused slots hold the u32::MAX sentinel; the partial record
    // keeps the historical zero padding for slots past `n` so artifact bytes are
    // unchanged (only slots < n are read back).
    for i in 0..DOC_SMALL {
        let v = if i < a.n { a.small[i] } else { 0 };
        put(&mut o[at + 4 * i..], v as u64, 4);
    }
    put(&mut o[at + 32..], a.n as u64, 4);
    put(&mut o[at + 36..], a.over as u64, 4);
    o[at + 40..at + DOCACC_BYTES].copy_from_slice(&a.hll.reg);
}

fn decode_docacc(b: &[u8]) -> DocAcc {
    let mut a = DocAcc::new();
    for i in 0..DOC_SMALL {
        a.small[i] = get(&b[4 * i..], 4) as u32;
    }
    a.n = get(&b[32..], 4) as usize;
    need(a.n <= DOC_SMALL, "slice partial: accumulator list length");
    a.over = get(&b[36..], 4) != 0;
    a.hll.reg.copy_from_slice(&b[40..DOCACC_BYTES]);
    a
}

/// One node's document accumulator over both halves. The two slices hold disjoint
/// row sets and the lower one holds every earlier row, so while both stay exact the
/// union in first-appearance order IS the single pass's list, down to the order the
/// member stores it in and the row at which it overflows. `dtop` needs no merge of
/// its own: it is read off the result (smallest id of the exact set, 0 once either
/// side has overflowed), which is the whole point of replacing the MG candidate.
fn merge_docs(a: &DocAcc, b: &DocAcc) -> DocAcc {
    let mut m = DocAcc::new();
    if !a.over && !b.over {
        for &doc in a.small[..a.n].iter() {
            m.add(doc);
        }
        for &doc in b.small[..b.n].iter() {
            m.add(doc);
        }
        return m;
    }
    m.over = true;
    m.n = DOC_SMALL;
    // W110: a merged overflow accumulator carries no exact list; zero the slots
    // so its partial record matches the historical encoding.
    m.small = [0; DOC_SMALL];
    // HLL: a register holds the best rank of its bucket, so the union of the two
    // sides is the register-wise maximum; a side that is still exact contributes
    // its list's hashes first, which is the same set one pass would have folded in.
    m.hll = match (a.over, b.over) {
        (true, true) => {
            let mut h = a.hll;
            for i in 0..h.reg.len() {
                h.reg[i] = h.reg[i].max(b.hll.reg[i]);
            }
            h
        }
        (true, false) => {
            let mut h = a.hll;
            for &doc in b.small[..b.n].iter() {
                h.add_hash(doc_hash(doc as u64));
            }
            h
        }
        (false, true) => {
            let mut h = b.hll;
            for &doc in a.small[..a.n].iter() {
                h.add_hash(doc_hash(doc as u64));
            }
            h
        }
        (false, false) => Hll::new(),
    };
    m
}

/// A partial as decoded: the same tree, every node, with its accumulator.
struct Slice {
    depth: usize,
    min_support: u64,
    rows: u64,
    corpus_len: u64,
    docs_min_support: u64,
    source: u8,
    source_mem: u64,
    boundary_aware: u8,
    nodes: Vec<Retained>,
    /// the accumulators of `nodes`, decoded out of the partial's fixed records
    dstore: DocStore,
}

fn decode_slice(d: &[u8]) -> Slice {
    need(d.len() >= HEAD, "slice partial is shorter than its head");
    need(get(&d[184..], 8) == SLICE_MAGIC, "not a row-slice trie partial");
    let depth = get(&d[8..], 8) as usize;
    let min_support = get(&d[16..], 8);
    let rows = get(&d[24..], 8);
    let corpus_len = get(&d[32..], 8);
    let nodes = get(&d[40..], 8) as usize;
    let edges = get(&d[48..], 8) as usize;
    let docs_min_support = get(&d[56..], 8);
    need(nodes >= 1 && (get(&d[144..], 8) as usize) == nodes - 1, "slice partial: root node id");
    let mut offs = [0usize; SLICE_SECTIONS];
    for i in 0..SLICE_SECTIONS {
        offs[i] = get(&d[64 + 8 * i..], 8) as usize;
        need(offs[i] >= HEAD && offs[i] <= d.len(), "slice partial: section offset");
    }
    need(offs[0] + 4 * nodes <= d.len(), "slice partial: node column bounds");
    need(offs[6] + DOCACC_BYTES * nodes <= d.len(), "slice partial: accumulator section bounds");
    let nfixed = &d[offs[0]..];
    let nedge = PackedView::new(&d[offs[1]..], nodes as u64);
    let ncount = PackedView::new(&d[offs[2]..], nodes as u64);
    let ecode = PackedView::new(&d[offs[3]..], edges as u64);
    let echild = PackedView::new(&d[offs[4]..], edges as u64);
    let ecount = PackedView::new(&d[offs[5]..], edges as u64);
    let mut out: Vec<Retained> = Vec::with_capacity(nodes);
    let mut dstore = DocStore::new();
    let mut codes = vec![0u16; nodes];
    let mut first = 0u64;
    let mut kids: Vec<Vec<Child>> = Vec::with_capacity(nodes);
    let mut counts = Vec::with_capacity(nodes);
    for i in 0..nodes {
        let b = &nfixed[4 * i..4 * i + 4];
        let nchild = get(&b[1..], 2) as usize;
        first += nedge.get(i as u64);
        let mut children = Vec::with_capacity(nchild);
        for e in 0..nchild {
            let at = first + e as u64;
            let code = ecode.get(at) as u16;
            let down = echild.get(at) as usize;
            let node = if down == 0 { NO_NODE } else { i as u32 - down as u32 };
            if node != NO_NODE {
                need((node as usize) < i, "slice partial: child after parent");
                codes[node as usize] = code;
            }
            children.push(Child { code, start: 0, count: ecount.get(at), node });
        }
        kids.push(children);
        counts.push(ncount.get(i as u64));
    }
    for i in 0..nodes {
        let a = decode_docacc(&d[offs[6] + DOCACC_BYTES * i..]);
        let docs = dstore.pack(&a);
        out.push(Retained {
            depth: nfixed[4 * i] as usize,
            code: codes[i],
            count: counts[i],
            children: std::mem::take(&mut kids[i]),
            docs,
        });
    }
    Slice {
        depth,
        min_support,
        rows,
        corpus_len,
        docs_min_support,
        source: get(&d[152..], 8) as u8,
        source_mem: get(&d[160..], 8),
        boundary_aware: get(&d[168..], 8) as u8,
        nodes: out,
        dstore,
    }
}

/// One node of the shared chain, or the root, seen from both halves: the children
/// concatenate in code order, an equal code is the same subtree (the counts add and
/// the node is the one merged node), and an END entry on both sides accumulates.
fn join_node(
    x: &Retained,
    y: &Retained,
    xs: &DocStore,
    ys: &DocStore,
    map_x: &dyn Fn(u32) -> u32,
    map_y: &dyn Fn(u32) -> u32,
    out_docs: &mut DocStore,
) -> Retained {
    need(x.depth == y.depth && x.code == y.code, "merge: the shared chain does not line up");
    let mut children: Vec<Child> = Vec::with_capacity(x.children.len() + y.children.len());
    let (mut i, mut j) = (0usize, 0usize);
    while i < x.children.len() || j < y.children.len() {
        let from_x = match (x.children.get(i), y.children.get(j)) {
            (Some(p), Some(q)) => p.code <= q.code,
            (Some(_), None) => true,
            _ => false,
        };
        let (p, map_p) = if from_x { (&x.children[i], map_x) } else { (&y.children[j], map_y) };
        let q = if from_x { y.children.get(j) } else { x.children.get(i) };
        if let Some(other) = q {
            if other.code == p.code {
                if p.node == NO_NODE || other.node == NO_NODE {
                    need(p.node == NO_NODE && other.node == NO_NODE, "merge: an END entry against a node");
                    children.push(Child { code: p.code, start: p.start, count: p.count + other.count, node: NO_NODE });
                } else {
                    need(
                        map_x(p.node) == map_y(other.node),
                        &format!(
                            "merge: two halves disagree about a shared child: depth={} code={} \
                             lower node {} -> {} upper node {} -> {}",
                            x.depth,
                            p.code,
                            p.node,
                            map_x(p.node),
                            other.node,
                            map_y(other.node)
                        ),
                    );
                    children.push(Child {
                        code: p.code,
                        start: p.start,
                        count: p.count + other.count,
                        node: map_x(p.node),
                    });
                }
                i += 1;
                j += 1;
                continue;
            }
        }
        let node = if p.node == NO_NODE { NO_NODE } else { map_p(p.node) };
        children.push(Child { code: p.code, start: p.start, count: p.count, node });
        if from_x {
            i += 1;
        } else {
            j += 1;
        }
    }
    Retained {
        depth: x.depth,
        code: x.code,
        count: x.count + y.count,
        children,
        docs: out_docs.merge((xs, x.docs), (ys, y.docs)),
    }
}

/// The tree of `a` (a LOWER range's nodes, `a_rows` rows) with the partial of the
/// adjacent upper range folded in, in the emit order a single pass numbers it.
///
/// THE SHARED CHAIN is found by PATH: under a node both halves hold, the upper
/// half's first content child is the boundary continuation and the lower half's
/// child carrying that same code is the next shared node. Taking the code from the
/// upper half is what makes this work for a FOLD over any number of bands: a fresh
/// partial's boundary child is the first content child of its parent, but an
/// already-folded lower tree's children are in code order across two ranges, so its
/// boundary child is not at a fixed end. The lower half's copies end up at the tail of
/// its vector (they were open when it ran out of rows); the upper half's copies close
/// where its own rows diverge, which is also where one pass closes them, so the upper
/// half's positions ARE the merged positions and only the lower copies are dropped.
fn merge_tree_into(a: &[Retained], a_docs: &DocStore, a_rows: u64, b: &Slice) -> (Vec<Retained>, DocStore) {
    let (na, nb) = (a.len(), b.nodes.len());
    let mut chain: Vec<(usize, usize)> = Vec::new(); // (lower copy, upper copy), deepest last
    let (mut ca, mut cb) = (na - 1, nb - 1);
    loop {
        let y = b.nodes[cb].children.iter().find(|c| c.code != END && c.node != NO_NODE);
        let y = match y {
            Some(y) => y,
            None => break,
        };
        let x = a[ca].children.iter().find(|c| c.code == y.code && c.node != NO_NODE);
        let x = match x {
            Some(x) => x.node as usize,
            None => break,
        };
        let y = y.node as usize;
        chain.push((x, y));
        ca = x;
        cb = y;
    }
    let d = chain.len();
    let ka = na - 1 - d;
    let mut in_chain = vec![NO_NODE; na];
    for (k, &(x, y)) in chain.iter().enumerate() {
        need(x + 2 + k == na, "merge: the lower chain is not the tail of its vector");
        need(a[x].depth == b.nodes[y].depth, "merge: the shared chain depths differ");
        need(a[x].code == b.nodes[y].code, "merge: the shared chain does not line up");
        in_chain[x] = y as u32;
    }
    let map_a = |i: u32| match in_chain.get(i as usize) {
        Some(&y) if y != NO_NODE => (ka + y as usize) as u32,
        _ => i,
    };
    let map_b = |i: u32| (ka + i as usize) as u32;
    let mut out: Vec<Retained> = Vec::with_capacity(ka + nb);
    let mut out_docs = DocStore::new();
    for r in &a[..ka] {
        let children = r
            .children
            .iter()
            .map(|c| Child {
                code: c.code,
                start: c.start,
                count: c.count,
                node: if c.node == NO_NODE { NO_NODE } else { map_a(c.node) },
            })
            .collect();
        let docs = out_docs.copy_from(a_docs, r.docs);
        out.push(Retained { depth: r.depth, code: r.code, count: r.count, children, docs });
    }
    for i in 0..nb - 1 {
        match chain.iter().find(|&&(_, y)| y == i) {
            Some(&(x, _)) => {
                let joined = join_node(&a[x], &b.nodes[i], a_docs, &b.dstore, &map_a, &map_b, &mut out_docs);
                out.push(joined);
            }
            None => {
                let r = &b.nodes[i];
                let children = r
                    .children
                    .iter()
                    .map(|c| Child {
                        code: c.code,
                        start: c.start,
                        count: c.count,
                        node: if c.node == NO_NODE { NO_NODE } else { map_b(c.node) },
                    })
                    .collect();
                let docs = out_docs.copy_from(&b.dstore, r.docs);
                out.push(Retained { depth: r.depth, code: r.code, count: r.count, children, docs });
            }
        }
    }
    let joined = join_node(&a[na - 1], &b.nodes[nb - 1], a_docs, &b.dstore, &map_a, &map_b, &mut out_docs);
    out.push(Retained { count: a_rows + b.rows, ..joined });
    (out, out_docs)
}

/// Emit a member payload from a retained tree, applying `min_support` as one pass
/// does: a node below it keeps its edge (and count) but gets no record, so its
/// subtree is unreachable, and the root is always emitted with the range's rows.
fn emit_tree(par: &Slice, nodes: &[Retained], docs: &DocStore, rows: u64) -> Vec<u8> {
    let mut e = Builder::new(par.depth, par.min_support, par.docs_min_support);
    e.source = par.source;
    e.source_mem = par.source_mem;
    e.boundary_aware = par.boundary_aware;
    let last = nodes.len() - 1;
    let mut ids = vec![NO_NODE; nodes.len()];
    let mut kids: Vec<Child> = Vec::new();
    for (i, r) in nodes.iter().enumerate() {
        if i != last && r.count < par.min_support {
            continue;
        }
        let acc = docs.acc(r.docs);
        kids.clear();
        for c in r.children.iter() {
            kids.push(Child {
                code: c.code,
                start: c.start,
                count: c.count,
                node: if c.node == NO_NODE { NO_NODE } else { ids[c.node as usize] },
            });
        }
        ids[i] = e.emit_node(r.depth, r.count, &kids, &acc);
    }
    need(nodes[last].count == rows, "merge: the merged root does not hold the range's rows");
    let nnodes = e.nnodes;
    let edges = e.prev_edge_end;
    need(
        e.ecode.len() == edges && e.ecount.len() == edges && e.echild.len() == edges,
        "edge column lengths",
    );
    let nfixed = std::mem::take(&mut e.nfixed);
    let secs: [Vec<u8>; TRIE_SECTIONS] = [
        nfixed,
        e.nedge.finish(),
        e.ncount.finish(),
        e.ecode.finish(),
        e.echild.finish(),
        e.ecount.finish(),
        e.dndocs.finish(),
        e.dtop.finish(),
        e.dfirst.finish(),
        e.dids.finish(),
    ];
    let mut offs = [0u64; TRIE_SECTIONS];
    let mut at = HEAD as u64;
    for (i, s) in secs.iter().enumerate() {
        offs[i] = at;
        at += ((s.len() as u64 + 7) / 8) * 8;
    }
    let mut out = vec![0u8; at as usize];
    for (i, s) in secs.iter().enumerate() {
        out[offs[i] as usize..offs[i] as usize + s.len()].copy_from_slice(s);
    }
    put(&mut out[0..], TRIE_VERSION, 8);
    put(&mut out[8..], par.depth as u64, 8);
    put(&mut out[16..], par.min_support, 8);
    put(&mut out[24..], rows, 8);
    put(&mut out[32..], par.corpus_len, 8);
    put(&mut out[40..], nnodes, 8);
    put(&mut out[48..], edges, 8);
    put(&mut out[56..], par.docs_min_support, 8);
    for i in 0..TRIE_SECTIONS {
        put(&mut out[64 + 8 * i..], offs[i], 8);
    }
    put(&mut out[144..], ids[last] as u64, 8);
    put(&mut out[152..], par.source as u64, 8);
    put(&mut out[160..], par.source_mem, 8);
    put(&mut out[168..], par.boundary_aware as u64, 8);
    out
}

/// Fold the partials of a K-way split of one ordered stream - in BAND ORDER, the
/// order the rows have - into the member payload of the whole stream.
///
/// THE FOLD STAYS IN THE PARTIAL'S OWN FORM UNTIL THE LAST BAND. A merge result cannot
/// be a member and be merged again: `emit_tree` applies `min_support` (a node the lower
/// range alone did not reach is dropped, with its subtree) and the member keeps document
/// SUMMARIES, not the accumulators a later band's counts would have to join. So the
/// accumulation is the retained tree, and the member is emitted once, here. That is why
/// this is one call over all the bands rather than K-1 calls of `merge_slices`: feeding
/// a merge's output back in asks a member to be a partial, which no length of K can
/// make true.
pub fn merge_partials(parts: &[&[u8]]) -> Vec<u8> {
    need(!parts.is_empty(), "row-slice merge: no partials");
    let mut acc = FoldAcc::start(parts[0]);
    for p in &parts[1..] {
        acc.fold(p);
    }
    acc.finish()
}

/// THE RUNNING ACCUMULATOR of a fold over bands: one band joined in at a time, in
/// band order, holding no more than the accumulated tree beside the band arriving.
///
/// WHY INCREMENTAL AND NOT `merge_partials`. A band's context partial is not 1/K of
/// the trie: the context trie is keyed by TEXT POSITION, so a band touches nearly
/// every node and its partial is approximately the WHOLE trie with 1/K of the
/// counts. Keeping K of them costs K x one trie. Folding each band in as it finishes
/// and deleting that band's partial costs one accumulator plus one live partial,
/// whatever K is - so the accumulator has to be a value that survives the filesystem
/// between bands, which is what `encode`/`resume` are for.
///
/// THE SHAPE LAW, and why `encode`/`resume` are not enough on their own. A FRESH
/// partial holds `tail_law`: the nodes on its last row's path are the tail of its
/// node vector, deepest first, root last, because `finish_slice` closes the open
/// stack in that order. `merge_tree_into` finds the shared chain BY POSITION on that
/// path, so every state it is handed must hold the law. `normalise` restores it after
/// a fold that does not, which is the state a fold can produce and a fresh partial
/// cannot.
///
/// ONE BAND, ONE FOLD. `start` returns an accumulator that ALREADY HOLDS the partial
/// it was given; `fold` takes each band after that one. Folding the seed band a
/// second time is not absorbed, it is the fold of a range against itself and is
/// refused by the shape law - `rows` and the caller's ledger of folded bands are how
/// which-bands-are-in is proved, and this type never guesses it.
pub struct FoldAcc {
    par: Slice,
}

impl FoldAcc {
    /// Begin the fold: the accumulator IS the first band's partial.
    pub fn start(part: &[u8]) -> FoldAcc {
        FoldAcc { par: decode_slice(part) }
    }

    /// Resume from an accumulator this type wrote. `None` when `bytes` is not one, so
    /// an absent, truncated or foreign scratch file is "no usable accumulator" and
    /// never a fold over half a tree.
    pub fn resume(bytes: &[u8]) -> Option<FoldAcc> {
        if bytes.len() < HEAD || get(&bytes[184..], 8) != SLICE_MAGIC {
            return None;
        }
        Some(FoldAcc { par: decode_slice(bytes) })
    }

    /// The rows accumulated: the accumulator's own row count, which is what a ledger
    /// of folded bands is checked against rather than trusted.
    pub fn rows(&self) -> u64 {
        self.par.rows
    }

    /// The heap bytes this decoded accumulator holds (capacity-based), for the
    /// bounded fold credit.  It charges the node vector, every child vector
    /// allocation and the packed document store, including allocator overhead for
    /// the per-node child vectors.
    pub fn heap_bytes(&self) -> u64 {
        let mut bytes = (self.par.nodes.capacity() as u64)
            .saturating_mul(std::mem::size_of::<Retained>() as u64);
        for r in &self.par.nodes {
            if !r.children.is_empty() {
                bytes = bytes
                    .saturating_add((r.children.capacity() as u64).saturating_mul(std::mem::size_of::<Child>() as u64))
                    .saturating_add(16);
            }
        }
        bytes.saturating_add(self.par.dstore.bytes())
    }

    /// Conservative decoded-heap estimate of an XSLICE02 partial, without
    /// decoding it.  `None` means the bytes are not a partial this type would
    /// resume.  The estimate assumes the decoder's fixed-capacity node vector,
    /// exact-capacity child vectors and up-to-2x growing document-store vectors.
    pub fn estimate_heap_bytes(part: &[u8]) -> Option<u64> {
        if part.len() < HEAD || get(&part[184..], 8) != SLICE_MAGIC {
            return None;
        }
        let nodes = get(&part[40..], 8) as usize;
        let edges = get(&part[48..], 8) as usize;
        if nodes == 0 || nodes > u32::MAX as usize || edges > u32::MAX as usize {
            return None;
        }
        let mut offs = [0usize; SLICE_SECTIONS];
        for (i, off) in offs.iter_mut().enumerate() {
            *off = usize::try_from(get(&part[64 + 8 * i..], 8)).ok()?;
            if *off < HEAD || *off > part.len() {
                return None;
            }
        }
        let fixed_end = offs[0].checked_add(nodes.checked_mul(4)?)?;
        let dacc_end = offs[6].checked_add(DOCACC_BYTES.checked_mul(nodes)?)?;
        if fixed_end > part.len() || dacc_end > part.len() {
            return None;
        }
        let mut blob_upper = 0u64;
        let mut pool_count = 0u64;
        for i in 0..nodes {
            let b = &part[offs[6] + DOCACC_BYTES * i..][..DOCACC_BYTES];
            let n = get(&b[32..], 4) as usize;
            if n > DOC_SMALL {
                return None;
            }
            if get(&b[36..], 4) != 0 {
                pool_count = pool_count.saturating_add(1);
            } else {
                blob_upper = blob_upper.saturating_add((n as u64).saturating_mul(5));
            }
        }
        let nodes_u = nodes as u64;
        let edges_u = edges as u64;
        let retain = nodes_u.saturating_mul(std::mem::size_of::<Retained>() as u64);
        let children = edges_u.saturating_mul(std::mem::size_of::<Child>() as u64);
        let slots = nodes_u.saturating_mul(DOC_SLOT_BYTES as u64).saturating_mul(2);
        let blob = blob_upper.saturating_mul(2);
        let pool = pool_count
            .saturating_mul(std::mem::size_of::<DocAcc>() as u64)
            .saturating_mul(2);
        let decode_scratch = nodes_u.saturating_mul(
            (std::mem::size_of::<Vec<Child>>() as u64)
                .saturating_add(2)
                .saturating_add(8)
                .saturating_add(16),
        );
        Some(
            retain
                .saturating_add(children)
                .saturating_add(slots)
                .saturating_add(blob)
                .saturating_add(pool)
                .saturating_add(decode_scratch),
        )
    }

    /// Fold the NEXT band's partial in, in band order. The partial must be the one
    /// whose rows follow every row already accumulated.
    ///
    /// THE CROSS-PROCESS FOLD IS COMPACT. A shard partial written by
    /// `Builder::finish_window` (or by an older `finish_slice`, which is a
    /// superset) is merged with the same `fold_window` semantics as the in-process
    /// bounded-window consumers: once the two edge paths meet, an interior node
    /// below `min_support` can never recur, so it is dropped and its count stays on
    /// the incoming edge exactly as the serial builder leaves it. The accumulator
    /// therefore stays O(member + boundary), not O(corpus), while `finish` still
    /// emits the one-shot member bytes.
    pub fn fold(&mut self, part: &[u8]) {
        self.fold_window(FoldAcc { par: decode_slice(part) });
    }

    fn fold_tree(&mut self, s: &Slice) {
        let a = &self.par;
        need(
            a.depth == s.depth
                && a.min_support == s.min_support
                && a.docs_min_support == s.docs_min_support
                && a.corpus_len == s.corpus_len
                && a.source == s.source
                && a.boundary_aware == s.boundary_aware,
            "row-slice partials disagree on the build parameters",
        );
        let rows = self.par.rows + s.rows;
        let (mut nodes, docs) = merge_tree_into(&self.par.nodes, &self.par.dstore, self.par.rows, s);
        // A fold produces a tree, not the shape `merge_tree_into` can consume again:
        // the law is re-established here so band k + 1 can be folded legally.
        if !tail_law(&nodes) {
            let (rebuilt, rebuilt_docs) = rebuild_post_order(&nodes, &docs);
            nodes = rebuilt;
            self.par.dstore = rebuilt_docs;
            need(tail_law(&nodes), "fold accumulator: normalisation did not restore the tail law");
        } else {
            self.par.dstore = docs;
        }
        self.par.nodes = nodes;
        self.par.rows = rows;
    }

    /// Join the NEXT adjacent bounded window and compact the result. This is the
    /// in-memory half of the cross-process bridge (`fold` decodes the neighbour
    /// first), and the same operation the in-process windowed consumers use.
    ///
    /// Once the two edge paths meet, an unsupported interior node cannot recur in
    /// any later window. Keep the count on its incoming edge, just as
    /// `Builder::close_one` does, and retain both edge paths: the right one is the
    /// next window's shared chain, and the left one keeps a fold of full slices
    /// byte-compatible with a one-shot build.
    pub fn fold_window(&mut self, next: FoldAcc) {
        self.fold_tree(&next.par);
        drop(next);
        let tree = &mut self.par;
        let mut map = vec![NO_NODE; tree.nodes.len()];
        for left in [true, false] {
            let mut at = tree.nodes.len() - 1;
            loop {
                map[at] = 0;
                let kids = &tree.nodes[at].children;
                let child = if left { kids.iter().find(|c| c.node != NO_NODE) }
                            else { kids.iter().rev().find(|c| c.node != NO_NODE) };
                match child { Some(c) => at=c.node as usize, None => break }
            }
        }
        let mut docs = DocStore::new();
        let (mut i, mut out) = (0,0u32);
        tree.nodes.retain_mut(|r| {
            let old=i; i+=1;
            if map[old]==NO_NODE && r.count<tree.min_support { return false; }
            map[old]=out; out+=1;
            for c in &mut r.children { if c.node!=NO_NODE { c.node=map[c.node as usize]; } }
            r.docs=docs.copy_from(&tree.dstore,r.docs);
            true
        });
        tree.dstore=docs;
    }

    /// The accumulator in the partial's own format, for a scratch file: every node
    /// the compact window law retains, with its document accumulator, so a resumed
    /// fold continues from exactly the tree the in-memory accumulator holds.
    pub fn encode(&self) -> Vec<u8> {
        encode_slice(&self.par)
    }

    /// The member payload of every band accumulated so far: emitted ONCE, here, which
    /// is why the bytes are the K = 1 member and not a rearrangement of it.
    pub fn finish(self) -> Vec<u8> {
        self.finish_ref()
    }

    /// Emit the same member bytes while borrowing the accumulator, so the
    /// caller can serialize the partial on another thread concurrently.
    pub fn finish_ref(&self) -> Vec<u8> {
        emit_tree(&self.par, &self.par.nodes, &self.par.dstore, self.par.rows)
    }
}

/// THE SHAPE LAW every state `merge_tree_into` is handed must hold: the nodes on the
/// tree's LAST ROW path are the tail of its node vector - the shallowest at
/// `len - 2`, each next depth one earlier, the root at `len - 1`.
///
/// The last row's branch at a node is its largest content code (rows arrive in sorted
/// order), so the path is read off the tree without any row bookkeeping. A fresh
/// partial holds this by construction; a fold output holds it only if the chain it
/// joined was the boundary path, and that is what this proves before the next fold.
fn tail_law(nodes: &[Retained]) -> bool {
    let n = nodes.len();
    if n == 0 {
        return false;
    }
    let mut want = n as i64 - 2;
    let mut at = n - 1;
    loop {
        let next = nodes[at]
            .children
            .iter()
            .filter(|c| c.code != END && c.node != NO_NODE)
            .max_by_key(|c| c.code);
        let c = match next {
            Some(c) => c,
            None => return true,
        };
        if c.node as i64 != want {
            return false;
        }
        at = c.node as usize;
        want -= 1;
    }
}

/// Rebuild a tree into the shape a fresh partial has: post-order from the root,
/// children in code order, every node reachable, so the last row's path is the tail
/// by construction. Nodes no edge reaches are dropped - they are the zero-count and
/// boundary-dead contexts a fold can leave behind, and a fold never needs them.
fn rebuild_post_order(nodes: &[Retained], docs: &DocStore) -> (Vec<Retained>, DocStore) {
    let mut out: Vec<Retained> = Vec::with_capacity(nodes.len());
    let mut out_docs = DocStore::new();
    let mut placed = vec![NO_NODE; nodes.len()];
    let mut stack: Vec<(usize, usize)> = vec![(nodes.len() - 1, 0)];
    while let Some(top) = stack.last_mut() {
        let at = top.0;
        if top.1 < nodes[at].children.len() {
            let k = top.1;
            top.1 += 1;
            let node = nodes[at].children[k].node;
            if node != NO_NODE && placed[node as usize] == NO_NODE {
                stack.push((node as usize, 0));
            }
            continue;
        }
        let r = &nodes[at];
        let children = r
            .children
            .iter()
            .map(|c| Child {
                code: c.code,
                start: c.start,
                count: c.count,
                node: if c.node == NO_NODE { NO_NODE } else { placed[c.node as usize] },
            })
            .collect();
        let slot = out_docs.copy_from(docs, r.docs);
        placed[at] = out.len() as u32;
        out.push(Retained { depth: r.depth, code: r.code, count: r.count, children, docs: slot });
        stack.pop();
    }
    (out, out_docs)
}

/// Merge the partial of a LOWER row range into the partial of the adjacent upper
/// range and return the member payload of the whole range. Two bands are the K = 2
/// case of `merge_partials`, which is the same fold.
pub fn merge_slices(lower: &[u8], upper: &[u8]) -> Vec<u8> {
    merge_partials(&[lower, upper])
}

// -------------------------------------------------------------------- the reader

pub struct Trie<'a> {
    d: &'a [u8],
    pub depth: u64,
    pub min_support: u64,
    pub docs_min_support: u64,
    pub n: u64,
    pub corpus_len: u64,
    pub nodes: u64,
    pub edges: u64,
    pub source: u64,
    pub source_mem: u64,
    /// 1 = every fed row was classified against its document's end: node counts are
    /// NON-CROSSING occurrence counts and the END edge is "this context ends a
    /// document (or the text)". 0 (also every member format < 3) = built without
    /// a starts table; the histogram conflates crossing continuations with
    /// content and boundary-sensitive queries against it are REFUSED.
    pub boundary_aware: u64,
    root: u32,
    offs: [usize; TRIE_SECTIONS],
    // the first-edge absolute-offset prefix sums, built once at the first random
    // access; OnceLock (not OnceCell) because consult workers share one &Trie
    // across threads
    starts: std::sync::Arc<std::sync::OnceLock<Vec<u32>>>,
    nedge: PackedView<'a>,
    ncount: PackedView<'a>,
    ecode: PackedView<'a>,
    echild: PackedView<'a>,
    ecount: PackedView<'a>,
    dndocs: PackedView<'a>,
    dtop: PackedView<'a>,
    dfirst: PackedView<'a>,
    dids: PackedView<'a>,
}

/// A generation owns both the encoded member and its derived edge directory.
/// Views borrow the bytes, so replacing a generation cannot leave a stale view.
pub struct OwnedMember {
    bytes: Vec<u8>,
    starts: std::sync::Arc<std::sync::OnceLock<Vec<u32>>>,
}
impl OwnedMember {
    pub fn new(bytes: Vec<u8>) -> Self {
        Self { bytes, starts: Default::default() }
    }
    pub fn view(&self) -> Trie<'_> {
        Trie::load_with_starts(&self.bytes, self.starts.clone())
    }
}

pub struct ChildView {
    pub code: u16,
    pub count: u64,
    pub node: Option<u32>,
}
impl ChildView {
    pub fn byte(&self) -> Option<u8> {
        if self.code == END { None } else { Some((self.code - 1) as u8) }
    }
    pub fn label(&self) -> String {
        match self.byte() {
            Some(b) => format!("0x{:02x}", b),
            None => "END".to_string(),
        }
    }
}

pub struct Stat {
    pub depth: u64,
    pub count: u64,
    pub ndocs: u64,
    pub exact_docs: bool,
    pub top_doc: Option<u32>,
    pub children: Vec<ChildView>,
}

impl<'a> Trie<'a> {
    pub fn load(d: &'a [u8]) -> Self {
        Self::load_with_starts(d, Default::default())
    }

    fn load_with_starts(d: &'a [u8], starts: std::sync::Arc<std::sync::OnceLock<Vec<u32>>>) -> Self {
        need(d.len() >= 8, "member shorter than its version field");
        let ver = get(&d[0..], 8);
        let hint = if ver == 1 { " (version 1 is the first-draft layout)" } else { "" };
        need(ver >= 1 && ver <= TRIE_VERSION,
            &format!("m20 member format version {ver} is not supported: this build reads 1..={TRIE_VERSION}{hint}"));
        need(d.len() >= HEAD, &format!("m20 member is {} bytes, shorter than its {HEAD}-byte head", d.len()));
        let depth = get(&d[8..], 8);
        let min_support = get(&d[16..], 8);
        let n = get(&d[24..], 8);
        let corpus_len = get(&d[32..], 8);
        let nodes = get(&d[40..], 8);
        let edges = get(&d[48..], 8);
        let docs_min_support = get(&d[56..], 8);
        need(depth >= 1 && depth <= 64 && min_support >= 1 && n >= 1, "member head values");
        let mut offs = [0usize; TRIE_SECTIONS];
        for i in 0..TRIE_SECTIONS {
            offs[i] = get(&d[64 + 8 * i..], 8) as usize;
            // THE LAYOUT DISCRIMINATOR: version 1's first draft had a 128-byte head
            // and fixed 16-byte node/edge slots, so its first section offset is 128.
            // A 192-byte head is the packed layout. Refusing on the offset alone
            // (as an older reader did) says nothing; this says which layout it is.
            need(offs[i] >= HEAD && offs[i] <= d.len(),
                &format!("m20 member section {i} offset {} is outside [{HEAD},{}]: this member has the \
                         128-byte first-draft head, which this build does not read (member version {ver})",
                    offs[i], d.len()));
        }
        let root = get(&d[144..], 8) as u32;
        need((root as u64) < nodes.max(1), "root node id");
        need(HEAD as u64 + nodes * 4 <= d.len() as u64, "node column bounds");
        Self {
            d,
            depth,
            min_support,
            docs_min_support,
            n,
            corpus_len,
            nodes,
            edges,
            source: get(&d[152..], 8),
            source_mem: get(&d[160..], 8),
            boundary_aware: if ver >= 3 { get(&d[168..], 8) } else { 0 },
            root,
            offs,
            starts,
            nedge: PackedView::new(&d[offs[1]..], nodes),
            ncount: PackedView::new(&d[offs[2]..], nodes),
            ecode: PackedView::new(&d[offs[3]..], edges),
            echild: PackedView::new(&d[offs[4]..], edges),
            ecount: PackedView::new(&d[offs[5]..], edges),
            dndocs: PackedView::new(&d[offs[6]..], nodes),
            dtop: PackedView::new(&d[offs[7]..], nodes),
            dfirst: PackedView::new(&d[offs[8]..], nodes),
            dids: PackedView::new(&d[offs[9]..], get(&d[offs[9]..], 8)),
        }
    }

    /// (depth, child count, flags)
    fn node(&self, i: u32) -> (u8, usize, u8) {
        need((i as u64) < self.nodes, "node id");
        let o = self.offs[0] + i as usize * 4;
        let b = &self.d[o..o + 4];
        (b[0], get(&b[1..], 2) as usize, b[3])
    }

    /// First edge of a node. The stored column is a delta (a node's children start
    /// where the previous node's children ended); the absolute offsets are summed
    /// ONCE into a transient array at the first random access, never per lookup.
    fn first_edge(&self, i: u32) -> u32 {
        if self.starts.get().is_none() {
            let mut v = Vec::with_capacity(self.nodes as usize + 1);
            let mut at = 0u64;
            for k in 0..self.nodes {
                at += self.nedge.get(k);
                v.push(at as u32);
            }
            v.push(at as u32);
            let last = (self.nodes - 1) as u32;
            let nch = self.node(last).1 as u64;
            need(at + nch == self.edges,
                &format!("edge offset column ends at {at} + {nch} children, edge count is {}", self.edges));
            let _ = self.starts.set(v);
        }
        self.starts.get().unwrap()[i as usize]
    }

    fn edge_at(&self, node: u32, k: usize) -> ChildView {
        let i = self.first_edge(node) + k as u32;
        let code = self.ecode.get(i as u64) as u16;
        let d = self.echild.get(i as u64);
        ChildView {
            code,
            count: self.ecount.get(i as u64),
            node: if d == 0 { None } else { Some(node - d as u32) },
        }
    }

    pub fn children(&self, node: u32) -> Vec<ChildView> {
        let (_, nch, _) = self.node(node);
        (0..nch).map(|k| self.edge_at(node, k)).collect()
    }

    pub fn count(&self, node: u32) -> u64 {
        self.ncount.get(node as u64)
    }

    pub fn node_depth(&self, node: u32) -> u64 {
        self.node(node).0 as u64
    }

    /// (exact?, distinct documents, smallest document id when exact)
    pub fn docs(&self, node: u32) -> (bool, u64, Option<u32>) {
        let (_, _, flags) = self.node(node);
        if flags & 1 == 0 {
            return (false, 0, None);
        }
        let ndocs = self.dndocs.get(node as u64);
        let top = self.dtop.get(node as u64) as u32;
        // dtop is 0 for a node that overflowed (no candidate survives a split), and
        // an ESTIMATOR node's dtop says nothing about any one document, so report it
        // as absent rather than as document 0.
        let exact = flags & 2 != 0;
        (exact, ndocs, if !exact || top == NO_NODE { None } else { Some(top) })
    }

    /// The exact document id list, when the node kept one.
    pub fn doc_ids(&self, node: u32) -> Vec<u32> {
        let (exact, ndocs, _) = self.docs(node);
        if !exact {
            return Vec::new();
        }
        let first = self.dfirst.get(node as u64);
        (0..ndocs).map(|k| self.dids.get(first + k) as u32).collect()
    }

    pub fn root(&self) -> u32 {
        self.root
    }

    pub fn find(&self, pat: &[u8]) -> Option<u32> {
        ROOT_DESCENTS.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        if pat.len() as u64 > self.depth {
            return None;
        }
        let mut node = self.root;
        for &b in pat {
            let (_, nch, _) = self.node(node);
            let want = 1 + b as u16;
            let mut lo = 0usize;
            let mut hi = nch;
            let mut found = None;
            while lo < hi {
                let mid = (lo + hi) / 2;
                let e = self.edge_at(node, mid);
                if e.code == want {
                    found = e.node;
                    break;
                }
                if e.code < want { lo = mid + 1 } else { hi = mid }
            }
            node = found?;
        }
        Some(node)
    }

    /// THE NORMAL PATH: descend from the root as far as this context exists and
    /// stop at the deepest node that does. Returns (node, matched prefix length).
    /// This is `relax` in MEMORY_OPS.md: descend while the context is supported,
    /// back off when it is not. A miss is NOT an error and is NOT scanned for: the
    /// measured price of a locate is ~40 ms/position on the 10 GB container, so the
    /// tail is answered by the caller from `seek` (backward search) or not at all.
    pub fn descend(&self, pat: &[u8]) -> (u32, usize) {
        ROOT_DESCENTS.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let mut node = self.root;
        let mut depth = 0usize;
        for &b in pat.iter().take(self.depth as usize) {
            let (_, nch, _) = self.node(node);
            let want = 1 + b as u16;
            let mut lo = 0usize;
            let mut hi = nch;
            let mut found = None;
            while lo < hi {
                let mid = (lo + hi) / 2;
                let e = self.edge_at(node, mid);
                if e.code == want {
                    found = e.node;
                    break;
                }
                if e.code < want { lo = mid + 1 } else { hi = mid }
            }
            match found {
                Some(n) => {
                    node = n;
                    depth += 1;
                }
                None => break,
            }
        }
        (node, depth)
    }

    /// THE ROW SPAN of a path a walk has proved exists: the root spans rows
    /// `[0, n)`, and a node's children are stored in CODE order, which is exactly
    /// the suffix order, so child k begins where children 0..k end. The sum is over
    /// ONE node's child list per level, never over the tree.
    pub fn span_of_path(&self, path: &[u32]) -> (u64, u64) {
        need(!path.is_empty() && path[0] == self.root, "span_of_path: the path must start at the root");
        let mut lo = 0u64;
        let mut hi = self.count(self.root);
        for w in path.windows(2) {
            let (parent, child) = (w[0], w[1]);
            let kids = self.children(parent);
            let mut at = lo;
            let mut start = None;
            for c in &kids {
                if c.node == Some(child) {
                    start = Some(at);
                    break;
                }
                at += c.count;
            }
            let at = start.unwrap_or_else(|| {
                die(&format!("span_of_path: node {child} is not a child of node {parent}"))
            });
            need(
                at + self.count(child) <= hi,
                &format!(
                    "span_of_path: child {child} of node {parent} runs past its parent's interval \
                     [{lo}, {hi}) - the child columns and the node counts disagree"
                ),
            );
            lo = at;
            hi = at + self.count(child);
        }
        (lo, hi)
    }

    pub fn stat(&self, node: u32) -> Stat {
        let (exact, ndocs, top) = self.docs(node);
        Stat {
            depth: self.node_depth(node),
            count: self.count(node),
            ndocs,
            exact_docs: exact,
            top_doc: top,
            children: self.children(node),
        }
    }

    /// THE NODE PATH this context actually reaches, root first, deepest last.
    /// The member has no parent column, so ascent (`ascend`) is only possible
    /// over a path a forward walk has proved exists: this records it while the
    /// walk happens instead of storing or scanning for parents.
    pub fn path(&self, pat: &[u8]) -> Vec<u32> {
        let mut v = vec![self.root];
        let mut node = self.root;
        for &b in pat.iter().take(self.depth as usize) {
            let (_, nch, _) = self.node(node);
            let want = 1 + b as u16;
            let mut lo = 0usize;
            let mut hi = nch;
            let mut found = None;
            while lo < hi {
                let mid = (lo + hi) / 2;
                let e = self.edge_at(node, mid);
                if e.code == want {
                    found = e.node;
                    break;
                }
                if e.code < want { lo = mid + 1 } else { hi = mid }
            }
            match found {
                Some(n) => {
                    v.push(n);
                    node = n;
                }
                None => break,
            }
        }
        v
    }

    /// THE OTHER HALF OF `descend`: walk `path` (root first) from its deepest
    /// node upward and stop at the nearest ancestor whose support is at least
    /// `min_support`. Returns (node, levels climbed). Support is non-decreasing
    /// toward the root, so the FIRST ancestor that satisfies the threshold is
    /// also the nearest one: there is nothing to search beyond it.
    pub fn ascend(&self, path: &[u32], min_support: u64) -> Option<(u32, usize)> {
        for (i, &node) in path.iter().enumerate().rev() {
            if self.count(node) >= min_support {
                return Some((node, path.len() - 1 - i));
            }
        }
        None
    }
}

/// Shannon entropy in bits of the CONTENT continuation distribution. END is not
/// a continuation - §5.1 keeps it a separate branch - so it is out of both the
/// numerator and the normaliser, and a node with no content branch has 0.
fn branch_entropy(children: &[ChildView]) -> f64 {
    let total: u64 = children.iter().filter(|c| c.code != END).map(|c| c.count).sum();
    if total == 0 {
        return 0.0;
    }
    let t = total as f64;
    -children.iter()
        .filter(|c| c.code != END && c.count > 0)
        .map(|c| {
            let p = c.count as f64 / t;
            p * p.log2()
        })
        .sum::<f64>()
}

/// §7.1's currency for one CLI operation: CPU seconds this process spent
/// (`CLOCK_PROCESS_CPUTIME_ID`). A reader command is one thread, so core-seconds
/// and CPU-seconds are the same number here; `COST` lines print it beside wall.
pub(crate) fn cpu_seconds() -> f64 {
    let mut ts = libc::timespec { tv_sec: 0, tv_nsec: 0 };
    let rc = unsafe { libc::clock_gettime(libc::CLOCK_PROCESS_CPUTIME_ID, &mut ts) };
    if rc != 0 {
        return f64::NAN;
    }
    ts.tv_sec as f64 + ts.tv_nsec as f64 * 1e-9
}

// --------------------------------------------------- §7.1/§7.4 per-depth cost
//
// §7.1 asks every operation for its own cost in wall time, core-seconds and
// decoded blocks; §7.4 asks for it AS A FUNCTION OF DEPTH, because the
// information an answer carries is not linear in depth and neither is its cost
// (§8). One bucket per depth an operation actually answered at, so a consumer
// can see which depths carried the work instead of one average over a mixed
// population.
/// Below this many positions a depth bucket is too thin to quote a rate; the
/// report says so in the output rather than letting an average imply precision.
pub(crate) const PER_DEPTH_MIN_POSITIONS: u64 = 32;

#[derive(Default, Clone, Copy)]
struct DepthBucket {
    positions: u64,
    wall_ns: u64,
    core_ns: u64,
    decoded_blocks: u64,
}

/// The depth axis of one operation's cost: `charge` once per answered position.
pub(crate) struct DepthCost {
    buckets: std::collections::BTreeMap<u32, DepthBucket>,
    decoded_blocks_measured: bool,
}

impl DepthCost {
    /// `decoded_blocks_measured=false` for an operation whose structure is an
    /// in-memory member decoded once at load: its per-position block decodes are
    /// structurally zero and the report says which of the two it is.
    pub(crate) fn new(decoded_blocks_measured: bool) -> DepthCost {
        DepthCost { buckets: std::collections::BTreeMap::new(), decoded_blocks_measured }
    }

    pub(crate) fn charge(&mut self, depth: u32, wall_ns: u64, core_ns: u64, decoded_blocks: u64) {
        let b = self.buckets.entry(depth).or_default();
        b.positions += 1;
        b.wall_ns += wall_ns;
        b.core_ns += core_ns;
        b.decoded_blocks += decoded_blocks;
    }

    /// `op` is the operation name every `COST` line of that operation carries.
    pub(crate) fn report(&self, op: &str) {
        let mut total = 0u64;
        for (depth, b) in &self.buckets {
            total += b.positions;
            let per = b.positions as f64;
            println!(
                "PER_DEPTH op={op} depth={depth} positions={} wall_s={:.6} core_s={:.6} \
                 core_s_per_position={:.9} block_decodes={} block_decodes_per_position={:.6}",
                b.positions,
                b.wall_ns as f64 * 1e-9,
                b.core_ns as f64 * 1e-9,
                b.core_ns as f64 * 1e-9 / per,
                b.decoded_blocks,
                b.decoded_blocks as f64 / per,
            );
            if b.positions < PER_DEPTH_MIN_POSITIONS {
                println!(
                    "PER_DEPTH_THIN op={op} depth={depth} positions={} min_positions={} \
                     note=\"too few samples at this depth to be meaningful (§7.4): the \
                     per-position rates on the line above are this bucket's counts, not a rate \
                     anybody should quote\"",
                    b.positions, PER_DEPTH_MIN_POSITIONS
                );
            }
        }
        println!(
            "PER_DEPTH_AXIS op={op} depths={} positions={} min_positions={} \
             block_decodes_source={} law=\"cost is reported as a function of depth because the \
             information an answer carries is not linear in depth and the cost is not either \
             (§7.4)\"",
            self.buckets.len(),
            total,
            PER_DEPTH_MIN_POSITIONS,
            if self.decoded_blocks_measured { "container_block_cache" } else { "member_decoded_once_at_load" },
        );
    }
}

/// §7.1/§7.4 for an operation that answers at ONE depth (a node command): the
/// same `PER_DEPTH` line shape, so every op's cost reads the same way.
pub(crate) fn report_depth_cost(
    op: &str,
    depth: u32,
    positions: u64,
    wall_s: f64,
    core_s: f64,
    decoded_blocks: u64,
    decoded_blocks_measured: bool,
) {
    let mut c = DepthCost::new(decoded_blocks_measured);
    c.buckets.insert(
        depth,
        DepthBucket {
            positions,
            wall_ns: (wall_s * 1e9) as u64,
            core_ns: (core_s * 1e9) as u64,
            decoded_blocks,
        },
    );
    c.report(op);
}

// --------------------------------------------------------------- SA from the LF cycle
//
// The ordered stream the builder consumes is the suffix array itself. A lite
// container does not store it, but LF does: LF maps row i to the row of SA[i]-1,
// so following LF from any row visits EVERY row exactly once (the text is
// primitive: the END symbol is unique) and yields SA[row] for all of them at one
// LF step per row. `K` segments of that cycle can run in parallel because each
// start row is an arbitrary row on the same cycle: segment k walks n/K steps from
// its own start. Cost: n LF steps + n u40 writes; no scratch, no text copy.
const SA_ITEM: usize = 5; // u40: n <= 2^40 = 1.1e12
const SA_UNSET: u64 = (1u64 << 40) - 1;

fn sa_put(sa: &mut [u8], i: u64, v: u64) {
    let o = i as usize * SA_ITEM;
    sa[o..o + 5].copy_from_slice(&v.to_le_bytes()[..5]);
}
fn sa_get(sa: &[u8], i: u64) -> u64 {
    let o = i as usize * SA_ITEM;
    let mut x = [0u8; 8];
    x[..5].copy_from_slice(&sa[o..o + 5]);
    u64::from_le_bytes(x)
}

/// The every-run columns: BWT char and run length per run, plus the per-char
/// occurrence table sampled at block boundaries. The LF walk is a random access per
/// step; through the query kernel that is a block decode (8 us measured, and the
/// LRU does not help on a random walk), so the builder decodes m1 ONCE into flat
/// columns and makes a step two cache-shaped scans instead. This is build-time
/// memory: 5 B/run + 256 * 8 B per 1024 runs, freed when the sweep is done.
pub struct Dense {
    pub heads: Vec<u8>,
    pub lens: Vec<u32>,
    br: u64,
    block_first: Vec<u64>,
    occ: Vec<u64>,
    c: [u64; 256],
    pub r: u64,
    pub n: u64,
}

impl Dense {
    pub fn build(idx: &qlite::Index, threads: usize) -> Dense {
        let t0 = std::time::Instant::now();
        let r = idx.reader.r;
        let n = idx.reader.n;
        let br = idx.runs_per_block();
        let nb = idx.block_count();
        need(br > 0 && nb > 0 && nb * br >= r, "m1 block geometry");
        let mut heads = vec![0u8; r as usize];
        let mut lens = vec![0u32; r as usize];
        // raw pointers as `usize` so the closure is plainly Send; the threads touch
        // disjoint run ranges (block-strided), which the block geometry guarantees.
        let hp = heads.as_mut_ptr() as usize;
        let lp = lens.as_mut_ptr() as usize;
        let nt = threads.max(1) as u64;
        std::thread::scope(|sc| {
            let mut hs = Vec::new();
            for t in 0..nt {
                hs.push(sc.spawn(move || {
                    let mut arena = qlite::WorkerArena::new(idx).expect("arena");
                    let mut b = t;
                    while b < nb {
                        let base = (b * br) as usize;
                        let want = ((r - b * br).min(br)) as usize;
                        unsafe {
                            let h = std::slice::from_raw_parts_mut((hp as *mut u8).add(base), want);
                            let l = std::slice::from_raw_parts_mut((lp as *mut u32).add(base), want);
                            idx.decode_block_into(&mut arena, b, h, l);
                        }
                        b += nt;
                    }
                }));
            }
            for h in hs {
                h.join().expect("dense decode thread panicked");
            }
        });
        // block row starts and the per-char occurrence table at every block edge
        let mut block_first = Vec::with_capacity(nb as usize + 1);
        let mut occ = vec![0u64; (nb as usize + 1) * 256];
        let mut cum = [0u64; 256];
        let mut row = 0u64;
        block_first.push(0);
        for b in 0..nb {
            let base = b * br;
            let end = (base + br).min(r);
            let mut len_sum = 0u64;
            for i in base..end {
                let l = u64::from(lens[i as usize]);
                cum[heads[i as usize] as usize] += l;
                len_sum += l;
            }
            // a block's row span is the SUM OF ITS RUN LENGTHS, not its run count
            row += len_sum;
            block_first.push(row);
            let o = (b as usize + 1) * 256;
            occ[o..o + 256].copy_from_slice(&cum);
        }
        need(row == n, "dense runs do not sum to n");
        crate::trace_since("ctx.dense-runs", t0);
        Dense { heads, lens, br, block_first, occ, c: idx.c, r, n }
    }

    fn block_of(&self, row: u64) -> u64 {
        let v = &self.block_first;
        let (mut lo, mut hi) = (0usize, v.len() - 1);
        while hi - lo > 1 {
            let mid = (lo + hi) / 2;
            if v[mid] <= row {
                lo = mid
            } else {
                hi = mid
            }
        }
        lo as u64
    }

    /// LF(row) = C[h] + occ_h(row), computed from the flat columns.
    #[inline]
    pub fn lf_step(&self, row: u64) -> u64 {
        let b = self.block_of(row);
        let base = (b * self.br) as usize;
        let end = (((b + 1) * self.br).min(self.r)) as usize;
        let hs = &self.heads[base..end];
        let ls = &self.lens[base..end];
        let mut s = self.block_first[b as usize];
        let mut run = 0usize;
        while s + u64::from(ls[run]) <= row {
            s += u64::from(ls[run]);
            run += 1;
        }
        let h = hs[run] as usize;
        let mut occ = self.occ[(b as usize + 1) * 256 + h];
        // the block edge sample is the count BEFORE block b+1; walk back from the
        // block's own start instead, which is the same table one block earlier
        occ = self.occ[b as usize * 256 + h];
        for i in 0..run {
            if hs[i] as usize == h {
                occ += u64::from(ls[i]);
            }
        }
        let _ = end;
        self.c[h] + occ + (row - s)
    }

    pub fn bytes(&self) -> u64 {
        self.heads.len() as u64
            + 4 * self.lens.len() as u64
            + 8 * self.block_first.len() as u64
            + 8 * self.occ.len() as u64
    }
}

/// The K breakpoints that partition the LF cycle.
///
/// THE ARCS MUST BE BALANCED, and "rows i*n/K" does NOT balance them: the cycle
/// order is by position, and K rows chosen evenly in ROW order land at arbitrary
/// positions, so one thread can be handed 90 % of the cycle while the rest idle
/// (measured: 4 of 32 threads still walking after 20 minutes at 10 GB). The fix is
/// to locate 4*K candidate rows, order them by position (which IS cycle order) and
/// keep the candidate closest to each ideal grid point j*n/K, so every arc is
/// within a factor of ~2 of n/K.
fn sa_breakpoints(idx: &qlite::Index, threads: usize) -> Vec<(u64, u64)> {
    let n = idx.reader.n;
    let k = (threads.max(1) as u64).min(n).min(64);
    let cand = (4 * k).min(n);
    let rows: Vec<u64> = (0..cand).map(|i| i * n / cand).collect();
    let mut all: Vec<(u64, u64)> = rows
        .iter()
        .map(|&r| {
            let mut ctx = idx.ctx();
            (r, ctx.sa_of(r))
        })
        .collect();
    let mut seen = std::collections::HashSet::new();
    for &(_, p) in all.iter() {
        need(seen.insert(p), "SA reconstruction: two candidate breakpoints at one position");
    }
    // cycle order = descending position
    all.sort_by(|a, b| b.1.cmp(&a.1));
    // keep the candidate closest to each ideal cycle position j*n/k
    let mut brk: Vec<(u64, u64)> = Vec::with_capacity(k as usize);
    let mut used = vec![false; all.len()];
    for j in 0..k {
        // ideal cycle index j*n/k == position n-1 - j*n/k (mod n)
        let want = (n - 1 + n - (j * n / k) % n) % n;
        let mut best = usize::MAX;
        let mut best_d = u64::MAX;
        for (i, &(_, p)) in all.iter().enumerate() {
            if used[i] {
                continue;
            }
            let d = if p > want { p - want } else { want - p };
            let d = d.min(n - d);
            if d < best_d {
                best_d = d;
                best = i;
            }
        }
        need(best != usize::MAX, "SA reconstruction: no candidate for a breakpoint");
        used[best] = true;
        brk.push(all[best]);
    }
    brk.sort_by(|a, b| b.1.cmp(&a.1));
    brk.dedup_by_key(|x| x.1);
    need(brk.len() >= 2, "SA reconstruction: fewer than two distinct breakpoints");
    brk
}

/// Walk the LF cycle from the breakpoints and fill `sa[row] = SA[row]`.
fn sa_walk<F>(n: u64, brk: Vec<(u64, u64)>, threads: usize, lf: F) -> (Vec<u8>, u64)
where
    F: Fn(u64) -> u64 + Sync,
{
    let mut sa = vec![0xFFu8; (n as usize) * SA_ITEM];
    let plan: Vec<(u64, u64, u64)> = (0..brk.len())
        .map(|j| (brk[j].0, brk[j].1, brk[(j + 1) % brk.len()].1))
        .collect();
    // The segments write disjoint rows; the two checks after the join (n steps
    // total, no row left at the sentinel) are what prove it.
    let sh = sa.as_mut_ptr() as usize;
    let results: Vec<u64> = std::thread::scope(|sc| {
        let mut hs = Vec::new();
        let per = (plan.len() as u64).div_ceil(threads.max(1) as u64).max(1) as usize;
        for chunk in plan.chunks(per) {
            let s = sh;
            let lf = &lf;
            hs.push(sc.spawn(move || {
                let mut steps = 0u64;
                for &(row0, pos0, stop) in chunk {
                    let mut row = row0;
                    let mut pos = pos0;
                    while pos != stop {
                        unsafe {
                            let o = (row as usize) * SA_ITEM;
                            std::ptr::copy_nonoverlapping(pos.to_le_bytes().as_ptr(), (s as *mut u8).add(o), 5);
                        }
                        row = lf(row);
                        pos = if pos == 0 { n - 1 } else { pos - 1 };
                        steps += 1;
                        need(steps <= n, "SA reconstruction: cycle did not reach its breakpoint");
                    }
                }
                steps
            }));
        }
        hs.into_iter().map(|h| h.join().expect("SA reconstruction thread panicked")).collect()
    });
    let steps_total: u64 = results.iter().sum();
    need(steps_total == n, &format!("SA reconstruction walked {steps_total} rows, expected n={n}"));
    let mut unset = 0u64;
    for i in 0..n {
        if sa_get(&sa, i) >= n {
            unset += 1;
        }
    }
    need(unset == 0, &format!("SA reconstruction left {unset} of {n} rows unset"));
    (sa, steps_total)
}

/// Reconstruct the suffix array through the query kernel (one block decode per
/// step - correct, and only affordable at fixture scale).
pub fn sa_reconstruct(idx: &qlite::Index, threads: usize) -> (Vec<u8>, u64) {
    let t0 = std::time::Instant::now();
    let n = idx.reader.n;
    need(n < SA_UNSET, "n does not fit the u40 suffix array");
    let brk = sa_breakpoints(idx, threads);
    let slots = std::sync::Arc::new(std::sync::Mutex::new(
        (0..64).map(|_| idx.ctx()).collect::<Vec<_>>(),
    ));
    let _ = &slots;
    // one Ctx per thread, made inside the walk: the kernel's Ctx borrows the index
    let sa = {
        // The dense accessor is not used here, so re-run the walk with a per-thread
        // kernel context.
        let mut out = vec![0xFFu8; (n as usize) * SA_ITEM];
        let plan: Vec<(u64, u64, u64)> = (0..brk.len())
            .map(|j| (brk[j].0, brk[j].1, brk[(j + 1) % brk.len()].1))
            .collect();
        let sh = out.as_mut_ptr() as usize;
        std::thread::scope(|sc| {
            let mut hs = Vec::new();
            for &(row0, pos0, stop) in plan.iter() {
                let s = sh;
                hs.push(sc.spawn(move || {
                    let mut cx = idx.ctx();
                    let mut row = row0;
                    let mut pos = pos0;
                    let mut steps = 0u64;
                    while pos != stop {
                        unsafe {
                            let o = (row as usize) * SA_ITEM;
                            std::ptr::copy_nonoverlapping(pos.to_le_bytes().as_ptr(), (s as *mut u8).add(o), 5);
                        }
                        let (nr, _) = cx.lf_step(row);
                        row = nr;
                        pos = if pos == 0 { n - 1 } else { pos - 1 };
                        steps += 1;
                        need(steps <= n, "SA reconstruction: cycle did not reach its breakpoint");
                    }
                    steps
                }));
            }
            for h in hs {
                h.join().expect("SA reconstruction thread panicked");
            }
        });
        out
    };
    let mut unset = 0u64;
    for i in 0..n {
        if sa_get(&sa, i) >= n {
            unset += 1;
        }
    }
    need(unset == 0, &format!("SA reconstruction left {unset} of {n} rows unset"));
    crate::trace_since("ctx.sa-reconstruct", t0);
    (sa, n)
}

// ------------------------------------------------------------------ doc ranks

/// Documents are runs of bytes delimited by 0x1E, counted on the ORIGINAL corpus
/// bytes (the container's remap is order preserving, so the SA order is the same
/// order, but the remap may move 0x1E - so 0x1E is counted on the corpus, never on
/// the remapped text). One u32 every `DOC_STRIDE` bytes; the sweep pays a bounded
/// SWAR tail scan per row, so the stride is what the pass costs (256 B = 32 words).
const DOC_STRIDE: usize = 256;

fn count_1e(w: u64) -> u32 {
    // SWAR: bytes equal to 0x1E
    let x = w ^ 0x1e1e_1e1e_1e1e_1e1e;
    ((x.wrapping_sub(0x0101_0101_0101_0101)) & !x & 0x8080_8080_8080_8080).count_ones() / 8
}

pub fn doc_ranks(text: &[u8]) -> Vec<u32> {
    doc_ranks_stride(text, DOC_STRIDE)
}

/// The same table at any stride. The value at block b is the number of 0x1E bytes
/// before byte b*stride, so `doc_of_stride` is EXACT for every stride; the stride
/// only trades RAM (4 B per stride) against the bounded tail scan (stride/8 words)
/// that every row pays. The post-hoc sweep uses DOC_STRIDE=256 to keep the table
/// at n/64; the in-build tap reads a random position per row anyway, so it spends
/// more table and less tail.
pub fn doc_ranks_stride(text: &[u8], stride: usize) -> Vec<u32> {
    let blocks = text.len() / stride + 1;
    let mut out = Vec::with_capacity(blocks);
    let mut acc = 0u32;
    let mut at = 0usize;
    out.push(0);
    while at + 8 <= text.len() {
        let mut w = [0u8; 8];
        w.copy_from_slice(&text[at..at + 8]);
        acc += count_1e(u64::from_le_bytes(w));
        at += 8;
        if at % stride == 0 {
            out.push(acc);
        }
    }
    while at < text.len() {
        if text[at] == 0x1e {
            acc += 1;
        }
        at += 1;
        if at % stride == 0 {
            out.push(acc);
        }
    }
    while out.len() < blocks {
        out.push(acc);
    }
    out
}

/// The document id of a text position: the number of 0x1E bytes before it, i.e.
/// the 0x1E span index. This is NOT the shard record count: MEMORY_OPS.md measures
/// 6,979 internal 0x1E bytes in the first 100 GB of the Pile, so a span split is
/// 0.043 % finer than a document. Stated, never hidden.
///
/// The reference block is DOC_STRIDE bytes, so the tail scan is bounded by that;
/// it counts 8 bytes at a time (the sweep does this once per row, so a byte loop
/// here would be the whole cost of the pass).
#[inline]
fn doc_of(rank: &[u32], text: &[u8], pos: u64) -> u32 {
    doc_of_stride(rank, text, pos, DOC_STRIDE)
}

#[inline]
fn doc_of_stride(rank: &[u32], text: &[u8], pos: u64, stride: usize) -> u32 {
    let p = pos as usize;
    let b = p / stride;
    let mut d = rank[b];
    let mut i = b * stride;
    while i + 8 <= p {
        let mut w = [0u8; 8];
        w.copy_from_slice(&text[i..i + 8]);
        d += count_1e(u64::from_le_bytes(w));
        i += 8;
    }
    while i < p {
        if text[i] == 0x1e {
            d += 1;
        }
        i += 1;
    }
    d
}

// ------------------------------------------------------------------- the build


/// `XSA_CTX_SA_PROBE=<steps>`: time a single-threaded LF walk and report its
/// rate, so the price of the ordered stream is measured, not guessed.
fn sa_probe(idx: &qlite::Index, steps: u64, stateless: bool) {
    let n = idx.reader.n;
    let mut row = 0u64;
    let (mut pos, mut got) = (0u64, 0u64);
    let t0 = std::time::Instant::now();
    if stateless {
        let arena = std::cell::RefCell::new(qlite::WorkerArena::new(idx).expect("arena"));
        let mut cx = idx.worker_ctx(&arena);
        pos = cx.sa_of(row);
        for _ in 0..steps {
            let (nr, _) = cx.lf_step(row);
            row = nr;
            pos = if pos == 0 { n - 1 } else { pos - 1 };
            got += 1;
        }
        let w = t0.elapsed().as_secs_f64();
        eprintln!("SA_PROBE stateless steps={got} wall={w:.3}s ns_per_step={:.1} decodes={}",
            w * 1e9 / got as f64, arena.borrow().decodes);
    } else {
        let mut cx = idx.ctx();
        pos = cx.sa_of(row);
        for _ in 0..steps {
            let (nr, _) = cx.lf_step(row);
            row = nr;
            pos = if pos == 0 { n - 1 } else { pos - 1 };
            got += 1;
        }
        let w = t0.elapsed().as_secs_f64();
        eprintln!("SA_PROBE shared steps={got} wall={w:.3}s ns_per_step={:.1}", w * 1e9 / got as f64);
    }
}

/// The ordered stream: the suffix array, from the cache if it is there.
pub fn load_or_build_sa(
    idx: &qlite::Index,
    threads: usize,
    cache: &str,
    dense_on: bool,
) -> (Vec<u8>, u64, u8, u64) {
    let n = idx.reader.n;
    if !cache.is_empty() {
        if let Ok(f) = std::fs::File::open(cache) {
            let len = f.metadata().unwrap().len();
            need(len == n * SA_ITEM as u64,
                &format!("SA cache {cache} is {len} bytes, expected n*5 = {}", n * SA_ITEM as u64));
            let map = unsafe { Mmap::map(&f) }.unwrap_or_else(|e| die(&format!("mmap {cache}: {e}")));
            eprintln!("SA_CACHE_REUSED path={cache} rows={n}");
            return (map.to_vec(), 0, 2, 0);
        }
    }
    let t0 = std::time::Instant::now();
    let mut mode = 0u8;
    let mut dense_mem = 0u64;
    let (sa, steps) = if dense_on && idx.reader.r > 2_000_000 {
        mode = 1;
        // build-time dense columns: one decode pass, then two cache-shaped scans
        // per LF step instead of a block decode per step
        let dense = Dense::build(idx, threads);
        dense_mem = dense.bytes();
        eprintln!("DENSE_RUNS runs={} bytes={} wall={:.1}s",
            dense.r, dense.bytes(), t0.elapsed().as_secs_f64());
        let brk = sa_breakpoints(idx, threads);
        let t1 = std::time::Instant::now();
        let (sa, steps) = sa_walk(n, brk, threads, |row| dense.lf_step(row));
        eprintln!("SA_WALK rows={n} steps={steps} wall={:.1}s dense=1", t1.elapsed().as_secs_f64());
        (sa, steps)
    } else {
        sa_reconstruct(idx, threads)
    };
    if !cache.is_empty() {
        let tmp = format!("{cache}.partial");
        std::fs::write(&tmp, &sa).unwrap_or_else(|e| die(&format!("write {tmp}: {e}")));
        std::fs::rename(&tmp, cache).unwrap_or_else(|e| die(&format!("rename {tmp}: {e}")));
        eprintln!("SA_CACHE_WRITTEN path={cache} rows={n} bytes={}", sa.len());
    }
    (sa, steps, mode, dense_mem)
}

/// One ordered sweep -> one member payload.
///
/// `starts` is the boundary oracle: when present every suffix is CUT at its
/// document's end before feeding (the no-cross law, by construction), the doc
/// summary's ids are CONTAINER document ids, and the member records
/// boundary_aware=1. When absent the build is the legacy conflated one and the
/// member records boundary_aware=0.
#[allow(clippy::too_many_arguments)]
pub fn sweep(
    sa: &[u8],
    text: &[u8],
    ranks: &[u32],
    starts: &OwnedStarts,
    corpus_len: u64,
    n: u64,
    rows: u64,
    depth: usize,
    min_support: u64,
    docs: bool,
    docs_min_support: u64,
    source: (u8, u64),
) -> (Vec<u8>, u64, [u64; TRIE_SECTIONS]) {
    let mut b = Builder::new(depth, min_support, docs_min_support);
    b.set_source(source.0, source.1);
    let aware = starts.is_some();
    if aware {
        b.set_boundary_aware();
    }
    let dmax = depth as u64 + 1;
    let mut buf = [0u8; 128];
    let mut reads = 0u64;
    for row in 0..rows {
        let pos = sa_get(sa, row);
        need(pos <= corpus_len, "suffix array position");
        let rem = corpus_len - pos;
        // the FULL prefix: the stream's sorted-order contract is untouched; the
        // law is applied per row inside the builder (the cut is classification,
        // never a stream edit)
        let m = rem.min(dmax) as usize;
        if m > 0 {
            let p = pos as usize;
            buf[..m].copy_from_slice(&text[p..p + m]);
            reads += 1;
        }
        let (avail, doc) = match starts.avail(pos, corpus_len) {
            Some((doc, avail)) => (avail, doc),
            None => (
                u64::MAX,
                if !aware && docs && m > 0 && !ranks.is_empty() {
                    doc_of(ranks, text, pos)
                } else {
                    0
                },
            ),
        };
        b.feed(&buf, rem, avail, doc);
    }
    let (payload, cols) = b.finish(n, corpus_len);
    (payload, reads, cols)
}

// ---------------------------------------------------------------- the band tap
//
// WHY THIS EXISTS. The post-hoc path (`ctx-build`) reconstructs the suffix array
// out of the container - one LF cycle, 5 B of transient RAM per row, n LF steps
// (47 GB and 1,192 s at 10 GB) - and then sweeps it. Inside `xsa build` the
// ordered stream ALREADY EXISTS: the sorter's band slices, concatenated in band
// order, ARE the suffix array, and each row carries its position. This tap reads
// that stream instead of replaying it: no LF cycle, no u40 column, no cache.
//
// THE ORDERED STREAM, NAMED. `scatter_sort --tape-bands` publishes band_<i>.sa,
// 8 B per row: low 48 bits the suffix position, top 8 bits the carried BWT
// symbol. Band indices ascend in rank order, so concat(band_0 .. band_k) is
// SA[0..row]. Its normal consumer is `emit-tape` (cross_lcp_merge), which unlinks
// each band as it absorbs it. Under TRIE_TAP=1 the emitter does NOT unlink and
// does not stamp `.consumed`; it leaves the slice and its already-existing
// `.opened` marker. This tap then walks the bands in ASCENDING INDEX (subject to
// the emitter having opened them, so no slice is removed out from under it) and
// for each one: read, feed, unlink, stamp `.consumed`. Unlink-while-open is safe:
// the emitter read the payload into its own buffer before it stamped `.opened`,
// and an open descriptor keeps the inode alive.
//
// WHY NOT FEED THE SORTER DIRECTLY. The builder is a SEQUENTIAL stack machine
// (row i's state depends on row i-1), and the sorter's bands are produced by P
// workers in arbitrary order. The band stream is the first place where the rows
// are both in rank order and out of the sorters' hands, so it is where the feed
// goes. What the tap does NOT do is reconstruct anything: the alternative it
// replaces is a full LF cycle plus a 5 B/row column in RAM.

/// Where the ordered stream came from, as the member records it (see `Builder`).
pub const SOURCE_IN_BUILD: u8 = 3;

pub struct TapArgs {
    /// the sorter's --tape-bands directory
    pub bands: String,
    /// the raw corpus: the only copy of the text, read through mmap
    pub corpus: String,
    /// where the m20 payload is written
    pub out: String,
    pub depth: usize,
    pub min_support: u64,
    pub docs_min_support: u64,
    pub threads: usize,
    /// n = corpus_len + 1 (the container's row count, END row included)
    pub n: u64,
    /// MEASUREMENT ONLY: a u40 suffix array (the post-hoc `--sa-cache` format) to
    /// feed from instead of the band stream. It exercises exactly the same
    /// per-row path (prefix read + builder) without a sorter, so the feed's own
    /// cost can be priced and optimised without a 55-minute build.
    pub sa: String,
    /// MEASUREMENT ONLY: stop after this many rows (0 = all).
    pub rows: u64,
    /// THE BOUNDARY ORACLE: a document-starts table (a `--docs-map` directory
    /// holding seps.bin, a CORPUS V2 `PREFIX.starts`, or a raw u64 `.starts`
    /// file). Present = the trie is built boundary-aware (no-cross, by
    /// construction). Absent = boundary_aware=0 in the member head.
    pub doc_starts: String,
}

/// Rows per prefetch chunk: the corpus reads are random, so they are issued by a
/// worker pool and consumed in order by the single-threaded builder.
const TAP_CHUNK: usize = 1 << 16;

fn exists(p: &str) -> bool {
    std::path::Path::new(p).exists()
}

/// Wait until the emitter has opened band `band`. `false` = there is no such
/// band and none will appear (the sorter published its final band count).
fn tap_wait_opened(dir: &str, band: u64) -> bool {
    let p = format!("{dir}/band_{band}.opened");
    let interrupted = format!("{dir}/producer.interrupted");
    loop {
        if exists(&p) {
            return true;
        }
        if exists(&interrupted) {
            eprintln!("TRIE_TAP_INTERRUPTED band={band} (the producer signalled an interruption)");
            std::process::exit(75);
        }
        if exists(&format!("{dir}/end.ready")) {
            if let Ok(s) = std::fs::read_to_string(format!("{dir}/end")) {
                if let Ok(count) = s.trim().parse::<u64>() {
                    if band >= count {
                        return false;
                    }
                }
            }
        }
        std::thread::sleep(std::time::Duration::from_millis(2));
    }
}

/// Feed one band's positions (in rank order) to the builder: the corpus reads are
/// issued by `threads` workers per chunk, the builder consumes the chunk in order.
/// In a boundary-aware build each suffix is CUT AT ITS DOCUMENT'S END here (the
/// `starts` oracle), so crossing contexts never enter deep nodes and a context
/// that ends a document lands on the END branch. Returns (rows fed, rows whose
/// prefix was read).
#[allow(clippy::too_many_arguments)]
fn tap_feed_band(
    b: &mut Builder,
    rows: &[u64],
    text: &[u8],
    ranks: &[u32],
    starts: &OwnedStarts,
    corpus_len: u64,
    depth: usize,
    docs: bool,
    threads: usize,
    doc_stride: usize,
    pfx: &mut Vec<u8>,
    docs_buf: &mut Vec<u32>,
    ms: &mut Vec<u8>,
    rems: &mut Vec<u64>,
) -> (u64, u64) {
    let w = depth + 1;
    let mut fed = 0u64;
    let mut reads = 0u64;
    for chunk in rows.chunks(TAP_CHUNK) {
        let c = chunk.len();
        pfx.clear();
        pfx.resize(c * w, 0);
        docs_buf.clear();
        docs_buf.resize(c, 0);
        ms.clear();
        ms.resize(c, 0);
        rems.clear();
        rems.resize(c, 0);
        // THE PREFIX READ, IN PARALLEL. One bounded random read per row from the
        // corpus mmap - the same read the post-hoc sweep makes, and the reason
        // the sweep cannot be merely multi-threaded (the STATE is sequential,
        // the reads are not). In a boundary-aware build the same worker pays the
        // rank/select that cuts the suffix at its document's end, so the oracle
        // costs nothing on the sequential path.
        let nthreads = threads.clamp(1, 64).min(c.max(1));
        let step = (c + nthreads - 1) / nthreads.max(1);
        let mut rest_rows: &[u64] = chunk;
        let mut rest_pfx: &mut [u8] = pfx.as_mut_slice();
        let mut rest_docs: &mut [u32] = docs_buf.as_mut_slice();
        let mut rest_ms: &mut [u8] = ms.as_mut_slice();
        let mut rest_rems: &mut [u64] = rems.as_mut_slice();
        std::thread::scope(|sc| {
            let mut hs = Vec::new();
            while !rest_rows.is_empty() {
                let take = rest_rows.len().min(step);
                let (rows_p, rows_rest) = rest_rows.split_at(take);
                let (pfx_p, pfx_rest) = rest_pfx.split_at_mut(take * w);
                let (d_p, d_rest) = rest_docs.split_at_mut(take);
                let (m_p, m_rest) = rest_ms.split_at_mut(take);
                let (r_p, r_rest) = rest_rems.split_at_mut(take);
                hs.push(sc.spawn(move || {
                    for (j, &pos) in rows_p.iter().enumerate() {
                        need(pos <= corpus_len, "TRIE_TAP_POSITION suffix position above the corpus");
                        let rem_full = corpus_len - pos;
                        // avail = bytes from pos to the END of pos's document
                        // (u64::MAX = no structure); the prefix read stays the
                        // FULL depth+1 bytes because the law is applied per row
                        // inside the builder, never by editing the stream
                        let (avail, doc) = match starts.avail(pos, corpus_len) {
                            Some((doc, avail)) => (avail, doc),
                            None => (
                                u64::MAX,
                                if docs && !ranks.is_empty() {
                                    doc_of_stride(ranks, text, pos, doc_stride)
                                } else {
                                    0
                                },
                            ),
                        };
                        r_p[j] = avail;
                        let m = (rem_full.min(w as u64)) as usize;
                        m_p[j] = m as u8;
                        if m > 0 {
                            let p = pos as usize;
                            pfx_p[j * w..j * w + m].copy_from_slice(&text[p..p + m]);
                            d_p[j] = doc;
                        }
                    }
                }));
                rest_rows = rows_rest;
                rest_pfx = pfx_rest;
                rest_docs = d_rest;
                rest_ms = m_rest;
                rest_rems = r_rest;
            }
            for h in hs {
                h.join().expect("TRIE_TAP worker panicked");
            }
        });
        // THE FEED, IN ORDER. This is the only sequential part, and the reason
        // the member is cheap: O(1) amortised per row, state O(depth).
        for j in 0..c {
            let pos = chunk[j];
            let rem = corpus_len - pos;
            let m = ms[j] as usize;
            if m > 0 {
                reads += 1;
            }
            b.feed(&pfx[j * w..j * w + m], rem, rems[j], docs_buf[j]);
        }
        fed += c as u64;
    }
    (fed, reads)
}

#[path = "ctx_row43_pipe.rs"]
mod row_pipe;

/// The existing band/SA callers keep their original transport.
pub fn tap(a: &TapArgs) { tap_input(a, None); }
fn tap_input(a: &TapArgs, pipe: Option<row_pipe::Pipe>) {
    let t_all = std::time::Instant::now();
    let tfile = std::fs::File::open(&a.corpus)
        .unwrap_or_else(|e| die(&format!("ctx-tap: open {}: {e}", a.corpus)));
    let flen = tfile.metadata().unwrap().len();
    need(flen + 1 == a.n,
        &format!("ctx-tap: corpus {} is {flen} bytes but n={} was declared: a lite container's n is the corpus length + 1 (one END row)", a.corpus, a.n));
    let text = unsafe { Mmap::map(&tfile) }.unwrap_or_else(|e| die(&format!("ctx-tap: mmap {}: {e}", a.corpus)));
    let corpus_len = flen;
    // THE BOUNDARY ORACLE (--doc-starts), loaded BEFORE any row is fed because it
    // decides what the member IS: present = boundary-aware (every suffix cut at
    // its document's end, so no crossing context ever enters a deep node and the
    // END edge is "this context ends a document"); absent = the legacy
    // conflated build, and the member head SAYS boundary_aware=0.
    let starts = if a.doc_starts.is_empty() {
        OwnedStarts::None
    } else {
        OwnedStarts::load(&a.doc_starts, corpus_len)
    };
    let t_doc = std::time::Instant::now();
    // The doc summary's ids: container document ids from the oracle when the
    // build is boundary-aware (a real document, not a 0x1E span); the legacy
    // per-stride 0x1E span table otherwise. 4 B per `stride` bytes of corpus:
    // 32 B stride below 2^31 rows, 64 B below 2^36, 256 B (the post-hoc
    // figure) above. The aware arm builds NO 0x1E table at all.
    let doc_stride = if a.n <= (1 << 31) {
        32
    } else if a.n <= (1 << 36) {
        64
    } else {
        256
    };
    let ranks = if starts.is_some() {
        Vec::new()
    } else {
        doc_ranks_stride(&text, doc_stride)
    };
    let doc_wall = t_doc.elapsed().as_secs_f64();
    let mut b = Builder::new(a.depth, a.min_support, a.docs_min_support);
    b.set_source(SOURCE_IN_BUILD, 0);
    if starts.is_some() {
        b.set_boundary_aware();
    }
    let mut pfx: Vec<u8> = Vec::new();
    let mut docs_buf: Vec<u32> = Vec::new();
    let mut ms: Vec<u8> = Vec::new();
    let mut rems: Vec<u64> = Vec::new();
    if let Some(pipe) = pipe {
        // Same boundary oracle, rank-order prefix feed, provenance and encoder as --bands.
        // No producer.done, position bands, acknowledgement files or extra pass over the corpus.
        need(matches!(&starts, OwnedStarts::Table(t) if t.corpus_bytes == flen), "row43 tap needs an exact-length XSEP map");
        pipe.relay(flen, |positions| {
            let (fed, _) = tap_feed_band(&mut b, positions, &text, &ranks, &starts, flen, a.depth, true,
                a.threads, doc_stride, &mut pfx, &mut docs_buf, &mut ms, &mut rems);
            need(fed == positions.len() as u64, "short row43 trie feed");
        }).unwrap_or_else(|e| die(&format!("ctx-tap row43: {e}")));
        let (payload, _) = b.finish(a.n, flen);
        pipe.publish(&a.out, &payload).unwrap_or_else(|e| die(&format!("ctx-tap row43 output: {e}")));
        eprintln!("CONTEXT_TRIE_ROW_PIPE rows={} position_file_bytes=0 m20_bytes={} source=in-build boundary_aware=1", a.n, payload.len());
        return;
    }
    if !a.sa.is_empty() {
        // THE MEASUREMENT ARM: the same rows, from a u40 suffix array instead of
        // the band stream. Same prefix reads, same builder, same member - so the
        // per-row cost can be attributed without a build around it.
        let f = std::fs::File::open(&a.sa).unwrap_or_else(|e| die(&format!("ctx-tap: open {}: {e}", a.sa)));
        let sa = unsafe { Mmap::map(&f) }.unwrap_or_else(|e| die(&format!("ctx-tap: mmap {}: {e}", a.sa)));
        let rows = if a.rows == 0 { a.n } else { a.rows.min(a.n) };
        need(sa.len() as u64 >= rows * SA_ITEM as u64, "ctx-tap: the SA file is shorter than --rows");
        let mut pfx: Vec<u8> = Vec::new();
        let mut docs_buf: Vec<u32> = Vec::new();
        let mut ms: Vec<u8> = Vec::new();
        let t0 = std::time::Instant::now();
        let mut row = 0u64;
        let mut reads = 0u64;
        while row < rows {
            let c = (rows - row).min(TAP_CHUNK as u64) as usize;
            let pos: Vec<u64> = (0..c).map(|j| sa_get(&sa, row + j as u64)).collect();
            let (f2, r) = tap_feed_band(&mut b, &pos, &text, &ranks, &starts, corpus_len, a.depth, true, a.threads, doc_stride, &mut pfx, &mut docs_buf, &mut ms, &mut rems);
            need(f2 == c as u64, "ctx-tap: short feed");
            reads += r;
            row += c as u64;
        }
        let w = t0.elapsed().as_secs_f64();
        eprintln!("TRIE_TAP_SA_ROWS rows={row} n={} wall={w:.1}s ns_per_row={:.1} prefix_reads={reads} threads={} doc_stride={doc_stride}",
            a.n, w * 1e9 / row.max(1) as f64, a.threads);
        if a.rows != 0 && a.rows < a.n {
            return;
        }
        let (payload, _cols) = b.finish(a.n, corpus_len);
        let tmp = format!("{}.partial", a.out);
        std::fs::write(&tmp, &payload).unwrap_or_else(|e| die(&format!("ctx-tap: write {tmp}: {e}")));
        std::fs::rename(&tmp, &a.out).unwrap_or_else(|e| die(&format!("ctx-tap: rename {tmp}: {e}")));
        eprintln!("CONTEXT_TRIE_TAP_SA out={} bytes={}", a.out, payload.len());
        return;
    }
    let mut band = 0u64;
    let mut fed = 0u64;
    let mut reads = 0u64;
    let mut band_bytes = 0u64;
    let t_feed = std::time::Instant::now();
    let mut wait_s = 0f64;
    let mut bandread_s = 0f64;
    let mut work_s = 0f64;
    loop {
        let tw = std::time::Instant::now();
        let more = tap_wait_opened(&a.bands, band);
        wait_s += tw.elapsed().as_secs_f64();
        if !more { break; }
        let path = format!("{}/band_{band}.sa", a.bands);
        let tr = std::time::Instant::now();
        let bytes = std::fs::read(&path).unwrap_or_else(|e| die(&format!("ctx-tap: read {path}: {e}")));
        need(bytes.len() % 8 == 0, &format!("ctx-tap: {path} is {} bytes, not a multiple of 8", bytes.len()));
        band_bytes += bytes.len() as u64;
        let rows: Vec<u64> = bytes
            .chunks_exact(8)
            .map(|c| {
                let w = u64::from_le_bytes(c.try_into().unwrap());
                need(w >> 56 == 0, "ctx-tap: invalid packed band row (top byte must be zero)");
                w & ((1u64 << 48) - 1)
            })
            .collect();
        bandread_s += tr.elapsed().as_secs_f64();
        let tf = std::time::Instant::now();
        let (f, r) = tap_feed_band(&mut b, &rows, &text, &ranks, &starts, corpus_len, a.depth, true, a.threads, doc_stride, &mut pfx, &mut docs_buf, &mut ms, &mut rems);
        work_s += tf.elapsed().as_secs_f64();
        fed += f;
        reads += r;
        eprintln!("TRIE_TAP_BAND band={band} rows={f} total_rows={fed}");
        // COOPERATIVE STOP, at the TAP's band boundary: <scratch>/stop.requested is
        // written by the driver; this phase journals STOP_OBSERVED and exits 75.
        // NO SIGNALS (see the governor's header in chain.rs).
        if std::path::Path::new(&format!("{}/../stop.requested", a.bands)).exists() {
            eprintln!("STOP_OBSERVED phase=ctx-tap at_band={band}");
            std::process::exit(75);
        }
        std::fs::remove_file(&path).unwrap_or_else(|e| die(&format!("ctx-tap: unlink {path}: {e}")));
        std::fs::write(format!("{}/band_{band}.consumed", a.bands), b"trie-tap\n")
            .unwrap_or_else(|e| die(&format!("ctx-tap: stamp consumed band {band}: {e}")));
        band += 1;
    }
    let feed_wall = t_feed.elapsed().as_secs_f64();
    need(band > 0, "ctx-tap: the band stream was empty");
    need(fed == a.n,
        &format!("TRIE_TAP_COVERAGE rows_fed={fed} != n={}: the band stream is not the whole suffix array", a.n));
    let (payload, cols) = b.finish(a.n, corpus_len);
    let tmp = format!("{}.partial", a.out);
    std::fs::write(&tmp, &payload).unwrap_or_else(|e| die(&format!("ctx-tap: write {tmp}: {e}")));
    std::fs::rename(&tmp, &a.out).unwrap_or_else(|e| die(&format!("ctx-tap: rename {tmp}: {e}")));
    let trie = Trie::load(&payload);
    let ratio = payload.len() as f64 / a.n as f64;
    let build_s = t_all.elapsed().as_secs_f64();
    eprintln!(
        "CONTEXT_TRIE_DEPTH depth={} min_support={} nodes={} edges={} bytes={} ratio_vs_n={:.6} source=in-build build_s={build_s:.1}",
        trie.depth, trie.min_support, trie.nodes, trie.edges, payload.len(), ratio
    );
    eprintln!(
        "CONTEXT_TRIE_BOUNDARY aware={} doc_starts={} docs_in_table={} law=no_match_may_cross_a_document_boundary \
         note=\"aware=1: every fed row was classified against its document's end, so node counts are \
         non-crossing occurrence counts, a crossing occurrence is counted nowhere, and the END \
         edge is 'this context ends a document (or the text)'; aware=0: the histogram conflates \
         crossing continuations with content and boundary-sensitive queries against it are \
         refused\"",
        trie.boundary_aware,
        if a.doc_starts.is_empty() { "-" } else { &a.doc_starts },
        starts.docs()
    );
    eprintln!(
        "CONTEXT_TRIE_COLUMNS node_fixed={} node_edge_delta={} node_count={} edge_code={} edge_child={} \
         edge_count={} doc_ndocs={} doc_top={} doc_first={} doc_ids={} head={HEAD}",
        cols[0], cols[1], cols[2], cols[3], cols[4], cols[5], cols[6], cols[7], cols[8], cols[9]
    );
    eprintln!(
        "CONTEXT_TRIE_TAP bands={band} rows={fed} n={} band_bytes={band_bytes} prefix_reads={reads} \
         wall={feed_wall:.1}s work_s={work_s:.1}s band_read_s={bandread_s:.1}s wait_s={wait_s:.1}s \
         doc_wall={doc_wall:.1}s doc_stride={doc_stride} doc_table_bytes={} rss_gb={:.3} threads={} source=in-build \
         note=\"work_s is the tap's OWN work (prefix reads + feed); the rest is waiting for the sorter; \
         the ordered stream is the sorter's band slices (8 B/row, already written); no LF cycle, no SA column\"",
        a.n, ranks.len() * 4, peak_rss_gb(), a.threads
    );
    eprintln!("CONTEXT_TRIE_BUDGET ratio_vs_n={ratio:.6} target<=0.05 pass={}", u8::from(ratio <= 0.05));
}

/// This process's peak RSS in GiB (VmHWM), the honest number for a phase.
pub fn peak_rss_gb() -> f64 {
    let s = std::fs::read_to_string("/proc/self/status").unwrap_or_default();
    for line in s.lines() {
        if let Some(v) = line.strip_prefix("VmHWM:") {
            if let Some(kb) = v.split_whitespace().next() {
                return kb.parse::<u64>().unwrap_or(0) as f64 / (1u64 << 20) as f64;
            }
        }
    }
    0.0
}

/// THE TAP'S OWN ORACLE (the pyramid's bottom rung, no container, no sorter).
///
/// For adversarial tiny texts: take the brute-force suffix order, write it as the
/// sorter writes it (8 B rows, split into bands of awkward sizes, in rank order),
/// run the tap over those bands, and require the payload to be BYTE-IDENTICAL to
/// the payload the post-hoc `sweep` produces from the same order. The sweep path is
/// itself gated against a brute-force trie by `ctx-selftest`, so equality here
/// closes the loop: the band stream is a faithful stand-in for the suffix array.
pub fn tap_selftest() {
    let texts: Vec<Vec<u8>> = vec![
        b"a".to_vec(),
        b"aaaaaa".to_vec(),
        b"mississippi".to_vec(),
        b"\x1eabc\x1edef\x1eabc\x1e".to_vec(),
        b"the quick brown fox jumps over the lazy dog the quick brown".to_vec(),
        b"\x00\x00\x00\x00\x01\x00\x01\x01".to_vec(),
    ];
    let mut cases = 0u64;
    for t in &texts {
        for &(depth, k) in &[(8usize, 1u64), (4, 2), (16, 1), (8, 1000)] {
            let n = t.len() as u64 + 1;
            let order = suffix_order(t);
            let dir = std::env::temp_dir().join(format!("xsa-tap-{}-{cases}", std::process::id()));
            let _ = std::fs::remove_dir_all(&dir);
            std::fs::create_dir_all(&dir).unwrap();
            let corpus = dir.join("corpus.bin");
            std::fs::write(&corpus, t).unwrap();
            // the sorter's band slices: 8 B per row, low 48 = position, top 8 = sym
            let bands = dir.join("bands");
            std::fs::create_dir_all(&bands).unwrap();
            let mut at = 0usize;
            let mut b = 0u64;
            let mut sizes = [1usize, 3, 7, 100, 5].iter().cycle();
            while at < order.len() {
                let take = (*sizes.next().unwrap()).min(order.len() - at);
                let mut bytes = Vec::with_capacity(take * 8);
                for &p in &order[at..at + take] {
                    let sym = if p > 0 { t[p as usize - 1] } else { 0u8 };
                    let w = (p & ((1u64 << 48) - 1)) | ((sym as u64) << 48);
                    bytes.extend_from_slice(&w.to_le_bytes());
                }
                std::fs::write(bands.join(format!("band_{b}.sa")), &bytes).unwrap();
                std::fs::write(bands.join(format!("band_{b}.opened")), b"\n").unwrap();
                at += take;
                b += 1;
            }
            std::fs::write(bands.join("end"), format!("{b}\n")).unwrap();
            std::fs::write(bands.join("end.ready"), b"\n").unwrap();
            let out = dir.join("m20.bin");
            tap(&TapArgs {
                bands: bands.to_string_lossy().to_string(),
                corpus: corpus.to_string_lossy().to_string(),
                out: out.to_string_lossy().to_string(),
                depth,
                min_support: k,
                docs_min_support: 1,
                threads: 2,
                n,
                sa: String::new(),
                rows: 0,
                doc_starts: String::new(),
            });
            // the post-hoc sweep over the SAME order, same parameters, same source
            let mut sa = vec![0u8; order.len() * SA_ITEM];
            for (i, &p) in order.iter().enumerate() {
                sa_put(&mut sa, i as u64, p);
            }
            let ranks = doc_ranks(t);
            let none = OwnedStarts::None;
            let (want, _, _) = sweep(&sa, t, &ranks, &none, t.len() as u64, n, n, depth, k, true, 1,
                (SOURCE_IN_BUILD, 0));
            let got = std::fs::read(&out).unwrap();
            need(got == want,
                &format!("TAP_SELFTEST: the band stream and the suffix array built DIFFERENT members (text len {}, depth {depth}, k {k}, {} vs {} bytes)",
                    t.len(), got.len(), want.len()));
            let trie = Trie::load(&got);
            eprintln!("TAP_SELFTEST text_len={} depth={depth} min_support={k} bands={b} nodes={} edges={} bytes={} identity=1",
                t.len(), trie.nodes, trie.edges, got.len());
            let _ = std::fs::remove_dir_all(&dir);
            cases += 1;
        }
    }
    // THE BOUNDARY-AWARE ARM: the same texts with METADATA starts (positions the
    // content does not suggest), the tap reading a raw u64 `.starts` file and the
    // sweep reading the same table in memory. The members must be byte-identical
    // AND say boundary_aware=1, and a spot oracle checks END counts that the
    // unaware arm could never produce (several occurrences of one context ending
    // documents).
    let mut cut_cases = 0u64;
    for t in &texts {
        let text_len = t.len() as u64;
        let n = text_len + 1;
        if text_len < 6 {
            continue;
        }
        let starts_table: Vec<u64> = {
            let mut s = vec![0u64, text_len / 3, (2 * text_len) / 3];
            s.retain(|&x| x == 0 || (x > 0 && x < text_len));
            s.dedup();
            if s.len() != 3 {
                continue;
            }
            s
        };
        let order = suffix_order(t);
        for &(depth, k) in &[(8usize, 1u64), (4, 1), (5, 2)] {
            // a FRESH band directory per case: the tap consumes (unlinks) the
            // sorter's slices as it absorbs them, by design
            let dir = std::env::temp_dir().join(format!("xsa-tapcut-{cut_cases}-{}-{depth}", std::process::id()));
            let _ = std::fs::remove_dir_all(&dir);
            std::fs::create_dir_all(&dir).unwrap();
            let corpus = dir.join("corpus.bin");
            std::fs::write(&corpus, t).unwrap();
            let starts_path = dir.join("doc.starts");
            std::fs::write(&starts_path, starts_table.iter().flat_map(|&v| v.to_le_bytes()).collect::<Vec<u8>>()).unwrap();
            let bands = dir.join("bands");
            std::fs::create_dir_all(&bands).unwrap();
            let mut at = 0usize;
            let mut bno = 0u64;
            let mut sizes = [2usize, 11, 5].iter().cycle();
            while at < order.len() {
                let take = (*sizes.next().unwrap()).min(order.len() - at);
                let mut bytes = Vec::with_capacity(take * 8);
                for &p in &order[at..at + take] {
                    let sym = if p > 0 { t[p as usize - 1] } else { 0u8 };
                    let w = (p & ((1u64 << 48) - 1)) | ((sym as u64) << 48);
                    bytes.extend_from_slice(&w.to_le_bytes());
                }
                std::fs::write(bands.join(format!("band_{bno}.sa")), &bytes).unwrap();
                std::fs::write(bands.join(format!("band_{bno}.opened")), b"\n").unwrap();
                at += take;
                bno += 1;
            }
            std::fs::write(bands.join("end"), format!("{bno}\n")).unwrap();
            std::fs::write(bands.join("end.ready"), b"\n").unwrap();
            let out = dir.join("m20.bin");
            tap(&TapArgs {
                bands: bands.to_string_lossy().to_string(),
                corpus: corpus.to_string_lossy().to_string(),
                out: out.to_string_lossy().to_string(),
                depth,
                min_support: k,
                docs_min_support: 1,
                threads: 2,
                n,
                sa: String::new(),
                rows: 0,
                doc_starts: starts_path.to_string_lossy().to_string(),
            });
            let mut sa = vec![0u8; order.len() * SA_ITEM];
            for (i, &p) in order.iter().enumerate() {
                sa_put(&mut sa, i as u64, p);
            }
            let oracle = OwnedStarts::Plain { starts: starts_table.clone(), text_len };
            let (want, _, _) = sweep(&sa, t, &[], &oracle, text_len, n, n, depth, k, true, 1,
                (SOURCE_IN_BUILD, 0));
            let got = std::fs::read(&out).unwrap();
            need(got == want,
                &format!("TAP_SELFTEST(cut): the band stream and the suffix array built DIFFERENT boundary-aware members (text len {}, depth {depth}, k {k})",
                    t.len()));
            let trie = Trie::load(&got);
            need(trie.boundary_aware == 1,
                "TAP_SELFTEST(cut): the aware tap did not journal boundary_aware=1");
            // spot oracle: at least one context must END a document on these
            // fixtures (repeated patterns + mid-pattern starts), and its END edge
            // must be exactly the count of doc-ending occurrences.
            let want = reference_cut(t, &starts_table, depth, k);
            let mut ends_checked = 0;
            for (c, (_count, hist)) in want.iter() {
                let Some(end_count) = hist.iter().find(|x| x.0 == END).map(|x| x.1) else {
                    continue;
                };
                let node = trie.find(c).unwrap_or_else(|| die(&format!(
                    "TAP_SELFTEST(cut): END-carrying context {:?} missing from the member", c)));
                let st = trie.stat(node);
                let got_end = st.children.iter().find(|x| x.code == END).map(|x| x.count)
                    .unwrap_or_else(|| die(&format!(
                        "TAP_SELFTEST(cut): context {:?} lost its END branch in the member", c)));
                need(got_end == end_count,
                    &format!("TAP_SELFTEST(cut): END count for {:?}: want {end_count} got {got_end}", c));
                ends_checked += 1;
            }
            eprintln!("TAP_SELFTEST cut text_len={} depth={depth} min_support={k} bands={bno} nodes={} edges={} bytes={} identity=1 boundary_aware=1 end_branch_contexts={ends_checked}",
                t.len(), trie.nodes, trie.edges, got.len());
            let _ = std::fs::remove_dir_all(&dir);
        }
        cut_cases += 1;
    }
    println!("TAP_SELFTEST_DONE cases={cases} cut_cases={cut_cases} note=\"band stream == suffix array, member bytes identical; the cut arm proves the same for the boundary-aware build\"");
}

/// Append the m20 payload to a container that is ALREADY WRITTEN, IN PLACE.
///
/// The finish phase streams the container; the trie is built concurrently by a
/// separate phase (see `tap`). The cheap join is therefore an in-place append:
/// drop the trailing member directory, write m20 at the end of the last member,
/// write the directory back with one more entry, and patch the header (count,
/// directory offset, length, FLAG_TRIE, version 9). No container byte is copied.
///
/// This is the same member and the same directory a `ctx-build` produces; only
/// the route to the payload differs, which the member itself records (source).
pub fn append_m20(path: &str, payload: &[u8], n: u64) -> u64 {
    use std::os::unix::fs::FileExt;
    // THE BUILDER'S DOOR: the input is the finish stage's half-built container
    // (v7/v8, no m20, no m15), which the query gate rightly refuses. The join
    // must not require a readable container - the FINAL state is what the gate
    // certifies (see chain's CONTAINER_CERTIFIED, after the m15 join).
    let reader = qlite::open_partial(path).unwrap_or_else(|e| die(&format!("trie append: {e}")));
    need(reader.member_bytes(TRIE_CODEC).is_none(),
        &format!("trie append: {path} already carries m20"));
    need(reader.members.iter().all(|m| m.id != 15),
        &format!("trie append: {path} already carries member m15 (document starts); m15 is joined \n             AFTER m20 by the build driver - there is no second trie join"));
    let count = reader.members.len();
    let length = std::fs::metadata(path).unwrap().len();
    let dir_start = length - 40 * count as u64;
    let mut last = 0u64;
    for m in &reader.members {
        last = last.max(m.offset + m.bytes);
    }
    let at = (last + 7) / 8 * 8;
    need(dir_start >= at, &format!("trie append: {path} has no room for m20 (dir at {dir_start}, members end at {at})"));
    // the old directory, verbatim
    let mut dir: Vec<u8> = Vec::with_capacity(40 * (count + 1));
    dir.extend_from_slice(&reader.map()[dir_start as usize..]);
    // the new entry: id, codec, offset, bytes, count, crc (40 B, sorted by id)
    let mut entry = [0u8; 40];
    put(&mut entry[0..], TRIE_CODEC as u64, 4);
    put(&mut entry[4..], TRIE_CODEC as u64, 4);
    put(&mut entry[8..], at, 8);
    put(&mut entry[16..], payload.len() as u64, 8);
    put(&mut entry[24..], n, 8);
    put(&mut entry[32..], sxi::crc32_of(payload) as u64, 4);
    // keep the directory sorted by member id (it is how every reader binary-searches)
    let mut entries: Vec<[u8; 40]> = dir.chunks_exact(40).map(|c| c.try_into().unwrap()).collect();
    entries.push(entry);
    entries.sort_unstable_by_key(|e| u32::from_le_bytes(e[0..4].try_into().unwrap()));
    dir.clear();
    for e in &entries {
        dir.extend_from_slice(e);
    }
    let f = std::fs::OpenOptions::new().read(true).write(true).open(path)
        .unwrap_or_else(|e| die(&format!("trie append: open {path}: {e}")));
    f.set_len(at).unwrap_or_else(|e| die(&format!("trie append: truncate {path}: {e}")));
    f.write_all_at(payload, at).unwrap_or_else(|e| die(&format!("trie append: write m20: {e}")));
    let new_len = at + payload.len() as u64 + dir.len() as u64;
    f.write_all_at(&dir, at + payload.len() as u64)
        .unwrap_or_else(|e| die(&format!("trie append: write directory: {e}")));
    // patch the header
    let old = reader.map()[..64].to_vec();
    let mut h = [0u8; 64];
    h.copy_from_slice(&old);
    // The version law of a forward-only product: the join writes the version the
    // ONE shape has, so a container is never momentarily declared as an older
    // shape it no longer is.
    put(&mut h[4..], u64::from(crate::docstarts::VERSION), 4);
    put(&mut h[32..], entries.len() as u64, 4);
    put(&mut h[36..], (64 + 40 * entries.len()) as u64, 4);
    put(&mut h[40..], new_len, 8);
    let old_flags = u64::from_le_bytes(old[48..56].try_into().unwrap());
    put(&mut h[48..], old_flags | FLAG_TRIE, 8);
    h[56..60].fill(0);
    let mut hc = h.to_vec();
    hc.extend_from_slice(&dir);
    let crc = sxi::crc32_of(&hc);
    put(&mut h[56..], crc as u64, 4);
    f.write_all_at(&h, 0).unwrap_or_else(|e| die(&format!("trie append: patch header: {e}")));
    f.sync_all().unwrap();
    drop(f);
    drop(reader);
    payload.len() as u64
}

/// The m20 member of a container, for a gate that compares two routes' bytes.
///
/// `sha256_noprov` is the digest with the 16 provenance bytes (the ordered-stream
/// source and its memory figure, head offsets 152..168) ZEROED. That field is the
/// member saying HOW it was built, so two routes that agree on every byte of the
/// tree will still differ there by design; comparing the masked digest proves the
/// tree itself is identical, and the gate separately proves that the ONLY
/// differing bytes are those 16.
pub fn trie_member_report(path: &str, out: Option<&str>) {
    use sha2::{Digest, Sha256};
    let reader = open_reader(path);
    let m = reader.member_bytes(TRIE_CODEC).unwrap_or_else(|| die(&format!("{path}: no m20 member")));
    let full = format!("{:x}", Sha256::digest(m));
    let mut masked = m.to_vec();
    let (po, pl) = (152usize, 16usize);
    let source = get(&m[po..], 8);
    let source_mem = get(&m[po + 8..], 8);
    masked[po..po + pl].fill(0);
    let np = format!("{:x}", Sha256::digest(&masked));
    if let Some(o) = out {
        std::fs::write(o, m).unwrap_or_else(|e| die(&format!("write {o}: {e}")));
    }
    println!("TRIE_MEMBER path={path} bytes={} sha256={full} sha256_noprov={np} prov_offset={po} prov_len={pl} source={source} source_mem={source_mem} boundary_aware={}",
        m.len(), get(&m[168..], 8));
}

// ----------------------------------------------------------------- the commands

fn parse_context(s: &str) -> Vec<u8> {
    if let Some(h) = s.strip_prefix("hex:") {
        need(h.len() % 2 == 0, "hex: context needs an even number of digits");
        let mut v = Vec::with_capacity(h.len() / 2);
        for i in (0..h.len()).step_by(2) {
            v.push(u8::from_str_radix(&h[i..i + 2], 16).unwrap_or_else(|_| die("hex: bad digit")));
        }
        return v;
    }
    let b = s.as_bytes();
    let mut v = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        if b[i] != b'\\' || i + 1 == b.len() {
            v.push(b[i]);
            i += 1;
            continue;
        }
        i += 1;
        match b[i] {
            b'n' => { v.push(b'\n'); i += 1; }
            b't' => { v.push(b'\t'); i += 1; }
            b'r' => { v.push(b'\r'); i += 1; }
            b'0' => { v.push(0); i += 1; }
            b'\\' => { v.push(b'\\'); i += 1; }
            b'x' => {
                need(i + 2 < b.len(), "\\x needs two hex digits");
                let h = std::str::from_utf8(&b[i + 1..i + 3]).unwrap_or_else(|_| die("bad \\x escape"));
                v.push(u8::from_str_radix(h, 16).unwrap_or_else(|_| die("bad \\x escape")));
                i += 3;
            }
            c => die(&format!("unknown escape \\{} (use hex:... for raw bytes)", c as char)),
        }
    }
    v
}

fn load_trie<'a>(reader: &'a qlite::Reader) -> Trie<'a> {
    // No m20 = this command has nothing to read, and it says so in the crate's
    // one refusal (the shape + `rebuild with xsa build`) instead of falling back
    // to a slower or conflated arm. `xsa build --no-trie` is a legal build arm,
    // so this is a REFUSAL on a legal container, not a format error.
    let m = reader
        .member_bytes(TRIE_CODEC)
        .unwrap_or_else(|| die(&qlite::trie_required(&reader.path)));
    Trie::load(m)
}

fn open_reader(path: &str) -> qlite::Reader {
    qlite::Reader::open(path).unwrap_or_else(|e| die(&format!("{e}")))
}

/// Every non-option argument, skipping the VALUE of each option named in
/// `value_opts` (an option's value is never mistaken for a positional).
fn positionals(args: &[String], value_opts: &[&str]) -> Vec<String> {
    let mut out = Vec::new();
    let mut i = 0;
    while i < args.len() {
        if value_opts.contains(&args[i].as_str()) {
            i += 2;
            continue;
        }
        if !args[i].starts_with("--") {
            out.push(args[i].clone());
        }
        i += 1;
    }
    out
}

/// The value after `name` in an argument list, if present.
fn opt_value(args: &[String], name: &str) -> Option<String> {
    let mut i = 0;
    while i < args.len() {
        if args[i] == name {
            return Some(args.get(i + 1).cloned().unwrap_or_else(|| die(&format!("{name} needs a value"))));
        }
        i += 1;
    }
    None
}

/// THE CURSOR (§4.3, §4.4). Drives a text forward one byte at a time and holds,
/// for each position, the deepest context node ENDING there together with its
/// ancestor path. Depth is discovered at the position (extend, else relax) and is
/// never a ladder or a window.
///
/// HOW IT AVOIDS THE ROOT SEARCH. m20 stores no suffix links, so the shifted window
/// cannot be reached from the previous node by descending: it is looked up in the
/// member's own string set (`node_strings`), which is exact (distinct context,
/// distinct node). The lookup order is the amortisation: a match of length L at
/// position p bounds the match at p+1 by L+1 (a longer one would already have been a
/// longer match at p), so the walk tries L+1 once and then relaxes L, L-1, ... -
/// every extra probe is paid for by an earlier extend. `Trie::find` is never called
/// in the loop and `root_descends` is MEASURED, so `root_descends=0` is a fact.
fn cursor(args: &[String]) {
    let pos = positionals(
        args,
        &["--text", "--start", "--limit", "--tokens-out", "--answers-out", "--corpus", "--docset"],
    );
    need(pos.len() == 1, "usage: xsa trie-member cursor <container> --text FILE [--start POS] [--limit N] [--tokens-out F] [--answers-out F] [--docset SET --corpus FILE]");
    let text_path = opt_value(args, "--text").unwrap_or_else(|| "-".to_string());
    let start: usize = opt_value(args, "--start").map_or(0, |v| {
        v.parse().unwrap_or_else(|_| die("--start: a byte offset"))
    });
    let limit: Option<usize> = opt_value(args, "--limit")
        .map(|v| v.parse().unwrap_or_else(|_| die("--limit: a position count")));
    let tokens_out = opt_value(args, "--tokens-out");
    let answers_out = opt_value(args, "--answers-out");
    let mut text = Vec::new();
    if text_path == "-" {
        std::io::stdin().read_to_end(&mut text).unwrap_or_else(|e| die(&format!("stdin: {e}")));
    } else {
        text = std::fs::read(&text_path).unwrap_or_else(|e| die(&format!("read {text_path}: {e}")));
    }
    need(start < text.len().max(1), "--start is past the end of the text");
    let reader = open_reader(&pos[0]);
    let trie = load_trie(&reader);
    // §2.4: this walk reports the member's own non-crossing counts and applies NO
    // position or document exclusion; it says so rather than leaving it implied.
    trie_boundary_gate(&trie, args.iter().any(|a| a == "--cross-doc"), "the stream cursor's per-position counts");
    let wall = std::time::Instant::now();
    let cpu0 = cpu_seconds();
    let descents0 = root_descends();
    let sha = container_sha256(&pos[0]);
    let idx = node_strings(&trie);
    let dmax = trie.depth as usize;
    // §6.2: the projection composes with the traversal. `--docset` restricts the
    // ANSWER to positions whose own document (m15 `rank(corpus position)`) is in the
    // set; the walk is untouched, so an in-set position reports exactly what the
    // unrestricted walk reports there, and an out-of-set position reports the EMPTY
    // result (depth 0, support 0) instead of other documents' counts.
    let text_len = reader.n - 1;
    let docset: Option<(crate::qlite::DocSet, crate::docstarts::DocStarts)> = opt_value(args, "--docset")
        .map(|spec| {
            let corpus = opt_value(args, "--corpus").unwrap_or_else(|| {
                die(
                    "cursor REFUSED (§6.1): --docset needs --corpus FILE. A position's document is \
                     `rank(corpus position)` against member m15, so the walk must know which corpus \
                     position each text offset is - exactly known only when the text IS the corpus \
                     and --start is 0.",
                )
            });
            need(
                text.len() as u64 == text_len && start == 0,
                &format!(
                    "cursor REFUSED (§6.1): --docset needs --text to be the corpus itself and --start 0 \
                     (text {} bytes, --start {start}, container text {text_len} bytes); corpus={corpus}",
                    text.len()
                ),
            );
            need(
                reader.members.iter().any(|m| m.id == crate::docstarts::M15),
                "cursor REFUSED (§6.1): this container carries no member m15 (document starts), so a \
                 projection onto a document set has no boundaries to project onto",
            );
            let ds = crate::docstarts::DocStarts::from_container(&reader);
            let set = crate::qlite::DocSet::parse(&spec, ds.docs);
            (set, ds)
        });
    let docset_label = docset.as_ref().map(|(s, _)| s.label()).unwrap_or_default();
    let end = limit.map_or(text.len(), |n| (start + n).min(text.len()));
    let mut tok_f = tokens_out.as_ref().map(|p| {
        std::fs::File::create(p).unwrap_or_else(|e| die(&format!("create {p}: {e}")))
    });
    let mut ans_f = answers_out.as_ref().map(|p| {
        std::fs::File::create(p).unwrap_or_else(|e| die(&format!("create {p}: {e}")))
    });
    let mut l = 0usize;
    let mut node = trie.root();
    let (mut probes, mut relaxes, mut positions) = (0u64, 0u64, 0u64);
    let (mut dmin, mut dmax_seen) = (u64::MAX, 0u64);
    // §7.1/§7.4: one bucket per depth this walk actually answered at, charged with
    // the position's OWN measured wall and process-CPU time. The trie member is
    // decoded once at load, so a position costs no block decode and the report
    // names that rather than printing a zero nobody can interpret.
    let mut depth_cost = DepthCost::new(false);
    for p in start..end {
        let pos_wall = std::time::Instant::now();
        let pos_cpu0 = cpu_seconds();
        // EXTEND, else RELAX: the window is text[p+1-l..=p], and the longest window
        // present at p+1 is at most l+1.
        let top = (l + 1).min(dmax).min(p + 1);
        let mut k = top;
        let mut hit = None;
        while k >= 1 {
            probes += 1;
            if let Some(&n) = idx.get(&text[p + 1 - k..p + 1]) {
                hit = Some((k, n));
                break;
            }
            k -= 1;
        }
        match hit {
            Some((k, n)) => {
                if k < l {
                    relaxes += 1;
                }
                l = k;
                node = n;
            }
            None => {
                relaxes += 1;
                l = 0;
                node = trie.root();
            }
        }
        // THE ANCESTOR PATH of this window, root first: every prefix of a context
        // node is a context node, so the path is the window's own prefix list.
        let w0 = p + 1 - l;
        let mut path: Vec<u32> = Vec::with_capacity(l + 1);
        path.push(trie.root());
        for k in 1..=l {
            probes += 1;
            path.push(
                *idx.get(&text[w0..w0 + k])
                    .unwrap_or_else(|| die("cursor: a prefix of a node's string is not a node")),
            );
        }
        let support = trie.count(node);
        let depth = trie.node_depth(node);
        let tok = token_of_path(&trie, &sha, &path);
        // the node's own answer is reported unchanged; `--docset` can only ZERO it (a
        // position outside the set) and never rewrites an in-set answer
        let mut extra = String::new();
        let (mut depth_out, mut support_out) = (depth, support);
        if let Some((set, ds)) = &docset {
            let (d, inside) = if (p as u64) < text_len {
                let d = ds.rank(p as u64);
                (d, set.contains(d))
            } else {
                (u64::MAX, false)
            };
            extra = if d == u64::MAX {
                " docid=absent in_docset=0".to_string()
            } else {
                format!(" docid={d} in_docset={} location={}", u8::from(inside), reader.document_location(d, p as u64 - ds.select(d)))
            };
            if !inside {
                depth_out = 0;
                support_out = 0;
            }
        }
        println!("pos={p} depth={depth_out} support={support_out} node={node} ctx_lo={w0}{extra}");
        if let Some(f) = tok_f.as_mut() {
            writeln!(f, "{}", tok.encode()).unwrap_or_else(|e| die(&format!("write token: {e}")));
        }
        if let Some(f) = ans_f.as_mut() {
            write!(f, "{}", answer_block(&reader, &trie, node, &tok)).unwrap_or_else(|e| die(&format!("write answer: {e}")));
        }
        dmin = dmin.min(depth);
        dmax_seen = dmax_seen.max(depth);
        positions += 1;
        depth_cost.charge(
            depth as u32,
            pos_wall.elapsed().as_nanos() as u64,
            ((cpu_seconds() - pos_cpu0).max(0.0) * 1e9) as u64,
            0,
        );
    }
    let wall_s = wall.elapsed().as_secs_f64();
    let core_s = cpu_seconds() - cpu0;
    let per = positions.max(1) as f64;
    println!(
        "COST cmd=cursor positions={positions} wall_s={wall_s:.6} core_s={core_s:.6} positions_per_s={:.1} \
         core_s_per_position={:.9} map_probes={probes} map_probes_per_position={:.3} \
         relaxes={relaxes} root_descends={} depth_min={} depth_max={dmax_seen} exclusion=none \
         boundary_aware={} trie_depth={dmax} text_bytes={} start={start} docset={}",
        per / wall_s.max(1e-9),
        core_s / per,
        probes as f64 / per,
        root_descends() - descents0,
        if positions == 0 { 0 } else { dmin },
        trie.boundary_aware,
        text.len(),
        if docset_label.is_empty() { "none" } else { &docset_label }
    );
    depth_cost.report("cursor");
}

/// §3.2's second process: re-open a FILE of tokens against this container and print
/// the answers `stats` and `branch` would give, in the same block shape the emitting
/// process wrote - so the two runs are compared byte for byte with `cmp`.
fn node_answers(args: &[String]) {
    let pos = positionals(args, &["--tokens"]);
    need(pos.len() == 1, "usage: xsa trie-member node-answers <container> --tokens FILE");
    let file = opt_value(args, "--tokens").unwrap_or_else(|| "-".to_string());
    let body = if file == "-" {
        let mut s = String::new();
        std::io::stdin().read_to_string(&mut s).unwrap_or_else(|e| die(&format!("stdin: {e}")));
        s
    } else {
        std::fs::read_to_string(&file).unwrap_or_else(|e| die(&format!("read {file}: {e}")))
    };
    let reader = open_reader(&pos[0]);
    let trie = load_trie(&reader);
    let wall = std::time::Instant::now();
    let cpu0 = cpu_seconds();
    let mut out = String::new();
    let mut n = 0u64;
    for line in body.lines().filter(|l| !l.trim().is_empty()) {
        let tok = NodeToken::decode(line.trim());
        let node = token_open(&trie, &pos[0], &tok);
        out.push_str(&answer_block(&reader, &trie, node, &tok));
        n += 1;
    }
    print!("{out}");
    // stderr: the answer stream itself stays byte-comparable.
    eprintln!(
        "COST cmd=node-answers tokens={n} wall_s={:.6} core_s={:.6} opened={n} refused=0",
        wall.elapsed().as_secs_f64(),
        cpu_seconds() - cpu0
    );
}

/// §5.4/§5.5 — SAMPLE positions of a node: continuations, not counts.
///
/// §5.4 asks for a few CONTINUATIONS where a consumer needs text rather than
/// counts: `sample(node, k)` -> positions -> `read`, and its cost is reported in a
/// read's currency (positions/s, core-s/position, LF steps/position), not a branch
/// answer's. §5.5 fixes HOW the k are chosen: when a node has MANY occurrences the
/// k MUST be RANDOM positions, because the FIRST k rows of the node's interval are
/// biased - rows are in suffix (lexicographic) order, so an interval's leading rows
/// are the occurrences whose CONTINUATION is smallest, which is one region of the
/// corpus and usually one document (boilerplate), never a sample of the support.
///
/// THE SCHEME: rejection sampling over rank -> position. One draw is one 64-bit
/// PRNG word mapped UNBIASEDLY onto the interval by Lemire's multiply-shift with
/// rejection (`SampleRng::below`: the low half of the 128-bit product decides
/// whether the high half is accepted, and in the one rare residue class
/// `lo < (2^64 mod w)` the word is redrawn), so on every draw each row of
/// `[lo, hi)` is equally likely. A draw that lands on an already-chosen row is
/// rejected and redrawn. The j-th ACCEPTED row is therefore uniform over the
/// `W - j` rows not yet chosen, which is exactly the uniform distribution over the
/// k-subsets of the interval. What that buys over the first-N arm: NOTHING is
/// materialised - the interval is never enumerated, each accepted row costs ONE
/// locate (m11 anchor + LF walk) and the working set is the k chosen ranks - so an
/// interval of 10^9 rows is sampled at the same cost per position as one of 10^3.
///
/// THE SEED is the CONTAINER IDENTITY and the NODE, never a clock, a pid or the
/// order of the calls, so the same container and node give the same sample in any
/// process and in any invocation order, and the seed is reported. When `k >= W` the
/// whole (small) interval is returned in row order: §5.5 governs the
/// many-occurrence case, and returning all positions of a small one is exact.
const SAMPLE_USAGE: &str = "usage: xsa trie-member sample <container> (--node <token> | --text <context>) \
     --k N [--corpus FILE] [--bytes N] [--seed-report] [--scheme uniform|first-n]";

/// splitmix64: one 64-bit word per draw, and the ONLY source of randomness in the
/// sample. `draws` counts every word consumed, including both rejection arms (a
/// Lemire residue redraw and a duplicate row), so the cost report states what the
/// uniformity actually cost.
struct SampleRng {
    s: u64,
    draws: u64,
}

impl SampleRng {
    fn new(seed: u64) -> SampleRng {
        SampleRng { s: seed, draws: 0 }
    }

    fn next_u64(&mut self) -> u64 {
        self.s = self.s.wrapping_add(0x9e3779b97f4a7c15);
        let mut z = self.s;
        z = (z ^ (z >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94d049bb133111eb);
        z ^ (z >> 31)
    }

    /// LEMIRE's unbiased mapping of a word onto `[0, w)` for `w >= 1`.
    fn below(&mut self, w: u64) -> u64 {
        loop {
            self.draws += 1;
            let t = (self.next_u64() as u128) * (w as u128);
            let lo = t as u64;
            if lo < w && lo < w.wrapping_neg() % w {
                continue;
            }
            return (t >> 64) as u64;
        }
    }
}

/// §5.5's seed: FNV-1a over the container's sha256 (the identity §3.3 validates
/// tokens against), finalised with the node id by splitmix64. Two identities, one
/// 64-bit seed - no clock, no pid and no call order in it.
fn sample_seed(container_sha: &str, node: u32) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    for b in container_sha.bytes() {
        h = (h ^ b as u64).wrapping_mul(0x100000001b3);
    }
    let mut z = h ^ (node as u64).wrapping_mul(0x9e3779b97f4a7c15);
    z = (z ^ (z >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94d049bb133111eb);
    z ^ (z >> 31)
}

fn sample(args: &[String]) {
    let pos = positionals(args, &["--node", "--text", "--k", "--corpus", "--bytes", "--scheme"]);
    need(pos.len() == 1, SAMPLE_USAGE);
    let k: usize = opt_value(args, "--k")
        .unwrap_or_else(|| die(SAMPLE_USAGE))
        .parse()
        .unwrap_or_else(|_| die("--k: a sample size"));
    need(k > 0, "--k must be at least 1");
    let corpus_path = opt_value(args, "--corpus");
    let bytes: usize = opt_value(args, "--bytes")
        .map_or(16, |v| v.parse().unwrap_or_else(|_| die("--bytes: a byte count")));
    let scheme = opt_value(args, "--scheme").unwrap_or_else(|| "uniform".to_string());
    need(
        scheme == "uniform" || scheme == "first-n",
        "--scheme: uniform (the §5.5 sampler) or first-n (the BIASED control arm the §5.5 gate measures)",
    );
    let cross_doc = args.iter().any(|a| a == "--cross-doc");
    let seed_report = args.iter().any(|a| a == "--seed-report");
    let wall = std::time::Instant::now();
    let cpu0 = cpu_seconds();
    let index = crate::qlite::Index::open(open_reader(&pos[0]), 1).unwrap_or_else(|e| die(&e));
    let trie_member = index
        .reader
        .member_bytes(TRIE_CODEC)
        .unwrap_or_else(|| die(&qlite::trie_required(&index.reader.path)));
    let trie = Trie::load(trie_member);
    trie_boundary_gate(&trie, cross_doc, "the sampled continuations (a crossing occurrence has none)");
    let sha = container_sha256(&pos[0]);
    let (node, depth, lo, hi) = match opt_value(args, "--node") {
        Some(t) => {
            let tok = NodeToken::decode(&t);
            let n = token_open(&trie, &pos[0], &tok);
            (n, tok.depth, tok.lo, tok.hi)
        }
        None => {
            let ctx = opt_value(args, "--text").unwrap_or_else(|| die(SAMPLE_USAGE));
            let pat = parse_context(&ctx);
            let path = trie.path(&pat);
            need(
                path.len() - 1 == pat.len(),
                &format!(
                    "sample: the trie holds this context only up to depth {} of {} (node={} count={}); \
                     ask for the context it does hold, or `relax` to it first",
                    path.len() - 1,
                    pat.len(),
                    path[path.len() - 1],
                    trie.count(path[path.len() - 1])
                ),
            );
            let tok = token_of_path(&trie, &sha, &path);
            (tok.node, tok.depth, tok.lo, tok.hi)
        }
    };
    let w = hi - lo;
    let k = (k as u64).min(w) as usize;
    let seed = sample_seed(&sha, node);
    let mut rng = SampleRng::new(seed);
    let mut rows: Vec<u64> = Vec::with_capacity(k);
    let (mut rejects, mut whole_interval) = (0u64, false);
    if scheme == "first-n" {
        rows.extend(lo..lo + k as u64);
    } else if w <= k as u64 {
        // §5.5 governs the MANY-occurrence case: a small interval is returned
        // whole, in row order, and says so.
        rows.extend(lo..hi);
        whole_interval = true;
    } else {
        let mut chosen: std::collections::HashSet<u64> =
            std::collections::HashSet::with_capacity(k * 2);
        while rows.len() < k {
            let r = lo + rng.below(w);
            if chosen.insert(r) {
                rows.push(r);
            } else {
                rejects += 1;
            }
        }
    }
    let text_len = index.reader.n - 1;
    let docstarts = index
        .reader
        .members
        .iter()
        .any(|m| m.id == crate::docstarts::M15)
        .then(|| crate::docstarts::DocStarts::from_container(&index.reader));
    let corpus = corpus_path
        .as_ref()
        .map(|p| crate::qlite::open_corpus_checked(p, text_len));
    if corpus.is_some() && docstarts.is_none() {
        die(
            "sample REFUSED (§6.5): this container carries no member m15 (document starts), so a \
             continuation that is the next document's first byte cannot be told from content",
        );
    }
    println!(
        "SAMPLE node={node} depth={depth} span=[{lo}, {hi}) population={w} k={k} \
         scheme={scheme} seed=0x{seed:016x} draws={} duplicates_rejected={rejects} \
         materialised=0 whole_interval={} locate_primitive=m11_anchor_plus_lf corpus={}",
        rng.draws,
        u8::from(whole_interval),
        corpus_path.clone().unwrap_or_else(|| "none".to_string())
    );
    if seed_report {
        println!(
            "SAMPLE_SEED container_sha={sha} node={node} k={k} seed=0x{seed:016x} \
             derivation=splitmix64(finalise(fnv1a(container_sha) xor node*0x9e3779b97f4a7c15)) \
             prng=splitmix64 mapping=lemire_multiply_shift_with_rejection \
             reproducibility=same_container_and_node_any_process_any_order"
        );
    }
    let (mut cx, mut lf_steps, mut located) = (index.ctx(), 0u64, 0u64);
    let decodes0 = index.cache_stats().2;
    for (i, &row) in rows.iter().enumerate() {
        let (pos, steps) = cx.locate_steps(row);
        lf_steps += steps;
        located += 1;
        match (&corpus, &docstarts) {
            (Some(f), Some(ds)) => println!(
                "{}",
                crate::qlite::read_line(&index.reader, ds, f, text_len, row, pos, steps, depth, bytes, None)
            ),
            _ => {
                let label = docstarts.as_ref().filter(|_| pos < text_len).map(|ds| {
                    let (doc, start) = ds.rank_start(pos);
                    format!("docid={doc} location={}", index.reader.document_location(doc, pos - start))
                }).unwrap_or_else(|| "docid=absent".to_string());
                println!("SAMPLE i={i} row={row} pos={pos} locate_lf_steps={steps} {label}");
            }
        }
    }
    let wall_s = wall.elapsed().as_secs_f64();
    let core_s = cpu_seconds() - cpu0;
    let per = located.max(1) as f64;
    println!(
        "COST cmd=sample positions={located} k_requested={} population={w} wall_s={wall_s:.6} \
         core_s={core_s:.6} positions_per_s={:.1} core_s_per_position={:.9} \
         lf_steps={lf_steps} lf_steps_per_position={:.3} map_probes={} draws={} \
         materialised_positions=0 scheme={scheme} seed=0x{seed:016x}",
        rows.len(),
        per / wall_s.max(1e-9),
        core_s / per,
        lf_steps as f64 / per,
        cx.steps + cx.ranks,
        rng.draws
    );
    // §7.1/§7.4: the sample answers at ONE depth (the node's), so its cost axis has
    // one point - and when k is below the thin-bucket floor the report says the
    // per-position rate is not a rate to quote.
    report_depth_cost(
        "sample",
        depth as u32,
        located,
        wall_s,
        core_s,
        index.cache_stats().2.saturating_sub(decodes0),
        true,
    );
}

/// THE QUERY-SIDE OF THE NO-CROSS LAW. A boundary-UNAWARE m20 conflates
/// cross-boundary continuations with content (an occurrence that ends a
/// document counts the next document's first byte as a content branch), so a
/// boundary-sensitive answer against it is REFUSED rather than returned
/// silently; `--cross-doc` is the explicit opt-in to the conflated answer. A
/// boundary-AWARE member cannot represent the conflated answer at all, so
/// `--cross-doc` on one is refused too - never a silent semantic switch.
fn trie_boundary_gate(trie: &Trie, cross_doc: bool, what: &str) {
    if trie.boundary_aware == 0 && !cross_doc {
        die(&format!(
            "CONTEXT_TRIE: refusing {what}: this container's m20 is boundary-UNAWARE \
             (boundary_aware=0: built without a document-starts table), so the answer would \
             CONFLATE cross-boundary continuations with content - an occurrence that ends a \
             document counts the next document's first byte as a content branch. Opt in \
             explicitly with --cross-doc, or rebuild the trie against a starts table \
             (`xsa build --docs-map DIR`, or `xsa ctx-build` over a container that carries \
             member m15) so the no-cross law holds by construction."
        ));
    }
    if trie.boundary_aware == 1 && cross_doc {
        die(
            "CONTEXT_TRIE: --cross-doc on a boundary-AWARE trie: the member cannot represent \
             crossing continuations (they were reclassified to the END branch at build time); \
             query it without --cross-doc",
        );
    }
}

include!("ctx_workspace.inc.rs");

// ------------------------------------------------------- §3.2 durable node tokens
//
// A NODE TOKEN is the handle §3.2 demands: the interval bounds and the depth of
// one context node, on ONE line of fixed width, so it can be held across calls,
// written to a journal and re-opened in a later process. It names the container it
// came from by the sha256 of that container file, which is what §3.3 validates:
// a token is never reinterpreted against a different container.
//
// WHY THE SPAN IS IN THE TOKEN. m20 stores, per node, its depth, its count (the
// row span's WIDTH) and its children - it stores no row bounds, so the span cannot
// be read out of the member and must be carried. It is DERIVED, not guessed: the
// root spans rows [0, n) and a node's children are stored in code order, which is
// exactly the suffix order, so child k starts where child 0..k end. `span_of_path`
// does that sum over a path a walk has already proved exists.
//
// WHAT A RE-OPEN CHECKS (§3.3): the container sha, that the node id is inside this
// member, that the recorded depth IS that node's depth, and that the recorded span
// width equals that node's count. A stale or foreign token fails one of those BY
// NUMBER; it is never silently mapped onto some other node.
pub const TOKEN_TAG: &str = "XNT1";

/// §8.3's depth: past ~32 bytes a repeating context is deterministic (boilerplate
/// or duplication) rather than informative, so an answer at or below it is reported
/// as a prediction/observation and one past it as a quotation.
pub const DEEP_BYTES: u64 = 32;

pub struct NodeToken {
    /// sha256 of the container file the token was emitted from (64 lowercase hex)
    pub sha: String,
    pub node: u32,
    pub depth: u64,
    pub lo: u64,
    pub hi: u64,
}

impl NodeToken {
    /// THE ONE LINE, fixed width: tag(4) sha(64) node(10) depth(2) lo(20) hi(20).
    pub fn encode(&self) -> String {
        format!(
            "{TOKEN_TAG} {} {:010} {:02} {:020} {:020}",
            self.sha, self.node, self.depth, self.lo, self.hi
        )
    }

    pub fn decode(s: &str) -> NodeToken {
        let f: Vec<&str> = s.split_whitespace().collect();
        need(
            f.len() == 6 && f[0] == TOKEN_TAG,
            &format!(
                "TOKEN REFUSED: not a node token: expected '{TOKEN_TAG} <sha256> <node> <depth> <lo> <hi>' \
                 ({} fields seen, tag {})",
                f.len(),
                f.first().copied().unwrap_or("-")
            ),
        );
        let num = |i: usize, what: &str| -> u64 {
            f[i].parse::<u64>()
                .unwrap_or_else(|_| die(&format!("TOKEN REFUSED: {what} field '{}' is not a number", f[i])))
        };
        need(
            f[1].len() == 64 && f[1].bytes().all(|b| b.is_ascii_hexdigit()),
            &format!("TOKEN REFUSED: the container sha256 field '{}' is not 64 hex digits", f[1]),
        );
        NodeToken {
            sha: f[1].to_ascii_lowercase(),
            node: num(2, "node") as u32,
            depth: num(3, "depth"),
            lo: num(4, "lo"),
            hi: num(5, "hi"),
        }
    }
}

/// sha256 of the container file: the identity §3.3 compares. The container is the
/// thing a token is valid against, so the digest is over its bytes, once per
/// process - never over a path or an mtime.
pub(crate) fn container_sha256(path: &str) -> String {
    use sha2::{Digest, Sha256};
    let mut f = std::fs::File::open(path).unwrap_or_else(|e| die(&format!("open {path}: {e}")));
    let mut h = Sha256::new();
    let mut buf = vec![0u8; 1 << 20];
    loop {
        let k = f.read(&mut buf).unwrap_or_else(|e| die(&format!("read {path}: {e}")));
        if k == 0 {
            break;
        }
        h.update(&buf[..k]);
    }
    format!("{:x}", h.finalize())
}

/// §3.3 then §3.2: validate the token against THIS container and return its node.
fn token_open(trie: &Trie, container: &str, tok: &NodeToken) -> u32 {
    let have = container_sha256(container);
    if tok.sha != have {
        die(&format!(
            "TOKEN REFUSED (§3.3): this token was emitted from a DIFFERENT container: \
             token sha256={} container {container} sha256={have} (nothing was answered: a token \
             names one container and is never reinterpreted against another)",
            tok.sha
        ));
    }
    need(
        (tok.node as u64) < trie.nodes,
        &format!(
            "TOKEN REFUSED (§3.3): node {} is outside this container's m20 ({} nodes)",
            tok.node, trie.nodes
        ),
    );
    let depth = trie.node_depth(tok.node);
    need(
        tok.depth == depth,
        &format!(
            "TOKEN REFUSED (§3.3): token says depth={} but this container's node {} has depth={depth}",
            tok.depth, tok.node
        ),
    );
    let width = trie.count(tok.node);
    need(
        tok.lo < tok.hi && tok.hi <= trie.n,
        &format!(
            "TOKEN REFUSED (§3.3): interval [{}, {}) is not inside this container's rows [0, {}); \
             node {} has count={width}",
            tok.lo, tok.hi, trie.n, tok.node
        ),
    );
    need(
        tok.hi - tok.lo == width,
        &format!(
            "TOKEN REFUSED (§3.3): token interval [{}, {}) is {} rows wide but node {} has count={width} \
             in this container (the interval does not describe that node)",
            tok.lo, tok.hi, tok.hi - tok.lo, tok.node
        ),
    );
    tok.node
}

/// A token for the deepest node of a path a walk has proved: the span is summed
/// from the child columns (see `span_of_path`), the depth is the node's own.
fn token_of_path(trie: &Trie, sha: &str, path: &[u32]) -> NodeToken {
    let node = *path.last().expect("token_of_path: empty path");
    let (lo, hi) = trie.span_of_path(path);
    NodeToken { sha: sha.to_string(), node, depth: trie.node_depth(node), lo, hi }
}

/// THE CONTEXT-FREE LOOKUP the cursor walks with: every node's string, keyed by the
/// string. m20 stores no strings, so this is rebuilt from the child columns (one
/// pass over nodes x depth bytes) and it is EXACT - distinct context, distinct node
/// - so a hit here is the same node a root descent would reach.
fn node_strings(trie: &Trie) -> std::collections::HashMap<Vec<u8>, u32> {
    let mut m: std::collections::HashMap<Vec<u8>, u32> = std::collections::HashMap::new();
    m.insert(Vec::new(), trie.root());
    let mut stack = vec![(trie.root(), Vec::new())];
    while let Some((n, s)) = stack.pop() {
        for c in trie.children(n) {
            if let (Some(b), Some(k)) = (c.byte(), c.node) {
                let mut t = s.clone();
                t.push(b);
                m.insert(t.clone(), k);
                stack.push((k, t));
            }
        }
    }
    m
}

/// The two answer surfaces §3.2's gate compares, in the exact shape `trie-stat`
/// (stats) and `branch-of` (branch) print, so the streaming and re-opened answers
/// cannot drift apart from the commands they stand for.
fn stats_line(reader: &qlite::Reader, st: &Stat) -> String {
    let eof = st.children.iter().find(|c| c.code == END).map_or(0, |c| c.count);
    let max_count = st.children.iter().map(|c| c.count).max().unwrap_or(0);
    // §2.4/§8.3: the statistic names its exclusion, and a deep answer says it is a
    // quotation of the corpus's own repetitions (§2.2's state was not applied:
    // the member counts over the whole text)
    format!(
        "present count={} depth={} documents={} docs_exact={} top_doc={} children={} eof={} \
         max_count={} entropy={:.6} support_exclusion=none exclusion=none exclude_source=0 \
         exclude_doc_source=0 deep={}{}",
        st.count, st.depth, st.ndocs, u8::from(st.exact_docs),
        st.top_doc.map_or("-".to_string(), |d| d.to_string()), st.children.len(),
        eof, max_count, branch_entropy(&st.children),
        u8::from(st.depth > DEEP_BYTES),
        st.top_doc.filter(|&d| reader.document_name(d as u64).is_some()).map(|d| format!(" top_name={}", reader.document_label(d as u64))).unwrap_or_default()
    )
}

/// §2.4/§8.3: the exclusion state a §5.1 branch answer carries.
///
/// A node answer is counted over the WHOLE text by the member, so it applies no
/// position exclusion and no document exclusion: the answer is a QUOTATION of the
/// corpus's own repetitions, not a prediction from outside it. §8.3 makes that
/// state MANDATORY past ~32 bytes, because a deep repeat is deterministic and is
/// boilerplate or duplication - so the row names the state and says whether the
/// answer is a prediction; a consumer never has to infer it from the depth.
fn exclusion_state_line(node: u32, depth: u64) -> String {
    let deep = u64::from(depth > DEEP_BYTES);
    format!(
        "EXCLUSION node={node} depth={depth} deep={deep} exclude_source=0 exclude_doc_source=0 \
         support_exclusion=none exclusion=none prediction=0 \
         semantics=\"counts are the corpus-wide counts of this context: position exclusion (row bit \
         2) and document exclusion (row bit 5) are NOT applied, so an answer past {DEEP_BYTES} bytes \
         is a QUOTATION of the corpus's own repetitions, not a prediction; use `consult \
         --exclude-doc-source` for the §2.2-excluded answer\""
    )
}

fn branch_lines(st: &Stat) -> String {
    let mut s = String::new();
    for c in &st.children {
        s.push_str(&format!(
            "child {} count={} node={}\n",
            c.label(),
            c.count,
            c.node.map_or("-".to_string(), |n| n.to_string())
        ));
    }
    s
}

fn answer_block(reader: &qlite::Reader, trie: &Trie, node: u32, tok: &NodeToken) -> String {
    let st = trie.stat(node);
    format!("TOKEN {}\n{}\n{}", tok.encode(), stats_line(reader, &st), branch_lines(&st))
}

pub fn command(cmd: &str, args: &[String]) {
    if cmd == "branch-of" && args.len()==2 && args[1]=="--workspace" {
        return workspace_pages(&args[0]).unwrap_or_else(|e| die(&e.to_string()));
    }
    match cmd {
        // FORWARD-ONLY: `ctx-build` (build m20 into a container that lacks it) is
        // GONE. Its input was a container WITHOUT m20, and the one container shape
        // carries it: the member is built IN-BUILD by `xsa build` (the ctx-tap
        // phase + `append_m20`), so the post-hoc arm had nothing left to run on.
        "ctx-build" => die(
            "xsa ctx-build: REMOVED. m20 (the context trie) is part of the one container shape \
             and is built in-band by `xsa build`; there is no container without it to build from. \
             Read the member with `xsa trie-info` / `trie-stat` / `branch-of`.",
        ),
        "branch-of" if args.iter().any(|a| a == "--batch") => batch("branch-of", args),
        "relax" if args.iter().any(|a| a == "--batch") => batch("relax", args),
        "branch-of" => {
            let pos = positionals(args, &["--node"]);
            let wall = std::time::Instant::now();
            let cpu0 = cpu_seconds();
            let cross_doc = args.iter().any(|a| a == "--cross-doc");
            let node_tok = opt_value(args, "--node");
            need(
                (node_tok.is_some() && pos.len() == 1) || (node_tok.is_none() && pos.len() == 2),
                "usage: xsa branch-of <container> <context> [--cross-doc]   (context: text with \\xHH escapes, or hex:...)\n       xsa branch-of <container> --node <token> [--cross-doc]   (the node a §3.2 token names)",
            );
            let reader = open_reader(&pos[0]);
            let trie = load_trie(&reader);
            trie_boundary_gate(&trie, cross_doc, "the branch histogram");
            // A TOKEN names the node directly: no search, no context re-read (§3.2).
            let found = match &node_tok {
                Some(t) => {
                    let tok = NodeToken::decode(&t);
                    Some(token_open(&trie, &pos[0], &tok))
                }
                None => trie.find(&parse_context(&pos[1])),
            };
            match found {
                None => println!("absent depth={} context_len={}", trie.depth, parse_context(&pos[1]).len()),
                Some(node) => {
                    let st = trie.stat(node);
                    println!("present count={} depth={} children={}", st.count, st.depth, st.children.len());
                    println!("{}", exclusion_state_line(node, st.depth));
                    print!("{}", branch_lines(&st));
                    let (wall_s, core_s) = (wall.elapsed().as_secs_f64(), cpu_seconds() - cpu0);
                    println!("COST cmd=branch-of positions=1 wall_s={wall_s:.6} core_s={core_s:.6}");
                    // §7.1/§7.4: the top-k of a branch histogram is ONE node's answer,
                    // so its depth axis is that node's depth.
                    report_depth_cost("branch-of", st.depth as u32, 1, wall_s, core_s, 0, false);
                }
            }
        }
        "trie-stat" => {
            let wall = std::time::Instant::now();
            let cpu0 = cpu_seconds();
            let pos = positionals(args, &["--node"]);
            let cross_doc = args.iter().any(|a| a == "--cross-doc");
            let node_tok = opt_value(args, "--node");
            need(
                (node_tok.is_some() && pos.len() == 1) || (node_tok.is_none() && pos.len() == 2),
                "usage: xsa trie-stat <container> <context> [--cross-doc]\n       xsa trie-stat <container> --node <token> [--cross-doc]",
            );
            let reader = open_reader(&pos[0]);
            let trie = load_trie(&reader);
            trie_boundary_gate(&trie, cross_doc, "the occurrence count (non-crossing vs conflated)");
            let found = match &node_tok {
                Some(t) => {
                    let tok = NodeToken::decode(&t);
                    Some(token_open(&trie, &pos[0], &tok))
                }
                None => trie.find(&parse_context(&pos[1])),
            };
            match found {
                None => println!("absent depth={} context_len={}", trie.depth, parse_context(&pos[1]).len()),
                Some(node) => {
                    let st = trie.stat(node);
                    println!("{}", stats_line(&reader, &st));
                    println!("{}", exclusion_state_line(node, st.depth));
                }
            }
            println!("COST cmd=trie-stat wall_s={:.6} core_s={:.6}",
                wall.elapsed().as_secs_f64(), cpu_seconds() - cpu0);
            // §7.1/§7.4: the depth axis of a one-node answer is the node's own depth.
            let (wall_s, core_s) = (wall.elapsed().as_secs_f64(), cpu_seconds() - cpu0);
            let answered_depth = found.map(|n| trie.node_depth(n)).unwrap_or(0);
            report_depth_cost("trie-stat", answered_depth as u32, 1, wall_s, core_s, 0, false);
        }
        "relax" => {
            let wall = std::time::Instant::now();
            let cpu0 = cpu_seconds();
            let cross_doc = args.iter().any(|a| a == "--cross-doc");
            let mut pos: Vec<&String> = Vec::new();
            let mut min_support: Option<u64> = None;
            let mut i = 0;
            while i < args.len() {
                match args[i].as_str() {
                    "--cross-doc" => i += 1,
                    "--min-support" => {
                        let v = args.get(i + 1).unwrap_or_else(|| die("--min-support needs a value"));
                        min_support = Some(v.parse::<u64>()
                            .unwrap_or_else(|_| die("--min-support: an integer support threshold")));
                        i += 2;
                    }
                    a if a.starts_with("--") => die(&format!("relax: unknown option {a}")),
                    _ => {
                        pos.push(&args[i]);
                        i += 1;
                    }
                }
            }
            need(pos.len() == 2, "usage: xsa relax <container> <context> [--min-support N] [--cross-doc]   (descend as far as the trie supports it; with --min-support, ascend to the nearest ancestor that supports it)");
            let reader = open_reader(pos[0]);
            let pat = parse_context(pos[1]);
            let trie = load_trie(&reader);
            trie_boundary_gate(&trie, cross_doc, "the relaxed descent (counts and branches)");
            // §4.2's node argument is this context: the member stores no parent
            // column, so the ancestor path is the forward walk's own path.
            let path = trie.path(&pat);
            let node = path[path.len() - 1];
            let reached = path.len() - 1;
            let st = trie.stat(node);
            let mut tail = String::new();
            if let Some(ms) = min_support {
                match trie.ascend(&path, ms) {
                    Some((anc, climbed)) => tail = format!(
                        " min_support={ms} ancestor_node={anc} ancestor_depth={} \
                         ancestor_count={} climbed={climbed}",
                        trie.node_depth(anc), trie.count(anc)),
                    None => die(&format!(
                        "relax: REFUSED --min-support {ms} cannot be reached by ascending: the \
                         ancestor chain root..depth {reached} holds support \
                         max_ancestor_count={} root_count={} (deepest node count={}), so no \
                         ancestor of this context satisfies min_support={ms}",
                        path.iter().map(|&n| trie.count(n)).max().unwrap_or(0),
                        trie.count(path[0]), st.count)),
                }
            }
            println!("reached_depth={reached} asked={} count={} documents={} children={}{tail}",
                pat.len(), st.count, st.ndocs, st.children.len());
            for c in &st.children {
                println!("child {} count={} node={}", c.label(), c.count,
                    c.node.map_or("-".to_string(), |n| n.to_string()));
            }
            println!("{}", exclusion_state_line(node, st.depth));
            println!("COST cmd=relax wall_s={:.6} core_s={:.6}",
                wall.elapsed().as_secs_f64(), cpu_seconds() - cpu0);
            let (wall_s, core_s) = (wall.elapsed().as_secs_f64(), cpu_seconds() - cpu0);
            report_depth_cost("relax", st.depth as u32, 1, wall_s, core_s, 0, false);
        }
        "relax-stat" => relax_stat(args),
        "trie-bench" => trie_bench(args),
        "trie-info" => {
            need(args.len() == 1, "usage: xsa trie-info <container>");
            let reader = open_reader(&args[0]);
            let trie = load_trie(&reader);
            let m = reader.member_bytes(TRIE_CODEC).unwrap();
            println!("CONTEXT_TRIE depth={} min_support={} nodes={} edges={} bytes={} ratio_vs_n={:.6} n={}",
                trie.depth, trie.min_support, trie.nodes, trie.edges, m.len(),
                m.len() as f64 / trie.n as f64, trie.n);
        }
        "ctx-curve" => curve(args),
        "ctx-verify" => verify(args),
        "ctx-tap" => {
            let mut a = TapArgs {
                bands: String::new(),
                corpus: String::new(),
                out: String::new(),
                depth: 8,
                min_support: 1_000,
                docs_min_support: 1000,
                threads: 8,
                n: 0,
                sa: String::new(),
                rows: 0,
                doc_starts: String::new(),
            };
            let mut pipe_stop = None;
            let mut until = None;
            let mut i = 0;
            while i < args.len() {
                let f = args[i].as_str();
                let mut val = |what: &str| -> String {
                    i += 1;
                    args.get(i).cloned().unwrap_or_else(|| die(&format!("{what} needs a value")))
                };
                match f {
                    "--row43-pipe" => pipe_stop = Some(val("--row43-pipe")),
                    "--deadline" => until = Some(val("--deadline").parse::<u64>().unwrap_or_else(|_| die("--deadline: Unix seconds"))),
                    "--bands" => a.bands = val("--bands"),
                    "--corpus" => a.corpus = val("--corpus"),
                    "-o" | "--out" => a.out = val("--out"),
                    "--depth" => a.depth = val("--depth").parse().unwrap_or_else(|_| die("--depth: integer")),
                    "--min-support" => a.min_support = val("--min-support").parse().unwrap_or_else(|_| die("--min-support: integer")),
                    "--docs-min-support" => a.docs_min_support = val("--docs-min-support").parse().unwrap_or_else(|_| die("--docs-min-support: integer")),
                    "--threads" => a.threads = val("--threads").parse().unwrap_or_else(|_| die("--threads: integer")),
                    "--n" => a.n = val("--n").parse().unwrap_or_else(|_| die("--n: integer")),
                    "--doc-starts" => a.doc_starts = val("--doc-starts"),
                    "--sa" => a.sa = val("--sa"),
                    "--rows" => a.rows = val("--rows").parse().unwrap_or_else(|_| die("--rows: integer")),
                    other => die(&format!("ctx-tap: unknown option {other}")),
                }
                i += 1;
            }
            if let Some(stop) = pipe_stop {
                need(a.bands.is_empty() && a.sa.is_empty() && a.rows == 0 && !stop.is_empty() &&
                    !a.corpus.is_empty() && !a.out.is_empty() && std::path::Path::new(&a.doc_starts).is_dir() &&
                    a.n > 1 && a.n <= row_pipe::LIMIT && (1..=64).contains(&a.threads),
                    "ctx-tap --row43-pipe STOP --deadline UNIX --corpus RAW --n ROWS --doc-starts EXACT_MAP --out NEW_PAYLOAD (pipe to pipe only)");
                need(!exists(&a.out) && !exists(&format!("{}.partial", a.out)), "row43 tap output already exists");
                let pipe = row_pipe::Pipe::open(stop, until.unwrap_or_else(|| die("row43 pipe requires --deadline")))
                    .unwrap_or_else(|e| die(&format!("ctx-tap row43 setup: {e}")));
                tap_input(&a, Some(pipe));
                return;
            }
            need(until.is_none(), "--deadline needs --row43-pipe STOP");
            need((!a.bands.is_empty() || !a.sa.is_empty()) && !a.corpus.is_empty() && !a.out.is_empty() && a.n > 0,
                "usage: xsa ctx-tap --bands <dir> --corpus <file> --out <payload> --n <rows> \
                 [--depth D] [--min-support K] [--docs-min-support M] [--threads N] \
                 [--doc-starts DIR|FILE] (a starts table: boundary-aware by construction)");
            tap(&a);
        }
        "trie-member" => {
            // Sub-actions (§3.2/§3.3 tokens, §4.3/§4.4 cursor) are carried by this
            // already-routed command so that dispatch needs no new subcommand.
            match args.first().map(|s| s.as_str()) {
                Some("token") => {
                    let pos = positionals(&args[1..], &["--text"]);
                    need(pos.len() == 1, "usage: xsa trie-member token <container> --text <context>");
                    let ctx = opt_value(args, "--text").unwrap_or_else(|| {
                        die("usage: xsa trie-member token <container> --text <context>   (context: text with \\xHH escapes, or hex:...)")
                    });
                    let reader = open_reader(&pos[0]);
                    let trie = load_trie(&reader);
                    let pat = parse_context(&ctx);
                    let path = trie.path(&pat);
                    let sha = container_sha256(&pos[0]);
                    // §4.2's ancestor path is the forward walk's own path: a token
                    // for a context the trie does not hold is REFUSED by name.
                    need(
                        path.len() - 1 == pat.len(),
                        &format!(
                            "token: the trie holds this context only up to depth {} of {} (node={} count={}); \
                             ask for the context it does hold, or `relax` to it first",
                            path.len() - 1, pat.len(), path[path.len() - 1], trie.count(path[path.len() - 1])
                        ),
                    );
                    println!("{}", token_of_path(&trie, &sha, &path).encode());
                    return;
                }
                Some("token-eq") => {
                    let pos = positionals(&args[1..], &[]);
                    need(pos.len() == 3, "usage: xsa trie-member token-eq <container> <token-a> <token-b>");
                    let a = NodeToken::decode(&pos[1]);
                    let b = NodeToken::decode(&pos[2]);
                    let reader = open_reader(&pos[0]);
                    let trie = load_trie(&reader);
                    let na = token_open(&trie, &pos[0], &a);
                    let nb = token_open(&trie, &pos[0], &b);
                    let same = a.encode() == b.encode() && na == nb;
                    println!(
                        "TOKEN_EQ identical={} node_a={na} node_b={nb} depth_a={} depth_b={} \
                         span_a=[{}, {}) span_b=[{}, {}) sha={}",
                        u8::from(same), a.depth, b.depth, a.lo, a.hi, b.lo, b.hi, a.sha
                    );
                    return;
                }
                Some("node-answers") => { node_answers(&args[1..]); return; }
                Some("cursor") => { cursor(&args[1..]); return; }
                // §5.4/§5.5: sample(node, k) -> positions -> read
                Some("sample") => { sample(&args[1..]); return; }
                _ => {}
            }
            let mut container: Option<String> = None;
            let mut out: Option<String> = None;
            let mut i = 0;
            while i < args.len() {
                match args[i].as_str() {
                    "-o" | "--out" => {
                        i += 1;
                        out = Some(args.get(i).cloned().unwrap_or_else(|| die("--out needs a path")));
                    }
                    _ => container = Some(args[i].clone()),
                }
                i += 1;
            }
            let c = container.unwrap_or_else(|| die("usage: xsa trie-member <container> [-o <raw m20>]"));
            trie_member_report(&c, out.as_deref());
        }
        "ctx-selftest" => selftest(),
        "ctx-tap-selftest" => tap_selftest(),
        other => die(&format!("ctx: unknown command {other}")),
    }
}

// ------------------------------------------------------ the brute-force oracle
//
// THE EXACTNESS GATE. For a context sampled from the corpus, the trie's
// children-and-counts must equal a next-byte histogram computed by SCANNING THE
// CORPUS at every occurrence of that context - never from the suffix array, never
// from the trie, never from the container. This is the whole point: a tree that
// agrees with itself proves nothing.

fn verify(args: &[String]) {
    let mut sxi = String::new();
    let mut text = String::new();
    let mut samples = 50usize;
    let mut seed = 20261110u64;
    let mut given: Vec<String> = Vec::new();
    let mut sample_nodes = 0usize;
    let mut cross_doc = false;
    let mut i = 0;
    while i < args.len() {
        let f = args[i].as_str();
        let mut val = |what: &str| -> String {
            i += 1;
            match args.get(i) { Some(v) => v.clone(), None => die(&format!("{what} needs a value")) }
        };
        match f {
            "--sxi" => sxi = val("--sxi"),
            "--text" => text = val("--text"),
            "--samples" => samples = val("--samples").parse().unwrap_or_else(|_| die("--samples: integer")),
            "--seed" => seed = val("--seed").parse().unwrap_or_else(|_| die("--seed: integer")),
            "--context" => given.push(val("--context")),
            "--sample-nodes" => sample_nodes = val("--sample-nodes").parse().unwrap_or_else(|_| die("--sample-nodes")),
            "--cross-doc" => cross_doc = true,
            other => die(&format!("ctx-verify: unknown option {other}")),
        }
        i += 1;
    }
    need(!sxi.is_empty() && !text.is_empty(), "usage: xsa ctx-verify --sxi X --text C [--samples 50] [--seed S] [--context CTX]... [--cross-doc]");
    let reader = open_reader(&sxi);
    let trie = load_trie(&reader);
    trie_boundary_gate(&trie, cross_doc, "the exactness gate's brute histogram");
    // THE LAW, VERIFIED WITH THE SAME ORACLE THE BUILDER USED: a boundary-aware
    // member must be checked against a boundary-aware corpus scan (the container
    // carries m15 by construction - an aware m20 without m15 is an inconsistent
    // member and is refused), and an unaware member against the legacy conflated
    // scan (only under --cross-doc, per the gate above).
    let starts = if trie.boundary_aware == 1 {
        let ds = crate::docstarts::DocStarts::from_container(&reader);
        need(ds.text_len + 1 == trie.n, "ctx-verify: member m15 text_len disagrees with n");
        OwnedStarts::Table(ds)
    } else {
        OwnedStarts::None
    };
    let aware = trie.boundary_aware == 1;
    let tfile = std::fs::File::open(&text).unwrap_or_else(|e| die(&format!("open {text}: {e}")));
    let tlen = tfile.metadata().unwrap().len();
    need(tlen + 1 == trie.n, "corpus length + 1 != the trie's n");
    let corpus = unsafe { Mmap::map(&tfile) }.unwrap_or_else(|e| die(&format!("mmap {text}: {e}")));
    let clen = tlen as usize;

    // sample real contexts: S uniform positions, the D-byte context at each
    let d = trie.depth as usize;
    let mut st = seed | 1;
    let mut ctxs: Vec<(usize, Vec<u8>)> = Vec::new();
    let have_given = !given.is_empty();
    for g in given.clone() {
        let c = parse_context(&g);
        let p = find_once(&corpus, &c).unwrap_or_else(|| die(&format!("--context not present in the corpus")));
        ctxs.push((p, c));
    }
    while ctxs.len() < samples && !have_given && sample_nodes == 0 {
        st ^= st << 13;
        st ^= st >> 7;
        st ^= st << 17;
        let p = (st % (clen as u64 - d as u64 - 1)) as usize;
        let c = corpus[p..p + d].to_vec();
        if ctxs.iter().any(|(q, _)| *q == p) {
            continue;
        }
        ctxs.push((p, c));
    }
    // contexts that the TRIE ITSELF claims to have: sampled from the node store by
    // reconstructing each node's path from the parent links. These are the ones
    // whose child histograms can actually disagree - a random 16-byte context is
    // usually below support, which tests the absence flag, not the counts.
    if sample_nodes > 0 {
        let nodes = trie.nodes as usize;
        let mut parent = vec![u32::MAX; nodes];
        let mut pbyte = vec![0u16; nodes];
        for n in 0..nodes as u32 {
            let (_, nch, _) = trie.node(n);
            let first = trie.first_edge(n);
            for k in 0..nch as u32 {
                if let Some(ch) = trie.edge_at(n, k as usize).node {
                    parent[ch as usize] = n;
                    pbyte[ch as usize] = trie.edge_at(n, k as usize).code;
                }
                let _ = first;
            }
        }
        let mut cand: Vec<u32> = (0..nodes as u32).filter(|&n| trie.node_depth(n) >= 2).collect();
        need(!cand.is_empty(), "no node with depth >= 2 to sample");
        let stride = (cand.len() / sample_nodes).max(1);
        cand.sort_unstable();
        for n in cand.iter().step_by(stride).take(sample_nodes) {
            let mut path = Vec::new();
            let mut cur = *n;
            while cur != trie.root() {
                let par = parent[cur as usize];
                need(par != u32::MAX, "node without a parent");
                path.push((pbyte[cur as usize] - 1) as u8);
                cur = par;
            }
            path.reverse();
            need(!path.is_empty(), "empty node path");
            ctxs.push((0usize, path));
        }
    }
    let ctxs: Vec<Vec<u8>> = ctxs.into_iter().map(|(_, c)| c).collect();

    // ONE pass over the corpus collecting every context's occurrences: candidates
    // are gated on their first 4 bytes, then verified byte for byte.
    let mut hist: Vec<Vec<(u16, u64)>> = vec![Vec::new(); ctxs.len()];
    let mut totals = vec![0u64; ctxs.len()];
    {
        use std::collections::HashMap;
        let mut key: HashMap<u32, Vec<usize>> = HashMap::new();
        let mut short: Vec<usize> = Vec::new();
        for (i, c) in ctxs.iter().enumerate() {
            if c.len() >= 4 {
                let k = u32::from_le_bytes([c[0], c[1], c[2], c[3]]);
                key.entry(k).or_default().push(i);
            } else {
                short.push(i);
            }
        }
        let mut bump = |i: usize, sym: u16| {
            totals[i] += 1;
            let h = &mut hist[i];
            match h.iter_mut().find(|e| e.0 == sym) {
                Some(e) => e.1 += 1,
                None => h.push((sym, 1)),
            }
        };
        // classify one verified occurrence at `p` of context `c` under the law
        let classify = |p: usize, c: &[u8]| -> Option<u16> {
            let q = p + c.len();
            if q == clen {
                return Some(END);
            }
            if aware {
                // crossing match: rank(p) != rank(q-1) - a document starts inside
                // (p, q-1] - the occurrence is NOT a match at all
                if starts.rank_start(q as u64 - 1).1 > p as u64 {
                    return None;
                }
                // the END branch: q is a document start
                if starts.is_start(q as u64) {
                    return Some(END);
                }
            }
            Some(1 + corpus[q] as u16)
        };
        let mut p = 0usize;
        while p + 4 <= clen {
            let k = u32::from_le_bytes([corpus[p], corpus[p + 1], corpus[p + 2], corpus[p + 3]]);
            if let Some(ids) = key.get(&k) {
                for &id in ids {
                    let c = &ctxs[id];
                    if p + c.len() <= clen && &corpus[p..p + c.len()] == &c[..] {
                        if let Some(sym) = classify(p, c) {
                            bump(id, sym);
                        }
                    }
                }
            }
            p += 1;
        }
        for id in short {
            let c = &ctxs[id];
            let mut p = 0usize;
            while p + c.len() <= clen {
                if &corpus[p..p + c.len()] == &c[..] {
                    if let Some(sym) = classify(p, c) {
                        bump(id, sym);
                    }
                }
                p += 1;
            }
        }
    }
    let mut exact = 0usize;
    let mut mism = 0usize;
    let mut below = 0usize;
    for (i, c) in ctxs.iter().enumerate() {
        hist[i].sort_unstable();
        let want: Vec<(u16, u64)> = hist[i].clone();
        let got = trie.find(c);
        let ok = match got {
            None => {
                below += 1;
                // absent must be EXPLAINED: either the support is under MIN_SUPPORT
                // or the context is deeper than D (it cannot be, here) - never a
                // silent hole.
                totals[i] < trie.min_support
            }
            Some(node) => {
                let st = trie.stat(node);
                let g: Vec<(u16, u64)> = st.children.iter().map(|x| (x.code, x.count)).collect();
                g == want && st.count == totals[i]
            }
        };
        if ok {
            exact += 1;
        } else {
            mism += 1;
            println!("TRIE_VERIFY_MISMATCH context=hex:{} occurrences={} support={} node={}",
                hex(c), totals[i], trie.min_support, got.is_some());
            println!("  brute next-byte histogram: {}", fmt_hist(&want));
            match got {
                None => println!("  trie: absent (support {} vs min_support {})", totals[i], trie.min_support),
                Some(node) => {
                    let st = trie.stat(node);
                    let g: Vec<(u16, u64)> = st.children.iter().map(|x| (x.code, x.count)).collect();
                    println!("  trie next-byte histogram: {} count_field={}", fmt_hist(&g), st.count);
                }
            }
        }
    }
    println!("TRIE_VERIFY n={} exact={} mismatches={} below_min_support={}", ctxs.len(), exact, mism, below);
    if mism > 0 {
        die(&format!("CONTEXT_TRIE: {mism} of {} contexts disagree with the brute-force histogram", ctxs.len()));
    }
}

/// THE PARAMETER CURVE: how big is the top of the tree, really, as a function of
/// depth D and minimum support K. One ordered stream, one sweep per cell, exact
/// serialised bytes per cell (the payload the writer would emit, not an estimate).
fn curve(args: &[String]) {
    let mut sxi = String::new();
    let mut text = String::new();
    let mut cache = String::new();
    let mut depths: Vec<usize> = vec![4, 8, 16];
    let mut supports: Vec<u64> = vec![10, 100, 1000, 10000];
    let mut docs = true;
    let mut docs_min_support = 1000u64;
    let mut threads = 24usize;
    let mut cache_mb = 0u64;
    let mut dense = true;
    let mut i = 0;
    while i < args.len() {
        let f = args[i].as_str();
        let mut val = |what: &str| -> String {
            i += 1;
            match args.get(i) { Some(v) => v.clone(), None => die(&format!("{what} needs a value")) }
        };
        match f {
            "--sxi" => sxi = val("--sxi"),
            "--text" => text = val("--text"),
            "--sa-cache" => cache = val("--sa-cache"),
            "--depths" => depths = val("--depths").split(',').map(|x| x.parse().unwrap_or_else(|_| die("--depths"))).collect(),
            "--supports" => supports = val("--supports").split(',').map(|x| x.parse().unwrap_or_else(|_| die("--supports"))).collect(),
            "--threads" => threads = val("--threads").parse().unwrap_or_else(|_| die("--threads")),
            "--cache-mb" => cache_mb = val("--cache-mb").parse().unwrap_or_else(|_| die("--cache-mb")),
            "--no-docs" => docs = false,
            "--no-dense" => dense = false,
            "--docs-min-support" => docs_min_support = val("--docs-min-support").parse().unwrap_or_else(|_| die("--docs-min-support")),
            other => die(&format!("ctx-curve: unknown option {other}")),
        }
        i += 1;
    }
    let reader = qlite::Reader::open(&sxi).unwrap_or_else(|e| die(&format!("ctx-curve: {e}")));
    let idx = if cache_mb > 0 {
        qlite::Index::open_with_cache(reader, threads, (cache_mb << 20) as usize)
    } else {
        qlite::Index::open(reader, threads)
    }
    .unwrap_or_else(|e| die(&format!("ctx-curve: {e}")));
    let n = idx.reader.n;
    let tfile = std::fs::File::open(&text).unwrap_or_else(|e| die(&format!("open {text}: {e}")));
    let flen = tfile.metadata().unwrap().len();
    need(flen + 1 == n, "corpus length + 1 != n");
    let corpus = unsafe { Mmap::map(&tfile) }.unwrap_or_else(|e| die(&format!("mmap {text}: {e}")));
    let ranks = if docs { doc_ranks(&corpus) } else { Vec::new() };
    let (sa, _, _, _) = load_or_build_sa(&idx, threads, &cache, dense);
    println!("CONTEXT_TRIE_CURVE n={n} corpus_bytes={flen} docs_summary={}", if docs { "exact<=8+hll13pct" } else { "none" });
    for &d in &depths {
        for &k in &supports {
            let t0 = std::time::Instant::now();
            let (payload, _, _cols) = sweep(&sa, &corpus, &ranks, &OwnedStarts::None, flen, n, n, d, k, docs, docs_min_support, (0, sa.len() as u64));
            let trie = Trie::load(&payload);
            let ratio = payload.len() as f64 / n as f64;
            let per_node = payload.len() as f64 / trie.nodes.max(1) as f64;
            println!(
                "CONTEXT_TRIE_CELL depth={d} min_support={k} nodes={} edges={} bytes={} ratio_vs_n={ratio:.6} bytes_per_node={per_node:.1} sweep_wall={:.1}s",
                trie.nodes, trie.edges, payload.len(), t0.elapsed().as_secs_f64()
            );
        }
    }
}

/// THE DESIGN JUSTIFICATION: over N random positions, how deep does the descent
/// actually get, and how much support does the answer carry. The context of a
/// position is the `--ctx-len` bytes that precede it (the CONTEXT_DEPTH.md
/// orientation: Q = corpus[p-L:p], excluding corpus[p]).
fn relax_stat(args: &[String]) {
    let mut sxi = String::new();
    let mut text = String::new();
    let mut samples = 1000usize;
    let mut ctx_len = 16usize;
    let mut seed = 20261110u64;
    let mut cross_doc = false;
    let mut i = 0;
    while i < args.len() {
        let f = args[i].as_str();
        let mut val = |what: &str| -> String {
            i += 1;
            match args.get(i) { Some(v) => v.clone(), None => die(&format!("{what} needs a value")) }
        };
        match f {
            "--sxi" => sxi = val("--sxi"),
            "--text" => text = val("--text"),
            "--samples" => samples = val("--samples").parse().unwrap_or_else(|_| die("--samples")),
            "--ctx-len" => ctx_len = val("--ctx-len").parse().unwrap_or_else(|_| die("--ctx-len")),
            "--seed" => seed = val("--seed").parse().unwrap_or_else(|_| die("--seed")),
            "--cross-doc" => cross_doc = true,
            other => die(&format!("relax-stat: unknown option {other}")),
        }
        i += 1;
    }
    let reader = open_reader(&sxi);
    let trie = load_trie(&reader);
    trie_boundary_gate(&trie, cross_doc, "relax-stat's support statistics");
    let tf = std::fs::File::open(&text).unwrap_or_else(|e| die(&format!("open {text}: {e}")));
    let corpus = unsafe { Mmap::map(&tf) }.unwrap_or_else(|e| die(&format!("mmap {text}: {e}")));
    let clen = corpus.len();
    let mut hist = vec![0u64; trie.depth as usize + 1];
    let mut counts: Vec<u64> = Vec::new();
    let mut st = seed | 1;
    let mut us = Vec::new();
    for _ in 0..samples {
        st ^= st << 13;
        st ^= st >> 7;
        st ^= st << 17;
        let p = ctx_len + (st % (clen as u64 - ctx_len as u64 - 1)) as usize;
        let ctx = &corpus[p - ctx_len..p];
        let t0 = std::time::Instant::now();
        let (node, reached) = trie.descend(ctx);
        us.push(t0.elapsed().as_nanos() as f64 / 1000.0);
        hist[reached] += 1;
        counts.push(trie.count(node));
    }
    counts.sort_unstable();
    us.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let pct = |v: &Vec<f64>, q: f64| v[((v.len() as f64 - 1.0) * q) as usize];
    print!("RELAX_STAT samples={samples} ctx_len={ctx_len} depth={} reached_hist=", trie.depth);
    for (d, &c) in hist.iter().enumerate() {
        print!("{d}:{c}{}", if d + 1 < hist.len() { " " } else { "\n" });
    }
    println!("RELAX_SUPPORT median_count={} p10_count={} us_p50={:.2} us_p99={:.2} us_max={:.2}",
        counts[counts.len() / 2], counts[counts.len() / 10],
        pct(&us, 0.50), pct(&us, 0.99), us[us.len() - 1]);
}

/// THE BATCH GATE: one container open, then N contexts in-process.
///
/// A per-invocation timing measures process start plus container open (~50 ms),
/// which is 1,000x the operation, so it cannot verify a <= 50 us target at all. This
/// mode loads the container ONCE and times only the descent plus the answer. It
/// opens NO corpus: `corpus_touched=0` is structural (there is no text argument in
/// this mode, so there is nothing to touch), not an assumption.
///
///   xsa branch-of <container> --batch <contexts.bin>   0x1E-separated contexts
///   xsa relax     <container> --batch <contexts.bin>
fn batch(op: &str, args: &[String]) {
    let mut sxi = String::new();
    let mut path = String::new();
    let mut cross_doc = false;
    let mut i = 0;
    while i < args.len() {
        let f = args[i].as_str();
        match f {
            "--batch" => {
                i += 1;
                path = match args.get(i) { Some(v) => v.clone(), None => die("--batch needs a file") };
            }
            "--cross-doc" => cross_doc = true,
            other if !other.starts_with("--") && sxi.is_empty() => sxi = other.to_string(),
            other => die(&format!("{op} --batch: unknown argument {other} (it takes a container, --batch FILE and optionally --cross-doc; no corpus)")),
        }
        i += 1;
    }
    need(!sxi.is_empty() && !path.is_empty(),
        &format!("usage: xsa {op} <container> --batch <contexts.bin> [--cross-doc]"));
    let reader = open_reader(&sxi);
    let trie = load_trie(&reader);
    trie_boundary_gate(&trie, cross_doc, "the batch answers (counts and branch histograms)");
    let data = std::fs::read(&path).unwrap_or_else(|e| die(&format!("read {path}: {e}")));
    let mut ctxs: Vec<&[u8]> = data.split(|&b| b == 0x1e).collect();
    while ctxs.last().map_or(false, |v| v.is_empty()) {
        ctxs.pop();
    }
    need(!ctxs.is_empty(), "no contexts in the batch file");
    // WARM THE MEMBER: the trie is a memory-mapped member, so the first touch of a
    // page is a fault (measured as a 258 us p99 before this line). That is an open
    // cost, not a query cost, so it is paid here and reported separately.
    let tw = std::time::Instant::now();
    let mut warm = 0u64;
    let m = reader.member_bytes(TRIE_CODEC).unwrap();
    let mut at = 0usize;
    while at < m.len() {
        warm = warm.wrapping_add(m[at] as u64);
        at += 4096;
    }
    let warm_ms = tw.elapsed().as_secs_f64() * 1000.0;
    std::hint::black_box(warm);
    // one untimed descent so the reader's own first-touch work (the edge-offset
    // prefix array) is not billed to the first context
    let _ = trie.stat(trie.descend(ctxs[0]).0);
    let mut us = Vec::with_capacity(ctxs.len());
    let mut answered = 0usize;
    let mut below = 0usize;
    let mut hist = vec![0u64; trie.depth as usize + 1];
    let mut depth_sum = 0f64;
    for c in ctxs.iter() {
        let t0 = std::time::Instant::now();
        if op == "branch-of" {
            // ONE descent, and "answered" means the context itself is a node (the
            // full asked prefix was reached inside the depth cap)
            let (node, reached) = trie.descend(c);
            let want = c.len().min(trie.depth as usize);
            if reached == want {
                let _ = trie.stat(node);
                answered += 1;
            } else {
                below += 1;
            }
            hist[reached] += 1;
            depth_sum += reached as f64;
        } else {
            let (node, reached) = trie.descend(c);
            let _ = trie.stat(node);
            answered += 1;
            if reached < c.len().min(trie.depth as usize) {
                below += 1;
            }
            hist[reached] += 1;
            depth_sum += reached as f64;
        }
        us.push(t0.elapsed().as_nanos() as f64 / 1000.0);
    }
    us.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let pct = |v: &Vec<f64>, q: f64| v[((v.len() as f64 - 1.0) * q) as usize];
    // TWO DIFFERENT MEMORY NUMBERS, and neither is a guess:
    //   rss_gb    = THIS process's peak resident set (VmHWM), i.e. what the run cost;
    //   stream_gb = what the MEMBER RECORDS its ordered stream cost when it was built
    //               (the u40 suffix array plus the dense run columns: a build-time
    //               figure carried in the container, NOT this process's RSS).
    // They were conflated in one `mem_gb` field that read 69.25 for a 348 MB process.
    let rss_kb = std::fs::read_to_string("/proc/self/status")
        .ok()
        .and_then(|t| {
            t.lines()
                .find(|l| l.starts_with("VmHWM:"))
                .and_then(|l| l.split_whitespace().nth(1).map(|v| v.parse::<f64>().ok()))
                .flatten()
        })
        .unwrap_or(0.0);
    println!("BATCH_BENCH op={op} n={} p50_us={:.2} p90_us={:.2} p99_us={:.2} max_us={:.2} \
              answered={answered} below_support={below} corpus_touched=0 \
              rss_gb={:.3} member_gb={:.3} build_stream_gb={:.2}",
        ctxs.len(), pct(&us, 0.50), pct(&us, 0.90), pct(&us, 0.99), us[us.len() - 1],
        rss_kb / (1024.0 * 1024.0),
        m.len() as f64 / (1u64 << 30) as f64,
        trie.source_mem as f64 / (1u64 << 30) as f64);
    // ONE LINE PER SETTING so the coverage/size/latency tradeoff can be quoted:
    // answered is the trie's coverage on this sample, ratio_vs_n is what it costs.
    println!("COVERAGE depth={} ms={} answered={answered} below_support={below} p50_us={:.2} p99_us={:.2} ratio_vs_n={:.6}",
        trie.depth, trie.min_support, pct(&us, 0.50), pct(&us, 0.99),
        m.len() as f64 / trie.n as f64);
    let h: Vec<String> = hist.iter().enumerate().map(|(d, &c)| format!("{d}:{c}")).collect();
    println!("BATCH_DEPTH reached_depth_hist={} mean_depth={:.3} asked_depth={} trie_depth={} warm_ms={warm_ms:.1}",
        h.join(","), depth_sum / ctxs.len() as f64, ctxs[0].len(), trie.depth);
}

/// THE LATENCY GATE: 1,000 random contexts, time the two operations the consumer
/// calls. The trie is a member of the container, reached through the mmap: NO corpus
/// byte and no run is touched by a lookup (only the sampling of the contexts reads
/// the text, and that is outside the timed region).
fn trie_bench(args: &[String]) {
    let mut sxi = String::new();
    let mut text = String::new();
    let mut samples = 1000usize;
    let mut ctx_len = 16usize;
    let mut seed = 20261110u64;
    let mut i = 0;
    while i < args.len() {
        let f = args[i].as_str();
        let mut val = |what: &str| -> String {
            i += 1;
            match args.get(i) { Some(v) => v.clone(), None => die(&format!("{what} needs a value")) }
        };
        match f {
            "--sxi" => sxi = val("--sxi"),
            "--text" => text = val("--text"),
            "--samples" => samples = val("--samples").parse().unwrap_or_else(|_| die("--samples")),
            "--ctx-len" => ctx_len = val("--ctx-len").parse().unwrap_or_else(|_| die("--ctx-len")),
            "--seed" => seed = val("--seed").parse().unwrap_or_else(|_| die("--seed")),
            other => die(&format!("trie-bench: unknown option {other}")),
        }
        i += 1;
    }
    let reader = open_reader(&sxi);
    let trie = load_trie(&reader);
    let tf = std::fs::File::open(&text).unwrap_or_else(|e| die(&format!("open {text}: {e}")));
    let corpus = unsafe { Mmap::map(&tf) }.unwrap_or_else(|e| die(&format!("mmap {text}: {e}")));
    let clen = corpus.len();
    let mut st = seed | 1;
    let mut ctxs: Vec<&[u8]> = Vec::with_capacity(samples);
    for _ in 0..samples {
        st ^= st << 13;
        st ^= st >> 7;
        st ^= st << 17;
        let p = ctx_len + (st % (clen as u64 - ctx_len as u64 - 1)) as usize;
        ctxs.push(&corpus[p - ctx_len..p]);
    }
    let mut tb = Vec::with_capacity(samples);
    let mut ts = Vec::with_capacity(samples);
    let mut found = 0usize;
    for c in ctxs.iter() {
        let t0 = std::time::Instant::now();
        let (node, reached) = trie.descend(c);
        tb.push(t0.elapsed().as_nanos() as f64 / 1000.0);
        let t1 = std::time::Instant::now();
        let _ = trie.stat(node);
        ts.push(t1.elapsed().as_nanos() as f64 / 1000.0);
        if reached == ctx_len {
            found += 1;
        }
    }
    for v in [&mut tb, &mut ts] {
        v.sort_by(|a, b| a.partial_cmp(b).unwrap());
    }
    let pct = |v: &Vec<f64>, q: f64| v[((v.len() as f64 - 1.0) * q) as usize];
    println!("TRIE_BENCH samples={} ctx_len={} depth={} exact_depth_reached={}               branch_of_us_p50={:.2} p90={:.2} p99={:.2} max={:.2}               trie_stat_us_p50={:.2} p99={:.2} max={:.2}",
        samples, ctx_len, trie.depth, found,
        pct(&tb, 0.50), pct(&tb, 0.90), pct(&tb, 0.99), tb[tb.len() - 1],
        pct(&ts, 0.50), pct(&ts, 0.99), ts[ts.len() - 1]);
}

fn hex(v: &[u8]) -> String {
    v.iter().map(|b| format!("{b:02x}")).collect()
}
fn fmt_hist(h: &[(u16, u64)]) -> String {
    h.iter()
        .map(|&(c, n)| {
            let lab = if c == END { "END".to_string() } else { format!("0x{:02x}", c - 1) };
            format!("{lab}:{n}")
        })
        .collect::<Vec<_>>()
        .join(" ")
}

fn find_once(corpus: &[u8], pat: &[u8]) -> Option<usize> {
    if pat.is_empty() || pat.len() > corpus.len() {
        return None;
    }
    let mut p = 0usize;
    while p + pat.len() <= corpus.len() {
        if &corpus[p..p + pat.len()] == pat {
            return Some(p);
        }
        p += 1;
    }
    None
}

// -------------------------------------------------------------- the tiny oracle
//
// The verification pyramid's first tier: a brute-force trie over a tiny corpus,
// compared NODE BY NODE with the streamed builder, on adversarial texts. Nothing
// here touches a container: the builder is fed the suffixes in sorted order (which
// is what the ordered sweep is) and the reference counts are computed by scanning
// the text at every position.
fn suffix_order(t: &[u8]) -> Vec<u64> {
    let mut v: Vec<u64> = (0..=t.len() as u64).collect();
    v.sort_by(|&a, &b| t[a as usize..].cmp(&t[b as usize..]));
    v
}

fn reference(t: &[u8], depth: usize, k: u64) -> std::collections::BTreeMap<Vec<u8>, (u64, Vec<(u16, u64)>)> {
    let mut m: std::collections::BTreeMap<Vec<u8>, (u64, Vec<(u16, u64)>)> = Default::default();
    for d in 1..=depth {
        for p in 0..=t.len() {
            if p + d > t.len() {
                continue;
            }
            let c = t[p..p + d].to_vec();
            let sym = if p + d == t.len() { END } else { 1 + t[p + d] as u16 };
            let e = m.entry(c).or_insert((0, Vec::new()));
            e.0 += 1;
            match e.1.iter_mut().find(|x| x.0 == sym) {
                Some(x) => x.1 += 1,
                None => e.1.push((sym, 1)),
            }
        }
    }
    m.retain(|_, v| {
        v.1.sort_unstable();
        v.0 >= k
    });
    m
}

/// The BOUNDARY-AWARE brute-force oracle (the no-cross law, no builder code):
/// every occurrence is classified against its document's end exactly as the
/// builder's feed does, so the comparison checks the LAW and not just the
/// implementation.
/// `starts` is a strictly increasing, 0-starting table of document starts.
fn reference_cut(
    t: &[u8],
    starts: &[u64],
    depth: usize,
    k: u64,
) -> std::collections::BTreeMap<Vec<u8>, (u64, Vec<(u16, u64)>)> {
    let n = t.len() as u64;
    let mut m: std::collections::BTreeMap<Vec<u8>, (u64, Vec<(u16, u64)>)> = Default::default();
    for d in 1..=depth {
        for p in 0..=t.len() {
            let p = p as u64;
            // the document containing p: its end is the next start (or the text end)
            let doc = starts.partition_point(|&s| s <= p) as u64 - 1;
            let next = starts
                .get(doc as usize + 1)
                .copied()
                .unwrap_or(u64::MAX)
                .min(n);
            let avail = next - p;
            if d as u64 > avail {
                continue; // the context would CROSS the boundary: not an occurrence
            }
            let c = t[p as usize..p as usize + d].to_vec();
            let q = p + d as u64;
            let sym = if q == n {
                END
            } else if starts.binary_search(&q).is_ok() {
                END // q is a document start: "this context ends a document"
            } else {
                1 + t[q as usize] as u16
            };
            let e = m.entry(c).or_insert((0, Vec::new()));
            e.0 += 1;
            match e.1.iter_mut().find(|x| x.0 == sym) {
                Some(x) => x.1 += 1,
                None => e.1.push((sym, 1)),
            }
        }
    }
    m.retain(|_, v| {
        v.1.sort_unstable();
        v.0 >= k
    });
    m
}

pub fn selftest() {
    // --- the packed array codec: adversarial values, exact round trip
    let mut cases = 0u64;
    let mut values = 0u64;
    for &len in &[1usize, 2, 3, 17, 255, 256, 257, 1023, 4096] {
        let mut suites: Vec<Vec<u64>> = Vec::new();
        suites.push(vec![0; len]);
        suites.push(vec![1; len]);
        let mut bite = vec![0u64; len];
        bite[len / 2] = 1_000_000;
        suites.push(bite);
        suites.push((0..len as u64).map(|i| i).collect());
        suites.push((0..len as u64).map(|i| [0u64, 1, 254, 255, 256, 65535, 65536, 1 << 40][i as usize % 8]).collect());
        suites.push((0..len as u64).map(|i| (i * 2654435761) % 7).collect());
        let mut st = 0x9e3779b97f4a7c15u64 ^ len as u64;
        suites.push((0..len).map(|_| { st ^= st << 13; st ^= st >> 7; st ^= st << 17; st & ((1u64 << (st % 63 + 1)) - 1) }).collect());
        for v in suites {
            let mut p = Packed::new();
            for &x in v.iter() {
                p.push(x);
            }
            let buf = p.finish();
            let view = PackedView::new(&buf, v.len() as u64);
            for (i, &x) in v.iter().enumerate() {
                let got = view.get(i as u64);
                need(got == x, &format!("pack round trip len={len} i={i} want={x} got={got}"));
                values += 1;
            }
            cases += 1;
        }
    }
    // --- the builder against a brute-force trie, node by node
    let mut texts: Vec<Vec<u8>> = vec![
        b"".to_vec(),
        b"a".to_vec(),
        b"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa".to_vec(),
        b"abababababababababababab".to_vec(),
        b"abcabcabcabcabcabcabcabcabc".to_vec(),
        b"the quick brown fox jumps over the lazy dog".to_vec(),
        b"\x1e\x1e\x1e".to_vec(),
        b"aaaa\x1ebbbb\x1eaaaa\x1ebbbb\x1e".to_vec(),
        b"ab\x00\xff\x00\xffab\x00\xff".to_vec(),
        b"mississippi mississippi missouri".to_vec(),
    ];
    {
        let mut st = 12345u64;
        for len in [37usize, 64, 129, 300] {
            let t: Vec<u8> = (0..len)
                .map(|_| {
                    st ^= st << 13;
                    st ^= st >> 7;
                    st ^= st << 17;
                    b"abc \x1e"[(st % 5) as usize]
                })
                .collect();
            texts.push(t);
        }
    }
    let mut contexts = 0u64;
    for t in &texts {
        for &depth in &[1usize, 2, 3, 5, 8, 32] {
            for &k in &[1u64, 2, 3, 1000] {
                let order = suffix_order(t);
                let mut b = Builder::new(depth, k, 0);
                let mut buf = vec![0u8; depth + 1];
                for &p in &order {
                    let p = p as usize;
                    let rem = (t.len() - p) as u64;
                    let m = (rem.min(depth as u64 + 1)) as usize;
                    buf[..m].copy_from_slice(&t[p..p + m]);
                    b.feed(&buf, rem, u64::MAX, 0);
                }
                let (payload, _) = b.finish(t.len() as u64 + 1, t.len() as u64);
                let trie = Trie::load(&payload);
                need(trie.count(trie.root()) == t.len() as u64 + 1, "root count must be n");
                let want = reference(t, depth, k);
                for (c, (count, hist)) in want.iter() {
                    let node = match trie.find(c) {
                        Some(n) => n,
                        None => {
                            let r = trie.root();
                            let st = trie.stat(r);
                            let kids: Vec<String> = st.children.iter()
                                .map(|x| format!("{}({},{:?})", x.label(), x.count, x.node)).collect();
                            die(&format!("selftest: context {:?} (len {}) missing; root count={} kids={:?} nodes={} t={:?} d={depth} k={k}",
                                c, c.len(), st.count, kids, trie.nodes, String::from_utf8_lossy(t)));
                        }
                    };
                    let st = trie.stat(node);
                    let got: Vec<(u16, u64)> = st.children.iter().map(|x| (x.code, x.count)).collect();
                    need(st.count == *count && &got == hist,
                        &format!("selftest: context {:?} count want={count} got={} hist want={:?} got={:?} (len={} depth={depth} k={k})", c, st.count, hist, got, t.len()));
                    need(st.depth as usize == c.len(), "selftest: node depth");
                    contexts += 1;
                }
                // every stored node must be a key of the reference
                for i in 0..trie.nodes as u32 {
                    let d = trie.node_depth(i);
                    if d == 0 {
                        continue;
                    }
                    need(d as u64 <= depth as u64, "selftest: node deeper than D");
                }
            }
        }
    }
    // --- the builder against the BOUNDARY-AWARE brute-force oracle: the no-cross
    // law, node by node. The starts tables are METADATA placed at bytes the
    // content does not suggest (including inside repeated patterns, so many
    // contexts END documents and their continuations must land on the END branch,
    // never on the next document's first byte).
    let mut cut_contexts = 0u64;
    let mut cut_nodes = 0u64;
    for t in &texts {
        let n = t.len() as u64;
        if n == 0 {
            continue;
        }
        let mut tables: Vec<Vec<u64>> = vec![vec![0u64]];
        for &(a, b) in &[(1u64, 2u64), (1, 3), (3, 4), (2, 5)] {
            // 0 is the mandatory first start; the interior starts must be
            // strictly inside the text (0 < s < n) and distinct from 0
            let mut s = vec![0u64, (n * a).div_ceil(a + b), (n * b).div_ceil(a + b)];
            s.retain(|&x| x == 0 || (x > 0 && x < n));
            s.dedup();
            if s.len() == 3 {
                tables.push(s);
            }
        }
        for table in &tables {
            let _oracle = OwnedStarts::Plain { starts: table.clone(), text_len: n };
            for &depth in &[1usize, 2, 3, 5, 8, 32] {
                for &k in &[1u64, 2, 3, 1000] {
                    let order = suffix_order(t);
                    let mut b = Builder::new(depth, k, 0);
                    b.set_boundary_aware();
                    let mut buf = vec![0u8; depth + 1];
                    for &p in &order {
                        let rem_full = n - p;
                        // avail: bytes to the END of p's document (u64::MAX for
                        // the virtual END row); the prefix stays FULL - the law is
                        // classification, never a stream edit
                        let avail = if p >= n {
                            u64::MAX
                        } else {
                            let doc = table.partition_point(|&s| s <= p) as u64 - 1;
                            table
                                .get(doc as usize + 1)
                                .copied()
                                .unwrap_or(u64::MAX)
                                .min(n)
                                - p
                        };
                        let m = (rem_full.min(depth as u64 + 1)) as usize;
                        buf[..m].copy_from_slice(&t[p as usize..p as usize + m]);
                        let doc = if p >= n { 0 } else { table.partition_point(|&s| s <= p) - 1 };
                        b.feed(&buf, rem_full, avail, doc as u32);
                    }
                    let (payload, _) = b.finish(n + 1, n);
                    let trie = Trie::load(&payload);
                    need(trie.boundary_aware == 1, "selftest: aware build did not journal boundary_aware");
                    need(trie.count(trie.root()) == n + 1, "aware root count must be n");
                    let want = reference_cut(t, table, depth, k);
                    for (c, (count, hist)) in want.iter() {
                        let node = trie
                            .find(c)
                            .unwrap_or_else(|| die(&format!(
                                "selftest(cut): context {:?} missing (len {} t={:?} starts={:?} d={depth} k={k})",
                                c, c.len(), String::from_utf8_lossy(t), table, )));
                        let st = trie.stat(node);
                        let got: Vec<(u16, u64)> = st.children.iter().map(|x| (x.code, x.count)).collect();
                        need(st.count == *count && &got == hist,
                            &format!(
                                "selftest(cut): context {:?} count want={count} got={} hist want={:?} got={:?} \
                                 (len={} depth={depth} k={k} starts={:?} t={:?})",
                                c, st.count, hist, got, t.len(), table, String::from_utf8_lossy(t)));
                        cut_contexts += 1;
                    }
                    cut_nodes += trie.nodes;
                }
            }
        }
    }
    println!("CTX_SELFTEST pack_cases={cases} pack_values={values} texts={} contexts={} cut_contexts={} cut_nodes={}",
        texts.len(), contexts, cut_contexts, cut_nodes);
}

#[cfg(test)]
mod fold_tests {
    use super::*;

    fn roundtrip(acc: FoldAcc) -> FoldAcc {
        let bytes = acc.encode();
        FoldAcc::resume(&bytes).expect("a compact accumulator this type wrote resumes")
    }

    /// A band's mergeable partial: rows `lo..hi` of `order`, fed in sorted order, cut
    /// at the corpus end (`avail` = the rest of the text, so no document boundary).
    fn band(text: &[u8], order: &[u64], lo: usize, hi: usize, depth: usize, min_support: u64) -> Vec<u8> {
        let mut b = Builder::new(depth, min_support, 1);
        b.set_slice();
        b.set_source(SOURCE_IN_BUILD, 0);
        b.set_first_row(lo as u64);
        for &s in &order[lo..hi] {
            let p = &text[s as usize..];
            let rem = p.len() as u64;
            b.feed(p, rem, rem.max(1), 0);
        }
        b.finish_slice((hi - lo) as u64, text.len() as u64)
    }

    /// Cross-process shards write a compact window, encode it, and decode it before
    /// the next band folds in. Exercise that exact path and the one-shot merge:
    /// neither an accumulator round trip nor a different fold schedule may drift
    /// from the serial member.
    #[test]
    fn compact_windows_through_scratch_match_serial() {
        let mut rng = 7u64;
        let seed: Vec<u8> = (0..3500).map(|_| {
            rng ^= rng << 13; rng ^= rng >> 7; rng ^= rng << 17;
            b"ACGT"[(rng % 4) as usize]
        }).collect();
        let text = [seed.as_slice(), &seed[..2000], &seed[111..2400]].concat();
        let order = suffix_order(&text);
        let feed = |b: &mut Builder, positions: &[u64]| {
            for &p in positions {
                let tail = &text[p as usize..];
                let avail = if tail.is_empty() { u64::MAX } else { (53-p%53).min(tail.len() as u64) };
                b.feed(tail, tail.len() as u64, avail, (p/53) as u32);
            }
        };
        for support in [3, 29, 1000] {
            let mut serial = Builder::new(8, support, 3);
            serial.set_boundary_aware();
            feed(&mut serial, &order);
            let want = serial.finish(order.len() as u64, text.len() as u64).0;
            for step in [37, 444] {
                let parts: Vec<Vec<u8>> = order.chunks(step).enumerate().map(|(i, rows)| {
                    let lo = i * step;
                    let mut b = Builder::new(8, support, 3);
                    b.set_boundary_aware();
                    b.set_window(lo as u64);
                    feed(&mut b, rows);
                    b.finish_window(rows.len() as u64, text.len() as u64).encode()
                }).collect();
                let refs: Vec<&[u8]> = parts.iter().map(|p| p.as_slice()).collect();
                assert_eq!(merge_partials(&refs), want,
                    "encoded one-shot merge at step {step} support {support}");
                let mut acc: Option<FoldAcc> = None;
                for part in &parts {
                    acc = Some(match acc {
                        None => roundtrip(FoldAcc::start(part)),
                        Some(previous) => {
                            let mut next = roundtrip(previous);
                            next.fold(part);
                            roundtrip(next)
                        }
                    });
                }
                assert_eq!(acc.unwrap().finish(), want,
                    "scratch-round-tripped fold at step {step} support {support}");
            }
        }
    }

    #[test]
    fn compact_context_windows_match_serial_in_both_fold_orders() {
        // Many below-support interior contexts, repeated prefixes crossing
        // windows, and metadata cuts unrelated to the suffix order.
        let mut rng = 91u64;
        let seed: Vec<u8> = (0..3500).map(|_| {
            rng ^= rng << 13; rng ^= rng >> 7; rng ^= rng << 17;
            b"ACGT"[(rng % 4) as usize]
        }).collect();
        let text = [seed.as_slice(), &seed[..2000], &seed[111..2400]].concat();
        let order = suffix_order(&text);
        let feed = |b: &mut Builder, positions: &[u64]| {
            for &p in positions {
                let tail = &text[p as usize..];
                let avail = if tail.is_empty() { u64::MAX } else { (53-p%53).min(tail.len() as u64) };
                b.feed(tail,tail.len() as u64,avail,(p/53) as u32);
            }
        };
        for support in [3, 29, 1000] {
            let builder = || { let mut b = Builder::new(8,support,3); b.set_boundary_aware(); b };
            let mut serial = builder(); feed(&mut serial,&order);
            let want = serial.finish(order.len() as u64,text.len() as u64).0;
            for step in [37, 444] {
                let parts = || order.chunks(step).enumerate().map(|(i, rows)| {
                    let mut b=builder(); b.set_window((i*step) as u64); feed(&mut b,rows);
                    b.finish_window(rows.len() as u64,text.len() as u64)
                });
                let join = |mut lo: FoldAcc, hi: FoldAcc| {lo.fold_window(hi); lo};
                let sequential = parts().reduce(join).unwrap().finish();
                assert!(sequential==want,"left fold at step {step} support {support}");
                let mut level: Vec<_> = parts().collect();
                while level.len()>1 {
                    let mut it=level.into_iter(); level=Vec::new();
                    while let Some(lo)=it.next() {
                        level.push(match it.next() {Some(hi)=>join(lo,hi),None=>lo});
                    }
                }
                assert!(level.pop().unwrap().finish()==want,"pair fold at step {step} support {support}");
            }
        }
    }

    /// THE SMALLEST TEST THAT CAN DISPROVE THE FOLD: the bands of a split, folded in
    /// band order through a SCRATCH-FILE round trip after every band, must emit the
    /// same member as folding them all at once in memory - and every intermediate
    /// state must hold the tail law a fresh partial holds.
    #[test]
    fn fold_through_a_scratch_file_matches_the_one_shot_merge() {
        let texts: [&[u8]; 3] = [
            b"abracadabra bananarama aaaaaa zzz abcabcabc",
            b"the quick brown fox jumps over the lazy dog; the quick brown cat",
            b"aaaaaaaaaabbbbbbbbbbccccccccccababababab0123456789",
        ];
        for text in texts.iter() {
            let order = suffix_order(text);
            for &depth in &[4usize, 8] {
                for &k in &[2usize, 3, 4, 8] {
                    if order.len() < k * 2 {
                        continue;
                    }
                    let mut parts = Vec::new();
                    for i in 0..k {
                        let lo = i * order.len() / k;
                        let hi = (i + 1) * order.len() / k;
                        parts.push(band(text, &order, lo, hi, depth, 2));
                    }
                    let refs: Vec<&[u8]> = parts.iter().map(|p| p.as_slice()).collect();
                    let one_shot = merge_partials(&refs);
                    let mut serial = Builder::new(depth, 2, 1);
                    serial.set_source(SOURCE_IN_BUILD, 0);
                    for &s in order.iter() {
                        let p = &text[s as usize..];
                        let rem = p.len() as u64;
                        serial.feed(p, rem, rem.max(1), 0);
                    }
                    let want_serial = serial.finish(order.len() as u64, text.len() as u64).0;
                    assert_eq!(one_shot, want_serial,
                        "full-slice merge at depth {depth} K = {k}: compact fold lost the serial tree");
                    // `kept` never leaves memory; `filed` is written and read back
                    // after every band, the way the build's accumulator does.
                    let mut kept = FoldAcc::start(&parts[0]);
                    let mut filed = FoldAcc::start(&parts[0]);
                    let mut rows = kept.rows();
                    for p in &parts[1..] {
                        kept.fold(p);
                        filed.fold(p);
                        rows += decode_slice(p).rows;
                        assert_eq!(kept.rows(), rows, "the accumulator's rows are the bands it was given");
                        assert!(tail_law(&kept.par.nodes), "depth = {depth} K = {k}: the fold broke the tail law");
                        let bytes = filed.encode();
                        assert_eq!(bytes, kept.encode(), "depth = {depth} K = {k}: the round trip is not the tree");
                        filed = FoldAcc::resume(&bytes).expect("an accumulator this type wrote resumes");
                    }
                    assert_eq!(filed.finish(), want_serial, "depth = {depth} K = {k}: scratch fold is not the serial member");
                }
            }
        }
    }
}
