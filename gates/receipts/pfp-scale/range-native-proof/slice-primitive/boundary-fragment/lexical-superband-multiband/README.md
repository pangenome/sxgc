# W32: multi-band lexical superband, W30 directory selector, sparse local rank pages

Base: main `d6b0967c` (W30 merged). Isolated worktree only; no push/merge. No
Emender/Tier-2/Architecture-B edits. Default build/runtime path, public `xsa`
surface, default geometry, pins, journal v4, chi-only writer, tail-v2 and all
accepted artifacts are unchanged. Everything here is behind the existing
private compile+runtime gates:

```
compile: -DPFP_LEXICAL_SUPERBAND [-DPFP_SHAPE_RADIX_DIRECTORY]
runtime: PFP_LEXICAL_SUPERBAND=1 [PFP_SHAPE_RADIX_DIRECTORY=1]
```

The W28 lab/default product paths remain valid without the W30 gate; the W30
selector path requires both private flags.

## 1. What changed

* **W30 directory as exact selector/shared head-rank path.**
  `xsa/runtime/rolling/lexical_superband.hpp` now accepts an optional
  `srdir` directory path (`SuperbandView(..., dir_path, boundary_probe)`).
  Under `-DPFP_SHAPE_RADIX_DIRECTORY` it runs `srdir::Directory` +
  `srdir::Selector` over the exact complete-finite-key prefix interval instead
  of rescanning all `vocab`/`phrases.ref`. Selected type head-rank groups come
  from the directory's block head table (shared persistent metadata), and
  selection pages are bounded by the directory LRU/cache credit controls
  (`PFP_SRDIR_CACHE_PAGES`, `PFP_SRDIR_CREDIT`). Without the directory the
  original W28 sequential manifest scan remains the exact fallback; broad
  first-byte partitions still use W30's exact `stream_scan` fallback.
* **Manifest contract B preserved exactly.** Selected descriptor/row/type/rank
  fields, strict last-included/first-excluded boundary, equal-key closure,
  shape census partition and row-0 END sentinel match the W28 manifest on the
  same `[empty,0a)` prefix. `srdir::SelectStats` gained additive last/first
  excluded key/type/off tracking; for dispatch selections the manifest uses an
  exact boundary probe (directory census picks the boundary first/second byte,
  then one sequential vocab payload scan finds the minimum excluded complete
  finite key) so `first_excluded_key` is globally exact rather than only
  minimum among touched types.
* **Multi-band local Route/Planner/Emit over `SuperbandView`.** The local lab
  now takes `--target` (descriptor target) and `--emit-slots` (arena capacity)
  and runs the existing flat, serial-refinement Route and the gated
  paged/parallel/lookahead Route over the same local view. A small target
  (4,096) splits the prefix into many local bands and forces local Route
  refinement; the gated arm exercises W13/W14/W21/W24/W25/W27 local
  construction/publish/lookahead/parallel refinement (`PFP_ROUTE_CONSTRUCTION`,
  `PFP_ROUTE_DIRECTORY phase=publish`, `PFP_ROUTE_PARALLEL mode=lookahead`,
  `PFP_ROUTE_LOOKAHEAD`). A `--target 64 --emit-slots 64` arm exercises local
  Planner `exact` jobs / equality successor-rank windows and `PFP_RADIX_NOTE`
  identical-complete-key keeps.
* **Sparse local rank page universe.** `route64::Pages` gained an optional
  `base_ranks` table (populated only when the view exposes
  `sparse_rank_pages`, i.e. `SuperbandView`). Base pages are allocated only for
  selected heads in ascending global-rank order; `Pages::locate` maps the
  compact base ordinal `page - extra` back to the unchanged global rank, so
  refinement/lookahead/emit preserve global rank values and successor
  comparisons while allocating `pages` / `pages_bytes` proportional to the
  slice instead of global `m`. `BasicRoute::heads` uses `v.for_heads` when
  available and `SuperbandView` drops the global-rank `head_bits`/`head_ends`
  arrays (sorted `head_ranks` binary search instead). The default dense
  `rawview::View` path is unchanged (`if constexpr` trait; existing EF/page
  unit tests pass).
* **Shared selector reuse probe.** `multi-select` runs one open `Directory` and
  `Selector` over four intervals/slices, reporting aggregate directory page
  loads/bytes and selected column bytes with a bounded cache (no vocab rescan
  for narrow partitions; one 100 MB dispatch slice reads 5.66 MB of columns
  vs 203 MB full columns).

## 2. Exactness (100 MB and 1 GB)

Main interval `[empty,0a)`, target 4,096 descriptors.

| Fixture | rows | descriptors | local bands | refine splits | lookahead parents/passes/stops | parallel splits | view oracle | rows/artifacts local == global & W28 |
|---|---:|---:|---:|---:|---|---:|---|---|
| 100 MB | 85,781 | 78,718 | 25 | 3 | 1 / 1 / 1 | 3 | 27,589 selected, 31,187 outside, 55,667 LCE, 0 mismatches | yes |
| 1 GB | 952,166 | 787,010 | 330 | 108 | 73 / 73 / 19 (`digit_fallbacks=54`) | 81 | 281,716 selected, 285,929 outside, 538,280 LCE, 0 mismatches | yes |

