# M4: bounded capacity and lane memory

Base: main `b87145f4` (M1/M2/M3/default-route merged).  Worktree only; no push
or merge.  One public `xsa build` surface, no new flag or env gate; default
route remains PFP + boundary-fragment range-native.

## 1. Design: explicit fixed budgets, bounded lane/range memory

### Per-lane and pool budget

`Emit::RowsFloor` is the explicit per-lane budget:

```
fixed controls (view controls + stripes + bands + layouts + planner +
                pipes + radix)
+ 2 * sizeof(Slot) * slots                     # arena + sort scratch
+ team * Marks::bytes(min(m, slots))           # bounded Marks window
+ LANE_MARGIN = 8 MiB                          # explicit allocator/pipe slack
+ tile_controls(slots, team)
<= grant (min(-m or box grant, 1 GiB))
```

`RANGE_NATIVE_LANE_BUDGET` reports each term per fitted Emit;
`RANGE_NATIVE_CAPACITY` and `RANGE_NATIVE_POOL` report the fitted lane and the
whole pool (`lanes <= 16`, fixed `grant <= 1 GiB`, `total_slot_capacity =
lanes * slots`).  The default geometry is unchanged and fixed:

- `groups = clamp(n / 6.25M, 1, 512)`, clamped to Route job count;
- `lanes = min(groups, 16)`; `workers = -j` (default up to 4);
- `grant = min(-m or 3/4 box grant, 1 GiB)` per lane (pool <= 16 GiB);
- requested `target = clamp((n+1)/100, 1 MiB, 256 MiB)`; the helper clamps
  the effective target to `3/4` of preliminary slot capacity.

Slot storage is `SlotArena` (raw uninitialized `Slot[]`); `order()` writes
only a job's live `[0,d)` prefix.  Reserving a 1 GiB lane arena therefore does
not touch every page of the grant; max RSS tracks live slots, not capacity.
`RANGE_NATIVE_LANE_BUDGET` proves each lane's full budget is <= grant; no
corpus-proportional anonymous allocation remains in the default route.

### Marks: lazy and windowed (no corpus-proportional per-lane bitmap)

M3 allocated `Marks::bytes(m)` (about `m/8`) eagerly per lane (4 MB at 1 GB,
40 MB at 10 GB, ~400 MB at 100 GB).  M4 makes `Marks` lazy and windowed:

- `exact_windows` calls `begin_window(lo, hi-lo)` and allocates at most one
  slot-capacity rank window (`Marks::bytes(min(m, slots))`), fixed by the lane
  budget, not the corpus;
- small tie merges keep the 16-entry merge;
- wide ordinary ties (`>16` rows) use a k-way heap over the job's descriptor
  streams, bounded by the job's descriptor count instead of a full-rank bitmap;
- `Marks` allocates scratch only on first `add`/`begin_window`
  (`RANGE_NATIVE_MARKS_ALLOC`).  The default 100 MB and 1 GB runs had
  `exact=0` and **zero** Marks allocations; the budget still reserves the
  bounded window (e.g. 2.77 MB/lane at 1 GB).

`PFP_VIEW_SCRATCH` reports the View's unlinked file-backed columns
(ordinal/starts/position/psi/heads/stride/aligned/rmq) separately from the
input parse/vocab mappings.  `RANGE_NATIVE_POOL` and `PFP_RADIX` report the
private posting extent (`posting_extent`) and whether it is resident memfd
(`posting_ram`) or file-backed scratch.  Working disk is counted explicitly in
section 4; no corpus-sized anonymous vector or uncounted scratch is added by
M4.

### Planner cliff

`Engine` computes the preliminary slot capacity (including the bounded Marks
window and the 8 MiB margin) and clamps the effective Route target to `3/4` of
it, logging `RANGE_NATIVE_PLAN_CAPACITY action=keep|clamp`.  The requested
target ceiling is raised from 10 MiB to 256 MiB so the capacity clamp, not an
artificial 10 MiB ceiling, selects the real target on large corpora; this
removes the deep multiword Route refinement path that dense ~11-13 M-descriptor
buckets entered just above 10 MiB at 10 GB (observed in a pre-change default
10 GB attempt: `PFP_RADIX_EXTEND w=140` and ~20 word extensions).  On the
default 100 MB/1 GB/10 GB geometry `Planner::build` takes the fit-only path
(`RANGE_NATIVE_PLAN_REFINE scans=0`, `decodes = descriptors` once for coverage
accounting, no local decode).  A non-exact band that still exceeds slot
capacity is bounded by `Planner::REFINE_PASSES=2`: after two split passes along
one path it refuses deterministically with `PFP_PLAN_REFINE_REFUSED` and
numbers instead of the single-core 19-minute refinement tail.  No legacy
fallback is involved.

