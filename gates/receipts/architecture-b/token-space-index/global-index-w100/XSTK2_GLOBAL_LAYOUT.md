# XSTK2 — global token-space index layout requirements (draft for W101)

**Status:** W100 draft design requirements only; not a product format, no
product source/flag/default edit in W100. Contract/guard acceptance is W101.
Baseline: main `bc278f0a17633877bb4e785173c917f4fd644cde`.

## 0. Governing law

After the alphabet/document front-end, byte and token builds are the same
system on a vector/image of integers + document boundaries. Only word width /
alphabet range (byte values vs token IDs) and the explicit shared boundary
policy parameters differ. One generic symbol-PFP/recursive/lift/lexical-range/
query codec serves both; there is no codec selection by alphabet, no
codec1-vs-codec2 branch, no alternate ordering algorithm (PFP vs direct SA),
no sharding/`2^30` semantic cap, no per-shard `TERM`, and no query aggregation
of shard-local indexes.

## 1. Version and refusal

- Magic/version: `XSTK2\0\0\0` with explicit global version (`2`) and schema
  names versioned `*-xstk2-*`.
- Fail-closed refusal of old sharded `XSTK1` by name/version (no in-place
  reinterpretation, no migration-by-guessing, explicit refusal error).
- Fail-closed refusal of any member/field with `shard_dir`, `shard_count`,
  `virtual_base`, per-shard `TERM`, or shard member IDs `16..` in the XSTK2
  reader/manifest validation.

## 2. Global header requirements

- Global counts: `doc_count`, `token_count`, `separator_count == doc_count`,
  `terminator_count == 1`, `n_symbols_total == token_count + doc_count + 1`.
  (W100 enforces this on fixture/A3/100MB; no per-shard terminator count.)
- Alphabet/boundary policy parameters (shared generic boundary policy, not a
  token-only sharded convention):
  `content_min=0`, `content_max=100277`, `sep_id=100278`, `term_id=100279`,
  `sigma=100280`, `sep_policy=sep_after_every_doc_including_empty`,
  `terminator_policy=one_global_term_at_complete_corpus_end`.
- Global orientation: reversed-cyclic global (`Q = rotate_left(reverse(S),1)`),
  one global suffix order; same orientation family as SXI2; no per-shard
  orientation or `virtual_base`.
- Identity bindings: raw/tokenizer/config/vocab/docs-map (or Tier-1 sidecar)
  hashes, token stream/counts hashes, optional direct-tokenizer binding;
  identity verification remains fail-closed and fields are non-sharded.
- 64-bit global rank/run fields: global `N` can exceed `2^32` at Pile scale
  (A10 ~2.456e9; Pile ~3.212e11), so global C table, rank block/prefix
  counters, SA sample values/bases and range bases/carry are 64-bit capable.
- Explicit declared execution-range policy metadata is allowed only as
  execution-only/output-invariant; it must never enter the logical index
  identity, terminator count, or query semantics.

## 3. Members (global; no sharded members)

| id | member | requirement |
|---:|---|---|
| 1 | manifest JSON | global schema/version, global counts, boundary/alphabet parameters, identity/bindings, member receipts, 64-bit global schema flags; no shard fields |
| 2 | global `DocumentTable` | rows over complete corpus: content/token bounds, doc token count, empty flag, SEP position (or derivable), global `token_first`; no shard-local coordinates |
| 3 | ONE global C table | cumulative symbol counts over global alphabet `sigma`; global base offsets; 64-bit; total == global `N`; no per-shard C table |
| 4 | ONE global wavelet | over the one global BWT (`N` rows), 17 levels for `sigma=100280`, global rank blocks (64-bit cumulative ones every 512 bits), global `zeros` bases; no per-shard wavelet/id field |
| 5 | ONE global SA sample array | every 64 rows of the one global order, global row base, 64-bit `SA_R` values; no per-shard SA stride/local coordinates |
| 6 (optional, execution-only) | execution range directory | contiguous global rank intervals `[lo,hi)` with `rank_lo/rank_hi/rows/rank_base/sa_sample_base` and declared execution credit only; NO per-range C/wavelet/BWT/SA index, NO per-range `TERM`, NO semantic shard flag; excluded from logical identity and never read by query |
| — | removed XSTK1 fields | no `MEMBER_ID_SHARD_DIR`, no `SHARD_MEMBER_BASE` ids 16+, no `virtual_base`/`shard_dir`/`screen_shard_count`/per-shard terminator fields, no per-shard `orientation_id` or shard-local `N` |

