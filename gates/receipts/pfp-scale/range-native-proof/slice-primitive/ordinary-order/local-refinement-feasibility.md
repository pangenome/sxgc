# Local boundary refinement: feasibility under the current format

## Decision

**NO-GO for removing corpus-wide row expansion under the current format.**
Local route refinement can remove duplicate *boundary-job* expansion and can
avoid **retaining** a corpus-wide bit vector, but it cannot remove the ordered
row pass that supplies exact global run counts and grid positions.  Wires,
range summaries and range carries are outputs of that pass, not an independent
source of it.

A weaker, explicitly global-sequential planning model could still make local
refinement useful: scan each job once, keep only O(1) run-count state, then
re-expand only the K boundary regions.  That removes persistent per-row bits
and boundary re-expansion, but not the initial O(rows) byte pass.  It needs an
architecture decision because it does not remove corpus-wide planning work.
A non-grid boundary-block format would be a separate format change; it is not
required for grid-aligned job-edge groups and is not approved here.

## 1. Where global run positions come from

### Route metadata has rows and descriptors, not BWT runs

`route64::Load` is exactly `{U d, U rows}` (`xsa/runtime/rolling/finite_route64.hpp:7`),
and `Band` carries that load (`finite_route64.hpp:12`).  `PlanJobs` turns a
band into `Job{band, load.d, load.rows}` (`finite_emit_refine.hpp:21`).  There
is no run count, first/last byte, run-opening bitmap, or m1-grid position in
the route/job model.  `rawview::View` supplies positions, successor ranks and
LCPs, not the final ordered row stream's run partition.

### The plan's byte scan creates the run facts

For every job, `cmd_plan` calls:

* `Emit::order(j, job, ...)` and
* `Emit::expand<2>(j, job, ..., ByteBits, ..., job.d)`

(`xsa/runtime/pfp/range_native.cpp:935-949`).  `ByteBits::put_byte` records a
local row-index bit whenever the row byte differs from the previous row
(`finite_emit64.hpp:97-109`).  The job's `first_byte`, `last_byte`, and
`local_openings` are then read from that scan (`range_native.cpp:941-949`).
The bits are retained in `p.jobs[j].bits` (`range_native.cpp:943`) for group
and segment construction; they are not serialized in `JobDisk`.

`expand<2>` still executes the ordered row logic to obtain those bytes
(`finite_emit64.hpp:310,333,356-361`), including successor/order state.  The
plan's logical bit storage is `sum ceil(job.rows/64)*8`: 12,500,408 B for the
92-job plan and 13,310,080 B for the 189,492-job plan, before vector capacity
and allocator overhead.  The larger job count also raises the plan file to
33,086,696 B (`ordinary-order/plan-accounting.txt`).

### Global run_base is a prefix over those per-job run counts

After the scan, `cmd_plan` computes (`range_native.cpp:964-994`):

```
run_base starts at 1
ji.cont      = (first_byte == previous_job_last_byte)
ji.run_base  = run_base
ji.opened    = local_openings - cont
run_base    += opened
```

`ji.first_global_row` is the prefix sum of `job.rows` (`row_at[j]`).  Therefore
both coordinates of a grid opening are known only after row scanning:

* `global_run = ji.run_base + (number of earlier local openings) - ji.cont`
* `row = ji.first_global_row + local_bit_row`

`compute_groups` scans every job's bits and selects openings with
`global_run % 1024 == 0` (`range_native.cpp:146-167`).  `compute_segments`
finds the first opening at/after a job start with the same formula
(`range_native.cpp:254-294`).  Neither routine can run from `Job`/`Load`
alone.

### Wires and range summaries are downstream products

`cmd_wire` calls `expand_interval`, which calls `order()` and `expand<0>()` for
every intersecting job (`range_native.cpp:1158`, `834-856`).  `ScanSink`
counts runs from those rows (`range_native.cpp:595-635` region), and
`direct_scan_group` / `direct_apply_scan` consume row arrays
(`rows.cpp:1922-1968`).  `rangesummary::RangeSummary` is explicitly a
checkpoint "emitted BY the ordered row producer" whose producer "already walks
every row" (`range_summary.hpp:1-18`); `start_group` and `cut` require
`first_run == runs_opened_` (`range_summary.hpp:240-243,275-281`).

Thus a Wires/range-summary tape is a compact **output of a prior ordered row
pass**.  It can accelerate a later carry prefix or resume path, but it cannot
be the independent source of the plan's group cuts.  Using it to choose those
cuts is circular.

## 2. What local boundary refinement can and cannot remove

### Duplicate boundary expansion: removable in principle

If every group boundary is a job edge, each group is a set of whole jobs and
no job is expanded in two groups.  The `RANGE_NATIVE_JOB_ALIGNED_GROUPS` probe
did this for 64 groups using fine jobs whose edge was `cont == 0` and
`run_base % 1024 == 0` (`range_native.cpp:999-1045`).  All 64 Wires scans
completed with 100,000,503 job-row expansions against 100,000,504 logical group
rows (the difference is the separately emitted row-0 sentinel), so there was
no duplicate boundary-job expansion in that scan.  Final execution is
**INCOMPLETE** (18/64 execs, no SHA); it is not an independent-range result.

### Corpus-wide run discovery: not removable

Local refinement changes the partition; it does not provide run counts for
the coarse jobs before the partition exists.  To place a cut at a global
1024-run boundary, a planner must know, for every preceding job, whether its
last run continues and how many runs it opened.  The only independent source
is ordered row bytes (or a Wires tape that already consumed them).  Refining
boundary bands locally therefore still requires a global run-count pass over
the corpus first.

