# W95 — token-PFP / recursive-PFP census and bounded prototype comparison

- **Lane:** W95 (design/lab prototype only; no product-tree edits, no new
  product flags/gates/alternate builder, no Tier-1/Tier-2/container mutation).
- **Baseline:** SXGC main `0a4563fd80c6534db7a33e5305bb429ea5450786`
  (`docs: dispatch W95 token-PFP/recursive-PFP census`); isolated worktree,
  one writer; no push/merge.
- **Inputs (read-only):** accepted A3 Tier-1 token stream/manifest/documents;
  accepted A10 Tier-1 manifest/token-counts and a bounded read-only prefix of
  its 17-bit token stream used to build a local ~100 MB tokenized slice;
  deterministic synthetic token fixture. Pre/post stat snapshots of all bound
  inputs are unchanged (`identity.json`).
- **Load / affinity:** AMD EPYC 7713 64-core, `nproc=256`, affinity `0-7`,
  `/usr/bin/time -v` per command; loadavg start `[14.35, 91.51, 156.05]`,
  end `[12.54, 82.52, 150.65]` (loaded shared host; timing is one observation
  per command, not a serving/scale benchmark).
- **Not run / not claimed:** no A10 index build, no A10 parity gate, no 100 GB/
  Pile/serving/scale/generation/task/adapter claim; no Emender/Tier-1/Tier-2/
  container write; no production changes.
- **Design context reviewed (read-only):** W77/W77b token-index design, W78A/
  W78B direct token FM prototype/results, W93 unified architecture design, and
  the W58/W59/W60/W61/W86/W87/W94 PFP/recursive/rank/range findings. The
  W58–W94 streaming PFP/rank/range machinery is byte-kernel construction
  infrastructure; W77 option F reserved token-PFP/recursive level sort only as
  an unselected future token scale backend.

## Deliverables and hashes

| Artifact | SHA-256 |
|---|---|
| `gates/receipts/architecture-b/token-pfp-census-w95/identity.json` | `2e9a2f53d39efa11c24ac1b981bd637971bc10e84fc315aeffd488471583b952` |
| `gates/receipts/architecture-b/token-pfp-census-w95/metrics.json` | `60afee598c624d9d5d65bb0e4859411b636c48891dcc50109558dd473cc55206` |
| `gates/receipts/architecture-b/token-pfp-census-w95/checks.json` | `e4e9be9c4218111789dced8be279048b2eec7c20420b205889dbadb4e0bf021d` |
| `gates/receipts/architecture-b/token-pfp-census-w95/logs/{build,driver,fixture,a3,slice,lean}.log` | `53e1db8f…`, `21b72676…`, `bc4a154d…`, `76aafd77…`, `5add3644…`, `c80d006a…` |
| `gates/token_pfp_census.py` (lab driver) | `e0325211db66037a3102710e793cd9ec570c4ddb424588fac4067648c86e991e` |
| `gates/token_pfp_lab.cpp` (lab parser) | `1fa9a71c066d919653bbba07c4d1f6db8511922798484b823c8ff738aa765584` |
| `gates/token_pfp_order_verify.cpp` (lab verifier) | `3ab330bd8c6c9de29fae964b6062a529eab55f8a2a71bfa2131242aaded0bb1c` |
| `lean/TokenPfpOrder.lean` (core invariant) | `2427bd707027b8778115cf3282f3bafd2495cb4f6c4e3d94aefb47d26d2de464` |
| `gates/receipts/architecture-b/token-pfp-census-w95/README.md` | recorded in commit; not self-referential |

No `xsa/` source, product test, product gate, build artifact, Tier-1/Tier-2
asset, container, or Emender file was created or modified in W95.

## Answer in one paragraph

