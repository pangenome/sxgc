# Session retrieval workload — the reframe (emender, 8 Dec 2026, verbatim numbers)

The consumer's measured finding that redirects the session engine's
purpose, recorded as the workload spec for all session-channel work:

## The finding

An archive attached at the LOGITS confirms but cannot inform — its gate
fires only where the model's own recent bytes already match the archive,
so it can never supply a fact the model is missing. Measured:

- verbatim tasks whose gold span sits in the archive: pointer arms
  byte-identical to frozen, with the gate firing ZERO times;
- the same index used as RETRIEVAL (find span -> put it in the prompt ->
  let the model read it): 20/20 exact on those tasks vs 0/33 frozen,
  and 18/20 on a comprehension variant where the answer appears nowhere
  in the material (frozen 0/20, guesses only).

Consequence: the session channel's value is RETRIEVAL OVER THE
SESSION'S OWN HISTORY (facts the chain established earlier, re-supplied
later) — a many-reads, few-writes, medium-window workload, not per-byte
gate consultation. Freshness relaxes to visible-within-8-tokens.

## The actual schedules (from their code, not reconstructed)

- registered ladder (SAL-5): (1024, 32, 16, 8, 4) — no 64/128/192 rung.
- session frame window: {1024} when the gate consults; corpus-side
  pointer probes: {8..32} bytes.
- retrieval path (the one that works): one query with an 8-32 B term,
  then a 450-700 B span read by offset from their own text. Requires
  session-side LOCATE (positions), plus count.
- cadence, honest: batch-8 is planned, not measured. Real today:
  4 B appends at 1/token, one 64 B frame every ~3 tokens (the gate
  consults far less often than per byte), occasional 1024 B consult.

## Consequences for the engine

1. Session-side locate moves from refused-by-name (pilot scope) to
   roadmap: at session scale, per-block SA at full density costs ~4
   B/position (~12 MB for a 3 MB session); block-local walks bounded by
   the block sampling stride; positions are text-relative so appends
   and merges never invalidate them.
2. The pilot's measured cadence numbers already cover the real
   schedule (64 B frame 0.235/0.280 ms; appends 0.02-0.026 ms).
3. The relaxed freshness bound changes the merge policy space.
4. The 256 B worst case (1.189 ms p99, eight near-full suffixes) is
   back in scope because the 1024 rung makes it relevant.

## Term-length distribution (measured, 95 retrieval terms, task2 family)

min 11 B, median 20 B, p90 23 B, max 28 B. Buckets: 8-15 B = 24,
16-23 B = 62, 24-31 B = 9, 32+ B = 0. These are CONTENT-WORD PHRASES
(adjacent 2-3 grams, stopwords removed), weighted ~5x loose term hits.
Locate volume: 1 phrase query per phrase, up to 8 phrases, --limit 12
each -> <=96 positions per question, typically 40-80. THE LOAD SHAPE:
many small term queries, not one big scan. The session channel's
locate output must be ABSOLUTE positions into the appended text stream
(spans of 450-900 B are the consumer's own file, read by offset).

Economics update from the consumer: the retrieval path (phrase queries
+ locate) is the headline; the per-byte frame budget matters much less
than the earlier framing.

## The RAG boundary measurement and the ordering decision (emender, 8 Dec)

RAG numbers, 12 prose questions, paired, ceiling = oracle retrieval
12/12: frozen 0/12; MEM-crib (exact patterns, real-time batched) 2/12;
phrase scoring 3/12; BM25 7/12; hybrid BM25 + embeddings 7/12
(embeddings added NOTHING, needed an offline pass); oracle 12/12.

Exact-pattern retrieval UNDERPERFORMS plain BM25 on paraphrased
questions, and the counts say why: only 1-10 of 40-90 question
patterns occur in the corpus at all (worst: 1 pattern, 4 occurrences)
- a prose question shares almost no contiguous 8-40 B span with the
passage that answers it. Exact/positional retrieval is a PRECISION
instrument: spectacular where text repeats (identifier family 20/20
exact), structurally silent on paraphrase. Prose relevance is a
lexical-ranking problem their process solves with no index at all.

ORDERING DECISION: position-window (spatially spread) capped results;
row order as the cheap default when count <= limit. Rationale: their
scorer accumulates evidence into 250-500 B buckets and picks the
densest - proximity-based - and lexicographic row order is
uncorrelated with byte position, so a capped 12 rows can all land in
one suffix context and cluster detection becomes impossible. Recency:
out until a measured case wants it.

PROTOCOL SCOPE, settled by the consumer: the --session protocol is an
exact-span recall instrument over session history (identifiers, code,
quotes, facts the chain stated earlier) - the 0.03-0.05 ms phrase +
locate path that no lexical ranker can do - with position-window
ordering for unbiased cluster scoring. It is NOT a general retriever;
prose relevance stays outside the index.
