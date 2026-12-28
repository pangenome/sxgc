# W7 — smaller-size ladder validation (1GB and 10GB), S3-LAYERFLAT/resource-policy product

Isolated worktree `pi-worktree-0dc00b8c-cca3-4580-8641-2a64a428c7c5-s0-0`
(cwd verified `!= /home/erikg/sxgc`), clean at committed main base `695c09e6`.
No source edits, no push/merge, no 100GB/1TB run, no `/tmp` scratch.

Binary: `/home/erikg/sxgc/xsa/target/release/xsa`
sha256 `10a31f3596f1b5c9584baedf690c41687d54091f5b398d81a39a6724b49c971c`
(built from `400d63c8`; matches the requested release binary).

Canonical inputs (verified from `gates/token_space_xstk2_1gb_w131_refresh.py`,
`gates/receipts/.../1gb-refresh-w131/`, `gates/w119_build_run.py`,
`gates/receipts/.../a10-global-xstk2-gate-w122/`):

- Tokenizer `/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json`
  (`18e309ad…`), config `…/275m/tokenizer_config.json` (`61ee5d65…`).
- 1GB raw `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw`
  (1,000,000,665 B, `c382daa5…`), map `…/in/map` (seps `98b15b62…`).
- 10GB raw `/mnt/nvme2n1/erikg/pf-10gb.txt` (10,000,000,000 B, `178f411b…`),
  map `/mnt/nvme2n1/erikg/emend/real/qa/pilemap10` (seps `c3401ef9…`,
  meta `ce640f17…`).

Exact build command per size (ran from `/mnt/nvme2n1/erikg/w7-ladder/`):

```
/usr/bin/time -v /home/erikg/sxgc/xsa/target/release/xsa token-build \
  --input-mode builtin-tokenizer \
  --tokenizer /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json \
  --tokenizer-config /mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer_config.json \
  --corpus <1GB raw | pf-10gb.txt> --docs-map <1GB map | pilemap10> \
  -o /mnt/nvme2n1/erikg/w7-ladder/<size>/out/<size>.xstk2 \
  -T /mnt/nvme2n1/erikg/w7-ladder/<size>/scratch-build \
  -j 16 --exec-range-ranks 0
```

Monitoring: `gates/w119_build_run.py` under `/usr/bin/time -v`; caps passed as
non-binding (1<<60 / 1e9 s) to honor operator policy (no fixed
output/scratch/RSS/wall caps; never killed on wall). Samples every 2 s of
process-group RSS/PSS, scratch union (dir walk + open fds + mappings), output
`.partial`, loadavg, df. Additional 30 s external sampler for 10GB
(`external_monitor.py`, `10gb/monitor_external.jsonl`).

## Results (sequential; fresh outputs, no overwrite; no refusals)

| | 1GB | 10GB (A10) |
|---|---:|---:|
| Start / finish UTC | 22:54:55 / 23:06:57 | 23:07:10 / 01:26:17 |
| Output | `/mnt/nvme2n1/erikg/w7-ladder/1gb/out/1gb.xstk2` | `/mnt/nvme2n1/erikg/w7-ladder/10gb/out/10gb.xstk2` |
| Output bytes | **619,998,856** | **6,230,545,696** |
| Output SHA-256 | `8d57ab853ee4a58b68de16b5ab53bf8aa88409297c81f796c278984847f9ff0e` | `d8b8f3133487eb4d607c783600555fc3486e6b6d380b74c9c9ec0a2d605048ea` |
| Logical SHA-256 | `bd051d5aa95b6093c7c584fd65d264e2e8aafe234ae9277a3df42d994a736ae5` **exact** | `9b8e8748d4764f9f4da2812edb9fdc04a6d502fa7aa5082044068f732caef41f` **exact** |
| docs / tokens / symbols | 165,626 / 243,864,412 / 244,030,039 | 1,606,585 / 2,454,373,233 / 2,455,979,819 |
| policy / pfp_levels | `xsep_v1_flags1_last_partial_tail` / 7 | `xpm1_pile_seps_meta_v1` / 7 |
| Build wall (monitor / time -v / stats) | 719.363 s / 719.31 s / 719.052 s | 8315.395 s (2h18m35s) / 8315.0 s / 8315.057 s |
| Peak tree RSS (monitor, 2 s) | 4,519,276 kB (4.63 GB time -v max RSS; stats VmHWM 4,632,216 kB) | 15,446,804 kB (~14.73 GiB) at t=469.8 s, 3 procs; max single proc 13,112,532 kB; time -v max RSS 12,994,488 kB; xsa VmHWM stats 9,731,600 kB; rss_end 2,359,984 kB |
| Scratch peak (monitor union) | 4,689,422,924 B (dir walk 4,684,180,049; extra unlinked/mapped 732,090,149) | 71,070,853,830 B (all dir-walk live files at peak; extra unlinked/mapped peak 20,779,175,315) |
| Scratch final bytes | 616,539,047 | 6,204,030,505 |
| Product PFP scratch ledger peak | 442,057,496 B (S3 ledger 4,273,175,959; S2 projected upper bound 25,792,074,452) | 4,446,744,336 B (S3 ledger 43,005,352,451; projected scratch_peak 43,005,352,451) |
| Output `.partial` peak | 619,998,856 | 6,230,545,696 |
| Loadavg start → end | 174.83,167.53,150.51 → 154.30,155.39,152.39 | 153.22,155.06,152.35 → 154.39,152.61,154.09 |
| Refusals | none | none |

