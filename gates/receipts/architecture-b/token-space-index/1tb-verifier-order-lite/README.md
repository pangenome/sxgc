# 1 TB verifier order-lite + reconstructed-S oracle binding preflight receipt

- **Lane:** 1 TB verifier order-lite preflight (reviewable option for future 1 TB
  validation; **NO 1 TB run**). **Base main:** `abdd16dfff98b076c563a5fc17a797aec10f213d`.
  Isolated worktree, one writer, no push/merge.
- **Artifact (gate-only):** `gates/xstk2_global_verify_streaming_w128.cpp` (default
  `--certificate-scope full` unchanged in deterministic certificate fields; additive
  fields versioned certificate v2).
- **Tests:** `gates/token_space_order_lite_verifier_test.py`.
- **Profile harness:** `gates/token_space_1tb_verifier_preflight.py` (read-only; writes
  `1tb_verifier_profile.json` and `decision_request.json`).
- **Preflight doc:** `docs/1tb-verifier-order-lite-preflight.md`.
- **Sources:** verifier source sha256 `f1919272cec6055652898fa4257b9466e2b85835d6841adb44bc64e3f722718f` (full value in `identity.json`),
  compiled binary sha256 `e84884ec…` (same flags as W128:
  `g++ -O3 -std=c++20 -Wno-deprecated-declarations … -lcrypto -pthread`).
- **Governing docs:** `docs/100gb-gate-preflight-plan-w129.md`,
  `docs/bounded-100gb-xstk2-design-w123.md` §12,
  `gates/receipts/architecture-b/token-space-index/1tb-wave2-integration/scouts/verifier-design.md`.
- **Status:** no operator/Emender acceptance claimed; no 1 TB build/verify/query/raw
  tokenization; no cap relaxed; no product source edit; no accepted receipt/asset
  mutation. The actual 1 TB run requires the decisions in `decision_request.json`
  (D1–D6) and a separate recorded operator go-ahead.

## 1. Implementation summary

1. **O(1) LF orbit single-cycle check (`--cycle-check orbit`, default).** LF build already
   proves LF is a bijection (BWT histogram == C table; per-symbol ranks fill disjoint C
   intervals). The orbit from the TERM row (row `N-1`) is tracked for `N` steps; early
   return refuses `W128_VERIFIER_LF_ORBIT_REFUSED reason=early_return`, non-closure at
   `N` refuses `reason=not_closed_at_n`. Removes the `N/8` permutation bitmap charge at
   1 TB (30,639,290,859 B = 28.54 GiB) without raising any hard RSS cap. Legacy
   `--cycle-check bitmap` path retained for exact legacy accounting compatibility; it
   would refuse at 24 GiB credit (`W128_VERIFIER_CREDIT_REFUSED what=permutation_bitmap`).
   Full-scope 3653 bucket files are guarded by `W128_VERIFIER_FD_LIMIT_REFUSED` unless
   soft `RLIMIT_NOFILE >= n_buckets + 64`.
2. **Independent reconstructed-S binding.** During the LF/Q traversal pass, reconstructed
   `S[t]` symbols are checked for SEP-after-every-doc + TERM-last tiling against the
   streamed `token_counts` array (`W128_VERIFIER_S_TILING_REFUSED`) and content ids are
   packed 17-bit LSB-first into the oracle `token_id_stream_sha256` scheme (SEP/TERM
   skipped). `--oracle-meta FILE` (and/or `--oracle-token-stream-sha256` +
   `--oracle-token-counts-sha256`) binds `token_id_stream_sha256`/`token_counts_sha256`;
   mandatory in order-lite. `--skip-tier1-compare` now emits
   `sequence_matches_tier1_stream: null` and `tier1_stream_comparison.status: "skipped"`
   (never hardcoded true). New explicit fields: `reconstructed_s_digest`,
   `matches_oracle_token_stream`, `reconstructed_s_binding.*`,
   `tier1_stream_comparison.*`, `lf_cycle_check.*`, `certificate_scope.*`,
   `certificate_version: 2`, `streaming.schema: sxgc-w128-streaming-verifier-v2`.
