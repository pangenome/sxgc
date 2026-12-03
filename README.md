# sxgc — χ marks the fork

A **sequence compressor**: given raw bytes or an AGC genome archive, it builds one
self-contained suffixient-array (χ) index of the corpus in a single command.

Inputs and outputs:

- **Raw** — `xsa build --pfp corpus.bin --docs-map map/ -o index.sxi2`, where
  `corpus.bin` is a pure byte stream and `map/` holds `seps.bin`, an XSEP v1 file of
  document starts.
- **AGC archive** — `xsa build --agc yeast235.agc -o index.sxi2`. The adapter is
  Rust, no interpreter in the path; it writes the corpus, the document map and
  contig names, then enters the same `--pfp` path.
- **Output** — one container, SXI2 v10: the block-compressed run stream (m1 with
  its m12/m13 directories), locate anchors (m11), χ (m5), document starts (m15)
  and the context trie (m20). One format, one reader, no `--legacy` modes.

Run it on plain text (Pile-style corpora) or pangenomes — the bytes are the same
contract either way, so positions, ranges and matches land in the same
corpus-offset space for both. `-m` and `-T` are optional and discovered from the
machine; `--consumers N` parallelises emission (2.55× at 10 GB, measured); `--shards
N` is for resumability, not throughput.

## Install and build

The crate is not published; install from a checkout:

```sh
cargo install --path xsa --offline --locked
xsa --version      # version + git describe of that build
```

## What you can do with the index

```sh
xsa stats   index.sxi2                  # header, members, χ/r law check
xsa query   index.sxi2 "the "           # counts straight from mmap
xsa mem     index.sxi2 "the quick brown fox"   # maximal exact matches
xsa matches index.sxi2 --doc 42 --corpus corpus.bin
xsa read    index.sxi2 --node <token> --corpus corpus.bin
xsa branches index.sxi2 --contexts contexts.txt
xsa consult --container index.sxi2 --windows windows.jsonl --output rows.tsv
```

Run `xsa` with no arguments for the full command list.

## State of the build (measured)

- Byte-reproducible products: 100 MB `ee8d83b1…`, 1 GB `5aa10bac…`, 10 GB
  `5f133df3…`, **100 GB `312958d1…` (69.1 GB, built in 9 h)**, regenerated on every
  byte-touching change.
- The parse is **one pass** over the text, one access per page, at 0 spilled on
  100 GB with a 380 GiB grant.
- Ordering fills 32 lanes at ~2 % spread; the adaptive w-byte radix means
  `-m 256M` and `-m 2G` produce identical products.
- `--consumers 4`: **2.55× emission at 10 GB**, byte-identical, peak RSS flat
  (`gates/receipts/pfp-scale/consumers-10g.md`).
- The ordering spine, the recursion, END handling and the document accumulator's
  monoid laws are proved in `lean/` — no `sorry`, no new axioms.

Receipts for every claim live under `gates/receipts/`; the build and its design
notes are in [TAPE_VISION.md](TAPE_VISION.md) and
[docs/pfp-emission-speedups.md](docs/pfp-emission-speedups.md).
