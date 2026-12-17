# W7 one-expansion production-integration prototype (Phase A/B shadow)

Base: `main` `42a76c8f`. Isolated worktree only; no push/merge. No
Emender/Tier-2 or Architecture-B edits. Default production behavior, replay
path, pins, journal v4, chi-only writer, tail v2 and group log are unchanged.

The prototype is gated twice:

- compile-time `-DONE_EXPANSION_PROTOTYPE` (passed by `build_tools.py` only
  when `XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1`); and
- runtime `ONE_EXPANSION_PROTOTYPE=1` (the helper also sets it only for the
  private chi-only writer child).

Default helper and `xsa_finish` binaries contain zero `ONE_EXPANSION_PROTOTYPE`
strings; the gated helper/finisher contain the gate. With the gated binary and
the runtime env unset, the 100 MB default path reproduces the canonical pin and
shows no `ONE_EXPANSION_*` stage lines.

## 1. What was implemented

### Phase A — order-integrated exact descriptor grid (shadow/check)

- `xsa/runtime/bit6/one_expansion_grid.hpp` (new, gated include only):
  - `order_cached()` gathers the same production `Emit::pack` slots and runs
    the unchanged production `Emit::sort_slots()` comparator, caching the
    predecessor byte in the unused upper `Slot.code` bits only when
    `Emit::pair && payload <= 56` (`Slot` stays 24 B; `unpack` masks with
    `value_mask`); monotonicity is checked on every job.
  - `GridAccum` adapts the W6 optimized grid to production types:
    positive-offset singleton collapse, offset-zero homogeneity certificate
    collapse / occurrence scan, homogeneous tie collapse before merge, mixed
    tie sorted successor merge with per-stream certified symbols, explicit
    exact/rank-window fallback (`supported=false`, `exact_jobs` counted),
    first/last run fields, per-symbol run-count/byte seeds for m12/m13, and
    **zero sampled-tail position reads**.
  - `LocalWireSummary::oe_grid` carries the per-range result.
- `xsa/runtime/pfp/range_fragment.cpp`:
  - in the retained pass (`scan_local_lane_retained`) the ordered slots are
    accumulated into the grid alongside the existing Wires `expand<1>` pass;
    the existing Wires summary remains authoritative and the fallback path.
    A supported grid must agree with Wires on rows, local runs, per-symbol
    run/byte counts, and first/last run fields, or the helper refuses.
  - the offset-zero homogeneity certificate is built once per session
    (`ONE_EXPANSION_GRID_CERT`) and shared read-only by all lanes; its view
    reads, bytes and CPU are charged explicitly.
  - after `LocalWireComposer` finishes, the grid global ownership formula
    `C_g = R_g - e_g`, `B_g = sum_{i<g} C_i` is checked against
    `ranges[g].first_run/runs` and `composer.run_prefix`, and per-range m11
    sample counts are derived from the global closed-run ownership; each
    replay fragment's `m11.size()` is checked against its grid seed count.
  - oversize/non-retained ranges and exact jobs are counted as explicit
    `ONE_EXPANSION_GRID_FALLBACK` (`source=Wires`), not silently accepted.

### Phase B — W1 first-touch chi writer with bounded capsule and delayed resolve

- `xsa/runtime/bit6/one_expansion_capsule.hpp` (new, gated include):
  fixed 96-byte header (`range_id`, `range_from`, `range_to`, `corpus_n`,
  `events`, `ordinary`, `ref_chi`, payload sizes, FNV checksum) + trivially
  copyable `chi_transducer::Summary` (10,864 B) + `chi_transducer::State`;
  parse refuses bad magic/version/length/checksum/identity; `append_u64s()`
  opens `O_WRONLY|O_APPEND` (never `O_TRUNC`).
- `xsa/runtime/bit6/stream_finish.hpp`:
  - in the private `--chi-only` child under the gate, closed `RunScanner`
    events are fed to `chi_transducer::Transducer::Builder`; ordinary
    first-touch witnesses stream immediately through `WitnessBitmap` into the
    existing sparse chi fragment (`SPARSE_FILE`). A parallel
    `SweepImpl<ChiNullSink>` reference records the exact pre-finish state/count
    for validation; `blocks->add()` keeps the run/directory carry fields.
  - after flushing ordinary witnesses the child returns only the bounded
    capsule on its stdout pipe (no new journaled artifact); it does not apply
    the terminal finish clamp.
  - the helper (`range_fragment.cpp`) reads the capsule through a bounded pipe
    reader while streaming rows, resolves `Transducer::resolve(summary,
    incoming_carry)`, validates resolved state and witness count against the
    child reference sweep, appends deferred witnesses to the same chi fragment
    with `O_APPEND`, applies `finish_clamp()` only at corpus end, verifies and
    rewrites the outgoing `writer-carry` sweep fields from the resolved state.
    The capsule reader is joined on child failure/refusal; the fused
    `RangeEmitSession` explicitly refuses the gate (not wired there).
