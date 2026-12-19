# W58 — streaming/online PFP + recursive tape-machine investigation, prototype, and accounting

Base: `main` `97724d06770a6dbf2f6ad7324b9e5ea05e41e6fd` ("docs: open online PFP
tape-machine investigation lanes W58/W59"). Isolated worktree; **one writer**;
**no production code, gate, flag, alternate-builder, Emender/Tier-2/
Architecture-B edit**; no 100 GB/10 GB run; no push/merge. Receipt:
`gates/receipts/pfp-scale/range-native-proof/slice-primitive/online-tape-machine/streaming-pfp-w58/`.

The receipt contains a working bounded lab (`scripts/online_pfp_lab.cpp`), an
independent current-columns/View oracle (`scripts/oracle_view.cpp`), two
comparison checkers (`scripts/level2_check.py`, `scripts/fixture_check.py`),
an end-to-end reproducer (`scripts/run_w58.py`), the fixture, logs and
generated metrics (`metrics/w58_metrics.json`, `metrics/accounting_100m.tsv`).
No accepted artifact was modified or deleted.

## 0. Result in one paragraph

The operator hypothesis is **partly right, and the boundary is exact**. A
sequential raw PFP event stream plus the existing dictionary naming can produce
all structural type/occurrence information needed for **dictionary-only radix
keys and root bins without `parse.u64`, `inverse`, `phrases.ref`, or the
global `View`/posting columns**. On the 100 MB slice (`m=3,170,513`,
`k=2,689,450`, `U=95,434,021`) the lab reproduced the current `vocab`,
`phrases.ref` and `parse.u64` **byte-for-byte**, produced the exact current
Route root census (`18,889` occupied root prefixes, `max_d=2,282,770`, nine
root bands at the 1-worker 1 GiB target, `census_bytes=190,868,041`), matched
the full finite-key stream digest (`63e75e91…`), and matched the online
level-2 trigger starts (`102,819`, hash `7627a34a…`) against `pfp_parse ids`.
The fully separate 100 MB recursive path (`pfp_parse ids` → child
`stream_rank` → `pfp_lift`) produced an `inverse` byte-identical to direct
`stream_rank inverse` (`97d5dbf6…`). But the online boundary is not free:
the **vocabulary/type table is obligatory** (100 MB: `138,465,221 B =
1.3847× raw`; 100 GB measured W57: `117,967,420,633 B = 1.1797× raw`);
the raw corpus is still touched by **three full page sweeps** (trigger scan,
naming comparison/gather, vocab gather; no pass reduction measured); the
level-1 ID tape and an occurrence rank/permutation remain necessary for
recursive PFP and successor-rank tie-breaks, and the full refined posting
partition of `U` dictionary offsets is **not** removed by the root census.
With compact type metadata (`terminal_id + width(m) freq`) plus packed
`width(k)` tape and packed `width(m)` inverse, the 100 GB structural metadata
is projected **151.67 GB (1.517× raw) vs the current 218.37 GB (2.184× raw)
columns** — a saving of 66.70 GB (0.667× raw) — and the W53 single-path target
would move from 471.71 GB (4.717×) to
**405.01 GB (4.050×)** at 100 GB and, linearly projected only, from 6.0566 TB
to **5.1842 TB (3.964×)** at the Pile. One-day compute is **not established**:
W57's measured 100 GB wall is 2.388× the one-day equivalent budget, prep alone
is 0.599×, and online parse reduces disk/IO and front-end work, not the
dominant lift/rank/row-emission compute.

## 1. What the current PFP stages produce and what is needed for what

| stage (current path) | produces (100 GB W57 sizes) | role / what needs it |
|---|---|---|
| `pfp_parse` raw trigger scan + lexical naming | `parse.u64` `25,450,675,904 B` (`m×u64` dense zero-based lexical phrase IDs **in text order**), `phrases.ref` `49,501,774,200 B` (`k×24`: start, stride, count, lexical ID order), `histogram` `2,048 B`; temp `occ.ends`, `naming.records` (`127.25 GB` at 100 GB), optional `ambiguous.tails` (`58.06 GB` gathered, resident) | **structural tape** `P1` for recursive level-2 parse and suffix ranking/lift; **type metadata** (start/stride/count) for dictionary extent, frequency intervals, terminal detection, vocab gather; `histogram` is **statistics/code weight** for v10, trivial from the raw scan |
| `pfp_parse ids` recursive levels | `level-1/parse.u64` (`Q`, 100 GB: `m2=102,360,138`), `level-1/phrases.ref` (`k2=98,154,385`), `census` (40 B: lower n, upper m, upper k, owned U, max ID); level-2 → `m3=3,302,298`, `k3=3,267,217` | same structural tape/type metadata at the next whole-ID level; trigger is the fixed 8-ID FNV-mod-31 predicate over **numeric IDs**, not bytes |
| `stream_rank inverse` | `inverse` `25,450,675,904 B` (`m×u64` one-based suffix rank per phrase ordinal, END rank 0); child `inverse` (818,881,104 B for `P2`) | rank permutation for View scatter, successor-rank ordering and PFP tie-breaks; direct kernel at deepest tape |
| `pfp_lift` | lower `inverse` by induction: 100 GB level-2→1 `PFP_LIFT_TIME total=1307.386 s`, `ranks=3,181,334,488`, `posting_bytes=49,189,741,056 B`, `lower_resident_bytes=25,450,675,904 B`, `shared_groups=16,270,772`, `ranges=9`, `slots=3,074,358,816`; temp `lift.offsets` (`16 U` each) | exact induction from child `inverse`: counts dictionary offsets by first ID cell, sorts finite representatives, merges equal representatives by **upper successor rank**, scatters lower ranks. Needs lower tape `P1` as random-access input plus child columns and child `inverse` |
| `pfp_parse vocab` | `vocab` `117,967,420,633 B` (100 GB; offsets `(k+1)×u64` + phrase bytes, width+overlap except terminal; 100 MB `138,465,221 B`, 1.3847× raw); source pages `23,775,499`, source bytes `97,384,441,856` (100 GB) | **type table / dictionary content** (A8 permitted); maps lexical type ID → phrase bytes for representative order, byte keys, LCP, predecessor and row context without random raw access |
| `rawview::View::from_parse` | scratch `74,363,693,677 B` (100 GB: ordinal 12.73 + starts 15.91 + pos 15.91 + psi 12.73 + aligned 15.91 + heads 0.40 + RMQ 0.80 GB) | converts `inverse` (rank by ordinal) into rank-indexed navigation (`position`, `successor`, `ordinal/type`, `previous_lcp`, group `head` bit from exact frequencies); validates the permutation and PFP successor recurrence. It adds no independent dictionary information, only a random-access join/PLCP cache |
| Route `build` over View heads | root census + EF postings: `162,447,153,728 B` peak posting extent at 100 GB, 10,171 final bands, `refined_offsets=173,378,553,358`, `max_depth=555`; 100 MB: `69,615,320 B`, 9 ranges, 18,889 root buckets | dictionary-key radix bins/superbands: for each type head and each owned offset, first two byte digits, weight `freq[type]`, descriptor count; refinement uses the same postings. This is **dictionary-key work** |
| emit/context/writer | `(position, adjacent byte LCP, predecessor)` rows in suffix rank order; m20/m15/m4/m5/m11/m12/m13; `histogram` | **statistics/code weights** and container codec: raw histogram, doc starts/names, run samples, χ witnesses, m20; these depend on the ordered row stream, not solely on the dictionary |

### Dense lexical type-ID/dictionary resolution

Lexical IDs must be in finite phrase-byte order (prefix-free representative
order). A single sequential trigger scan cannot know all distinct phrase
contents or their lexicographic order, so dense lexical resolution needs at
least:

1. one sequential raw trigger scan (events/occurrence census, histogram, raw
   byte roots), then
2. dictionary dedup + lexicographic ordering of distinct phrase content
   (current bounded MSD radix on 16-byte prefix keys + tail gather over RAW), then
3. one resolved type/occurrence stream (current: scatter dense IDs back to
   text order and write `parse.u64`/`refs`; alternative: provisional IDs in
   first-seen order + external `provisional→lexical` remap, which still needs
   either a tape remap pass or one resolved raw/stream pass), plus
4. one per-distinct-type vocabulary materialization pass (current position-
   ordered vocab bucket gather; 100 MB measured `source_pages=24,374`, 100 GB
   `23,775,499` pages / `97.38 GB` bytes).

**Key bytes/vocab remain obligatory.** The type table is the only bounded way
to resolve `(type_id, off) → phrase suffix bytes`, to establish prefix-free
representative order and exact equality, to key radix bins by complete finite
byte keys (never by vocab ID), and to resolve predecessor/LCP without random
raw reads at emission (TAPE_VISION Amendment 8 permits the vocab; NO STORED
BYTES still forbids copying occurrences/text). At 100 GB the type table is
1.18× raw; it is not shrinkable by type growth and is near 1.5 occurrences/type
on this corpus.

## 2. Can online parse remove columns / View / postings?

| current file/term (100 GB measured) | online status | exact reason |
|---|---|---|
| `parse.u64` 25.45 GB | **not eliminated; reducible to packed tape** `width(k)=4 B` = 12.73 GB | level-2 parsing and lift need random access to `P1`; ID values are dense lexical `0..k-1`, so width(k) suffices (Pile width becomes 5 B) |
| `phrases.ref` 49.50 GB | **replaceable by compact type metadata** | `start` is not needed if naming emits vocabulary directly; one terminal type + `width(m)` frequency array (8.25 GB packed / 16.50 GB as u64) replaces 24 B/type; stride = wordlen−8 except terminal; group head/after_head = prefix sums of frequency. Measured 100 MB `typemeta` u64 = 21,515,608 B vs refs 64,546,800 B |
| `vocab` 117.97 GB | **obligatory, remains** | see above; 100 MB prototype byte-identical vocab (`1463a93a…`) |
| `inverse` 25.45 GB | **not eliminated; packable to 12.73 GB**, or replaceable only by an equivalent rank-band spool/extra pass | exact successor rank is needed for equal-key/LCP ordering; packed width(m) saves half at 100 GB |
| View scratch 74.36 GB | **global View removable for key census; full View removal requires band-local rank/position/successor emission** | the lab root census and key digest used `vocab + typemeta` only, with peak anon **1,644 KiB** and no `parse`/`inverse`/`View`; row emission still needs positions/successor ranks, which W53 bounds per active band (rank cache 3.75 GB + selection 3.71 GB + local postings 1.75 GB windows at 100 GB) |
| Route posting extent 162.45 GB | **root census/bins computed online without View/postings; full refined posting partition remains** | root census and nine root bands matched the View oracle exactly (100 MB `PFP_RADIX buckets=18889 max_bucket=2282770 ranges=9 census_bytes=190868041`). But refinement/emission still partitions `U` dictionary offsets; the online lab did not solve that and cannot claim the 162 GB extent is deleted. W53's band-local posting window (1.75 GB) and W59's key/superband selection are the paths |

**Answer:** online parse removes the *need to build a View for radix-key
census* and removes the current redundant `parse/refs/inverse` write/read
columns; it does **not** remove the vocabulary/type table, the ID tape, an
occurrence rank/permutation, or the dictionary-offset partition for full
refinement by itself.

## 3. Online recursive PFP and rank lifting

- **Level-2 trigger consumption online: yes.** The lab streamed the level-1
  ID array through the exact 8-ID trigger and hashed the occurrence starts.
  At 100 MB: `102,819` starts, hash `7627a34a1239293018f76a6d2d65f9f45bd51d0360e0c663fd41968f49b83fa4`,
  matching `pfp_parse ids` on `parse.u64` (`m2=102,819`, `k2=102,285`,
  `m3=7` on the fixture). At 100 GB W57: `P1` symbols `3,181,334,488` →
  level-2 occurrences `102,360,138`, words `98,154,385`, owned offsets
  `3,074,358,816`; level-2 parse phase 7.78 s scan + 1.87 root + 3.41 radix +
  11.67 gather + 5.67 name, touching `4,026,208` P1 pages (16.5 GB) in its
  gather.
- **Exact obstruction to a one-pass recursive machine:**
  1. level-2 lexical naming compares/dedups variable-length ID blocks, so its
     tail gather needs random access to `P1` (or a copied/spooled tail);
  2. `pfp_lift` needs `P1` for dictionary-offset token reads, a sequential
     `P1` scan for occurrence starts, and it scatters induced lower ranks into
     a lower `inverse`. Exact tie-break for equal finite representatives uses
     the **upper tape's successor rank** (`rows[start].next` from child
     `inverse`, merged with a heap); within one representative, occurrence
     lists are already in successor order. At byte level, equal keys/rows use
     the same successor-rank tie-break and `head..after_head` intervals.
