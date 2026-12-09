# Hash the full words; sort the types; join once

**Continue the live build.** This is an exact byte-level naming prototype, not a product mode or a restart point. At 10 GB, 318,164,488 occurrences reduce to **234,472,723 distinct finite words** (73.7%), not a billion. The clean resident hash64 run took **75.21 s from raw input through three synced outputs**. The hash radix itself took just **1.69 s**. Comparing that kernel alone to a fused naming pipeline would miss most of the cost. The **continuous cold-A/resident-B/C run took 92.83 s vs 115.86 s for output-matched fused naming** (1.25×); all three files matched byte-for-byte. Thin won Job B twice. **Go for a bounded future pilot, not a 60 GiB production swap:** even the compact lexical table alone projects to 96–192 GB.

## What the split actually does

**Prefix-hashing was an error in the brief: hashing the full finite phrase is what makes the hash a candidate type identity.** The trigger scan writes end positions. In the ensuing forward gather, hash every byte from the start through the trigger overlap (no overlap at the terminal), with the terminal bit in the final mix. Same FNV-style hash + avalanche as the prior exact hash experiment. A raw prefix is neither the finite word nor evidence of equality. No copied word arena or position-to-ordinal rank dictionary here. We keep the source and ends for exact operations.

* **A: group and order.** Root-scatter `(hash64,ordinal64)` and run the [champion cycle kernel](hash-split/build.sh) with `high=hash, low=ordinal`. Only in-record integer digits in the distribution loop; ≤24-row insertion leaves use flat integer comparisons. American-flag cycles are **unstable**: hash digits alone would not preserve text order. The ordinal costs no later list sort, **not** zero radix work. The packed alternative is physically 12 bytes (u32 hash + still-u64 ordinal); the generated digit accessor left-aligns the u32. All `sizeof`s asserted.
* **Extract the dictionary.** Sweep sorted A. First-seen representatives in each equal-hash run retain their ordinal and count; compare later candidates against representatives by finite bytes, length and terminal. A true collision not represented in the dictionary would be undetectable without full-key evidence. That is why discovery verifies **all 83,691,765 non-head occurrences** even when there are zero hash64 collisions. It requested up to **3.080 GB** of byte-comparison operands and **3.699 GB** of useful type prefix bytes; these are logical extents, not device reads. At merge only genuinely colliding groups need phrase comparisons. Absence of unequal mates in one corpus is not a proof about future corpora; exact comparisons, not a birthday bound, establish equality here.
* **B: name exact types.** `Lex` is 24 B: two numeric big-endian prefix words and a collision-disambiguated **rank handle** into the hash-order type view. A direct handle instead of a second physical hash copy makes tail access and lexical-ID/offset writeback O(1). It is **not a lexical key**. The hash-order `Type` holds five u64s (hash, representative ordinal, count, lexical ID, next posting offset). Logical size 40K bytes for K types; this prototype reserves M slots with per-root gaps. Root-scatter on k1. Benchmark the three upstream/resident prefix kernels on fresh copies of this same root-placed input; use the winner. Within each equal-(k1,k2) type run, compare finite tails, then lengths/terminal; **never break a tie between distinct words with the handle**. In hash64, 18,501,690 such groups contain **113,435,552 types (48.38%)**, representing **134,245,685 occurrences**. This exactly recovers the old 16-byte ambiguity census but at *type* granularity. The clean winner made **556,848,574** deep calls with **25.151 GB** of possible tail operands (`memcmp` can stop early). These are not hash collisions, nor is 48.38% the fraction of all sort comparisons: radix distribution has no phrase comparator. The [prior deeper census](../receipts/radix-kernel-study.md) had 30.63 M / 9.25 M ambiguous types at 24 / 32 bytes; we did not widen this table.
* **C: pay the reunion once.** In lexical order prefix-sum counts, assign each handle its ID and disjoint list span, produce `(earliest raw start,stride,count)` refs. Within each hash-root stripe walk A and the type view **forward**, resolving only colliding groups against their full words. Store the position into its lexical span and the name into the ordinal tape. The source hash-order walk is sequential; **the destinations are not**. No subsequent occurrence permutation or separate position sort. The C timer includes these writes, then writing/syncing all three output files. C is not a free disk-sequential merge under an arbitrary memory bound.

