# W14: gated bounded first-divergence Route lookahead (prototype)

Base: main `972940b2c445211bb6ded0bc32cca17f765061be` (post-W13). Isolated
worktree only; no push/merge. No Emender/Tier-2 or Architecture-B edits.
Default build/runtime, public `xsa build` surface, default geometry, default
route and pins are unchanged.

## 1. Gate and scope

The prototype reuses the W10/W13 compile and runtime gate with one explicit
private runtime control:

- Compile gate: `XSA_BUILD_PARALLEL_ROUTE_REFINE=1` adds
  `-DPFP_PARALLEL_ROUTE_REFINE` to the bundled stages (`build_tools.py`);
  `build.rs` already records `cargo:rerun-if-env-changed=XSA_BUILD_PARALLEL_ROUTE_REFINE`.
  Default builds contain no lookahead or parallel code path.
- Runtime gate: `PFP_PARALLEL_ROUTE_REFINE=1` (unset/`0` is the unchanged
  serial DFS path) plus private controls:
  - `PFP_ROUTE_LOOKAHEAD=L` enables bounded first-divergence lookahead;
    accepted `1..256` (hard cap `256`). Unset or `0` keeps the W13 wave path.
  - `PFP_ROUTE_LOOKAHEAD_GENERATIONS=G` (default `3`, hard cap `16`) bounds
    lookahead generations per descriptor path; beyond the cap the band falls
    back to the established one-digit path with `gen_fallbacks` reported.
  - `PFP_ROUTE_LOOKAHEAD_BINS=B` (default/hard cap `513 = 2*256+1`) is the
    per-parent bin/fan-out cap; over-cap runtime values or an actual split
    above the cap refuse explicitly with measured values.
  - Existing `PFP_ROUTE_POOL`, `PFP_ROUTE_CREDIT`, `PFP_ROUTE_EXTENT_CREDIT`
    remain unchanged.
- All new output is additive stderr diagnostics:
  `PFP_ROUTE_LOOKAHEAD mode=first_divergence L=... generations=... bin_cap=...
  parents=... passes=... stops=... open_windows=... gen_fallbacks=...
  digit_fallbacks=... extra_decodes=... max_children=... look_bytes=...` and
  `PFP_ROUTE_PARALLEL mode=lookahead ...`. Refusals use
  `PFP_ROUTE_REFINE_REFUSED kind=lookahead|lookahead_generations|lookahead_bins|
  lookahead_credit|extent_credit|encode_credit required=... budget=... ...`.
  Existing `PFP_RADIX*`, `RANGE_NATIVE_*`, `RANGE_FRAG_*` accounting is
  preserved.

## 2. Implemented algorithm

`Route::refine_lookahead` in `xsa/runtime/rolling/finite_route64.hpp` is the
gated W14 path (entered only when compiled, `PFP_PARALLEL_ROUTE_REFINE=1` and
`PFP_ROUTE_LOOKAHEAD=L` is set; the resident posting memfd fallback still runs
the unchanged serial DFS).

1. **Bounded lookahead window.** For each heavy single-prefix parent of width
   `w` (weight `> target`), choose a deterministic witness descriptor `W` in
   the parent: one first posting per non-empty source stripe, selecting the
   mode of its first `min(L,64)` digits (ties by lane order). `L` is bounded
   by `1..256`; the effective window (`Leff`) also stops at `W`'s first END
   digit (`digit=0`) so complete-key/terminal cases use the finite-key rules.
2. **One monotone decode classification.** Decode the parent's per-stripe EF
   posting streams once (fixed pool across stripes) and classify every
   descriptor by its first differing digit from `W` inside `[w, w+Leff)`:
   `lower(h)` (digit `< W[h]`), `higher(h)` (`> W[h]`), or `match` (all
   `Leff` digits equal, including implicit END zeros). Each bin accumulates
   exact `(descriptors, rows)` counts and exact occupied digit min/max bounds;
   the same pass also records the one-digit next-digit histogram for fallback.
