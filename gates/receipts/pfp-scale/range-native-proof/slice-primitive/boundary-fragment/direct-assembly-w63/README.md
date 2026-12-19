# W63 — direct assembly + bounded fan-in, bounded first slice (W53 S3/S4)

Base: main `17d37a83` (W60-W65 dispatch). Isolated worktree, one writer, no
push/merge. No Emender/Tier-2/Architecture-B edits. No new product gate, flag,
environment switch or alternate builder; the default single build is the only
path. No full 100 GB / 10 GB run.

This is the highest-value exact bounded slice of W53 S3/S4 that fits one lane.
It contains three exact changes:

1. **Final-format fragment m11/m12 staging (S3 partial).** The range fragment
   format is v2: m11 stores only the sampled tail value and m12 only the
   run-start row value (8 bytes/sample, the final member value form). The
   global run index is reconstructed from the fragment header `run_base`,
   `runs_closed` and `sa_stride` (new header field). m1 blocks and m13 entries
   are unchanged. This removes half of the intermediate m11 and m12 fragment
   bytes with identical container bytes. Fragment v1 files are refused by
   version during assembly.
2. **Bounded chi-chunk fan-in (S4).** The default range-native assembly
   (`build_m5_streaming`) no longer keeps one open descriptor and one flat
   cursor heap per fragment. Chunk readers share one bounded `FdCache`
   (64 descriptors, LRU eviction with in-use protection, named RLIMIT/open
   refusals); each position range uses a nested exact merge tree with fan-in
   <=64 (`MergeTreeCursor`) and checks the declared cursor-buffer credit
   against the merge budget before opening leaves. No intermediate files, no
   raw runs, no random bitmap, same exact EF chunks and m5 bytes.
3. **Bounded tail-v2 fold fan-in (S5 partial).** `finish_balanced_fold` caps
   concurrent merges at 16 (`BALANCED_FOLD_WORKERS`), processes merge pairs in
   bounded batches, and `fold_range_tail_v2`/`balanced_fold` build `FoldAcc`
   directly from each validated tail instead of retaining a second all-tail
   payload vector. Trailer bytes are unchanged; worker cap is logged
   (`workers_cap=16`).

Full S3 direct m1 streaming into the output container (and m13 24-byte
final-format staging, default compact carry) did not fit this lane and is
reported under remaining seams below.

## Exact identity / contracts

| scale | fixture | bands | pin / bytes | contract |
|---|---|---:|---|---|
| 100 MB | real 100 MB | 16 | `ee8d83b1...0a9c` / 91,598,584 | exact, 28 named resume refusals, validated resume |
| 100 MB | real 100 MB | 128 | `ee8d83b1...0a9c` / 91,598,584 | >64-band bounded fan-in fixture |
| 1 GB | real 1 GB | 142 | `5aa10bac...ee8b` / 846,903,896 | exact, 28 named resume refusals, validated resume |

For 100 MB (16-band) and 1 GB (142-band), every non-fragment artifact
(`index`, `trailer`, `range-plan.txt`, `ranges.txt`, `full/range.*/chi`,
`tail`, `chi-carry`, `writer-carry`, `wires/local.*`, `carries/carry.*`,
`carries/full.*`) is byte-identical between baseline and final. Journal v4 /
chi-only / tail-v2 / no spool were asserted by `range_fragment.py` on every
run; no `rows.*`, `sideband.*`, `*.transport`, `*.runs`, group container or
chi scratch files appeared.

## Disk bytes eliminated (measured 100 MB/1 GB; projected 100 GB/Pile)

Fragment bytes (`metrics/disk.tsv`):

| artifact | 100 MB base -> final | 1 GB base -> final | 100 GB projection | Pile projection (x13.0791) |
|---|---:|---:|---:|---:|
| m1 blocks/header | unchanged (37,343,813 B at 100 MB) | unchanged (356,272,985 B) | 0 | 0 |
| m11 fragments | 9,661,888 -> 4,830,944 (-4,830,944) | 92,009,168 -> 46,004,584 (-46,004,584) | -3,922,699,712 (490,337,464 samples x8 B) | -51,307,382,012 |
| m12 fragments | 603,872 -> 301,936 (-301,936) | 5,750,576 -> 2,875,288 (-2,875,288) | -245,168,736 (30,646,092 samples x8 B) | -3,206,657,891 |
| m13 fragments | unchanged 40,067,520 | unchanged 357,123,232 | 0 | 0 |
| fragment headers | +8 B/band (36,864 -> 36,992 at 16) | +8 B/band (327,168 -> 328,304 at 142) | +0.004 GB / meta only | meta only |
| **fragment total** | **87,713,957 -> 82,581,205 (-5,132,752)** | **811,483,129 -> 762,604,393 (-48,878,736)** | **-4,167,868,448 B (-4.168 GB)** | **-54,511,968,218 B (-54.512 GB)** |
| carries | unchanged | unchanged | 0 (compact carry remains W19 opt-in) | 0 |
| chi chunks | unchanged | unchanged | 0 (bounded fan-in; no new temp files) | 0 |
| tail partials | unchanged | unchanged | 0 | 0 |

