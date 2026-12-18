# W25: wire construction-time paged Route metadata into parallel/lookahead refinement

Base: main `362a14ebc956c20903156919567e4486ea1a3f5a` (W24). Isolated
worktree only; no push/merge. No Emender/Tier-2/Architecture-B edits. Default
build/runtime path, public `xsa build` surface, default geometry, default
route, path/pins journal v4, chi-only writer, tail-v2 and all pinned outputs
are unchanged.

W25 closes the W24 gap where the parallel independent-prefix wave and
first-divergence lookahead paths fell back to flat construction metadata. The
existing private gates are reused unchanged:

```
compile: XSA_BUILD_PAGED_ROUTE_DIRECTORY=1  -> -DPFP_PAGED_ROUTE_DIRECTORY
         XSA_BUILD_PARALLEL_ROUTE_REFINE=1  -> -DPFP_PARALLEL_ROUTE_REFINE
runtime: PFP_PAGED_ROUTE_DIRECTORY=1          # 0/unset is the unchanged flat path
         PFP_PARALLEL_ROUTE_REFINE=1          # 0/unset is the unchanged serial path
         PFP_ROUTE_LOOKAHEAD=L                # lookahead path; unset is the wave path
         PFP_ROUTE_POOL / PFP_ROUTE_CREDIT / PFP_ROUTE_EXTENT_CREDIT
         PFP_ROUTE_CONSTRUCTION_PAGES=1..64        (default 8)
         PFP_ROUTE_CONSTRUCTION_CREDIT=<bytes>     (default pages * page_bytes)
         PFP_ROUTE_CONSTRUCTION_WORK_CREDIT=<bytes>(default bounded wave working set)
         PFP_ROUTE_CONSTRUCTION_FRONTIER=1..65536  (default 1024 frontier slots)
```

A default-compiled binary ignores every runtime control. With the paged gate
on and the parallel gate off (or a default-compiled binary), W24's serial
`refine_paged` and its exact bytes/digests are unchanged; W21 directory
publication and the W22 bounded `RowsFloor` capacity arm remain compatible.

## 1. What changed

The W13 wave path and W14 lookahead path are now a single algorithm template
(`refine_parallel_impl` / `refine_lookahead_impl`) over one of two pipeline
backends. The flat backend (`FlatPipelineBackend`) keeps the original W13/W14
vector storage and floor accounting; the paged backend (`PagedWaveBackend`)
replaces only the corpus-proportional `bands`/`slices`, current/next wave and
leaf vectors with the bounded construction page store:

1. **Input, frontier and ordered leaf output.** Roots are read from the
   construction input region. Active frontier band/layout frames live in the
   existing bounded frontier region (`frontier_frames` slots) and are reused
   across waves; wave membership is a bounded flat array of at most
   `frontier_frames` slot ids (link/prev/gen/free/wave arrays declared in the
   working credit). Leaves are appended to the output region (one frame per
   band, same `DirBand`/`DirLayout` encoding and band-major payload layout as
   W21/W24).
2. **Lexical output without a flat sort/merge tail.** The live frontier and
   finalized leaves form one ordered doubly-linked list. Expanding a parent
   replaces it in place with its children in the exact finite-key lexical
   order the flat paths later sort to. Leaf `next` links live in the 512-byte
   link area inside each output page's 960-byte minimum padding; frontier
   links live in the bounded per-slot arrays. After refinement the list is the
   exact lexical leaf order; no flat `leaves`/`leaf_layouts` vector, no
   `std::sort` over the final bands, and no serial merge tail is created.
   Publication gathers each 64-leaf W21 page directly from the list via
   `create_scratch_stream`, producing the same bytes/digest as a W21 directory
   built from the flat parallel output.
