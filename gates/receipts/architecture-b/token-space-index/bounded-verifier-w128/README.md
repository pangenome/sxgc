# W128 — streaming / bounded independent XSTK2 order verifier + A3/A10 calibration (NO 100GB build)

- **Lane:** W128. **Base SXGC main:** `a909e90d2e1dd64aa9779744336e0c91d6950fc6` (W127 preflight/oracle-plan
  acceptance `emender_review_w127.json`, verifier blocker, W128 lane opening).
  Isolated worktree, one writer; **no push/merge**; **no product source edit**.
  **NO actual 100GB build/container/raw tokenization** was performed; no 100GB
  Tier-2/G4/Pile/serving/scale claim is made. Acceptance is **not** claimed here.
- **Receipt:** this directory (`README.md`, `identity.json`, `checks.json`,
  `metrics.json`, `memory_scratch_wall_ledger.json`, `commands.json`,
  `a3_verifier_streaming.json`, `a3_verifier_w119_reference.json`,
  `a10_verifier_streaming_default_credit24g.json`,
  `a10_verifier_streaming_credit8g.json`, `a10_verifier_accepted_w122_k0.json`,
  `a10_verifier_accepted_w126_gate.json`, `a10_oracle_direct_scan.jsonl`,
  `a10_query_*.jsonl`, `a3_gate/`, `guard_report_raw.json`,
  `guard_evidence.json`, `path_unification.json`, `design_confirmation.json`,
  `tier2_oracle_only.json`, `no_mutation.json`, `no_100gb_output.json`,
  `logs/`, `MANIFEST.sha256`, `MANIFEST.verify.json`).
- **Artifact:** `gates/xstk2_global_verify_streaming_w128.cpp` (new gate-only
  streaming/bounded independent verifier; W119/W122/W126 verifier/receipts
  unchanged).
- **Governing docs:** `TAPE_VISION.md`, `MACHINE_LAW.md`, `ONE_DAY_PLAN.md`,
  `docs/token-space-index-charter.md`, `docs/100gb-preflight-oracle-plan-w127.md`,
  `docs/bounded-100gb-xstk2-design-w123.md` (§9–§11), `docs/one-day-roadmap.md`.

## 1. What was implemented (gate-only)

`gates/xstk2_global_verify_streaming_w128.cpp` verifies the **same**
certificate as the W119/W122/W126 verifier with **no whole-N arrays in RAM**:

- container/header/directory, docs / token_starts / token_counts SHA-256
  streamed in bounded blocks; C table;
- wavelet rank-block / zeros / padding invariants streamed per level;
- inverse 17-level wavelet-matrix decode into an external 3-byte BWT using
  ping-pong scratch files and bounded per-chunk buffers;
- BWT histogram vs C table + external LF construction (global per-symbol rank
  in one sequential pass; variable 3..5 B rows);
- LF single-cycle traversal from the TERM row over an explicit bounded
  user-space block cache (`pread` 4 KiB blocks charged to the credit):
  reconstructs the S[0..n-1] SHA-256, checks every SA sample against the LF
  cycle, checks n-cycle/closure, and streams the rank→position mapping into
  rank-range bucket files plus the reversed sequence Q (3-byte symbols);
- reconstructed S vs the accepted Tier-1 17-bit stream + SEP/doc + TERM in a
  separate reverse-Q streaming pass;
- SA-sample order certificate and full adjacent-rank strict-order/lcp-summary
  certificate on Q through per-thread bounded block caches.

All buffers, block caches, the permutation bitmap and bucket writers are
charged to `--credit-bytes` (default **24 GiB**, inside the <= 32 GiB
verifier stage-credit intent); exceeding it refuses fail-closed with
`W128_VERIFIER_CREDIT_REFUSED`. No data `mmap` is used, so process RSS is
bounded by the charged credit. External scratch lives under `--scratch-dir`
(nvme2, not `/tmp`) and is unlinked on exit. `blockcache-selftest` passes
(1,616,496 checks, widths 1..8, eviction + cross-block boundaries).

## 2. A3 exact calibration

- Fresh unchanged W104 A3 gate into the lane work dir (no historical receipt
  overwritten): `logical_index_sha256 = 69fb6de615392056ea94d5f33b48fe7191ac21cc1d54043bb308314af02717ca`, range invariance
  `whole_corpus_0/262144/4096`, deterministic rebuild, 38/38 frozen Tier-2,
  independent all-N direct suffix-array oracle, 35/35 refusals, no mutation.
- Streaming verifier on the A3 product container: exact certificate equality
  with the W119 reference verifier; SA dump sha
  `b5cb0f356af098d5c5a9e4b8f3ef8e74dd0d30237cc432da22b4c9bd8743f5c4` ==
  W104 independent direct-SA oracle; Q dump exact; sequence sha
  `7424bb34830a3cfe5b20ccc41692ebe9927d0b69b5f5da5d50c01e40b07abd54`; all 835,803
  adjacent pairs ordered (max LCP 1291),
  13,060 SA samples checked, one LF cycle.
- Streaming verifier A3 wall 0.407 s, peak RSS
  44528 kB, scratch peak 11701256 B.

## 3. A10 exact calibration (existing read-only W126 container)

