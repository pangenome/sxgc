# W38: integrate W33 full-corpus multi-superband into main (W34/W35/W32/W29)

Base: main `72b29b9c` (W35 bounded occurrence-rank cache on W34 W29+W32
integration). Merge: `--no-ff 0a8ed126` (W33 full-corpus partition / N-way
stitch / canonical 100 MB assembly). Isolated worktree only; no push/merge to
main. No Emender/Tier-2/Architecture-B edits. Default product path, public
`xsa` surface, geometry, pins, journal v4, chi-only writer and tail-v2 are
unchanged; every new path remains private compile+runtime gated
(`PFP_LEXICAL_SUPERBAND`, `PFP_SHAPE_RADIX_DIRECTORY`,
`PFP_LEXICAL_SUPERBAND_FULL`, `PFP_RANK_METADATA_CACHE`).

## 1. Merge resolution

Merge base `fa59bf55` (W29). Conflicts were only in two files; both sides were
preserved rather than choosing one.

### `xsa/runtime/rolling/lexical_superband.hpp`

Kept W34/W35/W32:
* `load_carry_header` ROWGRP01 v2 validation, panic/terminal carry checks;
* `SuperbandView` constructor parameters `dir_path`, `boundary_probe`,
  `build_maps`, trailing optional `rankcache::Reader*`, W30 directory selector
  (`scan_manifest_dir`), W29 middle boundary/carry (`apply_boundary_input`),
  W32 sparse head pages / `for_heads`, W35 cached rank map
  (`build_rank_maps_cached`) and per-type-group RMQ trees;
* empty-interval rejection, `offset_selected`, `descriptor_span`.

Added W33:
* `load_carry_header(path, allow_terminal)`;
* `SelectionInput` + `XSBANDS1` v1 selection file writer/reader
  (`save_selection_file`, `load_selection_file`);
* `open_inputs()` factoring so both the normal and precomputed-selection
  constructors share exact column opening;
* unbounded upper-bound support (`key_hi` empty) where W33 needs it
  (`select_one`, `scan_manifest` closure, `offset_selected`);
* precomputed-selection constructor that skips `scan_manifest()` and installs
  exact manifest/type/group data.

W35 cache integration on W33 bands: the selection constructor accepts the same
trailing optional `rankcache::Reader*`; when `build_maps` is true it calls
`require_geometry(n,m,k,terminal_type)` and `build_rank_maps_cached()` instead
of `build_rank_maps()`, falling back to exact closure on uncovered groups. The
selection path never requires the W30 directory, so the W33 gate can compile it
with `-DPFP_LEXICAL_SUPERBAND` only.

### `xsa/tests/lexical_superband_lab.cpp`

Combined both command surfaces:
* `manifest`, `view-oracle`, `emit-local` accept W33 `--selection` and W34
  `--dir` / `--probe`, plus W35 `--rank-cache` and cache config flags;
* selection path sets `require_incoming` from `sel.key_lo`, prints the W30
  select / W35 rank-cache lines only when active, and preserves exact
  `build_maps` choices (false for `--probe`/`view-oracle`, true for
  `emit-local`);
* W33 terminal-state allowance (`load_state(..., true)` in
  `check-manifest`/`carry-check`, terminal carry-out artifact check) retained
  alongside W29 middle-state refusals.

### `lean/LexicalSuperband.lean`, `lean/lakefile.lean`

Clean auto-merge: W29 invariants remain and W33 full-corpus contiguous-band /
coverage / terminal-band / budget lemmas are added; `LexicalSuperbandMultiband`
(W32) and `SuperbandRankCache` (W35) targets remain registered.

### `xsa/tests/shape_radix_directory_gate.py` (integration fix)

The W30 gate rejects references to `shape_radix_directory` outside private
gated prototypes. W33 added private files that name the directory header, and
W35's gate source list names it too; `xsa/target` build output can contain
copied private headers after a default Cargo build. The gate's
`allowed_private` set now includes the W33/W35 private gated files and the
source scan skips `target/` directories. No product source is exempted.

W33's `lexical_superband_full.hpp`, `lexical_superband_full_lab.cpp`,
`lexical_superband_full_gate.py`, W35's `occurrence_rank_cache.hpp` /
`superband_rank_cache_gate.py` and W34's gate/labs are otherwise unchanged.

## 2. Combined constructor/API modes

`SuperbandView` now supports all private modes through one class:
* W28/W29 sequential manifest scan, prefix and middle intervals, incoming
  boundary state + ROWGRP01 v2 carry, `build_maps=false` probe;
* W30 directory selector (`dir_path`, `boundary_probe`) and W32 multi-band
  sparse head pages / `for_heads` / paged-parallel Route;