3. **Bounded window/work/frontier credits.** The page window is the W24
   `PFP_ROUTE_CONSTRUCTION_PAGES` LRU (one fd, `fd_used=1 fd_peak=1`); the
   active working allowance is the checked sum of up to `PARALLEL_ROUTE_WINDOW`
   splits with `max_children` child bands and layouts (`257` on the wave path,
   the configured lookahead bin cap up to `513` otherwise), per-stripe
   histograms, bounded `LookLaneState`, window parent source layouts,
   per-split index vectors, frontier link/gen/wave/free arrays, page buffers
   and small scratch. `work_required` depends only on geometry/team/frontier
   capacity/configured child cap and is stored in the extended header
   (`max_children`) so reopening checks the same credit. All byte/offset/page
   arithmetic uses the checked `cons_*` helpers; invalid controls, under/over
   window and working credits and frontier capacity refuse by name
   (`construction_credit`, `construction_over_credit`, `working_credit`,
   `working_over_credit`, `frontier_credit`).
4. **Versioned, checksummed, deterministic.** The W24 header keeps its first
   160 bytes and version 1; wave metadata (`wave_mode`, `wave_peak`,
   `order_head`, `order_digest`, `max_children`) is appended and covered by the
   header checksum. Output pages in wave mode checksum payload plus the leaf
   link area; finalization walks the ordered list (cycle/duplicate/missing/
   frontier-reference checks), computes a deterministic `order_digest`, and
   `verify_all` revalidates the list and page digests. Corrupt/version/magic/
   truncated/geometry/band-range/lane-range/order/corrupt cases refuse by
   name. The page window size only changes cache accounting; file bytes,
   `output_digest`, `order_digest` and the W21 directory digest are invariant.
5. **Events.** Lookahead produced `log_events=0` on every measured rung; the
   wave path produced 1 (100 MB/1 GB) and 19/3 (10 GB 1/4 GiB) word-crossing
   diagnostics. The paged backend emits them immediately in deterministic
   window order and counts them for `log_events` (the flat path keeps its
   sorted emission; the event multiset is identical and checked in the gate).
6. **Root census/plan/encode remain flat (documented, measured).** Root
   `bands`/`slices` still exist during root `lower_bound` and posting encode;
   the hot per-descriptor lookup table was not paged. At 10 GB root flat
   metadata was 454 bands / 2,324,480 layout bytes = 2,346,272 B (1 GiB arm)
   and 177 bands / 906,240 B = 914,736 B (4 GiB arm); the root route floor
   lines were 2,367,984 B and 936,448 B (including view controls/stripes;
   `PFP_ROWS_FLOOR phase=route ... bands=21792 layouts=2324480` / `bands=8496
   layouts=906240`). Those vectors are released before construction paging
   starts, so this root footprint is outside the bounded construction floor.
   No 100 GB root run was made; root band count scales that footprint.

No Route band boundary, layout placement, posting bitstream, plan byte,
jobs/ranges, capacity arm policy or default output byte changed.

## 2. Exact parity and pins

Identity: gated binary
`source_sha256=0ccba1c0371189214827f9a9bb75c94e75a7318f1e506dd21f3de1c7dcd80247`,
git `362a14eb...-dirty`, bundle
`917e7e7cd9ef3d84f788199bf2787709771467acff85294337d96ac32547e234`; default
binary `source_sha256=0ccba1c0...`, bundle
`3a04eb6d830ca7fa82d9371d867c15fd998cf23bc4a4b3c233c17062ee3c36b5`
(`tests/identity-*.json`).

`xsa/tests/range_fragment.py` full-product exact runs (including all 28
plan-fragment/carry/journal/group-log refusal checks and context checks) with
parallel + lookahead `L=128` active:

| Rung / geometry | Arm | Full index pin (bytes) | Plan SHA-256 |
|---|---|---|---|
| 100 MB g16 w16 L16 target 1,000,000 grant 200 MiB | gate off | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` (91,598,584 B) | `c2811632afe97df19cde2368fdba438280eb62368bf1c876a509fd53fa172aa7` |
| same | gate on | `ee8d83b1...` exact | `c2811632...` identical; `XRCONS01 mode=wave` bands 109→146, 2 input + 3 output pages of 86,016 B, window 688,128 B, work 6,590,448 B, frontier peak 12, `order_digest=9a7e1679ac98d102`; W21 directory digest `a2a209472ef249d1` |
| same | default binary, env on | `ee8d83b1...` exact | `c2811632...` identical; no construction/parallel/lookahead line |
| 1 GB g142 w64 L64 target 10,000,006 grant 1 GiB | gate off | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` (846,903,896 B) | `f6c0f3bace88f575d7d7b2b48048a2242ec7a4edf6f035a970ccdd910085abc2` |
| same | gate on | `5aa10bac...` exact | `f6c0f3ba...` identical; `XRCONS01 mode=wave` bands 109→142, 2 input + 3 output (331,776 B) pages, window 2,654,208 B, work 25,364,976 B, frontier peak 12, `order_digest=40b6760158258b42`; W21 directory digest `8562437e4b4ea766` |
| same | default binary, env on | `5aa10bac...` exact | `f6c0f3ba...` identical; no construction/parallel/lookahead line |

At 100 MB/1 GB the full outputs, containers, journals, carries, chi, context
logs and plan bytes are byte-identical across gate off/on/default.

### 100 MB plan-only parallel gate (28 arms / 27 checks)

`xsa/tests/paged_parallel_construction_gate.py` (groups 16, workers 16, lanes
16, target 1,000,000, grant 200 MiB, parallel active;
`tests/paged-parallel-construction-gate-100m.log`,
`tests/paged-parallel-construction-gate-100m-summary.json`):

- flat-lookahead and flat-wave plan SHA
  `c2811632afe97df19cde2368fdba438280eb62368bf1c876a509fd53fa172aa7`;
- paged-lookahead and paged-wave plan bytes, `PFP_RADIX`,
  `PFP_RADIX_PHASES`, `RANGE_FRAG_PLAN`, `RANGE_NATIVE_PLAN_CAPACITY`,
  capacity fields, `PFP_ROUTE_LOOKAHEAD`, `PFP_ROUTE_PARALLEL` structural
  fields and sorted `PFP_RADIX_EXTEND`/`NOTE` lines exactly match their flat
  path;
- paged-lookahead construction (`mode=wave`, bands 109→146): `output_digest=c45d8d1d5c8f4c95`,
  `order_digest=9a7e1679ac98d102`, W21 directory digest
  `a2a209472ef249d1`, `flat_metadata_bytes=193888`, lookups 1077 / hits 1071
  / loads 2, `frontier_peak=12`, `wave_peak=12`, `fd_used=fd_peak=1`;
- determinism: `PFP_ROUTE_CONSTRUCTION_PAGES` 1/2/8/16, frontier 256, pool
  1/16, `PFP_ROUTE_CREDIT=262144`, `PFP_ROUTE_EXTENT_CREDIT=1 GiB` all give
  identical plan bytes, `output_digest`, `order_digest` and directory digest.
  Only cache accounting moves: pages=1 → window 86,016 B, 307 loads, 310
  evictions, 26,406,912 read B; pages=16 → 1,376,256 B, 2 loads, 0 evictions;
- refused by name: invalid gate/pages/credit/work/frontier controls
  (`invalid_control`), under/over window credits
  (`construction_credit`, `construction_over_credit`), under/over working
  credits (`working_credit`, `working_over_credit`), frontier capacity 1
  (`frontier_credit`), and the preserved parallel control refusals (`pool`,
  `credit`, `lookahead`, `extent_credit`);
- gate-off construction controls are ignored (verified by the W24 gate); the
  default-compiled binary ignores the parallel/lookahead/paged gates and all
  controls.

W13/W14/W21/W22/W24 regressions pass with the combined gated binary:

- `parallel_route_refine.py`: 15 arms / 14 checks, plan SHA `c2811632...`;
- `route_lookahead.py`: 27 checks / 6 synthetic adversaries, plan SHA
  `c2811632...`;
- W24 serial-paged gate: 19 arms / 19 checks, plan `84dab417...`, directory
  `04c2982174a58478`, `work=581680`, `output_digest=fd0f1afe5f245233`,
  `page_loads=2` (serial bytes/digests unchanged);
- W21 directory gate: 18 arms / 18 checks, `flat=181936 pinned=258048`;
- W22 capacity gate: 8 arms / 8 checks, `off_slots=19426718
  on_slots=19418993`;
