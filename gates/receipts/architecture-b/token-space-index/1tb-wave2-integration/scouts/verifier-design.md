# 1 TB verifier / independent-certificate design scout (read-only)

Repo: `/home/erikg/sxgc` at `6023d6c2` (main). No builds/edits/1 TB runs/asset mutation.
Scope: what independent validation/certificate is possible for a future 1 TB Pile-prefix
XSTK2 build under ~512 GiB cgroup RAM and nvme2 verifier scratch (~4.5–4.9 TB free after
a 1 TB build), using W128/W129/W130 semantics and measured 100 GB calibration.

## Files Retrieved
1. `gates/xstk2_global_verify_streaming_w128.cpp` (lines 1–75 header; 185–356 credit/scratch/block cache; 510–790 wavelet/decode; 812–990 LF/Q/buckets; 1095–1135 CLI; 1163–1390 decode/LF-traversal/buckets/bitmap; 1397–1530 Tier-1 skip/order caches/sample-order; 1530–1725 full-order certificate; 1745–1840 JSON certificate) — the existing bounded independent order verifier.
2. `gates/token_space_xstk2_100gb_gate_w130.py` (lines 400–520) — actual 100 GB certificate checks + oracle digest equality; shows what the gate accepts.
3. `gates/receipts/architecture-b/token-space-index/100gb-gate-w130/verifier_100gb.json` (measured 100 GB certificate/streaming fields) and `README.md` (build/verify/oracle measured numbers).
4. `docs/100gb-gate-preflight-plan-w129.md` (§2 verifier profile, §4 scratch/free, §5.2 verify command, §5.4 wall, §10 residual risks) — accepted 100 GB verifier profile and caps.
5. `gates/receipts/architecture-b/token-space-index/bounded-verifier-w128/README.md` (§1–4; A3/A10 exact calibration, credit/refusal semantics).
6. `gates/receipts/architecture-b/token-space-index/emender_review_w128.json` and `emender_review_w129.json` — accepted verifier scope and caveats.
7. `gates/receipts/architecture-b/token-space-index/1tb-wave1-integration/README.md` + `identity.json` — wave-1 status; “verifier decision”, 512 GiB cgroup/cap profile, wave-2 still open; no 1 TB run authorized.
8. `xsa/src/bounded.rs` (lines 196–220 S4 ledger; 1000–1065 100 GB/1 TB ledger tests) — product S4 has NO LF extent; 1 TB scratch projections.
9. `xsa/src/symbol_expansion.rs` (lines 3245–3310; 5153–5240) — L1 S4 streamed decoded-BWT SHA-256 against in-process `bwt_sha256`; `bwt_sha256` is not persisted in the container/identity.
10. `docs/xstk2-token-space-index-format-w101.md` (lines 95–135 S/R/Q invariants; 216–224 identity block; 271–291 codec-1 BWT/wavelet/SA sample members) — format contract.
11. `docs/bounded-100gb-xstk2-design-w123.md` (§6 oracle; §12 W128 addendum; §4–5 ledger/query).
12. `docs/sa_sample_density.md` (lines 1–25) — SA stride 1/64 is the format default; sample member size ~6 % of container.
13. `gates/token_space_stream_oracle_w123.py` (lines 12–55, 388–424, 497–612) — independent sidecar-free oracle semantics: 17-bit LSB-first token stream sha, u32 counts sha, 122 patterns, memory independent of N, no spool.
14. `docs/100gb-preflight-oracle-plan-w127.md` / W129 §6 — pre-registered 122-pattern oracle (`gates/receipts/.../100gb-preflight-oracle-plan-w127/predeclared_100gb_patterns.ids`, sha `d3139b30…`).
15. Live read-only `df -B1` at scout time: nvme2 avail `5,516,898,471,936 B` (≈5.52 TB), nvme1 avail `8,750,964,277,248 B` (≈8.75 TB). After a 1 TB build (S3 scratch ~2.42 TB used then removed, 0.622 TB container retained) nvme2 is projected ~4.9 TB free, consistent with the task's 4.5–4.9 TB assumption.

## Key Code / Measured Semantics

