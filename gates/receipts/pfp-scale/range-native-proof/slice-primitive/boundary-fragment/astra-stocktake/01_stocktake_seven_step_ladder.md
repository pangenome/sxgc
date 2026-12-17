Implemented a read-only architecture stocktake of `main@5cae8d72`, including the live 100 GB gate.

Changed files: none.

Validation: inspected the requested documents, M1–M5 receipts, underlying implementation, historical row/typed proofs, live stage logs and artifact metadata. No builds, benchmarks, signals or gate modifications.

## Bottom line

**SXGC now has the correct production architecture through the no-row-spool range executor, but not a one-day machine.** The latest 100 GB evidence falsifies the current schedule as a one-day candidate even before assembly finishes.

The largest outstanding problems are no longer speculative:

1. Engine/View/Route construction alone exceeds the entire one-day-equivalent 100 GB budget.
2. At 100 GB the retained single-sort optimization disappears completely.
3. Two exact row expansions and two descriptor orders consume more time than the target allows even if Route were free.
4. Scratch and several memory structures still grow substantially with corpus size despite the fixed lane arena.
5. Assembly, hashing and durable commit contain material serialized work outside the lane measurements.

There is a plausible development program, but no defensible Pile launch decision yet.

## 1. Reconcile the three plans

`ONE_DAY_PLAN.md` actually contains **three different numbering systems**:

- **Implementation march** (§§561–639): six steps numbered 0–5.
- **Range-native course correction** (§§640–721): four architectural requirements replacing the old interpretation of march Steps 2–3.
- **The seven-step execution plan** (§§190–229): the explicit seven-item parallelism program.
- The **qualification ladder** (§§508–529) is separate: five input scales, not seven.

The seven steps to name and execute are therefore:

1. Instrument before optimizing.
2. Delete the row-forward funnel.
3. Make Route construction range-decomposable.
4. Parallelize vocab by source and target ranges.
5. Parallelize final container construction.
6. Overlap stages with bounded queues.
7. Then, and only then, choose L.

M1–M5 are implementation milestones within that program, not a replacement definition of it.

### Implementation march status

| March step | Proven | Still open |
|---|---|---|
| **0. Independent row oracle** | `gates/receipts/machine-law/row-stream.md`: independent libdivsufsort/Kasai and production hash of 100,000,504 row43 records, 1,200,006,048 bytes, SHA `a22b816a6fec53658ba9020e8bf36ad2eec1368c6f1aa9b8e8a4413e3dd073a3`; dense ties, overlapping triggers, END and shared-group fixtures. | Preserve as independent reference for every changed row kernel; current full-container pins alone are not a substitute. |
| **1. Ordered rows** | `row-stream-step1b.md`, `row-stream-bounded.md`: all row classes including forced exact windows; 96 jobs, 95,434,516 descriptors; largest resident descriptor slice 1,378,430; exact hash; no final byte inverse. | Reference still has dense columns. Production still uses permuted rank/ordinal/vocab and RMQ accesses. A *globally* monotone successor cursor was falsified; monotonicity holds within equal groups. |
| **2. Parallel rows** | `row-ranges.md`: exact 1/2/4 workers and 16 ranges/4 workers; 242.18/129.04/69.72 s for 1/2/4 ranges. Modern boundary fragments also handle off-grid and continuing runs, not just fresh run cuts. | Controlled production scaling, locality and retention at large N. Test-only whole descriptor feed is not a production mechanism. |
| **3. Eliminate row spool** | Production range executor, exact ordinary 100 MB/1 GB and column-mode 10 GB; no row/sideband/transport/run spool in M5 receipts. Compact Wires and carries, independent fragment writers, balanced context fold, canonical assembly. | Two expansions, oversize re-order, large witness/artifact working set, range-proportional anonymous fragment builds, assembly tail. **No row spool ≠ no corpus-proportional temporary storage.** |
| **4. Parallel typed scan/name** | `typed-naming-route.md`: four columns exact on canonical 100,000,503 and 100,000,000 prefix, recursive fixture exact. Separate production MSD parse already has parallel trigger, root placement and naming proofs. | Typed scan remains serial (`typed_tape.cpp:9–34`), `--naming=typed` selects legacy (`build_pfp.rs:404`); no parallel typed 100 MB/1 GB/10 GB qualification. `typed-100g-stopped.md` records 10,701.6 s naming alone; not a solution. |
| **5. Measure** | M5 full small builds, small width ladder, exact selected 10 GB column point; 100 GB in flight. | Full ordinary 10 GB matched control and width census, completed 100 GB product/measurement, actual end-to-end 100 GB, Pile admission. |

