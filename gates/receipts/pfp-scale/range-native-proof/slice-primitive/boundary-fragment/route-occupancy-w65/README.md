# W65: Route root/refine occupancy and work reduction (default path)

Base: `main` `17d37a8301d8c5a145f92fda62c759a7bde440e4` ("docs: dispatch W60-W65
fleet for compact parse, rank store, single-order, assembly, Route"). Isolated
worktree only; one writer; **no push/merge**; **no Emender/Tier-2/Architecture-B
edits**; no new runtime gate, flag, alternate builder, or product behavior
control; single default `xsa build` path. No accepted M5/W37/W44/W45/W46/W47/
W48/W49/W52/W56/W57/W58/W59 artifact was modified or deleted. No full 100 GB
run was launched (exact 100 MB/1 GB full pins, 10 GB plan pin).

## 0. Result in one paragraph

W57's default full 100 GB Route build took 2,762.964 s: view 203.595 / Route
2,558.188, with root encode 343.405 s on only **89/256** lanes, refine decode
1,049.378 s at 116.63 avg cores, refine encode 1,102.234 s at 117.26 avg cores,
and lookahead witness sampling 22.494 s. Two exact, bounded changes remove the
largest occupancy losses in the default lookahead refine path and witness
sampling: (1) **chunked EF subrange decode** splits each lane's posting range
into deterministic equal chunks so heavy lanes (parent postings cluster in few
lane stripes, so a static one-thread-per-lane pass idles most of the team) are
shared across the team; (2) **staged output encoding** keeps W48's bounded read
staging and additionally stages each job's child EF streams into a bounded
arena, then writes each stream once instead of thousands of 4 KiB writes on the
shared payload inode; batch credit is balanced so no tiny tail batch runs at
6 threads. Witness sampling is now serial (deterministic lane order; the
per-parent 256-thread OpenMP region dominated its cost). All exact pins are
unchanged: 100 MB `ee8d83b1…` / 91,598,584 B, 1 GB `5aa10bac…` / 846,903,896 B,
10 GB plan `a25d7b66…`; named refusals, plan bytes, posting bytes, layouts and
counters are preserved. Paired 10 GB plan-only runs (built default `xsa`,
recorded load) show Route build **120.95 → 103.15 s (−14.7%)**, refine decode
**23.69 → 17.19 s (−27.5%, 143 → 243 avg cores on the existing process-CPU
counter)**, refine encode **33.07 → 20.68 s (−37.5%)**, write syscalls
**5.848M → 3.446M (−41.1%)**, witness **1.349 → 0.330 s (−75.6%)**, Route CPU
**17,940 → 15,671 s (−12.6%)**, max RSS **22.967 → 22.984 GB (+17 MB)**.
Root encode remained the credit-limited 89-lane write-bound phase at 100 GB;
this lane preserves it (no team-width rung change) and reports the trade
honestly. 100 GB Route projects from 2,763 s to ~2,045 s (conservative range
2,050–2,200 s, −20 to −26%); one-day remains blocked by Wires+Run (7,616 s).

## 1. Where Route occupancy/work was lost (W57 breakdown)

W57 full default 100 GB (`default-w47-w48-w49-full-100g-w57`):
`RANGE_FRAG_ROUTE_BUILD builds=1 wall_s=2762.964204`; `RANGE_FRAG_ROUTE_PHASES`
view 203.595 / route 2,558.188 / root_census 15.276 / root_plan 4.998 /
root_encode 343.405 / refine 2,187.764 (decode 1,049.378, encode 1,102.234,
space 3.506); `PFP_ROUTE_OCCUPANCY team=256 root_encode_lanes=89
root_encode_enc_type=512 root_encode_avg_cores=70.64 refine_decode_avg_cores=
116.63 refine_encode_avg_cores=117.26 refine_witness_s=22.493536
refine_encode_batches=595 refine_encode_threads_min=6
refine_waves_singletons=204 refine_encode_direct=0`;
`wchar=416,756,211,127 syscw=105,072,661`.

| area | loss mechanism | W65 action |
|---|---|---|
| **refine decode** | lookahead passes decode each parent's 256 lane layouts with static one-lane-per-thread; parent postings are lexically clustered, so the heaviest lane sets the wall and most threads idle (measured diagnostic base 10 GB lane-work ratio max/mean ≈5.6 and per-pass lane efficiency ≈0.52; decode 116.63 avg cores at 100 GB) | deterministic equal-posting chunk plan (`DecodePlan`) + exact `decode_chunk_batch` for main pass, stop extra pass (reusing the parent's bounds) and digit classify; original lane-static loop retained when no lane splits |
| **refine encode** | W48 staged reads but each child stream still `pwrite`s 4 KiB buffers on one shared XFS payload inode; same-inode write serialization limits throughput (microbench 4 KiB same-inode writes ~0.50 GB/s vs per-thread separate files fast; W57 syscw 105M) | stage each job's child low/high EF streams into a bounded `MemSink` arena (`PostingEncoder<8>`), then one contiguous `transfer` per stream; batch credit = encoder + staged source words + staged output words ≤ cap; balanced batch partition replaces greedy full-cap batches that left tiny tail batches (`threads_min=6`) |
| **witness sampling** | 256-thread OpenMP region created once per lookahead parent (1653 parents) to sample first postings; region cost dominates (witness 22.49 s at 100 GB) | serial lane-order loop (identical mode/tie selection and sample order) |
| **root encode credit/lanes** | at 100 GB root bands `nb=1404`; fixed=28,867,888 B, `per(BUF)=1404·8272+2·4160=11,622,208 B`; `1 GiB` grant ⇒ `floor((1073741824−28867888)/11622208)=89` lanes. A smaller encoder rung (e.g. `N=128`, ~1 KiB buffers) fits 256 lanes but multiplies same-inode pwrite syscalls 4×; same-inode write serialization is measured below | **not changed**: no team-width rung / memory trade; root encode lane credit, exact plan and bytes preserved. `encode_stripes` now uses `schedule(dynamic,1)` over the team lanes for better lane balance when `lanes < team` (output identical; 10 GB `lanes=256` unchanged within load noise) |
| root plan | 4.998 s W57 (open/ftruncate/pages); 10 GB 0.29 s | no change |
| credits/pages/refusals | refine credit `credit_budget_min=1,017,905,136`; staging + output credit peak 969,444,640 ≤ budget; `encode_direct=0` on 1 GB/10 GB measured runs; refusals `kind=encode_credit` / `lookahead_credit` / `extent_credit` unchanged | preserved; staged single job that cannot fit `cap` falls back to existing direct path (legacy encoder allocation ≤ cap) and is counted in `encode_direct` |

