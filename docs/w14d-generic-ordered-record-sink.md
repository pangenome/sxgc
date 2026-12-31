# Code Context

W14-D unification design (read-only, design-only). This document is the exact
implementation contract for a generic ordered-suffix/LCP record sink emitted
from S3-LAYERFLAT plus a thin SXI2 v10 serializer/qlite adapter. No product
file was modified and no build was run.

## Files Retrieved

1. `TAPE_VISION.md` (whole) — items 1–4, NO STORED BYTES, NO-CROSS, virtual END, one-mode law, Amendment 8 (vocab), milestone/qualification rules.
2. `MACHINE_LAW.md` (whole) — storage-order law, random-page cost (~0.6 ms/4 KiB at scale), range-bucket/two-pass/sort-then-scan replacements, byte-identity gate.
3. `docs/xstk3-token-virtual-end-format.md` (lines 1–1235) — normative XSTK3 v3: internal mapping END=0/content=t+1/sigma=100279, orientation Q=`rotate_left(reverse(S),1)` (§2), DocumentTable/NO-CROSS (§3–4), container members C/wavelet/SA (§5.8), byte pins §7.1, stage plan §9.
4. `docs/symbol-machine-unification-phaseA.md` (whole) — shared PFP chain, `BoundaryPolicy`/`DocumentTable`, lab byte virtual-END tape and all-N oracle, Phase B blockers §2.3, Phase B gate/pins §4.
5. `docs/range-fragment.md` (whole) — production byte route, group geometry, fragments/chi-only writer, `row43`/sideband context law, streaming assembly, M1–M4.
6. `docs/build-pfp.md` (whole) — byte build chain, `pfp_parse`/`pfp_rows`/`stream-context`/writer data path, `-K` bands, limits, 9-bit digit/word rule, m14/m16 notes.
7. `xsa/src/symbol_expansion.rs` (targeted: lines 39–106 alphabet/constants; 118–136 `SymbolTape`; 164–687 policy constructors; 159–381 byte-virtual-end bails at 359/600; 687–699 `ensure_q_terminal`; 2484–2568 `QSource`; 2646–2737 `ensure_bwt_policy_frequencies`; 3811–4441 S3 constants/`RunKind`/`S3Ctx`/`OccIndex`/`QCursor`; 4466–4818 `LeafView`/sort; 4869–5040 `FlatOpts`/packing; 5523–5639 `FlatRouteRec`/route layout; 6684–7012 leaf spool and leaf emit; 7216–7500 grouping/walk; 8032–8334 leaf/single-parent process; 8831–9560 `FlatEngineState`; 9563–10515 spool merge/`flat_emit_spools`/`flat_expand_and_emit`; 10588–10782 `expand_streaming_impl_with_opts`; 10797–11223 global index build; 1186–1260 `run_pfp_chain_with_profile`).
8. `xsa/src/symbol_boundary.rs` (lines 1–240 policies + `DocumentTable`; 403 `locate`; 472 `validate_tape`; 599–700 `byte_virtual_end_tape`/`token_virtual_end_tape`; 800–926 byte all-N oracle test; 970–1210 token virtual-END tests).
9. `xsa/src/build_pfp.rs` (targeted: 1539–2010 `rank_tape`/`BytePfpChain`; 4300–4380 route selection; 4836–4880 range-fragment invocation; 5071–5230 `Docs`/`context_position`/hooks/`stream_finish`/`range_finish`; 5262–5700 fold/context/`XSA_M20_LOOKUPS` selection).
10. `xsa/src/build_pfp/m20.rs` (lines 1–120 mode/workspace; 114–116 bucket width; 227–260 `carry` overview; 290–430 `carry` request/answer/replay; 463–612 `sideband` XSBAND01 decode).
11. `xsa/src/build_pfp/forward.rs` (lines 1–40 nav; 110–185 `Prefix::Raw`/`Prefix::Types` and `visit_range`).
12. `xsa/src/range_fragment.rs` (lines 21–111 format/config/layout; 366–424 verified inputs; 877–1206 internal coordinator plan/wires/run/fold/assemble).
13. `xsa/runtime/pfp/rows.cpp` (lines 14–45 row semantics; 246–315 `SidebandFile`/`SidebandRoute`; 447–530 row funnel).
14. `xsa/runtime/rolling/finite_emit_rows.hpp` (lines 1–48 `Row`, `row()`, `Pipe`).
15. `xsa/runtime/pfp/range_fragment.cpp` (lines 95–330 `FragHeader`/`BlockFragDisk`/`M11Disk`/`M12Disk`/`M13FinalDisk`; 376–860 direct m1 writer; 1980–2065 `write_tail_members`/`write_section_container` flags; 3950–4000 trailer/m20/m15/finish).
16. `xsa/runtime/bit6/stream_finish.hpp` (lines 1–44 row-range contract; 49–70 `Frame`/`ContextTrailer`/`ContextHooks`; 87–260 `GroupCarry`; 317–430 `Blocks`; 434–520 `RunEncoders`; 581–620 `write_chi`; 647–700 `CorpusCodes`/`RunScanner`; 1095–1560 `finish_row_stream`).
17. `xsa/runtime/bit6/stream_run_index.hpp` (lines 1–75 `StreamRunIndex` m12/m13 observation and headers).
18. `xsa/runtime/bit6/xsa_finish.cpp` (lines 2206–2230 `NRun`; 2480–2780 `ChiSweepState`/`SweepImpl`/`advance`/`threshold_reset`; 4288–4440 m1 codec 116 and LCP runs constants; 4612–4700 m14 block codec; 5037–5360 `ContainerOut`/`NumBuf`; 7240–7460 assembler; 10040–10060 finish flags).
19. `xsa/src/qlite.rs` (lines 1–70 query kernel/member roles; 431–490 shape/refusals; 494–660 `Reader::open` header/directory/flag/member checks; 759–860 index fields; 1057–1065 block/run entry decode; 1094–1360 m1/m12/m13/m11 parse; 1808–1830 m1 dir; 2138–2205 anchors/locate).
20. `xsa/src/sxi2.rs` (lines 36–60 chi EF decoder).
21. `xsa/src/ctx.rs` (lines 1–100 m20 definition/NO-CROSS; 690–760 m20 format 2; 764–1060 `Builder`/`feed`/`feed_with_lcp`; 1190–1340 `finish_window`/`encode_slice`; 2080–2220 `Trie::load` head/sections).
22. `xsa/src/docstarts.rs` (lines 18–48 m15 layout; 62–70 constants; 535 `encode`).
23. `xsa/src/bounded.rs` (lines 140–170 widths/projections; 325–415 `charge_stage_ledger` S3/S4/S5; 1188–1330 exact projection tests).
24. `xsa/src/token_build.rs` (lines 773–870 `ProductTapeSink`; 1600–1660 `build_generic_global_index` call and manifest bridge).
25. `gates/receipts/architecture-b/token-space-index/xstk3-s3-optimization-w13/{README.md,metrics.json}` — current XSTK3 pins and S3 metrics.
26. `gates/receipts/pfp-scale/{100g-product.md,launch-dress-100g.md}` — byte 100 GB product/member sizes, scratch, run/chi counts.

## Key Code

### 1. The byte row wire and the 9-bit / 9-byte prefixes

`xsa/runtime/rolling/finite_emit_rows.hpp:39-42`:

```cpp
struct Row { uint32_t p,h,tag; }; static_assert(sizeof(Row)==12);
inline Row row(U p,U h,unsigned b){need(p<(U(1)<<43) && h<(U(1)<<43) && b<=256,"row43 wire extent");
  return {uint32_t(p),uint32_t(h),0x80000000u|(uint32_t(h>>32)<<20)|(uint32_t(p>>32)<<9)|b}; }
```

- `tag` bit 31 = valid; bits 0..8 = **9-bit predecessor byte `b`** in `0..=256` (`256` means
  the virtual-END predecessor, only at `p == 0`); bits 9..19 = `p >> 32`; bits 20..30 = `h >> 32`.
  `p` and `h` are 43-bit coordinates; `b` is 9 bits because END (0) or a byte (1..256)
  needs nine bits (`docs/build-pfp.md` "Reading the range journal").
- `RunScanner::push` (`stream_finish.hpp:666-696`) checks
  `p < codes.n`, `(p==codes.n-1)==(rank==0)`, `b<=256`, `(b==256)==(p==0)`,
  `h <= codes.n-1-std::max(p,prev)`; maps `b==256 ? code 0 : codes.map[b]
  (CorpusCodes, lines 647-664)` and forms `NRun {uint8_t c; uint64_t len,h,t;}`.
  `top` is the first row's `h`, `interior` is the min `h` over later rows of the run.

The **9-byte prefix sideband** (`rows.cpp:246-315`, `build_pfp/m20.rs:463-612`):

