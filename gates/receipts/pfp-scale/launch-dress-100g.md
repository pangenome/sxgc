# Launch dress rehearsal — 100 GB at -m 60G on the final stack

`xsa build --pfp pile-head100.txt --docs-map pilemap100 -j 32 --consumers 4
-m 60G --shards 1` from main `ca070091` (all five changes: file-backed rows
substrate, vocab descent, parallel parse sweep, finisher zero-RAW, radix
naming). Fresh scratch, fresh journal.

**VERDICT: byte-identical to the certified container.** Pin
`312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542` AND
whole-file `cmp` IDENTICAL against `pile100-mw-040622/index.sxi2`.
This qualifies the exact launch stack at 100 GB.

## The wall, honestly: 23 h 20 m vs the certified run's 8 h 59 m

The dial that was REFUSED this morning ("the fixed floor alone needs
159,647,418,744 bytes") now builds the certified bytes — but the tight dial's
price moved to the emit, and it is large:

| phase | this run (-m 60G) | certified (-m 380G) |
|---|---|---|
| parse + census | ≤ ~1 h (radix naming: `external_merge_passes=0`; scan 13.1 min, sort 9.8 min; stage entered lift at minute ~50) | part of a much longer pre-emit |
| lift | 8 waves, 9,751 s (PFP_LIFT_TIME) | single-roomy pass |
| **emit (pfp_rows)** | **~20 h at ~9.4 cores** | ~8.6 h |
| finish | streamed after | streamed |
| **total** | **84,016 s** | **32,332 s** |

## The floors at 100 GB — the night's central claim, measured at scale

`PFP_ROWS_FLOOR phase=preplan anonymous_bytes=21,515,916` (21 MB) and
`phase=route anonymous_bytes=3,229,776-3,374,352` (3.2-3.4 MB). This morning
the same stage demanded 159,647,418,744 B. The one-mode law holds at 100 GB:
mandatory anonymous RAM is plan-sized, the corpus-proportional substrate
streams. Tree maxrss 205.9 GB = the ~60 G dial + reclaimable file-backed
cache on an idle box.

## The tight dial's named costs (all journaled)

- census radix: **w=483** digits, 8,009 ranges, 343,561 buckets, max_bucket
  20.9 M — versus w=174 at the 380 G dial: the small arena forces ~2.8x
  deeper keys.
- parse tails spilled 58.06 GB (`tail_spill_bytes=58060482934`), spill operand
  traffic 573 GB read / **9.79 TB written** (`bytes_written=9789038149632`,
  amplification 2.321 on the gather line) — the tight-dial write
  amplification is real and large; at the 380 G dial tails spilled 0.
- the level-2 recursion ran (second PFP_PARSE over a 25.45 GB corpus,
  spill-free): the census warranted the onion.
- confirmed at 100 GB in-journal: 2,062,573,925 distinct types against
  3,181,334,488 occurrences — the corrected type profile.
- Journal gap, recorded: no PFP_VOCAB size line surfaced in this run's
  stage journal; the type count bounds the vocab at corpus-scale with
  offsets (Amendment 8's corrected rationale stands).

## The launch arithmetic this receipt buys

The emit is the long pole at tight dials (~20 h at 60 G vs 8.6 h at 380 G —
a ~2.3x wall penalty, concentrated in rows). At 1.31 TB (~13.1x the rows):

- at a 60 G-class dial: emit alone plausibly 9-11 DAYS.
- at a 380 G-class dial: ~4.5-5 days total, matching the original
  projection - and the pre-emit that used to be a third of it is now hours.
- the un-run lever: `--consumers 8/16` (the emit's producer had 5.36x
  headroom at C=4; C=4 itself bought 2.55x at 10 GB). A bounded experiment
  at 10 GB prices it before launch.

Decision list for pile.sxi2: dial (recommend 380 G-class - the parse no
longer needs big grants, the emit does), consumers (run the 8/16 experiment),
m14 (wants a pfp-route wiring decision), names wiring (titles.bin -> m16).
