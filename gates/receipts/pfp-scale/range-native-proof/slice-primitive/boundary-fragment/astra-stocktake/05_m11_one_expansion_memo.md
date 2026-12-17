Implemented the requested **read-only theory and production-design analysis**. No repository changes, builds, or production gates.

Changed files: none.  
Validation: source and receipt audit, independent in-memory combinatorial checks, and a counterexample search against the carry-composition algebra.

# Design memo: exact one-expansion χ and the m11 run grid

## 1. Decision

| Question | Conclusion |
|---|---|
| Does χ mathematically require replay? | **No.** W1 supplies the missing bounded output transducer for the witness multiset. |
| Can m11 be produced without retaining every run tail? | **Yes.** Determine the global run grid first, then sample during the sole full expansion. |
| Is 1.134 view operations/row a lower bound? | **No.** It measures one particular implementation, includes avoidable probes, and omits other work. |
| Can an exact independent grid computation be guaranteed sublinear? | **No under the current unrestricted descriptor/occurrence oracle model.** Mixed symbol order can require linear inspection. No universal lower bound for all valid PFP representations was established. |
| Can production achieve one full expansion without a row/run spool? | **Yes, conditionally.** A descriptor-grid phase plus one exact expansion is a constructive solution. It is not necessarily one corpus-proportional traversal. |
| Should replay be removed now? | **No.** Prototype the optimized grid and delayed χ writer first. Two additional correctness gaps surfaced during this review. |

The distinction that matters is between **one full row expansion**, **one ordering**, and **one traversal of corpus-proportional data**. These are different claims. The first two are achievable together for retained jobs; the third is not established.

## 2. Two qualification gaps in the current evidence

### 2.1 W1's census does not yet prove m11 equality

In `xsa/tests/chi_transducer_census.cpp`:

- The prepended END row uses `codes.code(view.end_predecessor())`.
- Ordinary occurrences use the raw result of `at_offset` or `before_successor`, without the same mapping.
- `resolve_tail` is called but its returned position is discarded.
- Exact jobs are counted and skipped.
- The reported equality tests total run count, not the sequence of run boundaries or sampled values.

The mapped/raw mismatch is real. For text `aa`, the first two actual BWT predecessor symbols are both `a`; representing the first as mapped code 1 and the second as raw byte 97 falsely splits the run.

The 100 MB result remains valuable evidence of feasibility, but the next census must use **one symbol domain throughout**, and compare every sampled `(global_run, tail_position)` with production, including sample zero.

The 113,433,468 count also excludes descriptor grouping, `after_head`, `span`/`word` navigation, comparisons, and heap operations. It is a selected-operation census, not total memory traffic.

### 2.2 Existing state-only composition has a code-zero edge case

`xsa/runtime/pfp/rows.cpp:1983–1992`, inside `direct_apply_scan`, clears `rr_act` and `rr_pos` on the `x > sc.min_clamp` branch for every column. The production heap reset in `xsa_finish.cpp:2653–2690` clamps column zero's threshold **without clearing its payload**.

An independent tiny-SA search found:

```text
Text:       AABCB$
SA:         5 0 1 4 2 3
BWT:        B $ A C A B
Top LCPs:   0 0 1 0 1 0
Range:      [1,5)
Middle:     A C
```

The transition `$ → A` raises column zero to 1 with active payload. The transition `A → C` clamps it to 0. Production retains the active flag, while the current middle-summary transfer clears it.

This is a counterexample to full-state equivalence of that transfer on a realizable suffix-array stream. It is not evidence of a final-index mismatch: code zero never emits.

W1's shadow initializes both comparison arms from the same supplied range carry. It therefore cannot independently certify that the carry supplied by the preceding range is the exact serial state.

**Gate implication:** compare the composed cross-range state with a continuous real `SweepImpl`, not just two writers initialized from the same carry. Use W1's resolved state as the authoritative χ transition in the new path; retain the existing sampling transition separately.

## 3. Exact grid algebra

Let a nonempty ordered interval have summary

\[
G=(N,R,f,\ell,F,L)
\]

