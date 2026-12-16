# Architecture B: xsa token-space view design

**Status:** design accepted; xsa-side bounded prototype authorized and implemented
under the same operator direction (2026-12-16). This document is the xsa-side
contract for **one canonical xsa byte container + succinct per-tokenizer Tier-1
sidecar + token-space view/API**. Parity/cost evidence lives in
`gates/receipts/architecture-b/` (A3 20/20 exact + 5/5 refusals; A10 81/81 exact
+ 3/3 refusals; no mutation).

**Non-negotiables honored**

- ONE canonical xsa byte container (SXI2 v10), immutable and shared across
  tokenizers. No per-tokenizer byte container, no duplicated corpus, no
  container rebuild or member change.
- The standalone Tier-2 token-BWT/token-χ index is **frozen as
  baseline/oracle only**. It is not deployment, not rebuilt, not resharded,
  and its manifests/shards are read-only inputs.
- Exact token-space occurrence filtering is the **default**; no silent
  approximation, hidden shortlist, or truncation.
- Existing byte-space xsa behavior (`query`, `branches`, `sample-rows`, ...)
  is unchanged. The token view is an additive mode of the one `xsa` binary.
- No G4/100 GB/Pile, serving/scale, generation/task, or host-model gate claim.
  No reuse/tuning on the consumed S3-PD evaluation split.

## Frozen assets bound by this design

Verified read-only before design/implementation (sha256 recomputed for the
small manifests/contracts; container hashes are the accepted manifest values
and are re-verified fail-closed by `Tier1::open` at token-view startup):

| Asset | SHA-256 |
|---|---|
| A3 Tier-1 tokenizer-sidecar manifest (`.../tokenizer_sidecar_a3/manifest.json`) | `db74eee6296bc7511d753141bee117252dedc2837c68e129fe9be6dba1a8e5ec` |
| A10 Tier-1 tokenizer-sidecar manifest (`.../tokenizer_sidecar_a10/manifest.json`) | `15cf7a5c5df4cb91af4180360f2be2d3cf5c9fd7333366fc330c1fea3f726534` |
| A3 Tier-2 frozen oracle manifest | `9f36f27a27cfa08fb4b8e4df562fb7273dfa9b205a4938816dedc3cc30cb53a7` |
| A10 Tier-2 frozen oracle manifest | `1da7abfcc10f21796b3598dd651bc32b58745523147b6c89990bbcf6ff05dac7` |
| Accepted Tier-2 query eval report | `9f0f1a0e8902b50eb1ef7c8e11ce492a938c2d5c57da8a805ab974fdef787884` |
| A10 independent C++ oracle output (`a10_pattern_oracle.jsonl`) | `df3aacd2b5b815f5bdaa6275f80dae4e4398f015c5218334cd3171d4ab1413f0` |
| Architecture B canonical oracle vectors (`canonical_oracle_vectors_v1.json`) | `a6d67953bd8da8e361e9e16c9e4c6ef5fcb80ba07c9626929818ce09db11a460` |
| Bound tokenizer vocabulary (`.../olmicro/models/275m/tokenizer.json`) | `18e309ad7f9c60037eaf26aca401a96128187cad2bdfa01a508dca7526bf6300` |
| A3 canonical container (`.../c3/archive/a3.sxi2`, 3,504,368 B, v10 flags 825) | `253a4e9f0f4287c867a97dbd43d2c0acffd95d94d1aa6bcaaa45474bea808b1b` |
| A10 canonical container (`.../sal-stride/stride10g/c10g-k6.sxi2`, 7,780,454,408 B, v10 flags 825) | `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7` |

Architecture B design packet (`/home/erikg/emender/docs/paper/architecture_b/`,
read-only) was read and bound: `README.md` `95c6e73d…`, `Tier1_sidecar_contract_v1.md`
`6f44f694…`, `Token_space_adapter_features_v1.md` `d9add896…`,
`A3_A10_sidecar_shape_boundary_policy_v1.md` `50810ea1…`,
`Parity_eval_design_v1.md` `98725411…`, `EMENDER_DELIVERABLES_RECEIPT.json`
`e20aded3…`.

