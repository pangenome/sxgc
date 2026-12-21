# THE ONE-DAY PLAN — a bounded, parallel, streaming machine

> **Live execution tracker:** [`docs/one-day-roadmap.md`](docs/one-day-roadmap.md) tracks
> the current scoreboard, active lane, and queued optimization order. This file is
> the architecture/target document and historical append log.

Working plan, 2026-12-12. This supersedes ad hoc tuning. It is a plan to
prove or falsify a one-day 1.31 TB build; it is not a claim that the
machine exists yet.

## Implementation evidence, 2026-12-12 (append)

The first two prerequisites are now measured and linked; the one-day claim
remains open.

- **Compact cross-process contexts landed.** `--shards` no longer retains a
  whole below-support tree per range. `set_window`/`fold_window` carry only
  supported nodes plus boundary paths, and `FoldAcc::fold` uses the same
  compact semantics. Canonical 100 MB pin exact at K=4, and canonical 1 GB
  pin exact at K=16 (`5aa10baceb00…`), with a 100.9 MB final context
  accumulator instead of 30.8 GB. Receipts:
  `gates/receipts/pfp-scale/compact-context-100m/` and
  `gates/receipts/pfp-scale/compact-context-1g/`.
- **The row producer is now the measured wall.** At 1 GB, K=16 and 32
  emitters, a 4 GB arena produced the exact product in 382.54 s with 5.0 GB
  parent max RSS. The same binary at 48 GB took 411.81 s with a 45.09 GB
  arena; in that configuration `pfp_rows` alone took 226.936 s and emitted
  7.37 B key comparisons / 1.61 B exact text comparisons. Filling the dial
  is not the answer, and row spools still cost 12 B/row.
- **Three parallel lanes are in flight:** exact row sorting/slot geometry,
  an LCP/context-byte census that avoids random `text.at(p)`, and removal of
  the 64-lane fixed-array ceiling. The last lane is explicitly required to
  report the per-lane Marks cost; simply adding 256 corpus-sized marker
  arrays would violate the invariant.
- **The 10 GB rung remains unrun on this stack.** It starts only after the
  row/context candidates land and the canonical 1 GB result is reproduced.
  No 100 GB launch and no quiet-window latency claim is unlocked by these
  measurements.

## Implementation evidence, later on 2026-12-12 (append)

- **Wide lanes are now mechanically real, but not yet a scale claim.** The
  fixed 64-entry arrays are gone; `-j`, `--shards`, scanner and consumer
  bounds are 256. `pfp_wide_lanes.py` executes 65, 128 and 256 lanes and
  shard fan-out, including a 256-band request clamped to a one-job plan, and
  the canonical 100 MB pin passed at K=4, K=64, and K=256. `Marks` accounting
  is printed per lane and in total: at the 1 GB geometry it is 4,036,088
  bytes per lane (about 0.99 GiB at K=256), so production K must be priced
  from this mutable per-lane state, not chosen as "all 256 CPUs are free".
- **The first wide rung is exact but only modestly faster.** At 1 GB,
  K=64, `-j64 -m4G --range-summaries`: canonical pin, 335.68 s wall, 4.98 GB
  parent max RSS, pfp_rows 180.02 s. K=256 plumbing exists; a sweep is in
  progress, but a 1 GB result is not being extrapolated to the Pile.
- **Shared-prefix suffix compares landed.** `cmp_from` lets `order` and the
  row-grouping paths skip the `known` prefix already shared by every key in a
  job. `XSA_PFP_SUFFIX_CHECK=1` independently verifies both the premise (all
  job spans share `known`) and full-vs-suffix order; canonical 100 MB checks,
  wide-lane checks, and the 1 GB canonical pin passed. At K=64 the first
  same-geometry 1 GB run improved pfp_rows from 180.02 s to 174.99 s and wall
  from 335.68 s to 329.40 s; this is an exact small win, not the missing
  one-day factor.
- **LCP sideband is the prescribed context fix.** The census found 71.029 %
  of adjacent row pairs already share 9 bytes; a depth-8 feed plus
  continuation need only 0.8049 B/row beyond the previous prefix versus
  9.0000 B/row read randomly. The `XSA_M20_LOOKUPS=carry` prototype is exact
  at 100 MB and cuts context feed time, but it is opt-in because its bucket
  pass has no proven end-to-end win. The production route is to emit the
  LCP-delta bytes from `pfp_rows`, where suffix bytes already exist. Receipt:
  `gates/receipts/machine-law/context-lcp-carry/`.

## Implementation evidence, 2026-12-12/13 night (append)

- **The two wide-K serial tails are repaired and measured.** Balanced
  adjacent-window merging cut the K=128 context fold from 140.06 s to
  4.04 s. A max-heap sweep replacement cut the same K=64 row stage's
  `expand_pipe_s` from 111.94 s to 52.67 s; a randomized 2.4 M-advance
  oracle proves the heap and scalar sweep transitions identical. Receipt:
  `gates/receipts/pfp-scale/balanced-heap-1g/`.
