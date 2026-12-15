# Internal boundary-fragment protocol (private lab format)

Status: design contract before implementation.  This is **not** a public
container format and is not wired into `xsa` or `build_pfp` defaults.  Public
v10 bytes and all canonical SHA pins remain unchanged.

## 1. Scope and forbidden shapes

The fragment protocol exists to let independent row-range workers emit the
canonical m1/m11/m12/m13 sections when a range starts or ends inside an m1
block, or inside a run, without a global ordered row stream.  It is also the
test vehicle for exact section comparison against the production writer.

Forbidden intermediate products:

* no `rows.*`, `sideband.*`, `*.transport`, or `*.runs` files;
* no row-permutation, rank-permutation, descriptor-order, or per-row sideband
  files;
* no whole-job slot arrays or row tiles retained for later ranges;
* no claim of independence based only on absence of files.

A fragment may contain, for its own ranges only:

* the compressed m1 **output payload** bitstreams for the runs it closed;
* the m11/m12/m13 directory entries for those runs;
* O(1) open-run and sample/carry state per range boundary.

Those are final-section bytes/directory records, not row or run spools.  A
fragment never contains a per-row record.

## 2. Range ownership and boundaries

Ranges are contiguous row intervals `[row_base, row_base+row_count)` covering
`[0,n)` exactly once.  They are chosen from Route/Band/Job order and `Load.rows`
only.  No global ordered row scan is used for ownership.

The 100 MB integration chooses nominal whole-job ranges, then moves each cut
to a nearby **fresh job edge** (the first byte of the next job differs from the
last byte of the previous job).  Only jobs at the O(K) candidate boundaries
are scanned to find those edges.  The resulting ranges are whole jobs,
start at fresh runs, and do not split ordinary key groups.  If no fresh edge
is found within a bounded local search, the planner must refuse or choose a
different cut; it must not silently scan the corpus.  Dense/exact successor
slices remain a separate primitive for the job-internal case.

For the synthetic oracle, ranges may instead split a run and/or an m1 block
arbitrarily; that is a fragment-protocol test, not the range planner.

## 3. Fragment record

All integers are little-endian u64 unless noted.  A fragment file is a header,
block records, sample arrays, and a checksum.  It is private and versioned.

Header:

```
magic[8] = "XSBFRG01"
version = 1
range_id, row_base, row_count
run_base            # global index of the first run this range closes
runs_closed         # runs closed (encoded) by this range
first_run_row       # global row where run_base starts (>= row_base when mid-run)
row_at_start        # sample/directory row before any open run is closed
start_open_flag, start_open_code, start_open_len, start_open_tail
start_open_start_row, start_open_h, start_open_top, start_open_interior
open_flag           # range ends inside a run
open_code, open_len, open_tail, open_start_row
open_h, open_top, open_interior
block_count, m11_count, m12_count, m13_count
code_run_counts[256]  # closed runs per code, for final m13 strides
header_bytes, payload_bytes, checksum64
```

`run_base` is the global index of the **first run closed** by the range.  If a
range starts inside a run, that open run is closed first and has this index;
`first_run_row` is its true start row, which may be before `row_base`.
`row_at_start` is the row coordinate before that open run.  If a range starts
at a fresh run, `open_flag=0`, `run_base` is the next run index, and
`first_run_row=row_at_start=row_base`.

For each canonical 1024-run block touched by closed runs, the fragment stores
one `BlockFrag`:

```
block_index          # floor(global_run / 1024)
first_run            # global index of the first run in this fragment segment
run_count            # runs in this segment
heads_nbits, lengths_nbits
heads_bytes, lengths_bytes  # unpadded, LSB-first BitsOut storage
```

The bitstreams are exactly the production `BitsOut.msb(M1Code.codes[c],
M1Code.lens[c])` and `BitsOut.gamma(len)` sequences for the runs in this
segment.  They are **not padded** in the fragment.  The assembler concatenates
segments by `(block_index, first_run)`, validates contiguous run coverage and
<=1024 runs, then calls the production `Blocks::encode_block`, which pads heads
and lengths independently and emits the canonical directory entry.  This is
the canonical block byte stream; fragment boundaries inside a block do not
create padding.

