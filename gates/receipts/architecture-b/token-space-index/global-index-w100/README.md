# W100 — corrected global token-space index prototype (lab receipt)

- **Lane:** W100 (lab/prototype + design evidence only; **acceptance is NOT
  claimed**).
- **Baseline:** SXGC main `bc278f0a17633877bb4e785173c917f4fd644cde`.
  Isolated worktree, one writer; no push/merge.
- **Host / affinity:** AMD EPYC 7713 64-core, `nproc=256`; gate run under
  `taskset -c 0-7`; loadavg start `[5.65, 5.84, 6.04]`, end `[5.84, 5.79,
  5.97]`. Single observation under recorded host load; not a serving/scale
  benchmark.
- **Not run / not claimed:** no 10 GB/100 GB/Pile build or gate, no A10 index
  build/parity claim, no Emender/Tier-1/Tier-2/container mutation, no
  `xsa/src`/product default/flag/format edit, no push/merge. Tier-2 is used
  only as a frozen read-only A3 38-pattern positive control.

## Deliverables and hashes

| Artifact | SHA-256 |
|---|---|
| `docs/token-space-index-global-w100.md` | `50812e248e6e8a45f6584de337c8c54aaf032fe285f1d055d0f40b8e3dcabf6f` |
| `gates/token_space_global_lab.cpp` (lab prototype/oracle/index/query) | `c79cc46548dd1cf32c31f343128c5610695221e4103a0d6fe06dd696108f77dc` |
| `gates/token_space_global_w100.py` (gate driver) | `b3c9a3b254742cc15ee36333507a3af687dcee797d7cb157afa27f850f76ce6a` |
| `lean/TokenSpaceGlobal.lean` (core invariant) | `6ffee4cc6e06d33806cf4eb56fa5e23d30e6d7ca00ca019541c765b5570c3715` |
| `logs/lean.log` | `61f57523cfc63580e995c2c09901b6c5c75f680da6d560e95ca3e06c35e623d3` |
| `logs/MANIFEST.sha256` (all command logs) | `29449d00c4712d009f26b51d3b0d410056fab725c0a3a745bee31a00661adde1` |
| `XSTK2_GLOBAL_LAYOUT.md` | `8415e9c1077fcc8b2b41473f7b68139a4a9a11a3fe513651acb7b120b0c0d951` |
| `checks.json` | `5638fc4363187bcd66464be1eff19e531d6eac4adf3e8b0f6f91bbc85e80da65` |
| `metrics.json` | `0b64dbfc8434edbe632b93fa9a0444ba66fa8f6d647265f57754fc41502e4488` |
| `identity.json` | `068a046d7ef102a08481e1bf050da6b9bcb4f86c4dc5b75804add7e12d99d341` |
| `README.md` | recorded in commit; not self-referential |

No `xsa/` source, product test/gate/binary, Tier-1/Tier-2 asset, container, or
Emender file was created or modified. All large scratch/tape data lives under
`/tmp/w100-token-space-global-final`; only receipt JSON/logs and source/docs
are committed.

## Answer in one paragraph

The corrected global model is implemented and exact on fixture, A3, and a
read-only ~100 MB A10 Tier-1 prefix: one `SymbolTape` (integer sequence
content `0..100277`, SEP after every document including empty docs, **one**
global `TERM` at complete-corpus end) + `DocumentTable`; generic symbol-PFP /
recursive PFP / `pfp_lift` over the full token tape with the generic PFP order
key verified position-wise equal to an independent direct suffix oracle on all
N positions (fixture/A3/100MB, forward S and reversed-cyclic global index
tape Q); one global reversed-cyclic BWT/wavelet/FM index + global C table +
global SA samples + global DocumentTable built in declared execution ranges
(contiguous rank intervals; fixture `[0,7,64,512]`, A3
`[0,262144,65536,4096,1000]`, 100MB `[0,4194304,1048576,262144,4097]`) with
global rank/run bases and exact carry/stitch. All range policies produce
**byte-identical logical members** and identical query answers; the optional
range directory is execution-only, excluded from logical identity, and never
opened by query. Exact next-token/count/branch/query answers, full ascending
histograms, status/support/SEP accounting, no-TERM invariant, SEP/doc
boundaries, and occurrence sets match the independent direct-scan oracle on
all patterns (A3 38/38 also exact vs frozen Tier-2 oracle); no sharding,
per-shard `TERM`, `2^30` cap, query aggregation, or byte-vs-token ordering
codec branch is present. The measured ~100 MB global logical index is
64,557,030 B (2.5804 B/sym; 1.064× W95's 32-bit XSTK1 core projection due to
global 64-bit counters/docs); PFP metadata all levels is 9,750,787 B (S) /
9,758,001 B (Q), 15.1% of the global index vs W95's 16.1% of XSTK1 core.
W100 does **not** claim acceptance: production generic PFP-to-BWT full-order
expansion is an explicit blocker, and XSTK2 format/query contract + guard
update belong to W101.