- **Best represented 1 GB shape:** K=64, `-j64 -m4G`, canonical
  `5aa10baceb00...`, about 187–198 s depending on the shared-host window;
  5.0 GB parent max RSS, 100.9 MB final context accumulator, 4 s flat
  balanced fold. K=128 is similar (187.67 s); additional shards are no
  longer compounding the fold. K=256 mechanics are tested on fixtures but
  are not being mistaken for a large-corpus memory shape.
- **The 10 GB run is in progress** at K=64 `-j64 -m40G --range-summaries`
  against `5f133df3...`. No 100 GB launch follows unless that exits exact
  and the per-stage shape remains within the scratch and memory budget.
- **Next implementation seam:** row forwarding/group metadata is still a
  serial per-band/per-run cost, and route/index construction is visible
  beside row sorting. The next design pass must make band row files and
  per-band summaries independently writable/composable, rather than
  pretending more shards fixes a serialized producer.

## 10 GB result and the assembly correction (append)

The K=64, 64-shard pyramid is exact at 10 GB
(`5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`) but
its first full wall was **2,945.27 s (49.09 min)**, not a one-day pacing.
Stage census: parse 45.7 s, vocab 373.7 s, pfp_rows 1,647.0 s, range
contexts/writers 286.9 s, balanced fold 29.0 s, assembly 357.0 s. Row-sort
comparisons grew superlinearly (75.21 B key / 19.84 B text at 10 GB versus
5.03 B / 1.10 B at 1 GB), and the 120 GB row spool is the expected
12-bytes-per-position scratch. Receipt:
`gates/receipts/pfp-scale/balanced-heap-10g/`.

The assembly stage exposed a shape-selection bug: because the 1.25 GB χ
bitmap fit the 40 GB grant, `chi_witness::select` chose a random bitmap and
spilled 2.68 B positions into it, costing 357 s. Global bucket sorting took
the same 356 s because ingestion/sort is per value. The replacement sorts
each shard's χ fragment independently, then performs a bounded 64-way range
merge into storage-ordered replay parts. Exact 10 GB assembly fell to
**100.26 s**, with the same container bytes and a 21.5 GB peak in the
40 GB-grant geometry. Duplicates and fanout 1..256 are fixture-tested.

This does not clear the rung by itself. The 10 GB full build is being
re-run on the final commit; no 100 GB launch follows a mere byte-pass.
The row sort's superlinear comparisons, vocab, context lookup, and the
external-memory form of the sorted union are the next gating work. Current
full-stack pace is still roughly four days at Pile scale if these stages
scaled linearly, and they do not.

## Final-tree 10 GB rung and contention stop (append)

The full 10 GB build on `e3f2dafb` completed exact:

```
5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7
```

It ran with all integrated fixes: heap sweep, balanced fold, automatically
selected bucket vocab (111.924 s), and sorted-fragment assembly (162.294 s
in this window). **The full wall was 3,412.25 s with load average
289.14 / 305.22 / 268.16 at completion.** That wall is an upper bound, not
a performance headline and not evidence of a one-day pace. The operation
counts are the same as the earlier exact 10 GB run; isolated A/Bs remain the
valid comparisons (vocab 373.686 s -> 102.87 s; assembly 356.98 s ->
100.26 s). Final-run logs, identity, and load are in
`gates/receipts/pfp-scale/balanced-heap-10g/final-v3/`.

Therefore the 10 GB byte gate is green on the final code, but the timing
ladder is not green and **100 GB is not being launched from a contended
window**. Before that launch:

1. land the context sideband or document why it cannot be made
   resume-safe without a row-file repass;
2. replace the row sort's superlinear exact-text fallback, not just its
   constant factor (the rejected 16-bit tail did the latter at 10 GB);
3. make the sorted χ union external-memory so it does not silently fall
   back to a corpus-sized random bitmap at Pile scale;
4. rerun 1 GB/10 GB and only then decide whether 100 GB can answer a
   one-day question rather than merely produce another large artifact.

## The parallelism gate (append)

Byte identity and bounded memory are not sufficient. A stage that uses 0.7
of a core, stalls on random I/O, or hides a serial merge tail is not a
one-day building block even if its output is exact and its RSS is bounded.

The acceptance measurement is per stage, not the build's total wall. The
reference width is the stage's CONFIGURED lane count L, not a universal
constant: occupancy is CPU_time / (wall * L), with the raw CPU count beside
it. A 64-lane stage should be doing roughly 64 cores of useful work and a
64-lane stage downclocked to 8 should be judged against 8 (and the reason
for choosing 8 recorded). Scaling L must also show a speedup; a stage that
is serial at every width is not rescued by a small L.

