## MILESTONE: one-day budget met in measured 100 GB gate (W118)

**W118 ordinary-default full 100 GB gate PASSED exact in 6,144 s (1:42:24; GNU 6,143 s)** — **0.9301× the 6,606 s one-day target, 462 s under**, with canonical pin `312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`/69,146,841,904 B and `cmp_rc=0` vs W113/W92. All artifacts/plan/ranges/trailer/512 χ/columns/contexts/direct-m1 exact; 372 deterministic fields zero unexpected differences. W114/W117 credits within approved bounds (stop_hist 3,158,016 B; configured 1,017,627,728 B; credit_peak 970,230,768 B; tag_peak 938,793,878 B; 47 exact fallback parents, no refusals). W115 marker pool exactly 707,355,168 B cap, no refusal. Route 1,237.1 s vs W113 1,631.5; Wires+Run 3,307.7 vs 4,619.2; prep 1,129.2. Shared-host load peak 361.65, avg cores94.26. Receipt `gates/receipts/pfp-scale/one-day-combined-100g-w118/`.

# One-day roadmap tracker (live punch list)

**Status date:** 2026-12-21, after W117 Route tag per-parent exact fallback receipt ready (base `main 988632c8`, code same as `bf730027`) — W116 100 GB failure addressed; next combined 100 GB gate pending.
**Target:** full ordinary-default 100 GB byte `xsa build` ≤ **6,606 s (1:50:06)**.  
**Rules:** ordinary default path only; no hidden flags/fallbacks; exact pins are binding;
record loadavg/contention; no 100 GB token build; no serving/scale claim from small runs.

## Current scoreboard

| Milestone | 100 GB wall | vs 6,606 s budget | State |
|---|---:|---:|---|
| W92 ordinary-default baseline | **8,549 s (2:22:29)** | **1.294×**, gap ~1,943 s | measured |
| W105–W108 merged optimizations | measured together in W109: **7,839 s** | **1.1866×**, gap **1,233 s** | W105/W106/W107/W108 merged; exact W109 pin/cmp |
| W106 prep/vocab | prep 10GB 148.3→82.2 s; projected 100GB prep ~1.32–1.48 ks | save ~150–315 s | merged; exact pins |
| W107 Route | 10GB refine 34.39→31.95 s (0.929×); projected Route ~1.60–1.635 ks | save ~95–130 s | merged; exact pins |
| W108 tail/sink | 10GB assembly 44.2→15.2 s, fold 48.2→32.8 s, post-tail 98.7→54.4 s | projected post-tail ~372–389 s; save ~426–443 s | merged; exact pins |
| W107 Route | 10GB Route-only refine 34.39→31.95 s (0.929x), decode/encode CPU -7.6%/-6.1%; projected 100GB Route **~1.60–1.64 ks** (0.925–0.945x) | save ~95–130 s | receipt `route-opt-w107`; exact pins/plans; pending merge |
| W108 tail/assembly/post-tail + sink | 10 GB wall 914.5→864.0 s (0.945×); post-helper tail 98.7→54.4 s (0.551×); projected 100 GB tail save ~426–443 s | **projected gap ~0.65–0.87 ks** after W105/W106/W107 | receipt `tail-sink-opt-w108`; exact pins/plans/artifacts |
| **W109 combined 100 GB gate** | **7,839 s (2:10:39)** | **1.187×**, gap **1,233 s (20:33)** | **measured**, exact pin/cmp; one-day **NOT met**; receipt `one-day-combined-100g-w109` |
| W110 Wires+Run GridAccum/sink/pipe | 10 GB Wires+Run 0.935× (658.5→616.0 s); 1 GB job-pipeline arm CPU 0.944–0.959×, `grid_s` 0.86×, `pipe_block` 0.35–0.44× | measured in W113: Wires+Run CPU 450.8→398.8 k (−11.5%), `grid_s` 217.4→163.2 k, `run_position_reads` 32.18 B→57,488; wall +495.8 s under lower occupancy | merged `707d555f`; receipt `wires-run-grid-opt-w110`; measured together in W113 |
| W111 Route refine scratch/dense-page | 1 GB pinned pairs decode 0.914× wall/0.943× CPU, refine 0.944×; 10 GB Route-only pairs decode CPU 0.943×, encode CPU 0.927×, refine CPU 0.936× | measured in W113: Route build 1,836.2→1,631.5 s (0.8885×, −204.7 s), Route CPU −25.8%; all refine counters exact | merged `26e3659a`; receipt `route-refine-opt-w111`; measured together in W113; side-array/stop-hist credit design documented |
| W112 prep residual Phase A/writeback/parse/lift/finalize | prep 10 GB 78.481→**56.793 s** (0.724×, −27.6%); 1 GB 6.793→5.187 s (0.764×); 100 MB 0.793→0.621 s (0.783×); 10 GB stage benches id-parse 0.453×, vocab 0.460× (occupancy 7.3→19.5 cores), lift 0.517× (route 0.250×, waves 3→1) | measured in W113: prep **1,379.6→988.7 s (0.7166×, −391.0 s)**, lift internal 293.0→145.8 s, vocab 518.3→336.5 s | merged `1359fa0a`; receipt `prep-residual-opt-w112`; measured together in W113 |
| **W113 combined 100 GB gate** | **7,761 s (2:09:20)** | **1.1748×**, gap **1,155 s (19:15)** | **measured**, exact pin/cmp; one-day **NOT met**; receipt `one-day-combined-100g-w113` |
| W114/W115 merged bounded credits | **not completed at 100 GB** | not measurable | **W116 gate FAILED**: W114 `kind=tag_credit` hard refusal in Route refine on a **1,804,343,303-posting single parent** (tag 3,608,686,606 B vs 1,017,719,312 B budget); stop-hist unit 3,158,016 B passed; no output; W115 marker unmeasured; no claim; receipt `one-day-combined-100g-w116` |
| W117 Route tag per-parent exact fallback | **100 GB not run** | not measurable | **receipt ready** `route-tag-fallback-w117`: W114 tag array only when 2B/postings fit credit after look+stop+reserve; over-size parents fall back to unchanged exact pre-W114 encode; 100MB/1GB/10GB pins/plans/artifacts exact; 1 GB reduced-credit all-fallback pin exact; gates/units pass; cargo 145/5 same; next combined 100 GB gate still required |
| Next optimization gate | pending | must be ≤6,606 s | W117 removes the W116 tag_credit refusal path; fresh combined 100 GB gate must certify Route completion with fallback and the W115 marker (still unmeasured at 100 GB) |

