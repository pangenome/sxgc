# `xsa consult` token XSTK3 interface contract

**One command, no new subcommand:** `xsa consult --container FILE` self-dispatches on the
container header. SXI2 is the unchanged byte256 v3/v4 path; global XSTK3
(`XSTK3\0\0\0`) is token100280 with a virtual END tape + `DocumentTable`
(no stored SEP/TERM symbols; TERM `100279` is retired, virtual SEP `100278`
is synthesized at query time from document ends). The alphabet/boundary policy
comes from the index (no alphabet threshold/codec chooser). Byte SXI2 consult
v3/v4 byte outputs and the byte `branches --serve` path are untouched.
Normative format: `docs/xstk3-token-virtual-end-format.md`; old XSTK2 is
refused by name (`TOKEN_INDEX_SUPERSEDED_XSTK2_REFUSED`).

**Validated binary (XSTK3 product switch):** `/home/erikg/sxgc/xsa/target/release/xsa`
SHA-256 `e150e8521fe98d8bf08cb32f43a3ce1ebe8058d6954e4a19151db9030cacd93e`
(`gates/token_space_xstk3_product.py` records the exact binary sha on each run).
**Canonical full contract:** `CONSULT.md` §"Token alphabet (XSTK3 — current; old XSTK2 historical)"
and §"Token exact summary rows and operations". This file is the compact implementation note.

## 1. Batch token windows (JSONL, `--windows FILE --output FILE`)

`{"doc": D, "start": S?, "base": B?, "left": K?, "prefix": [content ids...], "tokens": [content ids... or SEP]}`
- `doc` required; `start` default 0; `left` 1..=1024 (default `--left`); `prefix` optional
  preceding content tokens (last `left` kept); `tokens` required nonempty; content ids
  0..=100277 or SEP=100278 sentinel; TERM refused. Rolling context = last <=left content
  tokens since the last SEP. Each `tokens[i]` predicts the next symbol from that context;
  a SEP position predicts the document-end branch then resets context. Empty context ->
  empty histogram (never global corpus totals). No cross-document occurrences; SEP is in
  the histogram, TERM never is; `width=sum(counts)`, `eof=sep_count=count(SEP)`.
- If `doc < index.doc_count`, `docid=doc` and `base` defaults to the derived
  XSTK3 virtual start `virtual_start_global(doc) = start_d + doc` (the old
  XSTK2 content+SEP coordinate, preserved for batch compatibility; an explicit
  mismatch is refused); otherwise `docid=u64::MAX` and `base` defaults to 0.
  `off=base+start+i`; tail `depth=start+i`. Stored tape ordinals are content
  ordinals; virtual SEP branches never occupy stored positions.
- Optional exact exclusions: `--exclude-source` (bit2), `--doc-restrict` (bit3; cap
  `--doc-restrict-cap` default 1024), `--exclude-doc-source` (bit5; cap `--boundary-cap`
  default 8192). Both doc flags -> empty; require valid index doc id. `--cross-doc`,
  `--rows-v4`, `--resume`, `--bin`, `--corpus`, `--docs`, `--cache-gb` refused by name in
  token v1. `-j`/`--chunk-rows`/`--rss-gb` accepted and journaled; v1 batch streams one
  window at a time with no per-position accumulation.

### Row formats
- Default **v5 full histogram**: header `XSACONS1 | u32 5 | u32 100280`; row
  `u32 nsym | u16 ctxlen | u16 flags | u64 doc | u64 off | u64 width | u64 eof |
   nsym x {u32 symbol | u64 count} | u64 docid | u64 base | u64 depth`
  (40 + 12*nsym + 24 B). Pairs count-descending, symbol-ascending; include SEP, never TERM.
- Opt-in **v6 summary** (`--summary`, alias `--summary-rows`; optional `--top-k K`,
  K 0..=64; `--top-k` requires `--summary`; `--summary` refused with `--serve`): header
  `XSACONS1 | u32 6 | u32 100280`; fixed 128 B + `12*topk_used` + 24 B tail:
  `u32 topk_used | u16 ctxlen | u16 flags | u64 doc | u64 off | u64 width | u64 eof |
   u64 content_support | u32 distinct_support | u32 0 |
   u64 entropy_bits_q32_32 | u64 top1_count | u64 top2_count | u64 singleton_count |
   u64 simpson_q32_32 | u64 sum_count_sq_lo | u64 sum_count_sq_hi |
   u64 boundary_fraction_q32_32 | u64 0 |
   topk_used x {u32 symbol | u64 count} | u64 docid | u64 base | u64 depth`.
  `width=raw_support`, `eof=sep_count`; flags are identical to v5. Default v5 is never
  truncated silently; v6 is explicit. Journal `.journal` records
  `format=token_summary_rows version=6 summary_rows=1 top_k=K`, commits rows sha every
  `--chunk-rows`, and ends `CONSULT_DONE` with positions/output_bytes/rows_sha256/RSS.

