# W46: private wide-lane RowsFloor / Route construction accounting

Base: `main` `6bb40bf34f90e257d73b4e310cf6e90f062330fc`. Isolated worktree
only; **no push/merge**; **no Emender/Tier-2/Architecture-B edits**; default
path, canonical pins, journal v4 (`xsa-range-fragment-v4`), tail-v2
(`xsa-range-tail-v2`) and 64-lane default geometry are unchanged. All new
behavior is behind the private compile gate `XSA_BUILD_WIDE_LANE_ACCOUNTING=1`
(`-DPFP_WIDE_LANE_ACCOUNTING`) plus runtime env
`PFP_WIDE_LANE_ACCOUNTING=1`; **default activation remains NO-GO**.

This receipt follows W44
(`.../boundary-fragment/full-100g-wide256/README.md` §5), whose full-100 GB
256-wide gate refused before plan output at
`PFP_ROUTE_CONSTRUCTION_REFUSED kind=frontier_credit required=1025 budget=1024
live=1024` after the team-scaled RowsFloor lane budget shrank slot capacity
(64-wide slots 18,191,360/target 13,682,832; 128-wide 15,341,838/11,506,378;
256-wide 11,294,720/8,471,040, -37.9%) and the fixed 1024-frame construction
frontier filled while `PFP_ROUTE_POOL=64` capped Route refine concurrency.

## 0. Result in one paragraph

The private wide-lane policy recovers width-256 slot capacity and removes the
fixed frontier bind without changing any output pin or the default build:

* **Full exact pins, widths 16/64/128/256:** all eight 100 MB / 1 GB full
  runs exit `rc=0` with the canonical output pins unchanged
  (`ee8d83b1...` / 91,598,584 B and `5aa10bac...` / 846,903,896 B) and
  identical logical plans (100 MB: 426 jobs/ranges, 426 final bands, max depth
  50, refine parents 115 / steps 366 / splits 115; 1 GB: 394 jobs/ranges, 394
  final bands, max depth 39, refine parents 63 / steps 287 / splits 63). At
  256-wide the plan SHA is byte-identical to the W44 preflight
  (`d61977ca...` 100 MB / `d049b88a...` 1 GB).
* **Capacity recovered (1 GiB/lane):** 100 MB 256-wide slots
  **13,889,911 -> 19,449,922 (+40.0%)**, capacity target **12,594,221 ->
  16,616,832 (+31.9%)**; 1 GB 256-wide slots **11,177,067 -> 22,104,955
  (+97.8%)**, capacity target **8,471,040 -> 16,579,293 (+95.7%)**. Per-lane
  Marks is charged once (1,419,320 -> 2,807,000 B for the larger slot window)
  instead of `team * Marks::bytes` (363,345,920 B at 256); shared structures
  are charged once across the declared pool (`11,900,472 B / 256 =
  46,487 B/lane` at 256 on 1 GB).
* **Construction credits adaptive and bounded:** 1 GB 256-wide frontier
  reserve **1024 -> 2182 frames** (`4*root + 2*max_children + team`, clamped
  to 1024..65536), page cache **8 -> 4 pages** (window **10,518,528 ->
  5,259,264 B** under the declared 8 MiB page-credit cap), work credit
  47,864,352 B on the resolved geometry; 100 MB 256-wide frontier **1024 ->
  1690**, cache 4 pages / 5,259,264 B window, work 8,998,960 B. All explicit
  controls and named credit/overflow/frontier refusals are preserved.
* **Parallel Route pool scales to team unless explicitly capped:** 1 GB
  256-wide ran `PFP_ROUTE_PARALLEL mode=lookahead team=256 pool=256`; the gate
  also verifies pool defaults to team (16/16) and honours an explicit lower
  cap (16/8) with identical plan bytes.
* **10 GiB plan-only:** baseline 64-wide reproduces the W27 geometry (slots
  18,191,360, target 13,682,832, 1,247 final bands, depth 109, 215 refine
  splits, 8,061,534,727 refined offsets); wide 64-wide has target 16,578,861,
  slots 22,104,195, 993 bands, depth 87, 174 splits; wide 256-wide has target
  16,579,293, slots 22,104,849, 993 bands, depth 87, 173 splits, wall 3:30.69
  (210.69 s) versus baseline 4:14.78 (254.79 s) on the shared host.
* **100 GiB plan-only at 256-wide:** see §5.
* **Default unchanged and NO-GO:** default binary ignores the runtime gate and
  emits no policy lines; gated binary with env unset keeps the unchanged plan
  and capacity; 64-lane exact pins/default geometry are not weakened. No full
  100 GB wide product output was measured; default activation stays NO-GO.

