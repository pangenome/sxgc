# Remaining-work plan after W47

Status: working plan, 2026-12-18. Main baseline: `b23d330e` (W47 merged).
This plan is subordinate to `TAPE_VISION.md`, `MACHINE_LAW.md`,
`ONE_DAY_PLAN.md`, and `docs/build-parallelism-plan.md`. Byte identity and the
container pins in `gates/receipts/pfp-scale/PINS.md` are non-negotiable.

## Default policy (hard rule)

**The current W47 fast stack is NOT the default `xsa build` path and must not
become default merely because it is faster.** Every W47/W48+ optimization is
behind a private compile gate (`XSA_BUILD_ONE_EXPANSION_PROTOTYPE`,
`XSA_BUILD_PARALLEL_ROUTE_REFINE`, `XSA_BUILD_COMPRESSED_CHI_CHUNKS`,
`XSA_BUILD_PAGED_ROUTE_DIRECTORY`, `XSA_BUILD_WIDE_LANE_ACCOUNTING`, repair
ledger, lexical-superband/shape-directory/rank-cache research gates). A normal
build compiles all of them off; the default binary ignores their runtime env
names and emits no `PFP_WIDE_LANE_POLICY` / `PFP_ROUTE_CONSTRUCTION_POLICY`
lines. `xsa/tests/default_fast_stack_guard.py` enforces the opt-in source
shape and the absence of runtime auto-enable in the shipped route selector;
existing accepted receipts (W46 `default-ignored-100m`, `gated-off-100m`)
record the exact behavior of default and gate-off builds.

**Operator ruling: no rollback.** The shipped ordinary `xsa build` default is
and remains the fast PFP + boundary-fragment range-native production route
(without the W47 experimental gates). The legacy row pipe is only explicit
opt-out/control, not a rollback target. The W47/W48+ fast stack is faster but
is still private-gated and must not be promoted to default merely on speed;
promotion waits for the full exact one-day/Pile gates and explicit operator
approval.

## Baseline (W47 full 100 GB, width 256, five private gates)

Exact pin `312958d1...` / 69,146,841,904 B, external `cmp_rc=0`, 512/512
contexts `text_at_calls=0`, no spool, one Route build, one row expansion.

| quantity | W47 | one-day budget 6,606 s |
|---|---:|---:|
| GNU wall | 12,145 s (1.8385x) | 6,606 s |
| Route build | 2,969 s | |
| Wires | 4,205 s | |
| Run/replay | 3,461 s | |
| Wires+Run | 7,666 s | 1.1605x entire budget |
| Plan | 42.8 s | |
| Assembly / hash | 717.8 + 48.2 s | |
| Fold | 305.3 s | |
| Group hash/verify | 14.3 s | |
| Post-helper tail | 1,087 s | |
| CPU / avg cores / max RSS | 1,368,193 s / 112.65 / 445.8 GiB | |
| work disk + output | 114.31 + 69.15 = 183.46 GB at 100 GB | |

The remaining problem has three parts: (1) one-day wall on the current wide
two-pass stack, (2) disk at Pile scale, and (3) lexical-superband scale-out /
distributed execution. They are tracked separately below.

## Lane map and ownership

One writer per worktree; workers commit receipt/code on isolated branches and
do not push/merge. Only one full 100 GB gate at a time. Every timing receipt
records load average, configured width, CPU/wall, occupancy, RSS/PSS, working
disk and output, and exact pins. Heavy gates must not share scratch or overlap
without a recorded reason.

### Track A — one-day wall on the current wide two-pass stack

- **W48 — Route occupancy and work reduction.** Profile W47 Route
  (view/route/refine/root/encode, 222,429 CPU-s / 2,969 s = ~75 avg cores at
  L=256) and cut wall toward <=1,500 s at 100 GB equivalent. Work on parallel
  construction/refinement occupancy, root plan/encode, lookahead/refine
  scheduling, and bounded credits, preserving exact plans/output. Proof:
  100 MB/1 GB exact pins, 10 GB plan-only/full exact where applicable, no
  100 GB run unless an isolated decided gate. Receipt under
  `boundary-fragment/route-occupancy-w48/`.
- **W49 — Wires+Run overlap and lane occupancy.** Wires (4,205 s) and Run
  (3,461 s) currently run as serial phases although production ranges are
  independent boundary fragments; each has low occupancy at points. Prototype
  bounded streaming/scheduling overlap and load balance so a range's replay
  can start as soon as its scan finishes, or split worker pools safely. Target
  Wires+Run <=5,000 s at 100 GB with exact fragments/container and bounded
  per-lane memory. Proof: 100 MB/1 GB exact pins, range/order/expand counters,
  no spool, 10 GB where affordable; no 100 GB until a decided gate. Receipt
  `boundary-fragment/wires-run-overlap-w49/`.
- **W50 — Single-order / carry-independent fragment schema.** W47 still
  performs duplicate order work in scan and replay (`order_s` ~320k + 311k
  CPU-s; retained 0/512). W40/W41/W42/W43 proved fused order-once exact but
  carry-ordered ranges have a serial floor, while the carry-independent
  fragment schema was rejected as unbounded for m11 if all local tails are
  kept. Produce an exact design + bounded prototype (small/100 MB) that makes
  per-range fused order-once execution parallel without a whole-range carry
  chain: specify exact global run/row base, m11 sample/strata, m12/m13 repair,
  chi/chunks/tail and boundary handling; prove size bound and refusals. Do not
  adopt a spool. Proof: exact 100 MB/1 GB fixtures/seams and core Lean
  invariant where clean. Receipt `boundary-fragment/carry-independent-fragments-w50/`.