## 2. Persistent online session (`--serve`, protocol `XTQC1`)

`xsa consult --container INDEX.xstk3 --serve` opens the index once, writes
`CONSULT_TOKEN_READY ... online=1 protocol=XTQC1` on stderr, and exchanges frames
`u32 LE payload_len | payload` on stdin/stdout (payload <= 16 MiB; one flushed reply per
request; diagnostics stderr only). EOF between frames closes normally.

HELLO request payload = literal `XTQC1`. HELLO reply (133 B):
`XTQC1 | u32 alphabet=100280 | u32 vocab=100278 | u32 sep=100278 | u32 term=100279 |
 u64 doc_count | u64 token_count | u64 symbol_count | u64 separator_count |
 u64 terminator_count | 32B logical_index_sha256 | u32 max_depth=1024 |
 u32 max_locate=65536 | 32B root_ptr`.

Pointer = 32 B `XTP1 | u32 depth | u64 lo | u64 hi | u64 index_tag`; `index_tag` = LE first
8 bytes of logical_index_sha256; root is depth0, lo0, hi=symbol_count. Stateless (no server
pointer table); pointers from another index are refused
`CONSULT_TOKEN_PROTOCOL_PTR_INDEX_MISMATCH`. Pointer `depth` is semantically
mandatory for every pointer operation (DocumentTable boundary validation and
`end_is_doc_end` depend on it). A zero-depth pointer/context is empty
(OFF_CORPUS), never global corpus totals.

### Existing full-histogram operations (unchanged)
- `0x01 QUERY`: `op | u32 depth | depth*u32 content token`; reply `0x81`
  (76 B + 12 B/branch: status, ptr, raw/content/sep u64, nsym, query_ns, pairs count-desc/
  symbol-asc including SEP never TERM).
- `0x02 EXTEND`: `op | 32B ptr | u32 content token`; appends one token in O(1) FM ranks;
  reply `0x81` with new pointer + histogram.
- `0x03 BRANCH`: `op | 32B ptr`; reply `0x81` (exact validated histogram).
- `0x04 LOCATE`: `op | 32B ptr | u32 limit<=65536`; reply `0x84` (76 B + 40 B/occurrence:
  row, doc_id, token_global_index, token_index_local, next_symbol, flags bit0=end_is_doc_end).
  `row` is an XSTK3 global rank (not comparable to old XSTK2 row numbers);
  semantic occurrence fields are unchanged (`next_symbol` is virtual SEP iff
  `end_is_doc_end`; TERM never emitted).

### Exact summary operations (`0x05`–`0x08`)
Summary core (104 B, little-endian):
`u8 status (0 OFF_CORPUS,1 FORCED,2 FORK) | u8 0 | u16 topk_used | u32 distinct_support |
 u64 raw_support | u64 content_support | u64 sep_count | u64 entropy_bits_q32_32 |
 u64 top1_count | u64 top2_count | u64 singleton_count | u64 simpson_q32_32 |
 u64 sum_count_sq_lo | u64 sum_count_sq_hi | u64 boundary_fraction_q32_32 |
 u64 query_ns`.
All fields are exact over the FULL histogram (no sampling/shortlist): SEP is a normal
branch in distinct/entropy/top-k; TERM never appears. `top1_count` is max branch count,
`top2_count` second highest (ties counted; 0 if <2), `singleton_count` branches with count1;
`sum_count_sq_lo/hi` exact `Σ c_i²`; `simpson_q32_32=floor(Σc_i²·2³²/N²)`;
`boundary_fraction_q32_32=floor(sep·2³²/N)`;
`entropy_bits_q32_32=floor(H·2³²)` with `H=log2 N - (1/N)Σ c_i log2 c_i` computed by a
deterministic integer Q48 log2 (atanh series, ln2 Q48 constant 195103586505167; error <1 LSB
of Q32.32). Optional top-k pairs follow the core in `(-count, symbol asc)` order, include
SEP when ranked, never TERM.

