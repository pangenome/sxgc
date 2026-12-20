> **DEPRECATED AS ARCHITECTURE (2026-12-20, operator ruling).** The `2^30`
> document-sharded token-index design, per-shard `TERM`, independent per-shard
> BWT/FM, and query aggregation are rejected. Tier-2 is retained only as a
> frozen positive-control/oracle. The governing work charter is
> [`docs/token-space-index-charter.md`](token-space-index-charter.md): one
> global token suffix order, one global terminator, generic symbol-PFP/range
> engine shared with bytes, execution ranges only as lexical partitions.

# Unified single-build codebase architecture: byte PFP build and Architecture B token-order index

**Status:** DESIGN ONLY (Lane W93) — no prototype, no build, no `xsa` source
edit, no runtime gate in this lane. Baseline SXGC main
`af03b0c9516379a39cd1e35906e6055ba4384cd2` (`docs: dispatch W93 unified
architecture and W94 inline rank-event producer`), which carries the accepted
Architecture B token index prototype (W78A/W78B) and the byte PFP/Route/Emit
stack through W91. Isolated worktree; one writer; no push/merge.

**Operator concern being answered.** The token-order index must not become a
second semi-independent build path with its own optimizations. The operator
wants one codebase and one build approach: an early front-end yields either a
byte-level corpus tape or a tokenized corpus tape, and everything after that
shares code as much as possible.

This document answers that concern honestly in three parts:

1. **What cannot be identical** — token suffix order and byte/PFP suffix order
   are different mathematical orders; `XSTK1` and canonical `SXI2 v10` are
   distinct artifacts; the ordering kernels necessarily differ. §3 defines the
   minimal `OrderKernel` interface and what lives inside a kernel vs in the
   shared framework.
2. **What must be unified** — shared `BuildPlan` / `InputIR` / `SymbolTape` /
   `DocumentTable` / SEP-TERM policy, front-end modes, sharding/geometry/
   credits/scratch/journal/resume/atomic publish, IO/mmap/cache/hash/identity/
   refusal registry/worker pools, and query schema/CLI output; one `xsa` binary
   and codebase, no duplicate token-build container/query/pipeline plumbing and
   no separate optimization track. The token index stays an optional derived
   artifact with a distinct type. §4.
3. **Audit, target module map, migration, guards** — current duplication is
   audited with file/line evidence in §2; the proposed module/directory map,
   ownership and seams are in §5; migration stages that preserve exact byte and
   token A3 pins are in §7; divergence guards are in §8; and how future
   optimizations apply once is in §9. The radical alternative (one generic
   suffix/range/χ engine over both inputs) is compared with the recommended
   shared-framework-plus-two-kernels design in §6. Explicit decisions and open
   questions are in §10 and §11.

Machine-readable confirmation, requirements matrix, pinned hashes and open
questions: `gates/receipts/architecture-b/unified-build-design-w93/`
(`README.md`, `design_confirmation.json`, `requirements_matrix.json`).

---

## 0. Scope, non-negotiables, and what this lane does not do

In scope (design only):

- An architecture that makes the byte PFP build (`xsa build` → `SXI2 v10`) and
  the Architecture B token-order index build (`xsa token-build` → `XSTK1 v1`)
  one codebase with one build orchestrator and two narrow ordering kernels.
- An honest statement of what cannot be shared, a minimal kernel interface, a
  current-duplication audit, a concrete module/ownership map, migration stages
  preserving exact byte and token A3 pins, divergence-guard tests, and a policy
  for applying future optimizations once.
- Explicit decisions and open questions; a machine-readable confirmation and
  requirements matrix under the receipt directory.

Out of scope / not authorized by this design:

- No prototype, no `xsa` source edit, no build, no runtime gate, no container
  rebuild, no Tier-1/Tier-2/Emender edit or frozen-asset mutation, no
  push/merge in this lane. This document and the W93 receipt files are the only
  W93 artifacts.
- No A10 / 10 GB / 100 GB / Pile / serving / scale / generation / task claim;
  no new token-χ member, tokenizer-sidecar v2, or SXI2 format change; no new
  product flags, hidden gates, or alternate builders.
- No re-litigation of the accepted Architecture B decisions W67 (byte
  token-view), W77/W77b/W77c (token-index design and Q1–Q11), or W78A/W78B
  (A3 prototype). Those remain frozen inputs; this design must stay compatible
  with them.
- No performance numbers are claimed for any future refactor; migration gates
  assert exact pins and no regression, not speedups.

Carried non-negotiables:

1. **One canonical byte container** (`SXI2 v10`), immutable and shared across
   tokenizers. The token-space index `XSTK1` is an **optional derived
   per-tokenizer artifact** with a distinct type/magic; it is never an SXI2
   member and SXI2 is never overloaded (W77 Q4/Q9).
2. **Exactness by default**; no silent sampling, shortlist, truncation, hidden
   fallback, legacy reader, or environment gate.
3. **SEP/TERM policy** (content IDs `0..100277`; virtual `SEP=100278` after
   every document including empty; virtual `TERM=100279` one per shard, never
   in a pattern or histogram; EOS `100257`/PAD `100277` ordinary content) is
   frozen for token space; byte document boundaries come only from `m15` +
   explicit XSEP/XPM1 policy (never inferred from content bytes).
4. **One `xsa` binary**, flags-free build routes, named fail-closed refusals,
   atomic `.partial` publish without overwrite.
5. **A3-first gating**: any later refactor lane must preserve the exact byte
   and token A3 pins (and the already-accepted byte/token test surfaces) and
   stop on any mismatch.

---

## 1. Problem statement

Today the byte PFP build and the Architecture B token-order build live in the
same `xsa` crate and are reached through the same binary and CLI dispatcher,
but they are two separately written build paths:

- The **byte PFP build** is orchestrated by `build_pfp.rs` (5,340 lines) and the
  range-native/range-fragment executors (`range_native.rs` 1,296 lines,
  `range_fragment.rs` 1,210 lines), driving bundled C++ runtime stages
  (`xsa/runtime/pfp`, `bit6`, `rolling`, `session`; `range_fragment.cpp` alone
  is 10,663 lines). It has its own geometry, scratch governance, journal,
  resume, hashing, atomic publish, and query reader (`qlite.rs`, 4,095 lines).
- The **token-order build** is implemented in `token_build.rs` (1,599 lines),
  `token_index.rs` (2,596 lines), `token_sa.rs` (274 lines),
  `token_tokenizer.rs` (3,120 lines) and `token_view.rs` (1,491 lines),
  in-process in Rust. `token_build.rs` carries its own scratch directory, own
  atomic writer, own journal/resume, own SHA-256 helpers, own path guards and
  own stats code, and does not use `scratchgov.rs`, `plan.rs`, `identity.rs`,
  or `recovery.rs`.

Left as-is, the token build is a semi-independent path with duplicated
plumbing and its own optimization surface. A token-only optimization would
touch only token modules; a shared improvement (hash reuse, bounded page
cache, credit accounting, worker pools, journal/resume) would have to be
implemented twice or would silently benefit only one path. That is the
divergence risk the operator wants removed.

The target in one sentence: **one build framework (front-end → plan →
scratch/journal/resume/credits → ordering kernel → verify → pack → atomic
publish → query surface) with two narrow ordering kernels whose order math and
artifact payloads are necessarily different.**

---

## 2. Audit of the current codebase (baseline `af03b0c9`)

### 2.1 Byte PFP build stack (current)