### Retention / lane pool capacity

The retained schedule still uses `slot_cap = plan_slots`:
fitting ranges are packed into prefix batches by cost (`rows + descriptors`,
now weighting descriptor work at 1.0 rather than 0.25); replay reuses the
retained ordered slots (`replay_order_calls=0`).  Ranges with descriptor load
`> slot_cap` are now scanned in the **same parallel lane pool** (LPT/dynamic
queue, never the control thread) and left to the parallel two-pass `run`
stage.  Before M4 the oversized branch executed `scan_local_lane` serially on
one lane in the control thread, an occupancy cliff; `RANGE_FRAG_RETAIN`
reports `retained_ranges`, `nonretained_ranges`, `oversize_batches`, `slot_cap`
and `total_slot_capacity`.

At the fixed 100 GB/512-range/16-lane/1 GiB geometry a range averages ~178 M
descriptors against ~22 M slots, so all ranges are capacity-oversized and use
this bounded parallel two-pass path; each job still fits `target` (~10.5 M
descriptors), so per-lane anonymous working memory is bounded by
`lanes * 2 * target * sizeof(Slot)` (~12.6 GB at the 16.4 M effective target)
instead of corpus-proportional.
The escape hatch is a deliberate capacity decision (more ranges or a larger
fixed lane grant), not an accidental growing structure.

## 2. Exactness / pins

M4 changed executor memory and scheduling only; it does not weaken exactness
or add a spool.  All pins preserved:

| scale | pin | bytes | how run |
|---|---|---:|---|
| 100 MB | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` | 91,598,584 | default no-flag `xsa build RAW --docs-map MAP -T ... -o ...` |
| 1 GB | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` | 846,903,896 | default no-flag `xsa build RAW --docs-map MAP -T ... -o ...` |
| 10 GB | `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7` | 7,780,454,408 | default geometry on prebuilt 10 GB columns (see §5) |

The 100 MB and 1 GB runs are ordinary default `xsa build` invocations (no
`--pfp`, no env).  `16/16` (100 MB) and `142/142` (1 GB) range contexts report
`SIDEBAND_TIME` and `text_at_calls=0`; no `rows.*`, `sideband.*`,
`*.transport` or `*.runs` files exist.  Every run has one Route build
(`RANGE_FRAG_ROUTE_BUILD builds=1`).  A 100 MB forced-oversize run (`-m 64M`)
also hit the exact pin with `retained_ranges=0 nonretained_ranges=16
oversize_batches=1`, `wires_s=7.98`, `run wall_s=10.32`, max RSS 972,836 KiB
(evidence in `oversize-100m-stages.stderr` / `oversize-100m-time.txt`; see §6).

## 3. Capacity / planner / lane counts

| scale | workers | lanes | grant/lane | preliminary slots | capacity_target | requested target | effective target | final slots | planner scans / exact |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 100 MB | 4 | 16 | 1 GiB | 22,044,259 | 16,533,194 | 1,048,576 | 1,048,576 (keep) | 19,664,352 | 0 / 0 |
| 1 GB | 4 | 16 | 1 GiB | 21,846,786 | 16,385,089 | 10,000,006 | 10,000,006 (keep) | 21,845,717 | 0 / 0 |
| 10 GB | 4 | 16 | 1 GiB | 21,846,786 | 16,385,089 | 100,000,000 | 16,385,089 (clamp) | 21,839,161 | 0 / 0 |

Fixed budgets:

| scale | arena/lane (capacity) | pool slot capacity | Marks window/lane (bound) | pool Marks bound | margin/lane | pool margin | total slot capacity |
|---|---:|---:|---:|---:|---:|---:|---:|
| 100 MB | 943,888,896 B | 314,629,632 slots | 402,632 B | 6,442,112 B | 8,388,608 B | 134,217,728 B | 15.10 GB |
| 1 GB | 1,048,594,416 B | 349,531,472 slots | 2,774,088 B | 44,385,408 B | 8,388,608 B | 134,217,728 B | 16.78 GB |
| 10 GB | 1,048,279,728 B | 349,426,576 slots | 2,773,248 B | 44,371,968 B | 8,388,608 B | 134,217,728 B | 16.77 GB |

The per-lane budget (`RANGE_NATIVE_LANE_BUDGET`) sums to <= grant:
100 MB: 1,073,741,796 / 1,073,741,824 B; 1 GB: 1,073,741,780 /
1,073,741,824 B (rounding plus per-lane tile controls).  `team * Marks`
is a conservative upper bound per Emit; each `LaneEngine` owns one lazy
`Marks` object, so actual Marks scratch is <= the logged per-lane window.

## 4. Memory and working-disk audit

### Anonymous RAM / RSS

`SlotArena` is uninitialized; live slots only.  Max RSS (GNU time, full `xsa
build` including parse/vocab, assembly and output hashing):

| scale | max RSS KiB | GiB | vs M3 |
|---|---:|---:|---|
| 100 MB | 2,995,808 | 2.86 | 16,205,936 KiB (-81.5%) |
| 1 GB | 14,216,024 | 13.56 | 20,575,796 KiB (-30.9%) |
| 10 GB | 38,861,400 | 37.05 | M3 production 165,672,364 KiB (-76.5%) |

No corpus-proportional anonymous vectors were reintroduced.  The fixed
anonymous terms are controls/metadata, per-lane slot arenas (only live prefixes
touched), bounded Marks windows (lazy; 0 allocated on these runs), and bounded
route/assembly streams.   A 2-second `/proc/<helper>/smaps_rollup` sample over the whole 10 GB helper
(`10g-smaps-summary.txt`) recorded Rss 19.61-37.21 GiB and `Anonymous`
~1.8 MiB-15.84 GiB: the lower phase is Route build, where `Pss_File` is
17.04-21.37 GiB (mapped read-only vocab/parse ~15.4 GB + unlinked View columns
7.44 GB) and
anonymous heap is almost zero; the high anonymous phase is Wires/replay's live
slot arenas, bounded by the 16-lane `total_slot_capacity` 349.4 M slots x 48 B
= 16.77 GB capacity plus sort scratch.  Full `xsa build` max RSS (GNU time)
38,861,400 KiB includes assembly and output hashing.  The legacy non-scratch `Emit::emit_arrays` budget still
conservatively prices `team*Marks::bytes(m)`; default range runs use
`RowsFloor` and the bounded window.

### File-backed scratch and working disk

Unlinked columns/scratch are counted here and reported in the helper log:

| scale | View scratch `PFP_VIEW_SCRATCH` peak | posting extent / backing | columns input | range artifacts (full/frag/wires/carries/trailer) | retained scratch files (`du`-equiv) | estimated working-disk peak |
|---|---:|---|---:|---:|---:|---:|
| 100 MB | 58,258,522 B | 114,274,896 B (resident memfd `posting_ram=114,278,400`; 0 disk) | 0.254 GB | 0.419 GB | 0.772 GB | ~0.83 GB (+114 MB memfd RAM) |
| 1 GB | 647,599,548 B | 1,136,898,744 B (unlinked file, `posting_ram=0`) | 2.460 GB | 4.144 GB | 7.453 GB | ~9.24 GB |
| 10 GB | 7,437,094,933 B | 14,028,849,416 B (unlinked file, `posting_ram=0`) | 23.599 GB | 40.236 GB | 40.236 GB | ~85.3 GB during helper (columns+view+posting+artifacts); ~48 GB assembly |

Working-disk peak formula used: `columns input + View unlinked columns + range
artifacts + posting extent (if spilled) + assembly temporary/output bytes`.
`View` columns are unlinked file mappings inside the columns directory and
freed at process exit; the posting payload is unlinked immediately after open
and remains readable through its fd; both are counted as working disk while
the session is alive.  No rows/sideband/transport/runs file exists.
The 100 GB projection (not run here, 10x the measured 10 GB figures) is
~74 GB View scratch, ~140 GB posting extent, ~236 GB columns, ~402 GB range
artifacts and ~78 GB output temp: roughly 850 GB peak working disk and many
hours, beyond this session's clean run budget.

