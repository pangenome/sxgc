# Boundary-fragment phase-2 status

This file is additive.  The older `README.md` is preserved unchanged as the
checkpoint receipt for the seven-section milestone; its INCOMPLETE labels are
historical.  Current status is:

| Item | Status | Evidence |
|---|---|---|
| Full 100 MB public container, K=4/16/64 | **PASS / exact** | `full-container/` |
| Full container SHA and external cmp | **PASS / exact** | `full-container/cmp-proof.txt` |
| m5/chi composition from range-local witnesses | **PASS / exact** | `full-container/README.md` |
| m20/m15 context trailer via production range-fold | **PASS / exact**, direct lookup law only | `full-container/`, `parallel/` |
| Real whole-job mid-run boundary | **PASS / exact** | `midrun/` |
| Parallel fresh Wires and parallel fragment/chi/context lanes | **PASS / exact** | `parallel/` |
| Parallel mid-run fragment/chi/context with Wires carry dependency | **PASS / exact** | `parallel/midrun-k4/` |
| Production context-law solution (carry/sideband modes) | **INCOMPLETE** | direct lookup used only for this exactness gate |
| Job-internal backend-job boundary via dense/exact slice | **INCOMPLETE / optional** | `job-internal/README.md` |
| >100 MB / 1 GB / 10 GB / Pile | **NOT RUN** | phase restriction |

Exact commits:

```
93844573 feat(lab): assemble exact full 100 MB container from boundary ranges
0f38d039 feat(lab): compose a real mid-run boundary exactly
13513b29 feat(lab): run boundary ranges in parallel lanes
```

At every one of those checkpoints the produced container is 91,598,584 bytes
with SHA-256
`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` and
external `cmp_rc=0` against the canonical index.  The 4-lane runs are
concurrency evidence for 100 MB, not a general scaling claim; route build is
one shared Route, lane RSS is about 4.6 GB, and aggregate CPU is reported
separately.  `scaling_claim=0` remains intentional.
