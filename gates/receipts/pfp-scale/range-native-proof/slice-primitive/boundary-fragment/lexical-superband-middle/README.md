# W29: middle lexical superband carry, end-boundary and boundary m1 block stitch

Base: main `00a3cc86` (W28). Isolated worktree only; no push/merge. No
Emender/Tier-2/Architecture-B edits. Default build/runtime path, public `xsa`
surface, default geometry, pins, journal v4, chi-only writer, tail-v2 and the
accepted artifacts are unchanged. The prototype remains behind the private
compile+runtime gate:

```
compile: -DPFP_LEXICAL_SUPERBAND   (private lab only; not a product stage)
runtime: PFP_LEXICAL_SUPERBAND=1   (lab refuses otherwise with exit 75)
```

No product build script, `xsa` command or default consumer includes
`xsa/runtime/rolling/lexical_superband.hpp`.

## 1. Contract B: contiguous complete-finite-key interval, now including middle

A lexical superband is a contiguous interval `[key_lo,key_hi)` over complete
finite descriptor keys (the owned vocab suffix at offset `off`, plus 8-byte
overlap, or to the end for the unique terminal type), closed under equal
complete finite keys. The W28 prefix is the special case `key_lo = empty`.
W29 implements non-prefix intervals: `key_lo <= key < key_hi` selects the
descriptor shapes, every selected head-rank group is included whole, and the
left/right excluded keys are strictly ordered around the selected set. The
manifest verifies `closure_ok`, `equal_split=false`, left/right strict ordering
and the row/descriptor partitions.

Shape selection still uses the sequential vocab/phrases.ref width/frequency
scan (no occurrences, inverse, View, Route or postings). `key_lo` and `key_hi`
are complete-key bounds, not type bounds; types may be partial (different
offsets of one type may be selected). The scan cost and the remaining compact
shape-radix index are recorded in section 6.

## 2. Manifest v2, boundary, state and carry schema (explicit versions)

The manifest is JSON with top-level `magic = "XSBANDM2"`, `version = 2`,
`boundary_schema_version = 2`. `check-manifest` refuses any other magic or
version **by name** (for example `XSBANDM1` v1, boundary schema v1) and refuses
`closure_ok=false`, `equal_split=true` and `row_base+rows != row_end`.

Manifest v2 fields (compatible legacy fields for the W28 prefix are retained):

* `key_lo_hex`, `key_hi_hex`, `row0_included` (true only for the prefix slice),
  `row_base`, `rows`, `row_end`, `run_base`;
* `descriptor_count`, `descriptor_rows`, `type_count`, `type_lo/type_hi`,
  `rank_lo/rank_hi/rank_count` (descriptive under contract B), `head_group_count`;
* `boundary`: `left` (`empty` for a prefix, `state` for a middle slice),
  `closure_ok`, `equal_split`, `left_strict`, `right_strict`,
  `first_included_key_{len,hex,fnv64,type,off}`,
  `last_included_key_{...}`, `last_excluded_left_key_{...}`,
  `first_excluded_key_{...}`, `excluded_left_{descriptors,rows}`,
  `excluded_right_{descriptors,rows}`, `excluded_{descriptors,rows}`,
  `rows_before`, `rows_after`;
* `entry`: previous boundary state identity (`prev_magic = XSBANDB2`,
  `prev_version = 2`, `prev_row_base`, `prev_rows`, `prev_run_base`), the
  adjacency/continuity checks, and the consumed `ROWGRP01` v2 carry header
  (`carry_in_magic/version/n/row_base/run_base/prev/idx_row/open/
  boundary_fresh/code/len/h/t/top/interior/fixes`) plus `carry_in_consumed`;
* `exit`: `first_descriptor_row_pred`, `last_row_pred`, `next_first_pred`,
  `have_next_row`, `end_boundary = fresh | continue | terminal`;
* `shape_census`, `total` (`n,m,k,terminal_type,total_descriptors`) and
  `scratch` (`local_metadata_bytes`, `open_s`, `scan_s`, `rank_map_s`,
  `edge_s`, `scanned_shapes/types/bytes`).

