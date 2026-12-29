# XSTK3 token-space index with virtual END and DocumentTable

**Status:** NORMATIVE DESIGN SPEC (approved token format change). Base main
`ed127299` (`receipt: W10 LAYERFLAT efficiency + unification Phase A
integration`). Design-only; no product source/default change is made by this
document. Isolated worktree, one writer.

**Governing law:** [`docs/token-space-index-charter.md`](token-space-index-charter.md)
(one generic integer `SymbolTape` + `DocumentTable` + uniform boundary policy),
[`TAPE_VISION.md`](../TAPE_VISION.md) (NO-CROSS document context, virtual END),
[`MACHINE_LAW.md`](../MACHINE_LAW.md) (storage-order page-touch audit), and
[`ONE_DAY_PLAN.md`](../ONE_DAY_PLAN.md) (bounded streaming build, honest cost).
This document is the new normative token-space container/query format. It
supersedes the old XSTK2 *product* format without editing any historical
receipt or accepted hash; see §0.3 for the deprecation pointer.

---

## 0. Scope, decision summary, and deprecation pointer

### 0.1 Decisions made by this spec (decisive; implementation contract)

1. **No inserted SEP or TERM symbols in the stored token tape.** The old
   complete-corpus sequence `tokens(doc_0) SEP tokens(doc_1) SEP ... TERM`
   is replaced by the content-only sequence plus one virtual END:
   `T_codes = [code(t) for t in content tokens in corpus order]`,
   `S = T_codes ++ [END]`. Document boundaries live in a `DocumentTable`; they
   clamp query/context (NO-CROSS) and never change suffix order.
2. **One declared internal symbol mapping, public vocabulary unchanged.**
   Public content token ids remain `0..=100277` (`vocab_size=100278`); public
   virtual SEP remains `100278`; public TERM `100279` is **retired**, never
   stored, never accepted, never output. Internal stored codes are:
   `END = 0`, `content token t -> t + 1` (so internal content range is
   `1..=100278`), `sigma = 100279`, `word_bits = 17`, wavelet levels `17`.
   The internal mapping is adapter-only and never leaks to public answers.
3. **Token orientation stays reversed-cyclic so next-token FM histogram
   semantics are preserved.** The token adapter presents
   `S = T_codes ++ [END]`; the generic engine computes
   `Q = rotate_left(reverse(S), 1) = reverse(T_codes) ++ [END]`. Backward FM
   search over `Q` therefore visits suffixes whose BWT predecessor symbol is
   the forward *next* symbol after the context. The byte virtual-END lab's
   opposite orientation (`S = reverse(T_codes) ++ [END]` so `Q = T_codes ++
   [END]`) is byte-SXI2-specific and cannot be used unchanged for token
   next-token histograms without another structure (§2.2). Byte SXI2 canonical
   order and all byte pins are untouched and adapter-specific (§2.3).
4. **DocumentTable is the only document structure.** It stores content-token
   ordinals `[start_d, end_d)`, supports empty documents, and validates
   NO-CROSS. There is no stored SEP symbol and no `token_starts` member.
   Virtual SEP `100278` is synthesized at query time for a valid context ending
   at a document end; the all-empty corpus is a valid edge (§3, §5).
5. **Exact semantic answers equal old XSTK2 answers on the same content/doc
   table.** The implementation validates/locates interval rows against
   `DocumentTable` using the context depth; cross-document pseudo-occurrences
   in the content-only tape are excluded and document-end next symbols are
   classified as virtual SEP. This changes query cost, budget/cap behavior,
   and makes pointer depth mandatory for every pointer operation (§4).
6. **New global container XSTK3 v3.** Magic `XSTK3\0\0\0`, format version `3`,
   manifest schema `xsa-token-space-index-manifest-v3`, container schema
   `xsa-token-space-index-container-v3`, 560 B header, `docs` DocumentTable
   member, no `token_starts`, global C table `sigma+1` entries with END
   frequency `1`, global wavelet/SA bounds `N = token_count + 1`, one global
   suffix codec (BWT/wavelet/FM), old XSTK2 refused by name, XSTK1/SXI2
   refusals preserved (§5).
7. **Byte SXI2 stays untouched.** `SXI2 v10` bytes and pins are absolute;
   this spec does not wire any byte product path to a new boundary constructor
   or change the byte adapter.

### 0.2 Non-goals / not authorized by this document

No product source/default edit in this lane; no `xsa` build, no A3/A10/100 MB/
1 GB/10 GB/100 GB/Pile run, no serving/scale/G4 claim, no Emender/Tier-1/
Tier-2 asset/container mutation, no push/merge. Implementation stages below
require separate lane authorization and the stated gates.

### 0.3 Deprecation pointer (historical material untouched)

This document is the normative pointer. Treat the following as **historical /
read-only evidence for the retired XSTK2 format**, not as active product
format or acceptance targets:

- `docs/xstk2-token-space-index-format-w101.md` (XSTK2 v2 global format),
- `docs/xstk2-container-w103.md`, `docs/xstk2-product-w104.md`,
  `docs/xstk2-span-binding-erratum.md`,
  `docs/xstk2-span-binding-erratum-resolution.md`,
- `docs/token-space-index-global-w100.md`,
  `docs/token-space-index-global-expansion-w102.md`,
- XSTK2 receipts under `gates/receipts/architecture-b/token-space-index/`
  (including `global-index-w100`, `global-expansion-w102`,
  `xstk2-container-w103`, `product-xstk2-w104`, `a10-global-xstk2-gate-w119`,
  `a10-global-xstk2-gate-w122`, `merged-main-w104`, `bounded-kernel-*`,
  `100gb-*`), and their recorded hashes/pins.

**No historical receipt, accepted file, or recorded hash is modified by this
doc.** Old XSTK1 sharded material remains deprecated under the charter; old
XSTK2 is additionally retired *as a product format* by this spec and is
**refused by name** by XSTK3 readers/query dispatch (`XSTK2\0\0\0`,
`format_version=2`, or XSTK2 member magics/versions). Old XSTK2 files are
read-only oracles for semantic answers and historical evidence only: there is
no read/migration/fallback path from XSTK3 to XSTK2. Deprecation pointers for
new work should reference this document and leave old receipts byte-identical.

**Active product gate (follow-up):** `gates/token_space_xstk3_product.py`
replaces `gates/token_space_xstk2_w104.py` as the current XSTK3 A3 product
gate (logical pin `48ae06cb…`, header/layout/logical-digest/no-token_starts,
END=0 frequency 1, XSTK2 refusal by name, direct-oracle semantic parity,
consult smoke, guard baseline evidence, honest candidate-row cost). W104/W103/
W119+ gates/receipts remain historical and untouched.

---

## 1. Token alphabet, internal code mapping, and public contract

### 1.1 Public token vocabulary (frozen)

| Public concept | Public id/space | Rule |
|---|---|---|
| Content tokens | `0..=100277` | `vocab_size = 100278`, unchanged |
| Virtual SEP branch | `100278` | observed next-symbol/document-end branch; **never stored** in the tape/C/wavelet |
| Public token-space marker | `100280` | frozen v1 schema/row-header/HELLO marker (ids `0..=100279`) |
| TERM | `100279` | **retired**; never stored, never accepted in pattern/context/own/count/JSONL, never output |

Public JSONL (`sxgc-arch-b-token-view-next-token-schema-v1`) field set/order,
consult `XSACONS1` v5/v6 row layouts, and `XTQC1` framing/reply layouts keep
their frozen public ids/markers. No public token id is renumbered. Public
answers never expose internal codes or END `0`.

### 1.2 Internal stored alphabet (adapter-only)

```text
END internal code                = 0
content token t (0..=100277)     -> internal code t + 1 (1..=100278)
internal_content_max             = 100278
internal_sigma                   = 100279        (codes 0..=100278)
word_bits                        = 17
wavelet levels                   = 17
separator symbols stored         = 0
terminator symbols stored        = 0
virtual END symbols in S         = 1 (code 0 at S[N-1])
```

The reverse mapping is total for content codes:
`code c in 1..=100278 -> public token c - 1`. Note that internal code `100278`
is **public content token `100277`**, not SEP. Virtual SEP `100278` is a query
classification produced by `DocumentTable` at a document end, never a stored
code. The public content token `100277` and the virtual SEP branch can both
appear in one public answer; they remain distinct public keys `100277` and
`100278`.

### 1.3 Stored sequence and sizes

For `T = token_count` content tokens:

```text
T_codes = [t_0 + 1, t_1 + 1, ..., t_{T-1} + 1]          (length T)
S       = T_codes ++ [0]                                (length N = T + 1)
END     = 0 appears exactly once, at S[N-1]
```

There are no `SEP` or `TERM` symbols in `S`, no SEP positions in `S`, and no
`separator_count`/`global_terminator_count` counter in the XSTK3 format. For
`T = 0` (all-empty documents), `S = [0]` and `N = 1`.

---

## 2. Orientation: generic engine Q, token semantics, and byte separation

### 2.1 Generic engine convention (unchanged)

The generic symbol engine takes a symbol tape `S` and always expands suffixes
of its index-order tape:

```text
Q = rotate_left(reverse(S), 1)
```

There is no runtime orientation flag, alphabet threshold, or codec chooser.
An adapter declares the order in which it presents `S` to the engine; the
engine's `Q` rule is fixed.

### 2.2 Token adapter orientation (normative)

