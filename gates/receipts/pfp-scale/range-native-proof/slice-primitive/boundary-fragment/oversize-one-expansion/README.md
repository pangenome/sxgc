# W20 one-expansion Phase A primary grid for oversized/two-pass ranges

Base: `main` `da8035d9`. Isolated worktree only; no push/merge. No
Emender/Tier-2 or Architecture-B edits. The default build/runtime path,
canonical pins, journal v4, chi-only writer, tail-v2 contract and group log are
unchanged. The prototype remains double-gated by compile-time
`-DONE_EXPANSION_PROTOTYPE` (`XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1`) and runtime
`ONE_EXPANSION_PROTOTYPE=1`; compressed chi chunks
(`XSA_BUILD_COMPRESSED_CHI_CHUNKS=1` / `PFP_COMPRESSED_CHI_CHUNKS=1`) and Route
lookahead (`XSA_BUILD_PARALLEL_ROUTE_REFINE=1` / `PFP_PARALLEL_ROUTE_REFINE=1`)
remain private gates. Default activation remains **NO-GO**.

## 1. What changed

### Oversized/two-pass scan: bounded per-job grid accumulation, one expansion

`xsa/runtime/pfp/range_fragment.cpp` adds
`scan_local_lane_oversize` under `ONE_EXPANSION_PROTOTYPE` and routes the
oversize (`load[g] > slot_cap`) scan pool through it in
`wires_and_replay_with_engine`. Under the runtime gate:

- Each whole job of the range is ordered into the lane's existing bounded
  per-job slot arena at offset 0 (`order_cached`, same cached symbol rule
  `pair && payload <= 56`). No range slots are retained across jobs and no new
  spool or corpus-proportional state is added.
- The ordered job slots feed one `one_expansion::GridAccum` in ascending job
  order (deterministic ordered accumulation; the same `process_job` seam/run
  derivation as the retained path). `prev` advances exactly as the Wires scan
  (`span(arena[job.d - 1])`) and the row-0 END sentinel is added when
  `row_base == 0`.
- `oe_acc.finish()` yields the exact `DerivedWires` summary, converted by the
  existing W11/W12 `local_wire_from_grid` and validated against the grid row
  count, local run count, m12/m13 count/bytes seeds and first/last run
  code/length exactly as `scan_local_lane_retained` does.
- The Wires `expand<1>` row expansion is **skipped** for the scan pass
  (`RANGE_FRAG_WIRES expand_rows=0`, `expand_s=0.000000`). The range's single
  full expansion is the existing run-stage replay (`RANGE_FRAG_RUN
  expand_rows=corpus_n`, `RANGE_FRAG_RETAIN replay_rows=0`,
  `row_expansions=1`).
- Exact/rank-window jobs (`job.exact`), partial-job range intervals
  (`first_lo`/`last_hi`), zero-descriptor jobs, or a job exceeding the lane
  arena/sort scratch are pre-filtered and keep the unchanged Wires row scan as
  an explicit `source=Wires` fallback (`ONE_EXPANSION_GRID_UNSUPPORTED` /
  `ONE_EXPANSION_GRID_FALLBACK`); no rows are silently skipped.
- `ONE_EXPANSION_VERIFY_WIRES=1` runs the reference Wires expansion in addition
  and compares every `LocalWireSummary` field (boundary rows, first/last and
  middle run fields, clamp/raise envelope, cold sweep state, count/bytes, head/
  tail run directories) through the existing `check_local_wire_equal`.

The retained path, W1 writer capsule/deferred behavior, chi-only writer child,
tail-v2 context stream, compressed-chunk combined path (W18), and all existing
diagnostics/counters are unchanged. `ONE_EXPANSION_GRID` now attributes
`primary_wires`/`checked`/`ownership`/`m11_samples_seed` to oversized ranges as
well as retained ranges.

### Tests

- `xsa/tests/one_expansion_oversize_gate.py` (new): compares a default and a
  gated work tree for the same geometry in `oversize` or `retained` mode:
  index pin/size, exact fragment/tail/chi-carry/writer-carry/wires bytes,
  per-range raw chi multiset and writer ordinary/deferred/finish
  reconciliation, journal v4/chi-only/tail-v2/group log, 100% contexts
  `text_at_calls=0`, no spool/group/chunk leftovers, `ONE_EXPANSION_GRID`
  counters and m11 seed against the stride sampler, `RANGE_FRAG_WIRES
  expand_rows=0`, and the single expansion location/row count.
- `xsa/tests/one_expansion_primary_test.py`: retained vs forced-oversize
  (nonretained) geometry checks, full artifact/chi/writer parity, m11 seed and
  `row_expansions=1` checks, optional `--verify-wires`, and the W12 exact/
  rank-window fixture explicit `source=Wires` fallback check.
