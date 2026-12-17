Implemented a read-only architecture review of Route construction, capacity scaling, and range planning. **Recommendation: decouple the Route construction target from the execution arena, replace digit-by-digit posting redistribution with bounded multiway partitioning, and separate execution batches from published ranges.** Larger fixed grants are useful experimental controls, not a complete Pile solution.

Changed files: none.

Validation: inspected the current source at `5cae8d72`, M3–M5 receipts, and the committed 100 GB in-progress snapshot; calculated capacity and refinement bounds directly from those records. No builds, benchmarks, live gate access, or corpus reads.

## 1. What the current algorithm actually does

The important distinction is between a **descriptor**, a **Route band/job**, and a **published range**.

- A descriptor is one owned offset of one distinct phrase. Its weight in rows is that phrase's frequency.
- Route partitions descriptors into lexically ordered bands. Normally each band becomes one independently sortable job.
- The boundary-fragment planner groups whole jobs into published ranges. A range can contain many jobs.
- A job must fit its arena or use the exact-tie/refinement machinery. A range need not fit: oversized ranges use a second ordering pass.

Relevant source:

| Seam | Behavior |
|---|---|
| `xsa/src/build_pfp.rs:330–392` | Default `groups=min(512,max(1,n/6,250,000))`; up to 64 lanes; grant capped at 1 GiB/lane; requested descriptor target bounded by 256 Mi. |
| `xsa/runtime/pfp/range_native.cpp:485–561` | Builds View, computes preliminary slots, clamps target to ¾ slots, constructs Route, recomputes slots against actual metadata, then prepares the planner. |
| `xsa/runtime/rolling/finite_route64.hpp:73–218,230–343` | Two-digit census, packed root bands, EF posting distribution, DFS refinement of heavy prefixes, extent reuse. |
| `xsa/runtime/rolling/finite_route_bits.hpp:8–117` | Exact posting shape, buffered EF encode/decode, virtual rank-page index. |
| `xsa/runtime/rolling/finite_emit_refine.hpp:29–83` | Fit-only fast path; otherwise local filtered rescans with a two-split guard and exact-key handling. |
| `xsa/runtime/rolling/finite_emit64.hpp:380–465,504–523,680–713` | Continuation-rank merge, exact windows, real arena budget and final slot fit. |
| `xsa/runtime/pfp/range_fragment.cpp:3092–3228,5469–5490,5690–5995` | Row-quantile job-edge cuts, descriptor seam probes, retained batches and oversized-range replay. |

### Route is already file-backed

This is not a missing `mmap` optimization. The current disjoint Route:

1. Divides parse ranks among worker stripes.
2. Counts owned dictionary offsets by their first two finite-key digits, using END=0 and byte+1 otherwise.
3. Packs adjacent occupied cells by **descriptor count**, not row count.
4. Encodes monotonically increasing per-stripe virtual offsets using Elias–Fano.
5. For every oversized prefix, decodes its posting streams to count the next digit. If it splits, decodes them again and rewrites child streams.
6. Retires the parent extents only after children finish.
7. Repeats until the bucket fits or the finite key is exhausted.

Seven digits form one 63-bit word. Crossing a word boundary retains a witness of the previous prefix, not a new independent routing pass. `PFP_RADIX_EXTEND w=616` therefore means **616 digits of prefix refinement**, not 616 full-dictionary traversals.

Unary paths avoid rewriting, but still decode and classify. A path with one dominant child and two tiny siblings pays for a full rewrite at every digit.

The posting file is already private and immediately unlinked; resident memfd is optional and charged. For the current disjoint path, `posting_cap` is **diagnostic, not an enforced disk budget**. Root opening checks available filesystem capacity; refinement accepts growth up to representable offsets and actual filesystem success. This is not a Pile admission policy.

## 2. Why the deep refinement happens

The M5 snapshot establishes:

| Quantity | 10 GB M5 | 100 GB M5 checkpoint |
|---|---:|---:|
| Phrase occurrences | 318,164,488 | 3,181,334,488 |
| Distinct phrases | 234,472,723 | 2,062,573,925 |
| Owned descriptors `D` | 9,129,290,112 | 84,966,237,833 |
| Preliminary slots | 18,243,776 | 18,243,776 |
| Effective target `T` | 13,682,832 | 13,682,832 |
| Root posting extent | 12.265 GB | 120.859 GB |
| View scratch | 7.437 GB | 74.364 GB |
| Maximum depth | 109 | ≥616 |
| Final bands | 1,247 | Not yet established |
| Final posting extent | 14.174 GB | Not yet established |

