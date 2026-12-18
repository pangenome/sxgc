# W36: compact chi-only repair-history cumulative cap policy (W19 follow-up)

Base: main `fb47f296`. Isolated worktree only; no push/merge. No
Emender/Tier-2/Architecture-B edits. The default build/runtime path, canonical
pins, journal v4, chi-only writer, tail-v2 contract, chi-only group log and
`ROWGRP01 v2` carries are unchanged. This lane resolves the W19 remaining
blocker (Pile-scale cumulative repair histories above 1,048,576) as an explicit,
versioned policy under the existing private repair-ledger gate:

```
compile: XSA_BUILD_REPAIR_LEDGER=1
runtime: PFP_REPAIR_LEDGER=memory   # legacy cap, legacy bytes materialized
         PFP_REPAIR_LEDGER=compact  # ROWLEDG1 v1/v2 compact carries
```

## 1. Problem

W19 showed compact `ROWLEDG1 v1` carries omit historical m13 repairs (only a
bounded local slice plus prefix offset/count/digest are stored; chi-only
consumers never read historical repairs), but `RepairLedger::append` and
`GroupCarry` load/pack still enforced the legacy 1,048,576 cumulative prefix
cap.  W23/W26/W31 measured M5 100 GB max prefix repairs **88,612**; linear Pile
(1.31 TB, 13.0791x 100 GB input) is **~1,158,965** repairs, and the W19 K=65k
projection is **9,564,613** repairs.  Both exceed 1,048,576 and would refuse
by name at Pile scale.

## 2. Versioned policy and proof

`ROWLEDG1` now versions the cumulative-cap policy explicitly:

| Carry / version | cumulative prefix cap | local slice cap | status |
|---|---:|---:|---|
| `ROWGRP01 v2` (default) | 1,048,576 | 1,048,576 | unchanged |
| `ROWLEDG1 v1` | 1,048,576 | 1,048,576 | unchanged semantics; still read; emitted while prefix count <= 1,048,576 |
| `ROWLEDG1 v2` | **4,294,967,296** (`1<<32`) | 1,048,576 | new explicit compact chi-only cumulative policy |

Writer rule: a compact carry is emitted as `ROWLEDG1 v1` while
`repair_prefix_count <= 1,048,576`, and as `ROWLEDG1 v2` above that.  Reader
accepts v1 under the legacy policy and v2 under the compact policy; any other
version refuses naming the supported versions.  An old W19 v1-only reader
refuses a v2 carry by name (`is version 2, this writer reads version 1`); a
default (no compile-gate) writer refuses `ROWLEDG1` v1/v2 by name.  At measured
100 MB/1 GB (max prefix 2,378 / 20,895) carries remain v1 and are byte-identical
to W19.

Why v2 cumulative histories are safe:

1. **Carry body is bounded by local, not cumulative.** A compact carry is
   24 header words + 2,048 state-array words + `4*local` fix words:
   `16,576 + 32*local` bytes.  `load` allocates and reads `O(local)` after
   checking the cumulative cursor and local slice against policy, so a 9.56M
   cursor costs no more than a 1K cursor.
2. **Historical repairs are never consumed on compact paths.** `Blocks::restore`
   clears `fixes` for compact carries; the chi-only writer emits no m13/m12/m11
   member; legacy `--assemble`, `--scanners` range finish and the full row
   writer refuse `ROWLEDG1` by name.  Only the bounded local slice (one range's
   repairs) and the u64 cursor/digest travel.
3. **Local slice guard retained.** `local <= 1,048,576` is enforced in
   `RepairLedger::append` and in compact carry load/unpack/pack under both
   v1 and v2 (v2 gate case below).
4. **Explicit maximum and overflow refusal.** `repair_ledger_checked_prefix_count`
   refuses u64 cursor overflow and counts above the policy maximum by name
   before mutating the ledger or serializing a carry; the chi-only child uses
   the same helper when extending the cursor.
5. **Memory mode stays legacy-capped.** Memory mode materializes cumulative
   `ROWGRP01 v2` carries, so its ledger uses the legacy 1,048,576 policy; a
   >1M cumulative history cannot become a legacy carry silently.
