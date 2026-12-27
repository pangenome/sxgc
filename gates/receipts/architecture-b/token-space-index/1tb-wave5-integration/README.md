# 1 TB Pile-prefix enablement — wave-5 integration receipt

Implements the operator-directed plan: **S3-LAYERFLAT**, L1 scratch retirement,
and removal of arbitrary resource caps in favor of physical fit + 512 GiB cgroup control.

## Integrated work
- **`6d65a75a` — resource policy** (worker `dd9d87f1`): removed fixed output/
  scratch/stage-RSS/tree-RSS/wall admission caps; retired `--cap-profile`
  (`TOKEN_INDEX_CAP_PROFILE_RETIRED`); product checks actual `statvfs` free
  space with a 10% safety margin; cgroup-v2 runner enforces `memory.max=512 GiB`,
  `memory.high=480 GiB`, swap=0, `oom.group=1`, RLIMIT backstops, telemetry;
  no fixed wall/scratch/output/RSS kill caps; `run` not executed. Docs:
  `docs/resource-policy.md` (historical `docs/1tb-cap-profile.md` redirects).
- **`76917b99` — S3-LAYERFLAT** (worker `60a62ed1`): flat p-ordered residue
  stream (delta-p varint + dense gid), bounded-fanout partition by dense parent
  id with in-partition radix renumbering, per-layer rank-ordered leaf spools +
  final k-way merge emit, residual depth-64 exact comparator leaves only,
  PFP L1 scratch retired after prelude, hole-punching consumed route frames.
  Replaces the W3/W4 per-parent route/segment/heap engine.
- **`b5122386` — integration reconciliation**: resolved cap/comment conflicts,
  restored `PackedTapeWriter` import, reconciled the flat scratch ledger:
  `max(prelude, Q + (64+10N route) + (64+3.25N leaf spool) + samples + bitmap + docs)`.
  1 TB reference: ledger **4,292,079,883,206 B**, required free **5,405,301,460,948 B**
  (vs nvme2 free 5,512,044,244,992 B at validation), S3 resident **161,324,860,821 B
  (~150.25 GiB)**; 100 GB ledger **430,055,328,251 B**.

## Validation (binary `84936a16…`, clean HEAD `b5122386`)
- `cargo test --release --bin xsa`: **213 passed**, same 5 pre-existing baseline
  failures, 2 ignored.
- A3 mechanical PASS, logical `69fb6de6…`; 100 MB token build exact
  `62,395,272 B` / logical `39bf09c4…`, wall **116.079 s**, peak RSS 2,338,372 kB,
  loadavg 150.74/153.12/141.58, `s4_lf_ms=0.00`.
- `token_prefix_limit.py`, consult/consult-summary, `pfp_lift.py`, runner
  `--mode plan` ADMITTED and `--mode self-test` PASS.
- Guard raw 370 class-iii hits all exact baseline matches, 0 new token/XSTK2
  module hits, effective_forbidden=0.

## Risks / remaining work
- **Wall:** 100 MB expansion now ~107–112 s (≈116–121 s total) versus ~19 s for
  the previous path because partition fanout is processed sequentially; linear
  1 TB projection is ~280 h. Operator removed wall refusal, but partition
  parallelization and 1→10→100 GB ladder calibration are required before a
  1 TB launch.
- **Disk:** 1 TB conservative projection clears current nvme2 free by only
  ~107 GB; actual flat scratch range is projected 4.2–4.7 TB and must be
  measured on the ladder.
- Residual depth-64 comparator leaves are ~0.29% N (~7.1e8 positions at 1 TB,
  ~2.9 TB worst-case random page reads); ordinary Normal leaf gather is gone.
- No 1 TB build/verify/query authorized or run; verifier decision D1–D6 remains
  separate; historical receipts unchanged.