The archived 100 GB invocation explicitly requests 100 million descriptors; the current public formula requests 268,435,456 at that size. **Both clamp to precisely the same target.** Raising that request alone has no effect.

### The heavy-prefix evidence

From `gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/m5-lane-series/100g/in-progress/stages.stderr.snapshot`:

| Depth | Parent descriptors | Largest next child | Child ranges |
|---:|---:|---:|---:|
| 7 | 1,124,220,407 | 1,042,466,306 | 9 |
| 14 | 727,659,464 | 693,998,232 | 5 |
| 28 | 431,677,025 | 418,990,489 | 3 |
| 70 | 190,651,780 | 188,299,688 | 3 |
| 140 | 100,812,289 | — | — |
| 525 | 18,224,293 | 18,165,458 | 3 |
| 609 | 14,058,970 | 14,016,970 | 3 |
| 616 | 13,767,807 | 13,726,844 | 3 |

At depth 616, the next child retains **99.70%** of the parent and is still over target. There is no reason for a geometric decay assumption. This is consistent with long repeated-prefix runs, but the snapshot does not identify their bytes; confirm with prefix-class instrumentation rather than asserting that they are spaces or hyphens.

I extracted 190 logged extension parents, all with more than one child range. Their summed descriptor mass is **11.763 billion** at the logged extensions alone.

A stronger bound follows from the tree:

- The first logged depth, 7, entails at least six classifications from the two-digit root through the next digit.
- Each subsequent logged depth entails another seven classifications for its surviving descriptors.
- Distinct parents at the same depth have disjoint descriptors.

Thus the committed partial snapshot already proves at least

\[
6\sum_{w=7}d_w+7\sum_{w\ge14}d_w
=79,530,862,676
\]

refinement descriptor visits, **excluding** root census/distribution, unlogged branches, and the additional distribution decodes on splits. The principal 88-entry depth ladder accounts for at least 56.54 billion of these visits. This establishes a substantial work problem independently of any uncertain device-write attribution.

The M5 10 GB full record reports 12.773 billion refined offsets, 16.115 GB of census posting reads, and a 242.09 s Engine/Route build. Its 100 GB checkpoint reports approximately 2 TB cumulative writes and 171 GB helper RSS, predominantly file-backed. Neither cumulative writes nor RSS equals live Route extent or anonymous arena memory.

**Timing qualification:** the helper's `RANGE_FRAG_ROUTE_BUILD` timer includes `from_parse` View construction and alignment. The receipt separately identifies roughly 37 minutes of serial View work. The checkpoint does not establish a completed radix-only time or final posting peak.

### Worst case

For visited parent set \(P\), split parents \(Q\), and compressed posting size \(E(p)\):

\[
\begin{aligned}
\text{classification work} &\sim 2D+\sum_{p\in P}d_p+\sum_{p\in Q}d_p,\\
\text{posting reads} &=\sum_{p\in P}E(p)+\sum_{p\in Q}E(p),\\
\text{posting writes} &=E_{\rm root}+\sum_{p\in Q}\sum_{c\in children(p)} E(c).
\end{aligned}
\]

Those are logical payload terms, separate from cursor spills, filesystem allocation, writeback and device traffic. Current `census_posting_bytes` includes histogram reads, not both reads of a split. `transferred` sums final streams, not cumulative construction writes.

A comb-shaped radix tree with small side branches can incur \(\Theta(DH)\) visits and posting traffic at depth \(H\), quadratic if \(H\) grows proportionally to the heavy mass. Reusing extents bounds simultaneous storage better than cumulative traffic; it does not cure that recurrence.

## 3. The second cliff: flat metadata and capacity

The actual `RowsFloor` budget at 64 workers is approximately:

\[
G \ge F + (48+64\cdot8/63+60/1536)S
       +(48+64\cdot80)B + P_{\rm resident},
\]

where:

- `S` = final slot capacity;
- `B` = number of bands, assuming one layout per worker stripe per band;
- `F ≈ 49.054 MB` = fixed floor including margin, planner, pipes, radix controls and fixed tile terms;
- `48S` = two 24-byte slot arrays;
- `8/63` = approximate bytes per rank for the hierarchical Marks window;
- `5,168 B/band` = one 48-byte band plus 64 × 80-byte layouts.