- sample per-process/per-thread CPU time, runnable threads, context switches,
  major/minor faults, and bytes read/written; report the distribution, not a
  single average;
- prove that lanes/shards/ranges are simultaneously doing their share of
  work, removing a lane changes time predictably, and no mutex, pipe,
  forwarder, root traversal, or sink becomes the hidden serial path;
- distinguish storage-sequential I/O from random access. A sequential
  producer/consumer is allowed only when its bandwidth is measured and its
  control path is parallel; "the disk was busy" is not evidence;
- hold the same rule for vocab, route encode, row production, context, fold,
  χ union, m13 repair, and final assembly. A fast parallel island followed
  by a serial tail is still a serial stage;
- make the final schedule contain no unexplained single-core interval
  proportional to corpus size. A stage that cannot be parallelized must be
  replaced or given a named, bounded reason tied to an exact invariant.

Current status: **not met end to end.** pfp_parse has shown about 30 cores;
shard writers/contexts and the χ range workers run in parallel; balanced
fold removes the old serial prefix tail. But the full build still has
single-threaded producers, route/refine components, forwarder/group
metadata, vocab materialization details, and final container passes that
do not keep the requested lanes busy. Load average can explain a boundary
but does not satisfy this gate.

Until this census exists per stage, "the build took N seconds" is not a
one-day argument. Reject serial tails first, then re-measure throughput.

## The execution plan: occupy the requested width (append)

The next milestone is not a faster serial kernel or a larger lane count. It
is exact work decomposed so the configured lanes stay busy.

1. **Instrument before optimizing.** For every stage record wall, CPU-time,
   runnable/running threads, occupancy = CPU_time/(wall*L), context switches,
   faults, bytes read/written, and a timeline of low-occupancy gaps. L is the
   stage's own requested width, not a universal constant. A stage only
   graduates when its speedup tracks L and its occupancy remains high.
2. **Delete the row forward funnel.** Replace serial `go[r]` forwarding and
   the shared per-row summary walk with per-band row files plus compact local
   run tables. Prefix scans over run counts/offsets choose global m1-grid
   boundaries; each band then emits its group pieces into disjoint extents.
   Summary/carry composition must be exact and deterministic, not a hidden
   serial replay of all rows.
3. **Make route construction range-decomposable.** Partition roots/radix
   children into independent jobs and private output extents. Concatenate
   exact directories with prefix offsets. The serial per-root refine pass is
   a bug in the design, not an acceptable fixed cost.
4. **Parallelize vocab by source and target ranges.** Request sorting per
   source is independent; offset/payload extents are exact prefix sums. The
   bucket writer must use its streams as parallel work, not one host loop.
5. **Parallelize final container construction.** Encode member byte ranges
   independently into preallocated extents. Only directories, headers, and
   checksum/CRC composition remain, and those are O(ranges) work.
6. **Overlap stages with bounded queues.** A lane finishing a stripe feeds
   the next stage's stripe; the machine does not alternate all-hands CPU
   bursts with global barriers. If a stage cannot accept streamed work, that
   is the next API to change.
7. **Then, and only then, choose L.** Measure 8/16/32/64 lanes at 1 GB and
   10 GB, price memory and scratch per lane, and keep the width that sustains
   occupancy and one-day arithmetic. At 100 GB the same per-stage trace must
   still show L busy lanes; only then is the Pile decision meaningful.

Exact bytes and bounded memory remain non-negotiable, but after this point
they are necessary conditions, not evidence of progress. The pass/fail
question is: **what fraction of the configured lanes are doing useful work
right now?**

## The first full occupancy census (append)

`gates/receipts/pfp-scale/parallelism-final10g/` measured the exact 10 GB
run's process/thread CPU, I/O, faults, context switches, scheduler state,
and lane occupancy. The result is the baseline to beat:

- whole build: **17.37 cores, 27.1% of configured L=64**;
- only 6.7% of directly observed wall had >=51.2 cores running (3.61% of
  the full wall as a no-credit lower bound, because the early stages and a
  122.72 s gap were not sampled);
- pfp_rows: **19.917 cores (31.1%)**, including 326 s route, 399 s order,
  and 937 s expand/forward/cat;
- shard contexts: 39.92 cores (62.4%); shard writers: 30.57 (47.8%);
  assembler: **6.59 (10.3%)**;
- vocab is one serial process for 99.245 s;
- in the row tail, 73.48% of matched thread time was sleeping, dominated by
  futex waits, while runnable-but-descheduled time was 0.0045%. This is not
  a CPU-starvation story. It is serialization in our code;
- stage boundaries cost roughly 350 s in bracketing intervals (vocab→rows,
  rows→shard scheduling, shard pre-spawn setup, fold/trailer/package, and
  final publish). The assembler separately spends ~100 s in one-core
  output/copy/publish work.

The implementation order now follows the measured loss:

1. decompose row forwarding/metadata and remove barrier/futex/pipe sleeps
   (active private lane);