where \(N\) is row mass, \(R\) its local run count, \(f,\ell\) its first and last symbols, and \(F,L\) its first and last run lengths.

For adjoining intervals \(A,B\), let \(\delta=[\ell_A=f_B]\). Then

\[
\begin{aligned}
N&=N_A+N_B,\\
R&=R_A+R_B-\delta,\\
f&=f_A,\qquad \ell=\ell_B,\\
F&=F_A+[R_A=1]\delta F_B,\\
L&=L_B+[R_B=1]\delta L_A.
\end{aligned}
\]

The empty interval is the identity. This is associative because it is exactly the projection of run-length concatenation.

Keep first/last row references alongside these fields when endpoint metadata is needed. On merging a run, the head comes from the left and the tail from the right.

### Global ownership

For range \(g\), define:

\[
e_g=[g+1<K\ \land\ \ell_g=f_{g+1}]
\]

\[
C_g=R_g-e_g,\qquad B_g=\sum_{i<g}C_i.
\]

The range owns precisely the globally closed runs

\[
[B_g,B_g+C_g).
\]

An incoming continued run is **not subtracted again**: its earlier prefix was not closed by its previous owner.

The local run with zero-based index \(j<C_g\) is sampled when

\[
(B_g+j)\bmod S=0,\qquad S=2^{\text{sa_stride}}.
\]

The sample is the tail SA position **after** all continuations have merged. There is no sample for an outgoing open run.

At default \(S=64\):

| Scale | Runs | Required m11 samples |
|---|---:|---:|
| 100 MB | 38,647,521 | 603,868 |
| 10 GB | 3,474,883,891 | 54,295,061 |

The production supported exponents are 4–10, not just 6 (`xsa_finish.cpp:4118–4145`).

I independently checked the ownership and tail rules on **167,961 complete partitions of ternary streams of length ≤7**, including every split, singleton ranges, and repeated continuations.

### Why an unknown phase cannot be ignored

Suppose a range has not learned \(B_g\bmod S\) when its run tails pass. Across the \(S\) possible phases, every local closed tail is selected by some phase. Therefore a phase-independent one-way summary capable of returning every selection must distinguish every possible tail sequence in the arbitrary-record model.

Saving all possibilities at 10 GB requires:

\[
8R=27,799,071,128\text{ bytes}
\]

for tails alone. Compression cannot be presumed for arbitrary tail payloads.

This is a lower bound for the **streaming, unknown-phase, no-later-query model**, not a proof that suffix positions cannot be reconstructed from the underlying index.

## 4. Computing the grid from ordered descriptors

The required equivalence classes are the actual classes used by `Emit::expand`, `finite_emit64.hpp:461–481`. Equal cached 16-byte projections alone are insufficient: invoke the exact suffix comparator to resolve collisions. Never split an equality class in descriptor order.

Let a descriptor be \((r,o)\), with occurrence ranks \(z\in[r,h)\), \(h=\mathrm{after\_head}(r)\).

### A. Positive-offset singleton

The predecessor is invariant:

\[
c=\text{vocab}[\text{phrase\_start}+o-1].
\]

Produce one interval of mass \(h-r\), not \(h-r\) row events.

The endpoint positions are:

\[
p_{\rm first}=\mathrm{position}(r)+o,\quad
p_{\rm last}=\mathrm{position}(h-1)+o.
\]

Do not read either during a counts-only scan unless it is needed for a boundary.

The existing PFP `TypeTape::pred` and `View::at_offset` establish this identity (`raw_rank_view64.hpp:169–173,219–225`).

### B. Offset-zero singleton

The predecessor belongs to the preceding parse occurrence, or is 256 at text position zero. The phrase ID alone does not determine it.

Occurrence order is already the rank order \(r,\ldots,h-1\). Therefore:

- A frequency-one descriptor needs one symbol.
- A certified homogeneous descriptor yields one constant interval.
- Otherwise scan its occurrence predecessors, merging equal adjacent symbols.

