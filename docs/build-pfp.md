# `xsa build`: build a v10 index from a raw corpus (PFP default)

Prefix-free parsing (PFP) is the default construction route for an ordinary
`xsa build` invocation.  `xsa build RAW --docs-map MAP -T SCRATCH -o INDEX`
needs no route selector; `--pfp` remains accepted for compatibility and selects
the same path.  This replaces the standalone `xsa build-pfp` (formerly
`build-stream`); the existing PFP arguments, defaults and v10 format are
unchanged.  `--agc`, `--dataset` and plain `--input FILE|DIR -o INDEX` adapters
also enter this path.

The ordinary single-stream builder is the compiled boundary-fragment
range-native fast stack unconditionally ([range-fragment.md](range-fragment.md)):
one long-lived helper session, journaled plan/Wires/ranges, no
row/sideband/transport/runs spool, and canonical fragments assembled directly
into the container.  The W47 five-gate stack is compiled and active by default
with no environment gate: one-expansion grid/chi path, compressed chi chunks,
parallel Route refine with lookahead L=128 (G=3, bins=513; bounded tuning
controls only) with W48 encode read staging, W49 bounded Wires|Run overlap
and parallel grid certificate (all-oversize regime), paged Route
directory/construction, and W46 wide-lane accounting (adaptive
frontier/page/work, pool=team).  Stale disable/invalid
env values refuse by name; fused W40-W43 env prototypes remain OFF/refused as
a wide-policy conflict.

Its adaptive geometry follows corpus size: `groups = clamp(n / 6_250_000, 1,
512)` clamped to the Route job count; without an explicit `-j`, `workers =
clamp(max(4, groups), 1, min(affinity, 256))`; `lanes = min(groups, workers,
min(affinity, 256))`; an explicit `-j N` sets team and lane width together
(still bounded by ranges and min(affinity, 256)); grant `min(-m or box grant,
1 GiB)` per lane; Route target request `clamp((n+1)/100, 1 MiB, 100,000,000)`
then capacity-clamped to `3/4` of lane slots.  Small archives stay small; W47's
100 GB on 256 vCPUs selects 512 groups, 256 workers and 256 lanes.  Lane slot
storage, the bounded Marks window and an explicit 8 MiB margin are reported by
`RANGE_NATIVE_LANE_BUDGET`/`RANGE_NATIVE_CAPACITY`/`RANGE_NATIVE_POOL`; ranges
above one lane arena use the parallel bounded two-pass fallback rather than a
serial control-thread tail.  Small corpora use a one-range plan through the
same route.

Compatibility boundaries are explicit: `--vocab=buckets`, `--naming=hash-split`
and `--pfp` work on the default route.  For raw builds, explicit `--shards N`
(including `1`), `--scanners`, `--consumers`, `--range-summaries`,
`--naming=typed`, `--typed-scratch` and explicit `XSA_M20_LOOKUPS` are refused
by name (the legacy row pipe is not selectable as a raw build type), and the
old `XSA_BUILD_RANGE_FRAGMENTS=0` opt-out is gone.  Non-raw adapters (`--agc`,
`--dataset`, `--input FILE|DIR`) remain compatibility routes that materialize
a dataset and keep the remaining row path.  The old construction chain is
reachable only when explicitly selected (`--tape`, `--bin`, `--selftest`, or
the old `--input PATH --scratch DIR` spelling without `-o`).

The whole build is orchestrated by `xsa` itself (`xsa/src/build_pfp.rs`): it
parses the arguments, plans scratch, drives the rank/lift census recursion,
runs the stages through bounded pipes, and publishes the finished container
with an atomic no-replace link. The stages are the bundled binaries
(`pfp_parse`, `stream_rank`, `pfp_lift`, `pfp_rows`, `xsa_finish`, and
`range_fragment`) plus the `xsa stream-context` stage of the same executable.
No interpreter is started during a build and the bundle carries no build
script, so the only entry point on this path is `xsa build`.

## Input adapters

`--input FILE` uses the file basename as its single document name. `--input DIR`
uses the filenames in the dataset’s document order. `--agc` and `--dataset`
use the names in their `names.tsv`. The explicit `RAW --docs-map DIR` route
(also written `--pfp RAW --docs-map DIR`) reads that same file **if present**;
maps with only `seps.bin` still produce the original bytes. Names must cover
precisely the documents in the indexed stream, including on prefix builds. No
name is inferred from the text.

Names are optional member **m16** (codec 16), not a header flag or a new format
version. Its bytes are a little-endian `u64` count, `count + 1` little-endian
`u64` offsets into the concatenated name bytes, those bytes verbatim, and zero
padding to the next 8-byte boundary. The first offset is zero and the last is
the unpadded payload length. The reader checks the count against m15. The build
journal records `names_count` and `names_bytes`; `xsa stats --sxi INDEX` lists
`member=16` for a named product.

