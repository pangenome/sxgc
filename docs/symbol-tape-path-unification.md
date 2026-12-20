> **DEPRECATED AS ARCHITECTURE (2026-12-20, operator ruling).** The `2^30`
> document-sharded token-index design, per-shard `TERM`, independent per-shard
> BWT/FM, and query aggregation are rejected. Tier-2 is retained only as a
> frozen positive-control/oracle. The governing work charter is
> [`docs/token-space-index-charter.md`](token-space-index-charter.md): one
> global token suffix order, one global terminator, generic symbol-PFP/range
> engine shared with bytes, execution ranges only as lexical partitions.

# Symbol-tape path unification — operator law of one build code path after the alphabet front-end (W99)

**Status:** DESIGN + BOUNDED AUDIT (Lane W99) — no product source edit, no
build, no runtime gate, no A10 / 10 GB / 100 GB / Pile run, no Emender /
Tier-1 / Tier-2 / container mutation, no push/merge. Baseline SXGC main
`fbf8e876` (`docs: enforce single symbol-alphabet build path and open W99
path-unification audit`). Isolated worktree; one writer.

**Operator ruling being enforced.** After the alphabet front-end there must be
exactly one build code path; the only orthogonal input element may be the
symbol alphabet (plus clearly justified, self-contained edge adapters). No
hacky alphabet-size thresholds, alternate ordering algorithms, scale-based
build systems, or hidden fallbacks. Every exception must be named and approved
in review/acceptance.

**This deliverable.** A candid exception register for the current system, a
single generic symbol-tape engine design for both byte and token alphabets, a
re-evaluation of the W95 token-PFP NO-GO under the law, the minimal explicit
operator exception required if the generic engine is not adopted as the sole
builder, an acceptance/review process with a mandatory `path_unification`
section and static guard prototype, and exact open questions for the operator.

Machine-readable companions:
`gates/receipts/architecture-b/path-unification-w99/`
(`README.md`, `design_confirmation.json`, `exception_register.json`,
`requirements_matrix.json`, `guard_report.json`), plus the bounded lab guard
`gates/path_unification_guard.py` and core Lean invariant
`lean/SymbolTapePath.lean`.

---

## 0. Scope, law, non-negotiables, and what W99 does not do

In scope (design + bounded read-only audit only):

- Audit every place in the current byte and token build/query stack where
  build logic branches by alphabet size/type, algorithm, scale/threshold,
  compatibility/legacy route, output/query adapter, or sidecar/direct input
  mode; classify each as (i) mathematically/artifact-required adapter, (ii)
  resource-scheduling/data-driven census policy that must be shown
  output-invariant, or (iii) forbidden alternate algorithm/threshold/fallback.
- Design one generic `SymbolTape -> symbol-PFP/recursive-PFP/symbol-range/chi`
  construction/query engine for both byte and token alphabets, with
  artifact/query codecs only at the edges.
- Determine whether token direct SA-IS/BWT/wavelet/FM can be eliminated in
  favor of that engine, and whether byte PFP/recursive/range machinery
  generalizes to the token alphabet at acceptable cost; re-evaluate the W95
  NO-GO with census/cost delta, storage/time, query exactness, the `2^30`
  shard plan, and SEP/TERM/no-cross policy.
- If generic PFP is not feasible/acceptable as the sole builder, name the
  minimal explicit operator exception (self-contained, justified) instead of
  hiding it.
- Propose the acceptance/review process: mandatory `path_unification` receipt
  section, static guard, reviewer checklist; include a bounded guard prototype
  and a core Lean invariant.

Out of scope / not authorized by W99:

- No product-source edit, no `xsa` build, no discovery/runtime gate, no
  container rebuild, no Tier-1/Tier-2/Emender edit or frozen-asset mutation.
- No A10 / 10 GB / 100 GB / Pile / serving / scale / generation / task claim;
  no re-run of W95 census, W96/W97/W98, or any 10 GB/100 GB gate.
- No new product flags, alternate builder, hidden gate, or token-χ member.
- No re-litigation of frozen accepted decisions: SXI2 v10 canonical bytes,
  XSTK1 v1 layout, W67/W77/W77b/W77c/W78A/W78B token-index contracts,
  W92 100 GB byte pin, W93 D1/D2/D3/D4/D5/D6/D7, W95 NO-GO evidence.
- `docs/remaining-work-plan.md` is not rewritten here; parent records the lane
  outcome.

Carried non-negotiables:

1. **Canonical byte container `SXI2 v10` is immutable and shared.** It is the
   sole byte occurrence/span authority; its reader refuses other shapes by
   name. XSTK1 is an optional derived per-tokenizer artifact, never an SXI2
   member.
2. **Exactness by default.** No sampling, shortlist, truncation, hidden
   fallback, legacy reader, or environment-selected output.
3. **SEP/TERM policy is frozen.** Byte boundaries come only from the explicit
   document map (`m15` / XSEP / XPM1), never inferred from bytes, and one of
   the 256 byte values must be unused for the END code
   (`xsa/runtime/pfp/parse.cpp:411`). Token content IDs are `0..100277`;
   virtual `SEP=100278` after every document including empty; virtual
   `TERM=100279` once per shard; TERM is never in a pattern or histogram; no
   token pattern crosses SEP; EOS `100257` / PAD `100277` are ordinary content.
4. **One `xsa` binary, flags-free product build routes, named fail-closed
   refusals, atomic no-replace publish.**
5. **A3-first exact pins.** Any future unification lane must preserve the
   accepted byte A3/10 GB/100 GB pins and token A3 mode (a)/(b) pins and stop
   on mismatch.

**W98 status in this baseline.** `docs/remaining-work-plan.md` dispatches W98
(direct tokenizer mode (a) streaming per `2^30` shard, sidecar-free) but the
`fbf8e876` tree contains no W98 receipt or code change. W99 therefore audits
the current W78A/W78B token build as-is and lists W98 impacts in §8.

---

## 1. Executive verdict

1. **The operator law is currently violated.** The system has two full build
   paths (byte PFP/Route/Emit → `SXI2 v10` vs token direct SA-IS/BWT/wavelet/FM
   → `XSTK1 v1`), byte-internal alphabet/scale thresholds
   (`alphabet < n`, `n >= 16`, `n >= 8 GiB` vocab-writer switch), many
   environment-gated controls/fallbacks, and compatibility/legacy routes. The
   full candid register has **37 entries** in
   `exception_register.json`: **15 class (i) adapters**, **8 class (ii)
   scheduling/census policies**, **14 class (iii) forbidden alternate
   algorithms/thresholds/fallbacks**.
2. **The biggest conflict is not the alphabet size.** It is that byte PFP
   construction and token direct SA-IS/BWT/wavelet/FM construction are two
   different ordering algorithms. W95 proved that generic token-PFP is
   order-exact against direct token suffix order, and then rejected it on
   **performance** (`NO-GO`). Under this law, a performance-driven algorithm
   fork is still an algorithm fork: it must be an explicit operator exception
   with a self-contained justification and revisit trigger, not hidden inside
   an accepted "NO-GO".
