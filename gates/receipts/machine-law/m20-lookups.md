# Item 1 — m20's rank-to-text lookups

## What is (and isn't) in the row loop

Line numbers in this paragraph are **before** the change, `main@9f817eb1`.
`xsa/runtime/bit6/xsa_finish.cpp:6484` dispatches `--from-rows`;
`stream_finish.hpp:911` pushes a frame into the native run scanner. Neither
line looks up a document or prefix. By default the separate Rust pipe stage
calls `context_position` at `xsa/src/build_pfp.rs:3282`. Fused C=1 calls the
Rust row hook from `stream_finish.hpp:936,944` (C>1 calls `ctx.encode` at
`:313`; range scanners use `range_finish.hpp:169`). They reach the same
`feed_batch` call at `build_pfp.rs:3131` via `:3137` or `:3144`. The actual
calls are **`build_pfp.rs:3084-3085`**, not `fused_finish`: the latter encodes
the trailer. `p` is the suffix position, not rank or predecessor position.

* Docs (`build_pfp.rs:3073-3077`): two *adjacent u32 directory entries*
  for 16 KiB of text, `partition_point` on `h=hi-lo` real starts. Zero
  comparisons for an empty interval, otherwise at most `ceil(log2 h)+1`
  (at most 15 comparisons even with a start per byte). **No next-boundary
  scan:** one `starts[doc+1]` read gives exact availability. The start and
  owner vectors are already materialized in process memory. Do not confuse
  this with a reader decoding a sampled m15 varint block.
* Prefix (`xsa/src/build_pfp/forward.rs:136-161`): END returns empty without
  looking up an owner. Otherwise read adjacent u64 owners of the bounding
  256-byte text page; bisect occurrence starts in `[lo, hi)` with initial
  `hi-lo=d+1` for an owner difference `d`. At most `ceil(log2(d+1)) <= 9`
  iterations, not a bisect of the entire tape. Then `tape[ord]`,
  `vocab_offset[id]`, `start[ord]` and up to nine vocab bytes (the stored
  eight-byte overlap covers the next occurrence). The product doesn't get
  these bytes from RAW. The private no-nav fixture is a different path.
* Two owners do **not** mean two physical pages: each adjacent pair normally
  shares a 4 KiB page, the prefix local-start interval spans at most two
  such pages, and nine payload bytes span one or two. Tape ID, vocab offset
  and payload can target unrelated pages. Doc probes can revisit the same
  starts page. Both directories are addressed by `p` in suffix-rank order.
  For `N=1,307,910,802,541` including END, `N-1` real lookup pairs is
  correct; **1.308T faults of either kind is not established**. The source
  audit ranks logical exposure, not measured I/O or wall dominance.

## Why bucket, rather than resize the directories or sort the rows?

Decimal sizes below. `D=210,607,728`; `M≈41.61B` occurrences is the scaled
100 GB head scenario, not a full-map observation.

**(a) Coarse direct address.** `ceil((N-1)/1MiB)=1,247,321`: at 4/8 B per
entry this is **4.99/9.98 MB**, not GB. At 64 KiB: **79.83/159.66 MB**.
A doc+ordinal pair is 12 B before alignment; a u32 cannot name 41.61B
occurrences. Such a table is easy to keep resident but supplies only the
*first* owner. A 1 MiB block averages 169 docs and 33,359 occurrences;
a 64 KiB block averages 10.6 and 2,085. Linear scans aren't inherently
short. Existing 16 KiB doc and 256 B type directories cost 319 MB and
40.87 GB and already bound their bisects. Even with all coarse owners in
cache, doc starts (~1.69 GB), occurrence starts (~333 GB), tape (~333 GB),
vocab offsets and payload (~1.54 TB **combined**, head scenario) still
need addressing. A direct resident copy of the forward *bytes* alone would
need 1.308 TB. A smaller owner array does not make these extents resident. Expressed as
4 KiB address spaces, the current doc directory/starts cover ~78k/411k
pages, the type directory ~9.98M, each of starts/tape ~81.27M, and vocab
~377M pages. These are distinct pages available to target, not miss counts.

**(b) Implemented** in `xsa/src/build_pfp/m20.rs`,
`XSA_M20_LOOKUPS=bucket`. Single pipe, no scanners/consumers/shards; an
unsupported product combination refuses rather than silently benchmarking a
different path. Unset or `direct` retains the original lookups. No native
writer or χ changes. Different experimental arms cannot reuse each other's
emit receipt. Temporary files are unnamed on the build's scratch filesystem.