2. replace vocab's one-process writer with source/target range work;
3. make assembly member/copy/publish a parallel extent pipeline;
4. turn xsa's serial setup between stages into lane work and bounded
   hand-offs, so the whole machine does not intermittently collapse to one
   core;
5. rerun widths L=4/8/16/32/64 with the same census and require round-trip
   exact bytes + real wall scaling + high occupancy throughout.

A stage can be 100% busy on one core and still fail. The target is high
parallel occupancy at the chosen width **and** speedup as that width grows.

## Direct row admission: exact foundation, not a pass (append)

The opt-in `XSA_PFP_ROW_FUNNEL=direct` path is now merged as a research
foundation. It is separate from `parallel` (the transport candidate) and
from the unchanged default control.

What it proves:

- exact 100 MB canonical output and same-geometry 1 GB row/sideband bytes at
  L=16/32/64;
- final row/sideband extents can be written directly, without a full
  transport file or `.runs` file;
- rusage `oublock` roughly halves versus the transport candidate, consistent
  with removing that second full row stream;
- lane occupancy improves at L=64 from 41.0% (transport candidate) to 57.3%
  in the unpaired final-source diagnostics.

What it does not prove:

- the prepass repeats ordered expansion and adds CPU; L=16 was slower in
  the available diagnostics;
- each wave still has a prepass OpenMP join and a row-pass OpenMP join, so
  adjacent waves cannot overlap;
- 57.3% occupancy at L=64 is not the high-parallel target;
- the exact sideband hand-off needs backpressure and per-band scheduling;
- `--band-summary-glob` (the range-summary production path) still fails
  closed, so direct is not yet the production 10 GB route;
- a full direct 1 GB product build and the required same-geometry
  wait4/schedstat/load sweep remain to be run.

The next slice must keep exact direct writes and remove the per-wave barrier
or overlap the prepass and row pass across waves within a bounded grant.
Preferred integration is to compose the existing exact range-summary
cut/carry metadata so the extra row-opening prepass disappears from the
production path. Then, and only then, judge L=8/16/32/64 scaling and
promotability. A precise blocker is better than another queue-depth sweep.

## Direct fused waves on main: exact product, open occupancy (append)

The fused direct wave implementation is merged, and the production-shaped
1 GB range-summary build is now verified from merged `xsa` with a fresh
scratch and no tool override (receipt
`gates/receipts/pfp-scale/parallel-row-wave-pipeline/main-verify-1g-rs/`):

- full product: 846,903,896 bytes,
  `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`,
  exact in both ordinary and `--range-summaries` direct modes;
- `RANGE_SUMMARY_PREPASS rows_read=0`, so the direct Wires avoided the
  row-replay carry prepass;
- no full transport or `.runs` residue;
- final direct L=64 row-stage occupancy is **0.649**, improved from 0.573
  in the earlier, different-geometry diagnostic but still not >= 0.8. The
  full run averaged 29.85 cores at 64 lanes on a contended host, 46.6%;
- sideband hand-off is bounded at 16.8 MB (256 KiB per lane at 64 lanes),
  and direct writes are about 13.9 GB at 1 GB, not a second 12 GB row
  transport.

The remaining row bottlenecks are explicit: fresh-cut byte/run prepass
(overlapped, not eliminated), order/tie sorting, and roughly 10.3 s of
`expand_pipe_s` outside fused wave bodies at L=64. The range-summary path is
exact but scans final rows to compose Wires; reusing prior exact cut/carry
artifacts is not yet implemented and may not be necessary if the preparatory
work can be removed.

The next narrow gate is: eliminate or overlap those remaining serial row
costs at fixed geometry, prove the same direct row/product bytes, and run
only the smallest exact targeted width check needed to show sustained
occupancy. No more broad arm/width matrices. After the row stage is near the
chosen width, return to the still-serial vocab and final assembly stages.

## Direct order tasks: exact improvement, gate still open (append)

The recovered direct order/task-queue patch is merged as opt-in infrastructure.
It dynamically claims equal-k1 exact-tie batches and builds tile metadata in
the order tasks; control and transport sorting are unchanged. Validation is
in `gates/receipts/pfp-scale/parallel-row-order-target/`.

At the fixed 4 GiB / 1 GB L=64 geometry (129-file digest
`87472b028fdfb5aa395f46b1281e8708c078e441727c0c7e9c541fb806e22c31`,
4 GiB grant, `slots=88,559,113`):

- wall: 100.36 s -> **89.79 s**;
- CPU: 4,168.60 s -> 4,373.31 s (**+4.9%**);
- average cores: 41.54 -> **48.71**;
- occupancy at L=64: 0.649 -> **0.761** (gate not passed);
- order wall/CPU: 24.6851 s/957.03 s -> 20.5842 s/1,050.94 s;
- expand/pipe wall/CPU: 37.4462 s/1,719.89 s -> 30.4991 s/1,816.63 s;
- outside-wave tile-planning tail: ~10.3 s -> **0.0906 s**;
- L=16 confirmation: **0.8615 occupancy** (13.78 cores, 214.17 s). That is
  a narrower lane geometry, not a substitute for the L=64 gate or an
  absolute throughput win.