3. **A single generic symbol-tape engine is technically feasible for the PFP
   construction core** because `pfp_parse`/`pfp_lift`/`stream_rank` already
   operate on numeric symbols in `ids` mode, and W95 verified exact order on a
   token-ID tape (fixture, A3, ~100 MB slice; `rep_order_bad=0`). But the
   full path cannot be one opaque engine without either (a) changing canonical
   SXI2 v10 bytes (forbidden) or (b) keeping two thin artifact/query codecs
   whose mathematical objects differ (SXI2 byte run/χ/m20 + qlite vs XSTK1
   wavelet/FM + token query). The range/digit/χ machinery is also currently
   byte-specialized (9-bit digits / 256-byte assumptions) and generalizing it
   to a 100,280-symbol token alphabet is substantial work with no measured
   end-to-end benefit.
4. **Recommended position.** Unify the front-end contract
   (`SymbolTape`/`DocumentTable`/`Alphabet`/`SepTermPolicy`/`ShardPlan`) and
   the generic symbol-PFP/recursive/range construction core, keep exactly two
   thin named **artifact/query adapters** (SXI2 v10 byte; XSTK1 v1 token), and
   request an explicit, self-contained **direct-token-SA performance
   exception** (W93 D1) because W95 shows generic token-PFP adds ~0.381 B/sym
   L1 build metadata (~16% of final core at A10/Pile projection), recursion
   does not pay (`owned+m<n` false at every level), final XSTK1 storage is
   unchanged, and the `2^30` shard cap removes the direct SA memory cliff.
   The law-strict alternative (generic token-PFP as the sole token builder) is
   available but requires a new end-to-end parity/cost lane and blocks
   W96/W97/W98 token gates until proven.

---

## 2. Candid exception register (summary; full evidence in JSON)

Full machine-readable register:
`gates/receipts/architecture-b/path-unification-w99/exception_register.json`.
Classes:

- **(i) mathematically/artifact-required adapter** — cannot be removed without
  changing the order object, canonical artifact schema, or exact query
  semantics; must be a thin named edge adapter containing no ordering
  algorithm and no thresholds.
- **(ii) resource-scheduling / data-driven census policy** — allowed only if
  shown output-invariant (proof + forced-path parity test) and listed in the
  approved threshold register; never changes order/artifact/query semantics.
- **(iii) forbidden alternate algorithm/threshold/fallback** — must be removed,
  refused by name, or explicitly approved by the operator with justification,
  scope, evidence and revisit trigger.

### 2.1 Class (i) — mathematically/artifact-required adapters (15)

| ID | Adapter | Evidence (baseline `fbf8e876`) |
|---|---|---|
| EX-A1-BYTE-ALPHABET | bytes `0..255` + unused END code | `xsa/runtime/pfp/parse.cpp:411`; `docs/build-pfp.md` |
| EX-A2-TOKEN-ALPHABET | content `0..100277`; SEP=100278, TERM=100279, σ=100280 | `xsa/src/token_index.rs:39-48`; `token_build.rs:880-906` |
| EX-A3-SEP-TERM-POLICY | byte m15/XSEP/XPM1 vs token structural SEP/TERM | `build_pfp.rs:1896-1911`; `token_index.rs:39-48`; `token_build.rs:627-700` |
| EX-A4-INPUT-MODE-TOKEN | `--input-mode tier1-sidecar` vs `builtin-tokenizer` | `token_build.rs:157-193,627-700`; W78A core parity |
| EX-A6-TOKEN-VALIDATION | mode (a) token-for-token/byte-roundtrip Tier-1 validation; mode (b) `Tier1::open` | `token_tokenizer.rs:1969-2000`; `token_build.rs:833-967` |
| EX-A7-TOKEN-POLICY-BINDING | Tier-1 policy A3/A10 name/id binding | `token_build.rs:1114-1123`; `token_index.rs:49-50` |
| EX-A8-SHARD-CAP | `N_s <= 2^30`, greedy doc-disjoint shard plan, 32-bit SA bound | `token_index.rs:48,226-259`; `token_sa.rs:1-10` |
| EX-A9-TOKEN-FORMAT-CONSTANTS | ALPHABET 100280, 17 wavelet levels, 512-bit rank blocks, stride 64, C table | `token_index.rs:39-52,763-790,985-995` |
| EX-A10-BYTE-FORMAT | SXI2 v10 member set/flags; qlite single supported shape | `qlite.rs:420-537`; `sxi.rs:88-126`; `sxi2.rs:1-63` |
| EX-A11-QUERY-ADAPTER | token-view exclusive `--container`/`--token-index`; shared v1 schema emitter | `token_view.rs:237-316,795` |
| EX-A12-CONTAINER-BINDING | `--container` assertion vs Tier-1 manifest | `token_build.rs:666-677`; `token_view.rs:1059-1065` |
| EX-A13-FORMAT-SEPARATION | SXI2/XSTK1 readers refuse each other by name | `token_index.rs:1-14`; `qlite.rs:475-487` |
| EX-A14-M16-NAMES | optional additive names member | `build_pfp.rs:1896-1911`; `docs/build-pfp.md` |
| EX-A15-TOKEN-CHI-OMISSION | byte carries m5 χ; XSTK1 v1 omits token-χ | `token_index.rs:1-14`; W77/W78 design |
| EX-A16-PFP-ALIAS | `--pfp` compatibility CLI alias for the default route | `build.rs:49-52`; `build_pfp.rs:1002` |

### 2.2 Class (ii) — resource-scheduling / data-driven census policies (8)

| ID | Policy / threshold | Evidence & status |
|---|---|---|
| EX-A5-MODE-A-BUFFERING | mode (a) currently buffers all shard sequences (`Vec<Vec<u32>>`); mode (b) reads per shard | `token_build.rs:834,844-847,1024-1027`. Same core bytes (A3 mode parity); at A10 (~2.46 B tokens × 4 B ≈ 9.8 GB) and 100 GB (~10× ≈ 98 GB) buffering is a scale blocker; W98 must make mode (a) streaming per `2^30` shard. |
| EX-T1-LIFT-CENSUS | `m>=2 && 2*m<=n && (!kernel_fits || owned+m<n) && lift_bytes<=free`; `kernel_fits = required <= memory` | `build_pfp.rs:1570-1576,1621-1625`. W95: recursive lift equals direct ranks on fixture/A3/slice; token recursion rejected because `owned+m<n` false every level. **Allowed candidate** if `alphabet<n`/`n>=16` removed and forced direct-vs-lift parity added. |
| EX-T2-GEOMETRY | groups=`clamp(n/6.25MB,1,512)`, workers/lanes≤min(affinity,256), prep≤32, target `clamp((n+1)/100,1MiB,100M)`, grant≤1 GiB | `build_pfp.rs:356-407`. Journal contract: grant/`-j` change schedule, never bytes (`build_pfp.rs:449-457`). Forced geometry parity matrix required. |
| EX-T3-VOCAB-BUCKETS | ordinary scatter vs bucket writer by `--vocab=buckets` or hard-coded `n >= 8 GiB && bucket_fits` | `build_pfp.rs:4298-4309`; `parse.cpp:195-270,617-624`. Claimed same vocab bytes; **not yet proven by forced both-writers parity**. Hard 8 GiB threshold is a scale switch and must be approved or removed. |
| EX-T4-RETAINED-OVERSIZE | retained (`load<=slot_cap`) vs oversize (`>slot_cap`); `PFP_WIRES_RUN_FALLBACK reason=nonoversize|unsupported_range` selects bounded two-pass grid | `range_fragment.cpp:9021-9048,9714,9818-9846`. W88/W91/W92 exact parity across all-oversize and mixed; named reason logged. Forced mixed-matrix parity still required. |
| EX-T5-DIRECT-M1 | direct final-m1 streaming (`XSA_RANGE_DIRECT_M1_TMP`, `DirectM1Stream`, deferred mask, credit-overflow fallback/rebuild) | `range_fragment.cpp:8959-9000`; W91 mixed parity and 100 GB W92 (512/512 direct, 30,646,092 blocks exact). Named fallback; env selector must be whitelisted/approved. |
| EX-T6-CHI-BACKING | χ union sorted/external chunk vs immediate bitmap/bucket by `raw_fits` and `chi_witness::select`; env overrides `XSA_FINISH_CHI_SORTED_UNION`/`XSA_FINISH_CHI_BUCKETS` | `range_fragment.cpp:2741-2757`. All backings must produce byte-identical m5 χ; forced parity receipt not yet recorded. |
| EX-T7-TOKEN-J | token `-j` parsed/recorded but build loop is sequential; W78A `-j 1`/`-j 4` output SHA identical | `token_build.rs:55-95,968-1095`; W78A receipt. Scheduling-only; W93 P5 may wire shared workers with invariance. |

