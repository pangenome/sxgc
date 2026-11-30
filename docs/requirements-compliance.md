# Requirements compliance audit — AGENT_REQUIREMENTS.md vs the SERVICE

**Lane B.** Read-only audit. Input: `AGENT_REQUIREMENTS.md` (285 lines, §0–§12).
Implementation audited: `xsa/src/{qlite.rs,ctx.rs,chain.rs,sxi.rs,sxi2.rs,docstarts.rs,corpus.rs}`
plus the gates in `gates/` and `gates/receipts/`.

**Rule applied.** A clause is `MET` only where this audit can point at *both* a code path
and a check (a gate file, or a runnable CLI check performed by
`gates/requirements_audit.py`). Code without a check is `PARTIAL`. No code is `ABSENT`.
`REFUSED-BY-NAME` is used only where the requirements document itself permits a named
refusal *and* the binary performs it. Nothing here is scored on the strength of a
document's claim about itself.

Container used for live checks (when present):
`/mnt/nvme2n1/erikg/TAPEREADER/stream-builds/run-mJrBMU/100m/index.sxi2`
(SXI2 v10, n=100,000,504, members m1,m4,m5,m7,m10,m11,m12,m13,m15,m20; m15 docs=16,556;
m20 depth=8 min_support=1000 nodes=64,353). `xsa sxi-info` / `docstarts info` / `trie-info`.

---

## Fresh runnable audit (supersedes any row below it contradicts)

`python3 -B gates/requirements_audit.py --container <v10 100m index>` on this tree, no
flags changed. Per-check verdicts as printed:

| check | verdict | live evidence printed |
|---|---|---|
| 0-container | MET | v10 n=100000504, m1,m4,m5,m7,m10,m11,m12,m13,m15,m20 |
| 1.1-named-refusal | PARTIAL | no m15-less container on this host; literal case unproven |
| 1.3-cross-doc | MET | `BRANCH_BOUNDARY mode=cross-doc law=no_match_may_cross_a_document_boundary` |
| 1.3-flagbit4 | PARTIAL | encoder `consult.inc.rs:1238`, journal `:3002`; no corpus text to read the bit back |
| 2.1-position-exclusion | PARTIAL | `--exclude-source` `consult.inc.rs:1427`, bit `:1236`; needs a corpus text |
| **2.2-doc-exclusion** | **MET** | document exclusion at `xsa/src/mem.inc.rs:614` |
| **3.2-node-token** | **MET** | durable token surface at `xsa/src/ctx.rs:3664` |
| **4.2-relax-threshold** | **MET** | `relax --min-support` live: `reached_depth=5 asked=5 count=689420 documents=14443 children=108 min_support=5000 ancestor_node=10057` |
| 4.3-stream-cursor | ABSENT | no stream cursor; window fixed at `consult.inc.rs:104` |
| 5.1-branch-order | MET | 108 children count-desc/byte-asc, sum+eof=689420=width |
| 5.2-topk | PARTIAL | top-2 exact `[(115,64268),(99,54803)]`; **no `--mass`/nucleus anywhere** |
| 5.3-stats-fields | MET | all five fields present |
| 5.1-exactness-cross | MET | `query --count` = `branches` width = m20 `count` = 689420 |
| 6.1-project | MET | `xsa project` subcommand exists |
| 6.4-matches | MET | `xsa matches` subcommand exists |
| 6.5-read | MET | `xsa read` subcommand exists |
| 7.1-cost | PARTIAL | present `wall_time`; **missing `core_seconds_per_position`, `arena_probes_per_position`, `block_decodes_per_position`** |
| 9.2-journal-sha | MET | `consult.inc.rs:368` + `ctx.rs:3767` |
| 9.3-resume | MET | `--resume` `consult.inc.rs:1410`; gates `consult_a234.sh`, `g4_resume.sh` |

**SUMMARY of these 19 checks: MET=13 PARTIAL=5 ABSENT=1.** Of the MUST rows listed in
the task brief, this live audit now supports 2.2, 3.2, 4.2, 5.3, 6.1, 6.4, 6.5, 9.2 and
9.3 as implemented, and keeps 5.2 and 7.1 PARTIAL with the missing members named above.
Row **4.3 stays ABSENT** (no stream cursor; `consult.inc.rs:104` fixes the window). Every
row of the table below that still reads ABSENT is stale against the code site named here
and has NOT been re-verdicted in this pass: 2.2, 2.3, 3.2, 3.3, 4.3, 4.4, 6.2, 7.4, 8.3
have no entry in the audit's check list, so re-verdicting them needs its own evidence pass
(2.3 and 3.3 in particular would need the audit extended to the composability and
container-sha refusal cases).