- `xsa/tests/one_expansion_chunk_gate.py`: new `--expect-oversize` mode
  asserting 0 retained / G nonretained ranges, scan `expand_rows=0`, and the
  single run-stage expansion row count (`corpus_n - 1`) for the combined
  one-expansion + compressed chi chunk path.

### Lean invariant

`lean/PfpGridAlgebra.lean` adds two small core Lean theorems (no Mathlib, no
sorry, no new axioms):

- `foldJobs_append`: the per-job ordered `concat` fold splits over job lists.
- `grid_flatten_jobs`: folding the per-job row grids in ascending job order
  equals the grid of the flattened job rows, so accumulating bounded per-job
  slots reproduces the exact range grid without retaining range slots.

`#print axioms` (`tests/lean-axioms.log`) depends only on standard
`propext`, `Classical.choice`, `Quot.sound` (same as existing theorems).

## 2. Exact gates

All compile gates use a fresh target with
`XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1 XSA_BUILD_PARALLEL_ROUTE_REFINE=1
XSA_BUILD_COMPRESSED_CHI_CHUNKS=1` for the gated binary and a separate default
build with no compile gate (`build/binaries.sha256`, `build/*.log`).

| geometry | mode | groups | pin SHA-256 / bytes | result |
|---|---|---:|---|---|
| 100 MB g16/w16/L16/target 1M/grant 1 GiB | retained | 16 | `ee8d83b1...0a9c` / 91,598,584 | 16/16 retained, 16/16 grid primary, scan expand 0, replay 100,000,503, 48/48+16/16+16/16 artifacts/wires exact |
| 100 MB g4/w16/L16/target 1M/grant 1 GiB | forced oversize | 4 | `ee8d83b1...0a9c` / 91,598,584 | 0 retained / 4 nonretained, 4/4 grid primary, scan expand 0, run expand 100,000,503, 12/12+4/4+4/4 exact, chi multiset equal |
| 100 MB g4 combined chunk | forced oversize | 4 | `ee8d83b1...0a9c` / 91,598,584 | chunk gate pass, 16/16 artifacts, 455/455 canonical byte-identical chunks, raw 29,716,347 |
| 1 GB g16/w64/L16/target 10,000,006/grant 1 GiB | forced oversize | 16 | `5aa10bac...ee8b` / 846,903,896 | 0 retained / 16 nonretained, 16/16 grid primary, scan expand 0, run expand 1,000,000,665, 48/48+16/16+16/16 exact, chi multiset equal |
| W12 exact fixture, grant/cap 18,308,400 | exact/rank-window fallback | 2 | `da91df56...` / 275,008 | 1 exact job (20,000 descriptors / 20,000 mass) explicit `source=Wires`, retained filler range grid-primary, artifacts byte-identical |

Gate lines (`tests/`):

```
ONE_EXPANSION_OVERSIZE_GATE_PASS mode=retained pin=ee8d83b1d41a9cca size=91598584
  groups=16 exact_artifacts=48/48 writer_carry_equal=16/16 wires_equal=16/16
  chi_multiset_equal=1 chi_raw=29716347 contexts_text_at_zero=16/16 spool_count=0
  primary_wires=16 scan_expand_rows=0 row_expansions=1 expansion=replay
  expansion_rows=100000503 closed_runs=38647521 m11_samples_seed=603868
  ordinary=29714597 deferred=1745 finish=5 total=29716347
ONE_EXPANSION_OVERSIZE_GATE_PASS mode=oversize pin=ee8d83b1d41a9cca size=91598584
  groups=4 exact_artifacts=12/12 writer_carry_equal=4/4 wires_equal=4/4
  chi_multiset_equal=1 chi_raw=29716347 contexts_text_at_zero=4/4 spool_count=0
  primary_wires=4 scan_expand_rows=0 row_expansions=1 expansion=run
  expansion_rows=100000503 closed_runs=38647521 m11_samples_seed=603868
  ordinary=29715880 deferred=462 finish=5 total=29716347
ONE_EXPANSION_OVERSIZE_GATE_PASS mode=oversize pin=5aa10baceb00b657 size=846903896
  groups=16 exact_artifacts=48/48 writer_carry_equal=16/16 wires_equal=16/16
  chi_multiset_equal=1 chi_raw=283296927 contexts_text_at_zero=16/16 spool_count=0
  primary_wires=16 scan_expand_rows=0 row_expansions=1 expansion=run
  expansion_rows=1000000665 closed_runs=368036627 m11_samples_seed=5750573
  ordinary=283295090 deferred=1837 finish=0 total=283296927
ONE_EXPANSION_CHUNK_GATE_PASS groups=4 pin=ee8d83b1d41a9cca size=91598584 oversize=1
  scan_expand_rows=0 exact_artifacts=16/16 contexts_text_at_zero=4/4 chi_raw=29716347
  phase1_chunks=455 final_chunks=455 phase1_bytes=20895249 chunk_bytes=20895541
  raw_bytes=237730776 saved_bytes=216835235 ratio=11.377
  ordinary=29715880 deferred=462 finish=5 total=29716347
  journal_v4_chi_only_tail_v2=1 no_group=1 no_spool=1 no_temp=1
ONE_EXPANSION_EXACT_PASS pin=da91df56193d2c4d size=275008 groups=2 checked=1
  unsupported=1 exact_jobs=1 exact_desc=20000 fallback="ONE_EXPANSION_GRID_FALLBACK
  ranges=2 unsupported=1 exact_jobs=1 exact_desc=20000 exact_mass=20000 source=Wires"
ONE_EXPANSION_PRIMARY_PASS pin=ee8d83b1d41a9cca size=91598584 groups=16 retained=16
  primary_wires=16 scan_expand_rows=0 replay_rows=100000503 chi_raw=29716347
  default_off_clean=1
ONE_EXPANSION_OVERSIZE_PASS pin=ee8d83b1d41a9cca size=91598584 groups=4 retained=0
  nonretained=4 primary_wires=4 scan_expand_rows=0 replay_rows=100000503
  row_expansions=1 chi_raw=29716347
VERIFY_WIRES_EXACT=1 groups=4 (100 MB) and groups=16 (1 GB); every derived
  LocalWireSummary field matched the reference Wires expansion (rc=0)
```