An exact homogeneity certificate could be produced while building the existing parse/rank view: accumulate an initial predecessor and a mixed flag per phrase type. Charge its construction and storage explicitly. Do not introduce a per-occurrence predecessor stream disguised as a certificate.

The measured 3.17M offset-zero singleton rows include 2.91M homogeneous rows. That is a promising optimization, not a free certificate.

### C. Equal-key union, homogeneous

For key length \(q\), put \(a=q-8\). Each constituent descriptor supplies an already sorted successor-rank list.

A group is certified homogeneous if every descriptor contributes the same predecessor and every contributing offset-zero list is certified homogeneous in that symbol. Positive offsets require only the descriptor symbol.

Then collapse the entire union to one interval with mass

\[
M=\sum_d(h_d-r_d).
\]

No successor merge is needed to count runs.

If the actual first or last position is needed, monotonicity within lists gives

\[
s_{\min}=\min_d \mathrm{successor}(r_d),\qquad
s_{\max}=\max_d \mathrm{successor}(h_d-1),
\]

\[
p_{\rm first}=\mathrm{position}(s_{\min})-a,\quad
p_{\rm last}=\mathrm{position}(s_{\max})-a.
\]

This requires at most endpoint probes per contributing list, **not per occurrence**, and only when an endpoint is requested.

The 7.76M homogeneous tie rows in W1 were discovered after traversal. They must instead be certified before merging to realize this saving.

### D. Equal-key union, mixed

The sorted successor union determines the sequence. A descriptor's positive-offset predecessor remains constant across its stream, even when the group is mixed.

Use the existing bounded small-stream or heap merge:

- Keep each source stream's certified symbol with its cursor.
- Read successors in increasing rank order.
- Resolve a predecessor per occurrence only for uncertified offset-zero streams.
- Aggregate adjacent equal symbols directly into the grid accumulator.

For positions:

\[
p(s)=\mathrm{position}(s)-a.
\]

There is no need to construct rows, calculate every LCP, or generate sideband bytes.

Optional optimization: if a stream's successor interval lies wholly before the next competing stream's current rank and its symbol is constant, advance an entire segment using rank search. This may help long separated lists; it has no favorable worst-case guarantee for alternating streams.

### E. Exact and rank-window jobs

`job.exact` is not an ordinary sorted slot range. `Emit::order` bypasses sorting; `expand` uses `union_group` or `exact_windows`. The production engine enables `plan.local_passes`.

Required behavior:

1. Validate the exact anchor and actual key equality through `plan.visit`.
2. Check descriptor and total occurrence mass.
3. Collapse a certified homogeneous exact class using the same rule as C.
4. For a mixed class, use the existing bounded successor-rank windows, including their repeated posting visits, duplicate-rank checks, and increasing-rank validation.
5. Count all passes, probes, and marks separately.

Do not allocate `job.d` slots for an exact job whose reason for existence is exceeding the arena.

For an initial production candidate, explicitly retaining the old path for unsupported exact jobs is safer than pretending a skipped class establishes grid equality.

## 5. How much of 1.134/row is avoidable?

### Recommended optimization: attach descriptor symbols during existing gather

`Emit::pack` already has the exact span and offset during `plan.visit`. For positive offsets, the required byte is adjacent to the vocabulary span already being used to form the sort key.

`Slot` is currently 24 bytes (`k1,k2,code`), and `unpack` masks `code` with `value_mask`.

A prototype should investigate carrying the predecessor byte in unused upper `code` bits **only when the proven payload width permits it**, with fallback to vocabulary lookup otherwise. Keep the descriptor identity and comparison semantics unchanged. No widening of the slot or uncharged side array.

This changes the main positive-offset expense from a second rank→ordinal→type→vocabulary navigation into a byte obtained during existing gather plus an already-resident slot read. It does not eliminate the byte access itself.

Also exploit the existing final sorted-key scan when possible rather than performing an additional independent pass over the entire arena.

### Honest cost model

Let:

- \(D\): total descriptors;
- \(M_0\): offset-zero occurrences requiring inspection;
- \(T_m\): mixed tie occurrence mass;
- \(E\): endpoint queries;
- \(W\): exact-window repeated work.

