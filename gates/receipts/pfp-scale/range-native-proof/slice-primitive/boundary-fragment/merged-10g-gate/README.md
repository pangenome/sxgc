# W17: fresh full 10 GB exact product gates on main f4515488 (W8/W9/W10/W12/W13/W14/W15 merged)

Base: main `f451548879a03632112fdb54e0a6a5fb86c6bef0` ("merge: gated bounded
first-divergence Route lookahead (W14)"); isolated worktree only, no push/merge,
no production-code edit, no Emender/Tier-2/Architecture-B edit.  Receipt commit
only.  Both arms are full end-to-end 10 GB builds through the compiled
production `xsa build --range-native-fragments` executor with the known exact
geometry from M1/M4/M5:

```
--range-native-groups 64 --range-native-workers 32 --range-native-expand-lanes 32
--range-native-target 50000000 --range-native-grant 4294967296 --range-native-cap 4294967296
--expected-sha 5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7 --expected-size 7780454408
```

Inputs: raw `/mnt/nvme2n1/erikg/pf-10gb.txt` (10,000,000,000 B, SHA-256
`178f411b...`), map `/mnt/nvme2n1/erikg/pilemap100` (`seps.bin` 66,494,092 B,
SHA-256 `daab7cf7...`), saved columns
`/mnt/nvme2n1/erikg/ladder/d10g-scratch/.xsa-pfp-5ad56391be2f15bb/columns`
(parse.u64 2,545,315,904; inverse 2,545,315,904; phrases.ref 5,627,345,352;
vocab 12,880,853,680; histogram 2,048; total 23,598,832,888 B).  Fresh scratch,
work and output under `/mnt/nvme1n1/erikg/w17/10g-default` and
`/mnt/nvme1n1/erikg/w17/10g-gated`, fresh 100 MB smoke dirs under
`/mnt/nvme1n1/erikg/w17/`.  `/mnt/nvme1n1` free before build 8,398,615,982,080 B,
after both 10 GB arms 8,321,024,020,480 B.

All timed commands were pinned `taskset -c 0-63` (64 distinct physical cores on
node 0) and wrapped in `/usr/bin/time -v`; host is shared (`host.txt`,
`load-concurrency.txt`).  Canonical comparison container
`/mnt/nvme2n1/erikg/TAPEREADER/sandbox/onemode-gates-131037/g10/i.sxi2`
(7,780,454,408 B, SHA-256 `5f133df3...`).

## 1. Identity and helper bundle (not the launcher banner)

Both production builds are clean `git=f451548879a03632112fdb54e0a6a5fb86c6bef0`
with identical `source_sha256=ab2b022dccb5d662feb5115eee115715eeffd2b11ad65e931616da0e116b0d4c`
and 12 stage hashes.  `xsa version --json` (`arm1-default/identity.json`,
`arm2-gated-route-lookahead/identity.json`) and the extracted bundle manifests
were checked directly:

| build | bundle (SHA256 of MANIFEST.sha256) | xsa binary SHA256 | git dirty | manifest files / mismatches |
|---|---|---|---:|---:|
| default clean main | `23c652d377e970595c1acf416df6b8e540f2069b22ff4e7034eba8626140a3c9` | `db607c6233ab248a98e671c87e12e9d098b393ccf206ba86851b8358a05c37a9` | false | 49 / 0 |
| gated `XSA_BUILD_PARALLEL_ROUTE_REFINE=1` | `3296f8fd7a6a9be5327a6108a69357c6a6d36bd873a29fb71ec309571fd3ee78` | `a6ccb8a8d6e5a543ba80fda30a95dee58a9a95e037b17d2d12d3c372e55eba46` | false | 49 / 0 |
| 3-flag compile smoke | `ea3ae43d216fea10713430db177b470e87d8eff8bd14363643ae7c560a1c6d4f` | `bb6d86a18af772f4c3478c08e6908de30762b5c150ffa856e5c150ad8275bbf8` | false | 49 / 0 |

Each `bundle-verify.txt` recomputes SHA-256 of every manifest-covered file in
`~/.cache/xsa/<bundle>/` and matches the manifest's `git`, `source_sha256` and
per-stage hashes (for example default `range_fragment=ffb974bd...`,
`xsa_finish=be64ee80...`, `range_native=c5df836d...`; gated
`range_fragment=b7ae295d...`; 3-flag `range_fragment=402b3a37...`,
`xsa_finish=bccf48d2...`).  `bundle::resolve()` verifies these bytes on every
helper launch.

`XSA_IDENTITY`: the internal `--range-native-internal` dispatch does not call
`identity::Launch::check`, so the range-fragment `journal.json` contains the
input/geometry `identity` object but no `XSA_IDENTITY` launch line (same as the
M1 10 GB confirmation).  Identity was therefore verified from `xsa version
--json`, the bundle manifest hashes above, and an independent default no-flag
100 MB build with the same binaries that wrote the launch line into its
`checkpoint.journal` (`arm1-default/xsa-identity-launch.journal`:
`XSA_IDENTITY version=0.1.0 git=f4515488... source_sha256=ab2b022d... bundle=23c652d3...`;
`smoke-3flag/default100m.checkpoint.journal`: same git/source, bundle
`ea3ae43d...`, git clean).

## 2. Arm 1 — default clean main (no compile gate, no runtime env)

Command: `arm1-default/command.sh` (exact command in `commands.txt`), fresh
work `/mnt/nvme1n1/erikg/w17/10g-default/work`, wall 2026-12-17T18:01:56Z →
18:46:24Z.

### Exact result

- `rc=0`, `RANGE_FRAG_DONE index=... bytes=7780454408 sha256=5f133df3...`.
- GNU time: **39:27.35 (2367.35 s)** wall, user 56,038.04 s + sys 1,611.01 s
  = 57,649.05 CPU-s (**24.35 avg cores** over 64 pinned cores; 2435% CPU),
  **max RSS 100,946,228 KiB (96.27 GiB)**, 166,336,936 FS output blocks.
- Plan SHA-256 `d126dae1b9431c369a5151df461166f6048f380df94ee7ca686402015d5e6d5e`
  (5,926 B; same as `production-10g`/M1); trailer
  `7039b9f57c24cc47d99f0b134b9be24763fec633adc8e20d8df3f1a080fcb4b7`
  (368,694,320 B); index SHA 7,780,454,408 B and **external `cmp_rc=0`** vs
  the canonical container (`arm1-default/cmp.txt`, `index.sha256`).

### Contract checks

- 64/64 ranges: one `RANGE_FRAG_ROUTE_BUILD builds=1` line
  (`wall_s=205.114684 cpu_s=3712.668637 maxrss_kib=22382076`); one
  `PFP_PAYLOAD path=` line (12,098,947,200 B unlinked file-backed posting
  extent, `posting_ram=0`); 64 `RANGE_FRAG_SCAN` and 64 `RANGE_FRAG_RANGE`
  lines.
- 64/64 `full/range.<g>/context.stderr` files each have one `SIDEBAND_TIME`
  line and `text_at_calls=0`; zero nonzero `text_at_calls` values
  (`arm1-default/contexts.txt`).
- Zero `rows.*`, `sideband.*`, `*.transport`, `*.runs` files anywhere under
  work (`arm1-default/spool-files.txt`).
- Journal: `format=xsa-range-fragment-v4`, `state=complete`, `ranges=64`,
  `writer_mode=chi-only`, `tail_contract=xsa-range-tail-v2`,
  `group_log.format=xsa-range-fragment-group-log-v1`, 64 `groups.ndjson`
  records (g=0..63, all `writer_mode=chi-only`), group set digest
  `819821cc5ae30eac7496d623ec51b9787ad73baa0fb067b674d5b49548be12c9`
  (path-dependent; index/trailer basis digests are checked by the journal).
- `RANGE_FRAG_RETAIN ranges=64 lanes=32 batches=1 oversize_batches=1
  slot_cap=81844151 total_slot_capacity=2619012832 retained_ranges=0
  nonretained_ranges=64` (all ranges fit the bounded two-pass `run` path;
  no replay order calls).

### Phase lines and timing

| line (seconds unless noted) | arm 1 |
|---|---:|
| `PFP_VIEW_PHASES` total (census / scatter / plcp / rmq) | 25.867 (3.715 / 6.088 / 15.721 / 0.244) |
| `PFP_VIEW_SCRATCH` scratch = peak | 7,437,094,933 B |
| `RANGE_FRAG_ROUTE_BUILD` builds=1 | 205.115 (CPU 3,712.669; maxrss 22,382,076 KiB) |
| `RANGE_FRAG_ROUTE_PHASES` view_s / route_s / route_wall_s | 26.379 / 178.735 / 205.115 |
| `PFP_RADIX_PHASES` root_census / root_plan / root_encode / refine / refine_decode / refine_encode | 6.289 / 0.037 / 37.630 / 134.082 / 64.531 / 69.518 |
| `PFP_RADIX_PHASES` refine_parents / steps / splits / refined_offsets / root_offsets | 66 / 211 / 66 / 5,714,458,926 / 9,129,290,112 |
| `PFP_RADIX_PHASES` posting_extent = posting_peak / census_bytes / posting_read_bytes / write_bytes | 12,098,947,200 / 23,973,039,148 / 6,485,079,424 / 25,129,865,216 |
| `PFP_RADIX` w / buckets / max_bucket / depth_passes / ranges / final_bands / root_buckets / max_depth | 25 / 40576 / 49,725,387 / 24 / 297 / 297 / 31355 / 25 |
| `RANGE_FRAG_PLAN_PHASES` plan_s; edge_jobs / edge_rows / edge_peeks; parallel_workers / max_in_flight | 31.370; 0 / 0 / 63; 32 / 32 |
| `RANGE_FRAG_WIRES_PHASES` wires_s (oversize_scan / lane_prepare / compose / save) | 890.659 (890.543 / 0.011 / 0.043 / 0.060) |
| `RANGE_FRAG_WIRES` runs / fresh / open / order_s / expand_s | 3,474,883,891 / 61 / 2 / 11,929.673 / 11,391.466 |
| `RANGE_FRAG_RUN` wall_s (order_s / expand_s / rows) | 1,056.252 (12,207.935 / 15,823.863 / 10,000,000,000) |
| `RANGE_FRAG_SESSION_PHASES` plan / wires / run / session_wall | 31.371 / 898.003 / 1,056.252 / 2,191.354 |
| `RANGE_NATIVE_SELF` helper wall / user / sys / maxrss_kib | 2,196.593 / 51,839.277 / 1,130.903 / 100,946,228 |
| `RANGE_FRAG_ASSEMBLE_HASH` assemble_wall_s / hash_wall_s | 82.333 / 7.425 |
| `BOUNDARY_ASSEMBLE_PROFILE` total_s (m1 payload / directory / chi_raw / chi_runs) | 82.260 (3,200,571,304 B / 54,295,072 B / 2,676,925,006 / 372) |
| `RANGE_NATIVE_SELF` assembly helper wall / user / sys / maxrss_kib | 82.263 / 905.502 / 212.570 / 2,069,528 |
| `RANGE_FRAG_COORDINATOR` fold_wall_s / group_hash_wall_s / post_helper_tail_s / total_wall_s | 53.918 / 2.924 (256 files, 29,619,380,157 B) / 146.949 / 2367.342 |

Range walls (from `RANGE_FRAG_RANGE`): 64 ranges, min 259.696 s, median
434.361 s, max 707.407 s, sum 28,050.468 s (contended host).

## 3. Arm 2 — gated Route parallel + lookahead

Compile gate `XSA_BUILD_PARALLEL_ROUTE_REFINE=1`; runtime
`PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 PFP_ROUTE_POOL=64`; same
full 10 GB geometry/inputs/pin, fresh work
`/mnt/nvme1n1/erikg/w17/10g-gated/work`, wall 2026-12-17T18:51:17Z →
19:30:27Z.  `arm2-gated-route-lookahead/command.sh`.

### Exact result

- `rc=0`, exact pin `5f133df3...`, 7,780,454,408 B,
  **external `cmp_rc=0`**; plan SHA identical to arm 1
  `d126dae1...`; trailer SHA identical `7039b9f5...` (368,694,320 B).
- GNU time: **37:19.37 (2239.37 s)** wall, user 53,803.30 s + sys 1,400.99 s
  = 55,204.29 CPU-s (**24.65 avg cores**; 2465% CPU), **max RSS 100,985,036
  KiB (96.31 GiB)**, 165,946,144 FS output blocks.
- Contract checks identical to arm 1: one `RANGE_FRAG_ROUTE_BUILD builds=1`
  (`wall_s=173.967531 cpu_s=3341.547738 maxrss_kib=22385796`), one
  `PFP_PAYLOAD`, 64/64 contexts `SIDEBAND_TIME` + `text_at_calls=0`, zero
  spool files, journal v4 `writer_mode=chi-only`,
  `tail_contract=xsa-range-tail-v2`, 64/64 group records, 0 retained / 64
  nonretained ranges.

### Route parallel + lookahead diagnostics

```
PFP_ROUTE_LOOKAHEAD mode=first_divergence L=128 generations=3 bin_cap=513
  parents=39 passes=39 stops=4 open_windows=0 gen_fallbacks=0 digit_fallbacks=35
  extra_decodes=4 max_children=44 look_bytes=460288
PFP_ROUTE_PARALLEL mode=lookahead team=32 pool=32 credit_budget_min=4293563024
  credit_configured=4293675192 credit_peak=11913216 waves=2 max_wave=38 window=8
  windows=6 max_window=8 extent_reserve_peak=1022310792 extent_credit=0 splits=39
  jobs=1248 log_events=0 fallback=0
```

`PFP_ROUTE_POOL=64` was requested; the documented clamp sets `pool=32=team`.
No `PFP_ROUTE_PARALLEL_FALLBACK` and no `PFP_ROUTE_REFINE_REFUSED` line.

### Phase lines and timing

| line (seconds unless noted) | arm 2 | vs arm 1 |
|---|---:|---:|
| `PFP_VIEW_PHASES` total (scatter / plcp / rmq) | 26.424 (5.956 / 16.494 / 0.247) | +2.2% |
| `RANGE_FRAG_ROUTE_BUILD` builds=1 | 173.968 (CPU 3,341.548; maxrss 22,385,796 KiB) | **-15.2%** |
| `RANGE_FRAG_ROUTE_PHASES` route_s | 147.006 | -17.8% |
| `PFP_RADIX_PHASES` root_census / root_encode / refine / decode / encode | 6.451 / 39.135 / 100.669 / 51.333 / 49.298 | refine **-24.9%** |
| `PFP_RADIX_PHASES` refine_parents / steps / splits | 39 / 184 / 39 | -40.9% / -12.8% |
| `PFP_RADIX_PHASES` refined_offsets / root_offsets | 3,442,399,914 / 9,129,290,112 | **-39.8%** / same |
| `PFP_RADIX_PHASES` posting_peak / census_bytes / posting_read_bytes / write_bytes | 12,534,629,464 / 28,441,514,015 / 4,570,765,816 / 24,929,341,440 | **+3.6%** / +18.6% / -29.5% / -0.8% |
| `PFP_RADIX` w / buckets / max_bucket / depth_passes / ranges / final_bands / root_buckets / max_depth | 25 / 36221 / 49,725,387 / 24 / 297 / 297 / 31355 / 25 | plan fields same; work counters differ |
| `RANGE_FRAG_PLAN_PHASES` plan_s / edge_peeks / parallel_workers | 32.039 / 63 / 32 | +2.1% |
| `RANGE_FRAG_WIRES` wires_s / runs / fresh / open | 879.731 / 3,474,883,891 / 61 / 2 | -1.2% |
| `RANGE_FRAG_RUN` wall_s / rows | 985.564 / 10,000,000,000 | -6.7% |
| `RANGE_FRAG_SESSION_PHASES` plan / wires / run / session_wall | 32.040 / 886.615 / 985.564 / 2,078.800 | -5.1% |
| `RANGE_NATIVE_SELF` helper wall / user / sys / maxrss_kib | 2,083.554 / 50,260.933 / 1,016.673 / 100,985,036 | -5.1% |
| `RANGE_FRAG_ASSEMBLE_HASH` assemble_wall_s / hash_wall_s | 81.312 / 5.243 | -1.2% |
| `RANGE_FRAG_COORDINATOR` fold / group_hash / post_helper_tail / total | 41.531 / 2.998 / 131.435 / 2239.361 | -23.0% / +2.5% / -10.6% / -5.4% |

Range walls: 64 ranges, min 244.012 s, median 394.623 s, max 650.128 s, sum
25,836.488 s.

### Work comparison (load-independent counters)

Lookahead reduced Route parent passes (`66 → 39`), splits (`66 → 39`),
`refined_offsets` (`5,714,458,926 → 3,442,399,914`, -39.8%) and cumulative
`posting_read_bytes` (`6.485 → 4.571 GB`, -29.5%), with `write_bytes` slightly
lower.  It scanned more logical digit bytes (`census_bytes` +18.6%) and
reserved a slightly larger posting peak (`12.099 → 12.535 GB`, +3.6%, +435.7 MB)
because multiway children reserve more one-window extent; `max_children=44`,
`extent_reserve_peak=1.022 GB`, `credit_peak=11.9 MB`.  Exact plan, trailer and
output are identical.

## 4. Comparison with M1 and M5 (honest limits)

Same geometry as M1's independent 10 GB confirmation (64 groups / 32
workers / 32 lanes / target 50M / 4 GiB):