### W128 certificate components (what is proven)
- `verify_docs_tables` (`w128.cpp:437–508`): docs/token_starts tiling vs streamed `token_counts` u32 SHA-256; counts SHA must equal header `token_counts_sha256`.
- C table (`1164–1186`): monotone, `C[ALPHABET]=N`, `freq(TERM)=1`, `freq(SEP)=D`, content freq = T.
- Wavelet (`1187–1194`, `563–625`): 17-level packed rank blocks/zeros/padding invariants streamed; no mmap.
- Inverse wavelet decode (`656–785`) to external 3-byte BWT ping-pong files; `2×3N` scratch.
- LF build (`812–857`): one sequential pass over BWT writing variable 3–5 B `LF[row]=C[sym]+rank`; BWT freq checked vs C.
- LF traversal (`1243–1390`): single `N`-cycle from TERM row over bounded 4 KiB block cache; reconstructs S SHA-256; checks every 1/64 SA sample against cycle; writes reversed sequence Q (3 B/sym) and rank-range buckets; permutation bitmap `N/8` charged to credit.
- Tier-1 comparison (`1397–1450`): compares reconstructed S (via Q) to a 17-bit Tier-1 stream + SEP/doc + TERM. At 100 GB `--skip-tier1-compare` is used because no Tier-1 stream exists.
- Sample-order certificate (`1478–1520`): consecutive sampled ranks strictly ordered via LCP on Q.
- Full-order certificate (`1521–1725`): all `N-1` adjacent ranks strictly ordered + LCP summary on Q, via `8N` rank buckets and `positions_array`.
- Output JSON (`1745–1840`) with `streaming` credit/scratch accounting.

### It is a bounded-independent verifier, not a whole-N RAM verifier
- All memory charged to `--credit-bytes` (default 24 GiB; refusal `W128_VERIFIER_CREDIT_REFUSED`); hard process RSS cap 32 GiB, tree RSS 256 GiB (`emender_review_w128.json`, W129 §2/§5.3).
- At 100 GB measured (`100gb-gate-w130/verifier_100gb.json`): N=24,511,432,687, credit 24 GiB, accounted 25,623,000,646 B, peak RSS 25,592,520,704 B, scratch peak 392,182,922,992 B (365.25 GiB), wall 63,581.9 s:
  - `lf_traversal` 41,421.5 s, LF cache 9.25B hits / 15.36B misses (62.7 % miss); ~0.43 µs/step base + ~2.014 µs per LF-cache miss.
  - `lf_build` 1,200.6 s; `wavelet_decode` 249.4 s; `wavelet_check` 5.2 s; `order_certificate` 16,895.1 s (full); `sample_order_certificate` 145.1 s; `rank_buckets` 731, entry 8 B.
  - Scratch components at 100 GB: LF 122.80 GB + Q 73.68 GB + buckets 196.48 GB = 392.96 GB = **16N**.

### Current 1 TB projections (N=245,114,326,870, 10× the 100 GB build; from `xsa/src/bounded.rs:1039–1062` and W128 formulas)
Exact byte widths: `lf_width = pos_width = 5` (N < 2³⁸ = 274.9e9 → 11 % headroom before width/packed64 changes); `packed64` true at 1 TB because `shift(26)+bits_n(38)=64`; `n_buckets = 3653` (B capped at 4096, `MAX_BUCKET_ROWS=2^25`); `rows_per_bucket=2^26`.

| Component (1 TB) | Formula | Bytes | TB |
|---|---:|---:|---:|
| LF extent | 5N | 1,225,571,634,350 | 1.2256 |
| Q | 3N | 735,342,980,610 | 0.7353 |
| rank buckets | 8N | 1,960,914,614,960 | 1.9609 |
| **W128 scratch peak (traversal)** | **16N** | **3,921,829,229,920** | **3.9218** |
| W128 decode ping-pong | 2×3N | 1,470,685,961,220 | 1.4707 |
| LF+BWT coexist (reduced/no buckets) | 8N | 1,960,914,614,960 | 1.9609 |
| LF + cycle bitmap (fused decode→LF) | 5N+N/8 | 1,256,210,925,209 | 1.2562 |
| permutation bitmap alone | N/8 | 30,639,290,859 | 0.0306 |
| 17-bit packed S tape | 17N/8 | 520,867,944,599 | 0.5209 |
| container projection | wavelet 2.390625N + samples 0.125N + docs tables | ~621,774,864,683 | 0.6218 |
| wavelet member | 17(N/8 + (N/512)·8) | 585,976,437,891 | 0.5860 |
| SA samples member 34 | ceil(N/64)·8 | 30,639,290,896 | 0.0306 |