* W33 precomputed `SelectionInput` (`XSBANDS1`) with empty `key_hi` terminal
  band and exact min/max/first-excluded groups;
* W35 bounded persistent rank metadata cache (`XSRKMC01`) on either the normal
  constructor or the W33 precomputed selection constructor.

## 3. Validation (fresh, this merged worktree)

All commands ran in the isolated worktree; evidence is in this directory.
`xsa`/`xsa_finish` are the existing W27 gated binaries
(`/tmp/w27-target-opt/release/xsa`, tool-cache `xsa_finish`); no default
product code changed.

| Check | Result |
| --- | --- |
| `cargo build --release --locked -p xsa` | pass (`supporting/cargo-build-default.log`) |
| `cargo test --release --locked -p xsa receipt_tests` | 2 passed (`supporting/cargo-test-receipt-tests.log`) |
| `lake build LexicalSuperband LexicalSuperbandMultiband ShapeRadixDirectory SuperbandRankCache` | pass (`supporting/lean-build.log`) |
| W33 `LexicalSuperband` axioms | only core `propext` for two list lemmas; arithmetic lemmas axiom-free (`supporting/lean-axioms.log`) |
| W28 gate 100 MB | pass, rows SHA `fe8f55f1…`, 0 view mismatches, group `e1365ca5…` (`w28-100m/`) |
| W29 middle gate 100 MB | pass, pairs 2 (m13 fixes 7 / 77), refusals 21, 0 view mismatches (`w29-middle-100m/`) |
| W29 middle gate 1 GB | pass, pairs 2 (m13 fixes 32 / 92), refusals 21, `--no-view-oracle --no-paged` (`w29-middle-1g/`) |
| W30 directory synthetic | pass, 44 checks (`w30-synthetic/`) |
| W30 directory 100 MB | pass, pairs SHA `62924794…`, battery 10, private refs `[]` (`w30-100m/`) |
| W30 directory 1 GB | pass, pairs SHA `2db32cbc…`, battery 5, private refs `[]` (`w30-1g/`) |
| W32 multi-band 100 MB | pass, 25 bands, rows SHA `fe8f55f1…`, group `e1365ca5…` (`w32-100m/`) |
| W32 multi-band 1 GB | pass, 330 bands, rows SHA `e4bd9c72…`, group `dc7cc81a…` (`w32-1g/`) |
| W33 full gate 100 MB | pass, 12 bands, 100,000,504 rows, 38,647,521 runs, row/group/chi/tail exact, pin `ee8d83b1…`, 91,598,584 B, refusals 25 (`w33-full-100m/`) |
| W34 combined gate 100 MB | pass, pairs 2 (11 / 2 bands; m13 fixes 7 / 77), refusals 2 (`w34-100m/`) |
| W34 combined gate 1 GB | pass, pairs 2 (156 / 20 bands; m13 fixes 32 / 131), refusals 2 (`w34-1g/`) |
| W35 rank-cache gate 100 MB | pass, rows SHA `fe8f55f1…`, cache 2,088,960 B / 58,776 records / 24,920 groups, rank_map 10.15×, view 3.98×, refusals 20 (`w35-100m/`) |
| W35 rank-cache gate 1 GB | pass, rows SHA `e4bd9c72…`, cache 19,816,448 B / 567,645 records / 227,571 groups, rank_map 12.53×, view 6.61×, refusals 2 (`w35-1g/`) |
| W35 cache on W33 selected band 0 | pass, manifest equal (excluding scratch) and row SHA equals W33 pin `b9715e7e…` (`w35-w33-cache-integration/`) |

Every gate reports `forbidden_spools=[]`/`forbidden_spools=0`. Default row stream
SHA-256 is unchanged at 100 MB (`fe8f55f1…`) and 1 GB (`e4bd9c72…`).

## 4. W33 exactness and pins (100 MB full corpus)

* Plan: 12 ordered closed bands from the W30 directory census
  (`c35513ff…`, 21,643,264 B); first `lo=empty`, last `hi=empty`, all internal
  `hi == next lo`, rows sum `n=100,000,503`, descriptors sum `95,434,516`.
  Shared selection pass: 6.75 s scan + 3.31 s finalize, 23,735,396 `(band,type)`
  records, 1,329,240,017 B exact selection files.
* Local bands: 12 sequential emits, total `100,000,504` rows (n+1 including row
  0 sentinel) and `38,647,521` runs; 11 fresh boundaries + 1 terminal, 11
  partial m1 boundary blocks regrouped by the N-way stitch; band row streams
  equal the global oracle slices, total row SHA
  `a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3`.
