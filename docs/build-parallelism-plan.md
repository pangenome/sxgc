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

## Post-M5 workstream (one-expansion, Route/View, disk)

6. **Astra stocktake + m11 memo (merged `6f1fb754`, `91d254c4`).** Seven-step ladder, exact chi bounded first-touch transducer theory, Route capacity scaling, disk/occupancy; m11 memo says GO optimized descriptor-grid prototype, NO-GO removing replay until proven.
7. **W1 exact first-touch chi transducer prototype (merged `cfcd46aa`).** 10,864 B summary; exhaustive oracle 2,551,197 cases, real SweepImpl 183,623 cases; 100 MB shadow 16/16 exact raw multiset; prepass 113.4M view ops/1.134 per row was not a lower bound. Receipt `chi-transducer-prototype/`.
8. **W3 chi-only writer + W2/W3 journal integration (merged `efa7e212`, `d104c32b`).** Private `--chi-only` removes group artifacts (54.65 GB at 100 GB); journal v4, append-only groups.ndjson, bounded parallel hashing, resume read-only, 40 refusal checks; 100 MB/1 GB exact. Receipts `chi-only-writer/`, `serial-tail-integrated/`.
9. **Lean formalization (merged `ccf16319`, plus W4 `RouteCapacity`).** `PfpGridAlgebra` (23 theorems), `ChiFirstTouch` (18), `RouteCapacity` (4): core Lean only, no Mathlib/sorry/new axioms, `#print axioms` evidence. Receipts `lean-formalization/`, `route-accounting/`.
10. **W5 context-tail v2 + row-echo suppression (merged `c7fb4fd9`).** `XSAFRGT2` tails carry partial m20/docs/text-len/doc-starts SHA; m15 encoded once at fold; journal v4 tail contract checked; 100 MB/1 GB exact; 100 GB projection -18.517 GB repeated m15. Receipt `context-tail-reduction/`.
11. **W6 optimized descriptor-grid/m11 prototype (merged `42a76c8f`).** Corrected W1 census symbol-domain and payload gaps; all 603,868 stride-64 (and strides 2^4..2^10) m11 tuples match production, 38,647,521 runs exact. Prepass view ops 115,245,071 baseline -> 100,510,958 no-cache -> 7,765,909 with slot-symbol cache (-93.3%); descriptor cache 92.7M reads zero mismatch; 100 MB exact `ee8d83b1...`. Receipt `descriptor-grid-prototype/`.
12. **W7 gated production one-expansion integration prototype (merged `3862fc6e`).** `XSA_BUILD_ONE_EXPANSION_PROTOTYPE=1` compile gate + `ONE_EXPANSION_PROTOTYPE=1` runtime gate; Phase A order-integrated grid shadow (view_ops 7,671,247, position_reads 0, ownership 1, m11 seed 603,868), Phase B W1 chi writer with bounded capsule, append-only deferred witness resolution and corpus-end clamp; 100 MB exact pin and 48/48 artifact parity, per-range raw chi multisets equal, raw total 29,716,347, 16/16 contexts `text_at_calls=0`; journal v4 preserved. **NO-GO default:** still runs beside Wires (`row_expansions=2`), sampled-tail/LCP wiring and 1 GB/10 GB parity pending. Receipt `one-expansion-integration/`.
13. **W4 Route/View accounting + fixed-grant plan-only ladder (merged `957353cd`).** Additive `PFP_VIEW_PHASES`, `PFP_RADIX_PHASES`, `RANGE_FRAG_{ROUTE,PLAN,WIRES,SESSION,ASSEMBLE}_PHASES`; `gates/pfp_plan_ladder.py`; 10 GB 1/2/4 GiB ladder: View ~70.7 s (~57 s serial scatter), boundary/seam plan 91-134 s serial, Route refine 228.9 -> 72.1 s, depth 109 -> 22, refined offsets 12.77B -> 4.97B, effective target 13.68M -> 56.70M, posting peak 14.17 -> 11.89 GB, RSS ~22.4 GiB file-backed; 100 MB/1 GB exact. Receipt `route-accounting/`.
14. **W9 exact parallel View `from_parse` source-stripe scatter (merged `9687693e`).** Two-pass bounded source-stripe projection over `parse.u64`/inverse with exact width prefix and permutation validation; no new column/spool; scratch/slots unchanged. Exhaustive scatter differential + 6 corrupt refusals pass; 100 MB `ee8d83b1...` and 1 GB `5aa10bac...` exact; 10 GB plan byte-identical `ac0f1723...`, View total 70.65 -> 19.76 s, scatter 57.60 -> 4.92 s (11.7x), Route build 177.96 -> 125.93 s. Core Lean `ViewScatter` added. Receipt `parallel-view-scatter/`.
15. **W8 exact parallel boundary-seam last-span planning (merged `83c5dd72`).** Bounded per-candidate worker pool sized `min(workers,cuts)` with dynamic claiming, per-candidate result slots, ordered copy, cancellation/exception propagation, additive `parallel_workers/parallel_probes/max_in_flight`. Plans byte-identical at 100 MB/1 GB/10 GB; 1 GB plan 10.88 -> 5.23 s (2.08x), paired 10 GB 4 GiB plan 134.54 -> 65.03 s (2.07x). Receipt `parallel-boundary-plan/`.
16. **W10 gated exact parallel independent-prefix Route refinement (merged `52424299`).** Compile gate `XSA_BUILD_PARALLEL_ROUTE_REFINE=1` (`-DPFP_PARALLEL_ROUTE_REFINE`) + runtime `PFP_PARALLEL_ROUTE_REFINE=1`; wave-based independent over-target prefixes, fixed task pool + byte credits, deterministic lexical assembly/extents, explicit refusals and resident-memfd serial fallback. Exact 100 MB/1 GB pins and byte-identical 10 GB 1/4 GiB plans; 4 GiB Route wall 177.96 -> 164.88 s, refine 72.05 -> 63.59 s, decode 33.57 -> 21.41 s; posting peak rose 11.89 -> 14.66 GB (wave allocation frontier) and 1 GiB arm regressed under high shared-host load. Fixed-window extent fix + multiway/first-divergence partitioning are next. Receipt `parallel-route-refine/`.
17. **W11 gated Phase A primary Wires wiring (merged `b45baaca`).** Grid-derived `LocalWireSummary`/`DirectGroupScan` including boundary rows, run fields, clamp/raise/cold state, count/bytes, head/tail run directories; supported retained ranges skip Wires `expand<1>` (`expand_rows=0`, `row_expansions=1`); exact/oversize fallback explicit. 100 MB and 1 GB exact pins; 16/16 `ONE_EXPANSION_VERIFY_WIRES=1` field-for-field match; 48/48 artifacts + 16/16 writer-carry + raw chi multisets equal; forced-oversize fallback exact. Still gated; sampled-tail values still from replay, exact/rank-window fixture unexercised, grid boundary metadata CPU cost open; **NO-GO default** pending exact fixture, cost, 10 GB parity. Receipt `one-expansion-primary/`.
18. **W13 gated fixed allocation/encode/release window (merged `972940b2`).** Fixed lexical `PARALLEL_ROUTE_WINDOW=8` independent of pool/credit; optional `PFP_ROUTE_EXTENT_CREDIT` refusal; deterministic extents/plan bytes exact at 100 MB/1 GB/10 GB 1/4 GiB (`cf97a5b0...`/`ac0f1723...`). 10 GB 1 GiB posting extent/peak 14.174 -> 21.464 (W10) -> 14.353 GB (+1.3% vs W4); 4 GiB 11.885 -> 14.661 -> 12.482 GB (+5.0%); decode 71.92 s/21.83 s; encode 152.08/39.03 s (1 GiB still above serial), refine 224.56/61.47 s; host load recorded. Receipt `parallel-route-refine-window/`.
19. **W12 one-expansion follow-up (merged `6b9c1742`).** Real valid exact/rank-window fixture (20,000 exact descriptors over 19,000 slots) forces `exact_jobs=1`, explicit `source=Wires` fallback while retained filler range stays grid-primary; default/gated artifacts byte-identical. Sampled-tail persistence decision closed: no extra TailRef store; `one_expansion_m11_stride.py` proves every fragment byte and m11 tuple equal default vs gated at strides 2^4..2^10 with `ownership=1`, `m11_samples_seed==samples`, `position_reads=0`, `expand_rows=0`, one replay expansion. Grid boundary-metadata optimization: 100 MB run_position_reads 49.85M->39.22M (-21.3%), run_lce_calls 8.04M->5.84M (-27.3%), run_prev_lcp_calls 5.87M->4.44M (-24.4%); 1 GB similar; verify-wires all ranges equal and 100 MB/1 GB exact. **NO-GO default** pending 10 GB/adversarial gates and isolated-host timing. Receipt `one-expansion-followup/`.
20. **W15 gated immutable sorted compressed chi witness chunks (merged `89cb0d7c`).** New Elias-Fano chunk format with searchable position partitions, raw/unique counts, FNV checksums, zero-witness form, bounded writer buffer/fan-in merge, bounded reader/FD cache; private compile gate `XSA_BUILD_COMPRESSED_CHI_CHUNKS=1` + runtime `PFP_COMPRESSED_CHI_CHUNKS=1`; chi-only writer and range-native union integrate under gate, explicit refusal with one-expansion combination. Exact 100 MB/1 GB pins and byte-identical non-chi artifacts; raw chi 237.7 -> 28.1 MB at 100 MB (8.46x), 2.266 -> 0.369 GB at 1 GB (6.15x); unit 102 roundtrips/2400 queries/12 refusals; core Lean `ChiWitnessChunks` mark invariant. External assembly still decodes chunks to unlinked raw runs (W16 follow-up). Receipt `compressed-chi-chunks/`.
21. **W14 gated bounded first-divergence Route lookahead (merged `f4515488`).** Reuses compile/runtime parallel Route gates + private `PFP_ROUTE_LOOKAHEAD=L` (1..256, default gen cap3, bin cap513); exact counted bins lower/match/higher, stopping level, bounded second decode, exact band ranges/full-key order, explicit refusals, resident fallback. Exact 100 MB/1 GB full pins and 10 GB plan SHAs (`cf97a5b0...`/`ac0f1723...`), synthetic band/offset oracles. 10 GB 1 GiB refined offsets 12.77B->8.06B (-36.9%), posting reads -23.6%, write bytes 34.81->33.55 GB; 4 GiB 4.97B->3.00B (-39.7%), reads -25.7%, writes 25.05->24.21 GB; posting peak +0.28-0.70% at 10 GB (100 MB plan +8.7%), census_bytes +9-25% (more digit scans), no controlled wall/Pile claim. Receipt `route-lookahead/`.
22. **W16 chunk-native bounded external chi union/assembly merge (merged `50d6da8c`).** Window cursor + exact distinct k-way merge over Elias-Fano chunks with bounded block/FD/heap credits; chunk-native range-native `build_m5_streaming` and legacy `--assemble` union; payload/body checksums validated; core Lean `ChiWitnessMerge` window invariants. Exact 100 MB/1 GB pins, non-chi artifacts byte-identical, raw multiset 29,716,347 / 283,296,927; 1 GB assembly wall 16.585->10.547 s, peak RSS 260,092->174,112 KiB, write_bytes 3.119->0.853 GB (eliminated 2.266 GB transient raw runs); 100 MB wall 2.195->1.525 s, RSS 259->34 MB. Receipt `compressed-chi-merge/`.
23. **W18 gated one-expansion + compressed chi chunk append/merge (merged `447803d8`).** `merge_sealed_with_extras`/`merge_sealed_with_values`/`merge_sealed_chunk_atomic`: streamed sealed+extras canonical merge, exact raw/unique counts/checksum/position partitions, duplicate-bearing sealed refusal by name, atomic temp rename + cleanup; helper resolves deferred+finish into final chunk chi, writer-carry/journal/group hashing unchanged; explicit incompatibility refusal removed after exact validation. 100 MB and 1 GB combined exact pins, 64/64 and 568/568 artifacts, 16/16 and 142/142 canonical chunk byte identity, raw multiset 29,716,347/283,296,927, contexts text_at_calls=0, no temp/spool; core Lean `ChiWitnessAppend`. Receipt `one-expansion-chunk-merge/`.
24. **W17 fresh full 10 GB exact product gates (merged `da8035d9`).** Both arms exact pin `5f133df3...` / 7,780,454,408 B, external `cmp_rc=0`, identical plan `d126dae1...` and trailer `7039b9f5...`, 64/64 contexts `text_at_calls=0`, no spool, 1 Route build, journal v4/chi-only/tail-v2. Default arm wall 39:27.35, RSS 96.3 GiB, Route 205.1 s, assembly 82.3 s. Gated Route parallel+lookahead L128 arm wall 37:19.37 (-5.4% directional), Route 174.0 s, refined_offsets 5.714B->3.442B (-39.8%), posting peak +3.6%, fallback 0. Three-flag compile + 100 MB smoke passed. Receipt `merged-10g-gate/`.
25. **W19 bounded repair-history/carry ledger prototype (merged `b95a2fbe`).** Append-only `RepairLedger` with prefix offset/count/FNV digest, no full-prefix copies; compile gate XSA_BUILD_REPAIR_LEDGER=1 + runtime `memory` (legacy bytes materialized identical) / `compact` (private ROWLEDG1 v1 carries, local repairs + prefix cursor/digest; legacy m13 consumers refuse by name). Exact 100 MB/1 GB pins; memory 130/130 and 1138/1138 byte-identical; compact all non-carry artifacts identical and 32/32, 284/284 prefix digests/slices verified; carry bytes 100 MB 2.48->1.01 MB, 1 GB 144.0->9.06 MB (15.9x); synthetic 1,048,576 repairs ledger 33.8 MB vs 137.5 GB naive prefix (4072x), over-cap refused; 40/40 resume refusals. Remaining: explicit cumulative cap policy for Pile (~9.56M projected at K65k still refuses by name), combined gates not run. Receipt `repair-ledger/`.
26. **W21 gated paged immutable Route job directory (merged `e68a4842`).** New `XRPAGED1`/`XRPAGE01` file-backed band/layout directory with checksums/digest, one-fd pread, bounded LRU page window, credit/control refusals; one shared immutable plan published by Engine and adopted by lanes (`plan_builds=1 plan_adopts=16/64` on 100 MB/1 GB). Exact plan bytes/SHAs and pins gate-off/on/default; 100 MB/1 GB/10 GB 1 GiB/4 GiB plan parity. 10 GB flat metadata 6.44 MB / 1.34 MB released, pinned window 2.65 MB / 1.66 MB, fd_used=1; Pile sensitivity exact sizing 162,696 bands 840.8 MB flat vs 2.65 MB pinned. Construction metadata still flat, RowsFloor/slots intentionally unchanged (capacity gain projected not admitted), no 100 GB run; core Lean `PagedRouteDirectory`. Receipt `paged-route-directory/`.

