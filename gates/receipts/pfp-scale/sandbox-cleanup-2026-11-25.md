# Sandbox cleanup — 2026-11-25

`/mnt/nvme2n1/erikg/TAPEREADER/sandbox`: 293 entries, 1.4 TB → 5 entries, ~0.3 TB.
**1.2 TB freed** (nvme2n1: 88 % → 79 % used, 1.9 TB → 3.0 TB free).

## Rule applied

Raw study artifacts whose conclusions are receipts in git are deletable; anything
that is a live anchor, the certified product, or its resume insurance is kept.
Small evidence files found only in deleted dirs were salvaged into
`gates/receipts/sandbox-salvage/` (76 KB) before deletion.

## Kept (5)

| dir | why |
|---|---|
| `pile100-mw-040622` (65 GB) | the certified 100 GB container (sha `312958d1…`) + build.log |
| `pile100-c4-232428` (158 GB) | the banked parse+rank for the certified container — journal adoption re-adopts it in seconds; also the emit-only path for any names/m14 rebuild of the 100 GB product. Freed later if 1.31 TB needs the headroom (a named lever, not a default) |
| `real-v10-map100-S4bZm0` | the 100 MB pin inputs (`ee8d83b1…`) used by gates tonight |
| `rolling-build-1g-U4MRhu` | the 1 GB anchor (`in/{raw,map}`), pin `5aa10bac…` |
| `packed-10g-l2-b1-t4-r1-GWrxev` | the 10 GB anchor corpus (`in/corpus`), pin `5f133df3…` |

## Deleted (288, ~1.2 TB)

Largest, with where their evidence lives:

- `pile100-go-211427` (217 GB), `pile100-final-062753` (103 GB) — superseded 100 GB
  attempts (build logs + scratch only). The run that stands is `pile100-mw-040622`,
  receipted in `gates/receipts/pfp-scale/100g-product.md` + `100g-certification.md`.
- `shardcmp-180153` (151 GB) — raw k1/k4 shard comparison (products + scratch);
  conclusions in `docs/pfp-emission-speedups.md` (shards = resumability, not
  throughput) and `gates/receipts/bands/`.
- `bfull10g-201421` (35 GB), the three other `packed-10g-*` study dirs (29 GB each —
  the l4/l1/bitmap arms; receipts in `gates/receipts/scale-10g/`),
  `raw64-p1-10g`, `pos64-front-10g`, `segmented-10g`, `packed-front-10g`,
  `raw-view64-10g`, `parse64-10g`, `vocab-10g`, `scanplan-10g`, `dict-grid-10g` ×2,
  `packed-native-3g`, `packed-3g-bitmap` — study raw data, all receipted under
  `gates/receipts/` (e.g. `pos64-front-10g`, `raw64-p1-10g`, `parse64-10g`,
  `vocab-10g`, `scanplan-10g`, `native-grid-10g`, `packed-native-3g`).
- `fold-wire-590baaef` (22 GB), `ladder10g-205836`, `ioamp10g-041205`, `wamp-0600`,
  `adjfix-JcPNOJ`, `rlmt-free-a`, `bands-*` — write-amp / ladder / bands study raw
  data; the io-amplification JSONs unique to `wamp-0600` and `ioamp10g-041205` and
  the bands.json are salvaged here under `sandbox-salvage/`; conclusions are in
  `gates/receipts/pfp-scale/README-io-amp.md` and `docs/pfp-emission-speedups.md`.
- `yeast235-152219` (8.2 GB) and tonight's `agc-e2e-*` — yeast build raw data; the
  product sha `921f20cf…` is receipted in `gates/receipts/pfp-scale/yeast235-agc.md`
  (both the manual and the end-to-end `--agc` run), and the input
  `~/yeast/yeast235.agc` is untouched.
- ~270 smaller historical fixture/probe dirs (bounded-component, finite-*,
  real-v10-*, v10-*, pfck-*, epoch-array, etc.) — their README/receipt evidence is
  committed under `gates/receipts/`; the raw fixture data is reproducible from the
  committed scripts.

## Note on links

Historical receipts reference paths that no longer exist. That is what a receipt
of a deleted raw artifact looks like; the receipts quote the numbers and are the
evidence. Nothing in the kept set, the anchors, or any gate script depends on a
deleted path. `io-amp-100m-j8-m1G` (referenced by `README-io-amp.md`) lives in the
repo checkout, not the sandbox, and was not touched.

## Context

Freed for the 1.31 TB Pile plan: corpus ~1.31 TB + parse columns ~1 TB +
product ~0.9 TB + scratch. 3.0 TB free against ~3.5-4 TB wanted — the parse bank
(158 GB) is the next named lever if the extract needs it.

## Addendum — the pre-vision study dirs (same day, operator-authorized)

Deleted 3.2 TB of this project's own pre-TAPE_VISION study scratch (late Oct to
mid Nov era), after committing 498 small evidence files (21 MB) from them to
`gates/receipts/pre-vision-salvage/` (`b823e46b`):

- `SUBDIV-P1` (1.7 TB) + `SUBDIV-DISK` (215 GB) — subdivision-strategy SA runs;
  conclusions committed in RESULTS_SCRATCH_GOVERNOR.md.
- `KEYRADIX` (456 GB) — key-radix sort studies (K1/K3, waves/ties receipts);
  conclusions in RESULTS_TAPE_READER.md.
- `WAVEKEY` (180 GB) — wave-range studies, same lineage.
- `chi-optional` (277 GB) — the chi-optional gate studies.
- `recursive-planner` (134 GB) — qualified-10 GB planner runs (PLAN_PASS ancestry).
- `sd-scratch` (123 GB) — sdsl scratch (stale lock file noted).
- `piece-publish` (92 GB) — the piece-publish/g2 era.

NOT touched (not this project's or live): `emend` (770 GB, modified this week),
`e97_systematic_posttraining` (161 GB), `wiki` (95 GB), `pile` (the shards),
`pile.txt` / `pile-head100.txt` / `pilemap100` (the corpus set), and everything
under TAPEREADER kept by the first pass.

nvme2n1 after all cleanup: **53% used, 6.7 TB free** (from 88% / 1.9 TB).
