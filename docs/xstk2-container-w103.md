# W103 — XSTK2 v2 global token-space container lab prototype (writer/reader/query)

> **SUPERSEDED (XSTK3 product switch):** `docs/xstk3-token-virtual-end-format.md`
> is the current normative token-space format spec. XSTK3 v3 replaces stored
> SEP/TERM tape symbols with a virtual END + `DocumentTable`, has no
> `token_starts` member, synthesizes virtual SEP `100278` at query time, and
> retires TERM `100279`; old `XSTK2` files/pins are refused/historical only.
> This document is retained read-only as historical XSTK2 evidence; old XSTK2
> logical/container pins are retired and not acceptance targets. Historical
> receipts are byte-unchanged. Current product gate:
> `gates/token_space_xstk3_product.py`.


- **Lane:** W103 (lab/prototype only; **acceptance is NOT claimed**).
- **Baseline:** SXGC main `3d428429` (`receipt: bind Emender W100 bounded acceptance
  and W101 XSTK2 global contract confirmation`). Isolated worktree, one writer;
  no push/merge.
- **Governing charter:** `docs/token-space-index-charter.md`; format/query
  contract: `docs/xstk2-token-space-index-format-w101.md`; global model/evidence:
  `docs/token-space-index-global-w100.md`.
- **Scope:** bounded lab implementation of the XSTK2 v2 global container
  reader/writer/query around the W100/W101 global model: 560 B header, 72 B
  member directory/footer, global `docs`/`token_starts`, one global 64-bit
  C table, one global wavelet, one global SA sample array, optional
  `exec_range_dir` (global row/base/run/carry only; excluded from
  `logical_index_sha256`; never read by query), optional direct tokenizer
  `span_binding`, fail-closed XSTK1/SXI2/version/hash/structure refusals, and
  global-only `next-token`/`count`/`branch`/`query` in the frozen
  `sxgc-arch-b-token-view-next-token-schema-v1` JSONL schema with deterministic
  lines/jsonl batch, sidecar-free direct span mapping default and optional
  read-only lab Tier-1 stand-in verification.
- **Not authorized / not run:** no product `xsa/src`/default/flag/format edit,
  no `xsa` build or product gate, no A10/10 GB/100 GB/Pile/serving/scale run,
  no Emender/Tier-1/Tier-2/container mutation, no sharded XSTK1 target
  semantics, no SXI2 change, no push/merge.
- **Deliverables:** `gates/xstk2_container_lab.cpp`,
  `gates/token_space_xstk2_w103.py`, this doc, and the receipt directory
  `gates/receipts/architecture-b/token-space-index/xstk2-container-w103/`
  (`README.md`, `checks.json`, `metrics.json`, `identity.json`,
  `design_confirmation.json`, `guard_report_product_baseline.json`, `logs/`).

## 1. XSTK2 v2 container implemented (lab)

Magic `XSTK2\0\0\0`, `format_version=2`, `flags=0`, `header_bytes=560`,
`member_entry_bytes=72`, little-endian, 64-bit offsets, SHA-256 identity/member
hashes. Every header field of W101 §3.2 is written and validated fail-closed:
alphabet/symbol policy (`vocab_size=100278`, content `0..100277`, `SEP=100278`,
`TERM=100279`, `alphabet=100280`), `wavelet_levels=17`,
`rank_block_bits=512`, `sa_stride=64`, `policy_id in {1,2}`,
`orientation_id=1` (codec 1), `hash_id=1`, `input_mode_id in {1,2,3}`, global
counts (`N = token_count + doc_count + 1`, `separator_count == doc_count`,
`global_terminator_count == 1`), 11 x 32 B identity hashes, manifest member
receipt, and `global_suffix_codec_id=1`. Codec 2 is explicitly refused by name
in the lab (candidate not enabled); unknown/legacy ids refused.

Members written in ascending id order, 8-byte aligned:

