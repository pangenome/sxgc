//! Bounded streaming kernels and resource projections for the global token-space
//! index (W124; design `docs/bounded-100gb-xstk2-design-w123.md`).
//!
//! Every stage declares a bounded resident workspace and a charged scratch/order
//! ledger derived from `N`, `D`, `m`, `k` *before* any corpus-proportional
//! allocation.  Those numbers are projections and telemetry only: the
//! operator-approved resource policy imposes no fixed output, scratch,
//! stage/tree RSS, or wall refusal caps.  Product admission checks the physical
//! free space on the target scratch/output filesystem(s) with a documented 10%
//! safety margin (`TOKEN_INDEX_FREE_SPACE_REFUSED` when insufficient), while
//! physical memory is enforced by the gate runner's cgroup v2 and RLIMIT
//! controls.  There is no fallback, no alternate ordering path, and no
//! environment gate; correctness/format/numeric/integrity guards remain
//! fail-closed (`docs/resource-policy.md`).
//!
//! Large scratch extents are streamed with bounded blocks (`pread`/`pwrite`);
//! the internal symbol tape is packed at `ceil(word_bits / 8)` bytes per symbol
//! (3 B for the 17-bit token alphabet, 1 B for bytes), while the PFP `XSCIDS01`
//! columns keep their existing width convention unchanged.

use anyhow::{anyhow, bail, ensure, Result};
use sha2::Digest;
use std::fs::{File, OpenOptions};
use std::io::{Read, Write};
use std::os::unix::fs::{FileExt, MetadataExt};
use std::path::{Path, PathBuf};

// ------------------------------------------------ declared bounded projections

/// Documented free-space safety margin: require 110% of the projected
/// scratch + output bytes.  This is a physical-fit margin, not a byte cap.
pub const FREE_SPACE_SAFETY_MARGIN_PCT: u64 = 10;

/// Streaming block size for sequential scratch scans.
pub const STREAM_BLOCK_BYTES: u64 = 64 << 20;
/// Declared resident credit for gathered ambiguous PFP tails (4 GiB).
pub const TAIL_RESIDENT_CREDIT_BYTES: u64 = 4_294_967_296;
/// Projection term for the spilled ambiguous-tail extent (24 GB).
pub const TAIL_SCRATCH_CEILING_BYTES: u64 = 24_000_000_000;
/// Execution-only position credit for one streaming expansion pass (2^28).
pub const POSITION_CREDIT: u64 = 268_435_456;
/// In-memory leaf refinement cap for one streaming S3 run (2M positions).
/// Wave-2 leaf workspaces pre-gather 65-symbol windows + `sym_prev` per
/// position; 2M positions x 384 charged bytes x 16 workers is the declared
/// bounded leaf workspace at the projected 100 GB geometry.
pub const POSITION_LEAF_MAX: u64 = 2_097_152;
/// Parent process overhead charged above the largest stage projection (~2 GiB).
pub const PARENT_OVERHEAD_BYTES: u64 = 2_147_483_648;
/// Fixed resident bytes of the no-copy byte raw Q source: dense present-byte
/// map (512 B) + fixed 16 x 4 KiB raw block cache + scalar/control state. The
/// value is independent of raw length; the raw file remains the only text copy.
pub const BYTE_Q_MAP_BYTES: u64 = 512;
pub const BYTE_Q_CACHE_BLOCK_BYTES: usize = 4096;
pub const BYTE_Q_CACHE_SLOTS: usize = 16;
pub const BYTE_Q_SOURCE_RESIDENT_BYTES: u64 =
    BYTE_Q_MAP_BYTES + (BYTE_Q_CACHE_BLOCK_BYTES as u64) * (BYTE_Q_CACHE_SLOTS as u64) + 256;

/// Declared resident workspace projections per stage (telemetry and algorithm
/// sizing; not admission refusal caps).
pub const S1_RSS_CREDIT: u64 = 17_179_869_184; // 16 GiB
pub const S2_RSS_CREDIT: u64 = 34_359_738_368; // 32 GiB
pub const S3_RSS_CREDIT: u64 = 34_359_738_368; // 32 GiB
pub const S4_RSS_CREDIT: u64 = 17_179_869_184; // 16 GiB
pub const S5_RSS_CREDIT: u64 = 8_589_934_592; // 8 GiB
pub const QUERY_RSS_CREDIT: u64 = 68_719_476_736; // 64 GiB streaming open

// ------------------------------------------------------------ resource policy

/// Policy identity carried through the stage seams.  It deliberately carries no
/// numeric caps: the operator-approved policy has no fixed output, scratch,
/// stage/tree RSS or wall ceilings, and physical memory is enforced by the gate
/// runner's cgroup v2 / RLIMIT controls, not by product admission.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct CapProfile {
    /// Policy label recorded in stage telemetry.
    pub name: &'static str,
}

/// The single operator-approved resource policy.
pub const RESOURCE_POLICY: CapProfile = CapProfile {
    name: "operator-resource-policy-v1",
};

/// Stage-seam alias for the single policy marker (no numeric caps).
pub const CAP_PROFILE_DEFAULT: CapProfile = RESOURCE_POLICY;

