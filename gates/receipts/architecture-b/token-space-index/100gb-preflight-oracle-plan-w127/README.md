# W127 — fresh 100GB preflight / oracle-plan acceptance (NO 100GB build)

- **Lane:** W127. **Base SXGC main:** `e9539ce74ec060de430c4dcfad4dd581488963cc` (W126 bounded-kernel
  S0–S5 acceptance `emender_review_w126.json` + W127 lane opening). Isolated
  worktree, one writer; **no push/merge**; no product source edit.
- **Scope:** fresh bounded read-only 100GB preflight + pre-registered streaming
  oracle plan/calibration; **NO actual 100GB build/container and NO operator
  go-ahead claimed**. Acceptance is **not** claimed here.
- **Explicit non-authorization:** the 100GB token build is **NOT authorized and
  NOT launched** in W127. No 100GB XSTK2 container exists; no 100GB Tier-2/G4;
  no G4/Pile/serving/scale claim. Actual 100GB build still requires acceptance
  of this preflight/oracle plan + a **separate operator go-ahead**.

## 1. Deliverables

| Item | Result |
|---|---|
| Canonical 100GB raw/map/tokenizer/frozen-oracle verification + free-space snapshot | `assets_verified.json`, `free_space_and_placement.json`, `asset_snapshot_before.json`, `asset_snapshot_after.json` |
| Expected counts + finalized charged caps/ledger (S0/S1/S2/S3/S4/S5, credits, wall, LF risk) | `projections.json`, `memory_wall_ledger.json`, `caps_and_failclosed.json` |
| Pre-registered 122-pattern streaming exact oracle plan/hash + A3/A10 read-only calibration | `predeclared_patterns.json`, `predeclared_100gb_patterns.ids`, `oracle_plan.json`, `oracle_calibration.json`, `oracle_expected_frozen_tier2_*.json`, `oracle_calibration_*.jsonl`, `oracle_calibration_*_meta.json` |
| One global TERM/SEP/no-shards/range-invariance/oracle/refusals/no-mutation/guard evidence | `one_global_and_invariance.json`, `evidence/a3_gate/`, `evidence/w126_a10_reference.json`, `path_unification.json`, `guard_report_raw.json`, `no_mutation.json`, `tier2_oracle_only.json` |
| Required review metadata (`index_object_model`, `range_invariance`, `global_order_oracle`, `path_unification`, `tier2_role=oracle_only`, guard) | `design_confirmation.json` (guard validator `TOKEN_SPACE_INDEX_CONFIRMATION_VALID`) |
| Exact future 100GB gate commands/caps/free-disk thresholds/abort/monitoring/PID kill rules/post-run checklist | `commands_and_abort_rules.json` |
| Receipt manifest | `MANIFEST.sha256`, `MANIFEST.verify.json` |

## 2. Canonical 100GB assets (read-only; no mutation)

- **raw canonical** `/mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt`: 100,000,000,000 B,
  sha256 `de79fe96057b604a71513770111f246ab0e936d3cf56415bcc5a43bba60bbbfd`; W97 sha file matches.
- **nvme2 task-cited w97 path** `/mnt/nvme2n1/erikg/w97/raw100g/pile-head100.txt`: absent (documented);
  **nvme2 100GB copy** `/mnt/nvme2n1/erikg/pile-head100.txt`: 100,000,000,000 B,
  full rehash `de79fe96057b604a71513770111f246ab0e936d3cf56415bcc5a43bba60bbbfd` — byte-identical to canonical.
- **pilemap100** `/mnt/nvme2n1/erikg/pilemap100`: MANIFEST `65cce20598b1…`,
  seps `daab7cf7ab57…`, meta `ae89d3d8d231…`;
  doc_count 16,119,767; corpus_bytes 100,000,000,000; `partial_tail=true`; XSEP v1 / XPM1 v1 verified.
- **tokenizer bundle**: tokenizer.json `18e309ad7f9c…` (7,137,558 B),
  config `61ee5d651284…`,
  vocab sha `865b2fe99884…`, vocab_size 100278, pinned tokenizers 0.22.2.
- **frozen A3/A10 read-only oracle assets**: manifests/oracle jsonl/Tier-1 stream/A3 container/A10 raw hashes verified
  (`frozen_a3_a10_assets_readonly.ok=True`); W126 accepted receipt hashes match `emender_review_w126.json`
  (`True`); Tier-2 role `oracle_only`, no mutation.
- **free-space placement** (exact statvfs in `free_space_and_placement.json`):
  required = ceil((scratch_peak 240,618,259,308 + output 62,305,888,788) × 1.10) = **333,216,562,906 B**;
  nvme2 avail 5,113,568,587,776 B, nvme1 avail 3,062,240,288,768 B -> both clear;
  primary scratch/output `/mnt/nvme2n1/erikg/w127-100gb/{scratch,out}`, alternate nvme1;
  **no `/tmp` scratch** (/tmp root fs 93.01% used).

