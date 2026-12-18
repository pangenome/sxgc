# W41 fused order-once oversized-range path with row-derived LocalWiresSink

Base: `main` `e41c03cc` ("merge: fused exact order-once oversized-range prototype
(W40)"). Isolated worktree only; no push/merge; no Emender/Tier-2 or
Architecture-B edits. The default build/runtime path, canonical pins, journal
v4, chi-only writer, tail-v2 and group log are unchanged. The path is
compile-gated by `-DONE_EXPANSION_PROTOTYPE`
(`XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1`), runtime-gated by
`ONE_EXPANSION_PROTOTYPE=1 ONE_EXPANSION_FUSED_OVERSIZE=1`, and falls back to
the unchanged two-pass `wires`+`run` schedule whenever the gate is unset or
the range is not a single whole cold-carry oversize range. **Default activation
remains NO-GO.**

## 1. What was implemented (row-derived Wires in the fused path)

`xsa/runtime/pfp/range_fragment.cpp` changes the gated single-range fused
prototype `scan_fused_oversize_range` / `FusedOversizeEmit`:

- For a forced-oversize single whole range (`K=1`, `load[g] > slot_cap`, cold
  carry, no start/end open run, no exact/rank-window job, no partial-job
  interval, every job fits the lane slot arena), each job is still ordered
  once into the existing bounded per-job lane arena (now plain
  `Emit::order`, no cached-symbol/monotonic-check pass), and the same ordered
  slots are expanded once into the replay `FragRowSink`.
- A composing `FusedRowWiresSink` forwards every expanded row (and the row-0
  END sentinel) to both the replay sink and a `LocalWiresSink`. The row stream
  is therefore the only source of both:
  1. the fragment, chi-only writer (W1 capsule), context tail and writer carry,
     and
  2. the exact `LocalWireSummary`/carry fields (`rows`, `local_runs`,
     `first`/`last` boundary runs, per-symbol `count`/`bytes`, middle
     `DirectGroupScan` head/tail/count/bytes, `min_clamp`, `max_raise` and
     cold sweep state), with the same `mid.first_p/last_p` assignment as the
     reference `scan_local_lane`.
- `one_expansion::GridAccum` and the homogeneity certificate are skipped for
  this supported geometry: no `build_cert` call, no `ONE_EXPANSION_GRID_CERT`,
  no `ONE_EXPANSION_GRID`, and no descriptor-grid counters
  (`grid_cpu_s=0`, `cert_ops=0`, `cert_bytes=0`, `cert_cpu_s=0`,
  `grid_ranges=0`, `cert_built=0`).
- The summary/carry ownership and m11 stride checks are preserved from the
  row-derived fields:
  - the fragment's `runs_closed` is checked against the sink's exact
    `local_runs`, and the fragment's m11 seed count is checked against
    `sample_count(local_runs, sa_stride)`;
  - the global composition check builds the `descriptor_grid::Grid` six-field
    projection directly from each row-derived summary (`rows`, `local_runs`,
    first/last code and len), applies the existing
    `closed_runs`/`closed_bases` ownership formula, checks range
    `runs`/`first_run` against the composed prefix, and checks
    `sum(closed_runs) == composer.run_prefix` and the stride sampler count.
- A new gated summary line reports what applies to the row-derived path:
  `ONE_EXPANSION_ROW_WIRES enabled=1 ranges=... checked=... fallback=0
  primary_wires=... exact_jobs=... exact_desc=... exact_mass=... rows=...
  local_runs=... closed_runs=... ownership=1 m11_samples_seed=...
  grid_ranges=0 cert_built=0 grid_cpu_s=0.000000 cert_ops=0 cert_bytes=0
  cert_cpu_s=0.000000`.
  The descriptor-grid-only counters documented in the W40 receipt
  (`view_ops`, `position_reads`, `pos_singletons`, `zero_singletons`, `ties`,
  `homog_ties`, `mixed_ties`, `successor_reads`, `slot_cache_reads`,
  `after_head`, `span`, `heap_ops`, `cache_verify*`, `order_cached`,
  `order_monotonic_checks`, `run_seam_calls`, `run_position_reads`,
  `run_lce_calls`, `run_prev_lcp_calls`, `homog_tie_*`,
  `run_seam_slot_cached`, `sweep_witness_raises`) do not apply because no
  GridAccum runs; they are not reported as zeros. `RANGE_FRAG_RANGE` carries
  `fused=1 row_wires=1`.
- Independent verification/oracle is preserved: `ONE_EXPANSION_VERIFY_WIRES=1`
  runs the unchanged reference `scan_local_lane` (separate order + row
  expansion through `LocalCollector`) and compares every `LocalWireSummary`
  field with `check_local_wire_equal`; it still runs the exact reference
  expansion, so it reports two orders and two expansions while the row-derived
  summary remains the fused-pass one. W40's grid==Wires oracle (`grid` vs
  `scan_local_lane`) remains the transitive independent grid proof.
