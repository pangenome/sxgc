> **SUPERSEDED (XSTK3 product switch):** `docs/xstk3-token-virtual-end-format.md`
> is the current normative token-space format spec. XSTK3 v3 replaces stored
> SEP/TERM tape symbols with a virtual END + `DocumentTable`, has no
> `token_starts` member, synthesizes virtual SEP `100278` at query time, and
> retires TERM `100279`; old `XSTK2` files/pins are refused/historical only.
> This document is retained read-only as historical XSTK2 evidence; old XSTK2
> logical/container pins are retired and not acceptance targets. Historical
> receipts are byte-unchanged. Current product gate:
> `gates/token_space_xstk3_product.py`.

> **OPERATOR LAW UPDATE (2026-12-20): one path through the algorithm.**
> Byte and token builds are the same integer-SymbolTape machine over
> vector + document boundaries; only word width/range differs. The
> codec-1-vs-codec-2 choice in this document is withdrawn. There is one
> generic symbol-PFP/recursive/lift/lexical-range/suffix-query codec shared by
> both alphabets; any output/query adapter must be thin/declared. No `2^30`
> sharding, no per-shard TERM/index/aggregation.

# XSTK2 global token-space index format, query contract, and W101 acceptance/deprecation apparatus

**Status:** DESIGN-ONLY (Lane W101) — pending operator/Emender confirmation. No
product source edit, no `xsa` build, no runtime/product gate run, no
A10/10 GB/100 GB/Pile run, no Emender/Tier-1/Tier-2/container mutation, no
push/merge. Baseline SXGC main
`bc278f0a17633877bb4e785173c917f4fd644cde` (`docs: deprecate sharded 2^30 token
index; charter global symbol-PFP token-space index`). Isolated worktree; one
writer.

**Governing charter:** [`docs/token-space-index-charter.md`](token-space-index-charter.md).
This document implements the W101 design/format/acceptance correction required
by that charter: one global token suffix order, one global `TERM` at
complete-corpus end, `SEP` after every document including empty, global
docs/token-start tables, one global suffix structure, optional execution-range
directory with global base/carry only, explicit version with fail-closed refusal
of sharded `XSTK1`, exact v1 query contract, and a guard/validator update that
rejects the deprecated sharded architecture in the logical/index/format layers.

---

## 1. Decisions and non-goals

**Decided by W101 (design only):**

1. **XSTK2 is an explicitly versioned global index format**, not an in-place
   reinterpretation of accepted `XSTK1`. Magic `XSTK2\0\0\0`, header
   `format_version=2`, manifest schema
   `xsa-token-space-index-manifest-v2`, container schema
   `xsa-token-space-index-container-v2`.
2. **One global token virtual sequence** over the complete tokenized corpus:
   `S = tokens(doc_0) SEP tokens(doc_1) SEP ... tokens(doc_{D-1}) SEP TERM`,
   with `SEP=100278` after every document including empty documents and exactly
   one `TERM=100279` at complete-corpus end. `N = token_count + doc_count + 1`;
   `separator_count = doc_count`; `global_terminator_count = 1`.
3. **One global suffix order** over `S` (token-ID suffix order; orientation
   `R = reverse(S)` with unique `TERM` at `R[0]` for a global cyclic-BWT
   wavelet/FM artifact, or an equivalent global symbol-PFP/range suffix
   structure exposing the same global query algebra). One global C table, one
   global wavelet/FM rank structure (or global PFP/range structure), global
   SA samples/range metadata with 64-bit global coordinates.
4. **No semantic shards, no per-shard TERM, no `shard_dir`, no `virtual_base`,
   no per-shard BWT/wavelet/C/SA members, no query-time shard aggregation.**
   Legacy shard member ids (`16..31`) and XSTK1 magics are refused by name.
5. **Execution ranges are lexical intervals of the one global order only.**
   An optional `exec_range_dir` member carries global row/base/carry metadata
   only; it contains no member ids, no per-range index, no terminator, and is
   excluded from the logical index digest. Changing execution range size must
   not change the logical index or any query answer (**range-size invariance**).
6. **Exact query contract unchanged:** `xsa token-view --token-index` on one
   global XSTK2 index emits the frozen
   `sxgc-arch-b-token-view-next-token-schema-v1` JSONL field set/order and
   exact histogram/status/support/SEP accounting, never `TERM`, deterministic
   JSONL/batch, named refusals.
7. **Byte spans are optional and sidecar-free by default:** query span mapping
   uses the bound local tokenizer/config/vocab + raw corpus + docs map
   (`span_source=direct_tokenizer`) or an optional read-only Tier-1 sidecar
   (`span_source=tier1_sidecar`). No mandatory Tier-1 sidecar and no silent
   re-tokenization.
8. **Tier-2 is oracle/positive control only** (`tier2_role=oracle_only`): frozen
   read-only; no rebuild/reshard/mutation; no format reuse. All W77/W77b/W78/
   W93/W96/W97/W98/W99 sharded recommendations and XSTK1 receipts are
   historical/deprecated as architecture (see §10).
9. **Acceptance/review apparatus updated** in `gates/path_unification_guard.py`
   and this receipt: reject `2^30` semantic shards, `shard_dir`, per-shard
   `TERM`, `virtual_base`, shard aggregation and alternative ordering
   thresholds in the logical/index/format layers; require
   `index_object_model`, `range_invariance`, `global_order_oracle`,
   `tier2_role=oracle_only` and mandatory deprecation references in every
   token-index receipt/design.

