# Row range summaries: remove the full-row carry prepass (2026-12-12)

**Verdict.** The ordered row producer now emits a bounded (23,048 B) exact
checkpoint for each range while it is already forwarding that range's rows.
A summary-only prepass materializes the same `GroupCarry` bytes as the
row-replay prepass.  At the 100 MB pin, four independent range writers were
started from those summary-derived carries and their assembled container is
byte-identical to the production pin.  This removes the extra full-row read
from the carry path; it does not change the row, writer, or container formats.

Branch: `range-summary-wip`, based on `main` (`4fec9229`).  No push or merge.
No fixture larger than 100,000,503 raw bytes was run, and no container was
built above 100 MB in this lane.

## Artifacts

| Path | Role |
|---|---|
| `xsa/runtime/bit6/range_summary.hpp` | Producer-side exact sweep/sample trackers and the bounded summary wire format. |
| `xsa/runtime/pfp/rows.cpp` | New `--band-summary-glob` / `--band-summary-histogram` options; `BandFold` feeds its existing row stream to the tracker.  Default pipe/router/shard output is unchanged. |
| `xsa/runtime/bit6/stream_finish.hpp` | `summary_prepass`, summary-to-`GroupCarry` conversion, and field-by-field carry comparison. |
| `xsa/runtime/bit6/xsa_finish.cpp` | `--summary-prepass MANIFEST SUMMARY... --carries-out DIR --histogram H [--check-against DIR]`. |
| `gates/prototypes/range-summary/test_range_summary.py` | End-to-end 100 MB-max gate: producer summaries, carry comparison, parallel writers, assembly, SHA-256 pin. |
| `gates/prototypes/range-summary/build.sh` | Builds the two production stage binaries used by the gate. |

## 1. Exact cross-range state inventory

The only state a range writer consumes is `GroupCarry`
(`stream_finish.hpp:78-112`).  `Blocks::restore` consumes the run-directory
subset at `stream_finish.hpp:228-235`; `finish_row_stream` consumes the sweep
and open-run subset at `:946-1020`.  The old producer of this state is
`carry_prepass` (`stream_finish.hpp:624-782`), which reads every row file
(`:712-770`) and saves the boundary state at `:676-709`.

