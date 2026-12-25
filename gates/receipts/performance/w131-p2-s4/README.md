# W131-P2 — S4 streaming wavelet + LF/BWT self-check optimization

- **Lane:** W131-P2 (`docs/token-path-perf-plan.md` priority 2; design
  `docs/bounded-100gb-xstk2-design-w123.md` §9–§12). One writer, isolated
  worktree, **no push/merge**, **no 100 GB build/container/raw tokenization**,
  **no A10 single run**. Live W130 gate paths
  (`/mnt/nvme2n1/erikg/xstk2-100gb-gate*`, live PIDs) untouched;
  `docs/one-day-roadmap.md` untouched.
- **Base:** `40860372125016c22e762ff108d3eaebfcc21c07` (SXGC main).
- **Receipt:** this directory (`identity.json`, `metrics.json`, `checks.json`,
  `a3_gate/`, `logs/`, `MANIFEST.sha256`).
- **Product change:** `xsa/src/symbol_expansion.rs` (S4 kernels) +
  `xsa/src/token_build.rs` (stage-timing fields only). No cap, gate, refusal
  name, refusal precedence, container/member layout, certificate field, or
  query schema changed. Fixed stage credits unchanged (`S4_RSS_CREDIT` 16 GiB);
  the new bounded S4 worker buffers are charged against it
  (`s4_resident_charge_bytes`, 286,514,184 B at 16 workers / token alphabet).

## 1. Profiled S4 bottleneck (baseline, 100 MB token probe)

The S4 stage (`finish_global_index`) was ~25.8 s of a 37.0 s
`expansion_total_ms` on the 100 MB token corpus (N = 24,270,243):
`build_wavelet_streaming` (17 levels × 2 full single-threaded passes over the
packed BWT), `inverse_wavelet_decode_to_bwt` (17 single-threaded ping-pong
levels), `lf_walk_self_check` (in-place BWT→LF conversion + single-cycle random
walk), and `validate_wavelet_member_file` (per-bit scalar inner loop).

Parent-provided P5 profiler attribution at A10 (S4 = 1,527.1 s, ~0.99–1.00 core
occupancy; P5 receipt `gates/receipts/performance/w131-p5-profiler/`):
wavelet build ~819 s (53.5%), inverse decode ~461 s (30.2%), LF build ~20 s,
LF walk ~227 s (15%). This lane targets the two dominant terms — parallel
stripe wavelet build (pass-1 counting + pass-2 emit) and parallel inverse
decode — plus LF build/walk constant factors and rank-block validation. The
100 MB measured split below (wavelet 0.82 s, decode 0.42 s, LF 2.26 s) is
consistent with that attribution: the parallelized kernels shrink below the
still-single-threaded LF term at page-cache scale.

## 2. Implemented (bounded, exact)

1. **Parallel stripe level passes** (`s4_stripe_bounds` / `s4_plan_stripes`,
   `build_wavelet_streaming_impl`): each level's input is split into
   `RANK_BLOCK`-aligned stripes (default ≈ `workers`, capped at
   `S4_MAX_WORKERS = 32`) run on `std::thread::scope` workers with bounded
   `1 << 19`-symbol blocks. Pass 1 counts per-segment (execution-range) zeros
   plus the level-0 BWT histogram; pass 2 emits the packed bitvector, the
   `RANK_BLOCK` running-one blocks and the stable-partitioned next-level BWT
   to disjoint stripe offsets (`pwrite`). Rank blocks, packing, histogram,
   per-segment zero checks, C-table cross-check and range carry digests are
   byte-identical to the single-threaded kernel. An added exact invariant
   checks each level's zero count against the C-table symbol multiset (stable
   partitions preserve the multiset).
2. **Parallel inverse wavelet decode** (`inverse_wavelet_decode_to_bwt`):
   per stripe, the member rank blocks fix the zero/one source offsets; every
   stored rank block is still verified against the actual popcounted one
   counts, the per-stripe zero/one accounting and the global
   `ones == n - zeros` total are enforced, and the decoded BWT is
   byte-identical. The bit-reversed initial fill writes tiled runs instead of
   per-symbol pushes.