3. **Exact ordered bins and stopping level.** Ordered bins are `lower(h)` for
   `h` shallow→deep, then `match`, then `higher(h)` deep→shallow. The suffix
   `Pchild[k]` weight of descriptors matching `W` through position `w+k` is
   computed exactly from the bin counts. If no level falls inside target
   (`match > target`), the split emits all side bins and a `match` band of
   width `w+Leff` (advancing the proven common prefix in one step; a single
   `match` bucket is a unary layout-reuse step). If the shallowest level
   `kstop` has `Pchild[kstop] <= target`, a bounded second decode classifies
   the remaining descriptors by their digit at `split_pos = w+kstop` and
   packs those children with the exact `add_prefix` weight rule, matching the
   one-digit tree at that level exactly.
4. **Exact band representation.** Side bins become exact word/tuple ranges
   `[lo,hi)` at width `h+1` using the witness position for preceding complete
   words; `match` is a single prefix at width `w+Leff`. No band is ever split
   by descriptor ordinal. Final leaves remain in exact finite-key lexical
   order via the full tuple comparator (`prefix_at` complete words, then
   `[lo,hi)`).
5. **Caps and fallback.** Lookahead generations are bounded (`G`, default 3);
   over the generation cap the band falls back to the established one-digit
   split. A same-width `range` band (an over-target side bin spanning multiple
   digits) is repartitioned at its last constrained digit with `add_prefix`,
   exactly reproducing the one-digit sibling packing. Complete-key/END bands
   keep the established `PFP_RADIX_NOTE ... action=keep_whole
   resolution=successor_rank` path. Bin/fan-out over the configured cap or
   credit below the lookahead lane state refuses explicitly with measured
   `required`/`budget` values; encoder fan-out remains bounded by `nchild <=
   513` and the W10/W13 byte-credit batch mechanism. No corpus-proportional
   state is allocated: per-parent state is one fixed `team * LookLaneState`
   block (`LookLaneState` holds `257` Loads + `256`×2 bin Loads/bounds + END
   min/max), and window allocation/encode/release remains the fixed lexical
   `PARALLEL_ROUTE_WINDOW=8` order independent of pool/credit.
6. **Deterministic parity.** The witness sample, bin reduction, child order,
   window boundaries, extent placement and encode job order are independent
   of `PFP_ROUTE_POOL` and byte credits. Final bands, depths, postings, plan
   bytes and full output pins are exact; work counters (`refined_offsets`,
   `buckets`, `census_bytes`, `refine_*`, posting peak) legitimately differ.

## 3. Exact parity and pins

All parity runs use the gated binary with the runtime gate on; the same
binary's serial path (`PFP_PARALLEL_ROUTE_REFINE` unset) is the control.

| Rung | Serial plan sha | Lookahead plan sha | Plan-affecting logical fields | Full output pin |
|---|---|---|---|---|
| 100 MB plan-only, 200 MiB grant, 16 workers, target 1,000,000 | `c2811632afe97df19cde2368fdba438280eb62368bf1c876a509fd53fa172aa7` | same for L=64/128/256, pool 1/4/8/16, credit 262,144, generations 1/2/3, bins 64, extent credit 1 GiB | identical (`w=14 ranges=146 max_bucket=995860 depth_passes=13 final_bands=146 root_buckets=18889`; `plan/capacity/plan_capacity/plan_refine` exact) | 100 MB full container `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`, 91,598,584 B (groups/workers/lanes 16, target 1,000,000, grant 200 MiB, lookahead L=128 active; 46.28 s wall, Route build 2.15 s, refine 0.553 s) |
| 100 MB fallback plan-only, 1 GiB grant | `918c3ea90ad3b64271e60b81843aaa3d804f0d791a757f605a175c2e343c6c61` | same (fallback serial) | identical | `PFP_ROUTE_PARALLEL_FALLBACK reason=resident_postings`, no lookahead line |
| 1 GB plan-only, 64 workers, 142 groups, target 10,000,006, 1 GiB grant | `f6c0f3bace88f575d7d7b2b48048a2242ec7a4edf6f035a970ccdd910085abc2` | identical (`cmp` OK) | identical (`w=12 ranges=142 max_bucket=9852966 depth_passes=11 final_bands=142`) | 1 GB full container `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`, 846,903,896 B (groups 142, workers/lanes 64, target 10,000,006, grant 1 GiB, lookahead L=128 active; 218.47 s wall, Route build 7.37 s, refine 2.487 s) |
| 10 GB plan-only 1 GiB/lane, 64 workers/lanes, target 100,000,000 | `cf97a5b064fc14acf190ecc78f83a1e00a28e502b483488308e311becd12c22f` (W4) | identical | `plan/capacity/plan_capacity/plan_refine`, `w=109 ranges=1247 max_bucket=13654863 depth_passes=108 final_bands=1247 root_buckets=31355`, `slots=18129124` all exact | plan only |
| 10 GB plan-only 4 GiB/lane, 64 workers/lanes, target 100,000,000 | `ac0f172316b9b6d4f89a03c6bf2008152bb587fb1e21f1efc98340fec7c9d6ec` (W4) | identical | `plan/capacity/plan_capacity/plan_refine`, `w=22 ranges=260 max_bucket=56497135 depth_passes=21 final_bands=260 root_buckets=31355`, `slots=75571776` all exact | plan only |