Do not resurrect the old direct row writer as Step 3. The course correction's four requirements map to `plan_with_engine`/job-edge cuts, `LocalWireComposer`, `emit_range_one`/`wires_and_replay_with_engine`, and `frag_assemble`/`write_full_container`. The first three exist; the last is only partially the desired concatenation-plus-fixups operation.

## 2. What M1–M5 actually established

Receipt root: `gates/receipts/pfp-scale/range-native-proof/slice-primitive/boundary-fragment/`.

| Milestone | Evidence | Qualification limit |
|---|---|---|
| M1 `17517542` | `m1-one-route/README.md`: one Engine/View/Route per fresh session instead of three; 1 GB 400.93→333.63 s; independent 10 GB pin/cmp, 2517.56 s. | One costly construction, not cheap construction. A restarted session reconstructs it. |
| M2 `aede26ae` | `m2-stream-assembly/`: exact 10 GB assembly, 204.24→90.17 s; max RSS 14.50→1.97 GiB; streaming m1, parallel m13 and direct m5 EF encoding, CRC combination. | Assembly-only 10 GB comparison; external sorted witness runs still exist. |
| M3 `8fc3accb` | `m3-single-pass/`: 297/297 retained at **4 GiB, 32 lanes**, 9.129B rather than 18.259B ordered descriptors, 20B row expansions remain; exact 10 GB 2114.32 s. `merge_local_runs` corrected the omitted continued-row `b.top`. | A single **sort**, not a single expansion; geometry-dependent. |
| M4 `e7c36ae4` | `m4-capacity/`: uninitialized slots, bounded lazy Marks, 8 MiB margin, capacity clamp, guarded planner refinement, parallel oversize fallback. 10 GB 393/512 retained, 37.05 GiB RSS, exact. | Fixed arena does not bound all executor memory. The 5288.43 s point was w4/L16, not matched with M5. |
| M5 `dfa5e80e` merged via `96ab33e7` | `m5-lane-series/metrics.tsv`, `README.md`: default up to 64 range workers/lanes; small exact series and selected 10 GB. | Not a full 10 GB four-width series; not a completed 100 GB gate; front stages still default to four workers. |

`docs/range-fragment.md`'s top geometry and `xsa/src/build_pfp.rs:348–390,1129–1133` supersede its older M4 “lanes ≤16” paragraph. Default `groups=min(512,max(1,N/6.25M))`, workers/lanes affinity-capped at 64 unless explicitly configured, grant ≤1 GiB **per lane**. Explicit legacy controls still change the route. Keep one public builder.

## 3. Qualification ladder

Authoritative digests and exact sizes are `gates/receipts/pfp-scale/PINS.md`.

| Rung | Proven | Missing / verdict |
|---|---|---|
| **100 MB** | M5 ordinary no-flag `ee8d83b1…`, 91,598,584 B, 18.21 s, 195.59 CPU-s, 10.74/16 cores, RSS 2.86 GiB. Extended g64 internal L8/16/32/64 walls 33.63/19.94/12.51/10.27 s. Journal tests at 16 and 64 groups: 28 refusals, clean adoption, cancellation, zero context lookups. | Correctness green. Extended L64 occupancy only 40.1%; complete per-stage machine-law census missing. |
| **1 GB** | Ordinary `5aa10bac…`, 846,903,896 B, 106.45 s, 2886.64 CPU-s, 27.12/64 cores, RSS 38.24 GiB. Internal L8/16/32/64: 358.14/216.05/130.89/90.00 s; occupancy .830/.720/.611/.492. All 142 ranges retained at L64. | Faster with width, not proportional; internal 90 s is not full 106.45 s. |
| **10 GB** | M5 `series/10g-w64-L64/`, pin `5f133df3…`, 7,780,454,408 B, 1268.37 s, 45,364.31 CPU-s, 35.77/64 cores, .559 occupancy, RSS 67.27 GiB. Route 242.09, Wires 532.62, oversize run 254.26, assembly 73.44, hash 5.05 s. 280 retained/232 nonretained; 14.394B ordered descriptors, 20B expanded rows. | **Prebuilt columns**; not ordinary fresh RAW-to-index. M3/M4 are unlike controls. No matched width ladder or current full front cost. Linear rate alone is 46.15 h/Pile before front. |
| **100 GB** | Historic certified product `312958d1…`, 69,146,841,904 B (`100g-product.md`, `100g-certification.md`). Current M5 helper completed its three stages; see below. | Historic product is an oracle, not current-route qualification. Live outer driver still recording groups at inspection. No completion, pin or cmp claim. One-day pace already failed. |
| **1.31 TB** | No current gate. Row43 extent permits N<2^43; this does not prove algorithm, capacity or runtime. | Blocked: CPU work, Route metadata/refinement, rank locality, scratch, fragment memory, χ generation, commit, full measurements. |

