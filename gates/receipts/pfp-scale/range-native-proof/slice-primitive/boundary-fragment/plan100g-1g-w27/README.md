# W31: fresh 100 GB 1 GiB plan-only arm with W27 Route work reduction + W25 paged construction, and updated one-day math

Base: main `213148842108320a137f0102f9ccb5607a642cda` (contains W25, W26, W27,
W28 and the W29-W31 lane note). Isolated worktree only; **no production code
edits**; receipt commit only; no push/merge; no Emender/Tier-2/Architecture-B
edits; no accepted M5/W26 artifact was overwritten or deleted.

This lane reruns the accepted W26 100 GB 1 GiB plan-only arm on current main
with the W27 Route work reduction and the W25 construction-time paged Route
metadata active in the parallel/lookahead path, and updates the 100 GB / 1.31 TB
Pile working-disk and one-day wall math. It reproduces the accepted M5 plan
**byte-for-byte**:

```
W31 plan:  50390 B, 514 lines, SHA-256 dfdc4285e1a160d4c976919d17fbb304118ea9dd0d62ea2b6db35e676d50b1c8
M5 plan :  50390 B, 514 lines, SHA-256 dfdc4285e1a160d4c976919d17fbb304118ea9dd0d62ea2b6db35e676d50b1c8
cmp_rc=0; byte-identical line sequence (0 differing lines)
```

No full 100 GB product build was started (the plan arm finished in 51:36.70;
per the task it was not extended to a full build without explicit supervision).
The arm wall was **3,096.71 s** (W26 8,047.99 s; 2.60x), with **Route
2,747.58 s** (W26 7,720.54 s; 2.81x) and **refine 2,007.99 s** (W26 7,155.04 s;
3.56x). The W27+W25 Route plan time reduction is therefore material under the
recorded shared-host conditions (section 5).

## 1. Gates and identity

Fresh gated build from clean `git=213148842108320a137f0102f9ccb5607a642cda`
(`dirty=false`), target dir `/tmp/w31-target-gated`, with all four private
compile gates:

```
XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1 XSA_BUILD_PARALLEL_ROUTE_REFINE=1
XSA_BUILD_COMPRESSED_CHI_CHUNKS=1 XSA_BUILD_PAGED_ROUTE_DIRECTORY=1
cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

`xsa/build_tools.py` maps the four gates to `-DONE_EXPANSION_PROTOTYPE`,
`-DPFP_PARALLEL_ROUTE_REFINE`, `-DPFP_COMPRESSED_CHI_CHUNKS` and
`-DPFP_PAGED_ROUTE_DIRECTORY`. W25 construction paging is behind the same
`-DPFP_PAGED_ROUTE_DIRECTORY` gate and is active at runtime in the
parallel/lookahead path with `PFP_PAGED_ROUTE_DIRECTORY=1
PFP_PARALLEL_ROUTE_REFINE=1`; the logs confirm one `PFP_ROUTE_CONSTRUCTION
phase=final mode=wave` line and 486 of 487 Route floor lines carrying
`construction_window=2654208 construction_working=12109056`.

Identity (`identity/`): binary SHA-256
`037b5e2afae3e82946e9ae2771470a50315877aead2157083f583a4b223a8b37`,
`source_sha256=fcebb2a5a6466c4eca83ad4030b0a90255a7fe82ca7cbb1715cf5b263a572c34`,
bundle `dc4f17a382b39396a53923e983c536b008c76802ba9bb22c47b6f4508875bf25`.
`identity/bundle-verify-gated.txt` (build output bundle) and
`identity/bundle-verify-installed-gated.txt` (cache-installed bundle) each
recomputed 49 manifest entries with **0 mismatches**. Build time 4:10.09 wall,
user 399.50 s, sys 35.22 s, max RSS 3,190,688 KiB.

## 2. Arm command, inputs and host context

`logs/command.sh`:

```
export PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_ROUTE_POOL=64 PFP_PAGED_ROUTE_DIRECTORY=1
exec python3 -B gates/pfp_plan_ladder.py \
  --xsa /tmp/w31-target-gated/release/xsa \
  --raw /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  --columns /mnt/nvme2n1/erikg/m5-100g/columns \
  --outdir /mnt/nvme1n1/erikg/w31/plan100g-1g \
  --label plan100g-w27paged --groups 512 --workers 64 --lanes 64 \
  --target 100000000 --grants 1G --cpus 0-63 --sample 15
