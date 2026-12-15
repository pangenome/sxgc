# Final two-pass lane occupancy and serial-tail profile (100 MB)

This directory is the final instrumented lane series.  It uses parallel local
Wires summaries plus parallel replay (`mode=local-wires-two-pass-parallel`,
`row_expansions=2`), four concat lanes, and the canonical full-container
comparison.  It is not the sequential fused one-pass mode.

All runs below used the final source in this commit, including:

- one shared Route (`route_builds=1`);
- no full-mode section artifact copying or section canonical compare (the
  previous 12 s artifact in profiles), while retaining one-read, full-container
  byte comparison;
- byte-at-a-time concat ingest (no per-bit virtual/inline call);
- per-lane `CLOCK_THREAD_CPUTIME_ID` accounting for local Wires and replay.

Raw `stderr`, GNU `time -v`, and output SHA files are retained for every lane
point.  `metrics.tsv` contains the parsed fields.  Every point returned
`rc=0`, `cmp_rc=0`; see `cmp-proof.txt`.

## K = 16 ranges

| lanes | wall s | speedup vs L=1 | lane CPU occupancy | high-parallel wall fraction | max RSS GiB |
|---:|---:|---:|---:|---:|---:|
| 1 | 205.069 | 1.000x | 0.777 | 0.913 | 1.54 |
| 2 | 122.770 | 1.670x | 0.784 | 0.856 | 2.73 |
| 4 | 88.195 | 2.325x | 0.772 | 0.801 | 4.32 |
| 8 | 52.136 | 3.933x | 0.749 | 0.646 | 7.53 |
| 16 | 36.540 | 5.612x | 0.687 | 0.526 | 13.92 |

## K = 64 ranges

| lanes | wall s | speedup vs L=1 | lane CPU occupancy | high-parallel wall fraction | max RSS GiB |
|---:|---:|---:|---:|---:|---:|
| 1 | 205.124 | 1.000x | 0.771 | 0.911 | 1.63 |
| 8 | 50.097 | 4.095x | 0.774 | 0.637 | 7.55 |
| 16 | 37.780 | 5.429x | 0.707 | 0.517 | 13.96 |
| 32 | 32.271 | 6.356x | 0.591 | 0.440 | 26.79 |

Lane occupancy is

```
(local-Wires per-lane CPU + replay per-lane CPU)
/ ((local-Wires scan wall + replay wall) * lanes)
```

It therefore includes per-lane engine construction, I/O waits, and load
imbalance; it is not a whole-process CPU percentage.  The constants are
`lane_prepare_s`, per-lane CPU sums, and all GNU user/system CPU are in
`metrics.tsv`.  GNU process CPU includes the Route team, concat encoders and
children, so dividing it by the range-lane count gives a different metric.

## Route is already parallel, and is the dominant high-lane tail

Representative Route phases:

| run | view s | census s | plan s | encode s | other s | Route wall s | Route CPU s | Route occupancy of 8 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| K=16, L=16 | 0.620 | 0.212 | 0.006 | 12.536 | 0.445 | 13.820 | 94.882 | 0.858 |
| K=64, L=32 | 0.626 | 0.244 | 0.006 | 12.798 | 0.473 | 14.148 | 98.088 | 0.867 |

`fsync_s=0` in all final points; full route breakdown files contain the exact
`other_s` values for every point.  Route construction is one build shared
read-only by all lanes.  Its encode phase uses the eight supplied workers and
runs at about 0.85-0.87 of that team's CPU capacity.  The route remains a
single build, but it is not a single-threaded `index build` stall.

Consequences for range partitioning:

1. **The current range partition is appropriate for lane scans.**  Ranges use
   job order and known row counts, and each `LaneEngine` reads the same
   immutable Route.  Duplicating the Route per range would duplicate global
   postings/dictionary data and would not remove the encode work.
2. **More range lanes do not shorten Route encode.**  At K=16/L=16 Route is
   37.8% of wall; at K=64/L=32 it is 43.8%.  Boundary search is about
   0.24 s and 0.87 s respectively, so Route is by far the larger tail.
