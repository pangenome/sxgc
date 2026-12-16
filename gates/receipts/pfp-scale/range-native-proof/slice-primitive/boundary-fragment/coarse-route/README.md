# Coarse Route + dynamic job-edge cuts (100 MB exact)

This is the first Route-tail attack on the boundary-fragment range-native
prototype.  It is a private lab change (`BOUNDARY_FAST_EDGES=1`), not a public
`xsa build` default and not a production integration claim.

## Mechanism

The old `PLAN_TARGET=10000` forced Route to refine all the way to 18,435 bands
(624 depth passes, 326,632,869 refined offsets, 12.5 s encode).  At the
production-like target 5,575,480, Route needs only 18 bands and root census is
0.21 s.

The lab now supports a coarse Route target plus **dynamic job-edge ranges**:

1. Route is built coarsely (`target=1,000,000` rows here: 146 bands, 13 depth
   passes, 32,788,983 refined offsets).
2. `choose_boundaries` selects the nearest whole-job edge for each target row
   instead of searching nearby jobs for a fresh BWT byte.  It does not expand
   any row stream for boundary planning (`edge_jobs=0`, `edge_rows=0`).
3. For each selected edge, the seam span of the preceding job is collected in
   parallel over up to 32 threads from route postings (`scan_job_last_span`):
   `pack`/compare of the 16-byte slot key first, exact `cmp_from` only on key
   ties.  This replaces the old full row-expansion scan.
4. The local Wires pass discovers fresh versus continued boundaries from the
   actual first/last BWT bytes of adjacent ranges.  Continued boundaries are
   exact open-run carries; `BOUNDARY_CARRY_CHECK` matches production fields for
   every boundary (`fresh`/`open` counts below).
5. The fragment protocol handles arbitrary range starts/ends, including cuts
   not on the m1 1024-run grid.  The private `xsa_finish_lab` writer is built
   with `XSA_LAB_SKIP_GROUP_GRID_CHECKS` only for this lab tee; public builds
   are unchanged.

## 100 MB exact results

All three points use `BOUNDARY_FAST_EDGES=1 BOUNDARY_LOCAL_WIRES=1
BOUNDARY_CONCAT_LANES=4`, grant/cap 1 GiB, Route workers 8, and the canonical
100 MB fixture (`/tmp/raw100`, 91,598,584-byte target
`ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`).  Every point
returned `rc=0`, `canonical_cmp=1`, and an external `cmp_rc=0` is recorded in
`cmp-proof.txt`.

| case | K | L | target | Route s | encode s | boundary s | Wires s | replay s | wall s | max RSS KiB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline occupancy | 16 | 16 | 10,000 | 13.819663 | 12.536157 | 0.242603 | 7.391844 | 11.843460 | 36.540050 | 14,599,044 |
| coarse fast edges | 16 | 16 | 1,000,000 | 3.199312 | 1.849564 | 0.182615 | 8.335120 | 13.957061 | 28.811637 | 16,112,668 |
| baseline occupancy | 64 | 32 | 10,000 | 14.148057 | 12.798168 | 0.870229 | 5.879207 | 8.309930 | 32.270809 | 28,091,804 |
| coarse fast edges | 64 | 32 | 1,000,000 | 3.261922 | 1.926244 | 0.346547 | 7.006449 | 8.498863 | 22.125474 | 31,072,224 |
| coarse fast edges | 4 | 4 | 1,000,000 | 3.437515 | 2.133727 | 0.219534 | 25.986943 | 47.193615 | 80.522410 | 4,973,852 |

* K=16 L=16 wall: 36.54 s -> 28.81 s (1.27x); Route encode 12.54 s -> 1.85 s (6.8x).
* K=64 L=32 wall: 32.27 s -> 22.13 s (1.46x); Route encode 12.80 s -> 1.93 s (6.6x).
* Exact open/fresh boundary accounting:
  * K=16: fresh=13, open=2, production fields match 13, open carry checks 2.
  * K=64: fresh=50, open=13, production fields match 50, open carry checks 13.
  * K=4: fresh=2, open=1, production fields match 2, open carry checks 1.
* The remaining 100 MB tail is now the range-lane scans, not Route: at
  K=64 L=32 Route is 3.26 s of 22.13 s and Wires+replay are 15.5 s.

The 500,000-row-target point was also exact at K=64 L=32 (24.29 s in the
preceding build); target=1,000,000 was retained because it gives lower Route
and boundary cost without losing job granularity for K=64.

## Commands

```
DEPS_ROOT=/tmp/xt/out/stages-euvb6ep2 \
  gates/prototypes/boundary-fragment/build.sh /tmp/route-sweep/boundary_lab_coarse

BOUNDARY_FAST_EDGES=1 BOUNDARY_LOCAL_WIRES=1 BOUNDARY_RANGE_LANES=32 \
BOUNDARY_CONCAT_LANES=4 /usr/bin/time -v \
  /tmp/route-sweep/boundary_lab_coarse integrate-full \
  /tmp/raw100 /tmp/range-summary-100m/columns \
  /mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/map \
  8 1073741824 1073741824 OUT 64 1000000 \
  /tmp/slice-work/xsa_finish_lab /tmp/xsaext-target/release/xsa \
  /tmp/alt-run-1-2/index
```

The runs were on a shared host; load average was recorded around each point
in `load.txt` (roughly 8-15 on 256 visible CPUs with the unrelated Tier-2 scratch
build running on one core).  These are
mechanism measurements, not quiet-host product headlines.

## Open limits

* Still private lab only; production `xsa build` integration is unchanged.
* At 10 GB the deep-refinement cost remains to be priced with a coarse target;
  the next scale check is a 1 GB coarse-target run, then a 10 GB Route target
  sweep.  The eventual production Route planner should make the band plan and
  final posting encode a single-pass/two-phase operation rather than repeated
  EF refinement.
* Context remains `XSA_M20_LOOKUPS=direct`; this receipt does not claim the
  context-law solution.
