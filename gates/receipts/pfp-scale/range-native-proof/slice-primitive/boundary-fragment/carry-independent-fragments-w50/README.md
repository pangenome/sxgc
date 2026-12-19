# W50: carry-independent single-order fragment schema, bounds, and exact bounds prototype

Base: `main` `ca43524f` ("docs: plan remaining one-day, disk, and superband lanes
after W47"). Isolated worktree only; no push/merge; no Emender/Tier-2 or
Architecture-B edits. Default path, pins, journal v4, chi-only writer, tail-v2
and group log are unchanged. Per operator policy the W47 stack is the single
default `xsa build` path: this lane adds **no compile/runtime gate, no env flag,
and no alternate builder**. All new code is reached only from the existing
`range_fragment selftest` subcommand and the existing private `integrate` lab
path; `plan-native`, `wires-native`, `run-native` and `assemble-native` are not
modified. The work is a design + exact bounded prototype/fixture.

## 0. Result in one paragraph

The W42 carry-dependency inventory is made precise and separated into two very
different classes. Global `row_base`, `run_base`, open-run merges, the canonical
1024-run m1 reblock, `m12` run-start rows, `m13` per-symbol directories,
`code_runs`, boundary rows and `end_boundary` are all **derivable at assembly
from the local fragments alone** with bounded state and no rollback of the
row expansion. `chi`/compressed chunks and `tail-v2` are already bounded or
row-local and stay on their existing contracts (W1 10,864 B/range transducer
capsule + `range-stream-context` v2 partials folded once). The only genuinely
non-derivable carry-dependent output is **`m11` sampled tail positions**: a
sample value is the SA position `p` of the last row of a run; the fragment m1
payload carries only `(code,length)`, so no assembly transform can recover it.
The legal m11 output is one tail per `S = 2^sa_stride` global runs, selected by
`(run_base + j) mod S`. Because every local closed run `j` is selected by some
phase `run_base mod S` (Lean `phase_cover`) and only the residue matters
(`localSamples_mod`), an unknown-phase record that must emit every legal sample
has to retain all local tails: `8*local_runs` bytes per range, `251 GB` at
100 GB (`3.1e10` runs), `S = 64` times the legal m11 bytes. That is the
information-theoretic obstruction; it is a streaming/unknown-phase lower bound,
not a claim that the tail can never be reconstructed from the index (the
bounded alternatives are in section 5). The exact bounded contract is therefore:
**a carry-independent local fragment plus one O(1) run-base phase per range**.
The prototype proves the contract byte-exact against the production reference
on the synthetic global oracle (both styles, all seams, strides 2^4..2^10) and
against the accepted 100 MB canonical container (`ee8d83b1...`, 91,598,584 B).

## 1. Exact carry-dependency classes

| output/field | W42 dependency | W50 resolution | bounded state |
|---|---|---|---|
| `row_base`/`row_count` | plan (not carry) | plan value; resolver checks contiguity `sum(rows)=n` | O(1)/range |
| `run_base` / `runs_closed` | prefix of previous closed counts | `C_g = local_runs_g - end_open_g`, `B_g = sum_{i<g} C_i`; derived from local fragments and seam bytes | O(1)/range |
| seam `end_open`/`start_open` | boundary bytes of adjacent ranges | `end_open_g = (last_byte_g == first_byte_{g+1})`, code equality checked; fresh requires both differ | O(1)/boundary |
| `first_run_row`/`idx_row` | carried open-run start row | `row_base` for fresh; propagated open-run start row for a continued range | O(1)/range |
| open-run merge | `GroupCarry`/`CarryIn` open fields | merge law from memo §8: `len=lenA+lenB`, `h=hA`, `t=tB`, `top=topA`, `interior=min(interiorA, topB, interiorB)`, `start_row=startA` | O(1)/boundary |
| m1 canonical blocks | global `k = run_base+j`, 1024-run grid | decode local block bitstreams (existing m1 payload), merge seam run, re-encode with `Blocks::encode_run` on `k/1024`; no per-run offset index stored | local m1 payload + O(block header) |
| `m12` run-start rows | `k mod 1024==0`, `sample_row` | derive while walking decoded merged runs with `sample_row` from `first_run_row`; continued first run uses merged length | 8 B per legal m12 sample |
| `m13` per-symbol directory | `occ[c] mod 256`, `k-lastSample[c]>=1024`, cumulative `cum` | derive while walking decoded merged runs, maintaining the 256-entry `occ/cum/lastSample/lastSampleOcc` state; cross-checked against composer carry. The resolver emits the canonical per-run m13 entries directly in global run order, so `assemble_sections` needs no cross-owner repair pass; the composer's `fixes`/`RepairLedger` path for `GroupCarry` is unchanged and independently checked | 8 B per legal m13 sample + 4x256 u64 state |
| `code_runs`/header counts | closed merged runs | counted during the same walk | 256 u64/range |
| `m11` sampled tails | phase `run_base mod S` + tail `p` of the sampled run | local encoder stores `{local_run, tail}` only for the supplied phase; resolver shifts by derived `run_base` and validates phase/grid; absent phase refuses by name | 16 B per legal m11 sample |
| chi / compressed chunks | ordered per-run `(code,head,tail,top,interior)` + sweep state | unchanged W1 first-touch transducer capsule (10,864 B/range + reference state) resolved at assembly against the composed carry; `XSCHIWC1` phase-1 + atomic merge unchanged | bounded capsule/range |
| `tail-v2` | row-local m20 partial + doc-map identity | unchanged: per-range partials, single fold to final m20/m15 trailer | output-sized |
| boundary rows / `end_boundary` | first/last local row/run | stored in local header (`first/last_byte, first/last_code, first/last_run_*`); `--end-boundary continue/fresh` to the chi writer unchanged | O(1)/range |

The key structural fact (proved in the selftest and the 100 MB fixture) is that
the W42 field table lumped derivable state together with the one non-derivable
value. Everything except `m11` tail selection can be reconstructed from the
local row segmentation and the local run bitstream with bounded state, without
trusting the composer; the composer's carry stays as an independent cross-check.

## 2. Carry-independent local fragment schema (`XSCFRG01` v1)

A range fragment is written **without any `CarryIn`**:

```
CFHeaderDisk (216 B, fixed):
  magic[8]="XSCFRG01", version=1
  range_id, row_base, row_count, local_runs     # cold local segmentation count
  first_code, last_code, first_byte, last_byte  # raw bytes + mapped codes
  has_phase, phase, m11_count, block_count      # phase = run_base mod 2^sa_stride
  first_run{len,h,t,top,interior}               # local first run fields
  last_run{len,h,t,top,interior}                # local last run / outgoing open run
  header_bytes, payload_bytes, checksum
CFBlockDisk (48 B) + heads/lengths bitstreams:
  first_local_run, run_count, heads_nbits, lengths_nbits, heads_bytes, lengths_bytes
CFM11Disk (16 B): local_run, tail
```

* Local blocks are the range's **cold local** 1024-run blocks (`first_local_run
  = 0,1024,...`). The encoder is identical in run segmentation to `FragEncoder`
  starting cold; the outgoing open seam run (`end_open`) is not encoded in
  blocks and is kept in `last_run_*`, exactly as the canonical fragment keeps it
  in `open_*`.
* `has_phase`/`phase` is the **only** carry-derived input to the encoder: an
  O(1) integer. `phase = first global run index mod S`. With the phase, the
  encoder records `m11 {local_run:j, tail:cur_t}` when `(phase+j) mod S == 0`
  and the run closes in this range (`j < closed_g`). Without a phase it keeps
  no m11 entries and the resolver refuses by name.
* No global run index, no canonical block index, no `m12`/`m13`, no
  per-local-run tail candidate table and no raw-row/sideband artifact is stored.

## 3. Assembly resolution contract

`resolve(local fragments, corpus codes, sa_stride, total_rows, optional
composer carry)` walks ranges in plan order and produces canonical `Frag`
values:

1. Check contiguous `range_id`, `row_base` continuity, `row_count>0`,
   `sum(row_count)=total_rows`, last range closed.
2. Derive seam bits from adjacent `(last_byte,first_byte)` and verify code
   equality/inequality against the composer rule; derive `end_open_g`.
3. Derive `closed_g = local_runs_g - end_open_g`, `run_base_g = prefix sum`,
   `first_run_row` (fresh `row_base`, continued propagated open start row),
   `start_open_*` fields and the outgoing `open_*` fields with the merge law.
4. Decode local block bitstreams sequentially (canonical Huffman from
   `canonical_huffman_m1` + gamma lengths; exact bit counts checked, no padding
   accepted). For `start_open`, local run 0's decoded length is replaced by
   `open.len + local_len` for the merged global run.
5. For each merged closed run `j` at `k = run_base_g + j`: emit `m12` when
   `k mod 1024 == 0`, emit `m13` with the 256-entry sample state, append to
   canonical block `k/1024`, count `code_runs`, advance `sample_row`/`cum`/`occ`.
6. Verify `sample_row + open.len == row_end` for open ranges and
   `sample_row == row_end` for closed ranges; check open-run row extents.
7. Validate `m11`: phase present, `phase == run_base_g mod S`, expected count,
   strict local run order, `(run_base_g+local_run) mod S == 0`; emit
   `{run_base_g+local_run, tail}`.
8. When the composer carry is supplied, cross-check every derived field
   (`run_base, idx_row, open fields, occ/cum/lastSample/lastSampleOcc`) and
   refuse on any disagreement.

No decoded run vector is materialized: the walk is streaming, one run at a
time, with only the 256-entry sample state, one partial canonical block, and
the local `m11` output vector in flight.

### Named refusals (new)

`carry-free fragment magic/version`, `fragment range ids are not contiguous`,
`fragment row base discontinuity`, `empty fragment range`, `seam code
continuation mismatch`, `fresh boundary bytes/codes are equal`, `open run
continuity`, `open run code mismatch`, `open run row extent mismatch`, `run base
disagrees with composed carry`, `run start row disagrees with composed carry`,
`open fields disagree with composed carry`, `sample state disagrees with
composed carry`, `local block first run discontinuity`, `local block run count
exceeds closed runs`, `local block bitstream length mismatch`, `local closed run
count mismatch`, `open run does not reach the range row end`, `closed range does
not reach its row end`, `m11 phase missing`, `m11 phase mismatch`, `m11 sample
count mismatch`, `m11 sample grid mismatch`, `m11 local run out of range`,
`m11 local run order`, `fragments cover N rows`, `corpus ends inside an open
local run`.

## 4. State and size bounds

Per range:
* header: **216 B** (fixed);
* blocks: local m1 payload bitstreams (the same `(code,length)` information as
  the canonical m1 payload; seam run lengths are summed once at assembly) + 48 B
  per local 1024-run block;
* m11: 16 B per legal sampled run in this range; total across ranges =
  canonical m11 count + at most one entry per seam (an outgoing open sample is
  dropped), never all local runs;
* no per-run bit-offset, tail, row or sideband table: extra state beyond the
  legal m1/m11 output is **O(1) per range + O(256) fixed arrays**.

Resolver state: 256-entry `occ/cum/lastSample/lastSampleOcc`, one open-run
record, one partial canonical block, current decoded run, and the range's m11
entries (output-sized).

All-tail alternative (phase unknown): `8 * local_runs` bytes per range. On the
100 MB fixture `100,000,503` rows / `38,647,521` runs gives ~309 MB of candidate
tails versus ~4.83 MB legal `m11` payload; projected to the 100 GB corpus
(~3.1e10 runs) ~**251 GB**, `S=64` times the legal m11 bytes. The synthetic
fixture measured `all_tail_bytes / m11_bytes = 47200 / 744 = 63` at stride
64 (`runs/m11 = 5900/93 = 63`).

## 5. Information-theoretic obstruction and minimal additional state

**Obstruction (m11 only).** In the streaming unknown-phase model, a run's
sampled tail is an arbitrary SA value `p` of its last row. m1 carries
`(code,length)` only, so `p` is not a function of the fragment payload. Let a
range have `c` closed local runs and let `S=2^sa_stride`. For phase
`b = run_base mod S`, the legal sample set is
`localSamples S b c = {j<c : (b+j) mod S = 0}`. `localSamples_mod` shows only
`b mod S` matters; `phase_cover` shows every `j<c` is selected by some
`b<S`. Hence any data structure that can return the exact sample set for every
possible phase must distinguish all `c` tail values (no compression is assumed
for arbitrary positions); storing the legal `c/S` output for one phase is not
enough. This is a lower bound for one-way streaming with no later reconstruction
query. It does **not** prove tails cannot be reconstructed from the index; see
alternatives (3)-(4).

**Minimal additional state / bounded alternatives.**

1. **Recommended: job-level run-grid phase pipeline (single order, bounded).**
   Order each job once into its bounded lane arena (\<= `slot_cap` slots);
   compute from those ordered descriptors the job's local run count, boundary
   symbol and `DirectGroupScan`/`DerivedWires` summary without row expansion
   (the W6/W7/W20 descriptor grid; `position_reads=0`). The prefix composer
   supplies each job's `run_base mod S` and the range's closed-run base in
   O(1) per job (total O(jobs), not per row). The worker retains only that one
   job's ordered slots in the already-bounded lane arena while the phase barrier
   resolves (bounded by the existing `slot_cap * sizeof(Slot)` per lane and the
   team's in-flight job window), then expands the same ordered slots once,
   emitting exact m11/m12/m13 and the local fragment. This keeps one descriptor
   order and one row expansion; the extra state is the O(1) phase and the
   existing bounded arena, not per-run tails.
2. **Range-level grid phase pre-pass.** A separate order+symbol pass per range
   (W6/W7: 100 MB optimized grid ~31.5 s order + 24-32 s grid CPU, `position_
   reads=0`); costs a second descriptor order unless slots are retained.
3. **Run-phase-aligned range planning.** Cut ranges so each `C_g` is a multiple
   of `S` (then `B_g mod S = 0` for every range and m11 is local phase 0); needs
   run counts at plan time and changes the range geometry, so not adopted.
4. **Assembly-side sparse tail reconstruction (memo §10).** Keep the range scan
   fully carry-independent and resolve sampled run-end row ranks from bounded
   descriptor-tile mass landmarks plus sparse `View` position/successor queries
   at assembly (no phase barrier). Bounded tile metadata, but requires View/
   Route liveness at assembly and sparse endpoint probes; not wired in W50.
5. Retain all local tails: **refused** (`8*local_runs` bytes, 251 GB at 100 GB).

`chi` is the other non-m1-dependent output (M3 `BOUNDARY_CHI_CARRY_PROBE`): the
witness multiset depends on the ordered `(code,head,tail,top,interior)` stream
and sweep carry, so m1 cannot reconstruct it. It already has a bounded
carry-independent resolution contract: the W1 first-touch transducer summary
(10,864 B/range) plus reference state is carry-independent; the deferred witness
correction is resolved at assembly against the composed carry, the compressed
chunk phase-1 file is sealed read-only and merged with `merge_sealed_chunk_atomic`
(no `O_TRUNC`), and `tail-v2` context partials are row-local and folded once.
W50 does not change chi/chunks/tail code.

## 6. Prototype and fixtures

Implemented in the existing lab/test surface (no new gates/flags):
`xsa/runtime/pfp/range_fragment.cpp` adds `namespace carry_free` (`LocalEncoder`,
`resolve`, `HuffDec`/`BitReader` canonical m1 decode, size/bound accounting), a
new `selftest` carry-free fixture (`carry_free_selftest`) and an `integrate`
lab-only pair scan (`emit_range_pair`) used when `!full && local_wires` that
feeds a canonical `FragEncoder` and a carry-free `LocalEncoder` from the same
row stream, resolves the local fragments against the composer carry, checks
byte identity with the oracle fragments and assembles the resolved fragments for
the canonical-container member comparison.

### 6.1 Synthetic global oracle (`range_fragment selftest`)

`CARRY_FREE_SELFTEST_PASS styles=2 strides=4..10 cases=14 ranges=1729
open_seams=1519 fresh_seams=210 refusals=7 byte_identity=1 section_identity=1`

`CARRY_FREE_BOUND local_bytes=451160 canonical_bytes=4082221
extra_abs_bytes=3631061 all_tail_candidate_bytes=342552 runs=41300 m11=740
m12=49 m13=518 local_header_bytes=216 canonical_header_bytes=2304`

`CARRY_FREE_OBSTRUCTION m11_phase_missing_refused=1 stride_exp=6 runs=5900
m11_samples=93 all_tail_bytes=47200 m11_bytes=744 ratio=63`

The fixture uses the same synthetic run streams and exact production
`Blocks`/`StreamRunIndex` reference container as the existing boundary
selftest; it checks every resolved `Frag` **byte-for-byte** against
`FragEncoder` output and checks the resolved fragments assemble to the
reference container members (all seven section members). Refusals: missing
phase, phase mismatch, m11 count, seam byte, local run count, local block run
count, open run length. Local fragments are smaller than canonical fragments
mainly because the fixed header is 216 B vs 2304 B and m12/m13 are not stored.

### 6.2 100 MB exact fixture

The lab binary was built from this worktree (`xsa/runtime/pfp/range_fragment.cpp`,
`lean/PfpGridAlgebra.lean`) with the existing private prototype flags
(`-DONE_EXPANSION_PROTOTYPE -DPFP_COMPRESSED_CHI_CHUNKS
-DPFP_PARALLEL_ROUTE_REFINE -DPFP_PAGED_ROUTE_DIRECTORY`, the same four flags
as W41-W43) and no new gate. The `integrate` non-full local-Wires lab path runs
a per-range pair scan (`emit_range_pair`) that feeds the canonical `FragEncoder`
and the carry-free `LocalEncoder` from the same row stream, resolves the local
fragments against the composed carry, requires every resolved fragment to be
**byte-identical** to the `FragEncoder` oracle fragment, then assembles the
resolved fragments and compares m1/m4/m7/m10/m11/m12/m13 against the accepted
canonical container `/tmp/alt-run-1-2/index`
(`ee8d83b1...`, 91,598,584 B). The lab geometry is two-pass
(`wires` local summary then fragment pair scan, `row_expansions=2`); pass 2 is
the one-order/one-row-stream pair scan. The production single-order scheduler
change is not wired (section 8).

100 MB K=2 fresh (`target 1,000,000`, 146 jobs, plan `[0,83)`/`[83,146)`,
`fresh=1 open=0`; host load average ~217 at launch, shared host, directional
timings only):

```
CARRY_FREE_LAB ranges=2 verified=1 local_bytes=46703440
  canonical_bytes=87680902 extra_abs_bytes=40977462
  all_tail_candidate_bytes=309180168 runs=38647521 m11=603868 m12=37742
  m13=1252110
BOUNDARY_MEMBER_CMP m1/m4/m7/m10/m11/m12/m13 equal=1 (canonical container
  /tmp/alt-run-1-2/index, ee8d83b1..., 91,598,584 B)
```

`tests/integrate-100m-k2-fresh.stderr` (wall 2:53.95, 315.93 user + 11.86 sys,
max RSS 663,936 KiB, exit 0), `summary.log`, `time.log`.

100 MB K=2 open (`target 2,000,000`, 59 jobs, seam `seam_len=20`,
`fresh=0 open=1`, `BOUNDARY_CONTINUATION g=1 job=3`):

```
BOUNDARY_LOCAL_PREFIX ranges=2 runs=38647521 fresh=0 open=1 prefix_s=0.000637
CARRY_FREE_LAB ranges=2 verified=1 local_bytes=46703426
  canonical_bytes=87680901 extra_abs_bytes=40977475
  all_tail_candidate_bytes=309180176 runs=38647521 m11=603868 m12=37742
  m13=1252110
BOUNDARY_MEMBER_CMP m1/m4/m7/m10/m11/m12/m13 equal=1
```

`tests/integrate-100m-k2-open.stderr` (wall 4:48.98, 300.92 user + 10.38 sys,
max RSS 876,664 KiB, exit 0), `summary.log`, `time.log`.

In both arms the resolved local fragments are byte-identical to the
`FragEncoder` oracle fragments (`verified=1`), the assembled m1/m4/m7/m10/m11/
m12/m13 members equal the accepted canonical container, and the local fragment
size is ~46.7 MB vs ~87.7 MB for the canonical fragments (m12/m13 are derived at
assembly instead of stored; local m11 entries carry `local_run`+`tail` = 16 B vs
8 B canonical m11, +4.83 MB on 100 MB). The all-tail candidate bound is
`8 * 38,647,521 = 309,180,168 B` (~309 MB) vs `603,868` legal samples at stride
64 (ratio 64).

### 6.3 Lean invariant

`lean/PfpGridAlgebra.lean` adds (core Lean, no Mathlib/sorry/new axioms):
`allLocalTails`, `localSamples_le_localTails` (the legal sample count for any
phase is at most all local runs) and `phase_cover` (every local run index is
selected by some phase `b<S`), alongside the existing `localSamples_mod`,
`sampled_end`, `ownership_partition` and `continued_demo`.
`localSamples_le_localTails` depends on `[propext]`; `phase_cover` on
`[propext, Classical.choice, Quot.sound]`.

## 7. 100 MB exact lab run and files

Identity: lab binary SHA-256 `338062dfd539693bb4f42532f446159e52a9b0b14fb15ed778d29098924a9dd1`
(`tests/lab-identity.log`); changed source hashes in `source.sha256`
(`xsa/runtime/pfp/range_fragment.cpp 7263bac1...`, `lean/PfpGridAlgebra.lean
3a6e3771...`). Build uses the existing four private prototype flags only; no
new gate/flag. Evidence: `tests/selftest-{full.stderr,summary.log}`,
`tests/integrate-100m-k2-{fresh,open}.{stderr,summary.log,time.log}`,
`tests/lean-build.log`, `tests/lean-axioms.log`, `tests/host-load.log`.

## 8. Remaining wiring (explicit, not hidden)

1. This lane implements and validates the **fragment contract** only; the
   production default `xsa build` route remains the W47 two-pass stack. The
   single-order carry-independent scheduler (job-level phase pipeline or the
   descriptor-tile tail reconstruction) is not wired into `wires-native` /
   `run-native`; no new gate/flag/alternate builder was added per policy.
2. Chi's child currently still receives the composed carry for its ordinary
   witness stream; the W1 capsule/resolver may be promoted to a cold ordinary
   stream + assembled deferred correction in the follow-up scheduler work.
3. `m11` phase availability needs the job-level grid prefix (or an approved
   alternative above); the resolver refuses by name when it is absent.
4. Exact/rank-window jobs are outside this schema's local-block assumption and
   remain on the existing fallback; the prototype does not relax that.

## 9. Files

* `xsa/runtime/pfp/range_fragment.cpp` — `namespace carry_free` local schema +
  resolver + canonical m1 decode; `carry_free_selftest`; `emit_range_pair` and
  the lab `integrate` non-full local-Wires hook; no product-route changes.
* `lean/PfpGridAlgebra.lean` — `localSamples_le_localTails`, `phase_cover`.
* Receipt: `README.md`, `source.sha256`, `tests/` (selftest log, 100 MB lab
  logs, Lean build/axioms).