Rows SHA-256 (local flat == local paged/parallel/lookahead == global oracle ==
W28 receipt): 100 MB `fe8f55f1…`, 1 GB `e4bd9c72…`. The W30 selector manifest
matches W28 on every non-`scratch` field; the no-directory W28 scan fallback
manifest is identical too. Selector battery (both fixtures unless noted):
empty `[empty,00)` 0/0; tiny `[empty,02)` 9/9 (100 MB) and 125/125 (1 GB);
short terminal-key prefix `[1e,1f)` includes `terminal_short_selected=1`
(16,485/16556 and 164,240/165,626); equal-key closure `[K9,K9+00)` 80 shapes,
`[empty,K9)` 3,021 (100 MB), `[K,K+00)` 1, `[empty,K)` 787,009 (1 GB); 100 MB
stream fallback `[09,0c)` exact 1,111,918 descriptors, 203 MB columns.

Production artifacts are byte-identical local vs global oracle on both
fixtures (and match the W28 receipt hashes):

```
100 MB: rows12 1,029,372 B fe8f55f1…; group 55,040 B e1365ca5…; m1 32,176 B
        21,202 runs e7556923…; m4 12 B; m7 256 B; m10 0 B; m11 2,672 B/332
        26adc22b…; m12 240 B/21 f6e26579…; m13 19,336 B/567 a8439b4d…;
        carry 16,552 B a2036302…; chi 15,729 entries 377e0150…; chunks 28,857 B
        eb988885…; tail-v2 12,304 B 0831a448…
1 GB:   rows12 11,425,992 B e4bd9c72…; group 454,136 B dc7cc81a…; m1 284,992 B
        197,848 runs d9257371…; m11 24,752 B/3,092 99cab55e…; m12 1,648 B/194
        c2c89fff…; m13 142,128 B/5,650 69092c41…; carry 16,552 B 3d2cfb7e…;
        chi 145,033 entries 64fe6639…; chunks 266,567 B 830d4d5a…; tail-v2
        114,536 B 631b3d2f…
```

Additional fallback arms: 100 MB tiny `[empty,02)` local rows 10 == global
oracle; exact-job/Planner arm target=emit-slots=64 produces 2,097 bands
(100 MB, `PFP_RADIX_NOTE=8`, `PFP_EQUALITY_SPLIT=8`, `refine_unary=440`,
`refine_keep=8`) and 21,577 bands (1 GB, notes/splits 126 each,
`refine_unary=17,493`, `refine_keep=126`) with rows identical to the main
stream.

## 3. Measurements / VM locality

Selector (W30 dispatch path; no full vocab rescan):

| Fixture | mode | types scanned / k | shapes scanned / D | column bytes / full | directory page loads / bytes |
|---|---|---:|---:|---:|---:|
| 100 MB | dispatch | 24,920 / 2,689,467 (0.93%) | 1,247,556 / 95,434,516 (1.31%) | 5.66 MB / 203.01 MB (0.0279) | 369 / 3.02 MB |
| 1 GB | dispatch | 227,571 / 25,336,659 (0.90%) | 11,480,179 / 938,179,281 (1.22%) | 48.22 MB / 1,951.65 MB (0.0247) | 3,397 / 27.83 MB |

Local vs global oracle working bytes (main arm):

| Fixture | local metadata | global View scratch | ratio | local postings | global postings | ratio | local pages / bytes | global pages bytes | pages ratio |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|
| 100 MB | 8,240,560 B | 58,258,522 B | 0.141 | 133,696 B | 115,542,224 B | 0.00116 | 51,039 pages / 7,984 B | 765,144 B | 0.0104 |
| 1 GB | 79,631,448 B | 647,599,548 B | 0.123 | 1,483,120 B | 1,519,235,248 B | 0.00098 | 469,609 pages / 73,392 B | 7,641,408 B | 0.0096 |

Sparse base pages are `local_base_pages = type_count` (24,920 / 227,571) plus
per-head extra pages; the dense global page universe is `m` ranks plus extras
(3,170,531 / 31,784,026 base pages). Local arena is 3,778,464 B / 37,776,480 B
(global capped oracle arena 96,000,000 B). Local metadata is still dominated by
the per-slice `SuperbandView` rank map (ordinal/position/type/successor for
selected + outside ranks); W30 shared type head-rank groups removed the vocab
rescan but occurrence rank metadata is still rebuilt per slice (see gaps).
Directory multi-slice probe (4 slices, one open Directory, 8-page cache): 100 MB
173,930 descriptors / 18.0 MB columns / 1,117 page loads / 9.15 MB pages;
1 GB 1,738,385 descriptors / 156.7 MB columns / 10,335 page loads / 84.66 MB
pages.

