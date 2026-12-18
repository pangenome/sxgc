# W26: fresh 100 GB plan-only 1 GiB paged/lookahead arm and updated working-disk/occupancy evidence

Base: main `e1d3476595aaa79932940c2df393394300d94bab` (contains W20/W21/W22/W24
merges and W23 docs). Isolated worktree only; **no production code changes**;
receipt commit only; no push/merge; no Emender/Tier-2/Architecture-B edits; no
accepted M5 artifact was overwritten or deleted.

This lane closes the W23 100 GB plan-only gap: W23 ran the paged/lookahead arm
at **4 GiB/lane** (`d998af3e...`) and could not compare against M5 because M5
used **1 GiB/lane**. W26 ran a fresh 100 GB plan-only ladder at **1 GiB/lane**
and reproduced the M5 plan **byte-for-byte**:

```
W26 plan:  50390 B, 514 lines, SHA-256 dfdc4285e1a160d4c976919d17fbb304118ea9dd0d62ea2b6db35e676d50b1c8
M5 plan :  50390 B, 514 lines, SHA-256 dfdc4285e1a160d4c976919d17fbb304118ea9dd0d62ea2b6db35e676d50b1c8
cmp_rc=0; byte-identical line sequence (0 differing lines)
```

No full 100 GB product build was launched (the plan arm finished in 2:14:07;
per the task it was not extended to a full build). The lane also records an
updated, explicitly labelled measured-vs-projected 100 GB and 1.31 TB Pile
working-disk and one-day estimate (`capacity-estimate.md`,
`capacity-estimate.json`, `capacity-estimate.tsv`).

## 1. Gates and identity

Fresh gated build from clean `git=e1d3476595aaa79932940c2df393394300d94bab`
(`dirty=false`), target dir `/tmp/w26-target-gated`, with all four private
compile gates:

```
XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1 XSA_BUILD_PARALLEL_ROUTE_REFINE=1
XSA_BUILD_COMPRESSED_CHI_CHUNKS=1 XSA_BUILD_PAGED_ROUTE_DIRECTORY=1
cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

Verified flags:

- `xsa/build_tools.py:96-107` maps `XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1` ->
  `-DONE_EXPANSION_PROTOTYPE`, `XSA_BUILD_PARALLEL_ROUTE_REFINE=1` ->
  `-DPFP_PARALLEL_ROUTE_REFINE`, `XSA_BUILD_COMPRESSED_CHI_CHUNKS=1` ->
  `-DPFP_COMPRESSED_CHI_CHUNKS`, and `XSA_BUILD_PAGED_ROUTE_DIRECTORY=1` ->
  `-DPFP_PAGED_ROUTE_DIRECTORY`.
- W24 construction-time paging is behind the **same** paged compile gate
  `XSA_BUILD_PAGED_ROUTE_DIRECTORY=1` (no extra compile flag). Its runtime
  controls (`PFP_ROUTE_CONSTRUCTION_PAGES` default 8,
  `PFP_ROUTE_CONSTRUCTION_CREDIT`, `PFP_ROUTE_CONSTRUCTION_WORK_CREDIT`,
  `PFP_ROUTE_CONSTRUCTION_FRONTIER` default 1024 frames) are defaults.
- Construction paging is **not applicable** to this arm: `finite_route64.hpp`
  enters construction paging only when `paged_route_directory_enabled()` and
  `!parallel_route_refine_enabled()`. W26 exports
  `PFP_PARALLEL_ROUTE_REFINE=1`, so the parallel/lookahead refinement path is
  taken and construction paging falls back to the flat path. The logs confirm
  **0** `PFP_ROUTE_CONSTRUCTION` lines and **0** `construction_window` fields
  (`logs/stages.stderr`). W24's measured construction numbers are therefore
  cited in section 4, not claimed as active here.

Identity (`identity/`): gated bundle (SHA-256 of installed `MANIFEST.sha256`)
`7a4ae1af759d3091b16a8135fbdcafe486ee2abf5483ff44abc7bd427745f252`,
`source_sha256=f36904b6b7b364db087193c09b743d7eab159c76d380749c5ac13c2b430e42da`,
`xsa` binary SHA-256
`f828f12a122655b841ad51c55047a7f0f849c6696f6e57f327789f6ead58aa0c`.
`identity/bundle-verify-gated.txt` recomputed all 49 manifest file entries
(50 artifacts including the manifest): **0 mismatches**. Build time 4:00.55
wall, max RSS 3,206,528 KiB.

## 2. Arm command, inputs and host context

`logs/command.sh`:

```
export PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_ROUTE_POOL=64 PFP_PAGED_ROUTE_DIRECTORY=1
exec python3 -B gates/pfp_plan_ladder.py \
  --xsa /tmp/w26-target-gated/release/xsa \
  --raw /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  --columns /mnt/nvme2n1/erikg/m5-100g/columns \
  --outdir /mnt/nvme1n1/erikg/w26/plan100g-1g \
  --label plan100g-paged --groups 512 --workers 64 --lanes 64 \
  --target 100000000 --grants 1G --cpus 0-63 --sample 15
