# W71 — deterministic parallel lift expand/scatter on the complete resident slab

Base: `main` `2421daf3` ("docs: dispatch W70-W73 small-scale lanes during W69").
Isolated worktree; one writer; no push/merge; no Emender/Tier-2/Architecture-B
edits; no new product flag, gate or builder; no 10 GB/100 GB run. W69's full
100 GB default build (and the other small-scale lanes) ran concurrently on the
host; every load sample is recorded in `logs/` and `metrics/summary.json`, and
all lift benches are `taskset -c 0-31` / directional, not quiet-window claims.
Receipt: `gates/receipts/pfp-scale/range-native-proof/slice-primitive/online-tape-machine/lift-expand-w71/`.

## 0. Result

W68 fixed the compact-lift slab sizing, so the 1 GB/100 GB lift takes the
complete resident `Scatter` slab (`slab_evictions=0`, `slab_reloads=0`) instead
of thrashing half-size pages. W64 measured the remaining floor: lift is
**expand-bound** — 1 GB `expand=85.1/86.5 s` serial in W64 (then `5.16/5.11 s`
with the W68 complete slab), and W57's 100 GB expand floor is **738.9 s**.
Only sort was parallel; every wave expanded its ranges one at a time.

W71 parallelizes the expand/scatter of the **complete resident slab**:

* Every range in a wave emits exactly `ranges[i].mass` ranks, so its starting
  rank is a fixed prefix of earlier ranges' masses. The global rank mapping is
  therefore independent of execution order: the complete slab stores each
  ordinal exactly once, and disjoint ranges scatter concurrently into disjoint
  ordinals with the same sorted order and the same tie/merge semantics.
* `pages.hpp`: on a complete slab the page index is the key and `set()` writes
  the ordinal directly; `finish()` flushes pages by index. No lazy page
  replacement, no reload, no extra memory, and the same bytes are written once.
* The expand team is the existing bounded team (`workers` from `-j`/grant
  controls): one lane per range in the wave, at most `min(workers, ranges)`.
  The destination-bucket path keeps its single writer (per-bucket cursors and
  write buffers would need unbounded extra credit) and remains exact.
* `View::expand()` returns failure instead of calling `fail()` inside a
  parallel region; continuation-rank and induced-mass failures are checked in
  deterministic range order after the team joins. Refusal/status diagnostics
  (`insufficient ID lift budget`, forced-resident refusal, `slab_*`,
  `PFP_LIFT_BUCKETS`) are unchanged. `PFP_LIFT_LANES` now reports
  `expand_lanes`/`expand_team`; `PFP_LIFT_TIME` reports `expand_team_sum` and
  `expand_lanes_max`.

1 GB direct lift (`/dev/shm`, exact inverse `3fef67bd…`, 8 GiB grant, cap
`1,528,830,863`, taskset 0-31, clean-ish pair while W69 was in vocab-buckets,
load 8.75–9.97): expand falls **4.287 → 0.838 s** (0.196x) at w4 and
**3.958 → 0.322 s** (0.081x, 12.3x faster) at w32; total falls `8.764 → 5.498 s`
and `7.104 → 3.792 s`. Against W68's reported fixed w4/w32 (`10.111/8.514 s`)
the new totals are **0.544x / 0.445x**, with the same complete slab, zero
evictions/reloads, identical logical I/O and output. 100 MB direct lift is
`0.483/0.492 s` (expand `0.053/0.054 s`), exact `c39cba9b…`.

## 1. Exact gates

Release bundle `71c9fe09a12c963d6f55ceb0135af9ed2bc4b5f1ff69264d4e80f7ed9502305e`
(source `67135f67…`, xsa `1b233edb…`, stage `pfp_lift` `91915496…`), built with
`cargo build --release --offline --locked -j 8` on the patched worktree.