| Module | Lines | Role |
|---|---:|---|
| `xsa/src/main.rs` | 601 | Dispatch: `build` → `build::command`; internal `--range-native-internal` → `range_native`/`range_fragment`; `query`/`branches`/… → `qlite`; `token-view`/`token-build` → token modules. |
| `xsa/src/build.rs` | 95 | Route selector; PFP is the default; legacy chain only on explicit `--tape`/`--bin`/`--selftest`. |
| `xsa/src/build_pfp.rs` | 5,340 | Byte build orchestrator: option parsing, geometry (`RangeFragmentGeometry`, `range_fragment_geometry`, `range_fragment_default_workers`, `range_fragment_lanes`), `scratch_dir`/`lock_scratch`, stage spawning (`pipeline`, `spawn_stage`, `Phases`), `Journal`/`Receipt`, resume, helper-session driving, `sha256_file`, atomic no-replace publish (`hard_link` at line 4615), verification, cost journaling. |
| `xsa/src/range_native.rs` | 1,296 | Range-native helper/session executor: `Config`/`Group`/`Layout`, `write_atomic`, `input_identity`, journal validation, `SlotPool`, `GroupWorker`, tracked child process/mux/stream runner, internal build entry. |
| `xsa/src/range_fragment.rs` | 1,210 | Range-fragment helper/session: `Layout`, `VerifiedInputs`, `input_identity`, group/batch records, `parallel_map`/`bounded_workers`, journal validation, write/assembly, internal build entry. |
| `xsa/src/chain.rs` | 4,076 | Legacy construction chain (explicit-only; retired for raw builds); uses `plan`, `scratchgov`, `recovery`; owns a third `lock_scratch` and legacy journals. |
| `xsa/src/plan.rs` | 2,074 | Byte geometry/disk models, survey, scratch budgets, bin/tape band plans (`ScratchBudget`, `survey`, `model_v2`, `tape_band_plan`, …). |
| `xsa/src/scratchgov.rs` | 611 | Scratch classification (`Term`), sampling, budgets/ceiling, filesystem space (`fs_space`); used only by byte build/legacy chain. |
| `xsa/src/recovery.rs` | 1,043 | Signals/kill points/checkpoint/recovery for the legacy chain; not used by `build_pfp`. |
| `xsa/src/identity.rs` | 203 | `--version`/install/`Launch::check`; used by `build_pfp`/`chain`, not by `token_build`. |
| `xsa/src/qlite.rs` | 4,095 | SXI2 v10 reader, FM/context index, query commands, refusal of non-SXI2 shapes (`SUPPORTED_SHAPE`). |
| `xsa/src/sxi.rs` / `sxi2.rs` | 347 / 63 | SXI2 container parsing/writer helpers. |
| `xsa/src/docstarts.rs` | 1,597 | `m15` document-start parsing (`M15`, `DocStarts`); shared with token binding. |
| `xsa/src/corpus.rs`, `corpusv2.rs`, `pilemap.rs`, `places.rs`, `names.rs`, `docnames.rs`, `ctx.rs`, `lcpruns.rs`, `session*.rs`, `agc_adapter.rs`, `bundle.rs`, `*.inc.rs` | — | Corpus adapters, name handling, context/trie, `sA`, serving sessions, query extensions. Out of the core build/order boundary; byte behavior must stay unchanged. |
| `xsa/build.rs` + `build_tools.py` | — | Builds the bundled native runtime stages from `xsa/runtime/{pfp,bit6,rolling,session,agc2flat}` into the `xsa` binary. |
| `xsa/runtime/pfp/*` | ~1.1 MB | C++ byte construction kernel: `parse.cpp` (628), `rows.cpp` (2,481), `range_native.cpp` (4,035), `range_fragment.cpp` (10,663), plus headers (`columns.hpp`, `job_order_pipeline.hpp`, `io.hpp`, …). |

Byte optimization history that this design must not disturb (bound context):
W82 (100 GB exact gate, Route/Wires+Run phases), W83 (disk ledger and
direct-m1/band-local decision), W87 (band-local rank-chunk fold prototype),
W89 (Wires+Run compute/occupancy), W90 (prep compute and **hash/identity
reuse**: `VerifiedInputs`, journal receipt hash reuse), W91 (mixed
retained/oversize direct final-m1 streaming). The shared framework should
inherit their *patterns* (bounded credits, journaled verified inputs,
in-process hash fusion, no duplicate hashing, no partial publish) without
creating a token-side reimplementation of byte-specific kernels.

### 2.2 Token-order build stack (current, W78A/W78B)

| Module | Lines | Role |
|---|---:|---|
| `xsa/src/token_build.rs` | 1,599 | `token-build` CLI and builder: own `Args`/`next_arg`/`parse_args`, `ensure_local_path`/`load_manifest_json`/`manifest_bound_path`, `check_write_not_in_bound`, `proc_status_kb`/`loadavg`, `atomic_write_file`, `append_journal`/`parse_journal`, `Scratch`/`ScratchShard`/`ResumeShard`/`resume_candidates`, `sha256_file`/`sha256_u32le`, `build_shard_sequence`, shard loop (SA/BWT/wavelet/C/samples), manifest assembly, `write_container`, validate-before-publish, pre/post `identity_tuple`, `hard_link` publish, stats, cleanup. |
| `xsa/src/token_index.rs` | 2,596 | XSTK1 format and token kernel: `plan_shards`/`plan_sha256`, header/dir/footer parse+pack, docs/shard_dir/c_table/wavelet/sa_samples builders and parsers, cyclic BWT and inversion proof, `write_container`, `TokenIndex::open` fail-closed validation, `validate_identity`, FM backward `search`, exact histogram/accounting/status, stride-64 LF `locate_occurrences`, `verify_scratch_shard_files`, its own `canonical_json`/`sha256_*` helpers. |
| `xsa/src/token_sa.rs` | 274 | Bounded 32-bit SA-IS. |
| `xsa/src/token_tokenizer.rs` | 3,120 | Mode (a) front-end component: pinned `tokenizers 0.22.2` binding, tokenizer/config/policy validation, per-document tokenization and byte spans, byte-roundtrip tiling, `validate_against_tier1`, `ShardSequenceBuilder`, evidence JSON, own `canonical_json`/`sha256_*`/file hashing/`rusage_self`. |
| `xsa/src/token_view.rs` | 1,491 | Query CLI with explicit exclusive source selector (`--container` or `--token-index`), pattern loading/validation, tokenizer vocab spelling decode, byte-view query path (`qlite`), token-index query path (`TokenIndex`), **shared** `emit_record` for the v1 schema, own `sha256_hex`/`proc_status_kb`/`next_arg`, rayon pool setup, stderr journal. |
| `xsa/src/tier1.rs` | 2,543 | Fail-closed Tier-1 sidecar binding and read-only accessors (shared with byte token-view); own `canonical_json`/`sha256_hex`. |

### 2.3 Duplication inventory (concrete evidence)

These are the duplicated shared-framework concerns found in the current code.
The audit is factual at `af03b0c9` and drives §4/§5.