The measurements were pinned on a shared host. M5 calls its series clean because its own heavy commands were sequential; that does not prove quiet-host performance or the full per-stage scheduling census.

### Live 100 GB evidence beyond the committed checkpoint

Read-only at 2026-12-17 13:03:52 UTC. Root `/mnt/nvme1n1/erikg/m5/100g-w64-L64/`, `work/range-fragment/logs/stages.stderr` lines 693–701, 1342–43, 1984–85; `stages.stdout`; `stderr.txt`; `evidence/smaps-summary.txt`.

- Helper PID 136824 finished naturally. Outer driver PID 135000 was recording groups, 194/512 at that snapshot. `time.txt` was not a completed receipt.
- `RANGE_FRAG_ROUTE_BUILD builds=1 wall_s=8555.619349 cpu_s=172723.830033` = **20.19 cores, 31.5% of L64**. This wraps `rn::Engine`, **including View**, not just radix (`range_fragment.cpp:6050–55`, `range_native.cpp:484–545`).
- `PFP_RADIX`: w=619 vs 109 at 10 GB; 12,372 jobs, 496,096 buckets, 84,966,237,833 root offsets, **241,065,031,559 refined-offset visits**, 358.67 GB census posting reads, census 2710.93 s, root census only 28.58 s. Posting extent 166.767 GB. `Planner scans=0` does not mean no Route refinement.
- Actual 17,105,477 slots/lane, target 13,682,832, **0 retained / 512 oversized**. Wires 4559.52 s, run 5920.91 s; each orders 84.966B descriptors and expands 100B real rows. 31,381,597,694 runs, 81 open boundaries. Logged per-range intervals imply approximately 60.8 and 60.9 **concurrent tasks** out of 64, not CPU occupancy. There is little reason to make queue tuning the primary fix.
- Helper `RUSAGE_SELF`: **19,182.51 s**, 702,305.73 user + 28,138.84 system = 730,444.57 CPU-s (38.08 cores), excluding child CPU; RSS 255,066,504 KiB. Sampled maxima: Pss_Anon 58,036,508 KiB, Pss_File 213,410,067 KiB, not necessarily simultaneous. Process I/O counters: 604.27 GB read, 2.363 TB written, not live disk.
- All 512 context logs already show `SIDEBAND_TIME` and `text_at_calls=0`; summed 100,000,000,001 rows, 11,298,710,229 sideband bytes. Raw χ files total 193,482,713,632 B = 24,185,339,204 u64s, matching the historic expected count before union. **Neither matching counts nor zero context lookups prove final bytes.**
- Launch used saved parse/rank columns and separately generated vocab, not a full fresh production command. The request target 100M differs from the ordinary 100 GB 256 MiB ceiling but both currently clamp to 13,682,832.

## 4. Hard resource boundaries

### CPU and throughput

The entire build must average **15.16M input positions/s**, or ≤659.54 s/10 GB and ≤6595.42 s/100 GB if linear. These are **whole-build** budgets, not per-stage allowances.

At 64 physical cores, the 100 GB-equivalent maximum is 422,107 CPU-s at 100% busy, or 337,685 at 80%. The helper alone spent 730,445 CPU-s. Perfect scheduling of that work cannot meet the target; at the measured work density it requires 110.75 fully busy cores **before** children, assembly or front stages. Even 128 physical cores at 80% would be insufficient for the helper alone.

The current helper wall implies ~69.8 h/Pile linearly, not a forecast: depth and cache behavior may worsen. Route alone implies 31.1 h; Wires+run alone 38.1 h. Both must change. At minimum the helper needs **2.91× wall and 2.16× work reduction at 80% L64**, with additional room for omitted phases.

### Working disk and RAM

Direct live metadata accounting, decimal GB:

| Component | 100 GB |
|---|---:|
| Input columns | 218.371 |
| Unlinked View peak | 74.364 |
| Unlinked Route posting | 166.767 |
| χ | 193.483 |
| Canonical fragments | 66.807 |
| Local `group` containers | 54.651 |
| Context tails | 22.770 |
| Wires, carries, χ carries | ~1.79 |