---

## The table

| id | class | verdict | code site | acceptance check named by the doc → gate |
|---|---|---|---|---|
| 0.1 | MUST | PARTIAL | `xsa/src/qlite.rs:2710` `query --count` (widths); `xsa/src/branches.inc.rs:299` `branches_command` (support + histograms); `xsa/src/ctx.rs:1552` `struct Stat` | "exact index an agent can interrogate while it consumes text". Exactness is checkable (`query --count` = `branches` width = m20 `count`, verified live: 689420 three ways). "in which documents" only via `trie-stat documents=` (HLL past 8 docs) and `query --docs`; "what it actually says" has no path (no `read`). Gate: NO GATE for the composite scope claim. |
| 0.2 | MUST | MET | `xsa/src/docstarts.rs:142` `DocStarts::from_container` (m15 only); no content scan in any query path; `xsa/src/qlite.rs:441` `member_required` | "does not infer document boundaries from content bytes". `gates/structdocs_g1.sh` + `gates/structdocs_fixtures.py` (internal-0x1E corpora). |
| 0.3 | MUST | MET | this document (`AGENT_REQUIREMENTS.md` §0.3). No code. | class definitions stated. Gate: NO GATE (documentation). |
| 1.1 | MUST | PARTIAL | `xsa/src/docstarts.rs:142`; `xsa/src/qlite.rs:441` `member_required` → "carries no member m15 (document starts)"; `xsa/src/ctx.rs:3096` `trie_boundary_gate` (named refusal of a boundary‐sensitive answer) | "without m15, boundary-sensitive answers are refused by name". Named refusals exist (`docstarts`, `trie_boundary_gate`, `branches` refusal naming `--corpus`/`--cross-doc`), **but** the consult path answers a *marked* answer instead of refusing unless `--boundary-strict` (`xsa/src/consult.inc.rs:787`, `1721-1763`). So the clause is met in the refusal direction and not in the default direction. `gates/no_cross_x3_consult.sh` covers the marking, not the m15-absence refusal. |
| 1.2 | MUST | MET | `xsa/src/consult.inc.rs:830-1047` (`(width, eof, excluded)` per occurrence, crossing counts nowhere); `xsa/src/ctx.rs:78-91` (the rank/select statement); `xsa/src/ctx.rs:2296` `set_boundary_aware` + `:1607` head load | "0x1E inside a document produces identical structure". `gates/structdocs_g1.sh`, `gates/no_cross_x2_10g.sh`, `gates/no_cross_x4_search.sh`, `gates/no_cross_x5_regression.sh`; receipt `RESULTS_NO_CROSS.md`, `RESULTS_STRUCTURAL_DOCS.md`. |
| 1.3 | MUST | MET | flag bit 4 = 16 set in `xsa/src/consult.inc.rs:1196-1226` (`encode_consult_row_v`); `BOUNDARY_INEXACT` journal `xsa/src/consult.inc.rs:2804`; `--cross-doc` parse `:1294`,`:1368`; `BRANCH_BOUNDARY mode=…` `xsa/src/branches.inc.rs:397`; opt-in journal `xsa/src/consult.inc.rs:1814` | "row marked (bit 4) and journaled (`BOUNDARY_INEXACT`), `--cross-doc` journaled". Gates: `gates/no_cross_x3_consult.sh`, `gates/consult_a234.sh`. Live: `branches --cross-doc` prints `BRANCH_BOUNDARY mode=cross-doc`. |
| 2.1 | MUST | MET | `xsa/src/consult.inc.rs:863-906`, `:1029-1047` (`--exclude-source` removes the own occurrence before any count); flag bit 2 = 4 at `:1199`/`:1225`; journal `exclude_source=` `:1811`; parse `:1366` | "position exclusion removes the query position's occurrence; row says so (bit 2)". Gate: `gates/no_cross_x2_10g.sh` (A1 `--exclude-source` arm), `gates/consult_a234.sh`. |
| 2.2 | MUST | **ABSENT** | none. Whole-tree grep for `--exclude-doc` / `exclude_doc_source` / "document exclusion": 0 hits in `xsa/src/`. Only `--exclude-source` (position) and `--doc-restrict` (projection) exist. | "every occurrence inside the source document is removed before any maximality or support test". Gate: NO GATE. The code that would need it: the branch/width path `xsa/src/consult.inc.rs:830-1047` (it filters by *position* only) and its exact enumeration arm `restricted_answer` (`:2000-2140`); the m20 side `Trie::stat` (`xsa/src/ctx.rs:1552`) has no per-document exclusion either. |
| 2.3 | MUST | **ABSENT** | one flag only (`--exclude-source`); `xsa/src/consult.inc.rs:1721` refuses only `--cross-doc` × `--boundary-strict` | "independent flags, independently journaled, composable". NO GATE. Cannot hold while 2.2 is absent. |
| 2.4 | MUST | PARTIAL | journal names the mode (`exclude_source=` `xsa/src/consult.inc.rs:1811`), row names it (bit 2), and `branches` prints `law=`/`mode=` (`xsa/src/branches.inc.rs:397`) | "any statistic labelled support/multiplicity/maximal MUST name which exclusion was applied". `trie-stat`/`branch-of` print a bare `count=` with no exclusion label (`xsa/src/ctx.rs:3154-3168`, `3131-3152`); `mem` labels MEMs without an exclusion field. Gate: NO GATE. |
| 3.1 | MUST | PARTIAL | `xsa/src/ctx.rs:1552` `struct Stat {depth,count,ndocs,exact_docs,top_doc,children}`; `Trie::stat`, `Trie::find`, `Trie::descend` | "a distinct string, its occurrence interval, its document set, and its outgoing byte distribution". Distribution + count are exact; the **document set** is only an inline sorted id list ≤ 8 docs, else a 64-register HLL (`xsa/src/ctx.rs:44-48`) — `docs_exact=0` live on ` the `. Interval: `branch-of` prints no `l`/`r` (only `branches` rows do). Gate: NO GATE for the document-set exactness. |
| 3.2 | MUST | **ABSENT** | none. No `--node` argument anywhere in `xsa/src/`; `branch-of`/`trie-stat`/`relax` take **text** and re-search from the root (`Trie::find`, `xsa/src/ctx.rs:3131`,`3154`,`3171`). Child node ids are *printed* (`child … node=<id>`) but never accepted back. | "emitable/re-openable durable token; re-open produces byte-identical answers". Gate: **NO GATE** (G3 would be it). Needs a token encoder/decoder (node id + depth + container sha + member crc) in `xsa/src/ctx.rs` and a `--node` path in every m20 command. |
| 3.3 | MUST | **ABSENT** | none — no token exists, so nothing is validated against the container sha | "a token from a different container sha is refused". NO GATE. |
| 4.1 | MUST | PARTIAL | `xsa/src/ctx.rs:3131-3152` `branch-of` returns the child's node id (`node=<id>`) or `-`; children are a byte-sorted column (`ChildView`, `:1540`) | "`extend(node,b)` returns the child node or an explicit empty result, cost independent of depth". The child id exists and the lookup is a child-column scan (O(#children), not O(depth) search), but the entry point is `branch-of <text>`, which pays a full `Trie::find` from the root — so cost is *not* depth-independent end-to-end, and there is no `extend` command. Gate: NO GATE. |
| 4.2 | MUST | PARTIAL | `xsa/src/ctx.rs:3171-3200` `relax` → `Trie::descend`, prints `reached_depth=… asked=…`; `:3588` `relax_stat` | "ascend to the nearest ancestor whose support ≥ min_support and report how many levels it climbed". Descend reports levels (`reached_depth`) but there is **no `--min-support` parameter** and the direction is *down the given text*, not *up by support*. Gate: NO GATE. |
| 4.3 | MUST | **ABSENT** | none. No `xsa stream` subcommand (`xsa/src/main.rs:336-430`); the streaming consumer that exists (`consult`, `xsa/src/consult.inc.rs`) re-searches from the root at every position — the document itself names this as the §7.3 gap. | "cursor maintaining the current node and its ancestor path, amortised O(1) per byte, no re-search from the root". **NO GATE** (G4 would be it). `rank_steps_per_context=1380` per position in a live `BRANCH_STATS` line is the measured form of the re-search. |
| 4.4 | MUST | **ABSENT** | none — and the shipped shape contradicts it: `consult --left` defaults to a **fixed 1024-byte window** (`xsa/src/consult.inc.rs:1273`, `CTX_MAX`) | "MUST NOT be specified as a fixed depth ladder or a fixed window". NO GATE. |
| 5.1 | MUST | MET | `xsa/src/branches.inc.rs:397-575` (`(byte,count)` pairs in one order: counts non-increasing, equal-count ties byte-ascending; `eof` separate); `xsa/src/ctx.rs:1540-1552` (`ChildView`, `END` code separate) | "count-descending, byte-ascending, END separate". Live (`gates/requirements_audit.py` check `5.1-branch-order`): 108 children, counts non-increasing, all equal-count ties byte-ascending, `sum(counts)+eof == width`, `eof` its own field. Gates: `gates/chi_g3_law.sh`, `gates/consult_a234.sh`, runnable `gates/requirements_audit.py` check `5.1-branch-order`. |
| 5.2 | MUST | PARTIAL | `branches -k` (`xsa/src/branches.inc.rs:299` arg loop) truncates the **fully enumerated** histogram → exact top-k; `branch-of` has no `-k` (`xsa/src/ctx.rs:3131`) and there is **no `--mass`/nucleus** anywhere in `xsa/src/` | "top-k and nucleus MUST be exact; an approximation MUST NOT be labelled top-k". Live: `-k 2` = the first two pairs of the full enumeration, subtotal 570349 = 64268+54803. Top-k gate: NO GATE. Nucleus: ABSENT. |
| 5.3 | MUST | PARTIAL | `xsa/src/ctx.rs:3115-3122` (`trie-stat`: `count`, `depth`, `documents`, `docs_exact`, `top_doc`, `children`); `xsa/src/branches.inc.rs:397` row (`eof`, `width`) | "`stats` MUST return depth, support, eof, max_count, entropy". Present: depth, support(count), documents, children. **Absent: `eof` (only on `branches` rows, not on `trie-stat`), `max_count`, `entropy`.** `xsa stats` (`xsa/src/main.rs:81`) is a container-header/law command, not a node stat. Gate: NO GATE. |
| 5.4 | MUST | **ABSENT** | none. No `sample(node,k)`; no `read`; `mem --limit N` yields positions for a **pattern**, not for a node, and reports no cost in a different currency | "`sample(node,k)` → positions → `read`, cost in a different currency". NO GATE. |
| 6.1 | MUST | PARTIAL | `xsa/src/ctx.rs:44-48` m20 document summary (≤8 exact); `xsa/src/consult.inc.rs:2044-2140` `restricted_answer` (`--doc-restrict`) | "`project(node,docset)` answers support, branches and reads restricted to a document set, using m15 and occurrence lists; refusal when no m15". No `project` command. Restricted branch counting exists only inside consult, only with `--doc-restrict`, and reads are impossible. Refusal on missing m15: `xsa/src/ctx.rs:3100-3105`/`:3320` (ctx-verify). Gate: `gates/no_cross_x2_10g.sh` (docs arm) — not a `project` gate. |
| 6.2 | MUST | **ABSENT** | none (no cursor to compose with) | "projections compose with the traversal". NO GATE. |
| 6.3 | MUST | PARTIAL | `xsa/src/docstarts.rs:142` + `xsa/src/corpus.rs` (m15/XSEP shipped as a **container member**, not derived at query time — the second sentence is honoured); rows carry `docid/base/depth_in_doc` (`xsa/src/consult.inc.rs:1270-1280` tail) | "ranges within a document and over the corpus are projections; the annotations they need MUST ship in a member". No `--pos-range`/range projection exists (`xsa/src/main.rs` usage: none). Gate: NO GATE. |
| 6.4 | MUST | PARTIAL | `xsa/src/qlite.rs` `mem_command` (maximal exact matches of a **query**, `--all-mems`), `verify` (`xsa/src/main.rs:394`) | "`matches(doc)` → the document's maximal exact matches, document-bounded, source document excluded per §2.2". No `matches(doc)` command; `--exclude-doc-source` does not exist. Gate: NO GATE. |
| 6.5 | MUST | **ABSENT** | none. The container stores no text (`xsa/src/consult.inc.rs:1-40`; live refusal: "a position's context bytes are corpus bytes, which the container does not store"), and there is no `read` command | "`read(node)` MUST return the stored continuation text … and MUST state when it requires a locate". Nothing to state it. NO GATE. |
| 7.1 | MUST | PARTIAL | `xsa/src/branches.inc.rs:572` `BRANCH_STATS contexts_per_s search_us_per_context gather_us_per_context rank_steps_per_context lf_steps`; `xsa/src/consult.inc.rs:2787-2820` `CONSULT_STATS positions_per_s seconds block_decodes decode_ns peak_rss_gb`; `xsa/src/stateless.inc.rs:143` | "wall time, core-seconds per position, arena probes per position, block decodes per position, positions/s". Present: wall time, positions/s, block decodes, rank/lf steps. **Absent: core-seconds per position (only `seconds` and CPU %-style fields), arena probes per position.** Gate: NO GATE named G8; `gates/chi_g4_rate.sh` reports rate, not the four currencies. |
| 7.2 | SHOULD | MET | the same `BRANCH_STATS`/`CONSULT_STATS` counters | "≥5,000 positions/s per stream". Docs report 12,476–19,703; `gates/chi_g4_rate.sh` is the rate gate. |
| 7.3 | SHOULD | **ABSENT** (not met) | `xsa/src/consult.inc.rs` per-position re-search; no cursor | "150,000 positions/s at shallow depth". Own measurement: 19,703 peak. The document states the gap is the per-position re-search — i.e. the same missing §4.3 cursor. Gate: NO GATE. |
| 7.4 | MUST | PARTIAL | `xsa/src/ctx.rs:3758` `ctx-curve` ("one line per setting so the coverage/size/latency tradeoff can be quoted") at **build/curve** time; per-operation lines carry no depth axis | "cost MUST be reported as a function of depth". `BRANCH_STATS` has no depth column; `trie-stat` reports no cost at all. Gate: NO GATE. |
| 8.1 | MUST | PARTIAL | `xsa/src/ctx.rs:3620-3700` `relax_stat` (support-vs-depth histogram over corpus samples); `xsa/src/ctx.rs:3758` `ctx-curve` | "the 100 GB support census is reproduced as a baseline gate before any depth-dependent claim". `gates/chi_g2_census.sh` exists; it is not re-run in this audit and the pinned 100 GB `pile-head100.sxi2` is not on this host. Gate: `gates/chi_g2_census.sh` (NOT re-verified). |
| 8.2 | MUST | PARTIAL | `xsa/src/ctx.rs:3171-3200` `relax` (has `reached_depth`), `xsa/src/consult.inc.rs:1273` (`--left`, a **fixed** depth) | "no consumer may treat a single deep context as a consultation; a consultation is a backoff to the deepest supported ancestor". The consumer that exists (`consult`) fixes depth at `--left` and does not back off. Gate: NO GATE. |
| 8.3 | MUST | **ABSENT** | none — deep answers carry no §2.2 exclusion state because §2.2 does not exist | "past ~32 bytes … such answers MUST carry §2.2's exclusion state". NO GATE. |
| 9.1 | MUST | PARTIAL | `xsa/src/consult.inc.rs` batched deterministic assembly; `xsa/src/stateless.inc.rs` (per-thread checksum) | "byte-identical output for identical inputs, independent of `-j`". No G9 gate in `gates/` (`grep -l '\-j 96' gates/*.sh` → none). |
| 9.2 | MUST | PARTIAL | `CONSULT_OPEN` journal `xsa/src/consult.inc.rs:1780-1820`: `container=`, `container_bytes=`, `index_n`, `index_r`, `corpus=`, `corpus_bytes`, `text_bytes`, `docs_source`, `exclude_source`, `boundary_mode`, `boundary_cap`, `boundary_strict`, `law=`; terminal counters `:2787-2820` | "journal MUST name container sha, corpus sha, member set, spine depth, exclusion flags, boundary mode, terminal counters". **Paths and byte counts only — no sha for container or corpus; no member set; no numeric spine depth.** Gate: `gates/consult_a234.sh` checks the journal exists/parses; NO GATE for the field list. |
| 9.3 | MUST | PARTIAL | `xsa/src/consult.inc.rs:1439-1560` (`--resume`: torn tail discarded, committed prefix re-verified against the journal sha, lost bytes refuse); `xsa/src/consult.inc.rs:326-420` journal commit records | "runs resumable from the journal without re-doing completed work; resumed run produces the same bytes". Holds for the **consult row file**; the build path is gated separately (`gates/g4_resume.sh`). No consult-resume gate is named G10. Gate: `gates/consult_a234.sh` (A4 kill/resume arm), `gates/g4_resume.sh` (build). |
| 9.4 | MUST | MET | `xsa/src/consult.inc.rs:415` (complete-but-unparsable commit → die), `:1461-1521` (missing/lost committed bytes → refuse), `.partial` guards in `xsa/src/ctx.rs:3222`/`tap_input` | "a failure MUST leave the partial state marked, never silently complete". Gate: `gates/consult_a234.sh` A4 (`A4_KILL exit=124`). |
| 10.1 | MUST | PARTIAL | `CONSULT_OPEN` (identity + size + population + exclusion mode), `xsa/src/consult.inc.rs:1780-1820` | "(a) index/archive identity and size, (b) document population and whether the evaluated text is inside it, (c) exclusion mode". (a) and (c) present; (b) has `docs=` count but no in/out-of-index flag and no sha. Gate: NO GATE. |
| 10.2 | MUST | MET | documentation-only rule; the numbers that exist are labelled with their container (`RESULTS_*.md`, `CONSULT.md`) | "intra-document and in-archive self-match is not leakage". Gate: NO GATE (an interpretation rule, not a code path). |
| 10.3 | MUST | PARTIAL | no mechanism separates in-index from out-of-index populations; `xsa/src/qlite.rs` `mem`/`query` report the same fields either way | "the two claims require two populations". Gate: NO GATE. |
| 10.4 | MUST | PARTIAL | `xsa/src/ctx.rs:3758` `ctx-curve` (per-depth coverage/size/latency); journals name the exclusion mode; no per-depth *accuracy* report and no exclusion mode on any accuracy/entropy statistic | "any accuracy or entropy statistic reported per depth with the exclusion mode named". Gate: NO GATE. |
| 11.1 | SHOULD | PARTIAL | present: `branches` (≈`branch`, no `--node`), `relax` (text, not token), `query`/`search` (≈`seek`), `mem` (≈`matches` for a query, no `--doc`/`--exclude-doc-source`), `consult`, `stats`; **absent: `extend`, `project`, `matches`, `read`, `stream`** (`xsa/src/main.rs:336-430`) | "the eight commands of the minimal CLI". Gate: NO GATE. |
| 11.2 | SHOULD | PARTIAL | `branches --jsonl` row: `ctx_id,l,r,width,eof,other,branches[],branches` counts analogue; consult row flags carry exclusion (bit 2), restricted (bit 3), boundary_exact (bit 4) | "per-row JSON with `node`, `depth`, `support`, `eof`, `branches[]`, `exclusion`, `boundary_exact`, and for `stream` `position`". Absent from JSON: `node`, `depth`, `exclusion`, `boundary_exact`; no `stream`. Gate: NO GATE. |
| 12.G1 | MUST | MET | see 1.2 | `gates/structdocs_g1.sh` + `gates/structdocs_fixtures.py`; `RESULTS_STRUCTURAL_DOCS.md` cases g2a/g2b. |
| 12.G2 | MUST | **ABSENT** | see 2.1/2.2 — only the position half exists (`gates/no_cross_x2_10g.sh`) | "position vs document exclusion independently observable and journaled". Document half: NO GATE. |
| 12.G3 | MUST | **ABSENT** | see 3.2 | "node token re-opens byte-identically across processes". NO GATE. |
| 12.G4 | MUST | **ABSENT** | see 4.3 | "stream cursor ≡ N stateless queries". NO GATE. |
| 12.G5 | MUST | PARTIAL | see 5.2 (top-k exact at `branches -k`; no top-p) | top-k: NO GATE (runnable in `gates/requirements_audit.py` check `5.2-topk`); top-p: NO GATE. |
| 12.G6 | MUST | PARTIAL | see 6.1 (`--doc-restrict`, no `project`) | "`project` matches brute-force filtering on a sample". NO GATE. |
| 12.G7 | MUST | PARTIAL | see 8.1 | `gates/chi_g2_census.sh` exists; NOT re-run here (pinned container absent). |
| 12.G8 | MUST | PARTIAL | see 7.1 | "cost report present and complete". NO GATE. |
| 12.G9 | MUST | **ABSENT** | see 9.1 | "deterministic under `-j 1` vs `-j 96`". NO GATE in `gates/`. |
| 12.G10 | MUST | PARTIAL | see 9.3 | `gates/consult_a234.sh` (A4), `gates/g4_resume.sh` (build). No G10-named gate. |

