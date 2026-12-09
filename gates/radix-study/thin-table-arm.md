# Thin-table arm: what costs less to sort, and who pays to put the payload back?

**Live build: continue. Future build: prototype the 24 B layout only with its consumer and a bounded permutation; do not replace the fused layout on this evidence.** The passenger hypothesis is right about cold **sort traffic**: 14.84 s vs the banked **33.47 s**, 9.69 vs 19.92 GB process IO. But the best measured cold sort **plus sorted payload** is **27.39 s** (14.84 + 12.55): **1.22×, not 2×**, against that champion. Our same-session fat control was **24.70 s**, *faster* than the split total. In RAM 4.51 + 0.73 = **5.24 s** vs banked **6.82 s** (1.30×) but vs same-session **4.40 s** it also loses. The 16 B first-stage headline (6.35 s cold) omits the second word; paying for it reverses the apparent win. No inference of a product speedup, still less a reason to throw away the live build.

### Timings by stage

Seconds for the complete population unless stated. Cold physical-process GB are read / write; whole-device request/sector deltas, kernel-only seconds, CPU seconds and residency are in [logs](thin/logs/). Device totals are not process-exclusive. RAM rows have no timed process IO or major faults. Cgroup caps constrain even tmp-file page cache.

|stage|cold s|cold process R / W GB|cold major faults|RAM s|
|---|---:|---:|---:|---:|
|fat prefix, historical|33.465|13.38 / 6.54|34,417|6.817|
|fat prefix, this session|24.697|13.34 / 6.62|33,786|4.404|
|B: 24 B, complete prefix|14.836|6.03 / 3.65|13,461|4.511|
|B: materialize ordered payload, shard routing|12.555|4.70 / 2.04|6,026|—|
|B: materialize ordered payload, request windows (RAM: direct gather)|130.956|41.19 / 0.97|11,085|0.730|
|A: 16 B, **k1 only**|6.354|3.37 / 2.22|6,946|2.091|
|A: **additional** k2 reunification + group sort|45.924|22.84 / 2.54|2,598|3.430|
|A: ordered payload after that fallback, shard routing|13.344|4.72 / 2.04|6,024|—|
|B: indirect 32 B consumer, stratified 262,144 accesses (**sample only**)|2.775|0.90 / 0|211,888|—|
|B: indirect 32 B consumer, **all rows**|525.548|173.98 / 0|42,162,380|3.305|

**Serial cold repeat on reconstructed unsorted seed:** fat **25.54 s**, thin sort **14.24 s**, routed reunion **13.94 s**. Total **28.18 s vs 25.54 s**, again ~10% slower than contemporary fused, though still faster than the historical 33.47 s. This repeat did not overlap harness compilation. On the repeated resident pair the prefix-only numbers were **6.90 s fat vs 6.52 s thin** (the sort-only direction flipped, a small 1.06×). Reusing the one measured 0.73 s RAM gather would bring thin to 7.25 s, **not** a second paired end-to-end timing.

Same host does not imply same service rate. Fat physical bytes were remarkably close while fat walls differed; single runs, variable background load and cache/device/CPU scheduling, not confidence intervals. The simple window-gather row is a valid full permutation, not a hypothetical bandwidth number. Reordering within output windows sequentializes the *source within each window*, not across the whole permutation. Shard routing paid for two temporary streams and won by an order of magnitude. Neither path moved zero bytes to rejoin. Routing’s 12.55 s splits into **2.05** routing requests, **3.90** fetching/filling, **6.59** restoring order (then final sync). The fat sort already had `(pos,stride)` in place when its timer stopped. To merely beat the historical cold run, reunion gets 18.63 s; to beat this session’s control it gets 9.86 s; to deliver a **2× total** against the champion it gets just **1.90 s**. Only the first allowance covers this routed permutation. A future trial should establish which downstream stages actually need payload, compare bounded routing against consuming only those rows, then gate complete naming outputs under pressure before considering a layout change.

## Experimental contract

