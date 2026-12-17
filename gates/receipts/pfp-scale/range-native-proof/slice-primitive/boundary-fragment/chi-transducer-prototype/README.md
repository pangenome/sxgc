# Astra first-touch χ multiset transducer prototype

Base: `main` `6f1fb754d51848e375e7a2ed0f8f4a9c075e5f92`. Worktree only; no push
or merge. No Emender/Tier-2 or Architecture-B edits. Production defaults, pins,
and the current χ replay are unchanged; the transducer is **not** wired into
the default production build.

## 1. What was implemented

- `xsa/runtime/bit6/chi_transducer.hpp` — pure, header-only prototype/oracle of
  the Astra first-touch bounded multiset transducer for the witness multiset
  and outgoing carry state consumed by `SweepImpl` (`xsa/runtime/bit6/xsa_finish.cpp`).
  - `Transducer::Builder::push(Event, emit)` builds one range summary in one
    streaming pass over closed run events. It streams ordinary cold emissions
    and tags only each column's first-touch candidate; no negative correction
    or per-run state is stored.
  - `Transducer::resolve(Summary, State)` applies the incoming carry (including
    the explicit seam event) and returns the exact deferred emission multiset
    plus the exact outgoing `SweepImpl` state.
  - Models production heap-path semantics, including the code-zero rule: column
    0's threshold is clamped by a reset, but its `rr_pos`/`rr_act` are not
    cleared and it never emits.
  - `Summary` is `10,864 B` = `1,358` 8-byte words per range (fixed O(256)
    columns). At 16 ranges this is `173,824 B`; at 512 ranges `5,562,368 B`.
- `xsa/tests/chi_transducer_test.cpp` — independent C++ oracle/test (no Python
  at runtime). The oracle is an independent transcription of `SweepImpl`,
  cross-checked against the actual production `SweepImpl` by the next test.
- `xsa/tests/chi_transducer_real_sweep_test.cpp` — differential test including
  the real `SweepImpl` from `xsa_finish.cpp` (compiled against the native
  dependency closure).
- `xsa/tests/chi_transducer_census.cpp` — descriptor/run-grid/m11 feasibility
  census built on the real `rn::Engine`/`finiteemit::Emit::order` and View.
- `xsa/runtime/bit6/stream_finish.hpp` — **compile-time-gated only** shadow hook
  (`#ifdef CHI_TRANSDUCER_SHADOW`, additionally requires
  `CHI_TRANSDUCER_SHADOW=1` at runtime). Default builds do not compile it; a
  default `xsa_finish` binary compiled from this tree contains zero
  `CHI_TRANSDUCER_SHADOW` strings. The production sweep/replay remains intact.

## 2. Exactness validation

### 2.1 Independent oracle (`oracle-test.log`)

```
CHI_TRANSDUCER_ORACLE_PASS cases=2551197 failures=0 summary_bytes=10864 summary_words=1358 max_deferred=29 deferred_total=4525033 cases_incoming=1906995 cases_candidate=913762 cases_code0=1889784
```

Coverage:
- Exhaustive small event sequences over codes `{0,1,2}`, tops `{0,1,2}`,
  interiors `{0,1,INF64}` for length 0–3, and full length 4 with four incoming
  state variants: **2,289,291 cases**.
- Exhaustive single-column incoming-state grid (threshold `-1..4`, active bit,
  position, `m`, `previous_interior`, `p`, `first`, `p_sa_last`; columns
  including code 0): **138,240 cases**.
- Random arbitrary incoming states/event streams, cyclic and non-cyclic:
  **55,000 cases**.
- Composition/open-seam splits at every block boundary: **10,932 splits**.
- Adversarial cases: M3 state-summary shape, alternating descending levels
  (ordered insertion differs, multiset matches), code-0 stale payload/uncleared
  reset parity, empty/single-event blocks, ties/overwrites/live candidates.
- M3 probe reproduced exactly: `cold=3 hot=5 cold_first=9989 hot_first=9500`.
- Actual suffix arrays: **1,400 texts, 27,164 prefix-state/output comparisons**
  plus the `AABBAB$` case (`SA=[6,0,4,1,5,3,2]`, `BWT="B$BAABA"`).