**Yes, generic symbol-PFP and recursive PFP are exactly definable over token-ID
tapes** (whole-ID 8-token FNV-1a mod-31 trigger, overlapping phrases,
deterministic lexical token-phrase IDs, exact-phrase tie by successor parse
rank, recursive phrase-ID parse/lift). Two exact variants were proved/verified:
full-tape SEP-as-symbol PFP (matching existing `pfp_parse ids`) and a strict
doc-local no-cross-doc phrase variant. Exact order verification passed with
`rep_order_bad=0` on all A3 (835,804) and slice (25,018,352) positions, and
recursive lift reproduced direct parse-ranks exactly. **However, token-PFP is
not useful as a replacement for direct token BWT/FM in Architecture B v1:
NO-GO.** Token phrase dictionaries are near-unique (owned offsets are 98.77% of
N at level 1 and 99.93–100% at levels 2–3); recursive levels condense length
~31× per level but do not condense owned dictionary work, so the inherited
`owned + m < n` lift criterion rejects recursion at every level on both A3 and
the 100 MB slice. PFP reduces the suffix sort tape (N → ~N/31), but final
`XSTK1` core storage is unchanged (`2.383 B/sym`: A3 2,834,128 B, A10
5,880,252,293 B, Pile ~769 GB projection), and build-time PFP
parse/typemeta/lift/row overhead (metadata ≈16% of final core at A10/Pile
projection) is added before the same wavelet/container work. The W93
recommendation — shared framework + two narrow order kernels (byte PFP vs
direct token SA/BWT/FM) — remains the right architecture; a single generic
PFP/range/χ engine over bytes and tokens is technically definable but not
justified by this census.

---

## 1. Exact generic symbol-PFP rules over token-ID tapes

### 1.1 Tape / alphabet / no-cross-doc policy

For a document-disjoint shard `s` (m15 ordinal document order):

- content tokens: `0..100277` (EOS `100257` and PAD `100277` are ordinary
  content tokens, never stripped);
- after **every** document including empty documents: `SEP = 100278`;
- at shard end: one virtual `TERM = 100279`;
- numeric order `0 < 1 < ... < 100277 < SEP(100278) < TERM(100279)`;
- `S_s = doc_0_content ++ [SEP] ++ ... ++ doc_{d-1}_content ++ [SEP] ++ [TERM]`,
  `N_s = tokens_s + docs_s + 1`.

Because SEP is a distinct symbol between every document and TERM appears only
at shard end, no content-only query pattern can cross a document boundary; the
next symbol after a pattern ending at document content end is SEP, and TERM
never follows a content pattern. This is the W77 §3.2 policy unchanged.
`XSTK1` v1 core has no token-χ and no new container member in W95.

### 1.2 Trigger (prefix-free token-word predicate)

- Fixed window `W = 8` whole token IDs (numeric IDs, not bytes of an encoding).
- `h_0 = 1469598103934665603` (FNV-1a offset basis); for `j = 0..7`:
  `h_{j+1} = (h_j XOR S[p+j]) * 1099511628211 mod 2^64`;
  trigger at `p` iff `h_8 mod 31 == 0`.
- Trigger positions: `1 <= p <= N-W` with the predicate true; position `0` is
  the implicit first phrase start (even if the predicate would fire at 0).
- **Prefix-free trigger:** every trigger pattern is a token word of length `W`;
  a fixed-length set has no proper prefix relation between distinct patterns.
  Lean invariant `fixed_width_trigger_prefix_free` is in
  `lean/TokenPfpOrder.lean` (compiled with `lake env lean TokenPfpOrder.lean`).

### 1.3 Phrase occurrences (overlapping, owned strides)

Let `p_0 = 0`, `p_1 < ... < p_{m-1}` be all trigger positions, and `p_m = N`.

- **Full-tape variant (standard generic symbol-PFP over `S_s`, matching
  `pfp_parse ids`):**
  - occurrence `i < m-1`: start `p_i`, owned stride `L_i = p_{i+1} - p_i`,
    representative `W_i = S[p_i .. p_{i+1}+W-1]` (length `L_i + W`, includes
    the W-token overlap with the next phrase), `terminal = false`;
  - occurrence `m-1`: start `p_{m-1}`, stride `N - p_{m-1}`, representative
    `S[p_{m-1} .. N-1]`, `terminal = true`.
  - Owned offsets of occurrence `i` are `[p_i, p_{i+1})`; strides sum to `N`.
  - SEP/TERM are ordinary tape symbols for trigger/phrase dictionaries; phrases
    may contain SEP (and TERM only in the terminal phrase). Content-only query
    patterns still cannot cross SEP, so query no-cross-doc is exact. Measured
    SEP-containing phrase occurrences: A3 `2,807` of `26,627`; slice `21,057`
    of `807,590`.
