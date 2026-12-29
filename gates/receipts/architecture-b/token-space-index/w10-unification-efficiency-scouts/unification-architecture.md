# Code Context — read-only design scout: one generic symbol machine

Repo: `/home/erikg/sxgc`, main `61eaaaa7` (read-only; no edits/builds/large runs/asset mutation).

Task: assess collapsing byte/token divergence into ONE generic machine while preserving exact byte/token pins and the 512 GiB / 1 TB bounded-memory direction.

## Files Retrieved

1. `MACHINE_LAW.md` (lines 1-69) — sequential-access law; page-touch cost and byte-identity gate.
2. `TAPE_VISION.md` (lines 1-123) — target machine: parse/name, integer tape P, PFP prefix-free expansion, stream final order, no stored bytes, NO-CROSS document context.
3. `docs/token-space-index-charter.md` (lines 0-315) — governing operator law: one `SymbolTape` integer vector + `DocumentTable`, one generic symbol-PFP/recursive/lift/lexical-range/χ engine; only word width/range and thin declared boundary/artifact adapters vary; `2^30` semantic shards rejected; XSTK2 global format; W99 direct-token-SA exception withdrawn.
4. `docs/one-day-roadmap.md` (lines 129-133, 208-240) — current state: token path uses generic `SymbolTape` after W104; byte `xsa build` still SXI2/range-native; OPT-W102-A deferred; 370 raw guard hits under W104 narrow exception; W9/W118/W131 history.
5. `docs/symbol-tape-path-unification.md` (lines 1-300, 301-600) — W99 exception register and generic-engine design (historical audit; recommendation superseded by charter).
6. `docs/build-pfp.md` (lines 1-164; esp. 111-141) — byte data path (`pfp_parse` → rank/lift → `pfp_rows` → range fragments → SXI2 v10), 9-bit byte digit encoding, current limits.
7. `docs/range-fragment.md` (lines 1-381; esp. 1-60, 220-260, 331-345) — range-native unconditional byte route; geometry; exact χ boundary/fusion blocker; 100 MB pin `ee8d83b1…`, 1 GB pin `5aa10bac…`.
8. `docs/resource-policy.md` (lines 1-242; esp. 30, 58-59, 165-166, 209-230) — operator resource policy: no fixed caps; cgroup/statvfs fit; S3-LAYERFLAT 1 TB ledger 4,292,079,883,206 B; S3 resident 176,815,404,359 B (~164.67 GiB); wall warning.
9. `docs/bounded-100gb-xstk2-design-w123.md` (lines 1-180) — bounded 100 GB design and current-engine projections; one SymbolTape path; stage ledgers.
10. `docs/token-space-index-global-expansion-w102.md` (lines 1-160) — W102 lab: one generic expansion for `byte256` and `token100280`; byte fixture uses SEP/TERM-inserted synthetic tape; 100 MB expansion cost 24.88 s / 355 MB.
11. `gates/receipts/architecture-b/token-space-index/global-expansion-w102/production_seam.json` — OPT-W102-A/B/C; OPT-A deferred, OPT-B+C recommended.
12. `gates/receipts/pfp-scale/one-day-combined-100g-w118/README.md` (lines 1-155) — byte 100 GB result: 6,144 s, pin `312958d1…`, 69,146,841,904 B, max RSS 454,034,976 KiB (~433.0 GiB), range_fragment RSS peak 454,210,212 KiB, prep child 293,547,628 KiB.
13. `gates/receipts/architecture-b/token-space-index/100gb-build-w131/README.md` (lines 5-11) and `build_record.json` (lines 11, 92, 111-137) — old token path: 15,743.366 s (4h22m), tree RSS 134.15 GiB, scratch 265,728,492,708 B; tokenizer 3,022,245.63 ms; expansion 5,233,632.71 ms; expansion_total 11,713,682.32 ms; S4 wavelet 380,781.48 ms; S4 LF 5,107,618.88 ms; pack 142,890.42 ms.
14. `gates/receipts/architecture-b/token-space-index/100gb-build-w9-layerflat/README.md` (lines 11-33), `identity.json` (lines 48-72), `build_metrics.json` — current S3-LAYERFLAT 100 GB: 45,679.416 s (12h41m), logical exact `12928f05…`, tree RSS 136,076,380 KiB, cgroup memory.peak 450,293,854,208 B < 512 GiB, scratch allocated 443,865,329,664 B, refault_file 98,241,634, pgmajfault 1,566,311, 6,096 files.
15. `gates/receipts/architecture-b/token-space-index/w104_guard_baseline_exception_approval.json` and `w104_guard_effective_rerun.json` — narrow W104 exception: raw class-iii 370 preserved, 370/370 exact baseline matches, new W104 modules class-iii 0, effective_forbidden 0; not a blanket waiver and not a byte-path cleanup.
16. `xsa/src/build_pfp.rs` (lines 319-410 geometry; 1527-1720 `rank_tape`; 4027-4180 scratch/journal setup; 4380-4620 emit and range-fragment invocation).
17. `xsa/src/symbol_expansion.rs` (lines 1-115 module + `Alphabet` + `SymbolTape`; 115-210 `from_symbols`; 752-884 `run_pfp_chain`; 8010-8290 `expand_streaming`; 8488-8735 `finish_global_index` / `build_generic_global_index`; 3316-3420 S3-LAYERFLAT constants/resident; 3822-3840 `layer_nbuckets`; 4317-4380 S3-LAYERFLAT design; 5408-5450 `flat_route_bucket`).
18. `xsa/src/token_build.rs` (lines 1-35 module doc; 1390-1445 S1 tokenization; 1588-1608 generic expansion call; 1608-1800 manifest/pack).
19. `xsa/src/range_fragment.rs` (lines 1-110 format/config/layout; 877-1200 coordinator; 454-560 session/journal) — Rust coordinator for byte range-native fragments.
20. `xsa/runtime/pfp/parse.cpp` (lines 380-460 vocab gather; 456-515 templated byte/ids parse; 830-856 CLI) — generic templated `pfp_parse<uint8_t>` vs `pfp_parse<U>` `ids` mode; byte END unused-byte check line 511; ids header XSCIDS01 line 474-475.
21. `xsa/runtime/pfp/range_fragment.cpp` (lines 118-196, 394-398, 4257-4275, 5410, 6435-6481, 8150-8170, 9201, 9725) — byte-hardwired 256-symbol SXI2 m1/m11/m12/m13/χ/m20 machinery.
22. `xsa/runtime/pfp/rows.cpp` (lines 1-30, 264-268, 1480-1545, 1904-1936) — byte row producer `(position, adjacent LCP, predecessor)` and 9-byte byte-prefix sideband/carry; 256-column run state.
23. `xsa/src/bounded.rs` (lines 315-460 `charge_stage_ledger`; 1272-1295 S3-LAYERFLAT flat-phase ledger comment; 52 S1 credit; 46 POSITION_LEAF_MAX).
24. `xsa/src/main.rs` (lines 452-470, 551-565) — dispatch: `build` raw vs internal range-native, `range-finish`, `stream-finish`, `token-build`.
25. `fineemit`/`bit6` touchpoints cited indirectly through `range_fragment.cpp`/`rows.cpp`: byte row format and `finiteemit64.hpp`; not read whole.