## Identity gate

The bank location and exact product SHA/length pairs came from the [actual checkpoint parse journal](hash-split/logs/oracle.log), not from the prototype. One rate-limited read of the specifically named 10 GB fixture to private `/tmp` on root ext4; no live corpus, scratch or checkpoint accessed. Study workers pinned to CPUs 48–63; eight workers on the bank. SHA-256 of **2,545,315,904 bytes of tape** = `70907665c969b330e1deca9aa220cb0684d1db5b6f83cab0376f02c8f4a2a279`; **5,627,345,352 bytes of lexical refs** = `e6ed16e9db54d8c191c7a60c13869a073bc6ffbbde13bfc1693d2423a6983e55`.

There is no banked third list file in that journal. Independently run the **unchanged product** on the copy, reconstruct all 318,164,488 raw posting positions from just its tape and refs ([converter](hash-split/postings.cpp)); for each ordinal, advance the raw position by its reference stride, append into the lexical count span. `cmp` all **three actual files**, including all 2,545,315,904 list bytes. The split also checks the full inverse relationship between lists, ends, refs and tape after its timer. Order-independent checksums alone could not certify this. The [final local SHA pass](hash-split/logs/final-sha256.log) also matched the raw bank identity; the independently verified third stream hashes to `c18f1b615d9d750165f76d7569f460075aa86cd242349055f7a702dce27af6d2`. See the [.cmp and .sha256 receipts](hash-split/logs/).

[Forced test](hash-split/smoke.sh): four exact types / 75,000 occurrences, compare normal hash64 to a 16 B cell with **all hash bits cleared**. All six distinct pairs collide; same-prefix, different byte-17+ words first appear in **reverse** lexical order. The assertion requires a real lexical inversion of first-seen rank as well as byte-for-byte product identity. With no collisions, C merge took 0.624 ms, zero collision comparisons. Forced: **2.223 ms**, 150,001 comparisons, 11,500,092 operand bytes, 2.175 ms accumulated inside the collision branch. One hash root, not parallel throughput at scale. [Log](hash-split/logs/smoke-wide.log).

## Why uniform keys help A, but not B

Exact replay of the champion decision tree on sorted full-bank rows, **after** root placement. A census includes read-only unary tests; shuffle charges each non-unary eligible population once (not actual writes). Leaves are entries into the ≤24-row fallback, not assignment counts. Because A has duplicate hashes, frequencies over *occurrences* are not uniform; the hash of a distinct type is the approximately uniform variable.

|post-root depth|1|2|3|4|5|6–11|12|13|14|15|total shuffle GB|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|A 16 B|5.091|5.091|1.415|.0433|.00019|0|.761|.401|.079|.019|**12.899**|

Hash digits account for **11.640 GB**, ordinal digits **1.259 GB**. Most hashes separate or hit small leaves by the third post-root byte; OR-of-differences skips common high ordinal bytes. A: **2.534 shuffle / 2.688 census extent-equivalents** vs fused English prefixes **9.497 / 10.500**. At 40.25 G rows the observed A curve gives **1.632 TB** of 16 B shuffle vs **15.290 TB** for the 40 B text-keyed fused radix, *not* 15.29 TB multiplied by another 15 levels. At 42 G rows A occupies **672 GB** instead of 644 GB; a larger population can keep additional radix levels alive. B's keys are still English: **9.405 / 10.252** over a 5.627 GB type extent. The two shuffle masses add, not the two depth counts: at 4–8 G types, **0.903–1.806 TB** in B, **2.535–3.438 TB** in A+B using these curves before roots, census, leaves, tails or output. [All 15 depths, including leaf populations](hash-split/logs/full64.log).

## The 32-bit question: distinguish entangled from excess

