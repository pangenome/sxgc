# W75 — W64 prep/vocab and W60/W65 root-census regression diagnosis/fix

Base: `main` `251fa275bc313ac461119fbdac9f067efa5ea702` ("docs: dispatch W74/W75
for W69 regressions"). Isolated worktree; **one writer**; no push/merge; no
Emender/Tier-2/Architecture-B edits; no new product flag, gate or alternate
builder; no 100 GB run (100 MB/1 GB exact ordinary-default pins, 10 GB
prep/plan only). Receipt:
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/online-tape-machine/prep-root-regression-w75/`.

## 0. Result in one paragraph

Two real, bounded default-path regressions are fixed without changing any wire
format, compact header, journal/receipt format, option or builder, and with all
exact pins preserved:

1. **Vocab bucket writer (W64 path):** the forced-bucket path ran a full serial
   `k`-type offsets pass in `materialize_vocab` and then repeated the same
   `k`-type validation/offsets pass in `materialize_bucket_vocab`, and the W64
   multi-group writer always spooled the whole payload and then had a single
   Phase-C thread allocate/zero a payload-sized `tile` and copy
   spool->tile->output. At 100 GB those are 2x16.5 GB offset writes, 134 GB
   payload-spool write+read, and a 118 GB tile; W69's 100 GB vocab was 1,462 s
   vs W57 986 s. Controlled same-shape 10 GB A/B shows the W64 code was already
   faster than W60 serial (66.53 s vs 130.33 s); W69's excess is the
   scale-amplified spool/tile I/O (samples show ~14 min single-thread Phase C,
   129 GB RSS). The duplicate serial pass is removed, and when one target window
   holds the whole payload (`targets==1 && header+payload<=memory`) gathered
   words are written directly into the reserved `MAP_SHARED` output mapping;
   multi-target/tight-memory runs keep the bounded spool+window merge unchanged.
   Exact vocab bytes are identical at 100 MB/1 GB/10 GB
   (`4c1799b5…`/`12ed89a2…`/`1d372751…`), and 10 GB vocab falls
   **130.33 -> 66.53 -> 39.51 s** (W60 serial -> W64 pre-fix -> W75; 0.303x of
   W60, 0.594x of W64 pre-fix).
2. **Dictionary root census (W60/W65 path):** the `dictionary_typemeta` root
   census built `type_begin` by walking all `k` types in one serial loop
   (16.5 GB vocab offsets + 8.25 GB typemeta frequencies at 100 GB) before the
   parallel census; W57's `rank_view_heads` had no such serial prepass. At
   10 GB, 256 workers, the census was **2.898 s pre-fix vs W57 1.353 s** with
   identical `View` census (4.016 vs 3.349 s). The stripe boundaries are now
   computed in parallel: parallel per-chunk frequency sums, serial prefix,
   then one parallel pass per chunk placing every threshold it contains. The
   partition is identical (lane counted min/max `24,997,274/41,882,147` in
   every arm), exact 10 GB plans `a25d7b66…` and `d126dae1…` are unchanged,
   and 10 GB census falls **2.898 -> 0.799 s (0.276x; 0.590x of W57)**, now
   0.21x of View census (3.884 s) and faster than the W57 heads census. At
   W60's 32-worker geometry it falls **6.603 -> 3.445 s (0.522x)**.

All W60/W64/W68 unit tests pass, ordinary-default exact pins
`ee8d83b1…`/`91,598,584 B` and `5aa10bac…`/`846,903,896 B` reproduce, both
10 GB plan pins reproduce, and no 100 GB/10 GB full product run was launched.

## 1. Root cause evidence (controlled taskset, load recorded)

The host was shared with other fleet lanes (W74 assembly benchmarks on
`taskset 96-159` for much of the window); every run records its own taskset and
pre/post `/proc/loadavg` in `logs/`. Prep/vocab benches use `taskset -c 0-31`,
exact pins use `taskset -c 0-63`, 10 GB W65 plan runs `taskset -c 0-255`.
Standalone stage binaries were compiled from the same base with `g++ -O3
-std=c++20 -fopenmp`; the W60 serial baseline is commit `d95dcd7a`'s
`pfp_parse`, W64 pre-fix is base `251fa275`, W75 is this tree.

### 1.1 Vocab writer: same compact columns, same 6-source/1-target shape

Memory grant scales with corpus (`200 MB` at 100 MB, `6.8 GB` at 1 GB,
`68 GB` at 10 GB), so every arm has `source_ranges=6`/`target_ranges=1` at
1 GB/10 GB (the W69 100 GB shape). Output SHA-256 equals the shipped column
in every arm.

| scale | W60 serial base | W64 pre-fix | W75 final | note |
|---|---:|---:|---:|---|
| 100 MB (`workers=16`) | 0.91 s | 0.73 s | **0.41 s** | 20 sources/13 groups |
| 1 GB (`workers=32`) | 11.59 s | 6.61 s | **3.70 s** | 6 sources/6 groups |
| 10 GB (`workers=32`) | 130.33 s | 66.53 s | **39.51 s** | 6 sources/6 groups |

Phase timing at 10 GB (same code + temporary timers in `logs/vocab/`):

| phase | W64 pre-fix | W75 final |
|---|---:|---:|
| `materialize_vocab` serial offsets pass | 6.32 s | **0 (removed)** |
| parallel starts scan | 11.43 s | 10.87 s |
| bucket phase A (serial k-type validation + request spool + offsets) | 9.11 s | 8.91 s |
| bucket phase B (parallel sort+gather over 6 groups) | 7.80 s | 10.55 s (direct mapped writes) |
| bucket phase C (single-thread spool->tile->output) | 29.14 s | **0.77 s (unmap only)** |
| `fdatasync` | 3.66 s | 3.77 s |
| **total measured phases** | 67.46 s | **34.88 s** |

So the W69 1,462 s vs W57 986 s is not a CPU regression in the W64 parallel
sort/gather (which beats W60 serial at every tested scale): it is the
scale-amplified I/O/memory round-trip (payload spool 134 GB + tile 118 GB +
second offsets pass 16.5 GB) on the 100 GB run, observed in W69 samples as
`pfp_parse` at 6 threads/129 GB RSS from 22:27 to 22:41 (Phase C) after the
parallel region. W75 removes that round-trip for single-target runs and keeps
the bounded merge path for multi-target/tight-memory runs (the fixture test
with `target_ranges=3` still exercises the spool path and passes).

### 1.2 Root census: serial frequency boundary pass

`w57` (old columns, `source=rank_view_heads`) vs base 251fa275 (compact
columns, `source=dictionary_typemeta`) vs W75, 10 GB plan `a25d7b66…`:

| run | workers | View census s | root census s | root/View | plan |
|---|---:|---:|---:|---:|---|
| W57 default (`/tmp/w57-target-default`) | 256 | 3.349 | 1.353 | 0.404 | `a25d7b66…` |
| base 251fa275 (W60 dictionary census) | 256 | 4.016 | 2.898 | 0.722 | `a25d7b66…` |
| **W75 final** | 256 | 3.884 | **0.799** | **0.206** | `a25d7b66…` |
| W60 receipt geometry (`d126dae1`) | 32 | 4.777 | 6.603 (W60) | 1.383 | `d126dae1…` |
| **W75 final** (same geometry) | 32 | 3.834 | **3.445** low-load / 3.890 loaded | 0.90-1.01 | `d126dae1…` |

Temporary phase instrumentation (instrumented copy, `logs/route/diag_direct.err`)
at 10 GB/256 workers: parallel chunk frequency sum **0.0207 s**, parallel
threshold placement **0.0174 s**, main census loop **0.7544 s**, total
**0.7924 s**; the pre-fix serial prepass is therefore ~2.1 s at 10 GB hot
page cache and reads 16.5 GB + 8.25 GB in one thread at 100 GB.

**Cost vs View:** after the fix the root census is cheaper than the View
census at 1 GB and 10 GB (`0.248 vs 0.443 s`, `0.799 vs 3.884 s`), and only
slightly above it at 100 MB (`0.065 vs 0.047 s`, fixed per-corpus overhead).
The View's own serial compact-typemeta census (`census_s`) remains ~35-39 s at
100 GB (W57 34.66, W69 38.83) and now dominates; see residual risks.

### 1.3 Prep-stage profile (100 MB / 1 GB / 10 GB)

| stage / scale | 100 MB | 1 GB | 10 GB |
|---|---:|---:|---:|
| parse wall (`workers` 16/32/32) | 0.22 s bench / 0.175 s phase sum | 3.61 s bench / 2.146 s phase sum | 38.40 s bench / 34.54 s phase sum |
| parse phases (scan/root/radix/gather/name) | .067/.047/.018/.020/.023 | .506/1.054/.133/.282/.171 | 13.58/11.93/1.57/5.26/2.20 |
| rank / lift | leaf rank in full build | leaf rank in full build | direct `stream_rank` 4.48 s (`team=32`, 11.1 GB RSS) |
| vocab | 0.41 s (direct, bucket shape) | 3.70 s (direct, bucket shape) | 39.51 s (direct, bucket shape; base 130.33) |
| full ordinary default wall | **18.06 s** exact `ee8d83b1…` | **98.73 s** exact `5aa10bac…` | plan-only `a25d7b66…` 89.8 s Route engine (`d126dae1…` 86.4 s) |
| View `census_s` / total | 0.047 / 0.249 s | 0.443 / 1.394 s | 3.884 / 16.76 s |
| Route `root_census_s` | 0.0645 s | 0.2479 s | 0.7985 s (256 w) / 3.445 s (32 w) |

W64's projection was parse ~450 s, id/lift ~1,320 s, vocab ~550 s, finalize
~230 s (total ~2.55 ks); W69 measured parse 556 (good), id/lift 1,492,
vocab 1,462, finalize 194 (total 3,704 s). W75's measured 10 GB vocab ratio
(0.594x of W64 pre-fix, 0.303x of W60 serial) implies, conservatively applying
the same scale factor (not just linear), a 100 GB vocab projection of
**~0.59x W69 = ~870 s (range ~750-950 s; vs W57 986 s, W64 projection 550 s)**.
Linear 10 GB scaling (39.5 s x 10 = 395 s) is the optimistic bound; the 100 GB
result was not run, so this is directional only. Prep total projection is
~2.6-3.1 ks (still dominated by lift expand/route/count and parse naming).
The per-parse physical root scatter remains a separate W64-team trade: at
10 GB, `workers=32` root scatter measured 11.93 s vs W60's 8-worker 3.02 s
while total parse stayed comparable (38.4 vs 37.2 s wall) and W69's 100 GB
parse total (556 s vs W57 1,108 s) improved; it was not changed here.

## 2. Changes (default path only; no flags/gates/headers changed)

| file | change |
|---|---|
| `xsa/runtime/pfp/parse.cpp` | In `materialize_vocab`, the `forced_buckets` path skips the duplicate serial `k`-type offsets loop/fallocate/output mapping and goes straight to the parallel representative-start scan, then `materialize_bucket_vocab` (which already validates every word and writes offsets once). Zero-width/refusal checks still report `vocab reference` before `vocab occurrence extent`; all `vocab parse ID`/`vocab terminal placement`/coverage checks remain. Non-bucket `vocab` path is unchanged. |
| `xsa/runtime/pfp/vocab_buckets.hpp` | When `targets==1 && header+payload<=memory`, the reserved output extent is mapped `MAP_SHARED` and phase B copies gathered words directly into destination offsets; no payload spool or Phase-C tile is created, `covered==payload` is proven after the join, and `payload_spool=0` is reported. Multi-target/tight-memory runs keep the previous spool + bounded window merge unchanged. Words remain disjoint and exact; `fragments`, `source_ranges`, `source_pages`, `request_spool`, `groups`, `workers` accounting is preserved. |
| `xsa/runtime/rolling/raw_rank_view64.hpp` | Adds `dictionary_frequency(id)` (validated typemeta frequency accessor) and uses it from `dictionary_word`, keeping one spelling of frequency retrieval. |
| `xsa/runtime/rolling/finite_route64.hpp` | Replaces the serial `type_begin` frequency walk with parallel per-chunk frequency sums + prefix + parallel threshold placement; removes unused `rank_begin`; preserves exact stripe thresholds `cut(m,lane,team)` and coverage check `sum(freq)==m`. |
| `xsa/tests/pfp_vocab_buckets.py`, `xsa/tests/default_fast_stack_guard.py` | Unchanged; re-run and passing. No test changes were needed. |

No compact header (`XSCIDS01`/`XSCTYP01`/`XSCINV01`), vocab format, journal,
tail/list/chi format, option, default geometry, grant, target or builder was
changed. `W60/W64/W68` tests and source guards pass unchanged.

## 3. Exact gates, tests and commands

Final build: ordinary default, `env -i`, `cargo build --release --locked
--manifest-path xsa/Cargo.toml -p xsa`, 4:46.79 wall (user 350.33 s, sys
23.23 s, max RSS 3,424,912 KiB). Identity:
`bundle=8b4a729e5602468ec22016c9a8fd9c38384307862de450b366581b0f5d7fd996`,
`source_sha256=f50680b62f816024ae4810eacc3ca238b38e7020b4376ddbc2c8b1306a1cb29e`,
binary SHA-256 `fcf9431ba46238d329c18df2527d1af71473a672486439d00a2c9d2d185953a8`,
git `251fa275…-dirty`.

| gate | result |
|---|---|
| 100 MB ordinary default full (`taskset 0-63`, fresh scratch) | **`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`**, 91,598,584 B — exact |
| 1 GB ordinary default full (`taskset 0-63`, fresh scratch) | **`5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`**, 846,903,896 B — exact |
| 10 GB plan (compact pf-10gb columns, W65 geometry `taskset 0-255`) | **`a25d7b66de28f100faea8f56d4de5f35128f4c4ca4f354732f99e2a812c750dd`** — exact; `root_census_s=0.798535` |
| 10 GB plan (W60 columns/geometry `taskset 0-31`) | **`d126dae1b9431c369a5151df461166f6048f380df94ee7ca686402015d5e6d5e`** — exact; `root_census_s=3.889749` (low-load direct 3.444502) |
| vocab exact bytes | 100 MB `4c1799b5…`, 1 GB `12ed89a2…`, 10 GB `1d372751…` — all equal shipped/current/base |
| root census lane balance | `root_counted_lane_min/max=24,997,274/41,882,147` identical across W57/base/W75 |
| `default_fast_stack_guard.py` | PASS (`DEFAULT_FAST_STACK_GUARD_PASS gates=5 …`) |
| W60/W64/W68 test suite | `pfp_parse.py`, `pfp_lift.py`, `pfp_hash_split.py`, `pfp_vocab_buckets.py`, `pfp_rows.py`, `pfp_row_funnel.py`, `raw_rank_view64_scatter.py`, `pfp_direct_summary_seam.py`, `build_pfp.py`, `build_pfp_resume.py`, `raw_rank_view64_test.py` all rc=0 (`logs/tests/tests.log`) |
| route tests | `route_lookahead.py --skip-synthetic` and `parallel_route_refine.py` could not run in this worktree because their fixed fixture columns (`/tmp/range-summary-100m/columns/typemeta`) are absent; both failed before any route/census code (called out below). |

## 4. Projections and honest limits

* **Vocab at 100 GB:** measured 10 GB same-shape ratio W75/W64-pre-fix =
  0.594 (39.51/66.53 s); applying to W69's 1,462 s gives **~870 s** (range
  ~750-950 s, 0.59-0.65x W69; 0.76-0.96x W57). Removing 134 GB spool write +
  134 GB spool read + 118 GB tile zero/copy should save at least the measured
  ratio, so this is a conservative directional projection. Not run at 100 GB.
* **Root census at 100 GB:** W69's `source=dictionary_typemeta` census was
  39.024 s (W57 `rank_view_heads` 15.276 s) with W69 View census 38.830 s
  (W57 34.656 s). W75 is 0.276x of pre-fix and 0.590x of W57 at 10 GB, so a
  100 GB projection is **~8-15 s** (0.21-0.39x View census), restoring the
  W57 ratio and making the View's own ~35-39 s serial census the dominant
  part. Not run at 100 GB.
* **Parse team trade:** W69 parse 556 s vs W57 1,108 s was already good; its
  `root_s` was 178 s at 32 workers (vs W57 61 s at 4), the same page-fault
  contention seen at 10 GB (11.93 vs 3.02 s at 8 workers). No threshold change
  was made because total parse/stage behavior improved and the global prep width
  also feeds lift/vocab; a per-phase root-scatter cap/prefault is a candidate
  follow-up, not part of this receipt.
* **W65 encode occupancy** (root encode ~391 s at 62.4 avg cores vs W57 343 s
  at 70.6; refine encode 75.3 avg cores) is not touched: root census timing is
  independent, and the W65 net Route win remains preserved. W69's assembly
  regression is W74's lane.
* **Shared host:** loads ranged widely (W74 assembly on `96-159`; samples in
  logs show up to ~200). Timings are paired/contended observations; exact
  hashes, counters, plan bytes and lane balances are deterministic.

## 5. Residual risks / blockers

1. No 100 GB run was launched; 100 GB vocab/root-census numbers are projections
   anchored to 100 MB/1 GB/10 GB measurements and W69 samples.
2. The direct vocab path is limited to `targets==1 && header+payload<=memory`;
   multi-target/tight-memory runs still use spool+window merge (fixture
   `target_ranges=3` passes). `payload_spool` now reports 0 on the direct path;
   parsers accepting key/value fields are unaffected.
3. `route_lookahead.py`/`parallel_route_refine.py` need their pre-existing
   `/tmp/range-summary-100m/columns` fixture, absent in this workspace; the
   exact 10 GB plan pins and full pins exercise the changed census directly.
4. View's serial compact-typemeta census (~35-39 s at 100 GB) remains and now
   exceeds the root census; W61/W52/W53 rank-store/dictionary seams remain.
5. One-day wall remains blocked by lift expand/route and rows/wires work; this
   lane only removes the vocab/root-census regressions.

## 6. Reproduce

```
# fresh ordinary-default build
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w75-target-default \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
# exact pins (fresh scratch, taskset -c 0-63)
xsa build RAW100 --docs-map MAP100 -T SCRATCH -o INDEX   # ee8d83b1… / 91598584
xsa build RAW1G  --docs-map MAP1G  -T SCRATCH -o INDEX   # 5aa10bac… / 846903896
# 10 GB plan pins / root census: see commands.txt and logs/route/
python3 -B xsa/tests/default_fast_stack_guard.py
```