## 1. Gates, policy and controls

Compile gate: `XSA_BUILD_WIDE_LANE_ACCOUNTING=1` adds
`-DPFP_WIDE_LANE_ACCOUNTING` to `pfp_rows`, `range_native` and
`range_fragment` (`xsa/build_tools.py`; `xsa/build.rs` records
`cargo:rerun-if-env-changed=XSA_BUILD_WIDE_LANE_ACCOUNTING`). Runtime gate:
`PFP_WIDE_LANE_ACCOUNTING=1`; unset or `0` is off; any other value refuses
`PFP_WIDE_LANE_REFUSED kind=invalid_control`. The default-compiled binary
does not inspect the env.

Declared wide-lane policy version 1
(`xsa/runtime/rolling/wide_lane_accounting.hpp`, logged as
`PFP_WIDE_LANE_POLICY` and on floor/budget/policy lines):

1. **One emitter thread per two-pass lane engine**
   (`WIDE_LANE_EMITTER_THREADS=1`). RowsFloor charges one Marks window
   `min(ranks,slot_cap)`, one `65536*U` radix counter and one `TilePipe` per
   lane rather than `team` copies. `PFP_WIDE_LANE_POLICY
   mode=one_thread_per_lane`.
2. **Shared structures charged once across the team-width pool.**
   `view_controls + stripes + bands + layouts + planner + directory_window +
   shared_plan_cache + shared_plan_tail` are summed once and charged
   `ceil(shared_once / pool_lanes)` per lane with `pool_lanes = workers`.
   The log prints both `shared_once_bytes` and `shared_lane_bytes`.
3. **Adaptive bounded construction credits** (resolved in
   `PagedConstructionRoute::init_store`, logged as
   `PFP_ROUTE_CONSTRUCTION_POLICY`):
   * frontier `clamp(4*root_bands + 2*max_children + team, 1024, 65536)`;
   * page cache `min(min(8, max(2, ceil(root_bands/64))), max(1,
     floor(8 MiB / page_bytes)))` pages, capped at 64, so
     `window_credit = cache_pages * page_bytes` stays under the declared
     8 MiB page-credit cap while scaling page bytes with team;
   * working credit keeps the existing declared `cons_work_required` formula
     evaluated on the resolved frontier/page/team/max-children geometry;
   * explicit `PFP_ROUTE_CONSTRUCTION_FRONTIER` / `_PAGES` still override and
     `PFP_ROUTE_CONSTRUCTION_CREDIT` / `_WORK_CREDIT` still refuse
     under/over-credit by name.
4. **Parallel Route pool:** defaults to `team`; an explicit `PFP_ROUTE_POOL`
   still caps it (`min(value, team)`). Wide arms omitted `PFP_ROUTE_POOL=64`
   from the W44 env, so pool=team; the pool-capped gate arm proves an explicit
   lower cap is honoured.
5. **Fused intra-range team parallelism conflict:** because fused
   multi-range/oversize paths can run up to `team` emitter threads inside one
   LaneEngine, wide accounting refuses their combination explicitly
   (`PFP_WIDE_LANE_REFUSED kind=policy_conflict`) instead of under-accounting.
   The W46 two-pass runs used no `ONE_EXPANSION_FUSED_*` env.

Refusals preserved: invalid gate value, fused policy conflict, explicit
frontier capacity (`frontier_credit`), page window under/over credit
(`construction_credit` / `construction_over_credit`), working under/over credit
(`working_credit` / `working_over_credit`), invalid construction controls and
128-bit overflow (`PFP_WIDE_LANE_REFUSED kind=overflow`).

## 2. Build identity and environment

Fresh gated build from base `6bb40bf34f90e257d73b4e310cf6e90f062330fc` plus the
W46 source edits (`git.dirty=true` in `identity/version.json`), all four W37
compile gates plus W46:

```
XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1 XSA_BUILD_PARALLEL_ROUTE_REFINE=1
XSA_BUILD_COMPRESSED_CHI_CHUNKS=1 XSA_BUILD_PAGED_ROUTE_DIRECTORY=1
XSA_BUILD_WIDE_LANE_ACCOUNTING=1
CARGO_TARGET_DIR=/tmp/w46-target-gated cargo build --release --locked \
  --manifest-path xsa/Cargo.toml -p xsa
```

