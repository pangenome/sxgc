# W102 — generic symbol-PFP → full global owned-offset expansion (lab receipt)

- **Lane:** W102 (lab/prototype + design evidence only; **acceptance is NOT
  claimed**).
- **Baseline:** SXGC main
  `3d4284297f4bb61ebfdb772c11756521d7d5f3a8` (`receipt: bind Emender W100
  bounded acceptance and W101 XSTK2 global contract confirmation`). Isolated
  worktree, one writer; no push/merge.
- **Host / affinity:** AMD EPYC 7713, `nproc=256`; gate run under
  `taskset -c 0-7`; loadavg start `[5.37, 5.99, 6.04]`, end `[5.90, 6.15,
  6.12]`. One observation under recorded host load; not a serving/scale
  benchmark.
- **Not run / not claimed:** no 10 GB/100 GB/Pile build or gate, no A10 index
  build/parity claim, no Emender/Tier-1/Tier-2/container mutation, no
  `xsa/src`/product default/flag/format edit, no push/merge. Tier-2 used only
  as a frozen read-only A3 38-pattern positive control.

## Deliverables and hashes

| Artifact | SHA-256 |
|---|---|
| `docs/token-space-index-global-expansion-w102.md` | `67c51692d3416da1d77cc3db5f6db99f2ebfafa996f03f1823c0cd6a2391835c` |
| `gates/token_space_expand_lab.cpp` (generic expansion/index/query/oracle) | `7946241cf0026ade2a1f66839680266201933fa6bf09ec18f8a343a4ab4bbd34` |
| `gates/token_space_global_w102.py` (gate driver) | `ec6f349044ec664b5dd4b72e0dbe50fc92d632f15bbb4dc21e4860127d62813c` |
| `lean/TokenSpaceExpansion.lean` (core invariant) | `d33ff330a6ea6dca0161a2e705990905fb07b04540843bd5eee300ac94546d3f` |
| `checks.json` | `d972b0cd571a7b731408d82070933f4a49c79faa174205560f05a14f8d0fad3d` |
| `metrics.json` | `a8158e199b1439c2ae11ea93c6c473f59c471f17cb9d5d545cd4242ce7216603` |
| `identity.json` | `ef03cda42275ea9ca64429651c2d78a3ae5d1c630731ad6f9c65ce73453ddef0` |
| `design_confirmation.json` (canonical `confirmation_sha256` `8cbc7956…`) | `08ea34c7cb714f62fbf4b9d1e22045ff454fae32b92575fdff3581bf8e018bf0` |
| `production_seam.json` | `f79cc8d068038c03c3379969d4dc1b9528fe9f99226bdc8d32daee1163b751a8` |
| `guard_baseline.json` (read-only W101 product baseline) | `5622f85f7befc61610080afd112461743846486e9ca05f2ca20ae67b179b5b31` |
| `logs/MANIFEST.sha256` (all command logs; 239 files) | `dc983270b3533800cd0077f9d97e8b31687ef5ded4fdc941a2937cf34982152e` |
| `logs/lean.log` | `27f222f3e0ee39bd1d3c33b1e0962e64033f092260220797f0971b2364421f33` |
| `README.md` | recorded in commit; not self-referential |

No `xsa/` source, product test/gate/binary, accepted W95/W100/W101 receipt
JSON/MD, Tier-1/Tier-2 asset, container, or Emender file was created or
modified. All large scratch/tape data lives under `/tmp/w102-final-work`; only
receipt JSON/logs and source/docs/Lean are committed.

## Answer in one paragraph

