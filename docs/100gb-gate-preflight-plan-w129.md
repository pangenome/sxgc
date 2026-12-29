# W129 — updated 100GB gate/preflight plan incorporating the accepted W128 verifier profile (NO 100GB build)

> **SUPERSEDED (XSTK3 product switch):** `docs/xstk3-token-virtual-end-format.md`
> is the current normative token-space format spec. XSTK3 v3 replaces stored
> SEP/TERM tape symbols with a virtual END + `DocumentTable`, has no
> `token_starts` member, synthesizes virtual SEP `100278` at query time, and
> retires TERM `100279`; old `XSTK2` files/pins are refused/historical only.
> This document is retained read-only as historical XSTK2 evidence; old XSTK2
> logical/container pins are retired and not acceptance targets. Historical
> receipts are byte-unchanged. Current product gate:
> `gates/token_space_xstk3_product.py`.


**Status:** updated bounded **read-only** 100GB gate/preflight plan incorporating
the accepted W128 streaming/bounded independent order verifier profile.
**The actual 100GB token build is NOT authorized and NOT launched.** No 100GB
XSTK2 container exists; the 100GB verifier and the 100GB streaming oracle were
**not** run; no 100GB Tier-2/G4/Pile/serving/scale claim is made. Acceptance is
**not** claimed here. The actual 100GB build still requires acceptance of this
updated gate/preflight plan **plus a separate recorded operator go-ahead**.

- **Lane:** W129. **Base SXGC main:** `463d925225f9f67a7ceae1d5a5d08c05456a3fc5`
  (W128 verifier acceptance `emender_review_w128.json` + W129 lane opening).
  Isolated worktree, one writer; **no push/merge**; **no product source edit**
  (`git diff 463d9252 -- xsa` empty).
- **Receipt:**
  `gates/receipts/architecture-b/token-space-index/100gb-gate-preflight-plan-w129/`
  (`README.md`, `identity.json`, `checks.json`, `metrics.json`,
  `assets_verified.json`, `free_space_and_placement.json`,
  `asset_snapshot_before.json`, `asset_snapshot_after.json`,
  `projections.json`, `product_build_memory_wall_ledger_recomputed.json`,
  `product_build_caps_failclosed.json`, `verifier_profile.json`,
  `disk_wall_scratch_projections.json`, `gate_plan.json`,
  `oracle_plan_and_hash_check.json`, `oracle_calibration.json`,
  `oracle_calibration_a3.jsonl`, `oracle_calibration_a10.jsonl`,
  `oracle_calibration_a3_meta.json`, `oracle_calibration_a10_meta.json`,
  `oracle_expected_frozen_tier2_a3.json`,
  `oracle_expected_frozen_tier2_a10.json`, `a3_verifier_streaming_live.json`,
  `one_global_and_invariance.json`, `design_confirmation.json`,
  `path_unification.json`, `guard_report_raw.json`, `tier2_oracle_only.json`,
  `no_mutation.json`, `no_100gb_output.json`, `evidence/a3_gate/`,
  `evidence/w126_a10_reference.json`, `logs/`, `MANIFEST.sha256` (137 files,
  verified), `MANIFEST.verify.json`).
- **Harness:** `gates/token_space_xstk2_w129_preflight.py` (new read-only
  preflight harness; reuses the accepted W127 preflight helpers; no product
  code edit).
- **Governing docs:** `docs/100gb-preflight-oracle-plan-w127.md`,
  `docs/bounded-100gb-xstk2-design-w123.md` (§9–§12),
  `docs/token-space-index-charter.md`, `TAPE_VISION.md`, `MACHINE_LAW.md`,
  `ONE_DAY_PLAN.md`, `docs/one-day-roadmap.md`.
- **Accepted caps (unchanged, no relaxation):** XSTK2 output
  <= 80,000,000,000 B; build scratch/order+metadata <= 256,000,000,000 B;
  peak build/query RSS <= 256 GiB (274,877,906,944 B); build wall <= 86,400 s;
  per-stage resident credit <= 32 GiB. **Verifier profile (W128, verifier
  scope):** default `--credit-bytes` 24 GiB (25,769,803,776 B, <= 32 GiB stage
  intent), hard process RSS <= 32 GiB, tree RSS <= 256 GiB, verifier wall
  <= 86,400 s, temporary verifier scratch <= 400 GiB (429,496,729,600 B) on
  nvme2/nvme1 — separate post-build validation scratch, **not** counted against
  the product build 256 GB scratch cap.