- **Exact lift equivalence measured at 100 MB:** direct `stream_rank inverse`
  (`inverse sha 97d5dbf627215d3cddc3d40e9b378f5b0c8cf7a42e91a501b16255e0b80fdc92`)
  vs recursive `pfp_parse ids` + child rank + `pfp_lift` (`total=0.424 s`,
  `counted/routed/ordered=3,161,788`, `ranks=3,170,513`,
  `posting_bytes=50,588,608`, `shared_groups=3,350`) produced the same bytes.
- **Bounded streaming/rank-lift design / exact cost:** a bounded lift can
  process one ID cell/range at a time and emit ordered `(rank, position,
  ordinal)` records into rank-band spools instead of one global inverse; that
  bounds memory, but lower successor ranks still require a join between
  `rank(j)` and `rank(j+1)`. Practical alternatives are (a) retain a packed
  `width(m)` inverse (12.73 GB at 100 GB) and stream rank bands from it, or
  (b) emit a rank-ordered `(rank, ordinal)` spool (m records) and run a second
  text-order join pass over `P1` — an extra full tape pass/spool. Neither is
  free. Thus the recursive pass count is: **1 raw trigger scan + 1 naming raw
  page sweep + 1 vocab gather ~ 3 raw page sweeps**, then at each ID level
  **1 tape scan/extraction + naming gather**, plus lift's **lower tape view
  scan + two offset passes (count/routed) + sort waves + rank scatter**. At
  100 GB, lift alone read `3.07 B` offsets, wrote `49.19 GB` postings and
  `25.45 GB` inverse in `1307.386 s`; none of that is removed by taking the
  level-1 ID stream online unless the downstream rank emitter is redesigned.