For K distinct independently uniform words and H buckets, expected unordered colliding pairs `K(K−1)/(2H)`, expected entangled fraction (type shares a bucket with another) `1−(1−1/H)^(K−1)`, expected excess over occupied buckets `1−H[1−(1−1/H)^K]/K`. Duplicates of the same phrase do **not** count as colliding pairs. These are model expectations, not a cryptographic assumption or correctness criterion.

|distinct K|expected hash32 pairs|entangled types|excess types|expected hash64 pairs|
|---:|---:|---:|---:|---:|
|234,472,723 (measured bank K)|6.400 M|5.313%|2.681%|.00149|
|1 G|116.4 M|20.77%|10.79%|.0271|
|4 G|1.863 G|60.60%|34.93%|.434|
|8 G|7.451 G|84.47%|54.65%|1.735|

Thus “~11% at 1 G / ~40% at Pile” describes **excess**, not the share needing disambiguation. **~10⁻³ expected hash64 pairs is the 10 GB figure, not the full-Pile figure.** Even 4 G types (still just below 2³²) collide heavily in 32 bits; above 2³² collision-free naming is impossible. The Pile extrapolation is for distinct types. The fraction of *occurrences* needing merge reads depends on multiplicities and the particular hash; it is not determined by K alone.

**Measured 12 B cell:** 228,192,101 occupied hash values; 6,167,357 colliding buckets, **6,395,524 colliding pairs**, 12,447,979 entangled types (**5.309%**) and 6,280,622 excess (**2.679%**). In this actual corpus **17,108,133 occurrences (5.377%)** require phrase resolution in C. Discovery made 90,690,739 exact candidate comparisons (3.496 GB operand bounds). C made **24,107,107 comparisons / 1.754 GB operands** that hash64 did not need; **5.201 worker-seconds** inside the collision branch, including destination writes/timer overhead (not 5.201 wall seconds). Full merge was **3.586 vs 3.123 s**. Small groups are linearly searched; many-way collisions can be worse. Saving a quarter of the A cell made A radix **1.515 vs 1.687 s**; the complete resident runs were **68.06 vs 75.21 s**, including different scan/sync times. This is not a causal seven-second hash32 win: the same 32-bit path creates real random phrase reads while the source fits. Do not adopt 32-bit at Pile scale on this evidence. [Measured run](hash-split/logs/full32.log).

### Regimes and controls

At 10 GB the clean eight-worker split64 resident phases (s) were scan/hash **16.11/3.03**, root/A **1.17/1.69**, exact dictionary **17.59**, B root/prefix/tails **0.84/3.01/9.14**, C spans/merge/files+sync **8.44/3.12/11.06**. “Resident” describes the sort arrays, not zero IO from the raw scan and output sync. Peak RSS ~40.36 GiB (hash32 ~39.18 GiB); 52 GiB memory.max and no swap, not the earlier 16 GiB grant for *one prefaulted sort*. Unlike the **203.07 s** prior hash arm there is no word-arena copy, position-rank directory, cross-hash group sort, or comparison sort over every representative. Different service rates, scan setup and kernels preclude attributing the entire improvement to layout.

The initial in-session 24 B lexical race gave thin **3.294 s**, IPS⁴o **4.401 s**, FastGA **5.194 s**; the [fresh repeat with key/handle fingerprints](hash-split/logs/full64-confirm.log) gave **3.004 / 4.535 / 5.865 s**, again thin. Same already-rooted distinct rows each time, same eight-worker budget, prefix-only. Native `(handle,k2,k1)` layout puts the high key byte at the record end for FastGA; no timed key conversion. All three outputs checked nondecreasing, winner carries the full-product identity gate. Control comparisons must respect denominators: earlier thin **5.24** includes a payload gather, IPS⁴o **5.06** and champion fused **6.82** are 10 GB bank *occurrence-prefix* kernels; the **24.70 s** same-session thin-study fused control was **cold 1.6 GB raw**. None is the time from raw input to exact synced naming outputs. The mass/latency comparison here uses the new whole-pipeline and cold-kernel controls rather than calling a 75 s total slower than a 6.82 s partial sort.

