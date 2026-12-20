# W101 — XSTK2 global token-space index format/query contract and path-unification guard/deprecation update

- **Lane:** W101 (design/format/acceptance correction) — design-only + lab
  guard/schema/docs/receipt.
- **Status:** design-only, pending operator/Emender confirmation. No product
  source or default edit, no `xsa` build, no runtime/product gate, no
  A10/10 GB/100 GB/Pile run, no Emender/Tier-1/Tier-2/container mutation, no
  push/merge. Isolated worktree; one writer.
- **Baseline:** SXGC main
  `bc278f0a17633877bb4e785173c917f4fd644cde` (`docs: deprecate sharded 2^30
  token index; charter global symbol-PFP token-space index`).
- **Governing charter:** `docs/token-space-index-charter.md` (§7 lane status
  updated by W101).
- **Design document:** `docs/xstk2-token-space-index-format-w101.md`.

## Deliverables and hashes

| Artifact | SHA-256 | Role |
|---|---|---|
| `docs/xstk2-token-space-index-format-w101.md` | `930ac22e42b509de73ff32bd85aba338d22e400bc38fd037e7d93586e5f38f0e` | XSTK2 v2 global format, query/API contract, range invariance, Emender handshake, deprecation |
| `gates/path_unification_guard.py` | `2596411069767a95d9104935e27d9b17ec872c7f8bb840a816d093d022445ea1` | extended lab guard/validator (W101 patterns + token-index confirmation contract) |
| `gates/receipts/architecture-b/token-space-index/format-guard-w101/format_rules_register.json` | `3b189df040cfa30dfa0e47bc9d2b46a7c2db28a8619bc00185e7ed518e127c26` | W101 extra register: class-iii semantic-shard/format rules + class-i XSTK1 refusal adapter |
| `.../guard_report.json` | `5622f85f7befc61610080afd112461743846486e9ca05f2ca20ae67b179b5b31` | read-only baseline static guard scan |
| `.../xstk2_format_schema.json` | `8b294a05918365e9319372ec3007642c8cd5e121a57b52681625e560ab4b0a6f` | machine-readable XSTK2 v2 format schema (560 B header; global members; forbidden shard constructs; XSTK1 refusal) |
| `.../query_contract.json` | `2deafc67b74fed233490274b936b43f7a392e98214dc3c85a303923087882c41` | global query/API contract, exact v1 JSONL schema, refusals, byte spans, range-size invariance |
| `.../emender_handshake.json` | `a932d933006cdeea40329eca8187c04837c2b6afc5729b2be6d1ac2375787d3f` | superseded/reopened Emender items, new A3/A10/100 GB prerequisites, production order, open questions |
| `.../deprecation_pointer.json` | `d423996425873208570505f36c5a0f755644ccc2f223ed7b673ecc2f6c0c270a` | machine-readable deprecation pointer; accepted receipt hashes untouched |
| `.../design_confirmation.json` | file `b0c514656ce0a7a4ee3a61b90a8116d305c033fb9d1b7b028e961776e70d71d8`; canonical `confirmation_sha256` `26c08d4897aeff42a6297a51f3083517e07ffac980281a7af84223d187cf95de` | machine-readable W101 confirmation (includes `index_object_model`, `range_invariance`, `global_order_oracle`, `tier2_role=oracle_only`, `deprecation`, `path_unification`) |
| `.../README.md` | recorded in commit; not self-referential | this receipt/review ledger |

No accepted W77/W78/W93/W95/W96/W97/W98/W99 receipt JSON/MD file or recorded
hash was edited. Additive `DEPRECATED.md` pointers were added under
`token-index-design-w77`, `token-index-prototype-w78a`,
`token-index-prototype-w78b`, `unified-build-design-w93`,
`token-pfp-census-w95`, `token-index-a10-w96`,
`token-index-100g-readiness-w97`, `token-index-direct-w98`; a deprecation
banner was added to `docs/architecture-b-token-index-design-w77c-addendum.md`.
`docs/token-space-index-charter.md` and `docs/remaining-work-plan.md` record
W100/W101 status.

### Confirmation hash verification

Same convention as W77/W93/W99: SHA-256 of canonical JSON with
`confirmation_sha256` excluded (`json.dumps(obj, sort_keys=True,
separators=(',',':'))`, UTF-8).

