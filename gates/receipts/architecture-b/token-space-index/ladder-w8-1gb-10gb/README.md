# W8 — 1GB and 10GB exact-build ladder on the W7-A release binary

Isolated worktree `pi-worktree-4b563cc3-a672-4fe4-976d-4c41aa46f6ff-s0-0`
(cwd verified `!= /home/erikg/sxgc`), clean at committed main base `df8b1695`.
No source edits, no push/merge, no 100GB/1TB run, no `/tmp` scratch.
(cwd was already an isolated worktree at `df8b1695`, so per the task condition
no separate `w8-ladder` worktree was created; all scratch/output/logs live
under `/mnt/nvme2n1/erikg/w8-ladder/`.)

Binary: `/home/erikg/sxgc/xsa/target/release/xsa`
sha256 `8cf7fe57665c40b8db9c3ef9ab25f420e8663fbc1a1c73039f0fdf939e5252a1`
(85,265,112 B; built at main `e3668dce` / receipt `df8b1695`; matches the
requested final W7-A release binary).

Why: the W7-B ladder ran the earlier W6 binary (`10a31f35…`, serial
`route_sweep`); W7-A `1b5f27fd` added exact-order parallel dense-id route-sweep
blocks and its only scale evidence was 100 MB (37.842 s). This run re-validates
the exact-build pins at 1 GB and 10 GB on the W7-A binary.

## Canonical inputs (all paths/sizes/SHA verified before the runs)

`/mnt/nvme2n1/erikg/w8-ladder/sha256_verify.log`:

- Tokenizer `/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json`
  (`18e309ad…`), config `…/275m/tokenizer_config.json` (`61ee5d65…`).
- 1GB raw `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw`
  (1,000,000,665 B, `c382daa5…`), map `…/in/map` seps `98b15b62…`.
- 10GB raw `/mnt/nvme2n1/erikg/pf-10gb.txt` (10,000,000,000 B, `178f411b…`),
  map `/mnt/nvme2n1/erikg/emend/real/qa/pilemap10` seps `c3401ef9…`,
  meta `ce640f17…`.

Exact build command per size (ran from `/mnt/nvme2n1/erikg/w8-ladder/`):

```
/usr/bin/time -v /home/erikg/sxgc/xsa/target/release/xsa token-build \
  --input-mode builtin-tokenizer \
  --tokenizer /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json \
  --tokenizer-config /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json \
  --corpus <1GB raw | pf-10gb.txt> --docs-map <1GB map | pilemap10> \
  -o /mnt/nvme2n1/erikg/w8-ladder/<size>/out/<size>.xstk2 \
  -T /mnt/nvme2n1/erikg/w8-ladder/<size>/scratch-build \
  -j 16 --exec-range-ranks 0
```

## Monitoring (sparse-aware scratch accounting)

Standalone runner `/mnt/nvme2n1/erikg/w8-ladder/run_w8_ladder.py` (adapted from
`gates/w119_build_run.py`, no repo edit). Caps non-binding (`1<<60` B, `1e9` s)
per operator resource policy — no fixed output/scratch/RSS/wall caps, never
killed on wall. 2 s samples of process-group RSS/PSS grouped by process name,
union scratch extents (dir walk + open fds incl. `(deleted)` + file-backed
mappings, keyed by `(st_dev, st_ino)`), output `.partial`, loadavg, df.

**Fix vs W7-B**: every scratch extent is charged BOTH logical `st_size` and
allocated `st_blocks * 512`; `du --block-size=1 -s` of the scratch tree and
output dir is sampled every 60 s as an independent allocated cross-check.
Selftest (`selftest/selftest_scratch.py`: dense 8 MiB + sparse 1 GiB with 4 KiB
allocated + deleted-but-open 4 MiB) gave logical 1,086,324,736 B vs allocated
12,587,008 B, with `du` 8,392,704 B matching the allocated dir-walk exactly.

## Results (sequential; fresh outputs, no overwrite; no refusals)