- **Doc-local variant (strict no-cross-doc phrase variant):**
  - per document content `[d_s, d_e)` (`d_e` is the SEP position): starts at
    `d_s` and triggers `p ∈ (d_s, d_e-W]` using content-only windows; non-final
    phrases overlap W symbols; the doc-final phrase starts at the last trigger
    and ends at `d_e` inclusive, so its representative ends with SEP and
    contains no content from the next document; TERM is its own terminal
    phrase `[TERM]`;
  - no trigger window or phrase contains content from two documents;
  - measured `sep_occ == docs` exactly on A3 (`2,209` occurrences, `2,159`
    distinct types) and slice (`17,036` occurrences, `16,962` distinct types).
  - This variant still has exact prefix-free/order behavior (below) and is a
    sensitivity option if phrase-level document containment is ever required.

### 1.4 Lexical token-phrase order and equal-phrase tie by successor rank

- Distinct phrase representatives are ordered lexicographically by their finite
  token-ID sequence with **shorter-is-smaller on proper prefixes**; exact
  equality of content is broken by the terminal flag (`false < true`), exactly
  as the existing `Tails::word` comparator in `pfp_parse`.
- Dense lexical IDs `0..k-1` are assigned in this order; equal phrase
  occurrences (same content and flag) share one ID.
- Parse tape `P1[i] = lexical ID of phrase occurrence i`.
- To order suffixes at phrase starts: compare phrase representatives; if equal,
  compare the successor parse rank (rank of the `P1` suffix at occurrence
  `i+1`; `END` rank `0` for the terminal occurrence). Equal phrase
  representatives end with the same W-symbol trigger window (or the same
  SEP/TERM boundary); the shared window prefix cancels in token order, so the
  successor parse rank decides the continuation exactly.
- Recursive PFP applies the same rules to `P1` as a symbol tape (whole phrase
  IDs, unique terminal phrase ID), then `P2`, etc.; `pfp_lift` induces lower
  parse ranks from upper ranks.

### 1.5 Token LCP / order exactness claim and verification

For owned offset `j` of occurrence `i`, representative `R(i,j) = W_i[j..]`.
The PFP owned-offset key is
`(R(i,j) lex shorter-is-smaller, successor parse rank on exact equality)`.

The shared-prefix cancellation identity and exact tie rule are formalized in
`lean/TokenPfpOrder.lean` (`key_order_cancel`, `token_pfp_order_key`) together
with the fixed-width trigger prefix-freeness lemma. Subject to fixed-width
prefix-free triggers and a unique shard TERM (which prevents a terminal phrase
from being a prefix of a non-terminal phrase), the PFP key order over all owned
offsets equals direct token suffix order; LCP is in token units.

**Empirical exact checks performed** (`checks.json`):

- **Fixture (13 docs, 1,757 tokens, N=1,771, SHA-256
  `d2829817ae4c31f9fb0f4b631da4b4903a19616d169c0b561edbaf5c6febdfc2`), both
  variants:** deterministic synthetic docs include empty and adjacent-empty
  docs, EOS/PAD ordinary content, duplicate docs, repeated trigger word,
  trigger at final content window, short docs `< W`, exact-`W` doc, and a
  1,536-token pseudo-random doc. Python reference model and compiled
  `token_pfp_lab` agree exactly on parse tape, typemeta and `rep_len`; phrase
  prefix-free; `starts_order_equal_direct=true`; `owned_order_equal_direct=true`
  over all positions; recursive fixture levels exact (full L2 78→2, L3 2→1;
  doclocal L2 84→5, L3 5→1); detailed stats in `metrics.json`.
