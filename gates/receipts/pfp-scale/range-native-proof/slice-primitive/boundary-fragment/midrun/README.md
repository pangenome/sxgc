# Real 100 MB mid-run boundary

Additive receipt for the boundary-fragment phase.  Earlier fresh-boundary and
full-container receipts are unchanged.

## Result

A genuine cross-job run continuation at a real 100 MB boundary now assembles
the complete public container exactly:

```
bytes  = 91,598,584
sha256 = ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c
cmp_rc = 0
```

The continuation is not a job-internal slice and does not use the old
ordinary-order row slicing path.  The boundary is between whole jobs, and the
previous job's last BWT byte equals the next job's first BWT byte.

## Open-boundary Wires algebra

`OpenScanSink` (private lab) extends the production local Wires transition:

* if a range starts inside a run, its first local run is a **suffix**.  The
  scanner merges `len = prefix_len + suffix_len`, preserves the original
  run's first `h`/`top`, takes the suffix tail, and uses
  `min(prefix_interior, suffix_interior)` for `interior`;
* if a range ends inside a run, the last local run is left open, so it is not
  counted or sampled until the range that closes it;
* the run-index prefix advances only over closed runs, so no phantom run or
  m12/m13 sample is emitted.  The next compact carry holds the open run and
  its true global index while the full `GroupCarry` holds the matching sweep
  and sample state;
* the fragment encoder already had open-run support, so the same merged
  length appears once in m1/m11/m12/m13 and the open chain is validated.

Production `direct_apply_scan` is still the composition primitive for closed
runs.  Fresh boundaries continue to be checked field-for-field against
`carry_from_summary`; the open boundary is checked by downstream byte identity.

## Selected boundary and proof

The bounded local continuation search selected boundary 1 at job 5,835:

```
seam_len=2541
range 0: rows [0,25444913), closed runs=15183734, end_open=1, open suffix len=30
range 1: rows [25444913,50006466), start_open=1, closed runs=8776728
```

`seam_len` is the left suffix plus right prefix run-length evidence from the
boundary-local byte scan (30 + 2,511 = 2,541).  It is deliberately not the
first 1+1 continuation found.  The search used 518 candidate jobs / 3,342,037
rows (3.34% of the corpus) around one target; this is boundary-local, not a
global row scan, and it is accounted separately.

After range 1 the run prefix is 23,960,462, exactly the same global run index
as the fresh-boundary partition at that row.  This is the no-phantom-run
check.  m1, m4, m7, m10, m11, m12, m13, m5, m20 and m15 all match canonical.

## Private writer guard

To obtain chi from a continued, non-grid local range, the private writer build
defines `XSA_LAB_SKIP_GROUP_GRID_CHECKS`.  `stream_finish.hpp` guards only the
two m1-concatenation grid validations with that macro.  Default production
compilation does not define it, so production behavior is unchanged; the
guard is for chi-only children whose local m1 bytes are unused.  The writer's
sweep and open-run logic is the production logic, and the final full-container
identity is the arbiter.

`build_xsa_finish_lab.sh` reproduces the private writer.  Context uses
`XSA_M20_LOOKUPS=direct`; the production context-law solution remains
**INCOMPLETE**, as before.  The run is still sequential
(`mode=sequential-range-scans scaling_claim=0`).

## Files

* `k4/run.stderr`, `k4/time.txt`: full run, Wires, carry, chi/context, and
  exact-container evidence.
* `cmp-proof.txt`: external full-container `cmp`, member equality, continuation
  and Wires/carry lines.
* `range-artifacts.tsv`: per-range chi/tail/group artifact sizes.
* `forbidden-spool.txt`: filename audit.