A streaming planner could avoid **retaining** the bitmaps: process each job,
count its runs, accumulate the global `run_base`, and discard the job's bits.
Only the O(K) selected boundary bands would be re-expanded to recover local
opening positions.  That is a real improvement in peak memory, not a removal
of the corpus-wide ordered byte pass.  The requirement to remove both
"corpus-wide row expansion/bits" and duplicate boundary expansion is therefore
not met.  If an explicitly global sequential planning pass is acceptable, the
remaining question is the cost of boundary-local re-expansion and of finding
aligned edges, not correctness of the run counts.

### There is a second, independent issue: representable job edges

The uniform fine-job experiment found 100 job edges satisfying `cont == 0` and
`run_base % 1024 == 0`, enough for K=64 in that instance.  Those edges are
properties of the **refined job layout**.  A local refinement that splits only
K boundary bands must rediscover such edges after the global run prefix is
known, and the route/Planner must be able to represent the split jobs.
`Planner` can split by key prefix/code intervals; it cannot split equal-key
ordinary/exact groups by row rank.  That is safe only if the chosen grid
opening is already a representable job edge; a grid opening inside an
equal-key group cannot be made into a whole-job boundary by key refinement.
The uniform experiment avoided this by choosing cuts among existing fine-job
edges rather than forcing arbitrary cuts.  Whether boundary-local route
refinement can produce enough aligned edges without a corpus-wide fine target
is unmeasured; it is not implied by the 189k-job plan.

## 3. Exact m1-grid rule and a possible format change (design only)

The current production contract is explicit:

* plan loader: every group after zero starts at a fresh run divisible by
  `M1_BLOCK_RUNS` (`range_native.cpp:443-444`);
* row router: groups may open only at `runs % 1024 == 0`
  (`rows.cpp:134,471,503,671`);
* row-range carry: `carry.run_base % 1024 == 0`
  (`stream_finish.hpp:954-958`), and continued boundaries must hand over a
  whole-block run count (`stream_finish.hpp:1134-1138`);
* writer: each group except the last must hold a whole number of 1024-run
  blocks (`xsa_finish.cpp:6862-6864`);
* m1 merge: group block directories must concatenate to exactly
  `ceil(totalRuns/1024)` blocks (`xsa_finish.cpp:6987-6989`), and m12 samples
  must concatenate to the global run-start grid (`xsa_finish.cpp:6991-6997`).

The m1 payload is two independently padded bitstreams per 1024-run block
(`stream_finish.hpp:225-263`): canonical Huffman head codes and gamma lengths,
byte-padded and 8-byte aligned at each block.  The Huffman table is global
(`canonical_huffman_m1(freq)`), so a bit-level merge is conceivable in
principle, but the current group format only stores complete padded blocks.

The minimum speculative format change for an off-grid group boundary is a
**boundary m1 block fragment**: retain the prefix/suffix bitstreams with exact
unpadded bit lengths and codec state, then merge them into the canonical
1024-run block at assembly, emitting one directory entry and padding only at
the true block end.  This requires new group fragment metadata and a new
validation path; it is not implementable by changing a row-range check.

Downstream gates would have to include:

* m1: bit-exact reconstruction of the canonical single-writer block, including
  Huffman/gamma bit order, bit positions and final padding;
* m12: global run-start samples at stride 1024 and the level-2 index
  (`xsa_finish.cpp:6743-6757,6991-6997`);
* m13: global run indices, per-symbol counts/offsets and cross-group tail-stride
  repairs (`stream_finish.hpp:182-238,954-958`, `xsa_finish.cpp:6907-6934`);
* carry/resume/corruption behavior at the new fragment boundary;
* K=1 byte-identical output, K=4/16/64 canonical SHA/cmp, and explicit proof
  that no global row stream or boundary re-expansion was introduced.

That is an architecture decision, not a safe implementation detail.

## 4. Recommendation and smallest next experiment

**NO-GO for local refinement as a way to eliminate the global ordered row
pass under the current format.**  Local refinement can remove duplicate
boundary expansion and can replace retained corpus-wide bitmaps with an
O(jobs) run-count prefix, but it cannot bootstrap the run grid without ordered
row bytes.  Wires/range summaries do not change that dependency.

The smallest next experiment is a planning-only, no-container prototype that:

1. scans each coarse job once, records only `run_base/first_byte/last_byte/
   local_openings`, and immediately discards bits;
2. for K chosen boundary bands, re-expands only those bands and builds a
   boundary-local fine job index, recording jobs, plan bytes, peak bit
   storage, and how many fine-job edges satisfy `cont == 0` and
   `run_base % 1024 == 0`;
3. reports whether every group can be made whole-job and whether the resulting
   plan is smaller than the rejected O(rows) descriptor order.

It must **not** claim removal of the initial O(rows) byte scan.  If the
operator requires that removal too, the first decision is whether to approve
the boundary-m1-fragment format work above; current Wires/carries cannot
provide it.

## Evidence status

* Dense/exact successor indexing and null-slot slices: proven in
  `../successor-select/`.
* Canonical invariance under **grid-cut movement**: proven for K=4 alternate
  and K=16/K=64 base/alternate in `alternate-cuts/` with direct `cmp`.
* Uniform job-aligned partition: 189,492 jobs, 33,086,696-byte plan, 100
  aligned candidates; Wires scans complete with no duplicate job expansion;
  final exec/SHA **INCOMPLETE** (18/64) in `job-aligned-incomplete/`.
* Non-grid assembly: **INCOMPLETE**, not run; the refusal/format constraints
  are the code-level result above.
* All-job ordinary permutation/head-rank census: **INCOMPLETE**; only the
  measured job-17/fuzz samples in `order-census-*.stderr` are claimed.