```text
header 32 B: magic "XSBAND01" [0..8], u8 prev_prefix_len [8],
             9 previous-prefix bytes [9..18), u8 flags [18] (0=need9, 1=doc elision), pad
payload: concatenated missing bytes; for row (p,h): m=min(n-p,9), shared=min(h,m),
         need=m-shared; decode takes shared bytes from previous row's carried 9-byte prefix
         and `need` bytes from the payload; m20 is fed feed_with_lcp(prefix[..m], rem, avail, doc, h).
```

- m20 depth is 8 and `ctx::Builder::feed` reads `depth + 1 = 9` bytes; the edge code is
  `1 + raw_byte` (END=0), packed at 9 bits (`ctx.rs:764-790`). m20's `ctx::Builder` is
  constructed as `Builder::new(8, 1000, 1000)` with `set_boundary_aware()`,
  `set_source(SOURCE_IN_BUILD, 0)` (`build_pfp.rs:5147-5150`, `5494-5498`).
- `Prefix::visit_range` (`build_pfp/forward.rs:152-180`) answers the same 9 bytes in
  **storage order** (from raw map or PFP vocab/tape) for range buckets; `m20::carry`
  (`build_pfp/m20.rs:227-430`) uses it to reconstruct prefixes from `(p,h)` rows without
  per-row random raw reads.

### 2. S3-LAYERFLAT current emit (the missing-column baseline)

`xsa/src/symbol_expansion.rs:6684-6823` `FlatLayerSpool` stores, per leaf run:

- `desc_path` (`ld*`): varint `(gap, len)` giving rank `base` relative to previous end;
- `sym_path` (`ls*`): `sym_w` bytes per row = `prev_sym` (BWT symbol `Q[p-1]`);
- `samp_path` (`la*`): 8 bytes at every rank `r % SA_STRIDE == 0` = `(p+1)%n`
  (`flat_leaf_singleton` lines 6840-6873, `flat_leaf_multi` lines 6875-6972).

`flat_emit_spools` / `flat_emit_spool_block` (10236-10454, 9928-10120) k-way merge
the spools in exact ascending rank and write only:

- packed BWT (`PackedTape`, width `ceil(word_bits/8)`; 3 B/token, 1 B/byte), one symbol
  per rank, via `flat_merge_flush_bwt`;
- `XGSA3` SA samples (`SA_STRIDE=64`) at global rank blocks;
- per-symbol counts and the exact BWT SHA-256 (serial u32 LE stream).

`flat_leaf_multi` gathers a 65-symbol window per Normal-leaf position
(`S3_WINDOW_SYMS = PREFIX_CUTOFF + 1 = 65`, lines 3827-3829) and sorts slots; it
never computes adjacent LCP, never stores `p` per row, and never stores Q prefix
bytes. `sort_leaf`/`sort_slice` (4796-4818, 4649-4795) return only the sorted slots.
`flat_route_bucket` (6252-6310) reads Q in ascending `p` order (`QCursor`, lines
4285-4340) and captures `prev_sym = Q[p-1 mod n]` into route records; this is the
predecessor already available in the stream.

`FlatRouteRec` (`symbol_expansion.rs:5523-5542`):

```rust
struct FlatRouteRec { p: u64, gid: u64, prev_sym: u32, bucket: u16, child_slot: u16 }
```

`S3Ctx` (`4376-4441`) holds `q: QSource` (`Mem(Vec<u32>)` or
`Column(BoundedColumn)`), `occ: OccIndex`, `succ: Vec<u64>`, `leaf_max`, `workdir`.
`QSource::open` (`2489-2530`) reads only `tape.q_column` (XSCIDS01) or in-memory
`symbols`; there is no raw-file-backed Q. `BoundaryPolicy::ByteVirtualEnd` is refused
by `SymbolTape::from_symbols_with_policy` (359-361) and `from_bounded_with_policy`
(~470-520); only the in-memory lab `byte_virtual_end_tape` (`symbol_boundary.rs:599-660`)
builds it. `run_pfp_chain_with_profile` (1186-1260) always writes `Q.ids` via
`write_q_ids_column` unless `tape.q_column` is set, and `pfp_parse ids` requires an
`XSCIDS01` packed input (`parse.cpp:456-475`).

### 3. Byte SXI2 v10 run/writer state and exact χ machine

`Blocks` (`stream_finish.hpp:317-430`) and `RunScanner`/`CorpusCodes` (`647-700`):

- `CorpusCodes`: maps present raw bytes ascending to codes `1..=h`; absent bytes get
  the remaining codes (a 256-byte permutation ending at 0); `freq[0]=1`; `n=1+sum(hist)`.
  The engine's `BYTE_VIRTUAL_END_ALPHABET` mapping (present bytes ascending -> 1..h,
  END=0) is identical on present bytes, so a generic `pred` code is already the m1
  symbol code; `pred==0` maps to row-tag `b=256`, otherwise inverse map to raw byte.
- `NRun { c, len, h, t }`: `c` = BWT code, `len` = rows, `h` = head text position,
  `t` = tail text position; writer additionally passes `topLcp` and `interiorMin`.
- m1 header `2336 B` (`Blocks::Blocks`, 339-347): `C[256]` cumulative u64 at
  `[0,2048)`, 256 code lengths at `[2048,2304)`, zero `nblocks` at 2304, `block_runs =
  M1_BLOCK_RUNS = 1024` at 2312, zero `rNorm` at 2320, `payload_off = 2336` at 2328;
  payload blocks of up to 1024 runs (heads canonical-Huffman MSB-first in LSB-first
  bits, gamma lengths, each padded, block padded to 8 B), trailing directory 16 B/block
  `{u64 payload_rel, u32 heads_nbits, u32 lengths_nbits}`.
- m12/m13 sampling (`stream_run_index.hpp:1-75`): m12 sample if `k % 1024 == 0` row =
  cumulative rows before run; m13 sample if `occ[c] % 256 == 0` or
  `k - lastSample[c] >= 1024` (entries `(cum rows of c before run, run k, stride to next
  sample)`); last stride closed at `write`.
- m11: `Blocks::observe`: if `collect_sparse && !(gk % (1 << sa_stride)) sparse.push(r.t)`
  (`sa_stride` exponent default 6 = every 64 runs; supported 4..=10); m11 anchor is the
  **raw tail position of run k**, not the XSTK3 `(p+1)%n` row sample.
- m5 χ (`xsa_finish.cpp:2480-2770`): exact state is
  `rr_len[256]` (int64, init -1), `rr_pos[256]`, `rr_act[256]`, `m=IINF`, `p=-1`,
  `p_sa_last=0`, `previous_interior=INF`, `first=true`, `chi=0`.
  `advance(run, topLcp, interiorMin)`: first run sets `p=c, p_sa_last=t,
  previous_interior=interiorMin, m=IINF, first=false`; otherwise
  `m2 = previous_interior==INF ? IINF : previous_interior; previous_interior=interiorMin;
  mm=min(m,m2)`; if `c != p`: `m3=min(mm,topLcp); threshold_reset(m3);` then raise
  `rr_len[p]`/`rr_len[c]` if `topLcp` is larger, setting `rr_pos[p]=witness(p_sa_last)`,
  `rr_pos[c]=witness(h)`, `rr_act=true`; reset `m=IINF`; else `m=min(mm,topLcp)`; finally
  `p=c; p_sa_last=t`. `threshold_reset(m3)` emits every active `cc>m3` in ascending `cc`
  order (`cc=0` skipped), sets `rr_len[cc]=m3`, clears `rr_pos/act`. `finish()` calls
  `threshold_reset(-1)`. `witness(pos) = pos==0 ? 0 : n-pos`. `write_chi` (`stream_finish.hpp:581-620`)
  encodes sorted, strictly increasing witnesses in Elias–Fano: header
  `{u64 width, u64 width*chi, u64 highbits}` with `width = chi ? floor(log2((n+1)/chi)) : 0`,
  `highbits = chi ? (n>>width)+chi+1 : 0`, LSB-first low bitstream and unary high marks.
  **χ is not reconstructible from compact summaries** — it needs the exact ordered run
  stream `(c, len, h, t, top, interior)` (see `range_fragment.cpp` M3 note and
  `stream_finish.hpp:1050-1080`).

### 4. m15 and m20 exact formats

- m15 (`docstarts.rs:18-48`, `535`): magic `XDOCST01` [0..8], u32 version=1, u32
  stride=64, u64 doc_count, u64 text_len (`== n-1`), u64 sample_count (`ceil(D/64)`),
  u64 gaps_bytes; then `sample_count` absolute u64 starts, `sample_count` u32 gap
  offsets, LEB128 gaps (first gap 0, then strictly positive), pad to 8 B. Not
  suffix-order derived; adapter input is the XSEP/seps document map.