`matches`, `read`, `project`, and trie samples report document-relative
locations as `name:offset` (or `doc N, +offset` without names). Trie statistics
carry `top_name` alongside `top_doc` when known. Fixed-width binary records,
TSV columns and numeric IDs keep their meanings. JSON document objects in
`mem`, `seeds` and `fanout` additionally carry `name`: a JSON string for UTF-8,
or an array of the original octets for a non-UTF-8 name. The positional worker
keeps its numeric hit triples and supplies a parallel `names` list. Absolute-offset-only
answers do not acquire coordinates in another reference system.

```sh
cargo build --release --locked --manifest-path xsa/Cargo.toml -p xsa
xsa/target/release/xsa build corpus.bin --docs-map documents -T /scratch -o corpus.sxi2
xsa/target/release/xsa query corpus.sxi2 --count 'search term'
```

That build compiles only the stages this route and the bin/tape chain execute
and prints one `BUILD_BUNDLE stages=... qualifiers=off` line naming them. The
qualification verifiers (`stream_vs_bwt`, `sa_check`, `sxi_text_audit`,
`phi_inverse_heads`, `rpfbwt_endpoints`) are offline arbiters no route runs, so
they are built only with `XSA_BUILD_QUALIFIERS=1`; that build reports
`qualifiers=on` and they join the same verified bundle.

Pass the corpus as `corpus.bin` or `--input corpus.bin`, not both. It must be a nonempty regular file. Its writer must be finished. The builder reads it in place. `documents/seps.bin` is an XSEP v1 document map for those bytes; the map may cover a longer stream if the input is its prefix starting at byte zero. The last document ends at the input length. Document boundaries are never guessed from delimiter bytes. As in the existing v10 format, one of the 256 byte values must be unused so the alphabet has a code for END.

The byte builder has no full-raw prefix-length option: using a covering map
without staging an `N`-byte copy would require threading the prefix extent
through `pfp_parse`, the forward stream/context stages and range-native
receipts, which is deferred. Stage the `N`-byte raw prefix explicitly for
`xsa build`; the sidecar-free no-copy path for a full raw file plus a covering
map is `xsa token-build ... --corpus RAW --docs-map DIR --limit-bytes N`
(XSTK3 token-build only).

`-T DIR` (or `--scratch DIR`) selects an ordinary scratch directory (default: the directory holding `-o`, so the scratch and the product are one filesystem; `-v` journals its statvfs as `PFP_SCRATCH free= used= projected=`). `-j N` selects sort workers; the context and container workers also run during emission. Without `-j`, an ordinary raw build gives the prep stages their own bounded adaptive team (`groups = clamp(n / 6.25 MB, 1, 512)` capped at 32 and CPU affinity) while legacy adapters keep the historical 4-worker default; an explicit `-j` fixes one width for every stage. `-m SIZE` sets the sort-array budget (binary `K`, `M`, `G`, `T` suffixes), **not** a process RSS limit. It includes the raw mapping and sort arenas but not the other workers, index directories, trie or kernel page cache. `-m` is optional: the default is what the box can give at each stage's start - three quarters of `MemAvailable`, and of a cgroup `memory.max` when one exists - and an explicit size is an upper bound the stages respect. Use `-v` for diagnostics and phase times. Normally success is silent. Errors go to stderr and return nonzero. An existing output is not overwritten.

## Data path