Same two **populations**, not artificially padded allocations. On the certified bank the first 1.6 GB raw yields 50,901,067 rows (2.036 GB **fat equivalent**); all 10 GB gives 318,164,488 (12.727 GB fat equivalent). All eight-worker sorts start after identical first-byte root placement. The cold cap stays **80 MiB**: fitting more rows per page and a larger subtree per grant is part of the hypothesis. Cold extent/grant falls from 24.27× (40 B) to 14.56× (24 B) or 9.71× (16 B); it is not held constant by lowering the grant. RAM sorts use prefaulted anonymous copies and 16 GiB. An entire resident sorted table, 32-byte probe table or sorted output can itself require more than that; **24 GiB only for the resident payload gather/probe**, not as extra memory for sorting. No swap; CPUs 48–63 inside each unit. Cold timers include `fdatasync` of final output, after a per-inode sync/DONTNEED barrier. No host cache drop. RAM results stop at in-memory output. Separate stages start fresh, not with free hot pages from a previous timer.

`prepare.cpp` is unchanged (real triggers, overlap, padding). In setup the first-digit seed is split into a sortable table and text-order metadata. B carries `(k1,k2,ordinal)`, 24 B, and only `(pos,stride)` lives behind it. A carries `(k1,idx)`, 16 B; k2 is fetched from an **8-byte text-order side column** for the comparator experiment. The separate 32-byte access experiment actually consumes `(pos,stride,ordinal,k2)` at each idx. These layouts coexist in private scratch **for alternative experiments**; not all are needed by one design. The ordinal is the text-order row number; all indices and positions are u64 (40.25 billion rows at the 1.61 TB convention; the operator’s rounded 42 G also exceeds u32).

The [build](thin/build.sh) derives the thin cycle kernel from a hash-checked copy of `NamingRadix` at `2a2acb08`; only row type, second-word accessor, comparator and terminal depth change. B sorts 16 key bytes. A sorts eight first and **is not done** until its k2 fallback is paid. Neither uses ordinal as an extra prefix digit. Byte-equivalent prefix ordering, not a stable order among equal prefixes, is the oracle. Post-timer: monotonicity, bounds, two-component key/index multiset fingerprints, and independently banked full-payload fingerprints after reunion. B’s 16-byte ties must match the prior exact census; A’s restored prefix sequence is compared against B, with an index-bearing multiset check. Validation, fixture generation, cold barriers, and persisting resident intermediate copies for the *next* experiment are excluded. No claim to time the up-front gather from raw bytes.

**Not a product naming benchmark.** 16-byte ties still require production finite-word/terminal semantics, longer tails, ordinal tie-break and exact name emission. Production gathers required tails in text order before comparing, not necessarily one random SSD load per comparison. Neither the incumbent nor this arm times those stages; the 32 B surrogate is not a timed production comparator. [Prior benchmark and level curve](../receipts/radix-kernel-study.md), [IPS⁴o cross-check](ips4o-arm.md), [new raw logs](thin/logs/).

## The reunion kernels

* **Bounded, materialized permutation (cold):** stream sorted ordinals and route u64 requests to contiguous 524,288-row text shards using 32 KiB append buffers. A permutation hits each shard exactly its known length. Load each 8 MiB payload tile sequentially, answer its requests from RAM, write the 16 B replies in shard/request order. Rescan the sorted ordinals; each selects the **next** reply from a buffered forward stream; write a single, contiguous sorted payload file. No random per-row disk write, no unbounded inverse permutation. One worker, 98 shards here, temporary capacity 8+16 B per row. Temp IO and unlink inside the timer; setup preallocates files like the incumbent. This is more than “one cheap sequential write.”
* **Simpler ordered gather:** take 1,048,576 consecutive sorted rows at a time, sort `(ordinal,window-offset)` requests, read payload at increasing text positions, place answers into a RAM window, write that window sequentially. Single thread cold; no disk scratch besides output. Source scans revisit much of the file once per window. In RAM, no such reorder: eight workers stream disjoint sorted ranges and directly gather `payload[idx]` into sequential output ranges.
* **Indirect 32-byte consumer:** eight forward rank stripes, random `meta32[idx]` loads, all four words consumed/checked, no materialized payload output. In cold mmap, MADV_RANDOM on metadata to suppress large readahead on a fault. Forward-adjacent and same-4-KiB-page counters describe **consecutive application references in a stripe**, not physical LBA adjacency or cache hit rate. Timed checksum computation is included. Reading the stationarily held payload still costs something even when the client never asks for a sorted copy.