- m20 (`ctx.rs:56-70, 690-760, 2080-2220`): member id 20/codec 20, directory count
  `n-1`, head 192 B: version 3, depth 8, min_support 1000, n, corpus_len, nodes, edges,
  docs_min_support 1000, 10 section offsets (`[64,144)`), root node id at 144, source at
  152, source_mem at 160, boundary_aware at 168; sections in order:
  nfixed (4 B/node: depth u8, nchild u16, flags u8), nedge, ncount, ecode (9-bit edge
  code `0=END`, `1+byte`), echild, ecount, dndocs, dtop, dfirst, dids (length-prefixed).
  Node flags: bit0 has doc summary, bit1 exact id list; `DocAcc` keeps up to 8 exact doc
  ids else a 64-register HLL; `docs_min_support=1000`. Build is an ordered suffix pass
  using first 9 bytes (`feed_with_lcp`) and exact NO-CROSS clamp `avail`/`doc`: contexts
  with length `> avail` are not counted and the branch at the document end is END;
  `boundary_aware=1` is journaled.

### 5. Container envelope (SXI2 v10, `xsa_finish.cpp:5037-5360`, `qlite.rs:494-660`)

64-byte header: magic `SXI2`, u32 version 10, u64 n, u64 k=1, u64 r (runs), u32
member_count, u32 header+dir bytes (`64+40*count`), u64 file length, u64 flags, u32
header+dir CRC32. Trailing directory at `file_len - 40*count`, entries 40 B
`{u32 id, u32 codec, u64 offset, u64 bytes, u64 count, u32 checksum, u32 reserved}`
sorted ascending by id; members 8-byte aligned and partition `[64,dir_off)`. Flags on
the pinned range-native product: `1|8|16|32|256|512 = 825` (chi complete, text,
remapped, m1 blocked+run dirs, m20, m15); `64` would declare missing m5 and is
incompatible with m5 present; `128` declares m14 (not present in pinned v10).
Required members by `qlite`: 1, 10, 11, 12, 13, 15; m4/m5/m7/m20 present in the product
(10 members; optional m16 names adds one; optional m14 is additive and absent from the
current range-native pins).

## Architecture

### Current two stacks (what is duplicated)

```text
TOKEN XSTK3 (already generic):
  tokenize -> S = T_codes ++ [END] (S.pak 3B) -> Q.ids = reverse(T_codes) ++ [END]
  -> run_pfp_chain (pfp_parse ids/lift) -> S3-LAYERFLAT leaves -> leaf spools
     [desc(gap,len) | sym_w pred/row | samples (p+1)%n at r%64]
  -> flat_emit_spools (rank parallel merge) -> packed BWT + XGSA3 samples + counts + BWT SHA
  -> S4 streaming wavelet/C-table verify -> S5 write_xstk3_file (docs/C/wavelet/SA + manifest)

BYTE SXI2 (separate specialized producer):
  pfp_parse byte-mode -> columns -> range-native/range_fragment helper (PFP lexicographic
  ranges, exact chi carry, fragment m11/m12/m13/m1) -> rows through bounded pipes
  (row43 Frame 12B + XSBAND01 9-byte sideband) -> xsa_finish/ctx stream-context/writer
  -> SXI2 v10 members m1,m4,m5,m7,m10,m11,m12,m13,m20,m15 (+ optional m16) -> assemble
```

The shared ordering core required by W14-D is the token-style S3-LAYERFLAT, not the
C++ PFP range executor: S3-LAYERFLAT expands suffixes of one generic `Q` and is
proven for `TokenVirtualEnd` and (only via `expand_owned_offsets`, not S3) for a lab
`ByteVirtualEnd` tape (`symbol_boundary.rs:867-926`).

### Target unified architecture

```text
                    one generic front-end/adapter (declared S order):
 token: S = T_codes ++ [END], Q = reverse(T_codes) ++ [END]
 byte:  S = reverse(T_codes) ++ [END], Q = T_codes ++ [END] (raw-backed, no Q copy)
                    |
                    v
      shared PFP chain + S3-LAYERFLAT (one ordering core)
        leaf sort + LCP-producing order -> rank-interval leaf records
                    |
            FlatLayerSpool (optional columns per declared projection)
              [pred | p | lcp | optional prefix delta | XGSA3 samples]
                    |
            rank-order merge / OrderedRecordSink (bounded handoff)
             /                                      \
   XSTK3 projection                             SXI2 projection
   pred only + samples                          (p, lcp, pred) per row
   -> packed BWT/C/wavelet/SA                   -> generic run-former or row43 bridge
   (byte-identical to current)                  -> thin SXI2 serializer (reuse existing
                                                   Blocks/StreamRunIndex/SweepImpl/
                                                   ctx::Builder/docstarts/ContainerOut)
                                                -> m1,m4,m5,m7,m10,m11,m12,m13,m15,m20
                                                   (+m16), exact SXI2 v10 bytes
```

Key architectural rules:

- **No runtime orientation flag / alphabet threshold / second ordering path.** The
  generic engine keeps `Q = rotate_left(reverse(S),1)`; adapters declare their `S`
  presentation and `DocumentTable` coordinate space. This is the W10 Phase A convention
  (`docs/symbol-machine-unification-phaseA.md` §2.2–2.3).
- **Token XSTK3 orientation:** `S = T_codes ++ [END]`; `Q = reverse(T_codes) ++ [END]`;
  BWT predecessor is the forward next token; positions are reversed-content
  coordinates; `SA_R[r] = (SA[r]+1)%n`. DocumentTable is content-token ordinal based;
  NO-CROSS is enforced at query time (XSTK3 §4), never by changing order.
- **Byte SXI2 orientation:** `S = reverse(T_codes) ++ [END]`; `Q = T_codes ++ [END]`;
  positions are raw byte offsets `0..T-1` and the virtual END row `p=T = n-1` sorts
  first; row `p=0` has virtual-END predecessor (`b=256`/pred 0); BWT runs are maximal
  equal-pred runs in this forward order. Boundaries only clamp m20/doc context and
  encode m15; they never insert SEP/terminators or change suffix order.
- **NO-CROSS:** byte m20 must be built boundary-aware (`avail = next_doc_start - p`
  capped at `text_len`, `doc = doc_id(p)`), with contexts deeper than `avail` dropped
  and the cut depth's branch reclassified to END. Token XSTK3 keeps cross-document
  pseudo-rows in the stored BWT and validates them out at query time; the ordering core
  must not bake NO-CROSS into suffix order.

## W14-D Implementation Contract

### 5.1 Generic ordered-record stream (GOR v1)

**Logical record** (one per suffix rank `r = 0..n-1`, in strictly ascending rank order):

```rust
pub const GOR_SCHEMA: &str = "xsa-ordered-record-v1";
pub struct OrderedRow {
    pub rank: u64,   // implicit in stream position; explicit for chunk APIs
    pub p: u64,      // Q position, 0..n (permutation over 0..n-1)
    pub lcp: u64,    // exact adjacent LCP with rank-1; 0 at rank 0
    pub pred: u32,   // BWT symbol Q[(p+n-1)%n] (engine alphabet code)
}
pub struct RecordProjection {
    pub need_p: bool,       // per-row p column
    pub need_lcp: bool,     // per-row exact lcp column
    pub prefix_len: u8,     // 0 = none; optional first P Q symbols deltas (byte m20 P=9)
}
pub trait OrderedRecordSink {
    fn begin(&mut self, n: u64, sigma: u32, projection: RecordProjection) -> Result<()>;
    fn chunk(&mut self, first_rank: u64, rows: &[OrderedRow]) -> Result<()>; // contiguous
    fn finish(&mut self) -> Result<()>;
}
```

Invariants (all fail-closed):

1. `p` is a permutation of `0..n`; `rank` strictly ascends with no holes/overlap;
   rank 0 has `p = n-1` (Q ends with the unique END) and `lcp = 0`.
2. `pred = Q[(p+n-1)%n]` for every row; END code occurs exactly once in the BWT
   (the row with `p=0`), matching `ensure_bwt_policy_frequencies` (2646-2737).
3. For `r>0`, `lcp` is the exact linear-suffix LCP of `Q[p_prev..]` and `Q[p..]`:
   `lcp = max L` with `Q[p_prev+k]==Q[p+k]` for `0<=k<L`, bounded by
   `n - max(p_prev,p)`. It must equal `h` in the SXI2 row43 contract (`h <= n-1-max`).
4. For `XSTK3` projection (`need_p=false, need_lcp=false, prefix_len=0`) the emitted
   packed BWT, XGSA3 samples, counts and BWT SHA are byte-identical to current
   `flat_emit_spools` (zero new bytes, zero pin change).
5. For the SXI2 projection (`need_p=true, need_lcp=true`) every row exposes exact
   `(p,lcp,pred)`; a consumer may derive runs, m11/m12/m13, χ and m20 without ever
   reading Q at random in rank order (m20 prefix bytes come from `m20::carry` bucket
   walks or an explicitly requested `prefix_len=9` delta column).

**Leaf spool extension** (in `FlatLayerSpool`, `symbol_expansion.rs:6684-6823`):

