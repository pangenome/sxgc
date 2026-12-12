# Row stream, step 0 + step 1 (2026-12-12)

**Step 1b follow-up:** exact production-shaped LCP for all classes, the
precise group-boundary explanation of the successor backsteps, and fresh
100 MB production/oracle verification are in `row-stream-step1b.md`.

**Verdict.** The builder-independent byte-row oracle is green at tiny scale
and on the canonical 100,000,503-byte fixture.  A separate reference
row-former reproduces the complete production row43 stream, all semantic
row classes, byte-for-byte on eight tiny fixtures.  It writes no inverse.
The reference former is deliberately **not** a scale implementation and is
not wired into any route.  The exact wall for a 100 MB streaming former is
below.

Base: `98c68c9490cf64d910e7f3a492e073d1a29e8fc7` (`main`), branch
`rowstream-wip`.  No production source, default, bundle, route, or pin was
changed.  No 1 GB-or-larger corpus, no `c100-*` artifact, and no 100 GB
artifact was touched.  Fixture work used CPUs 44-47 only.  The 100 MB runs
were sequential, not timing controls.

## Artifacts and commands

| Path | Role |
|---|---|
| `gates/prototypes/row-stream/row43_oracle.cpp` | libdivsufsort + Kasai, with no PFP/builder code. Emits/digests the exact row43 wire. |
| `gates/prototypes/row-stream/row_stream.cpp` | Reference lift-ordered row former. Reads `parse.u64`, `phrases.ref`, `inverse`, `vocab`; writes only row43. |
| `gates/prototypes/row-stream/test_row_stream.py` | Python brute-force suffix oracle, independent column construction, optional production comparison. |
| `gates/prototypes/row-stream/gate_100m.py` | Streams both 100 MB producers into SHA-256; no row spool. Checks frozen corpus, column, and row digests. |
| `gates/prototypes/row-stream/build.sh` | Builds the two reference binaries; `BUILD_PRODUCTION=1` also builds unmodified `pfp_rows`. |
| `gates/receipts/machine-law/row-stream-tiny.log` | Tiny byte-identity log, including singleton and shared-key coverage. |
| `gates/receipts/machine-law/row-stream-100m/result.json` | 100 MB digests, column identities, counters, time/RSS. |
| `gates/receipts/machine-law/row-stream-sources.sha256` | Source and binary identities used for the receipts. |

```sh
R=gates/prototypes/row-stream
$R/build.sh /tmp/row-stream-build
python3 $R/test_row_stream.py --row-stream /tmp/row-stream-build/row_stream
# Optional independent oracle and production comparisons:
python3 $R/test_row_stream.py \
  --row-stream /tmp/row-stream-build/row_stream \
  --oracle /tmp/row-stream-build/row43_oracle \
  --tools /path/to/bundle              # pfp_rows

# Canonical 100 MB fixture.  Existing columns are the retained outputs of the
# builder, not a second implementation; their hashes are pinned in the gate.
python3 $R/gate_100m.py \
  --raw /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw \
  --columns /mnt/nvme2n1/erikg/ffin2-gates-wIA5bB/oracle \
  --oracle /tmp/row-stream-build/row43_oracle \
  --tools /path/to/bundle
```

The tiny test needs no XSA binary.  It constructs its own columns with the
independent PFP model in `xsa/tests/pfp_parse.py`, computes every expected
frame by Python suffix sorting, and compares bytes.  The C++ oracle and the
production `pfp_rows` are additional, independent cross-checks.

The canonical columns are the established 100 MB builder products.  Their
SHA-256s (`b4bcc90b…` parse, `0cf9e7a6…` refs, `afc938c0…` inverse,
`4c1799b5…` vocab) are the ones recorded in
`gates/receipts/pfp-scale/parallel-parse.md` and
`gates/receipts/pfp-scale/radix-naming.md`.  This is how the production stream
is obtained for the 100 MB oracle: run current `pfp_rows` over private copies
of those columns and hash its pipe; do not read a container and do not create
a row spool.

## Exact results

### Tiny, all classes

`row-stream-tiny.log` is the full log.  Every row file equals both the Python
brute-force suffix oracle and current production `pfp_rows`; the C++ oracle
is also exact.  Selected identities:

| fixture | bytes | rows | row43 SHA-256 | class coverage |
|---|---:|---:|---|---|
| `one` | 1 | 2 | `f9711b3dcf7150c52a72459dea4ff00b0dee7b289b6099e225cf81676281bec2` | singleton |
| `dense-a` | 129 | 130 | `63e5d1e3e4a7a470209262c5dbec123eaef592b3a958b50c25e9acc757b6c1f6` | repeated suffix/ties |
| `overlap` | 81 | 82 | `7d93c19f64be31a4fefc356d29ba800d7c1061f8ec98469437a1c0dd1238601b` | 27 singleton groups, **11 shared groups / 44 shared rows** |
| `random` | 8,192 | 8,193 | `21c51374865e3dfa01ef4e9be155005a96619959d6928ca7d033e7d81585d9ab` | singleton + variable keys |
| `shared-representatives` | 1,331 | 1,332 | `f61dbd9069a187c39c99e11d1cb96695bc49c0461201baf34307f1c42445e9d1` | **12 shared groups / 756 shared rows** |
| `dense-ties` | 3,919 | 3,920 | `2494291df5b496a330df51bf1e1e558b657dd9c81e195b1c20943b10d1941199` | long common-tail duplicates |

Aggregate: 12,855 singleton groups, 23 shared groups, 12,991 singleton rows,
800 shared rows, 4,143 successor backsteps (21 in the union-row
subsequence), and `inverse_writes=0`.

The reference former also counts backward jumps in the successor-rank sequence
seen while emitting rows.  It observed 4,143, including 21 when only
shared/union rows are considered, in fixtures with mixed keys.
This falsifies a single globally monotone successor-rank cursor for the union
LCP path; see "LCP mechanism" below.  It does not affect the singleton path.

### 100 MB, independent and production

`row-stream-100m/result.json`, `oracle.stdout`, and `pfp_rows.log` are the
receipt.  The production binary is the unmodified current
`xsa/runtime/pfp/rows.cpp`, SHA-256
`2acbb5b79f42894f5771b5634590f3bc27e1224e79c2da1acd4e7837b874f348`.

| Quantity | Value |
|---|---|
| raw bytes / SHA-256 | 100,000,503 / `3c965f581b46ba72abfd7fee7a0ce2efac5a61cd4dc5725e9253dcebcccc2383` |
| exact rows | 100,000,504 (including the virtual empty suffix) |
| row43 bytes hashed | 1,200,006,048; **no row file** |
| independent oracle SHA-256 | `a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3` |
| production `pfp_rows` SHA-256 | `a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3` |
| independent oracle wall / max RSS | 29.64 s / 1,272,520 KiB (first run 30.51 s / 1,271,840 KiB) |
| production wall / max RSS at 256 MiB grant | 66.20 s / 370,324 KiB (first run 60.38 s / 370,424 KiB) |
| production counters | 95,434,516 offsets counted/routed/ordered; 3,102,452 shared groups; 100,000,504 rows |

The oracle maximum RSS is the cost of a straightforward 100 MB SA/Kasai
reference.  It is an oracle, not a build-path memory proposal.  The
production row bytes match the earlier independent `pfp_rows` receipt in
`gates/receipts/pfp-scale/streaming-emit/results.log` as well, but the oracle
here is a fresh from-raw suffix-array computation, not that receipt's digest
copied forward.

## Ordering and row classes

The reference does the two-level ordering in `lift.cpp`:

* `View::compare` (`xsa/runtime/pfp/lift.cpp:72-85`) orders the complete
  finite phrase-offset key; continuation ranks are consulted only after the
  keys are equal.
* `View::expand` (`lift.cpp:86-112`) visits descriptors in final rank order.
  The prototype uses the same comparator and the same two occurrence cases.
  It does not scatter `++rank` into a destination array.

Production's `finiteemit` has three row-producing cases plus the sentinel:

| Case | Production evidence | Reference status |
|---|---|---|
| virtual empty row | `finite_emit64.hpp:229`: `row(n,0,v.end_predecessor())` | implemented, exact |
| one descriptor, any occurrence count | `finite_emit64.hpp:121-123` | implemented, exact |
| multiple descriptors, one finite key | `finite_emit64.hpp:83-94,124` | implemented as sorted-list head merge, exact on 23 groups / 800 rows |
| planner-proven exact class (`job.exact`) | `finite_emit_refine.hpp:47-66`; `finite_emit64.hpp:99-117`; `pfp/rows.cpp:553` enables `local_passes`, selecting `exact_windows` | not claimed as a separately planned path; the reference's generic equal-key merge is exact, but the 100 MB `Marks` window path is unimplemented |