**Non-goals / not authorized:** no product implementation of XSTK2 in this lane
(that follows W100 and separate implementation lanes); no W100 prototype run; no
build; no A10/100 MB/1 GB/10 GB/100 GB/Pile run; no G4/serving/scale/generation
claim; no Emender tree edit; no Tier-1/Tier-2/container mutation; no SXI2 byte
change (byte canonical `SXI2 v10` remains untouched and exact); no token-χ v1
member.

---

## 2. Index object model

```
raw corpus + docs map + bound local tokenizer/config/vocab
        (or accepted local Tier-1 sidecar front-end, optional)
        ↓
one SymbolTape: alphabet + DocumentTable + SepTermPolicy + identity hashes
        ↓
ONE generic symbol-PFP / recursive-PFP / lift / lexical-range engine
        ↓
one global token suffix order for the complete corpus
        ↓
XSTK2: global docs/token-start tables + one global suffix structure
       (+ optional exec_range_dir: global base/carry only)
        ↓
one global query adapter (exact v1 JSONL schema)
```

Hard invariants (machine-checked at XSTK2 open where applicable):

- `S` is the complete-corpus virtual sequence defined above; `TERM` occurs once
  at `S[N-1]` and never in the content stream, pattern, or histogram.
- `R = reverse(S)` has unique minimal `TERM` at `R[0]`. For the global
  BWT/wavelet codec, `Q = rotate_left(R, 1)`, the global BWT and global SA_R
  order are the suffix order of `Q`; equivalently the cyclic rotation order of
  `R`. No per-shard rotation, no per-shard sentinel.
- `docs` table tiles global token indices `[0, token_count)` in document order;
  `token_starts` table tiles the global virtual axis `[0, N)` with
  `virtual_start_global(k) = token_first_global(k) + k` and
  `virtual_next = virtual_start + token_count + 1` (document tokens followed by
  one SEP); the final virtual position is `TERM`.
- A content-token pattern is matched only over global suffix order; document
  boundaries are structural (`SEP` after every document), so no match crosses a
  document boundary; a pattern ending at document end has next symbol `SEP`.
- Query status: `OFF_CORPUS` when `raw_support == 0`, `FORCED` when the global
  next-symbol histogram has one distinct symbol, `FORK` otherwise.
  `raw_support == content_support + sep_count == sum(next_symbol_histogram)`;
  `sep_count == histogram["100278"]`; `TERM` never present.
- No `shard_count`, `shard_dir`, `virtual_base`, per-shard member ids, per-shard
  `terminator_count`, or shard aggregation exists in XSTK2. `2^30` is not an
  index/format/query boundary or algorithm selector; a build may declare an
  execution resource unit only as a resource hint, outside the format and
  outside logical identity, and only if range-size invariance holds.
- **Logical index digest:** `logical_index_sha256` covers the canonical logical
  members (global `docs`, `token_starts`, selected global suffix structure and
  symbol/policy/identity fields) and excludes the manifest member itself, the
  optional `exec_range_dir` and the optional `span_binding`. For a given corpus
  + tokenizer/config + docs policy, `logical_index_sha256` is invariant to
  execution range size.

---

## 3. XSTK2 container format (v2)

File extension `.xstk2`, schema `xsa-token-space-index-container-v2`,
manifest schema `xsa-token-space-index-manifest-v2`. Little-endian, 64-bit
offsets, SHA-256 identity/member hashes, atomic publish/resume conventions
unchanged (no overwrite of an existing output; corrupt scratch rebuilt; foreign
scratch refused by name). Unknown magic/version/flags/member id is refused by
name; `flags` must be 0 in v2.

### 3.1 Layout

```text
offset 0     fixed header: 560 B, zero-padded; §3.2
payload      members, 8-byte aligned, ascending member_id order:
               1  manifest (canonical JSON, §3.3)
               2  docs (global document token-start table, §3.4)
               3  token_starts (global virtual-start table, §3.4)
               4  exec_range_dir (optional; global base/carry only, §3.6)
               5  span_binding (optional; direct tokenizer span mapping, §3.7)
               32 global_c_table     (codec 1, §3.5)
               33 global_wavelet     (codec 1, §3.5)
               34 global_sa_samples  (codec 1, §3.5)
               35 global_pfp_range_suffix (codec 2 candidate, §3.5)
member dir   member_count * 72 B entries, sorted by member_id (§3.8)
footer       72 B: magic copy, directory offset/bytes, member count,
             reserved, payload checksum, file bytes (§3.8)
```

Member ids `6..31` and any id not listed above are forbidden/unknown. The
legacy `16..31` range (XSTK1 per-shard `16+8*s`) is refused by name
`TOKEN_INDEX_SHARD_STRUCTURE_FORBIDDEN`. There is no `shard_dir` member and no
per-shard range.

### 3.2 Fixed header (560 B)

Enumerated in order (widths sum to 560; any nonzero padding refused):

