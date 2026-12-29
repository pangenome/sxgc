# W102 — generic symbol-PFP → full global owned-offset suffix-order expansion (lab prototype + production seam)

> **SUPERSEDED (XSTK3 product switch):** `docs/xstk3-token-virtual-end-format.md`
> is the current normative token-space format spec. XSTK3 v3 replaces stored
> SEP/TERM tape symbols with a virtual END + `DocumentTable`, has no
> `token_starts` member, synthesizes virtual SEP `100278` at query time, and
> retires TERM `100279`; old `XSTK2` files/pins are refused/historical only.
> This document is retained read-only as historical XSTK2 evidence; old XSTK2
> logical/container pins are retired and not acceptance targets. Historical
> receipts are byte-unchanged. Current product gate:
> `gates/token_space_xstk3_product.py`.


- **Lane:** W102 (lab/prototype + design evidence only; **acceptance is NOT
  claimed**).
- **Baseline:** SXGC main
  `3d4284297f4bb61ebfdb772c11756521d7d5f3a8` (`receipt: bind Emender W100
  bounded acceptance and W101 XSTK2 global contract confirmation`). Isolated
  worktree, one writer; no push/merge.
- **Governing charter:** `docs/token-space-index-charter.md`. W100 accepted as
  bounded lab/prototype evidence only; W101 confirmed the XSTK2 global contract
  and blocked product XSTK2 until the production generic PFP-to-BWT full
  owned-offset expansion was proven on both symbol alphabets.
- **Scope:** close the W100 blocker in lab form: one generic integer
  `SymbolTape` + `DocumentTable` + uniform boundary policy (content range, SEP
  after every document including empty, one global `TERM`), parameterized only
  by word width/range, tested through the same code for BOTH a byte alphabet
  and a token alphabet; generic symbol-PFP parse recursion + generic `pfp_lift`
  (no direct suffix oracle in the builder) → actual full global owned-offset
  suffix permutation in declared lexical symbol slices with global rank
  bases/carry → one global BWT/wavelet/FM/C/SA/docs index → exact oracle proof,
  exact query, range-size invariance, cost/W100 comparison, production seam
  options, static guard, core Lean invariant. No product source/default/flag/
  format edit, no A10/10 GB/100 GB/Pile run, no Emender/Tier-1/Tier-2/container
  mutation.
- **Deliverables:** `gates/token_space_expand_lab.cpp`,
  `gates/token_space_global_w102.py`, `lean/TokenSpaceExpansion.lean`, this
  document, and the receipt directory
  `gates/receipts/architecture-b/token-space-index/global-expansion-w102/`
  (`README.md`, `checks.json`, `metrics.json`, `identity.json`,
  `design_confirmation.json`, `production_seam.json`, `guard_baseline.json`,
  `logs/`).

## 1. One input abstraction for both alphabets

The W102 lab has one generic boundary/alphabet parameter record and one
`SymbolTape`/`DocumentTable` representation; the same executable, parser, lift,
expansion, index builder, query engine and direct-scan oracle are used for both
alphabets. Only the word width/range and boundary symbol values vary:

| Alphabet | `sigma` | content | `SEP` | `TERM` | wavelet levels | word bits |
|---|---:|---|---:|---:|---:|---:|
| `byte256` | 256 | `0..253` | 254 | 255 | 8 | 8 |
| `token100280` | 100,280 | `0..100277` | 100,278 | 100,279 | 17 | 17 |

Shared boundary policy for both: content symbols `< sigma`, `SEP` after every
document including empty documents, exactly **one** global `TERM` at the
complete-corpus end, `N = symbols + docs + 1`, `separator_count = doc_count`,
`terminator_count = 1`, no per-range terminator. `tape-schema` fails closed on
content range, SEP placement, empty documents, one final TERM, accounting, and
optional per-document counts. No alphabet branch, codec chooser, threshold, or
separate byte/token ordering path exists in the lab source (static guard below).

Datasets exercised through this one code path:

| Dataset | Alphabet | Docs | Symbols | N | Empty docs |
|---|---|---:|---:|---:|---:|
| `byte_fixture` | byte | 12 | 1,615 | 1,628 | 3 |
| `byte_docs` | byte | 10 | 91,927 | 91,938 | 3 |
| `token_fixture` | token | 13 | 1,757 | 1,771 | 3 |
| `token_a3` | token | 2,209 | 833,594 | 835,804 | 0 |
| `token_slice` | token | 17,036 | 25,001,315 | 25,018,352 | 0 |

