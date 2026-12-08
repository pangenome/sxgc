# Session-scale LSM of BWTs: inexpensive widths, incorrect seam counts

**Verdict: no-go for integration as specified.** In a continuous session, `ab | cd` has one `bc`; the two independent BWTs return zero in total. That is a correctness failure, not a slow merge. The *cost* of keeping a small tail searchable looks promising: the measured components price eager compaction plus a per-token active-page rebuild at **0.095 ms/token amortized**, and a 1,024-byte width at **0.014–0.028 ms/query** for the base + sealed prefix + active page. But these are block-local widths. Even before seam repair, the latter timing is **2.16×** the one-block timing on long contexts present in every block (target ≤2×). Do not turn these timings into a new `xsa` mode or a generation throughput claim.

## What ran

[Harness](study.c) · [reproducer](run.sh) · [raw trials](measurement.log). From the study worktree root: `timeout 280 taskset -c 32 gates/concresca/lsm-session-study/run.sh`. No corpus files needed. Product baseline `bb9db110`; no product file, protocol, default or build path changed. This is an in-memory session experiment, **not** the PFP builder: the serial `libsais_bwt` kernel orders suffixes of **raw bytes** within one finite string; the PoC scans the resulting BWT to construct rank. No claim about parse sorting, large-file I/O savings or Pile performance.

- **Inputs.** 2,500,000-byte static base followed by a 65,536-byte tail. KiB means 1,024 bytes. The harness generates seeded English-ish six-word sentences from six small vocabularies. Each 4-KiB page has the same 1,280-byte passage spliced into its front: deliberate long hits in *every* block, not a language model of real sessions. The base and tail use different seeds. No Pile or fixture I/O.
- **Boundaries.** Build: resident raw bytes → BWT + frequencies, or resident raw bytes → queryable rank. Merge: two adjacent *raw slices* → copy into one buffer → rebuild. Query: prepared ranks + resident context → unsigned width only. Smallest falsifier: split `abcd` at 2 and ask for `bc`. Branch enumeration, locate, protocol and integration forbidden in this study.
- **Resources.** One serial thread on logical CPU 32 (allowed 32–47), AMD EPYC 7713; GCC 13.3.0 `-O3 -march=native`, no OpenMP. No dedicated RAM or swap cap set; 52,664 KiB process high-water RSS, no major faults or swaps. Fresh `/tmp` executable; text, rank and construction work arrays in RAM. Other host work coexisted. No disk traffic attributed or physical I/O measured.
- **Timing.** Monotonic elapsed time; one warm-up and nine timed batches per cell, reported as median of batch means, **not** individual request p99s. Construction reuses caller-owned 32-bit workspace and BWT output array; includes libsais internal setup, not synthesis or file loading. Ranked build includes rank allocation, initialization, fill and free. Timed width batches repeat 256 predetermined queries on hot resident indexes; checksums and all trial values are logged. This measures neither cold sessions nor contention from a generator.

## 1. Build and merge

Source: [`xsa/runtime/bit6/third_party/libsais/token-libsais.c`](../../../xsa/runtime/bit6/third_party/libsais/token-libsais.c), using its [`libsais.h` shim and public header](../../../xsa/runtime/bit6/third_party/libsais/token-libsais.h). Vendor hashes in the log. The [64-bit vendor README](../../../xsa/pfp/vendor/libsais64/README.md) identifies the narrow kernel as upstream v2.10.4. Neither public header exposes a merge of two existing BWTs or a byte-append update. `libsais_gsa` constructs from a raw input collection; it does not accept prepared indexes. Auxiliary BWT sampling, inverse BWT and internal LMS merge routines are not that interface. **Incremental BWT merge: not available here, no timing or invented speedup.**

| Resident input | BWT only, µs | BWT + rank, µs |
|---|---:|---:|
| 64 B | 6.937 | 7.836 |
| 4 KiB | 160.755 | 178.208 |
| 8 KiB | 339.829 | 366.562 |
| 16 KiB | 687.754 | 762.670 |
| 32 KiB | 1,396.244 | 1,507.808 |
| 64 KiB | 2,797.788 | 3,087.069 |
| 256 KiB | 11,524.957 | 12,664.498 |
| 2.5 MB (decimal) | 117,311.838 | 126,501.021 |
| 2.5 MiB | 121,959.694 | 133,025.751 |

**Both build predictions failed:** 4 KiB took 161 µs, not <100 µs; 2.5 MB took 117 ms, not <50 ms. Build or share the static base once, not per token. Even if charged once over a full 16,384-token session, building the ranked base adds 7.72 µs/token on average but still costs ~127 ms at open.