## Key Code

### 1. Generic symbol core already exists (token path only today)

`xsa/src/symbol_expansion.rs:57-86`:
```rust
pub struct Alphabet {
    pub name: &'static str,
    pub sigma: u32,
    pub content_max: u32,
    pub sep_id: u32,
    pub term_id: u32,
    pub levels: u32,
    pub word_bits: u32,
}
pub const TOKEN_ALPHABET: Alphabet = Alphabet {
    name: "token100280", sigma: 100_280, content_max: 100_277,
    sep_id: 100_278, term_id: 100_279, levels: 17, word_bits: 17,
};
pub const BYTE_ALPHABET: Alphabet = Alphabet {
    name: "byte256", sigma: 256, content_max: 253,
    sep_id: 254, term_id: 255, levels: 8, word_bits: 8,
};
```

`SymbolTape` (`symbol_expansion.rs:98-115`) has `alphabet`, in-memory `symbols` or disk `q_column`/`spool`, `doc_count`, `token_count`, `symbol_count`, `separator_count`, `global_terminator_count`.
`SymbolTape::from_symbols` (`symbol_expansion.rs:115-210`) enforces the **token-style** boundary policy:
- tape must end with one `TERM` (`:131-134`);
- each `SEP` ends a document row, including empty docs (`:137-150`);
- `TERM` must follow final `SEP` (`:151-160`);
- all other symbols `<= content_max` (`:161-165`);
- `n == token_count + doc_count + 1` (`:188-190`).

This is **not** canonical byte SXI2 v10 semantics: see §Findings.

Generic pipeline entry points:
- `run_pfp_chain` (`symbol_expansion.rs:752-884`): writes/uses `Q.ids`, runs `pfp_parse ids` at P1 and recursively until census `m == 1` (`:800-849`), seeds inverse at trivial leaf (`:850-851`), runs `pfp_lift` upward (`:852-880`). No `stream_rank` leaf sort is invoked in this path.
- `expand_streaming` / `expand_streaming_impl_with_opts` (`symbol_expansion.rs:8010-8287`): opens PFP L1 `parse.u64`, `typemeta`, `inverse`; materializes `succ`; builds `OccIndex`; retires PFP L1 files (`:8149-8162`); opens `QSource` over packed `Q`; then calls `flat_expand_and_emit` (`:8240-8250`), which writes BWT packed tape (`bwt0.pak`) and `XGSA2` SA samples (`:8204-8228`). It validates one TERM and `SEP == doc_count` in BWT (`:8253-8265`).
- `finish_global_index` (`symbol_expansion.rs:8517-8640`): builds C table, calls `build_wavelet_streaming` (`:8576-8580`), decodes/verifies BWT (`:8589-8598`), emits global execution-range metadata only when `exec_range_ranks > 0` (`:8600-8622`). `build_generic_global_index` (`:8687-8734`) chains `run_pfp_chain_with_profile` → `expand_streaming_with_profile` → `finish_global_index_with_profile`.
- `token_build.rs:1588-1608`: the product token path calls `build_generic_global_index(&tape, &scratch.dir, a.threads, a.exec_range_ranks)` and then writes XSTK2 (`xstk2.rs`).

### 2. Byte path is a separate ordering+fragment pipeline

`build_pfp.rs::rank_tape` (`build_pfp.rs:1538-1720`) is the byte-side orchestration of the same C++ PFP tools:
- uses `pfp_parse ids` for recursive levels (`:1599-1603`);
- census decision is now **forced data-driven** (comment `:1591-1594`; `use_lift` at `:1638` is `m >= 2 && 2*m <= n && (!kernel_fits || owned + m < n) && lift_bytes <= free`), so EX-F3 alphabet threshold is already removed in code (historical guard still reports 370 raw hits);
- at leaf it calls `stream_rank inverse` (`:1705-1718`), unlike token path which seeds trivial inverse at `m=1`.
- byte L1 parse is `pfp_parse` byte mode (`parse.cpp:456-515`), which requires an unused byte value for END (`parse.cpp:511`), unlike `pfp_parse ids` mode (`parse.cpp:469-475`).

Byte emitter chain (`build_pfp.rs:4542-4601`): passes `--range-native-internal COLS --range-native-work ... --range-native-fragments` to `range_fragment` helper, with geometry groups/workers/lanes/target/grant (`build_pfp.rs:364-409`, `:4546-4560`). `range_fragment.rs` is the Rust coordinator/journal; `runtime/pfp/range_fragment.cpp` computes fragments and final SXI2 members.

### 3. Byte-specific assumptions in the range-native/fragment stack

Hard byte-256 and SXI2-layout dependencies:
- `range_fragment.cpp:118` `u64 code_runs[256]`; `:133-139` m13 staging directory `count[256]`, static_assert `3*256*8`; `:150-155` `std::array<...,256>` m13 and `end_*` arrays; `:189-195`, `:289-295` loops `c < 256`.
- `range_fragment.cpp:394-398` `direct_m1_member_header(const std::array<u64,256>& freq)`; `:466,825` `freq[256]`; `:881-889,949,1358` `occ[256]`, `cum[256]`, samples; `:1600-1602` `dir_run[256]`, `code_runs[256]`; `:2041,2063,3725,3978,4038` `out.begin(7,7,256)`, flags `256 | 512`.
- `range_fragment.cpp:4196-4275` comment and `uint32_t table[256]`, `hist[256]`: exact χ depends on incoming **256-column** carry state and ordered run sequence.
- `range_fragment.cpp:5410`, `:6435-6481`, `:8150-8170` 256-column run/carry arrays; `:9201` marker pool formula `256 x 22,104,849 bits`.
- `rows.cpp` row record/carry is byte-oriented: 9-byte sideband carry (`rows.cpp:264-268`), `uint8_t carry[9]`, `prev_byte`, `cur.code` (`rows.cpp:300-304`, `:699-705`, `:1904-1936`).
- Digit encoding is explicitly byte-specific in docs: `docs/build-pfp.md:137` — "A digit is END (0) or a byte (1..256); nine bits suffice at every corpus size. Seven such digits fit one `u64`."
- SXI2 format itself `m1 + m5 + m11/m12/m13 + m15 + m20` is canonical and immutable (`docs/token-space-index-charter.md:226-231`; `docs/build-pfp.md:113-119`; `xsa/src/main.rs:1-14`).