Build wall 4m 20s; binary SHA-256 `4f27304e...` (`identity/xsa-gated.sha256`),
`version=0.1.0 git=6bb40bf34f90e257d73b4e310cf6e90f062330fc dirty=true
source_sha256=99b4bf1c... bundle=a46b4aab...`. A default build
(`/tmp/w46-target-default`, no gates) was also made, SHA-256 `41f48d6c...`,
for compile-gate-off verification. Runtime env for wide full arms:
`ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1
PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128
PFP_PAGED_ROUTE_DIRECTORY=1 PFP_WIDE_LANE_ACCOUNTING=1` (no
`PFP_ROUTE_POOL`).

## 3. 100 MB / 1 GB full exact-pin width matrix (16/64/128/256)

`scripts/run_matrix.py`; per-arm command/logs/stages/plan under `matrix/`.
All eight arms `rc=0`, exact canonical pins, no OOM, `PFP_WIDE_LANE_POLICY`
present, `PFP_ROUTE_CONSTRUCTION_POLICY wide_lane=1`, one Route build.

| arm | pin | rc | wall s | max RSS KiB | slots prelim -> final | capacity target | marks B/lane | frontier res/peak | cache pages / window B | work B | plan SHA |
|---|---|---:|---:|---:|---|---:|---:|---|---:|---:|---|
| 100m w16 | `ee8d83b1...`/91,598,584 | 0 | 28.05 | 3,123,396 | 22,152,895 -> 19,426,950 | 16,614,671 | 402,632 | 1450 / 50 | 4 / 344,064 | 581,680 | `7e0c1916...` |
| 100m w64 | exact | 0 | 15.55 | 3,975,608 | 22,155,201 -> 19,443,554 | 16,616,400 | 402,632 | 1498 / 50 | 4 / 1,327,104 | 2,265,136 | `dcf324e2...` |
| 100m w128 | exact | 0 | 14.24 | 4,959,312 | 22,155,584 -> 19,448,084 | 16,616,688 | 402,632 | 1562 / 50 | 4 / 2,637,824 | 4,509,744 | `2777d7f6...` |
| 100m w256 | exact | 0 | 15.75 | 6,359,716 | 22,155,777 -> 19,449,922 | 16,616,832 | 402,632 | 1690 / 50 | 4 / 5,259,264 | 8,998,960 | `d61977ca...` |
| 1g w16 | `5aa10bac...`/846,903,896 | 0 | 279.25 | 13,097,412 | 22,102,850 -> 22,101,687 | 16,577,137 | 2,806,584 | 1942 / 56 | 4 / 344,064 | 3,228,192 | `78bb692f...` |
| 1g w64 | exact | 0 | 138.27 | 32,778,108 | 22,105,149 -> 22,104,302 | 16,578,861 | 2,806,920 | 1990 / 56 | 4 / 1,327,104 | 12,155,424 | `e4177359...` |
| 1g w128 | exact | 0 | 116.87 | 39,454,028 | 22,105,533 -> 22,104,737 | 16,579,149 | 2,806,976 | 2054 / 56 | 4 / 2,637,824 | 24,058,400 | `0821396e...` |
| 1g w256 | exact | 0 | 115.96 | 48,374,908 | 22,105,725 -> 22,104,955 | 16,579,293 | 2,807,000 | 2182 / 55 | 4 / 5,259,264 | 47,864,352 | `d049b88a...` |

Plan SHAs across widths differ only because the serialized `PlanHeader` carries
the slot geometry; the logical plan fields above are identical at all widths,
and at 256-wide the plan SHA is byte-identical to W44 preflight
(`d61977ca...` / `d049b88a...`). The 1 GB 16-wide wall (279 s) is a shared-host
outlier; no speedup claim is made.

Default-path checks:
* default binary with all runtime gates plus `PFP_WIDE_LANE_ACCOUNTING=1` on
  100 MB 64-wide: exact pin `ee8d83b1...`, **0** `PFP_WIDE_LANE_POLICY` lines
  (`logs/default-ignored-100m/`).
* gated binary with wide env unset on 100 MB 64-wide: exact pin, **0**
  `PFP_WIDE_LANE_POLICY` lines; slots still default geometry
  (`logs/gated-off-100m/`).
* existing `paged_parallel_construction_gate.py` (28 arms / 27 checks) still
  passes with the expected plan SHA `c2811632...` and directory digest
  `a2a20947...` (`tests/paged-parallel-construction-gate.log`).

## 4. 10 GiB plan-only: baseline versus wide

`gates/pfp_plan_ladder.py`, raw `/mnt/nvme2n1/erikg/pf-10gb.txt`, map
`pilemap100`, columns d10g `.../d10g-scratch/.xsa-pfp-5ad56391be2f15bb/columns`,
groups 512, target request 100,000,000, grant/cap 1 GiB, `--range-native-plan`,
`taskset -c 0-63` (w64) / `0-255` (w256), `plan10g/`.