The 100 MB production counters show why the last row must not be forgotten:
3,102,452 groups take the shared path.  A hand fixture with only singleton
keys cannot qualify union LCP/predecessor behavior.

## Eliminating the corpus-sized inverse write

`lift.cpp` already has the required visitation order.  Its two writes are:

```cpp
// lift.cpp:94, singleton
for (U r=...; r<...; ++r) out.set(rows[r].start+off,++rank);
// lift.cpp:105, shared, after a successor-rank head merge
out.set(row.start+t.at.off,++rank);
```

`rank` is the loop's output ordinal and the target is the text position.  A
final byte-level lift needs only the **rank-order stream**, so replace those
`out.set(target,rank)` calls with `out.row(target,h,b)` and never open the
`inverse` destination.  A byte-final mode must supply the byte analog of the
lift view: census derived from the raw extent plus `parse.u64`/`phrases.ref`,
byte/vocab token reads, and the existing upper `inverse` as input.  This is
the missing adapter, not an ordering problem.

For recursive levels the output really is an inverse in **text order**.  Keep
the existing destination-bucket shape: append `(local_target,rank)` to a
range bucket, drain each bucket in target order, and write its dense extent
(`lift_buckets.hpp:38-65`).  That is a bucketed text-order projection, not a
corpus-sized random scatter.  The final row-producing sink and the recursive
bucket sink therefore share the same ordered `expand` loop; only the sink
changes.

The reference's current implementation proves the semantics but not that
shape at scale: it materializes all distinct offset descriptors, reads the
existing upper inverse into a RAM rank-row array, and computes LCP directly.
It writes zero inverse bytes, but it is quadratic/large-memory scaffolding,
not the production adapter.

## LCP and predecessor: actual semantics and the streaming replacement

### What the calls mean

| Call | Semantics established by reading | Invariant or occurrence-varying? |
|---|---|---|
| `seam(prev_key,key)` (`finite_emit64.hpp:58-61,118`) | LCP of the previous and current **finite keys**, including terminal/proper-prefix rule. Used for the first row of a non-exact group. | group-invariant; hoist the key comparison |
| `previous_lcp(z)` (`raw_rank_view64.hpp:206`, built at `:329-342`) | aligned adjacent LCP between the upper suffixes at ranks `z-1,z`. | occurrence-varying by rank, but direct adjacent column value |
| `lce(a,b)` (`raw_rank_view64.hpp:225-229`) | minimum of `aligned` over `(min(a,b),max(a,b)]` using edge scans plus a block-min tree. | occurrence-varying; genuine range-min query |
| `at_offset(z,off,p)` (`raw_rank_view64.hpp:213`; `TypeTape::pred` at `:160-164`) | for `off>0`, byte `off-1` of this occurrence's word; for `off==0`, the previous text occurrence's last **owned** byte. | `off>0` is group-invariant; `off==0` varies by occurrence |
| `before_successor(s,left,p)` (`raw_rank_view64.hpp:214-218`) | goes from successor rank `s` to its text ordinal, steps to the preceding occurrence, and returns the byte `left` bytes before the successor's start. | occurrence-varying; also has the `left==stride` boundary case |
| `end_predecessor()` (`raw_rank_view64.hpp:219`) | last owned byte of the last text occurrence. | one-time sentinel metadata |
| `after_head(r)` (`raw_rank_view64.hpp:221-224`) | exclusive end of this first-token/head rank interval. | descriptor-group metadata |

The singleton formula at `finite_emit64.hpp:121-123` is
`h = previous_lcp(z)-off`; it is not a group-invariant value.  Both adjacent
ranks in the interval have the same word ID, so subtracting the common `off`
prefix is exact.  The shared formula at `finite_emit64.hpp:88-89` is
`h = left + previous_lcp(s)` for adjacent successor ranks and
`h = left + lce(previous,s)` otherwise.  That is an LCP of continuations,
not of the repeated key.  `exact_windows` has the same two formulas
(`finite_emit64.hpp:106-109`).

The predecessor path can be made payload-based.  For a descriptor occurrence
`r` with successor `s=psi(r)`, owned stride `w`, finite key length `w-off+8`,
and `left=w-off`:

```
position(s) = position(r) + w
p           = position(s) - left = position(r) + off
```

Thus the union path need not recover `position(r)` through `ordinal`, `ids`,
`starts`, and `offsets`.  The feed already has `r`; it can carry
`(s, p, predecessor)` and sort/merge by `s`.  The predecessor is the word
byte `off-1` when `off>0`, or the rank-row's saved previous-owned-byte when
`off==0`.  The reference implements exactly this direct form and matched
production's `before_successor` bytes on all shared fixtures.  At the
`left==w` alias, the predecessor is the byte before the preceding
occurrence's start, so a rank row must carry that edge byte too; silently
using "previous word's last byte" would be wrong.