- `finite_route64_multiword.py` pins `f421e0c3...` / `166c1583...` pass on
  default and gated binaries; `plan_accounting.py` passes both
  (`84dab417...`); `cargo test --release --locked -p xsa receipt_tests` 2
  passed.

### 10 GB plan-only parity (64 workers/lanes, 512 groups, target 100,000,000)

`gates/pfp_plan_ladder.py` with `taskset -c 64-127`; fresh work under
`/mnt/nvme1n1/erikg/w25/plan10g-{paged,flat}-look`; raw metrics in
`ladder-10g-paged-lookahead/` and `ladder-10g-flat-lookahead/`; exact field
comparison in `tests/ladder-parity.log`.

| Arm | Plan SHA-256 | Logical route fields (`refined_offsets`, `census_bytes`, `posting extent/peak`, `w`, `ranges`, `depth_passes`, `root_buckets`) | W22 slots final (W21 off ref) |
|---|---|---|---|
| paged lookahead 1 GiB | `cf97a5b064fc14acf190ecc78f83a1e00a28e502b483488308e311becd12c22f` | identical to flat lookahead: 8,061,534,727 / 40,789,138,729 / 14,452,883,936 / 109 / 1,247 / 108 / 31,355 | 18,191,360 (= W22 on; W21 off 18,129,124) |
| flat lookahead 1 GiB | `cf97a5b0...` exact | same | 18,129,124 |
| paged lookahead 4 GiB | `ac0f172316b9b6d4f89a03c6bf2008152bb587fb1e21f1efc98340fec7c9d6ec` | identical to flat lookahead: 2,997,193,759 / 28,250,979,982 / 12,516,492,152 / 22 / 260 / 21 / 31,355 | 75,560,911 (= W22 on; W21 off 75,571,776) |
| flat lookahead 4 GiB | `ac0f1723...` exact | same | 75,571,776 |

`PFP_ROUTE_LOOKAHEAD` and the structural `PFP_ROUTE_PARALLEL` fields
(`waves/max_wave/windows/max_window/extent_reserve_peak/splits/jobs/log_events`),
`RANGE_FRAG_PLAN` and `RANGE_NATIVE_PLAN_CAPACITY` are byte/field-identical
between paged and flat lookahead at both grants. As in W24/W22, turning on
the paged directory selects the W22 bounded capacity arm, so final arena
slots differ from the gate-off W21 value while plan bytes stay exact.

## 3. 10 GB measurements vs W24 serial-paged and W14 flat-lookahead

Construction/route metrics from `construction-metrics.tsv`, `metrics.tsv` and
the stage logs. W24/W14 rows are the committed reference receipts from their
lanes (different host-load windows); W25 flat/paged arms ran sequentially on
CPUs 64–127.