---

## 1. Sidecar contract and mapping

### 1.1 One container, many sidecars

The canonical byte container is the SXI2 v10 index over the raw corpus bytes
(`m1` run stream, `m7` byte permutation, `m11` locate anchors, `m15` document
starts, `m20` context trie). It knows nothing about any tokenizer. Every
tokenizer is an **external, immutable, hash-bound Tier-1 sidecar** (schema
`tokenizer-sidecar-tier1-manifest-v1`, magic `XST1M001`) that interprets the
same container's byte coordinates:

```text
canonical raw bytes + ONE xsa SXI2 byte container
        │
        ├── Tier-1 sidecar (tokenizer A)   ← immutable, hash-bound
        ├── Tier-1 sidecar (tokenizer B)
        └── Tier-1 sidecar (tokenizer C)
                    │
        xsa token-view (token-space mode)  ← this design
```

The sidecar stores no corpus copy and no per-tokenizer byte container. xsa
consumes it read-only.

### 1.2 What the Tier-1 sidecar binds (accepted contract)

- **Boundary bitvector** `V`: one bit per raw corpus byte, LSB-first bit `i` in
  byte `i/8` at mask `1<<(i&7)`; `V[i]=1` iff byte `i` starts a *content* token;
  framing bytes have 0. xsa builds only bounded rank checkpoints (one `u64` per
  512 bytes) and never materializes anything corpus-proportional in the heap.
- **Token-ID stream**: original-order content token IDs, fixed 17-bit
  LSB-first packing; IDs `0..100277` (`vocab_size=100278`). `SEP=100278` and
  `TERM=100279` are virtual policy symbols and are **never stored** in the
  stream; xsa rejects a stream value `>= vocab_size` at read time.
- **Per-document table**: primary `doc_id` is the container `m15` ordinal
  `0..doc_count-1`; content interval `[content_start, content_end)`, document
  token range `[token_first, token_first+token_count)`, empty-document and
  framing flags. A3 stores JSON documents; A10 stores 32-byte LE rows.
- **Token counts** (LE `u32` array, hash-bound) and content hashes.
- **Tokenizer identity**: bound tokenizer file path + sha256 + `vocab_size`.
- **Map binding**: `seps.bin` (XSEP v1) and, for A10, `meta.bin` (XPM1 v1)
  hashes/flags/stride/doc_count + `partial_tail`.
- **Manifest integrity**: canonical files-receipts checksum over `files`
  (sorted keys, no spaces), and the manifest itself is bound by its accepted
  sha256.

### 1.3 Mapping token IDs/contexts/spans to exact bytes

Token ID → exact byte spelling comes from the hash-bound `tokenizer.json`
vocabulary (GPT-2 byte-level unicode alphabet decoded to raw bytes). This is
bounded by vocabulary size (100,278 entries), not corpus size; it is verified
against `tokenizer.sha256` in the manifest. The exact byte span of a token at
byte offset `pos` is `[pos, pos+len(spelling(id)))`, validated against `V`,
`rank1`, `token_ids`, and `content_end`.

Definitions used throughout:

- `rank1(pos)` = number of `1` bits in `[0, pos)`; for a token boundary `pos`,
  `rank1(pos)` is the token's 0-based global token index.
- `token_span(g)` = byte span of global token `g`; last token of a document
  ends at `content_end`.
- `interval_tokens(doc, a, b)` is exact only when both endpoints are document
  boundaries in the same document.

### 1.4 A3 vs A10 structural differences (explicit, never substituted)

