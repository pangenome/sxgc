# W84 — bounded exact direct final m1 emitter-to-container streaming (W83 next seam)

Base: `main` `a062e113` ("docs: dispatch W84-W86 post-W82 lanes"). Isolated
worktree; **one writer**; **no push/merge**; **no Emender/Tier1/Tier2 edits**;
**no new user flags/gates/alternate builder**; **no 100 GB / 10 GB full runs**.
Receipt:
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/direct-m1-streaming-w84/`.

All byte figures are **decimal** bytes. Exact gates: 100 MB 16-band pin
`ee8d83b1...`, 100 MB 128-band pin `ee8d83b1...`, 100 MB 16-band all-oversize
job-pipeline arm (grant/cap 256 MiB) pin `ee8d83b1...`, 1 GB 142-band pin
`5aa10bac...`; 38/38 named refusal checks and validated resume on every
`range_fragment.py` arm; unsupported-shape fallback exact (`--lanes 1`);
cross-session direct-m1 adoption resume exact. No spool/sideband/runs artifacts.
Host load at each run is recorded in `metrics/timing.tsv`; every run was
`taskset -c 32-63`.

## 0. Result in one paragraph

The default range-native emitter now streams canonical final m1 blocks directly
into the output container's m1 payload in lexical range/block order for the
supported default Wires+Run emit paths (the W62 job pipeline, the W49 overlap
path, and the retained single-sort path when every range is retained). Complete
1,024-run blocks append directly; only the single block straddling a range
boundary stays in a bounded `BitsOut` bit-concatenation buffer; ahead-of-prefix
completed ranges wait in a bounded ordered reorder window (`C=64` ranges,
4,294,967,296-byte credit) until the contiguous prefix reaches them. The m1
member header is written once into the streaming container partial; the m1
per-block directory (16 B/block) is staged in a bounded file and appended by
assembly. For the supported path the fragment carries no m1 staging
(`block_count == 0`), and assembly adopts the checkpointed direct payload
without m1 ingest/re-encode. Unsupported shapes (`nlanes<=1` wires helper,
retained path with any oversize range, fused env prototypes, run-stage emission
of missing groups) keep the unchanged fragment v3 m1 staging + assembly ingest
path and assemble to the same exact containers. **All 10 container members at
both 100 MB and 1 GB are byte-identical to the pre-W84 base**, including m1
`35,967,704` B / `2e97605d...` and m13 `7e6c1bf1...` at 100 MB (m1
`343,149,688` B / `19c44976...` at 1 GB), and **67/67 (100 MB) / 571/571
(1 GB) non-fragment artifacts are byte-identical**. Fragments lost exactly
the m1 staging (`37,343,813` B at 100 MB; `356,272,985` B at 1 GB); bounded
directory staging adds `603,872` B / `5,750,576` B plus a 96-byte checkpoint,
for a **net removal of `36,739,845` B at 100 MB and `350,522,313` B at 1 GB**.
At 100 GB the W83 W76 ledger's `30,856,909,557` B m1 fragment staging becomes
a `490,337,472` B directory stage (+96 B checkpoint): projected net removal
`30,366,571,989` B; Pile `403,580,605,787` B → `6,413,172,830` B, projected
net `397,167,432,861` B. Assembly m1 ingest/re-encode is removed for the
supported path: 100 MB assembly `1.350 → 0.986 s` (`ingest_block_s
0.263 → 0.000001`, `encode_sum_s 0.371 → 0`); 1 GB assembly `13.509 → 9.786 s`
(`ingest_block_s 2.782 → 0.000004`, `encode_sum_s 4.432 → 0`).

## 1. What changed

Files (source diff 3 files, +503/−30):

* `xsa/runtime/pfp/range_fragment.cpp`
  * `DirectM1Stream`: bounded ordered m1 emitter. Writes the 64-byte container
    header reserve and the canonical 2,336-byte m1 member header once into
    `OUTPUT_TMP.partial`; commits range block segments in canonical range order;
    appends complete 1,024-run blocks directly, bit-concatenates only the
    boundary seam block (one pending block), updates a running m1 CRC, and
    stages 16-byte `{payload_offset, bits}` directory entries in
    `state/m1-direct.dir` (bounded 64 KiB buffer). Checkpoint
    `state/m1-direct.ckpt` (96 B: magic `XSAM1DR1`, range/run/block counts,
    payload/directory bytes, direct/seam counts, m1 CRC, directory FNV, FNV
    checksum) is written only after every range has been committed and the
    partial fsynced.
  * `write_range_fragment`: when direct streaming is active, hands the range's
    `Frag.blocks` to the ordered emitter and writes the fragment with
    `block_count = 0` (no m1 staging); otherwise writes the unchanged v3
    fragment.
  * Activation in `wires_and_replay_with_engine`: job pipeline
    (`JobOrderPipeline` emits every range), W49 overlap path (emits every
    range), and retained single-sort path when `oversize_ids.empty()` (emits
    every range). The reorder window/credit blocks (never refuses) an
    ahead-of-prefix range until the contiguous prefix advances or credit frees.
  * `write_full_container(..., direct_workdir)`: if a direct checkpoint exists,
    validates checkpoint fields, fragment `block_count == 0`, partial length,
    canonical m1 header, and directory FNV/size; reopens the streaming partial,
    sets the m1 member fields from the checkpoint, appends the staged directory
    (updating CRC/extent), and continues with the existing m5/m4/m7/m10/m11/
    m12/m13/m20/m15/trailing-directory path. No m1 fragment ingest or block
    encode runs. If no checkpoint exists, the previous path is unchanged.
  * `frag_session`: `wires` clears stale direct artifacts; `run` adopts a
    completed direct checkpoint when the range fragment/chi/tail files already
    exist (cross-session resume after the Wires stage) and refuses mixed
    staged/direct fragments by name at assembly.
* `xsa/runtime/pfp/job_order_pipeline.hpp`: passes the optional
  `DirectM1Stream*` to the pipeline and writes range fragments through
  `write_range_fragment` after `em.finish()`.
* `xsa/src/range_fragment.rs`: the coordinator passes the output temp path to
  the helper session as internal plumbing `XSA_RANGE_DIRECT_M1_TMP` (always set
  by the default build; not a user flag or alternate builder). If absent the
  helper falls back exactly.

Storage/accounting: m1 header + payload are written directly into the final
container `.partial` extent (growable; no preallocation over-allocation and no
`ftruncate` gap); only the directory stage and 96-byte checkpoint are added to
`state/`; no m1 payload spool, row spool, sideband, `.transport`, `.runs`, or
extra container copy exists.

## 2. Exact validation

| arm | fixture | pin / bytes | result |
|---|---|---|---|
| 100 MB, 16 groups | `/tmp/raw100` + `/tmp/w70-cols100` | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` / 91,598,584 | exact, direct m1 (37,742 blocks = 37,726 direct + 16 seam), 38/38 refusals, validated resume |
| 100 MB, 128 groups | same | `ee8d83b1...` / 91,598,584 | exact, direct m1 (37,614 direct + 128 seam), 38/38 refusals |
| 100 MB, 16 groups, 256 MiB grant/cap (job pipeline) | same | `ee8d83b1...` / 91,598,584 | exact, `RANGE_FRAG_JOB_PIPELINE` + direct m1 (37,726 + 16), 38/38 refusals |
| 1 GB, 142 groups | `rolling-build-1g-U4MRhu` + `prep1g-base4/cols` | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` / 846,903,896 | exact, direct m1 (359,269 + 142), 38/38 refusals, validated resume |
| 100 MB fallback (`--lanes 1`, 4 groups) | same 100 MB | `ee8d83b1...` / 91,598,584 | exact, no direct checkpoint, fragment m1 staged (`block_count>0`), assembly ingest path |
| 100 MB cross-session direct adoption | copied post-Wires state (checkpoint + directory + partial frontier, groups/trailer/index removed from journal) | `ee8d83b1...` / 91,598,584 | exact, `RANGE_FRAG_M1_ADOPT mode=direct`, groups re-hashed/adopted, no re-emission |

`range_fragment.py` on every fresh arm asserts journal `xsa-range-fragment-v4`,
`writer_mode: chi-only`, `tail_contract: xsa-range-tail-v2`, 38 named refusal
mutations (plan/Wires/groups/chi/tail/writer-mode/journal/group-log), validated
resume with no artifact rewrite, and no row/sideband/transport/runs spool.
`xsa/tests/default_fast_stack_guard.py` passes; the bundle `range_fragment
selftest` passes (`BOUNDARY_SELFTEST_PASS cases=2 fragments=237 ...`).

## 3. Container/member and artifact parity

`metrics/members.tsv`, `metrics/parity.tsv`:

* 100 MB 16-band base vs final: 10/10 container members byte-identical; m1
  `35,967,704 B` / count `38,647,521` / sha
  `2e97605dd6a00b151091e45f39f092b28c26b59fb72c57373ade12d15ba4eecc`; m13
  `30,095,856 B` / `7e6c1bf1...`; 67/67 non-fragment artifacts identical
  (`range-plan.txt`, `ranges.txt`, `trailer`, `wires/local.*`,
  `carries/carry.*`, `full/range.*/chi`, `tail`).
* 1 GB 142-band base vs final: 10/10 members byte-identical; m1 `343,149,688 B`
  / count `368,036,627` / sha `19c44976...`; m13 `268,197,544 B` /
  `d2142138...`; 571/571 non-fragment artifacts identical.
* 128-band and job-pipeline 100 MB arms: container member bytes equal to the
  16-band container (same pin); m1 direct/seam split 37,614/128 and 37,726/16.
* Fragment v3 bytes intentionally change in the direct path because the m1
  staging is gone (`block_count == 0`); non-fragment/member/journals contract
  parity is preserved. Journal group records hash the smaller fragments.

## 4. Disk bytes eliminated

`metrics/disk.tsv` (exact measured):

| case | groups | base fragments | final fragments | fragment delta | dir stage | ckpt | net removed |
|---|---:|---:|---:|---:|---:|---:|---:|
| 100 MB 16 | 16 | 72,662,629 | 35,318,816 | 37,343,813 | 603,872 | 96 | **36,739,845** |
| 1 GB 142 | 142 | 674,196,033 | 317,923,048 | 356,272,985 | 5,750,576 | 96 | **350,522,313** |
| 100 MB 128 | 128 | — | 36,265,888 | — | 603,872 | 96 | — |
| 100 MB job-pipeline | 16 | — | 35,318,816 | — | 603,872 | 96 | — |

The deltas equal the W70/W83 m1 fragment bytes exactly (`37.34 MB` at 100 MB,
`356.27 MB` at 1 GB). Projection at 100 GB uses the W83 accepted W76 component
ledger (`30,856,909,557` B m1 fragment staging; 30,646,092 blocks):
`30,856,909,557 − 490,337,472 − 96 = 30,366,571,989` B net removed (directory
stage 16 B × 30,646,092 = 490,337,472 B). Pile projection at the W83 13.0791×
ratio: `403,580,605,787 − 6,413,172,830 − 96 = 397,167,432,861` B net removed.
No 100 GB/Pile run was performed. A 10 GB plan is proportionally ~3.04 GB
(30.367 GB / 10) under the same block geometry; exact 10 GB projection requires
a 10 GB arm (not run).

## 5. Bounded reorder / direct accounting and timing

`metrics/direct.tsv` (from `RANGE_FRAG_M1_DIRECT` / `RANGE_FRAG_M1_ADOPT`):

| arm | ranges | runs | blocks | direct | seam | payload B | dir B | peak reorder B | window / credit |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 100 MB 16 | 16 | 38,647,521 | 37,742 | 37,726 | 16 | 35,361,496 | 603,872 | 32,580,213 | 64 / 4,294,967,296 |
| 100 MB 128 | 128 | 38,647,521 | 37,742 | 37,614 | 128 | 35,361,496 | 603,872 | 16,019,660 | 64 / 4,294,967,296 |
| 100 MB job-pipeline | 16 | 38,647,521 | 37,742 | 37,726 | 16 | 35,361,496 | 603,872 | 10,967,199 | 64 / 4,294,967,296 |
| 1 GB 142 | 142 | 368,036,627 | 359,411 | 359,269 | 142 | 337,396,776 | 5,750,576 | 118,613,590 | 64 / 4,294,967,296 |

Direct/seam counts and `payload+directory+2,336 = m1 member bytes` match the
W70 direct-block path exactly. Seam buffer is at most one 1,024-run block
(`pending_head`/`pending_length` `BitsOut` pair); no seam staging exists on
disk. `RANGE_FRAG_M1_ADOPT` re-verifies checkpoint counts against fragment
run totals, the canonical m1 header by exact bytes, partial length, and
directory FNV; a corrupt/truncated directory or partial is refused by name.
The final container pin (Rust full-file SHA-256 before atomic rename) remains
the end-to-end integrity gate.

Timing (`metrics/timing.tsv`; `taskset -c 32-63`; load before each run
recorded; host contention is active, so wall/CPU deltas are directional):

| arm | load before | wall | user s | sys s | max RSS KiB | assembly s |
|---|---:|---:|---:|---:|---:|---:|
| 100 MB base | 21.31 | 0:26.42 | 194.72 | 11.61 | 3,170,204 | 1.350 |
| 100 MB final | 20.02 | 0:25.61 | 195.44 | 10.46 | 3,290,668 | 0.986 |
| 100 MB 128-band final | 231.01 | 0:30.62 | 216.92 | 14.54 | 3,080,720 | 1.712 |
| 100 MB job-pipeline final | 10.31 | 0:26.57 | 205.20 | 10.64 | 2,139,692 | 0.945 |
| 1 GB base | 20.12 | 4:09.52 | 2,626.41 | 86.68 | 10,982,196 | 13.509 |
| 1 GB final | 11.30 | 4:03.35 | 2,612.08 | 76.58 | 11,029,936 | 9.786 |
| 100 MB fallback (`--lanes 1`) | 147.08 | 5:38.53 | 353.15 | 8.79 | 388,464 | 8.433 |
| 100 MB mid-resume adopt | 33.47 | 0:01.37 | 9.08 | 0.56 | 27,676 | — |

100 MB paired delta: wall −3.1% (helper CPU +0.4%, sys −9.9%), RSS +3.8%,
assembly −26.9%. 1 GB paired delta (base load 20.12 vs final 11.30): wall
−2.5%, user −0.5%, sys −11.6%, RSS +0.43%, assembly −27.6%.
`BOUNDARY_ASSEMBLE_PROFILE` m1 terms at 1 GB: `ingest_block_s 2.782 → 0.000004`,
`encode_sum_s 4.432 → 0`, `ingest_meta_s 0.812 → 0.015`; m11/m12/m13 ingest
remains (`m13_ingest` 2.016 → 1.592 s directional). Peak reorder bytes stay far
below the 4 GiB credit (118.6 MB at 1 GB; 32.6 MB at 100 MB).

## 6. Gaps, blockers and residual risks

1. **Supported path scope.** Direct streaming covers the three default
   Wires+Run emit branches that emit all K ranges in the Wires stage: W62 job
   pipeline (100 GB default), W49 overlap, and retained single-sort with no
   oversize range (100 MB/1 GB default). Unsupported shapes fall back exactly:
   `nlanes<=1` (`wires_with_engine`), retained path with any oversize range
   (run-stage replay), fused env prototypes (`ONE_EXPANSION_FUSED_*`), and
   `emit_ranges_with_engine` emission of missing groups. If a direct checkpoint
   exists but a fragment still carries m1 staging, assembly refuses by name
   instead of mixing paths.
2. **Fragment v3 bytes changed in direct path.** `fragments/frag.G` has
   `block_count == 0` and loses its m1 block records/bitstreams; existing
   baseline gates that compare fragment bytes against pre-W84 baselines
   (e.g. W49/W62/W70 baseline arms) need a fresh baseline. Container members,
   non-fragment artifacts, journal v4/chi-only/tail-v2 contract, pins and
   refusal/resume behavior are preserved.
3. **Resume semantics.** A fresh/resumed `wires` stage clears stale direct
   artifacts and restarts emission. After the Wires stage has completed, a
   cross-session `run` adopts the direct checkpoint when range files exist, and
   assembly adopts the partial + staged directory; if the partial is missing or
   truncated the existing refusal (`direct m1 container partial missing/length`)
   fires by name rather than producing a wrong container. Mid-emission crash
   before the Wires journal re-runs the Wires emission (same as the base Wires
   stage). No per-block durable frontier inside emission was added.
4. **Serialized commit.** `DirectM1Stream` holds its ordering mutex while
   processing committed payload and buffering the 8 MiB write; at 100 GB the
   commit copy is bounded by one range payload per prefix step and is projected
   small versus Wires+Run, but a dedicated ordered writer was not added. The
   measured 1 GB wall delta includes host contention; no 100 GB claim is made.
5. **Byte credit.** The 4 GiB reorder credit and C=64 window are fixed bounded
   constants in the default path; no flag exposes them. At the measured shapes
   peak reorder is ≤118.6 MB (1 GB), well inside the bound. A future shape with
   >4 GiB ahead-of-prefix bytes blocks until prefix progress (no deadlock in the
   supported in-order dispatch paths).
6. **m11/m12/m13 remain fragment-staged.** W84 removes only m1 staging; the
   remaining fragment `317.9 MB` at 1 GB is m11/m12/m13 + headers + m13 staging
   directories. No View/postings/rank-store changes.
7. **No 100 GB/10 GB/Pile run.** Byte projections use the W83 accepted W76
   exact component ledger; timing is measured at 100 MB/1 GB only.

## 7. Reproduction

Everything is in the default `xsa build` route (no flags):

```
cd xsa
CARGO_TARGET_DIR=/tmp/w84-target BUILD_JOBS=16 taskset -c 32-63 \
  cargo build --release --locked -p xsa --bin xsa