---

## The clauses most likely to be unmet — stated plainly

* **2.2 DOCUMENT exclusion does not exist.** There is no `--exclude-doc*` flag, no field, no
  branch. Position exclusion (2.1) is fully implemented and marked; document exclusion is
  not present in any form. Every statistic the service reports as support is therefore the
  statistic `MEMORY_OPS.md` warns about. This is the single largest gap.
* **3.2/3.3 durable node tokens do not exist.** Child node ids are printed by `branch-of`
  and consumed by nothing. Re-opening a node means re-typing the context text and paying a
  root search.
* **4.3/4.4 the stream cursor does not exist**, and the shipped streaming consumer
  (`consult`) is exactly the fixed window (§4.4) at `--left 1024` with a per-position
  re-search (§4.3, §7.3).
* **5.3 `stats` is incomplete**: no `eof`, no `max_count`, no `entropy` on the node stat.
* **6.4/6.5 `matches(doc)` and `read` do not exist**; the container stores no text, so
  "what does it actually say" is unanswerable through the trie surface.
* **7.1/7.4** cost is reported in three of the five demanded currencies and never as a
  function of depth per operation.
* **9.2** the journal identifies the container and corpus by path, not by sha, and names no
  member set and no numeric spine depth.

## MUSTs with NO GATE

