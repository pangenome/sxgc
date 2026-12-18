# W42 carry-ordered fused multi-range prototype and receipts

Base: `main` `e41c03cc` ("merge: fused exact order-once oversized-range
prototype (W40)"). Isolated worktree only; no push/merge; no Emender/Tier-2 or
Architecture-B edits. The default build/runtime path, canonical pins, journal
v4, chi-only writer, tail-v2 and group log are unchanged. The prototype is
compile-gated by `-DONE_EXPANSION_PROTOTYPE`
(`XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1`) and runtime-gated by
`ONE_EXPANSION_PROTOTYPE=1 ONE_EXPANSION_FUSED_MULTIRANGE=1`. It falls back to
the unchanged two-pass `wires`+`run` schedule whenever the runtime gate is
unset or any range holds an unsupported job (exact/rank-window job, partial-job
interval, or a job larger than one lane arena). **Default activation remains
NO-GO.**

## 1. What was implemented (bounded carry-ordered multi-range fusion)

`xsa/runtime/pfp/range_fragment.cpp` adds `fused_multirange_supported`,
`scan_job_boundary_bytes` and a carry-ordered fused scheduler inside
`wires_and_replay_with_engine`:

- For `K >= 2` whole forced-oversize ranges whose jobs are all ordinary whole
  jobs fitting one lane arena, every range seam needs one fact before its scan:
  whether the left range's outgoing run continues into the right range
  (`last_b == next.first_b`). `scan_job_boundary_bytes` resolves the first and
  last emitted row byte of a whole boundary job from a bounded descriptor-key
  scan: it finds the minimum and maximum slot under the exact `Emit::order`
  comparator (`k1`, `k2`, `cmp_from`), then resolves the first/last emitted row
  of the boundary key class (singleton head endpoint `at_offset`, or tie class
  min/max successor endpoint `before_successor`). It performs **no radix sort
  and no row expansion**; memory is O(1) beyond the transient `Slot`/`Span`
  markers. Boundary probes are independent and run on the lane pool.
- Ranges then run strictly in carry order. For each range `g`:
  1. The previous `composer.step` already produced `carry_in[g]` and
     `full_carries[g]` (or the cold carry for `g == 0`).
  2. The lookahead fixes `end_open = (last_b[g] == first_b[g+1])` (false for
     the last range). The next range's `first_b`/`first.code` are seeded into
     the composer placeholder so its seam check can run before the next scan.
  3. `emit_range_one` runs the W40 fused `scan_fused_oversize_range`: each job
     is ordered **once** into the bounded per-job lane arena; the same ordered
     slots feed `GridAccum` (exact local Wires summary) and `Emit::expand<1>`
     (or `<0>` sideband) into the replay `FragRowSink` (fragment, chi-only
     writer, context tail, writer carry) in deterministic job order. This is
     the range's **single row expansion**.
  4. The scanned grid summary is checked against the lookahead boundary bytes
     (`summary.last_b == last_b[g]`, `summary.first_b == first_b[g]`,
     `summary.first.code == codes.code(first_b[g])`) and then the existing
     `LocalWireComposer::step(g, end_open)` resolves global run base, sample
     phase, open run, occ/cum/lastSample, m11/m12/m13 seeds, repairs and the
     next compact/full carry.
- The fused range writes `fragments/frag.<g>` and
  `full/range.<g>/{chi,tail,chi-carry,writer-carry}` during the `wires` stage;
  `frag_session` marks the range produced and the `run` stage adopts it
  (`RANGE_FRAG_RUN ranges=0 adopted_retained=K`). New lines
  `RANGE_FRAG_FUSED_BOUNDARY` and `RANGE_FRAG_FUSED_MULTIRANGE` report the
  lookahead and fused work counters; existing `RANGE_FRAG_SCAN/RANGE` carry
  `fused=1` and `ONE_EXPANSION_GRID` reports the exact grid counters.
- Fallback: any unsupported job skips `fused_multi` entirely and runs the
  unchanged two-pass schedule. With the runtime gate unset the previous code
  path (including the W40 `K=1` `ONE_EXPANSION_FUSED_OVERSIZE` path) is
  byte-for-byte unchanged.

### 1.1 Carry dependency inventory and why a fully carry-independent local fragment is not bounded

A range fragment/chi/tail/writer-carry depends on incoming carry in these
fields:

| field | depends on | resolution |
|---|---|---|
| `run_base` / m1 block index | sum of previous closed ranges (`local_runs - outgoing seam`) | sequential prefix sum of local closed counts |
| `m11` sample set | `(run_base + local_run) mod 2^sa_stride == 0`; value is run tail `t` | needs run base phase; tail `t` is not in m1 |
| `m12` sample rows | global run index mod `PF_RUNSTART_STRIDE`; `sample_row` seeded from `idx_row` | needs run base phase and open-run start row |
| `m13` directory | global run index, per-symbol `occ`/`cum`/`lastSample`, `RUN_DIR_OCC`/`RUN_DIR_GAP` carry | needs `GroupCarry` sample state |
| m1 bits / open-prefix | first/last local run merge across seams; `start_open`/`end_open` | needs seam byte and incoming open-run fields |
| chi fragment / writer-carry | `GroupCarry` sweep/sample carry and `--end-boundary` | needs resolved incoming carry at writer spawn |
| `FragHeader` sample/open fields | `idx_row`, `open_*`, `run_base`, `runs_closed` | resolved from carry |

`lean/PfpGridAlgebra.lean` already proves the local algebra used here:
`localSamples_mod` (the sampler depends on the incoming base only through
`b % S`), `sum_closed` / `ownership_partition` (closed counts partition the
global run grid), and `closed_next` (a range's closed count is fixed by its
local run count and the next range's first symbol alone).

**Exact local-fragment schema (design, not activated).** A carry-independent
per-range fragment record would carry: local run sequence `(code, len)` and
local head/tail/top/interior refs; first/last local run open-prefix records;
per-range m1 bitstream segments keyed by *local* first run/run count; local
`first_b/first_code/last_b/last_code`, `local_runs`, first/last `RunFields`,
`rows`, symbol `count/bytes`; local m12 candidate `(local_run, row_offset)`,
local m13 candidate `(local_run, code, local_cum, local_occ)`, and local
repair-list candidates; plus the W1 capsule summary/state for chi. Assembly
would resolve `run_base = sum_{i<g}(local_runs_i - seam_i)`, seam bits from
adjacent boundary bytes, open-run merges from open-prefix records, m1 block
indexes from resolved bases, and m12/m13/m11 samples from resolved phases and
carry. This design is **not bounded** as written for m11: because the run base
phase is unknown until carry composition, a per-range record must retain the
tail position `t` of every local run that could be a sample for some phase —
i.e. all local runs. On the 100 MB corpus that is 38,647,521 runs x 8 B ≈
309 MB of extra local tail state versus an 87.7 MB fragment; projected to the
100 GB corpus (~3.1e10 closed runs) it is ~251 GB, violating the bounded-state
and no-runs-spool rules. m12/m13/m1 block alignment have the same phase
dependence; chi carry is handled by the existing W1 capsule/transducer
resolution. The bounded alternative therefore is the carry-ordered scheduler
implemented here (or a capsule/transducer that resolves the phase before the
fragment record is written).

### 1.2 Named refusals and fallbacks (new)

- `fused multi-range boundary lookahead requires an ordinary job` (exact job).
- `fused multi-range boundary lookahead descriptor coverage` (`visited != d`).
- `fused multi-range boundary singleton has no occurrence`,
  `... tie class has a short key`, `... tie class has no occurrence`,
  `... tie row position underrun`.
- `fused multi-range boundary last/first byte/code mismatch at range N`
  (lookahead vs scanned grid summary; fail-closed carry).
- Existing `LocalWireComposer` seam checks (`boundary byte continuation
  mismatch`, `fresh boundary bytes are equal`, `open carry mismatch`) and
  existing fragment/carry/capsule version+checksum+identity refusals are
  unchanged (`xsa/tests/range_fragment.py`).

## 2. Identity and builds

| build | binary SHA-256 | bundle | source_sha256 | compile gates |
|---|---|---|---|---|
| gated 4-flag (`/tmp/w42-target-gated/release/xsa`) | `0f2b7aa67268645bc5485bcd01ba0805f9c4bfcc3f6c641442a303474732bf52` | `71173865f1e5dd4e2b6542edfa47bd19c2fca08830b21508ded018c272e581d5` | `96f70a83fea97875ec2052ba24ba8adbddca5aefe13bda50535084ff8dc1ac5b` | `ONE_EXPANSION_PROTOTYPE`, `PARALLEL_ROUTE_REFINE`, `COMPRESSED_CHI_CHUNKS`, `PAGED_ROUTE_DIRECTORY` |
| default (no compile gate, `/tmp/w42-target-default/release/xsa`) | `eee9a74776d8d2fddccdad1b7338709cdeccdc427734a67b5e960804ee2213cc` | `d9106fa19abe761025d30d8bff0a638681234631393ffc55223444eddcd7eff5` | `96f70a83fea97875ec2052ba24ba8adbddca5aefe13bda50535084ff8dc1ac5b` | none |

Both builds are from the changed worktree (`e41c03cc`, dirty); source hashes
in `sources.sha256`; build logs in `identity/`. Run-time env on all gated runs
below:
`ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1
PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_ROUTE_POOL=64
PFP_PAGED_ROUTE_DIRECTORY=1`, plus `ONE_EXPANSION_FUSED_MULTIRANGE=1` on the
fused run only. `taskset` was not required; 16 workers on this host.

Default compile-gate ignore smoke: the default (no compile gate) binary run
with all prototype runtime envs set (`ONE_EXPANSION_PROTOTYPE=1
ONE_EXPANSION_FUSED_MULTIRANGE=1 ONE_EXPANSION_FUSED_OVERSIZE=1`) on 100 MB
g16 (`groups 16 workers 16 lanes 16 target 1000000 grant/cap 1 GiB`) returned
rc=0, exact pin `ee8d83b1...` / 91,598,584 B, **zero**
`ONE_EXPANSION|RANGE_FRAG_FUSED|fused=1` lines, wall 19.61 s
(`tests/stages-100m-defaultbin.stderr`). Compile gates are required for every
prototype line.

## 3. Exact K=2 100 MB forced-oversize probe

Inputs: raw `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw`
(100,000,503 B), map `.../inputs/map`, columns `/tmp/range-summary-100m/columns`.
Geometry: `groups 2 workers 16 lanes 16 target 1000000 grant/cap 1073741824`.
Plan: `RANGE_FRAG_PLAN n=100000504 m=3170531 jobs=146 ranges=2
requested=2 target=1000000`; plan SHA-256
`e671401316e8ab79e8e87c9757d6a39aae99b4d8e52281c9c5aceebf218d450d`
(byte-identical across both arms). Ranges: g=0 jobs `[0,83)` rows
`50,891,508` load `48,488,380`; g=1 jobs `[83,146)` rows `49,108,996` load
`46,946,136`; `slot_cap=19,392,476` so both ranges are forced oversize. The
seam is a whole-job fresh boundary (`fresh=1 open=0`; boundary probe first/last
bytes differ). The lookahead was `probes=2 descriptors=1,838,835 key_cmps=12
text_cmps=12 occurrence_ops=4 tie_classes=0 lookahead_s=0.184818`, i.e. 1.93%
of the range descriptor total.

| arm | wall (s) | user+sys CPU (s) | max RSS (KiB) | Wires order_calls/order_desc/expand_rows | Run order_calls/order_desc/expand_rows |
|---|---:|---:|---:|---|---|
| default two-pass (prototype env unset) | 140.231 | 297.23 | 442,324 | 146 / 95,434,516 / 100,000,503 | 146 / 95,434,516 / 100,000,503 |
| two-pass with `ONE_EXPANSION_PROTOTYPE=1` (W37 production shape) | 137.716 | 289.64 | 452,480 | 146 / 95,434,516 / 0 | 146 / 95,434,516 / 100,000,503 |
| **fused `ONE_EXPANSION_FUSED_MULTIRANGE=1`** | **209.136** | **237.22** | **412,372** | **146 / 95,434,516 / 100,000,503** | **0 / 0 / 0 (adopted)** |

- Exact canonical pin/size: **`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`**,
  **91,598,584 B** in all three arms; coordinator `--expected-sha/--expected-size`
  passed for both fused and default runs.
- Artifact parity fused vs default: **byte-identical** `fragments/frag.{0,1}`,
  `full/range.{0,1}/{tail,chi,chi-carry,writer-carry}`, `wires/local.{0,1}`,
  `carries/{carry,full}.{0,1}` and `index`; chi is the sealed compressed chunk
  file and bytes are identical (`chi.0=chi.1=byte_identical`); hashes in
  `tests/artifact-sha256-100m-fused-vs-default.txt`.
- Writers: `ONE_EXPANSION_WRITER range_id=0 ... events=24115892
  ordinary=18876660 deferred=101 finish=0 total=18876761 state_ok=1 carry_ok=1
  chi_bytes=10221646`; `range_id=1 ... events=14531629 ordinary=10839450
  deferred=131 finish=5 total=10839586 state_ok=1 carry_ok=1 chi_bytes=6988923`.
- Grid: `ONE_EXPANSION_GRID enabled=1 ranges=2 checked=2 fallback=0
  primary_wires=2 exact_jobs=0 exact_desc=0 exact_mass=0 rows=100000504
  local_runs=38647521 closed_runs=38647521 ownership=1 m11_samples_seed=603868
  position_reads=0 cache_verify_mismatches=0 grid_cpu_s=50.672892
  cert_ops=3004306 cert_bytes=6341066 cert_cpu_s=1.333755`.
- Gate output (`tests/fused-multirange-gate-100m-fused-default.log`):
  ```
  FUSED_MULTIRANGE_GATE_PASS pin=ee8d83b1d41a9cca size=91598584 groups=2 probes=2
    jobs=146 order_calls=146 order_desc=95434516 expand_rows=100000503
    closed_runs=38647521 m11_samples_seed=603868 grid_primary=2/2 ownership=1
    contexts_text_at_zero=2/2 spool_count=0 chi.0=byte_identical chi.1=byte_identical
    duplicate_order_once=146->2x_removed descriptor_orders=146+146->fused=146
    rows_expanded_default=200001006->fused=100000503
  ```
- Work counters: fused does **one descriptor order** (146 calls, 95,434,516
  descriptors) and **one row expansion** (100,000,503 rows) for the whole
  product; the env-unset two-pass does two orders and two expansions, and the
  W37-shape gated two-pass does two orders and one expansion. Because W42
  serializes the two ranges on one lane, its **wall** (209 s) is slower than
  the 2-lane two-pass (138-140 s) even though its CPU work is lower (237 vs
  290-297 s); wall speedup is not claimed for the K=2 geometry. The counter and
  CPU work reduction is the duplicate descriptor order (Wires `order_s=48.323`,
  grid `50.673`, expand `99.128`; two-pass gated: Wires order `47.006` + grid
  `50.265` + Run order `49.694` + expand `102.532`).

## 4. 100 GB fusion projection

W37 full 100 GB combined gate (`../full-100g-combined/`, main before W40):
wall 15,393.7 s (2.33x 6,606 s one-day budget); Route 2,624.9 s; Wires 5,637.5
s (`order_s=158,182.848`, `grid_cpu_s=99,666.551`, `cert_cpu_s=1,365.993`,
`order_calls=12,372`, `order_desc=84,966,237,833`, `expand_rows=0`); Run
5,792.1 s (`order_s=163,107.931`, `order_calls=12,372`,
`order_desc=84,966,237,833`, `expand_rows=1e11`, `expand_s=183,298.631`);
assembly+fold+hash 1,010.2 s; 512/512 ranges oversized/nonretained,
`fresh=430 open=81`, `exact_jobs=0` so all 512 ranges satisfy the W42 prefilter
(same per-job arena check as `scan_local_lane_oversize`/W37).

- **W42 fused work saving on the W37 path**: the Run descriptor order
  (average 160,645 work-s) is removed; the fused pass keeps one order, one
  `GridAccum`, one cert and one expansion. W37 work-sum (order+grid+cert+expand)
  = 605,622; fused = 158,183 (one order) + 99,667 + 1,366 + 183,299 =
  **442,514**, i.e. **1.369x** less work. The boundary lookahead adds
  `2*(512-1)=1,022` boundary job probes; at the measured 100 MB rate
  (1,838,835 descriptors in 0.185 s on 2 threads, ~2.0e-7 thread-s/descriptor)
  and average boundary job size `84,966,237,833 / 12,372`, that is ~7.0e9
  descriptors, ~1,410 CPU-s (~0.9% of one order; 22 s wall on 64 lanes). Fused
  work-sum with lookahead ≈ **443,923** (still 1.364x).
- At W37's observed 52.9-core average occupancy, projected Wires+Run ≈
  **8,392 s** (down from 11,430 s), total ≈ **12,356 s = 1.87x** the 6,606 s
  one-day budget. Still **NO-GO**, matching W40's 1.36x/1.82x projection.
- **Additional observation (not implemented)**: because the fused pass already
  expands rows once, deriving `LocalWireSummary` from those rows
  (`LocalWiresSink`) instead of the separate `GridAccum` + cert would remove
  the 99,667 grid + 1,366 cert work-s: work-sum ≈ 342,890 (1.77x), projected
  Wires+Run ≈ 6,482 s, total ≈ 10,446 s = 1.58x budget.
- **Wall caveat (explicit)**: the W42 prototype runs ranges **sequentially in
  carry order on one lane** (`lane[0]`), with jobs sequential within a range.
  At 100 GB that is ~443,900 CPU-s single-lane (≈123 h), so the 8,392 s wall
  projection assumes reusing the existing intra-range job/tile pipeline
  (`Emit::order_wave`, `DirectTile`/`TilePipe`, or job-parallel expansion)
  inside each carry-ordered range. That is the remaining wall wiring, not
  claimed here.

## 5. Remaining wiring (explicit, not hidden)

1. **Intra-range job/tile parallelism** for the carry-ordered fused path: the
   existing `finite_emit64.hpp` `order_wave`/`DirectTile`/`TilePipe` and the
   `scan_range_rows_lane` job chain can be adapted so each range's job/tile
   expansion uses `team` lanes while the range-to-range carry chain stays
   ordered. Until then W42 is a bounded work/counter/exactness oracle, not a
   wall speedup.
2. **Open-boundary K=2 fixture**: the scheduler and lookahead implement both
   fresh and open seams (and `composer.step` / fragment / chi carry checks
   cover them); the executed 100 MB K=2 boundary was fresh. The shared open
   carry path is exercised by W37's 81 open seams, but a dedicated open-boundary
   K=2 (or 1 GB) receipt should be added when a continuation boundary is
   planned deterministically.
3. **Carry-independent local fragment** (section 1.1): if independent parallel
   ranges are required rather than carry order, extending the W1 capsule /
   transducer must either resolve `run_base mod 2^sa_stride` before writing
   m11 samples or store run-proportional local tail records (explicitly
   forbidden by the no-runs-spool/bounded-state rule); the schema above is
   committed as design, not activated.
4. **Optional LocalWiresSink fusion** to drop the separate `GridAccum` work as
   noted in section 4.
5. **Named refusal self-test**: the new lookahead/carry checks are fail-closed
   and named; a negative fixture should inject a boundary-byte mismatch and a
   truncated plan/range record in a future receipt (the generic
   version/corruption/carry refusal suite in `xsa/tests/range_fragment.py` is
   unchanged).

## 6. Files

- `xsa/runtime/pfp/range_fragment.cpp` — prototype-gated `scan_job_boundary_bytes`,
  `fused_multirange_supported`, carry-ordered fused scheduler.
- `xsa/tests/fused_multirange_gate.py` (new) — fused/default gate contract check.
- `lean/PfpGridAlgebra.lean` — `fused_multirange_order_once_work` (no new
  axioms; depends only on `propext`).
- Receipt: `README.md`, `gate-summary.json`, `sources.sha256`, `identity/`
  (gated/default build logs, version/bundle/binary identity), `tests/` (gate
  logs, stage/coordinator stderr, GNU time, artifact hashes, Lean logs),
  `metrics/metrics.tsv`.