This reproduces the measured preliminary capacity within rounding. At 10 GB, 1,247 bands cost 6.44 MB and reduce capacity to the measured 18,129,124 slots.

At 100 GB, even perfect target packing requires **6,210 bands** at 13,682,832 descriptors. That already costs 32.09 MB in final metadata. A plausible 12,420-band geometry costs 64.19 MB. Construction additionally holds old, pending, child and final metadata simultaneously; the partial snapshot already reports a 98.66 MB Route floor.

At this geometry the final slot capacity drops below the current target at approximately **49,570 bands**. The ¾ preliminary clamp is therefore a margin, not a proof.

### Pile sensitivity

Use 1.31 TB = 13.1 × 100 GB as a sensitivity only:

- `D ≈ 1.113 trillion`, `m ≈ 41.675 billion`, `k ≈ 27.020 billion`.
- At the current target, at least **81,348 bands**, costing 420.4 MB even with ideal packing.
- Remaining slots are about **10.76 million**, well below the 13.68 million target.

The general fit-only obstruction is stronger. Since \(B\ge D/S\), ordinary fit-only execution needs

\[
G-F\ge aS+bD/S \ge 2\sqrt{abD},
\quad a\simeq56.166,\quad b=5168.
\]

The present 1 GiB floor can therefore cover at most approximately **904 billion descriptors** in an ideal flat 64-stripe fit-only design. The projected Pile exceeds that even before packing inefficiency, construction duplication or additional workspace. Its ideal minimum budget is about 1.186 GB at the optimum slot size.

This is a conditional mathematical obstruction to the present layout, not a proof that the actual Pile has that descriptor count or that all possible PFP implementations fail. Exact oversized ties are special cases, not a general escape.

Also, `LaneEngine` invokes `prepare` on every lane. A non-fit planner can consequently repeat its filtered planning work across lanes rather than share one finished plan. The redesign must make the plan immutable and shared.

## 4. What a larger fixed grant buys

Holding 64 workers and ignoring final metadata for this sensitivity:

| Grant/lane | Approx. preliminary slots | ¾ target | Largest logged 100 GB depth still above target | 64-lane grant |
|---:|---:|---:|---:|---:|
| 1 GiB | 18.24 M | 13.68 M | 616 | 64 GiB |
| 2 GiB | 37.36 M | 28.02 M | 399 | 128 GiB |
| 4 GiB | 75.60 M | 56.70 M | 231 | 256 GiB |
| 8 GiB | 152.06 M | 114.05 M | 119 | 512 GiB |

These are threshold crossings in an existing partial trace, not predicted complete runs. With the archived explicit 100M request, the 8 GiB target would instead be capped at 100M, leaving a logged depth of 140 above target.

The M3 10 GB record is a useful independent comparison: 4 GiB grant, 32 workers, 50M target, 297 bands, depth 25, 5.714 billion refined offsets, and 12.099 GB posting peak. It is not a controlled M5 comparison.

Proposed controls:

- **Same aggregate arena budget:** 64×1, 32×2, 16×4 GiB with the Route worker team held at 64. This isolates the choice between lane concurrency and job size.
- **Same concurrency:** 64×1, 64×2, 64×4 GiB, only if the anonymous, file-cache, consumer and spill headroom are explicitly admitted.
- **Plan-only first:** the existing internal `--range-native-plan`, grant and target controls can measure much of this without running the whole product.

The best practical short-term control is 2–4 GiB/lane. Do not silently turn 256 GiB of lane grants into the default. Even 8 GiB/lane cannot guarantee all 512 ranges are retained at 100 GB.

## 5. Proposed bounded Route design

### A. Budget first, partition second

Introduce a distinct, explicit **shared Route workspace**, not one included implicitly in every lane's slot calculation.

Determine before construction:

1. Lane count, arena bytes, real per-lane Marks, tie merge workspace, and margin.
2. Shared View controls, Route worker count, maximum active physical shards, encoder fan-out and buffers.
3. Maximum resident band/layout directory pages, plan cache and active leaf descriptors.
4. Hard live scratch cap and separate cumulative temporary-write cap.

Compute `S_safe` from this resource declaration with checked arithmetic. Use `T_final≤S_safe` for ordinary sortable leaves. Keep the execution cap fixed even as the corpus grows.

