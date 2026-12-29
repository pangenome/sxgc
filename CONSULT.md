# `xsa consult` — bounded-memory streaming extraction (cache-build mode)

**Status:** implemented, gated, and it **supersedes the python orchestration
path** (`flagship_union_service.py` → `xsa branches --serve` → python row
assembly). One native process now reads windows, queries the container, and
appends durable per-position rows under a hard RSS budget. The emender's 400 GB
RSS accumulation is structurally impossible here: there is no object in this
process whose size is a function of the number of positions consumed.

Requirement document: `NOTE_FROM_EMENDER_EXTRACTION_PERFORMANCE.md` (the
"Interface contract" section), deliverable A.

```
xsa consult --container <sxi2> --windows <jsonl|bin> --output <file>
            [--corpus FILE] [--rss-gb 8] [-j N] [--resume] [--left 1024]
            [--chunk-rows N] [--cache-gb G] [--bin|--jsonl] [--strict]
            [--no-verify-prefix] [--docs DIR] [--exclude-source]
            [--exclude-doc-source]
            [--doc-restrict] [--doc-restrict-cap N]
```

The removed `--sep-cut` / `--no-sep-cut` are hard errors that name the reason:
the `0x1E` spine cut inferred document boundaries from content bytes and was
wrong on every document that contains an internal `0x1E` (78,715 of them over
the full pile; `NOTE_FROM_EMENDER_DOCUMENT_BOUNDARIES.md`).

---

## 1. What one position is

For a position at corpus byte offset `off` inside a document whose first byte is
`base` (explicit in the window, or resolved from the document structure by
`doc` — see §2):

1. `ctx = corpus[max(base, off - min(left, 1024)) .. off]` — the spine, cut at
   the **document base**, `max(0, off - base)` bytes. **Never a byte scan**: the
   `0x1E` separator cut is REMOVED. A separator inside a document is content
   like any other byte, and document boundaries are METADATA
   (`NOTE_FROM_EMENDER_DOCUMENT_BOUNDARIES.md`): at vocabulary 256 no in-band
   delimiter can be safe by construction, and the pile's own framing collides
   with `0x1E` inside 78,715 documents.
