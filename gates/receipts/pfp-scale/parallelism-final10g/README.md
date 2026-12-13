# final10g-final CPU / I/O / lane census

**This is a measurement-only census, not a performance claim.**  No build was
launched, no product source was changed, and the build was never signalled.
The parent reports `TENG_FINAL_RC=0`; the log records 2,463.92 s wall, a
7,780,454,408-byte index, and SHA-256
`5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`.
SHA verification was completed by the parent; see the independently
checked output, identity, stage, and scratch record in
[`../final10g-current/README.md`](../final10g-current/README.md).

The build was `xsa build ... -j 64 -m 40G --shards 64 --range-summaries -v`.
The complete log is frozen in `build-run.log.gz`.  Raw counters, not load
average, drive all CPU numbers below.

## Headline answer

* **Whole build:** 42,797.83 CPU-s / 2,463.99 s = **17.37 cores**, or
  **27.1% of the nominal 64 lanes**.  The interval-rate high-parallel test
  (actual CPU rate >= 0.8 L = 51.2 cores) was true for **89.02 s of 1,334.81
  observed seconds (6.7%)**.  Dividing those observed high-parallel seconds by
  the full build wall gives a **3.61% lower bound**; unobserved time is not
  credited.  Peak interval rate was 129.01 cores and peak R-state count was
  132 during the shard phase.  The nominal `-j 64` is not a cap on the two
  independent 64-process shard stages.
* **Most sustained high parallelism:** `shard_context`, 64 one-thread children:
  **39.92 cores average (62.4% occupancy)** and **59.3% high-parallel observed
  wall**.  `shard_writer`, also 64 one-thread children, averaged 30.57 cores
  (47.8%) and was high-parallel for 30.4% of observed wall.
* **Parser:** wait4 reports 30.258 cores (47.3% of L=64), but its high-parallel
  fraction is not recoverable because it predated direct sampling.
* **pfp_rows:** 19.92 cores average (31.1% occupancy).  It reaches 64 lanes in
  bursts (peak interval 64.86 cores; peak 64 R-state and 66 CPU-active threads),
  but was >=51.2 cores for only **5.3% of its observed window**.  Its 64
  forwarder threads are support threads, not 64 additional compute lanes.
* **Serial/synchronization-bound intervals dominate.**  The measured wait-state
  census finds almost no runnable-but-descheduled time.  pfp_rows instead sleeps
  on futex/barriers/pipe waits; the shard setup gaps are single-process xsa
  work; the assembler alternates 64-thread bursts with long serial copy/write
  intervals.

## Lane table

`L` is the stage's configured/requested lanes, not a fixed host cap.
`avg cores = CPU_time/wall`; `occupancy = avg cores/L`; high-parallel means the
0.5 s interval CPU-time rate is at least `0.8 L`.  Peak interval cores is a
0.5 s average of utime+stime deltas.  R is the instantaneous
runnable-or-running state and is reported separately.

| stage | L | wall s | CPU s | avg cores | occupancy avg/L | peak interval cores | peak runnable threads | high fraction observed | high fraction full wall (lower bound) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| WHOLE BUILD | 64 | 2463.99 | 42797.83 | 17.37 | 27.1% | 129.01 | 132 | 6.7% | 3.6% |
| pfp_parse | 64 | 111.95 | 3387.39 | 30.26 | 47.3% | N/A | N/A | N/A | N/A |
| rank_lift_id_parse | 64 | 1.94 | N/A | N/A | N/A | N/A | N/A | N/A | N/A |
| rank_lift | 64 | 6.03 | N/A | N/A | N/A | N/A | N/A | N/A | N/A |
| vocab | 1 | 99.25 | N/A | N/A | N/A | N/A | N/A | N/A | N/A |
| pfp_rows | 64 | 1762.85 | 35113.50 | 19.92 | 31.1% | 64.86 | 64 | 5.3% | 3.1% |
| summary_prepass | 1 | 0.02 | N/A | N/A | N/A | N/A | N/A | N/A | N/A |
| shard_context | 64 | 45.92 | 1833.44 | 39.92 | 62.4% | 64.05 | 64 | 59.3% | 58.8% |
| shard_writer | 64 | 34.92 | 1067.43 | 30.57 | 47.8% | 64.33 | 64 | 30.4% | 30.1% |
| assembler | 64 | 86.18 | 567.95 | 6.59 | 10.3% | 64.35 | 64 | 6.4% | 6.4% |

Notes on the table:

* `N/A` is a gap, not zero.  Parse/rank/vocab and the 122.72 s between the two
  sampling windows predate or escape direct sampling.  The full-wall lower
  bound assigns no credit to those gaps; only the observed fraction uses the
  polled windows.
* pfp_parse CPU/wall is the `PFP_CHILD_USAGE` wait4 cross-check, the only CPU
  evidence available for that early stage.  Rank/vocab CPU is not allocated
  from residual child counters.
* pfp_rows direct counters are 35,113.50 CPU-s / 1,762.845 s.  The independent
  wait4 line is 35,113.939897 CPU-s / 1,763.008860 s (19.917 cores), a 0.44
  CPU-s / 0.16 s sampling-edge difference.
* `rank_lift` has `HEAD requested=64 team=64`; `pfp_rows` has
  `PFP_ROW_MARKS lanes=64` and order waves with `lanes=64`.  Parser's actual
  OpenMP active count can be smaller in individual loops.
* `summary_prepass` was 0.021 s, shorter than the poll interval, so only its
  log wall is known.  It is one serial `xsa_finish --summary-prepass` process.
* Each shard child is one serial process.  The log says
  `SHARD_PROCESSES concurrency=64`, hence L=64 for each of the context and
  writer populations.  The writer command lines include the shard path; the
  context shard index is in an environment variable that was not captured, so
  context processes are mapped to the stage, not to individual shard numbers.
* Assembler has no worker-count CLI argument.  L=64 is inferred from
  `XSA_ASSEMBLE groups=64` and the two 64-thread bursts observed in
  `/proc/<pid>/task` (plus the main thread).
* Whole-build CPU comes from xsa's final self + waited-child counters and any
  still-live child self counters, avoiding double counting.  The direct wall
  2,463.992 s agrees with `/usr/bin/time WALL 2463.92 s` within the polling
  edge.

The machine-readable version is `receipt-summary.json`; the combined table is
also in `stage-lane-table.md`.

## Exact serial and low-parallel gaps

There are 31 whole-build intervals below 51.2 cores in the two polling windows
(27 main + 4 continuation).  Every interval is in
`low-parallel-intervals.tsv`; all high intervals are in
`high-parallel-intervals.tsv`.  The largest low-parallel intervals include:

| interval (UTC) | wall s | avg cores | interpretation |
|---|---:|---:|---|
| 13:35:38.833-13:37:10.854 | 92.02 | 7.96 | tail of pfp_rows plus xsa follow-up |
| 13:19:34.599-13:20:55.120 | 80.52 | 10.94 | pfp_rows order/expand, mostly sleeping workers |
| 13:40:23.091-13:41:36.607 | 73.52 | 3.74 | shard tail, fold/trailer, assembler preamble |
| 13:23:09.651-13:24:16.167 | 66.52 | 18.43 | pfp_rows low-occupancy interval |
| 13:41:49.110-13:43:29.132 | 100.02 | 1.17 | serial assembler output/copy/publish tail |
| 13:39:14.077-13:39:54.585 | 40.51 | 1.00 | shard pre-spawn setup |
| 13:41:39.608-13:41:46.610 | 7.00 | 19.38 | between the assembler's two 64-thread bursts |

The stage-boundary gaps are independently bracketed by kernel start times and
last-seen polls:

| serial interval | UTC | wall s | evidence |
|---|---|---:|---|
| post-vocab to pfp_rows spawn | 13:06:03.805-13:07:08.500 | 64.695 | log phase walls + pfp_rows kernel start; setup/hash CPU not separable |
| pfp_rows exit to inferred shard scheduler timer | 13:36:31.345-13:38:13.158 | 101.813 | xsa single-process setup before summary_band_driver |
| shard pre-spawn input/journal setup | 13:38:13.158-13:39:54.170 | 101.012 | common scheduler timer minus direct child envelope |
| last shard child exit to assembler spawn | 13:40:40.095-13:41:25.440 | 45.345 | fold/trailer/package work |
| assembler exit to build exit | 13:42:51.623-13:43:28.560 | 36.937 | assembler last-seen + `/usr/bin/time WALL` |

The 101.012 s pre-spawn value needs care: `build --pfp: shard N context
<wall>` is timed from the common scheduler timer, not from the child's exec.
Its maximum is 146.937 s.  The direct child lifetime envelope is 45.925 s.
The difference is the pre-spawn hash/journal setup.  Treating the log's
146.937 s as a child runtime would double-count that serial setup.

Within pfp_rows, `PFP_ROW_TIME` and the wave lines expose another exact serial
budget:

| pfp_rows component | wall s | CPU evidence / classification |
|---|---:|---|
| aligned/view build | 74.295715 | no separable direct CPU series |
| count/census | 3.917368 | no separable direct CPU series |
| plan | 0.069289 | serial planning |
| route encode | 326.039209 | no separable direct CPU series; random-access/route setup |
| order/sort | 398.995597 | gather 4,620.080829 + sort 6,043.979463 = 10,664.060292 CPU-s: **26.73 cores, 41.8% of L=64** |
| expand/forward/cat | 937.178956 | 64 OMP lanes plus 64 forwarders; a single ordered cat and pipe/mutex handoffs serialize output |
| -- of which wave bodies | 711.620508 | sum of 41 `PFP_ORDER_WAVE wave_wall` values |
| -- outside wave bodies | 225.558448 | tile planning/between-wave/other stream overhead, not a separate sideband timer |
| -- cat ownership wait | 0.383198 total, 0.016060 max | `cat_wait`; small, not the main bottleneck |
| other/startup residual | 22.512726 | total wait4 wall minus the above phase timers |

Attribution limits for this table are important: `order_s` and
`expand_pipe_s` are producer wall intervals, while gather/sort are CPU-time
counters.  A process-wide CPU delta cannot be split exactly into route versus
expand.  There is no sideband-write wall timer.  Sideband work is inside the
forwarders: 64 files, 2,347,930,179 payload bytes + 2,048 header bytes,
6,185,738 frames, 2,397,416,083 frame bytes, and `row_pass_bytes=0`.  The
0.383 s `cat_wait` is only the slice-ownership wait, not all mutex/pipe stalls.

## I/O, faults, and context switches

`read_bytes`/`write_bytes` are the closest per-process block-layer counters.
`rchar`/`wchar` include page cache, mmap, and pipes, and are **not additive
across processes**.  A major fault is not a disk-byte counter.  Bytes below are
GiB; exact byte counters remain in the JSON.

| stage | rchar | wchar | read_bytes | write_bytes | minflt | majflt | interpretation |
|---|---:|---:|---:|---:|---:|---:|---|
| pfp_rows | 179.692 | 262.890 | 1.179 | 178.425 | 96,008,287 | 2,427,027 | random mmap/fault and write heavy; only 1.179 GiB attributed block reads |
| shard_context (64) | 21.233 | 20.843 | 0 | 4 KiB | 1,749,858 | 0 | reads from cache/pipe; no block-read bytes |
| shard_writer (64) | 95.034 | 18.120 | 0 | 18.120 | 1,000,361 | 0 | cache reads and block-attributed writes, not disk-read bound |
| assembler | 49.406 | 28.085 | 4 KiB | 28.085 | 6,181,600 | 0 | writes via page cache; two parallel compute bursts separated by serial output work |

Additional I/O facts:

* pfp_rows cancelled write bytes are 0.885 GiB; assembler cancelled writes are
  0.237 GiB.  `write_bytes` can be writeback attributed after the writer ends;
  it is not proof of NAND traffic at that instant.
* pfp_rows major faults are about 9.26 GiB if each is costed as a 4 KiB page,
  but that conversion is only scale intuition: mmap readahead/reclaim/refault
  semantics and the 1.179 GiB `read_bytes` disagree.  Minor faults were
  96,008,287.  During the supplemental tail window there were no D-state
  pfp_rows snapshots, so this is not evidence of a continuously disk-blocked
  tail.
