# One-day roadmap tracker (live punch list)

**Status date:** 2026-12-21, after W105 merge (`main 073c8eab`).  
**Target:** full ordinary-default 100 GB byte `xsa build` ≤ **6,606 s (1:50:06)**.  
**Rules:** ordinary default path only; no hidden flags/fallbacks; exact pins are binding;
record loadavg/contention; no 100 GB token build; no serving/scale claim from small runs.

## Current scoreboard

| Milestone | 100 GB wall | vs 6,606 s budget | State |
|---|---:|---:|---|
| W92 ordinary-default baseline | **8,549 s (2:22:29)** | **1.294×**, gap ~1,943 s | measured |
| W105 Wires+Run optimization | projected **7.84–8.04 ks** | **1.19–1.22×**, gap ~1.2–1.4 ks | merged, 10 GB paired + exact pins; projection only until next 100 GB gate |
| W106 prep/vocab | active | target ~250–350 s | lane running |
| Next combined 100 GB gate | pending | must be ≤6,606 s | after safe wins |

## Stage ledger (W92 100 GB baseline)

| Stage | W92 time | Current/planned action | Lane/status |
|---|---:|---|---|
| Prep | **1,633 s** (parse 400, lift 385, **vocab 662**, finalize 93) | profile 1/10 GB; reduce vocab/root-census/writer + parse/lift/finalize; target ≥15–20% | **W106 active** |
| View | 193 s | keep/fold into band-local work; low priority for one-day wall | later |
| Route | **1,730 s** | profile/root-refine CPU and encoding work; target ~200–300 s | next after W106 |
| **Wires+Run** | **4,272 s** (stream 4,122 s, 0.984 occupancy) | W105 merged: 10 GB pair Wires+Run 844.6→735.7 s (-12.9%), projected ~3.57–3.77 ks; next seams are GridAccum/seam work + sink/child-tee chain | W105 done; follow-up in tail/sink lane |
| Fold | 286 s | overlap/spill/tail parallelism | tail/sink lane |
| Assembly | 361 s | already improved by direct m1 W84/W91; reduce remaining tail | tail/sink lane |
| Post-tail | **815 s** | profile serial cleanup/hash/finalize; overlap or remove work | tail/sink lane |

The next full 100 GB gate must measure all stages together; no stage projection is a
replacement for the combined gate.

## Active and queued lanes

1. **W106 — prep/vocab optimization (active, worktree `28d00b8f…`)**  
   Ordinary-default prep only. Profile 1 GB/10 GB, reduce vocab and residual
   parse/lift/finalize work, exact 100 MB/1 GB/10 GB pins. No flags, no alternate paths.
2. **W107 — Route optimization (queued)**  
   Target Route 1,730 s / +18% CPU caveat from W92. Preserve exact range/fragment bytes,
   100 MB/1 GB/10 GB pins; no broad rewrite.
3. **W108 — tail + sink/child-chain optimization (queued)**  
   Target fold 286 + assembly 361 + post-tail 815 s, plus W105's remaining Wires
   GridAccum/seam and per-range `FragRowSink`/child tee chain. Overlap where exact,
   remove redundant work; bounded credits.
4. **W109 — fresh combined 100 GB ordinary-default gate (queued)**  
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