```

Inputs (journal identity; unchanged from W23/M5):

- raw `/mnt/nvme2n1/erikg/pile-head100.txt`: 100,000,000,000 B,
  `de79fe96057b604a71513770111f246ab0e936d3cf56415bcc5a43bba60bbbfd`.
- map `/mnt/nvme2n1/erikg/pilemap100`: seps.bin 66,494,092 B,
  `daab7cf7ab5772b3ef56ca32fe6428a8df5759ec962069aefb8325cda283f4d4`.
- columns `/mnt/nvme2n1/erikg/m5-100g/columns`: parse.u64 25,450,675,904 B
  `d122a5db...`, inverse 25,450,675,904 B `796e3cb2...`, phrases.ref
  49,501,774,200 B `eb302b35...`, vocab 117,967,420,633 B `64bfd881...`,
  histogram 2,048 B `d8bd9ad3...`.

Geometry: groups 512, workers 64, lanes 64, target 100,000,000, grant
1,073,741,824, cap 1,073,741,824, pinned `taskset -c 0-63`. Fresh outdir and
work under `/mnt/nvme1n1/erikg/w26/plan100g-1g`; accepted M5 artifacts were
read-only references (`logs/m5-reference.txt`).

Host/concurrency: run UTC 2026-12-18T00:08:21Z -> 02:23:30Z. A separate W25
10 GB plan ladder (1 GiB + 4 GiB, CPUs 64-127) was running at W26 start
(`logs/concurrent-start.txt`) and not at W26 end (`logs/concurrent-end.txt`);
shared host load start `43.06 38.81 41.55`, end `21.97 29.64 31.21`, sampled
load1 peak `101.85` (`logs/samples.tsv`). Timings are therefore shared-host
observations, not a controlled comparison.

## 3. Arm result and measurements

`rc=0`; `journal.format=xsa-range-fragment-v4`, `state=plan`, `ranges=512`,
`tail_contract=xsa-range-tail-v2`, `writer_mode=chi-only`, `plan.sha256`
identical to M5. One `RANGE_FRAG_ROUTE_BUILD builds=1` line; zero
`PFP_ROUTE_PARALLEL_FALLBACK`, `PFP_ROUTE_REFINE_REFUSED` or
`PFP_ROUTE_DIRECTORY_REFUSED` lines.

| quantity | measured W26 value |
|---|---:|
| GNU time elapsed | **2:14:07 (8,047 s)**; ladder wall 8,047.99 s |
| helper session wall / helper exit wall | 7,828.70 s / 8,047.98 s (pre-helper ~219.3 s) |
| CPU | user 184,811.82 s + sys 16,643.26 s = **201,455.08 CPU-s** |
| average cores (2503% CPU) | **25.03** |
| max RSS (`/usr/bin/time`) | **213,919,672 KiB (204.01 GiB)** |
| sampled Pss_Anon / Pss_File / Rss / VmHWM | 852,852 / 213,410,534 / 214,075,028 / 214,049,404 KiB |
| sampled range_fragment RSS peak | 214,011,084 KiB |
| minor / major faults | 2,949,158,692 / 14,142,527 |
| FS inputs / outputs (512 B blocks) | 138,185,688 / 1,065,652,840 |
| View phases total | 190.324 s (census 29.533, scatter 42.429, plcp 112.977, rmq 4.862) |
| View scratch peak | 74,363,693,677 B (unlinked file-backed; identical to W23 4G) |
| Route build | builds=1 wall **7,720.537 s**, CPU 198,240.671 s, maxrss 213,919,672 KiB |
| Route phases | view 195.709 s, route 7,519.496 s; root_census 31.579, root_plan 1.396, root_encode 326.378, refine 7,155.043 (decode 3,201.734, encode 3,947.899, space 3.046) |
| refine counters | parents 3,053, steps 14,399, splits 3,053, unary 0, keep 0 |
| radix | w=**619**, depth_passes=**618**, buckets 319,863, max_bucket 13,675,619, dictionary 2,062,573,925 |
| final bands | **12,372** (ranges 512, requested 512, target 100,000,000) |
| refined_offsets / root_offsets | **192,390,850,170** / 84,966,237,833 |
| census_bytes / posting read | 615,677,256,261 / 386,468,624,272 |
| posting extent = posting peak | **166,727,927,280 B** (`posting_ram=0`, unlinked file-backed) |
| slots preliminary / final | 18,243,776 / **18,191,360** (capacity target 13,682,832) |
| lane budget | arena 873,185,280 + marks_window 147,842,560 + fixed 43,610,680 + margin 8,388,608 + tile 714,480 = 1,073,741,608 <= grant 1,073,741,824 |
| plan phase | `RANGE_FRAG_PLAN_PHASES` 55.659 s, edge_peeks 511, parallel_workers 64, max_in_flight 64 |
| session wall | 7,780.276 s |
| work retained (`du -sb`) | 74,456 B (~0.074 MB; `work_du_mb=0.082`) |
| free `/mnt/nvme1n1` before / after | 8,210,848,063,488 / 8,211,307,401,216 B (min sampled 8,044,489,785,344 B) |
| free `/mnt/nvme2n1` before / after | 5,248,446,078,976 / 5,255,945,068,544 B (min sampled 5,180,189,126,656 B) |

Free-space note: retained work is 74 kB; the ~166.10 GB minimum free-space drop
on `/mnt/nvme1n1` matches the live unlinked posting extent (166.73 GB), which
is released at helper exit. The `/mnt/nvme2n1` free delta is other host jobs
(W26 wrote nothing there). Therefore before/after free-space deltas are not
attributable to this arm alone.

### Lookahead, parallel, paged directory, bounded floor, construction

- Lookahead: `PFP_ROUTE_LOOKAHEAD mode=first_divergence L=128 generations=3
  bin_cap=513 parents=2137 passes=2137 stops=554 open_windows=2
  gen_fallbacks=399 digit_fallbacks=1581 extra_decodes=554 max_children=257
  look_bytes=920576`.
- Parallel: `PFP_ROUTE_PARALLEL mode=lookahead team=64 pool=64
  credit_budget_min=972641584 credit_configured=980769560 credit_peak=21973504
  waves=377 max_wave=897 window=8 windows=707 max_window=8
  extent_reserve_peak=5017807112 extent_credit=0 splits=3053 jobs=195392
  log_events=64 fallback=0`.
- W21/W22 paged directory publish: `version=1 magic=XRPAGED1 bands=12372
  team=64 page_bands=64 pages=194 page_bytes=331776 file_bytes=64368640
  flat_band_bytes=593856 flat_layout_bytes=63344640 flat_metadata_bytes=63938496
  cache_pages=8 credit_bytes=2654208 plan_cache_jobs=4096 fd_used=1 fd_peak=2
  digest=80d9053560aa03f1 lexical_order=1 publish_s=0.854029
  released_bytes=63938496`.
- Final: `lookups=38649 page_hits=37872 page_loads=777 evictions=769
  page_read_bytes=257789952 max_cached_pages=8 pinned_peak_bytes=2654208
  verify_pages=0 plan_builds=1 plan_adopts=0 plan_jobs=12372
  plan_resident_bytes=0 plan_from_bands=1 digest=80d9053560aa03f1`.
  Plan-only has no LaneEngine, so `plan_adopts=0` as in W21.
- `RANGE_NATIVE_SHARED_PLAN mode=immutable source=fit_only_bands jobs=12372
  resident_bytes=0 plan_cache_jobs=4096 plan_cache_credit=294912
  plan_tail_credit=72 plan_tail_bytes=0 slots=18191360 publishes=1`.
- Bounded emit floor: `PFP_ROWS_FLOOR phase=emit ... bands=0 layouts=0 ...
  bounded_capacity=1 directory_window_bytes=2654208
  shared_plan_cache_bytes=294912 shared_plan_tail_bytes=72`. Peak transient
  Route floor line was `anonymous_bytes=101,371,824` at 951,648-band refinement
  vectors, consistent with the stocktake's ~98.66 MB 100 GB partial snapshot.
- **Construction**: 0 `PFP_ROUTE_CONSTRUCTION` lines; not active under
  parallel runtime. W24 measured at 10 GB 1 GiB: flat final metadata 6,444,496
  B, window 2,654,208 B, working 2,265,136 B, bounded floor 5,204,224 B, route
  floor 13,971,888 -> 5,239,424 B (-8,732,464 B, 62.5%). W24 sizing at 12,420
  bands: flat 64,186,560 B, output pages 195, extent 70,008,832 B; at Pile
  sensitivity 162,696 bands: flat 840,812,928 B, extent 849,018,880 B. W26's
  measured 12,372-band W21 directory file is 64,368,640 B (which matches the
  W24 geometry formula `4096 + ceil(bands/64)*331776`).

## 4. Updated working-disk / occupancy evidence

Full tables, formulas and measured-vs-projected labels are in
`capacity-estimate.md`; machine-readable outputs are `capacity-estimate.json`
and `capacity-estimate.tsv` (regenerated by
`scripts/capacity_estimate.py`). Summary:

- **100 GB updated live total (projected)**: **633.1-656.0 GB** including
  output; **563.9-578.2 GB** excluding output, versus the **measured M5 helper
  subtotal 799.754 GB**. At the high end that is **221.5 GB less** than M5,
  driven by chi chunks (29.2-32.3 GB vs 193.483 GB raw), zero writer groups
  (W23 chi-only vs 54.651 GB), tails 4.25-6.93 GB (m15 once vs 22.770 GB
  legacy), and compact carries (0.033 GB projected vs 2.541 GB legacy).
  Fixed measured terms remain: input columns 218.371 GB, View 74.364 GB,
  postings 166.767 GB (measured W26 166.728 GB), output 69.147-77.805 GB.
- **1.31 TB Pile updated total (projected)**: **8.51-8.81 TB** including output
  (7.60-7.79 TB excluding output), against a proposed helper target <=8.5 TB and
  hard preflight envelope <=9 TB. Fixed inputs + View + postings alone are
  **6.225 TB** (stocktake Pile sensitivity). Measured free space at W26 start
  was **8.211 TB on nvme1n1** and **5.248 TB on nvme2n1**; a single nvme1n1
  volume cannot hold the projected total, and a >=15% free-volume reserve makes
  single-volume launch impossible without cleanup or multi-volume placement.
- **Disk/capacity blockers**: (1) W19 cumulative repair cap 1,048,576: M5
  measured 88,612 max prefix repairs at 100 GB, linear Pile ~1.16M > cap, so
  compact-load would refuse without an approved cap policy; (2) W24
  construction paging is not wired into the parallel/lookahead refinement path
  and W26 measured the flat 101.37 MB Route floor at 12,372 bands; (3) no full
  100 GB or Pile run with all gates exists, so chi/fragments/tails/output
  ratios remain 10 GB/1 GB measured extrapolations (chi 9.655 bits/witness at
  10 GB vs 10.414 at 1 GB; stocktake EF 38.4 GB / 45-55 GB budget remains the
  conservative sensitivity).
- **One-day wall math status**: Pile one-day (86,400 s) requires 15.14M input
  positions/s end-to-end, i.e. a 6,606 s 100 GB-equivalent budget. Measured M5
  100 GB full run is 20,983 s = **3.18x** budget (helper 19,182.51 s = 2.90x;
  Route 8,555.62 s = 1.30x). W23 10 GB combined linear at 100 GB is 26,103 s =
  **3.95x** budget. W26 100 GB 1 GiB **plan-only** is **8,048 s = 1.22x the
  entire one-day budget** (Route only 7,720.5 s = 1.17x) before Wires, replay,
  assembly or output. Updated gates reduce disk/IO/RSS but provide no measured
  one-day speedup (W23 combined 10 GB was +16.6% wall vs W17 gated arm 2,
  contended). **One-day Pile remains blocked by wall/CPU, not just disk.**

## 5. Validation and reproduce

Checks performed (commands in `commands.txt`):

- `scripts/check_plan.py`: W26 plan SHA equals expected M5 SHA; line sequence
  byte-identical; `diffs/plan-diff-vs-m5.txt` records exact parity and
  `diffs/plan-cmp.txt` records external `cmp_rc=0` against
  `/mnt/nvme1n1/erikg/m5/100g-w64-L64/evidence/range-plan.txt` (50,390 B,
  `dfdc4285...`), which was not modified.
- `scripts/build_metrics.py`: parses `arm-result.json`, GNU time,
  `stages.stderr`, `journal.json` and host samples into `metrics/metrics.json`
  and `metrics/metrics.tsv`.
- `scripts/capacity_estimate.py`: recomputes all ratio/projection/one-day
  figures from `capacity-inputs.json` and W26 `metrics.json`; output matches
  the tables in `capacity-estimate.md`.
- Log assertions: rc=0; one Route build; 0 parallel/refine/directory refusals;
  0 construction lines; 44 `PFP_ROWS_FLOOR phase=route` lines; journal test
  `state=plan`, `ranges=512`, `plan.sha256=dfdc4285...`; work retained 74,456 B.

Reproduce the metric/capacity/diff artifacts from the retained raw arm logs:

```
python3 scripts/check_plan.py \
  --plan /mnt/nvme1n1/erikg/w26/plan100g-1g/plan100g-paged-g1G/work/range-fragment/range-plan.txt \
  --outdir diffs