## Operator law incorporated (including mid-run clarification)

After the alphabet/document front-end, byte and token builds are the **same
system** on a vector/image of integers + document boundaries, differing **only
in word width / alphabet range** (byte values vs token IDs). W100 enforces:

- one generic symbol-PFP/recursive/lift/lexical-range/query codec for byte and
  token (no algorithm/codec selection by alphabet, no codec1-vs-codec2, no
  PFP-vs-SA ordering branch, no tag/format threshold);
- one SymbolTape model + one explicit shared generic boundary policy/query
  layer for SEP/TERM/document boundaries (not a token-only sharded convention);
- one global order, one global terminator, no `2^30` semantic shard/cap, no
  per-shard `TERM`, no independent per-shard index, no query aggregation;
- honest unavoidable adapter exceptions: `SXI2 v10` byte artifact adapter,
  draft `XSTK2` token artifact adapter, and thin token-view schema-v1/optional
  byte-span query output adapter; none contains ordering/codec/threshold.

Evidence: `metrics.json.path_unification` records this law, one-codec
parameterization, shared boundary policy, declared execution-only ranges, and
static guard results. Comments in lab code containing negative statements
("no 2^30", "no semantic shards") are classified separately; stripped code
has **0 forbidden hits** (no `2^30`/`1<<30`/`SHARD_CAP`/`shard_dir`/
`virtual_base`/nonzero per-shard or per-range terminators/semantic shards/
codec selection/byte-vs-token branch). Query function reads no range
directory and mentions no semantic shard.

## 1. Tape, DocumentTable, and exact global order

Inputs (read-only; pre/post snapshots unchanged in `identity.json`): fixture
(13 docs incl 3 empty, 1,757 tokens, N=1,771, `S.u32` SHA `d2829817…`), A3
accepted Tier-1 (`7424bb34…`, N=835,804, 2,209 docs, 833,594 tokens), ~100 MB
A10 Tier-1 prefix (`fc27409b…`, N=25,018,352, 17,036 docs, 25,001,315 tokens).
`tape-schema` validates content ids `0..100277`, SEP after every document
including empty docs, exactly one global TERM at `N-1`, `N = tokens + docs +
1`, document counts vs source; no per-shard terminators (`per_shard_terminators:
0`, `semantic_shards: 0`).

| Dataset | docs/tokens/N | empty | S PFP L1 (m/k/owned) | Q PFP L1 (m/k/owned) | order bad/equal keys | starts equal | reconstruct | max/mean LCP |
|---|---|---:|---|---|---|---|---|---|
| fixture | 13 / 1,757 / 1,771 | 3 | 78 / 63 / 1,658 | 70 / 57 / 1,667 | 0 / 0 | true | true (S,Q) | 120 / 5.12825 |
| A3 | 2,209 / 833,594 / 835,804 | 0 | 26,627 / 25,511 / 802,680 | 27,013 / 26,000 / 801,052 | 0 / 0 | true | true (S,Q) | 1,291 / 21.2265 |
| 100 MB | 17,036 / 25,001,315 / 25,018,352 | 0 | 807,590 / 788,216 / 24,711,249 | 808,919 / 788,422 / 24,711,691 | 0 / 0 | true | not run at 25M | 7,423 / 8.15979 |

- `S` is the canonical forward SymbolTape; the one index order is the
  reversed-cyclic global orientation `Q = rotate_left(reverse(S),1)` (unique
  global TERM at end), same orientation family as `SXI2`/existing token core,
  now global. Both use the same generic `pfp_parse ids` + `pfp_lift`; `S` is
  extra W95 parity evidence, not a second index.