Additional exactness checks:

- Standalone `finite_route64_test.cpp` compiled with the gate: pass
  (`PFP_POSTING_SPILL bytes=69627 limit=69632`).
- `finite_route64_multiword.py` pins `f421e0c3…` and `166c1583…` pass with
  the compile gate off (`default`) and with the gated binary both serial and
  with `PFP_ROUTE_LOOKAHEAD=64` (resident memfd fallback; `tests/multiword-*.log`).
- `plan_accounting.py` passes on both gated and default binaries with the same
  `jobs=137 ranges=16 final_bands=137 max_depth=13` and plan sha
  `84dab417…` (`tests/plan_accounting-*.log`).
- `build_pfp.py` passes on the gated binary (`tests/build_pfp.log`).
- `g++ -std=c++20 -O2 -fopenmp -DPFP_PARALLEL_ROUTE_REFINE -c` for
  `finite_route64.cpp` and `range_native.cpp`, and default compile of
  `finite_route64.cpp`, compile clean (`tests/compile-*.log`).
- Synthetic adversaries (`tests/gate-summary.json`, `route_lookahead.py`):
  long unary chain (target 151), near-unary tiny departures (99), repeated
  finite ties (19), END/terminal phrases (149), word/width crossings (105),
  stripe crossings (174). For each, a standalone exact band/offset checker
  (`route_lookahead_check.cpp`, descriptor-weight `slots` path matching the
  PFP route) compares the one-digit serial oracle against lookahead L=4/64/128
  over band bounds/width/depth/loads and every decoded `(rank, offset)`; all
  roots, band counts, max band descriptors and coverage are identical.
- Refusal arms pass: L=257/abc/0 (`kind=lookahead`), generations=17
  (`kind=lookahead_generations`), bins=514 (`kind=lookahead_bins max=513`),
  bins=1 (`kind=lookahead_bins required=4 budget=1 mode=2 w=2 ... descriptors=1645881`),
  credit=1024 (`kind=lookahead_credit required=230144 budget=1024`), extent
  credit=1024 (`kind=extent_credit required=14149144 budget=1024`).
- `lake build RouteCapacity` / `lake env lean RouteCapacity.lean` pass; new
  `lookaheadBins_le_hard_cap` and `lookaheadWidth_gt` depend only on
  `[propext, Classical.choice, Quot.sound]`; no Mathlib/sorry/new axioms
  (`tests/lean-build.log`, `tests/lean-axioms.log`).

## 4. Measurements and honest work comparison

### 100 MB / 1 GB full pins and plan-only work

| Rung | refined_offsets | census_bytes | census_posting_bytes | posting extent/peak | refine s | decode s | encode s |
|---|---:|---:|---:|---:|---:|---:|---:|
| 100 MB plan-only serial | 32,788,983 | 223,658,014 | 34,526,128 | 114,819,872 | — | — | — |
| 100 MB plan-only L=128 | 22,153,387 (-32.4%) | 244,800,501 (+9.5%) | 30,097,600 (-12.8%) | 124,810,376 (+8.7%) | 0.553 | 0.271 | 0.278 |
| 1 GB full serial (W13) | 290,244,080 | 2,166,602,641 | 303,757,840 | 1,221,024,008 | 3.088 | 1.096 | 1.968 |
| 1 GB full L=128 | 174,766,684 (-39.8%) | 2,714,288,565 (+25.3%) | 220,181,928 (-27.5%) | 1,221,664,032 (+0.05%) | 2.487 | 1.306 | 1.161 |

