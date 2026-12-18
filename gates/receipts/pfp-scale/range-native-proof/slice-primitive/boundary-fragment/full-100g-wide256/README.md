# W44: full 100 GB exact product gate at maximum configured width (256 workers / 256 lanes) — REFUSED at paged Route construction

Base: `main` `da7df02ad4381fc6dab8469910819e8c62f32d21` ("merge: bounded
intra-range tile parallelism for fused multi-range path (W43)"). Isolated
worktree only; **no production code edits**; receipt commit only; no push/merge;
no Emender/Tier-2/Architecture-B edits. No accepted M5/W37 artifact was
overwritten, deleted, or modified (read-only `stat`/reference paths only).
W44 stays on the W37 two-pass production shape with all four gates active:
`ONE_EXPANSION_PROTOTYPE`, compressed chi chunks, parallel Route + lookahead,
and paged Route directory/construction. The carry-ordered fused gate
(`ONE_EXPANSION_FUSED_OVERSIZE` / `ONE_EXPANSION_FUSED_MULTIRANGE`) was **not**
used.

## 0. Result in one paragraph

The width-256 configuration is accepted and exact on both small preflights:
100 MB `ee8d83b1...`/91,598,584 B and 1 GB `5aa10bac...`/846,903,896 B, with
`RANGE_NATIVE_POOL lanes=256` actually exercised, no OOM, and peak RSS 6.41 GB
(100 MB) / 45.85 GiB (1 GB) at 1 GiB/lane grant. On the fresh full 100 GB gate,
however, 256 workers/lanes **refused deterministically in paged Route
construction before any range, output, journal, context or chunk artifact was
produced**:

```
PFP_ROUTE_CONSTRUCTION_REFUSED kind=frontier_credit required=1025 budget=1024 live=1024
raw_rank_view64 refused: paged route construction refused
```

Helper exit status 75, driver `rc=1`, wall 33:14.43 (1,994.43 s), CPU 72,192.39 s
(36.20 avg cores), GNU max RSS 214,061,072 KiB (~204.1 GiB, overwhelmingly
file-backed shared View/Route mappings: sampled PSS anon peak 1.07 GiB, PSS file
peak 203.5 GiB; host had ~819 GiB available before launch). There was **no OOM**
and no production-code failure. The clearly-labeled optional 128-wide fallback
(same 4-gate W37 shape/envs, fresh work, `taskset -c 0-127`) also refused
identically (`frontier_credit required=1025 budget=1024`, wall 37:09.46,
max RSS 204.1 GiB, View 187.30 s). Because the gate refused before Write/Run,
this lane has **no completed 100 GB wide256 output pin/cmp/contexts/journal/
chunks**, makes **no one-day claim**, and leaves W37's completed 64-wide full
gate (15,394 s = 2.33x the 6,606 s one-day budget) as the reference. Both
failures are reported with exact evidence below.

## 1. Gates and identity

Fresh gated build from clean `git=da7df02ad4381fc6dab8469910819e8c62f32d21`
(`dirty=false` at build; receipt files were added only after identity capture),
`CARGO_TARGET_DIR=/tmp/w44-target-gated`, with all four private compile gates:

```
XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1 XSA_BUILD_PARALLEL_ROUTE_REFINE=1
XSA_BUILD_COMPRESSED_CHI_CHUNKS=1 XSA_BUILD_PAGED_ROUTE_DIRECTORY=1
cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

`xsa/build_tools.py` maps these to `-DONE_EXPANSION_PROTOTYPE`,
`-DPFP_PARALLEL_ROUTE_REFINE`, `-DPFP_COMPRESSED_CHI_CHUNKS`,
`-DPFP_PAGED_ROUTE_DIRECTORY`. Build wall **4:17.41** (user 403.40 s, sys 37.27 s,
max RSS 3,047,552 KiB; `identity/build-gated.time.txt`).

| identity | value |
|---|---|
| `xsa version --json` | `version=0.1.0 git=da7df02ad4381fc6dab8469910819e8c62f32d21 dirty=false source_sha256=c927f1fe50a45282ac15ff6c889ebe102b4de926c4ffc0219caebacfe9540e34 bundle=0b2ec298d8557911e1bc043e2e696f999184155193adf476cfe6ca38e9519f6d` |
| binary SHA-256 | `5f6ce47b1f466bff1ea983d02b33cc4ab31b68fa8ad9377c9f34a859813d2903` |
| bundle (SHA-256 of MANIFEST) | `0b2ec298d8557911e1bc043e2e696f999184155193adf476cfe6ca38e9519f6d` |
| manifest verify | 49 files checked, 0 mismatches (`identity/bundle-verify-gated.txt`) |
| selected stage hashes | `range_fragment 6f35f7f7...`, `xsa_finish 2de7e979...`, `pfp_rows 7a5df218...`, `pfp_parse 9e9f27fb...` |
| source/build logs | `identity/version.json`, `identity/version.txt`, `identity/xsa.sha256`, `identity/MANIFEST-build.sha256`, `identity/build-gated.log`, `identity/build-gated.time.txt` |

`chi_witness_chunks_test` compiled from current main with
`-DPFP_COMPRESSED_CHI_CHUNKS`; selftest passed:
`CHI_CHUNKS_SELFTEST_PASS roundtrips=108 determinism=136 queries=2400
refusals=22 pool_fd_bound=3 zero_witness=1 union=1 cursor_windows=38025
cursor_merges=7060 append_merges=6 append_determinism=4`
(`identity/chi-unit-selftest.stdout.log`).

Runtime env for every arm (identical to W37):
`ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1
PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_ROUTE_POOL=64
PFP_PAGED_ROUTE_DIRECTORY=1`. No `ONE_EXPANSION_FUSED_*` was set.

## 2. Width-256 preflights: 100 MB and 1 GB (exact pins, width proven)

Inputs/columns (read-only):
- 100 MB raw `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw`
  (100,000,503 B), map `.../inputs/map`, columns `/tmp/range-summary-100m/columns`.
- 1 GB raw `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw`
  (1,000,000,665 B), map `.../in/map`, columns
  `/mnt/nvme2n1/erikg/ladder/d1g-scratch/.xsa-pfp-88afe00515761d2a/columns`.

Both ran the W37 two-pass production shape (`--range-native-fragments`, all
four runtime gates, no fused env) with `--range-native-groups 512
--range-native-workers 256 --range-native-expand-lanes 256 --range-native-grant
1073741824 --range-native-cap 1073741824`, pinned `taskset -c 0-255`. Preflight
targets were set to `400000` (100 MB) and `4000000` (1 GB) so plan job/range
counts reached ≥256 and the two-pass path actually exercised all 256 lanes; the
production target `100000000` would have clamped to a handful of jobs/ranges at
these small sizes and would not have tested lane width.

| preflight | pin / size | rc | wall (s) | CPU s (user+sys) | avg cores | max RSS | lanes | ranges | target | slots final | plan sha |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 100 MB `workers=lanes=256` | `ee8d83b1...` / 91,598,584 B **exact** | 0 | 13.85 | 1,335.53 (1,005.87+329.66) | 96.43 | 6,412,760 KiB (6.12 GiB) | 256 | 426 (requested 512) | 400,000 | 13,889,911 | `d61977ca...` |
| 1 GB `workers=lanes=256` | `5aa10bac...` / 846,903,896 B **exact** | 0 | 100.07 | 7,866.04 (6,797.25+1,068.79) | 78.60 | 48,081,960 KiB (45.85 GiB) | 256 | 394 (requested 512) | 4,000,000 | 11,177,067 | `d049b88a...` |

Preflight contract evidence (all reconciled; logs under `logs/preflight-100m/`
and `logs/preflight-1g/`):
- `RANGE_NATIVE_POOL lanes=256 workers=256`, `RANGE_FRAG_RETAIN lanes=256`,
  `plan_adopts=256` (both); one Route build (`builds=1`), paged directory and
  shared plan active (`plan_builds=1`, `directory_window`/shared-plan credits
  present in emit floors), `ONE_EXPANSION_GRID fallback=0`.
- 100 MB: 426/426 contexts `text_at_calls=0`; journal
  `xsa-range-fragment-v4`/`complete`/`chi-only`/`xsa-range-tail-v2`, groups 426;
  compressed chunks 721 / 43,552,205 B, raw==unique 29,716,347, header
  mismatches 0; `RANGE_FRAG_RUN ranges=0 adopted_retained=426` (all ranges fit
  the reduced slot cap on this fixture).
- 1 GB: 394/394 contexts `text_at_calls=0`; journal v4/complete/chi-only/
  tail-v2, groups 394; compressed chunks 4,551 / 415,620,908 B, raw==unique
  283,296,927, header mismatches 0; all 394 retained on this fixture.

**Plan/slots differ from the prior W43 preflight baselines, as expected from
the width change** (the canonical pin does not):
- 100 MB: W43 `workers=16/lanes=16` had prelim/final slots 21,794,165/19,392,476,
  plan `e6714013...` / 146 jobs (target 1,000,000). W44 width-256 prelim/final
  slots are 16,792,295/13,889,911 (-28.4% final), plan `d61977ca...` / 426 jobs
  (target 400,000; the target choice above plus team-scaled slot accounting).
- 1 GB: W43 `workers=64/lanes=16` had prelim/final slots 18,243,776/18,220,898,
  plan `ef85f6e6...` / 142 jobs (target 10,000,006). W44 width-256 prelim/final
  slots are 11,294,720/11,177,067 (-38.7% final), plan `d049b88a...` / 394 jobs
  (target 4,000,000).
- Both preflight pins match canonical exactly; preflight trailers
  `20bef2be...` (100 MB) and `20b8b5ec...` (1 GB).

## 3. Full 100 GB 256-wide attempt (refused; exact failure preserved)

Exact command (`logs/wide256-failure/command.sh`), fresh work/output under
`/mnt/nvme1n1/erikg/w44/100g-wide256`, `taskset -c 0-255` (verified
`Cpus_allowed_list: 0-255` on wrapper/time/xsa/helper), GNU `/usr/bin/time -v`,
detached under `setsid nohup` with wrapper/time/xsa/helper PID files, 60 s
sampler and 30 s smaps_rollup PSS sampler, and waiter:

```
taskset -c 0-255 /usr/bin/time -v -o .../logs/arm-time.txt \
  /tmp/w44-target-gated/release/xsa build \
  --pfp /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  --range-native-internal /mnt/nvme2n1/erikg/m5-100g/columns \
  --range-native-work /mnt/nvme1n1/erikg/w44/100g-wide256/work \
  --range-native-fragments --range-native-groups 512 --range-native-workers 256 \
  --range-native-expand-lanes 256 --range-native-target 100000000 \
  --range-native-grant 1073741824 --range-native-cap 1073741824 \
  --expected-sha 312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542 \
  --expected-size 69146841904 \
  -o /mnt/nvme1n1/erikg/w44/100g-wide256/out/index
```

Host snapshot before arm: `Mem available 838,811 MiB` (total 1,031,835 MiB),
free `/mnt/nvme1n1` 8,022,336,761,856 B, free `/mnt/nvme2n1` 5,255,878,037,504 B,
load `66.19 36.47 20.13` (4-min-window shared host; prompt-quiet at launch).
Inputs were read-only references; reference container
`/mnt/nvme2n1/erikg/TAPEREADER/sandbox/pile100-mw-040622/index.sxi2` and M5 raw
chi references were not modified.

Run: UTC start `2026-12-18T15:18:21Z` → end `2026-12-18T15:51:35Z`. PIDs:
wrapper 3304290, `/usr/bin/time` 3304295, xsa driver 3304296, helper
`range_fragment` 3306088 (256 threads during View, 64 threads in paged Route
construction).

What happened (in order; raw logs retained):
1. Pre-helper input hashing/opening ~4.5 min, then helper View: `PFP_VIEW_SCRATCH
   scratch_bytes=74,363,693,677` (identical to W37/W23/W26/W31),
   `PFP_VIEW_PHASES ... total_s=197.966350` (census 30.90, scatter 60.57,
   plcp 103.89, rmq 2.09).
2. Slot fit at width 256:
   `RANGE_NATIVE_PLAN_CAPACITY workers=256 descriptors=84966237833
   grant=1073741824 slots=11294720 requested_target=100000000
   capacity_target=8471040 target=8471040 action=clamp`.
   The requested `100000000` target clamped to 8,471,040 because the width-256
   lane floor (team-scaled marks window + radix/pipes + paged directory window)
   leaves far less slot capacity than W37's 64-wide 18,191,360 slots / 13,682,832
   target. Posting extent 120,743,852,904 B (`PFP_PAYLOAD`).
3. Route build entered paged construction wave mode: root floor
   `PFP_ROWS_FLOOR phase=route anonymous_bytes=42297520 ... bands=98784
   layouts=42147840` (2,058 root bands at 48 B each), then 47 construction floor
   lines with `construction_window=10518528 construction_working=47808768`.
4. At the 48th route floor line (`extent_map=19264`), paged construction refused
   by name:
   ```
   PFP_ROUTE_CONSTRUCTION_REFUSED kind=frontier_credit required=1025 budget=1024 live=1024
   raw_rank_view64 refused: paged route construction refused
   ```
   Helper exited 75 (`raw_rank_view64 refused`); driver reported `xsa: error:
   range-fragment internal: range-fragment plan failed: helper session ended
   before plan stage (exit status: 75)` and exited rc=1. The driver coordinator
   cleaned its partial postings/scratch (`work/range-fragment` leaves only logs,
   16 KB); no output index, no journal/plan/trailer, no per-range contexts/chi.

Exact numbers (`logs/wide256-failure/`):

| quantity | value |
|---|---:|
| rc / GNU exit status | **1** / 1 |
| GNU wall | **33:14.43 (1,994.43 s)** |
| CPU user + sys | **72,192.39 s (55,654.89 + 16,537.50)** |
| avg cores (GNU 3619%) | **36.20** |
| GNU max RSS | **214,061,072 KiB (~204.1 GiB)** |
| helper sampled peak RSS / VmHWM | 214,481,704 KiB |
| sampled PSS peak / PSS anon peak / PSS file peak | **214,477,242 KiB** / 1,099,120 KiB / 213,410,522 KiB |
| View phases | 197.97 s (same 74.36 GB scratch as W37) |
| target clamp | 100,000,000 → **8,471,040** (capacity target; slots 11,294,720) |
| root route bands | 2,058 (W37 1,566) |
| route construction floors before refusal | 48, max anon **59,450,128 B** (W37 max 15,236,624 B) |
| construction window / working credit | 10,518,528 / 47,808,768 B (W37 2,654,208 / 12,109,056) |
| frontier reserve / live at refusal | **1024 / 1024 → required 1025** (W37 peak 902) |
| load1 sampled peak | 232.71 (10:25Z; View + 256 threads) |
| free nvme1n1 min / nvme2n1 min | 7,877,767,454,720 B / 5,180,765,597,696 B |
| output index / journal / contexts / chunks | **none produced (refused before plan)** |

**No OOM**: memory stayed far inside available RAM (file-backed shared View/
Route pages dominate RSS/PSS; anonymous PSS peak 1.07 GiB) and the failure is
the named `frontier_credit` construction refusal, not a kill. The helper's
partial postings file was removed on exit; no accepted artifact was changed.

## 4. Optional clearly-labeled 128-wide fallback (also refused identically)

Per the task's fallback direction ("optionally run 128/192 only if budget and
clearly labeled"), a fresh 128-worker/128-lane arm was run in the same W37
shape and envs, fresh work `/mnt/nvme1n1/erikg/w44/100g-wide128`, pinned
`taskset -c 0-127` (verified allowed `0-127`), no fused envs. 192 was **not**
run: 128 already had a larger capacity target than 192 would (192's team-scaled
marks window shrinks slots further), and 128 refused at the same cap.

| quantity | 128-wide fallback |
|---|---:|
| rc / GNU exit status | **1** / 1 |
| UTC start → end | 15:55:19Z → 16:32:29Z |
| GNU wall | **37:09.46 (2,229.46 s)** |
| CPU user + sys | **75,267.91 s (57,319.22 + 17,948.69)** |
| avg cores (GNU 3376%) | **33.76** |
| GNU max RSS | **214,024,460 KiB (~204.1 GiB)** |
| helper sampled peak RSS | 214,236,776 KiB |
| sampled PSS peak / anon peak / file peak | **214,232,287 KiB** / 1,083,024 KiB / 213,410,371 KiB |
| View phases | 187.30 s (74.36 GB scratch) |
| plan capacity | `workers=128 slots=15341838 requested_target=100000000 capacity_target=11506378 target=11506378 action=clamp` |
| root route bands | 1,725 (W37 1,566) |
| route construction floors before refusal | 72, max anon **29,873,040 B** |
| construction window / working credit | 5,275,648 / 24,008,960 B |
| frontier reserve / live at refusal | **1024 / 1024 → required 1025** |
| load1 sampled peak | 118.45 |
| free nvme1n1 min | 7,867,445,014,528 B |
| output index / journal / contexts / chunks | **none produced (refused before plan)** |

Exact refusal (same line):

```
PFP_ROUTE_CONSTRUCTION_REFUSED kind=frontier_credit required=1025 budget=1024 live=1024
raw_rank_view64 refused: paged route construction refused
```

PIDs: wrapper 3323665, `/usr/bin/time` 3323670, xsa driver 3323671, helper
3325339. Logs: `logs/wide128-failure/`.

## 5. Why width >64 fails here: exact differences vs W37 and root cause

`metrics/compare-w37.tsv` records the measured differences:
- **Slot capacity shrinks with team width** because the paged-RowsFloor lane
  budget charges team-scaled fixed structures and a per-lane marks window:
  `total ≈ fixed(team) + team*Marks::bytes(min(m,slots)) + 48*slots + 8 MiB`.
  Observed final slots: W37 64-wide **18,191,360** → 128-wide **15,341,838**
  (-15.7%) → 256-wide **11,294,720** (-37.9%); the corresponding
  `capacity_target = 3/4*slots` is **13,682,832** → **11,506,378** → **8,471,040**.
- **Plan/band geometry therefore changes** even with the requested target
  `100000000`: it clamps to the smaller capacity target, so the root census has
  more bands (1,566 → 1,725 → 2,058) and Route refinement has more waves. Plan
  SHA/job count are never captured because construction refuses inside Route
  before `range-plan.txt` is saved.
- **Paged construction credit scales with team**: page payload/page bytes
  331,776 (64) → 659,456 (128) → 1,314,816 (256); 8-page directory cache credit
  2,654,208 → 5,275,648 → 10,518,528 B; construction work credit 12,109,056 →
  24,008,960 → 47,808,768 B; route floor max anonymous 15,236,624 →
  29,873,040 → 59,450,128 B (all still tiny/bounded versus 1 GiB/lane, but
  consuming part of the team-scaled slot budget).
- **The fixed frontier reserve binds**: `CONS_DEFAULT_FRONTIER_FRAMES = 1024`
  (`paged_construction_route.hpp`; `frontier_reserved=1024`), with W37's
  64-wide peak at **902** frames. At 128/256 the smaller target produces more
  simultaneous heavy bands; both arms reach `live=1024` and refuse on
  `required=1025` (`frontier_push_group`/`alloc_slot` named refusal), regardless
  of the remaining slot/grant headroom. A private env knob
  (`PFP_ROUTE_CONSTRUCTION_FRONTIER`) exists in the code but was **not** used:
  the task fixed the runtime env to the W37 set and did not approve raising
  construction credit.
- **Route parallelism stayed capped at 64**: with `PFP_ROUTE_POOL=64` the
  parallel Route pool is `min(PFP_ROUTE_POOL, team) = 64` at every width
  (`PFP_ROUTE_PARALLEL team=256 pool=64` in the 1 GB preflight; `team=64 pool=64`
  in W37). While pool remains 64, width 128/256 multiplies per-band Layout slices
  (team) without increasing Route refine concurrency, and also multiplies page
  bytes 2x/4x; this is why the wide Route phase was slower per floor than W37
  even before refusal (256-wide 48 floors in ~24 min; 128-wide 72 floors in
  ~29 min; W37 completed 486 floors in 40.6 min).

Other W37 reference values: output pin `312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`
(69,146,841,904 B), plan `dfdc4285...`, trailer `ad23d48b...`
(2,305,821,176 B), 12,372 jobs/bands, slots 18,191,360, Wires 5,637.5 s + Run
5,792.1 s, assembly+fold+hash 1,010 s, wall 15,393.7 s, CPU 679,426 s (44.14
avg cores), max RSS 246.9 GiB, frontier_peak 902, load peak 148.05.

## 6. One-day status and honest reading

- **No completed 100 GB wide gate.** The requested maximum width (256) cannot
  complete under the fixed W37 envs + 1 GiB/lane grant because the paged
  construction frontier reserve refuses at 1025/1024 during Route, before
  Wires/Run/assembly. Consequently there is **no wide output pin, no wide cmp,
  no wide one-day timing**, and W37's 64-wide result remains the only completed
  full-100GB evidence: **15,394 s = 2.33x the 6,606 s one-day budget** (Wires+Run
  alone 11,430 s = 1.73x budget; Route 2,625 s = 0.40x; assembly+fold+hash
  1,010 s = 0.15x).
- **Width 256 itself works and is memory-safe** at 1 GiB/lane grant on the
  exact 100 MB and 1 GB preflights (pins exact; 256 lanes observed; max RSS
  6.41 GB and 45.85 GiB; no OOM), and the 100 GB attempt reached full View and
  Route refinement with PSS anon peak only ~1.1 GiB and GNU max RSS ~204 GiB
  (file-backed). The blocker is the Route construction frontier/slot accounting
  and the pool-capped Route refine concurrency, not memory exhaustion.
- **Black-box scale-out conclusion:** simply raising `workers`/`expand-lanes` to
  256 on the W37 two-pass production shape does not make the wide one-day gate
  run; it triggers a deterministic credit refusal (`frontier_credit`) caused by
  the team-scaled slot/grant floor shrinking the clamped plan target and growing
  the paged construction frontier. A follow-up needs an explicit, approved
  bounded fix/decision (e.g. parent-bounded frontier credit/geometry, or
  decoupling team-scaled per-lane memory accounting from `slot_cap`, or
  explicitly authorizing `PFP_ROUTE_CONSTRUCTION_FRONTIER`/pool changes and
  re-measuring), plus an intermediate-width sweep if desired. No production
  code was changed here.

## 7. Verification, reproduce and artifacts

- `scripts/verify_failure_evidence.py --receipt .` validates identity, both
  preflight exact pins + contexts/chunks/journal reconciliation, both exact
  refusal lines, wr=1/no-output/no-journal/no-OOM, and the load/PSS artifacts.
  Output: `logs/verification.txt`:
  `W44_WIDE256_FAILURE_RECEIPT_PASS preflight_pins=ee8d83b1+5aa10bac exact
  workers=lanes=256 wide256_refusal=frontier_credit required=1025 budget=1024
  rc=1 wall=1994.43s wide128_fallback_refusal=frontier_credit required=1025
  budget=1024 rc=1 wall=2229.46s no_output_index=1 no_journal=1 no_oom=1`.
- Metrics: `scripts/build_metrics.py` (failure arms; `metrics/wide256-failure/`,
  `metrics/wide128-failure/`), `metrics/preflights.json/.tsv`,
  `metrics/compare-w37.tsv`. `scripts/verify_100g.py` is the completed-run
  contract checker for a future wide gate and is **not** satisfied here (no
  wide completion); `scripts/compare_w37.py` is retained for a future completed
  arm.
- Reproduce preflights: `logs/preflight-100m/command.sh`,
  `logs/preflight-1g/command.sh`. Reproduce full attempts:
  `logs/wide256-failure/command.sh`, `logs/wide128-failure/command.sh`.
- Inputs and columns are read-only references; no M5/W37 artifact was modified.

## 8. Files

- `README.md`, `metrics/` (`preflights.json/.tsv`, `compare-w37.tsv`,
  `wide256-failure/metrics.{json,tsv}`, `wide128-failure/metrics.{json,tsv}`),
  `scripts/` (`build_metrics.py`, `verify_failure_evidence.py`, `verify_100g.py`,
  `compare_w37.py`, `verify_bundle.py`, `chi_witness_chunks_test`).
- `identity/`: build log + time, `version.json`, `version.txt`, `xsa.sha256`,
  `MANIFEST-build.sha256`, `bundle-verify-gated.txt`, chi unit build/selftest,
  `chi_witness_chunks_test.sha256`.
- `logs/preflight-100m/`, `logs/preflight-1g/`: command, time, stdout/stderr,
  index sha (exact pins), full stages stderr, plan/trailer sha, range-plan,
  key-lines, contexts, chunks, journal.
- `logs/wide256-failure/`, `logs/wide128-failure/`: command/sampler/waiter/PSS
  scripts, arm time/stdout/stderr, rc, wrapper/time PIDs, start/end UTC,
  samples.tsv, pss-samples.tsv, waiter.log, full stages.stderr,
  failure-summary.txt, free/mem/load/concurrent before snapshots.
- `logs/preflight-common/`: host free/mem/load/ps before preflights.

## 9. Remaining gaps / blockers

1. **256-wide (and 128-wide fallback) full gate refused** by
   `PFP_ROUTE_CONSTRUCTION_REFUSED kind=frontier_credit required=1025
   budget=1024 live=1024` — no wide 100 GB completion, pin, cmp, contexts,
   journal, chunks or one-day measurement.
2. **Root causes to resolve before a wide gate rerun**: fixed 1024 frontier
   reserve versus the team-scaled RowsFloor slot shrink and resulting smaller
   clamped plan target/more bands; `PFP_ROUTE_POOL=64` capping Route refine
   concurrency while team 128/256 multiplies Layout work and page bytes.
3. **192 not run** (128 with a larger target already refused identically);
   intermediate widths (e.g. 96) or an approved frontier/pool change remain a
   separate decision.
4. **No production/default changes** were made; W37 64-wide remains the
   completed baseline (15,394 s, 2.33x one-day budget), and inherited W37
   blockers (Wires+Run 1.73x budget, PSS sampling gap for scan/run, 100 GB chunk
   ratio, root_encode, directory digest, Pile disk/repair-cap) are unchanged.
