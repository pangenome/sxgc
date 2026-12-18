# W45: full 100 GB exact product gate at workers=lanes=256 with explicit bounded private controls

Base: `main` `6bb40bf34f90e257d73b4e310cf6e90f062330fc` ("merge: wide 256-lane
preflights and Route frontier refusal receipt (W44)"). Isolated worktree only;
**no production code edits**; receipt commit only; no push/merge; no
Emender/Tier-2/Architecture-B edits. No accepted M5/W37/W44 artifact was
overwritten, deleted, or modified (read-only `stat`/`cmp`/reference paths only).
This lane retries the W44 full 100 GB width-256 gate with the W37 two-pass
production shape and all four runtime gates, **plus two explicitly declared
bounded private controls**: `PFP_ROUTE_POOL=256` and
`PFP_ROUTE_CONSTRUCTION_FRONTIER=4096`. The carry-ordered fused gates
(`ONE_EXPANSION_FUSED_OVERSIZE` / `ONE_EXPANSION_FUSED_MULTIRANGE`) were **not**
used.

## 0. Result in one paragraph

The full 100 GB width-256 gate **completed with `rc=0`** under the explicitly
declared controls: exact canonical output pin
`312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`, size
**69,146,841,904 B**, external `cmp_rc=0`, 512/512 contexts
`text_at_calls=0`, no spool/temp/state/group leftovers, journal
v4/chi-only/tail-v2 with 512 group records, exactly one Route build
(`builds=1`, wall **4,530.322575 s**), one row expansion
(`0 + 100,000,000,000`), 512/512 valid chunk files (369,291 chunks,
38,403,295,824 B) with exact reconciliation, and paged Route
directory/construction/shared immutable plan active (`bands=20,030`,
`plan_builds=1`, `plan_adopts=512`, `frontier_reserved=4096`,
`frontier_peak=1487`, `pool=256`). GNU wall was **3:58:30 (14,310 s)**,
CPU **1,408,577.37 s (133,7637.52 user + 70,939.85 sys; 98.43 avg cores)**,
GNU max RSS **352,541,284 KiB (~336.3 GiB)**, sampled PSS peak
**352,823,415 KiB** (anon peak 155,142,576 KiB, file peak 213,410,392 KiB), work
disk **114,312,640,967 B**, output **69,146,841,904 B**. The 256-wide plan
necessarily differs from W37 (prelim slots 11,294,720 / final slots 11,160,739
vs W37 18,243,776 / 18,191,360; capacity target 8,471,040 vs 13,682,832;
jobs/bands 20,030 vs 12,372; plan sha `5afee243...` vs `dfdc4285...`; 51/512
range boundaries identical, 461/512 different), while the output pin and
trailer (`ad23d48b...`, 2,305,821,176 B) are exact. Wall is **0.9296x W37
(7.0% faster)** but still **2.1662x the 6,606 s one-day 100 GB-equivalent
budget** (Wires+Run 8,366.2 s = 1.2665x budget). **Prerequisite before
default:** the wide gate only succeeds with explicit bounded controls/accounting
(frontier credit and Route pool); W44's default-control refusal
(`frontier_credit required=1025 budget=1024 live=1024`) is not fixed by
silently using default envs. Defaulting still requires an approved private
control/accounting decision and re-measurement.

## 1. Gates and identity

Fresh gated build from clean `git=6bb40bf34f90e257d73b4e310cf6e90f062330fc`
(`dirty=false` before receipt files were added),
`CARGO_TARGET_DIR=/tmp/w45-target-gated`, with all four private compile gates:

```
XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1 XSA_BUILD_PARALLEL_ROUTE_REFINE=1
XSA_BUILD_COMPRESSED_CHI_CHUNKS=1 XSA_BUILD_PAGED_ROUTE_DIRECTORY=1
cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

`xsa/build_tools.py` maps these to `-DONE_EXPANSION_PROTOTYPE`,
`-DPFP_PARALLEL_ROUTE_REFINE`, `-DPFP_COMPRESSED_CHI_CHUNKS`,
`-DPFP_PAGED_ROUTE_DIRECTORY`. Build wall **4:14.38** (user 404.06 s,
sys 36.32 s, max RSS 3,262,176 KiB; `identity/build-gated.time.txt`).

| identity | value |
|---|---|
| `xsa version --json` | `version=0.1.0 git=6bb40bf34f90e257d73b4e310cf6e90f062330fc dirty=false source_sha256=c927f1fe50a45282ac15ff6c889ebe102b4de926c4ffc0219caebacfe9540e34 bundle=5d7efe7113c9b691e8a751255bc93171766c85667f709f9a8bf060a6fc881423` |
| binary SHA-256 | `95ad711dce31b13e45a45c5ea7eebebf5d5daf537ef6d92927588b922c3aef57` |
| bundle (SHA-256 of MANIFEST) | `5d7efe7113c9b691e8a751255bc93171766c85667f709f9a8bf060a6fc881423` |
| manifest verify | 49 files checked, 0 mismatches; `manifest_matches_expected True` (`identity/bundle-verify-gated.txt`) |
| selected stage hashes | `range_fragment 6f35f7f7...`, `range_native 5b54f804...`, `pfp_rows 7a5df218...`, `pfp_parse 9e9f27fb...`, `xsa_finish 2de7e979...` |
| source/build logs | `identity/version.json`, `identity/version.txt`, `identity/xsa.sha256`, `identity/MANIFEST-build.sha256`, `identity/build-gated.log`, `identity/build-gated.time.txt`, `identity/git-status-before.txt` |

`chi_witness_chunks_test` was compiled from this main with
`-DPFP_COMPRESSED_CHI_CHUNKS` (`g++ -std=c++17 -O2`, SHA-256 `2431fc88...`,
same binary hash as W44) and its selftest passed:
`CHI_CHUNKS_SELFTEST_PASS roundtrips=108 determinism=136 queries=2400
refusals=22 pool_fd_bound=3 zero_witness=1 union=1 cursor_windows=38025
cursor_merges=7060 append_merges=6 append_determinism=4`
(`identity/chi-unit-selftest.stdout.log`).

## 2. Explicit bounded private controls (declared, not implicit)

Every preflight and the full gate used the W37 two-pass runtime envs plus:

```
export ONE_EXPANSION_PROTOTYPE=1 PFP_COMPRESSED_CHI_CHUNKS=1 \
       PFP_PARALLEL_ROUTE_REFINE=1 PFP_ROUTE_LOOKAHEAD=128 \
       PFP_ROUTE_POOL=256 PFP_PAGED_ROUTE_DIRECTORY=1 \
       PFP_ROUTE_CONSTRUCTION_FRONTIER=4096
unset ONE_EXPANSION_FUSED_OVERSIZE ONE_EXPANSION_FUSED_MULTIRANGE
```

No `PFP_ROUTE_CONSTRUCTION_PAGES/CREDIT/WORK_CREDIT`, no
`PFP_ROUTE_CREDIT`, no `PFP_ROUTE_EXTENT_CREDIT`, no fused envs were set.

- **`PFP_ROUTE_CONSTRUCTION_FRONTIER=4096`**: `CONS_MAX_FRONTIER_FRAMES=65536`,
  default `CONS_DEFAULT_FRONTIER_FRAMES=1024`; 4096 is 4x default and well
  below the 65,536 cap. W44's full width-256 arm refused at
  `PFP_ROUTE_CONSTRUCTION_REFUSED kind=frontier_credit required=1025
  budget=1024 live=1024` after 48 Route floor lines, with 2,058 root bands and
  `frontier_reserved=1024`. W45's full run observed
  `frontier_reserved=4096`, `frontier_peak=1487`, `wave_peak=1487`
  (`frontier_peak > 1024`, so the default 1,024 is insufficient by at least
  463 frames; 4,096 leaves 2,609 frames headroom). The control is bounded in
  the code (<=65,536) and in memory: 64 frontier pages at 256 team
  (`1,314,816 B` stride), declared construction file extent 539,078,656 B
  (sparse input 33 + frontier 64 + output 313 pages), touched
  486,486,016 B; `work_credit_bytes=work_required_bytes=47,956,224` (+147,456 B
  over the 1024-frame team-256 work credit); in-memory per-slot arrays are
  `3 * 8 * 4096 = 98,304 B`; the 8-page cache credit is 10,518,528 B.
- **`PFP_ROUTE_POOL=256`**: `parallel_route_precheck` uses
  `min(PFP_ROUTE_POOL, team) = 256`, so Route refine ran with
  `PFP_ROUTE_PARALLEL mode=lookahead team=256 pool=256 ... fallback=0`
  (447 waves, max_wave 1483, 996 windows, splits 4953, jobs 1,267,968,
  `credit_budget_min=1,015,039,888`, `credit_peak=726,446,080`,
  `extent_reserve_peak=4,890,799,384`). W44's env capped Route at 64
  (`PFP_ROUTE_POOL=64`, `pool=min(64,team)`).
- **Accounting**: `RANGE_NATIVE_PLAN_CAPACITY` remains unchanged by the
  frontier knob at plan time (`workers=256 descriptors=84,966,237,833
  grant=1,073,741,824 slots=11,294,720 requested_target=100,000,000
  capacity_target=8,471,040 target=8,471,040 action=clamp`); construction
  credit/work credit and the fixed slot floor are recorded explicitly in the
  logs and below.

**Reading:** this receipt proves width-256 *can* complete exactly under
explicit bounded controls. It does **not** make those controls default; a
default decision must first declare/approve the frontier accounting fix
(observed peak 1,487) and Route pool policy (observed cap 64 -> 256), and
re-measure. Because both knobs changed together, this run does not isolate
their individual contributions.

## 3. Width-256 preflights (100 MB and 1 GB, exact pins, controls active)

Inputs/columns (read-only):
- 100 MB raw `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw`
  (100,000,503 B), map `.../inputs/map`, columns `/tmp/range-summary-100m/columns`.
- 1 GB raw `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw`
  (1,000,000,665 B), map `.../in/map`, columns
  `/mnt/nvme2n1/erikg/ladder/d1g-scratch/.xsa-pfp-88afe00515761d2a/columns`.

Both ran the W37 two-pass production shape (`--range-native-fragments`, all
four runtime gates, no fused env, **same explicit controls**:
`PFP_ROUTE_POOL=256`, `PFP_ROUTE_CONSTRUCTION_FRONTIER=4096`) with
`--range-native-groups 512 --range-native-workers 256
--range-native-expand-lanes 256 --range-native-grant 1073741824
--range-native-cap 1073741824`, pinned `taskset -c 0-255`; targets were
400,000 (100 MB) and 4,000,000 (1 GB) exactly as W44 so plan job/range counts
reached >=256.

| preflight | pin / size | rc | wall (s) | CPU s (user+sys) | avg cores | max RSS | lanes | ranges | target | slots prelim/final | plan sha | frontier reserved/peak |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|
| 100 MB | `ee8d83b1...` / 91,598,584 B **exact** | 0 | 14.87 | 1,477.02 (1,153.94+323.08) | 99.33 | 6,430,012 KiB (6.13 GiB) | 256 | 426 | 400,000 | 16,792,295 / 13,889,911 | `d61977ca...` | 4096 / 50 |
| 1 GB | `5aa10bac...` / 846,903,896 B **exact** | 0 | 99.76 | 9,014.10 (7,928.72+1,085.38) | 90.36 | 48,243,604 KiB (46.0 GiB) | 256 | 394 | 4,000,000 | 11,294,720 / 11,177,067 | `d049b88a...` | 4096 / 55 |

Preflight contract evidence (`logs/preflight-100m/`, `logs/preflight-1g/`):
- `lanes=256 workers=256`; one Route build (`builds=1`); paged directory
  publish/final active (`plan_builds=1`, digests `0e8d8ee4...` 100 MB /
  `fb59fe06...` 1 GB); shared immutable plan `publishes=1`.
- 100 MB: 426/426 contexts `text_at_calls=0`; journal v4/complete/chi-only/
  tail-v2, groups 426; chunks 721 / 43,552,205 B, raw==unique 29,716,347,
  header mismatches 0; retained all 426 (`RANGE_FRAG_RUN ranges=0
  adopted_retained=426`); Route construction `mode=serial` with
  `PFP_ROUTE_PARALLEL_FALLBACK reason=resident_postings wire=120282736
  limit=403343100` (same resident-postings fallback as W44 preflight),
  `frontier_reserved=4096 frontier_peak=50`.
- 1 GB: 394/394 contexts `text_at_calls=0`; journal v4/complete/chi-only/
  tail-v2, groups 394; chunks 4,551 / 415,620,908 B, raw==unique 283,296,927,
  header mismatches 0; all 394 retained; Route construction `mode=wave`,
  `PFP_ROUTE_PARALLEL mode=lookahead team=256 pool=256 ... fallback=0`,
  `frontier_reserved=4096 frontier_peak=55`.
- Both pins/plans/slots are **identical to W44's preflights**; the controls
  are visible in the new logs (`frontier_reserved=4096`, `pool=256` on 1 GB,
  frontier `pages_frontier=64`, 100 MB construction file extent
  98,615,296 B vs 35,504,128 B at W44 default 1024; 1 GB work credit
  47,956,224 vs 47,808,768). See `metrics/preflights.json/.tsv`.

## 4. Full 100 GB gate (completed)

Exact command (`logs/command.sh`), fresh work/output under
`/mnt/nvme1n1/erikg/w45/100g-wide256`, `taskset -c 0-255` (verified
`Cpus_allowed_list: 0-255`), GNU `/usr/bin/time -v`, detached under
`setsid nohup` with wrapper/time/xsa/helper PID files, 60 s sampler, 30 s
smaps_rollup PSS sampler, and waiter:

```
taskset -c 0-255 /usr/bin/time -v -o .../logs/arm-time.txt \
  /tmp/w45-target-gated/release/xsa build \
  --pfp /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  --range-native-internal /mnt/nvme2n1/erikg/m5-100g/columns \
  --range-native-work /mnt/nvme1n1/erikg/w45/100g-wide256/work \
  --range-native-fragments --range-native-groups 512 --range-native-workers 256 \
  --range-native-expand-lanes 256 --range-native-target 100000000 \
  --range-native-grant 1073741824 --range-native-cap 1073741824 \
  --expected-sha 312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542 \
  --expected-size 69146841904 \
  -o /mnt/nvme1n1/erikg/w45/100g-wide256/out/index
```

Inputs (verified read-only; identity in journal):
- raw `/mnt/nvme2n1/erikg/pile-head100.txt`: 100,000,000,000 B,
  `de79fe96057b604a71513770111f246ab0e936d3cf56415bcc5a43bba60bbbfd`.
- map `/mnt/nvme2n1/erikg/pilemap100`: `seps.bin` 66,494,092 B,
  `daab7cf7ab5772b3ef56ca32fe6428a8df5759ec962069aefb8325cda283f4d4`.
- columns `/mnt/nvme2n1/erikg/m5-100g/columns`: parse.u64 25,450,675,904;
  inverse 25,450,675,904; phrases.ref 49,501,774,200; vocab 117,967,420,633;
  histogram 2,048 (hashes in `logs/journal.json`).
- read-only canonical reference:
  `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/pile100-mw-040622/index.sxi2`
  (69,146,841,904 B, sha256 `312958d1...`; not modified).

Host snapshot before arm: `Mem available 880,710,848,512 B` (total
1,081,957,724,160 B), free `/mnt/nvme1n1` 8,017,918,885,888 B, free
`/mnt/nvme2n1` 5,255,870,730,240 B, load `72.16 44.93 38.34` (shared host;
sampled load1 peak 441.2 during the run, external jobs + our 256 threads).
Run UTC start `2026-12-18T16:46:21Z` → end `2026-12-18T20:44:52Z`. PIDs:
wrapper 3486079, `/usr/bin/time` 3486085, xsa driver 3486086, helper
`range_fragment` 3491662 (up to 512 xsa_finish children); waiter done
`2026-12-18T20:44:56Z`.

### Exact result

- `rc=0`; `RANGE_FRAG_DONE index=/mnt/nvme1n1/erikg/w45/100g-wide256/out/index
  bytes=69146841904 sha256=312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542
  ranges=512 plan_sha256=5afee243274e7e995551170ba3208245acff41fa9b8dbc2947d7528ae76fa6b2`.
- External `sha256sum`: `312958d1...` (`logs/verify/index.sha256`), exact size
  69,146,841,904 B.
- **External `cmp_rc=0`** against the certified reference container
  (`logs/verify/cmp.txt`, `logs/verify/cmp-time.txt`).
- Plan `5afee243274e7e995551170ba3208245acff41fa9b8dbc2947d7528ae76fa6b2`
  (50,723 B) differs from W37's `dfdc4285...` (50,390 B) as expected from the
  width-256 slot/target geometry; trailer
  `ad23d48baf23e5197fbb901dbc491ce9e53af2a1021ba0d857bda379edcf0d1b`
  (2,305,821,176 B) is **byte-identical to W37/M5**
  (`logs/verify/plan-trailer.sha256`).
- GNU time: **3:58:30 wall (14,310 s)**; user 1,337,637.52 s + sys 70,939.85 s
  = 1,408,577.37 CPU-s (**98.43 avg cores**, GNU 9842%); max RSS
  352,541,284 KiB (~336.3 GiB); minor/major faults 3,063,192,447 / 81,351,444;
  FS input/output 512 B blocks 1,407,210,824 / 2,638,661,328; exit status 0.
- Driver decomposition: helper session 13,012.643680 s, helper exit
  13,242.816241 s, post-helper tail 1,068.158097 s (fold 313.708349 +
  assemble 686.850748 + hash 51.193991 + group/context), coordinator total
  14,310.974339 s. Helper `RANGE_NATIVE_SELF`: wall 13,010.016422 s, user
  1,283,424.432125 s + sys 55,534.028282 s, maxrss 352,541,284 KiB, read
  610,513,715,200 B / write 1,274,353,250,304 B.

## 5. Contract checks

All asserted by `scripts/verify_100g.py`; raw output in
`logs/verification.txt`.

- **One Route build**: exactly one `RANGE_FRAG_ROUTE_BUILD builds=1
  wall_s=4530.322575 cpu_s=288160.928494 maxrss_kib=214261204`; zero
  `PFP_ROUTE_PARALLEL_FALLBACK` / `PFP_ROUTE_REFINE_REFUSED` /
  `PFP_ROUTE_DIRECTORY_REFUSED` / `PFP_ROUTE_CONSTRUCTION_REFUSED` /
  `PFP_ROUTE_LOOKAHEAD_REFUSED` / `ONE_EXPANSION_GRID_FALLBACK` /
  `ONE_EXPANSION_GRID_UNSUPPORTED` lines.
- **Contexts**: 512/512 `full/range.<g>/context.stderr` contain one
  `SIDEBAND_TIME` and `text_at_calls=0`.
- **No spool/scratch**: zero files matching `rows.*`, `sideband.*`,
  `*.transport`, `*.runs`, `*.chi-*`, `*.merge-tmp`, `*.tmp`, `*.temp`,
  `*.tmp-range-fragment`, `.route-dir-*`; `full/range.*/scratch` empty;
  `state/` empty; no `group` artifact under `full/range.*`; 512
  `RANGE_FRAG_RANGE_RECORDED` driver lines (512/512).
- **Journal**: `format=xsa-range-fragment-v4`, `state=complete`, `ranges=512`,
  `writer_mode=chi-only`, `tail_contract=xsa-range-tail-v2`;
  `groups.count=512`; `groups.ndjson` has 512 records `g=0..511`, every record
  `writer_mode=chi-only` with no `group` key and `basis_plan_sha256=5afee243...`
  (`logs/journal.json` 338,630 B; `logs/groups.ndjson` 539,394 B;
  `journal.json` sha `e4a3b9f7...`, `groups.ndjson` sha `e446b4d0...`).
- **One row expansion**:
  - `RANGE_FRAG_WIRES ranges=512 runs=31381597694 fresh=408 open=103
    wires_s=4903.644880 order_calls=20030 order_desc=84966237833
    expand_rows=0 order_s=310510.287423 expand_s=0.000000`;
    `RANGE_FRAG_WIRES_PHASES oversize_scan_s=2568.469087 lanes=256`.
  - `RANGE_FRAG_RETAIN ranges=512 lanes=256 batches=1 oversize_batches=1
    slot_cap=11160739 total_slot_capacity=2857149184 retained_ranges=0
    nonretained_ranges=512 replayed=0 replay_rows=0`.
  - 512/512 `RANGE_FRAG_SCAN` lines `retained=0`, load min 139,256,448 /
    max 182,091,681 `> slot_cap=11160739`, sum 84,966,237,833.
  - `RANGE_FRAG_RUN ranges=512 lanes=256 rows=100000000000 order_calls=20030
    order_desc=84966237833 expand_rows=100000000000
    order_s=310912.970606 expand_s=471187.166200 wall_s=3462.540145`.
  - scan 0 + run 100,000,000,000 = **row_expansions=1**.
  - `ONE_EXPANSION_GRID enabled=1 ranges=512 checked=512 fallback=0
    primary_wires=512 exact_jobs=0 exact_desc=0 exact_mass=0
    rows=100000000001 local_runs=31381597797 closed_runs=31381597694
    ownership=1 m11_samples_seed=490337464 position_reads=0
    cache_verify_mismatches=0 order_desc=84966237833
    order_monotonic_checks=84966217803 run_seam_calls=65001279634
    run_position_reads=32176717441 run_lce_calls=15218291342
    run_prev_lcp_calls=11188955500 grid_cpu_s=244821.927636
    cert_ops=2589075429 cert_bytes=6362668980 cert_cpu_s=2314.938422`.
    `closed_runs=31381597694` equals Wires `runs` and chunk writer total
    `events`; stride-64 seed `(31381597694-1)//64+1 = 490337464` matches
    `m11_samples_seed`; `ONE_EXPANSION_GRID_CERT ops=2589075429
    after_head=2062573925 bytes=6362668980 cpu_s=2314.938422`.
- **Compressed chi chunks and reconciliation**:
  - 512/512 `ONE_EXPANSION_WRITER` (`state_ok=1 carry_ok=1`) and 512/512
    `ONE_EXPANSION_CHUNK_MERGE`; merge `ordinary/deferred/finish/raw/unique/
    chi_bytes` equals writer and `chi_bytes == full/range.g/chi` size.
    Sums: `events=31381597694 ordinary=24185279825 deferred=59376 finish=3
    total=24185339204`; 512/512 `XSA_FINISH_CHI_CHUNKS` phase-1 lines sum
    **369,290 chunks / 38,403,207,171 B** (one range's deferred append adds
    the 369,291st final chunk; range 416 final 212 vs phase-1 211).
  - **Final chunk artifacts: 369,291 chunks, 38,403,295,824 B** vs raw u64
    bytes 193,482,713,632 (saved 155,079,417,808 B, 80.15%, ratio 5.038x).
    Per-range headers raw==unique, sum 24,185,339,204, mismatches 0.
  - `XSA_CHI_CHUNKS_LAYOUT fragments=512 raw=24185339204
    fragment_unique_sum=24185339204 chunks=369291 chunk_bytes=38403295824
    raw_bytes=193482713632 saved_bytes=155079417808`;
    `XSA_CHI_CHUNK_MERGE fragments=512 chunks=369291 ranges=64 windows=32768
    max_active=512 max_block_bytes=3840 cursor_buffer_credit_bytes=251658240
    budget_bytes=1006632960 reader_fds=512`;
    `XSA_CHI_UNION_SORTED fragments=512 ranges=64 raw=24185339204
    distinct=24185339204 duplicates=0 min_range=372504954 max_range=381246208
    external=1`; `BOUNDARY_FULL_M5 fragments=512 raw=24185339204
    chi=24185339204 overlaps=0 bytes=12194502226 union=external_sorted`.
  - **Chunk canonical verification**:
    - standalone `chi_chunks_selfcheck` validates all 512 chunk files
      (`Reader::verify_full`: header/body/unique checksums, strictly
      increasing/disjoint sequences, counts):
      `CHUNK_SELFCHECK_PASS ranges=512 raw=24185339204 unique=24185339204
      chunks=369291 bytes=38403295824` (`logs/verify/chunk-selfcheck.txt`).
    - 461/512 range boundaries differ from W37/M5 because the width-256 plan
      has 20,030 jobs/bands vs W37 12,372 (route target 8,471,040 vs
      13,682,832; output pin and trailer still exact). Direct per-range
      `chi_witness_chunks_test verify CHUNK M5_RAW_CHI` is therefore only
      applicable to the **51/512 ranges whose row boundaries match W37/M5**:
      all 51/51 `exact=1` and all 51/51 `convert` outputs
      `BYTE_IDENTICAL` to the produced chunk files, and those 51 W45 chunk
      files are byte-identical to W37's (`logs/verify/chunk-verify-matched.txt`,
      `chunk-convert-matched.txt`, `matched-w37-byte-identical.txt`).
    - For the differing ranges, e.g. range 0 (W45 rows 200,191,189 vs W37/M5
      206,087,647), per-range verify correctly reports raw-count mismatch
      against the M5 partition (`logs/verify/chunk-verify-mismatch-sample.txt`);
      this is a partition difference, not a chunk integrity failure (all 512
      pass `chi_chunks_selfcheck`, and all 512 contribute to the exact output).
    - Global canonical parity is exact: assembly's external sorted union
      (`raw=distinct=24,185,339,204`, `duplicates=0`) is encoded into the m5
      member and the complete 69,146,841,904 B output container is
      byte-identical to the certified reference (`cmp_rc=0`), whose SHA-256 is
      the exact pin.