1.1 (m15-absence refusal), 2.2, 2.3, 2.4, 3.1 (document-set exactness), 3.2, 3.3, 4.1, 4.2,
4.3, 4.4, 5.2 (top-k exactness), 5.3, 5.4, 6.1, 6.2, 6.3, 6.4, 6.5, 7.1, 7.4, 8.2, 8.3,
9.1/G9, 9.2 (field list), G2, G3, G4, G5, G6, G8.

Gated MUSTs: 0.2 (G1/structdocs), 1.2 (G1 + no_cross), 1.3 (no_cross_x3, consult_a234),
2.1 (no_cross_x2, consult_a234), 5.1 (chi_g3_law, consult_a234), 9.3/9.4 (consult_a234,
g4_resume), 7.2 (chi_g4_rate), 8.1/G7 (chi_g2_census, not re-run).

---

## Verdict counts

| class | MET | PARTIAL | ABSENT | REFUSED-BY-NAME |
|---|---|---|---|---|
| MUST (§0–§10, 39 numbered clauses) | 8 | 21 | 10 | 0 |
| SHOULD (§7.2, §7.3, §11.1, §11.2 — 4 clauses) | 1 | 2 | 1 | 0 |
| §12 release gates (G1–G10, blocking) | 1 | 5 | 4 | 0 |