Same-inode write microbench (`logs/microbench/xfsmix-results.txt`, 256 threads,
256×500×4 KiB unless noted): same-inode pwrite sparse **0.499 GB/s**,
fallocate-kept-size **0.542 GB/s**, pre-materialized **0.849 GB/s**, 16 KiB
writes **1.60 GB/s**, 64 KiB **3.89 GB/s**; per-thread separate files
**~13.8 GB/s**; MAP_SHARED 4 KiB mmap **1.21 GB/s** (1.70 with fallocate).
This confirms write-syscall size/serialisation as the refine-encode lever and
why W65 stages whole child streams, while root encode cannot trade its 89-lane
encoder memory for a smaller rung without more write syscalls.

## 2. Bounded exact change

`xsa/runtime/rolling/finite_route_bits.hpp`:
- adds `FdSink`/`MemSink` and templated `PostingBuffer::flush_sink/put_sink`,
  `PostingEncoder::put_sink/finish_sink`; existing fd `put`/`finish` call the
  same code path unchanged (same bitstream for every N);
- adds `ChunkBound`, `layout_chunk_bounds` (one sequential high-stream scan to
  locate posting-index boundaries) and `decode_chunk_batch<N>` (exact subrange
  decode of a contiguous layout: same EF token stream as `decode()`, batched by
  `REFINE_SPAN_BATCH`, contiguous-layout guard, per-chunk range/order checks).