## 3. Finalized charged caps / ledger (actual projected counts)

Counts (`projections.json`): D 16,119,767; tokens projection **24,543,732,330**
(A10 density 2,454,373,233/10e9; 100MB low bound 24,253,686,000);
**N = 24,559,852,098** (tokens + D + 1 global TERM);
product S0 projected m/k = (794,073,386, 758,791,513).

Source-exact `xsa/src/bounded.rs charge_stage_ledger` at the projected N/D/m/k (`memory_wall_ledger.json`):

| Stage | Formula (see ledger) | Bytes | GB | vs 256 GB cap |
|---|---:|---:|---:|---:|
| S1 | s_tape(32+3N)+q_col(64+4N)+docs(32+16D) | 172,176,881,086 | 172.18 | 0.673× |
| S2 | q_col + parse_scratch + higher_levels + 16m | 206,014,382,346 | 206.01 | 0.805× |
| **S3** | q_col + l1 + wcap(32+N) + runs(64+4N) + samples + perm_bitmap(32+ceil(N/8)) + docs | **240,618,259,308** | **240.62** | **0.9399×** |
| S4 | max(lf_phase 32+5N + wavelet + samples + docs, wavelet_phase 2×3N + wavelet + samples + docs) | 209,400,407,197 | 209.40 | 0.818× |
| S5 | wavelet + c_member + docs×2 + samples + partial output + 8192 | 124,605,910,093 | 124.61 | 0.487× |

- **Peak stage S3 = 240,618,259,308 B (240.62 GB), ratio 0.939915× cap, headroom 15,381,740,692 B** (15.38 GB).
- **W126 receipt ledger correction (honest):** W126 `memory_ledger_w126.json` reported S3 237.93 GB using `perm_bitmap` 383,747,722 B and A10-ratio m/k;
  the current source charges `perm_bitmap = 32 + ceil(N/8)` = 3,069,981,545 B and the product S0 gate uses
  `projected_mk(N)` = (794,073,386, 758,791,513),
  giving the source-exact finalized S3 = 240,618,259,308 B. Both are below the accepted 256 GB cap; W127 finalizes the source-exact value; W126 receipt not edited; no cap relaxed.
- **XSTK2 output projection** (product formula) **62,305,888,788 B** (62.31 GB; cap 80 GB, ratio 0.7788×, headroom 17.69 GB;
  A10 measured-ratio cross-check 62,305,593,719 B).
- **Per-stage credits** (`bounded.rs`): S1 16 GiB, S2 32 GiB, S3 32 GiB, S4 16 GiB, S5 8 GiB, query 64 GiB; max 32 GiB <= 32 GiB;
  projected tree RSS = 32 GiB + 2 GiB parent overhead = 36,507,222,016 B (34 GiB, 0.1328× the 256 GiB cap).
- **Free-disk threshold**: required 333,216,562,906 B (statvfs governor refuses `TOKEN_INDEX_FREE_SPACE_REFUSED` below it); placement ok = True.

## 4. Wall model and LF-walk IO / page-cache risk

- **S0 wall model** (constants from `bounded.rs`): 8 workers = **40,868 s** (11.4 h, ratio 0.473×, headroom 45,532 s);
  16 workers = 38,510 s.
- **Measured A10 linear basis** (W126 single direct mode-2: wall 6382.369 s at 16 threads, tokenize 3576 s sequential):
  100GB linear projection **63,823.8 s** (ratio 0.7387×, headroom 22,576.2 s).
  Both bases are under the 86,400 s cap; the measured linear basis is the conservative one; shared-host load must be recorded and wall re-measured on the actual 100GB gate host.
- **LF-walk IO/page-cache risk** (`memory_wall_ledger.json:lf_walk_io_page_cache_risk`):
  LF extent = 32 + 5N = **122,799,260,522 B** (122.80 GB; 29,980,289 4KiB pages; A10 measured 12.28 GB);
  page-cache-backed scratch charged in S4 ledger (lf_phase 184,840,555,067 B; S4 peak 209,400,407,197 B), **not** in the 16 GiB S4 RSS credit.
  Warm model (150 ns/sym) = **3,684 s**.
  MACHINE_LAW random 4KiB page miss = 0.6 ms: cold first-touch of all pages 17,988.2 s; 1% step misses **147,359.1 s** (> cap);
  worst case every step misses 14,735,911.3 s (infeasible).
  Max step page-miss fraction for the wall cap: **0.334%** (S0 model) / **0.178%** (measured linear wall);
  the extent must stay page-cache resident (host 1007.65 GiB RAM / 810.46 GiB cached; LF is 11.3% of RAM); no mlock.
- **Independent order verifier risk:** the W119/W122/W126 independent verifier is linear-RSS (A10 44.75 GB); 100GB linear projection **458,273,241,413 B > 256 GiB cap**;
  the future 100GB gate needs a streaming/bounded verifier or explicit operator-approved allowance (recorded, not silently skipped).