The L=64 result is exact. It removes the serial outside-wave tail, but
route remains 31.52 s at about 71.6% occupancy, the aligned/startup tail is
still present, order adds CPU and voluntary context switches, and the full
machine still has serial vocab/assembly stages. No quiet/one-day claim is
made.

Next narrow step: remove the route/aligned/startup serialization and reduce
task handoff overhead, while keeping useful work (not busy-wait) as the
numerator of occupancy. One fixed-geometry L=64 run decides whether another
exact increment is worth keeping; a broad matrix is not authorized.

## The target, in arithmetic

One pile has N = 1.31e12 byte positions. One day is 86,400 s, so
every byte position must be consumed at **15.2 M positions/s aggregate**
(row stream), and every other stage must fit the same budget.

The measured single-scanner emit rate is ~1.1 M positions/s. Therefore
the target decomposes as:

  16-32 independent scanners/streams, each at the current per-stream rate
  x removal of enough per-row random work to keep those streams fed
  x a scratch/IO budget that does not throttle them.

The target is not achievable by raising constants, adding heaps, or
replacing one serial stage with another. It requires both independent
range parallelism and sequential access in every lane.

## The invariant each stage must satisfy

> A stage reads O(1) sequential streams, writes O(1) sequential streams,
> touches no corpus- or dictionary-sized random-access structure per
> record, and reaches all of its bytes in storage order.

A stage may choose a different order by **writing an ordered stream**
(radix/bucket/sort), not by randomly indexing an output array. A
projection is proved by byte identity, not by inspection of its
algorithm.

## A. Make parsing a parallel producer, not a prologue

The current typed scanner is a correct one-scan prototype but is
single-threaded. Parallelize it without changing bytes:

1. **Text-range scan with trigger carry.** Split the raw text into
   contiguous ranges. Each lane scans its range plus the W-1 preceding
   bytes and enough trailing bytes to finish a phrase crossing the
   boundary. The boundary protocol must assign each phrase to exactly
   one lane: a phrase belongs to the lane containing its terminal
   trigger's last byte, and the lane inherits the previous trigger from
   the overlap. Emit only records owned by the lane.
2. **Ordinal bases by prefix sum.** Lanes count records; the prefix sum
   gives the first ordinal each lane writes into the global text-order
   tape. No global atomic counter in the hot path.
3. **Name in parallel by key range.** Partition typed records by the
   leading key bytes into bounded ranges; each lane sorts its ranges
   (in RAM or with deeper MSD recursion), computes local type runs,
   installs global type IDs from range prefixes, and emits the final
   `phrases.ref` and `vocab` parts sequentially.
4. **Vocab payload is a concatenation.** Each type's phrase bytes are
   already in the typed records; the type stream is written in lexical
   order, so the output vocabulary is exactly that stream plus the
   offset header. No raw re-read and no lexical-slot scatter.

The proof is: one raw scan, one typed stream, two projections
(text order and lexical order), and per-lane counts that sum exactly.

## B. Make the rank/inverse stages two projections, not an array write

A lift step needs two projections of the same records:

1. **rank order** for the next level / the final row stream, and
2. **text order** for the inverse permutation the next level consumes.

Both are emitted as streams. `lift_buckets` is already the shape for
the text-order projection; the final level must instead emit rows when
it is the final level. For a recursive level, the text-order projection
uses a bucket per target range; a bucket is buffered, and on drain is
written to its exact destination extent. There is no inverse-sized
anonymous arena, and a full text-position index is never updated one
random item at a time.

For every lifted record the invariant is exact coverage:

  routed == placed == emitted, every target assigned exactly one rank,
  every rank corresponds to its text position.

## C. Remove randomness from byte-row formation

The row stream for the suffix array is generated by the existing PFP
semantics but must no longer be a sequence of scattered lookups:

1. **Group-invariant metadata is hoisted.** Phrase length, phrase bytes,
   terminal flag, successor ID and predecessor bytes are constant
   across an occurrence group; they must not be re-read for every row.
2. **Occurrence order is already continuation-rank order.** For equal
   representatives, k-way merge the occurrence lists, not heaps over the
   whole corpus-sized rank space. The merge state is bounded by the
   number of tied lists in one group.
3. **LCP comes from adjacent state, not an RMQ per row.** The row stream
   is emitted in rank order, so any LCP that depends on the previous
   emitted row can use a monotonic window over the aligned LCP column;
   adjacent ranks use the direct aligned value. The aligned column is
   read once, forward, rather than probed through a tree.