| arm | target effective | slots final | final bands | max depth | refine parents/steps/splits | refined offsets | posting peak B | frontier res/peak | cache pages/window B | work B | wall | plan SHA |
|---|---:|---:|---:|---:|---|---:|---:|---|---:|---:|---:|---|
| base w64 (wide off) | 13,682,832 | 18,191,360 | 1,247 | 109 | 215/1158/215 | 8,061,534,727 | 14,452,883,936 | 1024 / 150 | 8 / 2,654,208 | 12,109,056 | 4:14.78 | `cf97a5b0...` |
| wide w64 | 16,578,861 | 22,104,195 | 993 | 87 | 174/901/174 | 7,396,320,163 | 14,099,641,352 | 2666 / 129 | 7 / 2,322,432 | 12,187,872 | 4:18.33 | `5d87044b...` |
| wide w256 | 16,579,293 | 22,104,849 | 993 | 87 | 173/900/173 | 7,081,818,604 | 14,097,974,032 | 2858 / 129 | 6 / 7,888,896 | 47,896,800 | 3:30.69 | `a25d7b66...` |

Baseline 64-wide matches the accepted W27 geometry exactly (slots 18,191,360,
target 13,682,832, 1,247/completed plan, depth 109, 215 splits, posting peak
14,452,883,936). Wide plan geometry is coarser by design (larger target,
fewer bands/depth/refine work, posting peak down ~2.5% at 256); logical
behavior remains exact plan-only output with no refusal. The wide 64 and 256
arms differ by ~576 slots (rounding of shared_once over pool width) and thus a
few percent of refine work; no correctness difference.

## 5. 100 GiB plan-only at 256-wide

A 256-wide 100 GiB **plan-only** arm was started with the same wide env
(`plan100g/command.sh`, raw `pile-head100.txt`, map `pilemap100`, columns
`m5-100g/columns`, groups 512, target request 100,000,000, grant/cap 1 GiB,
`taskset -c 0-255`, fresh work).  It was **stopped before plan completion**
because a concurrent 256-wide full 100 GiB arm occupied the same shared host (reduced core/I/O bandwidth; 29 route construction floor lines in ~27 min
helper elapsed).  No refusal occurred; `plan100g/partial-stages.stderr` and
`plan100g/wide100g-w256-g1G/partial-summary.json` retain exact partial
evidence:

| quantity | W44 old 256-wide | W46 partial 256-wide |
|---|---:|---:|
| plan capacity slots | 11,294,720 | **22,105,725** (+95.7%) |
| requested -> clamped target | 100,000,000 -> 8,471,040 | 100,000,000 -> **16,579,293** (+95.7%) |
| root bands (route floor) | 2,058 | **1,404** |
| root floor anonymous B | 42,297,520 | **28,872,208** |
| construction frontier reserve | 1,024 fixed | **6,898 adaptive** (`4*1404+2*513+256`) |
| construction cache pages / window B | 8 / 10,518,528 | **6 / 7,888,896** |
| construction working credit B | 47,808,768 | **48,090,720** |
| refusal | `frontier_credit required=1025 budget=1024` | **none** |
| route floors before stop | 48 (refused at live 1024) | **29** (max anon 57,091,248 B; extent_map 8,064; no frontier_credit) |

The View phase reproduced the exact 74,363,693,677 B scratch / 100.40 GB read
(`PFP_VIEW_PHASES ... total_s=218.03`, slower than W44's 197.97 s under the
shared host).  The partial evidence confirms on the real 100 GiB plan the
recovered slot/target geometry, the adaptive 6,898-frame frontier, and that
the arm progressed through 29 construction floor lines with no credit refusal;
the completed 100 GiB plan SHA/band/depth/refine counters remain unmeasured
(projected from the completed 1 GiB/10 GiB geometry in §6).

## 6. Wide 100 GB projection and frontier/credit summary