The XSTK3 token adapter presents:

```text
S = T_codes ++ [END]
Q = rotate_left(reverse(S), 1)
  = reverse(T_codes) ++ [END]
```

Why this preserves next-token BWT/FM semantics: for a forward context pattern
`P = [p_0, ..., p_{d-1}]` (content tokens, mapped to internal codes
`c_i = p_i + 1`), backward FM search over `Q` (iterating `c_0, ..., c_{d-1}`)
selects rows whose `Q` suffix starts with `c_{d-1}, ..., c_0`, i.e. forward
occurrences of `P` in `T_codes` ending at position `j`. The BWT symbol at such
a row is the cyclic predecessor of that suffix in `Q`, which is the forward
symbol at `j + 1` (or `END` when `j = T - 1`). Thus the wavelet interval
histogram gives the *next* symbol distribution after the context, exactly the
operation old XSTK2 exposed. In addition, `EXTEND` by one content token is one
FM interval step (`C[c] + rank(BWT, c, lo/hi)`) and increments context depth;
consult pointers remain O(1) per extension.

**Why the byte-lab forward orientation cannot be used unchanged for token
next-token histograms.** The byte virtual-END lab constructs
`S = reverse(T_codes) ++ [END]` so the generic engine's `Q` is
`Q = T_codes ++ [END]` — forward linear suffix order over the raw byte stream.
That is the exact orientation canonical SXI2 byte order needs (suffixes of
`T ++ [END]`), with the virtual END row last and byte positions directly
indexed. On that forward orientation, the FM interval for a pattern `P` counts
occurrences of `P` in forward order and its BWT predecessor histogram reports
the symbol **before** `P` (left context), not the symbol after it (right
context). To obtain next-token histograms from a forward-orientation suffix
structure would require another structure or operation (e.g. enumerate right
extensions through a suffix-tree/LCP/interval-child structure, maintain a
separate reverse-context index, or otherwise materialize forward-successor
queries). XSTK3 does not add such a structure: it keeps the reversed-cyclic
token orientation so the existing wavelet/FM histogram, `EXTEND`, `BRANCH`,
and consult pointer algebra keep their exact semantics. Document boundary
correction is handled separately by `DocumentTable` validation (§4), not by
changing orientation.

### 2.3 Byte SXI2 is separate, untouched, and adapter-specific

The byte adapter's canonical order is forward linear suffix order over raw
bytes followed by one virtual END (`T_raw ++ [END]`), with no inserted `SEP`;
byte `SXI2 v10` bytes are immutable and generated by the byte/range-native
path. The byte virtual-END lab construction (`symbol_boundary.rs`) is a
declared byte adapter/lab convention; this spec does not wire it to the byte
product path, does not change any byte ordering, and does not alter byte pins
(§7.1). The generic engine sees only the adapter-presented `S`; byte and token
adapters may therefore present opposite `S` orientations while sharing the
same engine. That is a declared thin adapter fact, not a second ordering
algorithm, codec selection, or scale threshold.

---

## 3. DocumentTable semantics (content-token ordinals, NO-CROSS)

`DocumentTable` is the generic boundary interface for XSTK3 tokens. It is
stored in the required `docs` member (id `2`); there is no `token_starts`
member. Its primary coordinate space is **content-token ordinals** in
`T_codes` / the public content stream, `[0, T)`.

### 3.1 Definition and invariants

For `D = doc_count >= 1` documents in document order:

```text
doc d in 0..D-1:
  start_d = token_first_global(d)       content-token ordinal, inclusive
  end_d   = start_d + token_count(d)    content-token ordinal, exclusive
  empty   <=> token_count(d) == 0 <=> start_d == end_d

invariants:
  start_0 == 0
  start_{d+1} == end_d                  contiguous content ordinals; no gap
  end_{D-1} == T == token_count
  sum_d token_count(d) == T
  starts are nondecreasing (equal allowed across empty documents)
  corpus_len = T
  virtual END position is T (outside every document: locate(T) == None)
  flags bit0 = empty, all other flag bits 0
```

`start_d` is the public global content-token ordinal (`token_global_index`
origin of doc `d`). It is not a virtual symbol position and does not include
SEP offsets.

For public query-compatibility only, the old virtual start relation is
**derived**, not stored:

```text
virtual_start_global(d) = start_d + d        (= old token_starts relation)
virtual_position(d, local) = start_d + d + local
```

The old `token_starts` member existed only to store `start_d + d`. XSTK3 drops
that member; batch `base`/`off` coordinates (which used the old virtual
coordinates) are computed from this derived relation so old batch answers stay
semantically identical (§4.6). The derived relation is never used for suffix
order, validation, C/wavelet/SA, or storage.

### 3.2 Empty documents and all-empty edge

- **Empty document:** `start_d == end_d == start_{d+1}` (or `T` for trailing
  empty documents). It owns no content position; `locate(pos)` never returns an
  empty document. Empty documents do not insert a SEP into `S`, do not create
  an extra suffix row, and do not contribute a virtual SEP branch to any
  content-pattern query (matching old XSTK2: a content pattern could never
  match at or across a SEP, and the empty doc's SEP was unreachable from
  content contexts). They remain visible in `doc_count`, `doc_bounds(d)`, and
  document scoping/refusal checks.
- **All-empty corpus (`T = 0`, `D >= 1`):** valid edge. `S = [0]`, `N = 1`,
  `doc_count = D`, `token_count = 0`, `symbol_count = 1`,
  `virtual_end_count = 1`; every document row has `token_first_global = 0`,
  `token_count = 0`, `flags = 1`; `corpus_len = 0`; `locate(0) = None`. The C
  table has `C[0] = 0`, `C[1] = 1`, and `C[s] = 1` for `2..=sigma` (END
  frequency `1`, content frequencies `0`). The wavelet/SA handle `N = 1`; SA
  sample count is `ceil(1/64) = 1` with `SA_R[0] = 0`. Every content-pattern
  query is `OFF_CORPUS`/empty; a zero-depth/root pointer is empty; no
  occurrences locate; no virtual SEP branch exists; TERM is still refused.
  Build/open must accept this edge and not reject zero `token_count`.
- **`doc_count == 0`** is refused (`TOKEN_INDEX_GLOBAL_TABLE_INVALID`): an
  index must have at least one document row.

### 3.3 NO-CROSS

Documents clamp context/query only; they never insert an ordering symbol or
change suffix order. For a content pattern of depth `d >= 1` matched at
content-token start `p`:

```text
valid occurrence <=> exists doc d:
    start_d <= p < end_d  and  p + depth <= end_d
```

A match that starts in one document and would continue past `end_d` is a
**cross-document pseudo-occurrence**. It exists in `T_codes` only because the
stored tape has no SEP; it is not an old-XSTK2 occurrence and must be excluded
from every public count/histogram/summary/occurrence answer. A valid occurrence
with `p + depth == end_d` ends at the document end and gets the **virtual SEP
branch** `100278`. A valid occurrence with `p + depth < end_d` gets the public
content token of the next stored content position (`internal_code - 1`).
TERM `100279` and internal END `0` are never public next symbols; at the final
document end the END predecessor is classified as virtual SEP `100278`.

### 3.4 `locate` contract

`locate(pos)` for a content-token ordinal `pos`:
- finds the unique document `d` with `start_d <= pos < end_d` (empty documents
  have no `pos`), returning `(doc_id, end_d - pos)`;
- returns `None` for `pos == T` (virtual END) and for `pos` outside `[0,T)`;
- returns `None` for a position inside no document (cannot happen for
  `pos < T` because documents tile `[0,T)`, except a malformed table, which is
  refused).

Document-scoped consult filters use this same table: doc flags require a valid
`doc_id < doc_count`; both doc restrict and doc exclude yield empty
`OFF_CORPUS`; empty documents produce empty scoped answers.

---

## 4. Exact query semantics (old XSTK2 answer parity via DocumentTable validation)

### 4.1 General rule

For every public operation on the same content/doc table, the **semantic
answer must equal the old XSTK2 answer** computed on
`S_old = content(doc_0) SEP content(doc_1) SEP ... TERM` with `SEP=100278`
after every document including empty documents and one global `TERM=100279`.
Semantic equality covers: status (`OFF_CORPUS`/`FORCED`/`FORK`), `raw_support`,
`content_support`, `sep_count`, full ascending `next_symbol_histogram`, branch
vectors/top-k, count values, all exact summary fields (entropy Q32.32, top1/
top2/singleton/simpson/sum-squares/boundary fraction), ladder entries, scoped
histograms, batch row contents/flags/coords, consult handshake/pointer/reply
semantic fields, and locate occurrence fields (`doc_id`, `token_global_index`,
`token_index_local`, `next_symbol`, `end_is_doc_end`, and byte spans). Internal
index coordinates/costs (`lo`/`hi`, `row`, `lf_steps`, timing) are XSTK3
coordinates/costs and are not required to equal old XSTK2 row numbers; they
are range-size invariant for a fixed XSTK3 logical index. Public JSONL fields
including `rejected_*` retain their old XSTK2 values (index-only queries keep
zeros); hidden cross-boundary pseudo-rows are not reported as sidecar
rejections and do not change the frozen schema.

### 4.2 Normative interval reconstruction and boundary validation

For a content pattern `P` of depth `d >= 1`:
1. Map public content tokens to internal codes `c = t + 1`; never accept
   `SEP`/`TERM` in `P` (same public refusals as old: `INVALID_PATTERN`).