| State | Consumer | Class | Why a bounded range summary is enough |
|---|---|---|---|
| `n`, `row_base`, `run_base`, `boundary_fresh` | Carry header/checks, `stream_finish.hpp:82-84,95` | **TRIVIAL** | Corpus extent is known from the histogram.  Row and run prefixes come from the ordered range manifest.  Current `--shards` cuts fresh runs on the 1024-run grid (`pfp/rows.cpp:334-364`). |
| `prev` (position of row `A-1`) | `RunScanner` validation, `stream_finish.hpp:1014-1019` | **TRIVIAL** | Last raw row's `p` in the previous range.  The summary stores first/last raw `p,h,b`. |
| Open run `open,c,len,h,t,top,interior` | Run scanner, `stream_finish.hpp:86-88,1017-1019` | **DERIVABLE-FROM-SUMMARY** for current fresh cuts; **NOT-YET-KNOWN** for a general continued cut | A fresh cut stores `open=false`, `len=h=t=0`, last run's code, and last run's `top/interior`.  A continued cut requires joining the previous range's trailing run to the next range's first run (including boundary lengths and min interior LCP).  The current producer refuses continued writer cuts, so that case is not claimed. |
| Sweep `first,m,p,p_sa_last,previous_interior,rr_len,rr_pos,rr_act` | `SweepImpl` restore, `stream_finish.hpp:1003-1012` | **DERIVABLE-FROM-SUMMARY** | The producer already sees runs in order, so `range_summary.hpp:122-157` applies the exact `SweepImpl::advance` transition and snapshots these fields.  The max-heap is **not** carried; `heapInit()` rebuilds it from `rr_len`.  `range_finish.hpp:32-104` independently shows a transition summary (`min_clamp`, `max_raise`, cold state, tails) is sufficient if this is kept out of the producer. |
| `idx_row` (closed run-directory rows) | `Blocks::restore`, `stream_finish.hpp:228-235` | **TRIVIAL** at a fresh boundary | Every run before the next fresh range opens is closed, so it equals the next range's `first_row`; the summary also carries the explicitly tracked value. |
| `occ,cum,lastSample,lastSampleOcc,sample_group` | m12/m13 state, `stream_finish.hpp:228-235` | **DERIVABLE-FROM-SUMMARY** | `range_summary.hpp:162-183` tracks `StreamRunIndex::observe` and sample ownership exactly.  `StreamRunIndex` is `stream_run_index.hpp:3-21`; sampling decisions are at `xsa_finish.cpp:3572-3576`.  The existing `range_finish.hpp::ScanSummary` shows terminal state can alternatively be reconstructed from per-code counts/bytes and last-256 run indices. |
| m13 `fixes` (owner row base, previous run, symbol, stride) | `Blocks::restore` and final `--assemble` repair, `stream_finish.hpp:103-106,228-230,257-262` | **DERIVABLE-FROM-SUMMARY**, but not from the old row-only `ScanSummary` | A fix is created when a run in a later range takes an m13 sample whose previous owner is another range (`stream_finish.hpp:660-671`).  There is at most one first such sample per symbol per range (<=256 entries), so the producer records just the new fixes; the summary prepass accumulates them in range order.  The existing `ScanSummary` recovers terminal sample state but **not this repair list**, which is why it is separately implemented here. |
| m1 payload/directory, m11 sampled tails, m12 entries | Local writer output | **TRIVIAL / local** | These are regenerated from the range's rows.  `run_base` and `idx_row` make their global numbering exact; no cross-range carry is needed. |
| chi/m5 **positions selected by the range** | `SweepImpl<WitnessBatch>` -> sparse fragment -> assembler union (`xsa_finish.cpp:2946-3004,3124-3138`) | **NOT-YET-KNOWN as a first-class producer summary field; not cross-range state** | Selection depends on the exact incoming sweep, which the producer now tracks, and output positions are regenerated deterministically by each seeded writer.  A bounded state summary must not contain them: they are O(chi), not O(1).  At the 100 MB pin the four actual fragments are 97,189,872 / 53,282,952 / 40,881,312 / 46,376,640 B (237,730,776 B total), versus 92,192 B for all four summaries.  Keeping chi in writer replay is exact and avoids duplicating this large stream. |

### What is *not* needed in the carry

`SweepImpl`'s heap arrays, `chi` counters, witness bitmaps/buckets, m1
`BitsOut`/payload buffers, the m11 sparse vector, m12 run-start vector, and the
m13 entry vectors are writer-local outputs/scratch, not predecessor state.
The assembler only needs the final writer's accumulated `fixes`; earlier
carries are checked against their groups and ignored for byte work
(`xsa_finish.cpp:6263-6283`).

## 2. Producer, summary, and assembler contract

### Wire format

`range_summary.hpp:84-117` defines one packed little-endian record,
`sizeof(Wire) = 23,048 B`:

| Bytes | Contents |
|---:|---|
| 0..207 | magic/version, corpus `n`, group index, first row/run, row/run counts, first/last raw `(p,h,b)`, first/last run `{code,len,h,t,top,interior}` |
| 208..4599 | exact post-range `SweepState` (4,392 B) |
| 4600..14847 | exact post-range `SampleState` (10,248 B) |
| 14848..14855 | number of new m13 fixes |
| 14856..23047 | up to 256 `{owner,run,symbol,stride}` fixes (8,192 B) |

The producer's histogram supplies the v10 byte->code map
(`range_summary.hpp:24-60`), so the sweep/sample arrays are already in the
writer's code space.  The first row's raw fields are retained for boundary
validation; the last row supplies `prev` and the boundary run fields.

### Who produces it

`pfp_rows --band-sinks K --band-summary-glob DIR/summary.%d
--band-summary-histogram HIST` constructs one `rangesummary::Tracker`
(`pfp/rows.cpp:599-604`).  `BandFold::run` already walks every row to form
runs and choose the grid-aligned cut.  At a cut it snapshots the old range,
then feeds the current row to the new one (`pfp/rows.cpp:349-380`); at EOF it
finishes the last range (`:647-650`).  No extra row file is opened, read, or
written.  Summary writes happen at range completion.

The tracker keeps the exact run transition and the global sample owner state
as rows pass.  Its per-range file is fsync-free scratch, not a new durable
prefix; production receipt/fsync policy remains a build-orchestration
integration step.