Selected artifacts total 339.50 GB. Helper-phase component sum ~799 GB; assembly with columns, artifact set, a second external χ run set and output ~820.5 GB before trailer, directories, extra carries and other transients. These are **component estimates, not measured simultaneous peak**. Do not add helper-only postings to assembly-only sorted runs, or confuse duplicate hardlinks with separate allocations.

A linear 13.1× scenario gives ~10.5–10.8 TB working disk, excluding raw input, safety margin and front staging. Even View's packed widths increase: 4→5 bytes for parse ranks and 5→6 for raw coordinates under the observed density. `TAPE_VISION.md`'s ~3.5 TB target and current ordinary same-filesystem scratch/publication are not reconciled with these figures. `build_pfp.rs:3344–3379` only warns on logical 2N; `finite_route64.hpp:251–258,303` reports a posting-cap overshoot, not a physical capacity refusal.

Additional verified risks:

- `FragEncoder` accumulates vectors and `Frag::write` constructs a second complete serialized buffer (`range_fragment.cpp:106–142,315–385,5618,5907`). Actual fragments average 130.5 MB, max 428.0 MB at 100 GB. With fixed K=512, this is not a fixed per-lane memory bound. A 13.1× shape would average ~1.71 GB serialized per range alone.
- `RowsFloor` charges Route layouts proportional to bands×workers. At 100 GB 63.34 MB emit layouts, ~97 MB peak Route layouts; unchanged density at 13.1× threatens the 1 GiB grant before fitting slots. This is a capacity risk, not a demonstrated refusal.
- `range_fragment.cpp:1530–43` increases external χ chunks to at least `raw/4096+1` and reduces generation workers. At the observed count and 1 GiB grant, formula yields **10 workers** at 100 GB, versus 32 measured at 10 GB. At 13.1× density it yields **one worker**, ~619 MB/chunk, above intended half-usable allowance (~503 MB). No proof of bounded scalable generation here.
- Automatic bucket vocab requires `1.86*N <= grant` (`build_pfp.rs:3616–31`), i.e. ~2.44 TB at Pile. Otherwise ordinary scatter is selected. `vocab_buckets.hpp:57–126` is serial across sources and targets. A separately invoked 100 GB bucket vocab took 778.35 s with a 200 GiB grant; it does not solve default Pile behavior.

## 5. Seven-step execution map

| Step | Current state → concrete deliverable | Ownership |
|---|---|---|
| **1. Instrument** | M5 has useful totals, range intervals and selected PSS, but no complete stage census. Split Engine into View/PLCP/RMQ, Route census/encode/refine, planner. Add phase wait4/thread CPU, waits, useful work, page touches by structure, all file-backed/unlinked/child RSS and disk lifetimes, hashes/fold/publish timers, load and build count. Record binary/source/bundle/features and actual effective L. | **Standard**, first dependency. |
| **2. Remove funnel** | Row files gone. Make descriptor microjobs independent of 512 durable output ranges, preserve exact equality groups/continuation order and carry, bounded slot credits and prefix-window retirement. Stream fragment sections instead of whole-range vectors; remove production of duplicate local m1 group only via a χ-only equivalent with revised authenticated journal and tests. | **Astra** schedule/carry and exact χ design; **standard** serialization, counters and child plumbing. |
| **3. Decompose Route** | `finite_route64.hpp:156–224` processes heavy roots depth-first one at a time, parallelizing stripes within each parent. Design exact prefix skipping/batched digit refinement, independent heavy-root tasks with budgeted private extents and deterministic ordered directories. Explicitly cap/bound layout metadata. Replace `raw_rank_view64.hpp:283–371` serial stride lookup and rank scatter with exact source/destination projections; audit PLCP, `ordinal→ids→offsets`, tie RMQ. | **Astra**, highest-priority architecture lane. Standard implementation of specified bucket drains, counters, checks. |
| **4. Parallel vocab** | Parallel source request sorting/gather and lexical target extents with prefix offsets under one aggregate grant. Reuse proven trigger prepass/MSD naming and shape-selected lift buckets; audit recursive ID ranks. Independently qualify parallel one-scan typed path before connecting it to range-native; never call legacy typed stacks the default fix. | **Standard** for explicit bucket decomposition; **Astra** for one-scan seam ownership, near-unique alphabet and bounded typed feasibility. |
| **5. Parallel container** | M2 removed biggest vectors but M5 10 GB ingest still 47.45/73.44 s, including block 31.50 and m13 10.82 s, worker wait sum 2966 s. Assign canonical whole blocks/disjoint extents, resolve split blocks deterministically, stream m11/12/13 and bounded L2 tables, partition χ by destination early and prevent run-count-induced worker collapse. | **Astra** storage layout/seam and χ union strategy; **standard** parallel ingest, CRC/extent mechanics after specification. |
| **6. Overlap/commit** | `range_fragment.rs:606–685` waits for full session before hashing groups serially and rewriting the accumulating journal per range. `frag_assemble` only consumes fragments/χ/trailer, not the 54.65 GB local groups. Inner output hash is once, but ordinary `Receipt::build` and `sha256_file` hash again (`build_pfp.rs:445–454,3885,3895`). Publish is same-filesystem hardlink + directory fsync. Add bounded completion notifications, per-range durable validation/commit while producers run, authenticated hash reuse for unchanged sealed files only, and crash-safe assembly checkpoints. | **Astra** durability/lifetime contract; **standard** transport, parallel file hashing, journal and crash tests. |
| **7. Choose L** | Retain M5 geometry as control, not the conclusion. Repeat documented 1/4/16/32 per-stage and 8/16/32/64 execution widths at matched 1 and 10 GB; measure ordinary full build separately. Only after work reduction test additional physical cores with NUMA placement and aggregate accounting, never merely increase policy limits. | **Standard qualification**, last. |