- M3-style census on production semantics (2,000 deterministic trials):
  `differing=1804 mean_symdiff=2.591 max_symdiff=8 max_per_column_count_diff=2`.
  The 2,000-trials exactness check passed for every trial (transducer multiset
  and outgoing state equal the carried `SweepImpl` oracle).

### 2.2 Actual production `SweepImpl` differential (`real-sweep-test.log`)

```
CHI_TRANSDUCER_REAL_SWEEP_PASS cases=183623 finish_cases=2960 max_deferred=12 deferred_total=244228
REAL_M3_PROBE cold=3 hot=5 cold_first=9989 hot_first=9500
```

This test instantiates the real `SweepImpl` from `xsa_finish.cpp`, sets the
same arbitrary incoming state, applies the same events, and compares sorted
emissions and the full carry (`rr_len`, `rr_pos`, `rr_act`, `m`, `p`,
`p_sa_last`, `previous_interior`, `first`). It covers exhaustive small
sequences length ≤3 with rigor including code 0, random arbitrary states, the
M3 probe, and `AABBAB$` with `finish()`.

### 2.3 M3 published census and known semantic difference

Running the unmodified `m3-single-pass/chi_carry_census.py` reproduces its
receipt exactly (`m3-python-census.txt`):

```
trials=2000 differing=1862 mean_symdiff=2.914 max_symdiff=9 max_per_column_count_diff=2
same_m1_different_chi=1 a=[9970, 9980, 9989] b=[9940, 9960, 9978]
```

The Python census resets/emits code zero like an ordinary column, unlike
production `SweepImpl`'s heap path. The C++ production-semantics census above
therefore differs statistically (RNG and code-0 handling) but satisfies the
same per-column count-difference bound (`≤ 2`), and the real-`SweepImpl` test
covers code zero directly.

### 2.4 Counterexamples

- **No transducer counterexamples found** across 2,551,197 oracle cases,
  183,623 real-`SweepImpl` cases, and all 16 ranges of the 100 MB shadow run.
- **Ordered output is intentionally not claimed**: `alternating-decreasing`
  passes multiset and state parity only; production m5 sorts/dedups the raw
  witness multiset. Ordered-output bounded summaries are outside the prototype.
- **Preconditions**: realistic LCPs (`top`/finite `interior` cast to non-negative
  `int64`; `interior == INF64` for the production infinity). Production LCPs
  satisfy this; negative-overflow `top` values are not modeled.
- The AABBAB$ slice in this implementation is used as an actual-suffix-array
  exactness case. Its cold/carried suffix counts (`cold=2 carried=4` with this
  run construction) differ in detail from the theory report's simplified set
  illustration, but the transducer matches the carried `SweepImpl` on it.

## 3. 100 MB shadow comparison (no run spool)

Built from the current worktree source:
- shadow `xsa_finish` with `-DCHI_TRANSDUCER_SHADOW` (default `xsa_finish`
  compiled separately without the macro);
- `range_fragment` lab driver from current source;
- current-worktree `xsa` from `cargo build --release --locked --offline`.

Run: `integrate-full` on `real-v10-map100` raw/columns/map, 16 ranges,
`workers=16`, `grant=cap=1 GiB`, `target=1,048,576`,
`CHI_TRANSDUCER_SHADOW=1`. It uses 2 row expansions, sequential lab mode
(`lanes=1`), wall `230.46 s`, CPU `208.30 s`, max RSS `602,848 KiB`.

Evidence (`shadow-100m-lines.txt`, `shadow-100m-driver-excerpt.txt`,
`shadow-100m-index.sha256`):
- 16/16 writer ranges report `emit_ok=1 state_ok=1 ref_state_ok=1`.
- `range` rows total `100,000,504`; events total `38,647,521` (all closed runs
  including open-run merges/final flush); ordinary cold stream `29,714,568`;
  deferred corrections `1,774`; total `29,716,347`, exactly equal to production
  `BOUNDARY_FULL_M5 raw=29716347` and to the shadow reference.
