# Parallel/independent range execution (100 MB)

Additive receipt for the boundary-fragment phase.  Fresh-boundary K=4/16/64
and the real mid-run K=4 case are executed with four range lanes.  Every full
output remains exactly 91,598,584 bytes, SHA-256
`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`, and
`cmp_rc=0` against canonical (`cmp-proof.txt`).

## Execution shape

* One Route is built once.  Each range lane constructs its own `LaneEngine`
  (`Emit`, arena, sorting scratch, Marks) over that immutable shared Route and
  View.  This is the production lane pattern; route construction is not
  repeated per range.
* Wires local scans run in parallel only when every boundary is fresh.  The
  open-boundary mid-run case keeps Wires composition sequential (the carry
  dependency is real), but its fragment/chi/context emission still uses lanes.
* Fragment/chi/context emission is lane-parallel for all cases.  Each range
  owns its `FragEncoder`, child pipes, writer/context children, and tail pump.
  Writer/context children are started with `posix_spawn` and close-on-exec
  pipes, so one range cannot keep another range's pipe open.
* There are four range lanes on a 256-CPU host.  There are also four
  `xsa_finish` chi children and four `stream-context` children at a time, plus
  tail pumps and the fold after joins.  This is a bounded lane count, not a
  scheduler-tuning claim.
* The context law remains `XSA_M20_LOOKUPS=direct`; context-law work is
  **INCOMPLETE**.

## Speedup and occupancy (honest accounting)

Serial baselines are the full-container receipts' sequential runs.  Wall
speedup is `serial_wall / lane4_wall`; CPU columns are GNU `time` user+sys and
include waited child processes, while `cpu_s` in the lab line remains the
parent-only `clock()` value.  They are not mixed.

| K | serial wall s | 4-lane wall s | wall speedup | serial user+sys s | 4-lane user+sys s | serial max RSS KiB | 4-lane max RSS KiB |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 4 | 245.55 | 95.36 | 2.575x | 331.98 | 380.09 | 1,572,348 | 4,564,712 |
| 16 | 211.74 | 94.97 | 2.230x | 303.60 | 371.20 | 1,784,248 | 4,543,232 |
| 64 | 213.96 | 95.93 | 2.230x | 309.64 | 381.81 | 1,720,612 | 4,558,056 |

Per-phase wall time (4 lanes, from `metrics.tsv`):

| K | route s | lane prepare max s | Wires total s | Wires scan s | fragment/chi/context s | fold s | full write s |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 4 | 13.83 | 0.44 | 26.44 | 26.44 | 42.11 | 0.69 | 1.95 |
| 16 | 13.80 | 0.53 | 23.05 | 23.05 | 42.86 | 0.78 | 1.31 |
| 64 | 13.51 | 0.44 | 24.27 | 24.24 | 42.36 | 0.83 | 1.10 |

`route_builds=1`, `lane_prepare_s` is the maximum per-lane Emit preparation
inside the process (about half a second), and route construction remains a
separate ~14 s serial cost.  No per-process Route rebuild was measured; the
shared-Route thread/lane model is the one exercised.  Aggregate CPU rises
(14–23%) while wall time falls, so the speedup is real concurrency, not less
work.  Memory rises to about 4.6 GB because each lane owns its Emit arena and
Marks.  These numbers are for 100 MB only; no 1 GB/10 GB/Pile run was made.

The mid-run K=4 lane-parallel run also matches canonical exactly.  Its open
boundary makes Wires sequential (66–68 s), while fragment/chi/context still
take 42.75 s across four lanes.

## Files

* `metrics.tsv`: lane counts, per-phase wall, parent CPU, GNU-time CPU and
  elapsed, RSS, and speedup.
* `k4/`, `k16/`, `k64/`: fresh-boundary full-container logs/time/SHA/fold.
* `midrun-k4/`: the same parallel fragment/chi/context path with the real
  open boundary, exact full-container output.
* `cmp-proof.txt`: full-container and m5/m20/m15 comparisons.
* `forbidden-spool.txt`: filename audit.