`xsa/runtime/rolling/finite_route64.hpp` (inside existing default lookahead
path; no new gate):
- `DecodePlan`/`make_decode_plan`: for a parent of `total` descriptors, target
  `4·pool` tasks, `csize = max(4096, ceil(total/(4·pool)))`; each non-empty lane
  gets `chunks = max(1, ceil(count/csize))` with starts
  `floor(t·count/chunks)`; bounds computed in the same OpenMP parallel region
  before task decode. Empty/no-split plans keep the original lane-static loop.
  Used for lookahead main pass, stop extra decode (reuses main bounds) and
  `classify_digit` (digit fallback/range repartition); merges integer sums,
  min/max, bytes and minpos in deterministic task order. No token, band,
  layout, plan or counter value changes.
- lookahead encode: each `ParallelJob` records `out = Σ child(low+high)` words
  (contiguous tails only), `stage`, `enc_stage = nchild·sizeof(PostingEncoder<8>)+2·sizeof(InBuf)`.
  Batch admission uses `need = per + words·8 + (stage ? out·8 : 0)`; single job
  over `cap` runs the existing legacy direct encode; otherwise Phase R reads
  exact parent ranges as before, Phase W encodes child streams with `MemSink`
  and writes each child low/high stream once with `transfer`. `peak_credit`
  and `array_bound` include the staged output credit; `sp.dest` layouts,
  `fmt`, `used_high` and bytes are exact.
- balanced batch partition: for remaining job needs `R`, `nb=ceil(R/cap)`,
  `target=ceil(R/nb)`; first job always fits (over-cap single job is direct);
  batches stop at `cap` or `target`, avoiding tiny tail batches.
- witness sampling serial loop (same ascending-lane sample order and ties).
- `encode_stripes`: `schedule(dynamic,1)` over `team` lanes with the same
  `lanes = min(team, (grant-fixed)/per)` credit limit and encoder rungs.
- additive counters in `PFP_ROUTE_OCCUPANCY` (appended fields):
  `refine_decode_chunk_passes`, `refine_decode_chunk_tasks`,
  `refine_encode_stage_batches`, `refine_encode_stage_out_peak`.

No layout, band, token, posting-extent, plan, journal, writer-mode, tail
contract, output byte or refusal semantic changes.

## 3. Exact pins, gates and validation

Default clean build at base `17d37a83` + W65 source edits (no `XSA_BUILD_*`, no
`PFP_*`, no `ONE_EXPANSION_*`), `/tmp/w65-target-default` (4:44.51 wall, user
434.60 s, sys 37.81 s, max RSS 3,356,240 KiB):
`xsa version --json`: `version=0.1.0 git=17d37a83…-dirty
source_sha256=819f3569… bundle=c66403ee… stage_hash_count=12`;
binary SHA-256 `1c821b40eed3645f0d2ffe3f2ef245241c506c40371b733710d9182576dae28c`;
`DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0
raw_legacy_fallback=0 lookahead_default=128 max_lanes=256 groups_cap=512
grant_cap=1073741824 target_max=100000000 w48_read_staging=1
w49_wires_run_overlap=1`.

All arms `env -i PATH=/usr/bin:/bin HOME=/home/erikg`, `taskset -c 0-255`, GNU
`/usr/bin/time -v`, fresh scratch, no private gates/flags. Ordinary default
full arms use `xsa build RAW --docs-map MAP -T SCRATCH -o INDEX` with no `--pfp`
and no `--range-native-*`; 10 GB plan arms use the recorded W48 plan command
with precomputed 10 GB columns and `--range-native-plan`.

| run | pin / size | rc | wall s | CPU s | avg cores | max RSS KiB | load before → after |
|---|---|---:|---:|---:|---:|---:|---|
| full 100 MB default | `ee8d83b1d41a…` / 91,598,584 B **exact** | 0 | 21.92 | 246.01 | 11.22 | 3,179,040 | 90.89 → 76.30 |
| full 1 GB prod (W65) | `5aa10baceb00…` / 846,903,896 B **exact** | 0 | 108.49 | 4,865.22 | 44.84 | 48,023,812 | 71.79 → 186.62 |
| full 1 GB base (W57 default) | `5aa10baceb00…` / 846,903,896 B **exact** | 0 | 126.69 | 5,318.29 | 41.98 | 48,009,944 | 203.14 → 169.55 |
| 10 GB plan prod (W65) | plan `a25d7b66de28…` **exact** | 0 | 153.96 | 19,966.94 | 129.69 | 22,983,984 | 156.77 → 184.79 |
| 10 GB plan base (W57 default) | plan `a25d7b66de28…` **exact** | 0 | 171.89 | 22,230.87 | 129.33 | 22,966,960 | 184.79 → 206.26 |

