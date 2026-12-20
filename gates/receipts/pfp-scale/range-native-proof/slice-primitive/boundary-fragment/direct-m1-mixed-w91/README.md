# W91 — direct final m1 streaming for mixed retained/oversize default shapes

Base: `main` `8647f07ff4643d79379a9941956fc9bf80b1dadb` ("docs: record W88 10GB
gate and direct-m1 blocker"). Isolated worktree; **one writer**; **no
push/merge**; **no Emender/Tier1/Tier2 edits**; **no new user flags/gates/
alternate builder**; **no 100 GB run**. Receipt:
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/direct-m1-mixed-w91/`.

All byte figures are **decimal**. Source diff: **1 file**,
`xsa/runtime/pfp/range_fragment.cpp` (+333/−49; see `identity/source.patch`).
Fresh clean ordinary default build: `/tmp/w91-target/release/xsa`, helper
`range_fragment` SHA-256 `88fe5e0a...`; bundle
`7ef3a675d74fd03330229aae95b1b5ee00ee31a8d5de97e0c02ad03821761052`.

## 0. Result in one paragraph

The W84 ordered final-m1 emitter now streams the **mixed retained/oversize
Wires+Run default shape** (the W88 10 GB blocker) with no m1 staging in any
fragment. The Wires stage submits every retained range in lexical range order
and declares the oversize ids **deferred**; the session-scoped
`DirectM1Stream` stays open across the stage boundary, holds the retained
ranges ahead of the deferred gaps in its bounded reorder buffer (peak
**2,747,915,906 B ≤ 4 GiB credit**, peak **455** pending ranges at 10 GB), and
the Run stage submits the deferred oversize fragments in lexical order and
writes the same 96-byte checkpoint and 16 B/block directory stage. Range/block
commit order, the single-block seam buffer, the 4 GiB credit and the C=64
emission-skew window are preserved; the window bounds in-stage submission skew
over the retained sequence (plan ids skipping declared deferred gaps) and over
the deferred sequence, while the cross-gap hold is bounded by the credit. A
mixed shape whose retained ahead-of-gap bitstreams would exceed the credit
fails by name (`DirectM1PendingCapacity`) and retries the exact staged
fallback; an incomplete direct state resumed in a fresh helper session is
rebuilt in lexical order rather than mixing staged/direct fragments.

Exact gates all pass: 100 MB 16-band / 128-band `ee8d83b1…` (91,598,584 B),
1 GB 142-band `5aa10bac…` (846,903,896 B), two mixed retained/oversize 100 MB
fixtures with gap at range 0 (6 oversize / 10 retained) and range 9 (1
oversize / 15 retained, prefix committed in Wires) plus a 2-lane mixed arm,
all 10 container members and all non-fragment artifacts byte-identical to the
pre-W91 W84 baseline (mixed arms compare against the W84 staged fallback
arm), 38 named refusal mutations + validated resume on every fresh arm, 3
additional named direct-m1 refusals, cross-session direct adoption and
incomplete-state rebuild exact. **Fresh ordinary-default full 10 GB** passed:
`rc=0`, pin `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`,
size **7,780,454,408 B**, external **`cmp_rc=0`**, 10/10 members byte-identical
to W88, 2,051/2,051 non-fragment artifacts identical, **512/512 fragments
`block_count == 0`**, `state/m1-direct.ckpt` 96 B + `m1-direct.dir`
54,295,072 B, direct m1 active (`mode=mixed deferred_ranges=117`, 3,393,442
blocks = 3,392,930 direct + 512 seam, payload 3,200,571,304 B), fragment bytes
6,242,198,029 → 2,863,436,560 B, **net disk removed 3,324,466,301 B** (workdir
11,717,612,874 → 8,393,146,744 B; scratch 37,034,501,438 → 33,710,035,314 B),
assembly 98.025 → 52.105 s (`ingest_block_s 42.896032 → 0.000017`,
`encode_sum_s 62.313399 → 0`). Wall 20:32.86 vs W88 24:26.75 with recorded
shared-host load (`taskset -c 0-255`, load before 29.59, sampled load1 peak
235.10).

## 1. What changed

`xsa/runtime/pfp/range_fragment.cpp` only:

* `DirectM1Stream` accepts an optional **deferred mask** (oversize range ids
  emitted in the later Run stage). For mixed mode it tracks submitted ranges,
  the retained and deferred emission frontiers separately, and keeps the same
  C=64 window for each sequence; an ahead-of-gap non-deferred range may wait in
  `pending_` without blocking on prefix progress, bounded by the existing
  4 GiB byte credit. If the Wires stage would exceed the credit it raises
  `DirectM1PendingCapacity` instead of deadlocking; the session retries the
  Wires stage with direct streaming disabled (exact staged fallback). Regular
  (non-mixed) paths keep the original window/credit semantics byte-for-byte.
* `release_deferred()` switches the mixed stream to its Run phase where credit
  blocking is safe because the Run stage emits every deferred gap in lexical
  order. `snapshot()` exposes the post-Wires hold (`pending_ranges`,
  `buffered_bytes`, `next_range`, committed blocks).
* `DirectM1Session` (session-scoped, in `frag_session`) owns the stream across
  the Wires and Run commands of one helper session. `wires_and_replay_with_engine`
  creates it with the deferred mask when `retained_ranges > 0` and
  `oversize_ids` is non-empty (unless fused env prototypes); retained ranges
  are written through `write_range_fragment(..., dm)` as before with
  `block_count = 0`, and the stream is **not** finished at the end of Wires;
  `RANGE_FRAG_M1_DEFER` and `RANGE_FRAG_M1_HOLD` record the hold.
* `frag_session` `run`: the same-session open mixed stream is released and
  passed to `emit_ranges_with_engine`, which submits the deferred oversize
  fragments through `write_range_fragment` and then finishes the stream
  (`RANGE_FRAG_M1_DIRECT mode=mixed` — a single finish line, same preview
  fields plus `peak_reorder_ranges`/`deferred_ranges`). When `emit_ranges_with_engine`
  owns direct fragments its dispatch order is lexical so the contiguous prefix
  is always claimed by an unblocked worker; when direct is null the existing
  cost-aware order is unchanged.
* `frag_session` `run` for a **fresh helper session**: if a direct state exists
  without a checkpoint (`m1-direct.dir` or `partial` present) the session
  rebuilds every range in lexical order on a fresh stream
  (`RANGE_FRAG_M1_REBUILD mode=run`; all fragments rewritten `block_count=0`,
  checkpoint written) rather than mixing staged and direct fragments; if the
  direct temp env is absent it cleans the direct artifacts and rebuilds staged
  (exact fallback). A mixed stream still open at session end is refused by name.
* Unsupported shapes keep the exact staged path: `nlanes <= 1`, all-oversize
  unsupported-job fallbacks, fused env prototypes, direct temp env absent, and
  missing-group emission without direct. Checkpoint format (96 B), directory
  stage (16 B/block), assembly adoption and refusal checks are unchanged.

No m1 payload spool, row spool, sideband, `.transport`, `.runs` or extra
container copy is added. The cross-stage hold is the compressed canonical m1
block bitstreams of retained ranges only, in bounded memory (byte credit 4 GiB;
metadata O(pending blocks/ranges)).

## 2. Exact validation

Every fresh arm runs `xsa/tests/range_fragment.py` (fresh build + 38 named
refusal mutations + validated resume + no-spool checks) and records
`ev-<arm>/summary.json` (`result=pass`, 38/38 refusals, `RANGE_FRAG_ADOPT
index`). All arms used the final binary; `taskset` and load are in
`metrics/timing.tsv`.

| arm | fixture | pin / bytes | result |
|---|---|---|---|
| 100 MB, 16 groups | default 100 MB raw/map + `/tmp/w70-cols100`, grant/cap 1 GiB | `ee8d83b1…` / 91,598,584 | exact, direct m1 (37,742 blocks = 37,726 direct + 16 seam), 67/67 artifacts, 38/38 refusals, resume |
| 100 MB, 128 groups | same | `ee8d83b1…` / 91,598,584 | exact, direct m1 (37,614 + 128 seam), 515/515 artifacts, 38/38 refusals |
| 1 GB, 142 groups | `rolling-build-1g-U4MRhu` + `prep1g-base4/cols`, grant/cap 1 GiB | `5aa10bac…` / 846,903,896 | exact, direct m1 (359,269 + 142 seam), 571/571 artifacts, 38/38 refusals, resume |
| 100 MB **mixed gap@0** | 16 groups, grant/cap 419,430,400 (`slot_cap=6,141,569`) | `ee8d83b1…` / 91,598,584 | exact, **6 deferred / 10 retained**, Wires hold 10 ranges / 19,683,968 B `next_range=0 committed_blocks=0`, direct m1 `mode=mixed`, 67/67 artifacts vs W84 staged baseline, 38/38 refusals |
| 100 MB **mixed gap@9** | 16 groups, grant/cap 440,401,920 (`slot_cap=6,578,121`) | `ee8d83b1…` / 91,598,584 | exact, **1 deferred / 15 retained**, Wires hold 6 ranges / 9,967,937 B `next_range=9 committed_blocks=24,635`, direct m1 `mode=mixed`, 67/67 artifacts, 38/38 refusals |
| 100 MB mixed gap@0, 2 lanes | same geometry, `--expand-lanes 2` | `ee8d83b1…` / 91,598,584 | exact, mixed direct payload/dir/CRC/FNV equal gap@0, fragments byte-identical, 67/67 artifacts, 38/38 refusals |
| mixed staged fallback baselines | W84 binary on the two mixed geometries (`dm=nullptr`, fragments staged) | `ee8d83b1…` / 91,598,584 | exact; 16 fragments, `block_count` sum 37,757, fragment bytes 72,662,629; member/artifact reference for the two mixed arms |
| cross-session direct adoption | completed mixed gap@0 workdir with journal stripped to plan+wires, index/groups removed, partial frontier restored | `ee8d83b1…` / 91,598,584 | exact, `RANGE_FRAG_RUN ranges=0 adopted_retained=16`, `RANGE_FRAG_M1_ADOPT mode=direct`, no rewrite (67/67 artifacts) |
| cross-session incomplete rebuild | completed mixed gap@9 workdir with range 9 artifacts + checkpoint removed, stage/partial kept | `ee8d83b1…` / 91,598,584 | exact, `RANGE_FRAG_M1_REBUILD mode=run ranges=16`, fresh `RANGE_FRAG_M1_DIRECT mode=direct`, all 16 fragments rewritten `block_count=0`, 67/67 artifacts |
| direct-m1 refusal mutations | gap@0 adoption copy with ckpt byte flipped / dir truncated / partial truncated | exit 1 | named: `direct m1 checkpoint checksum`, `direct m1 directory stage missing or wrong length`, `direct m1 container partial length differs from checkpoint` |
| **10 GB ordinary default** | `/mnt/nvme2n1/erikg/pf-10gb.txt` + `pilemap100`, 512 groups / 256 workers / 256 lanes | `5f133df3…` / 7,780,454,408 | exact, `rc=0`, `cmp_rc=0`, mixed direct active, 2051/2051 artifacts, 512/512 contexts, no spool |

Journal on every arm: `xsa-range-fragment-v4`, `writer_mode=chi-only`,
`tail_contract=xsa-range-tail-v2`, `groups.count == groups`; no
`rows.*`/`sideband.*`/`*.transport`/`*.runs`/`*.tmp*` files; every
`full/range.<g>/context.stderr` has exactly one `SIDEBAND_TIME` and
`text_at_calls=0`. `xsa/tests/default_fast_stack_guard.py` passes
(`DEFAULT_FAST_STACK_GUARD_PASS gates=5 ...`) and bundle `range_fragment
selftest` passes (`BOUNDARY_SELFTEST_PASS cases=2 fragments=237 ...`).

## 3. Container/member and artifact parity

`metrics/members.tsv`, `metrics/parity.tsv`:

* 100 MB 16-band: 10/10 members byte-identical to W84 `100m-final`; m1
  35,967,704 B / count 38,647,521 / sha `2e97605d…`; m13 `7e6c1bf1…`;
  67/67 artifacts identical; all 16 fragments byte-identical to W84
  `100m-final` (`block_count=0`).
* 100 MB 128-band: 10/10 members equal; m1 direct split 37,614 + 128; 515/515
  artifacts; fragments byte-identical to W84 `100m-g128-final`.
* 1 GB 142-band: 10/10 members equal; m1 `343,149,688 B` / `19c44976…`, m13
  `d2142138…`; 571/571 artifacts; fragments byte-identical to W84 `1g-final`.
* Mixed gap@0 / gap@9 / 2-lane: 10/10 members equal to the W84 staged
  baseline (and to each other); 67/67 non-fragment artifacts identical;
  final fragments all `block_count=0`, runs sum 38,647,521, fragment bytes
  35,318,816 vs baseline 72,662,629; m1 payload `35,361,496`, directory
  `603,872`, `m1_crc=215363801`, `directory_fnv=8515798857472401633`
  (identical across all 100 MB arms).
* 10 GB: 10/10 members byte-identical to W88 (`m1 3,254,868,712 B /
  9c03462e…`, `m5 1,294,231,276 B / 0afb4a42…`, `m11 434,360,504 B /
  5c86418d…`, `m12 27,571,784 B / 53e79182…`, `m13 2,400,727,096 B /
  1d9722d9…`, `m20 365,090,256 B / fe113b91…`); 2,051/2,051 artifacts
  identical (`plan a25d7b66…` 47,106 B, `ranges 795a3681…` 54,767 B,
  `trailer 7039b9f5…` 368,694,320 B, 512 `wires/local.*`, 512
  `carries/carry.*`, 512 chi, 512 tail); columns identical W75/W88
  (`parse 99a67029…`, `typemeta 17781cbf…`, `inverse 861d6002…`,
  `histogram 49a0c7ed…`, `vocab 1d372751…`).

Fragment v3 bytes intentionally differ from the W84 staged baseline because
the m1 staging (block records + bitstreams) is gone in the direct path; all
non-fragment artifacts, journals, members and pins match. Group records hash
the smaller fragments.

## 4. Disk bytes eliminated

`metrics/disk.tsv` (exact measured):

| case | groups | base fragments | final fragments | fragment delta | dir stage | ckpt | net removed |
|---|---:|---:|---:|---:|---:|---:|---:|
| 100 MB 16 | 16 | 72,662,629 | 35,318,816 | 37,343,813 | 603,872 | 96 | **36,739,845** |
| 1 GB 142 | 142 | 674,196,033 | 317,923,048 | 356,272,985 | 5,750,576 | 96 | **350,522,313** |
| 100 MB mixed gap@0 | 16 | 72,662,629 | 35,318,816 | 37,343,813 | 603,872 | 96 | **36,739,845** |
| 100 MB mixed gap@9 | 16 | 72,662,629 | 35,318,816 | 37,343,813 | 603,872 | 96 | **36,739,845** |
| 10 GB ordinary default | 512 | 6,242,198,029 | 2,863,436,560 | 3,378,761,469 | 54,295,072 | 96 | **3,324,466,301** |

The 10 GB result matches the W88 blocker projection byte-for-byte
(`3,378,761,469 − 54,295,072 − 96 = 3,324,466,301`). Whole-workdir and
scratch measurements agree (within log-size bytes):

| path | W88 staged | W91 mixed direct | delta |
|---|---:|---:|---:|
| `range-fragment` workdir (`du -sb`) | 11,717,612,874 | 8,393,146,744 | −3,324,466,130 |
| scratch total (`du -sb`) | 37,034,501,438 | 33,710,035,314 | −3,324,466,124 |
| output `index` | 7,780,454,408 | 7,780,454,408 | 0 |

No `.partial`, row, sideband, transport, runs or temp file remains after
assembly; the workdir `state/` holds only `m1-direct.ckpt` (96 B) and
`m1-direct.dir` (16 B/block).

## 5. Bounded reorder / direct accounting and timing

`metrics/direct.tsv`:

| arm | mode | ranges | runs | blocks | direct | seam | payload B | dir B | peak reorder B | peak ranges | deferred |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 MB 16 | direct | 16 | 38,647,521 | 37,742 | 37,726 | 16 | 35,361,496 | 603,872 | 28,952,045 | 14 | 0 |
| 100 MB 128 | direct | 128 | 38,647,521 | 37,742 | 37,614 | 128 | 35,361,496 | 603,872 | 16,024,906 | 54 | 0 |
| 1 GB 142 | direct | 142 | 368,036,627 | 359,411 | 359,269 | 142 | 337,396,776 | 5,750,576 | 118,613,590 | 34 | 0 |
| 100 MB mixed gap@0 | mixed | 16 | 38,647,521 | 37,742 | 37,726 | 16 | 35,361,496 | 603,872 | 31,299,870 | 15 | 6 |
| 100 MB mixed gap@9 | mixed | 16 | 38,647,521 | 37,742 | 37,726 | 16 | 35,361,496 | 603,872 | 30,519,798 | 14 | 1 |
| 100 MB mixed gap@0, 2 lanes | mixed | 16 | 38,647,521 | 37,742 | 37,726 | 16 | 35,361,496 | 603,872 | 22,333,176 | 11 | 6 |
| 10 GB default | mixed | 512 | 3,474,883,891 | 3,393,442 | 3,392,930 | 512 | 3,200,571,304 | 54,295,072 | 2,747,915,906 | 455 | 117 |

All arms report `reorder_window=64`, `reorder_credit=4,294,967,296`; direct
seam buffer remains at most one 1,024-run block. At 10 GB the post-Wires hold
is exact: `RANGE_FRAG_M1_HOLD mode=mixed ... deferred_ranges=117
pending_ranges=395 buffered_bytes=2,106,373,809 next_range=0 committed_blocks=0`;
the Run stage raises peak pending to 455 ranges / 2,747,915,906 B (65% of the
4 GiB credit) and commits all 512 ranges, 3,393,442 blocks, 3,200,571,304 B
payload and 54,295,072 B directory. `RANGE_FRAG_M1_ADOPT mode=direct` in
assembly re-verifies checkpoint counts, partial length, canonical m1 header,
directory FNV/size; the final container pin remains the end-to-end integrity
gate. `DirectM1PendingCapacity` (credit overflow fallback) is implemented but
not triggered by any gate: every measured mixed shape is ≤ 2.75 GB pending.

Timing (`metrics/timing.tsv`; `range_fragment.py` arms `taskset -c 128-159`,
10 GB `taskset -c 0-255`; host load recorded, contention from W89/W90 active
during parts of the run, so deltas are directional):

| arm | load1 before | helper session s | fold s | assemble s | total s |
|---|---:|---:|---:|---:|---:|
| 100 MB 16 | 95.83 | 15.590 | 0.836 | 1.090 | 17.784 |
| 100 MB 128 | 75.07 | 16.462 | 0.875 | 1.779 | 19.386 |
| 1 GB 142 | 198.18 | 246.447 | 7.219 | 10.539 | 266.104 |
| 100 MB mixed gap@0 (W84 base) | 110.98 | 54.128 | 0.840 | 1.642 | 56.983 |
| 100 MB mixed gap@0 (W91) | 61.49 | 35.264 | 0.785 | 0.991 | 37.300 |
| 100 MB mixed gap@9 (W84 base) | 112.74 | 54.103 | 1.163 | 3.216 | 58.886 |
| 100 MB mixed gap@9 (W91) | 45.08 | 33.320 | 0.837 | 1.027 | 35.457 |
| 100 MB mixed gap@0, 2 lanes | 34.37 | 140.610 | 0.799 | 4.103 | 145.791 |
| 10 GB default (W91) | 29.59 | 945.121 | ~56* | 52.105 | 1,232.86 (20:32.86) |

\* 10 GB fold wall from log mtimes (13:35:48 → 13:36:44); W88 reported 50.382 s.

10 GB detailed observations:

* GNU time: wall **20:32.86** (1,232.86 s; epoch delta 1,233 s), user
  107,175.29 s + sys 4,600.64 s = **111,775.93 CPU-s (90.66 avg cores)**,
  max RSS **232,810,960 KiB (~222.0 GiB)**, exit 0; `taskset -c 0-255`.
  W88: 1,466.75 s, 113,509.51 CPU-s (77.38 avg cores), 229,427,360 KiB.
* Helper phases: `PFP_VIEW_PHASES total_s=11.195623` (census 0.152295,
  scatter 4.758568, plcp 6.112942, rmq 0.167626); `RANGE_FRAG_ROUTE_BUILD
  builds=1 wall_s=67.008645 cpu_s=11313.697746`; `RANGE_FRAG_SESSION_PHASES
  plan_s=29.003647 wires_s=519.457301 run_s=328.589443
  session_wall_s=945.121124`. W88: View 23.664, Route 81.169, wires+run
  989.090 (609.364 + 379.726), session 1,104.771.
* Wires: `RANGE_FRAG_WIRES_PHASES lane_prepare_s=0.066655
  oversize_scan_s=124.183941 retained_scan_s=222.265700 compose_s=0.096683
  replay_s=148.429547 save_s=0.406413 wires_s=499.147281`; `RETAIN retained
  395 / nonretained 117 / replayed 395 / replay_rows 6,562,509,966`. Run:
  `RANGE_FRAG_RUN ranges=117 lanes=117 rows=3,437,490,034 order_calls=363
  order_desc=3,144,184,996 wall_s=141.820016`. `PFP_WIRES_RUN_FALLBACK
  reason=nonoversize`, `stream=0` (same policy as W88).
* Assembly (`BOUNDARY_ASSEMBLE_PROFILE`): total **52.105164 s** vs W88 98.025
  (**−46.8%**); `ingest_block_s 0.000017` (W88 42.896032),
  `encode_sum_s 0.000000` (W88 62.313399), `ingest_s 18.754378`,
  `ingest_meta_s 0.046107`, `ingest_m11_s 2.964175`, `ingest_m12_s 0.108367`,
  `ingest_m13_s 15.633520`; `BOUNDARY_CONCAT_PROFILE blocks=3,393,442
  m1_direct_blocks=3,392,930 m1_seam_blocks=512`; `RANGE_FRAG_M1_ADOPT
  mode=direct ranges=512 runs=3,474,883,891 blocks=3,393,442 ...`.
* Journal/contexts: `xsa-range-fragment-v4`, `complete`, `chi-only`,
  `tail-v2`, 512 groups; 512/512 contexts one `SIDEBAND_TIME` and
  `text_at_calls=0`; `groups.ndjson` 512 chi-only records; no spool/temp
  artifacts; `fold` trailer byte-identical W17/W23/W88 (`7039b9f5…`).
* Host load: load1 before 29.59; 42 samples over 21 min, sampled load1 peak
  **235.10**, last 22.83; W89/W90 activity overlapped (`samples.tsv`).

## 6. Gaps, blockers and residual risks

1. **No 100 GB run** (lane instruction). The 10 GB ordinary-default mixed
   shape is measured exactly; the 100 GB default W62 job-pipeline path remains
   the W84 supported all-oversize path and is untouched.
2. **Cross-stage memory hold.** Retained canonical m1 block bitstreams wait in
   memory between the Wires and Run stages because the oversize gaps are only
   emitted in Run. The hold is bounded by the existing 4 GiB credit (measured
   peak 2.75 GB at 10 GB; post-Wires 2.106 GB); if a shape would exceed the
   credit the Wires stage raises `DirectM1PendingCapacity` and retries the
   exact staged fallback. No gate triggers that retry (all measured mixed
   shapes fit); the fallback logic is covered by the old-binary staged
   baseline (identical output) and code path inspection rather than a
   >4 GiB fixture. Metadata is O(pending blocks/ranges) beyond the payload
   credit.
3. **Resume semantics.** A fresh helper session that finds direct artifacts
   without a checkpoint rebuilds every range in lexical order
   (`RANGE_FRAG_M1_REBUILD`), re-expanding the ranges (exact; row expansions
   are not reused across processes). A completed direct state is adopted
   without re-emission (`RANGE_FRAG_RUN ranges=0 adopted_retained=512` at
   10 GB; 16 at 100 MB). A mixed stream still open at session end is refused
   by name instead of publishing a mixed workdir.
4. **Run-stage dispatch order.** When the direct emitter owns the fragments,
   `emit_ranges_with_engine` dispatches lexically (instead of cost-descending)
   so the prefix is always claimed by an unblocked worker and the reorder
   window/credit cannot deadlock; non-direct runs keep the cost-aware order.
   At the 10 GB shape all 117 oversize ranges are claimed concurrently, so
   measured Run wall is comparable/directional (141.8 s vs W88 172.2 s under
   different host load).
5. **Shared-host contention.** W89/W90 work overlapped the 10 GB run; load
   before 29.59 and sampled peak 235.10. Wall/CPU/phase deltas are directional;
   all pins, members, artifacts, counters and contract checks are
   deterministic.
6. **Fragment v3 bytes changed in direct paths** (as in W84): direct fragments
   carry `block_count=0` and lose m1 staging; baseline comparisons use the W84
   direct arms for non-mixed shapes and the W84 staged arms for mixed shapes.
7. **No production/default/Lean/Emender/Tier1/Tier2/Architecture-B edits; no
   new flags/gates; no push/merge.**

## 7. Files

* `README.md`, `commands.txt`.
* `identity/`: base/final xsa and helper SHA-256, `version.json`, bundle path,
  build log/out, source diff/stat, guard/selftest logs, load snapshot,
  10 GB columns SHA-256 and checkpoint journal/errors.
* `scripts/verify_w91.py` (members/artifacts/fragments/direct accounting/
  refusals/resume/10 GB assertions), `scripts/make_resume_cases.py`.
* `metrics/`: `members.tsv`, `parity.tsv`, `disk.tsv`, `direct.tsv`,
  `timing.tsv`, `savings.json`.
* `logs/`: `verify.log`; `arms/` (per-arm stages/assemble stderr);
  `resume/` (mid-resume/incomplete/refusal logs + case metadata);
  `evidence/` (38-check summaries); `10g/` (stages/assemble/fold stderr, GNU
  time, command, load/free/df, samples, journal, groups); `verify10g/`
  (`index.sha256`, `index-size.txt`, `reference.sha256`, `cmp-rc.txt`,
  `cmp.txt`, `fragment-summary.txt`).

All workdirs and the fresh 10 GB scratch/output remain under
`/mnt/nvme1n1/erikg/w91/` for independent inspection; W84/W88 baselines are
read-only under `/mnt/nvme1n1/erikg/w84-test/` and
`/mnt/nvme1n1/erikg/w88/`.
