# A session pipe for exact-span recall

[Wire contract](../../SERVING.md#session-phrase-retrieval-xsa-branches---session---serve---cross-doc) · [measured workload](session-retrieval-workload.md) · [pilot](session-retrieval-pilot.md)

Supply a fact to the prompt, not a logit gate that only confirms matches the
model already made. In the identifier tests retrieval was 20/20 vs 0/33
frozen. On paraphrased prose, exact phrase scoring was 3/12 vs BM25 7/12;
this pipe does not implement BM25, embeddings, span reads or relevance. It
returns the exact count and byte addresses for callers to read their own
450–900 B passages. No recency ranking. Up to eight small terms (95 measured
consumer phrases: 11–28 B, median 20, p90 23), 12 offsets each, in one STEP
with or without writes. The pilot fixture reproduces the length distribution,
not the private terms or their real hit multiplicities.

**Why position-window?** their proximity-bucket scorer needs unbiased cluster detection; lexicographic row order is uncorrelated with position and a capped 12 rows can all land in one suffix context

The buckets are 250–500 B. Quantiles of *all* matching starts, endpoints
included, sample the observed distribution deterministically, not necessarily
one hit per bucket and not a promise of a statistically unbiased estimator.
An entirely clustered term stays clustered; a long-range term exposes its
span. If uncapped, sorting buys nothing: return cheap row order.

**Engine.** One reverse BWT, with 5 byte values per six-symbol rope projection
(other bytes project to 0); the structural END is implicit. A byte append
inserts into every active projection at the old primary, the target rank
selects the new primary. A directory of row leaves stores one exclusive
forward end per reverse-SA row. Inserting the new end at that primary never
renumbers an old end; moving leaves changes row addresses, not text addresses.
At OPEN a single libsais pass on the reversed seed supplies both structures:
for reverse suffix start `u`, store `n-u` and use its preceding byte for the
BWT (skip the virtual END at `u=0`; the empty suffix is row zero). The seed
bytes and construction SA are then freed. Searching the phrase left-to-right
returns one interval; end minus phrase length is its absolute start. No
per-text-block searches (which lose `bc`
in `ab|cd`), LF walks, static-index rebuilds or indexes of future bytes.

Capped queries trade work for spatial coverage: for width W, full selection
costs O(W log W) sort time and O(W) scratch, bounded here by the 4 MiB
session ceiling. Limit zero needs only count. The 0.5 ms budget applies to
the measured grown-session content phrases, not a one-byte term covering a
whole session. A position range-selection index would need new maintenance
and measurement, not just a cheaper wire encoding.

**Dependency gate.** Fetched and read the pinned upstream license before
integration: [MIT text](../../xsa/runtime/session/third_party/ropebwt3/LICENSE.txt),
[exact revision, file hashes and scope](../../xsa/runtime/session/third_party/ropebwt3/PROVENANCE.md).
Only rope/rle sources/headers; reuse already banked Apache-2.0 libsais. No
network fetch in a product build. One process per stream bounds ownership and
backpressure, not host-wide admission. Publication is eager within the open
bounds; the open journal is not a write-ahead log. This is a prototype, not
a hard token SLA or a multi-tenant service.

## Qualification: bytes, not just a nonzero count

The [protocol client and oracle](../../xsa/tests/serve_session.py) never links
an index. It enumerates overlapping `find` hits; below the cap it compares
preceding bytes backwards to check the **ordered** row list, not merely set
membership. At the cap, 12 planted hits with descending preceding bytes must
come back in reverse text order. Above the cap, independent text-order ranks
check the wire rule at limits 0, 1, 2, 7 and 12. The clustered term has 16
starts from 3,900 to 4,170 (including the term, all in 281 B); the spread
term has 16 from 100 to 9,250. At limit 12 the expected zero-based ranks in
**each** sorted hit list are `0,1,2,4,5,6,8,9,10,12,13,15`. Repeated queries
must match exactly. [Actual lists, split/merge counts](session-protocol/raw/oracle.log).

* Every one of 8,176 unique 17 B windows in an 8,192 B binary seed kept its
  original start after +8,192 B and **56 row splits / 43 merges**. No test
  hook or reorganization-free snapshot substituted for growing the rope.
* `ab|cd`, all 256 byte values, overlapping matches, two isolated session
  processes, closed/stale sessions, initial and per-op caps, truncated and
  malformed frames, and named refusals. An invalid last op after a valid
  append leaves the close journal at the **original length** and emits no STEP
  reply. A replay after success cannot append twice. These are process/pipe
  tests, not power-failure recovery or fault injection into the allocator.
* The [workload gate](session-protocol/protocol_gate.py) opened the **exact
  pilot seed**, then transported 16,384 individual 4 B appends. It queried
  each new fact before the completing append and checked for its **new absolute
  start** after completion. Every observed prefix answer byte-scanned; all
  2,048 new starts first visible at T, p50/p99/max **0/0/0 tokens**, under
  the journaled bounds 8/32. Grown lengths 8…32: every one of 475 crossing
  starts at the base/tail seam and 475 at the next 4 B cut agreed with scan.
  [Fixture SHA](session-protocol/raw/fixture.log) · [freshness observations](session-protocol/raw/freshness.csv.gz).

## The actual protocol budget

**20 B + twelve actual starts: 0.0362 ms median / 0.0519 ms p99** through
`xsa branches --session --serve --cross-doc` at 2,565,536 B. Original pilot:
0.0326 / 0.0490 ms. Same-host private ASCII pilot, run just before the XSS1
measurement: 0.0332 / 0.0606 ms. The median difference to that control
(including position selection and client framing, **not** a pure codec timer)
is **3.0 µs**, or 0.6% of the 500 µs single-query budget. No claim of a p99
speedup: different protocols and repetition on a shared machine. A separate
first product build/run returned 0.0374 / 0.0519 ms. Warm positive synthetic
phrases, not a production latency guarantee.

| Phrase bytes, 12 offsets | XSS1 RTT µs p50 / p99 | Same-host private pipe µs p50 / p99 |
|---:|---:|---:|
| 8 | 28.95 / 53.62 | 26.25 / 39.98 |
| 16 | 34.36 / 57.12 | 31.46 / 44.23 |
| **20** | **36.16 / 51.90** | **33.16 / 60.62** |
| 28 | 40.80 / 68.84 | 37.65 / 51.41 |
| 32 | 43.02 / 62.61 | 39.78 / 51.65 |

256 individual RTTs per cell, full counts 16–17, sort the **whole** hit set
before choosing 12. Client (CPU 33) clocks request construction to complete
flushed reply from CPU 32; no seed, future-answer cache, output decoding or
truth scan in the single-query clock. All five medians pass 0.5 ms. For a
question, clock through decoding **all eight** answers. The 128 typical
questions (56–62 positions) took 0.139 / 0.218 ms in **one** STEP, vs 0.327 /
0.444 ms with eight synchronous STEPs. Saturated (8 × 32 B terms, exactly 96
positions) 0.213 / 0.310 ms batched, 0.392 / 0.508 ms sequential. No summed
component medians. Append-only 4 B round trip **including decode**: 0.059 /
0.106 ms, max 3.736 ms; not the pilot's in-process commit timer. Long-rung
histograms are neither implemented nor priced by this phrase-only protocol.

**Mixed write + question, one round trip.** In a further replay, after growing
and querying the same fixture, append one 4 B token followed by eight typical
phrase queries in each of 128 STEPs (+512 B total). Through client decode:
**0.138 / 0.177 ms**, max 0.226 ms. All 1,024 answers also checked by scan
against the new prefix. This run's query-only cells were faster (20 B single
0.022 / 0.029 ms); clocks and other host load were not controlled. Keep the
slower primary and its matched private-pipe control as the comparison, not
the minimum of runs. [Mixed samples](session-protocol/raw/mixed.csv.gz) ·
[all cells in that replay](session-protocol/raw/mixed-run.log).

