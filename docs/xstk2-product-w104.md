# W104 — Product XSTK2 v2 global token-space index (one generic symbol path) and A3 global gate

> **SUPERSEDED (XSTK3 product switch):** `docs/xstk3-token-virtual-end-format.md`
> is the current normative token-space format spec. XSTK3 v3 replaces stored
> SEP/TERM tape symbols with a virtual END + `DocumentTable`, has no
> `token_starts` member, synthesizes virtual SEP `100278` at query time, and
> retires TERM `100279`; old `XSTK2` files/pins are refused/historical only.
> This document is retained read-only as historical XSTK2 evidence; old XSTK2
> logical/container pins are retired and not acceptance targets. Historical
> receipts are byte-unchanged. Current product gate:
> `gates/token_space_xstk3_product.py`.


**Status:** product implementation + A3 global gate mechanical evidence
**with a whole-product guard blocker**; acceptance is **NOT** claimed by the
lane. Baseline SXGC main `831d8fde`. Receipt:
`gates/receipts/architecture-b/token-space-index/product-xstk2-w104/`.
New gate:
`gates/token_space_xstk2_w104.py`.

Governing contract: `docs/token-space-index-charter.md` §0/§7-10,
`docs/xstk2-token-space-index-format-w101.md`,
`docs/xstk2-span-binding-erratum-resolution.md` (248 B), and approved
OPT-W102-B+C (`gates/receipts/architecture-b/token-space-index/global-expansion-w102/production_seam.json`).

## 1. One algorithm path

After tokenization/document framing, byte and token inputs are one abstract
machine input:

```
SymbolTape = integer symbols (word width/range parameterized) + DocumentTable
          + uniform boundary policy (SEP after every document incl. empty,
            one global TERM at complete-corpus end)
```

`xsa/src/symbol_expansion.rs` implements the shared generic engine:

1. generic PFP parse recursion (`pfp_parse ids`) to a trivial `m=1` leaf,
   seeded trivial leaf inverse, and generic `pfp_lift` upward;
2. shared owned-offset expansion by MSD radix prefix refinement over the
   finite representative window, successor phrase rank and unique position
   (no direct suffix oracle in the builder; W102 full-window comparator sort
   prototype replaced by radix/prefix refinement; execution-only lexical
   buckets leave the permutation unchanged);
3. one global reversed-cyclic BWT/wavelet/FM/C/SA index with global 64-bit
   counters/rank/run bases/SA/offsets and overflow refusals, optional global
   base/carry execution range directory only, and a generic wavelet query
   algebra.

Only alphabet word width/range, boundary symbol values, and thin
artifact/query adapters (SXI2 v10 byte container; XSTK2 v2 token container)
vary. `xsa/src/xstk2.rs` is the thin XSTK2 v2 reader/writer/global query
adapter (560 B header, global docs/token_starts, one global C/wavelet/SA,
optional 248 B direct span_binding, optional global-only exec_range_dir
excluded from logical identity and query, fail-closed historical sharded
XSTK1/SXI2/version/corruption refusals). The deprecated thread of direct-SA
sharded XSTK1 (`token_sa.rs`, sharded `token_index.rs`, shard_dir/per-shard
TERM/query aggregation) is removed; historical receipts remain untouched.

## 2. Product CLI and gates

- `xsa token-build` (modes: `tier1-sidecar`, `builtin-tokenizer` sidecar-free
  default with optional `--limit-bytes N` over a covering docs map, optional
  `--validate-against-tier1`) builds one global XSTK2 v2
  file with atomic `.partial` publish and pre/post input no-mutation checks.
  `--exec-range-ranks N` is a declared execution-only build credit; outputs
  are range-size invariant.
- `xsa token-view --token-index OUT.xstk2` queries the one global index with
  the frozen `sxgc-arch-b-token-view-next-token-schema-v1` JSONL contract;
  `--op query` uses direct bound tokenizer spans by default (sidecar-free)
  with optional read-only accepted Tier-1 sidecar verification. Historical
  sharded XSTK1 is refused by name.
