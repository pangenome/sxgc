# W4: exact Route/View phase accounting and fixed-grant plan-only ladder

Base: main `d104c32b`. Worktree only; no push/merge. No Emender/Tier-2 or
Architecture-B edits. One public `xsa build` surface; no new flag or env gate;
output bytes, default geometry and existing log lines are unchanged.

## 1. What changed

### Additive phase accounting (no algorithm or byte changes)

| Seam | New output | Meaning |
|---|---|---|
| `rawview::View::from_parse` (`xsa/runtime/rolling/raw_rank_view64.hpp`) | `PFP_VIEW_PHASES` | `vocab_open_s`, `columns_open_s`, `census_s` (refs/stride census), `scatter_s` (serial parse/inverse scatter), `aligned_open_s`, `plcp_s`, `rmq_s`, `total_s`; plus `scratch_bytes`, `scratch_peak_bytes`, `/proc/self/io` `rchar/wchar/syscr/syscw/read_bytes/write_bytes`, `minflt/majflt`, `inblock/oublock`, `maxrss_kib`, `pss_anon_kib`, `pss_file_kib`, `rss_kib`, `vm_hwm_kib`. |
| `route64::Route::build/refine` (`finite_route64.hpp`) | `PFP_RADIX_PHASES` | `root_census_s`, `root_plan_s` (page/layout placement), `root_encode_s`, `refine_s`, `refine_decode_s` (classify pass), `refine_encode_s` (redistribute/decode+encode pass), `refine_space_s`, `refine_parents/steps/splits/unary/keep`, `refine_write_offsets`, `root_buckets`, `final_bands`, `max_depth`, `refined_offsets`, `root_offsets`, `census_bytes`, `posting_read_bytes`, `posting_extent`, `posting_peak`, plus proc io/fault/RSS counters. |
| `rn::Engine` (`range_native.cpp`) + session (`range_fragment.cpp`) | `RANGE_FRAG_ROUTE_PHASES` | Splits `RANGE_FRAG_ROUTE_BUILD` into `view_s`, `route_s`, `prepare_s`, `planner_s`, `engine_s`, with Route `root_census_s/root_plan_s/root_encode_s/refine_*`, refinement counters, capacity/posting extents, workers/grant and process counters. `RANGE_FRAG_ROUTE_BUILD builds=1 ...` is byte-for-byte unchanged. |
| `plan_with_engine` | `RANGE_FRAG_PLAN_PHASES` | Boundary/seam plan time (`plan_s`), `edge_jobs/edge_rows/edge_peeks`, `slice_index_*`, jobs/ranges/requested/target. `RANGE_FRAG_PLAN` unchanged. |
| `wires_and_replay_with_engine` | `RANGE_FRAG_WIRES_PHASES` | `lane_prepare_s`, `oversize_scan_s`, `retained_scan_s`, `compose_s`, `replay_s`, `save_s`, `wires_s`. The existing `RANGE_FRAG_WIRES` line now reports the real `lane_prepare_s` (was hard-coded `0.0`). |
| `frag_session` / `frag_assemble` | `RANGE_FRAG_SESSION_PHASES`, `RANGE_FRAG_ASSEMBLE_PHASES` | Session stage times (`plan_s/wires_s/run_s/session_wall_s`) and helper-side assembly wall. Existing `RANGE_FRAG_ASSEMBLE` and `BOUNDARY_ASSEMBLE_PROFILE` unchanged. |

`rawview::ViewPhaseTimes` is a local stack ledger: no `View` member was added,
so `View::control_bytes()` and `RowsFloor` slot fitting are unchanged
(`RANGE_NATIVE_CAPACITY` slots at 10 GB remain exactly `18,129,124`,
`37,309,528`, `75,571,776` for 1/2/4 GiB). All new lines are additive on
helper stderr/stage logs as existing `PFP_*`/`RANGE_NATIVE_*` counters are;
no stdout or Rust stderr was added, so `--range-native-quiet` and default
builds stay silent (`build_pfp.py` and `plan_accounting.py` assert empty
stdout/stderr).

### Plan-only fixed-grant ladder harness

