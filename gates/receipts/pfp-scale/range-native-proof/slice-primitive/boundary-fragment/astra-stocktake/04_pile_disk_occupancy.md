Implemented a read-only systems-design analysis of the M5 gate, artifact lifecycle, and lane schedule. No source, gate, or scratch files changed.

Changed files: none.  
Validation: inspected current source, M3–M5 receipts, completed 100 GB helper logs, artifact metadata, and certified container directory; ran lightweight in-memory accounting and scheduling simulations. **The 100 GB end-to-end gate was still pending during inspection.**

## 1. Updated baseline: the bottleneck changes at 100 GB

The current M5 helper completed all 512 scans and replays. Its measurements supersede several projections:

| Metric | M5 100 GB observed |
|---|---:|
| Route jobs / logical ranges / lanes | 12,372 / 512 / 64 |
| Descriptors / runs | 84.966B / 31.382B |
| Effective slots per lane | 17.105M |
| Range descriptor load, min–max | 134.98M–184.28M |
| Retained / two-pass ranges | **0 / 512** |
| Route including View | 8,555.62 s, 20.19 average cores |
| Wires / replay | 4,559.52 / 5,920.91 s |
| Helper total | 19,182.51 s, 38.08 average cores |
| Helper maximum RSS / sampled anonymous peak | 243.25 / 55.35 GiB |
| Helper cumulative writes | 2.363 TB, not simultaneous allocation |

The second descriptor order consumes 164,638 lane-seconds, equivalent to **2,572 s at 64 lanes**, before accounting for any replacement overhead. Eliminating it is materially more promising than merely balancing the existing 512 ranges. Keep the second **row expansion**: exact chi depends on the ordered run LCP/position sequence and incoming sweep state.

### Measured occupancy, not proxy occupancy

I reconstructed intervals from `RANGE_FRAG_SCAN` and `RANGE_FRAG_RANGE` end/wall records:

| Stage | Active span | Ideal lane wall | Tail | Mean busy lanes / 64 | Time ≥32 lanes |
|---|---:|---:|---:|---:|---:|
| Scan | 4,557.1 s | 4,331.6 s | 225.4 s | 95.05% | 95.66% |
| Replay | 5,920.7 s | 5,638.0 s | 282.7 s | 95.23% | 95.94% |

Thus the 60%-class whole-helper occupancy is **not primarily an all-oversize range scheduling failure**. At 100 GB there are no retained-batch barriers; the Route/View phase averages only 31.5% of 64 cores. At 10 GB M5, in contrast, there are six counted batches including the oversize batch, 280 retained ranges, and 232 two-pass ranges; barriers remain relevant there.

Dense-job skew is real: scan median/max 535/929 s, replay 701/957 s despite only 176–209M rows per range. Scan duration predicts replay duration well (Pearson 0.877, versus 0.144 rows and 0.368 descriptors). A fixed-duration 64-server simulation yields:

- Current `rows+d` replay order: 5,914 s simulated, 5,921 observed.
- Largest observed scan duration first: **5,731 s** simulated.
- Oracle replay-duration order: 5,667 s.

Use scan timings as a scheduling hint, not an identity input, with deterministic tie-breaking. This is a low-risk ~3% replay opportunity, not a claimed measured speedup. Also fix the unprotected `++oversize_count` in `range_fragment.cpp:5779` via per-lane aggregation or `oversize_ids.size()`; the present counter has a C++ data race.

## 2. Disk accounting and the real range-count cliff

All disk figures below are decimal GB/TB. RAM budgets use GiB.

| 100 GB component | Observed GB | Treatment |
|---|---:|---|
| Input columns | 218.371 | Retain through recovery; hardlinks counted once |
| Unlinked View | 74.364 | Lives during helper |
| Unlinked posting extent | 166.767 | Initial extent 120.859; final peak 166.767 |
| Chi position fragments | **193.483** | 24.185B raw u64 witnesses |
| Boundary fragments | **66.807** | Required by current final assembler |
| Writer groups | **54.651** | Not read by final assembler |
| Context tails | **22.770** | 18.517 repeated document maps |
| Carries, local summaries, logs | 2.541 | Includes three cumulative carry copies |
| **Helper subtotal** | **799.754** | Plus page locator, other transient and filesystem overhead |