The W100 production blocker — generic PFP-to-BWT full owned-offset suffix-order
expansion — is closed in bounded lab form for **both** byte and token integer
alphabets through the same code. One `SymbolTape` (integer vector) +
`DocumentTable` + uniform boundary policy (content range, SEP after every
document including empty documents, **one** global TERM at the complete-corpus
end), parameterized only by word width/range (`byte256`: sigma 256, content
`0..253`, SEP 254, TERM 255, levels 8; `token100280`: sigma 100280, content
`0..100277`, SEP 100278, TERM 100279, levels 17). Generic PFP parse recursion
reaches the trivial `m=1` leaf on every dataset (no leaf suffix sort); generic
`pfp_lift` induces the level-1 phrase-boundary inverse; `expand-order` then
sorts all owned offsets by `(finite representative window, successor phrase
rank, unique position)` in declared lexical symbol slices with global rank
bases/carry and emits the actual full global suffix permutation — the builder
never invokes a direct suffix oracle. The emitted permutation equals the
independent direct suffix-array oracle (W100 committed prefix-doubling radix
oracle) on **all N positions** for `byte_fixture`, `byte_docs`, `token_fixture`,
`token_a3` and the read-only ~100 MB A10 prefix `token_slice` (0 mismatches;
bounded forward-`S` extra checks also exact). One global BWT/wavelet/FM index
(global C table, wavelet with global zeros/ones bases and 512-bit rank-block
carry, global SA samples, global DocumentTable, one global TERM) is built from
the expansion order in 4–5 declared execution rank policies with byte-identical
logical members/debug BWT and identical query answers (and without range
metadata); exact next-token/count/branch/query, full ascending histograms,
status/support/SEP accounting and no-TERM invariants match the direct-scan
oracle, and A3 matches the frozen Tier-2 read-only positive control 38/38. For
token datasets the W102 expansion-derived global index member bytes equal
W100's direct-oracle-order index bytes. At ~100 MB the expansion costs
24.88 s / 354,912 KB RSS (vs direct oracle 18.39 s / 587,412 KB), PFP metadata
all levels is 9,758,001 B, global index core is 64,557,030 B (2.5804 B/sym;
+135 B shared alphabet policy), and query next-token is 0.08 s / 123 MB vs
oracle 2.41 s / 197 MB. Lab static guard has 0 forbidden code hits (no
`2^30`/cap/shard/`shard_dir`/`virtual_base`/per-range TERM/index/aggregation/
codec/alphabet branch; builder calls no direct oracle; query reads no range
directory), `path_unification` and production seam options OPT-W102-A/B/C are
recorded, and `lean/TokenSpaceExpansion.lean` compiles no-sorry with standard
axioms only. No product source/default/flag or XSTK2 product implementation was
made; production XSTK2/guard clean/A3 global gate remain blocked on separate
authorization.

## 1. One SymbolTape abstraction, both alphabets, same code

| Alphabet | sigma | content | SEP | TERM | levels | word bits |
|---|---:|---|---:|---:|---:|---:|
| `byte256` | 256 | `0..253` | 254 | 255 | 8 | 8 |
| `token100280` | 100,280 | `0..100277` | 100,278 | 100,279 | 17 | 17 |

`gates/token_space_expand_lab.cpp` has one `Alphabet`/`Tape`/`DocRow`/wavelet/
index/query/oracle implementation; both alphabets run through it with no branch
or threshold. Shared `tape-schema` validates content range, SEP after every
doc including empty docs, one global TERM at `N-1`, `N = symbols + docs + 1`,
and document counts.

| Dataset | Alphabet | Docs | Symbols | N | Empty | S SHA-256 |
|---|---|---:|---:|---:|---:|---|
| `byte_fixture` | byte256 | 12 | 1,615 | 1,628 | 3 | `(see identity.json)` |
| `byte_docs` | byte256 | 10 | 91,927 | 91,938 | 3 | `(see identity.json)` |
| `token_fixture` | token100280 | 13 | 1,757 | 1,771 | 3 | `d2829817…` (W95 fixture) |
| `token_a3` | token100280 | 2,209 | 833,594 | 835,804 | 0 | `7424bb34…` (accepted A3) |
| `token_slice` | token100280 | 17,036 | 25,001,315 | 25,018,352 | 0 | `fc27409b…` (~100 MB A10 prefix) |

