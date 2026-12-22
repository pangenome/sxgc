# W123 — bounded 100GB global XSTK2 design and preflight (NO 100GB build)

- **Lane:** W123. Base SXGC main `0b61319c33746902d064f646819dd438d218118f` (W122 A10 10GB scoped acceptance
  `emender_review_w122.json` + W123 lane opening). Isolated worktree, one
  writer; no push/merge; **no product source/default/flag edits**; no 100GB
  token build; no 100GB XSTK2 container; no Tier-1/Tier-2/raw/map/tokenizer/
  canonical/historical-receipt mutation.
- **Authorization boundary:** the 100GB build is **NOT authorized and NOT
  launched** in W123. This receipt is a design + bounded read-only preflight
  only. A **separate operator go-ahead is required** before any actual 100GB
  build. No 100GB acceptance or "ready to run" claim is made.
- **Governing docs:** `docs/token-space-index-charter.md`,
  `docs/xstk2-token-space-index-format-w101.md`,
  `docs/xstk2-container-w103.md`, `docs/xstk2-product-w104.md`,
  `TAPE_VISION.md`, `MACHINE_LAW.md`, `docs/bounded-100gb-xstk2-design-w123.md`.
- **Provisional caps** (`emender_review_w122.json` next_step_100gb):
  XSTK2 <= 80,000,000,000 B; scratch/order+metadata <= 256,000,000,000 B;
  peak build/query RSS <= 256 GiB (274,877,906,944 B);
  build wall <= 86,400 s.

## 1. Deliverable summary

| Item | Result |
|---|---|
| Bounded-memory/streaming 100GB design (one generic SymbolTape path, no shards/sidecar) | `memory_ledger.json`, `docs/bounded-100gb-xstk2-design-w123.md`, `design_confirmation.json` |
| Canonical 100GB raw/map/tokenizer/frozen-oracle asset verification (read-only) | `assets_verified.json`: raw 100,000,000,000 B sha `de79fe96057b…` verified; map/tokenizer/frozen oracle hashes verified |
| Expected doc/token/symbol counts + projections | `projections.json`: D 16,119,767; tokens ~24,543,732,330; N ~24,559,852,098; XSTK2 ~62.31 GB |
| Sidecar-free independent streaming exact global oracle pre-registered + calibrated vs A3/A10 frozen oracles | `predeclared_patterns.json` (122 patterns, sha256 `ad58040ead0fd89a…`), `oracle_calibration.json` |
| Current-engine fail-closed evidence under cap arithmetic | `caps_and_failclosed.json`: 24N = 589,436,450,352 B > 64 GiB cap; 8N = 196,478,816,784 B > 32 GB cap; unit tests pass |
| One-global-law / path-unification guard evidence | `path_unification.json`: whole-product raw sha `61a640abdb828637…` identical to W120/W121/W122 baseline; effective forbidden 0 under existing narrow W104 exception; design confirmation valid; product source unchanged |
| Tier-2 oracle_only / no-mutation evidence | `tier2_oracle_only.json`, `no_mutation.json`: snapshots identical, no mutation |
| No 100GB output/container | `no_100gb_output.json`: no large XSTK2 exists |
| Receipt MANIFEST | `MANIFEST.sha256`, `MANIFEST.verify.json` (all hashes verified) |

## 2. Bounded design at a glance (100GB projections, formula ledger in `memory_ledger.json`)

Current engine (source-derived and linear W122 A10 calibration) **cannot** meet
the provisional caps:
- `run_pfp_chain` charges `24*N` naming workspace = **589,436,450,352 B**
  vs the 64 GiB cap and `8*N` scratch = **196,478,816,784 B**
  vs the 32 GB A10 cap -> fail-closed `TOKEN_SPACE_EXPANSION_WORKSPACE_REFUSED`
  at projected N = 24,559,852,098 **after**
  `index_order_tape()` has already allocated a 4N copy (documented; the design
  moves all charges ahead of any O(N) allocation).
- Linear W122 A10 peak build tree RSS projection: **817.8 GB**
  (ratio 2.975x the 256 GiB cap);
  scratch linear projection 126.9 GB;
  query max RSS linear projection 127.9 GB
  (ratio 0.465x).

Design ledger (streaming, fixed-credit, charged-budget; one global path):
- design scratch peak **209.1 GB** (S4_global_bwt_wavelet_index;
  cap 256.0 GB, ratio 0.817x,
  headroom 46.9 GB);
