# W12 one-expansion follow-up (exact/rank-window fixture, m11 decision, grid metadata optimization, post-merge gates)

Base: `main` `9f6ea422`. Isolated worktree only; no push/merge. No
Emender/Tier-2 or Architecture-B edits. The default build/runtime path,
canonical pins, journal v4, chi-only writer, tail-v2 and group log are
unchanged. The gated prototype remains double-gated by compile-time
`-DONE_EXPANSION_PROTOTYPE` (`XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1`) and runtime
`ONE_EXPANSION_PROTOTYPE=1`. **Default activation remains NO-GO.**

Build (both compile gates, fresh target):

```
CARGO_TARGET_DIR=/tmp/w12-target \
XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1 XSA_BUILD_PARALLEL_ROUTE_REFINE=1 \
BUILD_JOBS=8 CARGO_BUILD_JOBS=8 \
cargo build --release --offline --locked -j 8 --manifest-path xsa/Cargo.toml
```

Binary used for every run below: `/tmp/w12-target/release/xsa` (70,168,584 B;
`runs/build.log`). Changed-file hashes: `source.sha256`.

## 1. Exact/rank-window job fixture (real valid chi, explicit Wires fallback)

`fixture-exact/` is a real, valid PFP corpus (`raw` 600,000 B, `map/seps.bin`
single-document XSEP, `columns/{histogram,inverse,parse.u64,phrases.ref,vocab}`,
`generate_fixture.py`).  It was produced with the unmodified stage tools:

```
pfp_parse RAW COLS 2 1073741824 1073741824
stream_rank plan 60000 2 -> bound
stream_rank inverse COLS/parse.u64 COLS/inverse 2 BOUND
pfp_parse vocab RAW COLS 1073741824
```

Structure and why it is a real exact/rank-window case, not invalid/empty chi:

- 20,000 distinct pattern phrase types `P_i` share a 12-byte prefix constant
  `L2` (trigger-true), three varying bytes `[128,255]` and fixed last byte
  `Q=200`.  Every `P_i` is followed by a fixed 10-byte `Y` block (starts with
  fixed lookahead `L`), then a fixed 8-byte `Z` block (`M`); both are valid
  phrase boundary blocks with full trigger validation.  Raw text ends in a
  terminal `Z` occurrence, so the parse has 60,000 occurrences, 20,003 distinct
  lexical types and 240,026 owned offsets, and all ranges emit real chi/tail.
- The descriptor `(P_i, off=11)` has complete finite key `Q || L` (last phrase
  byte plus its 8-byte lookahead); all 20,000 descriptors have the same key
  length/bytes, while their predecessor byte (`P_i[10]`) varies across
  `[128,255]`.  Route keeps the class whole (`PFP_RADIX_NOTE ... bucket=20000
  action=keep_whole reason=identical_complete_finite_keys`), and with
  `plan_slots=19000 < 20000` `Planner::build` marks explicitly
  `RANGE_NATIVE_PLAN_REFINE ... scans=1 exact=1` with `exact_desc=20000`,
  `exact_mass=20000`.
- `Y` type has frequency 20,000 (10 descriptors, 200,000 rows) and `Z`
  nonterminal has frequency 19,999 (8 descriptors, ~160,000 rows); filler keys
  are all `< 0x80`, pattern keys `>= 0x80`, so the K=2 range split puts the
  retained filler range (`g=0`, rows 320,001, descriptors `load=23 <= 19000`)
  before the pattern range (`g=1`, rows 280,000, `load=240,003 > 19000`).

Run (`tests/exact-fixture-test.log`, `tests/exact-fixture-gated-stages.stderr`):

```
# base geometry: groups=2 workers=2 lanes=2 target=8 grant=1GiB
# exact geometry: groups=2 grant=cap=18308400 (slots=19000)
python3 xsa/tests/one_expansion_primary_test.py XSA \
  fixture-exact/raw fixture-exact/map fixture-exact/columns WORK \
  --groups 2 --workers 2 --lanes 2 --target 8 \
  --exact-fixture fixture-exact --exact-grant 18308400 --exact-groups 2
```

Output:

```
ONE_EXPANSION_EXACT_PASS pin=da91df56193d2c4d size=275008 groups=2 checked=1 \
  unsupported=1 exact_jobs=1 exact_desc=20000 \
  fallback="ONE_EXPANSION_GRID_FALLBACK ranges=2 unsupported=1 exact_jobs=1 \
  exact_desc=20000 exact_mass=20000 source=Wires"
ONE_EXPANSION_PRIMARY_PASS pin=da91df56193d2c4d size=275008 primary_wires=2 \
  expand_rows=0 default_off_clean=1 fallback="none"
```