- Distinct columns with deferred emissions total `1,726`; max deferred per
  range `137` (range 15); ranges 0–14 deferred `99–121` each.
- Per-range summary is `10,864 B` / `1,358` words; total across 16 ranges
  `173,824 B`.
- No `rows.*`, `sideband.*`, `*.transport`, `*.runs` files were produced
  (`spool_count=0`); no run spool was used.
- Full container pin matched:
  `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`
  (`91,598,584 B`); `BOUNDARY_FULL_PASS canonical_cmp=0`,
  `BOUNDARY_INTEGRATION_PASS ... runs=38647521`.

## 4. Descriptor / run-grid / m11 feasibility census (`census-100m.out`)

Measured on the real 100 MB `rn::Engine`/`Emit` plan geometry (137 jobs,
95,434,516 descriptors; exact jobs = 0):

```
rows=100000504 plan_rows=100000503 descriptors=95434516 jobs=137
SINGLETON_POS descriptors=79315486 mass=81658180 const_probes=79315486
SINGLETON_ZERO descriptors=2689467 mass=3170531 homog_mass=2912874 mixed_mass=257657
TIES groups=3102452 descriptors=13429563 mass=15171792 homog_groups=2110181
     homog_mass=7758202 mixed_groups=992271 mixed_mass=7413590
RUN_GRID total_runs=38647521 expected_runs=38647521 rows=100000504 expected_rows=100000504 equal=1
PREDECESSOR_COST const_descriptor_probes=79315486 zero_offset_visits=3170531
     tie_visits=15171792 successor_reads=15171792 sampled_tail_position_reads=603867
     total_view_ops=113433468 ops_per_row=1.134329
CONSTANT_COVERAGE const_mass=81658180 traversed_mass=18342323 const_fraction=0.816578
M11 stride=64 samples=603868 from_constant_interval=510504 from_traversed=93364 total_expected=603868
```

Interpretation:
- **Run-grid equality holds exactly**: the descriptor-group/interval walk
  reproduces production total runs `38,647,521` and the sentinel-inclusive
  row count `100,000,504`. There were `0` constant-interval spot mismatches
  (706 checks of first/mid/last on sampled descriptors).
- **Constant singleton coverage is 81.66% of row mass** (79.32M descriptors for
  81.66M rows), but each such descriptor still needs one symbol predecessor
  probe: `79,315,486` descriptor probes.
- **Remaining traversal is not negligible**: offset-zero singletons
  (`3,170,531` rows, 2.69M descriptors; 2.91M homogeneous / 0.26M mixed) and
  tie groups (`15,171,792` rows; 7.76M homogeneous / 7.41M mixed) still cost
  occurrence-level predecessor probes; mixed ties require true successor-order
  traversal (`15,171,792` `successor` reads).
- **A hidden near-whole-row prepass remains at 100 MB**: `97,657,809`
  predecessor probes (~`0.977` per row) plus `15,171,792` successor reads plus
  `603,867` sampled tail position reads = `113,433,468` view operations
  (`1.134` per row) to reproduce the run grid/m11. The descriptor count itself
  is `95,434,516`, so descriptor-level grouping gives only ~`1.05×` compression
  over rows at this scale.
- **m11 feasibility**: all `603,868` expected stride-64 samples can be named
  from the run grid; `510,504` (84.5%) come from constant intervals and
  `93,364` (15.5%) from blocks that still require per-occurrence traversal.
  This demonstrates the algebra, but **does not support claiming one-expansion
  production** until the descriptor-count/occurrence prepass cost is resolved
  or separately accounted for and m11 grid alignment is proven at larger
  scales.

## 5. Build/default checks

- Default `xsa_finish` compile (no macro): OK; strings check shows
  `CHI_TRANSDUCER_SHADOW` absent.
- Shadow `xsa_finish` compile (`-DCHI_TRANSDUCER_SHADOW`): OK.
- `cargo build --release --locked --offline --manifest-path xsa/Cargo.toml -p xsa`
  from this worktree: OK (`xsa` output in `/tmp`; source tree untouched by
  build artifacts).