2. Perform the global FM backward search over `Q = reverse(T_codes) ++ [END]`
   to obtain candidate interval `[lo, hi)`. `lo`/`hi` are global XSTK3 rank
   coordinates (`0..=N`).
3. For each candidate row `r in [lo, hi)` whose operation needs an exact
   semantic answer, reconstruct the content-token start ordinal `p` using the
   global SA samples and LF walk with the known depth `d` (with
   `N = T + 1`, the existing reconstruction convention yields `p` in `[0,T)`;
   `SA_R`/LF/index invariants must fail closed if out of range). Then validate
   against `DocumentTable`:
   - locate `p`; if no doc with `start_d <= p < end_d` or `p + d > end_d`,
     **exclude** the row (cross-document or out-of-content pseudo-occurrence);
   - if valid and `p + d == end_d`: semantic next symbol = virtual SEP
     `100278`, `end_is_doc_end = true`;
   - if valid and `p + d < end_d`: semantic next symbol = public content id
     equal to the stored next content code minus 1 (`0..=100277`),
     `end_is_doc_end = false`; if the stored predecessor symbol is END `0` or
     outside content codes, fail closed `TOKEN_INDEX_QUERY_INCONSISTENT`
     unless it is the final-document-end case above;
   - never emit TERM `100279` or internal END `0`.
4. Build the public histogram/support/count/summary from valid rows only:
   `raw_support = valid row count = sum(histogram) =
   content_support + sep_count`; `sep_count = histogram[100278]`;
   `content_support = sum(histogram[0..=100277])`; status `OFF_CORPUS` if
   `raw_support == 0`, `FORCED` if exactly one distinct public branch, else
   `FORK`. SEP counts in distinct/top-k/entropy/boundary metrics exactly as
   old.
5. Zero-depth/root pointers and empty contexts are **empty** (`OFF_CORPUS`,
   zero histogram, counts `(0,0)`, zero summary), never global corpus totals.
   An empty candidate interval returns empty without document lookup.

An implementation may use a proven-equivalent fast path (for example when it
can prove every candidate row is an in-document occurrence and no row ends at
a document boundary) but must produce identical answers, use the same
boundary/depth logic, and report honest cost. It may not silently sample or
expose unvalidated candidate-interval counts.

### 4.3 Operation-by-operation contract

- **next-token (`token-view --op next-token`):** pattern content tokens,
  depth `d`; exact validated histogram over public symbols including virtual
  SEP, never TERM/END; status/support/sep accounting above; frozen JSONL
  schema/field order unchanged. Empty pattern/out-of-range/SEP/TERM refuse as
  old (`INVALID_PATTERN`).
- **count (`token-view --op count`, consult `0x09 COUNT_PTR`):** exact count of
  one public next symbol at an interval/pointer. `symbol` may be content
  `0..=100277` or virtual SEP `100278`; `TERM=100279` or `>SEP` is refused
  (`CONSULT_TOKEN_COUNT_SYMBOL_REFUSED` for consult; same public contract for
  token-view). Empty/depth-0 pointer returns `(0, 0)`. Because virtual SEP and
  boundary exclusion cannot be known without row classification, `COUNT_PTR`
  is no longer an O(levels) `rank_symbol` one-shot in general; it must validate
  candidate rows (or prove an exact equivalent) §4.7.
- **summary (`--summary`, v6 rows, `0x05/0x06/0x07`):** all fields computed from
  the exact validated full histogram (never a sample/shortlist): status,
  distinct, raw/content/sep support, `entropy_bits_q32_32`,
  `top1_count/top2_count/singleton_count`, `simpson_q32_32`,
  `sum_count_sq_lo/hi`, `boundary_fraction_q32_32`, top-k in deterministic
  `(-count, symbol asc)` order including SEP when ranked, never TERM. Top-k
  limit `<=64`, `top_k=0` allowed; top-k >64 refuses
  `CONSULT_TOKEN_SUMMARY_TOPK_REFUSED`; default v5 full histogram is never
  silently truncated.
- **ladder (`0x08 LADDER_SUMMARY`):** `ctx_len <= 1024`, `ndepths` `1..=64`,
  depths strictly increasing in `1..=ctx_len`; each entry is the last `d`
  context tokens, validated independently at depth `d`; entries emitted in
  request order; bad depths refuse `CONSULT_TOKEN_LADDER_DEPTHS_REFUSED`; same
  exact summary core/reply layout `0x86`.
- **branch (`--op branch`, `0x03 BRANCH`, `0x81`):** exact validated histogram
  at the pointer interval/depth; reply layout/size unchanged; pointer returned
  carries depth; root/depth-0 empty; SEP branch included, TERM/END never.
- **scoped summary (`0x0A SUMMARY_PTR_SCOPED`):** flags only bits 0/1/2:
  bit0 `exclude_source` removes one occurrence of `own_symbol` (content or
  SEP; TERM/out-of-range refused `CONSULT_TOKEN_INVALID_PATTERN`); bit1
  `doc_restrict` keeps only valid occurrences in `doc_id`; bit2
  `exclude_doc_source` excludes all valid occurrences in `doc_id`; other flag
  bits refuse `CONSULT_TOKEN_SCOPE_FLAGS_REFUSED`; doc flags require
  `doc_id < doc_count` (`CONSULT_TOKEN_DOC_SCOPE_REQUIRED`); both doc flags
  yield empty `OFF_CORPUS`; doc-scope interval cap (`--doc-restrict-cap`
  default 1024 for restrict, `--boundary-cap` default 8192 for exclude) applies
  to candidate interval rows before validation and refuses past cap
  `CONSULT_TOKEN_DOC_SCOPE_REFUSED`. Excluded cross-boundary pseudo-rows never
  enter the histogram.
- **batch windows (`--windows`/`--output`, v5 full / v6 summary rows):** window
  schema/JSONL validation unchanged; rolling context = last `<=left` content
  tokens cut at virtual SEP; empty context -> empty histogram (never global
  totals); each `tokens[i]` predicts from current context; a SEP sentinel
  position predicts document-end branch then resets context; `doc` default
  `doc_id=doc`, `base` defaults to derived `virtual_start_global(doc)` (equals
  old `content_start`, explicit mismatch refused), unknown doc uses
  `docid=u64::MAX`, base 0; `off=base+start+i`, `depth=start+i`; flags
  `EOF/TRUNCATED/EXCLUDED/RESTRICTED/DOC_EXCLUDED` and exact exclusion flags
  match old semantics; TERM in `prefix`/`tokens` refused; SEP allowed as
  `tokens[i]` sentinel, not as context; no cross-doc occurrences; SEP in
  histogram/EOF, never TERM; row headers keep public marker
  `XSACONS1 | version | alphabet=100280`; deterministic rows, one window at a
  time, no per-position accumulation; `--doc-restrict-cap`/`--boundary-cap`
  same caps/refusals.
- **consult online (`XTQC1`):** handshake/reply framing and sizes unchanged;
  HELLO exposes public contract (public vocab `100278`, sep `100278`, public
  marker/alphabet `100280`, `doc_count`, `token_count`, `symbol_count=N=T+1`,
  stored separator/terminator counts derived `0`, logical digest tag); TERM is
  never an admissible symbol/branch. `QUERY`, `EXTEND`, `BRANCH`, `LOCATE`,
  summaries/count/scoped/ladder operation semantics are the validated
  semantics above; `EXTEND` maps content token `t` to internal `t+1` and
  increments depth; malformed frames/depth/top-k/locate limits and refusal
  names unchanged (`CONSULT_TOKEN_DEPTH_REFUSED`, `..._BAD_*`, etc.);
  cross-index pointer `index_tag` mismatch refused
  `CONSULT_TOKEN_PROTOCOL_PTR_INDEX_MISMATCH`; palette pointers from another
  index never accepted. `LOCATE` returns semantic occurrence fields and
  `end_is_doc_end`; its `row` field is an XSTK3 global rank (not comparable to
  old XSTK2 row numbers), frozen at the semantic level only as described in
  §4.1.
- **byte spans (`--op query`):** span resolution via bound direct tokenizer
  (sidecar-free default) or optional read-only Tier-1 sidecar is unchanged;
  spans validate doc token counts/pattern/next symbol/inside-document bounds;
  no mandatory sidecar; missing source refuses `TOKEN_INDEX_SPAN_SOURCE_REQUIRED`
  with no silent fallback/re-tokenization; public `rejected_*` counters keep
  old values (0 for index-only path). §4.7 cost applies to the required
  occurrence validation.

### 4.4 Virtual SEP branch `100278` (retained for semantic compatibility)

`100278` is a first-class **public observed branch**, not a stored symbol:
- It appears in next-token histograms, branch vectors, top-k, summary
  `sep_count`/`boundary_fraction`/`distinct_support`, count replies, scoped
  histograms, batch rows/EOF flag, and locate `next_symbol` with
  `end_is_doc_end=true`, exactly when a valid context occurrence ends at a
  document end (`p + depth == end_d`).
- It is the only interpretation of the `END` predecessor at the final
  document end; END `0` is never public.
- Pattern/context inputs never accept SEP as a context token or pattern token
  (old refusal behavior); batch uses SEP only as an observed-position sentinel
  that resets context; consult `own_symbol`/count symbol may be SEP `100278` as
  an observed/own symbol.
