# Radix kernel study — 1.31 TB decision receipt

**Decision: do not stop the running build on the strength of these measurements.** On the real-key, 24.27×-memory cold gate the current kernel finished in **33.47 s**. Level-order ping8 had not finished after **203 s**, by which time it had issued **52.05 GB reads / 22.13 GB writes**. The prediction of ≥5× *faster* would require ≤6.69 s: the measured lower bound is already **6.06× slower**. Restarting adds ~19 h before a replacement even reaches this comparison. The live ETA is conditional: **15.6 h** under one explicit one-write-per-logical-byte model, **30.6–44.0 h** under two nearby alternatives below. Lifetime writes alone do not choose among them. Hash grouping is correct on the full 10 GB corpus, but its 6.60 s grouping kernel was only one part of **203.07 s** through the verified join, and the implementation is resident rather than a 60 GiB external solution.

## Measured matrix

Wall seconds for the entire requested sort unless marked **top digit only**. MB/s uses decimal MB of combined same-device IO/s; IOS/MB excludes flush and discard requests. Fault/s = major faults / timed seconds. RAM device activity can belong to other work. `linear h` is 1.61 TB / measured **record** throughput, not a forecast of physical TB/s. RAM rows are an all-resident counterfactual; top-only rows are not full-sort projections.

|arm|Occ GB|j|wall s|CPU %|major/s|proc read/write GB|device MB/s|IOS/MB|linear h|
|---|---:|--:|--:|--:|--:|--:|--:|--:|--:|
|pin-small-base|2.036|8|33.47|230|1028|13.38 / 6.54|595.8|18.7|7.35|
|pin-small-ping8 (censored)|2.036|8|>203|~134|~533|52.05 / 22.13|363.4†|23.5†|>44.6|
|pin-small-hybrid8|2.036|8|41.44|264|2362|20.55 / 6.85|661.4|18.9|9.10|
|pin-full-ram-base|12.727|8|6.82|646|0|0.00 / 0.00|0.3|130.0|0.24|
|pin-full-ram-gene|12.727|8|13.40|527|0|0.00 / 0.00|7.0|29.3|0.47|
|pin-width-top8|0.509|2|23.69|36|562|2.02 / 0.87|135.7|38.2|—|

† Complete interval iostat instead of end-of-sort snapshot.

[Run counters, major/minor faults, kernel-only times, order checks, complete-second `iostat -x` aggregates and test output](radix-kernel-study.log).

## Source audit