A middle successor consumes a text state file with `magic = "XSBANDB2"`,
`version = 2` (`state-a*.txt`/`state-b*.txt` in this receipt). It validates:
adjacent `prev_key_hi == key_lo`; `prev_row_base + prev_rows == row_base`;
previous first-excluded key/descriptor equals this slice's first-included
key/descriptor; previous last-included key/descriptor equals this slice's
last-left-excluded key/descriptor; and that the previous `end_boundary`
agrees with this slice's first descriptor row predecessor. It then requires
the previous production `GroupCarry` (`ROWGRP01` v2): `carry.n == n+1`,
`carry.row_base == row_base`, `open == (prev end_boundary == continue)`,
`boundary_fresh == (prev end_boundary == fresh)`. The slice's `run_base` is
the consumed carry's `run_base`.

`ROWLEDG1` (private repair-ledger carry), unknown magic, wrong version and
corrupted `row_base`/`code` are refused by named message. The same check is
applied to a slice's own exit carry (`carry-check --role out`): row_base ==
row_end, open/boundary_fresh match `exit.end_boundary`, and the carry code
matches the histogram code of `last_row_pred`.

## 3. Exact continued-run end-boundary detection

`SuperbandView` computes the first and last descriptor row predecessor bytes
from the local columns only: for a singleton key group the rows are the head
rank group in ascending rank order; for an equal-key tie group the rows are
merged in successor-rank order. The predicted edges are checked against the
actually emitted first/last descriptor rows by `emit-local` (and against the
global oracle rows). The right-boundary `next_first_pred` is the first row of
the first right-excluded key group. `end_boundary = continue` iff
`last_row_pred == next_first_pred`, otherwise `fresh`. The manifest never
forces `fresh`: a boundary inside a run yields `continue`, the writer leaves
the run open, and the next slice's carry-in closes the merged run with its full
length/top/interior. Forcing `fresh` on the continued boundary is refused twice
in the evidence: the carry check rejects the mismatched exit carry, and the
next production writer refuses with
`row <r> does not open a fresh run: the group carry declares a run boundary after code <c>...`.

## 4. Boundary m1 block / partial fragment and carry stitch

The production group writer emits group-local m1 blocks (padded every 1024
local closed runs), m11/m12 entries keyed by global run index, and m13 entries
whose tail strides were closed against each group's own end. A key boundary
falls at an arbitrary run index (for the two measured pairs: global run 8 /
block offset 8 on 100 MB pair1, global run 248,690 / block 242 offset 882 on
100 MB pair2; and 129 / offset 129 and 93,833 / block 91 offset 649 on 1 GB).
The boundary block is therefore usually a partial block split across the two
groups.

`xsa/tests/lexical_superband_stitch.py` implements the exact private stitch:

* decode each group's m1 blocks with the published canonical Huffman lengths
  and gamma run lengths, concatenate the run sequences, regroup on the global
  1024-run block grid and re-encode canonical heads/lengths/directory bytes;
* concatenate m11 chains and global m12 run-start entries, rebuilding the m12
  header/level-2 cells;
* concatenate per-symbol m13 entries, apply the production carry's cross-group
  `fixes` (owner = first group row_base) to the closed entries, re-stamp any
  first-group last entry with no later sample from the second carry's total
  `occ`, and rebuild m13 headers/level-2 cells/strides;
* m4/m7 are required identical constants, m10 empty; every one of the seven
  members and counts is compared byte-for-byte with the single-group oracle
  writer run on the concatenated global rows.

The stitch has a synthetic `selftest` (5 canonical-block split cases, m1
roundtrip, corrupt directory refusal, synthetic m13 repair/tail re-stamp) and
the gate corrupts a real m1 directory and a `ROWLEDG1` carry to check refusal.
No row/sideband/transport/runs spool is written (`forbidden_spools=0`).

## 5. Exactness and pins

100 MB raw SHA-256
`3c965f581b46ba72abfd7fee7a0ce2efac5a61cd4dc5725e9253dcebcccc2383`,
columns `/tmp/range-summary-100m/columns`. Two independent adjacent pairs were
proved; both combined local row streams are byte-identical to the global
View/Route/Emit oracle rows and the per-slice rows equal the corresponding
global oracle slices.