Default-built binary (`/tmp/w20-target-default/release/xsa`, no compile gate)
runs 100 MB g16 to pin `ee8d83b1...` with no `ONE_EXPANSION_*` lines
(`tests/one-expansion-gate-100m-retained-defaultbin.log`). The W11 100 MB gate
still passes unchanged (`tests/one-expansion-w11-gate-100m.log`).

Unit / algebraic checks: `one_expansion_test` (`cases=5 failures=0`),
`descriptor_grid_test` pass, `chi_witness_chunks_test selftest` pass
(`refusals=22`), `PfpGridAlgebra` builds (`tests/lean-build.log`,
`tests/lean-axioms.log`).

## 3. Counters and wall/RSS

`metrics.tsv` and `gate-summary.json` contain the parsed run tables.
Selected exact counters for the forced-oversize gates:

| run | rows (incl sentinel) | local_runs | closed_runs | ownership | m11 seed | pos reads | run_pos reads | grid_cpu_s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 MB g4 oversize | 100,000,504 | 38,647,522 | 38,647,521 | 1 | 603,868 | 0 | 39,224,811 | 54.81 |
| 1 GB g16 oversize | 1,000,000,666 | 368,036,627 | 368,036,627 | 1 | 5,750,573 | 0 | 375,181,786 | 821.06 |

`m11_samples_seed` equals the stride-6 sampler over the composed closed runs
(`RANGE_FRAG_WIRES runs`) exactly for both scales.

| run | scan expand_rows | expansion rows | session wall | GNU time wall / max RSS |
|---|---:|---:|---:|---|
| 100 MB g16 retained (gated) | 0 | replay 100,000,503 | 17.48 s | (not timed separately) |
| 100 MB g4 oversize (gated) | 0 | run 100,000,503 | 72.85 s | (not timed separately) |
| 100 MB g4 combined chunk | 0 | run 100,000,503 | 68.77 s | 1:11.37 / 546,768 KiB |
| 1 GB g16 oversize default | 1,000,000,665 | run 1,000,000,665 | 223.74 s | 4:08.21 / 10,410,808 KiB |
| 1 GB g16 oversize gated | 0 | run 1,000,000,665 | 273.99 s | 4:58.64 / 10,393,388 KiB |
| 1 GB g16 verify-wires | 1,000,000,665 (reference) | run 1,000,000,665 | 304.78 s | 5:29.31 / 10,466,988 KiB |

Host is shared (other worktrees active); wall/RSS are not isolated-machine
claims. At 100 MB g4 the skipped scan expansion is slightly cheaper to replace
with the grid. At 1 GB g16 forced oversize the `grid_cpu_s=821` is about 10%
above the skipped Wires scan expansion CPU (`expand_s=748` in the default
arm), so the gated scan stage was slower in this shared-host sample; the row
expansions still drop from 2 to 1 and the output is exact. The remaining
two-pass order cost is unchanged for oversized ranges because range slots
cannot be retained across jobs.

## 4. 10 GB full geometry (W17/M5 geometry) — partial (exceeds turn budget)