## Stage ledger (W92 baseline / W109 / W113 measured 100 GB)

| Stage | W92 time | W109 measured | W113 measured | Status / next seam |
|---|---:|---:|---:|---|
| Prep | **1,633 s** (parse 400, lift 385, **vocab 662**, finalize 93) | **1,380 s** (parse 392, lift 293, vocab 518, finalize 105) | **989 s** (parse 354, lift internal 146, vocab 336, finalize 97) | W106/W112 merged; 0.717× W109, 0.606× W92; save 391 s vs W109 |
| View | 193 s | 150 s | 156 s | W105/W80; low priority |
| Route | **1,730 s** | **1,836 s** (+106 s) | **1,632 s** | W107/W111 merged; 0.889× W109 (−205 s); refine/root encode remain seams |
| **Wires+Run** | **4,272 s** (stream 4,122 s, 0.984 occupancy) | **4,123 s** (stream 3,980 s, 0.876 occupancy) | **4,619 s** (stream 4,496 s, 0.760 occupancy) | W105/W110 merged; CPU −11.5% but shared-host avg cores 88.71; GridAccum/seam/sink remain |
| Fold | 286 s | **194 s** | **192 s** | W108 merged; 0.992× W109 |
| Assembly | 361 s | **115 s** | **153 s** | W108 merged; 1.329× W109 under load |
| Post-tail | **815 s** | **384 s** | **425 s** | W108 merged; 1.105× W109 |

The combined W113 gate measured all stages together: **7,761 s**, 1.1748× the
6,606 s one-day budget, **remaining gap 1,155 s (19:15)**. W113 vs W109 7,839 s
= 0.9900× (−78 s) and vs W92 8,549 s = 0.9078× (−788 s). No stage projection
replaces a combined gate; one-day is **not** claimed.

## Active and queued lanes

**W116 combined gate FAILED (base `main bf730027`, 2026-12-21):** receipt
`gates/receipts/pfp-scale/one-day-combined-100g-w116/`. Fresh clean default
build succeeded (`bundle 03d778df…`, binary `f316be77…`, guard PASS, 5:45.58,
exit 0). The single ordinary-default unflagged 100 GB attempt aborted during
Route refine with the W114 approved hard refusal
`PFP_ROUTE_REFINE_REFUSED kind=tag_credit required=3615526926
budget=1017719312 fixed=56022512 arrays=1073741824 team=256 tag=3608686606
look_stop=6840320 window=1` (helper exit 75, xsa exit 1, GNU wall 25:07.63 to
abort). The refusing window is a single parent of **1,804,343,303 postings**
(2 B/posting tag 3,608,686,606 B; 8.96× the 384 MiB window, 3.57× the
505,439,496 postings fitting the remaining credit, 4.64× the W114-projected
389 M largest parent, 24.09× the W113 mean split 74.9 M); required 3,615,526,926
B vs budget 1,017,719,312 B (over 2,597,807,614 B) — no credit overrun because
the refusal fired. Stop-hist credit validated (`stop_hist_unit = 3,158,016 B =
256 × 12,336`; `look_stop = 6,840,320 = 3,682,304 + 3,158,016`; no
`stop_hist_credit` refusal); configured budget ≤ approved 1,017,904,976 B. **No
output produced** (pin/cmp/plan/ranges/trailer/512 chi/columns-journal/contexts/
journal/m1/Wires+Run/fold/assembly absent); W115 marker not reached (0
`KEY_GROUP_MARKER` lines, no `KEY_GROUP_MARKER_REFUSED`; 707,355,168 B cap
uncertified at 100 GB). Prep completed with all five columns exact vs W113/W92
(parse `0c8ee022…`, typemeta `6858f628…`, inverse `30ae91c2…`, histogram
`d8bd9ad3…`, vocab `64bfd881…`); prep **1,036 s** (W113 988.663, 1.048× under
load 78→321), View **143.304 s** (0.921×), Route aborted 286.696 s after View;
partial elapsed 1,508 s, CPU 49,566.05 s / 32.87 avg cores, GNU max RSS
303,150,324 KiB, PSS peak 222,024,206 KiB, scratch 161,981,278,358 B (columns
161,981,264,102 B). W114's 100 GB projection is invalidated; **one-day not
claimed**; no relaxation, no credit increase, no rerun, no kill. **Next
recommendation:** operator approval for a per-parent exact fallback to the
pre-W114 `resolve_spans`/witness route when a single-parent tag arena exceeds
`cap − look_stop_unit` (keeps the no-overrun credit invariant, byte-exact
output, and the bounded-window win for normal parents), then a fresh combined
100 GB gate to certify Route completion and the W115 marker cap.

**W113 combined gate measured (base `main be7c7b37`):** receipt
`gates/receipts/pfp-scale/one-day-combined-100g-w113/`. Exact pin
`312958d1…`/69,146,841,904 B, `cmp_rc=0` vs W109 and W92, plan/ranges/trailer/
512 chi hashes/columns identical to W92/W109, 512/512 contexts
`text_at_calls=0`, direct m1 active, 512/512 `block_count=0`, journal
v4/chi-only/tail-v2/512 groups, no spool; wall **7,761 s (2:09:20)** vs W109
7,839 s (0.9900×, −78 s) and W92 8,549 s (0.9078×), **1.1748×** the 6,606 s
budget (**gap 1,155 s / 19:15**). Merged-lane wins measured: prep
1,379.6→988.7 s (W112, −391.0 s), Route 1,836.2→1,631.5 s (W111, −204.7 s),
Wires+Run CPU 450.8→398.8 k (W110, −11.5%; `run_position_reads` 32.18 B→57,488)
but Wires+Run wall +495.8 s under lower occupancy (load first/peak/last
42.25/303.38/89.22, avg cores 79.58 vs 94.08, occupancy 0.760 vs 0.876).
Remaining work must close **1,155 s** by measured changes at realistic
shared-host occupancy: Wires+Run seam/floors and the documented bounded Route
credit designs, not projections. One-day is **not** claimed.