27. **W20 gated one-expansion primary grid for oversized/two-pass ranges (merged `b6e35949`).** New `scan_local_lane_oversize`: per-job bounded order slots + GridAccum in ascending job order, exact derived LocalWireSummary/carry/m12/m13, Wires scan `expand<1>` skipped (`expand_rows=0`), single full expansion in replay/run (`row_expansions=1`), explicit Wires fallback for exact/partial/oversize jobs. Exact 100 MB/1 GB retained + forced-oversize gates and combined chunk gate; VERIFY_WIRES_EXACT=1; 10 GB W17 geometry partial exact plan/wires/64-64 primary/first range chunk+context completed; full 10 GB run pending W23. Grid CPU on 1 GB gated slightly exceeded skipped Wires expand (shared host); no default/Pile claim. Receipt `oversize-one-expansion/`.

28. **W22 gated bounded-window RowsFloor capacity arm (merged `74b4050c`).** Under paged gate, RowsFloor charges bounded directory window + shared-plan cache/tail credits instead of flat bands/layouts; checked arithmetic and explicit `capacity_credit`/`directory_credit`/invalid refusals; default/gate-off accounting unchanged; construction metadata still flat. Exact 100 MB/1 GB/10 GB pins gate off/on/default and plan bytes; 10 GB 1 GiB slots 18,129,124 -> 18,191,360 (+62,236, +0.343%) with same plan/bands/depth; 4 GiB default 8-page window slightly reduces slots (-10,865), PAGES=3 gives +956; 10 GB full exact pin 5f133df3... with bounded arm (slots -6,910 at 32-lane geometry, output exact); core Lean credit invariants. No 100 GB run/wall claim. Receipt `paged-capacity-arm/`.