* Parser's pre-census log reports `PFP_GATHER pages_touched=2,440,047
  page_faults_maj=3,449,115` and 35,681,910,784 logical bytes written.  These
  are log counters, not a substitute for per-process `read_bytes`.
* Vocab is the serial bucket writer: 9,951,695,872 source bytes, 2,429,614
  source pages, 5,627,345,352 request-spool bytes, 14,756,635,456 payload-spool
  bytes, and a 12,880,853,680-byte output.  Its source gathers are random;
  the bucket path avoids the old corpus-sized random destination scatter.
* `shard_context` main-thread context switches: 1,408,994 voluntary and
  195,766 involuntary; `shard_writer`: 4,305 and 8,820.  These are
  single-threaded processes, so leader status is process-wide.  pfp_rows is
  1,772 / 64,207 for its leader only.  Status deltas are recomputed from the
  raw per-sample status values.

Host-wide `/proc/diskstats` and `/proc/stat` were also sampled.  In the main
window host iowait averaged 0.068 cores (max 1.320), nvme2n1 utilization
averaged 11.9% (with 100% bursts), and non-build CPU averaged an estimated
9.30 cores.  In the continuation those figures were 0.158 iowait cores, 7.95%
 mean disk utilization, and 2.35 non-build cores.  Load1 fell from 39.10 to
17.25 in the main window, then varied 8.79-46.52 in the continuation.  Other
exploratory workers were present; wall time is therefore not an isolated
performance measurement, and load average was never used as CPU occupancy.

## Runnable wait versus sleeping/I/O wait

A supplemental `/proc/<pid>/task/<tid>/schedstat` sampler ran at 0.5 s from
13:32:12 to 13:43:29.  `wait_sum` is runnable-but-descheduled time.  Sleep/other
is thread wall minus schedstat run time and wait time.  Zombie intervals are
excluded because their schedstat freezes before reaping.  schedstat running
time agrees with utime+stime within 0.04% for every stage below.

| stage | matched thread-s | running | runnable wait | sleep/other | D-state snapshots | dominant end-wchan residual |
|---|---:|---:|---:|---:|---:|---|
| pfp_rows (tail only) | 18,251.10 | 26.544% | 0.0045% (0.824 s; avg 0.003 threads) | 73.476% | 0 | futex 11,287.53 s; pipe 119.80 s; poll 46.47 s |
| shard_context | 1,855.44 | 97.000% | 0.487% (9.040 s) | 3.146% | 0 | mostly running/unattributed; pipe 1.116 s |
| shard_writer | 1,052.76 | 99.229% | 0.334% (3.512 s) | 1.784% | 1.50 s | rq_qos_wait 0.028 s |
| assembler | 531.63 | 97.317% | 0.009% (0.047 s) | 3.282% | 1.50 s | futex 12.543 s; rq_qos_wait 0.855 s |

Thus low occupancy is **not** explained by CPU runqueue starvation.  In the
pfp_rows tail, 73.48% of matched thread time is sleep/other and the end-wchan
residual is overwhelmingly futex.  That is barrier/condition-variable/pipe
serialization.  The shard stages are mostly running when their process is
alive; their shortfall is process tails and serial stage boundaries.  The
assembler's low average is two short 64-thread bursts separated by serial work,
not 64 threads waiting for CPU.

The wchan class is end-of-interval attribution, not exact per-syscall time.
`running_at_sample_or_unattributed` residual is deliberately not called I/O.
`rq_qos_wait` is block-I/O-related and is small.  D-state snapshots are shown
separately; sleeping (S) alone is not treated as disk I/O.

## Per-thread census

* pfp_rows has 202 observed TIDs in `thread-cpu.tsv`.  The 64 persistent
  compute threads account for 34,340.29 CPU-s (97.75% of process CPU).
  All observed TID cumulative values sum to 34,963.34 CPU-s, 150.16 s
  (0.43%) below the authoritative process stat because short-lived threads can
  exit between polls.  The busiest TID is the main thread at 872.30 CPU-s;
  median TID CPU is 7.12 s, reflecting short-lived forwarders.
* Each shard context/writer has one thread, so its process CPU is also its
  thread CPU.  Exact per-process and per-thread values are in
  `continuation/process-summary.tsv` and `continuation/thread-cpu.tsv`.
* Assembler has the main TID plus two distinct 64-thread worker bursts (129
  observed TIDs), with at most 64 concurrent CPU-active threads in the polls.

## Lane scaling: what is and is not established

This lane ran one L=64 build and did not vary L, so it makes **no controlled
wall(L) scaling claim**.  A same-corpus historical pair with the same
`source_sha256=0499f5f2...` and bundle `1e579778...` does show why average
occupancy and wall must both be reported.  These are not the final10g source,
were not run here, and have no high-parallel time series:

| 1 GB historical stage | L | wall s | avg cores | note |
|---|---:|---:|---:|---|
| pfp_parse | 64 | 3.903497 | 30.000 | `balanced-heap-1g/k64-heap.log` |
| pfp_parse | 128 | 4.280118 | 57.558 | `balanced-heap-1g/k128-heap.log`; 1.92x CPU, no wall improvement |
| rank P1 | 64 | 0.534 | N/A | same pair |
| rank P1 | 128 | 0.560 | N/A | same pair |
| pfp_rows | 64 | 117.985808 | 28.258 | K=64 also changes forwarder/band count |
| pfp_rows | 128 | 114.849436 | 51.557 | 1.82x CPU for 2.7% less wall; K=128 confounds pure-L scaling |

The honest scaling statement is therefore limited: doubling configured lanes
can nearly double CPU occupancy while wall barely moves.  Estimating a clean
wall(L) curve requires a separate controlled sweep, which this measurement
lane deliberately did not run.

## Samplers, scripts, and reproduction

All counters were read-only.  The main sampler records process/thread
utime/stime, R/S/D states, process I/O/faults/status, host CPU/disk/pressure,
and selected log markers.  A separate schedstat sampler records run_time,
wait_time, and wchan.  Raw per-thread rows are gzip JSONL and capped; aggregate
JSON is also retained.

```bash
# Main window (13:19:11-13:37:11 UTC)
python3 sampler.py --root 443495 --outdir . \
  --log /mnt/nvme2n1/erikg/ladder/final10g-final/run.log \
  --device nvme2n1 --interval 0.5 --duration 1080 \
  --max-raw-thread-rows 260000