- **Parallel Route + lookahead + controls**:
  - `PFP_ROUTE_LOOKAHEAD mode=first_divergence L=128 generations=3 bin_cap=513
    parents=3378 passes=3378 stops=1083 open_windows=4 gen_fallbacks=565
    digit_fallbacks=2291 extra_decodes=1083 max_children=257 look_bytes=3682304`.
  - `PFP_ROUTE_PARALLEL mode=lookahead team=256 pool=256
    credit_budget_min=1015039888 credit_configured=1015040784
    credit_peak=726446080 waves=447 max_wave=1483 window=8 windows=996
    max_window=8 extent_reserve_peak=4890799384 extent_credit=0 splits=4953
    jobs=1267968 log_events=98 fallback=0`.
- **Paged Route directory + construction + shared immutable plan**:
  - `PFP_ROUTE_DIRECTORY phase=publish version=1 magic=XRPAGED1 bands=20030
    team=256 page_bands=64 pages=313 page_bytes=1314816 file_bytes=411541504
    flat_band_bytes=961440 flat_layout_bytes=410214400
    flat_metadata_bytes=411175840 cache_pages=8 credit_bytes=10518528
    plan_cache_jobs=4096 fd_used=1 fd_peak=2 digest=69f07e9432c78fa5
    lexical_order=1 publish_s=2.108014 released_bytes=411175840`.
  - `PFP_ROUTE_DIRECTORY phase=final version=1 bands=20030 pages=313
    page_bytes=1314816 file_bytes=411541504 flat_metadata_bytes=411175840
    cache_pages=8 credit_bytes=10518528 lookups=301983 page_hits=233262
    page_loads=68721 evictions=68713 page_read_bytes=90355470336
    max_cached_pages=8 pinned_peak_bytes=10518528 verify_pages=0 fd_used=1
    fd_peak=2 plan_builds=1 plan_adopts=512 plan_jobs=20030
    plan_resident_bytes=0 plan_from_bands=1 digest=69f07e9432c78fa5`.
  - `PFP_ROUTE_CONSTRUCTION phase=final version=1 magic=XRCONS01 mode=wave
    bands_in=2058 bands_out=20030 team=256 page_bands=64 pages_in=33
    pages_frontier=64 pages_out=313 page_bytes=1314816 payload_bytes=1313792
    file_extent_bytes=539078656 touched_bytes=486486016 cache_pages=8
    credit_bytes=10518528 window_credit_bytes=10518528
    work_credit_bytes=47956224 work_required_bytes=47956224
    frontier_reserved=4096 frontier_peak=1487 wave_peak=1487 lookups=155633
    page_hits=153355 page_loads=1941 evictions=2270 page_read_bytes=2552057856
    page_write_bytes=1287204864 pages_written=979 max_cached_pages=8
    cached_peak_bytes=10518528 pinned_peak_bytes=0 fd_used=1 fd_peak=1
    input_digest=55e6088ebcdb2a23 output_digest=5f76487f2708761b
    order_digest=4a350ddeb9f33236 bounded_floor_bytes=59578320
    lexical_order=1`.
  - `RANGE_NATIVE_SHARED_PLAN mode=immutable source=fit_only_bands jobs=20030
    resident_bytes=0 plan_cache_jobs=4096 plan_cache_credit=294912
    plan_tail_credit=72 plan_tail_bytes=0 slots=11160739 scans=0 exact=0
    decodes=84966237833 publishes=1`.
  - `RANGE_NATIVE_POOL lanes=256 slot_cap=11160739
    total_slot_capacity=2857149184 arena_bytes_per_lane=535715472
    total_arena_bytes=137143160832 marks_window_bytes_per_lane=1417248
    total_marks_window_bytes=362815488 margin_bytes_per_lane=8388608
    total_margin_bytes=2147483648 posting_extent=172222639040 posting_ram=0
    grant_per_lane=1073741824 workers=256`; `RANGE_NATIVE_CAPACITY
    slots=11160739 ... budget_bytes=1073741820 ... workers=256`.
  - Route floor: 568 `PFP_ROWS_FLOOR phase=route` lines (567 carry
    `construction_window=10518528 construction_working=47956224`), max route
    anonymous floor **59,762,640 B** (W44 partial reached 59,450,128 B before
    refusal; W37 64-wide max 15,236,624 B). 513 bounded emit floor lines max
    anon **174,776,996 B**, all with
    `directory_window_bytes=10518528 shared_plan_cache_bytes=294912
    shared_plan_tail_bytes=72`.