- **A3:** N=835,804, docs=2,209, content tokens=833,594; `S.u32` SHA
  `7424bb34830a3cfe5b20ccc41692ebe9927d0b69b5f5da5d50c01e40b07abd54` matches
  the W78B A3 shard sequence hash. Full and doclocal order verification over
  all 835,804 positions reports `rep_order_bad=0`; max/mean adjacent token LCP
  `1291` / `21.2265`; recursive lift equality true; `pfp_parse` and lab full
  outputs byte-identical; doclocal prefix-free and `sep_occ=2209=docs`.
- **~100 MB local tokenized slice:** N=25,018,352, docs=17,036, content
  tokens=25,001,315, local `S.u32` 100,073,408 B, SHA
  `fc27409b52ce643c3360abf6aca0c559581200acc0aa8a6a71beae0f7fb1f263`; built
  read-only from the first 17,036 m15 docs of accepted A10 Tier-1 stream
  (manifest `15cf7a5c…`, counts `5c8c4f4b…`, stream accepted SHA
  `81c17b4a…`, 53,127,799 prefix bytes read). Full and doclocal order
  verification over all 25,018,352 positions reports `rep_order_bad=0`;
  max/mean adjacent token LCP `7423` / `8.15979`; recursive lift equality true;
  `pfp_parse` and lab full outputs byte-identical; doclocal prefix-free and
  `sep_occ=17,036=docs`.

---

## 2. Bounded census/prototype metrics

The prototype runs existing current-source generic tools (`pfp_parse ids`,
`pfp_lift`, `stream_rank`, compiled into `/tmp/w95-token-pfp-census-final/bin`)
plus lab-only `gates/token_pfp_lab.cpp` and
`gates/token_pfp_order_verify.cpp`. Full-tape level-1 outputs from `pfp_parse`
and `token_pfp_lab full` are byte-identical on A3 and slice. All numbers below
are one observation under recorded load/affinity; see `metrics.json` and
`logs/`.

### 2.1 Fixture (13 docs, 1,757 tokens, N=1,771)

| Variant | L1 m | L1 k | L1 owned | L1 metadata B | L2 m/k | L3 m/k | Order exact |
|---|---:|---:|---:|---:|---:|---:|---|
| full | 78 | 63 | 1,658 | 435 | 2 / 2 | 1 / 1 | true |
| doclocal | 84 | 66 | 1,637 | 450 | 5 / 5 | 1 / 1 | true |

### 2.2 A3 full-tape census (authoritative full-tape token-PFP)

| Level (tape sorted) | n symbols | occurrences m | dictionary types k | owned offsets | n/m expansion | types/m | owned/n | parse+typemeta+census bytes |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| L1 (token tape → P1) | 835,804 | 26,627 | 25,511 | 802,680 | 31.389 | 0.9581 | 0.9604 | 206,488 |
| L2 (P1 → P2) | 26,627 | 904 | 888 | 26,611 | 29.455 | 0.9823 | 0.9994 | 5,528 |
| L3 (P2 → P3) | 904 | 26 | 26 | 904 | 34.769 | 1.0000 | 1.0000 | 272 |
| L4 (P3 → P4) | 26 | 1 | 1 | 26 | 26.000 | 1.0000 | 1.0000 | 171 |

A3 doclocal sensitivity: L1 m=28,157, k=26,991, owned=800,966 (0.9583 N),
metadata=218,428 B; L2 m=882, k=882, owned=28,157, metadata=5,460 B; L3 m=22,
k=22, owned=882, metadata=256 B; L4 m=1, k=1, metadata=171 B. Total all-level
metadata: full 212,459 B; doclocal 224,315 B.

Measured A3 build components (slice-independent, 8 affinity CPUs): full L1
`pfp_parse` wall 0.01 s, user 0.04 s, RSS 12,288 KiB, scratch peak 1,491,216 B;
doclocal lab wall 0.02 s, RSS 6,144 KiB; direct token suffix-rank reference
`stream_rank inverse` wall 0.02 s, user 0.14 s, RSS 23,276 KiB. For comparison
W78A mode (b) direct token FM A3 baseline is 2,834,128 B core, 0.339 s build,
48,532 KiB peak RSS. Recursive lift chain over L3 leaf (26 symbols) reproduced
direct P1 ranks exactly (`lifted_l1_inverse_equals_direct=true`).