[Protocol summary and maxima](session-protocol/raw/protocol.log) · [every
query and its positions](session-protocol/raw/queries.csv.gz) · [same-host
control](session-protocol/raw/comparison.log) · [control samples](session-protocol/raw/comparison.csv.gz)
· [first run](session-protocol/raw/first-protocol.log).

## Reproduce

From the worktree root, with a **new** scratch/output directory, an offline
Cargo cache, and a separately built pre-session `xsa` (tested at `1ba88782`):

```sh
export CARGO_TARGET_DIR="$(timeout 5 mktemp -d /tmp/xss1-build.XXXXXXXX)"
timeout 600 taskset -c 32-47 env BUILD_JOBS=8 cargo build --release --offline --locked -j 8 --manifest-path xsa/Cargo.toml
timeout 450 taskset -c 32-47 bash gates/concresca/session-protocol/run.sh \
  "$CARGO_TARGET_DIR/release/xsa" "$PRE_SESSION_XSA" "$NEW_OUTPUT_DIR"
```

The run rebuilds the pilot **only** as fixture source and a separate control;
all XSS1 timings, the append transport and the spatial order oracle speak to
the release binary. Fresh seed/open outside query timing; per-observation
median and nearest-rank p99, no outlier rejection. Independent sessions,
large hit multiplicities and publication/backpressure under operational load
remain release qualification, not claims from the single-client pipe.

## Static compatibility and product pins

[Whole-stream byte comparison](session-protocol/raw/compat.log) used a clean
`1ba88782fc6c` release build, not the candidate talking to itself. Ordinary
boundary-aware binary replies (441 B), cross-doc streams of old requests
mixed with masked/unmasked ladders (3,490 B), and the same stream with
`--docs-sample 4` trailers (7,653 B): byte-identical to baseline, including
frame lengths, IDs, binary prefixes, TABs and JSON. The session parser is
selected **before** opening any static container; no static frame tag changed.

The 100 MB real-v10-map100 pin was built in new scratch, **91,598,584 B**,
SHA-256 **`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`**
exact against [`PINS.md`](../receipts/pfp-scale/PINS.md) via `sha256sum --check`.
This is the independent build-product pin, **not** an input to a session.
`python3 xsa/tests/build_pfp.py "$XSA"`, `python3 xsa/tests/test_durable_piece.py`
and `python3 xsa/tests/build_agc.py "$XSA"` passed. No 1 GB / full Pile run.
[Build identity, pin argv and suite exits](session-protocol/raw/qualification.log)
· [license fetch and shipped text digest](session-protocol/raw/license.log).