| Pair | Bounds (prefix split + next) | rows A / B / combined | runs A / B / combined | boundary | stitch blocks / m13 fixes |
|---|---|---|---:|---|---|
| 100 MB pair1 fresh-small | `[empty,09)` + `[09,0910)` | 10 / 36,463 / 36,473 | 8 / 9,517 / 9,525 | fresh | 10 / 7 |
| 100 MB pair2 continued-open | `[empty,0a10)` + `[0a10,0a20)` | 467,974 / 4,670 / 472,644 | 248,691 / 3,047 / 251,737 | continue (A) / continue (B) | 246 / 77 |
| 1 GB pair1 fresh-small | `[empty,09)` + `[09,0910)` | 255 / 452,355 / 452,610 | 129 / 93,703 / 93,832 | fresh | 92 / 32 |
| 1 GB pair2 continued-open | `[empty,0920)` + `[0920,0940)` | 452,612 / 159,295 / 611,907 | 93,834 / 42,821 / 136,654 | continue (A) / fresh (B) | 134 / 92 |

Combined row SHA-256 (100 MB): pair1 `91fca1c9...13514cd`, pair2/global oracle
prefix `472644` `751279a5...de31570`. 1 GB combined pair2/global oracle prefix
`fbc3c599...8b91826`.

All seven stitched members equal the oracle group members (payload bytes and
counts) on both pairs and both scales. 100 MB hashes:

```
100 MB pair1:
  m1  16216 B / 9,525   sha256 495ab8d467332dbe69329a7e6326a626ac10152a538343eeb2b0519c82a130d5
  m4  12 B              sha256 0da64314dec135e73e86cba36a52479f4664f4b2b93ae87c9ff1834e9456298e
  m7  256 B             sha256 37b01d647470df1b5770e277427021b37465ea2c6d75e08d17ef4dda517b49d3
  m10 0 B / 9,525       sha256 e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
  m11 1208 B / 149      sha256 5c1241fe34c1b497c35b24757c663f6e3be9f9da5f475aa03a170c572dfd8339
  m12 152 B / 10        sha256 a29f878cd29f1dc16dac7ff07072ebf03cb6a8a81e8a1e43d4f4ab30b3727a30
  m13 9920 B / 196      sha256 5c3aafb9ad69473b2d1cf15c1e9ba184d55bfd57d30f31e1852e1ff883b0a3d0
100 MB pair2:
  m1  295544 B / 251,736 sha256 1852e46e12e9cde45ee7d5e1162530b478845f6d9264cef0169748614500494c
  m4  12 B               sha256 0da64314dec135e73e86cba36a52479f4664f4b2b93ae87c9ff1834e9456298e
  m7  256 B              sha256 37b01d647470df1b5770e277427021b37465ea2c6d75e08d17ef4dda517b49d3
  m10 0 B / 251,736      sha256 e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
  m11 31488 B / 3,934    sha256 5c77b5b86efa87c80c93fff5d839f55650493faf67c64173a5c9cf67eeb9cc38
  m12 2064 B / 246       sha256 91750c0c2c2717f7ba174355b3662c5d4d32ccd6795d14571158bcabbf7b7fb5
  m13 341688 B / 13,955  sha256 3c902237d75867391c9ca2158cf6802ebb1ac83c21073de44f85cfdd32061ea2
```

1 GB pair1: m1 `352c6f38...9074543` 138,544 B/93,832; m11 `5d9968c9...0ef261f`
11,752 B/1,467; m12 `ee1e34b4...fd88b76` 816 B/92; m13 `5ef26f65...181fb1`
59,472 B/2,228. 1 GB pair2: m1 `770a1f28...1255e` 196,224 B/136,654; m11
`a15e3ea4...2b6081` 17,104 B/2,136; m12 `db4907f2...f2c66d` 1,160 B/134;
m13 `7a9f1608...89c762` 95,560 B/3,727. m4/m7/m10 are the same constants/
empty member.

Chi witness fragments concatenate in order and as multisets to the oracle
(100 MB pair1 6,759 entries raw union sha `63731f6d...eb1a8a`, pair2 201,351
entries raw union sha `5fa5c0b0...e84cf4`; 1 GB pair1 67,913 / `7cbd0b58...`,
pair2 100,838 / `998148a1...`). Per-slice compressed chi chunks equal the
canonical conversion of their raw witness fragments, and the union conversion
equals the oracle chunk file byte-for-byte (100 MB pair1 13,606 B sha
`7a7e65e8...23d0a`, pair2 275,455 B sha `07683fc8...c4888f44`; 1 GB pair1
134,335 B sha `a6742572...c9fd0`, pair2 192,039 B sha `28c2af6c...b73e7e`).

