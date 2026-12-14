# Private `xsa build --pfp --range-native-internal` mode

The experimental executor is no longer a second public `xsa range-native`
command. The public dispatch was removed. The private/opt-in entry is now:

```
xsa build --pfp RAW --docs-map MAP \
  --range-native-internal PFP_COLUMNS --range-native-work WORK \
  [--range-native-resume | --range-native-plan] \
  [--range-native-groups N] [--range-native-workers N] \
  [--range-native-grant BYTES] [--range-native-cap BYTES] \
  [--range-native-stage-concurrency N] [--range-native-expand-lanes N] \
  [--expected-sha HEX --expected-size N | --allow-unpinned] [-o INDEX]
```

`--range-native-internal` is intentionally absent from normal `xsa build`
help and from the ordinary parser. It supplies already-validated PFP columns;
this private mode does not yet replace the normal parse/vocab stages of
`xsa build --pfp`. A normal `xsa build --pfp ...` keeps its existing behavior,
journal, and defaults. If the hidden flag is absent, this code is unreachable.

## Production code versus lab

Compiled xsa/C++:

* `xsa/src/range_native.rs` — private build-mode dispatcher, journal,
  bounded-concurrency orchestration, credit-driven group sockets, and context /
  writer pipes. No runtime Python.
* `xsa/runtime/pfp/range_native.cpp` — bundled `range_native` helper, built by
  `xsa/build_tools.py`. It embeds `xsa/runtime/pfp/rows.cpp` and uses the
  production Route/Planner/Emit and range-summary Wire code.
* `xsa/runtime/pfp/rows.cpp` — production `write_direct_summaries()` uses
  `CodeMap.n` for the direct scan seam.

Test-only:

* `gates/prototypes/range-native/run_100m.py` — original Python lab driver;
* `xsa/tests/pfp_direct_summary_seam.py`;
* `xsa/tests/range_native_journal.py`, which invokes the hidden build mode.

The older `production-1gb/` and `1gb-64/` receipts were produced through the
previous private command spelling before it was removed. They remain valid
experimental evidence for the same compiled helper/orchestrator core. The
current internal-build spelling is exercised by the shared-route proofs and
the journal test suite.

## Shared route and bounded row movement

There are three route builds per fresh run, independent of group count: plan,
Wires, and final mux execution:

* `wire-all` builds one `Engine`, then expands every backend job exactly once
  into bounded per-job tiles. A single ordered consumer feeds each group's
  `ScanSink` at the exact group row boundaries. Boundary jobs are not
  re-expanded.
* `exec-mux` also builds one `Engine`. Jobs that touch multiple groups are
  expanded at most once into boundary tiles; every other job is expanded once
  by its owning group. A group is only started after Rust grants a
  context/writer slot, so there is no all-group batch barrier and no lane is
  lost to an inactive group. Boundary tiles are created lazily by the first
  token-bearing group that needs them; a resume that runs only one group does
  not expand unrelated jobs/tiles.
* Each group has its own Unix data socket, so a slow group applies backpressure
  only to itself. Rust grants slots through a control socket, starts the
  context/writer, forwards that group's framed tiles into the context, then
  forwards the context's row echo into the writer. Only compact group artifacts
  and context tails touch disk. No `rows.*`, `sideband.*`, `*.transport`,
  `*.runs`, or row-equivalent regular file exists.

This removes the old per-group `Engine` reconstruction and the old whole
boundary-job duplication. The cost still present is three one-time Route builds
per run; a cross-phase serialized Route capsule is not implemented. The final
mode also holds boundary-job tiles in RAM only for groups actually being
executed (3,126,627,456 bytes in a full 1 GB run; see the work-queue receipts
for exact accounting); unrelated boundary tiles are not built on resume. These are backend tiles, not a
durable row spool, and they are bounded by the plan's group cuts.

## Journal and resume

The private mode writes `WORK/range-native/journal.json` atomically. It records
identity for raw, map, all five PFP columns, workers/grant/cap/groups, and
SHA-256/size for plan, Wires, carries, group artifacts, trailer, and index.
Wires carry the plan hash; carries carry the Wires digest; groups carry
plan+Wires; trailer/index carry the preceding state. Resume validates every
adopted artifact before running anything.

* corrupted, truncated, or missing journaled plan/Wires/carries/groups/
  trailer/index is refused by name and is not silently rebuilt;
* a stage with no completion record may run, but an unjournaled file is not
  adopted as validated work;
* resume sends helper tokens only for missing groups. Valid groups keep their
  artifacts and no token, context, or tile expansion is launched for them.
  Missing groups are regenerated from bounded tiles and compared by the same
  canonical assembly check (a one-group 1 GB recovery expanded 3 backend jobs,
  not 278);
* a normal build does not read or write this private journal.

`xsa/tests/range_native_journal.py` exercises plan, Wires, group, and journal
corruption/truncation/missing cases through the hidden build entry, then a
validated resume that must not change Wires/group mtimes or hashes.

## Known limits

* PFP columns remain explicit validated inputs; integration with the normal
  parse/vocab stages is still future work.
* Context remains `XSA_M20_LOOKUPS=direct`. The bounded frame stream solves
  row movement, not the context lookup law. No streamed sideband or
  no-random-file context is claimed; see `phase-E-context-law.md`.
* Route construction still has a superlinear component in corpus/vocab scale,
  but it is now paid once per phase rather than once per group. The
  shared-route receipts report current CPU scaling honestly.
* `--allow-unpinned` exists for fixtures. Canonical runs use the expected
  SHA-256/size pin and refuse a mismatch before publication.

## Architecture correction: central queue/mux is transitional

The current exact private checkpoint retains a global delivery queue and
per-group row sockets (`exec-mux`).  This is a bounded regression vehicle, not
the independent-range end state.  A range does not own its execution: lanes still fetch its jobs from a central
queue, boundary jobs are still represented by whole-job shared tiles, and
Rust still reassembles framed row payloads.  These mechanisms are explicitly
marked for removal; do not tune or extend them as a production answer.

The next implementation must follow `INDEPENDENT_RANGE_TARGET.md`: an
up-front compact range/slice plan, exact row-addressable emit slices, local
Wires scans plus a compact carry prefix, and final assembly from independent
range fragments only.  The current `expand_interval(..., FilterSink)` is the
exact semantic oracle but is not acceptable as the final executor because it
re-expands whole intersecting jobs.

Exact cancellation and recovery guarantees from this checkpoint must carry
forward: helper death kills/reaps context/writer descendants, no context waits
forever on a missing producer, and resume regenerates only missing ranges.
