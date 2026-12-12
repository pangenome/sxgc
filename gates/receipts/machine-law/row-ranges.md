# Row stream step 2: independent whole-job ranges (2026-12-12)

**Verdict.** The 100 MB bounded job stream now splits into independent,
whole-job range processes whose row43 fragments concatenate, **in job order**,
to the exact stream.  The full SHA-256 is
`a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3` at three
worker counts (1, 2, 4) with distinct partitions, and again with 16 range jobs
on 4 workers.  Every independent range summary is checked against a sequential
reference for the same partition.  No production file, route, default, ladder,
`c100-*`, or typed-tape artifact was touched.  Nothing was pushed or merged.

Base: `4e67a302b7f7e76b276e5d0c238feb61c988526f` (`main`), branch
`rowranges-wip`, worktree `~/worktrees/sxgc-rowranges`.  The production job
fixture has **96 jobs / 95,434,516 descriptors / 100,000,503 real rows**; a
"1/4/16-job run" below means 1/4/16 *range jobs*, each made of whole production
jobs.  All runs used the 100,000,503-byte fixture only, CPUs 44-47, at most 4
concurrent workers, and explicit child PIDs (`subprocess`, no `pkill`/pattern
kills).

## Artifacts

| Path | Role |
|---|---|
| `gates/prototypes/row-ranges/row_ranges.cpp` | Step-1 exact former plus single-range and sequential-reference modes, bounded recovery of the preceding job's boundary state, row/run summaries, and per-fragment SHA-256. |
| `gates/prototypes/row-ranges/range_driver.py` | Whole-job partitioner, sequential-reference runner, bounded worker pool, summary comparator, run-prefix/carry-chain checker, streaming concatenator. |
| `gates/prototypes/row-ranges/test_row_ranges.py` | Nine tiny fixtures, independent workers=4 range runs and brute-force suffix oracle bytes. |
| `gates/prototypes/row-ranges/build.sh` | Builds `row_ranges`, test `job_dump`, optional `row43_oracle`, optional unmodified `pfp_rows`. |
| `gates/prototypes/row-ranges/test_row_stream.py` | Existing independent row/Python/production tiny checks, reused unchanged. |
| `gates/receipts/machine-law/row-ranges/w1`, `w2`, `w4`, `r16-w4` | Results, per-range reference and worker summaries, logs, and time/RSS for 1, 2, 4, and 16 range jobs. |
| `.../w4-vm1g`, `w4-vm768m`, `w4-vm640m` | Successful lower-RLIMIT_AS runs of the 4-way partition. |
| `.../w4-vm576m/failure.json` | The measured failing address-space ceiling. |
| `row-ranges-sources.sha256` | Source, binary, fixture, raw, and column identities. |

The 100 MB job fixture and columns are the existing Step-1b artifacts in
`/tmp/rsbounded100`.  The driver never creates or reads a full row spool.  The
reference passes emit summaries only; independent runs write their required
row43 fragments, the driver streams them through SHA-256, and then removes the
fragments.

## 1. The exact boundary state, from the code

### 1.1 State that really changes the next row's bytes

**Previous finite key: `previous_key` + `previous_item`.**  The reference keeps
the last finite key at `row_ranges.cpp:211-212`.  Every equality group computes
its first-row LCP as
`h0 = seam(previous_key ? &previous_item : nullptr, items[i])`, then replaces the
predecessor (`row_ranges.cpp:536-539`).  This is the only nontrivial state that
crosses a production job/range boundary for the **first row of the next
range**.  It is not the first/last output byte.

The production equivalent is `Span prev`: `expand` computes
`h0=seam(prev,key); prev=key` per group
(`xsa/runtime/rolling/finite_emit64.hpp:118`), and `emit_to` passes the previous
range's final span to the next range as `edges[j]`, then advances it to the
last sorted slot or the exact job's anchor
(`finite_emit64.hpp:237-242`).  For a non-exact job the last key is the last
finite-key group after sorting; for `job.exact` it is `job.anchor`
(`finite_emit64.hpp:114-118,237-238`).  This is why a range boundary must be a
whole-job boundary.  The planner never separates equal complete finite keys:
the disjoint route reports `identical_complete_finite_keys` at
`xsa/runtime/rolling/finite_route64.hpp:179-180`; refined jobs are contiguous
radix cells, and `hist[0].d==j.d` becomes the single-key `exact` path at
`finite_emit_refine.hpp:57-65`.