### What the O(ranges) prepass validates

`xsa_finish --summary-prepass` (`stream_finish.hpp:830-888`):

1. summary count matches the manifest range count and every summary's
   magic/version/size/fix count is valid (`Wire::load`);
2. corpus `n`, group index, fresh-boundary contract, first row and first run
   match the manifest and a contiguous row/run prefix;
3. summary row count equals manifest `rows`, and for every non-final range
   its run count reaches the next manifest `first_run`;
4. `sample.idx_row` reaches the range's end row;
5. the carry generated for the next boundary has exactly that next range's
   row/run base;
6. with `--check-against`, every generated carry is compared to the
   row-replay prepass **field by field**, including all 2,048 state words and
   every fix (`carry_difference`, `stream_finish.hpp:790-806`), and fails on
   the first different field.  The gate also uses `cmp` on the packed files.

### I/O as a function of rows `R` and ranges `K` (runs `U`)

| Operation | Per range | Whole split |
|---|---:|---:|
| Existing row output, written once by `pfp_rows` | `12R` B | `12N` B |
| **New summary write** | **23,048 B** | `23,048 K` B |
| Old row-replay prepass read (reference only in the gate) | `12R` B | `12N` B |
| **New summary prepass read** | **23,048 B** | **`23,048 K` B** |
| Each seeded writer's row read | `12R` B | `12N` B total across writers |
| Carry output per boundary | 16,552 B + 32 B per accumulated fix | O(K^2) worst case if K=O(256), still independent of R/U |

The summary is independent of `R` and `U`; it replaces a read proportional
to the row stream with a fixed few-KiB read per range.  In this gate the
old prepass read 1,200,006,048 B; the new one read **92,192 B**.  At 1.3e12
rows the same ratio is about 15.6 TB of row replay versus a few KiB per
range.  The writer row read is not eliminated: it is the actual encoding
input.  The *extra* prepass read is what disappears.

## 3. 100 MB proof

Input: `real-v10-map100-S4bZm0` raw, 100,000,503 B; 100,000,504 rows
(including sentinel); 38,647,521 runs; four ranges, histogram and private
columns from the existing `/tmp/rsbounded100` fixture.  Commands are embedded
in `test_range_summary.py`; the final run used:

```sh
python3 gates/prototypes/range-summary/test_range_summary.py \
  --pfp-rows /tmp/range-summary-build/pfp_rows \
  --xsa-finish /tmp/range-summary-build/xsa_finish \
  --raw /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw \
  --columns /tmp/rsbounded100/columns \
  --histogram /tmp/range-summary-100m/columns/histogram \
  --trailer /tmp/rg/m2/scratch/.xsa-pfp-09e4e778c8b3b753/trailer \
  --work-dir /tmp/range-summary-gate3 --shards 4 \
  --expected-sha ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c
```

The exact manifest is:

```json
{"rows":100000504,"runs":38647521,"groups":[
 {"first_row":0,"rows":25602544,"first_run":0,"fresh":true},
 {"first_row":25602544,"rows":24689390,"first_run":15234048,"fresh":true},
 {"first_row":50291934,"rows":25424276,"first_run":24027136,"fresh":true},
 {"first_row":75716210,"rows":24284294,"first_run":30906368,"fresh":true}]}
```

### Carry identity (not a hash-only check)

`--check-against` compared every field of the generated `GroupCarry` with
the production row-replay prepass.  All three boundaries passed, and `cmp`
confirmed identical packed files:

| Boundary | Row/run base | SHA-256 of carry bytes |
|---|---|---|
| 1 | 25,602,544 / 15,234,048 | `f59f2118409ccbb48db7dcc63b77ec37e5baa871d89c34a8d6db9d71b50613a2` |
| 2 | 50,291,934 / 24,027,136 | `20b61b4bbabbbe887b2bfe6c994a255f01fb0b4a7bd0fa04cee44ea4c7dbe4d2` |
| 3 | 75,716,210 / 30,906,368 | `092f74fae39237eb42338a59d951a2996ab172177cfbdaa9b087772a307680ec` |

