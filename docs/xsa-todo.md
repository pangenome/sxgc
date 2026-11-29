# xsa — the open series

Written 2026-11-29 to be ploughed in order. Each item: what, where, the gate that
proves it, and the prediction it can be judged against. Anything that changes the
product must pass the rung pins (100 MB `e99fb40e…` 87,069,576 B; 1 GB
`afb6fb60…`; 10 GB `25598aca…`) and, where a member could move, the member
comparison against the preserved historical containers.

Baseline: 10 GB = **5,338.9 s** (raw→prepared 154.7 s, emission 5,182.1 s:
ordering 1,440.8, expansion 3,599.7). 97 % of the wall is emission.

## 1. Assemble band-parallel output into one container (product step)

`xsa_finish --assemble OUT GROUP...` applying the rules already proven
byte-identical in the gates: m1 payload concatenation with a prefix-summed
directory, m12/m13 concatenation with global run indices and the carried per-char
repairs, m5 from the shared bitmap union, m11/m15 concatenation, m20 structural
merge. Gate: assembling the two band containers from the 100 MB split reproduces
the single-chain product **byte for byte** (all members). Prediction: exact.

## 2. Wire the band-parallel path into `build_pfp.rs`

Prepass (per-band carries) → K `stream-context | xsa_finish --rows` chains →
`--assemble` → atomic publish. Gate: 100 MB and 1 GB pins; K=1 identical to
today. Prediction: at 10 GB, emission → ~1,900 s, wall ~2,100 s (2.5×).

## 3. Ordering: chunk sort + two-buffer merge inside one job

`finite_emit64.hpp`: per-lane chunk sort and `std::merge` ping-pong (never
`std::inplace_merge`, which is pathological above ~10 M records — see the
rejected receipt). Gate: 10 GB members identical; ordering wall down. Prediction:
1,440.8 s → ~400 s.

## 4. Separate the sort grant from the scratch cap

`build_pfp.rs` + `pfp/parse.cpp` + `pfp/io.hpp`: `-m` prices only RESIDENT
structures (key pages, IdPage slab, fan-in buffers); spilled runs are charged to
the scratch cap. Gate: `-j 4 -m 320M` and `-j 8 -m 320M` pass with the pin and
sampled scratch ≤ 2 N; a genuine no-fit still refuses at start with numbers.
Prediction: 320M spills more and passes in ~100 s.

## 5. `Source` trait, flat implementation first

`len()`, `read_at()` (bounded block cache), `stream()`, `docs()`. Refactor
`pfp_parse` and `pfp_rows` onto it; flat files are the first implementation.
Gate: all pins unchanged. No behaviour change by construction.

## 6. Adapters: `xsa corpus --fasta|--fastq IN --out DIR`

Emit `corpus.bin` + `seps.bin` (XSEP), the pair the core already consumes. Gate: a
FASTA/FASTQ fixture built end to end, product opens and queries.

## 7. Compressed sources: zstd, BGZF, gzip

zstd (frames + index) and BGZF (virtual offsets) support `read_at`; gzip is
streaming-only and must REFUSE the random-access phases with numbers rather than
materialise. Gate: same corpus through each source gives the same product SHA as
the flat file; measure the random-access penalty at 100 MB and 1 GB.

## 8. AGC via the vendored `ragc` crate

Documents are intrinsic (one segment per document), so no sidecar. Gate: a small
AGC archive through the core; docs match the archive's segment boundaries.

## 9. Trim the m20 accumulator

A half-range partial was 3.18 GB at 100 MB, which does not scale to K bands at
10 GB under 2 N. Trim (HLL + MG only for overflow nodes) or merge incrementally.
Gate: K=4 at 1 GB fits and reproduces m20 byte-identically.

## 10. Dead references

With the genomic route gone, remove the remaining mentions and any packaging of
`pfp++`, `rpfbwt`, `agc2flat`, `slim_dump`, `sxi_write`; keep the vendored
sources and archives (offline build + future `ragc` adapter).

## Standing debt

- 100 GB rung (running; first product from the prefix-free builder).
- `gates/*.py` are qualification harnesses, never shipped; keep for
  reproducibility.
