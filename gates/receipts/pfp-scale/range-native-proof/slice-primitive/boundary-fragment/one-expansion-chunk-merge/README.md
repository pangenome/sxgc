# W18: gated one-expansion + compressed chi chunk append/merge compatibility

Base: main `50d6da8c` (W16). Isolated worktree only; no push/merge. No
Emender/Tier-2 or Architecture-B edits. Default build/runtime path, canonical
pins, journal v4, chi-only writer, tail-v2 contract and chi-only group log are
unchanged; both one-expansion and compressed chi remain private gated:

```
compile: XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1 XSA_BUILD_PARALLEL_ROUTE_REFINE=1
         XSA_BUILD_COMPRESSED_CHI_CHUNKS=1
runtime: ONE_EXPANSION_PROTOTYPE=1
         PFP_COMPRESSED_CHI_CHUNKS=1
```

## 1. What changed

### Chunk append/merge API (`xsa/runtime/bit6/chi_witness_chunks.hpp`)

`chi_chunks::merge_sealed_with_extras(sealed, out, corpus_n, feed_extras, cfg)`
flows the sealed fragment's sorted unique values plus a caller-supplied witness
stream (which may be several bounded batches and may contain duplicates or
values overlapping the sealed set) into a fresh canonical chunk Writer. Each
extra occurrence is added individually, so the merged `raw_count`, sorted-raw
checksum, unique count/checksum, zero-witness representation and canonical
chunk position partitions are exact. Canonical chunk boundaries depend only on
the sorted unique sequence and writer config, so output bytes equal a single
Writer over the combined raw multiset, independent of the phase split.
`merge_sealed_with_values` is the bounded-vector wrapper.

The sealed fragment must be duplicate-free (`raw_count == unique_count`).
The immutable chunk index stores only aggregate per-chunk raw counts and the
sorted-raw checksum, not per-value multiplicities, so an exact combined sorted
raw checksum cannot be reconstructed for a duplicate-bearing sealed fragment
when new values interleave. That case is refused by name:
`chi chunk sealed fragment carries duplicate multiplicities and cannot be
merged exactly (<path>)`. Measured 100 MB / 1 GB phase-1 ordinary fragments
are duplicate-free on every range (`XSA_FINISH_CHI_CHUNKS raw == unique`), so
this precondition holds at both measured scales and is asserted by the gate.

`merge_sealed_chunk_atomic(sealed, corpus_n, extras, cfg)` is the helper entry
point. With an empty extra set it verifies the sealed fragment in place
(`Reader::verify_full`) and adopts it unchanged, preserving a duplicate-bearing
raw multiset or zero-witness file without rewriting it. With a non-empty extra
set it writes the canonical merged file to `sealed + ".merge-tmp"`, validates
the result (`Reader::verify_full` on the new file plus raw-count reconciliation),
and atomically renames it over the sealed path. The sealed file is never
reopened with `O_TRUNC`; on any refusal the sibling temporary is removed
(`TempGuard`), and stale temporaries are removed before phase-1 output too.

### Gated combined path (`xsa/runtime/pfp/range_fragment.cpp`)

The W15/W16 explicit refusal
(`one-expansion deferred witness append is incompatible with
PFP_COMPRESSED_CHI_CHUNKS=1`) is removed. Under the combined runtime gates the
chi-only writer child already produces a valid sealed phase-1 chunk file of
ordinary witnesses (`WitnessBitmap::SPARSE_FILE` -> `chi_chunks::Writer` ->
`flushFragment`). The helper's `resolve_one_expansion_writer` now:

- validates phase-1 `corpus_n` and `raw_count == capsule.ordinary`;
- resolves the bounded deferred set + terminal finish clamp exactly as in the
  raw path (`chi_transducer::resolve` + `finish_clamp`, state/ref-count checks);
- calls `chi_chunks::merge_sealed_chunk_atomic` with the writer config from the
  shared environment, produces the final canonical chunk file at
  `full/range.G/chi`, and verifies merged raw count and file size;
- keeps the same exact writer-carry state validation/resave and journal v4 /
  chi-only / tail-v2 group hashing (the coordinator hashes the final chunk chi);
- logs `ONE_EXPANSION_CHUNK_MERGE` per range (gate-off and raw one-expansion
  paths emit no such line).