`gates/pfp_plan_ladder.py` runs the existing internal
`--range-native-plan` path (one Engine/View/Route, then boundary plan only; no
ranges, fragments, chi or assembly) for each `--grants` arm with identical
raw/map/columns, workers, lanes and target request. Each arm gets a fresh work
directory, `/usr/bin/time -v` output, command logs, `result.json`, the helper
`logs/stages.stderr`, `range-plan.txt` and `journal.json`. A sampler reads the
helper child's `/proc/<pid>/smaps_rollup`, `/proc/<pid>/status` and
`/proc/<pid>/io` while it runs (Pss_Anon/Pss_File/RSS peaks). It writes
`result.json` and `metrics.tsv`.

## 2. 10 GB plan-only ladder (measured)

Geometry (all arms): raw `/mnt/nvme2n1/erikg/pf-10gb.txt` (10,000,000,000 B),
map `/mnt/nvme2n1/erikg/pilemap100`, saved columns
`/mnt/nvme2n1/erikg/ladder/d10g-scratch/.xsa-pfp-5ad56391be2f15bb/columns`
(input columns 23.599 GB), `groups=512`, `workers=64`, `lanes=64`,
`target request=100,000,000`, `taskset -c 0-63`, fresh work dirs under
`/mnt/nvme1n1/erikg/w4/plan10g-20261217`. Same scratch class for all arms
(work on nvme1n1; View scratch is unlinked in the fixed column directory on
nvme2n1). Host load (shared 256-CPU host) recorded per arm below.

Grants are **per lane**; aggregate grants `lanes * grant` are reported
separately and were not simultaneously touched (SlotArena is uninitialized in
plan-only; observed anonymous peaks are in the table).

| arm | grant/lane | aggregate grant | effective target | preliminary slots | final slots | jobs | ranges requested/final bands | Route depth w / passes | root buckets | refine parents/splits | refined offsets == write offsets | posting extent/peak | View scratch peak |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 10GB 1GiB | 1,073,741,824 | 64 GiB (68,719,476,736) | 13,682,832 | 18,243,776 | 18,129,124 | 1,247 | 512 / 1,247 | 109 / 108 | 31,355 | 356 / 356 | 12,773,300,016 | 14,174,441,152 | 7,437,094,933 |
| 10GB 2GiB | 2,147,483,648 | 128 GiB (137,438,953,472) | 28,020,791 | 37,361,055 | 37,309,528 | 561 | 512 / 561 | 48 / 47 | 31,355 | 152 / 152 | 8,872,283,676 | 13,006,180,400 | 7,437,094,933 |
| 10GB 4GiB | 4,294,967,296 | 256 GiB (274,877,906,944) | 56,696,711 | 75,595,615 | 75,571,776 | 260 | 512 / 260 | 22 / 21 | 31,355 | 52 / 52 | 4,968,877,554 | 11,885,175,976 | 7,437,094,933 |

`RANGE_NATIVE_PLAN_CAPACITY` action was `clamp` for all three arms (requested
100,000,000 > 3/4 slots); `RANGE_NATIVE_PLAN_REFINE scans=0 exact=0
decodes=9,129,290,112 seconds≈0.000004–0.000008 local_passes=1` in every arm
(planner fit-only; Route refinement is parallel `PFP_RADIX`, not local
`Planner::build`). No unary/keep-whole refinement branches occurred at 10 GB
(`refine_unary=0 refine_keep=0`); all refinement rewrites wrote their child
offsets (`refine_write_offsets == refined_offsets`). `refine_steps` includes
leaves: 1,299 / 509 / 162.

### Phase times (seconds)

| arm | wall | route build wall / CPU s | View total | voc/cols open | View census | View scatter | PLCP | RMQ | Route root census | root plan | root encode | refine total | refine decode | refine encode | planner build | prepare | boundary/seam plan |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1GiB | 458.43 | 335.40 / 9,198.92 | 70.86 | 0.0003 / 0.0003 | 3.53 | 57.19 | 9.64 | 0.35 | 3.99 | 0.20 | 29.96 | 228.87 | 106.87 | 120.91 | 0.000011 | 0.00011 | 91.44 |
| 2GiB | 420.99 | 255.54 / 6,665.56 | 70.32 | 0.0004 / 0.0003 | 3.68 | 57.06 | 9.17 | 0.27 | 3.89 | 0.09 | 29.43 | 150.66 | 70.28 | 79.99 | 0.000006 | 0.00006 | 133.59 |
| 4GiB | 327.27 | 177.96 / 4,278.62 | 70.65 | 0.0003 / 0.0003 | 3.57 | 57.60 | 9.01 | 0.42 | 4.11 | 0.42 | 29.53 | 72.05 | 33.57 | 38.28 | 0.000003 | 0.00004 | 119.04 |

