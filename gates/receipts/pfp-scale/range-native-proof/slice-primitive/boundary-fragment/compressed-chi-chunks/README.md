# W15: gated immutable sorted compressed chi witness chunks prototype

Base: main `972940b2` (post-W13). Isolated worktree only; no push/merge. No
Emender/Tier-2 or Architecture-B edits. Default build/runtime, chi-only writer,
journal v4, tail-v2 contract and public pins are unchanged.

## 1. Gate and scope

Private compile gate (default build contains no chunk format code):

```
XSA_BUILD_COMPRESSED_CHI_CHUNKS=1   # adds -DPFP_COMPRESSED_CHI_CHUNKS
```

Private runtime gate (unset or `0` is the unchanged raw u64 chi path):

```
PFP_COMPRESSED_CHI_CHUNKS=1
```

Optional private controls for measurement: `PFP_CHI_CHUNK_VALUES` (default
65,536 unique values per canonical chunk), `PFP_CHI_BUFFER_VALUES` (default
2,097,152 values, 16 MiB writer buffer), `PFP_CHI_MERGE_FANIN` (default 32,
bounded 2..256).

Implemented in `xsa/runtime/bit6/chi_witness_chunks.hpp` (format, writer,
reader, bounded FD pool, raw conversion/verification) and wired only under the
gates into:

- `xsa/runtime/bit6/xsa_finish.cpp` `WitnessBitmap::SPARSE_FILE` (chi-only
  writer emits a sealed chunk file instead of raw emission-order u64s);
  `place_witnesses` and `build_sorted_union` read chunk files when the runtime
  gate is on; `xsa_finish --assemble` raw counting is chunk-aware.
- `xsa/runtime/pfp/range_fragment.cpp` `build_m5_streaming` (the range-native
  assembly/union path): raw counts come from chunk headers, in-memory union
  decodes chunk fragments directly, and the external path decodes each chunk
  fragment sequentially into an unlinked sorted raw run for the existing exact
  merge/encoder. Fragment sets are still merged as a union; no range
  disjointness is assumed.
- `xsa/build_tools.py` / `xsa/build.rs` gate plumbing.

`xsa_finish` chi-only writer output under the gate remains journaled and
verified by the unchanged journal v4 (`writer_mode: chi-only`,
`tail_contract: xsa-range-tail-v2`); no `group` artifact and no row/sideband/
transport/runs spool files are created. The one-expansion deferred-append path
is explicitly refused when combined with `PFP_COMPRESSED_CHI_CHUNKS=1`.

## 2. Format

One immutable chi fragment file:

```
[u64 little-endian header 192 B][chunk 0..N-1 encoded payloads][index N*64 B]
```

- Magic `XSCHIWC1`, version `1`, codec `1` Elias-Fano, flags bit 0 =
  zero-witness representation (empty file: 192-byte header, 0 chunks).
- Header records corpus extent `n`, raw count (including duplicates), unique
  count, first/last, chunk count, index offset/bytes, body bytes, FNV-1a
  checksums over the header, index, body and unique sorted sequence, plus a
  raw checksum over the sorted raw multiset. Header/reserved fields are
  validated; any mismatch refuses by name.
- Each chunk is a sorted unique monotone sequence encoded as Elias-Fano low
  bits + unary high marks over `[first,last]`. Index entries are
  `(first,last,unique_count,raw_count,data_offset,data_bytes,checksum,low_width)`;
  partitions are strictly disjoint/ordered and searchable by binary search
  (`for_each_range`, `lookup`, `count_range`).
- Writer: bounded arrival buffer -> sort -> unlinked scratch runs -> bounded
  fan-in merge -> canonical chunks of `chunk_values` distinct positions.
  Chunk boundaries depend only on the sorted unique sequence and
  `chunk_values`, so output bytes are deterministic across arrival chunking,
  buffer flushes, spill boundaries and merge fan-in. Per-chunk `raw_count`
  preserves raw multiplicity aggregate; sorted-raw checksum preserves the exact
  multiset.
- Reader: one fd per reader, bounded chunk decode buffer, bounded decoded-chunk
  cache, and `ReaderPool` LRU FD cache (bounded open files) for multi-file
  queries. Refusals are named: `magic mismatch`, `version mismatch`,
  `header length mismatch`, `header checksum mismatch`, `truncated`,
  `trailing bytes`, `index checksum mismatch`, `checksum mismatch (chunk i)`,
  `codec unsupported`, `zero-witness flag inconsistent`,
  `reserved header fields nonzero`, `low width mismatch`,
  `encoded length mismatch`, `partitions not disjoint/monotone`, etc.