| Field | Bytes | Value/invariant |
|---|---:|---|
| `magic[8]` | 8 | `XSTK2\0\0\0` |
| `format_version` | 4 | `2` (any other refused) |
| `flags` | 4 | `0` |
| `header_bytes` | 4 | `560` |
| `member_entry_bytes` | 4 | `72` |
| `file_bytes` | 8 | total file size |
| `member_directory_offset` | 8 | offset of directory |
| `member_count` | 4 | directory entry count |
| `reserved0` | 4 | `0` |
| `vocab_size` | 4 | `100278` |
| `content_min` | 4 | `0` |
| `content_max` | 4 | `100277` |
| `sep_id` | 4 | `100278` |
| `term_id` | 4 | `100279` |
| `alphabet` | 4 | `100280` |
| `wavelet_levels` | 4 | `17` |
| `rank_block_bits` | 4 | `512` |
| `sa_stride` | 4 | `64` |
| `policy_id` | 4 | `1`=`xsep_v1_flags1_last_partial_tail`, `2`=`xpm1_pile_seps_meta_v1`; other refused |
| `orientation_id` | 4 | `1`=`global_reversed_complete_corpus_cyclic_bwt`, `2`=`global_symbol_range_order`; must match codec |
| `hash_id` | 4 | `1`=SHA-256 |
| `input_mode_id` | 4 | `1`=`tier1_sidecar_local`, `2`=`builtin_tokenizer_local_direct_sidecar_free`, `3`=`builtin_tokenizer_local_direct_validated_against_tier1`; other refused |
| `doc_count` | 8 | global document count `D` |
| `token_count` | 8 | global content token count `T` |
| `symbol_count` | 8 | `N = T + D + 1` |
| `separator_count` | 8 | `D` |
| `global_terminator_count` | 8 | `1` |
| `execution_range_count` | 8 | `0` if no `exec_range_dir`, else directory row count |
| identity hashes (11 x 32) | 352 | see below |
| `manifest_member_offset` | 8 | member 1 offset |
| `manifest_member_bytes` | 8 | member 1 bytes |
| `manifest_member_sha256[32]` | 32 | member 1 SHA-256 |
| `reserved2` | 4 | `0` |
| `global_suffix_codec_id` | 4 | `1`=global BWT/wavelet/FM; `2`=global PFP/range suffix (candidate); other refused |
| `reserved3` | 4 | `0` |

Identity block (`11 x 32 B`): `tier1_manifest_sha256` (zero allowed: no
mandatory sidecar), `tokenizer_sha256`, `container_sha256` (zero allowed),
`raw_sha256`, `m15_sha256` (zero allowed), `seps_sha256`, `meta_sha256` (zero if
absent), `token_id_stream_sha256`, `docs_sha256`, `token_counts_sha256`,
`logical_index_sha256`.

Fail-closed open validation checks: magic/version/flags/header bytes; field
exactness; counts (`N = T + D + 1`, `separator_count = D`,
`global_terminator_count = 1`); identity hashes and manifest agreement;
directory/footer agreement; all member SHA-256s and sizes; member set exact for
`global_suffix_codec_id`; legacy shard magics/members/virtual_base/per-shard
terminator refused by name; wavelet/C/SA invariants; docs/token_starts tiling;
optional range/span members valid; `logical_index_sha256` matches the canonical
logical members.

### 3.3 `manifest` member (member 1)

Canonical JSON `xsa-token-space-index-manifest-v2` containing header
identity/bindings, `format_version=2`, `global_suffix_codec_id`,
`input_mode`, local same-machine pipeline provenance, tokenizer identity
(path basename/hash, `sha256`, `config_sha256`, `vocab_sha256`, `vocab_size`,
implementation/version/sha, special-token policy), policy/symbol/orientation
fields, global counts (`docs`, `tokens`, `symbols`, `separators`,
`global_terminators=1`), global table digests/sizes, `logical_index_sha256`,
`execution_range_policy` (only if a range directory is present: execution-only,
declared, range-size invariant; no semantic shards/terminator/index),
`span_source_policy` (`direct_bound_tokenizer` | `optional_tier1_sidecar` |
`none`), optional Tier-1 validation reference (never required and never a source
of token order), member receipts map and canonical payload checksum, build
tool/format version. No shard plan rows, no `shard_count`, no `virtual_base`, no
per-shard `terminator_count`, no `2^30` cap field.

### 3.4 Global `docs` and `token_starts` members

- **`docs` (member 2, required):** magic `XSTD2\0\0\0`, `u32 version=2`,
  `u32 row_bytes=16`, `u64 doc_count`, `u64 token_count` (header 32 B) + rows
  `d in 0..D-1`: `u64 token_first_global`, `u32 token_count`, `u32 flags`
  (`bit0` empty doc; other bits 0). Row index is `doc_id` (document order / m15
  or XSEP/XPM1 map ordinal). Validation: `token_first_global` starts at 0 and
  strictly increments by `token_count`; sum equals `token_count`; empty flag
  iff count 0; hash-bound to token-count stream (`token_counts_sha256`).
- **`token_starts` (member 3, required):** magic `XSTT2\0\0\0`,
  `u32 version=2`, `u32 row_bytes=16`, `u64 doc_count`, `u64 token_count`
  (header 32 B) + rows `d in 0..D-1`: `u64 token_first_global`,
  `u64 virtual_start_global`. Validation:
  `virtual_start_global == token_first_global + doc_id`, rows tile the global
  virtual axis `[0, symbol_count)` with gaps of one SEP between documents and a
  final `TERM` at `symbol_count - 1`; `virtual_start_global` monotone. This is
  the global token-start table used for global position/document mapping.

### 3.5 Global suffix structure (one global structure; codec 1 or 2)

`global_suffix_codec_id` selects exactly one global suffix codec per file; no
runtime threshold selects a codec, and no per-range index exists.

**Codec 1 — `global_bwt_wavelet_fm_v1` (concrete v1 schema):**