Stage timings from `TOKEN_BUILD_STATS`:

- 1GB: tokenize 39,319.53 ms; expansion_total 666,938.60 ms (expansion 654,381.85);
  pack 1,818.84 ms; index_validation 1,187.58 ms; s4_wavelet 5,412.63 ms; s4_decode 5,090.49 ms;
  s4_lf 0.00 ms.
- 10GB: tokenize 370,818.87 ms; expansion_total 7,815,073.54 ms (expansion 7,681,059.40);
  pack 17,844.54 ms; index_validation 12,396.43 ms; s4_wavelet 50,677.18 ms; s4_decode 57,047.74 ms;
  s4_lf 0.00 ms.

Identity/open verification (`xsa token-view --op query`, one pattern
`220 3113 22627`, `--exact-budget 20000 -j 8 --limit 20000`):

- 1GB: rc 0, wall 2.998 s, max RSS 746,652 kB (ST 756,576 kB), `TOKEN_VIEW_OPEN`
  logical `bd051d5a…`, docs 165,626, tokens 243,864,412, symbols 244,030,039,
  `direct_binding=true span_source=direct_tokenizer`; support 9, records 1.
- 10GB: rc 0, wall 26.174 s, max RSS 6,738,944 kB, `TOKEN_VIEW_OPEN` logical
  `9b8e8748…`, docs 1,606,585, tokens 2,454,373,233, symbols 2,455,979,819,
  `direct_binding=true span_source=direct_tokenizer`; support 51, records 1.
  (`TOKEN_VIEW_OPEN index_open_validation_ms=12365.3`, startup 25,458.1 ms.)

## Pins, mismatches, consequences

- 1GB logical pin `bd051d5a…` exact; 10GB/A10 logical pin `9b8e8748…` exact.
- 1GB output bytes exact vs W131 (`619,998,856`), 10GB bytes exact vs W122 k0
  (`6,230,545,696`); output SHA differs from the historical binaries
  (`9636ce9a…` 1GB / `526d6ca5…` 10GB) only via manifest/source binding as
  expected (recorded honestly; independently re-hashed with `sha256sum`).
- No refusal / `REFUSAL` line in either build (no free-space refusal; pre-build
  free 5.51 TB, required 54.16 GB for 10GB).
- 10GB measured scratch union peak (71.07 GB) exceeded the product projected
  `scratch_peak`/`ledger_s3` (43.01 GB); 1GB measured peak (4.69 GB) exceeded
  its S3 ledger (4.27 GB). The S3-LAYERFLAT live flat files are the measured
  peak; this is telemetry-only under the no-fixed-cap policy.
- 10GB tree RSS peak (15.45 GB) is the sum of xsa (~2.33 GB) and the `pfp_lift`
  helper child (13.11 GB) during S1/S2; xsa's own VmHWM at end was 9.73 GB.
  Far below the old W122 product (79.87 GB tree RSS sample).
- Wall is host-load dependent: loadavg stayed ~150-180 on 256 CPUs. 10GB wall
  8,315 s vs linear 100MB projection 68.6 s × 100 = 6,860 s (1.21×) and S0
  projection 3,483 s (2.39×). 1GB wall 719 s vs 100MB projection 686 s (1.05×)
  and S0 projection 349 s (2.06×). Note S3 `route_sweep` remains serial:
  1GB expansion 654 s, 10GB expansion 7,681 s (11.7×).
- 100MB was not rerun (already validated: logical `39bf09c4…`, bytes
  62,395,272, wall 68.635 s, loadavg 155.36, peak RSS 2,347,652 kB).
- No 100GB or 1TB run was started or authorized here.

Artifacts under `/mnt/nvme2n1/erikg/w7-ladder/`:
`ladder_results.json` (combined machine-readable), `1gb/{summary.json,build_record.json,state.json,logs/,out/,scratch-build/}`,
`10gb/{summary.json,build_record.json,state.json,logs/,out/,scratch-build/,monitor_external.jsonl}`,
`run_w7_ladder.py`, `external_monitor.py`, `ladder_1gb.log`, `ladder_10gb.log`,
`sha256_verify.log`.
