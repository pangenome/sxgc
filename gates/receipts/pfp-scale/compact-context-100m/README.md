# Compact cross-process context windows — 100 MB exact gate

Date: 2026-12-12 UTC. Binary built clean at `b2ef35ba` (see identity below).
Input: `real-v10-map100-S4bZm0/inputs` (100,000,503 bytes).

## Verdict

`--shards 4 --range-summaries` remains byte-exact after replacing the
full-tree shard context with contiguous **compact boundary windows**:

```
ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c
91,598,584 bytes
```

The canonical gate `xsa/tests/build_pfp_range_summaries.py` passed (including
corrupt summary/carry refusal and resume), `build_pfp.py` passed, and the
new `ctx::fold_tests::compact_windows_through_scratch_match_serial` passes.
That test drives the actual cross-process route: `finish_window` →
`encode` → `FoldAcc::resume` → `FoldAcc::fold`, after every band, and compares
the final member (and `merge_partials`) to the serial builder.

## What changed

`context()` now calls `Builder::set_window(first_row)` and
`finish_window(...).encode()`; `FoldAcc::fold()` uses compact
`fold_window()` semantics. A compact partial retains every supported node and
both boundary paths (so contexts that cross a shard boundary can still join),
not every below-support interior node. `FoldAcc::encode` writes the same
XSLICE02 form, so resume and mixed full/compact fold remain legal.

The old route's `set_slice()` retained every node because a neighbor might
lift a low-count context over `min_support`. For contiguous ranges that is
over-conservative: an interior context cannot recur in a neighbor; only the
two boundary paths can meet. The existing `fold_window` proof already covered
the in-process windowed consumers; this is the cross-process bridge.

## Same-input before/after (K=4, -j4, -m2G)

Both rows are the canonical 100 MB input with four shards and range summaries.
The baseline was run immediately before the patch; both were measured under
the host's heavy shared load, so treat the times as engineering observations,
not quiet benchmarks.

| | full slices (`set_slice`) | compact windows |
|---|---:|---:|
| wall | 355.7 s | **55.63 s** |
| parent max RSS | ~22 GB | **2,229,916 KiB** |
| shard context+writer peak sum | 23,524,908 KiB | **1,180,432 KiB** |
| largest shard pair | 8,249,852 KiB | **297,668 KiB** |
| final accumulated context | 5,860,454,160 B | **12,572,968 B** |
| product | exact | exact (same bytes) |

Per-shard `SHARD_PEAK` from the compact run:

```
shard 0 ctx_kb=217088 writer_kb=80580 peak_kb=297668
shard 1 ctx_kb=217088 writer_kb=80580 peak_kb=297668
shard 2 ctx_kb=217088 writer_kb=80580 peak_kb=297668
shard 3 ctx_kb=217088 writer_kb=80580 peak_kb=297668
```

(`SHARD_MEMORY` reports the same 297,668 KiB max / 1,180,432 KiB sum.)

## Identity

```
git=b2ef35ba65895a61f86d30e83edb5f08150ee8dd (clean)
source_sha256=e69f7cee8888ad27109b7853222e8ba66ed59419812fbe123798bc02c1526fa7
bundle=adafb8378c6edf790e86ae77696b8ac463dddaac54c02b9ec8ce25c41b4cade8
```

`run.log` is the compact canonical run; `checkpoint.journal` carries the
same identity and receipts.