# IPS⁴o vs the naming radix: same 40-byte records, same 16-byte prefix order

**Running build: no-go.** At the decision gate (2.036 GB, 80 MiB, eight workers), the reference block samplesort took **88.12 s** through sync vs **33.47 s** for cycle radix: **2.63× slower**, not a cold rescue. In RAM the sign flips: **5.06 s vs 6.82 s** at eight workers, a **1.35×** local speedup. Consider testing a resident-only prefix kernel on a future build; do not interrupt this one.

### Head-to-head

|fixture|kernel|workers|wall s|busy CPUs|major faults|process R / W GB|device MB/s|IOS/MB|
|---|---|---:|---:|---:|---:|---:|---:|---:|
|cold 2.036 GB|cycle radix (prior)|8|33.47|2.30|34,417|13.38 / 6.54|595.8|18.7|
|cold 2.036 GB|IPS⁴o|8|88.12|0.98|64,400|15.47 / 11.28|375.5|25.1|
|cold 2.036 GB|IPS⁴o sequential|1|115.54|0.20|14,362|7.22 / 6.67|251.2|10.7|
|RAM 12.727 GB|cycle radix (prior)|8|6.817|6.46|0|0 / 0|—|—|
|RAM 12.727 GB|IPS⁴o sequential|1|38.349|1.00|0|0 / 0|—|—|
|RAM 12.727 GB|IPS⁴o|8|5.061|7.94|0|0 / 0|—|—|
|RAM 12.727 GB|IPS⁴o|16|3.408|14.05|0|0 / 0|—|—|
|RAM 12.727 GB|IPS⁴o|32 on 16 CPUs|3.190|14.32|0|0 / 0|—|—|

All RAM pages resident at start; no process IO during sort. Speedups over sequential IPS⁴o = 7.58×, 11.25×, 12.02× at 8, 16, 32. The last increment is small (~7%) on the **same** 16 CPUs, not evidence of scaling across 32 cores. Only the eight-worker row matches the banked incumbent team.

The first cold IPS⁴o window overlapped the final ~3 seconds of compiling a separate cached-header validation binary. We therefore ran an additional **serial** same-session control/repeat pair: cold radix **30.72 s**, IPS⁴o **91.50 s** (2.98× slower); **659.6 vs 283.2 MB/s**, **18.96 vs 28.75 IOS/MB**, process R/W **13.20/6.62 vs 14.51/11.27 GB**. The cold conclusion does not hinge on the historical timing or those first three seconds. A fresh resident pair measured **7.815 s radix vs 6.707 s IPS⁴o** (1.17× faster); the direction held, not the exact 1.35× factor. Repeats are not a confidence interval. [Raw arm logs and iostat samples](ips4o/logs/) are retained for all rows.

### Fault hypothesis and device stream

The literal hypothesis of a major fault per 40-byte record is false **on this gate**: 34,417 major faults / 50.90 M input records for radix (~1 per 1,479 records); IPS⁴o j=8 had ~1 per 790, not fewer. These are faults per *input population*, not per individual swap. The radix chooses among locally advancing cursors; incumbent IO is not 50.90 M independent 4 KiB reads. IPS⁴o did move whole blocks, but physically read **7.60** and wrote **5.54** extent equivalents (process bytes) vs radix **6.57 / 3.21**. At j=1 it did less IO than j=8 yet spent only 0.20 of a CPU on average: fewer bytes alone do not ensure lower wall.

Device columns are exact-window block-stat deltas for nvme0n1 (combined decimal MB/s, completed read/write requests per decimal MB). Complete-second `iostat -x` for j=8 IPS⁴o: **25.20 IOS/MB** over 87 samples vs **18.84** over 33 prior baseline samples. Whole-device counters are not exclusive. Especially on the j=1 trial, device writes were 21.66 GB vs process writes 6.67 GB. **Physical sequential share is not identifiable from iostat**: it does not report request LBA adjacency, and this account has no access to block tracepoints. Do not turn average request size, merges or SSD bandwidth into a sequential percentage. An application-level adjacency measure for block permutation is given below; it is not a device trace.

## Contract and fixture