## 2. Generic expansion, exact all-position proof

Builder sequence for `Q = rotate_left(reverse(S), 1)`: `pfp_parse ids` on the
full tape recursively until census `m=1`; seed trivial single-occurrence inverse
`[1]`; `pfp_lift` upward to level-1 inverse; `expand-order` consumes level-1
`parse.u64` + `typemeta` + inverse and emits the full global owned-offset
permutation in declared lexical symbol slices (global rank bases/carry) without
calling the direct suffix oracle. Verification only compares the lifted level-1
inverse to the independent direct inverse of the parse tape (equal on all
datasets).

| Dataset | PFP levels / leaf m | L1 PFP (m/k/owned) | PFP metadata L1 / all (B) | Expansion wall / RSS | Slice widths | Order SHA-256 | Expansion vs direct oracle (all N) |
|---|---:|---|---:|---|---:|---|---|
| `byte_fixture` | 3 / 1 | 65 / 52 / 1,524 | 389 / 734 | <0.01 s / 2 MB | 0,1,32 | `3422e07f…` | exact (0 mismatches) |
| `byte_docs` | 4 / 1 | 2,958 / 2,707 / 86,373 | 22,326 / 23,258 | 0.05 s / 2 MB | 0,1,32 | `229a30d8…` | exact (0) |
| `token_fixture` | 3 / 1 | 70 / 57 / 1,667 | 409 / 754 | <0.01 s / 4 MB | 0,1,16 | `b20f63e9…` | exact (0) |
| `token_a3` | 5 / 1 | 27,013 / 26,000 / 801,052 | 210,194 / 216,013 | 0.35 s / 14 MB | 0,32,4096 | `b5cb0f35…` | exact (0) |
| `token_slice` | 5 / 1 | 808,919 / 788,422 / 24,711,691 | 9,543,220 / 9,758,001 | 24.88 s / 354,912 KB | 0,256,4096 | `407768e8…` | exact (0) |

All lexical slice widths emit the identical permutation; only execution slice
metadata (counts/carry checksum) differs. Comparator statistics on `token_slice`:
410,527,273 comparisons, 2,101,919 equal-window ties resolved by successor
phrase rank, every order strict-increasing and a permutation. Bounded extra
forward-`S` expansion checks on `byte_fixture`, `byte_docs`, `token_fixture`
also equal the direct suffix oracle on all positions.

## 3. One global index and range-size invariance

| Dataset | Range policies (`range_ranks`) | Range counts | Logical members identical | Logical SHA-256 | Debug BWT SHA-256 |
|---|---|---|---|---|---|
| `byte_fixture` | 0, 7, 64, 512 | 1 / 233 / 26 / 4 | yes | `117ac7d4…` | `b445425a…` |
| `byte_docs` | 0, 13, 1024, 4097 | 1 / 7073 / 90 / 23 | yes | `37003d56…` | `fb0b0302…` |
| `token_fixture` | 0, 7, 64, 512 | 1 / 253 / 28 / 4 | yes | `aa73f710…` | `323db051…` |
| `token_a3` | 0, 262144, 65536, 4096, 1000 | 1 / 4 / 13 / 205 / 836 | yes | `0790ffc0…` | `80a6816b…` |
| `token_slice` | 0, 4194304, 1048576, 262144, 4097 | 1 / 6 / 24 / 96 / 6107 | yes | `70c2511c…` | `c19c848a…` |

Logical members: `docs.bin`, `c_table.bin`, `wavelet.bin`, `sa_samples.bin`,
`alphabet.json` (shared policy). Query answers for all four ops identical
across range policies and identical when `range_dir.json` is deleted. BWT
inversion reproduces `S` exactly on every build.

## 4. Exact global query, accounting, A3 frozen Tier-2 positive control

