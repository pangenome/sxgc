# W129 — updated 100GB gate/preflight plan incorporating the accepted W128 verifier profile (NO 100GB build)

- **Lane:** W129. **Base SXGC main:** `463d925225f9f67a7ceae1d5a5d08c05456a3fc5` (W128 verifier acceptance
  `emender_review_w128.json` + W129 lane opening). Isolated worktree, one
  writer; **no push/merge**; **no product source edit**.
- **NO actual 100GB build / container / raw tokenization / 100GB verifier run /
  100GB oracle run** was performed. No 100GB Tier-2/G4/Pile/serving/scale claim
  is made. Acceptance is **not** claimed here.
- **Receipt:** this directory (`README.md`, `identity.json`, `checks.json`,
  `metrics.json`, `assets_verified.json`, `free_space_and_placement.json`,
  `asset_snapshot_before.json`, `asset_snapshot_after.json`,
  `product_build_caps_failclosed.json`, `verifier_profile.json`,
  `disk_wall_scratch_projections.json`, `gate_plan.json`,
  `oracle_plan_and_hash_check.json`, `oracle_calibration.json`,
  `oracle_calibration_*.jsonl`, `oracle_calibration_*_meta.json`,
  `oracle_expected_frozen_tier2_*.json`, `one_global_and_invariance.json`,
  `a3_verifier_streaming_live.json`, `design_confirmation.json`,
  `path_unification.json`, `guard_report_raw.json`, `tier2_oracle_only.json`,
  `no_mutation.json`, `no_100gb_output.json`, `evidence/a3_gate/`,
  `evidence/w126_a10_reference.json`, `logs/`, `MANIFEST.sha256`,
  `MANIFEST.verify.json`).
- **Harness:** `gates/token_space_xstk2_w129_preflight.py` (read-only; reuses
  the accepted W127 preflight helpers; no product code edit).
- **Doc:** `docs/100gb-gate-preflight-plan-w129.md`.
- **Governing docs:** `docs/100gb-preflight-oracle-plan-w127.md`,
  `docs/bounded-100gb-xstk2-design-w123.md` (§9–§12),
  `docs/token-space-index-charter.md`, `TAPE_VISION.md`, `MACHINE_LAW.md`,
  `docs/one-day-roadmap.md`.

## 1. Verifier profile recheck (accepted W128, read-only)

`verifier_profile.json`: accepted-receipt hashes re-verified against
`emender_review_w128.json`; source default credit parsed from
`gates/xstk2_global_verify_streaming_w128.cpp`
(sha256 `acfc3666ca2a71a77bf5c5b8d423be676c4da2d51fac241e238715a62784ea9b`) = **25,769,803,776 B (24 GiB)**;
fail-closed refusal `W128_VERIFIER_CREDIT_REFUSED`; no data `mmap` (container
and scratch data read with `pread` through bounded block caches).

| Verifier profile | Cap | 100GB projection | Ratio |
|---|---:|---:|---:|
| Charged credit (default) | <= 32 GiB stage intent | **24 GiB** (25,769,803,776 B) | 0.750x |
| Process RSS (hard) | 32 GiB (34,359,738,368 B) | **24 GiB** | 0.750x |
| Tree RSS (hard) | 256 GiB (274,877,906,944 B) | **26 GiB** | 0.102x |
| Verifier wall | 86,400 s | **58,239.4 s (16.18 h)** | 0.6741x |
| Temporary verifier scratch | 400 GiB (429,496,729,600 B) | **392,957,633,568 B (365.97 GiB)** | 0.9149x |

- Components of the temporary scratch projection: LF 122,799,260,490 B + Q
  73,679,556,294 B + rank-bucket files 196,478,816,784 B =
  392,957,633,568 B (sum verified); headroom
  36,539,096,032 B.
- Verifier scratch is **separate post-build validation scratch** on
  nvme2/nvme1 and is **not** counted against the product build 256 GB scratch
  cap; no cap is relaxed.
- The W127 verifier-memory blocker (linear verifier 100GB projection
  458,273,241,413 B > 256 GiB cap) is **resolved** by the
  bounded 24 GiB charged credit (recorded, no cap raised).
- Measured basis (read-only from the accepted W128 receipt; the 34-minute A10
  verifier run is **not** repeated): A10 default 24 GiB credit peak RSS
  24,950,268 kB (23.79 GiB) <= 24 GiB credit, wall 2,049.0 s; A10 8 GiB credit
  peak RSS 8,246,624 kB (7.86 GiB) with an identical certificate (eviction
  path); W119 linear verifier on the same container 44,753,148 kB.