| quantity | M1 10 GB confirm (cited) | arm 1 default | arm 2 gated |
|---|---:|---:|---:|
| wall | 41:57.56 (2517.56 s) | 39:27.35 (2367.35 s, -5.97%) | 37:19.37 (2239.37 s, -11.05%) |
| user + sys CPU s | 49,165.59 + 1,728.03 | 56,038.04 + 1,611.01 (+14.0% user) | 53,803.30 + 1,400.99 (+9.4% user) |
| avg cores | 20.22 | 24.35 | 24.65 |
| max RSS | 166,397,800 KiB (158.7 GiB) | 100,946,228 KiB (96.3 GiB, -39.3%) | 100,985,036 KiB (96.3 GiB, -39.3%) |
| one Route build | 246.481 s / 3,472.15 CPU-s | 205.115 s / 3,712.67 CPU-s | 173.968 s / 3,341.55 CPU-s |
| wires | 828.677 s | 890.659 s | 879.731 s |
| assembly | 212.244 s | 82.263 s | 81.270 s |
| session helper wall | 2,193.585 s | 2,196.593 s | 2,083.554 s |
| pin / cmp | exact / cmp_rc=0 | exact / cmp_rc=0 | exact / cmp_rc=0 |

Caveats: (1) M1's confirmation predates this main's later merged lanes
(chi-only writer, tail-v2, W4/W5/W8/W9/W10/W13/W14), so CPU/work differences
are not solely geometry; (2) M1 ran unpinned at load 9.36–25.22, while both W17
arms are pinned to 0-63 and ran through shared-host load excursions up to 69
(arm 1) and 64 (arm 2), which can inflate user CPU via OpenMP spinning and makes
the wall deltas contended upper-bound observations; (3) the assembly drop
reflects M2 streaming assembly already in main, not W17.