| id | member | codec | notes |
|---:|---|---:|---|
| 1 | `manifest` | 1 | canonical sorted-key JSON `xsa-token-space-index-manifest-v2`; receipts for all non-manifest members; no sharded fields |
| 2 | `docs` | 2 | magic `XSTD2`, 16 B rows: `token_first_global`, `token_count`, `flags(bit0 empty)` |
| 3 | `token_starts` | 3 | magic `XSTT2`, 16 B rows: `token_first_global`, `virtual_start_global = token_first + doc_id` |
| 4 | `exec_range_dir` | 4 | optional iff `execution_range_count > 0`; `XSRD2`, 88 B rows with global row start/end, global base, global run base, per-range carry SHA-256; execution-only |
| 5 | `span_binding` | 5 | optional direct span binding (`XSPB2`): policy id, doc count, 6 binding hashes + optional tier-1 manifest hash; `raw_sha256` is the bound raw extent hash (`[0,N)` for `--limit-bytes` builds) |
| 32 | `global_c_table` | 6 | `XGTC2`: `(sigma+1)` 64-bit cumulative counts |
| 33 | `global_wavelet` | 7 | `XGWV2`: 17-level global wavelet, LSB-first packed bitvectors + 512-bit cumulative rank blocks |
| 34 | `global_sa_samples` | 8 | `XGSA2`: `ceil(N/64)` 64-bit global `SA_R[64k]` samples |

Fail-closed open validation covers: magic/version/flags/header bytes, reserved
fields, fixed symbol/codec parameters, count formulas, `global_terminator_count
== 1`, `separator_count == doc_count`, docs tiling (`token_first` starts 0,
strict increments, sum, empty flag iff count 0), token_starts tiling
(`virtual_start = token_first + doc_id`, contiguous virtual axis, final SEP at
`N-2` and TERM at `N-1`), C-table bounds/monotonicity/frequencies
(`freq(TERM)=1`, `freq(SEP)=doc_count`, content sum), wavelet structure/rank
blocks/zero padding/zero totals, exact C-vs-wavelet BWT frequency equality,
SA sample count/bounds/uniqueness, execution range tiling/global-only fields,
span binding hashes/agreement, manifest agreement (header/directory/receipts/
identity/logical digest/span policy/execution policy, forbidden sharded keys),
and canonical `logical_index_sha256`. Section hashes and footer checksum must
match; member directory must be strictly sorted, packed, aligned, non-overlapping,
with zero padding and no unlisted trailing bytes.

`logical_index_sha256` is the SHA-256 of the canonical byte stream
`"XSTK2-LOGICAL-V2"` + symbol/policy/orientation/codec/global counts + content
identity hashes (tokenizer, raw, seps, token-id stream, docs, token counts) + the
ordered logical members `2,3,32,33,34` (id, bytes, sha256). It excludes the
manifest member, `exec_range_dir`, `span_binding`, and directory/footer
packaging, and is invariant across execution range policies and span-binding
presence.

**W101 erratum noted:** `xstk2_format_schema.json` lists `span_binding`
`header_bytes=216`, but its field list (`magic[8]`, version, span_policy_id,
`u64 doc_count`, 6 x 32 B binding hashes, 32 B optional `tier1_manifest_sha256`)
sums to 248 B. W103 lab implements and validates 248 B; product implementation
needs a W101 schema erratum.

## 2. Global SymbolTape / query semantics

One global sequence `S = tokens(doc_0) SEP ... tokens(doc_{D-1}) SEP TERM` with
SEP after every document including empty documents and exactly one global TERM
at `S[N-1]`. The one global index order is the reversed-cyclic orientation
`Q = rotate_left(reverse(S), 1)`; one global BWT/C/wavelet/FM and one global SA
sample set serve the whole corpus. Query performs one global backward search to
one interval `[lo, hi)` and one global histogram; occurrence locate walks the
global SA samples/LF in 64-bit global positions, maps to
`(doc_id, local_offset, token_global_index)` through the global docs/token_starts
tables, and verifies document boundaries. No per-shard/per-range index,
terminator, aggregation loop, or range-directory read exists in the query path
(static lab guard + query `range_dir_consulted=false`).