- **Assembly/fold**: `RANGE_FOLD tails=512 bytes=2305821176 contract=xsa-range-tail-v2`;
  `BOUNDARY_ASSEMBLE_PROFILE total_s=686.706747 ... chi_generate_s=90.103333
  chi_count_s=37.948428 chi_encode_s=80.125959 ... payload_bytes=29247940928
  directory_bytes=490337472 blocks=30646092 m11=490337464 m12=30646092
  m13=862898581 chi_raw=24185339204 chi_distinct=24185339204
  chi_overlaps=0 chi_runs=512 lanes=256`; `RANGE_FRAG_ASSEMBLE_PHASES
  assemble_s=686.718829 ranges=512 bytes=69146841904`;
  `RANGE_FRAG_ASSEMBLE_HASH bytes=69146841904 assemble_wall_s=686.850748
  hash_wall_s=51.193991`; coordinator `helper_ran=1 group_hash_wall_s=14.879015
  group_commit_wall_s=0.059685 group_hash_workers=8 group_hash_batches=16
  group_hash_files=2048 group_hash_bytes=110208250237
  post_helper_tail_s=1068.158097 total_wall_s=14310.974339`.

## 6. Phases, wall/CPU/RSS/PSS, work disk and output

| quantity (seconds unless noted) | W45 full 100 GB wide256 + controls | W37 full 100 GB combined (64-wide) |
|---|---:|---:|
| GNU wall | **14,310** (3:58:30); coordinator 14,310.974 | 15,393.736 (4:16:33) |
| CPU user + sys | **1,408,577.37** (1,337,637.52 + 70,939.85) | 679,426.46 (643,083.70 + 36,342.76) |
| average cores (CPU/wall) | **98.43** (GNU 9842%) | 44.14 (GNU 4413%) |
| max RSS (GNU / helper) | **352,541,284 KiB (~336.3 GiB)** | 258,916,512 KiB (~246.9 GiB) |
| PSS peak / anon peak / file peak (30 s smaps_rollup) | **352,823,415 / 155,142,576 / 213,410,392 KiB** | View/Route only (anon 25,820/166,628; file 212,667,822/213,410,128) |
| threads / children peak | 1280 threads; 512 `xsa_finish` children (sum child RSS peak 56,306,456 KiB, shared-inclusive) | helper lanes 64 + range children |
| pre-helper / helper session / post-helper tail | pre-helper 230.17 / session 13,012.644 / tail 1,068.158 | 206.213 / 14,156.995 / 1,030.239 |
| View total / scratch | **195.008** (census 33.767 / scatter 57.183 / plcp 101.650 / rmq 1.807); scratch 74,363,693,677 B; route build view_s 202.662 | 182.628 s / 74,363,693,677 B |
| Route build `builds=1` wall / CPU / maxrss | **4,530.322575 / 288,160.928494 / 214,261,204 KiB** | 2,624.895 / 85,333.790 / 213,914,400 KiB |
| Route phases view/route/refine | 202.662 / 4,326.456 / 3,875.031 (decode 1,600.801, encode 2,197.085) | 188.396 / 2,436.349 / 2,003.001 (decode 1,060.181, encode 926.060) |
| radix w / buckets / ranges / max_bucket / depth_passes | 792 / 444,137 / **20,030** / 8,470,792 / 791 | 619 / 319,863 / 12,372 / 13,675,619 / 618 |
| refine parents / steps / splits | 4,953 / 23,666 / 4,953 | 3,053 / 14,399 / 3,053 |
| census / posting_read / posting_extent (peak) | 713,466,120,350 / 455,719,681,864 / **172,222,639,040** (peak 172,223,024,360; `posting_ram=0`) | 615,677,256,261 / 386,468,624,272 / 166,727,913,296 |
| slots preliminary -> final (capacity target) | 11,294,720 -> **11,160,739** (8,471,040) | 18,243,776 -> **18,191,360** (13,682,832) |
| plan phase (`RANGE_FRAG_PLAN_PHASES`) | 36.155; edge_peeks 511; parallel_workers 256; max_in_flight 256 | 48.353; 511; 64; 64 |
| Wires (`RANGE_FRAG_WIRES`/phases) | **4,903.644880** (oversize_scan 2,568.469087; lanes 256) | 5,637.515386 (oversize_scan 4,256.813; lanes 64) |
| Wires order_s / expand_s / runs | 310,510.287423 / 0.000000 / 31,381,597,694 | 158,182.848 / 0.000000 / 31,381,597,694 |
| Run wall_s / order_s / expand_s / rows | **3,462.540145** / 310,912.970606 / 471,187.166200 / 100,000,000,000 | 5,792.144719 / 163,107.931020 / 183,298.631448 / 100,000,000,000 |
| Session phases plan/wires/run/session_wall | 36.155 / 4,929.237 / 3,463.168 / **12,963.014205** | 48.354 / 5,642.851 / 5,792.241 / 14,112.545 |
| Fold (`RANGE_FOLD`) | 313.708349; tails 512; bytes 2,305,821,176 | 289.069; tails 512; bytes 2,305,821,176 |
| Assembly (`RANGE_FRAG_ASSEMBLE_PHASES`) | 686.718829 (assemble+hash 686.851+51.194) | 674.301 (+hash 46.804) |
| Group hash/commit/verify | 14.879 / 0.060 / 0.000 (8 workers, 16 batches, 2,048 files, 110,208,250,237 B) | 17.470 / 1.078 / 0.000 (110,210,425,816 B) |
| per-range `RANGE_FRAG_SCAN` walls min/median/max/sum | 597.168 / 1,079.200 / 1,792.484 / 556,696.997 | 277.278 / 487.556 / 892.009 / 257,862.464 |
| per-range `RANGE_FRAG_RANGE` walls min/median/max/sum | 952.694 / 1,551.223 / 2,187.885 / 791,731.296 | 413.121 / 674.444 / 1,075.704 / 353,188.406 |
| GNU faults / FS 512B blocks | minor 3,063,192,447 / major 81,351,444; in 1,407,210,824 / out 2,638,661,328 | minor 5,893,803,932 / major 149,300,884; in 1,460,626,352 / out 2,559,214,080 |
| load1 sampled first/peak/last | 67.18 / **441.20** / 54.36 (shared host) | 7.44 / **148.05** / ~74 |
| free `/mnt/nvme1n1` first/min/last | 8,017,918,854,112 / **7,713,690,988,544** / 7,834,439,704,576 | 8,210,283,380,736 / 7,928,314,458,112 / 8,026,680,778,752 |