Gated stage lines:

```
RANGE_NATIVE_PLAN_REFINE jobs=26165 scans=1 exact=1 decodes=260026 ... slots=19000
ONE_EXPANSION_GRID_UNSUPPORTED g=1 enabled=0 supported=1 exact_jobs=1 source=Wires
ONE_EXPANSION_GRID enabled=1 ranges=2 checked=1 fallback=1 primary_wires=1 \
  exact_jobs=1 exact_desc=20000 exact_mass=20000 rows=320001 local_runs=16 ...
  ownership=0 m11_samples_seed=0 position_reads=0 ... run_position_reads=19
  run_lce_calls=16 run_prev_lcp_calls=1 run_seam_slot_cached=20
  sweep_witness_raises=14 ...
ONE_EXPANSION_GRID_FALLBACK ranges=2 unsupported=1 exact_jobs=1 exact_desc=20000 \
  exact_mass=20000 source=Wires
RANGE_FRAG_WIRES ... expand_rows=280000 ... expand_s=0.039617
RANGE_FRAG_RETAIN ... retained_ranges=1 nonretained_ranges=1 replayed=1 \
  replay_rows=320000 ...
```

Default vs gated artifacts are byte-identical (index plus all
`fragments/frag.*`, `full/range.*/{tail,chi-carry,writer-carry}`); the base
geometry with 1 GiB grant has `slots=240026 >= 20000`, `exact=0`,
`checked=2 primary_wires=2` and the same index pin.  The retained range's grid
summary also matches the Wires expansion under
`ONE_EXPANSION_VERIFY_WIRES=1` (`tests/verify-wires-tiny-stages.stderr` and the
exact run rc=0).

Fallback completeness inspection (`finite_emit_refine.hpp`,
`finite_emit64.hpp`, `range_fragment.cpp`): `Planner::build` only sets
`job.exact` for a refined cell whose descriptor mass exceeds `slots`; a range
containing it therefore has `load >= job.d > slots` and is structurally
non-retained (`scan_local_lane` = unchanged Wires row scan).  For retained
ranges `scan_local_lane_retained` scans the whole plan for exact jobs first and
forces `wires_expand=true`, `oe_primary_supported=false`; `order_cached`
returns for exact jobs without writing slots, `Emit::expand` exact branch uses
`exact_windows` (`local_passes=true`) and ignores slots, and the grid's
`process_job` sets `supported=false` (never silently skips the rows).  If a
retained exact range ever reached the slot check it would refuse explicitly
(`range ordered slots exceed lane arena`).  Reporting was fixed so
`exact_jobs/exact_desc/exact_mass` are counted from the shared plan across all
ranges rather than only from grid-enabled ranges, and each unsupported range
emits `ONE_EXPANSION_GRID_UNSUPPORTED ... source=Wires`.

## 2. Sampled-tail TailRef persistence decision: not needed (proved by stride sweep)

Decision: **no separate sampled-tail TailRef store is needed for
one-expansion**.  The grid computes only global closed-run ownership/bases and
the `m11_samples_seed` count (`closed_runs`/`closed_bases`); it performs **zero**
sampled-tail position reads.  The exact m11 tuples `(global_run, tail)` are
produced by the sole replay expansion's `FragEncoder::close_run` from the
actual streamed row `cur_t` (`row_expansions=1`, `RANGE_FRAG_WIRES
expand_rows=0`, `RANGE_FRAG_RETAIN replay_rows=100000503`).  This meets the m11
memo's construction rule ("determine the global run grid first, then sample
during the sole full expansion") without a second expansion or a
corpus-proportional grid TailRef vector: storage is the existing per-range
fragment m11 vector (`runs/2^stride` entries) serialized in `frag.*`, and the
grid seed count is checked against it.

Proof (`tests/m11-stride.log`; `xsa/tests/one_expansion_m11_stride.py`): for
every `XSA_SA_STRIDE` exponent 4..10 on the 100 MB columns, fresh default and
gated builds (g16/w16/L16/target 1,000,000/grant=cap 1 GiB) compared:

- every fragment file byte-identical (`fragments_equal=16/16`);
- every parsed `(run, tail)` m11 tuple identical (`m11_tuples_equal=1`);
- global sample run list exactly `[0, stride, 2*stride, ...]` below
  38,647,521 runs, total sample counts 2,415,471 / 1,207,736 / 603,868 /
  301,934 / 150,967 / 75,484 / 37,742;
