# W115 — bounded 1-bit key-group marker credit (ordinary default byte `xsa build`)

Base: `main` `f1da5b0c055a7de061b2822e73ec78a6d0afd140` ("receipt: record operator
approval of bounded stop-hist and Wires marker credits; no 2GiB Route
increase"). Isolated worktree; one writer; **no push/merge**. Scope: ordinary
default byte `xsa build` Wires+Run markers/grid/expand seam/cross-group
comparisons only; no token/XSTK2/A10/A10-plan edits, no hidden flags/env
opt-ins or alternate product paths, no guard evasion, no 100 GB run, no
Pile/serving/scale work. All ordinary-default arms used `env -i` with no
`XSA_BUILD_*`, `PFP_*` or `ONE_EXPANSION_*` variables and the unflagged command
`xsa build RAW --docs-map MAP -T SCRATCH -o OUT` (`-v` only for stage logs).
The bounded marker is active unconditionally in the default path.

## 0. Result in one paragraph

The operator-approved 1-bit-per-slot exact key-group marker
(`gates/receipts/pfp-scale/bounded_credit_approval_w114.json`) is implemented
as its own charged, hard-capped unit and wired into the unconditional default
Wires+Run path. The sort now records an exact group-start bit for every sorted
slot from spans it already resolved (`exact_sort_k12` cached spans, with a
bounded 64-descriptor batched fallback for runs above the cache cap); GridAccum,
`expand<MODE>` and `plan_direct_tiles` consume the marker instead of re-deriving
equal-key boundaries with `slot_cmp_known` + live `span()`/`suffix_less`
comparisons. A shared `seam_slots` proof also jumps the grid/expand seam
fallback directly to `known+16` when the order slot's stored 16 key bytes match,
replacing the full prefix/16-byte re-scan. Hard caps are enforced in code:
**707,355,168 B whole-pool** (1 bit × 5,658,841,344 slots / 8) and
**2,763,107 B/lane worst case** (22,104,849 slots, inside the declared 8 MiB
`LANE_MARGIN`); over-cap requests refuse by name (`KEY_GROUP_MARKER_REFUSED`
terms `pool_slots`, `per_lane_slots`, `pool_bytes`, `whole_pool_bytes`, exit
75). Exact pins are unchanged: 100 MB `ee8d83b1…`/91,598,584 B, 1 GB
`5aa10bac…`/846,903,896 B, 10 GB `5f133df3…`/7,780,454,408 B, `cmp_rc=0` on
every arm; artifact parity is **84/84, 714/714, 2,564/2,564, 2,564/2,564**
byte-identical; every `ONE_EXPANSION_GRID` field (including `span`,
`run_seam_calls`, `after_head`, `cache_verify_mismatches`, `sweep_witness_raises`)
is identical base vs candidate on 100 MB, 1 GB, 10 GB and the 1 GB job-pipeline
proxy arm. Deterministic marker work counters (on the separate `KEY_GROUP_MARKER`
line so the W62 baseline comparison stays exact): 100 MB groups 170,214,810 /
boundary steps replaced 44,267,674 / seam fast jumps 23,613,452; 1 GB
1,597,297,504 / 647,036,644 / 367,975,584; 10 GB 12,219,592,537 /
6,581,481,059 / 3,686,678,368; 1 GB job-pipeline arm 1,597,297,504 /
536,154,864 / 257,093,806. Marker credit peak: 100 MB 39,576,978 B, 1 GB
392,361,070 B, 10 GB **707,355,168 B (exactly the whole-pool cap, 256 lanes ×
22,104,849 bits; no per-lane byte-rounding overage)**, 1 GB pipeline arm
38,580,064 B; no refusal on any exact arm (refusals proven by unit/evidence
tests). Paired host measurements are load-confounded (shared host 148–430
load): 10 GB default GNU CPU **77,612 → 69,672 s (0.898×)**, wall 1,353 → 962 s
(0.711×), Wires+Run 993 → 664 s (0.668×), `grid_cpu_s` 10,609 → 8,592 s
(0.810×), `replay_expand_s` 31,260 → 13,870 s (0.444×); 1 GB default
Wires+Run 47.17 → 44.46 s (0.943×), wall 70.09 → 66.88 s (0.954×), GNU CPU
3,225 → 3,578 s (1.109× under higher cand start load, `order_s` +18%); 1 GB
job-pipeline proxy (the 100 GB-path shape) GNU CPU 11,583 → 11,467 s (0.990×)
and wall 126.46 → 109.30 s (0.864×), helper `grid_s`/`expand_s` +1.8%/+5.3%
(load-confounded, avg cores 109 → 119). No 100 GB run was made; the honest
100 GB projection is roughly neutral-to-−1% from the 1 GB job-pipeline proxy
(conservative: full ~7,711 s, gap ~1,105 s) or up to −10% CPU if the 10 GB
mixed-path ratio carried over (optimistic ~7,290 s, gap ~684 s). One-day is
**not** met and not claimed.

## 1. Marker semantics, production and charging

### 1.1 Semantics

A marker bit is **1 iff the sorted slot begins a new exact key group** (its key
differs from slot i-1, or it is the first slot of the view). The marker is a
separate 1-bit-per-slot array indexed by the same slot offset as the slots it
describes; it is never stored in `Slot.code` (at 100 GB `payload=50`, key
metadata uses bits 50..55 and the cached symbol byte bits 56..63).

* **Production.** `EmitT::sort_slots` writes the marker for the job slot range.
  In the radix path, the outer loop marks every equal-(k1,k2) sub-run start;
  `exact_sort_k12` marks adjacent sorted differences from the spans it already
  resolved for the W105 cached sort (no extra span lookups). Runs larger than
  `EXACT_CACHE_MAX` (8192) use a bounded 64-descriptor `span_batch` adjacent
  equality pass; the small-job (`d<2048 || !tmp`) and dynamic-tie paths use
  `mark_sorted_runs`/`exact_tie_sort` adjacent exact comparisons. Equal-key
  descriptor order is unobservable; marker bits are exact.
* **Consumption.** `one_expansion::GridAccum::process_job` and
  `finiteemit::EmitT::expand` find each group end with `GroupMarker::next_start`
  instead of the equal-(k1,k2) `slot_cmp_known` / live `span()` /
  `suffix_less` boundary scan. `EmitT::plan_direct_tiles` uses the marker to
  extend tiles past equal-key classes instead of `suffix_less` probes.
* **Seam proof.** `EmitT::seam_slots` is shared by GridAccum's and expand's seam
  fallback: when the two order slots' stored 16 key bytes (`k1`,`k2`) match and
  both spans extend past `known+16`, the exact seam continues from `known+16`
  (the old grid 16-byte loop and the expand full-prefix re-scan are skipped);
  otherwise the unchanged exact seam/assertion runs. This is counted as
  `seam_fast_jumps`.
* **Counter semantics.** W62's logical grid counters are preserved exactly:
  in the marker path `span_calls`/`group_suffix_calls` are still counted with
  the same logical formula as the comparison path (group + same-(k1,k2)
  successors including the boundary probe when the next group shares
  `k1,k2`), and every printed `ONE_EXPANSION_GRID` field is identical base vs
  candidate. Work evidence lives on the separate `KEY_GROUP_MARKER` line
  (`marker_groups`, `boundary_steps_replaced`, `seam_fast_jumps`) so the W62
  gate's field-by-field baseline comparison is unchanged.

### 1.2 Charging and hard caps

Constants in `xsa/runtime/rolling/finite_emit64.hpp`:
`GROUP_MARKER_BITS_PER_SLOT=1`, `GROUP_MARKER_MAX_SLOTS_PER_LANE=22,104,849`,
`GROUP_MARKER_MAX_BYTES_PER_LANE=2,763,107`,
`GROUP_MARKER_MAX_SLOTS_POOL=5,658,841,344`,
`GROUP_MARKER_MAX_BYTES_POOL=707,355,168` (static-asserted against the approval
receipt, and per-lane ≤ the declared 8 MiB `LANE_MARGIN`).

* **Per-lane paths (retained/oversize scan, replay, Run-stage replay).** A
  shared bit-addressed `MarkerPool` holds `lane_bits × nlanes` bits; lane `i`
  owns the exact bit slice `[i·lane_bits, (i+1)·lane_bits)`. This is the only
  way to honor both approved caps at 256 lanes: per-lane byte rounding would be
  256 × 2,763,107 = 707,355,392 B (+224 B over the 707,355,168 B cap), whereas
  the bit-sliced pool is exactly 707,355,168 B at 256 × 22,104,849 bits.
  `MarkerPool` is allocated lazily on first lane-marker use (the job pipeline
  never allocates it) and refuses over `lane_bits` per lane or
  `nlanes·lane_bits`/bytes over the pool cap. Shared boundary bytes are updated
  with masked atomic RMW; interior bytes are plain writes. Held-range arena
  `memmove`s move the matching marker bits (`move_lane_bits_down`).
  `RANGE_NATIVE_LANE_BUDGET` reports `key_group_marker_bytes`,
  `key_group_marker_margin_slack`, `key_group_marker_slots`;
  `RANGE_NATIVE_POOL` reports per-lane slice, total bit-sliced pool bytes and
  both caps.
* **Job-pipeline shared pool (`100 GB` ordinary default and the 1 GB proxy).**
  `MarkerBuffer::allocate_pool(pool_cap)` allocates exactly
  `ceil(pool_cap/8)` bytes (1 bit per pooled slot) as a separate charged pool
  allocation, printed by `KEY_GROUP_MARKER path=pool slots=… bytes=… cap_bytes=
  707355168 cap_slots=5658841344 per_lane_cap_bytes=2763107
  credit=charged_pool`. At 100 GB `pool_cap=5,658,841,344` → exactly
  707,355,168 B; over-cap pools refuse in `MarkerBuffer::allocate_pool`.
* **No silent allocation.** All marker storage is allocated through
  `MarkerBuffer`/`MarkerPool`; every over-cap or out-of-range slot access hard
  refuses with a named `KEY_GROUP_MARKER_REFUSED` line and exit 75
  (`MarkerCredit` tracks live/peak and enforces the whole-pool byte cap
  atomically). `refusals=0` on every exact arm; refusal evidence is in
  `logs/gates/refuse-pool-slots.log` and `refuse-whole-pool.log`.
* **Geometry note (documented sizing).** 1 GB default `slot_cap=22,105,252`
  exceeds the approved 22,104,849-slot per-lane cap by 403 slots. The lane
  marker slice is hard-capped at 22,104,849 bits (2,763,107 B); 1 GB retained
  packing uses at most ~9,999,093 slots per lane (each lane holds one range),
  and any attempt to use a slot offset beyond the slice refuses
  (`key-group marker … extent`). 10 GB/100 GB use `slot_cap=22,104,849`
  exactly at the cap.

## 2. Changes (source diff: 6 files)

All edits are in the unconditional default byte path; no flag, env switch,
alternate builder, credit formula, grant, target, worker/lane count, plan or
artifact format is added or changed.

* `xsa/runtime/rolling/finite_emit64.hpp`
  * `GroupMarker`, `MarkerBuffer`, `MarkerPool`, `MarkerCredit` (bounds, hard
    caps, atomic edge writes, bit-sliced lane pool, held-range bit move,
    refusal/credit reporting).
  * `sort_slots`/`exact_sort_k12`/`exact_tie_sort`/`mark_sorted_runs`: exact
    marker production (cached spans in the radix path, bounded batched fallback
    above the cache cap, small/dynamic fallback).
  * `order` and `expand` accept an optional `const GroupMarker*`; `expand` uses
    `next_start` for group ends when present; `plan_direct_tiles` uses the
    marker for equal-key extension.
  * `seam_slots` shared exact seam proof from stored 16 key bytes; `prepare`
    reports/checks the per-lane marker within `LANE_MARGIN`.
* `xsa/runtime/bit6/one_expansion_grid.hpp`
  * `order_cached` takes/passes the marker; `GridAccum::process_job` consumes
    the marker (preserving logical W62 counters) and uses `seam_slots`;
    `seam_cached` forwards to it.
* `xsa/runtime/pfp/range_fragment.cpp`
  * Wires-stage retained scan, oversize scan, retained replay and Run-stage
    `emit_job_interval` order/expand pass the shared per-lane or pool marker;
    held-range arena memmove moves marker bits; `RANGE_NATIVE_POOL` /
    `RANGE_NATIVE_LANE_BUDGET` charge fields; `KEY_GROUP_MARKER` stage report.
* `xsa/runtime/pfp/job_order_pipeline.hpp`
  * `MarkerBuffer pool_marker` allocated/charged at `pool_cap` (1 bit/pooled
    slot); `PipeTile::marker_base`; ordering passes pool marker to
    `order_cached`, `GridAccum`, `plan_direct_tiles`; expansion workers pass
    the tile marker view to `expand<0/1>`; `RANGE_FRAG_JOB_PIPELINE` appends
    `key_group_marker_pool_bytes` / `key_group_marker_peak_bytes`.
* `xsa/runtime/pfp/range_native.cpp`
  * `Engine`/`LaneEngine` marker accessors (`marker_view`,
    `marker_ready`, `marker_move_down`); `LaneEngine` can share a `MarkerPool`
    by lane index; `RANGE_NATIVE_CAPACITY` appends `key_group_marker_bytes` /
    `key_group_marker_slots`.
* `xsa/tests/key_group_marker_test.cpp` (new)
  * Bounded marker unit/refusal test: caps, unaligned bits, shared-byte views,
    `next_start`, `move_bits_down` (aligned/unaligned), view/extent and
    over-cap refusal exits.

## 3. Paired measurements (shared host; loadavg recorded per arm)

All arms ran sequentially on the same host/binaries/inputs; no other W115
benchmark ran concurrently. Pins/artifacts/counters are deterministic; wall/CPU
are shared-host observations and load varied materially between arms (other
lanes and external users were running). Full metrics are in
`metrics/metrics.json` / `metrics/metrics-summary.txt`; logs in `logs/`.

### 3.1 Ordinary default `xsa build RAW --docs-map MAP -T SCRATCH -o OUT -v`

| fixture | arm | wall s | user+sys CPU s | max RSS KiB | load1 before -> after | pin / cmp |
|---|---|---:|---:|---:|---|---|
| 100 MB (`real-v10-map100`) | base | 12.89 | 152.81 | 3,283,176 | 143→149 | `ee8d83b1…` / 0 |
| 100 MB | cand | 14.68 (1.139×, higher load) | 175.28 | 3,272,556 | 229→206 | `ee8d83b1…` / 0 |
| 1 GB (`rolling-build-1g`) | base | 70.09 | 3,224.92 | 50,215,064 | 154→180 | `5aa10bac…` / 0 |
| 1 GB | cand | **66.88 (0.954×)** | 3,577.81 | 50,100,832 | 206→153 | `5aa10bac…` / 0 |
| 10 GB (`pf-10gb` + `pilemap100`) | base | 1,352.61 | 77,611.50 | 232,393,588 | 149→402 | `5f133df3…` / 0 |
| 10 GB | cand | **962.12 (0.711×)** | **69,671.86 (0.898×)** | 233,328,680 | 196→206 | `5f133df3…` / 0 |

### 3.2 Ordinary-default Wires+Run stage components

| stage | 100 MB base -> cand | 1 GB base -> cand | 10 GB base -> cand |
|---|---:|---:|---:|
| Wires+Run session (`wires_s+run_s`) | 9.394 -> 10.634 | 47.171 -> **44.462 (0.943×)** | 992.815 -> **663.613 (0.668×)** |
| `wires_s` | 9.131 -> 10.335 | 42.796 -> 39.519 | 537.612 -> **351.151** |
| `run_s` | ~0 | ~0 | 432.566 -> **293.453** |
| retained scan | 3.544 -> 4.239 | 24.801 -> **20.924** | 182.418 -> **127.494** |
| replay | 5.370 -> 5.876 | 17.214 -> 17.845 | 268.434 -> **125.651** |
| oversize scan | — | — | 82.287 -> 93.251 |
| `grid_cpu_s` (ONE_EXPANSION_GRID) | 16.68 -> 19.73 | 375.60 -> 393.02 | 10,609.28 -> **8,591.76 (0.810×)** |
| `replay_expand_s` | 63.91 -> 69.95 | 1,352.41 -> 1,348.49 | 31,260.27 -> **13,870.45 (0.444×)** |
| `order_s` | 23.30 -> 29.65 | 724.82 -> 856.47 | 13,981.50 -> 12,568.88 |
| marker peak bytes | 39,576,978 | 392,361,070 | **707,355,168** (= cap) |
| `boundary_steps_replaced` | 44,267,674 | 647,036,644 | 6,581,481,059 |
| `seam_fast_jumps` | 23,613,452 | 367,975,584 | 3,686,678,368 |

### 3.3 1 GB 512-range/256-lane job-pipeline arm (the 100 GB-path proxy)

`xsa build --pfp RAW --docs-map MAP --range-native-internal COLS
--range-native-work W --range-native-fragments --range-native-groups 512
--range-native-workers 256 --range-native-expand-lanes 256
--range-native-target 500000 --range-native-grant 67108864
--range-native-cap 67108864 --range-native-fold-credit 1073741824
--expected-sha 5aa10bac… --expected-size 846903896`

| quantity | base | cand | ratio |
|---|---:|---:|---:|
| load1 before -> after | 179→216 | 153→215 | shared host |
| GNU wall / user+sys CPU | 126.46 s / 11,582.9 s | **109.30 s / 11,466.9 s** | 0.864× / 0.990× |
| helper `stream_wall_s` | 23.233 | 22.975 | 0.989× |
| helper `total_cpu_s` (proc+child) | 2,532.2 | 2,737.7 | 1.081× |
| avg cores / `lane_occupancy` | 109.0 / 0.417 | 119.2 / 0.446 | shared host |
| `order_s` | 756.24 | 827.20 | 1.094× |
| `grid_s` | 530.62 | 540.26 | 1.018× |
| `tile_plan_s` | 8.054 | 5.774 | **0.717×** |
| `expand_s` (includes wait) | 1,186.82 | 1,249.81 | 1.053× |
| `pipe_block_s` / `drain_wait_s` | 340.27 / 149.62 | 318.64 / 165.69 | 0.936× / 1.107× |
| `sink_s` | 443.39 | 454.49 | 1.025× |
| marker pool bytes / peak | — | **38,580,064** / 38,580,064 | `ceil(308,640,512/8)`, `pool_cap=308,640,512` |
| marker groups / steps / seam | — | 1,597,297,504 / 536,154,864 / 257,093,806 | lane pool not allocated (0 B) |

All `ONE_EXPANSION_GRID` semantic counters are identical base vs candidate on
this arm (`rows=1000000666`, `local_runs=368036693`, `closed_runs=368036627`,
`ownership=1`, `m11_samples_seed=5750573`, `view_ops=198688301`,
`position_reads=0`, `ties=31474599`, `successor_reads=194792878`,
`after_head=938179281`, `span=1066734474`, `heap_ops=228638164`,
`run_seam_calls=798648752`, `run_lce_calls=86538313`,
`run_prev_lcp_calls=56604583`, `sweep_witness_raises=375176780`,
`cache_verify_mismatches=0`) and `order_desc=938179281` / `expand_rows=1000000665`
/ `phase_jobs=3825` / `phase_m11=5750573` are unchanged.

Interpretation: the marker removes deterministic boundary/seam work at every
scale (536 M boundary steps and 257 M seam fast jumps on the 1 GB proxy arm;
6.58 B / 3.69 B at 10 GB), and the 10 GB default mixed retained+replay path
shows a clear CPU/wall win (`replay_expand_s` 0.444×, `grid_cpu_s` 0.810×).
The 1 GB job-pipeline proxy arm is CPU-neutral within host noise (GNU user+sys
0.990×, stream 0.989×) while its order stage now pays the marker-build
adjacent comparisons; wall was lower (0.864×) with cand running at higher avg
cores. The 1 GB default arm shows a small wall win but higher recorded CPU on
the candidate under a higher start load (`order_s` +18%); we do not claim a
controlled speedup.

## 4. Exactness, invariants and validation

* **Canonical pins**: 100 MB `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`
  / 91,598,584 B; 1 GB `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`
  / 846,903,896 B; 10 GB `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`
  / 7,780,454,408 B. External `cmp_rc=0` on every base and candidate default
  arm and on the 1 GB job-pipeline arm.
* **Artifact parity (base vs candidate, byte-identical)**:
  `ARTIFACT_PARITY ranges=16 compared=84 mismatches=0` (100 MB),
  `ranges=142 compared=714 mismatches=0` (1 GB),
  `ranges=512 compared=2564 mismatches=0` (10 GB),
  `ranges=512 compared=2564 mismatches=0` (1 GB job-pipeline arm) — includes
  plan/ranges/fragments/chi/tail/wires/carries/state/direct-m1 checkpoint.
* **W62 single-order/one-expansion gate** with baseline:
  `SINGLE_ORDER_PHASE_W62_GATE_PASS pin=5aa10baceb00b657 size=846903896
  groups=512 jobs=3825 order_calls=3825 order_desc=938179281 run_order_calls=0
  expand_rows=1000000665 tiles=116051 pool_cap=308640512
  peak_retained_slots=305676217 boundary_probes=511
  baseline_artifacts=identical`.
* **Marker unit/refusal test**: `KEY_GROUP_MARKER_TEST_PASS cases=4 refusals=4
  failures=0 bits_per_slot=1 cap_per_lane_bytes=2763107
  cap_pool_bytes=707355168`. Refusal evidence: `refuse-pool-slots.log`
  (`term=pool_slots want=5658841345 cap=5658841344`, exit=75) and
  `refuse-whole-pool.log` (`term=whole_pool_bytes want=707355283
  cap=707355168`, exit=75).
* **Other gates**: `DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1
  opt_in=0 …`; `BOUNDARY_SELFTEST_PASS cases=2 fragments=237 open_ranges=231
  zero_run_ranges=174 split_blocks=7 max_ranges_per_block=18`;
  `WIRES_RUN_TEST_PASS comparisons=ok refusals=ok failures=0`;
  `ONE_EXPANSION_TEST_PASS cases=5 failures=0`; `PASS range-fragment journal:
  exact=ee8d83b1… groups=4 refusals=plan/Wires/groups/chi/writer-mode/journal/
  group-log`.
* **Cargo tests** (`logs/gates/cargo-test.log`): `145 passed; 5 failed; 2
  ignored` — exactly the same five pre-existing failures as merged main
  (`build_pfp::forward::tests::forward_dense_starts_giant_and_end`,
  `chain::tests::finish_as_gb_parses_and_defaults`,
  `chain::tests::skip_fit_check_is_the_flag_and_allow_infeasible_is_a_silent_alias`,
  `chain::tests::wit_ram_over_the_memory_cap_is_refused`,
  `qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2`);
  0 new failures.
* **No guard evasion**: no new flag/env/product path, no plan/grant/target/slot
  change, default command remains the ordinary `xsa build RAW --docs-map MAP -T
  SCRATCH -o OUT`; fast-stack guard passes. New fields are appended to existing
  budget/summary lines or emitted on a new `KEY_GROUP_MARKER` line; no existing
  field value changed except those documented (and the marker never alters
  pins/plans/artifacts).

## 5. Honest 100 GB projection (no 100 GB run)

W113 measured 100 GB baseline (ordinary default, base `be7c7b37`): full wall
**7,761 s** (1.1748× the 6,606 s budget, gap 1,155 s); Wires+Run session
**4,619.209 s** (stream 4,496 s); Wires+Run CPU **398,794.1 s** (`grid_s`
163,244.8, `run_position_reads` 57,488). The 100 GB default is all-oversize and
uses the job pipeline, so the 1 GB 512-range/256-lane arm is the shape proxy;
the 10 GB default is a mixed retained+oversize shape (395 retained + 117
oversize) and exercises the shared per-lane bit-sliced marker path.

| basis | measured CPU ratio | projected 100 GB Wires+Run CPU | projected stream | projected full wall | gap to 6,606 s |
|---|---:|---:|---:|---:|---:|
| 1 GB job-pipeline proxy (primary; same job pipeline path) | GNU user+sys 0.990×; stream 0.989× | ~394,800 s (−4,000, −1.0%) | ~4,569 s (−50 s) | ~7,711 s | ~1,105 s |
| 10 GB mixed/default (optimistic upper bound) | GNU user+sys 0.898× | ~358,100 s (−40,700, −10.2%) | ~4,148 s (−471 s) | ~7,290 s | ~684 s |

This is a **projection, not a 100 GB claim**. The primary proxy is the job
pipeline (the 100 GB path); its CPU is neutral-to-−1% in this shared-host
window, while the mixed 10 GB path shows a much larger win dominated by the
retained/replay marker seam and boundary removal (`replay_expand_s` 0.444×).
Even the optimistic 10 GB-scaled bound leaves ~684 s above the one-day budget,
and the conservative job-pipeline bound leaves ~1,105 s. One-day is **not**
unlocked by this lane.

## 6. Residual risks / next steps

1. **No 100 GB run** (lane instruction): the 100 GB numbers are arithmetic
   from paired 1 GB/10 GB arms plus the W113 ledger. The 1 GB pipeline proxy is
   CPU-neutral, so the marker alone may not deliver a large 100 GB job-pipeline
   wall reduction; its main measured win is on the mixed retained/replay path
   (10 GB default) and it removes deterministic work (10 GB: 6.58 B boundary
   steps + 3.69 B seam fast jumps).
2. **Shared-host load**: load1 varied 143–430 during this lane; wall/CPU ratios
   are observations. The deterministic evidence is marker credit/refusal
   boundaries, exact pins/artifacts, grid counter parity and the marker work
   counters above.
3. **1 GB geometry edge**: default 1 GB `slot_cap=22,105,252` exceeds the
   approved 22,104,849-slot per-lane marker slice by 403 slots; the slice is
   hard-capped at 22,104,849 bits (2,763,107 B), actual 1 GB usage is ≤ ~10M
   slots/lane, and any access past the slice refuses. A future geometry that
   actually needs >22,104,849 slots on one lane will refuse by design.
4. **Order-stage marker build cost**: the exact group boundaries are now built
   during the sort (cached adjacent comparisons), which raised `order_s` on the
   1 GB/10 GB default arms in this window; a future lane could fold the
   boundary bit into the exact-tie comparison pass or fast-path singleton
   `next_start` to recover that cost.
5. **Per-lane pool uses masked atomic RMW on shared edge bytes** between
   adjacent lane slices/job blocks; interior bytes are plain. Verified by exact
   pins/artifacts and W62 parity across 256-lane runs, but any future producer
   that writes overlapping marker views concurrently must preserve the same
   edge convention.
6. **Unchanged / out of scope**: token/XSTK2/A10/A10-plan, Route credit (no
   2 GiB increase; stop-hist approved separately), W49 fallback path,
   fold/assembly tail, Pile/serving/scale, 100 GB run. No hidden flags/env
   opt-ins; no guard evasion.

## 7. Receipt contents and reproduce

- `README.md` (this file), `metrics/{metrics.json,metrics-summary.txt}`
- `identity/{build-base.log,build-cand.log,xsa-base.sha256,xsa-cand.sha256,
  version-base.txt,version-cand.txt,version.json,bundle-path.txt,source-diff.patch}`
  (base binary built from `git archive f1da5b0c`; its `source_sha256`
  `5206f0b0…` equals merged main W113's source digest, because `f1da5b0c` only
  added the approval receipt/roadmap lines)
- `logs/default/{base,cand}-{100m,1g,10g}/` (time, load, free, df, rc, pin,
  size, cmp, scratch bytes, full stderr, `range-fragment-logs/{stages,fold,assemble}.stderr`)
- `logs/wires-1g/{base,cand}/` (1 GB job-pipeline arm logs)
- `logs/artifact-parity-{default-100m,default-1g,default-10g,wires-1g}.log`
- `logs/gates/` (`guard.log`, `selftest.log`, `w49-unit.log`,
  `one-expansion-test.log`, `marker-test.log`, `refuse-pool-slots.log`,
  `refuse-whole-pool.log`, `w62-gate-1g-pipe256.log`,
  `range-fragment-journal.log`, `cargo-test.log`)
- `scripts/{run_default.sh,run_wires_arm.sh,run_gates.sh,copy_logs.sh,
  artifact_parity.py,collect_metrics.py,verify_w115.py}`

```
# builds (no env gates; base from git archive f1da5b0c)
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w115-target-cand BUILD_JOBS=4 \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa

# ordinary default pins (scripts/run_default.sh <xsa> <work> RAW MAP REF 0-255 10 -v)
# 100 MB: /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/{raw,map}
# 1 GB:   /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/{raw,map}
# 10 GB:  /mnt/nvme2n1/erikg/pf-10gb.txt + /mnt/nvme2n1/erikg/pilemap100

# 1 GB job-pipeline arm
scripts/run_wires_arm.sh <xsa> <work> RAW <1g-cols> MAP 5aa10bac… 846903896

# gates
bash scripts/run_gates.sh
python3 scripts/collect_metrics.py
python3 scripts/verify_w115.py   # W115_RECEIPT_VERIFY
```