- Fallback/exactness is unchanged: if any precondition fails (`job.exact`,
  partial job interval, empty/oversize job, `start_open`/`end_open`, non-cold
  range, `K != 1`) the fused call is skipped and the existing
  `scan_local_lane_oversize`/retained grid or `scan_local_lane` Wires path and
  two-pass schedule are used. With the runtime gate unset, the code path is
  the previous code path including the `nlanes <= 1` `wires_with_engine`
  early return.
- `lean/PfpGridAlgebra.lean` adds the small core theorem
  `fused_row_wires_matches_grid` (`project jobs.flatten = (foldJobs (jobs.map
  grid)).val`): the six summary fields read from the one row expansion are
  exactly the per-job descriptor-grid fields, so dropping the grid pass changes
  no Wires summary field. No Mathlib, no `sorry`, no new axioms.

### Remaining wiring (explicit, not hidden)

Full K>1 / 100 GB fusion is still not supported and remains on the unchanged
two-pass schedule: cross-range carry, open-run boundary, global run base,
m11/m12/m13 phase and sample state depend on the composed local summary of
neighbouring ranges. Retaining ordered slots across carry composition would
require corpus-proportional state (and no ordered-slot spool is allowed). The
W41 gains apply to the supported single whole cold-carry range; the W37
production two-pass counters remain the 100 GB behavior.

## 2. Identity and builds

| build | binary SHA-256 | bundle | source_sha256 | compile gates |
|---|---|---|---|---|
| gated 4-flag (`/tmp/w41-target-gated/release/xsa`) | `01fd2bf04896bb0eabe58d8789931dcecf42aaaae770008422df2cb643dcdd4c` | `57b990f544586bdeaf374e399cfaf4728d48e45b2670e11e02c62ed0b389f328` | `331516a74c7a613125a68edcc619e8b7c78d01086d40ae4b4a893dfdbaa23c39` | `ONE_EXPANSION_PROTOTYPE`, `PARALLEL_ROUTE_REFINE`, `COMPRESSED_CHI_CHUNKS`, `PAGED_ROUTE_DIRECTORY` |
| default (no compile gate, `/tmp/w41-target-default/release/xsa`) | `e9efddbd8162f787ee8e466ce68590d4b2a1c26a8c0e42c09a1923554e928b8b` | `730f11b545a1e3e5be0c3d15af64a1afdd1731f5012d96f17e062501e90037d5` | `331516a74c7a613125a68edcc619e8b7c78d01086d40ae4b4a893dfdbaa23c39` | none |

Both builds were from the changed worktree (`git` `e41c03cc`, dirty; changed
source hashes in `sources.sha256`); build logs in `identity/`. Run-time env on
all gated runs below:
`ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1
PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_ROUTE_POOL=64
PFP_PAGED_ROUTE_DIRECTORY=1`, plus `ONE_EXPANSION_FUSED_OVERSIZE=1` on fused
runs only (and `ONE_EXPANSION_VERIFY_WIRES=1` on the verify arm).

## 3. Exact gates

### 100 MB forced oversize K=1 (cold carry) - exact pin and parity

Inputs: raw `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw`
(100,000,503 B), map `.../inputs/map`, columns `/tmp/range-summary-100m/columns`;
geometry `groups 1 workers 16 lanes 16 target 1000000 grant/cap 1073741824`;
forced oversize: range `load=95,434,516 > slot_cap=19,392,476`, 146 jobs.

