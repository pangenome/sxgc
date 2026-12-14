# Private production `xsa range-native` mode

## What is production code versus lab

Compiled into the xsa build:

* `xsa/src/range_native.rs` — private orchestrator, no Python/interpreter. It
  creates the plan, runs bounded-concurrency Wires scans, composes Wires,
  invokes the summary-only carry prepass, pipes generator -> context -> writer
  for each group, folds tails, and assembles the container.
* `xsa/runtime/pfp/range_native.cpp` — the plan/Wires/exec primitives, compiled
  into the bundled `range_native` helper by `xsa/build_tools.py`. The helper
  embeds `xsa/runtime/pfp/rows.cpp` so it uses the production Route/Planner/
  Emit and range-summary Wire implementation.
* `xsa/runtime/pfp/rows.cpp` — production `write_direct_summaries()` seam fix
  (`codes.n`, with `codes.n == n + 1` checked).
* `xsa build --pfp ... --range-summaries` default path and existing modes are
  untouched; `range-native` is a new private command only.

Test-only (not used by the production command):

* `gates/prototypes/range-native/run_100m.py` (Python orchestrator) and its
  receipts/logs;
* `xsa/tests/pfp_direct_summary_seam.py`;
* `xsa/tests/range_native_journal.py`.

No runtime Python is invoked by `xsa range-native`.

## Command and artifacts

```
xsa range-native plan|run|resume \
  --raw RAW --map MAP --columns PFP_COLUMNS --work WORK \
  [--output INDEX] [--groups 64] [--workers 8] \
  [--grant 4G] [--cap 4G] [--stage-concurrency 16] \
  --expected-sha HEX --expected-size N
```

`plan` stops after the compact plan; `run` is fresh-only and refuses a
non-empty `WORK/range-native`; `resume` requires an existing journal and never
silently replaces the plan. `--allow-unpinned` is an explicit test escape for
fixtures without a canonical pin.

Everything lives below `WORK/range-native/`, isolated from direct row-route
names:

* `journal.json` — identity and SHA-256/size records for plan, Wires, carries,
  every group, trailer, and published index;
* `range-plan.bin`, `bands.json`, `wires/summary.g`, `carries/carry.g`;
* `scan-g/` for transient Wires scans (`scan.bin` is deleted after compose);
* `final-g/{group,carry,chi,tail}` final fragments, never row shards;
* `trailer`, `logs/`, and the default `index`.

No `rows.*`, `sideband.*`, `*.transport`, or `*.runs` is created.

## Validation / resume rules

The journal is written atomically with identity for raw, `map/seps.bin`, all
five PFP columns (parse/vocab/phrases.ref/inverse/histogram), and
workers/grant/cap/groups. Wires carry the plan hash; carries carry the Wires
content digest; groups carry plan+Wires digests; trailer and index carry the
preceding state digest. Resume re-hashes every artifact it adopts.

* valid journaled plan/Wires/groups: adopt without rerunning the producer;
* missing/corrupt/truncated journaled plan, Wires, carry, group, trailer, or
  index: refuse with the named path, do not rewrite/rebuild it;
* no plan record: refuse resume;
* a stage with no completion record can be executed, but stray unjournaled
  artifacts are not treated as validated work;
* group execution is bounded by `--stage-concurrency` and records each
  completed group immediately. A retry executes only missing groups;
* assembly writes a private temp, checks the canonical SHA/size, then publishes
  and journals. A mismatch cannot become the output.

`xsa/tests/range_native_journal.py --evidence DIR` runs the exact 100 MB
container and mutates plan (corrupt/truncated/trailing/missing), Wires
(corrupt/truncated/missing at several groups), group fragment, and journal.
`production-tests/` contains the refusal stderr and summary from the compiled
mode. The positive control then resumes and adopts all Wires/groups without
changing their mtimes or hashes.

## 100 MB compiled-mode evidence

The compiled `xsa range-native` mode (not Python) produced:

* `91,598,584` B, SHA-256
  `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`;
* byte-identical to `/tmp/rn-final-work/index`;
* all four production Wires byte-identical to `fresh-100m/wires/`;
* no row-spool names;
* plan byte-identical to the lab plan:
  `34d797c07d309c9374971c07fa08104032be2ffe680aa01150e5f19ea8510c12`.

## Limits

* Columns are explicit, validated inputs. Parse/vocab construction and the
  top-level `xsa build --pfp` journal are not yet integrated into this private
  command; this is not `xsa build --range-native`.
* Context still uses `XSA_M20_LOOKUPS=direct`: raw corpus lookups are random
  accesses, and no bounded streamed sideband is claimed. See the scale note in
  `1gb-64/README.md` and the Phase 2 summary for this remaining machine-law
  gap.
* Independent group executors rebuild the PFP Route/Planner and re-expand
  boundary jobs. Wires/final concurrency must therefore be bounded, and the
  measured CPU scaling must be carried into any larger plan.

## 1 GB compiled-mode proof

`production-1gb/` is the same private command at 1 GB / 64 groups / 16
concurrent executors. It produced the exact 846,903,896-byte canonical index
`5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` and
byte-matched the pre-existing canonical index and the lab's exact index. The
plan, all 64 Wires, and all 63 carries match the lab proof. Overall wall was
21:42.06; CPU and occupancy are in that directory's README, with per-stage
breakdown and scaling analysis in `1gb-64/README.md`.

`production-tests-1gb/` then exercised the journal suite on this 64-group
work: every corrupted/truncated/missing plan, Wires (groups 0/32/63), group
63 artifact, and truncated journal was refused by name. The validated resume
control adopted the exact index. The group/Wires/journal files were restored
after each mutation, and the final container still `cmp`-matches canonical.
