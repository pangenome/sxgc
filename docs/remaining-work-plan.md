# Remaining-work plan after W47

> **Note (XSTK3 product switch):** this is an append-only historical work
> log. Current token format/spec is `docs/xstk3-token-virtual-end-format.md`;
> old XSTK2 pins and W104/W103/W119+ token gates are historical evidence only.


> **Live one-day punch list:** see [`one-day-roadmap.md`](one-day-roadmap.md) for the
> current scoreboard, active lane, and queued order. This file is the append-only
> detailed history/receipts log.

Status: working plan, 2026-12-19. Main baseline: `f972adf0` (W48 Route encode
read staging, W50 carry-free prototype, W49 Wires|Run overlap merged on W47);
W56 promotion lane promotes the W47/W48/W49 fast stack to the unconditional
default.
This plan is subordinate to `TAPE_VISION.md`, `MACHINE_LAW.md`,
`ONE_DAY_PLAN.md`, and `docs/build-parallelism-plan.md`. Byte identity and the
container pins in `gates/receipts/pfp-scale/PINS.md` are non-negotiable.

## Default policy (hard rule, W56 operator ruling)

**The W47 (<4 h 100 GB) fast stack IS the unconditional default and ONLY
production `xsa build` path.** The operator ruled: "we just ran 100gb in less
than 4 hours. I WANT THAT VERSION TO BE THE ONLY BUILD TYPE WE DO AND UPDATES
HERE TO IMPROVE IT BUT NOT BE GATED BY SOME FLAG." Future optimizations improve
this default; they do not return to opt-in or gated shipping.

- The five W47 compile gates (`ONE_EXPANSION_PROTOTYPE`,
  `PFP_PARALLEL_ROUTE_REFINE`, `PFP_COMPRESSED_CHI_CHUNKS`,
  `PFP_PAGED_ROUTE_DIRECTORY`, `PFP_WIDE_LANE_ACCOUNTING`) are unconditional in
  the ordinary build; `build_tools.py`/`build.rs` carry no opt-in env check.
- Their runtime behavior is on with no env: one-expansion grid/chi path,
  compressed chi chunks, parallel Route refine with lookahead default L=128
  (G=3, bins=513; bounded explicit tuning controls only) with W48 encode read
  staging active inside that unchanged path, W49 bounded Wires|Run overlap and
  parallel grid certificate active by default on the all-oversize regime,
  paged Route directory/construction, and W46 wide-lane accounting (adaptive
  frontier/page/work, pool=team). Stale disable/invalid env values refuse by
  name rather than silently disabling the stack.
- Fused W40-W43 env prototypes (`ONE_EXPANSION_FUSED_OVERSIZE`/
  `ONE_EXPANSION_FUSED_MULTIRANGE`) remain OFF and refuse as a wide-policy
  conflict; they are not the build type.
- The ordinary raw path is the adaptive W47 geometry: `groups =
  clamp(n / 6_250_000, 1, 512)`, `workers = clamp(max(4, groups), 1,
  min(affinity, 256))` without `-j`, `lanes = min(groups, workers,
  min(affinity, 256))`, `grant <= 1 GiB/lane`, target request `clamp((n+1)/100,
  1 MiB, 100,000,000)` then capacity-clamped to 3/4 slots. Small archives stay
  small; 100 GB on 256 vCPUs selects 512 groups / 256 workers / 256 lanes.
- The legacy/raw fallback is retired as a product build type:
  `XSA_BUILD_RANGE_FRAGMENTS=0` is gone, and raw `--shards/--scanners/
  --consumers`, `--range-summaries`, `--naming=typed`, and explicit
  `XSA_M20_LOOKUPS` are refused by name. Only the non-raw compatibility
  adapters (`--agc`, `--dataset`, `--input FILE|DIR`) retain the row pipe.
- `xsa/tests/default_fast_stack_guard.py` enforces the unconditional default
  promotion, not opt-in; the W56 receipt is
  `gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/default-w47-promotion-w56/`.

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
- **W49 — Wires+Run overlap and lane occupancy.** Merged at `f972adf0` and
  promoted as unconditional default by W56: bounded Wires|Run streaming
  overlap and the parallel one-expansion grid certificate run with no env gate
  on the all-oversize regime (`PFP_WIRES_RUN_POLICY ... default_activation=
  ACTIVE`); non-oversize/unsupported arms retain the exact two-pass schedule.
  Remaining work: lower the Wires+Run projection further and qualify Pile scale
  in a later lane. Receipt `boundary-fragment/wires-run-overlap-w49/`.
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

- **W55 — staged default-activation policy and control isolation.** Superseded
  by the W56 operator ruling: the W47 five-gate stack is promoted to the
  unconditional default and only production build type; W55 policy/control
  work folds into the W56 promotion receipt (`default-w47-promotion-w56/`) and
  the guard (`xsa/tests/default_fast_stack_guard.py`).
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
5. W56 promotes the W47 fast stack to the unconditional default production
   build path; subsequent lanes improve that default without adding opt-in
   gates. The parent launches the fresh default full-100 GB gate after merge.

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

## Promotion / completed lanes update

- **W48 complete (`7cea9314`, merged `5345e958`)** — lookahead Route encode
  read staging; 10 GB refine-encode occupancy 37.1->149.9 avg cores, encode
  wall 47.3->30.6 s, exact pins/plan.
- **W49 complete (`affc06a7`, merged `f972adf0`)** — bounded Wires|Run streaming
  overlap + parallel grid certificate; 1 GB wide256 all-oversize Wires+Run
  66.6->50.8 s (0.762x), occupancy 0.898, exact pins/artifacts.
- **W56 complete (`609bc704`/`1e3170e9`, merged `0158eb7a`)** — W47/W48/W49
  stack promoted to unconditional default raw `xsa build` path; no private
  compile/runtime gates; adaptive geometry max lanes256; 100 MB/1 GB default
  pins exact; raw legacy fallback retired. **W57 fresh ordinary default full
  100 GB exact gate is the pending confirmation.**
- **W52 complete (`98f82e5f`, merged `ea986f1e`)** — full 1 GB lexical-superband
  pin exact (`5aa10bac...`, 23 bands, rows 1,000,000,666, runs 368,036,627,
  7/7 stitched members chi/tail exact); compact shared metadata store cuts
  1 GB retained metadata 2.971 GB vs 97.137 GB (32.7x; 21.5x with shared store)
  and 100 MB 194.7 MB vs 5.827 GB (29.9x), rank_map 686.7->21.2 s at 1 GB;
  superband remains a disk/scaling prototype, not a separate default builder.
- **W57 complete (`ca19073d`, merged `9cdcb880`)** — fresh unconditional ordinary-default full 100 GB exact gate: rc0, pin `312958d1...`/69,146,841,904 B, external cmp0, pland2c1b61d/trailer identical; groups512/workers256/lanes256, exact W47 plan/all512 chunks; 512/512 contexts zero, journal v4/chi-only/tail-v2, no spool; full ordinary wall 4:22:52 (15,773 s, 100.76 avg cores, maxRSS437 GiB) including 3,957.7 s parse/vocab/columns setup; range-fragment portion 11,815.3 s (0.9728x W47 range-only); full pipeline 2.388x one-day budget. Default promotion is now exact at 100 GB. Next: prep/vocab/columns 3,958 s, assembly tail1,358 s, Wires+Run7,616 s, Route2,763 s.

## Online tape-machine investigation (W58/W59)

Operator hypothesis (worth a deeper look now): run PFP online over the raw
corpus (and recursively over the resulting ID stream) rather than
materializing parse/columns and then building global View/postings; collect
radix bins/superband selections and compact rank metadata directly. Key
contract reminder: radix bins/superbands are contiguous intervals of complete
finite **byte-keys** from `(type_id, off)` suffix bytes (weight freq[type_id],
occurrence-rank group head..after_head), never vocab type IDs; offsets of one
type may split across bands, and the byte-key radix directory (W30) is keyed
by vocab phrase bytes.

- **W58 — streaming PFP / recursive tape machine prototype + accounting.**
  Determine what can be emitted online from a sequential raw PFP scan (and
  recursive scans over ID streams) without storing parse.u64/inverse/
  phrases.ref; dictionary/type resolution pass count; online recursive
  PFP/rank lift feasibility; exact fixture/first-slice prototype and
  bytes/passes/wall/CPU/RSS accounting vs current prep/columns/View.
- **W59 — online radix-bin/superband key and rank-metadata selection.**
  Prototype emitting radix-bin/superband shape/weight/rank counts and compact
  rank metadata directly from a streaming PFP/type stream without global
  View/postings; verify byte-key mapping `(type_id,off)->vocab suffix bytes`,
  equal-key closure/open-middle/final boundaries, W30/W52 equivalence, and
  measure disk/pass/occupancy accounting.

These are research/prototype lanes inside the single-build direction: no
alternate default builder, no new product gate/flags, no 100 GB runs.

## Online tape-machine findings (W58/W59 complete)

- **W58 (`7b4746d3`, merged `16238320`)** — sequential online PFP + dictionary
  naming reproduces current vocab/phrases.ref/parse.u64 exactly on fixture and
  100MB; online root radix census from vocab+typemeta exact (18889 root buckets,
  9 bands, full key digest) with 1.6MiB anon and no View/postings; level-2
  trigger starts exact; recursive lift inverse byte-identical. Compact
  typemeta + packed width(k)/width(m) tape/inverse projects structural columns
  218.37GB -> 151.67-159.92GB at100GB (-58 to -67GB), W53 target4.717x ->
  4.050x (linear Pile 3.964x). Vocab obligatory (117.97GB); 3 raw page sweeps
  remain; full refined posting partition162GB not removed; one-day unproven.
