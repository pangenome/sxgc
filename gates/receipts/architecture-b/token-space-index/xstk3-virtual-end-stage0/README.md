# XSTK3 virtual-END token boundary — stage 0 receipt

Operator approved replacing inserted token SEP/TERM with the byte-style
virtual-END + `DocumentTable` boundary model and rebuilding all token tables;
byte SXI2 identity pins remain absolute.

## Landed

- **Core additive virtual-END policy** (`c6b541b5`, worker `1300a153`):
  `BoundaryPolicy::TokenVirtualEnd`, `TOKEN_VIRTUAL_END_ALPHABET` (`END=0`,
  public token `t -> t+1`, `sigma=100279`, `content_min=1`, `word_bits=17`),
  `token_virtual_end_tape` / spool constructor, `DocumentTable` token
  virtual-END coordinates (empty docs and all-empty `[END]` allowed),
  `classify_token_virtual_end_branch`, policy-aware validation/BWT/C/wavelet/SA
  boundary assertions; generic PFP/S3/S4 algorithms unchanged. Orientation is
  `S=T_codes++[END]` -> `Q=reverse(T_codes)++[END]`, preserving next-token BWT
  semantics. No product switch in this stage.
- **Normative XSTK3 spec** (`971abb50`, worker `63d84340`):
  `docs/xstk3-token-virtual-end-format.md` defines tape encoding, orientation
  rationale, DocumentTable/NO-CROSS, query parity semantics with virtual SEP
  branch and retired TERM, XSTK3 container/header/member/logical-digest/refusal
  changes (old XSTK2 refused), invariants, adversarial matrix, pin disposition
  (byte pins absolute; old token pins retired/regenerated), staged plan.

## Validation

- `cargo test --release --locked --manifest-path xsa/Cargo.toml --bin xsa`:
  **230 passed / 5 pre-existing failures / 2 ignored**, 0 new failures
  (includes 6 new virtual-END oracle/adversarial/spool/empty tests).
- A3 old token path still exact `69fb6de6…` (no product switch).
- Byte 100 MB pin re-verified exact `ee8d83b1…`, 91,598,584 B.
- Guard: `i=134, ii=148, iii=370, unregistered=0`; no new class-iii; new
  boundary code zero hits.
- `pfp_byte_chain.py` PASS; `git diff --check` clean.

## Open / next

- Product switch remains: `token_build.rs` virtual tape + XSTK3 writer, new
  XSTK3 reader/query with DocumentTable interval filtering, token_view and
  consult adapter updates, pin regeneration, tests/gates/docs cleanup.
- Exact query filtering cost is the main measured risk: boundary validity
  depends on occurrence position + depth, so exact next-symbol answers require
  interval-row validation against `DocumentTable` (or a future auxiliary).
- No 100 GB/1 TB/Pile run in this stage.
