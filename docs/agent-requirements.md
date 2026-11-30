# Agent requirements for XSA

**Status:** requirements, not a report. Every clause is testable and names its
acceptance check. Where a number is quoted it is measured on the pinned
container `pile-head100.sxi2` (SXI2 v10, 100,000,000,000 bytes,
99,983,880,233 suffixes) and the receipt that produced it is cited.

**Audience:** the agent (human or automated) implementing and operating XSA.
**Companions:** `MEMORY_OPS.md` (the operations and the principle),
`CONSULT.md` (the row contract), `CONTEXT_DEPTH.md` (what the data says about
depth), `NOTE_FROM_EMENDER_DOCUMENT_BOUNDARIES.md` (D1/D2/D3).

---

## 0. Scope and non-goals

0.1 **Scope.** XSA is an exact index over a text corpus that an agent can
interrogate while it consumes text: *given the text I am on, what can follow,
how much support, in which documents, and what does it actually say.* Exact
shared text, not an embedding, not a fuzzy vector store.

0.2 **Non-goals.** XSA does not decide when a match is informative; that is
the consumer's gate. XSA does not model language. XSA does not infer document
boundaries from content bytes — ever (§1).

0.3 **Requirement classes.** `MUST` = a gate; a missing MUST blocks release.
`SHOULD` = tracked, may ship without. `MAY` = permitted, not promised.

---

## 1. Boundaries are metadata, never content (MUST)

1.1 No query path may scan for a document boundary. Document starts come from
**m15** with `rank`/`select`; without m15, boundary-sensitive answers are
**refused by name**, never silently approximated.

1.2 No match may cross a document boundary by default. An occurrence of a
context at `pos` of length `L` contributes its continuation at `q = pos + L`
to the **END** branch iff `select(rank(q)) == q` or `q == text_len`, else to
its **content** byte; the occurrence counts **nowhere** iff
`rank(pos) != rank(q-1)`.

1.3 When an exact boundary-aware answer is unavailable, the answer is
**marked** in the row (flag bit 4) and journaled (`BOUNDARY_INEXACT`), never
silently conflated. `--cross-doc` opts a run back in and is journaled.

**Acceptance.** A corpus containing an internal `0x1E` in a document must
produce identical structure to one without it. The `0x1E` tests in
`RESULTS_STRUCTURAL_DOCS.md` are the gate.

---

## 2. Source exclusion — two distinct operations, both required (MUST)

2.1 **Position exclusion** (`--exclude-source`, exists): the query position's
own occurrence is removed before any count is reported; the row says so
(flag bit 2).

2.2 **Document exclusion** (required, distinct): every occurrence inside the
**source document** is removed before any maximality or support test. This is
the clause that `MEMORY_OPS.md` states and that position exclusion does not
satisfy: a long context that repeats inside its own document otherwise
"predicts" the continuation it is quoting.

2.3 The two are independent flags, independently journaled, and composable.
Neither implies the other.

2.4 Any statistic labelled *support*, *multiplicity*, or *maximal* MUST name
which exclusion was applied.

**Acceptance.** On a document with a repeated 512-byte passage, document
exclusion must reduce that passage's reported support to the occurrences
outside the source document, and the row must show the flag. The
`CONTEXT_DEPTH.md` measurement (`top1 = 1.00` at depth 32) is the failure this
clause prevents: it must not be reproducible with document exclusion on, for
occurrences that were only intra-document.

---

## 3. The context node is the handle (MUST)

3.1 The unit of the interface is a **context node**: a distinct string, its
occurrence interval, its document set, and its outgoing byte distribution.

3.2 A node MUST be representable as a **durable token** — at minimum its
interval bounds and depth — that can be (a) held across calls, (b) stored and
re-opened in a later process against the same pinned container sha, and (c)
compared for identity. Re-opening a token MUST produce byte-identical answers
to continuing in-process.

3.3 Tokens MUST be validated against the container identity: a token from a
different container sha is **refused**, not reinterpreted.

**Acceptance.** Emit 1,000 node tokens in one process, re-open them in
another, and compare `stats(node)` and `branch(node)` byte-for-byte.

---

## 4. Incremental traversal (MUST)

4.1 `extend(node, b)` MUST return the child node for byte `b`, or an explicit
empty result. Cost MUST be independent of depth.

4.2 `relax(node, min_support)` MUST ascend to the nearest ancestor whose
support satisfies the threshold, and MUST report how many levels it climbed.

4.3 A **stream cursor** MUST support driving a corpus or a query forward one
byte at a time, maintaining the current node and its ancestor path, so that
per-byte cost is amortised O(1) and **no re-search from the root occurs**.

