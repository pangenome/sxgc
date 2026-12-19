# W68 — fix W60 compact-lift page/slab sizing regression

Base: `main` `0f7ce42a` ("docs: record W64 prep optimization"). Isolated
worktree; one writer; no push/merge; no Emender/Tier-2/Architecture-B edits;
no new product flag, gate, or alternate builder; no full 100 GB run. Receipt:
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/online-tape-machine/lift-page-fix-w68/`.

## 0. Regression and result

W66 (child run `b4661ba6`, aborted by supervisor decision B) recorded the
W60 compact-lift blocker on a real 100 GB default build:

* lower tape `columns/parse.u64` is `XSCIDS01` with width `lw=4`;
  census `n=3,181,334,488 m=102,360,138 k=98,154,385 owned=3,074,358,816`;
* W60 `lift.cpp` computed `pages = ceildiv(c.n*lw, PAGE)` = **3,106,772**
  and reused that count as the Scatter `IdPage` slab cap `ip`, but a complete
  Scatter needs `ceildiv(c.n, PAGE/8)` = **6,213,544** IdPages;
* the slab was half-sized -> `Scatter::complete=false` -> ~50% page
  evictions, each packing/flushing/reading a page; partial lift at 64 min
  emitted **495.2 GB rchar, 499.2 GB wchar, 845.4 GB write_bytes**, no
  `PFP_LIFT_TIME` and wave 1 unfinished (W66 abort at 5,111 s arm wall).

W68 separates the two page counts and prices the real resident slab:

1. `xsa/runtime/pfp/lift.cpp:185-188`: `lower_pages = ceildiv(c.n*lw, PAGE)`
   caps the packed lower-tape read caches (`cp`); `id_pages =
   ceildiv(c.n, PAGE/8)` caps the Scatter destination slab (`ip`). At 100 GB
   width 4 this restores `id_pages = 6,213,544` (slab `25,500,384,576 B`,
   25.50 GB) instead of 3,106,772. `fixed` and `slots` still charge
   `ip*sizeof(IdPage)` exactly, so the array dial stays bounded by `memory`.
2. `lift.cpp:197-210,242`: the shape footprint is now the whole resident slab
   payload `slab_bytes = 8*c.n` (one `U` target per ordinal, independent of
   packed inverse width); the documented `margin = memory -
   usable(room/3)/sizeof(IdPage)*PAGE` pricing is unchanged. Compact width
   4/5 inverses no longer under-price the resident slab. If the whole slab
   does not fit the allowance, automatic selection uses bounded destination
   buckets; a forced resident (`XSA_PFP_LIFT_BUCKETS=0`) that cannot complete
   now refuses explicitly before any output/temp file is created:
   `incomplete ID inverse scatter slab (insufficient ID lift budget)`.
3. `xsa/runtime/pfp/pages.hpp:42,59-63`: `Scatter` tracks `evictions`
   (replaced pages during `set`) and `reloads` (old-page reads on an
   incomplete slab); `lift.cpp:339-344` reports `slab_pages`,
   `slab_pages_needed`, `slab_complete`, `slab_evictions`, `slab_reloads` on
   `PFP_LIFT lower=...`.
4. `xsa/runtime/pfp/lift_buckets.hpp:17-42,83-86`: `Layout` carries the
   inverse width, `bytes()` includes the packed write block `batch*width`,
   and `batch_size` prices it against the same `ip*sizeof(IdPage)` budget
   (the packed buffer was added by W60 but uncharged before).
   `PFP_LIFT_BUCKETS` reports `packed_bytes`; shape `sink_arrays` now equals
   `buffer_bytes + packed_bytes`. A layout with no room still refuses with
   `insufficient destination bucket budget`.

No wire format, compact header, journal receipt format, product option,
gate, flag, or builder changed. Serial expand ownership and parallel sort
lanes are untouched; only sizing/diagnostics/refusal changed.

## 1. Exact gates

The release bundle (`83c49473…`, source `49a7e1af…`, xsa `153cfd20…`) was
built with `cargo build --release --offline --locked -j 8` on the patched
worktree. Host load was low (~6-10) for the clean lift benches and rose
during the later full builds; timings are recorded, not quiet-window claims.

| gate | result |
|---|---|
| 100 MB full default (`real-v10-map100`, fresh scratch) | **`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`**, 91,598,584 B — exact |
| 1 GB full default (`rolling-build-1g`, fresh scratch) | **`5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`**, 846,903,896 B — exact |
| 100 MB forced descent (`-m 128M -j 4`, lift executes at P2->P1) | **`ee8d83b1…`**, 91,598,584 B — exact; `PFP_LIFT lower` `slab_pages=6193 slab_pages_needed=6193 slab_complete=1 slab_evictions=0 slab_reloads=0` |
| 1 GB direct lift on compact columns | inverse **`3fef67bd…`** = direct/product inverse; w4 total **10.11 s** (old W60 slab **95.83 s**) |
| 100 MB direct lift on compact columns | inverse **`c39cba9b…`** = direct/product inverse; total **0.55 s** |
| `pfp_lift.py` | PASS (incl. new lw=4/5/8 slab/complete assertions and forced-resident refusal) |
| `pfp_parse.py` | PASS |
| `pfp_hash_split.py`, `pfp_vocab_buckets.py`, `pfp_rows.py`, `pfp_row_funnel.py`, `raw_rank_view64_scatter.py`, `pfp_direct_summary_seam.py`, `raw_rank_view64_test.py` | PASS |
| `build_pfp.py`, `build_pfp_resume.py`, `default_fast_stack_guard.py` | PASS |

Column hashes in the fresh full builds equal W60/W64 (`100 MB` parse
`3df1eb19…`, typemeta `883a2394…`, inverse `c39cba9b…`; `1 GB` parse
`6d4b3e6e…`, typemeta `5263070b…`, inverse `3fef67bd…`).

## 2. Compact-lift sizing and performance (1 GB matched pair, /dev/shm)

Same columns, memory `8,589,934,592`, cap `1,528,830,863`, taskset-free,
low host load (~6.5); `/proc/<pid>/io` sampled every 2 ms. The old binary is
the pre-fix W60 `lift.cpp` shipped at `475fad8b` (`/tmp/w68-base-pfp_lift`,
sha `e198b6db…`); the new binary is the patched bundle stage (`95034b2b…`).

| arm | slab pages / needed | complete | total s | expand s | rchar GB | wchar GB | syscr | syscw | evictions / reloads |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| old W60, w4 | 31,040 / 62,079 | 0 | 95.83 | 90.95 | 22.953 | 22.810 | 11,017,916 | 11,385,319 | not instrumented (~half slab) |
| fixed, w4 | 62,079 / 62,079 | 1 | **10.11** | 5.16 | **0.651** | **0.634** | 127,811 | 557,294 | **0 / 0** |
| fixed, w32 | 62,079 / 62,079 | 1 | **8.51** | 5.11 | 0.651 | 0.634 | 127,842 | 557,410 | **0 / 0** |
| W64 reference (observed, same 1 GB columns, W60 code) | 31,040 / 62,079 | 0 | 89.36 (w4) / 89.61 (w32) | 85.1 / 86.5 | — | — | — | — | not measured |

The fixed 1 GB lift is `0.113x` (w4) / `0.095x` (w32) of W64's 89.36 / 89.61 s
(8.8x / 10.5x faster); its logical read/write volume falls 35x/36x and
syscalls 86x/20x because the complete slab takes zero evictions/reloads.
`/usr/bin/time -v` max RSS rose 1,034,240 -> 1,161,216 KiB (+127 MB, the
complete slab), still far inside the 8 GiB grant. Output SHA is identical in
all arms (`3fef67bd…`).

100 MB direct lift (`columns/parse.u64` + generated level-1): 0.55 s, rchar
64.91 MB, wchar 63.28 MB, `slab_pages=6193 slab_pages_needed=6193
slab_complete=1 slab_evictions=0 slab_reloads=0`, inverse `c39cba9b…`.

### Directional 100 GB projection (no 100 GB run)

At 100 GB width-4 lower tape, `id_pages=6,213,544` (slab 25.50 GB) and the
complete slab removes all scatter evictions/reloads. Scaling the measured
1 GB old/fixed `rchar`/`wchar` by `3,181,334,488 / 31,784,026 = 100.1x`:

* old slab: ~**2.30 TB rchar / 2.28 TB wchar** destination reload thrash
  (consistent with W66's 495 GB/499 GB after 64 min unfinished);
* fixed: ~**65 GB rchar / 63 GB wchar** total (lower 12.7 GB read once +
  postings 49.2 GB + inverse 12.7 GB write once), zero scatter reloads.
* Lift internal projection returns to W57's complete-slab compute floor:
  expand ~739 s (W57) + parallel sort ~150 s (W64 ratio) + route/count/view
  ~214 s + finish ~30 s = **~1.13 ks**. That restores W64's prep projection
  (~2.55 ks, range 2.3-2.8 ks, 0.58-0.71x W57) instead of W66's >5 h abort.

## 3. Tests added/updated

`xsa/tests/pfp_lift.py`:
* asserts shape `footprint == 8*n` (resident slab payload, independent of
  packed inverse width);
* asserts `slab_pages_needed == ceildiv(n,512)` and, for every resident run,
  `slab_pages >= needed`, `slab_complete == 1`, `slab_evictions == 0`,
  `slab_reloads == 0`; bucketed runs report `slab_pages=0,
  slab_complete=0` and `sink_arrays == buffer_bytes + packed_bytes`;
* adds compact lower-tape fixtures for **lw=4, lw=5, lw=8** (`n=2048`,
  shifted alphabets `1<<16 / 1<<32 / 1<<48`), asserting that needed IdPages
  exceed lower-tape cache pages for widths 4/5 and equal for 8, and that
  every lift output equals the independent direct inverse;
* adds an explicit refusal test: forced resident (`XSA_PFP_LIFT_BUCKETS=0`)
  at a grant too small for the complete slab fails with `incomplete ID
  inverse scatter slab` and leaves no destination file (the check now runs
  before `View`, postings or output creation).

## 4. Remaining blockers / residual risks

* **Full 100 GB gate still not rerun.** W66 was aborted at this regression;
  a fresh ordinary-default full 100 GB exact gate is still the arbiter for
  the W64/W68 projection. No full 100 GB run was made here.
* **Expand/sort compute floor remains.** At 100 GB the fixed lift still pays
  the W57 expand floor (~739 s), route/count (~207 s), finish (~30 s), and
  compact packed-token loads; W64 sort parallelism is retained. One-day wall
  is not claimed.
* **Forced resident at under-sized grants now refuses** instead of silently
  thrashed (intentional); auto still selects bounded buckets when the whole
  slab does not fit. Bucket arrays are charged against the same slab budget
  and the packed write block is now included.
* **Historical shape-residency `pin.py` uses retired `--consumers`** and is
  stale relative to current CLI; it was not edited. Shape selection is
  covered by `pfp_lift.py` and the 100 MB forced-descent build above.
