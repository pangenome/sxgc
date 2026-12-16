# SXGC build parallelism workstream

**Status:** active. One workstream: make the one `xsa build` range-native path
Pile-ready in parallelism and memory. Non-SXGC DMs are disposition-only and do
not become implementation work.

## Baseline (main 53716152)

Exact 10 GB production range-native build (`production-10g/` receipt):

- wall 46:30.17, average 19.08 cores = 59.6% occupancy at L=32; max RSS
  166,720,056 KiB (~159 GiB).
- plan 230.996 s / 14.4 cores; Wires 1006.555 s / 21.6 cores (scan 784.091 s,
  Route build ~222 s); replay 1232.892 s / 19.6 cores; assembly 202.566 s /
  3.4 cores.
- 64 ranges, range wall 195.5-624.6 s (median 361.8 s), 64/64 exact sideband
  contexts, no row spool.
- 159 GiB is dominated by fixed 4 GiB/lane x 32 slots + Route overhead. It is
  not itself corpus-scaling; `Marks`, route/view scratch and assembly
  `AssemblyResult` vectors do grow with corpus and must be bounded.
- Assembly is not raw concatenation: 21.4 GB chi raw union (32.94 s generation
  + 3.58 s merge), single-thread m5 encoding over 2,676,925,006 entries,
  retained m1 payload/m11/m12/m13 vectors, and 7.78 GB final container write.
- At 1 GiB grant, bands whose descriptor count exceeds slots trigger
  single-threaded `Planner::build` refinement (19 min, one core, no finish);
  4 GiB grant fit all bands.

## Ordered milestones

1. **M1 - one Route build.** Remove repeated Route construction across plan,
   Wires, and replay; measure route_s and total wall; exact 100 MB/1 GB/10 GB.
2. **M2 - streaming parallel assembly.** Instrument assembly substages; remove
   corpus-sized anonymous vectors; parallel/fuse chi union + m5 bitstream;
   stream m1/m13 and avoid duplicate materialization; exact gates.
3. **M3 - collapse duplicate row work.** Reduce the two full ordering/row
   expansion passes (Wires + replay) to the mathematically necessary state;
   exact chi/context and no row spool; measure CPU/wall reduction.
4. **M4 - bounded capacity and lane memory.** No corpus-proportional anonymous
   RAM or uncounted scratch; replace global planner-refinement cliff with
   slice/job capacity or parallel refinement; fixed per-lane margins.
5. **M5 - clean occupancy series and 100 GB gate.** L=8/16/32/64 quiet series
   with occupancy, high-parallel fraction and serial-tail seconds; then 100 GB
   exact production gate.

## Acceptance invariant

Every milestone must preserve byte identity (pins in `PINS.md`), use fresh
scratch, record load/concurrency, keep one public `xsa build` surface, keep
compiled helpers only, and report fixed vs corpus-scaling memory. No milestone
is complete without tests, receipt, and a reviewed commit to main.