1.10× free-space gates:
- Full W128 scratch only: `ceil(3.9218e12 × 1.10) = 4.3140 TB`.
- Full W128 container+scratch: `ceil((3.9218+0.6218)e12 × 1.10) = 4.9980 TB` → exceeds the task's 4.5–4.9 TB nvme2 free assumption by 0.10–0.50 TB (matches quoted “~5.0 TB” failure). Scratch-only fits 4.5–4.9 TB only if the 0.622 TB container is on nvme1 or the gate is split per device; even then margin is 0.19–0.59 TB.
- Order-lite scratch 8N: 1.10× = 2.157 TB; +container 1.10× = 2.841 TB → comfortable inside 4.5–4.9 TB.
- Fused order-lite 5N+N/8: 1.10× = 1.382 TB; +container 1.10× = 2.066 TB.
- Structural decode only 2×3N: 1.10× = 1.618 TB; +container 1.10× = 2.302 TB.

### Critical 1 TB blockers in unmodified W128 found by inspection
1. **Credit refusal at 24 GiB due to permutation bitmap.** `w128.cpp:1285–1288` charges `N/8 = 30.64 GB (28.54 GiB)` to `--credit-bytes`; plus bucket writer buffers `3653 × 256 KiB = 0.958 GB` (`1273–1283`), Q buffer, C/clookup. Default 24 GiB (25.77 GB) < ~31.6 GB → runtime `W128_VERIFIER_CREDIT_REFUSED what=permutation_bitmap`. This was invisible at 100 GB (bitmap only 3.06 GB).
2. **FD limit.** Full mode opens all `n_buckets=3653` scratch files at once before traversal (`w128.cpp:1275–1283`); default `RLIMIT_NOFILE` (commonly 1024) would fail; the gate must raise it or lazily open/batch.
3. **Credit 32 GiB does not cleanly rescue full W128.** Bitmap 30.64 GB + bucket buffers 0.958 GB leaves only ~2.5 GiB for LF cache at 32 GiB credit, and measured 100 GB RSS/accounted are nearly equal (25.59/25.62 GB), so 32 GiB credit likely breaches the 32 GiB hard process-RSS cap.
4. **`--skip-tier1-compare` reports `sequence_matches_tier1_stream: true` hardcoded** (`w128.cpp:1397–1400, 1781–1783`) even though no comparison happened. The gate (`100gb_gate_w130.py:460–510`) checks order/LF/samples and separately oracle meta digests vs the container header, but **never compares reconstructed S to an independently derived token stream**. At 100 GB the only content linkage is header `token_id_stream_sha256` (product claim) vs oracle digest.
5. **Scratch and wall caps:** 400 GiB verifier scratch cap exceeded 9.8× (3.922 TB); 86,400 s verifier wall exceeded by ~6–7× (projected 6–7 days).

### 1 TB wall projection (optimistic, using measured 2.014 µs/miss)
Linear 10× from 100 GB measured numbers (N=10×, same miss fraction 62.7 %, same 2.014 µs/miss and 0.43 µs/step base):
- `lf_traversal`: 245.1e9 × (0.627×2.014e-6 + 0.43e-6) ≈ 414,500 s (4.80 days) — includes bucket appends (in full mode) and SA-sample reads.
- `lf_build` ~12,000 s; `wavelet_decode` ~2,500 s; `wavelet_check` ~52 s.
- full `order_certificate` ~169,000 s (10× 16,895 s; total LCP ~1.7e14 symbols at ~697 avg LCP/pair) plus bucket read/position map ~38,000 s.
- `sample_order_certificate` ~1,450 s.
- Total ≈ 6.4e5 s ≈ 7.4 days; matches the quoted “6–7 days”.
**But this is optimistic:** it assumes every LF pread costs ~2 µs, which at 100 GB is page-cache service (the 122.8 GB LF extent fits in the 1 TB host page cache). At 1 TB the 1.225 TB LF extent exceeds a 512 GiB cgroup (≈460 GiB effective cache after the 24 GiB user cache); a large fraction of the 245 B random 4 KiB preads must hit NVMe (tens of µs each). A 50 µs NVMe miss over ~40 % of steps alone gives ~5e6 s (~2 months). Likewise the 735 GB Q at 1 TB no longer fits page cache, so the 1.69e5 s order-certificate estimate can multiply several-fold. **Wall at 1 TB is not trustworthy until measured under the real cgroup memory.max.**

