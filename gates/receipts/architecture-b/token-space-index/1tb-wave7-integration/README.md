# 1 TB Pile-prefix enablement — wave-7 integration receipt

- **W7-A `1b5f27fd`** (worker `07d062a2`): exact-order parallel dense-id
  `route_sweep` blocks with partitioned route streams preserving exact serial
  order/delta continuity; docs updated. 100 MB wall **37.842 s** (down from
  68.635 s W6 and 116.079 s W5).
- **W7-B `e3668dce`** (worker `5b4cfff5`): 1GB + 10GB ladder exact-build receipt
  `gates/receipts/architecture-b/token-space-index/ladder-w7-1gb-10gb/`.
  1GB logical `bd051d5a…` exact (719.363 s, RSS 4.63 GB); 10GB logical
  `9b8e8748…` exact, out 6,230,545,696 B (8,315.395 s = 2h18m35s, xsa VmHWM
  9.73 GB, tree peak 15.45 GB incl. pfp_lift helper). Scratch monitor reported
  71.07 GB logical peak at 10GB; it sums sparse `st_size`, while live `du` was
  ~20–36 GB (projected ledger 43.0 GB); needs allocated-block monitoring fix.
- **Validation (binary `8cf7fe57…`, clean `e3668dce`)**: cargo test **216 passed**,
  same 5 pre-existing failures, 2 ignored; A3 exact `69fb6de6…`; 100 MB exact
  `62,395,272 B` / `39bf09c4…`; prefix/consult/runner/guard all pass.
- No 100 GB/1 TB build; no fixed caps; verifier D1–D6 remains separate.