6. **Declared maximum.** `4,294,967,296` is 449.05x the 9,564,613 K=65k
   projection (headroom 4,285,402,683).  In practice in-memory ledger storage
   (32 B/repair, 306.3 MB at K=65k) binds earlier; the declared maximum is an
   explicit refusal boundary, not a claim that 4B entries fit in RAM.
7. **Pile-scale append is linear.** `RepairLedger::append` now reserves
   geometric capacity instead of exact-size reserve on every append, so 65,000
   appends (9,564,613 repairs) complete in ~1 s in the unit test rather than
   quadratic copying.  Artifacts/state are unaffected.

## 3. Exactness and parity

Real fixtures and pins (unchanged):

- 100 MB `real-v10-map100`, pin `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`,
  91,598,584 B, 16 ranges.
- 1 GB `rolling-build-1g`, pin `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`,
  846,903,896 B, 142 ranges.
- 100 MB g64 w64 L64 repair-heavy geometry, same 100 MB pin, 64 ranges.

| Scale | mode | pin | final bytes | journal v4 / chi-only / tail-v2 | carry format |
|---|---|---|---:|---|---|
| 100 MB | default gated (gates off) | `ee8d83b1...` | 91,598,584 | intact | `ROWGRP01 v2` |
| 100 MB | `memory` | `ee8d83b1...` | 91,598,584 | intact | `ROWGRP01 v2` byte-identical |
| 100 MB | `compact` | `ee8d83b1...` | 91,598,584 | intact | `ROWLEDG1 v1` byte-identical to W19 |
| 100 MB | default binary | `ee8d83b1...` | 91,598,584 | intact | `ROWGRP01 v2` |
| 100 MB | `compact` g64 | `ee8d83b1...` | 91,598,584 | intact | `ROWLEDG1 v1` |
| 1 GB | default (g142) | `5aa10bac...` | 846,903,896 | intact | `ROWGRP01 v2` |
| 1 GB | `memory` | `5aa10bac...` | 846,903,896 | intact | `ROWGRP01 v2` byte-identical |
| 1 GB | `compact` | `5aa10bac...` | 846,903,896 | intact | `ROWLEDG1 v1` byte-identical to W19 |

Evidence (`tests/parity.log`, `tests/gate-100m.log`, `tests/gate-1g.log`):

- **memory vs default:** 100 MB 146/146 and 1 GB 1,280/1,280 non-stderr
  artifacts+carries byte-identical; pins exact. Default binary vs gated off:
  146/146 byte-identical at 100 MB.
- **compact vs default:** all non-carry artifacts byte-identical (100 MB 34/34,
  1 GB 286/286: `index`, `trailer`, all `fragments`, `chi`, `tail`, `wires`);
  compact carry state scalar/array fields equal default exactly, local slice
  equals `default_fixes[offset:count]`, and stored digest equals independent
  Python FNV-1a of `default_fixes[:count]` (32/32 prefixes at 100 MB, 284/284 at
  1 GB).
- **compact vs W19:** all carry-tree files are byte-identical on 100 MB (112
  files) and 1 GB (994 files); below the legacy cap the writer still emits v1.
- `REPAIR_LEDGER` log lines now include `policy=` and `prefix_cap=`; the ledger
  counters/digest match between memory and compact at both scales
  (`tests/repair-ledger-lines.log`).

## 4. Synthetic cap tests, overflow, corruption and Pile cursor

`xsa/tests/repair_ledger_test.cpp` (`tests/unit.log`, wall 1.05 s, user 0.47 s,
sys 0.57 s, max RSS 658,300 KiB):

- legacy 8,192 ranges * 128 = 1,048,576 repairs: ledger 33,751,040 B vs
  137,455,730,688 B naive prefix (4,072.6x), next append refused naming
  `1048577` and `required cap 1048576`;
- compact crossing: **1,048,577** accepted with exact offset/count/digest
  extension; oversized local slice (1,048,577) still refused without mutation
  under both policies;
