# Exact spare-`Slot.code` suffix tail (1 GB A/B, 100 MB row hash)

Candidate source commit: `d3b39b7e175aaf0046e6eea5df6b409d372f3514`
Baseline source: `085ee362b21259dba5312eae3e69b7ed7d4da531` (the candidate's parent),
built as a separate `xsa` executable. Both binaries use the same tree otherwise.
This receipt is the checkpoint for the 10 GB lane. No 10 GB run was launched here.

## Mechanism

At the target geometry the packed dictionary position leaves at least 18 bits
above `value_mask` in `Slot.code` (the candidate reports `tail_bits=16`: one
validity bit plus a 16-bit big-endian tail; `pair` and payload sizing are
unchanged). `pack` records bytes 16 and 17 after the 16-byte slot key only for
spans that contain both bytes. A k1/k2 tie compares that exact two-byte prefix
first. Different tails are exact suffix order, not a hash; equal or unavailable
tails still call `cmp_from(known, ...)`. Short spans leave the validity bit
clear and use the full comparator. `unpack` still masks off everything above
`payload`, so row bytes do not depend on the cache bits. The same exact filter
is used by sort and by the range/tile equality-boundary checks.

## Exact row-stream gates (100 MB, `XSA_PFP_SUFFIX_CHECK`)

Canonical raw: `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw`
Retained columns: `/mnt/nvme2n1/erikg/ffin2-gates-wIA5bB/oracle`
Direct `pfp_rows` command: `pfp_rows RAW COLS 2 268435456 200001006`, CPUs 44-47,
`OMP_NUM_THREADS=2`, row stdout hashed as a stream (no row file).

| arm | rows | bytes | row SHA-256 | wall | max RSS KiB |
|---|---:|---:|---|---:|---:|
| parent / existing oracle | 100000504 | 1200006048 | `a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3` | 53.19 s | 368372 |
| candidate, normal | 100000504 | 1200006048 | `a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3` | 49.59 s | 370340 |
| candidate, `XSA_PFP_SUFFIX_CHECK=1` | 100000504 | 1200006048 | `a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3` | 54.05 s | 370372 |

Candidate normal `PFP_ROW_TIME` (the suffix-check arm stayed green):

```
PFP_ROW_TIME ... order_s=20.611256 expand_pipe_s=23.734644 gather_cpu_s=12.256601 sort_cpu_s=21.321830 key_cmp=474663760 text_cmp=76083729 tail_valid_cmp=65815031 tail_diff=15461163 tail_equal=50353868 tail_short=25729861 tail_bits=16 waves=48 tiles=61994
```

Baseline normal had `order_s=23.872248 expand_pipe_s=23.921039 gather_cpu_s=14.103329 sort_cpu_s=24.644394 text_cmp=91544892`.

## Canonical 1 GB container A/B

Raw: `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw`
Map: `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/map`
Both commands: `xsa build --pfp RAW --docs-map MAP -j 64 -m 4G -T FRESH_SCRATCH -o FRESH_INDEX --shards 64 --range-summaries -v`.
The baseline executable was invoked with `--allow-stale-source` because the
checkout intentionally held the candidate; that flag changes only the source
identity gate, and the resulting container hash is the canonical control.
Each arm used fresh scratch/output directories and ran sequentially on the same
host. These are loaded-host numbers, not quiet-window headlines.

| metric | parent | candidate | change |
|---|---:|---:|---:|
| `text_cmp` | 1,103,874,688 | 906,590,387 | **-17.87%** |
| `key_cmp` | 5,033,220,587 | 5,033,220,587 | 0 |
| `order_s` | 34.999491 | 33.533943 | -4.19% |
| `expand_pipe_s` | 59.349983 | 56.528934 | -4.75% |
| `sort_cpu_s` | 442.283464 | 386.874839 | -12.53% |
| `gather_cpu_s` | 557.770561 | 575.997228 | +3.27% |
| `PFP_ROW_TIME route_s` | 40.339836 | 43.564067 | +8.00% (load/noise) |
| `build --pfp: rows` | 143.320 s | 142.382 s | -0.65% |
| whole build wall | 217.46 s | 216.57 s | -0.41% |
| whole build max RSS | 4,918,348 KiB | 4,883,992 KiB | -34,356 KiB |
| container bytes | 846,903,896 | 846,903,896 | identical |
| container SHA-256 | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` | same | **exact** |

Candidate tail accounting: `tail_valid_cmp=629063705`, `tail_diff=197284301`,
`tail_equal=431779404`, `tail_short=474810983`, `tail_bits=16`, `waves=44`,
`tiles=604233`. The 197,284,301 exact tail differences are the 17.87%
removed from the parent's `text_cmp`; both remaining classes call the oracle.
Row/group counts and `PFP_ROWS` counters are otherwise identical.

Load and memory receipts:

```
parent:    load_before=95.46,84.79,75.94  load_after=91.34,95.12,82.38
candidate: load_before=101.08,83.57,78.26 load_after=65.61,85.53,81.10
parent:    wall=217.46 user=5112.48 system=269.95 maxrss_KiB=4918348
candidate: wall=216.57 user=5357.85 system=274.10 maxrss_KiB=4883992
```

The row-stage win is real but small at 1 GB under this load; `gather_cpu_s`
rises because the two tail bytes are fetched while packing. The exact operation
reduction and byte-identical container are the robust result. The candidate is
ready for the single reviewed 10 GB confirmation, where the 19.8B text-compare
target is much larger relative to the per-descriptor tail fetch.

## Key log lines

```
PARENT
PFP_ROW_TIME aligned_s=5.401747 count_s=0.455289 plan_s=0.053905 route_s=40.339836 order_s=34.999491 expand_pipe_s=59.349983 gather_cpu_s=557.770561 sort_cpu_s=442.283464 key_cmp=5033220587 text_cmp=1103874688 waves=44 tiles=604233
build --pfp: rows 143.320s
BUILD_DONE container=5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b

CANDIDATE
PFP_ROW_TIME aligned_s=5.727446 count_s=0.493437 plan_s=0.059855 route_s=43.564067 order_s=33.533943 expand_pipe_s=56.528934 gather_cpu_s=575.997228 sort_cpu_s=386.874839 key_cmp=5033220587 text_cmp=906590387 tail_valid_cmp=629063705 tail_diff=197284301 tail_equal=431779404 tail_short=474810983 tail_bits=16 waves=44 tiles=604233
build --pfp: rows 142.382s
BUILD_DONE container=5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b
```
