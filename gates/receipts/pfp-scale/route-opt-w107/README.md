# W107 — Route resolve-memo and encode job ordering (ordinary default byte path)

Base: `main` `84297524b520f0524ddd37298b60df3beafe432a` ("receipt: W106
merged-main pins exact; update one-day tracker and start Route lane"). Isolated
worktree; one writer; **no push/merge**. Scope was the ordinary default byte
`xsa build` Route performance only: no token/XSTK2/A10/A10-plan edits, no hidden
flags/env opt-ins or alternate product paths, no guard evasion, no 100 GB run,
no Pile/serving/scale work. Every build and arm ran under `env -i` with no
`XSA_BUILD_*`, no `PFP_*` and no `ONE_EXPANSION_*` variables. All changes are
unconditional default-path work; exact byte pins, plan bytes, credit/geometry
counters and range/refine invariants are preserved.

## 0. Result in one paragraph

A temporary thread-local timer profile of the default 10 GB Route build (the
W92/W106 100 GB ledger has Route at 1,730 s, the next largest untouched stage)
attributed almost all Route CPU to random per-posting column lookups and the
mapped payload sink. `BasicRoute::resolve_spans` was 37% of Route CPU at 10 GB
(`pages.locate` 829 s, `v.spans` 2,746 s, `after_heads` 112 s over 15.86e9
calls), and 22.3% of those calls are a repeated rank of the immediately
preceding posting (consecutive offsets of one phrase occurrence, whose tokens
are strictly increasing). W107 adds a bounded O(1)-per-lane/task **SpanMemo**
that reuses the proved `locate` result for a repeated page and the proved
`span`/frequency for a repeated rank, and runs the unchanged live batched lookup
for every other token. W107 also orders the refine lookahead encode jobs by
source posting count descending (stable, deterministic) so one long
`(split, lane)` stripe is not left as the last batch straggler (in-region
effective parallelism 211.6 → 237.0 of 256 threads in a 10 GB probe; job
outputs are per-stream independent so bytes are unchanged). Measured on paired
Route-only default-geometry arms (same columns/inputs, recorded shared-host
load): 1 GB refine decode **0.3965 → 0.3585 s (0.904x)**, refine encode
**0.3659 → 0.3060 s (0.836x)**, refine total **0.9000 → 0.8003 s (0.889x)**,
CPU **-9.7% / -8.4%**; 10 GB refine decode **17.215 → 16.205 s (0.941x)**,
refine encode **16.156 → 14.615 s (0.905x)**, refine total **34.393 → 31.954 s
(0.929x)**, CPU **-7.6% / -6.1%**, root encode 0.978x (-1.8% CPU). All exact
pins are unchanged: 100 MB `ee8d83b1…`/91,598,584 B, 1 GB `5aa10bac…`/
846,903,896 B, 10 GB `5f133df3…`/7,780,454,408 B, external `cmp_rc=0` on every
ordinary-default arm; all five compact columns are identical base vs candidate
and equal the shipped pins; 10 GB plan `a25d7b66…`, 1 GB plan `2cafff0f…` and
100 MB plan `84dab417…`/`c2811632…` are byte-identical base vs candidate; every
credit/geometry counter (`credit_peak`, windows, waves, splits, jobs) is
identical; all Route/wide/paged gates, named refusals and C++ units pass
(`ROUTE_STAGING_TEST_PASS … memo=ok`), cargo test gives the same 145 passed /
5 pre-existing failures / 2 ignored as merged main. Honest 100 GB projection
(no 100 GB run): Route build **~1,600–1,635 s (0.925–0.945x)**, saving
**~95–130 s** of W92's 1,730 s; one-day remains blocked by roughly
**~0.9–1.1 ks** after the merged W105/W106 lanes.

## 1. Changes (source diff: 2 files, +144/-15)

| file | change |
|---|---|
| `xsa/runtime/rolling/finite_route64.hpp` | Adds `SpanMemo` (6 U fields, one per lane/task) and rewrites `resolve_spans` to reuse a repeated page's `(rank, offsets base)` and a repeated rank's `(span p/len, after_head frequency)` while keeping the unchanged staged `v.spans`/`v.after_heads` batch for all miss ranks; every one of the 9 call sites (classify chunked/non-chunked, lookahead main chunked/non-chunked, stop chunked/non-chunked, encode visit, parallel-refine classify/encode) owns one memo for its lane/task/job. Adds `ParallelJob::src` (source posting count) and a stable descending sort of the refine lookahead jobs before batching. |
| `xsa/tests/route_read_staging_test.cpp` | Adds `resolve_memo_checks`: a minimal View surface over a real `Pages` table (7 ranks, owned 40 → base page + extra page each) that compares `resolve_spans` with a memo against the live `locate`/span/frequency lookup for full 32-token batches, 7-token boundary-crossing streams and single-token streams, and checks the no-rows encode path; PASS line now carries `memo=ok`. |

No layout, band, token, posting byte, plan byte, journal/tail/chi format,
option, default geometry, grant, target, credit formula, window constant or
builder changed. `SpanMemo` is O(1) per lane/task (48 bytes), not
corpus-proportional; the job sort only reorders independent per-stream encode
jobs. The temporary profile instrumentation and env probes were not committed.

## 2. Identity, build and exact gates

Fresh ordinary default builds (`env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin
HOME=/home/erikg CARGO_TARGET_DIR=/tmp/w107-target-<base|cand> cargo build
--release --locked --manifest-path xsa/Cargo.toml -p xsa`):

| identity | base | candidate |
|---|---|---|
| build wall / max RSS | 5:34.98 / 3,905,048 KiB | 6:34.48 / 3,882,084 KiB |
| `xsa version --json` | `git=84297524 dirty=false source_sha256=a7b690d6… bundle=7f581b9c…` | `git=84297524 dirty=true source_sha256=92a3df34… bundle=bcc2821b…` |
| binary SHA-256 | `641a90a44e37cf9bab94019aaaf176530026c33ff8bbb0b4e4edddb7ef009b85` | `394aea1136ca8383de15b58cf4788efc6ae8561ab3e1a5ecb2269a54964a832e` |
| bundle `MANIFEST.sha256` | `7f581b9c43010df3503aa3add319bc572fb977c06573c9e80c93faf50942da49` | `bcc2821bb6901e27736ca6a7fedc9c2828e3af6bc026814ab9100af3b9c102ff` |

The candidate `source_sha256`/bundle differ only by the two-file diff
(`identity/source-diff.patch`); features, stage count (12) and the ordinary
default build shape are unchanged (no `XSA_BUILD_*`/`PFP_*`/`ONE_EXPANSION_*`).

### 2.1 Exact pins and compact columns (ordinary default `xsa build RAW --docs-map MAP -T SCRATCH -o OUT`, `taskset -c 0-255 nice -n 10`)

| fixture | base pin / bytes | cand pin / bytes | cmp_rc | columns base == cand == shipped pin |
|---|---|---|---:|---|
| 100 MB (`real-v10-map100`) | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` / 91,598,584 | identical | 0 / 0 | `3df1eb19/883a2394/a514dc3a/c39cba9b/4c1799b5` |
| 1 GB (`rolling-build-1g`) | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` / 846,903,896 | identical | 0 / 0 | `6d4b3e6e/5263070b/8c4c96e7/3fef67bd/12ed89a2` |
| 10 GB (`pf-10gb`) | `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7` / 7,780,454,408 | identical | 0 / 0 | `99a67029/17781cbf/49a0c7ed/861d6002/1d372751` |

Columns are (parse.u64, typemeta, inverse, histogram, vocab). Range plans are
byte-identical base vs cand at every scale: 100 MB `84dab417549563c19de0e09261…`,
1 GB `2cafff0fb902cac74e8c72f444650a99aed8c1bc3c37ad960f64c6146a0877f8`, 10 GB
`a25d7b66de28f100faea8f56d4de5f35128f4c4ca4f354732f99e2a812c750dd` (the W79/W85
10 GB pin and the 100 MB `route_lookahead.py` `c2811632…` pin in the gates).
Scratch bytes differ only by log tail: 100 MB 368,111,350 → 368,111,355 B; 1 GB
3,549,280,590 → 3,549,280,585 B; 10 GB 33,710,043,039 → 33,710,043,177 B.

Deterministic Route geometry/credit counters are identical base vs cand on the
1 GB and 10 GB default runs (e.g. 10 GB `PFP_ROUTE_LOOKAHEAD parents=153
stops=23 digit_fallbacks=130 extra_decodes=23 max_children=171`;
`PFP_ROUTE_PARALLEL mode=lookahead team=256 pool=256 credit_budget_min=
1017905104 credit_peak=438448128 waves=3 max_wave=128 window=8 windows=22
extent_reserve_peak=839751288 splits=173 jobs=44288`;
`refine_splits=173 refine_offsets=7081818604 census_bytes=39746061935`).

## 3. Profile: where ordinary-default Route work is (10 GB)

Raw line and probe logs: `logs/profile/instrumented-10g-stderr.log`,
`logs/profile/probe2-*.log`; summary `logs/profile/profile-breakdown.txt`.
Temporary instrumentation (not in the diff): per-32-posting callback timers,
`W107_STOP_AFTER_ROOT` early exit, `W107_NORELEASE`/`W107_NOSINK`/`noput` root
encode probes and a per-batch encode timing probe.

10 GB base Route: `root_census 0.7 s`, `root_plan 0.3 s`, `root_encode
12.5–13.2 s` (2.06–2.19k CPU-s, 158–165 avg cores), `refine 33.8–34.8 s`
(decode 17.0–17.4 s / 4.02–4.15k CPU-s / 238–241 cores; encode 15.7–16.3 s /
2.50–2.69k CPU-s / 164–174 cores).

- `resolve_spans`: `pages.locate` 828.8 s, `v.spans` 2,745.7 s, `after_heads`
  111.9 s (15.859e9 calls). Same-rank-as-previous within batch: 3.426e9 /
  15.351e9 = **22.3%**; same-page: ~11%.
- refine decode: lookahead main 6.453e9 postings (resolve 1,592 s, digits
  722 s, histogram 74 s, EF decode 134 s); stop pass 1.696e9 (resolve 392 s,
  digits 131 s); classify 0.629e9 (resolve 183 s, digits 43 s); chunk bounds
  20.9 s; witness sample ~66–70 CPU-s (mostly OpenMP spin on the stage clock).
- refine encode: 7.082e9 postings — resolve 1,618 s, route 478 s (mode-0 digit
  read 365 s over 5.386e9 postings, mode-1/2 witness compare 113 s over
  1.696e9), put_sink 628 s, EF decode 174 s, munmap 1.6 s.
- root encode isolation probes (10 GB, CPU-s): normal 2,127; release detached
  1,688; sink memcpy+faults skipped 868; put_sink skipped 222 → heads/offsets
  loop ~222, encoder state ~646, mapped sink memcpy+write-faults ~820, bounded
  whole-mapping `MADV_DONTNEED` release ~440 (6 calls; W85 measured ~0.38 s
  wall on a quiet host; the probes ran under host load 80–180). A 32-token
  per-band burst-buffer experiment (2,086 CPU-s) showed the encoder state is
  not the root-encode bottleneck and was **rejected** (not in the change).
- refine encode job ordering probe (10 GB, 22 batches / 44,288 jobs): sum of
  batch walls 13.194 → 12.773 s and average in-region effective parallelism
  211.6 → 237.0 of 256 threads with source-count descending order; batch count
  and `credit_peak` unchanged.

## 4. Paired measurements (shared host; loadavg recorded per arm)

All pairs ran sequentially on the same host/inputs with the same binaries; no
other W107 benchmark ran concurrently. Pins, plan bytes, counters and columns
are deterministic; wall/CPU are shared-host observations, not quiet-window
claims. Route-only arms use the standalone `range_fragment plan-native RAW COLS
WORKERS GRANT CAP RANGES TARGET PLAN` shape (same Engine/Route construction as
the default range-fragment session, same plan bytes, exits before
Wires/Run/fold/assembly) with prebuilt W106 columns.

### 4.1 Route-only default-geometry pairs

1 GB (`workers=160, ranges=142, target=10000006, grant=cap=1 GiB`; two
alternating pairs; load 28.5–69.0 before/after):

| quantity | base mean | cand mean | ratio |
|---|---:|---:|---:|
| `root_encode_s` | 1.1459 s | 1.1044 s | 0.964x (-3.6%) |
| `refine_s` | 0.9000 s | 0.8003 s | **0.889x (-11.1%)** |
| — `refine_decode_s` | 0.3965 s | 0.3585 s | 0.904x |
| — `refine_encode_s` | 0.3659 s | 0.3060 s | **0.836x (-16.4%)** |
| `root_encode_cpu_s` | 111.20 | 108.43 | 0.975x |
| `refine_decode_cpu_s` | 59.96 | 54.13 | **0.903x (-9.7%)** |
| `refine_encode_cpu_s` | 45.58 | 41.73 | **0.916x (-8.4%)** |
| `refine_encode_avg_cores` | 124.6 | 136.4 | +9.5% |
| plan sha | `2cafff0f…` | `2cafff0f…` | exact |

10 GB (`workers=256, ranges=512, target=100000000, grant=cap=1 GiB`; two
alternating pairs; load 17.8→156.8, 156.8→205.2, 205.2→192.3, 192.3→193.0):

| quantity | base mean | cand mean | ratio |
|---|---:|---:|---:|
| `root_encode_s` | 13.0556 s | 12.7723 s | 0.978x (-2.2%) |
| `refine_s` | 34.3926 s | 31.9541 s | **0.929x (-7.1%)** |
| — `refine_decode_s` | 17.2150 s | 16.2053 s | 0.941x (-5.9%) |
| — `refine_encode_s` | 16.1564 s | 14.6146 s | **0.905x (-9.5%)** |
| `root_encode_cpu_s` | 2,088.0 | 2,049.6 | 0.982x (-1.8%) |
| `refine_decode_cpu_s` | 4,113.3 | 3,799.9 | **0.924x (-7.6%)** |
| `refine_encode_cpu_s` | 2,654.2 | 2,493.3 | **0.939x (-6.1%)** |
| `refine_encode_avg_cores` | 164.3 | 170.6 | +3.9% |
| plan sha | `a25d7b66…` | `a25d7b66…` | exact |
| `credit_peak` / windows / splits / jobs | 438,448,128 / 22 / 173 / 44,288 | identical | exact |
| minor faults (`minflt`) | 10.07M / 9.63M | 8.82M / 9.69M | -4.8% mean (fewer lookups) |

### 4.2 Ordinary default full `xsa build` arms (pins + honest contention caveat)

| fixture | wall base→cand | user+sys CPU base→cand | max RSS KiB base→cand | Route phases (base → cand) | load1 before→after |
|---|---|---|---|---|---:|
| 100 MB | 15.96 → 15.82 s | 184.02 → 183.49 s | 3,254,216 → 3,259,552 | serial resident-postings fallback (`route_s 1.260 → 1.343`, `refine 0.609 → 0.589`; unchanged path) | 15.2→18.2 / 18.2→19.7 |
| 1 GB | 75.04 → 74.64 s | 3,464.82 → 3,653.59 s | 49,961,228 → 49,995,236 | `route_s 2.330 → 2.212`, `refine 0.839 → 0.765`, `refine_decode 0.370 → 0.353`, `refine_encode 0.332 → 0.278`, `root_encode 1.076 → 1.066` | 18.8→43.0 / 43.0→49.8 |
| 10 GB | 1,022.81 (17:02.81) → 1,069.74 s (17:49.74) | 88,799.19 → 86,863.72 s | 233,002,144 → 232,878,484 | `route_s 97.60 → 69.29`, `root_encode 54.70 → 35.36`, `refine 40.75 → 31.64`, `refine_decode 19.68 → 16.82`, `refine_encode 19.99 → 13.74` | 43.1→33.9 / 30.4→31.8 (peak 200+ during the base Route) |

Full-arm wall/CPU deltas are **contended shared-host observations**, not
controlled speedups: the 10 GB base Route ran while the host load peaked near
200 (root encode only 17.3 avg cores) and the candidate Route ran at load
~130–190 (23.4 avg cores), so the full-run Route wall ratio is not a valid
speedup claim; the controlled Route-only pairs in §4.1 and the deterministic
pins/counters are the primary measurement. The 1 GB full command's whole-CPU
was 5.4% higher for the candidate while its helper Route phases were lower
(load rose 19→44 before the candidate arm); prep/vocab/Route variance and host
load dominate that shape.

## 5. Exactness and validation

- **Pins**: 100 MB / 1 GB / 10 GB pins and external `cmp_rc=0` on every base
  and candidate ordinary-default arm; columns byte-identical (§2.1).
- **Gates** (`logs/gates/*.log`, all rc 0, candidate bundle):
  `route_lookahead.py --skip-synthetic --columns <100m>` (`PASS route
  lookahead: plan_sha=c2811632… checks=21 synthetic=0`, includes L=64/128/256,
  pool 1/4/16, credit/extent/bins/generation arms and all named refusals —
  both chunked and non-chunked decode paths are exercised and compared);
  `parallel_route_refine.py` (`PASS … arms=15 checks=14 plan_sha=c2811632…`);
  `wide_lane_accounting_gate.py` (`PASS … arms=16 checks=13
  plan_sha=d7a7c4f0…`); `paged_parallel_construction_gate.py` (`PASS … arms=28
  checks=28`); `paged_construction_route_gate.py` (`PASS … arms=18 checks=18`);
  `paged_route_directory_gate.py` (`PASS … arms=18 checks=18`);
  `paged_capacity_arm_gate.py` (`PASS … arms=8 checks=8`);
  `default_fast_stack_guard.py` (`DEFAULT_FAST_STACK_GUARD_PASS gates=5
  default_unconditional=1 opt_in=0 …`).
- **C++ units**: `ROUTE_STAGING_TEST_PASS cases=8 batch_credit=ok tails=ok
  mapped=ok digits=ok memo=ok failures=0` (new memo equivalence cases),
  `WIDE_LANE_TEST_PASS`, `PAGED_PARALLEL_TEST_PASS`,
  `PAGED_CONSTRUCTION_TEST_PASS bands=347 pages=6`,
  `PAGED_ROUTE_DIRECTORY_TEST_PASS bands=1247 pages=20`.
- **Cargo tests** (`logs/tests/cargo-test.log`): `cargo test --release --locked
  --manifest-path xsa/Cargo.toml -p xsa` → 145 passed, 5 failed, 2 ignored —
  the same five pre-existing baseline failures as merged main
  (`build_pfp::forward::tests::forward_dense_starts_giant_and_end`,
  `chain::tests::finish_as_gb_parses_and_defaults`,
  `chain::tests::skip_fit_check_is_the_flag_and_allow_infeasible_is_a_silent_alias`,
  `chain::tests::wit_ram_over_the_memory_cap_is_refused`,
  `qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2`);
  0 new failures.
- No guard evasion: no env/flag/product-path change, no new artifact or scratch
  file shape, `default_fast_stack_guard` passes, and no range/credit/window
  constant changed.

## 6. Honest 100 GB projection (no 100 GB run)

W92 ordinary-default 100 GB Route build: **1,730.174 s** (`view 192.9`, `route
1,534.2 = root_census 5.38 + root_plan 0.40 + root_encode 258.08 + refine
1,259.31`, refine decode 502.68 s / 109,769 CPU-s @ 218 cores, refine encode
742.44 s / 70,061 CPU-s @ 94 cores, root encode 258.08 s / 25,956 CPU-s @ 101
cores). Applying the measured Route-only ratios conservatively:

- refine total: 1 GB 0.889x, 10 GB 0.929x → **~0.91–0.93x** of 1,259.3 s =
  **~1,146–1,171 s** (save ~88–113 s); the same 22.3% same-rank hit rate was
  measured at 10 GB and the same SpanMemo covers decode main/stop/classify and
  encode resolve, so the CPU reduction transfers with posting volume.
- root encode: 1 GB 0.964x, 10 GB 0.978x → **~0.965–0.98x** of 258.1 s =
  **~249–253 s** (save ~5–9 s).
- unchanged: view 192.9 s, root census 5.4 s, root plan 0.4 s, space 4.3 s,
  misc ~11 s.
- **Route build projects ~1,600–1,635 s (0.925–0.945x, saving ~95–130 s)** vs
  W92 1,730 s. Composing with the merged W105/W106 projections (W105 full
  ~7.84–8.04 ks before W106; W106 prep ~1.32–1.48 ks) leaves an ordinary
  default 100 GB projection of roughly **~7.7–7.9 ks**, still above the
  6,606 s one-day budget by **~0.9–1.1 ks**. No one-day or Pile claim follows.

This lane does not reach the 10–20% Route target at 10 GB/100 GB: the
remaining Route CPU is dominated by unavoidable random column lookups per
posting (`v.spans` three dependent loads, `v.locate`, random text digit reads)
and the mapped-payload sink writes; removing the second (encode) resolve pass
would require a per-window routing side array (window postings × 2 B ≈ 0.64–0.73
GB at 10/100 GB), which exceeds the existing lookahead credit accounting and
needs a separately approved bounded-credit design.

## 7. Residual risks / next steps

1. **No 100 GB run** (lane instruction); all 100 GB numbers are arithmetic from
   paired 1 GB/10 GB Route arms plus W92 counters.
2. **Shared-host load**: host load varied 17–205 during the arms; the 10 GB
   full pair's Route wall ratio is confounded (base Route ran at load ~200), so
   the controlled Route-only pairs (§4.1) and deterministic pins/counters are
   the evidence. The 10 GB plan-only pairs themselves also straddled high load
   (156–205) during the second half of each pair; CPU-s reductions (-6 to
   -8%) are consistent across both pairs and the 1 GB pair (-8 to -10%).
3. **SpanMemo is O(1) per lane/task and exact by construction**: it only reuses
   results for a page/rank equal to the immediately preceding token, relying on
   the EF token streams being strictly increasing (page/rank non-decreasing).
   The new unit test covers full/boundary/single-token streams and the no-rows
   encode path; the 100 MB/1 GB/10 GB pins and the 21-check lookahead gate
   exercise both chunked and non-chunked paths.
4. **Encode job ordering** changes only the independent per-stream job order.
   Batch partitions can differ for shapes where a window's summed encoder
   `per` exceeds the credit cap; the default 10 GB/100 GB geometry stays one
   batch per window (`encode_batches == windows`, `credit_peak` identical).
5. **Not touched**: prep/vocab (W106), Wires+Run (W105), fold/assembly/post-tail
   (W108), view, tokens/XSTK2/A10, Lean, and the one-day activation policy.

## 8. Receipt contents and reproduce

- `README.md`, `commands.txt`, `metrics/metrics.json`
- `scripts/{run_default_arm.sh,run_plan_pair_1g.sh,run_plan_pair_10g.sh,build_metrics.py,verify_w107.py}`
- `identity/` (versions, binary/bundle SHA-256, bundle paths, source diff,
  build logs/times, git head)
- `logs/plan-1g/`, `logs/plan-10g/` (paired Route-only arms: GNU time, load,
  result, stderr, plan sha)
- `logs/full/{base,cand}-{100m,1g,10g}/` (GNU time, load, index sha/size,
  cmp_rc, rc, scratch bytes, `route-phases.txt`, `plan.sha256`, coordinator
  stderr)
- `logs/gates/` (Route/wide/paged/default-guard gates and C++ units)
- `logs/tests/cargo-test.log`
- `logs/profile/` (instrumented 10 GB Route profile and root-encode probes;
  instrumentation not in the diff)

```
# default builds (no env gates)
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w107-target-cand \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa

# exact full pins (fresh scratch, taskset 0-255 nice -n 10)
scripts/run_default_arm.sh <xsa> <tag> <workdir> RAW MAP REF 0-255 10
# 100 MB: inputs/real-v10-map100-S4bZm0; 1 GB: rolling-build-1g-U4MRhu/in;
# 10 GB: /mnt/nvme2n1/erikg/pf-10gb.txt + pilemap100

# Route-only plan pairs (standalone range_fragment from the same source)
scripts/run_plan_pair_1g.sh  base-1 /path/to/base/range_fragment
scripts/run_plan_pair_10g.sh cand2-1 /path/to/cand/range_fragment

# gates/units (100 MB columns)
COL=/mnt/nvme1n1/erikg/w75/full100m_w75/scratch/.xsa-pfp-09e4e778c8b3b753/columns
python3 xsa/tests/route_lookahead.py XSA --skip-synthetic --columns $COL
python3 xsa/tests/parallel_route_refine.py XSA --columns $COL
python3 xsa/tests/wide_lane_accounting_gate.py XSA --columns $COL
python3 xsa/tests/paged_parallel_construction_gate.py XSA --columns $COL
python3 xsa/tests/paged_construction_route_gate.py XSA --columns $COL
python3 xsa/tests/paged_route_directory_gate.py XSA --columns $COL
python3 xsa/tests/paged_capacity_arm_gate.py XSA --columns $COL
python3 xsa/tests/default_fast_stack_guard.py
g++ -std=c++20 -O2 -fopenmp -DPFP_PARALLEL_ROUTE_REFINE -DPFP_PAGED_ROUTE_DIRECTORY \
  -DPFP_WIDE_LANE_ACCOUNTING -I xsa/runtime -I xsa \
  -o /tmp/route_read_staging_test xsa/tests/route_read_staging_test.cpp

python3 scripts/build_metrics.py
python3 scripts/verify_w107.py   # W107_VERIFY_PASS
```