### 4. Byte range/lexical partition concept is not the same as generic S3 lexical partitions

`range_fragment.cpp`/`docs/range-fragment.md:1-60,220-260`:
- range executor splits ordered row stream into contiguous lexical ranges, runs one long-lived helper session, computes per-range `frag.G` (m1/m11/m12/m13), `chi`, `tail`, carry files, then `range-fold` + streaming `assemble-native`.
- ranges may cut inside runs and off the m1 1024-run grid (`docs/range-fragment.md:216-219`); exact χ is the fusion blocker because `SweepImpl` witness depends on 256-column carry state (`docs/range-fragment.md:331-340`).
- generic `symbol_expansion.rs` S3-LAYERFLAT partitions by **dense parent phrase id** (`S3_FLAT_PART_BITS=12`, `symbol_expansion.rs:3344-3365`, `:4317-4348`) and routes by `(low parent id, bucket)` with global rank bases; this is lexical partition over PFP IDs, not SXI2 suffix-row ranges. It currently emits only BWT and SA samples (`symbol_expansion.rs:8204-8265`), no LCP/χ/m20/m1/m11/m12/m13.

### 5. S3-LAYERFLAT geometry/ledger

`symbol_expansion.rs:3316-3420`:
- `S3_FLAT_PART_BITS = 12` (`P = 4096` logical partitions), `S3_FLAT_CHUNK_PAYLOAD = 64 KiB`, `S3_FLAT_REC_BYTES = 32`, `S3_FLAT_PART_MAX_REC = 32_000_000`, `S3_FLAT_SINGLE_PARENT_REC = 262_144`, `S3_FLAT_MAX_LAYERS = 640`.
- `layer_nbuckets` (`symbol_expansion.rs:3822-3834`) uses radix-256 digit stages: stage 0 `1 + ((sigma-1)>>8 + 1)` buckets, later stages `1 + 256`, Eof `256`; `flat_route_bucket` (`:5408-5439`) takes `s >> 8` at stage 0 and `s & 0xff` at stage 1, Eof by successor byte. This generic radix is **not** byte-SXI2's 9-bit digit encoding but is alphabet-width aware up to 16 bits (works for 100,280).
- `bounded.rs:337` comment: S3-LAYERFLAT retires PFP L1 columns before flat phase; `bounded.rs:1272` comment: flat phase `Q + 10N route + 3.25N leaf spool + samples/bitmap/docs`. `docs/resource-policy.md:58-59` 1 TB S3 ledger `4,292,079,883,206 B`; `:165-166` S3 resident `~164.67 GiB`; `:209-213` table.
- `S3_FLAT` parallel blocks/route sweep added in commits `400d63c8` and `1b5f27fd` (git log); W7/W8 receipts (`gates/receipts/architecture-b/token-space-index/1tb-wave6-integration`, `.../1tb-wave7-integration`, `.../1tb-wave8-integration`) and `docs/resource-policy.md:220-230`: 100 MB expansion cut from ~100-121 s to ~31.215 s expansion / ~39.472 s wall (W6/W7-A), 100 MB direct token wall states.

## Architecture

### Current two-pipeline reality (main `61eaaaa7`)

```
BYTE xsa build:
  raw bytes + m15/XSEP/XPM1 docs map + unused END byte
    -> pfp_parse bytes (L1) [parse.cpp:456-515, END unused check :511]
    -> recursive pfp_parse ids / stream_rank leaf / pfp_lift [build_pfp.rs:1538-1720]
    -> pfp_rows (position, adjacent LCP, predecessor) [rows.cpp:1-30, docs/build-pfp.md:113-119]
    -> range_fragment helper (range-native boundary fragments; 256-col m1/m11/m12/m13/χ/m20) [build_pfp.rs:4542-4601; range_fragment.cpp]
    -> streaming SXI2 v10 assembler + qlite query [sxi2.rs/qlite.rs]
  PIN: 100MB ee8d83b1…, 1GB 5aa10bac…, 10GB 5f133df3…, 100GB 312958d1…

TOKEN xsa token-build:
  raw + docs map + tokenizer (sidecar or builtin) [token_build.rs:1390-1445]
    -> S1 tokenize -> packed SymbolTape S + docs spool + reverse Q.ids [token_build.rs:773-860]
    -> run_pfp_chain: pfp_parse ids recursion to m=1 + seeded inverse + pfp_lift [symbol_expansion.rs:752-884]
    -> S3-LAYERFLAT owned-offset prefix-radix expansion -> BWT + SA samples [symbol_expansion.rs:8010-8287,4317-4380]
    -> S4 streaming wavelet + C + decode/verify [symbol_expansion.rs:8517-8640]
    -> S5 XSTK2 v2 pack/publish [token_build.rs:1800+; xstk2.rs]
    -> token_view wavelet/FM query
  PIN: A3 69fb6de6…, A10 9b8e8748…, 100MB token 39bf09c4…, 100GB logical 12928f05…
```

### What is truly shared vs duplicated