4.4 The cursor MUST NOT be specified as a fixed depth ladder or a fixed
window: depth is a property of the data at that position, discovered by
`extend`/`relax`.

**Acceptance.** Streaming N bytes MUST return, for every position, exactly the
same support and branch distribution as N independent stateless queries at the
same depths (with document exclusion matched). Cost MUST be measured and
reported as positions/s, core-seconds/position, and block decodes/position.

---

## 5. Branch enumeration (MUST)

5.1 `branch(node)` MUST return `(byte, count)` pairs, count-descending,
byte-ascending, with the END branch represented separately (§1.2).

5.2 `branch(node, k)` (top-k) and `branch(node, p_mass)` (nucleus) MUST be
**exact** — an approximation MUST NOT be labelled top-k.

5.3 `stats(node)` MUST return `depth`, `support`, `eof`, `max_count`,
`entropy` — the quantities a consumer's gate needs — without a separate pass.

5.4 Where a consumer needs a few *continuations* rather than counts, that is a
distinct call (`sample(node, k)` → positions → `read`), and its cost MUST be
reported in a different currency (§7).

5.5 **Sampling is random, reproducible and cheap (MUST).** When a node has MANY
occurrences, `sample(node, k)` MUST return positions chosen **uniformly at
random** from the node's interval. It MUST NOT return the interval's first `k`
rows: rows are in suffix (lexicographic) order, so an interval's leading rows are
the occurrences whose *continuation* sorts lowest, which is one region of the
corpus and usually one document — a biased preview presented as a sample. Returning
all positions when the count is small is fine; this clause governs the
many-occurrence case.

The sample MUST be **deterministic and reproducible**: seeded from the container
identity (§3.3's sha) and the node, never from a clock, a pid, or the order of the
calls, so the same container and node give the same sample in any process and in
any invocation order. The **seed MUST be reported**, together with the sample
size, the population (the interval width) and how many draws the uniformity cost.

The scheme MUST be stated and its uniformity justified, and it MUST NOT
materialise the interval: `rank → position` (one locate per accepted row) with a
seeded PRNG, not an enumerated position list.

The call MUST **compose with `read`**: a sampled position's continuation bytes are
the bytes `read` reports at that row (one byte path, two callers), and the cost
MUST be reported in `read`'s currency (positions/s, core-seconds per position,
locate steps per position) with the number of draws and whether any position list
was materialised.

**Acceptance.** On a node with a large population, draw `k = 10,000` and bucket
the positions by `position / (N/10)`: the bucket counts MUST be within a stated
tolerance of uniform (report the counts, the tolerance, and the χ²) while the
first-`k` baseline over the same interval MUST fail that tolerance — that
contrast is the evidence the change matters. Two processes and two invocation
orders MUST yield an identical sample (report the seed and the first positions).
With `--corpus`, every reported continuation MUST equal the corpus bytes at the
reported position, checked independently of the index. The cost MUST be reported
for `k = 10,000` and MUST show that the interval was not materialised.

---

## 6. Projection and the MEM layer (MUST)

6.1 `project(node, docset)` MUST answer support, branches and reads restricted
to a document set, using m15 and occurrence lists. Refusal is required when
the container carries no m15.

6.2 Projections MUST compose with the traversal: a cursor restricted to a
document set yields filtered answers at every step.

6.3 **Ranges within a document** (offset bounds) and **ranges over the corpus**
are projections, not new structures. Any implementation MUST state which row
annotations it needs and ship them in a container member rather than deriving
them at query time from content.

6.4 `matches(doc)` MUST return the document's **maximal exact matches** against
the corpus, maximal on both sides, document-bounded per §1, with the source
document excluded per §2.2 where the consumer asks for prediction rather than
provenance.

6.5 `read(node)` MUST return the stored continuation text for a node where the
container makes it addressable, and MUST state when it requires a locate
instead.

---

## 7. Cost and rate requirements (MUST state, SHOULD meet)

7.1 Every operation MUST report its own cost: wall time, **core-seconds per
position**, arena probes per position, block decodes per position, and
`positions/s`. Throughput alone is not a cost report — the four scaling
attempts of 2026-11-29 (threads, sharding, page cache, cache size) all failed
because throughput hid the real quantity.

7.2 **Serving** (`SHOULD`): ≥ 5,000 positions/s per stream, so a generation
loop at thousands of tokens/s is not index-bound. Measured today on this
container: 12,476-19,703 positions/s per stream, so this is met.

7.3 **Training-time** (`SHOULD`): 150,000 positions/s at shallow depth, the
target `MEMORY_OPS.md` calls plausible. Not met today: measured peak
19,703 positions/s at 91 % CPU utilisation, 7.6 ms CPU per position, ~2,505
arena probes per position, block decode ≈ 10 % of CPU. The gap is a
per-position re-search, not I/O: page-cache warm and 8-process sharding each
moved throughput by < 15 %.