**Full indirect receipt.** Not an extrapolation from the sample: the cold 32 B consumer actually visited **all 50,901,067 ordinals in 525.55 s** (~96.9k/s), consuming 1.63 GB of useful metadata but issuing **173.98 GB** of process reads including the sorted driver, ~3,418 B/read row. 42.16 M major faults, ~0.83/row. Of consecutive references within rank stripes **5.80%** were on the same metadata page, **0.267%** exactly one row forward. Full-bank RAM: **3.305 s**, 4.74% / 0.252%, no process IO. The smaller 128 × 2,048 midpoint-window sample had predicted ~539 s at its 2.775 s sample rate (warm-up/distribution caveats); the completed full scan, not that estimate, is used in totals. [Complete-second device samples](thin/logs/iostat-summary.log) show **242.33 IOS/decimal MB** during the 525-s probe series vs **11.23** during B’s routed permutation. Device stats are not exclusive; request size is not an LBA trace. The permutation result and the probe checksum both match their text-order references. Total B + indirect consumer is **540.38 s cold / 7.82 s resident**, without producing a sorted payload file. Against routed cold 27.39 s the extra file passes are the *cheaper* way to consume all payloads. This is not a claim that production touches every row with a 32 B probe.

## Variant A: shallow ordering is not interchangeable with complete prefix ordering

For every member of every nonsingleton k1 run, fetch *one* k2 by ordinal (not one per comparison), decorate a 24 B work row, and `std::sort` each tied group on that copied word. Singleton k2 reads are elided; their k2 need not exist in the output for the order to be correct. Materialization still writes one row for **every** input. Cold, the same bounded window trick orders missing-key requests before fetching from the dense k2 column. RAM uses direct indirect loads. This is a reunify-then-compare implementation of A, not wishful 16-byte traffic all the way down the tree. Groups disjoint across root workers; the cold fallback timer includes final sync. The independent untimed `replay.cpp` counts assignments **to run storage**, not stack temporaries, using the same group input order; comparison totals must agree with the measured path. Repeatedly chasing text/idx on *every* equal-k1 comparison is another design; the counted exposure is not a calibrated time for that design.

|population|tied at 8 bytes: records / groups|k2 fetched once per tied record|k2 group-sort comparisons|assignments to run slots (replay)|tied at 16 bytes: records / groups|
|---|---:|---:|---:|---:|---:|
|small|47,335,133 / 2,088,760|92.99%|448,973,437|280,938,865|27,302,664 / 4,712,666 (53.64%)|
|full|305,136,863 / 8,418,179|95.91%|3,540,775,605|2,171,817,748|206,008,805 / 27,383,178 (64.75%)|

This is a full census, not just sampling the late ambiguous 16-byte prefixes. A needed **43.56 s of its 45.92 s cold fallback** just to gather/decorate; in RAM, **0.73 of 3.43 s**. The smaller *in-memory* k1 sort is not a complete 6.35 s cold/2.09 s RAM alternative to B. Through full prefix, A takes **52.28 s cold / 5.52 s RAM** (vs B 14.84 / 4.51). Through actual sorted payload A takes **65.62 s cold**. A more carefully routed k2 gather might improve A: its poor 43.56 s is a result for these windows, not a lower bound. Conversely a dense external k2 column is friendlier than dereferencing original variable-length phrases. For a literal compare-through-idx implementation with the *same comparison sequence*, two uncached 8 B k2 operands per comparison would request **56.65 GB** of key words on the full bank, or **7.17 TB** at scale, vs 0.309 TB fetched once per tied row. A cached pivot/reused page changes that; these are logical references, not IO requests or a time measurement. The earlier full bank’s 134,245,685 occurrences sharing a 16 B prefix with a *different type* are not a count of missed k2 loads, comparisons, or cache faults.