**Binary cascade over 64 KiB.** Sixteen 4-KiB leaves; 8, 4, 2, 1 rebuilds at 8, 16, 32, 64 KiB respectively. Each level transforms 64 KiB: **320 KiB of input to BWT**, of which 256 KiB at merge nodes is also copied once from the archive. These are logical byte counts, not memory bus traffic. Pricing single-prefix medians gives `16*T4 + 8*T8 + 4*T16 + 2*T32 + T64` = 13.632 ms BWT-only (11.060 ms internal nodes) or 14.937 ms ranked (12.086 ms internal nodes). Better evidence: time that exact carry schedule on *distinct* tail slices in arrival order, including the copies. Children need not be queried during this cost replay; rank arrays are built and freed, rather than simulating a serving process.

| Measured schedule | ms / 64 KiB | µs / appended byte | µs / 4-B token |
|---|---:|---:|---:|
| Leaf builds + rebuild-merged carries, BWT only | 14.785 | 0.226 | 0.902 |
| Same, all nodes ranked | 16.118 | 0.246 | 0.984 |
| Eager sealed-prefix rebuilds, **extra** ranked cost beyond leaves | 26.373 | 0.402 | 1.610 |

The first two rows buy visibility **only at seals**. Do not mistake 0.984 µs/token for the append cost of a live index. The eager alternative keeps one sealed tail prefix: at each subsequent 4-KiB seal, join it to the old prefix and rebuild (8, 12, …, 64 KiB = 15 internal nodes, 540 KiB transformed). It deliberately spends more merge work to reduce fan-out. Amortized time hides stalls: a last synchronous binary carry is roughly 5.90 ms of ranked builds summing the five size medians, before copies or queries; eager's last join is about 3.09 ms plus the active-page build and copy. These are cost estimates, **not** measured worst-case bounds.

## 2. Does summing intervals work?

For each block, restore the conceptual unique END at the libsais primary row (the library omits that symbol). Start with `[0,n+1)`. With `C[c]` including END and `rank(c,p)` counting occurrences before `p`, update each endpoint to `C[c] + rank(c,p)` scanning the context right to left. For each present byte value the rank directory has one prefix count and one occurrence bitmap per 64 BWT rows. One popcount resolves an endpoint; dead intervals stop early. END is not a byte, and a block cannot match by wrapping around.

A direct overlapping byte scan independently checks **every block's width** and the **single concatenated build's width**. The 1,024 tests per split include all 256 single-byte queries, sampled substrings up to 1,024 B and, for multi-block layouts, 512 substrings intentionally straddling a randomly selected cut. Direct and BWT results agreed for their respective texts. The proposed *equality between the two texts' counts* did not:

| Blocks in 64 KiB | Concatenated width > 0 (tests) | Tests with unequal sum | Total occurrences omitted across tests |
|---:|---:|---:|---:|
| 1 | 798 | 0 | 0 |
| 2 | 798 | 513 | 513 |
| 4 | 798 | 518 | 521 |

All 512 deliberately crossing cases lose at least the generating occurrence. Precisely, for a nonempty query, `whole width = sum(local widths) + #matching starts whose span crosses at least one internal cut`. This counts *starts*, not distinct values or pairs of blocks; a match spanning multiple cuts must not be counted twice. Block-local addition is exact for independent documents where cuts forbid crossing, not when cuts are storage decisions in a single continuous session. Treat true document boundaries separately. Duplicating 1,023 bytes naively at each cut also double-counts wholly contained shorter matches. An exact, ownership-aware seam correction (e.g. checking just crossing starts against the raw seam neighborhoods) is a follow-up to test, not something included in these numbers.

## 3. Width latency versus fan-out

**Median µs per width, sampled / shared.** “Sampled” is a uniformly selected start (with replacement) in the 64-KiB tail for each query length; other blocks often exit early. “Shared” uses starts 0…256 in the repeated passage, forcing all `k` byte iterations on every block. This latter workload maximizes step count, not necessarily cache misses. Same query sequence within each workload across all geometries. The large one-block control covers the *same base and tail*, not just the 64-KiB tail.

| Shape (actual blocks visited) | k=1 | 16 | 128 | 512 | 1,024 |
|---|---:|---:|---:|---:|---:|
| Tail alone, 1 | .012/.011 | .145/.123 | 1.077/.964 | 4.150/4.049 | 8.410/8.268 |
| Tail alone, 2 equal | .022/.020 | .293/.262 | 1.574/2.103 | 5.060/7.603 | 9.029/14.794 |
| Tail alone, 4 equal | .045/.041 | .616/.589 | 2.451/4.416 | 7.016/14.974 | 12.403/28.668 |
| Whole session, 1 (control) | .012/.011 | .208/.175 | 2.319/1.495 | 9.257/6.568 | 18.410/13.139 |
| Base + 1 tail | .022/.021 | .397/.355 | 2.314/2.928 | 6.696/11.036 | 12.283/22.278 |
| Base + 2 equal tails | .032/.030 | .551/.512 | 2.727/4.140 | 7.271/14.575 | 12.898/28.311 |
| Base + 4 equal tails | .056/.052 | .933/.864 | 3.636/6.049 | 9.525/24.437 | 15.996/42.125 |
| Base + 60 KiB sealed + 4 KiB active | .031/.030 | .510/.491 | 2.634/4.003 | 7.431/14.560 | 14.126/28.444 |