## 4. Prototype / lab and exact comparison evidence

Lab: `scripts/online_pfp_lab.cpp` (`scan`, `types`, `keys`); oracle:
`scripts/oracle_view.cpp`. The lab uses a grant check (`required_bytes` vs
`grant`); it is a prototype, not a production builder.

### 4.1 Fixture (`fixture/fixture.bin`, 5,882 B; `0xff` absent)

- Current oracle: `m=204`, `k=141`, `U=4,346`, View scratch 1,730 B,
  Route `buckets=4004 max_bucket=34 ranges=3`, `rows=5,883`; `pfp_rows`
  row stream SHA-256 `2bded075b950ab1fa349ea91199644dfbea54f8fbcfb8053afbe34c6cbe3fe51`
  equal to the independent brute byte-suffix oracle; inverse is a permutation
  1..m and its rank order equals brute byte-suffix order of phrase starts.
- Lab: `scan` starts and histogram exact; `types --write-columns --write-meta`
  reproduced `parse.u64` `90eb0928…`, `phrases.ref` `bd9183f3…`,
  `vocab` `dc45103a…` byte-identically; `keys` root histogram and **entire
  key dump** (`5d09ee9b…`) byte-identical to oracle (`oracle_view`); level-2
  starts `7` hash `219d5608…` exact vs `pfp_parse ids`.