---

## 1. What W129 adds over W127

W127 accepted the asset/disk/ledger/oracle-plan preflight but recorded **one
open blocker**: the W119/W122/W126 independent order verifier is linear-RSS
(A10 measured 44,753,148 kB; 100GB linear projection 458,273,241,413 B
~458.3 GB > 256 GiB cap). W128 implemented and calibrated a streaming/bounded
verifier (`gates/xstk2_global_verify_streaming_w128.cpp`) with a 24 GiB charged
credit; `emender_review_w128.json` accepted it (verifier scope only) and
required an **updated 100GB gate/preflight plan** incorporating that profile
before any actual 100GB build.

W129 delivers that updated plan (`gate_plan.json` + this doc), rechecks the
build ledger, the verifier profile/projection and the combined disk/wall/scratch
budget, re-verifies the pre-registered 122-pattern oracle hash and re-calibrates
the oracle read-only on A3/A10, and re-verifies one-global/range-invariance/
refusal/no-mutation/guard evidence with a fresh bounded A3 product gate and a
live A3 streaming-verifier re-calibration. **No cap is relaxed and no 100GB run
is performed.**

---

## 2. Verifier profile recheck (`verifier_profile.json`, read-only)

- Accepted W128 receipt hashes re-verified against
  `emender_review_w128.json` (`README.md`, `checks.json`, `MANIFEST.sha256`);
  verifier source `gates/xstk2_global_verify_streaming_w128.cpp` sha256
  `acfc3666ca2a71a77bf5c5b8d423be676c4da2d51fac241e238715a62784ea9b`.
- Source-parsed default credit `u64 credit = 24ULL << 30` =
  **25,769,803,776 B (24 GiB)**; refusal `W128_VERIFIER_CREDIT_REFUSED`
  (Budget::charge); `--credit-bytes` floor 512 MiB; container/scratch data are
  read with `pread` through bounded block caches (the only `mmap` is the
  anonymous block-cache allocation), so process RSS is bounded by the credit.

| Verifier profile | Cap | 100GB projection | Ratio |
|---|---:|---:|---:|
| Charged credit (default) | <= 32 GiB stage intent | **24 GiB** (25,769,803,776 B) | 0.750x |
| Process RSS (hard) | 32 GiB (34,359,738,368 B) | **24 GiB** | 0.750x |
| Tree RSS (hard) | 256 GiB (274,877,906,944 B) | **26 GiB** | 0.102x |
| Verifier wall | 86,400 s | **58,239.4 s (16.18 h)** | 0.6741x |
| Temporary verifier scratch | 400 GiB (429,496,729,600 B) | **392,957,633,568 B (365.97 GiB)** | 0.9149x |

- Scratch components: LF 122,799,260,490 B + Q 73,679,556,294 B + rank-bucket
  files 196,478,816,784 B = **392,957,633,568 B** (component sum verified);
  headroom 36,539,096,032 B. Peak decode phase 147,359,112,588 B (137.24 GiB).
- Wall components: `lf_walk_total_s` 48,900.9 s (base 8,420.5 + misses
  40,480.4), `order_full_plus_sample` 7,521.6 s, `lf_build` 1,051.6 s,
  `tier1_stream_compare` 605.1 s, `wavelet_decode` 155.1 s,
  `wavelet_check` 4.9 s, `docs_tables` 0.1 s (sum = 58,239.4 s). The
  single-threaded bounded-RSS LF cycle walk is the driver (measured 4 KiB
  `pread` miss cost 2,014 ns/miss from the W128 8 GiB credit run).
- Measured basis (read-only from the accepted receipt; the 34-minute A10
  verifier run is **not** repeated in W129): A10 default 24 GiB credit peak RSS
  24,950,268 kB (23.79 GiB) <= 24 GiB credit, wall 2,049.0 s, scratch peak
  36,839,697,285 B, certificate exact-equal to the accepted W122/W126
  certificate (sequence `cf8535ca…`); A10 8 GiB credit peak RSS 8,244,624 kB
  (7.86 GiB) with an identical certificate (eviction path); W119 linear
  verifier on the same container 44,753,148 kB (44.75 GB).
- **W127 verifier-memory blocker resolved** by the 24 GiB bound without raising
  any cap (recorded explicitly).

---

