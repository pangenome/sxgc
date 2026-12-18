# W39: selection-driven shared occurrence-rank cache, sparse page index, compact selection storage

Base: main `477d8473` (W38). Isolated worktree only; no push/merge, no
Emender/Tier-2/Architecture-B edits. Default product path, pinned artifacts,
journal v4, chi-only writer and tail-v2 are unchanged; every new path remains
private compile+runtime gated (`PFP_LEXICAL_SUPERBAND`,
`PFP_SHAPE_RADIX_DIRECTORY`, `PFP_LEXICAL_SUPERBAND_FULL`,
`PFP_RANK_METADATA_CACHE`).

## 1. What changed

### `xsa/runtime/rolling/occurrence_rank_cache.hpp` (W35 follow-up)

* `XSRKMC01` keeps the exact 32 KiB header / 8 KiB page layout, page/digest
  formulas and all W35 refusals. Header fields through `checksum` keep their
  offsets (`checksum` remains at byte 128); new sparse-index metadata is
  appended after it, inside the already checksummed header region:
  `index_stride, record_index_entries, group_index_entries,
  record_index_offset, group_index_offset, index_field_bytes`.
* Builder writes a deterministic sparse page index at `INDEX_BASE = 512` bytes:
  * record samples: first rank of every `index_stride`-th record page;
  * group samples: `(first type_id, payload offset)` of the first group entry
    starting at or after every `index_stride`-th group page;
  * stride is the smallest power of two whose tables fit the 32,256-byte
    header index region (full 100 MB cache: stride 4, 4-byte entries,
    2,339 record + 2,137 group entries, 26,456 B).
  A zero `index_stride` is accepted as a legacy cache with no index and falls
  back to the previous whole-file streaming.
* Reader validates the index structure on open (`header_index` /
  `index_corrupt` named refusals: stride power of two, entry counts, table
  extents/overlap, monotone record ranks, monotone group `(type, offset)` and
  sentinel ordering) and adds two sparse consumers used by
  `build_rank_maps_cached`:
  * `lookup_records(sorted ranks, out, found)`: touches only record pages
    bracketing requested ranks and validates every decoded record exactly as
    `for_each_record`;
  * `for_each_group_for_types(sorted type ids, fn)`: decodes only group blocks
    whose sampled type range intersects requested types and validates every
    decoded group/RMQ tree exactly as `for_each_group`.
* Optional in-process shared reader window: `Config::shared_mode` (used only by
  the new private full-lab probe, `--shared-cache-pages`) raises the bounded
  window cap to 32,768 pages and uses an O(1) map+list LRU. Default controls
  are unchanged: `cache_pages <= 64` unless `shared_mode`, and
  `--cache-pages 65` still refuses `invalid_control`.

### `xsa/runtime/rolling/lexical_superband.hpp`

* `build_rank_maps_cached` uses the sparse lookups when the cache has an index.
  Rank membership uses a dense `m`-bit bitmap and the cached/base/extra/merged
  sorted vectors are walked linearly instead of doing per-rank binary searches;
  duplicate-record agreement checks and exact-closure fallback for missed types
  are unchanged.
* `XSBANDS2` compact selection reader/writer:
  same exact manifest/header/group fields as `XSBANDS1`, then per-type unsigned
  delta/varint records:
  `id delta, head delta, freq, payload_off delta, word_len, selected_offsets`
  with `width = word_len - (id == terminal_type ? 0 : 8)`. `XSBANDS1` remains
  the default and is byte-identical to the W33 receipt. `load_selection_file`
  and the new streaming `SelectionStream` auto-detect both formats.
* `SuperbandView::open_columns` factory gives the selection-driven cache builder
  a column-only view for the exact closure without a vocab/refs scan or band
  manifest.
* `require(bool, const char*)` overload avoids temporary `std::string`
  construction on hot validation paths.

### `xsa/runtime/rolling/lexical_superband_full.hpp` / `lexical_superband_full_lab.cpp`

* `select-all --compact-selection` writes each band's compact file directly
  from its `TypeSel` temp file (streamed; no full vector materialisation).
* New commands: `convert-selection IN OUT [--compact]`,
  `build-rank-cache-from-selection RAW COLS OUT SEL0 [SEL1 ...]`
  (streams selections, unions type/head/freq groups by dense type id, runs one
  exact closure, builds/verifies one shared cache) and
  `shared-rank-probe RAW COLS CACHE [--shared-cache-pages N] SEL...`
  (one in-process `rankcache::Reader` across sequential bands).
