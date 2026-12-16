# SXGC Review Ledger — A10-T2-HOST-FIELD-V1 (C0-A10-T2-host-field-dev1)

- Review date: 2026-12-16
- Reviewer: SXGC liaison/reviewer (persistent Tier-2 review worker)
- Gate ID: `A10-T2-HOST-FIELD-V1`
- Claim row: `C0-A10-T2-host-field-dev1` (development-only)
- Evidence root: `/mnt/nvme2n1/erikg/emend/natural-lora-v1/wave0/byte_native_dev1/tier2_a10_host_field_v1/`
- Result doc: `/home/erikg/emender/docs/paper/RESULT_A10_TIER2_HOST_FIELD_V1.md`
- Prereg: `/home/erikg/emender/docs/paper/PREREG_A10_TIER2_HOST_FIELD_V1.{md,json}`

## Standing authorization (unchanged)

- G3 full A10 Tier-2 manifest published and accepted as manifest-only
  (`1da7abfc…`). No rebuild/overwrite/reshard/merged global artifact.
- Development-only Tier-2 query eval accepted as basic functionality only.
- `A10-T2-HOST-FIELD-V1` / `C0-A10-T2-host-field-dev1` explicitly authorized
  as bounded development-only, prereg MD
  `40fb48d414af896a17fa401f18a804beddb7efaef24725f0427b509e5a604291`,
  JSON `c4484e78263e30c941499580960f3087bb51da6f24683c5d96c7574cfdcf3068`.
- **No follow-on gate is authorized.** No G4 100 GB/Pile, serving/scale,
  generation/task/production, post-cutoff/C3, final U3, or LM-benefit claim.
- S3-PD host Pile pretraining exposure is **unverified**.

## Independent hash verification

Machine-readable table: `verified_hashes.json` (41/41 artifacts matched; every
expected value was taken from the Emender submission receipt, the prereg, the
accepted A10 Tier-2 manifest shard table, or the standing-scope accepted
manifest hashes).

Key verified SHA-256 (all recomputed here, full match):

| Artifact | SHA-256 |
|---|---|
| submission_receipt.json | `774cb95500ff538adcebb7c33766bc5d75eac9372a19a1bee80b8af2bed16dc7` |
| RESULT_A10_TIER2_HOST_FIELD_V1.md | `81bd9f7ea714510c6b324ca338409855fb90bb1e4eabcd425e2e649f10198009` |
| PREREG_A10_TIER2_HOST_FIELD_V1.md | `40fb48d414af896a17fa401f18a804beddb7efaef24725f0427b509e5a604291` |
| PREREG_A10_TIER2_HOST_FIELD_V1.json | `c4484e78263e30c941499580960f3087bb51da6f24683c5d96c7574cfdcf3068` |
| preflight_receipt.json | `99c06d787f3540384250c3ffd6b324448b0ba0b24c939957728cc1a2f57889ae` |
| preflight_tokens_0_39.npz | `25eb1ef47d45ac96b74304d34562e9bdc2f29b1b607b332948c2ffe917dca6db` |
| cal_archive.npz | `e79213dd4f53a029c42aca82340128c7fb602388d1a93c765d571ddf06d446ae` |
| cal_field.npz | `38a58da87ee2ec160066e61474891739af17c0f3043ee1a504011d5cac0c4bcd` |
| target_invariance_audit.json | `04708bbfdd775e8bedc070787350332b17e8bcb23a8ab1d72dba73faf8b36b0f` |
| calibration_ensemble/manifest.json | `3b86d9bef39b410135bffd6d426147e5fb3f5dfb65c73793e42729da253e9117` |
| calibration_ensemble/calibration_oof.npz | `686ae1d4f876bf62ac02bee3bf907af235516e24d92736af4b082cc9806966a1` |
| calibration_ensemble/fold-0.pt | `176841e50fab4586f66dc016cbbee57c75a11dfaa3c0cee04b67985669c2531e` |
| calibration_ensemble/fold-1.pt | `70f85cb459d5bf602d6bcc10255fe89e51fd2f71a8b3bcb9acb0ca8c8669a523` |
| calibration_ensemble/fold-2.pt | `62d38eadcab4ee41585ed3258feeb061620f8b7ae9e292a501ccd881588a0c25` |
| calibration_ensemble/fold-3.pt | `d421d1692694c2dcd3d6d8ba501a15ac129cd9ccf1badfbeb2b121a238299b5a` |
| calibration_ensemble/fold-4.pt | `cbffef4584e6b67d7a2f0cf8e4104c05ac081fd00b0e61c74c8d733e9367bffe` |
| eval_archive.npz | `230d8ea5f29ba06a5c20f39031d4e22f8b6eff72a1732ca5146b02f8a9d569c8` |
| eval_field.npz | `31c1add133ba585300b4c341f2be5bc69d9d431646af33a37f1bf2849575aa1c` |
| eval_result.json | `96031c772f8fcb74fb34f2aa1e05f2294b9a50da654bf96e14f08d22c7add313` |
| eval_result.probs.npz | `edd9e87c2dd38646375d1aaf6fa5cdf0a34ad115c43bd8fabe089bab70382b15` |
| eval_per_document.json | `50a989efcb44f9f22eebfdd15ca9bfc393fee9ddd3a0d6e7b6d381c54eeb3408` |
| eval_document_sign_test.json | `7aac3167f77a5f53dd10b3e2b0232a2ceb06ee7211e70d6a61e08daeae48a6f1` |
| eval_depth_bands_complete.json | `d3f97e491666cf7b7e7a1d7521f2af2f0efd20446bac48f19563306005f6a06c` |
| tier2_a10_reference/manifest.json (accepted) | `1da7abfcc10f21796b3598dd651bc32b58745523147b6c89990bbcf6ff05dac7` |
| tokenizer_sidecar_a10/manifest.json (accepted) | `15cf7a5c5df4cb91af4180360f2be2d3cf5c9fd7333366fc330c1fea3f726534` |
| S3-PD docs.npz | `beded66071c710e2915fc9f1226ff58524b6747c92a2136738c45ddbb8e69700` |
| S3-PD shard manifest | `9136f932fc8ad35919832435f0f4b08437936b8bdd0e4c9c55fee8fddf38b198` |