**W109 combined gate measured (base `main 2afa6a89`):** receipt
`gates/receipts/pfp-scale/one-day-combined-100g-w109/`. Exact pin
`312958d1…`/69,146,841,904 B, `cmp_rc=0`, plan/ranges/trailer/512 chi hashes/
columns identical to W92, 512/512 contexts `text_at_calls=0`, direct m1 active,
512/512 `block_count=0`; wall **7,839 s (2:10:39)** vs W92 8,549 s (0.9169×,
−710 s), **1.1866×** the 6,606 s one-day budget (**gap 1,233 s / 20:33**).
Load peak 357.14 vs W92 281.29; avg cores 94.08 vs 99.91. Remaining work must
close **1,233 s** by measured changes, not projections; Route/Wires floors and
remaining prep/tail are active targets. One-day is **not** claimed.

1. **W107 — Route optimization (merged)**
   Receipt `gates/receipts/pfp-scale/route-opt-w107/`: exact 100 MB/1 GB/10 GB pins,
   plans and columns; paired 1 GB/10 GB Route-only arms (refine 0.889x/0.929x).
   Residual Route cost is per-posting random column lookups and mapped sink writes;
   removing the second encode resolve pass needs an approved bounded
   routing-side-array credit design.
  
   Target remaining Wires GridAccum/seam, sink/child chain, and Route floors.
   Overlap where exact, remove redundant work; bounded credits.
  
   Verify all canonical pins, range/context invariants, direct m1, work/output
   disk, RSS, and load-adjusted timing. Stop/report NO-GO if above 6,606 s; do not
   relax gates or claim one-day from projections.

## Separate tracks (not part of the immediate one-day wall sequence)

- **Disk target (~4.6–5.4× Pile):** W86/W87/W94 band-local core is lab evidence; production
  wiring of inline rank events into `pfp_lift`/rank and band-local fold is still needed.
  W92 work disk 70.64 GB + output 69.15 GB; current ledger target remains open.
- **One-path / guard debt:** token path uses the generic SymbolTape engine after W104;
  byte `xsa build` still uses the existing SXI2/range-native stack. Full byte
  generalization (OPT-W102-A) and cleanup of the 370 pre-existing raw guard hits are
  separate follow-up lanes. The operator-approved narrow baseline exception stays
  scoped to W104 A3 acceptance only.
- **A10 / 100 GB token readiness:** A10 10GB is accepted as a bounded global
  XSTK2 gate only (`emender_review_w122.json`). W123 supplied the bounded-memory/
  streaming 100GB design + read-only preflight receipt
  (`bounded-100gb-design-preflight-w123`; doc `docs/bounded-100gb-xstk2-design-w123.md`)
  meeting the provisional caps on paper (XSTK2 62.31 GB, scratch 209.14 GB,
  <=32 GiB/stage RSS credit, wall projection 32,368 s), with the sidecar-free
  streaming exact global oracle pre-registered and calibrated read-only on
  A3/A10 (122/122 patterns + accepted Tier-1 stream/counts hashes). The bounded
  kernels are design-only; **no 100GB build/container/oracle run exists and no
  100GB token build is authorized** — implementation lane + fresh cap gate +
  separate operator go-ahead still required.

## Where the history lives

- This file: live priorities and current scoreboard.
- `ONE_DAY_PLAN.md`: original one-day architecture/target and historical append log.
- `docs/remaining-work-plan.md`: detailed lane history/receipts; append-only.


- **W107 merged (`9feaec0a`, 2026-12-21):** Route resolve SpanMemo + deterministic source-count encode job ordering; 10GB Route refine 34.39→31.95 s (0.929×), decode/encode CPU -7.6%/-6.1%; exact 100MB/1GB/10GB pins and plan hashes; merged-main pins exact 100MB 28.19 s, 1GB 122.14 s. Gap after W105/W106/W107 ~0.9–1.1 ks. W108 tail/sink/child-chain active next.
- **W108 receipt ready (`a96b70e3` base, 2026-12-21):** `tail-sink-opt-w108`: parallel fragment-checksum pre-pass + bulk m13/m11/m12 ingest (ingest 19.07→0.97 s at 10 GB), parallel bounded chi chunk body validation (9.99→0.24 s), metadata-stamped reuse of the producer container SHA-256 (removes two full rehashes), concurrent in-memory fold encode/trailer emission (isolated 10 GB 52.97→32.94 s, 0.622×), and existing 512 KiB row pipes in the job-pipeline emitter (`pipe_block_s` 1042.7→510.2 at 1 GB). Ordinary default exact pins 100 MB `ee8d83b1…`, 1 GB `5aa10bac…`, 10 GB `5f133df3…` (cmp 0); artifact parity 84/84, 714/714, 2564/2564, 2564/2564; 10 GB assembly 44.21→15.20 s, fold 48.21→32.79 s, post-helper tail 98.73→54.37 s, wall 914.52→864.03 s (0.945×); 1 GB wall 75.09→68.01 s (0.906×). Projected 100 GB post-helper tail 815→≈372–389 s (save ≈426–443 s); composed with W105/W106/W107 leaves ≈0.65–0.87 ks gap. W109 combined 100 GB gate next.