- `xsa/build_tools.py`, `xsa/build.rs`, `xsa/runtime/tools/build_slim_dump.sh`:
  opt-in `XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1` adds
  `-DONE_EXPANSION_PROTOTYPE` to the row library, `xsa_finish` and
  `range_fragment` helper compiles; default builds pass no flag.

## 2. 100 MB production gate (Phase A/B/C shadow)

Same 137-job, 16-range, 16-lane, target 1,048,576, grant=cap 1 GiB geometry
and `/tmp/range-summary-100m/columns` as W6. Commands:

```
# default replay (gated binary, env unset)
/tmp/w7-target/release/xsa build --pfp .../inputs/raw --docs-map .../inputs/map \
  --range-native-internal /tmp/range-summary-100m/columns \
  --range-native-work /tmp/w7/rf-100m-default-final --range-native-fragments \
  --range-native-groups 16 --range-native-workers 16 \
  --range-native-expand-lanes 16 --range-native-target 1000000 \
  --range-native-grant 1073741824 --range-native-cap 1073741824 \
  --expected-sha ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c \
  --expected-size 91598584

# gated prototype
ONE_EXPANSION_PROTOTYPE=1 /tmp/w7-target/release/xsa build ... \
  --range-native-work /tmp/w7/rf-100m-oe-final ...
```

Both exit 0, produce `91,598,584` bytes and SHA-256
`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`.

Artifact parity (`one-expansion-gate.log`, evidence copied beside this file):

```
ONE_EXPANSION_GATE_PASS pin=ee8d83b1d41a9cca exact_artifacts=48/48
  chi_multiset_equal=1 chi_raw=29716347 chi_byte_identical_ranges=0/16
  contexts_text_at_zero=16/16 spool_count=0
  ordinary=29714597 deferred=1745 finish=5 total=29716347
```

- `48/48`: all 16 `fragments/frag.*`, all 16 `full/range.*/tail` and all 16
  `full/range.*/chi-carry` are byte-identical to the current default replay;
  16/16 `writer-carry` files are also byte-identical.
- Raw chi emission order changes as expected for W1; every per-range raw
  multiset and the global raw count `29,716,347` match. 0/16 raw chi files are
  byte-identical.
- v4 journal (`format=xsa-range-fragment-v4`, `writer_mode=chi-only`,
  `tail_contract=xsa-range-tail-v2`), 16 `groups.ndjson` chi-only records,
  one Route build, 16/16 contexts `text_at_calls=0`, no
  `rows.*`/`sideband.*`/`*.transport`/`*.runs` files.
- Terminal W1 deferred + finish split:
  `events=38,647,521`, `ordinary=29,714,597`, `deferred=1,745`,
  `finish=5`, `total=29,716,347`; per-range
  `state_ok=1 carry_ok=1` for all 16 ranges.

### Phase A counters (100 MB, final OE run)

```
ONE_EXPANSION_GRID_CERT ops=3004306 after_head=2689467 bytes=6341066 cpu_s=1.280391
ONE_EXPANSION_GRID enabled=1 ranges=16 checked=16 fallback=0 exact_jobs=0
  rows=100000504 local_runs=38647523 closed_runs=38647521 ownership=1
  m11_samples_seed=603868 view_ops=7671247 position_reads=0
  pos_singletons=79315486 zero_singletons=2689467 ties=3102452
  homog_ties=2110181 mixed_ties=992271 successor_reads=7413590
  slot_cache_reads=92745049 after_head=95434516 span=107154107 heap_ops=14827180
  cache_verify=11315 cache_verify_mismatches=0 order_cached=92745049
  order_monotonic_checks=95434370 grid_cpu_s=34.698717
  cert_ops=3004306 cert_bytes=6341066 cert_cpu_s=1.280391
```

- Prepass grid view ops: `7,671,247` (core), zero sampled-tail position reads
  (`position_reads=0`), `3,004,306` certificate view reads (shared once),
  `92,745,049` slot cache reads. Local runs are `38,647,523` across the 16
  ranges; global closed runs are `38,647,521` (`ownership=1`); per-range m11
  seed counts sum to `603,868` and match each fragment's `m11.size()`.
