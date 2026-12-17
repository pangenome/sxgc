# W24: gated construction-time paged Route metadata prototype

Base: main `ab2f61a6`. Isolated worktree only; no push/merge. No
Emender/Tier-2/Architecture-B edits. Default build/runtime path, public
`xsa build` surface, default geometry, default route, path/pins journal v4,
chi-only writer, tail-v2 and all pinned outputs are unchanged. The prototype is
behind the existing private W21/W22 compile/runtime gate plus private
construction controls:

```
compile: XSA_BUILD_PAGED_ROUTE_DIRECTORY=1 -> -DPFP_PAGED_ROUTE_DIRECTORY
runtime: PFP_PAGED_ROUTE_DIRECTORY=1          # 0/unset is the unchanged flat path
         PFP_ROUTE_CONSTRUCTION_PAGES=1..64        (default 8)
         PFP_ROUTE_CONSTRUCTION_CREDIT=<bytes>     (default pages * page_bytes)
         PFP_ROUTE_CONSTRUCTION_WORK_CREDIT=<bytes>(default bounded active work)
         PFP_ROUTE_CONSTRUCTION_FRONTIER=1..65536  (default 1024 frames)
```

A default-compiled binary ignores every construction control. With the paged
gate on, the existing W21/W22 immutable directory publication and bounded
`RowsFloor` capacity arm remain compatible and exact; the new work only pages
the transient construction metadata.

## 1. Problem and scope

W21 pages only the post-build immutable Route directory; W22 only changes
post-build `RowsFloor` credits. `Route::build` still held flat transient
`bands` / `slices` (root input, pending/todo DFS frontier and leaf output)
until publication. The committed 100 GB partial snapshot reports a 98.66 MB
Route floor from this transient duplication; the stocktake projects 32.09 / 64.19
MB at 6,210 / 12,420 final bands and 840.8 MB at the Pile sensitivity.

W24 implements the bounded, exact serial-construction prototype:

1. **Page-backed construction band/layout store.** After root census/plan and
   root posting encode, the root `bands`/`slices` vectors are copied into a
   private, immediately unlinked page file (`XRCONS01` header, version 1,
   `XRCONP01` pages, `PAGE_BANDS=64`) and the flat root vectors are released
   before refinement starts. Pages use the same `DirBand` (48 B) / `DirLayout`
   (80 B) encoding and band-major payload layout as the W21 directory, so the
   final output pages stream into the W21 directory without re-encoding.
2. **Paged refinement frontier and output.** `refine_paged` mirrors the exact
   serial DFS `refine` order. Pending parent frames (Band + all stripe
   layouts) are a page-backed LIFO stack in the reserved frontier region;
   completed leaves are appended to the paged output region in lexical order.
   Only one split's `children` (≤257 bands), `dest` (≤257×team layouts), `src`,
   `input_layouts` and per-stripe digit histogram stay in a declared flat
   working allowance.
3. **Bounded page window and active working credits.** One fd serves all
   `pread`/`pwrite` access (`fd_used=1 fd_peak=1`). A bounded LRU page cache
   holds at most `PFP_ROUTE_CONSTRUCTION_PAGES` pages; the declared window
   credit must equal `pages * page_bytes`. The active working allowance is the
   checked sum of one split's band/layout/histogram/snapshot buffers plus two
   page buffers. Both credits are reported and refused explicitly by name
   (`construction_credit`, `construction_over_credit`, `working_credit`,
   `working_over_credit`, `frontier_credit`). All byte/offset/page arithmetic
   is checked (`cons_mul`/`cons_add`, overflow refusals).
4. **Versioned, checksummed, deterministic.** Header magic/version/checksum and
   geometry; per-page magic/region/page-index/band-range/geometry/FNV-1a
   checksum; deterministic FNV-1a input and output sequence digests recomputed
   by `verify_all`. Pages are written once at input/append and flushed from the
   bounded cache; lexical order is explicit (`lexical_order=1`). Corrupt,
   version, magic, truncated, geometry, band/page/lane range, credit and
   overflow cases refuse by name.