29. **W24 gated construction-time paged Route metadata (merged `362a14eb`).** New XRCONS01/XRCONP01 page-backed construction band/layout/frontier store, bounded LRU window/work/frontier credits, checked arithmetic, deterministic checksums/version; shell serial refinement/paged frontier/output, streams into W21 directory with exact digest compatibility. Exact 100 MB/1 GB pins and plan SHAs gate off/on/default; 10 GB plan SHAs `cf97a5b0...`/`ac0f1723...` exact, slots match W22; 10 GB 1 GiB peak Route floor 13.97->5.24 MB (-62.5%), construction bounded 5.2 MB at 162,696-band synthetic sizing; 4 GiB small-metadata geometry floor increased (reported honestly). Parallel/lookahead still falls back flat; root plan/encode still flat. No 100 GB run; core Lean credit/frontier invariants. Receipt `paged-construction-route/`.

30. **W23 full combined 10 GB gate + 100 GB plan-only arm (merged `477f42ec`).** 10 GB W17 geometry all four gates active: exact pin `5f133df3...` / 7,780,454,408 B, external `cmp_rc=0`, plan `d126dae1...`, trailer `7039b9f5...`, wall 43:30.27 under load ~33-86 with concurrent W22, max RSS 96.65 GiB; 64/64 contexts text_at_calls=0, no spool/temp, journal v4, one Route build, one immutable shared plan (`plan_builds=1 plan_adopts=64`), row_expansions=1 (all 64/64 oversized, scan expand_rows=0, run 10B rows), grid checked64 primary64 fallback0 ownership1 closed_runs3,474,883,891 m11 seed54,295,061, position_reads=0; compressed chunks 40,877 / 3.2309 GB vs raw 21.415 GB (saved 18.185 GB, 6.628x, 64/64 verify exact + canonical convert byte-identical); work tree 19.65 GB vs W17 36.08 GB. 100 GB plan-only 4 GiB paged+lookahead arm: rc=0, wall 1:11:16 (4276.87 s), 28.78 cores, max RSS 203.4 GiB, plan `d998af3e...` (differs from M5 `dfdc4285...` exactly because 4 GiB grant target 56,696,711/jobs2944 vs 1 GiB target13,682,832/jobs12,372; 1 GiB arm not run), slots75,324,817, w237, refined_offsets109.45B, posting peak145.95 GB, lookahead parents452/stops102, parallel splits539 fallback0, paged 46 pages/2.65 MB pinned. No controlled wall claim. Receipt `combined-10g-gate/`.