- Recursive PFP levels reach `m=1`; `pfp_lift` L1 inverse bytes equal the
  independent direct inverse of the L1 parse tape for S and Q on all datasets.
  W95 census/LCP numbers reproduce exactly; slice S L1 metadata 9,536,256 B /
  all levels 9,750,787 B equals W95.
- Independent direct suffix oracle is lab-only prefix-doubling radix SA (oracle
  only; never an index builder/codec fallback).

## 2. Lexical execution ranges and range-size invariance

Execution ranges are contiguous rank intervals `[lo,hi)` of the one global
order, sized by declared execution-only credit `range_ranks` (0 = whole
corpus). Global rank/run base/carry/stitch: BWT global rank base `lo`; wavelet
stable partitions with per-range zero/one counts and global `zeros_base` /
`ones_base = total_zeros + ones_carry`; 512-bit rank blocks carry cumulative
ones across boundaries; SA samples global stride 64 with global row base; one
global C table and one global DocumentTable; no per-range index/terminator.

| Dataset | range policies (`range_ranks`) | range counts | logical bytes identical | logical SHA-256 | BWT SHA-256 | query hashes equal (all 4 ops) | query without range_dir |
|---|---|---|---|---|---|---|---|
| fixture | 0, 7, 64, 512 | 1 / 253 / 28 / 4 | true | `f28ae01e…` | `323db051…` | true | true |
| A3 | 0, 262144, 65536, 4096, 1000 | 1 / 4 / 13 / 205 / 836 | true | `f594e6f4…` | `80a6816b…` | true | true |
| 100 MB | 0, 4194304, 1048576, 262144, 4097 | 1 / 6 / 24 / 96 / 6107 | true | `637d391c…` | `c19c848a…` | true | true |

Wavelet carry checksums and range directory differ by policy as execution
metadata; logical members (`docs.bin`, `c_table.bin`, `wavelet.bin`,
`sa_samples.bin`) and debug BWT are byte-identical. Each query op
(`next-token`, `count`, `branch`, `query`) normalized without timing fields has
one identical answer SHA-256 across all policies; deleting `range_dir.json`
gives the same answers.

## 3. Exact global query, accounting, SEP/no-TERM, oracle parity

Global FM backward search on one global C table + one global wavelet; histogram
enumeration over the interval; global SA samples + LF walk for `query`;
global DocumentTable for doc/token indices and SEP boundaries. Independent
direct-scan oracle scans documents directly; A3 38-pattern set additionally
equals the frozen Tier-2 read-only positive control.

| Dataset | patterns | next-token vs oracle | count | branch(k=4) | query occurrence sets | accounting / no TERM | frozen A3 | index next-token wall / RSS | oracle wall / RSS |
|---|---:|---|---|---|---|---|---|---|---|
| fixture | 33 | 0 mismatches | 0 | 0 | 33/33 exact | 0 mismatches | n/a | <0.01 s / 2 MB | <0.01 s / 2 MB |
| A3 | 38 | 0 mismatches | 0 | 0 | 38/38 exact | 0 mismatches | 38/38 exact | 0.0 s / 6 MB (mean 25.5 µs, p95 80 µs, max 517 µs) | 0.08 s / 8 MB |
| 100 MB | 19 | 0 mismatches | 0 | 0 | 19/19 exact | 0 mismatches | n/a | 0.10 s / 123 MB (mean 238 µs, p95 497 µs, max 3,299 µs) | 2.39 s / 197 MB |

Enforced on every record: `content_support + sep_count == raw_support ==
sum(next_symbol_histogram)`; ascending histogram keys; status rule; `sep_count
== histogram[SEP]`; no TERM in histogram/branches/occurrences; `next_symbol ==
SEP iff occurrence ends at document content end`; branch `sum+other ==
raw_support`; deterministic cold/warm equality. Slice examples: `[18]` support
74,410 (4,453 distinct next symbols, 23 SEP, content 74,387); `[1459]` support
1,025 (6 SEP); `[1880,366,18]` FORCED with SEP=1; cross-boundary pair
`[18,1340]` OFF_CORPUS; A3 `[627]` support 2,386 with 1,994 SEP. `query`
occurrence parity is exact as a multiset; index locate costs 17.54 s for ~75k
rows vs 2.41 s direct scan because prototype LF-walks up to 63 steps per row.

## 4. Storage, memory, wall cost, and W95 comparison

Measured ~100 MB slice (no A10/Pile build):

