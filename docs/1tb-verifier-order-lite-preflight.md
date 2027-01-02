# 1 TB verifier order-lite + reconstructed-S oracle binding preflight (reviewable option; NO 1 TB run)

> **SUPERSEDED (XSTK3 product switch):** `docs/xstk3-token-virtual-end-format.md`
> is the current normative token-space format spec. XSTK3 v3 replaces stored
> SEP/TERM tape symbols with a virtual END + `DocumentTable`, has no
> `token_starts` member, synthesizes virtual SEP `100278` at query time, and
> retires TERM `100279`; old `XSTK2` files/pins are refused/historical only.
> This document is retained read-only as historical XSTK2 evidence; old XSTK2
> logical/container pins are retired and not acceptance targets. Historical
> receipts are byte-unchanged. Current product gate:
> `gates/token_space_xstk3_product.py`.


**Status:** gate-only verifier option implemented and validated read-only on A3 (and
optionally A10); 1 TB scratch/memory/wall/cap/free-space projections recorded; decision
request issued to operator/Emender. **No 1 TB build, verify, query, or raw tokenization
was authorized or run.** No operator/Emender acceptance is claimed. No cap is relaxed.
Product source (`xsa/src`, `xsa/runtime`) is unchanged vs base `abdd16df`.

- **Base main:** `abdd16df` ("receipt: 1TB wave-2 integration, S3 workspace and S2 scaling
  validation + next-lane scouts"), isolated worktree, one writer, no push/merge.
- **Verifier artifact (gate-only):** `gates/xstk2_global_verify_streaming_w128.cpp`
  (default `--certificate-scope full` and all pre-existing deterministic certificate
  fields preserved; additive fields versioned as certificate v2).
- **Tests:** `gates/token_space_order_lite_verifier_test.py` (compile + synthetic
  `orbit-selftest` + `blockcache-selftest` + read-only A3 oracle/container/order-lite
  parity + fail-closed refusals; optional A10 JSON validation).
- **Profile harness:** `gates/token_space_1tb_verifier_preflight.py` (read-only; computes
  exact projections and writes the receipt JSON; never runs 1 TB).
- **Receipt:** `gates/receipts/architecture-b/token-space-index/1tb-verifier-order-lite/`
  (`README.md`, `identity.json`, `tests.json`, `1tb_verifier_profile.json`,
  `decision_request.json`, `a3_*.json`, `a10_*.json`, `guard_report_raw.json`,
  `guard_evidence.json`, `logs/`, `MANIFEST.sha256`).
- **Governing docs:** `docs/100gb-gate-preflight-plan-w129.md`,
  `docs/bounded-100gb-xstk2-design-w123.md` (§12 verifier),
  `gates/receipts/architecture-b/token-space-index/1tb-wave2-integration/scouts/verifier-design.md`.

---

## 1. What changed in the verifier (gate-only)

### 1.1 O(1) LF single-cycle orbit check replaces the N/8 permutation bitmap

- LF construction (`build_lf_external`) already proves LF is a bijection: every row writes
  `LF[row] = C[sym] + seen[sym]++`; the BWT histogram is checked equal to the C table and
  the per-symbol rank intervals `[C[s], C[s+1])` are disjoint and cover `[0, N)`.
- `--cycle-check orbit` (default) tracks the orbit from the TERM row (`row = N-1`) for `N`
  steps and refuses fail-closed with `W128_VERIFIER_LF_ORBIT_REFUSED`:
  - `reason=early_return` when the orbit returns to the TERM row before step `N` (short
    cycle / fixed point);
  - `reason=not_closed_at_n` when the step-`N` successor is not the TERM row (non-closure
    / non-injective corruption);
  - `reason=step_count` defensive guard.
- `--cycle-check bitmap` keeps the legacy `N/8` visited-rows bitmap (`permutation_bitmap`
  charge) for exact legacy accounting/field compatibility; both modes refuse
  `W128_VERIFIER_CREDIT_REFUSED` when the charged memory exceeds `--credit-bytes`.
- At 1 TB (`N = 245,114,326,870`) the bitmap alone is **30,639,290,859 B (28.54 GiB)**,
  which exceeded the 24 GiB default credit (`W128_VERIFIER_CREDIT_REFUSED
  what=permutation_bitmap`). Orbit mode charges **0 B** and restores the 24 GiB
  credit / 32 GiB process-RSS profile without raising any hard RSS cap.
- Full-scope rank buckets need `n_buckets = 3653` open scratch files at 1 TB; the verifier
  now refuses fail-closed with `W128_VERIFIER_FD_LIMIT_REFUSED` unless the soft
  `RLIMIT_NOFILE` is `>= n_buckets + 64` (recommend `>= 4096`). Order-lite opens no
  bucket files.

### 1.2 Independent reconstructed-S binding (oracle token-stream digest)

- During the streamed LF/Q traversal pass, reconstructed `S[t]` symbols are fed through the
  same tiling state machine as the oracle:
  - content ids are packed **17-bit LSB-first** in document order (equivalent to a
    continuous bit stream with a zero-padded final partial byte), matching
    `gates/token_space_stream_oracle_w123.py`'s `token_id_stream_sha256`;
  - `SEP`/`TERM` are skipped in the digest, `SEP` must appear after every document
    (empty documents included) per the streamed `token_counts` array, and `TERM` must be
    the final symbol; violations refuse with `W128_VERIFIER_S_TILING_REFUSED`
    (`sep_before_doc_complete`, `term_not_last_or_docs_incomplete`, `content_outside_doc`,
    `symbol_after_term`, `missing_term`, `docs_incomplete`, `sep_count`, `content_count`).
- Oracle binding inputs: `--oracle-meta FILE` (W123 oracle meta JSON, read flat:
  `token_id_stream_sha256`, `token_counts_sha256`, `token_count`, `doc_count` /
  `docs_processed`) and/or `--oracle-token-stream-sha256 HEX` +
  `--oracle-token-counts-sha256 HEX`. Counts digest must equal the container
  `token_counts_sha256` (already verified against header identity by the docs-table
  check); counts/doc/token fields must match the container.
- Fail-closed names:
  - `W128_VERIFIER_ORACLE_BINDING_REFUSED`: missing binding (mandatory in order-lite),
    unreadable/malformed meta, missing/invalid digest fields, conflicting CLI/meta
    digests, counts digest mismatch, token/doc count mismatch, missing counts binding in
    order-lite;
  - `W128_VERIFIER_ORACLE_DIGEST_MISMATCH`: reconstructed 17-bit stream digest differs
    from the expected oracle digest.
- `bwt_inversion.sequence_matches_tier1_stream` is no longer hardcoded `true`:
  - `true` only when the revision-Q Tier-1 stream compare actually ran and matched
    (`tier1_stream_comparison.status: "matched"`);
  - `null` with `tier1_stream_comparison.status: "skipped"` when
    `--skip-tier1-compare` is set;
  - the reconstructed-S binding reports independently:
    `reconstructed_s_digest`, `matches_oracle_token_stream`, `comparison_status`
    (`matched` / `not_provided`), expected stream/counts digests, `token_counts_match_oracle`,
    `sep_after_every_doc`, `term_last`, `tiling_status`.

### 1.3 `--certificate-scope order-lite` (default remains `full`)

`--certificate-scope order-lite` (explicit flag; `--sample-order all` default; `--order`
must be omitted or `none`) skips the `8N` rank-range bucket files, the `positions` array,
and the all-(N-1) adjacent-rank strict-order + LCP certificate. Delta vs full W128 at 1 TB:

| Component | Full W128 (`full`) | `order-lite` |
|---|---:|---:|
| Container open / docs / counts tiling | kept | kept |
| C table + wavelet rank-block/zeros/padding invariants | kept | kept |
| Inverse 17-level wavelet decode -> external BWT | kept | kept |
| LF build (histogram == C) + single-cycle orbit check | kept | kept |
| Reconstructed-S oracle digest binding | optional | **mandatory** |
| All 1/64 SA samples vs LF cycle | kept | kept |
| Sample-order certificate on Q | kept | kept |
| Rank-range bucket files (`8N`) + positions array | kept | **skipped** |
| All-(N-1) adjacent-rank order + LCP summary | kept | **skipped** |
| Scratch peak at 1 TB | `16N = 3,921,829,229,920 B` (3.922 TB) | `8N = 1,960,914,614,960 B` (1.961 TB) |
| Wall at 1 TB (optimistic 10x 100 GB measured) | ~7.36 days | ~4.98 days (5.40 days incl. measured overhead) |
| Open bucket FDs at 1 TB | 3653 (requires `NOFILE >= 4096`) | 0 (~8 total) |

- Scratch peak `8N` = BWT `3N` + LF `5N` during LF build, then LF `5N` + Q `3N` during
  traversal; decode phase is `6N`.
- order-lite emits `order_certificate: {"mode":"skipped","scope":"order-lite","skipped":true,
  "strictly_ordered":null,...}` and `certificate_scope` lists retained/skipped checks.
- Scope/flag refusals use `W128_VERIFIER_SCOPE_REFUSED`: invalid scope/cycle-check values,
  `--order full|sample` with order-lite, `--sample-order none` in order-lite,
  `--cycle-check bitmap` in order-lite, `--dump-sa` in order-lite.
- **Wall still exceeds 24 h**: the single-threaded bounded-RSS LF orbit walk alone
  projects ~4.79 days at the 100 GB cached-pread cost; NVMe miss risk under a 512 GiB
  cgroup is uncalibrated and could multiply it by 10x+ (see §3). A wall-cap amendment and
  calibration remain required before any 1 TB run.

### 1.4 JSON compatibility / versioning

All pre-existing deterministic W128 certificate fields are preserved (`ok`, `n`,
`doc_count`, `token_count`, `policy_id`, `input_mode_id`, `logical_index_sha256`,
`docs_tables`, `c_table`, `wavelet`, `bwt_inversion.sequence_sha256/mismatches/
symbols_checked`, `lf.single_cycle/steps`, `sa_samples`, `sample_order_certificate`,
`order_certificate` in full scope). The `bwt_inversion` and `lf` objects keep their exact
W119/W128 shape in full mode; additive fields live in new top-level objects and are
versioned (`certificate_version: 2`, `streaming.schema:
sxgc-w128-streaming-verifier-v2`, `certificate_scope`, `reconstructed_s_binding`,
`reconstructed_s_digest`, `matches_oracle_token_stream`, `tier1_stream_comparison`,
`lf_cycle_check`, `streaming.certificate_scope/cycle_check/permutation_bitmap_bytes`).
W129's 33-field `certificate_compare` on the A3 full-scope output is exact (0 diffs).

---

## 2. Read-only validation (no 1 TB run)

- **Compile:** `g++ -O3 -std=c++20 -Wno-deprecated-declarations
  gates/xstk2_global_verify_streaming_w128.cpp -lcrypto -pthread` (same flags as W128).
  Source sha256 `7afdcb32…`, binary sha256 `65fa482d…` (see `identity.json`).
- **Synthetic self-tests:** `orbit-selftest` 6/6 orbit cases (full cycle orbit/bitmap,
  fixed point, short cycle, chain non-closure, bitmap revisit) and 6/6 tiling cases
  (including 17-bit digest equal to an independent reference packer); `blockcache-selftest`
  1,616,496 checks. Both `ok: true`.
- **A3 exact calibration (read-only existing A3 product container + accepted A3 Tier-1
  stream/counts/oracle meta):**
  - full scope + Tier-1 compare + oracle binding: all 18 pre-existing deterministic
    fields equal the accepted W128 A3 receipt (0 diffs); sequence sha
    `7424bb34830a3cfe5b20ccc41692ebe9927d0b69b5f5da5d50c01e40b07abd54`;
    `sequence_matches_tier1_stream: true`; `reconstructed_s_digest` =
    `90aa05fe59104a73282a5f4f37547d4d31fccc4e08598a40f497eda6e8e47672` = oracle
    `token_id_stream_sha256`; `matches_oracle_token_stream: true`; tiling ok.
  - full scope + `--skip-tier1-compare` + oracle binding: `sequence_matches_tier1_stream`
    is `null`, `tier1_stream_comparison.status: "skipped"`, oracle digest still matched
    (never hardcoded true).
  - `order-lite` + oracle binding: retained deterministic fields (C/wavelet/sequence/LF/
    SA samples/sample-order/reconstructed digest) equal full; `rank_buckets == 0`,
    `order_certificate` skipped; scratch peak `5,014,824 B` vs full `11,701,256 B`
    = exact `8N = 6,686,432 B` reduction; `accounted_peak_bytes = 33,720,320 <= 24 GiB`.
  - full scope + `--cycle-check bitmap`, retained fields equal full; legacy bitmap
    accounting reproduced (`permutation_bitmap_bytes = 104,476 = (N+7)/8`).
  - 13 fail-closed named-refusal cases verified (invalid scope, missing/invalid/conflicting
    oracle binding, counts/token/digest mismatch, order-lite flag conflicts, `--dump-sa`,
    full-scope digest mismatch) plus the full-mode FD-limit guard under
    `RLIMIT_NOFILE=64` (`W128_VERIFIER_FD_LIMIT_REFUSED`).
  - A3 walls 0.32–0.69 s, peak RSS 37.6–43.2 MB; test wall 4.6 s, loadavg 135.91
    (shared host).
- **Optional A10 read-only order-lite calibration:** existing read-only W126 A10 container
  (`a10.xstk2`) + accepted counts/oracle meta: wall 14:30.82 (870.8 s internal), peak RSS
  24,971,596 kB (23.81 GiB) <= 24 GiB credit, accounted peak 25,642,800,592 B <= credit,
  scratch peak 17,191,858,733 B = accepted full 36,839,697,285 B - 8N (19,647,838,552 B);
  retained deterministic fields equal accepted W128 A10 (sequence `cf8535ca…`, 38,374,685
  SA samples, 38,374,684 sample-order pairs, total LCP 134,311,905, max 26,183, LF steps
  2,455,979,819); reconstructed digest `81c17b4a…` == A10 oracle
  `token_id_stream_sha256`; `sequence_matches_tier1_stream: null` / status `skipped`;
  `rank_buckets: 0`. See `a10_order_lite.json` and receipt `README.md` §2.
- **Existing Python W128/verifier harnesses:** read-only re-run of
  `gates/token_space_xstk2_w129_preflight.py` into a lane work/out dir (no accepted receipt
  modified): `w128_verifier_profile_checks` ok, live A3 verifier ok with 33-field
  `certificate_compare` exact (0 diffs) against the accepted W128 A3 receipt, both credit
  refusal checks pass, fresh A3 gate ok, oracle calibration ok, `no_mutation` ok. Overall
  W129 `all_ok=false` only on pre-existing base/environment drift: canonical
  `/mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt` is absent on the host, W129 expects the
  pre-wave-2 `POSITION_LEAF_MAX=4194304` (base `abdd16df` wave-2 sets 2097152), and W129's
  guard xsa diff uses its older base `463d9252`. See `w129_recheck_summary.json`.
- **Guard:** raw `path_unification_guard.py --report` gives `by_class
  {i:134, ii:146, iii:370, unregistered:0}`, `forbidden_count 370`; all 370 class-iii
  hits are exact W101/W104 baseline matches, 0 unmatched, 0 new token/XSTK2-module hits,
  `effective_forbidden = 0` under the existing operator-approved narrow W104 exception.
  New/changed gate files are outside the guard product scan roots and were separately
  grepped for forbidden sharded-ordering patterns (0 hits). Product source diff vs
  `abdd16df` for `xsa` is empty. Raw report hash differs from the W126/W127/W128 receipt
  baseline because main moved (wave-1/wave-2 product commits) before this lane.

---

## 3. 1 TB projections (exact bytes; `N = 245,114,326,870 = 10 x 100 GB N`)

Geometry: `bits_n = 38`, `pos_width = lf_width = 5 B`, full-mode buckets `B = 4096`,
`shift = 26`, `rows_per_bucket = 67,108,864`, `n_buckets = 3653`, `packed64 = true`,
`entry_bytes = 8`; `N` is 11.0 % below the `2^38` width boundary.

| Item | Formula | Bytes | TB / GiB |
|---|---:|---:|---:|
| LF extent | `5N` | 1,225,571,634,350 | 1.2256 TB |
| Q | `3N` | 735,342,980,610 | 0.7353 TB |
| Rank buckets (full) | `8N` | 1,960,914,614,960 | 1.9609 TB |
| **Order-lite scratch peak** | `8N` | **1,960,914,614,960** | **1.961 TB** |
| **Full scratch peak** | `16N` | **3,921,829,229,920** | **3.922 TB** |
| Decode ping-pong | `6N` | 1,470,685,961,220 | 1.471 TB |
| Permutation bitmap (legacy `--cycle-check bitmap`) | `N/8` | 30,639,290,859 | 28.54 GiB |
| Bucket writer buffers (full, in credit) | `3653 x 256 KiB` | 957,612,032 | 0.892 GiB |
| Container projection | wavelet + samples + docs/C/tables | 621,774,864,683 | 0.622 TB |
| 17-bit packed S tape (oracle option, not implemented here) | `17N/8` | 520,867,944,599 | 0.521 TB |

Memory (unchanged hard caps): default credit 24 GiB (`25,769,803,776 B`) <= 32 GiB
hard process RSS (`34,359,738,368 B`); tree RSS ~26 GiB <= 256 GiB (`274,877,906,944 B`).
With orbit check the accounted peak is ~25.625 GB full / ~25.625 GB order-lite (order-lite
gives the freed bucket-buffer credit to the LF cache; <= 24 GiB credit). Legacy bitmap
would charge 31.605 GB > 24 GiB and refuse `W128_VERIFIER_CREDIT_REFUSED
what=permutation_bitmap`; raising to 32 GiB would risk the 32 GiB RSS cap.

Wall (linear 10x of the measured 100 GB container; **optimistic**): measured 100 GB total
63,581.9 s, `lf_traversal` 41,421.5 s (9.246B hits / 15.361B misses = 62.42 % miss at
2,014 ns/miss measured from the W128 A10 8 GiB run), `lf_build` 1,200.6 s,
`wavelet_decode` 249.4 s, `wavelet_check` 5.2 s, `sample_order_certificate` 145.1 s,
`order_certificate` 16,895.1 s, unallocated remainder 3,646.5 s.

| Lane | 1 TB projection (optimistic) | vs 86,400 s cap |
|---|---:|---:|
| Order-lite stage sum (no full order) | 430,219 s = **4.98 days** | 4.98x over |
| Order-lite incl. measured overhead remainder | 466,684 s = **5.40 days** | 5.40x over |
| Full W128 linear | 635,819 s = **7.36 days** | 7.36x over |
| NVMe miss sensitivity: 40 % misses @ 50 us | ~5,006,726 s ≈ **57.9 days** | uncalibrated risk |

The 1.2256 TB LF extent exceeds a 512 GiB cgroup page cache; the cached-pread model above
is not a feasibility claim. A cgroup-constrained calibration run is requested before any
wall cap is fixed.

Free space / placement (live statvfs captured in `1tb_verifier_profile.json`; post-build
nvme2 assumption 4.5–4.9 TB free, 0.622 TB container retained):

| Gate | Formula | Required free |
|---|---|---:|
| Order-lite scratch only (1.10x) | `ceil(8N x 1.10)` | 2,157,006,076,456 B (2.157 TB) |
| Order-lite container + scratch (1.10x) | `ceil((0.622 TB + 8N) x 1.10)` | 2,840,958,427,608 B (2.841 TB) |
| Full scratch only (1.10x) | `ceil(16N x 1.10)` | 4,314,012,152,912 B (4.314 TB) |
| Full container + scratch (1.10x) | `ceil((0.622 TB + 16N) x 1.10)` | **4,997,964,504,064 B (4.998 TB)** |

- Order-lite clears 4.5–4.9 TB with 1.66–2.06 TB margin.
- Full combined 4.998 TB exceeds the 4.5–4.9 TB post-build assumption (by 0.098 TB at
  4.9 TB; 0.498 TB at 4.5 TB) and needs an explicit per-device placement/accounting
  decision (container on nvme1, scratch on nvme2, or >= 5.0 TB free guaranteed).
- `/tmp` is never used; **operator placement decision (2027-01-02):** 1 TB build
  scratch/output/logs/results and verifier scratch may live under both
  `/mnt/nvme1n1/erikg` and `/mnt/nvme2n1/erikg`; the runner/verifier preflight
  records per-device 110% free-space requirements and live statvfs for both
  filesystems. Paths outside the two allowed roots (including other users'
  directories) remain refused; scratch/output must stay disjoint.
- Verifier scratch cap would need amendment from 400 GiB to >= 2.16 TB scratch-only /
  2.84 TB combined for order-lite (>= 4.32 TB / ~5.0 TB for full); no cap is relaxed here.

---

## 4. Decision request for operator / Emender (`decision_request.json`)

1. **D1 certificate scope:** approve `order-lite` + mandatory reconstructed-S oracle digest
   binding as the 1 TB verifier certificate scope (recommended least-risk), or require
   full W128 with amended caps, or open a new external-memory full-order verifier lane.
   The replacement theorem must be accepted under XSTK2 orientation: LF build proves
   bijection; a single N-cycle orbit from TERM plus reconstructed S == independent oracle
   token stream implies the reconstructed order is the true suffix order, with all 1/64 SA
   samples and the sample-order certificate retained. Strength lost: explicit all-(N-1)
   adjacent-rank order + LCP proof.
2. **D2 cap profile:** approve a versioned 1 TB verifier profile — credit 24 GiB, process
   RSS <= 32 GiB, tree RSS <= 256 GiB, scratch cap >= 2.16 TB scratch-only / 2.84 TB
   combined (order-lite), wall cap fixed only after calibration.
3. **D3 free space/placement:** decide per-device accounting/placement; order-lite combined
   2.841 TB clears 4.5–4.9 TB; full W128 combined 4.998 TB is excluded without >= 5.0 TB
   free or container/scratch on separate devices. **Placement roots decided
   (2027-01-02):** both `/mnt/nvme1n1/erikg` and `/mnt/nvme2n1/erikg` are
   operator-approved for 1 TB build scratch/output and verifier scratch; the
   still-open part of D3 is the per-device accounting for full W128 combined
   4.998 TB.
4. **D4 FD limit:** if full-scope buckets are ever authorized at 1 TB, approve soft
   `RLIMIT_NOFILE >= 4096` (3653 bucket files; named `W128_VERIFIER_FD_LIMIT_REFUSED`).
   Order-lite needs no raise.
5. **D5 calibration:** authorize a read-only cgroup-constrained run of the modified
   verifier on the existing 100 GB container (e.g. `memory.max` 48–64 GiB, well below the
   122.8 GB LF extent) to measure real NVMe miss latency and validate the 1 TB wall model
   before fixing a wall cap.
6. **D6 1 TB run:** separate explicit operator/Emender go-ahead required before any actual
   1 TB build/verify/query; this preflight does not authorize or imply it.

---

## 5. Explicit non-claims

No 1 TB build/verify/query/container/raw tokenization; no 100 GB gate rerun; no product
source edit; no Tier-1/Tier-2/raw/map/tokenizer mutation; no accepted receipt mutation; no
cap relaxation; no operator/Emender acceptance claimed; no 1 TB Tier-2/G4/Pile/serving/
scale claim; no push/merge.