* Stitch: all 7 members equal the single-group oracle byte-for-byte:
  m1 35,967,704 B / 38,647,521 runs (sha `2e97605d…`), m4 12 B, m7 256 B,
  m10 0 B / 38,647,521, m11 4,830,960 B / 603,868, m12 306,720 B / 37,742,
  m13 30,095,856 B / 1,252,110; final carry fields equal oracle, 1,752
  cross-group m13 repairs applied (10,510 per-band fixes summed).
* Chi/tail: raw chi union 29,716,347 entries equals oracle in order and
  multiset (`4b197473…`); chunks equal oracle (`2784e154…`, 13,691,786 B);
  per-band production chi-only chunks equal canonical conversion; 12 tail-v2
  partials fold to 6,717,488 B `20bef2be…` equal to oracle.
* Canonical container: production `xsa_finish --assemble` output
  **`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`**,
  **91,598,584 bytes**, 10 canonical members, stitched members identical and
  `pin_exact=true` (also matches `/tmp/range-summary-100m/assembled.index`).
* Refusals (25) cover runtime gates, empty/reversed intervals, manifest
  magic/version/schema/closure/equal-split/row-end, state magic/version/
  adjacency/row-continuity/terminal-seed, selection magic/version, carry
  ROWLEDG1/version/magic/row_base/code, corrupt m1 stitch directory, stitch
  final-carry ROWLEDG1, forced-fresh refusals at continued boundaries and
  terminal next-band refusals. W30 selector parity on sampled bands
  (0, smallest, 11) and prefix `[empty,0a)` dispatch parity pass; equal-key
  closure probe at `K9` and tiny `[empty,02)` band pass.

## 5. W35 cache on W33 bands (exactness probe)

Using W33 band 0 selection (`selection-0.bin`, interval `[empty,2066)`,
9,868,574 rows / 9,368,841 descriptors / 2,110,933 types):

* `build-rank-cache` (directory `[empty,2066)`) produced
  `70aa3ed4…`, 127,369,216 B, 3,085,872 records, 2,110,933 groups, 4,681,702
  RMQ values; `verify-rank-cache` passed (31,088 page loads).
* `emit-local --selection` with and without `--rank-cache`:
  identical 118,410,888 B row stream, SHA
  `b9715e7e835550f692f430e9d541c528d448bfcfb230990b63bddb62965a9be5`
  equal to the W33 band 0 pin; manifests identical after removing `scratch`.
* Cache arm: raw LCE calls 3,025,951 → 480,668; outside prev-LCP calls
  255,419 → 0; local_lce_calls unchanged 22,553; metadata bytes 512,877,104.
* Honest cost: for this single very large band the cache file is 127 MB and
  each slice streams all record/group pages twice; rank_map_s was 4.15 vs 3.27
  (view 4.39 vs 3.54 s) under shared-host load, i.e. exact but slower than
  local closure for one band. Persistent reuse pays on multi-slice work sets
  (proven in `w35-100m/`, `w35-1g/`).

## 6. Remaining gaps / limits

* **W33 local metadata still ~100× global view scratch in aggregate.**
  Post-merge per-group RMQ normalization reduces aggregate local metadata from
  the W33 branch's 6,275,132,120 B (107.7×) to 5,826,766,336 B
  (`metadata_ratio_vs_global_view = 100.02×`, global view scratch
  58,258,522 B); peak band metadata is 525,725,328 B and rank-map sum is
  39.72 s. Each band still rebuilds its own rank map unless a W35 cache covers
  its groups.
* **W33 selection files remain large**: 1,329,240,017 B (23,735,396 records at
  56 B each); compact delta/streamed selection storage is not implemented.
* **W35 cache integration gaps**: selection constructor can use a cache and is
  exact, but there is no cache builder directly from W33 selection files (the
  probe builds from the band interval via W30 directory), no sparse page index
  (each slice streams the whole cache file twice), and a single huge band's
  cache can cost more than local closure. No incremental cache merge/shared
  in-process reader.
* **No full W33 1 GB pin and all 100 MB full-partition cuts were fresh**:
  continued mid-run boundaries are proven by the W29 two-band probe and W34
  pair2; W33 1 GB projects to ~45 min+ and was not attempted here. W33's N-way
  stitch/assembly remains private lab glue; the product assembler still
  requires a single stitched group plus empty-fix carry copy.
* **No product activation**: default builds, public commands, pins, journal v4,
  chi-only writer, tail-v2 and accepted artifacts are unchanged. The new
  `lexical_superband_full.hpp` and `occurrence_rank_cache.hpp` are private
  compile/runtime gated only.