- Global logical index: **64,557,030 B** = 2.5804 B/sym (docs 817,760;
  C 802,264; wavelet 59,809,678; SA samples 3,127,328). Debug raw BWT
  (100,073,408 B) is excluded from logical index; range dir excluded.
- PFP metadata all levels: S **9,750,787 B** (L1 9,536,256; W95 identical),
  Q **9,758,001 B** (L1 9,543,220). Ratio to global index: S 15.104%, Q
  15.115%; W95 slice metadata ratio to XSTK1 core projection 16.066%.
- W95 XSTK1 core projection 60,693,556 B (2.426 B/sym); global index ratio
  1.0637× (+6.37%) due to global 64-bit C/rank blocks/SA and explicit global
  DocumentTable; same logical bytes for every range policy.
- Wall/RSS: direct SA S 18.56 s / 587 MB, Q 18.94 s / 587 MB; PFP L1 S 0.41 s
  / 364 MB, Q 0.46 s / 366 MB; PFP order check S 6.54 s / 458 MB, Q 6.56 s /
  458 MB; global index build 8.01–8.16 s / 713 MB per range policy; query
  next-token 0.10 s / 123 MB vs oracle 2.39 s / 197 MB; query occurrences
  17.54 s / 123 MB vs oracle 2.41 s / 197 MB.
- Read-only projections from measured slice ratios (NOT builds): A10 Q
  metadata 957.9 MB vs global index 6.337 GB (15.1%) [W95 A10: 957.19 MB vs
  5.880 GB XSTK1 core, 16.3%]; Pile Q metadata 125.29 GB vs 828.87 GB (15.1%)
  [W95 Pile: 125.19 GB vs 769 GB, 16.3%].

A3 measured logical index 3,011,196 B vs W95 XSTK1 core 2,834,128 B (1.0625×);
A3 PFP metadata S 212,459 B / Q 216,013 B (7.1–7.2% of global index);
A3 build 0.2 s / 28 MB; A3 query next-token mean 25.5 µs. Fixture logical
index 807,670 B (dominated by fixed 100,280-symbol C table); build/query
sub-millisecond. Full numbers in `metrics.json`.

## 5. XSTK2 global layout draft, production seams, blockers, Emender questions

Full requirements are in `XSTK2_GLOBAL_LAYOUT.md`: explicit `XSTK2`
magic/version with fail-closed refusal of old sharded `XSTK1`; global header
counts (`terminator_count == 1`, `separator_count == doc_count`,
`n_symbols_total`), shared alphabet/boundary parameters, global reversed-cyclic
orientation, 64-bit global C/rank-block/SA/range bases; global members
manifest + DocumentTable + one C table + one wavelet + one SA sample array +
optional execution-only range directory carrying global base/carry only; no
`shard_dir`/`virtual_base`/per-shard member IDs 16+/per-shard TERM/per-shard
indexes/query aggregation. Production seams: `xsa/src/token_index.rs`,
`token_build.rs` + generic `build_pfp.rs`, `token_view.rs`,
`xsa/tests/token_index.py`, W101 `path_unification_guard.py`.

**Blockers (honest W100 gaps):**
1. Production PFP-to-BWT full owned-offset suffix-order expansion (generic PFP
   naming/lift emitting the full global suffix permutation or range slices) is
   not built; W100 proves the generic PFP order key equal to the independent
   direct suffix oracle position-wise and prototypes the downstream
   range/BWT/wavelet/FM/query layer on that unique order.
2. XSTK2 product format/reader/writer/query contract and W101 guard update are
   not implemented; no product flags/defaults/A10/10GB/100GB/Pile run.
3. Occurrence locate prototype is slower than direct scan on dense depth-1
   patterns (LF-walk cost); not a serving claim.

