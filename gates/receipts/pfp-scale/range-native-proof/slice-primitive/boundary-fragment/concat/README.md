# Streaming parallel canonical concatenation

Additive receipt for the boundary-fragment phase.  The integrated assembler no
longer retains every `Frag` while building canonical m1.

## Streaming shape

`assemble_sections_stream` reads and validates one fragment file at a time and
builds one canonical block at a time from unpadded bitstream segments:

* a `BlockTask` holds only the current block's head/gamma bitstreams;
* completed 1024-run blocks go to a bounded queue of `2*L` tasks;
* L encoder threads call production `Blocks::encode_block` and write separate
  result slots (no shared payload vector);
* the reader retains one open block plus the queue, then concatenates encoded
  payload/directory records in canonical order;
* m11/m12 entries and per-code m13 records are accumulated into their final
  directory vectors during ingest; each range's block/sample vectors are
  released after its turn.

`integrate` uses this path by default after writing fragment files; the
in-memory `fragments` vector is released before ingest.
`BOUNDARY_STREAM_ASSEMBLE=0` selects the old in-memory oracle for A/B checks.
The synthetic selftest also streams fragments through the 2-lane concat path
and requires whole-container equality with the original assembler.

## Exactness

K=4/16/64 and the real mid-run K=4 case all produce:

```
bytes  = 91,598,584
sha256 = ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c
cmp_rc = 0
```

## Measured concat behavior

`assemble_s` is the whole ingest+encode+concatenate phase.
`concat_encode_s` is summed encoder-thread time, `concat_wait_s` is summed
worker wait time, and `concat_max_queue` is queue high-water.

| case | concat lanes | blocks | assemble s | encode sum s | wait sum s | max queue | max RSS KiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| K=4 | 4 | 37,742 | 2.053 | 0.110 | 4.663 | 2 | 4,552,912 |
| K=16 | 4 | 37,742 | 2.024 | 0.119 | 4.569 | 3 | 4,536,116 |
| K=64 | 4 | 37,742 | 2.098 | 0.093 | 4.779 | 2 | 4,552,688 |
| mid-run K=4 | 4 | 37,742 | 2.119 | 0.131 | 4.859 | 2 | 4,557,760 |

The block encoder itself is only about 0.1 s of summed CPU at this corpus
size.  The approximately 2.1 s phase is dominated by serial fragment ingest,
bit appending, and final payload concatenation; more concat lanes do not make
this phase materially faster, and this is not presented as a concat speedup.
`maxrss_kib` is the whole-process high-water mark and remains dominated by
the range-lane pool.  The controlled streaming resources are the bounded
2–3-task queue and one-fragment working set; the measurement does not claim a
peak-RSS reduction.

## Files

* `k4/`, `k16/`, `k64/`, `midrun-k4/`: exact logs and index SHA.
* `metrics.tsv`: concat lane/block/queue/CPU and full wall/RSS metrics.
* `cmp-proof.txt`: external comparisons.
* `selftest/stderr.txt`: streaming-vs-in-memory synthetic equality.