3. **`--certificate-scope order-lite`** (default stays `full`): skips the `8N` rank-range
   bucket files, `positions` array and all-(N-1) adjacent-rank/LCP certificate; keeps
   wavelet/C invariants, external BWT decode, LF build + orbit check, reconstructed-S
   oracle digest binding, all 1/64 SA samples vs LF cycle, and sample-order certificate
   on Q. Scratch at 1 TB drops from `16N = 3,921,829,229,920 B` to
   `8N = 1,960,914,614,960 B`; wall still exceeds 24 h (~4.98–5.40 days optimistic).
4. **Fail-closed named refusals:** `W128_VERIFIER_SCOPE_REFUSED`,
   `W128_VERIFIER_ORACLE_BINDING_REFUSED`, `W128_VERIFIER_ORACLE_DIGEST_MISMATCH`,
   `W128_VERIFIER_S_TILING_REFUSED`, `W128_VERIFIER_LF_ORBIT_REFUSED`,
   `W128_VERIFIER_FD_LIMIT_REFUSED`, existing `W128_VERIFIER_CREDIT_REFUSED`.

## 2. Read-only validation (no 1 TB run)

### 2.1 Self-tests and A3 exact certificate (`tests.json`, `a3_*.json`)

- `orbit-selftest`: 6/6 orbit cases (full-cycle orbit/bitmap, fixed point, short cycle,
  chain non-closure, bitmap revisit) and 6/6 tiling cases (17-bit digest equals an
  independent reference packer); `ok: true`.
- `blockcache-selftest`: 1,616,496 checks, `ok: true`.
- **A3 full scope + Tier-1 compare + oracle binding** (`a3_full_stream_oracle.json`):
  - all 18 pre-existing deterministic fields equal the accepted W128 A3 receipt
    (`a3_verifier_streaming.json`), and `bwt_inversion` / `lf` objects are exactly equal;
  - W129's 33-field `certificate_compare` on this output: **0 diffs**;
  - sequence sha `7424bb34830a3cfe5b20ccc41692ebe9927d0b69b5f5da5d50c01e40b07abd54`;
  - `reconstructed_s_digest = 90aa05fe59104a73282a5f4f37547d4d31fccc4e08598a40f497eda6e8e47672`
    == A3 oracle `token_id_stream_sha256`; `matches_oracle_token_stream: true`;
    `token_counts_match_oracle: true`; tiling ok;
  - order pairs 835,803 strictly ordered; sample-order 13,059 pairs (LCP 8,200, max 18);
    13,060 SA samples; one LF orbit cycle of 835,804 steps; wall 0.694 s, peak RSS
    37,604 kB.
- **A3 full + `--skip-tier1-compare` + oracle binding** (`a3_full_skip_oracle.json`):
  `sequence_matches_tier1_stream: null`, `tier1_stream_comparison.status: "skipped"`,
  `matches_oracle_token_stream: true`; wall 0.506 s.
- **A3 order-lite + oracle binding** (`a3_order_lite_oracle.json`):
  - retained deterministic fields equal full scope (0 diffs);
  - `rank_buckets: 0`, `rank_bucket_entry_bytes: 0`, `order_certificate` skipped,
    `certificate_scope.scope: "order-lite"`, `full_w128_equivalent: false`;
  - scratch peak `5,014,824 B` vs full `11,701,256 B` = exact `8N` reduction
    (`6,686,432 B = 8 x 835,804`); `accounted_peak_bytes = 33,720,320 <= 24 GiB`;
  - wall 0.323 s, peak RSS 43,188 kB.
- **A3 full + `--cycle-check bitmap`** (`a3_full_bitmap.json`): legacy accounting
  reproduced (`permutation_bitmap_bytes = 104,476 = (N+7)/8`), old fields equal accepted
  (0 diffs), oracle digest matched; wall 0.501 s.
- **Refusals:** 13 named failure cases all refuse fail-closed (`invalid_scope`,
  `order_lite_missing_binding`, `order_lite_order_flag_conflict`,
  `order_lite_bitmap_refused`, `order_lite_dump_sa_refused`, `oracle_digest_mismatch`,
  `oracle_counts_mismatch`, `oracle_token_count_mismatch`, `oracle_meta_missing`,
  `order_lite_stream_only_missing_counts`, `oracle_digest_conflict`,
  `invalid_cli_digest`, `full_scope_digest_mismatch`) plus `full_mode_fd_limit_refusal`
  under `RLIMIT_NOFILE=64` (`W128_VERIFIER_FD_LIMIT_REFUSED`).