Currently the general `RowsFloor` conservatively charges worker-count Marks/radix terms in every preparation, while a `LaneEngine` owns one lazy Marks instance. Conversely the wide-tie `bstreams` and heap vectors can consume approximately 32 bytes per live tie stream before allocator growth, outside the explicit `RowsFloor` equation. Audit both before reclaiming any supposed slack. A bounded arena or rank-window fallback for large ties is necessary for a true anonymous bound.

### B. Two-phase plan with exact multiway splitting

**Phase 1 — census and fence discovery.**

- Traverse `phrases.ref` and `vocab` directly in lexical type-ID order. They already provide owned stride, frequency and lexical offsets. Rank intervals can be derived from frequency prefix sums.
- Count exact `(descriptors, rows)` for the two-digit roots, as today.
- Build bounded candidate fences within deficient roots, using regular samples or a bounded pilot histogram. Candidate splitters are hints only.
- For the problematic dominant branch, use a **bounded lookahead first-divergence histogram**. Given a certified common prefix and candidate continuation of up to e.g. 64–256 digits, classify each descriptor by first deviation, lower/higher character, finite END, or complete lookahead match.

This last method is particularly suitable for the observed comb. Around a candidate prefix, lower deviations sort in increasing divergence depth; higher deviations in decreasing depth; the matching central subtree lies between. Pack consecutive bins by exact counts. A large side bin gets its own bounded refinement. A long common continuation makes progress by a block rather than a digit.

It skips unnecessary posting rewrites **without assuming** that all prefixes are repeated spaces or that samples prove capacity. A single-bucket lookahead that does not cover the key advances only the proven common prefix; arbitrary splitters need exact range membership and a conservative `skip()` depth.

**Phase 2 — exact count and materialization.**

- Count every candidate interval exactly, retaining row mass and descriptor mass separately.
- Accept ordinary leaves only if `d≤S_safe`.
- Encode each final posting directly when feasible.
- Gather unresolved cells into parent-local streams and refine those alone. Avoid a new full dictionary pass per deficient band.
- If an interval consists entirely of one complete finite key, route it to the established successor-rank exact-window path. Never split it by arbitrary descriptor ordinal.
- For nonexact residuals, run bounded, parallel parent-local splitting with explicit progress and work limits. Refuse with the measured offending cell and required grant if no admitted representation fits.

A sample fence is not a capacity proof. Neither is the current `REFINE_PASSES=2` guard a general solution for arbitrary Pile distributions.

### C. Shard posting *metadata and active work*, not suffix order

Use two independent dimensions:

- **Lexical superband:** contiguous ordered keys, containing many execution leaves.
- **Physical source stripe:** bounded consecutive type/rank blocks used to encode monotone postings.

The final ordered directory should identify superband extent, leaf count, total `d/rows`, and compact per-leaf stream locations. Store the full per-stripe layouts in a file-backed directory; pin only the active superband pages and per-lane cursors. An immutable shared job directory replaces repeated `LaneEngine::prepare` planning.

For example, 4,096 active leaves at today's 64-stripe layout cost 21.17 MB rather than several hundred MB or more. Charge the transient construction directory separately. A fixed active window breaks the \(bD/S\) resident-memory term.

Bound encoder fan-out. Today's full `PostingEncoder<512>` has two 4 KiB buffers plus control. A 64-stripe × 512-destination fan-out costs about 271 MB. Allocating one such encoder per stripe per 160,000 leaves would cost tens of GB. Use one or two levels of fan-out and retire the first-level extents incrementally.

When a parent is encoded into multiple worker-local runs, concatenate the runs in rank-stripe order or store their explicit sorted extent list; do not concatenate EF bitstreams with incompatible universes as if they were one stream.

### D. Make “file-backed” mean bounded access

`View::word(rank)` currently uses ordinal → parse ID → vocabulary offsets, plus successor lookup. Repeating that sequence for each refinement digit is a poor nonresident access pattern.

For construction:

- Recover the lexical type ID from `head` rank/select or directly from the frequency census; retain bounded stripe-local ID/rank cursors.
- Traverse each active set of EF streams in monotone source-block order.
- Batch descriptors by source block, classify against bounded fence tables and distribute with buffered writers.
- Co-schedule several deficient parents in a source-block sweep where it avoids reading the same vocabulary pages separately for each parent.
- Keep source blocks and posting buffers explicitly budgeted; record distinct pages, major faults and actual device bytes. `MADV_RANDOM`, mmap and low anonymous RSS are not evidence of adequate locality.

