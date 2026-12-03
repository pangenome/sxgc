<!-- Markdown slide deck: each horizontal rule starts a new slide. -->

# XSA · χ marks the fork

**A sequence compressor: raw bytes or an AGC genome archive in, one self-contained suffixient-array (χ) index out, in one command.**

`bytes` → `phrase names` → `ordered suffix rows` → `searchable index`

Ask how often a string occurs, where it matches, or which bytes followed a context in the corpus.

> On the first 100 GB of the Pile text collection, XSA built a 69.1 GB index in 8 h 59 m **with the parse reused**. Starting from raw bytes adds about 68 min.

Sources: `README.md` · `gates/receipts/pfp-scale/100g-product.md`

---

## The idea · Keep witnesses to the forks

Most continuations in repetitive text are forced once enough left context is known. In `cabin cabal`, the context `ca` forces `b`; after `cab`, either `i` or `a` occurs. A **witness** is a text position where a particular extension ends. One position can witness several contexts ending there.

**χ** is the size of the smallest set of positions covering every observed extension of a branching context (including end-of-text cases). It counts witnesses, **not** ambiguous bytes or compressed bytes.

| Collection | Length | Witness density χ/n |
|---|---:|---:|
| yeast235 · yeast strains | 3.34 billion bases | 2.6% |
| Pile · mixed text | 100 GB | 24.2% |
| HPRC v2 · 466 human haplotypes | 1.44 trillion bases | 0.16% |

Pile: 24,185,339,204 witnesses / 100,000,000,001 suffix rows. The genomic figures measure structure; they are not timings for the current builder.

Sources: `README.md` at `1c8279ed` (genome measurements; Cenzato–Depuydt–Gagie–Kim–Manzini–Olivares–Prezza, 2024) · `gates/receipts/pfp-scale/100g-product.md`

---

## One builder · Two ways to supply the bytes

**Raw text.** Supply a byte stream and its document map. `map/seps.bin` is an XSEP file: it lists document beginnings as offsets in the stream.

```sh
xsa build --pfp corpus.bin --docs-map map/ -o index.sxi2
```

**Genome archive.** AGC stores assembled genome sequences compactly. A native Rust adapter decodes the archive to bytes, writes the map and contig names, then enters the same builder. No interpreter is in the build path. On yeast235 the adapter decoded in 39.7 s; its corpus and map matched manual conversion byte for byte.

```sh
xsa build --agc yeast235.agc -o index.sxi2
```

> Document starts limit context at query time. They do not inject separator bytes into the sort: the text has one virtual end marker, END.

Sources: `README.md` · `TAPE_VISION.md` · `gates/receipts/pfp-scale/yeast235-agc.md`

---

## Why suffix order makes a useful index

A **suffix** is the text from a position to its end. Sort the suffixes like words in a dictionary: all matches to a pattern now form one contiguous range.

**Example: `banana`**, with `$` standing for END. Read the rows from left to right; the first text position takes END as its predecessor:

```text
suffix in order   $   a$   ana$   anana$   banana$   na$   nana$
preceding byte    a   n    n      b        $         a     a
```

`ana$` and `anana$` are neighbours: together they answer the count for `ana`. The preceding-byte row is the **Burrows–Wheeler transform (BWT)**. Equal neighbours such as `nn` or `aa` form a **run**; store its symbol and length instead of repeating the symbol.

> XSA needs this order, but not a stored list of all byte positions. It derives the order from a much shorter sequence of phrase names.

Sources: `TAPE_VISION.md` · `README.md` (worked illustration)

---

## Inside the file · SXI2 v10

A **member** is a named section of the container. Together these sections connect search ranges to corpus coordinates and documents.

| Member | What the reader gets |
|---|---|
| **m1** + **m12 / m13** | BWT runs in blocks; a block directory and per-symbol counts let the reader seek and count without unpacking the whole stream. |
| **m11** | A text position sampled at every 64th run tail: an anchor for locating a matching row. |
| **m5** | The χ witness positions: endpoints covering the observed forks. |
| **m15** | Document starts: translate corpus offsets to documents and clamp context at their boundaries. |
| **m20** | A context trie, a prefix tree of observed contexts with counts and document summaries; follow a branch to inspect a continuation. |

