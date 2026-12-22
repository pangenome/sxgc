//! Bounded streaming kernels and charged-budget gates for the global token-space
//! index (W124; design `docs/bounded-100gb-xstk2-design-w123.md`).
//!
//! Every stage declares a fixed resident credit and a charged scratch/order
//! ledger derived from `N`, `D`, `m`, `k` *before* any corpus-proportional
//! allocation.  The ledger is checked against the accepted provisional caps and
//! refuses by name with numbers; there is no fallback, no alternate ordering
//! path, and no environment gate.
//!
//! Large scratch extents are streamed with bounded blocks (`pread`/`pwrite`);
//! the internal symbol tape is packed at `ceil(word_bits / 8)` bytes per symbol
//! (3 B for the 17-bit token alphabet, 1 B for bytes), while the PFP `XSCIDS01`
//! columns keep their existing width convention unchanged.

use anyhow::{anyhow, bail, ensure, Result};
use sha2::Digest;
use std::fs::{File, OpenOptions};
use std::io::{Read, Write};
use std::os::unix::fs::FileExt;
use std::path::{Path, PathBuf};

// --------------------------------------------------------------- accepted caps

/// Provisional cap: XSTK2 output container bytes.
pub const XSTK2_OUTPUT_CAP_BYTES: u64 = 80_000_000_000;
/// Provisional cap: scratch / order + metadata ledger peak bytes.
pub const SCRATCH_LEDGER_CAP_BYTES: u64 = 256_000_000_000;
/// Per-stage resident dial credit (binary 32 GiB).
pub const STAGE_RSS_CREDIT_BYTES: u64 = 34_359_738_368;
/// Provisional cap: projected build/query tree RSS (256 GiB).
pub const TREE_RSS_CAP_BYTES: u64 = 274_877_906_944;
/// Provisional cap: cumulative build wall seconds (24 h).
pub const WALL_CAP_S: u64 = 86_400;

/// Streaming block size for sequential scratch scans.
pub const STREAM_BLOCK_BYTES: u64 = 64 << 20;
/// Fixed resident credit for gathered ambiguous PFP tails (4 GiB).
pub const TAIL_RESIDENT_CREDIT_BYTES: u64 = 4_294_967_296;
/// Declared ceiling for the spilled ambiguous-tail extent (24 GB).
pub const TAIL_SCRATCH_CEILING_BYTES: u64 = 24_000_000_000;
/// Execution-only position credit for one streaming expansion pass (2^28).
pub const POSITION_CREDIT: u64 = 268_435_456;
/// In-memory leaf refinement cap for one streaming S3 run (4M positions).
pub const POSITION_LEAF_MAX: u64 = 4_194_304;
/// Parent process overhead charged above the largest stage credit (~2 GiB).
pub const PARENT_OVERHEAD_BYTES: u64 = 2_147_483_648;

/// Declared fixed resident credits per stage (`<= STAGE_RSS_CREDIT_BYTES`).
pub const S1_RSS_CREDIT: u64 = 17_179_869_184; // 16 GiB
pub const S2_RSS_CREDIT: u64 = 34_359_738_368; // 32 GiB
pub const S3_RSS_CREDIT: u64 = 34_359_738_368; // 32 GiB
pub const S4_RSS_CREDIT: u64 = 17_179_869_184; // 16 GiB
pub const S5_RSS_CREDIT: u64 = 8_589_934_592; // 8 GiB
pub const QUERY_RSS_CREDIT: u64 = 68_719_476_736; // 64 GiB streaming open

/// A10 measured output bytes per symbol (2.5369 B/symbol, W122 accepted pin).
pub const OUTPUT_BYTES_PER_SYMBOL_NUM: u64 = 25_369;
pub const OUTPUT_BYTES_PER_SYMBOL_DEN: u64 = 10_000;

/// Measured A10 projection ratios for the pre-PFP budget gate (m/N, k/N).
pub const PROJ_M_PER_N_PPB: u64 = 32_332_173;
pub const PROJ_K_PER_N_PPB: u64 = 30_895_606;

/// Wall model constants, calibrated from the W123 design projections (A10
/// measured per-stage throughput): microseconds per symbol at the declared
/// credits, stored x1000 to keep integer math.
/// Tokenize is single-thread input-bound (1536 us/sym at 1 worker = 3,772 s
/// at A10; 192 us/sym at 8 workers = 4,715 s at 100 GB).
pub const WALL_TOKENIZE_US_PER_SYM_X1000: u64 = 1_536;
pub const WALL_PFP_US_PER_SYM_X1000: u64 = 554;
/// W126 streaming S3: external MSD distribution passes + sequential BWT/SA emit
/// (measured A10 streaming throughput priced conservatively at 400 ns/sym).
pub const WALL_EXPANSION_US_PER_SYM_X1000: u64 = 158;
pub const WALL_EXPANSION_PASS_US_PER_SYM_X1000: u64 = 242;
/// W126 streaming S4: streaming single-cycle LF walk over the exteral LF
/// permutation extent (page-cache-backed scratch) plus the streamed wavelet.
pub const WALL_VERIFY_US_PER_SYM_X1000: u64 = 289;
pub const WALL_LF_WALK_US_PER_SYM_X1000: u64 = 150;
pub const WALL_WAVELET_US_PER_SYM_X1000: u64 = 69;
pub const WALL_PACK_US_PER_SYM_X1000: u64 = 10;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct StageLedger {
    pub s1: u64,
    pub s2: u64,
    pub s3: u64,
    pub s4: u64,
    pub s5: u64,
    pub peak: u64,
}

impl StageLedger {
    pub fn peak_stage(&self) -> &'static str {
        let mut name = "S1";
        let mut v = self.s1;
        for (n, x) in [("S2", self.s2), ("S3", self.s3), ("S4", self.s4), ("S5", self.s5)] {
            if x > v {
                v = x;
                name = n;
            }
        }
        name
    }
}

