# Row stream, step 1b-bounded: production range order, one job slice resident (2026-12-12)

**Verdict.** The reference no longer sorts the corpus's descriptor set.  It
consumes production's radix range order as a sequence of jobs and keeps only
one job's `(id,off)` slice (plus that group's occurrence rows) resident.  The
100 MB stream is exact: 100,000,504 rows / 1,200,006,048 row bytes hash to
`a22b816a…73a3`, the same independent-oracle/production digest as steps 1 and
1b.  The bounded run read 95,434,516 descriptors in 96 jobs; the largest
resident descriptor slice was 1,378,430 descriptors (22,054,880 bytes as
`Item{id,off}`) instead of 95,434,516 descriptors (1,526,952,256 bytes).

This is a prototype, not a production route.  Production files and defaults
are unchanged.  The 100 MB job fixture is in `/tmp` only, and the scalable
path must still generate the same jobs in-process; that remaining work is
named below.  No corpus above 100 MB was run, no 1 GB-or-larger artifact was
created, and no row file was written for the 100 MB comparison.

Base: `73bda871` on branch `rowstream2-wip`.  Fixture runs used CPUs 44-47
only.  The 100 MB runs were sequential, not timing controls.

## Artifacts and commands

| Path | Role |
|---|---|
| `gates/prototypes/row-stream/row_stream.cpp` | Exact former.  Default mode is unchanged; `ROW_STREAM_JOBS=jobs.bin` selects the bounded job-at-a-time mode. |
| `gates/prototypes/row-stream/job_dump.cpp` | Test-only deterministic dump of the production `Route`/`PlanJobs` plan and each job's descriptor slice.  Writes no rows and is not a production route. |
| `gates/prototypes/row-stream/test_bounded.py` | Tiny bounded gate: production plan, bounded reference, brute-force Python suffix oracle, optional `pfp_rows`. |
| `gates/prototypes/row-stream/gate_bounded_100m.py` | 100 MB gate; hashes the 1.2 GB stream through a pipe. |
| `gates/receipts/machine-law/row-stream-bounded-tiny.log` | Existing tiny suite after the change, including independent C++ oracle and production. |
| `gates/receipts/machine-law/row-stream-bounded-tiny-jobs.log` | Bounded suite, including forced `job.exact` / `PFP_EQUALITY_SPLIT` plan. |
| `gates/receipts/machine-law/row-stream-bounded-100m/` | 100 MB plan log, bounded log, time/RSS, digest, result JSON, and the failed 64 MiB VM attempt. |
| `gates/receipts/machine-law/row-stream-bounded-sources.sha256` | Source identities. |

```sh
R=gates/prototypes/row-stream
$R/build.sh /tmp/rs-build
python3 $R/test_row_stream.py \
  --row-stream /tmp/rs-build/row_stream \
  --oracle /tmp/step1b/build/row43_oracle --tools /tmp/rs-build
python3 $R/test_bounded.py \
  --row-stream /tmp/rs-build/row_stream \
  --job-dump /tmp/rs-build/job_dump --tools /tmp/rs-build
python3 $R/gate_bounded_100m.py \
  --raw /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw \
  --columns /mnt/nvme2n1/erikg/ffin2-gates-wIA5bB/oracle \
  --job-dump /tmp/rs-build/job_dump \
  --row-stream /tmp/rs-build/row_stream_bounded \
  --jobs /tmp/rsbounded100/jobs.bin \
  --cpus 44-47 --workers 2 \
  --receipt-dir gates/receipts/machine-law/row-stream-bounded-100m
```

`--jobs` reuses the `/tmp` fixture; omitting it makes the gate run
`job_dump` first.  The tiny logs above were produced with the final source.

## 1. Production's descriptor planner, precisely

### Ranges are finite-key radix intervals, not row ranges

