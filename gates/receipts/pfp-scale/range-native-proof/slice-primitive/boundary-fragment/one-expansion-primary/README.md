# W11 one-expansion Phase A primary wiring (gated prototype)

Base: `main` `a1415b9b`. Isolated worktree only; no push/merge. No
Emender/Tier-2 or Architecture-B edits. Default path, pins, journal v4,
chi-only writer, tail v2 and group log are unchanged. Default activation
remains **NO-GO** (see blockers below).

The prototype is still double-gated by compile-time `-DONE_EXPANSION_PROTOTYPE`
(`XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1`) and runtime
`ONE_EXPANSION_PROTOTYPE=1`. With the gated binary and the runtime env unset the
100 MB default run reproduces pin `ee8d83b1...` with no `ONE_EXPANSION_*` lines.

## 1. What changed

### Phase A primary source: grid-derived local Wires summary

- `xsa/runtime/bit6/one_expansion_grid.hpp`:
  - `GridAccum` now derives exact per-run Wires boundary metadata while it
    accumulates the order-integrated descriptor grid:
    * `TailRef` row references (`position(rank)+off`,
      `position(successor rank)-left`, literal sentinel) are resolved only when
      a run closes; `same_tail_ref` avoids duplicate position reads for
      single-row runs.
    * positive/offset-zero homogeneous singleton blocks: `top = seam(prev,key)`,
      `interior = lce(r,hi-1)-off` and `last_h = previous_lcp(hi-1)-off` for
      mass>1 (literally the `Emit::expand` singleton LCP rule);
    * certified homogeneous tie blocks: min/max endpoint successor probes per
      stream (`homog_tie_endpoint_successor_probes`), interior
      `left + lce(s_min,s_max)`, and a second-tail probe only for the last-row
      LCP (`homog_tie_second_tail_probes`);
    * mixed tie blocks: each row's `h` from the same `previous_lcp`/`lce` rule
      as `union_group`, fed into row blocks;
    * zero-mixed singleton rows use the singleton occurrence `h` rule and their
      observed predecessor symbols;
    * `prev_key` starts each job from the retained scan's job `prev` and advances
      over group keys exactly as `Emit::expand` does (including the cross-job
      last-slot seam).
  - `DerivedWires` mirrors `LocalWireSummary`/`DirectGroupScan`: first/last row
    `p,h,b`; first/last `RunFields`; per-symbol count/bytes; and the middle-run
    `DirectGroupScan` fields (`have_run`, `first_run`, `last_run`, `runs`,
    `min_clamp`, `max_raise`, `cold` `SweepState`, counts/bytes, head/tail run
    directories). A one-run pending queue excludes run 0 and the final run from
    the middle sweep exactly like `LocalWiresSink`; `SweepState` padding is
    canonicalized to zero so saved local wires are byte-deterministic.
  - New counters: `run_seam_calls`, `run_position_reads`, `run_lce_calls`,
    `run_prev_lcp_calls`, `homog_tie_endpoint_successor_probes`,
    `homog_tie_second_tail_probes`. `sampled_tail_position_reads` stays zero.
  - Exact/unsupported jobs still set `out_.supported=false` and are an explicit
    fallback (`ONE_EXPANSION_GRID_FALLBACK ... source=Wires`).
- `xsa/runtime/pfp/range_fragment.cpp`:
  - `scan_local_lane_retained` pre-checks the range for exact/rank-window jobs.
    For a supported range under the runtime gate it skips the retained Wires
    `expand<1>` **entirely** (`RANGE_FRAG_WIRES expand_rows=0`) and builds the
    `LocalWireSummary` from `DerivedWires`. Exact/oversize/unsupported ranges
    keep the existing Wires expansion as fallback.
  - `ONE_EXPANSION_VERIFY_WIRES=1` runs both paths and compares every
    `LocalWireSummary` field (boundary rows, first/last and middle run fields,
    clamp/raise envelope, cold sweep state, count/bytes, head/tail run
    directories); all 16 ranges matched exactly on 100 MB.
  - `ONE_EXPANSION_GRID` now reports `primary_wires`, the new run/boundary
    counters and explicit probe counts. The grid still checks rows/runs,
    m12/m13 seed counts, first/last run fields and global closed-run
    ownership/`m11_samples_seed` (`ownership=1`).