The writer child path itself is unchanged: it builds the phase-1 chunk file and
returns the bounded capsule (96-byte header + trivially copyable summary/state);
no corpus-proportional memory or spool is introduced. Only the bounded deferred
set per column (transducer resolution) and one range-sized sibling temporary
during merge are used; the temporary is renamed away on success and unlinked on
refusal. Chunk-native assembly (`build_m5_streaming`, W16) consumes the final
chunk files unchanged.

## 2. Exact outputs and measured disk

All runs use the real 100 MB and 1 GB fixtures with the same inputs as
W3/W5/W11/W13/W15/W16. Default, one-expansion raw, one-expansion chunk, and
chunk-only runs all exit 0 and hit the exact pins. `fragment`, `tail`,
`chi-carry`, `writer-carry`, `wires`, `trailer`, `index` and m5 are identical
between default and combined runs; `chi` is the only differing artifact, and
the final chunk files are byte-identical to converting the default raw chi
fragments (`16/16` at 100 MB, `142/142` at 1 GB).

| Scale | pin SHA-256 / bytes | groups | raw multiset | distinct | duplicates |
|---|---|---:|---:|---:|---:|
| 100 MB | `ee8d83b1...0a9c` / 91,598,584 | 16 | 29,716,347 | 29,716,347 | 0 |
| 1 GB | `5aa10bac...ee8b` / 846,903,896 | 142 | 283,296,927 | 283,296,927 | 0 |

| Scale / geometry | raw chi bytes | phase-1 chunk bytes | final chunk bytes | saved | ratio | final chunks |
|---|---:|---:|---:|---:|---:|---:|
| 100 MB g16 w16 L16 target 1M | 237,730,776 | 28,094,265 | **28,095,643** | **209,635,133 (88.2%)** | 8.461x | 463 |
| 1 GB g160 w64 L64 target 10,000,006 | 2,266,375,416 | 368,776,197 | **368,794,637** | **1,897,580,779 (83.7%)** | 6.145x | 4,401 |

Work-tree totals (range-fragment subtree):

- 100 MB: default 446,635,920 B; one-expansion raw 446,639,521 B; combined
  chunk 237,009,427 B; chunk-only 237,003,750 B.
- 1 GB: default 4,277,988,175 B; combined chunk 2,380,474,406 B.

Writer split (exact):

| Scale | events | ordinary (phase-1) | deferred | finish | total | chunk merges | adopted |
|---|---:|---:|---:|---:|---:|---:|---:|
| 100 MB | 38,647,521 | 29,714,597 | 1,745 | 5 | 29,716,347 | 16 | 0 |
| 1 GB | 368,036,627 | 283,282,522 | 14,405 | 0 | 283,296,927 | 142 | 0 |

`group_hash_bytes` falls with the chunk artifact (100 MB 338,853,229 ->
129,218,096; 1 GB 3,226,866,476 -> 1,329,285,697). Assembly stays chunk-native:
`XSA_CHI_CHUNKS_LAYOUT` reports the exact raw/chunk sums above and
`XSA_CHI_CHUNK_MERGE` reports bounded windows (100 MB: 16 reader fds, 1,024
windows, 8,192 B max block, 16,777,216 B cursor credit; 1 GB: 142 reader fds,
9,088 windows, 148,897,792 B credit against the 1,006,632,960 B budget).
`BOUNDARY_FULL_M5` is identical to default (`raw=chi=29,716,347` / `283,296,927`,
overlaps 0).

Wall/RSS (`/usr/bin/time -v`, shared host, not an isolated-machine claim):

| Run | wall s | user CPU s | sys CPU s | max RSS KiB |
|---|---:|---:|---:|---:|
| 100 MB default (all-flags binary, runtime off) | 16.42 | 191.36 | 7.19 | 2,959,780 |
| 100 MB one-expansion raw | 16.73 | 181.55 | 7.18 | 3,007,248 |
| 100 MB one-expansion chunk | 17.51 | 188.83 | 7.49 | 3,120,244 |
| 100 MB chunk-only | 16.83 | 195.89 | 7.02 | 2,959,420 |
| 1 GB default (runtime off) | 100.10 | 3,492.51 | 220.62 | 40,015,952 |
| 1 GB one-expansion chunk | 108.43 | 3,425.56 | 223.15 | 40,705,100 |

