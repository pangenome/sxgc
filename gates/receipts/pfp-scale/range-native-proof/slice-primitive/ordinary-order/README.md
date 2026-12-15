# Ordinary order / alternate-cut checkpoint

## Status

This checkpoint answers the ordinary-order question and records the exact
limits of the alternate-cut exploration.  The completed results are:

* `plan.visit` order is **not** key/suffix order; it is route posting decode
  order, and `Emit::order()` must sort it.  The ordinary singleton group
  sequence is a large, near-random permutation, not a compact run/delta list.
* Moving shard cuts between **m1-grid run openings** leaves the canonical
  100 MB container byte-identical for K=4, 16 and 64.  Completed SHA and `cmp`
  evidence is in `alternate-cuts/`.
* The fine job-aligned partition (`RANGE_NATIVE_PLAN_TARGET=1000`,
  `RANGE_NATIVE_JOB_ALIGNED_GROUPS=1`) produced a 189,492-job / 33,086,696-byte
  plan and did not complete final execution inside the 1,800 s experiment
  timeout.  Wires scans completed; only 18 of 64 final execs completed.  It is
  **INCOMPLETE** and is not claimed exact.
* Genuine non-grid/job-edge grouping was **not** assembled.  It is refused by
  the plan loader before Wires/assembly; the production codec/directory checks
  that enforce the same rule are listed below.

The previous dense/exact successor-range result is unchanged and is not
re-opened here.  The new evidence rejects the idea that ordinary order can be
removed by simply choosing different grid cuts or by uniformly refining every
job.

## Where ordinary order comes from

`Planner::visit(job)` calls `Route::visit(band)`, which decodes the route
posting stream in lane/page order.  For a filtered job it applies the band's
prefix/code predicate.  That is a descriptor-generation order, not the
lexicographic suffix order needed by rows.

`Emit::order()` gathers those descriptors and calls `sort_slots()`: four
16-bit radix passes on `k1`, followed by the exact comparator for equal-key
runs.  `k1/k2` are 16 bytes of the key after the job's `known` prefix
(big-endian, zero-padded), and `code` packs `(rank,offset)` (or the route
token).  Equal-key descriptors can still be reordered by the suffix
comparator.  Thus neither `plan.visit` order nor the packed key bytes are a
pre-sorted group order.

### Measured order, not a guess

`slice-order-census` maps each visited descriptor to its final sorted slot
index and measures the permutation.  For 100 MB job 17
(`order-census-job17.stderr`):

```
descriptors=1,029,776  groups=874,331
adjacent inversions=424,625  ascending runs=424,626
unit steps=36,070  in-place=0  max |delta|=1,029,330
group blocks=1,028,252 (descriptors of a group are not contiguous)
singleton groups=841,037
singleton adjacent inversions=339,999  ascending runs=340,000
singleton unit steps=37,772  in-place=0
```

The singleton sequence alone has 340,000 ascending runs.  A run-boundary,
delta, or inversion-list encoding is therefore still O(rows), and shared-group
descriptors are scattered across 1,028,252 blocks rather than appearing as one
contiguous group.  The earlier full-plan census supplies the corpus-wide
category counts (82,004,953 singleton groups, 2,997,238 small shared groups,
105,214 dense ordinary groups); the all-job permutation census and the
head-rank monotonicity check are **INCOMPLETE** and are not claimed.

## Alternate cuts: what changed and what is exact

`alternate-cuts/groups.txt` contains the actual group records for all runs.
For example, K=4 base versus the first alternate target:

```
base: g0 row=0        run=0         rows=25,602,544 runs=15,234,048
      g1 row=25,602,544 run=15,234,048 rows=24,689,390 runs=8,793,088
      g2 row=50,291,934 run=24,027,136 rows=25,424,276 runs=6,879,232
      g3 row=75,716,210 run=30,906,368 rows=24,284,294 runs=7,741,153
alt:  g0 row=0        run=0         rows=12,801,867 runs=7,223,296
      g1 row=12,801,867 run=7,223,296 rows=25,143,794 runs=11,876,352
      g2 row=37,945,661 run=19,099,648 rows=25,064,600 runs=8,332,288
      g3 row=63,010,261 run=27,431,936 rows=36,990,243 runs=11,215,585
```

