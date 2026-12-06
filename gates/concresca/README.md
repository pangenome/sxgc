# Reproducing the sentinel-symbol impostor (30 GB)

Companion to the defect report. On a 30 GB English-text corpus, `xsa build --tape` completes
all four phases and `xsa_finish` refuses the product: runs carrying the sentinel symbol
(c=0) appear at interior SA positions, always as `len=1, head==tail` singletons. The same
corpus's 200 MB prefix passes end to end.

## Files

- `instrumentation.patch` — our whole diff against `ca070091` (four local commits plus one
  uncommitted change; `instrumentation-commits.txt` lists them). `git apply` it on `ca070091`
  or on main `ef74ed44` (which is `ca070091` plus one receipt; no source differs). It adds:
  `SENTINEL_DIAG` in `xsa_finish.cpp` (on the invariant failure, prints the offending run, the
  sentinel row count and a ring of the 9 preceding runs; impostors are counted as they come,
  fatal above 4096; the production refusal `pf_check(sentinelRows == 1)` is untouched); the
  window-cap planner fix (position window planned in record bytes); and the one-byte run-up
  margin at 4 MB chunk starts in the window/slice sweep of `scatter_sort.cpp` (a real
  out-of-bounds read, `q[-1]` at `j==0, base>0`; not the dominant source of impostors).
- `launch-cal.sh` — the build command we ran. Paths are ours; change four.
- `build_docs_map_30g.py`, `build_docs_map_200m.py` — build the docs-map sidecar pair
  (`.starts` XCS2 + `.docs` XPM1) for the corpus by one sequential scan (numpy). Three
  constants at the top are ours.
- `extract_full.py` — how the corpus itself was built from the source.

## 1. The input

- `corpus-30g.txt`: the first 30,000,000,000 bytes of our 126.83 GB US case-law text
  (`head -c 30000000000 corpus-full.txt`). Plain printable text, `0x1E` between documents, no
  trailing separator, no `0x00` and no `0xFF` anywhere (full scans, count 0 for both).
- `corpus-200m.txt`: the first 200,000,000 bytes. The control: it passes.
- Source: Free Law Project's CourtListener bulk dump, `opinions-full.csv.bz2`
  (55,252,643,429 bytes), read by `extract_full.py` (plain_text, else tag-stripped
  html_with_citations; 0x1E separators; MIN_LEN 200; 5 MB per doc; no size stop). The dump
  is theirs to serve: register at CourtListener and take it from them. Rebuilding gives our
  file only from the same dump; the exact files are ours to send you by the route you name.

## 2. The build

```bash
python build_docs_map_30g.py            # -> v2/corpus-30g.starts + v2/corpus-30g.docs
./xsa build --tape --input corpus-30g.txt --scratch <dir> \
  --threads 22 --memory-gb 16 --docs-map v2/corpus-30g
```

Our binary: `xsa 0.1.0`, built from `8fa4f7e2` (dirty: the `xsa_finish` change), release,
`CXXFLAGS=-Wno-template-body`. Your flags differ (`--pfp`, `-j 32 --consumers 8 -m 380G`);
see "not isolated" below.

## 3. What we saw

- Stock code (our first run, before the diagnostics): `FATAL xsa_finish: the sentinel symbol
  appears off the SA-zero singleton row` at band 1, run `c=0 len=1 head=tail=26928306781`.
- Instrumented run (`new-v2.log`, 30 GB): all four phases complete; the finisher counts
  impostors and goes fatal past 4096, printing the ring. Its last lines:

  ```
    diag[-4] c=32 len=9 head=21588390057 tail=14277789253
    diag[-3] c=46 len=1 head=18531836306 tail=18531836306
    diag[-2] c=32 len=2 head=21692134761 tail=17161199077
    diag[-1] c=0 len=1 head=29999970110 tail=29999970110
  FATAL xsa_finish: the sentinel symbol appears off the SA-zero singleton row (over 4096 impostors)
  ```

- The census we quoted (621 records `c=0, len=1, head==tail` across the 835 piece files
  `merged/frag.pieces/p-*-0`, none in pieces 0–128, three populations of head values) came
  from decoding those pieces with an ad-hoc reader that is not in this package; your own
  piece tooling gives the same selection rule.
- 200 MB prefix: passes in default cache mode and with the page pool forced
  (`CROSS_POOL_SLOTS=262144` → `ENDPOINT_STREAM_PASS sentinel_rows=1`).
- Mostly deterministic: after the chunk-start fix the near-end impostors stayed at
  byte-identical positions across runs; one (`head≈26.9e9`) vanished.

## 4. Not isolated

Corpus (legal text against Pile), `--tape` against `--pfp`, and the memory dial (`-m 60G`
and `380G` against our `--memory-gb 8` and `16`). Your full-Pile run on main head is the free
experiment on the first.
