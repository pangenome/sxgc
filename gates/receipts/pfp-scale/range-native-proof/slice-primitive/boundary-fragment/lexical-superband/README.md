# W28: first prefix lexical superband vertical slice (exact, private gated prototype)

Base: main `a5b60d4f` (W27). Isolated worktree only; no push/merge. No
Emender/Tier-2/Architecture-B edits. Default build/runtime path, public
`xsa build` surface, default geometry, pins, journal v4, chi-only writer,
tail-v2 and the accepted artifacts are unchanged. The prototype is behind a
private compile+runtime gate:

```
compile: -DPFP_LEXICAL_SUPERBAND   (private lab only; not a product stage)
runtime: PFP_LEXICAL_SUPERBAND=1   (lab refuses otherwise with exit 75)
```

No product build script, `xsa` command or default consumer includes
`xsa/runtime/rolling/lexical_superband.hpp`.

## 1. Contract: contiguous complete-finite-key prefix superband

A lexical superband is a contiguous complete-finite-key interval
`[key_lo,key_hi)`, closed under equal complete finite keys.  A descriptor
**shape** is one owned `(type_id, off)` of a vocab entry; its complete finite
key is the suffix of the vocab payload at `off` (owned width plus 8-byte
overlap, or finite to the type end for the unique terminal type), its row
weight is `freq[type_id]`, and its occurrence/head-rank group is the known
contiguous global rank interval `head..after_head` from the frequency prefix
sum.  Types may be partial (different offsets of one type may be selected),
but the whole head-rank group of every touched type is included.

The first vertical slice uses the prefix `[key_lo = empty, key_hi = 0a)`:
all descriptor shapes whose complete finite key is lexicographically below
`0a` (on these fixtures: first key byte `01` or `09`).  `key_hi` is a complete
key bound, not a type bound; selection uses the sequential vocab/phrases.ref
width/frequency scan and requires no occurrences, inverse, View, Route or
postings.

### Manifest fields (exact contract)

`manifest.json` records:

* `magic = XSBANDM1`, `version = 1`, `contract`, `key_lo_hex = ""`,
  `key_hi_hex = "0a"`;
* `row_base = 0`, `run_base = 0` (prefix starts at global row/run 0);
* `rows = descriptor_rows + 1` (row 0 is the explicit END-predecessor
  sentinel `{p=n, h=0, b=end_predecessor}`, the only `prev_defaults`);
* `descriptor_count`, `descriptor_rows` (selected shapes and sum of `freq`);
* `type_count`, `type_lo/type_hi` (min/max selected vocab IDs) and
  `rank_lo/rank_hi/rank_count` (min/max/count of global occurrence ranks in
  selected head groups) — **descriptive only** under the approved contract B;
* `shape_census`: per-first-byte census of all shapes
  `{radix, descriptors, rows}`; its sums equal `total_descriptors` and `n`,
  and the sum below `key_hi` equals the selected descriptor/row counts
  (checked by the gate);
* `boundary`: `left = empty`, `closure_ok = true`, `equal_split = false`,
  `last_included_key_*` (len 9 in 100 MB), `first_excluded_key_*` (len 44),
  strict `last_included_key < first_excluded_key`, their descriptor
  coordinates, `excluded_descriptors/excluded_rows`, `rows_after`;
* `prev_defaults`: `incoming_key_hex = ""`, `incoming_rank = 0`, `row0_*`,
  `end_boundary = fresh` (prefix default; exact continued-run boundary
  detection/stitching is remaining multi-superband wiring).

Equal complete finite keys can never straddle a strict key bound: the selector
is a total-order predicate `key < key_hi`; the gate verifies the strict
boundary and closure (`mismatches=0`).

## 2. Local navigation `SuperbandView`

`xsa/runtime/rolling/lexical_superband.hpp` implements the `rawview::View`
surface used by Route/Plan/Emit over the sparse global rank set needed by the
slice (no global View scratch, no dense global position/ordinal columns):

* selected occurrence ranks are the full head groups of touched types;
* the local rank map is the union of selected ranks, their previous global
  rank (for head-boundary/`previous_lcp` comparisons), their successors, and
  each successor's previous rank (the outside-successor map: rank -> ordinal,
  position, successor, type, predecessor/at_offset/before_successor data);