| arm | wall (s) | user+sys CPU (s) | max RSS (KiB) | Wires (s) | Run (s) | order_calls | order_desc | expand_rows | grid_cpu_s | cert_cpu_s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| default two-pass (gated binary, fused env unset) | 268.770 | 295.42 | 527,920 | 117.369789 | 147.301558 | 292 (146+146) | 190,869,032 (2x) | 200,001,006 (2x) | - | - |
| W41 fused row-derived | **161.650** | **187.83** | 482,944 | 157.494836 | 0 (adopted) | **146** | **95,434,516** | **100,000,503** | **0** | **0** |
| W41 fused + `VERIFY_WIRES` | 267.250 | 293.35 | 480,644 | 263.044000 | 0 (adopted) | 292 (fused+reference) | 190,869,032 (2x) | 200,001,006 (2x) | 0 | 0 |

- Exact canonical pin/size: **`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`**,
  **91,598,584 B**, all three arms.
- W41 fused gate (`tests/fused-row-wires-gate-100m.log`):
  ```
  FUSED_ROW_WIRES_GATE_PASS pin=ee8d83b1d41a9cca size=91598584 groups=1
    order_calls=146 order_desc=95434516 expand_rows=100000503
    closed_runs=38647521 m11_samples_seed=603868 row_wires=1/1
    ownership=1 grid_skipped=1 cert_skipped=1 contexts_text_at_zero=1/1
    spool_count=0 chi.0=byte_identical
    duplicate_order_once=146->2x_removed
    two_pass_expand_rows=200001006->fused=100000503
  ```
- `ONE_EXPANSION_ROW_WIRES` on 100 MB fused: `enabled=1 ranges=1 checked=1
  fallback=0 primary_wires=1 exact_jobs=0 exact_desc=0 exact_mass=0
  rows=100000504 local_runs=38647521 closed_runs=38647521 ownership=1
  m11_samples_seed=603868 grid_ranges=0 cert_built=0 grid_cpu_s=0.000000
  cert_ops=0 cert_bytes=0 cert_cpu_s=0.000000`.
- No `ONE_EXPANSION_GRID`, `ONE_EXPANSION_GRID_CERT`,
  `ONE_EXPANSION_GRID_FALLBACK`, or `ONE_EXPANSION_GRID_UNSUPPORTED` lines;
  the certificate/grid pass is absent (`tests/stages-100m-fused.stderr`).
- Artifact parity: default vs W41 fused vs the W40 default work tree are
  **byte-identical** for `index`, `fragments/frag.0`,
  `full/range.0/{tail,chi,chi-carry,writer-carry}`, `wires/local.0`,
  `carries/{carry.0,full.0}` (`tests/artifact-sha256-100m.txt`); chi bytes are
  the sealed compressed chunk file and are byte-identical
  (`chi_bytes=13,691,786`). Writer reconciliation: `ONE_EXPANSION_WRITER
  range_id=0 ... events=38647521 ordinary=29716217 deferred=125 finish=5
  total=29716347 state_ok=1 carry_ok=1`.
- `ONE_EXPANSION_VERIFY_WIRES=1` oracle (`tests/fused-row-wires-gate-100m-verify.log`):
  `FUSED_ROW_WIRES_GATE_PASS ... order_calls=292 order_desc=190869032
  expand_rows=200001006 closed_runs=38647521 m11_samples_seed=603868
  row_wires=1/1 ownership=1 grid_skipped=1 cert_skipped=1` rc=0, exact pin; all
  `LocalWireSummary` fields matched the independent `scan_local_lane`
  reference (`tests/stages-100m-fused-verify.stderr`).
- Work-sum comparison on the same 100 MB geometry: W40 fused (direct timer)
  order 49.267274 + expand 99.594229 + grid 51.488354 + cert 1.675819 =
  202.025676 s; W41 row-derived order 49.267695 + expand 103.110989 (= 99.594
  + 3.517 sink) + grid 0 + cert 0 = 152.378684 s (**1.326x** work-sum, grid/cert
  removal net of the 35.2 ns/row sink overhead). Predicted wall from W40 211.249
  - 51.488 - 1.676 + 3.517 = 161.602 s; measured **161.648 s**. Same-run
  default two-pass work-sum is 94.810 + 164.719 = 259.529 s (**1.703x**), and
  the W40 default receipt work-sum 278.652 s is **1.829x**. Wall ratio to the
  same-run default is **1.662x** (268.770 -> 161.650 s); CPU ratio **1.573x**
  (295.42 -> 187.83 s).

