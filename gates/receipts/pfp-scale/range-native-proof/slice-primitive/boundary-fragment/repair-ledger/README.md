# W19: bounded repair-history/carry ledger prototype (K/Pile scaling)

Base: main `447803d8`. Isolated worktree only; no push/merge. No
Emender/Tier-2/Architecture-B edits. Default build/runtime path, canonical
pins, journal v4, chi-only writer, tail-v2 contract and chi-only group log are
unchanged. The prototype is behind an explicit private gate:

```
compile: XSA_BUILD_REPAIR_LEDGER=1
runtime: PFP_REPAIR_LEDGER=memory   # in-memory ledger, default carry bytes
         PFP_REPAIR_LEDGER=compact  # in-memory ledger + private ROWLEDG1 v1 carries
```

`PFP_REPAIR_LEDGER=0`/unset is the default. A default binary with a gate value
refuses by name (`requires a binary built with XSA_BUILD_REPAIR_LEDGER=1`).

## 1. Problem and scope

`LocalWireComposer::step` appended each range's m13 repairs into `all_fixes`,
copied the whole prefix into every `GroupCarry`, and the helper then wrote
three cumulative copies per range (`carries/full.g`,
`full/range.g/chi-carry`, `full/range.g/writer-carry`). Each file is
`16,552 + 32*fixes` bytes, so disk cost grows quadratically with range count:
at 1 GB there are 20,895 repairs across 142 ranges and 144,014,896 carry bytes;
at 100 GB / 512 ranges the stocktake measured ~690 MB of carries and observed
up to 88,612 repairs in the largest carry; at 6,656/65k ranges the same shape
is hundreds of GB / tens of TB.

W19 implements one append-only `RepairLedger` with per-range prefix endpoints
(`offset`, `count`, FNV-1a chain `digest`) in `xsa/runtime/bit6/repair_ledger.hpp`.
The default path is byte-for-byte unchanged. The gated prototype has two
levels:

- **`memory`**: the helper keeps one ledger and never stores full prefix
  copies in `full_carries`. Legacy `ROWGRP01 v2` carry bytes are materialized
  one at a time from the ledger when saving, so every artifact and every carry
  is byte-identical to default. This removes the quadratic in-memory copies and
  proves the ledger reproduces the default history exactly.
- **`compact`**: in addition, carries are serialized in a new private vector,
  `ROWLEDG1 v1` (magic `0x314744454c574f52`, header 24 u64 words, 8*256 state
  arrays, then `4*local` fix words). The 19 scalar state fields and the 8
  state arrays are the same values as `ROWGRP01 v2`; only the repair storage
  changes: a bounded local repair slice `[offset,count)` plus the cumulative
  prefix count and digest. No cumulative prefix copy appears in any carry.

## 2. Why historical sample repairs are omitted only under the private gate

`sample_group[c]` and the run directories' sampling state (`occ`, `cum`,
`lastSample`, `lastSampleOcc`, `idx_row`) are restored exactly from the carry
state in both formats. `fixes` is **output history for the legacy m13 member
patcher**, not sweep/run/sample/seam state: `SweepImpl` does not read it, the
chi witness sweep does not read it, and the private chi-only writer emits no
m13/m12/m11/m1 member at all. The only consumers that read `carries.back().fixes`
are the legacy `xsa_finish --assemble` path and the `--scanners` range finish;
both now refuse `ROWLEDG1` carries by name (`compact repair-ledger carry
ROWLEDG1 omits historical m13 repairs ...`). The full non-chi-only row writer
also refuses a compact carry. Thus historical repairs are omitted only in the
private chi-only path, under an explicit gate, with all state preserved and
all final container bytes exact. `writer-carry` under compact mode reports only
its own child-local repairs plus a chained cursor (the child is not the
authoritative helper ledger owner; its state fields are exact and its repairs
are consumed by no chi-only path).

## 3. Guard semantics

