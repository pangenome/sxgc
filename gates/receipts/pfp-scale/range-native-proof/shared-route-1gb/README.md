# 1 GB shared-route / zero-boundary-duplication proof

This is the follow-up optimization checkpoint to `../1gb-64/`. It uses the
private `xsa build --pfp --range-native-internal` entry (no runtime Python, no
public `xsa range-native` command). The accepted 100 MB and 1 GB proofs are
unchanged.

## Exact result

| gate | evidence |
|---|---|
| full container | `846,903,896` B, SHA-256 `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` |
| byte comparison | `cmp.txt`: canonical `/tmp/main-direct-rs-1g.BUJ3sK/index`, accepted lab `/tmp/rn1g-work/index`, and accepted compiled `/tmp/rnprod-1g/range-native/index` all match |
| Wires / carries | all 64 Wires and all 63 carries match the accepted proof byte-for-byte |
| plan | `range-plan.bin`, 52,632 B, 278 jobs / 64 groups / 278 segments, SHA `de1121d41da054da242630a90d739a6a1e0dac8d030c9276b80803ca2b3e918d` |
| backend job expansion | Wires: `jobs=278 job_expansions=278`, 1,000,000,665 job-row expansions once plus the sentinel; final mux: `job_expansions=278`, `boundary_jobs=63`; **zero whole-job boundary re-expansion** |
| boundary tiles | 63 jobs / 260,552,288 rows / 3,126,627,456 B in RAM; no boundary job was expanded twice |
| row files | `files.tsv` has no `rows.*`, `sideband.*`, `*.transport`, `*.runs`, postings, scan files, temp files, or wire-scans directory |
| resume/corruption | `../shared-route-tests-1gb/`: plan/Wires/group/journal corrupt, truncated, and missing cases all refused by name; validated resume adopts the exact index |

## Runtime and CPU (matched 4 GiB grant/cap, 16 expansion lanes, 64 context groups)

Source: `stderr` (`RANGE_NATIVE_STAGE`) and `logs/*.stderr`
(`RANGE_NATIVE_SELF`), plus `/usr/bin/time -v` for the whole process.

| phase | wall (s) | child CPU (s) | notes |
|---|---:|---:|---|
| plan | 168.53 | 1,683.55 | one Route; 16 planning lanes; max RSS 52,984,576 KiB |
| Wires | 278.90 | 1,927.11 | one Route; all 278 jobs once; Wires exact |
| carry prepass | 0.05 | 0.02 | summary-only, no row read |
| final mux + contexts/writers | 218.09 | 2,393.62 | exec-mux helper CPU 1,968.04; context/writer/orchestration remainder 425.58 |
| fold | 6.21 | 11.90 | production balanced fold |
| assemble | 12.15 | 56.99 | exact container published after pin verification |
| **total** | **686.60 s** | **6,105.10 s** | wall 11:26.60, average CPU occupancy 889% |

The six stages sum to about 6,072 CPU-s; the remaining ~33 CPU-s is process
setup/input identity. Total wall is 1.59x faster than the accepted 1 GB lab
run (1,095.01 s) and 1.90x faster than the accepted compiled run (1,302.06 s).
Overall CPU is 11.5x lower than that accepted compiled run (70,318.82 s).

### Old per-group phase CPU versus shared route

| phase | accepted per-group CPU (s) | shared-route CPU (s) | reduction |
|---|---:|---:|---:|
| Wires scans | 28,859.83 | 1,927.11 | 15.0x |
| final generator / mux | 28,690.08 | 1,968.04 | 14.6x |
| final contexts + writers | 282.76 + 118.11 | included in final stage remainder | see above |
| **whole run** | **70,318.82** | **6,105.10** | **11.5x** |

The old Wires phase logged 1,260,552,953 job rows for 1,000,000,666 logical
rows (260,552,287 whole-job boundary re-expansions). The new Wires phase
expands 1,000,000,665 job rows once plus the sentinel, and the final mux
expands each backend job once into boundary tiles / owning-group streams.
There is no group-count-scaled boundary re-expansion.

