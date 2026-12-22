# W122 — A10 10GB global XSTK2 gate on merged W120+W121 (fresh fixed binary)

- **Lane:** W122. Base SXGC main `c734a484` (merged W120 A10 Tier-1 manifest
  `map.path` fix + W121 bounded/charged A10 PFP naming-workspace fix). Isolated
  worktree, one writer; no push/merge; no product source/default/flag edits; no
  100GB token run; no A100 Tier-1 dependency; no Tier-1/Tier-2/raw/map/container
  mutation (Tier-2 oracle_only/read-only); no G4/Pile/serving/scale claim.
  **Acceptance is NOT claimed; Emender/operator review required.**
- **Clean build:** fresh release `cargo build --release --locked --offline`
  from `c734a484` while the worktree was clean (build-time
  `git.status` empty, `dirty=false`), wall 308.69 s.
  Binary `/home/erikg/worktrees/sxgc/pi-worktree-204f833d-4f86-4996-bc80-51bc20d4ed91-s0-0/xsa/target/release/xsa` sha256 `c45636ddaa990197c431c773a1d4ad833675d28deeab8808d1d76a453fad21d4` (84,518,720 B).
- **Embedded tool bundle:** verified from the fresh binary's verified tool
  cache `~/.cache/xsa/e752e06e2ba0a3be11733bc5aeff267dc10992518ac3d14e832d6baca687a5a6` — bundle id == sha256(MANIFEST),
  MANIFEST git `{'dirty': False, 'sha': 'c734a484841011076f7de6d1d1e97bbe1c9e7fd1'}`, source-tree digest
  `d1a8f3b1a20cdfbc2bcdb678c1a60588426f4153f85333fb678ceb3386282498` recomputed from the checkout,
  49 embedded files sha256-verified (`pfp_parse`
  `77827c23b309…`, `pfp_lift` `bb8840e48a50…`).
- **Approval:** `gates/receipts/architecture-b/token-space-index/emender_a10_global_gate_approval_w119.json`
  (sha256 `cb9d614400eed8c1734ec8740ec9541c9fb1129b32a5413e6fa8202ac47d615b`), caps XSTK2 <= 8,000,000,000 B,
  scratch/order+metadata <= 32,000,000,000 B, peak build RSS <= 128 GiB, build
  wall <= 6 h, query RSS <= build cap, honest query latency.
- **Run provenance:** the four A10 10GB builds, the independent verifier and the
  three direct mode-2 query sets were produced in the first W122 attempt on
  this binary and fresh work dir (`logs/failed_attempt_1_gate.log`) and
  SHA-reused after the harness corrected the mode-3 `query` invocation to pass
  the read-only accepted A10 Tier-1 manifest. The first attempt's mode-3
  direct query refusal is preserved unchanged in
  `logs/failed_attempt_027_query_k16777216_validated_mode3_query.log`. Build
  logs `logs/build_*.log`, `logs/calib_*.log` and `logs/verifier_a10_k0.log`
  are from that attempt; numbered `logs/0xx_*.log` are the final verifying
  pass (gate wall 264.839 s).

## 1. A10 inputs (canonical, read-only)

raw `/mnt/nvme2n1/erikg/pf-10gb.txt` 10,000,000,000 B sha256 `178f411b…`; map `/mnt/nvme2n1/erikg/emend/real/qa/pilemap10`
(seps `c3401ef9…`, meta `ce640f17…`, MANIFEST `e6012988…`, doc_count
1,606,585, partial tail); canonical tokenizer `tokenizer.json` `18e309ad…`,
`tokenizer_config.json` `61ee5d65…`, vocab `865b2fe9…`, vocab_size 100278,
pinned `tokenizers` 0.22.2; accepted A10 Tier-1 sidecar manifest `15cf7a5c…`
(read-only); frozen A10 Tier-2 reference manifest `1da7abfc…` + oracle
`a10_pattern_oracle.jsonl` `df3aacd2…` (read-only oracle only).

Approval-artifact note: the historical W119 approval JSON's
`tokenizer_bundle.tokenizer.json_sha256` string is 62 hex chars (truncated
copy); the canonical `18e309ad…dca7526bf6300` comes from the accepted A10
Tier-1 manifest and the actual tokenizer file (`tokenizer_config`/vocab match
the approval exactly). The approval artifact was not edited; recorded in
`checks.json:checks.canonical_assets.tokenizer_bundle_approval_artifact_check`.

## 2. A10 10GB builds (fresh scratch/output; approved caps enforced)

