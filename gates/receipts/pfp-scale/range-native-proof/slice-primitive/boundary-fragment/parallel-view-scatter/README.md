# W9: parallel View `from_parse` source-stripe scatter (exact)

Base: main `957353cd`. Worktree only; no push/merge. No Emender, Tier-2 or
Architecture-B edits. One public `xsa build` surface; no new flag or env gate;
View contents, Route plan/jobs/ranges, all output bytes and default geometry are
unchanged. `PFP_VIEW_PHASES`/`PFP_VIEW_SCRATCH` fields, `View::control_bytes`,
slot capacity and existing log lines are unchanged; `--range-native-quiet`
stays silent.

## 1. What changed

### Parallel source-stripe projection (`xsa/runtime/rolling/raw_rank_view64.hpp`)

The W4 10 GB ladder measured the serial `from_parse` parse/inverse scatter at
`57.60 s` of a `70.65 s` View (100 GB projected ~37 min). It is now a bounded
two-pass parallel projection over `team` disjoint source stripes
`[cut(m,t,team), cut(m,t+1,team))`:

1. **Pass 1 (validate + width prefix source):** each stripe reads `parse.u64`
   from the already-mapped `vocab.ids` and `inverse` through its own sequential
   `Reader`. It validates the exact serial token/rank/eof rules, atomically
   claims destination rank `r-1` in a permutation bitmap, looks up
   `stride[id]` once, writes that occurrence width into `starts[j]` (the exact
   existing `width(n)` column) and accumulates its stripe width total.
2. **Barrier + stripe prefix:** stripe width totals prefix-sum to the exact
   `Big` bases; total width must equal `n` (`incomplete PFP tape`); duplicate
   or out-of-range ranks refuse as `PFP inverse permutation`/`PFP text-order
   token or rank` before any rank-indexed write.
3. **Pass 2 (scatter):** each stripe reads its widths back from `starts`
   sequentially, turns them into the exact prefix positions and writes
   `pos[r-1]`, `psi[r-1]`, `vocab.ordinal[r-1]` and `vocab.starts[j]`.
   Destinations are distinct because pass 1 proved `inverse` is a permutation,
   so corrupt input cannot induce a packed-write data race.

No extra column, spool or corpus-proportional RAM is allocated. The transient
permutation claim bitmap (`m/8` bytes) reuses `pos` mapping memory before `pos`
is written and is cleared before the scatter; only for tiny fixtures whose
`pos` mapping is smaller than one bitmap word is a tiny local vector used.
`team` remains the only thread count; deterministic output is the exact serial
mapping. `starts` is advised sequential only during these two passes and
restored to the prior random advice; existing columns, byte extents and
`PFP_VIEW_SCRATCH` values are identical. No log line or ledger field was added.

### Tests and assertions

* `xsa/tests/raw_rank_view64_scatter_test.cpp` + `raw_rank_view64_scatter.py`:
  small exhaustive differential fixture compared to the serial projection
  (position, successor, ordinal via `word`, starts, PLCP via `previous_lcp`/
  `lce`, group heads and `after_head`): all 24 inverse rank permutations x 6
  token-ID permutations at 1/2/4 workers, all 32 repeated-ID sequences,
  minimal `m=1`, wide `n>=256` 2-byte-column fixture at 1/2/4/8/16 workers, and
  file-backed scratch cases. Six corrupt fixtures run in separate processes
  and require exact refusal causes and exit 75 (duplicate/zero/large inverse,
  early EOF, out-of-range ID, wrong width total).
* `xsa/tests/plan_accounting.py` and `xsa/tests/range_fragment.py` now also
  cross-check the unchanged `PFP_VIEW_PHASES`/`PFP_VIEW_SCRATCH` field set,
  matching `scratch_bytes`/`peak_bytes`, non-negative `scatter_s <= total_s`,
  and phase-sum closure against `total_s`.
* `lean/ViewScatter.lean` (registered `lean_lib ViewScatter` in
  `lean/lakefile.lean`): core-Lean source-stripe cut partition invariant
  (`cut` zero/self/monotone/extent, contiguous and disjoint stripes,
  `stripe_partition`); no Mathlib, no `sorry`, no new axioms (`#print axioms`
  lists only `[propext]`). Evidence: `lean-view-scatter.txt`.

## 2. Tests run (final release binary)

Release build:
`BUILD_JOBS=8 cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa`
(passed, 3m31s; bundle `stages-t9azc49_` embedded in `xsa/target/release/xsa`).