For execution, use bounded block caches and source-order gathers for finite-key and View data where possible. The remaining successor/LCP/RMQ access patterns require their own Pile locality measurement; a Route redesign does not solve all row-emitter random accesses.

### E. Parallelize the right unit

Current refinement is serial across DFS parents, parallel across stripes within one parent. Use a fixed task pool with byte credits:

- Large parents: split work across source stripes.
- Multiple smaller parents: independent tasks, subject to total encoder and working-set credits.
- One exact histogram reduction and deterministic lexical layout per parent.
- Preassigned nonoverlapping output extents; no unsynchronized shared free-list mutation.
- Publish results by lexical ordinal, never task completion.
- One shared immutable plan, not 64 independent filtered planner builds.

Parallelism alone cannot remove the critical dependency chain of hundreds of heavy splits. Multiway progress and bounded locality come first.

## 6. Range planning is a separate scaling problem

At 100 GB:

\[
D/512=165.95\text{ M descriptors/range}.
\]

Against 18.24M preliminary slots, even a perfect all-retained plan needs at least **4,658 ranges**, and more after metadata. At 512 ranges, no more than 11.0% of the descriptor mass can be retained, regardless of boundary choice. Therefore at least about 89% must be reordered if the current one-arena-per-range retention rule remains.

The M5 10 GB evidence already shows the trend:

- 280 retained and 232 nonretained ranges.
- Pass 1: 9.129B descriptor orders.
- Second pass: 5.265B descriptor orders.
- Total 14.394B, or 1.577× `D`.

At Pile sensitivity, 512 groups average 2.174B descriptors; even perfect packing would need over 61,000 preliminary-capacity groups.

**Do not simply raise the public group count.** There are independent scaling hazards:

1. `LocalWireComposer::step` (`range_fragment.cpp:4029–4060`) appends to `all_fixes` and copies its entire prefix into each `GroupCarry`.
2. Each fix is four u64 values. If `f` fixes are added per range on average, cumulative serialized fixes are approximately \(16fK(K-1)\) bytes, before carry bodies. The source also checks a maximum of \(2^{20}\) repairs when loading a carry (`stream_finish.hpp:167`).
3. The M4 512-range receipt records ~690 MB of carries. A sensitivity of 160 fixes/range gives ~670 MB at 512, ~64 GB at 5,000 and ~10.8 TB at 65,000.
4. Rust rewrites the group journal after each missing-group recording (`xsa/src/range_fragment.rs:665–675`), also potentially quadratic. Trailer folding currently supplies each path as an argument.

Recommended order:

- Immediately: keep the existing 512 published ranges and bounded parallel oversized fallback. Improve cuts using both rows and `d`, not just the first job edge above a row quantile.
- Next: separate execution microbatches from published group artifacts. Retain a bounded adjacent window of sorted jobs, compose the exact incoming carry in order with necessary lookahead, and replay from those slots before eviction.
- If increasing the number of externally visible ranges, first replace cumulative carry copies with a versioned immutable repair log plus prefix endpoints and bounded readers; batch or append journal updates, and use a manifest for tail folding.
- Preserve the exact M3 chi dependency. A run summary alone is not sufficient to generate exact chi. Single-sort execution still involves two expansions unless a separate correctness proof establishes a valid fused schedule.

## 7. Disk, traffic and memory model

### Exact EF ledger

For a stripe with virtual universe \(U\) and `d` entries, the current allocation is:

\[
E(U,d)=8\left[
\left\lceil\frac{d\ell}{64}\right\rceil+
\left\lceil\frac{d+\lfloor(U-1)/2^\ell\rfloor}{64}\right\rceil
\right],
\]

where \(\ell\) minimizes the underlying bit count. Empty streams use zero payload. Sum this over actual stripe/leaf counts, not an assumed constant compression ratio.

For average-case planning, total universe is bounded by

\[
V=32\left(m+\sum_{\rm types}\lfloor(\text{owned}-1)/32\rfloor\right)
\le32m+D-k.
\]

For \(B\) bands and \(W\) stripes a valid conservative final allocation upper bound is

\[
E_{\rm final}\le D(\lceil\log_2(BV/D)\rceil+2)/8+16WB.
\]

This follows by using one feasible common low-bit width for all streams; the actual selected optimum cannot be worse apart from the included word rounding.