| Layer | Shared today? | Evidence / notes |
|---|---|---|
| PFP parse/lift algorithm | **Mostly shared** | `parse.cpp` templated `parse<uint8_t>` vs `parse<U>` ids (`parse.cpp:456-515`); `pfp_lift` consumes generic columns; `stream_rank` generic. But orchestration duplicated: `build_pfp.rs::rank_tape` vs `symbol_expansion.rs::run_pfp_chain`; byte L1 parse byte-mode, token always ids-mode; byte can use `stream_rank` leaf, token seeds trivial inverse. |
| `SymbolTape`/`Alphabet`/boundary contract | **Token only in product** | `symbol_expansion.rs:57-210`; byte path uses raw byte stream + m15 docs map, no SEP insertion into text (`docs/build-pfp.md:113-119`; `docs/range-fragment.md:226-240`; `TAPE_VISION.md:105-112`). |
| Suffix-order engine | **Duplicated** | Byte: `pfp_rows` + range-fragment prefix radix / boundary fragments (`range_fragment.cpp`; `docs/range-fragment.md:1-60`). Token: `S3-LAYERFLAT` owned-offset expansion (`symbol_expansion.rs:4317-4380,7950-8287`). Both are PFP-owned-offset orderings, separate code. |
| S3/S4 wavelet + FM | **Token only** | `build_wavelet_streaming` (`symbol_expansion.rs:2464-2905`), S4 finish (`:8517-8640`). Byte artifact uses run-length m1/m11/m12/m13/χ/m20, not wavelet/FM. |
| BWT/LCP/χ/m20/m1 emission | **Byte only** | Byte: m1 runs + m11/m12/m13 samples + m5 χ + m15 + m20 (`docs/build-pfp.md:113-119`; `range_fragment.cpp` 256-col arrays). Token: BWT packed tape + SA samples + C + wavelet (`symbol_expansion.rs:8204-8290,8517-8640`). No shared ordered-record emitter. |
| Docs/boundary policy | **Divergent implementations** | Token: `SymbolTape::from_symbols` requires SEP symbol after every doc + once TERM (`symbol_expansion.rs:115-210`). Byte: m15/XSEP/XPM1 document starts clamp context; no SEP in raw text, one virtual END from unused byte (`parse.cpp:511`; `TAPE_VISION.md:105-112`; `docs/build-pfp.md:113-119`). |
| Query engine | **Two adapters** | Byte `qlite.rs` over SXI2; token `token_view.rs`/`xstk2.rs` wavelet/FM. Schema/accounting semantics can be shared, rank primitive differs (`docs/symbol-tape-path-unification.md` §4.3; charter §2). |
| Resource ledger / geometry | **Duplicated** | Token `bounded.rs` (`charge_stage_ledger`, S0 fit; `bounded.rs:315-460`; `docs/resource-policy.md`). Byte `build_pfp.rs` `range_fragment_geometry` + grants (`build_pfp.rs:319-410`, `:4546-4560`) and no cgroup/S0 ledger mirror. |
| Guards / journals / refusal registries | **Duplicated** | Token `token_build` journal/refusals + W104 guard; byte `build_pfp` journal + range-fragment journal (`docs/range-fragment.md:121-180`). |

## Findings

### 1. Can byte range-native boundary-fragment/lexical-range executor be generalized over `SymbolTape`?

**The range/lexical-partition *concept* generalizes. The current byte `range_fragment.cpp`/`rows.cpp` implementation does not generalize without becoming a generic ordered-record + per-alphabet artifact engine.**

What transfers:
- Contiguous lexical execution ranges with global bases/carry and range-size invariance are already implemented generically in the token S3-LAYERFLAT dense-id partitions (`symbol_expansion.rs:4317-4348,5408-5458,7950-8287`) and XSTK2 execution-range directory (`symbol_expansion.rs:8517-8640`). Byte range-native's 512-range scheduling, retained single-sort, parallel lane pool, carry/stitch, and streaming assembly are engineering patterns that can be reused.
- The PFP parse/lift/census recursion is already alphabet-generic (`parse.cpp:456-515`; `build_pfp.rs:1591-1641`; `symbol_expansion.rs:752-884`).

What blocks literal generalization:
1. **256-symbol SXI2 artifact layout is hardwired throughout `range_fragment.cpp`.** `code_runs[256]`, `m13[256]`, `occ/cum[256]`, `freq[256]`, `m1` header `2336` bytes and `out.begin(7,7,256)` are format structures, not alphabet parameters (`range_fragment.cpp:118,133-139,150-155,189-195,394-398,466,825,881-889,949,1358,1600-1602,2041,2063,3725,3978,4038,4257-4275`). Changing `256` to `sigma` is not a parameterization: SXI2 m1/m5/m11/m12/m13/m20 byte layouts are canonical and immutable (`docs/token-space-index-charter.md:226-231`).
2. **Byte row/sideband format carries 9-byte byte prefixes.** `rows.cpp:264-268`, `:300-304`, `:699-705`, `:1480-1545` (`uint8_t carry[9]`, 9-byte prefix, byte codes); `docs/build-pfp.md:137` encodes END(0)+byte(1..256) into 9 bits, 7 digits/u64. Token symbols need 17-bit/generic-width digits or a different radix representation; generic S3 uses 8-bit radix digits (`symbol_expansion.rs:3822-3834,5408-5439`), not the 9-bit SXI2 key.
3. **Exact χ/m5 depends on byte-specific 256-column sweep state.** `range_fragment.cpp:4196-4275` and `docs/range-fragment.md:331-340` state exact χ witness depends on incoming 256-column carry state and ordered per-run sequence; this is not a generic per-symbol histogram without redesign/proof. A generic symbol χ over 100,280 columns would be enormous and XSTK2 v1/v2 omits token χ (`docs/symbol-tape-path-unification.md` §4.3 EX-A15; charter).
4. **Byte ordering is over raw text with virtual END, not SEP-inserted symbol tape.** `TAPE_VISION.md:105-112` (NO-CROSS: XSEP supplies doc starts/clamps context; does not insert parse anchors/terminators), `docs/build-pfp.md:113-119`, `parse.cpp:511` (unused byte used for END). In contrast, `SymbolTape::from_symbols` (`symbol_expansion.rs:115-210`) requires SEP after every document and one TERM; `BYTE_ALPHABET` reserves content `0..253`, SEP 254, TERM 255 (`:77-85`). **This is a critical caveat**: W102's `byte_fixture`/`byte_docs` tests use that synthetic SEP-inserted `byte256` boundary policy (`docs/token-space-index-global-expansion-w102.md:40-49,63-65`), not canonical SXI2 v10 byte suffix order. W102 therefore proves generic *algorithm* exactness for byte-range alphabets, **not** that generic expansion reproduces canonical SXI2 byte ordering.
5. **Byte m20 context and predecessor/LCP are byte-text derived.** `rows.cpp` produces `(position, adjacent LCP, predecessor)` against raw bytes; the `m20` context trie is byte text context (`docs/build-pfp.md:113-119`; `docs/range-fragment.md:226-240`). Generic S3 expansion currently emits BWT/SA only; it computes no adjacent LCP, predecessor, run structure, or document-context trie.
6. **Byte path's 100 GB RSS is already ~433 GiB** (`W118 README:147-152`): max RSS 454,034,976 KiB (~433 GiB), range_fragment peak 454,210,212 KiB, prep child 293,547,628 KiB. The 512 GiB / 1 TB bounded-memory direction is therefore not satisfied by the byte path as-is at 1 TB; raw mappings/columns/page-cache accounting need a separate bounded audit. This must be accounted for in any unification plan, not just token S3.