- Keep existing `desc` (`gap,len`), `sym` (`pred`), `samp` (XGSA3 samples) files and
  formats unchanged so the XSTK3 path remains byte-identical.
- When projection requests it, add optional columns (each a sequential write per leaf
  run, read at merge):
  - `pos` (`lp*`): `flat_bytes_for(n-1)` bytes (≤6 for the 43-bit bound) per row; exact `p`.
  - `lcp` (`ll*`): fixed `flat_bytes_for(n-1)` (≤6) or canonical varint per row; exact
    LCP for rows after the first in the leaf run; row 0 stores placeholder 0 and
    descriptor carries `first_p` and `first_known` (optional).
  - `prefix` (`lx*`) only if `prefix_len>0`: XSBAND01-equivalent missing-byte delta per
    row (`m=min(n-p,P)`, `shared=min(lcp,m)`, payload `m-shared` symbols); carry the
    previous row's prefix in the merge decoder.
  - Descriptor extension only when any optional column is written: append `first_p`
    (`flat_bytes_for(n-1)`) and `first_known` (varint, lower bound) to `(gap,len)`.
    Merging adjacent leaf runs (`base == pend_end`) concatenates the new columns in order
    and keeps the first descriptor's boundary fields.
- A leaf run is emitted exactly once by `flat_leaf_singleton`/`flat_leaf_multi`/
  `flat_emit_leaf_from_order`; the rank interval `[base, base+len)` and every row's `p`
  are already available there. `flat_leaf_multi` computes inside-leaf `lcp` from its
  sorted `out_pos`/`occ`/`wlen` before append; `flat_leaf_singleton` writes one row with
  placeholder first-row lcp.

**Merge/sink API:** rename/extend `flat_emit_spools` (10236) to
`flat_emit_spools_with_sink(..., sink: &mut dyn OrderedRecordSink)`; keep the existing
parallel rank-block merge and `XSTK3` output when the sink is the built-in
`Xstk3EmitSink`. For an ordered sequential sink (`Sxi2RowBridge`), rank blocks are
processed in block order and handed through a bounded reorder buffer/pipe (bounded by
`O(workers * block_rows)` bytes); backpressure stops blocks from running unboundedly
ahead. The merge must compute the first row's boundary LCP for chunk `base>0` from the
previous row's `p_last` and this chunk's `first_p` using the exact rule in 5.3, then
replace the placeholder before calling `sink.chunk`.

### 5.2 Exact missing primitives vs current S3 leaf/spool emit

| # | Missing primitive | Current evidence | Contract addition |
|---|---|---|---|
| M1 | Per-row position `p` in the ordered spool | `FlatLayerSpool` stores only `pred` and 1/64 samples (`symbol_expansion.rs:6684-6823`; `flat_emit_spool_block:9928-10120` reads no `p`) | optional `pos` column per row; `OrderedRow.p` |
| M2 | Exact adjacent LCP (and run `top`/`interior`) | no LCP computation in `sort_leaf`/`sort_slice` (4796-4818, 4649-4795); S3 discards divergence depth | optional `lcp` column; LCP-producing leaf order; boundary LCP rule (5.3) |
| M3 | Leaf-boundary LCP across parallel leaves | leaves emitted independently; descriptors have only `gap,len` | descriptor `first_p`/`first_known` + merge-time exact boundary LCP |
| M4 | Prefix/context data for m20 | m20 consumed only via byte `XSBAND01`/`m20::sideband`/`m20::carry`; S3 has no prefix column | `m20::carry` over `(p,lcp)` rows (preferred) or optional `prefix_len=9` delta column |
| M5 | Document clamp inputs for m20 (`avail`, `doc`) | S3 is document-unaware; `DocumentTable` exists (`symbol_boundary.rs:136-240`) but not wired to S3/leaf; byte `Docs` lives in `build_pfp.rs:5071-5114` | byte adapter supplies `DocumentTable`/`Docs` to `ctx::Builder`/`m20::carry`; generic ordering itself stays document-neutral |
| M6 | Generic run-former / `OrderedRun` `(run_index,row_start,len,c,head_p,tail_p,top_lcp,interior_lcp)` | S3 emits only per-row BWT; `NRun`/`Blocks` live in byte C++ (`stream_finish.hpp:317-430`, `xsa_finish.cpp:2206`) | either a Rust run-former over `OrderedRow`, or reuse C++ `RunScanner`/`Blocks` via row43 bridge; both consume the same GOR |
| M7 | Exact χ sweep state | absent from generic engine; `SweepImpl` only C++ (`xsa_finish.cpp:2480-2770`); requires full ordered run stream | feed `RunFormer` runs to exact `SweepImpl`/equivalent; witness EF m5 |
| M8 | SXI2 member serializers m1/m11/m12/m13/m15/m20 and envelope | C++ `Blocks`/`StreamRunIndex`/`ContainerOut`/`range_fragment.cpp`; Rust only `docstarts.rs`/`ctx.rs`/`sxi2.rs` | reuse existing C++ writer as thin adapter (recommended) or port with exact field layout in §5.6 |
| M9 | Byte raw/Q no-copy source + disk-backed byte `SymbolTape` | `QSource` Mem/Column only (`2484-2568`); `SymbolTape` bails for `ByteVirtualEnd` (359-361, ~470-520); `byte_virtual_end_tape` in-memory only (599-660); `run_pfp_chain_with_profile` writes Q.ids (1186-1260); `pfp_parse ids` requires XSCIDS01 (`parse.cpp:456-475`) | `QSource::Raw` over read-only raw + code map + END at n-1; product byte `SymbolTape` constructor; raw-Q input mode for `pfp_parse` (or parity-proven equivalent, no 1×raw Q copy) |
| M10 | Byte S3 all-N S3-LAYERFLAT oracle | `symbol_boundary.rs:867-926` byte test calls `expand_owned_offsets`, not S3-LAYERFLAT; only token calls `build_generic_global_index` (1036-1052) | add byte S3 oracle (order + LCP + run/χ projection) on fixture and 1M lab tape |
| M11 | SXI2 row43/9-byte bridge / `m20::carry` wiring | `XSA_M20_LOOKUPS=carry` is refused on raw builds (`build_pfp.rs:430`, docs/build-pfp.md); current raw builds use range-native writer | adapter drives `xsa_finish`/`ctx` over GOR via row43 + `m20::carry` (no new default switch in design lane) |
| M12 | `RecordProjection`/adapter declaration in S3 | `flat_emit_spools` hardcodes BWT/sample output | add projection/sink API; minimal projection must leave XSTK3 bytes unchanged |

### 5.3 LCP/predecessor computation boundedness

- **Predecessor**: already exact per row in `FlatRouteRec.prev_sym` (route sweep reads
  `Q[p-1 mod n]` in ascending `p` order; W13-D carries it into leaf recs). No extra work.
- **Exact LCP in a leaf**: after `sort_leaf` returns sorted `slots`, compute for
  `i=1..len-1`:
  `lcp[i] = lcp_q(ctx, out_pos[i-1], out_pos[i], known)` where `known` is a proven
  common-prefix lower bound for the group (`depth` for Normal groups where all symbols
  through `depth` matched; `min(wlen)` for Eof/Emit; 0 always safe). `lcp_q` compares
  `Q[p+k]` vs `Q[q+k]` from `k=known` until mismatch or `n-max(p,q)`, using the bounded
  `QSource` (`BoundedColumn` cache; no whole-file copy).
  - Optimization (required for cost): extend `sort_slice` (MSD refinement) to also emit
    the divergence offset of each partition; cross-bucket adjacent pairs then have
    `lcp = divergence_offset` without re-reading Q. Only pairs tied all the way through
    the window (`sort_by_succ_p`, Eof/Emit) need `lcp_q` beyond the known prefix.
- **Leaf-boundary LCP**: for a leaf chunk at rank `base>0`, the predecessor row is the
  last row of the preceding rank chunk. In the final merge, `prev_p` is known; compute
  `lcp_first = lcp_q(prev_p, first_p, known_boundary)`. `known_boundary`:
  - different sibling buckets under a Normal split at depth `d` ⇒ exact `lcp = d` (the
    split symbol differs at index `d`; no Q read);
  - different parent subtrees ⇒ exact LCA divergence depth (no Q read);
  - Eof/Emit successor-rank split ⇒ shared window prefix length (lower bound) then
    `lcp_q` beyond the window.
  For singleton-heavy corpora this can be one boundary call per row; require a
  structural exact-split shortcut first and report `lcp_calls`/`lcp_bytes` counters.
- **Boundedness**: resident memory is O(workers × bounded merge buffers + Q cache),
  independent of `n`; the total Q comparison work is bounded by the sum of residual
  adjacent LCP lengths (same quantity the byte path pays in `raw_lce_pos`/PLCP), worst
  case O(n²) on pathologically periodic text. This is an explicit risk; add a diagnostic
  counter and gate measurement. No silent cap/sampling is permitted (SXI2 pins require
  exact values).

