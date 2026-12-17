# W21: gated paged immutable Route job directory / bounded active window prototype

Base: main `b95a2fbe`. Isolated worktree only; no push/merge. No
Emender/Tier-2/Architecture-B edits. Default build/runtime path, public
`xsa build` surface, default geometry, default route and pinned outputs are
unchanged. The prototype is behind a private compile/runtime gate:

```
compile: XSA_BUILD_PAGED_ROUTE_DIRECTORY=1
         -> -DPFP_PAGED_ROUTE_DIRECTORY for pfp_rows, range_native, range_fragment
runtime: PFP_PAGED_ROUTE_DIRECTORY=1   # 0/unset is the unchanged resident path
         PFP_ROUTE_DIRECTORY_PAGES=1..64          (default 8)
         PFP_ROUTE_DIRECTORY_CREDIT=<bytes>       (default pages * page_bytes)
         PFP_ROUTE_DIRECTORY_PLAN_CACHE=1..16384  (default 4096)
```

A default-compiled binary ignores the runtime gate entirely. All new output is
additive stderr diagnostics in the helper stage log:
`PFP_ROUTE_DIRECTORY phase=publish|final ...`,
`RANGE_NATIVE_SHARED_PLAN mode=immutable ...`, and named refusals
`PFP_ROUTE_DIRECTORY_REFUSED kind=invalid_control|directory_credit|page_credit|magic|version|corrupt|truncated|geometry|band_range|page_range|lane_range ...`.

## 1. Problem and scope

At 10 GB / 64 lanes / 1,247 bands, the flat `Route` metadata (`Band` 48 B +
64 `Layout` 80 B per band) costs 6,444,496 B in `RowsFloor`; at 100 GB the
stocktake projects 32.09 MB (6,210 bands) or 64.19 MB (12,420 bands), and at
the Pile sensitivity 840.8 MB (162,696 bands). `LaneEngine` also calls
`Emit::prepare` per lane, which re-runs `Planner::build` instead of sharing one
immutable finished plan.

W21 implements the bounded, exact prototype:

1. **Immutable file-backed Route directory.** After `Route::build` finishes
   refinement, the final `bands` and per-stripe `slices` are written once to a
   private, immediately unlinked scratch file in lexical band order, then the
   resident `std::vector<Band>`/`std::vector<Layout>` storage is released.
   `Route::band_count()/band_capacity()/layout_capacity()/band()/layout()` keep
   the original capacity values for `RowsFloor`/slot fitting, so plan bytes and
   slots remain exact; data reads go through the paged directory.
2. **Page/superband lookup and bounded active window.** Each page stores
   `PAGE_BANDS=64` lexical bands: fixed `DirBand` (48 B) slots followed by
   `PAGE_BANDS*team` `DirLayout` (80 B) slots. A bounded LRU page cache
   (`PFP_ROUTE_DIRECTORY_PAGES`, default 8 pages = 2,654,208 B at team 64) holds
   the active window; internal `Route`/planner reads copy records under the
   cache lock (no exposed long-lived pin), while the public `pin()` API keeps
   strict `page_credit` refusal semantics. One directory fd is used for all
   `pread`s (`fd_used=1`, creation `fd_peak=2`).
3. **Versioned, checksummed publication.** Header magic `XRPAGED1`, version 1,
   page magic `XRPAGE01`; FNV-1a checksum over each page header+payload and the
   header, plus one deterministic digest over the complete lexical page
   sequence. Corrupt/magic/version/truncated/geometry pages refuse by name.
4. **One immutable shared plan.** `Engine` publishes one `SharedPlanData` after
   the final slot geometry is known (`RANGE_NATIVE_SHARED_PLAN publishes=1`).
   Fit-only plans read band `(d,rows)` through the paged directory with no job
   copy (`resident_bytes=0`); refined plans keep at most
   `PFP_ROUTE_DIRECTORY_PLAN_CACHE` jobs resident and spill the tail beside the
   postings. Every `LaneEngine` `Emit::prepare` adopts the shared plan
   (`plan_adopts` counts lanes) instead of re-running `Planner::build`; a
   mismatched slot geometry refuses explicitly (`kind=plan_geometry`).