Assembly is a different lifetime. It releases View/postings but currently generates up to another 193.483 GB of unlinked sorted chi runs while retaining source chi, plus output and trailer. A conservative overlapping bound is ~824 GB plus smaller temporaries; do not add assembly runs and output unconditionally to the helper peak. The certified 100 GB output is 69.147 GB.

**Pile baseline:** the actual input is 1.30791 TB, 210.608M documents. Scaling from 100 GB gives ~2.86 TB columns and ~2.18 TB posting extent. Packed View width changes to six-byte positions and five-byte ranks, giving ~1.18 TB rather than a simple 13× projection. The helper's pre-artifact floor is therefore approximately **6.22 TB**, before locator metadata and shape uncertainty. Existing artifacts scale to approximately 4.45 TB even at fixed K=512: ~10.67 TB total. This is not a fit proof.

### Do not increase K before these fixes

1. **Repeated m15.** Every context encodes the full document map. The certified map is 36,165,080 B; sampled tail headers confirm 36,165,096 B including docs/length fields. At K=512 this consumes 18.517 GB of the 22.770 GB tails; actual compact m20 partials total only ~4.254 GB excluding framing. Pile's projected m15 is ~0.47 GB. At 6,656 ranges it would cost **~3.1 TB** just in duplicate maps.
2. **Quadratic repair-history copies.** `LocalWireComposer::step` appends repairs into `all_fixes`, copies the entire prefix into each `GroupCarry`, then the helper saves additional chi-carry and writer-carry variants. The maximum observed full carry has 88,612 repairs; `GroupCarry::load` refuses >1,048,576. At the observed repair density ~6,656 ranges may already exceed that guard, with ~373 GB across three cumulative copies. At ~65k ranges the same extrapolation is tens of TB. Keep one append-only repair ledger with prefix offset/count and digest, or prove that the private chi-only consumer needs no historical sample repairs and omit them there. Preserve the actual sweep, run, sample, and seam state.
3. **Coordinator fanout.** `range_fragment.rs:657–685` hashes and rewrites the entire pretty JSON journal after every group, only after helper completion. `build_pfp.rs:4118–4141` copies all tails to a default tempdir; `balanced_fold` reads all payloads and spawns one thread per pair. Current chi assembly opens all shards and run files. These mechanisms must become bounded before scaling K.
4. **Hard count guards.** Assembly accepts at most 2²⁰ m1 block segments per fragment (`range_fragment.cpp:1893`), about 1.074B closed runs when aligned. Fixed K=512 at Pile averages ~0.8B runs/range on this extrapolation, with substantial skew; it is not safe by construction.

## 3. Recommended implementation order

### A. Remove redundant artifacts and make checkpoints incremental — standard engineering

- Add a **private chi-only writer** using the production `RunScanner`/`SweepImpl`, same carry load, continued/fresh closure, final `finish()`, exact row/histogram checks and witness sink. Do not build m1/m11/m12/m13 again. `emit_range_one` explicitly resets the unused local writer grid; `frag_assemble` reads only fragments, chi paths, and trailer. This saves 54.65 GB at 100 GB and removes duplicate encoding work. Keep the legacy writer behavior unchanged.
- Encode and journal m15 once from the validated map. Have private context workers return only compact m20 windows with the shared map identity. Share read-only starts/page lookup data rather than `Docs::load` per child: at Pile the current logical lookup arrays alone are ~2.00 GB/child ×64 = **128 GB** before vector overcapacity. Suppress the private context row echo: `pump_context_tail` currently discards 12 bytes/row, ~1.2 TB of unnecessary IPC at 100 GB, not disk.
- Version the journal; retain v1 verification semantics or clearly refuse incompatible recovery rather than ignoring mandatory v1 artifacts. Replace full-array rewrites with immutable per-range records and a checksummed append/segment manifest. Bind identity, plan interval, carry basis, format, counts, SHA-256 and byte extent. Rust remains adoption authority.
- Report completed ranges asynchronously; bounded hash workers verify completed immutable objects while remaining lanes work. For oversize runs, Wires already has a durable basis. For retained runs, commit the ordered local-Wires/carry prefix first, allowing a range receipt to reference that prefix rather than a not-yet-existing global digest. Never adopt unjournaled outputs.
- Fold adjacent m20 partials into canonical balanced-tree nodes, preserving ordered operands and the existing odd-node rule. Use ≤8–16 workers and a byte cap, hash/check row coverage, fsync replacement and manifest before deleting children. No tempdir copy, giant argv, or unbounded thread creation. On crash validate every live object and transformation receipt; distinguish explicitly retired ancestors from missing live files.