* ordinal/position/type/successor metadata is resolved by sequential
  `parse.u64`/`inverse`/`phrases.ref` passes and stored only for mapped
  ranks; no global View column or Route posting exists;
* local `previous_lcp`/PLCP and a local RMQ index selected ranks inside one
  contiguous global head group; cross-group and outside-successor LCE uses an
  exact raw-text LCE fallback; `at_offset`, `before_successor`,
  `end_predecessor`, `word`, `after_head`, `lce`, `previous_lcp` are exact.

On 100 MB, `view-oracle` compared every method against the existing global
`rawview::View` for **all 27,589 selected local ranks**, all 31,187 mapped
outside ranks, and 55,667 LCE pair checks: `mismatches=0`.  On 1 GB the same
exhaustive check covered 281,716 selected + 285,929 outside ranks and 538,280
LCE pairs: `mismatches=0`.  Raw LCE fallback was used 96,250 times (2,058,608
bytes) on 100 MB and 920,011 times (115,661,984 bytes) on 1 GB; local RMQ
answered 2,669 / 54,145 LCE queries.

## 3. Local Route/Emit and global reference oracle

The existing `Route`/`Planner`/`Emit` code was templated over the View type
with default aliases keeping the default product types unchanged.  Under the
private gate a second alias (`BasicRoute<SuperbandView>`,
`EmitT<LocalRoute,SuperbandView>`) runs the same Route root census/encode and
Emit ordering/expansion on the selected descriptor set:

* `Route::offsets` filters each selected head's offsets by the same complete
  key bound; `v.stats.owned` is the selected descriptor count and
  `Route.row_total` is the selected descriptor rows (default `row_total=n`
  keeps all prior checks/behavior exact);
* no global View/Route/postings are constructed in the local process (the
  gate asserts no `PFP_VIEW_PHASES` and compares local vs global working
  bytes); the local route carries only selected postings;
* the prefix row 0 sentinel is emitted once, then one fit Route band/Emit job
  in exact key order (selected keys are a contiguous prefix).  The gated
  paged/parallel build (`-DPFP_PAGED_ROUTE_DIRECTORY
  -DPFP_PARALLEL_ROUTE_REFINE`, env `PFP_PAGED_ROUTE_DIRECTORY=1
  PFP_PARALLEL_ROUTE_REFINE=1`) produced byte-identical rows and exercises
  `PFP_ROUTE_DIRECTORY phase=publish`, `PFP_ROUTE_CONSTRUCTION` and
  `PFP_ROUTE_PARALLEL`.

The oracle is the **full global View/Route(146 bands, target 1M)/Emit** on the
same 100 MB columns, emitting the first `rows` rows.  Local rows are
byte-identical to the global oracle prefix: 12-byte `Row` bytes (position,
adjacent LCP, predecessor/head code/tag), plus independently recorded position,
LCP, head-byte, predecessor and run-sequence hashes.

## 4. Production fragments, chi, context, and working-set evidence

The gate feeds the identical local and global-oracle row streams (in memory,
no row file) into the production W27-built `xsa_finish` and `xsa
stream-context`:

* `xsa_finish --from-rows ... --end-boundary fresh` (private
  `XSA_PFP_FRAGMENT_WRITER=1`, stride 6) writes the seven-member group
  container `m1,m4,m7,m10,m11,m12,m13`; local and global member/container
  bytes are identical;
* chi-only `--chi-fragment` writes the uncompressed witness fragment and the
  compressed-chunk (`PFP_COMPRESSED_CHI_CHUNKS=1`) witness chunk file; local
  and global bytes/counts are identical, and the raw u64 witness multiset is
  identical (15,729 entries / 145,033 entries);
* `xsa stream-context RAW MAP` with `XSA_CTX_ROWS=0:rows
  XSA_CTX_TAIL=xsa-range-tail-v2 XSA_M20_LOOKUPS=direct` writes the same
  `XSAFRGT2` tail-v2 partial for local and global; direct lookup produced no
  sideband file;
* no `rows.*`, `sideband.*`, `*.transport` or `*.runs` exists under the work
  tree (`forbidden_spools=[]`).

### Measured results