- Byte `xsa build` default and canonical `SXI2 v10` bytes are untouched. The
  `build_pfp.rs` `alphabet < n` / `n >= 16` census branch (EX-F3) was removed
  and replaced by forced census; byte 100 MB (`ee8d83b1…`) and 1 GB
  (`5aa10bac…`) pins remain exact. 10 GB/100 GB are not run (100 GB
  unauthorized).

## 3. A3 global gate (product binary)

`python3 gates/token_space_xstk2_w104.py xsa/target/release/xsa --work-dir
/tmp/w104-final-work` runs 43.1 s on accepted A3 Tier-1 assets read-only:

- independent direct suffix-array oracle on all N=835,804 positions
  (`b5cb0f35…`) + independent C++ XSTK2 writer from that oracle order; product
  logical members (docs/token_starts/C/wavelet/SA) are byte-identical on all N;
- `logical_index_sha256` identical across range policies 0 / 262144 / 4096 and
  across direct sidecar-free, direct validated and Tier-1-sidecar builds;
  exec_range_dir present only for non-zero credit, global base/carry only;
- frozen A3 Tier-2 38/38 exact read-only positive control on every policy;
- independent direct-scan query oracle for next-token/count/branch/query
  (occurrence multiset exact; product walks global SA order, oracle doc order);
- accepted A3 Tier-1 span equality: direct sidecar-free vs accepted Tier-1
  read-only query spans identical for all 5,284 A3 occurrences;
- 35 named refusals pass (XSTK1/SXI2/version/corruption/structure/policy/
  table/identity/logical digest/span source/pattern/budget/source selectors);
- frozen/read-only asset stat snapshots and hashes unchanged; deterministic
  rebuild byte-identical;
- A3 cost: product build 2.07 s / 184,328 KB RSS (2,983,904 B k0); next-token
  0.02 s; occurrence locate 3.95 s for 5,284 rows vs direct scan 0.07 s
  (locate slower than direct scan; reported honestly, no serving claim).

## 4. Cost probe at ~100 MB (honest)

On the read-only ~100 MB raw byte-pin fixture tokenized locally by the bound
builtin tokenizer (24,253,686 tokens, N=24,270,243): build wall 50.79 s, peak
RSS 1,025,272 KB (~0.98 GiB), index 62,395,272 B (2.571 B/sym); tokenization
38.18 s; PFP chain+expansion+index 11.06 s; expansion sort 2.29 s,
verification 3.33 s. The W102 lab full-window comparator sort prototype was
24.88 s/354,912 KB on ~100 MB token_slice (N=25.0M). The prefix-radix
refinement addresses that sort wall, while whole-build RSS is higher than the
prototype expansion-only RSS (u64 position arrays, PFP columns, wavelet/C/SA,
output). No production-speed/memory-parity or Pile/100 GB claim.

## 5. Guard blockers (honest, not accepted)

Whole-product guard (W101+W104 registers) reports
`scanned_files=191, hits_total=642, by_class={i:126,ii:146,iii:370,unregistered:0}`,
forbidden=370 (down from W101 baseline 560 after removing the old sharded token
path and the build_pfp census threshold). New XSTK2 modules have class-iii=0
with literal exact refusal adapters declared in
`format_rules_register_w104.json` (no obfuscation/evasion). Remaining
whole-product class-iii hits are pre-existing non-XSTK2 byte-path/legacy/env/
columns hits plus `xsa/runtime/bit6/sxi_format.hpp:26 while(n>=16)` (a CRC
slice-by-16 byte-loop false-positive for `tape_size_threshold`) and 4
pre-existing tokenizer test-harness env reads. Exact residual hits/grouping are
in `guard_report_xstk2_path.json`; this is recorded as a blocker and **no
acceptance is claimed**. A10/10 GB/100 GB/Pile/serving/scale remain
unauthorized.
