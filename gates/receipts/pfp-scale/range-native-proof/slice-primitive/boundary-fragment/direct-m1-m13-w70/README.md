# W70 — direct final m13 24-byte staging + bounded m1 final-block streaming (W53 S3 sequel)

Base: main `2421daf3`. Isolated worktree, one writer, no push/merge. No
Emender/Tier-2/Architecture-B edits. No new product gate, flag, environment
switch or alternate builder; the default single build is the only path. No
10 GB / 100 GB run. W69 full-100 GB ran concurrently throughout; every run was
`taskset -c 32-63` limited and the recorded host load is in `metrics/timing.tsv`
and `logs/load-*.txt`, so wall/CPU deltas are directional, not quiet-window
headlines.

This is the highest-value exact bounded slice of W53 S3 that fits one lane.
It contains two exact changes:

1. **m13 final-format 24-byte staging per code (S3, W63 remaining seam 1).**
   Fragment v3 replaces the 32-byte `(run, cum, occ, code)` m13 records with the
   final member entry `(cum, run, stride)` (24 B), staged in at most 256
   per-code append streams. A per-code stride is patched when the next sample of
   the same code is appended; the last entry of a range keeps stride 0 for
   assembly to patch at the next same-code occurrence (from the next fragment's
   `first_occ`, or the processed `code_runs[c]` total for the final occurrence).
   A fixed 6,144-byte per-fragment staging directory (`count[256]`,
   `first_occ[256]`, `last_occ[256]`) replaces the fragment's flat 32-byte m13
   array and is the only added fragment metadata. Fragment v2 files are refused
   by version. Assembly validates every staged entry, reconstructs the global
   occurrence/run order, gaps, l2 pairs at global `PF_RUNDIR_L2` boundaries and
   code totals exactly as before, then streams each `(fragment, code)` chunk
   straight into the final m13 member, patching only the chunk's last stride.
   The final m13 bytes, order, per-code offsets, l2 pairs and member CRC are
   byte-identical to the 32-byte path.
2. **Bounded exact prototype of direct final m1 block streaming (S3, W63
   remaining seam 1).** In `write_full_container`, a complete canonical
   1,024-run block that lies wholly inside one range fragment
   (`first_run % 1024 == 0`, `run_count == 1024`) is already in final padded
   payload form: it is copied directly into the ordered m1 sink without
   bit-concatenation or `Blocks::encode_block` re-encode. Only boundary seam
   blocks (at most one per range boundary, plus the final partial block) stay on
   the bounded `StreamingBlockPool` append-bits path. `BOUNDARY_CONCAT_PROFILE`
   now logs `m1_direct_blocks` / `m1_seam_blocks`; the classification is
   asserted to sum to `block_count`. Output m1 member bytes are unchanged:
   100 MB direct=37,726 seam=16 (of 37,742); 128-band direct=37,614 seam=128;
   1 GB direct=359,269 seam=142 (of 359,411). Full emitter-to-container m1
   streaming (removing the m1 fragment staging itself) is still not implemented:
   range emission is cost-ordered and parallel and the output container path is
   chosen only at assembly, so complete blocks cannot append in canonical order
   without an architecture/scheduling change. That remaining seam is reported
   below.

## Exact identity / contracts

| scale | fixture | bands | pin / bytes | contract |
|---|---|---:|---|---|
| 100 MB | real 100 MB | 16 | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` / 91,598,584 | exact, 28 named resume refusals, validated resume |
| 100 MB | real 100 MB | 128 | `ee8d83b1...0a9c` / 91,598,584 | exact; >64-band fixture, bounded chi fan-in unchanged |
| 1 GB | real 1 GB | 142 | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` / 846,903,896 | exact, 28 named resume refusals, validated resume |

For 100 MB (16-band) and 1 GB (142-band), all 116 / 998 non-fragment/non-log
artifacts (`index`, `trailer`, `range-plan.txt`, `ranges.txt`,
`full/range.*/chi`, `tail`, `chi-carry`, `writer-carry`, `wires/local.*`,
`carries/carry.*`, `carries/full.*`) are byte-identical between base and final
(`metrics/parity.txt`). Journal v4 / chi-only / tail-v2 / no spool were asserted
by `range_fragment.py` on every run; no `rows.*`, `sideband.*`, `*.transport`,
`*.runs`, group container or chi scratch files appeared.

The m1 and m13 container members themselves are byte-identical between base and
final at both scales:
- m1 100 MB: 35,967,704 B, sha256 `2e97605d...eecc`; m1 1 GB: 343,149,688 B,
  sha256 `19c44976...c2c8`.
