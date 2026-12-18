# W35: bounded persistent occurrence-rank metadata cache across lexical superbands

Base: main `950ecb5b` (W34). Isolated worktree only; no push/merge, no
Emender/Tier-2/Architecture-B edits. Default product path, pins, journal v4,
tail-v2 and all accepted artifacts are unchanged. The cache is behind a new
private compile+runtime gate:

```
compile: -DPFP_RANK_METADATA_CACHE   (private header/lab only)
runtime: PFP_RANK_METADATA_CACHE=1   (lab refuses otherwise with exit 75)
```

`xsa/runtime/rolling/occurrence_rank_cache.hpp` is included only by the
private lexical-superband path when `PFP_RANK_METADATA_CACHE` is defined; no
default source, `xsa` command or build script references it. The existing
W28/W29/W32/W34 gates compile without this gate and their exact manifests,
rows, group members, carry, chi/chunks, tail-v2 and refusals are preserved.

## 1. What the cache stores

The W32 `SuperbandView::build_rank_maps` rebuilt the touched local rank map by
two full `inverse` scans with binary search, a full `parse.u64` position scan
and per-slice PLCP/RMQ construction (7.2 s `view_s` at 1 GB in the W32
receipt). W35 persists that exact metadata across adjacent/overlapping slices.

Keyed by touched **type / head-rank groups and global ranks**, the cache stores
for every needed rank (selected ranks, their rank-1 predecessors, every
selected rank's successor and successor-1):

* exact global `rank`, `ordinal`, text `position`, `successor` and `type_id`;
* exact `previous_lcp` (PLCP) whenever rank-1 is also in the closure (rank 1 ->
  0), otherwise a width-correct invalid sentinel;
* for each selected type group, the exact local **RMQ segment tree** over the
  group's PLCP values (`2 * next_pow2(freq)` values), which is what the local
  same-group `lce` path consumes.

No row/sideband/transport/runs spool, global `View`, global `Route` or global
postings are stored. The cache file contains only the touched occurrence-rank
records and group RMQ trees.

## 2. File format, bounded reader and builder

`XSRKMC01` version 1, deterministic and checksummed:

* 32 KiB header region: magic, version, page/header sizes, field width
  (`4` bytes when `n,m,k < 2^32-1`, else `8`), record/group counts, geometry
  (`n,m,k,terminal_type`), whole data-page FNV-1a digest and header checksum;
* 8 KiB pages with 40-byte `XSRKPG01` headers (kind, absolute page index,
  payload bytes, FNV-1a page checksum): record pages (6 fixed fields:
  `rank, ordinal, position, successor, type_id, plcp`; sorted strictly by rank)
  followed by group pages (variable-length entries sorted by type id/head:
  `type_id, head, freq, base`, then the `2*base` RMQ tree values, decoded across
  page boundaries);
* exact extents: `32768 + (record_pages + group_pages) * 8192`.

The reader uses one `O_RDONLY|O_NOFOLLOW` fd and a bounded LRU page window
(`--cache-pages`, default 8, max 64, or `PFP_RANK_CACHE_PAGES`) under an
optional byte credit (`--credit` / `PFP_RANK_CACHE_CREDIT`; credit shorter than
the window refuses with `credit_shortfall`). The builder enforces an optional
total size cap (`--max-cache-bytes` / `PFP_RANK_CACHE_CAP`) and unlinks partial
output on refusal. All refusals are named on stderr
(`PFP_RANK_METADATA_CACHE_REFUSED kind=...`).

`SuperbandView(..., rank_cache)` reads the cache sequentially with the bounded
window during `build_rank_maps`:

* pass 1 loads records for the selected ranks and their rank-1 predecessors;
* pass 2 loads successor/successor-1 records;
* covered type groups contribute their exact records and cached RMQ trees;
* uncovered (missed) type groups are computed with the same exact closure
  routine (bitmap-indexed inverse scans + one parse stride scan + PLCP/RMQ);
  duplicates are checked for exact field agreement;
* all manifest/boundary/end-boundary/carry/stitch semantics are unchanged.

The cache build command (`build-rank-cache RAW COLS DIR OUT LO1 HI1 ...`) takes
one or more complete-finite-key intervals, unions their selected type groups,
computes one exact closure and writes the deterministic file.

The local RMQ was also normalised from one slice-wide segment tree over
`sel_plcp` to per-head-group trees built from each rank's PLCP (shared by the
no-cache and cached paths). This preserves exact same-group LCE values while
removing the slice-wide RMQ/sel_plcp arrays; local metadata is 8.24 -> 8.35 MB
at 100 MB (+105 KB due per-group RMQ refs) and 79.63 -> 77.40 MB at 1 GB
(-2.23 MB). The cache does not otherwise shrink the per-view `RankRec` working
set; it eliminates inverse/parse scans and PLCP recomputation.