3. Reducing the Route tail requires a separate Route-build design: shard the
   global payload encode by band/stripe and join it, cache a reusable Route
   across builds, or pipeline consumers from completed Route shards.  None is
   implemented or claimed here.
4. Increasing the eight-worker Route team might be an experiment, but it is a
   scheduler/thread-width change, not a free property of more ranges.  It was
   not tuned in this phase.

## Other serial tails: measured separately

Representative K=64/L=32 values:

| component | wall/sum s | meaning |
|---|---:|---|
| Route | 14.148 | 12.798 s encode; one shared eight-worker build |
| boundary planning | 0.870 | boundary-local job byte/run search, not corpus expansion |
| local-Wires prefix | 0.0235 | O(K) open-run/sample/sweep composition |
| concat total | 0.848 | canonical payload/directory concatenation |
| concat ingest | 0.684 | serial reader / bitstream append |
| concat drain | 0.0002 | bounded encoder queue drain |
| concat finalize | 0.0778 | final directory/padding |
| concat sample | 0.0767 | sample union/write work |
| concat encoder CPU sum | 0.1049 | four encoder threads, sum not wall |
| fold | 0.817 | m13/m15-related fold tail |
| full container write | 1.117 | m5/m20/m15 plus final public container assembly |
| full compare | 0.183 | verifier only: one read/map of each complete container |
| residual | 0.0205 | wall not assigned to named phases |

`concat_wait_sum_s` is a sum across four workers and is not serial wall time.
The bounded queue high-water was 3-6 blocks.  Concat ingest remains serial,
but byte-at-a-time appending reduced total concat from roughly 2.0 s to
0.84-0.91 s; the encoder CPU itself is only about 0.1 s.  Further concat
work would partition block-range ingest or avoid the remaining bitstream
copy, not add more encoder threads.

The same tail structure at K=16/L=16 is Route 13.820 s, boundary 0.243 s,
prefix 0.002 s, concat 0.840 s, fold 0.807 s, full write 1.370 s, full
compare 0.192 s, residual 0.009 s.  The prefix is no longer a scaling
concern at these K.

## L=16/32 feasibility and expected next point

- **K=16, L=16 is exact and feasible:** 36.540 s, 13.92 GiB max RSS, 5.612x
  over the measured one-lane run.  With K=16 no more than 16 range lanes can
  be populated.
- **K=64, L=32 is exact and feasible:** 32.271 s, 26.79 GiB max RSS,
  6.356x over the measured one-lane run; K=64/L=16 is 37.780 s.  L=32 is
  therefore useful, but its high-parallel wall fraction has fallen to 0.440.
- The measured remaining tail is about 17.3 s (K=16) and 18.0 s (K=64)
  once Route, boundary planning, prefix, concat, fold, full write, comparison,
  and residual are all included.  With today's phase structure this gives
  only about 11-12x speedup even before the diminishing lane occupancy is
  considered.  These are measurements, not a claim of perfect scaling.
- **K=64, L=64 is feasible in principle** because it has 64 ranges, but was
  not run.  Linear extrapolation from L=16/L=32 lane costs suggests roughly
  50-56 GiB RSS and a wall near 26-29 s, with Route becoming more than half
  the wall.  That is an estimate, not a receipt.
- **No 1 GB run was launched or inferred as validation.**  These results
  bound the 100 MB prototype only.  No scheduler/default tuning, public
  command change, public container change, row/run spool, or one-pass-chi
  experiment was included.

## Reproducer

```
BOUNDARY_LOCAL_WIRES=1 BOUNDARY_RANGE_LANES=L BOUNDARY_CONCAT_LANES=4 \
/usr/bin/time -v ./boundary_lab integrate-full \
  /tmp/raw100 /tmp/range-summary-100m/columns \
  /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/map \
  8 1073741824 1073741824 /tmp/out K 10000 \
  /tmp/xsaext/xsa_finish /tmp/xsaext-target/release/xsa /tmp/alt-run-1-2/index
```

The private writer-splitting variant additionally passes boundary `1`
before the writer path to `integrate-full-internal`; the current-source
job-internal rerun is recorded in `../job-internal/`.
