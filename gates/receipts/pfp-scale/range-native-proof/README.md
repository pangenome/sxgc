# Range-native 100 MB proof (prototype, private branch)

Base `9b3f2800`. This is the no-row-materialization path, not the direct row
writer. Scratch: `/tmp/rn-final-work` (full artifacts); compact evidence is
copied here. No commit, push, or merge to `main`.

## Result

| gate | evidence |
|---|---|
| full container | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`, 91,598,584 B (`sha.txt`, `size.txt`) |
| byte comparison | `cmp` against the pre-existing canonical `assembled.index`: `FULL_CONTAINER_BYTE_CMP_MATCH` (`cmp.txt`) |
| no row spool | `files.tsv` has **no** `rows.*`, `sideband.*`, `*.transport`, or `*.runs`; `metrics.json.forbidden_row_spools=[]` |
| compact plan | `range-plan.bin`, 16,536 B, 92 jobs, 4 groups, 92 segments, SHA `34d797c0…8510c12` |
| Wires | 4 x 23,048 B = 92,192 B; summary-only prepass produced carries byte-identical to the row-replay reference (`summary-prepass.stderr`, `carries/`) |
| contexts | production `xsa stream-context` in direct-raw mode; one expansion's echo was forwarded to the writer, then the trailer was folded by production `balanced_fold`/`FoldAcc` (`fold.stderr`, trailer SHA `20bef2be…`) |
| streaming | generator stdout -> context stdin; a bounded pipe copied the context's exact row echo -> `xsa_finish --from-rows` stdin. No row file, no second expansion, no deadlock. Context/writer logs are under `range-*/`. |

The final work directory's `files.tsv` accounts for parse/vocab columns
(247,824,872 B), compact plan/Wires/carries, per-range context tails, and the
ordinary final group/chi/trailer fragments. The index itself is 91,598,584 B.

## Expansion / CPU / wall accounting

`metrics.json` and the per-phase `*.time` files are the source of truth.

| phase | logical rows | extra re-expansion | wall | CPU user+sys | RSS |
|---|---:|---:|---:|---:|---:|
| plan byte scan (8 lanes) | 100,000,503 | 0 | 18.98 s | 99.52+5.48 s | 8,630,016 KiB |
| Wires scan (4 independent jobs) | 100,000,504 | 104,237,411 job rows (whole boundary jobs) | 31.14 s parallel | ~159.7 s aggregate | ~1.14 GB/job |
| final exec + context + writer (4 independent pipelines) | 100,000,504 generated once, teed to two consumers | 0 | 46.43 s parallel | generator ~168 s, context ~32 s, writer ~14 s | ~1.15 GB/generator |
| assemble | 0 row scans | 0 | 2.09 s | 3.84+0.81 s | 260,900 KiB |

Total wall from plan to exact index: 99.51 s. The plan's transient per-job
run-opening bits are planning memory only (about 12.5 MB at 100 MB) and are
not written; a production integration should replace them with a second byte
pass or a bounded residue sketch. `postings` files are deleted after each
stage; the census shows none.

## Scan composition: what is exact, and the counterexample

`range_native segtest-all` re-expanded each final group from its compact
run-aligned segment components and applied the production
`DirectGroupScan`/`direct_apply_scan` transfer, with the corpus extent set to
`CodeMap.n == raw+1`. All four groups matched whole-group scans exactly:

```
RANGE_NATIVE_SEGTEST_ALL group=0 components=32 rows=25602544 exact=1
RANGE_NATIVE_SEGTEST_ALL group=1 components=21 rows=24689390 exact=1
RANGE_NATIVE_SEGTEST_ALL group=2 components=21 rows=25424276 exact=1
RANGE_NATIVE_SEGTEST_ALL group=3 components=21 rows=24284294 exact=1
```

`scan-composition.stderr` additionally runs 5,000 randomized run-aligned
splits of a production row stream with all run counts, m13 first/last sample
ownership, fixes, and the full sweep state compared. All 5,000 pass; 280
inter-run arbitrary-seam controls are refused by construction.

The required witness-coordinate bug is isolated in `counterexample.stderr`
(24-byte `counterexample.rows`, two singleton production runs):

```
(p,h,b) = (50977,2,169), (222027,2,120)
whole scan:       rr_len[121]=2 rr_pos=197974
per-run segments: rr_len[121]=2 rr_pos=197973   # production apply_n = raw
corrected apply_n=CodeMap.n=420001: rr_pos=197974, exact
```

The production helper passes raw `n` to `SweepTracker seam(n)` while
`direct_scan_group` snapshots cold state with `CodeMap.n = raw+1`. Whole-group
scans hide this because the envelope takes cold state; composing per-run
segments exposes it immediately. The required integration primitive is a
single coordinate: pass `codes.n` (or the plan's `corpus_n`) to the seam, not
raw bytes. With that correction the per-segment composition is exact in the
tests above, and the 100 MB Wires/carries are byte-identical to the old
whole-group Wires (verified by re-composition and summary prepass).

An arbitrary seam **inside** a run remains refused: the scan summary has no
left-open run stitch. Supporting such cuts needs the boundary-run
re-expansion/stitch (merge `len`, first `h/top`, min `interior`, and drop the
phantom run from per-code count/head/tail) or a richer composable run-prefix
summary. It is not needed for m1-grid fresh group cuts.

## Remaining gaps (explicit)

* The proof is a standalone lab tool (`gates/prototypes/range-native/`) using
  production columns/format and production stage binaries around a Python
  orchestrator. It is not wired into `build_pfp` defaults or `Journal`.
  `xsa range-fold` is a private helper exposing the existing production fold.
* Exact resume/corruption refusal is only partially proved: the compact plan
  carries input sizes, worker/grant/cap, full job definitions, slots, groups,
  and segments; every consumer re-derives and verifies those fields, and the
  plan is hashed. Journaled adoption/re-execution of plan/Wires is the
  remaining integration step (see the pairing note below).
* Context uses `XSA_M20_LOOKUPS=direct`, so there is no sideband file at all.
  A bounded FIFO sideband stream remains a production integration option.
* 1 GB was not run in this checkpoint; no 10 GB/100 GB/Pile claim is made.
* The corrected seam uses `CodeMap.n`. Production `write_direct_summaries()`
  still passes raw `n`; the one-line integration fix is to pass `codes.n`.
  This leaves canonical whole-group Wires unchanged.

## Reproduce

```
g++ -O2 -std=c++20 -fopenmp -pthread gates/prototypes/range-native/range_native.cpp \
    -lcrypto -o /tmp/range_native