## 3. Product build ledger recheck (`product_build_caps_failclosed.json`)

Source-exact ledger recomputed from `xsa/src/bounded.rs` constants (parsed
constants verified equal to the accepted caps; the W127 finalized ledger is
reproduced exactly — S3, peak, peak stage, output and required-free all equal).

| Stage | Bytes | GB | vs 256 GB cap |
|---|---:|---:|---:|
| S1 | 172,176,881,086 | 172.18 | 0.673x |
| S2 | 206,014,382,346 | 206.01 | 0.805x |
| **S3 (peak)** | **240,618,259,308** | **240.62** | **0.9399x** |
| S4 | 209,400,407,197 | 209.40 | 0.818x |
| S5 | 124,605,910,093 | 124.61 | 0.487x |

- S3 headroom **15,381,740,692 B (15.38 GB)**; S3 is the binding stage.
- N 24,559,852,098 (D 16,119,767; tokens projection 24,543,732,330; product S0
  m/k 794,073,386 / 758,791,513); XSTK2 output projection 62,305,888,788 B
  (0.7788x the 80 GB cap, 17.69 GB headroom); per-stage credits <= 32 GiB
  (projected tree RSS 34 GiB); product S0 free-space gate
  `ceil((240,618,259,308 + 62,305,888,788) x 1.10) = 333,216,562,906 B`
  (`TOKEN_INDEX_FREE_SPACE_REFUSED`) — identical to W127.
- Wall: S0 model 8 workers 40,868 s / 16 workers 38,510 s; measured A10 linear
  (W126 6,382.369 s @16 threads) 100GB projection **63,823.8 s** (0.7387x cap).
- LF extent 122,799,260,522 B (29,980,289 4 KiB pages) charged in the S4 ledger;
  cold first-touch 17,988 s, 1 % step misses 147,359 s, worst case 14,735,911 s;
  max step page-miss fraction for the cap ~0.33 % (model) / ~0.18 %
  (measured-linear).

---

## 4. Disk / free-space / scratch / cleanup (`free_space_and_placement.json`, `disk_wall_scratch_projections.json`)

Statvfs captured `2026-12-22T21:04:25Z`: nvme2 avail **5,104,659,054,592 B**
(66.77 % used), nvme1 avail **3,062,231,900,160 B** (80.06 % used), `/tmp`
(root fs 93.05 % used, avail 1,059,204,882,432 B) **not permitted** for build
scratch, output or verifier scratch.

| Gate | Formula | Required free |
|---|---|---:|
| Product S0 build gate (`TOKEN_INDEX_FREE_SPACE_REFUSED`) | `ceil((build_scratch 240,618,259,308 + output 62,305,888,788) x 1.10)` | **333,216,562,906 B** |
| Verifier scratch only (gate harness, fail-closed) | `ceil(392,957,633,568 x 1.10)` | 432,253,396,925 B |
| Verifier phase total (container retained + verifier scratch) | `ceil((62,305,888,788 + 392,957,633,568) x 1.10)` | 500,789,874,592 B |
| **Combined pre-run planning bound** | `ceil((240,618,259,308 + 62,305,888,788 + 392,957,633,568) x 1.10)` | **765,469,959,831 B** |
| Combined cap upper bound | `ceil((256 GB + 80 GB + 400 GiB) x 1.10)` | 842,046,402,560 B |

- Headroom vs the combined planning bound: nvme2 **4,041.18 GiB**, nvme1
  **2,139.03 GiB**; both clear the combined cap upper bound as well.
- Placement (supersedes the W127 `w127-100gb` dirs): build scratch
  `/mnt/nvme2n1/erikg/xstk2-100gb-gate/scratch-build`, output
  `/mnt/nvme2n1/erikg/xstk2-100gb-gate/out`, verifier scratch
  `/mnt/nvme2n1/erikg/xstk2-100gb-gate/scratch-verify`; alternate root
  `/mnt/nvme1n1/erikg/xstk2-100gb-gate/...`; never `/tmp`.
- Cleanup order: (1) after the build exits 0 and the output size/sha256 and
  post-build invariants are recorded, remove the build scratch directory by its
  explicit path; (2) before verify, re-check statvfs and start from a fresh empty
  verifier scratch directory; (3) the verifier unlinks its own extents on exit —
  assert the directory is empty, then re-check statvfs; (4) keep the container
  until the oracle/query/refusal checks finish (removal is an operator
  decision); (5) never touch Tier-1/Tier-2/raw/map/tokenizer, never create or
  remove `/tmp` scratch.