4. **Predecessor bytes are the other side of an ordered cursor.** The
   previous occurrence's owned final byte is advanced as ranks increase;
   it must not be fetched through `ordinal`, `ids`, and `offsets` for
   every row.

The output is a row function in rank order, not a scatter to position
`p`:

  emit_row(p, h, predecessor_byte), rank = rank + 1

If a recursive level needs a text-order inverse, emit it via the
projection in (B), not by repeating an indexed array write.

## D. Turn rows into container fragments in parallel

The row stream is split into run-aligned ranges. A range is selected
only at an m1 grid run opening, so a range starts at a fresh run and
contains whole runs. Each range does all of its own work:

- m1/Huffman and payload/block bytes;
- m11 tail anchors at run indices divisible by 2^stride;
- m12 run starts, m13 per-symbol samples;
- m5 witness positions into its own text-range buckets;
- m20 context fragments in lexicographic order;
- m15 from a single ordered merge of map starts with row boundaries.

Ranges are independent because cross-range order is known: concatenate
run-aligned fragments in range order. Global quantities (run base,
block numbers, anchors) come from prefix sums over per-range summaries.
This is the part that currently reaches only ~1.1 M rows/s on one
scanner; it must reach ~15 M/s in aggregate with ~16–32 ranges.

## E. Assemble once, then stop

The assembler concatenates fragments, rebuilds member directories
sorted by ID, and computes member CRCs and the 64-byte header. It does
not rescan the row stream or any corpus-sized structure. For a
non-seekable output, only the header metadata is deferred or supplied
by the authenticated upstream prologue; no retry rewrites the body.

The `emit.checkpoint` journal belongs here too, so a long assembly can
resume from the durable container prefix instead of proving the whole
thing again.

## What must be measured at each rung

The ladder is the same for every change: 100 MB, 1 GB, 10 GB, then
100 GB, then the Pile. A rung is only green if **all** hold:

1. **Byte identity.** Container SHA and member bytes, including m5.
   No checksum weakening, no "expected" changes without decision.
2. **Page-touch accounting.** Each stage reports sequential bytes
   read/written and pages touched per output unit. A phase fails the
   design if touches grow with corpus size in a corpus-proportional
   random structure.
3. **Memory evidence.** Peak RSS and anonymous bytes vs the grant;
   `XSA_SHAPE` is logged; no hidden scratch high-water.
4. **Parallel scaling.** At the same input, 1/4/16/32 workers must show
   the stage's duration and CPU-time scaling. A serial scanner does not
   count as a pipeline.
5. **Resumable identity.** `XSA_IDENTITY` includes git, source digest,
   bundle and features; re-issue adopts only validated stages; no
   silent reruns (`no_receipt` is a bug).
6. **Honest wall clock.** No concurrent build or benchmark. The receipt
   records load average and other build count at measurement time.

## Current state (2026-12-12)

Verified components:

- one-scan typed parse, with byte-identical vocab and ordinal tape
  through 100,000,503 bytes and the 100,000,000-byte prefix;
- depth-first segment drain: 1,006 -> 319 live paths at 100 MB;
- `phrases.ref`/parse/vocab projections via the typed bridge, including
  a tiny recursive full-container identity;
- destination-bucket lift and vocab writers, and χ range buckets, all
  byte-identical;
- resume receipts with escaped fields and a delimiter regression;
- identity/versioned installs and stale-source/feature refusals.

Not yet demonstrated:

- a complete row stream produced by the streaming lift/emitter at
  scale, with current bonus features that are actually enabled;
- parallel scan/name/lift/emit with linear CPU scaling;
- a one-day projection based on measured 100 GB wall and a verified
  parallel row emitter;
- the typed route beating the shipped route at 1 GB or 10 GB on wall
  (it does not yet; 304.83 s vs 240.7 s at 1 GB, 5,724.73 s vs
  3,387.45 s at 10 GB under different but recorded conditions).

The next code is at the row-formation seam, not in more radix knobs:
turn the existing ordered-lift loop into a rank-ordered row stream,
hard-code the parallel range boundaries and prefix counters, and gate
both byte identity and scaling. No further long 100 GB run happens
until the row stream itself is sequential and parallel.

## The implementation march (2026-12-12)

One implementation step at a time, each proven before the next starts.
The same model/reasoning setting is used for every worker, and each step
lands only after independent verification. Failed gates stop the next
step; a slow negative result is cheaper than another contaminated
100 GB run.

### Step 0 — an oracle independent of the builder

Build a test that compares the BUILDER-INDEPENDENT byte row stream for
a corpus, not just final containers. Produce the current pipeline's
row43 stream for the canonical 100 MB input and a small synthetic
corpus; freeze the digest in a fixture. Every later prototype must
match that digest before it is allowed to write a container.

### Step 1 — the ordered row stream

