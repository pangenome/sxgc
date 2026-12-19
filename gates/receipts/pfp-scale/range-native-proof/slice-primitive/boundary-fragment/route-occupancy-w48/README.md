# W48: Route occupancy and work reduction at wide256 (Route encode read staging)

Base: `main` `ca43524f` (W47 merged; `full-100g-wide256-accounting` receipt).
Isolated worktree only; **no push/merge**; **no Emender/Tier-2/Architecture-B
edits**; default output path, canonical pins, journal v4
(`xsa-range-fragment-v4`), chi-only writer and tail-v2
(`xsa-range-tail-v2`) are unchanged. **No new private gate or runtime flag was
added.** Per operator mid-lane policy, the W47 stack (five gates on, wide256
geometry) is being promoted to the only default `xsa build` path, so the
improvement lands in the existing W47 code (the `PFP_PARALLEL_ROUTE_REFINE`
lookahead path) without any new gate/control. No 100 GB run was launched.

## 0. Result in one paragraph

Targeted occupancy counters show where W47's 256-wide Route build loses
concurrency: **the lookahead refine encode phase runs 256 requested lanes at
only ~37 avg cores (10 GB) / ~46 avg cores (1 GB)** because each encode job
concurrently `pread`s parent EF extents and `pwrite`s child EF extents on the
**same XFS scratch inode** (a microbenchmark reproduces the collapse: same-inode
mixed read/write ~1.7–3.3 avg cores vs ~91–199 avg cores on separate inodes).
W48 stages each encode job's exact parent EF words into bounded memory inside
the function's existing encode credit `cap`, so each batch executes a
read-only payload phase followed by a write-only payload phase. All plans and
output pins are exact (`100 MB` `ee8d83b1…` / 91,598,584 B, plan `d61977ca…`;
`1 GB` `5aa10bac…` / 846,903,896 B, plan `d049b88a…`; `10 GB` plan-only
`a25d7b66…`, identical to W47/W46). Measured `refine_encode` occupancy rises
**37.09 → 149.87 avg cores (4.04x)** at 10 GB with encode wall **47.27 → 30.57 s
(−35.3%)** and `refine` wall **73.76 → 56.38 s (−23.6%)**; at 1 GB encode
occupancy rises **45.81 → 208.56 avg cores (4.55x)** and encode wall
**2.674 → 2.388 s (−10.7%)**. No new refusal/fallback lines occur
(`refine_encode_direct=0` on all measured runs), declared credit is respected
(`credit_peak` stays ≤ `credit_budget_min`), and route anon `maxrss` moves only
+55.7 MiB at 10 GB. Host load and XFS writeback state varied strongly between
runs (identical-code root-encode wall varied 38.7–65.3 s), so wall ratios are
paired observations with recorded load, not quiet-window claims. One-day
remains blocked: this lane does not change Wires+Run (7,666.5 s at 100 GB).

## 1. Where Route occupancy/work was lost (measured)

Baseline W47 full 100 GB reference (from `full-100g-wide256-accounting`):
Route build wall **2,969.35 s**, CPU **222,428.56 s** (~74.9 avg cores of 256);
phases `view 200.25`, `root_census 11.75`, `root_plan 0.58`, `root_encode
413.02`, `refine 2,335.79` (`decode 955.37`, `encode 1,343.77`, `space 3.99`).

Additive counters (`PFP_ROUTE_OCCUPANCY`, emitted once per Route build) were
added to attribute CPU per phase (`CLOCK_PROCESS_CPUTIME_ID` deltas), effective
encoder lanes/rung, root lane work spread, witness sampling, batch/thread
minimums, wave drain and direct fallbacks. Instrumented baseline runs (same
code before staging): 10 GB plan-only (`logs/prof10g-plan`) and 1 GB full
(`logs/prof1g-full`). Findings:

| area | measured evidence (10 GB / 1 GB) | conclusion |
|---|---|---|
| **refine encode (same-inode R/W)** | avg cores **37.09 / 45.81** with `threads_min=256`, 22 / 8 batches, `credit_peak` 438 MB / 212 MB (< cap 1.018 GB / 1.021 GB): batch credit not binding, occupancy lost to payload I/O | **dominant loss**: concurrent pread(parent) + pwrite(child) on one XFS inode serializes; targeted and fixed here |
| refine decode | avg cores 130.77 / 161.21; read-only pread is concurrent; stripe work max/mean 1.17 (root `counted` min/max 25.0–41.9 M / 2.66–4.27 M) | secondary loss: static one-lane-per-thread imbalance + page-cache/fault stalls; not changed here |
| root encode | at 10 GB/1 GB `lanes=256`, `enc_type=512`, avg cores 107.19 / 187.44; at 100 GB root bands `nb=1404` ⇒ `fixed=28,867,888 B`, `per(BUF)=1404·8272+2·4160=11,622,208 B`, grant 1 GiB ⇒ **only 89 lanes**; at 10 GB `nb=394` ⇒ 256 lanes | two separate losses: 100 GB **credit-limited lanes (89/256)** and write-only XFS allocation stalls; not changed here (see §6) |
| root plan | `root_plan_s` 0.34 s (10 GB) / 0.36 s (1 GB) / 0.58 s (100 GB), serial | negligible serial shell; no change |
| witness sampling | 1.35 s @247 avg cores (10 GB), 0.67 s @220 avg cores (1 GB) | already fully parallel, negligible; no change |
| per-leading-byte index | already active under `PFP_PARALLEL_ROUTE_REFINE` (W27) in root encode | not a remaining loss |
| credits | refine `credit_peak` 438/212 MB < `credit_budget_min` 1,017.9/1,020.6 MB; root encode rung capped by encoder-array bytes per lane (above) | refine credit not binding; root-encode credit is the 100 GB lane cap |
| pool scheduling / wave drain | `pool=team=256`, 10 GB waves=3 `wave_min=5`, singletons=0; 1 GB waves=2 `wave_min=8`; jobs=44,288 / 16,128, `threads_min=256` | no small-wave/thread-cap loss; each parent exposes 256 lane tasks |
| XFS microbenchmark | `logs/microbench/xfsmix-results.txt`: same-inode mixed R/W **1.7–3.3 avg cores** (wall 2.8–4.0 s) vs separate-inode **91.3–199.0 avg cores** (wall 1.3–2.9 s), 256 threads × 4 KiB × 1500 | confirms the same-inode serialization mechanism |

## 2. Bounded exact change

`xsa/runtime/rolling/finite_route_bits.hpp`:
- extracts `decode_with` from `decode` (same EF decode loop, templated on a word
  source); `decode(fd, ...)` keeps using `InBuf` unchanged;
- adds `MemBuf` (sequential in-memory u64 word source with `InBuf` semantics);
- adds `layout_read_ranges` / `layout_read_words`: exact byte ranges of a
  Layout's streams (`low` main + low tail fragment, then `high` main + high tail
  fragment, matching `InBuf`'s whole-`BUF` main/tail split).

`xsa/runtime/rolling/finite_route64.hpp` (inside the existing
`PFP_PARALLEL_ROUTE_REFINE` lookahead refine path; no new gate):
- `decode_span_batch_mem` decodes the same EF words from memory;
- encode jobs now precompute `layout_read_words(src)`, and each `cap`-bounded
  batch is admitted only when **encoder allocation bytes + staged source words
  (8 B/word) ≤ cap** (the existing encode credit derived from the Route grant);
  `peak_credit`/`array_bound` account the combined figure;
- **Phase R**: all threads `pread` each job's exact source ranges from the
  payload into one bounded arena (read-only payload access);
- **Phase W**: all threads decode the staged words and `pwrite` children to the
  payload (write-only payload access), preserving every child layout/token;
