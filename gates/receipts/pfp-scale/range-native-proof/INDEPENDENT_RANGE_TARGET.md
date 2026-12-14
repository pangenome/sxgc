# Independent range execution: target and current blocker

This is an architecture correction, not another scheduler checkpoint.  The
operator's target is:

1. partition final suffix/row ranges up front;
2. let an independent range worker read only its exact plan slices;
3. emit that range's contexts/fragments without a cross-range row stream;
4. retain exact run/cut/scan semantics; and
5. assemble only by concatenating fragments and writing a compact
   directory/CRC.

The private engine is intermediate.  Its Wires queue removed a lane barrier,
and its final HTTP/Unix-socket mux removed whole-group lanes, but both still
ferry every row through a shared execution shape.  **The global row handoff is
not the target and must be removed, not tuned further.**  Variant cycling is
stopped at this checkpoint.

## Exact checkpoint retained

The private `xsa build --pfp ... --range-native-internal ...` entry, Wires
workqueue, final mux, cancellation lifecycle, and all prior corruption/resume
tests were kept exact and committed.  The useful evidence is:

* canonical 1 GB index: 846,903,896 bytes,
  `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`;
* canonical 100 MB index: 91,598,584 bytes,
  `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`;
* `global-queue-1gb/{sliding16,all64}/` and `global-queue-100m/` for the
  exact checkpoint, with Wires/carries, sample logs, and no-row-spool census;
* `global-queue-tests-*` for journal refusal, helper-death cancellation, the
  direct-summary seams, systematic row samples, and one-group 1 GB recovery;
* `global-queue-experiments/` for falsified reorder, chunk-streaming, and
  fair-scan variants (also exact, but not selected).

These are regression oracles for the independent-slice implementation.  They
are not evidence that the independent-range architecture exists.  Do not
change public defaults or launch 10 GB from this checkpoint.

## Design: compact plan, independent ranges

### Up-front range/slice plan

The compact plan already has exact global ranges and backend job intervals.
The next plan format must add, for each range:

```
range_id
first_row, row_count
first_run, run_count             # range edges are fresh-run boundaries
component[] { first_row, rows, first_run }
slice[]     { job_id, job_row_lo, job_row_hi,
              slice_emit_state_id, slice_flags }
```

A range must be decomposable into exact, disjoint pieces of the backend jobs
that cover it; a boundary job must not be represented by "expand the whole job
then discard the prefix/suffix."  The plan's existing `GroupDisk`/`SegDisk`
provide global row and run coordinates.  The new slice state must provide the
additional emit-local coordinates listed below.  The plan is hashed and
journaled as before, and each range ID can be resumed independently.

The plan builder may do work up front to compute slice seeds.  That work must
be bounded by compact job/slice metadata, not a row transport or a shared
row-sized file.

### Wires per range, then a compact prefix

`DirectGroupScan`/`direct_scan_group` can scan a range's own rows if the slice
starts on a fresh run boundary.  It requires the global `first_run` number;
the current `GroupDisk`/`SegDisk` already carry it.  Its result is local and
contains first/last run fields, local run counts, clamp/raise envelope, run
directory samples, and cold sweep state.

`direct_apply_scan` can then compose those local summaries in global range
order.  It replays the first transition from the incoming `DirectScanCarry`,
computes m13 repair ownership from the compact run directory, and produces the
next carry.  Thus the target is **parallel local Wires scans followed by one
O(ranges) compact-summary prefix**, not a global row scan.  The resulting
compact carry/bridge for each range is the seed its independent final worker
needs.

What `direct_apply_scan` cannot do is start in the middle of a run, infer a
missing row/scan seed, or avoid the incoming global carry.  Its fresh-run
check is a required semantic guard, not a scheduler detail.  A range's first
run must differ from the incoming last-run code unless it is corpus row zero.

The final row phase should therefore be two passes over compact ranges:

1. each range independently expands/scans its run-aligned slices into compact
   Wires summaries; a compact prefix produces exact carries;
2. each range independently re-expands its slices into its own context/writer
   pipeline, seeded only by compact plan + Wires/carry data, and writes final
   fragments.

The current implementation already expands backend rows once for Wires and
once for final generation, so this does not add a third logical expansion.
It removes the cross-range row stream from both passes.  (A future emitter
could combine the passes only if it can buffer bounded range rows without a
durable row spool; not required for the first exact implementation.)

### Independent final workers and assembly

A range worker must be the only owner of its rows:

```
range worker: plan slices + compact carry
            -> local emit of exactly its rows
            -> local stream-context pipe
            -> local xsa_finish pipe/fragments
            -> journal range completion
```

No per-group socket router, control token queue, cross-range ordered ring, or
reassembly map is needed.  The only inter-range data are compact plan records,
range Wires/carries, and completion/CRC records.  Within one range, a bounded
pipe is still valid.