## Options Evaluated (resources at 1 TB, strength, approval)

### A. Full W128 amended (same certificate as 100 GB)
- Memory: 24 GiB credit **only after removing/replacing the permutation bitmap** (see fix below); otherwise ≥32 GiB credit and RSS-cap amendment. Hard RSS 32 GiB / tree 256 GiB otherwise fine under 512 GiB cgroup.
- Scratch: 3.922 TB peak (LF 5N + Q 3N + buckets 8N); 1.10× scratch = 4.314 TB; container+scratch 1.10× = 4.998 TB. Needs verifier scratch cap amended from 400 GiB to ≥4.0 TB (planning ≥4.5 TB), and explicit free-space/placement rule (container on nvme1 or free ≥5.0 TB).
- Wall: ≥6–7 days optimistic, NVMe risk could be much worse; needs verifier wall cap extension beyond 86,400 s and mandatory cgroup calibration.
- Strength: strongest; identical fields to accepted 100 GB certificate (full N−1 adjacent order + LCP, sample-order, LF single cycle, all SA samples, wavelet/C invariants, docs tiling). Still lacks direct reconstructed-S↔oracle-stream binding unless the linkage fix is added.
- Approval: operator amendment of 1 TB verifier profile caps + Emender review; likely rejected as “least risk” due 3.92 TB scratch/FD/deadline and multi-day wall.

### B. Recommended: order-lite / oracle-bound bounded certificate (“W128-R”)
Drop the full all-(N−1) adjacent-rank/LCP order certificate and its rank buckets (`8N = 1.961 TB`) and full-order compare (`~1.7e5 s`); keep wavelet/C invariants + external BWT decode, LF build + single-cycle traversal, reconstructed S digest, all 1/64 SA samples vs LF cycle, Q + sample-order certificate (optional, no extra peak scratch), and add the missing **independent S binding**.
- Memory: after replacing the `N/8` permutation bitmap with an O(1) orbit-length check, ~24 GiB credit suffices (LF cache ~23 GiB), RSS ~24 GiB, tree ~26 GiB. Without the fix, 32 GiB credit/RSS amendment needed.
- Scratch: peak `8N = 1.961 TB` (BWT+LF coexist during LF build; LF+Q during traversal). 1.10× scratch = 2.157 TB; container+scratch 1.10× = 2.841 TB → fits 4.5–4.9 TB nvme2 with 1.7–2.1 TB margin. Needs verifier scratch cap amended 400 GiB → ≥2.2 TB. (Optional further reduction to `5N+N/8 = 1.256 TB` by fusing final wavelet decode into LF construction; requires a new parallel prefix-stitch in the verifier and adds implementation risk.)
- Wall (optimistic): traversal ~4.8 days + lf_build 12 ks + decode 2.5 ks + stream-digest compare ~1–3 ks + sample-order ~1.5 ks ≈ **~4.9–5.2 days**; still >86,400 s cap and still subject to the NVMe-miss risk above. So even order-lite requires a wall amendment/calibration; it does not fit 24 h.
- What is proven:
  1. container open/member SHA-256 + logical index hash, docs/token_starts/counts tiling;
  2. C/wavelet invariants, inverse decode BWT;
  3. LF is a bijection (histogram/C check + rank construction) and has one N-cycle from TERM (orbit length N; O(1) check replaces the bitmap);
  4. reconstructed S (via LF) matches the independent oracle's `token_id_stream_sha256` (17-bit LSB-first content ids, no SEP/TERM; oracle also provides `token_counts_sha256`), plus SEP-after-every-doc/TERM-last tiling;
  5. all 1/64 SA samples equal LF-cycle positions; sampled-rank adjacent order holds (if sample-order kept);
  6. mandatory 122-pattern oracle query answers/digests equal container answers/identity.