`RANGE_FRAG_ROUTE_BUILD` wall includes View; `RANGE_FRAG_ROUTE_PHASES` gives
`view_s + route_s + prepare_s = engine_s` and `engine_s <= route_wall_s`.
`refine_decode_s` is the pure classification pass (excludes `root_census_s`,
unlike the legacy `PFP_RADIX census_s` which includes it). `boundary/seam plan`
is `RANGE_FRAG_PLAN_PHASES plan_s`: with `BOUNDARY_FAST_EDGES=1` it scans the
last span of each previous job for every cut (`edge_peeks=511/511/259`,
`edge_jobs=0`, `slice_index_builds=0`). It is serial and measured separately
from Route and from Wires. Total plan-only wall also includes coordinator
input identity hashing (raw + 5 columns: `helper_session_wall_s`
434.05 / 396.39 / 303.36 s; coordinator `total_wall_s`
458.39 / 420.98 / 327.23 s).

### Memory, IO and disk

| arm | GNU time max RSS KiB | sampled helper Pss_Anon / Pss_File / Rss KiB | helper write_bytes | wchar | rchar | read_bytes | minflt / majflt | helper outblock | retained work `du` | fixed columns / View / posting-peak components |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---|
| 1GiB | 22,556,912 | 264,116 / 22,403,965 / 22,651,464 | 39,613,952,000 | 30,218,303,250 | 42,948,080,012 | 0 | 7,815,696 / 1,796,744 | 77,371,000 | 0.082 MB | 23.599 + 7.437 + 14.174 = 45.21 GB |
| 2GiB | 22,432,016 | 174,936 / 22,403,962 / 22,562,916 | 36,407,750,656 | 23,491,701,782 | 31,870,399,510 | 0 | 6,248,941 / 1,796,752 | 71,108,888 | 0.070 MB | 23.599 + 7.437 + 13.006 = 44.04 GB |
| 4GiB | 22,418,128 | 119,608 / 22,403,769 / 22,508,736 | 32,369,647,616 | 17,286,092,692 | 21,780,475,366 | 0 | 5,905,030 / 1,796,738 | 63,221,968 | 0.043 MB | 23.599 + 7.437 + 11.885 = 42.92 GB |

All temporary View scratch and posting files are unlinked (`du` of the work
tree is only the plan/journal/logs); the component sum is the live working
disk during Route construction (not simultaneous byte sum with raw input or
page cache). Free-space deltas on the work filesystem were ~0 after unlink;
`df` on nvme1n1/nvme2n1 is unchanged. Host load start -> end:
1GiB `6.68 11.71 18.82 -> 26.98 27.21 23.69`; 2GiB `26.98 27.21 23.69 ->
24.20 30.71 26.69`; 4GiB `24.20 30.71 26.69 -> 23.84 28.86 26.95`.

### Findings from the ladder

- **View cost is dominated by the serial parse/inverse scatter**: ~57 s of
  the ~71 s total in all arms (`census_s` ~3.6 s, parallel PLCP ~9–10 s, RMQ
  ~0.3–0.4 s). This is the same `from_parse` serial tail noted for 100 GB
  (~37 min); grant size cannot change it.
- **Boundary/seam planning is a large serial phase**: ~91–134 s for 511
  `scan_job_last_span` peeks (10 GB), independent of Route refine grant. It is
  hidden inside `RANGE_FRAG_ROUTE_BUILD` previously and now measurable.
- **Grant raises effective target and lowers refinement depth/visits**, but
  does not change root census/root encode (~4 s / ~29–30 s) or View; 1→4 GiB
  gives 109→22 depth, 12.77B→4.97B refined offsets (2.57× fewer visits),
  Route wall 335→178 s (1.88×), refine 229→72 s (3.18×), at 4× aggregate
  grant (64→256 GiB) and ~4.8× final band reduction (1,247→260).