Both are valid m1-grid run openings (`first_run % 1024 == 0`), and both
produce the canonical 91,598,584-byte container with SHA-256
`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`.
`alternate-cuts/cmp.txt` is a direct byte comparison of the completed K=4,
K=16 base/alternate and K=64 base/alternate containers: all five files are
identical.  `files.tsv` in each completed run has no row/sideband/transport/
runs spool.

This proves **grid-cut movement invariance**, not non-grid or arbitrary
job-edge safety.

## Non-grid grouping: refused; assembly not reached

Genuine non-grid/job-edge grouping was not assembled and is marked
**INCOMPLETE**.  The exact code constraints are:

* `range_native.cpp` plan group check (`load_plan`): every group after group
  zero must have `first_run % M1_BLOCK_RUNS == 0`, otherwise
  `range-native group extent` is refused before Wires.
* `compute_groups` and `compute_segments` enforce the same grid for generated
  groups/segments.
* `rows.cpp` router opens a group only on a run multiple of 1024 and refuses
  `--split-runs` off the grid (`rows.cpp:2181`).
* `stream_finish.hpp` requires `runs % 1024 == 0`, `carry.run_base % 1024 == 0`,
  and block end on the grid (`stream_finish.hpp:750,954,1134`).
* `xsa_finish.cpp` requires each group's local run count to be a multiple of
  1024 and the merged m1 directory to cover the global 1024-run grid
  (`xsa_finish.cpp:6862,6987`); m12 run-start samples and m13 repair metadata
  are defined on that grid.

So the exact assembly contract is: **a group must start at a fresh run whose
global run index is divisible by 1024 and must contain a whole number of
1024-run m1 blocks.**  Non-grid job edges cannot be used without changing the
m1 codec/directory format, not just the range plan.

## Expansion accounting (code-level and measured)

`cmd_plan` (`range_native.cpp`): for every job it calls `order()` and
`expand<2>` into `ByteBits`, then retains `p.jobs[j].bits` in memory for group
and segment construction.  This is one order plus one byte expansion per job,
n rows total.  It is transient row state: one bit per row plus per-job vector
capacity/allocator overhead.  It is not written to the plan file.

`cmd_wire`: `expand_interval()` re-runs `order()` + `expand<0>()` for every job
intersecting the group.  Boundary jobs are therefore expanded once per
adjacent group.  Summed `job_expanded_rows` from the completed scans:

| groups | run | logical group rows | job rows expanded by Wires |
|---|---|---:|---:|
| 4 | alternate target 1/2 | 100,000,504 | 104,205,937 |
| 16 | base | 100,000,504 | 116,572,053 |
| 16 | alternate | 100,000,504 | 117,663,793 |
| 64 | base | 100,000,504 | 173,434,145 |
| 64 | alternate | 100,000,504 | 182,112,255 |
| 64 | job-aligned target 1000 | 100,000,504 | 100,000,503 (INCOMPLETE final) |

The job-aligned Wires total is exactly n job rows plus the separately emitted
row-0 sentinel, so there is no duplicate job expansion in that scan.  That is
a partition/correctness result only: it is not independent-range evidence
because the plan still performs global row expansion for bits, the prototype
rebuilds Route in every scan/exec process, and final execution did not finish.

`cmd_exec` uses the same `expand_interval()` logic, so it repeats the same
per-job order/expansion for final row generation.  In the timed-out
189k-job K=64 run only 18 of 64 `RANGE_NATIVE_EXEC` logs completed; final
assembly has no SHA/cmp and is **INCOMPLETE**.  In the completed K=4/16/64
92-job pipelines, final exec/assembly completed and the canonical SHA matched.

## Why the 189k-job / 33 MB plan is not the answer

The uniform `RANGE_NATIVE_PLAN_TARGET=1000` experiment produced:

```
jobs=189,492  groups=64  segments=178,342  plan bytes=33,086,696
job records=28,802,784 B  group records=3,584 B  segment records=4,280,208 B
logical per-row bits=13,310,080 B (plus vector capacity/allocator overhead)
aligned job-edge candidates=100, enough for 63 cuts in this instance
```

