# Job-internal boundary via the dense/exact slice primitive

**Status: INCOMPLETE / optional next step.**  No job-internal split is claimed
in this phase.  The implemented boundaries are whole-job edges, including the
exact real mid-run continuation receipt in `../midrun/`.

The existing primitive is the right starting point:
`finiteemit::Emit::slice_cuts`, `SliceRunIndex`, and `slice_emit` in
`xsa/runtime/rolling/finite_slice64.hpp`, already exercised by the private
`range_native slice-test`/`slice-run-counterexample` receipts.  A job-internal
implementation must:

1. choose one boundary row inside a job and record local `[lo,hi)` cuts for the
   adjacent ranges (never a uniform fine-job plan);
2. call `order()` for that job at most once in the planner, build its
   `SliceRunIndex` once, and pass read-only cut states/run index to the Wires
   and fragment/chi/context scans;
3. make `scan_range_rows` emit whole jobs for the interior and `slice_emit`
   only for the first/last partial job, preserving exact row order and tee
   bytes;
4. feed those partial local scans through `OpenScanSink` so an open run on the
   job cut is merged exactly like the whole-job mid-run case;
5. prove full 100 MB container identity for at least one K and record slice
   descriptor/successor/Marks work plus boundary-local planning cost.

That is a distinct planner/emitter integration.  It was not started in this
phase after the mandatory full-container, real whole-job mid-run, and parallel
lane gates passed; no ordinary-order O(rows) slicer or uniform fine-job
experiment was revived.  There is no byte-identity counterexample for this
unimplemented case.