## 3. Validation evidence

- `xsa/tests/compressed_chi_chunks.py unit` ->
  `CHI_CHUNKS_SELFTEST_PASS roundtrips=108 determinism=136 queries=2400
  refusals=22 pool_fd_bound=3 zero_witness=1 union=1 cursor_windows=38025
  cursor_merges=7060 append_merges=6 append_determinism=4`. New append/merge
  cases cover duplicates within and across batches, overlap with sealed values,
  zero-witness adoption/merge, multiple sequential and streamed deferred
  batches, byte determinism against a single-phase Writer across 4 chunk-value
  configs, cursor reuse over merged chunks, and 4 named refusals (duplicate
  sealed, corrupt sealed payload, extra out of corpus extent, same-path core).
- `xsa/tests/one_expansion_chunk_gate.py` on fresh 100 MB default + one-expansion
  raw + combined chunk trees -> `ONE_EXPANSION_CHUNK_GATE_PASS groups=16
  pin=ee8d83b1d41a9cca ... exact_artifacts=64/64
  contexts_text_at_zero=16/16 chi_raw=29716347 ... chunk_bytes=28095643 ...
  ordinary=29714597 deferred=1745 finish=5 total=29716347
  journal_v4_chi_only_tail_v2=1 no_group=1 no_spool=1 no_temp=1`
  (`tests/gate-100m.log`). Per-range chunk files verify exact raw multiset
  against default raw chi via `chi_witness_chunks_test verify` and are
  byte-identical to the canonical default convert (`16/16`).
- Same gate on fresh 1 GB default + combined chunk trees ->
  `ONE_EXPANSION_CHUNK_GATE_PASS groups=142 pin=5aa10baceb00b657 ...
  exact_artifacts=568/568 contexts_text_at_zero=142/142
  chi_raw=283296927 ... chunk_bytes=368794637 ...
  ordinary=283282522 deferred=14405 finish=0 total=283296927
  journal_v4_chi_only_tail_v2=1 no_group=1 no_spool=1 no_temp=1`
  (`tests/gate-1g.log`), with `142/142` canonical byte identity.
- Exact/rank-window fixture combined run: both ranges merge cleanly (fallback
  policy unchanged), `ONE_EXPANSION_WRITER`/`ONE_EXPANSION_CHUNK_MERGE` log
  `range_id=0 ordinary=3 deferred=4 finish=0 raw=7` and
  `range_id=1 ordinary=52451 deferred=127 finish=7 raw=52585`
  (`tests/exact-fixture-combined.log`).
- Gate isolation:
  * default binary compiled with no private gates reproduces the 100 MB pin and
    zero one-expansion/chunk lines (`tests/default-binary-isolation.log`);
  * all-flags binary with runtime gates off reproduces the pin and default
    silence (covered by the gate check);
  * all-flags binary with only `ONE_EXPANSION_PROTOTYPE=1` (chunk runtime off)
    produces raw u64 chi, exact pin, no chunk lines;
  * all-flags binary with only `PFP_COMPRESSED_CHI_CHUNKS=1` (one-expansion off)
    produces the exact pin, no one-expansion lines, and chunk chi bytes
    byte-identical to the combined one-expansion path (`16/16`,
    `tests/chunk-only-isolation.log`);
  * `build_pfp.py` passes on the default/all-flags binary with runtime gates off
    (`tests/build-pfp-default.log`); `cargo test --release --locked -p xsa
    receipt_tests` passes 2 tests (`tests/cargo-test-receipt.log`).
- Builds: all compile flags (`XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1
  XSA_BUILD_PARALLEL_ROUTE_REFINE=1 XSA_BUILD_COMPRESSED_CHI_CHUNKS=1`) and
  default (no private gates) both build cleanly
  (`tests/build-all-flags.log`, `tests/build-default.log`).
- Refusal/corruption evidence:
  * assembly consuming a bit-flipped final chunk chi refuses
    `BOUNDARY_LAB_FATAL: chi chunk checksum mismatch (chunk 0; <path>)`
    (`tests/assembly-corrupt-refusal.stderr`);
  * resume after appending a byte to a final chunk chi refuses
    `range-fragment resume refused: group 0 chi <path> truncated/size changed`
    (`tests/resume-corrupt-size-refusal.stderr`);
  * resume after a same-size payload bit flip refuses `... SHA-256 changed`
    (`tests/resume-corrupt-sha-refusal.stderr`); restoring the file resumes and
    adopts all 16 groups (`tests/resume-ok.stderr`);
  * no `.merge-tmp`, `*.chi-*`, group, or spool artifacts remain after success
    or refusal (unit + gate checks).
