# W104 merged-main receipt

- **Merge commit:** `e7039141` (`78fb570a` W104 product XSTK2 branch merged into
  main `13500bd3`; conflicts: none; historical W95/W100/W101/W103 receipts
  unchanged).
- **Acceptance:** Emender W104 review complete: ACCEPT scoped product XSTK2 v2
  + A3 mechanical evidence only; APPROVE merge; effective_forbidden=0 under
  operator-approved narrow baseline exception (approval `1ea28727…`, raw report
  `d7b7bcac…` preserved forbidden=370, effective rerun `5e754e7a…`).
- **Merged-main reruns (this receipt):**
  - `cargo build --release --locked`: rc=0; binary
    `2712be8d13729f50971def0932db582f8c3dc02347a331e098b450e7ee76a650`;
  - `cargo test --release --locked`: 145 passed, 5 pre-existing baseline
    failures, 2 ignored, 0 new failures;
  - `xsa/tests/build_pfp.py`: PASS;
  - byte pins exact: 100 MB `ee8d83b1…` / 91,598,584 B (29.59 s,
    2,927,636 KB RSS); 1 GB `5aa10bac…` / 846,903,896 B (138.26 s,
    26,629,484 KB RSS);
  - fresh guard report on merged main: sha256 `d7b7bcac…` identical to W104
    raw report; by_class i126/ii146/iii370/unregistered0; 370/370 exact W101
    baseline matches; unmatched0; new W104 module class-iii0; effective
    forbidden0 under approved narrow exception.
- **Scope limits:** A3 only; no A10/10 GB/100 GB/Pile/serving/scale
  authorization or run; raw byte-path guard cleanup remains a separate future
  lane if literal raw forbidden=0 is required. Locate cost/no serving claim
  acknowledged.