| | 1GB | 10GB |
|---|---:|---:|
| Start / finish UTC | 01:49:00 / 01:55:20 | 01:57:19 / 02:56:07 |
| Output | `/mnt/nvme2n1/erikg/w8-ladder/1gb/out/1gb.xstk2` | `/mnt/nvme2n1/erikg/w8-ladder/10gb/out/10gb.xstk2` |
| Output bytes | **619,998,856** (exact) | **6,230,545,696** (exact) |
| Output SHA-256 | `96f4861248570e1d7039169d269ea7b4cec3e3f33beb3c30b4b13bd3e35fe8f3` | `e6ad79926928e057f9c3cd37bd2dc225ba6613b59561ba7cf951901c68d2d01c` |
| Logical SHA-256 | `bd051d5aa95b6093c7c584fd65d264e2e8aafe234ae9277a3df42d994a736ae5` **exact** | `9b8e8748d4764f9f4da2812edb9fdc04a6d502fa7aa5082044068f732caef41f` **exact** |
| docs / tokens / symbols | 165,626 / 243,864,412 / 244,030,039 | 1,606,585 / 2,454,373,233 / 2,455,979,819 |
| policy / pfp_levels | `xsep_v1_flags1_last_partial_tail` / 7 | `xpm1_pile_seps_meta_v1` / 7 |
| Build wall (monitor / time -v / stats) | 377.276 s (6m17s) / 377.23 s / 376.879 s | 3,498.575 s (58m19s) / 3,498.54 s / 3,498.221 s |
| Peak tree RSS (2 s monitor) | 4,091,812 kB (xsa VmHWM 4,373,296 kB; pfp_parse helper 1,308,264 kB) | 15,253,148 kB (~14.55 GiB) at one sample: xsa 9,539,112 kB (VmHWM 9,998,944 kB) + pfp_parse 12,914,960 kB + pfp_lift 1,437,656 kB; max single proc 12,914,960 kB; time -v max RSS 13,066,220 kB; rss_end 2,338,004 kB |
| Scratch peak **logical** (`st_size`) | 4,597,148,432 B | 71,070,853,830 B |
| Scratch peak **allocated** (`st_blocks*512`) | **4,350,160,896 B** | **43,646,132,224 B** |
| `du --block-size=1` peak cross-check | 3,080,990,720 B (60 s sampling) | **43,646,132,224 B** (equals allocated peak) |
| Scratch final logical / allocated | 616,539,047 / 619,593,728 B | 6,204,030,505 / 6,204,039,168 B |
| Product PFP reported ledger peak | 442,057,496 B | 4,446,744,336 B |
| Output `.partial` peak (logical / allocated) | 619,998,856 / 807,272,448 B | 6,230,545,696 / 8,589,672,448 B |
| Loadavg start → end | 103.07,118.63,132.19 → 134.14,123.32,129.02 | 104.01,116.44,125.88 → 97.57,99.29,104.08 |
| Refusals | none | none |

`TOKEN_BUILD_STATS` stage timings:

- 1GB: tokenize 34,599.78 ms; expansion_total 330,403.91 ms (expansion 317,787.65);
  pack 1,785.03 ms; index_validation 1,218.55 ms; s4_wavelet 5,346.83 ms;
  s4_decode 5,031.83 ms; s4_lf 0.00 ms.
- 10GB: tokenize 355,315.33 ms; expansion_total 3,027,672.34 ms (expansion 2,921,079.07);
  pack 16,911.58 ms; index_validation 11,646.90 ms; s4_wavelet 46,600.96 ms;
  s4_decode 42,557.60 ms; s4_lf 0.00 ms.

Token-view open/identity query (`token-view --op query`, pattern `220 3113 22627`,
`--exact-budget 20000 -j 8 --limit 20000`), rc 0 both:

- 1GB: wall 3.04 s, max RSS 744,900 kB, `TOKEN_VIEW_OPEN` logical `bd051d5a…`,
  `direct_binding=true span_source=direct_tokenizer`,
  `index_open_validation_ms=1249.3`, startup 2,923.5 ms; `status=FORK`,
  `raw_support=9 content_support=9 rows_located=9 taken=9 truncated=false`,
  records 1.
- 10GB: wall 25.397 s, max RSS 6,738,948 kB, `TOKEN_VIEW_OPEN` logical
  `9b8e8748…`, `direct_binding=true span_source=direct_tokenizer`,
  `index_open_validation_ms=11878.3`, startup 24,649.3 ms; `status=FORK`,
  `raw_support=51 content_support=51 rows_located=51 taken=51 truncated=false`,
  records 1.

## Findings

1. **Both exact pins hold on the W7-A binary.** 1GB logical `bd051d5a…` and
   10GB logical `9b8e8748…` exact; output bytes exact vs W131 (`619,998,856`)
   and W122 k0 (`6,230,545,696`); docs/tokens/symbols exact; no refusal or
   `REFUSED/REFUSAL` line in either build.