## 100 MB matched-shape comparison

`../shared-route-100m/` uses the same private build-mode shape with 4 groups,
16 expansion lanes, and the same helper/journal implementation:

| phase | 100 MB wall (s) | 100 MB CPU (s) | 1 GB wall (s) | 1 GB CPU (s) |
|---|---:|---:|---:|---:|
| plan | 17.46 | 119.74 | 168.53 | 1,683.55 |
| Wires | 23.18 | 135.53 | 278.90 | 1,927.11 |
| final | 39.06 | 170.06 | 218.09 | 2,393.62 |
| fold | 0.70 | 0.71 | 6.21 | 11.90 |
| assemble | 2.23 | 4.69 | 12.15 | 56.99 |
| **total** | **83.03 s** | **434.00 s** | **686.60 s** | **6,105.10 s** |

The old 100 MB proof has Wires CPU 163.05 s and final generator CPU 182.15 s
(before context/writer), so removing shared-route overhead helps at 100 MB too
(134-139 s Wires, 170 s full final stage). The 1 GB / 100 MB ratios are now
about 8.3x wall and 14.1x CPU for 10x bytes. The remaining superlinear CPU is
the one-time global Route/Planner construction per phase (vocab/postings/
radix geometry), not per-group reconstruction or boundary duplication. It is
the next optimization target; this checkpoint does not claim linear-in-bytes
route construction or a one-day large-corpus result.

## Memory and storage

* max RSS: 52,984,576 KiB (about 50.5 GiB), reported by GNU time; the 16-lane
  helper peaks are about 51 GiB, the mux boundary cache is 3.13 GB;
* boundary tile RAM is in addition to lane arenas and is not a durable spool;
* helper `/proc/self/io` write bytes: plan 1,321,877,504; Wires 1,779,568,640;
  final mux 1,230,901,248. The old per-group Wires and final generators wrote
  49,186,430,976 and 51,860,271,104 block-I/O bytes respectively;
* stage `child_read_512_units`/`child_write_512_units` are preserved in
  `metrics.json`; both units and converted bytes are recorded. mmap fault-ins
  and page-cache effects mean these are not logical cold-read totals.

The lower wall time uses context concurrency 64, which was unsafe in the old
code because each group also built a 1.27 GB route payload. In this design only
three route payloads exist per run, so 64 context/writer pairs can overlap
without the old scratch exhaustion.

## Remaining integration gaps

* Route is built once per phase, not once per run: three route builds remain.
  A serialized cross-phase Route capsule is the next data-structure task.
* The mux boundary cache is in-memory row materialization for the jobs that
  cross group cuts (3.13 GB at 1 GB). It is bounded by backend tiles and is
  never written to disk; a lower-RAM pipelined cache would be preferable.
* Direct raw context lookups are unchanged; streamed sideband is still a
  separate machine-law gap.
* No 10 GB/100 GB/Pile run was launched, and no default was changed.

## Block I/O and load

`metrics.json` records each stage's `getrusage(RUSAGE_CHILDREN)` delta and the
helper's `/proc/self/io` counters. Child rusage block counts are 512-byte units
(converted to bytes in the logs):

| stage | child read bytes | child write bytes |
|---|---:|---:|
| plan | 266,240 | 1,321,881,600 |
| Wires | 249,856 | 1,781,415,936 |
| carry prepass | 0 | 11,317,248 |
| final mux + contexts/writers | 274,432 | 4,171,730,944 |
| fold | 8,192 | 279,605,248 |
| assemble | 28,672 | 3,212,070,912 |

Whole-process GNU time is 499,744 input units and 21,334,856 output units
(10,923,446,272 bytes). The difference from stage sums is launcher/setup and
mmap accounting; these are not logical cold-read counts.

The run was on the shared 256-CPU host while other work was active. Observed
one-minute load average was roughly 8-18 during this proof; CPU occupancy is
reported separately from wall (overall GNU time: 889%).
