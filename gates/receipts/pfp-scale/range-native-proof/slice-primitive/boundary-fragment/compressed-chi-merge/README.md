# W16: chunk-native bounded external chi union/assembly merge

Base: main `89cb0d7c` (W15 follow-up). Isolated worktree only; no push/merge.
No Emender/Tier-2 or Architecture-B edits. Default build/runtime, chi-only
writer, journal v4, tail-v2 contract, public pins and the W15 chi chunk format
are unchanged. Compressed chi remains behind the private compile/runtime gates:

```
XSA_BUILD_COMPRESSED_CHI_CHUNKS=1   # adds -DPFP_COMPRESSED_CHI_CHUNKS
PFP_COMPRESSED_CHI_CHUNKS=1         # unset/0 is the unchanged raw u64 chi path
```

## 1. What changed

W15 decoded each chunk fragment into an unlinked raw u64 run before the exact
range-native merge (`1 GB: 2,266,375,416 B` of transient raw runs; at 100 GB
this would recreate the ~193 GB assembly raw crest).

W16 adds a bounded chunk window cursor (`chi_chunks::WindowCursor`) and exact
distinct k-way merge (`chi_chunks::merge_windows`) in
`xsa/runtime/bit6/chi_witness_chunks.hpp`:

- `locate_chunks(reader, lo, hi)` finds the contiguous chunk slice intersecting
  a position window by binary search over the fragment's disjoint chunk index.
- A `WindowCursor` opens only those chunks, reads each active chunk's low and
  high Elias-Fano streams sequentially through bounded read blocks
  (`CursorConfig::block_bytes`, capped at 8192 B), skips values below `lo`,
  stops at `hi`, and validates strictly increasing values, partition bounds
  and high-stream extents as it goes. It never materialises a chunk, fragment
  or raw run in memory.
- `merge_windows` is an exact distinct binary-heap k-way merge over window
  cursors: overlapping fragments, duplicates across fragments/chunks, zero
  witness fragments and multi-chunk windows preserve the exact union/multiset
  semantics.
- `Reader::validate_payload()` verifies every chunk payload checksum and the
  body checksum in one sequential pass before assembly; header/index geometry,
  partition monotonicity, bounds and low widths are already validated on open.
- `cursor_block_bytes(budget_bytes, concurrent_jobs, active_cursors)` splits an
  assembly-wide read-buffer allowance across range workers, active cursor
  slices and the two streams per cursor (total cursor buffers stay within a
  quarter of the allowance at the measured scale).

Integration:

- `xsa/runtime/pfp/range_fragment.cpp` `build_m5_streaming`: under the chunk
  runtime gate it keeps one validated `Reader` per fragment (FD credit checked
  by `external_fd_budget(nfrag + 64)`), builds `SortedRun` descriptors with
  `chunk=true`, and runs the existing exact two-pass count + canonical m5
  encode directly over chunk windows. No raw u64 runs and no in-memory
  fragment vectors are created on either the external or the grant-fitting
  branch. Logs a `XSA_CHI_CHUNK_MERGE` credit line
  (`windows`, `max_active`, `max_block_bytes`, `cursor_buffer_credit_bytes`,
  `budget_bytes`, `reader_fds`).
- `xsa/runtime/bit6/xsa_finish.cpp` legacy `--assemble`:
  `build_sorted_union_chunk_external` is a chunk-native external union (same
  bounded cursor/merge, per-range replay parts, no fragment decode to raw
  arrays or raw runs). `build_sorted_union` routes the runtime gate to it, so
  `XSA_CHI_UNION_CHUNK_VALUES` and over-grant unions no longer call the
  raw-shard chunk splitter on chunk files. Legacy `--assemble` still writes
  per-range raw u64 replay parts for the unchanged `write_chi` consumer (see
  remaining gaps).

## 2. Exact outputs and measured credit/disk/wall

All runs use the real 100 MB and 1 GB fixtures with the same inputs as
W3/W5/W13/W15. `fragment`, `tail`, `chi-carry`, `writer-carry`, `wires`,
`trailer` and `index` are byte-identical between default and chunk runs;
`chi` is the only differing artifact. Both pins are exact:

| Scale | pin SHA-256 / bytes | groups | raw multiset | distinct | duplicates |
|---|---|---:|---:|---:|---:|
| 100 MB | `ee8d83b1...0a9c` / 91,598,584 | 16 | 29,716,347 | 29,716,347 | 0 |
| 1 GB | `5aa10bac...ee8b` / 846,903,896 | 142 | 283,296,927 | 283,296,927 | 0 |

Chunk format disk is unchanged from W15 (100 MB 28,095,643 B / 463 chunks;
1 GB 368,794,637 B / 4,401 chunks; raw 237,730,776 / 2,266,375,416 B).

Assembly transient / wall / RSS / FDs (logs in `logs/`, metrics in
`metrics.tsv`; W15 chunk reference logs copied as `*-w15.stderr`):

| Scale | arm | assemble wall s | chi_generate s | count s | encode s | peak RSS KiB | write_bytes |
|---|---|---:|---:|---:|---:|---:|---:|
| 100 MB | W15 chunk (in-memory) | 2.195362 | 0.948613 | 0.094049 | 0.340216 | 259,452 | 92,209,152 |
| 100 MB | W16 chunk (windows) | **1.524832** | 0.090002 | 0.168891 | 0.343583 | **34,280** | 92,209,152 |
| 1 GB | W15 chunk (raw runs) | 16.584621 | 8.856061 | 0.411566 | 1.160875 | 260,092 | 3,119,325,184 |
| 1 GB | W16 chunk (windows) | **10.547414** | 0.976093 | 0.682898 | 1.087032 | **174,112** | **852,664,320** |