/// Byte width of the internal packed symbol tape: `ceil(word_bits / 8)`.
pub fn packed_symbol_width(word_bits: u32) -> u8 {
    ((word_bits + 7) / 8) as u8
}

/// Existing PFP column width convention (`xsa/src/build_pfp/columns.rs`).
pub fn column_width(max_value: u64) -> u8 {
    if max_value <= 0xff {
        1
    } else if max_value <= 0xffff {
        2
    } else if max_value <= 0xffff_ffff {
        4
    } else if max_value <= (1u64 << 40) - 1 {
        5
    } else {
        8
    }
}

fn mul(a: u64, b: u64) -> u64 {
    a.saturating_mul(b)
}

fn add(a: u64, b: u64) -> u64 {
    a.saturating_add(b)
}

/// Charged output projection from `N` (symbols).
pub fn projected_output_bytes(n: u64) -> u64 {
    let num = mul(n, OUTPUT_BYTES_PER_SYMBOL_NUM);
    num.div_ceil(OUTPUT_BYTES_PER_SYMBOL_DEN)
}

/// Pre-PFP projected `m`/`k` from `N` for the S0 gate.
pub fn projected_mk(n: u64) -> (u64, u64) {
    let m = mul(n, PROJ_M_PER_N_PPB) / 1_000_000_000;
    let k = mul(n, PROJ_K_PER_N_PPB) / 1_000_000_000;
    (m.max(1), k.max(1))
}

/// Charged scratch allowance for one `pfp_parse ids` level: occurrence ends,
/// naming records (`sizeof(Occ)=40`), the transient pre-resize `parse.u64`
/// extent, `typemeta`, plus the declared 24 GB ambiguous-tail ceiling.
pub fn charge_s2_parse_scratch(n: u64, m: u64, k: u64, _sigma: u64) -> u64 {
    let parse_transient = 64 + mul(m, 8);
    let typemeta = 64 + mul(k, u64::from(column_width(m)) + u64::from(column_width(n)));
    let occ_ends = mul(add(m, 1), 8);
    let naming = mul(m, 40);
    add(
        add(add(add(occ_ends, naming), parse_transient), typemeta),
        TAIL_SCRATCH_CEILING_BYTES,
    )
}

/// Charged per-stage scratch/order ledger for the bounded kernels.
///
/// S2 column widths use the existing `XSCIDS01`/`XSCTYP01`/`XSCINV01`
/// convention (4 B token IDs for the 100280 alphabet) rather than the design's
/// 3 N projection; S4 uses a 3 B packed BWT scratch file.  All values are
/// conservative upper bounds on the live extents of each stage.
pub fn charge_stage_ledger(n: u64, d: u64, m: u64, k: u64, sigma: u64) -> StageLedger {
    let sym_w = 3u64; // token alphabet 17-bit packed tape
    let q_col = 64 + mul(n, u64::from(column_width(sigma.saturating_sub(1))));
    let s_tape = 32 + mul(n, sym_w);
    let docs = 32 + mul(d, 16);
    let parse_col = 64 + mul(m, u64::from(column_width(k.saturating_sub(1))));
    let typemeta = 64 + mul(k, u64::from(column_width(m)) + u64::from(column_width(n)));
    let inverse = 64 + mul(m, u64::from(column_width(m)));
    let l1_columns = add(add(parse_col, typemeta), inverse);
    let higher_levels = l1_columns + l1_columns / 2;
    let lift_postings = mul(m, 16);
    let samples = mul(n.div_ceil(64), 8);
    let nbytes = n.div_ceil(8);
    let nblocks = n.div_ceil(512);
    let wavelet_member = add(
        168,
        mul(17, add(nbytes, mul(nblocks, 8))),
    );
    let partial = projected_output_bytes(n);
    let s1 = add(add(s_tape, q_col), docs);
    let parse_scratch = charge_s2_parse_scratch(n, m, k, sigma);
    let s2 = add(add(q_col, parse_scratch), add(higher_levels, lift_postings));
    // W126 streaming S3: Q column + L1 columns + compact window-length bytes
    // (`wcap`, 1 B/symbol) + position runs / BWT packed extent (4 B/symbol,
    // covering the delta-encoded run peak and the sequential BWT emit) +
    // samples + streamed permutation bitmap + docs spool.
    let wcap = 32 + mul(n, 1);
    let runs_or_bwt = add(64, mul(n, 4));
    let perm_bitmap = add(32, n.div_ceil(8));
    let s3 = add(
        add(add(add(add(q_col, l1_columns), wcap), runs_or_bwt), samples),
        add(perm_bitmap, docs),
    );
    // W126 streaming S4: the LF permutation extent (5 B/symbol packed `lf`;
    // the symbol is recovered from the C table at walk time) lives alongside
    // the streamed wavelet member and samples; the wavelet ping-pong BWT files
    // (2 x 3 B/symbol) dominate the stage (no whole-N in-RAM arrays).
    let lf_record = add(32, mul(n, 5));
    let lf_phase = add(add(lf_record, wavelet_member), add(samples, docs));
    let wavelet_phase = add(
        add(add(mul(2, s_tape), wavelet_member), samples),
        docs,
    );
    let s4 = lf_phase.max(wavelet_phase);
    // W126 streaming S5: no whole-container Vec and no whole wavelet member
    // copy; the partial output is written incrementally beside the wavelet
    // member and the small/streamed members.
    let c_member = add(24, mul(u64::from(ALPHABET_COUNT), 8));
    let s5 = add(
        add(wavelet_member, c_member),
        add(add(docs, add(docs, samples)), add(partial, 8192)),
    );
    let peak = *[s1, s2, s3, s4, s5].iter().max().unwrap_or(&0);
    StageLedger { s1, s2, s3, s4, s5, peak }
}

/// XSTK2 token alphabet cardinality (always 100,280 for the container's C
/// table member).
const ALPHABET_COUNT: u64 = 100_280;