`xsa query index.sxi2 "the "` counts directly from the index. Content operations such as `xsa read` can also take the original corpus to return text.

Sources: `README.md` · `docs/sa_sample_density.md` · `gates/receipts/pfp-scale/100g-product.md`

---

## Parse · Replace occurrences with phrase names

Slide an **8-symbol window** through the bytes. A fixed hash marks phrase starts; accept even overlapping triggers. Each phrase extends through the next trigger window.

Count occurrences exactly. Give each distinct phrase a consecutive ID in **lexical order**; write the IDs in **text order**. This is the *parse tape*. Despite the overlap, each byte position has one owner.

> **100 GB Pile:** 3.18 billion occurrences; 85.0 billion owned offsets (dictionary positions to expand). **68 min**, `count_passes=1`, one counted text access per 4 KiB page, zero spills. The old gather reread the text 223×.

**What repetition changes:** yeast and Pile both have ~0.032 occurrences/byte. Short, reused yeast phrases account for 2.5 owned offsets per occurrence versus 26.7 on Pile: **0.079 vs 0.85 offsets/byte**. Ties cost more per offset on yeast, but ~11× fewer offsets still reduce wall time per GB.

Sources: `TAPE_VISION.md` · `gates/receipts/pfp-scale/yeast235-agc.md` · `gates/receipts/pfp-scale/100g-parse.json` (extents) · `gates/receipts/pfp-scale/100g-product.md` (later, one-pass timing)

---

## Census & recursion · Parse the parse

Repeated passages in the bytes become repeated **sequences of IDs**. Measure the dictionary and phrase lengths at this level; when another level pays, run the same kind of trigger over the IDs, not over the bytes again.

At the smallest level, sort **suffixes of the ID tape**. A suffix's **rank** is its position in that sorted order. These ranks describe what comes after a phrase, without comparing its remaining text occurrence by occurrence.

> **100 GB, earlier measured arm:** integer parse stages P1 / P2 took 66.335 s / 2.091 s; P2 rank took 1.761 s. These are component times, not a new total for the completed build.

Invariant: if the leaf ranks are correct, lifting a level preserves suffix order. Lean's `ranks_correct` applies this reasoning all the way back up the ladder.

Sources: `TAPE_VISION.md` · `gates/receipts/pfp-scale/100g-parse.json` · `lean/PfpLevels.lean` · `lean/PfpLift.lean`

---

## Lift · Turn upper ranks into lower ranks

For each owned position, take its **representative**: the rest of its phrase through the overlap. Distinct eligible representatives are prefix-free (neither is a proper prefix of another), so their dictionary order settles the comparison.

**Same representative?** The shared beginning cancels. Use the rank of the *next* phrase suffix. This yields an inverse ordering: for each lower tape position, its suffix rank. `lift_is_lower_order` proves the step under the parse invariant.

On skewed data a frequent key once occupied a whole batch and left one worker busy. Give a heavy range more **lanes** (workers) and merge their ordered slices; do not change the key.

> **100 GB:** the product receipt reports 32/32 lanes and **about 55 min** for lift, inferred by subtraction. The direct lift timer is missing on that run.

Sources: `lean/PfpLift.lean` · `TAPE_VISION.md` · `gates/receipts/pfp-scale/100g-product.md`

---

## Radix routing · Cut by count, not by alphabet width

A **radix digit** is the next symbol of a representative. Count dictionary offsets by leading digits; pack adjacent buckets into ranges near a target count, **not** equal widths or necessarily identical counts. Refine only an oversized bucket.

Encode a byte or END as one of **257 symbols in 9 bits**; END sorts first. Read deeper while needed, opening another machine word when the first one fills. Identical complete keys stay together.

> **100 GB:** depth **174**; **2,058** ranges. Largest bucket **80,667,855**, below target **80,789,656**; no unsplittable buckets remained. Radix census: **2,109 s**, 315.5 GB reported memory.

Invariant: every key in an earlier range precedes every key in a later one. Concatenating internally ordered ranges **is** global order; there is no final merge.

Sources: `gates/receipts/pfp-scale/radix-multiword.md` · `gates/receipts/pfp-scale/100g-product.md` · `lean/PfpRangeDecomp.lean`