- `xsa/tests/one_expansion_gate.py`: requires `primary_wires=GROUPS`,
  `expand_rows=0`/`expand_s=0`, `replay_rows=100000503`, explicit homogeneous
  tie endpoint probes, `position_reads=0`, and 16/16 `writer-carry` exact bytes
  in addition to the 48/48 fragment/tail/chi-carry artifacts.
- `xsa/tests/one_expansion_primary_test.py` (new): fast gate-off/gated primary
  equality plus optional forced-oversize fallback equality (`source=Wires`).
- `lean/PfpGridAlgebra.lean`: small core theorem `localSamples_mod` (the
  per-range sampler depends on the incoming run base only mod S); core Lean
  only, no Mathlib/sorry/new axioms (`#print axioms` in `lean.log`).

## 2. 100 MB gate (paired fresh default vs gated primary)

Same 146-job/16-range/16-lane geometry as W7: target 1,000,000, grant=cap
1 GiB,
`/tmp/range-summary-100m/columns`.

Commands:

```
# fresh default/off (gated binary, runtime env unset)
/tmp/w11-target/release/xsa build --pfp .../inputs/raw --docs-map .../inputs/map \
  --range-native-internal /tmp/range-summary-100m/columns \
  --range-native-work /tmp/w11/default/rf --range-native-fragments \
  --range-native-groups 16 --range-native-workers 16 \
  --range-native-expand-lanes 16 --range-native-target 1000000 \
  --range-native-grant 1073741824 --range-native-cap 1073741824 \
  --expected-sha ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c \
  --expected-size 91598584

# gated primary
ONE_EXPANSION_PROTOTYPE=1 /tmp/w11-target/release/xsa build ... \
  --range-native-work /tmp/w11/primary2/rf ...
```

Both exit 0 with `91,598,584` bytes and SHA-256
`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`.
`one-expansion-gate-100m.log`:

```
ONE_EXPANSION_GATE_PASS pin=ee8d83b1d41a9cca exact_artifacts=48/48
  writer_carry_equal=16/16 chi_multiset_equal=1 chi_raw=29716347
  chi_byte_identical_ranges=0/16 contexts_text_at_zero=16/16 spool_count=0
  ordinary=29714597 deferred=1745 finish=5 total=29716347
```

- 48/48 = all 16 `fragments/frag.*`, `full/range.*/tail` and
  `full/range.*/chi-carry` byte-identical to fresh default; 16/16
  `writer-carry` also byte-identical; all 16 `wires/local.*` were also
  byte-identical in the paired run.
- Raw chi emission order changes as expected (0/16 raw chi byte-identical) with
  equal per-range raw multisets and total `29,716,347`.
- One Route build, 16/16 contexts `text_at_calls=0`, v4 journal /
  `writer_mode=chi-only` / `tail_contract=xsa-range-tail-v2` / 16 group-log
  records, no `rows.*` / `sideband.*` / `*.transport` / `*.runs` files.
- `row_expansions=1` on the gated path: `RANGE_FRAG_WIRES ... expand_rows=0
  expand_s=0.000000`, `RANGE_FRAG_RETAIN ... replay_rows=100000503` (the single
  replay expansion). `default-100m-stages.stderr` still shows
  `expand_rows=100000503` on the default/off path.

### Phase A counters (100 MB, gated primary)

```
ONE_EXPANSION_GRID enabled=1 ranges=16 checked=16 fallback=0 primary_wires=16
  exact_jobs=0 rows=100000504 local_runs=38647523 closed_runs=38647521
  ownership=1 m11_samples_seed=603868
  view_ops=15093089 position_reads=0
  pos_singletons=79315486 zero_singletons=2689467 ties=3102452
  homog_ties=2110181 mixed_ties=992271 successor_reads=14835432
  slot_cache_reads=92745049 after_head=95434516 span=107154107 heap_ops=14827180
  cache_verify=11315 cache_verify_mismatches=0 order_cached=92745049
  order_monotonic_checks=95434370
  run_seam_calls=85107405 run_position_reads=49845542 run_lce_calls=8037307
  run_prev_lcp_calls=5873557 homog_tie_endpoint_successor_probes=7293509
  homog_tie_second_tail_probes=128333
  grid_cpu_s=45.908292 cert_ops=3004306 cert_bytes=6341066 cert_cpu_s=0.851810
```