With `L` tail blocks + base, at most `(1+L)*k` interval updates, **two endpoint ranks** each. At `L=4, k=1024`, 5,120 full updates took **42.125 µs**, well under 2 ms in this warm test. This absolute prediction survived; the relative ≤2× claim does **not** hold generally. Four small shared-hit tail blocks alone cost 3.47× one small tail; base + four cost 3.21× one whole session. The eager three-block layout cost 0.77× the whole-session control on sampled k=1,024 windows (early exits, smaller ranks, also some *lost matches*) and 2.16× on shared ones. Even base + just one tail at k=16 shared was 0.355 vs 0.175 µs. Do not qualify an exact index on cheap early termination caused by a missing occurrence.

## 4. Freshness: per-token visibility, not necessarily a per-token global rebuild

The last byte is searched first. **Unindexed does not mean absent from the archive's alphabet or contexts.** After `aba` + `a`, a stale index still returns 2 for `a`, rather than the correct 3; it returns 0 for `aa`, rather than 1. Both are executable checks. A never-before-seen final byte *does* immediately empty every stale interval. More generally an old occurrence can survive while a newly completed occurrence or newly available following byte is missing. If the consumer requires counts/continuations against the just-appended session, the new bytes must be visible before its next query, even when stale widths are nonzero. Excluding a terminal suffix from next-byte predictions would require explicit EOF handling, not a change to the definition of width.

At 4 B/token a 4-KiB page seals every 1,024 tokens. Waiting for the seal leaves up to 1,023 intermediate tokens stale; a 64-B buffer still takes 16 tokens to fill. Publish a readable active view on **every token**. A ranked 64-byte rebuild took 7.836 µs, not an estimate for updating a whole 4-KiB page or its seams. With the simplest policy (rebuild the growing active page), the direct replay of lengths 4, 8, …, 4,096 on the first tail page averaged **93.772 µs/token**. A full 4-KiB build (178.208 µs) is a useful high-end estimate, not a real-time bound; moving to 16 KiB already costs 762.670 µs for a full rebuild. The replay prices materializing the rank from resident bytes, not a service-side atomic publication. A dynamic micro-index's floor would be ingesting the four bytes, updating search state and making it visible, without reconstructing the earlier page; this cost was **not** measured. It still needs exact suffix/seam semantics.

## Decision and next falsifier

For a follow-up experiment only, **keep the static base immutable, rebuild one active ≤4-KiB page per token, eagerly fold each full page into one sealed prefix**. At most two tail blocks (at most three searches including base); do not leave a trail of tiny independent micro-indexes. A plain binary policy can reach four sealed tail rungs plus a partial active page immediately before its final carry. Extra eager compaction is cheap over this *bounded* 64-KiB tail, not asymptotically cheap for an unbounded stream.

- **Append ≤0.5 ms amortized:** estimated `93.772 + 26,372.639 / 16,384 = 95.382 µs/token` = 23.845 µs/appended B, excluding one-time base preparation. First term already pays for full-page seals; no double-charging the leaves. Uses one representative page's live-build average and a measured full-tail compaction replay, not an end-to-end stream benchmark. Passes this component budget, not an individual-token deadline.
- **Query ≤2× whole-session single block:** at k=1,024 shared, budget 26.278 µs, eager cost 28.444 µs **before** exact seam correction; fail. Sampled 14.126 µs vs 18.410 µs for the control is not a substitute. Aggregate at 1–8 such widths: estimated append + search **0.110–0.208 ms/token sampled**, **0.124–0.323 ms/token shared**, versus the consumer's ~5 ms budget. These are additions of component timings on this corpus, **not next-byte query measurements**. Shorter queries can also miss the relative gate despite tiny absolute cost.
- **What remains:** achieve exact width on crossing starts first, including base/tail, tiny active buffers, and explicit document cuts. Then test actual next-byte branch counts across rungs/seams and EOF/other semantics, locate/anchors and full service cost; none were implemented. Re-test the same amortized append and query-ratio gates on the same emender trace and hardware as a one-block control, with 1–8 queries immediately after each append and seal-token latency reported separately. This study cannot compare a width directly with their reported ~1.19 ms/call + rebuild, or establish a move from 2.8–3.2 to 30–50 tok/s.
