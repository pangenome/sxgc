# Receipt: m11 sampled-SA stride, 1 GB fixture, both densities

**Date:** 2026-11-30 · **Container:** 1 GB Pile head (`ar-slice-1gb.txt`,
1,000,000,005 B, 230 distinct bytes) · **Docs map:** `pilemap100/` (superset
XSEP v1) · **Binary:** `xsa/target/release/xsa` (built 2026-11-30 16:13)

| build | `XSA_SA_STRIDE` | wall | container bytes | m11 stride | m11 samples | m11 bytes |
|---|---|---|---|---|---|---|
| `c1g-k10.sxi2` | 10 (1/1024) | 607.78 s | 803,777,136 | 10 | 359,411 | 2,875,304 |
| `c1g-k6.sxi2` | 6 (1/64) | 596.82 s | 846,906,392 | 6 | 5,750,568 | 46,004,560 |

Runs = 368,036,332. Index growth **+43,129,256 B = +5.4 %** — the predicted
~6 %. Build wall unchanged within noise (−1.8 %, i.e. the denser sampling is
not a build cost). Both builds need `-m 32G`: the `-m` default
`max(256 MiB, 2×input)` = 2 GB is refused by `pfp_rows`
("exact two-symbol cell needs 21246853 dictionary slots, have 3598068").

## G1 — superset identity: PASS

m11 layout `u64 stride, u64 count, count × u64` (verified against
`xsa_finish.cpp`'s assembler check, `b.size() == 16 + 8*cnt`). Since
1024/64 = 16, the stride-6 sample at index `16·i` must equal the stride-10
sample at index `i`:

```
k=10 samples 359,411   k=6 samples 5,750,568   ratio 16
compared 359,411 anchors; mismatches: 0
```

Every anchor of the old grid is reproduced byte-identically by the new one.

## G2 — located bytes are the corpus's bytes: PASS

`xsa trie-member sample <c> --text " the " --k 192 --corpus <slice>
--seed-report`, every reported `continuation_at` read back out of the corpus:

| stride | rows | verified | mismatched |
|---|---|---|---|
| 1/1024 | 192 | **192** | 0 |
| 1/64 | 192 | **192** | 0 |

The LF walk is exercised end to end; wrong stride arithmetic cannot survive it.

## G3 — walk accounting (§7.1/§7.4 currency): the point of the change

Same node (68901, depth 5, population 7,021,397), same container size:

| stride | mean LF steps | median | p95 |
|---|---|---|---|
| 1/1024 | **2,750** | 1,700 | 8,722 |
| 1/64 | **169** | 110 | 480 |
| ratio | **16.3×** | 15.5× | 18.2× |

Sample seed and mode are reported per call; the seed derives from the
container sha and the node (`SAMPLE_SEED` line), so the two containers draw
different samples by design — the *cost* is what is compared, not the rows.

Expected to be larger at scale: the pinned 100 GB container measured ~4,900
steps at 1/1024 with 31.4 G runs (vs 368 M here), so the 10 GB and 100 GB
ratios should approach the sampling ratio rather than the 16× seen here.

## G4 — an unsupported stride is refused by name: PASS

Patched copy `c1g-badstride.sxi2` (m11 stride field → 11):

```
xsa: error: m11 anchor stride 1/2048 (exponent 11) is not supported: this reader
  knows exponents 4..=10 (one anchor per 2^exponent run tails); the container
  declares its own and is never guessed at
```

Refusal, with the exponent and the supported range; no fallback.

## Adjacent finding (not this change)

`gates/stats_relax.sh` on the new 1 GB container: **S2, S3, S4 pass**
(branch counts, END branch, relax ascent, refusal above root); **S1 fails** —
`trie-stat` emits no `COST wall_s/core_s` line (§5.3/§7.1 reporting). Unrelated
to the stride, and a real gap: the cost line must exist for every operation.

## Not done

The pinned 100 GB container was **not** rebuilt — it is sha-bound into SAL-1…5
and the C14 chain. The 10 GB cost curve (both strides, one sitting) is the next
step and the gate on that decision.

## Reproduce

```sh
XSA_SA_STRIDE=10 xsa build --pfp ar-slice-1gb.txt --docs-map pilemap100 -T s10 -o c1g-k10.sxi2 -j 64 -m 32G
XSA_SA_STRIDE=6  xsa build --pfp ar-slice-1gb.txt --docs-map pilemap100 -T s6  -o c1g-k6.sxi2  -j 64 -m 32G
xsa trie-member sample c1g-k6.sxi2 --text " the " --k 192 --corpus ar-slice-1gb.txt --seed-report
```