- Strength lost: explicit all-(N−1) adjacent-rank strict-order + LCP certificate and the full-rank order summary. Replacement relies on the standard theorem that a unique-sentinel BWT with a single-cycle LF is a valid BWT (so with reconstructed S equal to the independently tokenized S, the rank order is the true suffix order, and the 1/64 SA samples are true SA positions). This theorem must be reviewed/approved by Emender under the XSTK2 orientation (`R=reverse(S)`, `Q=rotate_left(R,1)`, TERM unique but numerically largest; see `format-w101.md:100–120`). It also removes the existing redundant-but-independent Q-based order cross-check; if Emender wants belt-and-suspenders, keep sample-order (cheap) and/or a pre-registered random-rank order sample (needs a new check but no buckets).
- Approval: Emender scope acceptance (reduced order certificate + theorem), operator 1 TB verifier profile caps (credit/RSS unchanged 24/32 GiB; scratch cap ≥2.2 TB; wall cap extended; free gate per device), and separate operator go-ahead for calibration/1 TB.

### C. Scoped structural + oracle only (no LF traversal)
- Keep: container/header/member hashes, docs/token_starts/counts tiling, C/wavelet invariants, streamed decoded-BWT digest (if a trusted digest exists), SA sample structural checks, and full sidecar-free 122-pattern oracle (digests + answers + query parity).
- Resources: oracle 100 GB measured 2,079.684 s at 64 workers/384 chunks (W130 README; W129 A10 135.3 s at 96 workers); 1 TB linear ~20,800 s (~5.8 h), memory independent of N (100 GB parent 1.1 GB / child 1.8 GB; 1 TB doc_count 10× adds ~0.65 GB), scratch 0, no spool. Structural checks ~minutes; optional BWT decode adds 2×3N=1.471 TB scratch, ~2.5 ks decode + ~1–1.5 ks SHA pass. Total wall ~6–8 h, scratch ≤1.62 TB (1.10×), memory few GiB → fits 512 GiB, 4.5–4.9 TB free (with scratch cap amendment ≥1.7 TB if decoding), and ~24 h.
- What is proven: oracle token stream/counts digests and 122 query answers are independently correct and equal container header/query outputs; container structure (wavelet rank blocks/zeros/padding, C monotonicity/frequencies, docs tiling, SA sample count/range) is valid.
- Strength lost: **no independent proof of global suffix order, LF cycle, SA sample positions, or that the BWT/wavelet encodes the oracle token stream in suffix order**. The only BWT↔S linkage is the product's own S3/S4 `bwt_sha256` check (`symbol_expansion.rs:3245–3310, 5237–5271`), whose digest is **not persisted in the container/identity** (only an in-process field; compiler warns “field bwt_sha256 is never read”), and the product header digests. This is not a full independent order certificate; Emender acceptance would be required explicitly for a reduced validation scope. Should not be presented as equivalent to W128.