## What the level curve says at 1.61 TB

At fixed distribution the prior tree visits 9.497 non-unary shuffle populations and 10.500 census populations per row; **15.29 TB already sums the levels**. Do not multiply it by 15 again. Up through byte depth 7 (last k1 digit) costs 9.402 TB of the old shuffle; depths 8–15 cost 5.888 TB. B follows exactly the old tree. A follows the same non-unary tree to the end of k1; the measured A then uses a comparison sort on each eligible group, *not* eight more levels on 16 B rows. Per-depth numbers without rounding from the [projection script](thin/project.py); decimal TB:

|post-root depth|1|2|3|4|5|6|7|8|9|10|11|12|13|14|15|sum|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|fat 40 B|1.610|1.610|1.596|1.534|1.389|1.122|.542|1.257|1.091|.925|.771|.635|.508|.396|.305|15.290|
|B 24 B|.966|.966|.958|.921|.833|.673|.325|.754|.654|.555|.462|.381|.305|.238|.183|9.174|
|A 16 B (actual radix levels)|.644|.644|.638|.614|.555|.449|.217|—|—|—|—|—|—|—|—|3.761|

**One-sided movement ledger.** This convention charges a shuffle population once, as in the prior study (not both read and write). At scale, one u64 column = 0.322 TB, one sorted `(pos,stride)` = **0.644 TB**. A minimal B destination ledger is **9.174 + 0.644 = 9.818 TB**. It omits the gather’s reads and all intermediate writes. Below, the routed column charges actual *logical* request, reply and output writes (8 + 16 + 16 B = **1.610 TB**); no credit for writes just because a temp file is unlinked.

|layout / ordering strategy|radix shuffle mass TB|fallback write mass TB|routed reunion writes TB|one-sided total TB|
|---|---:|---:|---:|---:|
|fat, already united|15.290|—|—|15.290|
|B, inline k2|9.174|—|1.610|10.784|
|A, measured redecoration + run `std::sort`|3.761|0.966 materialize + 6.594 in-run assignments|1.610|12.931|

The 6.594 TB term is the observed 2,171,817,748 full-bank run-slot assignments × 24 B × population ratio, not a radix population or a prediction of 6.594 TB of physical writes. The comparison-sort term includes its small runs; the radix mass does not count insertion-sort shifts in ≤24-row leaves. This is an algorithmic ledger, not an exact like-for-like byte counter. A **hypothetical** all-level 16 B external-key radix would have `0.4 × 15.290 = 6.116 TB` shuffle mass, **before external k2 probes**; a k1/k2 two-width *radix* estimate would be `0.4 × 9.402 + 0.6 × 5.888 = 7.294 TB` before materialization and reunion. Neither is the implemented A time. At measured tie frequency, even fetching each needed k2 just once adds **0.309 TB useful reads** plus ordinal traversal and page/cache effects.

**Two-sided accounting explains why “width × levels” is insufficient.** For B the bounded permutation streams 24+24 (two sorted-table scans), 8+8 (request write/read), 16 (text payload), 16+16 (reply write/read), 16 (sorted output) = **128 B/row**, **3.542 TB logical reads + 1.610 TB writes**. Cold proc bytes validate the order of magnitude. A direct gather would stream one 24 B input and read/write 16+16 B, **2.254 TB nominal**, but the source is ordinal-indirect; the simple windows repeatedly crossed the whole source. A no-output indirect probe needs 24+32 = **2.254 TB nominal reads** without guaranteeing 32-byte *device* IO. If a shuffle were one read and one write of every participating record, a B+routing proxy would be **2×9.174 + 5.152 = 23.500 TB**, vs **2×15.290 = 30.580 TB** fused (1.30×), before separate census and leaf work. No physical IO asserted for a logical level; page residency can suppress or multiply it.

## Wall projection and live restart decision