## 3. Measured results

Host timings are directional (shared host, varying load, not a controlled
speed claim); every run records wall and peak RSS in `summary.json`.
"Current" is the same worktree without `--rank-cache` (no cache path), so the
comparison isolates the cache.

### Cache build / determinism / verification

| Fixture | interval(s) | records | groups | RMQ values | file bytes | record/group pages | field B | closure s | write s | build sha256 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 100 MB | `[empty,0a)` | 58,776 | 24,920 | 56,426 | 2,088,960 | 174 / 77 | 4 | 0.354 | 0.008 | `9cb3732e…` |
| 1 GB | `[empty,0a)` | 567,645 | 227,571 | 596,210 | 19,816,448 | 1,675 / 740 | 4 | 5.321 | 0.077 | `2bf57c33…` |
| 100 MB | pair A `[empty,0a10)` | 885,706 | 292,341 | 613,310 | 28,606,464 | 2,613 / 875 | 4 | 1.582 | 0.108 | — |
| 100 MB | pair A+B | 888,699 | 293,585 | 615,804 | 28,712,960 | 2,622 / 879 | 4 | 2.668 | 0.127 | — |
| 1 GB | pair A `[empty,0920)` | 318,875 | 117,377 | 313,058 | 10,887,168 | 941 / 384 | 4 | 5.013 | 0.048 | — |
| 1 GB | pair A+B | 419,246 | 158,721 | 410,022 | 14,368,768 | 1,237 / 513 | 4 | 5.796 | 0.065 | — |

Each prefix cache was built twice and is byte-identical. `verify-rank-cache`
validates every page checksum, the whole digest, record order/extents, group
order/extents and RMQ tree min structure (100 MB: 502 page loads / 4.11 MB;
1 GB: 4,830 page loads / 39.57 MB, including the verification re-read).
Build `closure_s` includes the directory selection plus the closure pass; it is
paid once per cache file and is comparable to (slightly below) one legacy
rank-map build at 1 GB.

### W32 prefix superband `[empty,0a)` — local Route/Emit exactness and cost

Rows are byte-identical to the current path and to the pinned W32/global
oracle row SHA-256 (`fe8f55f1…` 100 MB, `e4bd9c72…` 1 GB); manifests are
identical after excluding runtime scratch; the 100 MB `view-oracle` with cache
has `mismatches=0` over 27,589 selected + 31,187 outside ranks and 55,667 LCE
checks.

| Fixture | run | rank_map_s | view_s | total_s | wall s | peak RSS MiB | local metadata B | raw LCE calls | outside prev-LCP calls |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 MB | current | 0.445 | 0.519 | 0.666 | 0.68 | 334 | 8,346,408 | 35,996 | 5,523 |
| 100 MB | cache full hit | 0.050 | 0.127 | 0.283 | 0.29 | 226 | 8,346,472 | 2,885 | 0 |
| 1 GB | current | 6.671 | 7.355 | 9.569 | 9.75 | 3,009 | 77,400,648 | 411,642 | 85,341 |
| 1 GB | cache full hit | 0.500 | 1.237 | 3.462 | 3.58 | 2,092 | 77,400,712 | 44,586 | 0 |