The register JSON is authoritative for exact `output_invariance` wording and
required tests.

### 2.3 Class (iii) — forbidden alternate algorithms/thresholds/fallbacks (14)

| ID | Violation | Required action |
|---|---|---|
| EX-F1-DIRECT-TOKEN-SA | Direct token SA-IS/BWT/wavelet/C/SA-sample kernel instead of generic symbol-PFP/recursive/range | Explicit operator exception (recommended) or mandate generic token-PFP + new end-to-end gate. **Biggest conflict.** |
| EX-F2-W95-PERF-FORK | W95 NO-GO is a performance-driven algorithm fork (generic token-PFP order-exact but rejected on cost) | Operator must approve the performance exception or overturn W95. No hidden middle ground. |
| EX-F3-ALPHABET-BRANCH | `n >= 16 && (!kernel_fits || alphabet < n)` recursive-parse trigger (`build_pfp.rs:1572-1576`) | Remove alphabet-size/tape-size trigger; replace with measured data-driven census; forced-census parity test. |
| EX-F4-ENV-DEFAULT | 111 unique environment variable names appear across `xsa/src`/`xsa/runtime` (controls, debug/AB switches, build tool paths, internal temp dirs); guard reports 149 env-toggle hits alone | Audit every variable; whitelist diagnostic-only or remove/refuse product-affecting selectors. One flags-free product path. |
| EX-F5-SA-STRIDE | `XSA_SA_STRIDE` (4..10) changes m11 SA sampling — artifact bytes, not schedule (`build_pfp.rs:186-198,687`) | Pin constant or approve as versioned artifact parameter; remove env control. |
| EX-F6-HASH-SPLIT | `--naming=hash-split` experimental naming on default route (`build_pfp.rs:1048,4243`; `parse.cpp:617-623`) | Remove/refuse or operator-approve with output-invariance proof. |
| EX-F7-TYPED-NAMING | `--naming=typed`/`--typed-scratch` retired and refused; typed binary remains (`build_pfp.rs:1049,1104-1108,4117-4128`) | Keep refused; remove dead branch in cleanup. |
| EX-F8-LEGACY-ROUTE | `BuildRoute::Legacy` + `chain.rs` row pipe reachable by `--tape`/`--bin`/`--selftest` or old `--input --scratch` spelling (`build.rs:1-95`; `build_pfp.rs:415-433`) | Confine non-raw adapters to front-end dataset materialization; refuse/remove legacy build chain. |
| EX-F9-SHARDS-BANDS | `--shards/--bands/--scanners/--consumers/--range-summaries` legacy band path refused for raw builds (`build_pfp.rs:415-433`) | Keep refused; no scale-based build system. |
| EX-F10-FUSED-PROTOS | Env-gated fused W40-W43 prototypes (`ONE_EXPANSION_FUSED_*`, `BOUNDARY_FUSED`, `BOUNDARY_LOCAL_WIRES`; `range_fragment.cpp:7838-7850,8910-8920,8992-8993`) | Keep compiled off/refused; remove env activation or approve + parity. |
| EX-F11-M20-LOOKUPS | `XSA_M20_LOOKUPS` alternate context lookup modes (`build_pfp.rs:3901-3930`; `rows.cpp:2130`) | Keep refused for raw product; remove env selector and dead modes. |
| EX-F12-REPAIR-LEDGER | `RepairLedgerMode` Off/Memory/Compact; stale `PFP_REPAIR_LEDGER` refused; compact default (`repair_ledger.hpp:42-62`) | Keep compact unconditional; remove dead modes/env. |
| EX-F13-LEGACY-COLUMNS | Legacy u64 columns refused by `refuse_legacy_columns` (`build_pfp.rs:4064`) | Keep refusal; no legacy reader/fallback. |
| EX-F14-TOKEN-EMIT-REFRESH | `--emit-tier1`/`--refresh-tier1` deferred and refused (`token_build.rs:110-145`) | Keep refused; any future implementation is a front-end artifact adapter, not an alternate route. |

**Guard baseline result (prototype).** `gates/path_unification_guard.py
--check` currently fails as expected: 649 registered hits (i=115, ii=147,
iii=387, unregistered=0) across 191 scanned files. The guard is deliberately
limited to a curated pattern table and skips comment-only lines; it is a
review trigger, not a proof. The 387 class-iii hits include many internal env
controls and legacy comments/strings that still require per-line reviewer
disposition; the register is the allowlist that must be burned down.

### 2.4 Biggest conflict (explicit statement)

**Byte PFP/Route/Emit construction vs token direct SA-IS/BWT/wavelet/FM
construction is a fork between two ordering algorithms, not an alphabet
parameterization.** W95 proved generic token-PFP/recursive-PFP is order-exact
against direct token order (all-position checks; recursive lift equals direct
ranks), then rejected it because the token phrase dictionary is near-unique,
recursive levels do not pay, and metadata is additive with no final-storage
benefit. That rejection is a **performance-driven algorithm fork**. Under the
operator law it cannot be left implicit in a NO-GO; the operator must either
approve it as a self-contained exception or mandate the generic token-PFP
builder.

---

## 3. Re-evaluating W95 under the law

W95 (`gates/receipts/architecture-b/token-pfp-census-w95/`) is bound as
read-only evidence; W99 did not re-run it. Facts used:

### 3.1 Order exactness and SEP/TERM/no-cross (already proven)

- Fixture 13 docs / 1,757 tokens / N=1,771, full and doclocal variants:
  all-position `starts_order_equal_direct`, `owned_order_equal_direct`,
  prefix-free, recursive-level order exact, `sep_terms_no_cross_doc` all true;
  L1 full m=78/k=63/owned=1,658; doclocal m=84/k=66/owned=1,637.
