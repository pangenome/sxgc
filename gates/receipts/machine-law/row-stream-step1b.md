# Row stream, step 1b: exact production-shaped LCP (2026-12-12)

**Verdict.** The row reference now computes LCP with the production formulas
and exact range minima for every row class: sentinel, singleton, shared/union
(small head merge and Marks-sized rank-sorted path), and the exact-window
path.  Every production-formula `h` and predecessor byte is also checked
against a direct suffix/text computation on every tiny row.  The 100 MB
production stream was regenerated from the canonical input with a freshly
built, unmodified `pfp_rows` and matched the freshly run independent
suffix-array oracle byte-for-byte.  No production source, route, default,
bundle, ladder, or other worktree was changed.  No corpus above 100 MB was
run and no 1 GB-or-larger artifact was touched.

Base: `19b8d8a7` on `rowstream-wip`.  Fixture work used CPUs 44-47 only; the
100 MB runs were sequential, not timing controls.

## Artifacts

| Path | Role |
|---|---|
| `gates/prototypes/row-stream/row_stream.cpp` | Reference former.  Adds the exact `aligned`/block-RMQ mechanism, per-group monotone cursor cross-check, exact-window twin, optional `(group,call,s)` trace, and direct per-row formula/predecessor checks. |
| `gates/prototypes/row-stream/test_row_stream.py` | Tiny gate.  Now parses every row's `p,h,b`, checks predecessor and LCP directly, audits the trace, and forces a production `PFP_EQUALITY_SPLIT` fixture. |
| `gates/receipts/machine-law/row-stream-step1b-tiny.log` | Complete tiny transcript, including `equality-window`. |
| `gates/receipts/machine-law/row-stream-exact-window/` | Production and reference logs, trace, and summary for the forced exact-window fixture. |
| `gates/receipts/machine-law/row-stream-100m-step1b/` | Fresh 100 MB independent oracle and production streams/digests, counters, and time/RSS. |
| `gates/receipts/machine-law/row-stream-sources.sha256` | Source and binary identities. |

```sh
R=gates/prototypes/row-stream
BUILD_PRODUCTION=1 $R/build.sh /tmp/step1b/build
python3 $R/test_row_stream.py \
  --row-stream /tmp/step1b/build/row_stream \
  --oracle /tmp/step1b/build/row43_oracle \
  --tools /tmp/step1b/build
python3 $R/gate_100m.py \
  --raw /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw \
  --columns /mnt/nvme2n1/erikg/ffin2-gates-wIA5bB/oracle \
  --oracle /tmp/step1b/build/row43_oracle \
  --tools /tmp/step1b/build --cpus 44-47 --workers 2 \
  --grant $((256<<20)) \
  --receipt-dir gates/receipts/machine-law/row-stream-100m-step1b
```

## 1. Production trace: what `emit(s)` actually sees

### `union_group` (`xsa/runtime/rolling/finite_emit64.hpp`)

* `previous` is initialized to **zero inside the call** at line 88; it is not
  inherited from the preceding union group or from `expand`'s `prev` span.
  `expand` calls `union_group` separately for each finite-key equality class
  (`:118-124`).  The first row uses `h0=seam(prev,key)`; only later rows use
  `previous`.
* The feeder (`:85-87`) walks each head interval in increasing rank `r` and
  appends `s=v.successor(r)`.  In the PFP view an equal-first-token rank
  interval is already successor ordered (`raw_rank_view64.hpp:274-276`), so
  each input list is sorted.  The `<=16` path (`:90-94`) emits a head merge of
  those sorted lists: each step picks the smallest remaining head, hence the
  emitted `s` sequence is strictly increasing.  The large path inserts the
  same `s` values into `Marks` and drains them; `Marks::drain`
  (`finite_emit_rows.hpp:18-20`) walks set bits with `countr_zero`, i.e. in
  strictly increasing one-based rank order.
* The production assertion `need(s>previous && ...)` at
  `finite_emit64.hpp:88` makes strict increase within the call a checked
  invariant, not an assumption.
* Within the call `previous` is exactly the previous emitted successor rank.
  For the next `s`, line 89 uses `previous_lcp(s)` when `s==previous+1` and
  otherwise `lce(previous,s)`, where `lce` is the inclusive/exclusive rank
  range minimum `(min,max]` over `aligned`
  (`raw_rank_view64.hpp:225-229`).  Both query endpoints move strictly
  forward; consecutive queries `(s0,s1]`, `(s1,s2]`, ... are adjacent and
  disjoint.  Therefore a per-call monotone cursor is exact.