- m13 100 MB: 30,095,856 B, sha256 `7e6c1bf1...e56c`; m13 1 GB: 268,197,544 B,
  sha256 `d2142138...a9b5`.

Base and final columns: 100 MB compact columns were regenerated from `/tmp/raw100`
with the bundled `pfp_parse`/`stream_rank` into `/tmp/w70-cols100` (the old
`/tmp/range-summary-100m/columns` is pre-W60 legacy and is refused by current
main); 1 GB used existing compact columns
`/mnt/nvme2n1/erikg/w64/prep1g-base4/cols`.

## Disk bytes eliminated (measured; projected 100 GB/Pile)

Fragment m13 bytes (`metrics/disk.tsv`):

| artifact | 100 MB 16 base -> final | 128-band final | 1 GB 142 base -> final | 100 GB projection | Pile projection |
|---|---:|---:|---:|---:|---:|
| m1 blocks/header | unchanged 37,343,813 / 36,992 | 37,350,196 / 295,936 | unchanged 356,272,985 / 328,304 | 0 | 0 |
| m11 fragments | 4,830,944 | 4,830,944 | 46,004,584 | 0 | 0 |
| m12 fragments | 301,936 | 301,936 | 2,875,288 | 0 | 0 |
| m13 32B -> 24B entry bytes | 40,067,520 -> 30,050,640 (-10,016,880) | 30,050,640 | 357,123,232 -> 267,842,424 (-89,280,808) | -6,903,188,648 | -90,287,494,648 |
| m13 staging directory (new) | +98,304 (16 x 6,144) | +786,432 | +872,448 (142 x 6,144) | +15,366,144 | +200,896,512 |
| **m13 total** | **40,067,520 -> 30,148,944 (-9,918,576)** | **30,837,072** | **357,123,232 -> 268,714,872 (-88,408,360)** | **-6,887,822,504** | **-90,086,598,136** |
| **fragment total** | **82,581,205 -> 72,662,629 (-9,918,576)** | **73,616,084** | **762,604,393 -> 674,196,033 (-88,408,360)** | **m13 -6.888 GB** | **m13 -90.087 GB** |

Projection inputs: 100 GB m13 entries from W53's exact 32-byte baseline
27,612,754,592 / 32 = 862,898,581 and 2,501 bands; Pile = 100 GB x
(1,307,910,000,000 / 100,000,000,000) = 11,285,936,831 entries and 32,698 bands
(W53 ratio). m1 bounded prototype eliminated no fragment disk bytes: total m1
fragment blocks remain 30,856,909,557 B at 100 GB / ~403.58 GB Pile (full
direct streaming seam). Bytes below are exact measured totals; `metrics/savings.json`
has the same numbers.

## Assembly work and m1 direct-block classification

| run | blocks | m1 direct | m1 seam | ingest_block_s | encode_sum_s | ingest_m13_s | m13_entries_s | assemble_wall_s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 MB base | 37,742 | n/a | n/a | 0.253 | 0.359 | 0.123 | 0.070 | 1.291 |
| 100 MB final | 37,742 | 37,726 | 16 | 0.226 | 0.402 | 0.262 | 0.065 | 1.584 |
| 100 MB 128-band final | 37,742 | 37,614 | 128 | 0.214 | 0.284 | 0.220 | 0.198 | 2.108 |
| 1 GB base | 359,411 | n/a | n/a | 3.041 | 5.065 | 1.300 | 0.656 | 15.950 |
| 1 GB final | 359,411 | 359,269 | 142 | 2.716 | 4.205 | 2.542 | 0.553 | 15.237 |

The bounded m1 path removes bit concatenation and parallel block encode for
99.96% of canonical blocks (only one seam block per boundary plus the final
partial block remain). m13 assembly writes final chunks directly and removes
the per-entry final record rebuild; the ingest pass still reads/validates every
entry and its per-code checks make `ingest_m13_s` higher than the 32-byte flat
loop at 1 GB (2.54 s vs 1.30 s under the recorded load), while total assembly
wall and entry write time were slightly lower at 1 GB (15.24 s vs 15.95 s;
`m13_entries_s` 0.55 s vs 0.66 s). Timings are directional under load 109-158.

## Wall / CPU / RSS

Recorded immediately before each fresh run on `/proc/loadavg` (all runs
`taskset -c 32-63`; another fleet lane W69 full-100 GB and other small lanes
were active):