- `range_fragment selftest`: `BOUNDARY_SELFTEST_PASS` (`range-fragment-selftest.log`).

## 6. Commands (recorded)

```
g++ -O2 -std=c++20 -Wall -Wextra -Wno-unused-parameter -Ixsa/runtime/bit6 \
  xsa/tests/chi_transducer_test.cpp -o /tmp/chi_transducer_test
/tmp/chi_transducer_test

# real sweep; deps from the build_tools native closure (S = stages dir)
g++ -DM64=1 -O2 -std=c++17 -w -Ixsa/runtime/bit6 \
  -Ixsa/runtime/bit6/pfp_ds_vendor -I$S/deps/pfp_ds/include -I$S/deps/spdlog/include \
  -I$S/deps/gsacak -I$S/deps/teratools/src/include -I$S/deps/sdsl/include \
  -I$S/rpfbwt-build/_deps/divsufsort-build/include \
  xsa/tests/chi_transducer_real_sweep_test.cpp $S/rpfbwt-build/gsacak64.o \
  $S/rpfbwt-build/_deps/sdsl-build/lib/libsdsl.a \
  $S/rpfbwt-build/_deps/divsufsort-build/lib/libdivsufsort.a \
  $S/rpfbwt-build/_deps/divsufsort-build/lib/libdivsufsort64.a \
  -o /tmp/chi_transducer_real_sweep_test
/tmp/chi_transducer_real_sweep_test

g++ -O3 -std=c++20 -fopenmp -pthread -w xsa/tests/chi_transducer_census.cpp \
  -lcrypto -o /tmp/chi_transducer_census
RANGE_NATIVE_PLAN_TARGET=1048576 RANGE_NATIVE_POSTINGS=/tmp/.../postings \
  /tmp/chi_transducer_census RAW COLS 16 1073741824 1073741824 100000504 38647521

# shadow writer (macro on) and lab driver (no macro)
g++ -DM64=1 -DCHI_TRANSDUCER_SHADOW -O2 -std=c++17 -w <native includes> \
  xsa/runtime/bit6/xsa_finish.cpp <native libs> -pthread -o /tmp/xsa_finish_shadow
g++ -O3 -std=c++20 -fopenmp -pthread -w <native includes> \
  xsa/runtime/pfp/range_fragment.cpp <native libs> -lcrypto -o /tmp/range_fragment_w1

CHI_TRANSDUCER_SHADOW=1 /tmp/range_fragment_w1 integrate-full RAW COLS MAP \
  16 1073741824 1073741824 OUT 16 1048576 /tmp/xsa_finish_shadow XSA
```

## 7. Next integration blockers

1. **m11 run-grid prepass cost**: the run-grid identity is measured, but at
   100 MB the prepass still performs ~97.66M predecessor probes and 15.17M
   successor reads. Mixed ties (7.41M rows) and offset-zero singletons (3.17M
   rows) need occurrence traversal; even constant intervals cost one probe per
   descriptor. One-expansion production needs either a cheaper homogenous-tie
   proof/lookup or an explicit accounting of this residual corpus-proportional
   work; larger-scale (1 GB/10 GB) census is required.
2. **Production integration of the transducer**: only the shadow/compile-gated
   prototype exists. Moving it into the writer requires streaming deferred
   corrections into the existing χ fragment after carry arrival, preserving
   the exact `group`/`chi`/`tail`/`chi-carry` journal contracts, and replacing
   the current second row expansion only after writer-artifact equivalence.
3. **Range seam/open-run and carry-order composition** at production level:
   the prototype's explicit seam rule is validated on arbitrary incoming states
   and splits, but the production handoff between `LocalWireComposer` carries,
   open runs, and the first/last closed run needs a direct differential on
   actual range boundaries (the 100 MB shadow currently applies the real carry
   at each range, which is the first such check).
4. **Full-pipeline gates**: repeat 100 MB/1 GB/10 GB with pinned outputs once
   the transducer is integrated; keep the current replay until then. The
   100 MB shadow here is a correctness oracle, not a speed claim (`lanes=1`,
   230 s, including a shadow second sweep and sorted witness comparison).
