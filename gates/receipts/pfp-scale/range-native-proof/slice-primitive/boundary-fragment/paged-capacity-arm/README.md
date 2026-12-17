# W22: gated bounded-window RowsFloor capacity arm on the paged Route directory

Base: main `d5010a9d` (post-W21). Isolated worktree only; no push/merge. No
Emender/Tier-2/Architecture-B edits. Default build/runtime path, public `xsa
build` surface, default geometry, default pins, path/pins journal v4, chi-only
writer and tail-v2 are unchanged. The arm is behind the existing private
compile/runtime gate:

```
compile: XSA_BUILD_PAGED_ROUTE_DIRECTORY=1 -> -DPFP_PAGED_ROUTE_DIRECTORY
runtime: PFP_PAGED_ROUTE_DIRECTORY=1
         PFP_ROUTE_DIRECTORY_PAGES=1..64          (default 8)
         PFP_ROUTE_DIRECTORY_CREDIT=<bytes>       (default pages * page_bytes)
         PFP_ROUTE_DIRECTORY_PLAN_CACHE=1..16384  (default 4096)
```

A default-compiled binary or `PFP_PAGED_ROUTE_DIRECTORY=0/unset` keeps the
original flat `RowsFloor` accounting byte-for-byte.

## 1. What changed

W21 releases the flat `Route` `bands`/`slices` vectors after publication but
still charged `B*48 + B*team*80` in `RowsFloor`. W22 adds an explicit bounded
capacity mode used only while the immutable paged directory is active (which
implies the runtime gate):

```
flat (unchanged):
  bands   = published_band_capacity * 48
  layouts = published_layout_capacity * 80

bounded arm (directory active):
  bands   = 0
  layouts = 0
  directory_window = min(page_count, cache_pages) * page_bytes
  shared_plan_cache = plan_cache_jobs * sizeof(Job)
  shared_plan_tail  = sizeof(Job)   # one tail record I/O window
```

All credit terms use checked 128-bit arithmetic (`paged::capacity_credit_mul`
and `capacity_credit_add`) and refuse explicitly by name:

- `PFP_ROUTE_DIRECTORY_REFUSED kind=directory_credit` when the declared credit
  is below `cache_pages * page_bytes` (unchanged W21 floor check);
- `PFP_ROUTE_DIRECTORY_REFUSED kind=capacity_credit` when a declared
  `PFP_ROUTE_DIRECTORY_CREDIT` exceeds the bounded page window (`over_credit=1`),
  when a credit term overflows, when a record size is zero, when the shared
  plan's resident prefix exceeds the declared cache credit, or when the bounded
  RowsFloor credits cannot fit even one slot in the grant (`term=bounded_rows_floor
  ... over_grant`). Invalid gate/pages/plan-cache controls keep
  `kind=invalid_control`.

The pre-existing fixed `planner = 2 * PlanJobs::RESIDENT * sizeof(Job)` forecast
is retained conservatively (it also covers transient Engine planner build
workspace); the new shared-plan cache/tail credits are explicit additions. The
shared plan tail itself is private unlinked file-backed scratch read one record
at a time, so its anonymous credit is one `Job` record; its actual extent is
reported as `plan_tail_bytes` in `RANGE_NATIVE_SHARED_PLAN` and is `0` for
fit-only plans. `RowsFloor::fixed()` now sums with checked 128-bit arithmetic
for both modes (gate-off values are unchanged).