Wall observations (shared host loadavg 47–56 at start; directional only, the
global oracle expands its first full band to supply the prefix):
100 MB local view/flat-total/paged-total 0.514/0.651/0.629 s vs global engine
4.785 s + expand 0.812 s = 5.597 s (1,051,186 rows expanded to emit 85,781);
1 GB local view/flat-total/paged-total 7.176/9.025/9.087 s vs global engine
77.345 s + expand 1.283 s = 78.627 s (1,885 bands, 952,189 expanded rows).
Route-phase VM ledger from `PFP_RADIX_PHASES`: 100 MB local minflt 8,853 /
maxrss 337,920 KiB vs global minflt 7,250 / 222,400 KiB; 1 GB local minflt
81,522 / maxrss 3,041,768 KiB vs global minflt 70,379 / 2,232,832 KiB (local
page-fault/RSS counts include the per-process local view map and directory
reads; not a speed or RSS win claim).

Paged/parallel/lookahead arm (100 MB workers=4; 1 GB workers=16, grant 4 GiB
for the global oracle Route floor): paged directory publish 25/330 bands,
construction wave pages 1/6, `PFP_ROUTE_PARALLEL ... fallback=0`, rows equal to
flat. Exact-job arm rows equal to flat on both fixtures.

## 4. Reproduce / gate

```
python3 xsa/tests/lexical_superband_multiband_gate.py --compile \
  --profile 100m --target 4096 --work /tmp/w32-gate100 \
  --evidence gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/lexical-superband-multiband

python3 xsa/tests/lexical_superband_multiband_gate.py --compile \
  --profile 1g --target 4096 --work /tmp/w32-gate1g \
  --evidence gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/lexical-superband-multiband/1gb
```

Defaults for the two profiles use the same fixtures as W28/W30: 100 MB raw
SHA-256 `3c965f581b46ba72abfd7fee7a0ce2efac5a61cd4dc5725e9253dcebcccc2383`,
columns `/tmp/range-summary-100m/columns`; 1 GB raw SHA-256
`c382daa53d0e66fdc921c32d356961b7e8189ceee0a435bb3b66e06b203ebb61`,
columns `/tmp/rowadm-parallel-16/columns`; W30 directories
`/tmp/srdir100/dir.bin` (`c35513ff…`) and `/tmp/srdir1g/dir.bin`
(`f9294e5f…`). The gate compiles private labs with both gates, checks runtime
gate refusals (exit 75), manifest parity/fallback, selector battery, shared
directory multi-select, exhaustive view oracle, flat/paged/parallel/lookahead
and exact-job/Planner arms, tiny-prefix emit, global oracle rows, production
group/carry/chi/chunks/tail-v2/context artifacts, forbidden spool absence and
working-byte/VM ratios.

Regression checks run with this worktree: W28 `lexical_superband_gate.py`
100 MB pass (rows/group/tail/chi identical), W30
`shape_radix_directory_gate.py --profile synthetic` 44 checks pass (its
private-header reference check now allows the W32 private gated files), default
`finite_route64_test` and `gates/overlap_finite_route64_unit.cpp` pass, core
Lean `lake build LexicalSuperbandMultiband` passes (no Mathlib/sorry/new
axioms).

## 5. Lean invariant

`lean/LexicalSuperbandMultiband.lean` (registered in `lean/lakefile.lean`)
contains core-Lean-only invariants for strict local base-rank ordering, the
sparse page compact ordinal bound/global rank mapping, band descriptor/row
partition sums, complete-finite-key prefix closure and ascending band endpoint
order.

## 6. Remaining gaps / explicit wiring

1. **Occurrence rank metadata is still rebuilt per slice.** The W30 directory
   shares selected type head-rank groups and dispatch/census pages, but each
   `SuperbandView` still builds its sparse `RankRec` ordinal/position/successor
   map and PLCP/RMQ by scanning `inverse`/`parse.u64` (view_s 7.2 s at 1 GB for
   the selected slice, 2.3 s for the tiny slice). A bounded persistent/on-disk
   occurrence metadata cache across adjacent superband slices is not wired
   here; this is the largest remaining local cost.
2. **Directory broad-partition limit unchanged.** W32 uses the W30 selector
   as-is: narrow first-byte partitions use dispatch; common first bytes/deep
   intervals still stream all vocab (`stream_scan` exact, measured `[09,0c)`
   203 MB columns on 100 MB). No depth-2 dispatch or capped-dir mode was added.
3. **Multi-superband assembly not in scope.** This gate still uses a prefix
   `[empty,0a)` with `row_base=run_base=0`, empty left carry and
   `end_boundary=fresh`. Middle-superband carry, boundary m1 block stitching
   and exact continued-run end-boundary remain W29 work; arbitrary non-prefix
   intervals were exercised only at the selector/manifest boundary level
   (empty/tiny/short/equal-key/stream battery), not for container emission.
4. **No default/product activation.** No product build gate, `xsa` command,
   journal/chi/tail-v2/pin change, 100 GB/Pile sizing or matched speed claim.
   Local `Pages` sparse mapping and `for_heads` are compile-time traits only
   used by the private `SuperbandView`; the dense default `rawview::View` path
   is unchanged.