Exact v1 JSONL fields/order are emitted (`type`, `op`, `pattern_id`, `pattern`,
`status`, `raw_support`, `content_support`, `sep_count`, `vocab_size`,
`byte_interval_width`, `byte_spelling_len`, `rows_located`, `lf_steps`,
`max_lf_steps`, `rejected_*`, `sidecar_rank_calls`, `sidecar_token_reads`,
`query_us_cold`, `query_us_warm`, then op-specific full ascending
`next_symbol_histogram` / `branches`+`other`+`truncated` / `occurrences`+`taken`
+`truncated`). Occurrences use `pos`/`end` byte spans plus `doc_id`,
`token_global_index`, `token_index_local`, `next_symbol`, `end_is_doc_end`.
Accounting (`raw_support == content_support + sep_count ==
sum(histogram)`), status rule, `sep_count == histogram[SEP]`, no TERM anywhere,
cross-document structural SEP boundaries, deterministic lines/jsonl batch
(startup validation refuses the whole batch before output), `--limit`, and
`--exact-budget` refusal are checked on every record.

Byte spans default to the sidecar-free direct bound tokenizer path
(`span_source=direct_tokenizer`, `sidecar_rank_calls=0`,
`sidecar_token_reads=0`); an explicitly supplied read-only sidecar selects
`span_source=tier1_sidecar` with rank/select/token-read counters and identical
spans. Without a bound source or sidecar, `--op query` refuses
`TOKEN_INDEX_SPAN_SOURCE_REQUIRED` with no output and no fallback.

## 3. Refusals exercised

Lab invalid-container fixtures verify by name (nonzero exit, named code in
stderr, no JSONL output for query refusals):

- `TOKEN_INDEX_SHARDED_XSTK1_REFUSED` — XSTK1 magic, header/version 1 member,
  XSTK1 query path;
- `TOKEN_INDEX_SHARD_STRUCTURE_FORBIDDEN` — legacy member ids 16..31,
  `XSHD1`/legacy member magic, forbidden sharded manifest fields;
- `TOKEN_INDEX_VERSION_UNSUPPORTED` — version 3, flags nonzero, header_bytes
  mismatch, bad magic;
- `TOKEN_INDEX_UNSUPPORTED_MEMBER` — unknown member id, codec 2 candidate,
  codec mismatch, short span_binding (216 B);
- `TOKEN_INDEX_TERM_POLICY_INVALID` / `TOKEN_INDEX_SEP_POLICY_INVALID` /
  `TOKEN_INDEX_GLOBAL_TABLE_INVALID` / `TOKEN_INDEX_RANGE_DIR_INVALID`;
- `TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE`, `TOKEN_INDEX_C_TABLE_MISMATCH`,
  `TOKEN_INDEX_WAVELET_INVALID`, `TOKEN_INDEX_MEMBER_SHA_MISMATCH`,
  `TOKEN_INDEX_FOOTER_MISMATCH`, `TOKEN_INDEX_TRUNCATED`;
- `TOKEN_INDEX_IDENTITY_MISMATCH`, `TOKEN_INDEX_LOGICAL_DIGEST_MISMATCH`,
  `TOKEN_INDEX_FORMAT_REFUSED` (SXI2 mutual refusal),
  `TOKEN_INDEX_DIRECT_BINDING_MISMATCH`, `INVALID_PATTERN`,
  `EXACT_BUDGET_EXCEEDED`, `TOKEN_INDEX_SPAN_SOURCE_REQUIRED`.

## 4. Validation evidence (fixture / A3 / ~100 MB slice)

Inputs are the same read-only W100 SymbolTapes/global order (fixture 1,771
symbols/13 docs incl 3 empty; A3 835,804 symbols/2,209 docs; ~100 MB slice
25,018,352 symbols/17,036 docs). W100 global logical members were compared
field-for-field: docs/token_starts rows, C table, wavelet zeros/body and SA
samples are exactly equal on all three datasets; XSTK2 `logical_index_sha256` is
identical across all execution range policies; container rebuild and
read→rewrite are byte-identical; SA samples reconstruct exactly from the global
BWT/LF on fixture/A3.