1. Forward row frames unchanged to the writer. Append `p:u64` to its text
   bucket and its **one-byte bucket number** to a rank-ordered selector
   stream. `width=max(65536,ceil(N/256))`, so at most 256 streams. No full
   rank is needed: each text bucket receives its requests in rank order.
2. For each bucket read its positions forward, invert into the resident
   `slot[p-first]`. Every bucket of this permutation has a known exact size.
   Walk doc starts and occurrences **in text order**, and put each answer
   into the requested slot. `Prefix::visit_range` probes the owner directory
   once per nonempty range, then advances across starts, not per byte. It
   fetches one ID and lexical offset per occurrence fragment (at most
   `M + buckets - 1`), then copies the overlapping slices forward inside that
   type. **Still permuted by lexical ID at occurrence boundaries**; nav
   preparation is unchanged. This is not zero random I/O. Close the request
   file, then write its answers as a contiguous rank-ordered subsequence.
3. Read selectors in rank order and take the next 14-byte answer from the
   named buffered stream. `doc:u32`, two 4-bit lengths, nine bytes. Only
   the numeric lengths supplied to the depth-eight trie are capped at nine;
   the sort prefix is *not* truncated at the document boundary. END feeds an
   empty prefix with no lookup. Final m20/m15 serialization is unchanged.

For the Pile this is `8N=10.46 TB` requests, `N=1.31 TB` selectors,
`14N=18.31 TB` answers. **Additional live file payload ≤15N=19.62 TB**
(releases input buckets before writing their results), **46N=60.16 TB**
logical traffic, excluding existing pipeline files, FS rounding and cache
writeback. Not 60 TB of measured device traffic. The two in-memory scatters
are confined to one bucket; up to `22*ceil(N/256)` bytes plus 64 KiB stream
buffers: **112.42 GB** incremental working storage. At 100 MB: **25,567,618 B**
and **1,500,007,560 B** projected incremental workspace and file payload.
The gross spool traffic at Pile is ~14.69B sequential 4 KiB equivalents,
not `N` single-page seeks. A full-Pile bucket run will not fit the measured
scratch volume (only ~5.91 TB free at the 100 MB gate).
The driver checks this workspace against the m20 grant and `15N` against
free scratch. This is not a total RSS cap, `mlock`, or a reservation against
other processes. Streams are sequential *per extent*, with interleaved
64 KiB tails; the slot/answer arrays are random RAM, not sequential writes.

**(c) Sort then join.** A materialized rank-ordered `p` stream alone costs
`8N=10.46 TB`; once sorted by `p`, return order no longer implies rank. One
straightforward u64 `(p,rank)` worklist is `16N=20.93 TB` and packed
`(rank,answer)` is `22N=28.77 TB`. Writing and reading each once costs
`2*(8+16+22)N=120.33 TB`, before extra merge generations; some passes can
be piped. Sorting the payload or storing full Row43 frames is unnecessary
for (b). These are explicit record choices, not lower bounds for every join.

**When residency changes.** With the head density, approximately
`333+333+40.9+1540+2≈2249 GB` of addressed type+doc extents at full Pile.
At a 380 GiB grant those extents alone would cease to fit around **237 GB**
of corpus at that density, *earlier* with other live consumers. On the
100 MB fixture the corresponding doc, nav, tape and vocab extents total
only **192.48 MB**. Real hot
sets and FS caching need measurement. The coarse directories fit long past
that point. In contrast the bucket resolver requires one admitted range,
not full-corpus resident starts/tape; it still needs the large scratch and
can still miss in vocab. At 1 GB/s sustained effective spool transfer,
`46 B/row` is 46 ns/row, or 16.7 h at Pile, before CPU and remaining misses.
At 0.6 ms per random fault, avoiding ~1 fault per 13,000 rows would pay that
**I/O term only**. Neither number predicts the wall time of a full run.

## 100 MB qualification and measured costs

Fresh single-pipe builds on the actual `real-v10-map100-S4bZm0/inputs`
fixture, **100,000,503 real bytes + END**, 3,170,531 occurrences, 16,556
documents. Independent window counts from `seps.bin` deltas and P1 widths:
median/max bounding owner difference **2/16** for Docs, **8/254** for
Types; those give median upper bounds of two and four local comparisons
and maxima of five and eight *on this fixture*. No full-Pile lookup timings.