5. **Publication compatibility.** The final paged output streams directly into
   the W21 directory page writer (`create_scratch_stream`) and produces the
   exact same directory bytes/digest as W21/W22 from flat vectors. The logical
   flat final metadata bytes/capacities reported in `PFP_ROUTE_DIRECTORY
   phase=publish` are preserved (`bands_out*48 + bands_out*team*80`). W22's
   bounded capacity arm is unchanged, so lane slots match W22 gate-on.
6. **Fallback and scope.** Gate unset/`0` or a default-compiled binary keeps
   the original flat `refine` path. The prototype covers the serial refinement
   path actually used by the gates; if `PFP_PARALLEL_ROUTE_REFINE` runtime is
   selected with the compile flag, construction paging falls back to the flat
   path (parallel/lookahead construction wiring remains open).
7. **Additive diagnostics.** `PFP_ROUTE_CONSTRUCTION phase=final ...` reports
   geometry, credits, frontier peak, lookups/hits/loads/evictions, page
   read/write bytes, max cached pages, digests and `bounded_floor_bytes`; the
   bounded route floor also appears as `PFP_ROWS_FLOOR phase=route ... bands=0
   layouts=0 ... construction_window=... construction_working=...`.

No Route band boundaries, layout placement, posting encoding, plan bytes,
jobs/ranges, capacity arm policy or output byte changed.

## 2. Exact parity and pins

Gated identity: `source_sha256=f36904b6b7b364db087193c09b743d7eab159c76d380749c5ac13c2b430e42da`,
git `ab2f61a6...-dirty`, gated bundle
`2aa3b49d4adfe39a71580e7d756192a514b1f8b595f6267ae0b2e07ad9728752`; default
bundle `feca24c98af012cbf0ddf278e5227b17378334d08d8b2d7c875eea7614430a79`
(`tests/identity-*.json`).

`xsa/tests/range_fragment.py` full-product exact runs (including its 28
plan-fragment/carry/journal/group-log refusal checks and context
`text_at_calls=0` checks) passed on gate off, gate on and the default binary
with `PFP_PAGED_ROUTE_DIRECTORY=1`:

| Rung / geometry | Arm | Full index pin (bytes) | Plan SHA-256 | Construction directory summary |
|---|---|---|---|---|
| 100 MB g16 w16 L16 target 1,000,000 grant 1 GiB | gate off | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` (91,598,584 B) | `918c3ea90ad3b64271e60b81843aaa3d804f0d791a757f605a175c2e343c6c61` | no construction line; W21/W22 flat path |
| same | gate on | `ee8d83b1...` exact | `918c3ea9...` identical | `XRCONS01` bands 109→146, 2 input + 3 output pages of 86,016 B, window 688,128 B, work 581,680 B, frontier peak 13, digest `83c5831f4e466f2f`; W21 directory digest `08ba15f46d4899b1` |
| same | default binary, env=1 | `ee8d83b1...` exact | `918c3ea9...` identical | no construction/directory line |
| 1 GB g142 w64 L64 target 10,000,006 grant 1 GiB | gate off | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` (846,903,896 B) | `f6c0f3bace88f575d7d7b2b48048a2242ec7a4edf6f035a970ccdd910085abc2` | no construction line |
| same | gate on | `5aa10bac...` exact | `f6c0f3ba...` identical | `XRCONS01` bands 109→142, 2 input + 3 output pages of 331,776 B, window 2,654,208 B, work 2,265,136 B, frontier peak 11, digest `b85a1c989bd88ed9`; W21 directory digest `6e5da91b5e714d63` |
| same | default binary, env=1 | `5aa10bac...` exact | `f6c0f3ba...` identical | no construction/directory line |

At 100 MB / 1 GB the full outputs, containers, journals, carries, chi, context
logs and plan bytes are byte-identical across gate off/on/default.

### 100 MB plan-only construction gate (19 arms / 19 checks)

`xsa/tests/paged_construction_route_gate.py` (groups 16, workers 16, lanes 16,
target 1,048,576, grant 1 GiB; `tests/construction-gate-100m-default.log`,
`tests/construction-gate-100m-default-summary.json`):