- Because SEP is not stored, it has no C-table frequency/index and cannot be
  backward-extended as a context token; no `SEP` symbol appears in manifest
  member counts or `docs`/var tables.

### 4.5 TERM retirement (never stored/accepted/output)

Public `TERM=100279`:
- is absent from internal alphabet (`sigma=100279` covers codes
  `0..=100278`; code `100278` is content token `100277`, not TERM);
- is rejected by pattern/context/JSONL/own/count parsers with the same public
  refusals as old XSTK2 (`INVALID_PATTERN`, `CONSULT_TOKEN_INVALID_PATTERN`,
  `CONSULT_TOKEN_COUNT_SYMBOL_REFUSED`, JSONL parse refusal);
- is never a histogram branch, summary branch/top-k, locate `next_symbol`,
  reply field/search string, or `token_starts`/manifest count;
- any stored/claimed TERM in an XSTK3 container (symbol `100279` or above
  `internal_sigma`, nonzero terminator count/field, per-doc/per-range
  terminator policy) is refused by name
  `TOKEN_INDEX_TERM_RETIRED_REFUSED` (or existing policy/table refusal where
  structurally applicable);
- the old `global_terminator_count=1`/`separator_count=D` header/count model is
  retired; XSTK3 uses `virtual_end_count=1` and derives stored SEP/TERM counts
  as zero.

### 4.6 Pointer and depth rules

- The XSTK3 online pointer layout is the existing 32 B `XTP1 | u32 depth |
  u64 lo | u64 hi | u64 index_tag`; `index_tag` is the LE first 8 bytes of
  the XSTK3 `logical_index_sha256`.
- `depth` is **semantically mandatory** for every pointer operation
  (`BRANCH`, `SUMMARY_PTR`, `SUMMARY_PTR_SCOPED`, `COUNT_PTR`, `LOCATE`,
  extension-derived summaries/ladders), not merely for locate: document
  boundary validation compares `p + depth` with `end_d`, and `end_is_doc_end`
  is determined by `depth`. An interval without its depth cannot be classified
  safely.
- `depth == 0` (root) is always empty/OFF_CORPUS, never global corpus totals.
  A non-empty interval requires `depth >= 1`; `depth > 1024` refuses
  `CONSULT_TOKEN_DEPTH_REFUSED` (existing cap). `EXTEND` increments `depth`
  and maps content `t -> t+1`; a zero interval stays empty while depth still
  increments; pointer `lo`/`hi` must satisfy `lo <= hi <= symbol_count`.
- Pointers from a different index (different `index_tag`) are refused; no
  server-side pointer table; pointer replies carry the same depth used for
  validation. Locate requires `depth >= 1`; `limit <= 65536`.

### 4.7 Exact cost, budget, cap, and refusal implications (honest)

Old XSTK2 could answer histograms/summaries/branch/count from the wavelet
interval in O(levels + distinct branches) and `COUNT_PTR` in O(levels)
`rank_symbol` steps with no row positions. In XSTK3 the candidate interval can
contain cross-document pseudo-rows and its BWT next symbols can be wrong at
document ends; therefore **all exact next-symbol/count/summary/ladder/branch/
scoped/batch/consult answers that depend on row validity or document-end
classification require locating/validating candidate rows against
`DocumentTable`** (or an exact proven-equivalent shortcut). Consequences:

- **Cost:** worst case per operation is proportional to candidate interval
  rows `hi - lo`, each requiring LF/SA-sample reconstruction (bounded by SA
  stride 64 LF steps plus wavelet rank/access steps) and a `DocumentTable`
  lookup (binary/interval lookup, O(log D) unless implemented otherwise).
  Candidate width may exceed old `raw_support` because it includes
  cross-document pseudo-rows. Old XSTK2 query cost envelopes, W103/W104/122/
  126 cost claims, and the "count = two rank_symbol calls" statement are
  retired for XSTK3; new gates must measure and report honest cost (wall, LF
  steps, candidate rows, DocumentTable touches, RSS). No serving/scale claim
  follows from old numbers.
- **`--exact-budget N` (`token-view --op query`):** the budget must bound the
  work actually required: check candidate interval rows `hi - lo` against the
  budget before validation and refuse `EXACT_BUDGET_EXCEEDED` when the
  candidate work exceeds it; then validate the interval and apply occurrence
  collection limit separately. This can refuse a query whose post-validation
  semantic support is within the old budget because candidate work includes
  pseudo-rows. That is an explicit capacity/refusal implication, not a
  semantic-answer change; successful queries still match old answers exactly.
  No silent sampling is allowed.
- **Document-scope caps:** `--doc-restrict-cap` / `--boundary-cap` remain the
  contract for scoped filters; apply them to **candidate interval rows**
  (`hi-lo`) before validation/location, refusing past cap with the existing
  `CONSULT_TOKEN_DOC_SCOPE_REFUSED`. This can refuse a scoped query whose valid
  in-doc support is below the cap if pseudo-rows push candidate width past it.
  Both doc flags still return empty without validation.
- **Unscoped operations:** no new default cap/flag is introduced. Unscoped
  next-token/count/summary/branch/ladder/batch operations must still return
  exact old-equivalent answers; if their candidate interval is large, their
  cost is large (interval-proportional). Operator/acceptance must price that
  cost; implementations must not silently cap, sample, or skip validation.
- **`LOCATE` limit:** `limit <= 65536` bounds emitted valid occurrences, not
  validation work for exact `raw_support` (which requires checking the full
  candidate interval); `rows_located` counts valid returned occurrences;
  `truncated` is semantic valid support vs returned limit. Exact-budget is the
  only candidate-work bound where present.
- **Fail-closed invariants:** any row with inconsistent `p`/doc bounds/next
  symbol, internal END/TERM exposure, accounting mismatch, or unvalidated
  histogram fails closed `TOKEN_INDEX_QUERY_INCONSISTENT` (or the existing
  named consult/token-view refusal). No partial/sampled public answer.

---

## 5. XSTK3 container format v3

File extension convention `.xstk3`; dispatch is by magic, not suffix. All
integers little-endian; offsets 64-bit; SHA-256 identity/member hashes; atomic
publish/resume/scratch conventions preserved (no overwrite, corrupt scratch
rebuilt, foreign scratch refused). Unknown magic/version/flags/member id is
refused by name; `flags` must be 0.

### 5.1 Layout and member set

```text
offset 0   fixed header: 560 B, zero-padded; §5.3
payload    members, 8-byte aligned, ascending member_id:
             1  manifest (canonical JSON, required, §5.4)
             2  docs DocumentTable (required, §5.5)
             3  (retired token_starts: forbidden/refused, never present)
             4  exec_range_dir (optional; global base/carry only, §5.6)
             5  span_binding (optional; 248 B, §5.7)
            32  global_c_table (required, codec 1, §5.8)
            33  global_wavelet (required, codec 1, §5.8)
            34  global_sa_samples (required, codec 1, §5.8)
member dir member_count * 72 B entries, sorted by member_id (§5.9)
footer     72 B: magic copy, directory offset/bytes, member count, reserved,
           payload checksum, file bytes (§5.9)
```

Member ids not listed are forbidden/unknown. Member id `3`, legacy shard
member ids `16..=31` (old XSTK1 per-shard range), id `35`/unknown codec
members are refused by name; there is no `token_starts` member and no
per-shard range. Minimum member count is `5` (manifest, docs, C, wavelet, SA).

New magics (all 8 bytes, NUL-padded): container `XSTK3\0\0\0`, docs
`XSTD3\0\0\0`, exec range `XSRD3\0\0\0`, span binding `XSPB3\0\0\0`, C table
`XGTC3\0\0\0`, wavelet `XGWV3\0\0\0`, SA samples `XGSA3\0\0\0`. Directory
codec ids keep the old numbering: `1` manifest JSON, `2` docs DocumentTable16,
`4` exec range dir88, `5` span binding, `6` global C, `7` global wavelet, `8`
global SA samples; codec id `3` (token_starts) is forbidden. Old XSTK2 magics
(`XSTK2`, `XSTD2`, `XSTT2`, `XSRD2`, `XSPB2`, `XGTC2`, `XGWV2`, `XGSA2`) are
refused by name; legacy sharded magics (`XSTK1`, `XSTW1`, `XSTS1`, `XSTC1`,
`XSTD1`, `XSHD1`) remain refused by their old names.

### 5.2 Fixed schema constants / orientation

```text
public_token_space = 100280       (frozen public schema id-space marker)
vocab_size         = 100278       (content tokens 0..=100277 unchanged)
content_min        = 0
content_max        = 100277
public_sep_id      = 100278       (virtual query branch; not stored)
internal_end_code  = 0
internal_symbol_bias = 1          (token t -> t + 1)
internal_sigma     = 100279
internal_content_max = 100278
word_bits          = 17
wavelet_levels     = 17
rank_block_bits    = 512
sa_stride          = 64
orientation_id     = 3            = token_reversed_virtual_end_cyclic_bwt
hash_id            = 1            = SHA-256
boundary_policy_id = 1            = token_virtual_end_document_table_v1
global_suffix_codec_id = 1        = global_bwt_wavelet_fm_v3
```

`orientation_id=3` names the declared orientation
`S = T_codes ++ [END]`, `Q = rotate_left(reverse(S),1) =
reverse(T_codes) ++ [END]`. Only codec `1` exists in XSTK3 v3; there is no
codec chooser/runtime threshold; codec `2`/unknown codec and any
`orientation_id != 3` are refused. Byte SXI2 orientation/pins are not
represented by XSTK3 and are untouched.