- A3 N=835,804, docs=2,209, content tokens=833,594: full L1 m=26,627, k=25,511,
  owned=802,680 (owned/N=0.9604), metadata 206,488 B; L2 m=904/k=888/owned=
  26,611 (0.9994); L3 m=26/k=26/owned=904; L4 1/1/26; all-level metadata
  212,459 B; full-tape `rep_order_bad=0`; recursive lift equals direct ranks;
  lab vs `pfp_parse ids` byte-identical. Doclocal L1 m=28,157/k=26,991/owned=
  800,966, metadata 218,428 B; `sep_occ=2,209=docs`.
- ~100 MB tokenized slice N=25,018,352, docs=17,036, content tokens=25,001,315:
  full L1 m=807,590, k=788,216, owned=24,711,249 (0.9877), metadata 9,536,256 B
  (0.38117 B/sym); L2 m=26,157/k=26,104/owned=807,055 (0.9993), metadata
  209,106 B; L3 803/803/26,157; L4 25/25/803; L5 1/1/25; all-level metadata
  9,750,787 B (0.390 B/sym); full-tape `rep_order_bad=0`, max adjacent token
  LCP 7,423, mean 8.15979; recursive lift equals direct ranks; lab vs
  `pfp_parse ids` byte-identical. Doclocal L1 m=819,683/k=799,969/owned=
  24,707,564 (0.9876), metadata 9,678,652 B; `sep_occ=17,036=docs`; full L1
  `sep_occ=21,057` (21,048 types), `term_occ=1`.
- Policy variants: full-tape SEP-as-symbol is simpler and has fewer
  phrases/types/metadata than strict doc-local no-cross-doc phrases; both are
  order-exact and prefix-free. Any future token-PFP backend should prefer
  full-tape; doclocal remains only if phrase-level document containment is
  explicitly required.

### 3.2 Recursive lift / deepest sort input

Inherited byte criterion (`build_pfp.rs:1621`):
`use_lift = m >= 2 && 2*m <= n && (!kernel_fits || owned+m < n) && lift_bytes <= free`.

On A3 and the slice, `2*m <= n` holds at every level (length condenses ~31×),
but `owned + m < n` is **false at every level**:

| Slice transition | tape n | next m | next owned | owned+m<n |
|---|---:|---:|---:|---|
| rank P1 from P2 | 807,590 | 26,157 | 807,055 | false (833,212 > 807,590) |
| rank P2 from P3 | 26,157 | 803 | 26,157 | false (26,960 > 26,157) |
| rank P3 from P4 | 803 | 25 | 803 | false (828 > 803) |
| rank P4 from P5 | 25 | 1 | 25 | false (26 > 25) |

A3 behaves the same (rank P1 from P2: n=26,627, m=904, owned=26,611, sum
27,515 > n=26,627). Recursion does not pay under the inherited criterion on
token alphabets; only an unconditional descent would reach the small leaf, and
every level still owns ≈n.

### 3.3 Cost delta if generic token-PFP were the sole token builder

| Quantity | A3 measured | Slice measured | A10 projection | Pile projection |
|---|---:|---:|---:|---:|
| N symbols | 835,804 | 25,018,352 | 2,455,979,821 | 321,220,253,779 |
| shards (`2^30` cap) | 1 | 1 | 3 | 300 |
| L1 metadata | 206,488 B | 9,536,256 B | ~936.1 MB | ~122.44 GB |
| all-level metadata | 212,459 B | 9,750,787 B | ~957.2 MB | ~125.19 GB |
| direct token FM core | 2,834,128 B | ~60.69 MB proj. | 5,880,252,293 B | ~769 GB |
| metadata / core | 7.5% (A3) | ~16% proj. | ~16.3% | ~16.3% |

- **Storage:** final `XSTK1` core is unchanged (wavelet + SA samples + C +
  docs, 2.383 B/sym); token-PFP metadata is additional build-time scratch/
  dictionary. Projected overhead is ~0.381 B/sym at L1 and ~0.390 B/sym at all
  levels (~16% of final core at both A10 and Pile projections). At 100 GB
  prefix scale this is roughly ~16% extra build metadata/scratch on top of the
  final token core (linear from the same ratios), not a storage reduction.
- **Time:** measured slice components (8 affinity CPUs, one observation):
  L1 `pfp_parse ids` wall 0.48 s, user 0.81 s, sys 0.44 s, RSS 363,820 KiB,
  scratch peak 45,225,144 B; direct token suffix-rank reference
  `stream_rank inverse` wall 0.97 s, user 4.90 s, sys 1.03 s, RSS 860,148 KiB,
  output 100,073,472 B. A3 L1 `pfp_parse` wall 0.01 s, RSS 12,288 KiB versus
  direct suffix-rank wall 0.02 s, RSS 23,276 KiB. These are **not** full
  end-to-end token builds: a generic token-PFP backend would still need
  recursive lift/row expansion and the same BWT/wavelet/C/SA-sample/container
  work. Direct token FM A3 baseline is 0.339 s wall, 48,532 KiB RSS, core
  2,834,128 B. No measured end-to-end generic token-PFP win exists.
- **Per-shard parse cost projection:** at Pile (`2^30` symbols/shard), slice
  ratios project full L1 parse scratch peak ~1.94 GB/shard and RSS ~15.9 GB/
  shard; A10 average shard ~12.2 GB RSS projected. These are parse-only and
  well inside the accepted 32 GiB/shard envelope, but they are added to the
  direct construction work, not a replacement for it without further
  engineering.
- **`2^30` shard plan:** A10 = 3 shards, Pile = 300; per-shard P1 length is
  only ~34.56 M symbols at Pile, so the direct P1 `stream_rank` array bound
  (~40*n + fixed) is ~1.38 GB, far below the accepted 32 GiB/shard envelope.
  There is **no direct SA memory cliff** at the current shard cap that
  token-PFP would rescue. A future cap >2^30 would reopen this question.
- **Query hist/support exactness:** token-PFP parse/dictionary alone cannot
  answer exact next-symbol histograms, status, support, or SEP counts; a
  token-order BWT/wavelet/FM (or a new equivalent token rank structure) is
  still required. Direct token FM answers exact histograms at O(d·log σ) rank
  steps independent of byte width/support, with SEP count and never TERM;
  frozen Tier-2/W78A parity is proven. If token-PFP is construction-only, no
  new container member is needed and token-χ v1 omission is unchanged. A
  generic byte+token χ/query engine would need a separate v2 design/gate.
- **SEP/TERM/no-cross:** both full-tape and doclocal token-PFP variants are
  exact, prefix-free, and no-cross-doc (doclocal structurally; full-tape via
  SEP-as-symbol and content-pattern constraints). No SEP/TERM blocker exists;
  the blocker is cost.

### 3.4 W95 verdict under the law

**W95 retains its measured performance conclusion, but its recommendation
changes interpretation under W99:**

- Generic symbol-PFP/recursive-PFP is **mathematically feasible and order-
  exact** for both alphabets; it is not impossible.
- As the **sole builder** it is **not acceptable on current evidence**:
  near-unique token phrases, recursion does not pay, ~16% additive build
  metadata, no final-storage gain, no memory cliff at `2^30`, and no
  end-to-end generic-token-PFP-to-XSTK1 parity/cost measurement.
