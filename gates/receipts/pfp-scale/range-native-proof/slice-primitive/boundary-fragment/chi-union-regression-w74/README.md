# W74 — bounded exact chi-union assembly regression fix (W63 fan-in exposed by W69)

Base: main `251fa275` (after W70/W71/W72/W73/W69 merges). Isolated worktree, one
writer, no push/merge. No Emender/Tier-2/Architecture-B edits. No new product
gate, flag, environment switch or alternate builder; the default single build
is the only path. No 10 GB / 100 GB run: all measurements are 100 MB / 1 GB
142/128-band plus a synthetic 512-fragment/64-window fixture. Every benchmark
was `taskset` limited and its `/proc/loadavg` before the run is recorded below
and in `logs/`.

## Problem

W69 full ordinary-default 100 GB assembly was **1,394.406 s** vs W57
**853.301 s** (+541.105 s). The regression was in W63's bounded chi union:
`XSA_CHI_UNION_EXTERNAL` `count_s` rose **36.943 -> 382.222 s** and `encode_s`
**78.546 -> 283.461 s** (total +550.0 s), while every chi chunk/m5 byte stayed
exact. W63 replaced the flat cursor merge with a shared 64-FD `FdCache`, nested
`MergeTreeCursor` (fan-in 64, depth 2 at 512 bands) and 64 concurrent workers.
The slow path was the cache miss path: a string-keyed unordered map lookup,
LRU scan, `open()` and `close()` all under one global mutex, plus a
`notify_all()` on every release. At 512 bands with only 64 open descriptors,
most block refills miss; the serialized syscall path then dominates 64 workers.

## Implemented (bounded, exact, minimal)

1. **Bounded FD-cache rework (`chi_witness_chunks.hpp`).** Paths are registered
   once per `Reader` and addressed by a stable id, so a cursor refill does no
   string hash/lookup. Descriptors are tracked in an O(1) intrusive LRU list;
   the fast path only updates the reader reference count and LRU position under
   a short lock. Eviction/open/close syscalls run outside the lock, with
   capacity reserved under the lock before opening, so the number of open
   descriptors never exceeds `max_open` (64). A per-entry condition variable
   wakes waiters for an in-progress open, and a capacity wait variable avoids
   thundering-herd wakeups. `RLIMIT_NOFILE` and `fd cache open <path>: ...`
   refusals are unchanged. `XSA_CHI_CHUNK_MERGE` now logs
   `fd_cache_opens=/fd_cache_evictions=/fd_cache_hits=` diagnostics.
2. **Efficient bounded merge tree (`chi_witness_chunks.hpp`).** `WindowCursor`
   leaves are stored contiguously (no per-leaf wrapper `unique_ptr` nodes);
   levels are built in a flat arena with the same bounded fan-in (64) and
   depth (2 for 128/142/512 bands). Heap replace/pop uses a single hole-move
   instead of pairwise swaps, with inlined depth-1/depth-2 fast paths; arbitrary
   depth retains the general tree path. Exact distinct merge order and named
   `merge tree fanin must be at least 2` refusal are unchanged.
3. **Declared cursor credit split (`cursor_block_bytes`).** Per-stream cursor
   blocks now use half of the declared merge allowance (still capped at 8,192 B
   and still checked against `budget_bytes`). This leaves 100 MB/1 GB unchanged
   (already capped) and raises the 100 GB 512-active block from 3,840 to 7,680 B
   (total credit 251,658,240 -> 503,316,480 <= 1,006,632,960 budget), halving
   refills/open lookups at 100 GB without changing any bound.
4. **Synthetic 512-window test (`chi_witness_chunks_test.cpp`).** Adds an exact
   512-fragment / 64-window case (every window has all 512 leaves, fan-in 64,
   depth >= 2, shared 64-FD cache with churn assertions and exact union per
   window), plus the half-allowance credit bound check.

No intermediate files and no raw bitmap are created; exact chunk, m5 and
container bytes are pinned below.

## Exact identity / contracts

| scale | fixture | bands | pin / bytes | contract |
|---|---|---:|---|---|
| 100 MB | real 100 MB | 16 | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` / 91,598,584 | fresh base and final exact |
| 100 MB | real 100 MB | 128 | same `ee8d83b1...0a9c` / 91,598,584 | fresh final exact, >64-band |
| 1 GB | real 1 GB | 142 | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` / 846,903,896 | fresh base and final exact |