The 1.6 GB cold A fixture used all **50,901,067** occurrences / **814,417,072 bytes**, 80 MiB max / zero swap, 0/198,833 pages resident. Sort through sync **14.568 s**, process reads/writes **0.849/1.476 GB**, 599 major faults. Fused 40 B historical/same-session-prior: **33.47/24.70 s** for *prefix only*, not through emission. 1.70× vs 24.70 s locally is not an end-to-end speedup. The historical 16 B thin arm was k1 only; this 16 B cell sorts the complete hash plus ordinal.

### Product and output-matched fused controls (same 10 GB input, eight workers)

|implementation|output contract through sync|seconds|
|---|---|---:|
|unchanged fused, 8 GiB advisory workspace, 4.67 GB tail spill|tape + refs|107.83|
|unchanged fused, 16 GiB workspace, tails fit|tape + refs|108.37|
|unchanged fused fit + independent one-thread posting reconstruction|all three|125.55 (108.37 + 17.17 plus launch/rounding)|
|fused fit with **native buffered posting writer**|all three|**115.86**|
|hash64, resident A|all three|**75.21**|
|hash64, **cold A** + resident B/C|all three|**92.83**|

For the spill control the standalone oracle list conversion took 25.73 s. **Do not charge fused a slow post hoc reconstruction** when the sorted rows are in hand. The fair three-output control adds only a [scratch-generated writer](hash-split/fused_lists.py) to the pinned product's final lexical shard loop, taking `pos` directly from the same rows whose IDs it stores. 512 KiB buffer per active shard; no per-occurrence syscall. Raw two-file base **108.37 s**; output-matched **115.86 s** (observed **+7.49 s** in separate runs, *not* an isolated causal writer wall). In the matched run buffered flushes consumed **9.636 worker-seconds** in aggregate, max **0.693 s per shard**; tiny per-row buffer inserts are inside the parse time. Parse **115.55 s**, then tape/ref sync **0.30 s**, remaining list sync **<0.01 s** (GNU time resolution). Overlapped worker seconds are not additive wall. Fit deltas for `name_s`: **20.99 → 29.54 s**; other phases fluctuated too. Incremental effect is measured with noise, not zero simply because the last sync was short. These fused controls retain the actual file-backed product mapping; they are not anonymous-copy sort microbenchmarks. [Base](hash-split/logs/fused-fit.log), [matched](hash-split/logs/fused-native.log), [per-file comparisons](hash-split/logs/fused-native.cmp).

**Verdict assumes the requested sorted positions are consumed.** Under that contract compare 92.83 (cold split) or 75.21 (resident split) to **115.86**, not 125.55. If downstream only needs tape + refs, **neither** design should emit lists: fused took 108.37 s; a two-output split was not timed. Do not subtract a fictitious 7.49 s or 25.73 s from split. Require the actual consumer in the next gate.

## One continuous cold-A → resident-B/C test, not stitched timers

**92.826 s** from raw input through synced tape, refs and lists, with hash64, the thin winner, and actual file-backed A. Root scatter directly to a preallocated **5.091 GB** file (no resident A output copy); close mapping, `fdatasync` and per-inode DONTNEED. Start a fresh user `systemd-run --wait --pipe --collect` unit with `MemoryMax=480M`, `MemorySwapMax=0`, 300 s runtime guard, taskset **inside**. All **1,242,831 pages nonresident**. The child checks actual unified-cgroup limits, sorts the entire file in place, syncs it, exits. The original 52 GiB/no-swap process reopens its sorted mapping and discovers types. No other pass pays to migrate these rows to anonymous storage. The parent records wall *across* the handoff and verifies destruction of the child cgroup by its exact path; the launcher checks the parent cgroup disappeared too. Before scan / cold A / B / C respectively, host **free / available GiB** were **29.0/390.9, 37.3/359.3, 56.3/356.0, 29.2/340.3** (MemAvailable includes reclaimable pages; not a private grant). [Raw nested timers and cleanup receipts](hash-split/logs/full64-cold.log), [three direct comparisons](hash-split/logs/full64-cold.cmp).

