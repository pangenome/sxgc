# W14-C: byte front-end adapter on the generic symbol machine (lab + design)

**Status:** lab front-end adapter, prototype no-copy Q source, and design memo.
**Base:** main `78345c57` (`receipt: W13 S3-LAYERFLAT root/merge/route
compaction optimizations`). Isolated worktree; one writer.
**Scope:** build and verify the byte virtual-END adapter on the existing generic
`SymbolTape` / `DocumentTable` / recursive PFP / S3-LAYERFLAT / S4 global-index
machine, and document the no-copy product Q source and the exact SXI2 v10
ordered-record requirements. **No product byte path, default, flag, or pin is
changed.** The product byte build remains `build_pfp` + range-native/SXI2 v10;
the token XSTK3 path is untouched.

## 1. Canonical byte virtual-END contract

For a nonempty raw byte text `T` of length `L`, an XSEP v1 document-start map
covering at least `[0,L)`, and one raw byte value `e` absent from `T`:

```text
present raw byte values, ascending raw order -> dense content codes 1..=h
virtual END                                  -> symbol 0 (below every raw byte)
T_codes = [code(T[0]), ..., code(T[L-1])]    (length L)
S       = reverse(T_codes) ++ [END]          (length L+1)
Q       = rotate_left(reverse(S), 1)
        = T_codes ++ [END]                   (length L+1)
```

`S` is the lab adapter presentation; the generic engine fixed rule
`Q = rotate_left(reverse(S), 1)` therefore expands the **canonical forward byte
suffix order** of `T ++ [END]`. No `SEP` and no `TERM` symbol is inserted into
`S`/`Q`; `Q[L]` is the single virtual END. `DocumentTable` ranges are contiguous
nonempty raw byte extents tiling `[0,L)`; the virtual END position `L` is
outside every document.

The dense present-byte map is an order embedding of raw byte order. The SXI2
`CorpusCodes` map assigns the same present bytes the same codes `1..=h`, assigns
absent bytes unused codes above `h`, and sets code `0` to the BWT END sentinel
(`256` in row43 predecessor bytes). Therefore:

- the generic suffix order over `Q` is the raw canonical byte suffix order,
  independent of absent-byte code assignment and of the choice of `e` among
  absent bytes;
- the generic BWT code sequence is the SXI2 m1 run-code sequence;
- the raw predecessor byte for the row at suffix position `p` is `256` when
  `p == 0`, else `T[p-1]` (so the END row `p = L` gets `T[L-1]`);
- XSEP document starts only clamp context/query (NO-CROSS); they never split
  suffixes, clip LCPs, or enter suffix order.

