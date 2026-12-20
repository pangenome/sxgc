# W103 — XSTK2 v2 global container lab prototype (lab receipt; acceptance NOT claimed)

- **Lane:** W103 (bounded lab/prototype writer/reader/query around the W100/W101
  global token-space index model; **acceptance is NOT claimed**).
- **Baseline:** SXGC main `3d428429` (`receipt: bind Emender W100 bounded
  acceptance and W101 XSTK2 global contract confirmation`). Isolated worktree,
  one writer; no push/merge.
- **Host / affinity:** `nproc=256`; gate run under `taskset -c 0-7`; loadavg
  start `[6.27, 6.15, 6.09]`, end `[6.25, 6.22, 6.12]`. Single observation, not
  a serving/scale benchmark.
- **Not run / not claimed:** no product `xsa/src`/flag/default/format edit, no
  `xsa` build or product gate, no A10/10 GB/100 GB/Pile build/gate, no
  Emender/Tier-1/Tier-2/container mutation, no SXI2 change, no sharded XSTK1
  target. Tier-2 is not touched; W100 answers/members are read-only inputs.

## Deliverables and hashes

| Artifact | SHA-256 |
|---|---|
| `docs/xstk2-container-w103.md` | `de1105640fcde083a1eef6522a0b89370907d3d4ed6febfa21917da16049c000` |
| `gates/xstk2_container_lab.cpp` | `1240e0eca6ccaef0cfcbacc668ecf42e72d77165b51c12806dca02f311ff7904` |
| `gates/token_space_xstk2_w103.py` | `41587a3d91a76b5d42a01ccc071f572f9d9d95e425ff5aaa785d894adc311362` |
| `design_confirmation.json` | `278d8460d7925dd37366be07efa17dac3d498fa2c382551181b908d2583542c1` |
| `checks.json` | `3971c1d84d535189d453fcc580898afce5987f05c5ef5fec5ae0577e8758e31e` |
| `metrics.json` | `8c311390cab4fbf26a39573691e3f3d5717885b328d5802204b6ea65212d849c` |
| `identity.json` | `aa90e344e64c7b8ad69efe80107b10c2153ee98a1b3b3aca188e1304dbc4d73c` |
| `guard_report_product_baseline.json` | `5622f85f7befc61610080afd112461743846486e9ca05f2ca20ae67b179b5b31` |

`guard_report_product_baseline.json` is byte-identical to W101's
`format-guard-w101/guard_report.json` (`5622f85f…`), confirming the product
tree is unchanged. No `xsa/` source/test/binary, Tier-1/Tier-2 asset, container,
or Emender file was created or modified. Large scratch/containers/raw bindings
live under `/tmp/w103-xstk2-final`; only source/docs/receipt JSON+logs are
committed.

## Answer in one paragraph

A bounded lab XSTK2 v2 global container writer/reader/query is implemented and
verified on fixture, accepted A3 and a read-only ~100 MB A10 Tier-1 prefix: 560 B
header, 72 B directory/footer, SHA-256 member/identity hashes, global `docs` and
`token_starts` (16 B rows), one global 64-bit C table, one global 17-level
wavelet, one global SA sample array (stride 64), optional global-only
`exec_range_dir` excluded from `logical_index_sha256` and never read by query,
and optional direct-tokenizer `span_binding`. One global SymbolTape (SEP after
every doc incl. empty, ONE global TERM, `N=tokens+docs+1`, `separator_count=docs`,
`global_terminator_count=1`) drives one global FM/range query; `next-token`,
`count`, `branch`, `query` emit the frozen schema-v1 field order/accounting
(full ascending histogram, SEP present, TERM absent, byte spans `pos`/`end`,
deterministic lines/jsonl batch). All range policies produce one identical
`logical_index_sha256` and identical normalized query JSONL; rebuild and
read→rewrite are byte-identical; decoded logical members equal W100 global
members exactly; queries match an independent direct-scan oracle and W100
answers exactly; 27 named refusals pass (XSTK1 by name, SXI2 mutual refusal,
version/hash/footer/tiling/policy/identity/logical-digest/member failures,
invalid pattern, exact budget, span source required). Lab static guard reports
`forbidden_code_hits_count=0` (2 explicit refusal-adapter strings classified
separately) and `--check-confirmation` prints `TOKEN_SPACE_INDEX_CONFIRMATION_VALID`;
product guard remains unchanged at W101 baseline `forbidden=560`. W103 is
lab-only and does not claim acceptance; product XSTK2 implementation, W100
PFP-to-BWT full-order expansion, accepted A3 Tier-1 span equality and the
W101 span_binding 216-vs-248 schema erratum remain blockers.