- **Planner build/prepare is negligible** at the default 3/4 clamp
  (`planner_s` ~3–11 μs, `prepare_s` ~40–110 μs; `scans=0`), consistent
  with the M4 fit-only path.
- **Plan-only output is quiet and side-effect free**: no index, fragments,
  chi, rows/sideband/transport/runs; only the plan/journal/logs remain.

## 3. 100 GB plan-only arm: blocker and projection

One 100 GB plan-only arm was **not run** in this lane. Exact conditions:

- Assets exist and are untouched: raw
  `/mnt/nvme2n1/erikg/pile-head100.txt` (100,000,000,000 B), map
  `/mnt/nvme2n1/erikg/pilemap100`, saved columns
  `/mnt/nvme2n1/erikg/m5-100g/columns` (204 GB, including generated vocab).
- Disk/memory are not the blocker: nvme1n1 7.7 TB free, nvme2n1 4.8 TB free,
  host 1.0 TiB RAM (~820 GiB available). Prior M5 100 GB Run had View scratch
  74.36 GB, posting extent 166.77 GB (peak 166.77 GB), helper max RSS
  255,066,504 KiB. No existing 100 GB artifact was touched.
- The blocker is wall time for one plan-only arm. The prior measured M5
  100 GB 1 GiB/lane helper build (`RANGE_FRAG_ROUTE_BUILD` including View)
  was **8,555.62 s (2.38 h)** even at 64 lanes; our 10 GB 1 GiB arm is
  335.40 s Route/View (458 s wall) and `w=109` vs 100 GB `w=619` with
  241.07B refined offsets and 358.67 GB census posting reads. A 4 GiB arm
  would reduce the threshold (stocktake: 100 GB target 56.7 M, logged depth
  still above target 231 vs 616) but is projected at roughly 1–2 h for
  View+Route alone, not a bounded quick gate in this turn. Exact command for
  the next lane (fresh work, no existing 100 GB artifacts reused):

```
taskset -c 0-63 python3 -B gates/pfp_plan_ladder.py \
  --xsa xsa/target/release/xsa \
  --raw /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  --columns /mnt/nvme2n1/erikg/m5-100g/columns \
  --outdir /mnt/nvme1n1/erikg/w4/plan100g-<date> \
  --label plan100g-w64-L64 --groups 512 --workers 64 --lanes 64 \
  --target 100000000 --grants 4G --timeout 9000
```

Projection from the measured 10 GB ladder (not a prediction): 100 GB 4 GiB
target ~56.7 M; View is projected ≥10× the 70 s measured here (prior M5
serial View ≈37 min alone) and Route refinement remains the long pole with
still-over-target depth ~231 at that target. Run the arm only after space and
wall-time admission; keep the 512-range geometry and report aggregate grant
256 GiB separately.

## 4. Lean formalization (operator steering)

`lean/RouteCapacity.lean` (registered as `lean_lib RouteCapacity` in
`lean/lakefile.lean`) formalizes the two arithmetic facts used by the
accounting/decision above, in core Lean with no Mathlib, no `sorry`, no new
axioms:

- `effectiveTarget r c = min r (3*c/4)`: `effectiveTarget_le_request`,
  `effectiveTarget_le_capacity`, `four_mul_effectiveTarget_le_three_mul_capacity`,
  and keep/clamp equalities.
- `four_mul_le_sq_add (x y) : 4xy <= (x+y)^2` and the cross-multiplied
  fit-only obstruction
  `fit_only_square_lower_bound (a b slots descriptors) :
  (a*slots*slots + b*descriptors)^2 >= 4*a*b*descriptors*slots*slots`.

Evidence: `lean/route-capacity-lean.txt` (`lake env lean RouteCapacity.lean`
and `lake build RouteCapacity`; `#eval` prints
`effectiveTarget(100,18)=13, effectiveTarget(10,18)=10`; `#print axioms`
lists only `[propext, Classical.choice, Quot.sound]` for the four audited
theorems; 0 `sorry`). This lane does not duplicate the grid-algebra /
first-touch chi Lean lane.

## 5. Tests run (final binary)

All commands run from the worktree with the release bundle
(`xsa/target/release/xsa`, bundle `stages-xmwi760w`); logs in `tests/`.