- `0x05 SUMMARY_PTR`: `op | 32B ptr | u8 top_k` (34 B) -> `0x85`.
- `0x06 SUMMARY_QUERY`: `op | u32 depth | depth*u32 content token | u8 top_k` -> `0x85`.
- `0x07 EXTEND_SUMMARY`: `op | 32B ptr | u32 content token | u8 top_k` (38 B) -> `0x85`
  with extended pointer + summary.
- `0x08 LADDER_SUMMARY`: `op | u32 ctx_len | ctx_len*u32 content token |
  u32 ndepths | ndepths*u32 depths | u8 top_k` -> `0x86`, one entry per requested suffix
  depth in request order. `ctx_len<=1024`, `depths` strictly increasing in `1..=ctx_len`,
  `1<=ndepths<=64`; depth d means the last d context tokens.
Reply `0x85` (140 B + 12*topk_used): `0x85 | u8 version=1 | u16 top_k | 32B ptr |
104B core | pairs`. Reply `0x86` (8 B + entries): `0x86 | u8 version=1 | u16 ndepths |
u16 top_k | u16 0`, then per entry `u32 depth | 32B ptr | 104B core | pairs` (140 B +
12*topk_used). `top_k` in the reply is requested; core `topk_used` is emitted count.
Top-k limit >64 refused `CONSULT_TOKEN_SUMMARY_TOPK_REFUSED`; bad ladder depths
`CONSULT_TOKEN_LADDER_DEPTHS_REFUSED`; malformed frames named `..._BAD_*` refusals; no
partial reply. Existing `0x81`/`0x84` replies are unchanged.

### Exact count and scoped summary (`0x09`, `0x0A`)
- `0x09 COUNT_PTR`: `op | 32B ptr | u32 symbol` (37 B) -> reply `0x89` (68 B):
  `0x89 | u8 version=1 | u16 0 | 32B ptr | u32 symbol | u32 0 | u64 count |
   u64 raw_support | u64 query_ns`. Exact next-symbol count at the pointer after
  XSTK3 DocumentTable boundary validation (candidate interval rows are
  validated; empty/zero-depth pointer returns `(0,0)`). `symbol` content or
  virtual SEP `100278`; retired TERM `100279`/out-of-vocab refused
  `CONSULT_TOKEN_COUNT_SYMBOL_REFUSED`. Cost is candidate-interval-row
  proportional, not an O(levels) rank_symbol one-shot; no sampling.
- `0x0A SUMMARY_PTR_SCOPED`: `op | 32B ptr | u64 doc_id | u32 own_symbol | u8 flags |
  u8 top_k | u16 reserved(0)` (49 B) -> reply `0x85`. `flags`: bit0 exclude_source (remove
  one occurrence of own_symbol content/SEP), bit1 doc_restrict (histogram restricted to
  index doc doc_id), bit2 exclude_doc_source (remove all occurrences in doc_id); other bits
  refused `CONSULT_TOKEN_SCOPE_FLAGS_REFUSED`. Doc flags require `doc_id<doc_count`
  (`CONSULT_TOKEN_DOC_SCOPE_REQUIRED`), use exact candidate-interval row validation
  bounded by server `--doc-restrict-cap`/`--boundary-cap` (defaults 1024/8192,
  applied to candidate rows before validation), refusing past cap
  `CONSULT_TOKEN_DOC_SCOPE_REFUSED`; both doc flags -> empty OFF_CORPUS. Reply is `0x85`.

## 3. Refusals / limits / non-claims
Depth/context cap 1024, frame cap 16 MiB, locate limit 65536, top_k 64; content tokens only
in contexts; virtual SEP `100278` is allowed as observed/own symbol in COUNT/scoped-own and
appears in histograms/summaries/batch EOF; retired TERM `100279` is never accepted or emitted.
No tokenizer/raw/docs-map is required for token next-symbol queries (they remain optional
byte-span mapping sources; byte-span READ/excerpt is not in this token consult v1; Emender
owns token-map excerpt handling). No Tier1/Tier2/raw/map/index asset was mutated; no
serving/scale/G4/Pile/Tier2-100GB claim. Development-only interface for adapter experiments.
