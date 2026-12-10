# Ladder 1 / 10 / 100 GB on the identity-verified stack (9-10 Dec 2026)

Binary: `xsa-dd9a615016c5` — git `dd9a6150`, bundle `715c790e…`,
features `naming=msd_radix, vocab=present, rows=file_backed`.
Every run journals `XSA_IDENTITY` at the head of `checkpoint.journal`,
so the artifact that produced any receipt is recorded with it.

## Rungs

| rung | pin | result | wall |
|---|---|---|---|
| 1 GB | `5aa10bac…` | **EXACT** | **241.6 s** (clean) |
| 10 GB | `5f133df3…` | **EXACT** | 4,130 s (contended by a concurrent 1 GB sweep; 2,669 s clean reference from `b2-consumers-10g.md`) |
| 100 GB | `312958d1…` | running | see below |

## The phase profile — the point of the ladder

**1 GB** (241.6 s total):

| phase | wall | share |
|---|---|---|
| naming (scan 0.69 + root 1.17 + radix 0.23 + gather 0.43 + name 0.98) | 3.6 s | **1.5 %** |
| level-2 recursion | ~0.1 s | ~0 % |
| rows + lift + emit + finish | ~238 s | **98.5 %** |

**10 GB** (4,130 s total):

| phase | wall | share |
|---|---|---|
| naming (scan 7.1 + root 12.7 + radix 2.1 + gather 5.0 + name 11.2) | 38.1 s | **0.9 %** |
| finish/emit (`XSA_FINISH_TIME total`) | 3,713 s | **89.7 %** |
| everything else (rows, lift, assembly, writes) | ~380 s | 9.4 % |

Inside the 10 GB finish:

```
read 1,851.8 s   scan_dispatch 1,313.9 s   pre 442.7 s   chi 65.1   tail 39.2
```

`read` and `pre` are the emitter **blocking on the scanner** through the
pipe; `scan_dispatch` is the scanner's own work. The serial head is
therefore ~35 % of the finish and is what the shard split targets.

**100 GB** (still running at the time of writing; 10 h 18 m in, emit
at 71 %):

| stage | wall | decomposition |
|---|---|---|
| level-1 naming | ~300 s | scan 65.6 · radix 35.7 · name 191.3 |
| lift | **5,649 s** | view 8.6 · count 552.5 · route 390.9 · **sort 1,393.9** · **expand 3,276.7** · finish 26.6; waves=3 ranges=67 workers=32 |
| rows + emit | ~11 h projected | `PFP_EMIT_CHECKPOINT range=256 rows=7.11 G/10.0 G` at 10 h 18 m |

## Conclusions that follow from the measurements

1. **The build is emit-bound.** Naming is 1.5 % / 0.9 % / ~0.8 % of the
   wall at 1 / 10 / 100 GB. Every sort-side redesign from the 8 Dec
   tournament (hash-split 1.25x, chunked IO 2.83x, depth-first 1+1
   fetches) acts on ≤1.5 % of the build at these scales.
2. **The second target is the lift's `expand`** (58 % of a 5,649 s lift
   at 100 GB → ~a day at Pile scale), then its `sort` (25 %).
3. **The first target is the emit's serial scanner.** Sharded emission
   (`--shards N`) already exists with independent run-aligned ranges and
   produced a byte-identical product at N=4 in a 100 MB test; a first
   (contended, therefore unusable) 1 GB sweep suggested the finish itself
   drops 231 s → 88 s at 4 scanners. A clean sweep is queued behind the
   ladder.
4. **Measurement hygiene**: the 1 GB shard sweep run concurrently with
   the ladder produced walls that prove nothing (318 / 2,225 / 3,443 s
   for 1 / 4 / 8 scanners) — one measurement at a time, always.

## The 10 Dec probes: the dial is exonerated, the scanner split does not pay, per-row cost is the suspect

**Scanner split (1 GB, idle box, merged tree 05075113, all pins EXACT):**

| arm | wall |
|---|---|
| `--consumers 8` (baseline) | **240.7 s** |
| `--scanners 4` | 378.2 s |
| `--scanners 8` | 279.7 s |

Splitting the scanner COSTS 1.6x at 1 GB (the 12 B/row spool plus
per-scanner state verification outweigh the parallel gain). Lane
parallelism is therefore NOT the emit's binding constraint, whatever
it is worth at 100 GB. The emit itself is 222.7 s of the 240.7 s
= 92.6% of the build at 1 GB, decomposed pre 40.1 + read 70.8 +
scan_dispatch 100.1.

**Dial probe (10 GB, idle box, both pins EXACT):**

| grant | arena | postings | wall | finish | ns/row |
|---|---|---|---|---|---|
| 96 G | 103 GB | 12.8 GB resident (limit 51.5) | 3,387 s | 3,173 s | 317 |
| 380 G | 408 GB | 10.4 GB resident (limit 204) | 3,226 s | 2,846 s | 285 |

The bigger dial is slightly FASTER and postings stay resident in both,
so "the grant buys a slow arena" is refuted. Per-row cost at 10 GB is
~285-317 ns regardless of dial.

**The remaining discrepancy:** the killed 100 GB run emitted 10.02 G
rows in 5 h 58 m of finish = ~2.1 us/row, ~7x the 10 GB cost. That run
was CONTENDED (three lanes were building and testing alongside it), so
scale and contention are confounded. A clean 100 GB rung on an idle box
is the only measurement that separates them; it was started
2026-12-10T14:3xZ with nothing else running.

**Correction to an earlier claim in this receipt's session:** the
container write rate is NOT a progress proxy - rows are buffered and
written at assembly, so "1.5 MB/s => 11.8 h left" was wrong. The rows
counter is the progress signal.