|joined phase|10 GB s|1.31 TB local-rate h, 4 G types|8 G types|
|---|---:|---:|---:|
|trigger scan|14.167|.516|.516|
|hash full words/gather|3.406|.123|.123|
|A root scatter|3.041|.107|.107|
|publish/sync/evict root file|4.650|.163|.163|
|A bounded radix through sync|12.528|.440|.440|
|unit launch/return, remap & cleanup beyond child kernel|.153|<.001|<.001|
|discover exact types (includes cold mapping reads)|18.596|.654|.654|
|B root / prefix / exact tails|.970 / 3.134 / 9.555|.005 / .015 / .045|.009 / .030 / .091|
|C lexical spans / merge|7.797 / 3.050|.037 / .107|.074 / .107|
|emit + sync three files|11.776|.226|.255|
|**actual wall / conditional projection**|**92.826**|**2.44**|**2.57**|

The **12.681 s** bounded-call wall *includes* the 12.528 child seconds, not another 12.528 on top. Roots, sync, remap and dictionary discovery are charged, not assumed free; the discovery step alone read **9.461 GB** at process level after handoff. These are elapsed phase deltas, not `time -v` totals which include validation/replay. No profiling replay or extra kernel-race trials in this run. Sparkline intuition fails across regimes: full cold A had **5.530/8.378 GB** process reads/writes and **4,012 major faults** in 12.53 s vs the smaller bank at 14.57 s. Separate 480/80 MiB grants, root sizes, kernel target, device service and dirty throttling: **do not interpolate between the two walls**. At the small gate rate A projects to **3.20 h** instead of .44 h.

### Mass ledger

M=318,164,488 and K=234,472,723 at the gate; at scale M=40.25 G (1.61 TB 40 B equivalent), K=4–8 G. Principal **logical** streams below, decimal GB/TB. R/W means one read **and** one write of the displayed magnitude. Radix census/shuffle figures are eligible data footprints, not a device counter; one-sided shuffle does not charge reads plus writes. Operand bounds are addressable bytes of both operands, not necessarily bytes read before the first unequal byte. Averages for verification scaled by **M−K**, tails/prefix by K. See [generated ledger](hash-split/logs/projection.log) and [equations](hash-split/project.py).

|phase and charged populations|10 GB: GB|1.31 TB: TB|
|---|---:|---:|
|scan input R / ends W|10.000 / 2.545|1.310 / .322|
|gather finite words R / end-column extent / staging W|12.545 / 2.545 / 5.091|1.632 / .322 / .644|
|A root: staging R / root W|5.091 / 5.091|.644 / .644|
|A post-root census / shuffle|13.685 / 12.899|1.731 / 1.632|
|discover A R / equality operands / distinct prefix R|5.091 / 3.080 / 3.699|.644 / 1.334–1.187 / .063–.126|
|type view + B staging W|9.379 + 5.627|.160–.320 + .096–.192|
|B root R/W each|5.627|.096–.192|
|B post-root census / shuffle / exact tail operands|57.690 / 52.927 / 25.151|.984–1.968 / .903–1.806 / .429–.858|
|C span lex scans / view ID+offset W / refs W|11.255 / 3.752 / 5.627|.192–.384 / .064–.128 / .096–.192|
|C merge: A R / type-view extent / start offsets R|5.091 / 9.379 / 2.545|.644 / .160–.320 / .322|
|C merge: tape+list destinations W|5.091|.644|
|materialize files: tape+lists+refs R/W each|10.718|.740–.836|

Not a sum of all bus transactions. No byte claim for cache-line overfetch, repeated field loads, insertion-sort shifts, comparison-sort assignments, tree-control traffic, per-group pointer chasing or physical writeback. Type reads need ends to locate each representative; each word lookup can request two u64 boundaries. Hash32 adds the measured phrase operands in both discovery and C. `C_lexical_spans` updates the view indirectly; random tape/list writes are real even if no additional permutation stage is named. The .644 TB A staging extent coexists with the .644 TB A root destination; neither is free just because it is temporary.