| gate | result |
|---|---|
| 100 MB full default (`real-v10-map100`, fresh scratch, taskset 0-63) | **`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`**, 91,598,584 B — exact; wall 18.56 s, load 176→208 |
| 1 GB full default (`rolling-build-1g`, fresh scratch, taskset 0-63) | **`5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`**, 846,903,896 B — exact; wall 104.30 s, load 196→154 |
| 100 MB forced descent (`-m 128M -j 4`, lift executes at P2->P1) | **`ee8d83b1…`**, 91,598,584 B — exact; `PFP_LIFT lower` `slab_pages=6193 slab_pages_needed=6193 slab_complete=1 slab_evictions=0 slab_reloads=0`; `expand_lanes_max=4 expand_team_sum=9`; lift total `0.768 s`, expand `0.100 s`; wall 80.38 s, load 208→211 |
| 1 GB direct lift on compact columns (`/dev/shm/w68-1g`) | inverse **`3fef67bd…`** = direct/product inverse in base/new at w4 and w32; `slab_pages=62079 needed=62079 complete=1 evictions=0 reloads=0`; `expand_lanes_max=4/32` |
| 100 MB direct lift (`/dev/shm/w68-100`) | inverse **`c39cba9b…`** = direct/product inverse in base/new at w4 and w32; `slab_pages=6193 needed=6193 complete=1 evictions=0 reloads=0` |
| `pfp_lift.py` | PASS (incl. lw=4/5/8, slab complete/evictions0/reloads0, forced-resident refusal, new parallel resident output/counter checks, forced-bucket single-writer checks) |
| `pfp_parse.py` | PASS |
| `pfp_hash_split.py`, `pfp_vocab_buckets.py`, `pfp_rows.py`, `pfp_row_funnel.py`, `raw_rank_view64_scatter.py`, `pfp_direct_summary_seam.py`, `raw_rank_view64_test.py` | PASS |
| `build_pfp.py`, `build_pfp_resume.py`, `default_fast_stack_guard.py` | PASS |

No wire format, compact header, journal receipt, product option, flag, gate or
builder changed. Only `xsa/runtime/pfp/lift.cpp`, `xsa/runtime/pfp/pages.hpp`
and `xsa/tests/pfp_lift.py` changed; `lift_buckets.hpp` is untouched (its bucket
path stays single-writer).

## 2. Changes

| file | change |
|---|---|
| `xsa/runtime/pfp/pages.hpp` | Split `Scatter::flush` into `flush_at(key,page)` and keyed `flush`. For a complete slab `set(i,id)` writes `pages[i/512].ids[i%512]` directly (page index is the key; each ordinal is set once, so disjoint ordinals are independent and no page is replaced/reloaded) and `finish()` flushes needed pages by index. Incomplete slabs keep the old replace/reload path. |
| `xsa/runtime/pfp/lift.cpp` | `View::expand()` returns `bool` (only the continuation-rank invariant can fail) instead of calling `check()` inside a potential parallel region. Ranges are merged first; then for the resident slab each range gets `wave_before + prefix mass` as its start rank and ranges scatter in a bounded OpenMP team of `min(workers, nr) = nr` lanes (`nr` ranges per wave is already bounded by `workers` and `slots`). Per-range `shared` counts and errors are checked in range order after the join; bucket path stays serial. New `PFP_LIFT_LANES expand_lanes=/expand_team=` and `PFP_LIFT_TIME expand_team_sum=/expand_lanes_max=`; all existing status/refusal lines and `PFP_LIFT lower` fields preserved. |
| `xsa/tests/pfp_lift.py` | Adds `parallel=True` cases (small repeated/tie fixture, shared-group fixture, 24k multi-page variate, and lw=4/5/8 compact fixtures) that run resident `pfp_lift` at `min(4, cpus)` workers and assert byte-identical inverse vs the serial result/direct inverse, identical `shared_groups`, `slab_complete=1`, zero evictions/reloads, `expand_lanes_max<=width` (and `==width` when ranges suffice), plus forced-bucket runs at the same width asserting `expand_lanes_max=1` and `expand_team_sum==waves`. |

No extra per-lane buffers or credit: the complete slab already holds all
ordinals; only a per-wave `U[nr]` base/shared vector and `uint8_t[nr]` error
vector (same order as the existing uncharged per-wave plan vectors) are added.

## 3. Lift benches (1 GB matched pair, `/dev/shm`)

Same 1 GB columns (`lower=parse.u64` 6d4b3e6e, child `level-1`; memory
`8,589,934,592`, cap `1,528,830,863`, taskset 0-31). Base is the W68 stage
`pfp_lift` (`95034b2b…`); new is W71 (`91915496…`). `/proc/<pid>/io` sampled
every 2 ms. Timings are directional: W69's full 100 GB build was concurrently
in vocab-buckets (clean-ish pair, load 8.75–9.97) then range-fragment (sampled
runs, load 118–147).

### 3.1 Clean-ish matched pair (W69 vocab-buckets, load 8.75–9.97)