A practical target is

\[
O(D + M_0 + T_m + E + W)
\]

plus merge comparisons and prefix composition, with much of the \(D\) work fused into order/gather. Heap merging adds its width-dependent comparison factor.

For orientation only, the measured mixed-tie mass plus offset-zero singleton mass is

\[
7,413,590+3,170,531=10,584,121,
\]

or 0.106 per row. This is **not** a predicted optimized view-operation total: it excludes classification, descriptor mass, mixed offset-zero tie probes, exact windows, and endpoint work.

The most important direct saving is that the grid need not resolve **any m11 sample positions** before the full expansion. Eliminate W1's 603,867 sampled-tail reads from the prepass. `FragEncoder::close_run` already sees the exact `cur_t` during the full expansion.

### What cannot be guaranteed away

The observed descriptor ratios are approximately:

- 100 MB: \(D/n=0.954\)
- 1 GB: \(D/n=0.938\)
- 10 GB: \(D/n=0.913\)

Thus even an excellent descriptor-only scan remains near corpus scale on these workloads.

A simple lower-bound family for mixed unions uses two already sorted streams, A and B. Consider independent four-rank gadgets:

```text
A A B B     two runs
A B A B     four runs
```

Both have identical mass, endpoints, and per-symbol counts. Both can arise from interleavings of two sorted successor lists. Concatenating gadgets preserves the difference because each ends in B and the next begins in A.

Without an existing index encoding the internal interleavings, an exact count algorithm must inspect distinguishing information in every independent gadget. Otherwise an unexamined gadget can change the answer.

That establishes a linear worst case in the successor-list access model. A similar argument applies to unknown offset-zero predecessor sequences.

It does **not** establish that all those gadgets can be independently realized under every PFP trigger, vocabulary, and valid-text constraint. Nor does it exclude moving work into the construction of a richer index.

**Conclusion:** 1.134 is avoidable as measured, but a uniformly sublinear independent grid scan has no present proof and is unlikely with these representations.

## 6. The grid must seed more than m11

A run count alone is insufficient for the existing fragment writer.

`FragEncoder`, `range_fragment.cpp:318–435`, also needs:

- global 1024-run m1 block phase;
- m12 row starts on that same run grid;
- m13 occurrence counts, cumulative lengths, and prior samples;
- open-run prefix length and exact boundary metadata.

Use the existing bounded `DirectGroupScan` sampling algebra rather than inventing another directory format.

For each symbol retain:

- closed run count and cumulative length;
- first 256 run indices;
- last 256 run indices in the current circular layout.

The first potential new m13 sample is within the first 256 occurrences because the occurrence rule forces one. For terminal state, the last forced multiple of 256 lies within the final 256 occurrences; replaying that suffix exactly determines the final sample despite the 1024-run gap rule.

I independently checked this window calculation on **4,892 windows covering 3,016,164 simulated occurrences**.

Keep first and last runs explicit, as `LocalWiresSink` does, so an outgoing open run never enters the closed-run histogram prematurely. Apply the existing cross-owner repair rules.

### Exact boundary LCPs without a full LCP pass

For sorted suffixes at ranks \(i<j\),

\[
\operatorname{LCE}(SA[i],SA[j])
=\min_{k=i+1}^{j}LCP[k].
\]

Thus a nonsingleton run's interior minimum equals the LCE of its endpoints. I checked this identity on 317,388 intervals across 9,840 small texts.

For a grid endpoint resolver:

- Same singleton descriptor: `view.lce(z1,z2) - off`.
- Same union: `left + view.lce(s1,s2)`.
- Different finite keys: the exact finite-key seam comparison, respecting terminal exhaustion.
- Sentinel seam: zero.
- Singleton run interior: `INF`.

Retain references for each range's first and last run heads/tails and the preceding endpoint needed for its last-run top. Resolve only these boundary fields, not every run interior.

This supplies an exact **non-χ seed** to the production fragment encoder and row scanner. Validate the finite-key crossing cases separately against actual emitted rows, especially terminal-key and proper-prefix cases.

## 7. Minimal production integration

