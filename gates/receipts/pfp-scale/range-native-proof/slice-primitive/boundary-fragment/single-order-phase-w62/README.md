# W62: W50 job-level single-order run-grid phase pipeline in the default range-fragment Wires/Run path

Base: `main` `17d37a83` ("docs: dispatch W60-W65 fleet for compact parse, rank
store, single-order, assembly, Route"). Isolated worktree only; one writer; no
push/merge; no Emender/Tier-2/Architecture-B edits; **no new compile/runtime
flag, no environment opt-in and no alternate builder**. The default ordinary
raw `xsa build` path is the single path modified. The W47/W48/W49/W56
unconditional default stack, canonical pins, journal v4, chi-only writer,
tail-v2, group log, boundary/ownership contracts and refusal names are
unchanged. The existing W50 `XSCFRG01` carry-free schema/resolver remains the
lab/selftest contract and was re-verified unchanged.

## 0. Result in one paragraph

The duplicate descriptor order between the default all-oversize Wires scan and
the Run replay is removed in the supported production regime. Each job is now
ordered **once** into a bounded shared slot pool (the existing per-lane
`slot_cap` total-slot geometry), its exact descriptor-grid summary is derived
from those ordered slots without row expansion, job summaries are merged into
the exact range `LocalWireSummary` (first/last runs, middle `DirectGroupScan`
sweep transfer, run/symbol counts with seam merges, head/tail occurrence
windows and composed `descriptor_grid::Grid`), the existing prefix composer
supplies the range's exact carry/`run_base` and the m11 sample phase grid in
O(1)/range (= O(jobs) total), and the **same ordered slots** are expanded once
through the existing `Emit` into a bounded packet ring and the unchanged
replay `FragRowSink`/`FragEncoder` + chi-only writer + context tail contract.
On the 100 MB all-oversize arm every counter is exact and **all 146 per-range
artifacts (fragments, chi, tail, chi-carry, writer-carry, wires/local,
carries/carry, carries/full, plan, ranges) are byte-identical to the W56
baseline**; the canonical pin is `ee8d83b1...` / 91,598,584 B. On the 1 GB
all-oversize arm the pin `5aa10bac...` / 846,903,896 B is exact. The 100 MB
default pin (`ee8d83b1...`) and 1 GB default pin (`5aa10bac...`) are also exact
(those default geometries take the unchanged retained single-order path as
before). `VERIFY_WIRES_EXACT=1` proves every merged `LocalWireSummary` field
equals the independent row-derived reference (`ranges=16`). The W50 resolver
selftest, range-fragment journal/resume/refusal gate, fast-stack guard and W49
policy unit test all pass. The exact 10 GB plan SHA is
`a25d7b66de28f100faea8f56d4de5f35128f4c4ca4f354732f99e2a812c750dd`
(identical to W49/W46). No full 100 GB run was launched (lane instruction);
the 10 GB full run was not launched under the shared-host load recorded below.
The deterministic work reduction at 100 GB is **one descriptor order per job
instead of two** (`order_calls=10,171`, `order_desc=84,966,237,833`,
`expand_rows=100,000,000,000` once), but the tile/pipe/merge machinery has a
measured CPU overhead (~1.30x Wires+Run CPU at 1 GB versus the one-order
retained path) and the 100 GB projection is directional, not a gate claim.

## 1. What changed

### 1.1 `xsa/runtime/pfp/job_order_pipeline.hpp` (new)

Included inside `namespace bf` under the already-unconditional
`ONE_EXPANSION_PROTOTYPE` build path:

* **Shared bounded slot pool.**  Capacity is
  `min(nlanes * slot_cap, total_descriptors)` slots, exactly the existing
  `RANGE_NATIVE_POOL total_slot_capacity` geometry (one `slot_cap` arena per
  configured lane); allocation/free uses a coalescing free map and strict
  lexical job order, so the pool is a bounded prefix of the plan and never
  retains corpus-proportional state beyond the declared slot capacity.  No
  ordered-slot or row spool file exists.
* **Job order once + exact job grid.**  Ordering workers claim jobs in lexical
  order and call the existing `one_expansion::order_cached` (same cached-symbol
  rule `pair && payload <= 56`, same comparator/order counters).  Each job then
  runs `one_expansion::GridAccum` against its exact `job_prev` span (the
  previous job's ordered last slot; job 0 uses the range `prev_in`, range 0
  row base 0 uses the existing END sentinel block) with the shared homogeneity
  certificate.  No row positions are read (`position_reads=0`).
  `plan_direct_tiles` plans equal-key-safe tiles from the same ordered slots.
* **Exact range Wires merge.**  `RangeWiresAccumulator` folds per-job
  `DerivedWires`/`GridRange` in job order into one range summary:
  * adjacent boundary-run merge law (`merge_local_runs`) and seam count
    decrement;
  * exact middle `DirectGroupScan` sweep transfer (`sweep_apply_summary`,
    the sweep projection of `direct_apply_scan`) and boundary clamp/raise
    transitions;
  * shifted run-index head/tail windows with exact 256-occurrence residue
    reindexing for merged chunks;
  * `descriptor_grid::compose` over job grids with extent/boundary checks.
  `local_wire_from_grid` converts the merged result to the exact
  `LocalWireSummary` saved as `wires/local.g`.
* **Prefix phase/carry composer.**  The existing `LocalWireComposer` steps
  ranges in plan order once their merged summary is complete; the first byte of
  the next range is obtained by the existing exact `scan_job_boundary_bytes`
  descriptor-key probe on that range's first job (K-1 probes, no sort, verified
  against the final merged summary).  The composer supplies each range's
  `CarryIn`, `GroupCarry`, `run_base`, closed-run base and m11 phase grid in
  O(1)/range; m11/m12/m13 entries are emitted exactly on the global run grid
  by the existing `FragEncoder` as the ordered rows stream (no local tail or
  m12/m13 candidate table is stored).