7.4 Cost MUST be reported *as a function of depth*, because the information is
not linear in depth and the cost is (§8).

---

## 8. Depth discipline (MUST)

8.1 The measured support census on 100 GB must be reproduced as a baseline
gate before any depth-dependent claim:

| spine depth | positions with support (cal role, 524,288 positions) |
|---|---|
| 1024 | 6.88 % |
| 32 | 23.29 % |
| 16 | 75.74 % |
| 8 | 98.40 % |
| 4 | 100.00 % |

8.2 No consumer may treat a single deep context as a consultation. A
consultation is a **backoff to the deepest supported ancestor**, which is
`relax`, not a retry at a fixed depth.

8.3 Past ~32 bytes a repeating context is deterministic and is boilerplate or
duplication; such answers MUST carry §2.2's exclusion state.

**Acceptance.** A deep answer (> 32 bytes) MUST show its exclusion state in the
row and in the journal, and the state MUST distinguish a *quotation* (the corpus's
own repetition, exclusion not applied) from a *prediction* (document exclusion
applied). The `consult` row's flag bit 5 is that state; `CONSULT_EXCLUSION` and
`CONSULT_DEEP_EXCLUSION` are the journal's. Run one deep window with
`--exclude-doc-source` and once without: the rows must differ in bit 5 (and in
width, where the source document held the only occurrences), never in depth.

---

## 9. Determinism, receipts, resumability (MUST)

9.1 Byte-identical output for identical inputs, independent of `-j`.

9.2 Every run appends a journal naming: container sha, corpus sha, member set,
spine depth, exclusion flags, boundary mode, and terminal counters. Output
without a journal is not an answer.

9.3 Runs MUST be resumable from the journal without re-doing completed work,
and a resumed run MUST produce the same bytes as an uninterrupted one.

9.4 A failure MUST leave the partial state marked, never silently complete.

---

## 10. Interpretation rules for reported numbers (MUST)

These exist because a measurement was mislabelled during the 2026-11-29
campaign and the mislabelling was caught only by a downstream accuracy check.

10.1 **A compression number is meaningless without its archive and its
population.** State (a) the index/archive identity and size, (b) the document
population and whether the evaluated text is inside it, (c) the exclusion mode.

10.2 **Intra-document and in-archive self-match is not leakage.** Exploiting
text the archive contains is the function of the archive; a dictionary codec
exploits the same redundancy inside its own window. The measured value is a
valid codec measurement at that archive.

10.3 **What is forbidden is the mislabelled claim**, not the number. A number
measured with the evaluated text inside the index MUST NOT be presented as
evidence about text the archive has never seen. The two claims require two
populations: in-index and out-of-index.

10.4 Any accuracy or entropy statistic MUST be reported per depth, with the
exclusion mode named (§2.4), because depth and exclusion jointly determine
whether an answer is prediction or quotation.

---

## 11. Minimal CLI/JSON surface (SHOULD)

```
xsa seek    <container> <text|->            -> node tokens + doc sets
xsa extend  <container> --node <token> -b B  -> child token | empty
xsa relax   <container> --node <token> --min-support S
xsa branch  <container> --node <token> [--k K | --mass P]
xsa project <container> --node <token> --docs <set|range> | --pos-range a:b
xsa matches <container> --doc <id> [--exclude-doc-source]
xsa read    <container> --node <token> [--limit N]
xsa sample  <container> --node <token> --k N [--corpus FILE] [--seed-report]
xsa stream  <container> --text <file> [--rolling] [--ladder D] [--exclude-source|--exclude-doc]
```

All commands emit per-row JSON with: `node`, `depth`, `support`, `eof`,
`branches[]`, `exclusion`, `boundary_exact`, and — for `stream` — `position`.

---

## 12. Release gates

| gate | check |
|---|---|
| G1 | `0x1E` invariant: structure identical with and without internal separators |
| G2 | position vs document exclusion independently observable and journaled |
| G3 | node token re-opens byte-identically across processes |
| G4 | stream cursor ≡ N stateless queries at matched exclusion and depth |
| G5 | top-k / top-p exact against full enumeration |
| G6 | `project` matches brute-force filtering on a sample |
| G7 | support census (§8.1) reproduced on the pinned container |
| G8 | cost report present and complete (§7.1) |
| G9 | deterministic under `-j 1` vs `-j 96` |
| G10 | resumability (§9.3) |

**Not gates, but blocking for the science:** the LCP-over-runs member
(`LCP_RUNS.md`), without which `extend`/`relax` have no topology and this
document is unimplementable.