- Therefore the minimal honest position is an **explicit performance-driven
  exception** for direct token SA-IS/BWT/wavelet/FM (recommended), or an
  operator mandate to build and measure the generic token-PFP backend (law-
  strict) with W96/W97/W98/100 GB token gates blocked until it passes.

---

## 4. Design: one generic symbol-tape engine

### 4.1 Front-end contract (allowed alphabet/policy edge)

The front-end is the only place raw byte/token specifics are allowed. It
must yield one canonical structure for every build:

```
struct Alphabet {
    sigma: u32,          // number of distinct symbol values (<= 256 bytes; 100280 token)
    content_max: u32,    // last content symbol ID (255 byte / 100277 token)
    sep_id: Option<u32>, // token 100278; byte boundary is document map, not a content symbol
    term_id: u32,        // token 100279; byte END reserved value in 1..=256 digit space
    end_code: u32,       // sentinel/END digit (byte unused byte; token TERM/END)
    digit_bits: u8,      // generic range digit width: ceil(log2(sigma+2)) (9 byte, 17 token)
}

struct SepTermPolicy {
    kind: ByteDocMap | TokenStructural, // byte: m15 + XSEP/XPM1; token: SEP after every doc incl empty, TERM once/shard
    no_cross_document: bool,
    term_in_query_histogram: bool,      // false for token
    unused_end_value: Option<u32>,      // byte only
}

struct DocumentTable { /* doc starts/lengths, token counts, names (m16), policy id */ }
struct ShardPlan { /* byte: one stream; token: greedy document-disjoint <=2^30 shards */ }
enum Orientation { ForwardLinear, ReversedCyclic } // byte forward; token reversed cyclic per shard

struct SymbolTape {
    shard_id: u32,
    symbols: Vec<u32>,      // or streamed slice; dense order-preserving symbol IDs
    alphabet: Alphabet,
    policy: SepTermPolicy,
    documents: DocumentTable,
    shard_plan: ShardPlan,
    orientation: Orientation,
    identity: InputIdentity, // raw/tokenizer/Tier1/container/doc-map hashes
}
```

This is the only orthogonal input element allowed by the law: the symbol
alphabet plus the self-contained document/SEP-TERM/orientation contract. The
front-end adapters are EX-A1..A7, EX-A16; they must not compute any ordering.

### 4.2 Generic construction engine (`SymbolEngine`)

One implementation for both alphabets; no alphabet-size branches:

1. **Plan:** deterministic `BuildPlan` from `SymbolTape` (shard plan, scratch/
   credit envelope, unit list, plan SHA-256). Only resource geometry and the
   format-mandated `2^30` shard cap may vary; both go in the approved threshold
   register. No `n >= 16`, `alphabet < n`, `n >= 8 GiB` build-logic switch.
2. **Symbol-PFP trigger/parse:** fixed-width `W`-symbol trigger with numeric
   FNV-1a hash mod 31 over u32 symbols (already shared by byte `parse.cpp` and
   W95 token lab); lexical dense phrase IDs with exact-phrase terminal tie;
   prefix-free full-tape proof for fixed-width W (`lean/TokenPfpOrder.lean`
   token; `lean/SymbolTapePath.lean` alphabet-order invariance). `pfp_parse
   ids` already demonstrates the generic numeric path; byte `uint8_t` parse is
   the same algorithm over a smaller alphabet.
3. **Generic recursive rank/lift:** measured census (`kernel_fits`, `2m<=n`,
   `owned+m<n`, `lift_bytes<=free`) drives recursive `pfp_parse ids` →
   `stream_rank inverse` → `pfp_lift`. The census is data-driven for both
   alphabets (EX-T1); no alphabet-size gate. W95 verified lift equals direct
   ranks; forced direct/lift parity test required.
4. **Generic symbol-range/Route/Emit:** the existing byte range decomposition
   uses 9-bit digits (END 0, bytes 1..256), 7 digits per u64, and byte-heavy
   finiteemit/route code. Generalization requires a parameterized
   `(digit_bits, digits_per_word)` encoding (token: 17-bit digits, END 0,
   symbols 1..100280, fewer digits per word) with exact order-preserving
   comparisons and byte-identical output for the byte `(9, 7)` case. This is
   the largest implementation risk: `range_fragment.cpp` (~10.7k lines),
   `rows.cpp` (~2.5k), and `bit6`/finiteemit/route64 all carry byte-sized
   assumptions. It must be a single generic engine with one digit-width
   parameter, not a runtime byte/token algorithm branch.
5. **Generic χ/witness:** only emitted if the artifact adapter requests it.
   Byte SXI2 needs m5 χ; XSTK1 v1 omits token-χ. A generic χ calculation can
   run over the same ordered rows for both, but building it for tokens when
   the adapter drops it would waste work; the adapter capability flag is an
   artifact boundary, not an ordering fork.
6. **Generic query semantics:** one pattern/symbol validation and
   accounting/status layer (content-only PIDs, SEP support/hist, TERM excluded,
   no cross-document, exact next-symbol histogram/support/status, aggregate
   FORCED/FORK/OFF_CORPUS) over an adapter-provided rank/select/FM primitive.
   The query schema/CLI/JSONL field order/accounting/`--repeat`/`--limit` are
   shared (EX-A11); byte qlite and token wavelet/FM are adapters.

### 4.3 Edge artifact/query adapters (allowed, thin, pinned)

- **Byte adapter:** `SXI2 v10` writer/reader + `qlite` query. Input: generic
  ordered rows + χ/document/context material; output: canonical SXI2 v10 bytes
  pinned at A3 `253a4e9f...`, 10 GB `5f133df3...`, 100 GB `312958d1...`.
  Reader refuses every non-v10 shape. No ordering algorithm/thresholds inside
  the adapter beyond format constants.
- **Token adapter:** `XSTK1 v1` writer/reader + wavelet/FM query. Input: generic
  ordered rows/BWT for each shard; output: docs/shard_dir/C/wavelet/SA
  samples/manifest pinned at A3 mode (b) `7461284b...`, mode (a) `b855ba7a...`,
  38/38 query parity. No token-χ in v1. No ordering algorithm/thresholds
  inside beyond format constants (`2^30`, 17 levels, 512-bit rank blocks,
  stride 64).
- **Query source selector:** one shared `TokenStats`/schema emitter; the
  selector chooses which adapter answers (EX-A11). Byte counters stay 0 on
  token source and vice versa; exact budget/limit/repeat semantics shared.

### 4.4 Can token direct SA/BWT/FM be eliminated in favor of this engine?

**Construction:** In principle yes — generic symbol-PFP/range order is
order-exact for the token alphabet (W95 all-position `rep_order_bad=0`), and a
generic ordered-row output could feed an XSTK1 adapter that derives BWT,
C table, wavelet matrix, and stride-64 SA samples from BWT/LF. But:

1. W95 did not measure an end-to-end token-PFP → BWT/wavelet/SA-sample build;
   only parse/rank/census/order verification. Deriving SA samples from
   BWT+LF adds an unmeasured bounded pass or memory trade-off.