- **W109 combined full 100 GB gate measured (`2afa6a89`, 2026-12-21):** `one-day-combined-100g-w109`: ordinary default `xsa build RAW --docs-map MAP -T SCRATCH -o OUT` (no flags/env) rc=0, pin `312958d1…`/69,146,841,904 B, external `cmp_rc=0`; plan `d2c1b61d…`/50,180 B, ranges `ff8135c1…`/58,852 B, trailer `ad23d48b…`/2,305,821,176 B and 512/512 chi SHA-256 identical to W92; columns identical; 512/512 contexts `text_at_calls=0`; journal v4/chi-only/tail-v2/512 groups, no spool; W84/W91 direct m1 active `mode=direct` (`deferred_ranges=0`), 512/512 fragments `block_count=0`, 30,645,581 direct + 511 seam = 30,646,092 blocks, dir 490,337,472 B, peak reorder 1,813,584,633 B; work disk 70,641,529,426 B, output 69,146,841,904 B; GNU wall **7,839 s (2:10:39)** vs W92 8,549 s (0.9169×, −710 s), **1.1866×** one-day budget (**gap 1,233 s / 20:33**), **one-day NOT claimed**; max RSS 464,202,224 KiB, PSS peak 464,351,709 KiB, CPU 737,474.18 s / avg 94.08 cores, load1 first/peak/last 11.16/357.14/20.33. Stage deltas: prep 1,632.807→1,379.624 s (0.845×; parse 391.6, lift 293.0, vocab 518.3 with W106 `source_ranges=32 groups=32`, finalize 105.5), View 179.379→149.976 s, Route 1,730.174→1,836.175 s (+106 s under host load), plan 38.886→52.172 s, Wires+Run 4,271.662→4,123.393 s (0.965×; CPU 588,692→450,801 s −23.4%, avg cores 142.83→113.26), fold 286.412→193.805 s, assembly 361.139→115.166 s, post-tail 814.627→384.319 s (0.472×; chi generation 90.868→1.966 s; group_journal+finish 97.577→0.009 s). 368 deterministic fields checked, unexpected diffs=[]; expected/dynamic only (vocab groups 6→32, host grant, path-length argv, timing). No token/XSTK2/A10/100 GB token/Pile/serving/scale claim; no kill issued.


- **W110 merged (`707d555f`, 2026-12-21):** Wires+Run GridAccum/seam/sink/occupancy; 1GB Wires+Run 43.22->40.38 s (0.934x), 10GB 658.5->616.0 s (0.935x), 10GB whole wall 887.95->850.00 s (0.957x); exact pins/artifact parity; projected 100GB full ~7,595–7,745 s (gap ~990–1,140 s). Merged-main pins exact 100MB 21.09 s, 1GB 100.75 s. W111 Route refine active next.
- **W111 receipt ready (`609e3a8f` base, 2026-12-21):** `route-refine-opt-w111`: reusable lookahead decode scratch pools with in-place per-task/per-lane reset inside the existing decode pass loops (no new region/barrier; parallel witness sampling measured 0.35->1.48 s at 10 GB and reverted) and the dense next-page fast path in `resolve_spans` (+ stripe-shifted unit case). Ordinary default exact pins 100 MB `ee8d83b1…`, 1 GB `5aa10bac…`, 10 GB `5f133df3…` (cmp 0); plans `84dab417…`/`2cafff0f…`/`a25d7b66…`, ranges, trailers, columns and per-range chi/tail/fragment bytes identical (16/16, 142/142, 512/512); credit/geometry counters identical. Paired Route-only arms: 1 GB pinned 40-CPU decode 0.421→0.385 s (0.914×), decode CPU 0.943×, refine 0.919→0.867 s (0.944×), arm CPU −2.9%; 10 GB (load 58–220) decode CPU 3,641→3,431 s (0.943×), encode CPU 2,483→2,301 s (0.927×), refine CPU −6.4%, arm CPU −2.5% (walls noise-limited; unchanged root encode varied ±6%). Gates/units pass; cargo 145 passed/5 failed same 5. 100 GB projection Route ~1,700–1,760 s (0.926–0.958×, −75–135 s), full ~7.70–7.75 ks, gap ~1.09–1.15 ks; one-day NOT claimed. Documented bounded-credit proposals: per-window 2 B routing side array (max 10 GB window 559,716,352 postings → 1.12 GB > 1,017,905,104 B credit budget min) and per-lane divergence-digit histograms (86.6% of stop postings have kstop ≤ 3; 12,336 B/lane vs 2,032 B/lane headroom in the shipped `credit=262144` arm).


- **W111 merged (`26e3659a`, 2026-12-21):** Route refine scratch pools + dense next-page resolve; 1GB refine 0.944x, 10GB refine CPU 0.936x; exact pins/plans/artifacts; merged-main pins exact 100MB 20.45 s, 1GB 87.44 s. Route projected ~1,700–1,760 s; full ~7,700–7,750 s; gap ~1,090–1,150 s. Two bounded-credit designs documented (routing side array, stop divergence histograms) awaiting approval. W112 prep residual active; then fresh combined 100GB gate.

- **W112 receipt ready (`f222a76e` base, 2026-12-21):** `prep-residual-opt-w112`: parallel chunked vocab bucket Phase A (exact chunk prefix offsets + disjoint offset writes + per-chunk-per-source request runs priced in the existing stream/extent budget), raw-input SHA-256 overlapped with the parse child, vocab `fdatasync` moved to the receipt boundary and overlapped with the vocab digest (sync+digest joined before the receipt line), fresh `leaf`/`lift` digest reuse for the composite `rank` receipt, parallel ID-level packed decode, default-initialized (write-before-read) lift slab/arena instead of zero-fill, parallel exact disjoint-extent posting route, and balanced lift ranges/waves (67 ranges/3 waves → 32 ranges/1 wave; `shared_groups` exact). Ordinary default exact pins 100 MB `ee8d83b1…`, 1 GB `5aa10bac…`, 10 GB `5f133df3…` (cmp 0); columns/plan/ranges/trailer identical (`84dab417…`/`2cafff0f…`/`a25d7b66…`). Prep `raw-to-prepared`: 100 MB 0.793→0.621 s (0.783×), 1 GB 6.793→5.187 s (0.764×), 10 GB 78.481→56.793 s (0.724×, −27.6%); 10 GB whole wall 894.32→834.00 s under differing load. Paired 10 GB stage benches: id-parse 4.13→1.87 s (0.453×), vocab-buckets 30.99→14.26 s (0.460×; occupancy 7.34→19.46 cores), lift 23.89→12.34 s (0.517×; internal 22.37→10.85 s, route 6.92→1.73 s, expand 4.30→2.14 s; inverse `861d6002…` exact); byte parse unchanged within noise. Gates/units pass; cargo 145 passed/5 failed same 5. 100 GB projection (no run): prep ~951–996 s (0.689–0.722×), full ~7,271–7,366 s (W111 full bound), gap ~665–760 s; one-day NOT claimed. Progressive `sync_file_range` writeback overlap was measured and rejected (partial-page write amplification). Standalone `pfp_parse vocab*` no longer fdatasyncs; durability is completed by the coordinator before the vocab receipt.