100 MB/1 GB journal/state checks (`logs/*/journal-checks.txt`):
`format=xsa-range-fragment-v4 state=complete writer_mode=chi-only
tail_contract=xsa-range-tail-v2`, groups == ranges (16 / 142), `state_entries=0`,
`leftover_count=0`, `nonempty_range_scratch=0`. 100 MB retains the same
`PFP_ROUTE_PARALLEL_FALLBACK reason=resident_postings` (16/16/16 geometry) as
W56/W57; 1 GB runs parallel lookahead (`team=160 pool=160 fallback=0`,
`refine_decode_chunk_passes=13`, `refine_encode_stage_batches=2`,
`encode_direct=0`). 10 GB plan runs `team=256 pool=256 fallback=0`,
`refine_decode_chunk_passes=196`, `refine_decode_chunk_tasks=225,236`,
`refine_encode_stage_batches=29`, `encode_direct=0`,
`credit_peak=969,444,640 ≤ credit_budget_min=1,017,905,136`.

### 3.1 Occupancy/work deltas (paired observations, shared host)

10 GB plan-only (built default `xsa`; base = W57 default binary on same
columns, same geometry; load differs — see table above):

| metric | base | W65 prod | delta |
|---|---:|---:|---:|
| Route build wall s | 120.954 | 103.146 | **−14.7%** |
| route_s s | 103.677 | 86.754 | −16.3% |
| root_census / root_plan / root_encode s | 1.277 / 0.302 / 42.483 | 1.315 / 0.293 / 45.613 | unchanged within load (+7.4% root encode wall, CPU 7,764→7,331 s) |
| refine_s s | 58.745 | 38.773 | **−34.0%** |
| refine_decode_s s / avg cores | 23.687 / 143.15 | 17.185 / 243.03 | **−27.5% / 1.70×** |
| refine_encode_s s / avg cores / CPU s | 33.069 / 138.36 / 4,575.5 | 20.676 / 122.68 / 2,536.5 | **−37.5% / −44.6% CPU** |
| refine_witness_s | 1.3493 | 0.3296 | **−75.6%** |
| Route CPU s / avg cores | 17,939.58 / 148.32 | 15,670.71 / 151.93 | −12.6% / +2.4% |
| syscw (Route) | 5,848,130 | 3,446,470 | **−41.1%** |
| `credit_peak` B (≤ budget 1,017,905,136) | 1,017,788,768 | 969,444,640 | within cap |
| `encode_batches` / `threads_min` | 23 / 194 | 29 / 256 | balanced, no 6-thread tail |
| max RSS KiB (arm / Route maxrss) | 22,966,960 / 22,966,960 | 22,983,984 / 22,983,984 | +17 MB (+0.07%) |

1 GB full (paired, load differs as recorded):

| metric | base | W65 prod | delta |
|---|---:|---:|---:|
| Route build wall s | 9.429 | 5.494 | −41.7% (load 203→170 vs 72→187) |
| refine_s / decode / encode s | 2.327 / 0.991 / 1.080 | 1.020 / 0.475 / 0.409 | −56.2% / −52.1% / −62.1% |
| refine_witness_s | 0.1130 | 0.0124 | −89.0% |
| syscw | 336,621 | 295,947 | −12.1% (root encode still dominates 1 GB) |
| arm wall / CPU / max RSS KiB | 126.69 / 5,318 / 48,009,944 | 108.49 / 4,865 / 48,023,812 | −14.4% / −8.5% / +14 MB |

Caveat: host load1 varied widely (sampled 71–206); wall/CPU ratios are paired
observations with recorded load, not quiet-window claims. `refine_*_avg_cores`
is the existing `CLOCK_PROCESS_CPUTIME_ID/wall` counter and includes OpenMP
barrier spin; the deterministic counters (syscw, chunk tasks, batch credit,
wall on paired runs) and exact pins are the stronger evidence.