### 2.3 ~100 MB local tokenized slice census (full-tape)

| Level (tape sorted) | n symbols | occurrences m | dictionary types k | owned offsets | n/m expansion | types/m | owned/n | metadata bytes |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| L1 (token tape → P1) | 25,018,352 | 807,590 | 788,216 | 24,711,249 | 30.979 | 0.9760 | 0.9877 | 9,536,256 |
| L2 (P1 → P2) | 807,590 | 26,157 | 26,104 | 807,055 | 30.875 | 0.9980 | 0.9993 | 209,106 |
| L3 (P2 → P3) | 26,157 | 803 | 803 | 26,157 | 32.574 | 1.0000 | 1.0000 | 4,986 |
| L4 (P3 → P4) | 803 | 25 | 25 | 803 | 32.120 | 1.0000 | 1.0000 | 268 |
| L5 (P4 → P5) | 25 | 1 | 1 | 25 | 25.000 | 1.0000 | 1.0000 | 171 |

Slice doclocal sensitivity: L1 m=819,683, k=799,969, owned=24,707,564
(0.9876 N), metadata=9,678,652 B; L2 m=26,401, k=26,373, owned=819,186,
metadata=211,208 B; L3 m=836, k=836, owned=26,401, metadata=5,184 B; L4 m=28,
k=28, owned=836, metadata=280 B; L5 m=2, k=2, owned=28, metadata=174 B. Total
all-level metadata: full 9,750,787 B; doclocal 9,895,498 B. Slice full L1
metadata is 9.54 MB = 0.381 B/symbol; all levels = 9.75 MB = 0.390 B/symbol.

Measured slice build components (8 affinity CPUs, one observation): full L1
`pfp_parse` wall 0.48 s, user 0.81 s, sys 0.44 s, RSS 363,820 KiB, scratch peak
45,225,144 B; doclocal lab wall 0.95 s, user 0.76 s, sys 0.19 s, RSS 146,756
KiB; direct token suffix-rank reference `stream_rank inverse` wall 0.97 s, user
4.90 s, sys 1.03 s, RSS 860,148 KiB, output inverse 100,073,472 B. Recursive
lift chain over L4 leaf (25 symbols) reproduced direct P1 ranks exactly; full
and doclocal order verification both `rep_order_bad=0`.

Slice direct token FM core projection (2.383 B/sym + C table 802,248 B + docs
16*17,036): **60,693,556 B**. This is final index storage; token-PFP build
metadata is additional temporary work and does not replace this wavelet/SA/
container payload.

### 2.4 Recursive lift criterion and deepest sort input

The inherited byte-PFP `build_pfp` lift decision is
`use_lift = m >= 2 && 2*m <= n && (!kernel_fits || owned + m < n) && lift_bytes <= free`,
where for ranking `P_i` the census is that of parsing `P_i` (the next level).

On both A3 and slice, `2*m <= n` is true at every level (length condenses ~31×),
but `owned + m < n` is **false at every level** (`lift_criterion_slice` in
`metrics.json`):

| Slice transition | tape n | next m | next owned | owned+m<n | 2m<=n |
|---|---:|---:|---:|---|---|
| rank P1 from P2 | 807,590 | 26,157 | 807,055 | false (833,212 > 807,590) | true |
| rank P2 from P3 | 26,157 | 803 | 26,157 | false (26,960 > 26,157) | true |
| rank P3 from P4 | 803 | 25 | 803 | false (828 > 803) | true |
| rank P4 from P5 | 25 | 1 | 25 | false (26 > 25) | true |

A3 shows the same: rank P1 from P2 has n=26,627, m=904, owned=26,611, so
`owned+m=27,515 > n`. Consequently the current builder criterion would **not
descend** at A3 or slice (and at A10/Pile per-shard cap `2^30` it would not
either; see §2.5); only an unconditional recursion would use the smaller leaf
(25 symbols on slice; 26 on A3). The leaf sort input reduction is real, but it
is offset by per-level dictionary/lift/owned work where owned≈n (owned ratios
0.9877 → 0.9993 → 1.0000).