| command | result |
|---|---|
| `BUILD_JOBS=8 cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa` | pass |
| `cargo test --release --locked --manifest-path xsa/Cargo.toml -p xsa receipt_tests` | 2 passed (incl. geometry) |
| `python3 -B xsa/tests/build_pfp.py xsa/target/release/xsa` | pass (quiet default assertions + new phase-line assertions) |
| `python3 -B xsa/tests/range_fragment.py xsa/target/release/xsa --groups 16 --workers 16 --lanes 16 --timeout 300 --resume-timeout 180` | pass exact 100 MB pin `ee8d83b1...`, 28 refusals, 16/16 contexts, 1 Route build |
| `python3 -B xsa/tests/range_fragment.py ... --raw rolling-build-1g ... --groups 142 --workers 64 --lanes 64 --target 10000006 --expected-sha 5aa10bac... --expected-size 846903896` | pass exact 1 GB pin `5aa10bac...`, 28 refusals, 142/142 contexts, 1 Route build (requested groups 160 clamps to 142 jobs; 142 effective geometry) |
| `python3 -B xsa/tests/plan_accounting.py xsa/target/release/xsa` | pass: quiet plan-only, plan file only, `PFP_VIEW_PHASES`/`PFP_RADIX_PHASES`/`RANGE_FRAG_ROUTE_PHASES`/`RANGE_FRAG_PLAN_PHASES` cross-checked; `jobs=137 ranges=16` |
| `python3 -B xsa/tests/pfp_rows.py <bundle>` | pass |
| `<bundle>/range_fragment selftest /tmp/...` | `BOUNDARY_SELFTEST_PASS` + `RANGE_NATIVE_SELF` |
| `python3 -B xsa/tests/finite_route64_multiword.py xsa/target/release/xsa` | pass both pins `f421e0c3...` and `166c1583...` (`old_binary_compared=False`) |
| `range_fragment.py` with `--groups 160` (raw helper geometry) | test-script assumption `group_hash_files == groups*4` fails because helper clamps 160 requested groups to 142 jobs (568 files = 142×4); rerun with effective `--groups 142` passes exact pin. This is a test-script assumption, not a product refusal; production requested 160 is the M5 geometry. |

Load/concurrency during ladder: pinned `taskset -c 0-63`; host load recorded
per arm above; no other W4 heavy job ran concurrently. Tests were run
sequentially; `cargo test` and the 1 GB gate were not part of the ladder
timings.

## 6. Next Route design recommendations

1. **Parallelize/fuse boundary seam last-span probes** (`scan_job_last_span`
   / `BOUNDARY_FAST_EDGES`): at 10 GB, 511 peeks cost 91–132 s serial,
   comparable to Route refine at 4 GiB. Cache each job's last span in Route
   construction or compute it from the posting directory in parallel; do not
   rescan per cut serially.
2. **Make View `from_parse` scatter parallel or streaming**: ~55 s at 10 GB
   is one serial pass over `parse.u64` + `inverse`; at 100 GB ~37 min. A
   parallel source-stripe projection or stripe-local ID/rank cursors removes a
   grant-independent serial tail before Route work.
3. **Bound Route refinement with multiway/first-divergence partitioning**
   before increasing lanes/grants: at 10 GB 1 GiB still does 356 split
   rewrites and 12.77B refined offset visits for 1,247 bands; 4 GiB only
   halves visits per halved target at 4× aggregate grant. The stocktake's
   bounded lookahead/whole-key fence path and bounded active directory remain
   the real work reduction.
4. **Keep the 3/4 capacity clamp and report final slots separately**: our
   measurements confirm final slots are slightly below preliminary slots
   (`18,243,776 -> 18,129,124` at 1 GiB) and fit-only `Planner::build`
   remains zero-scan. Any future published-range increase should first address
   the carry/journal quadratic and target clamping explicitly.
5. **Use `RANGE_FRAG_ROUTE_PHASES`/`RANGE_FRAG_PLAN_PHASES`/`PFP_VIEW_PHASES`
   as the default stage ledger for the next 100 GB arm**; record aggregate
   grant separately from per-lane grant and keep `--range-native-quiet` for
   ordinary product runs.