Measured savings exclude header overhead; the 1 GB saved value
48,878,736 B = 46,004,584 + 2,875,288 - 142*8.

## Bounded fan-in / FD / credit evidence (`metrics/fan-in.tsv`)

| run | fragments | windows | max active | reader files | peer open FDs | FD cache max | fan-in limit | max tree fan-in | depth | cursor credit / budget |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 100 MB 16 | 16 | 1,024 | 16 | 16 | 16 | 64 | 64 | 16 | 1 | 16,777,216 / 1,006,632,960 |
| 100 MB 128 | 128 | 8,192 | 128 | 128 | **64** | 64 | 64 | 64 | 2 | 134,217,728 / 1,006,632,960 |
| 1 GB 142 | 142 | 9,088 | 142 | 142 | **64** | 64 | 64 | 64 | 2 | 148,897,792 / 1,006,632,960 |

The 128-band 100 MB run is the >64-band fixture. Unit selftest additionally
exercises 150 synthetic fragments with fan-in 4/16/64, shared FD cache, peak
open 64, tree depth 4, exact union, and named refusals
(`logs/unit-selftest.log`: `fanin_merges=3 fd_cache_peak=64 merge_tree_depth=4
... refusals=24`).

Tail-v2 fold: 142 and 128 tails fold exactly with `workers_cap=16`
(`logs/*-fold.stderr`); isolated 142-tail fold (`metrics/fold.tsv`) produced the
same trailer SHA-256 `20b8b5ec...ee6` as baseline.

Named refusals added/covered:
- `chi chunk fd cache requires N file descriptors but RLIMIT_NOFILE=...`
- `chi chunk fd cache open <path>: ...`
- `chi chunk cursor buffer credit <bytes> exceeds budget <bytes> for <n> active fragments (block <b>)`
- `chi chunk merge tree fanin must be at least 2`
- existing `RANGE_FOLD_REFUSED` / `BALANCED_FOLD_REFUSED` (`tail_contract_not_v2`,
  `tail_contract_v2_requires_map`, `document_map_identity_differs`,
  `no_shards`, `row_sum`, `merge_thread_panicked`) and the 28
  `range-fragment resume refused` checks from `range_fragment.py`.

## Wall / CPU / RSS deltas at 100 MB and 1 GB

**Contention caveat:** these are ordinary isolated-worktree runs, not a quiet
window. Recorded load average (`/proc/loadavg`) was approximately 142 before
the 100 MB baseline, 13 before the 100 MB final, 52 before the 1 GB baseline
and 15 before the 1 GB final; another fleet lane (W62) was also building. The
wall deltas therefore mix the change with host load and must not be read as a
quiet-window speedup headline. Peak RSS is from `/usr/bin/time -v` of the
coordinator process tree.

| metric | 100 MB base | 100 MB final | 1 GB base | 1 GB final |
|---|---:|---:|---:|---:|
| total wall s | 44.35 | 38.82 | 440.22 | 375.64 |
| user CPU s | 266.68 | 241.52 | 3,825.87 | 3,188.82 |
| system CPU s | 17.75 | 16.62 | 168.28 | 118.83 |
| max RSS KiB | 3,125,228 | 3,127,548 | 11,678,680 | 11,732,368 |
| helper session wall s | 19.07 | 17.40 | 261.88 | 215.05 |
| assemble wall s | 1.737 | 1.403 | 20.983 | 13.529 |
| fold wall s | 0.952 | 0.789 | 11.753 | 7.403 |
| hash wall s | 0.071 | 0.080 | 0.708 | 0.597 |
| assembly profile ingest s | 0.798 | 0.558 | 11.390 | 4.790 |
| assembly profile m11 stage s | 0.0165 | 0.0182 | 0.1250 | 0.1194 |
| assembly profile m12 stage s | 0.00123 | 0.00154 | 0.0107 | 0.0087 |