The carries contain 0 / 163 / 326 accumulated cross-range fixes
respectively, exactly as in the row-replay prepass.  A negative control flips
`rr_len[0]` in a reference carry; the checker rejects it with
`field rr_len`, proving this is a state comparison, not a digest check.

### Parallel writers and the whole container

The four writers were launched concurrently.  Writer walls were
5.074 / 2.869 / 2.176 / 2.516 s (12.64 s serial sum).  The first three
writers' outgoing carry files are also byte-identical to the independent
summary prepass's next carries.  Assembly took 1.972 s and produced:

```
91,598,584 bytes
sha256 ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c
```

This is the exact 100 MB pin in `gates/receipts/pfp-scale/PINS.md`.  All
members (m1, m4, m5, m7, m10, m11, m12, m13, m15, m20) therefore match, not
just their hashes.  The last writer's 492-fix carry drives the same m13
repairs as the production assembly.  No handedness or protocol rule changed.

### The prepass cost that was removed

On this fixture, the production row-replay prepass costs about **4.8-5.5 s**
(final run: 5.465 s, of which 0.355 s read and 5.108 s run processing).
The summary prepass's internal wall was **0.000752 s**; Python process
startup/setup measured 0.0069 s end-to-end.  It read 92,192 B, versus
1,200,006,048 B for the row-replay pass.

A separate control run emitted the same four row files without summary
tracking.  Every row file and the manifest were byte-identical; row SHA-256
for ranges 0..3 were
`9284be5a…159`, `d0f79e2b…b2`, `5548b291…dac`, `b32f1ecf…f67`.
The summary run took 30.56 s and the no-summary control 38.24 s on the
shared host (final integration run 31.16 s); this is not a controlled speed
measurement and no producer speedup is claimed.  `pfp_rows` still does the
same ordered emit work.

## 4. Remaining production integration and proof boundary

The two production stage binaries now have the required modes, and the
100 MB parallel-writer path is proved.  The **default `build_pfp.rs` graph is
not yet switched to it**; that is deliberate rather than a silent change to
resume behavior.  The exact remaining orchestration steps are:

1. In `band_product` (`xsa/src/build_pfp.rs:2132-2176`), pass the histogram
   and summary glob to `pfp_rows`, and add `summary.<k>` to the `shard-rows`
   receipt outputs.  On resume, validate/re-emit summaries if the row split is
   adopted from an older receipt.
2. After the row split, invoke one `xsa_finish --summary-prepass` to produce
   all `carry.<k>` before any writer starts.  Keep `--check-against` as a
   qualification mode, not a production row replay.
3. Replace the sequential carry dependency in `band_stages` /
   `band_product`'s `shards_in_flight=1 reason=carry_chain` loop
   (`build_pfp.rs:2216-2300,2302-2437`).  Once summaries exist, every writer
   can be spawned concurrently with its already-materialized carry-in.  The
   receipt's `carry_in` hash must then come from the summary-prepass artifact,
   not from a predecessor writer's just-finished `carry_out`.
4. Keep context/trailer folding independent.  It is already a separate
   ordered stage and is not part of the carry state.  Preserve each writer's
   sparse chi fragment; the assembler's global range-sort/dedupe remains the
   m5 authority.  Do not put the O(chi) fragments into the bounded summaries.
5. Gate the integrated `--shards` schedule against the same 100 MB pin
   before considering 1 GB/10 GB.  The 10 GB canonical input and any other
   corpus remain **unproven in this lane**; no >100 MB build was launched.

Additional boundaries:

* Continued-run (non-fresh) writer cuts are not exercised.  Supporting them
  needs the boundary-run stitch in the inventory above and the existing
  continued-group writer path, not just the fresh-cut carry.
* The producer currently tracks global sweep/sample state serially in the
  row forwarder.  This removes the extra row read but does not make row
  production itself parallel; it also means summary mode assumes the ordered
  `BandFold` stream.  The existing `--scanners` experiment remains a separate
  design with parallel scouts (`range_finish.hpp`).
* The summary prepass is O(ranges), but the carry files themselves contain
  cumulative fixes (at most 256 new fixes per range).  At very high range
  counts this is still range-dependent, not row-dependent.
* The old prepass was measured only on this 100 MB fixture; no 1 GB/10 GB
  timing or memory claim is made.  Producer wall times were taken on a shared
  host and are not a substitution-rate benchmark.
