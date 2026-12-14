# Exact 100 MB checkpoint

Private `xsa build --pfp ... --range-native-internal ...`, four groups,
workers 8, stage concurrency 2, expansion lanes 16.  No 10 GB run and no
public default change.

* size: 91,598,584 B (`size.txt`)
* SHA-256: `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`
* byte-identical to canonical `/tmp/rn-final-work/index` (`cmp.txt`)
* `RANGE_NATIVE_EXEC_MUX ... groups=4 ... lanes=16 route_builds=1
  expanded_jobs=92 boundary_jobs=3`
* journal/corruption suite, helper cancellation, sample rows, and direct
  summary seam all pass (see `../global-queue-tests-100m/`).

The final mux remains subject to the architecture correction in
`../INDEPENDENT_RANGE_TARGET.md`.
