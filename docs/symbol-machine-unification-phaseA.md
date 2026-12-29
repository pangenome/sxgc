# W10 unification Phase A — shared PFP chain, boundary policy and byte virtual-END lab

> **SUPERSEDED (XSTK3 product switch):** `docs/xstk3-token-virtual-end-format.md`
> is the current normative token-space format spec. XSTK3 v3 replaces stored
> SEP/TERM tape symbols with a virtual END + `DocumentTable`, has no
> `token_starts` member, synthesizes virtual SEP `100278` at query time, and
> retires TERM `100279`; old `XSTK2` files/pins are refused/historical only.
> This document is retained read-only as historical XSTK2 evidence; old XSTK2
> logical/container pins are retired and not acceptance targets. Historical
> receipts are byte-unchanged. Current product gate:
> `gates/token_space_xstk3_product.py`.


- **Lane:** W10-unify-gates Phase A (E1 shared PFP orchestration + E2
  `BoundaryPolicy`/`DocumentTable` groundwork). **Base:** committed main
  `c4da61e7`. Isolated worktree, one writer; **no push/merge**, **no byte
  product switch**, no environment gate/fallback, no fixed cap relaxation.
- **Scope:** make the duplicated recursive `pfp_parse ids` / census / leaf /
  lift orchestration between the byte and token paths one shared module,
  introduce an explicit boundary policy + document table contract, and prove
  canonical byte virtual-END order in a lab with an all-N direct suffix oracle.
  Accepted byte SXI2 v10 bytes and token XSTK2 logical output are unchanged.
- **Governing memo:** `gates/receipts/architecture-b/token-space-index/w10-unification-efficiency-scouts/unification-architecture.md`
  (E1, E2, Phase A/B split).

## 1. What is shared now

### 1.1 Shared recursive PFP chain (`xsa/src/symbol_pfp.rs`)

`symbol_pfp.rs` owns the pieces both front-ends previously duplicated:

- `PfpCensus` and `read_pfp_census` / `PfpCensus::from_bytes`: exact 40-byte
  five-`u64` census (`lower`, `upper`, `words`, `owned`, `max_id`) and the
  common `is_valid()` shape check.
- `ChildParse { census, dir }` (`tape()` / `inverse()` paths).
- `PfpChainHost` with the declared seams: `adopt_level`, `parse_child`,
  `descend`, `adopt_child`, `child_done`, `lift`, `leaf`.
- `run_pfp_chain_level`: one recursive level
  `adopt_level -> parse_child -> (descend ? (adopt_child | recurse -> child_done) -> lift : leaf)`.

The two hosts keep only their declared front-end differences:

| Front-end | Byte (`build_pfp.rs::BytePfpChain`, called by `rank_tape`) | Token (`symbol_expansion.rs::TokenPfpChain`, called by `run_pfp_chain_with_profile`) |
|---|---|---|
| L1 parse | byte-mode `pfp_parse` + unused END byte before `rank_tape` | `pfp_parse ids` of `Q.ids` (`l1`) |
| descend decision | data census + planned kernel bound + `free`/lift scratch fit; resume journals may force descent | child census `upper > 1` |
| leaf | direct `stream_rank inverse` of the lower tape | seed trivial `m = 1` inverse of the child parse, then `pfp_lift` |
| stage vocabulary | `P{level}`, `PFP_CENSUS`, `PFP_LEAF`, `id-parse.N`/`leaf.N`/`lift.N`/`rank.N` receipts | `lN`, `P{L}->P{L-1}` lift labels, `PFP_*` stderr forwarded |

No stage name, receipt name/order, `PFP_CENSUS`/`PFP_LEAF` field, budget
argument or `pfp_parse`/`pfp_lift`/`stream_rank` invocation changed. The byte
host's journal adoption checks and verified-receipt reuse are preserved.

Differential tests added:

- `symbol_pfp::tests::{census_decodes_five_words_and_refuses_short_extent,chain_driver_sequences_descend_leaf_lift_and_adoption}`:
  census decoding/refusal and mock-host event order for descend/leaf/lift plus
  adopted-child skip.