- **W112 merged (`1359fa0a`, 2026-12-21):** prep residual parallel Phase A/digest overlap/lift route+range; 10GB `raw-to-prepared` 78.5->56.8 s (0.724x), vocab 31.0->14.3 s, lift 23.9->12.3 s; exact pins/columns/plans; merged-main pins exact 100MB 20.70 s, 1GB 92.58 s. Projected full ~7,271–7,366 s (gap ~665–760 s) before next combined gate. W113 fresh combined 100 GB gate active.
- **W113 combined full 100 GB gate measured (`be7c7b37`, 2026-12-21):** `one-day-combined-100g-w113`: ordinary default `xsa build RAW --docs-map MAP -T SCRATCH -o OUT` (no flags/env) rc=0, pin `312958d1…`/69,146,841,904 B, external `cmp_rc=0` vs W109 and W92; plan `d2c1b61d…`/50,180 B, ranges `ff8135c1…`/58,852 B, trailer `ad23d48b…`/2,305,821,176 B and 512/512 chi SHA-256 identical to W92/W109; columns identical; 512/512 contexts `text_at_calls=0`; journal v4/chi-only/tail-v2/512 groups, no spool; direct m1 active `mode=direct` (`deferred_ranges=0`), 512/512 fragments `block_count=0`, 30,645,581 direct + 511 seam = 30,646,092 blocks, dir 490,337,472 B, peak reorder 1,536,455,148 B; work disk 70,641,529,706 B, output 69,146,841,904 B; GNU wall **7,761 s (2:09:20)** vs W109 7,839 s (0.9900×, −78 s), **1.1748×** one-day budget (**gap 1,155 s / 19:15**), **one-day NOT claimed**; max RSS 463,329,628 KiB, PSS peak 463,658,367 KiB, CPU 617,632.71 s / avg 79.58 cores, load1 first/peak/last 42.25/303.38/89.22. Stage deltas vs W109: prep 1,379.624→988.663 s (0.7166×; parse 353.9, id/lift/inverse 201.4 with lift 145.789 at 32 ranges/1 wave, vocab 336.5, finalize 96.9), View 149.976→155.672 s, Route 1,836.175→1,631.501 s (0.8885×; refine decode 504.3, refine encode 667.8, CPU 189,202.8 vs 254,994.6), plan 52.172→42.746 s, Wires+Run 4,123.393→4,619.209 s (1.1202×; CPU 398,794.1 vs 450,800.8 −11.5%, grid_s 163,244.8 vs 217,417.2, pipeline `run_position_reads` 32,176,741,158→57,488, occupancy 0.760 vs 0.876), fold 193.805→192.267 s, assembly 115.166→153.074 s, post-tail 384.319→424.723 s. 364 deterministic fields checked vs W92 and W109, unexpected diffs=[]. Expected/dynamic only: W106/W112 vocab source geometry, W112 lift ranges/waves/array_bound, W110 run_position_reads, host grants/credits, path-length argv, scheduling peaks, timing. No token/XSTK2/A10/100 GB token/Pile/serving/scale claim; no kill issued.


## Bounded-credit approval (2026-12-21)

Operator approved the recommendation: (1) Route stop divergence histograms up to12,336 B/lane (~3.02MB total at256 lanes) charged/refused; (2) Wires 1-bit key-group marker up to707,355,168B whole-pool /2,763,107B per-lane worst case, charged/refused; (3) try Route bounded-window subdivision/per-split side array inside existing ~1GiB credit. **Not approved:** raising Route credit to2GiB. Receipt `gates/receipts/pfp-scale/bounded_credit_approval_w114.json`.


- **W114 receipt ready (`f1da5b0c` base, 2026-12-21):** `route-bounded-credit-w114`: operator-approved bounded Route credits implemented, charged/refused against the existing configured ≈1 GiB credit (no 2 GiB ceiling): (a) stop divergence histograms K=3 exact `Load` tables = **12,336 B/lane** (3,158,016 B at 256 lanes) accumulated during the main lookahead decode, reconstructing `level_hist` for `kstop ≤ 3` and removing the second stop decode (10 GB `stops=23 stop_hist_recon=21 extra_decodes=2`; 1 GB `2/1/1`); hard refusal `kind=stop_hist_credit`; (b) 2-byte per-posting routing side array via fixed-constant bounded-window subdivision (`ROUTE_TAG_WINDOW_BYTES=384 MiB`; 10 GB `windows 22→43 max_window 8→7`, `tag_peak=424,942,924` B = measured 212,471,462-posting single parent), removing encode `resolve_spans` + witness compare + route loop (`route_tag` O(1) child map), with encoder share `cap − look_unit − stop_unit − tag_bytes` so summed units stay inside the same configured credit ceiling; hard refusal `kind=tag_credit` per window/per parent (100 GB largest single parent unmeasured: `1,010,797,648 B` tag+encoder headroom ⇒ hard refusal above 505,398,824 postings; W113 100 GB mean 74.9 M/split, 368 M/window). Ordinary default exact pins 100 MB `ee8d83b1…`, 1 GB `5aa10bac…`, 10 GB `5f133df3…` (external `cmp_rc=0`); plans `84dab417…`/`2cafff0f…`/`a25d7b66…`, ranges, trailers, columns and per-range chi/tail/fragment bytes identical (16/16, 142/142, 512/512); refine counters identical; `census_bytes`/`posting_read_bytes` reduced by the skipped stop decodes (documented); 10 GB `PagedRouteDirectory`/construction output digest differ only from scratch `low_at/high_at` extent placement (logical bands/rows/plan/artifacts/pins exact; 1 GB digest identical). Paired Route-only arms: 1 GB pinned 40-CPU refine 1.038→0.942 s (0.908×), encode CPU 12.17→3.82 s (0.314×), decode CPU 1.053×, arm CPU −2.9%; 10 GB 256-CPU 4 pairs (load 138–378) refine wall **65.53→43.58 s (0.665×)**, encode wall 0.472×, encode CPU **0.435×**, decode CPU 0.951×, arm CPU 0.886×; matched-occupancy pair refine 0.723×, decode CPU 0.871×, encode CPU 0.392×. 10 GB ordinary-default (load-confounded: base 327→366, cand 248→261) wall 25:26→14:31, CPU 72,708→62,809 s, exact pin/cmp. Gates/units pass (`route_lookahead` 23 checks incl. new refusals; `parallel_route_refine` 17 arms; `paged_parallel_construction_gate` 30; wide/paged/directory/capacity/guard); cargo 145 passed/5 failed same 5. 100 GB projection (no 100 GB run): Route ~1,190–1,340 s (0.73–0.82×, −290–440 s), full ~7,320–7,470 s, gap ~715–865 s vs 6,606 s; one-day NOT claimed. No token/XSTK2/A10/100 GB token/Pile/serving/scale claim; no push/merge.


