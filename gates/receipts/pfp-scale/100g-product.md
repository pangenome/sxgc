# The first 100 GB container

`xsa build --pfp /mnt/nvme2n1/erikg/pile-head100.txt --docs-map /mnt/nvme2n1/erikg/pilemap100
-j 32 --consumers 4 -m 380G --shards 1` — binary `xsa 0.1.0 (116ee8b6651b)`, cores 0-31
pinned, cgroup MemoryMax 400 G, 24 h bound. Exit 0.

| | |
|---|---|
| **wall** | **32,332 s = 8 h 59 m** (parse ADOPTED from the journal; a cold start adds its 68 min ≈ **10.1 h** total) |
| **product** | `index.sxi2` **69,146,841,904 B** (69.1 GB, 0.69x the corpus) |
| **sha256** | `312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542` |

## Phases

- **parse**: adopted (74,952,452,152 B of columns, seconds). The original run measured it:
  68 min, `count_passes=1`, 24,404,943 text accesses = one per 4 KiB page, 0 spilled.
- **lift**: re-ran, ~55 min by subtraction (start→census minus census 2,109 s).
  HONEST GAP: its `PFP_LIFT_TIME` line is absent from this run's log — a logging gap,
  recorded as such, not reconstructed.
- **radix census**: 2,109 s, 315.5 GB. **w=174** (25 key words), 173 depth passes,
  2,058 ranges, **max_bucket 80,667,855 ≤ target 80,789,656**, ZERO keep_whole notes —
  the 1.12 G-row bucket that starved the previous attempt to one core refined to
  equal-count ranges. Cost of the refinement over the previous census: +45 GB, +2 min.
- **ordering waves**: 6, 1.18 G units — the refinement pass only; the main sort is the
  radix-routed expansion (the same shape appears at 10 GB, where waves cover 2.9%).
- **emission**: ~7.4 h, 66 checkpoints, final `rows=100,000,000,001`, tree ~3.7 cores
  (producer + 4-encoder consumer), peak RSS ~368 GB of the 380 GiB grant, scratch
  used 100.4 GB (1.0x the corpus). Sustained rate **3.75 M rows/s** — matching the
  10 GB receipt's 3.86 M/s; an early 60 s sample that read 2.4 M/s and projected
  11.6 h was pessimistic, and is kept here as a reminder that 60-second samples of a
  30-hour-scale pipeline are noise.

## Product verification (`xsa stats`)

```
n = 100,000,000,001        r = 31,381,597,694      chi = 24,185,339,204
chi_complete = true        chi_ef_ratio = 0.063
m1  31,381,597,694 runs   29,738,280,736 B
m5  24,185,339,204 witness 12,194,502,226 B
m11 490,337,464 = r/64     3,922,699,728 B        (stride 1/64 confirmed)
m12 30,646,092 = r/1024      248,999,568 B        (block grid confirmed)
m13 862,898,581            20,736,537,752 B
m15 16,119,767 documents     36,165,080 B         (the pilemap count)
m20 (trie)                  2,269,656,072 B
```

The run count equals the pinned historical 100 GB reference (31,381,597,694) — the
overlapping v10 semantics are unchanged by every optimisation that got here.

## What had to be true for this run to finish

Each of these killed a previous 100 GB attempt; each is closed by its own receipt:
parse re-read amplification (223x → one pass), the indivisible routing cell (→ adaptive
radix), DocAcc at 104 B/node (→ 16 B), the Zipf-starved lift (→ 32/32 lanes), the posting
EEXIST on stale scratch (→ unique names + named causes), planner cardinality and equality
replay (→ divided), the u64-as-bytes tie-break (→ whole-ID compare, 7-byte reproducer),
the serial consumer (→ 4 encoders behind one scanner, 2.55x at 10 GB), and the 63-bit
radix key cap (→ multi-word keys, this run's census line).
