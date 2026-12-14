# `xsa sample-rows`

Expose exact systematic samples of every occurrence of an arbitrary byte
context, without materializing the occurrence interval.

```sh
xsa sample-rows --container C --contexts FILE \
  [--patterns-format lines|records] --k K [--docs-map DIR] \
  [--corpus FILE [--bytes N]] [--jsonl]
```

`--contexts -` is not a stdin shorthand; `FILE` is a path. Context records
are 1..65,536 bytes. `lines` strips the LF delimiter (the default);
`records` uses the query format's 0x1e delimiter and leaves LF as data.
`--patterns` is accepted as an alias for `--contexts`.

## Output

The output is JSONL whether or not `--jsonl` is supplied. It has a header,
one context record per input, zero or more sample records, and a trailer:

```json
{"type":"context","context_id":0,"length":16,"sha256":"…",
 "lo":123,"hi":128,"occurrences":5,"k_eff":4,"doc_source":"m15"}
{"type":"sample","context_id":0,"i":0,"offset":0,"row":123,
 "pos":90421,"lf_steps":3,"docid":7,"start_in_doc":511,"doc_next":1050,
 "continuation_at":90437,"end_branch":false,
 "continuation_bytes":7,"continuation_hex":"666f6f626172"}
```

Context bytes are never echoed; only their byte length and SHA-256 are
reported. `offset` is relative to `lo`, and `row = lo + offset`.

Every context uses ordinary BWT interval search, so there is no m20
depth-8 restriction. The interval is not materialized. Sampling performs
one m11-anchor + LF `locate_steps` per emitted row, regardless of interval
width.

## Sampling semantics

For a context interval `[lo, hi)` with `N = hi - lo` occurrences:

```
K_eff = min(K, N)
offset(i) = floor(i * N / K_eff),  i = 0 .. K_eff - 1
row(i) = lo + offset(i)
```

- `K >= N` returns every occurrence in exact row order.
- `K < N` is a **systematic sample over lex/suffix row index**, not a
  random sample and not a sample uniform over corpus byte positions.
- It is not the exact full-interval continuation histogram. Consumers
  estimating a population quantity must apply the inclusion/systematic
  grid weights themselves; xsa returns only the exact selected positions
  and bytes (and does not normalize or histogram them).
- `K = 1` selects the interval's first row under this schedule, matching
  `places --sample 1`; that is not a distribution sample.

`places --stride S` is deliberately different: offsets `0,S,2S,...` with
`ceil(N/S)` rows (not a K-coverage sample).

## Document and continuation semantics

`docid` and `start_in_doc` are emitted when m15 is embedded (preferred) or
when `--docs-map DIR` supplies XSEP starts; otherwise they are omitted and
the context record says `doc_source:"unavailable"`.

`--corpus FILE` is an exact-length corpus path and is only accepted with
document starts (embedded m15 or `--docs-map`). This is the same
boundary safety rule as the existing `read` path: positions are exact,
but xsa must not silently stream bytes across a document boundary.
The optional `--bytes N` defaults to 16 and requires `--corpus`.

For a sampled occurrence whose context begins at corpus offset `pos` and
has length L, the continuation starts at `at = pos + L`:

- if `at > doc_next`: `crossing_document_boundary:true`, zero bytes;
- if `at == doc_next` or `at == text_len`: `end_branch:true`, zero bytes;
- otherwise read `min(N, doc_next - at)` bytes and report
  `continuation_hex`, `continuation_bytes`, and `end_branch:false`.

Thus a short read at a document tail is explicit via `doc_next`; xsa
never substitutes bytes from the next document. `--bytes 0` is valid for
positions/docids without continuation bytes.

## Refusals

The first version refuses by name rather than silently changing shape for:

- missing `--container`, `--contexts`, or `--k`, nonpositive `--k`;
- `--bytes` without `--corpus`;
- context records outside 1..65536 bytes;
- corpus length different from the container's text length;
- `--corpus` continuation reads with no embedded m15 and no `--docs-map`;
- an empty context file.

There is no interval-size cap: only `K_eff` rows are located and printed,
so output size is controlled by K. Choosing K large deliberately asks
for that many records. There is no worker/serve protocol in this
one-shot version, and no normalized/histogram output.