### D. Non-options / traps
- **“Full adjacent-order certificate on Q without LF”**: not feasible as stated. Q is produced by the LF cycle traversal, and rank positions come from the LF cycle; without LF you only have the stored 1/64 SA samples, so you can at most check consecutive sampled ranks against an independently built S tape (see E).
- **Tier-1 sampling instead of digest**: strictly worse than the oracle 17-bit token-stream digest, which the oracle already computes in one streaming pass with bounded memory. Sampling only gives probabilistic coverage; full 17-bit digest equality from reconstructed S is cheap (~one streaming pass over Q/735 GB) and deterministic.
- **Sharded verification**: forbidden by architecture (`format-w101.md:53–55, 124–130`; design confirmation `index_object_model`): one global order, no semantic shards/per-shard TERM/index. Internal rank buckets are I/O locality only, not semantic shards.
- **Full direct-SA oracle at 1 TB**: infeasible under 512 GiB/scratch/time; suffix array/text alone ≥1.7 TB scratch and multi-day+ construction; module docs already state full all-N direct-SA oracle infeasible at 100 GB (`w123-design §6`).
- **Streamed decoded-BWT digest vs `S3 bwt_sha256` as an independent certificate**: cannot be checked by an independent verifier today because `bwt_sha256` never leaves the build process/receipt; adding it to the manifest/receipt still makes it product-derived, not oracle-derived, unless an independent tool computes BWT from the oracle S (not feasible at 1 TB).
- **Pointer chasing alternatives**: materializing LF (38-bit permutation, ≥4.75 B/row ≈1.165 TB) is irreducible; random cycle traversal is latency-bound. On-the-fly LF via container wavelet rank blocks costs ~17 random reads/step over a 521 GB bitvector extent (worse). External-memory pointer jumping/order computation is O(N log N) sequential passes: ~38 × (5N read + 5N write) = ~93 TB IO, scratch ~10N=2.45 TB, maybe ~1–2 days at 1–3 GB/s with substantial new validation risk; only worth a research prototype if Emender insists on full order within a tighter wall.

### E. Cheap complement if stronger sampling is wanted (not a substitute per se)
Independent oracle emits the 17-bit S tape (`17N/8 = 520.9 GB` scratch; 1.10× = 573 GB) and a streaming sample checker compares container SA sample positions (member 34, 1/64 ranks) for strict suffix order on oracle S. 1 TB sampled pairs 3.83e9; 100 GB sample-order measured 145 s; at 1 TB ~1.5–5 ks, random reads on 521 GB tape (cache/depth issues). Proves 1/64 sampled order against independent S, but still no full-rank order and no BWT↔S binding. Probably not worth building unless the oracle is already being extended for the S-tape variant.

## What requires Operator / Emender approval (decision request)
1. **Certificate scope for 1 TB** — accept order-lite (B) with theorem-based replacement of the all-(N−1) order certificate and mandatory oracle-digest binding of reconstructed S, or require full W128 (A) / a new external-memory order verifier (D) before any 1 TB verification is authorized. This is the primary Emender decision.
2. **Versioned 1 TB verifier cap profile** (separate from product build caps):
   - credit: 24 GiB preferred (requires bitmap replacement); if not, 32 GiB credit + hard RSS cap amendment;
   - scratch cap: correct value depends on lane (order-lite ≥2.2 TB; full ≥4.32 TB scratch-only / ≥5.0 TB combined);
   - wall cap: extension beyond 86,400 s for any LF-walk certificate (minimum ~5 days optimistic; calibration required before fixing a number); structural+oracle lane fits <24 h;
   - free-space gate: explicitly decide per-device accounting and whether the 1.10× formula applies to container+verifier scratch combined (full W128 fails 4.998 TB vs 4.5–4.9 TB; order-lite passes 2.841 TB); placement (container nvme1 vs scratch nvme2).
   - `RLIMIT_NOFILE` allowance (≥4096) if full-mode buckets are ever used.
3. **Pre-run cgroup calibration authorization**: run the modified verifier (or current W128 on the existing 100 GB container) read-only under a cgroup `memory.max` well below the 122.8 GB LF extent (e.g., 48–64 GiB) to measure real NVMe miss latency and extrapolate/validate the 1 TB wall model; this is a read-only gate run but changes the measurement profile, so record as a lane.
4. **Format/identity additions if any**: a manifest/receipt field for an independent BWT digest or a reverse-order token digest would be a format/receipt change needing operator approval (not needed for lane B: the oracle already supplies `token_id_stream_sha256`; the verifier just needs to compute the same digest from reconstructed S).
5. **Coupling**: 1 TB product build (S3 1 TB scratch 2.421 TB, S4 2.090 TB; both >256 GB cap; wave-2 and cap profile and 512 GiB cgroup/no-swap enforcement are still open per `1tb-wave1-integration`) requires its own operator go-ahead. Verifier lane should be approved as preflight/adaptation only, no 1 TB run implied.