### 4.2 100 MB slice (`head -c 100000000 /mnt/nvme2n1/erikg/pile-head100.txt`;
SHA-256 `4719d3e4d49095e8c03896a20c9a4a19c09d1fd9c19aa4ca2c9d20bd50459dbb`)

Current columns: `m=3,170,513`, `k=2,689,450`, `U=95,434,021`,
`vocab=138,465,221`, `refs=64,546,800`, `parse=inverse=25,364,104`,
`histogram=2,048` (columns total `253,742,277 B = 2.5374× raw`);
View scratch `58,258,198 B`; Route posting extent `69,615,320 B`;
View phases 2.817 s (census 0.062 / scatter 0.260 / plcp 2.467 / rmq 0.022);
Route root census 0.484 s, `root_offsets=95,434,021`, `root_buckets=18,889`,
`ranges=9`, `groups=85,106,958`, `shared_groups=3,102,436`,
`rows=100,000,001`.

Lab online (no `parse.u64`/`inverse`/`phrases.ref` written):
scan 0.547 s wall / 0.575 s CPU / peak RSS 18,576 KiB (anon 13,944); starts
`25,364,104 B`; histogram exact; `types` (no columns) 4.574 s wall / 6.031 s
CPU / peak RSS 298,512 KiB (anon 196,140, file 98,063); required 101,456,480 ≤
1 GiB grant; writes only `vocab 138,465,221` + `typemeta 21,515,608`;
`naming_pages_logical=24,415/24,415` (100 % of raw pages),
`vocab_pages_logical=24,374` (matches current `source_pages=24,374`);
`vocab`/`refs`/`parse` hashes equal current exactly; level-2 starts `102,819`
exact hash. `keys --meta --no-digest`: 0.146 s wall / 0.163 s CPU / peak RSS
162,084 KiB (anon 1,644 KiB, file 156,164 KiB from vocab); root census
0.133 s (current Route root census 0.484 s, both 1 lane; lab reads the
sequential vocab table, no View/posting), root histogram bytes identical to
oracle, and full-key digest `63e75e91c8804fd04ef33c33b1bf85393473d6582e5a315780d6b1ffb6fcfa0b`
(exact oracle match; digest pass is verification-only, 5.955 s extra).