5. **Fallback.** Gate unset/`0`, or a default-compiled binary, takes the
   unchanged resident `bands`/`slices` path. No logical partition algorithm,
   posting encoding, band boundaries, job/ranges or output bytes changed.

## 2. Exact parity and pins

### 100 MB and 1 GB full builds (gate off / gate on / default binary)

Identity: both binaries were built from this dirty worktree at `source_sha256=87748856de8c107b9ff5b4afb10da94aa38ac17d78e28e3538864e333222c7b6` (`git=b95a2fbe47bc99ecf129600e6494856fe1e2eb95-dirty`); default bundle `9c16f7a8fda4115a514fae69e3cb185fca24c2463a01f6cd492046ed9f23904b`, gated bundle `2a1c7b67c2c755cab5a59712adba364ab7308ac0f3be4a7b9f9b6a70a5ce442d`.

`xsa/tests/range_fragment.py` exact full product runs, including its 28
plan-fragment/carry/journal/group-log refusal checks and context checks. All
three arms used `PFP_PAGED_ROUTE_DIRECTORY=1` for the default binary (ignored)
and gate-on; gate-off unset.

| Rung / geometry | Gate arm | Full index pin (bytes) | Full plan SHA-256 | Directory/shared plan |
|---|---|---|---|---|
| 100 MB g16 w16 L16 target 1,000,000 grant 1 GiB | off (`xsa-paged`) | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` (91,598,584 B) | `918c3ea90ad3b64271e60b81843aaa3d804f0d791a757f605a175c2e343c6c61` | no directory line |
| 100 MB same | on (`xsa-paged`, env=1) | `ee8d83b1...` exact | `918c3ea9...` identical | bands 146, flat 193,888 B, pinned 258,048 B (3 pages), digest `08ba15f46d4899b1`, `plan_builds=1 plan_adopts=16` |
| 100 MB same | default binary, env=1 | `ee8d83b1...` exact | `918c3ea9...` identical | no directory line (compile gate ignored) |
| 1 GB g142 w64 L64 target 10,000,006 grant 1 GiB | off | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` (846,903,896 B) | `f6c0f3bace88f575d7d7b2b48048a2242ec7a4edf6f035a970ccdd910085abc2` | no directory line |
| 1 GB same | on | `5aa10bac...` exact | `f6c0f3ba...` identical | bands 142, flat 733,856 B, pinned 995,328 B (3 pages), digest `6e5da91b5e714d63`, `plan_builds=1 plan_adopts=64` |
| 1 GB same | default binary, env=1 | `5aa10bac...` exact | `f6c0f3ba...` identical | no directory line |

At 100 MB/1 GB the full outputs, containers, journals, carries, chi, context
logs and plan bytes are byte-identical across gate off/on/default. The 100 MB
gate arm shows 16/16 utility lanes adopting the single shared plan; 1 GB shows
64/64.

### 100 MB plan-only gate (17 arms / 17 checks)

`xsa/tests/paged_route_directory_gate.py` on the 100 MB fixture, groups 16,
workers 16, lanes 16, target 1,048,576, grant 1 GiB:

- gate-off plan SHA `84dab417549563c19de0e092610574844dfdb29040c5bfdeb778d8c8a28931a2` (137 jobs, 16 ranges, slots 19,426,718, budget 1,073,741,792);
- gate-on plan bytes and every logical `PFP_RADIX`/`PFP_RADIX_PHASES`/
  `RANGE_NATIVE_CAPACITY`/`RANGE_NATIVE_PLAN_CAPACITY`/`RANGE_NATIVE_PLAN_REFINE`/
  `RANGE_FRAG_PLAN` field identical; `plan_builds=1`;
- page-cache determinism: `PFP_ROUTE_DIRECTORY_PAGES` 1/2/8/16 and
  `PFP_ROUTE_DIRECTORY_PLAN_CACHE` 16/4096/16384 all give identical plan bytes
  and identical directory digest `04c2982174a58478`; only cache accounting
  changes;