- a single job whose encoder allocation + source words cannot fit `cap` runs the
  legacy direct path alone (still bounded by its encoder allocation ≤ `cap`)
  and is counted in `refine_encode_direct`; existing
  `PFP_ROUTE_REFINE_REFUSED kind=encode_credit` refusal is unchanged.

No layout, band, token, posting-extent, plan, journal, writer-mode, tail
contract, output byte or refusal semantic changes.

## 3. Exact pins and validation

All arms used the existing W47 five-gate build (`ONE_EXPANSION_PROTOTYPE`,
`PARALLEL_ROUTE_REFINE`, `COMPRESSED_CHI_CHUNKS`, `PAGED_ROUTE_DIRECTORY`,
`WIDE_LANE_ACCOUNTING`) and the W47 runtime env
(`PFP_ROUTE_LOOKAHEAD=128` etc.), `taskset -c 0-255`, no explicit
pool/frontier/page/credit/work controls, fresh scratch.

| run | pin / size | plan SHA / status | wall s | CPU s | avg cores | max RSS KiB |
|---|---|---:|---:|---:|---:|---:|
| 100 MB full (candidate) | `ee8d83b1d41a…` / 91,598,584 B **exact** | `d61977ca…` exact; 426 contexts `text_at_calls=0`; journal v4/complete/chi-only/tail-v2, 426 groups; serial fallback `resident_postings` (as W47) | 14.65 | 1,443.39 | 98.52 | 6,464,068 |
| 1 GB full (candidate) | `5aa10baceb00…` / 846,903,896 B **exact** | `d049b88a…` exact; 394/394 contexts `text_at_calls=0`; journal v4/complete/chi-only/tail-v2, 394 groups; no refusals | 101.67 | 9,890.02 | 97.28 | 48,111,864 |
| 10 GB plan-only (candidate) | plan only | `a25d7b66de28…` exact (matches W47/W46 `wide10g-w256-g1G` plan SHA) | 172.82 | 20,325.63 | 117.61 | 22,948,240 |

100 MB and 1 GB journal/state checks: `state/` and `full/range.0/scratch`
empty; `PFP_ROUTE_PARALLEL_FALLBACK reason=resident_postings` only on 100 MB
(same as W47 preflight); no `PFP_ROUTE_REFINE_REFUSED`,
`PFP_ROUTE_DIRECTORY_REFUSED`, `PFP_ROUTE_CONSTRUCTION_REFUSED`,
`PFP_WIDE_LANE_REFUSED`, `ONE_EXPANSION_GRID_*` lines.

Occupancy/work deltas (same instrumented code before/after staging):

| metric | 10 GB baseline (`logs/prof10g-plan`) | 10 GB candidate (`logs/cand10g-plan`) | delta | 1 GB baseline (`logs/prof1g-full`) | 1 GB candidate (`logs/cand1g-full`) | delta |
|---|---:|---:|---:|---:|---:|---:|
| refine_encode wall s | 47.266603 | 30.571847 | **−35.3%** | 2.673812 | 2.387609 | −10.7% |
| refine_encode avg cores | 37.09 | 149.87 | **4.04x** | 45.81 | 208.56 | **4.55x** |
| refine_encode CPU s | 1,753.28 | 4,581.73 | +161% | 122.50 | 497.96 | +307% |
| refine_decode wall s | 24.469527 | 23.759856 | −2.9% | 2.387307 | 2.419147 | +1.3% |
| refine_decode avg cores | 130.77 | 128.16 | −2.0% | 161.21 | 189.32 | +17.4% |
| refine wall s | 73.761480 | 56.383845 | **−23.6%** | 6.003755 | 5.627213 | −6.3% |
| root_encode wall s | 65.320471 | 46.953465 | (variance) | 3.209443 | 3.434547 | +7.0% |
| route wall s | 157.900695 | 121.309781 | **−23.2%** | 11.526180 | 11.436305 | −0.8% |
| route CPU s / avg cores | 14,212.56 / 90.01 | 16,078.43 / 132.54 | +13.1% CPU / +47% cores | 1,465.01 / 127.1 | 2,054.16 / 179.62 | +40.2% / +41% |
| total wall s | 209.33 | 172.82 | −17.4% | 98.82 | 101.67 | +2.9% |
| `credit_peak` B (≤ `credit_budget_min`) | 438,448,128 (1,017,905,136) | 1,017,788,768 (1,017,905,136) | within cap | 211,861,504 (1,020,573,424) | 288,002,608 (1,020,573,424) | within cap |
| `encode_batches` / `threads_min` / `direct` | 22 / 256 / — | 23 / 194 / 0 | one window split | 8 / 256 / — | 8 / 256 / 0 | unchanged |
| max RSS KiB | 22,891,344 | 22,948,240 | +55.7 MiB | 48,265,924 | 48,111,864 | −150 MiB |