Directory entries are recorded when a run closes, in global run order:

```
M11Entry { run, tail_row }   when run % 2^sa_stride == 0
M12Entry { run, row }        when run % 1024 == 0, row = run's first row
M13Sample { run, cum, occ, code } when the production sample condition holds
```

`occ` and `cum` are the per-symbol run count and row count **before** this
run.  A sample is triggered exactly when `occ % 256 == 0` or
`run - lastSample[code] >= 1024`, matching `StreamRunIndex::observe`.
`lastSample`/`lastSampleOcc` are then updated before `occ` is incremented.
The assembler groups samples by code in global run order, sets
`dirStride[i] = occ[i+1] - occ[i]` (low 16 bits, as production does), and sets
the final stride from the total closed-run count for that code.

## 4. Carry/resume state and open runs

The boundary carry needed by a fragment encoder is the **compact m1/m12/m13
carry**, not the full chi-context carry:

* `run_base`, `idx_row`, `occ`, `cum`, `lastSample`, `lastSampleOcc`;
* `open`, `c`, `len`, `h`, `t`, `top`, `interior`, `start_row`;
* `prev` and `boundary_fresh` for the production cross-check.

`idx_row` is the row before the open run (its true first row), not the row at
the range boundary.  When the open run closes in the next range, the m12
sample row and m13 `cum` use `idx_row`/`len` from the carry, and the merged
run is encoded once with its full length.  A range that starts and ends inside
the same run emits no m1 block record; it only advances the open length.

The compact carry is 8,336 bytes in the implementation, linear in K.  The
full `rowfinish::GroupCarry` additionally holds sweep/chi transforms and the
cumulative m13 repair vector, which grows across ranges.  Those fields are
needed by the context writer, but the **global** fragment assembler does not
need them: it reconstructs final m13 strides from all samples and total
per-code run counts.  Integration therefore constructs the compact carry
from the production Wires state, then constructs
`rowfinish::carry_from_summary` in memory for every boundary and checks the
m12/m13/open fields above before discarding the larger object.  This keeps
the proof tied to production Wires algebra without serializing O(K^2) repair
history.

Fresh job-edge ranges have no open run.  Their compact carry is built after
local run indices are offset by the global run prefix and
`direct_apply_scan` advances the Wires state.  Resume uses the compact carry
plus fragment header validation; a fragment whose range ID, row/run bases,
block coverage, sample ordering, length, checksum, or trailing-byte shape
disagrees is refused.

## 5. Assembly

1. Validate all fragment headers, checksums, ranges, run bases, block indices,
   and sample ordering.
2. Concatenate block bitstreams in global run order, pad once at the canonical
   block end, and construct the canonical m1 payload/directory.
3. Rebuild m12's global run-start vector and m13's per-symbol
   `(run,cum,stride)` entries; use production `StreamRunIndex::write` for the
   final member bytes.
4. Rebuild m11's sparse tail samples and the constant m4/m7/m10 fields.
5. Compare m1/m11/m12/m13 (and m4/m7/m10 when present) against a reference
   writer, then against the canonical 100 MB container members.  m5/chi,
   m15/m20 and a full container SHA remain explicitly out of scope until the
   context/witness path is integrated.

## 6. Test obligations

* fixed run streams split between runs, inside a run, inside one m1 block,
  across several blocks, and one block across many ranges;
* bit-for-bit canonical m1 payload and directory plus m11/m12/m13 bytes;
* fresh and continued carries, including a run spanning >2 ranges;
* malformed/truncated/trailing/wrong-range/wrong-checksum fragments refused;
* no row/sideband/transport/runs spool, and no global ordered row stream in
  the integration planner;
* exact 100 MB m1/m11/m12/m13 (and m4/m7/m10) member comparison against the
  canonical container before any full-container/context claim.