### 4.3 Exact comparison summary

| check | fixture | 100 MB |
|---|---|---|
| occurrence starts / histogram | exact | exact (`m=3,170,513`) |
| `vocab` SHA-256 | `dc45103a…` = oracle | `1463a93a…` = current oracle (`db353789…` typemeta) |
| `phrases.ref` / `parse.u64` SHA-256 | equal to oracle | `dbc78f02…` / `d54ab4e1…` equal to oracle |
| root histogram (`65,792` buckets binary) | byte-identical | `8cc3dd3c…` byte-identical to oracle |
| occupied root prefixes / max d / bands | 4,004 / 34 / 3 = current | 18,889 / 2,282,770 / 9 = current `PFP_RADIX` |
| full finite-key + head + freq stream | byte-identical dump | SHA `63e75e91…` equal online (vocab+meta) and oracle (raw+refs+View grouping) |
| View grouping validation | intervals valid; 63 successor checks | intervals valid; 481,063 successor checks; vocab payload bytes vs raw: 116,949,613 B exact |
| level-2 trigger starts (online ID stream) | 7, hash equal | 102,819, hash equal |
| recursive lift inverse | — | byte-identical to direct `stream_rank inverse` |

## 5. Accounting (100 MB measured; 100 GB W57 measured; Pile linear projection only)

### 5.1 100 MB measured (detailed in `metrics/accounting_100m.tsv`)