From the exact parse/vocab/rank primitives already qualified, write the
byte-suffix rows in rank order as a checkpointed stream, with no
corpus-sized inverse write at the final level. Prove the stream against
the row digest from step 0. Document which columns/capsules were
opened, how many bytes were read and written, and peak RSS. Keep the
implementation in a separate reference module, not the production
route.

**Gate:** exact row digest at 100 MB and on a dense-tie synthetic;
zero disagreements; no unexplained I/O amplification.

### Step 2 — make the stream parallel

Split row formation by lexical row ranges with run-aligned boundaries.
The boundary protocol is the hard part: each range needs the correct
starting run number, first run length/byte, LCP/predecessor state and
sample counters. Those come from a small prefix scan of the row stream,
not from a global single-threaded walk. Ranges write independent row43
fragments and a compact appendix of their own metadata.

**Gate:** concatenated fragments (or a deterministic assembly of them)
equal the step-1 stream digest; at least 4 ranges on one machine show
aggregate CPU scaling; no shared arrays except read-only maps.

### Step 3 — eliminate the row spool

Fuse range scanning into the container writers. A range consumes its
rows and emits m1 payloads, m11/m12/m13 samples and budgeted m5/m20
fragments directly. Each range writes its own file extents; assembly
is concatenation plus directory/CRC/header fixups. The target is zero
full-row spool around 100 GB and at the Pile.

**Gate:** exact member bytes at 100 MB and the canonical 10 GB pin;
per-range memory bounded by design; no corpus-proportional temporary
file; m5/m20 paths are the ranges' incoming order.

### Step 4 — parallel typed scan and name

Text-stripe scan with a trigger-carry protocol, then key-range parallel
naming. It reuses the radix tree but gives each lane a disjoint output
extent and uses prefix counts for global IDs and ordinals. This step
is deliberately early enough that its output can become the canonical
route if steps 1–3 meet their gates.

**Gate:** same vocab, refs and parse bytes as the current parser on
100 MB, 1 GB and 10 GB; aggregate scan/name CPU and wall scale within
the measured range; scratch and inode high-water logged.

### Step 5 — measure, don't predict

- 100 MB and 1 GB smoke: every member and full container exact.
- 10 GB: exact pin, wall and per-stage CPU/IO/RSS; compare against a
  matched-control ordinary build on the same box and configuration.
- 100 GB: only after 10 GB shows the expected parallel scaling and the
  scratch/IO plan fits the disk.
- The Pile: only after a 100 GB wall makes one day plausible, with the
  final binary's identity recorded at launch.

A step that misses a gate stays in its branch, with the failure
recorded. It does not become the next step's dependency.

## Course correction: the direct row writer is not the range-native program (append)

The target in sections D/E and steps 2/3 is a range executor, not a faster
way to write `rows.<k>` files. The current direct mode does not meet that
target. Its remaining seam is explicit:

```
pfp_rows prepass/row pass -> rows.<k> + sideband.<k> + optional Wires
  -> xsa_finish --summary-prepass (carry from Wires)
  -> per-range contexts/writers read rows.<k>/sideband.<k>
  -> assembly reads fragments and performs global directory/union work
```

`write_direct_summaries()` scans the final row files to build Wires; shard
contexts and writers then read those same row files. `--range-summaries`
removes the carry chain, not the row spool. Direct removes the extra
candidate transport, not the production row materialization. L=64 row
occupancy of 0.761 does not make that the one-day architecture.

### The program to build

A range-native route needs four things, in this order:

1. **A compact upfront assignment.** Existing `plan.jobs` gives global
   row-count extents before row bytes are emitted. Add a cheap parallel
   scan that supplies run counts and enough exact boundary/scan metadata
   to place the m1-grid cuts without retaining row files. A range must be
   selected by global row/run coordinates, not by independent raw byte
   chunks (raw chunks cannot know global suffix order).
2. **Exact final-group Wires from that metadata.** The current
   `rangesummary::Wire` machinery is the right carry/boundary format.
   `DirectGroupScan` and `direct_apply_scan` show that sweep/sample state
   can be applied from a compact per-range state-transfer summary. The
   missing proof is that per-job/per-tile scans can be composed exactly
   into the final cut groups, including runs that cross job boundaries
   and m13 sample ownership. The current implementation computes scans by
   reading final row files; that is the barrier. Boundary re-expansion
   must be bounded and reported explicitly.
3. **Range executors that never see a row file.** After cuts and carries
   are known, independent range jobs re-expand their assigned compact
   rows once and stream them directly into context/finish consumers.
   Each range writes its final group/carry/chi/trailer/context extents.
   Sideband metadata travels with the stream; no `rows.*`,
   `sideband.*`, `.transport`, or `.runs` files are permitted in the
   production fused route. Missing/corrupt work is re-executed from the
   journaled compact plan rather than replayed from row shards.