`byte_fixture` is a deterministic synthetic byte tape (empty/adjacent-empty
docs, duplicate docs, trigger-dense content, EOS/PAD-like byte values, short
docs); `byte_docs` is built from local repository text documents with SEP
boundaries (including empty and duplicate documents); the token datasets are
the W95/W100 deterministic fixture, accepted A3 Tier-1, and the read-only
~100 MB A10 Tier-1 prefix (`S.u32` SHA-256 `fc27409b…`).

## 2. Generic owned-offset expansion (no direct suffix oracle in builder)

For the one global index-order tape `Q = rotate_left(reverse(S), 1)`
(`Q = reverse(S[:-1]) ++ [TERM]`):

1. `pfp_parse ids` (existing read-only generic integer-symbol PFP parser) is
   applied to the full tape and then recursively to each `parse.u64` until the
   census reaches `m = 1` (all datasets: leaf level 3–5, `leaf_m = 1`). No leaf
   suffix sort is needed: the single-occurrence parse tape has trivial inverse
   `[1]` (END rank 0), which is seeded.
2. `pfp_lift` (existing read-only generic integer-symbol lift) is applied
   upward from the trivial leaf inverse to the level-1 inverse. The builder
   never invokes the direct suffix oracle or any leaf suffix ranker.
   Verification only (not used by the builder): the lifted level-1 inverse
   equals the independent direct inverse of the level-1 parse tape on every
   dataset (recorded as `lifted_l1_inverse_equals_direct_oracle: true`).
3. `expand-order` consumes the level-1 `parse.u64` + `typemeta` (frequencies,
   strides, terminal word) + lifted inverse (benign permutation of phrase
   boundary suffix ranks). It reconstructs owned-offset coverage from the parse
   strides and sorts every owned offset by the generic PFP key:
   `(finite representative window from the offset to phrase end plus the
   W=8 symbol overlap [terminal shorter], then successor phrase rank, then
   unique position)`. Count buckets by leading window symbol give declared
   **lexical execution slices** (contiguous symbol intervals of the one global
   order) with global rank base/carry; each slice sorts its symbol buckets and
   writes into the global rank interval. No per-slice terminator, no per-slice
   index, no query aggregation.
4. The builder asserts coverage/permutation and strict adjacent key increase;
   the emitted permutation is compared byte-for-byte to the independent direct
   suffix-array oracle (W100 committed `gates/token_space_global_lab.cpp
   direct-sa`, prefix-doubling radix, oracle only) on **all N positions**.

Expansion key statistics and lexical slice evidence:

| Dataset | L1 PFP (m / k / owned distinct) | Expansion cmp calls | Equal-window ties resolved by successor rank | Slice widths | Same order all widths | Expansion order SHA-256 |
|---|---|---|---:|---|---|---|
| `byte_fixture` | 65 / 52 / 1,524 | 6,488 | 588 | 0, 1, 32 | yes | `3422e07f…` |
| `byte_docs` | 2,958 / 2,707 / 86,373 | 1,370,605 | 18,713 | 0, 1, 32 | yes | `229a30d8…` |
| `token_fixture` | 70 / 57 / 1,667 | 10,561 | 554 | 0, 1, 16 | yes | `b20f63e9…` |
| `token_a3` | 27,013 / 26,000 / 801,052 | 8,785,787 | 227,693 | 0, 32, 4096 | yes | `b5cb0f35…` |
| `token_slice` | 808,919 / 788,422 / 24,711,691 | 410,527,273 | 2,101,919 | 0, 256, 4096 | yes | `407768e8…` |

Exact all-position proof: expansion permutation == independent direct suffix
oracle for every dataset (0 mismatches). Bounded extra forward-`S` expansion
checks on `byte_fixture`, `byte_docs`, `token_fixture` also equal the direct
suffix oracle on all positions. Slice grouping changes only execution metadata
(slice count and carry checksum); the emitted permutation is identical.

## 3. One global index and range-size invariance

`build-index` builds **one** global reversed-cyclic BWT/wavelet/FM index over
the expansion order: one global C table, one global wavelet (17 or 8 levels,
512-bit rank blocks), one global SA sample array (stride 64), one global
DocumentTable, one global TERM; execution rank ranges use global zeros/ones
bases and cumulative rank-block carry/stitch. BWT inversion is verified to
reproduce `S` exactly. No semantic shards, no per-range terminator, no
per-range independent index, no query aggregation.

