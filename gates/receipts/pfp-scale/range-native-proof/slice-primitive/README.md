# Row-addressable slice primitive: exact lab result and the compact-state blocker

## Scope

Private branch only; no push and no merge to `origin/main`.  The worktree was
based on current `main` (`9ffb63c5`) and merged `ed33637e` first (`64b923a8`),
preserving both the current sample-rows/serve code and the private range-native
checkpoint.  The code checkpoints are `b3dd7790` and `a8c4c175`; the receipt is
committed separately.

This is the exact row-addressable slice attempt requested by
`INDEPENDENT_RANGE_TARGET.md`, not a scheduler/default/queue experiment.  No
public command or default changed, no 10 GB/100 GB/Pile run was made, and no
1 GB build/slice run was launched.  The 1 GB numbers below are arithmetic over
the already-committed `global-queue-1gb/all64/range-plan.bin` metadata only.

## Result in one paragraph

The lab primitive is byte-exact: `Emit::slice_seed`/`slice_cuts` builds O(1)
state per cut in one pass over a borrowed `order()` result, and
`Emit::slice_emit` reproduces the complete production row stream for arbitrary
job intervals, including exact jobs, dense ordinary ties, sideband bytes and
slice-end continuation.  However, the state is **not sufficient for an
independent range worker**: ordinary jobs still need their ordered slot array,
large ordinary ties still need to enumerate their successor union, and exact
jobs still need to scan every candidate descriptor.  The compact state cannot
encode the missing successor/order index.  Storing the required order is not a
viable final shape (2.29 GB at 100 MB, 22.5 GB at 1 GB), and a one-row slice
inside a real dense tie still scans 6,545 descriptors and 10,194 successor
rows even when order is supplied.  Per the stop condition, this checkpoint
therefore reports the exact missing state and measured cost rather than
calling whole-job re-expansion "independent".

## Added production lab API

`xsa/runtime/rolling/finite_slice64.hpp`, included by `finite_emit64.hpp`:

* `finiteemit::SliceCutState` — local row/slot/key-group coordinates, singleton
  descriptor/occurrence, small-union merge lists and cursors, Marks-union
  `rank_lo`/`previous_rank`, exact rank-window coordinates, `prev`/`key`/known
  prefix, first-LCP (`h0`), and compact continuation at the cut.
* `finiteemit::SliceSeed` — job id, `[row_lo,row_hi)`, and start/end cut state.
* `Emit::slice_groups(...)` — compact group index for a borrowed ordered slot
  array.
* `Emit::slice_cuts(..., cuts, marks)` — one planning pass per job, never
  calling `order()`, producing all requested cut states.
* `Emit::slice_seed(...)` — one interval seed.
* `Emit::slice_emit(...)` — exact row/sideband emission from a seed.  It takes
  the borrowed ordered slots for an ordinary job; an exact job needs no slot
  array but still performs the production candidate scan.
* Work counters for descriptors, successor rows, Marks insertions, emitted
  rows, and seed-building scans.

The private `range_native` lab has two new commands:

```
range_native slice-test RAW COLS WORKERS GRANT CAP PLAN TRIALS SEED
range_native slice-census RAW COLS WORKERS GRANT CAP PLAN
```

`RANGE_NATIVE_SLICE_MAX_JOBS`, `RANGE_NATIVE_SLICE_TARGET_JOBS`,
`RANGE_NATIVE_SLICE_EXACT`, and `RANGE_NATIVE_SLICE_FULL` control the lab
coverage.  `RANGE_NATIVE_SLICE_FULL=1` selects every job, emits the complete
K=1 stream from slices, and compares it to `expand_interval(0,n+1)`.  The
private plan command now accepts `groups=1` so the K=1 case can be exercised;
all existing K>=2 behavior is unchanged.

`FilterSink` in the private range-native code now forwards sideband bytes to a
capture consumer that accepts them, while legacy one-argument consumers take
the original path.  This does not change default/direct/control emission.

## Differential oracle and coverage

The oracle is the existing `expand_interval()` over the production plan, with
`FilterSink` forwarding the full per-row `Row` plus sideband payload.  The
slice and oracle captures are compared byte-for-byte.  Each capture record is
the 12-byte production `Row` (position/LCP/tag/hash bits), the row's sideband
length, and all sideband bytes.  Equality therefore covers row bytes, tag and
sideband.  No hash-only comparison is used.

Coverage includes:

* ordinary singleton, small (<=16-way) tie, and large Marks tie groups;
* real dense ties from the 100 MB production columns;
* exact jobs constructed from real production tie groups and executed through
  both `exact_windows()` (`plan.local_passes=true`) and the exact
  `union_group()` fallback (`plan.local_passes=false`);
* first/last/middle/boundary cuts, cuts immediately inside and outside group
  edges, and cuts at/after run/group boundaries;
* K=1, 4, 16 and 64 groups;
* multi-row slices, one-row slices, and chained slices where each slice starts
  from the previous slice's end state.  Concatenated chains are compared to a
  single whole-job `expand_interval` capture;
* full K=1 100 MB stream: 100,000,504 rows, row wire
  `a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3`
  (1,200,006,048 bytes), identical to the independent production
  `range_native exec-all` stdout SHA-256 and size (see `identity.txt`).

Final 100 MB results (full logs in this directory):

| groups | jobs ordered | boundary jobs | intervals | exact intervals | slice rows compared |
|---|---:|---:|---:|---:|---:|
| 1 (full stream + sampling) | 92 | 0 | 471 | 96 | 5,642,495 |
| 4 | 12 | 3 | 341 | 96 | 1,331,026 |
| 16 | 18 | 15 | 365 | 96 | 1,477,001 |
| 64 | 65 | 63 | 456 | 96 | 4,743,608 |

Every row and every sideband byte matched.  The synthetic 1 MB fuzz fixture
adds 267 intervals including 72 exact intervals; the 420 KB periodic fixture
adds 62 singleton/ordinary intervals.  ASan+UBSan on the fuzz slice test is
clean (`sanitizer-summary.txt`).

## State-size accounting (honest)

* `sizeof(SliceCutState) = 424` bytes; `sizeof(SliceSeed) = 872` bytes (two cut
  states).  These are fixed O(cuts) constants, not proportional to job rows.
  Example: the K=64 test used 570 cut states (241,680 B) and 360 seeds
  (313,920 B), including 63 boundary jobs.
* `sizeof(Slot) = 24` bytes (16 key bytes plus the packed code), not the stale
  "16 bytes" comment.  The ordered slot array is **not** stored in a
  `SliceSeed`.
* Per planning lane at 100 MB: `Marks::bytes(3,170,531) = 402,632` bytes and
  the two order arrays are `2 * 19,927,102 * 24 = 956,500,896` bytes.  They
  are borrowed scratch, not compact plan state.
* Full 100 MB order would be `95,434,516 * 24 = 2,290,428,384` bytes
  (2.13 GiB), versus the 16,536-byte compact plan.  The largest single job is
  1,387,634 slots = 33,303,216 bytes.  K=64's 63 boundary jobs alone hold
  70,049,957 slots = 1,681,198,968 bytes of order.
* Metadata-only 1 GB projection (`order-cost-1gb-metadata.txt`): full order
  22,516,302,744 bytes; K=64 boundary jobs 5,863,556,952 bytes; largest job
  133,865,424 bytes.  No 1 GB execution was started.

These numbers reject "cache the whole job order" as the final independent
range shape.  It is not tiny or bounded at the required scale.

### Expanded-row accounting

The oracle is intentionally expensive; its work is counted, not hidden.  The
final logs contain both oracle expansion counts and slice-emitted rows:

| groups | oracle expansions | oracle expanded rows | interval slice rows |
|---|---:|---:|---:|
| 1 | 492 | 374,724,037 | 5,642,495 (plus the full 100,000,504-row stream) |
| 4 | 361 | 328,221,200 | 1,331,026 |
| 16 | 385 | 309,216,683 | 1,477,001 |
| 64 | 476 | 297,182,422 | 4,743,608 |

`SLICE_WORK` separately reports the work done by slice emission itself
(descriptors scanned, Marks insertions, successor rows scanned).  The
one-row and half-group counterexamples isolate that boundary-group work; they
are the reason the exact primitive is not an independent executor.

## The precise missing state (why integration stops here)

### Ordinary jobs

A cut state can name a slot/key-group interval, but `Job`/`PlanJobs` has no
operation that returns the ordered slot at a rank or enumerates the next
ordered key group.  `slice_emit` therefore requires the borrowed `order()`
array.  A range worker would have to either:

1. retain/copy that order (24 bytes per descriptor, measured above), or
2. call `order()` again for the job.

Both violate the independent-range contract.  This is the first blocker.

### Large ordinary ties