## 2. Product build ledger recheck (no relaxation)

Source-exact ledger recomputed from `xsa/src/bounded.rs` constants
(source constants verified equal to the accepted caps):
S1 172,176,881,086 B, S2 206,014,382,346 B, **S3 peak 240,618,259,308 B
(0.939915x the 256,000,000,000 B cap, headroom 15,381,740,692 B)**,
S4 209,400,407,197 B, S5 124,605,910,093 B; XSTK2 output projection
62,305,888,788 B (0.7788x the 80 GB cap);
per-stage credits <= 32 GiB (projected tree RSS 34 GiB);
S0 wall model 8 workers 40,868 s /
16 workers 38,510 s, measured
A10 linear 63,823.8 s
(all <= 86,400 s); LF extent
122,799,260,522 B with the
step page-miss risk (>~0.33% model / ~0.18% measured-linear breaches the wall
cap).

## 3. Disk / free-space formulas, placement, cleanup (no `/tmp`)

Statvfs captured 2026-12-22T21:04:25Z; nvme2 avail **5,104,659,054,592 B**
(66.77% used), nvme1 avail **3,062,231,900,160 B**
(80.06% used); `/tmp` (root fs 93.05% used) is
**not permitted** for build or verifier scratch.

| Gate | Formula | Required free |
|---|---|---:|
| Product S0 build gate (`TOKEN_INDEX_FREE_SPACE_REFUSED`) | `ceil((build_scratch 240,618,259,308 + output 62,305,888,788) x 1.10)` | **333,216,562,906 B** |
| Verifier scratch only | `ceil(365.97 GiB x 1.10)` | 432,253,396,925 B |
| Verifier phase (container retained + verifier scratch) | `ceil((62,305,888,788 + 392,957,633,568) x 1.10)` | 500,789,874,592 B |
| Combined pre-run planning bound | `ceil((240,618,259,308 + 62,305,888,788 + 392,957,633,568) x 1.10)` | **765,469,959,831 B** |
| Combined cap upper bound | `ceil((256 GB + 80 GB + 400 GiB) x 1.10)` | 842,046,402,560 B |

nvme2/nvme1 clear the combined planning bound with
4041.18 GiB /
2139.03 GiB headroom. Placement:
build scratch `/mnt/nvme2n1/erikg/xstk2-100gb-gate/scratch-build`, output
`/mnt/nvme2n1/erikg/xstk2-100gb-gate/out`, verifier scratch `/mnt/nvme2n1/erikg/xstk2-100gb-gate/scratch-verify`
(alternate `/mnt/nvme1n1/erikg/xstk2-100gb-gate/...`); verifier scratch starts as a fresh empty
directory and is unlinked on exit; build scratch is removed after the
post-build checks; statvfs is rechecked before the verify phase and after
cleanup.

## 4. Separate build / verify / oracle order and caps

`gate_plan.json` holds the exact commands, order, caps, fail-closed thresholds,
abort rules and the post-run checklist. Build **first**, then the read-only
verify on the produced XSTK2, then the pre-registered 122-pattern oracle and the
query/refusal checks:

```sh
# 1. BUILD (direct mode-2, builtin tokenizer, one global order)
/usr/bin/time -v xsa/target/release/xsa token-build
  --input-mode builtin-tokenizer
  --tokenizer /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json
  --tokenizer-config /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json
  --corpus /mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt
  --docs-map /mnt/nvme2n1/erikg/pilemap100
  -o /mnt/nvme2n1/erikg/xstk2-100gb-gate/out/pile-head100.xstk2
  -T /mnt/nvme2n1/erikg/xstk2-100gb-gate/scratch-build
  -j 16 --exec-range-ranks 0
# 2. VERIFY (read-only streaming/bounded independent order verifier, default 24 GiB credit)
/usr/bin/time -v <gate-bin>/xstk2_global_verify_streaming_w128 verify
  /mnt/nvme2n1/erikg/xstk2-100gb-gate/out/pile-head100.xstk2
  -  # unused with --skip-tier1-compare (no 100GB Tier-1 17-bit stream exists)
  /mnt/nvme2n1/erikg/xstk2-100gb-gate/out/container_token_counts.u32
  16119767 24543732330
  --threads 32 --order full --sample-order all --skip-tier1-compare
  --credit-bytes 25769803776
  --scratch-dir /mnt/nvme2n1/erikg/xstk2-100gb-gate/scratch-verify
  --json-out /mnt/nvme2n1/erikg/xstk2-100gb-gate/out/verifier_100gb.json
# 3. ORACLE (pre-registered 122 patterns, canonical ad58040e..., ids d3139b30...)
/mnt/nvme2n1/erikg/emend/phase4/tpilot/venv/bin/python gates/token_space_stream_oracle_w123.py
  --corpus /mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt
  --docs-map /mnt/nvme2n1/erikg/pilemap100
  --tokenizer /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json
  --tokenizer-config /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json
  --patterns gates/receipts/architecture-b/token-space-index/100gb-preflight-oracle-plan-w127/predeclared_100gb_patterns.ids
  --out /mnt/nvme2n1/erikg/xstk2-100gb-gate/out/oracle_100gb.jsonl
  --meta-out /mnt/nvme2n1/erikg/xstk2-100gb-gate/out/oracle_100gb_meta.json
  --workers 96 --chunks 384 --hash-raw
```

