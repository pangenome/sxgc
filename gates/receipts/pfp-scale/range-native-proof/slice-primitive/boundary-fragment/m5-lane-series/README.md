# M5: clean lane-count occupancy series, default worker/lane geometry, 100 GB gate

Base: main `2e22712b` (M1-M4 merged; default PFP range-native route active).
Worktree only; no push/merge. One public `xsa build` surface; no new flag or
env gate; no rows/sideband/transport/runs spool; no Tier-2, `/home/erikg/emender`
or Architecture-B token_view file touched.

## 0. Host, affinity, and occupancy definitions

- Host: AMD EPYC 7713, 256 CPUs (2 sockets, SMT), 1.0 TiB RAM, 8 GiB swap,
  shared (31 users). Every timed command in this receipt was pinned to CPUs
  0-63 (`taskset -c 0-63`) - 64 distinct physical cores on node 0 (the SMT
  siblings are CPUs 128-191) - and run sequentially with no other M5 heavy job
  in flight. `/proc/loadavg` before/after each point is recorded in its
  `load-start.txt`/`load-end.txt`; other host work remained (load 5-32 during
  the series and 20-70 during the 10/100 GB points), so all wall numbers are
  upper bounds. `range_occupancy.py` (same script as M3/M4) parses the helper
  stage log.
- `L` is the **configured** range lane count (explicit internal
  `--range-native-expand-lanes L`; default geometry after this change:
  `lanes = min(groups, workers, min(CPUs, 64))`). `L_effective = min(L, ranges)`
  is reported separately where the executor clamps lanes to the number of
  ranges (100 MB default has 16 ranges, so L=32/64 is capped to 16).
- `CPU` = GNU `time -v` user+sys seconds over the whole process tree (driver,
  helper session, chi/context children, assembly, hashing); `wall` = GNU time
  elapsed for the timed command.
- `occupancy = CPU / (wall * L)`; `avg cores = CPU / wall`.
- **High-parallel fraction and serial tail** (`range_occupancy.py`): the
  helper logs per-range `RANGE_FRAG_SCAN` (first range scan/Wires pass) and
  `RANGE_FRAG_RANGE` (retained replay or two-pass `run`). Within each
  contiguous active phase: `makespan = max(end) - min(start)`,
  `ideal lane wall = sum(range_wall) / L_effective`,
  `serial tail = makespan - ideal lane wall`, and
  `high-parallel fraction = fraction of makespan with >= L_effective/2 ranges
  running`; `high_parallel_fraction_active` is the makespan-weighted phase
  value. These phases exclude Route build, boundary plan, journal/fold and
  assembly; those are the additional serial tails visible as `wall` minus the
  named phases.
- **Max RSS** is GNU time `Maximum resident set size` over the waited process
  tree (one process maximum, not a sum of children). **Working disk** is the
  sum of columns input + peak View scratch (`PFP_VIEW_SCRATCH`) + posting
  extent (`RANGE_NATIVE_POOL posting_extent`, unless `posting_ram` holds a
  memfd) + retained range artifacts (`du` of WORK/range-fragment) + output
  bytes (index). For the 100 GB point, a 15 s `/proc/<helper>/smaps_rollup`
  sample reports `Pss_Anon` separately from `Pss_File`.
- All commands ran the release build. Every series/gate point verified its
  exact public pin before rename; every run had one Route build
  (`RANGE_FRAG_ROUTE_BUILD builds=1`), every range context reported
  `SIDEBAND_TIME` + `text_at_calls=0`, and `find WORK` found zero
  `rows.*`/`sideband.*`/`*.transport`/`*.runs` files.

## 1. Clean lane-count occupancy series

### Geometry used for the series (explicit, fixed per scale)

Range-native internal column mode (`xsa build --pfp ... --range-native-internal
COLUMNS --range-native-groups G --range-native-workers L --range-native-expand-lanes L
--range-native-target T --range-native-grant 1073741824 --range-native-cap 1073741824`)
on fresh work dirs, exact prebuilt columns for the same fixed raw/map, and the
exact pin/size expected. Every point uses `workers = L`, `lanes = L`,
`grant = 1 GiB/lane` (M4 bounded budget), and the default requested `target` for
its scale:

| scale | raw | groups requested | target requested | pin | bytes |
|---|---|---|---:|---|---:|
| 100 MB | real-v10-map100 `raw` (100,000,503 B) | 16 (default) and 64 (extended lane check) | 1,048,576 | `ee8d83b1...` | 91,598,584 |
| 1 GB | rolling-build-1g `in/raw` (1,000,000,665 B) | 160 (helper clamps to 142 jobs) | 10,000,006 | `5aa10bac...` | 846,903,896 |
| 10 GB | `pf-10gb.txt` (10,000,000,000 B) | 512 | 100,000,000 (capacity clamp 13,682,832) | `5f133df3...` | 7,780,454,408 |

`groups=64` at 100 MB is an explicit extension so L=32/64 have enough ranges;
the default 100 MB geometry is `groups=16` and is reported alongside it. The
M4 default reference is `workers=4, lanes=16` (`100m-g16-w4-L16`,
`1g-w4-L16`; M4's published 10 GB reference is cited in section 1.4). The full
no-flag `xsa build` 100 MB and 1 GB pins are in `full/`.

### 1.1 100 MB series (internal column mode, exact pin)

| run | g | w | L conf/eff | ranges | retained/nonret | wall s | CPU s | cores | occ CPU/(wall*L) | max RSS GiB | route s | Wires s | run s | scan HP / tail s | replay HP / tail s | load start -> end |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| M4 default g16 w4 L16 | 16 | 4 | 16/16 | 16 | 16/0 | 21.67 | 228.5 | 10.54 | 0.659 | 2.88 | 3.93 | 14.13 | - | 0.895 / 0.9 | 0.884 / 0.9 | 7.32 -> 9.12 |
| g16 w8 L8 | 16 | 8 | 8/8 | 16 | 16/0 | 33.56 | 229.6 | 6.84 | 0.855 | 2.65 | 2.82 | 26.90 | - | 0.935 / 1.0 | 0.922 / 1.2 | 9.19 -> 9.97 |
| g16 w16 L16 | 16 | 16 | 16/16 | 16 | 16/0 | 19.44 | 232.8 | 11.98 | 0.749 | 2.87 | 1.80 | 14.02 | - | 0.910 / 0.8 | 0.883 / 0.9 | 9.97 -> 11.78 |
| g16 w32 L32 (eff 16) | 16 | 32 | 32/16 | 16 | 16/0 | 18.83 | 237.0 | 12.58 | 0.393 | 2.87 | 1.36 | 14.10 | - | 0.891 / 0.9 | 0.864 / 0.9 | 11.78 -> 12.10 |
| g16 w64 L64 (eff 16) | 16 | 64 | 64/16 | 16 | 16/0 | 18.34 | 254.8 | 13.89 | 0.217 | 2.85 | 1.14 | 13.85 | - | 0.911 / 0.7 | 0.882 / 0.9 | 12.10 -> 13.20 |
| g64 w8 L8 | 64 | 8 | 8/8 | 64 | 64/0 | 33.63 | 238.7 | 7.10 | 0.887 | 2.63 | 2.71 | 26.99 | - | 0.893 / 1.5 | 0.967 / 0.5 | 13.20 -> 11.75 |
| g64 w16 L16 | 64 | 16 | 16/16 | 64 | 64/0 | 19.94 | 240.8 | 12.08 | 0.755 | 2.86 | 1.91 | 14.33 | - | 0.858 / 1.1 | 0.877 / 0.8 | 11.75 -> 13.17 |
| g64 w32 L32 | 64 | 32 | 32/32 | 64 | 64/0 | 12.51 | 250.2 | 20.00 | 0.625 | 3.34 | 1.32 | 7.61 | - | 0.882 / 0.5 | 0.816 / 0.7 | 13.17 -> 15.97 |
| g64 w64 L64 | 64 | 64 | 64/64 | 64 | 64/0 | 10.27 | 263.2 | 25.63 | 0.401 | 4.10 | 0.91 | 5.80 | - | 0.566 / 1.5 | 0.658 / 0.9 | 15.97 -> 19.24 |
| full no-flag default (g16 w16 L16) | 16 | 16 | 16/16 | 16 | 16/0 | 18.21 | 195.6 | 10.74 | 0.671 | 2.86 | 1.70 | 11.56 | - | 0.856 / 0.9 | 0.873 / 0.7 | 7.52 -> 9.18 |

Interpretation:

- With the default 16 ranges, L>16 is inert for range concurrency
  (`L_effective=16`); the remaining gain from w32/w64 is Route build
  (`3.93 -> 1.14 s`), and the occupancy denominator at configured L overstates
  the pool the work can use.
- With 64 ranges, lane scaling is clean: wall 33.63 -> 19.94 -> 12.51 -> 10.27 s
  for L=8/16/32/64 (3.28x from L=8 to L=64); scan+replay high-parallel active
  fractions are 0.88/0.82 at L=32 and 0.57/0.66 at L=64 as the fixed serial
  Route/plan/assembly/journal tail becomes ~half the 10 s wall. Max RSS rises
  only 2.63 -> 4.10 GiB across L=8..64 (live uninitialized slots, not the 56 GB
  capacity pool).

### 1.2 1 GB series (internal column mode, exact pin)

| run | g | w | L conf/eff | ranges | retained/nonret | wall s | CPU s | cores | occ CPU/(wall*L) | max RSS GiB | route s | Wires s | run s | scan HP / tail s | replay HP / tail s | load start -> end |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| M4 default w4 L16 | 160 | 4 | 16/16 | 142 | 142/0 | 224.81 | 2445.2 | 10.88 | 0.680 | 13.63 | 41.70 | 150.36 | - | 0.781 / 18.8 | 0.912 / 6.3 | 16.98 -> 16.25 |
| w8 L8 | 160 | 8 | 8/8 | 142 | 142/0 | 358.14 | 2379.3 | 6.64 | 0.830 | 8.17 | 29.05 | 294.49 | - | 0.830 / 33.3 | 0.904 / 20.5 | 16.25 -> 9.50 |
| w16 L16 | 160 | 16 | 16/16 | 142 | 142/0 | 216.05 | 2489.9 | 11.52 | 0.720 | 13.49 | 19.20 | 164.39 | - | 0.715 / 25.3 | 0.789 / 13.9 | 9.50 -> 14.69 |
| w32 L32 | 160 | 32 | 32/32 | 142 | 142/0 | 130.89 | 2560.7 | 19.56 | 0.611 | 23.74 | 13.25 | 86.60 | - | 0.669 / 17.6 | 0.856 / 4.6 | 14.69 -> 23.72 |
| w64 L64 | 160 | 64 | 64/64 | 142 | 142/0 | 90.00 | 2833.4 | 31.48 | 0.492 | 38.24 | 9.17 | 49.57 | - | 0.706 / 8.9 | 0.780 / 4.9 | 23.72 -> 30.42 |
| full no-flag default (w64 L64) | 160 | 64 | 64/64 | 142 | 142/0 | 106.45 | 2886.6 | 27.12 | 0.424 | 38.24 | 9.16 | 51.72 | - | 0.681 / 10.3 | 0.767 / 5.2 | 8.84 -> 24.93 |

Interpretation:

- L=64 is 2.50x faster than the M4 default reference (`w4/L16`, 224.81 s ->
  90.00 s) and 2.40x faster than `w16/L16` (216.05 s). L=8 is 1.66x slower than
  L=16; the scaling is monotone through 32 and 64.
- Occupancy vs configured L falls (0.83 at L=8 -> 0.49 at L=64) because the
  fixed Route/plan/assembly/journal tails and lane-batch/context coupling do
  not scale with lanes; `avg cores` still rises 6.64 -> 31.48. The
  high-parallel active fraction at L=64 is 0.71 (scan) / 0.78 (replay), with a
  8.9 s scan tail and 4.9 s replay tail above the ideal lane wall.
- The pool capacity for L=64 is 56.0 GB (`RANGE_NATIVE_POOL total_arena_bytes`
  = 64 x 875,078,736 B) + 0.15 GB marks + 0.54 GB margin; actual max RSS is
  38.24 GiB because slot storage is uninitialized until filled. Per-lane budget
  invariant `RANGE_NATIVE_LANE_BUDGET bytes <= grant (1 GiB)` holds at every L
  (`slot_cap` falls from 21.85 M at w4 to 18.23 M at w64 because `RowsFloor`
  charges `workers x Marks::window`, `workers x radix` and `workers x pipes`
  inside the same 1 GiB lane grant).
- At L=64 the 142 ranges fit in **one** retained batch
  (`RANGE_FRAG_RETAIN batches=1 retained=142 nonretained=0`), removing the
  multi-batch barrier that cost 3-4 batches at L=8/16/32.

### 1.3 Working disk and memory (series components)

| scale / run | columns input | View scratch peak | posting extent (disk / memfd) | retained artifacts (`du`) | output (tmp) | estimated peak working disk |
|---|---:|---:|---:|---:|---:|---:|
| 100 MB g16 w4-L16 (M4 default) | 0.254 GB | 0.058 GB | 0 / 0.114 GB memfd | 0.428 GB | 0.092 GB | 0.83 GB (+0.114 GB memfd) |
| 100 MB g64 w64-L64 | 0.254 GB | 0.058 GB | 0 / 0.113 GB memfd | 0.474 GB | 0.092 GB | 0.88 GB (+0.113 GB memfd) |
| 1 GB w4-L16 (M4 default) | 2.460 GB | 0.648 GB | 1.137 GB | 4.150 GB | 0.847 GB | 9.24 GB |
| 1 GB w64-L64 | 2.460 GB | 0.648 GB | 1.123 GB | 4.150 GB | 0.847 GB | 9.23 GB |
| 10 GB w64-L64 | 23.599 GB | 7.437 GB | 14.174 GB | 40.258 GB | 7.780 GB | 93.25 GB |

Columns input is the fixed column directory; View scratch is unlinked
file-backed (`PFP_VIEW_SCRATCH peak_bytes`); posting extent is file-backed
except at 100 MB where it is a resident memfd (`posting_ram`) and therefore not
disk. Artifacts are `du -sm WORK` after completion. Output is the index size,
written to a temp then renamed. Peak working disk does not include the raw
input read-only mapping. All series points fit under ~9.2 GB working disk at
1 GB and ~93 GB at 10 GB.

### 1.4 10 GB default-geometry point and M3/M4 comparison

The same lane series at 10 GB was run at the selected large-corpus geometry
(`groups=512, workers=64, lanes=64, target=100,000,000 clamped to 13,682,832,
grant=1 GiB/lane`) on the prebuilt 10 GB columns, exact pin `5f133df3...`:

| run | g | w | L conf/eff | ranges | retained/nonret | wall s | CPU s | cores | occ CPU/(wall*L) | max RSS GiB | route s | Wires s | run s | scan HP / tail s | replay HP / tail s | load start -> end |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 10 GB w64 L64 default geometry | 512 | 64 | 64/64 | 512 | 280/232 | 1268.37 | 45364.3 | 35.77 | 0.559 | 67.27 | 242.09 | 532.62 | 254.26 | 0.677 / 125.1 | 0.726 / 105.3 | 23.82 -> 26.34 |

- **vs M4 default (w4/L16, 1 GiB):** M4 measured 5,288.43 s (1:28:08), 9.25
  avg cores (57.8% of 16), max RSS 37.05 GiB, Route 1,793.54 s, Wires
  2,593.76 s + oversize run 555.52 s. The new geometry is **1,268.37 s (21:08),
  4.17x faster**, with Route 242.09 s (7.4x shorter) and Wires+run 786.89 s
  (4.0x shorter), at 67.27 GiB max RSS (still bounded by the 53 GiB arena
  policy + file-backed route/view scratch).
- **vs M3 production (w32/L32, 4 GiB grant, 50M target):** M3 measured
  2,114.32 s (35:14), 20.52 avg cores (64.1%), max RSS 165.7 GiB, Route
  242.22 s, Wires 1,519.50 s. The new fixed-budget geometry is **1.67x faster**
  with **2.46x lower max RSS** (67.27 vs 165.7 GiB), using the M4 1 GiB/lane
  budget rather than M3's 4 GiB/lane (128 GiB pool). Total CPU is 45,364 s vs
  M4's 48,913 s (-7.3%) despite the extra two-pass descriptors.
- Trade-off: L=64 with 1 GiB shrinks `slot_cap` to 18.13 M, so 232/512 ranges
  are capacity-oversized (vs 119 at M4's 21.84 M) and use the parallel
  two-pass `run` path; total order descriptors rise to 14.39 B (9.13 B pass 1
  + 5.26 B run) vs M4's 12.30 B. The 64-lane pool and 4x shorter Route make
  the wall 4.17x shorter; no descriptor spool is created.
- The 10 GB point reaches exact pin with 512/512 contexts `text_at_calls=0`
  and zero spool files. A full four-point L=8/16/32/64 ladder at 10 GB was not
  run (each point is 20-90 min and the 100 GB gate is the priority); the clean
  full ladder is measured at 100 MB and 1 GB, and the selected 10 GB point is
  exact.

## 2. Default geometry decision (implemented, no new flag/env gate)

Changed `xsa/src/build_pfp.rs::range_fragment_geometry`:

- `RANGE_FRAGMENT_MAX_LANES` 16 -> **64**.
- Without an explicit `-j`, the range-native worker team and lane pool scale
  with corpus size and CPU affinity:
  `workers = clamp(max(4, groups), 1, min(affinity, 64))`,
  `lanes = min(groups, workers, min(affinity, 64))`.
  On this host: 100 MB (groups 16) -> workers=lanes=16; 1 GB (groups 160,
  clamped to 142 jobs) -> 64/64; 10 GB+ (groups 512) -> 64/64. A tiny corpus
  (groups=1) keeps workers=4 and lanes=1.
- An explicit `-j N` sets the range-native worker team **and** lane width
  together: `workers = N`, `lanes = min(groups, N, min(affinity, 64))`. This
  makes the lane series reproducible by ordinary `-j` and prevents `-j 4` from
  silently spawning 64 lanes.
- `grant = min(-m or three quarters of box grant, 1 GiB)` per lane is
  unchanged (M4 fixed per-lane budget); the pool is explicitly
  `lanes * grant <= 64 GiB`, bounded by policy and not corpus-proportional.
  `groups` and `target` formulas are unchanged.
- Front parse/rank/vocab defaults were not changed (they still use `-j` default
  up to 4); the range-native worker team is what this geometry selects.
- Added a unit test `range_fragment_geometry_scales_with_corpus_and_affinity`
  covering 100 MB, 1 GB, 10 GB, 100 GB, tiny, affinity 8, and explicit `-j`.

Full no-flag default pins after the change (fresh work, no `-j`, ordinary
`xsa build RAW --docs-map MAP -T WORK -o OUT`; front stages + range-native):

| run | geometry (g/w/L) | target req -> eff | wall s | CPU s | avg cores | occ CPU/(wall*L) | max RSS GiB | route s | Wires s | scan HP / tail s | replay HP / tail s | load start -> end |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| full no-flag 100 MB | 16/16/16 | 1048576 -> 1048576 (keep) | 18.21 | 195.6 | 10.74 | 0.671 | 2.86 | 1.70 | 11.56 | 0.856 / 0.9 | 0.873 / 0.7 | 7.52 -> 9.18 |
| full no-flag 1 GB | 160/64/64 | 10000006 -> 10000006 (keep) | 106.45 | 2886.6 | 27.12 | 0.424 | 38.24 | 9.16 | 51.72 | 0.681 / 10.3 | 0.767 / 5.2 | 8.84 -> 24.93 |

The 100 MB full run is 18.21 s (M4 26.36 s) at 2.86 GiB RSS; the 1 GB full run
is 106.45 s (M4 305.11 s, 2.87x faster) at 38.24 GiB RSS. Both exact pins, one
Route build, all contexts `text_at_calls=0`, no spool files.

## 3. 100 GB exact gate

**Status: exact gate running in detached process; checkpoint saved for the parent.**

Asset state and exact command are in `100g/assets-100g.txt` and
`100g/vocab-100g/`. The accepted 100 GB assets are:

- raw `/mnt/nvme2n1/erikg/pile-head100.txt` 100,000,000,000 B; map
  `/mnt/nvme2n1/erikg/pilemap100` (`seps.bin` 66,494,092 B, 16,119,767 docs);
  certified container `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/pile100-mw-040622/index.sxi2`
  69,146,841,904 B, pin `312958d1...`.
- Saved 100 GB parse columns at
  `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/pile100-c4-232428/scratch/.xsa-pfp-9664dd677c7f5b31/columns`
  (`parse.u64` 25,450,675,904; `phrases.ref` 49,501,774,200; `inverse`
  25,450,675,904; `histogram` 2,048). These 2026-12 columns had **no `vocab`**;
  a fresh column dir `/mnt/nvme2n1/erikg/m5-100g/columns` hardlinks those four
  and generated `vocab` 117,967,420,633 B with `pfp_parse vocab-buckets raw
  columns 214748364800` (12:58.35 wall, user 519.04 s + sys 228.83 s, max RSS
  192,653,360 KiB, `PFP_VOCAB_BUCKETS k=2062573925 fragments=2062573925 ...`;
  see `100g/vocab-100g/`). No disk/memory asset blocker: `/mnt/nvme1n1` 8.0T
  free for fresh work, `/mnt/nvme2n1` 4.8T free, 814 GiB available RAM.

Exact command (same as the new default geometry for n=100,000,000,000:
groups=512, workers=64, lanes=64, target=100,000,000 -> capacity clamp
13,682,832, grant/cap 1 GiB/lane; fresh work on `/mnt/nvme1n1`):

```
taskset -c 0-63 /usr/bin/time -v -o /mnt/nvme1n1/erikg/m5/100g-w64-L64/time.txt \
  xsa/target/release/xsa build --pfp /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  --range-native-internal /mnt/nvme2n1/erikg/m5-100g/columns \
  --range-native-work /mnt/nvme1n1/erikg/m5/100g-w64-L64/work \
  --range-native-fragments --range-native-groups 512 \
  --range-native-workers 64 --range-native-expand-lanes 64 \
  --range-native-target 100000000 \
  --range-native-grant 1073741824 --range-native-cap 1073741824 \
  --expected-sha 312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542 \
  --expected-size 69146841904 \
  -o /mnt/nvme1n1/erikg/m5/100g-w64-L64/out/index
```

Run state at checkpoint (2026-12-17 10:05 UTC): helper PID 136824 running since
07:41 UTC; driver PID 135000; driver input hashing (raw + columns) finished at
07:41. `PFP_VIEW_SCRATCH scratch_bytes=74,363,693,677 peak_bytes=74,363,693,677`
(logged at ~08:19 UTC; the serial `from_parse` loops took ~37 min on one core
before the parallel aligned-LCP phase). `RANGE_NATIVE_PLAN_CAPACITY
workers=64 descriptors=84,966,237,833 grant=1073741824 slots=18243776
requested_target=100000000 capacity_target=13682832 target=13682832
action=clamp`. Route build is still running at checkpoint: cumulative rchar
~800 GB, cumulative posting writes ~2.0 TB (nvme1n1 has 8.0T free), helper RSS
~171 GB (smaps `Pss_Anon` ~64 MB, `Pss_File` ~171 GB; `100g/smaps-summary.txt`
sampler running). **No disk or memory refusal so far.** The fixed 1 GiB/lane
slot-capacity clamp forces a very deep multiword Route refinement at 100 GB:
`PFP_RADIX_EXTEND w>=616` digits observed (versus w=109 at 10 GB); `Route` is
the current long pole. Log paths:
`/mnt/nvme1n1/erikg/m5/100g-w64-L64/work/range-fragment/logs/stages.stderr`,
`.../stderr.txt`, `.../evidence/smaps-summary.txt`. Completion is being
monitored; parent may also monitor PID 136824 / driver 135000. On completion:
verify external `sha256sum`, `cmp` against
`/mnt/nvme2n1/erikg/TAPEREADER/sandbox/pile100-mw-040622/index.sxi2`, 512/512
contexts `text_at_calls=0`, zero spool files, one Route build, and update this
section with wall/CPU/occupancy/RSS/working-disk/load; no acceptance is claimed
until then.

### Final 100 GB result

The detached gate completed normally on 2026-12-17 13:26 UTC:

- `rc=0`; output **69,146,841,904 B**, SHA-256
  **312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542**;
  external **`cmp_rc=0`** against the certified reference container.
- GNU time wall **5:49:43 (20,983 s)**; user 748,531.54 s + sys 34,429.39 s
  = 37.31 avg cores (**58.3% of L64**); max RSS **255,066,504 KiB (~243 GiB)**;
  512/512 context logs `text_at_calls=0`; one Route build; no
  rows/sideband/transport/runs files.
- Helper `RANGE_NATIVE_SELF`: wall 19,182.51 s, user 702,305.73 s + sys
  28,138.84 s (38.08 avg cores), max RSS 255,066,504 KiB, 604,269,039,616
  bytes read / 2,362,648,387,584 bytes written cumulative; Route+View
  `RANGE_FRAG_ROUTE_BUILD` 8,555.62 s at 20.19 cores; Wires 4,559.52 s; replay
  `RANGE_FRAG_RUN` 5,920.91 s (512 ranges, 64 lanes, all non-retained at
  1 GiB/lane, `order_calls=12,372`, `order_desc=84,966,237,833`,
  `expand_rows=100,000,000,000`, `replay_order_calls=0` not applicable since
  run replay ordered all); fold trailer 2,305,821,176 B; assembly helper
  830.07 s (ingest 405.12, chi generate 205.33/count 63.75/encode 101.56,
  m13 29.31, finish 3.98), post-assembly hash 53.06 s; 512 group records
  hashed/recorded sequentially after helper exit (serial tail).
- 100 GB gate timing is contended/shared-host upper bound; see
  `100g/final/time.txt`, `stages.stderr`, `assemble.stderr`, `cmp.txt`,
  `spool-files.txt`, `contexts.txt`.

## 4. Tests and pins

- Release build: `cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa`
  -> BUILD_RC=0 (new bundle `b05b0b488cca...`; stage binaries identical to
  the pre-change build: `range_fragment` `fe352ab8...`, `range_native`
  `d89a7542...`, `xsa_finish` `e0ad0017...`, `pfp_parse` `9e9f27fb...`).
- Unit tests: `cargo test --release --locked --manifest-path xsa/Cargo.toml -p xsa receipt_tests`
  -> 2 passed (including `range_fragment_geometry_scales_with_corpus_and_affinity`).
- `range_fragment selftest` (bundle binary, fresh dir): PASS
  `BOUNDARY_SELFTEST_PASS cases=2 fragments=237 open_ranges=231
  zero_run_ranges=174 split_blocks=7 max_ranges_per_block=18`, wall 0.09 s.
- `python3 xsa/tests/range_fragment.py xsa/target/release/xsa --groups 16
  --workers 16 --lanes 16 --timeout 300 --resume-timeout 180` -> PASS, exact
  100 MB pin, 28/28 refusal checks named `range-fragment`, resume rewrote
  nothing, 16/16 contexts `text_at_calls=0`, 1 Route build, no spool files
  (34.34 s; evidence in `tests/range-fragment-16-evidence/`). Same gate at
  `--groups 64 --workers 64 --lanes 64` -> PASS, 64/64 contexts, 28/28
  refusals, 26.33 s (evidence `tests/range-fragment-64-evidence/`).
- `python3 xsa/tests/build_pfp.py xsa/target/release/xsa` -> PASS (default and
  `--pfp`, determinism, resume/adoption, document boundaries, error cleanup;
  1.85 s).
- `python3 xsa/tests/range_fragment_cancel.py xsa/target/release/xsa --timeout 180`
  -> PASS `result=pass killed_helper=126703 contexts_seen=4 writers_seen=4
  xsa_rc=1` (no survivors; 31.01 s).
- `python3 -B xsa/tests/pfp_rows.py <bundle>` -> PASS positions/LCP/
  predecessor/shared-representative/overlap/END (0.25 s).
- Full default no-flag 100 MB fresh build (`full/full-100m/`): pin
  `ee8d83b1...`, 91,598,584 B, 18.21 s, geometry g16 w16 L16, 16/16 contexts
  `text_at_calls=0`, no spool, one Route build, max RSS 2.86 GiB.
- Full default no-flag 1 GB fresh build (`full/full-1g/`): pin
  `5aa10bac...`, 846,903,896 B, 106.45 s, geometry g160 w64 L64, 142/142
  contexts `text_at_calls=0`, no spool, one Route build, max RSS 38.24 GiB.
- 10 GB default-geometry exact run on prebuilt columns (`series/10g-w64-L64/`):
  pin `5f133df3...`, 7,780,454,408 B, 1,268.37 s, 512/512 contexts
  `text_at_calls=0`, no spool, one Route build, max RSS 67.27 GiB.
- 100 GB: exact final result in section 3 (69,146,841,904 B, SHA `312958d1...`, `cmp_rc=0`).
- All series points in this receipt verified their exact pin internally before
  rename; `series/*/index.sha256`, `contexts.txt`, `spool-files.txt`,
  `command.txt`, `time.txt`, `stages.stderr` are retained under `series/`.
- Pins used: 100 MB `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`
  (91,598,584 B); 1 GB `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`
  (846,903,896 B); 10 GB `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`
  (7,780,454,408 B); 100 GB `312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`
  (69,146,841,904 B).

## 5. Remaining risks

- **100 GB default Route depth at fixed 1 GiB/lane.** The new default
  64-lane/1 GiB geometry makes 10 GB 4.17x faster than M4 and 1.67x faster than
  M3 at 2.5x lower RSS, but at 100 GB the same fixed slot-capacity clamp
  (target 13,682,832) forces a very deep multiword Route refinement
  (`PFP_RADIX_EXTEND w>=616` digits, vs w=109 at 10 GB; >2 TB cumulative
  posting writes; Route >1.5 h and still running at the checkpoint). This is a
  fixed-capacity trade-off, not corpus-proportional RAM. If 100 GB Route time
  is unacceptable, the next decision is an explicit larger fixed lane grant
  (larger pool memory) or a different range/job policy, not a hidden dial;
  see section 3 for the completed gate result.
- At 100 GB with 512 ranges and 1 GiB/lane, ranges average ~166 M descriptors
  against ~18 M slots, so essentially all ranges are capacity-oversized and
  use the parallel bounded two-pass `run` path (two orders per range). No
  descriptor spool is created; the 10 GB point already showed the trade-off
  (232/512 nonretained, total order descriptors 14.39 B vs M4 12.30 B).
- `from_parse` View construction before the lane pool has serial single-thread
  loops: at 100 GB it ran ~37 min on one core (`threads=1`, `Pss_File`-only)
  before the parallel aligned-LCP/Route phases. This is a serial tail outside
  the lane-series phases and is not changed by M5.
- 100 MB default still has 16 ranges, so default lanes cap at 16; the extended
  groups=64 series shows 2.1x additional wall gain (10.27 vs ~19.4 s) but
  changing the groups formula was not part of the approved scope and was not
  done.
- A full four-point L=8/16/32/64 ladder at 10 GB was not run (M4 L16 and M3
  L32 references differ in grant/target; the selected L=64 point is exact).
  The clean full ladder is at 100 MB and 1 GB.
- Host was shared; all timings include load variance and are upper bounds
  (`load-start`/`load-end` retained). Affinity is 0-63 for clean 64-lane
  measurements; M3/M4 production references were unpinned.
- Unchanged M4 risks: `Planner::REFINE_PASSES=2` refusal guard is not exercised
  by default/clamped runs (`scans=0` on 100 MB/1 GB/10 GB); `Marks`
  slice-lab paths still use the lazy global bitmap when explicitly selected;
  front parse/rank/vocab default workers remain 4 (only the range-native
  worker team scales).