# Supplemental schedstat/wchan window (13:32:12-13:43:29 UTC)
python3 sched_sampler.py --root 443495 --outdir . \
  --interval 0.5 --duration 900

# Continuation for shard children and assembler (13:39:14-13:43:29 UTC)
python3 sampler.py --root 443495 --outdir continuation \
  --log /mnt/nvme2n1/erikg/ladder/final10g-final/run.log \
  --device nvme2n1 --interval 0.5 --duration 420 \
  --max-raw-thread-rows 260000

# Deterministic reduction from the frozen traces/log
LOG=/mnt/nvme2n1/erikg/ladder/final10g-final/run.log
python3 analyze.py . --log "$LOG"
python3 lane_report.py . --log "$LOG"
python3 analyze.py continuation --log "$LOG"
python3 lane_report.py continuation --log "$LOG"
python3 finalize_census.py
```

Main polling produced 2,160 samples, continuation 511, and schedstat 1,354.
Main raw thread rows are 197,419 of a 260,000 cap; continuation wrote 12,981.
The main sampler itself was observed at about 0.17 CPU cores during the run
(under 0.1% of the 256-CPU host), so polling overhead is small but included in
non-build contention.

### Limits

* Linux `R` means runnable-or-running, not proof of execution at the instant.
  A CPU-active thread had a positive utime/stime delta in that 0.5 s interval.
  Interval peaks are 0.5 s averages, not instantaneous maxima.
* Whole-build high fraction has two unobserved regions: the pre-13:19:11
  parse/rank/vocab interval and the 122.72 s gap between the two main polling
  windows.  Full-wall values are lower bounds with no credit assigned there.
* Early parse P1/rank/vocab CPU is not separable from the xsa/wait4 aggregate.
  Parse's wait4 line is shown explicitly as a cross-check, not generalized to
  the other stages.
* Processes and threads shorter than a poll can be missed.  Process utime/stime
  is authoritative; the observed TID sum is 0.43% low for pfp_rows.  Context
  switch status for pfp_rows is leader-only; the one-thread shard children are
  process-wide.
* Page cache means `read_bytes=0` is not proof that no storage was involved
  historically.  `read_bytes`/`write_bytes`, rchar/wchar, and major faults
  answer different questions and must not be equated.  Whole-device diskstats
  include other tenants and are not assigned to this build.
* The final xsa process disappeared between stat and io reads on the last poll;
  its last cumulative CPU is valid, but the zeroed final io sample is not used.
  An earlier xsa cumulative io snapshot is retained in the main analysis and
  is not assigned to pipeline stages.
* The pfp_rows schedstat window covers only its last 259 s.  The shard and
  assembler windows cover their short process lifetimes.  Sleep/other is a
  residual and includes transitions; end-wchan attribution is approximate.

## File guide

* `receipt-summary.json` - final combined build/stage/timeline/wait-state data.
* `stage-lane-table.md`, `low-parallel-intervals.tsv`,
  `high-parallel-intervals.tsv` - lane and exact interval tables.
* `build-run.log.gz` - complete build log, including final markers.
* `summary.json`, `timeseries.json`, `raw-trace.jsonl.gz` - main census.
* `continuation/summary.json`, `continuation/timeseries.json`,
  `continuation/raw-trace.jsonl.gz` - shard/assembler census.
* `sched-trace.jsonl.gz`, `sched-analysis-combined.json` - schedstat/wchan raw
  trace and reduced wait-state census.
* `process-summary.tsv`, `thread-cpu.tsv`, and the continuation equivalents -
  exact per-process/per-thread CPU, state, I/O, and faults.
* `analysis.json`, `lane-analysis.json`, and continuation equivalents - the
  deterministic reducer outputs used to build the tables.
* `sampler.py`, `sched_sampler.py`, `analyze.py`, `lane_report.py`,
  `finalize_census.py` - exact scripts used for collection/reduction.