In this prototype a key is `{id,off}` and its bytes are the immutable
`vocab[vo[id]+off:key_len]` span.  Therefore carrying the pair carries the
complete `seam` input, including terminal/proper-prefix behavior; no raw suffix
scan or suffix-array rank is needed at the join.

**Row rank / sentinel.**  Only range 0 emits `row(n,0,end_predecessor)` (the
production sentinel at `finite_emit64.hpp:229`; reference `emit_sentinel`).
For jobs `[lo,hi)`, with `R(lo)=sum(job.rows)` over the preceding jobs:

```
row_base = lo == 0 ? 0 : 1 + R(lo)
rows     = (lo == 0 ? 1 : 0) + sum(job.rows for job in [lo,hi))
row_end  = row_base + rows
```

`job.rows` is the planner's exact row mass; `PlanJobs::build` checks
`sum(d)==owned && sum(rows)==n` (`finite_emit_refine.hpp:67`).  The job headers
make this an O(jobs) prefix calculation, not a row scan.  Every range asserts
its exact row census.  Range 0 alone owns the virtual empty row, so the global
row count is `1 + sum(job.rows) = n+1`.

**Previous row position, but only for the independent certificate.**
`previous_pos` is used by the direct per-row check
`h == LCP(previous_pos,p)` (`row_ranges.cpp:397-404`), and is then replaced by
`p` (`:413`).  Production's emitted `p` and `h` formulas do not use the previous
row position; `position(s)` is read from the static rank view
(`finite_emit64.hpp:88-89,107-109,121-123`).  It is nevertheless recovered
exactly as part of the carry because the 100 MB-capable reference should retain
its independent certification path.  The tiny range gates run with
certification on and verify this carry on every first range row.

### 1.2 State that is local to a group/job and is **not** a range carry

* Singleton `previous`/`have_local` is reset per group
  (`row_ranges.cpp:546-547`).  Continuation rows use the static adjacent
  `previous_lcp(rank)` and `h=aligned-off` (`:561-564`), exactly
  `finite_emit64.hpp:121-123`.
* Union/exact-window occurrence `previous`, the monotone cursor, and `Marks`
  are per call (`row_ranges.cpp:572-598`; production
  `finite_emit64.hpp:88-94,101-110`).  Their first row gets `h0`; later rows
  use `left + previous_lcp(s)` or `left + lce(previous,s)`.  Neither the
  successor cursor nor an RMQ query crosses a range.  The static `aligned`
  column and its RMQ are rebuilt from the same upper columns by each worker, so
  this is repeated immutable input, not a predecessor-state approximation.
* `group_serial` is only a trace/group-numbering counter
  (`row_ranges.cpp:530`); group counts are additive because equality classes do
  not cross job boundaries.  Per-range Statistics are reset at `:691-706` and
  compared/summed by the driver.
* `last_successor`/`have_successor` (`row_ranges.cpp:201-202`) is only for
  backstep diagnostics.  Every group updates it (`:552-555,587-594`), and every
  nonempty job has a group, so the previous job's tail is sufficient.  The
  previous-job metadata scan therefore reproduces this counter state exactly.
* `last_union_successor` is updated only by shared groups
  (`row_ranges.cpp:590-594`).  Its true predecessor could be many jobs back, so
  the range mode **normalizes it at every boundary**
  (`row_ranges.cpp:732-736`).  `union_successor_backsteps` and
  `cross_union_backsteps` are consequently range-local diagnostics.  They do
  not affect any row, are not summed to claim the old whole-stream diagnostic,
  and are compared exactly against the sequential reference.  This is a
  deliberate normalization, not a hidden carry.

### 1.3 Previous-byte/run state needed to join the row stream's run semantics

The next row's bytes do not depend on the previous byte: `b` is `key[off-1]`
for `off>0` and the saved `rr[at].pred` otherwise
(`row_ranges.cpp:558-559`; production uses `at_offset`/`before_successor`).
But runs, run numbering, and any downstream m1 writer do depend on it, so each
summary carries:

* `first_row`, `last_row` (`p,h,b`), `first_byte`, `last_byte`, `runs_local`;
* `first_run` and `last_run`, each with `rows`, `byte`, `head_position`,
  `tail_position`, `top_lcp`, and `interior_valid`/`interior_lcp`;
* `carry_in_key`, `carry_in_position`, `carry_out_key`,
  `carry_out_position`, with `carry_out_key == last_group_key` and
  `carry_out_position == last_row.p` checked.

`runs_local` counts the first local run even when it continues the preceding
range's run.  The driver computes the only future/global numbering after all
summaries exist.  For adjacent ranges `A,B`:

```
continued = A.last_byte == B.first_byte
global_runs = sum(runs_local) - number_of_continued_boundaries
B.first_run_global = A.first_run_global + A.runs_local - (continued ? 1 : 0)
```

The driver also emits a `row_carry_chain`: `next_row_base`, the exact next
`previous_key` and position, `next_run_base`, `boundary_fresh`, and, for a
continued boundary, the complete open row/run subset
`{byte,rows,head,tail,top,interior}`.  For a range made of one local run that
continues the previous byte, it merges the previous trailing run with the
whole current range: head/top come from the earlier run, tail comes from the
current one, lengths add, and interior is the minimum valid interior LCP.  A
multi-run range's last run starts inside itself and is already global.

This is not hypothetical coverage: the 16-range partition has **three
continued boundaries** (ranges 6→7, 12→13, 14→15), and the resulting
`global_runs` is `38,647,521 = sum(runs_local) - 3`.  The 1-, 2-, and 4-range
partitions happen to have only fresh boundaries.

### 1.4 Witness/dedupe/downstream state: exact boundary, and what is not claimed

There is no chi/m5 witness or dedupe state in the row-forming formulas.  The
full downstream writer state is much larger than a row emitter carry:
`rowfinish::GroupCarry` contains the row/run subset above **plus** the sweep
state (`first,m,p,p_sa_last,previous_interior,rr_len/rr_pos/rr_act`) and the
run-directory/sample state (`idx_row`, `occ`, `cum`, `lastSample`,
`lastSampleOcc`, `sample_group`, and m13 `fixes`) at
`xsa/runtime/bit6/stream_finish.hpp:77-105`.  `Blocks::restore` consumes it at
`:227-230`.

The production writer constructs that state with its own sequential
state-only `carry_prepass` over the band row files
(`stream_finish.hpp:560-704`), not from the finite-key seam.  This step does
**not** claim to replace that prepass or to make independent `xsa_finish`
writers.  Its `row_carry_chain` is the exact row/run subset, not the missing
sweep/sample arrays.  Likewise, `Router`/`BandFold` require group cuts on a run
opening and the 1024-run m1 grid (`xsa/runtime/pfp/rows.cpp:124-137,
284-298,336-353`); these whole-job **row-formation** ranges are not asserted to
be legal `finish_row_stream` groups.  They concatenate only as row43, which is
the gate here.  This is the remaining downstream blocker; no writer-level
parallel speed is claimed.

### 1.5 What is prefix-computable versus carried

| State | How a range gets it | Cost / bound |
|---|---|---|
| Row rank | Prefix sum of `job.rows` from the job-header index | O(jobs), no descriptor or row read |
| Global run index / `boundary_fresh` | Prefix over range summaries after workers finish | O(ranges), no second row pass |
| Previous finite key seam | Exact predecessor job metadata scan; carried as `carry_in_key` | one predecessor job's descriptors; last group is independent of earlier seam |
| Previous row position for certifier | Same predecessor scan's final `p`; carried as `carry_in_position` | no row bytes written by the scan |
| Successor high-water diagnostic | Same predecessor scan | every job updates it; exact |
| Union high-water diagnostic | Normalized at the range | range-local only; not row state |
| Adjacent LCP/RMQ data | Rebuilt from the immutable upper columns | static corpus-sized input, not predecessor state |
| First/last run LCP/length | Worker summary; driver chains continued runs | O(1) per range |
| Full `GroupCarry` sweep/sample/m13 state | **Not** reconstructed by this row emitter | use `stream_finish.hpp`'s sequential carry prepass; remaining downstream wall |

