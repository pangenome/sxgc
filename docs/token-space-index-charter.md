# Token-space index charter (supersedes sharded token-index design)

**Status:** operator-directed architectural correction, 2026-12-20. This
document is the guiding work charter for the token-space index. Existing token
index design docs/receipts that describe `2^30` document-disjoint shards,
per-shard `TERM`, independent per-shard BWT/FM, or query-time shard aggregation
are **deprecated as architecture** and retained only as historical/oracle
evidence.

## 0. One path through the algorithm (operator law)

There is **exactly one algorithm path** after the front-end. Byte and token
inputs are the same abstract machine input:

```
SymbolTape = integer vector (word width/range parameterized) + DocumentTable
```

- Byte symbols: 8-bit integer range; tokens: wider integer range (content IDs +
  boundary policy). The ONLY orthogonal numeric parameter is word width/range.
- Same generic symbol-PFP / recursive-PFP / lift / lexical-range / χ / suffix
  query engine for both. No byte-vs-token codec selection, no PFP-vs-SA branch,
  no per-alphabet/scale threshold, no `2^30` semantic sharding, no alternate
  builder.
- Document boundaries are a uniform `DocumentTable` + generic boundary policy
  (SEP/TERM virtual query semantics) shared by both alphabets; any output/query
  adapter exception must be thin, declared, and operator-approved.
- W101's codec-1-vs-codec-2 choice is withdrawn: there is one generic symbol
  codec, not a chooser. A receipt/design must show the concrete path trace and
  prove only word width/range and the declared thin artifact/boundary adapter
  vary.

## 1. Why Tier-2 exists, and what is deprecated

The frozen Tier-2 token-BWT/χ index was a **positive control / independent oracle
and baseline**, not a production format and not a template for the new token
index. Its `2^30` document-disjoint sharding, per-shard terminator, independent
per-shard BWT/wavelet/FM, and query aggregation were implementation artifacts of
that reference (memory envelope for a direct per-shard SA/BWT builder and the
G0 pre-registration), not mathematical properties of token suffix order.

**Deprecated as architecture/product/format:**
- `2^30` semantic sharding of token suffix/FM order;
- one virtual `TERM` per document-disjoint shard;
- `virtual_base` / `shard_dir` independent BWT/wavelet/FM indexes;
- query-time aggregation of shard-local histograms/support as the index model;
- `XSTK1` sharded semantics as the target token-space index format;
- W77/W77b sharded token-index design, W93/W99 "direct-token-SA + 2^30 shard
  exception", and W96/W97/W98 sharded token-index evidence as acceptance paths.

**Retained only as frozen positive controls/oracles (read-only):**
- Tier-2 A3/A10 manifests/shards and accepted oracle outputs;
- Tier-2 A3/A10 parity vectors/oracles for verifying tokenization/query
  semantics;
- no Tier-2 rebuild/reshard/mutation; no G4/100GB/Pile/serving/scale claim.

## 2. The target: one token-space index in the same symbol machine as bytes

A token-space index is the token-ID analogue of the byte index, with tokenization
as the front-end only:

```
raw corpus + bound tokenizer/config + docs (or byte parse front-end for bytes)
        ↓
one SymbolTape: alphabet + DocumentTable + SEP/TERM policy + identity hashes
        ↓
ONE generic symbol-PFP / recursive-PFP / lift / lexical-range / χ engine
  (same algorithm for byte alphabet and token alphabet)
        ↓
one global suffix order for the complete corpus
        ↓
execution ranges = contiguous lexical intervals of that one order
  (global rank/run bases + carry/stitch; NOT semantic shards)
        ↓
one logical global token index + query
        ↓
thin artifact/query adapters: SXI2 byte container / XSTK2 token index
```

Hard invariants:
1. **One global token suffix order** over the complete tokenized corpus.
2. **One global terminator** at the complete-corpus/container end; SEP after
   every document including empty docs; no per-shard TERM.
3. **No `2^30` semantic cap.** `2^30` may exist only as an explicitly declared
   execution-resource unit if a job must be bounded, never as an index
   boundary, terminator, format field, query boundary, or algorithm selector.
4. **Execution ranges are lexical partitions of the global order**, with global
   rank/run bases and exact carry/stitch; changing range size must produce the
   same logical index and query answers (range-size invariance).
5. **No independent per-shard suffix/BWT/FM indexes and no query aggregation.**
   Query operates on the one global index.
6. **One generic symbol engine for byte and token alphabets.** Only the symbol
   alphabet (and an explicitly declared document/SEP/TERM policy + thin
   artifact/query adapter) may vary. No alternate ordering algorithms or
   alphabet-size/scale thresholds without explicit operator approval.
7. Tokenization is a local same-machine front-end: accepted Tier-1 sidecar or
   bound built-in tokenizer/config (+ docs map); direct tokenizer mode is
   sidecar-free; no cross-machine transfer; never silently re-tokenize.
8. Exact output/query contract: `sxgc-arch-b-token-view-next-token-schema-v1`
   semantics, status/support/SEP accounting, TERM never in histogram/pattern,
   full ascending histogram, deterministic JSONL/batch, named refusals.