| run | load before | wall | user CPU s | sys CPU s | max RSS KiB |
|---|---:|---:|---:|---:|---:|
| 100 MB base | 133.28 | 0:29.21 | 234.64 | 12.80 | 3,194,560 |
| 100 MB final | 158.32 | 0:32.89 | 262.32 | 14.31 | 3,214,024 |
| 100 MB 128-band final | 149.26 | 0:33.34 | 246.60 | 16.29 | 3,104,988 |
| 1 GB base | 143.29 | 5:06.47 | 3,081.30 | 105.19 | 11,688,560 |
| 1 GB final | 153.89 | 4:59.75 | 3,068.72 | 99.34 | 11,648,420 |

At 1 GB the final run was 6.7 s faster wall, 12.6 s lower user CPU, 5.9 s lower
sys CPU and 40 MiB lower peak RSS even with load 154 vs 143. At 100 MB the
final run was slower under load 158 vs 133; the row-emission path is unchanged,
so the 100 MB wall/CPU delta is mixed with host contention and is not claimed
as a speedup. Peak RSS is the `%C` coordinator generation from `/usr/bin/time -v`.

## Remaining seams

1. **S3 full direct final m1 streaming into the container.** The emitter still
   stages m1 block bitstreams in fragments (356.3 MB at 1 GB; 30.86 GB at
   100 GB / ~403.6 GB Pile) and assembly still reads them and streams complete
   blocks through the ordered sink. Only the re-encode/bit-concat for complete
   blocks is removed by this bounded prototype; complete fragment blocks still
   carry a per-range 56-byte `BlockFragDisk` record and a range-order directory
   scan. Full removal needs range emission to produce canonical block order (or
   an ordered output preallocation) and the container path decided before
   emission; not a bounded single-lane change.
2. **m13 fragment staging directory overhead.** The 6,144-byte per-fragment
   directory (count/first_occ/last_occ for 256 codes) is 0.10 MB at 16 bands,
   0.87 MB at 142 bands and ~15.4 MB at 100 GB. A later direct-m13-to-container
   stream would remove both the 24-byte staging and this directory.
3. **Legacy `xsa_finish --assemble` chunk-union / `assemble_sections` paths**
   still open one reader per fragment and use the v3 in-memory staging; only
   the default range-native `build_m5_streaming` / `write_full_container` path
   is the production gate.
4. **Tail-v2 fold argv/memory at Pile scale** remains as reported in W63; W70
   did not touch it.
5. No 10 GB/100 GB run: 100 GB/Pile values are exact W53 ratio projections.

## Changed files

- `xsa/runtime/pfp/range_fragment.cpp` — fragment v3 m13 per-code 24-byte
  final-format staging (`M13FinalDisk`, `M13StageDirDisk`, 256 append streams,
  stride patch at next same-code occurrence), reader/writer/resolver/legacy
  assembly updates, production ingest/worker direct chunk write with exact
  checks, bounded complete-block m1 direct finalization and
  `m1_direct_blocks`/`m1_seam_blocks` logging.
- `xsa/tests/one_expansion_m11_stride.py` — fragment parser accepts v3 (header
  layout and m11 offsets unchanged).
- `gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/direct-m1-m13-w70/`
  — this receipt, identities, logs, metrics and parity/savings evidence.

## Validation summary

- `range_fragment.py` 100 MB 16-band base/final and 128-band final: exact
  `ee8d83b1...0a9c` / 91,598,584; 1 GB 142-band base/final: exact
  `5aa10bac...ee8b` / 846,903,896; all PASS with 28 named resume refusals and
  validated resume in each (`logs/range-fragment-*.log`).
- Fragment selftest: `BOUNDARY_SELFTEST_PASS cases=2 fragments=237
  open_ranges=231 zero_run_ranges=174 split_blocks=7 max_ranges_per_block=18`
  (`logs/unit-selftest.log`).
- `one_expansion_m11_stride.py --strides 6`: PASS (`fragments_equal=16/16`,
  `m11_tuples_equal=1`, index `ee8d83b1...`; `logs/m11stride-100m.log`).
- `default_fast_stack_guard.py`: `DEFAULT_FAST_STACK_GUARD_PASS gates=5
  default_unconditional=1 opt_in=0` (`logs/default-fast-stack-guard.log`).
- `metrics/parity.txt`: 116/116 non-fragment artifacts identical at 100 MB and
  998/998 at 1 GB; m1/m13 member hashes identical base vs final.
