# One-day roadmap tracker (live punch list)

**Status date:** 2026-12-21, after W107 receipt (base `main 84297524`, pending merge).  
**Target:** full ordinary-default 100 GB byte `xsa build` ≤ **6,606 s (1:50:06)**.  
**Rules:** ordinary default path only; no hidden flags/fallbacks; exact pins are binding;
record loadavg/contention; no 100 GB token build; no serving/scale claim from small runs.

## Current scoreboard

| Milestone | 100 GB wall | vs 6,606 s budget | State |
|---|---:|---:|---|
| W92 ordinary-default baseline | **8,549 s (2:22:29)** | **1.294×**, gap ~1,943 s | measured |
| W105 Wires+Run optimization | projected **7.84–8.04 ks** | **1.19–1.22×**, gap ~1.2–1.4 ks | merged, 10 GB paired + exact pins; projection only until next 100 GB gate |
| W106 prep/vocab | prep 10GB 148.3→82.2 s; projected 100GB prep ~1.32–1.48 ks | save ~150–315 s | merged; exact pins |
| W107 Route | 10GB refine 34.39→31.95 s (0.929×); projected Route ~1.60–1.635 ks | save ~95–130 s | merged; exact pins |
| W107 Route | 10GB Route-only refine 34.39→31.95 s (0.929x), decode/encode CPU -7.6%/-6.1%; projected 100GB Route **~1.60–1.64 ks** (0.925–0.945x) | save ~95–130 s | receipt `route-opt-w107`; exact pins/plans; pending merge |
| Next combined 100 GB gate | pending | must be ≤6,606 s | after safe wins |

## Stage ledger (W92 100 GB baseline)

| Stage | W92 time | Current/planned action | Lane/status |
|---|---:|---|---|
| Prep | **1,633 s** (parse 400, lift 385, **vocab 662**, finalize 93) | W106 merged: 10GB prep 148.3→82.2 s, vocab 93.5→30.6 s, lift 0.668×; projected prep ~1.32–1.48 ks | W106 done |
| View | 193 s | keep/fold into band-local work; low priority for one-day wall | later |
| Route | **1,730 s** | W107 receipt: bounded resolve memo (22.3% same-rank reuse) + encode LPT ordering; 10GB refine 0.929x, projected ~1.60–1.64 ks; remaining work is random column lookups + mapped sink writes | receipt ready; pending merge |
| **Wires+Run** | **4,272 s** (stream 4,122 s, 0.984 occupancy) | W105 merged: 10 GB pair Wires+Run 844.6→735.7 s (-12.9%), projected ~3.57–3.77 ks; next seams are GridAccum/seam work + sink/child-tee chain | W105 done; follow-up in tail/sink lane |
| Fold | 286 s | overlap/spill/tail parallelism | tail/sink lane |
| Assembly | 361 s | already improved by direct m1 W84/W91; reduce remaining tail | tail/sink lane |
| Post-tail | **815 s** | profile serial cleanup/hash/finalize; overlap or remove work | tail/sink lane |

The next full 100 GB gate must measure all stages together; no stage projection is a
replacement for the combined gate.

## Active and queued lanes

1. **W107 — Route optimization (receipt ready, pending merge)**    
   Receipt `gates/receipts/pfp-scale/route-opt-w107/`: exact 100 MB/1 GB/10 GB pins,
   plans and columns; paired 1 GB/10 GB Route-only arms (refine 0.889x/0.929x);
   projected Route ~1.60–1.64 ks (save ~95–130 s). Residual Route cost is per-posting
   random column lookups and mapped sink writes; removing the second encode resolve
   pass needs an approved bounded routing-side-array credit design.
  
   Target fold 286 + assembly 361 + post-tail 815 s, plus W105's remaining Wires
   GridAccum/seam and per-range `FragRowSink`/child tee chain. Overlap where exact,
   remove redundant work; bounded credits.
2. **W109 — fresh combined 100 GB ordinary-default gate (queued)**  
   Required after safe wins. Verify all canonical pins, range/context invariants,
   direct m1, work/output disk, RSS, and load-adjusted timing. Stop/report NO-GO if
   above 6,606 s; do not relax gates or claim one-day from projections.

## Separate tracks (not part of the immediate one-day wall sequence)

- **Disk target (~4.6–5.4× Pile):** W86/W87/W94 band-local core is lab evidence; production
  wiring of inline rank events into `pfp_lift`/rank and band-local fold is still needed.
  W92 work disk 70.64 GB + output 69.15 GB; current ledger target remains open.
- **One-path / guard debt:** token path uses the generic SymbolTape engine after W104;
  byte `xsa build` still uses the existing SXI2/range-native stack. Full byte
  generalization (OPT-W102-A) and cleanup of the 370 pre-existing raw guard hits are
  separate follow-up lanes. The operator-approved narrow baseline exception stays
  scoped to W104 A3 acceptance only.
- **A10 / 100 GB token readiness:** Emender requested a bounded A10 global XSTK2 gate
  plan/readiness report before any 100 GB token build. Assets are inventoried; plan
  is pending. No A10/100 GB token build is authorized.

## Where the history lives

- This file: live priorities and current scoreboard.
- `ONE_DAY_PLAN.md`: original one-day architecture/target and historical append log.
- `docs/remaining-work-plan.md`: detailed lane history/receipts; append-only.


- **W107 merged (`9feaec0a`, 2026-12-21):** Route resolve SpanMemo + deterministic source-count encode job ordering; 10GB Route refine 34.39→31.95 s (0.929×), decode/encode CPU -7.6%/-6.1%; exact 100MB/1GB/10GB pins and plan hashes; merged-main pins exact 100MB 28.19 s, 1GB 122.14 s. Gap after W105/W106/W107 ~0.9–1.1 ks. W108 tail/sink/child-chain active next.