### 3.2 Gates, unit tests, compile matrix and Lean (all rc=0)

- `xsa/tests/route_lookahead.py --skip-synthetic`:
  `PASS route lookahead: plan_sha=c2811632… checks=21 synthetic=0` (same
  `--skip-synthetic` invocation as W56; synthetic checker retained; its tiny
  fixture target is above descriptor count under default geometry).
- `xsa/tests/parallel_route_refine.py`:
  `PASS parallel route refine gate: arms=15 checks=14 plan_sha=c2811632…`.
- `xsa/tests/wide_lane_accounting_gate.py`: `PASS ... arms=16 checks=13
  plan_sha=d7a7c4f0…`.
- `xsa/tests/paged_parallel_construction_gate.py`: `PASS ... arms=28 checks=28
  plan_sha=c2811632… digest=a2a209472ef249d1`.
- `xsa/tests/paged_construction_route_gate.py`: `PASS ... arms=18 checks=18
  plan_sha=84dab417… digest=04c2982174a58478`.
- `xsa/tests/paged_route_directory_gate.py`: `PASS ... arms=18 checks=18
  plan_sha=84dab417… digest=04c2982174a58478`.
- `xsa/tests/paged_capacity_arm_gate.py`: `PASS ... arms=8 checks=8
  plan_sha=84dab417…`.
- `xsa/tests/default_fast_stack_guard.py`: `DEFAULT_FAST_STACK_GUARD_PASS
  gates=5 default_unconditional=1 opt_in=0 raw_legacy_fallback=0
  lookahead_default=128 max_lanes=256 groups_cap=512 grant_cap=1073741824
  target_max=100000000 w48_read_staging=1 w49_wires_run_overlap=1`.
- C++ units: `ROUTE_STAGING_TEST_PASS cases=8 batch_credit=ok tails=ok
  failures=0` (adds chunk-boundary/chunk-decode equality over all single splits
  for probes, whole/multi-chunk splits, dense `l=0`, MemSink staged output
  exact-byte equality and output-staging batch credit); `WIDE_LANE_TEST_PASS
  comparisons=ok refusals=ok failures=0`; `PAGED_PARALLEL_TEST_PASS checks=ok
  failures=0`; `PAGED_CONSTRUCTION_TEST_PASS bands=347 pages=6 checks=ok
  failures=0`.
- Compile matrix (`tests/compile-matrix.log`): default no-gate,
  `PFP_PAGED_ROUTE_DIRECTORY`, and `PFP_PARALLEL_ROUTE_REFINE` header builds
  pass; no new gate/flag exists.
- Lean (`lean/WideLaneAccounting.lean`): `lake build WideLaneAccounting`
  passes; new `staging_out_batch_within_arrays`,
  `staging_out_single_direct_fits` use only
  `[propext, Classical.choice, Quot.sound]`; new `chunkStart_zero`,
  `chunkStart_last`, `chunkStart_mono` use only `[propext]`
  (`lean/lean-build.log`, `lean/lean-axioms.log`).

## 4. Projection to 100 GB (arithmetic, not a measured gate)

W57 baseline Route build 2,762.964 s (route 2,558.188; view 203.595; root
census 15.276; root plan 4.998; root encode 343.405; refine 2,187.764 = decode
1,049.378 + encode 1,102.234 + space 3.506 + residual 32.646; witness 22.494).
Applying the measured 10 GB paired ratios (decode 0.7255, encode 0.6252,
witness 0.2443) and leaving root census/plan/encode/view/residual unchanged:
decode 1,049.378 → ~761.4 s (−288.0); encode 1,102.234 → ~689.2 s (−413.0);
witness 22.494 → ~5.5 s (−17.0); refine 2,187.764 → ~1,469.7 s; route 2,558.188
→ ~1,840.1 s; **Route build 2,762.964 → ~2,045 s (−718 s, −26.0%)**. A
conservative band (allowing load/counter variance and no root-encode gain) is
**~2,050–2,200 s (−20 to −26%)**. Full ordinary default 100 GB wall 15,773 s
would project to ~15,055 s; range-fragment portion 11,815 → ~11,097 s (still
1.68× the 6,606 s one-day budget); Wires+Run 7,616 s remains 1.15× budget.
100 GB Route is still dominated by refine (~1,470 s projected) and root encode
343 s; one-day remains blocked. No full 100 GB run was performed; confirm with
an approved fresh full 100 GB arm.

