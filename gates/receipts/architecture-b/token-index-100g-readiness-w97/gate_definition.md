# Sidecar-free direct-tokenizer full-index 100GB gate definition (W97)

**Status:** definition only. W97 does not run a 100GB build, does not edit
production code, and does not approve any path exception. This gate is a
proposal for a future lane after **W98** streaming direct mode (a), **W99**
path-unification law resolution, accepted caps, and an independent exact oracle
are ready.

**Operator law context:** INFINIGRAM-STYLE full token index: token-order suffix
array/FM over the complete tokenized corpus; tokenization front-end only; **NO
PFP-on-tokens**; **NO Tier-1 sidecar dependency**. One code path after the
symbol-alphabet front-end; any separate token SA/BWT/FM kernel must be a
justified, reviewed/approved self-contained exception (W99), not an assumed
permanent kernel.

## 1. Preconditions (all required before launch)

| Precondition | Evidence required |
|---|---|
| W98 streaming direct mode (a) merged on main | code lane receipt; direct inputs accepted without Tier-1 sidecar; one-shard-at-a-time streaming |
| W99 path-unification decision approved | written operator/Emender decision listing any approved byte/token exceptions and shared generic symbol-engine contract; no PFP-on-tokens |
| Caps accepted | operator/Emender approval of storage/wall/RSS/scratch/query target and hard caps in this receipt (or amended numbers) |
| Independent exact oracle ready | oracle implementation calibrated read-only against frozen A3/A10 Tier2 oracles; 100GB pattern set pre-registered (path + SHA-256) before build/acceptance |
| Assets unchanged | raw prefix, pilemap100, W92 container, tokenizer/config/vocab hashes match `asset_audit.json`; no Tier1/Tier2/container/Emender mutation |
| Local space | `free_bytes >= 2*projected_output + 32GiB + 10%` (~161 GB at 58.8 GB output) on scratch/output filesystem; no cross-machine transfer |
| Host isolation | isolated worktree/scratch; `env -i`, `taskset`, GNU `/usr/bin/time -v`; load/free/mem before/after recorded; no concurrent heavy job |

**Do not launch if any precondition is false.** No partial/alternate builder,
no Tier-2 G4/serving/scale claim, no cross-machine staging.

## 2. Bound inputs

- raw: `/mnt/nvme1n1/erikg/w97/raw100g/pile-head100.txt`
  (`100,000,000,000 B`, SHA-256
  `de79fe96057b604a71513770111f246ab0e936d3cf56415bcc5a43bba60bbbfd`);
- map: `/mnt/nvme2n1/erikg/pilemap100` (`seps.bin` `daab7cf7…`,
  `meta.bin` `ae89d3d8…`, `MANIFEST.json` `65cce205…`; required subset
  614,588,010 B; content policy `xpm1_pile_seps_meta_v1`);
- tokenizer front-end: `/mnt/nvme2n1/erikg/emend/olmicro/models/275m/tokenizer.json`
  (`7,137,558 B`, `18e309ad…`) and `tokenizer_config.json` (`332 B`,
  `61ee5d65…`); vocab_size `100,278`, canonical vocab hash `865b2fe9…`;
- optional canonical container binding: W92 index
  `/mnt/nvme1n1/erikg/w92/100g-default/out/index`
  (`69,146,841,904 B`, `312958d1…`; reference identical; m15
  `950ad605…`, `doc_count 16,119,767`, `text_len 100,000,000,000`), if used
  by W98 direct mode; no Tier-1 sidecar; no Tier-2 input;
- output: new path under a fresh local directory (never overwrite, never inside
  bound input/asset trees).

## 3. Required build behavior (gate assertions)

1. Explicit direct mode (a) selection; **no** `--validate-against-tier1` /
  Tier-1 sidecar requirement; referenced tokenizer/config/vocab hashes are
  bound; no silent re-tokenization/fallback; no unknown flags/env/legacy path.