Gene Myers’s [FastGA at 178afcb](https://github.com/thegenemyers/FASTGA/tree/178afcbba2f79abc1686e3bd2b8a916969467e83) links `RSDsort.c` into FastGA, `MSDsort.c -DLCPs` into GIXmake. `RSDsort.c::radix_sort` is a **byte**, not binary-bit, MSD with a bounded stack of 20 cycle positions, sparse `alive` counts and a gap-4 then gap-1 small tail. The repo [license](https://github.com/thegenemyers/FASTGA/blob/178afcbba2f79abc1686e3bd2b8a916969467e83/LICENSE) is a BSD-three-clause style grant, © 2024 Myers, Zhou and Durbin. The file was present in the initial commit `feea47e` (2023-06-20); its later change `9dd8e1d` was by Myers. [ekg/FASTGA](https://github.com/ekg/FASTGA) is a GitHub fork **of** Myers; its rewrite branch e9ea406 has no RSDsort.c diff from this upstream.

[ekg/sort-tests](https://github.com/ekg/sort-tests) points to the plausible older source [ekg/bsort at c3ab0d3](https://github.com/ekg/bsort/tree/c3ab0d3308424030e0a000645a26d2c10a59a124), itself a GitHub fork of [pelotoncycle/bsort](https://github.com/pelotoncycle/bsort). `src/bsort.cpp::radixify` also has the distinctive bounded stack and gapped-shell cleanup. Last ekg commit at this pin: Garrison, 2019-04-17. Its LICENSE is the **GNU Library GPL v2**; not the FastGA license. This resemblance and the dates are not proof of derivation; found no bsort attribution in FastGA. No bsort source is used. FastGA is built externally for research; no third-party source or executable is distributed here. Binary-digit timings, where shown, are an independent two-way partition, not attributed to Gene.

## What the timer starts with

All source inputs were real: a single `ionice -c3 pv -L 64m` sequential copy of `sandbox/packed-10g-l2-b1-t4-r1-GWrxev/in/corpus`, the 10,000,000,000-byte [certified 10 GB input](pfp-scale/README.md), from nvme2n1 to private `/tmp` on **nvme0n1**. Neither the running Pile’s data nor its scratch was opened. `prepare.cpp` calls the original `scan_cuts`, `visit_ends` and `prefix_occurrence`: same implicit start, terminal, overlap, 16-byte zero padding, payload and initial first-byte root placement as `parse.cpp`. There are 318,164,488 × 40 B = **12,726,579,520 B**; the 1.6 GB prefix produces 50,901,067 × 40 B = **2,036,042,680 B**. These are not 10 GB of random u64s, nor suffixes of the raw input. Sort timings exclude scan/root placement unless specified.

Host at entry: 1.0 TiB total, ~344 GiB available, 5.1 GiB free, swap effectively full; ext4 `/tmp` had 1.2 TiB available. A 60–100 GB test would **not** reliably be nonresident and would consume the live build’s reclaimable cache. Use a real cgroup v2 memory.max + no swap, private new regular file, sync, per-inode DONTNEED, MAP_SHARED, never host drop_caches. 2.036 GB / 80 MiB = 24.27×; 12.727 GB / 480 MiB = 25.28×. This reproduces the *capacity ratio*, not the absolute bucket sizes, storage layout, 32 workers or the Pile’s device. The kernel can keep many cursor pages hot even when the whole extent is cold. More/smaller independent buckets become resident sooner in the small experiment. Conversely, smaller memory per thread makes fixed 256-stream/65,536-stream bookkeeping consume a much larger share of the grant. Neither effect can be scaled away by multiplying bytes.

Current `NamingRadix` is compiled unchanged. `ping8` / `ping16` hold a frontier of active disjoint prefix ranges, count then scatter by one/two bytes, streaming each parent into the opposite file. A unary does not copy. Small finished ranges are consolidated into A, not left with an invisible parity bit for a later stage to resolve. `hybrid8` traverses parents depth-first; at/below its per-worker threshold it copies the whole bucket to anonymous RAM, runs single-team `NamingRadix`, writes it back to A. Roots are independent and scheduled dynamically. This is a simple mmap-cursor implementation, **not** a block-buffered `pwrite` or O_DIRECT implementation; B is preallocated, not free RAM. Sync of both work files included in nonresident wall (kernel-only also logged); setup, hashing/checks, replay profile and cleanup excluded. RAM trials read a fresh anonymous copy before timing, no output flush. Gene expects the most significant key byte at the *end* of a record; swap k1/k2 once on input and invert on output outside timer, never pass native Occ in the wrong layout. RSDsort uses its own pthread static root cuts; bit arm independently uses two-way partitions over individual bits; our kernel offers descendant OpenMP tasks. Throughputs include scheduling, not just the inner swap instruction.

## Level curve: logical depth is not lifetime device writes

Exact 10 GB post-root decision-tree replay on checked sorted keys. A census includes read-only unary scans; partition counts the population of non-unary groups (>24 records), **not** number of physical writes or swaps. For a sorted interval, equality of first/last keys or their first differing byte is equivalent to OR-of-differences for this decision. `leaf` counts records entering the insertion-sort fallback; singletons not counted. Root already placed, depth 1 = second key byte. The bump at depth 8 is real: OR jumps skip past common bytes. Scale by 1.61 TB of **records** for the 1.31 TB **raw** case, decimal units, assuming the same distribution and stopping rules; larger populations can keep more groups alive.

|depth|census GB at 10 GB|shuffle GB at 10 GB|unary GB at 10 GB|leaf GB at 10 GB|shuffle TB at scale|cum. shuffle TB|
|--:|--:|--:|--:|--:|--:|--:|
|1|12.727|12.727|0.000|0.000|1.610|1.610|
|2|12.724|12.723|0.001|0.002|1.610|3.220|
|3|12.636|12.617|0.019|0.082|1.596|4.816|
|4|12.292|12.128|0.163|0.311|1.534|6.350|
|5|11.619|10.977|0.642|0.533|1.389|7.739|
|6|10.708|8.867|1.841|0.514|1.122|8.860|
|7|9.110|4.284|4.826|0.328|0.542|9.402|
|8|9.995|9.937|0.058|0.050|1.257|10.659|
|9|9.568|8.621|0.948|0.740|1.091|11.750|
|10|8.249|7.309|0.939|0.816|0.925|12.675|
|11|6.979|6.092|0.888|0.855|0.771|13.445|
|12|5.772|5.020|0.752|0.847|0.635|14.081|
|13|4.684|4.017|0.666|0.821|0.508|14.589|
|14|3.698|3.131|0.567|0.754|0.396|14.985|
|15|2.866|2.411|0.456|0.656|0.305|15.290|

Total **9.497** full-extent equivalents in non-unary partitions, **10.500** in census, **1.003** in unary census; 0.574 in small-leaf entry. On this tree both current and Gene’s all-equal test cause **zero actual shuffles at unary nodes**. A hypothetical implementation that unconditionally copies at *each already-visited census* would copy 10.500 instead of 9.497 extents (+10.6%); that is not the product baseline, and omits extra nodes if prefix jumping too were disabled. Gene scans repeated digits one at a time; ours can jump several in one census, including ending an all-identical 128-bit group. Present-symbol layout saves counter walks, **zero change** in which non-unary nodes need partitioning. Different leaf cutoffs change the tree. A 16-byte key permits at most 15 post-root byte partitions on a path versus 120 two-way bit partitions; 16-bit digit levels permit 8 post-root levels. Counting an 8-bit digit is not eight **binary passes**. Gene’s `-DLCPs` path in **MSDsort**, not RSDsort, records LCP information for fixed DNA k-mers in DNA-symbol units. A 16-byte prefix tie does not establish full finite-phrase LCP, much less downstream suffix LCP; reuse would need conversion and a correctness gate, not a claim of free end-to-end LCPs.

## Hash the occurrences; name the representatives

This is a separately timed end-to-end experimental *naming* path, not a new product mode. `scan_cuts` only counts triggers, root digits and symbol histogram; it does **not** give us a free exact dictionary. Copy each occurrence’s full finite byte word (including nonterminal overlap) once, sequentially, into a private arena. Compute a 64-bit FNV-style hash with avalanche and terminal discriminator. Root scatter `(raw_position,hash)` 16-byte fixed records and sort hash MSB first with actual RSDsort. No corpus fetch from sort comparators. A bitvector plus rank directory (16 bytes per 64 input positions), and the cuts, recover ordinals/arena offsets given raw position. This is a cost of using real positions rather than secretly using `(hash,ordinal)` and calling them positions.

Group by hash, **verify byte length/content/terminal** for all group mates. On disagreement exact-sort that group and split it; no probabilistic naming. For every exact group take earliest position, count, offset and 16 copied prefix bytes in a 32 B `Rep`. Order group members by position; lexically sort reps (parallel comparisons on their in-record prefix, remaining ties in the copied arena). Prefix-sum counts per lexical lane; visit each representative’s contiguous hash-group, stream its ordered positions to the lexical list file, write one `(head,stride,count)` ref, scatter lexical ID to the ordinal tape. Lists are NOT magically in lexical order just because equal hashes are contiguous. This join reads groups in lexical rather than hash order, permutes positions, and scatters IDs; we timed it, including all three files and fdatasync. It is not a second comparison sort of every occurrence. If consumers accept indirect hash-group spans, the lexical-list copy could be omitted; no credit taken for that here.

|10 GB, eight workers, 52 GiB memory.max, /tmp|seconds|
|---|---:|
|Trigger scan and ends|49.79|
|Position-rank directory|4.60|
|Copy phrase arena + hash|11.14|
|Root scatter + u64 key radix|3.13 + 6.60|
|Verify equal hashes / build reps|28.96|
|Collect reps + order positions within lists|11.82 + 0.69|
|Lexical sort of distinct reps|51.05|
|Join, emit lists + refs + tape, sync|35.30|
|**Total raw through synced naming outputs**|**203.07**|

The first ~10 s of the scan overlapped a cancelled anonymous-copy preload on the root disk. Isolated process bytes are in the log; no such preload during grouping/lexical sort/join. Extra post-timer profiling is not counted. **318,164,488 occurrences and 234,472,723 distinct exact words** (k/m=0.737). Hash sort 5,090,631,808 B + representative sort 7,503,127,136 B = **12.594 GB sorted**, vs 12.727 GB of 40 B records in the fused radix. Extent sizes are not total traffic; there is also a same-size staging extent for the hash roots, rank/cuts, 12.545 GB copied arena, representative collection and comparison working space. The join alone outputs 2.545 GB lists, 2.545 GB tape and 5.627 GB refs. At this scale the fast 9.72 s group ordering is not the whole cost or an end-to-end speedup over the banked pipeline.

Generated 10 GB parse tape `70907665c969b330e1deca9aa220cb0684d1db5b6f83cab0376f02c8f4a2a279` and refs `e6ed16e9db54d8c191c7a60c13869a073bc6ffbbde13bfc1693d2423a6983e55` match the exact SHA-256s in the independent `rname-stack-10g-045720` parse journal. An automated second check uses **only 3 hash bits** to force unrelated words to collide, requiring byte-identical tape/refs vs the real parse and monotone position lists reconstructing that tape. `k(k-1)/2^65` expected *pairs of distinct types* at uniform hash64: ~0.0015 here, 0.43–1.73 at 4–8 billion types. Not a correctness bound or a promise about FNV on adversarial text. A wider hash reduces collision work at increased stream size; verification still required.

At 1.61 TB of Occ, m≈40.25 billion (operator’s 42 G rounded). Hash pairs **644 GB** (672 GB at 42 G), reps **128–256 GB** if 4–8 G distinct types; 772–900 GB of logical records sorted, 48–56% of the fused extent. The naive time extrapolation 203.07 s × (1.31 TB / 10 GB) = **7.39 h** for *entire naming*, **not** an external-memory time or an additional 7.39 h on top of the old scan. The measured implementation allocated a resident occurrence-word arena and random-accessed rank/tape/reps; the corresponding ~1.63 TB copied arena alone cannot fit a 60 GiB grant. A production candidate would need bounded partitions, a separately priced ordinal scatter and external representative order under that grant. The 10 GB result certifies neither 7.39 h nor zero extra scratch at full scale.

## Stop/continue arithmetic (scenario, not a depth probe)

The operator reports **13.6 TB written over process lifetime**, ~90 MB/s **read + write**, and ~19 h scan+gather to restart. These have different denominators. Let `q` be the write fraction of combined physical bandwidth, `Wpre` TB written outside this radix, and `a` physical writeback per logical shuffle byte, constant *only for a scenario*. Estimated remaining writes = `15.290*a - (13.6-Wpre)` TB. ETA hours = that × `1e6/(90*3600*q)`; a negative means **model contradiction**, not completion. The kernel processes independent trees depth-first, dirty pages survive multiple levels, and a 4 KiB page may be redirtied repeatedly. The benchmark starts **after root placement**, unlike the lifetime counter. More input can raise the tail of the curve. The 1 GB historical 2.736 s/1327% CPU is full byte parse, not a 2.736 s radix (radix sub-timer 0.192 s).

At `q=1/3` (illustrative, not measured on the Pile):

|Wpre TB|physical/logical a|equivalent completed shuffle mass|remaining writes TB|remaining hours|
|--:|--:|--:|--:|--:|
|0|1.00|88.9%|1.690|15.6|
|1.61|1.00|78.4%|3.300|30.6|
|0|1.20|74.1%|4.748|44.0|

Under the first row only, 13.6 falls ~24% of the way from cumulative depth 11 to 12 (11.24/15 **equivalent** digits, not the live instruction). At `q=0.5` the 15.6 h becomes 10.4 h; at `q=0.25`, 20.9 h. The actual remaining fraction/time is **not identified**. Compare `19 h + T_new_radix` with the remaining hours, not with the full old sort time. For a proposed 6 h new radix it takes >25 h to justify restarting (2.70 TB *future physical writes* at 30 MB/s). Under the first scenario **no** restart can recover 19 h. In the others it might, but requires a gated replacement and a better measurement. The hash design changes the scan and cannot be substituted at the current instruction. Before killing the live run, obtain phase-attributed `Wpre`, sustained `q` and progress such as completed top-root ranges; pair physical counters with logical coverage, not just a longer iostat trace.

## In-record width: actual discrimination, not a fabricated sort time

`Occ::k1` and `k2` are **u64 each**, not two bytes. The existing in-record context is 16 bytes. On the exact sorted 10 GB dictionary and multiplicities, including short-word zero padding:

|copied phrase prefix|record size|Pile extent|occurrences sharing prefix with any occurrence|occurrences sharing prefix with a *different phrase type*|distinct types in those ambiguous groups|
|--:|--:|--:|--:|--:|--:|
|16 B|40 B|1.610 TB|206,008,805|134,245,685|113,435,552|
|24 B|48 B|1.932 TB|127,878,374|36,245,375|30,628,717|
|32 B|56 B|2.254 TB|107,639,382|11,548,360|9,249,209|

24 B removes 73.0% of the *between-type ambiguous* occurrence mass; 32 B removes 91.4%. Repeated identical phrases can still require equality verification. These counts are not comparator calls, extra shuffle levels or IO saved. Widening streams +20% / +40% per full-population pass, before any extra levels. Gather would have to copy the next 8/16 finite-phrase bytes once, in text order, with identical length/terminal handling; no random corpus fetch while comparing. Only discrimination was measured: no 48/56 B external sort wall or net IO certified.

For the actual hash64 sort, logical shuffle replay (root placement, then Gene's >15 cutoff) counted shuffle populations by byte: `318164488` (root), `318164488, 318164488, 216038653, 2991269, 13068, 0, 0`. Roughly **3.69** extent-equivalent shuffles of 16 B records, not 64 bit-partitions. At 40.25 G occurrences additional levels may survive. Zero unequal-hashmates found in the full data, but 83,691,765 non-head same-hash occurrences were compared in the first verification sweep. Peak RSS 36,817,052 KiB (includes post-timer profiling). Never assume exact equality from the absence of collisions in one corpus.

## Reproduction and boundaries

Linux 6.8.0-139-generic, g++ 13.3.0, sysstat 12.6.1, Samsung MZQL215THBLA-00A07. From this worktree (`d1fe8f0c` product base), e.g. with GNU timeout around each command or the whole block:

```sh
export S=$(mktemp -d /tmp/radixstudy.XXXXXX) FASTGA="$HOME/path/to/external/FastGA"
# External checkout at the pin above; see both upstream licenses before building.
timeout 90 taskset -c 48-63 gates/radix-study/build.sh
timeout 30 taskset -c 48-49 gates/radix-study/check.sh
# RAW here is ONLY a private /tmp copy of the banked corpus, not the live Pile.
mkdir "$S/small" "$S/full" "$S/hashfull"
timeout 180 taskset -c 48-55 "$S/prepare" "$RAW" 1600000000 "$S/small" 4
timeout 180 taskset -c 48-55 "$S/prepare" "$RAW" 10000000000 "$S/full" 6
for v in base ping8 hybrid8; do
  timeout 240 taskset -c 48-63 gates/radix-study/run.sh small "$v" 80M 20971520 8 "pin-small-$v"
done
for v in ram-base ram-gene ram-bit; do
  timeout 180 taskset -c 48-63 gates/radix-study/run.sh full "$v" 16G 4294967296 8 "pin-full-$v"
done
timeout 480 systemd-run --quiet --user --pipe --wait --collect -p MemoryMax=52G -p MemorySwapMax=0 -p RuntimeMaxSec=460 \
  taskset -c 48-63 env OMP_WAIT_POLICY=PASSIVE MALLOC_ARENA_MAX=2 "$S/hash" "$RAW" 10000000000 "$S/hashfull" 8 64
sha256sum "$S/hashfull/parse" "$S/hashfull/refs"
```

Use the exact `begin_epoch`/`end_epoch` in the arm log with `iostat_summary.py LABEL.iostat BEGIN END`; it omits partial seconds. `devR/devW/rios/wios` are same-device exact-window Linux block-stat deltas, not process-exclusive. `procR/procW` are separate process counters; `major/minor` from getrusage. IO counts and request sizes characterize the device request stream, **not LBA-distance measurements**. Merged IO, readahead and background writes matter. Single realizations, no confidence intervals, no Pile trace claimed. Seed and every checked output use a full-record order-independent sum/xor fingerprint plus exact nondecreasing keys (hash arm uses actual SHA output gates). `check.sh` also compares independent parse columns and validates the postings layout under forced collisions. No index, parser, Pile checkpoint or production kernel changed.

During setup the user manager accepted `AllowedCPUs=48-63` without actually delegating cpuset; `/proc` exposed 0–255. Early pilots and the first full resident mmap timing are **not qualified**. Fixed with `taskset` **inside** systemd-run and checked affinity in the measured sorter. The curve (pure function of sorted keys) is independent of affinity. Exploratory 65,536-way DFS was stopped after 197 s on the 2.036 GB / 80 MiB fixture, already 27.87 GB process reads and 17.79 GB writes, no completed sort/speed claim. Neither that elapsed lower bound nor the earlier 36.1/67.9 s DFS pilot is a pinned A/B timing. The raw one-time copy used one limited stream, benchmark stages were serial on the root disk, no global cache operations. Memory.max is physical pressure here, not the product's `-m` advisory dial.

## What the storage measurements establish

At the matched cold gate the extent initially had **0/497,081** pages resident for baseline, **1/497,081** for ping8. Baseline averaged 2.30 busy CPUs of eight, ~1,028 major faults/s and 595.8 MB/s device reads+writes; 157,254 read and 214,839 write requests, ~85 kB/read and ~30 kB/write. It is I/O-sensitive and substantially below eight busy cores, but the reported sub-one-core, 90 MB/s absolute Pile behavior is **not** reproduced. A cycle keeps one record in a register; it touches the current page at one of a bounded set of monotonically increasing cursors. A key-dependent choice of *which cursor* is not a uniform random seek across the whole extent at each swap. There were far fewer major faults than 50.9 M records, never mind the count of swaps. Page cache, readahead, page sharing, dirty throttling and recursive bucket locality all intervene. IO request sizes are inconsistent with exclusively unmerged 4 KiB requests; without block-LBA traces we cannot classify every IO as sequential/random.

Breadth-first ping8 was stopped by its 210 s whole-arm timeout (includes setup); last live snapshot 203 s after the printed begin epoch, before completion, no final digest on that arm. 108,175 process-lifetime major faults, 271.47 CPU seconds, read_bytes=52,049,313,792 and write_bytes=22,126,678,016. `iostat -x` over 202 whole sort seconds: 2523.9 r/s, 248875.3 rkB/s, 6020.8 w/s, 106039.4 wkB/s, **23.51 IOPS/decimal MB**, vs baseline **18.84**. Logical sequential input **did not** produce a better physical request stream here: revisiting the whole frontier evicts data between levels, mmap scatter brings destination pages into cache, and finishing tiny children reconciles output parity. Mean request size does not isolate which of those mechanisms dominates. Linear full-radix extrapolation from this lower bound is **>44.6 h** at the test device rate. Disk algorithm is not a universal theorem: buffered per-stream block writes, larger per-thread RAM, a different root schedule or a third-party external sorter may change the result.

Baseline physically wrote 3.21 extent equivalents vs the **10 GB curve**'s 9.50 logical shuffle equivalents. Blindly transplanting that write ratio gives only ~5.2 TB *total* Pile radix writes, already less than the observed 13.6 TB lifetime. This mismatch is why the 89% illustrative progress fraction is not a trustworthy kill trigger. Local baseline linear projection is **7.35 h** (and uses ~596 MB/s, not the observed 90 MB/s). Multiplying that rate blindly into the running device’s bandwidth is not calibration of the remaining work.

Hybrid8 finished **41.44 s** with 2.5 MiB of anonymous bucket allowance per worker (20 MiB total); 20.55 GB process reads and 6.85 GB writes, 2.64 CPU cores busy. Baseline wins this full-sort cold comparison by **1.24×**. Hybrid still revisits/streams files, whereas a resident subtree of the baseline can finish in its dirty pages without an extra extent. Even granting the hybrid its local extrapolation **9.10 h**, restart ≈**28.10 h** vs the conditional current 15.6/30.6/44.0 h: respectively 12.5 h lost, 2.5 h saved or 15.9 h saved. No measured >=5× speedup to confidently offset the restart, and no production gate. Decision stays with the operator.

All-resident on the **complete** bank: current kernel 6.817 s, 646% CPU, zero major faults and no process IO; FastGA RSDsort 13.400 s, 527% CPU, also zero major faults/IO. These results support post-root parallelism once resident, not a universal advantage for a bounded cycle stack. Current was **1.97× faster** here and is the hybrid leaf choice. The separately timed bit arm is a different algorithm. One cannot apply the RAM timing to a 25×-memory mapping. The 28-minute gate did not fit complete full-bank *cold* sorts, separate 10 GB timing ablations of skip/layout/gap tails, or net timings of widened records; those are unmeasured, not inferred wins. A follow-up should compare a genuinely block-buffered external hybrid against the current kernel on a larger physically capped extent and device reserved for the test, then gate complete product bytes before any rollout.

Width probe isolates **one** post-root scatter, rather than crediting a 16-bit arm for merging levels it has not yet run. `prepare` on first 400,000,000 bytes, 12,721,197 records / 508,847,880 B, 20 MiB memory.max, two workers. `run.sh width top8|top16 20M 5242880 2 LABEL`. Top8 23.69 s through sync, 0.36 cores busy, process R/W 2.02/0.87 GB. Do not treat top-only timings as the wall of an eight-level sort; the later active-tree mass changes with digit width. No unmeasured 16-bit full-sort ETA is defensible.
Top16 was still in that same first scatter at 26 s (censored; 253 MB process reads, 229 MB writes at snapshot). Combined with the 197 s DFS pilot this does not demonstrate a win for 65,536 streams. No qualified full-size separate bit-only speed was obtained before cutoff; it passed the fixture. The actual FastGA byte kernel was fully timed.
