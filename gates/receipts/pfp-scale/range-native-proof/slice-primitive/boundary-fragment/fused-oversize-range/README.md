# W40 fused exact oversized-range execution prototype (order once: grid/Wires + replay)

Base: `main` `fb71e3b5` ("merge: full 100 GB combined product gate receipt
(W37)"). Isolated worktree only; no push/merge; no Emender/Tier-2 or
Architecture-B edits. The default build/runtime path, canonical pins, journal
v4, chi-only writer, tail-v2 and group log are unchanged. The prototype is
compile-gated by `-DONE_EXPANSION_PROTOTYPE`
(`XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1`), runtime-gated by
`ONE_EXPANSION_PROTOTYPE=1 ONE_EXPANSION_FUSED_OVERSIZE=1`, and falls back to
the unchanged two-pass `wires`+`run` schedule whenever the gate is unset or
the range is not a single whole cold-carry oversize range. **Default activation
remains NO-GO.**

## 1. What was implemented (bounded fused prototype)

`xsa/runtime/pfp/range_fragment.cpp` adds the gated single-range fused path
`scan_fused_oversize_range` / `FusedOversizeEmit`:

- For a forced-oversize single whole range (`K=1`, `load[g] > slot_cap`, cold
  carry, no start/end open run, no exact/rank-window job, no partial-job
  interval, every job fits the lane slot arena/sort scratch), the helper runs
  one descriptor order per job into the existing bounded per-job lane arena
  (`one_expansion::order_cached`, same cached-symbol rule `pair && payload <=
  56`). The same ordered slots feed:
  1. `one_expansion::GridAccum::process_job` in ascending job order (exact
     descriptor grid/Wires summary, m11 seed ownership, zero sampled-tail
     position reads), and
  2. `Emit::expand<1>` (or `<0>` in sideband mode) into the existing replay
     `FragRowSink`: fragment, chi-only writer (W1 capsule), context tail and
     writer carry are produced in that same pass in deterministic lexical job
     order.
- The derived `LocalWireSummary` is converted by the existing
  `local_wire_from_grid` exactly as the W20/W37 oversized scan, validated
  against grid rows/runs/count/bytes/first/last fields, and stored in the
  usual `wires/local.<g>`/carry composer path. The fragment open/closed run
  check uses the grid-derived expected run count for the cold single range.
- The fused range writes `fragments/frag.<g>` and `full/range.<g>/{chi,tail,
  chi-carry,writer-carry}` during the `wires` stage; `frag_session` marks the
  range produced and the `run` stage adopts it (`RANGE_FRAG_RUN ranges=0
  adopted_retained=1`). `RANGE_FRAG_SCAN/RANGE_FRAG_RANGE` carry `fused=1`,
  and `ONE_EXPANSION_GRID` reports the exact grid counters.
- Fallback/exactness: if any precondition fails (`job.exact`, partial job
  interval, empty/oversize job, `start_open`/`end_open`, non-cold range) the
  fused call is skipped and the unchanged `scan_local_lane_oversize` plus
  two-pass `emit_ranges_with_engine` schedule is used. With the runtime gate
  unset, `wires_and_replay_with_engine` is byte-for-byte the previous code
  path (including the `nlanes <= 1` `wires_with_engine` early return).
- `ONE_EXPANSION_VERIFY_WIRES=1` runs the reference Wires row expansion in
  addition and compares every `LocalWireSummary` field through the existing
  `check_local_wire_equal` oracle.

`xsa/tests/fused_oversize_range_gate.py` (new) checks the fused and unchanged
two-pass work trees: canonical pin/size, journal v4 / chi-only / tail-v2,
group log, 100% contexts `text_at_calls=0`, no spool artifacts,
one-expansion grid ownership/m11 stride/counters, fused scan/range/run
accounting, one order per job and one expansion row stream, and when a default
work tree is supplied the exact artifact/chi parity plus the measured 2x -> 1x
order elimination.

`lean/PfpGridAlgebra.lean` adds one small core theorem
`fused_order_once_work` (no Mathlib, no `sorry`, no new axioms; depends only
on `propext`): `orderWork 1 jobs = orderWork 2 jobs - jobs`.

### Remaining wiring (explicit, not hidden)

Full 100 GB fusion was **not** completed in one pass because the carry/boundary
state is a cross-range dependency:

- A range's incoming `CarryIn`/`GroupCarry`, `start_open`/`end_open`
  continuation state, global run base, m11/m12/m13 sample phase and
  `occ/cum/lastSample` state all depend on the composed local summary of the
  previous range (and the next range's first byte for `end_open`). At 100 GB
  all 512 ranges run in parallel across 64 lanes; retaining ordered slots to
  reuse across the carry composition would need 134-184 M slots per range
  (~3.2-4.4 GB/lane, ~205-282 GB for 64 lanes), violating the 1 GiB grant and
  the no-corpus-proportional-state rule (and no ordered-slot spool is allowed).
- Extending the existing W1 capsule to make the **fragment** carry-independent
  (global run base, m11/m12/m13 directory/sample phase and open-run prefix
  merge) or scheduling ranges in carry order with intra-range job/tile
  parallelism is the next required step; that is deliberately not claimed
  here. The W37 production two-pass counters remain the 100 GB behavior.

## 2. Identity and builds

| build | binary SHA-256 | bundle | source_sha256 | compile gates |
|---|---|---|---|---|
| gated 4-flag (`/tmp/w40-target-gated/release/xsa`) | `ef37049673c7e2a2d6e856679ec4eb7b5ebf2dcdae510ade2acec78ae8abc00a` | `5bb529d8fd23048708da9253c00b819fa93542e5cf0277dba205578cae9ef3b3` | `9044a69897ee5acaa76b4eb9e27792d9f5f75fd8934cfc1aa79ae40e2f5795a6` | `ONE_EXPANSION_PROTOTYPE`, `PARALLEL_ROUTE_REFINE`, `COMPRESSED_CHI_CHUNKS`, `PAGED_ROUTE_DIRECTORY` |
| default (no compile gate, `/tmp/w40-target-default/release/xsa`) | `8bc2af5b6835e47f4205c8b9459f61f3c5ff416e2bebb25691428fb56a9cf559` | `0d4de6f77c4b7a77a2ba8a8e071f06e7324ae9915d4c9d5920f44c216ca158c6` | `9044a69897ee5acaa76b4eb9e27792d9f5f75fd8934cfc1aa79ae40e2f5795a6` | none |

Both builds were from the changed worktree (`git` `fb71e3b5`, dirty; changed
source hashes in `sources.sha256`); build logs in `identity/`. Run-time env on
all gated runs below:
`ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1
PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_ROUTE_POOL=64
PFP_PAGED_ROUTE_DIRECTORY=1`, plus `ONE_EXPANSION_FUSED_OVERSIZE=1` on fused
runs only. `taskset -c 0-63` (64 physical cores; 100 MB verify used `16-31`).

## 3. Exact gates

### 100 MB forced oversize K=1 (cold carry, exact oracle)

Inputs: raw `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw`
(100,000,503 B), map `.../inputs/map`, columns `/tmp/range-summary-100m/columns`;
geometry `groups 1 workers 16 lanes 16 target 1000000 grant/cap 1073741824`;
forced oversize: range `load=95,434,516 > slot_cap=19,392,476`, 146 jobs.

| arm | wall (s) | user+sys CPU (s) | max RSS (KiB) | Wires (s) | Run (s) | order_calls | order_desc | expand_rows |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| default two-pass (gated binary, fused env unset) | 287.875 | 314.78 | 534,732 | 127.448 | 156.235 | 292 (146+146) | 190,869,032 (2x 95,434,516) | 200,001,006 (2x 100,000,503) |
| fused `ONE_EXPANSION_FUSED_OVERSIZE=1` | **211.249** | **237.91** | 484,932 | 207.076 | 0 (adopted) | **146** | **95,434,516** | **100,000,503** |

- Exact canonical pin/size: **`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`**,
  **91,598,584 B**; external `cmp_rc=0` against
  `/tmp/range-summary-100m/assembled.index` (`tests/cmp-100m-ref.txt`).
- `fused_oversize_range_gate.py` output (`tests/fused-oversize-range-gate-100m.log`):
  ```
  FUSED_OVERSIZE_RANGE_GATE_PASS pin=ee8d83b1d41a9cca size=91598584 groups=1
    order_calls=146 order_desc=95434516 expand_rows=100000503
    closed_runs=38647521 m11_samples_seed=603868 grid_primary=1/1
    ownership=1 contexts_text_at_zero=1/1 spool_count=0 chi.0=byte_identical
    duplicate_order_once=146->2x_removed
    two_pass_expand_rows=200001006->fused=100000503
  ```
- Artifact parity default vs fused: **byte-identical** `fragments/frag.0`,
  `full/range.0/{tail,chi,chi-carry,writer-carry}`, `wires/local.0`,
  `carries/{carry.0,full.0}` and `index` (`tests/artifact-sha256-100m-fused.txt`);
  chi is the sealed compressed chunk file and `XSCHIWC1` bytes are identical
  (`chi_bytes=13,691,786`). Writer reconciliation:
  `ONE_EXPANSION_WRITER range_id=0 ... events=38647521 ordinary=29716217
  deferred=125 finish=5 total=29716347 state_ok=1 carry_ok=1`.
- Grid counters: `checked=1 primary_wires=1 fallback=0 exact_jobs=0
  exact_desc=0 exact_mass=0 rows=100000504 local_runs=38647521
  closed_runs=38647521 ownership=1 m11_samples_seed=603868
  position_reads=0 cache_verify_mismatches=0
  run_seam_calls=85107405 run_position_reads=39224803
  run_lce_calls=5839526 run_prev_lcp_calls=4438881
  homog_tie_endpoint_successor_probes=7293509
  homog_tie_second_tail_probes=128333 sweep_witness_raises=39224801
  grid_cpu_s=51.488354 cert_ops=3004306 cert_bytes=6341066 cert_cpu_s=1.675819`.
- `ONE_EXPANSION_VERIFY_WIRES=1` oracle (100 MB fused, `tests/verify-wires-100m.log`):
`VERIFY_WIRES_EXACT=1` rc=0: fused + reference gives `order_calls=292`, `expand_rows=200001006`, every `LocalWireSummary` field matched (`tests/verify-wires-100m.log`, `tests/stages-100m-fused-verify.stderr`), wall 320.99 s (includes reference scan).
- Wall ratio fused vs default: **1.363x** (287.875 -> 211.249 s); CPU ratio
  **1.323x** (314.78 -> 237.91 s); Wires+Run 283.683 -> 207.076 s. Note: the
  K=1 **default** arm took the non-grid `wires_with_engine` single-lane path
  (2 orders + 2 row expansions). Against the W20 100 MB g4 **grid** two-pass
  path (Wires order 47.3 + grid 54.8 + Run order 51.0 + expand 102.5 = 255.6
  work-sum s) the fused pass's order+grid+expand work-sum is 49.3+51.5+99.6 =
  200.4 s, i.e. the production-relevant saving is the duplicate descriptor
  order (~1.28x on this 100 MB geometry), while row expansions remain 1x as in
  W20/W37.

### 1 GB forced oversize K=1 (same fused gate, canonical pin)

Inputs: raw `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw`
(1,000,000,665 B), map `.../in/map`, columns
`/mnt/nvme2n1/erikg/ladder/d1g-scratch/.xsa-pfp-88afe00515761d2a/columns`;
geometry `groups 1 workers 64 lanes 16 target 10000006 grant/cap 1073741824`;
forced oversize (`load=938,179,281 > slot_cap=18,220,898`), 142 jobs, exact
canonical pin **`5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`**,
**846,903,896 B**.

- `fused_oversize_range_gate.py --fused` output
  (`tests/fused-oversize-range-gate-1g.log`): `order_calls=142
  order_desc=938179281 expand_rows=1000000665 closed_runs=368036627
  m11_samples_seed=5750573 grid_primary=1/1 ownership=1
  contexts_text_at_zero=1/1 spool_count=0`.
- Result: `rc=0`, index 846,903,896 B, SHA-256 exact
  `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`;
  journal v4/chi-only/tail-v2, 1/1 context `text_at_calls=0`, zero spool,
  writer `state_ok=1 carry_ok=1`.
- GNU time: **47:27.96 (2,847.96 s)** wall, user 3,043.18 + sys 131.74 =
  3,174.92 CPU-s (single lane), max RSS **4,549,028 KiB** (~4.34 GiB);
  helper session 2,828.16 s, Wires 2,821.998 s (oversize scan 2,799.289 s,
  cert build 22.555 s), Run adopted (0 s).
- Work counters: `order_calls=142` (one per job; W20 1 GB g16 grid two-pass
  had 142 Wires + 142 Run = 284), `order_desc=938,179,281` once (vs
  1,876,358,562 twice), `expand_rows=1,000,000,665` once (Wires 0 + Run once),
  `order_s=764.647`, `expand_s=1,214.810`, `grid_cpu_s=754.976` (W20 g16
  grid two-pass 821.064), `rows=1000000666`, `local_runs=368036627`,
  `closed_runs=368036627`, `m11_samples_seed=5750573`, `position_reads=0`,
  `cache_verify_mismatches=0`. W20's 1 GB g16 grid two-pass had identical
  descriptor total `938,179,281` and expansion total `1,000,000,665`; the
  WORK reduction here is exactly the removed second order (2x -> 1x).
  Single-lane K=1 wall 2,847.96 s is not a speedup claim against the 16-lane
  two-pass W20 wall 261.62 s: the product is exact and the counter/work oracle
  proves the duplicate order is gone while retaining one grid and one
  expansion.

### 10 GB W17 geometry plan exactness

Fresh 10 GB plan-only run on current gated binary with the W17/W23 geometry
(`raw /mnt/nvme2n1/erikg/pf-10gb.txt`, `map pilemap100`, columns
`/mnt/nvme2n1/erikg/ladder/d10g-scratch/.xsa-pfp-5ad56391be2f15bb/columns`,
`groups 64 workers 32 lanes 32 target 50000000 grant/cap 4294967296`,
`--range-native-plan`):

- `RANGE_FRAG_PLAN n=10000000001 m=318164488 jobs=297 ranges=64
  requested=64 target=50000000`; plan file **5,926 B**, SHA-256
  **`d126dae1b9431c369a5151df461166f6048f380df94ee7ca686402015d5e6d5e`** —
  byte-identical to W17/W23 production-10g (`tests/10g-plan-stages.stderr`,
  `tests/10g-plan.stderr.log`). The 10 GB **full** run was not repeated: the
  fused prototype only applies to a single cold-carry range, and the existing
  64-range two-pass schedule is unchanged by this lane (it is the gray path
  that is preserved; full 10 GB production proof remains W23's receipt).

### Default compile-gate ignore smoke

Default no-compile-gate binary run with all six runtime envs set (including
`ONE_EXPANSION_PROTOTYPE=1 ONE_EXPANSION_FUSED_OVERSIZE=1`) on 100 MB g16
(`groups 16 workers 16 lanes 16 target 1000000 grant/cap 1 GiB`): rc=0, exact
pin `ee8d83b1...` / 91,598,584 B, **zero** `ONE_EXPANSION|RANGE_FRAG_FUSED|
fused=1` lines (`tests/stages-100m-defaultbin.stderr`), wall 19.83 s. Compile
gates are required for every prototype line.

## 4. Counters, wall/CPU/RSS and 100 GB projection

Measured 100 MB frozen counters are in section 3. `metrics/metrics.tsv`
contains the parsed rows.

### W37 100 GB exact counters used for projection

W37 full 100 GB combined gate (main `fb71e3b5`, receipt
`../full-100g-combined/`): wall 15,393.7 s (2.33x 6,606 s one-day budget);
Route 2,624.9 s; Wires 5,637.5 s (order_s=158,182.848, grid_cpu_s=99,666.551,
cert_cpu_s=1,365.993, expand_s=0, order_calls=12,372, order_desc=84,966,237,833);
Run 5,792.1 s (order_s=163,107.931, expand_s=183,298.631, expand_rows=1e11,
order_calls=12,372, order_desc=84,966,237,833); assembly+fold+hash 1,010.2 s;
`row_expansions=1` already; 512/512 ranges oversized/nonretained.

- **W40 duplicate-order saving on the W37 path**: second `order_desc` of
  84,966,237,833 descriptors removed. Using W37's own measured work-sum
  (order+grid+cert+expand = 605,622) and replacing the two orders by one
  (average 160,645): fused work-sum 444,977 -> **1.36x**; at W37's observed
  52.9-core average occupancy, projected Wires+Run ~8,400 s (down from 11,430
  s), total ~12,040 s = **1.82x** one-day budget. Still blocked.
- **Additional observation (not implemented)**: in a fused pass that already
  expands rows once, the `LocalWireSummary` can be built from those same rows
  (`LocalWiresSink`, the default reference scan) instead of a separate
  descriptor `GridAccum` pass, avoiding the 99,666.6 work-sum grid cost:
  order+expand = 343,944 -> 1.76x, projected Wires+Run ~6,490 s, total
  ~10,125 s = 1.53x budget. Reaching the 6,606 s one-day total
  (Wires+Run <= 2,971 s) additionally needs ~2.2x lower order/expand cost or
  more than 64 cores (W37 ran `taskset 0-63`; 256 cores are available).
- **Design for multi-range 100 GB fusion (remaining wiring)**: extend the W1
  capsule/transducer resolution to the fragment's global runbase/m11/m12/m13/
  sample-phase/open-prefix fields (or add a local fragment record resolved in
  assembly), OR run ranges in carry order with intra-range job/tile parallelism
  (existing `order_wave`/tile queue) plus first/last boundary-byte lookahead.
  Neither is implemented here; the `K=1` fused path is the bounded oracle.

## 5. Files

- `README.md`, `sources.sha256`, `identity/` (build logs, binary/bundle/version
  identity), `tests/` (gate logs, stages/coordinator stderr, artifact hashes,
  verify/1g logs, 10g plan log, Lean build/axioms), `metrics/metrics.tsv`.
- Changed source: `xsa/runtime/pfp/range_fragment.cpp`,
  `xsa/tests/fused_oversize_range_gate.py` (new), `lean/PfpGridAlgebra.lean`.