- **W51 — Assembly/fold/hash and final-member direct streaming.** Post-helper
  tail is 1,087 s (assembly 718 s, fold 305 s, hash 48 s) plus 14 s group
  hash; make assembly/fold/storage-order writes and hash overlap where safe,
  remove avoidable final reads/writes, and report direct-final encoding disk
  savings. Small exact gates first; no 100 GB run unless needed. Receipt
  `boundary-fragment/direct-assembly-w51/`.

### Track B — disk and superband scale-out

- **W52 — 1 GB full superband exact pin and metadata compaction.** W33 proved
  the full 12-band 100 MB canonical container exact; W39 compacted selections
  9.17x and added a sparse rank-cache page index, but aggregate local metadata
  is still ~100x global View scratch and the 1 GB full pin is unrun. Run the
  full 1 GB multi-superband pin (`5aa10bac...`) with W39 compact selections
  and shared rank cache, measure selections/cache/aggregate local metadata/
  working disk/occupancy, and prototype the next metadata reduction (shared
  per-band rank records/RMQ or bounded local index) needed for 10 GB/100 GB.
  Proof: 100 MB pin unchanged, 1 GB exact full container + member/stitch/chi/
  tail checks, no spools, disk ledger. Receipt `lexical-superband/1g-full-w52/`.
- **W53 — Pile disk ledger and superband-local direct assembly.** Reconcile
  the W47 full 100 GB disk ledger including raw/columns/View/postings/work/
  output (why measured working set is ~643 GB = 6.43x while work+output is
  183 GB), and quantify the Pile projection against the <=8x hard bound and
  ~4.6-5.4x target. Design/quantify superband-local scratch lifetimes,
  direct final member encoding, compact selections/cache, input-column
  placement across nvme1/nvme2, and removal of global View/postings at Pile
  scale. Produce a concrete accounting table and an implementation seam; do
  not delete accepted artifacts. Receipt `disk/pile-ledger-w53/`.
- **W54 — Distributed lexical-superband worker protocol (design + private
  prototype).** Define coordinator shape census/band plan, local band workers
  using local View/Route/Emit and local scratch, small ordered carry/stitch
  chain, distributed m1/chi/chunks/tail/member reduction, refusal/resume
  ownership; start with multi-process single-host prototype at 100 MB and
  report whether shared-FS/object staging is required. No cluster/scale claim
  without an actual multi-worker measurement. Receipt
  `lexical-superband/distributed-protocol-w54/`.

### Track C — product policy, gates and invariants

- **W55 — staged default-activation policy and control isolation.** Catalogue
  all private gates currently required for W47 (one-expansion, compressed
  chunks, parallel Route/lookahead, paged directory/construction, wide
  accounting), isolate W45 manual controls vs W46 adaptive accounting with
  paired lanes, and define a staged promotion order with exact gate
  prerequisites and named refusal/fallback behavior. Default activation stays
  NO-GO until full exact gates and Pile qualification; no hidden env gate and
  no second product surface. Receipt `activation/policy-w55/`.
- **Cross-cutting:** every code milestone runs `cargo test --release --locked`,
  relevant `xsa/tests/*.py`, sanitizers where applicable, Lean build +
  `#print axioms` for new mathematical invariants, fresh scratch, and records
  all exact pins (100 MB `ee8d83b1...`, 1 GB `5aa10bac...`, 10 GB
  `5f133df3...`, 100 GB `312958d1...`). Keep Emender/Tier-2 frozen and no
  G4/serving/scale authorization.

## Dependency / sequencing

1. Run W48 + W49 + W50 + W52 + W53 in parallel on disjoint worktrees and
   non-conflicting CPU/scratch windows; no full 100 GB gate beside another.
2. Integrate exact small/10 GB wins; re-run the exact rung ladder (100 MB, 1 GB,
   10 GB) after each accepted merge.
3. When Wires+Run+Route projected total is <=6,606 s, run one fresh full 100 GB
   wide gate and verify all pins/contracts/disk.
4. W52/W53/W54 supply the Pile disk and distributed architecture; one-day on
   one 256-vCPU host is not a Pile launch by itself.
5. W55 promotion decision after the selected stack passes the full gate ladder
   and Pile qualification; ordinary `xsa build` default remains PFP range-native
   as currently shipped until then.

## Stop conditions

- A lane stops and reports by name if byte identity fails, a refusal cannot be
  bounded/declared, memory/disk exceeds the declared budget, or a result would
  require a spool/row-equivalent artifact.
- No lane claims a quiet-window performance headline from a contended run;
  record load and concurrent builds in every receipt.

## Lane status (updated after W50/W53)

- **W50 complete (`335a9f1b`, merged `0be59d76`)** — carry-independent
  `XSCFRG01` fragment schema + exact prototype: all global carry outputs except
  m11 sampled tails are derivable at assembly; m11 phase is O(1) per range;
  all-tail retention refused (251 GB at 100 GB); fixture/selftest/open-seam
  exact vs canonical 100 MB pin; production single-order phase pipeline is
  the follow-up wiring.
- **W53 complete (`447472f9`, merged `893791c1`)** — exact W47 disk ledger:
  actual lifetime peak 557.2 GB at Route = 5.57x, end assembly 503.3 GB =
  5.03x; Pile baseline union 9.959 TB = 7.615x; single-path target 4.72x/4.63x
  union by band-local execution + direct m1 staging + compact carry + bounded
  chi fan-in. Next seam S3 direct final m1/m11/m12/m13 staging folded into the
  one W47 emitter/assembler.
- **W56 active (`4e59e5ae...`)** — promote W47 stack unconditional default,
  no private fast gates/flags, adaptive geometry max lanes256, ordinary
  `xsa build` only production path.
- **W48/W49/W52 active** — Route occupancy, Wires+Run overlap, 1 GB full
  superband+metadata compaction; all steered to improve the same single path
  with no new flags/alternate builder.