### Occupancy and tail

`range_occupancy.py` (same script as M3) over the final stage logs:

| scale | lanes | scan active makespan / ideal / tail s | scan high-parallel active | replay makespan / ideal / tail s | replay high-parallel active | peak concurrent ranges |
|---|---:|---|---:|---|---:|---:|
| 100 MB | 16 | 8.07 / 6.94 / 1.13 | 0.8691 | 6.99 / 6.07 / 0.91 | 0.9051 | 16 |
| 1 GB | 16 | 110.92 / 93.95 / 16.97 | 0.8601 | 77.97 / 69.64 / 8.34 | 0.9183 | 16 |
| 10 GB | 16 | 1,745.93 / 1,280.22 / 465.71 | 0.7498 | 1,395.26 / 1,099.41 / 295.85 | 0.8109 | 16 |

Final-build `xsa build` wall times: 100 MB 26.36 s (M3 28.03-29.99 s), 1 GB
305.11 s (M3 328.90 s).  The 1 GB replay active high-parallel fraction improved
from 0.8705 (M3) to 0.9183 and the replay tail from 12.38 s to 8.34 s with the
`rows + d` cost hint; scan tail is 16.97 s (M3 24.03 s), high-parallel active
0.8601 (M3 0.8041).  At 100 MB replay active high-parallel fraction is 0.9051
and scan 0.8691; the 100 MB RSS dropped from 16,205,936 KiB to 2,995,808 KiB.  Host was shared (256 CPUs; 31 users):
`/proc/loadavg` was 7.98/7.48/9.09 at the 10 GB start and 10.39/14.64/16.45 at
its finish (`10g-load-start.txt`/`10g-load-end.txt`), with short peaks to ~33
when measurement jobs overlapped; M3's 10 GB production confirmation recorded
17.2-23.8.

`RANGE_FRAG_RETAIN` records retained/non-retained counts and batch counts:
100 MB: `ranges=16 lanes=16 batches=1 oversize_batches=0 retained=16
nonretained=0`; 1 GB: `ranges=142 lanes=16 batches=3 oversize_batches=0
retained=142 nonretained=0`; 10 GB: `ranges=512 lanes=16 batches=25
oversize_batches=1 retained_ranges=393 nonretained_ranges=119 replayed=393
replay_rows=6,514,641,460 replay_order_calls=0`; oversize two-pass `RANGE_FRAG_RUN
ranges=119 lanes=16 rows=3,485,358,540 order_calls=371 order_desc=3,184,828,557
wall_s=555.52` (see §5).

## 5. 10 GB default-geometry measurement

Full default geometry (`groups=512`, `lanes=16`, `workers=-j4`, `grant=1 GiB`,
request target `100,000,000` -> effective clamp `16,385,089`), run on the
prebuilt 10 GB columns with the ordinary helper route:

```
xsa build --pfp pf-10gb.txt --docs-map pilemap100 \
  --range-native-internal <prebuilt 10gb columns> \
  --range-native-work /tmp/m4c-10g --range-native-fragments \
  --range-native-groups 512 --range-native-workers 4 \
  --range-native-expand-lanes 16 --range-native-target 100000000 \
  --range-native-grant 1073741824 --range-native-cap 1073741824 \
  --expected-sha 5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7 \
  --expected-size 7780454408 -o /tmp/m4c-10g-index
```

Result (`rc=0`, `RANGE_FRAG_DONE`; `10g-time.txt`, `10g-stdout.txt`,
`10g-stages.stderr`):

- **Exact pin**: `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`,
  **7,780,454,408 B**, external `cmp_rc=0` against the M3 production index.
  `RANGE_FRAG_DONE ... ranges=512`.
- 512/512 contexts `SIDEBAND_TIME` + `text_at_calls=0`; no rows/sideband/
  transport/runs files; one Route build (`RANGE_FRAG_ROUTE_BUILD builds=1
  wall_s=1793.542526 cpu_s=5983.062315 maxrss_kib=22390480`); zero Marks
  allocations.