- design resident (RSS) credit ceiling **32 GiB** per stage
  process (cap 256 GiB, projected tree <= ~96 GiB);
- XSTK2 projection **62.31 GB** (cap 80 GB, ratio 0.779x,
  headroom 17.7 GB);
- wall projection **32,368 s** (9.0 h; cap 86,400 s, ratio 0.375x,
  headroom 54,032 s);
- query open streaming projection **62.6 GB**
  (<= 256 GiB cap; ratio 0.228x); open validation projected
  ~384 s; direct `--op query` spans are on-demand
  re-tokenization (A10 measured 21.2-21.3 min per 86-pattern invocation);
  **no serving claim**.

Stage mechanics: (S1) streaming tokenize -> packed tape + sequential reverse
Q.ids with exact identity hashes; (S2) fixed-credit PFP parse/lift with charged
external tails and MAP_SHARED columns; (S3) streaming stable MSD distribution
owned-offset expansion preserving position-sorted groups, global 64-bit bases,
sequential BWT/SA-sample emit; (S4) streaming 17-level global wavelet; (S5)
streaming container pack/publish; query open streams the container/members.
All thresholds fail closed with named refusals and numbers before allocation.

## 3. Streaming oracle pre-registration and read-only calibration

Pre-registered pattern set: **122 unique patterns**
(union of frozen A10 Tier-2 42 + A10 depth sample 40 + W119 shallow-wide/SEP 7 +
A3 frozen expected 20 + A3 depth/SEP 18), canonical pattern-list sha256
`ad58040ead0fd89ad9bc310e6cfd019aa1f9254217e493aa39e3ce384b127a5c`, ids file (`predeclared_100gb_patterns.ids`)
sha256 `d3139b305cc16700484cdbefb9405ff756512e2150bd3b505a2045d59a276acd`; a future 100GB run MUST use
exactly this set and ids file hash.

Oracle: `gates/token_space_stream_oracle_w123.py` (sidecar-free; raw + docs map +
pinned tokenizers 0.22.2; no Tier-1/2/index/shard read; exact UTF-8, token ID,
framing-byte and per-token byte-tiling checks; exact 17-bit stream and counts
digests; bounded per-worker memory).

| Calibration | Result |
|---|---|
| A3 full (2,209 docs) | 122/122 exact vs frozen A3 Tier-2 (read-only); token stream 17-bit sha `90aa05fe5910…` == accepted A3 Tier-1; tokens 833594; wall 1.382 s |
| A10 full (1,606,585 docs) | 122/122 exact vs frozen A10 Tier-2 (read-only); `token_id_stream_sha256 81c17b4a8c14…` and `token_counts_sha256 5c8c4f4bdeca…` == accepted A10 Tier-1; tokens 2,454,373,233; wall 170.326 s at 96 workers (loadavg 51.34 52.98 55.58 -> 103.43 83.36 67.24); parent max RSS 1,097,656 KB, child max RSS 1,832,636 KB |

The oracle was NOT run on the 100GB raw.

## 4. Explicit non-authorization

**The 100GB token build is NOT authorized and NOT launched.** No 100GB XSTK2
container was produced; no product source was changed; the 100GB oracle was not
run. Implementation of the bounded kernels and an operator go-ahead are required
before any actual 100GB build. No 100GB acceptance/readiness-to-run, G4, Pile,
serving or scale claim is made.

## 5. Receipt files

`README.md`, `identity.json`, `checks.json`, `assets_verified.json`,
`asset_snapshot_before.json`, `asset_snapshot_after.json`, `projections.json`,
`memory_ledger.json`, `caps_and_failclosed.json`, `predeclared_patterns.json`,
`predeclared_100gb_patterns.ids`, `oracle_calibration.json`,
`oracle_calibration_a3.jsonl`, `oracle_calibration_a10.jsonl`,
`oracle_calibration_a3_meta.json`, `oracle_calibration_a10_meta.json`,
`oracle_expected_frozen_tier2_a3.json`, `oracle_expected_frozen_tier2_a10.json`,
`design_confirmation.json`, `path_unification.json`, `guard_report_raw.json`,
`tier2_oracle_only.json`, `no_mutation.json`, `no_100gb_output.json`,
`logs/`, `MANIFEST.sha256`, `MANIFEST.verify.json`.