Isolated 142-tail fold baseline -> final: wall 8.74 -> 8.45 s, user 7.13 ->
7.12 s, sys 8.07 -> 7.83 s, max RSS 1,469,232 -> 1,417,192 KiB (-52,040 KiB /
-3.5%). The assembly improvement expects the lower m11/m12 fragment read and
final-format path; the RSS change is modest and the 1 GB coordinator RSS is
slightly higher (+54 MiB, within run noise).

## Remaining seams (not implemented in this slice)

1. **S3 full direct final m1 streaming** into the output container (emitter
   writes canonical m1 blocks directly into the container; only boundary seam
   blocks buffered) is not implemented. m1 fragment staging (356.3 MB at 1 GB;
   29.7 GB container payload at 100 GB) and assembly's m1 block ingest/re-encode
   remain. m13 still uses 32-byte fragment entries (27.6 GB at 100 GB) rather
   than 24-byte final per-code staging.
2. **Compact carry ledger default.** `full.g`, `chi-carry` and `writer-carry`
   duplicates remain (W19 compact carry is still opt-in under
   `XSA_BUILD_REPAIR_LEDGER`/`PFP_REPAIR_LEDGER`). No carry bytes were
   eliminated in this default-build slice.
3. **Legacy `xsa_finish --assemble`** chunk union still opens one reader per
   fragment; only the default range-native `build_m5_streaming` path is
   bounded.
4. **Tail-v2 fold memory/argv at Pile scale.** Workers are capped at 16 and the
   double payload copy is gone, but all `FoldAcc`s are still resident after
   their tail is read, and `range_fragment.rs` still passes every tail path in
   argv. At 100 MB/1 GB this is bounded; 2,501 / 32,698 tails will need an
   accumulator-spilling balanced fold and a bounded tail-list transport.
5. Assembly still spills the m1 directory to an unlinked temporary file
   (`out.m1dir`, 490 MB at 100 GB) before copying it into the container.
6. No 100 GB/10 GB run: 100 GB/Pile numbers are W53 ratio projections, not
   measurements.

## Changed files

- `xsa/runtime/pfp/range_fragment.cpp` — fragment v2 m11/m12 final-format
  staging, `assemble_sections_stream`/`write_full_container` readers, bounded
  chi FdCache + merge tree, credit refusal, fan-in log fields.
- `xsa/runtime/bit6/chi_witness_chunks.hpp` — `FdCache`, descriptor-free
  `Reader` attach/read path, `MergeTreeCursor`, `build_merge_tree`,
  `merge_tree_shape`.
- `xsa/src/build_pfp.rs` — bounded 16-worker balanced fold, direct `FoldAcc`
  construction (no payload vector), worker-cap log.
- `xsa/tests/chi_witness_chunks_test.cpp` — 150-fragment synthetic fan-in tree
  + FD-cache bound + refusal checks.
- `xsa/tests/compressed_chi_chunks.py`, `xsa/tests/one_expansion_chunk_gate.py`
  — bounded FD/fan-in log assertions.
- `xsa/tests/one_expansion_m11_stride.py` — fragment v2 m11 layout parser and
  grid reconstruction.

## Validation summary

- `compressed_chi_chunks.py unit`: `CHI_CHUNKS_SELFTEST_PASS` (roundtrips=258,
  refusals=24, fanin_merges=3, fd_cache_peak=64, merge_tree_depth=4).
- `range_fragment.py` 100 MB 16-band baseline/final and 128-band final: exact
  `ee8d83b1...`; 1 GB 142-band baseline/final: exact `5aa10bac...`; 28 named
  refusal checks and validated resume in each.
- `one_expansion_m11_stride.py --strides 6`: PASS (fragments_equal=4/4,
  m11_tuples_equal=1).
- `range-fold` over 142 tails: baseline/final identical trailer
  `20b8b5ec...ee6`.
- `default_fast_stack_guard.py`: `DEFAULT_FAST_STACK_GUARD_PASS`.
- `cargo test --release --locked -p xsa fold_tests`: 3/3 pass. Full
  `cargo test` has 4 unrelated pre-existing failures in `chain.rs`/`qlite.rs`
  (untouched by this lane; 132 passed); no new failure in touched modules.