| Arm | Window / work / bounded floor B | Pages in/frontier/out (touched B) | Lookups / hits / loads / evictions | Read / written B (pages written) | Frontier peak | Peak route floor B | Refined offsets | Wall / route wall / refine s | Max RSS KiB | Pss Anon / File KiB |
|---|---:|---|---:|---:|---:|---:|---:|---|---:|---|
| W25 paged lookahead 1 GiB | 2,654,208 / 25,364,976 / 28,304,064 | 8/16/20 (10,289,152) | 9,519 / 9,403 / 93 / 108 | 30,855,168 / 18,247,680 (55) | 150 | **28,313,792** | 8,061,534,727 | 250.13 / 192.88 / 145.14 | 22,549,500 | 272,176 / 22,403,852 |
| W25 flat lookahead 1 GiB | – | – | – | – | – | 13,458,792 | 8,061,534,727 | 252.03 / 194.08 / 144.20 | 22,547,760 | 272,176 / 22,404,200 |
| W24 serial-paged 1 GiB | 2,654,208 / 2,265,136 / 5,204,224 | 8/16/20 (9,957,376) | 5,546 / 5,496 / 28 / 42 | 9,289,728 / 9,953,280 (30) | 111 | **5,239,424** | 12,773,300,016 | 263.86 / 207.52 / 163.34 | 22,544,300 | 272,176 / 22,403,679 |
| W14 flat lookahead 1 GiB | – | – | – | – | – | 13,417,384 | 8,061,534,727 | 348.89 / 268.05 / 212.80 | 22,547,152 | 272,176 / 22,404,312 |
| W25 paged lookahead 4 GiB | 2,654,208 / 25,364,976 / 28,304,064 | 3/16/5 (2,990,080) | 1,933 / 1,924 / 3 / 1 | 995,328 / 2,985,984 (9) | 28 | **28,305,664** | 2,997,193,759 | 148.77 / 84.02 / 39.49 | 22,432,580 | 127,668 / 22,403,915 |
| W25 flat lookahead 4 GiB | – | – | – | – | – | 2,859,008 | 2,997,193,759 | 145.91 / 81.92 / 39.72 | 22,442,976 | 127,668 / 22,404,332 |
| W24 serial-paged 4 GiB | 2,654,208 / 2,265,136 / 5,204,224 | 3/16/5 (2,990,080) | 1,021 / 1,011 / 4 / 2 | 1,327,104 / 2,985,984 (9) | 21 | **5,209,984** | 4,968,877,554 | 162.15 / 98.95 / 54.96 | 22,427,712 | 127,668 / 22,403,775 |
| W14 flat lookahead 4 GiB | – | – | – | – | – | 2,817,600 | 2,997,193,759 | 192.22 / 101.92 / 51.34 | 22,419,924 | 127,664 / 22,404,031 |

Paged construction details:

- 1 GiB: `bands_in=454 bands_out=1247 pages_in=8 pages_frontier=16 pages_out=20
  page_bytes=331776 file_extent_bytes=14,602,240 touched_bytes=10,289,152
  cache_pages=8 window_credit_bytes=2,654,208 work_credit_bytes=25,364,976
  bounded_floor_bytes=28,304,064 frontier_peak=150 wave_peak=150
  max_cached_pages=8 cached_peak_bytes=2,654,208 output_digest=c8470c1d1057d67c
  order_digest=9857727476de91a8`, W21 directory digest
  `9644c0a96230b3e7`, `publish_s=0.024154`.
- 4 GiB: `bands_in=177 bands_out=260 pages_in=3 pages_frontier=16 pages_out=5
  file_extent_bytes=7,966,720 touched_bytes=2,990,080 work_credit_bytes=
  25,364,976 bounded_floor_bytes=28,304,064 frontier_peak=28 wave_peak=28
  output_digest=e64344afafeb8df1 order_digest=03f1eae23c7c96af`, W21
  directory digest `a4cf1967327a73fc`, `publish_s=0.004615`.

Honest comparison:

- **Exact order and work:** paged lookahead reproduces every logical route
  field and plan byte of flat lookahead (and the same plan SHAs as W21/W22/W24
  and W14), with the same `refined_offsets`/posting extent/peak, and the same
  W22 arena-slot arm.
- **Bounded floor is conservatively larger than the small flat metadata at
  these rungs.** The declared wave/lookahead working allowance (worst case
  `PARALLEL_ROUTE_WINDOW` splits × configured bin cap, default 513; 25.36 MB
  at team 64) dominates the 5.2 MB W24 serial allowance and the measured flat
  lookahead floors (13.46 MB at 1 GiB; 2.86 MB at 4 GiB). The bounded floor
  (28.3 MB) is flat with respect to final band count instead of growing to
  840.8 MB at the Pile sensitivity, but at these 10 GB rungs the flat
  lookahead floor is smaller. Reducing the declared worst case would require
  splitting the window's destination layouts or deriving the credit from
  measured window peaks rather than a static bound; not done here.
- **Page I/O rises at 1 GiB with the default 8-page window.** 20 output pages
  + 8 input pages + 3 frontier pages exceed the 8-page LRU, and the lexical
  linked-list validation/publication gather plus leaf-link updates produce 93
  loads / 108 evictions / 55 page writes (30.9 MB read, 18.2 MB written) vs
  W24 serial's streaming 28 loads / 30 writes (9.3 MB / 10.0 MB). At 4 GiB
  (5 output pages) it is 3 loads / 1 eviction / 9 writes. A larger
  `PFP_ROUTE_CONSTRUCTION_PAGES` window reduces this without changing bytes
  (100 MB cp=16 has zero evictions); the 10 GB arms used the default 8.