- Conversion/verification tool (`xsa/tests/chi_witness_chunks_test.cpp`):
  `convert RAW OUT CORPUS_N` and `verify CHUNK RAW CORPUS_N` verify the exact
  raw multiset (raw count/checksum, unique count/checksum, decoded sequence)
  in addition to the file's own checksums.

## 3. Exact outputs and measured disk

All runs use the real 100 MB fixture and 1 GB fixture with the same inputs as
W3/W5/W13. `fragment`, `tail`, `chi-carry`, `writer-carry`, `wires`, `trailer`
and `index` are byte-identical between default and chunk runs; `chi` is the
only differing artifact.

| Scale / geometry | pin SHA-256 / bytes | raw chi fragments | chunk chi fragments | saved | ratio | chunks |
|---|---|---:|---:|---:|---:|---:|
| 100 MB g16 w16 L16 target 1M | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` / 91,598,584 | 237,730,776 B (29,716,347 raw = distinct) | **28,095,643 B** | **209,635,133 B (88.2%)** | 8.461× | 463 |
| 1 GB g160 w64 L64 target 10,000,006 | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` / 846,903,896 | 2,266,375,416 B (283,296,927 raw = distinct) | **368,794,637 B** | **1,897,580,779 B (83.7%)** | 6.145× | 4,401 |

Measured work-tree totals (range-fragment subtree, includes index):

- 100 MB: 446,637,399 B default -> **237,004,472 B** chunk (-209,632,927 B).
- 1 GB: 4,278,000,762 B default -> **2,380,437,931 B** chunk (-1,897,562,831 B).

`group_hash_bytes` in the coordinator also falls (100 MB 338,853,229 ->
129,218,096; 1 GB 3,226,866,476 -> 1,329,285,697). Assembly wall is slightly
higher in this prototype because the external range-native path decodes chunk
fragments into unlinked raw runs before the existing merge (100 MB 1.54 s ->
2.20 s; 1 GB 9.45 s -> 16.58 s); removing that decode-to-raw step is the first
remaining integration item below.

At the stocktake's 100 GB observed chi (193.483 GB raw, 24.185B witnesses),
the measured bits/witness trend (~13 bits at the 1 GB density versus 8 bits at
100 MB) projects roughly the stocktake's ~38–40 GB ideal EF, inside the
45–55 GB budget; **100 GB/Pile was not re-run in this lane and is not a
measured claim.**

## 4. Validation evidence

- `xsa/tests/compressed_chi_chunks.py unit` -> `CHI_CHUNKS_SELFTEST_PASS
  roundtrips=102 determinism=136 queries=2400 refusals=12 pool_fd_bound=3
  zero_witness=1 union=1`; 12 named refusal cases (`unit/selftest.stdout.log`).
  Determinism compares byte-identical files across arrival chunking, 5 buffer
  sizes and 3 fan-ins; chunk-boundary variation checks the same decoded set;
  overlapping fragments check union without disjointness; zero-witness,
  membership/range/count queries and bounded `ReaderPool` FD count are checked.
- `compressed_chi_chunks.py check` on 100 MB and 1 GB work trees ->
  `CHI_CHUNKS_CHECK_PASS ... fragment_tail_carry_wires_trailer_index=identical
  journal_v4_chi_only_tail_v2=1 no_group=1 no_spool=1`; raw multiset
  29,716,347 (100 MB) and 283,296,927 (1 GB), duplicates=0, `BOUNDARY_FULL_M5`
  raw/chi/overlaps/bytes identical to default (`tests/check-*.log`).