Final container assembly must consume those already-final fragments and a
compact directory/CRC manifest; it must not rescan rows or replay range order.
If the current `xsa_finish` assembly requires an operation that cannot be
expressed as concatenation plus metadata, that is a second primitive to
specify before implementing the range executor.

## Exact missing primitive: row-addressable emit slices

**`finiteemit::Emit` has no exact arbitrary-row-slice operation.**  The current
exact fallback, `expand_interval(Engine&, Plan&, lo, hi, consumer)`, proves the
semantics by expanding every intersecting job completely and hiding unwanted
rows with `FilterSink`.  That is the correct oracle but violates the
independent-range cost model.

The relevant implementation facts are:

* `expand_job_lane()` calls `Emit::order()` for the **whole** job and then
  `Emit::expand<0>(..., job.d)`.
* `Emit::order()` fills and sorts the whole job's slot arena; there is no
  `order_slice(job, slot_begin, slot_end)` or stable row-offset index.
* `Emit::expand(..., U count)` is not an arbitrary row-range API.  Its `count`
  is a number of ordered slots (`d`), not an output row offset.  A non-exact
  call may stop after a slot prefix, but the caller still computed the full
  order and cannot request an interior/suffix range.
* `Job.exact` rejects a partial slot count (`!job.exact || d == job.d`).  The
  exact/rank-window path has no slice parameter at all.
* `Job.prev_in` in the compact plan is only the **job-level predecessor**.  It
  seeds row zero of a whole job.  It says nothing about a cut in the middle of
  that job.
* `expand()` carries `prev` across key groups, and tie/exact paths keep
  successor-rank/LCE state (`previous`, `first_lcp`, occurrence lists, rank
  windows).  Starting at output row `r` requires the state immediately before
  `r`, plus the exact position inside a tie/rank window if the cut is not on
  a key-group or rank boundary.

A valid slice primitive therefore needs a compact, plan-time-computable seed
for every cut.  At minimum it must determine:

1. the sorted slot/key-group index for the cut and whether the cut is at a
   tie/rank boundary;
2. the exact `prev` span and first-LCE/seam state at that index;
3. for ordinary ties, the successor-rank and occurrence/head merge position;
4. for exact jobs, the rank-window bounds and first successor/LCP state;
5. a slice validity proof: starting there and emitting `row_hi-row_lo` rows
   must reproduce the bytes produced by `expand_interval(lo,hi)`.

This must be derivable without re-expanding the whole job per range.  If that
is not possible from the current `Job`/`PlanJobs` representation, the missing
primitive is an emit-level **row-index/checkpoint**: for selected row offsets,
store the compact slot/rank/tie coordinates and seam/predecessor state in the
plan.  Building that index can use `order()` once per job up front; what is
not acceptable is rebuilding full job order and throwing away most rows in
every range worker.  The size must be O(jobs + selected cuts), not O(rows).

`Marks` and lane scratch are local and do not by themselves solve the global
cut state.  A slice may need private marks to avoid cross-range side effects.

### Falsified shortcut

`FilterSink` + `expand_interval()` already gives exact arbitrary-interval row
bytes, including the global row-zero sentinel.  It is the right differential
oracle.  It is also a falsified production shortcut: it re-expands complete
intersecting jobs for each range and reintroduces whole-job work even though
it avoids a global row socket.  Re-expansion cost is exactly why the current
boundary-job tiles and all global mux variants are marked for removal.

## Components to remove/replace

* **Wires global ordered row path:** `expand_jobs_parallel()` plus the
  `cmd_wire_all()` single ordered consumer.  The ready ring can remain only as
  local scratch inside a range; compact scans must be emitted per range with
  no cross-range row order.
* **Final global row router:** `cmd_exec_mux`, `GroupDeliveryQueue`/delivery
  sequence headers, control/token activation, per-group row sockets,
  `connect_group_socket`/`write_mux_chunk`, `PendingJob`, and the Rust
  relay/reassembly logic.  Replace with independent range workers and local
  context/writer pipes.
* **Whole-boundary-job handling:** `boundary_tile()` and lazy global boundary
  tiles.  Replace with exact job slices from the same primitive.
* **Global row-order assembly assumptions:** audit `assemble_or_adop` and the
  `xsa_finish` invocation so final assembly reads only fragments and compact
  directory/CRC data.
* **Global cancellation only as a design constraint:** keep the useful
  guarantees (helper death kills/reaps all descendants, no context can wait
  forever), but apply them to independent range workers.

The private journal, canonical SHA/size pins, corruption/resume tests,
Wires/carries and container exactness oracles are not removed.  The old global
checkpoint remains available in git and in the proof directories until the
independent implementation passes the same oracles.