| Build | Result |
|---|---|
| A k0_direct_mode2 | rc 0, wall 6336.4 s, peak tree RSS 76.17 GiB, peak PSS 76.16 GiB, scratch peak 12.69 GB, out 6.23 GB, caps_ok True |
| B k1048576_direct_mode2 | rc 0, wall 5686.8 s, peak tree RSS 76.17 GiB, peak PSS 76.16 GiB, scratch peak 12.69 GB, out 6.23 GB, caps_ok True |
| C k16777216_direct_mode2 | rc 0, wall 5575.1 s, peak tree RSS 76.15 GiB, peak PSS 76.14 GiB, scratch peak 12.69 GB, out 6.23 GB, caps_ok True |
| D k16777216_validated_mode3 | rc 0, wall 5917.4 s, peak tree RSS 82.26 GiB, peak PSS 82.25 GiB, scratch peak 12.69 GB, out 6.23 GB, caps_ok True |

- Four full 10GB `xsa token-build` runs: **A** direct mode-2 `--exec-range-ranks 0`
  (primary), **B** direct mode-2 `1048576`, **C** direct mode-2 `16777216`, and
  **D** mode-3 `--validate-against-tier1` read-only accepted A10 Tier-1 (W120
  `map.path` fix + W121 workspace fix) at `16777216`. Per-build command, wall,
  `time -v`, process-group RSS/PSS samples, scratch/out bytes, df and loadavg
  are in `builds/*.json` and `metrics.json`; cap evaluation/breach in
  `caps.json`.
- No cap was breached; no cap was relaxed. Exact cap checks:
  `xstk2_storage_max_bytes 8,000,000,000`; `scratch_order_metadata_max_bytes
  32,000,000,000`; `peak_build_rss_max_gib 128`; `build_wall_max_s 21600`;
  `query_rss_max_bytes 128 GiB`.

## 3. Results summary

| Check | Evidence |
|---|---|
| A10 global object | docs 1,606,585, tokens 2,454,373,233, N 2,455,979,819, one global TERM, SEP == doc_count, policy_id 2; logical sha `9b8e8748d4764f9f4da2812edb9fdc04a6d502fa7aa5082044068f732caef41f` |
| Logical/member identity | logical digest + members 2/3/32/33/34 identical across A/B/C/D; `global_sep_positions_sha256` identical; tokenizer blocks identical except mode-3 `model_size`; direct_binding identical across A/B/C and mode-3 adds only the read-only Tier-1 container binding; span_binding identical for A/B/C and mode-3 binds the Tier-1 manifest sha |
| Output/plan identity | 4 output SHA-256 recorded; `TOKEN_BUILD_PLAN` identical except `exec_range_ranks`; build_provenance diff keys ['wavelet_chunks_total'] |
| Range invariance | 0 / 1048576 / 16777216 (+ mode-3 16777216): logical SHA/members identical, next-token/count/branch/query normalized JSONL and byte spans identical, nested boundaries, mode-3 range rows identical |
| Global 64-bit / no 2^30 | header u64 counts/offsets, C table u64, SA samples u64, wavelet n u64, range rows u64 global bases with `global_base == row_start`, `global_run_base == ceil(row_start/64)`; no shard keys/shard_dir/per-shard TERM/2^30 boundary; range dir excluded from logical digest/query |
| Mode-3 exact | read-only A10 Tier-1 validated build rc=0; `mode_a_validation` exact vs accepted Tier-1 stream/bits/counts/manifest/raw/docs; `sequence_sha256 == independent verifier bwt_inversion.sequence_sha256`; data/range members byte-identical to direct mode-2; only manifest (id 1) and 248 B span_binding (id 5, `tier1_manifest_sha256` slot only) differ; map.path dir not bound as file. Query byte spans use the read-only accepted A10 Tier-1 sidecar: the mode-3 container binds a Tier-1 manifest identity and is not direct-bound for `--op query` (calling without sidecar is refused by name `TOKEN_INDEX_SPAN_SOURCE_REQUIRED`; refusal preserved in `logs/failed_attempt_027_...`, not relaxed) |
| Independent global order certificate | full wavelet decode + LF single cycle + ALL-N reconstruction; S == accepted Tier-1 stream+SEP+TERM; all 38,374,685 SA samples checked; all 38,374,684 sampled-rank pairs; full all 2,455,979,818 adjacent rank pairs strictly ordered on reconstructed Q; calibrated exact to direct-SA oracle on A3+100MB |
| Frozen Tier-2 42-pattern oracle | 42/42 exact on all 4 policies (read-only) |
| Frozen depth-1..16 sample | 40/40 exact on all 4 policies |
| Direct-scan exact query oracle | 88 predeclared probes (42+40+5 shallow-wide+2 doc/empty cross): next-token/count/branch/query exact vs accepted A10 Tier-1 17-bit stream scan; exact occurrences for support <= 20000 |
| Direct vs accepted A10 Tier-1 sidecar spans | read-only query spans: normalized records/byte spans identical; direct sidecar counters 0, sidecar counters > 0 |
| Independent select1 span oracle | 36574 span fields exact vs accepted Tier-1 boundary bitvector (1.25 GB, read-only) |
| Schema/accounting/no-TERM/SEP | 1400 records checked; exact v1 field order, ascending histogram, SEP accounting, no TERM, status rule, spans |
| Refusals | 42/42 pass (format-level battery on small A3 product fixtures; A10 primary identity/budget/header/actual-copy corruption refusals on A10) |
| No mutation | stat snapshot + key hashes (raw/Tier1/Tier2/oracle/tokenizer/container) before==after; historical receipts unchanged |
| Guard | raw report preserved (by_class `{'i': 126, 'ii': 146, 'iii': 370, 'unregistered': 0}`, sha256 `61a640abdb8286373bde2af9b661b447375bdf53e2d96c1b59d3b52cbe50bad0`, byte-identical to W120/W121 baseline); effective forbidden 0 under the existing narrow W104 operator-approved baseline exception (unmatched=0, new token/XSTK2 class-iii=0) |
| Caps | all 4 builds within approved caps; `caps.json`, `metrics.json` |