* `lexical_superband_full_gate.py` gained optional `--compact-selection` and
  `--shared-rank-cache` flags (default path unchanged) and records per-band
  cache lines/aggregate working-set cache metrics.
* `shape_radix_directory_gate.py` adds the new private gate script to its
  `allowed_private` source-scan set (no product source exempted).
* `lean/SuperbandRankCache.lean` adds core-Lean sparse-index entry/byte/fit and
  sample-order invariants; no Mathlib, no new axioms.

## 2. Exactness

* Full W33 100 MB gate re-run with compact selections + one shared cache:
  **pass**; 12 bands, 100,000,504 rows, 38,647,521 runs, row SHA
  `a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3`; all seven
  stitched members equal the single-group oracle; 11 fresh + 1 terminal
  boundary, 1,752 cross-group m13 repairs; chi union/chunks and tail-v2 fold
  equal; 25 refusals.
* Canonical container pin preserved exactly:
  **`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`**,
  **91,598,584 bytes**, `pin_exact=true`, also equal to
  `/tmp/range-summary-100m/assembled.index`.
* All 12 compact selection files reconstruct byte-identical `XSBANDS1` files;
  default `select-all` without `--compact-selection` is byte-identical to all
  12 W33 receipt selection files (1,329,240,017 B).
* Rebuilding the shared cache from compact selections and from `XSBANDS1`
  selections produces byte-identical caches (`ca725f47…`, 146,677,760 B),
  matching the full-gate build; `verify-rank-cache` passes all 17,901 pages.
* Sparse-index tiny-band `[empty,02)` manifest and rows equal the no-cache
  path (`rows_sha256 64d6b7a5472a7c01033226a081174444a0aa6cd200545424ac581b67e5d9bb3b`).
* W35 gate re-run: **100 MB** pass (rows `fe8f55f1…`, 20 refusals) and
  **1 GB** pass (rows `e4bd9c72…`, 2 refusals). Default `cargo build/test -p xsa`
  and `lake build LexicalSuperband LexicalSuperbandMultiband
  ShapeRadixDirectory SuperbandRankCache` pass. Default W33 smoke gate passes
  with the same pin.

## 3. Measured results (100 MB W33 full corpus unless stated)

Host timings are directional (shared host, varying load); every run records
wall/RSS. Baseline W33 numbers are from `../lexical-superband-full-w34-w35-integration/w33-full-100m/summary.json`.

### Selection storage

| | bytes | notes |
|---|---:|---|
| `XSBANDS1` (baseline/default) | 1,329,240,017 | 23,735,396 records at 56 B |
| `XSBANDS2` compact (`--compact-selection`) | 145,032,347 | **9.17× smaller** (10.9% of v1) |
| select-all finalize_s compact vs baseline | 1.33 vs 3.31 | streamed temp→compact writer |

### Shared rank cache and reuse

* File: 146,677,760 B (`ca725f478f00143ebe23e342c518a261264093df5dbc759e2194f55fa2ed21f8`),
  3,170,531 records / 2,689,467 groups / 6,661,792 RMQ values; record pages
  9,353, group pages 8,548; field width 4; index stride 4, 2,339 + 2,137
  entries, 26,456 index bytes.
* Build from 12 selections: selection parse 1.20 s, exact closure 2.18 s,
  write 0.65 s, total build line 4.03 s; timed rebuild wall 5.22 s, peak RSS
  1,056,984 KiB (includes dense union arrays + closure records/groups).
* Full 12-band emit: hits 25,862,317 / misses 0 (100% selected-rank hit rate);
  records_cached 35,813,591 / computed 0; groups_cached 23,735,396; page loads
  314,470 / 2,576,138,240 page bytes (avg 214.7 MB per band, 1.47× cache file
  per band because records are read in two exact passes and groups once).
* Cache bytes are 2.52% of the 5,826,767,296 B aggregate per-band local
  metadata working set. Aggregate metadata is essentially unchanged
  (5,826,767,296 vs baseline 5,826,766,336 B; 100.02× global View scratch):
  the cache replaces inverse/parse/PLCP recomputation and amortises closure
  construction, it does not shrink per-view `RankRec`/RMQ working sets.

### W33 full 100 MB measurements vs baseline

