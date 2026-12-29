# W100 — corrected global token-space index prototype (design + evidence)

> **SUPERSEDED (XSTK3 product switch):** `docs/xstk3-token-virtual-end-format.md`
> is the current normative token-space format spec. XSTK3 v3 replaces stored
> SEP/TERM tape symbols with a virtual END + `DocumentTable`, has no
> `token_starts` member, synthesizes virtual SEP `100278` at query time, and
> retires TERM `100279`; old `XSTK2` files/pins are refused/historical only.
> This document is retained read-only as historical XSTK2 evidence; old XSTK2
> logical/container pins are retired and not acceptance targets. Historical
> receipts are byte-unchanged. Current product gate:
> `gates/token_space_xstk3_product.py`.


- **Lane:** W100 (lab/prototype + design evidence only; **acceptance is NOT
  claimed**).
- **Baseline:** SXGC main `bc278f0a17633877bb4e785173c917f4fd644cde`
  (`docs: deprecate sharded 2^30 token index; charter global symbol-PFP
  token-space index`). Isolated worktree, one writer; no push/merge.
- **Governing charter:** `docs/token-space-index-charter.md`. W77/W77b, W93,
  W96/W97/W98 and W99 sharded/direct-token-SA recommendations are historical
  evidence only; this lane implements the corrected global architecture.
- **Scope:** bounded lab prototype of one global token-space index in the same
  symbol machine as bytes: one `SymbolTape` (integer sequence + `DocumentTable`
  + uniform boundary policy), generic symbol-PFP/recursive/lift, one global
  suffix order, lexical execution ranges with global rank/run bases and exact
  carry/stitch, one global BWT/wavelet/FM index, exact token query vs
  independent direct oracle, range-size invariance, cost/W95 comparison, and
  an XSTK2 global layout draft. No product default/flag/format edit, no
  `xsa/src` edit, no Tier-1/Tier-2/container/Emender mutation, no A10/10 GB/
  100 GB/Pile build or gate.
- **Deliverables:** `gates/token_space_global_lab.cpp`,
  `gates/token_space_global_w100.py`, `lean/TokenSpaceGlobal.lean`, this
  design doc, and the receipt directory
  `gates/receipts/architecture-b/token-space-index/global-index-w100/`
  (`README.md`, `XSTK2_GLOBAL_LAYOUT.md`, `checks.json`, `metrics.json`,
  `identity.json`, `logs/`).

## 1. Operator law applied (including clarification)

After the alphabet/document front-end, byte and token builds are **the same
system** operating on a vector/image of integers plus document boundaries.
They differ **only in word width / alphabet range** (byte values vs token IDs).
There is:

- **one generic symbol-PFP/recursive/lift/lexical-range/query codec** for byte
  and token alphabets (no codec choice based on alphabet, no codec1-vs-codec2
  selection, no separate PFP-vs-SA ordering branch, no tag/format threshold);
- **one SymbolTape model**: integer sequence + `DocumentTable` + explicit
  uniform boundary policy;
- **one shared generic boundary policy/query layer** for SEP/TERM/document
  boundaries; SEP/TERM is not a token-only sharded convention. Alphabet range
  (content `0..100277`, `SEP=100278`, `TERM=100279`) and the document policy
  (SEP after every document including empty documents; ONE global TERM at the
  complete-corpus end) are explicit parameters of that shared boundary policy;
- **no `2^30` semantic cap**, no document-disjoint semantic shards, no
  per-shard `TERM`, no independent per-shard index, and no query aggregation
  of shard/range-local indexes.

Unavoidable artifact/query adapter exceptions are stated honestly:
(i) the artifact container encoding (`SXI2 v10` byte container vs draft
`XSTK2` global token index), and (ii) a thin query/adapter layer for the
token-view schema-v1 output and optional byte-span spelling mapping. Neither
adapter contains an ordering algorithm, codec selection, or threshold; the
global FM query core is shared.