## 4. Costs (honest)

- Builds: see table and `metrics.json` → `builds` (each build's wall, `time -v`
  max RSS, monitored process-group tree RSS/PSS peaks, scratch peak/final,
  output bytes, df/loadavg).
- Queries (`metrics.json` → `queries`): per-policy per-op wall, command max RSS,
  `TOKEN_VIEW_OPEN` startup/index-open-validation/sidecar-validation timing,
  per-pattern cold/warm query microseconds, LF steps, rows located. No serving
  threshold/claim. Direct mode-2 `--op query` spans are produced by on-demand
  document re-tokenization (`DirectSpanMapper`); the ~21 min wall per direct
  `query` invocation is an honest measured product cost (15,148 docs / 709M
  tokens re-tokenized for 18,287 occurrences), not hidden. The mode-3 `query`
  invocation uses the read-only accepted A10 Tier-1 sidecar (`tier1_sidecar`
  span source, sidecar select1 counters > 0).
- Direct-scan oracle: `1.74` s wall, peak RSS
  `5266980` KB, 32 threads (read-only accepted Tier-1
  stream); select1 span oracle `0.63` s; independent verifier
  `458.99` s, peak RSS `44748912` KB, 32 threads.

## 5. Independent global order/oracle design and honest limits

- Full A10 all-N direct suffix-array construction (prefix-doubling oracle) is NOT run: 2,455,979,819 positions would need ~4-5 N-sized arrays (~40-50 GB) plus O(N log N) passes and is infeasible under the bounded gate caps/time; not silently skipped, documented as a limit.
- Instead the certificate independently decodes the entire 5.87 GB wavelet member by inverse wavelet-matrix stable partitioning, builds LF, walks the single LF cycle over ALL N rows, reconstructs the sequence, checks it element-wise against the accepted A10 Tier-1 17-bit stream + one SEP per document + one global TERM, checks ALL SA samples against the LF cycle, checks ALL consecutive sampled-rank suffix pairs directly on Q, and checks ALL N-1 adjacent final-rank suffix pairs directly on reconstructed Q (strict lexicographic order), proving the pos map is the exact suffix order of Q.
- Calibrated byte-for-byte against the full independent direct suffix-array oracle on A3 and 100MB in this same run: verifier SA arrays equal the independent direct-SA oracle on all positions; A3/100MB logical digests equal the accepted pins.
- The certificate relies on the product wavelet/BWT/LF/SA-sample structures as claimed objects and validates them against the independently reconstructed sequence/Q; it does not independently sort 2.456B suffixes from scratch.

## 6. Receipt files

`README.md`, `identity.json`, `checks.json`, `metrics.json`, `caps.json`,
`predeclared_probes.json`, `oracle_direct_scan.jsonl`,
`tier2_readonly_probe_parity.json`, `verifier_a10_k0.json`, `builds/*.json`,
`query/*.jsonl` (+ `.meta.json`), `guard_report_raw.json`, `guard_effective.json`,
`design_confirmation.json`, `path_unification.json`, `logs/` +
`logs/MANIFEST.sha256`.

Log layout: `logs/000_build_identity.json` + `logs/000_cargo_build_*.log`
(clean-build identity/transcript), `logs/build_*.log` (four A10 build
stdout/stderr), `logs/calib_*.log` (A3/100MB calibration builds),
`logs/verifier_a10_k0.log` (independent verifier), `logs/failed_attempt_*.log`
(first-attempt gate log + preserved mode-3 direct-query refusal), and numbered
`logs/0xx_*.log` for every command executed in the final verifying pass (same
order as `identity.json:commands`). `query/*.meta.json` carries each query
invocation's exact command, index SHA, JSONL SHA and full journal stderr.

## 7. Reproduce

```sh
# clean build from base main c734a484 (worktree clean at build time)
cargo build --release --locked --offline --manifest-path xsa/Cargo.toml -p xsa
python3 gates/token_space_xstk2_w122.py --xsa xsa/target/release/xsa \
  --work-dir /tmp/w122-a10/run1 \
  --out-dir gates/receipts/architecture-b/token-space-index/a10-global-xstk2-gate-w122 \
  --build-evidence /tmp/w122-build/build_identity.json
```