### 2.5 A10 / Pile projections (read-only, NOT AUTHORIZED)

Using slice level-1 per-symbol ratios (real A10 tokens; A3 ratios are similar
but smaller metadata because its phrase-width classes are 2-byte) and W77
accepted direct token FM baselines:

| Quantity | A3 measured | Slice measured | A10 projection | Pile projection |
|---|---:|---:|---:|---:|
| N symbols | 835,804 | 25,018,352 | 2,455,979,821 | 321,220,253,779 |
| docs | 2,209 | 17,036 | 1,606,585 | ~218.8 M (from slice docs/N) |
| shards | 1 | 1 | 3 | 300 (cap `2^30`) |
| L1 occurrences m | 26,627 | 807,590 | ~79.28 M | ~10.37 B |
| L1 types k | 25,511 | 788,216 | ~77.38 M | ~10.12 B |
| L1 owned offsets | 802,680 | 24,711,249 | ~2.426 B | ~317.28 B |
| L1 metadata bytes | 206,488 | 9,536,256 | ~936.1 MB | ~122.44 GB |
| all-level metadata bytes | 212,459 | 9,750,787 | ~957.2 MB | ~125.19 GB |
| direct token FM core bytes | 2,834,128 (W78A) | ~60.69 MB proj. | 5,880,252,293 (W77) | ~769 GB (W77) |

Projection notes:

- **Final storage is unchanged by token-PFP.** `XSTK1` v1 core remains
  wavelet+SA-samples+C+docs (2.383 B/sym): A10 5,880,252,293 B, Pile ~769 GB.
  All-level PFP metadata is ~16.3% of final core at both A10 (957 MB/5.88 GB)
  and Pile (125.2 GB/769 GB), and is build-time scratch/dictionary, not a
  container member.
- **Per-shard cap `2^30` is the decisive scale fact.** A10 and Pile shards are
  capped at `2^30` symbols (~1.0737 B), so P1 length is only ~34.56 M per
  shard; the direct P1 `stream_rank` array bound (~40*n + fixed) is ~1.38 GB,
  far below the accepted 32 GiB/shard envelope. The next-level census gives
  owned+m ≈35.8 M > n≈34.7 M, so recursive lift is not selected. There is no
  per-shard memory cliff at A10/Pile that token-PFP would rescue.
- **Build cost:** per-symbol slice ratios project full L1 `pfp_parse` scratch
  peak ~1.94 GB/shard and RSS ~15.9 GB/shard at Pile (`1.07 B` symbols/shard;
  A10 average shard ~12.2 GB RSS projected), with doclocal lab parse lower RSS.
  These are parse-only costs; a full token-PFP construction backend would still
  need recursive lift/row expansion plus the same BWT/wavelet/SA-sample/container
  work and exact payload parity checks. No A10/Pile build or parity gate was run;
  all A10/Pile numbers are projections from the bounded slice and W77 baselines.
- **Recursion verdict:** deeper levels reduce the leaf sort tape
  (~34.7 M → ~1.1 M → ~36 k → ~1 k symbols per Pile shard) but every level has
  owned≈n (99.93–100%), so the pull-up/lift work does not shrink; recursive
  levels beyond level 1 do **not** pay under the current census/criterion, and
  are not justified by this evidence even if an operator chose unconditional
  descent.

---

## 3. Unified-codebase implications and recommendation

### 3.1 One generic symbol PFP/range/χ engine vs W93 shared framework + two kernels

