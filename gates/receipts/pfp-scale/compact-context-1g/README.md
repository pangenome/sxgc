# Compact context, 1 GB exact at 16 shards

Date: 2026-12-12 UTC. Clean binary `b2ef35ba`; full identity below.

## Result

The one-day-route experiment is exact but not yet a one-day demonstration.

Command (fresh scratch):

```
xsa build --pfp /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw \
  --docs-map /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/map \
  -T .../scratch -o .../index -j 32 -m 4G --shards 16 --range-summaries
```

```
5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b
846,903,896 bytes
WALL 382.54 s MAXRSS 5,005,816 KiB
```

1,000,000,666 rows under 16 shards, all 16 range writers concurrent, exact
summary-only carry prepass. `SHARD_MEMORY` for the final config:

```
shards=16 concurrency=16 total_grant=4,294,967,296
max_shard_kb=2,627,668 shard_peak_sum_kb=41,863,500
```

`run.log` has every shard peak; `checkpoint.journal` has the identity and
stage receipts.

## Same logical run at -m 48G

`run-m48.log` is the identical shard/identity source with `-j 32 -m 48G`:

```
5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b
WALL 411.81 s MAXRSS 46,223,160 KiB
max_shard_kb=2,627,844 shard_peak_sum_kb=41,870,148
```

The `-m` dial chooses the row arena: at 48G it reserved a **45,090,769,048-byte
arena** (`slots=938,179,281`). The smaller 4G grant produced identical bytes
with less memory and no wall penalty. The grant is an upper bound, not a
wanted allocation target; reducing the arena is part of the one-day shape.

Why the parent max RSS still reads 5 GB at -m4G: `pfp_rows` has the row
arena. `SHARD_PEAK` measures context + writer children, not that arena.
The per-shard context RSS also includes shared mapped input/navigation pages;
summing `ru_maxrss` over 16 children counts those shared pages repeatedly.
The meaningful compact-tree measurement is the accumulator:

```
fold 0  acc_bytes=35,809,968
fold 1  acc_bytes=60,655,776
fold 2  acc_bytes=86,153,072
fold 3  acc_bytes=100,925,264
```

At K=4 the old full-slice route reached 30,806,564,472 bytes here, and the
100 MB same-K comparison shows the full representation's exact cost.

## Where the remaining wall is

From the `-v` run (`run-m48.log`):

- `pfp_rows` took **226.936 s**. Its own counter lines show
  `order_s=59.459515`, `expand_pipe_s=112.082587`,
  `sort_cpu_s=529.934717`, `gather_cpu_s=206.313336`, with 7,366,492,356 key
  comparisons and 1,609,122,868 exact text comparisons for 1 GB.
- The slowest per-shard context feed at K=16 was about 70 s; the slowest
  writer about 15 s. Context/writer were concurrent and overlapped each other.
- Serial fold of the 16 compact partials stayed at a 100.9 MB accumulator;
  final assembly was 22.35 s.

This is why a 5.8× wall reduction over the old full-slice run is not the
finish line. Scaling the same shape by another 1,310× would still miss a day,
and `rows.<k>` costs 12 B/row on scratch. The next work remains:

1. parallel row/bin emission and its sort CPU (the dominant 226.9 s stage);
2. context streams that do not fault through the whole text per row at scale;
3. removal or compression of the O(corpus) row spool and serialized assembly;
4. K=32/64 dial-flatness measurements at 10 GB before any 100 GB run.

`--range-summaries` remains opt-in.

## Identity

```
git=b2ef35ba65895a61f86d30e83edb5f08150ee8dd (clean)
source_sha256=e69f7cee8888ad27109b7853222e8ba66ed59419812fbe123798bc02c1526fa7
bundle=adafb8378c6edf790e86ae77696b8ac463dddaac54c02b9ec8ce25c41b4cade8
```

Companion 100 MB receipt: `../compact-context-100m/`.