### `exact_windows` (`finite_emit64.hpp:99-114`)

* Entry resets `previous=0` and computes `first_lcp=seam(prev,key)` once
  (`:101`).  `left=key.len-8`.  Windows are `[lo,hi)` with
  `hi=min(m+1,lo+slots)` (`:102`).  For each descriptor the binary search at
  `:103-105` skips successors below `lo` and marks ranks below `hi`; the
  smallest rank `>=hi` becomes `next`.  `marks.drain` emits the pass in
  increasing rank (`:106-109`), then `lo=next` (`:110`).  Thus the pass's
  ranks are increasing, every later-pass rank is greater than every earlier
  rank, and `previous` carries across passes.  `need(rank>previous)` (`:106`)
  checks the whole-call invariant.
* The first row of the whole call uses `h=first_lcp`.  Every later row uses
  the same `aligned=rank==previous+1?previous_lcp(rank):lce(previous,rank)`
  and `h=left+aligned` formulas (`:107-109`), including the first row of a
  later pass.  A per-call cursor is again exact because its two endpoints
  only move forward.

Planner selection is real: `hist[0].d==j.d` marks the job exact
(`finite_emit_refine.hpp:54-60`), and `rows.cpp:553` sets
`plan.local_passes=true`, which selects `exact_windows` at
`finite_emit64.hpp:116` and prints `PFP_EQUALITY_SPLIT` at `:113`.

### What the 4,143 / 21 backsteps were

They were an artifact of the reference's **global** instrumentation carrying
one `last_successor` across independent groups/calls.  They were not
backsteps inside a union or exact-window call.

The reference now resets a local predecessor per group and records
`(group,kind,call,seq,s,...)`.  For the original tiny fixtures:

| fixture | total successor backsteps | within-group | cross-group | union-only backsteps | within-union | cross-union |
|---|---:|---:|---:|---:|---:|---:|
| `overlap` | 15 | 0 | 15 | 10 | 0 | 10 |
| `random` | 4,058 | 0 | 4,058 | 0 | 0 | 0 |
| `shared-representatives` | 70 | 0 | 70 | 11 | 0 | 11 |
| all other original fixtures | 0 | 0 | 0 | 0 | 0 | 0 |
| **total** | **4,143** | **0** | **4,143** | **21** | **0** | **21** |

So every one of the 4,143 (and all 21 in the union-only subsequence) occurs
at a group boundary, where a fresh production call starts again at
`previous=0`.  The forced equality-window fixture shows the same shape at
larger scale: 1,079 total, 253 union-only, all cross-group, zero within either
class.  The tiny gate independently reparses the trace and rechecks this
classification; it does not rely on the counters alone.