## W114/W115 merged (bounded credits, operator-approved)

- **W114 merged (`4bafa8f9`):** Route K=3 stop histograms 12,336 B/lane charged + 2B/posting routing side array via bounded-window subdivision `ROUTE_TAG_WINDOW_BYTES=384 MiB`, inside existing ~1GiB credit; no 2GiB increase. 10GB Route-only refine wall 65.53->43.58s (0.665x), encode CPU 2069->901s (0.435x); exact 100MB/1GB/10GB pins/plans/artifacts; Route projected ~1,190–1,340s (full ~7,320–7,470s, gap~715–865s before W115). 100GB largest-parent tag fit remains to be certified at next gate; hard refusal `tag_credit` if over.
- **W115 merged (`7a483bf7`):** 1-bit key-group marker charged/refused at exact **707,355,168 B whole-pool** cap /2,763,107 B/lane; 10GB default CPU 77.6->69.7ks (0.898x), wall 1,352.6->962.1s (0.711x, load-confounded), grid_cpu0.810x, replay_expand0.444x; 1GB job-pipeline proxy CPU~0.990x (near neutral); exact pins/artifacts. Merged-main after both pins exact 100MB28.00s,1GB101.95s. Next W116 fresh combined 100GB gate.


## W116 failure + fix plan (2026-12-21)

- W116 clean 100GB gate failed closed by design at W114 `kind=tag_credit`: largest single parent 1,804,343,303 postings -> 3,608,686,606 B tags vs remaining credit 1,017,719,312 B; stop-hist credit passed; no output/pin; W115 marker not reached. Exact refusal receipt `one-day-combined-100g-w116/`.
- Fix (no credit increase): use W114 tag side array only when it fits current credit; otherwise fall back to unchanged exact pre-W114 resolve/route encode path for that parent/window. Keep stop hist; hard credit bounds; test fallback with synthetic/reduced-credit exact gates; then new combined100GB gate certifies W115 marker too.

## W117 receipt ready (2026-12-21)

- **W117 receipt ready (`988632c8` base, 2026-12-21):** `route-tag-fallback-w117`. Route per-parent exact fallback inside the existing ~1 GiB credit (no increase/2 GiB): per loaded window prefix, a parent uses the W114 2 B/posting tags only while cumulative `2×postings ≤ tag_budget = max(0, cap_w − look_stop_unit − tag_reserve)` with `tag_reserve = encoder_floor + window_growth_floor` (team 256: 57,568 + 63,111,312 = 63,168,880 B); otherwise `tag_kind=2` and the unchanged pre-W114 exact `resolve_spans`+witness encode path, with no tag allocation/writes. Stop-divergence histograms remain charged/active. Deterministic `tag_parents/fallback_parents/tag_windows/fallback_windows/tag_peak` counters plus `PFP_ROUTE_TAG_FALLBACK ... action=exact`; hard refusals retained for true over-credit conditions. Ordinary default exact 100 MB `ee8d83b1…`, 1 GB `5aa10bac…`, 10 GB `5f133df3…` pins (`cmp_rc=0`), plans `84dab417…`/`2cafff0f…`/`a25d7b66…`, ranges/trailers/columns and artifacts 16/16, 142/142, 512/512 identical to W114. W116 100 GB fit arithmetic: W116 window `tag_budget=947,710,112 B` ⇒ largest taggable parent 473,855,056 postings; the 1,804,343,303-posting parent (3.808×) now falls back exact instead of refusing, its 3.608 GB tags never allocated; stop-hist 3,158,016 B preserved. Reduced-credit fallback gates exact: projected 100 MB fixture `credit=4 MiB` all 15 parents/6 windows fallback (`tag_peak=0`, `credit_peak=4,139,520`); 1 GB full build `credit=8,388,608` all 11 parents/2 windows fallback (`tag_peak=0`, `credit_peak=8,267,776`) still pin `5aa10bac…` + 142/142 artifacts; 1 GB/10 GB Route-only fallback arms exact plans. Paired Route-only vs base `bf730027`: 1 GB 3 pairs refine 0.867→0.859 s (0.990×), encode CPU 3.820→3.830 s; 10 GB 2 pairs refine 28.086→27.938 s (0.995×), plan exact, counters identical + `tag_parents=173 fallback=0`. Gates Route/wide/paged/lookahead/guard pass (route_lookahead 23 checks, parallel 17/16, paged 30/30, wide 16/13, route 18/18, directory 18/18, capacity 8/8); C++ units pass; cargo 145 passed/5 failed same baseline; no new failures. No 100 GB run; projected Route ~1,200–1,360 s (full ~7,340–7,500 s, gap ~735–895 s vs 6,606 s) but one-day NOT claimed; fresh combined 100 GB gate still must certify Route completion and the W115 marker. No token/XSTK2/A10/100 GB token/Pile/serving/scale claim; no push/merge.


- **W117 merged (`5c567e7f`, 2026-12-21):** Route tag-array per-parent exact fallback within existing ~1GiB credit (no increase/2GiB); forced reduced-credit 1GB build all11parents/2windows fallback exact; 100MB/1GB/10GB pins/artifacts exact; W116 1.804B-posting parent falls back instead of tag_credit refusal; merged-main pins exact 100MB20.77s,1GB85.15s. W118 fresh combined100GB gate active to certify fallback+W115 marker.


- **W120 merged:** fixed A10 Tier-1 manifest `map.path` directory binding in `token_tokenizer.rs` (`collect_bound_input_paths` uses nested `map.seps.path` for A10, flat `map.path` for A3; fail-closed regular-file checks). A3 full mode-(a) parity exact, A10 manifest preflight exact; cargo 148 pass/5 pre-existing failures/0 new; guard raw370 effective0 unchanged. W119's mode-3 validated-build blocker remains recorded on W119's pre-fix base; after W119 completes, rerun bounded A10 mode-3 validated build on merged W120 as a follow-up. No A10/100GB gate claim from W120.