Use `seconds × (1.61e12 / (50,901,067 × 40)) / 3600` — scale **rows**, not reduced record size again. Charge both sort and any reunion that a consumer actually requires. Local-device *full population* extrapolations, not ETA or phase completion; measured process IO similarly transplanted as a separate sensitivity. The 19 h scan/root-gather restart toll is the operator’s prior estimate; creation of separate metadata and any new production integration could change it. Do **not** charge a historical full radix on top of remaining work.

|cold scenario|gate seconds|local-rate hours at scale|restart hours incl. 19|projected combined process IO, TB|
|---|---:|---:|---:|---:|
|historical fused, already has payload|33.47|7.35|26.35|15.75|
|same-session fused, already has payload|24.70|5.42|24.42|15.78|
|B prefix **only**, no consumer|14.84|3.26|22.26|7.66|
|B + materialized, routed|27.39|6.02|**25.02**|12.99|
|B + materialized, naive windows|145.79|32.02|51.02|40.99|
|B + indirect 32 B consumer, all rows|540.38|118.70|137.70|145.23|
|A k1 only, **incomplete** even as prefix|6.35|1.40|20.40|4.41|
|A with k2 fallback, no payload consumer|52.28|11.48|30.48|24.49|
|A with k2 fallback + measured routed payload|65.62|14.41|**33.41**|29.83|

For context, if all 12.99 TB projected B+routing process bytes had to cross one device at the earlier 90 MB/s combined, just that transfer would take **40.1 h**, not 6.02 h. Neither extrapolation is a calibrated Pile time. Absolute working-set sizes, memory per worker, depth curve, ties, hardware and subtree locality change; keeping 8 MiB tiles and a 32 KiB buffer per shard *unchanged* at full scale is not the extrapolation. With a proportionally larger cap, grow payload tiles/stream buffers within the grant. B+routing also needs real scratch: **0.966 TB sorted keys + 0.644 TB metadata + 0.322 TB requests + 0.644 TB replies + 0.644 TB sorted output = 3.220 TB** gross at simultaneous preallocation in this implementation (excluding unrelated product scratch). Pure indirect consumption avoids those temporary/output files, not its random-read cost.

**A fresh counter, not another inferred digit.** Only `/proc/3423834/io` and process identity/elapsed time were inspected on the live job. [First snapshot](thin/logs/lifetime-a.log), [second](thin/logs/lifetime-b.log). At **2026-12-09 12:56:13 UTC**, lifetime process reads **13.212 TB**, writes **15.791 TB**, zero cancelled writes; the job had been alive **2 d 18:57**. Earlier it had 13.6 TB lifetime writes — **2.19 TB more**, not necessarily 2.19 TB of logical radix progress. Two snapshots 891 s apart give **58.61 MB/s read + 59.24 MB/s write**, ~117.85 combined, write share ~0.503. This is a short process-accounting interval, not phase-attributed device telemetry or evidence of how many levels remain.

Re-evaluate the **same** scenarios: `remaining physical writes = 15.290*a − (W_lifetime − Wpre)` TB. Preserve the earlier illustrative 30 MB/s write rate (`q=1/3` of 90 combined) to isolate the change in counter. Last column substitutes the *recent observed* 59.24 MB/s process write rate as another sensitivity, not a promise.

|Wpre TB|a|earlier h|updated remaining writes TB|updated h at 30 MB/s|at recent write rate, h|
|---:|---:|---:|---:|---:|---:|
|0|1.0|15.6|−0.501|contradiction|contradiction|
|1.61|1.0|30.6|1.109|10.27|5.20|
|0|1.2|44.0|2.557|23.68|11.99|

The negative row invalidates that model; it does not announce completion. Against the *old* window 25.02 h loses 9.42 h or gains 5.58 / 18.98 h. Against the updated positive rows it **loses ~14.75 / 1.34 h** even before verification/integration. No secure adoption shortcut: the live unlinked, possibly mid-cycle fat mapping is not a quiescent verified split-table checkpoint. No exact tails, downstream byte-identity gate, crash-restart or product changes in this study. Other `Wpre,a,q` assumptions can change the inequalities. There is no supported live switch.

## Reproduce / audit