| Property | A3 | A10 |
|---|---|---|
| Policy name | `xsep_v1_flags1_last_partial_tail` | `xpm1_pile_seps_meta_v1` |
| Map files | flat `map` (`seps.bin` flags=1, stride=64) | nested `map.seps` + `map.meta` (XPM1 row_bytes=34, `partial_tail=true`) |
| `document_structure.meta_sha256` | `null` (intentional) | required non-null |
| Content interval | `[start_i, next_start-1)` for non-last; last `to text_len` | `[offset_i, offset_i+length_i)` |
| Framing byte | `0x1E` at non-last `content_end`; none on last partial tail | `0x1E` at non-last `content_end`; none on last partial tail |
| Empty docs | explicit; raw lookup at start is `FRAMING`, boundary lookup `EMPTY_DOC` | 23 explicit zero-length docs; same split |
| Internal `0x1E` | ignored (content metadata is authority) | 25 rows with internal `0x1E` ignored |
| Per-document format | JSON (`json-documents-v1` shape; accepted manifests omit `format`) | 32-byte LE rows (`bin32-docrows-v1`) |
| Documents / tokens / text | 2,209 docs; 833,594 tokens; 3,956,451 B | 1,606,585 docs; 2,454,373,233 tokens; 10,000,000,000 B |

The sidecar manifest refuses cross-policy substitution (e.g., an A3 policy
against a meta-bearing container, or A10 without `meta.bin`). There is no
`--legacy` reader and no silent fallback.

### 1.5 Fail-closed validation at startup

`xsa token-view` binds the manifest before emitting any query record (same
contract as `sample-rows --tier1-manifest`): manifest schema/magic/canonical
files checksum; every listed file's exact bytes/sha256 via bounded streaming
reads; canonical container path/bytes/sha256/version/flags; m15 raw member
sha256/CRC-32/doc_count/text_len against the reader and `m15` structure;
`seps.bin` and (A10) `meta.bin` exact shape/flags/stride/hash and tiling;
per-document table/token-count/cumulative-index consistency; tokenizer file
sha256 and `vocab_size=100278`; boundary bitvector exact length/pad/popcount
and rank checkpoints; token-ID stream hash/length; tokenizer vocabulary
completeness (every ID `0..vocab_size-1`, decodable non-empty spelling).
Any mismatch, truncation, stale hash, wrong policy, missing file, or
out-of-range ID refuses by name and no query runs.

---

## 2. xsa token-space view/API

### 2.1 Surface

The view is an additive mode of the existing `xsa` binary — one surface, no new
binary, no change to byte-space commands:

```sh
xsa token-view --container C --tokenizer-sidecar MANIFEST --patterns FILE \
  [--op next-token|count|query|branch] [--patterns-format lines|jsonl] \
  [--jsonl] [--limit N] [-k N] [--exact-budget N] [--repeat N] [-j N] \
  [--docs-map DIR] [--corpus FILE]
```

`--tier1-manifest` is accepted as an alias of `--tokenizer-sidecar` (the same
manifest `sample-rows` names `--tier1-manifest`). `-j` defaults to 1 (serial
exact filtering); larger values enable parallel locate for wide intervals.
Patterns are content token-ID sequences: one per line
(whitespace/comma-separated) or JSONL `{"pattern":[...]}`. Blank lines and `#`
comments are skipped; an empty pattern is refused `INVALID_PATTERN`.

Operations (all share one exact filtering engine):

| `--op` | Answer |
|---|---|
| `next-token` | full exact next-symbol histogram over all observed symbols including `SEP=100278`, plus status and accounting; adapter-facing `next_token_stats` |
| `count` | exact `raw_support`, `content_support`, `sep_count`, status |
| `branch` | exact branch list; optional `-k N` top-N by `(-count, token_id)` with explicit `other` accounting (default all) |
| `query` | exact occurrence records (`pos`, `end`, `doc_id`, global/local token index, next symbol); optional `--limit` is an output cap with explicit `taken`/`truncated`, never a support change |

### 2.2 Output contract (JSONL, one object per pattern)