`rank_lo` and `previous_rank` say where the cut is, not what the next union
ranks are.  Continuing the exact merge needs a successor-rank select index or
per-descriptor merge cursors/heap for that key group.  The current primitive
must re-enumerate the group's descriptors and successors into `Marks`.

Real 100 MB counterexample (job 17, largest dense ordinary union):

```
group rows=10,194, descriptors=6,545
one-row slice at local cut 134,474:
  descriptors=6,545, successor rows scanned=10,194, Marks inserted=5,097
half-group slice (5,097 rows) at the same cut:
  descriptors=6,545, successor rows scanned=10,194, Marks inserted=5,097
```

A one-row fast path could emit `rank_lo` directly, but the second row already
requires the next selected successor rank, which is not in O(1) cut state.  An
L-row slice needs L successor ranks or the select index; the half-group case
shows that this is not merely a fixed two-row curiosity.  A compact O(1) cut
state cannot avoid the scan; the required extra state is a rank/select or
merge index for the union, which is O(group descriptors) or O(group rows) in
the worst case.

### Exact jobs

Exact jobs need no ordered slots, so they are the one place where the compact
seed is representation-complete.  They are not work-complete.  The
rank-window/union candidate set is only reachable by `plan.visit(job)` over
every descriptor.  A one-row exact slice of the same real exact candidate
measures:

```
job d=6,545, rows=10,194, slice rows=1 at local cut 5,097
slice work: descriptors=6,545, successor rows scanned=10,194,
            Marks inserted=5,097
```

The half-group exact case is the same: emitting 5,097 rows still scans all
6,545 descriptors and 10,194 successor rows.  The missing exact-job field is a
candidate/successor-rank index (or materialized rank-window membership).
Without it, every slice scans the whole exact job.  Storing the candidate
descriptors is O(job.d), which is row-sized on the measured plans.

### Conclusion and next primitive

The current `Job`/`Emit::order` representation cannot supply an O(cuts)-state,
O(slice)-work arbitrary row slice for both ordinary and exact jobs.  The
minimal additional structure is a per-job order/rank-select index: ordered
keys/slots for ordinary groups plus successor-rank select/merge state for
large ordinary ties and exact rank windows.  Its worst-case size is
proportional to descriptors/rows (24 B/slot measured, plus the rank index),
not O(cuts).  That is the missing primitive to design before independent range
execution can be implemented honestly.  No range executor, writer, or 1 GB
integration was changed here.

## Existing behavior preserved

* `pfp_direct_summary_seam.py`: all four canonical Wires hashes unchanged
  (`seam-test.stdout`).
* `sample_rows.py`: exact systematic positions, serve protocol and errors pass
  (`sample-rows.stdout`).
* `range_native_journal.py`: canonical 100 MB index and all plan/Wires/group/
  journal refusals pass (`range-native-journal.stdout`).
* `range_native_cancel.py`: helper kill still terminates xsa and reaps the
  context/writer descendants (`range-native-cancel.stdout`).
* ASan/UBSan fuzz slice run: clean (exit 0, no sanitizer diagnostics).

## Reproduce (100 MB fixture)

```
g++ -O3 -std=c++20 -fopenmp -pthread xsa/runtime/pfp/range_native.cpp \
    -lcrypto -o /tmp/range_native
RAW=/tmp/raw100
COLS=/tmp/range-summary-100m/columns
COMMON="$RAW $COLS 8 1073741824 1073741824"
RANGE_NATIVE_POSTINGS=/tmp/postings.plan /tmp/range_native plan \
  $COMMON /tmp/plan-k1.bin 1
# similarly K=4/16/64 -> /tmp/plan-k{4,16,64}.bin
RANGE_NATIVE_POSTINGS=/tmp/postings.slice RANGE_NATIVE_SLICE_FULL=1 \
  /tmp/range_native slice-test $COMMON /tmp/plan-k1.bin 2 201
RANGE_NATIVE_POSTINGS=/tmp/postings.census \
  /tmp/range_native slice-census $COMMON /tmp/plan-k64.bin
```

The lab uses deterministic `std::mt19937_64` seeds.  The `T` argument is the
number of random intervals per selected job; targeted group-boundary and
first/last/middle intervals are added independently.  `RANGE_NATIVE_SLICE_FULL=1`
requires the K=1 plan and compares the complete stream against the existing
`expand_interval` oracle; the independent row-only comparison is
`range_native exec-all`.

## Files