`refined_offsets` is the exact descriptor-visit counter (`census.visits`):
lookahead **does reduce radix parent passes and refined descriptor visits**
(32% at 100 MB, 40% at 1 GB full, 37%/40% at 10 GB 1/4 GiB below) and
cumulative posting reads/encode writes fall correspondingly. It also reads
more logical text digits per classification (`census_bytes` rises 9%/25%
because each descriptor scans up to `L` digits), and the multiway child fan-out
temporarily reserves more posting extent in one window on small runs
(+8.7% at 100 MB, +0.05% at 1 GB, +0.70%/+0.28% at 10 GB), so the prototype
is not a universal time/space win; the honest claim is the exact visited-work
and rewrite reduction, not a wall-time promise.

### 10 GB plan-only ladder (1 GiB and 4 GiB per lane)

Fresh work under `/mnt/nvme1n1/erikg/w14/plan10g-lookahead`; raw
`/mnt/nvme2n1/erikg/pf-10gb.txt`, map `/mnt/nvme2n1/erikg/pilemap100`,
saved `d10g` columns, 512 groups, 64 workers/lanes, target request
100,000,000, L=128, pool=64, `taskset -c 0-63`. Raw `metrics.tsv`,
`result.json`, baseline/lookahead plan SHA records and stage logs are in
`ladder-10g-lookahead/`.

| arm | wall s W4→W13→W14 | route wall s W4→W13→W14 | refine s W4→W13→W14 | decode s W4→W13→W14 | encode s W4→W13→W14 | refined offsets W4→W14 | posting extent/peak W4→W13→W14 | max RSS KiB W4→W13→W14 | write bytes W4→W13→W14 | wchar | du MB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 GiB/lane | 458.43 → 361.85 → 348.89 | 335.40 → 282.44 → 268.05 | 228.87 → 224.56 → 212.80 | 106.87 → 71.92 → 104.56 | 120.91 → 152.08 → 107.33 | 12,773,300,016 → 8,061,534,727 (-36.9%) | 14,174,441,152 → 14,352,657,104 → 14,452,883,936 | 22,556,912 → 22,548,940 → 22,547,152 | 39,613,952,000 → 34,806,571,008 → 33,554,223,104 | 24.359 GB (W4 30.218) | 0.062 (W13 0.066) |
| 4 GiB/lane | 327.27 → 206.28 → 192.22 | 177.96 → 114.58 → 101.92 | 72.05 → 61.47 → 51.34 | 33.57 → 21.83 → 28.03 | 38.28 → 39.03 → 23.24 | 4,968,877,554 → 2,997,193,759 (-39.7%) | 11,885,175,976 → 12,481,681,240 → 12,516,492,152 | 22,418,128 → 22,437,208 → 22,419,924 | 32,369,647,616 → 25,049,808,896 → 24,207,335,424 | 15.100 GB (W4 17.286) | 0.039 (W13 0.039) |

Lookahead occupancy: 1 GiB `parents=194 passes=194 stops=28 open_windows=0
gen_fallbacks=0 digit_fallbacks=166 extra_decodes=28 max_children=173
waves=4 max_wave=150 windows=29 max_window=8
extent_reserve_peak=741,128,368 credit_peak=19,591,168`; 4 GiB
`parents=29 passes=29 stops=5 open_windows=0 gen_fallbacks=0
digit_fallbacks=24 extra_decodes=5 max_children=34 waves=3 max_wave=27
windows=6 max_window=8 extent_reserve_peak=1,117,364,056
credit_peak=18,532,352`. Host load start→end: 1 GiB `8.56 14.85 16.62 →
43.66 33.27 24.43`; 4 GiB `43.66 33.27 24.43 → 46.85 39.28 28.32`.
W13 ran at `8.95→47.24` / `47.24→53.43` and W4 at `6.68→26.98` /
`24.20→23.84`, so wall/phase timing comparisons include a different shared-
host load window (64 pinned cores); the work counters, posting extents and
plan SHAs are deterministic and load-independent. No controlled wall-time
speedup claim or full 10 GB end-to-end claim is made.