- **`global_c_table` (member 32, required):** magic `XGTC2\0\0\0`,
  `u32 version=2`, `u32 sigma=100280`, `u64 symbol_count` (header 24 B) +
  `(sigma+1)` `u64` cumulative counts `C[0]=0`,
  `C[s+1]=C[s]+freq(symbol)`. Validation: monotone, `C[sigma]=N`,
  `freq(TERM)=1`, `freq(SEP)=doc_count`, `sum freq(0..=100277)=token_count`,
  and exact match to global BWT symbol frequencies.
- **`global_wavelet` (member 33, required):** magic `XGWV2\0\0\0`,
  `u32 version=2`, `u32 levels=17`, `u32 sigma=100280`,
  `u32 rank_block_bits=512`, `u64 symbol_count`, `u64 level_zero_counts[17]`
  (header 168 B). Body: for each level (MSB to LSB stable partition) an LSB-first
  packed bitvector of `ceil(N/8)` bytes and `ceil(N/512)` little-endian `u64`
  cumulative-rank blocks. No shard id, no per-shard offsets. Validation: zero
  bit padding, monotone rank blocks, zero totals consistent, rank queries
  global over `[0,N)`.
- **`global_sa_samples` (member 34, required):** magic `XGSA2\0\0\0`,
  `u32 version=2`, `u32 stride=64`, `u64 symbol_count`, `u64 count`
  (header 32 B) + `count = ceil(N/64)` `u64` values `SA_R[64*k]` in global
  coordinates `[0,N)`. Validation: count formula, every value `< N`, sampled
  rows deterministic from the global order; no per-shard member.

**Codec 2 — `global_pfp_range_suffix_v1` (candidate; W100 may propose):**

The charter permits the one global suffix structure to be a generic symbol-PFP/
range global suffix structure instead of a materialized global BWT/wavelet/FM.
If W100 selects codec 2, its `global_pfp_range_suffix` member (id 35, magic
`XGPR2\0\0\0`, version 2) must satisfy the same contract: one global suffix
order over `S`, global C/rank/range bases and exact carry/stitch, global SA/
range metadata in 64-bit coordinates, exact global query algebra (histogram/
status/support/SEP/no TERM), no independent per-range BWT/C/TERM/SA index, and
range-size invariance. Its exact member body is defined by the W100 codec schema
and requires operator approval before v1 adoption; codec 1 and codec 2 must not
both be present in one file, and unknown codec ids refuse. Any ordering
algorithm/threshold exception beyond the one generic symbol engine requires
explicit operator approval (W99 law).

### 3.6 Optional `exec_range_dir` (member 4)

Present iff `execution_range_count > 0`. Magic `XSRD2\0\0\0`, `u32 version=2`,
`u32 row_bytes=88`, `u64 range_count`, `u64 symbol_count` (header 32 B) + rows:

`u64 range_index`, `u64 global_row_start`, `u64 global_row_end`,
`u64 global_base`, `u64 global_run_base`, `u64 reserved0`,
`u8 carry_sha256[32]`, `u32 flags`, `u32 reserved1` (88 B).

This directory records only how a build partitioned the global order into
lexical execution ranges: each row covers a contiguous global suffix-order
interval `[global_row_start, global_row_end)` with global rank/run base and a
carry/stitch digest. It contains no member ids, no per-range BWT/wavelet/C/SA
members, no SEP/TERM counts, and is never read to answer queries (except
optional validation that it tiles `[0,N)`); it is excluded from
`logical_index_sha256`. Any `shard_dir`, `virtual_base`, per-range terminator,
per-range independent index, or query use of this directory is refused by name.
Range size is a build-time resource choice and must never change the logical
index or query answers (range-size invariance).

### 3.7 Optional `span_binding` (member 5)

Optional direct tokenizer span mapping metadata: magic `XSPB2\0\0\0`,
`u32 version=2`, `u32 span_policy_id` (`1`=direct bound tokenizer,
`2`=optional Tier-1 sidecar, `3`=none), `u64 doc_count`, then bound identity
hashes (`tokenizer_sha256`, `config_sha256`, `vocab_sha256`, `raw_sha256`,
`seps_sha256`, `meta_sha256`) and optional `tier1_manifest_sha256` (zero
allowed). It stores no per-token spans; exact byte spans are computed at query
time on touched documents via the bound local tokenizer/config + raw corpus +
docs map (`span_source=direct_tokenizer`) or an optional read-only Tier-1
sidecar (`span_source=tier1_sidecar`). A Tier-1 sidecar is never required for
build or query; if neither binding nor optional sidecar is available, `--op
query` refuses `TOKEN_INDEX_SPAN_SOURCE_REQUIRED` with no fallback.

The `raw_sha256` slots in `span_binding` and the header identity (and
`direct_binding.raw_corpus.sha256`) hash the **bound raw extent**
`[0, raw_corpus.bytes)`, not necessarily the whole file. `xsa token-build
... --limit-bytes N` builds an index over the first `N` bytes of a larger raw
file using a covering or exact docs map (`map_corpus_bytes >= N`,
`raw_file_bytes >= N`): only documents with `start < N` are indexed, the last
included document's `content_end` is `min(declared_full_end, N)`, framing bytes
are validated only within `[0, N)`, and no document row or raw byte beyond `N`
is read. `direct_binding.raw_corpus` records `bytes = prefix_bytes = N`,
`file_bytes = actual raw stat size` and the prefix SHA-256; `direct_binding.
docs_map` records `doc_count` (included), `text_len = N`, `map_doc_count`,
`map_corpus_bytes` and exact derived `last_partial_tail`. A prefix index query
accepts a raw file with `stat >= N` and validates the `[0, N)` prefix hash; a
legacy exact index without these prefix fields keeps its exact file
bytes/SHA-256 requirement. Bad limits refuse
`TOKEN_INDEX_LIMIT_BYTES_REFUSED`; a map shorter than `N` refuses
`TOKEN_INDEX_DOCS_MAP_COVERAGE_REFUSED`. Byte SXI2 `xsa build` full-raw prefix
length plumbing is deferred; byte builds still take an `N`-byte raw prefix
directly with a covering map.