Tail-v2: per-slice `stream-context` partials (`XSA_CTX_ROWS=<row_base>:<row_end>`,
`XSA_CTX_TAIL=xsa-range-tail-v2`, `XSA_M20_LOOKUPS=direct`) fold through `xsa
range-fold --map --text-len` to the exact same trailer as the single combined
oracle row stream (100 MB pair1 40,264 B sha `91da501b...7cf8fb`, pair2 68,552 B
sha `f3c4cb56...8ffbb3`; 1 GB pair1 402,016 B sha `91124875...623f5d`, pair2
412,000 B sha `69384174...e39146`).

## 6. Measurements (honest local vs global, carry, rescan cost)

100 MB global oracle emit expanded its first band (1,051,186 rows) to supply
the prefix: `view_scratch=58,258,522 B`, `posting_extent=115,542,224 B`,
`pages=765,144 B`, `arena=96,000,000 B`, wall 4.28 s. 1 GB global oracle
expanded 952,189 rows: `view_scratch=647,599,548 B`, `posting_extent=
1,519,235,248 B`, `pages=7,641,408 B`, wall 90.5 s. These are oracle costs,
not matched full-build speed claims.

| Pair | local metadata sum / global view | local postings / global | carry bytes (A+B) | chi raw bytes | local wall A+B | global oracle wall |
|---|---:|---:|---:|---:|---:|---:|
| 100 MB pair1 | 4,978,960 / 58,258,522 (0.085x) | 55,320 / 115,542,224 | 33,328 | 54,072 | 2.99 s | 4.28 s |
| 100 MB pair2 | 132,115,408 / 58,258,522 (2.27x) | 564,024 / 115,542,224 | 35,568 | 1,610,808 | 5.58 s | 4.28 s |
| 1 GB pair1 | 52,029,160 / 647,599,548 (0.080x) | 599,896 / 1,519,235,248 | 34,128 | 543,304 | 33.6 s | 90.5 s |
| 1 GB pair2 | 86,248,392 / 647,599,548 (0.133x) | 847,312 / 1,519,235,248 | 36,048 | 806,704 | 40.5 s | 90.5 s |

The 100 MB pair2 large prefix selects 303,631 ranked head-group occurrences
(447,838 descriptors) and its local metadata exceeds the dense global View
scratch (2.27x); this is reported, not hidden. The small fresh pair stays
below global scratch at both scales (0.085x / 0.080x). Local postings are
0.0004x..0.0049x of global postings; per-boundary carry is 16,552-19,496 B
(ROWGRP01 v2, linear in boundaries, not a row/run spool).

Per-slice rescans (no shared shape/rank cache in this lane):

| Scale/Slice | scanned shapes | scanned types | scanned bytes | scan s | rank-map s | edge s |
|---|---:|---:|---:|---:|---:|---:|
| 100 MB A1 | 95,434,516 | 2,689,467 | 203,013,196 | 0.75 | 0.14 | 0.005 |
| 100 MB B1 | 95,434,516 | 2,689,467 | 203,013,196 | 1.48 | 0.37 | 0.004 |
| 100 MB A2 | 95,434,516 | 2,689,467 | 203,013,196 | 1.25 | 1.22 | 0.003 |
| 100 MB B2 | 95,434,516 | 2,689,467 | 203,013,196 | 1.50 | 0.38 | 0.004 |
| 1 GB A1 | 938,179,281 | 25,336,659 | 1,951,645,641 | 7.36 | 2.69 | 0.036 |
| 1 GB B1 | 938,179,281 | 25,336,659 | 1,951,645,641 | 14.77 | 5.93 | 0.047 |

Every slice still rescans vocab/phrases.ref and rebuilds its local rank map.
**Feasible shared/cached alternatives are NOT implemented here**; the remaining
index is a compact shape-radix directory (per-first-key-byte descriptor/offset
dispatch and cached shared head-rank groups) so arbitrary middle-key bounds do
not rescan all 95.4M shapes per superband or rebuild overlapping rank maps.
To keep arbitrary byte-key bounds exact, the present selector must still test
each suffix offset against `[key_lo,key_hi)`; that measured cost is the subject
of the index above.