- **No wall/RSS claim.** Wall/route/refine times are within host noise of the
  flat arm at both grants (the host load strings are recorded in `metrics.tsv`;
  a separate W26 100 GB job also ran on CPUs 0–63 during W25). Max RSS is
  ~22.4–22.6 GB dominated by file-backed View/column mappings, so the bounded
  construction-floor difference is not visible as a process-RSS delta.
- **No new serial merge tail:** the final lexical order is maintained during
  refinement and streamed to W21 pages; the remaining linear leaf-list
  validation/gather is page-backed with the bounded window (source of the
  extra page lookups above).

## 4. 100 GB / Pile sizing projection (no 100 GB or Pile run)

No 100 GB plan-only/full build and no Pile run were executed. The same wave
store constants (team 64, 331,776-byte pages, 2,654,208-byte window,
25,364,976-byte declared work credit, 28,304,064-byte bounded floor, 16
reserved frontier pages = 5,308,416 B) at the stocktake band counts
(`sizing.log`):

| Bands | Flat final metadata B | Output pages | Output region B | Frontier reserved B | Bounded floor B |
|---:|---:|---:|---:|---:|---:|
| 1,247 (10 GB measured) | 6,444,496 | 20 | 6,635,520 | 5,308,416 | 28,304,064 |
| 6,210 (100 GB ideal packing) | 32,093,280 | 98 | 32,514,048 | 5,308,416 | 28,304,064 |
| 12,420 (100 GB plausible) | 64,186,560 | 195 | 64,696,320 | 5,308,416 | 28,304,064 |
| 162,696 (Pile sensitivity) | 840,812,928 | 2,543 | 843,706,368 | 5,308,416 | 28,304,064 |

The resident construction metadata floor stays bounded by the declared
window/work/frontier credit independent of final band count instead of the
flat transient duplication (98.66 MB in the 100 GB partial snapshot; 840.8 MB
final metadata at Pile sensitivity). This is a store geometry/credit sizing
projection, not a 100 GB/Pile run and not a one-day performance claim.
`PFP_ROUTE_CONSTRUCTION_FRONTIER` default 1024 admitted peaks 150 (10 GB
1 GiB) and 28 (4 GiB); a larger rung may need a raised frontier credit (named
`frontier_credit` refusal otherwise).

## 5. Unit, determinism, cache-window, credit and corruption tests

- `xsa/tests/paged_construction_route_test.cpp` (W24 serial store; compiled
  with `-DPFP_PAGED_ROUTE_DIRECTORY` and also with both gates):
  `PAGED_CONSTRUCTION_TEST_PASS bands=347 pages=6 checks=ok failures=0`
  (`tests/unit-w24.log`, `tests/unit-cons-both.log`).
- `xsa/tests/paged_parallel_construction_test.cpp` (wave-mode store):
  `PAGED_PARALLEL_TEST_PASS checks=ok failures=0` (`tests/unit-par.log`).
  Covers frontier slot round-trip, reversed append/lexical link gather parity
  with W21 `create_named` (digest equality), deterministic file bytes/output/
  order/directory digests across cache windows 1/2/8/16, window and credit
  bounds, and forked named refusals: `frontier_credit`, `band_range`,
  `geometry` (wrong wave mode, bad wave peak, missing leaf, frontier ref in
  final order), `corrupt` (leaf link cycle, bad order digest, corrupted link
  padding checksum) and `truncated`.
- `xsa/tests/paged_parallel_construction_gate.py` (100 MB): 28 arms / 27
  checks as summarised in §2, including parallel control preservation,
  frontier capacity refusal, credit/window/frontier determinism and the
  default-compile gate.

## 6. Lean invariants