## 1. Container / logical model implemented

- Header/fields/directory/footer/member magics/versions/alignment exactly per
  W101 §3.1–§3.2/§3.8; `global_suffix_codec_id=1` only (codec 2 candidate
  refused by name in lab); fixed alphabet/symbol/wavelet/stride parameters;
  flags/reserved zero; counts exact.
- Members: `1` canonical JSON manifest (`xsa-token-space-index-manifest-v2`,
  receipts for non-manifest members, forbidden sharded keys refused), `2` docs
  (`XSTD2`), `3` token_starts (`XSTT2`), optional `4` exec_range_dir (`XSRD2`,
  global row/base/run/carry only), optional `5` span_binding (`XSPB2`), `32`
  global C (`XGTC2`), `33` global wavelet (`XGWV2`), `34` global SA samples
  (`XGSA2`).
- `logical_index_sha256` canonical stream: `"XSTK2-LOGICAL-V2"` + symbol/policy/
  orientation/codec/counts + content identity hashes (tokenizer, raw, seps,
  token-id stream, docs, token counts) + ordered logical member receipts
  `2,3,32,33,34`. Excludes manifest, `exec_range_dir`, `span_binding`,
  directory/footer; range-size invariant.
- Fail-closed checks: XSTK1 magic/version1 → `TOKEN_INDEX_SHARDED_XSTK1_REFUSED`;
  SXI2 magic → `TOKEN_INDEX_FORMAT_REFUSED`; legacy member ids 16..31 /
  `XSHD1`/legacy member magic / forbidden sharded manifest fields →
  `TOKEN_INDEX_SHARD_STRUCTURE_FORBIDDEN`; version/flags/header →
  `TOKEN_INDEX_VERSION_UNSUPPORTED`; unknown/missing/extra member or codec →
  `TOKEN_INDEX_UNSUPPORTED_MEMBER`; term/sep/docs/token_starts/range/C/wavelet/SA
  invariants, member SHA, footer checksum, manifest identity, logical digest all
  refused by existing named codes (see `checks.json` `refusals`).
- **W101 schema erratum:** `span_binding` `header_bytes=216` in
  `xstk2_format_schema.json` contradicts its field list (6 x 32 B hashes +
  optional 32 B tier-1 manifest hash → 248 B). Lab writes/validates 248 B and
  records the erratum for product/W101.

## 2. Evidence summary (all true in `checks.json`)

| Dataset | N / docs / tokens | range policies (`range_ranks`; 0 = no dir) | logical SHA-256 | XSTK2 bytes (logical members) | B/sym | build wall / RSS | query occurrence wall / RSS |
|---|---|---|---|---|---|---:|---|---|
| fixture | 1,771 / 13 / 1,757 (3 empty) | 0, 7, 64, 512 (ranges 0/253/28/4) | `77f57113…` | 811,520 (807,494) | 458.2 / 456.0 | <0.01 s / 10 MB | 0.01 s / 8 MB |
| A3 | 835,804 / 2,209 / 833,594 | 0, 262144, 65536, 4096, 1000 (0/4/13/205/836) | `f58adb00…` | 2,979,936 (2,975,884) | 3.565 / 3.561 | 0.18 s / 38.5 MB | 0.38 s / 17 MB |
| 100 MB slice | 25,018,352 / 17,036 / 25,001,315 | 0, 4194304, 4097 (0/6/6107) | `854d4bad…` | 64,288,544 (64,284,486) | 2.570 / 2.569 | 6.8 s / 835 MB | 10.6 s / 263 MB |

- **Roundtrip:** rebuild byte-identical; read→rewrite byte-identical (fixture/A3/
  slice); SA samples fully reconstructed from global BWT/LF on fixture (28) and
  A3 (13,060) with 0 mismatches; 100 MB sample determinism proven by exact
  equality to W100 members.