- `symbol_expansion::tests::token_pfp_chain_matches_legacy_cascade_on_small_fixture`:
  the pre-refactor token cascade is kept as a test oracle; new
  `run_pfp_chain` matches its `l1..lN` `parse.u64`, `typemeta`, `census`,
  `inverse` bytes and level count on a small recursive fixture.
- `xsa/tests/pfp_byte_chain.py`: small deterministic byte fixtures (leaf and
  recursive) compared to pre-refactor binary pins for both budgets, including
  `PFP_CENSUS`/`PFP_LEAF`/`PFP_LIFT` stream and the fail-closed `-m 1M` P3
  refusal/scratch cleanup.

## 2. BoundaryPolicy + DocumentTable contract (`xsa/src/symbol_boundary.rs`)

Declared in a lab module; the product token constructor
`SymbolTape::from_symbols` is unchanged.

```rust
pub enum BoundaryPolicy {
    TokenStructural { sep_id: u32, term_id: u32 },
    ByteVirtualEnd { unused_end_byte: u8 },
}

pub struct DocumentTable {
    pub policy: BoundaryPolicy,
    pub starts: Vec<u64>,
    pub ends: Vec<u64>,
    pub corpus_len: u64,
}
```

- `DocumentTable` is the generic boundary interface: `from_byte_docs`,
  `from_token_rows`, `validate`, `doc_count`, `doc_bounds`, `locate`,
  `validate_tape`. Coordinates are the policy's symbol order.
- `byte_virtual_end_tape(raw, doc_starts, unused_end_byte)` is the lab byte
  virtual-END `SymbolTape` constructor. It validates that `unused_end_byte` does
  not occur in `raw`, maps the present raw byte values in ascending order to
  symbols `1..=h` (SXI2 `CodeMap` order), places symbol `0` as the single
  virtual END, inserts **no SEP**, and builds the tape with
  `S = reverse(T_codes) ++ [0]`. Because the generic engine expands suffixes of
  `Q = rotate_left(reverse(S), 1)`, this lab tape's `Q` is the canonical forward
  tape `T_codes ++ [0]`, so the expansion permutation indexes raw byte offsets
  `0..=N` (virtual END row `N`). **The byte product path is not wired to this
  constructor in Phase A.**

### 2.1 Exact semantics

- **Token:** content symbols `< sigma`, one `SEP` after every document including
  empty documents, one global `TERM` at the complete-corpus end. `DocumentTable`
  content ranges are `[start, end)` in tape coordinates; the SEP symbol is at
  `end`, the next document starts at `end + 1`, and `TERM` is at
  `corpus_len - 1`. `locate` returns `None` at SEP/TERM.
- **Byte virtual END:** canonical byte suffix order is forward raw suffix order
  over `T ++ [END]` with `END` ordered below every real byte. Present raw bytes
  are ordered by their raw value. `DocumentTable` ranges are contiguous,
  nonempty raw byte extents in `[0, N)`; the virtual END row at `N` is outside
  every document (`locate(N) == None`). No SEP symbol exists in the order.
- **Document context (both):** documents only clamp context/query at
  `DocumentTable` ends (NO-CROSS). They never insert an ordering symbol or
  change suffix order.

### 2.2 All-N canonical byte order oracle

`symbol_boundary::tests::byte_virtual_end_generic_order_matches_direct_suffix_oracle`
builds a deterministic 1,000,003-byte fixture (all present bytes mapped by the
present-byte histogram; unused END byte `0xff`; 37 documents) and runs the
generic `run_pfp_chain` + `expand_owned_offsets` over the lab tape. The result
is compared at **every** position against an independent prefix-doubling cyclic
direct suffix oracle (validated against a naive suffix sort on a tiny vector);
the oracle requires the unique minimum END at the end so cyclic-shift order is
suffix order. Result: exact equality on all `N + 1 = 1,000,004` positions,
virtual END row first; the test runs in ~1.2 s.

### 2.3 Blockers / exact caveats for Phase B

1. **SEP-inserted byte tapes are not canonical byte order.** W102's
   `byte_fixture`/`byte_docs` used `byte256` with inserted `SEP` and one `TERM`;
   that proves generic algorithm exactness for byte-range alphabets, not SXI2
   canonical raw-byte order. The lab here uses `ByteVirtualEnd` with no inserted
   separator.