**Bottom line:** For *canonical SXI2 v10 byte bytes*, the *ordering* over raw bytes with virtual END/no inserted SEP is a different boundary policy from current `SymbolTape`. It can be added as `BoundaryPolicy::ByteVirtualEnd` plus a generic `DocumentTable` (document starts/lengths; SEP/TERM only query semantics) and a generic ordered-record emitter. But the byte `range_fragment.cpp`/`rows.cpp` code should become a **thin SXI2 artifact adapter**, not the generic ordering core. Until that boundary-policy and ordered-emitter work is done/proven, byte remains a separately instantiated byte PFP/range-native path; that is a **declared adapter/operator decision**, not silently "same machine".

### 2. Can S3-LAYERFLAT absorb range-native parallelism/lexical ranges and recover W131/W118-level speed?

**It has already absorbed lexical-partition parallelism, but the measured 100 GB gap is real and is a bounded-memory vs wall trade, not a missing parallel switch.**

Evidence:
- S3-LAYERFLAT partitions dense parent IDs into `P=4096` logical partitions, processes dense-id partition blocks in parallel and runs a parallel route-sweep (`symbol_expansion.rs:3344-3365,4317-4348`; commits `400d63c8`, `1b5f27fd`; receipts `1tb-wave6`, `1tb-wave7`, `1tb-wave8`; `docs/resource-policy.md:220-230`). 100 MB expansion is ~31.215 s / wall ~39.472 s (vs ~100-121 s earlier sequential fanout) and exact.
- At 100 GB: W9 S3-LAYERFLAT wall **45,679.416 s (12h41m)**, cgroup peak **450,293,854,208 B < 512 GiB**, scratch allocated **443,865,329,664 B**, tree RSS 136,076,380 KiB, logical exact `12928f05…` (`W9 README:11-33`, `identity.json:48-72`). W131 old path: **15,743.366 s (4h22m)**, tree RSS 134.15 GiB, scratch 265,728,492,708 B (`W131 README:5-11`); W131 stage breakdown: tokenizer 3,022 s; expansion 5,233.6 s; expansion_total 11,713.7 s; S4 LF 5,107.6 s; pack 142.9 s (`W131 build_record.json:92,111-137`). Byte W118: **6,144 s** (`W118 README:26-28,147-152`).
- W9 had 98,241,634 file refaults and 1,566,311 pgmajfault under the 512 GiB cgroup (`W9 identity.json`/`build_metrics.json` memory.stat), indicating page-cache reclaim cost under cgroup; the S3 ledger is ~10N route + 3.25N leaf spool + Q (`bounded.rs:1272`; `docs/resource-policy.md:58-59`), and 1 TB S3 ledger projects 4.29 TB (`docs/resource-policy.md:58-59,209`), S3 resident ~164.67 GiB (`:165-166,212`). W131's lower wall at 100 GB came with resident that grows with corpus (W123 current-engine projection 817.84 GB tree RSS at 100 GB from linear A10; `docs/bounded-100gb-xstk2-design-w123.md:60-84`), incompatible with 512 GiB at 1 TB.
- W9 used the W7-A/W8 binary (parallel blocks + route sweep) and still took 12h41; therefore the remaining gap is **algorithmic I/O/pass count + cgroup page-cache behavior + occupancy**, not just "range parallelism absent".

What S3-LAYERFLAT does **not** absorb:
- Byte range-native's per-range **m1/m11/m12/m13 fragment + exact χ + m20 tail fold + streaming SXI2 assembly** (`docs/range-fragment.md:121-180,300-381`). S3 emits BWT+SA samples only; it has no LCP/χ/m20/m1 run emit or exact-χ carry/sweep state. Absorbing those means adding a generic ordered-record/LCP/χ emitter and a byte SXI2 adapter. Exact byte pins make this high-risk; exact χ is explicitly not reconstructible from compact fragment summaries (`docs/range-fragment.md:331-340`).
- Byte range-native's 512-range retained single-sort schedule and direct m1 streaming (`docs/range-fragment.md:300-381`); S3 already has parallel partition blocks, but merging byte's range schedule into S3 is not the current code and would need proof that it does not increase S3 resident/scratch beyond the bounded direction.

**Recovering speed:** possible only by a separate performance program with measurable ladder targets (below), not by claiming S3-LAYERFLAT already matches W131/W118. Under a strict 512 GiB / 1 TB resident bound, matching W131's 100 GB wall while retaining W9's boundedness is plausible only after pass/coefficient/I/O/caching work; matching W118's 6,144 s token wall is not currently demonstrated (W131 100 GB is already 2.56× W118; W9 is 7.4× W118).

### 3. Which engine should become the single core?

**Recommended core: `symbol_expansion.rs` generic `SymbolTape → PFP recursive parse/lift → owned-offset prefix-radix expansion (S3-LAYERFLAT)`, with `SXI2 v10` and `XSTK2 v2` as thin artifact/query adapters and byte/token front-ends as declared alphabet/boundary adapters.**

Rationale:
- It already has the charter-mandated `Alphabet` (word width/range), `SymbolTape`, `DocumentTable`-style rows/spool, one global order, no shards, exact global/range-invariant XSTK2, and generic PFP recursion/lift (`symbol_expansion.rs:1-12,57-210,752-884,8010-8290,8687-8734`; charter §2, §9).
- It is the only engine already proven order-exact against direct suffix oracle for both byte-fixture and token A3/100 MB in W102 (`docs/token-space-index-global-expansion-w102.md:1-160`), with Lean `TokenSpaceExpansion` and production seam OPT-W102-B+C accepted (`production_seam.json`; charter §9-10).
- The byte `range_fragment.cpp` path is optimized for canonical SXI2 v10 but carries 256-column format-specific machinery; making it the generic core would be a much larger rewrite of immutable-byte-format code and would risk pins. It should instead become the SXI2 artifact adapter.
- The direct token SA/BWT/FM sharded path is already deprecated/rejected as architecture (charter §1, §6); it must not become the core.