`route64::Band` is `{lo,hi,load,depth,width,prefix_at}`
(`xsa/runtime/rolling/finite_route64.hpp:12`).  It names a radix prefix of
the finite-key space.  `lo/hi` bound the next code in the current 7-digit
word, `width` is the total digit depth, `depth` includes common digits below
the local word, `prefix_at` points at the immutable dictionary representative
of the shared prefix, and `load` is the exact descriptor count `d` and row
count `rows` (`:12`, `:103-107`).  A band is therefore a set of descriptors
`(head rank, offset)` whose finite keys fall in that interval, not a range of
output row ordinals.

The root census is over the 256 byte values plus END, in two 9-bit digits
(`DIGITS=257`, `ROOT_WIDTH=2`, `root_key`) at
`finite_route64.hpp:45-50,225-242`.  `heads` visits only the head rank of
each upper-rank interval and `offsets` enumerates that word's owned offsets
(`:66-70`), so each descriptor is counted once.  `add_prefix` closes ranges
when the accumulated `load` reaches the target; the target is descriptor
count `d` for the PFP disjoint handoff (`disjoint != nullptr`), not rows
(`:98-107`).  `build` places one packed EF posting stream per band and stripe
(`:225-300`), and `refine` splits only an over-target parent by the next
radix digit, keeping child ranges in digit order (`:156-223`).  Leaf order is
radix order, hence final finite-key order; a split never separates equal
complete keys (`identical_complete_finite_keys`, `:171-180`).

### Jobs and `PlanJobs`

`finiteemit::Job` adds the emit-time fields:
`{band,d,rows,anchor,depth,lo,hi,filter,exact}`
(`xsa/runtime/rolling/finite_emit_refine.hpp:5`).

* `band` indexes `Route::bands`; it is the only source of descriptors.
* `d` and `rows` are the exact descriptor/row mass used for coverage checks.
* `filter=false` means the whole band is the job.  `filter=true` means the
  job is a sub-cell of that band: `anchor` plus `depth` name the shared
  prefix and `[lo,hi]` are the accepted next codes (`:39-40,62-63`).
* `exact` is set only when refinement proves all descriptors in the job
  exhaust at the same common prefix (`hist[0].d==j.d`, `:57-60`).  Such a job
  has one finite key and is emitted by `exact_windows`, not by the ordinary
  sort (`finite_emit64.hpp:99-117`).
* `PlanJobs` stores `RESIDENT=16384` jobs in RAM and spills the tail as
  fixed-size records next to the posting scratch (`finite_emit_refine.hpp:9-25`).
  `use_bands()` is the zero-copy plan when every band fits `slots`: job `i`
  is `{band=i,d=band.load.d,rows=band.load.rows}` (`:19-22`).

`Planner::visit(job,cb)` (`:39-40`) decodes `ix.visit(job.band)` and yields
`(r,off,token,span)` for each descriptor in the job:

* `r` is the one-based **head rank** of the upper-rank interval (the phrase
  ID's first rank), `off` is the owned offset inside that phrase;
* `token` is the route's virtual page coordinate;
* `span` is `{p,len,terminal}` for the finite key at that descriptor
  (`Planner::span`, `:37`).

For a filtered child it first checks the shared prefix against `anchor` and
the code interval `[lo,hi]`, then counts `got` and requires `got==j.d`
(`:39-40`).  Thus the callback yields exactly the job's descriptors, in
posting order (stripe order, then rank order), and that order is **not** the
final order; it is the bounded input to `order`/`expand`.

`Planner::build(slots)` (`finite_emit_refine.hpp:47-67`) starts with one job
per band.  If every band has `d<=slots`, `use_bands()` is selected.  Otherwise
it decodes only a deficient band, builds a 257-way next-code histogram, and
either proves the exact class or pushes ordered child jobs back on a LIFO
stack.  Children are created in increasing code order and pushed in reverse,
so popping yields increasing code order.  Consecutive histogram cells may be
packed into one job while `d<=slots` (`:62-63`).  Coverage is checked as
`sum(d)==owned` and `sum(rows)==n` (`:67`).  The replay budget is charged per
decoded descriptor (`:41-46`).

### Where the range boundaries come from

`slots` is not a constant.  `rows.cpp:538-546` builds a preliminary
`RowsFloor`, fits the largest slot count under the grant, derives
`target=ceildiv(slots,2*t)`, and passes `Route::Disjoint{cap,slots}` to
`ix.build`.  `Emit::prepare` then recomputes the real floor from the actual
band/slice capacities and shrinks the arena until it fits
(`finite_emit64.hpp:198-213`).  For the canonical 100 MB fixture
`job_dump` reproduces that call (including the `witness_bytes` argument) and
gets `slots=2,955,186`; all 96 bands fit (`scans=0`, `jobs=96`,
`exact_jobs=0`), so this fixture takes `use_bands()`.  Its largest band has
1,377,087 descriptors, below `slots`.

### Ordering inside a job and across jobs

`Emit::order` (`finite_emit64.hpp:80-82`) loads exactly one job's `d`
descriptors into `Slot` records via `plan.visit`, then `sort_slots`
radix-sorts the 8-byte projection (`k1`) in four 16-bit passes and exact-sorts
equal-projection runs with `cmp(span(...))` (`:64-79`).  This is a total order
on the finite key.  `Emit::expand` walks that sorted slice, groups equal keys
(`:115-124`), and the job loop hands each range the previous range's last key
as `prev` (`emit_to`, `:228-236`).  `order_wave` extends tile cuts right so a
finite equality class is never cut (`:168-170`).  Across jobs the same seam
rule applies: a range starts from the prior range's final key, not from zero.

## 2. Contract for a range-row generator

The production-side contract is:

```
JobSource := header(corpus identity) {
              JobHeader{band,d,rows,anchor,depth,lo,hi,filter,exact},
              Descriptor[d] {head_rank:u32, off:u32}
            }*
```

* Job headers are in `PlanJobs` order.  Descriptor records are exactly the
  callback multiset of `Planner::visit(job,cb)`; the consumer sorts one job
  slice at a time with the exact finite-key comparator.  Requiring visit
  order would also be valid for a non-exact job because the consumer sorts
  it; `exact` jobs must bypass that sort and use their anchor/window path.
* The consumer supplies the corpus byte source and the existing upper
  columns (`parse.u64`, `phrases.ref`, `inverse`, `vocab`).  This prototype
  reads those files directly; it does not copy or re-derive the vocabulary.
  `head_rank` is translated to a phrase ID with a 4-byte rank→ID column built
  from `inverse`/`parse.u64`; `words[id].begin+1` is asserted to equal the
  head rank.  The raw/vocab/rank columns remain inputs.
* Job seams are implicit in the sequence: the consumer carries the previous
  job's final key and the previous row position.  A parallel emitter may
  replace that with the checkpoint seam already described by
  `pfp_rows`' `PFP_EMIT_CHECKPOINT` (`rows.cpp:45-53,637-644`), but it must
  carry the same state.

`job_dump.cpp` is the test-only producer of this contract.  It constructs
the same `rawview::View::from_parse`, `Route`, `Emit::prepare`, and
`PlanJobs` as `pfp_rows`, writes each job header, and streams `plan.visit`
records to `/tmp`.  It does not change production bytes or defaults.  The
fixture is 763,482,320 bytes at 100 MB, all descriptor records plus 6,192
bytes of headers.  It is **not** the final design: a 763 MB dump of all
descriptors would itself be an unbounded artifact.  The final path must keep
`PlanJobs` in process and feed the same contract directly, retaining only
`PlanJobs::RESIDENT` metadata plus one posting stream/slice.

## 3. Bounded reference implementation

`row_stream.cpp` now has a bounded mode:

* It loads the raw/vocab/upper columns once and builds the exact
  adjacent-LCP/RMQ and rank-row structures from step 1b.  `refs` and the
  parse/inverse vectors are released after the rank map is built.
* It reads one `JobDisk` and its `d` records, translates them to `Item`s,
  calls `std::sort` on that slice, and feeds the existing exact group/union/
  exact-window code.  The `items` vector is reused; its capacity is the
  largest job, not the corpus.
* `emit_items` is shared with the old materialized mode, so both modes use
  the same row formulas, per-group cursor/RMQ cross-check, and exact-window
  twin.  The previous key and previous row position are members and survive
  job boundaries.  An `exact` job is asserted to contain one finite key and
  uses the same window-equivalent path as step 1b.
* `ROW_STREAM_NO_CERTIFY=1` skips only the independent direct-text
  certification per row (and releases the raw vector after the LCP column is
  built).  It does not skip the production formulas, RMQ/cursor equivalence
  checks, or union-vs-exact-window byte comparison.  Tiny gates run with
  certification on; the 100 MB run used `formula_rows=0` and is certified by
  the final SHA-256 instead.  The exact-window twin nevertheless covered
  every shared group at 100 MB: 3,102,452 paths, 15,171,792 rows, 7,734,625
  passes.

The 100 MB run used the production plan with 96 unsplit bands.  Job slices
were at most 1,378,430 descriptors, so the resident `Item` slice is at most
22,054,880 bytes.  Descriptor records are streamed sequentially from the
fixture (8 bytes each); no descriptor array of corpus size exists in the
reference.

## 4. Exact results

### Tiny, including forced exact jobs

`row-stream-bounded-tiny.log` reruns the step-1b suite: every fixture equals
the Python brute-force suffix oracle, the independent `row43_oracle`, and
production `pfp_rows`, with all per-row/direct-LCP/trace checks.
`row-stream-bounded-tiny-jobs.log` additionally runs the bounded mode over
`job_dump` plans.  All fixtures are byte-identical.  Aggregate bounded
coverage: 25,235 descriptors in 1,682 jobs over the eight fixtures.

The forced `equality-window` fixture uses the production plan at a
2,987,000-byte grant: 55 jobs, 11,602 descriptors, `slots=387`,
`exact_jobs=12`, `scans=12`, `plan_exact=12`.  Bounded output is 11,785 rows
/ 141,420 bytes with SHA-256
`2571750cdac556f4507ce30cd678d833cd4a7c5554748838aa96d4f0e61dcc3d`, equal to
brute force and production.  This exercises `job.exact` and the window path
through the same bounded entry point; it is not a default-grant accident.

### 100 MB

`row-stream-bounded-100m/result.json`, logs, and times are the receipt.

| Quantity | Value |
|---|---:|
| raw bytes / SHA-256 | 100,000,503 / `3c965f58…c383` |
| jobs / exact jobs / planner scans | 96 / 0 / 0 |
| descriptors | 95,434,516 |
| max descriptors in one resident job slice | 1,378,430 |
| resident `Item` slice bound | 22,054,880 bytes |
| old all-descriptor `Item` materialization | 1,526,952,256 bytes |
| streamed descriptor fixture (8 B/record, `/tmp` only) | 763,476,128 bytes |
| rows | 100,000,504 |
| row43 bytes hashed, no row file | 1,200,006,048 |
| bounded SHA-256 | `a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3` |
| independent oracle SHA-256 (step 1b, fresh) | same |
| production `pfp_rows` SHA-256 (step 1b, fresh) | same |
| bounded wall / max RSS | 211.51 s / 549,312 KiB |
| `job_dump` wall / max RSS | 24.42 s / 220,696 KiB |
| step-1b independent oracle max RSS | 1,272,520 KiB |
| step-1b production max RSS at 256 MiB grant | 370,312 KiB |

Bounded counters reconcile exactly with production: 82,004,953 singleton
groups + 3,102,452 shared groups = 85,107,405 groups; 84,828,711 singleton
rows + 15,171,792 shared rows = 100,000,503 real rows, plus the sentinel.
All 42,093,789 successor backsteps are cross-group; zero are within a
production group/call.

## 5. Memory ledger and the 64 MiB limit

The descriptor sort wall is gone, but the prototype is **not** a
constant-memory row producer.  It is honest about the remaining linear
structures (100 MB values):

| Structure | Bytes at 100 MB | Scaling |
|---|---:|---|
| raw byte vector (released after LCP build in no-certify mode, but live at startup/LCP) | 100,000,503 | `n` |
| vocab bytes + offset copy (`vo`) | 138,465,988 + 21,515,744 | `vocab + 8k` |
| `phrases.ref` during census (released after `words` is built) | 64,547,208 | `24k` |
| parse + inverse during rank-map construction (released after) | 25,364,248 + 25,364,248 | `16m` |
| `words` (`p,stride,begin`) | 64,547,232 | `24k` |
| `rr` rank rows | 76,092,744 | `24m` |
| adjacent LCP column | 25,364,248 | `8m` |
| rank→id map | 12,682,124 | `4m` |
| resident job `Item` slice | <= 22,054,880 | `16 * max_job_d` |
| per-group occurrence/row vectors | largest shared group only | bounded by group mass, not descriptor count |

The 549,312 KiB peak is higher than production's 370,312 KiB because the
reference keeps simple dense RAM columns where production uses packed
scratch mappings and a wave arena; it is lower than the 1,272,520 KiB
independent SA/Kasai oracle because it no longer builds a suffix array or a
corpus-sized descriptor array.  The remaining structures are linear in
`n`, `m`, `k`, and vocab size.  Only the descriptor sort term changed from
`O(owned)` to `O(max_job_d)`; the total is not `O(1)`.

A forced 64 MiB `RLIMIT_AS` run is **not practical** for this prototype and
is recorded as a failure (`row-stream-bounded-100m/vm64.log`):
`std::bad_alloc` while loading the corpus columns, before any row is emitted.
The raw, vocab, rank-row, LCP, and word columns alone exceed 64 MiB.  This
is a remaining wall, not a pass.  A 64 MiB design must mmap/stream those
columns (or consume the production view) rather than copy them into dense
vectors.

## 6. What remains / concrete next step

1. **Remove the fixture.** Move the bounded loop into a range-row generator
   fed directly by `route64::Route` + `finiteemit::PlanJobs`.  The producer
   must keep the posting streams and at most one job's descriptor slice; the
   `/tmp` all-descriptor dump must not be part of the final path.
2. **Carry the per-occurrence payload.** `Marks` currently stores successor
   ranks only (`finite_emit_rows.hpp:10-20`).  The range emitter needs
   `(successor, p, predecessor)` (and the `left==stride` byte) so it does not
   re-derive them through the ordinal/vocab chain, as step 1b describes.
3. **Build the bounded stream into the parallel range emitter.** Use
   `emit_to`'s existing wave/tile shape (`finite_emit64.hpp:214-247`):
   `order` per job remains the descriptor bound; `order_wave` supplies
   slice-ordered cat and band sinks.  Replace the `Slot`/row pipe payload
   with the bounded row former, and carry `Span prev` plus the previous row
   position across range/band boundaries.  The `PFP_EMIT_CHECKPOINT` seam
   (`rows.cpp:45-53`) is the restart contract.
4. **Keep the exact gates.** The new emitter must reproduce this 100 MB
   digest, the tiny and forced exact-window fixtures, and the per-group
   cursor/RMQ and union/window equivalence checks.  A 256 MiB-grant run must
   report RSS against production's 370,312 KiB without relying on a fixture.

No production file was modified, no production default changed, no 1 GB+
run was performed, and nothing was merged.