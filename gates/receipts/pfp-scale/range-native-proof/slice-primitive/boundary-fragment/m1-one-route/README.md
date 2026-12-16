# M1: one Route build per production range-native build

Base: main `b0a1c81a`.  Fresh worktrees only; no merge to main.

## Change

The production hidden executor previously spawned `range_fragment
plan-native`, `wires-native` and `run-native` as three helper processes; each
constructed `rn::Engine` and rebuilt Route.  The coordinator now starts one
long-lived compiled helper session (same `range_fragment run-native` argv,
`XSA_RANGE_FRAGMENT_SESSION=1`) whose single Engine/View/Route/postings state
serves `plan`, `wires` and `run <ids>`.  The Rust coordinator keeps journal
ownership and artifact verification: it sends each command only after the
previous stage's journal record is durable, reports/records completion from the
helper's `RANGE_FRAG_STAGE` stdout line, and still refuses every corrupted,
truncated or missing journaled artifact before starting a session.  There is
no second public command, no lower-level `xsa build` change, no cross-process
Route serialization (View scratch mappings and the posting payload are not
persisted), and no new corpus-proportional anonymous memory.  The session logs
`RANGE_FRAG_ROUTE_BUILD builds=1 wall_s=... cpu_s=... maxrss_kib=...`.

Also fixed a latent `SidePump` construction race exposed by holding one process
across stages: its thread was started in the member initializer before `mu`,
`cv`, `q`, `done` and `err` were constructed.  Reused heap memory from the plan
stage could leave non-zero bytes in the mutex/cv, producing either the glibc
`__pthread_tpp_change_priority` assertion (SIGABRT) or a parked range with its
writer/context blocked in `pipe_read`.  `th` is now declared last and started
in the constructor body after all state is initialized.  Tests now carry
explicit command timeouts (`--timeout`, `--resume-timeout`).

## Validation

### 100 MB exact production gate (`range_fragment.py`, 16 groups / 16 lanes)

`python3 xsa/tests/range_fragment.py xsa/target/release/xsa --groups 16
--workers 16 --lanes 16 --timeout 300 --resume-timeout 180 --evidence ...`

- `rc=0`, `PASS range-fragment journal`: index SHA
  `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`,
  91,598,584 B.
- 28 refusal checks (`plan`/`Wires`/carries/ranges/fragments/groups/trailer/
  index/journal) all refused by name; validated resume rewrote no artifact and
  did not run the producer session (`stages.stderr` unchanged).
- One Route build asserted in `logs/stages.stderr`
  (`RANGE_FRAG_ROUTE_BUILD builds=1`); `PFP_PAYLOAD path=` count 1 vs 3 in the
  baseline run.
- 16/16 context logs have `SIDEBAND_TIME` and `text_at_calls=0`; no
  `rows.*`, `sideband.*`, `*.transport`, or `*.runs` files.
- `range_fragment_cancel.py --timeout 120`: pass (`killed_helper` terminated
  `xsa`, `xsa_rc=1`, 4 contexts/writers seen, no survivors).

### 100 MB paired timing (same host, same inputs, load 10.13 / 11.51)

| | baseline (3 Route builds) | modified (1 Route build) |
|---|---:|---:|
| wall | 35.33 s | 29.21 s (-6.12 s, -17.3%) |
| user CPU | 307.08 s | 267.01 s (-40.07 s) |
| sys CPU | 55.96 s | 43.81 s (-12.15 s) |
| max RSS | 16,039,340 KiB | 16,056,284 KiB (+0.11%) |
| helper process walls | 2.999 + 12.463 + 15.752 = 31.214 s | 25.179 s |
| Route build (exact line) | plan-stage upper bound 2.999 s / 24.13 CPU-s | 2.697 s / 20.35 CPU-s, builds=1 |

### 1 GB exact production gate (64 groups / 8 workers / 16 lanes)