- compact Pile projection: 65,000 ranges, **9,564,613** repairs (55,387*147 +
  9,613*148), ledger 307,627,616 B vs 9,938,831,590,112 B naive prefix
  (32,308x), final cursor/digest exact, max local 148;
- policy maximum refusal: `4294967297` refused naming `ROWLEDG1 v2
  compact-chi-only policy maximum 4294967296`; u64 cursor overflow refused by
  name; legacy cap unchanged; unknown carry version 3 refused naming versions
  1 and 2.

`xsa/tests/repair_ledger_gate.py` (`tests/gate-100m.log`, `tests/gate-1g.log`)
adds 11 direct refusals per scale (bad version, bad magic, v1/v2 prefix cap,
v1/v2 local-slice cap, slice mismatch, trailing bytes, legacy `ROWGRP01 v2`
over-cap at 1,048,577, legacy carry under compact mode, default writer reading
`ROWLEDG1`).  A positive Pile-cursor test crafts a `ROWLEDG1 v2` carry with
prefix cursor **9,564,613** and one local repair; the chi-only writer accepts it
and emits a v2 `writer-carry` at offset 9,564,613 / count 9,564,614 with exact
extended FNV digest and state identical to a v1 control at the 1,048,576
boundary (`PILE_CURSOR` line).

Compact work-tree resume/corruption suite (`tests/resume.log`,
`tests/resume-summary.json`): 40/40 refusals on plan, Wires, carries, full
carries, group fragment/chi/tail, journal v1-v3/truncation/writer-mode/tail,
group log, trailer, index; validated resume printed `RANGE_FRAG_ADOPT index` and
rewrote nothing.  Default binary with `PFP_REPAIR_LEDGER=compact` fails closed
by name (`tests/default-binary-gate-refusal.log`).

## 5. Measured carry bytes and CPU

Shared-host `/usr/bin/time -v` for the whole `xsa build`; load varied, so wall
and CPU are indicative and deterministic artifact/byte counts are primary.

| Scale/geometry | mode | wall s | user s | sys s | max RSS KiB | repairs | max local | ledger B | naive prefix B |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 MB g16 | default gated | 17.20 | 195.97 | 7.12 | 2,992,720 | - | - | - | - |
| 100 MB g16 | memory | 16.92 | 193.38 | 6.86 | 2,989,004 | 2,378 | 164 | 76,480 | 611,264 |
| 100 MB g16 | compact | 16.99 | 196.44 | 7.08 | 3,006,472 | 2,378 | 164 | 76,480 | 611,264 |
| 100 MB g16 | default binary | 16.54 | 190.10 | 7.35 | 2,987,968 | - | - | - | - |
| 100 MB g64 | compact | 10.25 | 282.08 | 18.47 | 4,230,980 | 9,065 | 176 | 291,616 | 9,453,536 |
| 1 GB g142 | default | 102.95 | 3,414.83 | 211.42 | 39,997,016 | - | - | - | - |
| 1 GB g142 | memory | 91.55 | 2,935.50 | 200.06 | 40,047,172 | 20,895 | 171 | 672,048 | 46,099,296 |
| 1 GB g142 | compact | 87.61 | 2,866.22 | 205.70 | 39,961,952 | 20,895 | 171 | 672,048 | 46,099,296 |

Carry bytes (unchanged from W19):

| Scale | default full/chi/writer | default total | compact full/chi/writer | compact total | saved | ratio |
|---|---:|---:|---:|---:|---:|---:|
| 100 MB g16 | 800,000 / 800,000 / 876,192 | 2,476,192 | 336,096 / 336,096 / 341,408 | 1,013,600 | 1,462,592 | 2.443x |
| 100 MB g64 | - | - | 1,345,312 / 1,345,312 / 1,351,072 | 4,041,696 | - | - |
| 1 GB g142 | 47,781,040 / 47,781,040 / 48,452,816 | 144,014,896 | 3,017,152 / 3,017,152 / 3,025,568 | 9,059,872 | 134,955,024 | 15.896x |

## 6. Updated Pile capacity estimate

Explicit update in `capacity-estimate.md/.json/.tsv`; summary:

- 100 GB M5 max prefix repairs 88,612 stays <= 1,048,576, so 100 GB compact
  carries remain `ROWLEDG1 v1` (projection unchanged).
- Linear Pile 1.31 TB from M5 density = 88,612 * 13.0791 = **1,158,965**
  repairs, now <= 4,294,967,296 (previously refused as >1,048,576).
- W19 K=65k projection 9,564,613 repairs fits the declared maximum with 449x
  headroom: compact carry bytes all 3 variants **4,150,522,848 B (~4.15 GB)**,
  in-memory ledger **307,627,616 B** (measured synthetic), vs default carry
  projection ~29.8 TB.  Pile carries+logs term stays 0.0004-0.0048 TB.
- **Repair-cap blocker removed for private compact chi-only v2.** No default
  activation; Pile still blocked by fixed 6.225 TB inputs+View+postings floor,
  8.51-8.81 TB total projection/free space, full-pipeline wall (M5 100 GB 3.18x
  the one-day budget), and no 100 GB/Pile run with gates.

## 7. Lean invariant

`lean/RepairLedger.lean` adds four core-Lean theorems (12 total): compact carry
word size is independent of the cumulative prefix count
(`compact_words_independent_of_prefix`); 1,048,577 is refused by the legacy
policy and accepted by the compact policy; appending a bounded local slice
within the cumulative maximum preserves policy well-formedness
(`compact_append_well_formed`).  Core Lean only, no Mathlib, `sorry`, or new
axioms (`tests/lean-axioms.log`: only `propext`, `Classical.choice`,
`Quot.sound`).

## 8. Changed files

- `xsa/runtime/bit6/repair_ledger.hpp`: versioned policy constants
  (`ROWLEDG1 v1/v2`, declared 2^32 compact maximum), policy helpers, named
  overflow/maximum/local refusals, `RepairLedger` policy ctor/geometric reserve.
- `xsa/runtime/bit6/stream_finish.hpp`: version-aware compact carry pack/unpack/
  load; emit v1 below legacy cap and v2 above; named unknown-version and
  capacity refusals; child cursor extension via checked helper; default-binary
  `ROWLEDG1 v1/v2` refusal.
- `xsa/runtime/pfp/range_fragment.cpp`: ledger constructed with mode policy;
  `REPAIR_LEDGER` log includes `policy=` and `prefix_cap=`.
- `xsa/tests/repair_ledger_test.cpp`: legacy + compact crossing 1,048,577,
  9,564,613 synthetic Pile ledger, maximum/overflow/local refusals.
- `xsa/tests/repair_ledger_gate.py`: version-aware compact carry parser, 11
  named refusals, legacy cap check, positive 9,564,613 `ROWLEDG1 v2` cursor
  end-to-end.
- `lean/RepairLedger.lean`: compact policy invariants.
- this receipt.

## 9. Remaining decision / blockers

1. **Policy approval before default/Pile activation.** This is a private gated
   prototype; default `ROWGRP01 v2` and default runtime remain untouched.  The
   declared compact cumulative maximum (2^32) and the choice to keep `ROWLEDG1
   v2` in the private gate need an explicit product decision before activation.
2. **In-memory ledger at scale.** `RepairLedger` still retains all entries (32
   B/repair, 306 MB at the 9.56M K=65k projection).  Since compact chi-only
   carries need only bounded local slices plus cursor/digest, a follow-up could
   stop retaining historical entries in Compact mode and keep only prefixes/
   digest (reducing helper ledger memory to ~1.6 MB at 65k ranges).  Not done
   here to preserve exact W19 ledger counters/state and avoid a new memory-mode
   behavior split.
3. **No combined-gate or 100 GB/Pile run.** `ONE_EXPANSION_PROTOTYPE` and
   `PFP_COMPRESSED_CHI_CHUNKS` were not built together with the repair-ledger
   gate in this lane; 100 GB/Pile remain projections from measured 100 MB/1 GB
   and synthetic ledger runs.
4. **Compact writer-carry local repairs** remain the child's own report, not
   the helper ledger total (unchanged from W19; no chi-only consumer reads
   them).