- **W100 logical members:** docs/token_starts rows (13/2,209/17,036),
  C table (100,281 entries), wavelet zeros + body, SA samples all exactly equal
  on all datasets.
- **Query parity:** fixture 33 patterns, A3 38, slice 19; all four ops exact vs
  independent direct-scan oracle (occurrences compared as exact multisets) and
  equal to W100 answers; accounting/SEP/no-TERM 0 mismatches; normalized query
  JSONL identical across range policies (slice query op on no-dir + odd 4097).
- **Span mapping:** direct default `sidecar_rank_calls=0`,
  `sidecar_token_reads=0`; explicit lab Tier-1 stand-in sidecar gives identical
  answers/spans with nonzero rank/token counters (fixture 33, A3 38 records);
  no-span container refuses `TOKEN_INDEX_SPAN_SOURCE_REQUIRED` without source,
  succeeds with explicit sidecar; wrong raw binding refuses
  `TOKEN_INDEX_DIRECT_BINDING_MISMATCH`. Sidecar is lab-local read-only derived
  from the bound content stream; accepted A3 Tier-1 asset not read/mutated.
- **Batch/limits/budget (fixture):** jsonl batch deterministic and equal to
  lines input; invalid TERM pattern refuses whole batch with no output;
  `--limit 2` preserves support and sets `truncated`; `--exact-budget 1` refuses
  `EXACT_BUDGET_EXCEEDED` for query but not `next-token`.
- **Refusals:** 27 per dataset (26 invalid containers + XSTK1 refusal on query
  path), all expected named codes.
- **Cost note:** index occurrence locate is slower than direct scan on dense
  depth-1 support (slice 10.6 s vs 1.4 s) due to prototype LF walks; storage
  2.570 B/sym on 100 MB (global 64-bit counters + W101 docs/token_starts split;
  W100 48 B/doc combined table projected 64,557,030 B vs XSTK2 logical
  64,284,486 B).

## 3. Path unification / guard

- One global index/query core; no codec choice/threshold; execution range credit
  is execution-only and output-invariant; `span_binding`/artifact/query adapters
  contain no ordering logic.
- `checks.json.lab_static_guard`: `forbidden_code_hits_count=0`,
  `refusal_adapter_hits_count=2` (explicit XSTK1/manifest refusal-adapter
  strings), `query_function_reads_exec_range_dir=false`,
  `query_function_mentions_shard=false`, `one_global_index_query=true`,
  `no_codec_selection_in_lab=true`.
- `design_confirmation.json` validated by W101 guard token-index profile →
  `TOKEN_SPACE_INDEX_CONFIRMATION_VALID`.
- Official product guard report (`--report --extra-register` W101 register)
  remains exactly W101 baseline: `scanned_files=191`, `hits_total=837`,
  `by_class={i:130,ii:147,iii:560}`, `unregistered=0`, `forbidden=560`; file
  SHA-256 equals W101's report (product untouched).

## 4. Blockers / open items

1. Lab-only: no product XSTK2 reader/writer/query in `xsa/src`; W100 production
   generic PFP-to-BWT full owned-offset suffix-order expansion remains required.
2. W101 `span_binding` schema `header_bytes=216` vs field list 248 B erratum.
3. Accepted A3 Tier-1 boundary/span equality not run in lab (stand-in only);
   required at production A3 global gate; no Tier-1 mutation.
4. No A10/10 GB/100 GB/Pile/serving/scale authorization or claim.

## 5. Reproduce

```sh
taskset -c 0-7 python3 gates/token_space_xstk2_w103.py \
  --work-dir /tmp/w103-xstk2-final
# -> PASS (lab/prototype evidence only), gate_wall_s ~104.8
python3 gates/path_unification_guard.py --check-confirmation \
  gates/receipts/architecture-b/token-space-index/xstk2-container-w103/design_confirmation.json
# -> TOKEN_SPACE_INDEX_CONFIRMATION_VALID
python3 gates/path_unification_guard.py --self-test   # -> SELF_TEST PASS
```

The gate uses existing `/tmp/w100-token-space-global-final/{inputs,runs}` when
present (W100 read-only logical members/answers) and otherwise rebuilds inputs
with W95 helpers/read-only accepted A3/A10 prefix; `--only fixture,a3` or
`--skip-slice` is available for dev runs.
