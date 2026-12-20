# W81: reduce W62 single-order Wires+Run pipeline overhead (bounded exact wins)

Base: `main` `a7ea8c130dcb8b23de3031851a33b6dca728ff4f` ("docs: dispatch W79-W81
build-efficiency lanes"). Isolated worktree; one writer; no push/merge; no
Emender/Tier1/Tier2 edits; **no new compile/runtime flag, gate, env switch or
alternate builder**; the ordinary default build and default range-fragment
Wires/Run path are the only paths changed. No full 10 GB or 100 GB run was
launched (W76 full-100 GB and token lanes were active on the shared host);
every 100 GB statement is a bounded projection from exact 100 MB / 1 GB work.
All arms were `taskset -c 0-255 nice -n 10` and host load was recorded before
and after every arm (`logs/*/load-*.txt`). Timings are shared-host observations;
pins, artifact parity, counters and refusal gates are deterministic.

## 0. Result in one paragraph

The W62 job pipeline remains an exact one-order/one-expansion pipeline with the
same canonical pins, boundary/carry/chi/tail/artifact contracts and pool
capacity. This lane removes bounded pipeline overhead in five places: (1)
**pipeline tile grain** `1536 -> 8192` descriptors (5.3x fewer tiles/plan
cuts: 62,021->11,716 at 100 MB, 603,876->115,124 at 1 GB-160, 604,712->116,051
at 1 GB-256) and a packet ring sized so one complete tile fits per worker
(`Q=4, K=4096`, 4 in-flight row packets; bounded 92.3 MB for 256 workers, side
bytes included); (2) **TeamRowPipe lock scope**: the coordinator now releases
the pipe mutex while the sink consumes a packet and drains a packet in one
`FragRowSink::put_rows` bulk call, while the producer caches the current
packet pointers instead of re-indexing `made % Q` per row; (3) **slot
coordination cvs**: separate range-generation vs tile-ready condition
variables and `notify_one` per tile instead of a 8-9 waiter `notify_all`;
(4) **merge**: `RangeWiresAccumulator` consumes `DerivedWires` directly (no
per-job 512-vector `DirectGroupScan` copy/allocation) and updates tail
residues without per-symbol zero-initialised arrays; (5) **adaptive expansion
team**: total expansion threads scale to the configured lanes up to
`16 slots x 16 = 256` (128->160 at 160 lanes, 128->256 at 256 lanes; 16 at
16 lanes). A latent W62 **slot-reuse race** was also found while running the
512-band/256-lane arm under heavy load: the coordinator could mark a slot done
and the main loop reuse `slot.tiles` while an expansion worker still
dereferenced its `PipeTile` reference; W81 adds a per-generation worker-exit
barrier and copies the job index/tile state before `expand`. The baseline was
observed to exit 75 with `raw_rank_view64 refused: shared planner job index`
under load 399-420; after the fix three exact gates and the 512-band arm run
cleanly.

Matched-load observations (details §4): at 100 MB pipeline16 clean pair
(load 12-14) wall 22.41->21.33 s (-4.8%), stream wall 16.853->15.696 s
(-6.9%), total CPU 244.65->241.57 s (-1.3%), avg cores 12.04->12.74 (+5.8%),
tiles -81.1%, RSS 2,099,912->2,083,748 KiB, pool peak 47.24M->46.94M slots. At 1 GB
pipeline160 matched pairs (start load 72.9 vs 61.0; 96.4 vs 106.3) total CPU
-10.3%/-12.7%, stream wall -12.1%/-14.0%, tiles -80.9%, RSS +0.2-0.5%,
pool peak +0.55/-0.10%. At 1 GB wide256 lowgrant (load 90.6->88.6 vs
82.6->129.6) wall 144.29->136.32 s (-5.5%) despite higher final load, stream
wall -4.0%, avg cores 133.3->172.4 (+29.3%), tiles -80.8%, RSS +0.8%, pool
peak -0.8%. Exact pins `ee8d83b1…` (100 MB 16/128), `5aa10bac…` (1 GB 142/160/256),
3/3 W62 gates PASS with byte-identical baseline artifacts (82/82, 802/802,
2562/2562 files; retained W70 parity 82/82, 642/642, 712/712 and 802/802;
trailers identical), `VERIFY_WIRES_EXACT=1`, W49 unit, journal/resume/refusals,
fast-stack guard and helper selftest pass. Honest 100 GB projection: projected
stream CPU ~475 k s (0.81x W69 588.6 k s); stream/Wires+Run ~3.4-4.6 k s
(0.59-0.79x W69 5,752 s), range-fragment ~7.5-8.6 k s (0.76-0.88x W69
9,813 s), full ordinary default ~11.2-12.3 k s (0.83-0.91x W69 13,517 s),
still **1.69-1.86x the 6,606 s one-day budget**; no one-day claim.

## 1. Profile: W62 pipeline stages at 100 MB / 1 GB, small-grant arms

Baseline = clean `main` a7ea8c13 (`/tmp/w81/xsa-base`). All arms use the same
prebuilt W60 compact columns (100 MB: `/tmp/w70-cols100`; 1 GB:
`/mnt/nvme2n1/erikg/w64/prep1g-base4/cols`). Every Wires+Run stage is reported
as the sum of thread-wall timers from `RANGE_FRAG_JOB_PIPELINE`; for the final
build new counters separate pipe blocking (`pipe_block_s`, producer waiting
for a free packet), drain packet wait (`drain_wait_s`, coordinator waiting for
a packet), tile-owner wait (`cat_wait_s`), drain sink time (`sink_s -
drain_wait_s`) and merge (`merge_s`). On a clean low-load 100 MB pair:

| stage (100 MB pipeline16, load 12-14) | W62 baseline | W81 final | note |
|---|---:|---:|---|
| tiles | 62,021 | 11,716 | -81.1% (grain 8192) |
| tile_plan_s | 0.164 | 0.033 | -79.9% |
| order_s | 43.831 | 43.432 | -0.9% |
| grid_s | 45.238 | 45.308 | +0.2% |
| expand_s (wall sum; includes pipe wait) | 89.842 | 83.951 | -6.6%; final has pipe_block 17.795 |
| sink_s (wait + put) | 90.201 | 83.948 | -6.9%; final drain_wait 49.853 -> put 34.095 |
| cat_wait_s (tile owner) | n/a | 0.004 | tiny |
| merge_s | n/a | 0.030 | tiny |
| stream_wall_s | 16.853 | 15.696 | -6.9% |
| stream total CPU | 202.887 | 199.932 | -1.5% |
| avg cores | 12.038 | 12.738 | +5.8% |

At 1 GB pipeline160 (2,118 jobs / 160 ranges; small-grant 64 MiB lane grant,
1 GiB fold credit) the same structure holds: order/grid are descriptor-bound
and unchanged per descriptor; the W62 overhead was dominated by per-tile
serialization. With `TILE_GRAIN=8192` but `Q=3,K=2048`, a tile is ~8.7 k rows =
5 packets > Q*K = 6,144 rows, so a worker could not finish a tile ahead of the
coordinator: a development ablation with exactly that geometry measured
`drain_wait_s=294.4` and stream wall 52.8 s at 1 GB. Final `Q=4,K=4096`
(16,384-row ring) allows a complete tile to be buffered: final matched
run has `drain_wait_s=35.6` (2.2 s per coordinator), `cat_wait_s=0.04`,
`pipe_block_s=2,198` (producer backpressure), `merge_s=0.93`, sink put 359.2 s
of 1e9 rows (~0.36 us/row aggregated; the same order as the retained sink).
The 1 GB wide256 arm (512 ranges, 256 lanes) shows the same pattern:
baseline tiles 604,712 / expand_threads 128 / emit_before_all_scans 388 /
avg cores 133.3; final tiles 116,051 / expand_threads 256 / 393 / avg cores
172.4, `drain_wait_s=39.3`, `pipe_block_s=3,480`, `merge_s=3.4`.

## 2. Changes

All edits are in the default path and preserve exact output/contracts:

* `xsa/runtime/pfp/job_order_pipeline.hpp`
  * `TILE_GRAIN=8192` for pipeline `plan_direct_tiles` calls; `TeamRowPipe`
    `Q=4, K=4096`, `MAX_SIDE=9` (fixed bounded row/side ring; total in-flight
    row memory <= 256 workers x 360,448 B = 92.3 MB, including side buffers).
  * `TeamRowPipe::put` caches current packet pointers; `drain` reads the header
    under the mutex, releases it while the sink consumes the packet (the
    producer may fill the other Q-1 slots but cannot touch the draining slot
    while `used` is unchanged), then releases `used` and notifies.
  * `ActiveSlot` has separate `cv` (range generation/shutdown) and `tile_cv`
    (coordinator tile-ready); worker sets `owner[i]` and `notify_one()`s
    `tile_cv`; coordinator waits on `tile_cv`.
  * Per-generation **worker-exit barrier**: `workers_done` is incremented by
    each expansion worker after it leaves a generation; the coordinator waits
    for `workers_done == team` before setting `active=false/done=true`; the
    main loop resets it on dispatch. Expansion workers copy the job index,
    arena pointer, tile start/len and prev span before `expand`, so no
    `PipeTile` reference escapes the generation.
  * `RangeWiresAccumulator::append` now passes `DerivedWires` directly to
    `sweep_apply_summary`/`append_mid_scan`; the old `mid_from_derived`
    512-vector copy and per-symbol `tv`/`have` zero-initialised arrays are
    gone; tail residues use one uninitialised fixed array seeded from the old
    tail and overwritten by the new head/tail window with the same invariants.
  * Adaptive expansion team: `slot_count = min(nlanes,16)`,
    `team = max(1,min(16, ceil(nlanes/slot_count)))` -> 16 at 16 lanes, 160 at
    160 lanes, 256 at 256 lanes (was capped at 128 by `min(8,...)`).
  * New diagnostics appended to `RANGE_FRAG_JOB_PIPELINE`:
    `pipe_block_s`, `cat_wait_s`, `drain_wait_s`, `merge_s`.
* `xsa/runtime/pfp/range_fragment.cpp`
  * `FragRowSink::put_rows` packet form for the pipeline: same per-row
    `FragEncoder::put_row` and identical concatenated sideband/tee bytes, but
    one bulk 12-byte row-frame append per tee per packet instead of two vector
    inserts per row; `PipelineRangeEmitter::put_rows` forwards and reserves the
    bounded 1 MiB tee/side buffers up front.
  * Prints the new pipeline profile fields.
* `xsa/runtime/rolling/finite_emit64.hpp`
  * `EmitT::plan_direct_tiles` gains an optional `grain=GRAIN` parameter
    (default unchanged for all other callers); no cut-rule or row change.

## 3. Exact gates and artifact parity

All arms below exit 0 and reproduce the canonical pins:

| arm | geometry / fixture | pin / size | result |
|---|---|---|---|
| 100 MB pipeline16 | g16 w16 l16 target 1,000,000 grant/cap 256 MiB | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` / 91,598,584 | rc0; W62 gate PASS; 82/82 baseline artifacts identical |
| 100 MB retained16 | g16 w16 l16 target 1,000,000 grant/cap 1 GiB | `ee8d83b1…` / 91,598,584 | rc0; 82/82 W70 artifacts identical |
| 100 MB retained128 | g128 w16 l16 target 1,000,000 grant/cap 1 GiB | `ee8d83b1…` / 91,598,584 | rc0; 642/642 W70 artifacts identical |
| 1 GB pipeline160 | g160 w160 l160 target 904,789 grant/cap 64 MiB | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` / 846,903,896 | rc0; W62 gate PASS; 802/802 baseline artifacts identical |
| 1 GB pipeline256 | g512 w256 l256 target 500,000 grant/cap 64 MiB | `5aa10bac…` / 846,903,896 | rc0; W62 gate PASS; 2562/2562 baseline artifacts identical |
| 1 GB retained160 | same plan as pipeline160, grant/cap 1 GiB | `5aa10bac…` / 846,903,896 | rc0; 802/802 baseline artifacts identical |
| 1 GB retained142 | g142 w16 l16 target 1,000,000 grant/cap 1 GiB | `5aa10bac…` / 846,903,896 | rc0; 712/712 W70 artifacts identical |

Trailers were additionally compared with `cmp` and are byte-identical for every
pair (`6,717,488` B at 100 MB / 16-128 bands; `53,306,768` B at 1 GB). The
100 MB pipeline16 per-range artifacts are also 80/80 byte-identical to the
W70 retained 100 MB fixture; only `range-plan.txt`/`ranges.txt` differ because
the small grant clamps the plan target (`capacity_target 902,720`).

Gate outputs:
```
SINGLE_ORDER_PHASE_W62_GATE_PASS pin=ee8d83b1d41a9cca size=91598584 groups=16 jobs=146 order_calls=146 order_desc=95434516 run_order_calls=0 expand_rows=100000503 tiles=11716 pool_cap=47981648 peak_retained_slots=46937437 boundary_probes=15 baseline_artifacts=identical
SINGLE_ORDER_PHASE_W62_GATE_PASS pin=5aa10baceb00b657 size=846903896 groups=160 jobs=2118 order_calls=2118 order_desc=938179281 run_order_calls=0 expand_rows=1000000665 tiles=115124 pool_cap=192879200 peak_retained_slots=189735739 boundary_probes=159 baseline_artifacts=identical
SINGLE_ORDER_PHASE_W62_GATE_PASS pin=5aa10baceb00b657 size=846903896 groups=512 jobs=3825 order_calls=3825 order_desc=938179281 run_order_calls=0 expand_rows=1000000665 tiles=116051 pool_cap=308640512 peak_retained_slots=305459173 boundary_probes=511 baseline_artifacts=identical
VERIFY_WIRES_EXACT=1 ranges=16 source=job_pipeline
WIRES_RUN_TEST_PASS comparisons=ok refusals=ok failures=0
DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0 compact_repair_ledger=1 raw_legacy_fallback=0 lookahead_default=128 max_lanes=256 groups_cap=512 grant_cap=1073741824 target_max=100000000 w48_read_staging=1 w49_wires_run_overlap=1
PASS range-fragment journal: exact=ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c groups=16 refusals=plan/Wires/groups/chi/writer-mode/journal/group-log
CARRY_FREE_SELFTEST_PASS styles=2 strides=4..10 cases=14 ranges=1729 open_seams=1519 fresh_seams=210 refusals=7 byte_identity=1 section_identity=1
BOUNDARY_SELFTEST_PASS cases=2 fragments=237 open_ranges=231 zero_run_ranges=174 split_blocks=7 max_ranges_per_block=18
```
No `PFP_WIRES_RUN_FALLBACK` line appears in any pipeline arm
(0/3 arms). `ONE_EXPANSION_GRID` remains primary for every range
(`checked=16/160/512`, `fallback=0`, `ownership=1`, `position_reads=0`,
`cache_verify_mismatches=0`, `closed_runs == Wires runs`,
`m11_samples_seed` 603,868 / 5,750,573).

## 4. Measured wall / CPU / occupancy / RSS / pool peak vs W62/W69

Load is `loadavg(1m)` before -> after; timings are contended observations.
The 100 MB pair ran back-to-back at load 12-14. The 1 GB pipeline160 table
lists the two matched-start-load pairs from the repeat set (four baseline/final
runs are in `logs/`); the 1 GB wide256 pair is separate.

### 4.1 100 MB pipeline16 (clean low-load pair)

| quantity | W62 baseline | W81 final | delta |
|---|---:|---:|---:|
| wall / user+sys | 22.41 s / 244.65 s | 21.33 s / 241.57 s | -4.8% / -1.3% |
| stream_wall / stream CPU | 16.853 / 202.887 s | 15.696 / 199.932 s | -6.9% / -1.5% |
| avg cores / printed lane_occupancy | 12.038 / 0.6641 | 12.738 / 0.6878 | +5.8% / +3.6% |
| max RSS / pool peak | 2,099,912 KiB / 47,240,059 | 2,083,748 KiB / 46,937,437 | -0.8% / -0.6% |
| tiles / tile_plan_s | 62,021 / 0.164 | 11,716 / 0.033 | -81.1% / -79.9% |
| expand_threads | 16 | 16 | unchanged |
| pool cap | 47,981,648 | 47,981,648 | unchanged |

### 4.2 1 GB pipeline160 (matched-start-load pairs)

| quantity | baseline pair1 (load 72.9->88.0) | final pair1 (73.0->90.8) | delta | baseline pair2 (96.4->106.3) | final pair2 (106.3->97.7) | delta |
|---|---:|---:|---:|---:|---:|---:|
| wall | 90.64 s | 83.21 s | -8.2% | 91.80 s | 88.04 s | -4.1% |
| user+sys CPU | 8,763.86 s | 7,536.49 s | -14.0% | 9,103.71 s | 7,949.85 s | -12.7% |
| stream_wall | 41.804 s | 35.684 s | -14.6% | 43.361 s | 37.291 s | -14.0% |
| stream total CPU | 6,115.43 s | 4,914.12 s | -19.6% | 6,447.80 s | 5,257.02 s | -18.5% |
| avg cores | 146.29 | 137.71 | -5.9% | 148.70 | 140.97 | -5.2% |
| max RSS | 11,284,524 KiB | 11,335,584 KiB | +0.5% | 11,268,132 KiB | 11,293,148 KiB | +0.2% |
| pool peak / cap | 189,642,823 / 192,879,200 | 190,680,496 / 192,879,200 | +0.55% | 189,574,941 / 192,879,200 | 189,388,550 / 192,879,200 | -0.10% |
| tiles / expand_threads | 603,876 / 128 | 115,124 / 160 | -80.9% / +25% | 603,876 / 128 | 115,124 / 160 | -80.9% / +25% |
| pipe_block_s / drain_wait_s / merge_s | n/a | 2,138.3 / 35.6 / 0.91 | profiling | n/a | 2,237.4 / 41.3 / 1.05 | profiling |

For reference the lowest-load baseline run (start load 14.1) had user 6,839.7 s
/ stream wall 35.803 s / stream CPU 4,670.3 s / avg cores 130.45; no W81 run
started at that low load (the four final runs started at 61.0, 61.0, 73.0 and
81.7/106.3), so we do not claim a clean-host ratio from that single point.
The deterministic work changes are independent of load: tiles -80.9%,
tile_plan_s 15.3-22.5 -> 5.2-5.5 s, expand_threads 128 -> 160, and the
W62 `Q=3,K=2048` grain-8192 ablation had drain_wait_s 294.4 s vs 35.6-41.3 s
in the committed `Q=4,K=4096` build.

### 4.3 1 GB wide256 lowgrant (512 ranges / 256 lanes, 64 MiB lane grant)

| quantity | W62 baseline (load 90.6->88.6) | W81 final (82.6->129.6) | delta |
|---|---:|---:|---:|
| wall / stream_wall | 144.29 s / 40.241 s | 136.32 s / 38.621 s | -5.5% / -4.0% |
| user+sys CPU | 16,196.65 s | 17,038.41 s | +5.2% (final ran at higher load) |
| stream total CPU / avg cores | 5,365.33 s / 133.33 | 6,660.10 s / 172.45 | +24.1% / +29.3% |
| tiles / tile_plan_s / expand_threads | 604,712 / 20.97 / 128 | 116,051 / 10.80 / 256 | -80.8% / -48.5% / +100% |
| emit_before_all_scans / pending_peak / ready_queue_peak | 388 / 163 / 147 | 393 / 159 / 143 | +5 / -4 / -4 |
| max RSS / pool peak | 13,708,988 KiB / 307,853,759 | 13,813,560 KiB / 305,459,173 | +0.8% / -0.8% |
| pipe_block_s / drain_wait_s / merge_s | n/a | 3,479.8 / 39.3 / 3.37 | profiling |

Baseline wide256 was the arm that first exposed the slot-reuse race under load
399-420 (`raw_rank_view64 refused: shared planner job index`, rc=75); the W81
generation barrier makes the 512-band/256-lane arm complete exact and clean.
Baseline pool cap 308,640,512, final pool cap identical; the peak retained
fraction is 99.7% / 99.0% respectively (pool remains the dominant memory bound).

### 4.4 Same-plan retained comparisons and retained pins

* 1 GB retained160 (same plan as pipeline160, grant/cap 1 GiB; load 90->129):
  user+sys **8,845.83 s**, wall **90.57 s**, Wires phase 44.08 s
  (`retained_scan 26.85 + replay 16.45`), `replay_expand_s 2,092.69`,
  max RSS **32,129,580 KiB (~30.6 GiB)**, pin `5aa10bac…`, 802/802 artifacts identical to
  pre-W81 baseline. The W81 pipeline160 same plan uses ~11,316,864 KiB (~10.8 GiB) RSS (2.84x
  lower; shared pool vs retained lane arenas) and measured 7.3-7.9 k s whole-run
  CPU; the retained arm's load was higher at the end, so this is an
  observation, not a controlled speed claim. The W62 README's ~1.3x pipeline
  CPU overhead was measured against different plans/loads; with matched plans
  and W81 work reduction, no positive pipeline CPU overhead was observed.
* Retained pins unchanged: 100 MB16 pin `ee8d83b1…` (user+sys 197.18 s, wall
  17.74 s, RSS 3,129,132 KiB, 82/82 W70 artifacts), 100 MB128 pin `ee8d83b1…`
  (245.87 s, 20.14 s, RSS 3,003,060 KiB, 642/642), 1 GB142 pin `5aa10bac…`
  (3,558.54 s, 266.32 s, RSS 11,498,556 KiB, 712/712; batches=3).

## 5. 100 GB projection (directional; no 100 GB run)

Basis: final 1 GB pipeline160 clean run (`rows=1,000,000,665`,
`order_desc=938,179,281`, `jobs=2,118`). Active stage times are
order+grid+tile = 2,979.0 s, expansion excluding `pipe_block_s` = 1,697.0 s,
sink put excluding `drain_wait_s` = 359.2 s, merge = 0.93 s; these sum to
~4.8 k s vs measured process CPU 4.62 k s (within contention noise).
Projecting descriptor-bound order/grid/tile by the descriptor ratio 90.565
(conservative upper bound; per-job fixed work grows only 4.80x) and
row-bound expansion/sink by the row ratio 100.0 gives:

| projection | W81 estimate | W69 W62 baseline |
|---|---:|---:|
| stream CPU (work) | ~475,000 s | 588,565 s measured (0.81x) |
| Wires+Run wall (avg cores 104.5 lost-load to 140 W81) | **3.4-4.6 k s** | 5,752.1 s (0.59-0.79x) |
| range-fragment portion | **7.5-8.6 k s** | 9,812.5 s (0.76-0.88x), 1.13-1.30x one-day |
| full ordinary default | **11.2-12.3 k s** | 13,517 s (0.83-0.91x), 1.69-1.86x one-day |
| tiles | ~10.4 M | 51.84 M (-79.9%) |
| expansion threads | 256 (16 slots x 16) | 128 (+100%) |
| pipe ring memory bound | 92.3 MB (256 x 360,448 B) | ~33 MB (Q=3,K=2048 at 128) |
| pool cap / upper bound | 5,658,841,344 slots / 135.8 GB | unchanged |
| RSS | ~W69 450.7 GB (pool-dominated; -~5 GB PipeTile transient, +0.07 GB ring) | 450.7 GB |

This is still above the 6,606 s one-day budget (full ~1.7-1.9x); W62/W81
Wires+Run is no longer the sole blocker (Route 2,124 s, prep 3,704 s and the
W63 assembly regression remain). The projection ignores 100 GB host contention
and is not a gate claim.

## 6. Residual risks / blockers

1. **No 10 GB/100 GB run** (lane instruction; W76 full-100 GB active). All
   scale statements are projections from exact 100 MB/1 GB arms.
2. **Shared-host load swings**: recorded load ranged from 10 to ~400 during
   this lane; wall and even user CPU vary substantially with co-tenant cache
   pressure. Matched-start-load pairs and deterministic work counts are the
   basis of the deltas; the single lowest-load 1 GB baseline point (load 14)
   has no equal-load final point, so no clean-host speedup ratio is claimed.
3. **Pipe ring memory**: `Q=4,K=4096` raises per-worker in-flight row memory to
   ~360 KB; bounded by 16 slots x 16 team = 256 workers = 92.3 MB, but it is a
   new fixed term in the pipeline (not charged to the existing lane rows
   floor; pool cap and lane arenas are unchanged). Monitor in the next full
   gate.
4. **Race fix**: the W62 slot-reuse race was observed once in baseline under
   load 399-420; the W81 generation barrier is verified by exact pins and
   512-band/256-lane completion under load 82-130, but this is a threading
   change and should get a review/soak in the next full run.
5. **`RANGE_FRAG_JOB_PIPELINE` gained four diagnostic fields** (no new
   flags/gates); existing W62/W49 gate parsers accept them, and all three W62
   gates passed.
6. **W63 assembly regression and W64 vocab/prep** are untouched and still
   block one-day; no Emender/Tier1/Tier2/Architecture-B/token-view change.

## 7. Files, identity and reproduce

Changed source (commit `4fa3e5445dc8d6aa3e6a99282ae215a7dbcd3576`, see `identity/source-commit.txt`):
* `xsa/runtime/pfp/job_order_pipeline.hpp` — pipeline tile grain, Q/K ring,
  lock-scope/bulk drain, cv split, generation barrier, merge direct-DerivedWires,
  adaptive team, profile counters.
* `xsa/runtime/pfp/range_fragment.cpp` — `FragRowSink::put_rows` bulk packet
  path + output diagnostic fields.
* `xsa/runtime/rolling/finite_emit64.hpp` — optional `grain` argument to
  `plan_direct_tiles` (default unchanged).

Identity: `identity/version.json` (final: source_sha256, bundle, git dirty),
`identity/version-base.json`, `identity/xsa-{base,final}.sha256`,
`identity/source.sha256`, `identity/build-final.log/.rc`.

Logs: `logs/<arm>/{time.txt,load-before.txt,load-after.txt,command.txt,
index.sha256,index.size,rc.txt,stages.stderr}`, `logs/w62-*.log`,
`logs/artifact-parity.log`, `logs/verify-wires-100m*.stderr`,
`logs/rf-100m16.{log,stderr,time}`, `logs/ev-100m16/`,
`logs/w49-unit.log`, `logs/fast-stack-guard.log`, `logs/rf-selftest.log`.
Metrics: `metrics/metrics.json` (all 17 arms, matched deltas, W62/W69
reference, 100 GB projection); `scripts/parity.py`; `scripts/build_metrics.py`.

Reproduce: see `commands.txt`; gates were run from the worktree with
`python3 xsa/tests/single_order_phase_w62_gate.py ...` and
`python3 xsa/tests/range_fragment.py ...` as listed there.
