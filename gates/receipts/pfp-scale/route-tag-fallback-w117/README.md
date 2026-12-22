# W117: Route tag side array per-parent exact fallback (base `main 988632c8`)

Base: `main` `988632c8487e2fd8e9f53a5b41dc123152b6be5a` ("docs: record W116 tag_credit
failure and per-parent fallback fix plan"); code is identical to W116's
`bf730027` (the only diff between `bf730027` and `988632c8` is docs/receipts).
Isolated worktree; one writer; **no push/merge**. Scope: ordinary default byte
`xsa build` Route only; no token/XSTK2/A10 edits, no hidden flags/env opt-ins,
no alternate product paths, no guard evasion, no 100 GB run (no token build, no
Pile/serving/scale claim), no output/pin changes. Every ordinary-default build
used `env -i` with no `XSA_BUILD_*`, `PFP_*` or `ONE_EXPANSION_*` variables and
the unflagged command shape `xsa build RAW --docs-map MAP -T SCRATCH -o OUT`.

## 0. Result in one paragraph

W117 removes the W116 **100 GB hard refusal** by making the W114 2 B/posting
routing side array credit-dependent per parent (bounded window prefix): tags are
used only while their bytes fit `cap_w − look_stop_unit − tag_reserve`, where
`tag_reserve` keeps the window plan/split fixed growth and the minimum encoder
rung inside the same configured credit; any parent whose tags do not fit falls
back to the **unchanged pre-W114 exact** `resolve_spans` + witness compare +
route encode path (splits get `tag_kind=2`; no tag writes or arena allocation).
Stop-divergence histograms (`stop_hist_unit`, 12,336 B/lane) remain active and
charged. Deterministic counters `tag_parents`, `fallback_parents`, `tag_windows`,
`fallback_windows`, `tag_peak` and a `PFP_ROUTE_TAG_FALLBACK ... action=exact`
diagnostic expose every fallback; no silent allocation. No credit increase and
no 2 GiB ceiling. All exact pins/plans/ranges/trailers/columns/per-range
artifacts are unchanged: **100 MB `ee8d83b1…` / 91,598,584 B, 1 GB `5aa10bac…` /
846,903,896 B, 10 GB `5f133df3…` / 7,780,454,408 B** (`cmp_rc=0` on every arm;
16/16, 142/142, 512/512 artifact parity). A reduced-credit 1 GB full build
(`PFP_ROUTE_CREDIT=8,388,608`) forces **all 11 parents / 2 windows to exact
fallback** (`tag_peak=0`, `credit_peak=8,267,776 ≤ 8,388,608`) and still
produces the same pin `5aa10bac…` and 142/142 artifacts. Route/wide/paged/
lookahead/guard gates pass; C++ units pass; cargo is `145 passed; 5 failed`
(the same five pre-existing baseline failures; no new failures). No 100 GB run
was performed; the combined 100 GB gate is still required to certify Route
completion and the W115 marker. One-day is **not** claimed.

## 1. Change (smallest correct diff)

Four files changed (`identity/source-diff.patch`):

| file | change |
|---|---|
| `xsa/runtime/rolling/finite_route64.hpp` | Adds per-parent tag eligibility in the bounded lookahead window: `tag_reserve = encoder_floor + window_growth_floor` with `encoder_floor = bincap*sizeof(PostingEncoder<1>) + 2*sizeof(InBuf)` (513×96 + 2×4160 = 57,568 B at default) and `window_growth_floor = 3*bincap*sizeof(Band) + 6*bincap*team*sizeof(Layout)` (63,111,312 B at team 256), so `tag_budget = max(0, cap_w − look_stop_unit − tag_reserve)`. The loaded window prefix is pre-scanned; each parent is tag-enabled only if its cumulative `2 × postings` bytes still fit `tag_budget`. The arena is allocated once at the exact tagged high-water mark; untagged parents get `tag_kind=2`. Tag writes in `classify_digit`/main lookahead are skipped when untagged; `encode_job` already takes its unchanged pre-W114 `resolve_spans`+witness route path when `tag_kind=2` (with `ltags=nullptr` not dereferenced). Adds deterministic `tag_parents`, `fallback_parents`, `tag_windows`, `fallback_windows` counters to `PFP_ROUTE_LOOKAHEAD`, `tag_peak` now reports the actually enabled tag arena high-water, and emits `PFP_ROUTE_TAG_FALLBACK parent=… postings=… tag_bytes=… used=… budget=… window=… action=exact`. Keeps explicit hard refusals `lookahead_credit`, `stop_hist_credit`, `classify_credit`, `encode_credit`, `extent_credit`, and retains the final `tag_credit` refusal as a defensive assertion if the reserved-end check ever fails. No credit increase, no 2 GiB ceiling, no constant/grant/target change. |
| `xsa/tests/route_lookahead.py` | Replaces the old `refuse-tag-credit` (credit 1 MiB) arm with a reduced-credit exact fallback arm (`credit=4 MiB`, `tag_peak=0`, `fallback_parents=15`, `fallback_windows=6`, `credit_peak=4,139,520 ≤ 4,194,304`, plan SHA unchanged); keeps the `stop_hist_credit`/`lookahead_credit` refusal arms. |
| `xsa/tests/parallel_route_refine.py` | Replaces `refuse-tag-credit` with the same reduced-credit exact fallback arm (plan/radix/phase parity, fallback counters, `credit_peak ≤ 4 MiB`); keeps `stop_hist_credit`. |
| `xsa/tests/paged_parallel_construction_gate.py` | Adds `fallback-credit-4m` arm (exact plan, construction/order/directory digests, fallback counters, `credit_peak ≤ 4 MiB`; tag-dependent lookahead fields excluded from cross-arm equality for this arm only), replaces `refuse-tag-credit`; keeps `stop_hist_credit` and all other refusal arms. |

No hidden flags or env opt-ins were added. `PFP_ROUTE_CREDIT` remains the
existing bounded tuning/refusal control used only by gate arms.

## 2. Identity, build, exact pins

Candidate release build (`identity/build-cand.log`, `time.txt`):

```
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w117-target-cand \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

Build wall **5:34.05** (user 414.17 s, sys 25.13 s, 131% CPU, max RSS 3,633,600
KiB, exit 0; host load before build `70.59 112.45 136.59`).

| identity | base main `bf730027`/`988632c8` | candidate |
|---|---|---|
| `xsa version --json` | `git=bf730027 dirty=false source_sha256=c1908f64… bundle=03d778df…` | `git=988632c8 dirty=true source_sha256=24c92d76… bundle=e91938b6… stages=12` |
| binary SHA-256 | `f316be77…` (W116 build) | `9db8041fc685fa837c7c13cf86805f82652efa52b27fcaeb884abf5f62d69673` |
| bundle MANIFEST SHA-256 | `03d778df6076b5cc…` | `e91938b632fec312d1159bfc4b512b0bc94085546d7ac583405e5bd40a66a79f` |
| guard | PASS | `DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0 compact_repair_ledger=1 raw_legacy_fallback=0 lookahead_default=128 max_lanes=256 groups_cap=512 grant_cap=1073741824 target_max=100000000 w48_read_staging=1 w49_wires_run_overlap=1` |

### 2.1 Ordinary default pins (`env -i`, unflagged; `taskset -c 0-255 nice -n 10`)

| fixture | pin / bytes | cmp vs reference | plan | ranges / trailer | columns |
|---|---|---|---|---|---|
| 100 MB (`real-v10-map100-S4bZm0`) | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` / **91,598,584 B** | **0** | `84dab417549563c1…` | identical | 5/5 identical |
| 1 GB (`rolling-build-1g-U4MRhu`) | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` / **846,903,896 B** | **0** | `2cafff0fb902cac7…` | identical | 5/5 identical |
| 10 GB (`pf-10gb` + `pilemap100`) | `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7` / **7,780,454,408 B** | **0** | `a25d7b66de28f100faea8f56d4de5f35128f4c4ca4f354732f99e2a812c750dd` | identical | 5/5 identical |
| **1 GB fallback gate** (`PFP_ROUTE_CREDIT=8,388,608`) | **same `5aa10bac…` / 846,903,896 B** | **0** | same `2cafff0f…` | identical | 5/5 identical |

Per-range artifact parity vs W114 reference: **16/16 (100 MB), 142/142 (1 GB),
512/512 (10 GB)** for `full/range.*/chi`, `full/range.*/tail` and
`fragments/frag.*` (`logs/default/artifact-parity-*.log`); fallback 1 GB is
142/142 identical. Walls (shared host; load before→after): 100 MB 13.77 s
(122→120), 1 GB 73.90 s (120→133), 10 GB **13:55.03** (129→104; load peaked 185.52 during the arm), fallback
1 GB 84.77 s (129→137). No timing claim from these small arms; load is
recorded for every arm.

### 2.2 Route counters (deterministic)

- **1 GB default**: `PFP_ROUTE_LOOKAHEAD … tag_peak=235,868,368
  tag_parents=11 fallback_parents=0 tag_windows=2 fallback_windows=0
  stop_hist_unit=1,973,760 stop_hist_recon=1 extra_decodes=1`;
  `PFP_ROUTE_PARALLEL … credit_budget_min=1,042,079,184 credit_peak=299,763,408
  windows=2 max_window=8 splits=11 jobs=1760`. These are identical to W114 for
  every pre-existing counter.
- **10 GB default**: `tag_peak=424,942,924 tag_parents=173 fallback_parents=0
  tag_windows=43 fallback_windows=0 stop_hist_unit=3,158,016
  stop_hist_recon=21 extra_decodes=2`; `credit_budget_min=1,017,904,976
  credit_peak=581,031,426 windows=43 max_window=7 splits=173 jobs=44288`.
  Again identical to W114 for every pre-existing counter.
- **1 GB fallback gate (credit 8,388,608)**: `tag_peak=0 tag_parents=0
  fallback_parents=11 tag_windows=0 fallback_windows=2`; `credit_budget_min=
  8,388,608 credit_peak=8,267,776` (= look_stop 4,275,200 + encoder batch
  3,992,576, no tag arena); `PFP_ROUTE_TAG_FALLBACK` lines for parents 0..10;
  stop-hist unchanged (`stop_hist_unit=1,973,760 stop_hist_recon=1
  extra_decodes=1`). Exact pin/plan/artifacts as above.
- **100 MB default** takes the existing resident-postings serial fallback
  (`PFP_ROUTE_PARALLEL_FALLBACK reason=resident_postings`), same as base.

## 3. Credit accounting, fallback trigger and 100 GB fit arithmetic

- **Stop histograms preserved:** `stop_unit = team × K × DIGITS × sizeof(Load)`
  (`K=3`, 12,336 B/lane; 3,158,016 B at 256 lanes) stays in `look_stop_unit`,
  charged/refused (`kind=stop_hist_credit`), reconstructed exactly for
  `kstop ≤ 3`; untagged parents still use it.
- **Tag decision (existing ~1 GiB credit, no increase):**
  `tag_reserve = encoder_floor + window_growth_floor` at team 256:
  `encoder_floor = 513×96 + 2×4160 = 57,568 B`;
  `window_growth_floor = 3×513×48 + 6×513×256×80 = 63,111,312 B`;
  `tag_reserve = 63,168,880 B`. For each loaded window prefix,
  `tag_budget = max(0, cap_w − look_stop_unit − tag_reserve)`, where `cap_w`
  already reflects `arrays − fixed` and any configured `PFP_ROUTE_CREDIT`.
  A parent is tag-enabled only while cumulative `2 × postings ≤ tag_budget`.
  Tag arena allocation is bounded by the enabled high-water mark; fallback
  parents allocate and charge zero tag bytes. Charged units remain
  `look_stop_unit + enabled_tag_bytes + encoder batch ≤ cap`, and
  `encoder_floor` is always left for the encoder rung/batch (true encoder
  over-credit still refuses `kind=encode_credit`; `lookahead_credit`,
  `stop_hist_credit`, `classify_credit`, `extent_credit` remain).
- **W116 100 GB refusal arithmetic (from W116 receipt `one-day-combined-100g-w116`):**
  `budget=1,017,719,312 B`, `fixed=56,022,512 B`, `arrays=1,073,741,824 B`,
  `team=256`, `look_stop=6,840,320 B` (look 3,682,304 + stop 3,158,016),
  single parent **1,804,343,303 postings** → `tag=3,608,686,606 B`; W116
  refused `kind=tag_credit required=3,615,526,926 B` (`2,597,807,614 B` over).
  With W117: `tag_budget = 1,017,719,312 − 6,840,320 − 63,168,880 =
  947,710,112 B`; the largest single parent that can be tagged is
  **473,855,056 postings** (`947,710,112 / 2`). The W116 parent is
  **3.808×** that threshold, so it takes `PFP_ROUTE_TAG_FALLBACK
  … action=exact` (pre-W114 exact `resolve_spans`+witness encode) instead of
  refusing; its `3,608,686,606 B` tag arena is never allocated or charged.
  `stop_hist_unit=3,158,016 B` still fits and is preserved. No 2 GiB credit, no
  credit increase, no silent allocation.
- **Fallback trigger evidence (measured):**
  - Route/parallel/paged gate arms with `PFP_ROUTE_CREDIT=4,194,304`: all 15
    parents / 6 windows fall back (`tag_peak=0`, `credit_peak=4,139,520 ≤
    4,194,304`), exact plan/digests; `logs/gates/fallback-arms.log`.
  - 1 GB ordinary default with `PFP_ROUTE_CREDIT=8,388,608`: all 11 parents /
    2 windows fall back, exact pin `5aa10bac…`, exact plan/ranges/trailer/
    columns and 142/142 artifacts.
  - Mixed partial fallback verified on the 100 MB checker fixture during
    development (`PFP_ROUTE_CREDIT=8,388,608`: 7 tag parents, 8 fallback
    parents, `tag_peak=4,869,796`, exact root digest); not shipped as a gate.
  - 1 GB/10 GB Route-only fallback arms (credit 8 MiB / 16 MiB) also keep exact
    plan SHA `2cafff0f…` / `a25d7b66…` with `fallback_parents=11/173`,
    `fallback_windows=2/43`, `tag_peak=0`, `credit_peak=8,267,776` /
    `16,657,728` (≤ configured).
  - Refusal bounds still pass in gates: `kind=lookahead_credit` (1,024 B),
    `kind=stop_hist_credit` (300,000 B), `kind=classify_credit`,
    `kind=encode_credit`, `kind=extent_credit` (1,024 B) and all invalid-cap
    refusals.
- **100 GB end-to-end projection (no 100 GB run):** W114's tagged Route
  projection was ~1,190–1,340 s (`~7,320–7,470 s` full; gap ~715–865 s vs
  6,606 s). The W116 oversized parent is 1,804,343,303 of W113's
  173,378,553,358 total `refine_write_offsets` (**1.04%** of postings). The
  measured 10 GB all-fallback Route-only arm has encode wall 18.73 s / encode
  CPU 2,751 s vs tagged 9.66 s / 1,404 s; applying the tag→fallback encode
  delta only to ~1% of postings adds on the order of a few seconds of 256-lane
  Route encode CPU (conservatively allow +10–20 s Route). Therefore projected
  Route is **~1,200–1,360 s**, full **~7,340–7,500 s** vs 6,606 s (**gap
  ~735–895 s**), contingent on the unmeasured count/size of other oversized
  parents; if many parents exceeded `tag_budget` the Route cost moves toward
  the measured all-fallback ratio (10 GB refine wall 35.19 s vs 27.94 s). This
  is a projection only; no one-day, Pile, serving, scale, A10 or 100 GB token
  claim; no 100 GB run was performed. A fresh combined 100 GB gate is required
  to certify Route completion and the W115 marker (still unmeasured).

## 4. Paired Route-only measurements (base = main `bf730027`, candidate = W117)

Same host/inputs, matching base/candidate bundle `range_fragment plan-native`,
sequential alternating arms, same plans; shared-host walls/CPU with load
recorded (`logs/plan-*`). Base already contains W114/W115, so these measure the
W117 fallback change (no default-path regression expected).

### 4.1 1 GB (40 CPUs pinned `taskset -c 0-39`; 3 alternating pairs)

| quantity | base mean | candidate mean | ratio |
|---|---:|---:|---:|
| refine wall `refine_s` | 0.8674 s | 0.8590 s | 0.990× |
| decode wall | 0.4219 s | 0.4220 s | 1.000× |
| encode wall | 0.1524 s | 0.1498 s | 0.983× |
| decode CPU | 14.789 s | 14.776 s | 0.999× |
| encode CPU | 3.820 s | 3.830 s | 1.003× |
| plan SHA | `2cafff0f…` | `2cafff0f…` | exact |
| tag/credit | tag_peak 235,868,368, credit_peak 299,763,408, windows 2/8 | same + tag_parents=11 fallback=0 | exact |

### 4.2 10 GB (256 CPUs `taskset -c 0-255`; 2 alternating pairs)

| quantity | base mean | candidate mean | ratio |
|---|---:|---:|---:|
| refine wall | 28.086 s | 27.938 s | 0.995× |
| decode wall | 17.087 s | 16.514 s | 0.966× |
| encode wall | 9.228 s | 9.662 s | 1.047× |
| decode CPU | 3,290.8 s | 3,278.9 s | 0.996× |
| encode CPU | 1,291.6 s | 1,404.3 s | 1.087× (host variance; same tag path) |
| plan SHA | `a25d7b66…` | `a25d7b66…` | exact |
| counters | tag_peak 424,942,924, credit_peak 581,031,426, windows 43/7 | same + tag_parents=173 fallback=0 | exact |

Fallback Route-only arms (candidate, all parents exact path): 1 GB credit
8,388,608 → refine 0.958 s, decode 0.399 s, encode 0.420 s, encode CPU
12.020 s, plan `2cafff0f…`, credit_peak 8,267,776; 10 GB credit 16,777,216 →
refine 35.192 s, decode 15.445 s, encode 18.729 s, encode CPU 2,751.4 s, plan
`a25d7b66…`, credit_peak 16,657,728. These match the pre-W114 exact encode
path cost scale and confirm charged/fallback bounds.

## 5. Tests and exactness

- **Gates** (`logs/gates/*.log`, candidate binary, 100 MB columns):
  - `route_lookahead.py --skip-synthetic --columns <100m>`:
    `PASS route lookahead: plan_sha=c2811632… checks=23 synthetic=0` (includes
    `fallback-credit` arm and `refuse-stop-hist-credit`/`refuse-look-credit`).
  - `parallel_route_refine.py`: `PASS … arms=17 checks=16 plan_sha=c2811632…`.
  - `paged_parallel_construction_gate.py`: `PASS … arms=30 checks=30
    plan_sha=c2811632… digest=a2a209472ef249d1 … page_loads=51`.
  - `wide_lane_accounting_gate.py`: `PASS … arms=16 checks=13 plan_sha=d7a7c4f0…`.
  - `paged_construction_route_gate.py`: `PASS … arms=18 checks=18 plan_sha=84dab417…`.
  - `paged_route_directory_gate.py`: `PASS … arms=18 checks=18 plan_sha=84dab417…`.
  - `paged_capacity_arm_gate.py`: `PASS … arms=8 checks=8 plan_sha=84dab417…`.
  - `default_fast_stack_guard.py`: `DEFAULT_FAST_STACK_GUARD_PASS gates=5 …`.
- **C++ units** (`logs/units/*.log`): `route_read_staging_test` PASS cases=8;
  `wide_lane_accounting_test` `WIDE_LANE_TEST_PASS comparisons=ok refusals=ok
  failures=0`; `paged_parallel_construction_test` PASS; `paged_construction_route_test`
  PASS bands=347 pages=6; `paged_route_directory_test` PASS bands=1247 pages=20.
- **Cargo tests** (`logs/units/cargo-test.log`): `145 passed; 5 failed; 2 ignored` —
  the same five pre-existing baseline failures as main
  (`build_pfp::forward::tests::forward_dense_starts_giant_and_end`,
  `chain::tests::finish_as_gb_parses_and_defaults`,
  `chain::tests::skip_fit_check_is_the_flag_and_allow_infeasible_is_a_silent_alias`,
  `chain::tests::wit_ram_over_the_memory_cap_is_refused`,
  `qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2`);
  0 new failures.
- **No guard evasion:** no env/flag/product-path additions; default guard PASS;
  no window/geometry/grant/target constant changed (`PARALLEL_ROUTE_WINDOW=8`,
  `ROUTE_TAG_WINDOW_BYTES=384 MiB`, grant cap 1 GiB, max lanes 256, target max
  100,000,000); exact pins/plans/ranges/trailers/columns/artifacts unchanged.
- **No output/pin changes, no 100 GB run, no push/merge.** The receipt
  `route-tag-fallback-w117` is the delivery; next step is a fresh combined
  ordinary-default 100 GB gate (operator run) to certify Route completion with
  fallback and the W115 marker.

## 6. Receipt contents and reproduce

- `README.md`, `metrics/metrics.json`
- `identity/` (source diff vs `988632c8`, candidate/base version JSON, binary
  and bundle SHA-256, bundle path, build log/time, load)
- `logs/default/{cand-100m,cand-1g,cand-10g,fallback-1g}/` (rc, index/plan/
  ranges/trailer/columns SHA, cmp-rc, time summary, load, stages)
- `logs/default/artifact-parity-*.log`
- `logs/gates/` (Route/wide/paged/lookahead/guard PASS logs,
  `fallback-arms.log`)
- `logs/units/` (C++ units, cargo test)
- `logs/plan-1g-pinned/`, `logs/plan-10g/` (paired Route-only arms)
- `logs/plan-fallback-1g/`, `logs/plan-fallback-10g/` (all-fallback Route arms)
- `scripts/` (`run_default.sh`, `run_default_credit.sh`, `run_plan_arm.sh`,
  `run_plan_arm_credit.sh`, `build_metrics_w117.py`)

```
# release build (no env gates)
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w117-target-cand \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa

# ordinary default pins (unflagged; taskset 0-255 nice -n 10)
scripts/run_default.sh <tag> <xsa> <workdir> RAW MAP REF_INDEX
# 100 MB: /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/{raw,map}
# 1 GB:   /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/{raw,map}
# 10 GB:  /mnt/nvme2n1/erikg/pf-10gb.txt + /mnt/nvme2n1/erikg/pilemap100

# reduced-credit exact fallback 1 GB (test control, not default product path)
scripts/run_default_credit.sh fallback-1g 8388608 <xsa> <workdir> RAW MAP REF_INDEX

# gates (100 MB columns)
COL=/mnt/nvme1n1/erikg/w114/merged-100m/scratch/.xsa-pfp-09e4e778c8b3b753/columns
python3 xsa/tests/route_lookahead.py <xsa> --skip-synthetic --columns $COL
python3 xsa/tests/parallel_route_refine.py <xsa> --columns $COL
python3 xsa/tests/paged_parallel_construction_gate.py <xsa> --columns $COL
python3 xsa/tests/wide_lane_accounting_gate.py <xsa> --columns $COL
python3 xsa/tests/paged_construction_route_gate.py <xsa> --columns $COL
python3 xsa/tests/paged_route_directory_gate.py <xsa> --columns $COL
python3 xsa/tests/paged_capacity_arm_gate.py <xsa> --columns $COL
python3 xsa/tests/default_fast_stack_guard.py

# Route-only paired arms (matching bundle range_fragment)
scripts/run_plan_arm.sh base-1 <bundle>/range_fragment RAW COL 256 1073741824 1073741824 512 100000000 WORK 0-255
```