### 1 GB forced oversize K=1 (same row-derived gate, canonical pin)

Inputs: raw `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw`
(1,000,000,665 B), map `.../in/map`, columns
`/mnt/nvme2n1/erikg/ladder/d1g-scratch/.xsa-pfp-88afe00515761d2a/columns`;
geometry `groups 1 workers 64 lanes 16 target 10000006 grant/cap 1073741824`;
forced oversize (`load=938,179,281 > slot_cap=18,220,898`), 142 jobs, exact
canonical pin **`5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`**,
**846,903,896 B**.

- W41 gate (`tests/fused-row-wires-gate-1g.log`): `FUSED_ROW_WIRES_GATE_PASS
  pin=5aa10baceb00b657 size=846903896 groups=1 order_calls=142
  order_desc=938179281 expand_rows=1000000665 closed_runs=368036627
  m11_samples_seed=5750573 row_wires=1/1 ownership=1 grid_skipped=1
  cert_skipped=1 contexts_text_at_zero=1/1 spool_count=0`; rc=0.
- `ONE_EXPANSION_ROW_WIRES`: `rows=1000000666 local_runs=368036627
  closed_runs=368036627 ownership=1 m11_samples_seed=5750573 grid_ranges=0
  cert_built=0 grid_cpu_s=0.000000 cert_ops=0 cert_bytes=0 cert_cpu_s=0.000000`;
  no grid/cert lines (`tests/stages-1g-fused.stderr`).
- Measured: wall **1512.410 s (25:12.41)**, user 1687.35 + sys 115.10 =
  1802.45 CPU-s (single lane), max RSS **4,571,500 KiB** (~4.36 GiB); helper
  session 1491.492 s, Wires 1483.889 s (oversize scan 1483.801 s), Run adopted
  (0 s); `order_s=494.932`, `expand_s=912.456`, `order_calls=142`,
  `order_desc=938,179,281` once, `expand_rows=1,000,000,665` once.
- Artifact parity with the W40 1 GB grid-derived work tree: **byte-identical**
  `index`, `fragments/frag.0`, `full/range.0/{tail,chi,chi-carry,writer-carry}`,
  `wires/local.0`, `carries/{carry.0,full.0}` (`tests/artifact-sha256-1g.txt`).
- Work-sum: W41 494.932 + 912.456 = **1,407.388 s** vs W40 grid-derived
  764.647 + 754.976 + 22.555 + 1,214.810 = **2,756.987 s** (**1.959x**).
  Caveat: the W40 1 GB arm's per-descriptor/row costs were ~1.3-1.6x its own
  100 MB run (host/CPU-scaling variance: order 815.0 ns/desc vs W41 527.5,
  expand 1214.8 ns/row vs W41 912.5; the 100 MB paired run had order 516.24
  ns/desc on both). The deterministic work removal is the grid+cert 777.5 s
  plus the measured sink overhead; the 1 GB wall is recorded as measured, not
  claimed as a pure-code 1.88x.

### 10 GB plan / K>1 fallback

- The W40 10 GB W17 plan receipt (`d126dae1b9431c369a5151df461166f6048f380df94ee7ca686402015d5e6d5e`,
  5,926 B, 297 jobs / 64 ranges) is planning-only and untouched by W41; it was
  not re-run. Full K>1/100 GB fusion is not supported (section 1).
- K>1 fallback proof on 100 MB g16 with the gated binary and
  `ONE_EXPANSION_FUSED_OVERSIZE=1` set (`tests/stages-100m-g16-fallback.stderr`):
  `fused_single` is false for `K=16`, so the unchanged retained grid two-pass
  path runs (`ONE_EXPANSION_GRID enabled=1 ranges=16 checked=16 fallback=0
  primary_wires=16 ... grid_cpu_s=46.994168 cert_cpu_s=1.402395`,
  `RANGE_FRAG_RETAIN retained_ranges=16 replayed=16 replay_rows=100000503`,
  `RANGE_FRAG_RUN ranges=0 adopted_retained=16`), with **zero**
  `ONE_EXPANSION_ROW_WIRES` and **zero** `fused=1`/`row_wires=1` lines, exact
  pin `ee8d83b1...` / 91,598,584 B, wall 20.54 s.