Construction-time flat metadata is deliberately still flat: the directory is
published after `Route::build` refinement, so the transient construction
vectors (the stocktake's 98.66 MB Route floor at 100 GB) are not paged here.
The fit-only planner/shared-plan geometry refusal is unchanged
(`kind=plan_geometry` when `shared_plan->slots != slots`) and now sees the new
bounded slot geometry; full 100 MB/1 GB gate-on builds exercise adoption
(`plan_builds=1`, `plan_adopts=16/64`) with exact outputs.

## 2. Exact output/container parity (full builds)

Both binaries were built from this worktree at `source_sha256=39957efa...`
(default bundle `f1db396b...`, gated bundle `4c686dab...`); see
`tests/identity-*.json`. `xsa/tests/range_fragment.py` full-product exact runs
(including all 28 plan-fragment/carry/journal/group-log refusal checks and
context `text_at_calls=0` checks) passed on every arm:

| Rung / geometry | Arm | Full index pin (bytes) | Plan SHA-256 | Slots | Directory/shared plan |
|---|---|---|---:|---|---|
| 100 MB g16 w16 L16 target 1,000,000 grant 1 GiB | gate off | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` (91,598,584 B) | `918c3ea90ad3b64271e60b81843aaa3d804f0d791a757f605a175c2e343c6c61` | 19,399,952 | flat 193,888 B (146 bands) |
| same | gate on | `ee8d83b1...` exact | `918c3ea9...` identical | 19,392,476 | window 258,048 B (3 pages), cache credit 294,912 B, tail credit 72 B; `plan_adopts=16` |
| same | default binary, env=1 | `ee8d83b1...` exact | `918c3ea9...` identical | 19,399,952 | no directory/bounded line |
| 1 GB g142 w64 L64 target 10,000,006 grant 1 GiB | gate off | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` (846,903,896 B) | `f6c0f3bace88f575d7d7b2b48048a2242ec7a4edf6f035a970ccdd910085abc2` | 18,230,807 | flat 733,856 B (142 bands) |
| same | gate on | `5aa10bac...` exact | `f6c0f3ba...` identical | 18,220,898 | window 995,328 B (3 pages), cache 294,912 B, tail 72 B; `plan_adopts=64` |
| same | default binary, env=1 | `5aa10bac...` exact | `f6c0f3ba...` identical | 18,230,807 | no directory/bounded line |

At 100 MB and 1 GB the output container, journals, carries, chi and contexts are
byte-identical across gate off/on/default. Plan bytes happen to remain identical
because the Route target is fixed from the pre-build preliminary floor; final
slots legitimately change under bounded credits (down at these rungs because the
default page window is larger than the tiny flat metadata). Under the arm, plan
bytes/slots are not expected to be identical in general.

## 3. 100 MB plan-only gates

Two private gates were run on the 100 MB fixture (groups 16, workers 16, lanes
16, target 1,048,576, grant 1 GiB, plan-only):

- `xsa/tests/paged_route_directory_gate.py` (updated for W22):
  `PASS ... arms=18 checks=18 plan_sha=84dab417... digest=04c2982174a58478
  flat=181936 pinned=258048 plan_builds=1 plan_adopts=0`.
  Gate-on plan bytes and every deterministic `PFP_RADIX`/`PFP_RADIX_PHASES`/
  `RANGE_FRAG_PLAN` field match gate off; bounded `RowsFloor` credit terms are
  checked for `pages=1/2/8/16` and `plan_cache=16/4096/16384`; directory digest
  is stable; new over-credit refusal `kind=capacity_credit` is covered.
- `xsa/tests/paged_capacity_arm_gate.py`:
  `PASS ... arms=8 checks=8 plan_sha=84dab417... off_slots=19426718
  on_slots=19418993 credits=553032 flat_metadata=181936
  gain_slots=19428712 gain_credits=86160`.
  It re-derives the reported lane budget
  (`fixed + marks + margin + arena + tiles + posting_ram == total <= grant`),
  checks `fixed` equals its logged terms, and demonstrates a slots gain when the
  declared bounded credits are smaller than flat metadata: `pages=1,
  plan_cache=1` gives credits 86,160 B < flat 181,936 B and slots 19,428,712
  (off 19,426,718, +1,994 slots). With the default window at 100 MB the credits
  are larger than flat metadata and slots decrease by 7,725 (reported honestly).

## 4. 10 GB plan-only ladder (64 workers/lanes, 512 groups, target 100,000,000)

`gates/pfp_plan_ladder.py` with `taskset -c 0-63`, fresh work under
`/mnt/nvme1n1/erikg/w22/plan10g-capacity*`; gate-on arms ran with
`PFP_PAGED_ROUTE_DIRECTORY=1` on the gated binary. Gate-off reference columns
are the W21 `ladder-10g-current` arms from the same base (`paged-route-directory/`)
because gate-off accounting is unchanged. Raw metrics are in
`ladder-10g-capacity/` and `ladder-10g-capacity-p3/`.

| Arm | Gate/pages | Plan SHA-256 | Slots final (vs W21 off) | Target | Bands | Depth | Refined offsets | Posting peak | Wall s (load) | Route wall s | Max RSS KiB | Pss_Anon / Pss_File KiB |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 1 GiB, gate off (W21 current) | off | `cf97a5b0...` | 18,129,124 | 13,682,832 | 1,247 | 109 | 12,773,300,016 | 14,174,441,152 | 373.04 (45.06) | 297.96 | 22,546,040 | 272,180 / 22,403,589 |
| 1 GiB, bounded arm | on, 8 | `cf97a5b0...` identical | **18,191,360 (+62,236, +0.343%)** | 13,682,832 | 1,247 | 109 | 12,773,300,016 (same) | 14,174,441,152 (same) | 510.42 (85.20) | 420.29 | 22,590,808 | 272,180 / 22,403,617 |
| 4 GiB, gate off (W21 current) | off | `ac0f1723...` | 75,571,776 | 56,696,711 | 260 | 22 | 4,968,877,554 | 11,885,175,976 | 214.64 (88.97) | 129.19 | 22,416,472 | 127,668 / 14,871,083* |
| 4 GiB, bounded arm | on, 8 | `ac0f1723...` identical | 75,560,911 (-10,865, -0.014%) | 56,696,711 | 260 | 22 | 4,968,877,554 (same) | 11,885,175,976 (same) | 224.34 (85.24) | 129.44 | 22,415,616 | 127,664 / 22,403,508 |
| 4 GiB, bounded arm, 3 pages | on, 3 | `ac0f1723...` identical | 75,572,732 (+956, +0.001%) | 56,696,711 | 260 | 22 | 4,968,877,554 (same) | 11,885,175,976 (same) | 232.40 (55.27) | 140.74 | 22,403,448 | 127,668 / 12,359,757* |

\*The file-backed View/column RSS sampler is noisy on the shared host (`Pss_File`
is not the same as `VmHWM`); process RSS is dominated by ~22.4 GB of file-backed
mappings, so the bounded-window metadata saving is not visible in process RSS.
Exact directory accounting for the 10 GB arms:

- 1 GiB: flat 6,444,496 B released; directory file 6,639,616 B (unlinked);
  bounded window 2,654,208 B (8 of 20 pages), plan cache credit 294,912 B, tail
  credit 72 B, bounded credits 2,949,192 B; credit 2,654,208 B; `fd_used=1
  fd_peak=2`; publish_s=0.294597; 80 page loads / 72 evictions; 26,542,080 page
  read bytes; 5,274 lookups / 5,194 hits; `plan_builds=1`, `plan_adopts=0`
  (plan-only), shared plan `from_bands=1`, `resident_bytes=0`; digest
  `78f89cb12bb03b39`.
- 4 GiB pages=8: flat 1,343,680 B; window 1,658,880 B (all 5 pages) > flat, so
  credits 1,953,864 B over-credit the flat metadata (no slots gain at this
  rung); 5 page loads / 0 evictions; 1,658,880 page read bytes; 1,557 lookups /
  1,552 hits; `publish_s=0.005126`; digest `ad078492995134c9`.
- 4 GiB pages=3: window 995,328 B (3 of 5 pages) + credits = 1,290,312 B < flat
  1,343,680 B; 20 page loads / 17 evictions; 6,635,520 page read bytes; 1,557
  lookups / 1,537 hits; `pinned_peak_bytes=995,328`; same plan SHA and logical
  fields; slots +956.

Gate-on and gate-off `RANGE_NATIVE_PLAN_CAPACITY`, `RANGE_NATIVE_PLAN_REFINE`
jobs/scans/exact/decodes, `PFP_RADIX` (w/buckets/ranges/max_bucket/refined
offsets) and `PFP_RADIX_PHASES` final bands/depth/refined offsets/posting extent
are identical; only final slots/arena size and the bounded accounting fields
change. Timings were not controlled: host load during the W22 ladder was
`85.20 -> 85.24` (1 GiB) and `85.24 -> 69.91` (4 GiB) versus W21's lower load;
no wall-time improvement is claimed.

## 5. 10 GB full exact product (bounded arm)

One full 10 GB production run was executed with the W17 geometry (`groups=64,
workers=32, lanes=32, target=50000000, grant=cap=4 GiB`, raw
`/mnt/nvme2n1/erikg/pf-10gb.txt`, map `pilemap100`, columns
`d10g-scratch/.xsa-pfp-5ad56391be2f15bb/columns`) with
`PFP_PAGED_ROUTE_DIRECTORY=1`, work under
`/mnt/nvme1n1/erikg/w22/full10g-on`, taskset `64-127`. The shared host was
loaded (`load` around 85 during its earlier plan arms and another independent
10 GB job ran concurrently), so timings are indicative only.

- `rc=0`, exact pin **`5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`**
  at **7,780,454,408 B**; all 40 plan/Wires/carry/journal/group-log refusal
  checks pass (`tests/full-10g-on-summary.json`, `tests/full-10g-on.log`).
- Plan SHA `d126dae1b9431c369a5151df461166f6048f380df94ee7ca686402015d5e6d5e`
  (same as the W17 default arm); trailer 368,694,320 B; 64/64 contexts
  `text_at_calls=0`, no spool files.
- Journal contract unchanged: `format=xsa-range-fragment-v4`,
  `writer_mode=chi-only`, `tail_contract=xsa-range-tail-v2`; 64/64 ranges
  nonretained (all use the bounded two-pass run path).
- Capacity: `RANGE_NATIVE_CAPACITY slots=81,837,241` (W17 default slot_cap
  81,844,151, -6,910 slots); at this 32-lane/297-band geometry flat metadata is
  774,576 B while the 5-page window is 839,680 B + 294,912 B cache + 72 B tail,
  so the bounded arm is conservative and slightly reduces slots here. Route
  target 50,000,000, final bands 297, depth 25, refined offsets 5,714,458,926,
  posting extent/peak 12,098,947,200 and every `PFP_RADIX`/`PFP_RADIX_PHASES`
  logical field match the W17 default arm.
- Directory/shared plan: `XRPAGED1` bands=297, 5 pages of 167,936 B, file
  843,776 B, digest `a739e17c99246c6f`, publish_s=0.002743, `fd_used=1
  fd_peak=2`; 4,050 lookups / 4,045 hits, 5 page loads / 0 evictions, 839,680
  page read bytes; `plan_builds=1 plan_adopts=64` (all 32 lanes + Engine/plan
  adoptions), shared plan fit-only `from_bands=1` resident 0 B, `plan_tail_bytes=0`.
- Timings: fresh coordinator total 1,855.36 s (helper session 1,691.36 s, helper
  exit 1,715.39 s); Route build 175.42 s (view 18.57, route 156.86, refine
  117.22); plan 26.40 s; wires 686.69 s; run 798.61 s; assembly 83.37 s; hash
  5.92 s; fold 47.42 s; helper maxrss_kib 100,990,132. These are not a
  controlled W17 comparison.

## 6. Unit, refusal and Lean checks

- `xsa/tests/paged_route_directory_test.cpp` (`tests/unit.log`):
  `PAGED_ROUTE_DIRECTORY_TEST_PASS bands=1247 pages=20 checks=ok failures=0`.
  W21 checks plus new `capacity_credit` refusals for over-credit
  (`credit > pages*page_bytes`), 128-bit overflow (`plan_job_bytes=UINT64_MAX`)
  and zero record credits, plus exact `bounded_capacity_credits` values
  (`min(page_count,cache_pages)*page_bytes`, `plan_cache_jobs*96`, tail 96,
  total sum).
- `tests/gate-100m.log` and `tests/capacity-gate-100m.log` cover live helper
  refusals: `kind=capacity_credit` over-credit, `kind=directory_credit`
  under-credit, invalid gate/pages/credit/plan-cache controls, and the
  default-compiled binary ignoring the runtime gate.
- `tests/cargo-test.log`: `cargo test --release --locked -p xsa receipt_tests`
  -> 2 passed.
- Lean `lean/PagedRouteDirectory.lean` adds core-only
  `window_le_credit`, `bounded_credit_sum`, `credit_refuses_shortfall`
  (`tests/lean-build.log`, `tests/lean-axioms.log`; only existing `propext`,
  `Classical.choice`, `Quot.sound`; no Mathlib/`sorry`/new axioms).

## 7. Changed files

- `xsa/runtime/rolling/paged_route_directory.hpp`: `CapacityCredits`,
  checked `capacity_credit_mul`/`capacity_credit_add`, and
  `bounded_capacity_credits` (window/cache/tail credits, over-credit and
  overflow refusals).
- `xsa/runtime/rolling/finite_emit64.hpp`: gated `RowsFloor` Route constructor
  charging bounded credits instead of flat bands/layouts, checked `fixed()`,
  bounded report/diagnostics, and `kind=capacity_credit` over-grant refusal in
  `Emit::prepare`.
- `xsa/runtime/pfp/range_native.cpp`, `xsa/runtime/pfp/rows.cpp`: half-wave
  `RowsFloor` uses the bounded Route constructor under the gate; Engine checks
  shared-plan resident credit and logs `plan_cache_credit`/`plan_tail_credit`/
  `plan_tail_bytes`.
- `xsa/tests/paged_route_directory_test.cpp`,
  `xsa/tests/paged_route_directory_gate.py` (updated for the bounded arm),
  `xsa/tests/paged_capacity_arm_gate.py` (new capacity-arm gate).
- `lean/PagedRouteDirectory.lean`.
- this receipt (`README.md`, `source.sha256`, `metrics.tsv`, `tests/`,
  `ladder-10g-capacity/`, `ladder-10g-capacity-p3/`).

## 8. Remaining gaps / blockers

1. **Construction metadata still flat.** Only the post-build immutable directory
   and active window are paged; `Route::build` still holds transient flat
   `bands`/`slices` (and refinement metadata) until publication.
2. **Bounded page window granularity.** At small band counts / 4 GiB with the
   default 8-page window, the window is larger than the tiny flat metadata and
   slots decrease slightly; a declared smaller window (`PAGES=3`, or 1 at
   100 MB) gives a gain. At 10 GB 1 GiB the default window yields +62,236 slots
   (+0.343%); the stocktake's 100 GB/Pile projections still require a 100 GB
   arm, which was not run.
3. **Shared-plan tail is file-backed.** Its anonymous credit is one `Job`
   record; the tail extent is reported (`plan_tail_bytes`) but not charged as
   anonymous RAM. Refined non-fit plans still need a qualification run for the
   tail path.
4. **No 100 GB / Pile run** and no controlled wall-time claim; the shared host
   load differed from W21.
