# W43 bounded intra-range job/tile parallelism for the carry-ordered fused multi-range scheduler

Base: `main` `239d614d` ("merge: row-derived fused Wires and W42 multi-range
integration (W41)"). Isolated worktree only; no push/merge; no Emender/Tier-2 or
Architecture-B edits. The default build/runtime path, canonical pins, journal
v4, chi-only writer, tail-v2 and group log are unchanged. The path remains
compile-gated by `-DONE_EXPANSION_PROTOTYPE` (`XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1`),
runtime-gated by `ONE_EXPANSION_PROTOTYPE=1 ONE_EXPANSION_FUSED_MULTIRANGE=1`,
and falls back to the unchanged serial fused scan (or the unchanged two-pass
schedule when `fused_multirange_supported` is false) for unsupported jobs/ranges.
**Default activation remains NO-GO.**

## 1. What was implemented (bounded intra-range parallelism, exact lexical order)

`xsa/runtime/pfp/range_fragment.cpp` now gives the carry-ordered fused
multi-range scheduler (`wires_and_replay_with_engine`, `emit_range_one`,
`scan_fused_oversize_range`) a bounded intra-range wave/team path:

- `FusedArenaPool` exposes one bounded lane arena (`slot_cap` slots) per
  `fused_team = min(workers, expand_lanes)` worker. For fused multi-range the
  lane pool is sized to `fused_team` rather than clamped to `K` (ranges are
  serialized by carry order, so lanes are used inside a range); a wave places
  **at most one whole job per lane arena**, so a wave touches at most one
  job's descriptor slots per lane and never retains a range's ordered slots.
- Consecutive whole jobs of a range are processed in deterministic waves of
  `min(fused_team, remaining_jobs)` jobs. Each job is ordered **once** into its
  lane arena (`Emit::order`), then cut into equal-key-safe tiles by the
  existing `Emit::plan_direct_tiles` (`GRAIN=1536`, equal-key class extension),
  and each tile is expanded **once** (`Emit::expand<0/1>`). A tile's first
  seam is the previous tile's/job's last key span; the tiles of a job are an
  ordered partition of its ordered slots. No descriptor is ordered twice and
  no row is expanded twice.
- Expansion workers write rows into per-worker bounded `FusedRowPipe` queues
  (`Q=3` packets x `K=2048` rows, optional sideband `MAX_SIDE=9` bytes/row;
  129,024 B/worker at sideband-on). A dynamic `FusedTileQueue` claims tile
  indices; completion order never reaches the sink. The calling thread drains
  the pipes in lexical job/tile order into the same `FusedRowWiresSink`
  (replay `FragRowSink` + row-derived `LocalWiresSink`) used by the serial
  fused pass. Rows/sideband bytes are never spooled to disk.
- Wave/phase accounting is reported in
  `RANGE_FRAG_FUSED_PARALLEL ranges team lanes parallel_ranges waves tiles
  cat_wait_s scan_s order_wall_s expand_wall_s sink_s packet_rows_per_worker
  total_packet_rows packet_bytes_per_worker total_packet_bytes sideband grain`;
  `RANGE_FRAG_FUSED_MULTIRANGE` keeps its existing fields and adds `team
  parallel_ranges parallel_waves parallel_tiles`.
- Carry order is unchanged: ranges still run strictly in carry order on the
  control thread (`composer.step` after each range's summary), with the same
  bounded descriptor-key boundary lookahead. The fused loop now also sets
  `ranges[g].start_open = (g > 0) && prev_end_open` before emitting a range so
  the range plan matches the composer's carry (needed by the open-seam fixture).
- `RANGE_FRAG_FUSED_BOUNDARY` adds `open_seams`/`fresh_seams` counts. A private
  refusal fixture env hook `ONE_EXPANSION_FUSED_BOUNDARY_INJECT=last|first`
  perturbs one resolved boundary byte so the independent lookahead and the
  scanned summary must disagree; default (env unset) is untouched. Both modes
  refuse by name (`fused multi-range boundary last byte mismatch at range 0`,
  `fused multi-range boundary first byte mismatch at range 1`).
- Fallback: if `fused_parallel_eligible` fails (`team <= 1`, missing pool, any
  exact/partial/oversize job) the unchanged serial fused per-job loop runs;
  `fused_multirange_supported` remains the gate to enter fused multi-range at
  all. W41 `K=1` path is unchanged (`fused_team=1`, same serial scan).
- Exactness preservation: equal-key-safe tile boundaries and per-tile `prev`
  reproduce the whole-job `expand` group sequence; the ordered consumer sees
  the exact lexical job/tile row stream. Verified by (a) byte-identical 100 MB
  fragments/chi/tail/chi-carry/writer-carry/wires/carries/index vs the unchanged
  default and gated two-pass arms, (b) the existing W42 gate regression, and
  (c) the open-seam fixture below.

### 1.1 Bounded memory/credits

- Ordered slots: at most one job (`d <= slot_cap`) per lane arena per wave; the
  lane pool total is `fused_team * slot_cap` per array. At 100 MB fused:
  `RANGE_NATIVE_POOL lanes=16 slot_cap=19392476 total_slot_capacity=310279616
  arena_bytes_per_lane=930838848 total_arena_bytes=14893421568 grant_per_lane=1073741824`
  (virtual arena reservation, pages touched per wave; max RSS 1,068,508 KiB).
  At 1 GB: `lanes=16 slot_cap=18220898 total_slot_capacity=291534368
  total_arena_bytes=13993649664`; max RSS 10,722,596 KiB (~10.23 GiB), inside
  the 16 x 1 GiB per-lane grant budget. No corpus-proportional vector is added.
- Row transport: each worker owns `6144` row slots and `6144` side lanes;
  `total_packet_bytes=2,064,384` at team 16, bounded by team, not rows.
- Tile metadata is bounded per wave by `slots/GRAIN` (`DirectTile`/owner vector);
  no rows/sideband/transport/runs spool exists (gate asserts forbidden scratch
  patterns absent).

## 2. Identity and builds

| build | binary SHA-256 | bundle | source_sha256 | compile gates |
|---|---|---|---|---|
| gated 4-flag (`/tmp/w43-target-gated/release/xsa`) | `ede6298a4f85ab08b9861e958ec73c4012711caf7a269257a579efc46c2fab7b` | `42b7bebd601c3e5a688482c2f2744d1fa2810861238d125c2f69f0ab4d7f9bf8` | `c927f1fe50a45282ac15ff6c889ebe102b4de926c4ffc0219caebacfe9540e34` | `ONE_EXPANSION_PROTOTYPE`, `PARALLEL_ROUTE_REFINE`, `COMPRESSED_CHI_CHUNKS`, `PAGED_ROUTE_DIRECTORY` |
| default (no compile gate, `/tmp/w43-target-default/release/xsa`) | `c279bd2eaaef4a02a3d456bb8473d6bede869452ebefb68f48d913ebe87abb4d` | `ba0e48d8a5eb946e23173f7aa1eac3fe3adb55d182bca996fbf294632f3b297b` | `c927f1fe50a45282ac15ff6c889ebe102b4de926c4ffc0219caebacfe9540e34` | none |

Both builds are from the changed worktree at `239d614d` (dirty); build logs are
in `identity/`; changed source hashes in `sources.sha256`. Runtime env on gated
runs: `ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1
PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_ROUTE_POOL=64
PFP_PAGED_ROUTE_DIRECTORY=1`, plus `ONE_EXPANSION_FUSED_MULTIRANGE=1` on fused
runs. Default compile-gate ignore smoke: the default binary with all prototype
runtime envs set on 100 MB g16 returned rc=0, exact pin `ee8d83b1...` /
91,598,584 B, **zero** `ONE_EXPANSION|RANGE_FRAG_FUSED|fused=1` lines, wall
20.40 s (`tests/stages-100m-g16-defaultbin-ignore.stderr`,
`tests/defaultbin-gated-lines.txt`).

## 3. Exact gates

### 3.1 100 MB K=2 fresh seam (forced oversize, target 1,000,000)

Inputs: raw `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw`
(100,000,503 B), map `.../inputs/map`, columns `/tmp/range-summary-100m/columns`.
Geometry `groups 2 workers 16 expand-lanes 16 target 1000000 grant/cap 1 GiB`.
Plan `e671401316e8ab79e8e87c9757d6a39aae99b4d8e52281c9c5aceebf218d450d`;
ranges g0 `[0,83)` rows 50,891,508 load 48,488,380; g1 `[83,146)` rows
49,108,996 load 46,946,136; seam fresh (`open_seams=0 fresh_seams=1`).

| arm | wall (s) | CPU (s) | occupancy | max RSS (KiB) | order_calls | order_desc | expand_rows |
|---|---:|---:|---:|---:|---:|---:|---:|
| W42 serialized fused (receipt baseline) | 209.136 | 237.22 | 113% | 412,372 | 146 | 95,434,516 | 100,000,503 |
| **W43 fresh fused parallel** (`tests/time-100m-k2-fresh-fused.txt`) | **49.660** | **215.66** | **434%** | **1,068,508** | **146** | **95,434,516** | **100,000,503** |
| unchanged default two-pass (env unset) | 141.090 | 300.92 | 213% | 428,636 | 292 | 190,869,032 | 200,001,006 |
| gated two-pass (`ONE_EXPANSION_PROTOTYPE=1`) | 131.670 | 282.20 | 214% | 450,156 | 292 | 190,869,032 | 100,000,503 |

- Exact canonical pin/size in all arms: **`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`**, **91,598,584 B**.
- W43 gate (`tests/gate-100m-k2-fresh.log`):
  ```
  FUSED_MULTIRANGE_PARALLEL_GATE_PASS pin=ee8d83b1d41a9cca size=91598584
    groups=2 seam=fresh probes=2 jobs=146 team=16 waves=10 tiles=62021
    order_calls=146 order_desc=95434516 expand_rows=100000503
    closed_runs=38647521 m11_samples_seed=603868 scan_s=38.932673
    order_wall_s=6.888278 expand_wall_s=32.042076 sink_s=31.811626
    contexts_text_at_zero=2/2 spool_count=0 chi.0=byte_identical
    chi.1=byte_identical duplicate_order_once=146->2x_removed
    descriptor_orders=146+146->fused=146
    rows_expanded_default=200001006->fused=100000503
    refusals=boundary_last+first
  ```
- Breakthrough counters/timings on the W43 run: `scan_s=38.932673` total for
  both ranges; `order_wall_s=6.888278`; `expand_wall_s=32.042076`;
  `sink_s=31.811626` (the ordered replay+LocalWires consumer including child
  pipe backpressure); range walls 25.745 + 18.389 = 44.134 s; `RANGE_FRAG_RANGE`
  g0/g1 fused=1; `RANGE_FRAG_RETAIN retained_ranges=0 nonretained_ranges=2`;
  `RANGE_FRAG_RUN ranges=0 adopted_retained=2`; `ONE_EXPANSION_ROW_WIRES
  checked=2 primary_wires=2 fallback=0 ownership=1 rows=100000504
  local_runs=38647521 closed_runs=38647521 m11_samples_seed=603868 grid_ranges=0
  cert_built=0 grid_cpu_s=0.000000 cert_cpu_s=0.000000`; no grid/cert lines.
- Artifact parity: **byte-identical** `index`, `fragments/frag.{0,1}`,
  `full/range.{0,1}/{tail,chi,chi-carry,writer-carry}`, `wires/local.{0,1}`,
  `carries/{carry,full}.{0,1}` vs both default and gated two-pass
  (`tests/parity-100m-k2-fresh-fused-vs-default.txt`,
  `...-gatedtwopass.txt`; 17/17 files same).
- W42 gate regression on the same work dirs passes:
  `tests/gate-100m-k2-w42-regression.log`.
- Negative boundary refusal fixtures (`ONE_EXPANSION_FUSED_BOUNDARY_INJECT=last|first`)
  both exit rc=1 with the named fail-closed messages (`tests/negative-boundary-{last,first}.{stderr,rc}`).

### 3.2 100 MB K=2 open-seam deterministic fixture (W42 fresh-only follow-up)

Same raw/map/columns, geometry `groups 2 workers 16 expand-lanes 16 target
2000000 grant/cap 1 GiB`. Plan `9952744047b644d718397f65e658c33b7eb1d505976f712bc0bb0dbf31d42a8b`
(59 jobs; g0 rows 51,790,210; g1 rows 48,210,294), seam **open**:
`RANGE_FRAG_FUSED_BOUNDARY ... open_seams=1 fresh_seams=0`;
`RANGE_FRAG_WIRES ... fresh=0 open=1`; writer0 reaches range end with an open
run (two equal boundary bytes) and writer1 `carried=1`. 17/17 artifacts are
byte-identical to the unchanged two-pass open-seam arm
(`tests/parity-100m-k2-open-fused-vs-default.txt`); exact pin `ee8d83b1...` /
91,598,584 B in both arms.

| arm | wall (s) | CPU (s) | occupancy | max RSS (KiB) | order_calls | order_desc | expand_rows |
|---|---:|---:|---:|---:|---:|---:|---:|
| W43 open fused | **49.640** | 202.73 | 408% | 1,740,144 | 59 | 95,434,516 | 100,000,503 |
| unchanged default open two-pass | 139.680 | 285.38 | 204% | 521,568 | 118 | 190,869,032 | 200,001,006 |

- `tests/gate-100m-k2-open.log`: `FUSED_MULTIRANGE_PARALLEL_GATE_PASS ...
  seam=open ... team=16 waves=4 tiles=61981 order_calls=59 order_desc=95434516
  expand_rows=100000503 closed_runs=38647521 m11_samples_seed=603868
  scan_s=39.332516 order_wall_s=5.343279 expand_wall_s=33.986412
  sink_s=33.792966 ... chi.0=byte_identical chi.1=byte_identical`.

### 3.3 1 GB K=2 forced oversize exact pin and wall

Inputs: raw `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw`
(1,000,000,665 B), map `.../in/map`, columns
`/mnt/nvme2n1/erikg/ladder/d1g-scratch/.xsa-pfp-88afe00515761d2a/columns`.
Geometry `groups 2 workers 64 expand-lanes 16 target 10000006 grant/cap 1 GiB`;
plan SHA `ef85f6e60e9f2d70dcb25b33c30228dd2f7a651a92bd7d753486a984cdd19d4e`
(142 jobs, both ranges forced oversize `load > slot_cap=18,220,898`).

- Exact canonical pin **`5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`**, **846,903,896 B**;
  coordinator `--expected-sha/--expected-size` passed.
- Measured: wall **602.620 s (10:02.62)**, user 2719.32 + sys 227.13 = 2946.45
  CPU-s, occupancy **488%**, max RSS **10,722,596 KiB (~10.23 GiB)**;
  `RANGE_FRAG_FUSED_MULTIRANGE ... jobs=142 order_calls=142
  order_desc=938179281 expand_rows=1000000665 team=16 parallel_waves=9
  parallel_tiles=602889`; `RANGE_FRAG_FUSED_PARALLEL ... scan_s=505.582242
  order_wall_s=87.196706 expand_wall_s=418.302065 sink_s=412.602128`;
  boundary lookahead 2 probes / 18,114,529 descriptors / 2.316 s; range walls
  324.692 + 240.904 = 565.596 s; `RANGE_FRAG_RETAIN retained_ranges=0
  nonretained_ranges=2`; `RANGE_FRAG_RUN ranges=0 adopted_retained=2`;
  `ONE_EXPANSION_ROW_WIRES checked=2 primary_wires=2 rows=1000000666
  local_runs=368036627 closed_runs=368036627 ownership=1
  m11_samples_seed=5750573 grid_ranges=0 cert_built=0`.
- Reference: W41 1 GB K=1 row-derived fused (same pin, groups=1 geometry) measured
  wall 1512.410 s / CPU 1802.45 s / RSS 4,571,500 KiB. W43 K=2 is 2.51x faster
  wall on this shared host but uses 1.63x CPU and 2.35x RSS (16 lane arenas,
  bounded by the 16 GiB lane grant budget); no direct K=2 two-pass 1 GB arm was
  run. Gate: `tests/gate-1g-k2.log`.

### 3.4 10 GB W17 plan-only (full fused not feasible in this lane)

W17 geometry `profileRaw 10 GB /mnt/nvme2n1/erikg/pf-10gb.txt`, map
`/mnt/nvme2n1/erikg/pilemap100`, columns
`/mnt/nvme2n1/erikg/ladder/d10g-scratch/.xsa-pfp-5ad56391be2f15bb/columns`,
`groups 64 workers 32 expand-lanes 32 target 50000000 grant/cap 4 GiB
--range-native-plan` on the final gated binary: plan SHA-256
**`d126dae1b9431c369a5151df461166f6048f380df94ee7ca686402015d5e6d5e`**
(5,926 B, 297 jobs, 64 ranges; exact W17/W23 plan); wall 167.37 s, user 2731.36
+ sys 248.29 = 2979.65 CPU-s, occupancy 1780%, max RSS 22,323,892 KiB.
Full 10 GB fused was not run: extrapolating the measured K=2 serial range wall
(0.441 us/row at 100 MB / 0.566 us/row at 1 GB) over 1e10 rows gives ~74-94 min
before route/assembly, and 64 serial carry-ordered ranges cannot overlap their
per-range children. K=2 timings are in sections 3.1-3.3; plan file is
`tests/range-plan-10g.txt`, logs `tests/stages-10g-plan-only.stderr`.

## 4. Wall/CPU/occupancy vs W42 serialized and 100 GB projection

- On the same 100 MB K=2 geometry W43 fresh fused is **4.21x wall faster** than
  W42 serialized (209.136 -> 49.660 s), uses ~9% less CPU (237.22 -> 215.66 s),
  and raises measured occupancy from **113% to 434%** (3.84x) while preserving
  the same work counters and exact artifacts. Versus the unchanged two-pass
  default it is 2.84x wall (141.09 s) and versus gated two-pass 2.65x (131.67 s).
- Where the time goes in W43 (fresh 100 MB): `scan_s=38.93 s` of the 44.65 s
  Wires stage; within scan, `order_wall_s=6.89 s`, `expand_wall_s=32.04 s`,
  and `sink_s=31.81 s` (ordered replay `FragRowSink` + `LocalWiresSink` +
  child-pipe backpressure). Range walls 25.75 + 18.39 = 44.13 s; per-range
  child wall times are g0 writer 23.75 s / context 22.65 s and g1 writer
  17.32 s / context 16.72 s. Expansion compute is
  hidden behind the single ordered row consumer and the two per-range child
  processes; parallel tile workers mostly wait on bounded pipes.
- **100 GB work-sum / wall projection.** The deterministic work reduction is
  unchanged from W41/W42: one descriptor order per job (12,372 calls /
  84,966,237,833 descriptors on W37 rather than two), one row expansion
  (1e11 rows), row-derived Wires with zero grid/certificate work; W41
  row-derived work-sum = 347,460.8 CPU-s; if all work were parallelizable at
  W37's observed 52.9-core occupancy this is 6,557.5 s Wires+Run and 10,192.6 s
  total (1.54x the 6,606 s budget).
  However the measured K=2 per-row serial floor is now the binding term:
  100 MB range wall **441.3 ns/row**, `scan_s` 389.3 ns/row, `sink_s`
  318.1 ns/row; 1 GB range wall **565.6 ns/row**, `scan_s` 505.6 ns/row,
  `sink_s` 412.6 ns/row. Extrapolated to 100 GB (1e11 rows) the carry-ordered
  serial-range schedule is **~44,100-56,600 s Wires+Run** (~31,800-41,300 s
  sink floor), or **~47,700-60,200 s total** including W37 route 2,624.9 s and
  assembly/fold/hash 1,010.2 s = **7.2-9.1x the 6,606 s budget**. That is worse
  than W37's two-pass 15,393.7 s because W37 ran 64 ranges concurrently and hid
  the single-writer/child cost across ranges, while carry-ordered fused ranges
  serialize them.
- **Conclusion:** W43 delivers bounded intra-range job/tile parallelism and
  exactness, but on 100 GB the ordered row consumer and per-range chi-writer/
  context children are the remaining serial wall floor; the 1.54x one-day
  projection is not reachable by intra-range expansion parallelism alone.
  Default/Pile activation is NO-GO; reaching one-day needs overlapping or
  parallelizing the per-range row sink/children (or a different carry/fragment
  schedule), plus a full 100 GB gate.

## 5. Lean invariant

`lean/PfpGridAlgebra.lean` adds
`fused_tile_order (job : List Nat) (tiles : List (List Nat))
(h : tiles.flatten = job) : foldJobs (tiles.map grid) = grid job`.
It states that ordered tiles of a job (a lexical partition of its ordered
slots) folded in tile order give the identical job grid, so parallel tile
workers cannot change the job grid/row summary; proof uses existing
`grid_flatten_jobs`; no Mathlib, no `sorry`, no new axioms
(`tests/lean-build.log`, `tests/lean-axioms.log`: `[propext, Classical.choice,
Quot.sound]`).

## 6. Files

- Changed: `xsa/runtime/pfp/range_fragment.cpp` (W43 `FusedArenaPool`,
  `FusedRowPipe`, `FusedTileQueue`, `scan_fused_range_tiled`,
  `fused_parallel_eligible`, pool-sized lane pool, open seam
  `start_open`/`open_seams` reporting, boundary-refusal injection hook),
  `xsa/tests/fused_multirange_parallel_gate.py` (new gate/refusal checker),
  `lean/PfpGridAlgebra.lean` (`fused_tile_order`).
- Receipt: `README.md`, `gate-summary.json`, `sources.sha256`, `identity/`
  (build logs, versions, binary hashes), `metrics/metrics.tsv`, `tests/`
  (per-arm coordinator/stages/time logs, gate logs, artifact SHA-256 parity,
  range plans, negative refusals, Lean build/axioms, defaultbin ignore log).