The W95 census showed generic token-PFP order-exact but rejected it on
performance; W99 then proposed a direct-token-SA + `2^30` shard exception.
The operator withdrew that recommendation and mandated the generic global
symbol-PFP/range architecture in the charter. W100 therefore prototypes the
corrected generic path and measures its cost; it makes no serving/scale claim.

## 2. SymbolTape, DocumentTable, and one global order

### 2.1 Canonical SymbolTape `S`

For a dataset (fixture / A3 / read-only ~100 MB A10 Tier-1 prefix):

- content tokens `0..100277` (EOS `100257` and PAD `100277` ordinary content);
- `SEP = 100278` after **every** document including empty documents;
- **one** `TERM = 100279` at the complete-corpus end (`position N-1`,
  `terminator_count = 1`);
- `S = doc_0_content ++ [SEP] ++ ... ++ doc_{D-1}_content ++ [SEP] ++ [TERM]`,
  `N = tokens + docs + 1`;
- `DocumentTable` rows carry `content_start`, `content_end`, `sep_pos`,
  `token_first_global`, `token_count`, `empty`. Empty documents are real
  `SEP,SEP` boundaries (fixture has 3; A3/slice have 0).

The lab validates the tape/table fail-closed (`tape-schema`): content range,
SEP placement, empty docs, one global TERM final, accounting `N = tokens +
docs + 1`, and equality with the source document counts. No per-shard or
per-range terminator is manufactured.

### 2.2 One global index order

The index uses the same reversed-cyclic orientation as the byte container
`SXI2` and the existing token core, now global:

```
Q = rotate_left(reverse(S), 1)          # Q ends with the unique global TERM
one global suffix order = suffix order of Q
```

`Q` is the reversed-cyclic global order tape; `S` remains the canonical
SymbolTape. The generic symbol-PFP order key is verified position-wise exact
against the independent direct token suffix oracle on the full forward `S`
(parity with W95) and on `Q` (the one index order). Only one global index is
built and queried; there are no semantic shards.

The generic engine is the existing read-only
`xsa/runtime/pfp/parse.cpp ids` + `lift.cpp` over the full integer tape:
W=8 whole-symbol FNV-1a mod-31 trigger, overlapping phrases, lexical phrase IDs,
terminal flag, equal-phrase tie by successor parse rank, recursive PFP, and
`pfp_lift` upward. No PFP-for-bytes/direct-token-SA fork; direct SA and direct
scan are lab-only oracles and never index builders.

## 3. Lexical execution ranges and global carry/stitch

Execution ranges are **contiguous rank intervals** `[lo,hi)` of the one global
suffix order, sized by a declared execution-only credit (`range_ranks`, rows
per range; `0` = single whole-corpus range). They are not document-disjoint
shards, not tied to `2^30`, and never carry a range-local terminator or a
range-local C/wavelet/BWT/SA index.

Construction stitches with global bases/carry:

- BWT rows are written at global rank base `lo`; range metadata records only
  `rank_lo`, `rank_hi`, `rows`, `rank_base`, `sa_sample_base`;
- global C table is the cumulative sum of global symbol counts;
- wavelet matrix stable partitions use per-range zero/one counts with global
  `zeros_base` and `ones_base = total_zeros + ones_carry`; rank blocks every
  512 bits carry cumulative ones across range boundaries;
- SA samples every 64 rows use the global row rank base and `SA_R` values;
- one global DocumentTable and one global `TERM`; `range_dir.json` is optional
  execution-only metadata excluded from the logical index identity, and the
  query path never opens or aggregates it.

Range policies exercised: fixture `[0, 7, 64, 512]`, A3
`[0, 262144, 65536, 4096, 1000]`, ~100 MB slice
`[0, 4194304, 1048576, 262144, 4097]` (odd/non-divisible sizes exercise carry
and partial-block stitching).