| Metric | W33 baseline | W39 compact+shared cache | Change |
|---|---:|---:|---:|
| selection files | 1,329,240,017 B | 145,032,347 B | −89.1% (9.17× smaller) |
| rank_map_s sum (12 bands) | 39.716 s | 29.606 s | −25.5% (1.34×) |
| view_s sum (12 bands) | 42.644 s | 32.019 s | −24.9% (1.33×) |
| rank_map+view sum + one cache build | 82.360 s | 65.651 s | −20.3% |
| local emit wall sum | 306.454 s | 278.403 s | −9.2% (host-directional; expand dominates) |
| local emit max RSS | 1,252,948 KiB | 1,507,944 KiB | +255 MiB (cached group/record temporaries) |
| local metadata sum | 5,826,766,336 B | 5,826,767,296 B | +960 B |
| cache bytes | — (W35 pair caches 2–28.7 MB) | 146,677,760 B | one cache for all 12 bands |
| working disk before final | 2,403,299,803 B | 1,366,016,709 B | −43.2% (−1.04 GB net) |
| final container | 91,598,584 B / `ee8d83b1…` | 91,598,584 B / `ee8d83b1…` | exact |

Per band (cache arm; all rows/manifests exact):

| band | rows | types | ranks | rank_map_s | view_s | wall_s | RSS MiB | cache pages | cache MB | hits/misses |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 0 | 9,867,574 | 2,110,933 | 2,289,865 | 2.518 | 2.736 | 28.815 | 1440 | 26,296 | 215.42 | 2,289,865/0 |
| 1 | 9,918,952 | 2,238,084 | 2,443,558 | 2.561 | 2.778 | 28.452 | 1473 | 25,986 | 212.88 | 2,443,558/0 |
| 2 | 9,909,296 | 1,752,164 | 1,898,453 | 2.270 | 2.444 | 24.941 | 1290 | 26,226 | 214.84 | 1,898,453/0 |
| 3 | 9,486,571 | 2,186,327 | 2,396,246 | 2.500 | 2.711 | 25.272 | 1462 | 25,998 | 212.98 | 2,396,246/0 |
| 4 | 2,633,682 | 1,352,688 | 1,437,230 | 1.964 | 2.106 | 8.886 | 1101 | 26,895 | 220.32 | 1,437,230/0 |
| 5 | 9,968,484 | 2,204,955 | 2,419,202 | 2.584 | 2.793 | 27.198 | 1461 | 26,003 | 213.02 | 2,419,202/0 |
| 6 | 9,968,788 | 2,190,233 | 2,403,248 | 2.533 | 2.742 | 27.043 | 1454 | 25,973 | 212.77 | 2,403,248/0 |
| 7 | 9,612,860 | 2,204,355 | 2,416,215 | 2.568 | 2.782 | 25.695 | 1471 | 25,947 | 212.56 | 2,416,215/0 |
| 8 | 6,826,186 | 1,987,226 | 2,156,186 | 2.401 | 2.610 | 19.589 | 1378 | 26,296 | 215.42 | 2,156,186/0 |
| 9 | 8,777,311 | 2,146,492 | 2,341,663 | 2.725 | 2.965 | 25.088 | 1448 | 26,140 | 214.14 | 2,341,663/0 |
| 10 | 9,929,700 | 2,213,153 | 2,437,855 | 2.899 | 3.137 | 28.264 | 1457 | 25,829 | 211.59 | 2,437,855/0 |
| 11 | 3,101,100 | 1,148,786 | 1,222,596 | 2.084 | 2.214 | 9.160 | 987 | 26,881 | 220.21 | 1,222,596/0 |

### Sparse index behavior (honest split)

* **Sparse/partial probe** (`[empty,02)`, 9 types/9 ranks): cache manifest and
  rows equal no-cache; **71 page loads / 581,632 B** of 17,901 cache pages
  (0.40% of file pages); rank_map_s 0.001931 vs 0.127564 (**66×**), view_s
  0.027555 vs 0.154454 (5.6×), wall 0.04 vs 0.16 s.