### What may be hoisted, and what may not

Hoist per descriptor group: key bytes/length/terminal, `left`, `w`, `off`,
rank interval, and the `off>0` predecessor.  Carry per occurrence in rank
order: text start, `psi`, previous-owned-byte at occurrence start, and the
two fields needed to recover `before_successor` at the `left==w` boundary.

For LCP:

1. `seam` is per group and stays a direct key comparison.
2. Singleton continuation rows use `aligned[z]-off` in increasing `z`; they
   are suited to a forward cursor over the aligned column.
3. Shared and exact-window continuation rows use adjacent `aligned` or a
   range minimum.  The reference observed 4,143 successor backsteps, so a
   single global monotone aligned cursor is **not** proved and is false on
   these fixtures.  A correct replacement must either:
   * answer the range minima with a block/RMQ structure while everything else
     is streamed, or
   * split queries into successor-rank-local windows and merge/sort the
     answers back by output rank, with the extra sequential spool charged.
   The present prototype does neither; it uses exact direct suffix LCP only
   to certify the expected `h` values.  This is the main unimplemented
   mechanism, not a detail to hand-wave.
4. Range boundaries (step 2) must carry the final emitted key and previous
   successor rank as seam state; a fresh subrange cannot start LCP from zero.

The production aligned column is built in
`raw_rank_view64.hpp::finish_aligned` (`:329-352`).  That construction itself
writes `aligned[rank-1]` while walking psi chains in text order (`:333-342`).
It is an upper-rank column, not the final byte inverse.  A final design may
keep it as an explicit sequential side column, but must account for its
rank scatter and for union queries; it cannot claim that the final inverse
was the only corpus-sized random write.

## I/O and memory ledger for this step

* 100 MB independent oracle: reads 100,000,503 raw bytes; produces and hashes
  1,200,006,048 logical row bytes in memory/pipe chunks, writes no row file,
  and uses 1,272,520 KiB max RSS.  The SA and Kasai arrays are deliberate
  oracle cost.
* 100 MB production stream: reads the 253,741,692 bytes of retained
  parse/refs/inverse/vocab columns, streams 1,200,006,048 row bytes to the
  hash consumer, writes 110,389,328 posting bytes in its private scratch,
  and uses 370,324 KiB max RSS at a 256 MiB grant.  It writes no final row
  file.  The 1.2 GB figure is transient stream traffic, not disk output.
* Reference prototype: reads raw (only for its independent direct-LCP
  check), parse, inverse, refs and vocab.  It materializes all distinct
  descriptors and a rank-row array, so its bytes scale roughly with
  `owned` entries and are the reason it is tiny-only.  Its reported
  `inverse_writes=0` is exact: the only bulk output is the row43 stream.
* The inverse a final byte lift would avoid is the **byte-position** inverse,
  `8*100,000,503 = 800,004,024` bytes.  The 25,364,248-byte `inverse` in the
  100 MB columns is the upper parse inverse and remains an input until the
  upper levels are also streamed.

## Remaining wall / next step

1. Add a byte-final mode to the lift view (raw extent + parse/refs census,
   vocab/byte token reads) and a `RowSink` at the two ranked `expand` sites.
   Do not allocate the destination inverse in that mode.  Then require this
   100 MB row digest.
2. Replace the prototype's all-descriptor `std::sort` and RAM rank-row array
   with the existing radix range/bucket machinery.  `rr[r].pred`-style
   occurrence metadata must be carried through those buckets; random writes
   would just move the inverse problem.
3. Implement the shared/exact-window LCP mechanism above.  The 4,143
   successor backsteps (21 in the union-row subsequence) reject the simplest
   "one forward monotone cursor" design.  The next gate must report query
   counts and aligned bytes read, not only a digest.
4. Preserve predecessor payload through both the small-list merge and the
   `Marks` rank-set path.  The latter currently remembers only successor
   ranks (`finite_emit_rows.hpp:10-20`), which is why production re-derives
   position/predecessor from `ordinal`; that re-derivation must become an
   explicitly carried or separately projected payload.
5. Only after a 100 MB reference/streaming former is byte-exact should the
   planar `exact_windows` path, parallel range seams, and a production route
   be considered.  No such integration is in this change.