A temporary instrumented copy of production `finite_emit64.hpp` (built under
`/tmp`; the checkout's production files stayed untouched) recorded
`PFP_TRACE_BEGIN kind=... call=... entry_previous=0`, one `PFP_TRACE ... s=...
previous=...` per emitted row, and `PFP_TRACE_END`.  Its receipts are in
`row-stream-production-trace/`.  It independently confirms:

* `overlap`: 11 union calls, 44 rows, every call strictly increasing, 10
  drops in the union-row subsequence, all at call boundaries;
* `equality-window`: 242 union calls plus 12 exact-window calls, 6,628 rows,
  every call strictly increasing, 253 drops in the combined shared-row
  subsequence, all at call boundaries.

Those 10 and 253 are exactly the reference's `union_successor_backsteps` for
the same fixtures.  The production trace is why the conclusion is not just a
property of the reference's instrumentation.

## 2. Exact LCP implementation

`row_stream.cpp` now has three separate mechanisms, all exact:

1. **Adjacent and range-min column.** `Lcp::build` constructs
   `adj[z]=previous_lcp(z+1)` for the upper rank order (adjacent raw suffix
   LCPs; `adj[0]=0`).  `previous_lcp(rank)=adj[rank-1]`.  `lce(a,b)` returns
   `min adj[min(a,b),max(a,b))`, exactly production's `(l,r]` range over
   `aligned` (`raw_rank_view64.hpp:206,225-229`).  A 64-entry block-minimum
   layer plus a sparse table over block minima answers complete blocks in
   O(1); at most 126 edge entries are scanned directly.  There is no
   approximation and no dependence on query order.
2. **Per-group monotone cursor.** The union path maintains a cursor over
   `adj` starting at the first emitted `s`; consecutive queries consume
   `adj[s_i,s_{i+1})`.  Strictly increasing `s` is asserted, and the cursor
   minimum is checked against the independent block-RMQ answer on every
   continuation row.  It is therefore a proved optimization, not a guessed
   assumption about global successor order.
3. **Exact-window twin.** The same occurrences are also replayed through
   rank windows `[lo,hi)`, with `lo` jumping to the next remaining successor
   and `first_lcp`/`previous` carried across passes.  Its row bytes must
   equal the union-path rows.  The reference uses a 64-rank window so the
   parity covers many passes; the production forced fixture uses its real
   `slots=387` and takes two passes.

Class formulas:

* First row of every group: `h=seam(previous_key,key)`, preserving the
  production key-seam and `first_lcp` behavior.  The previous key is carried
  across groups in lift order, so a range/group boundary does not restart it
  at zero.
* Singleton: first row `h0`; each later rank `z` in the head interval uses
  `h=previous_lcp(z)-off` directly, with the production `aligned>=off` check
  (`finite_emit64.hpp:121-123`).  No RMQ is substituted for this direct
  adjacent semantics.
* Union: entry `previous=0`; first row `h0`; later rows
  `h=left+previous_lcp(s)` for adjacent ranks and `h=left+lce(previous,s)`
  otherwise (`finite_emit64.hpp:88-89`).  Predecessor bytes remain the
  existing direct construction and are independently checked.
* Exact windows: entry `previous=0`, `first_lcp=seam(prev,key)`, first row
  `h=first_lcp`, later rows use the same adjacent/RMQ formulas, and
  `previous` survives pass boundaries (`finite_emit64.hpp:101-110`).

### Independent equivalence checks per row

After computing a row with the production formula, the reference compares it
with direct text truth:

```
h == LCP(previous emitted row position, p)
b == (p ? text[p-1] : 256)
```

This is deliberately stronger than comparing digests at the end: a wrong
RMQ, cursor, seam, or predecessor cannot cancel out elsewhere.  The tiny gate
also independently decodes all row43 fields and repeats the same `p,h,b`
check before comparing complete bytes with Python brute-force suffix sorting,
the C++ divsufsort oracle, and current production `pfp_rows`.

## 3. Coverage including `job.exact` / `PFP_EQUALITY_SPLIT`

The canonical 100 MB fixture does **not** use `exact_windows`: its fresh
production log has no `PFP_LOCAL_PLAN` and no `PFP_EQUALITY_SPLIT` line, so
the planner did not create an exact job.  It does use the large union path:
3,102,452 shared groups.

To avoid claiming an unexercised path, the tiny gate now includes an
11,784-byte fixture built from 512 copies of
`trigger || 3-byte ordinal || "common-tail!"`.  At a 2,987,000-byte grant the
planner emits:

```
PFP_LOCAL_PLAN bands=55 leaves=55 scans=12 equal_classes=12 realized_slots=387
PFP_EQUALITY_SPLIT band=33 descriptors=498 rows=512 slots=387 rank_passes=2 max_pass_rows=386
... 12 PFP_EQUALITY_SPLIT lines total ...
```

Production and the reference both emit 11,785 rows / 141,420 bytes with
SHA-256 `2571750c…c3d`; production stdout, reference bytes, and the Python
suffix oracle are equal.  The reference's exact-window twin runs for **all**
277 shared groups in the full tiny suite (7,428 rows, 794 window passes) and
must equal the union path row-for-row; hence the production exact fixture is
covered semantically rather than only by the generic merge.

## 4. Exact results

### Tiny

`row-stream-step1b-tiny.log` is the full transcript.  Every fixture passes
all four byte sources and the explicit per-row checks.  Aggregate over the
nine fixtures (including the forced equality-window fixture):

| counter | value |
|---|---:|
| fixture bytes | 25,575 |
| real rows checked by production formula vs direct text (`formula_rows`) | 25,575 |
| formula mismatches | 0 |
| RMQ queries | 14,452 |
| cursor/RMQ equivalence checks | 14,302 |
| singleton groups / rows | 17,997 / 18,147 |
| shared groups / rows | 277 / 7,428 |
| exact-window twin paths / rows / passes | 277 / 7,428 / 794 |
| successor backsteps | 5,222 |
| within-group / cross-group | 0 / 5,222 |
| union-only backsteps | 274 |
| within-union / cross-union | 0 / 274 |
| inverse writes | 0 |

The original-fixture subtotal (excluding `equality-window`) is exactly the
previous receipt's 4,143 / 21, all cross-group.  Selected row-stream
identities, including the new one:

| fixture | row43 SHA-256 |
|---|---|
| `one` | `f9711b3dcf7150c52a72459dea4ff00b0dee7b289b6099e225cf81676281bec2` |
| `overlap` | `7d93c19f64be31a4fefc356d29ba800d7c1061f8ec98469437a1c0dd1238601b` |
| `random` | `21c51374865e3dfa01ef4e9be155005a96619959d6928ca7d033e7d81585d9ab` |
| `shared-representatives` | `f61dbd9069a187c39c99e11d1cb96695bc49c0461201baf34307f1c42445e9d1` |
| `dense-ties` | `2494291df5b496a330df51bf1e1e558b657dd9c81e195b1c20943b10d1941199` |
| `equality-window` | `2571750cdac556f4507ce30cd678d833cd4a7c5554748838aa96d4f0e61dcc3d` |

### 100 MB, both sides regenerated

`row-stream-100m-step1b/result.json`, logs, and times are the receipt.  The
independent libdivsufsort+Kasai oracle was rerun from the raw bytes.  Production
was rebuilt from this worktree's unchanged `xsa/runtime/pfp/rows.cpp`
(SHA-256 `cff0825f…`) into `pfp_rows` SHA-256 `2acbb5b7…` and rerun over
private copies of the same canonical columns (column hashes unchanged).  The
match is between those two fresh streams, not a digest copied from the older
binary.

| Quantity | Fresh value |
|---|---|
| raw bytes / SHA-256 | 100,000,503 / `3c965f58…c383` |
| rows (including virtual empty suffix) | 100,000,504 |
| row43 bytes hashed, no row file | 1,200,006,048 |
| fresh independent oracle SHA-256 | `a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3` |
| fresh production SHA-256 | `a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3` |
| oracle wall / max RSS | 31.51 s / 1,272,520 KiB |
| production wall / max RSS at 256 MiB grant | 83.57 s / 370,312 KiB |
| production counters | 95,434,516 offsets counted/routed/ordered; 85,107,405 groups; 3,102,452 shared groups; 100,000,504 rows |
| production `PFP_EQUALITY_SPLIT` lines | 0 (path not used by this fixture) |

The historical digest is the same, but it was re-derived rather than reused as
evidence.  The production wall time is a sequential rerun on a busy host, not
a timing control.

## 5. Remaining unimplemented work and scale blocker

**Row-class LCP semantics:** none remain unimplemented in the reference.  The
100 MB production fixture uses sentinel, singleton, and large-union/`Marks`
rows; it does not use the planner-exact path.  The forced tiny fixture covers
`job.exact`/`exact_windows` through two real production rank passes and
through the reference's independent window twin.  The production source is
not wired to either mechanism.

**Scale bytes:** the reference is still an exactness harness, not a 100 MB
producer.  It has emitted **0 of the 1,200,006,048 row bytes at 100 MB**; the
100 MB digest above is production `pfp_rows` versus the independent SA/Kasai
oracle, not a claim that the reference scaled.  Semantically 0 of the
100,000,504 rows lack an implemented LCP rule; operationally the entire
1.2 GB stream remains to be produced by the future streaming former.

The blocker is unchanged in kind but now isolated from LCP:

* `row_stream.cpp` still materializes and `std::sort`s every distinct
  descriptor (95,434,516 at 100 MB) and a RAM rank-row array.  The next step
  must replace that with the existing radix range/bucket order and carry the
  per-occurrence predecessor/`left==stride` payload through the buckets.
* The fresh 100 MB production profile shows the same scale pressure:
  `order_s=35.95`, `gather_cpu_s=21.83`, `sort_cpu_s=36.06`,
  `key_cmp=474,663,760`, `text_cmp=91,544,892`, plus a 110,389,328-byte
  posting extent and 370,312 KiB max RSS at a 256 MiB grant.  These are
  sort/gather/order and RAM costs, not an inexact-LCP limitation.
* Once that streaming ordered stream exists, the proven per-group cursor can
  answer union/exact LCP in forward rank order with the block-RMQ retained as
  the exact fallback/check.  Parallel range splitting remains a later step.

No production file was modified and no parallel split was attempted.