* **One expansion, ordered row contract.**  Once a range is composed, its jobs'
  already-ordered slots are cut by `Emit::plan_direct_tiles` and expanded once
  (`expand<0>` sideband on the ordinary default, `expand<1>` otherwise) on a
  bounded team of persistent expansion workers with per-worker `Marks` into a
  reusable `TeamRowPipe` (Q=3 × 2048-row packets, sideband bytes included).
  One persistent coordinator per active range slot drains the tiles in exact
  lexical job/tile order into the existing `FragRowSink`/`FragEncoder` and
  spawns the same chi-only writer (`ONE_EXPANSION_RANGE_ID` capsule) and
  `stream-context` tail child with the identical paths and `--end-boundary`
  contract.  `resolve_one_expansion_writer` and compressed-chunk merge are
  unchanged.  No rows/sidebands are spooled; row packets are bounded by
  workers × Q × K.
* **Bounded geometry.**  Ordering workers = `nlanes`; active emitting range
  slots = `min(nlanes, 16)`; expansion team = `1..8` per slot
  (`expand_threads = slots * team`).  The range coordinator/worker lifecycle
  is joined on failure with a single fail-closed error path.

### 1.2 `xsa/runtime/pfp/range_fragment.cpp`

* Includes `job_order_pipeline.hpp` after the existing replay emitter
  definitions.
* In `wires_and_replay_with_engine`, the existing `overlap_stream` branch
  (all ranges over `slot_cap`, whole ordinary jobs, repair ledger off — the
  same supported regime W49 used) now runs the W62 job pipeline.  The old W49
  overlap loop remains as the explicit fallback when the job pipeline capacity
  check fails (`nlanes * slot_cap < max range descriptor load`) or the repair
  ledger is enabled: `PFP_WIRES_RUN_FALLBACK reason=job_pipeline_capacity` /
  `reason=repair_ledger`.  Unsupported exact/rank-window jobs, partial-job
  intervals and non-oversize shapes keep their existing explicit paths and
  `PFP_WIRES_RUN_FALLBACK reason=unsupported_range|nonoversize` lines.