No upstream checkout needed; no corpus needed for `python3 -B gates/radix-study/thin/check_receipt.py` or `python3 -B gates/radix-study/thin/project.py`. [Build](thin/build.sh), [sort/setup](thin/sort.cpp), [gather/fallback/probe](thin/reunion.cpp), [buffered permutation](thin/permute.cpp), [assignment replay](thin/replay.cpp), [exact synthetic test](thin/smoke.sh), [provenance](thin/logs/provenance.log). The synthetic test checks every output tuple against independent Python ordering on binary keys, duplicates and singleton k1s. Cold timing is a destructive sort of a fresh private work inode, **not** a second sort of already sorted bytes. Resident intermediate stages use fresh anonymous copies; persisting a copy to set up an independent later trial is not charged to the RAM kernel or masqueraded as a cold result.

On the study host from the worktree root, run the following whole block under `timeout 1650 taskset -c 48-63 bash`, with an empty private root-disk scratch and separate log destination. Only the explicitly named 10 GB bank is copied (once, rate-limited); all subsequent IO is on root nvme0n1. Do not use the live Pile, its scratch, a host cache drop, or an unconstrained cold run.

```bash
set -euo pipefail
D=gates/radix-study/thin
export S=$(mktemp -d /tmp/sxgc-thin.XXXXXX) L=$(mktemp -d /tmp/thin-logs.XXXXXX)
trap 'rm -rf -- "$S"' EXIT
mkdir "$S/small" "$S/full"
"$D/build.sh"
c++ -std=c++20 -O3 -fopenmp gates/radix-study/prepare.cpp -o "$S/prepare"
"$D/smoke.sh" > "$L/smoke.log"
BANK=/mnt/nvme2n1/erikg/TAPEREADER/sandbox/packed-10g-l2-b1-t4-r1-GWrxev/in/corpus
ionice -c3 pv -L 64m "$BANK" > "$S/raw"
"$S/prepare" "$S/raw" 1600000000 "$S/small" 4 > "$L/prepare-small.log"
systemd-run --quiet --user --wait --pipe --collect -p MemoryMax=24G -p MemorySwapMax=0 -p RuntimeMaxSec=240 \
  taskset -c 48-63 "$S/prepare" "$S/raw" 10000000000 "$S/full" 6 > "$L/prepare-full.log"
for data in small full; do
  mode=cold; [[ $data == small ]] || mode=ram
  "$D/run.sh" "$data" split cold > "$L/split-$data.log"
  for op in sort24 sort16 gather fallback; do "$D/run.sh" "$data" "$op" "$mode" > "$L/$mode-$op.log"; done
  "$D/run.sh" "$data" replay ram > "$L/replay-$data.log"
done
for op in permute permute-a; do "$D/run.sh" small "$op" cold > "$L/cold-$op.log"; done
"$D/run.sh" small probe cold 128 2048 > "$L/cold-probe.log"
THIN_LIMIT=720 "$D/run.sh" small probe cold 8 0 > "$L/cold-probe-full.log"
"$D/run.sh" full probe ram 8 0 > "$L/ram-probe.log"
"$D/run.sh" small control40 cold > "$L/cold-control40.log"
"$D/run.sh" full control40 ram > "$L/ram-control40.log"
OPENBLAS_NUM_THREADS=1 "$D/repeat.sh"  # optional serial repeat, uses numpy
python3 -B "$D/check_receipt.py" "$L"
```

Original timed sorts used the same derived kernel as the final build. The original small split scattered metadata directly; the final equivalent setup and full split use a 1 B/ordinal root directory and advancing input cursors to avoid excessive **setup** writes. The raw small/full fingerprints agree with the banked seeds. The initial cold sort/gather series overlapped a few seconds of harness compilation on the root disk. The first window-gather log also has an extra startup banner after its **completed and fingerprinted** run: a launcher being edited tried to reopen its exclusive output and failed before a second timer. Not a second observation or an uncapped measurement. Do not use these small nuisances to infer a universal ratio. All IO rates are local, no device-sequential fraction estimated.