Speedups (cache vs current): rank_map_s **8.93×** / **13.34×**, view_s
**4.09×** / **5.95×**, total_s **2.35×** / **2.76×**; peak RSS drops
334→226 MiB and 3,009→2,092 MiB. Cache stats for the full-hit emit: 100 MB
27,589/27,589 selected-rank hits, 58,776/58,776 needed records cached, 24,920
groups cached, 425 page loads / 3.48 MB page bytes; 1 GB 281,716/281,716 hits,
567,645 records cached, 227,571 groups cached, 4,090 page loads / 33.51 MB page
bytes (two record passes + one group pass over the 19.8 MB file).

### W29 pair2 adjacent slices A then B (partial vs union cache)

Manifests, states, rows, carry-in/out checks, production group m1/m4/m7/m10/
m11/m12/m13 stitch and chi concatenation are exact for all arms.

| Fixture | B arm | selected-rank hits / misses | groups cached | records cached / computed | rank_map_s | view_s | wall s | peak RSS MiB |
|---|---|---|---:|---|---:|---:|---:|---:|
| 100 MB | current | — | — | — | 0.358 | 1.325 | 1.36 | 314 |
| 100 MB | partial (cache A) | 3,494 / 1,170 | 3,412 | 14,328 / 3,606 | 0.338 | 1.305 | 1.33 | 306 |
| 100 MB | full (cache A+B) | 4,664 / 0 | 4,656 | 17,934 / 0 | 0.096 | 1.072 | 1.10 | 230 |
| 1 GB | current | — | — | — | 5.571 | 6.253 | 6.81 | 2,566 |
| 1 GB | partial (cache A) | 52,918 / 45,439 | 41,986 | 137,527 / 102,645 | 6.433 | 7.120 | 7.85 | 2,601 |
| 1 GB | full (cache A+B) | 98,357 / 0 | 83,330 | 240,172 / 0 | 0.208 | 0.905 | 1.37 | 1,734 |

Slice A (full cache hit) is also much faster: 100 MB rank_map 1.200→0.722 s
(peak RSS 505→511 MiB); 1 GB rank_map 5.873→0.266 s, wall 7.74→2.01 s, peak RSS
2,620→1,768 MiB. Stitch is exact on both fixtures: 100 MB pair2 246 blocks,
77 m13 repairs, group sha `5fd82908…`; 1 GB pair2 134 blocks, 92 m13 repairs,
group sha `b10f5ebb…`; carry fields and chi concatenation equal the combined
oracle writer; `carry-check` passes in/out.

**Honest partial-hit limit:** the cache is looked up by streaming the whole
record/group file twice per slice, and any missed type group triggers the exact
closure scan over `inverse`/`parse.u64` (O(m), not O(misses)). When most of a
slice is already cached (A, or union cache for B) the snapshot wins strongly.
When a slice has many missed types (W29 1 GB B with 45,439 of 98,357 selected
ranks missed), the partial arm is neutral-to-slower for emit (6.25→7.12 s
view_s) because it pays both the cache scan and the closure scan; a union cache
built for the work set restores the 6.1× view speedup. Partial is exact, never
wrong.

### Bounded selector metadata (W30 directory, unchanged)

The same gate exercises `select` through the W30 directory with
`PFP_SRDIR_CACHE_PAGES=8 PFP_SRDIR_CREDIT=65536`: 100 MB prefix dispatch 369
page loads / 3.02 MB page bytes, 5.66 MB columns, 0.059 s; credit 1024 is
refused `credit_shortfall`. `SuperbandView` continues to use the directory's
bounded page window/credit; the new cache uses its own separate bounded reader.

## 4. Refusals and corruption matrix (100 MB small cache)

`summary.json["refusals"]` records all 20 named refusals, each with the exact
`kind=` on stderr:

* runtime gate missing -> rc 75; private header compiled without
  `-DPFP_RANK_METADATA_CACHE` -> compile error naming the gate;
* controls: `cache_pages` 0/65 -> `invalid_control`; pages 8 credit 1024 ->
  `credit_shortfall`; `--max-cache-bytes 1024` -> `cache_cap` with no partial
  output file; selector credit 1024 -> `credit_shortfall`;