- **Tier-1 comparison at 100GB:** the product is sidecar-free and no 100GB
  Tier-1 17-bit stream or Tier-1 counts file exists (and none is authorized),
  so the verify phase runs with `--skip-tier1-compare`; the per-doc u32 counts
  array is derived read-only from the container's own `token_counts` member and
  the independent token-stream equality comes from the oracle's
  `token_id_stream_sha256` / `token_counts_sha256` vs the product manifest plus
  the verifier's reconstructed-S digest vs the container sequence digest
  (`gate_plan.json:verify_phase.tier1_compare_policy`).
- **PID-only kill:** only the launched process group by its explicit PID
  (`kill -TERM/-KILL <pid>` or `os.killpg(<pgid>, SIGKILL)`); **no `pkill`,
  `pgrep`, `killall` or pattern kills**; the product never signals.
- **Wall:** build <= 86,400 s (model 38,510 s @16 workers / measured linear
  63,823.8 s) and verify <= 86,400 s (58,239.4 s projected) are
  **independent** per-phase caps; end-to-end **26.87 h
  (model) / 33.91 h (measured-linear)** — no
  combined 24 h one-day claim.
- **Loadavg/concurrency:** `/proc/loadavg` at start/end of each phase, every
  2 s monitor sample, peak load1, `MemAvailable`/`Dirty`/`Writeback`, `df -B1`,
  nproc, build `-j 16`, verifier `--threads 32`, oracle `--workers 96
  --chunks 384`, page faults from GNU `time -v`.

## 5. 122-pattern oracle plan/hash and read-only calibration

`oracle_plan_and_hash_check.json`: the pre-registered set is **not**
regenerated; the accepted W123/W127 ids file is verified read-only —
ids sha256 **`d3139b305cc16700484cdbefb9405ff756512e2150bd3b505a2045d59a276acd`** (`d3139b30...`),
canonical pattern-list sha256 **`ad58040ead0fd89ad9bc310e6cfd019aa1f9254217e493aa39e3ce384b127a5c`**
(`ad58040e...`), 122 unique patterns (depth
1..16), ids text recreated from the
W127 receipt records is byte-identical and the file is byte-identical to the
W123 receipt.

Read-only calibration re-run in W129 (oracle **not** run on the 100GB raw):

| Corpus | Patterns exact | tokens | stream sha (17-bit) | wall | workers |
|---|---:|---:|---|---:|---:|
| A3 (2,209 docs, 3,956,451 B) | **122/122** | 833,594 | `90aa05fe59104a73...` == accepted A3 Tier-1 | 1.155 s | 8 |
| A10 (1,606,585 docs, 10,000,000,000 B) | **122/122** | 2,454,373,233 | `81c17b4a8c1496ae...` == accepted A10 Tier-1; counts `5c8c4f4bdeca008d...` | 135.298 s | 96 |

Outputs are byte-identical to the accepted W127 calibration
(a3=True,
a10=True). Future 100GB oracle
command/resources/timeout/acceptance/abort are in `gate_plan.json:oracle_phase`
(96 workers, 384 chunks, `--hash-raw`, timeout 14,400 s, ~1,700 s projected).

## 6. One global TERM/SEP/no-shards/range invariance/refusals/no-mutation/guard

- **Fresh bounded A3 product gate** (unchanged W104 gate,
  xsa binary sha256 `aaba8b239664249166812bd53567b4d9d1c702e5865c57c3bd97431e45b77be6`, wall
  43.033 s): logical
  `69fb6de615392056ea94d5f33b48fe7191ac21cc1d54043bb308314af02717ca`; range
  invariance `whole_corpus_0/262144/4096` (logical digest, logical members,
  normalized JSONL identical); independent all-N direct oracle; deterministic
  rebuild; frozen Tier-2 38/38; 35/
  35 refusals; no mutation.