2. **Output SHA differs from W7-B only in manifest fields.** A block-wise diff
   against the W7 outputs shows 321 (1GB) / 322 (10GB) differing bytes total, in
   two manifests-only regions: header `[516, ~6.6 kB)` and the trailing 528 B.
   The differing fields are `compiled_artifact_bytes` (85,231,728 →
   85,265,112), `compiled_artifact_sha256` (`10a31f35…` → `8cf7fe57…`),
   `tokenizer.implementation_sha256` (`295887d5…` → `e0251666…`) and
   `source_git_commit` (`695c09e6` → `df8b1695`). Every index payload byte is
   identical to the W6-built output (`output_diff_vs_w7.json`).
3. **The W7-B "71.07 GB scratch" mismatch was a sparse-file accounting
   artifact.** The logical peak reproduces exactly (71,070,853,830 B), but the
   allocated peak is 43,646,132,224 B — 38.6% lower — and the independent
   `du --block-size=1` cross-check equals it exactly. At the logical peak
   (t=1226.7 s) the largest extent carried 18,194,467,070 B logical vs
   4,428,021,760 B allocated, and several 1.2–2.6 GB logical extents held only
   106–163 MB of blocks. The product's projected `scratch_peak`/`ledger_s3`
   (43,005,352,451 B) is therefore accurate to within 1.5% of real disk use;
   1GB allocated peak (4,350,160,896 B) is within 1.8% of its S3 ledger
   (4,273,175,959 B). `allocated_unknown_extents = 0` in both runs.
4. **Wall time scales well past 100 MB.** 10GB 3,498.575 s (58m19s) and 1GB
   377.276 s (6m17s). Vs the W7-A 100 MB wall (37.842 s): 1GB = 0.997× of the
   ×10 linear projection (378.4 s), 10GB = 0.925× of the ×100 projection
   (3,784.2 s). Vs the W7-B W6-binary walls: 0.524× (1GB) and 0.421× (10GB).
   Host loadavg was lower here (~97–134 vs ~150–175 in W7-B), which explains
   part of the gain, but the expansion stage — where W7-A parallelises
   `route_sweep` — fell 666,939 → 330,404 ms (0.50×) at 1GB and
   7,815,074 → 3,027,672 ms (0.39×) at 10GB with `-j 16`; tokenize/pack/s4
   stages are unchanged within ~10%.
5. **RSS** stays in the same envelope as W7-B: 10GB peak tree 15.25 GB
   (xsa VmHWM 10.0 GB plus the `pfp_parse` 12.9 GB helper coexisting in one
   sample), vs 15.45 GB in W7-B and 79.87 GB in the old W122 product.

## Updated projections

- 10GB on this binary: 58 min measured under loadavg ~100. Under loadavg ~150
  the W7-B W6-binary wall was 8,315 s; the W7-A 100 MB ×100 projection is
  3,784 s, i.e. 1.05 h expected at ~155 load — so the earlier 1.1–1.5 h
  allowance is conservative; ~1.0–1.3 h is the realistic band at load 100–155.
- 1GB: 6.3 min measured vs 378 s (×10 from W7-A 100 MB) and 686 s (×10 from W6
  100 MB) — the ×10 projection is essentially exact.
- 100GB (100× 1GB) would project ~10.5 h wall, ~436 GB allocated scratch peak
  (100× per-GB allocated ~4.35 GB/GB, but sub-linear on fixed per-file
  overheads), ~43 GB allocated scratch peak at 10GB → ~10× sub-linear growth is
  plausible; not run, no authorization.

## Artifacts under `/mnt/nvme2n1/erikg/w8-ladder/`

- `ladder_results.json` — combined machine-readable result.
- `1gb/{summary.json,build_record.json,state.json,logs/,out/1gb.xstk2,scratch-build/}`,
  `10gb/{summary.json,build_record.json,state.json,logs/,out/10gb.xstk2,scratch-build/}`.
- `run_w8_ladder.py`, `make_results.py`, `compare_outputs.py`,
  `selftest/selftest_scratch.py`, `ladder_results.json`, `output_diff_vs_w7.json`,
  `sha256_verify.log`, `sha256_outputs.log`, `ladder_1gb.log`, `ladder_10gb.log`.
- Receipt copy: `gates/receipts/architecture-b/token-space-index/ladder-w8-1gb-10gb/`
  (this README, `results.json`, `MANIFEST.sha256`).