- `compressed_chi_chunks.py convert` on all 16 default 100 MB raw chi fragments
  -> `CHI_CHUNKS_CONVERT_PASS ... exact_multiset=1 gated_byte_identical=16`
  (converted chunk bytes equal the gated writer's output byte-for-byte);
  1 GB range 0 also exact and byte-identical (`tests/convert-*.log`).
- `xsa/tests/range_fragment.py` with the gated binary and runtime gate on
  (g16 w16 L16) -> PASS, exact 100 MB pin, 28 refusal checks, validated resume,
  no spool files (`tests/range-fragment-gated-100m.log`).
- Gate isolation (100 MB): default binary with runtime env on and gated binary
  with runtime env unset both produce raw 237,730,776 B chi and the exact pin;
  gated + env on produces 28,095,643 B chunk chi and the exact pin
  (`tests/gate-isolation.txt`).
- `xsa/tests/build_pfp.py` passes on both default and gated-runtime binaries;
  `cargo test --release --locked -p xsa receipt_tests` passes (2 tests).
- `public` build logs: `tests/build-default.log`, `tests/build-gated.log`;
  gated native compile includes `-DPFP_COMPRESSED_CHI_CHUNKS` for
  `xsa_finish`, `row_finish.o` and `range_fragment`.

## 5. Lean invariant

`lean/ChiWitnessChunks.lean` (registered as `lean_lib ChiWitnessChunks`) proves
the core Elias-Fano chunk mark invariant: every mark `x / 2^l + i` fits below
`((span - 1) / 2^l) + count`, marks are strictly increasing for increasing
offsets/indices, and every offset's high part fits the stream. Core Lean only:
no Mathlib, no `sorry`, no new axioms (`[propext, Classical.choice,
Quot.sound]`, see `tests/lean-axioms.log`, `tests/lean-build.log`).

## 6. Explicit remaining integration list

1. **Chunk-native assembly merge (bounded raw crest).** The range-native
   external path in `build_m5_streaming` currently decodes each chunk fragment
   into an unlinked raw u64 run before the existing exact merge. At 1 GB this
   produced a ~2.27 GB transient raw run set; at 100 GB it would recreate the
   ~193 GB assembly raw crest. Implement a chunk-aware merge cursor (or
   position-partition k-way merge) that decodes only the active chunk windows.
2. **Legacy `xsa_finish --assemble` external union.** `build_sorted_union`
   decodes chunk files into memory under the runtime gate; the legacy
   `build_sorted_union_chunked` external path is not chunk-native. Add a bounded
   chunk-native external path if that band assembler is used at scale.
3. **Non-sorted bucket path.** `!sorted_union` / `XSA_FINISH_CHI_BUCKETS` is
   chunk-aware through `place_witnesses`, but was not benchmarked at 1 GB/
   100 GB and retains bucket scratch behavior.
4. **Per-value multiplicity queries.** The format stores per-chunk raw count
   and an exact sorted-raw checksum, not per-value multiplicities. Exact
   multiplicity queries would need a run-length/delta-0 chunk encoding.
5. **One-expansion combination.** Deferred witness append currently refuses
   when the compressed chi runtime gate is also on; combined operation needs a
   chunk append/merge API.
6. **Resume format binding.** Journal v4 has no chi-format field; resume
   verifies compressed chi bytes/SHA like any artifact. Mixed raw/chunk work
   directories are not refused by a journal field (the gated reader refuses
   non-chunk files by magic/version). Add a private format field only if mixed
   format resume must refuse by contract.
7. **Writer spill at Pile scale.** Spill runs are unlinked raw u64 arrays sized
   to a range's raw fragment when it exceeds the 2M-value buffer; measure Pile
   skew and, if needed, spill compressed runs to remove the temporary raw
   crest.
8. **Bounded FD integration.** `ReaderPool` is unit-tested, while assembly
   opens fragments sequentially and holds up to `nfrag` unlinked raw run fds
   during the merge (guarded by existing `external_fd_budget`). Add Pile-scale
   FD/thread/heap telemetry.
9. **100 GB / Pile measurement** of chunk sizes, writer/reader memory, and
   assembly throughput; the 45–55 GB budget is currently a projection.
10. **Chunk checksum width.** Per-chunk/header/index checksums are 64-bit FNV;
    journal SHA-256 covers the published artifact. Widen if chunk-level
    authenticity is required.

## 7. Changed files

- `xsa/runtime/bit6/chi_witness_chunks.hpp` (new: format, writer, reader,
  reader pool, conversion/verification)
- `xsa/runtime/bit6/xsa_finish.cpp` (gated `WitnessBitmap` fragment writer,
  chunk-aware `place_witnesses` / `build_sorted_union` / assemble raw count,
  selftest fixture writer)
- `xsa/runtime/pfp/range_fragment.cpp` (gated `build_m5_streaming` union path,
  one-expansion incompatibility guard)
- `xsa/build_tools.py`, `xsa/build.rs` (private compile gate plumbing)
- `xsa/tests/chi_witness_chunks_test.cpp` (new unit/conversion tool)
- `xsa/tests/compressed_chi_chunks.py` (new gate test/check/conversion script)
- `lean/ChiWitnessChunks.lean`, `lean/lakefile.lean` (new core Lean invariant)
- `gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/compressed-chi-chunks/`
  (this receipt)
