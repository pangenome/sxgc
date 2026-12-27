# 1 TB Pile-prefix enablement — wave-2 integration receipt

Records integration of wave-2 S3 and S2 work onto main, plus read-only scout memos for
the remaining S3 I/O and verifier blockers.

## Integrated work

- **W2-A S3 external workspace** — main `6023d6c2` (only `xsa/src/symbol_expansion.rs`,
  `xsa/src/bounded.rs`): bounded sharded `pread` caches for Q (128 MiB) and wcap (32 MiB),
  leaf-local 65-symbol window gather with `sym_prev` carry, materialized sequential u64
  `succ`, `POSITION_LEAF_MAX=2,097,152`, explicit `s3_resident_bytes` charge. No whole-file
  Q/wcap mmap in hot paths; no env flag or second algorithm.
- **W2-B S2 parse/lift scaling** — worker `aaa855a3`, main `fd7af76b`
  (`bounded.rs`, `symbol_expansion.rs`, `docstarts.rs`, `build_pfp/columns.rs`,
  `runtime/pfp/lift.cpp`, `runtime/pfp/parse.cpp`): geometry-derived `pfp_lift` workspace
  grant matching the C++ `View`/control base formula (1 TB L2 base 10,178,319,160 B,
  memory 12,325,802,808 B), exact S2 parse/lift charges and width-5/u64 geometry tests,
  earlier release of consumed caches/naming records, and superset-XSEP validation matching
  `StartsIter`.

## Clean-tree validation (binary sha256 `4b343c2d…`)

- `cargo test --release --bin xsa`: **201 passed**, same 5 pre-existing baseline failures,
  2 ignored.
- A3 product gate: mechanical PASS, logical `69fb6de6…`.
- 100 MB token build: 62,395,272 B, logical `39bf09c4…`, wall 12.894 s, peak RSS
  2,921,152 kB, 16 threads, `s4_lf_ms=0.00`, loadavg 121.73/112.11/123.63.
- `token_prefix_limit.py`, `consult_token.py`, `consult_token_summary.py`,
  `pfp_lift.py` (bundle `d5bfd89b…`): PASS.
- Guard: raw 370 class-iii hits all exact pre-existing baseline matches, 0 new token/XSTK2
  module hits, effective_forbidden=0.

## Synthetic 1 TB geometry (no 1 TB run)

- S3 resident charge: **172,077,937,991 B = 160.26 GiB** (< 512 GiB; still > current 32 GiB
  S3 credit, so 1 TB refuses fail-closed).
- 100 GB S3 resident charge: 29,090,809,126 B = 27.09 GiB (fits 32 GiB).
- S2 parse scratch 539,855,521,136 B; S2 stage ledger 1,874,068,831,468 B (over current
  256 GB scratch cap, fail-closed).
- **Open blocker:** Q is 980,457,307,480 B / 239,369,460 4 KiB pages while explicit Q
  cache is 128 MiB; worst-case leaf/distribution random page touch is ~N×4 KiB ≈ 1.004 PB.
  Bounded anonymous memory is necessary but not sufficient for proven 1 TB feasibility
  under a 512 GiB cgroup that counts page cache.

## Scout recommendations (in `scouts/`)

- `scouts/s3-io-redesign.md`: recommended next lane **O1 layer-synchronous p-ordered MSD
  sweep** with route-log radix to packed segment files, removal of `wcap`, and leaf
  refinement fused into the sweep (projected 15–30 TB sequential S3 I/O, 2.5–4.4 TB
  scratch, ~147–155 GiB anon, one product path; high implementation risk).
- `scouts/verifier-design.md`: full W128 at 1 TB projects 3.922 TB scratch and ~6–7+ days
  wall; recommended decision request is an order-lite bounded certificate with independent
  reconstructed-S oracle digest binding (8N=1.961 TB scratch), requiring explicit
  operator/Emender scope approval. No verifier change was implemented.

No 1 TB build, verify, query, or cap-profile change was performed or authorized.