```

Inputs (journal identity; unchanged from W23/M5/W26):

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
work under `/mnt/nvme1n1/erikg/w31/plan100g-1g`; accepted M5 artifacts were
read-only references (`logs/m5-reference.txt`).

Host/concurrency: run UTC 2026-12-18T05:15:45Z -> 06:10:55Z. Load at start
`7.84 8.36 9.12`, at end `41.42 51.43 52.86` (helper exit) and `7.04 29.30 43.79`
(post-arm), sampled load1 peak `71.62` (`logs/samples.tsv`, 55 samples, 60 s).
The load average includes this arm's own 64 threads; external concurrent work
was other pi/subagent sessions, a W30 shape-radix lab compile/test sequence and
a short `/tmp/dbg_prefix` process at end, **not** another 64-lane range build.
W26 by contrast started with a separate W25 10 GB plan ladder on CPUs 64-127
(load start `43.06 38.81 41.55`, sampled peak `101.85`) and ended at
`21.97 29.64 31.21`. Timings are therefore shared-host observations under
different recorded loads, not a controlled speedup measurement.

## 3. Arm result and measurements

`rc=0`; `journal.format=xsa-range-fragment-v4`, `state=plan`, `ranges=512`,
`tail_contract=xsa-range-tail-v2`, `writer_mode=chi-only`, `plan.sha256`
identical to M5. One `RANGE_FRAG_ROUTE_BUILD builds=1` line; zero
`PFP_ROUTE_PARALLEL_FALLBACK`, `PFP_ROUTE_REFINE_REFUSED`,
`PFP_ROUTE_DIRECTORY_REFUSED`, `PFP_ROUTE_CONSTRUCTION_REFUSED` or
`PFP_ROUTE_LOOKAHEAD_REFUSED` lines.

| quantity | measured W31 value |
|---|---:|
| GNU time elapsed | **51:36.70 (3,096.7 s)**; ladder wall 3,096.71 s |
| helper session wall / helper exit wall | 2,868.09 s / 3,096.70 s (pre-helper ~228.6 s) |
| CPU | user 70,544.39 s + sys 20,331.13 s = **90,875.52 CPU-s** |
| average cores | **29.35** |
| max RSS (`/usr/bin/time`) | **213,753,456 KiB (203.82 GiB)** |
| sampled Pss_Anon / Pss_File / Rss / VmHWM | 852,852 / 213,044,611 / 213,901,840 / 213,871,212 KiB |
| sampled range_fragment RSS peak | 213,865,012 KiB |
| Route phase pss_anon / pss_file KiB | 165,992 / 171,079,947 |
| minor / major faults | 858,429,166 / 19,911,379 |
| FS inputs / outputs (512 B blocks) | 251,417,064 / 1,077,684,624 |
| View phases total | 184.244 s (census 31.034, scatter 40.364, plcp 109.239, rmq 2.878) |
| View scratch peak | 74,363,693,677 B (unlinked file-backed; identical to W23/W26) |
| Route build | builds=1 wall **2,747.583 s**, CPU 87,365.755 s, maxrss 213,753,456 KiB |
| Route phases | view 189.000 s, route 2,558.408 s; root_census 32.069, root_plan 0.078, root_encode 513.742, refine 2,007.985 (decode 1,054.798, encode 935.682, space 3.162) |
| refine counters | parents 3,053, steps 14,399, splits 3,053, unary 0, keep 0 |
| radix | w=**619**, depth_passes=**618**, buckets 319,863, max_bucket 13,675,619, dictionary 2,062,573,925 |
| final bands | **12,372** (ranges 512, requested 512, target 100,000,000) |
| refined_offsets / root_offsets | **192,390,850,170** / 84,966,237,833 |
| census_bytes / posting read | 615,677,256,261 / 386,468,624,272 |
| posting extent = posting peak | **166,727,913,296 B** (`posting_ram=0`, unlinked file-backed) |
| slots preliminary / final | 18,243,776 / **18,191,360** (capacity target 13,682,832; requested 100,000,000) |
| lane budget | arena 873,185,280 + marks_window 147,842,560 + fixed 43,610,680 + margin 8,388,608 + tile 714,480 = 1,073,741,608 <= grant 1,073,741,824 |
| plan phase | `RANGE_FRAG_PLAN_PHASES` 73.639 s, edge_peeks 511, parallel_workers 64, max_in_flight 64 |
| plan line | `RANGE_FRAG_PLAN n=100000000001 m=3181334488 jobs=12372 ranges=512 requested=512 target=100000000` |
| session wall | 2,823.791 s |
| work retained (`du -sb`) | 179,798 B (~0.18 MB; `work_du_mb=0.184`) |
| free `/mnt/nvme1n1` before / after (settled) | 8,210,284,060,672 / 8,210,283,483,136 B (min sampled 8,043,420,815,360 B) |
| free `/mnt/nvme2n1` before / after | 5,255,927,296,000 / 5,255,920,979,968 B (min sampled 5,180,809,207,808 B) |

Free-space note: the ~166.86 GB minimum free-space drop on `/mnt/nvme1n1`
matches the live unlinked posting extent (166.73 GB), which is released at
helper exit; the ladder's immediate post-exit `free_work_after` snapshot
(8,152,372,125,696 B) caught that unlinked extent still being reclaimed and is
not a retained artifact. By 06:08 free space settled to 8,210,283,483,136 B
(delta -0.58 MB from start, matching retained work 179,798 B plus logs). W31
wrote nothing to `/mnt/nvme2n1` (delta is other host jobs).

### Lookahead, parallel, W25 paged construction, W27 floor, directory

- **Lookahead**: `PFP_ROUTE_LOOKAHEAD mode=first_divergence L=128
  generations=3 bin_cap=513 parents=2137 passes=2137 stops=554 open_windows=2
  gen_fallbacks=399 digit_fallbacks=1581 extra_decodes=554 max_children=257
  look_bytes=920576` — every field identical to W26.
- **Parallel**: `PFP_ROUTE_PARALLEL mode=lookahead team=64 pool=64
  credit_budget_min=1058776400 credit_configured=1058776400
  credit_peak=152494080 waves=377 max_wave=897 window=8 windows=708
  max_window=8 extent_reserve_peak=5017807112 extent_credit=0 splits=3053
  jobs=195392 log_events=64 fallback=0`. Compared with W26: waves/max_wave/
  window/max_window/extent_reserve_peak/splits/jobs/log_events/fallback are
  identical; `windows` is 708 vs 707 (+1 window boundary), `credit_budget_min`
  rises by the construction floor reduction (972,641,584 -> 1,058,776,400,
  +86,134,816 B), and `credit_peak` rises 21,973,504 -> 152,494,080 B because
  W27's whole-window split-major encode batch is bounded only by the declared
  byte credit (1.058 GB), far below grant. No fallback.
- **W25 paged construction** (`PFP_ROUTE_CONSTRUCTION phase=final
  version=1 magic=XRCONS01 mode=wave`): bands_in=**1,566**, bands_out=**12,372**,
  team=64, page_bands=64, pages_in=**25**, pages_frontier=**16**,
  pages_out=**194**, page_bytes=331,776, payload_bytes=330,752,
  file_extent_bytes=**77,971,456**, touched_bytes=77,639,680, cache_pages=8,
  credit_bytes=2,654,208, window_credit_bytes=**2,654,208**,
  work_credit_bytes=**12,109,056**, work_required_bytes=12,109,056,
  frontier_reserved=1024, frontier_peak=**902**, wave_peak=902,
  lookups=**96,207**, page_hits=**94,873**, page_loads=**1,125**,
  evictions=**1,326**, page_read_bytes=373,248,000, page_write_bytes=191,434,752,
  pages_written=577, max_cached_pages=8, cached_peak_bytes=2,654,208,
  pinned_peak_bytes=0, fd_used=1 fd_peak=1,
  input_digest=e31822ef350fa806, output_digest=823f5c3f9525e837,
  order_digest=e1afc02c8ce21be7, bounded_floor_bytes=**15,048,144**,
  lexical_order=1.
- **Route floor (W27 work credit + W25 paged construction)**: 487 Route
  `PFP_ROWS_FLOOR` lines; the first root line is 8,114,800 B flat root metadata
  (bands=75,168 layouts=8,017,920), then 486 lines carry
  `construction_window=2654208 construction_working=12109056`. Maximum Route
  anonymous floor is **15,236,624 B**, versus W26's **101,371,824 B** (flat
  951,648-band refinement vectors) — **-86,135,200 B (-84.97%, 6.65x lower)**.
  The bounded emit floor is unchanged at 52,003,748 B (`bounded_capacity=1
  directory_window_bytes=2654208 shared_plan_cache_bytes=294912
  shared_plan_tail_bytes=72`).
- **Paged directory publish/final**: publish version=1 magic=XRPAGED1 bands=12372
  team=64 page_bands=64 pages=194 page_bytes=331776 file_bytes=64368640
  flat_band_bytes=593856 flat_layout_bytes=63344640 flat_metadata_bytes=63938496
  credit_bytes=2654208 plan_cache_jobs=4096 fd_used=1 fd_peak=2
  digest=e5f76391bf55e84e lexical_order=1 publish_s=0.308279
  released_bytes=63938496. Final: lookups=**38,649**, page_hits=**37,873**,
  page_loads=**776**, evictions=**768**, page_read_bytes=257,458,176,
  max_cached_pages=8 pinned_peak_bytes=2,654,208 verify_pages=0 plan_builds=1
  plan_adopts=0 (plan-only has no LaneEngine) plan_jobs=12,372
  plan_resident_bytes=0 plan_from_bands=1 digest=e5f76391bf55e84e.
  `RANGE_NATIVE_SHARED_PLAN mode=immutable source=fit_only_bands jobs=12372
  resident_bytes=0 plan_cache_jobs=4096 plan_cache_credit=294912
  plan_tail_credit=72 plan_tail_bytes=0 slots=18191360 publishes=1`.
- **Directory digest change**: W31's paged directory digest
  `e5f76391bf55e84e` differs from W26's `80d9053560aa03f1` even though bands,
  pages, file sizes, plan bytes and all logical counters match. A 100 MB
  diagnostic on the W31 binary (commands.txt) reproduced the pattern:
  paged-lookahead `a2a209472ef249d1` vs serial-paged `08ba15f46d4899b1`
  (matches W21's serial 100 MB digest), with identical plan `c2811632...`.
  This is the W25 paged-construction leaf/layout encoding, not a W27 or plan
  difference; W25's full-index parity showed unchanged lane output bytes, but
  the field-level directory difference vs W26 should be confirmed before any
  consumer depends on directory-byte identity.

## 4. W26 -> W31 honest comparison (shared host, recorded loads)

Full numeric comparison in `metrics/compare-w26-w31.tsv` / `.json`. Both arms
ran the same geometry/inputs/pins on main-derived 4-gate binaries.

| quantity | W26 | W31 | delta / ratio |
|---|---:|---:|---:|
| total wall (s) | 8,047.99 | **3,096.71** | -4,951.28 / **2.60x** |
| helper session wall (s) | 7,828.70 | 2,868.09 | -4,960.61 / 2.73x |
| Route wall (s) | 7,720.54 | **2,747.58** | -4,972.95 / **2.81x** |
| Route CPU (s) | 198,240.67 | 87,365.76 | -110,874.92 / 2.27x |
| Route avg cores | 25.68 | 31.80 | +6.12 (+24%) |
| total CPU (s) | 201,455.08 | 90,875.52 | -110,579.56 / 2.22x |
| avg cores | 25.03 | 29.35 | +4.31 |
| max RSS (KiB) | 213,919,672 | 213,753,456 | -166,216 |
| sampled Pss_File / Rss / VmHWM (KiB) | 213,410,534 / 214,075,028 / 214,049,404 | 213,044,611 / 213,901,840 / 213,871,212 | -365,923 / -173,188 / -178,192 |
| sampled range_fragment RSS peak (KiB) | 214,011,084 | 213,865,012 | -146,072 |
| sampled load1 peak | 101.85 | 71.62 | -30.23 |
| raw load start | 43.06 38.81 41.55 | 7.84 8.36 9.12 | different host context |
| raw load end | 21.97 29.64 31.21 | 41.42 51.43 52.86 | different host context |
| View (s) | 195.709 | 189.000 | -6.709 |
| Route phases route (s) | 7,519.496 | 2,558.408 | -4,961.088 / 2.94x |
| root_census (s) | 31.579 | 32.069 | +0.490 / 0.98x |
| root_plan (s) | 1.396 | 0.078 | -1.318 / 17.9x |
| root_encode (s) | 326.378 | 513.742 | **+187.365 / 0.64x slower** |
| refine (s) | 7,155.043 | **2,007.985** | -5,147.058 / **3.56x** |
| refine decode (s) | 3,201.734 | 1,054.798 | -2,146.935 / 3.04x |
| refine encode (s) | 3,947.899 | 935.682 | -3,012.216 / **4.22x** |
| plan phase (s) | 55.659 | 73.639 | +17.980 / 0.76x slower |
| Route floor max anon (B) | 101,371,824 | 15,236,624 | -86,135,200 / 6.65x lower |
| posting extent / peak (B) | 166,727,927,280 | 166,727,913,296 | -13,984 |
| slots prelim -> final | 18,243,776 -> 18,191,360 | 18,243,776 -> 18,191,360 | identical |
| final bands / w / passes | 12,372 / 619 / 618 | 12,372 / 619 / 618 | identical |
| refined/root offsets | 192,390,850,170 / 84,966,237,833 | same | identical |
| lookahead fields | parents 2137 passes 2137 stops 554 ... | same | identical |
| parallel windows / credit_peak (B) | 707 / 21,973,504 | 708 / 152,494,080 | +1 / +130,520,576 |
| directory lookups / loads / evictions | 38,649 / 777 / 769 | 38,649 / 776 / 768 | -1 load / -1 eviction |
| directory digest | 80d9053560aa03f1 | e5f76391bf55e84e | changed (section 3) |
| plan SHA / bytes | dfdc4285... / 50,390 | dfdc4285... / 50,390 | exact |

Honest reading:

- **W27+W25 materially reduce Route plan time**: Route wall 2.81x, refine 3.56x
  (decode 3.04x, encode 4.22x), total wall 2.60x. W27's span-batched decode,
  split-major/credit-bounded whole-window encode, hoisted scans and parallel
  witness sampling are the measurable drivers (encode alone saves 3,012 CPU-s
  wall-equivalent). W25 paged construction is active and cuts the anonymous
  Route floor 6.65x (-86.1 MB) and frees 86.1 MB of credit budget; it is not
  isolated here from W27's work reduction.
- **Two phases regress**: root_encode is 187.4 s slower (0.64x) and the plan
  phase is 18.0 s slower (0.76x). Both are small relative to the 4,951 s wall
  saving, but root_encode is a real regression to investigate (W27's
  per-leading-byte root band index was expected to help; shared-host/cache
  effects cannot be separated without a paired rerun). Build/scan CPU sharing
  with other worktrees was low; the recorded load rose mainly from this arm's
  own 64 threads.
- **Confounded speedup factor**: W31 started with much lower external load than
  W26 (no concurrent 64-lane ladder). The direction and order of magnitude
  match W27's paired 10 GB ladder (1 GiB refine 142.47 -> 65.86 s, 2.16x), but
  the 100 GB 2.60-3.56x figures include host-load differences and must not be
  quoted as a controlled speedup.
- **Logical parity holds**: plan SHA is byte-identical; bands, depth, splits,
  jobs, offsets, census/postings bytes, lookahead/parallel structural fields,
  slots and lane budget match W26. The only differences are scheduling/credit
  accounting (windows 707->708, credit_peak, credit_budget), a -13,984 B
  posting file high-water extent (posting_read_bytes identical), the W25
  directory-layout digest, and timing/RSS.

## 5. Updated working-disk and one-day math

Full tables/formulas and measured-vs-projected labels are in
`capacity-estimate.md`, `capacity-estimate.json` and `capacity-estimate.tsv`
(regenerated by `scripts/capacity_estimate.py`).

- **100 GB working disk**: unchanged **633.1-656.0 GB** including output
  (**563.9-578.2 GB** excluding output) versus M5's measured 799.754 GB helper
  subtotal; adding W31's measured 77,971,456 B paged construction store gives
  633.13-656.10 GB. Fixed measured terms: input columns 218.371 GB, View
  74.364 GB (W31 74,363,693,677 B), postings 166.767 GB (W31 166,727,913,296 B),
  output 69.147-77.805 GB.
- **1.31 TB Pile**: unchanged projected **8.51-8.81 TB** including output
  (7.60-7.79 TB excluding output) against a proposed helper target <=8.5 TB and
  hard preflight <=9 TB; fixed inputs+View+postings alone are 6.225 TB. Free
  space at W31 start was **8.210 TB on nvme1n1 and 5.256 TB on nvme2n1**, so
  single-volume Pile launch remains impossible without cleanup or multi-volume
  placement. W31's construction store is negligible at 100 GB/Pile.
- **One-day wall math**: Pile one-day (86,400 s) requires **15.14M input
  positions/s**, i.e. a **6,606 s** 100 GB-equivalent budget.

| Evidence | Wall (s) | vs budget | Linear Pile |
|---|---:|---:|---:|
| M5 100 GB full run | 20,983 | 3.18x | 3.18 days |
| M5 100 GB helper | 19,182.51 | 2.90x | 2.90 days |
| M5 100 GB Route | 8,555.62 | 1.30x | 1.30 days |
| W23 10 GB combined (100 GB linear) | 26,103 | 3.95x | 3.95 days |
| W26 100 GB 1 GiB plan-only | 8,047.99 | 1.22x | 1.22 days |
| W26 Route | 7,720.54 | 1.17x | 1.17 days |
| **W31 100 GB 1 GiB plan-only** | **3,096.71** | **0.47x** | **0.47 days** |
| **W31 Route** | **2,747.58** | **0.42x** | **0.42 days** |
| W31 refine | 2,007.99 | 0.30x | 0.30 days |

The W31 plan-only arm is now **inside** the 100 GB-equivalent one-day budget
(0.47x, 32.29M input positions/s) versus W26's 1.22x. That does not lift the
one-day Pile block: the accepted M5 full 100 GB run is still 3.18x budget, and
Wires (4,559.52 s), replay (5,920.91 s), assembly and output were not run in
this plan-only lane. **One-day Pile remains blocked by the full-pipeline wall
(and by disk/repair-cap), not by the Route plan phase alone.**

## 6. Validation and reproduce

Checks (`logs/verification.txt`, `commands.txt`):

- `scripts/check_plan.py`: W31 plan SHA equals expected M5 SHA; line sequence
  byte-identical; `diffs/plan-diff-vs-m5.txt` records exact parity and
  `diffs/plan-cmp.txt` records external `cmp_rc=0` against
  `/mnt/nvme1n1/erikg/m5/100g-w64-L64/evidence/range-plan.txt` (50,390 B,
  `dfdc4285...`), which was not modified.
- `scripts/build_metrics.py`: parses `arm-result.json`, GNU time,
  `stages.stderr`, `journal.json` and host samples into `metrics/metrics.json`
  and `metrics/metrics.tsv`.
- `scripts/compare_w26_w31.py`: builds `metrics/compare-w26-w31.tsv` and
  `.json` from the W26 and W31 metrics.
- `scripts/capacity_estimate.py`: recomputes all working-disk, construction and
  one-day figures from `capacity-inputs.json` + W31 `metrics.json`.
- `scripts/verify_receipt.sh`: plan cmp, log assertions (rc=0, 1 Route build,
  0 refusals/fallbacks, 1 construction line, 486/487 Route floor lines with
  `construction_window=2654208`, 487 Route + 1 emit floor lines, 576 stage
  lines), journal `state=plan`/`ranges=512`/plan SHA, metrics summary and
  identity. All passed.
- `scripts/verify_bundle.py`: 49 manifest entries, 0 mismatches, both build
  output and installed cache (`identity/`).

Reproduce metric/capacity/diff artifacts from retained raw arm logs:

```
python3 scripts/check_plan.py \
  --plan /mnt/nvme1n1/erikg/w31/plan100g-1g/plan100g-w27paged-g1G/work/range-fragment/range-plan.txt \
  --outdir diffs