- gate-off plan SHA `84dab417549563c19de0e092610574844dfdb29040c5bfdeb778d8c8a28931a2`;
- gate-on plan bytes and every logical `PFP_RADIX`/`PFP_RADIX_PHASES`/
  `RANGE_FRAG_PLAN`/phase/capacity field identical; W21 directory digest
  `04c2982174a58478`, `flat_metadata_bytes=181936`; construction bands 103→137,
  2 input + 3 output pages of 86,016 B, window 688,128 B, work 581,680 B,
  `bounded_floor_bytes=1,350,016`, output digest `fd0f1afe5f245233`;
- determinism: `PFP_ROUTE_CONSTRUCTION_PAGES` 1/2/8/16 all give identical plan
  bytes, directory digest and construction output digest. Only cache accounting
  moves: pages=1 → window 86,016 B, 283 page loads, 286 evictions, 24,342,528
  page-read B; pages=2 → 172,032 B, 33 loads, 35 evictions; pages=8/16 → 688,128
  / 1,376,256 B, 2 loads, 0 evictions (6 distinct pages touched);
- refusals by name: invalid gate/pages/credit/work/frontier controls
  (`invalid_control`), under/over window credit (`construction_credit`,
  `construction_over_credit`), under/over working credit (`working_credit`,
  `working_over_credit`) and frontier capacity 1 frame (`frontier_credit`);
- gate-off ignores construction controls entirely; the default-compiled binary
  ignores both the runtime gate and all construction controls.

W21 and W22 regression gates pass unchanged with construction paging active
(`tests/w21-compat-gate.log`, `tests/w22-compat-gate.log`):
`digest=04c2982174a58478 flat=181936 pinned=258048 plan_builds=1` and
`off_slots=19426718 on_slots=19418993 credits=553032 flat_metadata=181936`.

## 3. 10 GB plan-only ladder (64 workers/lanes, 512 groups, target 100,000,000)

`gates/pfp_plan_ladder.py` on CPUs 64–127 with `PFP_PAGED_ROUTE_DIRECTORY=1`;
fresh work under `/mnt/nvme1n1/erikg/w24/plan10g-cons`. Raw metrics and stage
logs are in `ladder-10g-on/`; combined table in `metrics.tsv`; construction
fields in `ladder-10g-on/construction-metrics.tsv`.

| Arm | Plan SHA-256 | Slots final (vs W21 off / W22 on) | Target | Bands in→out | Window B / Work B / Floor B | Pages in/out | Touched / extent B | Lookups / hits / loads / evictions | Read / written B | Peak route floor B (vs flat) | Max RSS KiB | Pss Anon / File KiB | Wall / Route wall s |
|---|---|---:|---:|---|---:|---|---:|---|---:|---:|---:|---|---:|
| 1 GiB, gate on | `cf97a5b0...` exact | 18,191,360 (=W22 on; W21 off 18,129,124) | 13,682,832 | 454→1,247 | 2,654,208 / 2,265,136 / 5,204,224 | 8 / 20 | 9,957,376 / 14,602,240 | 5,546 / 5,496 / 28 / 42 | 9,289,728 / 9,953,280 | **5,239,424** vs 13,971,888 (**−8,732,464, 62.5%**) | 22,544,300 | 272,176 / 22,403,679 | 263.86 / 207.52 |
| 4 GiB, gate on | `ac0f1723...` exact | 75,560,911 (=W22 on; W21 off 75,571,776) | 56,696,711 | 177→260 | 2,654,208 / 2,265,136 / 5,204,224 | 3 / 5 | 2,990,080 / 7,966,720 | 1,021 / 1,011 / 4 / 2 | 1,327,104 / 2,985,984 | **5,209,984** vs 2,714,176 (+2,495,808; window+work > small flat metadata) | 22,427,712 | 127,668 / 22,403,775 | 162.15 / 98.95 |

Both gate-on arms reproduce the W21/W22 logical fields exactly: `final_bands`,
`max_depth`, `refined_offsets`, `posting_peak`, `PFP_RADIX` and
`PFP_RADIX_PHASES` kept counters are identical to the W21/W22 receipts; slots
equal the W22 bounded arm (`18,191,360` / `75,560,911`). Construction extra
accounting:

- 1 GiB: `bands_in=454 bands_out=1247 pages_in=8 pages_frontier_reserved=16
  pages_out=20 page_bytes=331776 file_extent_bytes=14,602,240
  touched_bytes=9,957,376 cache_pages=8 window_credit_bytes=2,654,208
  work_credit_bytes=2,265,136 bounded_floor_bytes=5,204,224 frontier_peak=111
  max_cached_pages=8 cached_peak_bytes=2,654,208 output_digest=9d2537482f40bec9`
  (`pages_written=30` = 8 input + 2 frontier peak + 20 output).
- 4 GiB: `bands_in=177 bands_out=260 pages_in=3 pages_out=5
  touched_bytes=2,990,080 frontier_peak=21 output_digest=96ff62b2619d6c09`.

`file_extent_bytes` includes the 16 reserved frontier pages (default 1024
frames = 5,308,416 B at team 64) that are never touched when unused; the
`touched_bytes` figure counts only pages actually written/loaded plus the 4 KiB
header. The 1 GiB arm's peak serial Route floor drops from the flat
13,971,888 B to 5,239,424 B (bounded window 2,654,208 + working 2,265,136 +
histogram/extent/controls). At 4 GiB the default 8-page window plus declared
worst-case working allowance is larger than the small flat transient peak
(2,714,176 B); this is reported honestly (a smaller `CONSTRUCTION_PAGES` lowers
the window bound, but the fixed working bound still exceeds that flat peak at
this geometry).

Timings are **not** a controlled comparison: an independent W23 100 GB
plan-only job was running concurrently pinned to CPUs 0–63; our arms ran on
64–127 with the recorded host load (`metrics.tsv`). Process RSS is dominated
by ~22.4 GB of file-backed View/column mappings, so the ~8.7 MB construction
saving is not visible as a process-RSS delta; exact construction accounting is
the deterministic evidence. No wall-time improvement is claimed.

## 4. 100 GB / Pile sizing projection (no 100 GB or Pile run)

No 100 GB plan-only/full build and no Pile run were executed in this lane. The
same construction page store (synthetic exact output groups, team 64, default
8-page window, 1024-frame frontier reservation) was measured at the stocktake
band counts (`tests/sizing.log`):

| Bands (geometry) | Flat final metadata B | Construction output pages | Touched B | Extent B (incl. reserved frontier) | Window / work / bounded floor B | Window/flat |
|---:|---:|---:|---:|---:|---:|---:|
| 1,247 (10 GB measured) | 6,444,496 | 20 | 6,639,616 | 11,948,032 | 2,654,208 / 2,265,136 / 4,919,344 | 0.412 |
| 6,210 (100 GB ideal packing) | 32,093,280 | 98 | 32,518,144 | 37,826,560 | 2,654,208 / 2,265,136 / 4,919,344 | 0.083 |
| 12,420 (100 GB plausible) | 64,186,560 | 195 | 64,700,416 | 70,008,832 | 2,654,208 / 2,265,136 / 4,919,344 | 0.041 |
| 162,696 (Pile sensitivity) | 840,812,928 | 2,543 | 843,710,464 | 849,018,880 | 2,654,208 / 2,265,136 / 4,919,344 | 0.0032 |

The construction metadata resident floor is bounded by the declared window +
working credit (4.92 MB at team 64) regardless of band count, instead of the
flat transient duplication (98.66 MB in the 100 GB partial snapshot; 840.8 MB
final metadata at Pile sensitivity). These are exact store geometry/credit
measurements, not a 100 GB/Pile run and not a one-day performance claim.

## 5. Unit, corruption and refusal tests

`xsa/tests/paged_construction_route_test.cpp` (compiled with
`-DPFP_PAGED_ROUTE_DIRECTORY -fopenmp`; `tests/unit.log`):

```
PAGED_CONSTRUCTION_TEST_PASS bands=347 pages=6 checks=ok failures=0
```