```python
import json, hashlib
d = json.load(open("gates/receipts/architecture-b/token-space-index/format-guard-w101/design_confirmation.json"))
want = d.pop("confirmation_sha256")
got = hashlib.sha256(json.dumps(d, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
assert got == want == "26c08d4897aeff42a6297a51f3083517e07ffac980281a7af84223d187cf95de"
```

## 1. XSTK2 global format design summary

- **Global object model:** one global virtual sequence
  `S = tokens(doc_0) SEP tokens(doc_1) SEP ... tokens(doc_{D-1}) SEP TERM`;
  `N = token_count + doc_count + 1`; `SEP=100278` after every document
  including empty; exactly one global `TERM=100279` at complete-corpus end;
  `separator_count = doc_count`, `global_terminator_count = 1`.
- **Global tables:** `docs` (`XSTD2`, global token-start rows
  `token_first_global/token_count/flags`) and `token_starts` (`XSTT2`, global
  virtual starts `virtual_start = token_first + doc_id`, tiling `[0,N)`).
- **Global suffix structure:** one global order/structure, one codec per file:
  codec 1 `global_bwt_wavelet_fm_v1` (`global_c_table` `XGTC2`,
  `global_wavelet` `XGWV2`, `global_sa_samples` `XGSA2`, 64-bit global
  coordinates/rank counts) or codec 2 candidate `global_pfp_range_suffix_v1`
  (`XGPR2`) if W100 proposes/operator approves; no per-shard BWT/wavelet/C/SA
  and no per-range independent index.
- **Optional `exec_range_dir` (`XSRD2`):** lexical execution ranges with
  `global_row_start/end`, `global_base`, `global_run_base`, `carry_sha256`
  only; no member ids, no per-range index/terminator, never used for queries,
  excluded from `logical_index_sha256`; range-size invariance required.
- **Optional `span_binding` (`XSPB2`):** direct bound tokenizer/config/vocab +
  raw/docs map span mapping or optional read-only Tier-1 sidecar; no per-token
  spans stored; no mandatory Tier-1 sidecar; no silent re-tokenize/fallback.
- **Versioning / fail-closed:** magic `XSTK2\0\0\0`, `format_version=2`,
  header 560 B, container `xsa-token-space-index-container-v2`, manifest
  `xsa-token-space-index-manifest-v2`; XSTK1 magic/version/shard structures
  refused by name (`TOKEN_INDEX_SHARDED_XSTK1_REFUSED` /
  `TOKEN_INDEX_SHARD_STRUCTURE_FORBIDDEN`); no reinterpretation/migration/
  fallback; SXI2 untouched and mutually refused. No token-chi v1 member.
- **Forbidden in logical/index/format:** `2^30` semantic shards/cap/index
  boundary/algorithm selector, `shard_dir`, `shard_count`, `virtual_base`,
  per-shard `terminator_count`, legacy shard member ids `16..31`, independent
  per-shard indexes, query-time shard aggregation, alternative ordering
  thresholds.

## 2. Query / API contract summary

- Source selector: exactly one of `--token-index` (XSTK2) or `--container`
  (byte SXI2 unchanged); `XSTK1` refused by name.
- One global index/interval/histogram; no shard loop/aggregation/counters;
  status `OFF_CORPUS|FORCED|FORK`; full ascending histogram incl. `SEP`,
  never `TERM`; `raw_support == content_support + sep_count ==
  sum(histogram)`; `sep_count == histogram["100278"]`; `vocab_size == 100278`.
- Exact unchanged `sxgc-arch-b-token-view-next-token-schema-v1` field set/order,
  deterministic JSONL/batch (startup validation once, one object per input,
  `pattern_id == index`, pattern verbatim, fail-closed named refusals).
- Byte spans: direct sidecar-free bound tokenizer/config/vocab + raw + docs map
  default (`span_source=direct_tokenizer`, sidecar counters 0) or optional
  read-only Tier-1 sidecar (`span_source=tier1_sidecar`); no mandatory sidecar;
  no source fallback.
- One global terminator policy/refusal semantics; named XSTK2 refusals listed in
  `query_contract.json`.
- **Range-size invariance:** `logical_index_sha256`, query JSONL, byte spans,
  status/hist/SEP/support identical across >=2 execution range sizes (a
  `2^30`-symbol unit allowed only as an explicitly declared build-time
  execution resource unit, never an index boundary).

