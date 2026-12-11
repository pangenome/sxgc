# `xsa bridge`: longest prefix witnessed outside one document

```sh
xsa bridge index.sxi2 --from-pos 1 --exclude-doc 0 --corpus corpus.bin \
    --max-len 128 --min-len 1 --row-budget 32
```

`P` is a zero-based absolute byte offset: the query **starts at P**, not P+1.
`D` is a zero-based document id, not necessarily the source document. Supply
exactly the flat byte tape indexed by the container (for `build --input DIR`,
the files concatenated in build order). The container has no text. The command
checks tape length against `n-1` and reads back the final witness bytes. Neither
check authenticates the entire tape; a same-size unrelated file is not supported.

The source prefix stops at `min(P + N, end of source doc, EOF)`; with no
`--max-len`, search to the source document end. A positive prefix qualifies
if its bytes occur at any position whose **starting document** is not D. The
witness *may cross its own document end*; the source query never does. Use
`D = source_docid` to require a different document from the query's origin.

## Response: inspect `complete` before using `L` as a maximum

Success writes one JSON line, for complete and incomplete results alike:

- `L`, `found` (0 or 1), `complete`, `budget_exhausted`, `rows_examined`, `row_budget`.
- `min_len`: the minimum qualifying witness length (default 1).
- `from_pos`, `source_docid`, `exclude_doc`, `effective_max_len` describe this request.
- `interval`: `[l,r]` encodes **half-open** SA rows `[l,r)` of the returned
  prefix, including occurrences in D. `position`, `docid`, `doc_offset` name
  the first qualifying row in that interval. `lf_steps` and `rank_calls` are
  query navigation counters, separate from `rows_examined`.

| complete | found | meaning |
|---|---|---|
| true | 1 | `L` is the exact maximum within the requested scope |
| true | 0 | No nonempty prefix qualifies |
| false | 1 | `L` is a verified lower bound with a usable witness, **not** a certified maximum |
| false | 0 | No witness found *yet*; **not** a negative answer |

When `found=0`, `L=0` and all four interval/witness fields are `null` (not the
interval of the empty string). `budget_exhausted` is the negation of `complete`.
A refusal instead exits nonzero with a named error on stderr and no result line.

## Algorithm and cost

The predicate for length `k` is monotone: a witness for `k` witnesses every
shorter prefix at the same position. Probe the maximum effective length `K`
first. On a proven miss, probe length 1 to get a usable lower bound early;
then bisect between the longest certified hit and shortest certified miss.
Adjacent bounds certify maximality. There is no linear decrement through a
long tail of lengths that all fail. If the first probe spends the entire budget
before it can decide, there is no separately verified shorter witness.

Remap the source bytes once (m7); each probe searches in backward order (m1,
m12/m13). The prior probe's chain of suffix intervals can be reused through
the longest common suffix of the two probed prefixes. A shorter *prefix* is
not in general a shorter *suffix*: no right-extension or inverse rank step is
assumed. Visit candidate rows in increasing order. Each `locate_steps` (m11 +
exact LF walk) followed by `DocStarts::rank_start` (m15) costs **one row**.
Only a witness or exhausting the eligible search range decides a probe. Once
a longer prefix has failed, all rows of its interval are known excluded, so
skip that contiguous interval on subsequent probes. Never charge for skipped
rows; reexamining a row on another probe is charged again. If the next locate
would exceed the budget, stop before it and return the last verified answer.
Finishing on the last allowed row is still complete.

For `K` bytes there are `O(log(K+1))` probes and worst-case
`O(K log(K+1))` backward steps (two rank calls per uncached symbol), versus
quadratic for re-searching every length. Auxiliary search space is `O(K)`
beyond the existing qlite cache and mapped container. At most `R` rows are
located; for actual per-row LF lengths `s_i` the navigation costs
`sum(s_i)` LF transitions plus `rows_examined` m15 ranks. This does **not**
bound wall time: run-tail sampling imposes no small fixed upper bound on LF
distance, and a fresh `DocStarts::from_container` validates every document
gap at open. The prototype does not bypass either check or silently skip an
expensive row.

**Defaults and guard.** `--row-budget` defaults to **32**: a conservative
ceiling of 32 potentially expensive exact locates per one-shot request, not
an interval-width limit or a calibrated timeout. Zero is valid and returns an
explicit incomplete result without locating. Because rank work before even the
first locate is outside the row budget, this prototype **refuses** an effective
length above **4096 bytes**; retry with a smaller `--max-len` to ask a narrower
question. `--min-len N` (default 1) requires the witness to be at least N bytes.
A shorter witness is reported as `found=0 L=0`; `complete=true` then means
**no bridge of at least N bytes exists**. If N exceeds the effective maximum
length, the request is refused by name. Raising this guard needs a separate rank-work budget. Neither the
32-row default nor the 4096-byte guard promises 1.5 seconds on a 7.3 GB index.
Measure `rows_examined`, `lf_steps`, `rank_calls` and container-open cost on the
target before choosing a deployment budget.

## Tiny real-index gate

From the project root, run `python3 xsa/tests/bridge.py xsa/target/release/xsa`.
The gate builds a directory corpus, compares the result to a direct byte scan
and a separately sorted tiny suffix array, and checks exactness at the budget
boundary, incomplete witnesses, refusals, and both sides of document boundaries.

Measured on the gate's 91-byte, three-document corpus with `D=0` (release
build). The first two requests start at different copies of the phrase in A;
only B has the next `Z` of the first copy. The default allows four times the
larger of these two row counts; these are fixture measurements, not scale data.

| P | budget | rows examined | LF steps | rank calls | L | answer |
|--:|-------:|--------------:|---------:|-----------:|--:|:-------|
| 1  | 32 | 7 | 251 | 322 | 19 | complete, position 51, doc 1 +3, `[67,69)` |
| 21 | 32 | 8 | 233 | 230 | 18 | complete, position 51, doc 1 +3, `[66,69)` |
| 1  | 2  | 2 | 51  | 166 | 1  | exhausted, position 48, doc 1 +0, `[63,69)` |
| 0  | 32 | 1 | 1   | 98  | 0  | complete, no witness |
