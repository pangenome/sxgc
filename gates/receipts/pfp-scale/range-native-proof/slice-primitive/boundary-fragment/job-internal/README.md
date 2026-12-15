# Real 100 MB job-internal dense-run slice

This additive receipt replaces the earlier `job-internal/README.md` gap note:
the in-progress slice path is now wired into the parallel local-Wires and
replay scans and is exact for one real backend-job-internal cut.

## Cut and plan

```
BOUNDARY_INTERNAL g=1 job=5828 cut=4829 run_len=4429 row_base=25398733 exact=0
```

The cut is inside one ordinary backend job's 4,429-row run, between local
rows 4,828 and 4,829.  It is not a uniform fine-job plan and not an
ordinary-order `expand_interval` row slicer.

The planner accounts for its boundary-local search separately:

```
edge_jobs=517 edge_rows=3,331,878 boundary_s=2.380
slice_index_builds=1 slice_index_rows=9,661
slice_index_marks=9,661 slice_index_bytes=300,256
```

The final source rerun spends 87.835 s total wall
(13.901 s shared Route, 24.508 s local-Wires scan, 43.198 s replay,
0.888 s concat, 0.721 s fold, 2.010 s full write).

`edge_rows` is the one-time boundary job byte/run scan, not the corpus; the
local Wires and replay scans together touch 18,436 job intervals (the split
boundary job appears once in each adjacent range) and 100,000,503 job rows.

## Slice work

`SliceRunIndex` is built once for the boundary job and shared by both adjacent
ranges and both expansions:

```
slice_index_builds=1
slice_index_rows=9,661
slice_index_marks=9,661
slice_index_bytes=300,256
```

Across local Wires and replay:

```
slice_emit=19,322 rows   # two expansions x 9,661 rows in the split job
slice_desc=0
slice_marks=0
slice_successor_probes=0
slice_run_probes=2,954
slice_run_ranks=4,438
slice_seed_rows=0
slice_seed_desc=0
```

The zero descriptor/Marks columns are intentional: the run-indexed dense
path handles the cut, so the old ordinary Marks-union fallback is not used.
`slice_run_probes`/`slice_run_ranks` are the successor-run lookup work.
`slice_emit` is output rows, not an O(rows) job-order re-scan.

## Exactness

The full public container is byte-identical:

```
bytes  = 91,598,584
sha256 = ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c
cmp_rc = 0
```

This is with parallel local Wires, parallel replay, parallel/streaming
canonical concat, and the same context direct-lookup law used by the other
exact gates (`context_solution=INCOMPLETE`).  The final rerun also uses the
optimized concat ingest and no-section-copy verifier described in
`../occupancy/`; `full_s=2.010` includes context/trailer construction.