- Container `/mnt/nvme2n1/erikg/w126/a10/out/a10.xstk2` (sha256
  `cf0e8553ae6e18bef78a61a2eb4de5c51baf99c1ef628960f9abcc0884e9f4ee`), accepted read-only A10 Tier-1
  stream/counts, N 2,455,979,819; logical
  `9b8e8748d4764f9f4da2812edb9fdc04a6d502fa7aa5082044068f732caef41f` == W122/W126 pin; one global TERM,
  SEP == docs, no shards.
- Streaming verifier default 24 GiB credit: wall 34:09.02 (elapsed, /usr/bin/time -v;
  2049.0 s internal),
  peak RSS 24950268 kB
  (23.79 GiB) <= 24 GiB credit
  (W119 linear verifier measured 44,753,148 kB = 44.75 GB on A10);
  accounted peak 25,621,829,064 B; scratch peak
  36,839,697,285 B (34.309642 GiB).
- **Exact certificate equality** with the accepted W122
  `verifier_a10_k0.json` (and the W126 gate `verifier_a10.json`) on every
  deterministic field: sequence sha `cf8535cab97c3bab6c6966381e138713220a3e08187591e523b897d99e01f93c`, symbols checked
  2,455,979,818, SA samples
  38,374,685 checked, sample-order pairs
  38,374,684 (total LCP
  134,311,905, max
  26,183), full adjacent pairs
  2,455,979,818 strictly ordered (total LCP
  162,358,422,735, max LCP
  154,802), one LF cycle of
  2,455,979,819 steps, wavelet zeros/ones identical.
- Reduced-credit 8 GiB run: same certificate exactly, wall
  2677.3 s, peak RSS 8244624 kB
  (7.86 GiB) <= 8 GiB credit;
  LF cache misses 239,964,566 vs
  2,398,418 (eviction path validated).

## 4. 100GB projection (projection only — NO 100GB run)

- Process RSS bounded by the 24 GiB charged credit (<= 32 GiB stage-credit
  intent); projected tree RSS ~26 GiB (<= 256 GiB cap) — closes the W127 open
  blocker (W119 linear verifier A10 44.75 GB -> ~458.3 GB projected at 100 GB).
- Scratch projection ~365.97 GiB temporary post-build
  gate scratch on nvme2 (separate from the product build's 256 GB scratch cap;
  nvme2 free 5.1 TB clears it; no product scratch cap relaxation).
- Wall projection ~16.18 h, dominated by the
  single-threaded bounded-RSS LF cycle walk (measured LF miss pread cost
  2014 ns/miss from the 8 GiB credit run); see
  `memory_scratch_wall_ledger.json` for the breakdown and measured basis. The
  streaming verifier is deliberately slower than the W119 in-RAM verifier
  (A10 2049 s vs accepted 457-629 s) in exchange for bounded memory; a larger
  operator-approved verifier credit would reduce the LF-walk miss share.
- No cap relaxation; no 100GB build/container/raw tokenization; actual 100GB
  build still requires verifier acceptance + W127 preflight/oracle acceptance +
  separate operator go-ahead.

## 5. A10 read-only oracle/query + guard/no-mutation

- Direct-scan oracle over the accepted A10 Tier-1 stream: frozen Tier-2
  42/42 + depth 40/40 exact; product next-token/count/branch and read-only
  Tier-1-sidecar query spans exact vs the oracle (0 bad), v1
  schema/accounting/no-TERM/SEP; direct `--op query` re-tokenization
  (~21.2–21.3 min per invocation) was NOT rerun (W122/W126 accepted evidence
  read-only).
- Whole-product guard raw report sha256
  `791623b4d3316224c4fcc6e9b57653479148af02cea189268d34a3d4aac87e9f` == W126/W127 baseline
  `791623b4…`; by_class {'i': 126, 'ii': 146, 'iii': 370, 'unregistered': 0}; raw
  forbidden 370; all
  370 class-iii
  hits exact W101 baseline; unmatched/new token-module class-iii 0;
  **effective_forbidden 0** under the existing narrow W104 operator-approved
  baseline exception; product source diff vs base empty
  (`True`); design confirmation validated
  (`TOKEN_SPACE_INDEX_CONFIRMATION_VALID`) with `index_object_model`,
  `range_invariance`, `global_order_oracle`, `path_unification`,
  `tier2_role=oracle_only`, guard evidence.
- No mutation: read-only snapshot of 33 frozen
  assets unchanged before/after; no ≥1 GiB `.xstk2` in lane dirs; Tier-2
  `oracle_only` unchanged.

## 6. Exact commands / limits

See `commands.json` (commands, caps, limits, loadavg/concurrency) and
`logs/`. Host: 256 CPUs, 1 TB RAM, shared host; loadavg start/end recorded in
`metrics.json`/`identity.json`; all scratch under `/mnt/nvme2n1` (never `/tmp`).
The pre-run A10 streaming verifier commands (`/usr/bin/time -v … --credit-bytes
8589934592 / 25769803776`) are recorded verbatim with their logs/hashes.

**Explicit non-authorization:** no actual 100GB build/container/raw
tokenization was performed; no 100GB Tier-2/G4/Pile/serving/scale claim; no
push/merge. Actual 100GB build still requires verifier acceptance + W127
preflight/oracle acceptance + separate operator go-ahead.