python3 scripts/build_metrics.py \
  --arm /mnt/nvme1n1/erikg/w31/plan100g-1g/plan100g-w27paged-g1G \
  --logs logs --outdir metrics
python3 scripts/compare_w26_w31.py --outdir metrics
python3 scripts/capacity_estimate.py
bash scripts/verify_receipt.sh
```

## 7. Files

- `README.md`, `commands.txt`, `capacity-inputs.json`, `capacity-estimate.md`,
  `capacity-estimate.json`, `capacity-estimate.tsv`.
- `identity/`: xsa version JSON/txt, binary sha256, build log/time, bundle
  verification (build output + installed cache, 49 entries, 0 mismatches), host.
- `logs/`: command.sh, sampler.sh, samples.tsv, outdir result/metrics.tsv,
  arm-result.json, arm time/command stderr/stdout, ladder stdout, stages.stderr,
  journal.json, range-plan.txt, plan-sha256, start/end UTC, load/free/concurrent
  snapshots, work du, M5 reference, verification.
- `diffs/`: `plan-sha256.txt`, `plan-diff-vs-m5.txt`, `plan-cmp.txt`, `directory-digest-diagnostic.txt`.
- `metrics/`: `metrics.json`, `metrics.tsv`, `compare-w26-w31.tsv`,
  `compare-w26-w31.json`.
- `scripts/`: `check_plan.py`, `build_metrics.py`, `compare_w26_w31.py`,
  `capacity_estimate.py`, `verify_bundle.py`, `verify_receipt.sh`.

## 8. Remaining gaps / blockers

1. **No full 100 GB product build** (plan parity only). Chi/fragment/tail/output
   and assembly disk with all four gates at 100 GB remain projections from W23
   10 GB / W15-W18 1 GB. The full gated 100 GB product gate was not started
   without explicit supervision.
2. **One-day Pile wall**: W31 plan-only (0.47x budget) and Route (0.42x) are now
   inside 6,606 s, but the accepted full 100 GB run is 3.18x budget and
   Wires/replay/assembly/output are untouched; Pile remains blocked end-to-end.
3. **Root encode regression**: 326.38 -> 513.74 s (+187.36 s) at 100 GB; plan
   phase 55.66 -> 73.64 s (+17.98 s). Needs a paired 100 GB rerun or phase-local
   profiling to separate W27 root-index behavior from shared-host effects.
4. **Directory digest difference**: W26 `80d9053560aa03f1` -> W31
   `e5f76391bf55e84e`, reproducible at 100 MB as paged-lookahead
   `a2a209472ef249d1` vs serial-paged/W21 `08ba15f46d4899b1`, with identical
   plan and W25 full-index output parity. Confirm the differing DirBand/DirLayout
   fields before relying on directory byte identity across paths.
5. **Shared-host timings**: W26 and W31 had different external load (W26
   concurrent W25 ladder at start; W31 no 64-lane job). Speedup factors are
   observations, not a controlled measurement; logical outputs and counters are
   deterministic.
6. **Repair cap**: W19 cumulative cap 1,048,576 vs M5 88,612 max repairs at
   100 GB (linear Pile ~1.16M) still requires an approved cap policy.
7. **Paged construction page locality**: W31 measured 96,207 lookups, 1,125
   page loads and 1,326 evictions on a 77.97 MB store with an 8-page window at
   12,372 bands; page locality is unchanged as a follow-up lever.