| Dataset | Patterns | next-token/count/branch mismatches | query occurrences | Accounting/no-TERM | Frozen A3 | Index next-token wall/RSS | Oracle wall/RSS |
|---|---:|---|---|---|---|---|---|
| `byte_fixture` | 38 | 0 / 0 / 0 | 38/38 exact | 0 | n/a | <0.01 s / 2 MB | <0.01 s / 2 MB |
| `byte_docs` | 13 | 0 / 0 / 0 | 13/13 exact | 0 | n/a | <0.01 s / 2 MB | 0.01 s / 2 MB |
| `token_fixture` | 33 | 0 / 0 / 0 | 33/33 exact | 0 | n/a | <0.01 s / 2 MB | <0.01 s / 2 MB |
| `token_a3` | 38 | 0 / 0 / 0 | 38/38 exact | 0 | **38/38 exact** | 0.01 s / 6 MB | 0.09 s / 8 MB |
| `token_slice` | 19 | 0 / 0 / 0 | 19/19 exact | 0 | n/a | 0.08 s / 123 MB | 2.41 s / 197 MB |

All records enforce `content_support + sep_count == raw_support ==
sum(histogram)`, ascending histogram keys, status rule, `sep_count ==
histogram[SEP]`, `TERM` never in histogram/branches/occurrences, SEP iff
document end, branch sum+other == support, exact occurrence multisets. Tier-2
was opened read-only for the frozen A3 38-pattern control; no mutation.

## 5. Storage, cost, W100 direct-order/index comparison

`token_slice` (N = 25,018,352, ~100 MB):

- PFP metadata all levels Q: 9,758,001 B (15.115% of global core index; L1
  9,543,220 B); PFP parse L1 0.47 s / 366 MB RSS, lifts 0.08 s.
- Expansion wall / RSS: **24.88 s / 354,912 KB**; order storage 4 B/sym
  (100,073,408 B). Direct suffix oracle: 18.39 s / 587,412 KB.
- Global index core logical bytes: **64,557,030 B** (2.5804 B/sym; docs
  817,760; C 802,264; wavelet 59,809,678; SA samples 3,127,328); shared
  `alphabet.json` 135 B → 64,557,165 B total. Build 7.81 s / 688,636 KB.
- W100 comparison: W100 direct oracle order 18.39 s (W100 recorded 18.94 s);
  W100 index build 7.76 s / 713,860 KB (recorded 8.01–8.16 s / 713 MB);
  `orders_equal = true`; docs/C/wavelet/SA/debug BWT member bytes **equal**
  between W102 expansion-derived and W100 direct-oracle-order indexes for
  `token_fixture`, `token_a3`, `token_slice`; normalized next-token answers
  equal; index logical core bytes equal 64,557,030 B.
- `token_a3`: PFP metadata all levels 216,013 B; expansion 0.35 s / 13,724 KB
  vs direct oracle 0.15 s / 19,864 KB; index core 3,011,196 B (3.6029 B/sym),
  build 0.21 s / 26,012 KB; W100 member bytes equal.
- Byte datasets are bounded prototypes; no production byte cost claim.
- Read-only linear projections from measured slice ratios (NOT builds): A10
  expansion order 9.82 GB, PFP metadata 957.9 MB, global index 6.337 GB; Pile
  expansion order 1.285 TB, PFP metadata 125.29 GB, global index 828.87 GB.

## 6. Production seam, path unification, static guard, Lean

- `production_seam.json` identifies the generic parse/rank/lift seam
  (`xsa/runtime/pfp/parse.cpp`, `xsa/src/build_pfp.rs::rank_tape`,
  `xsa/runtime/pfp/lift.cpp`), the byte full-order seam (`rows.cpp`,
  `range_fragment.cpp`, SXI2 v10), the deprecated token sharded/direct-SA seam
  (`token_build.rs`, `token_sa.rs`, `token_index.rs`), and the W102 generic
  owned-offset expansion seam. Options: **OPT-W102-A** (charter target, broad
  full generalization), **OPT-W102-B** (recommended bounded shared generic
  expansion + global wavelet/FM module, token path replaces direct-SA sharded
  path, byte SXI2 untouched), **OPT-W102-C** (remove `build_pfp` alphabet/
  `n>=16` census threshold with forced-census parity; compatible with B).
