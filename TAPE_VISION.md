# TAPE_VISION.md — the machine we are pursuing (the operator's design, consolidated)

Adopted 2026-11-20. This is the **target algorithm for `xsa build`**, not a description of everything that currently runs. [Amendments 6 and 7b](TAPE_BINS.md#amendment-6--the-sort-sorts-the-parse-the-radix-system-completed-2026-11-19) record the operator's distinction: **the parse is the tape**. One public builder; the workspace and thread settings change the schedule, not what gets sorted.

**Status, 2026-11-25: this is no longer aspirational.** The shipped `xsa build` implements items 1-4 as one command, and qualification milestones 1-3 are receipts, not targets — dial-invariance is pinned, and the 100 GB head's container is built and certified (`gates/receipts/pfp-scale/100g-product.md`, `100g-certification.md`). The one remaining milestone is 4: the Pile at 1.31 TB. The prototype caveat in the evidence table applies to historical receipts, not to the installed path.

1. **Parse and name.** One sequential parse of the immutable corpus. Keep dictionary phrases by reference. Deduplicate, assign IDs in lexical order, and count occurrences in bounded pieces. The new tape `P` is those integer IDs **in original text order**. Storing an ID tape is intended; storing another copy of the raw text is not.
2. **Sort suffixes of `P`.** These are suffixes starting at phrase boundaries, not one sort record per byte of the corpus. When another level is warranted, its input is this ID tape; sort at the smaller level and induce back down.
3. **Expand by prefix-free representative.** Under the PFP convention, each byte suffix has a representative ending at the next trigger including the overlap (handle END explicitly). Distinct eligible representatives are prefix-free, so their dictionary order is their final group order. Within an equal group, use the already-sorted *next* parse suffixes. Establish or reuse representative order **as dictionary work**, not by comparing text suffixes for every occurrence. This is the [PFP ordering guarantee](https://doi.org/10.4230/LIPIcs.WABI.2018.2); a changed trigger or forced boundary needs its own justification, not just the name “PFP”.
4. **Stream in final order.** Use exact counts, not samples, to size bounded key ranges. They concatenate in order; no global suffix merge. Carry adjacent byte LCP across seams and stream `(original byte position, byte LCP, predecessor)` including virtual END to the boundary-aware v10 writer. Use the authoritative document map. No full byte SA/LCP spool.

## How to tell whether code implements this design

A matching index checks **the result**, not **the algorithm**. In qualification, identify the actual sort calls and their input units: dictionary keys/representatives, parse positions at each level, or raw text positions. Account separately for dictionary-offset visits and final emitted rows. Change the workspace on the same small input to force more output ranges: more ranges must **not** trigger another full corpus or full dictionary-offset walk per range. Check the emitted order, ties, seam LCPs and END against a small independent oracle. These are development checks, not extra passes inside an ordinary build.

### Evidence at 2026-11-25 — not a menu of engines

| Existing work | What it establishes | What it does not establish |
|---|---|---|
| [Raw tape rehearsal](RESULTS_REHEARSAL_100GB.md) | `scatter_sort` and the old finish produced a 100 GB v10 result. | Its sort input was raw suffix positions, not `P`. It is a baseline. |
| [Recursive parse prototype](RESULTS_TAPE_READER.md#10-gb-recursive-rust-full-reference-identity) | Integer levels and induction produced the reference 10 GB **v8** product. | Not an installed v10 path or an all-phase workspace proof. |
| [Overlapping PFP fixture](OVERLAP_PFP_PROBE.md) | Dictionary representative order + parse continuation rank reproduced byte SA/LCP on fixtures. | Not evidence that the dictionary work fits at scale. |
| [Historical rolling `build-stream` receipts](gates/receipts/build-stream/) | Ranked a parse and fed a direct v10 writer; complete through 10 GB. | Its emitter revisited the full offset set per posting batch. Those runs do not measure the replacement producer. |
| [Current `xsa build --pfp` path](docs/build-pfp.md) | One byte trigger scan → lexical tape + refs/census → recursive integer ranks (deepest tape sort, upward dictionary lift) → disjoint byte dictionary ranges → v10. | The deepest kernel and upper navigation must fit the sort grant. Rank-view memory, cell fit and posting space remain explicit limits; recursion does not solve byte-level fit. |

No receipt above establishes the entire target. The [reviewed component inventory](docs/pfp-component-inventory.md) identifies the actual parse, sort, expansion and writer call sites and where the interfaces disagree. Preserve these implementations and results; reuse a component on the strength of its own contract, not its name.

## The recursion — the parse of the parse

The parse is a text (of IDs, in byte order). Repeated BLOCKS in the corpus
are repeated ID-sequences in the parse; to find them, PARSE THE PARSE —
the same streaming trigger over ID k-mers. A block that occurs M times
becomes one level-2 entry with M integer occurrences. Condensation
compounds per level; each level divides by the phrase length, so the
onion shrinks fast (77B rows -> a few GB -> a few hundred MB).

THE CENSUS DECIDES THE LEVEL, once per corpus, by measurement — the
level-2 streaming parse over level 1 costs minutes and IS its own
feasibility study: its dictionary size and phrase lengths are the yield.
If the blocks are there, the SA is built at that level and the induction
expands back down (level N -> level 1 -> corpus). The blade never decides
anything; we choose the level of the onion with a census.

## The laws (all inherited, all non-negotiable)

- ONE MODE. Every phase's resident set = the workspace dial + O(1)
  buffers, at every scale. No phase holds a corpus- or
  dictionary-proportional structure in RAM — the parse seeds, the sorts
  consume. Proof: the same container, byte-identical, at dial 512 MB /
  2 GB / roomy, with per-phase peak RSS asserted <= dial in every
  receipt.
- NO STORED BYTES. The corpus is the only copy of the text. Every file
  the machine writes is positions, IDs, and references (8-16 B each).
  No expansion: peak disc ~3.5 TB at the pile, phase inputs deleted as
  outputs complete, the statvfs governor refuses with numbers.
- NO-CROSS FOR DOCUMENT CONTEXT. The existing v10 suffix order is over
  one finite raw stream with one virtual END. XSEP supplies the document
  starts and clamps document context; it does not insert parse anchors or
  terminators into that stream.
- THE TRIGGER. Use a fixed set of complete windows (byte level: the
  existing modulo-31 hash on 8 bytes). Accept *every* occurrence,
  including overlapping hits. I/O sizes never force logical cuts. The
  [one-sided nonoverlapping prototype's natural triggers cannot be used
  here](docs/pfp-component-inventory.md); its whole-phrase argument did
  not establish prefix-freeness for interior representatives.
- NO DECISIONS IN THE BLADE. Uniform strokes; level selection is a
  one-time corpus-level census measurement, never a per-row branch.
- NO SIGNALS. Files and exit codes. Refusals die with numbers.
- THE PROOF STRUCTURE. The brute oracle at fixture scale; byte-identity
  against the trusted machine at 3 GB; the invariance SHAs (band-size
  and dial-invariant outputs); SS_DONE or VOID; denominators on every
  number.

## Qualification milestones — 1-3 done with receipts; 4 remains (a target, not a launch instruction)

1. THE 3 GB PROOF under the one-mode law: streaming parse seeds, census
   bins, parse-space sorts, concat emit — fast (minutes per phase),
   efficient (rchar ~5.7x), controlled (RSS = dial, asserted), and
   byte-identical across three dial settings.
2. THE LEVEL-2 CENSUS at 3 GB: parse the parse, measure the yield
   (dictionary size, phrase lengths), decide the level ONCE by number.
3. THE 100 GB HEAD: the same machine, 10x scale, the disc-resident paths
   carrying real weight. Not a rehearsal for a special mode — the same
   mode, watched.
4. THE PILE: 1.31 TB, the same machine with a bigger input. Days.
   Launch on G3's measured projection.

### Amendment 8 (2026-12-04, operator-approved): the type table is not the text

NO STORED BYTES keeps its anti-spool intent — the corpus is never written back
out in bulk, in order, with positions. What it never meant to forbid, and what
is now explicitly PERMITTED, is the parse's own alphabet materialized once per
level: a dictionary-content ("vocab") file, one entry per DISTINCT phrase,
IDs in lexical order, journaled by sha and scratch-scoped.

Operator's rationale: "it's just like storing tokens." The tape is a token
stream; phrases.ref is the occurrence table; the vocab is the type table.
CORRECTED 2026-12-05 (an investigation caught wrong arithmetic in this
paragraph): the 100 GB parse has 2,062,573,925 distinct types against
3,181,334,488 occurrences - 1.54 occurrences per type. Level-1 phrases BARELY
dedup on this corpus; the type table is ~1x the corpus with offsets, not 0.5%,
and the vocab's win is ACCESS LOCALITY (rank order ~ lexical ID order ->
near-sequential reads), never size. The 100 MB/1 GB anchors measured the same
profile (1.18-1.25 occurrences/type; vocab 1.34-1.39x raw) - the vocab lane
reported that honestly; the "86 M types, 200x reuse" here was extrapolation
from a misread journal field (dictionary= is v.stats.groups, the TYPE COUNT,
not bytes). The level-1 dictionary is near-unique on the Pile; the corpus's
repetition lives at the recursive level (repeated ID-blocks), consistent with
"recursion compresses the tape, not the work" and with the census's w=174
deep keys. The vocab's 100 GB byte count lands in the running rehearsal's
journal (PFP_VOCAB_GATHER). A type table is still the same object every
tokenized-corpus pipeline stores: no order, no positions, no occurrence
structure - but its size follows Heaps-style type growth, and on this corpus
that is nearly linear.

Consequence (the emit obeys "the parse is the tape" fully): a row's context
byte resolves as a dictionary descent vocab[phrase_id(z)][off-1] (or the
previous type's last byte at off=0), at whatever recursion depth the census
chose. No stage reads the corpus text randomly, at any level, ever; the text
is touched only by the parse sweeps and one position-ordered vocab
materialization pass. The falsifier is the committed predecessor oracle
(xsa/tests/pfp_rows_predecessor.py): for every emitted row, the descent's
byte must equal text[p-1].