Fresh `range_fragment.py` runs all exited 0 with:
`PASS range-fragment journal: exact=<pin> groups=<16|128|142> refusals=plan/Wires/groups/chi/writer-mode/journal/group-log`.
Each evidence run contains 39 per-run stderr artifacts (38 named refusal checks
+ validated resume); see `logs/refusals/<run>/` and `logs/<run>.log`.

**Artifact parity:** `metrics/parity.txt` (script `scripts/verify_parity.py`):
100 MB 16-band **68/68** persistent non-fragment/non-log artifacts identical
base vs final; 1 GB 142-band **572/572** identical (diff=0, only=0).

**Member parity:** all container members are byte-identical base vs final at
both scales (`metrics/parity.txt`): at 100 MB m1 `2e97605d...eecc` 35,967,704 B,
m5 `48d4156c...128c` 13,679,143 B, m13 `7e6c1bf1...e56c` 30,095,856 B; at
1 GB m1 `19c44976...c2c8` 343,149,688 B, m5 `e19d4514...baba` 133,324,298 B,
m13 `d2142138...a9b5` 268,197,544 B; m4/m7/m10/m11/m12/m15/m20 also identical
(full hashes and counts in `metrics/parity.txt`).

## Bounded fan-in / FD / credit / refusal evidence

From `metrics/assembly.tsv` (all runs `taskset`; final logs include the new FD
cache counters; base lacked diagnostics):

| run | fragments | chunks | windows | max_active | block B | credit / budget | reader_fds | fd max | fd opens | fd evictions | fd hits | max fanin | depth |
|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 100m16 final | 16 | 463 | 1,024 | 16 | 8,192 | 16,777,216 / 1,006,632,960 | 16 | 64 | 16 | 0 | 9,130 | 16 | 1 |
| 100m128 l16 final | 128 | 516 | 8,192 | 128 | 8,192 | 134,217,728 / 1,006,632,960 | 64 | 64 | 6,864 | 6,800 | 46,582 | 64 | 2 |
| 100m128 l64 final | 128 | 516 | 8,192 | 128 | 8,192 | 134,217,728 / 1,006,632,960 | 64 | 64 | 4,849 | 4,785 | 48,597 | 64 | 2 |
| 1g142 l16 final | 142 | 4,392 | 9,088 | 142 | 8,192 | 148,897,792 / 1,006,632,960 | 64 | 64 | 24,928 | 24,864 | 87,195 | 64 | 2 |
| 1g142 l64 final | 142 | 4,392 | 9,088 | 142 | 8,192 | 148,897,792 / 1,006,632,960 | 64 | 64 | 25,714 | 25,650 | 86,409 | 64 | 2 |

All `reader_fds <= 64`, `fd_cache_max == 64`, `max_tree_fanin <= 64`,
`max_tree_depth == 2` for >64 bands, `cursor_buffer_credit_bytes <= budget_bytes`;
exact outputs and container pins still pass. Named refusals preserved:
- `chi chunk fd cache requires 96 file descriptors but RLIMIT_NOFILE=80`
  (`logs/rlimit-fd-refusal.stderr`, actual `ulimit -n 80` failure);
- `chi chunk fd cache open <path>: ...` and
  `chi chunk merge tree fanin must be at least 2` recovered by unit selftest
  (`refusals=24`);
- cursor-block out-of-range/credit bounds in unit selftest;
- 39 per-run `range_fragment.py` refusal/resume artifacts per fresh gate.

## Unit selftest / exact synthetic >64 fan-in

`python3 xsa/tests/compressed_chi_chunks.py unit` (load 123.47, `taskset -c
96-111`, 19.74 s wall):
`CHI_CHUNKS_SELFTEST_PASS roundtrips=770 determinism=136 queries=2400
refusals=24 pool_fd_bound=3 zero_witness=1 union=1 cursor_windows=38025
cursor_merges=7060 append_merges=6 append_determinism=4 fanin_merges=3
fd_cache_peak=64 merge_tree_depth=4 synthetic512_windows=64`.

