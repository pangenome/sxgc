# W66: fresh ordinary-default full 100 GB exact gate on merged main `475fad8b` — **ABORTED BLOCKER (W60 compact-lift page-slab regression)**

Base: `main` `475fad8b28b510219e7bd019bf1e9fb0c58e2a45` ("docs: dispatch W66
combined default100GB gate and W64 prep optimization"), which merges W60
compact parse columns + dictionary root census, W62 single-order job pipeline,
W63 direct assembly (fragment v2) + bounded chi/tail fan-in, and W65 Route
occupancy. Isolated worktree only; **no production edits**; no push/merge; no
Emender/Tier-2/Architecture-B edits; no accepted artifact modified or deleted.
The arm was run with the ordinary default `xsa build` command shape (no
`--pfp`, no internal `--range-native-*`, no `--expected-sha`/`--expected-size`,
no private env) and **aborted by supervisor decision (B) at 2026-12-19T21:05Z**
after the W60 compact-lift page-sizing regression was identified mid-prep.

## 0. Result in one paragraph

The fresh clean default build is exact and healthy: git `475fad8b`
`dirty=false`, `version=0.1.0`, `source_sha256=5865f991…`,
`bundle=4536153a…` (49 files, 0 mismatches), binary `789290dd…`,
`DEFAULT_FAST_STACK_GUARD_PASS`, and the W63 chi unit selftest passes
(`fanin_merges=3 fd_cache_peak=64 merge_tree_depth=4`). The ordinary default
full 100 GB arm was launched detached at `19:41:03Z` with the approved command
and exact PIDs. Prep produced the W60 compact columns as designed (parse
columns 1,134 s: `XSCIDS01` parse.u64 `12,725,338,016 B` = 0.500x W57 u64,
`XSCTYP01` typemeta `18,563,165,389 B` = 0.375x W57 `phrases.ref`, histogram;
then 4-way id-parse `level-1` in 120 s). Then `pfp_lift` **stalled in a page
thrashing loop**: after 64.2 min it had completed **0 of 3 waves**, having
written **499,219,864,924 B logical / 845,403,656,192 B physical** at
~140 MB/s logical / ~237 MB/s physical with 115% CPU and 96.2 GiB RSS
(W57's whole lift took **1,307.386 s**). Root cause (no production edit made):
`xsa/runtime/pfp/lift.cpp` sizes the `Scatter` IdPage slab with
`pages = ceildiv(c.n * lw, PAGE)` using the **lower tape width**; the W60
compact tape is `lw=4`, giving `pages=3,106,772`, while `Scatter` needs
`ceildiv(c.n / (PAGE/8)) = 6,213,544` IdPages for complete coverage. In W57
the u64 tape had `lw=8`, so those two coincided exactly and
`Scatter.complete=true` (no evictions). On merged main the slab is half-sized
(`complete=false`), so ~50% of `Scatter::set()` calls evict and flush/reload a
2 KiB page: ~1.57 TB flush + ~1.57 TB reload per 1.53 B-unit wave (~6.3 TB
total across W57's three waves). Observed: 450 GB of expand writes in ~53 min
with wave 1 only ~29% done; observation-based ETA was ~5.5 h more for lift and
~10 h full wall (vs W57 4.4 h). At abort (5,111 s = 1:25:11; `arm rc=143`
SIGTERM by design), **no output exists** (`out/` empty), no `range-fragment`
work, journal, plan, Route, Wires/Run, chunks, assembly or fold evidence
exists, and **no pin/size/cmp claim is made**. This is a **blocker/regression
receipt**; a separate fix lane will handle `lift.cpp` and the 100 GB gate will
be re-run afterwards (after/with W64 prep optimization).

## 1. Fresh clean default build and identity

Clean worktree at `475fad8b` (`git status --porcelain` empty before build;
receipt files added only after identity capture), isolated target
`/tmp/w66-target-default`:

```
env -i PATH=/home/erikg/.cargo/bin:/usr/bin:/bin HOME=/home/erikg \
  CARGO_TARGET_DIR=/tmp/w66-target-default \
  /usr/bin/time -v -o identity/build-default.time.txt \
  cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
```

No `XSA_BUILD_*`, no `PFP_*`, no `ONE_EXPANSION_*`. Build wall **4:34.21**
(user 422.97 s, sys 36.19 s, max RSS 3,516,180 KiB,
`identity/build-default.time.txt`, exit 0).

| identity | value |
|---|---|
| `xsa version --json` | `version=0.1.0 git=475fad8b28b510219e7bd019bf1e9fb0c58e2a45 dirty=false source_sha256=5865f991b2174ed0936c24317ec3ebb46f83d768b2f203617ca0cdc2f4643de3 bundle=4536153a41e7dc5e2ab6346282a336ad8f6774c7b84ff5573fdc62fd1976687e` |
| binary SHA-256 | `789290dd6ef6834858c95f0cf78871ff61e1d276739d86fdafe33760d155fa85` |
| bundle SHA-256 (of MANIFEST) | `4536153a41e7dc5e2ab6346282a336ad8f6774c7b84ff5573fdc62fd1976687e` |
| manifest verify | `files_checked 49`, `mismatches []`, `manifest_matches_expected True` (`identity/bundle-verify-default.txt`) |
| guard | `DEFAULT_FAST_STACK_GUARD_PASS gates=5 default_unconditional=1 opt_in=0 raw_legacy_fallback=0 lookahead_default=128 max_lanes=256 groups_cap=512 grant_cap=1073741824 target_max=100000000 w48_read_staging=1 w49_wires_run_overlap=1` |
| chi tools | `chi_witness_chunks_test` `a0bb2b9e…`; `chi_chunks_selfcheck` `d221b561…` (both differ from W57 because W63 changed `chi_witness_chunks.hpp` fan-in/FdCache) |
| chi selftest | `CHI_CHUNKS_SELFTEST_PASS roundtrips=258 determinism=136 queries=2400 refusals=24 pool_fd_bound=3 zero_witness=1 union=1 cursor_windows=38025 cursor_merges=7060 append_merges=6 append_determinism=4 fanin_merges=3 fd_cache_peak=64 merge_tree_depth=4` |

Every build and run used an `env -i` environment with no `XSA_BUILD_*`, no
`PFP_*` and no `ONE_EXPANSION_*` env.

## 2. Ordinary default full 100 GB command, launch and abort

Exact wrapper (`logs/command.sh`), fresh scratch/output on `/mnt/nvme1n1`:

```
env -i PATH=/usr/bin:/bin HOME=/home/erikg \
  taskset -c 0-255 /usr/bin/time -v -o $W/logs/arm-time.txt \
  /tmp/w66-target-default/release/xsa build \
  /mnt/nvme2n1/erikg/pile-head100.txt \
  --docs-map /mnt/nvme2n1/erikg/pilemap100 \
  -T /mnt/nvme1n1/erikg/w66/100g-default/scratch \
  -o /mnt/nvme1n1/erikg/w66/100g-default/out/index
```

- No `--pfp`, no `--range-native-*`, no `--expected-sha`/`--expected-size`, no
  private env (verified by `scripts/diagnose_lift_regression.py` against both
  `logs/command.sh` and the recorded command).
- Detached under `setsid nohup` with 60 s process/load/free sampler and 30 s
  PSS sampler (the PSS sampler tracks the helper `range_fragment`, which never
  started, so `pss-samples.tsv` has only its header).

PID table (explicitly recorded before the abort kill; never `pkill -f`):

| role | PID |
|---|---:|
| wrapper `logs/command.sh` | 1238673 |
| `/usr/bin/time` | 1238678 |
| `xsa` driver | 1238679 |
| `pfp_lift` (helper child) | 1265250 |
| sampler / pss sampler / waiter | 1238738 / 1238739 / 1238740 |

Timeline (UTC, `logs/columns-timing.json`, `logs/lift-evidence.txt`):

| event | time | since start |
|---|---|---:|
| arm start | 19:41:03Z | 0 s |
| histogram written | 19:44:52Z | 230 s |
| typemeta written | 19:59:46Z | 1,124 s |
| parse.u64 written (compact parse columns done) | 19:59:57Z | 1,134 s |
| id-parse level-1 done (parse/typemeta/inverse/census) | 20:01:53–20:02:02Z | 1,251 s |
| `pfp_lift` starts | 20:02:04Z | 1,261 s |
| lift view/count/plan/route done (`lift.offsets` 49,189,741,056 B written) | 20:06:30Z | 1,527 s |
| last `/proc/1265250/io` snapshot (expand wave 1 incomplete) | 21:06:06Z | 5,103 s |
| explicit SIGTERM abort (decision B) | 21:06:14Z | **5,111 s (1:25:11)** |

Abort sequence: explicit `kill -TERM` of `pfp_lift` 1265250, `xsa` 1238679,
`/usr/bin/time` 1238678, wrapper 1238673 (children first, 2–3 s apart), then
explicit `kill -TERM` of the three sampler/waiter PIDs; `ps` confirmed no
matching processes remain (`logs/abort-before-kill.txt`,
`logs/abort-after-kill.txt`). Wrapper recorded `arm-rc.txt = 143` (SIGTERM) and
`end-utc-arm.txt = 2026-12-19T21:06:14Z` (`end-epoch.txt = 1797714374`,
elapsed 5,111 s). GNU time was terminated too, so `logs/arm-time.txt` is
0 bytes (no GNU wall/CPU/RSS summary exists for this aborted arm); partial
process counters were captured from `/proc` before the kill.

## 3. Root cause: W60 compact-lift `Scatter` page-slab under-sizing

`xsa/runtime/pfp/lift.cpp` (unmodified; line numbers at `475fad8b`):

```cpp
U pages=ceildiv(c.n*U(lw),PAGE);                       // lw = lower tape width
U ip=std::min(pages,std::max<U>(1,room/(3*sizeof(IdPage))));
...
U base=...; U room=memory-base;
...
else scatter.emplace(inverse,c.n,inv_w,xsacol::HEADER,std::vector<IdPage>(ip));
```

`xsa/runtime/pfp/pages.hpp` `Scatter`:

```cpp
Scatter(const File& file,U count,unsigned width,U hdr,std::vector<IdPage> slab)
  : ..., complete(slab.size()>=ceildiv(count,U(PAGE/8))), pages(std::move(slab)) {}
void set(U i,U id) {
  U key=i/(PAGE/8); IdPage& b=pages[key%pages.size()];
  if (b.key!=key) { flush(b); b.key=key; ... else { f.read(...); } }   // 2 KiB RMW per miss
}
```

Arithmetic with the observed headers (`scripts/diagnose_lift_regression.py`
recomputes this from the preserved scratch columns):

| quantity | value |
|---|---:|
| lower tape `columns/parse.u64` (W60 compact) | `XSCIDS01`, m=3,181,334,488, k=2,062,573,925, **lw=4** |
| level-1 `census` | n=3,181,334,488, m=102,360,138, k=98,154,385, owned=3,074,358,816, max_id=2,062,573,924 |
| `pages = ceil(c.n*lw/4096)` (lift.cpp) | **3,106,772** |
| `Scatter` complete requirement `ceil(c.n/512)` | **6,213,544** IdPages |
| slab fraction / `Scatter.complete` | **0.5 / false** |
| W57 u64 tape `lw=8`: `pages = ceil(c.n*8/4096)` | **6,213,544 == required → complete=true** |
| uniform expected eviction fraction | **0.50** (~1.59 B of 3.18 B `set()` calls) |
| per eviction | flush 512×4 = **2,048 B** + reload **2,048 B** |
| expected flush+reload I/O per wave (W57 wave_units 1.529 B / 1.532 B / 12.9 M) | **3.13 TB / 3.14 TB / 0.026 TB** (≈6.3 TB total) |
| expected logical write per wave | ≈1.57 TB |

Why W57 did not show it: with the legacy u64 `parse.u64` (lw=8) the same
`pages` expression happened to equal the IdPage count `ceil(c.n/(PAGE/8))`, so
`complete=true` and every page was set exactly once (W57 `PFP_LIFT_TIME
total=1307.386 s, expand=738.855 s`; `XSA_SHAPE site=lift choice=resident …
sequential_footprint=25,657,925,008 ≈ 8 B/slot). W60's compact tape
halved `lw` to 4 and also reported `sequential_footprint=12,932,587,120`, but
`Scatter`'s slab is indexed by **8-byte destination slots**, so the same
formula now under-provisions by 2×. The 1 GB/10 GB W60/W65 preflights ran this
path with small `c.n` (W60 ran no 100 GB), so the amplified absolute I/O was
not visible; at 100 GB `c.n=3.18 B` and three waves it dominates prep.

Observed partial lift evidence (`logs/lift-evidence.txt`,
`logs/abort-before-kill.txt`):

| quantity | value |
|---|---:|
| `pfp_lift` elapsed before abort | 3,850 s (64.2 min), **0 waves completed** |
| `/proc/1265250/io` rchar / wchar | 495,186,052,978 / **499,219,864,924 B** |
| `write_bytes` (physical) | **845,403,656,192 B** |
| `syscr` / `syscw` | 229,212,495 / 267,778,140 |
| `VmRSS`/`VmHWM`, threads, %CPU | 100,838,164 KiB (96.2 GiB), 4, 115% |
| expand logical write (wchar − lift.offsets) | **450.0 GB** in ~53 min ≈ **127 MB/s** |
| last-60 s rate | wchar +8.39 GB, write_bytes +14.20 GB (**~140 MB/s logical, ~237 MB/s physical**) |
| predicted wave-1 flush volume | **~1.57 TB** → wave 1 only **~29% done** |
| `columns/inverse` on disk | 25,450,675,968 B = 64+8·n (never compacted to 12,725,338,016 B) |
| `XSA_SHAPE site=lift` | `choice=resident footprint=12,725,338,016 grant=656,648,306,688 reason=footprint_fits_grant margin=453,091,631,104 sequential_footprint=12,932,587,120` |
| `errors.log` stage tail | no `PFP_LIFT_LANES` line (wave 1 unfinished) |

Observation-based projection before abort: ~5.5 h more for lift (waves 1–3 +
finish), then vocab/finalize (~25 min), then helper phases (View ~3 min, W65
Route projected ~35–40 min, W62 Wires+Run projected ~90–100 min, W63 tail
~20 min) → ~10 h full wall (~1.4× the 6,606 s one-day budget for prep alone,
~5× W57's 3,958 s prep). Supervisor decision (B) therefore aborted the arm
rather than spend ~8 more hours / ~3 TB of random flushes on a measurement
already dominated by this defect.

## 4. Partial evidence (what was actually produced)

W60 compact columns (`logs/columns.txt`, `logs/columns-timing.json`):

| column | magic | bytes | W57 equivalent | ratio |
|---|---|---:|---|---:|
| `parse.u64` | `XSCIDS01`, m=3,181,334,488 k=2,062,573,925 w=4 | 12,725,338,016 | 25,450,675,904 | 0.500 |
| `typemeta` | `XSCTYP01`, k=2,062,573,925 m=3,181,334,488 n=100,000,000,000 w=(4,5) | 18,563,165,389 | 49,501,774,200 (`phrases.ref`) | 0.375 |
| `histogram` | — | 2,048 | 2,048 | 1.000 |
| `inverse` (transient) | `XSCINV01`, m=3,181,334,488 w=4 | 25,450,675,968 = 64+8m | 25,450,675,904 | aborted before packing to 12,725,338,016 |
| `level-1/parse.u64` | `XSCIDS01`, m=102,360,138 k=98,154,385 w=4 | 409,440,616 | 818,881,104 (u64) | 0.500 |
| `level-1/typemeta` | `XSCTYP01` | 785,235,144 | — | — |
| `level-1/inverse` | `XSCINV01` | 409,440,616 | 409,440,552 | same |
| `level-1/census` | — | 40 | 40 | same |
| `vocab` | — | **not produced** | 117,967,420,633 | — |

Prep phase counters (`logs/errors.log`):

- `PFP_PARSE bytes=100000000000 occurrences=3181334488 words=2062573925 owned_offsets=84966237833 naming=msd_radix` — compact phases `scan=142.594268 root=62.262630 radix=154.602525 gather=322.198960 name=354.915884`, sum **1,036.574 s** (W57 sum 1,020.354 s, +1.6%); parse columns wall **1,134 s** vs W57 1,108 s (+2.4%). `PFP_GATHER … bytes_written=663,127,838,720` vs W57 682,143,162,368.
- `PFP_ID_PARSE symbols=3181334488 occurrences=102360138 words=98154385 owned_offsets=3074358816` — `6.137769+2.266277+3.947412+3.209079+3.313487 = 18.874 s`; id-parse stage ~120 s, ~same as W57.
- `errors.log` last line before kill is the lift `XSA_SHAPE`; no `PFP_LIFT_LANES`/`PFP_LIFT_TIME`.

Host and disk (`logs/samples.tsv` 85 samples, `logs/abort-*.txt`,
`logs/disk-usage.txt`):

- load1 first/peak/last **9.28 / 47.70 / 7.98** (shared host); W64 lane
  observed concurrently at 19:43Z running `pfp_parse /mnt/nvme2n1/erikg/w64/parse1g-w8/cols`
  with 8 workers under `taskset -c 0-23` (recorded contention; noted honestly).
- `xsa` driver RSS 56,704 KiB (the driver only); `pfp_lift` RSS/HWM
  100,838,164 KiB (~96.2 GiB). PSS was not sampled (PSS sampler tracks
  `range_fragment`, which never started).
- free `/mnt/nvme1n1` first/min/last 7,114,831,286,272 / 6,935,735,304,192 /
  7,019,993,018,368 B; free `/mnt/nvme2n1` first/min/last 5,228,979,638,272 /
  5,206,281,224,192 / 5,206,290,006,016 B.
- Retained scratch (preserved for the lift fix lane): 107,533,045,881 B total
  (`columns` incl. partial 25.45 GB inverse + `level-1` incl. 49,189,741,056 B
  `lift.offsets`). `out/` is empty; no `range-fragment-work`, journal, plan,
  chunks, contexts, Route, Wires/Run, fold or assembly artifacts exist.

## 5. What is NOT claimed

This receipt makes **no gate pass claim and no pin/size/trailer/plan claim**:
the arm was aborted at 5,111 s during prep, before any helper phase. In
particular there is **no** output `index`, no SHA-256/size, no external `cmp`,
no 512/512 contexts, no journal v4/chi-only/tail-v2/512 groups, no chunk
selfcheck or matched canonical verify/convert, no one-expansion grid/Wires/Run
evidence, no Route build, no assembly/fold, and no W62/W63/W65 runtime
evidence at 100 GB. The merged stack's exactness at 100 GB therefore remains
**unproven** by W66; only the clean build identity, guard, chi selftest and
the prep compact-column / lift-regression evidence are established here.

## 6. Fix direction (for the separate fix lane; no production edit here)

- Size the `Scatter` IdPage slab by the **destination** page requirement
  `ceil(c.n / (PAGE/8))` (8-byte encoded slots, independent of the lower
  tape width `lw`), while keeping the lower-read cache sizing based on `lw`.
  With `lw=8` the two expressions coincide; they diverge for W60's packed
  `lw=4/5`. Confirm `Scatter::complete == true` (log slab size vs required,
  e.g. extend the `XSA_SHAPE`/lift journal) on the compact path.
- Alternatively/additionally, consider a compact-aware destination slab
  (`lw`-sized slots) only if the two-pass pack remains exact and bounded.
- Re-run exact 1 GB (and 10 GB plan) prep parity, then re-run the W66 full
  100 GB ordinary-default gate after the fix (W64 prep optimization is the
  tracked companion lane for the remaining prep wall).

## 7. Receipt verification and artifacts

```
python3 scripts/diagnose_lift_regression.py --arm /mnt/nvme1n1/erikg/w66/100g-default --receipt .
python3 scripts/verify_w66_blocker.py --receipt .
```

`logs/verification.txt`:
`W66_DEFAULT_FULL_100G_GATE_BLOCKED identity=git475fad8b+dirtyfalse+bundle4536153a+bin789290dd
command=ordinary_default_no_private_env_flags arm_rc=143_sigterm elapsed_s=5111
verdict=W66_BLOCKED_W60_COMPACT_LIFT_PAGE_SLAB
lift_lower_lw=4 pages=3106772 scatter_required=6213544 complete=false slab_fraction=0.5
expected_evictions=0.5 expected_flush_reload_per_wave_tb=3.13/3.14/0.03
observed_lift_s=3850 waves_completed=0 wchar=499219864924 write_bytes=845403656192
rss_kib=100838164 parse_columns_s=1134 compact_parse_ratio=0.500 typemeta_ratio=0.375
output_pin=NOT_CLAIMED size=NOT_CLAIMED cmp=not_run`.

- Identity: `identity/` (build log/time, version.json/txt, xsa.sha256,
  MANIFEST-build.sha256, bundle path/verify, guard, chi tools/selftest,
  git-head.txt, git-status-before.txt, README.txt).
- Run/monitor logs: `logs/` (`command.sh`, `arm-rc.txt`,
  `arm-stdout.log`, `arm-stderr.log`, `arm-time.txt` (0 B), start/end
  UTC+epoch, all `*.pid`, `pids-captured.txt`, `abort-pids.txt`,
  `abort-utc.txt`, `abort-before-kill.txt`, `abort-after-kill.txt`,
  `sampler.sh`/`pss_sampler.sh`/`waiter.sh` + outputs, `samples.tsv`,
  `pss-samples.tsv`, load/mem/free/concurrent before-arm snapshots,
  `errors.log` (partial prep stderr), `checkpoint.journal` (partial),
  `columns.txt`, `columns-timing.json`, `lift-evidence.txt`,
  `disk-usage.txt`, `diagnosis.json`, `verification.txt`,
  `default-fast-stack-guard.log`).
- Scripts: `scripts/` (`diagnose_lift_regression.py`,
  `verify_w66_blocker.py`, `verify_bundle.py`,
  `chi_chunks_selfcheck.cpp`, `chi_chunks_selfcheck.sha256`).
- Metrics: `metrics/metrics.json`.
- Preserved scratch for the fix lane:
  `/mnt/nvme1n1/erikg/w66/100g-default/scratch/.xsa-pfp-9664dd677c7f5b31`
  (107,533,045,881 B; partial `inverse`, `level-1/lift.offsets`, compact
  `parse.u64`/`typemeta`, `errors.log`, `checkpoint.journal`). `out/` empty.