2. **Orientation.** The generic engine always expands suffixes of
   `Q = rotate_left(reverse(S), 1)`. Token XSTK2 uses the reversed-cyclic
   orientation; canonical byte SXI2 order is `forward_linear` suffix order of
   `T ++ [END]`. The lab resolves this by storing `S = reverse(T_codes) ++ [END]`
   so `Q = T_codes ++ [END]`. Phase B must make an explicit orientation decision
   for the product: either the byte adapter always presents the reversed tape
   into the generic engine, or the engine gains a declared `orientation`
   parameter (`forward_linear` vs `reversed_cyclic`) and the byte raw front-end
   feeds forward `T`. This must be operator-approved before any byte product
   switch.
3. **Unused END byte selection.** Byte `pfp_parse` requires one raw byte value
   absent as its END code. SXI2's symbol order is virtual END code `0`, then the
   present raw values in ascending order as codes `1..h`; the lab mapping uses
   the present-byte histogram (so the numeric value of `unused_end_byte` does
   not affect order). Multiple absent raw bytes are tolerated by the mapping
   (their codes are unused); the one explicit `unused_end_byte` is the parser's
   END code. The byte parser's byte-mode L1 remains the declared byte front-end
   difference; Phase B must keep it aligned with this mapping.
4. **Byte artifact stack remains SXI2-specific.** The SXI2 v10 `m1`/`m5`/
   `m11`/`m12`/`m13`/`m20` emitter (`range_fragment.cpp`/`rows.cpp`) still has
   256-column layout, 9-bit digits, exact χ 256-column carry state, LCP/predecessor
   rows and document-context trie. There is no generic ordered-suffix/LCP record
   sink yet, and exact χ is not reconstructible from compact summaries. Canonical
   SXI2 order alone is not sufficient for a byte product switch.
5. **Known bounded-memory blocker:** byte W118 100 GB peaked at ~433 GiB RSS;
   the 512 GiB / 1 TB bounded direction needs a separate byte raw/column audit
   even if ordering is shared.

## 3. What remains adapter-only

- **Byte front-end + SXI2 v10 adapter:** raw bytes, m15/XSEP/XPM1 document map,
  unused END byte, `pfp_rows` + range-fragment `m1`/`m5`/`m11`/`m12`/`m13`/`m20`
  emission, `sxi2.rs`/`qlite.rs`. Contains format/query constants and the
  SXI2-required ordered-record/χ emitter, not a second generic ordering core
  once Phase B lands.
- **Token front-end + XSTK2 v2 adapter:** tokenizer/SEP/TERM front-end,
  `xstk2.rs`, wavelet/FM/C/SA/docs members and `token_view.rs` query; 248 B
  span binding and reversed-cyclic orientation remain declared adapter facts.
- **Front-end boundary selectors:** byte unused END selection and token
  tokenizer/SEP/TERM policy are declared inputs; the shared engine has no
  alphabet-size branch, scale threshold, env toggle, fallback or alternate
  ordering path.

## 4. Exact next Phase B gate

Operator decisions required before implementation:

1. **Byte orientation / boundary policy:** accept the reversed-`S` byte adapter
   convention for the existing generic engine, or add an explicit orientation
   parameter to the engine; confirm `BoundaryPolicy::ByteVirtualEnd` (raw bytes,
   one virtual END, no SEP in order, `DocumentTable` context only) is the
   canonical byte instantiation.
2. **SXI2 status:** confirm SXI2 v10 remains a thin declared artifact adapter
   (immutable bytes) while generic ordering machinery is reused, or require the
   SXI2 emitter to consume the generic ordered suffix stream.

Phase B implementation gate (must all pass before any byte product switch):

- **E3 generic ordered-record sink + token parity:** factor
  `flat_expand_and_emit` to a bounded ordered-suffix/LCP record sink;
  `XSTK2` adapter consumes it; token logical pins exact — A3
  `69fb6de615392056ea94d5f33b48fe7191ac21cc1d54043bb308314af02717ca`,
  A10 `9b8e8748d4764f9f4da2812edb9fdc04a6d502fa7aa5082044068f732caef41f`,
  100 MB token `39bf09c44e7afc48490d20867e21dc6fa5eebaf6068aa83f4e418f0641a9dc5f`
  (62,395,272 B container; logical pin as accepted);
  range-size invariance 0/262144/4096; range metadata excluded from logical
  digest; `xsa/tests/token_prefix_limit.py` PASS; no ordering or query change.