### 3.8 Directory, footer, publish/resume

- **Directory entry (72 B):** `u32 member_id`, `u32 codec`, `u32 flags`,
  `u32 reserved`, `u64 offset`, `u64 bytes`, `u64 count`, `u8 sha256[32]`;
  sorted ascending by `member_id`; offsets 8-byte aligned, non-overlapping,
  within file, no unlisted trailing bytes.
- **Footer (72 B):** `magic[8]=XSTK2\0\0\0`, `u64 directory_offset`,
  `u64 directory_bytes`, `u32 member_count`, `u32 reserved`,
  `u8 payload_checksum[32]` (canonical hash over sorted member receipts),
  `u64 file_bytes`.
- Atomic publish (`.partial` + hard-link, no overwrite), scratch journal/resume,
  corrupt-scratch rebuild, foreign-plan refusal and pre/post bound-input hash
  checks are unchanged conventions. No algorithm or threshold lives here.

### 3.9 Fail-closed version refusal of sharded XSTK1

- On open, if magic is `XSTK1\0\0\0`, `format_version==1`, or the file contains
  `shard_dir`/`XSHD1`/`virtual_base`/per-shard `terminator_count`/legacy member
  ids `16..31`, refuse by name `TOKEN_INDEX_SHARDED_XSTK1_REFUSED` (or
  `TOKEN_INDEX_SHARD_STRUCTURE_FORBIDDEN` where structurally applicable).
- No in-place reinterpretation, migration read path, or fallback to XSTK1 is
  allowed. XSTK1 files remain historical/oracle evidence only.
- SXI2 ↔ XSTK2 mutual refusal remains: SXI2 reader refuses non-SXI2 by name;
  XSTK2 reader refuses `SXI2` by name.

---

## 4. Query / API contract

### 4.1 Command and source selection

```
xsa token-view --token-index OUT.xstk2 --patterns FILE
  [--op next-token|count|query|branch] [--patterns-format lines|jsonl]
  [--jsonl] [--limit N] [-k N] [--exact-budget N] [--repeat N] [-j N]
  [--docs-map DIR] [--corpus FILE] [--tokenizer TOKENIZER_JSON
   --tokenizer-config CONFIG_JSON] [--tokenizer-sidecar MANIFEST]
```

Exactly one source selector: `--token-index` (XSTK2) xor `--container` (byte
SXI2 path unchanged). Both -> `TOKEN_VIEW_SOURCE_CONFLICT`; neither ->
`TOKEN_VIEW_SOURCE_REQUIRED`. `--token-index` refuses XSTK1/sharded files by
name; no shard selection flag exists.

### 4.2 Global query semantics

- Operate on **one global index**: one global FM/range backward search over
  the global order yields one global interval `[lo,hi)`; one global
  `next_symbol_histogram` is computed over that interval. There is no per-shard
  loop, no shard-local histogram, no query aggregation, no `shards_queried`/
  `per_shard` journal field.
- `TERM` is never accepted in a pattern and never appears in any histogram;
  `SEP=100278` is an ordinary next symbol at every document end and is counted
  in `sep_count`. Pattern tokens are content IDs `0..=100277`; empty,
  out-of-range, SEP or TERM in a pattern refuses `INVALID_PATTERN`.
- Status/accounting: `status in {OFF_CORPUS, FORCED, FORK}` over the global
  canonical corpus; `raw_support == content_support + sep_count ==
  sum(next_symbol_histogram)`; `sep_count == histogram["100278"]` when present;
  `vocab_size == 100278`.
- Occurrence locate (`--op query`) walks the global SA samples/LF in 64-bit
  global positions, maps to `(doc_id, local_offset, global_token_index)` via the
  global `token_starts`/`docs` tables, and verifies document boundaries/no-cross.
  No per-shard row/coordinate is exposed.

### 4.3 Exact v1 JSONL schema (unchanged)

XSTK2 uses `sxgc-arch-b-token-view-next-token-schema-v1` exactly: field set and
order, histogram key order (ascending numeric token id JSON strings), invariants
and batch behavior are frozen. No field is added/renamed/reordered by W101.
Global index metadata/counters are journaled on stderr, not in JSONL.

Fields in order: `type`, `op`, `pattern_id`, `pattern`, `status`,
`raw_support`, `content_support`, `sep_count`, `vocab_size`,
`byte_interval_width`, `byte_spelling_len`, `rows_located`, `lf_steps`,
`max_lf_steps`, `rejected_start`, `rejected_end`, `rejected_token_mismatch`,
`rejected_cross_doc`, `rejected_out_of_range`, `sidecar_rank_calls`,
`sidecar_token_reads`, `query_us_cold`, `query_us_warm`,
`next_symbol_histogram`.