Command/env is `runs/10g-command.sh`: exact W17 geometry
`--range-native-groups 64 --range-native-workers 32 --range-native-expand-lanes
32 --range-native-target 50000000 --range-native-grant 4294967296
--range-native-cap 4294967296`, pin `5f133df3...` / 7,780,454,408 B, inputs raw
`/mnt/nvme2n1/erikg/pf-10gb.txt`, map `/mnt/nvme2n1/erikg/pilemap100`, columns
`/mnt/nvme2n1/erikg/ladder/d10g-scratch/.xsa-pfp-5ad56391be2f15bb/columns`,
with all compile gates and runtime
`ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1
PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_ROUTE_POOL=64`.
The arm was started from a fresh work directory; the full ~35-40 min run
exceeded this turn's budget, so it was stopped after the complete wires stage
and the first completed run-stage range.  Partial evidence:
`runs/10g-status.log`, `runs/10g-stages-snapshot.stderr`,
`runs/10g-range14-context.stderr`, `runs/10g-range14-writer.stderr`.

Completed exact 10 GB evidence before stopping:

- `RANGE_FRAG_PLAN path=.../range-plan.txt sha256=d126dae1b9431c369a5151df461166f6048f380df94ee7ca686402015d5e6d5e`
  (identical to W17 arm 1/2), `jobs=297 ranges=64 requested=64 target=50000000`;
  `RANGE_NATIVE_PLAN_REFINE jobs=297 scans=0 exact=0 decodes=9129290112
  slots=81844151 local_passes=1`; `RANGE_NATIVE_POOL lanes=32
  slot_cap=81844151`; `final_bands=297`, `root_offsets=9129290112`,
  `refine_parents=39 refine_steps=184 refine_splits=39` (Route parallel +
  lookahead L=128 arm).
- `ONE_EXPANSION_GRID_CERT ops=275219929 after_head=234472723
  bytes=636328980 cpu_s=205.580315` (2*(m+2) bytes, bounded metadata).
- All 64 `RANGE_FRAG_SCAN` lines reported `retained=0` with
  `load` 135,987,391..165,359,846 `> slot_cap=81844151` (0/64 retained, 64/64
  oversized/two-pass), matching the W17 M5 geometry defect this lane closes.
- `ONE_EXPANSION_GRID enabled=1 ranges=64 checked=64 fallback=0
  primary_wires=64 exact_jobs=0 rows=10000000001 local_runs=3474883893
  closed_runs=3474883891 ownership=1 m11_samples_seed=54295061
  position_reads=0 run_position_reads=3552785473 run_lce_calls=1195460934
  run_prev_lcp_calls=733488169 cache_verify_mismatches=0
  grid_cpu_s=8623.972040`; `closed_runs=3474883891` equals
  `RANGE_FRAG_WIRES runs=3474883891`, and stride-6
  `(3474883891-1)//64+1 = 54295061` matches the m11 seed exactly.
- `RANGE_FRAG_WIRES ranges=64 order_calls=297 order_desc=9129290112
  expand_rows=0 expand_s=0.000000 order_s=11079.177644 wires_s=992.464610`
  (`RANGE_FRAG_WIRES_PHASES oversize_scan_s=785.309827`; includes the 205.58 s
  certificate build). `RANGE_FRAG_RETAIN ... slot_cap=81844151
  retained_ranges=0 nonretained_ranges=64 replayed=0 replay_rows=0`.
- First completed run-stage range (`g=14`, `rows=162836848`):
  `ONE_EXPANSION_WRITER ... ordinary=57878365 deferred=109 finish=0
  total=57878474 state_ok=1 carry_ok=1 chi_bytes=67682130`,
  `ONE_EXPANSION_CHUNK_MERGE ... raw=57878474 unique=57878474 chunks=884
  adopted=0 chi_bytes=67682130`, `XSA_FINISH_CHI_CHUNKS raw=57878365
  unique=57878365 chunks=884 bytes=67681969`, `RANGE_FRAG_RANGE wall_s=316.14`,
  and `context.stderr` `SIDEBAND_TIME ... text_at_calls=0` (`runs/10g-range14-*`).

Not completed in this turn: the remaining 63 run-stage ranges, 64/64 context
lines, assemble/`cmp` to the canonical 10 GB container and 64/64 chunk byte
identity.  Those require the fresh full arm (`runs/10g-command.sh`); the
acceptance evidence for this lane is the complete exact 100 MB/1 GB forced-
oversize gates, verify-wires, combined-chunk gate and the above 10 GB
plan/route/wires/first-range partial.

## 5. Files

- `xsa/runtime/pfp/range_fragment.cpp`
- `xsa/tests/one_expansion_oversize_gate.py` (new)
- `xsa/tests/one_expansion_primary_test.py`
- `xsa/tests/one_expansion_chunk_gate.py`
- `lean/PfpGridAlgebra.lean`
- `gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/oversize-one-expansion/`

Source hashes: `sources.sha256`. Changed default contract: no production entry
point outside `ONE_EXPANSION_PROTOTYPE`; default binary pin and all artifacts
match the canonical pins above; no `ONE_EXPANSION_*` lines with runtime env
unset.
