# `xsa sample-rows`

Expose exact systematic samples of every occurrence of an arbitrary byte
context, without materializing the occurrence interval.

```sh
xsa sample-rows --container C --contexts FILE \
  [--patterns-format lines|records] --k K [--docs-map DIR] \
  [--corpus FILE [--bytes N]] [--tier1-manifest PATH] [--jsonl]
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
xsa sample-rows --serve --container C [--docs-map DIR] [--corpus FILE] \
  [--tier1-manifest PATH]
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

## Tier-1 tokenizer sidecar (`--tier1-manifest PATH`)

`--tier1-manifest PATH` binds an Emender Tier-1 tokenizer sidecar (schema
`tokenizer-sidecar-tier1-manifest-v1`) to `sample-rows` in both one-shot JSONL
and `--serve` binary mode. Without the flag, every existing byte of output and
every protocol field is unchanged.

At startup, before any header or ready line is written, xsa fails closed on:

- manifest schema, canonical checksum over the `files` receipts map
  (SHA-256 of sorted-key, no-space JSON), and every listed file's exact bytes
  and SHA-256, verified by bounded streaming reads;
- the manifest container's canonical path, exact bytes and SHA-256, plus the
  container version and flags from the opened reader;
- the raw m15 member's bytes, SHA-256, CRC-32, document count and text length
  against the reader/m15 structure;
- tokenizer file path/SHA-256 and `vocab_size` (100278 for the accepted
  Tier-1 policy);
- the framing policy and map:
  - `xsep_v1_flags1_last_partial_tail` (A3): flat `map` with seps
    path/hash/flags/stride/doc_count and JSON `per_document.file`;
  - `xpm1_pile_seps_meta_v1` (A10): nested `map.seps` and `map.meta` with a
    non-null `document_structure.meta_sha256`, XPM1 `row_bytes=34` and
    `partial_tail=true`, and seps flags=1, stride=64, matching doc_count;
  - A3 policy cannot be used to downgrade an A10 manifest, and missing,
    unknown, partial-tail-mismatched or meta-less policies are refused;
- per-document documents/token counts: A3 JSON document rows (bytes/SHA,
  ordinal `doc_id`, content intervals/framing offsets, cumulative
  `token_index_first`, and `token_counts_sha256` over the u32le token-count
  array); A10 32-byte LE document rows (`documents_schema`) plus the
  `token_counts` file bytes/SHA and cross-checks between counts and doc rows;
  future `per_document.format` values `json-documents-v1` and
  `bin32-docrows-v1` are recognized when consistent with the schema. Seps/m15
  starts, content ends, framing offsets/lengths and flags must be consistent
  with the policy, the m15 ordinal document table, and the container text
  length;
- if `--docs-map DIR` is passed, its `seps.bin` (and `meta.bin` for A10) must
  match the manifest hashes;
- if `--corpus FILE` is passed, its exact length and SHA-256 must match
  `raw_corpus`; without `--corpus` the raw file is never read, but manifest
  `raw_corpus.bytes` must equal the m15 text length.

The boundary bitvector and token-ID stream are mapped read-only. The boundary
file must have exactly `ceil(bits_length/8)` bytes, `bits_length == text_len`,
zero tail pad bits, and a popcount equal to the manifest `ones` and total
document token count; only bounded rank checkpoints (one u64 per 512 bytes)
are built in memory. The 17-bit LSB-first token-ID stream is never loaded into
the heap; token IDs are read lazily at their global token index and must be
`< vocab_size`.

### Join semantics

The sample-rows join domain uses the global raw byte offset `pos` and the m15
ordinal `docid` already emitted by sample-rows; it evaluates the sidecar's
raw-position `lookup_byte(docid, pos)` rather than the content-boundary
coordinate lookup. A3 content ends are `next_start - 1` for non-last docs and
`text_len` for the last partial tail; A10 uses XPM1 `[offset, offset+length)`,
zero-length documents, a framing byte at `content_end` for non-last docs, and
no framing byte on the last partial tail.

- A raw framing byte (or a zero-length document's framing position) is
  `FRAMING`; `EMPTY_DOC` and `DOC_END` remain document-scoped statuses.
- A non-empty content start/token start is `BOUNDARY`; other content bytes
  are `INTERIOR`.
- `pos >= text_len` (the virtual END row, with no docid) is `OUT_OF_RANGE`,
  never `DOC_END`.
- `CROSS_DOC` is reserved for caller-supplied docid mismatches; sample-rows
  derives the docid from m15.
- A `BOUNDARY` row reports `doc_token_count` from the documents table,
  `token_global_index = rank1(pos)`, `token_index_local = rank1(pos) -
  doc_token_first`, and `token_id` from the 17-bit stream at the global
  index; values must be in range and `token_id < vocab_size`.

The join is purely additive. Existing `i`, `offset`, `row`, `pos`,
`lf_steps`, `docid`, `start_in_doc`, `doc_next` (m15 next start),
`crossing_document_boundary`/`end_branch` flags and continuation bytes are
unchanged. A sample whose context starts at a `0x1e` framing byte reports
`tier1_status:"FRAMING"` while its existing flags/continuation remain as
before.

### One-shot JSONL with `--tier1-manifest`

The header and trailer gain `"tier1_bound":true` and
`"tier1_manifest_sha256":"<hex>"` (SHA-256 of the manifest file bytes). Each
sample record gains `"tier1_status"`; only `BOUNDARY` adds `"token_id"`,
`"token_index_local"`, `"token_global_index"` and `"doc_token_count"`.
Context records are unchanged. Without the flag, none of these fields appear
and the output is byte-identical to the existing command.

### Serve binary with `--tier1-manifest`

Existing context and sample headers are unchanged. After each sample's
continuation bytes, a fixed 32-byte little-endian tail is appended:

```
u32 status_code          # 0 BOUNDARY, 1 INTERIOR, 2 FRAMING, 3 EMPTY_DOC,
                         # 4 DOC_END, 5 OUT_OF_RANGE, 6 CROSS_DOC
u32 token_id             # 0xffffffff for non-BOUNDARY
u64 token_index_local    # 0xffffffffffffffff for non-BOUNDARY
u64 token_global_index   # 0xffffffffffffffff for non-BOUNDARY
u64 doc_token_count      # 0xffffffffffffffff for non-BOUNDARY
```

The +32 bytes per sample are included in the response-size check. The ready
line keeps its existing fields and appends
` tier1=1 tier1_manifest_sha256=<hex>` after `frame=u32le`. Without the flag,
no tail or ready-line suffix is emitted and the protocol is bit-identical.

Limits are deliberate and shared by one-shot/serve where applicable: 1024
contexts per frame, K<=65536 per context, 65536 total sampled rows per
frame, 65536 requested continuation bytes per sample, and 256 MiB request
and response frames. Context records remain 1..65536 bytes. Split large
requests into multiple frames. All response fields and positions are exact;
the same systematic-row caveats as the one-shot command apply.