It checks exact input/output/frontier round-trip, frontier LIFO over 347 frames
and 6 lexical pages, cache-window bounds across cache sizes 1/2/8/16
(`max_cached_pages <= cap`, `cached_peak_bytes <= credit`), deterministic file
bytes and output digest across cache sizes, W21 directory digest parity between
flat `create_named` and `create_scratch_stream` over the construction output
pages, and forked refusal cases for invalid controls, under/over window and
working credits, 128-bit overflow, frontier capacity, pinned `page_credit`,
band/page range, magic, version, header checksum, truncation, page payload
checksum and `verify_all` corruption.

Other logs: `tests/cargo-test.log` (`cargo test --release --locked -p xsa
receipt_tests`: 2 passed), `tests/build-gated.log`, `tests/build-default.log`.

## 6. Lean invariant

`lean/PagedRouteDirectory.lean` adds core Lean (`tests/lean-build.log`,
`tests/lean-axioms.log`; only `propext`, `Classical.choice`, `Quot.sound`; no
Mathlib/`sorry`/new axioms):

- `construction_credit_sum`: window + working credits add commutatively;
- `construction_credit_refuses_shortfall`: a declared window credit below the
  page window cannot admit it (the named `construction_credit` refusal);
- `construction_work_refuses_shortfall`: a declared working credit below the
  required allowance cannot admit a split (the named `working_credit` refusal);
- `construction_frontier_push_bound`: a DFS frontier push is admitted only
  while the stack grows within the reserved capacity.

## 7. Changed files

- `xsa/runtime/rolling/paged_construction_route.hpp` (new): versioned,
  checksummed one-fd construction band/layout/frontier page store, bounded LRU
  window, checked offset/credit arithmetic, deterministic digests, named
  refusals.
- `xsa/runtime/rolling/paged_route_directory.hpp`: factored the W21 directory
  page writer into `write_directory_pages` and added `create_scratch_stream`
  for page-backed publication (bytes/digest unchanged for flat callers).
- `xsa/runtime/rolling/finite_route64.hpp`: include/gate, construction store
  ownership, exact serial `refine_paged` (paged input/output/frontier with
  bounded active working set), bounded route-floor fields, streaming W21
  directory publication and logical flat capacity preservation.
- `xsa/tests/paged_construction_route_test.cpp`,
  `xsa/tests/paged_construction_route_gate.py`.
- `lean/PagedRouteDirectory.lean`.
- this receipt (`README.md`, `gate-summary.json`, `metrics.tsv`,
  `source.sha256`, `tests/`, `ladder-10g-on/`).

No changes to Emender/Tier-2/Architecture-B, default `build_tools.py`/`build.rs`
gates, `range_native.cpp`, `range_fragment.cpp`, `finite_emit64.hpp`,
`finite_emit_refine.hpp`, `rows.cpp`, or the default/pinned product path.

## 8. Remaining gaps / blockers

1. **Construction pages cover the serial refinement path only.** The parallel
   wave/lookahead refinement paths (`PFP_PARALLEL_ROUTE_REFINE`) fall back to
   the flat construction path if the runtime selects them; wiring the paged
   store into those frontiers is the next step.
2. **Root census/plan and root posting encode remain flat.** Root `bands` and
   `slices` are still materialized for the hot root lower-bound/parallel
   encoder, then paged before refinement. At 10 GB root bands were 454 (1 GiB)
   / 177 (4 GiB); paging the root plan/encode path would bound the root peak
   too, but root metadata is small relative to refinement output at the tested
   rungs.
3. **Frontier reservation.** The single-file layout reserves 16 sparse pages
   (default 1024 frames) between input and output so output pages stay
   contiguous; used frames are sparse-touched and bounded by explicit
   `frontier_credit` refusal. A multi-region allocator would remove the
   reserved gap from the logical extent.
4. **Window/work vs small flat metadata.** At the 4 GiB geometry the default
   8-page window plus declared worst-case working allowance (5.21 MB) exceeds
   the small flat transient peak (2.71 MB); a smaller `CONSTRUCTION_PAGES`
   reduces the window but the declared splitting allowance remains the same.
5. **No 100 GB / Pile run.** Only the exact synthetic construction store sizing
   at stocktake band counts was measured; no 100 GB plan/full or Pile run and no
   one-day/Pile performance claim.
6. **Host timing noise.** A concurrent W23 100 GB job ran on CPUs 0–63 during
   the 10 GB ladder; timings are indicative only.