- Sampled-tail position reads remain **0** (`position_reads=0`); the only
  successor probes added are the homogeneous-tie endpoint/second-tail probes
  above, counted explicitly. Run boundary positions/LCPs are resolved through
  `TailRef`s when each run closes, not as a sampled-tail prepass.
- Under `ONE_EXPANSION_VERIFY_WIRES=1` (both paths, extra diagnostic run), all
  16 ranges' derived `LocalWireSummary` compared equal to the Wires expansion
  (`verify-wires-exact-100m.log`); the diagnostic run still shows
  `expand_rows=100000503` because it intentionally runs both.

### Wall / CPU / load (100 MB)

| run | total wall | helper session wall | user CPU | sys CPU | max RSS |
|---|---:|---:|---:|---:|---:|
| fresh default/off | 16.750928 s | 14.058734 s | 192.36 s | 6.93 s | 2,974,224 KiB |
| gated primary | 17.493984 s | 14.750015 s | 189.90 s | 6.94 s | 2,971,520 KiB |
| gated verify (diagnostic, both paths) | 24.426291 s | 21.583746 s | — | — | — |

Gated phases: retained_scan `6.046215 s`, compose `0.003608 s`, replay
`5.627083 s`, save `0.025975 s`, `order_s=37.781806` (lane CPU sum),
`replay_expand_s=76.575087`, grid CPU `45.908292` + cert `0.851810` (lane CPU
sum). Host load avg observed during the receipt window: `53.08 50.86 45.03`
(1/5/15 min), 1 GB run before/after `41.82 -> 58.62`; earlier 100 MB fallback
run saw `85.03`. These are not isolated-machine timings.

## 3. 1 GB parity (feasible; completed)

Command (`g160 w64 L64 target=10000006 grant=cap 1GiB`, `/tmp/raw1g`,
`/tmp/cols1g`):

```
ONE_EXPANSION_PROTOTYPE=1 /tmp/w11-target/release/xsa build --pfp /tmp/raw1g \
  --docs-map .../rolling-build-1g-U4MRhu/in/map \
  --range-native-internal /tmp/cols1g --range-native-work /tmp/w11/primary-1g/rf \
  --range-native-fragments --range-native-groups 160 --range-native-workers 64 \
  --range-native-expand-lanes 64 --range-native-target 10000006 \
  --range-native-grant 1073741824 --range-native-cap 1073741824 \
  --expected-sha 5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b \
  --expected-size 846903896
```

PASS: exit 0, index `846,903,896 B` SHA-256 `5aa10bac...` (142 ranges), total
wall `111.799991 s` (helper `92.205054 s`, user `3181.71 s` sys `202.54 s`, max
RSS `40,127,012 KiB`). Phase A counters:

```
ONE_EXPANSION_GRID enabled=1 ranges=142 checked=142 fallback=0 primary_wires=142
  exact_jobs=0 rows=1000000666 local_runs=368036651 closed_runs=368036627
  ownership=1 m11_samples_seed=5750573 view_ops=198688301 position_reads=0
  ... run_seam_calls=798648752 run_position_reads=473695446
  run_lce_calls=109817202 run_prev_lcp_calls=69158340
  homog_tie_endpoint_successor_probes=79101316
  homog_tie_second_tail_probes=1372480
  grid_cpu_s=706.873084 cert_ops=28922510 cert_bytes=63568056 cert_cpu_s=10.667879
```

`RANGE_FRAG_WIRES ... expand_rows=0`, `RANGE_FRAG_RETAIN ... replay_rows=1000000665`
(row_expansions=1). 142 writer records total: events `368,036,627`,
ordinary `283,282,522`, deferred `14,405`, finish `0`, total/ref
`283,296,927` raw chi witnesses. Local wires/fragment/chi-carry/writer-carry
were `142/142` byte-identical to the banked 1 GB W3 default artifacts; tails
are not comparable because the banked W3 run predates the W5 tail-v2
`XSAFRGT2` contract (current tails carry `XSAFRGT2`).

## 4. Fallback / gate-off / refusal tests

- `primary-fallback-test-100m.log`:
  `ONE_EXPANSION_PRIMARY_PASS pin=ee8d83b1d41a9cca size=91598584
  primary_wires=16 expand_rows=0 default_off_clean=1
  fallback="ONE_EXPANSION_GRID_FALLBACK ranges=2 unsupported=2 exact_jobs=0 source=Wires"`.
  The forced-oversize `--range-native-groups 2 --range-native-expand-lanes 16`
  geometry keeps the exact index pin and reports 2 fallback ranges with the
  Wires expansion (`expand_rows=100000503` on that geometry) and source=Wires.