- The verifier scratch (<= 400 GiB) is **separate post-build validation scratch**
  and is **not** counted against the product build 256 GB scratch cap; no cap
  relaxed.

---

## 5. Separate build / verify / oracle order (`gate_plan.json`)

Phase order (build **first**, then read-only verify on the produced XSTK2, then
the oracle and query/refusal checks):

0. preflight — asset hashes, oracle pre-registration hash, guard effective0,
   statvfs gates, loadavg/MemAvailable/df recorded;
1. **BUILD phase** — exact product build command, monitored by
   `gates/w119_build_run.py` with the accepted 100GB caps;
2. post-build validation (read-only on the produced XSTK2) + build-scratch
   cleanup + statvfs re-check;
3. **VERIFY phase** — the separate read-only streaming/bounded independent order
   verifier on the produced XSTK2 (default 24 GiB credit, separate temporary
   scratch);
4. post-verify validation — certificate fields, credit/scratch/RSS/wall caps,
   verifier scratch cleanup + statvfs re-check;
5. **ORACLE phase** — the pre-registered 122-pattern sidecar-free streaming
   exact oracle on raw + docs map, exact comparison to the product manifest
   digests, product answers, direct query spans and the counts array the
   verifier consumed;
6. refusal/no-mutation/guard/query-open checks, then the final gate receipt.

### 5.1 Exact build command (direct mode-2, builtin tokenizer, one global order)

```sh
/usr/bin/time -v xsa/target/release/xsa token-build \
  --input-mode builtin-tokenizer \
  --tokenizer /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json \
  --tokenizer-config /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json \
  --corpus /mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  -o /mnt/nvme2n1/erikg/xstk2-100gb-gate/out/pile-head100.xstk2 \
  -T /mnt/nvme2n1/erikg/xstk2-100gb-gate/scratch-build \
  -j 16 --exec-range-ranks 0
```

Monitored invocation: `gates/w119_build_run.py run_build(cmd, out_path=…,
scratch_dir=…, logs_dir=…, tag='100gb_build',
caps={xstk2_storage_max_bytes: 80,000,000,000;
scratch_order_metadata_max_bytes: 256,000,000,000;
peak_build_rss_max_bytes: 274,877,906,944; build_wall_max_s: 86,400},
poll_s=2.0)` — do **not** reuse the A10 defaults. The corrected monitor charges
the union of directory-walk live files, open fds (incl. deleted) and
file-backed `/proc/<pid>/maps` extents (incl. deleted), keyed by
`(st_dev, st_ino)`. Outer timeout 86,460 s. No flags/env beyond the documented
ones; no shards; no A100 Tier-1 sidecar.

### 5.2 Exact verify command (read-only, streaming/bounded, default 24 GiB credit)

```sh
/usr/bin/time -v <gate-bin>/xstk2_global_verify_streaming_w128 verify \
  /mnt/nvme2n1/erikg/xstk2-100gb-gate/out/pile-head100.xstk2 \
  -  `# unused with --skip-tier1-compare (no 100GB Tier-1 17-bit stream exists)` \
  /mnt/nvme2n1/erikg/xstk2-100gb-gate/out/container_token_counts.u32 \
  16119767 24543732330 \
  --threads 32 --order full --sample-order all --skip-tier1-compare \
  --credit-bytes 25769803776 \
  --scratch-dir /mnt/nvme2n1/erikg/xstk2-100gb-gate/scratch-verify \
  --json-out /mnt/nvme2n1/erikg/xstk2-100gb-gate/out/verifier_100gb.json
