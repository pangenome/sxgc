# Incremental session BWT: no seams, and fast enough against static serve

**Verdict: go to an integration pilot on the stated three gates; not a drop-in `xsa` server.** Across two runs a four-byte append cost **0.020–0.026 ms/token mean, 0.034–0.042 ms p99** (limit 0.5 ms). A 1,024-byte width took **0.135–0.333× the actual static `xsa branches --cross-doc --serve` width kernel** on matched prefix snapshots (limit 2×). The two-part suite that failed for 513/1,024 LSM contexts now has **0/1,024 wrong**. All 16,384 immediately following queries saw the new bytes, including the occurrence at the live end.

Two qualifications change what one should integrate. The rope is **not** within 2× of the prior study's dense in-memory static rank directory: it takes 12.7–30.5× as long as that control across both runs. And returning the *forward SA coordinates* of a legacy branch frame costs considerably more than returning a width and next-byte counts. The measured path for complete hit fields took **1.43–3.40 ms** (checkpoint medians) at length 1,024, not the width-only time. These are single-session CPU measurements, not model tokens/s or a service SLA.

## What was actually built

We built [Heng Li's ropebwt3](https://github.com/lh3/ropebwt3/tree/b408339d0fb08fe0f4da5140507a6b8b854fa12f) at `b408339d`. Its literal version string is `3.10-r285-dirty` in upstream `main.c`; no upstream source was edited. [LICENSE.txt](https://github.com/lh3/ropebwt3/blob/b408339d0fb08fe0f4da5140507a6b8b854fa12f/LICENSE.txt) is **MIT**, copyright 2024– Dana-Farber Cancer Institute, and separately identifies its libsais dependency as **Apache-2.0**. The [receipt](rope-session-study/raw/measurement.log) contains the license text and source/binary hashes. No upstream source or binary is vendored here. This was a private measurement, not a license decision for the product.

The DNA CLI adds *records*, not continuations of the same byte string. Appending one new record per token or mapping English letters to `N` is not the experiment. The [study harness](rope-session-study/rope.c) links the unmodified upstream B+ run-rope objects `rope.o` and `rle.o` and calls `rope_insert_run` and `rope_rank2a` in process. The byte alphabet, online update and query adapter are ours. The seed transform and independent flat control use the same in-repo libsais as the [LSM study](lsm-session-study/README.md). This is a measurement of an actual upstream dynamic rank/insert kernel in a particular **byte** layout, not a timing prediction for an unmodified ropebwt3 CLI or an optimal byte-native tree.

* **One row order.** For forward session `T` store the BWT of `reverse(T) END`, with END less than every byte. Store END's BWT row `p` out of band. Every other row is one raw byte. To use unmodified six-symbol ropes, group byte `c` by `g=c/5`. In that group's rope store `1+c%5`; in the other active groups store zero ("not in this group", **not** END). All projections have the **same rows**. A rank of `c` needs only its own projection; a new group starts as a single all-zero run. The fixture has 30 distinct bytes in 11 groups, with 52 groups possible. These are not independently transformed blocks of text.
* **Insertion.** Appending `c` to `T` prepends it to the reversed string. Insert the projected symbol at old `p` in each rope. The target insertion returns the old count `rank(c,p)`; the new END row is `1 + #old bytes < c + rank(c,p)`. Update the cumulative counts. Conceptually this replaces the old END by `c` and introduces END at the new suffix's globally sorted row. There is no seal, repair neighborhood or second END at a token cut. Repeat in arrival order for all four bytes; only then query.
* **Width and branches.** Backward-search `reverse(Q)` by consuming the *original* `Q` left to right. For each half-open endpoint `i`, remove the implicit END with `i - (i > p)` before ranking. The resulting reverse interval's size is the forward width. The bytes preceding `reverse(Q)` are precisely the bytes **following** `Q`; paired endpoint ranks in each active projection return their histogram. END contributes one EOF iff `p` lies in the interval. Reversing the indexed text changes the direction of the search, **not** the requirement that the last append be visible.

## The same seam oracle; immediate visibility

The fixture generator, static `Block` build and width control are included directly from `lsm-session-study/study.c`. The harness uses the same material, PRNG seed 3191, random draws and cut positions as `check_seams`: all byte values as singletons, sampled substrings up to 1,024 B, and 512 deliberately crossing contexts for each split. Build the first piece, then feed every byte of every remaining piece into that one live index. Check against both a concatenated forward static index and an overlapping byte scan; the scan also supplies the full next-byte histogram and EOF.

| 64 KiB layout | Explicit crossings | Positive / 1,024 | LSM unequal widths | Rope unequal widths | Rope unequal histogram or EOF |
|---|---:|---:|---:|---:|---:|
| 1 × 64 KiB | 0 | 798 | 0 | 0 | 0 |
| 2 × 32 KiB | 512 | 798 | 513 | **0** | 0 |
| 4 × 16 KiB | 512 | 798 | 518 | **0** | 0 |

`ab | cd` gives `bc=1`. After `aba + a`, the single-byte width changes 2→3 and `aa` changes 0→1. An additional insert-from-empty test covers all 256 values, NUL and `0xff` included, new projections and the last byte's EOF. None is a byte sentinel in this adapter.

On the full chain the **first** query after *every* four-byte append was the 1,024 bytes ending at the just-inserted byte. Its expected width was computed independently: sort forward suffixes once, group equal 1,024-byte prefixes by literal comparison, then count starts in text order only up to the current end. No future-prefix counts, hashes or stale-base lookups. **16,384/16,384 exact**, each with one EOF; 15,305 were unique, 1,079 already had other occurrences. This catches both zero-on-new and plausibly nonzero-but-one-short answers. Query latency includes searching the entire window. There is no background index update to wait for.

## Cost at the consumer's shape

Same seeded English-ish base (2,500,000 B) and tail (65,536 B), including the repeated 1,280 B passage in each 4-KiB page. One serial session on logical CPU 32, AMD EPYC 7713, GCC 13.3.0; construction restricted to CPUs 32–47. All text generated in scratch, no corpus-file input. The timed append is one synchronous four-byte insertion. Query count cycles 1…8 per token: first the fresh 1,024-byte suffix, then as applicable suffix lengths 1, 8, 16, 32, 64, 128, 512. All **73,728** queries compute next-byte counts. Separate checkpoints and oracle work are outside the request timings. Monotonic wall clock; p99 is the nearest rank of **individual** samples, not a percentile of batch means.

| Operation (16,384 requests) | Mean µs | Median µs | p99 µs | Max µs |
|---|---:|---:|---:|---:|
| Insert four bytes, queryable on return | 25.625 | 25.471 | **41.900** | 225.562 |
| Immediately following 1,024-B width | 415.004 | 410.221 | 479.642 | 8,126.922 |
| All 256 successor counts + EOF, **given** that interval | 6.237 | 6.280 | 9.940 | 140.430 |
| Insert start through exact width return | 440.629 | 435.791 | 510.950 | 8,157.062 |

Seed once: **251.5 ms** for reverse + transform + load the run ropes. If charged over this whole chain it adds 15.35 µs/token, for **40.98 µs/token** total mean, but is a real session-open cost. No base-sharing or copy-on-write cost is hidden in the per-token number: neither was implemented. The timed study *process*, including static oracle workspace, peaked at 43,736 KiB RSS, with no major faults or swaps. Not per-session resident size or a concurrency measurement. The host was shared and the long width outlier is real, not removed.

### The denominator matters: width vs width

At each chain position, freeze the prefix for two controls only: (1) the prior study's in-memory flat rank directory, (2) an independently built one-document SXI2 served by **unmodified `xsa` from this main checkout**. The rope is **not** rebuilt at a checkpoint. All three see the same 64 positive contexts per cell, six batches each. *Sampled*: random starts covering the last ~64 KiB. *Shared*: starts 0…256 in the long repeated passage. *Recent*: latest 64 overlapping windows ending four bytes apart. Each must walk all 1,024 steps; the comparison cannot win by losing matches.

| Tail grown | Rope µs (sampled / shared / recent) | Static **serve kernel** µs, same order | Rope / serve |
|---:|---:|---:|---:|
| 4 B | 428 / 417 / 407 | 2,572 / 2,576 / 2,546 | .166 / .162 / .160 |
| 4 KiB | 440 / 431 / 409 | 2,781 / 2,740 / 2,710 | .158 / .157 / .151 |
| 32 KiB | 415 / 405 / 398 | 2,777 / 2,768 / 2,873 | .149 / .146 / .139 |
| 64 KiB | 422 / 404 / 398 | 2,696 / 2,634 / 2,595 | .157 / .153 / .153 |

These are **means** (not optimistic fastest trials). Static serve normally also computes a mandatory full-context histogram. To measure just its width kernel, send `0xff || Q` as a [ladder frame](../../SERVING.md) with one depth 1,024 and explicit histogram mask 0. All bytes of `Q` are present; only the *leading* byte is absent. The requested rung walks `Q` and returns its width. The mandatory longer interval is then empty and costs no extension search. Every response was decoded and checked against the concatenated static width. Each cell's `BRANCH_STATS` confirms exactly `384 × 1,024 × 2 = 786,432` rank calls, **zero extension steps and zero LF steps**. Use the server's own `search_us_per_context`, including remap/ladder setup, excluding IPC, not the slower pipe round trip. Warm round-trip batch means are also recorded. The static control uses one worker on CPU 32. The [raw batches](rope-session-study/raw/measurement.log) and [server counters](rope-session-study/raw/static-serve.log) make both comparisons auditable.

**Fresh-build repeat.** The tables above use the first recorded run. A [second complete run](rope-session-study/raw/repeat/summary.log) in new scratch rebuilt the comparator to the identical binary SHA-256, passed every oracle and field check again, and gave 20.015 µs mean / 20.380 µs median / 33.770 µs p99 append. At the same checkpoint cells its rope widths were 176–416 µs, static serve 1,233–1,327 µs, ratios .135–.333. These sequential measurements on a shared host are not paired simultaneous CPU-speed measurements; absolute times varied materially, and the largest ratio in **either** run is still well below 2. No host-load correction is applied.

The first run's *flat* control took only **13.2–23.6 µs**. Its dense per-byte bitmaps and popcount beat B+ traversal and run decoding. If the denominator is that in-process flat static index rather than static **serve**, the width gate decidedly **fails**. The LSM study's 2.16× used that flat-index family; it is not the denominator of the table above.

## From width to a branches frame

Do **not** emit the reverse interval as the frame's `l,r`. For an occurring forward prefix `P`, its forward interval is partitioned by the next byte in sorted order, EOF first. Start both directions at all `n+1` rows. To extend forward by `c`, add `eof(P) + sum_{b<c} count(Pb)` to the old forward `l`; the new `r` is that new `l + count(Pc)`. The required counts are ranks on the *old reverse interval*. Update the reverse interval by the usual FM step. This maintains the actual forward coordinates using one index, but looking up all lower byte groups along the walk costs time. For the final histogram retain top K by descending count then ascending byte; `other = width - eof - sum(retained counts)`.

The harness implements this hit path and top-2 truncation. At each checkpoint it produced 32 length-1,024 hits and seven depths including empty and one-byte contexts. Packing the fields as legacy frames matched **all 156 frames byte-for-byte** against `xsa branches --cross-doc --serve -k 2`, including forward endpoints, nonzero EOF and nonzero `other`. The 32 long-hit **median local field-computation** times per checkpoint were **3.361, 3.401, 3.370, 3.317 ms**, excluding wire packing. The 6.2 µs histogram number above is the *marginal cost once the reverse interval exists*, not the price of forward row coordinates. The extra queries for suffix rungs in the consumer replay were started independently; no assumption that a forward-growing search gets an entire suffix ladder for free.

## Integration recommendation and limits

1. **Pilot the measured path**, not the DNA record API or an independent-block sum. If a separate license review permits it, pin just the tested upstream run-rope primitives under their notices and own the byte/session adapter. This is a smaller initial bet than a new rank implementation. If third-party code is not approved or the target is changed to the flat-rank budget, reimplement a byte-native dynamic rank/insert tree with subtree counts for `byte == c` **and** `byte < c`, then rerun both controls. Do not transfer these timings to a different kernel.
2. Seed a reverse index of the *one logical session* (the existing forward SXI2 is not that seed), update the primary row/counts synchronously, then expose the four-byte commit as one readable version. The study used a single owner and immediate same-thread reads. A shared immutable base plus copy-on-write rope paths is a candidate to measure, **not** a free property of this adapter. Keep a cheap width/counts path for clients that do not need forward coordinates; use the costed forward-coordinate path for frames that promise them.
3. **Still open:** exact legacy empty-*interval* endpoint conventions for all misses (empty-*query* was checked), all ladder masks/depths/top-K, document boundaries and attribution, multi-session isolation/atomic publication, persistence, concurrency, eight independent *long* queries, and dynamic-server IPC/backpressure/end-to-end latency. EOF and truncated `other` are checked for one continuous text, not document-local END. A byte or separator policy for the product is not decided by the all-byte unit test. Locate is not needed for these counts: in this family one ordinarily LF-walks to an SA sample (upstream `ssa`); live sample maintenance, mapping reversed offsets back to forward positions, and locate tails were **not** implemented or timed.

**Next falsifier:** a private session adapter, on the same generated bytes, must match real served frames also on misses, arbitrary ladders, EOF-only suffixes and ties, while charging commit publication, forward endpoints and serialization. Measure full synchronous 1–8-query token steps before making a throughput claim. This study changes no product file, protocol or default.

### Reproduce

Product baseline `8bedb448` (current `main` at worktree creation; only removal of `AGENTS.md` after the named `08414d79`). From the worktree root:

```bash
timeout 1200 taskset -c 32-47 bash gates/concresca/rope-session-study/run.sh /tmp/new-rope-study-logs
timeout 10 python3 gates/concresca/rope-session-study/summarize.py /tmp/new-rope-study-logs
```

Use a **new** output directory. Requires GCC, git/GitHub access for the pinned measurement dependency, Linux `taskset`/`time`, Python 3, and the normal offline Cargo/native dependencies for `xsa`. The script builds the static comparator in scratch by default; `XSA=/absolute/path/to/matching/xsa` uses a prebuilt copy. For the recorded run that copy was separately built from this same clean product tree with the script's Cargo flags. All synthetic texts, containers, tool builds and caches for the experiment are scratch artifacts. [Raw evidence](rope-session-study/raw/): individual token latencies, query manifest, per-hit frame fields, upstream/Cargo and server diagnostics, and [reduced tables](rope-session-study/raw/summary.log). No Pile data or production scratch is used.