Batch (`--patterns-format jsonl`): one object per input pattern in input order,
`pattern_id == input index`, pattern preserved verbatim, startup validation once
per process (invalid pattern in any line refuses the whole batch before output),
deterministic answers across repeats except `query_us_cold`/`query_us_warm`,
full ascending histogram including SEP, never TERM, exact accounting. Named
refusal for invalid pattern/empty/out-of-vocab/SEP/TERM; `--exact-budget`
refusal `EXACT_BUDGET_EXCEEDED` unchanged.

### 4.4 Byte spans

- `--op query` returns byte spans via the optional `span_binding`/manifest
  binding:
  - `span_source=direct_tokenizer`: re-tokenize only touched documents using the
    bound local tokenizer/config/vocab + raw corpus + docs map, verifying doc
    token counts, pattern IDs, next symbol and span inside the document
    interval; direct path is sidecar-free and keeps `sidecar_rank_calls=0`,
    `sidecar_token_reads=0`.
  - `span_source=tier1_sidecar`: if an accepted local sidecar is explicitly
    supplied (`--tokenizer-sidecar`), validate it read-only and use its
    boundary select/rank; never required.
  - no bound/optional span source -> `TOKEN_INDEX_SPAN_SOURCE_REQUIRED`; no
    silent fallback between sources and no silent re-tokenization.
- Global byte spans are exact and range-size invariant.

### 4.5 One global terminator policy and refusal semantics

Global policy: `one_global_TERM_at_complete_corpus_end` +
`SEP_after_every_document_including_empty`. Refusals by name include:
`TOKEN_INDEX_SHARDED_XSTK1_REFUSED`, `TOKEN_INDEX_SHARD_STRUCTURE_FORBIDDEN`,
`TOKEN_INDEX_VERSION_UNSUPPORTED`, `TOKEN_INDEX_UNSUPPORTED_MEMBER`,
`TOKEN_INDEX_TERM_POLICY_INVALID` (global_terminator_count != 1 or per-shard/
per-range terminator), `TOKEN_INDEX_SEP_POLICY_INVALID`,
`TOKEN_INDEX_GLOBAL_TABLE_INVALID` (docs/token_starts tiling),
`TOKEN_INDEX_RANGE_DIR_INVALID` (execution directory not global base/carry
only), `TOKEN_INDEX_LOGICAL_DIGEST_MISMATCH`, `TOKEN_INDEX_QUERY_INCONSISTENT`
(incl. TERM leak), `TOKEN_INDEX_SPAN_SOURCE_REQUIRED`, `TOKEN_VIEW_SOURCE_REQUIRED`,
`TOKEN_VIEW_SOURCE_CONFLICT`, `INVALID_PATTERN`, `EXACT_BUDGET_EXCEEDED`.
Refusal means nonzero exit, no JSONL records, and the named code in stderr.

### 4.6 Range-size invariance requirement

For any two execution range sizes (e.g. one document per range vs one declared
execution resource unit vs whole corpus; a `2^30`-symbol unit may appear only as
an explicitly declared build-time resource unit, never as an index boundary):

1. `logical_index_sha256` is equal;
2. the full query JSONL for the same patterns is equal (all fields except
   `query_us_cold`/`query_us_warm`);
3. byte spans, statuses, histograms, SEP/support accounting are equal.

Only optional `exec_range_dir` provenance and build journal may differ. A
range-size difference in logical index or answers is an acceptance failure.

### 4.7 API (library) contract

- `Xstk2Index::open(path) -> Result<Xstk2Index>` fail-closed validation above;
  expose `doc_count`, `token_count`, `symbol_count`, `global_terminator_count`,
  `global_suffix_codec_id`, `logical_index_sha256`.
- `Xstk2Index::search(pattern) -> Result<GlobalQuery>`: one global interval and
  global histogram/status/support/SEP; no `ShardHit`, no shard vec.
- `Xstk2Index::locate_occurrences(pattern, iq, limit) -> Result<LocateResult>`:
  global 64-bit coordinates; global `GlobalOccurrence` (no shard fields).
- `Xstk2Index::span_source/ensure_span_binding` for direct tokenizer or optional
  sidecar; no mandatory sidecar.
- Query journal counters are global only (`global_index_queries`,
  `global_interval_rows`, `wavelet_rank_steps`, `sa_samples_used`, `lf_steps`),
  replacing `shards_queried`/`per_shard`.

---

## 5. Acceptance/review apparatus update (lab guard + validator)

`gates/path_unification_guard.py` now (W101):

- adds curated patterns rejecting in logical/index/format/query layers:
  `semantic_shard_cap`, `shard_dir_virtual_base`, `per_shard_term`,
  `shard_aggregation`, `logical_ordering_threshold`, `legacy_sharded_xstk1`;
- supports `--extra-register` so W101's
  `format_rules_register.json` classifies the new patterns without editing the
  accepted W99 register/receipts (class iii for semantic-shard constructs;
  class i only for explicit XSTK1 refusal/deprecation adapters);
- `--check-confirmation` validates both `path_unification` and, for token-index
  scope (`--profile auto|token-index`), the mandatory token-index contract:
  - `index_object_model` (one global order, one global TERM, SEP after every
    doc incl. empty, global docs/token-start tables, global suffix structure,
    global base/carry, execution ranges global-only, no semantic shards/2^30
    boundary/per-shard TERM/shard_dir/virtual_base/shard aggregation/ordering
    thresholds);
  - `range_invariance` (required, >=2 range sizes, exact logical index / query
    JSONL / byte span equality);
  - `global_order_oracle` (independent oracle, exact equality required, Tier-2
    read-only oracle reuse only);
  - `tier2_role == "oracle_only"`;
  - `deprecation` (charter ref, all required deprecated architecture items,
    historical receipt refs, `xstk1_historical_only`,
    `xstk1_fail_closed_refusal`, `accepted_receipt_hashes_unchanged`,
    deprecation pointer);
  - no numeric `shard_cap` in token-index `path_unification.alphabet_params`.