3. **LF self-check lookup** (`lf_c_bucket_lut` / `lf_symbol_of`): a bounded
   direct-mapped C-table bucket index (`<= 2^20 + 2` u32 entries, `shift`
   adaptive so the table stays <= ~4 MiB) resolves the common in-interval case
   in one comparison and binary-searches only the bounded candidate window when
   a bucket spans interval boundaries; it is equal to a full `partition_point`
   over the C table (unit-tested including zero-count symbols and every
   boundary). The mmap is mapped populated (no per-page fault work during the
   random walk), the 5-byte LF record read is one bounds check, and the
   in-place conversion no longer double-loads the C table. The single-cycle
   walk, cycle closure and reverse-Q digest comparison are unchanged and
   exact.
4. **Popcount rank-block validation** (`validate_wavelet_member_file`): the
   per-bit scalar inner loop now popcounts packed bit-vector bytes
   (`s4_popcount_bits`), checking every rank block, zeros and padding exactly
   as before.
5. **Retire consumed extents eagerly**: the original packed BWT handle is
   dropped before level 0 and each consumed level input is closed before being
   unlinked, so no deleted-but-open BWT extent is charged across the whole
   wavelet build (the W126 A10 corrected scratch peak driver). The charged
   stage ledger is unchanged; actual union peak is lower.
6. **Stage sub-timings**: `ExpansionStats` / `TOKEN_BUILD_STATS` now report
   `s4_wavelet_ms`, `s4_decode_ms`, `s4_lf_ms` (additive fields).

No S1/S2/S3/query/byte-path change; `git diff --numstat` =
`xsa/src/symbol_expansion.rs 1018/292`, `xsa/src/token_build.rs 4/0`.

## 3. Bounded benchmarks (shared 256-core host, live W130 gate running)

All runs record loadavg. Load was 120–175 during these runs (other users +
live W130 100 GB gate), so absolute walls are not directly comparable to W126's
low-load runs; the S4 term is derived from `TOKEN_BUILD_STATS`.

| 100 MB token (`-j 16`, k=0) | baseline (unmodified) | optimized |
|---|---:|---:|
| build wall (loadavg) | 125.073 s (175.3) | **54.541 s** monitored (249.2 start → 195.4 end) |
| user / sys / CPU% | 449.9 / 55.5 s / 403% | 428.5 / 50.3 s / 876% |
| peak RSS | 657,540 KB | 899,051,520 B proc / 900,583,424 B tree (monitored) |
| `expansion_total_ms` | 37,016.25 | 13,168.44 |
| S3 `expansion_ms` | 10,732.40 | 9,244.99 |
| **S4 derived** | **25.788 s** | **3.504 s measured** (3.625 s derived) |
| — `s4_wavelet_ms` | (single-thread) | **823.20** |
| — `s4_decode_ms` | (single-thread) | **424.24** |
| — `s4_lf_ms` | (single-thread) | **2,256.51** |
| corrected true scratch peak | not monitored (same extents) | 237,598,388 B (dir walk 236,544,513 + unlinked/mapped 1,053,875; reported ledger 43,922,472 B; cap 32 GB) |
| `logical_index_sha256` | `39bf09c4…` | **`39bf09c4…` == W104/W126 pin** |

S4 wall reduction on the 100 MB probe: **≈7.4×** (25.79 s → 3.50 s; an earlier
rebuild of the same kernels measured 3.12 s at loadavg 150, and 0.56/0.41 s
wavelet/decode); total `expansion_total_ms` 37.0 s → 13.2 s. `s4_lf_ms` is now
the dominant S4 term (single-cycle dependent random walk over a 121 MB
page-cache-backed LF extent; memory-latency bound, cannot be parallelized
without weakening the exact single-cycle digest check). The parallelized
wavelet/decode terms are ~823/424 ms at 16 workers; a linear A10 projection
(~60–80 s) is ~10× below P5's single-threaded A10 attribution (819 s / 461 s).