/// Declared per-stage resident workspace projections (telemetry only).
pub fn declared_stage_credits() -> [(&'static str, u64); 5] {
    [
        ("S1", S1_RSS_CREDIT),
        ("S2", S2_RSS_CREDIT),
        ("S3", S3_RSS_CREDIT),
        ("S4", S4_RSS_CREDIT),
        ("S5", S5_RSS_CREDIT),
    ]
}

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
/// W126 streaming S4: streamed wavelet build and inverse decode verification on
/// the bounded worker dial (no LF permutation extent).
pub const WALL_VERIFY_US_PER_SYM_X1000: u64 = 289;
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

/// Exact `pfp_lift` scratch cap charge from the child census: one 16 B
/// discovery `Offset` per owned dictionary offset (`lift.offsets` wire,
/// `c.owned * sizeof(Offset)`) plus the output packed inverse column
/// (`64 + c.n * col_width(c.n)` bytes; `lift.cpp` checks `wire + inv_bytes`
/// against its `cap` argument). The width is `column_width(c.n)` (not
/// `c.n - 1`) to match `lift.cpp`'s `inv_w` and `XSCINV01`'s `col_width(m)`.
pub fn charge_s2_lift_scratch(n: u64, owned: u64) -> u64 {
    add(
        add(mul(owned, 16), 64),
        mul(n, u64::from(column_width(n))),
    )
}

// Fixed `pfp_lift` control/workspace geometry mirrored from
// `xsa/runtime/pfp/lift.cpp` (`View` storage + routing controls). lift.cpp
// static_asserts these struct sizes; `pfp_lift_base_bytes` below duplicates the
// C++ `base` expression and `pfp_lift_base_matches_cpp_diagnostic` checks it
// against the live C++ binary, so changing either side breaks a test.
pub const PFP_LIFT_WORD_BYTES: u64 = 24; // struct Word {U start, stride, begin}
pub const PFP_LIFT_ALIGNED_BYTES: u64 = 16; // struct Aligned {U start, next}
pub const PFP_LIFT_OFFSET_BYTES: u64 = 16; // struct Offset {U word, off}
pub const PFP_LIFT_CELL_BYTES: u64 = 24; // struct Cell {U count, mass, range}
pub const PFP_LIFT_RANGE_BYTES: u64 = 24; // struct Range {U start, count, mass}
pub const PFP_LIFT_BATCH_BYTES: u64 = 40; // struct Batch {vector<Offset>; U used, sent}
pub const PFP_LIFT_BASE_CONTROL_BYTES: u64 = 64 << 10;
pub const PFP_LIFT_BASE_PER_WORKER_BYTES: u64 = 16 << 10;
pub const PFP_LIFT_ROUTE_BUF_MAX_BYTES: u64 = 64 << 20;
/// Historical `LIFT_SORT_BYTES` sort/cache grant passed to `pfp_lift`.
pub const PFP_LIFT_SORT_GRANT_BYTES: u64 = 1 << 31;

/// Exact C++ `pfp_lift` `base` allocation (`lift.cpp`:
/// `fits(base, memory, "upper navigation + controls")`): upper navigation
/// `Word[k+1]` + `Aligned[m]`, routing controls (per-cell/per-range/batch
/// structs, worker cell tables, route buffer) as functions of the `memory`
/// grant passed to the binary. The formula is evaluated at the same `memory`
/// value the caller passes; `pfp_lift_memory_bytes` solves that fixed point.
pub fn pfp_lift_base_bytes(k: u64, m: u64, max_id: u64, workers: u64, memory: u64) -> u64 {
    let batch_items = (memory / (32 * 1024 * PFP_LIFT_OFFSET_BYTES)).clamp(64, 4096);
    let per_cell = add(
        add(
            add(PFP_LIFT_CELL_BYTES, PFP_LIFT_RANGE_BYTES),
            PFP_LIFT_BATCH_BYTES,
        ),
        mul(batch_items, PFP_LIFT_OFFSET_BYTES),
    );
    let bits = u64::BITS - max_id.leading_zeros(); // std::bit_width(max_id)
    let mut cellbits = bits.min(10);
    while cellbits > 0 && mul(1u64 << cellbits, per_cell) > memory / 32 {
        cellbits -= 1;
    }
    let ncells = 1u64 << cellbits;
    let route_buf = (memory / 16).min(PFP_LIFT_ROUTE_BUF_MAX_BYTES);
    let controls = add(
        add(
            add(
                add(
                    PFP_LIFT_BASE_CONTROL_BYTES,
                    mul(workers, PFP_LIFT_BASE_PER_WORKER_BYTES),
                ),
                mul(ncells, per_cell),
            ),
            mul(mul(workers, ncells), PFP_LIFT_CELL_BYTES),
        ),
        route_buf.max(mul(mul(workers, ncells), PFP_LIFT_OFFSET_BYTES)),
    );
    add(
        controls,
        add(
            mul(add(k, 1), PFP_LIFT_WORD_BYTES),
            mul(m, PFP_LIFT_ALIGNED_BYTES),
        ),
    )
}

/// The `memory` grant passed to `pfp_lift`: keep the historical 2 GiB
/// sort/cache grant verbatim whenever the C++ base still fits it (A10/100 GB
/// behavior and performance unchanged), otherwise solve `memory = base(memory)
/// + 2 GiB` so the census-derived View/control base passes `fits()` while
/// leaving the same bounded sort/cache room. Base is nondecreasing in memory
/// and bounded (batch <= 4096, cellbits <= 10, route_buf <= 64 MiB), so the
/// fixed point converges in a few iterations.
pub fn pfp_lift_memory_bytes(k: u64, m: u64, max_id: u64, workers: u64) -> u64 {
    let historical = PFP_LIFT_SORT_GRANT_BYTES;
    if pfp_lift_base_bytes(k, m, max_id, workers, historical) <= historical {
        return historical;
    }
    let mut memory = historical;
    for _ in 0..64 {
        let base = pfp_lift_base_bytes(k, m, max_id, workers, memory);
        let want = add(base, historical);
        if want <= memory {
            return memory;
        }
        memory = want;
    }
    memory
}

/// Geometry-derived `pfp_lift` resident workspace grant (`base + bounded
/// sort/cache room`).  `memory` is the exact `LIFT_SORT` argument passed to
/// `pfp_lift`; the declared 32 GiB S2 workspace is telemetry, not a refusal
/// cap.  The binary still performs its own `fits()` correctness checks, and the
/// gate runner's cgroup/RLIMIT controls enforce physical memory.
pub fn check_s2_lift_workspace(
    k: u64,
    m: u64,
    max_id: u64,
    workers: u64,
    _stage: &str,
) -> Result<(u64, u64)> {
    let memory = pfp_lift_memory_bytes(k, m, max_id, workers);
    let base = pfp_lift_base_bytes(k, m, max_id, workers, memory);
    Ok((base, memory))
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
    // W15-C S3-LAYERFLAT one-stage 17-bit Normal radix: the PFP L1 columns are
    // retired before the flat phase, so the S3 scratch peak is the larger of
    // the prelude (Q + L1 + samples + docs; no permutation bitmap) and the
    // flat phase: Q column (4N) + bounded p-ordered route extent (9 B/active
    // record for the 17-bit bucket + gid + 17-bit `prev_sym` fixed fields plus
    // the delta varint) + accumulated rank-ordered leaf spool (17/8 N packed
    // BWT symbols + 1/4 N samples/descriptor allowance = 19/8 N) + samples +
    // docs. The retired n/8 permutation bitmap and the one-stage route +1N are
    // offset by the spool -7/8 N and bitmap -1/8 N pairing, keeping the 1 TB
    // ledger ~3.802 TB. Hole-punching consumed route frames and active-shard
    // prefixes keeps the live scratch bounded by this charge.
    // This is a projection/telemetry term for the physical disk-free check,
    // not a fixed refusal cap. Bounded Q caches, cursors, partition/shard
    // workspaces and the residual leaf comparator are resident and charged in
    // S3's `s3_resident_bytes` projection.
    let prelude = add(add(add(q_col, l1_columns), samples), docs);
    let flat_route = add(64, mul(n, 9));
    let flat_spool = add(64, mul(n, 19) / 8);
    let flat_phase = add(add(add(add(q_col, flat_route), flat_spool), samples), docs);
    let s3 = prelude.max(flat_phase);
    // W126 streaming S4: the streamed wavelet member lives beside the
    // ping-pong BWT files (2 x 3 B/symbol) and samples; the decoded BWT is
    // verified by one sequential digest pass, so no LF permutation extent is
    // charged (no whole-N in-RAM arrays).
    let wavelet_phase = add(
        add(add(mul(2, s_tape), wavelet_member), samples),
        docs,
    );
    let s4 = wavelet_phase;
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

/// Byte virtual-END adapter stage ledger telemetry: same bounded S3/S4/S5
/// geometry as [`charge_stage_ledger`] (W15-C one-stage 17-bit route and
/// 17-bit continuous leaf spool, no permutation bitmap) with a 1 B/symbol
/// BWT and a raw-backed Q source (the raw file is the only text copy, so no
/// `Q.ids` column and no `S` tape are charged in scratch). Telemetry and
/// physical-fit input only; the token `charge_stage_ledger` projections and
/// exact assertions are unchanged.
pub fn charge_byte_adapter_stage_ledger(n: u64, d: u64, m: u64, k: u64) -> StageLedger {
    let q_col = 0u64;
    let s_tape = 0u64;
    let docs = add(32, mul(d, 16));
    let parse_col = add(64, mul(m, u64::from(column_width(k.saturating_sub(1)))));
    let typemeta = add(
        64,
        mul(k, u64::from(column_width(m)) + u64::from(column_width(n))),
    );
    let inverse = add(64, mul(m, u64::from(column_width(m))));
    let l1_columns = add(add(parse_col, typemeta), inverse);
    let higher_levels = add(l1_columns, l1_columns / 2);
    let lift_postings = mul(m, 16);
    let samples = mul(n.div_ceil(64), 8);
    let nbytes = n.div_ceil(8);
    let nblocks = n.div_ceil(512);
    let wavelet_member = add(96, mul(8, add(nbytes, mul(nblocks, 8))));
    let partial = projected_output_bytes(n);
    let s1 = add(add(s_tape, q_col), docs);
    let parse_scratch = charge_s2_parse_scratch(n, m, k, 256);
    let s2 = add(add(q_col, parse_scratch), add(higher_levels, lift_postings));
    let prelude = add(add(add(q_col, l1_columns), samples), docs);
    let flat_route = add(64, mul(n, 9));
    let flat_spool = add(64, mul(n, 19) / 8);
    let flat_phase = add(add(add(add(q_col, flat_route), flat_spool), samples), docs);
    let s3 = prelude.max(flat_phase);
    let wavelet_phase = add(add(add(mul(2, s_tape), wavelet_member), samples), docs);
    let s4 = wavelet_phase;
    let c_member = add(24, mul(256, 8));
    let s5 = add(
        add(wavelet_member, c_member),
        add(add(docs, add(docs, samples)), add(partial, 8192)),
    );
    let peak = *[s1, s2, s3, s4, s5].iter().max().unwrap_or(&0);
    StageLedger { s1, s2, s3, s4, s5, peak }
}

/// Worst-case projected tree RSS from the declared stage workspaces (stages run
/// sequentially; the largest declared stage workspace plus parent overhead).
/// Telemetry only: there is no fixed tree-RSS refusal cap.
pub fn projected_tree_rss_bytes() -> u64 {
    let max_credit = declared_stage_credits()
        .into_iter()
        .map(|(_, credit)| credit)
        .max()
        .unwrap_or(0);
    add(max_credit, PARENT_OVERHEAD_BYTES)
}

/// Projected cumulative build wall seconds from the accepted per-symbol model.
/// Telemetry only: the product has no fixed wall refusal.
pub fn projected_wall_s(n: u64, workers: u64) -> u64 {
    let w = workers.max(1);
    let tokenize = WALL_TOKENIZE_US_PER_SYM_X1000 / w + if WALL_TOKENIZE_US_PER_SYM_X1000 % w != 0 { 1 } else { 0 };
    let per_sym_x1000 = tokenize
        + WALL_PFP_US_PER_SYM_X1000
        + WALL_EXPANSION_US_PER_SYM_X1000
        + WALL_EXPANSION_PASS_US_PER_SYM_X1000
        + WALL_VERIFY_US_PER_SYM_X1000
        + WALL_WAVELET_US_PER_SYM_X1000
        + WALL_PACK_US_PER_SYM_X1000;
    // n * per_sym_x1000 (ns) / 1e9 seconds
    mul(n, per_sym_x1000).div_ceil(1_000_000_000)
}

/// Projected scratch/output bytes, declared workspace projections and wall
/// estimate for one build.  These are telemetry and physical-fit inputs; they
/// are never fixed refusal caps.
#[derive(Clone, Debug)]
pub struct ResourceProjection {
    pub policy: &'static str,
    pub n: u64,
    pub docs: u64,
    pub m: u64,
    pub k: u64,
    pub projected_output_bytes: u64,
    pub ledger: StageLedger,
    pub peak_stage: &'static str,
    pub stage_credits: [(&'static str, u64); 5],
    pub projected_tree_rss_bytes: u64,
    pub projected_wall_s: u64,
    pub free_bytes_required: u64,
    pub scratch_free_bytes_required: u64,
    pub output_free_bytes_required: u64,
    pub scratch_free_bytes: u64,
    pub output_free_bytes: u64,
    pub same_filesystem: bool,
    pub s0_fit: bool,
}

/// Compute the resource projection before any corpus-proportional allocation.
pub fn resource_projection(
    n: u64,
    docs: u64,
    m: u64,
    k: u64,
    sigma: u64,
    workers: u64,
) -> ResourceProjection {
    let out = projected_output_bytes(n);
    let ledger = charge_stage_ledger(n, docs, m, k, sigma);
    let stage_credits = declared_stage_credits();
    let tree = projected_tree_rss_bytes();
    let wall = projected_wall_s(n, workers);
    let peak_stage = ledger.peak_stage();
    ResourceProjection {
        policy: RESOURCE_POLICY.name,
        n,
        docs,
        m,
        k,
        projected_output_bytes: out,
        ledger,
        peak_stage,
        stage_credits,
        projected_tree_rss_bytes: tree,
        projected_wall_s: wall,
        free_bytes_required: 0,
        scratch_free_bytes_required: 0,
        output_free_bytes_required: 0,
        scratch_free_bytes: 0,
        output_free_bytes: 0,
        same_filesystem: false,
        s0_fit: false,
    }
}

/// Required free bytes: `ceil((scratch_peak + output) * 1.10)` (10% safety
/// margin over the projected scratch peak plus output bytes).
pub fn required_free_bytes(scratch_peak: u64, output: u64) -> u64 {
    let base = add(scratch_peak, output);
    base + base / 10 + if base % 10 != 0 { 1 } else { 0 }
}

/// Free-space requirements for the target filesystem layout.  When scratch and
/// output share a filesystem the required free is the combined 110% formula;
/// otherwise each filesystem must clear its own 110% requirement.
pub fn free_space_requirements(
    scratch_peak: u64,
    output: u64,
    same_filesystem: bool,
) -> (u64, u64, u64) {
    if same_filesystem {
        let required = required_free_bytes(scratch_peak, output);
        (required, required, required)
    } else {
        let scratch_required = required_free_bytes(scratch_peak, 0);
        let output_required = required_free_bytes(0, output);
        (
            scratch_required,
            output_required,
            add(scratch_required, output_required),
        )
    }
}

/// Physical disk-free fit with the documented 10% safety margin.  Refuses by
/// `TOKEN_INDEX_FREE_SPACE_REFUSED` only when the target filesystem(s) cannot
/// hold the projected scratch peak plus output bytes; there is no fixed byte
/// cap or profile floor.
pub fn check_free_space_fit(
    proj: &mut ResourceProjection,
    scratch_free_bytes: u64,
    output_free_bytes: u64,
    same_filesystem: bool,
) -> Result<()> {
    let (scratch_required, output_required, required) = free_space_requirements(
        proj.ledger.peak,
        proj.projected_output_bytes,
        same_filesystem,
    );
    proj.free_bytes_required = required;
    proj.scratch_free_bytes_required = scratch_required;
    proj.output_free_bytes_required = output_required;
    proj.scratch_free_bytes = scratch_free_bytes;
    proj.output_free_bytes = output_free_bytes;
    proj.same_filesystem = same_filesystem;
    if same_filesystem {
        ensure!(
            scratch_free_bytes >= required,
            "TOKEN_INDEX_FREE_SPACE_REFUSED: free {scratch_free_bytes} B on shared scratch/output filesystem < required {required} B = ceil((scratch_peak {} + output {}) * 1.10)",
            proj.ledger.peak,
            proj.projected_output_bytes
        );
    } else {
        ensure!(
            scratch_free_bytes >= scratch_required,
            "TOKEN_INDEX_FREE_SPACE_REFUSED: scratch free {scratch_free_bytes} B < required {scratch_required} B = ceil(scratch_peak {} * 1.10)",
            proj.ledger.peak
        );
        ensure!(
            output_free_bytes >= output_required,
            "TOKEN_INDEX_FREE_SPACE_REFUSED: output free {output_free_bytes} B < required {output_required} B = ceil(output {} * 1.10)",
            proj.projected_output_bytes
        );
    }
    proj.s0_fit = true;
    Ok(())
}

/// Free bytes and device id for the filesystem holding `path` (or its nearest
/// existing ancestor, since output/scratch directories may not exist yet).
fn fs_free_and_dev(path: &Path) -> Result<(u64, u64)> {
    let mut probe = path.to_path_buf();
    while !probe.exists() {
        match probe.parent() {
            Some(parent) if parent != probe => probe = parent.to_path_buf(),
            _ => break,
        }
    }
    let fs = crate::scratchgov::fs_space(&probe)
        .map_err(|e| anyhow!("TOKEN_INDEX_FREE_SPACE_REFUSED: {e}"))?;
    let dev = std::fs::metadata(&probe)?.dev();
    Ok((fs.free, dev))
}

/// S0 physical-fit check: validate geometry, project scratch/output/workspace
/// bytes, and require the actual free space on the target scratch/output
/// filesystem(s) to clear the documented 110% margin before allocation.
pub fn check_resource_fit(
    n: u64,
    docs: u64,
    m: u64,
    k: u64,
    sigma: u64,
    workers: u64,
    scratch_dir: &Path,
    out_path: &Path,
) -> Result<ResourceProjection> {
    ensure!(
        n > 1 && docs > 0,
        "TOKEN_INDEX_GLOBAL_TABLE_INVALID: invalid tape geometry"
    );
    let mut proj = resource_projection(n, docs, m, k, sigma, workers);
    let (scratch_free, scratch_dev) = fs_free_and_dev(scratch_dir)?;
    let (output_free, output_dev) = fs_free_and_dev(out_path)?;
    check_free_space_fit(&mut proj, scratch_free, output_free, scratch_dev == output_dev)?;
    Ok(proj)
}

// ------------------------------------------------------ S1 parallel lane credit

/// S1 parallel tokenizer lane credit: each lane owns a cloned pinned
/// `tokenizers` 0.22.2 `Tokenizer` (measured +13 MiB RSS per clone on the
/// bound vocabulary; declared 32 MiB with allocator headroom) plus the
/// transient memory of tokenizing its current document.  Peak transient
/// measured 47.3 B per document byte tokenizing the largest 100 MB document;
/// declared 64 B/byte covers the doc buffer, pretokenizer alignments, byte
/// maps, BPE tokens and the derived token-ID/spans vectors.
pub const S1_LANE_TOKENIZER_CREDIT_BYTES: u64 = 32 * 1024 * 1024;
pub const S1_LANE_DOC_CREDIT_PER_BYTE: u64 = 64;
/// Reorder-window credit: token IDs buffered for out-of-order completion are
/// charged at 2 B per document byte (twice the accepted A10 token density of
/// 0.245 tokens/byte at 4 B per ID); the emitter enforces this as a live
/// fail-closed bound on `buffered_bytes`, so a denser corpus refuses rather
/// than exceeding the declared credit.  Each admitted document row charges
/// 128 B for its candidate-heap entry, result-map entry and vector headers.
pub const S1_WINDOW_ID_CREDIT_PER_BYTE: u64 = 2;
pub const S1_WINDOW_ROW_CREDIT_BYTES: u64 = 128;
/// Admitted-document cap for the lookahead window (bounded candidate map).
pub const S1_WINDOW_MAX_DOCS: u64 = 1_048_576;
pub const S1_WINDOW_MIN_BYTES: u64 = 32 * 1024 * 1024;
/// Bounded S1 tokenizer lane dial: beyond this many lanes the per-lane
/// tokenizer clones/window buffers add allocator and kernel CPU without
/// increasing ordered emit throughput (the same declared worker-dial geometry
/// shape as `S4_MAX_WORKERS`).
pub const S1_MAX_LANES: u64 = 32;

/// Charged S1 parallel tokenization front-end plan (bounded lanes, bounded
/// lookahead window, bounded result buffer, bounded in-flight document bytes).
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct S1ParallelPlan {
    pub lanes: u64,
    pub requested_lanes: u64,
    pub max_doc_bytes: u64,
    pub window_bytes: u64,
    pub window_docs: u64,
    /// Corpus bytes of documents that may be tokenizing simultaneously; a
    /// document only dispatches when its bytes fit the remaining budget.
    pub in_flight_doc_budget_bytes: u64,
    pub window_id_credit_bytes: u64,
    pub declared_credit_bytes: u64,
}

fn s1_window_bytes(max_doc_bytes: u64, total_bytes: u64, lanes: u64) -> u64 {
    // A lookahead of 4 largest documents per lane keeps the largest in-window
    // document covered by the rest of the window, so it cannot stall the
    // ordered emitter or the lanes while it runs.
    let wanted = mul(mul(4, max_doc_bytes), lanes.max(1)).max(S1_WINDOW_MIN_BYTES);
    wanted.min(total_bytes.max(1))
}

fn s1_window_docs(window_bytes: u64, lanes: u64) -> u64 {
    let by_bytes = window_bytes / 4096;
    by_bytes.max(mul(4, lanes.max(1))).min(S1_WINDOW_MAX_DOCS)
}

fn s1_fixed_credit(lanes: u64, window_bytes: u64, window_docs: u64) -> u64 {
    let window_ids = mul(S1_WINDOW_ID_CREDIT_PER_BYTE, window_bytes);
    let rows = mul(S1_WINDOW_ROW_CREDIT_BYTES, window_docs);
    add(add(mul(lanes, S1_LANE_TOKENIZER_CREDIT_BYTES), window_ids), rows)
}

/// Charge the S1 parallel front-end against `S1_RSS_CREDIT` *before* any lane
/// tokenizer clone, window buffer or document buffer is allocated.  Lanes are
/// reduced (never the credit) until the fixed lane/window charge plus one
/// largest-document transient fits; when even one lane cannot fit, refuse by
/// name.  `max_doc_bytes` is the exact largest document content interval in
/// the docs map, so the admissible document bound is derived from the credit,
/// not relaxed; the remaining credit becomes the in-flight document byte
/// budget that bounds how many lanes may tokenize large documents at once.
pub fn plan_s1_parallel(
    max_doc_bytes: u64,
    total_bytes: u64,
    requested_lanes: u64,
) -> Result<S1ParallelPlan> {
    let requested = requested_lanes.max(1);
    let mut lanes = requested.min(S1_MAX_LANES);
    loop {
        let window_bytes = s1_window_bytes(max_doc_bytes, total_bytes, lanes);
        let window_docs = s1_window_docs(window_bytes, lanes);
        let fixed = s1_fixed_credit(lanes, window_bytes, window_docs);
        let largest_transient = mul(S1_LANE_DOC_CREDIT_PER_BYTE, max_doc_bytes);
        let needed = add(fixed, largest_transient);
        if needed <= S1_RSS_CREDIT {
            return Ok(S1ParallelPlan {
                lanes,
                requested_lanes: requested,
                max_doc_bytes,
                window_bytes,
                window_docs,
                in_flight_doc_budget_bytes: (S1_RSS_CREDIT - fixed) / S1_LANE_DOC_CREDIT_PER_BYTE,
                window_id_credit_bytes: mul(S1_WINDOW_ID_CREDIT_PER_BYTE, window_bytes),
                declared_credit_bytes: needed,
            });
        }
        ensure!(
            lanes > 1,
            "TOKEN_INDEX_RSS_CREDIT_REFUSED: S1 parallel lane credit {needed} B > S1 RSS credit {S1_RSS_CREDIT} B at 1 lane (max_doc_bytes={max_doc_bytes} window_bytes={window_bytes} window_docs={window_docs}); document exceeds the declared S1 document bound"
        );
        lanes -= 1;
    }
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

    /// Pre-size a fresh writer for exact-offset symbol writes (parallel
    /// rank-block emit): writes the final header and extends the extent so
    /// workers can write packed symbol bytes at `PACKED_HEADER_BYTES +
    /// rank * width` without a shared cursor.
    pub fn preallocate(&mut self, n: u64) -> Result<()> {
        ensure!(
            self.count == 0 && self.buf.is_empty(),
            "TOKEN_INDEX_GLOBAL_TABLE_INVALID: packed tape writer is not empty"
        );
        let bytes = n
            .checked_mul(u64::from(self.width))
            .and_then(|b| PACKED_HEADER_BYTES.checked_add(b))
            .ok_or_else(|| {
                anyhow!("TOKEN_INDEX_GLOBAL_TABLE_INVALID: packed tape extent overflow")
            })?;
        self.file.set_len(bytes)?;
        self.write_header(n)?;
        self.count = n;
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
        let w = self.width as usize;
        let chunk_syms = ((1usize << 20) / w).max(1);
        for chunk in syms.chunks(chunk_syms) {
            self.buf.reserve(chunk.len() * w);
            for &s in chunk {
                let v = u64::from(s);
                for j in 0..w {
                    self.buf.push(((v >> (8 * j)) & 0xff) as u8);
                }
            }
            self.count += chunk.len() as u64;
            if self.buf.len() >= (1 << 20) {
                self.flush()?;
            }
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
    fs_free_and_dev(path).map(|(free, _dev)| free)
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
    fn declared_projections_and_thresholds_are_exact() {
        assert_eq!(FREE_SPACE_SAFETY_MARGIN_PCT, 10);
        assert_eq!(TAIL_RESIDENT_CREDIT_BYTES, 4 * 1024 * 1024 * 1024);
        assert_eq!(TAIL_SCRATCH_CEILING_BYTES, 24_000_000_000);
        assert_eq!(POSITION_LEAF_MAX, 2_097_152);
        assert_eq!(packed_symbol_width(17), 3);
        assert_eq!(packed_symbol_width(8), 1);
        assert_eq!(packed_symbol_width(64), 8);
        assert_eq!(column_width(100_279), 4);
        assert_eq!(column_width(u64::from(u32::MAX)), 4);
        assert_eq!(column_width(u64::from(u32::MAX) + 1), 5);
        assert_eq!(column_width(7_925_043_000), 5);
        assert_eq!(column_width(7_205_311_299), 5);
        assert_eq!(
            declared_stage_credits(),
            [
                ("S1", S1_RSS_CREDIT),
                ("S2", S2_RSS_CREDIT),
                ("S3", S3_RSS_CREDIT),
                ("S4", S4_RSS_CREDIT),
                ("S5", S5_RSS_CREDIT),
            ]
        );
        assert_eq!(RESOURCE_POLICY.name, "operator-resource-policy-v1");
        assert_eq!(CAP_PROFILE_DEFAULT, RESOURCE_POLICY);
        assert_eq!(projected_tree_rss_bytes(), S2_RSS_CREDIT + PARENT_OVERHEAD_BYTES);
    }

    #[test]
    fn byte_adapter_ledger_is_fixed_raw_source_and_has_no_qids_copy() {
        assert_eq!(
            BYTE_Q_SOURCE_RESIDENT_BYTES,
            BYTE_Q_MAP_BYTES + 4096 * 16 + 256
        );
        assert_eq!(BYTE_Q_SOURCE_RESIDENT_BYTES, 66_304);
        let n = GB100_N;
        let d = GB100_D;
        let m = GB100_M;
        let k = 256u64;
        let led = charge_byte_adapter_stage_ledger(n, d, m, k);
        let docs = 32 + 16 * d;
        let samples = n.div_ceil(64) * 8;
        let flat_route = 64 + n * 9;
        let flat_spool = 64 + (n * 19) / 8;
        let flat_phase = flat_route + flat_spool + samples + docs;
        let l1_columns = (64 + m) + (64 + k * (4 + 5)) + (64 + m * 4);
        let prelude = l1_columns + samples + docs;
        assert_eq!(led.s3, prelude.max(flat_phase));
        assert_eq!(led.s3, flat_phase);
        // The token ledger keeps its exact Q.ids copy term and W15-C pin.
        assert_eq!(
            charge_stage_ledger(GB100_N, GB100_D, GB100_M, GB100_K, 100_280).s3,
            380_935_624_022
        );
        assert!(charge_stage_ledger(GB100_N, GB100_D, GB100_M, GB100_K, 100_280).s3 > led.s3);
    }

    #[test]
    fn one_tb_geometry_projects_and_fits_only_when_free_space_allows() {
        let n = 245_114_326_870u64;
        let d = 161_197_670u64;
        let m = 7_925_043_000u64;
        let k = 7_205_311_300u64;
        let out = projected_output_bytes(n);
        let ledger = charge_stage_ledger(n, d, m, k, 100_280);
        assert_eq!(out, 621_830_535_837);
        assert_eq!(ledger.peak, 3_801_851_229_434);
        assert_eq!(ledger.peak_stage(), "S3");
        assert_eq!(required_free_bytes(ledger.peak, out), 4_866_049_941_799);
        let p = resource_projection(n, d, m, k, 100_280, 16);
        assert_eq!(p.policy, RESOURCE_POLICY.name);
        assert_eq!(p.projected_output_bytes, out);
        assert_eq!(p.ledger.peak, ledger.peak);
        assert_eq!(p.peak_stage, "S3");
        assert_eq!(p.projected_tree_rss_bytes, S2_RSS_CREDIT + PARENT_OVERHEAD_BYTES);
        assert_eq!(p.projected_wall_s, 347_573);
        // Physical fit at the reference geometry admits with enough free space.
        let mut ok = p.clone();
        check_free_space_fit(&mut ok, 6_000_000_000_000, 6_000_000_000_000, true).unwrap();
        assert!(ok.s0_fit);
        assert_eq!(ok.free_bytes_required, 4_866_049_941_799);
        // One byte below the physical margin refuses by name, with no profile
        // floor or fixed byte cap.
        let mut low = p.clone();
        let e = check_free_space_fit(&mut low, 4_866_049_941_798, 4_866_049_941_798, true)
            .unwrap_err()
            .to_string();
        assert!(e.contains("TOKEN_INDEX_FREE_SPACE_REFUSED"), "{e}");
        assert!(!e.contains("cap_profile"), "{e}");
        // Separate scratch/output filesystems split the same 110% total.
        assert_eq!(free_space_requirements(ledger.peak, out, false).2, 4_866_049_941_799);
        let (scratch_req, output_req, _) = free_space_requirements(ledger.peak, out, false);
        let mut sep = p.clone();
        check_free_space_fit(&mut sep, scratch_req, output_req, false).unwrap();
        let mut sep_low = p.clone();
        let e = check_free_space_fit(&mut sep_low, scratch_req - 1, output_req, false)
            .unwrap_err()
            .to_string();
        assert!(e.contains("TOKEN_INDEX_FREE_SPACE_REFUSED"), "{e}");
        // Above the retired 700 GB output and 432,000 s wall profile ceilings,
        // physical free space is the only admission limit.
        let mut huge = resource_projection(280_000_000_000, 180_000_000, 9_000_000_000, 9_000_000_000, 100_280, 1);
        assert!(huge.projected_output_bytes > 700_000_000_000);
        assert!(huge.projected_wall_s > 432_000);
        check_free_space_fit(&mut huge, 10_000_000_000_000, 10_000_000_000_000, true).unwrap();
        assert!(huge.s0_fit);
        // Adversarial m/k above the retired 2.8 TB scratch profile ceiling:
        // still admitted while physical free space clears the margin.
        let mut mks = resource_projection(n, d, 80_000_000_000, 80_000_000_000, 100_280, 16);
        assert!(mks.ledger.peak > 2_800_000_000_000);
        check_free_space_fit(&mut mks, 20_000_000_000_000, 20_000_000_000_000, true).unwrap();
        assert!(mks.s0_fit);
        let e = check_free_space_fit(&mut mks, 1_000_000_000, 1_000_000_000, true)
            .unwrap_err()
            .to_string();
        assert!(e.contains("TOKEN_INDEX_FREE_SPACE_REFUSED"), "{e}");
    }

    #[test]
    fn hundred_gb_projection_is_exact_and_fits_physical_margin() {
        let p = resource_projection(GB100_N, GB100_D, GB100_M, GB100_K, 100_280, 8);
        let ledger = p.ledger.clone();
        let out = p.projected_output_bytes;
        assert!(out > 62_000_000_000 && out < 63_000_000_000, "out={out}");
        // W126 streaming S4: the wavelet ping-pong phase (2 x 3N + streamed
        // wavelet member + samples + docs) is ~209.4 GB at the projected
        // 100 GB tape and there is no LF extent.
        let s4 = ledger.s4;
        assert!(s4 < 215_000_000_000, "s4={s4}");
        assert!(s4 >= 205_000_000_000, "s4={s4}");
        // S3-LAYERFLAT flat phase (Q + 9N one-stage route + 19/8N packed
        // spool + samples + docs; no permutation bitmap) is ~380.9 GB and the
        // stage peak.
        let s3 = ledger.s3;
        assert_eq!(s3, 380_935_624_022);
        assert!(s3 < 382_000_000_000, "s3={s3}");
        assert!(s3 >= 380_000_000_000, "s3={s3}");
        assert_eq!(ledger.peak_stage(), "S3");
        let mut fit = p.clone();
        check_free_space_fit(&mut fit, 4_800_000_000_000, 4_800_000_000_000, true).unwrap();
        assert!(fit.s0_fit);
        assert!(fit.projected_wall_s > 0);
    }

    #[test]
    fn s4_ledger_has_no_lf_extent_and_equals_the_wavelet_phase() {
        let led = charge_stage_ledger(GB100_N, GB100_D, GB100_M, GB100_K, 100_280);
        let s_tape = 32 + 3 * GB100_N;
        let nbytes = GB100_N.div_ceil(8);
        let nblocks = GB100_N.div_ceil(512);
        let wavelet_member = 168 + 17 * (nbytes + nblocks * 8);
        let samples = GB100_N.div_ceil(64) * 8;
        let docs = 32 + 16 * GB100_D;
        let wavelet_phase = 2 * s_tape + wavelet_member + samples + docs;
        // The retired 5 B/row LF extent (32 + 5N) is no longer charged; the
        // S4 peak is exactly the wavelet ping-pong phase.
        assert_eq!(led.s4, wavelet_phase);
        assert_eq!(led.s4, 209_400_407_197);
    }

    #[test]
    fn one_tb_counts_widen_pfp_columns_to_five_bytes_and_charge_exact_s3() {
        // Synthetic 1 TB linear projection counts (m, k, n all past u32).
        let n = 245_114_326_870u64;
        let d = 161_197_670u64;
        let m = 7_925_043_000u64;
        let k = 7_205_311_300u64;
        assert!(m > u64::from(u32::MAX) - 1 && k > u64::from(u32::MAX) - 1);
        let ledger = charge_stage_ledger(n, d, m, k, 100_280);
        let q_col = 64 + n * 4;
        let parse_col = 64 + m * 5;
        let typemeta = 64 + k * (5 + 5);
        let inverse = 64 + m * 5;
        let l1_columns = parse_col + typemeta + inverse;
        let samples = n.div_ceil(64) * 8;
        let docs = 32 + d * 16;
        let prelude = q_col + l1_columns + samples + docs;
        let flat_phase = q_col + (64 + n * 9) + (64 + (n * 19) / 8) + samples + docs;
        let s3 = prelude.max(flat_phase);
        assert_eq!(ledger.s3, s3);
        assert_eq!(ledger.peak, 3_801_851_229_434);
        assert_eq!(ledger.peak_stage(), "S3");
    }

    #[test]
    fn one_tb_s2_parse_scratch_ledger_is_exact_without_fixed_caps() {
        // Synthetic 1 TB L1 projection (m, k and n all past u32::MAX-1).
        let n = 245_114_326_870u64;
        let d = 161_197_670u64;
        let m = 7_925_043_000u64;
        let k = 7_205_311_300u64;
        let parse_scratch = charge_s2_parse_scratch(n, m, k, 100_280);
        let occ_ends = 8 * (m + 1);
        let naming = 40 * m;
        let parse_transient = 64 + 8 * m;
        let typemeta = 64 + k * (5 + 5);
        assert_eq!(
            parse_scratch,
            occ_ends + naming + parse_transient + typemeta + TAIL_SCRATCH_CEILING_BYTES
        );
        assert_eq!(parse_scratch, 539_855_521_136);
        let ledger = charge_stage_ledger(n, d, m, k, 100_280);
        let q_col = 64 + n * 4;
        let l1_columns = (64 + m * 5) + (64 + k * (5 + 5)) + (64 + m * 5);
        let s2 = q_col + parse_scratch + (l1_columns + l1_columns / 2) + m * 16;
        assert_eq!(ledger.s2, s2);
        assert_eq!(ledger.s2, 1_874_068_831_468);
        // The parse scratch and S2 ledger are projections above the retired
        // 256 GB cap; with enough physical free space they are admitted.
        let mut proj = resource_projection(n, d, m, k, 100_280, 16);
        assert_eq!(proj.ledger.s2, 1_874_068_831_468);
        check_free_space_fit(&mut proj, 20_000_000_000_000, 20_000_000_000_000, true).unwrap();
        assert!(proj.s0_fit);
        let mut low = resource_projection(n, d, m, k, 100_280, 16);
        let e = check_free_space_fit(&mut low, 10_000_000_000, 10_000_000_000, true)
            .unwrap_err()
            .to_string();
        assert!(e.contains("TOKEN_INDEX_FREE_SPACE_REFUSED"), "{e}");
        assert!(!e.contains("SCRATCH_BUDGET") && !e.contains("OUTPUT_CAP"), "{e}");
    }

    #[test]
    fn one_tb_s2_lift_charge_and_workspace_geometry_are_exact() {
        // Child L2 census at 1 TB: c.n is the L1 occurrence count (lower tape
        // length), m/k already exceed u32::MAX-1, max_id is the largest L1 ID.
        let n = 7_925_043_000u64;
        let m = 255_616_340u64;
        let k = 248_059_540u64;
        let max_id = 7_205_311_299u64;
        let workers = 16u64;
        assert_eq!(column_width(n), 5);
        // lift.cpp charges wire (16 B * owned) + inv_bytes (64 + n*col_width(n)).
        let owned = 7_700_000_000u64;
        assert_eq!(charge_s2_lift_scratch(n, owned), 162_825_215_064);
        assert_eq!(charge_s2_lift_scratch(256, 200), 200 * 16 + 64 + 256 * 2);
        assert_eq!(charge_s2_lift_scratch(255, 200), 200 * 16 + 64 + 255);
        // A10/100 GB keep the exact historical 2 GiB sort/cache grant whenever
        // the C++ base fits it (no behavior or performance drift).
        assert_eq!(PFP_LIFT_SORT_GRANT_BYTES, 1 << 31);
        assert_eq!(pfp_lift_base_bytes(25_077, 25_106, 764_416, 16, 1 << 31), 102_236_208);
        assert_eq!(pfp_lift_memory_bytes(25_077, 25_106, 764_416, 16), 1 << 31);
        assert_eq!(pfp_lift_memory_bytes(24_900_000, 25_700_000, 758_789_865, 16), 1 << 31);
        // 1 TB L2 lift: the View/control base is ~10.18 GB, so the historical
        // 2 GiB grant would fail fits(); the geometry-derived grant is the
        // exact fixed point base + the same 2 GiB sort/cache room.
        assert_eq!(pfp_lift_base_bytes(k, m, max_id, workers, 1 << 31), 10_144_523_064);
        assert_eq!(pfp_lift_memory_bytes(k, m, max_id, workers), 12_325_802_808);
        let (base, memory) = check_s2_lift_workspace(k, m, max_id, workers, "P2->P1").unwrap();
        assert_eq!((base, memory), (10_178_319_160, 12_325_802_808));
        assert!(base <= memory && memory - base >= PFP_LIFT_SORT_GRANT_BYTES);
        // The 12.33 GB workspace is covered by the declared 32 GiB S2
        // projection; that projection is telemetry, not a refusal cap.
        assert!(memory <= S2_RSS_CREDIT);
        // A geometry whose base exceeds the declared 32 GiB projection is still
        // admitted as a geometry-derived workspace grant (no fixed S2 cap).
        let (base2, memory2) =
            check_s2_lift_workspace(20_000_000_000, 20_000_000_000, 9_000_000_000, 16, "P1->P0")
                .unwrap();
        assert!(base2 <= memory2);
        assert!(memory2 > S2_RSS_CREDIT);
    }

    #[test]
    fn a10_projection_fits_physical_margin() {
        let mut d = resource_projection(A10_N, A10_D, A10_M, A10_K, 100_280, 16);
        check_free_space_fit(&mut d, 1_000_000_000_000, 1_000_000_000_000, true).unwrap();
        assert!(d.s0_fit);
        assert!(d.projected_output_bytes > 0);
        assert!(d.free_bytes_required >= d.ledger.peak);
    }

    #[test]
    fn small_tape_passes_and_gate_charges_before_allocation() {
        let mut d = resource_projection(835_804, 2_209, 27_000, 25_000, 100_280, 8);
        check_free_space_fit(&mut d, 100_000_000_000, 100_000_000_000, true).unwrap();
        assert!(d.s0_fit);
        assert!(d.projected_output_bytes > 0);
        assert!(d.free_bytes_required >= d.ledger.peak);
    }

    #[test]
    fn no_fixed_output_or_wall_refusal() {
        // Above the retired 80 GB output ceiling: admitted when physical free
        // space clears the margin.
        let over_n = 32_000_000_000u64;
        let mut p = resource_projection(over_n, 16_000_000, 1_000_000_000, 1_000_000_000, 100_280, 8);
        assert!(p.projected_output_bytes > 80_000_000_000);
        check_free_space_fit(&mut p, 10_000_000_000_000, 10_000_000_000_000, true).unwrap();
        assert!(p.s0_fit);
        // Above the retired 24 h wall ceiling: wall stays telemetry only.
        let mut wall = resource_projection(70_000_000_000, 40_000_000, 2_262_000_000, 2_162_000_000, 100_280, 8);
        assert!(wall.projected_wall_s > 86_400);
        check_free_space_fit(&mut wall, 100_000_000_000_000, 100_000_000_000_000, true).unwrap();
        assert!(wall.s0_fit);
    }

    #[test]
    fn no_fixed_scratch_cap_refusal() {
        // Huge N with m=k=N drives the S2/S3 ledger above the retired 256 GB
        // cap; only physical free space can refuse.
        let n = 60_000_000_000u64;
        let mut p = resource_projection(n, 40_000_000, n / 2, n / 2, 100_280, 8);
        assert!(p.ledger.peak > 256_000_000_000);
        check_free_space_fit(&mut p, 100_000_000_000_000, 100_000_000_000_000, true).unwrap();
        assert!(p.s0_fit);
        let mut p2 = resource_projection(
            24_559_852_098,
            16_119_767,
            30_000_000_000,
            30_000_000_000,
            100_280,
            8,
        );
        check_free_space_fit(&mut p2, 100_000_000_000_000, 100_000_000_000_000, true).unwrap();
        assert!(p2.s0_fit);
        let e = check_free_space_fit(&mut p2, 1_000_000_000, 1_000_000_000, true)
            .unwrap_err()
            .to_string();
        assert!(e.contains("TOKEN_INDEX_FREE_SPACE_REFUSED"), "{e}");
    }

    #[test]
    fn free_space_refuses_by_name_and_wall_is_telemetry() {
        let mut p = resource_projection(A10_N, A10_D, A10_M, A10_K, 100_280, 16);
        let e = check_free_space_fit(&mut p, 1_000_000_000, 1_000_000_000, true)
            .unwrap_err()
            .to_string();
        assert!(e.contains("TOKEN_INDEX_FREE_SPACE_REFUSED"), "{e}");
        let wall = projected_wall_s(A10_N, 1);
        assert!(wall > 0, "wall={wall}");
        assert!(projected_wall_s(70_000_000_000, 8) > 86_400);
        assert!(projected_wall_s(GB100_N, 8) > 0);
    }

    #[test]
    fn declared_workspace_projections_are_telemetry_only() {
        let tree = projected_tree_rss_bytes();
        assert_eq!(tree, S2_RSS_CREDIT + PARENT_OVERHEAD_BYTES);
        assert_eq!(declared_stage_credits().len(), 5);
        assert_eq!(RESOURCE_POLICY.name, "operator-resource-policy-v1");
    }

    #[test]
    fn check_resource_fit_reads_actual_statvfs_and_refuses_only_on_free_space() {
        let dir = tempfile::tempdir().unwrap();
        let out = dir.path().join("out.xstk2");
        let scratch = dir.path().join("scratch");
        let fit = check_resource_fit(835_804, 2_209, 27_000, 25_000, 100_280, 8, &scratch, &out)
            .unwrap();
        assert!(fit.s0_fit);
        assert!(fit.scratch_free_bytes > 0 && fit.output_free_bytes > 0);
        assert!(fit.same_filesystem);
        assert_eq!(
            fit.free_bytes_required,
            required_free_bytes(fit.ledger.peak, fit.projected_output_bytes)
        );
        // A physically impossible projection refuses with the free-space name.
        let e = check_resource_fit(
            1_000_000_000_000,
            1_000_000_000,
            40_000_000_000,
            40_000_000_000,
            100_280,
            8,
            &scratch,
            &out,
        )
        .unwrap_err()
        .to_string();
        assert!(e.contains("TOKEN_INDEX_FREE_SPACE_REFUSED"), "{e}");
        // Invalid geometry remains a fail-closed correctness refusal.
        let e = check_resource_fit(1, 1, 1, 1, 100_280, 8, &scratch, &out)
            .unwrap_err()
            .to_string();
        assert!(e.contains("TOKEN_INDEX_GLOBAL_TABLE_INVALID"), "{e}");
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
    fn s1_parallel_plan_charges_lanes_and_window_within_credit() {
        // A10-shaped corpus: largest document 8,394,481 B, 16 requested lanes.
        let a10 = plan_s1_parallel(8_394_481, 9_998_393_416, 16).unwrap();
        assert_eq!(a10.lanes, 16);
        assert_eq!(a10.requested_lanes, 16);
        assert_eq!(a10.max_doc_bytes, 8_394_481);
        assert_eq!(a10.window_bytes, 4 * 8_394_481 * 16);
        assert_eq!(a10.window_docs, (a10.window_bytes / 4096).min(S1_WINDOW_MAX_DOCS));
        assert!(a10.declared_credit_bytes <= S1_RSS_CREDIT);
        let fixed = s1_fixed_credit(a10.lanes, a10.window_bytes, a10.window_docs);
        assert_eq!(
            fixed,
            16 * S1_LANE_TOKENIZER_CREDIT_BYTES
                + S1_WINDOW_ID_CREDIT_PER_BYTE * a10.window_bytes
                + S1_WINDOW_ROW_CREDIT_BYTES * a10.window_docs
        );
        assert_eq!(a10.declared_credit_bytes, fixed + 64 * 8_394_481);
        assert_eq!(
            a10.in_flight_doc_budget_bytes,
            (S1_RSS_CREDIT - fixed) / 64
        );
        assert_eq!(
            a10.window_id_credit_bytes,
            S1_WINDOW_ID_CREDIT_PER_BYTE * a10.window_bytes
        );
        // The in-flight budget always covers the largest document.
        assert!(a10.in_flight_doc_budget_bytes >= a10.max_doc_bytes);
        // 100 GB-shaped corpus with its measured 47,678,952 B largest document
        // still fits the requested 16 lanes inside the S1 credit.
        let g100 = plan_s1_parallel(47_678_952, 99_983_934_160, 16).unwrap();
        assert_eq!(g100.lanes, 16);
        assert!(g100.declared_credit_bytes <= S1_RSS_CREDIT);
        assert!(g100.in_flight_doc_budget_bytes >= g100.max_doc_bytes);
        // A3-shaped corpus: the window never exceeds the whole corpus bytes.
        let a3 = plan_s1_parallel(20_089, 3_954_243, 8).unwrap();
        assert_eq!(a3.lanes, 8);
        assert_eq!(a3.window_bytes, 3_954_243);
        assert_eq!(a3.window_docs, (3_954_243 / 4096).max(4 * 8).min(S1_WINDOW_MAX_DOCS));
        assert!(a3.declared_credit_bytes <= S1_RSS_CREDIT);
        // Zero requested lanes still plans one lane.
        assert_eq!(plan_s1_parallel(1024, 1024 * 8, 0).unwrap().lanes, 1);
        // A large document shrinks the lane count rather than the credit.
        let big = plan_s1_parallel(120_000_000, 10_000_000_000, 16).unwrap();
        assert!(big.lanes >= 1 && big.lanes < 16, "lanes={}", big.lanes);
        assert!(big.declared_credit_bytes <= S1_RSS_CREDIT);
        assert!(big.in_flight_doc_budget_bytes >= big.max_doc_bytes);
        // A document past the declared S1 document bound refuses by name.
        let e = plan_s1_parallel(400_000_000, 10_000_000_000, 8)
            .unwrap_err()
            .to_string();
        assert!(e.contains("TOKEN_INDEX_RSS_CREDIT_REFUSED"), "{e}");
        assert!(e.contains("S1 parallel lane credit"), "{e}");
    }

    #[test]
    fn packed_tape_push_all_is_byte_identical_to_push() {
        let dir = tempfile::tempdir().unwrap();
        let a = dir.path().join("a.pak");
        let b = dir.path().join("b.pak");
        let syms: Vec<u32> = (0..400_003u32).map(|i| (i * 37) % 100_280).collect();
        let mut wa = PackedTape::create(&a, 100_280, 3, 0).unwrap();
        for &s in &syms {
            wa.push(s).unwrap();
        }
        let ta = wa.finish().unwrap();
        let mut wb = PackedTape::create(&b, 100_280, 3, 0).unwrap();
        wb.push_all(&syms[..7]).unwrap();
        wb.push_all(&syms[7..]).unwrap();
        let tb = wb.finish().unwrap();
        assert_eq!(ta.n, tb.n);
        assert_eq!(ta.n, syms.len() as u64);
        assert_eq!(std::fs::read(&a).unwrap(), std::fs::read(&b).unwrap());
        let mut r = MonotoneReader::new(&tb).unwrap();
        for (i, &s) in syms.iter().enumerate().step_by(9973) {
            assert_eq!(r.at(i as u64).unwrap(), s);
        }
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