| Fixture | rows | descriptors | selected types | selected ranks | view oracle | local metadata | global View scratch | local postings | global postings |
|---|---:|---:|---:|---:|---|---:|---:|---:|---:|
| 100 MB (`a5b60d4f`) | 85,781 | 78,718 | 24,920 | 27,589 | 0 mismatches | 8,898,736 B | 58,258,522 B | 119,128 B | 115,542,224 B |
| 1 GB | 952,166 | 787,010 | 227,571 | 281,716 | 0 mismatches | 85,701,320 B | 647,599,548 B | 1,178,080 B | 1,519,235,248 B |

Local metadata ratios are 0.153 / 0.132 of global View scratch; local postings
ratios are 0.00103 / 0.00078 of global postings.  Local pages scratch is
499,488 B / 5,004,080 B (global 765,144 B / 7,641,408 B), local arena
3,778,464 B / 37,776,480 B (global capped oracle arena 96,000,000 B).

Wall observations (not a matched speedup claim: the global oracle expands its
first full band to supply the prefix): 100 MB local view/route/prepare/expand
0.961/0.033/0.00003/0.101 s, total 1.095 s; global oracle engine 4.168 s +
expand 1.229 s = 5.397 s (1,051,186 rows expanded to emit 85,781).  1 GB
(workers=16) local view/route/prepare/expand 11.501/0.261/0.00004/1.983 s,
total 13.745 s; global oracle engine 74.816 s + expand 1.261 s = 76.077 s
(1,885 bands, 952,189 expanded rows).  Paged/parallel local rows are identical
(100 MB 1.109 s; 1 GB 14.120 s).

100 MB artifact hashes (all local == global):

```
rows12 sha256              fe8f55f102f91e15d176307b18ff60ee3c473f6a80528f27f7ce6a3692fd2546
rows12 bytes               1,029,372 (85,781 rows, 21,202 runs)
position_sha256            39041a333b862c255a6fa3378e381137c69d3c9c83c41b3c1bcd1d7b95e310bc
lcp_sha256                 00b635ee1dd1b6b84752fe4859b071c85e903ae03a6ee03a80dc6ca9efce90b0
head_sha256                a74967af5ca1a9d7d10bad2211104faff00085b6f525d9089ac825603c72c498
predecessor_sha256         c8786451675d65384463b7f44b8c0fb6928df529ccab82602e893676dda4c3b6
run_sequence_sha256        9fdcf801f9ba2b4dd7c8e8dc2ed112f16b0df10a31033a860e4fe9b66e015e3c
group container (55,040 B) e1365ca52918023b7436b71e10eed42efe87548d9d6443b6f267ec00b120a711
  m1 32,176 B / 21,202 runs  e7556923192fadacfbb59f0b0e42a632297af9c8bceafea2f694bd7056941966
  m4 12 B (0da643…)  m7 256 B (37b01d…)  m10 0 B (e3b0c4…)
  m11 2,672 B / 332        26adc22b5c2a778edc3f2f2bb796fb4867677abf070ac968bd6f50a2dc0374cb
  m12 240 B / 21            f6e265798dfa438db64b89863a4761a722cbe459e4a384114ff03e603843b4e3
  m13 19,336 B / 567         a8439b4d7fa27a949962b0bb161367a695d17703c71a112c7318fc8c3edc12e2
carry 16,552 B             a2036302f45069294317b8fd8af412a090e00b3290f328e9f2474b5ac9ca390f
chi raw fragment 125,832 B a30dd29969eda40b4c1eea9e1deaa150ac43e477bd7e90682345ec064d417684
chi sorted multiset sha    377e0150a03b26cb7a0ee7456aac6faed1b24dad29a76607f8734708e04a8368
compressed chunks 28,857 B eb9888859c32f4d5cf46346bd32d12c9fb686e280fad811a278ac4d4b6e998a3
tail-v2 12,304 B           0831a4482d3979414caf2a48e4c3a7af64339102c4b8ce908c75186e9f1cafb1
```

1 GB artifact hashes (local == global):

```
rows12 sha256              e4bd9c7257c1be54d3d9b366a8bb8f2d6a2f63cddff3174a2cb78c04bf3e8465
rows12 bytes               11,425,992 (952,166 rows, 197,848 runs)
group container 454,136 B  dc7cc81a010cd5b9ef222e13bca2b66d20ab2994a7235a7531e893d6ee9ddfc6
chi raw 1,160,264 B        145,033 entries
compressed chunks 266,567 B
tail-v2 114,536 B           631b3d2f94124c4408b75f3599350696371b7fb51002d7c2b44d3ae167b470cc
carry 16,552 B              3d2cfb7e2365171f5279f9eb38459deb9bce716b4ad9604bba527ec0265e9189
```