At 100 GB with 12,420 bands this gives about **180.57 GB**. At the Pile sensitivity with 162,696 bands, about **2.922 TB**. These are final payload bounds for those chosen band counts, not predictions of fragmented construction extent.

For construction, reserve explicitly:

\[
E_{\rm live}\le E_{\rm committed}+E_{\rm unresolved}
 +E_{\rm active\ children}+E_{\rm fragmentation}
 +E_{\rm cursor/tail}.
\]

Use segment retirement or fixed block pools to enforce the fragmentation bound. Before allocating children, verify reservation and available space; `ftruncate` is not a physical reserve.

### Whole working disk

At 100 GB, the saved Route inputs total **218.371 GB** (`parse`, `inverse`, `phrases.ref`, `vocab`, histogram), the measured View is 74.364 GB, and the page locator is bounded at approximately 0.902 GB. The historical M5 10 GB artifacts are 40.258 GB. A 10× artifact sensitivity is ~403 GB. Add final output 69.147 GB and the illustrative 180.57 GB final postings: approximately **946 GB** before construction overlap, filesystem margin, extra assembly temporary data, raw corpus, oracle copy and front-stage scratch.

At a 13.1× sensitivity:

| Component | Pile sensitivity |
|---|---:|
| Existing column inputs | 2.861 TB |
| View scratch, with `n` width 6 and rank width 5 | 1.183 TB |
| Page locator upper bound | 0.012 TB |
| Illustrative final EF bound | 2.922 TB |
| Range artifacts at current 10 GB ratio | 5.274 TB |
| Output at 100 GB ratio | 0.906 TB |
| Conservative sum of listed terms | **13.16 TB** |

Some lifetimes and storage devices differ; a phase-by-phase, per-device high-water ledger can reduce the concurrent requirement. It cannot be inferred from the helper's `du` because important files are unlinked. The 100 GB checkpoint's free-space figures do not establish a Pile fit.

The View estimate explicitly accounts for width transitions: roughly `m × (2 rank-width + 3 position-width + 0.375)` bytes, besides rounding and phase-specific transient stride data.

### Proposed measurable construction targets

For a first bounded fan-out implementation:

- No unbounded parent rewrites: set a provisional limit of **three posting generations per descriptor**, with a separately counted exception/refusal path for unresolved cells.
- Final-only direct materialization writes roughly `E_final`; a two-level partition writes `E_coarse + E_final`. Under fixed maximum directory sizes, a three-generation bound is at most three times the per-generation EF bound plus declared padding, cursor and compaction charges.
- At the illustrative 100 GB bound, a three-generation payload ceiling is ~542 GB, substantially below the reported checkpoint traffic **if** counter attribution is comparable. At the Pile sensitivity it is ~8.77 TB. These are proposed engineering budgets, not measured wins.
- Keep the initial default execution pool ≤64 GiB; report any separate Route workspace explicitly. Alternative grant experiments must declare the changed aggregate grant.
- Count the base Engine, shared directories, lane arenas, tie heaps, Marks, queues, helper children, application buffers, file-cache working set and safety margin separately. Enforce an agreed whole-job cgroup limit and no swap for qualification.

Time remains conditional on CPU and IO:

\[
t \gtrsim \max\left(
\frac{\text{classification+decode work}}{\text{measured aggregate rate}},
\frac{\text{physical read bytes}}{\text{sustained reads}},
\frac{\text{physical write bytes}}{\text{sustained writes}},
\frac{\text{nonresident random requests}}{\text{sustained IOPS}}
\right)
\]

plus serial dependency phases. Publishing a linear extrapolation from 10 GB would be misleading.

## 8. Implementable versus unresolved

**Implementable without changing product semantics**

- Exact operation and scratch accounting.
- Larger fixed grant experiments.
- Shared immutable plan and separately budgeted paged band directories.
- Sequential lexical type census from refs/vocab.
- Parallel parent-local histogram and distribution.
- Bounded first-divergence lookahead and proof-preserving whole-key fence cuts.
- Capacity-aware job packing, preserving complete ties and the established two-pass fallback.
- Compact repair-log journal representation with versioned validation.

**Requires proof or empirical qualification**