- **W119 A10 gate BLOCKED (blocker-only receipt merged):** no A10 container produced. Exact product blockers on pre-fix base eb6a7f89: (1) `symbol_expansion.rs` hardcoded `PFP_SCRATCH_BYTES=4GiB`; A10 needs 2,455,979,819×8=19.65GB naming workspace -> `pfp_parse P1 packed lower decode exceeds naming workspace`; (2) mode-3 A10 Tier1 `map.path` directory binding (fixed by merged W120). Calibration: A10 88-probe direct-scan oracle matches frozen Tier2 42/42 + depth40/40; A3/100MB order calibration exact; no mutation/guard effective0; caps not breached (RSS~48GB/scratch~9.8GB). W121 fixing naming workspace; then rerun full A10 gate on fixed binary.


- **W121 merged:** fixed A10 PFP naming workspace in `symbol_expansion.rs`: naming `max(1GiB,24*n)` capped64GiB fail-closed, scratch `max(4GiB,8*n)` capped32GB; corrected old arg semantics (1GiB naming vs4GiB scratch). A10 persisted Q.ids proof exact chain P1..P7/lifts (~34s; tail spill0; scratch peak14.27GB<32GB; P1 RSS41.6GiB), A3 logical69fb6de6/100MB39bf09c4 exact; tests150 pass/5 baseline. W122 fresh A10 10GB full gate on merged W120+W121 next.


- **W122 A10 10GB global XSTK2 gate on merged W120+W121 (base `c734a484`; receipt `a10-global-xstk2-gate-w122`; acceptance NOT claimed pending Emender review):** fresh clean release build from `c734a484` (build-time `dirty=false`, binary sha256 `c45636dd…`, embedded tool bundle id `e752e06e…` verified: MANIFEST git `c734a484`/dirty=false, source digest `d1a8f3b1…`, 49 files sha256-verified, `pfp_parse 77827c23…`/`pfp_lift bb8840e4…`). Four concurrent full 10GB `xsa token-build` runs rc=0 within all approved caps: **A** direct mode-2 k=0 (wall 6336.4 s), **B** direct mode-2 k=1048576 (5686.8 s), **C** direct mode-2 k=16777216 (5575.1 s), **D** mode-3 `--validate-against-tier1` read-only accepted A10 Tier-1 k=16777216 (5917.4 s); peak process-group tree RSS 76.2 GiB (A/B/C) / 82.3 GiB (D) vs 128 GiB cap; scratch peak 12.69 GB vs 32 GB; output 6.23 GB vs 8 GB; `caps_ok` all true, no breach/relaxation. All four containers: 1,606,585 docs / 2,454,373,233 tokens / N 2,455,979,819, one global TERM, SEP == doc_count, policy 2, no 2^30/shard_dir/per-shard TERM, global 64-bit tables/range bases (`global_base==row_start`, `global_run_base==ceil(row_start/64)`), span_binding `direct_bound_tokenizer`; logical index SHA `9b8e8748…` and logical members 2/3/32/33/34 identical across 0/1048576/16777216 (+mode3), nested ranges (0/2343/147), `global_sep_positions_sha256` identical, `TOKEN_BUILD_PLAN` identical except `exec_range_ranks`, build_provenance differs only `wavelet_chunks_total`. Mode-3 exact: `mode_a_validation` (12 bound inputs unchanged; `seps` = `pilemap10/seps.bin`, `map.path` dir not bound) exact vs accepted Tier-1 stream `81c17b4a…`/bits `44a5266a…`/counts `5c8c4f4b…`/docs `5329494d…`/manifest `15cf7a5c…`/raw `178f411b…`, `sequence_sha256 cf8535ca…` == independent verifier `bwt_inversion.sequence_sha256`; vs direct C only manifest (id 1) and 248 B span_binding (id 5, `tier1_manifest_sha256` slot only) differ. Independent verifier (W119, calibrated exact vs direct-SA oracle on A3 pin `69fb6de6…` and 100MB pin `39bf09c4…` this run): full wavelet decode + LF single n-cycle + all-N reconstruction == Tier-1 stream+SEP+TERM, all 38,374,685 SA samples checked, 38,374,684 sampled-rank pairs, all 2,455,979,818 adjacent rank pairs strictly ordered (max LCP 154,802), wall 459.0 s, RSS 44.7 GB; full A10 all-N direct-SA oracle not run (infeasible under caps; limit stated). W119 88 predeclared probes: direct-scan oracle over accepted Tier-1 stream exact vs frozen Tier-2 42/42 + depth40/40 + shallow/doc; product next-token/count/branch/query parity 0 bad on all 4 policies (1,400 records, v1 schema/accounting/no-TERM/SEP); direct-vs-Tier1-sidecar spans identical with direct sidecar counters 0 vs sidecar 54,761 rank calls; independent select1 span oracle 36,574 fields exact; 42/42 refusals pass; no mutation; guard raw `61a640ab…` byte-identical to W120/W121 baseline (by_class iii 370) with effective_forbidden 0 under existing narrow W104 baseline exception. Honest costs: query open validation 38.0–39.5 s, next/count/branch ~39 s, max command RSS 12.49 GB (<128 GiB); direct mode-2 `--op query` spans use on-demand doc re-tokenization (21.2–21.3 min per invocation; 15,148 docs/709M tokens); mode-3 validated container is not direct-bound and its `query` requires the read-only accepted A10 Tier-1 sidecar (58.1 s; direct invocation refusal `TOKEN_INDEX_SPAN_SOURCE_REQUIRED` preserved in `logs/failed_attempt_027_…`, harness-only fix, no product change). Approval-artifact note: approval `tokenizer.json_sha256` string is 62 hex chars (truncated copy); canonical `18e309ad…dca7526bf6300` used from Tier-1 manifest/file. No 100GB token run; no A100 Tier1 dependency; no G4/Pile/serving/scale claim; no A10 acceptance claim pending review.