- `ONE_EXPANSION_GRID` `ownership=1`, `checked=16 fallback=0 exact_jobs=0`,
  `m11_samples_seed` equals the fragment m11 total, `position_reads=0`
  (sampled-tail position reads), `RANGE_FRAG_WIRES expand_rows=0`,
  `RANGE_FRAG_RETAIN replay_rows=100000503` (single replay expansion);
- `ONE_EXPANSION_WRITER` totals preserve `events=38,647,521`,
  `raw_chi=29,716,347`, `state_ok=1 carry_ok=1`;
- default/gated index bytes identical for each stride (stride 6 reproduces the
  canonical pin prefix `ee8d83b1d41a9cca`).

## 3. Grid boundary-metadata cost optimization (exact Wires parity preserved)

`xsa/runtime/bit6/one_expansion_grid.hpp` keeps the same exact derived
`LocalWireSummary` fields but removes redundant probes:

- **Lazy run TailRef resolution.**  `RunMeta` stores boundary `TailRef`s and a
  compact last-row-LCP descriptor.  Positions are resolved only for the four
  boundary runs (range first/last, middle first/last), for sweep witness raises
  (`rr_len` gain), and once at range finish; internal runs never call
  `position()`.  `SweepTracker`'s exact update order (clamp loop, heap
  sift-up, witness values, `p_sa_last`, cold state) is preserved.  New
  `sweep_witness_raises` counter records the conditional resolutions; a
  `same_tail_ref` cache prevents duplicate head/tail reads.
- **Deferred last-row LCP.**  `const_block` and `homog_tie_block` no longer
  compute the last row's LCP for every block; the final run carries a compact
  `lh_kind` descriptor (`value`, `previous_lcp(rank)-off`, or
  `left + (prev_lcp|lce)`), resolved once for the range's final row.  For
  `const_block` mass 2, `lce(r,r+1)` and `previous_lcp(r+1)` are the same
  single value and are now read once; for homogeneous ties with
  `second==s_min`, the already-computed interior LCE is reused as `last_h`.
- **Slot-cached seam fast path.**  Within a job, adjacent group seams use the
  already materialized 16-byte `Slot.k1/k2` keys after the job's `known`
  prefix and only fall back to `Emit::seam` on shifted spans beyond 16 bytes,
  preserving the exact ordering/proper-prefix checks.  `run_seam_calls` is
  unchanged; new `run_seam_slot_cached` counts the fused calls (all but the
  first group of each of the 146 jobs at 100 MB).
- **Retained explicit counters** for homogeneous tie endpoint successor
  probes and second-tail probes; `view_ops` and `successor_reads` do not
  regress.

Counters (`runs/metrics.tsv`, W11 -> W12, deterministic across repeats):

| counter | 100 MB W11 | 100 MB W12 | 1 GB W11 | 1 GB W12 |
|---|---:|---:|---:|---:|
| `view_ops` | 15,093,089 | 15,093,089 | 198,688,301 | 198,688,301 |
| `sampled_tail_position_reads` | 0 | 0 | 0 | 0 |
| `run_seam_calls` | 85,107,405 | 85,107,405 | 798,648,752 | 798,648,752 |
| `run_seam_slot_cached` | 0 | 85,107,259 | 0 | 798,648,610 |
| `run_position_reads` | 49,845,542 | **39,224,835** | 473,695,446 | **375,182,083** |
| `sweep_witness_raises` | new | 39,224,779 | new | 375,181,549 |
| `run_lce_calls` | 8,037,307 | **5,839,526** | 109,817,202 | **86,538,292** |
| `run_prev_lcp_calls` | 5,873,557 | **4,438,881** | 69,158,340 | **56,604,527** |
| `homog_tie_endpoint_successor_probes` | 7,293,509 | 7,293,509 | 79,101,316 | 79,101,316 |
| `homog_tie_second_tail_probes` | 128,333 | 128,333 | 1,372,480 | 1,372,480 |
| `successor_reads` | 14,835,432 | 14,835,432 | 194,792,878 | 194,792,878 |
| `local_runs` / `closed_runs` | 38,647,523 / 38,647,521 | same | 368,036,651 / 368,036,627 | same |
| `m11_samples_seed` | 603,868 | 603,868 | 5,750,573 | 5,750,573 |

