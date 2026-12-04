# Amendment 8: byte type table, two anchors (2026-12-04)

**Headline — fresh 1 GB / `-m 256M`, four consumers: 244,354 → 169,763
whole-command major page faults (−74,591; −30.5%), 25m21s → 11m27.25s**
(operator-supplied pre-vocab numbers). Not a collapse to near zero. The 48G
and 256M products not only have the repository pin but compare byte-for-byte
identical (`cmp`). No `RESUME_ADOPT` in either run. See `1g-256m.log`.

**At these anchors the complete type table is larger than RAW.** This is not
an occurrence spool: its size is determined by the lexical alphabet. These
inputs have only 1.18 and 1.25 occurrences per distinct type. Don't extrapolate
the proposed 100 GB reuse factor to them (or their ratios to 100 GB).

## What is stored, read and sorted

`vocab` starts with `k+1` little-endian u64 **file-relative** offsets. Slice
`offset[id]..offset[id+1]` is the complete finite word: owned stride plus
8 trigger bytes, except for the unique terminal type, which has no overlap.
For `D = sum(stride[id])`, the payload is `D+8*(k-1)` and the entire file is
`D+16*k`. Offset/position metadata, bytes and faults are different quantities.

| RAW bytes | occurrences | types k | D (owned bytes) | overlap-included payload | offsets | file/RAW |
|---:|---:|---:|---:|---:|---:|---:|
|100,000,503|3,170,531|2,689,467|95,434,516|116,950,244|21,515,744|1.385|
|1,000,000,665|31,784,026|25,336,659|938,179,281|1,140,872,545|202,693,280|1.344|

`pfp_parse vocab` makes no sort calls. The output offsets are a lexical
prefix sum. Walking parse IDs in occurrence order, only `pos == ref[id].start`
requests source bytes. `PositionGather` caches the last two pages and refuses
any backward cache miss; each requested source page is fetched once, including
cross-page overlap. The writes scatter by lexical ID. `PFP_VOCAB_GATHER
source_bytes` counts bytes copied from the mapping, **not physical reads**.
The driver runs this after rank so that the census, grants, induction and
leaf choice are unchanged. A durable scratch receipt binds RAW, tape and refs
to the file size and SHA. It can verify/adopt the file independently of rank.

`pfp_rows` takes the RAW extent but **does not map or read its contents**. The
rank view maps the tape and type file, and builds private file-backed packed
rank→ordinal and ordinal→start columns (22,193,721 / 254,272,212 extra bytes,
respectively on the two inputs). At positive row offset, use the owner's
lexical ID and offset minus one. At offset zero, step back one tape ordinal
and use its last *owned* byte, or 256 when there is no previous ordinal. The
sentinel row at `p=n` uses the last owned byte too. For tied keys the expanding
rank is the successor's rank: the owner is the ordinal before it and the
offset within that owner is `stride - left`. These are not changes to row43.

The aligned PLCP walk compares chunks from the participating type entries,
seeking a carried prefix on the start column when it crosses occurrences.
Finite-key spans and seam witnesses address the type file. Still sorted:
owned **type offsets** within each routed finite-key range; still expanded:
rows in parse suffix/continuation rank order. Byte suffix positions never
become sort records. In particular, the headline `PFP_RADIX census_bytes`
is **not per-occurrence phrase content**: `finite_route64.hpp::Route::heads`
visits `v.is_head(r)` only. `build` counts `offsets(w,owned)` with `z.rows +=
freq`, then charges `2*stats.owned-1` logical bytes. `refine` adds present
next digits on deficient postings, not frequency times those digits. Vocab
changes where those bytes live, not their multiplicity or the census logic.
No per-occurrence→per-type census saving is latent at those call sites.

## Qualification protocol

Worktree `vocab-wip`; implementation through `0da93b12`. Release build:
`cargo build --release --offline --locked -j 8 --manifest-path xsa/Cargo.toml`.
The tested binary SHA-256 is in `100m.txt`. Affinity 0–47 throughout; `-j 8`;
no cache flush, swap limit or physical-memory cap. Host MemTotal 1,056,599,340
KiB, SwapTotal 8,388,604 KiB; requested workspace is not a measured RSS cap.
New scratch on `/mnt/nvme2n1`, initially over 6 TB available, output there
too. Retained receipts, columns, transient file mappings and the product are
not all included in the driver's logical `2*n` scratch projection. No attempt
was made to alter global scratch law or to qualify a bigger scale.

1. Read both full product pins with `git grep '^\* .*SHA-256:' --
   gates/receipts/pfp-scale/radix-multiword.md`. The independent oracle
   (`xsa/tests/pfp_rows_predecessor.py`) reads an actual row pipe, not a
   reconstructed row ordering. Qualification only: NumPy builds ownership from
   refs/IDs and checks coverage and every wire/vocab/RAW triple, including END.
   It passed first on the legacy raw-reading wire and again on the modified
   producer. A separate fixture suite checks byte LCPs against raw suffixes
   after deliberately zeroing **all** input bytes before invoking rows.