CPU rises while wall falls because previously blocked threads were not charged
CPU; the staged copy phase now runs concurrently and is counted. Honest wall
pairing for 10 GB also includes the un-instrumented W47 base binary run
(`logs/base10g-plan2`, load-before 86.49): refine 74.97 → 56.38 s, encode 46.98
→ 30.57 s, route 132.25 → 121.31 s, total 184.93 → 172.82 s (−6.6%, base
CPU 19,197.4 vs candidate 20,325.6). The first base 10 GB run
(`logs/base10g-plan`, load-before 5.22) measured route 160.28 s; identical-code
root-encode wall ranged **38.70–65.32 s** across the three base runs and 46.95 s
for candidate — host/XFS writeback state variance is large, so no quiet-window
headline is claimed. Load-before values: prof10g 12.26, cand10g 30.31, base2
86.49, prof1g 104.26, cand1g 56.48, cand100m 73.67; sampled load rose to
~110–220 during Route phases.

## 4. Projection to wide100GB (honest)

Arithmetic only; **no 100 GB run was performed** (lane stop condition: no full
100 GB run). W47 `refine_encode` wall is 1,343.77 s at ~37 avg cores (10 GB
measured occupancy; 1 GB 45.81). If staging raises encode occupancy to
150–209 avg cores as measured, encode wall projects to roughly **1,344 ×
37/150 ≈ 331 s** (range ~300–450 s including staged-copy CPU and XFS
variance). Route wall would fall from 2,969 s to roughly **1,930–2,080 s**
(saving ~900–1,040 s, 30–35% of Route). Refine decode (~955 s), root encode
(413 s at 89/256 lanes) and view (~200 s) are unchanged by this lane, so the
full 100 GB wall projects from 12,145 s to roughly **11,100–11,250 s**
(1.68–1.70x the 6,606 s one-day budget). One-day remains blocked by Wires+Run
(7,666.5 s = 1.16x budget) and the unchanged phases; this projection is not a
measured gate and must be confirmed by an approved fresh full 100 GB arm.
Root encode at 100 GB is still credit-limited to 89/256 lanes (a separate W48
lever, §6) and could add further Route savings if its write-lock/credit trade is
measured at an approved gate.

## 5. Tests, refusals, invariants

- New exactness unit test `xsa/tests/route_read_staging_test.cpp`:
  `ROUTE_STAGING_TEST_PASS cases=7 batch_credit=ok tails=ok failures=0`
  (fd decode = staged-memory decode = original tokens across universes/widths,
  empty layout, tail-fragment layouts, BUF/8/1 encoders, and batch-credit
  arithmetic including single-job direct fallback).
- Existing gated gates on candidate (all pass):
  - `route_lookahead.py`: `PASS ... plan_sha=c2811632… checks=26 synthetic=6`
    (includes over-cap credit/bin/generation refusals and synthetic adversaries);
  - `parallel_route_refine.py`: `PASS ... arms=14 checks=13 plan_sha=c2811632…`;
  - `wide_lane_accounting_gate.py`: `PASS ... arms=15 checks=12 plan_sha=d7a7c4f0…`,
    including `PFP_WIDE_LANE_REFUSED` invalid/conflict/capacity refusals;
  - `paged_parallel_construction_gate.py`: `PASS ... arms=27 checks=26
    plan_sha=c2811632… digest=a2a209472ef249d1`.