- A uniform sublinear-depth or constant-generation bound for arbitrary adversarial finite keys. Sampling and ordinary lookahead alone do not establish it.
- A bounded-cost general fallback for giant nonuniform cells or exact successor-rank ties. Current exact windows can repeatedly scan the same posting.
- Pile descriptor counts, prefix skew, vocabulary locality and actual device working set.
- A safe single-sort microbatch protocol spanning open runs, exact chi, carry composition, sideband, checkpoint/restart and assembly.
- One-day Pile performance. At 1.31 TB the aggregate requirement is 15.16M positions/s for the entire end-to-end critical path; the 100 GB equivalent is approximately 6,595 seconds. A 2.5-hour helper checkpoint already exceeds that proportional budget before downstream work.

## 9. Ordered experiment and implementation plan

1. **Finish the current detached gate unchanged.** Preserve final logs, exact pin/cmp result, full wall, phase split, CPU, anonymous/file-backed peaks, `posting_peak`, final band count, refined offsets, retained ratio, actual scratch highs and cumulative IO. Do not represent the checkpoint as a pass.
2. **Instrumentation-only change.** Separate View census/scatter/alignment, root census/encode, per-parent histogram and redistribute, spill/extent reuse, planner, seam probes, Wires and replay. Record depth histogram, top deficient parents, exact tie count, split ratio, per-stripe imbalance, actual EF bytes, logical write calls and device counters.
3. **Controlled existing-code plan-only ladder.** 100 MB/1 GB correctness, then 10 GB identical columns at 64 workers and 1/2/4 GiB grants. Keep lanes, target request, CPU affinity and scratch class controlled; report final capacity and metadata, not just request. Select no more than two 100 GB plan-only arms after the current gate exits and space is approved.
4. **Shared bounded directory and planner.** Introduce independent active-shard and encoder limits, immutable job references and exact preflight. Exercise artificially tiny caches, nonaligned stripes, over-capacity cells, no-space refusal and deterministic re-planning. Confirm no repeated per-lane refinement.
5. **Multiway heavy-parent partition.** Compare one-digit baseline, bounded lookahead, and exact sampled-fence counting under the same 1 GiB lane grant. Use synthetic long unary paths, near-unary chains with tiny departures, repeated finite ties, END and terminal phrases, stripe-boundary heavy parents and 64-bit rank/width crossings.
6. **Range scheduler experiment.** First quantify `rows+d` packing at the existing publication count. Then qualify bounded internal microbatches and repair-log/journal changes independently; only after those are proved test thousands of execution units.
7. **Full matched rung ladder.** Fresh 100 MB → 1 GB → 10 GB → 100 GB builds with compiled helpers and ordinary public defaults. Preserve small-rung cancellation, corruption, validated adoption, sideband and row-oracle tests. No parallel gate/benchmark interference.
8. **Pile preflight only after 100 GB qualifies.** Obtain actual census and disk/memory admission for the intended corpus and hardware, including width transitions, per-device free-space margins, front/lift stages and concurrent consumers. Do not authorize Pile from the sensitivity table.

### Acceptance gates

- **10 GB:** `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`, 7,780,454,408 bytes.
- **100 GB:** `312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`, 69,146,841,904 bytes.
- External SHA-256 and whole-file `cmp` against the certified reference, plus member-by-member identity including m5, m13, m15 and m20.
- Exact descriptor and row coverage (`D`, `N`, plus one virtual END), finite-key equality/continuation-rank order, seam LCP, predecessor, document-boundary and open-run invariants.
- One Engine/Route construction per fresh session; no full-row, sideband, SA, descriptor-sort or equivalent hidden spool; every actual context reports `text_at_calls=0`.
- No unaudited serial local refinement; no repeated lane-local plan builds; declared exact exceptions and bounded refusal.
- Peak anonymous and total memory within admitted limits, no OOM/swap, measured file-cache behavior, per-device logical/allocated scratch and cumulative writes within preregistered bounds.
- Resume validates plan geometry and artifacts, rejects all corrupt/missing/incompatible records, and does not silently adopt a different partition.
- For performance promotion, propose ≥2× reduction in matched 100 GB radix construction wall and ≥3× reduction in cumulative posting payload writes, with no >5% 10 GB end-to-end regression. Treat these as proposed go/no-go thresholds, separate from mandatory byte correctness.

Open risks/questions: the current 100 GB run remains unqualified in the inspected receipt. The principal unresolved scaling risks are adversarial split progress, out-of-core View locality, exact-tie work and quadratic publication metadata.

Recommended next step: preserve the ongoing gate, then obtain the accounting-only and fixed-grant plan measurements before selecting a new default. Prioritize paged shared planning and heavy-prefix multiway redistribution over simply increasing lanes or published ranges.