| Concern | Current duplicate implementations (baseline) | Assessment |
|---|---|---|
| SHA-256 of files | `range_native.rs:233`, `range_fragment.rs:217`, `build_pfp.rs:458`, `chain.rs:934`, `token_build.rs:404`, `token_tokenizer.rs:106`, `token_index.rs:1085` (`sha256_file_stream`) | Six-plus implementations and four return shapes (`io::Result<String>`, `Result<String, Fail>`, `Result<(u64, String)>`, `Result<(u64,[u8;32])>`). Should be one shared hashing module with a streaming/cached API (W90's receipt-hash reuse pattern). |
| SHA-256 of bytes/hex | `token_tokenizer.rs:100`, `tier1.rs:533`, `token_index.rs:94`, `token_view.rs:86` | One shared helper. |
| Canonical JSON | `token_tokenizer.rs:191`, `tier1.rs:501`, `token_index.rs:133` | One shared canonical-JSON function (sorted keys, no spaces), same as receipts convention. |
| Atomic file write | `token_build.rs:314 atomic_write_file`, `range_native.rs:277 write_atomic`, `range_fragment.rs:284 write_atomic`; `build_pfp.rs` staged publish + `hard_link` at 4615 | One shared `.partial`-write + fsync + rename/link primitive, plus one atomic no-replace publish primitive. |
| Journal + resume | `token_build.rs:328 append_journal`/`parse_journal`/`resume_candidates`; `range_fragment.rs:299 write_journal`/`validate_or_init`/`append_group_records`; `range_native.rs:292 write_journal`/`validate_or_initialize_journal`; `build_pfp.rs` `Journal`/`Receipt`; `chain.rs` journal; `recovery.rs` checkpoint | Four+ ad-hoc journal/state machines. Should share one journal format/state machine (phases, plan digest, verified unit receipts, foreign-plan refusal, corrupt-unit rebuild) while keeping per-kernel unit names. |
| Scratch handling | `token_build.rs:338 Scratch` (no lock, no credit/disk preflight, no `scratchgov`); `build_pfp.rs:831 scratch_dir`, `843 lock_scratch`; `chain.rs:1650 lock_scratch`, `1603 ScratchOutcome`; `scratchgov.rs` unused by token | One scratch module wrapping lock, `.partial` staging, `scratchgov` classification/sampling/budget/ceiling, disk preflight with numbers. |
| Pre/post bound-input identity | `token_build.rs:577 identity_tuple` + a full second `open_tier1` after packing; `range_fragment.rs:365 VerifiedInputs`; `range_native.rs:358 input_identity`; `build_pfp.rs` receipt hashes | One identity module with pre/post check and verified-input hash reuse. Token's full re-open is simple but scales with asset bytes; the framework should own this once. |
| Conversion/record/query record | `token_view.rs:795 emit_record` is already shared between `--container` and `--token-index`; `query_token_pattern` (byte path) vs `query_token_pattern_index` (token path) fill one `TokenStats`; byte `qlite` query commands are a separate existing product surface | The v1 token-view record/schema is a good seed for the shared query layer. Byte `xsa query`/`branches`/`sess` etc. must remain unchanged. |
| System stats | `proc_status_kb` duplicated `token_build.rs:290` and `token_view.rs:871`; `VmHWM` readers also in `ctx.rs`, `consult.inc.rs`, `seeds.inc.rs`, `pilemap.rs`, `corpusv2.rs`, `stateless.inc.rs`; `loadavg` only `token_build.rs:306` | One shared diag module for the build/query surface; do not rewrite unrelated readers. |
| CLI helper | `next_arg` duplicated `token_build.rs:71`, `token_view.rs:212` | Shared tiny CLI helper or accept as local; low priority. |
| Worker pools / bounded parallelism | `build_pfp.rs:1454 spawn_stage`, `1315 spawn_stages`, `1290 pipeline`, `1396 Phases`; `range_fragment.rs:745 parallel_map`, `741 bounded_workers`; `range_native.rs:646 SlotPool`, `491 GroupWorker`; token build is single-threaded (`-j` recorded only); token-view/`qlite` create rayon pools ad hoc | One bounded worker-pool interface with `-j` as scheduling-only (outputs identical for any `-j`). Byte child-process scheduling stays byte-kernel; token in-process scheduling uses the same pool contract. |
| Geometry / plan | Byte geometry in `build_pfp.rs:364-411` and `plan.rs`; token `plan_shards`/`plan_sha256` in `token_index.rs:226,279`; no shared `BuildPlan` type | Shared `BuildPlan` envelope + deterministic plan-digest/journal contract; geometry rules remain kernel-specific. |
| Refusal codes | String literals scattered across modules: `TOKEN_INDEX_*` in token modules, `PFP_*`/`RANGE_*`/`PIPE_*`/`EXACT_BUDGET_EXCEEDED` in byte modules; `qlite::SUPPORTED_SHAPE` is a format constant, not a registry | One refusal registry module (constants + constructors + a machine-readable list/tests). Codes must remain byte-identical; this is centralization, not renaming. |
| Build provenance | `identity::Launch::check` used by `build_pfp`/`chain`, not by `token_build` | Candidate framework feature; changing token-build refusal behavior needs an explicit open question (OQ4). |

What is already shared or correctly distinct:

- One binary and dispatch (`main.rs`); one `tier1.rs` sidecar binder; one
  `docstarts.rs` for `m15`; one accepted `token-view` v1 output schema; the
  token readers and SXI2 readers already refuse each other's format by name.
- Byte kernel's PFP/parse/rank/lift/range/Route/Emit/m1/χ construction and
  token kernel's SA-IS/BWT/wavelet/C/samples/FM are distinct on purpose and
  stay distinct.

---

## 3. What cannot be identical

### 3.1 Two different mathematical orders

- **Byte/PFP suffix order** is an order over **byte strings** of the raw
  corpus with document boundaries. The byte kernel does not even sort raw byte
  suffixes directly in the production route: it constructs an overlapping
  prefix-free parse (PFP) dictionary and phrase sequence, orders dictionary
  representatives and phrases recursively (`pfp_parse`, `stream_rank`,
  `pfp_lift`), then decomposes/refines the ordering into digit-prefix ranges
  (`range_fragment`/`range_native`, Route) and emits ordered
  `(position, adjacent byte-LCP, predecessor)` rows. The BWT/m1 rows encode
  byte runs; χ is a byte-LCP fork witness structure. Alphabet is bytes
  `0..255` plus a reserved END code.
- **Token suffix order** is an order over **token-ID sequences**. For each
  document-disjoint shard, the forward virtual sequence
  `S_s = content_ids + SEP per document + TERM` is reversed to `R_s`; the
  cyclic BWT is built over `R_s` with unique minimal `TERM`, and queries use FM
  backward search over the reversed content pattern with a 17-level wavelet
  matrix over alphabet `100280` (`0..100277`, `SEP=100278`, `TERM=100279`).
  Document boundaries and the no-cross-document guarantee are structural
  (SEP/TERM), not byte-LCP based.

These orders are over different objects, alphabets, and boundary models. No
kernel that produces byte PFP order can produce token order unchanged, or vice
versa. Even the query objects differ: byte queries answer byte-interval
occurrence sets/spans via FM/context; token queries answer exact next-symbol
histograms over token IDs via wavelet traversal. Sharing *order math* would
require abstracting away the very structure that makes each kernel exact and
fast.

Therefore:

- The **order definition**, the **construction algorithm**, and the **query
  math** must live in separate kernels.
- Only the non-order layers (input contract, planning envelope, scratch/journal/
  credits, hashing/identity, IO/cache, refusal registry, worker pools, publish,
  query CLI/schema/accounting) can and must be identical code.

### 3.2 Two distinct artifacts

- **`SXI2 v10`** is the canonical byte container (members m1/m5/m11/m12/m13/
  m14/m15/m16/m20, flags 825, magic `SXI2`). It is immutable, shared across
  tokenizers, and the sole authority for byte occurrences/spans. The reader
  refuses every other shape by name.
- **`XSTK1 v1`** is the optional derived token-space index (magic `XSTK1`,
  members manifest/docs/shard_dir + per-shard c_table/wavelet/sa_samples, with
  `input_mode_id`, Tier-1/tokenizer/container binding). It is not an SXI2
  member, never accepted by the SXI2 reader, and never replaces SXI2.

Consequences for unification: the shared framework may own the *generic
atomic-publish, member-receipt checksum, and post-pack validate-before-publish
flow*, but each kernel owns its format header/directory/member layout and its
open validation. SXI2 bytes must never change to accommodate a shared helper;
any shared helper applied to SXI2 must first prove byte-identical output
against the accepted byte pins (§7 stage 4 and OQ3).

A token index is bound to exactly one tokenizer + Tier-1 + container + raw
triple. Multiple tokenizers produce multiple optional XSTK1 artifacts over the
same canonical SXI2 container; there is never a per-tokenizer byte container.

### 3.3 Minimal `OrderKernel` interface

The interface is an **ownership/contract seam**, not a performance abstraction
and not a requirement that both kernels run in-process. The byte kernel may
continue to drive its bundled native runtime helper session; the token kernel
may run in-process Rust. What the interface fixes is what the shared
orchestrator hands to a kernel and what a kernel must hand back.

Minimal contract (Rust-shaped sketch; names provisional, see OQ1):

```rust
/// One deterministic plan unit (byte: range/group; token: shard).
pub struct PlanUnit<M> {
    pub unit_id: u32,
    pub doc_start: u64,
    pub doc_count: u64,
    pub input_start: u64,      // byte offset or global token index
    pub input_count: u64,      // bytes or tokens
    pub n_symbols: u64,        // kernel symbol count (rows/symbols)
    pub virtual_base: u64,     // token: global virtual base; byte: 0/unused
    pub meta: M,               // opaque kernel geometry (range key prefix etc.)
}

/// Shared plan envelope. Kernel supplies the geometry closure; the framework
/// owns determinism, plan digest, journaling and -j invariance checks.
pub struct BuildPlan<M> {
    pub units: Vec<PlanUnit<M>>,
    pub doc_count: u64,
    pub total_input: u64,
    pub total_symbols: u64,
    pub plan_sha256: String,
}

/// What a kernel must implement. Nothing else.
pub trait OrderKernel {
    type Tape: SymbolTape;
    type PlanMeta;
    type Query: PatternQuery;

    /// Deterministic geometry for this kernel and input.
    fn plan(&self, tape: &Self::Tape, req: &GeometryRequest) -> Result<BuildPlan<Self::PlanMeta>>;

    /// Materialize one unit into kernel-owned scratch members via the shared
    /// scratch primitives (`.partial` + fsync). Returns per-member receipts
    /// (name, bytes, sha256, count) and kernel invariants already proven.
    fn build_unit(
        &self,
        unit: &PlanUnit<Self::PlanMeta>,
        tape: &Self::Tape,
        ctx: &mut BuildCtx,
    ) -> Result<Vec<MemberReceipt>>;

    /// Resume/publish verification of unit scratch members with the same
    /// checks the container open performs.
    fn verify_unit(&self, unit: &PlanUnit<Self::PlanMeta>, receipts: &[MemberReceipt]) -> Result<()>;

    /// Pack verified unit members + document table + manifest into the kernel
    /// artifact, using the shared atomic publisher; returns artifact receipt.
    fn pack(
        &self,
        plan: &BuildPlan<Self::PlanMeta>,
        units: &[Vec<MemberReceipt>],
        tape: &Self::Tape,
        target: &AtomicTarget,
        ctx: &BuildCtx,
    ) -> Result<ArtifactReceipt>;

    /// Open a packed artifact fail-closed for query (binding handled by the
    /// shared query layer before this call or inside it per kernel contract).
    fn open_query(&self, artifact: &Path, binding: &QueryBinding) -> Result<Self::Query>;
}

/// Shared input tape contract delivered by the early front-end.
pub trait SymbolTape {
    type Symbol;
    fn document_table(&self) -> &DocumentTable;
    fn policy(&self) -> &SepTermPolicy;   // byte: XSEP/XPM1+END; token: SEP/TERM
    fn input_mode(&self) -> InputMode;
    fn read_unit(&self, unit: &UnitCoords, sink: &mut dyn FnMut(SymbolEvent<Self::Symbol>)) -> Result<()>;
}

/// Shared query-math contract; JSONL v1 record/CLI/accounting stay in the
/// shared query layer.
pub trait PatternQuery {
    type Pattern;
    type Answer;
    fn answer(&mut self, pattern: &Self::Pattern, budget: QueryBudget) -> Result<Self::Answer>;
}
```

`BuildCtx` carries only shared services: `ScratchDir`, `Journal`, `HashCache`,
`CreditLedger`, `WorkerPool`, `RefusalRegistry`, `PageCache`, `TraceSink`.
`MemberReceipt`/`ArtifactReceipt`/`AtomicTarget` are shared value types.

Deliberately **not** in the trait/interface: CLI parsing and usage, path
preflight and bound-path refusal, input-mode selection, Tier-1/tokenizer
validation orchestration, scratch credit/disk preflight, journal state machine
and resume policy, hashing, worker scheduling, refusal formatting, atomic
publish/fsync, query JSONL schema/field order/accounting/`--repeat`/
`--exact-budget`/`--limit`, and stderr journal formats.

### 3.4 Inside vs shared (authoritative split)

| Concern | Shared framework | Byte PFP kernel | Token-order kernel |
|---|---|---|---|
| Input front-end modes | `FrontEnd` dispatch, mutual-exclusion/refusal, bound-path checks, `Tier1::open` orchestration, pre/post identity | raw corpus + `m15` + XSEP/XPM1 boundary policy | Tier-1 sidecar (mode b) / builtin tokenizer validated against Tier-1 (mode a); virtual `S_s` SEP/TERM policy |
| `SymbolTape` / `InputIR` / `DocumentTable` | generic value/contract, tiling validation, plan envelope | byte tape and PFP parse/dictionary naming | 17-bit token tape / virtual shard sequence |
| SEP/TERM policy | policy descriptor validation and journaling | XSEP/XPM1 content intervals + END (no SEP/TERM) | content `0..100277`, SEP after every doc, TERM once per shard, no cross-doc |
| `BuildPlan` / geometry | envelope, `plan_sha256`, determinism and `-j` invariance, journal | `groups=clamp(n/6.25MB,1,512)`, workers/lanes/grant, range plan | greedy document-disjoint `2^30` shard plan, `virtual_base`, A3 1 / A10 3 |
| Construction / order math | — (must differ) | PFP parse, rank/lift levels, range radix, Route refine, Emit rows, m1 BWT/m5 χ/m20/m15 | 32-bit SA-IS, cyclic BWT, BWT inversion proof, 17-level wavelet + 512-bit rank checkpoints, C table, stride-64 SA samples, FM search/histogram/locate |
| Artifact format payload | generic member-receipt checksum + atomic publish primitives | SXI2 v10 header/members/order/codecs | XSTK1 v1 header/members/codecs |
| Query math | CLI, pattern validation (`INVALID_PATTERN`), record emitter/schema v1, accounting invariants, `--repeat`, budgets, stderr journal | byte FM/context view (existing `token-view --container` and `qlite` unchanged) | FM backward search, exact next-symbol histogram/status, locate LF walk |
| Scratch/journal/resume/credits | one scratch dir + lock + credits/disk preflight + journal state machine + corrupt-rebuild/foreign-plan refusal | byte phase artifacts, W90 verified-input reuse | token shard members |
| Hash / identity | one hashing module, canonical JSON, identity tuples, pre/post bound-input check | byte identity fields | token identity fields + mode (a) evidence |
| Worker pool | one bounded pool interface; `-j` scheduling only | stage child processes / slot pools as today | in-process unit/step parallelism when authorized |
| Refusals | one registry (codes byte-identical to today) | byte codes | token codes |
| Binary/CLI | one `xsa` binary; `build` and `token-build` thin adapters | byte flags/routes unchanged | token flags/modes unchanged |

---

## 4. What must be unified

The following are required to be one implementation/codebase, not parallel
token and byte variants:

1. **`BuildPlan` / `InputIR` / `SymbolTape` / `DocumentTable` / SEP-TERM
   policy.** One typed build-plan envelope with deterministic unit list and
   plan digest; one front-end/tape contract that either yields a byte corpus
   tape (raw bytes + document boundaries from `m15`/XSEP/XPM1) or a tokenized
   tape (17-bit token IDs from Tier-1 or the bound builtin tokenizer). One
   document-table contract whose rows tile the input and are validated
   fail-closed; byte `m15`/XSTK1 `XSTD1` remain distinct encodings behind the
   shared row semantics. The token SEP/TERM policy is a shared policy
   descriptor and validator; byte boundary policy stays XSEP/XPM1 (no SEP/TERM
   contamination).
2. **Tier-1 / tokenizer validation and front-end modes.** Mode (b) accepted
   local Tier-1 sidecar and mode (a) exact builtin tokenizer validated
   token-for-token against a local accepted Tier-1 remain explicit and
   mutually exclusive (W77b/W77c, Q5/Q10/Q11). The front-end framework owns
   argument exclusivity, local-path checks, `Tier1::open` orchestration,
   `input_mode_id` recording, and the pre/post bound-input identity check; the
   tokenizer component (`token_tokenizer.rs`) remains the single pinned
   implementation for mode (a) and the mode (a) evidence producer. Tier-1
   binding stays one shared module (`tier1.rs`).
3. **Sharding / geometry / credits.** One geometry/credit service with
   deterministic, `-j`-invariant plans and explicit credit/disk preflight
   refusals with numbers. Kernel geometry rules stay distinct, but the
   accounting, limits, and refusals are one implementation (so a credit or
   sharding fix applies to both builds once).
4. **Scratch / journal / resume.** One scratch module (directory, lock,
   `.partial` staging, cleanup, `scratchgov` sampling/budget/ceiling) and one
   journal state machine (`planned → unit_written → unit_verified →
   artifact_packed → published`, plan-digest binding, foreign-plan refusal,
   corrupt-unit delete-and-rebuild, no resume from a published artifact, no
   silent reshard). Per-kernel unit names/artifacts plug into it; the state
   machine is not duplicated. Token-build gains the byte stack's
   credit/disk-preflight/lock discipline; byte build keeps its exact behavior
   and pinned output.
5. **Atomic publish.** One atomic target/no-replace publish (`<out>.partial`,
   fsync, hard-link/rename without overwrite, existing-output refusal, bound
   path refusal, directory fsync) used by both artifacts.
6. **IO / mmap / page cache.** One read-only mmap/page-cache/IO layer (bounded
   fd and page budgets) used by both build and query paths; existing byte and
   token readers may keep their own parsing but share cache/IO primitives where
   behavior can be proven identical.
7. **Hash / identity.** One hashing/canonical-JSON/identity module with
   streaming file SHA-256, verified-input hash reuse (the W90 pattern), and a
   single pre/post bound-input mutation check. No per-module reimplementations.
8. **Refusal registry.** One central registry of named refusal codes and
   constructors, machine-readable for tests. Existing codes remain
   byte-identical; no renaming or silent additions.
9. **Worker pools.** One bounded worker-pool/parallel-map contract, with `-j`
   strictly scheduling-only (output SHA identical for any `-j`). Byte child
   processes and token in-process work both schedule through it; no unbounded
   threads and no per-kernel reimplementation of bounded parallelism.
10. **Query schema and CLI output.** One shared query layer for the token-view
    product surface: pattern loading/validation (`INVALID_PATTERN`, content
    IDs only), exact `sxgc-arch-b-token-view-next-token-schema-v1` field
    order/accounting, deterministic JSONL batches, `--repeat`, `--exact-budget`
    semantics, `-k`/`--limit`, and stderr journaling. The two query *kernels*
    (byte FM/context for `--container`, token FM/wavelet for `--token-index`)
    fill one shared `TokenStats` record. Byte `xsa query`/`branches`/etc. keep
    their existing surfaces unchanged (not unified here).
11. **One `xsa` binary and codebase; no separate optimization tracks.** There
    is one orchestrator, one shared module set, and one place for each
    capability. `xsa build` and `xsa token-build` remain thin product adapters
    over the shared orchestrator (consistent with W77 Q4); there is no second
    builder implementation, no token-only copy of scratch/journal/publish/
    hash/refusal/worker/query plumbing, no new product flag or environment
    gate selecting an alternate approach, and no token-only optimization track.
12. **Optional derived token index, distinct artifact.** The token index stays
    an optional per-tokenizer artifact (`XSTK1`) bound to one Tier-1/tokenizer/
    container/raw triple; it never replaces SXI2, is never auto-built or
    silently kept in sync, and no query silently falls back between byte and
    token sources.

---

## 5. Proposed module / directory map, ownership, seams

### 5.1 Proposed tree (target; no files are created in W93)

```text
xsa/src/
  main.rs                      # one binary; thin subcommand adapters (unchanged dispatch up front)
  build.rs                     # byte route selector (kept; flags-free)

  framework/                   # SHARED framework; depends on neither kernel
    mod.rs
    build.rs                   # shared orchestrator: preflight, plan, run units, verify, pack, publish, stats
    input.rs                   # BuildPlan<M>, PlanUnit<M>, InputMode, FrontEnd trait, bound-path checks
    tape.rs                    # SymbolTape, SymbolEvent, DocumentTable, SepTermPolicy, tiling validation
    geometry.rs                # GeometryRequest, determinism/-j invariance, shared credit/limit formulas
    scratch.rs                 # ScratchDir, lock, .partial staging, cleanup, scratchgov integration, disk preflight
    journal.rs                 # journal record schema, parse/append, resume state machine, foreign-plan/corrupt rebuild
    publish.rs                 # AtomicTarget, no-replace publish, fsync, existing-output/bound-path refusal
    hash.rs                    # sha256 file/bytes/stream, canonical JSON, identity tuples, pre/post check, hash cache
    refuse.rs                  # refusal registry (codes/constructors; existing names byte-identical)
    workers.rs                 # bounded worker pool / parallel_map / slot permit; -j scheduling only
    io.rs                      # read-only mmap, bounded page cache, fd budget, file info
    diag.rs                    # proc_status_kb, loadavg, open_fd_count, trace sink
    query.rs                   # pattern parse/validate, JSONL v1 record emitter, accounting, --repeat/--exact-budget/--limit
    tests/                     # framework unit/integration tests + guard harness

  kernel/                      # ORDER-SPECIFIC code; depends on framework, never on the other kernel
    byte/                      # existing byte ordering kernel (moved/adapted incrementally)
      mod.rs                   # ByteOrderKernel impl of OrderKernel + ByteQueryKernel
      build_pfp.rs             # existing orchestrator pieces that are byte-specific (kernel-driven)
      range_native.rs          # existing byte range/session orchestration
      range_fragment.rs        # existing byte range-fragment orchestration
      chain.rs                 # legacy explicit-only chain (unchanged)
      qlite/ sxi/ sxi2/ ...    # SXI2 format + byte query kernel (existing readers unchanged)
      runtime/                 # bundled C++ runtime stages (xsa/runtime/*) — byte kernel only
    token/
      mod.rs                   # TokenOrderKernel impl of OrderKernel + TokenIndexQuery
      sa.rs                    # token_sa.rs (SA-IS)
      index.rs                 # token_index.rs (XSTK1 format + BWT/wavelet/C/samples + FM/locate)
      build.rs                 # token_build.rs kernel steps only (shard sequence -> members)
      tokenizer.rs             # token_tokenizer.rs (mode a builtin tokenizer + validation)
      view.rs                  # token_view.rs query adapter for the token source

  shared/                      # existing cross-cutting modules that are already shared/adjacent
    tier1.rs                   # Tier-1 binding/read-only accessors (shared)
    docstarts.rs               # m15 parsing (shared)
    identity.rs                # binary identity/version/install (shared)
    recovery.rs                # signal/recovery (shared; currently legacy-chain-only)
    plan.rs                    # byte disk/geometry models (byte-kernel-owned or split into framework/geometry+byte)
    scratchgov.rs              # scratch governor (framework/scratch uses it)
    names.rs docnames.rs places.rs corpus*.rs pilemap.rs ctx*.rs lcpruns.rs session*.rs ...  # byte/query surfaces, unchanged
```

This tree is a target, not a mandated physical move in one step. Migration
(§7) extracts shared modules first and moves/renames files only when a stage's
pins are proven. `xsa/runtime/*` C++ stages remain under the byte kernel and are
untouched; they are compiled exactly as today by `xsa/build.rs`.

### 5.2 Ownership and seam rules

- **Shared framework owner** owns `framework/*` and `shared/{tier1,docstarts,
  identity,scratchgov,...}`. It must not import `kernel/byte` or `kernel/token`.
- **Byte kernel owner** owns `kernel/byte/*` and `xsa/runtime/*`. It reads
  shared framework contracts; it must not import `kernel/token`.
- **Token kernel owner** owns `kernel/token/*`. It reads shared framework
  contracts; it must not import `kernel/byte` or byte `qlite` build/reader
  internals.
- **Allowed product-level boundary:** `token-view` with `--container` dispatches
  to the byte query kernel for the existing byte-source view; its `--token-index`
  source dispatches to the token query kernel. Both emit the one shared v1
  query record. This is a query CLI composition, not a build-kernel dependency.
- **No cross-kernel imports**, no kernel-specific helper duplicated into
  `framework`, no framework conditionals on `OrderKind` for order math. If a
  framework function needs kernel knowledge, it is the wrong abstraction: it
  belongs in `plan()` / `build_unit()` / `pack()` / `open_query()` of the
  kernel.
- **Shared primitives are the only place** hashing, canonical JSON, atomic
  publish, journal/resume, scratch/credits, workers, and refusal codes are
  defined. Kernel code calls them; it does not redefine them.

### 5.3 Front-end and product entries

```text
xsa build  RAW --docs-map MAP -T SCRATCH -o OUT.sxi2
    -> build.rs (byte route selector, unchanged flags)
    -> framework::run(ByteFrontEnd { raw, docs_map, policy }, ByteOrderKernel)
         -> SXI2 v10 artifact (unchanged bytes/pins)

xsa token-build --input-mode tier1-sidecar --tokenizer-sidecar MANIFEST -o OUT.xstk ...
xsa token-build --input-mode builtin-tokenizer --tokenizer T --tokenizer-config C \
                --validate-against-tier1 MANIFEST -o OUT.xstk ...
    -> framework::run(TokenFrontEnd { sidecar | builtin+validation }, TokenOrderKernel)
         -> XSTK1 v1 artifact (unchanged payload; input_mode records the front-end)

xsa token-view (--container C | --token-index OUT.xstk) --tokenizer-sidecar MANIFEST --patterns FILE ...
    -> shared framework::query (validation, schema, budgets, repeat, stderr)
         -> ByteQueryKernel (--container, unchanged byte view)
         -> TokenQueryKernel (--token-index)
```

The byte `xsa build` and token `xsa token-build` subcommands remain distinct
product entries (W77 Q4), but both are thin adapters over the same
`framework::run`; neither owns a private pipeline, journal, publish, hash,
worker, or refusal implementation.

---

## 6. Radical alternative vs recommended design

### 6.1 Option A — shared framework + two narrow ordering kernels (recommended)

As specified in §3–§5.

- **Cost:** moderate refactor. Token side already has the primitives but under
  private implementations; extracting shared modules and adapting token is a
  contained change. Byte side's C++ runtime and SXI2 writer stay untouched;
  only the outer orchestration (journal/scratch/hash/publish/workers) is
  incrementally pointed at shared modules.
- **Complexity:** low-to-moderate. Two explicit kernels with clear ownership
  plus one shared framework; the interface is narrow (plan/build_unit/
  verify_unit/pack/open_query).
- **Risk:** low-to-moderate. Every stage is passive and gated by exact byte and
  token A3 pins; the high-risk byte construction kernel is not rewritten. The
  main risk is accidentally changing shared behavior (hash ordering, journal
  ordering, publish semantics), which pins and guard tests catch immediately.
- **Honesty:** it does not pretend the mathematical orders are the same and it
  does not promise a single "suffix engine".

### 6.2 Option B — one generic suffix/range/χ engine over both inputs (radical)

Concept: define a generic symbol source, a generic prefix-free/range order
engine, and a generic χ/suffixient builder parameterized by alphabet and
boundary policy; produce both SXI2 and XSTK1 artifacts through format adapters
and serve both query surfaces through one query engine.

Where it has appeal: both builds are "order sequences with document
boundaries"; the W77 §4.2 option F token-PFP/radix construction, the W59/W61
shared occurrence-rank store, the W73/W74 bounded merge/tail transport, and the
W87 band-local rank-chunk/χ fold are conceptually similar patterns.

Why it is not recommended now:

1. **The orders are still different.** Byte order is an order over byte
   strings through a recursive PFP dictionary/phrase representation and
   multi-digit range refinement; token order is lexicographic suffix order over
   reversed 17-bit token sequences with structural SEP/TERM. A generic engine
   would be parameterized down to the sequence/transition model and would
   reintroduce two behaviors as branches inside one shell.
2. **The output artifacts and query math are different.** SXI2 m1 run-block
   BWT + m5 χ + m11/m15/m20 + byte FM/context occurrences vs XSTK1 wavelet +
   C table + SA samples + FM/wavelet token histograms. One generic writer/query
   engine would either lose each kernel's exact structure or contain both
   implementations behind format switches.
3. **Pin risk is extreme and asymmetric.** The byte 100 MB/1 GB/10 GB/100 GB
   exact pins and the token A3 pins are established references. Rewriting the
   byte construction into a generic engine risks all of them for no
   A3/A10-scale performance gain; the token index is not even authorized at
   A10 in current scope, so the generic engine would be driven by a much
   smaller, differently shaped workload.
4. **Complexity increases, not decreases.** A generic engine must abstract
   over two different key semantics, boundary policies, rank/alphabet models,
   artifact layouts, and query record types. That is strictly more surface
   than two clear kernels sharing a framework.
5. **Optimization isolation gets worse.** Today a byte optimization risks only
   byte pins. A generic engine lets a token change and a byte change touch the
   same hot code, recreating exactly the semi-independent/entangled path the
   operator wants to avoid, only inside one file.

A narrow, future-only variant worth recording: if a **separately authorized
token scale path** (Pile-scale token suffix sorting, W77 §4.2 option F) ever
needs an out-of-core construction backend, it may reuse the *bounded shared
construction patterns* (external sort/merge, bounded page cache, credit/spill,
rank-store discipline) from the byte stack. Even then, only the construction
backend could potentially be shared; the order definition, artifact payload,
and query kernel remain distinct. It is not part of this design or any
currently authorized lane.

### 6.3 Comparison and recommendation

| Criterion | A: shared framework + two kernels | B: one generic suffix/range/χ engine |
|---|---|---|
| Correctness of both orders | explicit per kernel; easy to audit | parameterized; two behaviors inside one shell |
| Byte pin risk | low (kernel untouched until narrow adapter stage) | high (construction rewrite) |
| Token A3 pin risk | low (incremental token refactor) | high |
| Shared code achieved | all non-order layers (the majority of build/query plumbing) | attempts to share order layer too, mostly via branches |
| Complexity | two clear kernels + small framework | one large parameterized engine + adapters |
| Performance risk | none intrinsic (kernels unchanged) | high for byte already-optimized path |
| Time to land | staged, incremental | multi-month rewrite + full re-gating |
| Optimization isolation | clean (framework once, kernel-specific stays in its kernel) | entangled |

**Recommendation: Option A.** Adopt the shared framework + two narrow kernels.
Reject a generic suffix/range/χ engine for the currently authorized scope.

---

## 7. Migration / refactor stages preserving exact byte and token pins

Every stage is a separate future authorization. W93 implements none of them.
Each stage is passive/behavior-preserving and must stop on the first pin or
refusal mismatch. The byte C++ runtime stages and SXI2 v10 writer/reader are
untouched in all stages unless a stage explicitly says otherwise (and none
currently does).

### Pinned references each stage must preserve

- **Byte A3 canonical container** (`a3.sxi2`): SHA-256
  `253a4e9f0f4287c867a97dbd43d2c0acffd95d94d1aa6bcaaa45474bea808b1b` (3,504,368
  B, v10 flags 825). Existing byte build tests/gates: `xsa/tests/build_pfp.py`,
  `build_pfp_resume.py`, `default_fast_stack_guard.py`, and the accepted byte
  product pins recorded in receipts (100 MB `ee8d83b1…` / 91,598,584 B, 1 GB
  `5aa10bac…` / 846,903,896 B, 10 GB `5f133df3…` / 7,780,454,408 B, 100 GB
  `312958d1…` / 69,146,841,904 B) — only those explicitly authorized for a
  given lane are re-run; no 10 GB/100 GB run is authorized by W93.
- **Token A3 pins** (W78A/W78B accepted): mode (b) `XSTK1` `2,834,128 B` SHA-256
  `7461284b7413ab51b64a067a137df3017c944f2c0764bbf7240e6293665cc30b`; mode (a)
  `2,836,640 B` SHA-256
  `b855ba7aafc1b293fe403f06a06fbd78bcc938381709fa068bb00a8b624f212d` (core
  members identical between modes); XSTW1 payload `061d80b2…` and XSTS1 payload
  `2526e332…` byte-equal to frozen A3 Tier-2; 38/38 query parity, 33/33 named
  refusals; W67 token-view A3 20/20 + 5/5 refusals.
- **No-mutation contract:** Tier-1/Tier-2/canonical container/Emender files are
  read-only; pre/post identity unchanged; existing output refused; no push/
  merge.

### Stage 0 — W93 design (this lane)

- Deliverable: this document + W93 receipt (`README.md`,
  `design_confirmation.json`, `requirements_matrix.json`).
- No code, no build, no gate. Exit: operator/parent accepts or amends this
  design.

### Stage 1 — Shared utility extraction (token-first, passive)

- Create `framework/{hash,diag,refuse,publish,scratch,journal,workers}` (or
  agreed names) as new modules; re-point `token_build.rs` and `token_view.rs`
  to them (shared SHA-256/canonical JSON, atomic `.partial` publish,
  journal/resume, scratch with lock + `scratchgov`/disk preflight, refusal
  constants, diag helpers). Remove token-side duplicate helpers.
- Do **not** touch byte modules, C++ runtime, SXI2 writer, or byte build
  behavior.
- Gates: `cargo test --release --offline token_`; `xsa/tests/token_index.py`;
  `xsa/tests/token_view.py`; A3 mode (b)/(a) outputs byte-identical to
  `7461284b…`/`b855ba7a…` (or core members identical, manifest byte-identical
  given same identity inputs); 38/38 parity, 33/33 refusals; no-mutation;
  existing byte tests `xsa/tests/build_pfp.py`, `build_pfp_resume.py`,
  `default_fast_stack_guard.py` pass unchanged (they must not compile/use the
  new shared helpers yet except where token-only).
- Guard: new shared primitives are used exactly once each (no token duplicates
  remain).

### Stage 2 — Shared query layer (token-view v1 contract, passive)

- Extract to `framework/query.rs`: pattern loading/validation (content IDs,
  max-length bounds), JSONL v1 record emitter/field order, accounting
  invariants, `--repeat` determinism, `--exact-budget`/`--limit`/`-k` plumbing,
  stderr journal formatting helpers.
- Keep both query kernels (`query_token_pattern` byte source and
  `query_token_pattern_index` token source) filling the shared `TokenStats`.
- Do not change byte `qlite` query commands or their schemas.
- Gates: `token_view.py` schema/field-order checks, `token_index.py` 38/38
  parity and `--op query` occurrence equality vs byte path; byte query tests
  unchanged; same A3 pins.

### Stage 3 — `OrderKernel` seam and `TokenOrderKernel` adapter

- Introduce `framework/{build,input,tape,geometry}.rs` and the `OrderKernel` /
  `SymbolTape` / `DocumentTable` / `SepTermPolicy` / `PatternQuery` interfaces.
- Implement `TokenOrderKernel` by adapting existing token code (move the
  kernel steps out of `token_build.rs` into `kernel/token/build.rs`, keep
  `token_index.rs` format/query, `token_sa.rs`, `token_tokenizer.rs`); make
  `xsa token-build` a thin adapter over `framework::run(TokenFrontEnd,
  TokenOrderKernel)`.
- Keep `BuildPlan`/plan digest/journal phases identical in effect; ensure
  resume/corrupt-scratch/foreign-plan refusals still emit the same codes.
- Gates: full W78A token A3 acceptance surface (mode (b)/(a) exact SHAs, all
  33 refusals, resume/-j invariance, schema) and `cargo test` token tests; no
  byte change. Byte build tests remain unchanged.

### Stage 4 — Byte orchestration adapter (narrow; last; highest caution)

- Adapt `build_pfp.rs`/`range_native.rs`/`range_fragment.rs` outer
  orchestration only where safely equivalent: shared hashing/verified-input
  reuse, shared refusal registry constants, shared journal record helpers,
  shared diag, shared scratch lock/credit helpers; then (optionally) route
  `xsa build` through `framework::run(ByteFrontEnd, ByteOrderKernel)` with
  `ByteOrderKernel` driving the existing range-native/range-fragment helper
  sessions.
- **Do not** rewrite `xsa/runtime/pfp/*` C++ construction, `Route`/`Emit`
  kernels, m1 coding, or SXI2 v10 member layout. Do not change byte CLI flags
  or geometry. Do not change `qlite.rs` query schemas.
- Because the byte stack carries accepted 100 MB/1 GB/10 GB/100 GB pins, this
  stage must be split into small sub-steps, each gated by the byte tests plus
  the highest authorized exact pin; any SHA or refusal mismatch stops the
  stage. (Which pins are authorized for this stage is open question OQ2; W93
  authorizes none.)
- Byte A3 canonical container reader must still read `253a4e9f…` unchanged;
  existing `build_pfp` fixtures must build byte-identically.

### Stage 5 — Token kernel improvements inside the shared framework (optional/later)

- Wire token-build `-j` to the shared worker pool (currently recorded only;
  output must stay identical for any `-j`).
- Address W78A residual: mode (a) currently buffers all validated per-shard
  sequences in memory; a streaming split/redesign should be done inside the
  token front-end/token kernel without creating a second pipeline.
- Implement the deferred `--emit-tier1`/`--refresh-tier1` (W78A deferred) in
  the shared front-end/journalling (operator-owned local dir only, exact
  XST1M001 v1, no sidecar v2, no Emender writes) only if separately authorized
  and after Q10/Q11 acceptance rules.
- Gates: A3 pins unchanged; any A10/other scale gate requires its own explicit
  authorization (not granted by W93).

### Rollback/containment

Every stage is additive with old paths intact until the new shared call is
proven; each stage's commit can be reverted without touching the construction
kernels or accepted artifacts. Shared module extraction keeps behavior
identical; any divergence is caught by the pins before a stage closes.

---

## 8. Tests and guards preventing divergence

To keep the two kernels from drifting into separate plumbing or optimization
tracks, add these guards in a future lane (design only here):

1. **Duplicate-primitive guard** (`gates/unified_build_guard.py` or a cargo
   test): fail if `kernel/byte/**` or `kernel/token/**` defines a private copy
   of shared primitives (SHA-256 file/bytes, canonical JSON, atomic write/
   publish, journal append/parse, scratch lock/preflight, refusal registry
   constructors, proc/loadavg diag, pattern validation/JSONL emitter). During
   migration, an explicit allowlist of pre-existing byte exceptions is
   permitted and must shrink monotonically; new exceptions fail.
2. **Single-binary / single-builder guard:** assert one `xsa` binary and that
   `xsa build` and `xsa token-build` resolve to the same `framework::run`
   orchestrator; assert no alternate builder path, no new flag/env selecting a
   different build approach or kernel, and no SXI2 token member.
3. **Cross-import boundary guard:** fail if `framework/**` imports
   `kernel/**`, or if `kernel/token` imports `kernel/byte` build/reader
   internals (or vice versa), except the documented token-view `--container`
   product dispatch.
4. **Exact pin gate (byte):** canonical A3 container `253a4e9f…` readable
   byte-for-byte; existing `xsa/tests/build_pfp*.py`,
   `default_fast_stack_guard.py` and authorized accepted byte product pins pass
   after every stage. Byte SXI2 parser/writer diff remains empty unless a stage
   explicitly changes it (and none in this design does).
5. **Exact pin gate (token):** A3 mode (b) `7461284b…` / mode (a)
   `b855ba7a…`, core-member identity between modes, XSTW1/XSTS1 payload parity,
   38/38 parity, 33/33 refusals, resume/corrupt-scratch/foreign-plan, `-j`
   invariance.
6. **Query schema freeze:** assert exact `sxgc-arch-b-token-view-next-token-schema-v1`
   field set and order, zero byte counters for token source, ascending
   histogram keys, SEP present/TERM absent, accounting invariants, byte-answer
   equality for `--op query` spans, and no schema bump.
7. **Refusal registry test:** every named code is defined once and covered by
   at least one fail-closed test; byte and token codes remain byte-identical to
   the accepted receipts; no silent code additions.
8. **Artifact-type separation test:** XSTK1 reader refuses SXI2 by name and
   SXI2 reader refuses XSTK1 by name; no shared magic/member overlap; SXI2
   canonical container untouched by token-build.
9. **Determinism/`-j` test:** same artifact SHA for `-j 1` vs `-j N` for both
   builds; plan digest independent of thread scheduling.
10. **No-mutation snapshot:** the existing 22-path/stat snapshot pattern over
    bound Tier-1/Tier-2/container/tokenizer/Emender assets must report
    `changed_paths: []` in every refactor gate.

The guard harness is the mechanical enforcement of the operator's requirement:
the token path cannot grow its own private scratch/journal/hash/query/worker
implementation or its own optimization track without failing a test.

---

## 9. How future optimizations apply once

- **Framework-level optimizations** (bounded page cache/mmap, FD cache,
  worker-pool scheduling, credit/spill accounting, journal/resume compression,
  verified-input hash reuse, external merge-tree/FD windows, atomic publish,
  diag/tracing) are implemented **once** in `framework/*` and inherited by both
  kernels. If a token optimization wants a better page cache or credit
  accounting, the work happens in the framework and benefits byte too.
- **Kernel-level optimizations** live inside that kernel's `build_unit`/
  `pack`/`open_query` and must not leak into shared code. The byte kernel may
  keep optimizing its PFP/Route/Emit/Wires+Run path (e.g. W94's inline
  rank-ordered PFP event producer for the W87 fold is a **byte-kernel**
  optimization: it changes the byte rank/lift event production). The token
  kernel may optimize SA/wavelet/FM inside its kernel. Neither adds a product
  flag or alternate builder.
- **No separate optimization tracks.** Any change that improves a shared
  concern is reviewed as a framework change with both kernels' pins gated;
  any change that improves one kernel is reviewed as a kernel change with that
  kernel's exact pins gated and the other kernel's build code untouched
  (except shared framework changes, which are gated on both).
- **Optimization admission rule for the token path:** a token speed/memory
  improvement may not fork plumbing (scratch/journal/hash/publish/workers/
  query) into token files. It is either a framework change or a token-kernel
  change under the kernel interface.
- **Byte optimization admission rule:** a byte optimization may not alter
  `XSTK1` or token behavior; shared-code changes it relies on must pass token
  pins as well.
- **Scale paths:** no 100 GB/Pile/scale claim is made. If a future authorized
  token scale path needs out-of-core construction (W77 §4.2 option F), it uses
  the same shared bounded-construction patterns (once) and remains its own
  kernel, not a second build path.

---

## 10. Explicit decisions

| ID | Decision | Rationale |
|---|---|---|
| D1 | Adopt **shared framework + two narrow ordering kernels**; reject a generic suffix/range/χ engine for this scope. | Orders/artifacts/query math differ; preserves pins; lowest cost/complexity/risk; extra isolation. (§6) |
| D2 | Keep **one `xsa` binary** and keep `xsa build` / `xsa token-build` as **thin product adapters** over one shared orchestrator; preserve flags-free routes and byte CLI unchanged. | Satisfies "one codebase, one build approach" and W77 Q4 distinct token-build subcommand; avoids flags that select alternate builders. |
| D3 | Keep **distinct artifact types**: canonical `SXI2 v10` for bytes, optional derived `XSTK1 v1` for token space; token index stays optional and bound per tokenizer/Tier-1/container. | Frozen W77/W78 constraints; avoids format overloading and silent fallback. |
| D4 | Define the **minimal `OrderKernel` interface** (`plan`, `build_unit`, `verify_unit`, `pack`, `open_query`) over shared `BuildPlan`/`SymbolTape`/`DocumentTable`/`SepTermPolicy`/`BuildCtx`; keep CLI/preflight/scratch/journal/credits/hash/identity/publish/workers/refusals/query-record in the shared framework. | Explicit boundary between unavoidable divergence and required unification. |
| D5 | Migration is **token-first passive extraction**, then query layer, then `OrderKernel` seam/token adapter, then a **narrow byte orchestration adapter last**; byte C++ runtime and SXI2 writer/reader untouched. | Minimizes risk to accepted byte pins while removing token duplication; byte refactor is the highest-risk step and is isolated. |
| D6 | **Optimizations apply once**: framework-wide once, or inside one kernel; no token-only plumbing fork or optimization track. W94 is a byte-kernel optimization. | Directly answers the operator concern and prevents divergence. |
| D7 | W93 is **design-only**: this document and `gates/receipts/architecture-b/unified-build-design-w93/` only; no code/build/gate/asset mutation. | Lane scope. |

---

## 11. Open questions

These need operator/parent/Emender direction before the relevant future
implementation stage; none blocks W93 design acceptance itself.

| ID | Question | Design recommendation | Blocks |
|---|---|---|---|
| OQ1 | Are the module names/paths (`framework/*`, `kernel/byte`, `kernel/token`) and the `OrderKernel` trait shape acceptable? | Use these as the target; finalize names in the Stage 1/3 design. | Stage 1/3 |
| OQ2 | Which exact byte pins gate the Stage 4 byte orchestration adapter (A3 canonical container + A3 tests only, or also 100 MB / 1 GB / 10 GB pins)? | Gate by A3 reader/container + existing byte tests first; re-running 10 GB/100 GB requires separate explicit authorization (not granted). | Stage 4 |
| OQ3 | How far to share SXI2 format helper code: only new XSTK1 uses shared helpers (byte untouched) vs extracting/refactoring SXI2 writer/reader helpers? | Keep SXI2 writer/reader untouched initially; only share helpers proven byte-identical on full pins. | Stage 4 |
| OQ4 | Should `token-build` adopt `identity::Launch::check`/binary-provenance checks like byte builds (currently it does not call it)? | Requires explicit decision: adding a check adds a refusal path; keep token manifest `build_tool` as today unless requested. | Stage 1/3 |
| OQ5 | Should deferred `--emit-tier1`/`--refresh-tier1` and the W78A mode (a) streaming-shard redesign be in the same future lane as the shared front-end, or separate? | Map them to the shared front-end journal/scratch design but authorize separately; they are not needed for deduplication. | Stage 5 |
| OQ6 | Should token-build `-j` be wired to the shared worker pool (currently recorded only) as part of the refactor, and is in-process parallel SA/wavelet acceptable if pins stay exact? | Yes, scheduling-only with `-j` invariance gate; do it after the seam exists. | Stage 3/5 |
| OQ7 | Confirm the refusal registry only centralizes existing codes and never renames/adds codes without separate approval. | Yes — keep every `TOKEN_INDEX_*`, byte `PFP_*`/`RANGE_*` and `EXACT_BUDGET_EXCEEDED` string byte-identical. | Stage 1 |
| OQ8 | Does the architecture refactor itself require new Emender acceptance, or is W93 an internal sxgc design confirmation with existing W77/W78 acceptances unchanged? | Internal sxgc design confirmation; existing Emender-bound hashes/acceptances unchanged. | all later stages |
| OQ9 | Confirm W93 does not authorize A10/10 GB/100 GB/Pile, new product flags, token-χ, sidecar v2, or any production edit. | Confirmed as stated in §0. | — |

---

## 12. Traceability to the operator concern

| Operator/task requirement | Where addressed |
|---|---|
| Token index must not be a second semi-independent build path with separate optimizations | §1, §2.3 (duplication audit), §4 (required unification), §5 (one orchestrator/kernels), §8 (duplicate/builder guards), §9 (optimize once) |
| One codebase and one build approach; early front-end yields tokenized or byte-level corpus, everything after shares code | §4.1–§4.12, §5.1–§5.3, §7 stages 1–4 |
| 1) What cannot be identical: different mathematical orders | §3.1 |
| 1) Token-space `XSTK1` vs canonical `SXI2` distinct artifacts | §0, §3.2 |
| 1) Ordering kernels necessarily differ; minimal `OrderKernel` interface and inside vs shared | §3.3, §3.4 |
| 2) What must be unified: shared BuildPlan/InputIR/SymbolTape/DocumentTable/SEP-TERM policy | §4.1 |
| 2) Tier-1/tokenizer validation/front-end modes | §4.2 |
| 2) Sharding/geometry/credits/scratch/journal/resume/atomic publish/IO/mmap/cache/hash/identity/refusal registry/worker pools/query schema+CLI | §4.3–§4.10 |
| 2) One xsa binary/codebase; no duplicate token-build container/query/pipeline plumbing or separate optimization tracks | §4.11, §5.3 |
| 2) Optional derived token index, distinct artifact type | §0, §3.2, §4.12 |
| 3) Audit current duplication (`token_build`/`token_index`/`token_view` vs `build_pfp`/`range_fragment`/`range_native`/`qlite`) | §2.1–§2.3 |
| 3) Concrete module/directory map, ownership/seams/interfaces | §5 |
| 3) Migration/refactor stages preserving exact byte and token A3 pins | §7 |
| 3) Tests/guard preventing divergence | §8 |
| 3) Future optimizations apply once | §9 |
| 3) Radical alternative (generic suffix/range/χ engine) vs shared framework+two kernels; cost/complexity/risk; recommendation | §6 |
| No A10/100 GB or expanded scope | §0, §7, §11 OQ9 |
| Design-only, no production edits/build, no Emender/Tier1/Tier2 edits, one writer, no push/merge | §0, §13, receipt |

