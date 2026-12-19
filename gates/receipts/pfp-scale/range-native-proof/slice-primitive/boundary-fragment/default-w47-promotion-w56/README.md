# W56: W47 <4h 100 GB fast stack promoted to the unconditional default raw build

Base: `main` `f3f4abc8` (W47 merged), rebased onto current `main` `f972adf0`
(W48 Route encode read staging, W50 carry-free prototype and W49 bounded
Wires+Run overlap + parallel grid certificate merged). Isolated worktree; one
writer; **no push/merge**; no Emender/Tier-2/Architecture-B edits; no accepted
M5/W37/W44/W45/W46/W47/W48/W49/W50 artifact was modified or deleted. Promotion
commit: `609bc704`.

Operator ruling (supersedes prior no-default/gated policy): "we just ran 100gb in
less than 4 hours. I WANT THAT VERSION TO BE THE ONLY BUILD TYPE WE DO AND
UPDATES HERE TO IMPROVE IT BUT NOT BE GATED BY SOME FLAG."

## 0. What changed

1. **Five W47 compile flags are unconditional in the ordinary build.**
   `xsa/build_tools.py` always defines `-DONE_EXPANSION_PROTOTYPE`,
   `-DPFP_PARALLEL_ROUTE_REFINE`, `-DPFP_COMPRESSED_CHI_CHUNKS`,
   `-DPFP_PAGED_ROUTE_DIRECTORY` and `-DPFP_WIDE_LANE_ACCOUNTING`;
   `xsa/build.rs` no longer watches any of their opt-in env names.
2. **Their runtime behavior is on with no env, including W48 and W49.**
   - one-expansion grid/chi path: `oe_enabled=true; oe_proto=true` in
     `range_fragment.cpp`; the chi-only writer always resolves the one-expansion
     capsule (`ONE_EXPANSION_RANGE_ID` is the helper's internal range identity,
     not an operator gate). W48 encode read staging (`decode_span_batch_mem` /
     `layout_read_ranges` phases R/W) is inside the unconditional lookahead
     path. W49 bounded Wires|Run overlap and the parallel grid certificate are
     inside the unconditional one-expansion two-pass path and marked
     `PFP_WIRES_RUN_POLICY ... default_activation=ACTIVE`.
   - compressed chi chunks: `chi_chunks::runtime_enabled()` returns true; a
     stale `PFP_COMPRESSED_CHI_CHUNKS=0`/non-1 value is refused.
   - parallel Route refine: `parallel_route_refine_enabled()` returns true;
     lookahead defaults to `L=128`, `G=3`, `bin_cap=513` (`PFP_ROUTE_LOOKAHEAD`,
     `_GENERATIONS`, `_BINS` remain bounded tuning controls; zero/over-cap
     values refuse).
   - paged Route directory/construction: `paged_route_directory_enabled()`
     returns true; adaptive `PFP_ROUTE_CONSTRUCTION_POLICY` frontier/page/work
     and `PFP_ROUTE_DIRECTORY` publish/final are active; stale `=0`/invalid
     values refuse.
   - W46 wide-lane accounting: `wide_lane_accounting_enabled()` returns true;
     `PFP_WIDE_LANE_POLICY ... default_activation=ACTIVE`, adaptive
     frontier/page/work accounting and `pool=team`; stale `=0`/invalid values
     refuse.
   - fused W40-W43 env prototypes remain OFF/refused: setting
     `ONE_EXPANSION_FUSED_OVERSIZE=1` or `ONE_EXPANSION_FUSED_MULTIRANGE=1`
     refuses `PFP_WIDE_LANE_REFUSED kind=policy_conflict`.
   - all named credit/corruption/version refusals are preserved.
3. **W47 geometry promoted for the ordinary raw path (adaptive, not fixed width).**
   `groups = clamp(n / 6_250_000, 1, 512)`;
   `workers = clamp(max(4, groups), 1, min(affinity, 256))` without `-j`;
   `lanes = min(groups, workers, min(affinity, 256))`;
   `grant <= 1 GiB/lane`; target request `clamp((n+1)/100, 1 MiB,
   100,000,000)`, then the helper clamps the effective target to `3/4` of lane
   slots (`RANGE_NATIVE_PLAN_CAPACITY`). Small archives stay small (`groups=1`,
   `workers<=4`, `lanes=1`); 100 GB on 256 vCPUs selects 512/256/256.
   `xsa/tests/default_fast_stack_guard.py` enforces the unconditional default
   shape (not opt-in), the geometry constants, W48/W49 default presence and the
   retired raw legacy fallback.