Command per `production/1g.time.log`, fresh work dir, pin
`5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`
(846,903,896 B), map covering the 1 GB text.

- `rc=0`, `RANGE_FRAG_DONE`; SHA/size exact.
- 64/64 contexts have `SIDEBAND_TIME` and `text_at_calls=0`; no
  `rows.*`, `sideband.*`, `*.transport`, or `*.runs` files.
- `PFP_PAYLOAD path=` count 1 vs 3 baseline; `RANGE_FRAG_ROUTE_BUILD builds=1
  wall_s=38.542753 cpu_s=193.704693`.

| | baseline same-host (3 Route builds) | modified (1 Route build) |
|---|---:|---:|
| wall | 6:40.93 (400.93 s) | 5:33.63 (333.63 s, -67.30 s, -16.8%) |
| user CPU | 4046.23 s | 3726.47 s (-319.76 s) |
| sys CPU | 136.66 s | 133.29 s |
| max RSS | 20,627,496 KiB | 20,605,428 KiB (-0.11%) |
| helper process walls | 45.952 + 150.177 + 167.681 = 363.810 s | 297.894 s |
| Route build only | baseline plan-only helper 48.214 s / 345.59 CPU-s (includes plan boundary) | 38.543 s / 193.70 CPU-s |

Baseline `production/1g.time.log` receipt on its original host was 6:23.41
(384 s); the same-host baseline above is the fair paired measurement.

### Normal `XSA_BUILD_RANGE_FRAGMENTS=1` path (regression)

Fresh scratch 100 MB one-command build with 16 groups / 16 lanes, target
1,000,000, grant 1 GiB: `rc=0`, wall 33.58 s, 273.40 user / 41.76 sys CPU,
max RSS 16,152,104 KiB, index SHA
`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`
(91,598,584 B), no `rows.*` files, single `RANGE_FRAG_ROUTE_BUILD builds=1`
line in the scratch range-fragment session log.

### Occupancy / concurrency

All paired timings were sequential (no other build of ours running; host load
averages recorded in the `*.uptime.log` files; 31 shared host users were
present).  Four concurrent fresh 100 MB builds were also run after the
`SidePump` fix: all 4 returned exact pins in 33.4 s total (load 10.86).

## Memory

No corpus-proportional anonymous RAM was added.  One Engine (View/Route/pages
metadata) is retained across the three stages instead of being rebuilt per
stage; this is the same bounded state a single stage already held.  Per-lane
arenas/Marks and per-range encoders/sideband queues are unchanged and bounded
by `lanes`/`groups`.  On 10 GB the single disjoint posting payload (an
unlinked scratch fd, ~12 GB) is now retained across stages rather than written
and unlinked three times, so peak scratch extent is unchanged and disk writes
fall.  One-route process max RSS at 100 MB and 1 GB is equal to baseline within
0.11%.

## Independent 10 GB confirmation (post-merge main)

Fresh scratch `/tmp/xsa-frag-10g-m1`, binary built from merged main source
(`RANGE_FRAG_ROUTE_BUILD builds=1 wall_s=246.481147 cpu_s=3472.146272
maxrss_kib=26497016`; one `PFP_PAYLOAD path=`), same geometry (64 groups,
32 workers, 32 lanes, target 50M, grant/cap 4 GiB), run concurrently with M2
worker development builds (load before 9.36/11.88/15.76, after
12.58/19.42/25.22). Exact pin `5f133df3...`, 7,780,454,408 B, `cmp_rc=0`;
64/64 contexts `text_at_calls=0`; no rows/sideband/transport/runs files.
GNU time wall **41:57.56** (2517.56 s) vs baseline receipt 46:30.17
(2790.17 s), **-272.61 s (-9.8%)**; user 49,165.59 s vs 50,852.91 s; max RSS
166,397,800 KiB vs 166,720,056 KiB. Combined session helper wall 2193.585 s
(route 246.48 s once); assembly 212.244 s.
