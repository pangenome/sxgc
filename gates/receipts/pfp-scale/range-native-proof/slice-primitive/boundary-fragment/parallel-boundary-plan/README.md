# W8: exact parallel boundary/seam last-span planning

Base: main `957353cd`. Worktree only; no push/merge. No Emender/Tier-2 or
Architecture-B edits. One public `xsa build` surface; no new flag or env gate;
plan bytes, job/range/boundary geometry, default behavior and existing
`RANGE_FRAG_PLAN`/`RANGE_FRAG_PLAN_PHASES` fields are unchanged.

## 1. What changed

`choose_boundaries` fast-edge mode (`BOUNDARY_FAST_EDGES=1`, the path used by
`--range-native-plan` and the production session) already called
`scan_job_last_span` once per cut, but with a hard-coded 32-thread OpenMP
static loop.  At the measured 10 GB geometry the engine worker team is 64; the
probe phase therefore left half the configured team unused and used static
work assignment over uneven bands.

Replaced that loop with a bounded per-candidate worker pool
(`probe_job_last_spans` in `xsa/runtime/pfp/range_fragment.cpp`):

- one independent read-only `scan_job_last_span(e, j-1)` task per cut;
- worker team = `min(engine worker width, cuts)` (`e.ix->team`, bounded by the
  same worker width used by View/Route/Emit; no new thread count knob);
- dynamic single-claim work queue (`std::atomic` next index), so uneven band
  sizes do not create a static straggler tail;
- each task writes only its own result slot; the only ordered reduction is the
  caller's index-order copy into `BoundaryPick::prev_in` (O(cuts), no serial
  posting merge);
- exception propagation: a task failure sets a shared failed flag (no further
  claims), the first exception is captured under a mutex, all workers join,
  and the first exception is rethrown; thread-creation failure also cancels
  and joins before rethrowing;
- cancellation: existing postings `stop.check()` calls inside `Route::visit` /
  `decode` still fire; `stop` is read-only and thread-safe, and the shared
  failed flag prevents new claims after an error;
- state bounded by `O(cuts)` result spans and `O(workers)` threads; no new
  retained spool, no corpus-proportional state, no shared mutable Engine state
  (the probes only use const `Emit`/`Planner`/`Route`/`View` reads).

Exactness is unchanged: every candidate still calls the exact same
`scan_job_last_span` reduction (`pack`/`cmp_from` order and coverage check) and
the ordered result copy is by candidate index.  No Route, View, Planner, Wires,
range geometry or plan-format code was changed.

### Additive instrumentation

`EdgeCache` now records `last_span_workers`, `last_span_probes`,
`last_span_max_in_flight`.  The existing `RANGE_FRAG_PLAN_PHASES` and
`BOUNDARY_PLAN` lines append these as `parallel_workers=`, `parallel_probes=`,
`max_in_flight=`; all existing field names and values remain, `RANGE_FRAG_PLAN`
is untouched, and `--range-native-quiet` / default product runs stay silent
(these remain helper stage-log lines only).  Non-fast mode reports zeros.
`max_in_flight` is the observed concurrent probe count, bounded by
`parallel_workers`.

## 2. Exact plan and timing evidence

All plan files were produced by the same `plan-native` path (one Engine/View/
Route, boundary plan only) with fresh work directories.  Baseline binary is the
clean main `957353cd` bundle; new binary is the W8 build.  `plans/` carries the
paired plan files and `plan-cmp.txt` records byte `cmp` results.

| fixture | geometry | baseline plan_s | new plan_s | speedup | plan SHA-256 (both) | cmp |
|---|---|---:|---:|---:|---|---:|
| 100 MB (`raw100`) | workers=16, ranges=16, target=1048576, grant=1G | 0.133190 | 0.130252 | 1.02x | `84dab417549563c19de0e092610574844dfdb29040c5bfdeb778d8c8a28931a2` | 0 |
| 1 GB fixture | workers=64, ranges=142, target=10000006, grant=1G | 10.882857 | 5.226951 | 2.08x | `f6c0f3bace88f575d7d7b2b48048a2242ec7a4edf6f035a970ccdd910085abc2` | 0 |
| 10 GB, 4 GiB/lane, first new run | workers=64, lanes=64, groups=512, target=100000000 | 119.043143 (W4 receipt) | 59.694601 | 1.99x | `ac0f172316b9b6d4f89a03c6bf2008152bb587fb1e21f1efc98340fec7c9d6ec` | 0 |
| 10 GB, 4 GiB/lane, paired back-to-back | workers=64, lanes=64, groups=512, target=100000000 | 134.538110 | 65.028177 | 2.07x | `ac0f172316b9b6d4f89a03c6bf2008152bb587fb1e21f1efc98340fec7c9d6ec` | 0 |