| arm | workers | slab / complete | total s | expand s | sort s | route s | count s | finish s | expand lanes / team | maxRSS KiB | avg CPU % |
|---|---:|---|---:|---:|---:|---:|---:|---:|---|---:|---:|
| W68 fixed reference (receipt) | 4 | 62,079 / 1 | 10.111 | 5.159 | 2.713 | — | — | — | serial (1) | 1,161,216 | — |
| W68 fixed reference (receipt) | 32 | 62,079 / 1 | 8.514 | 5.113 | 1.118 | — | — | — | serial (1) | — | — |
| base W68 stage (`95034b2b`) | 4 | 62,079 / 1 | 8.764 | 4.287 | 2.358 | 1.257 | 0.525 | 0.229 | 1 / 1 | 1,161,216 | 154 |
| **new W71 (`91915496`)** | 4 | 62,079 / 1 | **5.498** | **0.838** | 2.373 | 1.376 | 0.558 | 0.248 | 4 / 9 (waves 3) | 1,159,168 | 221 |
| base W68 stage (`95034b2b`) | 32 | 62,079 / 1 | 7.104 | 3.958 | 1.008 | 1.258 | 0.525 | 0.255 | 1 / 1 | 1,167,224 | 209 |
| **new W71 (`91915496`)** | 32 | 62,079 / 1 | **3.792** | **0.322** | 1.111 | 1.401 | 0.545 | 0.242 | 32 / 67 (waves 3) | 1,164,156 | 403 |

Ratios: matched base→new w4 total **0.627x**, expand **0.196x**; w32 total
**0.534x**, expand **0.081x**. Against W68's reported fixed numbers: w4 total
**0.544x**, expand **0.162x**; w32 total **0.445x**, expand **0.063x**.
`sort team_sum` is 12 (w4) / 96 (w32); occupancy of the expand team per wave
is 4+4+1 = 9 (w4) and 32+32+3 = 67 (w32), i.e. the two bulk waves fill the full
requested team; the tiny final wave is width-limited by its 1/3 ranges.

### 3.2 Sampled I/O / CPU / RSS (W69 range-fragment contention, load 118–147)

`/proc/<pid>/io` (logical volume, not block): all arms on the same 1 GB columns
read **650,554,678 B** and write **~634,206 KB** once; `syscr` 127,819/127,850
and `syscw` 557,294/557,410 are unchanged between base and new at the same
width. (The 124 B wchar differences are the 2 ms sampler's tail; base/new
`rchar` is byte-identical.) `/dev/shm` reports `read_bytes=write_bytes=0`.

| arm | workers | load before | PFP total s | expand s | rchar B | wchar B | syscr / syscw | maxRSS KiB | avg CPU % |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|
| base | 4 | 123.20 | 9.559 | 4.507 | 650,554,678 | 634,205,668 | 127,819 / 557,294 | 1,161,216 | 155 |
| new | 4 | 121.30 | 6.197 | 1.077 | 650,554,678 | 634,205,792 | 127,819 / 557,294 | 1,159,168 | 226 |
| base | 32 | 140.45 | 8.029 | 4.292 | 650,554,678 | 634,206,235 | 127,850 / 557,410 | 1,164,148 | 202 |
| new | 32 | 118.52 | 8.550* | 2.087 | 650,554,678 | 634,206,365 | 127,850 / 557,410 | 1,166,016 | 354 |

\* load rose to 147 during the new w32 run; wall 8.947 s vs base 8.223 s. Even
under that contention expand fell 4.292→2.087 s; the clean-ish pair above is the
directional speed measure.

### 3.3 100 MB direct lift (exact `c39cba9b…`, load 125.0–125.4)

| arm | workers | total s | expand s | sort s | wall s | rchar B | wchar B | syscr/syscw | maxRSS KiB | avg CPU % |
|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|
| base | 4 | 0.593 | 0.164 | 0.207 | 0.615 | 64,915,818 | 63,277,730 | 12,784 / 55,634 | 118,784 | 169 |
| new | 4 | **0.483** | **0.053** | 0.207 | 0.504 | 64,915,818 | 63,277,854 | 12,784 / 55,634 | 116,736 | 209 |
| base | 32 | 0.616 | 0.204 | 0.183 | 0.641 | 64,915,818 | 63,278,213 | 12,823 / 55,744 | 118,784 | 362 |
| new | 32 | **0.492** | **0.054** | 0.210 | 0.513 | 64,915,818 | 63,278,343 | 12,823 / 55,744 | 116,736 | 488 |