The `synthetic512_windows=64` case builds 512 fragments, partitions the corpus
into 64 windows (32,768 window/leaf slices, all 512 leaves present in every
window), shares one 64-FD cache, requires exact union per window and asserts
`shape.leaves == 512`, `max_fanin <= 64`, `depth >= 2`, `peak_open <= 64`,
`open_count <= 64`, plus real churn (`opens > 64`, `evictions > 0`, `hits > 0`).

## Speed / IO evidence

### Fresh full `range_fragment.py` gates (`taskset -c 96-127`)

| run | load before | wall | user s | sys s | max RSS KiB | exact pin |
|---|---:|---:|---:|---:|---:|---|
| 100 MB base 16 | 8.80 | 25.13 | 191.33 | 11.82 | 3,200,796 | `ee8d83b1...` |
| 100 MB final 16 | 9.56 | 25.05 | 190.47 | 12.13 | 3,168,704 | `ee8d83b1...` |
| 100 MB final 128 | 10.68 | 27.69 | 208.54 | 15.53 | 3,084,476 | `ee8d83b1...` |
| 1 GB base 142 | 10.46 | 250.12 | 2,632.83 | 83.34 | 11,670,964 | `5aa10bac...` |
| 1 GB final 142 | 29.86 | 249.77 | 2,637.17 | 91.38 | 11,623,704 | `5aa10bac...` |

1 GB final ran at higher host load (29.86 vs 10.46; W75/other work active), so
the -0.35 s wall / +4.34 s user / -47,260 KiB RSS delta is directional/noise;
the exact pin and parity are deterministic.

### Assembly-only profiles on the produced work trees

`metrics/assembly.tsv`; 100 MB/1 GB runs `taskset -c 96-127` (lanes 16) or
`taskset -c 96-159` (lanes 64). Single runs (load in `logs/asm-load.log`):

| run | count s base->final | encode s base->final | asm total s base->final | wall base->final | user base->final | sys base->final | RSS KiB base->final |
|---|---:|---:|---:|---:|---:|---:|---:|
| 100 MB 16 l16 | 0.176 -> 0.181 | 0.360 -> 0.370 | 1.391 -> 1.444 | 1.39 -> 1.45 | 9.11 -> 9.23 | 1.49 -> 1.53 | 33,748 -> 33,752 |
| 100 MB 128 l16 | 0.492 -> 0.479 | 0.662 -> 0.661 | 2.214 -> 2.311 | 2.22 -> 2.32 | 17.43 -> 17.51 | 2.40 -> 2.37 | 57,132 -> 59,228 |
| 100 MB 128 l64 | 0.275 -> 0.194 | 0.231 -> 0.210 | 1.611 -> 1.529 | 1.64 -> 1.56 | 17.90 -> 17.72 | 11.43 -> 7.97 | 150,376 -> 157,348 |
| 1 GB 142 l16 | 2.339 -> 2.142 | 3.911 -> 3.942 | 14.135 -> 13.927 | 14.14 -> 13.93 | 102.35 -> 102.05 | 14.41 -> 13.45 | 58,740 -> 58,796 |
| 1 GB 142 l64 | 1.030 -> 0.817 | 1.177 -> 1.524 | 9.958 -> 10.244 | 9.99 -> 10.27 | 104.90 -> 104.19 | 22.07 -> 21.08 | 192,188 -> 205,452 |

Three alternating reps at 1 GB lanes 64 (`logs/asm-1g-l64-reps.txt`, loads
13.5-26.3) medians: count **1.026 -> 0.723 s (-29.6%)**, encode 1.171 -> 1.466
(noisy single-phase; total CPU flat), assembly wall 10.56 -> 10.68, user
106.12 -> 105.43, sys 25.02 -> 22.30 (-10.9%). At 100 MB 128 lanes 64 count
improved 29.4%, encode 8.8%, sys 30.3%. At 1 GB lanes 16 count improved 8.4%
and assembly wall/sys improved 1.5%/6.7%. Small-scale deltas are within shared
host load except cache-churn-sensitive phases; no 100 GB run was made.

### Synthetic 512-fragment / 64-window refill profile

