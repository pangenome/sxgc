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

## Serve protocol

The same sampling path is available without restarting xsa per token. It is
still exact sampling, not a histogram API:

```sh
xsa sample-rows --serve --container C [--docs-map DIR] [--corpus FILE]
```

There is no `--contexts`, `--k`, or `--bytes` option in serve mode; K and the
requested continuation length are per-context fields in each request. The
server writes one length-prefixed binary response frame per request frame and
flushes it immediately. Multiple contexts in one frame are answered in order.

All integers are little-endian. A frame starts with a u32 payload length,
then the payload:

```
request payload:
  u32 context_count
  repeated context_count times:
    u64 context_id
    u32 k
    u32 continuation_bytes_requested
    u32 context_len
    u8  context[context_len]

response payload (context_count != 0xffffffff):
  u32 context_count
  repeated context_count times:
    u64 context_id
    u32 status
    u32 context_len
    u64 lo, hi, occurrences, k_eff
    u32 doc_source        # 0=unavailable, 1=embedded m15, 2=docs-map
    u32 sample_count      # k_eff when status is 0 or 3, otherwise 0
    repeated sample_count times:
      u64 i, offset, row, pos, lf_steps
      u64 docid           # u64::MAX when no document starts resolve pos
      u64 start_in_doc    # zero when docid is unavailable
      u64 doc_next        # zero when docid is unavailable
      u32 flags
      u32 continuation_len
      u8  continuation[continuation_len]
```

`status` is 0 for normal samples, 1 for an invalid context length, 2 for an
over-limit K/continuation request, and 3 when positions are valid but
continuation bytes were requested without a configured `--corpus`.
`flags & 1` means docid/start/doc_next are valid; bit 2
(`0x02`) means the context crosses the document boundary; bit 4 (`0x04`) is
the end branch; bit 8 (`0x08`) is end-of-text; bit 16 (`0x10`) means the
server has a corpus path (continuation data is present when
`continuation_len > 0`). A zero `continuation_len` is a valid result, not a
missing sample.

A framing/protocol error returns `u32 context_count = 0xffffffff`, followed
by `u32 error_code`, `u32 message_length`, and message bytes. Error codes:
1 = too many contexts, 2 = malformed/truncated frame, 3 = too many samples,
4 = request/response frame too large.

Limits are deliberate and shared by one-shot/serve where applicable: 1024
contexts per frame, K<=65536 per context, 65536 total sampled rows per
frame, 65536 requested continuation bytes per sample, and 256 MiB request
and response frames. Context records remain 1..65536 bytes. Split large
requests into multiple frames. All response fields and positions are exact;
the same systematic-row caveats as the one-shot command apply.
