# 10 GB exact production-path boundary-fragment range build

Fresh work dir, packed 10 GB corpus, canonical pin `5f133df3...`.  This is the
first full 10 GB container built through the compiled production
`xsa build --range-native-fragments` path (same one-command architecture as
100 MB and 1 GB), not the earlier lab harness.

## Command / geometry

```
xsa build --pfp /mnt/nvme2n1/erikg/pf-10gb.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  --range-native-internal .../columns --range-native-work WORK \
  --range-native-fragments --range-native-groups 64 \
  --range-native-workers 32 --range-native-expand-lanes 32 \
  --range-native-target 50000000 \
  --range-native-grant 4294967296 --range-native-cap 4294967296 \
  --expected-sha 5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7 \
  --expected-size 7780454408
```

Binary SHA `9c6efe7eb16d2d70f1584e0e7185ed07cac1042c1414000449f354082ee93d34`
(source `8b50fabda89086b3d01ee1bbeb480087d4e5f6241a072e3cc410d3959b8f8283`,
bundle `740ece2b3c88f88560d5d31df33a728465d8d94b58403b76b5b69f1d52c26388`).

## Exact result

- `rc=0`, `RANGE_FRAG_DONE`; size **7,780,454,408 B**, SHA-256
  **5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7**;
  external `cmp_rc=0` against canonical 10 GB container
  `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/onemode-gates-131037/g10/i.sxi2`.
- `SXI2_PASS bytes=7780454408 lite=1 members=10`.
- 64/64 ranges use exact LCP sideband context: every context log has
  `SIDEBAND_TIME` and `text_at_calls=0`; no `rows.*`, `sideband.*`,
  `*.transport`, or `*.runs` files.
- m5 sorted union: raw/distinct 2,676,925,006, duplicates 0, external union
  (gen 32.940 s, merge 3.579 s, peak RSS 15,336,360 KiB).
- m20 365,090,256 B, m15 3,604,040 B, 1,606,585 docs; trailer
  368,694,320 B (balanced fold 64 shards, accumulator 693,236,576 B).
- No row spool: 3,474,883,891 runs and 10,000,000,001 rows from 64 ranges /
  297 jobs; `fresh=61 open=2` boundaries, all production fields matched.

## Timing / memory (contended host, upper bound)

- GNU time wrapper: **46:30.17** (2790.17 s); user 50,852.91 s, sys
  2,373.43 s; average 19.08 cores; occupancy vs L=32 **59.6%**; max RSS
  **166,720,056 KiB (~159 GiB)**.
- Emender G3 shard 0 (16 threads) ran concurrently for most of this window
  and shard 2 for its tail; load average sampled 22–34 on 256 visible vCPUs.
  This is not a quiet-host timing headline.
- Stages (helper wall/user/sys/maxrss):
  - plan: 230.996 s / 3150.65 s / 170.71 s / 26,502,836 KiB; `n=10,000,000,001`,
    `m=318,164,488`, jobs=297, ranges=64, target=50,000,000; Route
    `depth_passes=24`, `max_bucket=49,725,387`, 40,576 buckets; plan SHA
    `d126dae1b9431c369a5151df461166f6048f380df94ee7ca686402015d5e6d5e`.
  - Wires+carries: 1006.555 s (scan 784.091 s, lane_prepare 10.254 s) /
    20,940.73 s / 806.35 s / 161,046,572 KiB.
  - range replay/chi/context: 1232.892 s / 23,193.38 s / 956.29 s /
    166,720,056 KiB.
  - assembly: 202.566 s / 548.85 s / 132.81 s / 15,336,360 KiB.

## Capacity finding (Pile follow-up, not hidden)

The first 10 GB attempt used grant/cap 1 GiB at the same 50M-row target.  It
fits 1 GB because maximum band `d` fits the 1 GiB slot arena there, but at
10 GB `slots` (~22M) is below the largest band `d` (bands are sized by
50M rows, so a dense high-entropy band can approach ~50M descriptors), so
`PlanJobs` entered single-threaded local refinement for deficient band(s)
(`Planner::build` after `PFP_ROWS_FLOOR phase=emit`) and made no plan
progress after 19 min (one core active; helper terminated).  Raising this run
to 4 GiB slots fit all bands (plan 231 s) and produced the exact container
above.

Therefore 10 GB exactness is proven, but the Pile machine still needs bounded
capacity-managed slot/lane allocation (or parallel/slice-based planner
refinement) — 4 GiB × 32 lanes is ~159 GiB RSS, not a Pile budget, and the 1
GiB cliff is an O(corpus) serial tail.  Do not treat this receipt as a
one-day Pile scaling proof.