### 5.3 Fixed header (560 B)

Enumerated in order; widths sum to 560. Any nonzero padding/unspecified field,
magic/version mismatch, fixed-constant mismatch, or inconsistent count is
refused.

| Offset | Bytes | Field | Value / invariant |
|---:|---:|---|---|
| 0 | 8 | `magic` | `XSTK3\0\0\0` |
| 8 | 4 | `format_version` | `3` (old `2`/XSTK2 refused by name) |
| 12 | 4 | `flags` | `0` |
| 16 | 4 | `header_bytes` | `560` |
| 20 | 4 | `member_entry_bytes` | `72` |
| 24 | 8 | `file_bytes` | actual total file size |
| 32 | 8 | `member_directory_offset` | directory offset |
| 40 | 4 | `member_count` | directory entry count (`>=5`) |
| 44 | 4 | `public_token_space` | `100280` |
| 48 | 4 | `vocab_size` | `100278` |
| 52 | 4 | `content_min` | `0` |
| 56 | 4 | `content_max` | `100277` |
| 60 | 4 | `public_sep_id` | `100278` |
| 64 | 4 | `internal_end_code` | `0` |
| 68 | 4 | `internal_symbol_bias` | `1` |
| 72 | 4 | `internal_sigma` | `100279` |
| 76 | 4 | `internal_content_max` | `100278` |
| 80 | 4 | `wavelet_levels` | `17` |
| 84 | 4 | `rank_block_bits` | `512` |
| 88 | 4 | `sa_stride` | `64` |
| 92 | 4 | `policy_id` | input docs policy `1`/`2` (old names), else refused |
| 96 | 4 | `orientation_id` | `3` (`token_reversed_virtual_end_cyclic_bwt`) |
| 100 | 4 | `hash_id` | `1` (SHA-256) |
| 104 | 4 | `input_mode_id` | `1` tier1_sidecar_local, `2` builtin_direct, `3` builtin_validated; else refused |
| 108 | 4 | `global_suffix_codec_id` | `1`; other refused |
| 112 | 4 | `boundary_policy_id` | `1` (`token_virtual_end_document_table_v1`) |
| 116 | 8 | `doc_count` | `D >= 1` |
| 124 | 8 | `token_count` | `T >= 0` |
| 132 | 8 | `symbol_count` | `N = T + 1` |
| 140 | 8 | `virtual_end_count` | `1` |
| 148 | 8 | `execution_range_count` | `0` if no exec dir, else row count |
| 156 | 352 | `identity[11][32]` | 11 SHA-256 slots, see below |
| 508 | 8 | `manifest_member_offset` | member 1 offset |
| 516 | 8 | `manifest_member_bytes` | member 1 bytes |
| 524 | 32 | `manifest_member_sha256` | member 1 SHA-256 |
| 556 | 4 | `word_bits` | `17` |

Header fields for old `separator_count`, `global_terminator_count`, `term_id`,
and `token_starts` are **absent by design**. Stored separator/terminator
counts are derived zero; validated END is represented by the internal mapping
and `virtual_end_count=1`. A container carrying old terminator/SEP counters or
a term symbol is refused (`TOKEN_INDEX_TERM_RETIRED_REFUSED` /
`TOKEN_INDEX_SEP_POLICY_INVALID`).

Identity block (`11 x 32 B`, slots 0..10) retains the binding names/order:

0. `tier1_manifest_sha256` (zero allowed: no mandatory sidecar)
1. `tokenizer_sha256`
2. `container_sha256` (zero allowed)
3. `raw_sha256`
4. `m15_sha256` (zero allowed)
5. `seps_sha256` (input document/SEP boundary binding stream; NOT stored SEP symbols)
6. `meta_sha256` (zero if absent)
7. `token_id_stream_sha256` (public content token stream, no inserted SEP/TERM)
8. `docs_sha256` (docs DocumentTable member SHA-256)
9. `token_counts_sha256` (per-doc `u32` counts LE digest)
10. `logical_index_sha256` (see §5.10)

### 5.4 Manifest member (id 1)

Canonical JSON schema `xsa-token-space-index-manifest-v3`, carrying:
- `format_version=3`, container/member magic/codec bindings, build tool/format
  version, local same-machine pipeline provenance;
- public/internal alphabet block exactly matching §5.2: public
  `vocab_size=100278`, `content_min=0`, `content_max=100277`,
  `public_sep_id=100278`, `public_token_space=100280`, retired TERM
  `100279` explicitly recorded as retired/never-stored (no stored terminator
  field), internal `end_code=0`, `symbol_bias=1`, `sigma=100279`,
  `content_max=100278`, `word_bits=17`;
- boundary policy `token_virtual_end_document_table_v1`, NO-CROSS statement,
  content-token ordinal DocumentTable description, virtual SEP query branch,
  all-empty edge statement;
- global counts: `docs=D`, `tokens=T`, `symbols=N=T+1`, `virtual_ends=1`,
  `stored_separators=0`, `stored_terminators=0`;
- identity hashes, global table digests/sizes, `logical_index_sha256`,
  canonical payload checksum, member receipts;
- optional `execution_range_policy` (only if exec dir present:
  execution-only, declared, range-size invariant; no semantic shards/index/
  per-range terminator) and `span_source_policy` (`direct_bound_tokenizer` |
  `optional_tier1_sidecar` | `none`), optional Tier-1 validation reference
  (never required, never token-order source), direct binding/prefix fields
  where applicable;
- tokenizer identity/config/vocab/special-token policy, policy/orientation/
  codec keys matching the header.

Retired XSTK2 manifest keys are refused by name: sharded fields
(`shard_count`, `shard_dir`, `shard_plan`, `shard_cap`, `shards`,
`virtual_base`, `per_shard_term`, `terminator_count`,
`global_terminator_count`, `global_sep_positions_sha256`, `token_starts`,
`separator_count`) and any per-shard/per-range terminator/index/aggregation
construct. No `2^30` index/format/query boundary or ordering threshold exists;
a build-time execution resource unit may appear only as a declared range
policy outside logical identity, with range-size invariance.

### 5.5 `docs` DocumentTable member (id 2, required)

Magic `XSTD3\0\0\0`, `u32 version=3`, `u32 row_bytes=16`, `u64 doc_count`,
`u64 token_count` (32 B header) + `D` rows of 16 B in document order:

| Field | Bytes | Meaning / validation |
|---|---:|---|
| `token_first_global` | 8 | content-token ordinal `start_d` (NOT virtual symbol position); `start_0=0`, `start_{d+1}=start_d+count_d` |
| `token_count` | 4 | `end_d - start_d`; empty iff 0 |
| `flags` | 4 | bit0 empty (`== (count==0)`); other bits 0 |

Validation: header `doc_count/token_count` agree with header and rows; rows
tile `[0,T)` with no gaps; `end_{D-1}=T`; sum counts `=T`; flags only bit0
and consistent; `sha256(rows counts LE u32) == identity.token_counts_sha256`;
member digest/member size match directory; `docs_sha256` matches identity.
Empty docs allowed anywhere; all-empty edge valid (§3.2). `locate` is derived
from this table (§3.4). There is no `token_starts` member; old `XSTT2` magic or
member id `3` in its place is refused `TOKEN_INDEX_TOKEN_STARTS_FORBIDDEN`.

### 5.6 Optional `exec_range_dir` (id 4)

Present iff `execution_range_count > 0`. Magic `XSRD3\0\0\0`, `u32 version=3`,
`u32 row_bytes=88`, `u64 range_count`, `u64 symbol_count=N` (32 B header) +
88 B rows: `u64 range_index`, `u64 global_row_start`, `u64 global_row_end`,
`u64 global_base`, `u64 global_run_base`, `u64 reserved0=0`,
`u8 carry_sha256[32]`, `u32 flags=0`, `u32 reserved1=0`.

Rows tile the global suffix-order interval `[0,N)` contiguously; each row
carries only global rank/run base and carry digest. Contains no member ids, no
per-range BWT/C/SEP/TERM/SA index, no terminator, no SEP counts; never read to
answer queries except optional tiling validation; excluded from
`logical_index_sha256`; omitted from logical identity/receipts. Range size is a
build-time resource choice; logical index and query answers (including JSONL
answers, coordinates, spans) must be identical across range sizes
(range-size invariance).

### 5.7 Optional `span_binding` (id 5, 248 B exact)

Magic `XSPB3\0\0\0`, `u32 version=3`, `u32 span_policy_id` (`1` direct bound
tokenizer, `2` optional Tier-1 sidecar, `3` none), `u64 doc_count`, then seven
32 B hash slots (`tokenizer_sha256`, `config_sha256`, `vocab_sha256`,
`raw_sha256`, `seps_sha256`, `meta_sha256`, `tier1_manifest_sha256`; zero
allowed where optional). Exact length `248`; short/216 B form refused by name
(existing `TOKEN_INDEX_UNSUPPORTED_MEMBER`/version refusal); no per-token
spans stored; span policy/binding behavior and prefix/raw extent rules are
unchanged from the accepted direct-span contract. No mandatory sidecar; no
silent re-tokenization/fallback; missing span source on `--op query` refuses
`TOKEN_INDEX_SPAN_SOURCE_REQUIRED`.

### 5.8 Global suffix members (codec 1, required)