4. **Legacy/raw fallback retired as a product build type.**
   `XSA_BUILD_RANGE_FRAGMENTS=0` is removed (a stale value cannot disable the
   fast stack). Raw `--shards/--bands`, `--range-summaries`, `--scanners`,
   `--consumers`, `--naming=typed` and explicit `XSA_M20_LOOKUPS` are refused
   by name instead of silently switching routes. Non-raw adapters (`--agc`,
   `--dataset`, `--input FILE|DIR`) remain compatibility routes materializing a
   dataset; they are not a selectable raw build type.

## 1. Clean default-build identity (no XSA_BUILD_* or PFP_* gate env)

Fresh `CARGO_TARGET_DIR=/tmp/w56-target-final`, clean worktree at promotion
commit `609bc704` (`dirty=false` at build; receipt files were added only after
identity capture):

```
cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

| identity | value |
|---|---|
| `xsa version --json` | `version=0.1.0 git=609bc7045e44a55c790b46633e30d9fd90d6e676 dirty=false source_sha256=c300cecf08fe31c29bea3314ad46424632d70209cba79411164458decdb7d3b0 bundle=d8bf67123ee731dfb811944615b11b6a5f82baf661fd932be67544caec85da33` |
| binary SHA-256 | `d7e2f8f85daa9e3cf36f812f5606204ac85f8dadfa1fcd5911b817205817ee53` |
| features | `consumers:present,naming:msd_radix,plans:present,resume:present,rows:file_backed,session:present,shards:present,typed_naming:present,vocab:present`, 12 stage hashes |
| guard | `DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0 raw_legacy_fallback=0 lookahead_default=128 max_lanes=256 groups_cap=512 grant_cap=1073741824 target_max=100000000 w48_read_staging=1 w49_wires_run_overlap=1` |

Every build/preflight/run below used `env -i PATH=/usr/bin:/bin HOME=/home/erikg`
with no `XSA_BUILD_*`, no `PFP_*` runtime gate env, no `ONE_EXPANSION_*` env, no
`--pfp` and no internal `--range-native-*` flags.

## 2. Ordinary default exact pins (fresh scratch, taskset -c 0-255)

Command shape (exact per-arm command in `logs/<arm>/command.txt`):
`xsa build RAW --docs-map MAP -T SCRATCH -o INDEX`. No environment flags, no
`--pfp`, no internal flags. `100m-overlap-64m` adds only the ordinary `-m 64M`
memory grant to force the all-oversize W49 overlap regime.

| arm | pin / size | rc | wall s | CPU s | max RSS KiB | geometry | ranges |
|---|---|---:|---:|---:|---:|---|---:|
| full 100 MB | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` / 91,598,584 B **exact** | 0 | 29.09 | 292.10 | 3,150,616 | groups 16 / workers 16 / lanes 16, 1 GiB grant | 16 |
| full 1 GB | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` / 846,903,896 B **exact** | 0 | 128.66 | 5,429.58 | 47,857,464 | groups 160 / workers 160 / lanes 160, 1 GiB grant | 142 |
| 100 MB W49 overlap arm (`-m 64M`) | `ee8d83b1...` / 91,598,584 B **exact** | 0 | 24.55 | 253.46 | 1,352,120 | groups 16 / workers 16 / lanes 16, 64 MiB grant | 16 |

Feature/contract evidence (full details in `logs/<arm>/key-*.txt`):
- `PFP_WIDE_LANE_POLICY ... default_activation=ACTIVE`;
  `PFP_ROUTE_CONSTRUCTION_POLICY wide_lane=1 frontier_source=adaptive
  page_source=adaptive`; `PFP_ROUTE_DIRECTORY phase=publish` and `phase=final`
  with `plan_builds=1`.
- one-expansion grid is primary: 100 MB `checked=16 primary_wires=16 fallback=0
  ownership=1 position_reads=0 rows=100000504`; 1 GB `checked=142
  primary_wires=142 fallback=0 ownership=1 position_reads=0 rows=1000000666`.
- compressed chi chunks active: `ONE_EXPANSION_WRITER` and
  `ONE_EXPANSION_CHUNK_MERGE` count == ranges; `XSA_FINISH_CHI_CHUNKS` in every
  writer; assembly `XSA_CHI_CHUNKS_LAYOUT`/`XSA_CHI_CHUNK_MERGE`:
  100 MB 462 chunks / 28,103,334 B (raw 237,730,776 B), 1 GB 4,401 chunks /
  368,794,637 B (raw 2,266,375,416 B); raw==unique, overlaps=0.
- 1 GB parallel lookahead + W48 staging active: `PFP_ROUTE_LOOKAHEAD
  mode=first_divergence L=128 generations=3 bin_cap=513`; `PFP_ROUTE_PARALLEL
  mode=lookahead team=160 pool=160 ... fallback=0`; `PFP_ROUTE_OCCUPANCY ...
  refine_encode_batches=2 refine_encode_threads_min=160
  refine_encode_direct=0 refine_encode_avg_cores=137.70`.
- W49 overlap is active by default in the all-oversize regime: the ordinary
  `100m-overlap-64m` arm logs `PFP_WIRES_RUN_POLICY version=1 schedule=lpt
  lanes=16 ranges=16 ready_credit=16 scan_window=16 cert_threads=16 stream=1
  bounded_queue=1 default_activation=ACTIVE`, `RANGE_FRAG_OVERLAP ranges=16
  lanes=16 scans=16 emits=16 rows=100000503 order_calls=166 order_desc=95434516
  expand_rows=100000503`, and `RANGE_FRAG_OVERLAP_PHASES ... stream_wall_s=
  16.566629 ... lane_occupancy=0.797301 ... overlap_s=0.050170 ...`; its W48
  staging is also active (`refine_encode_batches=7 refine_encode_direct=0`).
  The unfixed 100 MB/1 GB default arms retain all ranges (`nonoversize`), so
  W49 correctly logs `PFP_WIRES_RUN_FALLBACK reason=nonoversize` with the
  retained two-pass schedule and `stream=0`; the parallel grid certificate is
  active in both cases (`PFP_WIRES_RUN_CERT parallel=1 threads=...`).
  (100 MB default is 16/16/16 with a 1 GiB grant, so as in W47 its small
  geometry takes `PFP_ROUTE_PARALLEL_FALLBACK reason=resident_postings`; 1 GB
  and the 64 MiB overlap arm run parallel lookahead.)
- `RANGE_NATIVE_CAPACITY`/`RANGE_NATIVE_POOL` show `grant=1073741824` (or
  67,108,864 on the overlap arm), wide one-thread-per-lane accounting, and
  `pool=team`; adaptive construction frontier (`1024` 100 MB, `1622` 1 GB) and
  page cache (`2` pages each) match the W46 adaptive formula.
- contexts: 100 MB 16/16, 1 GB 142/142 and overlap arm 16/16 `SIDEBAND_TIME` +
  `text_at_calls=0`.
- journal: all three arms `xsa-range-fragment-v4`, `state=complete`,
  `writer_mode=chi-only`, `tail_contract=xsa-range-tail-v2`, groups count ==
  ranges, all `groups.ndjson` records `chi-only` with no `group` key, zero group
  artifacts, zero spool/scratch leftovers (`rows.*`, `sideband.*`,
  `*.transport`, `*.runs`, `*.chi-*`, `*.merge-tmp`, `*.tmp`, `*.temp`,
  `.route-dir-*`) and `state/` empty (`logs/<arm>/journal-checks.txt`).

## 3. Tests, refusals and resume

All Python gates below were rerun against the final `609bc704` binary with the
unconditional default build; no gate env was set.

- `xsa/tests/default_fast_stack_guard.py`: PASS (`w48_read_staging=1
  w49_wires_run_overlap=1`).
- `xsa/tests/wide_lane_accounting_gate.py`: `PASS ... arms=16 checks=13
  plan_sha=d7a7c4f0...` (default no-env wide arm, env=1 compatibility parity,
  explicit adaptive controls, invalid/disable/conflict/credit refusals).
- `xsa/tests/parallel_route_refine.py`: `PASS ... arms=15 checks=14
  plan_sha=c2811632...` (default lookahead, pool/credit/extent determinism,
  stale disable + credit/pool refusals, resident fallback).
- `xsa/tests/route_lookahead.py`: `PASS ... plan_sha=c2811632... checks=21`
  (no-env default L=128/G=3/bin=513, bounded L/G/bin/pool/credit/extent arms
  and refusals; `--skip-synthetic` was used; synthetic checker retained).
- `xsa/tests/paged_route_directory_gate.py`: `PASS ... arms=18 checks=18
  plan_sha=84dab417... digest=04c2982174a58478`.
- `xsa/tests/paged_construction_route_gate.py`: `PASS ... arms=18 checks=18
  plan_sha=84dab417... cons_out=137 window=172032 work=581680`.
- `xsa/tests/paged_parallel_construction_gate.py`: `PASS ... arms=28 checks=28
  plan_sha=c2811632... digest=a2a209472ef249d1`.
- `xsa/tests/paged_capacity_arm_gate.py`: `PASS ... arms=8 checks=8
  plan_sha=84dab417... credits=553032 gain_slots=19789097 gain_credits=86160`.
- `xsa/tests/build_pfp.py`: PASS (ordinary/--pfp bytes identical, stale
  `XSA_BUILD_RANGE_FRAGMENTS=0` cannot leave the fast stack, raw legacy
  selectors refused by name, corrupt/resume/refusal checks).
- `xsa/tests/range_fragment.py`: `PASS range-fragment journal:
  exact=ee8d83b1... groups=4 refusals=plan/Wires/groups/chi/writer-mode/journal/
  group-log`.
- `xsa/tests/one_expansion_primary_test.py` (100 MB, groups=16):
  `ONE_EXPANSION_PRIMARY_PASS ... retained=16 primary_wires=16
  scan_expand_rows=0 replay_rows=100000503 default_stack=1`.
- `xsa/tests/compressed_chi_chunks.py`: unit `CHI_CHUNKS_SELFTEST_PASS ...`;
  default check `CHI_CHUNKS_CHECK_PASS ...` (not re-run after final rebase;
  format code unchanged).
- C++ unit tests compiled from the final source with the promoted default
  gates: `WIDE_LANE_TEST_PASS`, `PAGED_ROUTE_DIRECTORY_TEST_PASS`,
  `PAGED_CONSTRUCTION_TEST_PASS`, `PAGED_PARALLEL_TEST_PASS`,
  `CHI_CHUNKS_SELFTEST_PASS` (108 roundtrips/22 refusals), W48
  `ROUTE_STAGING_TEST_PASS cases=7 batch_credit=ok tails=ok failures=0`, W49
  `WIRES_RUN_TEST_PASS comparisons=ok refusals=ok failures=0`.
- Raw `xsa build` refusal matrix (`logs/refusals.log`): stale `=0` for all five
  runtime envs refuses by name; fused envs refuse
  `PFP_WIDE_LANE_REFUSED kind=policy_conflict`; raw `--shards/--bands`,
  `--range-summaries`, `--scanners`, `--consumers`, `--naming=typed` and
  explicit `XSA_M20_LOOKUPS` refuse by name with no output published.
- Resume: the ordinary 100 MB reissue exercised `BUILD_ALREADY_DONE`, four
  `RESUME_ADOPT stage=` lines, exact pin `ee8d83b1...`, and scratch entry count
  unchanged (1 -> 1) in the earlier final build; `build_pfp.py` re-verified the
  same resume/adopt and corrupt-table/output refusal contract on `609bc704`.
- Lean was not changed (no new Lean invariant); no Lean run needed.
- `cargo test --release --locked -p xsa` (run once after the promotion edits,
  before the W48/W49 rebase): 132 passed, 2 ignored, 4 unrelated existing
  failures in `chain::tests` retired-option parsing and `qlite` consult bits
  (files untouched by this lane); the targeted geometry test and all W56 unit
  tests pass.

## 4. Remaining alternate routes (reported, not presented as selectable)

- Non-raw input adapters (`--agc`, `--dataset`, `--input FILE|DIR`) still
  materialize a dataset and retain `BuildRoute::Legacy` row pipe for
  compatibility; they are not a raw build type and do not accept raw legacy
  selectors as a product route.
- Internal/legacy explicit entry points (`--tape`, `--bin`, `--selftest`, old
  `--input PATH --scratch DIR` without `-o`) and the W50 carry-free
  lab/selftest prototype inside `range_fragment` remain test/compatibility code
  only; the ordinary raw route never calls them.
- Fused W40-W43 env prototypes remain refused under the default wide policy.

## 5. Gaps / blockers

- No 100 GB run was launched in this lane by instruction; the parent will launch
  the fresh default full 100 GB gate after merge. The W47 100 GB pin
  `312958d1...` / 69,146,841,904 B remains the reference.
- Fresh default 10 GB full exact pin was **not completed**: a fresh default
  10 GB arm was started on the interim `5345e958` binary, but main advanced to
  `f972adf0` (W49) before completion and the arm was stopped to rebase/rebuild
  and validate the final `609bc704` default path. No 10 GB pin is claimed here.
- Full `cargo test` has 4 pre-existing unrelated failures in `chain`/`qlite`
  noted above; they are outside the W56 promotion.
- One-day wall and Pile disk blockers remain exactly as tracked in
  `docs/remaining-work-plan.md`; W48/W49 default activation projections require
  the parent's fresh default full 100 GB gate.

## 6. Files

- `README.md`, `identity/` (`version.json`, `xsa.sha256`, `git-head.txt`,
  `git-status-before.txt`), `scripts/verify_w56.py`.
- `logs/`: `default-fast-stack-guard.log`, `refusals.log`,
  `verification.txt`, `100m-default/`, `1g-default/`,
  `100m-overlap-64m/` (command/time/stderr/stdout/rc/UTC/load/key-lines/
  stages/assemble/journal/groups/contexts/journal-checks), and final test logs
  (`test-*.log`, `unit-*.log`).
