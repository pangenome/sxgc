# Machine-law violations, ranked — the audit index (2026-12-10)

Five read-only audits (A naming, B page caches, C lift+rows, D container
builder, E reader) against `MACHINE_LAW.md`. Receipts:
`audit-A-naming.md`, `audit-B-pages.md`, `audit-C-lift-rows.md`,
`audit-D-finish.md`, `audit-E-reader.md`.

**Ranked by projected Pile-scale cost. Sizes are logical accesses, not
measured faults; the verdict column says whether the access order is
the structure's storage order.**

| # | site | structure | Pile exposure | verdict | replacement |
|---|---|---|---|---|---|
| 1 | finish, m20 | `Docs::at(p)` + `Prefix::Types::at(p)` per real row — document and prefix lookups | **1.308 trillion of each** (not faults) | violates | [opt-in single-pipe text buckets](m20-lookups.md): scan by position, replay by rank; price 15 B/row extra live scratch |
| 2 | finish, m5 | χ witness bitmap, one random RMW per row | **316 B updates across 39.91 M bitmap pages** | violates | **range buckets — implemented, byte-identical (branch `chi-wip`)** |
| 3 | parse, vocab | 27.02 B lexical-slot writes across 324.5 M pages; 41.68 B `phrases.ref` lookups across 158.3 M pages; 27.02 B `at[]` probes (216 GB) | vocab 1.33–1.55 TB | violates | bucket by destination range; or scan RAW once writing to bucketed lexical slots |
| 4 | lift | rank induction `inverse_P[occ_start+offset] = ++rank` | **41.61 B placements into 81.27 M inverse pages** | violates | [opt-in packed destination buckets, 100 MB byte gate](lift-destination-buckets.md); default unchanged |
| 5 | parse, naming | text-ordered gather patches a 1.667 TB lexical record extent; `tape[x.ordinal]` scatters | 333 GB tape + 1.667 TB extent | violates | gather in lexical order, or bucket ordinals by destination range |
| 6 | rows, postings | resident EF postings; fallback spills | crossover **133–174 GB** at a 380 GiB grant | borderline | make the spill the default shape above the crossover, decode forward per stream |
| 7 | parse, tails | resident tails vs `ambiguous.tails` spill, later read in lexical tie order | ~760 GB | borderline | keep resident when it fits; bucket the tie sort otherwise |
| 8 | reader | m1 block decode per run, m11 anchor cell per sample, m15 bisect per position | 31.38 B runs in 30.65 M blocks | borderline | batch probes by block; anchor columns sized to the working set |
| 9 | finish, m15 | shard resumability rebuilds the whole docstarts member per context child | per-shard | violates (only in shard mode) | in-process scanners encode once (already true for `--scanners`) |
| 10 | finish, m1/m11/m12/m13, docstarts | BWT runs, anchors sampled at run close, samples, docstarts | sequential | **CONCAT — cheap at any scale** | none needed |

## Corrections this audit forced

1. **My claim that the 23.8 M pages of `PFP_VOCAB_GATHER` were random
   faults was wrong** (audit A). They are forward RAW page fills. The
   permuted work in that stage is the `phrases.ref` lookups, the `at[]`
   probes and the lexical-slot writes. `MACHINE_LAW.md` corrected.
2. **The reader's run count was understated by 1000×** (audit E): the
   100 GB pin has **31.38 B runs in 30.65 M blocks**, not 31 M runs.
3. **The shared lower tape fixed input reads only** (audit C): the lift's
   destination order is still scattered — 41.61 B placements.
4. **The vocab gather already reads RAW in text order** (audit A), so
   half of that stage is already sequential; the fix is on the
   *destination* side, not the source side.

## What this means for the next iterations

Every one of items 1–5 is the same disease with a different structure,
and each has a sequential replacement that is byte-identical by
construction (a set or a mapping written in its own storage order).
Ordered by value at Pile scale: **m20 lookups (1.3 T), m5 witnesses
(316 B), vocab construction (27–41 B writes/lookups), lift placement
(41 B), naming gather.** Item 2 is already implemented and gated; the
rest are the work queue.