- refusals: invalid gate, pages 0/65/abc, credit 0, plan-cache 0/16385
  (`kind=invalid_control`), credit below window requirement
  (`kind=directory_credit`), and default compile-gate ignored.

### 10 GB plan-only ladder (64 workers/lanes, 512 groups, target 100,000,000)

`gates/pfp_plan_ladder.py` with `taskset -c 0-63`, fresh work under
`/mnt/nvme1n1/erikg/w21/plan10g-{paged,current}`; gate-on arms ran with
`PFP_PAGED_ROUTE_DIRECTORY=1` on the gated binary; gate-off arms ran the same
binary with the env unset. Raw metrics are in `ladder-10g-paged/` and
`ladder-10g-current/`; combined comparison in `metrics.tsv`.

| Arm | Grant/lane | Plan SHA-256 | Slots final | Bands | Flat metadata B | Pinned window B | Pages / loads / evictions | Lookup bytes | Wall s | Route wall s | Max RSS KiB | Sampled Pss_Anon / File / RSS KiB |
|---|---:|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---|
| 1 GiB, gate off (current) | 1,073,741,824 | `cf97a5b064fc14acf190ecc78f83a1e00a28e502b483488308e311becd12c22f` | 18,129,124 | 1,247 | 6,444,496 | resident | - | 0 | 373.04 | 297.96 | 22,546,040 | 272,180 / 22,403,589* / 22,658,784 |
| 1 GiB, gate on | 1,073,741,824 | `cf97a5b0...` identical | 18,129,124 | 1,247 | 6,444,496 | 2,654,208 | 20 / 80 / 72 | 26,542,080 | 380.27 | 305.61 | 22,573,596 | 272,176 / 22,403,415 / 22,658,112 |
| 4 GiB, gate off (current) | 4,294,967,296 | `ac0f172316b9b6d4f89a03c6bf2008152bb587fb1e21f1efc98340fec7c9d6ec` | 75,571,776 | 260 | 1,343,680 | resident | - | 0 | 214.64 | 129.19 | 22,416,472 | 127,668 / 14,871,083* / 22,513,304 |
| 4 GiB, gate on | 4,294,967,296 | `ac0f1723...` identical | 75,571,776 | 260 | 1,343,680 | 1,658,880 | 5 / 5 / 0 | 1,658,880 | 197.72 | 113.76 | 22,429,932 | 127,664 / 22,403,667 / 22,512,328 |

\*The gate-off 4 GiB sampled Pss_File is lower than its max RSS (VmHWM high water
22,416,472 KiB and sampled RSS 22,513,304 KiB); the sampler missed/reclaimed
file pages during that arm. Process RSS is dominated by ~22.4 GB of file-backed
View/column mappings at 10 GB, so the 3.79 MB (1 GiB) resident-metadata saving
is not visible as a process-RSS delta; exact directory accounting is:

- 1 GiB: flat 6,444,496 B released; directory file 6,639,616 B (unlinked
  scratch); pinned peak 2,654,208 B = 8 pages × 331,776 B; credit 2,654,208 B;
  `fd_used=1 fd_peak=2`; `publish_s=0.172019`; `plan_builds=1 plan_adopts=0`
  (plan-only has no `LaneEngine`); shared plan `resident_bytes=0`
  (`plan_from_bands=1`).
- 4 GiB: flat 1,343,680 B released; directory file 1,662,976 B; pinned peak
  1,658,880 B = all 5 pages; credit 2,654,208 B; `publish_s=0.004357`;
  `plan_builds=1`.
- Gate-on and gate-off logical fields (`PFP_RADIX`, `PFP_RADIX_PHASES` kept
  counters, `RANGE_NATIVE_CAPACITY`, `RANGE_NATIVE_PLAN_CAPACITY`,
  `RANGE_NATIVE_PLAN_REFINE`, `RANGE_FRAG_PLAN`) are identical; `slots`,
  `budget_bytes`, `posting_extent/peak`, `refined_offsets`, band count and
  depth are unchanged. Plan-only `Planner::build` reads 20 pages through the
  directory once: `planner_s` 0.018 s vs 0.000011 s gate-off (1 GiB), 0.00194 s
  vs 0.000003 s (4 GiB); publish is 0.17 s at 1 GiB, 0.004 s at 4 GiB.
