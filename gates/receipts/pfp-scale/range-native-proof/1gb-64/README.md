# Range-native 1 GB / 64 groups proof

This is the lab-orchestrated SCALE proof. The same plan/Wires/exec primitives
are also compiled into the private production `xsa range-native` mode (see
`../production-mode.md`); this 1 GB run predates that production wrapper. The
Python driver is test-only.

## Exact result

| gate | evidence |
|---|---|
| input raw | `1,000,000,665` B, SHA-256 `c382daa53d0e66fdc921c32d356961b7e8189ceee0a435bb3b66e06b203ebb61` |
| production columns | parse/vocab/inverse/histogram **all match** the canonical 1 GB journal hashes/sizes and are byte-identical to `/tmp/main-direct-rs-1g.BUJ3sK/scratch/.xsa-pfp-88afe00515761d2a/columns`; see `column-provenance.json` |
| compact plan | `range-plan.bin`, `52,632` B, 278 jobs, 64 groups, 278 segments, SHA `de1121d41da054da242630a90d739a6a1e0dac8d030c9276b80803ca2b3e918d` |
| Wires | 64 files, `23,048` B each, `1,475,072` B total |
| carries | 63 files, `11,175,320` B total |
| full container | `846,903,896` B, SHA-256 `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` |
| byte comparison | `cmp` against the pre-existing canonical `/tmp/main-direct-rs-1g.BUJ3sK/index`: `FULL_1GB_CMP_MATCH_CANONICAL_DIRECT` |
| no row spool | `forbidden_row_spools=[]`; no `rows.*`, `sideband.*`, `*.transport`, or `*.runs` anywhere in the work tree; no leftover `postings` or `scan.bin` |
| execution | 64 groups, 16 concurrent Wires and 16 concurrent final executors; every final group completed, then balanced fold/assemble |

`metrics.json` and the copied `*.time` files are the source of truth for the
resource accounting below. `files.tsv` accounts for all 979 files present at
the final census. The container is left at `/tmp/rn1g-work/index`; only compact
evidence is copied here.

## Rows, CPU, wall, occupancy

The run used `--workers 8 --grant 4294967296 --cap 4294967296
--stage-concurrency 16` with fresh scratch. Host: 256 CPUs / 1 TiB RAM. These
were not isolated, single-tenant timings: 1-minute load average was observed in
the 70-90 range during the busy stages. Wall time and CPU occupancy are
therefore reported separately.

| phase | logical rows | actual row expansion / re-expansion | wall | CPU user+sys | max RSS |
|---|---:|---|---:|---:|---:|
| plan byte scan, 8 lanes | 1,000,000,665 | n rows; transient run-opening bits | 218.68 s | 1,524.54 s | 29,149,964 KiB (aggregate planner) |
| Wires scan, 16 concurrent | 1,000,000,666 | 1,260,552,953 job rows expanded; **260,552,287 re-expanded** boundary rows | 416.82 s | 28,859.83 s aggregate | 5,186,508 KiB/process |
| final generator -> context | 1,000,000,666 generated once | emitted 12,000,000,792 row bytes into the pipe; bounded boundary jobs may be re-expanded, never spooled | 440.33 s (parallel stage) | generator 28,690.08 s; context 282.76 s | generator 5,188,588 KiB; context 993,332 KiB |
| final writer (context echo forwarded) | 1,000,000,666 consumed once | no second expansion | included above | writer 118.11 s | 22,528 KiB |
| summary-only carry prepass | 0 row reads | Wires -> 63 carries | 0.02 s | 0.02 s | 6,144 KiB |
| balanced fold + assemble | 0 row reads | tails -> trailer; fragments -> container | 11.75 s assemble | 52.73 s assemble | 2,276,592 KiB assemble |

Total wall from fresh plan to exact index: **1,095.01 s** (18.25 min).
The known CPU sum is about 59,456 s (16.5 CPU-hours), dominated by re-expanding
the PFP plan for independent groups; it is not a one-day or linear-scaling
claim. The plan's transient per-job opening bitset is about n/8 bytes
(125 MB), not a durable row artifact.

## Storage accounting (and its limits)

`metrics.json` records GNU time `ru_inblock`/`ru_oublock` as 512-byte units
converted to bytes:

| phase aggregate | read bytes | write bytes |
|---|---:|---:|
| plan | 225,280 | 1,009,614,848 |
| Wires scans | 18,903,040 | 49,186,430,976 |
| final generators + contexts + writers | 17,149,952 | 51,860,271,104 |
| summary prepass | 0 | 11,313,152 |
| assemble | 0 | 3,212,070,912 |

These are block-I/O counters, not logical input bytes; mmap fault-ins and
page-cache effects are not equivalent to a cold `read()` traffic measure.
The large writes are transient PFP routing/Marks scratch, not row output.
They do not appear in `files.tsv`: no row-shaped artifact is created, and the
final census contains no `postings`/`scan.bin` files.

## Scaling blocker found and handled

The first 1 GB attempt used `--grant 1073741824 --cap 1073741824` and 64
concurrent Wires. Each route tried to create a roughly 1.27 GB private posting
payload; aggregate filesystem demand exceeded the available scratch and 62
children failed with `raw_rank_view64 refused: short posting write` (ENOSPC,
exit 75). Preserved logs are under `../1gb-64-enospc/`.

The successful run used a 4 GiB route grant/cap and bounded both Wires and
final execution to 16 concurrent groups. This is the scaling issue for larger
inputs: independent executors need bounded routing scratch, and a shared or
streamed route is the next optimization.

## No 10 GB / 100 GB / Pile claim

No larger run was launched. No public default was changed. CPU evidence shows
that independent group re-expansion is large (28.9k CPU-s Wires plus 28.7k
CPU-s final generation at 1 GB), so linear wall-clock scaling must not be
claimed.

## CPU scaling against the fresh 100 MB proof (not a one-day claim)

The fresh 100 MB run (`../fresh-100m/metrics.json`) and this 1 GB run used the
same lab primitives, but 4 groups at 100 MB versus 64 groups at 1 GB and a 4
GiB route grant/cap at 1 GB. CPU totals below are user+sys sums over the
stage's processes, not elapsed time:

| phase | fresh 100 MB CPU (s) | 1 GB CPU (s) | ratio for 10x bytes |
|---|---:|---:|---:|
| plan | 112.06 | 1,524.54 | 13.6x |
| Wires scans | 163.05 | 28,859.83 | 177.0x |
| final generators | 182.15 | 28,690.08 | 157.5x |
| contexts | 35.48 | 282.76 | 8.0x |
| writers | 16.46 | 118.11 | 7.2x |
| assemble | 4.56 | 52.73 | 11.6x |
| **total wall** | **102.57 s** | **1,095.01 s** | **10.7x** |

The non-linear CPU cost is the per-group `Engine`/Route/Planner rebuild and
boundary-job re-expansion: 64 independent consumers pay the full-corpus routing
setup even though each emits roughly 1/64 of the rows. Context construction and
writing scale much more closely with bytes. Until route state is shared or
streamed between groups (or a single-producer plan feeds bounded consumers),
this is a scaling blocker, not evidence for a one-day large-corpus run.