- C++ unit tests: `WIDE_LANE_TEST_PASS comparisons=ok refusals=ok failures=0`,
  `PAGED_PARALLEL_TEST_PASS checks=ok failures=0`,
  `PAGED_CONSTRUCTION_TEST_PASS bands=347 pages=6 checks=ok failures=0`.
- Compile matrix (`tests/compile-matrix.log`): default no-gate,
  `PFP_PAGED_ROUTE_DIRECTORY`, and `PFP_PARALLEL_ROUTE_REFINE` header builds
  pass; no new gate/flag exists.
- Lean (`lean/WideLaneAccounting.lean`): `lake build WideLaneAccounting`
  passes; new `staging_batch_within_arrays` and `staging_single_direct_fits`
  use only `[propext, Classical.choice, Quot.sound]` (no Mathlib/sorry/new
  axioms); `staging_words_sum` is axiom-free (`lean/lean-build.log`,
  `lean/lean-axioms.log`).

## 6. Remaining gaps / blockers

1. **No 100 GB run** (stop condition): 10 GB plan-only + 1 GB/100 MB full pins
   only; the ~900–1,040 s Route projection is arithmetic from measured
   occupancy, not a gate.
2. **Only the lookahead refine encode path is staged.** The non-lookahead
   `refine_parallel_impl` wave path and serial `refine`/`refine_paged` paths
   are unchanged (exact but not improved). W47's promoted stack sets
   `PFP_ROUTE_LOOKAHEAD=128`; staging the wave path is a follow-up if required.
3. **Root encode at 100 GB is credit-limited to 89/256 lanes** by the per-lane
   `ranges`-encoder array (`11.62 MB` per lane at `nb=1404`); smaller rungs
   would raise lanes but multiply `pwrite` syscalls on the same XFS inode, so
   the trade needs an approved wide-geometry measurement before changing.
4. **Refine decode occupancy remains ~128–131 avg cores** (lane imbalance
   max/mean 1.17 and read-side stalls); not addressed here.
5. **Host/XFS variance**: identical-code root-encode wall varied 38.7–65.3 s
   at 10 GB; all wall comparisons are paired observations with recorded load,
   not quiet-window claims.
6. **One-day and default activation** remain blocked; W47/W56 promotion is
   owned by W56 and the parent.

## 7. Files changed

- `xsa/runtime/rolling/finite_route_bits.hpp` (`MemBuf`, `decode_with`,
  `layout_read_ranges`/`layout_read_words`).
- `xsa/runtime/rolling/finite_route64.hpp` (additive `PFP_ROUTE_OCCUPANCY`
  counters; lookahead encode two-phase read staging under existing credit;
  `decode_span_batch_mem`; `ParallelJob.words`; `Census.encode_direct`).
- `xsa/tests/route_read_staging_test.cpp` (new exactness/batch-credit test).
- `lean/WideLaneAccounting.lean` (two staging credit invariants + word sum).
- this receipt (`README.md`, `source.sha256`, `identity/`, `logs/`, `metrics/`,
  `scripts/build_metrics.py`, `tests/`, `lean/`).

## 8. Reproduce

```
# candidate build (existing five gates; no new gate)
XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1 XSA_BUILD_PARALLEL_ROUTE_REFINE=1 \
XSA_BUILD_COMPRESSED_CHI_CHUNKS=1 XSA_BUILD_PAGED_ROUTE_DIRECTORY=1 \
XSA_BUILD_WIDE_LANE_ACCOUNTING=1 \
CARGO_TARGET_DIR=/tmp/w48-target-gated \
cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa

# metrics from this receipt
python3 scripts/build_metrics.py

# unit + gate evidence commands are recorded in tests/*.log and §5
```
