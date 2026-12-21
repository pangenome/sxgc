# W110 — Wires+Run GridAccum/seam/sink/occupancy optimization (ordinary default byte path)

Base: `main` `c5e6564efc42c6fc3750a7b1c5796266ed0e841d` ("docs: record W109 7,839s
measured gate and W110 Wires+Run focus"). Isolated worktree; one writer; **no
push/merge**. Scope: ordinary default byte `xsa build` Wires+Run only; no
token/XSTK2/A10/A10-plan edits, no hidden flags/env opt-ins or alternate product
paths, no guard evasion, no 100 GB run, no Pile/serving/scale work. Every build
and measurement used `env -i` with no `XSA_BUILD_*`, `PFP_*` or `ONE_EXPANSION_*`
variables; every ordinary-default arm was the unflagged command `xsa build RAW
--docs-map MAP -T SCRATCH -o OUT` (`-v` only for stage logs). All changes are
unconditional default-path work; exact pins, plans, columns, range/context
invariants and artifacts are preserved.

## 0. Result in one paragraph

A temporary uncommitted profile of the ordinary-default 1 GB job-pipeline arm
and 1 GB/10 GB ordinary-default builds identified four bounded exact Wires+Run
costs and kept the W109 100 GB ledger (`grid_s` 217.4 k thread-s, `expand_s`
552.0 k, `sink_s` 107.9 k, `drain_wait_s` 70.5 k, `pipe_block_s` 264.4 k, child
CPU 45.9 k) in view: (1) GridAccum resolved the tail/head witness position
immediately on every sweep raise even though only the last raise per code
survives in the derived Wires state (`run_position_reads` 375.2 M at the 1 GB
job-pipeline arm, 3.55 B at 10 GB); (2) GridAccum and `expand` each re-resolved
the exact key span of a group's first slot after a boundary fallback comparison
(`slot_cmp_known == 2`) and compared 16 already-proven equal stored bytes again
(`span` logical count unchanged); (3) GridAccum allocated per-tie stream/heap/
homogeneous endpoint vectors for every one of 31.5 M tie groups at 1 GB (2.9 B
at 100 GB) and unpacked each tie descriptor twice; (4) the job-pipeline worker
row pipes held only 4 packets (1.3 tiles) so tile-cost skew blocked producers
(`pipe_block_s` 511 thread-s of 1,527 expand thread-s at 1 GB) and the range
coordinator waited on them; and the context child's sideband loop copied a
zeroed 9-byte prefix and used `BufReader::read_exact` per row. W110 implements
the deferred-witness sweep, cross-group span carry with exact `known+16` suffix
comparison, reusable GridAccum tie scratch, a deeper bounded worker row pipe
(Q 4 -> 8, +92 MiB fixed in-flight row memory), fixed-width `xsacol` column
loads, and an in-place context sideband carry with the row LCP hint and a
single per-row document hash. **Measured honestly on this shared host** (load
recorded per arm): at the matched 1 GB 512-range/256-lane job-pipeline arm
(100 GB-path proxy) `grid_s` fell **0.859x/-14.1%** (718->617 / 727->624),
`run_position_reads` **375,191,956 -> 21,245** (with `sweep_witness_raises`
and every other grid semantic counter unchanged), `pipe_block_s`
**0.348x/0.440x**, `sink_s` 0.934x/0.986x, `emit_wall_sum` 0.956x/0.995x,
Wires+Run total CPU **0.944x/0.959x** (mean **-4.9%**) and stream wall
0.966x/1.003x (second pair ran under higher load); overall arm wall 0.984x
(89.00->87.56 s) and 1.056x (87.14->92.05 s, cand load 107->128 vs 84->119).
On the ordinary default pins: 1 GB Wires+Run **43.22 -> 40.38 s (0.934x)**,
whole wall 66.36 -> 62.77 s (0.946x), CPU 3,548 -> 3,249 s (0.916x); 10 GB
Wires+Run **658.51 -> 615.96 s (0.935x)**, wall 887.95 -> 850.00 s (0.957x),
CPU 0.999x (load differed), context-child feed 2,761 -> 2,620 s (0.949x); 100 MB
Wires+Run 11.03 -> 11.08 s (unchanged within load noise; grid_cpu 22.2 -> 19.1 s,
context feed 13.2 -> 10.4 s). Exact pins unchanged: 100 MB `ee8d83b1…`/91,598,584 B,
1 GB `5aa10bac…`/846,903,896 B, 10 GB `5f133df3…`/7,780,454,408 B, external
`cmp_rc=0` on every arm; artifact parity **84/84, 714/714, 2,564/2,564,
2,564/2,564** byte-identical (including all `full/range.*/tail` context
partials); W62 gate PASS with `baseline_artifacts=identical`; guard, helper
selftest, W49 unit, one-expansion test, journal/refusals pass; cargo tests
`145 passed; 5 failed; 2 ignored` — the same five pre-existing failures as
merged main. Honest 100 GB projection from the job-pipeline proxy (no 100 GB
run): Wires+Run total CPU 450.8 k -> **~428.7 k (-4.9%)**, Wires+Run stream
**~3,786 s** (0.951x; conservative emit-wall-scaled floor ~3,884 s), full
ordinary default **~7,595–7,745 s** (1.150–1.172x the 6,606 s one-day budget,
remaining gap **~990–1,140 s**). One-day is **not** met and not claimed. Raising
active range slots 32 -> 64 (with Q4 and with Q8) was measured and rejected:
stream wall regressed to 26.82 s / 25.61 s (avg cores 90/88), because doubling
concurrent range slots doubles child spawns and halves per-range expansion
teams; active_range_cap stays 32. The cross-stage key-group marker needed to
remove the remaining duplicated `expand` boundary/seam comparisons requires a
bounded 1-bit-per-slot marker budget (2.76 MB/lane worst case inside the
already-declared 8 MiB LANE_MARGIN, or 707 MB at the 100 GB pool cap) that is
not charged in the current grant; it is documented here as the next design,
not silently allocated.

## 1. Profiling the ordinary-default Wires+Run path

Temporary uncommitted instrumentation (removed before the candidate diff): job-,
coordinator-, child- and expansion-level `CLOCK_THREAD_CPUTIME_ID` timers in
`one_expansion_grid.hpp`, `finite_emit64.hpp` and `job_order_pipeline.hpp`; the
child processes already print `XSA_FINISH_TIME` and `SIDEBAND_TIME` in their
per-range stderr logs. Per-group timers were tested and discarded because
`clock_gettime`/`rdtsc` overhead dominated at 10^9 groups; the reliable split
is job-level thread CPU plus deterministic work counters.

### 1.1 1 GB job-pipeline arm (512 ranges, 256 lanes, target 500000, grant/cap 64 MiB) base split

| component | CPU (summed over threads) | work counters (base) |
|---|---:|---|
| order + gather + sort (`order_cached`) | 792–1,045 s (load-dependent) | 938,179,281 descriptors; 30.18 M exact cached runs + 203 live runs >8192; 938 M monotonic checks |
| GridAccum (`process_job` + `finish`) | 726–752 s (grid_cpu_s) | 798.6 M seams/groups; 741.8 M pos + 25.3 M zero singletons; 31.47 M ties (20.92 M homog / 10.55 M mixed); 194.8 M successor reads; 228.6 M heap ops; 375.2 M `run_position_reads`; 375.2 M `sweep_witness_raises`; 86.5 M lce / 56.6 M prev_lcp |
| expansion (`expand<0>`) | 762–1,013 s (includes pipe blocking) | 1,000,000,665 rows; 116,051 tiles |
| coordinator sink/encode/drain/merge | 166 s CPU | `sink_s` 388–395 thread-s: `drain_wait` 144–155, `cat_wait` 25–30, put/encode ~215; `coord_finish` 58 (capsule resolve + sealed chi chunk merge/verify) |
| child processes (writer + context) | 342–356 s | writer rows 0.147 s/range + chi 0.081; context feed 0.401 s/range, read(blocked) 0.385; 718,822 runs + 1,953,126 rows per range |
| whole Wires+Run stream wall / CPU / avg cores | 19.05–19.16 s / 3,141–3,152 s / 165 cores of 256 | `lane_occupancy` 0.645–0.651 |

Wall structure at 1 GB: 32 active ranges x 16 waves x ~0.98 s emit wall =
15.6 s; emit wall per range = sink 0.76 s (`drain_wait` 0.28, put/encode 0.45
which is mostly pipe-blocking on the slower context child 0.40 s CPU, `cat_wait`
0.05) + ctor/finish 0.22 s (0.11 CPU capsule/chunk merge + child exit wait).
`pipe_block_s` was 460–511 thread-s (65% of non-blocked expansion) with
lookahead only ~1.3 tiles per worker at Q=4.

### 1.2 Ordinary-default 1 GB / 10 GB base observations

- 1 GB default (142 retained ranges, no job pipeline): Wires+Run 43.22 s =
  retained scan 21.90 s + replay 17.02 s + plan 3.33 s; `grid_cpu_s` 475 s;
  `run_position_reads` 375.2 M; context feed 150.96 s; writer rows 86.51 s.
- 10 GB default (395 retained + 117 oversize ranges, W49 fallback):
  `wires_s` 381.61 + `run_s` 276.90 = 658.51 s; retained scan 158.75,
  oversize scan 76.59, replay 124.17, run re-order/expand wall 103.02;
  `grid_cpu_s` 9,225.9 s; `run_position_reads` 3,552,786,462 with
  `sweep_witness_raises` 3,552,784,523; context feed 2,760.9 s; writer rows
  925.3 s. Grid semantic counters: 6.84 B pos + 234 M zero singletons,
  307.3 M ties, 2.45 B successor reads, 3.21 B heap ops.
- 100 GB W109 ledger for reference: Wires+Run session 4,123.393 s (stream
  3,980.341 s), total CPU 450,800.8 s, avg cores 113.26, `order_s` 117,928,
  `grid_s` 217,417, `expand_s` 552,016, `sink_s` 107,861, `drain_wait_s`
  70,481, `pipe_block_s` 264,372, child CPU 45,944, `run_position_reads`
  32,176,741,158, `sweep_witness_raises` 32,176,699,981.

## 2. Changes (source diff: 7 files, +199/-77)

All edits are in the unconditional default byte path. No flag, env switch,
alternate builder, product path, credit formula, grant, target, worker/lane
count, plan or artifact format is added or changed.

* `xsa/runtime/bit6/one_expansion_grid.hpp`
  * **Deferred witness positions.** `advance_mid` no longer resolves
    `view_.position()` on every raise of `rr_pos[s.p]`/`rr_pos[r.code]`; it
    records the exact `TailRef` (`last_tail_ref_` / `r.head_ref`) and
    `finish()` materialises the surviving <=256 refs once. The heap/rr_len
    transitions, column-0 rule, `sweep_witness_raises` count, and the final
    `DerivedWires.cold` (`rr_len/rr_pos/rr_act/m/p/p_sa_last/previous_interior/
    first`) are identical; only the exempt `run_position_reads` work counter
    drops (375.2 M -> 21,245 at the 1 GB arm; 3.55 B -> 2,762 at 10 GB).
  * **Key-span carry across group boundaries.** The group's key span now lives
    across the outer loop; when a boundary fallback comparison
    (`slot_cmp_known == 2`) breaks on the next distinct key, the resolved span
    of that next slot is carried into the next group's seam/boundary step
    instead of being resolved again. When `rel == 2`, both slots are proven to
    share 16 equal stored bytes past `known`, so `suffix_less` starts at
    `known + 16` (only when `key_meta_` supplies the proof, else `known`).
    `span` is a logical call counter and is unchanged; no decision changes.
  * **Reusable tie scratch.** `TieStream`, `Entry`, `tie_streams_`, `tie_heap_`,
    `homog_head_`, `homog_tail_` are members reused across tie groups (no
    per-tie `std::vector`/`priority_queue` allocation at 31.5 M ties/1 GB);
    each descriptor is unpacked once per tie (offset stored on the stream);
    the min-heap uses `std::push_heap`/`std::pop_heap` with the same comparator
    and the same `heap_ops` increments, so pop order and counters are identical.
* `xsa/runtime/rolling/finite_emit64.hpp`
  * `expand<MODE>`: same cross-group key-span carry and `known + 16` suffix
    compare when `slot_meta` proves 16 equal bytes; every emitted row, run,
    seam, counter and assertion unchanged.
* `xsa/runtime/rolling/raw_rank_view64.hpp`
  * `Column::get/set` use `xsacol::load/store` width switch (single inline
    load for the common 4/5-byte widths) instead of runtime-length
    `std::memcpy`; identical little-endian column bytes.
* `xsa/runtime/pfp/job_order_pipeline.hpp`
  * `TeamRowPipe::Q` 4 -> 8 packets per worker (K=4096 unchanged): two whole
    tiles of lookahead per worker, bounded in-flight row memory 256 lanes x
    720 KiB = **184 MiB fixed** (was 92 MiB; not corpus-proportional, no
    credit/geometry change); ordered tile drain contract, packet headers, row
    bytes and counters unchanged; `pipe_block_s` 511 -> 165/202 at 1 GB.
* `xsa/src/ctx.rs`
  * `DocAcc` keeps unused `small` slots at a `u32::MAX` sentinel so the
    `<= DOC_SMALL (8)` document check is a fixed 8-slot branchless scan, and
    `feed` computes `doc_hash(doc)` once per row (`add_pre`) instead of once per
    context level; `encode_docacc`/`merge_docs` canonicalise unused/merged-over
    slots back to zero so partial/tail bytes are byte-identical to base.
  * Builder stores the previous prefix in a fixed `[u8;65]` + length (no
    per-row `Vec` clear/extend) and accepts an exact `lcp_hint` (`feed_with_lcp`)
    used by the sideband producer; `feed()` keeps the byte-compare path for all
    other callers.
* `xsa/src/build_pfp/m20.rs`
  * sideband loop keeps a 1 MiB read buffer and updates the 9-byte carry prefix
    in place (no zeroed prefix per row, no `BufReader::read_exact` per row); it
    passes the row frame's exact `h` as the LCP hint when document elision is
    off (flags=0 producer); elide path still sets the elided byte to 0 and uses
    the byte-compare feed.
* `xsa/src/build_pfp.rs`
  * `Docs::load` fail-closed refusal if document count reaches `u32::MAX`
    (explicit invariant for the sentinel; 6,979 documents at 100 GB, 170 k at
    1 GB; never triggered on the fixtures).

### 2.1 Memory / credit accounting

* No new corpus-proportional RAM. GridAccum tie scratch is bounded by the
  largest tie group in the current job/range and freed with the accumulator;
  deferred witness refs are 256 x 24 B per GridAccum.
* `TeamRowPipe` Q=8 adds **+92 MiB fixed** global in-flight row memory
  (256 pipes x 360 KiB extra; 184 MiB total). It is a fixed per-worker bound,
  not charged in the lane budget (as the prior 92 MiB was not) and is reported
  here explicitly.
* `ctx.rs` `prev` is 65 B inline (replacing a tiny Vec); `DocAcc` size is
  unchanged; `m20` sideband buffer is 1 MiB per child as before.
* No grant, target, slot_cap, worker/lane/range count, credit formula or
  journal/artifact format changed.

### 2.2 Rejected experiment: raising active range slots 32 -> 64

At the 1 GB job-pipeline arm, `slot_count` cap 64 (adaptive team 4, still 256
expansion threads) regressed the stream wall to **26.82 s** (Q=4) and
**25.61 s** (Q=8) vs 19.0 s base: `emit_wall_sum` 1,454 / 1,396 thread-s
(2.84 / 2.73 s per range), `cat_wait_s` 698 / 682, `drain_wait_s` 408 / 374,
`avg_cores` 89.8 / 87.9, ordering `last_scan_end_s` 25.0 / 23.9 s,
`ready_queue_peak` 138 / 139. Doubling active ranges doubles concurrent child
spawns and halves workers per range; the coordinator stalls waiting for tile
owners while producers/tile pipes cannot run ahead. Rejected; active range cap
remains 32 (W89 bound). The Q=8 pipe depth alone was retained after A/B pairs
(stream 18.28/17.93/18.03 vs 18.31/18.29/19.46; `sink_s` 360–366 vs 379–410;
`drain_wait` 123–132 vs 137–160; `pipe_block` 163–178 vs 436–494; `emit_wall`
474–478 vs 488–522).

## 3. Paired measurements (shared host; loadavg recorded per arm)

All arms ran sequentially on the same host/binaries/inputs; no other W110
benchmark ran concurrently. Pins, plans, counters and artifacts are
deterministic; wall/CPU are shared-host observations. `cpu = user+sys` from GNU
time. Full arms use fresh scratch and the certified reference container with
external `cmp`.

### 3.1 Ordinary default `xsa build RAW --docs-map MAP -T SCRATCH -o OUT -v`

| fixture | arm | wall s | user+sys CPU s | max RSS KiB | load1 before -> after | pin / cmp |
|---|---|---:|---:|---:|---|---|
| 100 MB (`real-v10-map100`) | base | 15.32 | 182.20 | 3,264,644 | 7.03 -> 10.22 | `ee8d83b1…` / 0 |
| 100 MB | cand | 15.48 (1.010x, higher load) | 178.06 (0.977x) | 3,262,152 | 16.02 -> 18.55 | `ee8d83b1…` / 0 |
| 1 GB (`rolling-build-1g`) | base | 66.36 | 3,548.04 | 49,977,500 | 11.52 -> 43.40 | `5aa10bac…` / 0 |
| 1 GB | cand | **62.77 (0.946x)** | **3,249.31 (0.916x)** | 50,000,752 | 119.61 -> 82.83 | `5aa10bac…` / 0 |
| 10 GB (`pf-10gb` + `pilemap100`) | base | 887.95 | 79,661.14 | 232,878,380 | 111.61 -> 52.22 | `5f133df3…` / 0 |
| 10 GB | cand | **850.00 (0.957x)** | 79,585.25 (0.999x) | 232,840,600 | 77.08 -> 50.70 | `5f133df3…` / 0 |

Note the 1 GB candidate arm ran at much higher start load than its base (119.6
vs 11.5, ending 82.8 vs 43.4) and still improved; 100 MB candidate ran at
higher load and is neutral on whole wall while its Wires+Run sub-stages
improved. 10 GB base started at higher load (111.6 vs 77.1); whole-command CPU
is neutral within contention while Wires+Run wall fell 6.5%.

### 3.2 Ordinary-default Wires+Run stage components

| stage | 100 MB base -> cand | 1 GB base -> cand | 10 GB base -> cand |
|---|---:|---:|---:|
| Wires+Run session (`wires_s+run_s`) | 11.034 -> 11.075 (1.004x) | 43.216 -> **40.382 (0.934x)** | 658.512 -> **615.957 (0.935x)** |
| `wires_s` | 11.034 -> 11.075 | 43.216 -> 40.382 (0.934x) | 381.609 -> 356.076 (0.933x) |
| `run_s` | ~0 -> ~0 | ~0 -> ~0 | 276.902 -> 259.881 (0.939x) |
| oversize scan | — | — | 76.590 -> 68.520 (0.895x) |
| retained scan | 3.987 -> 4.035 | 21.901 -> **18.161 (0.829x)** | 158.753 -> **138.750 (0.874x)** |
| replay | 6.358 -> 6.383 | 17.015 -> 17.275 (1.015x) | 124.167 -> 127.940 (1.030x, load) |
| run re-order/expand wall | — | — | 103.015 -> 96.200 (0.934x) |
| `grid_cpu_s` (ONE_EXPANSION_GRID) | 22.20 -> 19.11 (0.861x) | 475.03 -> **359.68 (0.757x)** | 9,225.89 -> **7,603.01 (0.824x)** |
| `run_position_reads` | 39,224,830 -> 77 | 375,182,083 -> 759 | 3,552,786,462 -> **2,762** |
| `sweep_witness_raises` | identical | identical | identical 3,552,784,523 |
| context child `feed` sum s | 13.19 -> 10.40 (0.788x) | 150.96 -> **141.74 (0.939x)** | 2,760.91 -> **2,619.89 (0.949x)** |
| writer child `rows` sum s | 10.03 -> 8.77 | 86.51 -> 87.99 | 925.32 -> 937.77 |
| writer child `chi` sum s | 2.93 -> 3.00 | 28.38 -> 28.56 | 273.16 -> 279.29 |

Artifact parity is exact on all three scales (see §5), so the replay latency
variance is shared-host observation, not changed work.

### 3.3 1 GB 512-range/256-lane job-pipeline arm (the measured 100 GB-path proxy)

`xsa build --pfp RAW --docs-map MAP --range-native-internal COLS
--range-native-work W --range-native-fragments --range-native-groups 512
--range-native-workers 256 --range-native-expand-lanes 256
--range-native-target 500000 --range-native-grant 67108864
--range-native-cap 67108864 --range-native-fold-credit 1073741824
--expected-sha 5aa10bac… --expected-size 846903896`
(prebuilt exact 1 GB columns; arm output pin `5aa10bac…` exact).

| quantity | pair 1 base -> cand (ratio) | pair 2 base -> cand (ratio) |
|---|---:|---:|
| load1 before -> after | 49.19->107.52 / 18.19->107.09 | 132.06->119.22 / 107.09->128.72 |
| stream wall (`RANGE_FRAG_OVERLAP_PHASES`) | 19.048 -> **18.400 (0.966x)** | 19.085 -> 19.136 (1.003x) |
| Wires+Run total CPU (`proc+child`) | 3,141.5 -> **2,965.3 (0.944x)** | 3,152.0 -> **3,021.6 (0.959x)** |
| proc CPU / child CPU | 2,785.0/356.5 -> 2,644.0/321.3 | 2,813.2/338.7 -> 2,680.7/340.8 |
| avg cores / lane_occupancy | 164.9/0.651 -> 161.2/0.574 | 165.2/0.646 -> 157.9/0.565 |
| `order_s` | 919.67 -> 896.16 (0.974x) | 929.73 -> 925.66 (0.996x) |
| `grid_s` (grid_cpu_s) | 718.30 -> **617.51 (0.860x)** | 726.57 -> **624.09 (0.859x)** |
| `tile_plan_s` | 11.33 -> 11.16 | 10.78 -> 10.94 |
| `expand_s` (includes wait) | 1,527.21 -> 1,181.38 (0.774x) | 1,488.07 -> 1,205.57 (0.810x) |
| `pipe_block_s` | 510.99 -> **178.05 (0.348x)** | 459.59 -> **202.05 (0.440x)** |
| `sink_s` (incl `drain_wait`) | 395.18 -> 368.97 (0.934x) | 392.02 -> 386.70 (0.986x) |
| `drain_wait_s` | 144.45 -> 137.19 (0.950x) | 154.57 -> 137.03 (0.887x) |
| `cat_wait_s` | ~26 -> ~25 | ~30 -> ~27 |
| `emit_wall_sum` | 505.71 -> 483.46 (0.956x) | 503.72 -> 501.37 (0.995x) |
| `run_position_reads` | 375,191,956 -> **21,245 (-99.99%)** | 375,191,956 -> **21,245** |
| `sweep_witness_raises` / `span` | identical 375,176,780 / 1,066,734,474 | identical |
| GNU arm wall / arm CPU / max RSS | 89.00 s/11,311 s/14,534,796 KiB -> 87.56/11,568/14,649,420 | 87.14/11,241/14,461,320 -> 92.05/11,763/14,605,244 |

All `ONE_EXPANSION_GRID` semantic counters are byte-for-byte identical base vs
candidate at fixed geometry (only `grid_cpu_s`, `cert_cpu_s` and the exempt
`run_position_reads` differ): `rows=1000000666`, `local_runs=368036693`,
`closed_runs=368036627`, `ownership=1`, `m11_samples_seed=5750573`,
`view_ops=198688301`, `position_reads=0`, `pos_singletons=741837494`,
`zero_singletons=25336659`, `ties=31474599`, `homog_ties=20920479`,
`mixed_ties=10554120`, `successor_reads=194792878`,
`slot_cache_reads=912842622`, `after_head=938179281`, `span=1066734474`,
`heap_ops=228638164`, `cache_verify=109687`, `cache_verify_mismatches=0`,
`order_cached=912842622`, `order_monotonic_checks=938175456`,
`run_seam_calls=798648752`, `run_lce_calls=86538313`,
`run_prev_lcp_calls=56604583`, `homog_tie_endpoint_successor_probes=79101316`,
`homog_tie_second_tail_probes=1372480`, `run_seam_slot_cached=798644927`,
`sweep_witness_raises=375176780`. `order_desc=938179281`, `tiles=116051`,
`expand_rows=1000000665`, `rows=1000000665`, `phase_jobs=3825`,
`phase_m11=5750573`, `pool_cap=308640512` unchanged.

Interpretation: the deterministic wins are GridAccum (`grid_cpu_s` -14%,
deferred witness positions and span carry), pipe scheduling (`pipe_block_s`
-56–66%, `drain_wait_s` -11–15%, `sink_s` -1–7%), and child CPU
(`child_cpu_s` 0.90x/1.01x). Wires+Run CPU is 0.944x/0.959x and stream wall
0.966x/1.003x; the second candidate arm ran under a higher load peak (128.7 vs
119.2) and lower average cores (157.9 vs 165.2), which is why its wall is flat
while its CPU is still lower.

## 4. Exactness, invariants and validation

- **Canonical pins**: 100 MB `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`
  / 91,598,584 B; 1 GB `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`
  / 846,903,896 B; 10 GB `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`
  / 7,780,454,408 B. External `cmp_rc=0` on every base and candidate default arm
  and on the job-pipeline arms.
- **Artifact parity (base vs candidate, byte-identical)**:
  `ARTIFACT_PARITY ranges=16 compared=84 mismatches=0` (100 MB),
  `ranges=142 compared=714 mismatches=0` (1 GB),
  `ranges=512 compared=2564 mismatches=0` (10 GB),
  `ranges=512 compared=2564 mismatches=0` (1 GB job-pipeline arm) — includes
  plan/ranges/fragments/chi/tail/wires/carries/state direct-m1 checkpoint and
  directory. (The first candidate build leaked the in-memory `u32::MAX` DocAcc
  sentinel into unused slots of the 104-byte partial records; `encode_docacc`
  now canonicalises them to zero, restoring 2,564/2,564 identical tails.)
- **W62 single-order/one-expansion gate** with baseline:
  `SINGLE_ORDER_PHASE_W62_GATE_PASS pin=5aa10baceb00b657 size=846903896
  groups=512 jobs=3825 order_calls=3825 order_desc=938179281 run_order_calls=0
  expand_rows=1000000665 tiles=116051 pool_cap=308640512
  peak_retained_slots=305866559 boundary_probes=511 baseline_artifacts=identical`.
  It skips only timing keys and the exempt work counters (`run_position_reads`,
  `span`, `run_lce_calls`, `run_prev_lcp_calls`, `sweep_witness_raises`,
  `run_seam_slot_cached`, `cache_verify`) plus `grid_cpu_s`/`cert_*`.
- **Gates**: `DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1
  opt_in=0 …`; helper `BOUNDARY_SELFTEST_PASS cases=2 fragments=237
  open_ranges=231 zero_run_ranges=174 split_blocks=7 max_ranges_per_block=18`;
  `WIRES_RUN_TEST_PASS comparisons=ok refusals=ok failures=0`;
  `ONE_EXPANSION_TEST_PASS cases=5 failures=0`; `PASS range-fragment journal:
  exact=ee8d83b1… groups=4 refusals=plan/Wires/groups/chi/writer-mode/journal/
  group-log`.
- **Cargo tests** (`logs/gates/cargo-test.log`): `145 passed; 5 failed; 2
  ignored` — exactly the same five pre-existing baseline failures as merged
  main (`build_pfp::forward::tests::forward_dense_starts_giant_and_end`,
  `chain::tests::finish_as_gb_parses_and_defaults`,
  `chain::tests::skip_fit_check_is_the_flag_and_allow_infeasible_is_a_silent_alias`,
  `chain::tests::wit_ram_over_the_memory_cap_is_refused`,
  `qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2`);
  0 new failures.
- **No guard evasion**: no new flag/env/product path, no new artifact or scratch
  file shape, default commands remain ordinary `xsa build RAW --docs-map MAP -T
  SCRATCH -o OUT`, fast-stack guard passes, no plan/grant/target/slot change.
- **Variant checks (in `logs/` of this lane)**: Q=8 vs Q=4 A/B arms; slot 64
  with Q=4 and Q=8 rejected arms; all are recorded, not hidden.

## 5. Honest 100 GB projection (no 100 GB run)

W109 measured 100 GB baseline (ordinary default, base `2afa6a89`): full wall
**7,839 s** (1.1866x the 6,606 s budget, gap 1,233 s); Wires+Run session
**4,123.393 s** (stream 3,980.341 s); Wires+Run CPU **450,800.8 s**
(proc 404,856.3 + child 45,944.4); avg cores 113.26 (load peak 357.14). The
100 GB default uses the all-oversize job pipeline, so the 1 GB 512-range
job-pipeline arm is the shape proxy (its pool holds 33% of descriptors vs 6.7%
at 100 GB — a residual difference noted below).

Measured mean candidate/base ratios from the two 1 GB job-pipeline pairs:
total CPU **0.951x**, `grid_s` **0.859x**, `sink_s` **0.960x**, `drain_wait_s`
**0.918x**, `pipe_block_s` **0.394x**, `emit_wall_sum` **0.976x**, `order_s`
**0.985x**, child CPU **0.954x**. Applying them to W109:

| component | W109 100 GB | projection | note |
|---|---:|---:|---|
| total Wires+Run CPU | 450,800.8 s | **~428,700 s (-4.9%)** | CPU-scaled; also includes grid/child wins |
| `grid_s` | 217,417 | ~186,900 (-30.5 k) | deferred witnesses + span carry + tie scratch |
| `order_s` | 117,928 | ~116,200 | small (span carry) |
| `expand_s` active (wall minus pipe wait) | ~287,644 | ~287,000 | worker compute unchanged; wait falls |
| `pipe_block_s` | 264,372 | ~104,200 | Q=8 scheduling |
| `drain_wait_s` | 70,481 | ~64,700 | Q=8 scheduling |
| `sink_s` | 107,861 | ~102,800 | context feed -5% + encode |
| child CPU | 45,944 | ~43,800 | context feed/sideband |
| **Wires+Run stream wall** | **3,980.3 s** | **~3,786 s (0.951x; -195 s)** | CPU-scaled; emit-wall-scaled conservative floor **~3,884 s (-96 s)** |
| **full ordinary default** | **7,839 s** | **~7,644 s (CPU-scaled) / ~7,743 s (conservative)** | 1.157–1.172x budget; gap **~1,038–1,137 s** |

This is a **projection, not a 100 GB claim**; the 10 GB ordinary-default pair
measured Wires+Run **0.935x** (and 0.851x in an earlier lower-load pair), in
line with the 0.94–0.95x CPU estimate, but the 100 GB job pipeline has tighter
pool headroom and shared-host load. Even the optimistic CPU-scaled projection
leaves the one-day build **~1.0–1.1 ks** above the 6,606 s budget. One-day is
**not** unlocked by this lane.

## 6. Residual risks / next steps

1. **No 100 GB run** (lane instruction): all 100 GB numbers are arithmetic from
   paired 1 GB/10 GB arms plus W109 counters. The 1 GB job-pipeline arm's pool
   holds 168 range-loads vs ~34 at 100 GB, so pool fragmentation/dispatch
   pressure at 100 GB may dampen the scheduling gain (`pipe_block`/`drain_wait`)
   more than the CPU-side GridAccum/child wins; the CPU-scaled projection is the
   more conservative one for 100 GB.
2. **Shared-host load**: loadavg varied from 7 to 132 during this lane. The
   deterministic wins are the grid semantic counters/work reduction
   (`run_position_reads` 375.2 M -> 21 k; `grid_cpu_s` 0.86x) and scheduling
   counters (`pipe_block_s` 0.35–0.44x, `drain_wait_s` 0.89–0.95x). Wall/CPU
   ratios are observations, not quiet-window claims.
3. **Fixed in-flight row memory**: `TeamRowPipe` Q=8 raises the per-worker row
   ring from 4 to 8 packets: 256 x 720 KiB = **184 MiB fixed** (was 92 MiB). It
   is not corpus-proportional and not charged in the lane budget; a future
   accounting pass may prefer charging it in `emit_arrays`/lane margin.
4. **Cross-stage key-group marker (next design, not implemented)**: GridAccum
   and `expand` still both re-derive equal-key group boundaries for every job
   (a fallback compare per non-16-byte-decided boundary; 165.8 M at the 1 GB
   arm). The sort already computes exact spans; a 1-bit "group differs from
   previous sorted slot" marker set in `exact_sort_k12` would eliminate both
   duplicated boundary scans and the remaining `expand` seam/boundary compares.
   There is **no free `Slot.code` bit at 100 GB** (payload=50, key metadata
   occupies bits 50..55, symbol cache 56..63; payload is 40 at 1 GB, 46 at
   10 GB, 50 at 100 GB). The bounded design would allocate a marker array of
   1 bit per pooled slot: 2.76 MB/lane worst case for `slot_cap=22,104,849`
   (inside the already-declared 8 MiB `LANE_MARGIN`, but not currently charged),
   or 707 MB total at the 100 GB `pool_cap=5,658,841,344` (0.5% of slot bytes;
   corpus-credit-adjacent and **not approved here**). Until that marker budget
   is approved, the marker is documented only; this lane does not allocate it.
5. **Context child**: `feed_with_lcp` trusts the row frame's exact `h` as the
   prefix LCP (the `doc_elide` path keeps byte comparison; `feed()` keeps it for
   all other callers). Exact pins/artifacts verify this on 100 MB/1 GB/10 GB;
   an incorrect `h` would trip the builder's ascending/stack invariants or
   change the m20 member (both caught by the exact gate). `DocAcc` sentinel
   relies on document ids `< u32::MAX`, now a fail-closed refusal in
   `Docs::load`.
6. **Unchanged / out of scope**: token/XSTK2/A10/A10-plan, prep/vocab (W106),
   Route (W107), W49 fallback-path re-scan at 10 GB (`emit_ranges_with_engine`
   still re-scans 512 local Wires summaries in the run stage, ~150 s at 10 GB;
   the 100 GB job pipeline does not execute this path), fold/assembly tail
   (W108), Pile/serving/scale policy. `slot_count=64` (with Q4 and Q8) was
   measured and rejected; active range cap stays 32.

## 7. Receipt contents and reproduce

- `README.md` (this file), `scripts/{run_default.sh,run_wires_arm.sh,artifact_parity.py,collect_metrics.py,verify_bundle.py,verify_w110.py}`
- `identity/` (git head/status, base/candidate build logs/times, version JSONs,
  binary SHA-256, bundle path/verify, source diff patch)
- `logs/default/{base,cand}-{100m,1g,10g}/` (GNU time, load/free/df, rc, pin,
  size, cmp, scratch bytes, stderr, helper `stages/fold/assemble` stderr)
- `logs/wires-1g/{base,cand,base-b,cand-b}/` (1 GB job-pipeline arm logs/pin)
- `logs/artifact-parity-*.log`, `logs/gates/` (`guard.log`, `selftest.log`,
  `w49-unit.log`, `one-expansion-test.log`, `range-fragment-journal.log`,
  `w62-gate-1g-pipe256.log`, `cargo-test.log`), `logs/final_verify.log`,
  `logs/measurements-initial.log`
- `metrics/metrics.json`, `metrics/metrics-summary.txt`

```
# builds (no env gates)
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w110-target-final \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa

# ordinary default pins (scripts/run_default.sh <xsa> <work> RAW MAP REF 0-255 10 -v)
# 100 MB: /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/{raw,map}
# 1 GB:   /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/{raw,map}
# 10 GB:  /mnt/nvme2n1/erikg/pf-10gb.txt + /mnt/nvme2n1/erikg/pilemap100

# 1 GB job-pipeline arm
scripts/run_wires_arm.sh <xsa> <work> RAW <1g-cols> MAP 5aa10bac… 846903896

# gates
python3 xsa/tests/default_fast_stack_guard.py
python3 xsa/tests/single_order_phase_w62_gate.py --work cand-wires-1g \
  --baseline base-wires-1g --groups 512 --pin 5aa10bac… --size 846903896 \
  --raw-total 1000000665
python3 xsa/tests/range_fragment.py <xsa> --raw RAW100 --map MAP100 \
  --columns <100m-cols> --work /tmp/w110-rf-journal
g++ -O2 -std=c++20 -Ixsa/runtime xsa/tests/wires_run_overlap_test.cpp -o /tmp/w49 && /tmp/w49
g++ -O2 -std=c++20 -Ixsa/runtime/bit6 xsa/tests/one_expansion_test.cpp -o /tmp/oe && /tmp/oe
python3 scripts/artifact_parity.py --base <base-rf> --cand <cand-rf> --ranges N
python3 scripts/collect_metrics.py
python3 scripts/verify_w110.py   # W110_RECEIPT_VERIFY
```