**Caveat that can change the recommendation:** if operator law is interpreted as requiring *byte canonical order itself* to be generated by the same generic core, the core must first implement `BoundaryPolicy::ByteVirtualEnd` (no SEP inserted into order; one virtual END; docs map only for context/query) and prove exact canonical SXI2 order. Otherwise the honest position is: **generic core for token XSTK2 + declared thin SXI2 byte adapter**, with byte's PFP/range-native ordering retained as a byte-instantiation adapter until the boundary-policy proof and SXI2 emission adapter are done. This is the main operator decision.

### 4. Why the byte path remained separate historically

- SXI2 v10 byte container pre-dates the token index and is a canonical byte-run/χ/m20/m15/m11/m12/m13 format with 256-symbol arrays; it was tuned over W92-W118 to a 100 GB 6,144 s exact gate (`W118 README:1-65,147-152`). SXI2 v10 bytes and pins are immutable (`docs/token-space-index-charter.md:226-231`, `TAPE_VISION.md:95-102`).
- The token index started as a separate Tier-1/Tier-2 token order (sharded/direct SA/BWT/FM; W77/W78) for token queries; that architecture was later deprecated (`docs/token-space-index-charter.md:1-80, §1, §6`) and replaced by generic `SymbolTape`/PFP/XSTK2 (W100-W104). After W104 the token path uses the generic engine, while byte was deliberately left on SXI2/range-native; OPT-W102-A full byte generalization was deferred and the 370 raw guard hits remain under the narrow W104 exception (`docs/one-day-roadmap.md:129-133`; `production_seam.json` OPT-W102-A `recommended:false`, `status: charter target; too broad for this lab lane`; `w104_guard_baseline_exception_approval.json`).
- The byte path's ordering object is raw text suffixes with a virtual END and no inserted SEP (doc map only clamps context), whereas the generic `SymbolTape` policy inserts SEP per doc plus one TERM (`symbol_expansion.rs:115-210`; `TAPE_VISION.md:105-112`). Migrating byte naively would change SXI2 byte order and fail pins.
- W95 generic token-PFP was initially rejected on performance (metadata ~0.391 B/sym, recursion `owned+m<n` false every level; `docs/symbol-tape-path-unification.md:301-360`), so the token path's migration came only after W100-W104 bounded lab/product acceptance; byte path had no equivalent forcing event and was being driven by the one-day 100 GB byte wall program.

### 5. Concrete module/API seams

Recommended seams (minimal, testable):

1. **Shared PFP chain module** (`xsa/src/symbol_pfp.rs`, or make existing functions in `symbol_expansion.rs` public and used by `build_pfp.rs`):
   - `pub fn run_pfp_chain_with_profile(tape: &SymbolTape, scratch: &Path, workers: usize, profile: &CapProfile) -> Result<(PathBuf, u64)>` (`symbol_expansion.rs:760-884`) must replace duplicated recursive census/lift logic in `build_pfp.rs:1538-1720` (`rank_tape`). Keep two declared front-end L1 differences: byte `pfp_parse` byte-mode + unused END (`parse.cpp:456-515`) versus token `pfp_parse ids` (`parse.cpp:469-475`); parameterize `leaf_strategy` (`stream_rank` leaf vs trivial `m=1` seeded inverse).
   - `build_pfp.rs` `use_lift` policy (`:1638`) and `symbol_expansion.rs::run_pfp_chain` recursion should share one census function and one journal/receipt vocabulary; `PFP_CENSUS`/`PFP_LEAF` stay exact.
2. **Boundary policy + document table in `SymbolTape`**:
   - Add explicit `enum BoundaryPolicy { TokenStructural { sep_id, term_id }, ByteVirtualEnd { unused_end_byte } }` (or equivalent) and `DocumentTable { doc_starts, doc_lengths, policy, names }`.
   - `SymbolTape::from_symbols` currently hardcodes token policy (`symbol_expansion.rs:115-210`); split validation into policy-specific validation. Byte virtual END tape must permit all 256 byte values except one unused END code and must **not** require/insert SEP symbols; `DocumentTable` carries doc boundaries for context/query only (`TAPE_VISION.md:105-112`).
   - This is the seam needed for canonical byte ordering; W102's current `BYTE_ALPHABET` (content `0..253`, SEP 254, TERM 255) is not it (`symbol_expansion.rs:77-85`; `docs/token-space-index-global-expansion-w102.md:40-49`).
3. **Generic ordered-suffix record sink**:
   - Refactor `flat_expand_and_emit` (`symbol_expansion.rs:7950-8009`, called `:8240-8250`) to emit a bounded stream of ordered records, e.g.
     ```rust
     struct OrderedSuffixRecord { rank: u64, position: u64, bwt_symbol: u32, predecessor: Option<u32>, lcp: Option<u64>, range: RangeId, global_base: u64, ... }
     trait OrderedSuffixSink { fn push(&mut self, rec: ...) -> Result<()>; fn finish(...); }
     ```
     Token adapter (`XSTK2`) fills BWT/m1-width/SА-samples as today; byte adapter computes/attaches LCP/m1 run/χ/m20/m11/m12/m13. Do not let the sink make ordering choices. Range metadata is global base/carry only (`ExecRange`, `symbol_expansion.rs:8304-8312`), range-size invariant.
   - LCP is currently absent from generic S3; must be computed either inside generic expansion from PFP windows/successor rank or by a bounded generic LCP pass over ordered records, then verified exact. This is a major unproven piece.
4. **Artifact/query adapters (thin, declared)**:
   - Byte adapter: SXI2 v10 writer/assembler (`sxi2.rs`, `sxi.rs`, `range_fragment.rs`, `runtime/pfp/range_fragment.cpp`) + `qlite.rs` query. It owns 256-column m1/m5/m11/m12/m13/m20 layout constants only; no ordering algorithm beyond consuming ordered records. Exact byte pins gate.
   - Token adapter: XSTK2 v2 writer/reader/query (`xstk2.rs`, `token_view.rs`) + wavelet/FM/C/SA; 248 B span binding; W101 charter contract.
   - Shared query schema/accounting layer can be factored (`docs/symbol-tape-path-unification.md` §4.3) but rank/select primitive remains adapter-provided.
5. **Resource seam**: unify `build_pfp` grant/geometry (`build_pfp.rs:319-410`) and `bounded.rs` S0 ledger/fit (`bounded.rs:315-460`) into one `BuildPlan`/ledger with explicit cgroup/statvfs policy; keep declared bounded-workspace credits (`bounded.rs:52,46`; `docs/resource-policy.md:30,93-109`) and no fixed caps. This is also needed to audit byte W118 433 GiB at 100 GB and project 1 TB.
6. **Guard**: `gates/path_unification_guard.py` plus W104 narrow baseline exception; new unified code must have class-iii 0 and no new/unmatched raw guard hits. Cleanup of 370 pre-existing hits is a separate lane (`docs/one-day-roadmap.md:129-133`; `w104_guard_baseline_exception_approval.json`).