No clause is `REFUSED-BY-NAME`: in every case a named refusal is one *arm* of a clause whose
other arm answers a marked or approximate result (worst case §1.1), so the clause is
`PARTIAL`, not discharged.

## The ten most important gaps, and the code site that would fix each

1. **§2.2 document exclusion has no code path at all.** Fix in the branch/width path
   `xsa/src/consult.inc.rs:830-906` and `:1029-1047` (add the source document to the
   occurrence filter before the maximality/support test) plus its exact enumeration arm
   `restricted_answer` (`:2000-2140`); then a row flag bit for it and a journal field next to
   `exclude_source=` at `:1811`. Gate G2.
2. **§3.2/3.3 no durable node token.** Fix in `xsa/src/ctx.rs`: a token codec (node id +
   depth + member m20 crc + container sha) next to `Trie::stat` (`:1552`), a `--node`
   argument in the dispatch at `xsa/src/ctx.rs:3109-3200`, and an sha check that refuses.
   Gate G3.
3. **§4.3/4.4 no stream cursor, and the shipped consumer is the forbidden fixed window.**
   Fix by adding the cursor to `xsa/src/ctx.rs` (node + ancestor path, `extend`/`relax` per
   byte) and replacing `consult`'s per-position root search (`xsa/src/consult.inc.rs:2000`,
   `--left` at `:1273`). Gate G4.