| quantity | current (100 MB oracle) | online lab (100 MB) | note |
|---|---:|---:|---|
| raw corpus | 100,000,000 | 100,000,000 | immutable |
| occurrences / types / owned offsets | 3,170,513 / 2,689,450 / 95,434,021 | same | exact |
| retained columns (parse+inverse+refs+vocab+hist) | 253,742,277 B (2.537×) | 159,980,829 B (1.600×; vocab+u64 typemeta) | compact with packed tape+inverse+packed typemeta: **174,587,133 B (1.746×)** |
| global View scratch | 58,258,198 B | 0 (root census only) | row emission join not included |
| Route posting extent | 69,615,320 B | 0 (root census only) | full refined partition not solved |
| raw page sweeps | ~3 (scan + PFP_GATHER `pages=24,399` + vocab `pages=24,374`) | 3 (scan 24,415 + naming logical 24,415 + vocab 24,374) | no raw pass reduction |
| parse-stage bytes written | 242,110,464 B (`occ.ends`/`naming.records`/columns) + vocab temp `64,546,800` request + `159,980,813` payload | 25,366,152 starts/hist + 159,980,829 vocab/typemeta + 1,052,672 root hist = 186,399,653 B total; retained 159,980,829 B | online avoids parse/refs/View/postings and their temp |
| root census wall | 0.484 s (View, 1 lane) | 0.133 s (vocab+meta, 1 lane; peak anon 1.6 MiB) | same result |
| View + root census | 3.301 s | 0.133 s | View still needed for row emission unless band-local |
| peak RSS / anon / file during naming | parse max RSS 253,952 KiB; vocab 295,260 KiB | 298,512 KiB / 196,140 KiB / 98,063 KiB | in-memory lab sort, grant-checked, **not** 100 GB-scalable |
| recursive lift (100 MB) | direct inverse 25,364,104 B (`97d5dbf6…`) | recursive lift `total=0.424 s`, posting `50,588,608 B`, lower resident `25,364,104 B`, inverse identical | proves recursive path exact |

### 5.2 100 GB measured W57 vs online projection

W57 100 GB measured: raw 100 GB; `m=3,181,334,488`; `k=2,062,573,925`;
`U=84,966,237,833`; columns `218,370,548,689 B` (vocab 117.967 GB, refs
49.502 GB, parse/inverse 25.451 GB each, hist 2,048); View `74.364 GB`;
Route posting extent `162.447 GB`; M5-definition `638.641 GB = 6.386×`;
W53 target union `471.711 GB = 4.717×`, target lifetime peak `429.997 GB`.

Online-projected structural set (`width(k)=width(m)=4 B` because both counts
< 2^32 at 100 GB; Pile will need 5 B, so the Pile row is linear only):

| component | current 100 GB | online projection 100 GB | delta |
|---|---:|---:|---:|
| vocab/type table | 117.967 GB | 117.967 GB | obligatory |
| type metadata (`refs`) | 49.502 GB | 16.501 GB u64 (`terminal_id + k×u64`); 8.250 GB packed width(m)=4 | −33.00 GB u64 / −41.25 GB packed |
| tape `P1` | 25.451 GB `parse.u64` | 12.725 GB packed width(k)=4 | −12.725 GB |
| `inverse` | 25.451 GB | 12.725 GB packed width(m)=4 | −12.725 GB |
| **structural total** | **218.371 GB** | **159.919 GB u64 meta / 151.668 GB packed meta** | **−58.452 / −66.702 GB (0.732×/0.695×)** |
| W53 target union | 471.711 GB (4.717×) | 413.259 GB u64 / **405.009 GB packed (4.050×)** | −58.45 / −66.70 GB |
| W53 target lifetime peak | 429.997 GB | 363.294 GB (packed) | −66.70 GB |

Pile (linear projection ×13.0791 from 100 GB, **not measured**): columns floor
2.861 TB; target union 6.0566 TB (4.631×) → **5.1842 TB (3.964×)** with packed
metadata (or 5.2921 TB with u64 metadata); target lifetime peak 5.5969 TB →
4.7245 TB. This projection ignores any new band-spool cost introduced to
remove `inverse` and ignores Pile width=5 B; treat it as an upper-bound saving.

