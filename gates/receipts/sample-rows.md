# sample-rows — systematic positions for arbitrary byte contexts

## Request

`4d58aa68c4e0ebba4f97feae7640aa40766011e55a9c1301e518ecc8a9fa9af4`
asked for the existing `places --sample K` schedule exposed as row
positions with absolute corpus offsets, optional document ids and
continuation bytes, without materializing a large occurrence interval.

## Implementation

- `xsa sample-rows` is a separate command; `places` output is unchanged.
- The interval search is the same arbitrary-pattern BWT path used by
  `places`/`query --count`; it is not the depth-limited m20 trie.
- Schedule: `K_eff=min(K,N)`, rows `lo + floor(i*N/K_eff)` for
  `i=0..K_eff-1`.
- Each selected row is located independently (`m11 anchor + LF`) and
  reported with `lf_steps`; no interval position vector is materialized.
- Optional m15 / XSEP document starts supply docid, start-in-doc, and
  the document end needed for boundary-safe continuation bytes.
- `--corpus --bytes` reads only the selected continuations and uses the
  same post-context, no-cross-boundary semantics as `read`.
- `--jsonl` is accepted; JSONL is the only output contract.

Sources: `xsa/src/places.rs`, `xsa/src/main.rs`; test
`xsa/tests/sample_rows.py`; contract `docs/sample-rows.md`.

## Verification (this lane)

```sh
cd xsa && cargo build --release --locked --offline
python3 xsa/tests/sample_rows.py ./xsa/target/release/xsa
python3 xsa/tests/places.py ./xsa/target/release/xsa
python3 xsa/tests/mem_serve.py ./xsa/target/release/xsa
python3 xsa/tests/build_pfp.py ./xsa/target/release/xsa
python3 xsa/tests/identity.py ./xsa/target/release/xsa
```

All passed. The new test builds a tiny indexed corpus with m15 and an
independent suffix-array oracle, then checks:

- a 16-byte context (beyond m20 depth 8) with N=5 and K=4:
  rows `lo + floor(i*5/4)`, exact absolute positions and LF-step fields;
- docid/start-in-doc and exact console continuation bytes at document
  interiors and at the document tail;
- K>N and K=N returning every occurrence in exact row order;
- a context physically spanning a document boundary: absolute position
  is reported, but continuation bytes are refused/empty with
  `crossing_document_boundary=true`;
- records format, absent context (`N=K_eff=0`), positions-only mode,
  deterministic byte-identical output across invocations, and error arms
  for `--k 0`, missing `--k`, and `--bytes` without `--corpus`.

## Limits (explicit)

- Systematic row sampling is not randomized sampling and is not a uniform
  sample over corpus byte positions.
- When K_eff<N it does not give the exact full-interval continuation or
  token histogram. Exact positions/bytes are available for the K_eff
  sampled occurrences; population weighting belongs to the caller.
- This is a one-shot JSONL command. No serve protocol, no histogram or
  normalization, and no tokenizer semantics are provided here.

## Serve wrapper

`xsa sample-rows --serve --container C [--docs-map DIR] [--corpus FILE]`
uses the same interval search and systematic row schedule in a persistent
length-prefixed binary protocol (see `docs/sample-rows.md`). One process can
answer many frames; one frame can carry many contexts with per-context K and
continuation length. No runtime Python is involved.

`xsa/tests/sample_rows.py` starts a server, sends multiple frames in one
process, checks exact absolute positions and continuation bytes against the
same independent suffix-array oracle as the one-shot command, verifies reuse
across frames, and checks per-context error status plus no-corpus behavior.

```
python3 xsa/tests/sample_rows.py ./xsa/target/release/xsa
# includes serve startup/reuse/frames; final line:
sample-rows: exact systematic row positions, absolute offsets, doc ids, continuations, boundary refusal, format/errors passed
```

The serve response is binary, not JSONL; context bytes are never echoed.
The same non-uniform/non-exact-histogram caveats apply to every frame.