2. The generic range/Route/Emit layer is byte-specialized (9-bit digits,
   byte histogram/256 assumptions, finiteemit/route64); generalizing it to
   17-bit token digits is a large code/risk change with no measured gain.
3. Cost is additive (~0.381 B/sym L1 metadata; ~16% of core projected at
   A10/Pile), recursion does not pay (`owned+m<n` false), final storage is
   unchanged, and the `2^30` shard cap removes the SA memory cliff.
4. Query histograms/support/status still require wavelet/FM (or a new
   equivalent), so token query adapter is not eliminated either.

**Verdict:** Token direct SA/BWT/FM is **not mathematically forced** (so a law-
strict generic engine is conceivable) but is **not acceptable to eliminate on
current evidence**. The minimal explicit exception is direct token SA/BWT/FM
construction for the `2^30` shard regime, with W95 evidence and revisit
triggers. If the operator rejects that exception, the next lane must implement
the generic token-PFP construction backend end-to-end and prove parity/cost
before W96/W97/W98/100 GB token gates.

### 4.5 Can byte PFP/recursive machinery be generalized to the token alphabet?

**Partially yes today:** `pfp_parse ids`, `pfp_lift`, and `stream_rank` are
alphabet-generic over numeric symbols and W95 exercised them directly on token
ID tapes. `parse.cpp` is templated on symbol type (`uint8_t` bytes vs `U` u64
IDs), with `ids` mode producing the same census/typemeta/parse columns. So the
PFP trigger/parse/rank/lift core is the natural base of the generic engine.

**Not yet at acceptable cost/coverage:** the range/Route/Emit/χ/m20/m1 layers
are byte-specific (9-bit digits, 256-entry histogram, byte-oriented m1 head
codec, m20 context trie); generalizing them to a 100,280-symbol alphabet is
multi-lane work and must preserve byte-identical SXI2 v10 output for the byte
case. W95's measured order exactness is the proof-of-concept, not a product
path.

**What remains allowed under the recommended position:**

- One shared front-end `SymbolTape`/`DocumentTable`/`Alphabet`/`SepTermPolicy`
  contract and one shared framework for planning, sharding, credits, scratch,
  journal/resume, hashing/identity, atomic publish, worker scheduling, refusal
  registry, query schema.
- One generic symbol-PFP/recursive/range construction core as the target; byte
  PFP/range is its byte-instantiation and must have its alphabet-size/scale
  thresholds removed or approved.
- Exactly two thin artifact/query adapters (EX-A10/A11/A13/A15).
- A named direct-token-SA construction exception (EX-F1/F2) until the operator
  decides otherwise.

---

## 5. Minimal explicit operator exception (if generic PFP is not adopted as sole builder)

The smallest self-contained exception package that still respects the law:

1. **Direct-token-SA construction exception (performance, not mathematical).**
   - **Scope:** `xsa token-build` token-order kernel only, over document-
     disjoint shards with `N_s <= 2^30`; token alphabet `0..100279` with
     structural SEP/TERM; exact W78A pins and 38/38 query parity.
   - **Algorithm allowed:** bounded 32-bit SA-IS, cyclic BWT + inversion proof,
     17-level wavelet matrix, C table, stride-64 SA samples, FM query.
   - **Justification (W95):** phrase dictionary near-unique (slice L1
     owned/N 0.9877, L2 0.9993, L3 1.0); inherited `owned+m<n` recursion false
     every level; L1 metadata 0.381 B/sym (~16% core projection at A10/Pile);
     final XSTK1 storage unchanged; no direct SA memory cliff at `2^30`
     (per-shard P1 ~34.56 M, array bound ~1.38 GB << 32 GiB); no measured
     end-to-end generic token-PFP win.
   - **Revisit trigger:** a future authorized scale path exceeds `2^30`
     symbols/shard or imposes a per-shard memory budget direct SA-IS cannot
     meet; OR a new end-to-end token-PFP construction backend demonstrates
     measured parity/improvement on A3/A10/scale with exact XSTK1 payload and
     query parity; OR operator mandates law-strict generic token-PFP.
   - **Must remain outside the exception:** all shared framework plumbing,
     front-end modes/tape/docs/SEP-TERM, preserving exact pins, and no hidden
     scale/alphabet thresholds.
2. **Artifact/query adapter exception (mathematically/artifact-required).**
   - SXI2 v10 byte writer/reader/qlite and XSTK1 v1 token writer/reader/
     wavelet-FM are allowed as thin edge codecs/query adapters with no ordering
     algorithm and no thresholds except format constants; canonical SXI2 v10
     bytes and XSTK1 v1 layout remain frozen; token-χ remains omitted.
3. **Threshold register.** Class (ii) policies may remain only if listed,
   classified, and proven output-invariant; class (iii) byte thresholds
   (`alphabet < n`, `n >= 16`, hard `n >= 8 GiB` vocab switch, `XSA_SA_STRIDE`,
   hash-split, legacy/fused/env paths) must be removed or separately approved.

If the operator prefers **law-strict generic token-PFP** instead: no direct
token SA/BWT/FM exception; a new lane implements the generic symbol-PFP/
recursive/range engine over the token alphabet, wires it to the XSTK1 adapter,
and runs end-to-end exactness/cost gates (A3, A10, scale) with the known
~16% metadata overhead and recursion caveat. W96/W97/W98/100 GB token gates are
blocked until that proof exists.

---

## 6. Acceptance/review process proposal

### 6.1 Mandatory `path_unification` section

Every `design_confirmation.json` and every build/receipt JSON for future lanes
must include a `path_unification` object. Required keys (validated by
`gates/path_unification_guard.py --check-confirmation`):

```json
{
  "path_unification": {
    "engine_path": "front-end -> SymbolTape -> generic symbol-PFP/recursive/range -> artifact adapter",
    "alphabet_params": {
      "sigma": 256,
      "content_max": 255,
      "sep_id": null,
      "term_id": 256,
      "end_code": 0,
      "digit_bits": 9,
      "sep_term_policy": "byte_m15_xsep_xpm1_unused_end",
      "shard_cap": null,
      "orientation": "forward_linear"
    },
    "thresholds": [
      {
        "id": "EX-T1-LIFT-CENSUS",
        "where": "src/build_pfp.rs:1621",
        "condition": "m>=2 && 2*m<=n && (!kernel_fits || owned+m<n) && lift_bytes<=free",
        "classification": "ii",
        "output_invariant": true,
        "proof": "lean/SymbolTapePath.lean + lean/TokenPfpOrder.lean; W95 lift=direct",
        "parity_test": "forced direct-vs-lift SHA equality at fixture/A3"
      }
    ],
    "alternate_algorithms": [
      {
        "id": "EX-F1-DIRECT-TOKEN-SA",
        "justification": "W95 census: near-unique token phrases, recursion no-pay, +0.381 B/sym metadata, no 2^30 memory cliff",
        "scope": "token alphabet only; shards <=2^30; exact W78A pins/query parity",
        "operator_approval_ref": "pending-W99-decision",
        "revisit_trigger": "shard cap >2^30 or memory cliff or measured generic token-PFP win"
      }
    ],
    "artifact_query_adapters": [
      {
        "id": "EX-A10-BYTE-SXI2",
        "artifact": "SXI2 v10",
        "role": "byte artifact/query adapter (writer/reader/qlite)",
        "contains_ordering_algorithm": false,
        "thresholds": [],
        "pin": "253a4e9f/5f133df3/312958d1"
      }
    ],
    "proof_output_invariance": [
      "lean/SymbolTapePath.lean lexLt_map_iff",
      "lean/TokenPfpOrder.lean token_pfp_order_key",
      "forced-path parity receipts (A3/100MB/1GB/10GB/100GB)"
    ],
    "guard": {
      "registered": 649,
      "unregistered": 0,
      "forbidden": 0
    }
  }
}
```

