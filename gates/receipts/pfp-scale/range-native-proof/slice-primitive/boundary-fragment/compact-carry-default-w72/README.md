# W72 — compact carry ledger unconditional default, cumulative carry duplicates removed

Base: `main` `2421daf3d47df889db01ab72a5dfb8505586937a`
("docs: dispatch W70-W73 small-scale lanes during W69"). Isolated worktree,
one writer, no push/merge. No Emender/Tier-2/Architecture-B edits. No new
product flag, compile gate, environment switch, or alternate builder: the
single default build is the only path. No 10 GB / 100 GB run; W69 ran
concurrently and all runs were `taskset`-pinned with host load recorded.

## 1. Result

The compact `ROWLEDG1` carry/append-only ledger is now the unconditional
default of the single `xsa build` path, and the three cumulative per-range
copies are gone:

* one persistent compact per-band state: `carries/carry.<g>` (8,336 B,
  `XSBCARR1` + FNV checksum);
* one append-only in-memory `RepairLedger` in the range helper
  (`REPAIR_LEDGER where=wires mode=compact policy=compact-chi-only
  prefix_cap=4294967296 ...`);
* **no** `carries/full.<g>`, **no** `full/range.<g>/chi-carry`, **no**
  `full/range.<g>/writer-carry`. The child carry-in / writer-carry are
  transient files under `full/range.<g>/scratch/` and are unlinked as soon
  as the chi-only writer finishes (the scratch directories are empty at
  completion);
* the run/assembly stage reads the compact per-band carry and rebuilds the
  exact `GroupCarry` state + ledger for a missing range from the frozen plan
  and local Wires scans, checking it equals the compact carry on disk.

All cumulative carry bytes are eliminated while pins, members, trailer, chi,
journal v4 / chi-only / tail-v2 / chi-only group log / no-spool contracts and
the refusal/resume checks remain exact.

## 2. Measured carry bytes eliminated (100 MB / 1 GB)

`metrics/carries.tsv`; all bytes decimal:

| scale | groups | baseline carry.* | baseline full.* | chi-carry | writer-carry | baseline total | W72 carry.* | W72 duplicates | eliminated | ratio |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 MB g16 | 16 | 133,376 | 800,224 | 800,224 | 876,480 | 2,610,304 | 133,376 | 0 | **2,476,928** | 19.571x |
| 100 MB g128 | 128 | 1,067,008 | 35,989,088 | 35,989,088 | 36,513,952 | 109,559,136 | 1,067,008 | 0 | **108,492,128** | 102.679x |
| 1 GB g142 | 142 | 1,183,712 | 52,073,296 | 52,073,296 | 52,778,544 | 158,108,848 | 1,183,712 | 0 | **156,925,136** | 133.570x |

Every baseline `carries/carry.<g>` (8,336 B) is byte-identical in W72, and every
non-carry artifact (`fragments/frag.*`, `full/range.*/chi`, `tail`,
`wires/local.*`, `trailer`, `index`) is byte-identical between baseline and
W72 (`repair-ledger-gate-*.log`).

### W47/W53 100 GB projection (not a run)

`metrics/projection.tsv` uses the W53 section 4.3 measured W47 100 GB
components (512 bands): `full.g` 744,596,256 + `chi-carry` 744,596,256 +
`writer-carry` 747,437,440 = **2,236,629,952 B** of duplicate carries removed
(**29,253,106,805 B / 29.25 GB** at Pile ×13.0791). The retained compact
`carry.g` is 4,268,032 B at W47's 512-band 100 GB geometry; at W53's 2,501-band
target geometry the one 8,336 B/band state is **20,848,336 B (0.021 GB)** at
100 GB / **272,570,528 B (0.273 GB)** at Pile — below W53's 159,679,231 B
(0.160 GB) / 2,087,641,538 B (2.088 GB) three-compact-carry target ledger.
W53's net 2,081,218,753 B / 27,221,287,285 B saving is exceeded because W72
keeps no compact `full`/`chi`/`writer` copies at all.

## 3. Exact pins, contracts and gates

| scale | fixture / geometry | pin / bytes | journal / writer | result |
|---|---|---|---|---|
| 100 MB | real 100 MB, 16 bands | `ee8d83b1…0a9c` / 91,598,584 | v4 / chi-only / tail-v2 | exact, 38/38 resume refusals, validated resume; duplicate carries absent; scratch clean |
| 100 MB | real 100 MB, 128 bands | `ee8d83b1…0a9c` / 91,598,584 | “ | exact, 38/38 resume refusals, validated resume; duplicate carries absent; scratch clean |
| 1 GB | rolling-build-1g, 142 bands | `5aa10bac…ee8b` / 846,903,896 | “ | exact, 38/38 resume refusals, validated resume; duplicate carries absent; scratch clean |