- Host load: gate-on 1 GiB `20.22… -> 57.95…`, gate-off 1 GiB `45.06… -> 51.67…`,
  gate-on 4 GiB `57.95… -> 52.15…`, gate-off 4 GiB `88.97… -> 67.77…`. Timings
  are indicative; exact plan bytes/SHAs/logical fields are the deterministic
  result. No controlled wall-time improvement is claimed; publish/page-load
  overhead is small at 10 GB.

## 3. Unit, corruption, page-window and credit tests

`xsa/tests/paged_route_directory_test.cpp` (compiled with
`-DPFP_PAGED_ROUTE_DIRECTORY -fopenmp`; `tests/unit.log`):

```
PAGED_ROUTE_DIRECTORY_TEST_PASS bands=1247 pages=20 failures=0
```

It checks exact round-trip of every `Band`/`Layout`, deterministic directory
bytes, page-cache window bounds across cache sizes 1/2/8/16 (`max_cached_pages
<= cap`, `pinned_peak_bytes <= credit`), random-order lookups with evictions,
`verify_all` per-page checksum/digest, and forked refusal cases for: invalid
gate/pages/credit/plan-cache controls; `directory_credit`; `page_credit` under a
held pin; magic, version, header checksum, truncation, page payload checksum
and `verify_all` corruption.

`xsa/tests/paged_route_directory_gate.py` covers the real helper: plan parity,
page/plan-cache determinism, `plan_builds=1`, shared-plan publication, default
binary compile-gate ignore, and the refusal controls above at 100 MB
(`tests/gate-100m.log`, `tests/gate-100m-summary.json`).

Other tests: `tests/plan-accounting-paged.log` (gated binary, gate off:
`jobs=137 ranges=16 final_bands=137 max_depth=13`, plan SHA `84dab417…`),
`tests/cargo-test.log` (`cargo test --release --locked -p xsa receipt_tests`: 2
passed), `tests/build-pfp-*.log` (off/on/default CLI smoke),
`tests/compile-finite-route64-gated.log`,
`tests/compile-range-native-gated.log` (clean gated compile).

## 4. 100 GB / Pile partial plan sizing (not a 100 GB build)

No 100 GB plan-only or full build was run in this lane; the stocktake projects
~1–2 h for a plan-only 100 GB arm and the shared host was loaded. Instead the
exact directory writer/reader was measured with the real format at the
stocktake band counts and 64 lanes (`tests/sizing.log`, synthetic exact
records):

| Bands (geometry) | Flat metadata B | Directory file B | Pinned window B (8 pages) | Page loads | Page read bytes | Saved vs flat B | Window/flat |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1,247 (10 GB measured) | 6,444,496 | 6,639,616 | 2,654,208 | 20 | 6,635,520 | 3,790,288 | 0.412 |
| 6,210 (100 GB ideal packing) | 32,093,280 | 32,518,144 | 2,654,208 | 98 | 32,514,048 | 29,439,072 | 0.083 |
| 12,420 (100 GB plausible) | 64,186,560 | 64,700,416 | 2,654,208 | 195 | 64,696,320 | 61,532,352 | 0.041 |
| 162,696 (Pile sensitivity) | 840,812,928 | 843,710,464 | 2,654,208 | 2,543 | 843,706,368 | 838,158,720 | 0.0032 |

Projected capacity effect **if** `RowsFloor` later replaces the flat
band/layout charges with the bounded window credit (not enabled here to keep the
exact plan/slots parity above; using the stocktake ~56.17 B/slot flat charge):
6,210 bands frees 29.44 MB ≈ 524k slots; 12,420 bands frees 61.53 MB ≈ 1.10M
slots; 162,696 bands frees 838.16 MB ≈ 14.9M slots. These are arithmetic
projections from the exact directory sizes, not a measured 100 GB/Pile run and
not a one-day performance claim.

## 5. Lean invariant