`xsep_byte_document_starts` validates XSEP v1 fail-closed (magic/version, stride
`1..=4096`, doc count, layout, base 0, monotone nonzero deltas, anchors, starts
below the map's `corpus_bytes`) and truncates a covering map at the raw prefix:
starts at or past `L` end this text's document set. Empty raw text, empty or
malformed XSEP, a raw byte selected as END that occurs in `T`, and an all-256
present alphabet are refused by name (`SYMBOL_BOUNDARY_INVALID`).

### 1.1 Lab adapter API and `DocumentTable`

- `ByteVirtualEndCodeMap::{from_raw, from_present, code, raw,
  predecessor_raw}` owns the present-byte <-> dense-code mapping.
- `xsep_byte_document_starts(xsep, corpus_len)` is the Result-returning XSEP v1
  prefix decoder for the lab adapter.
- `byte_virtual_end_tape_from_xsep(raw, xsep, unused_end_byte)` builds the
  lab `SymbolTape` and `DocumentTable` with zero SEP/TERM insertions.
- `DocumentTable::contains_interval(pos, depth)` and
  `clamp_document_context(pos, depth)` are the shared NO-CROSS helpers:
  an interval is valid only when it lies wholly inside one document; the virtual
  END position is outside every document and depth 0 is not an occurrence.

## 2. Verification on the full generic pipeline

New tests in `xsa/src/symbol_boundary.rs` (`#[cfg(test)] mod tests`), all using
an independent raw-byte suffix oracle (raw byte `b` -> `b+1`, virtual END ->
`0`, direct prefix-doubling cyclic order with unique minimum END at the end;
validated against a naive suffix sort on a tiny vector) and independent SXI2
expected BWT/predecessor/SA-sample calculations:

- `byte_virtual_end_xsep_contract_and_missing_byte_edges_are_explicit` —
  empty raw/empty XSEP/malformed XSEP/covering-map truncation; sparse present
  bytes with absent-byte values unassigned; raw byte `0` encoded as code `1`,
  never END; two different absent END-byte choices produce identical `Q`;
  present-byte-as-END and all-256-present refusals; empty/duplicate/reversed byte
  document extents refused.
- `byte_virtual_end_full_generic_index_matches_direct_oracle` — 32,768-byte
  sparse fixture, covering XSEP, 6 documents with a one-byte document; runs the
  full generic `run_pfp_chain` + `expand_owned_offsets` all-`L+1` order check and
  `build_generic_global_index` (PFP chain + S3-LAYERFLAT expansion + S4
  wavelet/C/SA/samples). Checks:
  - all `L+1` positions equal the independent raw oracle; row 0 is the virtual
    END row at `p=L`;
  - the wavelet member decoded with `WaveletGlobal::access` over all `L+1` rows
    equals the independent BWT codes; `bwt_sha256` equals SHA-256 of the oracle
    BWT u32-LE stream;
  - every decoded predecessor byte equals `raw[p-1]` or `256` at `p=0`;
  - C table (`sigma+1 = 257`) equals oracle frequencies with `C[1]-C[0] == 1`
    and `C[256] == L+1`;
  - XGSA3 SA-sample bytes equal `(SA[64k]+1) mod (L+1)` for every sampled rank;
  - the wavelet member bytes equal the independent in-memory
    `WaveletGlobal::build` over the oracle BWT;
  - execution-range invariance: `exec_range_ranks=4096` gives identical C table,
    BWT digest, wavelet bytes, and SA-sample bytes as the whole range.
- `byte_virtual_end_missing_byte_and_tiny_fixtures_match_direct_oracle` —
  dense 255-present-byte fixture (only `0xff` absent, raw byte `0` present),
  single-byte raw `[0x00]`, all-identical 317-byte raw with 3 documents, and a
  prefix-heavy sparse fixture; each runs the same all-N order/BWT/C/wavelet/SA
  oracle checks.
- `byte_virtual_end_document_context_is_no_cross_and_order_independent` —
  repeated pattern fixture with two different XSEP document partitions. Both
  builds produce identical BWT/C/wavelet/SA members (documents do not affect
  suffix order); NO-CROSS valid occurrence count equals an independent
  per-document scan and is strictly below the raw count because the fixture has
  cross-boundary pseudo-occurrences; `locate`, `contains_interval`,
  `clamp_document_context`, document ends, and the virtual END position are
  checked.
- `byte_virtual_end_no_copy_raw_q_source_matches_tape_and_is_bounded` — the
  `ByteVirtualEndRawQ` prototype (slice- and file-backed) equals the lab tape
  `Q` at every index and across block-spanning `fill` windows, matches all
  predecessor codes/raw bytes, serves `fill_raw` context bytes, reads each raw
  block once in sequential order, keeps `resident_bytes()` fixed independent of
  raw length, and serves a fit-in-cache second pass without rereading.

The pre-existing
`byte_virtual_end_generic_order_matches_direct_suffix_oracle` 1,000,003-byte
all-N order test remains exact.

### 2.1 Generic wavelet reader fix found by the byte full-index path

`WaveletGlobal::{from_member, from_file_region, to_member}` hard-coded the
17-level token wavelet header size (`168 = 32 + 8*17`). The streaming writer
already writes the generic header size `32 + 8*levels`; byte virtual-END uses
`levels = 8` (header `96`), so the old reader/`to_member` could not read a byte
wavelet member. They now compute `32 + 8*levels` from the member header. For the
17-level token alphabet this is byte-identical to the old offset/length
(`32 + 8*17 = 168`); token tests remain exact. No product byte path uses this
module, and no token format bytes change.

## 3. No-copy Q source representation for product byte 100 GB / 1 TB

### 3.1 Why the lab tape and a Q.ids column do not scale

- `byte_virtual_end_tape` materializes `S` as `Vec<u32>` for the lab fixture:
  `4*(L+1)` bytes. At 100 GB that is ~400 GB RAM; at 1 TB ~4 TB — forbidden by
  `NO STORED BYTES` / the one-mode law.
- Streaming a `Q.ids` `XSCIDS01` column for byte virtual-END uses width
  `width_for(255) = 1 B/symbol` (`L` bytes plus a 64 B header): a second full
  copy of the raw text on disk (100 GB at 100 GB, 1 TB at 1 TB). The token path's
  4 B/symbol column is ~98 GB at the 100 GB token projection and ~980 GB at the
  1 TB projection (wave-2 S3 audit), showing the generic cost of a materialized
  Q column. The raw corpus already is the only text copy and is immutable.

### 3.2 Representation

`ByteVirtualEndRawQ<'a>` in `xsa/src/symbol_boundary.rs` prototypes the product
form:

```text
backing   = borrowed raw slice (lab) OR open immutable raw File (product)
raw_len   = L
map       = ByteVirtualEndCodeMap (256 B code table + 256 B reverse + counters)
cache     = fixed 16 x 4096 B direct-mapped raw block cache (file form)
Q(i)      = 0 if i == L
          = map.code(raw[i]) otherwise              (no stored Q vector/file)
```

Required operations and their product meaning:

- `get(i)` / `fill(start, out)`: generic `QSource`/`QCursor` access. `Q` index
  `i` maps to raw storage offset `i`, so ascending-`Q` sweeps (the S3-LAYERFLAT
  layer-synchronous p-ordered sweep, `Q[p+depth]` and `Q[p-1]` lookback, BWT
  predecessor emission) read the raw file in forward storage order through one
  bounded block cache. There is no `Q.ids` write/read pass and no whole-file
  Q/wcap mapping.
- `bwt_predecessor_code(p)` / `predecessor_raw_byte(p)`: exact SXI2 row-43
  predecessor (`0`/`256` at `p=0`, `code(T[p-1])`/`T[p-1]` otherwise; END row
  `p=L` gets `T[L-1]`).
- `fill_raw(start, out)`: the same bounded cache provides the exact 9-byte
  LCP-delta sideband/context lookahead bytes for `m20`; no separate text map or
  random `text.at` path is required.
- One sequential present-byte scan (`1 MiB` bounded buffer) derives the map; no
  raw copy is retained. The map is 512 B plus counters, and the file cache is
  64 KiB per source (16 workers ≈ 1 MiB), independent of `L`.

### 3.3 Document table at 100 GB / 1 TB

The lab `DocumentTable` keeps `Vec<u64>` starts/ends for fixtures (`16 B/doc`;
161 M docs at the 1 TB Pile projection would be ~2.6 GB). For the product path,
`m15` already uses the XSEP/DocStarts sampled form (every-64th absolute anchor
plus delta/varint stream, ~2.4 B/doc); the existing product keeps no full
`DocumentTable` in RAM. A product byte adapter should use the same streaming
`DocStarts`/XSEP anchor search (`rank_start`: binary search over anchors plus a
bounded <=stride gap walk) for NO-CROSS document-end checks and feed `m15`
from the one shared map. The lab `DocumentTable` remains the fixture-scale
contract oracle.

### 3.4 One engine, no hidden switch

Byte front-end responsibilities are limited to: raw bytes + XSEP document
starts + absent END selection -> dense present-byte map, `ByteVirtualEnd`
policy, `DocumentTable`, and the no-copy raw Q source. The PFP byte-mode L1
parse (`pfp_parse` on the raw file, with the unused END byte) stays the declared
byte front-end stage; recursive ID levels are the shared `pfp_parse ids` /
`pfp_lift` chain; S3/S4 expansion, suffix order, BWT/C/wavelet/SA samples, and
range decomposition are the generic engine reading `Q` through the raw-backed
source. SXI2 v10 remains a thin artifact adapter (writer/reader/qlite) consuming
ordered records; there is no byte/token ordering branch, scale threshold,
environment flag, or alternate builder.

## 4. Exact SXI2 v10 ordered-record / LCP / predecessor / document-context / m20 / χ requirements

This is the contract the generic engine output must satisfy before any byte
product switch. It records the requirements implemented by the current byte
product (`finite_emit_rows.hpp`, `finite_emit64.hpp`, `rows.cpp`,
`stream_finish.hpp`, `xsa_finish.cpp`, `range_fragment.cpp`, `build_pfp/m20.rs`,
`ctx.rs`) and the exact fields the SXI2 adapter needs from an ordered-suffix
sink.

### 4.1 Ordered row stream (`row43`)

Let `L` be the raw byte length; SXI2's corpus extent is `n = L + 1` rows
including the structural virtual END row. The ordered stream is exactly `n`
12-byte little-endian records:

```text
bytes 0..4   u32 p_lo
bytes 4..8   u32 h_lo
bytes 8..12  u32 tag
p = p_lo | (((tag >> 9)  & 2047) << 32)
h = h_lo | (((tag >> 20) & 2047) << 32)
tag bit 31 = 1; tag bits 0..9 = b (0..=256)
p, h < 2^43; b <= 256
```

Exact invariants (`RunScanner::push`, `finiteemit::row`):

- rows are in strictly increasing byte-suffix order over `Q = T ++ [END]`
  (END sorts below every raw byte); row 0 alone has `p == L` (the virtual END /
  empty suffix), `h == 0`, and `b == T[L-1]`;
- every `p in 0..=L` appears exactly once; every row satisfies
  `b == 256` iff `p == 0`, otherwise `b == T[p-1]` (the raw predecessor byte);
- `h` is the adjacent byte LCP `LCP(suffix(p_prev), suffix(p))`, with `h == 0`
  at row 0 and `h <= L - max(p, p_prev)`; it is never clipped at a document
  boundary;
- no rank, document id, per-chunk prefix, or SEP/TERM symbol is stored in the
  row; the raw histogram is 256 u64 counts of raw bytes (END frequency is
  inferred as 1; `CorpusCodes.freq[0] = 1`, `freq[code(b)] = hist[b]`, absent
  bytes get unused codes above `h`).
- The generic engine's `Q` order already certifies suffix order and BWT; the
  SXI2 adapter additionally requires the verified `h` (adjacent raw-byte LCP)
  and `b`/raw predecessor, both of which can be derived from the same raw-backed
  Q source and exact LCP comparison (no separate raw copy).

### 4.2 LCP and run records

- `h` is a true raw byte LCP, not a token/rank count and not recomputed from
  `min(previous_h, key_length)`. Within equal finite PFP windows the order is by
  successor phrase rank; the LCP is `left + LCE(successor_prev, successor_now)`
  in bytes (`left = key.len - 8` for the shared trigger prefix), and for
  singleton/unmatched suffixes it uses the existing aligned adjacent LCP minus
  the offset (`h = aligned - off`). Across a range/group seam the incoming
  previous global key/successor is required; a cut never resets LCP to zero.
- Maximal BWT runs are formed by consecutive rows with the same code
  (`c = 0` if `b == 256`, else `CorpusCodes.map[b]`). For a run:
  `(code, len, head_pos, tail_pos, top_lcp, interior_lcp)` where `head_pos` is
  the first row's `p`, `tail_pos` is the last row's `p`, `top_lcp` is the first
  row's adjacent `h`, and `interior_lcp` is the minimum `h` of subsequent rows
  in the run (`INF` for a length-1 run). A run is closed only on a code change
  or exact global EOF; no packet/range boundary closes it early.
- m1: code `0 = END`; present raw bytes `1..=h` in ascending raw order; absent
  bytes receive unused codes above `h`; canonical Huffman from the corpus
  frequency vector (END frequency 1, absent bytes 0), not run counts. Header is
  2,336 B (256 cumulative counts, 256 code lengths, grid `1024` at offset 2312,
  payload offset at 2328). Blocks cover 1024 global runs on the m1 grid; each
  block stores separately byte-padded Huffman heads and gamma run lengths,
  concatenated and zero-padded to 8 bytes, with a 16-byte directory entry
  `(relative payload offset u64, heads_bits | lengths_bits << 32)`.
- m11: sampled run tail positions `tail_pos` at zero-based global run index
  divisible by `2^sa_stride` (default exponent 6, every 64 runs; supported
  4..=10), header `(exponent, count)` + ascending u64 tails.
- m12: run-start row (`rows` emitted before the run) at every `1024`th global
  run plus every `65536`th run's start for L2; header
  `(1024, count, total_runs, n, 65536, l2_count, 64, 64 + 8*l2_count)` then L2
  starts then all sampled run-start rows.
- m13: per code, sample before run `k` when `occ % 256 == 0` or
  `k - last_sample >= 1024`; each sample closes the previous triple with
  `stride = occ - prev_occ`; EOF closes the final triple. Member header nine
  u64 `(256, 1024, 256, 512, total_entries, n, total_runs, entoff, l2off)`,
  256 counts, 257 prefix offsets, per-code L2 `(cum, run)` every 512th
  occurrence, then final triples `(cum, run, stride)` in ascending symbol order;
  `l2off = 4176`, `entoff = l2off + 16 * l2_total`.

### 4.3 Document context and m20

- XSEP v1 document starts (or m15 delta-varint sampled stride 64) are metadata,
  never inferred from content bytes. `m15` encodes starts as LEB128 gaps with
  absolute samples every 64 documents, padded to 8 bytes.
- `m20` is required by the one v10 shape; the boundary-aware builder (m20
  format 3, 192-byte head, `boundary_aware = 1`) consumes the **rank-ordered**
  rows with:
  - `p`: up to `depth+1` forward bytes (`depth` default 8, allowed 1..=64);
  - `rem = L - p` (suffix length to corpus end);
  - `avail = doc_end - p`, the bytes from `p` to the end of its document
    (or `u64::MAX` for the virtual END row); `doc` = containing document id;
  - optional exact LCP hint `h` from the row.
- NO-CROSS feed law (`ctx.rs::Builder::feed_impl`): a row is a non-crossing
  occurrence for every context depth `d <= min(top, avail)`; levels deeper than
  `avail` contribute nothing. The cut depth `bd = min(top, avail)` gets the
  END branch ("context ends a document" or "context ends the corpus"); never
  the next document's first byte. Counts accumulate only in-document
  occurrences; an edge whose count is zero is dropped. `feed_with_lcp` uses the
  row's adjacent `h` to bound the prefix LCP; the previous row's prefix is kept.
- `m20` currently also supports the LCP-delta sideband (`XSBAND01`, 32 B header:
  previous 9-byte prefix + flags; per-row missing suffix bytes computed as
  `m - min(h, m)`, `m = min(L-p, 9)`). Document elision is deferred: `pfp_rows`
  writes `flags=0` (exact 9 raw bytes even across a boundary); eventual flag 1
  requires a document oracle. `stream-context` with sideband mode performs zero
  `text.at` calls.
- Range context is built as mergeable `XSLICE02` partials; range tail v2
  (`XSAFRGT2`) carries the m20 partial plus shared document-map identity
  (doc count, text length, starts digest); the fold encodes m15 once and
  concatenates m20/m15 into the trailer. Document boundaries do not change
  suffix order, LCPs, or m1/m5/m11/m12/m13; they only bound m20 context and
  NO-CROSS query validation.

### 4.4 Exact χ witness requirements (m5)

The χ core is `SweepImpl` (256-column state) driven by the ordered run stream;
it is exact from the row/run sequence and the incoming carry state, never
sampled.

- `SweepImpl::advance(run, topLcp, interiorMin)` inputs: run `(code c, length,
  head_pos h, tail_pos t)` and the run's `top_lcp`/`interior_lcp`; `n = L+1`.
  Witness value mapping is cyclic: `witness(pos) = 0 if pos == 0 else n - pos`.
- State: `rr_len[256]` (int64, init -1), `rr_pos[256]` (mapped witness value),
  `rr_act[256]` (bool), `m`, `p` (previous code), `p_sa_last` (previous run
  tail), `previous_interior`, `first`. On the first advance only p/tail/interior
  are recorded. On each subsequent advance:
  `m2 = previous_interior == INF ? IINF : previous_interior`,
  `mm = min(m, m2)`, `previous_interior = interiorMin`; if `c != p`:
  `m3 = min(mm, topLcp)`; call `threshold_reset(m3)`; if
  `topLcp > rr_len[p]` raise column `p` and set `rr_pos[p] =
  witness(p_sa_last)`, `rr_act[p] = true`; if `topLcp > rr_len[c]` raise column
  `c` and set `rr_pos[c] = witness(h)`, `rr_act[c] = true`; set `m = IINF`;
  else `m = min(mm, topLcp)`. Then `p = c`, `p_sa_last = t`.
- `threshold_reset(m3)` emits and clears every column `c != 0` with
  `rr_len[c] > m3` (strict; equality keeps the old witness/active bit), in
  ascending code order, only when `rr_act[c]` is set; it sets
  `rr_len[c] = m3`, clears `rr_act[c]`/`rr_pos[c]`. Column 0 (END) never emits
  a witness. `finish()` calls `threshold_reset(-1)` once at exact global EOF;
  no group/range/packet boundary calls it.
- The resulting witness multiset is deduplicated into the global distinct
  position set (`W`); m5 codec 105 stores Elias-Fano over positions in `[0,n)`:
  header `l = W ? floor(log2((n+1)/W)) : 0`, `low_bits = W*l`,
  `high_bits = W ? (n >> l) + W + 1 : 0`, then all low `l`-bit fields
  LSB-first, then the high vector with a one at `(pos >> l) + i` (positions
  strictly ascending); both fields byte-padded. Exact global distinct count is
  checked; no duplicates.
- Exact χ cannot be reconstructed from compact range state-transfer summaries:
  a range summary's `(min_clamp, max_raise, cold state)` predicts the outgoing
  carry, but the witness multiset depends on the ordered per-run event history
  and incoming carry thresholds. The exact consumer must replay the ordered run
  events through `SweepImpl` with the resolved carry (or use an exact
  transducer that preserves the same multiset); compact summaries alone are not
  sufficient. Range writers carry the full sweep/run-directory state in
  `GroupCarry` (including `rr_len/rr_pos/rr_act` and sample state) and m5 is
  unioned/deduplicated across ranges in ascending position order.
- The generic S3/global-index path already computes exact suffix order and BWT;
  the SXI2 adapter still needs the raw-byte `h` adjacent LCP/run endpoints
  (to form `top`/`interior` and m1/m5/m11/m12/m13) and the exact SweepImpl
  replay/carry. A suffix order alone is not sufficient for m5/m1/m20.

## 5. Validation in this worktree

- `cargo test --release --locked --manifest-path xsa/Cargo.toml --bin xsa`:
  **248 passed / 5 failed / 2 ignored**; the 5 failures are the documented
  pre-existing baseline (`build_pfp::forward::tests::forward_dense_starts_giant_and_end`,
  `chain::tests::{finish_as_gb_parses_and_defaults,skip_fit_check_is_the_flag_and_allow_infeasible_is_a_silent_alias,wit_ram_over_the_memory_cap_is_refused}`,
  `qlite::consult_tests::document_exclusion_is_row_bit_5_independent_of_position_bit_2`);
  all 13 `symbol_boundary` tests pass (including the 5 new byte virtual-END
  tests and the pre-existing byte all-N order test).
- `cargo build --release --locked --manifest-path xsa/Cargo.toml --bin xsa`:
  PASS.
- Byte 100 MB pin exact: fresh `xsa build --pfp <real-v10-map100 raw>
  --docs-map <map> -T <scratch> -o <index> -m 1G -j 8 -v` produced
  `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`
  (91,598,584 B).
- `python3 xsa/tests/pfp_byte_chain.py xsa/target/release/xsa`: PASS (byte PFP
  leaf/recursive differential pins and journals exact).
- `python3 xsa/tests/build_pfp.py xsa/target/release/xsa`: PASS.
- `python3 xsa/tests/build_pfp_resume.py xsa/target/release/xsa`: PASS.
- `xsa/src/build_pfp.rs`, `xsa/src/range_fragment.rs`,
  `xsa/runtime/pfp/range_fragment.cpp`, `xsa/runtime/pfp/rows.cpp`, and all
  SXI2 format/product files are unchanged; no product switch, flag, or default
  was added.

## 6. Open limits / next gates

- This lane does not switch the product byte path. Wiring a raw-backed Q source
  into S3/S4 and the SXI2 ordered-record emitter requires a separate authorized
  lane and exact byte pins at 100 MB/1 GB/10 GB.
- The lab `ByteVirtualEndRawQ` is a prototype (slice + file block cache); the
  generic `QSource`/`S3Ctx` wiring and a streaming `DocStarts` adapter are not
  yet connected.
- The generic S3 path certifies suffix order/BWT/C/wavelet/SA samples; it does
  not yet emit the SXI2-required adjacent byte LCP/row43/predecessor sideband,
  exact m20 context feed, or exact SweepImpl χ replay. Those are the exact
  adapter requirements in §4.
- The byte builder still has no full-raw-prefix-length option (covering XSEP
  with a staged prefix is documented in `docs/build-pfp.md`); a no-copy product
  run needs that extent threaded through the byte front-end.