- Capacity: `RANGE_NATIVE_PLAN_CAPACITY workers=4 descriptors=9129290112
  grant=1073741824 slots=21846786 requested_target=100000000
  capacity_target=16385089 target=16385089 action=clamp`;
  `RANGE_NATIVE_CAPACITY slots=21839161 arena_bytes=1048279728
  marks_window_bytes=2773248 margin_bytes=8388608 posting_extent=14028849416
  posting_ram=0`; `RANGE_NATIVE_PLAN_REFINE jobs=1007 scans=0 exact=0
  decodes=9129290112 local_passes=1`; `RANGE_NATIVE_POOL lanes=16
  slot_cap=21839161 total_slot_capacity=349426576 total_arena_bytes=16772475648
  marks_window_bytes_per_lane=2773248 margin_bytes_per_lane=8388608
  posting_extent=14028849416`.  PlanJobs local refinement is zero; Route
  refinement is parallel (`PFP_RADIX w=89 buckets=69000 ranges=1007
  max_bucket=16345440 depth_passes=88 census_s=720.630415`).
- Walls: full **1:28:08 (5288.43 s)**, helper 5054.345 s (Route 1793.54 s,
  Wires+retained replay `wires_s=2593.76`, oversize `run wall_s=555.52`),
  assembly `assemble_wall_s=119.58 hash_wall_s=5.80`; user 46,477.38 s + sys
  2,435.46 s = 9.25 avg cores = 57.8% of 16 lanes.  Host load average
  7.98 -> 10.39 (shared 256-CPU host).
- Retention: 393 ranges retained (`replay_order_calls=0`,
  `replay_rows=6,514,641,460`), 119 capacity-oversized ranges pre-scanned in
  the parallel lane pool and replayed by parallel two-pass `run` (`order_calls=
  371`, `order_desc=3,184,828,557`, 555.52 s); 25 retained batches +
  `oversize_batches=1`.  Total order descriptors = 12,297,738,669 (vs M3
  production 9,129,290,112) and rows expanded = 20,000,000,000 (two exact
  expansions, as in M3).
- Max RSS **38,861,400 KiB (37.05 GiB)** vs M3 production 165,672,364 KiB
  (158 GiB) with 32 lanes x 4 GiB; fixed capacity 16.77 GB pool.  Sampled
  anonymous peak 15.84 GiB, `Pss_File` peak 21.37 GiB.
- Working disk: range artifacts 40.236 GB (full 31.452, fragments 7.500,
  carries 0.690, trailer 0.369, wires 0.225), View unlinked scratch 7.437 GB,
  posting extent 14.029 GB unlinked, columns input 23.599 GB, output temp
  7.780 GB; peak ~85.3 GB during the helper, ~48 GB during assembly.
- Occupancy: scan 24 phases, active makespan 1,745.93 s / ideal 1,280.22 s /
  tail 465.71 s, high-parallel active fraction 0.7498; replay 25 phases,
  active makespan 1,395.26 s / ideal 1,099.41 s / tail 295.85 s, high-parallel
  active fraction 0.8109; peak concurrent ranges 16.  (M3 production was
  32 lanes, 4 GiB grant, 50 M target; not a same-geometry speed comparison.)

## 6. Tests / commands run

- `cargo build --release` (worktree), release bundle; `range_fragment
  selftest /tmp/m4-selftest2` -> `BOUNDARY_SELFTEST_PASS` + `RANGE_NATIVE_SELF`.
- `python3 -B xsa/tests/pfp_rows.py <bundle>` -> PASS (updated expected
  `PFP_ROWS_FLOOR` fields `marks_window` + `margin`).
- `python3 xsa/tests/range_fragment.py xsa/target/release/xsa --groups 16
  --workers 16 --lanes 16 --timeout 300 --resume-timeout 180 --work ...
  --evidence ...` -> PASS exact 100 MB pin, 28 refusal checks, 16/16
  `text_at_calls=0`, one Route build, no rows/sideband/transport/runs; resume
  rewrote nothing.  The same gate at `--groups 64` -> PASS exact pin, 64/64
  contexts `text_at_calls=0`, retained=64/0 (`range-fragment-64-groups-test.txt`);
  the 10 GB default run gives 512/512 contexts `text_at_calls=0` (§5).
