# W80 — View compact-typemeta census parallelization and parse root-scatter phase threshold

Base: `main` `a7ea8c130dcb8b23de3031851a33b6dca728ff4f` ("docs: dispatch W79-W81
build-efficiency lanes"). Isolated worktree; **one writer**; no push/merge; no
Emender/Tier1/Tier2 edits; no new flag, gate or alternate builder; no 100 GB run
and no full 10 GB product run (100 MB / 1 GB ordinary-default exact pins, 10 GB
prep-stage benches and plan-only exact pins). Receipt:
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/online-tape-machine/view-parse-census-w80/`.

## 0. Result in one paragraph

Two bounded default-path costs identified by W69/W75 are reduced without changing
any wire format, compact header, journal/receipt format, option, grant, target,
default geometry or builder, and with every exact pin preserved:

1. **View compact-typemeta census (`View::from_parse`, `pt.census`):** the
   serial `k`-type loop that validated typemeta widths/frequencies and vocab
   strides and set the `m`-bit head map is now two bounded parallel passes with
   an O(`team`) chunk table: (a) per-chunk frequency/width/owned sums plus
   independent validation, with any refusal resolved in lexical ID order after
   the join so the serial first-failure cause is unchanged; (b) one head-bitmap
   pass per chunk after the frequency prefix, storing fully owned 64-bit words
   once and atomically ORing only chunk-boundary words. No global extra memory
   is added and the resulting head map, `stats.owned`, columns, plans and pins
   are identical. Paired `View::from_parse` (taskset 0-31, nice, seesaw
   base/final on the same columns) falls: 100 MB `census_s` 0.0472 → **0.0427 s**
   (0.91x, fixed-overhead floor; full build 0.0396 s), 1 GB 0.4383 → **0.0892 s**
   (**0.204x**; full build 0.1422 s), 10 GB 5.1369 → **0.6811 s** (**0.133x**;
   d126 32-worker plan 0.6388 s vs W75 3.8336 s = 0.167x; a25 256-worker plan
   **0.2669 s** vs W75 3.8845 s = 0.069x). At 10 GB the View census is now
   2.2% of View total (`28.78 s`) instead of ~16.5% in W75, so it no longer
   dominates Route's dictionary root census.
2. **Parse root-scatter contention:** the root scatter writes one stream per
   first-digit bucket for each of 32 lanes into a fresh `MAP_SHARED`
   `naming.records` extent; its cost was single-thread page-generation/XFS
   inode-lock contention, not end reads or record arithmetic (10 GB `root_s`
   11.93 s at 32 workers vs 3.02 s at 8 in W75; W69 100 GB 178.26 s at 32 vs
   W57 61.44 s at 4). Root scatter is now bounded to **8 concurrent lanes**
   (`ROOT_SCATTER_WORKERS=8`, other phases keep the full team), and
   `PFP_PARSE`/`PFP_ID_PARSE` report `root_workers=`. Measured 10 GB `root_s`
   paired falls **14.70 → 4.15 s (0.282x)** on a 32-CPU mask and **11.05 →
   3.79 s (0.343x)** on a 64-CPU mask; 1 GB **1.033 → 0.463 s (0.449x)**
   (32-CPU mask) and **1.616 → 0.479 s (0.296x)** (64-CPU mask); 100 MB
   0.149 → 0.117 s (0.78x, noise floor). On the 64-CPU paired 10 GB runs total
   parse wall also falls **40.41 → 32.88 s (0.81x)**; exact `parse.u64`,
   `typemeta` and `histogram` hashes are unchanged. A bounded prefault
   (`MADV_POPULATE_WRITE`) was measured and rejected: single-thread population
   of the 12.7 GB 10 GB records extent costs 10.6–18.5 s, more than the whole
   capped root scatter (3–7 s).

All exact gates pass: 100 MB `ee8d83b1…`/91,598,584 B, 1 GB `5aa10bac…`/
846,903,896 B, 10 GB plans `a25d7b66…` and `d126dae1…`, compact column hashes
at 100 MB/1 GB/10 GB exact, all stage tests and refusals plus the default
fast-stack guard passing.

## 1. Changes (default path only; no flags/gates/headers)

| file | change |
|---|---|
| `xsa/runtime/rolling/raw_rank_view64.hpp` | In `View::from_parse`, the serial compact-typemeta census loop is replaced with: parallel per-chunk validation + frequency/width/owned sums (chunk count = `min(k, team)`); serial resolution that accumulates chunk sums in ID order and scans only one failing chunk serially to preserve the exact serial first refusal cause (`PFP typemeta extent`, `nonunique terminal phrase`, `vocab stride/overlap`, `PFP dictionary census`); totals check; serial chunk prefix; parallel head-bitmap pass (fully owned words `head[w]=mask`, boundary words `__atomic_fetch_or`). `stats.owned` and `stats.groups` are unchanged. `pt.census` now measures the parallel census. |
| `xsa/runtime/pfp/parse.cpp` | Adds `ROOT_SCATTER_WORKERS=8` and runs only the root-scatter `omp parallel for` over lanes with `min(workers, 8)` threads; all other parse phases keep the requested `workers`. The final `PFP_PARSE`/`PFP_ID_PARSE` line gains `root_workers=`. |
| `xsa/tests/raw_rank_view64_scatter_test.cpp`, `xsa/tests/raw_rank_view64_scatter.py` | Adds five typemeta census corrupt fixtures and exact refusal assertions: `typemeta-zero-freq`, `typemeta-overflow` (both `PFP typemeta extent`), `typemeta-terminal` (`nonunique terminal phrase`), `vocab-stride` (`vocab stride/overlap`), `dictionary-census` (`PFP dictionary census`). Existing exhaustive permutation/fixture parity across workers (1..16, anonymous and file-backed scratch) now also exercises the parallel census. |
| `xsa/tests/pfp_parse.py` | Asserts `root_workers=min(workers, 8)` on the `PFP_PARSE` line for its 1/2/4/16-worker exact runs. |

No wire format, compact header (`XSCIDS01`/`XSCTYP01`/`XSCINV01`), vocab,
journal, tail/list/chi format, option, default geometry, grant, target or
builder changed. `PFP_VIEW_PHASES`/`PFP_VIEW_SCRATCH` field names are unchanged.

## 2. View census profiling and mechanism

`from_parse` serial census at 10 GB reads ~2.1 GB typemeta (frequencies +
strides) and ~1.3 GB vocab offsets and writes a 39.8 MB head map; at 100 GB it
reads 35 GB and writes 398 MB. The parallel version reads frequencies twice
(validation + head placement) to keep memory O(`team`) rather than O(`k`), and
computes head word ownership by slot range: full words are stored once,
boundary words are atomically ORed. Refusal resolution only changes which
chunk scans serially in an error case; valid-path work is two parallel passes +
O(`team`) prefix.

Paired `view_census_bench` (base = pre-change header, final = this tree;
`taskset -c 0-31`, `nice -n 5`, see-saw base/final/base/final, same hardlinked
columns on `/mnt/nvme1n1` xfs, scratch fresh per run). Host load is recorded per
row in `logs/view_pair.log`/`metrics/view_pair.tsv` (150–250 during these runs;
W76 full100GB active).

| scale | team | base `census_s` | final `census_s` | ratio | base `total_s` | final `total_s` |
|---|---:|---|---|---:|---|---:|
| 100 MB | 16 | 0.047847 / 0.046475 | 0.040465 / 0.045015 | **0.906x** | 0.370 / 0.330 | 0.322 / 0.373 |
| 1 GB | 32 | 0.435567 / 0.441055 | 0.098761 / 0.079662 | **0.204x** | 2.45 / 2.71 | 1.95 / 1.81 |
| 10 GB | 32 | 4.596563 / 5.677183 | 0.762736 / 0.599489 | **0.133x** | 39.29 / 50.80 | 34.63 / 36.47 |

Full/default-path evidence:

| run | View `census_s` | W75/reference | ratio |
|---|---:|---:|---:|
| 100 MB full default (`ee8d83b1…`, taskset 0-63) | **0.039646** | 0.047071 (W75) | 0.842x |
| 1 GB full default (`5aa10bac…`, taskset 0-63) | **0.142160** | 0.443165 (W75) | 0.321x |
| 10 GB plan d126 geometry (32 workers, taskset 0-31) | **0.638778** | 3.833610 (W75 d126) | 0.167x |
| 10 GB plan a25 geometry (256 workers, taskset 0-255) | **0.266853** | 3.884478 (W75 256w) | 0.069x |

At 10 GB d126 the View total is `28.780385 s` (`census 0.639`, scatter 8.43,
plcp 19.40, rmq 0.312; W75 d126 View total was `23.220655 s` with census
3.8336). At a25 256 workers the View total is `17.234212 s` (census 0.267,
scatter 6.258, plcp 10.429, rmq 0.280; Route `view_s=17.947476`). Shared-host
variation affects scatter/plcp wall; `census_s` is the controlled phase.

## 3. Parse root-scatter profiling and threshold selection

### 3.1 Diagnosis (10 GB, base binary, taskset 0-31)

Temporary per-lane timers (`logs/parse-10g_diag_base_w32.err`, instrumented copy
of base `parse.cpp`, 32 workers, load 417→331): `root_s=26.174962`,
`write_sum_s=765.617767`, `lane_sum_s=767.973063`, `read_s=2.355296` — i.e.
every lane spent ~24 s wall in the `records[cursor[digit]++] = Occ` writes while
`visit_ends` reads cost ~0.07 s per lane. With `MADV_POPULATE_WRITE` first
(`logs/parse-10g_diag_pop_w32.err`): `populate_s=11.467147`, then
`write_sum_s=12.449145`, `lane_sum_s=14.340180`, `root_s=12.644716`. The
scatter itself collapses once the target pages are populated, confirming
page-generation/XFS inode-lock contention on the fresh `MAP_SHARED` scratch
extent, not CPU work or `occ.ends` reads.

A retained `occ.ends` + cursor dump from one 10 GB parse was replayed in a
root-phase microbench (`scripts/root_bench.cpp`; 2.5 GB `occ.ends`, 12.7 GB
`naming.records` per run, 32 workers, taskset 0-31) across caps and prefault,
under load 250–470 (`logs/root_bench_all.log`, `root_bench_caps.log`):

| variant | loop_s observations (load 250–470) |
|---|---|
| cap 32, no populate | 13.15 / 21.37 / 27.64 s (`write_sum` 401–809 lane-s) |
| cap 6 | 10.10 / 4.98 / 5.30 s |
| **cap 8** | **3.06 / 6.22 / 7.15 s** (and 6.09/7.96/3.92 in the second sweep) |
| cap 10 | 4.16 / 6.58 / 5.63 s |
| cap 12 | 3.96 / 8.93 / 6.50 s |
| cap 16 | 38.90 / 16.64 / 14.63 s |
| cap 4 | 7.48 / 6.94 / 8.75 s |
| cap 32 + `MADV_POPULATE_WRITE` | populate 10.57–13.10 s + loop 0.53–2.38 s |
| cap 8 + `MADV_POPULATE_WRITE` | populate 10.61–18.53 s + loop 1.15–1.45 s |

The basin is broad across 6–12 lanes; 8 matches the W60 8-worker 3.02 s point
and the W75 contrast (32 vs 8), while prefault costs more than the capped
scatter. `ROOT_SCATTER_WORKERS=8` is therefore fixed on the default path; no
runtime flag or adaptive gate is added.

### 3.2 Paired base/final `pfp_parse` (same raw, columns exact)

See-saw base/final/base/final with `nice -n 5`, scratch on `/mnt/nvme1n1` xfs,
raw on `/mnt/nvme2n1`. Exact column hashes are identical in every run:
100 MB `parse.u64` `3df1eb19…` / `typemeta` `883a2394…`; 1 GB `6d4b3e6e…` /
`5263070b…`; 10 GB `99a67029…` / `17781cbf…` (`histogram` also exact).

Taskset 0-63 (64 CPUs, 16/32 workers; load 155–213):

| scale | workers | base `root_s` | final `root_s` (root_workers) | root ratio | base wall | final wall |
|---|---:|---|---|---:|---|---|
| 100 MB | 16 | 0.095382 / 0.102011 | 0.061535 / 0.097869 (8) | 0.808x | 0.56 / 0.52 s | 0.45 / 0.60 s |
| 1 GB | 32 | 1.888620 / 1.342479 | 0.474573 / 0.482744 (8) | **0.296x** | 5.15 / 4.69 s | 4.12 / 3.67 s |
| 10 GB | 32 | 12.457576 / 9.646770 | 3.307139 / 4.266016 (8) | **0.343x** | 37.04 / 43.78 s | 30.94 / 34.81 s |

Taskset 0-31 (32 CPUs, W75 geometry; load 174–193 at 10 GB):

| scale | workers | base `root_s` | final `root_s` | root ratio | note |
|---|---:|---|---|---:|---|
| 100 MB | 16 | 0.175706 / 0.123819 | 0.108149 / 0.125131 | 0.779x | noise floor |
| 1 GB | 32 | 0.907173 / 1.158603 | 0.462698 / 0.464155 | **0.449x** | |
| 10 GB | 32 | 13.334357 / 16.063285 | 4.319165 / 3.971548 | **0.282x** | `scan_s` host noise dominated wall (base 44–49 s vs final 63–67 s; identical scan code) |

Full/default-path parse evidence: 100 MB full `root_s=0.054571`
(`root_workers=8`, wall 26.48 s, pin exact); 1 GB full `root_s=0.534592`
(`root_workers=8`, wall 135.44 s, pin exact; W75 full 1 GB `root_s=1.053657`).
10 GB paired final root `3.31–4.27 s` matches W75's 8-worker `3.02 s` point
while other phases keep 32 workers; W75 32-worker base was `11.93 s`.

## 4. Exact gates, tests and commands

Final build: ordinary default, `env -i`, `cargo build --release --locked
--manifest-path xsa/Cargo.toml -p xsa`, 6:32.87 wall (user 590.51 s, sys
43.75 s, max RSS 3,377,608 KiB, `logs/build.time`). Identity:
`bundle=e5f1b1a47881cd9058789906681a710438dbf5dc1fa9e9e6a061e1032f450e0c`,
`source_sha256=ddadf9bf0ae220ba39dbe6655ed8a56b863f4b746f66b5928ab56f7bab8e9137`,
binary SHA-256 `32e90d2bce3ae4296f416ed860f1e828c6acc06d6a57e6b534adedee71fb38dc`,
git `a7ea8c13…-dirty`; guard `DEFAULT_FAST_STACK_GUARD_PASS gates=5 …`.

| gate | result |
|---|---|
| 100 MB ordinary default full (`taskset 0-63`, fresh scratch, load 151→157) | **`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`**, 91,598,584 B — exact; wall 26.48 s, CPU 1127%, maxRSS 3,215,872 KiB |
| 1 GB ordinary default full (`taskset 0-63`, fresh scratch, load 156→165) | **`5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`**, 846,903,896 B — exact; wall 135.44 s, CPU 3131%, maxRSS 41,212,492 KiB |
| 10 GB plan d126 (compact pf-10gb columns, 64 groups/32 workers, taskset 0-31, load 156→171) | **`d126dae1b9431c369a5151df461166f6048f380df94ee7ca686402015d5e6d5e`** — exact; wall 149.23 s, CPU 2175%, maxRSS 25,058,148 KiB |
| 10 GB plan a25 (compact pf-10gb columns, 512 groups/256 workers, taskset 0-255, load 168→313) | **`a25d7b66de28f100faea8f56d4de5f35128f4c4ca4f354732f99e2a812c750dd`** — exact; wall 159.60 s, CPU 9642%, maxRSS 23,828,196 KiB |
| compact columns 100 MB | `parse.u64` `3df1eb19…`, `typemeta` `883a2394…`, `inverse` `c39cba9b…`, `vocab` `4c1799b5…` — equal W60/W64/W75 |
| compact columns 1 GB | `parse.u64` `6d4b3e6e…`, `typemeta` `5263070b…`, `inverse` `3fef67bd…`, `vocab` `12ed89a2…` — equal W60/W64/W75 |
| compact columns 10 GB | `parse.u64` `99a67029…`, `typemeta` `17781cbf…`, `inverse` `861d6002…`, `vocab` `1d372751…` — equal W60/W75 |
| `raw_rank_view64_scatter.py` | PASS exhaustive permutations/fixtures across workers + **11 refusals** (6 existing + 5 new typemeta census) |
| `pfp_parse.py` | PASS (incl. `root_workers=min(workers,8)` assertion and 16-worker exact tape/typemeta) |
| `pfp_lift.py`, `pfp_hash_split.py`, `pfp_vocab_buckets.py`, `pfp_rows.py`, `pfp_row_funnel.py`, `pfp_direct_summary_seam.py`, `raw_rank_view64_test.py` | PASS (`logs/tests_stage.log`) |
| `build_pfp.py`, `build_pfp_resume.py`, `default_fast_stack_guard.py` | PASS |

No 10 GB full product or 100 GB run was launched. 10 GB plan/prep runs above
are the allowed plan-only/column evidence.

## 5. Directional 100 GB projections (not run)

* **View census:** W69 serial 100 GB `census_s=38.830098 s` (k=2,062,573,925;
  typemeta 18.56 GB, vocab offsets 16.50 GB; W57 34.66 s). Measured ratios at
  10 GB are 0.133x (paired 32w), 0.167x (d126 32w) and 0.069x (a25 256w).
  Applying a conservative 6–14x parallel speedup across the 8.8x larger ID
  space gives **~3–8 s** (2.8–8 s, 0.07–0.21x of 38.83 s; saving ~31–36 s).
  That puts it below/alongside W75's projected 100 GB dictionary root census
  (~8–15 s), so the View census no longer dominates root census. View total at
  100 GB (W69 198.95 s) projects ~163–168 s; Route build `view_s` (203.82 s)
  ~168–173 s.
* **Parse root:** W69 100 GB `root_s=178.260185 s` at 32 workers vs W57
  60.78–62.26 s at 4 workers. 10 GB paired cap-8 ratio is 0.282x (32-CPU mask)
  to 0.343x (64-CPU mask). Projected 100 GB root is **~50–75 s** (saving
  ~103–128 s of parse), bringing parse columns from W69 556 s to **~430–455 s**
  (0.39–0.41x W57 1,108 s) and prep from 3,704 s to **~3,576–3,601 s**.
* **Combined:** save ~135–165 s of W69's 13,517 s full pipeline
  (13,350–13,380 s; ~1%). This lane is build efficiency, not a one-day claim:
  the W69 floor remains dominated by Wires+Run 5,752 s, lift 1,348 s, Route
  2,124 s and assembly 1,394 s. Projections are directional; no 100 GB run.

## 6. Tests added/updated and refusals

* `xsa/tests/raw_rank_view64_scatter_test.cpp` + `.py`: five new corrupt
  typemeta fixtures proving the parallel census reports the same serial cause
  (`PFP typemeta extent` for zero/overflowing widths/frequencies, `nonunique
  terminal phrase`, `vocab stride/overlap`, `PFP dictionary census`), while the
  existing exhaustive valid fixtures (m=4 all permutations, repeated-unit masks,
  wide fixture, 1..16 workers, anonymous and file-backed scratch) prove exact
  `pos`/`psi`/`ordinal`/`lcp`/`head`/`after_head`/word parity.
* `xsa/tests/pfp_parse.py`: asserts `root_workers=min(workers,8)` on the
  `PFP_PARSE` line; its exact tape/typemeta/histogram checks run at workers
  1,2,4,16 (16 exercises 8 root lanes) and include the seam fixture.
* No refusal message, column layout, wire format or exit code changed.

## 7. Residual risks / blockers

1. **No 100 GB run.** All 100 GB numbers are projections anchored to paired
   100 MB/1 GB/10 GB measurements and W69/W75 receipts; 10 GB full product was
   not run (plan/prep only).
2. **Shared host.** W76's full 100 GB default run, W81's release build and token-lane
   `stream-context` processes were active throughout (load 150–470; per-row logs record before/after). Timings are
   paired contended observations, not quiet-window headlines; hashes, plans and
   column bytes are deterministic and exact.
3. **View census extra pass.** Frequencies are read twice (validation + head
   placement) to keep O(`team`) memory; at 100 GB that is 8.25 GB extra
   parallel page-cache reads versus O(`k`) saved memory. Head bitmap writes are
   now parallel into a file-backed 39.8 MB (10 GB) / 398 MB (100 GB) scratch
   extent; only 40 MB was exercised at 10 GB.
4. **Refusal path.** Any corrupt typemeta resolves in lexical ID order after the
   join with at most one failing chunk rescanned serially; the 5 new refusal
   fixtures cover each cause. Unknown-corruption cases that trigger several
   failures still pick the earliest ID/priority, matching serial code.
5. **Parse root cap is fixed at 8.** The 6–12 basin is broad on 10 GB XFS, but a
   different scratch filesystem or a quieter host could prefer a different
   fixed width; no adaptive flag was added (task constraint). `root_workers=`
   exposes the actual width. The code path is `min(workers,8)` so existing
   `-j <= 8` calls are unchanged.
6. **Prefault rejected.** `MADV_POPULATE_WRITE` at 10 GB costs 10.6–18.5 s
   single-thread (12.7 GB), versus 3–7 s capped scatter; keeping it out avoids
   doubling the root phase. This was measured on XFS `/mnt/nvme1n1`; tmpfs or
   another filesystem was not substituted (production scratch is XFS).
7. **Other parse/View phases unchanged.** `scan_s`, `radix_s`, `gather_s`,
   `name_s`, View scatter/plcp/rmq keep their full teams; W76/W81 lanes own the
   remaining build-efficiency seams. One-day wall remains blocked.

## 8. Reproduce

```
# ordinary default release build (identity in identity/)
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w80-target-default \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
# exact pins (fresh scratch, taskset -c 0-63)
xsa build RAW100 --docs-map MAP100 -T SCRATCH -o INDEX  # ee8d83b1… / 91598584
xsa build RAW1G  --docs-map MAP1G  -T SCRATCH -o INDEX  # 5aa10bac… / 846903896
# 10 GB plan pins (see logs/plan10g_*.time for exact argv)
# tests
python3 -B xsa/tests/raw_rank_view64_scatter.py
python3 -B xsa/tests/pfp_parse.py $BUNDLE/pfp_parse $BUNDLE/stream_rank
python3 -B xsa/tests/default_fast_stack_guard.py
```

`metrics/summary.json` records structured metrics; `metrics/view_pair.tsv`,
`metrics/parse_pair_0-31.tsv`, `metrics/parse_pair_0-63.tsv` are the paired
benches; `logs/` holds build, full-pin, plan, diag, root microbench and test
logs. Scratch artifacts remain under `/mnt/nvme1n1/erikg/w80/`
(`full100m`, `full1g`, `final_plan10g_d126`, `final_plan10g_a25`, `cols*`,
`parse/10g_dump/occ.ends`); `w75`/`w60` scratch trees were only read/hardlinked,
not modified.