The first 10 GB new run was direct `plan-native` on the W4 columns
(`/mnt/nvme2n1/erikg/ladder/d10g-scratch/.xsa-pfp-5ad56391be2f15bb/columns`)
and raw (`/mnt/nvme2n1/erikg/pf-10gb.txt`) in `/mnt/nvme1n1/erikg/w8/plan10g-g4G`;
its wall was 4:06.57 vs the W4 baseline receipt wall 327.27 s (baseline
`plan_s=119.043143`, load 24.20 -> 23.84).  The paired run executes baseline
and new sequentially on the same pinned cores (`taskset -c 128-191`):

| arm | plan_s | observed counters | wall | load before -> after |
|---|---:|---|---:|---|
| baseline main `957353cd` | 134.538110 | edge_peeks=259, old 32-thread OMP path | 5:19.97 | 13.13 28.56 26.95 -> 38.53 41.92 33.92 |
| new W8 | 65.028177 | parallel_workers=64, parallel_probes=259, max_in_flight=64 | 4:24.80 | 38.53 41.92 33.92 -> 78.17 61.29 43.30 |

The load rose during both arms because other lanes (W10/W11) were active on
the shared 256-CPU host; the paired runs used the same cores and loaded the
same fixture/columns/geometry, and the plan files are byte identical.  Full
range_fragment gates also passed with their plan stages reporting the new
counters (`plan_s=5.555589`, `parallel_workers=64`, `parallel_probes=141`,
`max_in_flight=64` at the crowded 1 GB run; load 50.87 -> 24.84).

Memory/state bounds: thread count is `min(workers, cuts)` (64 here), pending
work is one atomic index and pre-sized result spans (`O(cuts)`, 259/511 spans
at 10 GB), and no retained spool or corpus-proportional state is created.

## 3. Tests run (final tree)

| command | result |
|---|---|
| `BUILD_JOBS=16 cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa` | pass; `xsa/target/release/xsa` |
| `python3 -B xsa/tests/plan_accounting.py xsa/target/release/xsa` | pass; exact 100 MB plan SHA `84dab4...`, `jobs=137 ranges=16`, `parallel_workers=15 parallel_probes=15 max_in_flight=15` |
| `python3 -B xsa/tests/build_pfp.py xsa/target/release/xsa` | pass; quiet default/resume assertions |
| `python3 -B xsa/tests/range_fragment.py xsa/target/release/xsa --groups 16 --workers 16 --lanes 16 --timeout 300 --resume-timeout 180` | pass; exact 100 MB pin `ee8d83b1...` (91,598,584 B), 16/16 contexts, 1 Route build, new plan counters asserted |
| `taskset -c 128-191 python3 -B xsa/tests/range_fragment.py xsa/target/release/xsa --raw <1 GB fixture> --map <1 GB map> --columns <1 GB columns> --groups 142 --workers 64 --lanes 64 --target 10000006 --expected-sha 5aa10bac... --expected-size 846903896 --timeout 900 --resume-timeout 300` | pass; exact 1 GB pin `5aa10bac...` (846,903,896 B), 142/142 contexts, 1 Route build, new plan counters asserted |

`xsa/tests/plan_accounting.py` now also asserts the exact 100 MB plan SHA and
the probe counters/worker bound; `xsa/tests/range_fragment.py` asserts the new
additive fields on both the 100 MB and 1 GB gates.  Logs are in `tests/`.
Plan-only baseline/new logs and plan files are in this receipt (`plans/`,
`paired-10g-g4G-*.stderr`, `plan.sha256`, `plan-cmp.txt`).

## 4. Lean

No Lean change in this lane.  The runtime change is a bounded parallel
execution of the existing exact reduction; it introduces no new capacity or
ordering algebra beyond the existing `lean/RouteCapacity.lean` lemmas, so a
duplicate or vacuous Lean lemma was not added.

## 5. Residual risks / next step

- The exact probe still visits every descriptor in each selected band; its
  cost stays `O(cuts * band descriptors)` until a future Route-side per-band
  last-span cache or a band key-order index is designed (not done here; would
  add state to Route construction and needs separate approval).
- The 10 GB paired timing is on a shared host with concurrent lanes; the
  same-fixture ratio was stable across two measurements (1.99x and 2.07x) and
  the plan bytes are identical, but absolute `plan_s` varies with load.
- 10 GB 1 GiB/2 GiB ladders were not rerun in this lane; W4 baseline receipts
  remain the reference for those arms.
- Exception propagation was implemented and reviewed but not fault-injected
  in a separate test; the existing cancellation contract remains the
  process-kill helper test.
