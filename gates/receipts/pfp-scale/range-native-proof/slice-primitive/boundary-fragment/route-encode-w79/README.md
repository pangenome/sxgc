# W79: Route root/refine encode occupancy at wide geometry (default path)

Base: `main` `a7ea8c130dcb8b23de3031851a33b6dca728ff4f` ("docs: dispatch W79-W81
build-efficiency lanes"). Isolated worktree; one writer; **no push/merge**; **no
Emender/Tier1/Tier2 edits**; no new runtime flag, gate or alternate builder;
single default `xsa build` path. No accepted artifact was modified or deleted.
No full 100 GB or 10 GB product run was launched: exact 100 MB/1 GB full pins,
10 GB exact plan pin(s), a reduced-grant 10 GB plan-parity arm, and existing
Route/paged/wide gates/units. Trials were `nice -n 10`, taskset-limited and run
while W76 full-100 GB and W80/W81 lanes were active; pre/post load is recorded
per arm.

## 0. Result in one paragraph

Two exact, default-path changes attack the W69/W65 encode occupancy and I/O
losses without changing any band, plan, layout, posting byte, refusal or output
pin:

1. **Mapped payload writes + adaptive encoder rung (root encode and
   `encode_stripes`):** `encode_stripes` now maps the already-extended posting
   payload `MAP_SHARED` once per encode pass and routes all EF flushes through a
   runtime `PayloadSink` (mapped memory when available, unchanged fd path as
   fallback), replacing per-flush 4 KiB same-inode `pwrite` syscalls with
   page-cache stores into disjoint extents. It also chooses the largest encoder
   rung (512/256/128/64/32/8/1 words) that fits the whole active team inside the
   encode grant instead of taking the first rung that fits even one lane; at the
   100 GB root geometry (1404 root bands, 1 GiB grant) this changes
   `lanes=89, rung=512, array bound=1,063,244,400 B` to `lanes=256, rung=128,
   array bound=795,852,080 B`. The existing `PFP_RADIX_FLOOR` single-cursor
   refusal and all credit/overflow checks are preserved; the logical layout and
   final posting extent are unchanged.
2. **Lookahead refine encode without output staging:** the W65 per-job child
   output arena is removed. Child EF streams are encoded directly into the
   mapped payload extent (same `PostingEncoder<N>` bitstream, same `used_high`
   and destination layout) and the batch credit returns to the W48 source-only
   formula `per + words*8`; the source arena is allocated once at its
   high-water mark and reused across batches/windows instead of being
   reallocated/faulted per batch. Lookahead splits choose the largest encoder
   rung whose per-lane allocation for the active pool fits within half the
   encode credit (remaining half for staged parent words), with full-credit
   fallback and the exact `kind=encode_credit` refusal when even the 1-word rung
   does not fit. `refine_encode_stage_out_peak` is therefore 0 (new additive
   counters `root_encode_map`, `refine_encode_map_batches`,
   `refine_encode_map_out_peak` report the mapped path).

Every exact gate is unchanged: 100 MB `ee8d83b1…` / 91,598,584 B, 1 GB
`5aa10bac…` / 846,903,896 B, 10 GB plans `a25d7b66…` and `d126dae1…`, and a
reduced-grant 10 GB plan arm is byte-identical between base and candidate
(`3150c37d…`). All existing Route lookahead/parallel-refine/paged/wide gates and
C++ units pass; named refusal arms pass.

Measured effect (10 GB plan, paired base/candidate on the same W75 columns,
recorded shared-host load): Route build **174.75 → 139.19 s (0.797x)**; root
encode **68.75 → 51.76 s (0.753x)**; refine encode **36.82 → 28.73 s (0.780x)**;
Route write syscalls **3,446,417 → 120** (all EF writes mapped; total arm
`syscw` 3,446,471 → 174), `wchar` **22.66 GB → 60.5 MB**, minor faults
**13.44 M → 9.20 M (-31.6%)**, refine encode batches **29 → 23**, `credit_peak`
**969,444,640 → 762,394,376 B**, `refine_encode_stage_out_peak`
**510,658,664 → 0 B**, and `threads_min=256` / `direct=0` preserved. The
reduced-grant 10 GB arm measures the adaptive rung directly: base
`lanes=104/enc_type=512` → candidate `lanes=256/enc_type=128` at the same plan
SHA, `syscw` **4,168,185 → 188**, refine batches **84 → 57**,
`threads_min` **152 → 247**, `credit_peak` **479,185,192 → 478,420,632 B**
(credit min 480,988,624 B). The price is honest: max RSS rose **23.86 → 35.13
GB (+11.27 GB)** at 10 GB, tracking the 12.09 GB root payload extent that is now
resident via the shared mapping; at 100 GB this projects to roughly +110–120 GB
RSS (W69 root extent 119.79 GB), still below the ~1 TB host but a residual risk
that needs an approved 100 GB arm. Under a 128-CPU affinity limit the 256-lane
adaptive rung oversubscribes and can lose wall even while CPU/syscalls fall; the
100 GB projection is therefore deliberately conservative and not a measured
gate.

## 1. Changes

| file | change |
|---|---|
| `xsa/runtime/rolling/finite_route_bits.hpp` | Adds `PayloadSink` (mapped payload memory when present, exact fd fallback), `EncoderRung`/`EncoderRungChoice` and `choose_encoder_rung` (largest rung that fills the active team inside a grant, else max lanes with tie to larger buffer). `PostingEncoder<N>`/`Layout`/EF bitstream and existing `put`/`finish` paths are unchanged. |
| `xsa/runtime/rolling/finite_route64.hpp` | `encode_stripes` maps the already-extended payload once, passes the sink to `work(lane,enc,sink)`, dispatches the chosen rung, unmaps before return/fallback, and keeps `PFP_RADIX_FLOOR` + cursor-tail fallback; all three call sites (serial refine, paged refine, root encode) use `put_sink`/`finish_sink`. Lookahead refine encode removes the W65 output arena, writes directly through `PayloadSink` into `sp.dest` absolute layouts (finish sets `used_high` exactly), reuses one source arena across batches/windows, chooses a per-split rung under half/full credit with the unchanged `kind=encode_credit` refusal, and uses `job_need = per + words*8`. Adds additive counters `root_encode_map`, `refine_encode_map_batches`, `refine_encode_map_out_peak` to `PFP_ROUTE_OCCUPANCY` (appended after existing fields). |
| `xsa/tests/route_read_staging_test.cpp` | Adds mapped `PayloadSink` exact-byte/fallback equivalence, encoder rung choice arithmetic (including 100 GB root 128/256 and 10 GB 512/256), mapped-output batch credit checks, and 256/128/64 rung roundtrips. |
| `lean/WideLaneAccounting.lean` | Comment-only note that W79 uses W48 source-staging credit with mapped output and retains the W65 output-staged bound as a conservative lemma; theorems unchanged, `lake build WideLaneAccounting` and axiom checks pass. |

No layout, band, token, posting byte, plan byte, journal/tail/chi format,
option, default geometry, grant, target or builder changed. `PostingEncoder<N>`
already produced the same bitstream for every N (W48/W65 unit tests; extended
here to 256/128/64).

## 2. Identity, build and exact gates

Fresh ordinary default build (no `XSA_BUILD_*`, no `PFP_*`, no
`ONE_EXPANSION_*`), `env -i`, `CARGO_TARGET_DIR=/tmp/w79-target-default`,
`nice -n 10 taskset -c 0-63 cargo build --release --locked --manifest-path
xsa/Cargo.toml -p xsa` (8:13.54 wall, user 551.95 s, sys 31.31 s, max RSS
3,407,408 KiB; `identity/build-default.time.txt`). `xsa version --json`:
`version=0.1.0 git=a7ea8c13…-dirty source_sha256=4abbebb9… bundle=33aded19…
stage_hash_count=12`; binary SHA-256 `1de5303ac7ab9449d51abaab5b266817f91310aea7a1ff2490571281c3d797c3`
(actual in `identity/xsa.sha256`), bundle `MANIFEST.sha256` in
`identity/bundle.sha256`, guard `DEFAULT_FAST_STACK_GUARD_PASS gates=5
default_unconditional=1 opt_in=0 compact_repair_ledger=1
raw_legacy_fallback=0 lookahead_default=128 max_lanes=256 groups_cap=512
grant_cap=1073741824 target_max=100000000 w48_read_staging=1
w49_wires_run_overlap=1`.

| run | command shape / taskset | pin / size | rc | wall s | CPU s | max RSS KiB | load before → after |
|---|---|---|---:|---:|---:|---:|---|
| 100 MB full ordinary default | `xsa build RAW --docs-map MAP -T SCRATCH -o OUT`, `0-63` | `ee8d83b1…` / 91,598,584 B exact | 0 | 26.64 | 292.09 | 3,165,076 | 239.67 → 211.50 |
| 1 GB full ordinary default | same, `0-63` | `5aa10bac…` / 846,903,896 B exact | 0 | 138.04 | 4,143.24 | 40,917,464 | 200.37 → 189.33 |
| 10 GB plan base (W79 base binary) | `--pfp pf-10gb.txt --range-native-internal w75/cols10g_pf10g --groups 512 --workers 256 --target 100000000 --grant 1073741824 --plan`, `0-255` | `a25d7b66…` exact | 0 | 231.41 | 12,462.30 | 23,861,384 | 157.58 → 409.53 |
| 10 GB plan candidate | same, `0-255` | `a25d7b66…` exact | 0 | 191.57 | 11,723.53 | 35,128,464 | 451.23 → 441.85 |
| 10 GB plan candidate (W60 columns/32 workers) | `--pfp packed-10g…/corpus --columns w60-10g-plan-1797706433/cols --groups 64 --workers 32 --target 50000000 --grant 4294967296 --plan`, `0-31` | `d126dae1…` exact | 0 | 225.72 | 3,100.22 | 34,331,192 | 185.14 → 184.12 |
| 10 GB plan reduced grant base | same W75 columns, `--grant 536870912 --groups 512 --workers 256`, `0-127` | `3150c37d…` (base==cand) | 0 | 192.95 | 9,898.70 | 24,072,880 | 366.85 → 270.24 |
| 10 GB plan reduced grant candidate | same, `0-127` | `3150c37d…` exact | 0 | 225.97 | 9,561.37 | 35,423,864 | 261.25 → 308.35 |

100 MB / 1 GB journal/state checks (`logs/*/journal-checks.txt`):
`format=xsa-range-fragment-v4 state=complete writer_mode=chi-only
tail_contract=xsa-range-tail-v2`, groups == ranges (16 / 142), `state_entries=0`,
`leftover_count=0`, `nonempty_range_scratch=0`; contexts `text_at_calls=0`.
100 MB retains the same `PFP_ROUTE_PARALLEL_FALLBACK
reason=resident_postings` as W56/W65/W75; 1 GB runs parallel lookahead
(`team=64 pool=64 fallback=0`, `splits=12`, `jobs=768`, `direct=0`).
10 GB pins were also exactly identical in W75 (`a25d7b66…`, `d126dae1…`).

### 2.1 Gates, units, compile matrix, Lean (all rc=0)

- `route_lookahead.py --skip-synthetic` (compact W75 100 MB columns):
  `PASS route lookahead: plan_sha=c2811632… checks=21 synthetic=0`.
- `parallel_route_refine.py`: `PASS parallel route refine gate: arms=15
  checks=14 plan_sha=c2811632…`.
- `wide_lane_accounting_gate.py`: `PASS wide lane accounting gate: arms=16
  checks=13 plan_sha=d7a7c4f0…`.
- `paged_parallel_construction_gate.py`: `PASS ... arms=28 checks=28
  plan_sha=c2811632… digest=a2a209472ef249d1`.
- `paged_construction_route_gate.py`: `PASS ... arms=18 checks=18
  plan_sha=84dab417… digest=04c2982174a58478`.
- `paged_route_directory_gate.py`: `PASS ... arms=18 checks=18
  plan_sha=84dab417… digest=04c2982174a58478`.
- `paged_capacity_arm_gate.py`: `PASS ... arms=8 checks=8 plan_sha=84dab417…`.
- `default_fast_stack_guard.py`: `DEFAULT_FAST_STACK_GUARD_PASS gates=5
  default_unconditional=1 opt_in=0 compact_repair_ledger=1
  raw_legacy_fallback=0 lookahead_default=128 max_lanes=256 groups_cap=512
  grant_cap=1073741824 target_max=100000000 w48_read_staging=1
  w49_wires_run_overlap=1`.
- C++ units: `ROUTE_STAGING_TEST_PASS cases=8 batch_credit=ok tails=ok
  failures=0`; `WIDE_LANE_TEST_PASS comparisons=ok refusals=ok failures=0`;
  `PAGED_PARALLEL_TEST_PASS checks=ok failures=0`;
  `PAGED_CONSTRUCTION_TEST_PASS bands=347 pages=6 checks=ok failures=0`;
  `PAGED_ROUTE_DIRECTORY_TEST_PASS bands=1247 pages=20 checks=ok failures=0`.
- Compile matrix (`tests/compile-matrix.log`): default no-gate,
  `PFP_PAGED_ROUTE_DIRECTORY`, `PFP_PARALLEL_ROUTE_REFINE`, and all-gates
  header builds pass; no new gate/flag exists.
- Lean (`lean/WideLaneAccounting.lean`): `lake build WideLaneAccounting`
  passes; existing `staging_*`, `chunkStart_*` axiom sets unchanged
  (`[propext, Classical.choice, Quot.sound]` / `[propext]`).
- Named refusals remain exercised by the passing lookahead/parallel-refine
  gates (`PFP_ROUTE_REFINE_REFUSED kind=gate|lookahead|lookahead_generations|
  lookahead_bins|lookahead_credit|extent_credit|encode_credit|pool|credit`,
  `PFP_ROUTE_PARALLEL_FALLBACK reason=resident_postings`); `encode_credit`
  refusal text/required arithmetic is unchanged.

## 3. Occupancy / work / I/O evidence

### 3.1 10 GB plan a25, paired base vs candidate (same columns/taskset, recorded load)

| metric | base | candidate | delta |
|---|---:|---:|---|
| Route build wall s | 174.751 | 139.194 | **0.797x (-20.3%)** |
| route_s wall s | 147.546 | 118.224 | 0.801x |
| root encode wall s | 68.753 | 51.764 | **0.753x (-24.7%)** |
| root encode lanes / rung / mapped | 256 / 512 / no | 256 / 512 / yes | map=1 |
| refine decode wall s / avg cores | 36.736 / 88.50 | 33.799 / 100.05 | 0.920x |
| refine encode wall s / avg cores | 36.821 / 51.75 | 28.731 / 71.15 | **0.780x** |
| refine encode batches / threads_min / direct | 29 / 256 / 0 | 23 / 256 / 0 | balanced, no tiny tail |
| refine encode stage batches / stage out peak B | 29 / 510,658,664 | 23 / 0 | output staging removed |
| refine encode map batches / map out peak B | — | 23 / 765,663,824 | mapped direct writes |
| `credit_peak` / `credit_budget_min` B | 969,444,640 / 1,017,905,104 | 762,394,376 / 1,017,905,104 | -21.4% credit |
| Route `syscw` | 3,446,417 | 120 | **-99.996%** |
| arm `syscw` / `wchar` B | 3,446,471 / 22,662,147,502 | 174 / 60,497,589 | all EF writes mapped |
| Route `minflt` / `majflt` | 13,439,374 / 1,414,719 | 9,195,212 / 4,483,688 | minflt **-31.6%**; majflt +3.07 M (see risks) |
| arm max RSS KiB | 23,861,384 | 35,128,464 | **+11.27 GB (+47.2%)** |
| plan SHA / radix counters | `a25d7b66…` / identical | `a25d7b66…` / identical | exact |

The candidate ran at higher load (451→442 vs base 157→409) yet was faster on
Route/encode walls; the base's mid-run load spike was ~233–409, so wall ratios
are observations, not quiet-window claims. CPU/avg-cores include OpenMP barrier
spin and scheduling effects (candidate root `root_encode_cpu_s=777.9` vs base
2014.5; refine encode CPU 2044.2 vs 1905.6) and are not a pure active-thread
metric; the deterministic evidence is syscw/wchar/minflt, credit/batch
counters, and exact plan/counters.

### 3.2 10 GB reduced grant (512 MiB), adaptive rung evidence

Both arms exact plan `3150c37d…`, `refine_encode_direct=0`, radix/plan counters
identical. Base `root_encode_lanes=104 enc_type=512`, candidate
`root_encode_lanes=256 enc_type=128`; `credit_budget_min=480,988,624`.
Candidate `syscw=188` (base 4,168,185), `wchar=126,240,462 B` (base
28,062,734,589), refine encode batches **84 → 57**, `threads_min 152 → 247`,
`credit_peak 479,185,192 → 478,420,632 B`, `stage_out_peak 259,186,776 → 0`.
Both arms were restricted to `taskset -c 0-127`; the 256-lane candidate
oversubscribes 128 CPUs and therefore measured a slower wall (Route 152.92 →
183.11 s; root 52.84 → 87.68 s) even with lower CPU/syscalls. This is a real
occupancy caveat: the adaptive rung needs the 256-CPU geometry (or available
CPU budget) to pay off; on a capped/contended CPU set a smaller lane count may
be better. W69's 100 GB run used `taskset -c 0-255`.

### 3.3 Exact 100 MB / 1 GB and d126 I/O

| run | root lanes/rung/map | Route syscw | refine encode wall s | max RSS KiB | pin |
|---|---|---:|---:|---:|---|
| 100 MB cand | 16/512/1 | 93 (W65 38,097) | 0.467 (serial fallback) | 3,165,076 | `ee8d83b1…` |
| 1 GB cand | 64/512/1 | 70 (W75 277,589) | 0.629 | 40,917,464 | `5aa10bac…` |
| 10 GB d126 cand | 32/512/1 | 61 (W75 2,798,831) | 26.217 | 34,331,192 | `d126dae1…` |

100 MB exact full run took 26.64 s under load 240→211 (W75 18.06 s at load
13→15; W65 21.92 s at 91→76); 1 GB took 138.04 s under load 200→189 (W75
98.73 s at 15→60; W65 108.49 s at 72→187). d126 candidate ran at load
185→184 and took 225.72 s vs W75 122.49 s (W75 at load 166); wall timing under
shared-host contention is not comparable, while the plan/pin and syscw/wchar
are exact/deterministic. All three complete and preserve pins/refusals.

### 3.4 W69 100 GB reference (for projection only; not rerun)

`RANGE_FRAG_ROUTE_BUILD wall_s=2124.385`, root encode **391.533 s** at **62.40
avg cores / 89 lanes / rung 512** (`root_encode_cpu_s=24,432.95`), refine
decode 530.198 s at 199.44 avg cores, refine encode **933.409 s** at 75.34 avg
cores (`refine_encode_cpu_s=70,319.03`, batches 858, `threads_min=34`,
`direct=0`, `stage_out_peak=596,354,200 B`), witness 10.93 s, Route syscw
**35,234,647**, Route `wchar=416,756,211,114 B`, Route maxrss 220,713,196 KiB;
final posting extent 162,447,153,728 B; plan `d2c1b61d…`. W65 10 GB prod
reference: Route 103.146 s, root 45.613 s, refine encode 20.676 s, syscw
3,446,470, max RSS 22,983,984 KiB at load 156.77→184.79.

## 4. Projection to 100 GB (honest arithmetic, not a measured gate)

Anchored conservatively to the paired 10 GB a25 walls (root 0.753x, refine
encode 0.780x, Route 0.797x) and the deterministic credit/syscall changes; no
100 GB run was performed, and shared-host load was high:

- Root encode: W69 391.5 s at 89 lanes/62 avg cores. 10 GB already had 256
  lanes/rung 512 and measured 0.753x wall with syscw eliminated; at 100 GB the
  adaptive rung additionally raises lanes 89 → 256 and rung 512 → 128 (array
  bound 1,063,244,400 → 795,852,080 B). Project **~235–315 s (0.60–0.80x,
  -76 to -156 s)**; a conservative band allowing for host contention is
  ~250–330 s.
- Refine encode: W69 933.4 s, batches 858, threads_min 34, stage out peak
  596 MB. Removing the output credit from each job need and reusing the source
  arena should raise effective batch concurrency (at 10 GB credit peak -21.4%,
  batches 29→23, `threads_min` held at 256, wall 0.780x); no 100 GB direct
  measurement of threads_min. Project **~660–800 s (0.71–0.86x, -133 to -273 s)**.
- Unchanged default phases (not touched by this lane): view ~204 s, root
  census ~39 s (W75 fix already in base), root plan ~0.36 s, refine decode
  ~530 s (decode chunk plan unchanged; 10 GB wall 0.92x under load), witness
  ~11 s, refine space ~4 s.
- **Route build projection: ~1,700–1,950 s (0.80–0.92x; saving ~175–425 s vs
  W69 2,124 s).** Full ordinary-default 100 GB pipeline 13,517 s would project
  to ~13,090–13,340 s (still ~1.98–2.02x the 6,606 s one-day budget); the
  range-fragment portion 9,812.5 s would project to ~9,390–9,640 s. Wires+Run
  (5,752 s) is unchanged and remains the dominant blocker.

## 5. Residual risks / open questions

1. **No 100 GB run** (lane stop condition): all 100 GB numbers are projections
   from exact 100 MB/1 GB runs, exact 10 GB plans, paired 10 GB arms and W69
   reference; confirm with an approved fresh full 100 GB arm.
2. **Mapped payload RSS:** the shared mapping makes dirty file pages resident in
   the process. At 10 GB max RSS rose 23,861,384 → 35,128,464 KiB (+11.27 GB),
   matching the 12,088,868,152 B root extent; at 100 GB the root extent is
   119,785,988,392 B (W69), projecting ~+110–120 GB RSS (W69 Route maxrss
   220,713,196 KiB, whole-run 450,737,616 KiB). It fits the 1 TB host in
   isolation but tightens memory under concurrent lanes; a bounded mmap-window
   or explicit page-release policy is a follow-up if RSS becomes binding.
3. **mmap failure/ENOSPC semantics:** mmap is optional and falls back to the
   exact fd sink when mapping is unavailable; however, a write to a mapped
   sparse XFS extent that runs out of space faults (SIGBUS) instead of returning
   a short pwrite/ENOSPC refusal. The payload open still pre-checks `fs_free`
   against the initial extent; refine growth relies on filesystem space. Record
   and watch; not exercised (host had >5 TB free).
4. **Adaptive rung oversubscription:** filling all 256 lanes can regress wall
   when the process affinity/CPU budget is below the team width (observed in
   the 128-CPU `grant512` arm: Route 152.9→183.1 s while syscw/CPU fell). On
   the intended 256-CPU geometry the 10 GB a25 pair improved; a production
   policy that caps the rung by available CPUs would need operator approval
   (not added here).
5. **Contention/variance:** host load was 157–493 during arms (W76 full 100 GB
   and W80/W81 active); wall and `avg_cores` (which includes OpenMP barrier
   spin) are contended observations. CPU times moved non-monotonically between
   base/candidate arms; deterministic syscw/wchar/credit/batch counters and
   exact pins/plans are the primary evidence.
6. **W65 output staging removed:** `refine_encode_stage_out_peak` now reports 0
   by design; the W65 output-staged credit lemma remains in Lean as a
   conservative bound but is no longer on the runtime path. The W48 source
   staging and read/write phase separation are retained; `refine_encode_direct`
   stays 0 on all measured arms.
7. **Not touched:** root census/View/Wires+Run/assembly; one-day remains
   blocked; no Emender/Tier1/Tier2/Architecture-B/default/token-view changes.

## 6. Files changed and reproduce

- `xsa/runtime/rolling/finite_route_bits.hpp`
- `xsa/runtime/rolling/finite_route64.hpp`
- `xsa/tests/route_read_staging_test.cpp`
- `lean/WideLaneAccounting.lean`
- this receipt (`README.md`, `identity/`, `logs/`, `metrics/`, `scripts/`,
  `tests/`, `lean/`).

```
# default build (no env gates)
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w79-target-default \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa

# exact ordinary default full pins (fresh scratch, taskset 0-63)
env -i PATH=/usr/bin:/bin HOME=/home/erikg taskset -c 0-63 nice -n 10 \
  /usr/bin/time -v /tmp/w79-target-default/release/xsa build RAW --docs-map MAP -T SCRATCH -o OUT
# 100 MB ee8d83b1…/91598584; 1 GB 5aa10bac…/846903896

# 10 GB exact plan pin (W75 compact columns, taskset 0-255)
env -i PATH=/usr/bin:/bin HOME=/home/erikg taskset -c 0-255 nice -n 10 \
  /tmp/w79-target-default/release/xsa build --pfp /mnt/nvme2n1/erikg/pf-10gb.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  --range-native-internal /mnt/nvme1n1/erikg/w75/cols10g_pf10g \
  --range-native-work W/work --range-native-fragments --range-native-groups 512 \
  --range-native-workers 256 --range-native-expand-lanes 256 --range-native-target 100000000 \
  --range-native-grant 1073741824 --range-native-cap 1073741824 --range-native-plan
# sha256sum W/work/range-fragment/range-plan.txt == a25d7b66…
# W60 columns/32 workers/taskset 0-31: d126dae1…

# gates/units (all in tests/*.log; compact 100 MB columns from W75 scratch)
COL=/mnt/nvme1n1/erikg/w75/full100m_w75/scratch/.xsa-pfp-09e4e778c8b3b753/columns
python3 xsa/tests/route_lookahead.py /tmp/w79-target-default/release/xsa \
  --skip-synthetic --columns $COL
python3 xsa/tests/parallel_route_refine.py /tmp/w79-target-default/release/xsa --columns $COL
python3 xsa/tests/wide_lane_accounting_gate.py /tmp/w79-target-default/release/xsa --columns $COL
python3 xsa/tests/paged_parallel_construction_gate.py /tmp/w79-target-default/release/xsa --columns $COL
python3 xsa/tests/paged_construction_route_gate.py /tmp/w79-target-default/release/xsa --columns $COL
python3 xsa/tests/paged_route_directory_gate.py /tmp/w79-target-default/release/xsa --columns $COL
python3 xsa/tests/paged_capacity_arm_gate.py /tmp/w79-target-default/release/xsa --columns $COL
python3 xsa/tests/default_fast_stack_guard.py
python3 scripts/build_metrics.py
python3 scripts/verify_w79.py
```

Scratch preserved for inspection under `/mnt/nvme1n1/erikg/w79/` (full scratch +
outputs, plan arms). No push/merge was performed.
