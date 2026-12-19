# sxgc — χ marks the fork

A **sequence compressor**: given raw bytes, a directory of files, or an AGC genome
archive, it builds in one command a suffixient-array (χ) index — the rows that
decide every maximal exact match — as one self-contained container.

## Install

Linux x86_64, with a Rust toolchain, a C++ toolchain and Python 3 — the build
compiles bundled native stages from the sources shipped in the repo. One line,
from a checkout:

```sh
cargo install --path xsa --offline --locked
xsa --version      # build, source and bundle identity
```

or without a checkout: `cargo install --git https://github.com/pangenome/sxgc --path xsa --locked`.
The crate is **not on crates.io** (a sibling-path dependency blocks `cargo package`;
see `xsa/INSTALL.md` for the vendoring and packaging details).

### Know which binary you are running

```sh
xsa version --json                    # or: xsa --version (human-readable)
xsa install --versioned ~/.cargo/bin   # never replaces xsa or an existing version
xsa build raw.bin --docs-map map/ -o index.sxi2 -v   # PFP is the default route; --pfp is accepted for compatibility
```

The installed name `xsa-<sha12>` uses the **build commit** (first 12 digits,
source digest if Git was unavailable). Its `.manifest.sha256` sidecar is the
embedded JSON manifest: `sha256sum` of the sidecar equals `version --json`'s
`bundle`, not the filename suffix. The build journal records `XSA_IDENTITY`.
In a checkout, `XSA_STALE_SOURCE_REFUSED` names both the embedded and checkout
source digests. For an intentionally historical build only, pass
`--allow-stale-source` or set `XSA_ALLOW_STALE_SOURCE=1`; the journal records
`XSA_STALE_ACCEPTED`. This never bypasses a missing capability: e.g.
`XSA_FEATURE_REFUSED --pfp: this binary predates naming=msd_radix`.

## Inputs — one command, five routes

| route | command | documents |
|---|---|---|
| single file | `xsa build --input novel.txt -o i.sxi2` | the whole file is one document |
| directory | `xsa build --input dir/ -o i.sxi2` | one document per file, concatenated in ascending file-name byte order; names are the filenames |
| dataset dir | `xsa build --dataset d/ -o i.sxi2` | the canonical form: `corpus.bin` + `seps.bin` (XSEP v1 starts) + `names.tsv` + `MANIFEST.json`; a manifest that disagrees with its files is refused quoting both shas |
| raw + map | `xsa build raw.bin --docs-map map/ -o i.sxi2` | the explicit raw contract (PFP default; `--pfp` accepted) — unchanged, and the reference for every other route |
| AGC archive | `xsa build --agc pangenome.agc -o i.sxi2` | the adapter decodes to corpus + map + contig names in scratch, then enters the same path; verified end-to-end byte-identical |

Every route produces the same container; byte-identity gates hold each one to the
raw contract. Names, when present, ride into the container and queries answer
`chrIII:91233` instead of `doc 4182, +91233`.

**Not yet**: JSONL, FASTA/FASTQ (refused by name — never sniffed), compressed
inputs. Plain bytes are always the default interpretation.

`-m` and `-T` are optional and discovered from the machine. A killed build
resumes: the journal adopts banked columns on reissue. The ordinary
single-stream build is the compiled range-native boundary-fragment fast stack
unconditionally (one-expansion grid/chi, compressed chi chunks, parallel Route
refine with lookahead L=128 and W48 encode read staging, W49 bounded Wires|Run
overlap and parallel grid certificate, paged Route directory/construction, and
W46 wide-lane accounting) with no environment flag or `--pfp` needed; worker/lane
width adapts with corpus size and CPU affinity up to 256, and the target
request is capacity-clamped to the W47 geometry. The legacy row pipe is
retired for raw builds (`--shards`/`--scanners`/`--consumers`,
`--range-summaries`, `--naming=typed`, explicit `XSA_M20_LOOKUPS` refuse by
name); only the `--agc`/`--dataset`/`--input FILE|DIR` compatibility adapters
materialize a non-raw dataset and enter the remaining row path. There is no
`XSA_BUILD_RANGE_FRAGMENTS=0` opt-out.