Deterministic keys; `next_symbol_histogram` keys in ascending numeric token ID.
Common fields:

```json
{"type":"token_view","op":"next-token","pattern_id":0,"pattern":[220,3113,22627],
 "status":"FORK","raw_support":51,"content_support":51,"sep_count":0,
 "vocab_size":100278,"byte_interval_width":208,"byte_spelling_len":14,
 "rows_located":208,"lf_steps":...,"max_lf_steps":...,
 "rejected_start":...,"rejected_end":...,"rejected_token_mismatch":...,
 "rejected_cross_doc":...,"rejected_out_of_range":...,
 "sidecar_rank_calls":...,"sidecar_token_reads":...,
 "query_us_cold":...,"query_us_warm":...,
 "next_symbol_histogram":{"11":1,"198":1,...}}
```

- `status` is `OFF_CORPUS` (support 0), `FORCED` (exactly one distinct next
  symbol, which may be `SEP`), or `FORK` (`>=2` distinct next symbols),
  computed on the **aggregate** canonical corpus (there is only one container).
- **All-vocabulary mass accounting:** `raw_support == content_support +
  sep_count == sum(next_symbol_histogram)`; `content_support` sums only content
  token IDs `0..100277`; `sep_count = histogram[100278]` (document-end
  boundary branch); `TERM=100279` must never appear; SEP is never redistributed
  to EOS or any content token.
- `query_us_cold` is the first-pass latency; `query_us_warm` is the mean of
  later passes under `--repeat N>1` (identical answers are asserted), and equals
  `query_us_cold` when `--repeat 1`.
- Per-command validation/build/query timings, peak RSS, and open fd count are
  journaled on stderr (`TOKEN_VIEW_OPEN`, `TOKEN_VIEW_STATS`).

### 2.3 Refusal contracts (named, fail-closed)

- Sidecar/container/m15/seps/meta/tokenizer/vocabulary mismatches: refused at
  startup by `Tier1::open` / vocabulary loader; no output records.
- `INVALID_PATTERN`: empty token pattern; token ID `>= vocab_size`
  (including virtual `SEP=100278`/`TERM=100279`); byte spelling `> 65536` bytes.
- `EXACT_BUDGET_EXCEEDED`: byte interval width exceeds explicit
  `--exact-budget N` (default 0 = unlimited); prints width and budget. Never
  falls back to sampling.
- `--container` without embedded `m15`: refused by name.
- `--exact-budget`/`--limit`/`-k` invalid values refused.
- Inconsistent sidecar state encountered during filtering (e.g., m15/sidecar
  doc start disagreement, token ID `>= vocab_size`, TERM next symbol) is a
  hard error, never a silently dropped row.

### 2.4 Compatibility with byte-space query behavior

`xsa query`, `xsa branches`, `xsa sample-rows`, and all existing subcommands
are untouched; the token view reuses the same byte FM-index kernel
(`Reader`/`Index`/`Ctx::search`/`locate`) but interprets patterns and
occurrences in token space. A byte-space query still returns byte occurrences
(including non-token-aligned bytes and cross-document byte matches); token-space
queries return only token-aligned, no-cross-document occurrences. The
difference is the point of the view, not a change to byte semantics.

---

## 3. Exact boundary filtering semantics

For a content-token pattern `P = [t1..td]` (`d >= 1`):

1. **Validate** every `ti` in `0..vocab_size-1` (content tokens only). Empty,
   SEP/TERM, or out-of-vocab patterns are refused `INVALID_PATTERN`.
2. **Byte spelling**: `B = spell(t1) || ... || spell(td)`; cumulative token byte
   offsets `cum[0]=0, cum[i]=sum_{j<i} len(spell(tj)), cum[d]=|B|`.
3. **Byte search**: backward-search the canonical container for `B` →
   byte interval `[lo, hi)`, width `W`. If any byte of `B` is absent from the
   container, support is 0 (`OFF_CORPUS`) with no locate work.