---

## Ordering · A shared prefix is not a tie

Inside each range, workers sort **dictionary offsets**, not a record per raw byte suffix. Refine keys with a common prefix by comparing the rest of the finite representative. Only **exact equality** permits the successor-rank tie-break.

Why insist on equality? In the Lean counterexample, two windows share the routing prefix but one representative ends earlier. Asking the successor rank too soon can put the longer one first. A prefix test is a filter, not a comparator.

Expand each group in continuation order. Each output row carries a corpus position, the length of its common prefix with the previous suffix, and its preceding byte. Carry the previous row across range boundaries.

> **100 GB:** 32 lanes available; **6 waves, 1.18 billion units** in the refinement pass, not the entire sort. No separate refinement wall time in the product receipt.

Sources: `TAPE_VISION.md` · `lean/PfpWindowOrder.lean` · `gates/receipts/pfp-scale/100g-product.md`

---

## Emission · One scanner, several encoders

A **sequential scanner** owns the ordered history: it closes BWT runs, decides witness endpoints and advances sampling state. Workers behind it encode complete **1,024-run m1 blocks**; their outputs return in block order.

Why not start a new scanner at each block? In a measured scan a witness remained pending for **445,036 rows**. For `abcbaab` and `abcbbaa`, even the rows to the right of the cut agree, yet the second m5 includes an endpoint the first lacks. The missing fact is on the **left**.

> **10 GB:** `--consumers 4` versus one encoder gave **2.55×** faster wall time, identical bytes, essentially flat peak memory. **100 GB:** emission took **~7.4 h** at **3.75 million rows/s**. This is where most of the build time goes.

Sources: `gates/receipts/pfp-scale/consumers-10g.md` · `gates/receipts/pfp-scale/100g-product.md` · `xsa/tests/stream_finish_threshold.py` · Git qualification receipt `eb8a9799` (pending lifetime)

---

## Finish · Publish only a complete file

Assemble the run blocks, directories, anchors, witnesses, document map and trie. Publication is **fail-closed**: failed order or format checks stop the build instead of passing a partial index to the reader.

The journal names the work: `PFP_PARSE` / `PFP_GATHER` record naming and text visits; `PFP_RADIX` records range sizes; `PFP_ORDER_WAVE` records worker batches; `PFP_EMIT_*` records emission progress.

> **100 GB:** 66 emission checkpoints; **100,000,000,001 rows**, including END. `xsa stats` reports **31,381,597,694 runs**, complete χ and **16,119,767 documents**. Published: **69,146,841,904 bytes**. No separate assembly time reported.

Sources: `README.md` · `gates/receipts/pfp-scale/100g-product.md` · `gates/receipts/pfp-scale/io-amp-100m-j8-m1G/build.log`

---

## Build ladder · Small Pile slices

**Wall** is elapsed time; **RSS** is peak resident memory, not the workspace grant (`-m`). Compare times only when their start and finish points match.

| Input / configuration | Elapsed | Peak RSS | Product |
|---|---:|---:|---:|
| 100 MB · single encoder comparison | 41.35 s **emit only** | — | 91.6 MB |
| 100 MB · later adaptive radix, `-m 256M` | 69.32 s **whole build** | 393,780 KiB | same bytes |
| 1 GB · one shard, `-m 48G` | 501.67 s **whole build** | 45.4 GB as reported | 846.9 MB |

The 256M and 2G grants produced the same file. **256M is not an RSS cap.** The 1 GB shard (resumable work unit) comparison is distinct from a later radix check: 694.36 s with one encoder, 401.73 s with four.

Sources: 100 MB emission: `docs/pfp-emission-speedups.md`; grants: `gates/receipts/pfp-scale/radix-multiword.md`; 1 GB: `gates/receipts/bands/1g-k1-vs-k2.md`; sizes: `gates/receipts/pfp-scale/io-amp-100m-j8-m1G/build.log` and `gates/receipts/pfp-scale/io-amp-1g-j8-m48G/build.log`

---

## Build ladder · Genomes and larger text