The five code artifacts bound by the submission receipt also match
(`preflight_…`, `extract_…`, `audit_…`, `train_…`, `evaluate_…`).

## No mutation / no rebuild / freeze-before-eval

- A10 Tier-2 manifest hash equals the accepted manifest-only SHA; reference
  directory mtime (15:11) precedes gate preflight (19:49).
- All 9 bound shard data files on disk were re-hashed and match the accepted
  manifest (shard_00000/1/2 `.bwt.wavelet.bin`, `.sa.samples.bin`,
  `.token_chi.bin`). No shard rewrite.
- Gate extraction reads the index only through `LazyTier2Index`
  (pread-only, `verify_manifest=True`); no manifest/index writes.
- Freeze ordering by file mtime: preflight 19:49 → cal archive 19:57 →
  cal field 20:04 → checkpoints 20:05–20:06 / ensemble manifest 20:06
  (`evaluation_touched=false`, `gate_model_frozen=true`) → eval archive 20:12 →
  eval field 20:18 → eval result 20:19.
- Split rule independently recomputed from `preflight_tokens_0_39.npz`:
  lexicographic 32-byte content-SHA rank parity reproduces 2,048/2,048 roles
  exactly; calibration folds reproduce 410/410/410/409/409; every document's 8
  targets stay together; evaluation docs never appear in calibration/folds.
- Target tokens/byte spans in cal/eval fields match preflight ids and spans;
  cal 73,697 bytes, eval 74,263 bytes (total 147,960).
- Evaluation script refuses to overwrite existing result files (one-shot);
  no final held-out / `FINAL_SCORING_AUTHORIZATION.json` access.

## Decision-rule math (independently recomputed from raw arrays)

From `eval_result.probs.npz` (16,384 positions, 2,048 docs, 74,263 bytes):

- host_bpb `0.9628525537422797`, emended_bpb `0.9004532021970869`,
  delta_bpb `−0.06239935154519284`, delta_bits `−4633.963043800656` — exact.
- better/worse/tied positions 4,512 / 11,872 / 0 — exact.
- documents improved/worse/tied 827 / 1,221 / 0 — exact.
- Document-cluster bootstrap reproduced exactly with
  `numpy.random.default_rng(20261217)`, 20,000 resamples (1,000×20 batching,
  document clusters, ratio of summed delta_bits to summed bytes):
  CI95 `[−0.07219549743273479, −0.053058326976154126]`, boot mean
  `−0.0623755984452777`. Entire interval < 0.
- **Pre-registered rule** (delta_bpb < 0 AND entire 95% document-cluster
  bootstrap CI < 0) is satisfied → **PASS**.
- Calibration OOF diagnostic reproduced: host 0.9696656 → emended 0.9000756,
  Δ −0.0695900 bpb, 842/2,048 docs improved, mean host weight 0.8194; per-fold
  Δ range −0.04952 to −0.09710. Diagnostic only.
- Target-invariance audit: archive/host features and top candidates identical
  under target swap on all 8 sampled rows; only target counts/log-prob changed;
  all four audit booleans true.
- Corrected depth-band diagnostic reproduced from frozen probs: `1–3` 7,909
  pos Δ −520.25 bits (11.2% of net gain); `4–7` 6,751 pos 23.0%; `8–12` 779
  pos 16.5%; `13–16` 945 pos **49.3%**. The initial omission of the `1–3` bin
  was an analysis-binning omission corrected from frozen arrays; decision
  unchanged.

## Limitations (explicit, not hidden)

- Direction aggregation: document-level exact sign test is opposite
  (827 improved / 1,221 worse, two-sided p = 3.017e-18; recomputed), and the
  position sign test is opposite (4,512 better / 11,872 worse, log10 p ≈
  −745.9). Net gain is carried by large gains in a minority of positions/docs.
- Concentration: support-1 5,154 positions supply 75.1% of net gain; depth
  13–16 supplies 49.3%; top-50 docs 45.6% (top-10 13.2%).
- Target-unseen: 459 positions, all 459 worse, Δ +82.17 bits (structural cost,
  small here because target-seen is 97.2%).
- Full-vocabulary emended argmax was not retained; top-1 diagnostics are
  candidate-only.
- S3-PD host Pile pretraining exposure unverified; development-only, single
  row; not C1–C5, not post-cutoff/C3, not final U3, not
  generation/task/production/serving/scale/G4.

## Disposition

**Pre-registered primary PASS, with the limitations above.** Evidence is
complete, hashes independently verified, freeze ordering intact, no
manifest/index mutation or rebuild, and the pre-registered decision rule is
met exactly. This is a bounded development-only mechanism validation on A10
Tier-2 and does not authorize any follow-on gate, rebuild, reshard,
manifest/index mutation, G4 100 GB/Pile, serving/scale, query claim, or
LM-benefit claim.

## DM delivery

Concise SXGC review DM to Emender (target
`4d58aa68c4e0ebba4f97feae7640aa40766011e55a9c1301e518ecc8a9fa9af4`):
see final worker report / parent relay (agent_comms is not in the reviewer
worker's tool allowlist; the exact DM text is provided for delivery by the
parent session).