## 4. Prototype evidence (fixture / A3 / ~100 MB slice)

All numbers are one observation under recorded load/affinity
(`taskset -c 0-7`; see `identity.json`/`checks.json`). No A10/10 GB/100 GB run.
The ~100 MB slice is the same read-only 17,036-document prefix of accepted A10
Tier-1 as W95 (`S.u32` SHA-256 `fc27409b…`, 25,018,352 symbols).

### 4.1 Tape and exact global order / recursive lift

| Dataset | N | docs | tokens | empty | seps | terms | S PFP L1 (m/k/owned) | Q PFP L1 (m/k/owned) | PFP order vs direct oracle | recursive lift = direct | max/mean LCP |
|---|---:|---:|---:|---:|---:|---:|---|---|---|---|---|
| fixture | 1,771 | 13 | 1,757 | 3 | 13 | 1 | 78 / 63 / 1,658 | 70 / 57 / 1,667 | exact (bad=0, equal_keys=0, starts=true, reconstruct=true) | true (S/Q) | 120 / 5.12825 |
| A3 | 835,804 | 2,209 | 833,594 | 0 | 2,209 | 1 | 26,627 / 25,511 / 802,680 | 27,013 / 26,000 / 801,052 | exact (bad=0, equal_keys=0, starts=true, reconstruct=true) | true (S/Q) | 1,291 / 21.2265 |
| 100 MB | 25,018,352 | 17,036 | 25,001,315 | 0 | 17,036 | 1 | 807,590 / 788,216 / 24,711,249 | 808,919 / 788,422 / 24,711,691 | exact (bad=0, equal_keys=0, starts=true; 25M reconstruct not run) | true (S/Q) | 7,423 / 8.15979 |

W95 parity: fixture/A3/slice S PFP census and LCP values match W95; slice L1
metadata is 9,536,256 B and all-level metadata 9,750,787 B exactly as W95.
Recursive levels continue to `m=1`; `pfp_lift` L1 inverse bytes equal the
independent direct inverse of the L1 parse tape on all datasets/tape orders.

### 4.2 Range-size invariance

For every dataset, all declared range policies produce **byte-identical**
logical members (`docs.bin`, `c_table.bin`, `wavelet.bin`, `sa_samples.bin`)
and identical debug BWT, while range counts/carry checksums and optional range
directory differ as execution metadata. Query answers (`next-token`, `count`,
`branch`, `query`) normalized without timings are identical across all range
policies; deleting `range_dir.json` gives the same query answers.

| Dataset | logical index bytes | components (docs/C/wavelet/SA) | logical SHA-256 (all policies) | range policies | range counts |
|---|---:|---|---|---|---|
| fixture | 807,670 | 656 / 802,264 / 4,494 / 256 | `f28ae01e…` | 0,7,64,512 | 1 / 253 / 28 / 4 |
| A3 | 3,011,196 | 106,064 / 802,264 / 1,998,356 / 104,512 | `f594e6f4…` | 0,262144,65536,4096,1000 | 1 / 4 / 13 / 205 / 836 |
| 100 MB | 64,557,030 | 817,760 / 802,264 / 59,809,678 / 3,127,328 | `637d391c…` | 0,4194304,1048576,262144,4097 | 1 / 6 / 24 / 96 / 6107 |

### 4.3 Exact global query / accounting

Query paths: global FM backward search on one global C table + one global
wavelet, histogram enumeration over the interval, global SA samples + LF walk
for occurrence query, global DocumentTable for doc/token indices and SEP
boundaries. The independent direct-scan oracle scans `S` documents directly;
the A3 38-pattern set additionally matches the frozen Tier-2 oracle read-only
positive control exactly.