* `range_fragment.py` 100 MB g16/g128 and 1 GB g142: all PASS; the 38 resume
  refusals (the historical 40 included two `full.<g>` corruption checks; that
  file no longer exists, so its absence is asserted instead) cover
  plan/Wires/carries/ranges/fragments/chi/tail contract/journal
  writer-mode/tail-contract/groups-log/trailer/index/journal truncation &
  v1/v2/v3/group-log corruption; validated resume adopts the index and
  rewrites nothing. No `rows.*`, `sideband.*`, `*.transport`, `*.runs`,
  `full/range.*/group` or scratch file appears.
* `repair_ledger_gate.py` at 100 MB g16, 100 MB g128 and 1 GB g142:
  `REPAIR_LEDGER_GATE_PASS` for each; baseline artifacts vs W72 byte parity;
  `carries/full.*`, `chi-carry`, `writer-carry` absent; per-band carry
  size/checksum checked; 12 named refusals + positive 9,564,613-repair
  `ROWLEDG1 v2` Pile cursor.
* `repair_ledger_test.cpp`: `REPAIR_LEDGER_TEST_PASS` (legacy 1,048,576 cap,
  compact crossing 1,048,577, 9,564,613 Pile synthetic ledger, maximum /
  overflow / local-slice refusals, default-mode and stale-env refusals).
* `default_fast_stack_guard.py`: `DEFAULT_FAST_STACK_GUARD_PASS`, including
  `compact_repair_ledger=1` and no `XSA_BUILD_REPAIR_LEDGER` opt-in.
* Forced job-pipeline exercise on 100 MB (cap/grant 256 MiB makes every range
  oversize): `SINGLE_ORDER_PHASE_W62_GATE_PASS` with
  `RANGE_FRAG_JOB_PIPELINE ... job_pipeline=1` and the same exact pin; proves
  the compact ledger is compatible with the single-order job pipeline (the
  old `ledger_mode == Off` fallback was removed).
* Missing-group resume replay: after removing range 15 from `groups.ndjson`
  and the journal group commit, resume rebuilt the exact range-15
  `fragment`/`chi`/`tail`, retained the identical trailer, and adopted the
  exact index (`logs/replay-missing-group.log`); the on-disk
  `carries/carry.15` was checked equal to the ledger/Wires replay.

## 4. Repair cap / semantic policy (explicit, not silent)

The default policy is W36's explicit `ROWLEDG1 v2 compact-chi-only` policy:

| carry | cumulative prefix cap | local slice cap | behavior |
|---|---:|---:|---|
| `ROWGRP01 v2` (legacy) | 1,048,576 | 1,048,576 | still read by `GroupCarry::load`; unchanged cap refusal |
| `ROWLEDG1 v1` | 1,048,576 | 1,048,576 | emitted while prefix count ≤ 1,048,576 |
| `ROWLEDG1 v2` | 4,294,967,296 (`1<<32`) | 1,048,576 | emitted above the legacy cap; explicit W36 policy |

`RepairLedger::append` / cursor extension refuse u64 overflow, the 2^32
maximum, and local slices > 1,048,576 by name. `chi-only` writers require a
compact `ROWLEDG1` carry-in and refuse `ROWGRP01 v2` by name; the legacy full
row writer and `--assemble` / `--scanners` paths refuse compact `ROWLEDG1`
by name because historical m13 repairs are intentionally omitted. Stale
`PFP_REPAIR_LEDGER=0/1/memory/off/...` values are refused by name as retired
(the compact ledger is unconditional). **The legacy 1,048,576 cumulative cap
remains an open semantic Pile blocker for any non-chi-only consumer**; the
chi-only default path uses the explicit 2^32 policy and never silently
changes the legacy cap. The in-memory ledger still retains repair entries
(32 B/entry; 307.6 MB at the 65k-range 9.56M-repair projection), and a
missing-group resume rebuilds exact state with an extra local Wires scan
(not hit by validated resume).

## 5. Wall / CPU / RSS (contended host; load recorded)

`metrics/timing.tsv`; `/usr/bin/time -v` covers the whole `range_fragment.py`
process (fresh + resume/refusals), while `helper_*` is the helper session
`RANGE_NATIVE_SELF`. W69 (and other lanes W70/W71/W73) were running; CPU
load was 14–16 at the 100 MB baseline, 94–138 at the W72 100 MB runs, 104–112
at the 1 GB baseline and 122–182 at the 1 GB W72 run. Wall/user timings mix
the change with host load and are indicative; deterministic carry/artifact
bytes are the primary result.