2. Raw-to-container commands use fresh `-T` and `-o` per attempt:
   `/usr/bin/time -v xsa build --pfp RAW --docs-map MAP -T SCRATCH -o INDEX
   -m DIAL -j 8 -v` (`--consumers 4` on both 1 GB runs). `sha256sum INDEX`
   is independent of the journal. An adoption voids a run. Input pairs:
   `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/real-v10-map100-S4bZm0/inputs/{raw,map}`
   and `.../sandbox/rolling-build-1g-U4MRhu/in/{raw,map}`.
3. The page fault measure is `/usr/bin/time -v` across **all stages** including
   initialization of writable file mappings. It does not identify which file
   faulted, and a smaller or larger count alone does not prove a physical IO
   saving. RAW was not read on the rows path even if this count stays high.

100 MB: **100,000,504/100,000,504 oracle positions passed; 1G-dial product
matched**. 44.40 s from RAW, 2.956 s to prepared, 41.185 s emit;
15,440 whole-build major faults. Previous reported 100 MB 1G run in
`../rows-onemode/README.md`: 58.13 s, 9,945 faults (different host activity
and affinity). Neither the size law nor those observations show a fault
collapse. P1 ID tape sorted directly, `PFP_CENSUS level=1 descend=0`.

Small gates: `build_pfp.py XSA` (includes adopt and same-length damaged-vocab
repair), `test_durable_piece.py` (5 tests), `build_agc.py XSA` all pass. No pin
edits. Source/fixture and scope: no `lean/`, product format, lift or public CLI
changes; no 10 GB or 100 GB runs. Full per-attempt logs and scratch retained at
`/mnt/nvme2n1/erikg/vocab-gates-Klsl3p`.

1 GB / 48G: **product matched**, 846,903,896 B. 343.83 s from RAW, 35.453 s
to prepared, 306.378 s emit, 169,777 whole-build major faults. Versus the
previous 48G/four-consumer receipt (326.59 s, 106,970 faults), that is 1.05×
the elapsed time and 1.59× the faults, not a demonstrated IO win. No adoption.
P1 ID leaf (`descend=0`); a sample of the live emitter's mappings shows the
vocab and parse, but no RAW. The rows stage's finite-span sources are now type
bytes; faults also accrue on the regular-file navigation/bitmap mappings and
while creating and populating the type table. The aggregate cannot separate
those contributions. At 48G the root radix tally was exactly
`2*938179281 - 1 = 1876358561` logical bytes; zero refined offsets. See
`1g-48g.log` for timings, hashes and the map sample.

**Remaining RAW consumer, outside `pfp_rows`:** `build_pfp.rs::stream_finish`
(and `context` on the non-fused path) still maps RAW. `feed_batch` decodes a
row position `p`; `context_position` feeds the **forward** slice
`text[p..p+min(9,rem)]` to the document-aware trie. This is not `p-1` and
is not the row producer. A whole-command major fault count can therefore
include corpus-text faults even with *none* in `pfp_rows`. This work does not
establish Amendment 8's stronger pipeline-wide RAW-access goal.

At 256M, rank **did** descend (`PFP_CENSUS level=1 descend=1`, level 2
`descend=0`): 1,023,982 symbols sorted on P2, followed by the unchanged
24-wave P2→P1 lift. Rows consumed the resulting P1 ranks, P1 tape and the
same byte-vocab SHA as at 48G. Thus a higher-level rank choice does not
require a second descent in this *row* interface. No ID-block type file was
built or exercised; a rows interface consuming unlifted P2 (or deeper) ranks
and resolving through multiple vocab files is **not** implemented or tested.

The 256M row planner counted 938,179,281 root offsets, then 2,300,731,969
refined-offset visits, depth 449, 5,580 ranges and 4,177,090,530 logical
census bytes. The 1,709,898,584 B peak posting extent overshot its advisory
406,433,290 B share. Before emit, while still routing, the sampled rows
process already had 156,214 major faults and no RAW mapping. `stream-finish`
did have a RAW mapping. These are *per-process samples*, not the whole-command
before/after metric; no attempt to attribute faults to individual VMAs.

The completed low-dial run spent 254.660 s from raw to prepared and 430.531 s
on emit/finish. Whole-command wait4 maximum RSS 3,133,912 KiB and zero swaps;
there was no 256 MiB RSS limit. Linux time(1) reported 2,449,840 filesystem
input blocks and 30,925,368 output blocks. These are not raw-text read bytes;
there is no matched pre-vocab physical traffic measurement. Pins and locality,
not a proportional reduction in NVMe traffic, are the conclusions here.