* corruptions: header magic/version/checksum, page magic/index/checksum,
  truncated, extra byte (`cache_extent`), digest-only with rehashed header
  (`digest_mismatch`), mutated geometry with rehashed header (`geometry`),
  record rank/order (`record_rank_extent`/`record_order`), and group RMQ leaf
  (`group_rmq_corrupt`) with page+digest checksums repaired so only the
  structural validation fires.

No `rows.*`, `sideband.*`, `*.transport` or `*.runs` artifact is created under
the work or evidence tree.

## 5. Existing gates and Lean

Rerun against the refactored `SuperbandView` (no cache): W28 100 MB and 1 GB,
W29 middle 100 MB and 1 GB (`--no-view-oracle --no-paged`), W32 multi-band
100 MB and 1 GB, and W34 combined 100 MB and 1 GB all pass with the receipt
pins (`fe8f55f1…`/`e4bd9c72…`), exact stitch blocks/m13 repairs, carry,
chi/chunks and tail-v2. Exact pass lines and summary JSONs are under
`supporting/`. Default `cargo build --release --locked -p xsa` and
`receipt_tests` pass. `lean/SuperbandRankCache.lean` (registered in
`lean/lakefile.lean`) contains core-Lean-only invariants for field width,
page/group layout, group payload, bounded credit and cap refusals, strict rank
order and PLCP validity; `lake build SuperbandRankCache` passes.

## 6. Limits / remaining work

* No default/100 GB/Pile activation; all new paths remain private compile and
  runtime gated. No one-day or full-corpus claim.
* The cache stores only touched type/head-rank groups and records; full-corpus
  coverage would scale with the union of all selected superbands (100 MB/1 GB
  work-set caches here are 2.1–28.7 MB and 19.8 MB). Builds and reads are
  bounded by cache_pages/credit and optional max bytes, but the cache is not a
  full-corpus index.
* Each slice currently streams the whole cache file twice (bounded page window)
  rather than a sparse rank directory; page bytes therefore scale with the
  cache file, not the slice's own rank subset. A sparse page index could cut
  partial-slice page bytes.
* Partial-cache misses recompute exact closure with full `inverse`/`parse`
  scans; incremental cache extension/merge and an in-process shared reader
  across multiple views are not separately wired or gated. Persistent
  cross-process reuse is what the gate proves.
* Local per-view `RankRec` working set is unchanged; only the inverse/parse
  scan, raw LCE/PLCP recomputation and slice-wide RMQ are replaced.
* Broad-partition selector stream fallback and full-corpus multi-superband
  container assembly remain W30/W33 work.

## 7. Reproduce

```
# W35 gate, 100 MB evidence at this directory
python3 xsa/tests/superband_rank_cache_gate.py --profile 100m --compile \
  --work /tmp/w35work/final100 --evidence <this-dir>

# W35 gate, 1 GB evidence under 1gb/
python3 xsa/tests/superband_rank_cache_gate.py --profile 1g --compile \
  --work /tmp/w35work/final1g --evidence <this-dir>/1gb

# Private lab compile (cache gate)
g++ -O2 -std=c++20 -fopenmp -pthread -DPFP_LEXICAL_SUPERBAND \
  -DPFP_SHAPE_RADIX_DIRECTORY -DPFP_RANK_METADATA_CACHE \
  -I xsa/runtime xsa/tests/lexical_superband_lab.cpp -o /tmp/lab_cache

# Example cache build/verify/use
PFP_LEXICAL_SUPERBAND=1 PFP_SHAPE_RADIX_DIRECTORY=1 PFP_RANK_METADATA_CACHE=1 \
  /tmp/lab_cache build-rank-cache /tmp/raw100 /tmp/range-summary-100m/columns \
  /tmp/srdir100/dir.bin /tmp/rank-cache.bin - 0a --verify-cache
PFP_LEXICAL_SUPERBAND=1 PFP_SHAPE_RADIX_DIRECTORY=1 PFP_RANK_METADATA_CACHE=1 \
  /tmp/lab_cache manifest /tmp/raw100 /tmp/range-summary-100m/columns 0a \
  --dir /tmp/srdir100/dir.bin --rank-cache /tmp/rank-cache.bin --out /tmp/man.json
```