## 3. Format direction

The token-space container must be explicitly versioned as a **global** index
format (working name **XSTK2**, not an in-place reinterpretation of accepted
`XSTK1`):

- global document/token tables, one global terminator, SEP policy;
- one global BWT/FM/wavelet (or PFP/range global suffix structure) with global
  rank/run bases;
- optional execution-range directory carrying global base/carry only, no
  independent per-shard indexes and no per-shard terminator;
- fail-closed version refusal of old sharded `XSTK1` by name;
- byte-identical query answers across execution range sizes;
- optional direct tokenizer span mapping; no mandatory Tier-1 sidecar.

Byte canonical `SXI2 v10` remains untouched and exact.

## 4. Work plan / lanes

- **W100 — global token-space index prototype (symbol-PFP/range).** Build a
  bounded prototype of the generic symbol-tape PFP/recursive/lift + lexical
  range/index construction for token IDs, one global terminator, no `2^30`
  semantic shards, range-size invariance; exact order/query vs independent
  token oracle on fixture/A3/100MB; design XSTK2 global layout; no100GB/product
  default edit until proven.
- **W101 — XSTK2 format/query contract and acceptance-guard update.** Define
  global index/query schema, deprecate sharded XSTK1 semantics, update
  `path_unification` guard/review rules to forbid `2^30`/shard/TERM-per-shard
  in logical/index layers, require range-invariance tests and one global index;
  update Emender/operator handshake and documentation notices (no Tier-1/Tier-2
  mutation).
- **P3+ — production integration/gates:** fold corrected global token index into
  the one build path; exact A3/A10 → 100MB/1GB → 10GB → 100GB gates with
  independent oracle (Tier-2 only as read-only positive control; no G4/Pile/
  serving/scale without separate authorization); 100GB raw prefix/direct
  tokenizer front-end (W97/W98 assets) reused; no A100 sidecar required.

## 5. Acceptance/review law

Every token-index design receipt/confirmation must include:
- `index_object_model`: one global suffix order, one global terminator, SEP/doc
  policy, global bases/carry, execution-range policy (no semantic shards);
- `range_invariance`: exact same logical index/query answers for multiple
  range sizes;
- `global_order_oracle`: exact equality to an independent full suffix/query
  oracle;
- `path_unification`: shared generic symbol engine; only alphabet/document
  policy/artifact adapter differences; no unapproved algorithm/threshold/scale
  exception;
- `tier2_role`: oracle/positive control only; no mutation, no format reuse;
- static guard evidence: reject `2^30`/`shard_dir`/per-shard `TERM`/query
  aggregation in the logical/index layer (execution-only range policy allowed
  only if range-size invariant and declared).

## 6. Document disposition

- `docs/architecture-b-token-index-design.md` (W77/W77b) and
  `docs/architecture-b-token-index-design-w77c-addendum.md`: **deprecated as
  architecture** (sharded/`2^30`/per-shard TERM design); retained historical.
- `docs/unified-build-architecture.md` (W93): **superseded** where it proposes
  two ordering kernels/direct-token-SA exception + `2^30` shards; generic
  symbol-tape path in this charter governs.
- `docs/symbol-tape-path-unification.md` (W99): audit/exception register stays
  as historical audit; its recommendation of direct-token-SA + `2^30` shard
  exception is **withdrawn/rejected** by operator; this charter governs.
- W96/W97/W98 receipts, W95 census, and Tier-2/token-index prototypes:
  historical evidence only; not acceptance of the token-space index
  architecture.
- Byte canonical SXI2/range build docs remain valid; no byte behavior change.

## 7. Lane status (2026-12-20)

- **W101 complete (design/format/acceptance correction; baseline `bc278f0a`):**
  design-only + lab guard/schema/docs/receipt. No product source/default edit,
  no build, no A10/100GB/Pile run, no Emender/Tier-1/Tier-2/container mutation,
  no accepted receipt hash edits. Deliverables:
  - `docs/xstk2-token-space-index-format-w101.md` — XSTK2 v2 global format
    (560 B header, global docs/token-start tables, one global TERM, global
    suffix structure, optional execution-range directory with global base/carry
    only, optional direct tokenizer span mapping, fail-closed XSTK1 refusal),
    exact v1 global query/API/refusal contract, range-size invariance, and
    Emender/migration handshake.
  - `gates/receipts/architecture-b/token-space-index/format-guard-w101/` —
    machine-readable `design_confirmation.json` (includes `index_object_model`,
    `range_invariance`, `global_order_oracle`, `tier2_role=oracle_only`,
    `deprecation`, `path_unification`), `xstk2_format_schema.json`,
    `query_contract.json`, `emender_handshake.json`, `deprecation_pointer.json`,
    `format_rules_register.json`, `guard_report.json`, `README.md`.
  - `gates/path_unification_guard.py` — extended lab guard/validator: new
    logical/index/format/query patterns (`semantic_shard_cap`,
    `shard_dir_virtual_base`, `per_shard_term`, `shard_aggregation`,
    `logical_ordering_threshold`, `legacy_sharded_xstk1`), `--extra-register`,
    and token-index confirmation validation requiring `index_object_model`,
    `range_invariance`, `global_order_oracle`, `tier2_role=oracle_only`,
    mandatory deprecation references, and no numeric `shard_cap`.
  - Deprecation pointers added additively under old XSTK1 design/prototype/gate
    receipts (W77/W78A/W78B/W93/W95/W96/W97/W98) without modifying any accepted
    receipt file or recorded hash; W77c addendum banner added.
  - Emender handshake records that W77b Q3 (per-shard TERM/shard plan), Q6
    (frozen 2^30 shard plan) and W78A A3 prototype acceptance are
    superseded/reopened as historical evidence pending a new XSTK2 A3 global
    gate; new A3/A10/100GB prerequisites and production order after W100 are
    specified.
  - Baseline guard (read-only, W99+W101 registers): 191 files, 837 hits,
    i=130/ii=147/iii=560, unregistered=0, forbidden=560 expected baseline
    violations pending W100/implementation; accepted lanes must show
    forbidden=0.