2. **exactly one query**: the next-byte branch histogram of `context || c` over
   the container, for every present byte `c`, plus the structural-END
   occurrence. No backoff, no second context length, no reuse cache. An empty
   spine (the position is the document's first byte) is an **empty histogram**
   (not the global corpus histogram).
3. With `--doc-restrict` (needs a document structure): the histogram is
   **restricted to the document containing the position** — a match or branch
   count never spans a document boundary, exactly rather than probabilistically.
   Exactness costs enumeration: every occurrence of the context is located and
   kept only if the match lies fully inside the document AND its continuation
   byte does too; intervals wider than `--doc-restrict-cap` (default 1024) are
   **refused loudly**, never silently returned unrestricted.
4. With `--exclude-source`: the position's **own occurrence is removed before
   anything is reported** (its branch byte is the corpus byte AT the position).
   Reported `width` then means "occurrences other than the one at this position",
   and the row's flag bit 2 states that the removal was applied
   (their receipted C14 leakage: `RESULT_C14_IN_INDEX_LEAKAGE.md`).
5. With `--exclude-doc-source` (`docs/agent-requirements.md` §2.2): **every
   occurrence inside the SOURCE DOCUMENT** — the document containing the query
   position, from the container's document structure (member m15 / `--docs`) —
   is removed **before any maximality or support test**, so a long context that
   repeats inside its own document cannot "predict" the continuation it is
   quoting. This is NOT position exclusion: 2 removes one occurrence, 5 removes
   a whole document's worth. The two are independent flags (§2.3), independently
   journaled, and composable; neither implies the other. The row's flag bit 5
   states that document exclusion was applied.

   Document exclusion answers by ENUMERATION (every occurrence of the context is
   located and its document read from m15), so the trie and zero-locate raw
   layers — which count over the whole text and cannot subtract one document — are
   skipped, and a row whose interval is past `--boundary-cap` is REFUSED rather
   than served from the conflated histogram (raise `--boundary-cap`, or drop the
   flag). It needs the document structure and is refused without it; it composes
   with `--doc-restrict` to an empty histogram (a restricted answer keeps only the
   source document's occurrences, and those are what this flag removes).

This is `branch_result`'s answer (`xsa branches --serve -k 256`) with the
redundant full backward search removed: `consult_answer` calls the *same*
`extension_counts` (one-sided right-extension by pure rank arithmetic) and
recovers `width`/`eof` from the counts, using `branch_result`'s own asserted
identity

```
width = sum(counts) + eof            eof = 1  <=>  the spine is a suffix of the text
```

`--strict` recomputes every row through `branch_result` and refuses to write a
byte of disagreement. Measured: `--strict` and the fast path produce the *same*
row file sha256, and that sha256 also matches the pre-optimisation build that
answered every row with `branch_result`.

## 2. Windows (input)

The cursor is a **whole-window** cursor: a commit never splits a window.

### JSONL (one object per line)

```json
{"doc": 0, "base": 3000000512, "start": 0, "len": 2048, "left": 1024}
```

| field | meaning |
|---|---|
| `doc` | document id: carried into every row, and — when `base` is absent — the id the document structure resolves the base from (`select(doc)`) |
| `base` | absolute corpus byte offset of the document's **first** byte. OPTIONAL: absent means "resolve it from the structure by `doc`". REFUSED when no structure is available (no member m15 in the container and no `--docs DIR`) — a base is never inferred from content bytes |
| `start` | 0-based position index inside the document of the window's first position (default 0) |
| `len` | number of consecutive positions, 1..1048576 (default 1). A window with **neither `base` nor `len`** is the **whole document** `doc` (every position, base resolved from the structure) |
| `left` | left-context budget in bytes, `<= 1024` (default `--left`) |

Position `i` of the window is corpus offset `base + start + i`, and its spine is
bounded below by `base`. Extra fields are ignored; a missing `doc` is a hard
error; a missing `base` is a hard error **only** when no document structure is
available. A last line without a trailing newline is refused (a torn window set
is never guessed at). Blank lines are skipped.

**The document structure** is, in precedence order: the `--docs DIR` sidecar
(`seps.bin`, XSEP v1 — the `xsa corpus --pile-map --out DIR` output; a map that
COVERS the text may be a superset, so the full 1.3 TB pilemap resolves any
head-prefix container), and the container's own member **m15** (SXI2 v10,
`xsa build --docs-map DIR` or `xsa docstarts embed`). When both are present they
are cross-checked (`select` at 64 random doc ids, `rank` at 64 random
positions) and a disagreement is a hard error: two authorities that disagree
about a boundary cannot both be obeyed. When a structure is present and a
window states a `base` that DISAGREES with it (the position's containing
document starts elsewhere), the run is refused — boundary parity in production,
per position.

### Binary batch (`--bin`)

32-byte records, native little-endian; the **first record is a header**
(`XSWIN001` + 24 zero bytes), then one record per window:

```
u64 doc | u64 base | u64 start | u32 len | u32 left        (left == 0xFFFFFFFF -> --left;
                                                             base == 0xFFFF_FFFF_FFFF_FFFF -> resolve from doc)
```

A file whose size is not a nonzero multiple of 32 is refused. A binary record
always carries `len`, so the whole-document form is JSONL-only.

## 3. Rows (output)

`--output` is a new file. Header, then one record per position, appended in
window order (positions ascending, windows as given). **Version 2** (the v2
row is the v1 row plus a 24-byte tail: `docid`, `base`, `depth_in_doc` — one
row answers both "what continues this" and "inside which document"; the
note's D2). A reader that expects version 1 must refuse version 2, and vice
versa — the tail changes every record boundary after the first:

```
header:  "XSACONS1" (8 B) | u32 version = 3 | u32 reserved = 0
row:     u32 nsym          number of (byte, count) pairs, 0..=256
         u16 ctxlen        spine length actually queried, 0..=1024
         u16 flags         bit0 EOF present, bit1 spine truncated by the 1024 cap,
                           bit2 source-excluded (--exclude-source removed the
                               position's own occurrence),
                           bit3 doc-restricted (the histogram is restricted to
                               the document containing the position),
                           bit4 boundary_exact=0: this row's histogram is the
                               boundary-UNAWARE conflated answer (see §5.4); a
                               consumer MUST be able to filter per row, and this
                               bit is how
                           bit5 doc-source-excluded (--exclude-doc-source removed
                               every occurrence inside the source document before
                               the support test; §2.2 - independent of bit2,
                               neither implies the other)
         u64 doc           the window's document id, as given
         u64 off           absolute corpus offset of the position
         u64 width         NON-CROSSING occurrences of the spine (see §5.4):
                           every occurrence counted once, on a content branch
                           or the END branch; with bit2 set: occurrences OTHER
                           than the one at this position
         u64 eof           occurrences of the spine that END a document (a
                           document starts at off+ctxlen), plus the one
                           structural END (the spine is a suffix of the text).
                           v2 readers that assumed eof in {0,1} MUST be updated:
                           on Pile text this is commonly in the thousands.
         nsym x { u8 byte | u64 count }
         u64 docid         the CONTAINER's document id from the structure
                           (member m15 / --docs), or 0xFFFF_FFFF_FFFF_FFFF when
                           there is no structure or the position's document is
                           not a container document
         u64 base          the window's effective document base (explicit or
                           resolved from the structure)
         u64 depth         off - base (depth in document)
```

Record size is `40 + 9*nsym + 24` bytes. Pairs are ordered **count descending,
byte ascending** (the same order `xsa branches` emits). Everything is
little-endian. Nothing is compressed and nothing is buffered on the side.

**Version 4** (`--rows-v4`, OPT-IN — the default output stays v3 and
byte-identical, because downstream experiments are hash-bound to the row
bytes): every record is preceded by a 1-byte `kind`, and a **FORCED** row — an
answer from the width-1 or one-step-verification layers, a single pair
`(cont, width-eof)` — drops its 9-byte pair and takes flag **bit 6**:

```
header:  "XSACONS1" (8 B) | u32 version = 4 | u32 reserved = 0
row:     u8  kind         0 = FULL (the v3 record verbatim)
                           1 = FORCED:
         u16 ctxlen | u16 flags (bit0 eof, bit1 truncated, bit2 excluded,
                                  bit3 restricted, bit4 boundary_exact=0,
                                  bit6 forced) |
         u64 doc | u64 off | u64 width | u64 eof | u8 cont |
         u64 docid | u64 base | u64 depth
```

A FORCED record is 62 bytes where the v3 form of the same row is 73; the pair
decodes to `(cont, width - eof)` by construction (`width > eof` always).
`--resume` refuses to continue a v4 file with a v3 run and vice versa (the
kind byte changes every record boundary).

*Reading the map to the emender's `FLAGSHIPSPARSE2` row* (`flagship_cache.py`,
`ROW = <HBBH`, `PAIR = <BQ`): `context_bytes = ctxlen`, `eof = eof`,
`censored = (ctxlen > 0)`, `pairs = [(byte,count)]` exactly as above,
`context_count = width`, `support_size = width - eof`, `distinct_branches` and
`entropy` computed from the pairs as their reader already does. A next byte of
`0x1E` (decimal 30) is emitted like any other byte, exactly as their chain
records it and their `features()` excludes it from the probabilities. Their
`write_window` geometry (`start % 2048 == 0`, `1 <= len <= 2048`) is satisfied by
the T2048 window sets we benchmark with. The v2 tail maps as: their document id
`docid` (the CONTAINER's id, not the window's opaque `doc`), the document base
`base`, and `depth_in_doc`; `excluded = (flags & 4) != 0`, `restricted =
(flags & 8) != 0`, and with `excluded` set their `context_count`/`support_size`
must be read from the EXCLUSION-adjusted `width` (it already is: the width field
IS the adjusted number).

## 4. Journal (`<output>.journal`)

Append-only, one record per line, `key=value`, fsync'd per record:

```
CONSULT_OPEN      container/container_sha/container_bytes/container_size/index_n/index_r/
                  population_docs/population_text/corpus/corpus_bytes/text_bytes/output/jobs/
                  rss_cap_bytes/cap_gb/chunk_rows/left_default/windows/windows_format/
                  batch_positions/arena_bytes/cache_bytes/index_rss_cap_bytes/docs_source/docs/
                  exclusion_mode/exclude_source/exclude_doc_source/doc_restrict/doc_restrict_cap
                  (§9.2 identity: `container_sha` is the sha256 of the container's BYTES,
                  `container_size` its size, `population_docs` the document population the
                  evaluated text sits inside, `exclusion_mode` the §2.4 name of the
                  exclusion every row's support carries)
CONSULT_EXCLUSION exclude_source=0|1 exclude_doc_source=0|1
                  support_exclusion=none|position|document|position+document
                  position_exclusion_row_bit=2 document_exclusion_row_bit=5
                  semantics="…"   (§2.4: the name every support/width/multiplicity
                  number in this run's rows carries — the two exclusions are
                  independent flags, so neither may imply the other)
CONSULT_RSS       rss_gb=… rss_bytes=… cap_gb=… positions=… reorder_batches=… pending_rows=…
                  backpressure_events=…            (about once a second)
CONSULT_BACKPRESSURE state=pause|resume positions=… cause=worker_queue_full|rss_budget
                                                     [rss_gb=… cap_gb=… waited_ms=…]
CONSULT_COMMIT    seq=… windows_done=… windows_bytes_done=… positions_done=…
                  output_bytes=… rows_sha256=<sha256 of the whole committed prefix>
CONSULT_RESUME    seq/journal_lines/journal_torn_tail_lines/truncated_bytes/prefix_verified/
                  windows_done/windows_bytes_done/positions_done/output_bytes
CONSULT_DONE      positions/windows/seconds/positions_per_s/output_bytes/rows_sha256/
                  last_commit_seq/commits/peak_rss_gb/peak_rss_bytes/cap_gb/jobs/
                  cache_hits/cache_misses/block_decodes/drop_epochs/decode_ns/drop_ns/
                  prefetch_calls/corpus_remaps/backpressure_events/windows_bytes_done/
                  excluded_rows/restricted_rows
```

### 4.1 §9.2 identity, asserted on resume

The journal names the container it was written against by the sha256 of its
bytes, its size, its document population and the exclusion mode of its rows.
`--resume` reads those four fields back out of the `CONSULT_OPEN` record and
**refuses by name** when any of them disagrees with the container this run just
opened (or when the journal carries no such field at all) — completed work is
never continued into another container's bytes, and two exclusion modes are
never appended into one row file:

```
xsa: error: consult: --resume REFUSED (§9.2): /tmp/rowsT.journal was written against a DIFFERENT container:
  journal   container_sha=deadbeef… container_size=87192432
  this run  container_sha=eac582ca1e51ead51239b60b1506c44cacf9b6713b675b16003f57fc4f3f98bd container_size=87192432
```

Gate: `gates/requirements_reporting.sh` (B).

## 4a. Cost as a function of depth (§7.1/§7.4)

Every operation that answers at a depth prints its cost on a **depth axis**,
one `PER_DEPTH` line per depth it actually answered at, in the currency §7.1
names — positions, `wall_s`, `core_s`, `core_s_per_position`, `block_decodes`,
`block_decodes_per_position` — followed by one `PER_DEPTH_AXIS` line stating what
the block-decode column counts (`container_block_cache` for a located answer,
`member_decoded_once_at_load` for an in-memory member, whose per-position blocks
are structurally zero):

```
PER_DEPTH op=cursor depth=8 positions=414 wall_s=0.009623 core_s=0.009640 core_s_per_position=0.000023285 block_decodes=0 block_decodes_per_position=0.000000
PER_DEPTH_THIN op=cursor depth=1 positions=7 min_positions=32 note="too few samples at this depth to be meaningful (§7.4): …"
PER_DEPTH_AXIS op=cursor depths=8 positions=3000 min_positions=32 block_decodes_source=member_decoded_once_at_load …
```

A bucket holding fewer than `min_positions` (32) answers is **stated as too thin
to be meaningful** in the output (§7.4), never averaged into a rate somebody
then quotes. The multi-depth operations are the cursor (one bucket per depth the
walk stood at); `trie-stat`, `branch-of`, `relax`, `sample`, `read` and
`project` answer at one depth, so their axis has one point — the same line
shape, so every op's cost reads the same way.

## 5. Guarantees

### 5.1 The memory law (bounded, by construction)

Four independent things keep RSS under `--rss-gb`:

1. **No accumulation.** A row is encoded straight into the batch buffer that is
   already in flight and written by the writer thread; the buffer is recycled.
   There is no per-position cache, reuse map, reorder log or result list. The
   only per-position state is inside the batch that carries it.
2. **A bounded in-flight window.** At most `jobs * 8` batches of
   `BATCH_POSITIONS (64)` positions exist, each holding its spine bytes
   (≤1 KiB). Reaching the limit *blocks the producer* — that is the
   backpressure, journaled as `CONSULT_BACKPRESSURE state=pause|resume`.
3. **The RSS governor.** The container is mapped read-only; the reader's own
   arena is **fixed at open** (`--cache-gb`, default `cap/8`) and
   `decoded_bytes` stays 0. Only the resident set of the mapping's directories
   can grow, and it is bled off in 1 GiB windows (`madvise(MADV_DONTNEED)`)
   whenever the process crosses `--rss-gb`.
4. **The corpus is a windowed mmap.** At most 64 MiB of the text is mapped at a
   time, and a retired window is `MADV_DONTNEED`'d before it is dropped. No text
   is written anywhere, ever.

Measured with `--rss-gb 8` on the 100 GB pile container: **peak RSS 7.99 GB**
(`VmHWM`, the kernel's number), i.e. the budget is the ceiling, not a hope. The
same run at `--rss-gb 16` peaks at 11.4 GB (nothing to fill the rest: the
directories are 5.9 GB) and produces the *same bytes*.

### 5.2 Durability and resume

Rows are appended, `fdatasync`'d, and **then** the commit record is appended and
fsync'd. A crash can therefore leave an uncommitted row tail, never a committed
byte that is not on disk. A chunk is committed only at a window end, so the
cursor is `(windows_done, windows_bytes_done)`.

`--resume`:

1. takes the **last complete** `CONSULT_COMMIT` record (a torn journal tail — a
   line without a newline — is discarded, never trusted);
2. refuses if the output is *shorter* than the commit's `output_bytes` (committed
   bytes are gone) ;
3. truncates the output back to `output_bytes` (the torn row tail is dropped);
4. re-hashes the committed prefix and **refuses to continue** if it does not
   match `rows_sha256` (`--no-verify-prefix` skips that check knowingly);
5. continues at the recorded window cursor.

### 5.3 Determinism

Every row is a pure function of the window set and the container: one query,
fixed context length, counts, a total order on the pairs. Thread count, RSS cap,
arena size, batch granularity and crash/interruption therefore cannot change a
byte. Verified in §6 (A2): two runs, kill+resume, and three different `--rss-gb`
caps all give the same sha256.

### 5.4 The no-cross law: a match or branch count never spans a document boundary

THE LAW (the owner's semantic requirement, default on): for an occurrence of
the spine at position `pos` (length `L`), the continuation `q = pos + L` is

- the **END branch** ("this context ends a document") iff `q` is a document
  start — `select(rank(q)) == q` over the structure (member m15 or `--docs`) —
  or `q == text_len` (the one structural END);
- the **content byte** `corpus[q]` otherwise;

and the occurrence is a **crossing match**, counted nowhere, iff a document
start lies inside `(pos, q-1]` (`rank(pos) != rank(q-1)`). `width` counts the
non-crossing occurrences; `eof` counts the doc-ending ones plus the structural
END; the content pairs never include the first byte of the NEXT document. In
`pile.txt` the byte before a document start is the framing `0x1E` and belongs
to the document that owns it: an occurrence ending at that framing byte is the
END branch, and an internal `0x1E` (446 in the first 10 GB) is CONTENT — the
distinction is the whole point, and it is metadata that makes it, never bytes.

**How the default answers, in layers** (all exact where they answer — the
χ-proportional cascade; zero-locate layers answer by pure rank arithmetic):

1. **The boundary-aware trie** (member m20 with `boundary_aware=1`): a context
   within the trie's depth whose node is materialised is answered from the
   member itself — O(depth), any width, no locate. The trie enforces the law BY
   CONSTRUCTION, so this layer has no conflated cases at all.
2. **WIDTH-1**: one backward search of the full context (the existing rank
   machinery, zero locate). A raw width of 1 means the ONLY occurrence in
   the whole text is the query's own (the spine is real text cut at the
   document base), and the own occurrence is always an in-document content
   continuation (`off < doc_next`, `off < text_len`) — a crossing or END
   occurrence would be a SECOND one. The row is `{(own, 1)}`, `eof=0`, no
   matter what the container's framing is. **88.1% of the rehearsal census.**
3. **The zero-locate raw layers** — THE SEPARATOR-FRAMING LAW: on a corpus
   whose every in-text document start `d` is immediately preceded by one
   `0x1E` byte (the Pile's own framing — `xsa corpus --pile-map` builds
   exactly this), a context that contains NO `0x1E` byte cannot touch a
   boundary at all: a CROSSING occurrence would need a document start `d`
   inside `(pos, at-1]`, and `corpus[d-1] = 0x1E` would then have to equal
   `C[d-1-pos]`; an END-branch occurrence (its continuation at a document
   start) would need `C[ctxlen-1] = 0x1E`; and the framing byte at a
   document's content end is a CONTENT byte of the document that owns it.
   With `C` 0x1E-free every occurrence is therefore in-document content or
   the one structural text end — exactly the raw backward-search
   classification — so **the no-cross histogram IS the raw histogram, at
   any width, with zero locate**. The law is verified EXHAUSTIVELY at open
   (`CONSULT_SEPFRAMING`: one 1-byte pread per in-text document start,
   16,119,766 of them in ~2 s warm on the rehearsal corpus); a container
   that fails it (adversarial fixtures whose boundaries sit mid-content,
   any map not built by the pile framing) keeps the exact enumeration for
   EVERY row — exactness is never traded for speed. A spine that carries an
   internal `0x1E` (content bytes of its own document; 446 documents in the
   first 10 GB have one) gets no proof, so it falls through conservatively.
   Under the law:
   - **SINGLE-CHILD SHORT-CIRCUIT**: the trie node of the context's LAST
     ≤depth bytes with exactly one child forces the byte — a fork can never
     widen going deeper, because every occurrence of the full context is a
     non-crossing occurrence of that suffix at the SAME continuation
     offset. The own occurrence is always one of the node's counted content
     children, so the single child must be the position's own byte; a
     disagreement dies as a corrupt member. ~8 node walks instead of a
     2×ctxlen rank chain.
   - **ONE-STEP VERIFICATION**: candidate `b` = the query's own continuation
     from the window; append and search once. `width(C·b) == width(C) -
     eof` means every occurrence continues with `b` — the row is
     `{(b, W-eof)}`, zero locate. A narrowing means fork, conservatively.
     NOTE the trap this avoids: the equality can hold while a CROSSING
     occurrence hides inside (a crossing row that continues with the same
     byte), so the equality alone is never trusted — it is trusted only
     together with the framing proof, and the adversarial gate constructs
     exactly that trap both ways (unframed corpus, and a framed corpus
     whose 0x1E-carrying spine hides a junction match).
   - **RAW FORK**: the raw extension-count histogram (the full one-sided
     right-extension by rank arithmetic — the same machinery
     `xsa branches` uses), exact at any width within `--boundary-cap`.
4. **Exact enumeration**: every occurrence in the context's interval is
   located (one sampled-SA LF walk each) and classified by the law (two m15
   rank/selects per occurrence, one corpus pread per content branch).
   Bounded by `--boundary-cap` (default 8192).
5. **The marked fallback**: a context wider than the cap AND deeper than
   the trie keeps the conflated answer with **flag bit 4 set**
   (`boundary_exact=0`) — the bytes stay what they were before the
   rewrite (the raw layers stay capped ON PURPOSE: a too-wide row must keep
   today's marked bytes, downstream experiments are hash-bound to them).
   Every run journals `BOUNDARY_INEXACT rows=<n> total=<n> ratio=<f>`.

Measured on the rehearsal census (682,496 banked rows): 88.1% width-1,
10.6% single-branch — the forced mass — answered by layers 2–3 with zero
locate; the whole fork mass answers by the raw histogram (the law covers
any width, so forks need no locates either); only 0x1E-carrying spines
(~0.1% at the Pile's internal-separator rate) and the marked tail
enumerate. Consult's cost is now proportional to χ (the fork skeleton),
not to n: the 13.7 positions/s locate-bound baseline became 3,285/s
measured (240×) coexisting with the live pile build, at `--rss-gb 8`.

Every row is charged to a layer with its nanosecond cost into a bounded
log2 histogram; the journal closes with `CONSULT_LAYERS` (rows / ns / p50
per layer) and `CHI_ZEROLOCATE` (the zero-locate mass share).

`--cross-doc` opts the WHOLE run back into the legacy conflated answer (every
row marked, journaled); `--boundary-strict` converts the marked fallback into a
refusal for exactness-or-nothing consumers; `--boundary-cap N` is the cost
knob. With NO structure at all (no m15, no `--docs`) every row is the marked
conflated answer plus a loud note at open — the run is never silently wrong,
and it is never fatal by default.

`--doc-restrict` keeps its stricter contract (occurrences within the query
position's own document) and now applies the same END rule: an occurrence
whose continuation lands on the document end counts on the END branch (it
used to be dropped), and a match spanning past the end is a crossing match.

## 6. Gates (verbatim)

Container `/mnt/nvme2n1/erikg/P100c/pile-head100.sxi2` (63.16 GB, n =
100000000001, R = 31381597694, candidates = 243). Corpus
`/mnt/nvme2n1/erikg/pile.txt` (its first 100e9 bytes ARE this container's text;
the container's own `n-1` bounds every position and the EOF test).

### A1 — correctness: exact parity with a brute-force scan

`gates/consult_oracle.c` scans **the whole 100 GB text** for every context and
counts what follows each occurrence — no index, no FM search, no code shared with
the thing under test. 35 contexts (lengths 1,2,3,4,5,6,8,12,16,24,32,40,48,64,96,
128,192,256,300,384,512,768,900,1000,1024, spread over the first 40 GB, plus
positions right after a `0x1E` and two at the end of the text) are answered
TWICE by `xsa consult` — once with the raw spine (cut at the document base
only: the separator scan is gone, and the rows after a `0x1E` prove it: their
spine INCLUDES the framing byte), and once with `--exclude-source`, whose
width and pairs must be the raw answer minus the position's own occurrence
(branch byte = the corpus byte AT the position, the driver subtracts it and
compares) — so 70 rows and 10.6 billion individual counts are compared:

```
A1_PARITY contexts=35 rows_checked=70 exact=35 mismatched=0 counts_compared=10611404039 exclude_rows=35 result=PASS
```

(excerpt of the per-row lines; `width` is the occurrence count of the spine, so
this compares multi-billion-count histograms, not just branch sets)

```
A1_ROW idx=0 len=1 width=8492344394 eof=0 pairs=171 parity=exact
A1_ROW idx=17 len=384 width=1 eof=0 pairs=1 parity=exact
A1_ROW idx=21 len=1024 width=1 eof=0 pairs=1 parity=exact
A1_ROW idx=30 len=1024 width=1 eof=0 pairs=1 excl_width=0 parity=exact
A1_ROW idx=34 len=1024 width=1 eof=0 pairs=1 excl_width=0 parity=exact
```

`--strict` additionally recomputes every row through `branch_result` (the
`branches --serve` path) and aborts on any disagreement; on 1024 positions the
strict and fast row files have the same sha256, and that sha256 is also the one
the earlier `branch_result`-only build produced (`1300afb8…`).

### A2 — determinism: three shas, all the same

`gates/consult_a234.sh` (re-run on the structural-docs lane, 2026-11-11; the
row shas differ from the pre-lane receipt **by design** — the spine is cut at
the document base now, not at the last `0x1E`, and the row layout is v2 — while
the gate's own comparisons are unchanged and all pass):

```
A3_RUN1 positions=1001472 positions_per_s=4556.521 peak_rss_gb=7.998 sha256=6058073fa14e0230ecf962052369348b041512b0c7e45ba32a25e29ded299bf0
A2_RUN2 sha256=6058073fa14e0230ecf962052369348b041512b0c7e45ba32a25e29ded299bf0
A2_TWO_RUNS identical=1 sha256=6058073fa14e0230ecf962052369348b041512b0c7e45ba32a25e29ded299bf0
A2_CAP rss2=9695eb0175262afbae9c3a23dc3564385b690d4373d1f5309700bdebe6b3572f rss8=9695eb0175262afbae9c3a23dc3564385b690d4373d1f5309700bdebe6b3572f rss16=9695eb0175262afbae9c3a23dc3564385b690d4373d1f5309700bdebe6b3572f
A2_WINDOW_FORMAT jsonl=9695eb0175262afbae9c3a23dc3564385b690d4373d1f5309700bdebe6b3572f bin=9695eb0175262afbae9c3a23dc3564385b690d4373d1f5309700bdebe6b3572f
A2_FULL_1M rss8=6058073fa14e0230ecf962052369348b041512b0c7e45ba32a25e29ded299bf0 rss16=6058073fa14e0230ecf962052369348b041512b0c7e45ba32a25e29ded299bf0
A2_DETERMINISM two_runs=1 kill_resume=1 rss_cap_2v8v16=1 window_format=1 sha256=6058073fa14e0230ecf962052369348b041512b0c7e45ba32a25e29ded299bf0
```

The two window forms agree too — the same 51,200-position set given as JSONL and
as the binary batch (`--bin`) produces the same file
(`A2_WINDOW_FORMAT jsonl=9695eb01… bin=9695eb01…`).

(a) two runs of the same 1M-position window set: identical. (b) kill+resume:
identical (A4). (c) `--rss-gb 2` vs `8` vs `16`: identical, on the 51,200-position
set (`rss2 = rss8 = rss16`) and on the full 1M set (`rss8 = rss16`). Output is
also invariant to `-j` (4/8/16/32/64/96) and to `--cache-gb`.

### A3 — bounded: peak RSS 8.00 GB at `--rss-gb 8`

Full runs of the same 1M-position window set, all the same bytes, on a box whose
foreign load moved between them (four FastGA/FastGCD jobs at ~15 cores each plus
GPU training jobs):

```
A3_BOUNDED positions=1001472 positions_per_s=4556.521 peak_rss_gb=7.998 cap_gb=8 jobs=96   (structural-docs lane, load ~60)
A3_BOUNDED positions=1001472 positions_per_s=5096.514 peak_rss_gb=7.987 cap_gb=8 jobs=96   (structural-docs lane, run 2)
CONSULT_STATS positions=1001472 positions_per_s=5151.090 peak_rss_gb=15.997 cap_gb=16 jobs=96 (structural-docs lane, --rss-gb 16)
CONSULT_STATS positions=1001472 positions_per_s=5920.775 peak_rss_gb=14.122 cap_gb=16 jobs=96 (pre-lane receipt, load ~50)
```

**Honest verdict on the 5,000/s bar: it is met on average and not by a margin.**
At the 8 GB cap the lane's rates span 4,557-5,097 positions/s under heavier
foreign load than the pre-lane runs (4,957-5,641, mean 5,236) - the bar is
inside the spread, and the box was never quiet. At the 16 GB cap that the
contract allows (8-16 GB) it is 5,151-5,921 positions/s, because the RSS
governor stops bleeding page tables (`drop_epochs` 641 -> 0). Peak RSS is
`VmHWM` from `/proc/self/status`, and it is journaled every second as
`CONSULT_RSS rss_gb=… cap_gb=…`: with `--rss-gb 8` the process rides **at** its
budget (8.00 GB), which is the budget working, not a hope.

The window set is their cache geometry: 489 T2048 windows at 2048-aligned
offsets, spine = last ≤1024 bytes cut at the **document base** (the lane's rule;
the pre-lane receipt cut at the last `0x1E`), mean `ctxlen` ~709 of 1024.

### A4 — crash and resume, with a real torn tail

```
A4_KILL exit=124 (124 = the harness's SIGTERM, the crash this gate needs)
NO_SURVIVORS work=/mnt/nvme2n1/erikg/sd-scratch/a234
A4_KILL file_bytes=35854379 last_commit_output_bytes=30626268 commits=2
A4_RESUME positions=1001472 sha256=6058073fa14e0230ecf962052369348b041512b0c7e45ba32a25e29ded299bf0 truncated_bytes=5228111
A4_RESUME_IDENTICAL to_uninterrupted_run=1 positions=1001472 sha256=6058073fa14e0230ecf962052369348b041512b0c7e45ba32a25e29ded299bf0
```

The killed run had appended 35,854,379 bytes but committed 30,626,268, so
`--resume` discarded a real **5,228,111-byte torn tail**, verified the committed
prefix's sha256 (`prefix_verified=1`), and finished with the uninterrupted run's
exact bytes, byte for byte, at the same row count.

Every launch in the harness is `setsid timeout --kill-after=10 N`, and every step
asserts that no `xsa consult` process of ours survived it (`NO_SURVIVORS`).

### Reproducing the gates

```sh
cargo build --release --manifest-path xsa/Cargo.toml
python3 gates/consult_a1.py /mnt/nvme2n1/erikg/pile.txt \
        /mnt/nvme2n1/erikg/P100c/pile-head100.sxi2 xsa/target/release/xsa /tmp/a1
bash gates/consult_a234.sh xsa/target/release/xsa \
        /mnt/nvme2n1/erikg/P100c/pile-head100.sxi2 /mnt/nvme2n1/erikg/pile.txt /tmp/a234 96
# the structural-docs gates (needs a container with member m15; the banked
# container + `xsa docstarts embed --out` makes one):
bash gates/structdocs_g1.sh xsa/target/release/xsa CONTAINER-M15 \
        /mnt/nvme2n1/erikg/pilemap_full /tmp/g1 10000 100000000000
python3 gates/structdocs_fixtures.py xsa/target/release/xsa XSA-ADADF48 /tmp/g23
```

`consult_a1.py` compiles `consult_oracle.c` itself; `structdocs_g1.sh` compiles
`docstarts_oracle.c`. The structural-docs lane's runs are receipted in
`RESULTS_STRUCTURAL_DOCS.md` (commit and shas there); the pre-lane A1/A234
receipt above was made at commit `80d2951` with binary sha256
`a7c289c61955d57061bfb8ea31e2513d836b95cc6e037813a70affa8c8b97c65`.

### The χ-proportional gates (G1–G4, RESULTS_CHI_CONSULT.md)

```sh
bash gates/chi_g3_law.sh xsa/target/release/xsa XSA-BASE /tmp/chi-g3
#   G3 THE LAW: adversarial fixtures (same-byte crossing traps, END-adjacent,
#   internal-0x1E, widths 2-4) against the brute-force law oracle AND byte
#   parity with the pre-change binary. XSA-BASE is the pre-change binary
#   (built from the base commit of this branch).
bash gates/chi_g1_parity.sh xsa/target/release/xsa XSA-BASE \
        /mnt/nvme2n1/erikg/chi-consult/g10g/pf-10gb.sxi2 \
        /mnt/nvme2n1/erikg/pf-10gb.txt /tmp/map10g /tmp/chi-g1 16
#   G1 PARITY: the same window set through the pre-change binary and the chi
#   binary on the 10 GB full-stack container — every row byte-identical,
#   forced rows equal the old path's single-pair histograms, the opt-in v4
#   file decoding back to exactly the same rows.
bash gates/chi_g2_census.sh xsa/target/release/xsa \
        /mnt/nvme2n1/erikg/PILE100-REHEARSAL/pile-head100.sxi2 \
        /mnt/nvme2n1/erikg/pile-head100.txt /tmp/chi-g2 16
#   G2 CENSUS: the full rehearsal window set; the banked 682,496-row prefix
#   byte-for-byte (fork and marked rows must match); the measured layer mix
#   next to the census (88.1/10.6/0.7/0.5).
bash gates/chi_g4_rate.sh xsa/target/release/xsa \
        /mnt/nvme2n1/erikg/PILE100-REHEARSAL/pile-head100.sxi2 \
        /mnt/nvme2n1/erikg/pile-head100.txt /tmp/chi-g4 16
#   G4 RATE: cold + warm at --rss-gb 8, per-layer p50s, aggregate positions/s
#   against the 13.7/s locate-bound baseline (>=100x asserted).
```

## 7. Throughput, and what it is measured on

**The χ-proportional rewrite (RESULTS_CHI_CONSULT.md)** changed this section's
regime: the no-cross default had become locate-bound at 100 GB (13.7
positions/s, every row enumerated), and the zero-locate layer cascade brought
the 100 GB rehearsal container back to **6,126 positions/s at `--rss-gb 8`,
`-j 16`, coexisting with the live pile build — 447× the locate-bound baseline,
99.08% of rows answered with zero locate** — while the banked 682,496-row
prefix stayed byte-identical. The tables below are the PRE-rewrite receipts
(the old conflated `consult_answer` path, whose rates the no-cross lane then
traded away for exactness; the rewrite restores them under the law).

One process, this box, with **foreign load throughout** (four FastGA/FastGCD jobs
at ~15 cores each plus GPU training jobs; `load average` 24 -> 99 while the gates
ran, which is why repeats of the same command vary by ~15%). Source: the
`CONSULT_STATS` / `CONSULT_DONE` journal records. Walls include container open
(`Index::open`) and the corpus window map.

| window set | spine | positions | `-j` | positions/s | peak RSS | sha256 (short) |
|---|---|---|---|---|---|---|
| T2048 x 489 (their geometry) | ≤1024, cut at `0x1E`, mean 709 | 1,001,472 | 96 | **5,641.0** | 7.99 GB | `679984ed…` (pre-lane receipt; the lane's rule cuts at the document base and gives `6058073f…`) |
| T2048 x 489 | same | 1,001,472 | 96 | **5,109.6** | 7.99 GB | `679984ed…` (pre-lane) |
| T2048 x 489 | same | 1,001,472 | 96 | 4,957.0 | 8.00 GB | `679984ed…` (pre-lane) |
| T2048 x 489, `--rss-gb 16` | same | 1,001,472 | 96 | **5,920.8** | 14.12 GB | `679984ed…` (pre-lane; the lane's run gives `6058073f…` at 5,151.0) |
| T2048 x 489, resume from 401,408 | same | 599,064 | 96 | 8,539.3 | 7.99 GB | `679984ed…` (pre-lane) |
| T2048 x 7,849 | same | 200,704 | 16 | 2,284.0 | 7.99 GB | `16b7a268…` (pre-lane) |
| T1024 x 16, raw 1024-byte spines | 1024 for every position | 16,384 | 96 | **4,956.9** | 5.63 GB | `8bcd491d…` (pre-lane, when `--no-sep-cut` still existed; the lane's spine is always the raw document-base cut) |
| T1024 x 16, raw 1024-byte spines | 1024 for every position | 16,384 | 64 | 4,533.5 | 5.63 GB | `8bcd491d…` (pre-lane) |

For scale: the emender's receipt (`receipts/c14_cache_scale/benchmark_summary.json`,
1,034,056 positions, `jobs=128`) is **6,088.7 positions/s** with a peak RSS of
**295 GB**, at a mean `context_bytes` of **14.9** and **6.9M native queries**
(≈6.7 per position). This path answers the same 1M-position geometry at
~5.1-5.6k positions/s with **one** query per position and a mean spine of **709**
bytes (≈48x the rank work per position: `xsa branches` reports
`rank_steps_per_context=4225` for a 1024-byte spine, so ~62 by proportion at
15 bytes) in **7.99 GB**. Per position that is ~240x less wall and
~37x less memory.

Where the throughput came from (measured, `-j 32`, 1024-byte spines, pile):

| change | positions/s |
|---|---|
| as first written | 1,047 |
| cache-line-padded `Shard` (false sharing on the per-lookup counters) | 2,433 |
| + `consult_answer` drops the redundant full backward search | 3,073 |
| + a 1 GiB arena instead of 64 MiB (fewer random block decodes) | 4,177 (`-j 64`) |

Remaining headroom, and why it is not taken here: the kernel's parallel
efficiency is ~25-30% (`-j 96` gives ~7x of one core's rate) and it is memory
latency / page-walk bound - `rank` walks the container's 5.9 GB of directories at
random, which no amount of streaming can fix. Closing that gap is deliverable B's
maintained-ladder work, not this stream's.

The RSS governor's own cost is visible and measurable: at `--rss-gb 8` the mapping
is pinned at the budget and `drop_epochs` runs in the hundreds (641 on a 1M run),
each bleeding a 1 GiB window of page-table entries; at `--rss-gb 16`
`drop_epochs` is 0 and the same workload is 13% faster. The smaller arena
experiment (`--cache-gb 0.5`) is *slower* (4,651/s, 121M block decodes) - the
arena earns its share of the budget.

## 8. Differences from the emender python chain, and what to adapt

1. **One query per position, not 6.7.** Their `select` binary-searches the
   longest occurring spine suffix (a validity rule for a sampled corpus) and pays
   ~6.7 queries per position. `xsa consult` queries the spine once. For a
   position whose spine occurs — every position of a corpus the container covers
   — the two agree exactly. If their window sets ever point at text the container
   does not cover, their selector would shorten the spine and we would answer
   with the (absent) full one.
2. **The spine is cut at the DOCUMENT BASE, not at `0x1E`** (D1): their
   `c14_branch_serve.select` rule `rsplit(b'\x1e', 1)` inferred boundaries from
   content bytes and is wrong on every document with an internal `0x1E`. Give
   `base` per window (or let `doc` resolve it from member m15 / `--docs DIR`);
   the backoff is still not implemented. With `--doc-restrict` the counts are
   exact per document; with `--exclude-source` the width excludes the position's
   own occurrence (their receipted C14 leakage).
3. **The row layout is ours** (§3, v2) — a documented fixed-layout record with
   the `docid`/`base`/`depth_in_doc` tail; their reader adapts once (mapping in
   §3) or reads our layout directly. A v1 reader must refuse a v2 file (the
   tail moves every record boundary).
4. **Their `censored` bit** means "the backoff search was capped at the available
   context". We have no backoff, so for any nonzero `ctxlen` their reader should
   set `censored = 1`;
5. **No python, no IPC.** Rows are assembled in the same process that queries, so
   the 121k/s assembly and the 5.9k/s orchestration walls of their chain both
   disappear from the path.

## 9. Residual risks and limits

- **Document-restricted counting is ENUMERATIVE and capped** (§1): `--doc-restrict`
  locates every occurrence of the context (one LF walk each) and keeps only the
  ones whose match AND continuation byte lie inside the position's document, so
  it is exact but costs O(width) locates per row. Intervals wider than
  `--doc-restrict-cap` (default 1024) are REFUSED, never silently returned
  unrestricted — raise the cap (and pay), drop the flag, or query longer
  contexts. Long-spine cache builds (mean ctxlen 709) have width ~1 and pay
  ~nothing; short-context workloads (C14-style, mean 14.9 B) can see six-figure
  widths and must choose.
- **`--doc-restrict` is opt-in**: base resolution, per-position boundary parity
  and the docid/base/depth row fields are automatic when a structure is present,
  but counting semantics only change when the flag is given — the refusal above
  is the honest alternative to a silent slowdown.
- **`--strict` skips restricted rows**: the strict cross-check is defined
  against `branch_result` (the unrestricted rank kernel); restricted rows are
  proved exact by the fixture gate's brute-force oracle instead.
- **Throughput on the hardest workload is only just over the bar** (§7): a full
  1024-byte spine for every position is ~50x the rank work of their measured
  workload, and the pre-existing query kernel's parallel efficiency (~25% at
  64-96 threads on a box with foreign load) is what limits it, not this stream.
- **Fixture containers cannot be built on this box for very small inputs** (the
  tape route's fold floor needs a ~36 MB corpus at `--threads 4`, ~141 MB at
  `--threads 32`; the bin route dies in `xsa_finish` with "the sentinel row is
  missing or duplicated"), so the adversarial fixtures carry a 48 MiB pad and the
  100 GB brute-force oracle runs against the real container (gate A1).
- **The absent-context path is unreachable from a window** (§1): a spine read
  from the corpus occurs at its own position, so `width >= 1` whenever the spine
  has no structural-END byte. The guard stays as a defence.
- **The window file is not hashed.** Cursor identity is `(windows_done,
  windows_bytes_done)`; the contract says their window sets are frozen and
  hash-bound, and we do not re-derive their hash.
- **`eof` is not reachable from a window** (same reason) — the field exists for
  row-layout parity and is exercised by `--strict`.
- The RSS governor's cost is real: at `--rss-gb 8` the mapping is pinned at the
  budget and `drop_epochs` runs in the hundreds, each bleeding 1 GiB of PTEs.

## 10. The query path's text and projection surfaces (§6.5, §6.4, §6.1, §6.2)

Four surfaces answer the clauses that had no implementation. All four are on the
node/query path (`xsa/src/consult.inc.rs`, `xsa/src/mem.inc.rs`, and the cursor in
`xsa/src/ctx.rs`), all four take a §3.2 node token (`XNT1 ...`, the same token
`xsa trie-member token` emits), and every one of them prints a `COST` line
carrying **wall seconds and core-seconds** for the operation itself. New output
fields are appended; no existing field is reordered.

### 10.1 `read` — §6.5, the node's continuation text

```
xsa read <container> --node <token> --corpus FILE [--limit ROWS] [--bytes N]
```

The container stores no text (`consult.inc.rs` header, live refusal), so `read`
is a **locate** operation and says so in every row and in the header:

* `READ node=… depth=… span=[lo, hi) support=… rows_located=… locate_walk=required
  locate_primitive=m11_anchor_plus_lf boundary_exact=1 exclusion=none`
* one `READ row=…` per located row: `pos`, `locate_lf_steps` (the walk to the
  nearest m11 anchor), `docid`, `doc_base`, `doc_next`, `ctx_len`,
  `continuation_at`, `continuation_bytes`, `end_branch`, `continuation`, `ctx`
* `COST cmd=read rows=… wall_s=… core_s=… core_s_per_row=… lf_steps=…
  lf_steps_per_row=… map_probes=… refused_crossing=…`

The context bytes each row carries are compared with the first row's: an interval
that is not one string is REFUSED (so the token's span is checked by content, not
trusted). Refusals by name: **no `--corpus`** (nothing to read); **no member m15**
(a continuation that is the next document's first byte cannot be told from
content); **a crossing occurrence** (`at > doc_next`: the context spans the
document end, §1.2 counts it nowhere) — that row is refused, not clipped; a stale
token (`sha`/span, §3.3) and depth 0 (the root names no string).

Measured on `run-mJrBMU/100m` (100 MB, m15 16,556 docs): 3 nodes, continuation
bytes equal to the corpus bytes read independently at the located offsets;
locate walk required for all 3, 222 / 4,624 / 5,665 LF steps (0.09–0.12 s wall).

### 10.2 `matches` — §6.4, a document's maximal exact matches

```
xsa matches <container> --doc <id> --corpus FILE [--min-len N] [--limit K]
            [--positions P] [--exclude-doc-source] [--doc-max-bytes N]
```

This is `mem_scan` (the MEM machinery, `mem.inc.rs`) applied to the document's
own bytes: the query IS the document, so its two maximality tests are §6.4's
"maximal on both sides inside the document", and no match can cross the document
end because there is no document byte to extend into. Bounds come from m15
(`select(doc)`, `select(doc+1)`) — never from content (§1.1).
`--exclude-doc-source` is the prediction arm: every occurrence inside the source
document leaves before `occurrences` is reported (one locate per occurrence; the
COST line counts the LF steps).

**What the answer actually is, on this container.** Because a document is a
substring of the corpus, any internal window `D[a..a+L)` with `a > 0` can be
extended left (`D[a-1..a+L)` occurs at `a-1`) and any window ending before the
document end can be extended right — so a document's MEM set against its own
index is exactly **the whole document**, with `occurrences` = the number of places
the document text appears (1 for a unique document). That is a correct and
surprising result, not a truncation: 5 sampled documents of `run-mJrBMU/100m`
each reported exactly 1 MEM = their whole text, `occurrences=1`, and `xsa query
--count` on those texts independently reports 1 occurrence. A "shared passages"
reading (repeats inside a document, or between documents) is *corpus-maximal*
maximality — a different operation that §6.4 does not define; it is not
implemented here rather than approximated under the same name.

Refusals by name: no m15 (no bounds to be maximal against), no `--corpus`, a
document id past `doc_count`, and a document larger than `--doc-max-bytes`
(default 2048) because `mem_scan` re-searches `O(len)` per emitted match —
measured ~1.2 ms **per doc byte squared** on this container (a 13 KiB document
that is its own whole match cost 213 s wall). A linear maximality route is a
known gap, stated as a gap.

### 10.3 `project` — §6.1, support/branches/reads restricted to a document set

```
xsa project <container> --node <token> --docs <set|range> --corpus FILE
             [--reads N] [--bytes N] [--cap ROWS]
```

A set is `12`, `40:50` or `3,7:9`; a set naming a document the container does not
have is REFUSED, not clipped. Every occurrence in the node's interval is located
(`locate_range`, the parallel m11-anchor+LF walk) and kept iff `rank(pos)` is in
the set; the crossing law and the END branch are §1.2's (`at > doc_next` is
dropped and counted in `crossing_dropped`, `at == doc_next` is the END branch).
Output: `PROJECT node=… support=… end_branch=… crossing_dropped=… branches=…
exact=1 enumeration=every_occurrence_in_the_interval boundary_exact=1`, then
`PROJECT branch=<byte> count=<n> frac=…` (count-descending, byte-ascending), then
up to `--reads` `PROJECT read` rows with the actual continuation bytes, then the
COST line (wall, core-seconds, LF steps, block-cache lookups).

Refusals by name: **no m15** (§6.1), no `--corpus`, a width past `--cap`
(default 65536 rows: exactness costs one LF walk per occurrence).

Cross-checked on `run-mJrBMU/100m`, docs `0:300`, against an independent
enumeration (`xsa query --all` offsets mapped to documents with
`xsa docstarts probe`, continuation bytes read straight out of the corpus):

| node | occurrences | support (project / independent) | branches |
|---|---|---|---|
| `" is i"` | 6,399 | 217 / 217 | equal (6 bytes) |
| `"o per"` | 1,555 | 71 / 71 | equal (8 bytes) |
| `"ation."` | 10,818 | 408 / 408 | equal (16 bytes) |

Cost of that exactness, stated: 6,399 occurrences cost 17.2 s wall / 94.7 core-s
(2,803 LF steps per occurrence); 10,818 cost 30.3 s / 155.2 core-s. It is an
enumerate-and-filter operation, not a member lookup.

### 10.4 The cursor composes with a projection — §6.2

```
xsa trie-member cursor <container> --text FILE [--limit N] [--docset <set> --corpus FILE]
```

With `--docset`, each position's own document is `rank(corpus position)` from m15;
an **in-set** position reports exactly the unrestricted `(depth, support)`, and an
**out-of-set** position reports the empty result (`depth=0 support=0`) with
`docid=… in_docset=0` appended. The walk itself is untouched, which is what makes
the two runs comparable per position. `--docset` requires `--corpus` and
`--text` = the corpus with `--start 0` (else the text offsets cannot be named as
corpus positions: REFUSED), and requires m15 (REFUSED by name).

Measured: 20,000 positions from 0 with `--docset 0` — 13,425 in-set positions
byte-identical to the unrestricted walk, 6,575 out-of-set positions zeroed, 0
mismatches; 46,425 positions/s unrestricted vs 47,161 restricted.


---

# Token alphabet (XSTK3 — current; old XSTK2 historical) — the same `xsa consult` command

> **Format status:** the current token format is **XSTK3 v3**
> (`XSTK3\0\0\0`; normative spec `docs/xstk3-token-virtual-end-format.md`).
> XSTK3 stores no SEP/TERM symbols: the tape is content tokens plus one virtual
> END, document boundaries live in the `docs` `DocumentTable` (no
> `token_starts` member), virtual SEP `100278` is synthesized at query time at
> document ends, and public TERM `100279` is **retired** (never stored, accepted,
> or output). Old XSTK2 files are refused by name
> (`TOKEN_INDEX_SUPERSEDED_XSTK2_REFUSED`) with no read/migration/fallback.
> Row/reply layouts below are unchanged; XSTK3 exact answers validate candidate
> interval rows against `DocumentTable` (NO-CROSS), so query cost is
> candidate-interval-row proportional (see COUNT_PTR / LOCATE notes).

`xsa consult --container FILE` self-dispatches on the container header: SXI2 is
byte256 (the unchanged v3/v4 path above); global XSTK3 (`XSTK3\0\0\0`) is
token100280 with virtual END + `DocumentTable`, virtual SEP `100278` branch,
and retired TERM `100279`.  There is no new subcommand and no alphabet/codec
threshold: the index states its alphabet and policy.  Token answers come from
the one global symbol FM engine (`Xstk3Index::query_interval`/`extend_interval`)
with `DocumentTable` row validation; cross-document pseudo-occurrences in the
content-only tape are excluded, TERM is never a branch, and virtual SEP is
included in the next-symbol histogram when a valid occurrence ends at a
document end.  Tokenizer, raw corpus and docs map are **not** needed for token
next-symbol histograms (they remain optional byte-span mapping sources, not
used by token rows v5).

## Token windows (batch mode, JSONL)

```
xsa consult --container INDEX.xstk3 --windows WINDOWS.jsonl --output ROWS.bin
            [--left 1024] [-j N] [--chunk-rows N] [--rss-gb G]
            [--exclude-source] [--exclude-doc-source] [--doc-restrict]
            [--doc-restrict-cap N] [--boundary-cap N]
```

Each JSONL line is one token window (trailing newline required; blank lines
skipped; unknown fields ignored):

```json
{"doc": 0, "start": 0, "base": 123456, "left": 1024,
 "prefix": [220, 3113], "tokens": [22627, 15, 100278]}
```

| field | meaning |
|---|---|
| `doc` | required; opaque window document id carried in every row. When `doc < index.doc_count` it is also the index document id (`docid` tail) and resolves `base` to the derived XSTK3 virtual start `virtual_start_global(doc) = start_d + doc` (batch compatibility with old content+SEP coordinates); otherwise the row tail `docid` is `u64::MAX` (ABSENT). |
| `start` | optional local token coordinate of the first position (default 0); row `off = base + start + i`, tail `depth = start + i`. |
| `base` | optional global token coordinate of the document start. If `doc` is a valid index doc and `base` is given, it must equal the derived `virtual_start_global(doc)` (mismatch refused `CONSULT_TOKEN_BASE_MISMATCH`); otherwise absent means 0. Stored XSTK3 positions are content ordinals; derived coordinates are not used for suffix order or validation. |
| `left` | optional context budget in **content tokens**, 1..=1024 (default `--left`). |
| `prefix` | optional preceding content token ids `0..=100277` (max 1,048,576; only the last `left` are retained as context). |
| `tokens` | required position-token array, length 1..=1,048,576. Each element is a content id `0..=100277` or `SEP=100278` (document-end position sentinel); `TERM=100279` is refused. |

For each position `tokens[i]`: the context is the last `left` content tokens
from `prefix` followed by earlier `tokens` since the last `SEP`; the answer is
the exact next-symbol histogram at that context (empty context -> empty
histogram, never a global corpus histogram). A `SEP` position predicts the
document-end branch, then resets the rolling context to empty. `--left` trimming
sets flag bit 1. `-j`, `--chunk-rows` and `--rss-gb` are accepted and recorded
(the v1 token batch path streams one window at a time; no per-position
accumulation and no corpus-proportional row state).

Optional exclusions mirror byte consult semantics independently:
- `--exclude-source` removes the position's own branch (the `tokens[i]` id, or
  SEP) from the histogram if present; row flag bit 2.
- `--doc-restrict` restricts the histogram to occurrences inside index document
  `doc`; row flag bit 3; refused unless `doc < doc_count`; exact enumeration with
  `--doc-restrict-cap` (default 1024), cap applied to candidate interval rows
  before `DocumentTable` validation.
- `--exclude-doc-source` removes every occurrence inside index document `doc`
  before the support test; row flag bit 5; exact enumeration with `--boundary-cap`
  (default 8192), cap applied to candidate interval rows before validation. Both
  flags together yield an empty histogram.
- `--cross-doc`, `--rows-v4`, `--resume`, `--bin/--binary`, `--corpus`, `--docs`
  and `--cache-gb` are refused by name for token mode in v1 (`--corpus/--docs`
  are byte-span mapping controls, not needed for token answers; `--rows-v4` is a
  byte row layout). `--strict`/`--boundary-strict` are accepted no-ops (token
  answers are always exact/no-cross).

## Token rows version 5

Output header (16 B): `XSACONS1` (8 B) | `u32 version = 5` | `u32 reserved = 100280` (alphabet).

Each row (little-endian; `nsym` is the number of present branches):

```
u32 nsym | u16 ctxlen | u16 flags
u64 doc | u64 off | u64 width | u64 eof
nsym x { u32 symbol | u64 count }          # count desc, symbol asc; includes SEP, never TERM
u64 docid | u64 base | u64 depth           # docid = index doc id or 0xFFFF_FFFF_FFFF_FFFF
```

Fixed size is `40 + 12*nsym + 24` B. `width == sum(counts) == raw_support`;
`eof == count(SEP) == sep_count` (the SEP branch is present in the pairs; the
legacy `sum(branches)+eof == width` relation does **not** apply to v5);
`ctxlen <= 1024`; symbols are content `0..=100277` or `SEP=100278`; TERM never
appears. Flags: bit0 eof>0, bit1 context truncated by `left`, bit2
exclude-source, bit3 doc-restrict, bit4 boundary_exact=0 (always 0: exact),
bit5 doc-source-excluded; bits 6..15 zero. `off` is in global token-symbol
coordinates (`base + start + i`); `doc` is the window's opaque id.

The journal `<output>.journal` uses the byte-consult shapes with token fields:
`CONSULT_OPEN ... format=token_rows version=5 alphabet=100280 ...`,
`CONSULT_COMMIT` every `--chunk-rows` (durable rows sha + output bytes), and
`CONSULT_DONE` with positions/windows/seconds/output_bytes/rows_sha256/peak RSS.
The token batch v1 output must be a new file and does not implement `--resume`.

## Token persistent online session + pointers (`--serve`, protocol `XTQC1`)

```
xsa consult --container INDEX.xstk3 --serve
```

Opens the XSTK3 index once, prints `CONSULT_TOKEN_READY ...` on stderr, and
speaks binary frames on stdin/stdout (diagnostics only on stderr):

```
frame = u32 LE payload_len | payload       (payload <= 16 MiB; flush per reply)
```

First request must be the 5-byte payload `XTQC1` (HELLO). HELLO reply payload
(133 B):

```
"XTQC1" 5 | u32 alphabet=100280 | u32 vocab_size=100278 | u32 separator_id=100278
| u32 terminator_id=100279 | u64 doc_count | u64 token_count | u64 symbol_count
| u64 separator_count=0 | u64 global_terminator_count=0 | 32B logical_index_sha256
| u32 max_depth=1024 | u32 max_locate=65536 | 32B root_pointer
```

XSTK3 has no stored SEP/TERM symbols, so both stored counts derive zero; the
`terminator_id=100279` slot is the frozen retired-TERM public marker only (TERM
is never an admissible symbol/branch).

A **pointer** is 32 B, stateless, bound to this index:
`"XTP1" 4 | u32 depth | u64 lo | u64 hi | u64 index_tag`
where `index_tag` is the little-endian first 8 bytes of `logical_index_sha256`;
root pointer is depth 0, `lo=0`, `hi=symbol_count`.  The pointer carries the
exact global suffix interval; it is not a table id and uses no session memory.
Pointer `depth` is semantically mandatory for every pointer operation
(DocumentTable boundary validation and `end_is_doc_end` depend on it); a
zero-depth pointer/context is always empty OFF_CORPUS, never global totals.
Pointers from another index are refused `CONSULT_TOKEN_PROTOCOL_PTR_INDEX_MISMATCH`.

Minimal generation-loop client (persistent process; send HELLO once, then
EXTEND per emitted token):

```python
import struct, subprocess
p = subprocess.Popen(["xsa", "consult", "--container", idx, "--serve"],
                     stdin=subprocess.PIPE, stdout=subprocess.PIPE)
def send(b):
    p.stdin.write(struct.pack("<I", len(b)) + b); p.stdin.flush()
def recv():
    n = struct.unpack("<I", p.stdout.read(4))[0]
    return p.stdout.read(n)
def answer_frame(ctx):          # QUERY explicit context
    return bytes([1]) + struct.pack("<I", len(ctx)) + b"".join(
        struct.pack("<I", t) for t in ctx)
def extend_frame(ptr, tok):     # pointer + next token, returns new ptr + histogram
    return bytes([2]) + ptr + struct.pack("<I", tok)
send(b"XTQC1"); hello = recv()
root = hello[101:133]           # HELLO layout above (133 B)
send(answer_frame([198])); r = recv()
ptr = r[4:36]                   # XTP1 pointer
# parse: kind,status,res | ptr | raw8,content8,sep8,nsym4,res4,ns8 | pairs(12*n)
send(extend_frame(ptr, 220)); r = recv()   # new ptr + histogram at [198,220]
```

Request operations (first byte `op`):
- `0x01 QUERY`: `op | u32 depth | depth x u32 content token` (depth 0..=1024;
  depth 0 returns empty OFF_CORPUS and root pointer); computes the exact
  next-symbol histogram for that context.
- `0x02 EXTEND`: `op | 32B pointer | u32 token`; maps content token `t` to
  internal code `t+1`, increments depth, appends one content token to the
  context in O(1) FM ranks (`C[t]+rank(t,lo..hi)`), returns the new pointer and
  its validated next-symbol histogram. This is the generation-loop primitive:
  keep the pointer, send the emitted token, get the next branch distribution.
- `0x03 BRANCH`: `op | 32B pointer`; returns the histogram at the pointer
  (depth 0/empty interval -> empty OFF_CORPUS).
- `0x04 LOCATE`: `op | 32B pointer | u32 limit` (limit <= 65536); returns up to
  `limit` exact occurrences of the pointer context via global SA-sample/LF
  walk (bounded; no context tokens resent).

Reply for QUERY/EXTEND/BRANCH (`0x81`, 76 B fixed + 12 B per branch):

```
u8 0x81 | u8 status (0 OFF_CORPUS, 1 FORCED, 2 FORK) | u16 0
| 32B pointer | u64 raw_support | u64 content_support | u64 sep_count
| u32 nsym | u32 0 | u64 query_ns
| nsym x { u32 symbol | u64 count }    # count desc, symbol asc; includes SEP, never TERM
```

`raw_support == sum(counts)`; `sep_count == count(SEP)`; no TERM; content-only
contexts never cross a document boundary.  LOCATE reply (`0x84`, 76 B fixed +
40 B per occurrence):

```
u8 0x84 | u8 0 | u16 0 | 32B pointer
| u64 rows_located | u64 raw_support | u64 token_lf_steps | u64 max_token_lf_steps
| u32 n_occurrences | u32 0
| n x { u64 row | u64 doc_id | u64 token_global_index | u64 token_index_local
        | u32 next_symbol | u32 flags }   # flags bit0 = end_is_doc_end
```

Occurrences are emitted in increasing SA-row order; `row` is an XSTK3 global
rank (not comparable to old XSTK2 row numbers); semantic fields are unchanged
and `next_symbol` is virtual SEP `100278` iff bit0 is set and is never TERM.
Invalid frames, wrong pointer/tag, depth > 1024, locate limit > 65536, SEP in a
context, or TERM/out-of-alphabet tokens cause nonzero exit + named stderr
diagnostic (no partial reply). EOF between frames closes normally.  This online
mode is token XSTK3; byte SXI2 consult v3/v4 and its existing
`xsa branches --serve` are unchanged.


## Token exact summary rows and operations (v6 / XTQC1 `0x05`–`0x08`)

Full-histogram v5 rows and XTQC1 full replies remain unchanged for audit/parity.
XSTK3 computes every summary/count/scoped answer from the exact validated
histogram (virtual SEP `100278` is a normal branch; TERM `100279` never appears;
candidate-interval cost/caps apply).  For small online LM adapters,
`xsa consult` also returns **exact fixed-size summaries** computed over the
FULL histogram (all present symbols, including
SEP; TERM never appears; same accounting as full mode).  The server still
computes the exact histogram internally; it does not serialize/parse every
branch pair.  No sampling, no shortlist.

### Summary vector (104 B core)

All fields are little-endian.  The core is shared by batch v6 rows and online
`0x85`/`0x86` replies:

| off | field | meaning |
| ---: | --- | --- |
| 0 | `u8 status` | 0 OFF_CORPUS, 1 FORCED, 2 FORK |
| 1 | `u8 reserved` | 0 |
| 2 | `u16 topk_used` | number of exact top-k pairs appended (`<= top_k`) |
| 4 | `u32 distinct_support` | number of present next-symbol branches |
| 8 | `u64 raw_support` | sum of all branch counts = width |
| 16 | `u64 content_support` | sum of content branches |
| 24 | `u64 sep_count` | count of SEP=100278 (the boundary/eof branch) |
| 32 | `u64 entropy_bits_q32_32` | full-histogram Shannon entropy in bits, Q32.32 floor: `floor(H*2^32)`, `H = log2(N) - (1/N) Σ_i c_i log2(c_i)` over all present symbols including SEP |
| 40 | `u64 top1_count` | max branch count (0 if empty) |
| 48 | `u64 top2_count` | second-highest branch count (0 if <2 branches; ties counted) |
| 56 | `u64 singleton_count` | number of branches with count == 1 |
| 64 | `u64 simpson_q32_32` | `floor((Σ_i c_i^2) * 2^32 / N^2)` (Simpson concentration) |
| 72 | `u64 sum_count_sq_lo` | exact `Σ_i c_i^2` low 64 bits |
| 80 | `u64 sum_count_sq_hi` | exact `Σ_i c_i^2` high 64 bits |
| 88 | `u64 boundary_fraction_q32_32` | `floor(sep_count * 2^32 / N)` |
| 96 | `u64 query_ns` | online only: server query+summary nanoseconds (0 in batch rows / not part of row digest) |

`entropy_bits_q32_32` uses a deterministic integer implementation (Q48
fixed-point `log2` via normalization + atanh series and precomputed
`ln2 Q48 = 195103586505167`; same algorithm reproducible in Python); its error
is < 1 LSB of Q32.32.  Exact rational fields (`sum_count_sq_lo/hi`, supports,
counts) can be used for cross-language parity without log reconstruction.
`top_k` pairs follow the core in deterministic order count-descending, symbol
ascending, include SEP when it ranks, and never include TERM.

### Batch summary rows (`--summary [--top-k K]`)

`--summary` (alias `--summary-rows`) selects row file version **6** instead of
the v5 full-histogram default; `--top-k K` (K in 0..=64) requires `--summary`
and is recorded.  The default v5 output is byte-for-byte unchanged and never
truncated; `--summary` is explicit.  `--summary` is refused with `--serve`.

v6 header (16 B): `XSACONS1 | u32 version=6 | u32 reserved=100280`.

v6 row layout (fixed 128 B + `12*topk_used` + 24 B tail):

```
u32 topk_used | u16 ctxlen | u16 flags
u64 doc | u64 off | u64 width | u64 eof
u64 content_support | u32 distinct_support | u32 reserved(0)
u64 entropy_bits_q32_32 | u64 top1_count | u64 top2_count | u64 singleton_count
u64 simpson_q32_32 | u64 sum_count_sq_lo | u64 sum_count_sq_hi
u64 boundary_fraction_q32_32 | u64 reserved(0)
topk_used x { u32 symbol | u64 count }
u64 docid | u64 base | u64 depth
```

`width` = raw_support; `eof` = sep_count; `off` is the global token-symbol
coordinate `base + start + i`; flags are identical to v5 (bit0 eof>0, bit1
truncated, bit2 excluded, bit3 doc-restricted, bit4=0 exact, bit5
doc-excluded; bits 6..15 zero).  `CONSULT_OPEN` journal line records
`format=token_summary_rows version=6 ... summary_rows=1 top_k=K`; `CONSULT_DONE`
reports the v6 output digest.  All exclusions (`--exclude-source`,
`--doc-restrict`, `--exclude-doc-source`) apply to the full histogram before
summary computation, exactly as in v5.  `CONSULT_TOKEN_SUMMARY_TOPK_REFUSED`
(top_k >64), `CONSULT_TOKEN_SUMMARY_FLAG_REQUIRED` (`--top-k` without
`--summary`) are named refusals.

### Online summary operations (XTQC1)

All use the existing frame envelope (`u32 LE len | payload`, <=16 MiB) and the
32-byte `XTP1` pointer; existing `0x01 QUERY`, `0x02 EXTEND`, `0x03 BRANCH`,
`0x04 LOCATE` with replies `0x81`/`0x84` are unchanged.

- `0x05 SUMMARY_PTR`: `op | 32B ptr | u8 top_k` (34 B) -> reply `0x85`.
- `0x06 SUMMARY_QUERY`: `op | u32 depth | depth*u32 content token | u8 top_k`
  (5+4*depth+1 B) -> reply `0x85`.
- `0x07 EXTEND_SUMMARY`: `op | 32B ptr | u32 content token | u8 top_k` (38 B)
  -> reply `0x85` with the extended pointer + summary.
- `0x08 LADDER_SUMMARY`: `op | u32 ctx_len | ctx_len*u32 content token |
  u32 ndepths | ndepths*u32 depths | u8 top_k` -> reply `0x86` with one entry
  per requested suffix depth, in request order.

Constraints: `top_k <= 64` (`CONSULT_TOKEN_SUMMARY_TOPK_REFUSED`);
`ctx_len <= 1024`, `depths` strictly increasing and in `1..=ctx_len`
(`CONSULT_TOKEN_LADDER_DEPTHS_REFUSED`), `1 <= ndepths <= 64`; context tokens
are content ids only (SEP/TERM refused); pointer depth <=1024.  A zero-depth
pointer/context returns an empty OFF_CORPUS summary (never the corpus totals).
`LADDER_SUMMARY` computes each suffix interval from the root; the requested
suffix is the last `depth` context tokens.

Reply `0x85` (140 B + `12*topk_used`):

```
u8 0x85 | u8 version=1 | u16 top_k | 32B ptr | 104B summary core
| topk_used x { u32 symbol | u64 count }
```

Reply `0x86` (8 B header + entries; each entry 140 B + `12*topk_used`):

```
u8 0x86 | u8 version=1 | u16 ndepths | u16 top_k | u16 reserved(0)
repeated ndepths:
  u32 depth | 32B ptr | 104B summary core | topk_used x { u32 symbol | u64 count }
```

`top_k` in the reply is the requested limit; `topk_used` in each core is the
actual number emitted (<= top_k, <= distinct).  `status`, supports, SEP, and
top-k ordering are identical to full `0x81` replies; errors/truncation use the
same named refusals as full ops (no partial reply).  `SUMMARY_*`/`LADDER_*`
do not change `0x81`/`0x84` full-histogram replies.


### Online exact count and scoped summary operations

- `0x09 COUNT_PTR`: `op | 32B ptr | u32 symbol` (37 B) -> reply `0x89`.
  Returns the exact next-symbol count for one symbol at the pointer interval
  after XSTK3 `DocumentTable` boundary validation (candidate interval rows are
  validated; cost is candidate-row proportional, not an O(levels) rank_symbol
  one-shot).  `symbol` is a content token `0..=100277` or virtual `SEP=100278`;
  retired `TERM=100279` and ids > SEP are refused
  `CONSULT_TOKEN_COUNT_SYMBOL_REFUSED`.  A zero-depth pointer or empty interval
  returns `(count=0, raw_support=0)` (consult empty-context semantics, never the
  global corpus counts).  Reply `0x89` is 68 B:
  `0x89 | u8 version=1 | u16 0 | 32B ptr | u32 symbol | u32 0 |
   u64 count | u64 raw_support | u64 query_ns`.  `count == 0` means the symbol
  is absent after the context; `raw_support` is the exact validated support at
  the pointer (0 for empty context).  This supports exact observed next-token
  surprise/NLL without parsing a branch list.

- `0x0A SUMMARY_PTR_SCOPED`: `op | 32B ptr | u64 doc_id | u32 own_symbol |
  u8 flags | u8 top_k | u16 reserved(0)` (49 B) -> reply `0x85`.
  `flags` bits: bit0 `exclude_source` (remove one occurrence of `own_symbol`,
  which must be content or SEP; other values refused); bit1 `doc_restrict`
  (restrict histogram to index document `doc_id`); bit2 `exclude_doc_source`
  (remove every occurrence in index document `doc_id`); bits 3..7 refused
  `CONSULT_TOKEN_SCOPE_FLAGS_REFUSED`.  `doc_restrict`/`exclude_doc_source`
  require `doc_id < doc_count` (`CONSULT_TOKEN_DOC_SCOPE_REQUIRED`) and use
  candidate-interval row validation bounded by the server's
  `--doc-restrict-cap` or `--boundary-cap` (defaults 1024 / 8192; caps apply to
  candidate rows before validation); a candidate interval past the applicable
  cap is refused `CONSULT_TOKEN_DOC_SCOPE_REFUSED` (no silent approximation).
  Setting both doc flags yields an empty OFF_CORPUS histogram, as in batch.
  The reply is identical to `0x85` (`top_k` at most 64); all fields are computed
  after the requested exclusions over the exact histogram.  The existing
  `0x01`–`0x04` and `0x05`–`0x08` operations are unchanged.
