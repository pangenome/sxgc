# Successor-range selectivity: dense/exact slices no longer scan the group

## Question and result

The remaining compact-state blocker from the previous checkpoint was that a
one-row slice inside a dense ordinary tie or exact rank-window job still
walked every descriptor and every successor row.  This checkpoint answers the
follow-up directly:

* `v.successor(r)` is strictly increasing over every measured descriptor span
  `[head,end)` (the real 100 MB dense counterexample and every measured fuzz
  descriptor).  The production `exact_windows()` lower-bound orientation is
  correct.
* A range-restricted add path now binary-searches each descriptor span and
  visits/inserts only successor entries in `[rank_lo,rank_hi)`.  It is exact
  against `expand_interval`/`FilterSink` for ordinary, exact, sideband and
  boundary cases, including `plan.local_passes=false` exact unions.
* A one-time **union-run index** removes the descriptor walk itself for dense
  groups and exact jobs.  It stores sorted, disjoint inclusive successor-rank
  intervals, not a row permutation.  A slice intersects the runs and emits
  exactly the selected ranks; it does not rebuild Marks or visit descriptors.

This solves the successor-range enumeration problem for dense/ties.  It does
**not** make the whole ordinary job independent: singleton/small group order
is a separate issue, quantified below, and was not hidden behind a
whole-job ordered-slot fallback.

## Why descriptor-span min/max is not the index

The direct question was whether a per-descriptor `[min_successor,
max_successor]` interval index answers the exact descriptor set.  It does not
on the real data: successor lists are sorted but have holes, so spans overlap
without sharing a selected rank.

For the 100 MB dense counterexample:

```
one-row: 164 spans match the rank interval, but only 1 descriptor has an
         entry there (455 binary probes if all 164 are searched)
half:    3,318 spans match; all 3,318 have entries, covering 5,097 rows
```

A span index therefore has point-query overfetch (164 descriptors for one row)
and cannot meet the descriptor <= output + boundaries bound by itself.  The
union-run representation is the exact alternative: it stores the actual
sorted union of successor ranks, so a point query touches one run and a range
query touches exactly the runs with selected rows, independent of descriptor
spans.  `span-index-summary.txt` has the raw census; strict monotonicity was
true for every measured descriptor.

## The dense counterexample after the index

Real 100 MB job 17, largest dense ordinary group and the exact Job re-expressed
from it: 10,194 rows, 6,545 descriptors.

| slice | path | descriptors | successor rows | successor probes | Marks inserts | run probes | run ranks |
|---|---|---:|---:|---:|---:|---:|---:|
| one row | range-restricted descriptor walk | 6,545 | 1 | 454 | 0 ordinary / 1 exact | - | - |
| one row | union runs (no slot array) | 0 | 0 | 0 | 0 | 9 | 1 |
| half (5,097 rows) | range-restricted descriptor walk | 6,545 | 5,097 | 454 | 5,097 | - | - |
| half (5,097 rows) | union runs (no slot array) | 0 | 0 | 0 | 0 | 142 | 5,097 |

The descriptor walk is already range-restricted: `successor_rows` counts only
selected entries, not the old 10,194-row scan.  Its remaining cost is the
6,545-entry `plan.visit`/slot walk.  The run path removes that too.  The
ordinary run rows in this table were executed with a **null slot pointer**:
the cut state supplies key/h0/known/rank coordinates and the run index
supplies the union ranks, so no ordered slot array is touched.

The run index for this group has 260 entries (4,160 bytes), built once from
10,194 successor insertions/Marks drains.  A one-row query costs 9 probes
(binary search plus one run); the half query costs 142 probes (binary search
plus 142 intersected runs), both proportional to output plus interval
boundaries rather than the 10,194-row group.

Fuzz counterexample (79 rows, 50 descriptors, 40 runs, 640 bytes) and exact
jobs in both `plan.local_passes` modes are in `counterexample-*.stderr`.

## Range-restricted path is also exact

`RANGE_NATIVE_SLICE_CHECK_RESTRICTED=1` re-emits every ordinary/exact interval
with the descriptor-walk path (no run index) and compares it to the same
oracle.  Final 100 MB results:

| groups | ordinary + exact intervals | restricted re-checks | exact intervals |
|---|---:|---:|---:|
| 1 | 470 | 374 | 96 |
| 4 | 341 | 245 | 96 |
| 16 | 365 | 269 | 96 |
| 64 | 456 | 360 | 96 |

Fuzz: 267 intervals / 195 restricted re-checks / 72 exact; direct periodic:
62 / 62 / 0.  All pass.  The full K=1 run-index stream remains byte-identical
to the independent `range_native exec-all` wire:
100,000,504 rows, 1,200,006,048 bytes, SHA-256
`a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3`.

## Index size and build/query accounting

Run entries are 16 bytes (`lo`, `hi`).  The one-time build uses the same Marks
union production uses, once per group/job in planning; query slices do not
insert into Marks.

Across the 100 MB plan:

| set | groups/jobs | descriptors | successor rows | run entries | run bytes |
|---|---:|---:|---:|---:|---:|
| dense ordinary (group rows > 16) | 105,214 groups | 4,249,011 | 5,326,210 | 2,176,865 | 34,829,840 |
| exact candidates | 92 jobs | 135,834 | 186,403 | 26,557 | 424,912 |

The run representation is not always the smallest.  The max runs/descriptor
ratio is 85 (170 runs for 2 descriptors / 263 rows), so an adaptive production
encoding should choose per group between runs and descriptor codes.  The
measured hybrid bound `min(16*runs, 8*descriptors)` is 21,890,376 bytes for
dense ordinary groups and 349,256 bytes for exact candidates.  Both the
run path and the descriptor-code/restricted-walk fallback are exact in the
tests.

Per-range totals are in `state-and-work.txt`.  `SLICE_RUN_INDEX` reports the
runs/bytes/build rows/Marks inserts for the selected jobs and exact candidates;
`SLICE_WORK` reports max descriptors, successor probes, Marks inserts, run
probes and run ranks per slice.  The all-group build/query census is
`run-census-100m.stderr` (85 s wall, 1.31 GB max RSS, including the small-group
size census).

## Why independent integration remains blocked

The dense/exact successor scan is solved; the ordinary **group order** problem
is now the only blocker, and it is distinct from successor enumeration.

The 100 MB plan has 85,107,405 ordinary groups, of which 82,004,953 are
singleton groups and 2,997,238 are small unions.  A worker cannot emit their
rows from compact cuts alone: it needs the ordered key-group sequence and each
group's first descriptor, which is exactly the whole-job order for singleton
rows.  The measured descriptor-code hybrid group-index cost is:

```
85,107,405 groups
group metadata (8 B/group)     680,859,240 B
union run/descriptor hybrid     88,470,072 B
total                           769,329,312 B
```

That is smaller than the 2,290,428,384-byte ordered slot array, but it is still
an 85-million-entry row-order permutation, not O(cuts/jobs) state.  It is
therefore rejected as the hidden whole-job replacement forbidden by the
follow-up.  The dense/exact run index itself is compact and ready; a compact
non-permutation representation of singleton/small group order is the next
primitive required before independent Wires/context integration can be done
honestly.

No independent executor, 1 GB run, public command/default, 10 GB, or Pile
work is claimed.

## Existing behavior preserved

* full K=1 100 MB slice stream equals `exec-all` row wire;
* seam, sample-rows, range-native journal and cancellation tests pass;
* ASan/UBSan slice, counterexample and run-census tests are clean;
* prior `slice-primitive/` receipts are unchanged.

## Files

* `slice-100m-k{1,4,16,64}.stderr` — final randomized run-index oracle matrix,
  including restricted-path re-checks and full K=1 stream.
* `counterexample-{100m,fuzz}.stderr`, `counterexample-summary.txt` — exact
  one-row/half descriptor and run work counters.
* `span-index-summary.txt` — naive descriptor-span overfetch and the
  measured strict successor-span monotonicity.
* `run-census-100m.stderr`, `run-census-fuzz.stderr`, `run-index-summary.txt`
  — total run counts, descriptor/run ratios, hybrid bounds, and the full
  ordinary-group cost.
* `state-and-work.txt`, `synthetic-summary.txt`, `sanitizer-summary.txt`.
* `sample-rows.stdout`, `range-native-journal.stdout`,
  `range-native-cancel.stdout`, `seam-test.stdout`.