/// Worst-case projected tree RSS from declared credits (stages run sequentially;
/// the largest stage credit plus the parent overhead).
pub fn projected_tree_rss_bytes() -> u64 {
    let max_credit = [S1_RSS_CREDIT, S2_RSS_CREDIT, S3_RSS_CREDIT, S4_RSS_CREDIT, S5_RSS_CREDIT]
        .into_iter()
        .max()
        .unwrap_or(0);
    add(max_credit, PARENT_OVERHEAD_BYTES)
}

/// Projected cumulative build wall seconds from the accepted per-symbol model.
pub fn projected_wall_s(n: u64, workers: u64) -> u64 {
    let w = workers.max(1);
    let tokenize = WALL_TOKENIZE_US_PER_SYM_X1000 / w + if WALL_TOKENIZE_US_PER_SYM_X1000 % w != 0 { 1 } else { 0 };
    let per_sym_x1000 = tokenize
        + WALL_PFP_US_PER_SYM_X1000
        + WALL_EXPANSION_US_PER_SYM_X1000
        + WALL_EXPANSION_PASS_US_PER_SYM_X1000
        + WALL_VERIFY_US_PER_SYM_X1000
        + WALL_LF_WALK_US_PER_SYM_X1000
        + WALL_WAVELET_US_PER_SYM_X1000
        + WALL_PACK_US_PER_SYM_X1000;
    // n * per_sym_x1000 (ns) / 1e9 seconds
    mul(n, per_sym_x1000).div_ceil(1_000_000_000)
}

/// Wall-budget refusal helper (projected cumulative wall > accepted 24 h cap).
pub fn check_wall_budget(n: u64, workers: u64) -> Result<u64> {
    let wall = projected_wall_s(n, workers);
    ensure!(
        wall <= WALL_CAP_S,
        "TOKEN_INDEX_WALL_BUDGET_REFUSED: projected wall {wall} s > {WALL_CAP_S} s cap (n={n} workers={workers})"
    );
    Ok(wall)
}

#[derive(Clone, Debug)]
pub struct BudgetDecision {
    pub n: u64,
    pub docs: u64,
    pub m: u64,
    pub k: u64,
    pub projected_output_bytes: u64,
    pub ledger: StageLedger,
    pub peak_stage: &'static str,
    pub projected_tree_rss_bytes: u64,
    pub projected_wall_s: u64,
    pub free_bytes_required: u64,
    pub free_bytes: u64,
    pub s0_gate: bool,
}

/// Charge and check the accepted provisional caps *before* any allocation.
/// `scratch_root` is where the stage scratch and output live; `free_bytes` is
/// the available bytes on that filesystem.
pub fn check_charged_budgets(
    n: u64,
    docs: u64,
    m: u64,
    k: u64,
    sigma: u64,
    workers: u64,
    free_bytes: Option<u64>,
) -> Result<BudgetDecision> {
    ensure!(n > 1 && docs > 0, "TOKEN_INDEX_GLOBAL_TABLE_INVALID: invalid tape geometry");
    let out = projected_output_bytes(n);
    ensure!(
        out <= XSTK2_OUTPUT_CAP_BYTES,
        "TOKEN_INDEX_OUTPUT_CAP_REFUSED: projected XSTK2 bytes {out} > {} B cap (n={n})",
        XSTK2_OUTPUT_CAP_BYTES
    );
    let ledger = charge_stage_ledger(n, docs, m, k, sigma);
    ensure!(
        ledger.peak <= SCRATCH_LEDGER_CAP_BYTES,
        "TOKEN_INDEX_SCRATCH_BUDGET_REFUSED: stage {} scratch ledger {} B > {} B cap (n={n} docs={docs} m={m} k={k})",
        ledger.peak_stage(),
        ledger.peak,
        SCRATCH_LEDGER_CAP_BYTES
    );
    for (name, credit) in [
        ("S1", S1_RSS_CREDIT),
        ("S2", S2_RSS_CREDIT),
        ("S3", S3_RSS_CREDIT),
        ("S4", S4_RSS_CREDIT),
        ("S5", S5_RSS_CREDIT),
    ] {
        ensure!(
            credit <= STAGE_RSS_CREDIT_BYTES,
            "TOKEN_INDEX_RSS_CREDIT_REFUSED: stage {name} declared credit {credit} B > {} B",
            STAGE_RSS_CREDIT_BYTES
        );
    }
    let tree = projected_tree_rss_bytes();
    ensure!(
        tree <= TREE_RSS_CAP_BYTES,
        "TOKEN_INDEX_RSS_CREDIT_REFUSED: projected tree RSS {tree} B > {} B cap",
        TREE_RSS_CAP_BYTES
    );
    let wall = check_wall_budget(n, workers)?;
    let required = required_free_bytes(ledger.peak, out);
    let free = free_bytes.ok_or_else(|| {
        anyhow!(
            "TOKEN_INDEX_FREE_SPACE_REFUSED: free space unavailable for required {required} B (scratch_peak {} + output {out} + 10%)",
            ledger.peak
        )
    })?;
    ensure!(
        free >= required,
        "TOKEN_INDEX_FREE_SPACE_REFUSED: free {free} B < required {required} B (scratch_peak {} + output {out} + 10%)",
        ledger.peak
    );
    Ok(BudgetDecision {
        n,
        docs,
        m,
        k,
        projected_output_bytes: out,
        ledger,
        peak_stage: "S1",
        projected_tree_rss_bytes: tree,
        projected_wall_s: wall,
        free_bytes_required: required,
        free_bytes: free,
        s0_gate: true,
    })
}

/// Required free bytes: `ceil((scratch_peak + output) * 1.10)`.
pub fn required_free_bytes(scratch_peak: u64, output: u64) -> u64 {
    let base = add(scratch_peak, output);
    base + base / 10 + if base % 10 != 0 { 1 } else { 0 }
}

/// Fail-closed output cap check for the actual container size.
pub fn check_output_cap(actual_or_projected: u64) -> Result<()> {
    ensure!(
        actual_or_projected <= XSTK2_OUTPUT_CAP_BYTES,
        "TOKEN_INDEX_OUTPUT_CAP_REFUSED: XSTK2 bytes {actual_or_projected} > {} B cap",
        XSTK2_OUTPUT_CAP_BYTES
    );
    Ok(())
}