**Projection is not a capacity plan.** Scale scan by raw bytes, hash by raw+overlap bytes, A/discovery/merge by rows, B/span phases by types, output by `16M+24K`, fixed launcher setup once. This is one measured joined run, not an arbitrary combination of fastest phases. More duplicates can change discovery cost: holding *only* the exact-verification rate fixed would scale that work by ~385–433× rather than the 126.5× row scaling used for its whole phase. Tail depths, collision exposure, write locality, active subtree sizes and actual memory change. At K=4–8 G, the sortable B rows **alone** are **96–192 GB**, already over a 60 GiB grant; the logical type view is **160–320 GB** (this prototype reserves 40 × M bytes for M rows, i.e. **1.61 TB of virtual slots** at scale). Ends **322 GB**, raw text **1.31 TB**, plus output arenas. The reported two-hour extrapolation assumes study service rates and resident random payload accesses that the production grant does not provide. It is **not** a full-Pile ETA. Making B, exact verification and the destination scatter bounded without paying away the win remains an engineering gate, not a parameter change.

## Live decision: savings must beat *remaining* work

[Start](hash-split/logs/lifetime-a.log), [intermediate](hash-split/logs/lifetime-b.log), [latest](hash-split/logs/lifetime-final.log). Read only process identity, elapsed time and `/proc/3423834/io`, not the live corpus or its scratch. At **2026-12-09 14:42:05 UTC**, `pfp_parse` had run **2 d 20:43**, lifetime reads **13.5284 TB**, writes **16.0744 TB**, cancelled writes zero. Across **1,241 s**, **40.94 MB/s read + 38.59 MB/s write**. Short process-counter interval ≠ phase-attributed physical progress or device guarantee.

Hold earlier scenarios fixed: remaining physical writes in TB `15.290*a − (W_lifetime − Wpre)`. Keep 30 MB/s writes (one third of historical 90 combined) to isolate the updated lifetime counter; also price at the recent **38.59 MB/s**. Decimal units.

|pre-radix TB|physical/logical a|remaining TB|h @ 30 MB/s|h @ recent write rate|
|---:|---:|---:|---:|---:|
|0|1.0|−.784|contradicted|contradicted|
|1.61|1.0|.826|7.64|5.94|
|0|1.2|2.274|21.05|16.37|

The earlier 15.6/30.6/44.0 h are not still available. Negative does not imply finished. A restart cannot adopt the unlinked, possibly mid-cycle occurrence mapping as a verified exact hash/type checkpoint. Even granting the operator’s **19 h scan/root-gather toll**, the two positive recent-rate windows are shorter than the toll **alone**. At 30 MB/s only the 21.05 h window leaves anything (~2.05 h beyond the toll). Replacing the local projection’s scan/hash/root terms with that 19 h (not charging both) gives **20.69–20.82 h to end of candidate naming**, using optimistic local rates, *before* any externalization, integration, verification or restart failures. The incumbent window is to end of **prefix sort**, not to end of naming: comparison to complete outputs also needs the incumbent’s unpriced remaining exact-tail/name/output time. Do not interpret the ~quarter-hour difference in unlike endpoints as a winning margin.

Even A alone illustrates the rate risk: transplant the 10 GB cold child’s **13.908 GB combined process bytes × row ratio = 1.759 TB**. If all crossed a device at 90 MB/s that is **5.43 h** just in A (6.15 h at the recent 79.53 MB/s combined process rate). `19 + 5.43` already exceeds both 30 MB/s remaining-prefix estimates. Neither this sensitivity nor the .44 h local-rate A projection is a measured Pile time. Lifetime writes cannot select `a`, `Wpre`, or a completed digit.

**Future-build gate: GO for a bounded pilot of hash64 with a real consumer; NO-GO for a direct full-Pile deployment of this implementation, NO live restart, NO hash32 substitution.** The cold-A/resident-B handoff is correct and measured. The next gate is exact type discovery, B tail access and C destinations with the *entire* working set constrained at production scale, including proof of the output contract. Do not sum a cold A win and a resident B win if the latter does not actually fit.