- `primary-test-tiny.log` + `fixture/`: tiny `fixture.xml` (2305 rows, m=68,
  2 ranges) default vs gated exact equality (`89e260e7...`, 12,808 B),
  `primary_wires=2`, `expand_rows=0`, gate-off clean. The pre-existing
  all-banana empty-chi fixture refuses identically with and without the gate
  (`BOUNDARY_LAB_FATAL: empty chi/context artifact`), so it was not used.
- `one-expansion-test.log`: `ONE_EXPANSION_TEST_PASS cases=5 failures=0`
  (adds open-boundary ownership/sample-phase algebra, grid ownership, capsule
  refusals, append-only, code-zero finish clamp).
- `descriptor-grid-test.log`: `DESCRIPTOR_GRID_PASS ...`.
- `refusal.log`: gated child without `--chi-fragment` refuses before work:
  `FATAL xsa_finish: one-expansion prototype requires --chi-fragment` (rc=2);
  the W7 parent/capsule-truncation refusal remains unchanged
  (`one-expansion-integration/refusal.log`).
- Non-gated compile path syntax check: `g++ -fsyntax-only` without
  `-DONE_EXPANSION_PROTOTYPE` passed (no runtime change on the default path).
- Lean: `lake build PfpGridAlgebra` passed; `localSamples_mod` is in
  `lean.log` with no new axioms/sorry.

## 5. Remaining wiring, blockers and go/no-go

Implemented in this pass:
1. Order-integrated exact descriptor grid is the primary source of the
   retained local Wires summary for supported ranges; the retained Wires
   `expand<1>` row expansion is removed on the gated path (`row_expansions=1`).
2. Exact agreement of the derived `LocalWireSummary` with the Wires expansion
   on all 16 ranges at 100 MB (verify mode), including first/last runs,
   middle-run DirectGroupScan clamp/raise/cold state, counts/bytes, head/tail
   directories and boundary row fields.
3. Sample-tail accounting: zero sampled-tail position prepass reads; exact run
   tail positions are derived from `TailRef`s for the Wires summary; endpoint
   successor/second-tail probes for certified homogeneous ties are explicit
   counters. The replay `FragEncoder` still obtains m11 values from the single
   replay expansion (no additional prepass reads).
4. 100 MB + 1 GB exact pins, artifact parity and forced-oversize fallback
   evidence; core Lean `localSamples_mod`.

Still open before default activation:
- **Exact/rank-window job fixture is not exercised**: `exact_jobs=0` at
  100 MB, 1 GB and tiny fixture. The code explicitly marks exact jobs
  unsupported (`supported=false`, `ONE_EXPANSION_GRID_FALLBACK source=Wires`)
  and forced oversize fallback is tested, but a real exact-job fixture gate is
  still needed.
- **Sampled-tail values still come from the single replay expansion**, not
  persisted per-sampled-run TailRefs. Storing per-sampled-run refs requires
  knowing the global run-base phase (or a bounded phase-free representation);
  the prepass already has zero sampled-tail position reads and all run tail
  refs are validated against Wires in verify mode.
- **Cost**: grid boundary metadata adds work: at 100 MB `view_ops` rose from
  W7's shadow 7,671,247 to 15,093,089 (run positions/LCEs) and grid CPU to
  45.9 s (lane sum); wall was 17.49 s gated vs 16.75 s default (+0.74 s),
  versus W7 shadow's +7.7 s. At 1 GB grid CPU was 706.9 s (lane sum) with wall
  111.8 s. Further optimization (fusing certificate/run endpoints) is open.
- 10 GB parity, 64-range/adversarial continuation fixtures, and any default
  activation remain follow-up.
- Pre-existing empty-chi range contract (`emit_range_one` requires nonempty chi
  and tail) still refuses valid zero-witness ranges identically in both paths.

**Go/no-go:** GO for the gated Phase A primary wiring prototype; **NO-GO for
enabling one-expansion as the production default** until exact-job fixtures,
cost, 10 GB parity and the sampled-tail persistence decision are closed. The
default/off path, pins and journal contracts remain unchanged.