- Removes `shard_cap` from `REQUIRED_ALPHABET_PARAMS` (2^30 is not a token-index
  alphabet parameter).

W101 baseline static guard (read-only; `--report` with W101 extra register):
`scanned_files=191`, `hits_total=837`, `by_class={i:130, ii:147, iii:560}`,
`unregistered=0`, `forbidden=560` (expected baseline violations; design-only
receipt explicitly carries them pending W100/implementation; accepted lanes
must show `forbidden=0`). `--check` fails by design at this baseline.

---

## 6. Migration / Emender handshake

No Emender tree file was edited; this section records what must be re-confirmed.

### 6.1 Superseded / reopened

- **Emender W77b Q3 (TERM convention) — superseded/reopened.** The confirmed
  constraint "one virtual TERM=100279 per document-disjoint shard;
  terminator_count=shard_count; N=tokens+docs+shard_count; no global merged
  TERM/BWT" is rejected by the charter. New confirmation required: one global
  TERM at complete-corpus end, `N=tokens+docs+1`, SEP after every doc including
  empty, global suffix order/BWT, no per-shard TERM.
- **Emender W77b Q6 (frozen greedy document-disjoint 2^30 shard plan) —
  superseded/reopened.** No semantic `2^30` shard plan; execution ranges are
  lexical partitions with global base/carry only and must be range-size
  invariant.
- **Emender W78A A3 prototype acceptance
  (`accepted_bounded_a3_first_prototype_only`) — reopened/historical evidence
  only.** The acceptance of XSTK1 v1 (2,834,128 B, mode(a)/(b) core identity,
  38/38 parity vs frozen A3 Tier-2 oracle) is historical evidence of exact
  query semantics and front-end tokenization, not acceptance of the token-space
  index architecture. New acceptance requires an XSTK2 global prototype and
  A3 global gate (§6.2).
- **W77/W77b/W77c design, W93 unified design (XSTK1 adapter/two-kernel),
  W95/W96/W97/W98/W99 sharded evidence/exception recommendations** — historical
  only as architecture; `docs/token-space-index-charter.md` §6 governs.
- **Q7 span mapping** remains valid in spirit (exact byte spans, no silent
  tokenizer invocation) but is superseded operationally: direct bound tokenizer
  spans are the sidecar-free default; optional Tier-1 sidecar is not mandatory.
- **Preserved:** Q1 token-χ omission (no token-chi v1), Q2 exact v1 JSONL
  schema and accounting, Q4 distinct `xsa token-build`/byte `xsa build` surfaces,
  Q5 local same-machine tokenizer front-end, Q8 exact parity/no-mutation/cost
  envelope intent (recomputed for global index), Q9 scope/no G4/Pile/serving.

### 6.2 New A3/A10/100 GB gate prerequisites

**A3 global gate (after W100 prototype):**
- XSTK2 built from A3 raw/docs map + bound local tokenizer (sidecar-free) and
  optionally validated against accepted A3 Tier-1 read-only; no mandatory
  sidecar.
- One global TERM; SEP after every doc incl. empty; global docs/token_starts;
  one global suffix structure; no shard_dir/virtual_base/per-shard TERM/
  aggregation; XSTK1 refused by name.
- Exact query semantics vs frozen A3 Tier-2 oracle (38/38 patterns incl.
  depth 1..16, SEP/doc probes, canonical vectors, framing) + independent full
  global suffix/query oracle; exact v1 schema/status/SEP/support/no TERM.
- **Range-size invariance** evidence at >=2 execution range sizes: identical
  `logical_index_sha256`, query JSONL, byte spans.
- Byte spans via bound tokenizer direct and optional sidecar equality; named
  refusals; no-mutation of frozen Tier-1/Tier-2/container/tokenizer assets;
  22-path snapshot unchanged; byte SXI2 pins unchanged.
- `path_unification` + W101 token-index contract + guard evidence in receipt.

**A10 global gate (after A3 global acceptance):**
- Same prerequisites on A10; direct sidecar-free + optional validation;
  exact parity vs frozen A10 Tier-2 oracle (42 patterns + depth 1..16 + SEP/doc
  + refusals); one global index over A10; range-size invariance; global oracle;
  `logical_index_sha256` invariance; cost envelope recorded honestly
  (recomputed for global index; no 2^30 shard semantics); 22-path no-mutation;
  no A100 Tier-1 sidecar requirement; no G4/Pile/serving/scale claim.

**100 GB global gate (after A10 global acceptance + production path):**
- Independent exact global oracle (not Tier-2 G4; e.g. locally emitted/accepted
  exact oracle calibrated against frozen A3/A10 oracles); no Tier-1/Tier-2
  mutation; Tier-2 only read-only positive control/oracle; one global XSTK2
  index; range-size invariance; global base/carry only; disk/RAM/time caps
  (honest projection); no A100 sidecar required; no G4/Pile/serving/scale claim;
  separate operator authorization before any 100 GB run.

### 6.3 Production implementation order after W100

1. **W100** — bounded global token-space index prototype (generic symbol-PFP/
   range or global order construction; one global TERM; range-size invariance;
   exact order/query vs independent oracle on fixture/A3/100 MB); select the
   one global suffix codec for XSTK2 v1; produce W101-compliant receipt.
