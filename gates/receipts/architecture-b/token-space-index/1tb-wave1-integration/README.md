# 1 TB Pile-prefix enablement — wave-1 integration receipt

This receipt records integration and validation of the three wave-1 worker commits onto
main, plus a follow-up that keeps legacy exact-build manifests byte-stable.

## Integrated work

- **L1 (validation/LF replacement)** — worker `88ffa590`, main `98bc193c`:
  build-time LF extent/self-check removed from the default product path; S4 now verifies
  the streamed decoded BWT with a bounded SHA-256 pass against S3's `bwt_sha256`, plus
  C-table/TERM/SEP checks. `s4_lf_ms=0.00` on the 100 MB build.
- **L2 (prefix/no-copy `--limit-bytes`)** — worker `a42762c6`, main `64d1517b`:
  `xsa token-build --limit-bytes N` indexes `[0,N)` over a covering or exact docs map with
  prefix-only raw SHA-256, limited `DirectDocsMap`, prefix-aware `DirectSpanMapper`, and
  prefix direct-binding fields. Tier-1 validation refuses extent mismatch by name.
- **L3 (S3 u64 widening)** — worker `14f45a4a`, main `abf2ab4b`:
  occurrence/word index widened to u64 (u32 m/k refusal removed), k-sized census
  transients dropped/right-charged, S3 ledger updated. Conflict with L1 in `bounded.rs`
  tests resolved by retaining both tests.
- **Follow-up `eb68ea35`**: new prefix direct-binding fields (`file_bytes`, `prefix_bytes`,
  `map_doc_count`, `map_corpus_bytes`, `text_len`) appear only when `--limit-bytes` is
  used, so legacy exact builds retain their original manifest shape and 100 MB output
  byte length (62,395,272 B).

## Clean-tree validation (binary sha256 `4035bffa…`)

- A3 product gate: mechanical pass, logical index `69fb6de6…`.
- 100 MB token build: 62,395,272 B, logical `39bf09c4…`, wall 12.840 s, peak RSS
  2,333,944 kB, 16 threads, loadavg 179.30/261.98/290.03, `s4_lf_ms=0.00`.
- `xsa/tests/token_prefix_limit.py`, `consult_token.py`, `consult_token_summary.py`: PASS.
- `cargo test --release --bin xsa`: 192 passed, 5 pre-existing baseline failures, 2 ignored.
- Guard: raw 370 class-iii hits all exact pre-existing baseline matches (same narrow W104
  exception), 0 new in token/XSTK2 modules, effective_forbidden=0.

## Open work

Wave 2 remains: S3 leaf `sym_prev` carry and bounded Q/wcap/inv caches/leaf tuning; S2
parse/lift cap/charge fixes; versioned 1 TB cap profile with cgroup `memory.max`/no-swap
enforcement; verifier decision; scale-ladder regression gates. No 1 TB run is authorized.