**Emender acceptance questions:** (1) accept `XSTK2` magic/version and
fail-closed `XSTK1` refusal by name? (2) confirm global header/count rules and
removal of `shard_dir`/`virtual_base`/per-shard members/terminators? (3)
persist optional execution range directory or keep build-side derived; if
persisted, confirm global base/carry only/excluded from logical identity/never
read by query; (4) confirm query output schema-v1 unchanged and global-only
stderr stats (no per-shard/per-range fields)? (5) accept 64-bit global
rank/SA/C/range fields (+~6.4% slice logical bytes vs W95 32-bit per-shard
XSTK1 projection) or require variable width? (6) approve P3+ generic PFP
full-order expansion seam and whether a lab expansion prototype is required
before XSTK2 acceptance rather than using the position-wise verified order as
in W100; (7) required range-invariance acceptance matrix for fixture/A3/100MB/
1GB/10GB and any max range metadata overhead; (8) confirm Tier-2 remains
read-only A3 positive control only and W101 guard forbids `2^30`/`shard_dir`/
per-shard `TERM`/query aggregation/codec selection in logical/format/query
layers while allowing declared execution-only output-invariant range credit.

## 6. Path unification / exception register (W100)

- One generic symbol codec/engine: `operator_law`, `one_generic_codec`,
  `symbol_tape_model`, `shared_boundary_policy` in
  `metrics.json.path_unification`; only word width/alphabet range/boundary
  symbol values/document boundary policy/orientation are parameters.
- No alternate ordering/codec/algorithm; no alphabet-based branch; direct SA
  and direct scan are oracle-only (never index builder/codec fallback).
- No exceptions added. Honest unavoidable adapter exceptions: `SXI2 v10` byte
  artifact adapter, draft `XSTK2` token artifact adapter, thin token-view
  schema-v1/optional byte-span query output adapter; none contains ordering/
  codec/threshold.
- Static guard: `forbidden_code_hits_count: 0`,
  `single_codec_no_alphabet_or_byte_vs_token_branch_hits: 0`,
  `query_function_reads_range_directory: false`,
  `query_function_mentions_semantic_shard: false`; execution range metadata
  only in build (`range_dir.json`), 74 comment mentions are explicit negative
  requirements.
- Tier-2 role: frozen read-only A3 oracle positive control (38/38 exact); no
  mutation/format reuse; no A10 rebuild.
- Core Lean invariant `lean/TokenSpaceGlobal.lean` compiled rc=0 (`logs/lean.log`)
  with content/SEP/TERM boundary facts, `rank_carry_stitch`, `count_flatten`,
  `one_global_term_count`, and content-pattern-excludes-TERM; no `sorry`, only
  standard `propext`.

## 7. Validation performed

```sh
taskset -c 0-7 python3 gates/token_space_global_w100.py \
  --work-dir /tmp/w100-token-space-global-final
# -> PASS (lab/prototype evidence only; acceptance NOT claimed), gate_wall_s=224.58
#    self_test PASS; all checks true in checks.json; 3 datasets
#    (33 / 38 / 19 patterns; direct + A3 frozen oracle exact; range invariance true)
cd lean && lake env lean TokenSpaceGlobal.lean
# -> rc=0; only [propext] axioms printed; no sorry/new axioms
(cd gates/receipts/architecture-b/token-space-index/global-index-w100/logs && sha256sum -c MANIFEST.sha256)
```

Key checks (all true for fixture/A3/slice): one global TERM; SEP after every
doc incl empty; semantic_shards 0; PFP order equals direct oracle S and Q;
recursive lift equals direct S and Q; range size invariance logical/BWT/query
for all 4 ops; query exact vs direct oracle for next-token/count/branch/query
occurrences; accounting/no-TERM; query without range dir equal; A3 frozen
Tier-2 38/38; static guard 0 hits; bound inputs unchanged pre/post.

## 8. Resulting acceptance shape

Implemented the W100 lab prototype + design evidence: one global integer
SymbolTape/DocumentTable (content `0..100277`, SEP after every doc incl empty,
ONE global TERM), generic symbol-PFP/recursive/lift order verified exact
vs independent direct suffix oracle on fixture/A3/100MB (forward S and global
index order Q), one global reversed-cyclic BWT/wavelet/FM + global C/SA/docs
index built in declared lexical execution ranges with global base/carry/stitch,
byte-identical logical members and identical query answers across multiple
range sizes (including odd sizes), exact global token next-token/count/branch/
query parity, full histogram/status/support/SEP accounting/no-TERM, cost/W95
comparison, static path-unification guard, core Lean invariant, and draft
XSTK2 global layout requirements with production seams/range-invariance tests/
global terminator/carry/blockers/Emender questions. Out of scope and
intentionally absent: product source/format/flags/defaults changes, A10/10GB/
100GB/Pile builds/gates, Tier-1/Tier-2/container/Emender mutation, push/merge.