4. **Filter each byte occurrence at `pos`** (after exact `locate`):
   - `pos < text_len` and `end = pos+|B| <= text_len`; else reject out-of-range.
   - **Document** from `m15` `rank_start(pos)`; its start must equal the
     sidecar's `content_start[doc]` (validated binding; disagreement is a hard
     error). Sidecar `content_end[doc]` is the only content boundary authority.
   - **Start boundary check**: sidecar `lookup_byte(doc, pos) == BOUNDARY`
     (i.e., `V[pos]=1` inside `[content_start, content_end)`). `FRAMING`,
     `INTERIOR`, `DOC_END`, `EMPTY_DOC`, `OUT_OF_RANGE` are rejected.
   - **No cross-document**: `end <= content_end[doc]`; global token index
     `g = rank1(pos)`; require `token_first[doc] <= g` and
     `g + d <= token_first[doc] + token_count[doc]`.
   - **Exact token identity**: sidecar token IDs at `g..g+d-1` must equal `P`
     (byte equality alone is insufficient because BPE can tokenize identical
     bytes differently in context).
   - **Internal token-boundary checks**: for `i=1..d-1`, byte offset
     `pos+cum[i]` must have `V=1` and `rank1(pos+cum[i]) == g+i`.
   - **End boundary check**:
     - if `end == content_end[doc]` and `g+d == token_first+token_count`:
       occurrence ends at document end → next symbol `SEP=100278`;
     - else require `end < content_end[doc]`, `V[end]=1`,
       `rank1(end)==g+d`, and `g+d < token_first+token_count` → next symbol
       `token_id(g+d)` (validated `< vocab_size`).
   - `TERM=100279` is never a next symbol (it follows only the final shard SEP
     in the oracle, never a content token pattern).

**Semantics summary:** a token-space occurrence is a token-ID sequence of
length `d` aligned on content token boundaries, entirely inside one document's
content interval. Multi-token contexts match the full sequence only; partial or
shifted byte matches are rejected. `next-token` is the symbol after the **entire
context**: the next content token, or `SEP` exactly when the context ends at
document content end. `SEP`/`DOC_END`/`EMPTY_DOC`/`FRAMING` semantics are
distinct and never inferred from content bytes.

**No content inference:** framing and document ends come only from `m15` +
sidecar policy (`seps.bin` + XPM1 `meta.bin` for A10; declared flags-only
policy for A3). xsa never scans corpus bytes for `0x1E`. Internal `0x1E` bytes
inside content are ordinary content and can be part of a token spelling; they
are accepted only if the sidecar's boundary/ID checks accept them (e.g., a
framing `0x1E` is rejected because `V=0` and it is outside content).

---

## 4. Exactness vs cost

### 4.1 Why filtering is required

`B` is the exact concatenation of token spellings, so every token-space
occurrence is a byte occurrence of `B`, but the converse is false. Byte
occurrences can start inside another token, span a framing byte or document
end, or be tokenized differently. Example measurements on the accepted A10
container (`xsa query --count`, read-only exploration):

| Token pattern | byte spelling | byte width `W` | token support |
|---|---|---:|---:|
| `[322,24268,9]` | `// !$*` | 75 | 75 |
| `[40,2751,264,15508]` | `I got a wake` | 5 | 1 |
| `[906,527,2736]` | `we are already` | 616 | 12 |
| `[12,8201,39,13]` | `-PAH.` | 13 | 9 |
| `[100273,100272,100271,100270,100269]` | `<|extra_id_8|>…` | 0 | 0 |

A3 canonical vector `[1884,315,279]` has byte width 8 vs token support 7 (one
rejected candidate). For shallow single-token contexts, `W` can be millions or
more (a common byte string matched throughout the corpus and inside other
tokens); for deep contexts `W` is small and exact filtering is cheap.

### 4.2 Exact default path