## 2. Bounded recovery of the next range's state

An independent range `[lo,hi)` needs the state after job `lo-1`, not after all
preceding jobs.  `recover_boundary` (`row_ranges.cpp:874-906`) reads just that
one preceding job, sorts its descriptor slice, and walks its groups in
metadata-only mode:

* no row43 bytes, row hashes, or per-row records are written;
* its first group uses a neutral `h0`, because no earlier seam is known
  (`row_ranges.cpp:532-537`);
* all group membership and occurrence order, hence the final finite key and
  final `p`, are independent of that unknown incoming `h0` (`:536-541,558-567,
  585-598`);
* the resulting `previous_item`/`previous_key`, final `previous_pos`, and
  successor high-water mark seed `begin_range`, which preserves them while
  resetting per-range accounting (`:709-739`).

The real range then reads only its own jobs.  Static corpus columns are the
same immutable inputs in every worker.  The predecessor scan and the real range
reuse one `items` vector, so descriptor residency is at most the larger of the
predecessor and own-job slices (plus normal growth), never their sum.  The
driver's `job_index` reads only O(jobs) headers for row/descriptor prefix sums.

This is exact but not free.  The 4-way run re-read 3,785,783 descriptors
(3.97% of the descriptor feed) and discarded 3,975,979 row computations in
predecessor scans.  The 16-way run re-read 18,484,150 descriptors (19.37%) and
discarded 19,373,927 row computations.  No row bytes were emitted by those
scans.  The summaries themselves are fixed-size records: worker summaries total
1,393 B (1 range), 5,617 B (4 ranges), and 22,329 B (16 ranges), with no per-row
array.  They are O(ranges), not O(rows); global run/row prefix information is
O(ranges) post-processing, also without a second row-writing pass.

## 3. Exact results

### Tiny

Final logs: `tiny-row-stream.log`, `tiny-bounded.log`, `tiny-ranges.log`.

* Existing Step-1b suite: all classes exact against the Python suffix oracle,
  independent `row43_oracle`, and unmodified production `pfp_rows`; forced
  `PFP_EQUALITY_SPLIT`/`job.exact` fixture included.
* Bounded job mode: all fixtures exact; 25,235 descriptors in 1,682 jobs.
* New range suite: 9 fixtures, 4 workers, independent sequential references.
  Each worker summary equals its reference except the two metadata-provenance
  fields; fragments concatenate to brute-force rows, including a 12-range
  forced exact-window partition and three ranges on the shared-representatives
  fixture.

### 100 MB, exact at worker counts 1, 2, 4 and range fanout 16

All rows below include the sentinel.  Every independent summary (including its
per-range SHA-256) equals the same-partition sequential reference; the driver
then checks contiguous row bases, carry keys/positions, local run state, sums,
and the concatenated digest.  Results are in the named receipt directories.

| Receipt | Workers / range jobs | Partition (production job indices) | Rows per range | Parallel wall | Max worker RSS |
|---|---:|---|---:|---:|---:|
| `w1` | 1 / 1 | `[0,96)` | 100,000,504 | 242.18 s | 551,740 KiB |
| `w2` | 2 / 2 | `[0,52)`, `[52,96)` | 50,283,952; 49,716,552 | 129.04 s | 551,736 KiB |
| `w4` | 4 / 4 | `[0,32)`, `[32,52)`, `[52,74)`, `[74,96)` | 25,520,560; 24,763,392; 25,431,716; 24,284,836 | 69.72 s | 551,740 KiB |
| `r16-w4` | 4 / 16 | `[0,16)`, `[16,22)`, `[22,28)`, `[28,32)`, `[32,36)`, `[36,42)`, `[42,47)`, `[47,52)`, `[52,57)`, `[57,63)`, `[63,68)`, `[68,74)`, `[74,79)`, `[79,86)`, `[86,92)`, `[92,96)` | 6,558,202; 6,160,857; 7,015,081; 5,786,420; 5,870,077; 7,391,639; 5,356,157; 6,145,519; 6,097,618; 6,814,729; 5,625,443; 6,893,926; 6,377,783; 6,267,752; 6,778,045; 4,861,256 | 89.80 s | 551,740 KiB |