Exactly one global suffix codec `1 = global_bwt_wavelet_fm_v3`; all three
members present, no codec-2 member, no per-range/per-shard members.

- **`global_c_table` (id 32, codec 6):** magic `XGTC3\0\0\0`, `u32 version=3`,
  `u32 sigma=100279`, `u64 symbol_count=N` (24 B header) + `(sigma+1) = 100280`
  `u64` cumulative counts `C[0..=sigma]`. Validation: `C[0]=0`,
  nondecreasing, `C[sigma]=N`, END frequency `C[1]-C[0]==1`, sum
  `freq(1..=100278) == T == N-1`; exact match to global BWT histogram; no
  SEP/TERM frequency.
- **`global_wavelet` (id 33, codec 7):** magic `XGWV3\0\0\0`, `u32 version=3`,
  `u32 levels=17`, `u32 sigma=100279`, `u32 rank_block_bits=512`,
  `u64 symbol_count=N`, `u64 level_zero_counts[17]` (168 B header) + for each
  level (MSB..LSB stable partition) LSB-first packed bitvector
  `ceil(N/8)` bytes and `ceil(N/512)` little-endian `u64` cumulative-rank
  blocks. Validation: zero bit padding, monotone rank blocks, consistent zeros
  totals, rank over global `[0,N)`; no shard/range offsets; symbol values
  `0..=100278` (END `0`, no TERM `>=100279`).
- **`global_sa_samples` (id 34, codec 8):** magic `XGSA3\0\0\0`, `u32 version=3`,
  `u32 stride=64`, `u64 symbol_count=N`, `u64 count=ceil(N/64)` (32 B header)
  + `count` `u64` values `SA_R[64*k]` in global coordinates `[0,N)`.
  Validation: count formula, every value `< N`, deterministic from global
  order; no per-shard member.

All bounds use `N = token_count + 1` (not `token_count + doc_count + 1`). C
table `sigma+1` entries with END frequency `1` and SA/wavelet bounds `N=T+1`
are normative. Old XSTK2 `N=T+D+1`, SEP freq `D`, TERM freq `1` are refused as
part of XSTK2 by name.

### 5.9 Directory, footer, publish/resume

- **Directory entry (72 B):** `u32 member_id`, `u32 codec`, `u32 flags`,
  `u32 reserved=0`, `u64 offset`, `u64 bytes`, `u64 count`, `u8 sha256[32]`;
  sorted strictly ascending by member_id; offsets 8-byte aligned,
  non-overlapping, within file, no unlisted trailing bytes; flags/reserved 0.
- **Footer (72 B):** `magic[8]=XSTK3\0\0\0`, `u64 directory_offset`,
  `u64 directory_bytes`, `u32 member_count`, `u32 reserved=0`,
  `u8 payload_checksum[32]` (canonical hash over sorted member receipts),
  `u64 file_bytes`.
- Atomic publish (`.partial` + hard-link, no overwrite), scratch
  journal/resume, corrupt-scratch rebuild, foreign-plan refusal, pre/post
  bound-input hash checks and no-mutation checks are unchanged conventions.
  Header/directory/footer offsets/counts/sizes/hashes must agree; any mismatch
  refuses by name (`TOKEN_INDEX_HEADER_MISMATCH`, `TOKEN_INDEX_FOOTER_MISMATCH`,
  `TOKEN_INDEX_MEMBER_SHA_MISMATCH`, `TOKEN_INDEX_TRUNCATED`, etc.).

### 5.10 Logical index digest

`logical_index_sha256` covers the canonical logical members and all semantic
schema constants, and excludes the manifest itself, optional `exec_range_dir`,
optional `span_binding`, input mode, file offsets, and range metadata:

```text
SHA-256(
  b"XSTK3-LOGICAL-V3" ||
  LE32(public_token_space, vocab_size, content_min, content_max,
       public_sep_id, internal_end_code, internal_symbol_bias,
       internal_sigma, internal_content_max, wavelet_levels,
       rank_block_bits, sa_stride, policy_id, orientation_id,
       boundary_policy_id, hash_id, global_suffix_codec_id) ||
  LE64(doc_count, token_count, symbol_count, virtual_end_count) ||
  identity[1] || identity[3] || identity[5] ||
  identity[7] || identity[8] || identity[9] ||
  for member_id in [2, 32, 33, 34] ascending:
      LE32(member_id) || LE64(member_bytes) || sha256(member bytes)
)
```

`identity[9]` is `token_counts_sha256`; `identity[8]` is `docs_sha256`.
Header field order above is fixed; implementers must hash exactly this byte
stream (same pattern as old XSTK2 `XSTK2-LOGICAL-V2`). For a given corpus,
tokenizer/config, and content/doc table, the digest must be invariant to
execution range size, span binding presence/absence, and direct vs Tier-1
validation binding (only logical members/constants are included). Query
answers and byte spans must also be range-size invariant; only
`exec_range_dir` provenance/build journal may differ.

### 5.11 Fail-closed open validation and refusals

XSTK3 open/query must fail closed by name (nonzero exit, no JSONL records;
named code on stderr) for all of:

- **Old format refusals:** magic `XSTK2\0\0\0`, `format_version=2`, or any
  XSTK2 member magic/version -> `TOKEN_INDEX_SUPERSEDED_XSTK2_REFUSED`.
  Magic `XSTK1\0\0\0` / version 1 / legacy sharded member magics or per-shard
  ids `16..=31`/`shard_dir`/`virtual_base`/per-shard terminator ->
  `TOKEN_INDEX_SHARDED_XSTK1_REFUSED` or
  `TOKEN_INDEX_SHARD_STRUCTURE_FORBIDDEN` (preserved names). `SXI2` magic ->
  `TOKEN_INDEX_FORMAT_REFUSED` (SXI2's own reader refuses XSTK3/non-SXI2 by
  name: mutual refusal preserved). Unknown version ->
  `TOKEN_INDEX_VERSION_UNSUPPORTED`.
- **XSTK3 structural refusals:** bad magic/version/flags/header/reserved;
  fixed-constant mismatch; bad member directory/footer/sha/size/alignment;
  member id `3` or `XSTT2` magic ->
  `TOKEN_INDEX_TOKEN_STARTS_FORBIDDEN`; unknown member/codec ->
  `TOKEN_INDEX_UNSUPPORTED_MEMBER`; docs DocumentTable tiling/empty flag/
  count/digest invalid -> `TOKEN_INDEX_GLOBAL_TABLE_INVALID`; C table extent/
  sigma/monotonic/END freq/content sum/BWT mismatch -> `TOKEN_INDEX_C_TABLE_MISMATCH`;
  wavelet padding/rank/zeros/symbol range -> `TOKEN_INDEX_WAVELET_INVALID`;
  SA sample count/range/order -> `TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE`;
  range dir invalid/not tiling/non-global -> `TOKEN_INDEX_RANGE_DIR_INVALID`;
  span binding short/216 B/fields -> existing
  `TOKEN_INDEX_UNSUPPORTED_MEMBER`/`TOKEN_INDEX_VERSION_UNSUPPORTED` (248 B
  exact); manifest disagreement/sharded key -> `TOKEN_INDEX_MANIFEST_MISMATCH`
  (or sharded refusal); identity agreement -> `TOKEN_INDEX_IDENTITY_MISMATCH`;
  logical digest mismatch -> `TOKEN_INDEX_LOGICAL_DIGEST_MISMATCH`;
  TERM/END policy violation/claimed stored TERM -> `TOKEN_INDEX_TERM_RETIRED_REFUSED`
  (or `TOKEN_INDEX_SEP_POLICY_INVALID` where structurally applicable).
- **Query/refusal names preserved** (old public contract): `INVALID_PATTERN`,
  `EXACT_BUDGET_EXCEEDED`, `TOKEN_VIEW_SOURCE_REQUIRED`,
  `TOKEN_VIEW_SOURCE_CONFLICT`, `TOKEN_INDEX_SPAN_SOURCE_REQUIRED`,
  `TOKEN_INDEX_QUERY_INCONSISTENT`, `CONSULT_TOKEN_PROTOCOL_PTR_INDEX_MISMATCH`,
  `CONSULT_TOKEN_DEPTH_REFUSED`, `CONSULT_TOKEN_SUMMARY_TOPK_REFUSED`,
  `CONSULT_TOKEN_LADDER_DEPTHS_REFUSED`,
  `CONSULT_TOKEN_COUNT_SYMBOL_REFUSED`, `CONSULT_TOKEN_SCOPE_FLAGS_REFUSED`,
  `CONSULT_TOKEN_DOC_SCOPE_REQUIRED`, `CONSULT_TOKEN_DOC_SCOPE_REFUSED`,
  `CONSULT_TOKEN_INVALID_PATTERN`, and malformed-frame `..._BAD_*` refusals.
  All TERM inputs use the existing public refusal name; the named
  `TOKEN_INDEX_TERM_RETIRED_REFUSED` is the container-level condition.
- **Source selection:** exactly one of `--token-index` (XSTK3) xor
  `--container` (byte SXI2) for `token-view`/`consult` dispatch; both ->
  `TOKEN_VIEW_SOURCE_CONFLICT`, neither -> `TOKEN_VIEW_SOURCE_REQUIRED`.
  XSTK3 dispatch refuses old XSTK2/XSTK1/sharded/non-XSTK3 by name; no shard
  selection flag.

---

## 6. Invariants (machine-checkable)