The default is exact: enumerate all `W` byte rows of `[lo, hi)`, locate each to
a byte position (LF walk to m11 anchor), apply the §3 sidecar filter, and
aggregate the exact full histogram. Cost is `O(W * (LF-walk + d rank/token
reads))` with bounded sidecar memory (mmap + `20 MB` rank checkpoints at 10 GB;
no corpus-proportional heap). There is **no shortlist**: support and the full
next-symbol histogram are exact over the whole interval.

Cost guard: `--exact-budget N` (default 0 = unlimited). If `W > N`, the command
refuses `EXACT_BUDGET_EXCEEDED` with `W` and `N`; it never silently samples or
truncates. Cost counters (`byte_interval_width`, `rows_located`, `lf_steps`,
`rejected_*`, `sidecar_rank_calls`, `sidecar_token_reads`) are emitted per
pattern so an operator can see when a query class is uneconomic.

### 4.3 Opt-in sampled estimator (design only; NOT implemented or authorized)

Only if a later operator decision authorizes it for uneconomic shallow
contexts; it is **never** exact parity and **never** usable for a host-field
gate without new pre-registration:

- **Frame**: the `W` SA rows of the byte interval `[lo, hi)`, which are uniform
  over byte occurrences (not over text, not over tokens). Draw a deterministic
  systematic row sample `row(i) = lo + floor(i*W/K_eff)` with fixed `K_eff`,
  or a seeded uniform sample; record seed/algorithm.
- **Estimator**: locate sampled rows and apply the exact §3 filter; estimate
  acceptance rate and next-symbol distribution with inclusion weights
  (Horvitz–Thompson / ratio estimator). Report support estimate, per-symbol
  estimates, variance/CI, `K_eff`, `W`, and sample-row acceptance.
- **Bias/error accounting**: sampled rows are uniform over byte occurrences, but
  token-alignment acceptance and next-symbol distribution are not guaranteed
  uniform as a function of row index (SA row ordering is lexicographic, not
  text order). Report systematic-sample caveats, boundary-rejection bias
  analysis, and an explicit `"exact": false, "sampled": true` marker.
- **Refusal**: if sampling is not explicitly requested, never approximate; if a
  caller asks for exactness, a sampled result is refused. Sampled output can
  never satisfy the parity gate.

### 4.4 Verification of exactness against the frozen Tier-2 oracle

For each canonical pattern compare against frozen oracle output (read-only):