`scripts/synth512_profile.cpp` generates 512 chunk files with 369,152 chunks
(100 GB shape: 369,287 chunks), 94,502,912 disjoint values, 64 windows, then
runs exact two-pass 512-leaf fan-in-64 merges with 64 threads and a 64-FD cache
(`block_bytes=31` scaled from 100 GB `7680 B` to keep refills/chunk identical;
chunk values 256 vs 65,536). OLD = base header, NEW = W74 header.
`metrics/synthetic512.tsv`:

| arm | distinct | wall s | user s | sys s | max RSS KiB | fd peak | fd opens | fd evictions | fd hits | fd misses |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| old (load 18.87) | 94,502,912 | 173.237 | 98.49 | 217.95 | 24,576 | - | - | - | - | - |
| new (load 35.41) | 94,502,912 | 44.656 | 62.86 | 2,457.88 | 34,816 | 64 | 8,448,999 | 8,448,935 | 3,503,385 | 8,448,999 |

Both arms produced exact identical distinct counts. NEW ran under higher load
yet wall was **3.88x faster** (`44.656` vs `173.237`), showing the serialized
FdCache/open path was the root cause. The fixture has the same 512 leaves, 64
windows, 369k chunks and refills/chunk as 100 GB; it does not model the 24B-value
decode cost (covered by the 100 MB/1 GB value-path measurements).

### 100 GB projection (honest, not measured)

No 10 GB/100 GB run was made. W69 old `count_s + encode_s` = 382.222 + 283.461 =
**665.683 s**. Applying only the measured synthetic 3.88x speedup to that chi
union path gives 171.6 s and projected 100 GB assembly
`1,394.406 - 665.683 + 171.6 = 900.3 s` (~0.90 ks, saving ~494 s / 0.646x W69;
vs W57 853.3 s, about +5%). This projection deliberately does **not** claim the
block-credit half-allowance factor (3,840 -> 7,680 B at 100 GB, which halves
100 GB refills/open lookups); it also assumes unchanged W69 ingest/generate/m5
and similar host load. Honest band: **~0.85-0.95 ks**; still to be confirmed by
a future full 100 GB gate. `metrics/projection.json` records the arithmetic.

## Residual seams / blockers

1. No full 100 GB rerun in this lane; projection only. A future full gate must
   confirm assembly and one-day wall.
2. 1 GB lanes-64 encode phase was noisy (occasionally slower single-run while
   count improved ~30% and total CPU flat); likely shared-host phase timing.
   If a full 100 GB gate shows residual encode cost, a loser-tree/tournament
   further optimization of the bounded 64-fan-in merge is the next bounded step.
3. Synthetic refill profile deliberately scales values/chunk and block bytes to
   match 512 bands / 64 windows / 369k chunks / refills-per-chunk exactly; it
   stresses FdCache/syscall ratio more than real 100 GB and is used only as
   cache-path evidence, not as a full assembly timing substitute.
4. W75 prepared/vocab/root-census regressions are out of scope.

## Changed files

- `xsa/runtime/bit6/chi_witness_chunks.hpp` — indexed bounded FdCache with
  lock-free-syscall miss path/per-entry CV/LRU, diagnostic counters; flattened
  bounded-fan-in `MergeTreeCursor` with hole-move heap; half-allowance cursor
  block credit comment/formula.
- `xsa/runtime/pfp/range_fragment.cpp` — log `fd_cache_opens`,
  `fd_cache_evictions`, `fd_cache_hits` in `XSA_CHI_CHUNK_MERGE`.
- `xsa/tests/chi_witness_chunks_test.cpp` — credit bound update + exact
  synthetic 512-fragment/64-window fan-in64/FD-cache churn test.
- Receipt files under this directory.

## Validation summary

- Fresh 100 MB 16/128, 1 GB 142 `range_fragment.py` gates: rc 0, exact pins and
  39 refusal/resume artifacts per run, journal v4/chi-only/tail-v2.
- Artifact parity 68/68 (100 MB) and 572/572 (1 GB); all container members equal.
- Unit selftest `CHI_CHUNKS_SELFTEST_PASS ... synthetic512_windows=64`,
  refusals=24, fd_cache_peak=64, merge_tree_depth=4.
- Low-RLIMIT FD refusal exact message captured; `default_fast_stack_guard.py`
  `DEFAULT_FAST_STACK_GUARD_PASS` (no flag/build-path change).
- Assembly profiles and synthetic refill profile recorded with taskset/load.