| Aspect | (A) Generic symbol PFP/range/χ over bytes+tokens | (B) W93 shared framework + two kernels (recommended) |
|---|---|---|
| Technical feasibility | Trigger and `pfp_parse`/`pfp_lift` are already templated on numeric symbols (`ids` mode works on token IDs; exact rules above verified). | Byte PFP kernel unchanged; token kernel is direct SA-IS/BWT/wavelet/FM; shared framework owns tape/docs/SEP-TERM/planning/scratch/journal/publish/hash/refusal/workers/query schema. |
| Order math | Requires token-specific prefix-free/SEP/TERM proof, lexical token dictionary, token-owned offsets and token-row expansion; byte and token orders are not the same object. | Order math stays explicitly different and isolated; W93 D1 avoids a single engine with two sequence/transition branches. |
| Query hist/status/SEP | **PFP parse/dictionary alone cannot answer exact next-symbol histograms/status.** A token-order BWT/wavelet/FM (or equivalent) is still required; query semantics (content-only patterns, SEP support/hist, no TERM, aggregate FORCED/FORK/OFF_CORPUS) unchanged. | Direct token FM already answers exact hist/status/SEP at `O(d·log σ)` rank steps independent of byte width/support; frozen Tier-2/W78A parity proven. |
| Container | No new member needed if PFP is only a construction backend; `XSTK1` v1 wavelet/SA/C/docs payload unchanged; byte `SXI2 v10` untouched. If token-χ ever required, separate v2/gate. | Distinct `XSTK1 v1`; no SXI2 change; optional derived per-tokenizer artifact as designed. |
| Storage/benefit | Reduces suffix sort tape ~31× but adds ~0.38 B/sym L1 build metadata, near-unique dictionary owned≈n; no final storage reduction measured/projected. | Direct core projection is compact and predictable; no new build metadata or generic-engine complexity. |
| Risk/effort | High/multi-lane: token boundary/SEP handling, dictionary/owned parity, exact frozen payload parity, scratch/disk, cross-byte pin risk for one engine; no measured A3/slice win. | Moderate, already-planned staged migration P1–P5; exact pins preserved; token-first passive extraction. |

### 3.2 Exact query/container compatibility if token-PFP were ever used

- The PFP layer is **construction-only**; query outputs remain
  `sxgc-arch-b-token-view-next-token-schema-v1` exact histograms/support/status
  with SEP counts and never TERM. Any implementation must reproduce frozen
  Tier-2 XSTW1/XSTS1 payloads and W78A parity byte-for-byte on A3 and exact
  query parity on A10 before any consideration.
- No new container member, no `SXI2` change, no new product flag or alternate
  builder is required or proposed. Token-χ v1 omission remains unchanged; a
  generic byte+token χ engine would require a separately authorized v2/gate.

### 3.3 Go/no-go criterion and recommendation

**Recommendation: NO-GO for token-PFP/recursive-PFP as the Architecture B v1 /
A10 / Pile construction or index engine. Keep W93 D1 (shared framework + byte
PFP kernel + direct token SA/BWT/FM kernel).**

Explicit revisit criterion (not currently met):

1. A future authorized scale path would need to exceed the `2^30` per-shard
   symbol cap or impose a per-shard memory budget that direct token SA-IS
   cannot satisfy; and
2. A full token-PFP pipeline (dictionary naming + recursive parse/lift + row
   expansion + wavelet/container) must demonstrate measured wall/RSS/storage
   parity or improvement against direct token FM with exact A3/A10/scale parity
   and no metadata/correctness regression; and
3. Recursive levels beyond level 1 should be selected only when a token census
   shows `owned + m < n` (or a re-derived cost model demonstrably beats direct
   P1 ranking). Our census shows owned≈n at every level, so they do not pay at
   A10/Pile today.

If revisited, full-tape SEP-as-symbol PFP is the simpler default (matches
existing `pfp_parse ids`; fewer phrases/types than doclocal on A3/slice); the
doc-local variant is the fallback only if phrase-level no-cross-doc
containment is explicitly required. Either choice remains inside the token
kernel, not a single byte+token PFP/range/χ engine.

---

## 4. Open questions for operator/parent

1. **No-go confirmation:** Confirm NO-GO for token-PFP in Architecture B v1 /
   A10 / Pile and confirm W93 D1 shared framework + two kernels remains the
   direction; any request for a generic byte+token PFP/range/χ engine needs an
   explicit scope decision because W95 finds no measured benefit.
2. **Future memory cliff:** If an authorized future scale path ever exceeds
   `2^30` symbols/shard or tightens per-shard memory below direct token SA-IS
   needs, should a token-PFP construction backend be prototyped inside the
   token kernel (with exact parity gates), or is direct token SA-IS plus
   external token-suffix sorting preferred?