### B. Make chi a reusable exact set artifact — standard algorithm, new format/integration

Prefer **immutable sorted compressed witness chunks** over raw u64 files followed by a second external sort.

- Buffer a bounded chunk of witnesses; range-check, sort, unique, and encode an indexed monotone sequence (Elias–Fano or block-delta), maintaining raw count, unique count, first/last, checksums and searchable position partitions. Preserve zero-witness range representation where valid.
- Feed these directly into the existing two-pass distinct-count and canonical m5 encoding logic. Use bounded reader/FD caches and position partitions or bounded hierarchical merges. Do not assume disjointness between ranges merely because the certified count matches the observed raw count.
- With observed 512 witness counts, ideal per-range EF is ~38.4 GB versus 193.5 GB raw. Budget **45–55 GB** at 100 GB allowing chunking/index overhead. At Pile, provision ≤20–22 bits/witness (~0.79–0.87 TB at the observed witness density), subject to measurement. This also eliminates the second raw-size external-run crest.

Alternative: a global exact bitmap costs 12.5 GB at 100 GB and 163.5 GB at Pile. It is attractive as a final union workspace or derived cache, **not** as a mutable sole checkpoint. Random writes, cross-range ownership, partial commits, and recovery make a shared bitmap riskier. Prefer immutable witnesses first; benchmark position-sharded bitmap reduction if merge throughput becomes limiting.

### C. Reuse final-layout fragments — next increment

The 66.81 GB fragments are approximately 30.86 GB block data/metadata, 8.34 GB m11/m12, and 27.61 GB m13. Canonical m1/m11/m12/m13 total 54.65 GB. Write complete 1,024-run blocks in final encoding once; only seam fragments require bit concatenation and re-encoding. Store implicit-grid m11/m12 values without redundant run numbers after validating the grid and store per-symbol m13 entries with range summaries/global prefix placement.

The current assembler already streams; the opportunity is avoiding duplicate representations and rereads, not adding another streaming abstraction. Stage verified canonical member extents, seal prefix offsets/directories/CRCs, then retire old fragments through journal transactions. Never concatenate arbitrary local writer groups: the private grid is not the canonical global grid.

## 4. Range geometry and capacity-managed scheduling

**Baseline safe step:** keep 64 lanes, use job-edge ranges bounded by rows, descriptors, estimated runtime, and worst-case fragment count. Start near 160–200M rows/range (~512–640 at 100 GB, ~6.5–8.2k at Pile), with parallel oversize fallback. This bounds fragment RAM and retry duration, but does not restore single-sort retention.

**Single-sort path:** at today's 17.105M slots the arithmetic minima are 4,968 ranges at 100 GB and ~64,574 at 1.3 TB, before job-edge packing. Merely requesting that count from the equal-row planner does not guarantee fit. Instead separate job sort capacity from immutable retained capacity:

- Allocate whole-job retained slot slabs from a global byte-credit pool, not a static per-lane arena. Dispatch a contiguous lookahead window with priority for the earliest unscanned range and its successor. Reserve enough credits for both before admitting unrelated work.
- As scans finish, compose only the contiguous prefix with `g+1` available to decide `end_open`. Enqueue replay immediately on any free lane, returning slabs only after replay finishes and consumers close. When credits tighten prioritize ready replay; avoid all workers blocked waiting for successor storage. At most 64 simultaneous compute tasks, not two 64-lane teams.
- For oversized jobs use the existing bounded parallel two-pass path. Keep exact tie classes intact. Interior job splitting requires separate seam/previous-rank/sideband proofs and is not a routine scheduling change.
- Example experimental envelope: 96 retained ranges ×64M descriptors ×24 B = 147.5 GB; 64 ×32M ×24 B sort scratch = 49.2 GB, and another 49.2 GB worst-case fallback arena. Total ~229 GiB before controls; **256 GiB hard pool**, explicit admission only, no hidden per-lane grant increase. At this geometry aim for ~1.5–2.5k ranges at 100 GB and ~20–32k on Pile, depending on fit. Keep a lower-memory fallback and test whether retention saves more than it costs in cache pressure.
- An optional compact RAM-only retained code stream at 8 B/descriptor could reduce the retained term 3×. Current `expand` uses `k1/k2` for equality and sideband; reconstruct them exactly from the View and `pack`, or retain proven equivalent tie boundaries. This is an experiment with genuine CPU/locality trade-offs, not a free optimization.

**Route capacity is a separate blocker.** `RowsFloor` charges layouts per band×team plus team-sized controls. At 100 GB layouts are 63.34 MB; proportional growth at Pile gives ~828 MB, leaving only ~3.4M slots under the current 1 GiB formula against a preliminary target of 13.68M. Refinement transient vector capacities may exceed the grant earlier. Separate shared immutable Route metadata and actual per-lane scratch accounting, preflight post-fit slots, and test an explicit fixed job budget. Do not rely on the two-pass local-refinement guard to solve this. Deep prefix refinement (619 digits) and serial View construction also need independent optimization; sliding handoff alone cannot fix Route occupancy.

## 5. Proposed release gates

| Gate | 100 GB | Pile |
|---|---|---|
| Working disk, post-compaction | ≤650 GB helper, ≤700 GB all phases | ≤8.5 TB target, ≤9 TB hard preflight envelope |
| Placement | Count unlinked and temporary extents by filesystem | Example: larger volume columns/View/locator/postings ~6.25 TB; smaller volume artifacts/assembly/output ~2.8–3.3 TB. Require ≥15% free-volume reserve and separately check front-stage peaks |
| RAM | Current 64 GiB lane policy baseline; explicit ≤256 GiB experimental pool | ≤256 GiB pool, ≤384 GiB tree anonymous PSS target including children, ≥300 GiB MemAvailable operating margin; measure swap/fault pressure |
| Scheduling | Scan/replay combined busy ≥90%, tail ≤10%; improve matched wall. Report configured and effective lanes separately | Same; retry unit ≤one bounded range plus checkpoint window; no unbounded K-dependent resources |
| Correctness | 69,146,841,904 B, SHA `312958d1…`, external cmp; 31,381,597,694 runs, 24,185,339,204 distinct chi | Independent reference/shard and query/document-boundary checks; do not claim whole-Pile byte parity without a reference |
| Recovery | Kill before/after each receipt, parent replacement, retirement and publication; corrupt live object must refuse by name; validated resume rewrites nothing | Repeat at scale with bounded FD/thread/heap telemetry, no orphan children |

The proposed ~7.9–8.1 TB Pile helper model is conditional on 100 GB density and the new formats. The 6.22 TB fixed-input/View/posting floor means range optimization alone cannot guarantee one-volume fit. Host free-space snapshots and a 1 TB memory label are not admission guarantees. In particular, multi-TB randomly accessed View/vocab mappings may thrash despite small anonymous allocations. Validate locality, major faults, physical I/O and elapsed throughput on a 200–300 GB intermediate rehearsal before Pile.

**Recommended next step:** land measurement fixes and replay-cost dispatch, then versioned incremental journaling plus removal of redundant groups/m15/repair-history copies. Next implement reusable compressed chi, then benchmark sliding retained scheduling. Do not raise the range cap before eliminating the multiplicative artifacts.

Open risks/questions: current end-to-end 100 GB acceptance pending; Pile column densities, deep Route fit, front-stage peaks, file-backed locality, and new-format crash recovery remain unmeasured. No exact-chi fusion claim.