* **Dense W33 bands**: each band selects 1.22–2.44 M ranks (39–77% of m=3.17 M)
  and its closure covers 2.50–3.09 M cached rank records (79–97% of the union
  cache's 3.17 M records), plus 1.15–2.24 M types (43–83% of its 2.69 M
  groups), scattered across the global rank/type order. Almost every page has
  at least one needed record/group, so sparse lookup touches 25,829–26,895
  pages per band vs 27,254 pages for a full stream (two record passes + one
  group pass), i.e. only 1.3–5.2% page skipping; the gain on these dense bands
  comes from the shared one-shot closure and the faster consumer, not from
  large page skipping.
* **Partial W35 pair (100 MB)** shows the intended sparse savings: B with
  partial cache A 6,101 → **4,485** page loads (−26.5%, 49.98 → 36.74 MB) and
  B with union cache 6,123 → **4,637** (−24.3%); prefix full hit 425 → 415.
  W35 1 GB re-run remains exact; its smaller A cache skips modest pages
  (A 2,266→2,200, B partial 2,266→2,235, B full 2,987→2,941).
* **In-process shared reader probe** (12 bands, one `rankcache::Reader`):
  8-page window = 314,470 loads / 2,576.14 MB; 20,000-page window =
  **17,901 loads / 146.64 MB** (every cache page loaded exactly once, 17.6×
  fewer page bytes), rank_s 28.56→27.67 s, wall 31.26→30.71 s, RSS
  1.53→1.69 GB. Page loading is not the dominant cost; record/group decode and
  RMQ validation still run per band.

### W35 regression

* 100 MB: pass, rows `fe8f55f102f91e15…`, prefix cache 2,088,960 B / 58,776
  records / 24,920 groups, 20 refusals (`w35-100m/`).
* 1 GB: pass, rows `e4bd9c7257c1be54…`, prefix cache 19,816,448 B / 567,645
  records / 227,571 groups, rank_map 19.13×, view 7.09×, 2 refusals
  (`w35-1g/`; host-directional speedups).

## 4. Named W39 refusals

`summary.json["refusals"]` records:
`index_stride_not_pow2` → `header_index`, `record_index_rank_zero` →
`index_corrupt`, `group_index_offset_out_of_range` → `index_corrupt`,
and full-lab runtime gate missing `PFP_RANK_METADATA_CACHE=1` → rc 75 named.
W35's 20-refusal matrix (including `cache_pages` 0/65, credit shortfall, cap,
header/page/digest/geometry/record/group corruptions) still passes verbatim.

## 5. Limits / remaining work

* Sparse index helps sparse/partial subsets strongly, but W33 full bands are
  dense in global rank/type order; per-band page skipping is small (1.3–4.6%).
  A per-band cache layout or type-blocked cache could trade shared size for
  locality; not attempted here.
* Aggregate W33 local metadata remains ~100× global View scratch; the cache
  stores 146.68 MB for all 12 bands but per-view `RankRec`/RMQ working sets are
  unchanged. Cache-arm peak RSS increased ~255 MiB over baseline.
* Compact `XSBANDS2` shrinks selection disk 9.17× and streams into cache build,
  but `manifest`/`emit-local` still materialise a band's `TypeSel` vector when
  reconstructing `SelectionInput` (peak RSS comparable to `XSBANDS1`).
* No default/100 GB/Pile activation. W28/W29/W32/W34 full 1 GB gates were not
  re-run in this receipt; their shared non-cache code is unchanged and the W33
  full gate exercises W28 sequential emit, W29 carry/continuation probes,
  W30 selector parity and W35 cache gates 100 MB + 1 GB.

## 6. Reproduce

```
# W33 full 100 MB gate with compact selection + one shared cache
python3 xsa/tests/lexical_superband_full_gate.py --profile 100m \
  --work /tmp/w39-full \
  --evidence gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/superband-selection-rank-cache/full-100m \
  --compact-selection --shared-rank-cache

# Focused W39 gate (reuses the full work dir or runs it end-to-end without --reuse-full-work)
python3 xsa/tests/superband_selection_rank_cache_gate.py --profile 100m \
  --work /tmp/w39-probes \
  --evidence gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/superband-selection-rank-cache \
  --reuse-full-work /tmp/w39-full

# W35 regression gates
python3 xsa/tests/superband_rank_cache_gate.py --profile 100m --compile \
  --work /tmp/w39-w35-100m \
  --evidence gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/superband-selection-rank-cache/w35-100m
python3 xsa/tests/superband_rank_cache_gate.py --profile 1g --compile \
  --work /tmp/w39-w35-1g \
  --evidence gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/superband-selection-rank-cache/w35-1g
```