- `python3 xsa/tests/build_pfp.py xsa/target/release/xsa` -> PASS (default and
  `--pfp`, determinism, resume/adoption, refusals, query/document boundaries).
- `python3 xsa/tests/range_fragment_cancel.py xsa/target/release/xsa --timeout
  180` -> PASS (`contexts_seen=4 writers_seen=4 xsa_rc=1`, no survivors).
- Forced-oversize 100 MB (`-m 64M`) -> exact pin; `RANGE_NATIVE_PLAN_CAPACITY
  requested_target=1048576 capacity_target=833671 target=833671 action=clamp`;
  `RANGE_NATIVE_PLAN_REFINE scans=0`; `RANGE_FRAG_RETAIN retained=0
  nonretained=16 oversize_batches=1`; parallel Wires + parallel two-pass run;
  no serial fallback.  Evidence: `oversize-100m-stages.stderr`.
- Final-build default 100 MB (`/tmp/m4e-100m`, 26.36 s, max RSS 2,995,808 KiB),
  1 GB (`/tmp/m4e-1g`, 305.11 s, max RSS 14,216,024 KiB) and 10 GB
  (`/tmp/m4c-10g`, 1:28:08, max RSS 38,861,400 KiB) exact pins; 10 GB default
  geometry detail in §5.
- Logs and summaries in this directory: `100m-stages.stderr`,
  `1g-stages.stderr`, `10g-stages.stderr`, `10g-time.txt`, `10g-stdout.txt`,
  `10g-occupancy.json`, `10g-smaps-summary.txt`, `10g-scratch-audit.txt`,
  `oversize-100m-stages.stderr`, `oversize-100m-time.txt`, `100m-time.txt`,
  `1g-time.txt`,
  `100m-occupancy.json`, `1g-occupancy.json`, `scratch-audit.txt`,
  `metrics.tsv`, and the test transcripts (`selftest.stderr.txt`,
  `range-fragment-test.txt`, `build-pfp-test.txt`,
  `range-fragment-cancel.txt`, `pfp-rows-test.txt`).

## 7. Remaining risks / capacity boundaries

- **Retention vs fixed memory is an architectural trade-off.** With the fixed
  512-range/16-lane/1 GiB default geometry and a fixed lane arena, a range's
  descriptor load grows with corpus size; at 100 GB (and beyond) ranges exceed
  one lane arena, so single-sort retention is not possible without more
  ranges, a larger fixed lane grant, or a descriptor spool (forbidden).  M4
  makes that boundary explicit and keeps the fallback parallel and bounded
  (two-pass exact), rather than a serial control-thread tail.  If the Pile
  gate requires single-sort retention at fixed memory, the next decision is a
  range-count cap/policy (costing journal/artifact work) or multi-lane slot
  distribution, not an accidental corpus-proportional increase.
- Full 10 GB default-geometry exact run completed (1:28:08, 37.05 GiB RSS,
  exact pin `5f133df3...`).  The fixed 512-range geometry at 10 GB puts 119/512
  ranges above one lane arena (393 retained, 25 batches, oversize two-pass
  run 555.52 s); this is the explicit capacity boundary, not a memory cliff.
  The 100 GB exact gate was not run (hours and ~0.9 TB working disk); its
  projection is formula-based and flagged not measured.  At default `-j4` the
  10 GB Route build alone took 1,793.5 s (depth-89 dense prefix), so M5's
  occupancy series should use explicit worker/lane counts as in M3.
- `Planner::REFINE_PASSES=2` refusal is a guard for manual targets/over-target
  bands; default/clamped runs take the fit-only path (`scans=0`).  It has not
  been exercised by a default run; a deliberately over-large target should be
  tested in a fixture if that path becomes a supported mode.
- `Marks` slice-lab paths (`SliceRunIndex`, slice_cuts) still use the lazy
  global bitmap when explicitly exercised; the default fast-edge session does
  not call them.  A lab run at 100 GB that selects non-fast boundaries would
  still allocate `Marks::bytes(m)` on first slice use.
- Host was shared during measurements; wall times include host load variance.