## 3. Acceptance/review apparatus update

`gates/path_unification_guard.py`:
- new patterns: `semantic_shard_cap`, `shard_dir_virtual_base`,
  `per_shard_term`, `shard_aggregation`, `logical_ordering_threshold`,
  `legacy_sharded_xstk1`;
- `--extra-register` merges W101 `format_rules_register.json` with the accepted
  W99 register without editing W99 receipts;
- `--check-confirmation` validates `path_unification` plus, for token-index
  scope (`--profile auto|token-index`), mandatory `index_object_model`,
  `range_invariance`, `global_order_oracle`, `tier2_role=oracle_only`,
  `deprecation` references, and rejects numeric `shard_cap`;
- `shard_cap` removed from `REQUIRED_ALPHABET_PARAMS`.

Baseline read-only guard report (W99 + W101 registers): `scanned_files=191`,
`hits_total=837`, `by_class={i:130, ii:147, iii:560}`, `unregistered=0`,
`forbidden=560` expected baseline violations pending W100/implementation;
accepted lanes must show `forbidden=0`. `--check` fails by design at baseline.

## 4. Migration / Emender handshake summary

- **Superseded/reopened:** Emender W77b Q3 (per-shard TERM/shard plan),
  W77b Q6 (frozen greedy `2^30` shard plan), W78A A3 prototype acceptance
  (`accepted_bounded_a3_first_prototype_only`; historical evidence only),
  W77/W77b/W77c/W78A/W78B/W93/W95/W96/W97/W98/W99 sharded architecture
  recommendations, and W77b Q7 operational span source.
- **Preserved:** Q1 token-chi omission, Q2 exact v1 schema/accounting, Q4
  distinct build surface, Q5 local same-machine tokenizer front-end, Q8
  parity/no-mutation/cost intent, Q9 scope/no G4/Pile/serving.
- **New A3/A10/100 GB prerequisites:** see `emender_handshake.json`
  (`new_gate_prerequisites`): global XSTK2 index, one global TERM, no
  shard_dir/virtual_base/per-shard TERM/aggregation, exact query vs frozen
  Tier-2 oracle + independent global order oracle, range-size invariance, exact
  v1 schema, direct sidecar-free spans (optional sidecar), no-mutation, honest
  cost envelope; Tier-2 only read-only `oracle_only`; no G4/Pile/serving/scale
  claim.
- **Production order after W100:** W100 prototype → W101 acceptance → XSTK2
  reader/writer + global query implementation → A3 global → A10 global → 100MB
  → 1GB → 10GB → 100GB global gates → production integration into the one build
  path (SXI2 untouched).

## 5. Open questions

`OQ-W101-1` canonical global suffix codec (codec 1 vs W100 codec 2);
`OQ-W101-2` fail-closed XSTK1 refusal/no migration; `OQ-W101-3` optional
`exec_range_dir` and range-invariance matrix; `OQ-W101-4` direct tokenizer
span default vs optional sidecar; `OQ-W101-5` Emender Q3/Q6/W78A reopening;
`OQ-W101-6` Tier-2 `oracle_only` / 100 GB oracle; `OQ-W101-7` product
implementation authorization and baseline class-iii burn-down. Full text in
`design_confirmation.json` and `emender_handshake.json`.

## 6. Validation / reproduce

```sh
python3 gates/path_unification_guard.py --self-test
python3 gates/path_unification_guard.py --report \
  --extra-register gates/receipts/architecture-b/token-space-index/format-guard-w101/format_rules_register.json \
  --json gates/receipts/architecture-b/token-space-index/format-guard-w101/guard_report.json
python3 gates/path_unification_guard.py --check-confirmation \
  gates/receipts/architecture-b/token-space-index/format-guard-w101/design_confirmation.json
python3 gates/path_unification_guard.py --check \
  --extra-register gates/receipts/architecture-b/token-space-index/format-guard-w101/format_rules_register.json
# expected nonzero at baseline: class-iii baseline violations pending W100/implementation
```

Observed: `--self-test` PASS; confirmation validator
`TOKEN_SPACE_INDEX_CONFIRMATION_VALID`; guard report counts above; `--check`
rc=1 with `PATH_UNIFICATION_GUARD_FAIL: class-iii (forbidden) hits: 560`
(expected baseline; design-only). No build, runtime gate, product edit, or
A10/100 GB run was performed.