| Dataset | range policies (`range_ranks`, no-dir at 0) | logical SHA-256 | XSTK2 bytes (logical members) | B/sym | build wall/RSS | query occurrence wall/RSS |
|---|---|---|---:|---:|---|---|
| fixture | 0, 7, 64, 512 | `77f57113…` | 811,520 (807,494) | 458.2 / 456.0 | <0.01 s / 10 MB | 0.01 s / 8 MB |
| A3 | 0, 262144, 65536, 4096, 1000 | `f58adb00…` | 2,979,936 (2,975,884) | 3.565 / 3.561 | 0.18 s / 38.5 MB | 0.38 s / 17 MB |
| 100 MB | 0, 4194304, 4097 | `854d4bad…` | 64,288,544 (64,284,486) | 2.570 / 2.569 | 6.8 s / 835 MB | 10.6 s / 263 MB |

- Exact query vs independent direct-scan oracle: 0 mismatches for all four ops
  and all occurrence multiset sets (fixture 33 patterns, A3 38, slice 19);
  normalized query JSONL identical across range policies (slice query op
  tested on no-dir and odd 4097 policy), W100 answers also equal on all
  dataset/op pairs. Accounting/SEP/no-TERM checks 0 mismatches.
- Optional span mapping: direct default counters 0; explicit lab Tier-1
  stand-in sidecar yields identical answers/spans with nonzero rank/token-read
  counters; no-span container refuses without source and works with explicit
  sidecar; wrong raw binding refuses. The sidecar is a lab-local read-only
  stand-in derived from the bound content stream; the accepted A3 Tier-1
  boundary asset is not used or mutated (production A3 gate prerequisite).
- Query occurrence locate is slower than direct scan on dense depth-1 support
  (slice 10.6 s vs 1.4 s) because the prototype LF-walks up to 63 steps per
  occurrence; storage is ~2.570 B/sym on 100 MB (global 64-bit counters and
  W101 docs/token_starts split).

## 5. Path unification / exception register

One global index/query core; no codec selection or ordering threshold; optional
`exec_range_dir` is execution-only provenance with global base/carry and is
excluded from logical identity and query; optional `span_binding` is a thin
artifact/query adapter with no ordering logic. Lab static guard over
`gates/xstk2_container_lab.cpp` and `gates/token_space_xstk2_w103.py` (comments
and its own guard definition stripped) reports `forbidden_code_hits_count=0`
(two hits are explicit XSTK1/manifest refusal-adapter strings, classified
separately), query function reads no exec-range metadata and mentions no shard;
layout validator `--check-confirmation` on the W103 confirmation prints
`TOKEN_SPACE_INDEX_CONFIRMATION_VALID`. The official product guard remains at
the unchanged W101 baseline (`scanned_files=191`, `hits_total=837`,
`by_class={i:130,ii:147,iii:560}`, `forbidden=560`) because W103 made no
product source edit.

## 6. Open blockers

1. Lab-only: no product XSTK2 reader/writer/query implementation (`xsa/src`
   untouched); W100 production generic PFP-to-BWT full owned-offset suffix-order
   expansion remains a prerequisite.
2. W101 span_binding schema `header_bytes=216` vs field-list 248 B erratum.
3. Accepted A3 Tier-1 boundary/span equality not run (lab stand-in only; no
   Tier-1 mutation); production A3 global gate prerequisite.
4. No A10/10 GB/100 GB/Pile/serving/scale run or claim.

## 7. Reproduce

```sh
taskset -c 0-7 python3 gates/token_space_xstk2_w103.py \
  --work-dir /tmp/w103-xstk2-final
# PASS (lab/prototype evidence only); writes the receipt directory
python3 gates/path_unification_guard.py --check-confirmation \
  gates/receipts/architecture-b/token-space-index/xstk2-container-w103/design_confirmation.json
```
