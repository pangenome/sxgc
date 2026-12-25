# `xsa consult` token XSTK2 interface contract — implementation W132

**One command, no new subcommand:** `xsa consult --container FILE` self-dispatches on the
container header: SXI2 -> unchanged byte256 v3/v4 path; XSTK2 (`XSTK2\0\0\0`) -> token100280.
The alphabet/SEP/TERM policy is read from the index (no alphabet threshold / codec chooser).

Canonical full contract: `CONSULT.md` section "Token alphabet (XSTK2) — the same `xsa consult` command"
SHA-256 `6beb6c6177d77bf1286060046ca070e2353827df8a38fe6d296964d5d07c2760`.

## Batch token windows (JSONL)

`{"doc": D, "start": S, "base": B?, "left": K?, "prefix": [content ids...], "tokens": [content ids... or SEP=100278]}`
- `doc` required; `start` default 0; `left` 1..=1024 (default --left); `prefix` optional preceding
  content context (last `left` kept); `tokens` required nonempty; content ids 0..=100277 or SEP sentinel;
  TERM refused. Each token position predicts its next symbol from the rolling context; SEP predicts the
  document-end branch then resets context. Empty context -> empty histogram (never global totals).
- `base` is global token-symbol coordinate of document content start; if `doc < doc_count` it resolves
  from `index.doc_row(doc).content_start` and an explicit mismatch is refused.
- Flags: `--exclude-source` (subtract own position branch; bit2), `--doc-restrict` (restrict to source
  index doc; bit3; cap --doc-restrict-cap default1024), `--exclude-doc-source` (remove source index doc;
  bit5; cap --boundary-cap default8192). Both doc flags -> empty histogram; require valid index doc id.
  `--cross-doc`, `--rows-v4`, `--resume`, `--bin`, `--corpus`, `--docs`, `--cache-gb` refused by name in
  token v1. `-j`/`--chunk-rows`/`--rss-gb` accepted+recorded; row processing is bounded streaming per window
  (no per-position accumulation).
- Output rows v5 header `XSACONS1 | u32 5 | u32 100280`; row:
  `u32 nsym | u16 ctxlen | u16 flags | u64 doc | u64 off | u64 width | u64 eof |
   nsym x {u32 symbol | u64 count} | u64 docid | u64 base | u64 depth`
  fixed 40 + 12*nsym + 24 B; pairs count desc/symbol asc, include SEP, never TERM; width=sum(counts);
  eof=sep_count=count(SEP); flags bit0 eof>0, bit1 truncated, bit2 excluded, bit3 restricted,
  bit4=0 exact, bit5 doc-excluded. Journal `<output>.journal` CONSULT_OPEN/COMMIT/DONE; new output file.

## Persistent online `--serve` (XSTK2 token; protocol XTQC1)

`xsa consult --container INDEX.xstk2 --serve` opens once and speaks frames
`u32 LE length | payload` (payload <=16MiB; one flushed reply per request; diagnostics stderr only).

HELLO request payload = literal `XTQC1` (5 B). HELLO reply (133 B):
`XTQC1 | u32 alphabet=100280 | u32 vocab=100278 | u32 sep=100278 | u32 term=100279 |
 u64 doc_count | u64 token_count | u64 symbol_count | u64 separator_count | u64 terminator_count |
 32B logical_index_sha256 | u32 max_depth=1024 | u32 max_locate=65536 | 32B root_ptr`.

Pointer 32 B: `XTP1 | u32 depth | u64 lo | u64 hi | u64 index_tag` (tag = LE first 8 bytes of
logical_index_sha256); root = depth0, lo0, hi=symbol_count. Stateless (no session pointer table).

Operations:
- `0x01 QUERY`: `op | u32 depth | depth*u32 content token` -> exact branch histogram + pointer.
- `0x02 EXTEND`: `op | 32B ptr | u32 content token` -> appends token (O(1) FM ranks), new pointer + histogram.
- `0x03 BRANCH`: `op | 32B ptr` -> histogram at pointer.
- `0x04 LOCATE`: `op | 32B ptr | u32 limit` (<=65536) -> up to limit occurrences without resending context.

QUERY/EXTEND/BRANCH reply (0x81, 76 B fixed + 12 B/branch):
`0x81 | u8 status(0 OFF_CORPUS,1 FORCED,2 FORK) | u16 0 | 32B ptr | u64 raw_support |
 u64 content_support | u64 sep_count | u32 nsym | u32 0 | u64 query_ns |
 nsym x {u32 symbol | u64 count}` (count desc/symbol asc; includes SEP, never TERM; width=sum(counts)).
LOCATE reply (0x84, 76 B fixed + 40 B/occurrence):
`0x84 | u8 0 | u16 0 | 32B ptr | u64 rows_located | u64 raw_support | u64 token_lf_steps |
 u64 max_token_lf_steps | u32 n_occurrences | u32 0 | n x {u64 row | u64 doc_id |
 u64 token_global_index | u64 token_index_local | u32 next_symbol | u32 flags(bit0=end_is_doc_end)}`.

Limits/errors: depth<=1024, locate limit<=65536, frame<=16MiB, content tokens only (no SEP in contexts,
TERM never); invalid frame/pointer/tag/token exits nonzero with named stderr diagnostic. EOF between
frames closes normally. Token index self-describes alphabet and does not need tokenizer/raw/map for
next-symbol queries. Byte SXI2 consult v3/v4 and existing byte `branches --serve` are untouched.

## Binary availability and verification

- Product binary: `/home/erikg/sxgc/xsa/target/release/xsa` SHA-256 `36455073190eb4aaf4bf15d7695f4b89e776796316ada8d9502a138528080605`
- Main commit `a9c6d0d1` (implementation + CONSULT.md contract + `xsa/tests/consult_token.py`)
- A3 batch/online test: `logs/consult_token_test.log` (batch parity, SEP included/no TERM, exclude-source,
  left truncation, online QUERY/EXTEND/BRANCH/LOCATE)
- Byte SXI2 v3/v4 byte-identity vs archived W130 binary: `logs/byte_v3_v4_pins.log` (identical)
- 100MB/1GB online open+query+extend smoke: `logs/online_100mb_1gb.log`
- Rust tests: `qlite::consult_tests` 7/8 (one pre-existing baseline failure
  `document_exclusion_is_row_bit_5_independent_of_position_bit_2`, same as W126-W131 baseline;
  no new failure); `xstk2::tests` 2/2 pass.
- Known v1 limits: token batch JSONL only, no token `--resume`, sequential per window (jobs recorded),
  no byte-span mapping; byte online remains `branches --serve`; no Tier1/Tier2/raw/map mutation.