## Audit and reproduction

Offline (no large input): `timeout 15 python3 -B gates/radix-study/hash-split/check_receipt.py` and `timeout 15 python3 -B gates/radix-study/hash-split/project.py`. [Provenance](hash-split/logs/provenance.log). The pinned cycle specialization changes record access only; no vendor code or benchmark binaries in Git. IPS⁴o/TBB and FastGA use the same pins/licensing as the prior [IPS⁴o](ips4o-arm.md) and [kernel](../receipts/radix-kernel-study.md) receipts. Job B competition is prefix-sort selection for a common downstream exact refinement, not three measurements of full lexical tails.

For regeneration use one **outer `timeout 1650 taskset -c 48-63 bash`** around the following block; separate private `/tmp` log and scratch directories; no other study IO on the sandbox device. User systemd manager, delegated cgroup v2 memory controller, root ext4 capacity, GNU tools and pinned external sources required. Only the explicitly named bank file is copied, at 64 MiB/s. Check that `MemAvailable` safely exceeds the grant before starting. Do not run on the live corpus or reuse a prior output directory.

```bash
set -euo pipefail
D=gates/radix-study/hash-split
export S=$(mktemp -d /tmp/sxgc-hashsplit.XXXXXX) L=$(mktemp -d /tmp/hashsplit-logs.XXXXXX)
trap 'rm -rf -- "$S"' EXIT
export FASTGA=/tmp/fastga-src IPS4O=$S/ips TBB_ROOT=$S/tbb
# FASTGA must be clean at 178afcbba2f79abc1686e3bd2b8a916969467e83.
git init -q "$IPS4O"; git -C "$IPS4O" fetch -q --depth 1 https://github.com/ips4o/ips4o.git 1ceaeda624fb098b0be499a26412af1654cdc8e6
git -C "$IPS4O" checkout -q --detach FETCH_HEAD
(cd "$S"; apt-get download libtbb-dev=2021.11.0-2ubuntu2 libtbb12=2021.11.0-2ubuntu2; for f in *.deb; do dpkg-deb -x "$f" "$TBB_ROOT"; done)
"$D/build.sh"
BANK=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/packed-10g-l2-b1-t4-r1-GWrxev/in/corpus
ionice -c3 pv -q -L 64m "$BANK" > "$S/raw"; test "$(stat -c %s "$S/raw")" = 10000000000
mkdir "$S/fused"
systemd-run --quiet --user --wait --pipe --collect -p MemoryMax=52G -p MemorySwapMax=0 -p RuntimeMaxSec=350 \
  taskset -c 48-63 env OMP_WAIT_POLICY=PASSIVE /usr/bin/time -v bash -ec '"$1/parse" "$1/raw" "$1/fused" 8 8589934592 51539607552; sync -d "$1/fused/parse.u64" "$1/fused/phrases.ref"' _ "$S" > "$L/fused.log" 2>&1
"$D/run.sh" 64 race full64-race   # SHA gate before further trials
"$D/followup.sh"                  # forced fixture, independent oracle lists, 64/32, small cold A
"$D/closing.sh"                   # full joined cold A, tail-fit product control, replication of B race
"$D/matched.sh"                   # scratch-only native three-output control
```

The original first race preceded the full-record fingerprint addition; its repeat also compares commutative sum/xor fingerprints of `(prefix,handle)` outside timers. During study development a shell launcher being edited re-entered after the **first 32-bit output** had been synced and lost that run’s timing log ([failed invocation](hash-split/logs/launcher-reentry.log)). No identity failure: checked those three original files against the fused outputs **before** rerunning ([cmp](hash-split/logs/initial-full32.cmp)). All reported 32-bit times are from the clean completed run. Do not edit the launcher in flight. Compilation of study variants overlapped parts of the initial control/race and some follow-up trials; single runs and different file-cache states do not estimate universal speedups. The closing output-matched control and confirmed lexical race ran serially. [Validation](hash-split/logs/check.log) and [cleanup](hash-split/logs/cleanup.log): private root scratch removed, no named hash-split cgroups remain.
