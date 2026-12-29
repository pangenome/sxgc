# XSTK3 product A3 gate receipt (supersedes W104 as current token gate)

- **Gate script:** `gates/token_space_xstk3_product.py`
- **Base main:** `5dc0a45d` (`receipt: XSTK3 product switch`)
- **Gate formatter register:** `format_rules_register_xstk3.json` (literal XSTK3
  refusal adapters + historical tokenizer fixture key classifier; W101 register
  remains the baseline rule register).
- **Scope:** A3 product gate only; no A10/10 GB/100 GB/1 TB/Pile/serving/scale
  run, no historical receipt mutation, no push/merge.

## Fresh A3 XSTK3 pins

- **Logical index digest:** `48ae06cbe8a5886e28e50bc0876d741012e691c593c0ed499cfc977890e3399b`
  (exact across k0, k0 deterministic rebuild, and `--exec-range-ranks 4096`).
- **Logical members (reproducible):**
  - docs XSTD3 (2): `6583fe047915122069e2092f67ab7bfaed5e81ae8e08255c24e38b07b1e08efb`
  - C XGTC3 (32): `bafa6c806ce40e62885a5aa8721a17baa78d4c55de355a150429fb47cf3b74ae`
  - wavelet XGWV3 (33): `88058ed6807b7872bc456d13635a2af0a89026f2a43b25ac05629a0c4a1e3690`
  - SA XGSA3 (34): `ed516f45b25083166513d41efd89630d1d498d19c20dbc1730a35a6ba9721732`
- **Exact build container shas (this gate binary; container bytes include binary
  provenance, so logical pins/members are the reproducible acceptance targets):**
  - k0: `de27f93a5ccb2c3f6af9d325621616d00fa3c9af79dc879249434071ecddad41`
    (`2,945,104 B`, 2,209 docs / 833,594 tokens / 833,595 symbols)
  - k0 rebuild: identical to k0 (byte-identical)
  - k4096: `e209f8184b1cf709dc326a5576b2bdf08d2b85fe5c02ef637b549c3eeb6f34a3`
    (`2,963,496 B`, 204 execution ranges; excluded from logical identity)
- **Product binary validated:** `6ecf48872fc5bb4d1bd8f400b366826816c5c1eb81877bbb218783140b6b2de9`
  (`85,282,120 B`).

## Verified

- XSTK3 560 B header / 72 B directory & footer / fixed constants / member codecs
  and extents; required members 1, 2, 32, 33, 34; no `token_starts` member 3 (or
  legacy shard ids); `XSTD3` docs DocumentTable tiling and `token_counts_sha256`;
  `XSTK3-LOGICAL-V3` digest recomputation.
- END code 0 frequency 1 C table (`sigma=100279`, 100,280 entries, content sum
  833,594), wavelet/SA headers, range-dir global base/carry only.
- Old `XSTK2` magic refused by name `TOKEN_INDEX_SUPERSEDED_XSTK2_REFUSED`;
  retired TERM/SEP pattern refusal; candidate-row exact-budget refusal.
- A3 next-token/count/branch/query semantic parity for all 38 frozen/direct
  patterns vs an independent document-order content oracle (cross-checked
  against frozen Tier-2 report, canonical vectors, framing probe) and k0/k4096
  normalized answer invariance. Old XSTK2 A3 container content-identity bridge
  (`c236d123…`, logical `69fb6de6…`) matches on raw/seps/token-stream/token-count/
  tokenizer hashes.
- Consult batch v5 smoke and XTQC1 online smoke (HELLO public ids, stored
  separator/terminator counts zero, QUERY/EXTEND/BRANCH/LOCATE/COUNT_PTR parity;
  virtual SEP=100278 branch, retired TERM=100279 never emitted).
- Honest candidate-row cost fields: 38 patterns -> candidate rows 7,277 vs
  semantic support 5,284; next-token token_lf_steps_sum 458,823 /
  document_table_touches_sum 7,277; query token_lf_steps_sum 917,646 /
  document_table_touches_sum 14,554 (candidate-row proportional, no sampling).
- Guard class-iii baseline evidence: scanned 195 / hits 652 /
  `{i:134, ii:148, iii:370, unregistered:0}`; class-iii key digest
  `f53c4a4e797525c9c6335e791c53d518ba93763c38874cf900119bc84f582250` exact
  baseline match; new/unmatched class-iii 0; XSTK3 product modules class-iii 0,
  unregistered 0.
- External validation in this follow-up: `token_prefix_limit.py` PASS on release
  binary; `consult_token.py` and `consult_token_summary.py` PASS on fresh A3
  XSTK3 container; byte 100 MB SXI2 pin exact `ee8d83b1…` (91,598,584 B); cargo
  test release same 5 pre-existing failures (`236 passed / 5 failed / 2 ignored`).

## Files

- `checks.json` — all mechanical checks and evidence.
- `metrics.json` — builds, query costs/journal stats, old-container bridge.
- `identity.json` — binary/asset hashes, command ledger, container shas.
- `guard_evidence.json` — guard baseline/current evidence.

Historical W104/W103/W119+ gate scripts and receipts remain untouched.