M5 10 GB reference (different geometry: groups 512, workers/lanes 64, target
100M clamped 13,682,832, 1 GiB/lane; load 23.82→26.34): 1268.37 s, 45,364.3
CPU-s, 35.77 avg cores, 67.27 GiB max RSS, Route 242.09 s, Wires 532.62 s,
run 254.26 s, exact pin `5f133df3...`.  W17 deliberately ran the M1/M4/M5
known exact geometry (64 groups / 32 lanes / 4 GiB / 50M target) and did not
re-run a matched M5 default-geometry 10 GB gate or any gated 64-lane arm; no
direct ranking against M5 is claimed.

## 5. Three-flag compile smoke (no combined runtime claim)

`XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1 XSA_BUILD_PARALLEL_ROUTE_REFINE=1
XSA_BUILD_COMPRESSED_CHI_CHUNKS=1` release build compiled clean (4:11,
`smoke-3flag/build.log`, identity bundle `ea3ae43d...`, git clean).  Runtime
envs were unset (`env -u ONE_EXPANSION_PROTOTYPE -u PFP_PARALLEL_ROUTE_REFINE
-u PFP_COMPRESSED_CHI_CHUNKS`):

- targeted 100 MB `--range-native-fragments` exact run (16 groups/workers/lanes,
  target 1,000,000, grant/cap 200 MiB): exact pin `ee8d83b1...`, 91,598,584 B,
  `cmp_rc=0` vs `/tmp/alt-run-1-2/index`, one `RANGE_FRAG_ROUTE_BUILD builds=1`,
  no runtime gate line (`smoke-3flag/rf100m.*`, 21.03 s).
