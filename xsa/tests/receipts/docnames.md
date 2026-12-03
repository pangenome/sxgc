# A6 — optional SXI2 m16 document names

Base: `89820fdd`. This is a product-identity check, not a speed or IO
qualification. The build joins metadata **after** the native writer closes the
unpublished index. It scans indexed TSV records (never sorts them); it neither
changes the parse, suffix order or row stream, nor reads the old member payloads
to repack them. The only new directory entry is ID/codec 16, next to m15 by ID.

## (a) Nameless raw route — two fresh builds checked; 10 GB not run

Fresh scratch in the names worktree on the output filesystem. No `names.tsv` in
either map; no RSS/swap limit imposed. `-m` below is a sort grant, not an RSS
measurement. The following are the final writer (`3b4e6b28`), before the later
query-only positional response change. Each SHA was also checked with
`sha256sum` on the published file. No prior stage adopted.

| Input bytes | Cores; options | Raw to prepared | Emit phase | Product bytes | SHA-256 |
|---:|---|---:|---:|---:|---|
| 100000503 | 44–51; `-j 8 -m 1G --shards 1` | 2.612 s | 41.904 s | 91598584 | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` |
| 1000000665 | 52–63; `-j 8 -m 48G --shards 1 --consumers 4` | 24.992 s | 244.073 s | 846903896 | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` |

Command: `xsa build --pfp DIR/raw --docs-map DIR/map -T FRESH -o NEW -v` with
the options above. `DIR` under `/mnt/nvme2n1/erikg/TAPEREADER/sandbox` was
`real-v10-map100-S4bZm0/inputs` or `rolling-build-1g-U4MRhu/in` respectively.
The 10 GB pin `5f133df3…` was **not rebuilt**: the recorded parallel arm alone
needed 2,592.60 s on 32 cores, longer than the entire 28-minute task wall.
Neither the reserved 100 GB certification inputs nor production yeast were used.

## (b)–(e) Additivity, query, refusal

`dataset_lane.py`: for `10.txt`, `2.txt`, `a.txt`, stats reports
`member=16 count=3 bytes=56`. A separate Python decoder checks every length and
name byte, as well as zero padding. The first 32 header bytes, flags/reserved,
every base directory entry and every byte from the header end to the old
directory are identical. Growth is exactly 56 bytes + one 40-byte directory
entry. `--dataset` reproduces the named product.

- Named SHA-256: `155145946c328ff7857552a4e91feab5873f821accd6014afc57184a122deea3`
- Nameless SHA-256: `1a19fdf5a187e48c6ec92879b808ad07b1efbdb7d9b4ea44401d80529c26dddd`
- Matches: `location=2.txt:0` vs `location=doc 1, +0`.
- Tampering both m16 counts to 2 and repairing all CRCs still fails in query
  and stats: `m16 names count 2 (directory 2) disagrees with m15 document count 3 (directory 3)`.
  A two-name TSV for three documents also fails **before publication**; the old
  published hard link stays intact.
- `docnames_query.py`: real cursor token, nonzero document base, `read`,
  `project`, sampled rows, `top_name`, non-UTF-8 filenames, JSON numeric IDs in
  `mem`/`seeds`/`fanout`, positional triples with aligned names. No corpus
  sidecars are required just to name an m15 coordinate.
- Additional 64,000-byte local fixture: ordinary and two-shard named builds
  both yielded `852542a46aeb13db9b3bb4e5e11f359b256701f3755371065f03e119227385b9`.

## (f) Reproduction

Built with `cargo build --release --offline --locked -j 8 --manifest-path xsa/Cargo.toml`.
On cores within 44–63, with `BIN=xsa/target/release/xsa`:

```
python3 xsa/tests/dataset_lane.py "$BIN"
python3 xsa/tests/docnames_query.py "$BIN"
python3 xsa/tests/build_pfp.py "$BIN"
python3 xsa/tests/test_durable_piece.py
python3 xsa/tests/build_agc.py "$BIN"
```

All passed, including five durable-publication tests. Four m15 Rust tests
also passed. `build_agc.py` pins the **two-contig test archive**, not yeast235.
The independently flattened nameless control keeps the old SHA-256
`db1275738f3fbd7124ec0780f94e99609350f85b9eb11faeddd136f7b2118de7`;
adding the two FASTA names to that control produces exactly the new direct
AGC product `e793a5137bf788b1cd4c5b75c8b64375c59797390de63ea08c22d598de01ac76`.
The change of the named fixture pin is explicit in `6a7c4b6c`.