Slab `6193/6193 complete=1 evictions=0 reloads=0` in every arm; inverse exact.

## 4. Directional 100 GB projection (no 100 GB run)

W57/W64 measured the 100 GB lift internal breakdown as `view 7.2 + count 48.0
+ route 159.0 + finish 29.9 + sort 324.5 + expand 738.9 = 1,307.4 s`. W68's
parallel sort projection was ~150 s, giving internal ~1,130 s and prep ~2,550 s
(W64 projection range 2,300–2,800 s).

The 100 GB complete slab is `id_pages = 6,213,544` (25,500,384,576 B, payload
`8n = 25,450,675,904 B`), 100x the 1 GB slab (254 MB) and far above cache, so
the 1 GB w32 expand ratio (0.081x) is not assumed. A conservative 4–10x
parallel scaling (ratio 0.10–0.25) puts 100 GB expand at **74–185 s** (central
~148 s) instead of 739 s. With the rest of W64/W68 unchanged:

* lift internal: **~0.54 ks** (range 0.47–0.58 ks; W68 ~1.13 ks), saving
  ~0.55–0.67 ks;
* prep projection: **~1.96 ks** (range 1.88–2.10 ks; 0.77x W64/W68's 2.55 ks
  and ~0.50x W57's 3.96 ks).

This is directional only; the next ordinary-default full 100 GB gate (W69) is
the arbiter for both the W68 slab fix and any real W71 expand scaling. The
100 GB `route/count/sort/finish` floor (~0.39 ks after W64 sort + W71 expand)
is untouched by this lane.

## 5. Tests added/updated

`xsa/tests/pfp_lift.py`:
* new `parallel=True` checks on the repeated-tie fixture, shared-group fixture,
  24k multi-page variate, and lw=4/5/8 compact fixtures: run the resident
  complete-slab lift at `min(4, cpus)` workers, assert byte-identical inverse
  vs `result` and the independent direct inverse, identical `shared_groups`,
  `slab_complete=1`, `slab_evictions=0`, `slab_reloads=0`,
  `expand_lanes_max <= width` (and `== width` when the range count suffices);
* at the same width force `XSA_PFP_LIFT_BUCKETS=1` and assert exact output,
  `expand_lanes_max=1`, `expand_team_sum == waves` (single-writer bucket path);
* all W68 lw=4/5/8, slab sizing, footprint `8n`, `sink_arrays == buffer_bytes +
  packed_bytes`, and forced-resident refusal assertions remain in force.

## 6. Remaining blockers / residual risks

* **No 100 GB run.** W71's 100 GB speed is a directional projection from 1 GB
  under W69 contention (and W69's range-fragment phase shared the host during
  several runs). The full 100 GB default gate demanded by W69 is still the
  arbiter; this lane made no 10 GB/100 GB run.
* **Parallel expand scales with range width and slab locality.** Each wave has
  at most `workers` ranges and one lane per range; the final short wave is
  width-limited (1 range at w4 / 3 at w32 in the 1 GB runs). At 100 GB the
  ranges are ~64 at workers=32, so two 32-range waves are expected, but the
  25.5 GB random slab is memory/TLB bound; the projection deliberately uses a
  4–10x expand ratio rather than the measured 12.3x.
* **Bucket path remains single-writer.** Destination buckets own per-bucket
  cursors/write buffers; parallelizing them would need extra bounded credit and
  was left out of scope. It is tested exact and single-writer at `min(4,cpus)`.
* **Output allocation zero-fill and slab RSS are unchanged.** `Scatter` still
  allocates the full `IdPage` slab (25.5 GB at 100 GB) as before; parallel
  expand adds no per-lane buffers, and measured maxRSS at 1 GB is unchanged
  (`~1.16 GiB`). At 100 GB, `pfp_lift`'s own slab allocation/zeroing remains a
  separate cost not measured here.
* **Sort/route/count/finish are now the dominant lift phases at 1 GB**
  (w32 total 3.79 s: route 1.40 s, sort 1.11 s, count 0.55 s, finish 0.24 s,
  expand 0.32 s). Further lift gains need those seams, not expand.
* **Failure propagation is deterministic by range order**, but a failure
  inside the parallel team stops the process through the post-join `check()`
  only after the team finishes its current wave; no partial output is
  promised on a corrupt induced tape (same as serial).