Compare the ordinary 92-job plan: 16,536 B and 12,500,408 B of logical
per-row bits.  The fine plan's 33 MB is O(jobs), not a row permutation, but it
does not remove the corpus-wide row state or make the plan compact; `cmd_plan`
still byte-expands every row and stores one bit per row in memory.  The
prototype then rebuilds the large Route once per scan/exec process, so the
K=64 run timed out and is not evidence of independent range execution.

## Next step: local boundary refinement, not descriptor-order compression

The measured ordinary singleton permutation is incompatible with a compact
run/delta/exception encoding.  Compressing it into a descriptor index would
recreate the rejected O(rows) order (the 769 MB hybrid is still 85 million
entries), so that route is not recommended.

The useful escape is to keep the bulk of the route/job plan coarse and refine
**only near selected m1-grid cuts**, choosing cuts that coincide with refined
job edges.  Then each range is whole jobs and no boundary slice/order replay
is needed.  This is a local route/plan change, not a new row format.

The measured uniform refinement gives a concrete cost model for a local
prototype: each fine job costs 152 B of JobDisk plus about 24 B per segment
(33,086,696 B = 189,492*152 + 64*56 + 178,342*24 + 120, i.e. about 174.5 B
per fine job).  A local implementation must:

1. split only the route bands containing the chosen grid cuts;
2. choose/refine until each cut is a fine-job edge with `cont == 0` and
   `run_base % 1024 == 0`, preserving exact key order;
3. keep the rest of the plan coarse, so job/segment records are O(coarse jobs
   + K * boundary_refinement), not O(rows);
4. build Route once and share it across independent range workers (the
   current per-group process rebuild is the prototype's scaling artifact);
5. retain the one-time bit production only for the coarse planning scan, or
   replace it with a bounded per-band byte/run census, and account for it
   explicitly.

That implementation is **not present** in this checkpoint.  The measured
100-candidate uniform-refinement result shows that grid-aligned job edges can
be found, but local boundary-only refinement, its exact plan bytes, and a
shared-Route independent executor remain the next work.

## Bottom line (200 words)

Dense/exact successor enumeration is solved; ordinary order is the remaining
problem, and `plan.visit` does not provide it.  The route emits descriptors in
posting order, while `order()` sorts them into suffix order.  On the 100 MB
job-17 example, the singleton sequence alone has 841,037 entries, 339,999
adjacent inversions and 340,000 ascending runs; run/delta/exception encodings
are row-sized.  A compact descriptor-order index would therefore recreate the
rejected O(rows) permutation.

Moving cuts among m1-grid openings is safe: completed K=4, K=16 and K=64
assemblies are byte-identical to the canonical 91,598,584-byte container
(SHA-256 `ee8d83b1…570a9c`).  Non-grid groups were not assembled; the loader
and the m1 codec/directory reject them because groups must start on the
1024-run grid and contain whole m1 blocks.

A uniform fine-job plan can put cuts on job edges, but target 1000 produced
189,492 jobs and a 33 MB plan, still performs a global row byte expansion for
bits, and did not finish final execution.  It is not a compact independent
range machine.  The recommended next experiment is local, boundary-only route
refinement with a shared Route: split only bands near selected grid cuts,
require edge-aligned whole-job groups, and measure jobs/plan bytes/expansions.
Until that exists, ordinary independent slices remain blocked.

## Local-refinement feasibility addendum

`local-refinement-feasibility.md` traces the exact code dependency and returns
**NO-GO for removing corpus-wide ordered row expansion under the current
format**. Local refinement can avoid duplicate boundary expansion and can
avoid retaining corpus-wide bitmaps by discarding per-job bits after a
run-count pass, but it cannot bootstrap global `run_base` or the selected
1024-grid openings from route metadata: `Load` has only descriptor/row counts,
and Wires/range summaries are outputs of the ordered row pass. A streaming
planner can keep only O(1) state per job, but it still scans every row once.
The addendum also specifies the unimplemented, separately gated boundary-m1
fragment format that would be needed for non-grid groups, including m12/m13
and carry implications. Next smallest experiment: boundary-local planning
with shared Route and explicit jobs/bytes/bit-storage accounting.