- `path_unification` in `metrics.json`/`design_confirmation.json`: one generic
  symbol engine/expansion for both alphabets; only word width/range, boundary
  policy and thin artifact/query adapters vary; no alternate algorithm, codec
  selection, alphabet branch, semantic shard/`2^30` boundary, per-range
  TERM/index, or query aggregation. Lab static guard:
  `forbidden_code_hits_count = 0`, builder calls no direct suffix oracle,
  query reads no range directory/mentions no semantic shard.
- W101 product baseline guard read-only: 191 files, 837 hits
  (i=130/ii=147/iii=560), unregistered=0, forbidden=560 unchanged (no product
  source edit); product integration must show forbidden=0.
- `lean/TokenSpaceExpansion.lean`: rc=0, no `sorry`, standard axioms only
  (`propext`, `Quot.sound`); shared byte/token boundary well-formedness,
  content excludes SEP/TERM, key order and lexical slice separation, expansion
  order → true suffix order under PFP key-soundness, slice concat sorted,
  rank-base/carry telescoping, concrete byte/token key examples via same
  functions.

## 7. Blockers

1. XSTK2 product reader/writer/global query and refusal/removal of the
   deprecated `token_build` direct-SA sharded path are not implemented (W101
   contract; separate product authorization).
2. Expansion prototype is an exact full-window sort (24.88 s / 355 MB at ~100 MB
   Q) with no production radix/prefix/streaming range refinement; wall is
   slower than the direct suffix oracle (18.39 s) with lower RSS.
3. Product guard baseline remains 560 class-iii hits unchanged; no product
   source/default/flag/format edit was made.
4. No A10/10 GB/100 GB/Pile build or gate, no Emender/Tier-1/Tier-2/container
   mutation, no push/merge, no acceptance claim.

## 8. Validation performed

```sh
taskset -c 0-7 python3 gates/token_space_global_w102.py \
  --work-dir /tmp/w102-final-work \
  --out-dir gates/receipts/architecture-b/token-space-index/global-expansion-w102
# -> PASS (lab/prototype evidence only; acceptance NOT claimed), gate_wall_s=278.95
#    byte_fixture/byte_docs/token_fixture/token_a3/token_slice all checks true
cd lean && lake env lean TokenSpaceExpansion.lean
# -> rc=0; standard axioms only; no sorry/new axioms
(cd gates/receipts/architecture-b/token-space-index/global-expansion-w102/logs && \
  sha256sum -c MANIFEST.sha256)
python3 gates/path_unification_guard.py --self-test
python3 gates/path_unification_guard.py --report \
  --extra-register gates/receipts/architecture-b/token-space-index/format-guard-w101/format_rules_register.json \
  --json gates/receipts/architecture-b/token-space-index/global-expansion-w102/guard_baseline.json
python3 gates/path_unification_guard.py --check-confirmation \
  gates/receipts/architecture-b/token-space-index/global-expansion-w102/design_confirmation.json
# -> TOKEN_SPACE_INDEX_CONFIRMATION_VALID
```

Key checks (all true for every dataset): one global TERM; SEP after every doc
including empty; semantic_shards 0; PFP recursion reaches trivial m=1; lifted
L1 inverse equals independent direct inverse; expansion order equals independent
direct suffix oracle on all N positions; lexical slice width invariance;
logical members/debug BWT/query invariance across range policies and without
range metadata; exact global query/accounting/no-TERM/SEP/doc; A3 frozen
Tier-2 38/38; W100 direct-order/order and index member bytes parity; lab static
guard forbidden=0; bound inputs unchanged pre/post.