4. **Concatenate, do not re-sort the corpus.** Final assembly consumes
   per-range fragments and compact directory/CRC inputs in storage
   order. The existing compact context fold, balanced fold, m1-grid
   boundaries, and external χ range union are pieces of this; any
   remaining global run/row scan or serial member repair is still a
   blocker, not a rounding error.

The number of row-expansion passes is part of the gate. A
correctness-first implementation may use a planning/scan pass plus a
final context/write pass, but it must report expanded rows and CPU per
phase. Re-expansion is permitted only when the alternative is a
corpus-sized row spool, and the measured cost must be explicit. "No row
file" with an unexplained third full expansion is not a one-day pass.

### Gate for the range-native proof

Start at 100 MB and 1 GB, with the current direct/default routes as exact
oracles:

- full container and member bytes exact;
- no row-spool files named above in scratch, and no hidden equivalent
  under another name;
- a compact, hashed/journaled range plan with exact boundaries and
  carry/fix inputs;
- per-range independent final writes and aggregate CPU/wall scaling;
- exact resume/corruption refusal on the new journal shape;
- total scratch and expanded rows reported, so a replay is not mistaken
  for eliminated work;
- only after that, a fresh 10 GB exact rung. No 100 GB/Pile claim and
  no production default follows from a row-stage micro-win.

This is the same target as steps 2 and 3. The direct row writer and its
measurements are retained as oracle/A-B machinery; they are not evidence
that the row-spool elimination target has been met.


## Range-native 1 GB proof: exact shape, failed scale (append)

The private range-native checkpoint (`193d587a`, not a public mode) produced
an exact 846,903,896-byte 1 GB container
`5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`, with
64 groups and **no row/sideband/transport/runs spool**. Its plan, Wires,
carries, and journaled corruption/resume behavior are exact. This is the
first proof that the row-spool seam can be removed without changing bytes.

It is **not** the efficient machine. Independent executors currently rebuild
Route/Planner state and re-expand boundary jobs:

- plan: 218.68 s, 1,524.54 CPU-s;
- Wires scans: 416.82 s wall, **28,859.83 CPU-s**, including 260,552,287
  boundary job rows re-expanded beyond the logical 1,000,000,666;
- final generators: **28,690.08 CPU-s** plus 282.76 context CPU-s and
  118.11 writer CPU-s;
- total: **1,095.01 s (18.25 min)** on a loaded host versus about 159.61 s
  for the prior direct range-summary 1 GB route. CPU scaling from the 100 MB
  proof was 177x for Wires and 157.5x for final generation at 10x bytes.

Thus the no-row proof is exact but fails scale: independent range execution
must read a shared compact route/posting plan by job extent, not reconstruct
the whole Route/Planner in every group. Boundary-job re-expansion must be
replaced by exact segment reads. A larger-run launch or a default change is
blocked until this superlinear setup is removed and CPU grows roughly with
the bytes assigned to the range.

The next lane is accordingly narrow: shared/streamed route state and exact
segment reads first, then the 1 GB exact re-measurement, then integration
into the single `xsa build` entry with journaled refusal/adoption. The
separate private `xsa range-native` command is proof machinery, not a
second public product surface. Context still uses raw `XSA_M20_LOOKUPS=direct`
random lookups; bounded streamed sideband remains a separate requirement.


## Range-native scheduler checkpoint (append)

The shared route/planner barrier has been removed in the private proof: the
exact 1 GB container still matches `5aa10...`, route builds are constant, Wires
and final each expand backend jobs once, no whole boundary job is re-expanded,
and no row/sideband/transport/runs files exist. The work-conserving Wires
queue then removed lane-batch barriers; final group execution uses a
credit-driven slot pool with per-group data sockets and a dynamic worker
pool. The current private checkpoint is `a478a0f2`.

At 1 GB, Wires expansion reaches about 14.5 busy lanes of 16; complete Wires
is 189.87 s / 1,889.91 CPU-s, final groups 196.36-203.75 s / 2.30-2.31k
CPU-s, and total 583.64-591.77 s / 6.00-6.05k CPU-s. The 16-context sliding
window is within 1.4% of all-64 wall; group slots are reused on completion,
not on a batch boundary. Exact Wires, carries, groups, containers,
corruption/refusal and partial-group recovery are retained.

**This is still not a one-day or default result.** The ordinary direct
range-summary route was 159.61 s / 4,765.25 CPU-s and still materializes row
artifacts; the no-row route is slower in absolute wall and uses more CPU.
Remaining causes are explicit: a serial 29.64 s Wires scan/combine (plus
75.76 s of worker slot-wait in that phase), whole-group final work assignment
and its per-group cost imbalance/context coupling, three route builds, and
random-access `XSA_M20_LOOKUPS=direct` contexts. The next required shape is
one global ordered job/tile stream for final generation too, with exact
demultiplexing into per-group consumers, rather than assigning whole groups
to lanes. That must preserve exact bytes and bounded concurrency before the
1 GB gate is repeated. No 10 GB launch and no public default follows.