1. `pfp_parse` makes one trigger scan. It names **overlapping** phrases by their finite contents and writes [dense lexical IDs in text order, dictionary references and the exact census](pfp-handoff.md). It does not copy the dictionary text. The rank stage takes this tape `P1` and returns one-based suffix ranks in original position order (END rank 0). When the [integer census](pfp-handoff.md#recursive-id-levels) warrants it, the builder parses whole IDs, sorts only the deepest tape with `stream_rank inverse`, then uses `pfp_lift` to induce ranks up through the levels. No level reads the raw text to sort ID suffixes. With `-v`, `PFP_CENSUS` reports the decision and `PFP_LEAF` identifies the tape actually sorted.
2. `pfp_rows` obtains byte starts by summing the tape's owned strides. Frequencies give each phrase's exact contiguous interval in parse rank order; its occurrences already follow successor rank. There is no second trigger scan. A count pass over **owned offsets of distinct phrases** sizes two-symbol root ranges; one distribution pass writes their compressed postings. Only an over-target prefix is decoded again: count its next digit, and redistribute its postings only if it splits. Pack adjacent occupied prefixes by exact descriptor counts. Order finite representatives within each final range. For equal representatives merge/select by the already known next parse ranks. Carry the incoming byte LCP at each group/range boundary. Output is one ordered pipe of `(position, adjacent LCP, predecessor)` with the virtual END; no on-disk byte suffix array, LCP column or global row merge.
3. The context worker uses those positions and the document map to build m20. It forwards the packets to the container writer. After sorter EOF it sends the encoded m20 and m15 down the same pipe. Pipe backpressure bounds how far stages can run ahead of each other.
4. The writer carries **one open BWT run** across packets. Its first LCP and minimum interior LCP feed the χ sweep; its head, tail and length feed the run samples and m1 encoder. It writes codec blocks into the output as they close. The χ bitmap is one bit per row; its low and high Elias–Fano streams are written directly into m5. Append the directories, m20 and m15 and close the v10 container. There are no piece/slice handoff files, PFCK fingerprint file, checkpoints or verifier processes. Member CRCs belong to the file format. There is **no output read-back** or reference-index input.

`-K/--bands K` (default 1; explicit `--shards N`, including `N=1`, selects the
legacy row/shard pipe) selects the legacy band-parallel route: the row producer
cuts the ordered stream into K contiguous rank groups on
the m1 block grid and writes each group's rows to its own file, ONE state-only
`--carry-prepass` replay of those files emits the state each band receives, each
band's group writer (`xsa_finish --from-rows --rows A:B`) then runs beside its own
context worker over the same rows, the K range-local context partials are merged
in band order, and `xsa_finish --assemble` rebuilds the one container from the
groups, their carries and that merged trailer. Each group ORs its χ witnesses
into one shared bitmap and only the group that ends the stream encodes m5 from
that bitmap's union, so the writers are a chain in band order while the context
workers all run from the start; the row groups must also be cut on the 1024-run
grid, which a stream too small to split refuses with numbers before any writer
starts.

The output is staged in its own parent directory and published with an atomic no-replace link only after all workers succeed. Ordinary exit, error, Ctrl-C and SIGTERM clean up private temporary directories. SIGKILL or power loss may leave `.xsa-pfp-*` / `.xsa-publish-*` directories; a reissued command adopts the stages its scratch journal proves, and `--no-resume` discards this build's journal and recorded stage outputs.

Scratch planning covers live phrase-naming runs, ancestor tapes/refs, child ranks, lift postings, the lower inverse, the histogram and the concurrent χ bitmap. The row producer closes and unlinks its consumed columns **before** allocating postings. There is a 64 KiB logical budget floor for small files. Filesystem metadata, allocation rounding and speculative allocation are filesystem-dependent. There is no mount, image, quota or promise that a logical byte count is a physical one. Disk-full is fatal.

**Reading the range journal.** A digit is END (0) or a byte (1..256); nine bits suffice at every corpus size. Seven such digits fit one `u64`, most significant first. When necessary the next word continues the same prefix. Lexicographic order on the word tuple is digit-string order: the most significant differing digit decides. The router implements that comparison by visiting parents in order, then their children in digit order. A range is a contiguous interval of these keys, so sorted ranges concatenate in order without a merge ([range decomposition](../lean/PfpRangeDecomp.lean)).

`PFP_RADIX max_depth_used` counts **digits**, including an END probe; `multiword_buckets` counts heavy seven-digit prefixes that needed a second word, not every later word of the same prefix. `PFP_RADIX_EXTEND` reports the parent mass, word transition (one-based) and outcome at the next digit. `max_bucket` is the largest final occupied prefix; `target` is the grant-derived packing target, not a promise that all packed ranges are the same size. `PFP_RADIX_NOTE` distinguishes identical complete keys from unexamined digits beyond the journal's unsigned depth limit. The latter would be a representation defect, not evidence of data equality.

**Current limits.** The deepest tape must fit the integer kernel. Each lift must fit its smaller occurrence tables, largest first-ID cell and paged sort/output workspace, and have scratch for its dictionary-offset postings. A shortened upper tape alone does not guarantee any of those, or a speedup. The row-view budget still includes the raw mapping and packed aligned-rank tables. A two-symbol cell (or a seven-symbol word) is not a minimum sort unit. At finite END an over-target group of identical representatives belongs to the successor-rank tie-break, not to further byte refinement. The row arena still needs its fixed workspace and the posting payload needs actual backing space. It does **not** fall back to a byte suffix sort or rescan all offsets for each range. Historical rolling runs through 10 GB measured a different producer and do not establish fit or speed for this version.

## Measured scaling

The construction phases scale with workers; the emission chain is the floor.
[Measured ladder and method](../gates/receipts/pfp-scale/): 100 MB in 58.4 s of
which 4.5 s is naming and 6.7 s row ordering; 1 GB naming 14.4 s and row ordering
102 s; 10 GB naming 168 s and rank 3.9 s for 318,164,488 phrases. Every published
product matched its earlier whole-v10 SHA.

Three mechanisms carry that: phrase occurrences are sorted on the first two
eight-byte words of their finite window (the exact comparator only breaks key
ties), the occurrence set is sorted in parallel chunks and merged into a second
buffer, and the input is mapped rather than read through a 4 KiB page cache.
Row ordering uses a 16-byte arena record — the eight bytes past the band's known
prefix, plus the packed dictionary code — which is the 16 bytes per descriptor
the planner already reserved.

What remains single-threaded is the row pipeline's two consumers: the m20 context
builder (about 202 s per GB) and the v10 writer (about 181 s per GB, of which 98 s
is the per-row loop and 56 s the χ sweep). At 10 GB they, not the sorter, set the
wall time. m20 and m15 are container members, not options.

For a repeat build with a trusted **whole-product** checksum, run `sha256sum -c expected.sha256` after success. The compact CLI regression is `python3 xsa/tests/build_pfp.py xsa/target/release/xsa`; it is not called during a build. [Qualification and clocks](../gates/receipts/pfp-levels/) distinguish a three-level build, a real prepared-tape lift at 96 MiB, and the ordinary 100 MB real v10 build at 320 MiB.
