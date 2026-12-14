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
  bounded-concurrency orchestration, row-frame demultiplexing, and context /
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
  expanded once into boundary tiles and cached in RAM. Every other job is
  expanded once by its owning group. Per-group framed row tiles are interleaved
  on the helper's stdout pipe, so all groups' contexts and writers make
  progress concurrently instead of starving behind an earlier group on one
  ordered row stream.
* Rust demultiplexes frames into bounded per-group channels (four frames per
  group), then from each context's row echo into its writer. Only compact group
  artifacts and context tails touch disk. No `rows.*`, `sideband.*`,
  `*.transport`, `*.runs`, or row-equivalent regular file exists.

This removes the old per-group `Engine` reconstruction and the old whole
boundary-job duplication. The cost still present is three one-time Route builds
per run; a cross-phase serialized Route capsule is not implemented. The final
mode also holds boundary-job tiles in RAM (3,126,627,456 bytes at 1 GB; see
`shared-route-1gb/` for the exact accounting). These are backend tiles, not a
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
* the final mux may stream all groups to preserve one job expansion per phase,
  but it never rewrites a validated group. Missing groups are regenerated from
  bounded tiles and compared by the same canonical assembly check;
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