Reductions: 100 MB `run_position_reads -21.3%`, `run_lce_calls -27.3%`,
`run_prev_lcp_calls -24.4%`; 1 GB `-20.8%`, `-21.2%`, `-18.2%`.  Homogeneous
tie probe counters, `view_ops`, `successor_reads`, ownership, run counts and
m11 seed counts are unchanged.  (`grid_cpu_s` is host-load sensitive under the
shared machine: the same W12 binary reported 37.97 s, 47.54 s and 48.53 s at
100 MB lane-sum and 769.92 s at 1 GB; W11's 45.91 s/706.87 s lie in the same
range, so timing deltas below are reported raw with load.)

Exactness of the optimized derived summary:

- `ONE_EXPANSION_VERIFY_WIRES=1` on fresh 100 MB default columns ran both
  paths (`rc=0`, no `one-expansion grid Wires mismatch`; all 16 ranges'
  `LocalWireSummary` fields equal; `tests/verify-wires-100m*.log`), including
  the retained range of the exact fixture (`tests/verify-wires-tiny-*` and
  exact run rc=0).
- 100 MB canonical pin `ee8d83b1...`/91,598,584 B in all runs; 1 GB pin
  `5aa10bac...`/846,903,896 B.

## 4. Fresh post-merge gates (both compile gates, fresh target)

### 100 MB default vs gated canonical gate

Commands (`runs/100m-default.stderr`, `runs/100m-gated.stderr`,
`runs/100m-*-stages.stderr`):

- fresh default: runtime gate unset, g16/w16/L16 target 1,000,000 grant=cap
  1 GiB, expected pin `ee8d83b1...`, size 91,598,584;
- gated: same with `ONE_EXPANSION_PROTOTYPE=1`.

Result (`tests/gate-100m.log`):

```
ONE_EXPANSION_GATE_PASS pin=ee8d83b1d41a9cca exact_artifacts=48/48 \
  writer_carry_equal=16/16 chi_multiset_equal=1 chi_raw=29716347 \
  chi_byte_identical_ranges=0/16 contexts_text_at_zero=16/16 spool_count=0 \
  ordinary=29714597 deferred=1745 finish=5 total=29716347
```

- 48/48 = `fragments/frag.*`, `full/range.*/tail`,
  `full/range.*/chi-carry`; 16/16 `writer-carry`; journal v4 / chi-only /
  tail-v2 / 16 groups; no `rows.*`/`sideband.*`/`*.transport`/`*.runs`; all
  16 contexts `text_at_calls=0`.
- Gate-off silence: default stage log contains no `ONE_EXPANSION_GRID`,
  `ONE_EXPANSION_GRID_UNSUPPORTED`, `ONE_EXPANSION_GRID_FALLBACK`,
  `ONE_EXPANSION_WRITER` line; primary test also checks this
  (`default_off_clean=1`).
- Gated path: `RANGE_FRAG_WIRES expand_rows=0 expand_s=0.000000`,
  `RANGE_FRAG_RETAIN replay_rows=100000503`, `primary_wires=16 fallback=0
  exact_jobs=0 ownership=1 position_reads=0`.

### Forced-oversize fallback and gate-off (`tests/primary-fallback-100m.log`)

```
ONE_EXPANSION_PRIMARY_PASS pin=ee8d83b1d41a9cca size=91598584 primary_wires=16 \
  expand_rows=0 default_off_clean=1 \
  fallback="ONE_EXPANSION_GRID_FALLBACK ranges=2 unsupported=2 exact_jobs=0 \
  exact_desc=0 exact_mass=0 source=Wires"
```

Same pin and default/gated index equality; 2 oversize ranges report
`source=Wires` and Wires expansion rows (`expand_rows>0`).  Tiny fixture
(`tests/tiny-primary-test.log`): pin `89e260e7...`, 12,808 B,
`primary_wires=2 expand_rows=0 default_off_clean=1`.

### 1 GB gated parity (`runs/1g-gated.stderr`, `runs/1g-gated-stages.stderr`)

Command: g160 w64 L64 target 10,000,006 grant=cap 1 GiB, raw
`rolling-build-1g-U4MRhu/in/raw`, map `.../in/map`, columns
`.../ladder/d1g-scratch/.xsa-pfp-88afe00515761d2a/columns`, expected SHA
`5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`,
size 846,903,896.