### Default compile-gate ignore smoke

Default no-compile-gate binary with all six runtime envs set (including
`ONE_EXPANSION_PROTOTYPE=1 ONE_EXPANSION_FUSED_OVERSIZE=1`) on 100 MB g16
(`groups 16 workers 16 lanes 16 target 1000000 grant/cap 1 GiB`): rc=0, exact
pin `ee8d83b1...` / 91,598,584 B, **zero**
`ONE_EXPANSION|fused=1|row_wires=1` lines
(`tests/stages-100m-defaultbin.stderr`), wall 19.50 s. Compile gates are
required for every prototype line.

## 4. Counters, timings and updated 100 GB projection

Measured 100 MB/1 GB/fallback counters are in section 3 and
`metrics/metrics.tsv`.

### W37 100 GB exact counters used for projection

W37 full 100 GB combined gate (main `fb71e3b5`, receipt
`../full-100g-combined/`): wall 15,393.7 s (2.33x 6,606 s one-day budget);
Route 2,624.9 s; Wires 5,637.5 s (order_s=158,182.848, grid_cpu_s=99,666.551,
cert_cpu_s=1,365.993, expand_s=0, order_calls=12,372, order_desc=84,966,237,833);
Run 5,792.1 s (order_s=163,107.931, expand_s=183,298.631, expand_rows=1e11,
order_calls=12,372, order_desc=84,966,237,833); assembly+fold+hash 1,010.2 s;
`row_expansions=1` already; 512/512 ranges oversized/nonretained.

W37 measured work-sum: order (both passes) 321,290.779 + grid 99,666.551 +
cert 1,365.993 + expand 183,298.631 = **605,621.954**.

- **W40 fused grid projection** (reference): one order (average 160,645.390)
  + grid + cert + expand = 444,976.565 -> 1.361x work-sum; Wires+Run 8,397.9 s,
  total 12,033.0 s (W40 README rounded 12,040 s) = 1.82x budget.
- **W41 row-derived projection**: one order 160,645.390 + expand 183,298.631
  + measured sink overhead 35.167 ns/row x 1e11 rows = 3,516.7 work-sum s =
  **347,460.8** -> **1.743x** work-sum. At W37's observed 52.9-core average
  occupancy (Wires+Run 11,429.7 s / 605,621.954), projected Wires+Run =
  **6,557.5 s**; with W40's projection convention (Route 2,624.9 + assembly/
  fold/hash 1,010.2 = 3,635.1 s) total = **10,192.6 s = 1.54x** one-day
  budget. Including the W37 residual controller overhead (329.0 s) gives
  **10,521.5 s = 1.59x** budget. Still above the 6,606 s one-day budget.
- The W40 hypothetical no-sink bound was 343,944 work-sum -> 6,491.1 Wires+Run
  -> 10,126.2 total (1.53x); W41's measured sink overhead adds 3,516.7
  work-sum (~66.4 s total) and lands at 10,192.6 s. Reaching the 6,606 s
  one-day total still needs ~1.54x lower order/expand cost or more cores.
- The sink overhead estimate is deliberately taken from the paired 100 MB
  W40/W41 measurements (99.594 -> 103.111 s = 3.517 s for 100,000,503 rows,
  35.2 ns/row). The 1 GB W41 wall is host-variance-affected as noted above;
  using its raw per-row numbers would lower the projection but would mix CPU
  scaling/host effects.

## 5. Files

- `README.md`, `sources.sha256`, `identity/` (build logs, binary/bundle/version
  identity), `tests/` (gate logs, stages/coordinator stderr, artifact hashes,
  verify/1g/fallback logs, Lean build/axioms), `metrics/metrics.tsv`.
- Changed source: `xsa/runtime/pfp/range_fragment.cpp`,
  `xsa/tests/fused_row_wires_gate.py` (new), `lean/PfpGridAlgebra.lean`.
- W40's grid-fused gate script `xsa/tests/fused_oversize_range_gate.py` and its
  receipt remain the historical W40 grid contract; W41 changes the fused path to
  row-derived Wires and is validated by `xsa/tests/fused_row_wires_gate.py`.
