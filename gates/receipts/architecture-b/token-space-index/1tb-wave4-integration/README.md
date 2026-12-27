# 1 TB Pile-prefix enablement — wave-4 integration receipt

- **W4 B+C** — main `bd69ccb0` (worker `6056776d`, base `0718f83c`): carried sweep-captured
  `sym_prev` for succ-resolved Eof/Emit leaves (zero Q reads in those leaf/succ-only
  paths), single-pass route partition + implicit-root fast path + bulk emit, constrained
  `sym_prev` carry to succ-resolved buckets, and reconciled accounting/profile/docs.
- **Accounting:** S3 ledger `route_phase = 64 + 5N + 8m`; 100 GB ledger
  `246,970,668,773 B` (<= 256 GB), 1 TB reference `2,484,590,573,657 B` (<= 2.8 TB) and
  required free `3,417,063,220,444 B`; 1 TB S3 resident `176,381,236,055 B`
  (164.27 GiB < 256 GiB 1TB credit, still > 32 GiB default credit), 100 GB resident
  `29,539,068,982 B` (< 32 GiB).
- **Validation (binary `e228fcab…`, built at `bd69ccb0`)**: cargo test **210 passed**,
  same 5 pre-existing failures, 2 ignored; A3 exact `69fb6de6…`; 100 MB exact
  `62,395,272 B` / `39bf09c4…` (wall 19.619 s, peak RSS 2,756,148 kB, loadavg 296);
  prefix/consult/pfp_lift PASS; 1 TB runner self-test PASS; guard raw 370 exact baseline
  matches, 0 new token/XSTK2-class iii, effective_forbidden=0.
- **No A10/10 GB build** (host load/wall); no 1 TB build/verify/query.

## Remaining blocker

Normal residual leaves still pre-gather ≤65-symbol Q windows: at 1 TB ~0.95–1.0×N 4 KiB
Q page fetches (~0.9–1.0 PB read volume), plus ~4.5%×N singleton `capture_sym_prev` pages
(~44 TB). Eof/Emit and Eof-run sweeps no longer need random Q for `sym_prev`.

Eliminating the Normal-leaf gather requires a deep MSD sweep to `PREFIX_CUTOFF=64`
(measured 100 MB active mass 5.67N depth-visits; residual 0.29% N at depth 64), but the
current per-parent segment/route-file/heap architecture cannot hold the deep active group
counts (~2.58M at depth 3 on 100 MB → ~10^10–10^11 at 1 TB). A flat p-ordered residue
stream needs dense group-id renumbering (order-preserving composite ids overflow u64 after
~3 depths) via an external sort over ~10^11 keys and a re-derived S3 ledger. That is a
separate high-risk lane requiring review.

Verifier order-lite/cap-profile decision request D1–D6 in
`gates/receipts/architecture-b/token-space-index/1tb-verifier-order-lite/decision_request.json`
remains outstanding; no acceptance or 1 TB authorization is implied.