```

Binary built gate-only: `g++ -O3 -std=c++20 -Wno-deprecated-declarations
gates/xstk2_global_verify_streaming_w128.cpp -lcrypto -pthread -o
<gate-bin>/xstk2_global_verify_streaming_w128` (source sha256 `acfc3666…`; a
different source hash aborts the gate). `DOCS` = 16,119,767 from the canonical
map; `TOKENS` = the token count measured for the produced container (projection
24,543,732,330).

**Tier-1 comparison policy (honest, explicit):** the product is sidecar-free and
no 100GB Tier-1 17-bit stream or counts file exists (none is authorized), so the
verify phase uses `--skip-tier1-compare`. The per-doc u32 counts array
(4 × 16,119,767 = 64,479,068 B) is derived read-only from the container's own
`token_counts` member and the mandatory post-verify oracle equality
`sha256(derived u32) == oracle_meta.token_counts_sha256` validates it; the
verifier's docs/token_starts tiling checks then prove those members are
consistent with the counts. Independent chain: oracle (raw + docs map + bound
tokenizer) → `token_id_stream_sha256`/`token_counts_sha256`; product container
manifest must equal the oracle's; verifier `bwt_inversion.sequence_sha256`
(reconstructed S) must equal the product container sequence digest together with
one LF single cycle, every SA sample against the LF cycle and all (N-1)
adjacent rank pairs strictly ordered. **Limit:** the 100GB reconstructed S is
not byte-compared against an independent 17-bit token stream.

### 5.3 Fail-closed thresholds and abort rules

- **Pre-run:** any canonical asset hash mismatch (raw `de79fe96…`, map
  `65cce205…`/`daab7cf7…`/`ae89d3d8…` with doc_count 16,119,767 partial_tail,
  tokenizer `18e309ad…`/`61ee5d65…`/vocab `865b2fe9…` 100,278 pinned
  `tokenizers 0.22.2`), oracle hash mismatch, guard not effective0, product
  source changed, statvfs below 765,469,959,831 B, or a verifier binary from a
  different source hash → **do not start**.
- **Build monitor:** corrected scratch union > 256,000,000,000 B; tree RSS >
  274,877,906,944 B; output/`.partial` > 80,000,000,000 B; elapsed > 86,400 s;
  LF page-miss projection breaching the wall.
- **Verify monitor:** process RSS > 34,359,738,368 B (32 GiB); tree RSS >
  274,877,906,944 B; verifier scratch union > 429,496,729,600 B (400 GiB);
  verifier elapsed > 86,400 s (outer timeout 86,460 s);
  `W128_VERIFIER_CREDIT_REFUSED` or any non-zero exit; any certificate mismatch.
- **Product/stage refusals** (named, non-zero exit, no container, empty JSONL
  stdout, no silent fallback): `TOKEN_INDEX_OUTPUT_CAP_REFUSED`,
  `TOKEN_INDEX_SCRATCH_BUDGET_REFUSED`, `TOKEN_INDEX_RSS_CREDIT_REFUSED`,
  `TOKEN_INDEX_WALL_BUDGET_REFUSED`, `TOKEN_INDEX_FREE_SPACE_REFUSED`,
  `TOKEN_SPACE_EXPANSION_{WORKSPACE,SCRATCH,TAIL_CREDIT,CREDIT}_REFUSED`,
  `TOKEN_SPACE_EXPANSION_ORDER_INVALID`, `TOKEN_INDEX_WAVELET_INVALID`,
  `TOKEN_INDEX_C_TABLE_MISMATCH`, `TOKEN_INDEX_OUTPUT_EXISTS/PATH_REFUSED`,
  `TOKEN_INDEX_INPUT_MUTATED`; verifier `W128_VERIFIER_CREDIT_REFUSED`.
- **Kill rules — PID only:** `kill -TERM <pid>` then `kill -KILL <pid>`, or
  `os.killpg(<pgid>, SIGKILL)` of the launched session. **No `pkill`, `pgrep`,
  `killall` or pattern kills.** No signals from the product (NO SIGNALS law);
  only the external monitor may SIGKILL the launched process group.
- **On any breach:** record reason, elapsed, loadavg, scratch union, tree
  RSS/PSS, output bytes, exit code; no silent rerun, no cap relaxation, no
  acceptance claim.
- **Loadavg/concurrency:** `/proc/loadavg` at start/end of every phase and every
  2 s monitor sample, peak load1, `MemAvailable`/`Dirty`/`Writeback`, `df -B1`,
  nproc, build `-j 16`, verifier `--threads 32`, oracle `--workers 96
  --chunks 384`, page faults from GNU `time -v`. Shared 256-CPU host: walls must
  be reported with the load/occupancy context; avoid concurrent memory-heavy
  host jobs.

### 5.4 Wall (independent per-phase caps)

| Phase | Cap | Projection | Basis |
|---|---:|---:|---|
| Build | 86,400 s | 38,510 s (model @16w) / **63,823.8 s** (measured linear) | W126 A10 6,382.369 s |
| Verify | 86,400 s | **58,239.4 s (16.18 h)** | W128 A10 2,049.0 s + LF miss model |
| End-to-end | — | **26.87 h (model) / 33.91 h (measured-linear)** | no combined 24 h one-day claim |

---

## 6. Pre-registered 122-pattern oracle plan/hash + read-only calibration

`oracle_plan_and_hash_check.json`: the pre-registered set is **not** regenerated
or copied; the accepted W123/W127 ids file is verified read-only.

- ids file `gates/receipts/architecture-b/token-space-index/100gb-preflight-oracle-plan-w127/predeclared_100gb_patterns.ids`
  sha256 **`d3139b305cc16700484cdbefb9405ff756512e2150bd3b505a2045d59a276acd`**
  (byte-identical to the W123 receipt);
- canonical pattern-list sha256 **`ad58040ead0fd89ad9bc310e6cfd019aa1f9254217e493aa39e3ce384b127a5c`**
  (recomputed from the W127 receipt records);
- **122** unique patterns, depth 1..16; ids text recreated from the records is
  byte-identical. Any change requires a new pre-registration receipt before the
  run.
- Oracle: `gates/token_space_stream_oracle_w123.py` (sha256
  `aca68bf08e82db8457a5485244736ad0b1234bccabeb4a82b0480e8387eab0a7`), reads
  only raw + docs map + bound tokenizer, no Tier-1/Tier-2/index/shard data, no
  spool, memory independent of N.

Read-only calibration re-run in W129 (oracle **not** run on the 100GB raw):

| Corpus | Patterns exact | tokens | stream sha (17-bit) | wall | workers | loadavg |
|---|---:|---:|---|---:|---:|---|
| A3 (2,209 docs, 3,956,451 B) | **122/122** | 833,594 | `90aa05fe5910…` == accepted A3 Tier-1 | 1.155 s | 8 | 8.29 → 8.29 |
| A10 (1,606,585 docs, 10,000,000,000 B) | **122/122** | 2,454,373,233 | `81c17b4a8c14…` == accepted A10 Tier-1; counts `5c8c4f4bdeca…` | 135.298 s | 96 | 7.94 → 60.22 |

Both outputs are byte-identical to the accepted W127 calibration
(`oracle_calibration_a3.jsonl`, `oracle_calibration_a10.jsonl`).

**Future 100GB oracle phase** (`gate_plan.json:oracle_phase`): command
`pinned-python gates/token_space_stream_oracle_w123.py --corpus RAW100
--docs-map MAP100 --tokenizer TOKENIZER --tokenizer-config CONFIG --patterns
<the ids file above> --out <gate>/out/oracle_100gb.jsonl --meta-out
<gate>/out/oracle_100gb_meta.json --workers 96 --chunks 384 --hash-raw`;
expected outputs: 122-record JSONL in the predeclared order
(pattern_id/pattern/status/raw_support/content_support/sep_count/histogram) plus
meta (token/digest/doc counts); timeout 14,400 s; ~1,700 s projected wall
(linear from the A10 133.9 s measurement + raw hashing). Acceptance: 122/122
exact vs the product next-token/count/branch answers and direct query spans
(normalized v1 schema/accounting, no TERM/SEP); `token_count`/
`token_id_stream_sha256`/`token_counts_sha256`/`doc_count` equal to the product
container manifest; `sha256(container_token_counts.u32) ==
token_counts_sha256`. Abort on any pattern, digest or count mismatch; no 100GB
Tier-2/G4 exists or is created — the oracle is a query-answer oracle, not the
full order certificate.

---

## 7. One global TERM/SEP/no-shards/range invariance/refusal/no-mutation/guard

- **Fresh bounded A3 product gate** (unchanged W104 gate; xsa binary sha256
  `aaba8b239664249166812bd53567b4d9d1c702e5865c57c3bd97431e45b77be6`, 84,761,784 B
  built from the unchanged base source; wall 43.033 s): logical
  `69fb6de615392056ea94d5f33b48fe7191ac21cc1d54043bb308314af02717ca`; range
  invariance `whole_corpus_0/262144/4096` (logical digest, logical members and
  normalized next-token/count/branch/query JSONL identical); independent all-N
  direct suffix-array oracle; deterministic rebuild; frozen Tier-2 38/38; 35/35
  refusals; no mutation.
- **Live A3 streaming-verifier re-calibration** (`a3_verifier_streaming_live.json`):
  the unchanged W128 verifier compiled from the recorded source hash and run on
  the fresh A3 container at the **default 24 GiB credit**
  (25,769,803,776 B) reproduced the accepted W128 A3 certificate
  **exactly** (33 compared fields, 0 diffs): sequence `7424bb34…`, 835,803
  adjacent pairs strictly ordered, 13,060 SA samples against the LF cycle, one
  LF single cycle, logical `69fb6de6…`, accounted peak 33,720,320 B <= credit,
  scratch peak 11,701,256 B, wall 0.587 s, peak RSS 44,320 kB. Fail-closed
  credit checks: a 256 MiB credit is refused at the CLI floor
  (`--credit-bytes must be >= 512 MiB`), and a 512 MiB credit with the maximum
  `--threads 256` reserve is refused by the charged budget with the named code
  `W128_VERIFIER_CREDIT_REFUSED` (`what=decode_workspaces`), no certificate
  written.
- **Accepted W122/W126 A10 reference verified read-only**
  (`evidence/w126_a10_reference.json`): logical `9b8e8748…`, N 2,455,979,819,
  one global TERM, SEP == doc_count, no semantic shards / no `2^30` boundary,
  range invariance 0/1048576/16777216 (+mode3), 42/42 refusals, independent
  order certificate ok; no A10 rebuild.
- **Guard effective0** (`path_unification.json`, `guard_report_raw.json`): raw
  report sha256 `791623b4d3316224c4fcc6e9b57653479148af02cea189268d34a3d4aac87e9f`
  == W126/W127/W128 baseline; by_class `{i:126, ii:146, iii:370,
  unregistered:0}`; raw forbidden 370; all 370 class-iii hits exact W101
  baseline matches; unmatched 0; new token/XSTK2 module class-iii 0;
  **effective_forbidden 0** under the existing narrow W104 operator-approved
  baseline exception; no new waiver; gate-code static scan clean (oracle, W128
  verifier, W127/W129 harnesses); product source unchanged
  (`git diff 463d9252 -- xsa` empty); `design_confirmation.json` validated
  `TOKEN_SPACE_INDEX_CONFIRMATION_VALID` with the required review metadata
  `index_object_model`, `range_invariance`, `global_order_oracle`,
  `path_unification`, `tier2_role=oracle_only`, guard evidence.
- **No mutation / no 100GB output:** before/after snapshots identical
  (66 hashed + 17 stat-only frozen paths, 5 historical receipt dirs); no
  `.xstk2` >= 1 GB under any touched root (only ~3 MB A3 fixtures in the nvme2
  work dir); Tier-2 `oracle_only` unchanged.

---

## 8. Separate build / verify / post-run validation checklist

Also machine-readable in `gate_plan.json:post_run_validation_checklist`.

**Build:** rc 0; output exists, no `.partial`, <= 80,000,000,000 B, sha256
recorded; corrected scratch union peak <= 256,000,000,000 B; tree RSS
<= 256 GiB; per-stage credits <= 32 GiB; wall <= 86,400 s; no breach; one global
TERM == 1; SEP == doc_count == 16,119,767 including empty docs; global
docs/token_starts; global 64-bit bases/carry; no semantic shards/`shard_dir`/
per-shard TERM/`virtual_base`/shard aggregation/`2^30` boundary; historical
XSTK1 refused by name; logical identity recorded (`logical_index_sha256`,
members 2/3/32/33/34, `token_id_stream_sha256`, `token_counts_sha256`,
token/doc counts); build scratch removed; statvfs re-checked.

**Verify:** rc 0; certificate ok with full order certificate + all SA samples +
one LF single cycle; `streaming.accounted_le_credit` true and
`credit_bytes == 25,769,803,776`; `streaming.scratch_peak_bytes` <= 400 GiB and
the external scratch union peak <= 400 GiB; process RSS <= 32 GiB; tree RSS
<= 256 GiB; wall <= 86,400 s; container fields equal to the post-build fields;
reconstruction sequence digest equals the product container sequence digest;
container unchanged (read-only sha256 before/after); Tier-1 stream comparison
skipped by design (independent token-stream equality is the oracle digest
equality); verifier scratch directory empty after exit; statvfs re-checked.

**Oracle and query:** 122/122 predeclared patterns exact vs product
next-token/count/branch and direct query spans; oracle token/digest/doc counts
equal the product manifest; `sha256(container_token_counts.u32)` equals the
oracle `token_counts_sha256`; query-open RSS <= 256 GiB and wall recorded;
direct `--op query` re-tokenization cost recorded honestly; no serving claim.

**Gate-wide:** refusal battery (A3 fixture + header/corruption refusals on
copies) all expected codes / non-zero rc / empty stdout; no mutation (before/
after hashes of raw/map/tokenizer/Tier-1/Tier-2/historical receipts unchanged);
Tier-2 oracle_only; no 100GB Tier-2/G4; guard whole-product baseline +
effective0; no hidden env gate/flag/codec chooser/fallback; loadavg/concurrency
recorded for every phase; no `/tmp` scratch; no push/merge; explicit
non-authorization statement retained for anything not authorized.

---

## 9. Validate / reproduce

```sh
python3 gates/token_space_xstk2_w129_preflight.py \
  --work-dir /mnt/nvme2n1/erikg/w129-preflight/work --workers-a10 96 --workers-a3 8