| Dataset | patterns | next-token vs oracle | count | branch(k=4) | query occurrences | accounting/no-TERM | frozen A3 oracle | index next-token wall / RSS | oracle wall / RSS |
|---|---:|---|---|---|---|---|---|---|---|
| fixture | 33 | 0 mismatches | 0 | 0 | 33/33 sets exact | 0 | n/a | <0.01 s / 2 MB | <0.01 s / 2 MB |
| A3 | 38 | 0 mismatches | 0 | 0 | 38/38 sets exact (all support ≤2,386) | 0 | 38/38 exact | 0.0 s / 6 MB (mean 25.5 µs, p95 80 µs) | 0.08 s / 8 MB |
| 100 MB | 19 | 0 mismatches | 0 | 0 | 19/19 sets exact (all support ≤74,410) | 0 | n/a | 0.10 s / 123 MB (mean 238 µs, p95 497 µs, max 3,299 µs) | 2.39 s / 197 MB |

Accounting enforced on every record: `content_support + sep_count ==
raw_support == sum(next_symbol_histogram)`, ascending histogram keys, status
rule (`OFF_CORPUS`/`FORCED`/`FORK`), `sep_count = histogram[SEP]`, `TERM`
never in histogram/branches/occurrences, `next_symbol == SEP iff occurrence
ends at document content end`, branch `sum(branches)+other == raw_support`.
Slice examples: pattern `[18]` support 74,410 (4,453 distinct next symbols,
23 SEP); `[1459]` support 1,025 (6 SEP); `[1880,366,18]` FORCED with SEP=1;
cross-boundary pair `[18,1340]` and off-corpus patterns `OFF_CORPUS`; A3
`[627]` support 2,386 with 1,994 SEP, showing boundary accounting at scale.
`query` occurrence parity is exact as a multiset; index locate is slower than
direct scan on dense depth-1 patterns because it LF-walks up to 63 steps per
row (17.54 s for ~75k rows vs 2.41 s direct oracle) — a known prototype cost.

### 4.4 Cost, storage, and W95 comparison

Measured on ~100 MB slice (no A10/Pile build):

| Quantity | Measured |
|---|---:|
| PFP metadata S all levels (5) | 9,750,787 B (L1 9,536,256 B; W95 identical) |
| PFP metadata Q all levels (5) | 9,758,001 B (L1 9,543,220 B) |
| Global logical index | 64,557,030 B = 2.5804 B/symbol |
| PFP metadata ratio to global index | S 15.104%, Q 15.115% |
| W95 XSTK1 core projection | 60,693,556 B (2.426 B/symbol) → global index = 1.0637× |
| W95 metadata ratio to XSTK1 core | 16.066% |
| Direct SA oracle (S / Q) | 18.56 s / 18.94 s, 587 MB RSS |
| PFP L1 parse (S / Q) | 0.41 s / 0.46 s, 364 / 366 MB RSS |
| PFP order check S / Q | 6.54 s / 6.56 s, 458 MB RSS |
| Global index build (5 range policies) | 8.01–8.16 s, 713 MB RSS each |
| Query next-token (19 patterns) | 0.10 s / 123 MB index vs 2.39 s / 197 MB oracle |
| Query occurrences (all 19 patterns, ~75k rows) | 17.54 s / 123 MB index vs 2.41 s / 197 MB oracle |

The global index is ~6.4% larger than W95's XSTK1 core projection because it
uses global 64-bit C table/rank blocks/SA samples and an explicit global
DocumentTable (required once global `N` can exceed `2^32` at Pile scale);
sharding/2^30 semantics are gone. Range policy does not change bytes.
Read-only linear projections from measured slice ratios (NOT builds):
A10 Q metadata 957.9 MB vs global index 6.337 GB (15.1%; W95 A10 projection
957.19 MB metadata vs 5.880 GB XSTK1 core, 16.3%); Pile Q metadata 125.29 GB
vs 828.87 GB (15.1%; W95 125.19 GB vs 769 GB, 16.3%). A10/Pile are not run.