python3 scripts/build_metrics.py \
  --arm /mnt/nvme1n1/erikg/w26/plan100g-1g/plan100g-paged-g1G \
  --logs logs --outdir metrics
python3 scripts/capacity_estimate.py
```

## 6. Files

- `README.md`, `commands.txt`, `capacity-inputs.json`, `capacity-estimate.md`,
  `capacity-estimate.json`, `capacity-estimate.tsv`.
- `identity/`: xsa version JSON/txt, binary sha256, build log/time, bundle
  verification (49 entries, 0 mismatches), host.
- `logs/`: command.sh, arm time/result/command stderr, stages.stderr/stdout,
  journal.json, range-plan.txt, outdir result/metrics.tsv, load/free/
  concurrent/start/end logs, 134-row `samples.tsv`, work du, M5 reference.
- `diffs/`: `plan-sha256.txt`, `plan-diff-vs-m5.txt`, `plan-cmp.txt`.
- `metrics/`: `metrics.json`, `metrics.tsv`.
- `scripts/`: `check_plan.py`, `build_metrics.py`, `capacity_estimate.py`.

## 7. Remaining gaps / blockers

1. **No full gated 100 GB product build** (plan parity only). Actual chi chunk,
   fragment, tail, output and assembly disk at 100 GB with all four gates remain
   projections from W23 10 GB / W15-W18 1 GB.
2. **Construction paging not wired to parallel/lookahead.** W24 is compiled via
   the same paged gate but bypassed when `PFP_PARALLEL_ROUTE_REFINE=1`; W26
   measured the flat ~101 MB Route floor. Wiring the paged construction store
   into the parallel frontier is needed to realize W24's 4.92 MB bound at this
   geometry.
3. **Pile repair cap and one-day wall.** Repair cap 1,048,576 is below linear
   Pile history (~1.16M at M5 density); one-day Pile needs >3x wall/CPU
   reduction at 100 GB equivalence, and even the plan-only 1 GiB arm is 1.22x
   the entire one-day budget.
4. **Shared-host timings.** W25 overlapped at start and host load1 peaked at
   101.85; W26 wall/CPU/RSS are observed values, not a controlled speedup
   comparison. Plan bytes/SHA and counters are deterministic.
