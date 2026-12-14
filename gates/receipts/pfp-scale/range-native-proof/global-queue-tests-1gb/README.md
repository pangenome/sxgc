# Checkpoint tests

* `journal.log`: 100 MB plan/Wires/group/journal corruption, truncation and
  missing-artifact refusals plus exact resume.
* `journal.log` under `../global-queue-tests-1gb/`: the same suite at 64
  groups / canonical 1 GB pin.
* `cancel-helper.log`: kills the `exec-mux` helper process; `xsa` exits
  nonzero within the timeout, context/writer descendants disappear, and no
  survivor is left behind.
* `sample-rows.log`: systematic positions, absolute offsets, doc IDs,
  continuations, boundary refusal, formats/errors.
* `direct-seam.log`: all four canonical whole-group Wires remain byte-identical
  with `DirectGroupScan` using `CodeMap.n`.