### Phase A — order and grid

Replace the retained schedule's `expand<1>` Wires scan with:

1. Existing `order` into the grant-owned lane arena.
2. Exact grid accumulation over those ordered descriptors.
3. Prefix composition of run, edge, m12/m13, and open-run fields as adjacent first symbols become available.

Preserve the retained-batch scheduler and its one-held-range rule. Reuse the existing bounded head/tail sampling storage where possible.

The result is sufficient to initialize `FragEncoder` and `RunScanner`, but **not yet a valid full χ carry**.

### Phase B — sole full expansion

Run the existing `expand<0>` path once with its normal sideband. Tee the same Row43 stream to:

- the existing `FragEncoder`;
- the context child;
- the private χ-only writer.

The χ-only child retains `RunScanner`, histogram checks, row extent checks, and carry-only `Blocks` behavior.

Replace its witness-generating sweep with the W1 builder:

- Feed each actually closed run exactly once.
- Stream ordinary witnesses immediately into the existing `WitnessBitmap::SPARSE_FILE`.
- Tag the first candidate by lifetime, not witness value.
- Return the bounded summary and ordinary count.
- Do not invoke `finish_clamp` yet.

The child needs an explicitly qualified non-χ seed, not a fraudulent complete `chi-carry` with a cold threshold state.

### Phase C — delayed χ resolution

Use a bounded private result channel between the χ-only child and helper. A suitable first design is a versioned summary capsule with range identity, corpus extent, closed event count, ordinary witness count, and validated summary fields.

The child can exit after flushing its ordinary sparse witness stream and returning the capsule. The helper retains only the bounded summary and already-required carry data.

This avoids a deadlock-prone design where a lane's child waits for incoming χ while that lane must process an earlier range to produce it.

In plan order:

1. Obtain the exact incoming sweep state.
2. Call `Transducer::resolve`.
3. Append the deferred u64 witnesses to the same uncommitted χ fragment.
4. At corpus end only, append `finish_clamp` emissions.
5. Materialize the true outgoing sweep state and existing carry records.
6. Validate byte count and closure before marking the range produced.

Do **not** reopen `WitnessBitmap::SPARSE_FILE` for the append: its constructor uses `O_TRUNC`. Either keep the original descriptor alive through resolution or use a checked append/finalization path.

The W1 receipt totals reconcile as:

```text
ordinary                 29,714,568
deferred                      1,774
terminal finish                   5
total                     29,716,347
```

The final five must not be lost or counted twice.

### Preserve Wires and writer state

Initially retain the existing local Wires metadata calculation alongside the sole expansion as an independent check. Its row source is already available; this adds CPU work, not another row expansion.

Separate sampling composition from the state-only `direct_apply_scan` sweep transfer. The W1 resolved transition supplies the authoritative sweep fields; the existing head/tail sampling algebra supplies occurrence state and repairs.

The fixed W1 summary is 10,864 bytes/range: 173,824 bytes at 16 ranges and 5,562,368 bytes at 512. Charge additional control buffers and result channels explicitly. Do not overlook the separately existing cumulative repair vectors and Wires windows.

## 8. Seam and open-run invariants

The safe rule is to construct the W1 summary over exactly the closed events that the current seeded `RunScanner` would produce.

| Boundary case | Required behavior |
|---|---|
| Fresh start | Verify first code differs from preceding closed code. |
| Continued start | Verify the incoming run code matches the first row; merge its prefix. |
| Continued end | Leave the final run open; no χ event, m11 sample, or closed-run increment. |
| Single-run range continuing both ways | Update the open record only; χ transition is identity. |
| Single-run range ending fresh | Close the merged run once in this range. |
| Corpus end | Close the last run once and apply the terminal clamp once. |

For matching run fragments \(A,B\):

\[
\begin{aligned}
len&=len_A+len_B,\\
head&=head_A,\quad tail=tail_B,\\
top&=top_A,\\
interior&=\min(interior_A,top_B,interior_B).
\end{aligned}
\]

The `top_B` term is mandatory: its omission was M3's duplicate-witness bug.