Fixtures: 100 MB raw SHA-256
`3c965f581b46ba72abfd7fee7a0ce2efac5a61cd4dc5725e9253dcebcccc2383`,
columns `/tmp/range-summary-100m/columns`; 1 GB raw SHA-256
`c382daa53d0e66fdc921c32d356961b7e8189ceee0a435bb3b66e06b203ebb61`,
columns `/tmp/rowadm-parallel-16/columns`.

## 5. Reproduce and private gate

```
# compile private lab (not in the product bundle)
g++ -O2 -std=c++20 -fopenmp -pthread -DPFP_LEXICAL_SUPERBAND \
  -I xsa/runtime xsa/tests/lexical_superband_lab.cpp -o /tmp/lexical_superband_lab

# 100 MB full gate (records evidence)
python3 xsa/tests/lexical_superband_gate.py --compile \
  --xsa <w27-gated-xsa> --xsa-finish <matching-tool-cache/xsa_finish> \
  --raw /tmp/raw100 --map <map> --columns /tmp/range-summary-100m/columns \
  --work /tmp/sb-gate --evidence <this-dir>
```

`lexical_superband_gate.py` also checks runtime-gate refusal (exit 75), the
manifest shape census/boundary closure, no forbidden spools, and byte equality
of local vs global rows, group members, carry, chi/chunks and tail-v2.
`xsa_finish`/`xsa stream-context` are the production W27 stages; the binary
used for these receipts was the W27 gated `xsa` (`/tmp/w27-target-opt/release/xsa`)
and its verified tool-cache `xsa_finish` (bundle hash `24745033…`).
100 MB was run with workers=4; 1 GB with workers=16 and grant 4 GiB (the global
oracle Route floor at 1 GB is 1.42 GiB, above the 1 GiB default).

## 6. Lean invariant

`lean/LexicalSuperband.lean` (registered in `lean/lakefile.lean`) contains
core-Lean-only prefix-boundary invariants (equal-key closure under a strict
bound, strict last-included/first-excluded ordering from transitivity, row
and descriptor partition identities).  No Mathlib, no `sorry`, no new axioms;
`lake build LexicalSuperband` passes.

## 7. Remaining gaps / explicit wiring

1. **Multi-superband assembly.** This slice is the prefix `[empty, 0a)` with
   `row_base=0`, `run_base=0`, empty left carry and `end_boundary=fresh`.
   Concatenating more lexical superbands requires the middle-superband carry
   (left `GroupCarry`/open-run/sample state at `row_base/run_base`) and
   boundary m1 block stitching when a key boundary lands inside a run/block,
   plus exact continued-run `end_boundary` detection.  These are not
   implemented here; the gate uses the prefix default.
2. **Shape↔radix directory for repeated superbands.** The prefix selector
   scans vocab/refs once per slice and its per-first-byte `shape_census` is
   manifest-only.  Scaling to many superbands should build/publish one compact
   shape↔radix directory or streaming radix dispatch instead of rescanning
   vocab per superband and rebuilding per-slice rank maps; touched type head
   rank groups are currently shared only conceptually (each process rebuilds
   its local map).
3. **Sparse rank metadata caching.** `SuperbandView` stores only mapped ranks
   and ranks/positions are resolved by sequential `parse/inverse/refs` passes
   per slice.  The local Route `Pages` virtual universe still covers the
   global rank base pages (`m` pages; 500 KB pages at 100 MB, 5 MB at 1 GB),
   so a multi-superband design should cache/publish shared head-rank groups
   and avoid one global-rank page universe per slice.
4. **Local Route refinement/lookahead.** The prefix fits in one band
   (78,718 / 787,010 selected descriptors), so local refinement, lookahead and
   multi-band Emit were not exercised; the gated paged/parallel Route path was
   exercised and matched.
5. **Default/product activation.** No default activation, no `xsa` command or
   product build gate is added, no journal v4/chi-only/tail-v2/pin change, and
   no 100 GB/Pile or matched full-build speed claim is made.
