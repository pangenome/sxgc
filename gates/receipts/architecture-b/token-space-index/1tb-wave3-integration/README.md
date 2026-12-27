# 1 TB Pile-prefix enablement — wave-3 integration receipt

Wave-3 integrates three independent lanes onto `abdd16df`:

- **W3-A S3 p-ordered MSD sweep** — main `1af5c73a` (worker `940a4624`):
  removes the `wcap` extent (win_len via monotone `OccCursor`), adds sequential
  `QCursor`, heap-merges active p-sorted runs in one globally ascending-p sweep per
  layer, writes per-parent route logs, stably partitions them into packed child
  segments (bounded inodes), and preserves exact BWT/SA/digest output. **Core O1 is
  wired, but fused deeper leaf refinement/streaming emit is not implemented**; Normal
  residual leaves still pre-gather 65-symbol windows and the ~N-page random-touch risk
  remains at 1 TB.
- **W3-B cap profile + cgroup runner** — main `129307ff` (worker `febb34b3`):
  explicit `--cap-profile xstk2-1tb-v1` (default `xstk2-default-v1` unchanged),
  `gates/xstk2_1tb_cgroup_runner.py` plan/self-test/run helper with 512 GiB
  `memory.max`, 480 GiB `memory.high`, zero swap, `oom.group=1`, RLIMIT backstops,
  path/free-space refusals and cgroup telemetry. `run` was not executed.
- **W3-C verifier option** — main `14ded4b4` (worker `bc8f4ecf`, gate-only):
  `--cycle-check orbit` O(1) single-cycle check, reconstructed-S oracle digest binding
  with SEP/TERM tiling, `--certificate-scope order-lite` (full remains default),
  preflight receipt and decision request D1–D6 in
  `gates/receipts/architecture-b/token-space-index/1tb-verifier-order-lite/`.
  No operator/Emender acceptance is claimed.
- **Reconciliation `d4153e23`** — updates the 1 TB profile ledger/runner/docs for the
  wcap removal: S3 ledger `2,421,190,229,657 B`, required free
  `3,347,322,842,044 B` (still ≤ 2.8 TB ledger and 4.8 TB free assumptions).

## Clean-tree validation (binary sha256 `e40578e8…`, built at `d4153e23`)

- `cargo test --release --bin xsa`: **207 passed**, same 5 pre-existing baseline
  failures, 2 ignored.
- A3 product gate: mechanical PASS, logical `69fb6de6…`.
- 100 MB token build: 62,395,272 B, logical `39bf09c4…`, `s4_lf_ms=0.00`;
  wall 22.011 s at loadavg 331.85 (earlier run 20.857 s at loadavg 131.86; wave-2
  baseline 12.894 s at loadavg 121.73 — O1 route sweep overhead is honest and must be
  measured on the 1 GB/10 GB/100 GB ladder).
- Prefix, consult, consult-summary, `pfp_lift.py`, order-lite verifier tests: PASS.
- 1 TB cgroup runner `--mode plan` ADMITTED and `--mode self-test` PASS (no `run`).
- Guard raw 370 class-iii hits all exact baseline matches, 0 new token/XSTK2 module
  hits, `effective_forbidden=0`.

## Remaining blockers before any 1 TB run

1. **S3 leaf random gather:** fused deep-symbol refinement / streaming sorted leaf
   emit (carrying `sym_prev` through route records) is still required for proven 512 GiB
   page-cache feasibility.
2. **Cap profile values:** `xstk2-1tb-v1` is admission-only; wall 432,000 s and
   tree RSS 512 GiB require operator review/calibration after a 100→300 GB rehearsal.
3. **Verifier decision:** D1–D6 require operator/Emender decision; order-lite retains
   wavelet/C invariants, external BWT decode, LF orbit, reconstructed-S oracle digest,
   all SA samples and sample-order certificate, but drops full all-(N−1) order/LCP
   and relies on the single-cycle-LF theorem; full W128 needs 3.922 TB scratch and is
   ~6–7+ days.
4. **No 1 TB build/verify/query authorized or launched.**