* `slice-100m-k{1,4,16,64}.stderr` — final randomized differential-oracle logs.
* `census-100m-k{4,64}.stderr`, `census-summary.txt` — full order/boundary
  accounting and one-row counterexamples.
* `state-accounting.txt` — compact seed/state totals and work counters.
* `identity.txt` — raw/plan/exec-all SHA-256 and sizes.
* `order-cost-1gb-metadata.txt` — metadata-only 1 GB order-cost projection.
* `slice-fuzz.stderr`, `slice-direct.stderr`, `sanitizer-summary.txt` —
  synthetic exact/dense-tie coverage and sanitizer evidence.
* `seam-test.stdout`, `sample-rows.stdout`, `range-native-journal.stdout`,
  `range-native-cancel.stdout` — existing private regression oracles.

## Successor-range follow-up: dense/exact scans removed

`successor-select/` records the next checkpoint. The proposed monotonic
successor orientation was verified, a range-restricted binary-search add path
was made exact for ordinary/exact/sideband/boundary slices, and a one-time
union-run index removed the remaining dense/exact descriptor walk.

On the 100 MB job-17 dense counterexample (10,194 rows, 6,545 descriptors), a
one-row slice now uses 0 descriptors, 0 successor rows, 0 Marks inserts and
9 run probes; a 5,097-row half-group slice uses 0 descriptors, 0 successor
rows, 0 Marks inserts, 142 run probes and 5,097 emitted ranks. The run index
is 260 entries / 4,160 bytes, built once from 10,194 Marks inserts. Across
the plan, dense ordinary runs are 2,176,865 (34.8 MB) and exact runs 26,557
(425 KB); the descriptor-code hybrid bound is 21.9 MB and 0.35 MB. K=1/4/16/64
and synthetic fuzz oracle matrix passes with both the run path and a
restricted descriptor-walk fallback. The full K=1 100 MB stream remains
byte-identical to `exec-all`.

Independent integration is still not claimed, but the blocker is now isolated
from dense/exact enumeration. It is the ordinary group order itself:
85,107,405 groups (82,004,953 singleton) at 100 MB. A descriptor-code hybrid
index for all ordinary groups is 769,329,312 bytes, which is descriptor-bounded
but is still an O(rows) row-order permutation, not compact cut state. The
follow-up's no-row-permutation constraint therefore stops integration before
Wires/context work. See `successor-select/README.md` for the work counters,
size accounting, adaptive run/descriptor-code bound, and exact remaining
missing representation.

No 1 GB run, defaults, 10 GB, or Pile work was started.

## Ordinary-order / alternate-cut checkpoint

`ordinary-order/` records the final ordinary-order investigation. Completed
100 MB assemblies prove that moving cuts among m1-grid run openings does not
change canonical bytes: K=4 alternate, K=16 base/alternate and K=64
base/alternate are byte-identical to the 91,598,584-byte canonical container
(SHA-256 `ee8d83b1…570a9c`, direct `cmp`). Non-grid grouping was not
assembled; the plan loader and the production m1 codec/directory require every
group after zero to start at a fresh run whose global run index is divisible
by 1024 and to contain whole m1 blocks.

The ordinary order itself is not compact. `plan.visit` yields route posting
order, and `order()` must sort it into suffix order. On job 17 the singleton
subsequence alone has 841,037 entries, 339,999 adjacent inversions and 340,000
ascending runs; run/delta/exception encodings are therefore O(rows), not
compact cut state. The uniform fine-job alternative (189,492 jobs, 33,086,696
plan bytes) completed Wires scans with no duplicate job expansion but timed
out with only 18/64 final execs, so it is explicitly INCOMPLETE and is not an
independent-range claim. The recommended next step is local, boundary-only
route refinement with a shared Route, not a compact descriptor permutation.

## Local-refinement feasibility

`ordinary-order/local-refinement-feasibility.md` returns NO-GO for removing
corpus-wide ordered row expansion under the current format. Local refinement
can avoid duplicate boundary expansion and can avoid retaining corpus-wide
bits by discarding them after a run-count pass, but exact `run_base` and grid
openings still require an ordered byte scan of every job; Wires and range
summaries are outputs of that pass, not independent sources. The addendum
specifies the boundary-m1-fragment format decision that would be needed for
non-grid groups, with m12/m13/carry gates, and the smallest next experiment:
boundary-local planning with a shared Route and explicit jobs, plan bytes,
bit-storage and expansion accounting.