- `status` (`OFF_CORPUS`/`FORCED`/`FORK`) from aggregate next-symbol set;
- `raw_support` (`== sum(histogram)`);
- full raw `next_symbol_histogram`, explicitly including `SEP=100278`;
- `sep_count` and `content_support` accounting;
- no `TERM=100279`;
- document-end/SEP patterns (`sep_count > 0`) and framing probes (a pattern
  equal to a framing byte's token spelling must be rejected as not content);
- no cross-document matches (oracle patterns include SEP-next and multi-shard
  aggregate cases).

Any mismatch is fail-closed: stop the gate, do not proceed to A10 or any later
stage.

---

## 5. First parity/cost gate design

Evidence root: `gates/receipts/architecture-b/`. Gate script:
`gates/token_view_parity.py` (run against a built `xsa` binary). All accepted
assets are read-only; no Tier-2 manifest/index/container/Tier-1 mutation; no
re-hashing of Tier-2 shards (read-only stat/mtime checks only for the
no-mutation assertion).

### 5.1 Stage 1 — A3 parity (first)

- Patterns: exhaustive accepted A3 set (19 patterns from
  `tier2_query_eval_report.json`, which includes the 11 canonical vectors) plus
  a framing probe (`[218]`, the `0x1E` byte token, expected `OFF_CORPUS` on A3
  because A3's `0x1E` bytes are all framing; verified against the frozen
  oracle).
- Run `xsa token-view --container a3.sxi2 --tokenizer-sidecar A3_MANIFEST
  --patterns ... --op next-token`.
- Compare exact status/support/SEP/content accounting/full histogram against
  the frozen report/canonical vectors; require no TERM, no cross-doc, and exact
  `content_support + sep_count == raw_support`.
- Refusal checks (fast, A3): invalid token ID (`100278`), out-of-vocab token,
  empty pattern; temp copies of the A3 manifest with (a) wrong framing policy
  name and (b) stale container sha256 must refuse by name (accepted manifests
  are never modified).
- Any mismatch/refusal failure stops the gate; no Stage 2.

### 5.2 Stage 2 — A10 parity sample (only after Stage 1 passes)

- Patterns: canonical A10 vectors (14) + accepted A10 42-pattern oracle set
  (`a10_pattern_oracle.jsonl`; covers FORCED/FORK/OFF_CORPUS, SEP-next,
  cross-shard aggregate) + a pre-declared depth-stratified sample covering
  depths 1..16 (selected deterministically/read-only; expected answers from
  the frozen Tier-2 lazy oracle). Every expected value comes from frozen oracle
  outputs or read-only oracle queries; no Tier-2 write/rebuild/reshard.
- Compare exact status/support/SEP/content accounting/full histogram; no TERM;
  aggregate over the single canonical container equals the oracle's summed
  multi-shard result.
- A10 refusal checks (temp manifest copies only): wrong policy / missing meta,
  stale hash, invalid pattern; must refuse by name.
- Cost measurements recorded per stage/pattern: cold/warm latency
  (mean/median/p95/max) by depth and support/size, startup sidecar validation
  time, peak RSS / RSS start/end, opened fds, and internal work counters
  (`byte_interval_width`, `rows_located`, `lf_steps`, `rejected_*`,
  `sidecar_rank_calls`, `sidecar_token_reads`). Baseline reference numbers from
  the frozen Tier-2 report are recorded alongside; cost thresholds are not
  asserted as a serving claim.
- No host-model gate; no reuse/tuning on S3-PD evaluation split; no G4/scale
  claim.

### 5.3 Acceptance criteria for the first gate

1. Exact parity on every A3 and A10 pattern (status, support, full histogram,
   SEP/content accounting, no TERM, no cross-doc).
2. All required refusal cases refuse by name with nonzero exit.
3. No mutation of accepted Tier-2 manifests/shards or canonical containers
   (stat/mtime unchanged; Tier-1 sidecar/container hashes re-validated by
   `Tier1::open` each run).
4. Cost recorded honestly; any exact-but-uneconomic query class reported as
   such (not hidden by sampling).
5. Committed on the worktree with tests, receipt, and documented limitations.

---

## 6. Bounded prototype plan (authorized) — seams, invariants, rollback

### 6.1 Implementation seams / files

- `xsa/src/tier1.rs`: add read-only accessors used by the view (tokenizer path
  and sha256, `vocab_size`, `rank1_at`, `boundary_bit`, `token_ids_at_global`,
  `doc_info` with `content_start/end`, `token_first/count`, `has_framing`);
  optionally validate declared boundary/guard IDs. No change to binding or
  refusal semantics.
- `xsa/src/token_view.rs` (new): token-space CLI/engine — tokenizer vocabulary
  loader (hash-bound, GPT-2 byte-level decoder), pattern parser, byte spelling,
  FM-index search via the existing `qlite` kernel, exact §3 boundary filtering,
  exact histogram/status/accounting, JSONL contracts, named refusals, counters.
- `xsa/src/main.rs`: register `mod token_view;`, dispatch `token-view`, add
  usage text. One xsa binary surface; byte-space commands untouched.
- `xsa/tests/token_view.py`: self-contained test (A3 accepted manifest when
  present + optional A10) covering parity, refusal cases, and output contract.
- `gates/token_view_parity.py`: A3-then-A10 parity/cost gate (read-only oracle
  comparison, no Tier-2 mutation).
- `gates/receipts/architecture-b/`: review ledger/receipt, parity results,
  hashes, cost table.

### 6.2 Invariants

- Canonical container byte-immutable and unchanged; no member/format change.
- No writes to accepted sidecars/Tier-2/containers; no per-tokenizer container
  or corpus copy.
- Exact default; no silent sampling/truncation; no TERM in next histogram;
  `content_support + sep_count == raw_support == sum(hist)`.
- Fail-closed validation and named refusals; no legacy/fallback reader.
- Bounded sidecar access: mmap + streaming sha + bounded rank checkpoints;
  vocabulary bounded by vocab size.
- Deterministic output ordering; byte-space output unchanged.

### 6.3 Tests and rollback

Tests: Rust unit tests for byte-level decoder, pattern parser, status/accounting
helpers; Python integration parity on A3, refusal cases, optional A10.
Rollback: `token-view` is additive and gated behind a new subcommand and
`--tokenizer-sidecar` flag; reverting `token_view.rs` + the `tier1.rs`
accessors + the `main.rs` registration restores prior behavior with no format,
manifest, or container change. No data migration.

### 6.4 Evidence required to proceed (already the first gate)

A3 exact parity (all claimed checks), then A10 sample exact parity, refusal
checks, cost table, no-mutation assertion, and committed tests/receipt. Only
after operator review of that evidence may any sampled arm, larger scale, or
host-field gate be considered.

---

## 7. Open questions / risks and Emender-side deliverables

### 7.1 Open questions / risks

1. **Shallow-context exact cost.** `W` can be enormous for common single-token
   contexts; exact filtering requires locating every byte occurrence. The
   design refuses by name under a declared budget (`EXACT_BUDGET_EXCEEDED`)
   rather than approximate. Whether an opt-in sampled arm is authorized, and
   with what cost envelope, is an operator decision.
2. **Tokenizer vocabulary source.** Token ID → byte spelling is loaded from the
   hash-bound `tokenizer.json` (7.1 MB) rather than stored in the sidecar. This
   keeps the sidecar succinct and bounded by vocabulary, but adds one
   hash-verified side dependency. If Emender prefers the sidecar to carry a
   bound spelling table, that is a future schema change (v2), not this
   milestone.
3. **Locate cost.** Exact filtering pays one LF walk per candidate byte row.
   Deep patterns are cheap; shallow patterns are the cost limit. `m11` anchor
   density is fixed by the container; no token-boundary index is added (that
   would be Tier-2).
4. **Adapters/gates.** No host-model gate, no adapter training, no S3-PD reuse
   is performed or claimed here. Any later adapter needs a fresh
   document-disjoint split and its own pre-registration.
5. **Scale/serving.** No G4/100 GB/Pile, serving/scale, or production claim;
   the view is a bounded single-process batch path.

### 7.2 Required Emender-side deliverables (received and bound)

- **Tier-1 sidecar contract + reader** (`Tier1_sidecar_contract_v1.md`
  `6f44f694…`, `emender_byte/tier1_sidecar_reader.py`; accepted A3/A10
  manifests `db74eee6…`/`15cf7a5c…`).
- **Adapter feature requirements** (`Token_space_adapter_features_v1.md`
  `d9add896…`): exact `next_token_stats` contract, SEP accounting, no
  shortlist/silent sampling, target isolation, 21 depth + 6 host features.
- **Parity/eval design** (`Parity_eval_design_v1.md` `98725411…`) and frozen
  canonical oracle vectors (`canonical_oracle_vectors_v1.json` `a6d67953…`),
  plus frozen Tier-2 oracle manifests/report (`9f36f27a…`, `1da7abfc…`,
  `9f0f1a0e…`, `df3aacd2…`).
- Future (not required for this milestone): if the adapter gate proceeds, a
  fresh document-disjoint development split and pre-registered host-field gate
  (explicitly unauthorized now); optional sidecar schema v2 if token spellings
  move into the sidecar.