The existing 1,048,576 cumulative repair cap is preserved as a named refusal,
not silent truncation. `RepairLedger::append` and `GroupCarry::load`/
`pack_ledger` check cumulative prefix count and local slice count against
`1,048,576`, naming the offending count and required cap. With compact storage
the on-disk size no longer depends on the cumulative count (`16,576 + 32*local`
bytes per carry, local bounded by one range's 256 symbols), but the semantic
cap remains: a projected Pile K=65k history (~9.56M repairs at the 1 GB
density) will refuse by name until an explicit measured cap policy is approved.
That policy decision is deliberately left outside this lane.

Memory/disk are bounded: one ledger in memory is `O(total repairs + ranges)`
(entries 32 B, prefix endpoints 24 B), each compact carry is `O(local repairs)`,
and no corpus-proportional state, on-disk ledger file, journal schema field, or
new serial merge tail was added. Journal v4, tail-v2, chi-only and the
chi-only group log are unchanged.

## 4. Exactness and parity

All runs use the real fixtures:

- 100 MB raw/map `real-v10-map100`: pin
  `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`,
  91,598,584 B, 16 ranges.
- 1 GB raw/map `rolling-build-1g`: pin
  `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`,
  846,903,896 B, 142 ranges.
- 100 MB repair-heavy geometry g64 w64 L64: same 100 MB pin, 64 ranges.

| Scale | mode | pin | final bytes | journal v4 / chi-only / tail-v2 | carry format |
|---|---|---|---:|---|---|
| 100 MB | default (g16, gates off) | `ee8d83b1...` | 91,598,584 | intact | `ROWGRP01 v2` |
| 100 MB | `memory` | `ee8d83b1...` | 91,598,584 | intact | `ROWGRP01 v2` (byte-identical) |
| 100 MB | `compact` | `ee8d83b1...` | 91,598,584 | intact | `ROWLEDG1 v1` |
| 100 MB | default binary (no compile gate) | `ee8d83b1...` | 91,598,584 | intact | `ROWGRP01 v2` |
| 100 MB | `compact` g64 | `ee8d83b1...` | 91,598,584 | intact | `ROWLEDG1 v1` |
| 1 GB | default (g142, gates off) | `5aa10bac...` | 846,903,896 | intact | `ROWGRP01 v2` |
| 1 GB | `memory` | `5aa10bac...` | 846,903,896 | intact | `ROWGRP01 v2` (byte-identical) |
| 1 GB | `compact` | `5aa10bac...` | 846,903,896 | intact | `ROWLEDG1 v1` |

Parity evidence (`tests/gate-100m.log`, `tests/gate-1g.log`):

- **memory vs default**: every artifact and carry is byte-identical
  (100 MB: 130/130 artifacts+carries; 1 GB: 1,138/1,138). Default binary vs gated
  binary with gates off: 130/130 byte-identical at 100 MB
  (`tests/default-binary-parity.log`).
- **compact vs default**: `index`, `trailer`, all `fragments/frag.G`, all
  `full/range.G/chi`, all `full/range.G/tail`, all `wires/local.G`,
  `carries/carry.G` are byte-identical. For every helper `full.G` and
  `chi-carry`, compact scalar and array state fields equal default exactly,
  the local repair slice equals `default_fixes[offset:count]`, and the stored
  digest equals an independent Python FNV-1a of `default_fixes[:count]`
  (32/32 prefixes at 100 MB, 284/284 at 1 GB). For every `writer-carry` the
  scalar and array state fields equal default exactly.
- `REPAIR_LEDGER` log fields (`ranges`, `repairs`, `max_local`, `max_prefix`,
  `prefix_sum`, `ledger_bytes`, `local_slice_bytes`, `naive_prefix_bytes`,
  `digest`) match between `memory` and `compact` at both scales; default/off
  emits no line.

## 5. Measured repairs, carry bytes, CPU/wall/RSS

Shared host, indicative only (load varied between runs); deterministic artifact
and byte counts are the primary result. Wall/user/sys/RSS are `/usr/bin/time
-v` for the whole `xsa build` invocation. `helper_session_wall_s` and
`group_hash_bytes` are from the coordinator log.

| Scale/geometry | mode | wall s | user s | sys s | max RSS KiB | helper wall s | group-hash bytes | repairs | max local | ledger bytes | naive prefix bytes |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 MB g16 w16 L16 | default | 20.07 | 231.33 | 8.68 | 2,988,072 | 17.10 | 338,851,356 | - | - | - | - |
| 100 MB g16 w16 L16 | memory | 20.93 | 232.42 | 8.77 | 2,984,440 | 17.96 | 338,851,356 | 2,378 | 164 | 76,480 | 611,264 |
| 100 MB g16 w16 L16 | compact | 20.18 | 230.31 | 8.19 | 3,016,896 | 17.25 | 338,387,452 | 2,378 | 164 | 76,480 | 611,264 |
| 100 MB g64 w64 L64 | compact | 10.24 | 254.74 | 21.79 | 4,193,628 | 7.60 | 339,616,132 | 9,065 | 176 | 291,616 | 9,453,536 |
| 1 GB g142 w64 L64 | default | 106.18 | 3,744.87 | 209.75 | 40,027,176 | 85.10 | 3,226,866,476 | - | - | - | - |
| 1 GB g142 w64 L64 | memory | 100.14 | 3,449.57 | 219.91 | 39,943,708 | 78.80 | 3,226,866,476 | 20,895 | 171 | 672,048 | 46,099,296 |
| 1 GB g142 w64 L64 | compact | 97.62 | 3,390.63 | 221.83 | 39,935,560 | 77.19 | 3,182,102,588 | 20,895 | 171 | 672,048 | 46,099,296 |

Carry bytes and tree totals:

| Scale | default full/chi/writer (B) | default total | compact full/chi/writer (B) | compact total | saved | ratio | default tree | compact tree |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 MB g16 | 800,000 / 800,000 / 876,192 | 2,476,192 | 336,096 / 336,096 / 341,408 | 1,013,600 | 1,462,592 | 2.443x | 446,631,083 | 445,167,867 |
| 100 MB g64 | - | - | 1,345,312 / 1,345,312 / 1,351,072 | 4,041,696 | - | - | - | 461,941,731 |
| 1 GB g142 | 47,781,040 / 47,781,040 / 48,452,816 | 144,014,896 | 3,017,152 / 3,017,152 / 3,025,568 | 9,059,872 | 134,955,024 | 15.896x | 4,277,988,559 | 4,143,033,262 |

The helper's in-memory ledger at 1 GB is 672,048 B versus 46,099,296 B of
cumulative prefix fix bytes for one variant (68.6x), and the on-disk carry total
drops 15.9x while all final artifacts stay byte-identical. Small-scale CPU/wall
differences are within host noise; compact mode does not add a serial merge
tail (fold/assembly timings are unchanged within noise).

## 6. Synthetic >1M repair-heavy fixture and Pile projection

`xsa/tests/repair_ledger_test.cpp` exercises the ledger directly:

```
REPAIR_LEDGER_TEST_PASS ranges=8192 repairs=1048576 local=128
ledger_bytes=33751040 local_slice_bytes=33554432
naive_prefix_bytes=137455730688 digest=248f89474b1d0383
over_cap_refusal=1 bounded_ratio=4072.6
```

It verifies exact prefix offset/count/digest chaining, digest independence from
range split, the 1,048,576 cap, and refusal of the next append naming
`1048577` and `required cap 1048576` without mutating the ledger. It also
checks an oversized single local slice refuses without mutation.

Extrapolation from the measured 1 GB density (147.15 local repairs/range,
171 max local/range; 16,552 B legacy / 16,576 B compact base; 32 B/fix; three
carry variants; **not a run**):

| Ranges | projected repairs | default carry bytes all 3 variants | compact carry bytes all 3 variants | in-memory ledger bytes |
|---:|---:|---:|---:|---:|
| 512 | 75,340 | 1.87 GB | 0.033 GB | 2.42 MB |
| 6,656 | 979,416 | 313.2 GB | 0.425 GB | 31.5 MB |
| 65,000 | 9,564,613 | 29.8 TB | 4.15 GB | 307.6 MB |

At average density the cumulative prefix cap is reached at ~7,127 ranges
(~6,133 at max local 171/range), so 6,656 ranges is near the guard boundary
and Pile K=65k exceeds it. Compact carries would fit disk/RAM by orders of
magnitude; the remaining blocker is an explicit cap policy larger than
1,048,576 (or proof that the cap need not apply to omitted history).

## 7. Refusals and resume

`tests/gate-100m.log` / `tests/gate-1g.log` include 8 direct loader/isolation
refusals:

- compact version 2 refused: `row-range repair-ledger carry is version 2, this
  writer reads version 1`;
- unknown magic refused naming both `ROWGRP01 v2` and `ROWLEDG1 v1`;
- compact prefix `1048577` refused: `required cap is 1048576`;
- compact local slice `1048577` refused: `required cap is 1048576`;
- inconsistent prefix slice refused: `prefix slice [3,4) does not match 0 local
  repairs`;
- trailing bytes refused;
- legacy `ROWGRP01 v2` passed to a compact chi-only child refused:
  `PFP_REPAIR_LEDGER=compact requires a compact repair-ledger carry-in, got
  ROWGRP01 v2`;
- default binary reading `ROWLEDG1` refused: `requires
  XSA_BUILD_REPAIR_LEDGER=1`.

Compact work-tree resume/corruption suite (`tests/resume.log`,
`tests/resume-summary.json`): 40/40 refusals on plan, Wires local/carry/full
carry, group fragment/chi/tail, journal v1-v3/truncation/writer-mode/tail,
group log, trailer and index; validated resume printed
`RANGE_FRAG_ADOPT index` and rewrote nothing (`tests/resume-validated.stdout`).
Default binary with `PFP_REPAIR_LEDGER=compact` fails closed by name
(`tests/default-binary-gate-refusal.log`).

## 8. Lean invariant

`lean/RepairLedger.lean` (registered as `lean_lib RepairLedger`) proves core
prefix properties: append slice `[offset,count)` equals the local repair
length, offsets never exceed counts, the endpoint stays inside the append-only
entries, counts are monotone, new entries are `old ++ local` (no second copy),
and one endpoint is recorded per append. Core Lean only: no Mathlib, `sorry`,
or new axioms (`tests/lean-axioms.log`; `propext`, `Classical.choice`,
`Quot.sound` only).

## 9. Changed files

- `xsa/runtime/bit6/repair_ledger.hpp` (new): `RepairLedger`, prefix endpoints
  and FNV-1a chain, mode parser, explicit cap/refusals, `ROWLEDG1` constants.
- `xsa/runtime/bit6/stream_finish.hpp`: compact carry pack/unpack with explicit
  magic/version and named cap/slice/unknown-magic refusals; `pack()` refuses a
  pending unmaterialized Memory-mode prefix; `Blocks::restore` omits compact
  historical fixes; chi-only writer emits compact `writer-carry` with bounded
  local slice and chained cursor; compact carry refused by full row writer.
- `xsa/runtime/pfp/range_fragment.cpp`: `LocalWireComposer` and both
  `integrate` carry paths use the append-only ledger under the gate; Memory
  mode materializes legacy bytes on save; compact carries are written through
  the helper/chi writer; compact/legacy carry modes fail closed on mismatch;
  `REPAIR_LEDGER` counters; legacy assembler/`--scanners` refuse compact
  carries.
- `xsa/runtime/bit6/xsa_finish.cpp`, `xsa/runtime/bit6/range_finish.hpp`:
  named refusal of compact carries in legacy m13-consuming paths.
- `xsa/build_tools.py`, `xsa/build.rs`: `XSA_BUILD_REPAIR_LEDGER` compile gate
  and cargo rerun key.
- `xsa/tests/repair_ledger_test.cpp`: unit/prefix/synthetic >1M/over-cap test.
- `xsa/tests/repair_ledger_gate.py`: parity, journal, loader-refusal gate.
- `lean/RepairLedger.lean`, `lean/lakefile.lean`.
- this receipt.

## 10. Remaining gaps / next wiring

1. **Cap policy at Pile**: cumulative cap 1,048,576 is preserved and now a
   semantic guard; at measured density K>=~7.1k, and at Pile K=65k ~9.56M,
   compact loads will refuse by name until an explicit measured cap is approved.
2. **Compact writer-carry local repairs** are the child's own report, not the
   helper ledger total (last range: 100 MB writer count 2,381 vs helper 2,378;
   1 GB writer count 20,961 vs helper 20,895). State fields match default
   exactly and no chi-only consumer reads writer-carry fixes. If a future
   consumer needs exact writer-carry history, alias it to the helper ledger
   cursor.
3. **Combined gates**: `ONE_EXPANSION_PROTOTYPE=1` /
   `PFP_COMPRESSED_CHI_CHUNKS=1` were not built together with the repair-ledger
   gate in this lane; interaction points are guarded but unmeasured.
4. **No on-disk ledger file** was added; memory mode reconstructs legacy bytes
   from the in-memory ledger. If resume needs lossless compact history outside
   the chi-only path, add a versioned immutable ledger object and journal it.
5. **Measured only at 100 MB/1 GB** on a shared host; Pile projection is an
   extrapolation from 1 GB density, not a 100 GB/Pile run.