What still remains after online root census: vocab/type table; packed tape
for recursive parse/lift; rank/permutation information; dictionary-offset
partition/postings for full refinement (W59) or W53 band-local windows; and
the entire emission/context/writer codec (m1/m4/m5/m11/m12/m13/m15/m20).

### 5.3 One-day feasibility

Do not claim one-day speed from these numbers. W57's measured 100 GB full wall
is `15,773 s` vs the 100 GB-equivalent one-day budget `6,606 s` (**2.388×
over**); prep alone (`3,957.72 s`) is **0.599×** of the budget and 25.1 % of
the full wall; range/emit+assembly is 1.789× the budget. Linear Pile scaling
of W57 would be **2.39 days** (prep ≈14.4 h) and the stack's row-sort and
assembly stages are known to scale superlinearly. Online parse can remove
temporary writes (`occ.ends`, `naming.records` 127 GB, parse/refs/inverse
duplication, View/postings) and reduce prep disk/IO, **not** the measured
level-2/level-3 lift + rank work (`1307 s` for the 100 GB lift alone) or the
row emission compute. Repeated parse is not the sole dominator of the current
wall (prep is 25 %), but it consumes 60 % of the one-day budget before
emission starts; one-day remains unproven and dominated by lift/emission/
assembly until those measured walls move.

## 6. Exact next production integration seam (not implemented here)

1. **Compact type metadata + packed tape** at the existing `parse` stage:
   `xsa/runtime/pfp/parse.cpp` (write `terminal_id + width(m) freq` instead of
   24 B `phrases.ref`; emit packed `width(k)` `P1`), with receipt/journal
   adoption in `xsa/src/build_pfp.rs` (`PFP_COLUMNS`, parse/rank params,
   `rank_tape`, vocab params). `stream_rank`, `pfp_parse ids` and `pfp_lift`
   must learn packed tape widths consistently.
2. **Dictionary-only radix census/bins** before `rawview::View::from_parse`:
   feed `vocab + typemeta` as the source for Route root census and band
   selection (`finite_route64.hpp` `build()` heads/offsets); W59 must prove
   the full bin/superband and posting-window equivalence and measure the
   dictionary-offset partition cost.
3. **Fuse level-1 ID stream and level-2 trigger scan** in `rank_tape` /
   `pfp_parse ids`: pipe `P1` into the level-2 trigger scanner while writing
   the packed tape once, avoiding a separate P1 trigger read; retain the tape
   for naming tails and lift.
4. **Rank-band emission to remove global View** (W53 target): emit rank-band
   occurrence records from lift/View so downstream never needs the 74 GB
   global View; keep the exact successor-rank join or retain packed inverse.
5. **W59** is the immediate next lane for online radix-bin/superband shape,
   weights, equal-key closure/open-middle/final boundaries, W30/W52
   equivalence, and exact posting/disk/pass accounting.

## 7. Blockers / residual risks

- The lab's naming sort is single-threaded, in-memory `m×24 B` records (plus
  IDs) and is only grant-checked (`required_bytes <= grant`), not bounded at
  100 GB; the exact structural evidence validates outputs, not a scalable
  naming implementation. Production must use the existing external MSD
  radix naming or a new external variant.
- The full-key digest pass (25× raw hashing at 100 MB) is a verification
  artifact; it is not production work. Production only needs digit passes
  (root census 2U bytes; measured 190,868,041 B logical at 100 MB) plus
  refinements.
- Full refined posting partition and superband/bin selection are not
  implemented in W58; the root census exact match must not be read as proof
  that the 162 GB posting extent can be deleted.
- No full `xsa build` or container pin was run in W58; no 100 GB/10 GB run;
  projections are ratios over measured 100 MB prototype and W57 100 GB logs.
- Pile rows are linear component projections only; width grows to 5 B and
  stage scaling is not linear.
- The 100 MB `pfp_rows` oracle ran with 1 lane / 1 GiB (target 11,053,391,
  9 ranges); an 8-lane run produced the same row-stream hash but a different
  target (1,372,556, 97 ranges), so target-dependent logs here refer only to
  the 1-lane oracle.
