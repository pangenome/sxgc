# 100 GB cold rehearsal at -m 60G — refused by name at the row-arena floor

Run: `xsa build --pfp pile-head100.txt --docs-map pilemap100 -j 32 --consumers 4
-m 60G --shards 1`, FRESH scratch (the first attempt was void: the journal of the
8h59m run is complete through emit, so a reissue against that scratch adopted
the finished product by hardlink in 13 min and tested nothing).

**Outcome: refused, wall 30,032.67 s (8 h 20 m), tree maxrss 199.7 GB.**
`MATCH=NO` (no product written). The failure is the finding.

## The law this run measured

```
pfp: PFP row arena: the fixed floor alone needs 159647418744 bytes, sort memory is 64424509440
```

The row arena's **floor is corpus-proportional and does not adapt**: 159,647,418,744 B
at n=100,000,000,001 = **1.5965 bytes per corpus byte** — identical `base=` to the
380 GiB run's `PFP_ROW_ARENA` line. Slots above the floor adapt to the grant;
the floor does not. At 60 GiB the floor alone exceeds the dial, so `pfp_rows`
refused with exact numbers, the finish died on the missing row stream
(`FATAL xsa_finish: read first ordered row`), and the build exited 1.

Projection to the full corpus (n=1,307,910,802,541): floor ≈ **2.09 TB**.
Consequences:

- **Monolithic at 300 GB: no** — it is refused at 100 GB already.
- **Monolithic at ANY dial on this ~1 TB machine: no** — the floor alone is
  ~2.1 TB. The full-Pile emit cannot be monolithic on this hardware, period,
  unless the floor itself learns to spill (not implemented; the refusal is the
  current truth).

## What did work at the dial (the other half of the answer)

Every stage before the emit ran at 60 GiB and completed:

- parse + census: completed within the run's 8 h 20 m.
- lift: `PFP_LIFT_TIME total=7855.059 waves=8 team_sum=256 ranges=256
  slots=839297509` — the lift ADAPTED to the small dial (8 waves over 256
  ranges; slots shrunk 6.2x from the 380 G run's 5,170,537,955), lower/upper
  ranks counted=routed=ordered=3,074,358,816. No OOM, no silent degradation:
  the dial was respected, the waves absorbed the difference.
- A live probe during the run caught a stage worker at **RSS 60.0041 GiB —
  exactly the dial.**

(The 199.7 GB tree maxrss vs the 60 GiB dial is recorded as an open question —
per-stage peaks were not in this log; likely concurrent child buffers. It does
not change the floor law, which is what stopped the run.)

## Consequence for pile.sxi2: the sharded emit is not optional

The row arena is an indivisible unit that becomes the wall at 13x — the exact
case the `--shards K` mechanism exists for: K shards partition the row space,
each shard's floor is ~2.09 TB / K. Shapes that fit a 300 GB-class budget:

| K | floor/shard | + slots at ~150-300 G shard-memory |
|---|---|---|
| 8 | ~261 GB | tight at 300 G, fine at 350-400 G |
| 16 | ~130 GB | comfortable at 150-300 G |

Pre-emit stages (parse, census, lift) are proven dial-adaptive by this run and
can stay monolithic at -m 300G; only the emit needs the partition.

## Next gate (proposed)

100 GB, `--shards 4` (floor ~40 GB/shard), `--shard-memory 60G`,
fresh scratch — **byte-identity to the certified pin `312958d1…`**. That
validates the sharded emit at pin scale and prices its wall, before the same
shape launches at 1.31 TB.

Raw evidence: `sandbox/pile100-rehearsal2-cold60g-014046/` (build.log quoted
here; scratch kept, 153 GB of fresh stage artifacts — nothing was adopted).

## CORRECTION (same day, before any launch): --shards does NOT divide this floor

The "sharded emit" table above is WRONG and is retracted. Code evidence:

- `xsa/runtime/pfp/rows.cpp` takes the whole corpus and whole columns, sizes the
  arena by whole-tape geometry (`emit_arrays(n,m,...)`, line 537) and ROUTES its
  single emitted row stream into K sinks (`--sinks K --sink-glob`, lines 489-516).
  The K shard children are downstream consumers of the routed row groups
  (--shard-memory governs them, not the rows stage).
- Therefore the rows stage pays the FULL floor at any K. A `--shards 4` 100 GB
  run at -m 60G would refuse with the same message after the same ~8h of
  pre-emit work; it was stopped before wasting the box again.

## The floor, decomposed (rawview::budget, raw_rank_view64.hpp:90)

base(n,m) = n + (p+r)*m + max(n/8, p*m) + Pages(pg) + team terms, where
p = bytes of a corpus offset, r = bytes of a parse position:

- `n` - the RAW TEXT VIEW itself: 100.0 GB of the 159.6 GB floor at 100 GB.
  File-backed and reclaimable - rows.cpp:522-524 says so in its own comment:
  "The raw text mapping is read-only file-backed page cache, never sort
  arena... the kernel reclaims those pages under pressure."
- `(p+r)*m` - the parse-position <-> text-offset index: ~27-30 GB.
- `max(n/8, p*m)` - the position bitmap: ~12.5 GB.
- Pages directory, marks, team buffers: the remainder.

So the refusal at 60 GiB was CONSERVATIVE: the anonymous (non-reclaimable) floor
is ~59.6 GB <= the 64.4 GB grant. The formula charges the reclaimable text as
mandatory. Projections at 1.31 TB: formula floor ~2.0 TB; honest anonymous
floor ~0.7 TB (index ~441 GB + bitmap ~241 GB). Consequences:

- Monolithic 1.31 TB on this ~1 TB machine: possible ONLY with a formula fix
  (charge the text as page cache, not arena) plus NVMe-backed text paging.
- 300 GB monolithic at 1.31 TB: needs the anonymous index/bitmap to page too -
  a design change to the emit substrate (report to the operator, do not
  implement unilaterally).