# 100 MB 16-band exact (and 128-band, job-pipeline 256 MiB, fallback --lanes 1)
taskset -c 32-63 python3 xsa/tests/range_fragment.py /tmp/w84-target/release/xsa \
  --columns /tmp/w70-cols100 --work /mnt/nvme1n1/erikg/w84-test/100m-final \
  --groups 16 --workers 16 --lanes 16 --target 1000000 \
  --grant 1073741824 --cap 1073741824 \
  --evidence /mnt/nvme1n1/erikg/w84-test/ev-100m-final
# 1 GB 142-band exact
taskset -c 32-63 python3 xsa/tests/range_fragment.py /tmp/w84-target/release/xsa \
  --raw /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw \
  --map /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/map \
  --columns /mnt/nvme2n1/erikg/w64/prep1g-base4/cols \
  --work /mnt/nvme1n1/erikg/w84-test/1g-final \
  --groups 142 --workers 16 --lanes 16 --target 1000000 \
  --grant 1073741824 --cap 1073741824 \
  --expected-sha 5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b \
  --expected-size 846903896 --timeout 2400 --resume-timeout 900 \
  --evidence /mnt/nvme1n1/erikg/w84-test/ev-1g-final

# verify container-member/non-fragment parity, fragment staging removal, direct
# accounting, fallback and mid-resume evidence
python3 scripts/verify_w84.py --root /mnt/nvme1n1/erikg/w84-test --out-dir metrics/
```

The mid-resume check uses a copy of the completed 100 MB workdir with the
post-Wires state only (`plan`+`wires` journal records, `fragments`, `full`,
`wires`, `carries`, `ranges.txt`, `state/m1-direct.*`) plus the emitted
partial frontier `64 + 2336 + payload_bytes` bytes from the completed
container; `--range-native-resume` then adopts the direct m1 payload and
publishes the exact pin (logs: `100m-midresume.stages.stderr`,
`100m-midresume.assemble.stderr`).

## 8. Files

* `README.md`, `commands.txt`, `identity/` (base/final xsa sha256 + version).
* `scripts/verify_w84.py` (metrics/parity/member/fragment/fallback assertions).
* `metrics/`: `members.tsv`, `parity.tsv`, `disk.tsv`, `direct.tsv`,
  `timing.tsv`, `savings.json`.
* `logs/`: `verify.log`, `selftest.*`, per-arm `assemble.stderr` and selected
  `stages.stderr`, refusal `summary.json`, load snapshots, build tail.