- **W100 complete (bounded lab/prototype evidence only; not acceptance):**
  global token-space index prototype (one SymbolTape/DocumentTable, SEP per
  doc incl empty, ONE global TERM, generic symbol-PFP/recursive/lift, one
  global order verified position-wise vs independent direct suffix oracle,
  global BWT/wavelet/FM + C/SA/docs, range-size invariance, exact query/SEP/
  no-TERM accounting, A3 38/38 frozen Tier-2 positive control). Production
  generic PFP-to-BWT full owned-offset suffix-order expansion was the explicit
  blocker; W101 contract confirmed with OQ-W101-1..7 resolved and product
  XSTK2 blocked pending that expansion on both alphabets + A3 global gate +
  guard forbidden=0.
- **W102 complete (bounded lab/prototype evidence only; not acceptance; baseline
  `3d428429`):** `docs/token-space-index-global-expansion-w102.md` + receipt
  `gates/receipts/architecture-b/token-space-index/global-expansion-w102/`.
  One generic integer SymbolTape/DocumentTable/uniform boundary policy
  parameterized only by word width/range, tested through the same code for
  BOTH byte and token alphabets (`gates/token_space_expand_lab.cpp`). Generic
  PFP parse recursion to `m=1` (no leaf suffix sort) + generic `pfp_lift` +
  owned-offset expansion (window + successor phrase rank, declared lexical
  symbol slices with global rank bases/carry) emits the full global suffix
  permutation with **no direct suffix oracle in the builder**; exact on all N
  positions vs the independent direct oracle for byte fixture/byte docs/token
  fixture/A3/~100 MB A10 prefix; one global BWT/wavelet/FM/C/SA/docs index with
  range-size invariance (logical members/BWT/query identical across 4–5 range
  policies and when range metadata is absent); exact next-token/count/branch/
  query/SEP/no-TERM/accounting vs direct scan oracle; A3 38/38 vs frozen
  Tier-2 read-only positive control; W100 direct-order/index member bytes equal
  for token datasets. Lab static guard forbidden=0; shared `path_unification`
  section; core `lean/TokenSpaceExpansion.lean` compiles no-sorry; production
  seam options OPT-W102-A/B/C documented in `production_seam.json` (recommended
  shared generic expansion module + remove `build_pfp` census threshold).
  Blockers: XSTK2 product implementation/deprecated token path removal not
  authorized; expansion is an exact full-window sort prototype (24.9 s/355 MB
  at ~100 MB Q vs direct oracle 18.4 s/587 MB) with no production radix/
  streaming refinement; product guard baseline remains 560 class-iii hits
  unchanged (no product edit). No A10/10 GB/100 GB/Pile run, no Emender/
  Tier-1/Tier-2/container mutation, no product source/default/flag edit.

## 7. Emender review status (W100/W101/W102)

- W100 accepted as **bounded lab/prototype evidence only** (one global order oracle
  exact, range-size invariance, A3 38/38 vs frozen Tier-2 positive control,
  100 MB global index/query cost).
- W101 XSTK2 global contract **confirmed** with OQ-W101-1..7 resolved:
  one fixed generic symbol path (no codec chooser/threshold), fail-closed XSTK1
  refusal, optional global-only exec_range_dir excluded from logical identity/
  query, range-invariance matrix, sidecar-free direct tokenizer spans default,
  Emender Q3/Q6/W78A acceptance historical-only, Tier-2 oracle_only, and
  product XSTK2 implementation blocked until W100 production generic
  PFP-to-BWT full-order expansion is proven on both symbol alphabets + A3
  global gate + guard forbidden=0. No product/A10/100 GB/Pile/serving/scale
  authorization. W102 supplies the bounded lab proof of that generic expansion
  on both alphabets (byte fixture/byte docs; token fixture/A3/~100 MB prefix)
  with exact all-position oracle equality, range-size invariance, W100 index
  parity, static guard and Lean invariant; product XSTK2/guard clean and A3
  global gate remain pending separate authorization.