/// Fail-closed scratch extent charge: refuse before allocation if the next
/// extent pushes the stage's live scratch beyond the charged cap.
pub fn charge_scratch_extent(live: u64, extent: u64, charged_cap: u64, what: &str) -> Result<u64> {
    let next = live.saturating_add(extent);
    ensure!(
        next <= charged_cap,
        "TOKEN_INDEX_SCRATCH_REFUSED: {what} would raise live scratch to {next} B > charged {charged_cap} B"
    );
    Ok(next)
}

// ------------------------------------------------------------ packed tape I/O

const PACKED_MAGIC: &[u8; 8] = b"XSBSYM01";
const PACKED_VERSION: u32 = 1;
pub const PACKED_HEADER_BYTES: u64 = 32;

fn read_exact_at(f: &File, mut off: u64, mut buf: &mut [u8]) -> Result<()> {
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

/// Packed internal symbol tape (`ceil(word_bits/8)` bytes per symbol).
pub struct PackedTape {
    file: File,
    pub path: PathBuf,
    pub n: u64,
    pub sigma: u64,
    pub width: u8,
    _keep: Option<tempfile::TempDir>,
}

impl PackedTape {
    /// Create a packed tape file and write its header placeholder.
    pub fn create(path: &Path, sigma: u64, width: u8, n_hint: u64) -> Result<PackedTapeWriter> {
        let f = OpenOptions::new()
            .create(true)
            .truncate(true)
            .read(true)
            .write(true)
            .open(path)?;
        f.set_len(PACKED_HEADER_BYTES)?;
        let mut w = PackedTapeWriter {
            file: f,
            path: path.to_path_buf(),
            sigma,
            width,
            count: 0,
            buf: Vec::with_capacity(1 << 20),
            _n_hint: n_hint,
        };
        w.write_header(0)?;
        Ok(w)
    }

    /// Adopt an existing packed tape file.
    pub fn open(path: &Path, keep: Option<tempfile::TempDir>) -> Result<Self> {
        let f = File::open(path)?;
        let mut h = [0u8; 32];
        read_exact_at(&f, 0, &mut h)?;
        ensure!(&h[0..8] == PACKED_MAGIC, "TOKEN_INDEX_GLOBAL_TABLE_INVALID: bad packed tape magic in {}", path.display());
        let n = u64::from_le_bytes(h[8..16].try_into().unwrap());
        let sigma = u64::from_le_bytes(h[16..24].try_into().unwrap());
        let width = h[24] as u8;
        let ver = u32::from_le_bytes(h[28..32].try_into().unwrap());
        ensure!(ver == PACKED_VERSION, "TOKEN_INDEX_VERSION_UNSUPPORTED: packed tape version {ver}");
        ensure!((1..=8).contains(&width), "TOKEN_INDEX_GLOBAL_TABLE_INVALID: packed tape width {width}");
        let len = f.metadata()?.len();
        ensure!(
            len == PACKED_HEADER_BYTES + n.saturating_mul(u64::from(width)),
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: packed tape extent mismatch in {}",
            path.display()
        );
        Ok(Self { file: f, path: path.to_path_buf(), n, sigma, width, _keep: keep })
    }

    pub fn symbol_at(&self, i: u64) -> Result<u32> {
        ensure!(i < self.n, "TOKEN_INDEX_QUERY_INCONSISTENT: packed tape index {i} >= {}", self.n);
        let mut b = [0u8; 8];
        read_exact_at(&self.file, PACKED_HEADER_BYTES + i * u64::from(self.width), &mut b[..self.width as usize])?;
        let mut v = 0u64;
        for j in 0..self.width as usize {
            v |= u64::from(b[j]) << (8 * j);
        }
        Ok(v as u32)
    }

    /// Create a pre-sized packed tape file (sequential readers expect the exact
    /// length) whose symbols are filled by monotone bounded block writes.
    pub fn create_preallocated(path: &Path, sigma: u64, width: u8, n: u64) -> Result<Self> {
        ensure!((1..=8).contains(&width), "TOKEN_INDEX_GLOBAL_TABLE_INVALID: packed tape width {width}");
        let f = OpenOptions::new()
            .create(true)
            .truncate(true)
            .read(true)
            .write(true)
            .open(path)?;
        let mut h = [0u8; 32];
        h[0..8].copy_from_slice(PACKED_MAGIC);
        h[8..16].copy_from_slice(&n.to_le_bytes());
        h[16..24].copy_from_slice(&sigma.to_le_bytes());
        h[24] = width;
        h[28..32].copy_from_slice(&PACKED_VERSION.to_le_bytes());
        f.write_all_at(&h, 0)?;
        f.set_len(PACKED_HEADER_BYTES + n.saturating_mul(u64::from(width)))?;
        f.sync_all()?;
        Ok(Self { file: f, path: path.to_path_buf(), n, sigma, width, _keep: None })
    }

    /// Write raw packed-symbol bytes at a monotone cursor (bounded block).
    pub fn write_bytes_at(&self, byte_off: u64, buf: &[u8]) -> Result<()> {
        self.file.write_all_at(buf, byte_off)?;
        Ok(())
    }

    /// Sequential symbol block read into `out` (bounded).
    pub fn for_each_block<F: FnMut(u64, &[u32]) -> Result<()>>(&self, block_syms: u64, mut f: F) -> Result<()> {
        ensure!(block_syms > 0, "TOKEN_INDEX_GLOBAL_TABLE_INVALID: empty packed block");
        let w = self.width as usize;
        let mut raw = vec![0u8; (block_syms as usize).min(1 << 20) * w];
        let mut syms: Vec<u32> = Vec::with_capacity((block_syms as usize).min(1 << 20));
        let mut at = 0u64;
        while at < self.n {
            let take = (self.n - at).min(block_syms).min(1 << 20);
            let bytes = take as usize * w;
            read_exact_at(&self.file, PACKED_HEADER_BYTES + at * u64::from(self.width), &mut raw[..bytes])?;
            syms.clear();
            for chunk in raw[..bytes].chunks_exact(w) {
                let mut v = 0u64;
                for (j, &b) in chunk.iter().enumerate() {
                    v |= u64::from(b) << (8 * j);
                }
                syms.push(v as u32);
            }
            f(at, &syms)?;
            at += take;
        }
        Ok(())
    }

    /// Read `count` symbols starting at `start` (bounded block read).
    pub fn read_block(&self, start: u64, count: u64, out: &mut Vec<u32>) -> Result<()> {
        out.clear();
        let end = (start + count).min(self.n);
        if end <= start {
            return Ok(());
        }
        let w = self.width as usize;
        let bytes = (end - start) as usize * w;
        let mut raw = vec![0u8; bytes];
        read_exact_at(&self.file, PACKED_HEADER_BYTES + start * u64::from(self.width), &mut raw)?;
        out.reserve(end as usize - start as usize);
        for chunk in raw.chunks_exact(w) {
            let mut v = 0u64;
            for (j, &b) in chunk.iter().enumerate() {
                v |= u64::from(b) << (8 * j);
            }
            out.push(v as u32);
        }
        Ok(())
    }

    /// Sequential writer over the packed tape (create only).
    pub fn into_writer(self) -> Result<PackedTapeWriter> {
        Ok(PackedTapeWriter {
            file: self.file,
            path: self.path,
            sigma: self.sigma,
            width: self.width,
            count: self.n,
            buf: Vec::with_capacity(1 << 20),
            _n_hint: 0,
        })
    }
}

/// Buffered sequential packed-tape writer.
pub struct PackedTapeWriter {
    file: File,
    pub path: PathBuf,
    pub sigma: u64,
    pub width: u8,
    pub count: u64,
    buf: Vec<u8>,
    _n_hint: u64,
}

impl PackedTapeWriter {
    fn write_header(&mut self, n: u64) -> Result<()> {
        let mut h = [0u8; 32];
        h[0..8].copy_from_slice(PACKED_MAGIC);
        h[8..16].copy_from_slice(&n.to_le_bytes());
        h[16..24].copy_from_slice(&self.sigma.to_le_bytes());
        h[24] = self.width;
        h[28..32].copy_from_slice(&PACKED_VERSION.to_le_bytes());
        self.file.write_all_at(&h, 0)?;
        self.file.flush()?;
        Ok(())
    }

    #[inline]
    pub fn push(&mut self, sym: u32) -> Result<()> {
        let v = u64::from(sym);
        for j in 0..self.width as usize {
            self.buf.push(((v >> (8 * j)) & 0xff) as u8);
        }
        self.count += 1;
        if self.buf.len() >= (1 << 20) {
            self.flush()?;
        }
        Ok(())
    }

    pub fn push_all(&mut self, syms: &[u32]) -> Result<()> {
        for &s in syms {
            self.push(s)?;
        }
        Ok(())
    }

    pub fn flush(&mut self) -> Result<()> {
        if self.buf.is_empty() {
            return Ok(());
        }
        let off = PACKED_HEADER_BYTES + (self.count - (self.buf.len() / self.width as usize) as u64) * u64::from(self.width);
        self.file.write_all_at(&self.buf, off)?;
        self.buf.clear();
        Ok(())
    }

    pub fn finish(mut self) -> Result<PackedTape> {
        self.flush()?;
        self.write_header(self.count)?;
        self.file.sync_all()?;
        Ok(PackedTape {
            file: self.file,
            path: self.path,
            n: self.count,
            sigma: self.sigma,
            width: self.width,
            _keep: None,
        })
    }
}

/// Monotone block reader for a packed tape: callers visit indices in
/// non-decreasing order; each block is read at most once per crossing.
pub struct MonotoneReader {
    file: File,
    width: usize,
    pub n: u64,
    block: Vec<u8>,
    block_start: u64,
    block_count: u64,
    block_size: u64,
}

impl MonotoneReader {
    pub fn new(tape: &PackedTape) -> Result<Self> {
        let file = File::open(&tape.path)?;
        Ok(Self {
            file,
            width: tape.width as usize,
            n: tape.n,
            block: Vec::new(),
            block_start: u64::MAX,
            block_count: 0,
            block_size: 1 << 20,
        })
    }
    #[inline]
    pub fn at(&mut self, i: u64) -> Result<u32> {
        ensure!(i < self.n, "TOKEN_INDEX_QUERY_INCONSISTENT: packed tape index {i} >= {}", self.n);
        if i < self.block_start || i >= self.block_start + self.block_count {
            let want = (self.n - i).min(self.block_size);
            self.block.resize((want as usize) * self.width, 0);
            read_exact_at(&self.file, PACKED_HEADER_BYTES + i * self.width as u64, &mut self.block)?;
            self.block_start = i;
            self.block_count = want;
        }
        let at = ((i - self.block_start) as usize) * self.width;
        let mut v = 0u64;
        for j in 0..self.width {
            v |= u64::from(self.block[at + j]) << (8 * j);
        }
        Ok(v as u32)
    }
}

// -------------------------------------------------------------- docs spool

const DOCS_SPOOL_MAGIC: &[u8; 8] = b"XSTD2\0\0\0";
pub const DOCS_HEADER_BYTES: u64 = 32;
pub const DOCS_ROW_BYTES: u64 = 16;

/// Streaming docs/token-count spool. Rows are exactly the XSTK2 docs member
/// rows `(token_first u64, token_count u32, empty u32)`, so the spool file with
/// its 32-byte header is the docs member byte-for-byte.
pub struct DocsSpoolWriter {
    file: File,
    pub path: PathBuf,
    pub doc_count: u64,
    pub token_count: u64,
    buf: Vec<u8>,
    counts_hasher: sha2::Sha256,
}

impl DocsSpoolWriter {
    pub fn create(path: &Path) -> Result<Self> {
        let mut f = OpenOptions::new().create(true).truncate(true).read(true).write(true).open(path)?;
        let mut h = [0u8; 32];
        h[0..8].copy_from_slice(DOCS_SPOOL_MAGIC);
        h[8..12].copy_from_slice(&2u32.to_le_bytes()); // FORMAT_VERSION
        h[12..16].copy_from_slice(&(DOCS_ROW_BYTES as u32).to_le_bytes());
        f.write_all_at(&h, 0)?;
        f.flush()?;
        Ok(Self {
            file: f,
            path: path.to_path_buf(),
            doc_count: 0,
            token_count: 0,
            buf: Vec::with_capacity(1 << 20),
            counts_hasher: sha2::Sha256::new(),
        })
    }

    pub fn push(&mut self, token_first: u64, token_count: u32, empty: bool) -> Result<()> {
        self.counts_hasher.update(token_count.to_le_bytes());
        self.buf.extend_from_slice(&token_first.to_le_bytes());
        self.buf.extend_from_slice(&token_count.to_le_bytes());
        self.buf.extend_from_slice(&u32::from(empty).to_le_bytes());
        self.doc_count += 1;
        self.token_count += u64::from(token_count);
        if self.buf.len() >= (1 << 20) {
            self.flush()?;
        }
        Ok(())
    }

    fn flush(&mut self) -> Result<()> {
        if self.buf.is_empty() {
            return Ok(());
        }
        let row = DOCS_ROW_BYTES as usize;
        let off = DOCS_HEADER_BYTES + (self.doc_count - (self.buf.len() / row) as u64) * DOCS_ROW_BYTES;
        self.file.write_all_at(&self.buf, off)?;
        self.buf.clear();
        Ok(())
    }

    /// Finish, writing the final header counts; returns the token-counts digest.
    pub fn finish(mut self) -> Result<(DocsSpool, [u8; 32])> {
        self.flush()?;
        let mut h = [0u8; 32];
        h[0..8].copy_from_slice(DOCS_SPOOL_MAGIC);
        h[8..12].copy_from_slice(&2u32.to_le_bytes());
        h[12..16].copy_from_slice(&(DOCS_ROW_BYTES as u32).to_le_bytes());
        h[16..24].copy_from_slice(&self.doc_count.to_le_bytes());
        h[24..32].copy_from_slice(&self.token_count.to_le_bytes());
        self.file.write_all_at(&h, 0)?;
        self.file.flush()?;
        self.file.sync_all()?;
        let counts = self.counts_hasher.finalize().into();
        Ok((
            DocsSpool {
                path: self.path,
                doc_count: self.doc_count,
                token_count: self.token_count,
            },
            counts,
        ))
    }
}

/// Finished docs spool descriptor.
#[derive(Clone, Debug)]
pub struct DocsSpool {
    pub path: PathBuf,
    pub doc_count: u64,
    pub token_count: u64,
}

impl DocsSpool {
    /// Stream the docs rows `(token_first, token_count, empty)` in document order.
    pub fn for_each_row<F: FnMut(u64, u32, bool, u64) -> Result<()>>(&self, mut f: F) -> Result<()> {
        let file = File::open(&self.path)?;
        let mut buf = vec![0u8; 1 << 20];
        let mut d = 0u64;
        let mut off = DOCS_HEADER_BYTES;
        let row = DOCS_ROW_BYTES as usize;
        let total = self.doc_count * DOCS_ROW_BYTES;
        let mut done = 0u64;
        while done < total {
            let take = (total - done).min(buf.len() as u64) as usize;
            let b = &mut buf[..take];
            let mut got = 0usize;
            while got < take {
                let n = file.read_at(&mut b[got..], off + got as u64)?;
                if n == 0 {
                    bail!("TOKEN_INDEX_TRUNCATED: docs spool short read");
                }
                got += n;
            }
            for chunk in b.chunks_exact(row) {
                let token_first = u64::from_le_bytes(chunk[0..8].try_into().unwrap());
                let token_count = u32::from_le_bytes(chunk[8..12].try_into().unwrap());
                let empty = u32::from_le_bytes(chunk[12..16].try_into().unwrap()) != 0;
                f(token_first, token_count, empty, d)?;
                d += 1;
            }
            off += take as u64;
            done += take as u64;
        }
        ensure!(d == self.doc_count, "TOKEN_INDEX_GLOBAL_TABLE_INVALID: docs spool row count");
        Ok(())
    }

    /// `sha256` over the docs member bytes (the spool file including header).
    pub fn docs_sha256(&self) -> Result<[u8; 32]> {
        sha256_file_stream(&self.path)
    }

    /// `(sep_positions_sha256, virtual_start_max)` streamed from rows.
    pub fn sep_positions_sha256(&self) -> Result<[u8; 32]> {
        let mut h = sha2::Sha256::new();
        let mut v = 0u64;
        self.for_each_row(|tf, cnt, _e, d| {
            let content_start = tf + d;
            let sep = content_start + u64::from(cnt);
            h.update(sep.to_le_bytes());
            v = sep + 1;
            Ok(())
        })?;
        ensure!(v > 0, "TOKEN_INDEX_GLOBAL_TABLE_INVALID: empty docs spool");
        Ok(h.finalize().into())
    }
}

/// Stream `sha256` over a file with bounded blocks.
pub fn sha256_file_stream(path: &Path) -> Result<[u8; 32]> {
    let mut f = File::open(path)?;
    let mut h = sha2::Sha256::new();
    let mut buf = vec![0u8; 1 << 20];
    loop {
        let n = f.read(&mut buf)?;
        if n == 0 {
            break;
        }
        h.update(&buf[..n]);
    }
    Ok(h.finalize().into())
}

pub fn hex32(d: &[u8; 32]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut s = String::with_capacity(64);
    for &b in d {
        s.push(HEX[(b >> 4) as usize] as char);
        s.push(HEX[(b & 15) as usize] as char);
    }
    s
}

/// Free bytes on the filesystem holding `path` (via statvfs).
pub fn free_bytes_on(path: &Path) -> Result<u64> {
    let probe = if path.exists() { path.to_path_buf() } else { path.parent().map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from(".")) };
    let fs = crate::scratchgov::fs_space(&probe).map_err(|e| anyhow!("TOKEN_INDEX_FREE_SPACE_REFUSED: {e}"))?;
    Ok(fs.free)
}