- **W59 (`d1ea45d1`, merged `5d9a9e28`)** — lab-only online radix/superband
  selector and rank-metadata prototype exact vs W30/W33/W35/W52 at fixture,
  100MB, 1GB. Census bucket fixed1.05MB, online peak5.2/6.4MiB; all12/23
  XSBANDS2 selections SHA-equal; equal-key closure/offset splits exact
  (98.30%/98.92% of types have offsets split across bands with shared
  head/freq groups); 100MB/1GB XSRKMC01 rank caches byte-identical; minimal
  shared rank store 4 fields saves24.5% (109.4GB at100GB/1.431TB Pile).
  **Accounting correction:** per-band independent rank closure repeats almost
  the whole type universe (1GB per-band closure 17.95GB; 64-band minimal window
  ~45.9GB, 12.2x W53's assumed3.755GB). A shared minimal occurrence-rank store
  (109.4GB at100GB) or bounded rank-chunk access is required; W53 target union
  becomes ~581GB =5.81x at100GB (still under8x hard bound, above4.6x target).
  Selection window 5.684GB avg at64x40M =1.53x W53 assumed3.713GB. Next:
  streamed rank-page writer + shared/paged rank store accounting, online
  census/selection folded into PFP naming/rank stage, no separate builder/gate.

## W60 compact parse representation (complete, fleet step 1)

- **W60 landed on the default path (base `17d37a83`)** — versioned compact
  columns replace the headerless u64/24 B encoding with no flag or legacy
  route. `typemeta` (`XSCTYP01`, 64 B header + packed `width(n)` stride +
  `width(m)` frequency + terminal id) replaces 24 B `phrases.ref`;
  `parse.u64` (`XSCIDS01`, 64 B header + packed `width(k)` IDs) and `inverse`
  (`XSCINV01`, 64 B header + packed `width(m)` ranks) replace the u64 columns;
  `vocab` and `histogram` remain. `parse`, `stream_rank`, `pfp_lift`,
  `raw_rank_view64::View`, `rows`, `range_native`, `forward`, `range_fragment`
  and the journal/identity checks consume and refuse only the compact
  magics; old `phrases.ref`/headerless columns refuse by name. Measured
  100 MB pin `ee8d83b1...` and 1 GB pin `5aa10bac...` exact; columns 100 MB
  `253,742,277 -> 185,348,212 B` and 1 GB `2,460,192,105 -> 1,800,533,545 B`
  (0.732x), contexts zero, no spool, journal v4/chi-only/tail-v2. Route root
  census now iterates vocab+typemeta (`source=dictionary_typemeta`) without
  View head/rank columns; View/rank columns and full refined postings remain
  necessary for row emission. Receipt
  `gates/receipts/pfp-scale/range-native-proof/slice-primitive/online-tape-machine/compact-parse-w60/`.

## Fleet after W58/W59 (W60-W65)

- **W60 — compact parse representation production seam (W58 step 1).** Compact
  typemeta + packed width(k)/width(m) tape/inverse + dictionary-only root
  radix census in the default parse/rank/Route path; no flags, exact
  100MB/1GB/10GB; preserve vocab.
- **W61 — streamed shared rank store + online selection writer (W59 step 2).**
  Extend lab prototype to streamed XSRKMC01 page writer (no materialized
  records/groups), shared minimal rank store accounting/window correction,
  exact 100MB/1GB W33/W52 parity; no product gate/builder change.
- **W62 — W50 job-level single-order phase pipeline production wiring (step 3).**
  Order each job once in bounded lane arena, derive grid/phase, expand same
  slots once; replace duplicate scan+replay work in default range path; no
  flags, exact 100MB/1GB/10GB.
- **W63 — direct assembly + bounded fan-in (W53 S3/S4, step 4a).** Fold
  direct final m1 streaming/final-format m11/m12/m13 staging and compact carry
  ledger, bounded chi/tail fan-in for >64 bands; exact 100MB/1GB and synthetic
  fan-in; no flags.
- **W64 — prep/vocab/lift optimization (step 5a, after W60 merge).** Bounded
  adaptive prep team on the raw default path (cap 32; explicit `-j` and legacy
  keep their widths), parallel resident/bucket vocab gather and source sort,
  and concurrent receipt/identity file hashing; no flags, exact 100MB/1GB.
- **W65 — Route root/refine occupancy (step 5b).** Improve root-encode lane
  credit and refine decode/encode occupancy; exact pins/plan; no flags.

- **W61 complete (`ad595683`, merged `f4f6fe00`)** — streamed canonical
  XSRKMC01 writer exact vs W35/W52/W59 at fixture/100MB/1GB; 1GB VmHWM
  185,840 KiB vs W59 5,626,444 KiB (30.3x lower); 12/12 and 23/23 XSBANDS2
  SHA-equal; 2 occurrence passes; rank-chunk/64-bit addressing (Pile chunk
  directory2.54MB+leaf10.49MB vs dense166.28GB). **Field-width correction:**
  canonical field_bytes_for uses8B when n/m/k>=2^32; 100GB minimal shared store
  is218.52GB uniform8B or162.26GB mixed, Pile2.858TB (not W59 1.431TB). W53
  target becomes690.23GB=6.90x uniform /633.97GB=6.34x mixed at100GB,
  8.915TB=6.82x Pile; still <8x hard bound, above4.6-5.4x target. 64MiB raw
  page cache at1GB costs23.4M loads/96GB/~49s; production needs bounded raw
  window/inline LCE. Fold into PFP naming/rank stage; no new builder/flags.

- **W63 complete (`6da191b0`, merged HEAD)** — bounded direct-assembly first
  slice: fragment v2 m11/m12 final-format staging (halves m11/m12 fragment
  bytes; -4.168GB at100GB projection), bounded chi FdCache64 + nested
  merge-tree fan-in64, bounded 16-worker tail-v2 fold/direct FoldAcc; exact
  100MB16/128-band pins ee8d83b1 and 1GB142 pin5aa10bac, 28 refusals/resume,
  no spool. Remaining S3: direct final m1 streaming/m13 24B staging, default
  compact carry, Pile accumulator-spill/argv bound.

- **W60 complete (`d95dcd7a`, merged HEAD)** — compact parse representation on
  default path: XSCIDS01 packed parse tape, XSCINV01 packed inverse, XSCTYP01
  typemeta replaces 24B phrases.ref; explicit legacy column refusal by magic/
  name; dictionary_typemeta Route root census without View head/rank columns.
  Exact100MB/1GB pins ee8d83b1/5aa10bac; columns 100MB 253.74->185.35MB
  (0.7305x), 1GB 2.460->1.801GB (0.7319x), 10GB 23.599->17.536GB (0.7431x);
  10GB plan d126dae1 exact; contexts zero/no spool. View/rank columns and full
  refined postings still required for emission; recursive ID parse/lift bucket
  transient details documented. No 10GB full/100GB run.

- **W65 complete (`cf559101`, merged HEAD)** — Route occupancy/work reduction
  on default path: deterministic chunked EF subrange decode, staged output
  encode with bounded MemSink/balanced batches, serial witness sampling,
  dynamic encode_stripes; no flags/gates. Exact 100MB/1GB pins and 10GB plan
  a25d7b66. Paired 10GB plan: Route 120.95->103.15s (-14.7%), refine decode
  23.69->17.19s (-27.5%), refine encode 33.07->20.68s (-37.5%), witness
  -75.6%, syscw -41.1%, CPU -12.6%, RSS +17MB. 100GB Route projection
  2763->~2045s (-26%; conservative 2050-2200s); root encode remains 89/256
  lanes; one-day still blocked by Wires+Run.

- **W62 complete (`3115895d`/`e6dbbf6f`, merged HEAD)** — job-level single-order
  run-grid phase pipeline in default all-oversize range path: order each job
  once into bounded shared slot pool, derive GridAccum/LocalWireSummary/phase,
  compose carry/run-base, expand same slots once via bounded TeamRowPipe into
  existing FragRowSink/writer; exact 100MB/1GB default pins, 100MB all-oversize
  146/146 artifacts byte-identical W56, 1GB all-oversize exact pin, 10GB plan
  a25d7b66; VERIFY_WIRES_EXACT, W50 selftest/journal/refusals pass. 100MB/1GB
  oversize arm shows ~1.30x CPU overhead of tile/pipe/merge vs retained path;
  pool peak retention at100GB upper bound~135.8GB; 100GB Wires+Run directional
  projection5.0-6.0k (0.66-0.79x W57) but full100GB gate pending; no full10GB.

## Combined verification and prep (W64/W66)

- **W66 — fresh ordinary-default full 100 GB exact gate** on merged main
  (W60 compact parse + W62 single-order + W63 direct-assembly slice + W65
  Route occupancy). Receipt-only; verify pin `312958d1...`/69,146,841,904 B,
  contexts/journal/no spool, phase timings vs W57, load/RSS/disk.
- **W64 — prep/vocab/lift optimization** on the compact-column default path:
  reduce the 3,958 s prep (parse columns 1,108 s, lift/inverse 1,499 s, vocab
  986 s, finalize 365 s) without flags/new builder; exact 100MB/1GB, 10GB prep
  or plan only if affordable; no 100GB.
- **W64 complete (worktree commit; merged pending)** — bounded adaptive prep
  team (groups clamp(n/6.25MB,1,512), cap 32/affinity; explicit -j/legacy
  unchanged), two-pass atomic-claim parallel resident vocab + bucket start scan
  + grouped parallel bucket writer, and concurrent receipt/identity hashing;
  compact headers/pins/journal/refusals unchanged. Exact 100MB pin `ee8d83b1`
  and 1GB pin `5aa10bac`, contexts 16/16 & 142/142 zero, no spool, identity
  shas equal W60. Clean 1GB prep stages 13.70->5.63 s (0.41x), 1GB full default
  raw-to-prepared 17.56->8.18 s (0.466x, contended by W66), bucket writer 1GB
  15.28->7.43 s (0.49x), 100MB prep 1.23->0.66 s (0.54x); all stage SHAs
  exact. Lift remains expand-bound (1GB w4/w32 89.4/89.6 s), so 100GB prep
  projection is conservative ~2.55 ks (2.3-2.8 ks, 0.58-0.71x W57) with
  unchanged floors (expand 739 s, route+count 207 s, vocab Phase A/C, raw
  hash). No 10GB/100GB run. Receipt
  `gates/receipts/pfp-scale/range-native-proof/slice-primitive/online-tape-machine/prep-w64/`.

- **W64 complete (`f0df53e4`, merged HEAD)** — bounded adaptive prep team
  (range group formula cap32/affinity; explicit -j unchanged), parallel vocab
  gather/bucket writer, concurrent receipt/input hashing, concise HSA exact.
  Exact100MB/1GB pins ee8d83b1/5aa10bac; clean stage prep 100MB1.23->0.66s
  (0.54x),1GB13.70->5.63s(0.41x), forced bucket1GB15.28->7.43s(0.49x), stage
  SHAs equal; full1GB contended raw-to-prepared17.56->8.18s exact pin. Prep
  projection~2.55ks (2.3-2.8ks,0.58-0.71x W57); lift expand ~739s remains.
  Parallel in-place packed rewrite rejected unsafe; serial retained.

- **W66 blocker (`f291c14a`, merged HEAD)** — ordinary default full100GB gate
  aborted at5,111s (decision B) before output: W60 compact lift page sizing
  uses lower tape width lw=4 => pages3,106,772 vs Scatter need6,213,544;
  half slab => ~50% evictions/~3.13TB flush+reload per wave; lift64m unfinished
  wave1. Explicit PIDs killed, out empty, no production edits, no output/pin
  claim; clean identity bin789290dd/bundle4536153a. Fix lane W68 launched.

- **W67 complete (`eaf0232d`, merged `be834b5e`)** — Architecture B current-main
  confirmation and xsa-native token-field experiment: fresh build binary
  7fd3595b from main0f7ce42a (xsa/src unchanged from47dc4785); A3 20/20+5/5
  refusals, A10 81/81+3/3 refusals fresh; no mutation22 paths; no code gaps;
  versioned next-token schema `sxgc-arch-b-token-view-next-token-schema-v1`;
  JSONL batch startup-once/fail-closed; 16-depth A10 experiment exact; exact
  budget refusals named; design_confirmation_w67.json file0528ce59/canonical
  5309dfd2, md1e7d2019; Emender STATUS_ACCEPTANCE e18781a0/52a5fdc0 read-only
  bound. Confirmation hash DM'd to Emender for final binding; no expanded scope.

- **W68 complete (`3235c19f`, merged HEAD)** — fix W60 compact-lift page slab
  regression: separate lower_pages vs id_pages (100GB width4 3,106,772 ->
  6,213,544 IdPages/slab25.50GB), price whole slab 8n, forced incomplete slab
  refuses explicitly, bucket packed writes charged, slab evictions/reloads
  diagnostics. Exact 100MB/1GB pins; forced-descent100MB slab_complete1
  evictions0; 1GB direct lift 95.83s->10.11s(w4)/8.51s(w32), rchar/wchar35x
  lower, zero evictions/reloads, inverse exact3fef67bd. 100GB lift projection
  ~1.13ks; fresh combined default100GB gate W69 next.

## Small-scale parallel lanes during W69 full gate

- **W70 — W53 S3 sequel:** direct final m1 streaming into the container and
  m13 final-format (24 B) staging with <=256 code streams/stride patch;
  exact100MB/1GB/128-band; no flags/no100GB.
- **W71 — lift expand parallelization:** prep floor (W64 100GB lift expand
  ~739s; 1GB expand ~85s serial); deterministic exact parallel expand;
  exact inverse/pins100MB/1GB; no100GB.
- **W72 — compact carry ledger default:** promote one compact per-band state +
  append-only ledger/remove full.g/chi-carry/writer-carry duplicates; exact
  pins/refusals/resume at100MB/1GB; preserve semantic cap rules; no flags.
- **W73 — Pile-scale bounded tail-v2 fold:** accumulator spilling and bounded
  tail-list transport/argv for >64 bands, exact trailer; synthetic 128/512-band
  and 100MB/1GB; no100GB.

- **W71 complete (`041ee8ba`, merged HEAD)** — parallel expand/scatter on
  complete resident lift slab: per-range fixed mass-prefix ranks, direct
  ordinal scatter on complete slab, deterministic post-join errors, bucket path
  single-writer. Exact100MB/1GB pins + direct inverses c39cba9b/3fef67bd;
  slab evictions/reloads0; 1GB lift expand 4.287->0.838s(w4)/3.958->0.322s(w32),
  total8.764->5.498s/7.104->3.792s (0.54x/0.45x W68). 100GB projection expand
  ~74-185s (central148s vs739s), lift internal ~0.54ks, prep ~1.96ks. No full100GB.

- **W73 complete (`217f48d4`, merged HEAD)** — bounded exact tail-v2 fold:
  declared accumulator credit/spilling (1GiB default; build passes grant),
  spill cleanup assertions, bounded tail-list transport (no argv at Pile
  projection 32,698), <=16 workers, named credit/overflow/list/refusal checks.
  Exact 100MB128/1GB142 pins and trailer20b8b5ec; synthetic128/512/2500/32698
  folds exact with spills; 1GB no-spill/forced-spill exact; 1GB credit refusal
  root need415,911,784. Top-level merge still needs both operands resident;
  hidden internal list/credit options only, public build no flags; no100GB.

- **W72 complete (`21d66737`, merged HEAD)** — compact ROWLEDG1 carry/ledger
  unconditional default; removes full.g/chi-carry/writer-carry duplicates,
  transient child carries unlinked; resume replay exact; policy default
  ROWLEDG1 v2 compact-chi-only (2^32 prefix/local1,048,576), legacy caps
  unchanged. Exact100MB16/128 pins ee8d83b1 and1GB142 pin5aa10bac; 38/38
  resume refusals; carry bytes eliminated100MBg16 2.48MB(19.6x)/g128
  108.5MB(102.7x)/1GB142 156.9MB(133.6x); W47100GB projection2.237GB(29.25GB
  Pile). In-memory ledger32B/entry; missing-group resume extra scan; no100GB.

- **W70 complete (`4e3bd639`, merged HEAD)** — fragment v3 m13 final-format
  24B per-code staging (<=256 append streams, stride patch, 6KB per-fragment
  dir), bounded m1 complete-block direct finalization (no bit concat/re-encode
  for 1024-run interior blocks; 37,726/37,614/359,269 direct blocks at
  100MB/128/1GB; seam blocks only buffered). Exact pins100MB16/128,1GB142;
  member m1/m13 hashes identical; m13 fragment bytes -9.92MB 100MB/-88.4MB
  1GB; projections -6.888GB 100GB/-90.09GB Pile; full emitter-to-container m1
  streaming still pending architecture/order.

- **W69 complete (`7279bce8`, merged HEAD)** — fresh ordinary-default full100GB
  exact gate on main5ee3889a: rc0, pin312958d1/69,146,841,904B, cmp0, plan/ranges/
  trailer/all512 chi identical W57/W47; contexts512/512 zero, journal v4/
  chi-only/tail-v2, no spool. Wall3:45:16(13,517s)=0.857xW57(-2,256s)=2.046x
  one-day; prep3,704s(parse556,id/lift1492,vocab1462,finalize194); range9,812s
  (View199,Route2,124,Wires+Run5,752,fold275,assemble1,394,post-tail1,854);
  CPU873,283s/64.61avgcores,RSS450.7GB,PSS451.1GB,work110.1GB. W68 lift slab
  complete evictions0 waves1,348s; W62 order once/Wires+Run0.755x; W65 Route
  0.769x; W63 assembly regressed1.634x(XSA_CHI_UNION_EXTERNAL count382s/encode
  283s); W64 vocab regressed1.482x; W65 encode occupancy75cores. Followups
  W74/W75; W70-73 merged after W69 binary so another full gate later.

## W69 regression follow-ups (W74/W75)

- **W74 — bounded chi-union assembly regression fix.** W69 100GB assembly
  1,394s vs W57 853s (+541); XSA_CHI_UNION_EXTERNAL count382s vs37, encode283s
  vs79. Profile 100MB/1GB/142-band/512-window paths, optimize bounded
  FD/cursor/merge-tree windowing without removing bounds; exact members/pins.
- **W75 — W64 prep/vocab and W60/W65 root-census regression profile/fix.**
  W69 vocab1,462s vs W57986 (W64 projected550); root census39s vs15.
  Reproduce 100MB/1GB/10GB prep/plan under recorded load, isolate contention
  vs real regression, fix bounded exact default path; no100GB.

- **W74 complete (`825fd5b6`, merged HEAD)** — fix W63 bounded chi-union
  regression: indexed FdCache stable path ids/O(1) LRU/syscalls outside lock,
  flat bounded MergeTreeCursor/hole heap, cursor block credit half allowance
  capped8KB; exact100MB16/128 &1GB142 pins, 68/68 &572/572 artifact parity,
  all members equal, 39 refusals/resume; synthetic512-leaf/64-window exact
  profile173.2->44.7s (3.88x) with FDpeak64; 100GB assembly projection
  1,394->~900s (band850-950s) vs W57853 (+5%); no100GB rerun.

- **W75 complete (`a4742fe7`, merged HEAD)** — fix W64 vocab and W60/W65 root
  census regressions: forced-bucket duplicate serial offsets pass removed;
  single-target direct MAP_SHARED payload write (no 134GB spool/118GB tile
  roundtrip); parallel root-census frequency thresholds. Exact100MB/1GB pins
  and10GB plans a25d7b66/d126dae1; vocab10GB130.33->66.53->39.51s(0.303x W60/
  0.594x W64 pre-fix); root census10GB 2.898->0.799s(0.276x; 0.59x W57;
  0.206x View census); 100GB vocab projection~870s(0.59x W69), root~8-15s.
  View serial census~35-39s remains; no100GB.

## Architecture B token-space index design (W77)

Operator direction: explore a token-order index built directly from an accepted
Tier-1 tokenizer sidecar/tokenizer+corpus, so exact token-space histograms can
be queried at all depths without byte-occurrence enumeration. Design-only first;
no prototype/build/xsa edit until design confirmation. Requirements:
- input binds accepted Tier-1 sidecar/tokenizer hash, 17-bit token IDs, doc
  table/boundaries; no silent re-tokenization; canonical byte container and
  token-space container remain separate artifacts.
- token alphabet 0..100277, SEP=100278/TERM=100279, explicit doc/no-cross;
  token-order suffixient/χ/suffix-link/LCP structure, 64-bit token offsets/doc
  token starts, tokenizer/corpus hash binding; exact full histograms/support at
  all depths, no sample/shortlist/enumeration fallback.
- versioned token-space container format not overloading SXI2; token queries
  compatible with `sxgc-arch-b-token-view-next-token-schema-v1`; byte↔token via
  Tier-1.
- A3-first then A10 parity gates at depths1..16; full hist/support/status/SEP/
  doc boundaries; build time/peak RSS/storage and query latency/RSS; honest
  comparison vs frozen 29GB/3.7h A10 Tier2 baseline; optional derived index.
- no Tier1/Tier2/container mutation, no G4/100GB/Pile/serving/scale claim; report
  honestly if xsa token build is not fast/compact enough.

- **W77 design complete (`af3273d6`, merged HEAD)** — design-only token-space
  index: XSTK1 container distinct from SXI2, token-order cyclic BWT/FM/wavelet
  core (17-level,512-bit rank checkpoints, per-shard C table, SA samples stride64,
  doc starts), reversed-shard orientation forward pattern via reverse(P),
  document-disjoint greedy2^30 shards, one virtual TERM per shard
  N=tokens+docs+shard_count; no token-chi in v1 core (χ23.48GB atA10 omitted),
  defined token LCP/suffix-link/suffixient-χ semantics; Tier1-only input/no
  retokenization; exact v1 schema JSONL compatibility; A3→A10 gate/cost plan
  vs frozen29.33GB/3.71h baseline; core projections A10 5.88GB vs29.33GB; 9
  open questions Q1-Q9 for Emender/operator. Design doc
  docs/architecture-b-token-index-design.md; receipt
  token-index-design-w77/design_confirmation.json file0e07a932/canonical
  1a6d5b4f. No prototype/build/xsa edit.

- **W77b design complete (`a108c267`, merged HEAD)** — local same-machine
  token-order pipeline revision: distinct `xsa token-build` modes
  (a) exact built-in tokenizer validated token-for-token vs local Tier1
  (b) accepted locally built Tier1 sidecar; same-pass local streaming/hash
  binding optional local `--emit-tier1/--refresh-tier1` (operator-owned local
  dir; Emender owns accepted sidecars; no sidecar v2/no cross-machine
  transfer); deterministic greedy2^30 shards; Q1-Q9 resolved; new Q10
  (built-in tokenizer impl identity/hash rule) and Q11 (local Tier1 artifact
  acceptance/validation authority). Design doc216ea93e, confirmation
  local_pipeline file5ec67693/canonical32a80daa; prior W77 bound unchanged.

## Token-space index prototype authorized (W78A/W78B)

Operator authorized a bounded A3-first prototype after W77b/W77c design
confirmation (Q1-Q11 resolved). W78A: XSTK1 container + token-order
BWT/FM/wavelet core + `xsa token-build` mode (b) accepted local Tier1 sidecar
+ `xsa token-view --token-index`, exact A3 parity/refusals/cost/queries, no
SXI2 change/flags; W78B: mode (a) exact built-in tokenizer component with
explicit implementation identity/hash binding (prefer pinned tokenizers0.22.2
or Q10-compliant native), token-for-token A3 Tier1 validation and frozen
edge-case/refusal fixtures. No A10 run yet, no Tier1/Tier2/container mutation,
no G4/100GB/Pile/serving/scale/generation/task; design boundaries retained.

## Parallel build-efficiency lanes (W79-W81)

- **W79 — Route root/refine encode occupancy.** W69 Route2,124s: root
  encode391s at ~62cores (89/256 lanes; same-inode write serialization),
  refine encode933s at ~75cores. Redesign bounded root-encode payload
  staging/team width and refine encode occupancy, exact plans/pins; small
  gates/10GB plan; no100GB.
- **W80 — View census + parse root-scatter efficiency.** W75 notes View serial
  compact-typemeta census~35-39s at100GB and parse root_s178s at32workers vs
  61s W57 at4; parallelize/prefault exact bounded; 100MB/1GB/10GB plan;
  exact pins/plans; no100GB.
- **W81 — W62 single-order Wires+Run overhead.** W62 exact order once but
  tile/pipe/merge CPU overhead ~1.30x vs retained at1GB; Wires+Run5,752s
  dominant in W69. Reduce bounded scheduling/packet/merge/sink overhead, exact
  pins/artifacts; 100MB/1GB/128-band; no100GB.

- **W78B complete (`97894afe`, merged HEAD)** — mode(a) exact built-in
  tokenizer component with pinned `tokenizers=0.22.2` onig binding, Q10
  implementation identity/hash (lock checksum/source/composite/artifact),
  token-for-token A3 validation: all2209 docs/833594 tokens,17bit stream SHA
  equal, boundary bits SHA equal, counts equal, SEP2209/TERM1/n835804 exact,
  edge suite6 cases44docs9700tokens +32 refusals; wall1.802s/RSS224544KiB;
  no mutation. Integration seam for W78A: BuiltinTokenizer/validate_against_tier1/
  ShardSequenceBuilder; no emit/refresh-tier1; no A10 run.

- **W78A complete (`44b36fbd`)** — A3-first XSTK1 token-space prototype core
  (`xsa token-build` modes (b) tier1-sidecar and (a) builtin-tokenizer using the
  W78B component; `xsa token-view --token-index` exclusive source selector with
  exact v1 schema/zero byte counters/index stderr counters; 520B header
  correction and 72B directory entry folded-reserved note; no token-chi v1
  core; atomic .partial publish/resume/no overwrite). A3 gate: 38/38 patterns
  exact (report+canonical+framing+depth1..16+SEP/doc probes), 33/33 named
  refusals, 22-path no mutation, XSTW1/XSTS1 payloads byte-equal to frozen A3
  Tier-2 payloads, mode (a)/(b) core members identical, byte SXI2 sources/tests/
  pins unchanged. XSTK1 2,834,128B (vs frozen 8,723,133B, χ=0), mode (b) build
  0.34s/48.6MB RSS, mode (a) 2.74s/131MB RSS, query cold mean 0.0458ms (38
  patterns, loadavg ~161/182/227 recorded). Receipt
  `gates/receipts/architecture-b/token-index-prototype-w78a/`. No A10/100GB
  run; emit/refresh-tier1 deferred; no Tier1/Tier2/container mutation.

- **W78A complete (`44b36fbd`/receipt commit, merged HEAD)** — A3 token-space
  prototype: XSTK1 container2,834,128B vs frozen A3 8,723,133B (χ0), both
  local modes (b) tier1-sidecar and (a) builtin-tokenizer integrating W78B;
  token-order cyclic BWT/FM/wavelet17/rank512/SA64, shard2^30, docs u64;
  `xsa token-build` + `xsa token-view --token-index`; exact v1 schema/SEP/TERM;
  38/38 A3 patterns exact incl depths1..16, 33/33 refusals, 22-path no mutation,
  XSTW1/XSTS1 payloads byte-equal frozen A3, both modes core members identical;
  mode(b) build0.339-0.391s/48.5MB, mode(a)2.737-2.745s/129-131MB; query cold
  mean0.0458ms/warm0.0425ms/startup37.5ms/RSS13.7MB; byte SXI2 unchanged.
  Mode(a) currently buffers shard sequences (streaming needed for A10); emit/
  refresh-tier1 deferred; no A10/100GB run/gate; A10 requires separate auth.

- **W79 complete (`80d3fb96`, merged HEAD)** — Route encode mapped
  MAP_SHARED payload writes + adaptive encoder rung (100GB root89->256 lanes/
  rung512->128/array1.063->0.796GB); refine encode removes W65 output arena/
  reused source arena; exact pins100MB/1GB/10GB plans. Paired10GB plan Route
  174.75->139.19s(0.797x), root encode68.75->51.76s(0.753x), refine encode
  36.82->28.73s(0.780x), syscw3.446M->120, wchar22.66GB->60.5MB, minflt-31.6%,
  credit_peak-21.4%; RSS23.86->35.13GB(+11.27GB; 100GB projection+110-120GB);
  128CPU reduced arm oversubscription/regression noted; 100GB Route projection
  ~1700-1950s vs2124s; no100GB.

- **W80 complete (`84b21a08`, merged HEAD)** — parallel View compact-typemeta
  census (O(team) chunk sums/prefix/head bitmap exact refusals) + parse root
  scatter capped8 lanes (`root_workers=`). Exact100MB/1GB pins &10GB plans d126/
  a25, compact column hashes equal; View census10GB5.137->0.681s(0.133x; plans
  d1260.639/a25 0.267s), parse root10GB14.70->4.15s(0.282x;1GB1.033->0.463s);
  prefault rejected; 100GB projection~3-8s census/~50-75s parse root. No100GB.

- **W81 complete (merged HEAD)** — W62 single-order overhead reductions: tile
  grain1536->8192 (tiles-81%), Q4/K4096 pipe with lock-release/bulk sink,
  split cvs/notify_one, direct DerivedWires merge, adaptive expand team up to
  256; fixed latent slot-reuse race with generation barrier/copied locals.
  Exact100MB16/128,1GB142/160/256 pins and W62 baseline artifact parity
  82/82,802/802,2562/2562; verify-wires/units/journal/refusals pass. 100MB
  stream wall-6.9%;1GB pipeline160 CPU-10.3/-12.7%, stream wall-12.1/-14.0%;
  wide256 avgcores+29.3%, stream wall-4.0%; RSS+0.2-0.8%; pipe bound<=92.3MB
  at256. 100GB projection Wires+Run3.4-4.6k(0.59-0.79x W69), full11.2-12.3k
  (1.69-1.86x budget); no100GB.

- **W76 complete (`945a15a8`, merged HEAD)** — fresh ordinary-default full100GB
  exact gate on W70-W75 stack: rc0 pin312958d1/69,146,841,904B cmp0, plan/ranges/
  trailer/all512 chi identical W57; contexts512 zero/journal v4/chi-only/
  tail-v2/no spool. Wall3:32:28(12,748s)=0.943xW69(-769s)/0.808xW57=1.930x
  one-day; CPU961,112s/75.39avgcores,RSS461.7GiB. Prep2,070s(0.559xW69):
  parse553,lift683,vocab631(0.432xW69),finalize203; W71 lift541(0.401xW69)
  expand83(0.092x); Route2,525(root census5.37); Wires+Run6,767; fold295;
  assembly812(0.582xW69); post-tail1,272. W70 fragment55.74GB(-6.9GB); W72
  compact carries only4.27MB; W73 list transport argv0; W74 chi count60.6/
  encode115.3; work disk101.0GB(-9.14GB). Route/Wires regressions vsW69
  confounded by load peak507.86. One-day still1.93x. W79-81 merged after W76;
  next W82 combined gate.

- **W82 active** — fresh combined default full100GB exact gate on main41ddabf5
  (W70-W76 + W79/W80/W81).
- **W83 — updated Pile disk ledger + next direct-m1/band-local decision.**
  Recompute exact W76 100GB disk ledger after W60 compact columns/W70 m13/
  W72 carries/W73 fold/W75 vocab/root/W79 Route changes, reconcile W53 target
  with W59/W61 shared rank-store field-width correction, and design/prototype
  the next bounded direct-m1 emitter-to-container streaming or band-local
  postings seam; no100GB/Tier1-Tier2 mutation.

- **W83 complete (`185d4e43`, merged HEAD)** — updated W76 disk ledger:
  work+output170.155GB, columns161.981GB, View74.364GB, postings162.447GB;
  100GB union671.007GB=6.710x, Pile9.043TB=6.914x linear columns /9.785TB=
  7.482x old floor; lifetime peak500.852GB=5.0085x/Pile6.817TB5.212x linear
  (7.560TB5.780x floor); inside8x by1.29x/0.518x floor, above4.6-5.4 by
  1.31x/2.08x Pile. W53 target amendment with rank store: no-store4.101x/4.031x;
  uniform6.286x/6.216x; mixed5.723x (Pile6.216x). Next seam direct final m1
  streaming removes30.367GB 100GB/397.17GB Pile (post-seam6.406x/7.178x floor;
  ordered emitter+seam buffers+growable extent, design/model only C++ not impl);
  then inline occurrence routing/band-local postings/View removal. Placement:
  W76 columns on nvme1 hits87-99% Pile; place inputs/columns nvme2. No100GB/Pile run.

- **W82 complete (merged HEAD)** — fresh ordinary-default full100GB exact gate
  on main41ddabf5 (W70-W76+W79-W81+W78): rc0 pin312958d1/69,146,841,904B cmp0,
  plan/ranges/trailer/all512 chi/columns identical W76/W57; contexts512 zero/
  journal v4/chi-only/tail-v2/no spool. Wall3:05:01(11,102s)=0.871xW76(-1,646s)/
  0.704xW57=1.681x one-day; CPU895,103s/80.63avgcores,RSS461.6GiB,work101.0GB.
  Prep1,953s(0.943xW76); range9,149s; Route2,019s(0.7995xW76;root lanes256/rung
  128;RSS+116.3GB); Wires+Run5,821s(0.8603xW76;tiles-80.7%,expand256); assembly
  723s(0.89xW76? vs812); post-tail1,179s. W80 View census0.731s(0.021xW76),
  parse root44.4s(0.255x); one-day gap4,496s. W83 disk/next seam merged.

## W82 follow-up lanes (W84-W86)

- **W84 — direct final m1 emitter-to-container streaming (W83 next seam).**
  Implement/prototype bounded ordered commit/reorder window C=64, seam-block
  buffering ≤1 block, growable container extent/preallocation, m1 directory
  staging; remove m1 fragment staging (~30.9GB 100GB) in supported path; exact
  members/pins100MB/1GB/128/142/10GB plan; no flags/no100GB.
- **W85 — Route occupancy/work after W79.** W82 Route2,019s: root encode437s/
  RSS+116GB, refine decode445, refine encode917; optimize mapped payload/
  occupancy/rung/memory without losing exact plans; small gates/10GB plan.
- **W86 — band-local View/postings + inline occurrence-rank routing prototype.**
  W83 no-store target4.10x/4.03x requires avoiding full shared rank store and
  global View/postings; prototype/design exact per-band occurrence routing,
  band-local postings and compact rank/LCP reconstruction vs oracle at
  100MB/1GB; no production flags/no100GB.

- **W86 complete (`34acfcfa`, merged HEAD)** — band-local core prototype:
  inline occurrence stream routes exact per-active-band closure in2 shared
  passes (vs12 per-band independently;6x less stream), bounded64MiB raw PLCP
  page cache, band-local View/Route/Emit/writer/chi/carry/tail exact on
  376B fixture+100MB: all12band closure counts exact vsW59, band0/continued
  band1 row SHAs exact, writer group/carry/chi/tail byte-identical, canonical
  chi chunks equal; local postings0.975x target, local View50.29B/row
  (128.7GB RAM for64x40M), no global View/postings/persisted shared store.
  Prototype still holds per-band closure vector RAM (1.43GB/12bands+need_rank);
  production must fuse pass2 direct into local postings ring/chunked masks.
  Ledger85checks/Lean BandLocalCore axiom-free main lemmas; no100GB.

- **W84 complete (`e633e6ca`, merged HEAD)** — direct final m1 emitter-to-
  container streaming in default supported paths: canonical blocks append
  directly to output partial m1 payload, seam block buffered, reorder window
  C64/4GiB credit, directory stage16B/block, no m1 fragment staging or
  assembly ingest/re-encode; unsupported shapes fallback exact. Exact pins
  100MB16/128/job-pipeline ee8d83b1 and1GB142 5aa10bac, 10/10 container members
  identical, 67/67 &571/571 artifact parity,38 refusals/resume, no spool.
  Fragment m1 staging removed net36.74MB100MB/350.52MB1GB; 100GB projection
  net30.367GB/Pile397.17GB; assembly100MB1.35->0.986s/1GB13.509->9.786s(-27%).
  Fragment v3 bytes change in direct path (block_count0) requiring fresh
  baseline for old parity gates; commit mutex serialization not100GB-measured.

## Active programming lanes after W82/W84/W86 (W87-W90)

- **W87 — band-local production fold (W86 follow-up).** Fuse pass2 occurrence
  stream directly into the bounded local-postings/View ring, eliminate per-band
  closure vector/O(k)/O(m) masks, chunked rank routing; exact100MB/1GB plus
  memory/refusals/disk accounting; no flags.
- **W88 — 10GB full ordinary-default exact gate on W84/W86 merged main.**
  Validate direct m1 streaming at 10GB (pin5f133df3/7,780,454,408B), disk/assembly
  bytes/timing, fragment v3 direct path, contexts/journal/no spool; no100GB.
- **W89 — Wires+Run further compute/occupancy reduction after W81/W82.**
  W82 Wires+Run5,821s dominant; profile order/grid/expand/sink/parallelism and
  reduce bounded exact work/occupancy; exact100MB/1GB/128; no100GB.
- **W90 — prep compute reduction after W82.** W82 prep1,953s (parse553,lift683,
  vocab631,finalize203); optimize remaining parse/naming/lift route-sort-count/
  vocab PhaseA-C floors; exact100MB/1GB/10GB plan; no100GB.

- **W85 complete (`4720b4ab`, merged HEAD)** — bounded mapped Route payload
  release window(2GiB MADV_DONTNEED PTE window), mapped refine source decode,
  word-at-a-time digit compare, uninitialized encoder arrays. Exact100MB/1GB pins
  &10GB plans a25d7b66/d126dae1. Paired10GB a25 Route80.78->79.24s(-1.9%),
  refine encode25.96->24.19s(-6.8%), credit_peak762.4->438.4MB(-42.5%), syscr
  -2.4%, Route RSS35.05->26.49GB(-24.4%)/PSS34.92->26.68GB(-23.6%);
  100GB projection RouteRSS335.9->~222-226GB, encode917->~760-880s, Route
  2019->~1840-1990s. Root encode wall+2.8% refault/CPU+21%; fallocate rejected.

- **W87 complete (`e15127aa`, merged HEAD)** — band-local rank-chunk direct
  View/postings fold prototype: need(r)=sel(r)|sel(r+1)|sel(pred(r))|
  sel(pred(r+1)),2 passes, chunk peak16.78MB(credit64MiB), zero closure
  vectors/O(k)mask/O(m)bitsets; PLCP once per rank via64MiB raw cache.
  Exact fixture11/11 bands,100MB12/12 bands vsW59 oracle; band0/band1/band11
  row SHAs b9715e7e/771dcd34/3b36caea exact; W33 writer group/chi/carry/chi
  chunks/tail-v2 SHA/byte equal; local posting6.59/6.72/2.44MB, View
  496.2/510.1/341.9MB, Marks402632B; LCE calls3.17M(10.99x lessW86), raw
  loads11.41x lower; Lean BandLocalFold axiom checks. Lab producer rescans
  columns/chunk (26 scans/1.319GB100MB); production PFP rank/lift must emit
  rank-ordered events inline; pred binary-search135M probes; Marks O(m) ties;
  no100GB.

- **W88 complete (`37773a93`, merged HEAD)** — fresh ordinary-default full10GB
  exact gate: rc0 pin5f133df3/7,780,454,408B cmp0, plan a25d7b66/trailer7039b9f5/
  columns identical W17/W23/W75; contexts512 zero/journal v4/chi-only/tail-v2/
  no spool; chunk511/selfcheck512/rawchi512 parity. Wall24:26.75(1467s)/77.38
  avgcores,RSS218.8GiB; prep186.8s, View23.7,Route81.2,Wires+Run989.1(609.4+
  379.7),fold50.4,assemble98.0,post170.4; work11.72GB output7.78GB scratch37.03GB.
  **Blocker:** default10GB geometry (groups512/workers256/lanes256, slotcap
  22.104M) splits 395 retained +117 oversize; PFP_WIRES_RUN_FALLBACK
  reason=nonoversize; W84 direct=nullptr when oversize_ids nonempty; no direct
  checkpoint, all512 fragments staged m1 (3.379GB); actual direct-m1 removal
  0B vs3.324GB potential. W91 to cover mixed path; no100GB.
- **W91 active** — extend W84 direct m1 streaming to mixed retained/oversize
  default shapes; exact small +10GB recheck.

- **W90 complete (`c3d9629f`, merged HEAD)** — prep compute reductions: reuse
  journal receipt hashes/VerifiedInputs removing duplicate59GB+262.6GB identity
  hashing; wave-parallel parse packed rewrite0.437->0.105s10GB; parallel lift
  offset census/adaptive route batches/batched inverse finish (10GB lift
  60.235->36.621s; count9.825->1.201,route25.617->10.340,finish3.092->2.431);
  raw-fd VocabBucket buffer (systemCPU75->49s,wallflat). Exact100MB/1GB pins,
  columns,10GB plans d126/a25,stage tests/refusals pass. 100GB prep projection
  1,952.9->~1,610-1,700s (save~300s); one-day still blocked~10,760-10,850s by
  Wires+Run/Route. Residual vocab serial floors/lift sort/expand; identity
  reuse size-match/scratch lock; no100GB.

- **W89 complete (`220d3865`, merged HEAD)** — Wires+Run compute/occupancy:
  per-slot fast key metadata in Slot.code bits(payload<=50), offset singleton
  symbol hoist, word_for_span terminal derivation(no random psi load), active
  range slots16->32, 512KiB child pipes, check overload. Exact100MB16/128/1GB
  142/160/256 pins;5,054/5,054 artifact parity; W62 4/4,verify-wires,units,
  journals/refusals pass. 1GB160 stream wall37.07->27.75s(0.748x), CPU0.857x,
  grid0.498x, avgcores1.145x;256 0.812x/0.934x/0.527x;100MB0.767x/0.718x.
  100GB projection Wires+Run~3.6-4.9ks(0.62-0.85xW82), full~8.9-10.2ks
  (1.34-1.55x budget); no100GB. Risks fastkey fallback untested prod, word_span
  invariant, slot32/pipe16+threads, order/sink/child consumers remain.

- **W91 complete (`b0ac50ab`, merged HEAD)** — mixed retained/oversize direct
  m1 streaming across Wires/Run: session-scoped DirectM1Stream deferred mask,
  separate C64 skew frontiers, 4GiB credit/hold, lexical Run dispatch,
  credit-overflow fallback/rebuild; exact100MB16/128,1GB142,mixed fixtures and
  fresh ordinary-default full10GB pin5f133df3/cmp0. Mixed active 117 deferred,
  512/512 fragments block_count0, 3,393,442 blocks (3,392,930 direct+512 seam),
  dir54.30MB; 10/10 members &2051/2051 artifacts identical W88; disk removed
  3,324,466,301B (workdir11.72->8.39GB,scratch37.03->33.71GB); assembly
  98.0->52.1s; wall20:32.86 vs24:26.75; peak reorder2.748GB<=4GiB/455ranges;
  38 refusals/resume/adopt/rebuild exact. No100GB.

## Unified single-build architecture + W87 producer (W93/W94)

- **W93 — design-only unified build/codebase architecture.** One xsa codebase
  and build orchestrator: early front-end yields a shared document/symbol tape
  (byte-PFP or Tier1/tokenizer token IDs); shared planning/sharding/credits/
  journal/resume/atomic/IO/cache/hash/refusal/query-schema layers; one narrow
  ordering-kernel interface with byte-PFP/Route/Emit vs token SA/BWT/FM(kernel
  differs because orders differ), no duplicated token-build path or separate
  optimization tracks. Audit current byte/token modules, propose module map and
  migration stages/tests; design-only, no A10/100GB.
- **W94 — production inline rank-ordered PFP event producer for W87.**
  Eliminate W87 lab per-chunk column rescans (26 scans/1.319GB at100MB) by
  emitting exact rank-ordered (type_id,ordinal,position,succ,pred_rank,
  pred_type) events inline from PFP rank/lift (2 shared passes/101MB projected)
  and folding into chunked masks/local-postings ring; exact100MB/1GB vs W59/
  W33 oracle, no flags/no100GB.

- **W93 design complete (`0e539295`, merged HEAD)** — unified single-build
  architecture: one xsa codebase/binary/orchestrator/shared framework
  (InputIR/SymbolTape/DocumentTable/SEP-TERM, plan/geometry/credits/scratch/
  journal/resume/publish/IO/cache/hash/identity/refusal/workers/query schema)
  + two narrow OrderKernel implementations (byte PFP/Route/Emit→SXI2 vs token
  SA/BWT/FM/wavelet→XSTK1) because mathematical orders/artifacts differ.
  Generic single suffix/range engine rejected for scope. Migration P1 shared
  utility extraction token-first passive; P2 shared query layer; P3 OrderKernel
  seam/token adapter; P4 narrow byte orchestration adapter last (C++ runtime/
  Route/Emit/m1/SXI2 untouched); P5 optional token improvements. Guards:
  duplicate-primitive shrinking allowlist/single binary/cross-import/pins/
  schema/refusal/determinism; optimize once framework-wide or within one
  kernel. OQ1-OQ9 need operator decisions (names, byte pins, SXI2 sharing,
  token Launch check, emit/refresh/streaming scope, token -j, refusal registry,
  Emender acceptance, scope). Design doc9700ac3a/receipt acb88240/canonical465f63dc.

- **W95 active — token-PFP / recursive-PFP census & prototype comparison.**
  Apply generic symbol PFP/recursive PFP to token-ID tape (A3 + ~100MB tokenized
  slice) with token-ID trigger/SEP/TERM/doc policy; measure dictionary/occurrence
  ratios, level1/2/3 gaps/condensation, deepest sort input, metadata bytes, exact
  tie/order vs direct token BWT/FM (W78), wall/RSS/storage. Compare against W78
  direct token FM and decide whether generic symbol-PFP construction engine is
  worthwhile for token space (one PFP machine after tokenization) or direct
  token kernel remains better. Lab/design only; no A10/100GB/flag/Tier1-Tier2
  mutation.

- **W95 complete** — token-PFP / recursive-PFP census & bounded prototype (lab/
  design only; baseline `0a4563fd`; receipt
  `gates/receipts/architecture-b/token-pfp-census-w95/`). Exact generic symbol-
  PFP rules over token-ID tapes (W=8 whole-token FNV-1a mod 31 trigger,
  overlapping phrase reps, deterministic lexical IDs, exact-phrase successor
  tie, unique shard TERM/SEP policy) verified for full-tape SEP-as-symbol and
  strict doc-local no-cross-doc variants: fixture 13 docs/1,757 tokens, A3
  N=835,804, and local ~100 MB tokenized slice N=25,018,352 from read-only A10
  prefix; all-position order verification `rep_order_bad=0` and recursive lift
  equal direct ranks on A3/slice. Census: L1 m=807,590/k=788,216/owned=98.77%
  N on slice; L2 26,157/26,104/99.93%; L3 803/803/100% — length condenses ~31×
  per level but owned≈n, so inherited `owned+m<n` lift criterion rejects
  recursion at every level. PFP metadata 0.381 B/sym L1 (~16% of final core at
  A10/Pile projection); final XSTK1 core unchanged (A3 2,834,128 B, A10
  5,880,252,293 B, Pile ~769 GB). Recommendation: NO-GO for token-PFP in v1/
  A10/Pile; keep W93 shared framework + two kernels (direct token SA/BWT/FM).
  Core Lean invariants in `lean/TokenPfpOrder.lean`; no product flags/gates/
  alternate builder, no A10/100GB/Pile run or claim, no Tier1/Tier2/container
  mutation.

- **W95 complete (`adec925e`, merged HEAD)** — token-PFP/recursive-PFP exact
  census/prototype: generic symbol-PFP over tokens is order-exact vs direct
  suffix order on fixture/A3/25M-token slice; prefix-free/SEP/TERM/doc policy
  exact; recursive lift equals direct. But token phrase dictionaries near-unique
  (slice L1 owned/N0.9877, L2 0.9993, L3 1.0); recursive levels condense length
  ~31x but don't reduce owned/N; inherited lift criterion false every level;
  add ~0.381B/sym PFP metadata (~16% A10 core) with final XSTK1 storage
  unchanged (A3 2,834,128B/A10 5,880,252,293B/Pile~769GB). **NO-GO token-PFP
  as Architecture B v1/A10/Pile engine**; keep W93 shared framework + two
  kernels (byte PFP vs direct token SA/BWT/FM). Revisit only if future shard cap
  >2^30/direct SA-IS memory cliff after full parity/net-win proof.

- **W94 complete (`45aa707a`, merged HEAD)** — rank-ordered PFP event producer
  over existing View/rank stage + chunked masks/pred reuse/sampled type index
  for W87 fold: 2 shared passes vs26 rescans; 100MB events3,170,531/3,170,531
  exact, W59 12/12 bands & rows/group/chi/carry/chunks/tail exact; stream
  1.319GB->152.2MB(8.67x), pred probes135.0M->67.5M(2.0x), route fold
  42.27->14.06s, emit fold13.35/14.06/10.02->4.36/4.34/3.88s; 1GB band0 events
  31,784,026 exact, closure/2passes60.98s/128MiB inverse; no closure vectors/
  masks/spool; Lean InlineRankEvents credit/closure. Blockers: lab still
  retains rank-indexed columns projected41.36GB/57.66GB peak100GB; production
  lift must emit event fields+pred_rank inline into band ring; Marks O(m) ties;
  no100GB.

- **W92 complete (`8696df78`, merged HEAD)** — fresh ordinary-default full100GB
  exact gate final stack: rc0 pin312958d1/69,146,841,904B cmp0; plan/ranges/
  trailer/all512 chi/columns identical W82/W57; contexts512 zero/journal v4/
  chi-only/tail-v2/no spool; direct m1 mode=direct 512/512 block_count0,
  30,646,092 blocks(30,645,581 direct+511 seam), directory490.34MB, peak reorder
  1.83GB<=4GiB. Wall2:22:29(8,549s)=0.770xW82(-2,553s)/0.671xW76/0.633xW69=
  1.2941x one-day (gap1,943s); CPU854,093s/99.91avgcores,RSS470GB,PSS470GB.
  Prep1,633s(0.836xW82): parse400,lift385,vocab662,finalize93; range6,916s:
  View193,Route1,730(0.857x;RSS228GB=0.679xW82),Wires+Run4,272(0.734x;stream
  4,122,lane_occ0.984),fold286,assembly361(0.500x),post-tail815. Work disk70.64GB
  (-30.37GB); output+work139.8GB. Remaining one-day gap~1,943s (Route/Wires+Run).
  W85 CPU+18%; vocab+5.1%/groups7->6 due box grant, bytes exact; W91 mixed path
  not triggered at100GB all-oversize; no100GB further scope.

## A10/100GB token-index gates (operator-authorized tests; W96/W97)

- **W96 — A10 mode-(b) token-index gate.** Build fresh default xsa from main;
  run `xsa token-build --input-mode tier1-sidecar --tokenizer-sidecar A10`
  (streaming per document-disjoint shard); verify exact parity vs frozen A10
  Tier2 oracle (42-pattern+depth1..16/SEP/doc/refusals), schema v1, 22-path
  no-mutation, envelope <=8GB core storage/<=4h wall/<=32GiB peak RSS/shard;
  query/build costs. Mode(a) A10 NOT run (buffers all shards).
- **W97 — 100GB token-index readiness/prefix/asset audit.** Verify raw prefix
  from first100GB of pile.txt (expected hash), existing map/container choices,
  missing A100 Tier1 sidecar, exact Emender local Tier1 build request and
  100GB gate/oracle/disk/RAM/time envelope; no100GB build until accepted local
  Tier1 sidecar exists; no cross-machine transfer/no Tier1-Tier2 mutation.

## Operator decision: infinigram-style full token index (W98/W99)

- Full token index is token-order suffix-array/FM/wavelet (infinigram style)
  over the complete tokenized corpus, tokenization as front-end only; no
  PFP-on-tokens (W95 NO-GO), no Tier1 sidecar dependency, no byte-occurrence
  enumeration. W78A/W78B token-order core is the base.
- **W98 active** — make direct tokenizer mode (a) streaming per 2^30 shard and
  sidecar-free: raw corpus + docs map + bound tokenizer/config/vocab -> token
  order shards -> XSTK1; optional Tier1 validation only for verification;
  exact query/schema/SEP/TERM/refusals; A3/100MB/1GB exact gates; no100GB.
- **W99** — 100GB raw prefix + local direct tokenizer -> full token index
  shard build/gate with independent exact oracle/cost/disk caps; no A100
  Tier1 sidecar, no Tier1/Tier2 mutation, no G4/serving/scale claim.

## Operator law: one code path after the alphabet front-end (W99)

Operator ruling: after the front-end, there must be exactly one build code path;
the only orthogonal input element may be the symbol alphabet (plus clearly
justified, self-contained edge adapters). No hacky alphabet-size thresholds,
alternate ordering algorithms, scale-based build systems, or hidden fallbacks.
Every exception must be named and approved in review/acceptance.

- **W99 — path-unification audit, exception register, and generic symbol-engine
  feasibility.** Audit byte vs token build cores and byte-internal branches;
  list every alternate algorithm/threshold/fallback/artifact/query adapter;
  design the single generic SymbolTape -> symbol-PFP/recursive/range/chi engine
  for both byte and token alphabets (or identify why an explicit operator
  exception is mathematically unavoidable); add mandatory receipt/design
  `path_unification` review section and guard; re-evaluate W95 token-PFP NO-GO
  under this law. No product edits/A10/100GB; design + bounded census.

- **W97 complete (`34fc3ebd`, merged HEAD)** — 100GB readiness/audit: fresh raw
  prefix `/mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt` 100,000,000,000B SHA
  de79fe96... verified; pilemap100 covers prefix (16,119,767 docs, sep/meta
  tiling/anchors/framing verified); W92 canonical container pin312958d1 verified;
  tokenizer/config/vocab assets verified; ~23 shards/~58.8GB core/worst local
  disk287.4GB vs5.39TB free. A100 Tier1 sidecar absent and NOT blocker.
  Readiness: GO prefix/assets/audit; NO-GO100GB build until W98 streaming
  direct mode(a), W99 path law, accepted caps, and independent sidecar-free
  exact oracle ready. Recommended oracle sidecar-free streaming exact over raw+
  map+tokenizer calibrated vs frozen A3/A10 oracles; no Tier2 G4 oracle.
  Path-unification audit lists exceptions; no exception approved.

- **W96 blocked receipt (`986f60df`, merged HEAD)** — A10 mode(b) token index
  stopped at169.104s inside shard0: peak RSS33,665,260kB=32.1057GiB vs32GiB
  limit (+108.23MiB,0.330%); rc-15, no XSTK1 output, scratch journal only;
  parity/query/refusals NOT RUN. Bound assets/hashes/no-mutation22 path pass;
  byte/token tests pass. Named stop `W96_ENVELOPE_PEAK_RSS_PER_SHARD_EXCEEDED`;
  no silent amendment; requires explicit envelope decision or bounded memory
  reduction before rerun. Mode(b) baseline only; W98 direct sidecar-free and
  W99 path law active.

- **W99 complete (`de1ab476`, merged HEAD)** — path-unification audit at
  fbf8e876: law not satisfied; 37-entry exception register (15 class-i
  artifact/math adapters, 8 class-ii scheduling/data census policies, 14
  class-iii forbidden algorithms/thresholds/fallbacks); biggest conflict byte
  PFP vs token direct SA/BWT/FM; W95 token-PFP exact but +0.381B/sym metadata
  (~16% core), no recursion pay, no SA cliff under2^30 shards. Designed generic
  SymbolTape/DocumentTable/Alphabet/SepTermPolicy + generic symbol-PFP/
  recursive/range/chi core, two thin SXI2/XSTK1 adapters. Added mandatory
  path_unification receipt schema/validator, guard prototype (baseline191
  files/649 hits i115/ii147/iii387/unregistered0; --check fails as expected),
  reviewer checklist, Lean SymbolTapePath. Recommended minimal explicit
  direct-token-SA performance exception (shards<=2^30, exact W78A/query parity,
  revisit triggers) + approved threshold/adapter exceptions; law-strict
  generic token-PFP would need end-to-end parity/cost proof. OQ1-OQ7 open for
  operator; no production edits.

- **W98 complete (`a58207ed`, merged HEAD)** — direct built-in tokenizer
  sidecar-free streaming mode(a): DirectShardStreamer one 2^30 shard at a time,
  no mode_a_sequences all-shard buffer; binds raw/tokenizer/config/vocab/docs
  map/optional container; query hist sidecar-free, ~op query direct spans via
  tokenizer or optional sidecar; exact A3 38/38/33 refusals/core member
  identity/spans, 100MB/1GB slices exact per-doc counts/docs/stream/counts vs
  accepted A10 prefix + independent query oracle. 1GB:244M symbols, XSTK1
  584.9MB, wall465s, RSS10.46GiB; 100MB XSTK1 58.9MB wall44.7s RSS1.13GB;
  A3 direct build1.70s/RSS133MB/query0.036ms. Path-unification register records
  UNIFIED-PATH-EXC-TOKEN-ORDER-KERNEL as unapproved exception; no acceptance
  claim; W99 path law pending; no10GB/100GB run.

## Token-space index corrected charter (2026-12-20)

Operator rejected the `2^30` document-sharded/per-shard-TERM/index-aggregation
architecture and directed a single global token-space index in the shared
generic symbol-PFP/range machine. Governing charter:
`docs/token-space-index-charter.md`. Tier-2 remains frozen oracle/positive
control only. W77/W77b/W93/W96/W97/W98/W99 sharded recommendations are
deprecated as architecture; W100 (global token prototype) and W101 (XSTK2
format/guard/deprecation) are the active correction lanes.

- **W101 complete (design/format/acceptance correction, baseline `bc278f0a`,
  design-only) —** XSTK2 v2 global format/query contract + guard/deprecation
  update; no product source/default edit, build, A10/100GB/Pile run, or
  Emender/Tier-1/Tier-2/container mutation; no accepted receipt hash edits.
  Defined one global token suffix order, one global `TERM` at complete-corpus
  end (`N=tokens+docs+1`), `SEP` after every document including empty, global
  docs/token-start tables, one global suffix structure (global BWT/wavelet/FM
  codec 1 or W100-selected global PFP/range suffix codec 2), optional
  `exec_range_dir` with global base/carry only (no `shard_dir`/
  `virtual_base`/per-shard TERM/independent per-shard index/aggregation),
  optional direct tokenizer span mapping (no mandatory Tier-1 sidecar),
  explicit fail-closed refusal of sharded `XSTK1`, and exact unchanged v1
  JSONL query schema/status/SEP/support/batch/refusal contract with
  range-size invariance. Extended `gates/path_unification_guard.py` to reject
  `2^30` semantic shards/`shard_dir`/per-shard TERM/`virtual_base`/shard
  aggregation/alternative logical-layer ordering thresholds and to require
  `index_object_model`, `range_invariance`, `global_order_oracle`,
  `tier2_role=oracle_only`, mandatory deprecation references. Added additive
  deprecation pointers under W77/W78A/W78B/W93/W95/W96/W97/W98 receipts
  (hashes untouched). Design: `docs/xstk2-token-space-index-format-w101.md`;
  receipt: `gates/receipts/architecture-b/token-space-index/format-guard-w101/`
  (`design_confirmation.json`, `xstk2_format_schema.json`,
  `query_contract.json`, `emender_handshake.json`, `deprecation_pointer.json`,
  `format_rules_register.json`, `guard_report.json`, `README.md`). Emender
  handshake reopens/supersedes W77b Q3/Q6 and W78A A3 prototype acceptance as
  historical evidence pending a new XSTK2 A3 global gate; A3/A10/100GB gate
  prerequisites and production order after W100 recorded. Baseline guard
  (read-only): 191 files, 837 hits, i130/ii147/iii560, unregistered0,
  forbidden560 expected baseline violations; accepted lanes require
  forbidden=0.
- **W100 open/pending —** bounded global token-space index prototype
  (generic symbol-PFP/recursive/lift + lexical-range/global order construction
  for token IDs; one global TERM; no `2^30` semantic shards; range-size
  invariance; exact order/query vs independent token oracle on
  fixture/A3/100MB); must produce a W101-compliant receipt and select/justify
  one global suffix codec for XSTK2 v1. No product default change or
  A10/100GB run until proven; separate operator authorization for subsequent
  A3/A10/100MB/1GB/10GB/100GB global gates and product integration.

- **W101 complete (`efac5346`, merged HEAD)** — XSTK2 global format/query
  contract (one global suffix order/FM, one global TERM, SEP after docs, global
  docs/token-starts, global BWT/wavelet/FM codec1 or W100 global PFP/range
  codec2,64-bit global bases, optional exec_range_dir global base/carry only,
  optional direct span binding; old sharded XSTK1 refused by name; no2^30/
  shard_dir/virtual_base/per-shard TERM/aggregation; unchanged v1 query schema;
  range-size invariance). Extended path_unification guard with shard/2^30/
  logical-threshold patterns and token-index confirmation requirements; added
  deprecation pointers; Emender Q3/Q6/W78A acceptance reopened/superseded;
  Tier2 oracle_only; no product/A10 edits. OQ-W101-1..7 open.

- **Operator law refinement (one path only):** byte and token builds are the
  same integer-SymbolTape machine (vector + DocumentTable + uniform boundary
  policy); only word width/range is orthogonal. W101 codec1-vs-codec2 choice
  withdrawn; one generic symbol codec is mandatory. W100 steered accordingly;
  no alternative ordering algorithm/threshold/sharding.

- **W100 complete (`22233118`, merged HEAD)** — corrected global token-space
  index prototype: one SymbolTape (content0..100277, SEP per doc incl empty,
  ONE global TERM at N-1), DocumentTable, generic PFP/recursive/lift over full
  token tape; global order exact vs independent direct suffix oracle all N
  positions fixture/A3/100MB S and reversed-cyclic Q; one global BWT/wavelet/FM
  + C/SA/docs built in execution ranges; range-size invariance fixture/A3/100MB
  (all policies byte-identical logical members/BWT/query answers; query ignores
  range dir); exact next-token/count/branch/query vs direct oracle, A3 38/38
  vs frozen Tier2 positive control; all accounting/SEP/no-TERM exact; no2^30/
  shard/per-shard TERM/query aggregation/codec branch; static guard0 forbidden;
  Lean TokenSpaceGlobal. 100MB global index64,557,030B (2.5804B/sym;1.064xW95
  32bit core), PFP metadata15.1%; build8.0s/RSS713MB, next-token0.10s/123MB.
  Blockers: production generic PFP-to-BWT full owned-offset expansion not
  built (lab uses unique order after proof); XSTK2 product format/query impl
  pending; locate slower; noA10/100GB. Emender questions listed.

- **Emender review W100/W101 bound:** W100 accepted bounded lab/prototype only;
  W101 XSTK2 global contract confirmed (OQ-W101-1..7 resolved: one fixed generic
  symbol path/no chooser; XSTK1 refuse; optional global-only exec_range_dir
  excluded logical/query; range invariance; sidecar-free spans default; Emender
  Q3/Q6/W78A historical; Tier2 oracle_only; product blocked until production
  PFP-to-BWT expansion + A3 global gate + guard forbidden=0). No A10/100GB/
  Pile/serving/scale authorization. W102 prototype lane launched for generic
  PFP-to-BWT full owned-offset expansion on both alphabets.

- **W103 lab complete (`3d428429`, lab/prototype only; acceptance NOT claimed)
  —** bounded XSTK2 v2 global container reader/writer/query around W100/W101
  (`gates/xstk2_container_lab.cpp`, `gates/token_space_xstk2_w103.py`,
  `docs/xstk2-container-w103.md`, receipt `xstk2-container-w103/`). Verified
  fixture/A3/100MB: 560 B header, global docs/token_starts, one global 64-bit
  C/wavelet/SA, optional global-only exec_range_dir excluded logical/query,
  optional span_binding, XSTK1/SXI2/version/hash/structure refusals, exact
  schema-v1 next-token/count/branch/query vs independent direct-scan oracle and
  W100 logical members/answers, range-size invariance across policies,
  byte-identical rebuild/rewrite, direct sidecar-free span default + optional
  read-only lab Tier-1 stand-in, deterministic jsonl batch, 27 named refusals,
  lab static guard forbidden=0. No product/A10/100GB/Pile/Tier-1/Tier-2/
  container edit; product guard baseline unchanged (forbidden=560). Blockers:
  product XSTK2 implementation + W100 PFP-to-BWT full-order expansion; W101
  span_binding header_bytes 216-vs-248 field-list erratum; accepted A3 Tier-1
  span equality not run (lab stand-in only).

- **Emender W103 review bound (commit binding):** W103 accepted bounded lab
  evidence only; XSTK2 v2 global layout/semantics confirmed; span_binding fixed
  248B (216B refused by name); historical W101 hashes unchanged; follow-up
  erratum receipt `gates/receipts/architecture-b/token-space-index/format-guard-w101-erratum-248b/`;
  binding `emender_review_w103.json`. Product blocked on W102 expansion + product
  XSTK2 + A3 global gate (accepted Tier1 span equality, independent order oracle,
  range invariance, frozen Tier2 read-only oracle, refusals/no-mutation/guard0);
  locate cost risk recorded; no product/A10/100GB/Pile/serving/scale.

- **W102 complete (bounded lab/prototype only; merged main)** — one generic
  SymbolTape/DocumentTable/uniform boundary policy for both byte and token
  alphabets; generic PFP parse to m=1 + pfp_lift + owned-offset expansion emits
  full global order with no direct suffix oracle in builder; exact all-N vs
  direct oracle on byte fixture/byte docs/token fixture/A3/~100MB; one global
  BWT/wavelet/FM/C/SA/docs index; range invariance; exact query/SEP/no-TERM;
  A3 38/38 frozen Tier2 read-only; W100 member-byte parity; expansion 24.88
  s/354,912 KB RSS at ~100MB vs direct oracle 18.39s/587,412KB; global core
  index 64,557,030B; PFP metadata 9,758,001B; lab guard forbidden=0; Lean
  TokenSpaceExpansion; production seam OPT-W102-A/B/C recommended shared
  generic expansion + remove build_pfp census threshold. Blockers: XSTK2
  product reader/writer/query and removal/refusal deprecated token direct-SA
  sharded path not implemented/authorized; expansion exact full-window sort
  prototype lacks production radix/streaming refinement; product guard baseline
  still 560; no A10/10GB/100GB/Pile/product edits.

- **Emender W102 review bound:** W102 accepted bounded lab closure of W100
  blocker; OPT-W102-B+C approved; product XSTK2 implementation + A3 global gate
  conditions recorded in charter §10 and
  `gates/receipts/architecture-b/token-space-index/emender_review_w102.json`.
  No product default/flag change until A3 gate accepted; no A10/10GB/100GB/
  Pile/serving/scale; historical W95/W100/W101/W103 receipts unchanged.

- **W104 merged/accepted (scoped A3)**: Emender ACCEPT W104 A3 global gate and
  APPROVE merge; merge commit e7039141; merged-main rerun receipt 7902e617
  (145 passed/5 baseline failures, 100MB/1GB byte pins exact, guard raw
  d7b7bcac... effective0 under operator narrow baseline exception). Scope: A3
  only; no A10/10GB/100GB/Pile/serving/scale; raw byte-path guard cleanup
  separate future lane.

## Wires+Run compute/occupancy optimization (W105)

- **W105 complete** — default byte Wires+Run path: staged batched span lookup
  (`View::span_batch_offsets` + `PlannerT::span_batch/visit_batched`) and
  k2-first exact tie sort with a bounded per-lane cached-span comparator
  (`EXACT_CACHE_MAX=8192`, exact live-span fallback above cap), plus lazy
  singleton sideband key resolution in `side_for`/`expand` (no `ensure_key`
  when slot/job-prefix bytes suffice). Exact100MB16/1GB160/256/10GB pins
  `ee8d83b1…`/`5aa10bac…`/`5f133df3…`, W62 gates PASS baseline artifacts
  identical, 10GB artifact parity 2,564/2,564, journals/refusals/guard/selftest/
  W49/one-expansion tests pass; no flags/env opt-ins/alternate path, no
  token/XSTK2/A10 edits. Matched 1GB job-pipeline 160 stream wall
  27.28→22.77s (0.835x), CPU 4,339→3,152s (0.726x), order_s 0.597x; 256
  stream 22.45→19.81s (0.882x), CPU 0.748x, order_s 0.551x; 10GB ordinary
  default wall 18:37→16:59 (0.912x), Wires+Run session 844.6→735.7s (0.871x),
  user+sys CPU 0.823x, RSS -0.1%, scratch bytes identical; 100MB default wall
  17.90→16.93s, pins/cmp0; ordinary 1GB default helper Wires 47.76→43.88s
  (whole wall 0.976x; prep/load variance). Honest 100GB projection Wires+Run
  ~3.57–3.77ks (0.835–0.882x W92 4,271.7s), full ~7.84–8.04ks (1.19–1.22x
  6,606s budget; gap ~1.2–1.4ks); grid (~161.6k thread-s, unchanged) and
  sink/child chain are next seams. Receipt
  `gates/receipts/pfp-scale/wires-run-opt-w105/`; no100GB/Pile.

- **W105 merged (byte Wires+Run default-path win):** commit 015bdd23 merged as
  2e158887; exact 100MB/1GB/10GB pins and artifact parity (2,564/2,564 at10GB);
  10GB paired default 18:37.16 -> 16:58.71 (-8.8%), Wires+Run session
  844.61 -> 735.65s (-12.9%), Wires stage 426.20 -> 341.94s (-19.8%),
  user+sys CPU 0.823x; merged-main pins exact 100MB ee8d83b1.../28.76s,
  1GB 5aa10bac.../128.94s. Projected 100GB full ~7.84-8.04ks (1.19-1.22x
  one-day budget; remaining gap ~1.2-1.4ks). Next target: prep/vocab 1,633s
  at100GB (vocab662, parse400, lift385, finalize93) + Route/tail/sink chain.

- **W108 receipt ready (tail/assembly/post-tail + Wires sink/child chain,
  2026-12-21):** base `main a96b70e3`; receipt
  `gates/receipts/pfp-scale/tail-sink-opt-w108/`. Bounded default-path changes:
  parallel bounded fragment checksum pre-pass + bulk m11/m12/m13 ingest and
  lazy m13 error messages (10GB ingest 19.07→0.97s, m13 17.01→0.62s),
  parallel bounded chi chunk body validation (9.99→0.24s), metadata-stamped
  reuse of the producer's container SHA-256 (removes two full rehashes),
  concurrent in-memory fold encode/trailer emission and no ephemeral accumulator
  rewrite (isolated 10GB fold 52.97→32.94s, 0.622x; 1GB 7.40→4.96s, 0.669x;
  trailer SHA exact), and existing 512KiB row pipes in the job-pipeline emitter
  (1GB arm pipe_block 1042.7→510.2, sink 407.1→397.1, stream wall 19.31→19.15s
  under load 30–116). Ordinary default pins exact 100MB `ee8d83b1…`/91,598,584B,
  1GB `5aa10bac…`/846,903,896B, 10GB `5f133df3…`/7,780,454,408B, cmp0; plans
  identical; artifact parity 84/84, 714/714, 2564/2564 default + 2564/2564
  1GB job-pipeline arm; BALANCED_FOLD deterministic fields/acc_sha identical;
  gates guard/selftest/fold-bounded/range-fragment/W62 pass; cargo test same
  145 passed/5 pre-existing failures/2 ignored. 10GB default assembly
  44.21→15.20s (0.344x), fold 48.21→32.79s (0.680x), post-helper tail
  98.73→54.37s (0.551x), wall 914.52→864.03s (0.945x), CPU 0.977x; 1GB wall
  75.09→68.01s (0.906x). Honest 100GB projection (no 100GB run): post-helper tail
  815→≈372–389s (save ≈426–443s); full W92+W108 ~8.11ks; composed with
  W105/W106/W107 leaves ≈0.65–0.87ks gap. GridAccum unchanged (needs
  cross-stage marker or approved credit design). W109 combined 100GB gate next.

- **W109 combined full 100 GB gate measured (2026-12-21):** base `main 2afa6a89`; receipt
  `gates/receipts/pfp-scale/one-day-combined-100g-w109/`. Fresh clean release
  (`git 2afa6a89 dirty=false source d617b2a8 bundle 928c7dc5 bin c6036f1e`),
  ordinary default `xsa build RAW --docs-map MAP -T SCRATCH -o OUT` (`env -i`,
  `taskset -c 0-255`, no flags/private env) rc=0. Exact pin
  `312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542` /
  69,146,841,904 B, external `cmp_rc=0` vs W92 reference; plan
  `d2c1b61d…`/50,180 B, ranges `ff8135c1…`/58,852 B, trailer
  `ad23d48b…`/2,305,821,176 B and 512/512 chi SHA-256 identical to W92;
  columns identical; 512/512 contexts `text_at_calls=0`; journal v4/complete/
  chi-only/tail-v2/512 groups, no spool, only `m1-direct.{ckpt,dir}` state;
  W84/W91 direct m1 active `mode=direct` (`deferred_ranges=0`), 512/512
  fragments `block_count=0`, 30,645,581 direct + 511 seam = 30,646,092
  blocks, directory 490,337,472 B, peak reorder 1,813,584,633 B (≤4 GiB),
  m1_crc/directory_fnv exact vs W92; work disk 70,641,529,426 B, output
  69,146,841,904 B, scratch 301,769,648,840 B. GNU wall **7,839 s (2:10:39)**
  vs W92 8,549 s (0.9169×, −710 s), **1.1866×** the 6,606 s one-day budget
  (**remaining gap 1,233 s / 20:33**), **one-day NOT met and not claimed**;
  max RSS 464,202,224 KiB, PSS peak 464,351,709 KiB, CPU 737,474.18 s /
  avg cores 94.08, load1 first/peak/last 11.16/357.14/20.33 (W92 5.86/281.29/
  17.28). Stage deltas: prep 1,632.807→1,379.624 s (0.845×; parse
  400.173→391.574, lift 384.674→293.005, vocab 662.121→518.304 with W106
  `source_ranges=32 groups=32` / `payload_spool=0`, finalize 93.255→105.485),
  View 179.379→149.976 s, Route build 1,730.174→1,836.175 s (+106 s; root
  encode 258.076→243.680, refine decode/encode slower under load), plan
  38.886→52.172 s, Wires+Run 4,271.662→4,123.393 s (0.965×; CPU
  588,691.8→450,800.8 s = −23.4%, avg cores 142.83→113.26, lane occupancy
  0.9838→0.8763, pipe_block 360,119→264,372), fold 286.412→193.805 s,
  assembly 361.139→115.166 s, post-helper tail 814.627→384.319 s (0.472×,
  −430.3 s; chi generation 90.868→1.966 s; group_journal 47.715→0.002 s and
  finish 49.862→0.007 s via W108 digest reuse). 368 deterministic fields
  checked vs W92, `unexpected_differences=[]`; only expected/dynamic changes
  (vocab source/groups 6→32, host grant/margin, path-length argv_bytes
  329→331, dynamic peak retained slots, timing). W108 post-tail projection
  (372–389 s) confirmed at 384.3 s; combined wall saved 710 s, leaving 1,233 s
  gap (Route slower and Wires wall limited by lower shared-host avg cores).
  No token/XSTK2/A10/100 GB token/Pile/serving/scale claim; no input or
  reference mutation; no PID kill issued.

- **W110 complete (receipt `wires-run-grid-opt-w110`, base `c5e6564e`)** — Wires+Run
  GridAccum/seam/sink/occupancy reductions in the ordinary default byte path
  (no flags/env/product path/credit/geometry change): deferred GridAccum sweep
  witness positions (only the surviving <=256 refs resolve at finish; 1 GB arm
  `run_position_reads` 375,191,956->21,245; 10 GB 3.55 B->2,762, with
  `sweep_witness_raises` and every other grid semantic counter identical),
  cross-group key-span carry + exact `known+16` suffix compare in GridAccum and
  `expand`, reusable GridAccum tie stream/heap/homogeneous scratch (no per-tie
  alloc, single unpack), fixed-width `xsacol` column loads, job-pipeline worker
  row-pipe depth Q 4->8 (fixed 184 MiB in-flight rows, +92 MiB; `pipe_block_s`
  0.35-0.44x, `drain_wait_s` 0.89-0.95x), and context-child in-place sideband
  carry + row-LCP hint + one doc hash per row (partial padding canonicalised so
  tails stay byte-identical). Matched 1 GB 512-range/256-lane job-pipeline arm:
  Wires+Run total CPU 0.944x/0.959x, stream wall 0.966x/1.003x (2nd pair higher
  load), `grid_s` 0.860x/0.859x, `sink_s` 0.934x/0.986x, `emit_wall` 0.956x/
  0.995x; ordinary default 1 GB Wires+Run 43.22->40.38 s (0.934x), wall
  66.36->62.77 s (0.946x), CPU 0.916x; 10 GB Wires+Run 658.51->615.96 s
  (0.935x), wall 887.95->850.00 s (0.957x); 100 MB neutral (higher load).
  Exact pins 100 MB `ee8d83b1`, 1 GB `5aa10bac`, 10 GB `5f133df3` cmp0;
  artifact parity 84/84, 714/714, 2,564/2,564, 2,564/2,564 identical; W62
  PASS `baseline_artifacts=identical`; guard/selftest/W49/one-expansion/journal
  pass; cargo 145 passed/5 failed same 5. slot_count 64 (Q4 and Q8) measured
  and rejected (stream 26.82/25.61 s, avg cores 90/88); active_range_cap stays
  32. Honest 100 GB projection (no 100 GB run): Wires+Run CPU 450.8k->~428.7k
  (-4.9%), stream ~3,786 s (0.951x; conservative emit-wall floor ~3,884 s),
  full ~7,644-7,743 s (1.157-1.172x; gap ~1.04-1.14 ks); one-day NOT met.
  Next seam: cross-stage 1-bit key-group marker needs a bounded, currently
  uncharged marker budget (2.76 MB/lane worst case inside the 8 MiB margin, or
  707 MB at the 100 GB pool cap) — documented, not allocated.

- **W111 complete (receipt `route-refine-opt-w111`, base `609e3a8f`)** — Route
  refine decode/encode work and occupancy in the ordinary default byte path (no
  flags/env/product path/credit/geometry change): reusable O(pool) lookahead
  scratch pools (`LookLaneState` + `array<Load,DIGITS>` histograms) reset in
  place inside the existing decode pass bounds/lane and task loops (removes
  per-pass/per-parent fresh mapping/page-fault/munmap churn: 16.5 MB/pass,
  225,236 tasks / 2,790 chunked passes ≈ 52 GB at 100 GB) and the dense
  next-page fast path in `resolve_spans` (`Pages::extra_page` bit test instead
  of the anchor popcount walk when `base_ranks` is empty and the token advances
  exactly one page), plus a stripe-shifted `stripe_base=1` unit case. Paired
  Route-only arms: 1 GB pinned 40-CPU decode wall 0.421→0.385 s (0.914×),
  decode CPU 0.943×, encode CPU 0.964×, refine 0.919→0.867 s (0.944×), arm CPU
  −2.9%; 10 GB (load 58–220) decode CPU 3,641→3,431 s (0.943×), encode CPU
  2,483→2,301 s (0.927×), refine CPU −6.4%, arm CPU −2.5% (walls 0.99×/0.98×,
  noise-limited; unchanged root encode ±6%). Exact pins 100 MB `ee8d83b1…`,
  1 GB `5aa10bac…`, 10 GB `5f133df3…` cmp 0; plans `84dab417…`, `2cafff0f…`,
  `a25d7b66…`, ranges/trailers/columns/chi/tail/fragments byte-identical
  (16/16, 142/142, 512/512); credit_peak/windows/splits/jobs/batches/chunk
  tasks identical. Gates/units pass; cargo 145 passed/5 failed same 5. Honest
  100 GB projection (no 100 GB run): Route 1,836→~1,700–1,760 s (0.926–0.958×,
  −75–135 s), full ~7.70–7.75 ks (gap ~1.09–1.15 ks); one-day NOT met.
  Documented bounded-credit proposals (not allocated): per-window 2 B routing
  side array (removes encode resolve+route and stop pass; max 10 GB window
  559,716,352 postings → 1.12 GB > 1,017,905,104 B credit budget min; mean
  322 M → 644 MB, 100 GB mean ~736 MB), and per-lane divergence-digit
  histograms (86.6% of stop postings have kstop ≤ 3; 12,336 B/lane for K=3 vs
  2,032 B/lane headroom in route_lookahead.py's `credit=262144` arm).
  Encode occupancy on sparse/deep splits (100 GB `waves_singletons=204`,
  10 GB window-0 15.4 M-posting job = 2.0 s of a 2.1 s batch) needs the side
  array for per-child-group chunked jobs. Per-window `munmap` (1.8–2.6 s serial
  at 10 GB) and root encode (31% of Route, 1.7× lane skew, MADV_DONTNEED
  release) unchanged; persistent mapping rejected for RSS.

- **W112 receipt ready (`f222a76e` base, 2026-12-21):** `prep-residual-opt-w112` —
  ordinary default byte prep residual Phase A / writeback / parse / lift /
  finalize. Base profile at 10 GB (temporary instrumented copies; not in diff):
  bucket vocab Phase A serial 8.21 s of 31.0 s and child fdatasync 10.49 s; ID
  packed decode 2.46 s of 3.71 s; lift zero-fill 4.97 s (vector value-init of
  2.55 GB slab + 7.58 GB arena), serial route 6.37–6.92 s of 22.4 s internal,
  and a 3-range last wave expanding on 3 lanes for 1.90 s; coordinator digests
  raw input (~9.5 s at 10 GB, ~95 s at 100 GB) before parse, vocab 12.88 GB
  (~11–12 s / ~105 s) after the child, and the inverse hashed twice by
  level+composite rank receipts (~1.27 GB / ~12 s at 100 GB). Changes (5 files,
  +283/−93, default path only): parallel chunked bucket Phase A with exact chunk
  offset prefix, disjoint offset writes and per-chunk-per-source request runs
  priced as `streams = chunks*sources + buckets` (block=1 MiB unchanged at
  production; ≤992 MiB worker×source buffers; sources/groups selection
  unchanged); raw digest thread overlapped with the parse child; vocab sync on
  a coordinator thread concurrent with the vocab digest, both joined before the
  receipt (children no longer fdatasync vocab); fresh `leaf`/`lift` digest
  reused by the composite `rank`/`rank.N` receipt; parallel ID packed decode;
  default-initialized lift slab/arena (write-before-read); parallel per-lane
  disjoint-extent route with `route_buf = min(64 MiB, memory/16)` priced;
  balanced lift ranges `ceildiv(owned, waves*workers)` capped at slots (67
  ranges/3 waves → 32 ranges/1 wave at 10 GB). Paired ordinary-default pins
  exact 100 MB `ee8d83b1…`, 1 GB `5aa10bac…`, 10 GB `5f133df3…` cmp 0, columns/
  plan/ranges/trailer identical (`84dab417…`/`2cafff0f…`/`a25d7b66…`); prep
  `raw-to-prepared` 100 MB 0.793→0.621 s (0.783×), 1 GB 6.793→5.187 s (0.764×),
  10 GB 78.481→56.793 s (0.724×, −27.6%); 10 GB whole wall 894.32→834.00 s
  (load 143→161 vs 152→85; deterministic evidence is prep). Paired 10 GB
  fresh-column benches: id-parse 4.13→1.87 s (0.453×), vocab-buckets 30.99→
  14.26 s (0.460×; occupancy 7.34→19.46 cores; CPU +22%), lift 23.89→12.34 s
  (0.517×; internal 22.37→10.85 s, route 6.92→1.73 s, expand 4.30→2.14 s,
  occupancy 7.33→17.46 cores; inverse `861d6002…`, `shared_groups` 608,619 and
  all coverage counters identical); byte parse unchanged (21.49→19.71 s).
  Rejected: progressive `sync_file_range(SYNC_FILE_RANGE_WRITE)` during the
  scattered direct-target gather (partial-page write amplification; join 8.55 s
  + residual sync 7.08 s vs 10.49 s alone). Gates/units pass; cargo 145
  passed/5 failed same 5. Honest 100 GB projection (no 100 GB run): prep
  ~951–996 s (0.689–0.722×, −384 to −429 s), full ~7,271–7,366 s, gap
  ~665–760 s; one-day NOT claimed. Residuals: parse gather/name/root/radix,
  vocab starts pass, single-stream typemeta/vocab digests, lift view/finish.
  No token/XSTK2/A10/Pile/serving/scale edit or claim.

- **W113 complete/full 100 GB gate measured (`be7c7b37` base, 2026-12-21):**
  `one-day-combined-100g-w113` — fresh clean release build
  `env -i ... cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa`
  (wall 5:30.28, exit 0; binary `7bdb2990…`, bundle `e30cfff5…`/49 files
  verified, guard PASS, git `be7c7b37` dirty=false, source
  `5206f0b0…`) then one ordinary-default unflagged full 100 GB byte run
  (`env -i`, `taskset -c 0-255`, no private env/flags; start
  `2026-12-21T17:23:18Z`, end `19:32:39Z`; no kill). Exact result: rc=0, pin
  `312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542` /
  **69,146,841,904 B**, external `cmp_rc=0` vs W109 and W92 references
  (reference SHA `312958d1…`); plan `d2c1b61d…`/50,180 B, ranges
  `ff8135c1…`/58,852 B, trailer `ad23d48b…`/2,305,821,176 B and all 512/512
  per-range chi SHA-256 identical to W92 (and W109); all five columns
  byte-identical (parse `0c8ee022…`, typemeta `6858f628…`, inverse
  `30ae91c2…`, histogram `d8bd9ad3…`, vocab `64bfd881…`); 512/512 contexts
  `SIDEBAND_TIME`/`text_at_calls=0`; journal v4/complete/chi-only/tail-v2/512
  groups, no spool/temp/group/leftovers, state only `m1-direct.{ckpt,dir}`;
  direct m1 active (`mode=direct`, `deferred_ranges=0`), 512/512 fragments
  `block_count=0`, 30,645,581 direct + 511 seam = 30,646,092 blocks, dir
  490,337,472 B, peak reorder 1,536,455,148 B (≤ 4 GiB), m1_crc 3,141,219,059
  / directory_fnv 13,180,333,119,927,279,906; work disk 70,641,529,706 B,
  output 69,146,841,904 B, scratch 301,769,648,139 B. GNU wall **7,761 s
  (2:09:20; epoch 7,761/GNU 7,760)** vs W109 7,839 s (0.9900×, −78 s), W92
  8,549 s (0.9078×, −788 s), W82 11,102 s (0.6991×), W76 (0.6088×), W69
  (0.5742×), **1.1748× the 6,606 s one-day budget, gap 1,155 s (19:15);
  one-day NOT met/claimed**. CPU 617,632.71 s / avg 79.58 cores, max RSS
  463,329,628 KiB, PSS peak 463,658,367 KiB, load1 first/peak/last
  42.25/303.38/89.22 (W109 11.16/357.14/20.33). Stage deltas vs W109: prep
  1,379.624→988.663 s (0.7166×, −391.0 s; parse 391.574→353.937, id/lift/
  inverse 364.261→201.380 with lift 293.005→145.789 at 32 ranges/1 wave,
  team_sum 96→32; vocab 518.304→336.476; finalize 105.485→96.870), View
  149.976→155.672 s, Route 1,836.175→1,631.501 s (0.8885×, −204.7 s; refine
  decode 548.480→504.295, refine encode 826.161→667.791, root encode
  243.680→260.804, Route CPU 254,994.6→189,202.8 s −25.8%), plan
  52.172→42.746 s, Wires+Run 4,123.393→4,619.210 s (1.1202×; stream
  3,980.341→4,495.681; CPU 450,800.8→398,794.1 s −11.5%; grid_s
  217,417.2→163,244.8, pipe_block_s 264,372.3→242,203.0,
  `ONE_EXPANSION_GRID.run_position_reads` 32,176,741,158→57,488 with
  sweep_witness_raises=32,176,699,981 exact, closed_runs
  31,381,597,694 and local_runs 31,381,597,779 exact; occupancy 0.876→0.760,
  avg cores 113.26→88.71), fold 193.805→192.267 s, assembly 115.166→153.074 s,
  hash 51.176→55.970 s, group_journal 0.002 s, finish 0.006 s, post-tail
  384.319→424.723 s. 364 deterministic fields checked vs W92 and W109;
  `unexpected_differences=[]` both (`metrics/compare-w92.json`,
  `metrics/compare-w109.json`). Expected/dynamic only: W106/W112 vocab
  source_ranges/groups 6→32 and source_pages/bytes accounting
  (23,775,538/97,384,601,600→23,775,534/97,384,585,216; output/hash exact),
  W112 lift ranges 67→32 / waves 3→1 / team_sum 96→32 / expand_team_sum
  67→32 / one lane line and `array_bound` 116,072,376,880→116,139,485,744,
  W110 `run_position_reads`/timings, host-derived grants/credits
  (fold credit 651,335,801,856 vs W109 652,733,819,904), path-length
  arguments, scheduling peaks and timing. W113 confirms W112 prep and W111
  Route wins but Wires+Run wall (+495.8 s) did not convert W110's 11.5% CPU
  reduction under shared-host occupancy; honest shared-host caveat recorded
  in the receipt. No token/XSTK2/A10/A10-plan/100 GB token, Pile, serving or
  scale claim; no push/merge; no accepted artifact modified/deleted; no PID
  kill. **Next recommendation:** fresh optimization lanes must target
  measured wall under shared-host occupancy — Wires+Run seam/floors and the
  documented bounded Route credit designs (routing side array / stop
  histograms) — then a fresh combined gate; current gap 1,155 s.

- **W114 receipt ready (`f1da5b0c` base, 2026-12-21):** `route-bounded-credit-w114`: implemented the operator-approved bounded Route credits inside the existing configured ≈1 GiB credit (no 2 GiB Route ceiling): K=3 stop divergence histograms (`12,336 B/lane`, separate charged `stop_unit=3,158,016` at 256 lanes; `kind=stop_hist_credit` hard refusal) reconstruct `level_hist` for `kstop ≤ 3` from the main decode (10 GB `stops=23 stop_hist_recon=21 extra_decodes=2`) and remove the second stop decode; a 2-byte per-posting routing side array bounded by fixed-constant window subdivision (`ROUTE_TAG_WINDOW_BYTES=384 MiB`; 10 GB `windows 22→43 max_window 8→7 tag_peak=424,942,924`) removes encode `resolve_spans`+witness compare+route loop; encoder share is `cap − look_unit − stop_unit − tag_bytes` (`credit_peak 438,448,128→581,031,426 ≤ 1,017,904,976`; hard refusal `kind=tag_credit`, 100 GB largest-parent cap 505,398,824 postings). Exact 100 MB/1 GB/10 GB ordinary-default pins `ee8d83b1…`/`5aa10bac…`/`5f133df3…` (`cmp_rc=0`), plans `84dab417…`/`2cafff0f…`/`a25d7b66…`, ranges/trailers/columns/artifact parity 16/16, 142/142, 512/512, refine counters identical; `census_bytes`/`posting_read_bytes` fall because skipped stop decodes no longer examine/read those bytes (expected); 10 GB scratch `PagedRouteDirectory`/construction digest change only from extent `low_at/high_at` placement (1 GB digest identical; logical bands/rows/plan/pins/artifacts exact). Paired Route-only arms: 1 GB pinned refine 0.908×, encode CPU 0.314×, decode CPU 1.053×; 10 GB (4 pairs, load 138–378) refine wall 0.665×, encode wall 0.472×, encode CPU 0.435×, decode CPU 0.951×, arm CPU 0.886×; matched-occupancy pair refine 0.723×, decode CPU 0.871×, encode CPU 0.392×. Gates updated only for the new charged-unit credit arms (256 KiB→64 MiB) plus two named refusal arms; all gates/units pass; cargo 145 passed/5 failed same 5. 100 GB projection (no 100 GB run): Route ~1,190–1,340 s, full ~7,320–7,470 s, gap ~715–865 s; one-day NOT claimed. Residual risk: 100 GB largest single parent unmeasured; the build hard-refuses `kind=tag_credit` rather than exceeding the ~1 GiB credit. No token/XSTK2/A10/100 GB token/Pile/serving/scale claim.

- **W116 combined full 100 GB gate FAILED (`bf730027` base, 2026-12-21):**
  `one-day-combined-100g-w116` — fresh clean default build exact (`git
  bf730027` dirty=false, source `c1908f64…`, bundle `03d778df…`/49 files
  verified, binary `f316be77…`, guard PASS, cargo 5:45.58 exit 0; inputs
  unchanged). One ordinary-default `xsa build RAW --docs-map MAP -T SCRATCH -o
  OUT` (`env -i`, `taskset -c 0-255`, `/usr/bin/time -v`, no flags/private env;
  start `2026-12-21T22:07:26Z`, end `22:32:34Z`; no kill) **aborted in Route
  refine** with the W114 approved hard refusal `PFP_ROUTE_REFINE_REFUSED
  kind=tag_credit required=3615526926 budget=1017719312 fixed=56022512
  arrays=1073741824 team=256 tag=3608686606 look_stop=6840320 window=1`
  (helper exit **75**, xsa exit **1**, GNU "Command exited with non-zero status
  1"/`Exit status: 1`, GNU wall **25:07.63** / epoch 1,508 s to abort). The
  refusing window is a **single parent** (`window=1`) of **1,804,343,303
  postings** -> 2 B/posting tag **3,608,686,606 B** (8.96× the fixed 384 MiB
  window; single parents cannot be subdivided below their own size), required
  **3,615,526,926 B** vs budget **1,017,719,312 B** = **2,597,807,614 B over**;
  max postings fitting `budget-look_stop` = **505,439,496**, so the parent is
  **1,298,903,807 postings over (3.5699×)**; actual is **4.638×** the
  W114-projected 389 M largest parent, **24.09×** the W113 mean split 74.9 M
  and **3.570×** the W114 pre-gate refusal threshold 505,398,824. No credit
  overrun: the hard refusal fired as designed. **W114 validation:** stop-hist
  approved credit **PASS** (`stop_hist_unit = 3,158,016 B = 256 × 12,336 <=
  3,158,016`; `look_stop = 6,840,320 = look_unit 3,682,304 + stop_hist_unit
  3,158,016`; no `kind=stop_hist_credit`); configured budget <= approved
  **1,017,904,976 B** (-185,664); tag-array credit **REFUSED** (exact failure
  recorded; `tag_peak`/window lines not printed). **No output produced**:
  `out/index` absent (0 B) -> no pin/cmp, no plan/ranges/trailer, no 512 chi,
  no contexts, no journal, no m1/direct, no carries/fold/assembly, no
  Wires+Run/occupancy/grid/expand/sink/pipeblock. **W115 marker not reached**
  (0 `KEY_GROUP_MARKER` lines, no `KEY_GROUP_MARKER_REFUSED`; 707,355,168 B cap
  uncertified at 100 GB). Prep completed and all five columns exact vs
  W113/W92 (`logs/columns-check.txt`; parse `0c8ee022…`, typemeta `6858f628…`,
  inverse `30ae91c2…`, histogram `d8bd9ad3…`, vocab `64bfd881…`; checkpoint
  journal exact); prep **1,036 s** vs W113 988.663 s (1.048×; parse 460 vs
  353.9, id/lift/inverse 185 vs 201.4 with lift internal 131.449, vocab 288 vs
  336.5, finalize 103 vs 96.9; host load 78→321), View **143.304 s** vs 155.672
  (0.921×), Route aborted **286.696 s** after View, partial elapsed **1,508 s**,
  CPU **49,566.05 s** / **32.87** avg cores, GNU max RSS **303,150,324 KiB**,
  PSS peak **222,024,206 KiB**, scratch **161,981,278,358 B** (columns
  161,981,264,102 B; range-fragment logs 3,049 B), output 0 B. **Gate FAILED;
  one-day not claimed; no completed-gate gap measurable; no relaxation, no 2
  GiB credit, no rerun, no kill.** W114 100 GB projection invalidated.
  **Next recommendation:** operator approval for a **per-parent exact fallback**
  to the pre-W114 `resolve_spans`+witness route when a single-parent tag arena
  exceeds `cap-look_stop_unit` (charges the tag array only for parents that
  fit; keeps the no-overrun credit invariant, byte-exact output and the W114
  encode win for bounded-window parents), or another approved bounded encoding
  (2 GiB credit was explicitly not approved); then a fresh combined 100 GB gate
  to certify Route completion, the W115 marker cap and the full pipeline. No
  token/XSTK2/A10/A10-plan, Pile/serving/scale or 100 GB token claim.