3. **Full-tape vs doc-local phrase policy (if ever used):** Should a future
   token-PFP backend use full-tape SEP-as-symbol PFP (matches existing
   `pfp_parse ids`, fewer phrases) or require the strict doc-local
   no-cross-doc phrase variant (higher phrase/metadata counts)? W95 recommends
   full-tape if ever; both are exact.
4. **Recursive criterion:** If token-PFP is ever prototyped, should recursive
   descent use the inherited byte `owned + m < n` criterion or a token-derived
   lift/scratch cost model? W95 census rejects recursion under the inherited
   criterion at every level; no operator decision is needed unless a future
   lane wants unconditional descent.
5. **Token-χ v1 omission:** Unchanged from W77/W93: no token-χ in v1 core; any
   χ/generic-engine expansion requires separate v2 design and gate.

---

## 5. Deliverables, validation, and reproduction

Receipt directory `gates/receipts/architecture-b/token-pfp-census-w95/`:

- `README.md` — this report.
- `identity.json` — baseline/worktree, host loadavg/affinity, compiled tool and
  source hashes, bound input hashes, pre/post stat snapshots, fixture metadata.
- `metrics.json` — full fixture/A3/slice census, order/lift checks, measured
  components, recursive census criteria, A10/Pile projections.
- `checks.json` — pass/fail check matrix for bound inputs unchanged, fixture
  both variants, A3 and slice exactness/lift/prefix/no-cross checks.
- `logs/` — build, driver, fixture, A3, slice and Lean compile raw logs.

Lab-only code added outside the product tree:

- `gates/token_pfp_census.py` — deterministic driver (builds fixture, read-only
  A3/slice tapes, runs tools, verifies exact order/lift, writes receipts).
- `gates/token_pfp_lab.cpp` — standalone full/doclocal token-PFP census parser
  (not a product stage or gate).
- `gates/token_pfp_order_verify.cpp` — standalone all-position order/LCP
  verifier against direct token suffix ranks.
- `lean/TokenPfpOrder.lean` — core Lean invariants (token/SEP/TERM boundary,
  shared-prefix cancellation, exact-phrase successor tie, fixed-width trigger
  prefix-freeness), compiled with `lake env lean TokenPfpOrder.lean`; no
  `sorryAx`; only standard Lean core axioms (`propext`, `Classical.choice`,
  `Quot.sound`) appear on the Nat/List prefix-free lemma.

Commands used (final receipt run):

```sh
python3 gates/token_pfp_census.py \
  --work-dir /tmp/w95-token-pfp-census-final \
  --out gates/receipts/architecture-b/token-pfp-census-w95 \
  --workers 8 --cpus 0-7
cd lean && lake env lean TokenPfpOrder.lean
```

Validation results:

- `checks.json` all true: six bound inputs unchanged pre/post; fixture full and
  doclocal exact (lab vs Python, prefix-free, starts/owned order, recursive
  levels); A3 and slice full/doclocal `rep_order_bad=0`, recursive lift equal
  direct, lab/full byte-identical, doclocal no-cross phrase checks; no A10/Pile
  run and no product/Tier-1/Tier-2/container mutation.
- `logs/` preserves raw commands/results; `metrics.json` carries all tables and
  projections.
- Git status during work: new lab/receipt files only; no `xsa/` source edit, no
  new product flags/gates/alternate builder; no push/merge.

## Resulting acceptance shape

Implemented the W95 lab/design census: exact generic token-PFP rules (full-tape
and doclocal variants), fixture/A3/100MB-slice exact order and recursive lift
verification, bounded census tables and A10/Pile projection analysis,
unified-codebase assessment, go/no-go recommendation (NO-GO for token-PFP v1;
keep W93 direct token FM), open questions, receipt JSON/logs and core Lean
invariants. Out of scope and intentionally absent: product-tree edits, A10/
100GB/Pile run or claim, Tier-1/Tier-2/container mutation, new flags/gates/
alternate builder, push/merge.