| scale | arm | wall s | user s | sys s | max RSS KiB | load before → after | helper wall s | helper max RSS KiB |
|---|---|---:|---:|---:|---:|---|---:|---:|
| 100 MB g16 | baseline | 27.82 | 213.49 | 11.26 | 3,194,120 | 13.82 → 15.66 | 15.56 | 3,194,120 |
| 100 MB g16 | W72 | 34.48 | 284.93 | 13.51 | 3,193,712 | 125.42 → 145.16 | 21.27 | 3,193,712 |
| 100 MB g128 | baseline | 36.23 | 284.03 | 16.14 | 3,116,116 | 15.66 → 104.12 | 18.91 | 3,116,116 |
| 100 MB g128 | W72 | 35.31 | 256.14 | 17.98 | 3,081,780 | 137.57 → 122.50 | 17.49 | 3,081,780 |
| 1 GB g142 | baseline | 364.16 | 3,394.43 | 103.93 | 11,807,644 | 104.12 → 111.59 | 271.47 | 11,807,644 |
| 1 GB g142 | W72 | 384.46 | 3,872.48 | 151.73 | 11,659,400 | 122.50 → 182.38 | 263.23 | 11,659,400 |

RSS is flat to slightly lower at 1 GB (−148 MiB), and the helper fresh wall
at 1 GB is slightly lower (271.47 s → 263.23 s); the whole-process wall/CPU
increase at 1 GB tracks the much higher host load and the 38 refusal
invocations. No serial merge tail is added (trailer fold and assembly are
unchanged; journal/group-log write counts are lower because 3 group files
replace 4).

## 6. Changed files

* `xsa/runtime/bit6/repair_ledger.hpp` — compact default mode; retired-env
  refusal; policy constants/refusals.
* `xsa/runtime/bit6/stream_finish.hpp` — no compile gate on `ROWLEDG1`
  save/load; chi-only requires compact carry-in; legacy full writer refuses
  compact; stale env refused; carry-out compact unconditional for chi-only.
* `xsa/runtime/pfp/range_fragment.cpp` — compact ledger default; no
  `full.*` persistence; transient child carry files in scratch; writer-carry
  not persisted; replay/check of compact carry + ledger on run; job pipeline
  and overlap enabled with compact ledger.
* `xsa/runtime/pfp/job_order_pipeline.hpp` — pipeline emitter uses transient
  child carry files; no persistent chi-carry/writer-carry.
* `xsa/src/range_fragment.rs` — wires journal drops `full_carries`; group
  records/kinds drop `chi_carry` (3 files/group); journal v4 / chi-only /
  tail-v2 contracts unchanged.
* `xsa/build_tools.py`, `xsa/build.rs` — removed `XSA_BUILD_REPAIR_LEDGER`
  compile gate/rerun key.
* `xsa/tests/repair_ledger_gate.py`, `xsa/tests/range_fragment.py`,
  `xsa/tests/repair_ledger_test.cpp`, `xsa/tests/default_fast_stack_guard.py`,
  `xsa/tests/single_order_phase_w62_gate.py`,
  `xsa/tests/wires_run_overlap_gate.py`,
  `xsa/tests/one_expansion_gate.py`,
  `xsa/tests/one_expansion_chunk_gate.py`,
  `xsa/tests/one_expansion_oversize_gate.py`,
  `xsa/tests/one_expansion_primary_test.py`,
  `xsa/tests/compressed_chi_chunks.py`,
  `xsa/tests/fused_multirange_gate.py`,
  `xsa/tests/fused_multirange_parallel_gate.py`,
  `xsa/tests/fused_row_wires_gate.py`,
  `xsa/tests/fused_oversize_range_gate.py` — updated carry/artifact/refusal
  expectations for the single compact-carry artifact set.
* this receipt (`README.md`, `commands.txt`, `identity/`, `logs/`, `metrics/`,
  `scripts/summarize_w72.py`).

## 7. Blockers / residual risks

1. **Semantic repair cap at Pile (non-chi-only).** Legacy `ROWGRP01 v2` /
   `ROWLEDG1 v1` cap 1,048,576 is unchanged; only the chi-only default uses
   the explicit W36 `ROWLEDG1 v2` 2^32 policy. Any future consumer that needs
   historical m13 repairs still refuses compact carries by name and remains
   bound by the legacy cap.
2. **In-memory ledger at scale.** `RepairLedger` retains every repair entry
   (32 B/entry; 307.6 MB at the 9.56M K=65k projection). No on-disk ledger
   object was added.
3. **Resume-missing-group cost.** A helper session that must re-emit a missing
   range reconstructs exact `GroupCarry` state from a fresh local Wires scan
   plus the append-only ledger; validated resume does not enter this path, and
   the extra scan is O(rows) when triggered.
4. **No 10 GB / 100 GB / Pile run.** 100 GB/Pile numbers are the W47/W53
   measured-component projections above; this lane measured only 100 MB
   (16/128 bands) and 1 GB (142 bands).
5. **Host contention.** W69 and other lanes overlapped; wall/CPU figures are
   indicative, not a quiet-window speedup claim. Deterministic byte/pin
   results are exact.