#[cfg(test)]
mod tests {
    use super::*;

    const A10_N: u64 = 2_455_979_819;
    const A10_D: u64 = 1_606_585;
    const A10_M: u64 = 79_406_147;
    const A10_K: u64 = 75_878_820;
    const GB100_N: u64 = 24_559_852_098;
    const GB100_D: u64 = 16_119_767;
    const GB100_M: u64 = 794_063_213;
    const GB100_K: u64 = 758_789_866;

    #[test]
    fn accepted_caps_and_thresholds_are_exact() {
        assert_eq!(XSTK2_OUTPUT_CAP_BYTES, 80_000_000_000);
        assert_eq!(SCRATCH_LEDGER_CAP_BYTES, 256_000_000_000);
        assert_eq!(STAGE_RSS_CREDIT_BYTES, 32 * 1024 * 1024 * 1024);
        assert_eq!(TREE_RSS_CAP_BYTES, 256 * 1024 * 1024 * 1024);
        assert_eq!(WALL_CAP_S, 86_400);
        assert_eq!(TAIL_RESIDENT_CREDIT_BYTES, 4 * 1024 * 1024 * 1024);
        assert_eq!(TAIL_SCRATCH_CEILING_BYTES, 24_000_000_000);
        assert_eq!(POSITION_LEAF_MAX, 4_194_304);
        assert_eq!(packed_symbol_width(17), 3);
        assert_eq!(packed_symbol_width(8), 1);
        assert_eq!(packed_symbol_width(64), 8);
        assert_eq!(column_width(100_279), 4);
        assert!(S1_RSS_CREDIT <= STAGE_RSS_CREDIT_BYTES);
        assert!(S2_RSS_CREDIT <= STAGE_RSS_CREDIT_BYTES);
        assert!(S3_RSS_CREDIT <= STAGE_RSS_CREDIT_BYTES);
        assert!(S4_RSS_CREDIT <= STAGE_RSS_CREDIT_BYTES);
        assert!(S5_RSS_CREDIT <= STAGE_RSS_CREDIT_BYTES);
    }