- **E5 byte SXI2 adapter consumption:** only after canonical byte order is
  proven on the lab oracle **and** a 100 MB prefix with doc/context parity,
  feed generic ordered records to the unchanged SXI2 emitter; exact byte pins
  must stay exactly 100 MB `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`
  (91,598,584 B), 1 GB
  `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`
  (846,903,896 B), and 10 GB `5f133df3…`; 100 GB `312958d1…` only in its
  separately authorized gate. No byte product wiring before this.
- **Guard / docs:** raw `gates/path_unification_guard.py` class-iii baseline
  stays **370 exact** (all 370 exact W101 baseline matches; 0 new/unmatched),
  new modules class-iii **0**, W104 narrow baseline exception unchanged and
  not broadened; `cargo test --release --locked --bin xsa` has no new failures
  (5 pre-existing failures and 2 ignored unchanged); `xsa/tests/build_pfp_resume.py`
  and `xsa/tests/pfp_byte_chain.py` remain exact.
- **Resource law:** MACHINE_LAW sequential-access/page-touch audit for each
  changed stage; bounded-workspace credits/ledger with no fixed caps, no env
  product switches; byte 100 GB RSS audit remains a separate bounded-memory
  prerequisite.

## 5. Phase A validation evidence

- `cargo build --release --locked --manifest-path xsa/Cargo.toml`: PASS.
- `cargo test --release --locked --manifest-path xsa/Cargo.toml --bin xsa`:
  **221 passed / 5 failed / 2 ignored**. The 5 failures are the pre-existing
  baseline set (`build_pfp::forward::tests::forward_dense_starts_giant_and_end`,
  `chain::tests::{finish_as_gb_parses_and_defaults,skip_fit_check_is_the_flag_and_allow_infeasible_is_a_silent_alias,wit_ram_over_the_memory_cap_is_refused}`,
  `qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2`);
  no new failure. The 5 added unit tests (2 `symbol_pfp` census/driver, 2
  `symbol_boundary` policy/oracle, 1 token legacy-cascade differential) all pass.
- `TMPDIR=/mnt/nvme2n1/erikg/... python3 xsa/tests/pfp_byte_chain.py xsa/target/release/xsa`:
  PASS; byte leaf and recursive fixtures match pre-refactor binary pins
  (leaf `4f19c14c...`, recursive `9bb2dbe2...`), exact
  `PFP_CENSUS`/`PFP_LEAF`/`PFP_LIFT` stream and exact fail-closed P3 refusal
  under `-m 1M`.
- A3 `token-build` (builtin tokenizer, 8 workers): logical
  `69fb6de615392056ea94d5f33b48fe7191ac21cc1d54043bb308314af02717ca`,
  `pfp_levels=5` — exact; container bytes differ from the old-binary container
  only in rebuilt bundle provenance (logical index exact).
- 100 MB direct token `token-build`: `out_bytes=62,395,272`, logical
  `39bf09c44e7afc48490d20867e21dc6fa5eebaf6068aa83f4e418f0641a9dc5f` — exact.
- 100 MB byte `xsa build` (real-v10-map100 inputs, `-j 8`): byte-exact pin
  `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`,
  91,598,584 B — exact.
- `python3 xsa/tests/token_prefix_limit.py xsa/target/release/xsa`: PASS.
- `python3 xsa/tests/build_pfp_resume.py xsa/target/release/xsa`: PASS
  (delimiter resume and recursive journal inner-lift/leaf resume exact).
- `gates/path_unification_guard.py --report` with W101+W104 registers:
  by_class `{i:134, ii:148, iii:370, unregistered:0}`, 652 hits / 195 files;
  class-iii signatures are **370/370 exact** with 0 added and 0 removed vs
  base (the two extra class-ii hits are the relocated `lift_census` decision
  lines inside `build_pfp.rs`); new modules `xsa/src/symbol_pfp.rs` and
  `xsa/src/symbol_boundary.rs` have **zero guard hits / zero class-iii**;
  W104 narrow baseline exception remains scoped/unmodified.