2. Streaming document-disjoint shards in m15 ordinal order: at most one
  shard's `S_s`/SA/BWT/wavelet working set resident at a time; `N_s = tokens_s
  + docs_s + 1 <= 2^30`; single doc `tokens+2 > 2^30` refuses
  `TOKEN_INDEX_DOC_EXCEEDS_SHARD_CAP`; `SEP=100278` after every doc including
  empty; one `TERM=100279` per shard; no cross-document token; content IDs
  `0..100277`, SEP/TERM never stored in content stream.
3. Direct locality/identity checks in the same local pass: raw length/SHA; map
  seps/meta header/tiling/anchors; tokenizer/config/vocab hash/policy;
  UTF-8/tiling/decode equality per doc; framing `0x1E` at `offset+length` for
  non-last docs; partial-tail last doc; container/m15 binding if used; pre/post
  no-mutation hashes; local regular paths only.
4. Deterministic greedy shard plan and plan digest independent of `-j`
  scheduling; output SHA identical for allowed `-j` values (if W98 supports
  `-j`); atomic `.partial` publish; scratch journal/resume/foreign-plan
  refusal; no partial publish; output exists refusal.
5. No `PFP-on-tokens`, no token-PFP lab integration, no second token builder,
  no separate token optimization track, no silent byte/token fallback.

## 4. Gate stages

- **G0 preflight (read-only):** verify assets/identity/disk/free/load;
  record stat snapshot; confirm W98/W99/caps/oracle preconditions.
- **G1 oracle calibration (A3/A10 read-only):** run independent oracle
  implementation against frozen A3/A10 Tier2 oracles and require exact match;
  no mutation of Tier1/Tier2/frozen assets. This validates oracle correctness
  before 100GB use.
- **G2 pre-register 100GB pattern set:** write pattern list + SHA-256 and oracle
  plan under future gate receipt dir; no post-hoc selection.
- **G3 100GB direct oracle pass:** run independent streaming exact oracle over
  full raw100GB + pilemap100 + tokenizer/config (bounded memory/workers),
  producing expected answers and oracle receipt; record wall/CPU/RSS/caps;
  no persistent index/token stream required; no Tier1/Tier2 mutation.
- **G4 100GB build:** run W98 direct `xsa token-build` with caps; record wall,
  CPU, peak RSS (GNU/VmHWM), scratch/disk ledger, output bytes/SHA, shard plan
  rows/digest, per-phase timings, loadavg; assert caps not exceeded; on any cap
  breach or refusal stop/NO-GO and report exact numbers.
- **G5 internal validation/no-mutation/determinism:** run `XSTK1` open
  validation (member SHA, directory/footer, rank/wavelet/C/SA sample/docs/
  shard tiling); verify output SHA with a second build under `-j` invariance
  (where supported) or documented deterministic repeat; verify stat snapshot
  `changed_paths=[]` for all bound assets + Tier1/Tier2/Emender receipts.
- **G6 query parity/cost:** run sidecar-free `xsa token-view --token-index`
  over pre-registered patterns for `next-token`/`count`/`branch` (and only
  include `--op query` if W98 defines sidecar-free spans); compare every record
  field-for-field with G3 oracle: status, raw_support, content_support,
  sep_count, full ascending next-symbol histogram incl. SEP and never TERM,
  vocab_size=100278, accounting; check exact v1 schema field order, byte-path
  counters truthfully 0, stderr index counters; `--repeat` determinism; query
  startup/cold/warm latency, RSS, open fds, cap compliance.
- **G7 go/no-go receipt:** report exact pins, caps compliance, parity, no
  mutation, residual risks/open questions. No Tier2 G4/serving/scale claim.

## 5. Required refusal/negative checks

- Missing/unknown `--input-mode`, unknown flags, or attempted Tier-1-sidecar
  dependency in direct mode; non-local/URL/remote paths; missing tokenizer or
  config; tokenizer/config/vocab hash mismatch; tokenizer policy/edge fixture
  mismatch; raw/map/container/m15/seps/meta hash mismatch; map tiling/doc-count
  mismatch; invalid UTF-8 document; token ID `>=100278`; doc over shard cap;
  output exists; output/scratch inside bound input tree; foreign/corrupt
  scratch; non-deterministic repeat; exact-budget overrun for occurrence ops;
  any silent fallback between modes/sources or PFP-on-tokens path.
- At least one malformed/corrupt asset case per class must fail closed with its
  named refusal and no output publish; no mutation of the bound/frozen inputs.

## 6. No-mutation snapshot (must be `changed_paths: []`)

Stat/hash snapshot (pre/post) including at least:

- fresh raw prefix, `pilemap100/{MANIFEST.json,seps.bin,meta.bin}`, W92 index,
  reference index, tokenizer.json/config;
- A10 Tier1 manifest/files (historical reference, read-only), A10 Tier2
  reference manifest/files, A10 pattern oracle/query eval report, A3 Tier1/
  Tier2 frozen assets;
- Architecture B W77/W78/W93/W95 receipts and source files;
- no Tier1/Tier2/container/Emender accepted path written; no raw/container
  write.

## 7. Caps (proposal — must be accepted before launch)

| Cap | Target | Hard |
|---|---:|---:|
| XSTK1 output storage | ≤64 GB | ≤80 GB (explicit amendment if exceeded; otherwise NO-GO) |
| Total build wall | ≤8 h | ≤24 h |
| Peak RSS per shard | ≤24 GiB | ≤32 GiB |
| Total RSS | — | ≤512 GiB |
| Scratch disk | `free >= 2*projected_output + 32 GiB + 10%` (~161 GB at 58.8 GB) | refuse with numbers if not met |
| Query startup cold | ≤60 s | ≤180 s (sidecar-free validation policy open) |
| Query warm next-token | mean ≤10 ms, p95 ≤50 ms | recorded honestly; no serving claim |
| Query peak RSS | ≤1 GiB | — |
| Open fds | ≤32 or shard_count+8 | — |

Storage projection ~58.8 GB; wall projection ~3–6 h core + ~0.5–1 h
tokenization front-end reference; RAM per-shard bound by `2^30` symbol cap.
All are projections/proposals pending W96/A10 measured and W98 streaming.

## 8. Oracle design

Use **Option 1** from `oracle_plan.json`: independent streaming exact oracle
over full raw100GB + pilemap100 + tokenizer/config, calibrated read-only on
A3/A10 frozen Tier2 oracles, pre-registered pattern set, exact
histograms/support/status/SEP/accounting, no persistent index/token stream, no
Tier-1/Tier-2 mutation, no G4/serving/scale claim. 100GB Tier2 G4 oracle is
absent/unauthorized and must not be built or mutated.