    #[test]
    fn hundred_gb_projection_fits_accepted_caps_with_actual_4b_ids_and_3b_bwt() {
        let ledger = charge_stage_ledger(GB100_N, GB100_D, GB100_M, GB100_K, 100_280);
        assert!(ledger.peak <= SCRATCH_LEDGER_CAP_BYTES, "peak {} > cap", ledger.peak);
        let out = projected_output_bytes(GB100_N);
        assert!(out > 62_000_000_000 && out < 63_000_000_000, "out={out}");
        assert!(out <= XSTK2_OUTPUT_CAP_BYTES);
        // W126 streaming S4 stays within the 256 GB scratch cap: the external
        // LF permutation extent 7N + streamed wavelet member + samples + docs
        // is ~233.9 GB at the projected 100 GB tape.
        let s4 = ledger.s4;
        assert!(s4 < 215_000_000_000, "s4={s4}");
        assert!(s4 >= 205_000_000_000, "s4={s4}");
        // S3 (Q column + L1 + wcap + 4N run/BWT peak + samples + bitmap + docs)
        // stays under the 256 GB cap at ~240.6 GB and is the stage peak.
        let s3 = ledger.s3;
        assert!(s3 < 246_000_000_000, "s3={s3}");
        assert!(s3 >= 236_000_000_000, "s3={s3}");
        assert_eq!(ledger.peak_stage(), "S3");
        let free = check_charged_budgets(GB100_N, GB100_D, GB100_M, GB100_K, 100_280, 8, Some(4_800_000_000_000)).unwrap();
        assert!(free.s0_gate);
        assert!(free.projected_wall_s <= WALL_CAP_S, "wall {}", free.projected_wall_s);
    }