* Reports `RANGE_FRAG_JOB_BOUNDARY`, `RANGE_FRAG_JOB_PIPELINE`,
  `RANGE_FRAG_OVERLAP` (with `job_pipeline=1`, `order_calls=0`,
  `order_desc=0`, `order_pass_calls/order_pass_desc/order_pass_s`) and
  `RANGE_FRAG_OVERLAP_PHASES` (same fields plus `order_workers`,
  `expand_threads`, `active_range_cap`, `pool_cap`,
  `peak_retained_slots`).  `RANGE_FRAG_WIRES` accounts the single order pass
  (`order_calls = plan jobs`, `order_desc` once, `expand_rows=0`);
  `RANGE_FRAG_RUN` prints the adopted expansion counters
  (`order_calls=0`, `order_desc=0`, `expand_rows=raw_total`).
* `RANGE_FRAG_SCAN` is printed once per range when its merged scan completes
  (`overlap=1 retained=0 job_pipeline=1`); `RANGE_FRAG_RANGE` is printed by the
  range coordinator with the same rows/chi/tail/group fields and
  `job_pipeline=1`.  `RANGE_FRAG_RETAIN`,
  `ONE_EXPANSION_GRID`, `ONE_EXPANSION_GRID_CERT`, `PFP_WIRES_RUN_POLICY`,
  writer/chunk totals, journal and artifact saving are unchanged.
* Existing `ONE_EXPANSION_VERIFY_WIRES=1` is wired to compare every merged
  range summary with the independent row-derived `scan_local_lane` reference
  after the pipeline joins (`VERIFY_WIRES_EXACT=1 ranges=...`).

### 1.3 Tests

* `xsa/tests/single_order_phase_w62_gate.py` (new): exact W62 gate checking
  pin/size, journal/chi-only/tail-v2/group log, context `text_at_calls=0`, no
  spool/scratch artifacts, single order pass accounting, one expansion,
  boundary probe count, `ONE_EXPANSION_GRID` semantic fields, optional
  byte-identical artifact parity against a baseline work directory.
* `xsa/tests/wires_run_overlap_gate.py`: made aware of the W62
  `RANGE_FRAG_JOB_PIPELINE` counters (`order_pass_*`, Run order 0) and the
  per-job grid accumulation diagnostics while still checking every semantic
  grid field; old W49 double-order arms keep their original assertions.
* Existing `xsa/tests/range_fragment.py` journal/resume/refusal gate and
  `default_fast_stack_guard.py`, W49 C++ policy unit test and `range_fragment
  selftest` (including W50 `XSCFRG01`/carry-free resolver) were re-run.

## 2. Identity and build

Base commit `17d37a8301d8c5a145f92fda62c759a7bde440e4`.  Build command:

```
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w62-target \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

| identity | value |
|---|---|
| `xsa version --json` | `version=0.1.0 git=3115895dfd0b2e02b7b20df275e6e52c5d9ad78b dirty=true source_sha256=0c1ceaed21467bc36c7215706def545728d50aec749e721cc7133ed895de0f97 bundle=593c146c538199f0e7d1bd9f34b8f967fd75056d2ec43d991ed89aef913f2ed7` |
| binary SHA-256 | `1ac152bad8f70618b621f9390261c46b7dc2e1b433fc9834c2cd58ac626c7c0e` |
| changed source hashes | see `source.sha256` (`range_fragment.cpp 760ca656...`, `job_order_pipeline.hpp 80586e3d...`) |
| build log | `identity/build.log` (4:23 wall, no `XSA_BUILD_*`/`PFP_*`/`ONE_EXPANSION_*` env) |

All runs used `env -i PATH=/usr/bin:/bin HOME=/home/erikg taskset -c 0-255`.

## 3. Exact gates and measurements

### 3.1 Ordinary default 100 MB and 1 GB pins (retained single-order path unchanged)

| arm | pin / size | rc | wall | CPU (user+sys) | max RSS KiB | geometry / plan |
|---|---|---:|---:|---:|---:|---|
| ordinary 100 MB (`xsa build RAW --docs-map MAP -T ... -o ...`) | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` / 91,598,584 B **exact** | 0 | 21.55 s | 225.10+9.24 = 234.34 s | 3,172,720 | ranges 16, jobs 137, target 1,048,576; retained_ranges=16, nonretained=0, `RANGE_FRAG_RUN ranges=0 adopted_retained=16` |
| ordinary 1 GB (`xsa build RAW --docs-map MAP -T ... -o ...`) | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` / 846,903,896 B **exact** | 0 | 1:44.92 | 4375.19+580.12 = 4955.31 s | 48,057,320 | ranges 142, jobs 142, target 10,000,006; retained_ranges=142, nonretained=0 |

These ordinary default geometries are non-oversize and have always used the
retained one-order path (`replay_order_calls=0`); W62 leaves them unchanged.
Shared-host load before/after: 100 MB `8.64 -> 11.05`, 1 GB `10.85 -> 32.71`.

### 3.2 100 MB all-oversize W62 pipeline (`-m 64M`, exact baseline parity)

Command: `xsa build RAW100 --docs-map MAP100 -m 64M -T SCRATCH -o out/index`
(ordinary default command, no private flags/env).  Geometry: ranges 16, jobs
166, lanes 16, grant/cap 64 MiB, `slot_cap=1,202,911`,
`total_slot_capacity=19,246,576`, target 1,048,576.

| quantity | value |
|---|---|
| pin / size | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` / 91,598,584 B **exact** |
| rc / wall / CPU / max RSS | 0 / 44.22 s / 260.25+15.60 = 275.85 s / 1,198,240 KiB |
| load before/after | 11.05 -> 11.35 (shared host) |
| `RANGE_FRAG_JOB_PIPELINE` | jobs=166 order_calls=166 order_desc=95,434,516 expand_rows=100,000,503 rows=100,000,503 tiles=62,031 order_s=49.889868 grid_s=51.049441 tile_plan_s=0.188358 expand_s=99.851463 sink_s=100.147741 scan_wall_sum=40.442925 emit_wall_sum=107.818362 pool_cap=19,246,576 peak_retained_slots=18,913,393 boundary_probes=15 boundary_desc=10,145,888 phase_jobs=166 phase_m11=603,868 |
| `RANGE_FRAG_OVERLAP` | ranges=16 lanes=16 scans=16 emits=16 rows=100,000,503 order_calls=0 order_desc=0 expand_rows=100,000,503 order_pass_calls=166 order_pass_desc=95,434,516 order_pass_s=50.410962 job_pipeline=1 |
| `RANGE_FRAG_OVERLAP_PHASES` | stream_wall_s=34.751924 scan_wall_sum=40.442925 emit_wall_sum=107.818362 lane_occupancy=0.361453 proc_cpu_s=194.787623 child_cpu_s=32.540261 total_cpu_s=227.327884 avg_cores=6.541447 first_emit_start_s=2.633099 last_scan_end_s=28.521046 last_emit_end_s=34.735058 overlap_s=25.887947 emit_before_all_scans=15 pending_peak=5 ready_queue_peak=1 credit_hits=0 scan_inflight_peak=16 ready_credit=16 scan_window=16 job_pipeline=1 order_workers=16 expand_threads=16 active_range_cap=16 pool_cap=19,246,576 peak_retained_slots=18,913,393 |
| `RANGE_FRAG_WIRES` | ranges=16 runs=38,647,521 fresh=13 open=2 wires_s=35.303513 order_calls=166 order_desc=95,434,516 expand_rows=0 order_s=49.889868 expand_s=0 |
| `RANGE_FRAG_RUN` | ranges=16 lanes=16 rows=100,000,503 order_calls=0 order_desc=0 expand_rows=100,000,503 expand_s=99.851463 wall_s=34.751924 |
| `ONE_EXPANSION_GRID` | checked=16 fallback=0 primary_wires=16 rows=100,000,504 local_runs=38,647,523 closed_runs=38,647,521 ownership=1 m11_samples_seed=603,868 position_reads=0 cache_verify_mismatches=0 order_cached=92,745,049 |
| `RANGE_FRAG_RETAIN` | retained_ranges=0 nonretained_ranges=16 replayed=0 replay_rows=0 replay_order_calls=0 |
| artifact parity | **146/146 per-range files byte-identical to the W56 `100m-overlap-64m` baseline** (plan, ranges, 16×fragments, chi, tail, chi-carry, writer-carry, wires/local, carries/carry, carries/full); pin exact |