The 1 GB W16 `write_bytes` equals the output container plus its existing m1
directory spill; the 2,266,375,416 B transient raw run set is gone (`-2.267 GB`
written, no temp run files or spool files). Bounded credits at 1 GB: 142 reader
FDs (`external_fd_budget` floor tested by RLIMIT refusal), max fan-in 142 active
window cursors/range, 8192 B max stream block, 148,897,792 B total cursor
buffer credit against a 1,006,632,960 B merge budget; heap size <= active
windows. 100 MB: 16 reader FDs, 1024 windows, 16,777,216 B credit.

## 3. Validation

- `compressed_chi_chunks.py unit` -> `CHI_CHUNKS_SELFTEST_PASS roundtrips=108
  determinism=136 queries=2400 refusals=18 pool_fd_bound=3 zero_witness=1
  union=1 cursor_windows=38025 cursor_merges=7060`; named refusals include the
  W15 12 plus cursor block-bytes credit (zero/high), payload validation,
  reader max-chunk-values/index/data-byte credit refusals
  (`unit/selftest.stdout.log`). Cursor tests cover random/boundary windows,
  every chunk boundary, zero-witness, internal and cross-fragment duplicates,
  overlapping fragments, duplicated cursors, multi-chunk windows and 1/3/7/64/
  4096 B read blocks; merge results are identical across block sizes.
- `xsa_finish --selftest-witness-batch` (bucket/skew/duplicates/sorted-union
  oracle, 20 external chunk/range cases) passes on default, gated-runtime-off
  and gated-runtime-on, and with `PFP_CHI_CHUNK_VALUES=1,2,3,5`,
  `PFP_CHI_BUFFER_VALUES=3`, `PFP_CHI_MERGE_FANIN=2` (7-chunk fragments;
  `m5_identical=1`, `external_cases=20`).
- Fresh `range_fragment.py` 100 MB default and gated-runtime-on runs -> exact
  `ee8d83b1...` pin, 28 refusal checks, validated resume, journal v4/chi-only/
  tail-v2, no spool; fresh 1 GB gated-runtime-on run -> exact `5aa10bac...` pin,
  142 ranges, 28 refusal checks, validated resume, no spool
  (`tests/range-fragment-*.log`).
- `compressed_chi_chunks.py check` 100 MB and 1 GB (fresh W16 chunk work tree
  against default work tree) -> `CHI_CHUNKS_CHECK_PASS ... chunk_windows=1024/
  9088 ... fragment_tail_carry_wires_trailer_index=identical
  journal_v4_chi_only_tail_v2=1 no_group=1 no_spool=1`.
- Gate isolation: default (gate-off) binary with runtime env on, and gated
  binary with runtime env unset, both produce the exact pins and no chunk
  merge log (`tests/gate-isolation.txt`); default 1 GB reassembly is exact and
  uses the unchanged raw external path (`runs=222`).
- `xsa/tests/build_pfp.py` passes on default and gated-runtime-on binaries
  (tiny legacy `--assemble` chunk route exercised).
- Assembly refuses a corrupted chunk payload with `chi chunk checksum mismatch
  (chunk 0; <path>)` and no output (`tests/assembly-corrupt-refusal.stderr`);
  RLIMIT FD credit refusal is named (`tests/assembly-fd-credit-refusal.stderr`).
- Lean: `lean/ChiWitnessMerge.lean` (registered `ChiWitnessMerge`) proves
  window projection memoization/order/length bounds and disjoint-window
  separation; core Lean only, no Mathlib/sorry/new axioms
  (`tests/lean-axioms.log`, `tests/lean-build.log`).

## 4. Remaining gaps

1. Legacy `xsa_finish --assemble` is now chunk-native for the union, but its
   existing replay contract still writes per-range raw u64 replay parts for
   `write_chi`/`for_each_sorted`; at Pile scale that remains distinct*8 bytes
   (not a raw shard/run generation, but not fully streamed m5 encoding).
2. Assembly validates header/index geometry, every chunk payload checksum and
   body checksum plus decoded chunk structure; whole-sequence `unique_checksum`
   remains covered by `Reader::verify_full`/convert/verify rather than a third
   full decode pass in assembly.
3. Non-sorted bucket path remains chunk-aware through `place_witnesses` and
   was not benchmarked at 1 GB/100 GB.
4. One-expansion deferred witness append still explicitly refuses
   `PFP_COMPRESSED_CHI_CHUNKS=1`; combined operation needs a chunk append/merge
   API.
5. Journal v4 has no chi-format field (mixed raw/chunk dirs are refused by the
   reader magic/version at assembly, resume verifies artifact SHA-256).
6. Per-value multiplicities are not stored (per-chunk raw count + sorted raw
   checksum only); exact per-position multiplicity queries need run-length
   chunks.
7. Writer spill files remain unlinked raw u64 runs at Pile scale.
8. No 100 GB/Pile run; the 45-55 GB budget remains a projection.
9. Chunk/header/index checksums remain 64-bit FNV; journal SHA-256 covers the
   published artifact.

## 5. Changed files

- `xsa/runtime/bit6/chi_witness_chunks.hpp` (window cursor, merge, payload
  validation, credit helper)
- `xsa/runtime/bit6/xsa_finish.cpp` (legacy chunk-native external union)
- `xsa/runtime/pfp/range_fragment.cpp` (range-native chunk window merge in
  `build_m5_streaming`)
- `xsa/tests/chi_witness_chunks_test.cpp` (cursor/merge/adversarial/credit
  selftests)
- `xsa/tests/compressed_chi_chunks.py` (chunk merge log/credit checks)
- `lean/ChiWitnessMerge.lean`, `lean/lakefile.lean` (window-merge invariants)
- `gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/compressed-chi-merge/`
  (this receipt)