| Other bounded gates | result |
|---|---|
| A3 product gate (`gates/token_space_xstk2_w104.py`, wall 60.32 s; loadavg 324→249; builds k0 2.80 s / k262144 2.45 s / k4096 3.57 s) | **mechanical PASS**: `logical_index_sha256` `69fb6de6…` == pin; logical members identical to independent oracle writer; range policies k=0/262144/4096 logical digest + members identical; deterministic rebuild byte-identical; independent all-N direct-SA oracle exact (`b5cb0f35…`); 38/38 frozen Tier-2 all policies; independent direct-scan oracle all ops; 35/35 refusals; 456 v1 schema/accounting records; no frozen-asset mutation; guard effective 0 (existing W104 exception) |
| W128 streaming verifier on the new A3 container | **certificate exact**: 41 deterministic fields compared vs accepted `bounded-verifier-w128/a3_verifier_streaming.json`, **0 content diffs** (only `wall_s` timings differ); logical `69fb6de6…`, sequence `7424bb34…`, 835,804-symbol LF single cycle, 13,060 SA samples, 835,803 adjacent pairs (total LCP 17,741,186, max 1,291), wavelet zeros/rank blocks identical |
| 100 MB byte SXI2 pin | `ee8d83b1…`, 91,598,584 B exact (wall 28.14 s, 689% CPU, 2,930,220 KB RSS, loadavg 199.6→325.1) |
| 1 GB byte SXI2 pin | `5aa10bac…`, 846,903,896 B exact (wall 213.44 s, 1,789% CPU, 26,525,328 KB RSS, loadavg 324.2→249.2) |
| cargo test release | 167 passed / 5 failed / 2 ignored — the **same 5 pre-existing baseline failures** as W126 (chain/forward/qlite); baseline 163 + 4 new S4 tests = 167, 0 new failures |

New tests (`xsa/src/symbol_expansion.rs`):
`streaming_wavelet_stripe_plan_matches_reference_bytes_and_carry` (both
alphabets × whole/512/300 execution ranges × 512/1024/2048-symbol stripes:
member bytes, carry digests and chunk totals equal the in-memory
`WaveletGlobal::build` reference, inverse decode reproduces the exact packed
BWT), `lf_bucket_lut_matches_partition_point_lookup`,
`s4_popcount_bits_matches_bit_scan_across_boundaries`,
`s4_resident_charge_stays_within_stage_credit_for_the_full_worker_dial`
(including a 100 GB stripe-plan bound check).

## 4. Exactness / policies preserved

- One global TERM/SEP/no-shards SymbolTape: unchanged (S4 is downstream of the
  single global BWT/C/wavelet; no shard or per-range index introduced; ranges
  remain contiguous global-rank intervals carrying only carry metadata).
- A3 `69fb6de6…`, A10 `9b8e8748…` (accepted W126 container unchanged, not
  rebuilt here), 100 MB token `39bf09c4…`, byte pins `ee8d83b1…` /
  `5aa10bac…`: A3, 100 MB token and both byte pins re-verified exact in this
  lane; the A10 container is untouched.
- W128/W126 certificate fields/hashes: verified exact by re-running the W128
  streaming verifier on the new A3 container (0 content diffs).
- Fixed credits: `S4_RSS_CREDIT` 16 GiB unchanged; new S4 resident charge
  (286,514,184 B at 16 workers) checked before allocation with
  `TOKEN_SPACE_EXPANSION_CREDIT_REFUSED`; stage scratch ledger and caps
  unchanged (`bounded.rs` untouched); no cap relaxed; no env gate/flag added.
- LF self-check not weakened: same single-cycle walk, cycle closure, TERM-row
  check and exact reverse-Q digest equality; rank-block/zero/padding
  validation unchanged in semantics (popcount is exact).

## 5. Limits / non-claims

- No A10 or 100 GB build, container, raw tokenization, Tier-2/G4, Pile,
  serving or scale claim. A10 exactness rests on the unchanged A10 pin, the
  exact A3 gate, the 100 MB logical pin, the W128 certificate equality and the
  n-independent reference-byte tests; a single A10 run was not deemed
  necessary and was skipped to avoid loading the live W130 gate host.
- Linear A10 S4 projection from the measured 100 MB rate (3.50 s × 101.2 =
  ~355 s, of which the single-thread LF term ~228 s matches P5's A10 227 s LF
  walk) vs P5's single-threaded A10 attribution 1,527 s (≈4.3× overall, with
  the parallelized wavelet build/decode shrinking ~10×); at 100 GB the 17-level
  ping-pong becomes I/O-bound and must be re-measured on the gate host.
- `s4_lf_ms` (single-cycle LF walk) remains single-threaded and
  memory-latency bound; further exact gains would need a different exact
  certificate formulation, out of scope here.
- Shared-host loadavg was 120–325 during the timed runs; wall numbers are
  bounded evidence, not low-load calibration.