PASS rc=0, index 846,903,896 B matching expected SHA, 142/142 ranges checked,
`primary_wires=142 fallback=0 ownership=1 exact_jobs=0 m11_samples_seed=5750573
position_reads=0`, `RANGE_FRAG_WIRES expand_rows=0`,
`RANGE_FRAG_RETAIN replay_rows=1000000665`.  Wall 107.00 s (time -v, helper
in session), user 3,357.97 s, sys 223.51 s, max RSS 40,088,528 KiB; host load
1/5/15 observed `12.45 -> 33.91` (`runs/load-1g.txt`).  Default 1 GB pin was
already banked by W3; no new default 1 GB run was needed because the default
path is unchanged and gated output equals the pin.

### Timing/load on the shared host (`runs/timing-100m.tsv`)

Paired 100 MB run (`runs/load-{0,1,2}.txt`, load 1-min 9.04 -> 11.67 -> 13.24,
other worktrees concurrently active):

| run | wall s | user s | sys s | max RSS KiB | helper session s |
|---|---:|---:|---:|---:|---:|
| fresh default/off | 20.817470 | 237.24 | 8.60 | 2,977,856 | 17.830594 |
| gated primary | 21.676851 | 223.76 | 8.53 | 2,966,880 | 18.759229 |

The earlier pair under a noisier load window (39.97 -> 58.79) gave gated wall
16.86 s / default 19.87 s (first run) and 21.66 s / 18.89 s (second pair), so
wall is not a reliable signal on this shared machine.  Gated user CPU was
lower in the paired window (223.76 s vs 237.24 s), and the deterministic
probe/counter reductions above are the meaningful cost evidence.

### Pure test and other checks

- `g++ -O2 -std=c++20 -Ixsa/runtime/bit6 xsa/tests/one_expansion_test.cpp ...
  && ./one_expansion_test`: `ONE_EXPANSION_TEST_PASS cases=5 failures=0`.
- `one_expansion_gate.py` now additionally requires `run_seam_slot_cached`,
  `sweep_witness_raises`, `exact_desc`, `exact_mass` and positive cached seam /
  witness counters on the 100 MB gate.
- `one_expansion_primary_test.py` gained optional
  `--exact-fixture/--exact-grant/--exact-groups` and artifact-byte equality
  checks for the exact fixture.
- `one_expansion_m11_stride.py` is the new reproducible stride/m11 proof.

## 5. Lean

Considered a W12 core Lean invariant.  Existing `lean/PfpGridAlgebra.lean`
already formalizes the exact identity this change relies on: range ownership
(`ownership_partition`), local/global sample correspondence (`sampled_end`),
stride-partitioned samples (`stride_partition`) and the base-phase lemma
(`localSamples_mod`).  The W12 change is implementation-level caching (lazy
TailRef/last-row LCP resolution, slot seam fusion) with no new algebra, so no
Lean was added (no duplicate Lean, no Mathlib/sorry/new axioms; Lean sources
unchanged).

## 6. Remaining blockers / go-no-go

Implemented and verified in this follow-up:

1. Real exact/rank-window fixture with valid chi/tail: planner marks `exact=1`
   (d=20,000 > slots=19,000), exact range is an explicit `source=Wires`
   fallback, retained range remains grid-primary (`checked=1 primary_wires=1`),
   default/gated artifacts byte-identical, `exact_jobs=1 exact_desc=20000`.
2. Sampled-tail TailRef persistence decision closed: no separate grid TailRef
   store; every m11 tuple and fragment byte equal default vs gated for strides
   4..10 with ownership/seed evidence.
3. Grid boundary metadata cost reduced (position reads -21%, LCE calls
   -21..27%, previous-LCP calls -18..24%) with unchanged exact derived Wires
   summary under verify mode on all ranges and unchanged 100 MB/1 GB pins;
   explicit homogeneous-tie probes retained.
4. Fresh post-merge 100 MB gate 48/48 + writer carry + chi multiset
   `29,716,347`, contexts 16/16 `text_at_calls=0`, no spool/journal v4; 1 GB
   gated exact pin; fallback/oversize; gate-off silence; recorded host load.

Still open before default activation: 10 GB parity, 64-range/adversarial
continuation fixtures, wall-time parity on an isolated host (shared-host grid
CPU is noisy), and the pre-existing empty-chi range contract (a valid
zero-closed-run range still refuses identically in both paths; the W12 exact
fixture was constructed with real non-empty chi to avoid that unrelated
contract gap).

**Go/no-go:** GO for the gated W12 follow-up prototype; **NO-GO for enabling
one-expansion as the production default.**