### 6. Recommended unification lane and first experiments with measurable targets

**Lane recommendation: "W-UNIFY-GENERIC-CORE" — split into two phases, not one big-bang:**

Phase A (low-risk, do first): shared PFP chain orchestration + explicit `BoundaryPolicy`/`DocumentTable` contract + generic ordered-record sink behind exact token tests + byte virtual-END oracle in lab. No byte product switch until canonical order proof and SXI2 adapter seam exist.
Phase B (high-risk, gated): byte SXI2 adapter consumption of generic ordered records + S3-LAYERFLAT performance recovery; operator decision required before any byte output change.

**First experiments with measurable targets:**

| Exp | Work | Exactness guard | Measurable target |
|---|---|---|---|
| E1 shared PFP orchestration | Move `rank_tape` census/lift recursion into common module used by `build_pfp` and `run_pfp_chain`; preserve byte byte-mode L1 and token ids-mode; compare census lines (`PFP_CENSUS`, `PFP_LEAF`) | Byte 100 MB `ee8d83b1…`, 1 GB `5aa10bac…` exact; token A3 `69fb6de6…`, 100 MB `39bf09c4…` exact; A3/A10 oracle exact | Output pins byte-identical; plan/census deterministic; wall within ±2-3% noise; no new guard class-iii; zero new raw guard hits |
| E2 canonical byte boundary policy/oracle lab | Implement/extend `BoundaryPolicy::ByteVirtualEnd` + `DocumentTable`; construct a byte SymbolTape from raw+docs map **without inserted SEP**, one unused END; run generic parse/expansion; compare all-N order/LCP to independent byte SXI2 oracle on fixture (1-10 MB) and 100 MB prefix | 0 mismatches all N order/LCP; same doc starts/context; no SEP/TERM symbols in order; range-size invariance across ≥3 range sizes | 0 mismatches; memory ledger within declared per-stage credit; record exact cost (target ≤1.2× current byte PFP row ordering on fixture) |
| E3 generic ordered sink parity on token | Refactor `flat_expand_and_emit` to a sink without changing ordering; feed existing XSTK2 BWT/SA writer; run A3/100 MB token and A3/A10 oracle | Logical `69fb6de6…`/`39bf09c4…` exact; A3 range invariance 0/262144/4096; query parity unchanged; no new guard hits | Token expansion wall ≤ current +5% at A3/100 MB; RSS ≤ current; exact logical; `TOKEN_BUILD_STATS` fields stable |
| E4 S3-LAYERFLAT speed recovery (token) | Profile/optimize partition route passes and coefficients (`bounded.rs:1272` 10N route, 3.25N leaf spool), chunk/buffer/worker occupancy, cache/hole-punch; run 100 MB→1 GB→10 GB→100 GB ladder under fixed 512 GiB cgroup | Exact A3/A10/100 MB/1 GB/10 GB logical + 100 GB `12928f05…`; range invariance; one TERM/SEP; no cap relaxation | 100 MB expansion ≤25 s (from ~31.2 s W7-A / 68.9 s wall); 1 GB/10 GB ladder linear; 100 GB wall target ≤16,000-20,000 s (vs W9 45,679 s, W131 15,743 s), cgroup peak <512 GiB, scratch <~350 GB; if not met, report NO-GO with numbers rather than claim |
| E5 byte SXI2 adapter prototype | Feed generic ordered suffix stream/LCP into SXI2 adapter path (m1 run/m11/m12/m13/χ/m20/m15) on 100 MB; parallelize where safe; never alter SXI2 bytes | Byte 100 MB `ee8d83b1…`, 1 GB `5aa10bac…`, 10 GB `5f133df3…` exact final; intermediate fragment/chi parity where applicable; W118 100 GB `312958d1…` eventually | 100 MB wall ≤ current ~21 s class (W108/W118), 1 GB ≤~68-75 s; 100 GB target preserve ~6,144 s or improve; byte W118 RSS 433 GiB audit first (separate bounded-memory task) |
| E6 S4 LF/wavelet optimization (token) | Profile S4 LF (5,107.6 s at 100 GB W131) and wavelet (380.8 s); bounded cache/prefetch/parallel block work; keep streaming verification | A3/A10 verifier certificates exact; logical exact; W101/W103/W104 contracts | 100 GB S4 LF ≤2,500-3,000 s target; A10 S4 wall ≤~200 s (vs 425.6 s W131 integrated `token-path-perf-plan.md`); peak RSS ≤ stage credit |

Always-on guardrails for every experiment:
- Exact pins: byte 100 MB `ee8d83b1…`, 1 GB `5aa10bac…`, 10 GB `5f133df3…`, 100 GB `312958d1…`; token A3 `69fb6de6…`, A10 `9b8e8748…`, 100 MB token `39bf09c4…`, 100 GB logical `12928f05…`; token stream `41f9c78d…`/counts `e37036f2…` where applicable (`W9 README:12-18`; `W131 README:5-11`; `docs/range-fragment.md:251-255`; `docs/one-day-roadmap.md`).
- One global order, one global TERM, SEP after every document including empty for token; byte one unused END and no inserted SEP; no `2^30` semantic shards, no per-shard TERM/index/query aggregation; range-size invariance ≥2-3 range sizes; range metadata excluded from logical digest (`docs/token-space-index-charter.md:40-74`).
- MACHINE_LAW sequential-access audit for each changed stage with page-touch estimate; byte-identity gate sha/members; bounded-workspace credits/ledger; cgroup 512 GiB, no swap, statvfs (scratch+output)×1.10; no fixed caps; named refusals; no env product switches (`MACHINE_LAW.md:52-69`; `docs/resource-policy.md`).
- W104 narrow guard exception: raw 370 remains honest; new modules must be class-iii 0; no unmatched/new raw hits; exact baseline matches only (`w104_guard_baseline_exception_approval.json`).

### 7. Honest effort/risk estimate