- `xsa/tests/one_expansion_test.cpp` still passes `ONE_EXPANSION_TEST_PASS
  cases=5 failures=0` (`tests/one-expansion-test.log`).

## 4. Lean invariant

`lean/ChiWitnessAppend.lean` (registered as `lean_lib ChiWitnessAppend`) proves
the exact raw multiplicity invariant for merging a duplicate-free sealed
sequence with an extra witness stream:

- `count_le_one_of_nodup` / `count_eq_indicator_of_nodup` — a duplicate-free
  sealed sequence contributes at most one raw occurrence per value and its
  count is exactly the membership indicator;
- `merge_count` — merged raw multiplicity = sealed indicator + extra occurrence
  count;
- `merge_raw_length` — merged raw count is the additive sealed + extra sum;
- `merge_mem_iff` — merged membership is the union of the position sets.

Core Lean only: no Mathlib, no `sorry`, no new axioms (`[propext,
Classical.choice, Quot.sound]`; `tests/lean-build.log`,
`tests/lean-axioms.log`).

## 5. Remaining gaps

1. Duplicate-bearing sealed phase-1 chunk fragments refuse further merging by
   name (format stores aggregate per-chunk raw counts + sorted-raw checksum, not
   per-value multiplicities). Measured 100 MB/1 GB phase-1 ordinary fragments
   are duplicate-free on every range; a corpus producing duplicate ordinary
   emissions would need a multiplicity-bearing chunk encoding.
2. Legacy `xsa_finish --assemble` remains chunk-native for the union but keeps
   its existing per-range raw u64 replay parts for write_chi/for_each_sorted
   (W16 gap unchanged).
3. Assembly validates header/index geometry, chunk payload checksums, body
   checksum and decoded cursor structure; the whole-sequence unique checksum is
   verified by `Reader::verify_full` in the merge API and by canonical convert
   in the gate, not re-decoded a third time during assembly.
4. Non-sorted bucket path remains chunk-aware through `place_witnesses` and was
   not benchmarked at 1 GB/100 GB.
5. Journal v4 keeps no chi-format field; resume verifies chunk artifact SHA-256
   and mixed raw/chunk directories are refused by chunk-reader magic/version at
   assembly (W16 gap unchanged).
6. Per-value multiplicities are not stored; exact multiplicity queries need
   run-length chunks.
7. Writer spill files remain unlinked raw u64 runs at Pile scale.
8. No 100 GB/Pile run; the 45-55 GB chi budget remains a projection.
9. Per-chunk/header/index checksums remain 64-bit FNV; journal SHA-256 covers
   the published artifact.
10. `build_pfp.py` passes on the default/all-flags default-runtime binary; the
    combined one-expansion+chunk runtime is exercised through the range-native
    fragments route. The legacy opt-out branch inside `build_pfp.py` refuses
    under `ONE_EXPANSION_PROTOTYPE=1` because one-expansion requires a private
    chi-only group writer (pre-existing gate scope).

## 6. Changed files

- `xsa/runtime/bit6/chi_witness_chunks.hpp` (new merge/append API: streamed
  sealed+extras canonical merge, bounded values wrapper, atomic adopt/rename,
  duplicate-bearing refusal, temp cleanup)
- `xsa/runtime/bit6/one_expansion_capsule.hpp` (comment updated for the raw vs
  chunk replacement paths)
- `xsa/runtime/pfp/range_fragment.cpp` (gated combined helper resolve through
  `merge_sealed_chunk_atomic`, phase-1 metadata checks, chunk merge log, stale
  temp cleanup)
- `xsa/tests/chi_witness_chunks_test.cpp` (append/merge unit coverage and
  refusals)
- `xsa/tests/one_expansion_chunk_gate.py` (new combined gate/exactness check)
- `lean/ChiWitnessAppend.lean`, `lean/lakefile.lean` (new core Lean invariant)
- `gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/one-expansion-chunk-merge/`
  (this receipt)