Honest summary of whether lookahead reduces visits/work:

- **Yes for parent passes and refined descriptor visits / cumulative posting
  reads and writes:** 10 GB 1 GiB `refine_parents` 356→215, `refine_splits`
  356→215, `refined_offsets` 12.77B→8.06B (-36.9%), `posting_read_bytes`
  16.115B→12.310B (-23.6%), `write_bytes` 33.55B vs W13 34.81B;
  4 GiB `refine_parents` 52→29, `refined_offsets` 4.97B→3.00B (-39.7%),
  `posting_read_bytes` 5.531B→4.107B (-25.7%), `write_bytes` 24.21B vs
  W13 25.05B. 1 GB full `refined_offsets`
  290.2M→174.8M (-39.8%), refine 3.088→2.487 s, encode 1.968→1.161 s.
- **No free lunch on digit scanning / fan-out:** deeper lookahead scans up to
  `L` digits per descriptor (`census_bytes` up), so decode time is higher than
  W13 in the 10 GB arms (104.56 vs 71.92 s; 28.03 vs 21.83 s), and one-window
  multiway destination reservation slightly raises posting peak/extent
  (+0.28–0.70% at 10 GB, +8.7% on 100 MB plan). The 1 GiB encode time is
  lower than W13's measured time but still includes host-load noise.
- **Algorithmic residual:** the one-digit tree is still used as the exact
  fallback when the central child is inside target at the first lookahead
  position (`digit_fallbacks` 166/194 on 10 GB 1 GiB) and after the generation
  cap; lookahead reduces the heavy central-chain passes but does not eliminate
  side-branch splits or solve paged directory/100 GB/Pile scaling.

## 5. Findings and limits

- **Exactness holds:** byte-identical 100 MB/1 GB full pins and plan SHAs,
  identical 10 GB 1/4 GiB plan SHAs and all plan-affecting logical fields,
  identical synthetic band/offset roots across L=4/64/128, refusals name
  measured values, deterministic across pool/credit/generation/bin controls.
- **Bounded state:** one fixed `LookLaneState` per stripe (not corpus-sized),
  `Leff <= 256`, generation cap default 3, fixed window 8; no descriptor-ordinal
  split, no corpus-proportional buffers, no unbounded encoder fan-out (existing
  byte-credit batch and `encode_credit` refusal). The default hard bin/fan-out
  cap is `513` (the `2L+1` open-window bound). A stopped-window split can
  theoretically emit up to `2(L-1)+257 = 767` bins (side bins plus the
  `add_prefix` packed level); exceeding the declared cap refuses explicitly
  with measured `required`/`budget`/descriptors (`kind=lookahead_bins`) rather
  than truncating or silently splitting by ordinal. Measured maxima were 173
  (10 GB 1 GiB), 34 (4 GiB), 18 (1 GB full), 10 (100 MB plan).
- **Resident memfd fallback unchanged:** parallel lookahead still requires
  resident-inactive postings to preserve `posting_ram`-based `slots` plan
  parity; when active, `PFP_ROUTE_PARALLEL_FALLBACK reason=resident_postings`
  and the serial DFS runs.
- **Not changed/default:** default builds have no code path; public `xsa`
  surface, default geometry, default route and pins unchanged; no
  Emender/Tier-2/Architecture-B edits.
- **Not claimed:** no 100 GB, default activation, one-day, or Pile
  performance/capacity claim; no completed full 10 GB end-to-end hash/cmp
  (plan-only ladder only).

## 6. Next step

1. Reduce redundancy between the first lookahead decode and the stop-level
   second decode (e.g., record only the central-path level histogram in one
   pass) and test smaller effective `L`/adaptive windows for the 166/194
   immediate digit fallbacks at 10 GB.
2. Implement the paged immutable plan/directory and bounded active window
   (NEXT_STEP §2) before 100 GB/100 GB full qualification.
3. Re-run matched-load 10 GB plan/full and then 100 GB only after the above
   qualify; no Pile claim follows from this prototype.