Canonical logical identity = members 1(global non-execution fields)+2+3+4+5
(and optional direct binding); optional range directory is execution-only and
must not change logical bytes or query answers.

## 4. Global terminator / SEP / document boundary and carry

- ONE global `TERM` at complete-corpus end; SEP after every document including
  empty docs; `TERM` never in pattern/histogram/branch/occurrence next symbol;
  document boundary yields `next_symbol == SEP iff occurrence ends at content
  end`.
- One global C table and global bases; LF uses `C[sym] + rank(sym,row)` on the
  global order; locate uses global SA samples `(sample + steps) mod N`,
  `p = N - sa_r - depth`, then global DocumentTable lookup. No shard-local
  offset arithmetic.
- Execution range construction stitches range-local counts/bits with global
  `rank_base`, `zeros_base`, `ones_base = total_zeros + ones_carry`, rank-block
  carry, and SA sample base. Odd/non-divisible range sizes must work.

## 5. Query contract

- Same generic global FM query core for all symbol alphabets; query operates on
  the one global index, never iterates a range/shard directory, never
  aggregates local histograms/support.
- Preserve `sxgc-arch-b-token-view-next-token-schema-v1` semantics:
  next-token full ascending histogram, count, branch (tie `(-count, id)`,
  explicit `other`/`truncated`), query occurrences with explicit
  `taken`/`truncated`; status rule; `content_support + sep_count ==
  raw_support == sum(histogram)`; SEP present, TERM absent; deterministic
  JSONL/batch; named refusals (invalid pattern incl SEP/TERM/out-of-range,
  unsupported version, XSTK1 refusal, missing span source, identity mismatch).
- Token-view byte-span output mapping is a thin artifact/query adapter only;
  it must not alter logical query results or select an ordering codec.

## 6. Range invariance and acceptance tests (W101/P3+)

Required exact tests (see `gates/token_space_global_w100.py` for the prototype
pattern):

1. Build the same dataset with multiple declared execution-range credit sizes
   including odd/non-divisible sizes; assert byte-identical logical members
   (docs/C/wavelet/SA samples/global order hashes) and identical BWT.
2. Assert identical query answers across every range size for `next-token`,
   `count`, `branch`, `query` after removing timing fields; assert query works
   with the range directory absent and never reads it.
3. Assert `terminator_count == 1`, terminator at `N-1`, `seps == docs`,
   `semantic_shards == 0`, per-range terminators 0; no `2^30` in logical,
   format, or query fields; any resource chunk limit declared execution-only
   and output-invariant.
4. Assert exact global order vs independent direct suffix oracle (all owned
   offsets, phrase starts, recursive lift); exact query vs independent direct
   scan oracle; no TERM; full accounting/SEP boundaries.
5. Static guard rejects `2^30`/`1<<30`, `SHARD_CAP`, `shard_dir`,
   `virtual_base`, nonzero per-shard/per-range terminators, semantic shards,
   query aggregation, alphabet-based codec selection, and byte-vs-token
   ordering branches in the logical/index/query layer; execution-only range
   policy remains allowed only if declared/output-invariant.
6. XSTK1 refusal by name/version and fail-closed validation of global
   header/members.

Measured W100 prototype (fixture/A3/100MB) satisfies all of the above:
fixture `[0,7,64,512]`, A3 `[0,262144,65536,4096,1000]`, 100MB
`[0,4194304,1048576,262144,4097]`; logical SHA-256 identical per dataset;
query-answer hashes identical; no range directory read; static guard 0 hits.

