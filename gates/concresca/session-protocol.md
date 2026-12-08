# A session pipe for exact-span recall

[Wire contract](../../SERVING.md#session-phrase-retrieval-xsa-branches---session---serve---cross-doc) · [measured workload](session-retrieval-workload.md) · [pilot](session-retrieval-pilot.md)

Supply a fact to the prompt, not a logit gate that only confirms matches the
model already made. In the identifier tests retrieval was 20/20 vs 0/33
frozen. On paraphrased prose, exact phrase scoring was 3/12 vs BM25 7/12;
this pipe does not implement BM25, embeddings, span reads or relevance. It
returns the exact count and byte addresses for callers to read their own
450–900 B passages. No recency ranking. Up to eight small terms (consumer:
11–28 B, median 20), 12 offsets each, in one STEP with or without writes.

**Why position-window?** their proximity-bucket scorer needs unbiased cluster detection; lexicographic row order is uncorrelated with position and a capped 12 rows can all land in one suffix context

The buckets are 250–500 B. Quantiles of *all* matching starts, endpoints
included, sample the observed distribution deterministically, not necessarily
one hit per bucket and not a promise of a statistically unbiased estimator.
An entirely clustered term stays clustered; a long-range term exposes its
span. If uncapped, sorting buys nothing: return cheap row order.

**Engine.** One reverse BWT, with 5 byte values per six-symbol rope projection
(other bytes project to 0); the structural END is implicit. A byte append
inserts into every active projection at the old primary, the target rank
selects the new primary. A directory of row leaves stores one exclusive
forward end per reverse-SA row. Inserting the new end at that primary never
renumbers an old end; moving leaves changes row addresses, not text addresses.
Searching the phrase left-to-right returns one interval; end minus phrase
length is its absolute start. No per-text-block searches (which lose `bc`
in `ab|cd`), LF walks, static-index rebuilds or indexes of future bytes.

Capped queries trade work for spatial coverage: for width W, full selection
costs O(W log W) sort time and O(W) scratch, bounded here by the 4 MiB
session ceiling. Limit zero needs only count. The 0.5 ms budget applies to
the measured grown-session content phrases, not a one-byte term covering a
whole session. A position range-selection index would need new maintenance
and measurement, not just a cheaper wire encoding.

**Dependency gate.** Fetched and read the pinned upstream license before
integration: [MIT text](../../xsa/runtime/session/third_party/ropebwt3/LICENSE.txt),
[exact revision, file hashes and scope](../../xsa/runtime/session/third_party/ropebwt3/PROVENANCE.md).
Only rope/rle sources/headers; reuse already banked Apache-2.0 libsais. No
network fetch in a product build. One process per stream bounds ownership and
backpressure, not host-wide admission. Publication is eager within the open
bounds; the open journal is not a write-ahead log. This is a prototype, not
a hard token SLA or a multi-tenant service.