| command | result |
|---|---|
| `python3 -B xsa/tests/raw_rank_view64_scatter.py` | pass: exhaustive fixtures + 6 exact refusals (`tests/raw_rank_view64_scatter.log`) |
| `python3 -B xsa/tests/build_pfp.py xsa/target/release/xsa` | pass (`tests/build_pfp.log`: query, boundaries, deterministic bytes, quiet default, resume, cleanup) |
| `python3 -B xsa/tests/plan_accounting.py xsa/target/release/xsa` | pass (`tests/plan_accounting.log`: quiet plan-only, View/scratch fields and phase closure, `jobs=137 ranges=16`) |
| `python3 -B xsa/tests/range_fragment.py xsa/target/release/xsa --groups 16 --workers 16 --lanes 16 --timeout 300 --resume-timeout 180` (100 MB inputs, `/tmp/range-summary-100m/columns`) | pass exact 100 MB pin `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`, 28 refusals, 16/16 contexts, 1 Route build (`tests/range_fragment_100m.log`, `tests/100m-evidence/`, `tests/100m-stages.stderr`) |
| `python3 -B xsa/tests/range_fragment.py ...` 1 GB raw `rolling-build-1g-U4MRhu/in/raw`, columns `ladder/d1g-scratch/.xsa-pfp-88afe00515761d2a/columns`, `--groups 142 --workers 64 --lanes 64 --target 10000006 --expected-sha 5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b --expected-size 846903896` | pass exact 1 GB pin, 28 refusals, 142/142 contexts, 1 Route build (`tests/range_fragment_1g.log`, `tests/1g-evidence/`, `tests/1g-stages.stderr`) |
| `python3 -B xsa/tests/pfp_rows.py <bundle>` | pass (`tests/pfp_rows.log`: tiny suffix oracles, all 8 KB rows exact, floor/geometry) |
| `python3 -B xsa/tests/finite_route64_multiword.py xsa/target/release/xsa` | pass both pins `f421e0c3...` and `166c1583...` (`tests/finite_route64_multiword.log`) |
| `<bundle>/range_fragment selftest /tmp/w9-selftest` | `BOUNDARY_SELFTEST_PASS cases=2` + `RANGE_NATIVE_SELF` (`tests/selftest.*`) |
| `python3 -B xsa/runtime/pfp/parse_id_tails_test.py xsa/target/release/xsa` | pass 3,192,249 raw bytes, 92,639 lifted ranks, full v10 (`tests/parse_id_tails.log`) |
| `cargo test --release --locked --manifest-path xsa/Cargo.toml -p xsa receipt_tests` | 2 passed (`tests/receipt_tests.log`) |

`xsa/runtime/rolling/raw_rank_view64_test.py` is stale on the base: it creates no
`vocab` file while `pfp_rows` has always opened one; it was not part of the W4
test list and is not used here.

## 3. Production results and timing

Host load is shared-host `/proc/loadavg` at start -> end of each run.

| run | workers/lanes | load start -> end | wall | View total | View census | View scatter | View PLCP | exactness |
|---|---|---:|---:|---:|---:|---:|---:|---|
| 100 MB `range_fragment.py` (16 groups) | 16 / 16 | `17.76 11.87 13.09` -> `15.19 12.06 13.11` | test 38.79 s | 0.2954 s | 0.0484 s | 0.0589 s | 0.1800 s | pin `ee8d83b1...`, size 91,598,584 |
| 1 GB `range_fragment.py` (142 groups) | 64 / 64 | `14.53 11.98 13.08` -> `44.00 35.57 22.87` | test 3m37.56s | 1.8445 s | 0.3689 s | 0.4494 s | 0.9968 s | pin `5aa10bac...`, size 846,903,896 |
| 10 GB plan-only g4G | 64 / 64 (`taskset -c 0-63`) | `41.52 35.34 22.93` -> `36.16 39.33 28.22` | 284.78 s | 19.7605 s | 3.7134 s | 4.9187 s | 10.7336 s | `range-plan.txt` byte-identical to W4 |

10 GB plan-only comparison against the W4 same-geometry arm
(`/mnt/nvme1n1/erikg/w4/plan10g-20261217/plan10g-w64-L64-g4G`):

| field | W4 (serial scatter) | W9 (parallel scatter) |
|---|---:|---:|
| View total | 70.6489 s | **19.7605 s** |
| View scatter (`scatter_s`) | 57.5985 s | **4.9187 s** (11.7x) |
| View census / PLCP / RMQ | 3.5745 / 9.0060 / 0.4195 s | 3.7134 / 10.7336 / 0.2945 s |
| `RANGE_FRAG_ROUTE_BUILD wall_s` | 177.9642 s | **125.9262 s** |
| helper session wall | 303.3636 s | **261.6443 s** |
| coordinator total wall | 327.2702 s | **284.778 s** |
| final slots / final bands / max depth | 75,571,776 / 260 / 22 | 75,571,776 / 260 / 22 |
| `RANGE_NATIVE_CAPACITY` slots | 75,571,776 | 75,571,776 |
| `PFP_VIEW_SCRATCH` bytes/peak | 7,437,094,933 / 7,437,094,933 | 7,437,094,933 / 7,437,094,933 |
| plan SHA-256 (`range-plan.txt`) | `ac0f172316b9b6d4f89a03c6bf2008152bb587fb1e21f1efc98340fec7c9d6ec` | same |
| plan file bytes | 23,590 | 23,590 (cmp identical) |
| max RSS (GNU time) | 22,418,128 KiB | 22,411,348 KiB |
| `read_bytes` (View phases) | 0 | 0 |
| work directory retained (`du`) | 0.043 MB (only plan/journal/logs) | 0.043 MB |

W4 ran at load ~24; W9 ran at load ~36-41 (higher shared-host load), so the
10 GB wall improvement is conservative. View scratch files remain unlinked in
the column directory; no temp spool is written by the scatter. Evidence:
`plan10g/result.json`, `plan10g/metrics.tsv`,
`plan10g/plan10g-w64-L64-g4G/{result.json,command.stderr,time.txt}`,
`plan10g/plan10g-w64-L64-g4G/work/range-fragment/range-plan.txt`, and
`plan10g/plan-sha256.txt` (both W4 and W9 hashes).

## 4. Residual risks

* `plan10g` run was plan-only; full 10 GB product emission was not rerun in
  this lane. Exact 100 MB/1 GB whole-container pins plus 10 GB plan byte
  identity and the exhaustive differential fixture cover the changed seam.
* The `starts` column is transiently used as the per-occurrence width buffer
  during the two passes and ends with the same final values; any future code
  that aliases `starts` during `from_parse` would invalidate that assumption
  (none exists).
* Corrupt input that previously failed later with a position message may now
  refuse earlier with `PFP inverse permutation`/`incomplete PFP tape`; valid
  input behaviour and all existing refusal classes are unchanged.
* The 1 GB run's end host load rose to 44 (shared host); the exact pin still
  passed and the View phase timing is dominated by memory/page-cache effects.
