# THE SEQUENTIAL-ACCESS LAW

**Adopted 2026-12-10. This is a law of the abstract machine, not of one
host.** Every phase of `xsa build` and every structure the container
carries must be touched in its **storage order**, or it pays random-page
costs that grow with the working set and eventually make the phase
infeasible.

## The law

> A structure touched in an order that is not its storage order costs
> **~0.6 ms per 4 KiB page** at scale, regardless of sequential
> bandwidth. A phase that can scan sequentially costs its bytes divided
> by bandwidth. The difference is one to two orders of magnitude, and it
> is the difference between hours and days at the Pile.

## Measured evidence (this repo, 2026-12-09/10)

| observation | number |
|---|---|
| random bit-RMW into a bitmap (χ witness placement) | 5.8 ns @8 MB · 71 ns @128 MB · 492 ns @1.25 GB · 1,349 ns @4 GB |
| χ witness gather, 100 GB build | **23.8 M pages = forward RAW page fills, NOT random faults** (audit-A correction, 2026-12-10); the permuted accesses are the `phrases.ref` lookups (41.7 B), the `at[]` offset probes (27 B) and the lexical-slot destination writes (27 B across 324.5 M pages), 14,788 s total |
| χ bitmap in a 100 GB build (baseline) | n/8 = 12.5 GB, one random RMW per row, ~2.1 µs/row |
| container build share of the 100 GB wall | 89–93 % at every scale measured |
| naming sort share of the same wall | 0.8–1.5 % |

The two largest single costs ever measured in this pipeline — the vocab
gather and the χ witness bitmap — are both *paged random access*, not
compute and not sequential bandwidth. The phases that scan
sequentially (parse, BWT runs, docstarts, anchors, run samples) are
cheap and stay cheap as the corpus grows.

## How to recognise a violation

1. The structure is indexed by something other than the order the stage
   visits rows/records: **text position while rows arrive in rank
   order**; offsets in lexical-ID order while they live at scattered
   file offsets; hash lookups into a file.
2. Its size grows with the corpus while the access order stays
   permuted: bitmap `n/8`, vocab `~1.36 × RAW`, anchors per run/64.
3. Cost per unit grows with the working set: ns/touch tracks the
   bitmap-size curve above rather than staying flat.
4. The journal shows a large time in a stage whose record count is
   small (`PFP_VOCAB_GATHER pages=23.8M`), or a per-row cost that rises
   between rungs (222 ns/row at 1 GB → ~2.1 µs/row at 100 GB).

## The replacements (all byte-identical by construction)

| shape | where | why it is sequential |
|---|---|---|
| **range buckets** | a set of positions/offsets that must be output sorted | append to bucket *i* by storage range, then sort each bucket in RAM and emit in order: writes are sequential, reads are sequential, output is the same sorted stream |
| **two-pass by storage order** | gather by arbitrary offsets (vocab) | pass 1 scans the source sequentially and records (target slot, source offset); pass 2 walks targets in slot order — or invert it: scan source once writing to bucketed targets |
| **sort-then-scan** | any permuted join | materialise (key, value) spool, external-sort it by target address, then write the destination sequentially |
| **chunked explicit IO** | any pass over a non-resident extent | pread/pwrite in MiB blocks, depth-first so each record is fetched once (measured: 2.83× over page-granular mmap, one read + one write per record) |

Every replacement must pass the **byte-identity gate**: the same
container sha as the pin, compared as members (m5 bytes, not just the
container), before it is considered correct.

## Standing rule

No stage may be promoted, no default changed, and no "faster" claim
accepted unless the audit for this law has been run on it: **what
structure does it touch, in what order, and what is the page-touch
count at Pile scale?** The answer goes in the receipt.

Note: the vocab gather figure above is the 100 GB rung of 2026-12-10
(`build --pfp: vocab 14787.717s`, `PFP_VOCAB_GATHER k=2062573925
bytes=117967420633 pages=23775499`).
