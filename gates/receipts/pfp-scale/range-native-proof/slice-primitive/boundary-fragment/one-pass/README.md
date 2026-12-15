# One-expansion exactness checkpoint (sequential carry chain)

**This is an exactness checkpoint, not the product parallel architecture and
not a one-pass parallel result.**  Parent steering correctly rejected treating
it as parallel.  The parallel implementation uses local Wires summaries and a
second replay expansion (see `../parallel/`).

## Result

`integrate-full-fused` / `integrate-full-midrun-fused` fuse Wires composition,
fragment encoding, chi, and context into **one row expansion per range** by
walking ranges in canonical order as a carry chain:

```
range g scan -> local Wires transition -> carry g+1 -> range g+1 scan
```

Every log contains:

```
BOUNDARY_FUSED_PASS ranges=K row_expansions_per_range=1 rows=100000504
mode=fused-sequential-one-pass lanes=1 row_expansions=1
```

Full public containers are exact for K=4, K=16, K=64, and the real mid-run
boundary:

```
bytes  = 91,598,584
sha256 = ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c
cmp_rc = 0
```

m5, m20, and m15 are individually exact.  `row_expansions=1` is an expansion
count, not a lane count; `wires_jobs` and `fragment_jobs` are the same scan
reported in two roles, not two passes.

## Metrics

`metrics.tsv` has the exact runs.  Summary:

| K | route s | fused Wires+fragment+chi/context s | concat s | fold s | full write s | wall s | parent CPU s | max RSS KiB |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 4 | 16.03 | 134.61 | 2.07 | 0.79 | 2.26 | 166.86 | 219.46 | 1,571,560 |
| 16 | 15.41 | 131.82 | 2.10 | 0.88 | 1.43 | 162.49 | 215.45 | 1,788,948 |
| 64 | 15.74 | 136.54 | 1.83 | 0.79 | 1.07 | 167.27 | 220.44 | 1,708,648 |
| mid-run 4 | 16.91 | 122.57 | 1.75 | 0.68 | 1.92 | 156.30 | 223.63 | 1,565,080 |

The fused mode has one range lane because range g needs the carry produced by
range g-1.  It removes the second row expansion but serializes range
execution; it is not a substitute for the requested parallel local pipeline.
That pipeline is implemented by `BOUNDARY_LOCAL_WIRES=1` plus the replay
lanes, with two honest range-local expansions (see `../parallel/`).  The
remaining one-pass parallel blocker is chi state composability, documented in
`DESIGN.md` and `DEAD_ENDS.md`.

## Files

* `k4/`, `k16/`, `k64/`, `midrun-k4/`: full logs, index SHA, fold logs.
* `metrics.tsv`: expansion count and phase/wall/CPU/RSS accounting.
* `cmp-proof.txt`: full external cmp and m5/m20/m15 equality.
