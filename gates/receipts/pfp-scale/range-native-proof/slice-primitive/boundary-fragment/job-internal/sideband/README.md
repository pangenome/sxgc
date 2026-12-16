# Job-internal dense slice with exact LCP sideband context (100 MB)

The job-internal slice proof (`../README.md`) used direct context lookup
(`context_solution=INCOMPLETE`).  This additive rerun exercises the same cut
with the production exact LCP-delta sideband context path.

```
BOUNDARY_INTERNAL g=1 job=5828 cut=4829 run_len=4429 row_base=25398733 exact=0
```

Command environment: `BOUNDARY_M20_SIDEBAND=1 BOUNDARY_LOCAL_WIRES=1
BOUNDARY_CARRY_CHECK=1 BOUNDARY_RANGE_LANES=4 BOUNDARY_CONCAT_LANES=4`, K=4,
target 10,000, current embedded finisher (supports
`XSA_PFP_FRAGMENT_WRITER=1`) and current `xsa stream-context` sideband fd-3
mode.

- Full 100 MB container exact: 91,598,584 B,
  SHA `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`,
  `cmp_rc=0` against canonical.
- `BOUNDARY_FULL_MEMBER_CMP`: m5 equal=1, m20 equal=1, m15 equal=1.
- `context_lookup=sideband context_solution=sideband_exact` for all 4 ranges;
  every context child logs `text_at_calls=0`; no sideband regular file.
- Slice accounting unchanged: `slice_index_builds=1`, 9,661 index rows,
  300,256 B, `slice_emit=19,322`, `slice_desc=0`, `slice_marks=0`,
  `slice_successor_probes=0`, `slice_run_probes=2,954`,
  `slice_run_ranks=4,438`.
- Wall 78.530 s, max RSS 4,563,672 KiB, CPU 320.08 s; 1 shared Route,
  4 lanes, 2 range row expansions.