31. **W25 paged construction metadata in parallel/lookahead Route refinement (merged `ec50eb21`).** Wave/lookahead paths now use bounded paged construction backend (ordered leaf linked list, streaming W21 publication, no flat final sort/merge), exact plan SHAs and 100 MB/1 GB pins with parallel+L128; 100 MB gate 28 arms/27 checks; 10 GB 1/4 GiB plan SHAs exact; W21/W22/W24 regressions. Conservative wave work credit yields 28.3 MB bounded floor at team64 > small flat lookahead floors at 10 GB; 1 GiB default 8-page window raises page I/O; root plan/encode still flat; no 100 GB run. Core Lean frontier/link invariants. Receipt `paged-parallel-construction/`.

32. **W26 100 GB 1 GiB plan parity + Pile capacity evidence (merged `f0954e27`).** Fresh 4-gate 100 GB plan-only 1GiB arm: plan SHA exact M5 `dfdc4285...`/50,390B/`cmp_rc=0`; wall 2:14:07 (8,047s), CPU 201,455s (25.03 avg cores), max RSS 204GiB, Route 7,720.5s (refine 7,155s decode3,202 encode3,948), w619, 12,372 bands, refined_offsets192.39B, posting peak166.73GB; paged directory 194 pages/2.65MB pinned; construction paging bypassed under parallel runtime (101.37MB flat route floor at time; W25 now wires it). Updated disk: 100GB 633-656GB incl output vs M5 helper799.8GB; Pile projection 8.51-8.81TB vs free 8.21+5.25TB; repair cap1,048,576 below Pile linear ~1.16M. One-day math: 100GB full20,983s=3.18x budget; 100GB plan-only8,048s=1.22x entire budget; blocked by wall/CPU not just disk. Receipt `plan100g-1g-parity/`.

