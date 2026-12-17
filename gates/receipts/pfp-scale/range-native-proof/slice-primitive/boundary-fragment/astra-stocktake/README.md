# Astra-max architecture stocktake (main 5cae8d72, 100 GB gate in progress)

Four read-only Astra-max lanes (native `openai-codex/gpt-6.3-astra`) reviewed
ONE_DAY_PLAN, M1-M5 receipts, source and the live 100 GB stage logs.

## Seven-step execution ladder (from ONE_DAY_PLAN §§190-229)

1. Instrument before optimizing.
2. Delete the row-forward funnel (already no row files; now bound descriptor
   microjobs/retention and artifact memory).
3. Make Route construction range-decomposable.
4. Parallelize vocab by source and target ranges.
5. Parallelize final container construction.
6. Overlap stages with bounded queues and incremental commit.
7. Choose L from measured scaling, last.

The implementation march is Steps 0-5 (oracle, rows, parallel rows, eliminate
row spool, parallel typed scan/name, measure); M1-M5 are milestones inside this
program, not a substitute for the seven-step program.

## Key evidence from the live 100 GB gate

- 100 GB helper completed 512/512 scans and replays: 100,000,000,000 rows,
  84,966,237,833 descriptors, 31,381,597,694 runs; **0 retained / 512
  oversized** at 1 GiB/lane; helper wall **19,182.51 s**, Route+View
  **8,555.62 s** at 20.19 average cores, Wires 4,559.52 s, replay 5,920.91 s;
  helper cumulative writes 2.363 TB; RSS 255,066,504 KiB.
- Range scan/replay busy lanes are ~95% active; the large serial loss is
  Route/View (31.5% of L64) and whole-build work. Second descriptor order costs
  ~2,572 s at 64 lanes.
- One-day Pile requires 15.16M input positions/s end-to-end (<=6,595 s for
  100 GB equivalent). Current helper alone used 730,445 CPU-s vs 422,107 CPU-s
  max for 64 fully busy cores; needs >=2.91x wall and >=2.16x work reduction at
  80% L64 before front/assembly, and Route processing at depth >=616 needs a
  major redesign.
- Working disk at 100 GB helper ~800 GB (chi 193.5 GB, fragments 66.8 GB,
  writer groups 54.7 GB unused by final assembler, m15 duplicated 18.5 GB in
  context tails); Pile projection far beyond current free scratch. Redundant
  artifacts and quadratic journal/carry copies must go before raising range
  counts.
- Exact chi theory result: a bounded per-column **first-touch multiset
  transducer** exists for the raw witness multiset consumed by m5, removing
  chi's mathematical requirement for the second row expansion; candidate
  tags/deferred emissions are O(256) summary words. Ordered emission history
  still needs more than constant state, but m5 sorts/dedups. m11 global
  run-grid sampling remains a separate obstacle; descriptor census/prepass or
  sparse anchors must be proven before production one-expansion.
- Route design: decouple construction target from execution arena; shared
  immutable plan/paged directory; bounded multiway heavy-prefix partitioning
  with first-divergence lookahead; exact fixed-grant plan-only ladder 1/2/4 GiB
  before Pile; larger fixed grants are controls, not a Pile solution.
- Pile disk/occupancy design: chi-only writer, single m15/shared context map,
  remove discarded row echo, incremental immutable journal records and
  bounded/parallel group hashing, compact sorted chi chunks, sliding bounded
  retained microbatch credits (rather than simply raising K), and bounded
  context/fold fanout.

## Split

- Astra-design/theory: bounded first-touch chi transducer proof and m11 grid
  census; Route multiway/shared-plan layout; global microjob/carry/sidechain
  protocol; incremental commit/crash contract.
- Standard implementation: instrumentation/accounting first; chi-only writer,
  m15 once/context echo removal; incremental journal/parallel hashing; cost
  dispatch; plus the explicit chi transducer shadow prototype and fixed-grant
  plan-only ladder once designs are frozen.

## Reports

- `01_stocktake_seven_step_ladder.md`
- `02_chi_multiset_transducer_theory.md`
- `03_route_capacity_scaling.md`
- `04_pile_disk_occupancy.md`