`audit.log` rechecks every stored worker summary against its reference,
carry-key/position/run-base continuity, the run-carry chain, and all aggregate
counts without rerunning the fixture; all seven successful configurations and
the expected 576 MiB failure pass that audit.

For each of those four configurations:

* `sum(rows) = 100,000,504`;
* `sum(row_bytes) = 1,200,006,048`;
* concatenated SHA-256 is
  `a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3`;
* `global_runs = 38,647,521`;
* every range has `within_group_backsteps = within_union_backsteps = 0`;
* the exact job fixture, descriptors, raw, and columns match the hashes in
  `row-ranges-sources.sha256`.

The sequential references took 234.79 s (1 range), 235.19 s (2), 231.90 s (4),
and 292.56 s (16) on the shared host.  Parallel wall is reported for exactness
and scheduling visibility, not as a controlled speed claim.  The 16-range
configuration is slower than the 4-range one because its boundary recovery
re-reads more predecessor descriptors and starts more processes.

### RLIMIT_AS

The required runs above used 4 GiB per process.  The same 4-way partition also
passes with 1 GiB, 768 MiB, and **640 MiB** per process.  At 640 MiB the slowest
worker wall was 71.90 s and maximum RSS was 552,252 KiB; all four summaries and
the final digest remained exact.  A 576 MiB limit fails immediately with
`std::bad_alloc` before any range row (all four children, rc 134; see
`w4-vm576m/failure.json` and `worker-bad-alloc.log`).  This is an address-space
ceiling, not a row mismatch.  The implementation still holds dense static
columns, so this is not a claim of constant-memory row production.

## 4. Memory/IO ledger and the manifest contract

Per worker max RSS is about 552 MB, dominated by the existing dense reference
columns and one job slice.  At 4 workers the processes are independent
RLIMIT_AS domains; no full descriptor array or full row array is allocated.
The extra predecessor scan is bounded by one job plus the range's own jobs.

The production `jobs.bin` fixture is **763,482,320 bytes**: 95,434,516
8-byte descriptor records (763,476,128 B) plus 96 × 64-byte job headers and one
48-byte file header (6,192 B).  That is **7.6347847 bytes per output row**
(7.6347228 B/row for descriptor payload alone).  It is the Step-1 descriptor
contract, not a row43 manifest: there is no 12-byte-per-row record and no
per-row JSON.  The driver reads only the O(jobs) headers for prefixes and only
the descriptors belonging to its ranges (plus one predecessor per nonempty
boundary).

Required row fragments total exactly 1,200,006,048 bytes per run, which is the
output being verified, not an additional spool.  There is no second full-row
spool: `extra_row_spool_bytes = 0` in every `result.json`.  The sequential
references write no row files at all.  Summaries total O(ranges) bytes as
reported above.

## 5. Exact commands

The commands below are the canonical rerun form.  Each receipt's
`command.json` preserves the actual argument vector (the R16 receipt directory
was renamed from `r16-w16` to `r16-w4` after the run; the computation and
summaries are unchanged).  Build and tiny gates:

```sh
cd ~/worktrees/sxgc-rowranges
R=gates/prototypes/row-ranges
$R/build.sh /tmp/row-ranges-build
taskset -c 44-47 python3 $R/test_row_ranges.py \
  --row-ranges /tmp/row-ranges-build/row_ranges \
  --job-dump /tmp/row-ranges-build/job_dump
taskset -c 44-47 python3 gates/prototypes/row-stream/test_row_stream.py \
  --row-stream /tmp/row-ranges-build/row_ranges \
  --oracle /tmp/row-ranges-build/row43_oracle --tools /tmp/rs-final-build
taskset -c 44-47 python3 gates/prototypes/row-stream/test_bounded.py \
  --row-stream /tmp/row-ranges-build/row_ranges \
  --job-dump /tmp/row-ranges-build/job_dump --tools /tmp/rs-final-build
```

100 MB common arguments (the completed runs used the identical
`/tmp/row_ranges` binary, SHA-256
`398847d04ee5ab97b46529ea2b6b6044fb3cff1aa66e5376aa76ee7245c64c09`):