Work disk (exact bytes, `work/range-fragment` at end):
- total **114,312,640,967 B** (`du -sm` 109,030 MB): `full`
  44,149,703,911 = chunk `chi` **38,403,295,824** + tails 4,253,745,440 +
  `chi-carry` 744,628,288 + `writer-carry` 747,472,128 + per-range logs
  562,231; `fragments` 66,806,580,685; `wires` 299,904,944; `carries`
  748,896,320; `trailer` 2,305,821,176; `logs` 745,791; `state` 0; root files
  988,140.
- output `out/index` **69,146,841,904 B** (`du -sm` 65,945 MB); retained work
  + output **183,459,482,871 B** (W37 183,461,251,372 B; -1.77 MB).
- Free `/mnt/nvme1n1` before 8,017,918,885,888 B -> after
  7,834,439,733,248 B (delta -183,479,152,640 B; min sampled
  7,713,690,988,544 B, including live work + shared-host churn). Free
  `/mnt/nvme2n1` before 5,255,870,730,240 -> after 5,255,848,955,904 B (delta
  -21.8 MB; W45 wrote nothing there; read-only references only).

## 7. Plan / job / band / slot differences vs W37 (and relation to W44)

The width-256 team-scaled RowsFloor slot budget changes the fit-only plan and
the clamped target; this is measured, not assumed. `metrics/compare-w37.tsv`
records all differences:

| field | W37 (64-wide) | W45 (256-wide + controls) | note |
|---|---:|---:|---|
| `RANGE_NATIVE_PLAN_CAPACITY` workers / slot prelim / capacity target / target | 64 / 18,243,776 / 13,682,832 / 13,682,832 | 256 / 11,294,720 / 8,471,040 / 8,471,040 | requested 100,000,000 clamped in both; W45 final slots 11,160,739 |
| `RANGE_NATIVE_POOL` slot_cap / total capacity / arena per lane / marks window per lane | 18,191,360 / 1,164,247,040 / 873,185,280 / 2,310,040 | 11,160,739 / 2,857,149,184 / 535,715,472 / 1,417,248 | team-scaled slot floor shrinks slots; per-lane bytes lower, team totals higher |
| plan jobs / bands / ranges / plan bytes / plan sha | 12,372 / 12,372 / 512 / 50,390 / `dfdc4285...` | **20,030 / 20,030 / 512 / 50,723 / `5afee243...`** | +61.9% jobs/bands; plan differs |
| route root bands (`bands_in`) / output bands | 1,566 / 12,372 | **2,058 / 20,030** | +31.4% root bands; W44 partial observed same 2,058 |
| range row boundaries (`range-plan.txt` R records) | 512 | 512, **51 identical / 461 different** | e.g. range 0 W45 rows 200,191,189 vs W37 206,087,647; plan partition changes per-range chi files |
| directory digest / pages / plan_builds / plan_adopts | `e5f76391bf55e84e` / 194 / 1 / 128 | `69f07e9432c78fa5` / 313 / 1 / 512 | one immutable plan build; adopts scale with lanes |
| construction bands_in / bands_out / mode | 1,566 / 12,372 / wave | 2,058 / 20,030 / wave | same W25 wave path |
| frontier reserved / peak / wave peak | 1,024 / 902 / 902 | **4,096 / 1,487 / 1,487** | W44 default refused at 1025/1024; W45 peak >1024, budget 4096 |
| Route pool / waves / max_wave / splits / jobs / credit peak / extent reserve peak | 64 / 377 / 897 / 3,053 / 195,392 / 152,494,080 / 5,017,807,112 | **256 / 447 / 1,483 / 4,953 / 1,267,968 / 726,446,080 / 4,890,799,384** | explicit pool control; Route wall 4,530.3 vs 2,624.9 s |
| lookahead parents / passes / stops / max_children | 2,137 / 2,137 / 554 / 257 | 3,378 / 3,378 / 1,083 / 257 | same L=128/generations=3/bin_cap=513 |
| Wires runs / order_calls / order_desc / fresh+open | 31,381,597,694 / 12,372 / 84,966,237,833 / 430+81 | 31,381,597,694 / 20,030 / 84,966,237,833 / 408+103 | semantic row/run counts identical; internal band split differs |
| Run rows / expand_rows / order_calls / order_desc / wall_s | 1e11 / 1e11 / 12,372 / 84,966,237,833 / 5,792.145 | 1e11 / 1e11 / 20,030 / 84,966,237,833 / 3,462.540 | wide Run faster, higher CPU |
| chunk count / chunk bytes / raw count / events | 369,291 / 38,405,519,588 / 24,185,339,204 / 31,381,597,694 | 369,291 / 38,403,295,824 / 24,185,339,204 / 31,381,597,694 | per-range partition changes bytes +/-2.22 MB; counts/events exact |
| output pin / size / trailer sha / trailer size | `312958d1...` / 69,146,841,904 / `ad23d48b...` / 2,305,821,176 | **same / same / same / same** | output pin exact and trailer byte-identical |
| Route wall / Wires wall / Run wall | 2,624.895 / 5,637.515 / 5,792.145 | 4,530.323 / 4,903.645 / 3,462.540 | Route +72.6%, Wires -13.0%, Run -40.2% |
| wall / CPU / avg cores / max RSS | 15,393 / 679,426 / 44.14 / 258,916,512 KiB | 14,310 / 1,408,577 / 98.43 / 352,541,284 KiB | wall -7.0%, CPU +107.3% |