If exact incoming open-run metadata is unavailable before the full expansion, keep the first and last local runs explicit and build W1 only over strict middle events. Resolve the merged first run with actual carry, then the middle transducer, then the last closed run. **Do not** first build W1 on an unmerged first event and merely replace its head later: its interior also influences the next clamp.

Use normalized `n = raw_bytes + 1`, the exact cyclic witness transform, strict comparisons, `INF` handling, and code-zero retained-payload semantics.

## 9. Journal, artifact parity, and refusal

The current Rust coordinator is **v3**, with `writer_mode = "chi-only"` and exactly four group artifacts (`xsa/src/range_fragment.rs:19–30`):

```text
fragment
chi
tail
chi_carry
```

There is no local `group` container. Do not restore one.

Preserve the current plan, Wires, compact carries, full carries, ranges file, group-record basis digests, append-only group log, and coordinator commitment order.

Important distinction:

- `fragment`, `tail`, and the legitimate incoming `chi-carry` should retain exact representation and semantics.
- `chi` remains an array of raw u64 positions with identical multiplicities but its emission ordering changes. Its SHA therefore generally changes.
- `writer-carry` is a private outgoing diagnostic, not the journaled incoming `chi-carry`.
- The private child's `run_base=0` convention is not the global fragment grid. Preserve that distinction when comparing writer-carry diagnostics.

The v3 format can remain unchanged **if** its accepted contract is unordered raw witness positions, because its existing consumer sorts/deduplicates and its journal authenticates the bytes actually produced. If an external requirement demands old range-level χ SHA parity, W1's multiset result does not satisfy that requirement; do not silently redefine it.

Only finalized artifacts may reach `produced[g]`, helper adoption, or group hashing. An interrupted ordinary-only stream is not adoptable. Preserve existing verified records untouched on partial resume and use the established missing-range reconstruction path.

Refuse on:

- grid versus actual closed-run or histogram disagreement;
- invalid or mismatched summary identity, count, state range, or truncated data;
- mismatched first/last boundary fields;
- duplicate or unordered successor ranks;
- overflow, infeasible scratch/grant, or unsupported window shape;
- failed or short writes, unexpected EOF, failed child, or incomplete result channel;
- missing/changed journal mode, artifact identity, or Wires basis.

One existing edge case requires a decision before universal deployment: `emit_range_one` currently requires nonempty χ and tail files, but a valid range with no closed runs can have zero witnesses. The m5 reader accepts multiples of eight including zero. Test a legitimate empty χ fragment explicitly; either authenticate it with a validated zero count or retain the existing refusal/fallback until that contract is addressed.

## 10. Alternative if the grid scan proves too expensive

There is another exact direction, but it is less minimal.

During the only expansion, construct local canonical m1 payloads and retain bounded **descriptor-tile mass landmarks** in the existing arena budget. After global run prefixes are known:

1. Read the already-required encoded m1 payload to identify sampled run-end row ranks.
2. Map those sparse row ranks to descriptor tiles by cumulative mass.
3. Resolve singleton positions directly.
4. Reconstruct successor selection only for sampled tie groups, sharing a merge across multiple targets in the same group.
5. Reblock/rephase m1 and derive m12/m13 from the canonical payload as necessary.

This eliminates an independent predecessor grid prepass, not all extra work. It trades it for compressed m1 processing and sparse descriptor queries. A single huge mixed tie remains a linear worst case; tile metadata must be charged and bounded, and no hidden run-position index is permitted.

I would investigate this only if the optimized order-integrated grid is still too expensive. The earlier stocktake's sparse text-coordinate anchors plus bounded LF walks are another exact, less attractive alternative.

Neither alternative currently has sufficient evidence to supersede the simpler grid-first design.

## 11. Prototype and measurement gates

### Gate 0 — deterministic correctness

Extend the census oracle before integrating the writer.

