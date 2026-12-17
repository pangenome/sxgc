# M3: retained single-sort schedule, exact-chi boundary, finer range geometry

Base: main `f9dce9ca` (default PFP range-native route, M1/M2 merged).  Worktree
only; no push/merge.  One public `xsa build` surface, no new flag or env gate.

## 1. Exact-chi split: what chi needs, and why one-pass fusion is blocked

`SweepImpl::advance` (`xsa/runtime/bit6/xsa_finish.cpp`) maintains a 256-column
threshold `rr_len[c]` with a live witness position `rr_pos[c]`.  At a
character-change run boundary it (a) clamps every column above
`m3 = min(previous_interior, topLcp)` -- emitting the held witness when the
column was active -- and (b) raises the previous and new run codes to `topLcp`
when the strict comparison holds.  `finish()` clamps everything at `-1`.  A
range's emitted witness set is therefore a function of:

1. the incoming 256-column state (`rr_len`, `rr_pos`, `rr_act`, `p`,
   `p_sa_last`, `previous_interior`, `m`, `first`) carried across the range
   boundary; and
2. the ordered run stream `(code, head position, tail position, top LCP,
   interior-min LCP)` for every closed run in the range.

Checks/experiments (reproducible):

- `range_fragment selftest` now runs `BOUNDARY_CHI_CARRY_PROBE`: the same
  three-run range emits `cold=3` witnesses from a cold local sweep and
  `hot=5` from the exact carried state (`cold_first=9989`, `hot_first=9500`);
  and two streams with identical m1-visible `(code, length)` but different
  LCP/positions emit different witness sets (`same_m1_different_chi=1`).
- `chi_carry_census.py` (2,000 deterministic random maximal-run ranges against
  carried prefix states) reports 1,862 differing trials, `mean_symdiff=2.914`,
  `max_symdiff=9` over the active columns, and a per-column count difference
  histogram with **max absolute count difference 2**.  So the *size* of the
  carry correction is small, but its positions and emitting boundaries still
  depend on the local LCP/position event sequence.  No compact summary of the
  sweep *output transducer* was found that avoids replaying that sequence;
  storing per-run records at 10 GB is a `3.47B`-run spool (~139 GB at 5x8B/run),
  and the row stream itself is 120 GB at 12 B/row.  Both violate the
  no-row/sideband/transport/runs-spool law.
- A fragment m1 payload holds only Huffman codes and gamma lengths; it cannot
  reconstruct LCP values or head/tail positions.  The compact range summary
  (`min_clamp`, `max_raise`, `cold` state) composes the *state transition*, not
  the emitted witness sequence.  A second exact row expansion is therefore
  required for chi in a K-invariant parallel schedule (or a serial carry chain
  / a run spool, both rejected).

Consequence implemented here: one full descriptor **order/sort** per job (the
duplicate sort removed), while the exact chi/fragment/context replay still
expands rows from the retained ordered slots rather than re-sorting them.

## 2. Retained single-sort schedule

`wires_and_replay_with_engine` (session `wires` command) replaces the old
two-stage Wires/replay split for the default route:

1. A prefix batch of ranges whose aggregate descriptor count fits the existing
   per-lane slot arenas is packed onto lanes by cost-aware LPT (capacity is
   `descriptors <= plan_slots`, cost is `rows + 0.25 * descriptors`).
2. Pass 1 orders each job once into the lane arena at a recorded offset and
   feeds the local Wires summary from the same row expansion.  No extra slot
   memory is allocated; the arena is the one the lane already owns for the
   grant.
3. `LocalWireComposer` steps the exact Wires transition range by range as
   soon as the following range's first byte is known (same algebra/checks as
   `compose_local_wires`), producing the exact compact carry and GroupCarry.
4. The range is replayed from its retained ordered slots (`expand<0>` directly;
   `order_calls=0`, `order_desc=0`) into the same fragment/chi/context
   children.  Before the next batch, any single held range is compacted to slot
   offset 0 so freed holes cannot overlap new ranges.
5. Ranges whose descriptors exceed one lane arena fall back to the ordinary
   two-pass path and are replayed by the session `run` command.  The session
   records which ranges this session already produced; `run` adopts those files
   and replays only missing ranges (e.g. a resumed partial group set), keeping
   all journal refusal/adoption checks unchanged.