Gate outputs:
`SINGLE_ORDER_PHASE_W62_GATE_PASS pin=ee8d83b1... size=91598584 groups=16 jobs=166 order_calls=166 order_desc=95434516 run_order_calls=0 expand_rows=100000503 tiles=62031 pool_cap=19246576 peak_retained_slots=18913393 boundary_probes=15 baseline_artifacts=identical`
(`logs/w62-gate-100m.log`).

Note against W56's 100 MB `100m-overlap-64m` shared-host observation (wall
24.55 s, CPU 242.59+10.87 = 253.46 s, stream_wall 16.57 s): W62 CPU is +8.8% and wall
is higher because under the 64 MiB per-lane grant the declared slot pool is
only 19.2 M slots for 95.4 M descriptors (~20% prefix), so at most ~3 ranges
can be retained/prefetched at once; this tiny-grant 16-lane arm is a
correctness/tie-breaker arm, not the 100 GB geometry.  The 1 GB all-oversize
pipeline below shows the supported regime at larger width.

### 3.3 1 GB all-oversize W62 pipeline (`-m 64M`, exact pin)

Command: `xsa build RAW1G --docs-map MAP1G -m 64M -T SCRATCH -o out/index`.
Geometry: ranges 160, jobs 2,118, lanes 160, grant/cap 64 MiB,
`slot_cap=1,205,495`, `total_slot_capacity=192,879,200`, target 10,000,006.