python3 gates/prototypes/range-native/run_100m.py \
  --range-native /tmp/range_native \
  --xsa xsa/target/release/xsa \
  --xsa-finish "$XSA_TOOL_CACHE/xsa_finish" \
  --raw /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw \
  --map /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/map \
  --columns /tmp/range-summary-100m/columns \
  --work /tmp/rn-final-work \
  --proof gates/receipts/pfp-scale/range-native-proof
```

`xsa/target/release/xsa` and the bundled tools were rebuilt from this tree.
The `columns` argument is the canonical production parse/vocab fixture; it is
read-only and hard-linked into scratch. `RANGE_NATIVE_POSTINGS` gives each
concurrent job a private posting file.

## Phase 2 continuation

The original 100 MB evidence is unchanged. Continuation material is:

* `fresh-100m/` — fresh lab rerun with byte comparisons and current-source
  composition tests;
* `direct-seam-regression/` — production `write_direct_summaries` `codes.n`
  fix, with pre-fix/post-fix canonical Wires byte comparison;
* `1gb-64/` and `1gb-64-enospc/` — exact 1 GB result and the preserved
  routing-scratch failure that bounded concurrency had to address;
* `production-mode.md` — compiled `xsa/src/range_native.rs` +
  `xsa/runtime/pfp/range_native.cpp` versus test-only Python;
* `production-tests/` — journal corruption/truncation/missing/adoption tests;
* `phase-E-context-law.md` — direct raw lookup limitation and measured
  remaining cost.
* `production-1gb/` — compiled private mode exact 1 GB proof from the earlier
  `xsa range-native` spelling (now replaced by the hidden `xsa build --pfp
  --range-native-internal` entry; see `production-mode.md`);
* `production-tests-1gb/` — the same plan/Wires/group/journal refusal suite at
  64 groups.

## Shared-route follow-up

The newer private entry is `xsa build --pfp --range-native-internal`.
`shared-route.md` and `shared-route-1gb/` document the removal of per-group
Route/Planner reconstruction and whole boundary-job re-expansion. The older
receipts remain as the accepted fallback and are not overwritten.

## Barrier-free work queue follow-up

`workqueue-1gb/` (all 64 contexts and a 16-slot sliding window) and
`workqueue-100m/` are the scheduler-focused checkpoints. Wires expansion no
longer has lane-batch barriers, and final group execution uses credit-driven
per-group Unix sockets with a dynamic context/writer window. The associated
`workqueue-tests-*` directories preserve exact corruption/refusal and
partial-group recovery evidence.

## Independent-range correction

`INDEPENDENT_RANGE_TARGET.md` is the current architecture contract and blocker
report.  The operator’s end state is independent range workers reading exact
compact plan slices, not another global queue or mux parameter.  The global
Wires consumer, `exec-mux`, per-group row sockets, reassembly, and whole
boundary-job expansion are marked for removal.

The exact private checkpoint is preserved in `global-queue-1gb/`,
`global-queue-100m/`, and the matching `global-queue-tests-*` directories.
It includes helper/descendant cancellation and one-group recovery.  Wires
remains the barrier-free workqueue from the prior checkpoint.  The final mux
uses one in-flight job per active group, with exact job-order delivery into a
bounded context/writer window; it is not a claim that the central row handoff
is acceptable for production.

The exact missing primitive is a row-addressable `finiteemit::Emit` slice:
`order()`/`expand()` currently need a whole job (or at best a slot prefix),
the exact path rejects partial jobs, and `Job.prev_in` seeds only job row zero.
`ExpandInterval`/`FilterSink` provides the exact semantic oracle but
re-expands full intersecting jobs, so it cannot be the final independent-range
implementation.  Until that slice primitive is implemented and passes the
existing 100 MB/1 GB, journal, recovery, Wires, and container oracles, work
must not claim independent range execution or move to 10 GB/defaults.

## Row-addressable slice primitive checkpoint

`slice-primitive/` contains the exact row-slice lab primitive and its negative
compact-state result. `Emit::slice_seed`/`slice_emit` reproduce arbitrary job
row intervals byte-for-byte against `expand_interval`/`FilterSink`, including
complete Row+sideband bytes, exact jobs, dense ties, first/last/middle/boundary
cuts, K=1/4/16/64, and chained continuation. The full K=1 100 MB slice stream
is also byte-identical to the independent `range_native exec-all` row wire
(1,200,006,048 bytes, SHA-256
`a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3`).

The checkpoint does **not** claim independent range execution. It proves the
remaining representation gap: ordinary jobs still need the ordered slot array
(2,290,428,384 bytes at 100 MB), and one-row slices inside a real dense tie
still scan 6,545 descriptors and 10,194 successor rows even when order is
supplied; exact jobs likewise scan every candidate descriptor. The compact
424-byte cut state/872-byte interval seed is exact but not sufficient for
O(slice) work without a new successor-rank/order select index. Full order is
22.5 GB by metadata arithmetic at 1 GB, so it is rejected as the final shape.
No 1 GB run was launched. See `slice-primitive/README.md` for the measured
counterexample, state-size accounting, reproduction commands, and the precise
index required to unblock independent ranges.

## Successor-select follow-up

`slice-primitive/successor-select/` resolves the dense/exact successor-range
enumeration blocker: a range-restricted binary-search add path plus a one-time
union-run index reduces one-row dense/exact slices to zero descriptor visits,
zero successor-row scans and zero Marks inserts (run probes/ranks only), with
full K=1/4/16/64 byte/sideband oracle equality. The remaining integration
blocker is isolated: 85.1M ordinary groups (82.0M singleton) would require
row-order descriptor metadata (769 MB descriptor-code hybrid at 100 MB), which
is rejected as an O(rows) row permutation rather than compact cut state. No
independent executor or 1 GB run was claimed.

## Ordinary-order / alternate-cut checkpoint

`slice-primitive/ordinary-order/` completes the ordinary-order investigation.
M1-grid cut movement is canonical-byte invariant for K=4, K=16 and K=64
(direct `cmp` against the canonical 100 MB container), but non-grid groups are
refused by the plan loader and the production m1 codec/directory. `plan.visit`
is route decode order, not suffix order; the measured singleton permutation is
near-random (841,037 entries, 339,999 adjacent inversions, 340,000 ascending
runs in one job), so run/delta/exception encodings are O(rows). The uniform
fine-job experiment (189,492 jobs, 33 MB plan) is marked INCOMPLETE: Wires
scans finished with no duplicate job expansion, but only 18/64 final execs
completed before the timeout. It is not an independent-range result. The next
step is local boundary-only route refinement with a shared Route; dense/exact
successor indexing remains solved in `successor-select/`.