| Dataset | Range policies (`range_ranks`) | Range counts | Logical members identical | Logical SHA-256 | Debug BWT SHA-256 |
|---|---|---|---|---|---|
| `byte_fixture` | 0, 7, 64, 512 | 1 / 233 / 26 / 4 | yes | `117ac7d4…` | `b445425a…` |
| `byte_docs` | 0, 13, 1024, 4097 | 1 / 7073 / 90 / 23 | yes | `37003d56…` | `fb0b0302…` |
| `token_fixture` | 0, 7, 64, 512 | 1 / 253 / 28 / 4 | yes | `aa73f710…` | `323db051…` |
| `token_a3` | 0, 262144, 65536, 4096, 1000 | 1 / 4 / 13 / 205 / 836 | yes | `0790ffc0…` | `80a6816b…` |
| `token_slice` | 0, 4194304, 1048576, 262144, 4097 | 1 / 6 / 24 / 96 / 6107 | yes | `70c2511c…` | `c19c848a…` |

Logical members are `docs.bin`, `c_table.bin`, `wavelet.bin`, `sa_samples.bin`,
and the shared `alphabet.json` policy. Query answers (all four ops, normalized
without timing fields) are identical across every range policy and identical
when `range_dir.json` is deleted.

## 4. Exact query, accounting, SEP/no-TERM, A3 frozen control