### The exact χ research question

M3's `BOUNDARY_CHI_CARRY_PROBE` gives cold=3 versus hot=5 and identical m1-visible streams with differing χ. Its 2,000-trial probe shows 1,862 differing and max per-column count difference 2. This proves **existing** m1 and state-only Wires are insufficient. It does not prove that every enriched bounded output transducer is impossible.

A narrow Astra investigation is justified by `SweepImpl::advance` (`xsa_finish.cpp:2712–45`): at a character change, clamp threshold to `m3 ≤ top`, then strictly raise each of the two involved symbols to `top` if needed. Therefore after the first local raise opportunity for a column **its threshold is known**, independent of incoming threshold; its active bit and held position may still differ. Before that event, incoming witness emission can occur at most once; after threshold synchronization the unresolved held witness persists until the first strict reset or overwrite.

Investigate a per-column summary of prefix clamp minimum, first raise opportunity/position, and the first subsequent reset/overwrite fate, carrying unresolved witness slots separately from unconditional local χ. Isolate first/last and continued-run seam events, cover same-code `m`, sentinel/column 0, equality, inactive carry and EOF flush. Require a formal compositional proof plus adversarial differential tests against `SweepImpl`, raw witness parity and canonical m5. This is a **candidate**, not a proven replacement. It also does not by itself solve m1/m13 alignment. Until then, retain two exact expansions and eliminate duplicate ordering through bounded tile retention; never substitute a run spool or serial carry chain.

## 6. Prioritized release sequence

1. **Finish the current gate without intervention.** Capture exit, full SHA/size/cmp, individual member equality including m5, 512 contexts, forbidden-spool audit, actual χ union generation and assembly profile, wall/CPU/load, working disk and commit duration. Record failure if any.
2. **Establish the resource ledger and admission model.** Replace the logical-2N-as-capacity assumption with phase-specific peaks, protected scratch headroom, FD/inodes and refusal before infeasible long operations. Include fragment memory, file-backed extent and child state.
3. **Run focused design work on Route/View and retained microjobs/χ.** These are independent major factors. Require component proofs, then 100 MB oracle and 1 GB exact speed/work checks before integration. If either cannot reduce work, record the negative result.
4. **Fix the implementable tails in parallel development, sequential measurement.** Bucket vocab, streamed fragments, χ-only writer, scalable union generation, parallel assembly ingest and authenticated incremental commit. Do not change output semantics, pins or resume refusal.
5. **Repeat fresh small/full 10 GB gates** with matched controls and complete widths. Require near-linear counts, no hidden random-page cliff, useful occupancy rather than busy-wait, explicit CPU/disk budget and end-to-end pacing.
6. **Repeat 100 GB from RAW with final binary**, no adopted columns, production defaults or explicitly recorded final geometry. A credible result must fit ~6595 s for *everything* at 100 GB with margin for larger working sets, or provide measured compensation, not hoped-for overlap. Require exact historic product and independent certification.
7. **Only then admit the Pile** on measured projection and physically available scratch/RAM. No current evidence warrants starting it.

Open risks/questions: the bounded χ output-transducer proof, storage-ordered rank/PLCP and Route design, fixed-memory single-sort retention at scale, scratch reduction versus durable recovery, and realistic sustained aggregate CPU remain unresolved.

Recommended next step: preserve the current run and collect the completed receipt; start design review on the bounded Route/View and χ/retention contracts rather than another lane-width or heap sweep.