# W34 — W29 + W32 lexical-superband integration (private gated prototype)

Branch worktree from main `bbd02757` merged with W32 tip `1bcf458a`
(`git merge --no-ff 1bcf458a`).  No push, no merge to main, no default product
or Emender/Tier-2/Architecture-B changes.  The merge commit is the single
integration commit on the branch.

## Conflict resolution

* `docs/build-parallelism-plan.md`: preserved W29 item 36, added W32 item 37 and
  W34 item 38, and updated the active overnight lanes.
* `xsa/runtime/rolling/lexical_superband.hpp`: preserved both lanes.
  - W29: manifest v2 (`XSBANDM2`, boundary schema v2), state `XSBANDB2`,
    `BoundaryInput`/`apply_boundary_input`, `compute_edges`/`end_boundary`,
    `ROWGRP01` v2 carry (`ROWLEDG1` refusal), `key_lo`/`key_hi`, m1/m4/m7/m10/
    m11/m12/m13 stitch support and continued-run checks.
  - W32: W30 `shape_radix_directory` optional selector path (`dir_path`,
    `boundary_probe`), `scan_manifest_dir`/`probe_first_excluded`, directory
    stats, no-directory fallback, sparse local rank pages/`for_heads`/`is_head`/
    `after_head` using `head_ranks` (no global `head_bits`), multi-band
    target/emit-slots support.
  - Combined API: one canonical constructor
    `SuperbandView(raw, cols, key_lo, key_hi, guard, scratch, incoming,
    require_incoming, build_maps, dir_path, boundary_probe)` plus the existing
    prefix convenience overload with `scratch, dir_path, boundary_probe`.
    Directory selection now populates every W29 manifest/edge/carry field
    exactly: directory census supplies left/right excluded counts and unvisited
    boundary buckets, while selected/probed descriptor groups populate
    first/last included/excluded keys, types/offsets, groups and edge
    predictions.  Sequential `scan_manifest` remains the exact fallback.
* `xsa/runtime/rolling/shape_radix_directory.hpp`: `SelectStats`/`Selector`
  extended with exact left/right excluded split, last-left-excluded tracking
  and first-excluded group tracking; candidate buckets are counted per shape
  and unvisited buckets from the directory census.
* `xsa/tests/lexical_superband_lab.cpp`: combined manifest/view-oracle/
  emit-local flags (`--key-lo`, `--prev-state`, `--carry-in`, `--dir`,
  `--target`, `--emit-slots`, `--probe`, state-out) and output fields; kept
  W29 `check-manifest`/`carry-check` and W32 `select`/`multi-select`; runtime
  gate requires `PFP_SHAPE_RADIX_DIRECTORY=1` when compiled in.
* `xsa/tests/lexical_superband_multiband_gate.py`: W28 receipt parity now
  projects the merged W29 v2 manifest onto the stored W28 v1 schema; scratch
  instrumentation is excluded from exact manifest parity.  W32 row/group/carry
  pins are unchanged (`fe8f55f1…` 100 MB, `e4bd9c72…` 1 GB).
* `xsa/tests/shape_radix_directory_gate.py`: allowed the new private combined
  gate in the private-header reference scan.
* `lean/lakefile.lean` + `lean/LexicalSuperbandMultiband.lean`: merged cleanly;
  W29 `LexicalSuperband.lean` additions retained.

## Combined gate proof (100 MB)

`xsa/tests/lexical_superband_w32_w29_integration_gate.py` tests two adjacent
pairs: `[empty,09) + [09,0910)` (fresh boundary) and
`[empty,0a10) + [0a10,0a20)` (continued open run, directory selector falls
through to exact stream scan).

For each pair:
* directory and sequential-scan prefix/middle manifests, states and states
  bytes are identical (after excluding runtime scratch instrumentation);
* middle selector left/right excluded split, descriptor/row totals and
  observed first-excluded key match the manifest boundary; probed unvisited
  boundary buckets (`last_excluded_left`, `first_excluded`) are exact;
* default, scan-fallback, paged/parallel/lookahead (target 4096) local emits
  are byte-identical and equal the global View/Route/Emit oracle prefix slices;
* W29 carry-check passes for carry-in and carry-out through directory state;
  end_boundary is `fresh` (pair1) / `continue` (pair2);
* production writer m1/m4/m7/m10/m11/m12/m13 stitch to the combined oracle
  group; m13 repairs 7 / 77; carry fields and chi fragment concatenation match;
* sparse local base pages equal selected type count (11,175 / 4,656) and are
  far below the global occurrence universe; multi-band paged emits produce
  11 / 2 bands with publish/construction/parallel/lookahead lines;
* no forbidden row/sideband/transport/runs spool is created.

## Validation

See `supporting/validation-summary.txt` for exact commands and pass lines.
Summary:

| check | result |
| --- | --- |
| default `cargo build --release --locked -p xsa` | pass |
| `cargo test --release --locked -p xsa receipt_tests` | 2 passed |
| `lake build LexicalSuperband LexicalSuperbandMultiband ShapeRadixDirectory` | pass |
| W28 gate 100 MB | pass (`fe8f55f1…` implicit via group/tail) |
| W29 middle gate 100 MB | pass (pairs 2, refusals 21, stitch exact) |
| W29 middle gate 1 GB (`--no-view-oracle --no-paged`) | pass (pairs 2, refusals 21) |
| W30 directory gate synthetic | pass (44 checks) |
| W30 directory gate 100 MB | pass (battery 10, exact pairs) |
| W32 multi-band gate 100 MB | pass (`fe8f55f1…`, 25 bands) |
| W32 multi-band gate 1 GB | pass (`e4bd9c72…`, 330 bands) |
| W34 combined W29+W32 integration gate 100 MB | pass (pairs 2, stitch exact) |
| stitch selftest | pass (`cases=5`, corrupt refused) |

Supporting summaries are under `supporting/`; combined gate logs, commands,
manifests and `source.sha256` are at the root of this receipt.

## Limits / remaining work

* No default/100 GB/Pile activation; all new paths remain private compile and
  runtime gated.
* W30 directory selector still streams broad partitions or >max(k/16,1024)
  dispatch entries (pair2 100 MB exercises this exact `stream_scan` fallback).
* W32's per-slice occurrence-rank metadata is rebuilt per `SuperbandView`; no
  cross-slice persistent occurrence-rank cache yet.
* No full-corpus multi-superband container assembly/carry policy beyond the
  two-slice gates here.