## Recommended concrete implementation lane
Open a gate-only lane (e.g., **1TB-verifier-w13x**, no product source edit) with four deliverables:
1. **Verifier fixes (low risk, useful even for 100 GB):**
   - Replace `N/8` permutation bitmap with an O(1) orbit-length check from the TERM row: LF construction already proves LF is a bijection (each `C[s]..C[s+1]` value used once because histogram == C), so the orbit from TERM has length N iff LF is a single N-cycle; refuse early on return-to-start before N or non-closure at N. Removes 30.64 GB charged memory at 1 TB and restores the 24 GiB credit/32 GiB RSS profile.
   - Add independent S binding: during the Q/traversal streaming pass, pack reconstructed content token ids LSB-first 17-bit (skip SEP/TERM, verify SEP after every doc via counts/tiling, TERM last) and hash to the exact oracle `token_id_stream_sha256`; compare against oracle meta and container identity. Stop emitting hardcoded `sequence_matches_tier1_stream: true` when `--skip-tier1-compare` is set; emit explicit `reconstructed_s_digest` + `matches_oracle_token_stream` fields. This closes the current 100 GB linkage gap and makes the order-lite theorem sound.
2. **`--certificate-scope order-lite` mode** (new flag or sibling binary): skip rank-bucket creation and full adjacent-order/LCP certificate; keep wavelet/C invariants, decode/LF build/orbit check, reconstructed-S digest, all SA sample checks, and sample-order certificate (Q kept; peak scratch 8N=1.961 TB; no extra peak vs decode-to-LF). Document exact field-set delta vs full W128.
3. **Calibration + preflight (read-only):** A3 + A10 + existing 100 GB container run with the modified verifier to prove exact equality on retained fields (order-lite should reproduce the 100 GB A3/A10 sequence/LF/sample/sample-order fields); measure a cgroup-constrained run to price NVMe miss latency; write a `1TB-verifier-profile.json` with exact 1 TB scratch/memory/wall projections and fail-closed refusals (including credit, FD, free-space).
4. **Decision receipt:** present (B) order-lite + oracle digest as recommended least-risk certificate; state explicitly that full W128 at 1 TB needs ≥4.3 TB scratch, ≥5–7+ days wall, bitmap/credit fix, FD fix, and free-space amendment, and that no independent full-order certificate fits ~512 GiB/24 h without a new external-memory algorithm. Ask operator/Emender to approve or reject reduced scope and cap profile before any 1 TB build/verify launch.

## Open questions / residual risks
- Correctness of the single-cycle-LF theorem under XSTK2’s reversed/cyclic orientation and numeric-order C table (TERM unique but largest) must be confirmed by Emender before dropping the explicit order certificate.
- 1 TB wall is dominated by random LF traversal and is highly sensitive to whether the verifier’s cgroup page cache can hold the 1.225 TB LF extent; the 6–7 day projection assumes ~2 µs cached preads and may be optimistic by 10×+ if NVMe misses dominate.
- N is close to the 2³⁸ width boundary (245.1e9 vs 274.9e9, 11 % headroom): crossing it changes `bits_n` to 39 and `packed64` to false (9 B bucket entries), increasing scratch; also verify the actual 1 TB prefix N against the projection before freezing budgets.
- SA sample member 34 is 1/64 stride; order-lite only checks sampled ranks (plus LF orbit). Any corruption strictly between sampled ranks that preserves symbol counts, LF cycle and reconstructed S digest is extremely unlikely but the explicit full-order proof is gone.
- Oracle at 1 TB reads/tokenizes the full raw prefix; 5.8 h linear projection is based on 100 GB 2,079.7 s at 64 workers (shared-host loadavg and raw hashing variance).
- Current `df` shows nvme2 5.52 TB free; the task’s 4.5–4.9 TB assumption is appropriate post-build/conservative. If 5.0+ TB free is guaranteed at verify start, full W128’s combined 4.998 TB gate is borderline-passing, but caps/wall still block it.

## Start Here
Open `gates/xstk2_global_verify_streaming_w128.cpp` lines 1240–1550 (bucket sizing/open FDs, bitmap charge, LF traversal, order-cache reservation) and `gates/token_space_xstk2_100gb_gate_w130.py:440–520` (what the gate actually checks and what it does not) before touching anything; those two ranges contain every blocker and the exact certificate delta needed for the recommended lane.
