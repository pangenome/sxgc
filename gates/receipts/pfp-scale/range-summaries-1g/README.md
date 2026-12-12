# 1 GB range-summary gate — exact bytes, not one-day machinery

Date: 2026-12-12 (UTC)

## Verdict

`--shards 4 --range-summaries` produced the canonical 1 GB container **exactly**:

```
5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b
bytes: 846,903,896
```

This is a correctness pass for the merged range-summary path, not a scale/speed
pass. The run took **2,208.90 s** and peaked at **117,470,172 KiB** in the
parent (`/usr/bin/time` on the build). `SHARD_PEAK` summed to
**129,106,516 KiB** over the four concurrently live shards; the largest single
shard pair was 59,177,556 KiB. The shard-side context trees, not row writing,
are the immediate blocker.

Load average at completion (23:06 UTC) was `103.48 106.02 114.95` on a shared
host. The wall is a contended upper bound and stays out of performance claims.

## Identity and command

The checkout and launched binary were:

```
git=56c966e63df70715cedea7ea8a9963c2052c863e
source_sha256=4222faeca05ddcf9d8db0acb2663f0de34d323948902c5a42df2e809cdabd7ee
bundle=f69dfc16e6df4ec0a7f76b7945bbb4d1ad660c05ac7864e7d2cfa5d910729f9e
features=consumers:present,naming:msd_radix,plans:present,resume:present,
         rows:file_backed,session:present,shards:present,typed_naming:present,vocab:present
```

```
xsa build --pfp /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw \
  --docs-map /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/map \
  -T /mnt/nvme2n1/erikg/ladder/rs1g/scratch \
  -o /mnt/nvme2n1/erikg/ladder/rs1g/rs1g.sxi2 \
  -j 4 -m 48G --shards 4 --range-summaries
```

`run.log` preserves the exact stderr. `checkpoint.journal` preserves the stage
receipts and identity. The 100 MB gate of this same code path passed separately.

## Where the resource goes

The split covered 1,000,000,666 rows:

| shard | rows | context peak KiB | writer peak KiB |
|---:|---:|---:|---:|
| 0 | 371,304,036 | 58,453,092 | 724,464 |
| 1 | 245,010,105 | 23,376,444 | 724,464 |
| 2 | 240,731,638 | 24,851,820 | 724,464 |
| 3 | 142,954,887 | 19,527,304 | 724,464 |

The exact radix/context writer internals are not the writer RSS. The context
partial retained by each shard is: `FoldAcc::fold` requires the complete
mergeable tree because `ctx::Builder::set_slice()` retains every node below
`min_support` in a shard. Waiting for four such trees and copying them into the
fine-grained accumulator creates a serial O(corpus) tail:

```
fold 0: acc_bytes=14,757,997,080
fold 1: acc_bytes=20,295,934,848
fold 2: acc_bytes=26,220,514,016
fold 3: acc_bytes=30,806,564,472
```

At 1.31 TB this shape is disqualified even though the 1 GB bytes are exact.
`ctx::Builder::set_window` / `ctx::FoldAcc::fold_window` already implement the
bounded-boundary alternative and have an in-memory byte-exact proof. The
cross-process shard bridge must use those semantics and pass the same pins
before this route can be called one-day machinery. `--range-summaries` remains
opt-in and **must not become default on the basis of this receipt**.

## What this does prove

- row summaries plus the summary-only carry prepass cover the whole range;
- four parallel range writers can produce the canonical 1 GB container;
- the summary path's necessary bytes and boundary constants are correct at 1 GB;
- the next measurement must be the compact-context implementation, at 1 GB and
  then 10 GB, with per-band RSS and total serial-fold bytes as explicit gates.