**Relation to W44**: W44's width-256 attempt reached the same Width-256 plan
geometry (`slots=11,294,720`, `capacity_target=8,471,040`, root bands 2,058)
but refused inside paged Route construction after 48 floor lines at
`required=1025 budget=1024 live=1024` with `frontier_reserved=1024` and
`PFP_ROUTE_POOL=64`. W45 completed the same width-256 geometry under
`frontier_reserved=4096` (observed peak 1,487) and `pool=256`, with 568 Route
floor lines, final slots 11,160,739, 20,030 bands/jobs, and the exact output
pin. This confirms W44's named blocker was the fixed 1,024 frontier credit
(and the pool cap); the width-256 saturation behavior itself is exact and
memory-safe.

## 8. One-day comparison

One-day Pile (86,400 s for 1.31 TB) implies the same **6,606 s** 100 GB
equivalent budget used by W31/W37.

| evidence | wall (s) | vs 6,606 s budget | linear Pile | input positions/s |
|---|---:|---:|---:|---:|
| W37 full 100 GB combined (64-wide) | 15,394 | 2.3302x | 2.33 days (~56.0 h) | 6.50M |
| **W45 full 100 GB wide256 + controls** | **14,310** (14,310.974) | **2.1664x** | **2.17 days (~52.0 h)** | **6.99M** |
| W45 Route build | 4,530.323 | 0.6858x | 0.69 days | — |
| W45 Wires | 4,903.645 | 0.7423x | 0.74 days | — |
| W45 Run | 3,462.540 | 0.5242x | 0.52 days | — |
| W45 Wires + Run | 8,366.185 | 1.2665x | 1.27 days | — |
| W45 assembly + fold + hash | 1,051.753 | 0.1592x | 0.16 days | — |