2. **W101 acceptance** — operator/Emender confirm XSTK2 format/query contract,
   reopen/supersede Q3/Q6/W78A acceptance, accept guard/deprecation apparatus.
3. **XSTK2 reader/writer + global query implementation** — replace sharded
   XSTK1 as target; fail-closed refusal of XSTK1; global docs/token_starts +
   one global suffix structure; global query/span adapters; no product default
   change until A3 global gate.
4. **A3 global gate** — exact vs frozen A3 Tier-2 oracle + global oracle +
   range invariance + spans + refusals + no-mutation.
5. **A10 global gate** — exact vs frozen A10 Tier-2 oracle + range invariance +
   envelope/no-mutation.
6. **100 MB → 1 GB → 10 GB → 100 GB global gates** — independent global exact
   oracle, range invariance, bounded caps; no G4/Pile/serving without separate
   authorization.
7. **Production integration into one build path** — generic symbol engine shared
   with byte PFP/range (SXI2 v10 untouched), guarded by path-unification law and
   W101 token-index contract; XSTK1 retained only as historical/read-only
   evidence, never as a build target.

---

## 7. Open questions (operator/Emender)

1. **OQ-W101-1 (canonical global suffix codec):** approve codec 1 (global
   BWT/wavelet/FM) as XSTK2 v1 canonical, or require W100 to prototype codec 2
   (global PFP/range suffix) and select by measured cost/parity? W101 recommends
   W100 prototype both on fixture/A3 if cheap, but only one codec approved for
   v1 and no runtime threshold selection.
2. **OQ-W101-2 (XSTK1 read policy):** confirm XSTK2 must refuse old sharded
   XSTK1 by name with no read/migration path (recommended), and that W77/W78/
   W93/W96/W97/W98/W99 receipts remain historical/read-only evidence.
3. **OQ-W101-3 (execution range directory):** should XSTK2 v1 store an optional
   `exec_range_dir` (global base/carry only) or omit it entirely for canonical
   determinism? If stored, confirm the required range-invariance matrix (e.g.
   1-doc vs declared execution resource unit vs whole corpus) and that a
   `2^30`-symbol resource unit is allowed only as a build-time declaration.
4. **OQ-W101-4 (span source default):** confirm sidecar-free bound-tokenizer
   direct span mapping is the A3/A10/100 GB default and optional read-only
   Tier-1 sidecar is verification-only; no mandatory sidecar/A100 sidecar.
5. **OQ-W101-5 (Emender supersession):** confirm Q3 per-shard TERM/shard plan
   and Q6 frozen shard plan are reopened/superseded, and W78A A3 prototype
   acceptance is historical evidence only pending a new XSTK2 A3 global gate.
6. **OQ-W101-6 (Tier-2 oracle reuse):** confirm Tier-2 remains read-only oracle/
   positive control only (`oracle_only`), no format reuse/rebuild/mutation, and
   new 100 GB independent oracle is not a Tier-2 G4 oracle.
7. **OQ-W101-7 (product edit authorization):** authorize only after W100
   prototype/acceptance: XSTK2 reader/writer/query implementation, removal/
   refusal of XSTK1 target paths, and burn-down of W101 baseline class-iii hits
   to zero for accepted lanes.

---

## 8. Document disposition and deprecation pointers

- `docs/token-space-index-charter.md` governs; W100/W101 status recorded there.
- `docs/architecture-b-token-index-design.md` (W77/W77b) and
  `docs/architecture-b-token-index-design-w77c-addendum.md`: deprecated as
  architecture, retained historical (deprecation banner/pointer).
- `docs/unified-build-architecture.md` (W93): superseded where it proposes two
  ordering kernels/direct-token-SA exception + `2^30` shards; historical.
- `docs/symbol-tape-path-unification.md` (W99): audit/exception register stays
  historical; direct-token-SA + `2^30` shard recommendation withdrawn.
- `docs/architecture-b-token-view-design.md`: byte-view/token-field contract
  remains valid for exact v1 schema semantics; no change to byte SXI2 behavior.
- Old XSTK1 receipts (`token-index-design-w77`, `token-index-prototype-w78a`,
  `token-index-prototype-w78b`, `unified-build-design-w93`,
  `token-index-a10-w96`, `token-index-100g-readiness-w97`,
  `token-index-direct-w98`) receive separate `DEPRECATED.md` pointer files;
  existing accepted receipt files and recorded hashes are **not** modified.
- Machine-readable deprecation pointer:
  `gates/receipts/architecture-b/token-space-index/format-guard-w101/deprecation_pointer.json`.

---

## 9. Reproduce W101 validation

```sh
python3 gates/path_unification_guard.py --self-test
python3 gates/path_unification_guard.py --report \
  --extra-register gates/receipts/architecture-b/token-space-index/format-guard-w101/format_rules_register.json \
  --json gates/receipts/architecture-b/token-space-index/format-guard-w101/guard_report.json
python3 gates/path_unification_guard.py --check-confirmation \
  gates/receipts/architecture-b/token-space-index/format-guard-w101/design_confirmation.json
python3 gates/path_unification_guard.py --check \
  --extra-register gates/receipts/architecture-b/token-space-index/format-guard-w101/format_rules_register.json
# expected nonzero at baseline: class-iii baseline violations pending W100/implementation
```

No build, runtime gate, product edit, or A10/100 GB run is required or
authorized by W101.