- Test harness wall 4.607 s, loadavg 135.91 (shared host).

### 2.2 Optional A10 read-only order-lite calibration (`a10_order_lite.json`)

Existing read-only W126 A10 container `/mnt/nvme2n1/erikg/w126/a10/out/a10.xstk2`
(sha256 `cf0e8553…`) + accepted read-only A10 counts and W127 oracle meta:

- `ok: true`, `certificate_scope: "order-lite"`, `lf_cycle_check.mode: "orbit"`,
  `permutation_bitmap_bytes: 0`, `rank_buckets: 0`, `order_certificate` skipped.
- Retained deterministic fields equal the accepted W128 A10 receipt (0 diffs):
  sequence sha `cf8535cab97c3bab6c6966381e138713220a3e08187591e523b897d99e01f93c`,
  LF single cycle 2,455,979,819 steps, 38,374,685 SA samples checked, sample-order
  38,374,684 pairs strictly ordered (total LCP 134,311,905, max 26,183).
- `reconstructed_s_digest = 81c17b4a8c1496aec14594abc952ba60babe85ec8a5e322837f4852b3d0b9ffb`
  == A10 oracle `token_id_stream_sha256`; `matches_oracle_token_stream: true`;
  `token_counts_match_oracle: true`; tiling ok.
- `sequence_matches_tier1_stream: null`, `tier1_stream_comparison.status: "skipped"`.
- Scratch peak `17,191,858,733 B` = accepted full `36,839,697,285 B` − 8N
  (`19,647,838,552 B`); accounted peak `25,642,800,592 B <= 24 GiB`.
- Wall 14:30.82 = 870.812 s internal (`lf_traversal` 706.5 s, `lf_build` 130.4 s,
  `wavelet_decode` 16.5 s, sample-order 12.9 s); peak RSS 24,971,596 kB (23.81 GiB)
  <= 24 GiB credit (GNU time -v; `logs/a10_order_lite.stderr.log`).
- Validated by `token_space_order_lite_verifier_test.py --a10-json`:
  `a10_order_lite_retained_field_parity` and `a10_order_lite_scope_and_binding` both ok.

### 2.3 Existing Python W128/verifier harness recheck (`w129_recheck_summary.json`)

Read-only re-run of unchanged `gates/token_space_xstk2_w129_preflight.py` into a lane
work/out dir (no accepted receipt modified; wall 343.3 s):

- `w128_verifier_profile_checks.ok: true`;
- `live_a3_streaming_verifier.ok: true`, `certificate_equals_w128_accepted_a3: true`
  (**33 fields, 0 diffs**), both credit refusal checks pass;
- fresh A3 gate `ok: true`; oracle calibration `ok: true`; `no_mutation.ok: true`;
  `no_100gb_output_ok: true`; `no_tmp_scratch: true`;
- guard evidence in W129: `effective_forbidden: 0`, 370 baseline matches, 0 unmatched,
  0 new token-module hits;
- W129 overall `all_ok: false` **only on pre-existing base/environment drift**:
  canonical `/mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt` is absent on the host
  (`raw100_canonical_size_sha256`); W129 expects pre-wave-2 `POSITION_LEAF_MAX=4194304`
  while base `abdd16df` wave-2 S3 commit sets `2097152` (ledger peak/output/free
  reproduced exactly); W129 guard compares `xsa` diff against its older base `463d9252`.

### 2.4 Guard / no-mutation (`guard_evidence.json`, `guard_report_raw.json`)

- Raw `path_unification_guard.py --report`: `scanned_files 193`, `by_class
  {i:134, ii:146, iii:370, unregistered:0}`, `forbidden_count 370`,
  `unregistered_count 0`.
- All 370 class-iii hits are exact W101/W104 baseline matches; unmatched 0; new
  token/XSTK2-module hits 0; `effective_forbidden = 0` under the existing
  operator-approved narrow W104 exception.
- Product source unchanged vs base `abdd16df` (`git diff abdd16df -- xsa` empty); new
  gate files are outside the guard product scan roots and were separately grepped for
  forbidden sharded-ordering patterns (0 hits).