## 5. XSTK2 global layout (draft; details in receipt XSTK2_GLOBAL_LAYOUT.md)

- New explicit global format (`XSTK2`), **fail-closed refusal of old sharded
  `XSTK1` by name**; not an in-place reinterpretation.
- Global header: global doc/token counts, `separator_count == doc_count`,
  `terminator_count == 1`, `n_symbols_total = tokens + docs + 1`, alphabet
  content range/SEP/TERM, global reversed-cyclic orientation, 64-bit global
  rank/run fields, optional direct-tokenizer binding, no `shard_count` /
  `shard_dir` / `virtual_base`.
- Members: global manifest; one global `DocumentTable`; one global C table
  (global bases, 64-bit); one global wavelet (global N, 17 levels, 64-bit rank
  blocks); one global SA sample array (global stride 64, 64-bit values);
  optional execution-range directory carrying global base/carry only.
- No per-shard members 16+, no per-shard `TERM`, no per-shard C/wavelet/SA,
  no query aggregation; query operates on the one global index and never
  reads the range directory.
- Required tests: range invariance across multiple credit sizes (including
  odd/non-divisible), global terminator/carry, exact order/query parity vs
  independent oracles, accounting/no TERM, fail-closed XSTK1 refusal.

Production seams/blockers/Emender acceptance questions are listed in the
receipt `README.md` and `XSTK2_GLOBAL_LAYOUT.md`.

## 6. Core Lean invariant

`lean/TokenSpaceGlobal.lean` (compiled `cd lean && lake env lean
TokenSpaceGlobal.lean`, Lean 4.37.1, rc=0, no `sorry`, only standard
`propext` dependency):

- content/SEP/TERM boundary facts (`content_lt_sep`, `content_ne_sep`,
  `content_ne_term`);
- `rank_carry_stitch`: `Rank x (lo+d) xs = Count x (take lo xs) + Rank x d
  (drop lo xs)` (global carry + local range rank);
- `count_flatten`: count over a range partition equals the sum of range-local
  counts (global C/histogram invariance under range size);
- `one_global_term_count`: a one-TERM global order partitioned into ranges
  still sums to one TERM (no per-range terminator);
- `content_pattern_excludes_term` / content-only next symbols exclude TERM
  (document boundaries contribute SEP instead).

## 7. Path unification / exception section

- One generic symbol engine/codec: generic integer-sequence symbol-PFP +
  recursive + lift + lexical-range/FM query; same algorithm for byte values
  and token IDs; only word width/alphabet range/boundary symbol parameters
  differ. No codec1-vs-codec2 selection, no alphabet-based branch, no
  PFP-vs-SA fork.
- Shared generic boundary policy: SEP/TERM/DocumentTable/query boundary layer
  is common, not token-only sharded convention.
- Static guard over new lab code (comments stripped): 0 forbidden code hits
  for `2^30`/`1<<30`/`SHARD_CAP`/`shard_dir`/`virtual_base`/nonzero
  per-shard or per-range terminators/semantic shards/codec selection/byte-vs-
  token branch; query function reads no range directory and mentions no
  semantic shard. (Comment mentions are explicit negative requirements.)
- Exceptions added: **none**.
- Honest unavoidable adapter exceptions: byte `SXI2 v10` container adapter,
  draft `XSTK2` token artifact adapter, thin token-view schema-v1/optional
  byte-span query output adapter; none contains ordering/codec/threshold.
- Tier-2 role: read-only frozen A3 oracle positive control only; no mutation
  or format reuse; no A10 rebuild.
- Blocker (W100 honest gap): production generic PFP-to-BWT full owned-offset
  suffix-order expansion (PFP naming/lift emitting the full global suffix
  permutation or range slices) is not built here; the lab builder consumes
  the unique global order after the generic PFP order key is proved identical
  to the independent direct suffix oracle on all N positions. W101 owns the
  XSTK2 global format/query contract and guard update.