| release / arm | context `feed` (s) | ns/row | `emit` pipeline (s) | whole wall (s) |
|---|---:|---:|---:|---:|
| original `9f817eb1`, unset | 45.605 | 456.05 | 81.454 | 83.78 |
| `346ce185`, `direct` (unchanged algorithm) | 44.254 | 442.54 | 80.380 | 82.38 |
| same binary, `profile` (two rank-ordered lookup loops, one replay per packet) | 22.662 | 226.62 | 56.222 | 58.42 |
| same binary, `bucket` | 21.345 | 213.45 | 55.509 | 57.97 |

**Per lookup.** The ordinary `STREAM_CONTEXT_TIME feed` includes trie work;
its 442.54 ns/row is **not** a bisect latency. To split it without a clock
on every row, `profile` resolves document/clamp for a 32,768-frame packet,
resolves/copies the full prefix into the same packed answers as `bucket`,
then feeds the trie. `M20_LOOKUP_TIME` measured **13.24 ns/document lookup**
(1.323579 s including row decode and storing `(p,doc,avail)`), **134.29
ns/prefix lookup** (13.429496 s including copying/packing), **147.53 ns per
resolved pair**. Same probes and answers, different schedule from `direct`.
After: **zero** `Docs::at` or `Prefix::at` calls, **21.83 ns/equivalent pair**
(2.183219 s text-order resolve including answer scatter), not two separately
measurable after-lookups. Bucket `route` 1.226400 s, `join` 11.305425 s
(**includes resolve**, not additive), rank-stream `replay` 8.795950 s
(includes trie). `route+join` is 125.32 ns/row *before* replay. `feed` in
the bucket arm charges routing, the whole join and replay, not just lookup.

The **29.6% lower whole wall** versus the same-binary direct path is visible
here. A separate earlier fresh run of the identical bucket algorithm at
`47bc9707` also matched the pin (55.97 s wall, 53.768 s emit). But the
**in-memory profiling schedule with no result spool nearly tied** (58.42
vs 57.97 s); the win over direct is not evidence that disk buckets beat
batching on resident inputs. It does not remove per-row permuted accesses
in `profile`. No cache flush, device isolation or per-file fault attribution;
other host work continued on other CPUs. ~15.5k whole-command major faults
in every arm and zero swaps establish neither a cold nor a full-Pile result.
**No default change.** A scale-up needs room for `15N` extra live scratch,
the partial vocab permutation, full-pipeline RSS and physical transfer rates.

**Byte gate.** Every arm: 91,598,584 B, SHA-256
`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`
(`git grep -h -oE 'ee8d83b1[0-9a-f]{56}' -- gates/receipts/pfp-scale/PINS.md`),
whole-file `cmp` to the fresh original, and explicit byte comparisons of
m5, m15 and m20. m5: **13,679,143 B**, SHA-256
`48d4156c19ba66969b5b7524192315a72875b361fa7f6214a0dc4f0ee544128c`.
Additional gates: CLI suite (including reissue with switched lookup mode),
durable piece suite (5/5), synthetic forward-nav dense starts/giant span,
actual 100 MB forward oracle with zero RAW and all 100,000,504 positions.
`visit_range` was checked at non-page-aligned cuts against the original RAW
before the existing pointwise oracle. No larger fixture or live product.

**Reproduction.** All builds/tests pinned to CPUs 48–51, native and Cargo
jobs limited to four. From the lane worktree, build once and use a *fresh*
`-T`/`-o` for each arm:

```sh
export BUILD_JOBS=4
# Choose a private target directory on the scratch volume.
taskset -c 48-51 cargo build --release --offline --locked -j 4 --manifest-path xsa/Cargo.toml
# BIN = that release xsa. S = real-v10-map100-S4bZm0/inputs. A = fresh arm dir.
taskset -c 48-51 env XSA_M20_LOOKUPS=bucket /usr/bin/time -v "$BIN" build --pfp "$S/raw" \
  --docs-map "$S/map" -T "$A/tmp" -o "$A/index" -j 4 -m 1G -v
# Repeat with profile and direct using separate empty directories.
taskset -c 48-51 python3 xsa/tests/build_pfp.py "$BIN"
taskset -c 48-51 python3 xsa/tests/test_durable_piece.py
```

[Selected original timing fields, source and product digests, explicit member
comparisons, fixture geometry and test outputs](m20-100m.log). `-dirty` in
the final release identity is receipt work, not a bypass: source SHA-256
`dd53863c2aef77daca706eaf325c33584250f2204bb40d5378c54eac521748d1`;
no `--allow-stale-source`. An intermediate reissue after editing the profiler
was refused by the identity check before any stages ran; the final release
was rebuilt, then all final arms/tools rerun on that binary.