- **Live W128 streaming verifier re-calibration on A3** (`a3_verifier_streaming_live.json`):
  default credit 25769803776 B
  (24 GiB), certificate **exact-equal** to the accepted W128 A3 certificate
  (sequence `7424bb34830a3cfe...`,
  835,803 adjacent pairs
  strictly ordered, 13,060
  SA samples, one LF cycle, accounted peak
  33,720,320 B <= credit,
  scratch peak 11,701,256 B,
  wall 0.586962 s).
  Fail-closed credit checks: below-floor credit refused
  (True), and an
  intentionally undersized credit refused with the named code
  `W128_VERIFIER_CREDIT_REFUSED`
  (True).
- **Accepted W122/W126 A10 reference verified read-only**
  (`evidence/w126_a10_reference.json`): logical `9b8e8748...`, N
  2,455,979,819, one global TERM, SEP == doc_count, no semantic shards, no 2^30
  index boundary, range invariance 0/1048576/16777216, 42/42 refusals, independent order
  certificate ok; no A10 rebuild.
- **Guard effective0** (`path_unification.json`, `guard_report_raw.json`): raw
  report sha256 `791623b4d3316224c4fcc6e9b57653479148af02cea189268d34a3d4aac87e9f` == W126/W127/W128
  baseline `791623b4...`; by_class `{'i': 126, 'ii': 146, 'iii': 370, 'unregistered': 0}`; raw
  forbidden 370; all
  370 class-iii hits exact W101 baseline
  matches; unmatched 0; new token/XSTK2 module
  class-iii 0;
  **effective_forbidden 0** under the
  existing narrow W104 operator-approved baseline exception; no new waiver;
  gate-code static scan clean; product source unchanged
  (`git diff 463d9252 -- xsa` empty); `design_confirmation.json`
  validated `TOKEN_SPACE_INDEX_CONFIRMATION_VALID` with the required review
  metadata `index_object_model`, `range_invariance`, `global_order_oracle`,
  `path_unification`, `tier2_role=oracle_only`, guard evidence.
- **No mutation / no 100GB output:** before/after snapshots identical
  (66 hashed + 
  17 stat-only frozen paths, 5 historical
  receipt dirs); no `.xstk2` >= 1 GB anywhere under the touched roots; Tier-2
  `oracle_only` unchanged.

## 7. Reproduce

```sh
python3 gates/token_space_xstk2_w129_preflight.py \
  --work-dir /mnt/nvme2n1/erikg/w129-preflight/work --workers-a10 96 --workers-a3 8
```

Read-only; runs the canonical raw/map/tokenizer/frozen-asset verification, the
W128 verifier-profile recheck, the projection/disk/wall/scratch recheck, the
A3/A10 streaming-oracle calibration, the fresh bounded A3 product gate, the
live A3 streaming-verifier re-calibration plus the two fail-closed credit
checks, and the guard/design-confirmation validation, then writes the receipt
and `MANIFEST.sha256`/`MANIFEST.verify.json`. No 100GB build, no 100GB
container, no 100GB raw tokenization, no Tier-1/Tier-2/raw/map/tokenizer/
historical-receipt mutation.

## 8. Honest limits and explicit non-authorization

- All 100GB build **and** verifier numbers are projections from the canonical
  map + the accepted W122/W126 A10 build calibration and the W128 A10 verifier
  calibration; no 100GB tokenization/build/verifier/oracle run exists.
- The 34-minute A10 streaming-verifier run is not repeated in W129 (read-only
  recheck of the accepted receipt instead); the live verifier evidence in W129
  is the A3 re-calibration plus the two fail-closed credit checks.
- Verifier wall (~16.18 h) dominates the end-to-end gate (~27-34 h); the
  single-threaded bounded-RSS LF cycle walk is the driver and the streaming
  verifier is deliberately slower than the W119 in-RAM verifier.
- S3 build scratch headroom 15.38 GB; A10 build scratch headroom 3.69 GB;
  shared-host wall/occupancy confounds must be re-measured at 100 GB.
- **Explicit non-authorization:** the actual 100GB token build is **NOT
  authorized and NOT launched** in W129; no 100GB XSTK2 container exists; the
  streaming verifier and the streaming oracle were **not** run on 100GB. The
  actual 100GB build requires acceptance of this updated gate/preflight plan
  **plus a separate recorded operator go-ahead**. No 100GB
  acceptance/readiness-to-run, Tier-2/G4, Pile, serving or scale claim is made.