## 5. Remaining gaps / blockers

1. **No 100 GB run** (lane stop condition): 100 MB/1 GB full pins and 10 GB
   plan pin only; the ~20–26% Route projection is arithmetic from paired 10 GB
   observations, not a gate.
2. **Root encode stays credit-limited to 89/256 lanes at 100 GB** (encoder array
   11.62 MB/lane × grant 1 GiB). Team width needs a smaller rung (more
   same-inode writes) or a different scratch layout (mmap/per-lane payload
   files); microbench shows same-inode write serialization is the root cause.
   Not changed here to preserve bounded declared credit and exact plan.
3. **Refine encode staging still writes to one payload inode**; whole-stream
   writes cut syscw 41% and encode wall 37.5% at 10 GB, but the payload inode
   remains the shared write path (microbench 0.5–1.6 GB/s same-inode vs much
   faster separate files/mmap).
4. **Lookahead decode still runs one OpenMP region per parent/window**; chunk
   tasks balance lanes inside a parent, but the 256-thread region cost and
   per-window serial classify/plan shell remain (small at 10 GB, not zero).
5. **Shared-host timing variance**: recorded load1 varied across arms; paired
   deltas are observations, not quiet-window claims. Occupancy `avg_cores`
   includes OpenMP spin CPU and is not a pure active-thread metric.
6. **One-day and default activation** remain owned by the parent; Wires+Run and
   the 100 GB prep path are unchanged by W65.

## 6. Files changed

- `xsa/runtime/rolling/finite_route_bits.hpp` (`FdSink`/`MemSink`,
  `put_sink`/`finish_sink`, `ChunkBound`, `layout_chunk_bounds`,
  `decode_chunk_batch`).
- `xsa/runtime/rolling/finite_route64.hpp` (`DecodePlan`/`make_decode_plan`,
  chunked lookahead main/stop/classify decode, output-staged lookahead encode
  with credit/out fields and balanced batching, serial witness sampling,
  `encode_stripes` dynamic lane schedule, additive occupancy counters).
- `xsa/tests/route_read_staging_test.cpp` (chunk/memory-sink/output-credit unit
  tests).
- `lean/WideLaneAccounting.lean` (output-staging credit and chunk-boundary
  invariants).
- this receipt (`README.md`, `source.sha256`, `identity/`, `logs/`, `metrics/`,
  `scripts/`, `tests/`, `lean/`).

## 7. Reproduce

```
# default build (no env gates)
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w65-target-default \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa

# exact ordinary-default full pins (fresh scratch)
env -i PATH=/usr/bin:/bin HOME=/home/erikg taskset -c 0-255 /usr/bin/time -v \
  /tmp/w65-target-default/release/xsa build RAW --docs-map MAP -T SCRATCH -o OUT
# 100 MB pin ee8d83b1…/91598584; 1 GB pin 5aa10bac…/846903896

# 10 GB plan SHA (expected a25d7b66…)
cd W && env -i PATH=/usr/bin:/bin HOME=/home/erikg taskset -c 0-255 \
  /tmp/w65-target-default/release/xsa build --pfp pf-10gb.txt --docs-map pilemap100 \
  --range-native-internal COLUMNS --range-native-work W/work --range-native-fragments \
  --range-native-groups 512 --range-native-workers 256 --range-native-expand-lanes 256 \
  --range-native-target 100000000 --range-native-grant 1073741824 --range-native-cap 1073741824 \
  --range-native-plan
sha256sum W/work/range-fragment/range-plan.txt

python3 scripts/build_metrics.py
```

Gate commands are recorded in `tests/*.log`; unit compile/run commands and Lean
axiom checks are in `tests/unit-*.log` and `lean/`.
