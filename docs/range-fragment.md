# Private boundary-fragment range-native executor

This is the compiled integration of the boundary-fragment range-native proof
into the single `xsa build` surface.  The front door remains `xsa build --pfp`;
the mode is private/opt-in and is not a second public command.

```
xsa build --pfp RAW --docs-map MAP \
  --range-native-internal PFP_COLUMNS \
  --range-native-work WORK --range-native-fragments \
  [--range-native-resume | --range-native-plan] \
  [--range-native-groups N] [--range-native-workers N] \
  [--range-native-grant BYTES] [--range-native-cap BYTES] \
  [--range-native-expand-lanes N] [--range-native-target ROWS] \
  [--output INDEX] \
  [--expected-sha HEX --expected-size N | --allow-unpinned]
```

The compiled helper `range_fragment` is built in the same bundle and build path
as `range_native`; no interpreter is used at runtime.  It reuses the production
Route/Planner/Emit and finisher code via the same translation units as the lab.

## Journal and artifacts

Work lives in `WORK/range-fragment/`:

- `range-plan.txt` — range cuts chosen from coarse Route job edges (no row scan
  for boundary planning; descriptor-only seam spans are scanned in parallel).
- `wires/local.G`, `carries/carry.G`, `carries/full.G` — per-range parallel
  local Wires summaries, compact carries and production GroupCarry state.
- `ranges.txt` — final range plan with fresh/continued boundaries.
- `fragments/frag.G` — canonical m1/m11/m12/m13 boundary fragments.
- `full/range.G/{chi,tail,group,chi-carry}` — chi witness fragment, context
  tail, m1/m5 writer group and carry for each range.
- `trailer` — balanced `range-fold` of the context tails.
- `journal.json` — identity and SHA-256/size records for every stage/artifact.
- `index` — published container, verified against the expected pin before
  rename.

Resume re-hashes every journaled artifact before adoption.  A corrupt,
truncated, or missing plan, Wires file, compact/full carry, ranges file,
fragment, group, trailer or index is refused by name and no producer is run.
An unjournaled stage may execute; an unjournaled file is never adopted.
Fresh mode refuses a non-empty `WORK/range-fragment/`.

## One Route build

The production path starts one long-lived compiled `range_fragment` helper
session; its single `rn::Engine` (View + Route + postings) serves the plan,
Wires and replay stages.  The Rust coordinator keeps journal ownership and
artifact verification: it sends `plan`, `wires` and `run <ids>` commands on the
helper stdin only after the previous stage's journal record is durable, and the
helper reports completion lines on stdout (`logs/stages.stdout` /
`logs/stages.stderr`).  It still verifies every adopted artifact and refuses
corruption before starting the session.  The session logs
`RANGE_FRAG_ROUTE_BUILD builds=1` after its one Route construction.  This
avoids serializing Route state across processes (which would require persisting
the View's scratch mappings and posting payload) while keeping one public
`xsa build` surface, compiled helpers only, bounded RAM, and the existing
journal/adoption semantics.

The boundary-protocol ranges may cut inside a run and off the m1 1024-run grid;
the fragment assembler rebuilds canonical m1/m11/m12/m13, and the private
`XSA_PFP_FRAGMENT_WRITER` environment only relaxes the standalone finisher's
m1-grid refusal for the per-range chi/writer child.  Public `xsa_finish` and
`xsa build` defaults do not set it.

## Context law

The range path uses the exact LCP-delta sideband produced by the production
row emitter.  The per-range sideband travels through a bounded pipe (fd 3;
`XSA_CTX_SIDEBAND_FD`) from a bounded writer queue to `xsa stream-context` in
`XSA_M20_LOOKUPS=sideband` mode; no `sideband.*` regular file is created and
`stream-context` performs zero `text.at` calls.  The old `direct` lookup mode
remains available only as a lab comparison (`BOUNDARY_M20_SIDEBAND` unset).

## Tests

- `python3 xsa/tests/range_fragment.py xsa/target/release/xsa` — exact 100 MB
  build plus corruption/missing/adoption checks for plan, Wires, carries,
  ranges, fragments, groups and journal.
- `python3 xsa/tests/range_fragment_cancel.py xsa/target/release/xsa` — killing
  the range helper terminates xsa and reaps every context/writer descendant.

## One-command normal `xsa build --pfp` integration

Setting the private environment gate `XSA_BUILD_RANGE_FRAGMENTS=1` on a normal
one-command build runs the same compiled helper after parse/rank/vocab:

```
XSA_BUILD_RANGE_FRAGMENTS=1 \
XSA_RANGE_FRAGMENT_GROUPS=16 XSA_RANGE_FRAGMENT_LANES=16 \
XSA_RANGE_FRAGMENT_TARGET=1000000 XSA_RANGE_FRAGMENT_GRANT=1073741824 \
xsa build --pfp RAW --docs-map MAP -T SCRATCH -o INDEX
```

The workflow lives in `SCRATCH/.xsa-pfp-*/range-fragment-work/range-fragment/`
and emits the canonical container directly; no `rows.*` stage is written.  The
normal emit stage adopts an existing validated journal on resume.  Explicit
column mode remains available for isolated gates, and all public defaults and
existing row behavior are unchanged.

Validated one-command 100 MB exact build (fresh scratch): output SHA
`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`,
91,598,584 B, byte-identical (`cmp_rc=0`) to the canonical container; no rows
files in scratch.  The sideband context path is used (`text_at_calls=0`).
