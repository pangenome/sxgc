# W114 — Route bounded-window/per-split side array + approved stop divergence histograms (ordinary default byte path)

Base: `main` `f1da5b0c055a7de061b2822e73ec78a6d0afd140` ("receipt: record operator approval of
bounded stop-hist and Wires marker credits; no 2GiB Route increase"). The base reference binary
is the clean W113 build of `be7c7b37` (`source_sha256=5206f0b0…`, bundle
`e30cfff5…`); `git diff be7c7b37..f1da5b0c -- xsa` is empty, so it is source-identical to
`f1da5b0c` for `xsa/` (`identity/base-xsa-diff-be7c7b37-to-f1da5b0c.txt`). Isolated worktree;
one writer; **no push/merge**. Scope: ordinary default byte `xsa build` Route/refine only; no
token/XSTK2/A10/A10-plan edits, no hidden flags or env opt-ins, no alternate product paths, no
guard evasion, no 100 GB run (100 MB/1 GB/10 GB pins max), no Pile/serving/scale work. All
ordinary-default arms were the unflagged command `xsa build RAW --docs-map MAP -T SCRATCH -o OUT`;
every build/arm used `env -i` with no `XSA_BUILD_*`, `PFP_*` or `ONE_EXPANSION_*` variables.
Changes are unconditional default-path work; the configured ≈1 GiB Route credit ceiling and the
1 GiB grant cap are unchanged. No 2 GiB Route credit was added.

## 0. Result in one paragraph

Two operator-approved bounded Route credits are implemented and charged/refused against the
existing configured credit budget: **(a) stop divergence histograms** — K=3 exact `Load` tables
per lane (3 × 257 × 16 = **12,336 B/lane**; 3,158,016 B at 256 lanes) accumulate `(dk,dx)` rows
during the main lookahead decode and reconstruct the stopped level's `level_hist` for
`kstop ≤ 3`, removing the second stop decode for 21/23 stop parents at 10 GB (86.6% of stop
postings) — and **(b) a 2-byte per-posting routing side array** — tags `(divk,divx)` (or the
classify digit) written during the main/classify decode and read by encode for an O(1) child
index, removing encode `resolve_spans` + witness compare + routing loop for every split; the
tag arena is bounded by a fixed-constant **bounded-window subdivision** (`ROUTE_TAG_WINDOW_BYTES =
384 MiB`; 10 GB `windows 22 → 43`, `max_window 8 → 7`; 10 GB `tag_peak = 424,942,924 B`, the
measured 212,471,462-posting single parent) and the encoder share is `cap − look_unit − stop_unit
− window_tag_bytes`, so look/stop/tag/encode units sum inside the same configured credit ceiling.
Both new units hard-refuse with named diagnostics (`kind=stop_hist_credit`, `kind=tag_credit`)
when the configured credit cannot hold them; no silent allocation, no 2 GiB ceiling. All exact
gates are green: ordinary default pins 100 MB `ee8d83b1…`/91,598,584 B, 1 GB `5aa10bac…`/
846,903,896 B, 10 GB `5f133df3…`/7,780,454,408 B with external `cmp_rc=0`; plans `84dab417…`/
`2cafff0f…`/`a25d7b66…`, ranges, trailers, all five columns and all per-range `chi`/`tail`/
`fragment` artifacts identical base vs candidate (16/16, 142/142, 512/512); deterministic
refine counters (`parents/steps/splits/write_offsets/refined_offsets`, `splits`, `jobs`, lookahead
`L/G/bin_cap/parents/passes/stops/open_windows/gen_fallbacks/digit_fallbacks/max_children/look_bytes`)
identical; Route/wide/paged/lookahead/guard gates and all C++ units pass; cargo test is `145
passed; 5 failed; 2 ignored` — the same five pre-existing baseline failures. The approved
10–20% Route target is met at the refine stage on the controlled Route-only arms: at 10 GB
(256 CPUs, 4 alternating pairs, recorded shared-host load 138–378) refine wall **65.53 → 43.58 s
(0.665×, −33.5%)**, refine encode wall **24.08 → 11.38 s (0.472×)**, encode CPU **2069 → 901 s
(0.435×, −56.5%)**, decode CPU **3394 → 3229 s (0.951×)**, arm user+sys CPU **12,522 → 11,099 s
(0.886×)**; at the matched-occupancy pair (avg cores ≈170/169) refine wall **44.69 → 32.32 s
(0.723×)**, decode CPU 0.871× and encode CPU 0.392×. At 1 GB (40-CPU pinned, 3 alternating
pairs) refine wall **1.04 → 0.94 s (0.904×)**, encode CPU **12.17 → 3.82 s (0.314×)**, decode
CPU 13.86 → 14.60 s (1.053×: the stop-hist atomic accumulation is a small cost where there are
only 2 stop parents; the tag side array provides the win). The 10 GB ordinary-default runs were
load-confounded (base load 327→366 vs candidate 248→261): wall 25:26 → 14:31, user+sys CPU
72,708 → 62,809 s (−13.6%), exact pin/cmp both. Honest 100 GB projection (no 100 GB run):
Route build ~**1,190–1,340 s (0.73–0.82×, saving ~290–440 s of W113's 1,631.5 s)**; full 100 GB
ordinary default ~**7,320–7,470 s** vs the 6,606 s one-day budget (gap ~715–865 s). The 100 GB
largest single parent is **not measured**; the implementation's per-window/per-parent tag credit
refusal guarantees the configured credit is never exceeded (a 100 GB run is required to certify
that no 100 GB parent triggers the refusal). One-day is **not** claimed.

## 1. Changes (source diff: 4 files, +245/−56)

| file | change |
|---|---|
| `xsa/runtime/rolling/finite_route64.hpp` | Adds `STOP_HIST_K=3`, `StopLaneHist` (K=3 × 257 exact `Load` tables = 12,336 B), `stop_unit = team × 12,336`, `look_stop_unit = look_unit + stop_unit`; adds `ROUTE_TAG_WINDOW_BYTES = 384 MiB`, `ROUTE_TAG_MAX_LEFF = 255` and `LSplit::tag_kind/tag_w0digit`; accumulates per-lane divergence-digit rows during main lookahead decode (plain for lanes with one chunk, relaxed atomic adds only where a lane has multiple concurrent chunk tasks), reconstructs `level_hist` for `kstop ≤ STOP_HIST_K` from `divhist[kstop] + (d == wdigits[kstop] ? total − Σ_{k≤kstop}(lower+higher) : 0)` (exact count+rows per lane and global) and skips the stop decode; writes 2-byte tags in the main lookahead and `classify_digit` decodes (`dk*257+dx`; classify digit 0..256) and reads them in `encode_job` through an O(1) `route_tag` child map (removing `resolve_spans` + digit compare + route loop); cuts each loaded window to the longest parent prefix whose 2 B/posting tag arena fits `ROUTE_TAG_WINDOW_BYTES` (at least one parent), charges `look_stop_unit + tag_bytes` against the configured credit and hard-refuses (`kind=tag_credit`) when it does not fit, and sizes the encoder rung/batches from `enc_cap = cap − look_stop_unit − tag_bytes` so summed units never exceed the configured ceiling; adds deterministic `lookahead` counters `stop_hist_unit`, `stop_hist_recon`, `tag_peak`; `extra_decodes` now counts actual extra stop decodes. No band, plan byte, range, layout offset semantics, posting bytes, default geometry, grant or target constant changed. |
| `xsa/tests/route_lookahead.py` | Credit arm raised from 256 KiB to the W114 charged-unit budget 64 MiB (the old arm is now provably over the charged look+stop+tag requirement for this fixture) and two named refusal arms added: `kind=stop_hist_credit required=` (credit 300,000 < look+stop 427,520) and `kind=tag_credit required=` (credit 1 MiB, tag_peak 24,145,404). Plan/identity parity assertions unchanged. |
| `xsa/tests/parallel_route_refine.py` | Budget arm raised 256 KiB → 64 MiB; added the same `stop_hist_credit` and `tag_credit` refusal arms. |
| `xsa/tests/paged_parallel_construction_gate.py` | `credit-256k` arm becomes `credit-64m` (64 MiB, `credit_peak <= 67108864`) and two named refusal arms added; all parity/digest assertions unchanged. |

No hidden flags or env opt-ins were added. `route_lookahead.py`/`parallel_route_refine.py`/
`paged_parallel_construction_gate.py` still assert plan bytes/identity, deterministic logical
counters, directory digests and all refusal tokens; the credit arms were changed only because the
operator-approved units they must carry are now charged.

## 2. Identity, builds, exact pins and parity

| identity | base (clean W113 build of `be7c7b37`) | candidate |
|---|---|---|
| `xsa version --json` | `git=be7c7b37 dirty=false source_sha256=5206f0b0… bundle=e30cfff5… stages=12` | `git=f1da5b0c dirty=true source_sha256=396bda93… bundle=b7333118… stages=12` |
| binary SHA-256 | `7bdb2990ef5ca5fd9b6e2947cd6e73ada1d8f9d5d4d800ae8e1afe5c28861efc` | `0dba72e9b87debde498787e7c324665c17b8e2f217f30d41f31045f5481270c5` |
| bundle path | `…/out/stages-g54qohq5/bundle` | `…/out/stages-s1_jz1wj/bundle` |
| source relation | `git diff be7c7b37..f1da5b0c -- xsa` empty (only docs/receipts differ) | candidate source diff = the four files above (`identity/source-diff.patch`) |

Candidate release build: `env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg
CARGO_TARGET_DIR=/tmp/w114-target-cand cargo build --release --locked --manifest-path
xsa/Cargo.toml -p xsa` (cargo reported 6m31s; `identity/build-cand.log`; the first candidate
build before a window-load index fix is kept as `identity/build-cand-first-attempt.time.txt`).

### 2.1 Ordinary default pins (unflagged `xsa build RAW --docs-map MAP -T SCRATCH -o OUT`, `taskset -c 0-255 nice -n 10`)

| fixture | base pin / bytes | candidate pin / bytes | cmp_rc | plan (base = cand = pin) | ranges / trailer | columns |
|---|---|---|---|---|---|---|
| 100 MB (`real-v10-map100-S4bZm0`) | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` / 91,598,584 B | identical | 0 | `84dab417549563c1…` | identical | 5/5 identical |
| 1 GB (`rolling-build-1g-U4MRhu`) | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` / 846,903,896 B | identical | 0 | `2cafff0fb902cac7…` | identical | 5/5 identical |
| 10 GB (`pf-10gb` + `pilemap100`) | `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7` / 7,780,454,408 B | identical | 0 | `a25d7b66de28f100…` | identical | 5/5 identical |

Per-range artifacts are byte-identical base vs candidate for `full/range.*/chi`,
`full/range.*/tail` and `fragments/frag.*` at **16/16 (100 MB), 142/142 (1 GB), 512/512 (10 GB)**
(`logs/default/artifact-parity-*.log`). The 100 MB default build takes the resident-postings
fallback (`PFP_ROUTE_PARALLEL_FALLBACK reason=resident_postings`, same as base), so the new
parallel Route units are not exercised there. 1 GB and 10 GB default arms exercise the new code.

### 2.2 Default-arm route counters and expected deterministic differences

1 GB default (team 160, cap 1,042,079,184): candidate `PFP_ROUTE_LOOKAHEAD … stops=2
stop_hist_recon=1 extra_decodes=1 stop_hist_unit=1,973,760 tag_peak=235,868,368`;
`PFP_ROUTE_PARALLEL credit_peak=299,763,408` (base 59,619,840); `windows=2/max_window=8`
(unchanged; no tag subdivision at 1 GB). 10 GB default (team 256, cap 1,017,904,976): candidate
`stops=23 stop_hist_recon=21 extra_decodes=2 stop_hist_unit=3,158,016 tag_peak=424,942,924`
(base `extra_decodes=23`); `windows=43 max_window=7` (base 22/8; bounded-window subdivision);
`credit_peak=581,031,426` (base 438,448,128; `look_unit=3,682,304 + stop_unit=3,158,016 +
tag 424,942,924 + encoder batch ≤ cap`); `credit_configured == credit_budget_min ==
1,017,904,976` (base 1,017,905,104; the 128 B difference is the scratch free-list map term at
the window-start credit measurement). `refine_decode_chunk_passes 196→175`, `chunk_tasks
225,236→201,079` and `refine_encode_batches 22→43` reflect the 2 removed stop decodes and the
subdivided windows. `census_bytes` falls 39,746,061,935→37,127,363,629 (1 GB 2,703,807,839→
2,676,913,809) and `posting_read_bytes` 10,881,195,000→9,148,306,872 (1 GB 202,682,208→
185,432,416): the skipped stop decodes no longer examine or read those bytes (documented counter
semantics: bytes actually examined/read). All refine/parent/split/offset/split-count/job counters
are identical.

**Expected deterministic scratch-layout difference at 10 GB:** window subdivision changes the
order/number of scratch extent reservations (`posting_extent` 14,097,974,032→13,895,078,016;
`extent_reserve_peak` 839,751,288→318,792,488), so the `PagedRouteDirectory` payload digest
(`PFP_ROUTE_DIRECTORY phase=publish digest` 8c1cb758466b2738→eef16dd5406bdccb) and the
construction `output_digest` differ at 10 GB because `DirLayout` serializes scratch `low_at`/
`high_at` offsets. At 1 GB no subdivision occurs and the directory digest is identical. All
logical band/layout counts/rows, the plan bytes, ranges, trailer, columns, per-range artifacts and
the final container pin are identical; `RANGE_FRAG_RANGE`/`RANGE_FRAG_SCAN`/`ONE_EXPANSION_*`
logical fields are identical after sorting by range. This is a scratch-address digest change, not
an output or plan change.

## 3. Paired Route-only measurements

All pairs ran sequentially on the same host/inputs with the same two helper binaries
(`range_fragment plan-native`, same `plan-native` shape and plan bytes as the default
range-fragment session); no other W114 benchmark ran concurrently. Plans are deterministic;
wall/CPU are shared-host observations with per-arm load recorded, not quiet-window claims.

### 3.1 10 GB Route-only default geometry (256 CPUs, `taskset -c 0-255`; 4 alternating pairs)

| arm | wall s | user+sys CPU s | refine s | decode s | encode s | decode CPU s | encode CPU s | dec cores | enc cores | load before→after |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| base-1 | 170.15 | 10,730 | 87.73 | 54.66 | 29.79 | 2,834 | 1,557 | 51.9 | 52.3 | 138→275 |
| cand-1 | 126.97 | 11,121 | 48.41 | 33.41 | 11.90 | 3,135 | 856 | 93.8 | 71.9 | 275→281 |
| base-2 | 173.16 | 11,481 | 86.19 | 53.61 | 29.62 | 3,021 | 1,715 | 56.4 | 57.9 | 220→378 |
| cand-2 | 110.42 | 10,725 | 35.60 | 24.31 | 9.18 | 3,208 | 918 | 132.0 | 100.1 | 378→333 |
| base-3 | 108.68 | 14,751 | 44.69 | 24.33 | 19.10 | 4,134 | 2,787 | 169.9 | 145.9 | 333→290 |
| cand-3 | 94.39 | 12,386 | 32.32 | 21.31 | 9.11 | 3,601 | 1,094 | 169.0 | 120.1 | 290→259 |
| base-4 | 111.41 | 13,127 | 43.50 | 24.24 | 17.83 | 3,589 | 2,218 | 148.0 | 124.4 | 174→362 |
| cand-4 | 155.88 | 10,164 | 58.01 | 38.99 | 15.32 | 2,970 | 735 | 76.2 | 48.0 | 362→370 |
| **base mean** | **140.85** | **12,522** | **65.53** | **39.21** | **24.08** | **3,394** | **2,069** | | | |
| **cand mean** | **121.91** | **11,099** | **43.58** | **29.51** | **11.38** | **3,229** | **901** | | | |
| **ratio** | **0.865×** | **0.886×** | **0.665×** | **0.753×** | **0.472×** | **0.951×** | **0.435×** | | | |

Pair 1 base ran with a partly cold page cache (`read_bytes=17.5 GB` vs candidate 0); pair 4
candidate ran under ~2× the base load (avg cores 76/48 vs 148/124). The most directly comparable
arm is **pair 3** (matched average cores ≈170/169): refine wall **44.69 → 32.32 s (0.723×)**,
decode wall 24.33 → 21.31 s (0.876×), encode wall 19.10 → 9.11 s (0.477×), decode CPU
4,134 → 3,601 s (0.871×), encode CPU 2,787 → 1,094 s (0.392×), arm CPU 14,751 → 12,386 s
(0.840×). Encode CPU is lower in all four pairs (0.55×/0.54×/0.39×/0.33×); decode CPU is noise-
limited by host load (1.11×/1.06×/0.87×/0.83×), and the stop-hist atomics are a small CPU cost
that is roughly offset by the removed stop decodes. Plan SHA is `a25d7b66…` on all eight arms;
credit counters are deterministic: candidate `windows=43 max_window=7 credit_budget_min=
1,017,904,976 credit_peak=581,031,426 tag_peak=424,942,924 stop_hist_unit=3,158,016
stop_hist_recon=21 extra_decodes=2` vs base `windows=22 max_window=8 credit_budget_min=
1,017,905,104 credit_peak=438,448,128 extra_decodes=23`.

### 3.2 1 GB Route-only default geometry (40 CPUs pinned, `taskset -c 0-39`; 3 alternating pairs)

| quantity | base mean (3 arms) | cand mean (3 arms) | ratio |
|---|---:|---:|---:|
| refine wall `refine_s` | 1.038 s (0.99/1.05/1.07) | 0.942 s (0.94/1.03/0.86) | **0.908× (−9.2%)** |
| encode wall `refine_encode_s` | 0.411 s (0.41/0.40/0.43) | 0.158 s (0.17/0.17/0.14) | **0.384× (−61.6%)** |
| decode wall `refine_decode_s` | 0.488 s (0.44/0.52/0.50) | 0.477 s (0.49/0.50/0.44) | 0.977× |
| encode CPU | 12.17 s (12.1/11.6/12.8) | 3.82 s (3.8/3.9/3.8) | **0.314× (−68.6%)** |
| decode CPU | 13.86 s (13.5/13.2/14.9) | 14.60 s (14.7/14.5/14.5) | 1.053× |
| arm user+sys CPU | 255.07 s | 247.81 s | 0.971× (−2.9%) |
| arm wall | 9.10 s | 9.13 s | 1.003× (noise; Route is ~1/9 of plan arm) |
| plan SHA | `2cafff0f…` | `2cafff0f…` | exact |
| lookahead/credit | `stops=2 extra_decodes=2 credit_peak=59,619,840 windows=2/8` | `stops=2 stop_hist_recon=1 extra_decodes=1 stop_hist_unit=1,973,760 tag_peak=235,868,368 credit_peak=299,763,408 windows=2/8` | charged, ≤ cap 1,042,079,184 |

## 4. Bounded-credit accounting and refusals

- **Stop divergence histograms (approved ≤12,336 B/lane):** `stop_unit = team × K × DIGITS ×
  sizeof(Load)` with `K=3`, `DIGITS=257`, `Load=16 B` = **12,336 B/lane** (3,158,016 B at 256
  lanes; 1,973,760 B at 160 lanes). One K=3 table per lane (`stop_lane_pool`, team entries; no
  per-task K=3 table). Charged as a separate unit: `look_stop_unit = look_unit + stop_unit` must
  fit `cap`; hard refusal `PFP_ROUTE_REFINE_REFUSED kind=stop_hist_credit required=197376
  budget=… look=… stop=…` when it does not. The exact formula
  `level_hist[d] = divhist[kstop][d] + (d == wdigits[kstop] ? total − Σ_{k≤kstop}(lower[k]+
  higher[k]) : 0)` is applied per lane and globally with `need` coverage assertions.
- **Routing side array (approved 2 B/posting inside the existing ≈1 GiB credit):** `tag_bytes =
  2 × postings` for the bounded loaded window; `ROUTE_TAG_WINDOW_BYTES = 384 MiB` cuts the window
  to the longest parent prefix fitting that fixed budget (independent of pool/credit, so window
  geometry stays deterministic across gate arms); a single parent larger than the budget is kept
  as a one-parent window and charged at its actual `2 × postings`. Required credit charge is
  `look_stop_unit + tag_bytes`; hard refusal `kind=tag_credit required=… budget=… tag=…
  look_stop=… window=…` when it exceeds `cap`. The encoder share is `enc_cap = cap −
  look_stop_unit − tag_bytes` and both encoder rung choice and batch caps use `enc_cap`, so the
  summed units never exceed the configured credit ceiling (`credit_peak ≤ credit_budget_min`).
  No 2 GiB ceiling, no env opt-in, no silent allocation. `look_plus_stop + tag_peak` at 10 GB is
  3,682,304 + 3,158,016 + 424,942,924 = 431,783,244 B of the 1,017,904,976 B budget; at 1 GB
  2,301,440 + 1,973,760 + 235,868,368 = 240,143,568 B of 1,042,079,184 B.
- **100 GB / largest shape check (no 100 GB run performed):** W113 100 GB Route logs:
  `credit_budget_min=1,017,637,968`, `look_unit=3,682,304`, `stop_unit=3,158,016` →
  `1,010,797,648 B` available for tag + encoder, i.e. a single parent of more than **505,398,824
  postings** (`1,010,797,648 / 2`) hard-refuses `kind=tag_credit` rather than exceeding credit.
  W113 `refine_write_offsets=173,378,553,358` over `splits=2315` gives mean **74.9 M
  postings/split (150 MB)**; unsubdivided `windows=471` mean **368 M postings/window (736 MB)**
  with larger peak windows, so an unsubdivided per-window array cannot be certified inside 1 GiB
  and bounded-window subdivision (384 MiB fixed cut) is used. The measured 10 GB largest single
  parent is 212,471,462 postings (424,942,924 B); extrapolating the 10 GB max/mean
  (212.5 M / 40.9 M = 5.2×) to the 100 GB mean predicts ≈389 M postings (778 MB) < 1,010.8 MB,
  but **the 100 GB largest single parent is not measured and cannot be certified without a
  prohibited 100 GB run**; until then the runtime refusal is the credit guarantee.
  `tag_peak` at 100 GB is expected to remain ≤ the single-parent cap; this is a residual risk for
  the next 100 GB gate.
- **Gate refusal evidence:** `route_lookahead.py` 23 checks (was 21; 2 new refusal arms),
  `parallel_route_refine.py` 17 arms/16 checks (was 15/14; 2 new refusal arms),
  `paged_parallel_construction_gate.py` 30 arms/30 checks (was 29/29; `credit-64m` + 2 new
  refusal arms). All existing plan/identity/digest parity assertions remain.

## 5. Exactness and validation

- **Pins / plans / artifacts:** §2.1; `cmp_rc=0` on every base and candidate ordinary-default arm
  (100 MB, 1 GB, 10 GB); artifact parity 16/16, 142/142, 512/512; all five columns identical.
- **Gates** (`logs/gates/*.log`, candidate binary, 100 MB columns fixture):
  `route_lookahead.py --skip-synthetic --columns <100m>` (`PASS route lookahead: plan_sha=
  c2811632… checks=23`), `parallel_route_refine.py` (`PASS … arms=17 checks=16`),
  `wide_lane_accounting_gate.py` (`PASS … arms=16 checks=13 plan_sha=d7a7c4f0…`),
  `paged_parallel_construction_gate.py` (`PASS … arms=30 checks=30 plan_sha=c2811632… digest=
  a2a209472ef249d1`), `paged_construction_route_gate.py` (`PASS … plan_sha=84dab417… digest=
  04c2982174a58478`), `paged_route_directory_gate.py` (`PASS … digest=04c2982174a58478`),
  `paged_capacity_arm_gate.py` (`PASS … plan_sha=84dab417…`), `default_fast_stack_guard.py`
  (`DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0 …`).
- **C++ units** (`logs/units/*.log`): `ROUTE_STAGING_TEST_PASS cases=8 batch_credit=ok tails=ok
  mapped=ok digits=ok memo=ok failures=0`, `WIDE_LANE_TEST_PASS`, `PAGED_PARALLEL_TEST_PASS`,
  `PAGED_CONSTRUCTION_TEST_PASS bands=347 pages=6`, `PAGED_ROUTE_DIRECTORY_TEST_PASS bands=1247
  pages=20`.
- **Cargo tests** (`logs/units/cargo-test.log`): `cargo test --release --locked --manifest-path
  xsa/Cargo.toml -p xsa` → `145 passed; 5 failed; 2 ignored` — the same five pre-existing
  baseline failures as merged main (`build_pfp::forward::tests::
  forward_dense_starts_giant_and_end`, `chain::tests::finish_as_gb_parses_and_defaults`,
  `chain::tests::skip_fit_check_is_the_flag_and_allow_infeasible_is_a_silent_alias`,
  `chain::tests::wit_ram_over_the_memory_cap_is_refused`,
  `qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2`); 0 new
  failures.
- **No guard evasion:** no env/flag/product-path change, no artifact/scratch shape change,
  `default_fast_stack_guard` passes, no window/geometry/grant/target constant changed
  (`PARALLEL_ROUTE_WINDOW=8`, grant cap 1 GiB, max lanes 256, target max 100,000,000), and the
  unit/refusal tests show both new units refuse by name when the configured credit is too small.
- **Flat checker cross-check (development evidence, not shipped):** compiled
  `route_lookahead_check.cpp` from base and candidate headers with `-DPFP_PARALLEL_ROUTE_REFINE`
  (no paged) and ran the 100 MB raw + decoded inverse in `slots` mode team 8/grant 256 MiB:
  identical `LOOKCHECK root=a26973278c31078d…`, encode CPU 1.723 → 0.569 s (0.33×), decode chunk
  passes 19 → 15 (stop decode removed).

## 6. Honest 100 GB projection (no 100 GB run)

W113 ordinary-default 100 GB Route build `1,631.5 s`: view 163.4 + root_census 5.1 + root_plan
0.44 + root_encode 260.8 + refine 1,190.6 (decode 504.3, encode 667.8, space 4.9) + misc.
Applying the measured paired 10 GB ratios conservatively at the existing 100 GB shape
(`windows 471 → ~900–1,000` under the 384 MiB fixed cut; `stops=475`, `86.6%` of 10 GB stop
postings had `kstop ≤ 3`):

- refine encode: wall 0.47× at 10 GB; with reduced window pooling and smaller encoder rungs for
  very large-child splits, use **0.50–0.65×** → ~**334–434 s** (save ~234–334 s); encode CPU
  measured 0.435× mean, use 0.50× → ~15.7 k CPU-s;
- refine decode: stop decodes removed for `kstop ≤ 3`; measured decode CPU 0.95× at 10 GB, so
  ~**480–504 s** (save 0–25 s); tag-arena page-fault cost ~0.4 GB once, negligible;
- root encode / view / census / plan: unchanged (260.8 + 163.4 + 5.5 s).
- **Route build ~1,190–1,340 s (0.73–0.82×, saving ~290–440 s)**; ordinary default full 100 GB
  ~**7,320–7,470 s** against the 6,606 s one-day budget (**gap ~715–865 s**).

This is a measured, exact, within-existing-credit Route refine reduction that meets the 10–20%
target at the refine stage on the 10 GB Route-only arms (refine wall −33.5% mean, encode CPU
−56.5%, matched-occupancy refine −27.7%); the full-build gain is diluted by the unchanged view
and root-encode stages, and the 100 GB largest-shape credit fit is protected by a hard refusal
rather than certified. No one-day, Pile, serving, scale, A10 or 100 GB token claim follows. No
100 GB run was performed.

## 7. Receipt contents and reproduce

- `README.md`, `metrics/metrics.json` (`W114_VERIFY checks=95 failures=0`)
- `identity/` (git head/status, base/cand version JSON, binary/bundle SHA-256, base/cand bundle
  paths, base-provenance files, four-file source diff, candidate build log)
- `logs/default/{base,cand}-{100m,1g,10g}/` (time, load, rc, index sha/size, cmp_rc,
  plan/ranges/trailer/columns sha, `stages.stderr`, scratch bytes)
- `logs/default/artifact-parity-{100m,1g,10g}.log`
- `logs/plan-1g-pinned/{base,cand}-{1,2,3}/`, `logs/plan-10g/{base,cand}-{1..4}/` (Route-only
  paired arms: plan, plan sha, time, load, stdout/stderr)
- `logs/gates/` (Route/wide/paged/default-guard gates), `logs/units/` (C++ units and cargo test)
- `scripts/{run_default.sh,compare_artifacts.py,build_metrics.py,verify_w114.py}`

```
# candidate release build (no env gates)
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w114-target-cand \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa

# ordinary default pins (taskset 0-255 nice -n 10; -v omitted, unflagged shape)
scripts/run_default.sh <tag> <xsa-binary> <workdir> RAW MAP REF_INDEX
# 100 MB: /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/{raw,map}
# 1 GB:   /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/{raw,map}
# 10 GB:  /mnt/nvme2n1/erikg/pf-10gb.txt + /mnt/nvme2n1/erikg/pilemap100

# Route-only plan-native arms (helper binaries from the matching bundle)
# 1 GB (40-CPU pinned): <bundle>/range_fragment plan-native RAW <1g-columns> 160 1073741824 1073741824 142 10000006 plan.txt
# 10 GB (256-CPU):      <bundle>/range_fragment plan-native /mnt/nvme2n1/erikg/pf-10gb.txt <10g-columns> 256 1073741824 1073741824 512 100000000 plan.txt

# artifact parity
scripts/compare_artifacts.py <base-scratch> <cand-scratch>

# gates/units (100 MB columns)
COL=/mnt/nvme1n1/erikg/w111/cand-100m/scratch/.xsa-pfp-09e4e778c8b3b753/columns
python3 xsa/tests/route_lookahead.py XSA --skip-synthetic --columns $COL
python3 xsa/tests/parallel_route_refine.py XSA --columns $COL
python3 xsa/tests/wide_lane_accounting_gate.py XSA --columns $COL
python3 xsa/tests/paged_parallel_construction_gate.py XSA --columns $COL
python3 xsa/tests/paged_construction_route_gate.py XSA --columns $COL
python3 xsa/tests/paged_route_directory_gate.py XSA --columns $COL
python3 xsa/tests/paged_capacity_arm_gate.py XSA --columns $COL
python3 xsa/tests/default_fast_stack_guard.py

python3 scripts/build_metrics.py
python3 scripts/verify_w114.py   # W114_VERIFY checks=95 failures=0
```
