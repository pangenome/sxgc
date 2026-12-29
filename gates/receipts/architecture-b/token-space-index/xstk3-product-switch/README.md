# XSTK3 product switch receipt

- **Worker commit:** `afd64d95` (merged `5e9c3861` by cherry-pick), base
  `fa2d21f7`. Changed: `xsa/src/xstk3.rs` (renamed from `xstk2.rs`),
  `token_build.rs`, `token_view.rs`, `consult_token.rs`, `main.rs`,
  `consult.inc.rs`, `token_tokenizer.rs`, `symbol_expansion.rs`.
- **Token path now XSTK3:** no stored SEP/TERM; virtual END + DocumentTable;
  internal `END=0`, content `t->t+1`, `sigma=100279`, `word_bits=17`; orientation
  `S=T_codes++[END]` -> `Q=reverse(T_codes)++[END]`; XSTD3 docs member, no
  `token_starts`; XGWV3/XGSA3/XGTC3; logical tag `XSTK3-LOGICAL-V3`; old XSTK2
  refused by name; query validation against DocumentTable with virtual SEP=100278
  branch and retired TERM=100279, mandatory pointer depth.

## Validation on merged main (binary `e150e852…`)

- `cargo test --release --locked --manifest-path xsa/Cargo.toml --bin xsa`
  (worker commit): **236 passed / 5 pre-existing failures / 2 ignored**, no new
  failures; `xstk3::tests` 8/8.
- A3 fresh build: logical
  `48ae06cbe8a5886e28e50bc0876d741012e691c593c0ed499cfc977890e3399b`, container
  `04d6f7d8…`, 2,945,104 B, 2,209 docs / 833,594 tokens / 833,595 symbols,
  `virtual_end_count=1 stored_separators=0 stored_terminators=0`.
- 100 MB fresh build (`-j16`, loadavg ~52): out 62,090,824 B, logical
  `06529f021f3ae45954a2172c463c51d1a8119a9b52fa0c66ae3d9170021c82e6`, wall
  34.558 s, tree RSS 2.36 GB, scratch alloc 384 MB / logical 429 MB, 6,124 files.
- Byte 100 MB SXI2 re-verified exact `ee8d83b1…`, 91,598,584 B.
- Semantic parity vs freshly rebuilt old XSTK2 container (worker): A3 token-view
  next-token/count/branch/query 10/10; consult batch v5/v6/exclusions
  byte-identical; online QUERY/EXTEND/BRANCH/LOCATE/SUMMARY/LADDER/COUNT_PTR/
  SCOPED parity; 100 MB next-token/count/branch 4 patterns 0 mismatches.
- `token_id_stream_sha256` / `token_counts_sha256` unchanged vs XSTK2 on same
  content/docs; docs/logical/container pins changed per format.
- Guard: `i=134, ii=148, iii=370, unregistered=0`, no new/unmatched class-iii.
- No 100 GB / 1 TB / Pile run.

## Open

- Repo tests/gates still include XSTK2-specific Python/gate scripts to update
  (next wave): `xsa/tests/token_prefix_limit.py`, consult/token_view scripts,
  `gates/token_space_xstk2_*` gates, docs/receipt pointers.
- Exact query cost is candidate-interval-row proportional (boundary validation);
  reported honestly, exact budgets/doc caps bound where specified.
- XTQC1 HELLO keeps frozen retired-TERM marker slot 100279; stored separator/
  terminator counts derive zero.