1. **Alphabet/mapping:** `internal_end_code=0`, `internal_symbol_bias=1`,
   `internal_sigma=100279`, `internal_content_max=100278`, `word_bits=17`;
   `S` contains only codes `0..=100278`; code `0` occurs exactly once, at
   `S[N-1]`; no stored `SEP` or `TERM` symbol exists.
2. **Sizes:** `N = symbol_count = token_count + 1 = S.len()`;
   `virtual_end_count=1`; stored separator/terminator counts are 0;
   `doc_count >= 1`; `token_count = sum_d token_count(d)`.
3. **DocumentTable:** content ordinals `[0,T)` tiled by `D` contiguous
   document ranges; `start_0=0`, `start_{d+1}=end_d`, `end_{D-1}=T`, empty iff
   `start_d==end_d`; `locate(T)=None`; flags only bit0; derived virtual
   relation available only for batch-coordinate compatibility.
4. **Orientation/order:** `S=T_codes++[END]`; `Q=rotate_left(reverse(S),1)
   = reverse(T_codes)++[END]`; generic engine order over `Q`; token adapter
   preserves reversed-cyclic next-token semantics; byte SXI2 forward order is
   a separate adapter and unchanged.
5. **Global suffix structure:** C length `sigma+1`; `C[0]=0`,
   `C[sigma]=N`, END freq `1`, content freq sum `N-1`, exact BWT agreement;
   wavelet/SA bounds `N=T+1`; one global structure, no shards; execution
   ranges are lexical intervals with global base/carry only.
6. **NO-CROSS/semantics:** every next-symbol/count/summary/branch/ladder/
   scoped/batch/consult/locate answer equals old XSTK2 semantic answer on the
   same content/doc table; cross-doc pseudo-occurrences excluded; doc-end
   next symbol is virtual SEP `100278`; TERM `100279` and END `0` never public;
   SEP never a context/pattern token; accounting
   `raw_support = content_support + sep_count = sum(public histogram)`.
7. **Validation:** every interval row contributing to an exact answer is
   validated/located against `DocumentTable` with known depth; pointer depth
   is carried and checked; zero-depth/root/empty context is empty; no silent
   sampling/fast-path divergence; invariant violations fail closed.
8. **Range invariance:** `logical_index_sha256`, logical members, and all
   query semantic answers/spans are identical across execution range sizes;
   manifest/exec_range_dir/span_binding/input_mode excluded as specified.
9. **Container/identity:** manifest/logical digest/footer/directory agreement;
   old XSTK2 refused by name; XSTK1/SXI2 refusals preserved; byte SXI2 v10
   bytes/pins unchanged; historical receipts untouched.

---

## 7. Pin disposition

### 7.1 Absolute byte pins (unchanged; not regenerated)

Byte canonical SXI2 v10 remains untouched and exact. These byte pins are
absolute acceptance gates for any future lane and must not change:

- 100 MB byte `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`
  (91,598,584 B),
- 1 GB byte `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`
  (846,903,896 B),
- 10 GB byte `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`,
- 100 GB byte `312958d1…` (only in its separately authorized gate),
- byte virtual-END lab/all-N oracle tests and SXI2 reader/byte consult outputs.

### 7.2 Old token XSTK2 pins: retired as XSTK3 format pins, regenerated

Because XSTK3 removes stored SEP/TERM, changes stored sequence length/alphabet
and member set (`N=T+1`, no `token_starts`, new header/logical domain), old
XSTK2 container bytes and logical digests necessarily change. The following
old accepted token XSTK2 pins are **retired as XSTK3 acceptance pins** and are
retained historical read-only evidence only; they must not be edited or
silently reused:

- A3 logical `69fb6de615392056ea94d5f33b48fe7191ac21cc1d54043bb308314af02717ca`,
- A10 / 10 GB logical `9b8e8748d4764f9f4da2812edb9fdc04a6d502fa7aa5082044068f732caef41f`,
- 100 MB token logical `39bf09c44e7afc48490d20867e21dc6fa5eebaf6068aa83f4e418f0641a9dc5f`
  (old container 62,395,272 B),
- 1 GB token logical `bd051d5aa95b6093c7c584fd65d264e2e8aafe234ae9277a3df42d994a736ae5`,
- 100 GB token logical `12928f050edffa9493339f4c05999333ce1d6993e829f2eb908496b4dac73802`,
- old XSTK2 sequence/container digests (`41f9c78d…`, `e37036f2…`, container
  hashes in W130/W131/W9 receipts).

New XSTK3 pins (handled by separate implementation/gate lanes) must be
generated and recorded for A3, A10, 100 MB, 1 GB, 10 GB, and only if separately
authorized 100 GB; old receipts remain unchanged. Content-derived identity
hashes over public content tokens/per-doc counts (`token_id_stream_sha256`,
`token_counts_sha256`) should remain equal for the same content/doc table and
are the bridge for semantic parity; old logical/container pins are not.

---

## 8. Adversarial test matrix (implementation/gate requirement)

Each item is a named test/gate case; fixtures must include a direct old-XSTK2
semantic oracle (old query answers on the same content/doc table) and an
independent full suffix/query oracle where applicable.

### 8.1 Format, mapping, orientation, container

1. Tiny fixture mapping: public `0`, `100277` (max internal `100278`), SEP not
   stored; verify `S=T_codes++[END]`, `Q=reverse(T_codes)++[END]`, `N=T+1`,
   END freq 1, C/wavelet/SA match direct oracle on all N; public `100277` branch
   and virtual SEP `100278` remain distinct in outputs.
2. Recursive generic expansion parity on fixture + all-N direct suffix oracle;
   range invariance (`exec_range_ranks` 0 / 262144 / 4096 or larger) identical
   logical members/digest/answers; manifest/exec range excluded.
3. Container roundtrip/reader refusal suite: XSTK2 magic/version by name;
   XSTK1 sharded and SXI2 magic by name; unknown version/member/codec; magic/
   flags/reserved/header constants mismatch; truncated/short/sha/footer/
   directory/alignment/trailing bytes; logical digest mismatch; manifest
   disagreement/sharded/retired keys; all-empty valid; `doc_count=0` refused.
4. Table validation: docs non-contiguous/overlap/sum/flags/empty mismatch;
   docs header counts mismatch; C length/sigma/monotonic/END freq/content sum/
   BWT mismatch; wavelet padding/rank/zeros/TERM symbol; SA count/range/order;
   token_starts member id 3/XSTT2 refused; legacy shard ids 16..31 refused;
   range dir not tiling/non-global/per-range terminator refused; span binding
   216 B/short refused and 248 B accepted; TERM storage/field refused.
5. Atomic publish/resume/corrupt scratch/foreign plan/pre-post input hash; no
   overwrite; deterministic rebuild byte-identical; byte pins unchanged.

### 8.2 Query semantics parity (old XSTK2 answers, all operations)

6. Single token mid-document: content branch only; single token occurring at
   doc end: virtual SEP `100278` branch only; token occurring both: FORK with
   exact `sep_count`, `content_support`, `raw_support`, ascending histogram;
   last token of last document: SEP branch, never END/TERM.
7. Cross-document pseudo-occurrence: context formed by last token of doc `d`
   and first token of doc `d+1` (and longer cross-boundary patterns) excluded;
   if only pseudo rows, `OFF_CORPUS`; if mixed, support/histogram/status equal
   old valid-only answer; locate excludes them.
8. Max token `100277`: pattern/search/count/summary/top-k/scoped/batch/consult
   emit public `100277`, not `100278`, when next token is content `100277`;
   boundary END/next-doc content corrected to virtual SEP `100278`.
9. TERM retirement: `100279` in pattern/prefix/tokens/own/count/JSONL refused
   with old public refusal names; never in JSONL histogram/branches/top-k/
   occurrence/summary/consult replies; internal END `0` never public.
10. Empty docs before/between/after nonempty: all query/locate/span/summary
    answers equal old oracle; scoped doc restrict/exclude on empty doc empty;
    both flags empty; out-of-range doc refused.
11. All-empty corpus: build/open valid (N=1, C[1]=1, SA count 1); every content
    query OFF_CORPUS/empty; root/zero-depth empty; count `(0,0)`; summary zeros;
    locate empty; consult root empty; TERM still refused; no panic/underflow.
12. Count/summary/ladder/branch/scoped: `count` content+SEP exact, TERM/out-of-
    range refused; summaries exact Q32.32/SIMPSON/sum-squares/singleton/top1/
    top2/boundary/top-k tie order, SEP included when ranked, top-k limit/0;
    ladder depth validation/order/entries; scoped flags/caps/doc scope/both
    flags; all match old oracle.
13. Batch v5/v6: rolling `left` window/truncation flags; SEP sentinel predicts
    end branch then resets; empty context empty (never global totals); doc/base
    derived virtual coordinate parity including empty docs and unknown doc;
    explicit base mismatch refused; off/depth/docid/flags and exact exclusions
    match old; TERM refused; caps/refusals.
14. Consult XTQC1: HELLO fields/root pointer; QUERY/EXTEND/BRANCH/LOCATE/
    SUMMARY_PTR/QUERY/EXTEND_SUMMARY/LADDER_SUMMARY/COUNT_PTR/SUMMARY_PTR_SCOPED
    semantic parity old oracle; pointer depth carried/validated; zero-depth
    empty; depth>1024/topk>64/ladder bad/locate limit/bad frames refusals;
    cross-index pointer mismatch; TERM refusal; root not global totals; locate
    `end_is_doc_end` and virtual SEP; row/lo/hi are XSTK3 coordinates.