33. **W27 Route occupancy/work reduction at scale (merged `a5b60d4f`).** Gated parallel/lookahead: 32-posting batched decode/span resolution, hoisted digit scans, split-major credit-bounded encode, parallel witness sampling, per-leading-byte root index; tightened W25 wave/lookahead work credit (25.36->12.11 MB, bounded floor 28.30->15.05 MB, -46.8%). Exact 100 MB/1 GB pins and 10 GB 1/4 GiB plan SHAs; 10 GB paired Route wall 187.8->110.4 s / refine 142.5->65.9 s at 1 GiB; 4 GiB Route 81.9->67.3 s, refine 38.6->26.5 s; posting/page loads unchanged; encoder credit peak 19.6->106.4 MB bounded. No 100 GB arm; no one-day claim. Receipt `route-occupancy-work/`.

34. **W28 prefix lexical superband vertical slice (merged `00a3cc86`).** Contract B: complete-finite-key prefix `[empty,0a)`, global rows `[0,roots)`, row_base/run_base0; shape selector/census manifest; `SuperbandView` local navigation with mapped outside-successor ranks and exact raw-text LCE fallback; templated local Route/Planner/Emit; local rows/group m1/m4/m7/m10/m11/m12/m13/carry/chi/chunks/tail-v2 byte-identical to global oracle. 100 MB: 85,781 rows/78,718 descriptors, 27,589 local +31,187 outside ranks, 55,667 LCE pairs, 0 mismatches; local metadata 8.90 MB vs global View 58.26 MB, postings 119 KB vs115.5 MB. 1 GB: 952,166 rows/787,010 descriptors, 281,716 local +285,929 outside ranks, 538,280 LCE pairs, 0 mismatches; local metadata 85.7 MB vs647.6 MB, postings1.18 MB vs1.52 GB; local total13.745s vs global oracle76.077s (not a matched speedup). Default row stream SHA unchanged; gated paged/parallel local arm exact. Remaining: middle carry/end_boundary/m1 block stitching, multi-superband assembly, compact shape-radix directory/shared rank metadata, local refinement/multi-band. Receipt `lexical-superband/`.

**Active overnight lanes:** W29 second/middle lexical superband carry, end-boundary, and boundary M1 block stitching; W30 compact persistent shape↔radix directory; W31 100 GB 1 GiB plan-only with W27+W25 construction paging + updated one-day math. Next: multi-band local Route refinement/lookahead, shared head-rank metadata caching, multi-superband exact container assembly, full gated 100 GB product gate (detached), repair cap policy, page locality, Pile qualification before any default activation.

## Acceptance invariant

Every milestone must preserve byte identity (pins in `PINS.md`), use fresh
scratch, record load/concurrency, keep one public `xsa build` surface, keep
compiled helpers only, and report fixed vs corpus-scaling memory. No milestone
is complete without tests, receipt, and a reviewed commit to main.