Default geometry: `groups = clamp(n / 6_250_000, 1, 512)` (100 MB stays 16;
1 GB becomes 160, clamped to the 142 Route jobs; 10 GB selects 512, clamped to
the Route job count).  Finer ranges cut the two-wave tail and make one range's
ordered slots fit a lane arena for the retained schedule.  Lanes remain capped
at 16 by default; the 10 GB production confirmation configured 32 lanes as in
the prior 10 GB receipt.  Cost-aware dispatch is also applied to the ordinary
`run` fallback path and standalone `frag_wires` scan.

Work counters: `RANGE_FRAG_WIRES` prints pass-1 `order_calls`, `order_desc`,
`expand_rows`, `order_s`, `expand_s`; `RANGE_FRAG_RETAIN` prints
`retained_ranges`, `nonretained_ranges`, `replayed`, `replay_order_calls`,
`replay_order_desc`, `replay_expand_s`; `RANGE_FRAG_SCAN`/`RANGE_FRAG_RANGE`
print per-range `wall_s` and `end_s` for occupancy/tail accounting.

### Boundary interior fix exposed by finer ranges

At 10 GB with 297 job-edge ranges, 61 boundaries are open (a run continues across
the boundary) versus 2 at 64 ranges.  Comparing the writer's outgoing
`writer-carry` with the composer's `chi-carry` showed a pre-existing algebra
bug in `merge_local_runs`: merging the open run's prefix with the next range's
first local run omitted `b.top` (the first continued row's LCP) from the merged
`interior`, while `RunScanner` folds that LCP into interior.  That left one
column active and caused one witness to be emitted twice (raw 2,676,925,007, distinct
2,676,925,006, duplicates=1; final pin still matched because m5 dedups).  M3
fixes `merge_local_runs` to use `interior = min(a.interior, b.top, b.interior)`;
the re-run reports raw=distinct=2,676,925,006, duplicates=0 and the exact pin
again (logs below).

## 3. Validation

Release build from the worktree: `cd xsa && cargo build --release`.

- `range_fragment selftest /tmp/m3-selftest`: pass, including
  `BOUNDARY_CHI_CARRY_PROBE`.
- `python3 xsa/tests/range_fragment.py xsa/target/release/xsa --groups 16
  --workers 16 --lanes 16 --timeout 300 --resume-timeout 180 --work … --evidence …`:
  pass; 100 MB pin `ee8d83b1…`, 91,598,584 B, 28 refusal checks, validated
  resume rewrote nothing, 16/16 contexts `text_at_calls=0`, no
  rows/sideband/transport/runs files, one Route build.
- `python3 xsa/tests/range_fragment_cancel.py … --timeout 180`: pass
  (`contexts_seen=4 writers_seen=4 xsa_rc=1`, no survivors).
- `python3 xsa/tests/build_pfp.py xsa/target/release/xsa`: pass (tiny K=1
  fallback, default/legacy determinism, resume, error cleanup).
- Scope parity: only the range executor, its default geometry and docs changed;
  no Tier-2 oracle, `/home/erikg/emender`, or Architecture-B token_view file was
  touched.  The exact full-container pins cover chi, support, status, SEP and
  document boundaries; `build_pfp.py` exercises document boundaries and query.
- Default no-flag 100 MB fresh build: pin
  `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`,
  91,598,584 B.
- Default no-flag 1 GB fresh build: pin
  `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`,
  846,903,896 B; 142/142 contexts `text_at_calls=0`; no spool files; one
  Route build.

### Before/after work counts and timings (paired, same host)

100 MB default route (16 ranges/16 lanes, no flags):

| metric | before (main binary) | M3 | change |
|---|---:|---:|---:|
| wall s | 31.05 | 28.03-29.99 (two fresh final-code runs) | -3.4..-9.7% |
| user+sys CPU s | 307.36 | 251.25-253.01 | -17.7..-18.2% |
| max RSS KiB | 16,188,792 | 16,205,936-16,213,828 | +0.1..+0.2% |
| Wires order calls / descriptors | 137 / 95,434,516 | 137 / 95,434,516 | pass 1 unchanged |
| replay order calls / descriptors | 137 / 95,434,516 | **0 / 0** | duplicate sort removed |
| total order calls / descriptors | 274 / 190,869,032 | **137 / 95,434,516** | -50% |
| rows expanded | 200,001,006 (2 passes) | 200,001,006 (2 passes) | exact chi/context still needs 2 expansions |
| helper session wall s | 25.91 | 22.64-24.76 | -4.4..-12.6% |

1 GB default route (142 ranges/16 lanes, no flags):

| metric | before (main binary) | M3 | change |
|---|---:|---:|---:|
| wall s | 367.19 | 328.90 | -10.4% |
| user+sys CPU s | 3,933.57 | 3,296.09 | -16.2% |
| avg cores / occupancy vs 16 lanes | 10.71 / 66.9% | 10.02 / 62.6% | route/front serial share |
| max RSS KiB | 20,635,004 | 20,575,796 | -0.3% |
| total order calls / descriptors (2 passes) | 284 / 1,876,358,562 (derived from 142 jobs) | **142 / 938,179,281** | duplicate sort removed |
| replay order calls / descriptors | 142 / 938,179,281 | **0 / 0** | |
| range wall min-max s | 11.09-49.19 (64 ranges) | scan 0.02-22.75, replay 0.03-14.81 (142 ranges) | finer ranges + LPT |
| helper session wall s | 322.35 | 284.27 | -11.8% |

Occupancy/tail details are in `100m-occupancy.json` and `1g-occupancy.json`
(per-phase makespan, ideal lane wall, serial tail, peak/average concurrency,
high-parallel fraction over active phases).  At 1 GB the three retained batches
have active-phase high-parallel fractions 0.80-0.87 and a serial tail of
24.0 s (scan) + 12.4 s (replay) above the ideal lane wall (plus the
route/front/assembly serial portions).  At 100 MB one batch yields 16/16
peak concurrency and 0.83-0.84 high-parallel fraction over active phases.

### 10 GB exact production confirmation

Fresh work dir `/tmp/xsa-frag-10g-m3-v3`, prebuilt 10 GB columns
(`/mnt/nvme2n1/erikg/ladder/d10g-scratch/.xsa-pfp-5ad56391be2f15bb/columns`),
10,000,000,000-byte raw, exact production command:

```
xsa build --pfp /mnt/nvme2n1/erikg/pf-10gb.txt   --docs-map /mnt/nvme2n1/erikg/pilemap100   --range-native-internal .../columns   --range-native-work /tmp/xsa-frag-10g-m3-v3   --range-native-fragments --range-native-groups 512   --range-native-workers 32 --range-native-expand-lanes 32   --range-native-target 50000000   --range-native-grant 4294967296 --range-native-cap 4294967296   --expected-sha 5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7   --expected-size 7780454408
```

- `rc=0`, `RANGE_FRAG_DONE`; size **7,780,454,408 B**, SHA-256
  **5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7**;
  pin verified by the coordinator after rename; external `cmp_rc=0` against
  the earlier exact 10 GB pin run (`/tmp/xsa-frag-10g-m3/range-fragment/index`).
- 297 ranges / 297 Route jobs (requested 512 clamped to jobs), 32 lanes,
  4 retained batches, 297/297 retained and replayed (`replay_order_calls=0`),
  61 open boundaries, 297/297 contexts `SIDEBAND_TIME` + `text_at_calls=0`,
  no `rows.*`, `sideband.*`, `*.transport`, `*.runs` files, one Route build.
- chi parity: raw=distinct=2,676,925,006, duplicates=0, m5 bytes
  1,294,231,276; m20 365,090,256 B, m15 3,604,040 B, docs 1,606,585;
  trailer 368,694,320 B (balanced fold 297 shards); 3,474,883,891 runs.

| metric | main baseline | M3 | change |
|---|---:|---:|---:|
| full wall | 46:30.17 (2790.17 s) production-10g; M1 post-merge 41:57.56 (2517.56 s) | **35:14.32 (2114.32 s)** | -24.2% vs production baseline, -16.0% vs M1 |
| Wires+replay passes | 784.091 + 1232.892 = 2016.98 s | **1519.50 s** (`wires_s`) | **-497.48 s (-24.7%)** |
| helper session wall | 2193.585 s (M1 confirmation) | **1902.94 s** | -290.65 s (-13.3%) |
| user / sys CPU s | 49,165.59 user (M1 confirmation; production baseline 50,852.91 user) | 40,821.63 / 2,571.42 | user -8,343.96 s (-17.0%) |
| average cores / occupancy vs 32 | 19.08 cores / 59.6% (production baseline) | **20.52 cores / 64.1%** | +4.5 pp |
| max RSS KiB | 166,720,056 (production) / 166,397,800 (M1) | **165,672,364** | -0.4% |
| total order calls / descriptors | 594 / 18,258,580,224 (2 passes × 297 jobs) | **297 / 9,129,290,112** | -50% sort work |
| replay order calls / descriptors | 297 / 9,129,290,112 | **0 / 0** | duplicate sort removed |
| rows expanded | 20,000,000,000 (2 passes) | 20,000,000,000 (2 passes) | exact chi/context still needs 2 expansions |
| range wall spread | 195.5-624.6 s (64 ranges, production) | scan 0.40-260.70 s, replay 0.21-93.46 s (297 ranges) | 4 batches |
| assembly | 90.17 s (M2 receipt) | 94.69 s | unchanged code |
| load average before -> after | 9.36..15.76 (M1) | 17.23 -> 14.85/20.89/23.76 | shared host, 31 users |

Occupancy/tail (from `10g-occupancy.json`): scan 4 phases, active makespan
953.14 s vs ideal 644.96 s (serial tail 308.19 s, high-parallel fraction 0.6725
over active phases); replay 4 phases, active makespan 557.88 s vs ideal
453.35 s (serial tail 104.53 s, high-parallel fraction 0.8078); peak
concurrency 32 ranges.  The scan tail is dominated by a few dense/high-cost
jobs in batch 1 (range95 260.7 s, range25 238.3 s) whose real order cost is
underestimated by the rows+d/4 cost hint; LPT cannot place a single range that
alone exceeds the lane mean.  The replay tail is much smaller because the
duplicate sort is gone.

The pre-fix log pair `10g-prefix-merge-bug-{stages,assemble}.stderr` records
the same build before the `merge_local_runs` interior fix (duplicates=1,
raw=2,676,925,007); the final run above has duplicates=0 and exact union.

## 4. Memory / spool audit

- No new anonymous allocation: retained ordered slots live in the lane's
  existing `arena` (sized by `plan_slots` from the grant), and the sort scratch
  is the lane's existing `sort_tmp`.
- No rows/sideband/transport/runs file; `find WORK -name rows.* -o -name
  sideband.* -o -name '*.transport' -o -name '*.runs'` is empty for every gate
  above.
- Per-lane RSS is unchanged within 0.2% at 100 MB and 1 GB; the previous
  4 GiB x lanes production envelope is unchanged (10 GB numbers below).

## 5. Remaining risks / next

- Exact chi still expands rows in replay; a true one-expansion parallel pass
  requires either a compact exact output-transducer summary (small measured
  difference, but event-prefix dependent; no sound compact form found) or a
  run/row spool (forbidden), or a serial carry chain (slower).
- Retained ranges are bounded by `plan_slots`; at 100 GB with the default 1 GiB
  grant a range can exceed one lane arena, so the pipeline falls back to the
  ordinary two-pass replay for those ranges (still LPT/finer-range scheduled).
  M4's bounded capacity work should revisit lane-grant sizing for retention.
- Batch barriers trade occupancy for the retained sort: three batches at 1 GB
  cost 36.4 s over the ideal lane wall and four batches at 10 GB cost 412.7 s
  (mostly a few high-cost jobs in the first scan batch); 10 GB numbers above
  show the same trade-off.  A sliding cross-batch lane handoff is the next occupancy step if
  the remaining tail matters.
- `run` on a resumed partial group set has no retained slots (new session) and
  uses the ordinary re-order replay; exact, but not the single-sort speed.
- Default lanes remain 16; production 10 GB used 32 configured lanes.