## 7. Production seams

- `xsa/src/token_index.rs`: XSTK2 pack/parse/read/write; global header/C/
  wavelet/SA/docs; fail-closed XSTK1 refusal; remove shard_dir/virtual_base/
  per-shard member IDs from target format; global LF/locate formulas.
- `xsa/src/token_build.rs` (+ `build_pfp.rs` generic engine): SymbolTape/
  DocumentTable front-end; one generic symbol-PFP/recursive/lift/range build
  path parameterized only by word width/alphabet/boundary policy; no
  direct-token-SA alternate codec/branch; one global index publication.
- `xsa/src/token_view.rs`: global FM search/histogram/locate on one index;
  remove per-shard query loop/aggregation; keep thin schema/span adapter.
- Tests/gates: `xsa/tests/token_index.py` range-invariance matrix, global
  terminator/carry, XSTK1 refusal; `gates/token_space_global_w100.py`
  prototype pattern for exact oracle parity/accounting/no-TERM; W101
  `path_unification_guard.py` rule update; byte `SXI2 v10` untouched.

## 8. Blockers and Emender acceptance questions

**Blockers / honest gaps in W100**

1. Production PFP-to-BWT full owned-offset suffix-order expansion (generic
   PFP naming/lift emitting the full global suffix permutation or range
   slices) is not implemented; W100 proves the PFP key order exact vs the
   independent direct suffix oracle position-wise and prototypes the
   downstream range/BWT/wavelet/FM/query layer on that unique order.
2. No product XSTK2 format/reader/writer/product flags/defaults or W101 guard
   update yet (design/prototype only); no A10/10GB/100GB/Pile build.
3. Query occurrence locate is slower than direct scan for dense depth-1
   patterns on the prototype (17.54 s for ~75k rows vs 2.41 s direct) due to
   SA-sample LF walks; this is prototype cost evidence, not a serving claim.

**Emender acceptance questions**

1. Accept explicit `XSTK2` magic/version with fail-closed refusal of old
   sharded `XSTK1` by name/version (no in-place reinterpretation)? Any external
   tooling expecting `XSTK1` magic?
2. Confirm global header/count rules (`terminator_count == 1`, `separator_count
   == doc_count`, `n_symbols_total`, global reversed-cyclic orientation,
   64-bit global bases/rank blocks) and removal of `shard_dir`/`virtual_base`/
   per-shard members/terminators.
3. Should optional execution-range directory be persisted in the artifact or
   omitted/build-side derived? W100 recommendation: exclude from logical
   identity; if persisted, carry global base/carry only and never be read by
   query. What execution metadata (range credit, bases) does Emender need?
4. Confirm query answer contract remains `sxgc-arch-b-token-view-next-token-
   schema-v1` with no per-shard/per-range fields in logical output; accept
   replacing per-shard stderr counters with global-index stats.
5. Accept 64-bit global rank/SA/C/range fields (needed once global `N > 2^32`
   at Pile scale) despite ~6.4% larger logical index than W95's 32-bit
   per-shard XSTK1 projection on 100MB? Or require a variable-width encoding?
6. Approve a P3+ generic PFP full-order expansion seam (PFP naming/lift ->
   full global suffix order/range slices) and decide whether a lab expansion
   prototype is required before XSTK2 acceptance rather than using the
   position-wise verified order as in W100.
7. Define required range-invariance acceptance matrix for fixture/A3/100MB/
   1GB/10GB (range credit values, odd/non-divisible cases, max range metadata
   overhead) and confirm resource chunk limits must be declared execution-only
   and output-invariant.
8. Confirm Tier-2 remains read-only positive control only (A3 38-pattern exact
   parity; no mutation/format reuse; no A10 rebuild); confirm W101 guard
   forbids `2^30`/`shard_dir`/per-shard `TERM`/query aggregation/codec
   selection in logical/format/query layers while allowing only declared
   execution-only output-invariant range credit.
