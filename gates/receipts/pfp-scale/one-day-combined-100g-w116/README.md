# W116: fresh combined ordinary-default full 100 GB gate on merged main `bf730027` — **FAILED at W114 `tag_credit` refusal (no relaxation)**

Base: `main` `bf730027815649061da47563b5e54abb0794d927` ("receipt: W114/W115
merged-main pins exact; record bounded-credit results and launch combined gate"),
carrying the W113 baseline (`be7c7b37`, pin `312958d1…`, 7,761 s) plus the merged
bounded-credit lanes **W114** (Route K=3 stop divergence histograms 12,336 B/lane
and a 2 B/posting routing side array via fixed-constant bounded-window
subdivision `ROUTE_TAG_WINDOW_BYTES=384 MiB`, charged inside the unchanged
configured ≈1 GiB credit; hard refusals `kind=stop_hist_credit` / `kind=tag_credit`)
and **W115** (bounded 1-bit key-group marker charged/refused at exact
707,355,168 B whole-pool / 2,763,107 B per-lane; `KEY_GROUP_MARKER_REFUSED`).
Isolated worktree; one writer; **no push/merge**. Scope: one fresh clean release
build and one full ordinary-default 100 GB byte `xsa build` attempt with exact
validation only; no token/XSTK2/A10/A10-plan, no hidden flags/env opt-ins, no
alternate product path, no guard evasion, no Pile/serving/scale work, no 100 GB
token build. Every build/run used `env -i` with no `XSA_BUILD_*`, `PFP_*` or
`ONE_EXPANSION_*` variables and the unflagged command shape `xsa build RAW
--docs-map MAP -T SCRATCH -o OUT`.

## 0. Result in one paragraph

The fresh clean release build succeeded exactly (`git bf730027` dirty=false,
source `c1908f64…`, bundle `03d778df…`/49 files verified, binary `f316be77…`,
guard PASS, cargo build 5:45.58, exit 0). The single ordinary-default 100 GB
run then **aborted during Route refine** with the W114 **approved hard refusal**
`PFP_ROUTE_REFINE_REFUSED kind=tag_credit required=3615526926
budget=1017719312 fixed=56022512 arrays=1073741824 team=256 tag=3608686606
look_stop=6840320 window=1`; the helper exited **75**, `xsa` exited **1**
(GNU time "Command exited with non-zero status 1", `Exit status: 1`) after
25:07.63 GNU wall (epoch Δ 1,508 s; start `2026-12-21T22:07:26Z`, end
`22:32:34Z`). The refusing window is a **single parent** (`window=1`) of
**1,804,343,303 postings** whose 2 B/posting tag arena is **3,608,686,606 B**
(8.96× the fixed 384 MiB window budget, 3.57× the 505,439,496 postings that fit
the remaining credit, 4.64× the W114-projected ~389 M largest parent, and 24.09×
the W113 mean 74.9 M postings/split). `required − budget = 2,597,807,614 B` over;
the configured credit never overran because the approved hard refusal fired.
The configured credit budget **1,017,719,312 B ≤ the approved 1,017,904,976 B
ceiling**; `look_stop = 6,840,320 = look_unit 3,682,304 + stop_hist_unit
3,158,016` (stop_hist_unit exact = 256 × 12,336 = approved cap; **no
`stop_hist_credit` refusal**). **No output was produced**: `out/index` absent
(0 B), so there is no pin, no `cmp_rc`, no plan/ranges/trailer, no chi hashes,
no contexts, no journal, no m1/direct, no carries/fold/assembly and no Wires+Run.
The W115 marker was **not reached** (0 `KEY_GROUP_MARKER` lines, no
`KEY_GROUP_MARKER_REFUSED`), so its 707,355,168 B cap remains **uncertified at
100 GB**. Prep completed and all five columns match W113 byte-for-byte
(parse `0c8ee022…`, typemeta `6858f628…`, inverse `30ae91c2…`, histogram
`d8bd9ad3…`, vocab `64bfd881…`; exact sizes). Partial measured stages: prep
**1,036 s** vs W113 988.663 s (+47.3 s, 1.048×; host load 78→321 during prep),
View **143.304 s** vs W113 155.672 s (0.921×), Route aborted **286.696 s** after
View end. Partial elapsed to abort **1,508 s**, CPU **49,566.05 s** / **32.87**
avg cores, GNU max RSS **303,150,324 KiB**, PSS peak **222,024,206 KiB**,
scratch 161,981,278,358 B (columns 161,981,264,102 B; range-fragment logs
3,049 B; output 0 B). **The gate FAILED; one-day is not met and not claimed;
no relaxation, no credit increase, no rerun, no PID kill.** W114's 100 GB
largest-parent projection is invalidated; an operator decision on the Route
side-array design for very large single parents is required before the next
combined gate.

## 1. Fresh clean default build and identity

Clean worktree at `bf730027815649061da47563b5e54abb0794d927` (`git status
--porcelain --untracked-files=no` empty before build), isolated target
`/tmp/w116-target-default`:

```
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w116-target-default \
  /usr/bin/time -v -o /tmp/w116-receipt/identity/build-default.time.txt \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

No `XSA_BUILD_*`, no `PFP_*`, no `ONE_EXPANSION_*`. Build wall **5:45.58** (user 612.67 s, sys 47.40 s = 660.07 CPU-s, 191%,
max RSS 3,723,892 KiB, exit 0; `identity/build-default.time.txt`,
`identity/build-default.log`, `identity/build-default.rc`). Bundle:
`/tmp/w116-target-default/release/build/xsa-2dfcfb6cbbc0de33/out/stages-efnv09my/bundle`
(`identity/bundle-path.txt`).

| identity | value |
|---|---|
| `xsa version --json` | `version=0.1.0 git=bf730027815649061da47563b5e54abb0794d927 dirty=false source_sha256=c1908f6422ad96474e3ad2193a3668b79b4936dca8eb2444a67655a2364b1db5 bundle=03d778df6076b5cca036f7debcf67278b67a4c4c9968fdd6698ae1d9cac04954 stage_hash_count=12` |
| binary SHA-256 | `f316be77ec8e10be1874bbd56edcdfe086e9fc4a4ed600d79d5a14066ab0f318` |
| bundle SHA-256 (MANIFEST) | `03d778df6076b5cca036f7debcf67278b67a4c4c9968fdd6698ae1d9cac04954` |
| manifest verify | `files_checked 49`, `mismatches []`, `manifest_matches_expected True`, `manifest_git {'dirty': False, 'sha': 'bf730027…'}` (`identity/bundle-verify-default.txt`) |
| guard | `DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0 compact_repair_ledger=1 raw_legacy_fallback=0 lookahead_default=128 max_lanes=256 groups_cap=512 grant_cap=1073741824 target_max=100000000 w48_read_staging=1 w49_wires_run_overlap=1` |
| host at build start | 256 CPUs, load `112.63 116.14 158.96` (`identity/load-before-build.txt`); Mem available 699,671 MB (`identity/free-before-build.txt`) |
| bound inputs before/after | raw `pile-head100.txt` 100,000,000,000 B; map `MANIFEST.json`/`seps.bin`; W113/W109/W92 reference indexes 69,146,841,904 B each — all size/mtime/inode **unchanged** (`identity/bound-inputs-before.txt`, `after.txt`, diff empty) |
| source relation vs W113 | `git diff 96f8527b..HEAD -- xsa`: W114/W115 merges (`4bafa8f9`, `7a483bf7`), 10 files, +983/−129 (`identity/source-diff-w113-to-w116.patch`); W113 keyed the same pin under `be7c7b37` |

The W113 reference index SHA-256 was re-read before the arm:
`312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`
(`logs/verify/reference-w113-pre-run.sha256`). The reference is read-only and was
not modified.

## 2. Ordinary default full 100 GB command and monitoring

Exact wrapper (`logs/command.sh`), fresh scratch/output under
`/mnt/nvme1n1/erikg/w116/100g-default` (nvme1 free 3,574,684,512,256 B before
launch):

```
env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  taskset -c 0-255 /usr/bin/time -v -o $W/logs/arm-time.txt \
  /tmp/w116-target-default/release/xsa build \
  /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  -T /mnt/nvme1n1/erikg/w116/100g-default/scratch \
  -o /mnt/nvme1n1/erikg/w116/100g-default/out/index
```

- No `XSA_BUILD_*`/`PFP_*`/`ONE_EXPANSION_*`, no `--pfp`, no `--range-native`,
  no `--expected-sha`, no `--expected-size`; `env -i`, `taskset -c 0-255`
  (`Cpus_allowed_list: 0-255` observed), `/usr/bin/time -v`.
- Detached under `setsid nohup` with a 60 s process/load/free sampler (27
  samples), a 30 s `smaps_rollup` PSS sampler (11 samples), and a waiter
  (`logs/samples.tsv`, `logs/pss-samples.tsv`, `logs/waiter.log`). PID table
  `logs/pids-captured.txt`: wrapper 268370, `/usr/bin/time` 268376, `xsa`
  268377, samplers/waiter 268431/268432/268433, `range_fragment` 305107; prep
  children observed `pfp_parse` (268385, later 293337) and `pfp_lift` (287372),
  32 threads each.
- Concurrency: `xsa` coordinator 1–3 threads (RSS peak 65,976 KiB); prep child
  32 threads (peak RSS 290,155,932 KiB for `pfp_parse`; `pfp_lift` 113,242,212
  KiB); `range_fragment` 256 threads (RSS peak 221,916,304 KiB).
- Start `2026-12-21T22:07:26Z` (epoch 1797890846) -> end
  `2026-12-21T22:32:34Z` (epoch 1797892354); waiter done
  `2026-12-21T22:32:49Z`. **No PID kill was issued**; no other W116 job ran
  concurrently (`logs/processes-before-arm.txt`, `after.txt`; no W116 process
  remains).

## 3. Exact failure and exit (no relaxation)

`logs/arm-stderr.log` (helper `stages.stderr` lines plus the coordinator error):

```
xsa: error: build --pfp: range-fragment: range-fragment plan failed: helper session ended before plan stage (exit status: 75): PFP_VIEW_SCRATCH scratch_bytes=74363693677 ...
...
PFP_ROUTE_REFINE_REFUSED kind=tag_credit required=3615526926 budget=1017719312 fixed=56022512 arrays=1073741824 team=256 tag=3608686606 look_stop=6840320 window=1
raw_rank_view64 refused: parallel route lookahead: routing side array credit budget too small
```

- `logs/arm-rc.txt` = **1**; `logs/arm-time.txt` = "Command exited with non-zero
  status 1", `Exit status: 1`; helper session exit status **75**.
- The refusal is the W114 approved hard-refusal path in
  `xsa/runtime/rolling/finite_route64.hpp` (`kind=tag_credit` refusal sites;
  `PFP_ROUTE_REFINE_REFUSED kind=tag_credit ...`). It is a **refusal**, not a
  crash or OOM, and it is the designed credit guarantee: no silent allocation,
  no overrun, no 2 GiB ceiling, no env/flag override.
- Window rule: `ROUTE_TAG_WINDOW_BYTES = U(384) << 20` (402,653,184 B). The
  subdivision loop keeps at least one parent per window:
  `if(take && Big(acc)+Big(need)>Big(ROUTE_TAG_WINDOW_BYTES))break;`. A single
  parent larger than the 384 MiB tag budget therefore becomes a one-parent
  window (`window=1`) charged at its actual `2 × postings`, and hard-refuses if
  `look_stop_unit + tag_bytes > cap`.
- Exact arithmetic (also `logs/refusal-analysis.txt`):

| quantity | value |
|---|---:|
| `required` (look_stop + tag) | **3,615,526,926 B** |
| `budget` (configured Route credit at window start) | **1,017,719,312 B** |
| `fixed` / `arrays` / `team` | 56,022,512 B / 1,073,741,824 B / 256 |
| `tag` = 2 × single-parent postings | **3,608,686,606 B** (even; **1,804,343,303 postings**) |
| `look_stop` = `look_bytes` + `stop_hist_unit` | **6,840,320 B** = 3,682,304 + 3,158,016 |
| `window` | **1** (single-parent window) |
| `required − budget` | **2,597,807,614 B** over |
| max single-parent postings fitting budget | **505,439,496** = (1,017,719,312 − 6,840,320)/2 |
| single-parent postings over that cap | **1,298,903,807** (3.5699×) |
| `tag` over the 384 MiB window budget | **3,206,033,422 B** (8.9623×) |
| budget vs approved ceiling 1,017,904,976 B | **−185,664 B** (≤ approved) |
| W114 predicted largest parent / actual | 389,000,000 / 1,804,343,303 = **4.6384×** |
| W113 mean split postings / actual single parent | 74,893,543.6 / 1,804,343,303 = **24.0921×** |
| W113 pre-gate refusal threshold (505,398,824) / actual | **3.5701×** |

**No relaxation was applied**: no source change, no flag, no env variable, no
alternate product path, no credit increase, no second run. `PFP_POSTING_NOTE
wire=119785988392 posting_cap=1073741824 over=118712246568` was printed before
the refusal (existing Route posting-wire note; not the failure).

## 4. W114 approved-credit validation

| credit | measured at 100 GB | approved bound | outcome |
|---|---:|---:|---|
| **stop divergence histograms** (`stop_hist_unit`, 12,336 B/lane × 256) | **3,158,016 B** (derived `look_stop 6,840,320 − look_bytes 3,682,304`; equals 256 × 12,336) | ≤ 3,158,016 B | **PASS** charged; **no `kind=stop_hist_credit` refusal** |
| **lookahead lane state** (`look_bytes`) | **3,682,304 B** (identical to W113) | inside configured credit | charged; `look_stop = 6,840,320 ≤ budget` |
| **configured Route credit** (`budget`) | **1,017,719,312 B** | ≤ 1,017,904,976 B (no 2 GiB) | **PASS** within approved ceiling (185,664 B below) |
| **2 B/posting routing side array** (`tag`) | **3,608,686,606 B** required for the 1,804,343,303-posting single-parent window; required total 3,615,526,926 B | charged inside the same configured credit; no overrun | **REFUSED `kind=tag_credit`** (exit 75 / xsa exit 1) — credit **not** exceeded; no silent allocation |
| `credit_peak` / `tag_peak` lines | not printed (refusal aborted before end-of-Route `PFP_ROUTE_LOOKAHEAD`/`PFP_ROUTE_PARALLEL` lines); the refusing window's `tag=3,608,686,606 B` is a lower bound on would-be `tag_peak` | — | recorded; no overrun |

Interpretation: the stop-histogram half of W114 is validated at 100 GB (exact
3,158,016 B charge, no stop refusal). The tag-array half **cannot fit** a single
1,804,343,303-posting parent inside the approved ~1 GiB credit: 2 B × 1.804 B
postings = 3.61 GB, 3.57× the maximum postings that fit `budget − look_stop`.
The approved design therefore hard-refused rather than exceed credit. W114's
100 GB projection (largest parent ≈389 M postings ≈778 MB; refusal threshold
505,398,824 postings) is **invalidated by the measured 1,804,343,303-posting
parent** (4.64× the predicted size, 3.57× the pre-gate threshold). No 2 GiB
credit increase and no relaxation were applied.

## 5. W115 marker validation at 100 GB

**Not reached / not measured.** The run aborted in Route refine before the plan
stage, Wires+Run, grid, job pipeline or marker allocation. There are **0**
`KEY_GROUP_MARKER` lines in the logs and **no** `KEY_GROUP_MARKER_REFUSED`
(`logs/source-markers-w84-w115.txt` confirms the W115 marker code and
`KEY_GROUP_MARKER_TEST_PASS` unit test are present in the built source and
bundle, but the 100 GB path never executed them). The 707,355,168 B whole-pool
cap / 2,763,107 B per-lane cap is therefore **uncertified at 100 GB**; W115's
10 GB evidence is unchanged and not extended by W116.

## 6. Partial measured stages and comparison vs W113 / W109 / W92

Stage timings from file mtimes (prep/helper boundaries), `logs/stages.stderr`,
`logs/errors.log`, GNU time (`metrics/metrics.json`, `metrics/compare-w113.json`,
`metrics/compare-w109.json`, `metrics/compare-w92.json`).

| stage | W92 | W109 | W113 | W116 (partial, aborted) | W116/W113 |
|---|---:|---:|---:|---:|---:|
| GNU wall / epoch Δ | 8,549 s | 7,839 s | 7,761 s | **1,507.63 s GNU / 1,508 s epoch to abort** | not comparable |
| prep (`start -> helper`) | 1,632.807 s | 1,379.624 s | 988.663 s | **1,036 s** | 1.0479× (+47.3 s) |
| — parse columns | 400.173 s | 391.574 s | 353.937 s | **460 s** | 1.2997× (+106.1 s) |
| — id-parse / lift / inverse | 477.258 s (lift 384.674) | 364.261 s (lift 293.005) | 201.380 s (lift internal 145.789) | **185 s** (lift internal **131.449 s**) | 0.9187× (−16.4 s) |
| — vocab | 662.121 s | 518.304 s | 336.476 s | **288 s** | 0.8559× (−48.5 s) |
| — post-vocab finalize | 93.255 s | 105.485 s | 96.870 s | **103 s** | 1.0633× (+6.1 s) |
| View (`PFP_VIEW_PHASES`) | 179.379 s | 149.976 s | 155.672 s | **143.304 s** | 0.9205× (−12.4 s) |
| Route build | 1,730.174 s | 1,836.175 s | 1,631.501 s | **aborted at 286.696 s after View end** | not comparable |
| — refine / lookahead / window / occupancy counters | — | — | — | **not printed; refused `kind=tag_credit` (window=1, tag=3,608,686,606 B)** | — |
| Wires+Run / occupancy / grid / expand / sink / pipeblock | 4,271.662 s | 4,123.393 s | 4,619.210 s | **not reached** | — |
| W115 marker peak | — | — | — | **not reached / unmeasured** | — |
| fold | 286.412 s | 193.805 s | 192.267 s | **not reached** | — |
| assembly | 361.139 s | 115.166 s | 153.074 s | **not reached** | — |
| post-helper tail | 814.627 s | 384.319 s | 424.723 s | **not reached** | — |
| output pin / cmp | 312958d1…/0 | same/0 | same/0 | **no output (0 B); pin/cmp absent** | — |
| disk (work / output / scratch) | — | 70.641 GB / 69.147 GB / 301.770 GB | 70.641 GB / 69.147 GB / 301.770 GB | **work 3,049 B logs; output 0 B; scratch 161,981,278,358 B (columns 161,981,264,102 B)** | — |

Measured sub-details:

- Prep internal: `PFP_PARSE occurrences=3181334488 words=2062573925
  owned_offsets=84966237833 naming=msd_radix workers=32 root_workers=8`
  (`scan_s=104.021519 root_s=48.923562 radix_s=42.828663 gather_s=174.112346
  name_s=82.686796`); two `PFP_ID_PARSE` records
  (3,181,334,488/102,360,138; 102,360,138/3,302,298); `PFP_LIFT_TIME view=9.179
  count=10.401 plan=0.000 route=17.213 sort=60.636 expand=27.816 finish=6.204
  total=131.449 waves=1 team_sum=32 expand_team_sum=32 expand_lanes_max=32
  ranges=32 slots=3074358816 extent=3074358816 workers=32`; `PFP_LIFT
  lower=3181334488 upper=102360138 words=98154385 ranges=32 slots=3074358816
  counted=3074358816 routed=3074358816 ordered=3074358816
  shared_groups=16270772 ranks=3181334488 posting_bytes=49189741056
  array_bound=116139485744 lower_resident_bytes=12725338016
  slab_pages=6213544 slab_pages_needed=6213544 slab_complete=1
  slab_evictions=0 slab_reloads=0`; `PFP_VOCAB_BUCKETS k=2062573925
  bytes=117967420633 source_ranges=32 target_ranges=1
  source_pages=23775753 source_bytes=97385482240 fragments=2062573925
  request_spool=49501774200 payload_spool=0 block=1048576 workers=32 groups=32`;
  `PFP_VOCAB k=2062573925 bytes=117967420633 sha=64bfd881…` exact.
  (Vocab source page/byte accounting observed 23,775,753/97,385,482,240 vs W113
  23,775,534/97,384,585,216; deterministic vocab k/bytes/sha and all columns
  exact; recorded, not a failure.)
- Columns produced and exact: all five columns match W113/W92 sizes and
  recorded SHA-256 in `logs/checkpoint.journal` (`logs/columns.txt`,
  `logs/columns-check.txt`; parse 12,725,338,016 B `0c8ee022…`; typemeta
  18,563,165,389 B `6858f628…`; inverse 12,725,338,016 B `30ae91c2…`;
  histogram 2,048 B `d8bd9ad3…`; vocab 117,967,420,633 B `64bfd881…`).
- View: `PFP_VIEW_SCRATCH scratch_bytes=74363693677 stride_bytes=0
  input_parse_bytes=12725338016 input_vocab_bytes=117967420633`;
  `PFP_VIEW_PHASES vocab_open_s=0.000329 columns_open_s=0.000207
  census_s=0.785318 scatter_s=52.337282 aligned_open_s=0.000236 plcp_s=88.235697
  rmq_s=1.944520 total_s=143.303606 ... maxrss_kib=218175664
  pss_file_kib=218369018 vm_hwm_kib=218507408`.
- Route partial: `RANGE_NATIVE_PLAN_CAPACITY workers=256
  descriptors=84966237833 grant=1073741824 slots=22105725
  requested_target=100000000 capacity_target=16579293 target=16579293
  action=clamp`; `PFP_WIDE_LANE_POLICY version=1 mode=one_thread_per_lane ...
  default_activation=ACTIVE`; `PFP_ROUTE_CONSTRUCTION_POLICY version=1
  wide_lane=1 root_bands=1404 team=256 wave_mode=1 max_children=513 ...
  frontier_frames=6898 cache_pages=6 page_bytes=1314816
  window_credit_bytes=7888896 work_required_bytes=48090720 ...
  page_credit_cap_bytes=8388608`; `PFP_ROWS_FLOOR phase=route` lines
  (`construction_window=7888896 construction_working=48090720`); refusal during
  refine before any `PFP_ROUTE_LOOKAHEAD`/`PFP_ROUTE_PARALLEL`/
  `PFP_ROUTE_OCCUPANCY`/`RANGE_FRAG_ROUTE_BUILD`/`PFP_ROUTE_DIRECTORY` line.

**Contention caveat:** shared host load1 during the arm was first/peak/last
**78.27 / 321.11 / 107.15** (prep ~66–106; View/Route ~188–321; other users'
`bwa`/`impg`/`samtools` active in `logs/processes-before-arm.txt`); total average
cores **32.87** (49,566.05 CPU-s over 1,508 s; max RSS 303,150,324 KiB, PSS
peak 222,024,206 KiB, vm_hwm 223,518,312 KiB). Prep was 1.048× W113 under this
load; partial stage ratios are shared-host observations, not controlled
speedups, and the gate did not complete.

## 7. Disk and host

- Scratch at abort: **161,981,278,358 B** = columns 161,981,264,102 B +
  range-fragment logs 3,049 B + journal/checkpoint/lock; `full`, `fragments`,
  `wires`, `carries`, `state`, `trailer` all 0 (postings wire extent reached
  119,785,988,392 B per `PFP_POSTING_NOTE` and was released on abort).
  Output `out/index`: **absent (0 B)**.
- Host before arm: Mem available 731,331 MB (`logs/mem-before-arm.txt`), free nvme1
  **3,574,684,512,256 B**, free nvme2 **5,195,705,118,720 B**, load
  `78.27 100.52 138.83`. During arm: free nvme1 min **3,217,286,762,496 B**,
  last **3,412,702,916,608 B**; free nvme2 min **5,195,700,781,056 B**. After
  arm: load `103.20 149.06 151.83` (`logs/load-after-arm.txt`), Mem available
  ~690,360 MB, swap 8,191 MB full (untouched). No swap use.

## 8. Findings and non-claims

1. **The gate failed by design**: W114's `kind=tag_credit` hard refusal fired at
   100 GB on a single 1,804,343,303-posting parent (tag 3,608,686,606 B;
   required 3,615,526,926 B > budget 1,017,719,312 B). No credit overrun
   occurred and no relaxation was applied. **No output pin, no `cmp_rc`, no
   plan/ranges/trailer, no chi hashes, no contexts, no journal, no m1/direct,
   no Wires+Run, no W115 marker measurement.**
2. **W114 stop-hist credit passed**: `stop_hist_unit = 3,158,016 B = 256 ×
   12,336 ≤ 3,158,016 B`; `look_stop = 6,840,320 ≤ budget`; no
   `stop_hist_credit` refusal. **W114 tag credit refused**; configured budget
   1,017,719,312 B ≤ approved 1,017,904,976 B.
3. **W114 100 GB projection invalidated**: the largest single parent is
   1,804,343,303 postings (3.61 GB at 2 B/posting), 4.64× the W114-predicted
   389 M and 3.57× the 505,439,496-posting fit cap; the bounded 384 MiB window
   cannot cut a single parent (one-parent window), so the hard refusal is the
   only outcome under the approved design.
4. **W115 marker remains unmeasured at 100 GB** (not reached; 0
   `KEY_GROUP_MARKER` lines; no `KEY_GROUP_MARKER_REFUSED`). The 707,355,168 B
   cap is not certified at 100 GB by W116.
5. **Prep exact, View exact, Route aborted**: all five columns exact vs
   W113/W92; prep 1,036 s (1.048× W113 under load); View 143.304 s (0.921×);
   Route aborted 286.696 s after View end. No completed-gate wall exists, so
   the 6,606 s one-day budget gap is **not measurable** (partial elapsed
   1,508 s is not a gate wall); **one-day is not claimed**.
6. No token/XSTK2/A10/A10-plan edits or claims, no 100 GB token build, no
   Pile/serving/scale work, no push/merge, no PID kill, no accepted artifact
   modified/deleted.

## 9. Exact gaps and next recommendation

- **Credit gap (exact):** tag arena 3,608,686,606 B vs the 1,017,719,312 B
  budget (required 3,615,526,926 B) = **2,597,807,614 B over**; single-parent
  postings 1,804,343,303 vs **505,439,496** fitting `budget − look_stop` =
  **1,298,903,807 postings over (3.5699×)**.
- **Wall/budget gap:** **not measurable** — the run aborted in Route refine;
  there is no completed-gate wall vs W113 7,761 s or the 6,606 s budget.
  One-day is **not** claimed.
- **W115 marker gap:** unmeasured at 100 GB (blocked by the W114 Route refusal).
- **Next recommendation (operator decision required):** keep the no-overrun
  credit invariant and make the W114 Route side array complete on very large
  single parents. Recommended minimal option: **per-parent exact fallback** —
  when a single-parent tag arena (`2 × postings`) exceeds the remaining credit
  share (`cap − look_stop_unit`), use the pre-W114 exact `resolve_spans` +
  witness + route path for that parent instead of refusing, while charging the
  tag array only for parents that fit. This preserves the approved credit
  ceiling, preserves byte-exact output, retains the W114 encode win for the
  normal (bounded-window) parents, and removes the 100 GB single-parent
  refusal. Alternatives requiring approval: a bounded/dynamic tag encoding for
  oversized parents, or raising the Route credit (2 GiB was explicitly not
  approved). After the operator decision and merge, run a fresh combined
  100 GB gate to certify Route completion, the **W115 marker peak ≤ 707,355,168 B**
  (currently unmeasured at 100 GB), Wires+Run/occupancy/grid/fold/assembly/
  post-tail and the exact pin/cmp/contexts/journal/m1, then compare against
  W113 7,761 s and the 6,606 s budget.