```

Read-only; runs the canonical raw/map/tokenizer/frozen-asset verification
(raw100 canonical + nvme2 copy rehash, map headers, tokenizer via pinned
`tokenizers 0.22.2` venv, frozen A3/A10 assets, W128 receipt hashes), the W128
verifier-profile recheck, the product-ledger and disk/wall/scratch recheck, the
A3/A10 streaming-oracle calibration against the frozen Tier-2 oracles, the fresh
bounded A3 product gate, the live A3 streaming-verifier re-calibration with two
fail-closed credit checks, and the guard/design-confirmation validation, then
writes the receipt plus `MANIFEST.sha256`/`MANIFEST.verify.json` (137 files, all
hashes verified). Wall 340.1 s on this 256-core shared host (loadavg
15.05 → 30.96, peak load1 60.23). No 100GB build, no 100GB container, no 100GB
raw tokenization, no 100GB verifier or oracle run, no Tier-1/Tier-2/raw/map/
tokenizer/canonical/historical-receipt mutation.

---

## 10. Honest limits, residual risks, and explicit non-authorization

- **All 100GB build and verifier numbers are projections** from the canonical
  map + the accepted W122/W126 A10 build calibration and the W128 A10 verifier
  calibration; no 100GB tokenization/build/verifier/oracle run exists.
- **The 34-minute A10 streaming-verifier run is not repeated in W129**; the
  W128 receipt is re-verified read-only and the live verifier evidence is the A3
  re-calibration plus the two fail-closed credit refusals.
- **Verifier wall (~16.18 h) dominates the end-to-end gate (~27–34 h)**; the
  single-threaded bounded-RSS LF cycle walk is the driver (16.18 h is 0.6741x
  its 86,400 s cap, headroom 28,160.6 s). The streaming verifier is deliberately
  slower than the W119 in-RAM verifier; a larger operator-approved credit would
  reduce the LF-walk miss share (not authorized, no cap relaxed).
- **Verifier scratch ~365.97 GiB** is 0.9149x the 400 GiB cap (headroom
  34.03 GiB) and lives on nvme2 (4.7 TiB free) or nvme1 (2.8 TiB free), separate
  from the product build 256 GB scratch cap.
- **No 100GB Tier-1 stream exists** (sidecar-free), so the verifier's Tier-1
  byte comparison is skipped at 100GB; the independent token-stream equality is
  the oracle's digests vs the product manifest, plus the verifier's own
  reconstruction/order/LF/SA-sample certificate.
- **S3 build scratch headroom 15.38 GB** (0.9399x cap); **A10 measured build
  scratch headroom 3.69 GB** under the A10 32 GB cap; shared-host wall/occupancy
  confounds must be re-measured at 100 GB.
- **LF random walk over the 122.8 GB page-cache-backed LF extent** is the main
  build IO risk: >~0.33 % (model) / ~0.18 % (measured-linear) step page-miss
  fraction breaches the 86,400 s build wall cap; no mlock.
- No 100GB Tier-2/G4/Pile/serving/scale claim; Tier-2 is oracle_only/read-only.

**Explicit non-authorization:** the actual 100GB token build is **NOT authorized
and NOT launched** in W129; no 100GB XSTK2 container exists; the streaming
verifier and the streaming oracle were **not** run on 100GB. The actual 100GB
build requires acceptance of this updated gate/preflight plan **plus a separate
recorded operator go-ahead**. No 100GB acceptance/readiness-to-run, Tier-2/G4,
Pile, serving or scale claim is made.