## 5. Pre-registered 122-pattern streaming oracle + A3/A10 calibration

- Pre-registered pattern set: **122** patterns; canonical sha256 `ad58040ead0fd89ad9bc310e6cfd019aa1f9254217e493aa39e3ce384b127a5c` == W123 `ad58040e…`;
  ids file sha256 `d3139b305cc16700484cdbefb9405ff756512e2150bd3b505a2045d59a276acd` == W123 `d3139b30…`; matches W123 preregistration = `True`.
- Oracle `gates/token_space_stream_oracle_w123.py` (sha `aca68bf08e82`), sidecar-free; raw + docs map + pinned tokenizers 0.22.2; no Tier-1/2/index/shard in read path; no spool.
- A3 full: **122/122** exact vs frozen A3 Tier-2 (read-only); 17-bit stream `90aa05fe5910…` == accepted A3 Tier-1; tokens 833594; wall 1.146 s.
- A10 full: **122/122** exact vs frozen A10 Tier-2 (read-only); `token_id_stream_sha256 81c17b4a8c14…` and `token_counts_sha256 5c8c4f4bdeca…` == accepted A10 Tier-1; tokens 2,454,373,233; wall 133.933 s at 96 workers (loadavg 10.60 20.78 16.54 -> 63.42 41.54 24.93); parent RSS 1,162,644 KB, child RSS 1,829,340 KB.
- The oracle was **NOT run on the 100GB raw**. The future 100GB oracle command, expected output schema and cross-checks are in `oracle_plan.json` / `commands_and_abort_rules.json`.

## 6. One global / range / refusals / no-mutation / guard effective0

- Fresh bounded **A3 product gate** (`evidence/a3_gate/`, wall 43.986 s):
  logical `69fb6de61539…`; range invariance across whole_corpus_0/262144/4096
  (logical digest, logical members, normalized query JSONL identical) = `True`;
  independent direct all-N oracle = `True`;
  deterministic rebuild = `True`;
  frozen Tier-2 38/38 exact = `True`;
  refusals 35/35 = `True`;
  no-mutation = `True`.
- Accepted W122/W126 A10 reference verified read-only (`evidence/w126_a10_reference.json`):
  one global TERM, SEP == doc_count, no semantic shards, no 2^30 index boundary, global 64-bit tables, range invariance across 0/1048576/16777216 (+mode3), 42/42 refusals, logical `9b8e8748…`.
- Guard: raw report sha `791623b4d3316224c4fcc6e9b57653479148af02cea189268d34a3d4aac87e9f` byte-identical to W126 baseline `791623b4…`;
  by_class `{'i': 126, 'ii': 146, 'iii': 370, 'unregistered': 0}`; raw forbidden 370;
  exact W101 baseline matches 370; unmatched 0; new token/XSTK2 module class-iii 0;
  **effective_forbidden 0** under the existing narrow W104 operator-approved exception; product source unchanged; design confirmation `TOKEN_SPACE_INDEX_CONFIRMATION_VALID` = `True`.
- Cargo release tests: 163 passed / 5 failed = same pre-existing baseline failures (`True`), 0 new; bounded charged-gate tests rc `0`, 10 passed.
- No mutation: before/after snapshots identical (`no_mutation.json`); no 100GB container (`no_100gb_output.json`): True.

## 7. Future 100GB gate (documented, NOT authorized here)

Exact build command, caps, free-disk thresholds, fail-closed/abort rules, monitoring/process-kill rules (explicit PIDs only; no pkill patterns),
loadavg/concurrency recording and the post-run validation checklist are in `commands_and_abort_rules.json` (summary in `docs/100gb-preflight-oracle-plan-w127.md`).
**Actual 100GB build still requires acceptance of this preflight/oracle plan and a separate operator go-ahead.**

## 8. Receipt files

`README.md`, `identity.json`, `checks.json`, `metrics.json`, `assets_verified.json`, `free_space_and_placement.json`,
`asset_snapshot_before.json`, `asset_snapshot_after.json`, `projections.json`, `memory_wall_ledger.json`,
`caps_and_failclosed.json`, `commands_and_abort_rules.json`, `predeclared_patterns.json`,
`predeclared_100gb_patterns.ids`, `oracle_plan.json`, `oracle_calibration.json`, `oracle_calibration_a3.jsonl`,
`oracle_calibration_a10.jsonl`, `oracle_calibration_a3_meta.json`, `oracle_calibration_a10_meta.json`,
`oracle_expected_frozen_tier2_a3.json`, `oracle_expected_frozen_tier2_a10.json`, `one_global_and_invariance.json`,
`design_confirmation.json`, `path_unification.json`, `guard_report_raw.json`, `tier2_oracle_only.json`,
`no_mutation.json`, `no_100gb_output.json`, `evidence/a3_gate/`, `evidence/w126_a10_reference.json`,
`logs/`, `MANIFEST.sha256`, `MANIFEST.verify.json`.