### 5.4 No-copy raw/Q source design (byte adapter)

- Add `QSource::Raw { file: Arc<File>, map: [u32;256], n: u64, end_code: u32 }` (bounded
  block cache/pread or read-only mapping, same API `get(i)`/`fill(start,out)`):
  `get(i) = if i == n-1 { 0 } else { map[raw_byte_at(i)] }` where `map` is the present-
  byte ascending code map (`BYTE_VIRTUAL_END_ALPHABET`, codes 1..h; END 0).
- Add a disk-backed `SymbolTape` byte constructor (e.g.
  `SymbolTape::byte_virtual_end_raw(raw_path, unused_end_byte, docs?)`) setting
  `policy = BoundaryPolicy::ByteVirtualEnd { unused_end_byte }`,
  `alphabet = BYTE_VIRTUAL_END_ALPHABET`, `symbol_count = raw_len+1`,
  `token_count = raw_len`, `doc_count`, `q_column = None`, raw backing; validate
  `unused_end_byte` absent and raw length < 2^43; no `S` copy. `S` is expressed only by
  the adapter orientation convention; the engine reads Q only.
- `run_pfp_chain_with_profile` selects Q input as `Column(path)` (token) or
  `Raw(raw, map, end_code)` (byte). For the raw case, `pfp_parse` needs an input mode
  that reads raw + code map + appends END 0 instead of requiring `Q.ids`; its
  `parse.u64`/`typemeta`/`census` outputs must be byte-identical to running
  `pfp_parse ids` on the equivalent `Q.ids`. Writing a temporary 1 B/byte `Q.ids` is a
  1.0×raw scratch copy and must be rejected for the Pile budget; only the raw-Q path is
  no-copy.
- Cleanup: `expand_streaming_impl_with_opts` must not delete the raw file or treat it
  as a Q.ids temp (`qids` cleanup at 10770-10782 is conditional on a Q column). The
  byte adapter owns `DocumentTable::from_byte_docs(raw_len, starts, unused_end_byte)`
  and the m15 source.

### 5.5 Every SXI2 v10 field/member derived from suffix order/LCP/χ/m20/m1/m11/m12/m13/m15

All integers little-endian. `n = corpus_bytes + 1` (rows including virtual END),
`r = BWT run count`, `R` below = `r`.

**Envelope (derived from order/run structure):**

| Field | Layout | Source |
|---|---|---|
| magic/version | `SXI2`, u32=10 | constant |
| n | u64 @8 | `raw_len+1`, must equal `QSource.n` and max SA position+1 |
| k | u64 @16 | 1 |
| r | u64 @24 | number of maximal equal-`pred` runs in rank order (`Blocks.runs` / `NRun` count) |
| member_count/header bytes | u32 @32/@36 | adapter member set (10 base; +m16; +m14 if ever) |
| file length | u64 @40 | assembled size incl trailing dir |
| flags | u64 @48 | `1|8|16|32|256|512 = 825` for pinned set (`1` chi complete, `8` text, `16` remap, `32` m1 codec116+run dirs, `256` m20, `512` m15); `128` iff m14 present; `64` iff m5 absent |
| header+dir CRC32 | u32 @56 | `~crc(~0u, header64||dir_entries)` |
| directory | trailing `40*members` | ascending member_id; offsets 8-aligned; members partition `[64,dir_off)` |

**Members:**