## The output — one container

A single SXI2 v10 file: the block-compressed run stream (m1 with its m12/m13
directories), locate anchors (m11), χ (m5), document starts (m15), document
names (m16, when the input had names), the context trie (m20), and the LCP over
runs (m14 — opt-in, omitted by default; `lcp-verify` requires it). One format,
one reader, no `--legacy` modes: any other file is refused by name with the
rebuild instruction. Positions, ranges and matches land in the same
corpus-offset space for text and pangenomes alike.

The container stores **no text**: counting and matching need nothing else, and
commands that print bytes (`read`, `matches`, …) take `--corpus FILE` and refuse
by name without it.

If you key anything by **citation string**, read
[docs/citation-keys-are-not-identifiers.md](docs/citation-keys-are-not-identifiers.md)
first: ~7 % of citation keys in a real case-law table are ambiguous by
construction and ~19 % of what opinions cite is absent from a table-shaped
index, so recall and single-answer resolution have hard bounds that no naming
work moves.

## What you can do with it

```sh
xsa query   index.sxi2 "the "                # counts straight from mmap
xsa mem     index.sxi2 "the quick brown fox" # maximal exact matches
xsa matches index.sxi2 --doc 42 --corpus c.bin
xsa read    index.sxi2 --node <token> --corpus c.bin
xsa stats   --sxi index.sxi2                   # header, members, χ/r law check
```

[`bridge`](docs/bridge.md) finds the longest prefix starting at a corpus offset
with a witness outside a specified document. Its row-budgeted result explicitly
distinguishes a verified partial witness from an exact maximum.

The rest of the surface: `project` (occurrences restricted to a document set),
`branches`, `trie-member sample` (uniform reproducible samples from a node),
`seeds` and `fanout` (adaptive seeding and rarity-weighted scoring),
`tags` (first-appearance attribution), `sxi-info`, and `consult` (bounded-memory
streaming extraction, resumable — see `CONSULT.md`). `corpus --wikipedia` /
`--pile-map` prepare inputs from their native sources.

**Serve modes** (`mem --serve`, `seeds --serve`, `branches --serve`): the index is
opened once, then u32-length-prefixed byte frames flow on stdin and results on
stdout — for streaming service use, no argv-per-query ceremony.

Verification: `lcp-verify` (the correctness gate — every sampled run's stored LCP
against a brute-force LCE over the corpus), `lcp --audit`, `docstarts verify`,
and the `BUILD_BUNDLE` manifest line naming exactly what any binary bundled.

## State of the build (measured)

- Byte-reproducible products: 100 MB `ee8d83b1…`, 1 GB `5aa10bac…`, 10 GB
  `5f133df3…`, **100 GB `312958d1…` (69.1 GB, built in 9 h, certified)**, and
  yeast235 `921f20cf…` — regenerated on every byte-touching change.
- The parse is **one pass** over the text, one access per page, 0 spilled on
  100 GB with a 380 GiB grant.
- `-m 256M` and `-m 2G` produce identical products (adaptive radix).
- `--consumers 4`: **2.55× emission at 10 GB**, byte-identical, peak RSS flat
  (`gates/receipts/pfp-scale/consumers-10g.md`).
- The ordering spine, the recursion, END handling and the document accumulator's
  monoid laws are proved in `lean/` — no `sorry`, no new axioms.

Receipts for every claim live under `gates/receipts/`; the design is in
[TAPE_VISION.md](TAPE_VISION.md) and [docs/pfp-emission-speedups.md](docs/pfp-emission-speedups.md).
Run `xsa` with no arguments for the full command list — and the binary carries
its own documentation, embedded from the tree it was built from: `xsa readme`
and `xsa algorithm`.