- default no-flag 100 MB `xsa build` with the same binary: exact pin
  `ee8d83b1...`, 91,598,584 B (17.63 s), `XSA_IDENTITY` in
  `smoke-3flag/default100m.checkpoint.journal`.

No one-expansion+compressed or parallel runtime combination is claimed.

## 6. Memory and working disk

`posting_ram=0` in both arms; the posting extent was an unlinked file-backed
scratch file (12.10 GB arm 1; 12.53 GB arm 2) and View scratch was unlinked
file-backed (7,437,094,933 B peak).  Peak RSS was 96.3 GiB both arms, dominated
by the fixed 4 GiB/lane × 32 lane pool policy (not corpus-proportional
anonymous memory).

| component (bytes) | arm 1 | arm 2 |
|---|---:|---:|
| columns input (nvme2n1) | 23,598,832,888 | 23,598,832,888 |
| View scratch peak (unlinked file-backed) | 7,437,094,933 | 7,437,094,933 |
| posting extent / peak (unlinked file-backed) | 12,098,947,200 | 12,534,629,464 |
| retained artifacts excluding index (`du -sb`) | 30,053,886,050 | 30,053,879,061 |
| output index | 7,780,454,408 | 7,780,454,408 |
| sum of components (M5 convention estimate) | 80,969,215,479 (~75.4 GiB) | 81,404,890,754 (~75.8 GiB) |
| `WORK` `du -sm` total incl. index | 36,084 MB | 36,084 MB |