| Scope | Effort | Risk | Notes |
|---|---:|---|---|
| E1 shared PFP chain orchestration | ~1-2 engineer-weeks | Low | Pure refactor; pins catch drift; `build_pfp.rs:1538-1720` vs `symbol_expansion.rs:752-884`; remove duplicated census threshold/comment drift. |
| E2 `BoundaryPolicy::ByteVirtualEnd` + canonical byte oracle | ~2-4 engineer-weeks | Medium-high | Semantic boundary redesign; must prove no SEP insertion and one virtual END reproduces canonical SXI2 order; W102 does not cover this today (`docs/token-space-index-global-expansion-w102.md:40-65`). |
| E3 generic ordered sink + XSTK2 parity | ~2-4 engineer-weeks | Medium | S3 already streams BWT/SA; adding trait seam without changing order is testable; must keep exact A3/A10/100 MB/1 GB/10 GB and range invariance. |
| E4 S3-LAYERFLAT wall recovery | ~2-3 engineer-months | High | Uncertain under strict bounded-memory; 12h41m vs 4h22m is 2.9×; 100 MB→100 GB ladder is authoritative; cannot promise W131/W118 speed. W9 cgroup/refault evidence (`W9 README:11-33`, `build_metrics.json`) shows page-cache pressure. |
| E5 byte SXI2 generic adapter + LCP/χ/m20 | ~2-4 engineer-months | High | Largest coupling: 256-col exact χ, LCP, m1/m11/m12/m13/m20, immutable SXI2 pins; W118 433 GiB RSS/100 GB needs separate bounded-memory audit; exact χ cannot be re-derived from compact summaries (`docs/range-fragment.md:331-340`). |
| E6 S4 LF/wavelet optimization | ~1-2 engineer-months | Medium | LF walk 5,107.6 s at 100 GB W131 / ~343.7 s at A10 (`token-path-perf-plan.md` A10 stage wall; `W131 build_record.json:128`); random page-cache walk is MACHINE_LAW risk; verifier certificates must remain exact. |
| Total unification (A+B) | **~2-2.5 quarters, 2-4 senior engineers** | **High** | Not a single-lane change; Phase A ~1-2 months; Phase B 1-1.5 quarters; operator decision on byte boundary policy and acceptable budget is prerequisite. |
| Minimal compliant alternative (if operator allows thin byte adapter) | ~1-2 months | Medium | Formalize shared PFP chain + declared `BoundaryPolicy`/artifact adapters + W104 guard register; keep byte range-native SXI2 ordering as declared adapter; do S3 perf recovery separately; explicitly document why byte ordering is a thin adapter (canonical SXI2 v10 boundary policy). |

### 8. What should remain a thin declared adapter / operator decision

Thin declared adapters (should NOT contain ordering algorithm changes beyond format/query constants):
- **SXI2 v10 byte writer/reader/assembler + qlite query** (`sxi2.rs`, `sxi.rs`, `range_fragment.rs`, `runtime/pfp/range_fragment.cpp`, `qlite.rs`): owns 256-column m1/m5/m11/m12/m13/m20 layout, χ/witness emission, context trie. Artifact-required.
- **XSTK2 v2 global token container + wavelet/FM/query** (`xstk2.rs`, `token_view.rs`, `symbol_expansion.rs` S4): 248 B span binding, global C/wavelet/SA, direct tokenizer spans, query schema/accounting. Artifact-required.
- **Front-end alphabet/boundary adapters**: byte raw + m15/XSEP/XPM1 + unused END; token Tier-1/builtin tokenizer + docs map + SEP/TERM structural policy; m16 names; `--agc/--dataset/--input` dataset materialization (`docs/symbol-tape-path-unification.md` §4.1-4.3 EX-A1..A16; `docs/build-pfp.md` Input adapters; `docs/range-fragment.md` compatibility table).
- **Query source selector** shared schema but adapter rank primitive (`docs/symbol-tape-path-unification.md` §4.3).

Operator decisions needed before implementation:
1. **Byte boundary policy / ordering law:** Is `BoundaryPolicy::ByteVirtualEnd` (raw bytes, one unused END virtual sentinel, no SEP inserted into order, DocumentTable for context/query only) the intended canonical byte instantiation of the one generic machine? Or is the byte SXI2/range-native ordering allowed to remain a declared thin adapter?
2. **Scope of "one algorithm":** Does the operator require the byte SXI2 m1/χ/m20 emission to consume the generic ordered stream in production, or accept SXI2 v10 as an immutable artifact adapter with its own byte-specific order emitter while shared PFP/expansion machinery is reused? W104's narrow baseline exception is already scoped to A3 only and not a byte cleanup (`w104_guard_baseline_exception_approval.json`).
3. **Performance acceptance under bounded memory:** What wall/scratch targets are acceptable for 1 TB token (and byte) under 512 GiB / 1 TB direction? W9 45,679 s at 100 GB projects multi-day at 1 TB; W131 15,743 s at 100 GB is not bounded at 1 TB. Cannot promise both W118-level wall and 1 TB bounded resident without new work.
4. **Byte path 1 TB boundedness:** W118 433 GiB RSS at 100 GB (`W118 README:147-152`) must be audited/re-budgeted for 1 TB; this is a separate bounded-memory lane even if ordering is shared.
5. **Guard cleanup:** Burn down 370 pre-existing raw class-iii hits separately; do not broaden W104 exception or silently waive new hits.
6. **Historical assets/contracts:** Do not mutate accepted pins/receipts; XSTK1 remains refused/oracle only; W101 248 B span; Tier-2 oracle_only (`docs/token-space-index-charter.md` §1-11; `w104_guard_effective_rerun.json`).

## Start Here

Open **`xsa/src/symbol_expansion.rs`** first (lines 1-210 for `Alphabet`/`SymbolTape`/boundary policy, then 752-884 `run_pfp_chain`, 8010-8290 `expand_streaming`, 8488-8735 `finish_global_index`/`build_generic_global_index`) together with **`gates/receipts/architecture-b/token-space-index/global-expansion-w102/production_seam.json`** and **`docs/token-space-index-charter.md` §0-2, §9-10**. Then open **`xsa/src/build_pfp.rs:1538-1720`** and **`xsa/src/build_pfp.rs:4542-4601`** to see the byte-side duplication, and **`xsa/runtime/pfp/range_fragment.cpp:118-196,4196-4275`** + **`xsa/runtime/pfp/rows.cpp:1-30,264-268`** to see why the existing byte range-native fragment/χ/m1/m20 stack cannot be parameterized merely by `sigma`. The very first concrete task is E1 (move shared PFP chain orchestration) plus a design decision on `BoundaryPolicy::ByteVirtualEnd`; do not attempt byte product switch before the E2 all-N canonical byte oracle passes.