- Compare actual predecessor sequence, global run boundaries, run tail positions, m11 tuples, and sampling carry.
- Test singleton, offset-zero, homogeneous/mixed ties, cached-key collisions, exact/rank-window jobs, and terminal keys.
- Sweep stride exponents 4–10.
- Exercise all seam combinations, zero-closed-run ranges, and a run spanning three or more ranges.
- Include `AABCB$`, `AABBAB$`, M3's interior regression, and code-zero payload parity.
- Compare every composed outgoing sweep state with an uninterrupted real `SweepImpl`.

### Gate 1 — paired 100 MB census

Same 137-job, 16-range geometry, target 1,048,576, 1 GiB grant/cap.

Measure separately:

1. Current W1 census.
2. Counts-only grid, no sampled-tail reads.
3. Descriptor symbol caching during gather.
4. Homogeneous-tie certification before merge.
5. Offset-zero certification.
6. Mixed-list segment skipping if justified.

Record descriptor bytes visited, actual `word`/`after_head`/predecessor/successor/position/LCE calls, exact-window rescans, heap operations, worker CPU and wall, peak charged memory, and per-range skew. Report all work even when fused into `order`.

Acceptance: exact grid plus **all 603,868 actual m11 values**, not just count.

### Gate 2 — integrated 100 MB

Run current replay and experimental one-expansion builds in separate work directories.

Require:

- one Route build;
- one order per ordinary job;
- 100,000,503 fully expanded nonsentinel rows, plus the single prepend;
- zero replay expansion on the candidate path;
- 38,647,521 runs;
- raw = distinct = 29,716,347 witnesses;
- per-range sorted raw multisets and cross-range state equality;
- exact canonical fragment/member and container bytes;
- all contexts `text_at_calls=0`;
- v3 refusal/resume/cancellation tests and no forbidden files.

Repeat with 64 ranges and adversarial continuation fixtures.

### Gate 3 — 1 GB and 10 GB

| Scale | Geometry | Mandatory final size / SHA-256 |
|---|---|---|
| 100 MB | 16 ranges, 16 lanes | 91,598,584 B / `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` |
| 1 GB | 142 actual ranges; paired lane geometry | 846,903,896 B / `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` |
| 10 GB | 297 actual ranges, 32 lanes, 4 GiB grant/cap, target 50M | 7,780,454,408 B / `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7` |

At 1 GB require raw = distinct = 283,296,927.

At 10 GB additionally require:

- 9,129,290,112 ordered descriptors;
- 3,474,883,891 runs;
- 54,295,061 exact m11 samples;
- 2,676,925,006 raw and distinct witnesses, zero duplicates;
- m5 = 1,294,231,276 bytes;
- all 297 contexts and all observed 61 open seams checked;
- exact m12/m13, trailer, SEP and document boundaries;
- no slot-grant or scratch regression.

Compare against **current chi-only production**, not only the historical M3 timing. Report paired CPU, wall, occupancy, lane tail, session startup, post-helper time, and RSS. Separate any oversized, exact-window, single-lane, or resume fallback work; do not report those builds as universal one-expansion successes.

## 12. Remaining uncertainties and recommendation

The outstanding theoretical questions are:

1. Whether valid PFP trigger and parse constraints permit a stronger sublinear mixed-union counting algorithm than the unrestricted merge model.
2. Whether a useful compact parse-level certificate can be built essentially for free during existing view construction.
3. Whether the extra descriptor-grid work can be fused sufficiently into ordering to deliver a real end-to-end speed improvement.
4. Whether sparse post-expansion tail selection from retained slots outperforms grid-first counting at large scale.
5. Whether legacy byte-level carry diagnostics require a compatibility treatment for the code-zero discrepancy.

**Recommendation: GO for an optimized, exact descriptor-grid prototype; NO-GO for removing production replay yet.** The first-touch result solves the χ output dependency. The next decisive experiment is whether a counts-and-boundaries-only grid, attached to existing order/gather and avoiding homogeneous successor merges, can seed the unchanged global fragment encoder cheaply enough.

The target claim should initially be:

> One exact Row43/LCP/sideband expansion per retained job, one descriptor order, bounded deferred χ state, no row/run spool, and separately measured residual grid work.

That is rigorous and achievable without asserting that the remaining computation is sublinear.