```sh
RAW=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/raw
COLS=/tmp/rsbounded100/columns
JOBS=/tmp/rsbounded100/jobs.bin
COMMON="--raw $RAW --columns $COLS --jobs $JOBS --row-ranges /tmp/row_ranges --cpus 44-47"
taskset -c 44-47 python3 gates/prototypes/row-ranges/range_driver.py $COMMON \
  --workers 1 --ranges 1 --work-dir /tmp/rowranges-100m-w1 \
  --receipt-dir gates/receipts/machine-law/row-ranges/w1 --vm-gib 4
taskset -c 44-47 python3 gates/prototypes/row-ranges/range_driver.py $COMMON \
  --workers 2 --ranges 2 --work-dir /tmp/rowranges-100m-w2 \
  --receipt-dir gates/receipts/machine-law/row-ranges/w2 --vm-gib 4
taskset -c 44-47 python3 gates/prototypes/row-ranges/range_driver.py $COMMON \
  --workers 4 --ranges 4 --work-dir /tmp/rowranges-100m-w4 \
  --receipt-dir gates/receipts/machine-law/row-ranges/w4 --vm-gib 4
taskset -c 44-47 python3 gates/prototypes/row-ranges/range_driver.py $COMMON \
  --workers 4 --ranges 16 --work-dir /tmp/rowranges-100m-r16 \
  --receipt-dir gates/receipts/machine-law/row-ranges/r16-w4 --vm-gib 4
```

Lower-limit probes reuse the 4-way reference summaries (no row pass) and vary
only the independent worker address-space limit:

```sh
# 1 GiB (successful)
taskset -c 44-47 python3 gates/prototypes/row-ranges/range_driver.py $COMMON \
  --workers 4 --ranges 4 --work-dir /tmp/rowranges-100m-w4-vm1g \
  --receipt-dir gates/receipts/machine-law/row-ranges/w4-vm1g \
  --reference-from /tmp/rowranges-100m-w4/reference --vm-gib 1
# 768 MiB and 640 MiB (successful), then 576 MiB (expected bad_alloc)
for MB in 768 640 576; do
  taskset -c 44-47 python3 gates/prototypes/row-ranges/range_driver.py $COMMON \
    --workers 4 --ranges 4 --work-dir /tmp/rowranges-100m-w4-vm${MB}m \
    --receipt-dir gates/receipts/machine-law/row-ranges/w4-vm${MB}m \
    --reference-from /tmp/rowranges-100m-w4/reference \
    --vm-gib 1 --vm-mib $MB
done
```

## 6. Failure modes and remaining walls

1. **Predecessor row key wrong.** The first affected range's `carry_in_key`
   differs from the sequential reference and its first shared/singleton seam is
   wrong, so its fragment SHA and the concatenated digest fail.
2. **Predecessor position wrong but key right.** Production row bytes would
   still be right, but direct certification catches it on tiny fixtures where
   certification is on.  The summary's `carry_in_position` also differs.
3. **Treating a run as restarted at every range.** `runs_local` totals are too
   high by one per continued boundary, and the open-run length/head/interior
   do not chain.  The 16-range gate has three continued boundaries; the driver
   checks them and derives `global_runs=38,647,521`.
4. **A range scans the world.** Not in the driver contract: each independent
   range reads its own descriptors plus exactly one predecessor job.  Exceeding
   that is visible in `metadata_previous_job`/descriptor counts; the R16 19.37%
   descriptor re-read overhead is reported rather than hidden.
5. **Summary/manifest row spool.** No per-row summary exists.  Fixed JSON
   fields only; the job fixture remains the 8-byte descriptor feed at
   7.6347847 B/row, while fragments are the exact 12 B/row output.
6. **Address space below 640 MiB.** 576 MiB fails with `std::bad_alloc` before
   emission.  Lowering further requires mmap/streaming the dense static
   columns, not a larger RLIMIT_AS.
7. **Downstream finisher independence.** Not proved.  Row43 concatenation is
   exact, but a full `GroupCarry` still needs the `stream_finish.hpp` prepass,
   and writer groups must additionally obey run-opening/1024-run grid cuts.
   The summary's row/run subset is not a substitute for witness/sample state.

No production source changed, no corpus above 100,000,503 bytes was run, no
10 GB/100 GB build was attempted, and no push/merge was performed.
