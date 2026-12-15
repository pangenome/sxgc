# Lane-count series L=1/2/4/8 (100 MB, K=16)

This is the occupancy series for the **parallel local-Wires + parallel replay**
architecture.  Both range-local row expansions run on the lane pool; the
O(K) prefix and the bounded streaming concat are separate measured tails.
Every configuration produces the exact public container:

```
bytes  = 91,598,584
sha256 = ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c
cmp_rc = 0
```

`BOUNDARY_LOCAL_WIRES=1`, `BOUNDARY_RANGE_LANES=L`, and
`BOUNDARY_CONCAT_LANES=4` are used.  Concat lanes are held at four so the
range-lane series is not confounded by the bounded block-encoder pool.

## Metrics

`metrics.tsv` is generated from the run logs and GNU `time`:

* `gnu_cpu_s = user+sys` includes waited children (chi and context), so
  `cpu_occupancy_per_lane = gnu_cpu_s / (wall_s * L)` is an aggregate
  process-tree occupancy, not a claim that one thread saturates a core;
* `high_parallel_wall_fraction = (local_Wires_scan_s + replay_s) / wall_s`;
* `serial_tail_s = route + boundary + prefix + concat/assemble + fold +
  full_write`;
* `residual_s` is wall time not assigned to those phases (canonical compare,
  artifact copies, logging, teardown, and other process overhead);
* speedup is relative to the L=1 wall time in the same mode.

| L | wall s | speedup | GNU CPU s | CPU/(wall*L) | high-parallel wall fraction | serial tail s | residual s | max RSS KiB |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 245.816 | 1.000x | 335.73 | 1.364 | 0.892 | 17.81 | 8.07 | 1,648,576 |
| 2 | 146.672 | 1.676x | 352.42 | 1.200 | 0.798 | 17.90 | 7.36 | 2,867,824 |
| 4 | 96.442 | 2.548x | 375.47 | 0.971 | 0.694 | 18.04 | 7.44 | 4,535,232 |
| 8 | 62.983 | 3.898x | 361.84 | 0.715 | 0.535 | 18.16 | 7.96 | 7,894,076 |

Per-phase wall times:

| L | route s | Wires scan s | prefix s | replay s | concat s | fold s | full write s | lane prep max s |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 13.98 | 89.22 | 0.0038 | 130.10 | 1.97 | 0.80 | 1.27 | 0.00 |
| 2 | 13.96 | 49.65 | 0.0110 | 67.37 | 2.06 | 0.79 | 1.30 | 0.51 |
| 4 | 13.68 | 23.94 | 0.0058 | 43.00 | 2.05 | 0.80 | 1.32 | 0.46 |
| 8 | 13.92 | 12.30 | 0.0061 | 21.41 | 2.02 | 0.78 | 1.29 | 0.52 |

Interpretation:

* The parallel phases speed up substantially: Wires scan 89.22 -> 12.30 s and
  replay 130.10 -> 21.41 s from L=1 to L=8.
* The serial tail is real and now dominates at L=8: about 14 s Route build,
  about 2 s concat, about 0.8 s fold, about 1.3 s full write, plus 8 s of
  compare/artifact/logging/teardown residual.  That residual is not hidden in
  the parallel fraction.
* Aggregate CPU occupancy per lane slot falls at L=8 because serial tails and
  process/child overhead are included; the run is still 3.90x faster than L=1.
  L=1 occupancy exceeds one CPU because chi/context children run concurrently
  with the single range lane.
* L=8 uses about 7.9 GB RSS and is the largest series point.  It is still
  100 MB only; no 1 GB run was made and no scheduler tuning was performed.

## Files

* `k16-L*/run.stderr`, `time.txt`, `index.sha256`: exact per-lane evidence.
* `metrics.tsv`: speedup, occupancy, high-parallel fraction, and serial tails.
* `cmp-proof.txt`: canonical comparison record.