| id | codec | Exact layout | Derived from suffix order / LCP / χ / m20 / m1 / m11 / m12 / m13 / m15 |
|---:|---:|---|---|
| 1 | 116 | **m1**: 2336 B head `[C[256] u64 cumulative @0, code_lens[256] u8 @2048, nblocks=0 @2304, block_runs=1024 @2312, rNorm=0 @2320, payload_off=2336 @2328]`; payload = blocks of ≤1024 runs, each `heads` canonical-Huffman MSB-first in LSB-first bit stream + `lengths` gamma (value bits MSB-first), each padded, block padded to 8 B; trailing directory 16 B/block `{u64 payload_rel, u32 heads_nbits, u32 lengths_nbits}`; member count=R | `C` from BWT symbol histogram (`sum len` per run code); Huffman lengths from corpus byte histogram weights `max(count,1)` (`canonical_huffman_m1`); run stream `(c,len)` from equal-`pred` coalescing; payload offsets from prefix sums; block grid 1024. No `p`/LCP in m1. |
| 4 | 4 | **m4**: 12 B `{u32 0x434e4158, u64 0}` count 0 | constant (record anchors empty) |
| 5 | 105 | **m5**: 24 B head `{u64 width, u64 width*chi, u64 highbits}`; low EF bitstream (chi values of `width` bits, LSB-first), high unary bitstream (`(n>>width)+chi+1` bits, 0s + 1 marks), zero pad; count=chi | **χ witness set** from exact `SweepImpl` over ordered runs `(c,len,h,t,top,interior)`; witness values = `p==0?0:n-p` for `p` in `{v.t, v.h}`; `width = chi?floor(log2((n+1)/chi)):0`; strictly increasing sorted union; `sxi2.rs:36-60` validates EF dimensions/order/range. Not reconstructible from summaries. |
| 7 | 7 | **m7**: 256 B byte permutation `map[raw_byte]` | adapter constant from raw byte histogram: present bytes ascending → 1..h, absent bytes → h+1..255 then 0; END code 0; identical on present bytes to `BYTE_VIRTUAL_END_ALPHABET`. Required for row tag inverse `pred→raw byte` (pred 0→256). |
| 10 | 110 | **m10**: zero payload, count=R | LF starts declared derived; count = run count |
| 11 | 111 | **m11**: 16 B head `{u64 exponent, u64 count}`, then `count` u64 anchors; `exponent` = log2(stride) default 6 (supported 4..=10), `count=ceil(R/2^exp)` | for each run index `k` with `k % 2^exp == 0`, anchor = **run tail position `t`** (raw SA position of last row of run k); derived from ordered rows/run-former |
| 12 | 112 | **m12**: 64 B head `{u64 stride=1024, u64 cnt=ceil(R/1024), u64 runs=R, u64 n, u64 L2=65536, u64 l2=ceil(R/65536), u64 l2_off=64, u64 l1_off=64+8*l2}`; then `l2` u64 cells (`runStart[j*64]`), then `cnt` u64 run-start rows (`row of run j*1024`); member count=cnt | run-start rows = cumulative sum of run lengths (`row` before run); derived from run lengths in order |
| 13 | 115 | **m13**: 72 B head `{u64 OCC=256, u64 GAP=1024, u64 nsym=256, u64 L2=512, u64 total, u64 row=n, u64 runs=R, u64 entoff, u64 l2off}`; 256 u64 counts; 257 u64 offsets; l2 cells 16 B `(cum,run)` every 512 entries per symbol; entries 24 B `(cum:u64, run:u64, stride:u64)`; member count=total | sampling `if occ[c]%256==0 || k-lastSample[c]>=1024`: `cum`=rows of c before run, `run`=k, `stride`=occurrence delta to next sample (writer's uint16 widened; last closed at `write`); derived from ordered run stream `(c,len,k)` |
| 14 | 117 (optional) | **m14**: 40 B head, blocks of 1024 run LCPs, trailing 16 B/block directory; `lcpRuns[i]=top_lcp` of run i | exact run-head LCP (`top`); **not present in current pinned range-native v10**; adding sets flag 128 and changes pins — do not emit unless new pin authorized |
| 15 | 15 | **m15**: 48 B head `{XDOCST01, u32 ver=1, u32 stride=64, u64 doc_count, u64 text_len=n-1, u64 sample_count=ceil(D/64), u64 gaps_bytes}`, sample u64 absolutes, sample u32 gap offsets, LEB128 gaps (first 0 then positive), pad to 8; directory count=D | adapter doc map (XSEP); text_len/n tie; not suffix-order derived. `docstarts::encode`. |
| 16 | 16 (optional) | **m16** names: u64 count, count+1 u64 offsets, name bytes, 8-pad | adapter names.tsv; not suffix-order derived |
| 20 | 20 | **m20**: 192 B head (version 3, depth 8, min_support 1000, n, corpus_len, nodes, edges, docs_min_support 1000, 10 section offsets, root, source, source_mem, boundary_aware=1); packed columns nfixed/nedge/ncount/ecode/echild/ecount/dndocs/dtop/dfirst/dids; member dir count `n-1` | rank-ordered **first 9 Q bytes + LCP hint** (`feed_with_lcp`) and NO-CROSS `(doc,avail)`; node counts exact, child histograms exact including below-support children, child codes 9-bit (`0=END`, `1+byte`), doc summaries exact ≤8 ids else HLL; not derivable from BWT alone |

**Cross-cutting exact state/prefix details:**

- **Run structure**: `NRun{c,len,h,t}` plus `topLcp` (LCP at head row with previous rank)
  and `interiorMin` (min LCP over rows after head within the run). Run boundaries are
  exactly `pred` changes in ascending rank. m1 uses `(c,len)`; m11 uses `tail t` at run
  grid; m12 uses run-start rows; m13 uses per-symbol occurrence/cum; χ uses all six
  fields per run; m14 uses `topLcp`.
- **χ state**: `rr_len[256]` int64 init -1, `rr_pos[256]`, `rr_act[256]`, `m=IINF`,
  `p=-1`, `p_sa_last=0`, `previous_interior=INF`, `first=true`; transition/witness rules
  in Key Code §3 above; emission sorted ascending; EF width/highbits rules exact.
- **m1/m11/m12/m13/m15 sample schedules are distinct**: XSTK3 row samples every 64 rows
  (`(p+1)%n`); SXI2 m11 every 64 **runs** (raw run-tail `t`); m12 every 1024 runs (row);
  m13 per-symbol `occ%256` or gap 1024 runs; m15 every 64 docs. Do not conflate them.
- **9-bit fields**: row43 `tag&511` `b∈0..=256`; m20 edge code (0=END, 1+byte);
  PFP END/byte digits and S3 `stage0` bucket `1+(s>>8)`; 9-bit branch/run classification.
- **9-byte fields**: XSBAND01 header carries 9 previous prefix bytes at `[9..18)`; m20
  reads up to `depth+1=9` bytes; `m20::carry` requests missing `m-min(h,9)` bytes.
- **m15/m20**: m20 uses the same doc starts as m15; `text_len = n-1`; m20 member count
  is `n-1` (directory) while its head `n` comes from the builder (`finish(rows, corpus_len)`).

### 5.6 Thin SXI2 serializer/qlite adapter contract

**Recommended implementation (least risk, pins by construction): reuse the existing
byte writer as the adapter; do not reimplement SXI2 member encoding.**

- `Sxi2RowBridgeSink: OrderedRecordSink`:
  - consumes `OrderedRow{rank,p,lcp,pred}` chunks from S3's rank merge;
  - emits row43 `Frame{pos:u32, lcp:u32, tag:u32}` in the exact `finiteemit::row`
    format: `tag = 0x80000000 | (lcp>>32)<<20 | (p>>32)<<9 | b`, with
    `b = pred==0 ? 256 : inverse_code_map[pred]` (present-byte inverse of `m7`);
  - for m20 prefix supply, choose exactly one adapter mode (declared, not a runtime
    ordering switch):
    * `m20::carry` mode (preferred): pass the `(p,h)` row stream to the existing
      `m20::carry` bucketed prefix request/answer path (`build_pfp/m20.rs:290-430`) with
      `Prefix::Raw` over raw or `Prefix::Types` from PFP columns; no 9-byte spool column;
    * `sideband` mode: emit `XSBAND01` header/missing-byte delta into a bounded pipe and
      use the existing `m20::sideband` decoder (`build_pfp/m20.rs:463-612`); requires
      `prefix_len=9` in the GOR projection. Either mode feeds the same
      `ctx::Builder::feed_with_lcp` and must produce byte-identical m20.
  - drive the existing single-stream/fragment writer (`finish_row_stream` in
    `stream_finish.hpp:1095-1560`, or `range_finish.hpp`/`xsa_finish` ranges) with
    `CorpusCodes` from the raw byte histogram and `sa_stride` exponent 6. The existing
    code performs `RunScanner`, `Blocks` m1, `StreamRunIndex` m12/m13, `Blocks::sparse`
    m11, `SweepImpl` χ/m5, `ContainerOut` envelope/flags.
  - m15 from `docstarts::encode` over XSEP starts (`text_len = raw_len`); m20 from
    `ctx::Builder` with `Builder::new(8,1000,1000)`, `set_boundary_aware()`,
    `set_source(SOURCE_IN_BUILD,0)`; optional m16 from `names.tsv`.
  - **Boundedness requirement at scale**: do not use the accumulator-heavy single-stream
    `StreamRunIndex` (holds the full m13/m12/m11 vectors, ~20 GB at 100 GB, ~O(R) RAM)
    for the Pile; reuse the existing per-range `Frag`/`GroupCarry`/chi-only writer and
    streaming assembly (`range_fragment.cpp` / `range_finish.hpp`) or add bounded member
    spool writers for m11/m12/m13/m1. The single-stream path is acceptable for
    fixture/100 MB exactness proof only if its RAM is within the declared grant.
  - qlite (`qlite.rs`) requires no code change for a byte-identical container; the
    adapter must satisfy its open-time checks: header/directory/CRC, member set/flags,
    m1 codec 116, m12/m13/m11 headers, m15 presence, m20 version/boundary_aware, m5 EF.
- If a Rust-only serializer is required instead, port `Blocks`/`StreamRunIndex`/
  `SweepImpl`/`ContainerOut` field-for-field from `stream_finish.hpp`,
  `stream_run_index.hpp`, `xsa_finish.cpp` and gate against the exact byte pins; this is
  higher risk and is not the recommended first path.
- No new container version, magic, member, flag, or orientation id is added by the
  adapter. m14 is not emitted for the pinned v10 product (flag 128 absent).

### 5.7 XSTK3 adapter parity contract

- XSTK3 consumes the same ordering core with the **minimal projection**
  (`need_p=false, need_lcp=false, prefix_len=0`): per-row `pred` and the existing
  `XGSA3` samples at `r % 64 == 0` = `(p+1)%n`, counts, packed BWT, BWT SHA.
- After merge, S4/S5 are unchanged: `finish_global_index` builds the wavelet/C table
  and verifies decoded BWT; `write_xstk3_file` writes docs/C/wavelet/SA + manifest.
- Token parity pins (must not change): A3 logical
  `48ae06cbe8a5886e28e50bc0876d741012e691c593c0ed499cfc977890e3399b`; 100 MB logical
  `06529f021f3ae45954a2172c463c51d1a8119a9b52fa0c66ae3d9170021c82e6` (62,090,824 B);
  1 GB logical `19674e31ef9744c80ebcffaea3e043d522f1a519e0123f6b6e0c075d08c3f0a2`
  (616,934,176 B); 10 GB logical
  `2238fa53ad6296dc20c76985a9a5116ced7c92dc89c1d28c5dc1a2f65a43bd21` (6,200,800,816 B).
  Any extra column or handoff change for token is a defect.

### 5.8 Failure/refusal contract

- Preserve existing S3 refusals (`TOKEN_SPACE_EXPANSION_ORDER_INVALID`,
  `TOKEN_INDEX_C_TABLE_MISMATCH`, `TOKEN_INDEX_SA_SAMPLE_OUT_OF_RANGE`,
  `TOKEN_SPACE_EXPANSION_CREDIT_REFUSED`) and add named adapter refusals for:
  - hole/overlap in ordered record rank stream (`ORDERED_RECORD_RANK_INVALID`);
  - `p` duplicate/out-of-range or LCP over `n-max(p_prev,p)` (`ORDERED_RECORD_POSITION_INVALID`);
  - prefix sideband decode mismatch (`SXI2_SIDEBAND_INVALID`);
  - m20 boundary/prefix mismatch (`SXI2_M20_INVALID`);
  - raw-Q code-map contains an END/unmapped byte (`SYMBOL_BOUNDARY_INVALID`);
  - byte pin mismatch (`SXI2_PIN_MISMATCH`) at gate/publication;
  - no silent fallback, sampling, or alternate ordering path.

### 5.9 Performance / disk implications (honest, denominator on every number)

- **Token (unchanged projection)**: S3-LAYERFLAT ledger is exactly tested at 100 GB
  `380,935,624,055 B` and 1 TB `3,801,851,229,466 B` (`bounded.rs:1283-1330`,
  W13 receipt). Token 10 GB build: 2,946 s wall (loadavg 58–190), 20,336 s user,
  2,729 s sys, scratch allocated peak 36.8 GB (W13). No new bytes for token.
- **Byte SXI2 requirements vs current producer**:
  - Current pinned 100 GB container: `n=100,000,000,001`, `r=31,381,597,694`, chi
    `24,185,339,204`, m1 29,738,280,736 B, m5 12,194,502,226 B, m11 3,922,699,728 B
    (r/64), m12 248,999,568 B, m13 20,736,537,752 B, m15 36,165,080 B (16,119,767
    docs), m20 2,269,656,072 B; scratch used **100.4 GB (1.0× corpus)**; emission
    ~7.4 h at ~3.75 M rows/s; total 32,332 s on 32 cores (parse adopted; +68 min cold).
  - Generic GOR for byte needs at least per-row `p` + exact `lcp` (+ `pred` already
    present): `p` packed at 43 bits = 5.375–6 B/row; `lcp` 1–6 B/row (varint average
    corpus-dependent, worst fixed 6); `pred` 1 B/row → **~8–13 B/row** spool, plus
    optional prefix delta `m-min(h,9)` bytes/row (≤9). Run-aggregate projection
    (per-run 24 B `c,len,h,t,top,interior` at R=0.314n) is ~7.5 B/row and still needs
    per-row `(p,lcp)` or equivalent for m20. At 100 GB (`n=1e11`) the ordered spool is
    **~0.8–1.3 TB**, plus active route ~8 B/active record (≤0.8 TB) and PFP columns
    ~75 GB → S3 scratch ~**1.7–2.2 TB**, ~17–22× the current 100.4 GB. At 1 TB Pile
    (n≈1.31e12) ~**10–17 TB** vs `TAPE_VISION` peak-disc ~3.5 TB → S0 would refuse on
    the Pile disk; this is the single largest blocker to a byte product switch.
  - CPU: W13 token 10 GB (n≈2.456e9) used ~23,065 s total CPU across the whole build.
    Scaling the S3 kernel to byte 100 GB n=1e11 (~40.7×) is a multi-CPU-day range;
    on 256 cores it is hours, on 32 cores it is comparable to or larger than the current
    9 h byte build. This is a projection, not a measured claim; measure at 100 MB/1 GB/
    10 GB before any launch decision.
  - I/O: ordered spool writes are sequential per leaf/merge (no random page writes),
    but the extra ~1 TB at 100 GB must be written and read; external merge reads are
    bounded per-spool. LCP's Q reads and m20 prefix bucket walks must be audited under
    MACHINE_LAW (page-touch counts in receipt).
  - Chi: exact χ requires the full ordered run stream; parallel byte emission currently
    uses range fragments + carry and 4 encoders (~2.55× at 10 GB, C=4). A single
    sequential generic serializer loses that parallel concurrency; retaining it needs
    `GroupCarry`/range fragmentation over the GOR run stream.
  - m20: `ctx::Builder::finish` allocates the member payload in RAM (~2.27 GB at 100 GB;
    ~30 GB at Pile); bounded product must keep the existing range-window/fold/spill
    path, not the single-pass full member vector.

### 5.10 Staged exact-pin validation gates

No stage is executed by this design lane. Each stage is one writer, no product
default change until Stage 4 decision, historical receipts untouched.

**Absolute byte pins (must stay exact; no regeneration):**

- 100 MB: `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`, 91,598,584 B
- 1 GB: `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`, 846,903,896 B
- 10 GB: `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`
- 100 GB: `312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542`
  (only in its separately authorized gate)

**Stage 0 — baseline and contract registration (read-only):**

- Record base commit, W13 token pins, byte pins, `cargo test` baseline (W13: 243
  passed / same 5 pre-existing failures / 2 ignored),
  `gates/path_unification_guard.py --report` baseline (`i=134, ii=148, iii=370,
  unregistered=0`), exact S3 projection tests.
- Gate: doc/contract added; no product source/default change.

**Stage 1 — generic ordered-record sink + LCP (Rust `symbol_expansion.rs`):**

- Add `RecordProjection`, `OrderedRow`, `OrderedRecordSink`, optional spool columns
  (`pos`,`lcp`,`prefix`), LCP-producing leaf order + boundary LCP, `flat_emit_spools`
  sink dispatch, minimal projection preserving XSTK3 output byte-for-byte.
- Unit/oracle tests: naive token virtual-END suffix + LCP oracle on small fixture;
  remove-any-leaf boundary cases; permutation/rank/hole/sample checks; projection-minimal
  equality to pre-change BWT/samples/counts/digest; failure injection for bad lcp/rank.
- Exit gates: `cargo test --release --locked --bin xsa` same baseline/no new failures;
  XSTK3 A3 `48ae06cb…`, 100 MB `06529f02…`, 1 GB `19674e31…`, 10 GB `2238fa53…` exact;
  `python3 xsa/tests/pfp_byte_chain.py xsa/target/release/xsa` PASS;
  `python3 xsa/tests/build_pfp_resume.py xsa/target/release/xsa` PASS;
  `python3 xsa/tests/token_prefix_limit.py xsa/target/release/xsa` PASS.

**Stage 2 — no-copy byte raw/Q front end + byte S3 oracle:**

- Add `QSource::Raw`, disk-backed byte `SymbolTape`, byte `DocumentTable`/Docs wiring,
  `pfp_parse` raw-Q input parity (or rejected alternative documented), byte S3-LAYERFLAT
  all-N order+LCP oracle test (currently missing; `symbol_boundary.rs:867-926` only
  tests `expand_owned_offsets`).
- Gate: `pfp_parse` columns byte-identical to `Q.ids` path; byte S3 order+LCP equal to
  direct suffix oracle on 1,000,003-byte fixture (and small `byte_fixture`); no `Q.ids`
  copy created in the raw path; `cargo test` baseline; no product default change.

**Stage 3 — SXI2 adapter over GOR (thin serializer; no product switch):**

- Implement `Sxi2RowBridgeSink` + run-former/bridge (or reuse C++ row43 path) and
  `m20::carry` wiring; fixture: generic-path container byte-identical (`cmp`) to the
  current `pfp_rows`-path container on deterministic small corpora; member-by-member
  equality for m1/m4/m5/m7/m10/m11/m12/m13/m15/m20.
- Gate: byte 100 MB pin `ee8d83b1…` (91,598,584 B) exact; byte 1 GB pin `5aa10bac…`
  (846,903,896 B) exact; 10 GB pin `5f133df3…` exact in its authorized gate; 100 GB pin
  `/312958d1…` only in separately authorized gate; `range_fragment.py`/`build_pfp.py`/
  `range_fragment_cancel.py` exact; qlite/query outputs unchanged; MACHINE_LAW audit and
  S0/S3 ledger numbers recorded in receipt.

**Stage 4 — resource/guard/switch decision:**

- Update `docs/resource-policy.md` + `bounded.rs` ledger/telemetry for byte projection
  (keep token exact assertions passing); record wall/RSS/scratch/page-touch at 100 MB/
  1 GB/10 GB vs current range-native; `gates/path_unification_guard.py` class-iii
  370/370 exact, new modules 0 class-iii, no new alternate route names; operator
  decision whether byte default switches or generic path remains a validated lab.
  Pile/100 GB promotion requires an explicit disk-fit plan showing the ordered-record
  scratch fits the declared Pile budget (currently it does not at ~10–17 TB vs ~3.5 TB).

### 5.11 Worker plan (suggested lanes, one writer each)

| Lane | Files (primary) | Deliverable | Hard gate |
|---|---|---|---|
| **W14-D1** generic ordered-record sink + LCP | `xsa/src/symbol_expansion.rs` (leaf sort/spool/merge), optional new `ordered_sink` types in same module | GOR v1 columns `pos/lcp/(prefix)`, sink API, LCP-producing sort/boundary lcp, oracle/unit tests, minimal projection byte-identical | XSTK3 pins exact + `cargo test` baseline + byte-chain/resume tests |
| **W14-D2** no-copy byte raw/Q frontend | `xsa/src/symbol_expansion.rs` (`QSource::Raw`, byte `SymbolTape`), `xsa/src/symbol_boundary.rs` (disk byte tape/DocumentTable), `xsa/src/build_pfp.rs` (`run_pfp_chain` Q input), `xsa/runtime/pfp/parse.cpp` (raw-Q input mode or parity adapter), `xsa/src/bounded.rs` (ledger telemetry) | raw-backed Q without Q.ids copy; PFP chain parity; byte S3 all-N order+LCP oracle | fixture oracle, parse-column SHA parity, no extra raw-sized copy, no product switch |
| **W14-D3** SXI2 adapter / thin serializer | `xsa/src/build_pfp/m20.rs` (`carry` wiring), `build_pfp.rs` adapter driver, C++ `stream_finish.hpp`/`xsa_finish.cpp`/`range_fragment.cpp` only if exposing library path; qlite untouched | `Sxi2RowBridgeSink`, run-former or row43 bridge, m20 carry/sideband, member/container parity | small fixture `cmp`; 100 MB `ee8d83b1…`, 1 GB `5aa10bac…`; 10 GB `5f133df3…` exact |
| **W14-D4** resource/guard/perf/decision | `docs/resource-policy.md`, `xsa/src/bounded.rs` tests/telemetry, gate receipts, `gates/path_unification_guard.py` report | ledger/ledger-test update (token assertions unchanged), MACHINE_LAW audit, wall/RSS/scratch measurements, switch recommendation | guard 370/370 exact/new 0; S0 projections; operator decision; 100 GB separate authorization |

Estimated effort (one writer per lane, expert familiarity assumed): D1 8–12 days, D2
6–10 days, D3 8–12 days, D4 4–6 days; integration/100 GB gate separately days of compute.
This is a multi-week program, not a one-day patch.

### 5.12 Open decisions / risks / honest blockers

1. **Disk budget (blocker for Pile/byte product switch):** carrying rank-ordered
   `p`+`lcp`+`pred` in S3 leaf spools costs ~8–13 B/row (≈0.8–1.3 TB at 100 GB,
   ≈10–17 TB at Pile). The current byte producer uses ~1.0× corpus scratch (100.4 GB
   at 100 GB) and the `TAPE_VISION` Pile peak-disc target is ~3.5 TB. A compact
   run-aggregate + leaf-partial m20 design is not yet proven and may still be
   ~6–8 B/row because R≈0.314n. Operator must decide whether byte-on-generic is a
   lab/100 MB–10 GB proof only or whether a new compact ordered-record projection is
   required before Pile.
2. **LCP cost/worst case:** exact LCP via Q comparisons is O(sum of adjacent LCPs),
   worst-case O(n²) on periodic text; boundary LCP for singleton leaves can be one LCE
   per row unless structural split-depth shortcuts are used; Q page-touch audit needed.
   Kasai-style O(n) PLCP would need an inverse permutation, conflicting with the bounded
   S3 memory model; if required, it is a separate design.
3. **m20 prefix/NO-CROSS:** `m20::carry` is an existing prototype, currently refused on
   raw builds (`XSA_M20_LOOKUPS` rule) and its bucket workspace is `max(64 KiB, n/256)`;
   must prove exactness and bounded resident memory at 100 GB/Pile, including virtual
   END row (rem=0), doc-end clamp, empty/duplicate docs, and m20 `boundary_aware=1`.
4. **χ exactness/parallelism:** `SweepImpl` state cannot be compressed; parallel byte
   emission relies on range fragments + `GroupCarry` and 4 encoders. A single sequential
   generic serializer may become the wall-time tail and lose the 2.55–5.3× encoder gain.
5. **Byte pins are whole-file SHA256:** any difference in member order, padding, flags,
   m7, m11/m12/m13 sampling, clamp order, or m20 fold changes pins. Reuse the existing C++
   writer where possible; do not add m14 (flag 128) or change m16 presence for pinned
   containers.
6. **Orientation/coordinate confusion:** token `Q` positions are reversed-content
   coordinates and `SA_R=(p+1)%n`; byte `Q` positions are raw offsets with END at `n-1`;
   `pred`/row-tag `b`/m1 `c`/m7 mapping/END sentinel (256 vs 0) must be tested together.
   `DocumentTable` coordinates differ (token content ordinals vs byte raw offsets).
7. **PFP raw-Q parity:** `pfp_parse` raw mode must produce exactly the columns/census of
   `pfp_parse ids` on the same Q, or S3 order/LCP diverges; gate on column SHA equality
   before any ordering comparison.
8. **Ledger/resource-policy tests:** `bounded.rs` has exact S3 projection assertions
   (`380,935,624,055 B` at 100 GB, 1 TB values); a byte projection change must not alter
   token assertions or must be adapter-scoped with updated policy/tests; S0 free-space
   refusal must show the numbers at Pile.
9. **Guard/charter:** new modules/alternate paths must not add class-iii hits; the
   declared adapter seam must be registered (W104 narrow exception unchanged/not
   broadened); no env product switch.
10. **Effort risk:** 4–7 weeks for D1–D4 plus compute gates; 10 GB/100 GB byte and Pile
    runs are separately authorized; design lane must not build or mutate product files.

## Start Here

Open `xsa/src/symbol_expansion.rs` at `FlatLayerSpool` (lines 6684–6823), then
`flat_leaf_multi`/`flat_emit_leaf_from_order` (6875–7005), `flat_emit_spools` (10236–10454),
and `expand_streaming_impl_with_opts` (10588–10782). Those are the exact current
emit/spool boundaries where the optional `pos`/`lcp` columns and
`OrderedRecordSink`/`RecordProjection` hook in without changing the token projection.
Read them alongside `xsa/runtime/rolling/finite_emit_rows.hpp:39-42`,
`xsa/runtime/bit6/stream_finish.hpp:317-430,647-700,1095-1560`,
`xsa/runtime/bit6/xsa_finish.cpp:2480-2770`, and `xsa/src/ctx.rs:764-1060` to see every
SXI2 consumer of the ordered stream. Then verify the byte orientation/boundary rules
against `xsa/src/symbol_boundary.rs:599-660` and `xsa/src/build_pfp/m20.rs:227-430`.

```acceptance-report
{
  "criteriaSatisfied": [
    {
      "id": "criterion-1",
      "status": "satisfied",
      "evidence": "Read all task-listed docs and source files; enumerated every SXI2 v10 field/member derived from suffix order/LCP/chi/m20/m1/m11/m12/m13/m15 with exact layouts and 9-bit/9-byte prefix, chi-state, run, sample and NO-CROSS rules; specified bounded GOR v1 schema/invariants, missing primitives M1-M12, no-copy raw/Q source, LCP boundedness, disk/performance projections, staged exact-pin gates and worker plan; wrote artifact to the authoritative output path without modifying product files."
    }
  ],
  "changedFiles": [
    "/home/erikg/.pi/agent/sessions/--home-erikg-sxgc--/subagent-artifacts/outputs/edc6b4ef-5212-47cb-b9c3-f4564f55c154/task-4.md"
  ],
  "testsAddedOrUpdated": [],
  "commandsRun": [
    {
      "command": "find ... task-provided docs and source roots; wc -l target files; git log/show",
      "result": "passed",
      "summary": "located all required docs/source and current W13 S3/XSTK3 baseline commits"
    },
    {
      "command": "targeted grep/sed reads of symbol_expansion.rs, symbol_boundary.rs, build_pfp.rs, range_fragment.{rs,cpp}, rows.cpp, stream_finish.hpp, stream_run_index.hpp, xsa_finish.cpp, qlite.rs, sxi2.rs, ctx.rs, docstarts.rs, bounded.rs, build_pfp/m20.rs",
      "result": "passed",
      "summary": "verified exact layouts, line ranges, pins, ledgers and producer/writer data flow (read-only inspection)"
    }
  ],
  "validationOutput": [
    "No heavy builds run (design-only). Exact pins/values verified from docs and receipts: byte 100 MB ee8d83b1... 91,598,584 B; 1 GB 5aa10bac... 846,903,896 B; 10 GB 5f133df3...; 100 GB 312958d1...; XSTK3 A3 48ae06cb...; 100 MB 06529f02...; 1 GB 19674e31...; 10 GB 2238fa53..."
  ],
  "residualRisks": [
    "Byte SXI2 on S3-LAYERFLAT requires per-row p/lcp/pred (~8-13 B/row) spool, ~0.8-1.3 TB at 100 GB and ~10-17 TB at the 1.31 TB Pile, exceeding the ~3.5 TB TAPE_VISION peak-disc budget; this blocks a byte product switch at Pile until a compact projection is proven.",
    "Exact LCP via Q comparisons is O(sum of adjacent LCPs), worst-case O(n^2) on periodic text, and boundary LCP for singleton leaves can add one LCE per row unless structural split-depth shortcuts are implemented.",
    "m20 needs exact 9-byte prefix/NO-CROSS inputs; m20::carry is an existing prototype with n/256-sized bucket workspace and must be validated at scale; prefix sideband spooling is 9-min(h,9) B/row if used instead.",
    "Chi exact state (rr_len/rr_pos/rr_act 256 entries plus scalars) cannot be summarized; generic sequential serializer may lose the current parallel fragment/4-encoder emission advantage unless carry/fragment machinery is reused.",
    "Byte pins are whole-file SHA256; any member order, padding, flags, m14/m16, m11/m12/m13 sampling, m7 or m20-fold difference changes pins. Token parity pins must remain exact with the minimal projection.",
    "No-copy byte raw/Q requires a new pfp_parse raw-Q input mode and disk-backed ByteVirtualEnd SymbolTape/DocumentTable; a 1 B/byte Q.ids copy is 1.0x raw scratch and should be rejected for Pile.",
    "Orientation/coordinate and code-sentinel confusion (token reversed Q vs byte forward Q; row-tag b=256 END sentinel vs engine END 0; token content ordinals vs byte offsets) remains a correctness hazard requiring mixed-alphabet/oracle tests.",
    "Effort 4-7 weeks across D1-D4 plus separately authorized 10/100 GB gates; resource-policy/bounded exact-ledger tests and guard baseline must be maintained."
  ],
  "noStagedFiles": true,
  "diffSummary": "Read-only design contract; no product files modified. Wrote the W14-D specification/worker plan to the configured subagent artifact path.",
  "reviewFindings": [
    "no blockers for the design deliverable; the byte-on-S3 Pile disk amplification is the principal product-switch blocker and is documented with numbers and mitigation/decision points"
  ],
  "manualNotes": "Deliverable is design-only per task: exact SXI2 v10 field/member enumeration, missing S3 primitives M1-M12, bounded GOR v1 contract, LCP/predecessor boundedness, no-copy raw/Q design, performance/disk projections, staged exact-pin gates and W14-D1..D4 worker plan. No product files touched, no heavy builds run."
}
```