- Order/expansion counters: `order_calls=146`, `order_desc=95,434,516`
  (pass 1 retained; replay `order_calls=0`), `expand_rows=100,000,503` in the
  Wires pass plus `replay_rows=100,000,503` in the replay pass
  (`row_expansions=2`; Phase A has not yet replaced the Wires pass).
  `order_s=48.920966`, `expand_s=60.594247` pass 1, `replay_expand_s=94.078697`
  (summed lane CPU).
- Wall comparison: helper session `21.34 s` gated vs `17.35 s` default;
  total coordinator wall `24.09 s` vs `20.26 s`. The current prototype adds
  grid CPU because it runs as a shadow/check alongside Wires rather than
  replacing it; no speed claim.

## 3. Tests and refusal evidence

- `one-expansion-test.log`: `ONE_EXPANSION_TEST_PASS cases=4 failures=0`
  (grid ownership/m11 sample indices, capsule round-trip + magic/version/
  truncation/trailing/checksum/identity refusals, append-without-truncation,
  code-zero finish clamp).
- `one-expansion-gate.log`: `ONE_EXPANSION_GATE_PASS ...` (artifact/gate/
  counters contract above).
- `refusal.log`:
  - child gate with missing `--chi-fragment`:
    `FATAL xsa_finish: one-expansion prototype requires --chi-fragment`
    (rc=2);
  - gated helper with a child that did not return a capsule:
    `BOUNDARY_LAB_FATAL: one-expansion capsule shorter than its header`
    (rc=1).
- `descriptor-grid-test.log`: `DESCRIPTOR_GRID_PASS ...`.
- `chi-transducer-oracle.log`: `CHI_TRANSDUCER_ORACLE_PASS ...`.
- `selftest.log`: `BOUNDARY_SELFTEST_PASS ...`.
- `range-fragment-py.log`:
  `PASS range-fragment journal: exact=ee8d83b1... groups=16
  refusals=plan/Wires/groups/chi/writer-mode/journal/group-log`.
- `range-fragment-cancel.log`: `{"result":"pass","killed_helper":...,
  "contexts_seen":4,"writers_seen":4,"xsa_rc":1}`.
- `build-pfp.log`: `build --pfp: query, document boundaries, deterministic
  bytes, error cleanup and resume adoption passed`.
- Default/gated binary strings: default helper and `xsa_finish` contain `0`
  `ONE_EXPANSION_PROTOTYPE` strings; gated helper/finisher contain `1`.

## 4. Remaining wiring, blockers and go/no-go

Implemented in this pass:

1. Phase A order-integrated exact grid shadow/check in the retained schedule
   with Wires agreement check, exact/fallback accounting, first/last run and
   m12/m13 seed fields, global closed-run ownership and per-range m11 sample
   counts, zero sampled-tail position reads.
2. Phase B W1 writer path: ordinary first-touch witnesses streamed to the
   existing sparse chi fragment, bounded capsule result channel, helper delayed
   resolve with exact incoming carry, append-only deferred witnesses (no
   `O_TRUNC`), corpus-end-only `finish_clamp`, exact state/carry validation.
3. Phase C artifact parity on 100 MB against the unchanged default replay.

Remaining wiring before any default activation:

- **The Wires row expansion is not yet replaced.** Phase A computes the grid
   as a shadow/check; the retained pass still runs `expand<1>` for Wires
   carry/m12/m13/direct-apply-scan seed fields, so `row_expansions=2`. The
   grid does not yet derive the Wires `DirectGroupScan` cold/min_clamp/
   max_raise/head/tail fields or boundary LCPs; that prefix composition and
   carry path is the main remaining wiring.
- **No sampled-tail value seeding yet.** The grid computes global ownership
   and per-range m11 sample counts without any position reads; resolving the
   actual sampled tail positions / first-tail refs from `TailRef`s (and
   endpoint successor probes for homogeneous ties) remains wired to the replay
   fragment writer.
- **Exact/rank-window jobs are unexercised at 100 MB (`exact_jobs=0`)**; the
   prototype explicitly falls back to Wires and reports
   `ONE_EXPANSION_GRID_FALLBACK` rather than claiming equality.
- **Scale**: 1 GB / 10 GB exact gates, additional 64-range/adversarial
   continuation fixtures, and any default activation remain follow-up.
- **Cost**: with both grid and Wires running, the gated 100 MB helper is
   slower (`21.34 s` vs `17.35 s` wall; grid CPU `34.70 s` + certificate
   `1.28 s`). This is a correctness/gate prototype, not a speed proof.

**Go/no-go:** GO to continue the wiring (replace the Wires pass with
grid-derived seeds/carries + LCP boundary composition, sample-tail seeding,
exact-job path, 1 GB/10 GB parity). **NO-GO for enabling one-expansion as the
production default now**; the current replay/default path, pins and journal
contracts remain unchanged.