| Corpus / configuration | Elapsed | Peak RSS | Product |
|---|---:|---:|---:|
| yeast235 · 89 MB AGC → 3.34 GB of bases | **1,435 s** build path¹ | 17,140,580 KiB | 208 MB |
| 10 GB Pile · one → four encoders, `-m 120G` | 6,605.05 → **2,592.60 s** | ~107 GiB both² | 7.78 GB |
| 100 GB Pile · four encoders, `-m 380G` | **8 h 59 m** parse reused | ~368 GB | 69.1 GB |

¹ The 1,435 s is the 16-core build-path timing; the end-to-end `--agc` route was later verified byte-identical (1,232 s at 8 cores, same container). The native adapter matched the intermediate files; its bounded full build timed out in emission. The index is **16× smaller than the bases**, not the archive: 430 s/GB versus 635 s/GB for the contemporary Pile baseline.

² Raw RSS counters: 112,212,360 / 112,206,008 KiB. The completed 100 GB run used 32 pinned cores, a 400 G system limit and 100.4 GB scratch. **Cold PROJECTION: ~10.1 h** adding the measured parse; this supersedes the earlier 10 GB extrapolation.

Sources: yeast: `gates/receipts/pfp-scale/yeast235-agc.md`; 10 GB: `gates/receipts/pfp-scale/consumers-10g.md`; 100 GB: `gates/receipts/pfp-scale/100g-product.md`

---

## Correctness · Three different kinds of evidence

**Mathematical order.** Lean, a proof checker, verifies the ordering spine: range concatenation, equality refinement, level collapse, runs at a boundary and virtual END. It also proves that document summaries merge associatively with an empty identity (the `DocAcc` monoid). No `sorry` placeholders or new axioms in this chain.

**Executable checks.** Compare adjacent suffixes with the raw bytes. That invariant caught a comparator treating whole integer phrase IDs as bytes in memory: it would reverse an unequal pair. The build stopped rather than publish.

**Product identity.** SHA-256 prefixes identify the expected file bytes; matching a pin does not by itself certify the algorithm or the content queries.

| 100 MB | 1 GB | 10 GB | 100 GB |
|---|---|---|---|
| `ee8d83b1` | `5aa10bac` | `5f133df3` | `312958d1` |

Sources: `README.md` · `gates/receipts/pfp-scale/100g-product.md` · `lean/PfpAssembly.lean` · `lean/PfpRunConcat.lean` · `lean/PfpLevels.lean` · `lean/PfpEnd.lean` · `lean/PfpDocAcc.lean`

---

## Engineering laws · What changed the outcome

- **Measure the stall before adding workers.** Sending the same rows to a discard sink took 62.25 s versus 333.44 s with consumers. The 5.36× gap pointed downstream, not at the sorter.
- **Count visits as well as seconds.** The gather instrument exposed 223× text rereading. Grouping accesses by page changed the algorithm, not just its clock rate.
- **Split the unit that no longer fits.** A fixed leading key left a hot bucket indivisible. Read the next digit; a full machine word is not a reason to stop.
- **Use one workspace dial, and measure actual memory.** Discover the grant from the machine or override `-m`; adapt ranges to it. Report RSS separately.
- **Parallelise work with known inputs.** Encode a closed block on any worker. Keep decisions that depend on the stream prefix with its scanner.

Sources: `docs/pfp-emission-speedups.md` · `gates/receipts/pfp-scale/100g-product.md` · `gates/receipts/pfp-scale/radix-multiword.md` · `README.md`

---

## Next · Certify the product before scaling it

**Check content, not just structure.** Use independently known corpus positions, bytes and document boundaries to certify the 100 GB container's answers. A successful `stats` read is not that certificate.

**Test the next encoder counts.** Compare 8 and 16 workers against four on the same input, with the same product hash, clock boundary and peak-memory measurement. These are experiments, not claimed speedups.

**Extend the inputs, not the builder.** FASTA (named sequences) and FASTQ (reads plus quality strings) are candidate adapters to the byte stream and document map.

> The original target is the **1.31 TB Pile**. The measured reference is **~9 h per 100 GB with the parse reused**, not a full-Pile benchmark or a guarantee of memory fit.

Sources: `TAPE_VISION.md` · `README.md` · `gates/receipts/pfp-scale/consumers-10g.md` · `gates/receipts/pfp-scale/100g-product.md` (next steps are proposals)
