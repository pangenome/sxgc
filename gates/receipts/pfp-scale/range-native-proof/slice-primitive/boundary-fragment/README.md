# Boundary-fragment oracle and 100 MB section integration

Design contract: `DESIGN.md` (committed first).  Implementation:
`gates/prototypes/boundary-fragment/boundary_lab.cpp` (private lab only; it is
not added to the product source tree, build scripts, commands, or defaults).

## Status

* **PASS / committed prototype:** private fragment format, canonical m1
  block-segment merge, m11/m12/m13 reconstruction, fresh and open-run
  boundaries, open-run carry/resume state, and structural/framing corruption
  refusal.
* **PASS / 100 MB section integration:** K=4, 16, 64 ranges over the 100 MB
  fixture.  Every range starts at a fresh whole-job edge, but the first global
  run is deliberately off the canonical 1024-run grid (63 of 64 starts for
  K=64).  Fragment assembly reproduces canonical m1, m4, m7, m10, m11, m12,
  and m13 bytes exactly.  Per-range carry is a compact linear-size record;
  its m12/m13/open fields are checked against production
  `carry_from_summary` for every boundary.
* **INCOMPLETE:** process/parallel range execution and any scaling claim.
  The prototype uses one Route build and one process with sequential
  range-local scans.  The scans are independent by construction (a range only
  expands its own jobs and the planner's compact carry), but no multiprocess
  execution, per-range Route rebuild measurement, or parallel speedup is
  claimed.
* **INCOMPLETE:** m5/chi, m15/m20, final container assembly, and full
  container `cmp`/SHA identity.  The 71,201,856-byte section projection has
  seven members and is not the 91,598,584-byte public container.  Its SHA is
  not presented as the public container SHA.
* **INCOMPLETE:** job-internal mid-run ranges on the 100 MB fixture.  The
  production-attached planner uses fresh whole-job edges; arbitrary mid-run
  starts/continuations are proven by the synthetic oracle.  Integrating the
  slice machinery for ranges that cut inside a backend job remains separate
  work.

## Build

The private lab was compiled with C++20/OpenMP against the existing staged
XSA/RBPFWT dependencies.  `build.sh` records the command.  It is a lab link,
not a replacement `xsa` or `range_native` binary:

```
gates/prototypes/boundary-fragment/build.sh /tmp/slice-work/boundary_lab
```

The source includes the production `xsa_finish.cpp` and `range_native.cpp`
only to reuse their exact writer, planner, and Wires machinery.  The public
build does not reference `boundary_lab.cpp`.

## Synthetic oracle

`boundary_lab selftest` builds deterministic run streams and independently
writes a reference container with production `Blocks`/`StreamRunIndex`.  It
then splits those runs into fragments, rereads and validates every fragment,
assembles the sections, and requires whole-file identity with the reference
container (all seven emitted members).

Final result (`selftest/stderr.txt`):

```
BOUNDARY_SELFTEST_PASS cases=2 fragments=237 open_ranges=231
  zero_run_ranges=174 split_blocks=7 max_ranges_per_block=18
```

Coverage:

* between-run, inside-run, and exact EOF boundaries;
* runs split across multiple ranges, including a long run split into four
  ranges with middle ranges closing zero runs;
* blocks at and around 1024-run boundaries, seven blocks split across ranges,
  and one block present in 18 ranges;
* fresh and continued carry: open code, full length, tail, first row, `h`,
  `top`, `interior`, `idx_row`, `occ`, `cum`, `lastSample`, and
  `lastSampleOcc` are compared against an independent replay that invokes the
  production `StreamRunIndex`;
* m1 payload/directory and m11/m12/m13 bytes, for both in-memory and
  serialize/reread fragment paths;
* focused resume chain: one long run split into four ranges assembles to the
  same section container as the direct writer;
* refusal of bad magic, truncation, trailing bytes, checksum damage,
  discontinuous range IDs, block coverage gaps, missing m12 grid entries,
  code-run/m13 disagreement, wrong open-carry lengths, and wrong open-run
  indices.

ASan/UBSan (`selftest/asan-ubsan.stderr.txt`) passes the same corpus.
`selftest/cmp-proof.txt` records the section-container hashes and `cmp_rc=0`
for all three cases.

## 100 MB fixture

* raw: `/tmp/raw100`, 100,000,503 bytes,
  SHA-256 `3c965f581b46ba72abfd7fee7a0ce2efac5a61cd4dc5725e9253dcebcccc2383`;
* canonical public container: `/tmp/alt-run-1-2/index`, 91,598,584 bytes,
  SHA-256 `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`;
* canonical m1 count: 38,647,521 runs (the exact run grid was never used to
  choose ranges);
* columns/histogram: `/tmp/range-summary-100m/columns`;
* Route plan target: 10,000, producing 18,435 jobs and 100,000,503 emitted
  rows (plus the row-0 sentinel, 100,000,504 rows in the row address space).

For each K, `choose_boundaries` starts from row-count targets and searches
nearby whole-job edges.  It calls the production order/MODE=2 path only on
candidate jobs at the K-1 boundaries.  Wires are then scanned per range with
local run indices and composed through the production `direct_apply_scan`
algebra.  The compact carry at every boundary is cross-checked against
`rowfinish::carry_from_summary`; those carries seed a second independent
per-range expansion that writes fragments.  There is no `cmd_plan` per-job
ByteBits prepass, no global run grid input, and no global row file.

The boundary search is intentionally **not** a hidden global row scan:

| ranges | candidate edge jobs scanned | candidate rows scanned | boundary search wall |
|---:|---:|---:|---:|
| 4 | 6 | 55,051 | 0.052 s |
| 16 | 34 | 245,298 | 0.275 s |
| 64 | 158 | 1,004,591 | 1.077 s |

For K=64 this is 0.86% of jobs and 1.00% of rows.  The Wires and fragment
passes each expand every job once (18,435 jobs / 100,000,503 rows per pass);
those are range-local scans, not inputs to ownership.  They are scheduled
sequentially in this prototype, so their 70–91 s phases are not evidence of
parallel scaling.

### Results

`metrics.tsv` contains the machine-readable values.  Summary:

| K | non-grid range starts | split blocks | max ranges per split block | fragment bytes | Wires bytes | carry bytes | plan bytes |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 4 | 3 | 3 | 2 | 87,685,622 | 92,192 | 33,344 | 524 |
| 16 | 15 | 15 | 2 | 87,713,952 | 368,768 | 133,376 | 2,046 |
| 64 | 63 | 63 | 2 | 87,827,277 | 1,475,072 | 533,504 | 8,094 |

Additional accounting (same for all K):

* Route builds: **1**; Route construction wall: 13.5–14.2 s (reported, not
  amortized away).  There is no per-range Route rebuild in this implementation.
* In-memory job directory estimate: 1,327,320 bytes; no global range-plan or
  ByteBits file is written.  `plan_bytes` is only the `bands.json` manifest.
* Fragment bytes include final m1 payload bitstreams plus m11/m12/m13
  directory records and headers; they are not row/run spools.
* Wires bytes are `23,048` bytes per range in this build.  Compact carries
  are `8,336` bytes per range (33,344 / 133,376 / 533,504 bytes total), so
  carry state is linear in K rather than a cumulative repair-history spool.
  For every boundary, `carry_from_summary` independently matched the compact
  carry's `run_base`, `idx_row`, `occ`, `cum`, `lastSample`,
  `lastSampleOcc`, `prev`, open-run fields, and `boundary_fresh`
  (`BOUNDARY_CARRY_CHECK ... production_fields_match=1`).  The full
  GroupCarry's chi sweep transforms and cumulative m13 repair vector are not
  serialized; global m13 assembly recomputes final strides.
* RSS: 1,489,712–1,491,416 KiB.  Total sequential wall: 202.3–215.0 s,
  CPU: 282.8–297.1 s (`mode=sequential-range-scans scaling_claim=0`).
* Range starts are mostly off the m1 block grid: K=64 has 63 non-grid starts.
  63 canonical blocks are assembled from two range-owned segments each.

### Canonical byte comparisons

`cmp-proof.txt` records `cmp_rc=0` for m1, m4, m7, m10, m11, m12, and m13 on
all three K values, and for the whole section-projection files K=4 vs K=16
and K=4 vs K=64.  The K-invariant projection is:

```
bytes  = 71,201,856
sha256 = 03f576e0625222d9f94c1f11e5ae78df0b8d15981b7d3c78203399b94e29e3de
```

Canonical member SHA-256 values (`canonical-members.sha256`):

```
2e97605dd6a00b151091e45f39f092b28c26b59fb72c57373ade12d15ba4eecc  m1
0da64314dec135e73e86cba36a52479f4664f4b2b93ae87c9ff1834e9456298e  m4
37b01d647470df1b5770e277427021b37465ea2c6d75e08d17ef4dda517b49d3  m7
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  m10
cf383d1fe4b5d301e966fe4aeff89634a54cc47da3b313797d3ac75c5967981c  m11
9caf232e24a36ea74acffae93e6a2f728e492716eb284f8cb5237dda55e84397  m12
7e6c1bf1b8aa3bda6406f3be7df8b89a55c66843a4b0304699dea3a76b65e56c  m13
```

`forbidden-spool.txt` records the filename audit: no `rows.*`, `sideband.*`,
`*.transport`, or `*.runs`.  This is only a filename audit; the independence
argument above, not the absence of files, is the substantive claim.

## Remaining gaps

1. Integrate m5/chi and m15/m20 (or an exact witness/context path) and publish
   a full public container for `cmp` against the 91,598,584-byte canonical
   target.  Until then the full-container SHA remains **INCOMPLETE**.
2. Execute ranges in independent processes (or parallel lanes with independent
   Engines), measure any Route rebuild cost honestly, and only then make a
   scaling claim.  This prototype intentionally does not do so.
3. Use the slice primitive for job-internal range edges on the real fixture,
   including fresh/mid-run transitions, rather than only fresh whole jobs.
