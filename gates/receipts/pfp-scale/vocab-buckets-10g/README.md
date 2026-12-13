# 10 GB vocab: destination buckets are exact and 3.6x faster

Date: 2026-12-13 UTC. Input: `packed-10g-l2-b1-t4-r1-GWrxev/in/corpus` (10,000,000,000 B).
The vocab stage was run directly against the same `raw` and column inputs that
the packed 10 GB build used (`pfp_parse vocab-buckets RAW COLS 42949672960`).

| vocab writer | wall | max RSS | vocab bytes | sha256 |
|---|---:|---:|---:|---|
| ordinary `vocab` (full build stage) | 373.686 s | n/a | 12,880,853,680 | same |
| destination buckets | **102.87 s** | 24,890,412 KiB | 12,880,853,680 | `1d3727513a3567527ea3909b52eb9850d9597cf1d5486395720999d7fb50336b` |

The output is byte-identical to the vocab in the full build's columns.
The direct A/B is not a quiet-system benchmark (the host is shared), but
the gap is structural: the bucket writer turns lexical destination writes
into storage-ordered runs and measured `request_bytes=5,627,345,352`,
`payload_spool=14,756,635,456`, `fragments=234,472,723` instead of scattering
them through a corpus-proportional destination.

This was already an exact opt-in path. The 10 GB result is the nonresident
measurement that was missing: it is now a candidate for automatic selection
at scale. It still needs the full-container pin and a small-corpus threshold
so 100 MB/1 GB are not regressed just to simplify the implementation.
