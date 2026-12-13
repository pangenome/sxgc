# 1 GB: balanced shard fold + heap sweep + wide lanes

Date: 2026-12-13 UTC. Canonical 1 GB pin for every row below:

```
5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b
846,903,896 bytes
```

There is no one-day claim here. The table records the two coupled repairs
that became necessary when K exceeded 16: (1) a serial fold of K compact
contexts and (2) the original 256-entry scan in the range-summary sweep.

## Final clean K=64 run (`k64-final.log`)

Identity:

```
git=085ee362b21259dba5312eae3e69b7ed7d4da531 (clean)
source_sha256=0499f5f2cb991579ad9e2018abf4b88b8baed679cb148760367241f6c812af5d
bundle=900c8501aa92763902d17f00cfffd11545847612acfa1f5072db9bd88cd55d82
```

Command: `-j 64 -m 4G --shards 64 --range-summaries`:

```
PFP_ROW_MARKS lanes=64 marks_bytes_per_lane=4,036,088 marks_bytes_total=258,309,632
PFP_ROW_TIME order_s=31.776522 expand_pipe_s=54.878681 waves=44
build --pfp: rows 125.526 s
BALANCED_FOLD shards=64 merges=63 acc_bytes=100,925,264
FOLD_TOTAL schedule_wall=24.915625 s fold_wall=4.017499 s mode=balanced
SHARD_MEMORY max_shard_kb=2,591,064 shard_peak_sum_kb=165,343,532
WALL 198.43 s MAXRSS 4,973,636 KiB
```

Shared box, so wall is not a quiet-window headline. `MAXRSS` here is the
4 GB row-arena regime, not the old 45 GB "fill the dial" shape. The shard
RSS sum repeatedly counts shared file mappings in each child; the compact
accumulator is 100,925,264 bytes and is the durable state that matters for
context merge.

## The two repairs, isolated

### Balanced fold

`range_summary` used to fold compact partials one at a time. At K=128 that
was measured at **140.057 s of serial fold** (`k128-sequential-fold-scalar-sweep.log`).
`FOLD_TOTAL ... mode=balanced` now merges adjacent compact partials in
parallel levels and writes an all-shard ledger only after the complete
accumulator is durable. At K=128 the same shape took **4.043 s**; at K=64 the
final run took 4.017 s, with the same 100,925,264-byte accumulator. The
`range_summary` test also exercises ledger/resume and corrupt-carry refusal.
`k128-balanced-scalar-sweep.log` is the K=128 balanced control.

The balanced ledger is content-addressed and atomically published; tails
remain until a later successful finalization, so an interrupted build has
all the bytes needed to repeat the deterministic fold. No partial prefix is
presented as the whole tree.

### Heap sweep

`rangesummary::SweepTracker` had a scalar loop over all 256 rr_len entries
on every run. `xsa_finish` already knew the operation can be a max-heap
point/reset problem; the summary tracker now uses the same shape. It visits
only entries actually above m3 (measured average 1.47 in the finisher) and
preserves the exact array transition.

A standalone oracle (`xsa/tests/range_summary_sweep.cpp`, run by
`xsa/tests/range_summary_sweep.py`) checks 2,400,000 randomized advances
against an independent copy of the original scalar transition, including
first-run and same-code branches:

```
PASS range-summary sweep heap equals scalar transition for 2,400,000 advances
```

At K=64, the direct A/B on the same geometry moved `expand_pipe_s` from
111.937334 s to 52.667952 s and `pfp_rows` from 181.604 s to 117.986 s.
The later final run above shows the expected host/load variation
(54.878681 s / 125.526 s); do not cherry-pick the lower numbers as a
performance headline. Both are on a loaded shared system.

## Width after the pinned serial tails

K=64 final-code run: 198.43 s. K=128 heap run (`k128-heap.log`):

```
PFP_ROW_TIME order_s=18.619315 expand_pipe_s=56.266623
build --pfp: rows 114.849 s
BALANCED_FOLD shards=128 merges=127 acc_bytes=100,925,264
FOLD_TOTAL schedule_wall=25.040266 s fold_wall=4.062551 s
WALL 187.67 s
```

Wide lanes help row sorting (`order_s` 31.78 → 18.62), but the totals are
close: 187–198 s at 1 GB. More shards alone are not the one-day mechanism.
At K=256 the machinery executes and is tested on small fixtures, but Marks
is mutable O(parse_positions) state per lane; production width must be
priced, not assumed.

## What remains for the ladder

- 10 GB must run on this stack and match
  `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`
  before any 100 GB launch.
- At 1 GB the exact build still takes roughly three minutes on a contended
  host. Linear scaling would be ~2.8–3.0 days at Pile size, so the current
  tree has not earned a one-day claim.
- Row forwarding/sorting, context lookup, serial route/index work, and
  assembly are the remaining separately attackable components; each must
  keep the byte pins and fixed-memory scaling gates.

Signed base: `085ee362` for the clean K=64 final run; the K=128 logs are
the same code path from immediately before the documentation/receipt-only
commit. Source digest for the C++/Rust changes is identical.