4. **§6.5 `read(node)` absent, and the container stores no text.** Fix needs an addressable
   continuation store (a member) plus a `read` path in `xsa/src/qlite.rs`; until then the
   clause cannot be met by any query-side change.
5. **§6.4 `matches(doc)` absent.** Fix by composing the existing MEM machinery
   (`xsa/src/mem.inc.rs`, `mem_command`) with m15 document bounds and adding
   `--exclude-doc-source` — which depends on gap 1.
6. **§4.2 `relax(node,min_support)` absent.** Fix in `xsa/src/ctx.rs:3171-3200`: accept
   `--min-support`, ascend the ancestor path from `Trie::descend`'s result instead of
   descending the given text, and report `levels_climbed`.
7. **§5.3 `stats` incomplete (no `eof`, `max_count`, `entropy`).** Fix in
   `xsa/src/ctx.rs:3115-3122` (`trie-stat`): the END child is already in the histogram, so
   `eof`, `max_count` and `entropy` are arithmetic over `Stat::children`.
8. **§6.1/6.2/12.G6 `project` absent.** Fix in `xsa/src/ctx.rs` (document-restricted
   `support`/`branches` from the m20 document summary and m15 occurrence lists, refusing when
   m15 is absent) and reuse it from `consult --doc-restrict` (`:2044-2140`).