Validation rules: `alternate_algorithms` must be empty unless each entry has a
non-empty `operator_approval_ref`, `justification`, `scope` and
`revisit_trigger`; adapters must declare
`contains_ordering_algorithm: false` and `thresholds: []`; guard must report
`unregistered: 0` and `forbidden: 0`; thresholds may not be class (iii).

### 6.2 Static guard

`gates/path_unification_guard.py` (lab-only prototype) scans `xsa/src` and
`xsa/runtime` for curated patterns: alphabet-size branches, tape-size
thresholds, PFP lift census, env toggles, fallback/fused/direct-m1 paths,
legacy routes/naming, alternate writers/lookup modes/repair ledger, compat
aliases, input-mode adapters, query source adapters, `2^30` cap, geometry
thresholds, χ backing, token direct SA, legacy columns. It classifies every hit
against the approved `exception_register.json`; `--check` fails on unregistered
or class-iii hits; `--check-confirmation` validates the mandatory receipt
section; `--self-test` proves detection/allowlist/validator behavior on
synthetic fixtures. Baseline report is recorded in
`gates/receipts/architecture-b/path-unification-w99/guard_report.json`.

Guard limitations are explicit: textual prototype, comments skipped, not a
taint analysis, line numbers drift; reviewer must confirm every finding.
Future work: extend patterns to receipt/design docs, require `path_unification`
in all new receipts, burn down class-iii allowlist until `--check` passes.

### 6.3 Reviewer checklist (no lane accepted without it)

1. `path_unification` section present and schema-complete; `guard` reports
   `unregistered: 0`.
2. `engine_path` and `alphabet_params` identify one construction path; no
   alphabet-size/type threshold or hidden branch.
3. Every threshold listed with id, location, condition, classification (i/ii),
   output-invariance proof and forced-path parity test; no unregistered
   hard-coded scale switch (`8 GiB`, `16`, `256`, `2^30` except approved format
   bound).
4. `alternate_algorithms` empty or each has operator approval reference,
   justification, scope, evidence and revisit trigger; direct token SA must be
   explicit, never implicit.
5. Artifact/query adapters are thin, pinned, contain no ordering algorithm or
   thresholds; SXI2 v10 pins and XSTK1 v1 parity unchanged; token-χ omission
   unchanged unless a separate v2 is authorized.
6. No hidden env/flag fallback: every env variable either diagnostic-only
   (whitelisted) or refused/removed; fallbacks named and output-invariant.
7. Legacy/compat routes refused by name, not selectable by scale/compat; no
   duplicate token-build plumbing/optimization track.
8. Front-end modes share one `SymbolTape`/`DocumentTable`/SEP-TERM contract;
   mode differences are validation/streaming only (W98 mode (a) streaming).
9. Scale gates (10 GB/100 GB) run the same path; no scale-based build system.
10. Exact pins, refusal counts, determinism/`-j` invariance, no-mutation
    snapshot, and A3-first gates pass; guard report attached.

### 6.4 Core Lean invariant and guard prototype

- `lean/SymbolTapePath.lean` (compiled with
  `cd lean && lake env lean SymbolTapePath.lean`, no `sorry`, no new axioms):
  defines `LexLt` (numeric symbol order, shorter-is-smaller), `OrderEmb` (an
  alphabet encoding preserving/reflecting `<`), proves
  `lexLt_map_iff : OrderEmb f -> (LexLt as bs ↔ LexLt (as.map f) (bs.map f))`,
  and `induced_order_agree` (any two order embeddings compare the same symbol
  pairs). This is the core invariant that makes the alphabet the only
  orthogonal input: the generic engine's phrase/suffix order depends only on
  symbol order, not alphabet size/type/name.
- `gates/path_unification_guard.py` self-test passed; baseline report has 649
  registered hits (i=115, ii=147, iii=387, unregistered=0) over 191 files and
  111 distinct env-var names; `--check` fails at baseline as expected because
  class-iii items exist. This is a bounded lab prototype, not a product gate.

---

## 7. Recommendations and open questions for the operator

**Recommendation R1 (primary):** adopt the generic symbol-tape front-end
contract + generic symbol-PFP/recursive/range construction core, with exactly
two thin artifact/query adapters (SXI2 v10 byte; XSTK1 v1 token). Approve the
explicit direct-token-SA performance exception (EX-F1/F2) with the W95
justification and revisit triggers, rather than hiding the fork. If strict law
is preferred, mandate generic token-PFP construction and a new end-to-end
parity/cost gate; W96/W97/W98/100 GB token gates stay blocked until it passes.

**Recommendation R2 (thresholds):** allow only:
- data-driven PFP census levels: `kernel_fits`, `2*m<=n`, `owned+m<n`,
  `lift_bytes<=free` (and measured dictionary/owned/fit), with forced
  direct-vs-lift parity and order proof (`EX-T1`);
- resource scheduling: geometry/credits/workers/lanes, retained-vs-oversize,
  direct-m1, χ backing, vocab writer, token `-j` — each only with a forced
  output-invariance test and register entry (`EX-T2..T7`).
Forbid/remove: `alphabet < n`, `n >= 16`, hard `n >= 8 GiB` switch unless
proven and approved, `XSA_SA_STRIDE`, and all env/legacy/fused alternate paths.
Decide whether EX-T3 vocab buckets gets forced parity approval or collapses to
one bounded writer.

**Recommendation R3 (adapter boundary):** confirm SXI2 v10 byte
writer/reader/qlite and XSTK1 v1 token writer/reader/wavelet-FM query as the
only allowed adapters (plus shared query schema/CLI); no ordering algorithm or
threshold inside them; SEP/TERM/DocumentTable/Orientation are front-end
contract fields; token-χ remains omitted in v1.

**Recommendation R4 (process):** make `path_unification` mandatory in every
future `design_confirmation.json` and receipt; adopt `exception_register.json`
as the allowlist; require `gates/path_unification_guard.py --check` and
`--check-confirmation` (or an internal equivalent) as review gate; no lane
accepted without guard report and reviewer checklist. Track burn-down of the
387 class-iii baseline hits before any new token/byte unification edit.

**Open questions:**

- **OQ1 (decision):** generic symbol-PFP engine for both vs explicit
  direct-token-SA exception? Recommend explicit direct-token-SA exception +
  generic symbol-PFP core. Alternative: law-strict generic token-PFP.
- **OQ2 (thresholds):** approve EX-T1 census terms as allowed data-driven
  thresholds? Which resource policies (EX-T2..T7) are pre-approved vs requiring
  forced parity first? Approve vocab-bucket single-writer or 8 GiB switch?