`lean/PagedRouteDirectory.lean` (registered `lean_lib PagedRouteDirectory`)
proves in core Lean (`tests/lean-build.log`, `tests/lean-axioms.log` only
`propext`, `Classical.choice`, `Quot.sound`; no Mathlib/`sorry`/new axioms):

- `pageOf_lt_pageCount`: every in-range lexical band maps to an existing page;
- `pageBandsIn_le`: a page holds at most `pageBands` records;
- `band_inside_its_page`: a band lies in its page's `[p*pageBands, p*pageBands + pageBandsIn)` range;
- `pageBandsIn_pos`: every live page has at least one record;
- `cache_within_credit`: caching ≤ the window page count stays within the window credit.

## 6. Changed files

- `xsa/runtime/rolling/paged_route_directory.hpp` (new): versioned immutable
  band/layout page format, checksums/digest, bounded LRU page window, one-fd
  reads, `pin`/`copy_layouts`, credit/control parsing and named refusals.
- `xsa/runtime/rolling/finite_route64.hpp`: include/gate, `Route` directory
  ownership and accessors, publication after exact build logs, release of flat
  vectors, directory report line, paged `visit` with layout snapshot, shared
  plan slot/counters fields.
- `xsa/runtime/rolling/finite_emit_refine.hpp`: `PlanJobs`/`Planner` use Route
  band accessors; gated `SharedPlanData` immutable plan, `freeze`/`adopt` with
  bounded plan cache/tail, fit-only from-bands mode.
- `xsa/runtime/rolling/finite_emit64.hpp`: band accessors in `skip`/`prepare`/
  `emit_arrays`; gated shared-plan adoption with slot-geometry check.
- `xsa/runtime/pfp/range_native.cpp`: `RowsFloor` uses preserved capacities;
  Engine publishes one shared plan (`RANGE_NATIVE_SHARED_PLAN`) when gated.
- `xsa/runtime/pfp/rows.cpp`: band/capacity accessors for the row path.
- `xsa/build_tools.py`, `xsa/build.rs`: `XSA_BUILD_PAGED_ROUTE_DIRECTORY`
  compile gate (`-DPFP_PAGED_ROUTE_DIRECTORY` for pfp_rows/range_native/
  range_fragment) and cargo rerun key.
- `xsa/tests/paged_route_directory_test.cpp`, `xsa/tests/paged_route_directory_gate.py`.
- `lean/PagedRouteDirectory.lean`, `lean/lakefile.lean`.
- this receipt (`README.md`, `gate-summary.json`, `metrics.tsv`,
  `source.sha256`, `tests/`, `ladder-10g-paged/`, `ladder-10g-current/`).

## 7. Remaining gaps / next wiring

1. **Construction metadata is still flat.** The directory is published after
   `Route::build` refinement; the transient construction `bands`/`slices`
   arrays (the 98.66 MB Route floor in the 100 GB partial snapshot) are not yet
   paged. Only the immutable post-construction directory and active window are
   file-backed here.
2. **RowsFloor/slots unchanged deliberately.** To preserve exact plan bytes
   (`cf97a5b0…`, `ac0f1723…`, `84dab417…`, `f6c0f3ba…`) and pins, the slot
   budget still charges flat band/layout bytes; the capacity gain is projected
   in §4, not admitted. A future approved policy must replace those fixed terms
   with the bounded window credit and re-qualify all gates.
3. **Page-cache policy.** Default 8 pages (512 bands at 64 lanes) gives 80 page
   loads / 72 evictions for the 10 GB 1 GiB plan-only boundary probes; a
   superband prefetch/locality policy or an explicit larger window is next if
   device read bytes matter. `PFP_ROUTE_DIRECTORY_PAGES`/`_CREDIT` already let
   a run declare a larger bounded window.
4. **Refined (non-fit) shared plan.** `SharedPlanData::freeze` supports a
   bounded resident prefix plus private unlinked tail, but real qualification
   arms are all fit-only (`plan_from_bands=1`, `resident_bytes=0`); the non-fit
   path needs a synthetic/forced local-pass qualification before relying on it.
5. **100 GB / Pile unmeasured.** No 100 GB plan-only/full build or Pile run was
   executed. No one-day Pile performance claim is made.