## 7. Refusals and corruption (21 checks per run)

`refusals.txt` records named refusals: runtime gate (exit 75); manifest
magic `XSBANDM1`/v1; boundary schema v1; `closure_ok=false`; `equal_split=true`;
`row_end` mismatch; state magic `XSBANDB1`/v1; state version 3; empty and
reversed key intervals; non-adjacent `key_hi/key_lo`; state row-continuity
discontinuity; previous first-excluded key mismatch; carry `ROWLEDG1`; carry
version 3; unknown carry magic; carry row_base mismatch; carry code mismatch;
forced `fresh` at the continued boundary (carry check and production writer
refusal); corrupt m1 block directory in the stitch; and `ROWLEDG1` in the
stitch parser. The synthetic stitch selftest additionally passes 5 canonical
block splits and a corrupt m1 directory refusal.

## 8. Lean invariants

`lean/LexicalSuperband.lean` now contains W28 prefix and W29 middle invariants
(equal-key interval closure, two-sided strict boundary ordering, middle row
address arithmetic, adjacent row-base associativity, mutually exclusive
open/fresh carry state, exit run-base identity) using core Lean only: no
Mathlib, no `sorry`, no new axioms. `lake build LexicalSuperband` passes
(`lean-build.log`).

## 9. Reproduce

```
python3 xsa/tests/lexical_superband_middle_gate.py --compile \
  --xsa <w27-gated-xsa> --xsa-finish <matching-tool-cache/xsa_finish> \
  --raw <raw100> --map <map> --columns /tmp/range-summary-100m/columns \
  --work /tmp/sb-middle-100m --evidence <this-dir> \
  --pair1-split 09 --pair1-hi 0910 --pair2-split 0a10 --pair2-hi 0a20
# 1 GB (this receipt's 1gb/):
python3 xsa/tests/lexical_superband_middle_gate.py --compile \
  --raw /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/raw \
  --map /mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRhu/in/map \
  --columns /tmp/rowadm-parallel-16/columns --workers 16 --grant 4294967296 \
  --pair1-split 09 --pair1-hi 0910 --pair2-split 0920 --pair2-hi 0940 \
  --no-view-oracle --no-paged --work /tmp/sb-middle-1g --evidence <this-dir>/1gb
```

The 100 MB run keeps the local `SuperbandView`/`Route`/`Emit` and the paged/
parallel Route path (`PFP_ROUTE_DIRECTORY`/`PFP_ROUTE_CONSTRUCTION`/
`PFP_ROUTE_PARALLEL`, rows byte-identical) and runs the middle-slice
`view-oracle` (pair1 12,560 selected + 16,160 outside ranks + 26,588 LCE pairs,
0 mismatches; pair2 4,664 + 13,270 + 11,753, 0 mismatches). The final 1 GB pass
records exact rows/stitch/chi/tail/refusals but was run with
`--no-view-oracle --no-paged` to bound wall time; the 1 GB local view oracle
and paged path were already gated in the W28 receipt and the middle-slice view
surface is identical code.

## 10. Remaining gaps

1. **Shared/cached selector and rank groups** (the allowed fallback above):
   each superband still rescans vocab/refs and rebuilds local rank maps; the
   compact shape-radix directory/shared head-rank group cache remains the next
   scaling step, and the 100 MB pair2 large-prefix metadata (2.27x global) is
   the direct measured symptom.
2. **m1 stitch is private gate code** (`xsa/tests/lexical_superband_stitch.py`);
   it is not a product assembler and no `xsa` command or product build uses it.
3. **Full-corpus combined pin**: both pairs cover partial contiguous intervals
   and compare exactly to the global oracle on the same concatenated rows; a
   full 100 MB/1 GB two-superband corpus-wide pin was not attempted because the
   lexical interval split bounds would require multi-million-row single
   superbands and a product consumer.
4. **1 GB view-oracle/paged rerun**: skipped in the final 1 GB gate pass as
   noted; behavior is covered by W28 1 GB and the 100 MB W29 gates.
5. **Product activation**: none. No default path, public command, pin, journal
   v4, chi-only writer, tail-v2 contract or accepted artifact changed.