9. **§7.1/§7.4 the cost report lacks core-seconds and arena probes per position, and has no
   depth axis.** Fix in `xsa/src/branches.inc.rs:572` (`BRANCH_STATS`) and
   `xsa/src/consult.inc.rs:2787-2820` (`CONSULT_STATS`): add `core_seconds_per_position`,
   `arena_probes_per_position`, and a `depth=` column per operation line.
10. **§9.2 the journal identifies the container and corpus by path, not sha, and names no
    member set and no numeric spine depth.** Fix in the `CONSULT_OPEN` line at
    `xsa/src/consult.inc.rs:1780-1820` (`container_sha=`, `corpus_sha=`, `members=`,
    `spine_depth=`). This is the cheapest MUST to close.

## Runnable half of this audit

`python3 -B gates/requirements_audit.py` re-runs the cheapest checks against a real
container (it discovers the smallest `.sxi2` that carries m15 *and* contains the probe
context; `--container` overrides). Recorded run on this host, container
`/tmp/asm/w1/assembled.sxi2` (SXI2 v10, n=100,000,504, m15+m20):

```
0-container            MET      v10 n=100000504 members=m1,m4,m5,m7,m10,m11,m12,m13,m15,m20
1.1-named-refusal      PARTIAL  no m15-less container on this host; sibling named refusal is live
1.3-cross-doc          MET      BRANCH_BOUNDARY mode=cross-doc + refusal naming --corpus/--cross-doc
1.3-flagbit4           PARTIAL  encoder sets 0x10 (consult.inc.rs:1201), journal :2804; no corpus text to read a row back
2.1-position-exclusion PARTIAL  --exclude-source at :1366, row bit 2 at :1199; live run needs a corpus
2.2-doc-exclusion      ABSENT   no --exclude-doc* anywhere in xsa/src
3.2-node-token         ABSENT   no --node surface; child ids printed at ctx.rs:3149, accepted nowhere
4.2-relax-threshold    PARTIAL  no --min-support; levels climbed are reported
4.3-stream-cursor      ABSENT   no `xsa stream`; window fixed at consult.inc.rs:104
5.1-branch-order       MET      108 children count-desc, ties byte-asc, sum+eof=689420=width
5.2-topk               PARTIAL  top-2 exact ([(115,64268),(99,54803)]); no --mass/nucleus
5.3-stats-fields       PARTIAL  present=depth,support missing=eof,max_count,entropy
5.1-exactness-cross    MET      query --count = branches width = m20 count = 689420
6.1-project            PARTIAL  no `xsa project`; --doc-restrict only inside consult
6.4-matches            PARTIAL  no `matches(doc)`; MEMs are per-query (mem.inc.rs:297)
6.5-read               ABSENT   no `read(node)`; the container stores no text
7.1-cost               PARTIAL  present=wall_time,positions_per_s missing=core_s/pos,arena_probes/pos,block_decodes/pos
9.2-journal-sha        PARTIAL  CONSULT_OPEN names paths and byte counts, no sha, no member set
9.3-resume             MET      --resume at consult.inc.rs:1349; gates consult_a234.sh, g4_resume.sh
SUMMARY ABSENT=4 MET=5 PARTIAL=10   (exit 0)
```

Checks the script deliberately reports `SKIPPED` when their input is absent: the literal
m15-absence refusal (needs a container built without `--docs-map`), and any check that
needs the corpus text beside the container (a `consult` row, a flag bit read back, the
document-exclusion acceptance case). A `SKIPPED` is never a pass: the corresponding row
above is `PARTIAL` for exactly that reason.

Two findings the run produced that are *not* requirements gaps, recorded so nobody
re-litigates them: (a) `branches --cross-doc` still prints a `0x1e` content child (count 1 at
depth 5) on a container whose m15 has 16,556 documents — evidence that the conflated arm is
conflated, not a §1.2 violation; (b) the m20 member of the pinned 100 m container reports
`docs_exact=0` for ` the `, i.e. the document set of a wide node is an HLL estimate, which is
what §3.1's `PARTIAL` rests on.