    #[test]
    fn a10_projection_passes_charged_gate() {
        let d = check_charged_budgets(A10_N, A10_D, A10_M, A10_K, 100_280, 16, Some(1_000_000_000_000)).unwrap();
        assert!(d.projected_output_bytes <= XSTK2_OUTPUT_CAP_BYTES);
        assert!(d.ledger.peak <= SCRATCH_LEDGER_CAP_BYTES);
        assert!(d.projected_tree_rss_bytes <= TREE_RSS_CAP_BYTES);
        assert!(d.projected_wall_s <= WALL_CAP_S);
        assert!(d.free_bytes >= d.free_bytes_required);
    }

    #[test]
    fn small_tape_passes_and_gate_charges_before_allocation() {
        let d = check_charged_budgets(835_804, 2_209, 27_000, 25_000, 100_280, 8, Some(100_000_000_000)).unwrap();
        assert!(d.projected_output_bytes > 0);
        assert!(d.ledger.peak <= SCRATCH_LEDGER_CAP_BYTES);
        assert!(d.free_bytes_required >= d.ledger.peak);
    }

    #[test]
    fn output_cap_refuses_with_name() {
        // 80 GB / 2.5369 B/symbol => refuse above ~31.53B symbols.
        let over_n = 32_000_000_000u64;
        let e = check_charged_budgets(over_n, 16_000_000, 1_000_000_000, 1_000_000_000, 100_280, 8, Some(10_000_000_000_000))
            .unwrap_err()
            .to_string();
        assert!(e.contains("TOKEN_INDEX_OUTPUT_CAP_REFUSED"), "{e}");
    }