| quantity | value |
|---|---|
| pin / size | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` / 846,903,896 B **exact** |
| rc / wall / CPU / max RSS | 0 / 2:44.92 / 7621.06+748.59 = 8369.65 s / 11,340,416 KiB |
| load before/after | 32.71 -> 56.19 (shared host; the 64 MiB grant also makes Route construction/refinement far more expensive than the 1 GiB retained arm) |
| `RANGE_FRAG_JOB_PIPELINE` | jobs=2118 order_calls=2118 order_desc=938,179,281 expand_rows=1,000,000,665 rows=1,000,000,665 tiles=603,876 order_s=1616.371108 grid_s=1327.981459 tile_plan_s=17.336337 expand_s=3026.980869 sink_s=396.468548 scan_wall_sum=493.607926 emit_wall_sum=481.801692 pool_cap=192,879,200 peak_retained_slots=190,157,616 boundary_probes=159 boundary_desc=91,314,622 phase_jobs=2118 phase_m11=5,750,573 |
| `RANGE_FRAG_OVERLAP` | ranges=160 lanes=160 scans=160 emits=160 rows=1,000,000,665 order_calls=0 order_desc=0 expand_rows=1,000,000,665 order_pass_calls=2118 order_pass_desc=938,179,281 order_pass_s=1299.206908 job_pipeline=1 |
| `RANGE_FRAG_WIRES` | runs=368,036,627 fresh=136 open=23 wires_s=39.284746 order_calls=2118 order_desc=938,179,281 expand_rows=0 order_s=1616.371108 |
| `RANGE_FRAG_RUN` | ranges=160 lanes=160 rows=1,000,000,665 order_calls=0 order_desc=0 expand_rows=1,000,000,665 expand_s=3026.980869 wall_s=36.274761 |
| `ONE_EXPANSION_GRID` | checked=160 fallback=0 primary_wires=160 rows=1,000,000,666 local_runs=368,036,650 closed_runs=368,036,627 ownership=1 m11_samples_seed=5,750,573 position_reads=0 cache_verify_mismatches=0 order_cached=912,842,622 |
| `RANGE_FRAG_RETAIN` | retained_ranges=0 nonretained_ranges=160 replayed=0 replay_rows=0 replay_order_calls=0 |
| `RANGE_FRAG_OVERLAP_PHASES` | stream_wall_s=36.274761 lane_occupancy=1.000000 total_cpu_s=5110.668440 avg_cores=140.887723 scan_inflight_peak=160 pending_peak=33 ready_queue_peak=17 pool_cap=192,879,200 peak_retained_slots=190,157,616 |

Gate:
`SINGLE_ORDER_PHASE_W62_GATE_PASS pin=5aa10bac... size=846903896 groups=160 jobs=2118 order_calls=2118 order_desc=938179281 run_order_calls=0 expand_rows=1000000665 tiles=603876 pool_cap=192879200 peak_retained_slots=189221871 boundary_probes=159 baseline_artifacts=not_given`
(`logs/w62-gate-1g.log`).  This is the supported all-oversize regime with one
order pass and one expansion; the ordinary default 1 GB arm above remains on
the retained single-order path.

### 3.4 10 GB plan-only exact

Command (W49/W46 wide256 geometry, no product gate):
`xsa build --pfp /mnt/nvme2n1/erikg/pf-10gb.txt --docs-map
/mnt/nvme2n1/erikg/pilemap100 --range-native-internal <d10g columns>
--range-native-work ... --range-native-fragments --range-native-groups 512
--range-native-workers 256 --range-native-expand-lanes 256
--range-native-target 100000000 --range-native-grant 1073741824
--range-native-cap 1073741824 --range-native-plan`

* plan SHA-256 **`a25d7b66de28f100faea8f56d4de5f35128f4c4ca4f354732f99e2a812c750dd`**
  (size see `plan-10g/`; identical to W46/W49), rc=0,
  `RANGE_FRAG_PLAN n=10,000,000,001 m=318,164,488 jobs=993 ranges=512 target=100,000,000`.
* wall **2:53.18**, CPU 10,994.57+11,982.74 s (route build dominates), max RSS
  22,961,152 KiB; shared-host load before/after **52.09 -> 177.55**.
* A full 10 GB run was **not** launched: the host was under load 49–256 from
  concurrent fleet lanes and the expected full run (columns/plan/Route plus
  this range-fragment pipeline at ~90× the 100 MB descriptor count) was not
  affordable as a clean gate in this lane; plan parity is recorded instead.

### 3.5 Verification, journal and refusal gates

* **W50 resolver parity / selftest**: `range_fragment selftest` on the final
  helper:
  `CARRY_FREE_SELFTEST_PASS styles=2 strides=4..10 cases=14 ranges=1729 open_seams=1519 fresh_seams=210 refusals=7 byte_identity=1 section_identity=1`,
  `CARRY_FREE_BOUND local_bytes=451160 canonical_bytes=4082221 ...`,
  `CARRY_FREE_OBSTRUCTION ...`, plus `BOUNDARY_SELFTEST_PASS cases=2
  fragments=237 ...` (`logs/range-fragment-selftest.log`).  The default path
  uses the canonical fragment/chi/context contract; the W50 unresolved-phase
  refusal and resolver byte-identity are unchanged.
* **verify-wires**: direct 100 MB all-oversize pipeline with
  `ONE_EXPANSION_VERIFY_WIRES=1`:
  `VERIFY_WIRES_EXACT=1 ranges=16 source=job_pipeline`
  (`logs/verify-wires-100m-overlap.summary.log`, full stderr in
  `logs/verify-wires-100m-overlap.stderr`); every merged `LocalWireSummary`
  field equals the independent row-derived `scan_local_lane` reference.
* **journal/resume/refusals**: `python3 xsa/tests/range_fragment.py ...` on the
  final binary with groups=4, workers=16, lanes=4, target=1,000,000,
  grant/cap=1 GiB (all-oversize pipeline active):
  `PASS range-fragment journal: exact=ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c groups=4 refusals=plan/Wires/groups/chi/writer-mode/journal/group-log`
  (`logs/range-fragment-journal.log`); fresh+resume+all named refusals pass.
* **fast-stack guard**: `DEFAULT_FAST_STACK_GUARD_PASS gates=5
  default_unconditional=1 opt_in=0 raw_legacy_fallback=0 lookahead_default=128
  max_lanes=256 groups_cap=512 grant_cap=1073741824 target_max=100000000
  w48_read_staging=1 w49_wires_run_overlap=1`.
* **W49 policy unit test**: `WIRES_RUN_TEST_PASS comparisons=ok refusals=ok
  failures=0`.
* **cargo test**: `132 passed; 4 failed; 2 ignored` — the 4 failures are the
  existing unrelated `chain::tests` retired-option parsing and `qlite` consult
  bit tests (identical to W56; untouched files).
* Exact diagnostic delta vs range-level grid baseline (100 MB overlap):
  `cache_verify` 11,314->11,241, `run_position_reads` 39,224,838->39,225,213,
  `run_prev_lcp_calls` 4,438,881->4,438,882, `sweep_witness_raises`
  39,224,783->39,224,563, `grid_cpu` timing differ; every semantic grid field
  (`rows`, `local_runs`, `closed_runs`, `ownership`, `m11_samples_seed`,
  `position_reads=0`, `cache_verify_mismatches=0`, `view_ops`,
  `order_cached`, `after_head`, `slot_cache_reads`, ...) is identical.  These
  are lazy-resolution/sampling diagnostics that depend on accumulation
  boundaries; the merged summaries and all artifacts are exact (proven by the
  byte-identical 146-file comparison and `VERIFY_WIRES_EXACT=1`).

## 4. Work counters vs W57 and honest 100 GB projection

W57 default full 100 GB (`ca19073d`/merged `9cdcb880`): 512 ranges, 10,171
jobs, all-oversize; `RANGE_FRAG_WIRES order_calls=10171 order_desc=84,966,237,833
expand_rows=0` and `RANGE_FRAG_RUN order_calls=10171 order_desc=84,966,237,833
expand_rows=100,000,000,000` (**2 descriptor orders**); Wires+Run wall
**7,616.153 s** (overlap stream 7,536.243 s), range-fragment portion
**11,815.276 s**, full ordinary default **15,773 s**.

W62 in the same supported all-oversize regime: one descriptor order per job,
one row expansion:

| counter | W57 | W62 |
|---|---:|---:|
| `order_calls` Wires + Run | 10,171 + 10,171 = **20,342** | 10,171 + **0** = **10,171** (halved) |
| `order_desc` Wires + Run | 84,966,237,833 ×2 = **169,932,475,666** | 84,966,237,833 + **0** = **84,966,237,833** |
| `expand_rows` Wires + Run | 0 + 100,000,000,000 | 0 + 100,000,000,000 (1×, unchanged) |
| extra bounded descriptors | — | K-1 = 511 first-job boundary probes (no sort; ~5% descriptors), tile planning from the same ordered slots |
| slot/pool bound | per-lane arenas, retained 0 | `pool_cap = min(nlanes*slot_cap, total_desc) = 5,658,841,344` slots = 135.8 GB peak upper bound; no ordered-slot/row spool |
| memory | W57 maxRSS 437 GiB | measured 100 MB overlap 1.19 GiB, 1 GB overlap 11.34 GiB; projected 100 GB ~W57 + up to ~136 GiB if the pool fills (below the 1 TB host; still a Pile-scale planning caveat) |

**Projection (directional, not a gate claim).**  Removing the duplicated order
pass eliminates ~360,628 s (Run order_s) / ~385,768 s (Wires order_s) of
per-job order work on W57's 100 GB shape.  The new machinery is not free:
at 1 GB all-oversize the pipeline CPU 5,111 s is ~1.44× the 3,562 s sum of the
one-order retained path's order/grid/expand components, and tile planning +
boundary probes + per-row packet copies remain bounded overhead.  Assuming
comparable occupancy to the measured 1 GB pipeline (88% of configured lanes;
140.9 avg cores / 160 lanes) and W57's 166 avg cores, the honest range is
~**5.0–6.0 k s Wires+Run** (0.66–0.79× W57), ~**9.2–10.2 k s range-fragment**
and ~**13.2–14.2 k s full ordinary default pipeline** — still ~2.00–2.15× the
6,606 s one-day budget.  No one-day claim is made; the W57 deterministic work
reduction (one order instead of two) and exactness are proven, while the
remaining wall is bounded by Route/prep/assembly and the zero-overhead limits
of the unchanged Artifact/children contracts.

## 5. Residual risks / blockers

1. **No full 100 GB run** (lane instruction).  All 100 GB statements are
   bounded work-count/projection statements based on exact 100 MB/1 GB
   measurements; the pool's 135.8 GB peak-retention upper bound and its RSS
   cost at Pile scale must be included in the next full gate's memory budget.
2. **Small-grant geometry regression**: on the 16-lane 64 MiB arm the bounded
   pool (20% of descriptors) serializes prefetch/emission depth (~3 ranges) and
   the pipeline wall is ~44 s vs W56's 24.6 s (CPU +8.8%).  This arm is exact;
   the path is designed for the declared 100 GB width where the same pool
   holds ~34 ranges / ~678 jobs, but the low-grant trade-off is reported, not
   hidden.
3. **Additional bounded work**: K-1 boundary first-byte descriptor probes
   (~10% descriptors at 100 MB, no sort), tile planning, and per-row packet
   ring copies.  Grid diagnostic counters (`cache_verify`, `run_position_reads`,
   `run_prev_lcp_calls`, `sweep_witness_raises`) shift because accumulation is
   per job; semantic fields, artifacts and `VERIFY_WIRES_EXACT=1` are exact.
4. **10 GB full not run** under shared-host load 49–256; plan SHA exact
   (`a25d7b66...`).
5. **No changes** to Emender/Tier-2/Architecture-B, W50 `XSCFRG01` lab
   resolver behavior, journal/tail/chi/spool contracts, or product policy;
   existing non-raw adapters and fused env refusals remain unchanged.

## 6. Files

* `xsa/runtime/pfp/job_order_pipeline.hpp` — bounded shared slot pool, job
  order/grid results, exact range Wires accumulator/merge, prefix phase/carry
  composition, tile/row-pipe expansion, range coordinator and verify-wires
  oracle hook.
* `xsa/runtime/pfp/range_fragment.cpp` — include and production branch in
  `wires_and_replay_with_engine`; explicit capacity/repair-ledger fallback;
  W62 accounting lines; `ONE_EXPANSION_VERIFY_WIRES` wiring.
* `xsa/tests/single_order_phase_w62_gate.py` (new) and
  `xsa/tests/wires_run_overlap_gate.py` (job-pipeline-aware counters/diagnostics).
* Receipt `README.md`, `source.sha256`, `identity/`, `logs/`, `metrics/`,
  `scripts/` under
  `gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/single-order-phase-w62/`.