`lean/PagedRouteDirectory.lean` adds core Lean (`tests/lean-build.log`,
`tests/lean-axioms.log`; only `propext`, `Classical.choice`, `Quot.sound` for
the omega proofs; `wave_link_area_fits` and `wave_frontier_peak_le_capacity`
are axiom-free; no Mathlib/`sorry`/new axioms):

- `wave_frontier_push_bound`: a wave slot allocation is admitted only while
  the live slot count strictly grows within the reserved frontier credit;
- `wave_link_area_fits`: 64 leaf link slots (512 B) fit the minimum 960-byte
  page padding of the construction page stride;
- `wave_frontier_peak_le_capacity`: the reported frontier peak never exceeds
  the reserved frame capacity.

## 7. Changed files

- `xsa/runtime/rolling/paged_construction_route.hpp`: appended wave-mode
  header metadata (after the 160-byte W24 prefix), wave work-credit formula
  with `max_children`, leaf link area in output-page padding (checksummed),
  ordered-leaf finalization/verification (`order_head`, `order_digest`, cycle/
  duplicate/missing/frontier checks), frontier slot read/write, leaf
  append/link/gather APIs, named refusals.
- `xsa/runtime/rolling/finite_route64.hpp`: templated wave/lookahead
  refinement over flat and paged backends, ordered-list splicing/replacement,
  bounded frontier slot state, window parent caches, wave-mode construction
  selection in `build`, streaming W21 publication from the ordered leaf list,
  construction report fields (`mode`, `wave_peak`, `order_digest`).
- `xsa/tests/paged_parallel_construction_test.cpp`,
  `xsa/tests/paged_parallel_construction_gate.py`.
- `lean/PagedRouteDirectory.lean`.
- this receipt (`README.md`, `metrics.tsv`, `construction-metrics.tsv`,
  `gate-summary.json`, `sizing.log`, `source.sha256`, `tests/`,
  `ladder-10g-{paged,flat}-lookahead/`).

No changes to Emender/Tier-2/Architecture-B, default `build_tools.py`/
`build.rs` gates, `range_native.cpp`, `range_fragment.cpp`,
`finite_emit64.hpp`, `finite_emit_refine.hpp`, `rows.cpp`, or the
default/pinned product path.

## 8. Remaining gaps / blockers

1. **Conservative wave/lookahead work credit.** The declared working
   allowance covers the worst-case window (8 splits × configured bin cap)
   and is larger than the flat lookahead floor at the measured 10 GB rungs
   (25.36 MB work / 28.30 MB floor vs 13.46 MB / 2.86 MB). It is bounded and
   independent of corpus size, but tighter credit accounting (per-window
   measured work or streaming per-split destinations) would reduce the floor
   and is the main follow-up.
2. **Linked-list leaf locality / page I/O.** The default 8-page window causes
   93 loads / 108 evictions at 10 GB 1 GiB because lexical leaf order is not
   append order and the ordered-list validation/publication gather plus
   leaf-link updates touch output pages repeatedly. Correctness and digests
   are exact; a larger construction page window reduces it (measured in the
   100 MB gate) and an output-frame layout ordered by lexical position would
   remove the extra reads.
3. **Root census/plan/encode still flat.** Root `bands`/`slices` remain flat
   for the hot root `lower_bound` and posting encoder; measured 1 GiB 10 GB
   root metadata 2,346,272 B (4 GiB: 914,736 B), released before construction
   paging. Paging it needs an encoder/lookup redesign and was not attempted.
4. **Frontier capacity default.** Default 1024 frontier slots admitted 150
   (10 GB 1 GiB) and 28 (4 GiB); no 100 GB/Pile run measured its peak. A rung
   exceeding the reservation refuses explicitly by `frontier_credit`.
5. **Paged event line order.** The paged backend emits `PFP_RADIX_EXTEND`/
   `NOTE` in deterministic window order rather than the flat path's sorted
   order (multiset identical; lookahead has zero events on measured rungs).
6. **No 100 GB / Pile run; host timing noise.** Only sizing at stocktake band
   counts was computed. Wall/RSS comparisons include a different host-load
   window and a concurrent W26 100 GB job; no speedup, default activation,
   one-day or Pile performance claim is made.