- **W122 A10 10GB gate ACCEPTED scoped (2026-12-22; `emender_review_w122.json`):** Emender accepts W122 as a **bounded A10 global gate (10GB only)**: four full 10GB builds rc=0 within caps (out 6.23 GB < 8 GB; scratch 12.69 GB < 32 GB; peak RSS 76.2–82.3 GiB < 128 GiB; wall 5,575–6,336 s < 21,600 s), identical logical SHA `9b8e8748…` across range policies 0/1048576/16777216 + mode3, global one TERM/SEP=docs, N 2,455,979,819, no shards/2^30; mode3 exact vs accepted A10 Tier1; Tier2 read-only 42/42; depth 40/40; 88 direct-scan probes; direct vs Tier1 spans equal; 42/42 refusals; no mutation; guard raw370/effective0 under W104 exception; independent verifier accepted as bounded A10 order verification with stated limit that full direct all-N SA was not run. Direct mode2 query cost 21.2–21.3 min/86-pattern invocation acknowledged honestly (no serving claim); W119 truncated tokenizer-sha metadata note harmless (canonical `18e309ad…` matches manifest/file; approval file unedited). Scope: A10 10GB only; no product/source edit; no 100GB/Pile/serving/scale/G4 claim; Tier1/Tier2 read-only unchanged.
- **W123 bounded 100GB design/preflight lane OPEN (2026-12-22; no 100GB build authorized):** before any 100GB token run, require bounded-memory/streaming design+preflight (W97 option1/direct mode2) meeting provisional caps **XSTK2 ≤80 GB, scratch/order+metadata ≤256 GB, peak RSS ≤256 GiB, wall ≤24 h**, sidecar-free independent streaming exact global oracle pre-registered/calibrated vs A3/A10 frozen oracles with predeclared pattern set/hash, one global TERM/SEP/no shards, Tier2 oracle_only/no mutation, no 100GB Tier2/G4. Separate operator go-ahead required before actual 100GB build.
- **W123 bounded 100GB design + preflight complete (design/preflight only; base `0b61319c`; receipt `gates/receipts/architecture-b/token-space-index/bounded-100gb-design-preflight-w123/`; doc `docs/bounded-100gb-xstk2-design-w123.md`; no 100GB build authorized/launched):** read-only asset verification (100GB raw 100,000,000,000 B sha `de79fe96…` re-verified; pilemap100 D 16,119,767 seps/meta/MANIFEST; tokenizer `18e309ad…`/`61ee5d65…`/vocab `865b2fe9…` via pinned `tokenizers 0.22.2`; frozen A3/A10 oracles read-only); projections tokens ~24,543,732,330, N ~24,559,852,098, XSTK2 62.31 GB (0.779× 80 GB cap). Current engine quantified and fail-closed at 100GB (naming workspace 24N = 589.44 GB > 64 GiB cap, scratch 8N = 196.48 GB > 32 GB cap; linear A10 tree RSS 817.84 GB = 2.975× 256 GiB cap; `run_pfp_chain` allocates `index_order_tape()` before the budget refusal) with unit tests passing. Bounded streaming design per stage (S1 streaming tokenize->3B packed tape + reverse Q; S2 fixed-credit PFP parse/lift with charged external tails; S3 streaming stable MSD distribution expansion preserving position-sorted groups + sequential BWT/SA emit; S4 streaming 17-level wavelet; S5 streaming pack/publish; streaming query open): design scratch peak 209.14 GB (0.817× cap), 32 GiB/stage RSS credit (projected tree <=96 GiB), wall projection 32,368 s (0.375× 86,400 s), query open RSS 62.56 GB (<= build cap; open validation ~384 s; direct `--op query` spans re-tokenize on demand — A10 measured 21.2–21.3 min/invocation; no serving claim). Sidecar-free independent streaming exact global oracle (`gates/token_space_stream_oracle_w123.py`) pre-registered with 122-pattern set (canonical `ad58040e…`, ids file `d3139b30…`) and calibrated read-only vs frozen Tier-2: A3 122/122 + accepted A3 17-bit stream sha `90aa05fe…`; A10 122/122 vs frozen Tier-2 + accepted Tier-1 stream `81c17b4a…`/counts `5c8c4f4b…`/tokens 2,454,373,233 (wall 170.3 s @96 workers, child RSS 1.8 GB); oracle not run on 100GB. Guard raw `61a640ab…` unchanged (iii 370, effective 0 under W104 exception), design confirmation `TOKEN_SPACE_INDEX_CONFIRMATION_VALID`, product source unchanged, Tier2 oracle_only/no mutation, no 100GB output/container; receipt MANIFEST 32 files verified. **The 100GB build is NOT authorized/launched; bounded kernels remain design-only; separate operator go-ahead still required.** No 100GB acceptance/readiness-to-run/G4/Pile/serving/scale claim; no push/merge.
- **W123 design/preflight ACCEPTED as pre-build prerequisite (2026-12-22; `emender_review_w123.json`):** Emender accepts the bounded 100GB design + read-only preflight (canonical raw path correction `/mnt/nvme1n1/...`, projections within provisional caps, fail-closed current-engine analysis, oracle pre-registration/calibration 122/122 A3+A10, Tier2 oracle_only/no mutation, guard effective0, no 100GB output) as satisfying the pre-build prerequisite only. **Actual 100GB build remains NOT authorized.** Emender approves opening/launching a separate bounded-kernel implementation lane (no actual 100GB build/container yet) to implement S0–S5 fixed-credit streaming + charged-budget-before-allocation + fail-closed thresholds, preserving one global SymbolTape, one TERM/SEP/no shards, exact v1 schema/accounting, range invariance, XSTK1/SXI2 refusals, and byte SXI2 pins unchanged; required regressions after implementation: A3 + A10 + 100MB/1GB byte pins + A10 10GB single direct-mode2 rebuild matching W122 logical digest/query answers under caps, nvme2/nvme1 scratch (not `/tmp`), guard effective0 preserved. Actual 100GB build still requires passing those regressions + 100GB preflight/oracle plan acceptance + separate operator go-ahead; no G4/Pile/serving/scale claim.
- **W124 bounded-kernel implementation lane OPEN (2026-12-22):** implement the accepted S0–S5 fixed-credit streaming/charged-budget/fail-closed kernels in product code and run the required regression gates (A3, A10, 100MB/1GB byte pins, A10 10GB single direct-mode2 rebuild matching W122 logical digest/query answers under caps), using nvme2/nvme1 scratch only; NO actual 100GB build/container; no 100GB Tier2/G4; no product claim beyond accepted regression scope.