Use the authors’ [IPS⁴o at `1ceaeda`](https://github.com/ips4o/ips4o/tree/1ceaeda624fb098b0be499a26412af1654cdc8e6), the Axtmann–Witt–Ferizovic–Sanders [comparison samplesort](https://arxiv.org/abs/2009.13569), not their radix sorter IPS²Ra. `ips4o::sort` is the sequential interface; `ips4o::parallel::sort(..., j)` is the parallel in-place interface (not an out-of-place PS⁴o). No separate unnamed “ps4o” implementation. [Upstream license](ips4o/LICENSE.ips4o) is permissive **BSD 2-Clause**, © 2017 Michael Axtmann, Daniel Ferizovic and Sascha Witt, not MIT. [Provenance](ips4o/logs/provenance.log) records upstream commit, include-tree and license hashes, compiler, private Ubuntu oneTBB packages and binary hashes. No third-party headers, object code, or library vendored. Plain upstream headers for wall times; a separate **untimed** observation build adds counters to a scratch copy.

Same `prepare.cpp`, same certified 10,000,000,000-byte input as the [previous gate](../receipts/radix-kernel-study.md). One `ionice -c3 pv -L 64m` copy of the named 10 GB bank to `/tmp` on nvme0n1; no live Pile data, scratch or checkpoint read. 1.6 GB raw prefix → 50,901,067 Occ / 2,036,042,680 B; full bank → 318,164,488 Occ / 12,726,579,520 B. Already placed in first-digit roots, same two reference multiset fingerprints. IPS⁴o gets the entire gather-order array in one call, not 256 independent invocations or 15 forced digit levels. No new decoration, key extraction, root scatter or inverse conversion. `prefix_occurrence` copies bounded finite-phrase bytes, pads with zeros and byte-swaps each u64; `Prefix::before` compares the resulting unsigned `k1`, then `k2`. Calling `memcmp` on the native Occ would be wrong. `pos,stride,ordinal` move with the keys but are **not** tie-breakers here.

**No calibrated PFP-comparator depth model exists in the prior radix harness.** Its stated 33.47 / 6.82 s numbers stop at prefix order. So do ours. Full finite-phrase order and full naming cost are **unmeasured**. In `parse.cpp`, production finds equal-prefix groups once, gathers required tails in position order, then sorts each residual with `tails.before` (finite-word comparisons and ordinal tie-break) and groups exact equals. One residual *sort* per group is not one comparison per group. Keeping this downstream stage would give both prefix kernels the same correctness obligation. If IPS⁴o instead used the **full** comparator throughout its splitter tree, every tied prefix comparison could consult the longer phrase; its splitters, equality buckets and recursion tree could change. Neither the prior hash arm’s arena comparisons nor the tie fraction is a latency calibration. We do not add an invented busy loop or claim a free full-order pass.

An exact post-timer census (not a sample) finds **27,302,664 / 50,901,067 = 53.64%** of small-bank records in 4,712,666 nonsingleton 16-byte runs. Full: **206,008,805 / 318,164,488 = 64.75%**, in 27,383,178 such runs, exactly the independent prior prefix census. The prior study found 134,245,685 full-bank occurrences sharing that prefix with a *different phrase type*. The rest of the tied mass is not necessarily cheap: identical words still need equality verification. Tied-record share is an exposure measure, not the fraction of comparisons that tie or the number of bytes a tie must fetch.

Cold: private fresh regular file, `fdatasync` and per-inode DONTNEED, MAP_SHARED, cgroup v2 memory.max 80 MiB, no swap (extent/grant 24.27×). Sort plus final fdatasync in wall. RAM: load new anonymous copy, prefault, memory.max 16 GiB, no swap; no flush. Setup, copy, seed extraction, correctness checks and tree instrumentation excluded. `taskset` **inside** each transient unit limits workers to CPUs 48–63. 32 workers deliberately oversubscribe 16 allowed logical CPUs. Passive OpenMP waits, two malloc arenas, default upstream block/bucket settings, GCC `-O3 -DNDEBUG -fopenmp -mcx16`, libatomic and oneTBB. Sampling is randomized; no fixed-splitter or deterministic timing claim. Every successful sort checks nondecreasing keys and full-record fingerprint, then counts equal-prefix runs.

## Why one call is not one distribution pass

`buildClassifier` chooses random samples **in the array**, recursively sorts those samples and selects splitters. `classifyLocally` reads a sequential stripe and flushes full per-bucket buffers back into that stripe. `permuteBlocks` follows bucket cursors in **blocks**, reclassifying a block head and skipping blocks already correctly placed. Then `writeMargins` repairs partial blocks. After that, nonterminal buckets still have to be sorted. Recursion is on sampled rank ranges and equality buckets, not on successive bytes; terminal insertion sorts still cost comparisons. Default target 2 KiB rounded down to a power-of-two number of 40 B records = **32 records / 1,280 B per block**, not a device page. Multiple stripes, cache misses, margin repair and residual buckets all matter.

### Measured extent touches (logical populations, not physical writes)

We counted every IPS⁴o partition range **once per node**, including partitions used to sort samples, then replayed the exact radix decision tree on the same checked keys. Below, one extent equivalent = `Σ records entering phase / n`. Radix census includes unary scans, shuffle excludes them. IPS⁴o classification and permutation are phases of *each* partition; their eligible mass is identical, but full blocks actually moved can be much less. Leaf entry counts are separate: the prior radix replay counts nonsingletons entering its ≤24 fallback; IPS⁴o counts the population passed to `baseCaseSort`, including samples. Neither claims insertion sort touches each record just once. No root placement counted. The full radix curve matches the earlier 15-depth log row for row.

|fixture|algorithm|census or classify|shuffle or permute (eligible)|sum of phase populations|leaf entry|
|---|---|---:|---:|---:|---:|
|2.036 GB|radix|9.120|8.151|17.271|0.695|
|2.036 GB|IPS⁴o|3.174|3.174|6.349|1.045|
|12.727 GB|radix|10.500|9.497|19.997|0.574|
|12.727 GB|IPS⁴o|3.646|3.646|7.293|0.960|

**Neither one classification pass nor one permutation pass for the whole order.** In the small / full IPS⁴o profiles, full-block flushes during classification wrote 2.555 / 3.131 extents. Subsequent full-block permutation payload *actually* read 2.280 / 2.790 and wrote 2.265 / 2.770 extents. These counters exclude margins, empty-block relocation, block-head probes, sampling swaps, insertion-sort moves and cache traffic. This is a reduction in logical distribution work, not a reduction in measured cold device bytes. A block sort can revisit a cold array to classify and then to permute, while a depth-first radix subtree can finish many logical levels in hot pages. These counters do not isolate the cost of any one mechanism.

**Sequential share, defined at the application rather than device layer:** in the common table denominator (eligible phase populations), forward census/classification accounts for **52.8% / 52.5%** of small / full radix work and **50% / 50%** for IPS⁴o. Other eligible work is not necessarily random. Using a different, observed IPS⁴o payload denominator (classified records + full permutation-block records read), sequential stripe classification accounts for 58.2% / 56.7%; the rest are block payloads. Within full-block permutation, the next read began exactly one block forward of the preceding read on the same worker only **6.26% / 4.34%** of the time; for writes **1.00% / 1.15%**. Each moved block is internally contiguous. Readahead and writeback can reorder or merge all of this; these numbers are explicitly **not** fractions of sequential SSD requests.

The observed splitter trees issued **1,588,949,486** prefix comparisons on small, including **66,664,732** equal-prefix calls (4.20%); full **10,534,164,129**, including **528,195,082** equal-prefix calls (5.01%). These include sample, classifier, equality and base-case comparisons. This is a workload-specific exposure count for inserting a more expensive comparator; it is not what a tree built with that comparator would necessarily do. See [small](ips4o/logs/profile-cold.log) and [full](ips4o/logs/profile-resident.log) raw profiles. Both were resident re-sorts for counting; their instrumented times are **not** cold/throughput measurements.

## 1.31 TB raw / 1.61 TB Occ: swap arithmetic

There is **no cold win** to transplant. Nevertheless, linear scaling at the measured local j=8 record rate gives `88.1188 s × 1.61e12 / 2,036,042,680` = **19.36 h for the prefix kernel alone**; sequential IPS⁴o 25.38 h, banked radix 7.35 h. These are full-extent extrapolations, not remaining-work estimates, and the all-resident seconds do not apply. A fresh IPS⁴o run would spend roughly **19 + 19.36 = 38.36 h** just reaching the end of this sort, vs the prior hybrid restart estimate **28.10 h**. The incumbent remaining-radix scenarios are **15.6 / 30.6 / 44.0 h**: IPS⁴o restart loses 22.8 / 7.8 h or saves 5.6 h, respectively, *only if* the local extrapolation carries. Add still-unpriced tail gather, exact naming and emission to either path; full naming time was not benchmarked. For a hypothetical safe in-place adoption drop the 19 h, **not** verification/handoff or downstream work.

As a sensitivity check, transplant the measured **process** IO volume, not the local wall: `(15.47+11.28) GB / 2.036 GB × 1.61 TB ≈ 21.15 TB` combined, or **65.3 h** if all those bytes crossed a device at the reported 90 MB/s combined. This is not a forecast either. The capacity ratio matches, not device, active-root sizes, worker count or memory per buffer; on the large run more buckets can remain nonresident. The prior 15.6–44 h range also depends on physical/logical write amplification and pre-radix writes, not a trusted progress counter. Neither a RAM crossover nor a speculative saving in the slowest scenario clears a restart gate.

## Can the live extent be adopted?

Any **valid permutation** of these records is legal IPS⁴o input; no widening, conversion or second Occ array required. That does *not* make the live file a checkpoint. At `303554ff`, `xsa/runtime/pfp/parse.cpp::parse` requires an empty scratch dir, creates and immediately **unlinks** `naming.records`, reserves and maps it, fills it, retires `occ.ends`, and calls `NamingRadix`. Only the mapping keeps the unlinked extent alive. A kill/restart does not reopen it. Worse, an in-flight cycle (or insertion-sort shift) temporarily holds a displaced record in a worker's local `Occ x`; a byte copy or freeze at an arbitrary instruction need not contain each occurrence once. Later naming also repurposes k1/k2. Input order is irrelevant; record *integrity* and stage identity are not.

For a future handoff: have all workers drain to completed cycles/tasks before any downstream mutation; persist a named, synced extent and atomically publish a versioned manifest bound to the input, record layout, `m,n`, completion boundary, histogram/parse metadata and integrity checks. Resume must verify it, recreate/validate output state, bypass **trigger scan and initial gather/root placement**, invoke the sorter, then run the usual tail gather, exact residual naming and emission. Validate ordinal coverage and payload, not just a nondecreasing prefix. Gate byte-identical `parse.u64` and `phrases.ref` against the product before rollout. No support for a live transactional handoff was added or tested. No instructions to interrupt the running build.

An in-place durable handoff on the same filesystem need not copy 1.61 TB, but quiescence, sync, verification, engineering and restart are not free. If a full validation read were necessary, 1.61 TB at **90 MB/s combined** is ~4.97 h of IO; a separate 1.61 TB snapshot copy (read + write) ~9.94 h plus space. These are bandwidth-only illustrations, not measured adoption times; a cache hit, verified checkpoint or different device changes them. Even with adoption, cost the **whole** candidate prefix sort on the adopted bytes unless measured on that progress state, not merely the remaining radix fraction. Without adoption, the operator’s ~19 h scan/root-gather toll remains.

## Reproduce or check the receipt

From the worktree root, GNU timeout around each command or the entire block. For an offline evidence check (no corpus or upstream checkout needed):

```sh
timeout 15 python3 -B gates/radix-study/ips4o/check_receipt.py
TZ=UTC timeout 15 python3 -B gates/radix-study/ips4o/summarize.py
```

To regenerate, run under `timeout 1500 taskset -c 48-63 bash` with `set -euo pipefail`. Create a **fresh private** scratch dir on root ext4; remove it on exit. These commands assume the study host, a working user systemd manager, iostat and TBB development files (for private packages, extract `libtbb-dev` + `libtbb12` with `dpkg-deb -x` under `$TBB_ROOT`; build script links with that private rpath).

```sh
export S=$(mktemp -d /tmp/sxgc-ips4o.XXXXXX) IPS4O
trap 'rm -rf -- "$S"' EXIT
IPS4O=$S/up
D=gates/radix-study
git init -q "$IPS4O"
git -C "$IPS4O" fetch --depth 1 https://github.com/ips4o/ips4o.git 1ceaeda624fb098b0be499a26412af1654cdc8e6
git -C "$IPS4O" checkout -q --detach FETCH_HEAD
"$D/ips4o/build.sh"
mkdir "$S/small" "$S/full"
BANK=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/packed-10g-l2-b1-t4-r1-GWrxev/in/corpus
ionice -c3 pv -L 64m "$BANK" > "$S/raw"
sync -d "$S/raw"
"$S/prepare" "$S/raw" 1600000000 "$S/small" 4
for j in 8 1; do "$D/run.sh" small ips4o 80M 20971520 "$j" "cold-$j"; done
systemd-run --quiet --user --pipe --wait --collect -p MemoryMax=24G -p MemorySwapMax=0 \
  taskset -c 48-63 "$S/prepare" "$S/raw" 10000000000 "$S/full" 6
for j in 8 16 32 1; do "$D/run.sh" full ram-ips4o 16G 4294967296 "$j" "resident-$j"; done
for spec in "small cold 4G" "full resident 16G"; do
  read -r data label cap <<<"$spec"
  systemd-run --quiet --user --pipe --wait --collect -p MemoryMax="$cap" -p MemorySwapMax=0 \
    taskset -c 48-63 env OMP_WAIT_POLICY=PASSIVE MALLOC_ARENA_MAX=2 \
    "$S/profile" ram-ips4o "$S/$data" "$S/$data/seed" - 8 0 nvme0n1 > "$S/profile-$label.log"
done
```

For contemporary controls build the **previous** `study.cpp` in a separate `$S/control` (`-std=c++20 -O3 -fopenmp` plus its usual pinned FastGA `gene.o`, never invoked by `base`). Symlink the private seeds as `control/{small,full}`. `S=$S/control run.sh` with `small base 80M 20971520 8 control-cold-8` and `full ram-base 16G 4294967296 8 control-resident-8`; repeat each IPS⁴o j=8 command with `repeat-` prepended to the label. Preserve `LABEL.log` and `LABEL.iostat` before cleanup (archived here losslessly with `gzip -n`). `check_receipt.py DIR` expects those files together. Historical numbers and methodology remain in the original [receipt and logs](../receipts/radix-kernel-study.md).