Retained artifacts detail (arm 1/arm 2 identical within a few KiB):
`full` 22,133,014,959 / 22,133,014,817 B; `fragments` 7,498,698,125 B;
`trailer` 368,694,320 B; `wires` 40,833,856 B; `carries` 12,458,464 B.

## 7. Findings, limits and questions

- Exactness holds on both full 10 GB gates: identical pin/size, external
  `cmp_rc=0`, identical plan SHA and trailer SHA, 64/64 contexts
  `text_at_calls=0`, one Route build, no spool, chi-only journal v4/tail-v2.
- Gated W10/W13/W14 Route parallel+lookahead is exact on this 4 GiB/32-lane
  10 GB geometry and reduces Route parent passes/refined offsets by ~40% with a
  +3.6% posting peak; it completed with `fallback=0`, no refusal.
- Wall comparison arm 2 vs arm 1 is -5.4% (2367.35 → 2239.37 s) under
  different contended-load windows; this is directional, not a controlled
  speedup claim.
- The workload's `--range-native-internal` path does not emit `XSA_IDENTITY`
  in its journal (pre-existing); provenance was established by version JSON,
  full bundle-manifest hashing and a default-path launch journal.  If the
  acceptance gate requires an `XSA_IDENTITY` line in the range-fragment journal
  itself, that is a separate production change outside W17's no-code scope.
- No 100 GB, default-activation, one-expansion, compressed-chi combined,
  Emender, Tier-2 or Architecture-B claim is made.

## 8. Files

- `arm1-default/`, `arm2-gated-route-lookahead/`: `command.sh`, `time.txt`,
  `stdout.log`, `stderr.log`, `stages.stderr`, `assemble.stderr`,
  `fold.stderr`, `journal.json`, `groups.ndjson`, `range-plan.txt`,
  `index.sha256`, `cmp.txt`, `contexts.txt`, `spool-files.txt`, `phases.txt`,
  `identity.json/txt`, `bundle-verify.txt`, `xsa.sha256`, `build.log`,
  `build.time.txt`, `load-*.txt`, `concurrent-*.txt`; arm 2 also
  `route-parallel.txt`; arm 1 also `xsa-identity-launch.journal` and
  `default100m.*`.
- `smoke-3flag/`: three-flag build log/time/identity/bundle verify,
  `rf100m.*` exact 100 MB run, `default100m.*` XSA_IDENTITY launch.
- `metrics.tsv`, `metrics.json`, `sha-cmp.txt`, `load-concurrency.txt`,
  `commands.txt`, `host.txt`.