The partial 256-wide 100 GiB plan (§5) measured the real geometry: preliminary
slots **22,105,725**, target **16,579,293** (versus W44's collapsed 11,294,720
/ 8,471,040 and W37's 64-wide 18,191,360 / 13,682,832), root bands **1,404**
(vs 2,058) and adaptive frontier reserve **6,898** frames (vs fixed 1,024 that
refused at required=1025), all well below the 65,536 cap.  The complete plan's
final band/depth/refine counters and plan SHA remain unmeasured because the
arm was stopped under shared-host contention.

At 1 GB 256-wide, bounded construction floor drops 59,430,864 -> 54,227,184 B
despite the larger adaptive frontier because page cache credit falls
10,518,528 -> 5,259,264 B; at 100 MB 256-wide it drops 20,621,056 ->
15,361,792 B. No frontier/page/working-credit refusal occurred in any wide
arm; explicit refusal arms still hit the named tokens.

## 7. Tests and Lean invariant

* `xsa/tests/wide_lane_accounting_test.cpp` (`-DPFP_PAGED_ROUTE_DIRECTORY
  -DPFP_WIDE_LANE_ACCOUNTING -fopenmp`):
  `WIDE_LANE_TEST_PASS comparisons=ok refusals=ok failures=0`
  (`tests/unit-wide-lane.log`). Covers gate on/off/invalid, fused conflict,
  share ceil/conservation/overflow/pool-zero, adaptive frontier bounds/floor/
  hard cap/overflow, adaptive page bounds/root/default/cap/geometry, store
  adaptive resolution (400 bands / team 256 -> frontier 2882, cache 6 pages,
  push 1025 frontier frames), explicit override preservation, explicit
  frontier_credit, construction_credit / construction_over_credit,
  working_credit / working_over_credit refusals.
* Existing `paged_construction_route_test.cpp` passes both with the wide gate
  compiled on (env off) and in a default compiles; existing
  `paged_parallel_construction_test.cpp` passes with both paged/parallel/wide
  macros (`tests/unit-paged-*.log`).
* `xsa/tests/wide_lane_accounting_gate.py` (100 MB plan-only): 16 arms /
  13 checks, `PASS wide lane accounting gate ...` (`tests/wide-lane-gate.log`,
  `tests/wide-lane-gate-evidence/summary.json`): mandatory arithmetic checks
  (`shared_lane = ceil(shared_once/pool)`, fixed = shared_lane + pipes + radix,
  marks = one thread, arena/total budget identities, floor sum, adaptive
  frontier/page/work formula), plan parity across gate on/off, explicit
  frontier/page overrides, credit/work/frontier refusals, invalid/fused
  refusals, concrete pool=team and explicit pool cap arms, and default binary
  gate-off.
* `lean/WideLaneAccounting.lean` (core Lean only, no Mathlib/sorry; axioms only
  `propext`, `Classical.choice`, `Quot.sound` for omega proofs —
  `lean/lean-build.log`, `lean/lean-axioms.log`): `wideFrontierFrames`
  max/default/root bounds, `wideShare_conserves` (`total <= pool * share`),
  `wideShare_one`/`wideShare_zero_total`, and `wideCachePages`
  max/cap/default/floor bounds.

## 8. Files

* Source: `xsa/runtime/rolling/wide_lane_accounting.hpp` (new),
  `xsa/runtime/rolling/finite_emit64.hpp`,
  `xsa/runtime/rolling/finite_route64.hpp`,
  `xsa/runtime/rolling/paged_construction_route.hpp`,
  `xsa/runtime/pfp/range_native.cpp`, `xsa/build_tools.py`, `xsa/build.rs`.
* Tests/Lean: `xsa/tests/wide_lane_accounting_test.cpp`,
  `xsa/tests/wide_lane_accounting_gate.py`, `lean/WideLaneAccounting.lean`,
  `lean/lakefile.lean`.
* Receipt: `README.md`, `commands.txt`, `source.sha256`, `identity/`,
  `matrix/` (8 arms), `plan10g/` (3 arms), `plan100g/` (arm/logs),
  `metrics/` (`matrix.{json,tsv}`, `compare-w44.{json,tsv}`,
  `plan10g.{json,tsv}`, plus plan100g metrics when present), `tests/`,
  `scripts/run_matrix.py`, `scripts/build_metrics.py`, `logs/`, `lean/`.

## 9. Remaining gaps / blockers

1. **No full 100 GB wide output gate** was run in this lane; only plan-only /
   capacity/frontier evidence (and full 100 MB / 1 GB exact pins across widths)
   exists. W37 64-wide remains the only completed full-100 GB reference;
   default activation of wide accounting remains **NO-GO**.
2. **Fused intra-range team parallelism is refused under the wide policy**
   (`kind=policy_conflict`); a future fused-wide policy must declare/pay its
   team-parallel workspace explicitly.
3. **Plan SHA varies with width** because the plan header embeds slot geometry;
   logical plan fields are width-invariant and canonical output pins are exact.
4. **No production defaults changed**; journal v4, tail-v2, 64-lane default
   geometry, and W37/W44 accepted artifacts are untouched.