The generic global FM query engine and independent direct-scan oracle use the
same patterns and record schema (`sxgc-arch-b-token-view-next-token-schema-v1`
field set, adapted generically to the alphabet's content symbols; `vocab_size =
content_max + 1`).

| Dataset | Patterns | next-token / count / branch mismatches | query occurrence sets | Accounting / no-TERM | A3 frozen Tier-2 38/38 | Index next-token wall / RSS | Oracle wall / RSS |
|---|---:|---|---|---|---|---|---|
| `byte_fixture` | 38 | 0 / 0 / 0 | 38/38 exact | 0 mismatches | n/a | <0.01 s / 2 MB | <0.01 s / 2 MB |
| `byte_docs` | 13 | 0 / 0 / 0 | 13/13 exact | 0 mismatches | n/a | <0.01 s / 2 MB | 0.01 s / 2 MB |
| `token_fixture` | 33 | 0 / 0 / 0 | 33/33 exact | 0 mismatches | n/a | <0.01 s / 2 MB | <0.01 s / 2 MB |
| `token_a3` | 38 | 0 / 0 / 0 | 38/38 exact | 0 mismatches | **38/38 exact** | 0.01 s / 6 MB (mean 30.7 µs, p95 97 µs) | 0.09 s / 8 MB |
| `token_slice` | 19 | 0 / 0 / 0 | 19/19 exact | 0 mismatches | n/a | 0.08 s / 123 MB (mean 198 µs, p95 442 µs) | 2.41 s / 197 MB |

Enforced on every record: `content_support + sep_count == raw_support ==
sum(next_symbol_histogram)`; ascending histogram keys; status rule
(`OFF_CORPUS`/`FORCED`/`FORK`); `sep_count == histogram[SEP]`; `TERM` never in
histogram/branches/occurrences; `next_symbol == SEP iff occurrence ends at
document content end`; branch `sum(branches)+other == raw_support`; occurrence
sets match the direct-scan oracle as exact multisets. For `token_a3` the frozen
Tier-2 positive control is read only (no mutation) and matches exactly 38/38.

## 5. Cost, storage, PFP metadata, and W100 comparison

Measured ~100 MB slice (`token_slice`, N = 25,018,352):

| Quantity | W102 (expansion builder + index) | W100 (direct oracle order + index) |
|---|---:|---:|
| PFP metadata L1 / all levels (Q) | 9,543,220 B / 9,758,001 B | 9,543,220 B / 9,758,001 B |
| PFP parse (L1 + levels) wall | 0.48 s (L1 0.47 s / 365,944 KB RSS) | 0.46 s (W100 recorded) |
| Generic lift (levels 4→1) wall | 0.08 s | W100 lifts (recorded) |
| Expansion wall / RSS | **24.88 s / 354,912 KB** | n/a (W100 consumed direct order) |
| Direct suffix oracle wall / RSS | 18.39 s / 587,412 KB | 18.94 s / 587 MB (recorded) |
| Expansion order storage | 4 B/symbol (100,073,408 B) | same |
| Global index core logical bytes | **64,557,030 B** (2.5804 B/sym) | 64,557,030 B |
| Global index with shared alphabet policy | 64,557,165 B (+135 B) | n/a |
| Global index build wall / RSS | 7.81 s / 688,636 KB | 7.76 s / 713,860 KB |
| Index member bytes equal W100 | **yes** (docs/C/wavelet/SA/BWT) | reference |
| PFP metadata / global index | 15.115% | 15.115% |
| Query next-token (19 patterns) | 0.08 s / 123 MB | 0.10 s / 123 MB |
| Query occurrences (all 19, ~75k rows) | 17.53 s / 123 MB vs oracle 2.34 s | 17.54 s / 197 MB oracle 2.41 s |

A3 (`token_a3`): PFP metadata all levels 216,013 B, expansion 0.35 s / 13.7 MB
RSS vs direct oracle 0.15 s / 19.9 MB; global index core 3,011,196 B
(3.6029 B/sym), build 0.21 s / 26 MB; W100 index member bytes equal; expansion
order equals W100 direct oracle order. Byte datasets are small bounded
prototypes (no production byte dataset cost claim).

The expansion prototype is an exact full-window sort with leading-symbol
bucketing (410.5M comparator calls on the 25M-position slice; 2.10M equal-window
ties resolved by successor rank). It is slower than W100's direct suffix oracle
on wall time (24.9 s vs 18.4 s) but uses ~40% less RSS (355 MB vs 587 MB) and
replaces sharded direct SA with the generic symbol path; production
`rows.cpp`-style prefix/radix range refinement is not built here. Read-only
linear projections from measured slice ratios (NOT builds): A10 expansion-order
storage 9.82 GB, PFP metadata 957.9 MB, global index 6.337 GB; Pile
expansion-order storage 1.285 TB, PFP metadata 125.29 GB, global index
828.87 GB. No A10/Pile build or claim.

## 6. Production seam and options

Full machine-readable seam: receipt `production_seam.json`. Current product
seams:

- **Generic parse/rank/lift already exists:** `xsa/runtime/pfp/parse.cpp`
  (`pfp_parse ids`) + `xsa/src/build_pfp.rs::rank_tape` + `xsa/runtime/pfp/lift.cpp`
  operate on integer symbols; the `alphabet < n` / `n >= 16` census branch at
  `build_pfp.rs:1572-1576` is the remaining ordering threshold (W101 class iii).
- **Byte full-order expansion:** `xsa/runtime/pfp/rows.cpp` +
  `range_fragment.cpp` (byte-specific 9-bit/256-symbol digit/range/χ/emit
  stack) feed canonical `SXI2 v10`.
- **Token deprecated path:** `xsa/src/token_build.rs` (shard plan/builder,
  `shard_dir`), `xsa/src/token_sa.rs::suffix_array_u32` (direct SA-IS),
  `xsa/src/token_index.rs` (sharded BWT/wavelet/FM/C/SA, query aggregation).
- **W102 empty seam closed in lab:** generic owned-offset expansion
  (`gates/token_space_expand_lab.cpp::cmd_expand_order` and generic global
  index/query) consuming generic PFP parse/typemeta/inverse and emitting the
  full global suffix permutation in lexical symbol slices; proven exact on both
  alphabets and range-invariant.

Options (no alternate algorithm branches):

- **OPT-W102-A (charter target, broad):** generalize the one PFP build path to
  `SymbolTape{Alphabet,DocumentTable,SepTermPolicy}` for both alphabets, share
  parse/lift + generic expansion, keep SXI2 v10 and XSTK2 as thin artifact/query
  adapters. Requires generalizing the byte-specific range/χ/emit stack and full
  XSTK2 writer/reader/query; too broad for this lab lane.
- **OPT-W102-B (recommended bounded product seam):** factor the W102 generic
  expansion + global wavelet/FM module (Rust module or generic PFP expand
  stage) used by both paths: token path uses it instead of `token_sa.rs` direct
  SA and sharded `token_index.rs`, emitting global XSTK2 BWT/wavelet/FM/C/SA/
  docs; byte path keeps SXI2 v10 untouched and can consume the same expansion
  order rather than owning a second ordering algorithm.
- **OPT-W102-C (lowest-risk burn-down, compatible with B):** first remove the
  `build_pfp.rs` alphabet/`n>=16` census threshold with forced-census parity,
  then add the shared expansion stage.

Recommended: **OPT-W102-B + OPT-W102-C**. Still requires XSTK2 product
reader/writer/global query (W101 contract), refusal/removal of the deprecated
token direct-SA sharded path, A3 global gate with frozen Tier-2 read-only parity,
and product guard forbidden=0. No product source/default/flag edit or product
integration was made in W102.

## 7. Path unification, static guard, and Lean invariant

- **One algorithm path (lab):** one integer SymbolTape/DocumentTable/boundary
  policy; one generic parse recursion + lift + owned-offset expansion; one
  global BWT/wavelet/FM index and global query; only word width/range, boundary
  symbol values, document boundary policy, and thin artifact/query adapters
  vary. No codec selection, no alphabet branch, no PFP-vs-SA branch, no
  semantic shard/`2^30` boundary, no per-shard/range TERM or index, no query
  aggregation. Direct suffix/scan oracles are lab-only verification and are
  never called by the expansion builder.
- **W102 lab static guard:** comment-stripped lab source has
  `forbidden_code_hits_count = 0` (`2^30`/cap/shard/`shard_dir`/`virtual_base`/
  per-range TERM/semantic shards/codec/alphabet-branch patterns); expansion
  builder does not call the direct suffix oracle; query path reads no range
  directory and mentions no semantic shard.
- **Product baseline guard (read-only):** `path_unification_guard.py` W101
  register baseline remains `scanned_files=191, hits=837, i=130, ii=147,
  iii=560, unregistered=0, forbidden=560` unchanged because W102 made no
  product source edit. Product integration must show forbidden=0.
- **Core Lean invariant:** `lean/TokenSpaceExpansion.lean` compiles with
  `cd lean && lake env lean TokenSpaceExpansion.lean` (rc=0, no `sorry`, no new
  axioms; only standard `propext`/`Quot.sound` on list lemmas): same boundary
  policy well-formed for byte and token alphabets; content excludes
  SEP/TERM; expansion key order and lexical leading-symbol separation; a
  strictly key-sorted permutation of owned offsets is strictly sorted by the
  true suffix order under the PFP key-soundness contract; sorted lexical slices
  concatenate; global rank-base/carry telescopes across any lexical slice
  split; concrete byte and token key examples through the same functions.

## 8. Blockers / open questions

1. **Product XSTK2 implementation not built:** writer/reader/global query and
   refusal/removal of the deprecated token direct-SA sharded path remain for a
   future authorized product lane; W101's optional global-only `exec_range_dir`
   contract still governs persisted range metadata (W102 range/slice metadata is
   build-side lab evidence only).
2. **Prototype expansion cost:** exact full-window sort (24.9 s / 355 MB at
   ~100 MB Q) is slower in wall time than W100's direct oracle (18.4 s) with
   lower RSS; production radix/prefix/streaming refinement is not built.
3. **Product guard baseline:** remains 560 class-iii hits (product source
   untouched); product integration must reach forbidden=0.
4. **No A10/10 GB/100 GB/Pile build or gate, no Tier-1/Tier-2/container/Emender
   mutation, no push/merge, no product flags/defaults.**

## 9. Reproduce

```sh
taskset -c 0-7 python3 gates/token_space_global_w102.py \
  --work-dir /tmp/w102-final-work \
  --out-dir gates/receipts/architecture-b/token-space-index/global-expansion-w102
# -> PASS (lab/prototype evidence only; acceptance NOT claimed), gate_wall_s=278.95
#    byte_fixture/byte_docs/token_fixture/token_a3/token_slice:
#    expansion order == independent direct suffix oracle on all N positions;
#    range-size invariance logical/BWT/query; exact global query/accounting;
#    A3 frozen Tier-2 38/38; W100 direct-order/index member-byte parity
cd lean && lake env lean TokenSpaceExpansion.lean
# -> rc=0; standard axioms only; no sorry/new axioms
python3 gates/path_unification_guard.py --self-test
python3 gates/path_unification_guard.py --report \
  --extra-register gates/receipts/architecture-b/token-space-index/format-guard-w101/format_rules_register.json \
  --json gates/receipts/architecture-b/token-space-index/global-expansion-w102/guard_baseline.json
python3 gates/path_unification_guard.py --check-confirmation \
  gates/receipts/architecture-b/token-space-index/global-expansion-w102/design_confirmation.json
# -> TOKEN_SPACE_INDEX_CONFIRMATION_VALID
```