---

## 13. Bound inputs and verification performed in W93

Read-only inspection only; no file outside this worktree was modified and no
production file was edited. Bound baseline and hashes are recorded in
`gates/receipts/architecture-b/unified-build-design-w93/design_confirmation.json`.

- **Baseline:** SXGC main `af03b0c9516379a39cd1e35906e6055ba4384cd2`.
- **Architecture B design and addendum:** `docs/architecture-b-token-index-design.md`
  `216ea93e…`, `docs/architecture-b-token-index-design-w77c-addendum.md`
  `916ca2e8…`, `docs/architecture-b-token-view-design.md` `8f3e585f…`.
- **Design/prototype receipts:** W77 `README.md` `54a60613…`,
  `design_confirmation.json` `0e07a932…`,
  `design_confirmation_local_pipeline.json` `5ec67693…` (canonical
  `32a80dab…`), `design_confirmation_w77c_addendum.json` `fa5519d5…`; W78A
  `README.md` `3a20f1a5…`, `gate_summary.json` `625017ce…`,
  `emender_acceptance_a3.json` `01cc4cc4…`; W78B `README.md` `46ecc35a…`,
  `gate_summary.json` `fa8e9efb…`, `implementation_identity.json` `54a18a8b…`;
  W67 `design_confirmation_w67.json` `0528ce59…`.
- **Byte build docs and W82/W83/W87/W89/W90/W91 receipts:** `docs/build-pfp.md`
  `b5bf0b6e…`, `docs/range-fragment.md` `bb8e7a3b…`,
  `docs/pfp-component-inventory.md` `0832ad49…`,
  `docs/remaining-work-plan.md` `33e02d08…`, and the W82/W83/W87/W89/W90/W91
  READMEs listed in the confirmation JSON.
- **Source audited (read-only, hashes recorded in the confirmation JSON):**
  `xsa/src/{token_build,token_index,token_sa,token_tokenizer,token_view,build,
  build_pfp,range_native,range_fragment,qlite,sxi,sxi2,tier1,plan,scratchgov,
  identity,recovery,main}.rs` and the `xsa/runtime` directory layout.
- **Validation performed:** duplication audit (grep/inspection of helper
  definitions and line locations), source line counts, baseline commit and
  file hashes, confirmation canonical-hash convention verified against the
  prior W77/W77b receipts (`json.dumps(obj_without_confirmation_sha256,
  sort_keys=True, separators=(',',':'))` → SHA-256), and scope check that only
  W93 docs/receipt files were added.