- **OQ3 (adapter boundary):** confirm adapters and front-end contract fields;
  confirm token-χ v1 omission and no new container member.
- **OQ4 (cleanup authorization):** approve removal/refusal of `--naming=hash-
  split`, legacy `BuildRoute`/`chain.rs`/band route, env-gated fused/repaired/
  lookup paths, and `XSA_SA_STRIDE`; approve an env-var whitelist (diagnostic
  only) for the 111 names seen at baseline.
- **OQ5 (W98/W96/W97/scale impact):** see §8. Confirm W98 still builds direct
  token SA under the exception, streaming mode (a); W96/W97 proceed under the
  exception; if law-strict generic token-PFP is mandated, confirm blocking
  those gates until the end-to-end proof.
- **OQ6 (guard adoption):** adopt the guard prototype/checklist as mandatory
  review gate; designate owner to burn down class-iii hits and extend guard to
  receipts/design confirmations.
- **OQ7 (Lean/parity scope):** accept `lean/SymbolTapePath.lean` +
  `lean/TokenPfpOrder.lean` as core invariants; require a forced-path parity
  matrix (lift/direct, vocab writers, chi backings, retained/oversize/direct
  m1) before approving class (ii) thresholds.

---

## 8. Impact on W96 / W97 / W98 / 10 GB / 100 GB gates

- **W98 (direct tokenizer mode (a), streaming per `2^30` shard, sidecar-free):**
  No W98 code/receipt exists at `fbf8e876`. Under the recommended exception,
  W98 proceeds on direct token SA/BWT/FM and must make mode (a) stream one
  shard at a time (remove all-shard `Vec<Vec<u32>>` buffering; EX-A5) so both
  modes share one `SymbolTape`/streaming front-end. W98's `path_unification`
  section must list EX-F1/F2 approval ref and EX-A5 streaming invariance.
  If law-strict generic token-PFP is mandated, W98's construction scope changes
  to the generic PFP backend and needs a new end-to-end parity/cost plan.
- **W96 (A10 mode-(b) token-index gate):** token direct SA exception applies;
  gate expectations unchanged (exact Tier-2 parity 42 patterns + depth 1..16,
  schema v1, 22-path no-mutation, ≤8 GB core / ≤4 h / ≤32 GiB RSS per shard).
  Receipt must include `path_unification` + guard report; if law-strict generic
  PFP is mandated, W96 is blocked until token-PFP construction proves A10
  exactness and envelope.
- **W97 (100 GB token-index readiness/prefix/asset audit):** direct token SA
  per `2^30` shard remains bounded; `2^30` cap yields ~30 shards for a 100 GB
  token corpus (3 shards for A10 × ~10; exact count from token counts). Mode
  (a) must stream (mode b sidecar doesn't exist for A100 and is not required
  under W98/W99 direction). If generic token-PFP were forced, add ~16% build
  metadata/scratch (~9–10 GB at 100 GB-token projection) on top of final core
  and parse/range cost to the disk/RAM envelope; W95's ~125 GB Pile metadata
  projection illustrates the scale.
- **W96/W97 without exception:** note W96/W97 are already dispatched as
  token-index gates; W99 does not change their authorization/envelope, only
  adds the mandatory path-unification review section and the explicit
  exception reference.
- **10 GB / 100 GB byte gates (W88/W91/W92):** the canonical byte path must
  remain unchanged. Any generic symbol-engine/PFP-core refactor that touches
  `build_pfp.rs`, `range_fragment.cpp`, `rows.cpp`, or SXI2 writer requires a
  new exact re-gate at A3/100 MB/1 GB/10 GB before a 100 GB re-run; the accepted
  100 GB gate (W92: 8,549 s, 1.2941× one-day, pin `312958d1`, cmp0) is not
  authorized to be re-run in W99. Recommendation: keep byte PFP/SXI2 kernel
  untouched while front-end/framework/adapter unification proceeds; do not
  fold byte-gate work into W98/W96/W97.
- **Query gates:** byte query (`qlite`) and token query (`token_view` v1
  schema) remain frozen; shared query schema/accounting must preserve
  `sxgc-arch-b-token-view-next-token-schema-v1` and exact histogram/SEP/
  no-TERM semantics. No token-χ v1 addition.

---

## 9. Validation, reproduction, and deliverables

Deliverables in this worktree:

| Artifact | Role |
|---|---|
| `docs/symbol-tape-path-unification.md` | this design + bounded audit |
| `gates/receipts/architecture-b/path-unification-w99/README.md` | receipt/ledger, hashes, validation |
| `gates/receipts/architecture-b/path-unification-w99/design_confirmation.json` | machine-readable confirmation with `path_unification` section |
| `gates/receipts/architecture-b/path-unification-w99/exception_register.json` | full 37-entry exception register |
| `gates/receipts/architecture-b/path-unification-w99/requirements_matrix.json` | requirement-to-evidence matrix |
| `gates/receipts/architecture-b/path-unification-w99/guard_report.json` | baseline static guard scan |
| `gates/path_unification_guard.py` | bounded lab-only static guard/validator prototype |
| `lean/SymbolTapePath.lean` | core alphabet-order embedding invariant |

Commands (read-only/bounded; no product build):

```sh
python3 gates/path_unification_guard.py --self-test
python3 gates/path_unification_guard.py --report --json /tmp/w99-guard.json
python3 gates/path_unification_guard.py --check    # expected nonzero at baseline (class iii)
python3 gates/path_unification_guard.py --check-confirmation gates/receipts/architecture-b/path-unification-w99/design_confirmation.json
cd lean && lake env lean SymbolTapePath.lean
```

Validation results:

- `gates/path_unification_guard.py --self-test`: `SELF_TEST PASS` (detection,
  allowlist, forbidden/unregistered failure, confirmation validator).
- Guard baseline scan: 191 files scanned; 649 hits, all registered
  (unregistered=0): class i=115, ii=147, iii=387; 111 distinct env-var names;
  `--check` fails as expected because class-iii violations exist. Report saved
  in `guard_report.json`.
- `lean/SymbolTapePath.lean`: compiles with `lake env lean` (Lean 4.37.1);
  no `sorry`, no new axioms; theorems `lexLt_map_iff`, `induced_order_agree`.
- No product source/build/container/Tier-1/Tier-2/Emender mutation; no
  A10/100 GB/Pile run; `git status` shows only W99 artifacts (plus lab guard
  and lean invariant).

Known limits / residual risks:

- The guard is a curated textual prototype, not a taint analysis; it skips
  comments and may miss indirect branches or dynamic dispatch; line numbers
  drift after edits.
- W95 numbers are accepted-receipt evidence, not rerun in W99; no end-to-end
  generic token-PFP → BWT/wavelet/SA-sample build exists, so cost/time of
  eliminating direct token SA remains **unmeasured** (the ~16% metadata and
  parse numbers are component projections).
- Generalizing byte range/Route/Emit digit packing (9-bit/7-per-word) to
  17-bit token digits while preserving byte-identical SXI2 output is a high-
  effort, high-risk change not scoped or prototyped here.
- Token direct SA exception, threshold approvals, adapter boundary, cleanup
  authorizations and guard adoption all require operator decisions (§7).
