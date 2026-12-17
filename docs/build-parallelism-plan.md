# SXGC build parallelism workstream

**Status:** M1-M5 merged; 100 GB exact gate complete (pin 312958d1..., 69,146,841,904 B). One workstream:
make the one `xsa build` range-native path Pile-ready in parallelism and memory.
Ordinary `xsa build RAW --docs-map MAP -T SCRATCH -o INDEX` now defaults to PFP
and the compiled boundary-fragment range-native executor, with no `--pfp` or
env gate; legacy controls remain explicit/fallback only. Architecture B
(tokenizer sidecar/token-space view) is merged separately. M5 (clean occupancy
series and the 100 GB gate) is next. Non-SXGC DMs route to the Emender liaison
worker.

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

1. **M1 - one Route build (DONE, commit `17517542`).** Long-lived compiled
   helper session reuses one Engine/View/Route across plan/Wires/replay; Rust
   keeps journal/adoption/refusal ownership. Also fixed latent `SidePump`
   thread/member construction race and added test timeouts. Exact 100 MB
   (`ee8d83b1...`) and 1 GB (`5aa10bac...`); 64/64 sideband contexts; no spool;
   same-host 100 MB wall 35.33 -> 29.21 s, 1 GB 400.93 -> 333.63 s; Route
   payload builds 3 -> 1; paired evidence in
   `gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/m1-one-route/`.
   Independent post-merge 10 GB exact confirmation passed: pin `5f133df3...`,
   7,780,454,408 B, `cmp_rc=0`, 64/64 sideband contexts, one Route build
   246.48 s, wall 41:57.56 vs baseline 46:30.17 (-272.61 s, -9.8%).
2. **M2 - streaming parallel assembly (DONE, commit `aede26ae`).** Instrumented
   assembly; streaming bounded m1 payload/directory; streaming/parallel
   m11/m12/m13 with no global sorts; parallel temp-free m5 with external/in-
   memory runs encoded directly into member; streamed m20/m15; slice-by-16 CRC
   combine; removed duplicate hash. Exact 100 MB, 1 GB and 10 GB assembly pin
   `5f133df3...`; 10 GB assembly 204.24 -> 90.17 s (-55.8%), RSS 14.50 -> 1.97
   GiB (-86.4%), write_bytes 48.0 -> 27.2 GiB; no corpus-sized anonymous
   vectors. Full 10 GB three-stage pipeline not rerun in M2; stage exact and
   full 100 MB/1 GB gates pass. Receipt in
   `gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/m2-stream-assembly/`.
3. **M3 - collapse duplicate row work and raise occupancy (DONE, merged
   `8fc3accb`).** Default route is now PFP range-native (commit `60af1709`,
   default-route receipt): 100 MB no-flag exact `ee8d83b1...` in 29.41 s (vs
   107.06 s legacy opt-out); 1 GB no-flag exact `5aa10bac...` in 355.59 s.
   M3 proves exact chi needs the carried sweep state plus the ordered per-run
   LCP/position stream (so a compact run/fragment replay is blocked) and
   removes the duplicate full job order/sort with a retained single-sort
   batch schedule; default geometry becomes up to 512 ranges with cost-aware
   packing.  Exact pins preserved at 100 MB (`ee8d83b1...`), 1 GB
   (`5aa10bac...`) and 10 GB (`5f133df3...`); 10 GB full wall 35:14.32 vs
   41:57.56 M1 (-16.0%; Wires+replay 2017 -> 1519.5 s, -24.7%), occupancy
   20.52/32 cores (64.1%), max RSS 165.7 GiB.  Receipt in
   `gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/m3-single-pass/`.
4. **M4 - bounded capacity and lane memory (DONE, merged `e7c36ae4`).** `SlotArena`
   uninitialized live-only slots; lazy/windowed `Marks` (k-way wide-tie heap,
   `min(m,slots)` exact window; 0 allocations on default 100 MB/1 GB/10 GB plan
   runs); explicit 8 MiB per-lane margin and `RowsFloor` Marks-window charge;
   `RANGE_NATIVE_LANE_BUDGET`/`CAPACITY`/`POOL` and `PFP_VIEW_SCRATCH` audit
   anonymous vs file-backed/working disk. Route target request ceiling 256 MiB
   with helper clamp to 3/4 preliminary slot capacity, so `Planner::build` is
   fit-only (`scans=0`) on default 100 MB/1 GB/10 GB plan geometry; bounded
   `REFINE_PASSES=2` refusal guard replaces the serial local-refinement tail.
   Oversized ranges scan on the parallel lane pool and replay through the
   parallel two-pass `run` stage (no control-thread serial fallback); cost hint
   `rows+d`. Exact pins: 100 MB `ee8d83b1...` (26.36 s, 2.86 GiB RSS vs M3
   16.2 GiB), 1 GB `5aa10bac...` (305.11 s, 13.56 GiB RSS vs 20.6 GiB),
   forced-oversize 100 MB exact; default-geometry 10 GB exact re-confirmed
   pin `5f133df3...` in 1:28:08 with 37.05 GiB RSS (vs M3 production 158 GiB),
   `target=16,385,089` clamp, `planner scans=0`, 393 retained/119 bounded
   two-pass ranges, 512/512 contexts `text_at_calls=0`, `cmp_rc=0`. Receipt in
   `gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/m4-capacity/`.
5. **M5 - clean occupancy series and 100 GB gate (merged `dfa5e80e`; 100 GB exact complete).** Clean L=8/16/32/64 series recorded; scaled default range geometry gives exact 10 GB default build in 1,268 s vs 5,288 s M4 default (4.17x) and exact 100 MB/1 GB pins. 100 GB exact gate completed: pin `312958d1...` / 69,146,841,904 B, external `cmp_rc=0`, wall 5:49:43, 512/512 contexts `text_at_calls=0`, 1 GiB/lane 64 lanes, 512/512 ranges non-retained, max RSS 255,066,504 KiB; receipt `m5-lane-series/100g/final/`.

## Acceptance invariant

Every milestone must preserve byte identity (pins in `PINS.md`), use fresh
scratch, record load/concurrency, keep one public `xsa build` surface, keep
compiled helpers only, and report fixed vs corpus-scaling memory. No milestone
is complete without tests, receipt, and a reviewed commit to main.