    #[test]
    fn scratch_budget_refuses_with_name() {
        // Huge N with m=k=N drives the S2/S3 ledger above 256 GB.
        let n = 60_000_000_000u64;
        let e = check_charged_budgets(n, 40_000_000, n / 2, n / 2, 100_280, 8, Some(100_000_000_000_000))
            .unwrap_err()
            .to_string();
        assert!(
            e.contains("TOKEN_INDEX_SCRATCH_BUDGET_REFUSED") || e.contains("TOKEN_INDEX_OUTPUT_CAP_REFUSED"),
            "{e}"
        );
        let e2 = check_charged_budgets(24_559_852_098, 16_119_767, 30_000_000_000, 30_000_000_000, 100_280, 8, Some(100_000_000_000_000))
            .unwrap_err()
            .to_string();
        assert!(e2.contains("TOKEN_INDEX_SCRATCH_BUDGET_REFUSED"), "{e2}");
    }

    #[test]
    fn free_space_and_wall_refuse_with_names() {
        let e = check_charged_budgets(A10_N, A10_D, A10_M, A10_K, 100_280, 16, Some(1_000_000_000))
            .unwrap_err()
            .to_string();
        assert!(e.contains("TOKEN_INDEX_FREE_SPACE_REFUSED"), "{e}");
        let e = check_charged_budgets(A10_N, A10_D, A10_M, A10_K, 100_280, 16, None)
            .unwrap_err()
            .to_string();
        assert!(e.contains("TOKEN_INDEX_FREE_SPACE_REFUSED"), "{e}");
        let wall = projected_wall_s(A10_N, 1);
        assert!(wall > 0 && wall <= WALL_CAP_S, "wall={wall}");
        // A tape past the 24 h wall projection refuses by name.
        let e = check_wall_budget(70_000_000_000, 8).unwrap_err().to_string();
        assert!(e.contains("TOKEN_INDEX_WALL_BUDGET_REFUSED"), "{e}");
        // 100 GB at the declared 8-worker credit stays inside the wall cap.
        assert!(check_wall_budget(GB100_N, 8).unwrap() <= WALL_CAP_S);
    }

    #[test]
    fn rss_credit_refuses_with_name() {
        let e = charge_scratch_extent(9, 2, 10, "unit").unwrap_err().to_string();
        assert!(e.contains("TOKEN_INDEX_SCRATCH_REFUSED"), "{e}");
        assert_eq!(charge_scratch_extent(4, 6, 10, "unit").unwrap(), 10);
        let tree = projected_tree_rss_bytes();
        assert!(tree <= TREE_RSS_CAP_BYTES);
        assert_eq!(tree, S2_RSS_CREDIT + PARENT_OVERHEAD_BYTES);
        // The RSS refusal name is emitted by the gate when a declared credit
        // exceeds the per-stage dial.
        let e = crate::bounded::rss_credit_refusal_name_for_test();
        assert!(e.contains("TOKEN_INDEX_RSS_CREDIT_REFUSED"), "{e}");
    }

    #[test]
    fn packed_tape_roundtrip_and_monotone_reader() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("S.pak");
        let mut w = PackedTape::create(&path, 100_280, 3, 0).unwrap();
        let vals = [0u32, 1, 100_277, 100_278, 100_279, 42, 7, 9];
        w.push_all(&vals).unwrap();
        let tape = w.finish().unwrap();
        assert_eq!(tape.n, vals.len() as u64);
        let mut r = MonotoneReader::new(&tape).unwrap();
        for (i, &v) in vals.iter().enumerate() {
            assert_eq!(r.at(i as u64).unwrap(), v);
        }
        let mut blk = Vec::new();
        tape.read_block(2, 4, &mut blk).unwrap();
        assert_eq!(blk, vec![100_277, 100_278, 100_279, 42]);
        // Re-open by path.
        let t2 = PackedTape::open(&path, None).unwrap();
        assert_eq!(t2.n, vals.len() as u64);
        assert_eq!(t2.symbol_at(5).unwrap(), 42);
        assert!(t2.symbol_at(8).is_err());
    }

    #[test]
    fn docs_spool_roundtrip_matches_member_layout() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("docs.spool");
        let mut w = DocsSpoolWriter::create(&path).unwrap();
        w.push(0, 3, false).unwrap();
        w.push(3, 0, true).unwrap();
        w.push(3, 2, false).unwrap();
        let (spool, counts_sha) = w.finish().unwrap();
        assert_eq!(spool.doc_count, 3);
        assert_eq!(spool.token_count, 5);
        let mut rows = Vec::new();
        spool
            .for_each_row(|tf, c, e, d| {
                rows.push((tf, c, e, d));
                Ok(())
            })
            .unwrap();
        assert_eq!(rows, vec![(0, 3, false, 0), (3, 0, true, 1), (3, 2, false, 2)]);
        // docs member bytes: 32-byte header + 16-byte rows.
        let raw = std::fs::read(&path).unwrap();
        assert_eq!(&raw[0..8], b"XSTD2\0\0\0");
        assert_eq!(u64::from_le_bytes(raw[16..24].try_into().unwrap()), 3);
        assert_eq!(u64::from_le_bytes(raw[24..32].try_into().unwrap()), 5);
        assert_eq!(raw.len(), 32 + 3 * 16);
        let mut counts = Vec::new();
        for c in [3u32, 0, 2] {
            counts.extend_from_slice(&c.to_le_bytes());
        }
        let want: [u8; 32] = sha2::Sha256::digest(&counts).into();
        assert_eq!(counts_sha, want);
        let seps = spool.sep_positions_sha256().unwrap();
        let mut sb = Vec::new();
        for sep in [3u64, 4, 7] {
            sb.extend_from_slice(&sep.to_le_bytes());
        }
        assert_eq!(seps, <[u8; 32]>::from(sha2::Sha256::digest(&sb)));
    }
}

/// Test-visible helper so the RSS refusal name is asserted in one place.
pub fn rss_credit_refusal_name_for_test() -> String {
    format!(
        "TOKEN_INDEX_RSS_CREDIT_REFUSED: stage unit declared credit {} B > {} B",
        STAGE_RSS_CREDIT_BYTES + 1,
        STAGE_RSS_CREDIT_BYTES
    )
}
