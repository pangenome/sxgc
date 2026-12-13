# final10g-current / final10g-final

## Verdict

**Byte PASS. Sustained-parallelism NOT demonstrated; the row stage fails the
new occupancy bar.** This is not one-day timing evidence and must not be
extrapolated to 100 GB or the 1.31 TB Pile.

The final container matched the canonical 10 GB pin exactly:

- bytes: **7,780,454,408**
- SHA-256: `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`
- exit: `0`

`metrics.json` is the structured record; the verbatim build log and
checkpoint journal are beside it. `run.log` SHA-256 is
`a75c3fd7c156e467d08c84a32bc31cbf1c268767ddb8eb366c3df222f3074850`;
the checkpoint-journal SHA-256 is
`3fb73dec7a2d554ae414f5f864def12713eeb229deaa3c8c09c1af1569030399`.

## Identity

The run used the embedded production bundle, not a launcher-selected stale
binary:

- source commit: `f514c28bbce54ac9d32c9376b60ea45e9a82734e`
- source SHA-256: `b9ffbcc35252767b8f9cd8444cde1eef535c68ae513cb83d82f4d420a64f317f`
- bundle: `11806625fe2d216d3e1100eaee4559f9bc0cca1000fa73c24d861f2cc399529c`
- xsa binary SHA-256: `1175450900e7d98b2e9d202e5959fee833c1dc656b649c32a943e43070d49def`
- binary size: 36,920,928 bytes

The later source commit `e176f050` changed the plan document only; the
current private implementation lanes were not merged into this run.

## Stage and occupancy record

The offered lane width was 64 (`-j 64 --shards 64`). **Occupancy means actual
CPU cores divided by the configured width**, not the number of forked jobs.

| Stage | Wall | CPU cores | Configured L | Occupancy / evidence |
|---|---:|---:|---:|---|
| parse | 111.950 s | 30.258 | not journaled | `PFP_CHILD_USAGE cpu_s=3387.386607`; L must be added to future logs |
| vocab (bucket) | 99.245 s | not journaled | unknown | `VOCAB_WRITER buckets reason=nonresident_destination` |
| **rows** | **1763.009 s** | **19.917** | **64** | **31.1%; 71.5% of total wall** |
| summary prepass | 0.021 s | — | 64 ranges | 1,475,072 B summaries + 11,924,568 B carries; `rows_read=0` |
| shard schedule | 147.307 s | not journaled | 64 concurrent children | wall alone does not prove 64 running cores |
| balanced fold (inside schedule) | 30.687 s | not journaled | 63 merges | 693,236,576 B accumulator |
| trailers | 13.396 s | — | — | exact m20/m15 |
| assemble | 86.094 s | not journaled | 64 χ ranges | sorted-fragment external/seeded union |
| **whole** | **2463.92 s** | — | — | max RSS 51,756,692 KiB |

Stage walls are not additive. Some stages overlap or are followed by
unlabelled setup/finalization work.

### Row bottleneck

This is the key result:

- `pfp_rows` CPU-time: **35,113.939897 s**
- elapsed: **1,763.008860 s**
- actual average: **19.917 cores**
- configured width: **64**
- occupancy: **31.1%**

The run therefore did not keep the requested lanes busy; a 64-process
count elsewhere in the build cannot compensate for that fact.

Row-internal counters (wall components overlap with CPU accumulators):

- aligned: 74.295715 s
- count: 3.917368 s
- plan: 0.069289 s
- route: 326.039209 s
- order: 398.995597 s
- expand/pipe: 937.178956 s
- gather CPU: 4,620.080829 s
- sort CPU: 6,043.979463 s
- key comparisons: **75,212,806,943**
- exact-text comparisons: **19,844,101,735**
- waves: 41; tiles: 5,746,443

Thus the removed per-row lookups are not a completed one-day story: exact
comparisons and the serialized row/route/forward machinery still dominate.

## Family checks

- Automatic exact sideband: 10,000,000,001 rows,
  2,347,930,179 payload bytes + 2,048 header bytes.
- Transport: 6,185,738 frames, 2,397,416,083 frame bytes,
  **`row_pass_bytes=0`**.
- Input sideband files: 64 files, 2,347,932,227 bytes total.
- Balanced fold: 64 shards, 63 merges, accumulators bytes/sha recorded in
  `metrics.json`.
- χ union: 64 fragments, 64 ranges, 2,676,925,006 values, no duplicates,
  sorted range workers, 1,294,231,276 bytes.
- Assembly: 3,474,883,891 m1 runs; 99,899,961 m13 entries; 10,860 m13
  repairs; 1,606,585 documents.

## Capacity and contention

Scratch remains **183,276,215,199 apparent bytes (171G `du`)**:

- 64 `rows.*` files: **120,000,000,012 bytes**
- add columns, sidebands, shard scratch, the assembly copy, and the final
  output. The row spool is still a first-order design issue.

Host load snapshots (run was not quiet; wall numbers are upper bounds only):

| UTC | load 1/5/15 | when |
|---|---|---|
| 13:14:46 | 56.46 / 82.17 / 151.36 | during build |
| 13:28:12 | 31.14 / 38.26 / 85.20 | during rows |
| 13:44:07 | 8.79 / 18.63 / 44.28 | after build |

A read-only process-tree profiler was attached. Other host tenants were
active. No second full build was intentionally launched by this lane during
the run, but a complete concurrent-process audit is not claimed.

## Process-tree census (integrated follow-up)

The read-only census in `../parallelism-final10g/README.md` measured the
requested 64-lane view directly, with per-thread CPU, schedstat
runnable-vs-sleep separation, process I/O, faults, and context switches:

- whole build: **17.37 cores average, 27.1% of L=64**. Only **6.7% of the
  directly observed wall** had at least 51.2 cores running; the complete-wall
  figure is a lower bound because parse/rank/vocab and other early/unobserved
  intervals were not credited.
- shard contexts: 39.92 cores (62.4%); shard writers: 30.57 (47.8%);
  assembler: **6.59 (10.3%)**.
- pfp_rows: 19.92 cores (31.1%); its tail schedstat window was 73.48%
  sleep/other and only 0.0045% runnable-but-descheduled, with futex waits
  dominant. Low occupancy is therefore synchronization/serialization, not
  evidence that the host failed to schedule runnable lanes.
- vocab is a single serial process (99.245 s). The assembler's low average is
  two short 64-thread bursts separated by serial work and a roughly 100 s
  one-core output/copy/publish tail.

These figures, the exact interval tables, and their collection/reduction
scripts are committed alongside this receipt. The census does not make a
controlled lane-scaling claim; it exposes where parallel time is lost.

## Decision

Keep this as the current exact 10 GB production-tree checkpoint. Do not ship
it as schedule evidence. The next row/route work must reduce exact
comparisons **and** raise actual occupancy of the configured lanes. The
100 GB launch remains blocked on that evidence.