Honest reading:
- The wide gate is **7.0% faster wall** than W37 (0.9296x) but consumes **2.07x
  CPU** (98.43 vs 44.14 avg cores) and **1.36x max RSS**. It is **not** a
  one-day solution: full gate 2.17x budget; Wires+Run alone 1.27x budget.
- The width-256 win is concentrated in Wires (-13.0%) and Run (-40.2%); Route
  is **1.73x slower** than W37 64-wide (4,530 vs 2,625 s) because the wider
  team shrinks the clamped plan target, increases root bands 2,058 vs 1,566
  and jobs/bands 20,030 vs 12,372, and multiplies page/construction work
  (page bytes 1,314,816 vs 331,776; `work_credit_bytes` 47,956,224 vs
  12,109,056). CPU increases everywhere (Route CPU 288,161 vs 85,334 s; grid
  CPU 244,822 vs 99,666 s; Run expand CPU 471,187 vs 183,299 s), so the wall
  win is throughput under 256 pinned cores and is not CPU-efficient.
- Host load was high and shared: load1 before 72.16, sampled peak 441.20
  (external jobs plus our 256 threads), after 7.67. Exactness/counters are
  deterministic and independently checked; wall ratios are upper bounds on a
  shared host, not a controlled speedup claim.
- **Prerequisite before default**: wide completion requires explicit bounded
  private controls and accounting (`PFP_ROUTE_CONSTRUCTION_FRONTIER=4096` with
  observed peak 1,487 > default 1,024; `PFP_ROUTE_POOL=256` vs default cap 64;
  matching construction work-credit accounting). Defaulting this behavior
  requires an approved private control/accounting change (and ideally a
  paired width/pool/frontier sweep to isolate contributions), then a fresh
  default-env gate. This receipt does not change production defaults.

## 9. Verification, reproduce and artifacts

Run from this receipt root:

```
python3 scripts/build_metrics.py \
  --arm /mnt/nvme1n1/erikg/w45/100g-wide256 --outdir metrics
python3 scripts/build_preflight_metrics.py --receipt . --outdir metrics
python3 scripts/compare_w37.py \
  --w37 ../full-100g-combined --w45 . --out /dev/stdout > metrics/compare-w37.tsv
python3 scripts/verify_100g.py \
  --arm /mnt/nvme1n1/erikg/w45/100g-wide256 --receipt . \
  --metrics metrics/metrics.json | tee logs/verification.txt
python3 scripts/verify_receipt.py --receipt . | tee logs/receipt-verification.txt
```

Outputs:

- `logs/verification.txt`: `FULL_100G_WIDE256_CONTROLS_GATE_PASS pin=312958d1...
  size=69146841904 rc=0 cmp_rc=0 workers=256 lanes=256 pool=256
  frontier_reserved=4096 frontier_peak=1487 wave_peak=1487
  prelim_slots=11294720 final_slots=11160739 jobs=20030 bands=20030
  capacity_target=8471040 plan_sha=5afee243... trailer_sha=ad23d48b...
  contexts_text_at_zero=512/512 spool=0 state=0 group_artifacts=0
  route_builds=1 route_floor_lines=568 route_bounded=567 emit_floor_lines=513
  ... row_expansions=1 ... chunk_selfcheck=512/512
  matched_canonical_verify=51/51 matched_convert_byte_identical=51/51
  boundary_diff_vs_w37=461/512 global_canonical_cmp=0
  wall_s=14310.0 cpu_s=1408577.37 avg_cores=98.43 maxrss_kib=352541284
  pss_peak_kib=352823415 work_disk_bytes=114312640967
  output_bytes=69146841904 ...`
- `logs/receipt-verification.txt`: `W45_RECEIPT_PASS identity=6bb40bf3+
  bundle5d7efe+bin95ad711d preflights=ee8d83b1+d61977ca and 5aa10bac+d049b88a
  exact controls=pool256+frontier4096 full=rc0+pin312958d1+cmp0+plan5afee243+
  trailerad23d48b full_controls=pool256+frontier_reserved4096+frontier_peak1487
  matched_canonical=51/51 boundary_diff=461/512 chunk_selfcheck=512/512
  wall=14310s=2.1662x_one_day budget_vs_w37=0.9296x`.
- Chunk selfcheck/verify tools: `scripts/chi_witness_chunks_test`
  (SHA-256 `2431fc88...`, selftest pass), `scripts/chi_chunks_selfcheck.cpp`
  (compiled from it; `logs/verify/chunk-selfcheck.txt/.time.txt`), matched
  canonical verify/convert scripts `logs/verify/verify_one.sh`,
  `convert_one.sh`; logs `chunk-verify-matched.txt`, `chunk-convert-matched.txt`,
  `matched-w37-byte-identical.txt`, `range-boundary-diff.tsv`,
  `range-boundary-summary.txt`, `chunk-verify-mismatch-sample.txt`.
- Raw arm logs copied into `logs/` (command, samplers, waiter, samples/PSS,
  arm-time/stdout/stderr, rc, UTC/epoch, PID files, stages/assemble/fold,
  journal, groups, range-plan, verification artifacts).
- Identity in `identity/`; metrics/preflight metrics/compare in `metrics/`.

## 10. Files

- `README.md`, `logs/verification.txt`, `logs/receipt-verification.txt`.
- `identity/`: `build-gated.log`, `build-gated.time.txt`, `version.json`,
  `version.txt`, `xsa.sha256`, `MANIFEST-build.sha256`,
  `bundle-verify-gated.txt`, `chi-unit-build.log`,
  `chi-unit-selftest.{stdout,stderr}.log`, `chi_witness_chunks_test.sha256`,
  `git-head.txt`, `git-status-before.txt`.
- `logs/`: full-arm command/samplers/waiter/samples/PSS/time/stdout/stderr/rc,
  PID/UTC files, host free/load/mem/concurrent before/after, `stages.stderr`,
  `assemble.stderr`, `fold.stderr`, `journal.json`, `groups.ndjson`,
  `range-plan.txt`.
- `logs/preflight-100m/`, `logs/preflight-1g/`, `logs/preflight-common/`:
  command, time, stdout/stderr, stages/assemble/fold, journal, range-plan,
  contexts, chunks, key-lines, plan/trailer and index sha, size, UTC, host
  snapshots.
- `logs/verify/`: index/sha/size/cmp/plan-trailer/reference sha,
  verify/convert scripts and matched logs, boundary diff/summary/sample,
  matched W37 byte-identical log, chunk selfcheck output/time.
- `metrics/`: `metrics.json/.tsv`, `preflights.json/.tsv`,
  `compare-w37.tsv`.
- `scripts/`: `build_metrics.py`, `build_preflight_metrics.py`,
  `compare_w37.py`, `verify_100g.py`, `verify_receipt.py`,
  `verify_bundle.py`, `chi_witness_chunks_test`,
  `chi_chunks_selfcheck.cpp/.sha256`, `logs/verify/verify_one.sh`,
  `convert_one.sh`.

## 11. Remaining gaps / blockers

1. **Explicit controls/accounting prerequisite before default**: the wide gate
   completed only with `PFP_ROUTE_CONSTRUCTION_FRONTIER=4096` (observed peak
   1,487; default 1,024 is insufficient and W44 refused at 1,025) and
   `PFP_ROUTE_POOL=256` (default W37 env capped Route at 64). A default
   decision must approve/declare the bounded frontier credit/accounting and
   Route pool policy; this receipt changed no production code or defaults.
2. **Knobs not isolated**: frontier and pool changed together; contribution of
   each (plus work-credit accounting) to Route wall/CPU and peak frontier
   needs a paired controlled sweep before claiming a policy change.
3. **One-day remains blocked**: 14,310 s full gate = 2.166x the 6,606 s
   budget; Wires+Run alone 8,366 s = 1.266x. Width-256 is wall-faster but
   2.07x CPU and 1.73x slower Route than W37 64-wide; one-day solution needs
   Work accounting/pool/plan-target work beyond a raw width increase.
4. **Range-partition caveat**: 461/512 range boundaries differ from W37/M5
   (plan jobs/bands 20,030 vs 12,372). Per-range M5 raw-chi canonical
   verify/convert therefore applies exactly to 51/51 matching-boundary ranges
   (byte-identical to W37); all 512 pass standalone chunk selfcheck, and global
   canonical parity is proven by exact output `cmp_rc=0` / trailer identity.
   A full per-range M5 raw-chi check would require regenerating raw chi under
   the W45 partition (not done here).
5. **Inherited blockers unchanged**: Pile working disk/repair cap, one-day
   wall, PSS sampling only for the helper (now 30 s dedicated sampler, plus
   RSS for children), shared-host load contention (peak 441.2), and inherited
   W37/W44 blockers remain for follow-up lanes.