15. Direct spans: `--op query` direct sidecar-free vs optional Tier-1 sidecar
    span equality; span source required refusal; no re-tokenization fallback;
    `rejected_*` fields keep old index-path values (0); spans range-size
    invariant.
16. Cost/cap/refusal: candidate interval with cross-boundary pseudo-rows wider
    than semantic support; `--exact-budget` checked on candidate work refuses
    `EXACT_BUDGET_EXCEEDED` (and succeeds when candidate <= budget); doc-scope
    cap checked on candidate rows refuses past cap; no silent sampling;
    inconsistent/leaked END/TERM/internal code fails closed
    `TOKEN_INDEX_QUERY_INCONSISTENT`.

### 8.3 Resource/guard/historical

17. MACHINE_LAW audit for changed build/query stages: structures touched,
    storage order, page-touch estimates at scale; no hidden corpus-sized random
    structure; query LF/DocumentTable touch cost reported honestly.
18. Guard: no new sharded/`2^30`/per-shard TERM/query aggregation constructs;
    old XSTK2 refusals/deprecation pointers match; historical receipt hashes
    unchanged; effective guard forbidden appropriate to lane.
19. Byte regression: all byte virtual-END lab tests and SXI2 pins unchanged;
    byte product path not wired to token/XSTK3 adapter.

---

## 9. Staged implementation plan (separate authorization per stage)

No stage is executed by this design lane. Each stage is narrow, one writer,
with named gates; historical receipts untouched; byte path untouched.

1. **Stage 0 — spec/guard/deprecation registration.** Land this spec; update
   guard/refusal/pin registers only to point XSTK2 material to this deprecation
   pointer; keep old receipts/hashes frozen. Gate: doc/guard self-test; no
   product source/default change.
2. **Stage 1 — token boundary adapter + internal mapping + DocumentTable.**
   In `symbol_expansion.rs`/`symbol_boundary.rs`/`token_build.rs` S1 front-end:
   write packed S as internal codes `t+1` plus final END `0` only (no SEP/TERM);
   map public tokens at front-end/output; docs spool becomes DocumentTable rows
   (content ordinals, empty docs, all-empty); add token virtual-END boundary
   policy and validation; `TOKEN_ALPHABET`/`word_bits` constants to
   `sigma=100279`, `word_bits=17`; keep public `vocab_size=100278`, public
   stream/count digests computed on public content. Gate: boundary/unit tests,
   all-empty/max-token, byte lab unchanged, no product switch.
3. **Stage 2 — generic engine orientation/parity.** Ensure generic PFP chain/
   expansion over `Q=reverse(T_codes)++[END]` with DocumentTable validation;
   direct suffix oracle all-N; range invariance; no codec/orientation selector;
   keep byte adapter lab convention separate. Gate: fixture + A3-sized oracle;
   old semantic answer oracle available read-only; no byte pins change.
4. **Stage 3 — XSTK3 writer/reader/container.** New XSTK3 v3 writer/reader
   (magic/header/docs DocumentTable/no token_starts/C/wavelet/SA bounds N=T+1/
   manifest/logical digest/refusals/atomic publish), streaming S5 path, old
   XSTK2 refusal by name, XSTK1/SXI2 refusals preserved; remove XSTK2 as
   product target only in the same authorized lane. Gate: roundtrip/refusal/
   all-empty/range invariance/container structural tests; old receipts unchanged.
5. **Stage 4 — exact XSTK3 query semantics.** Implement validated interval
   reconstruction/validation and virtual SEP synthesis in XSTK3 query core;
   adapt `token_view.rs`, `consult_token.rs` (JSONL/rows/XTQC1/pointers depth,
   cost/caps/exact-budget implications, TERM retirement); parity suite vs old
   XSTK2 semantic oracle across next-token/count/summary/ladder/branch/scoped/
   batch/consult/spans and adversarial boundary cases. Gate: full parity matrix;
   no silent sampling; honest cost report; no serving claim.
6. **Stage 5 — gates and regenerated pins.** Fresh A3 semantic gate (old oracle
   + independent order/query oracle + range invariance + refusals/no mutation);
   A10 gate; 100 MB/1 GB/10 GB gates; 100 GB only if separately authorized.
   Regenerate XSTK3 pins and record new receipt; byte SXI2 pins absolute exact;
   guard/MACHINE_LAW/unsafe-cost audits; no historical hash edits.
7. **Stage 6 — production integration and documentation.** Fold XSTK3 into the
   one build path/CLI as authorized; deprecate/redirect old XSTK2 docs/tests
   via new pointers; keep old XSTK2 read-only; no byte change.

Dependencies: Stage 1/2/3/4 can be fixture-gated in parallel only where they do
not share files; final product acceptance is gated on Stage 4 parity + Stage 5
gates. Any failure stops promotion; no silent fallback to old XSTK2.

---

## 10. Open risks / questions

1. **Query cost explosion:** interval-row validation turns histogram/count/
   summary/branch/ladder/consult operations from wavelet-only cost into
   per-candidate-row LF/wavelet/DocumentTable work. Coarse contexts or large
   intervals can be expensive; only exact-budget (query op) and doc-scope caps
   bound some operations. New cost census and acceptance envelopes are
   required; old XSTK2 cost/serving numbers do not apply.
2. **Refusal/answer edge:** candidate interval includes cross-doc pseudo-rows,
   so exact-budget/doc-scope caps applied to candidate work may refuse queries
   whose semantic support is inside the old cap/budget. This is deliberate for
   bounded work, but operator/product review should confirm the public refusal
   expectation and whether any additional exact boundary structure is wanted
   (not in this approved direction).
3. **Locate/LF random-access cost:** validation needs SA-sample/LF walks and
   DocumentTable lookups; MACHINE_LAW page-touch audit at Pile scale and query
   memory/RSS profile are unproven; `SA_STRIDE=64` and doc-table binary search
   may dominate.
4. **Semantic parity at scale:** old XSTK2 answer oracle availability for
   A10/100 GB and full all-N order verification; new XSTK3 logical/container
   pins must be generated; old receipts must stay frozen. Semantic parity for
   batch base/off derived virtual coordinates and empty docs needs explicit
   reference tests.
5. **TERM retirement wire compatibility:** public HELLO/row-header `alphabet`
   (`100280`) and legacy `term`/`separator_count`/`terminator_count` slots must
   be mapped carefully in implementation: public schema markers stay frozen,
   TERM is never accepted/emitted as a symbol, stored counts derive zero.
   Confirm exact `XTQC1` HELLO value policy in the implementation gate.
6. **All-empty/zero-doc edge:** all-empty `N=1` exercises wavelet/SA/C loops
   and rank blocks; `doc_count=0` refusal must not reject valid all-empty
   docs. Add explicit unit/gate coverage.
7. **Code-mapping collision confusion:** internal code `100278` is public
   content `100277`, while virtual SEP is also public `100278`; output mapping
   and training/manifest labels must not confuse them. Tests must assert both
   in the same answer.
8. **Byte path scope creep:** no byte product wiring, no SXI2 byte/pin change;
   keep token orientation adapter separate from byte forward order; ensure
   guard/refusal changes do not alter byte artifacts/behaviors.
9. **Guard/deprecation churn:** moving XSTK2 docs/tests/receipts to historical
   status may create new guard hits; use additive deprecation pointers and
   do not edit historical receipts. Confirm effective forbidden policy with
   operator/Emender in implementation lanes.
10. **Range invariance with removed token_starts:** logical digest/member set
    changes; ensure `exec_range_dir`/span binding remain excluded and range
    sizes produce identical query answers/coordinates. Verify at >=2 range
    sizes on every gate.

---

## 11. Quick reference: old XSTK2 vs XSTK3

| Aspect | Old XSTK2 (historical) | XSTK3 (this spec) |
|---|---|---|
| Stored tape | `tokens SEP ... TERM` | `T_codes ++ [END]`; no SEP/TERM |
| Alphabet | `sigma=100280`, SEP `100278`, TERM `100279` | `sigma=100279`, END `0`, content `t->t+1`, word_bits 17 |
| Public vocab | content `0..=100277`, SEP `100278`, TERM `100279` | content `0..=100277` unchanged, SEP `100278` virtual, TERM `100279` retired |
| `N` | `T + D + 1` | `T + 1` |
| Document table | `docs` + `token_starts` | `docs` DocumentTable only (content ordinals; no `token_starts`) |
| Orientation | `S_old` with SEP/TERM; `Q=reverse(S_old[:-1])++TERM` | `S=T_codes++END`; `Q=reverse(T_codes)++END` |
| C table | `sigma+1`, SEP freq D, TERM freq 1 | `sigma+1`, END freq 1, content sum T, no SEP/TERM freq |
| SA/wavelet bounds | `N = T+D+1` | `N=T+1` |
| Container | magic `XSTK2`, version 2 | magic `XSTK3`, version 3; XSTK2 refused by name |
| Query answers | old oracle | equal old semantic answers via DocumentTable row validation |
| Cost | wavelet interval / O(levels) count | candidate-row validation + LF/DocumentTable; honest cost/caps |
| Pins | retired as XSTK3 pins (historical) | regenerate XSTK3 pins; byte SXI2 pins absolute unchanged |
