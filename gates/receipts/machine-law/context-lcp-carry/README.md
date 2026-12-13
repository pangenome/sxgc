# Exact LCP-carry context lookup — census and bounded-bucket prototype

Date: 2026-12-12 UTC. Branch `ctx-lcp-sideband`.

## Result

Row LCPs can remove essentially all per-row random `text.at(p)` reads from
the m20 context build. On the canonical 100 MB input, **71.029 % of adjacent
row pairs already share 9 bytes**; a depth-8 feed plus its continuation needs
only **0.8049 B/row beyond the previous row's nine-byte prefix**, instead of
9.0000 B/row read directly.

The byte-counted construction is exact: canonical 100 MB `--shards 4
--range-summaries` with `XSA_M20_LOOKUPS=carry` produced

```
ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c
91,598,584 bytes
```

This mode is **opt-in measurement machinery, not the selected production
shape**. It buckets requests into 256 position ranges, answers them with one
storage-order `Prefix::visit_range` per bucket, then replays rows in rank
order. Its context phase is about 2× faster, but the bucket/create/replay
machinery was slower end-to-end in the original worker measurements; current
evidence does not justify changing the default. The intended production
follow-up is for `pfp_rows` to emit the 0.8049 B/row LCP-delta sideband
while it already has the suffix bytes, eliminating this extra bucket pass.

## Census

`ctx-census RAW DOCS_MAP ROWS...` (private measurement command in
`xsa/src/build_pfp/census.rs`) reads the same 12-byte row files as the
context worker and derives the exact need from row LCP and document cuts:

| quantity | result |
|---|---:|
| rows / adjacent pairs | 100,000,504 / 100,000,500 |
| row h mismatches vs true LCP capped at 9 | 0 |
| bad predecessor byte tags | 0 |
| pairs with true LCP >= 9 | 71,029,102 (71.029 %) |
| direct prefix bytes | 9.0000 B/row |
| bytes needed after LCP carry (depth 8 only) | 0.5164 B/row |
| bytes needed for depth-9 continuation, before doc clamp | 0.8061 B/row |
| bytes needed with document clamp | **0.8049 B/row** |

LCP histogram, excluding shard-first rows:

```
h=0: 208       h=1: 18,681     h=2: 337,896
h=3: 1,320,429 h=4: 2,922,950   h=5: 4,399,699
h=6: 5,628,292 h=7: 6,727,331   h=8: 7,615,912
h>=9: 71,029,102
```

There is one structural END row. 132,429 rows have `rem>8, avail<=8`;
document clamping elides only 115,663 bytes at this corpus size, so the
sideband arithmetic is dominated by LCP, not boundary trimming.
`census.txt` is the final machine-readable output.

### Projection from the measured per-row need

These are byte projections, not RAM/latency promises:

| corpus | LCP sideband (one copy) | write + read |
|---|---:|---:|
| 100 MB | 80.49 MB | 160.98 MB |
| 1 GB | 804.92 MB | 1.61 GB |
| 10 GB | 8.05 GB | 16.10 GB |
| Pile | 1,052.76 GB | 2,105.53 GB |

For comparison, direct prefix fetches are about 11.77 TB at Pile scale and
are random in rank order; the sideband is sequential. The numbers are why
the sideband belongs inside the already-running row producer rather than
in a separate corpus-wide bucket/replay pass.

## Prototype timing (canonical 100 MB, K=4, -j4, -m2G)

Direct context worker totals were 8.79 / 10.08 / 11.55 / 12.17 s. The
LCP-carry context totals were 4.11 / 4.77 / 5.35 / 5.76 s, with
answer bytes exactly matching the census `need9` total. This is the
intended underlying win.

The recorded whole-run wall was not stable enough to promote: the original
worker observed direct 46.01 s versus carry runs of 42.48 s and 60.95 s
on a heavily loaded shared host, and other build stages vary. The only safe
conclusion is that this particular bucket implementation does not have a
proven end-to-end win. See `carry-100m.log` for the final exact run.

## Mode and files

```
XSA_M20_LOOKUPS=carry xsa build --pfp ... --shards N --range-summaries ...
```

N must be greater than 1; `carry` is refused with the single pipe,
`--consumers`, or `--scanners`. Profile/bucket retain their old refusal
behavior. Default mode remains `direct`; shipping the default would require
the row-emitted sideband integration and the normal 1 GB/10 GB byte, RSS,
and wall gates.

Source additions:

- `xsa/src/build_pfp/census.rs`: exact row LCP/document need census;
- `xsa/src/build_pfp/m20.rs`: `Mode::Carry` and the storage-order bucket
  prototype;
- `xsa/src/build_pfp.rs`, `xsa/src/main.rs`: private dispatch and mode
  plumbing.

`carry-100m.log` is the canonical exact run; `census-shards.txt` preserves
the per-shard counts and `census.txt` the aggregate/projection.