- Raw report sha256 differs from the W126/W127/W128 receipt baseline because main moved
  (wave-1/wave-2 product commits) before this lane.

## 3. 1 TB projections (`1tb_verifier_profile.json`; exact bytes)

`N = 245,114,326,870 = 10 x 100 GB N`; `lf_width = pos_width = 5 B`; `bits_n = 38`;
full buckets `B=4096`, `shift=26`, `rows_per_bucket=67,108,864`, `n_buckets=3653`,
`packed64=true`, `entry_bytes=8`.

| Item | Value |
|---|---:|
| Order-lite scratch peak (`8N`) | 1,960,914,614,960 B (1.961 TB) |
| Full scratch peak (`16N`) | 3,921,829,229,920 B (3.922 TB) |
| Decode ping-pong (`6N`) | 1,470,685,961,220 B (1.471 TB) |
| Legacy bitmap (`N/8`) | 30,639,290,859 B (28.54 GiB) |
| Container projection | 621,774,864,683 B |
| Order-lite scratch 1.10x | 2,157,006,076,456 B |
| Order-lite container+scratch 1.10x | 2,840,958,427,608 B |
| Full scratch 1.10x | 4,314,012,152,912 B |
| Full container+scratch 1.10x | 4,997,964,504,064 B (exceeds 4.5–4.9 TB assumption) |
| Credit / process RSS / tree RSS | 24 GiB / ≤32 GiB / ~26 GiB ≤256 GiB |
| Order-lite wall (optimistic stages / incl. overhead) | 4.98 days / 5.40 days |
| Full W128 wall (linear 10x) | 7.36 days |
| NVMe sensitivity (40 % misses @ 50 µs) | ~57.9 days (uncalibrated) |
| Full bucket FDs at 1 TB | 3653 (soft `RLIMIT_NOFILE >= 4096`; named refusal added) |
| Live statvfs at profile time | see `1tb_verifier_profile.json` `free_space_placement.statvfs_live` |

## 4. Decision request / approval requirements

`decision_request.json` records D1–D6 for operator/Emender:

1. **D1 certificate scope:** approve order-lite + mandatory reconstructed-S oracle digest
   binding (recommended), or require full W128 with amended caps, or open a new
   external-memory full-order verifier lane. Accept the single-cycle-LF + oracle-digest
   theorem under XSTK2 orientation; explicit all-(N-1) adjacent order/LCP is given up.
2. **D2 cap profile:** versioned 1 TB verifier profile — credit 24 GiB, process RSS
   ≤32 GiB, tree RSS ≤256 GiB, scratch cap ≥2.16 TB scratch-only / 2.84 TB combined
   (order-lite), wall cap only after calibration.
3. **D3 free-space/placement:** decide per-device accounting/placement; order-lite
   combined 2.841 TB clears 4.5–4.9 TB; full combined 4.998 TB is excluded without
   ≥5.0 TB free or container/scratch on separate devices.
4. **D4 FD limit:** approve soft `RLIMIT_NOFILE >= 4096` only if full-scope buckets are
   ever authorized at 1 TB; order-lite needs no raise.
5. **D5 calibration:** authorize a read-only cgroup-constrained run (memory.max 48–64 GiB)
   of the modified verifier on the existing 100 GB container to price NVMe miss latency
   and validate the wall model before fixing a wall cap.
6. **D6 1 TB run:** separate explicit go-ahead before any actual 1 TB build/verify/query.

No approval above is claimed; no 1 TB run is authorized by this receipt.

## 5. Files and integrity

- `1tb_verifier_profile.json`, `decision_request.json`, `identity.json`;
- `tests.json`, `a3_full_stream_oracle.json`, `a3_full_skip_oracle.json`,
  `a3_order_lite_oracle.json`, `a3_full_bitmap.json`, `a10_order_lite.json`;
- `w129_recheck_summary.json`, `w129_recheck_verifier_profile.json`,
  `w129_recheck_live_a3.json`;
- `guard_report_raw.json`, `guard_evidence.json`, `logs/`, `MANIFEST.sha256`.

Scratch used `/mnt/nvme2n1/erikg/...` only; `/tmp` was never used for verifier scratch.
