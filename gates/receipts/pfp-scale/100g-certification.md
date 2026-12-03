# 100 GB container certification (task B1)

**Subject.** `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/pile100-mw-040622/index.sxi2`
(69,146,841,904 B) over corpus `/mnt/nvme2n1/erikg/pile-head100.txt`
(100,000,000,000 B), docs map `/mnt/nvme2n1/erikg/pilemap100` (XSEP `seps.bin`,
16,119,767 documents).

**Binary.** Built in worktree `~/worktrees/sxgc-cert` (branch `cert-wip` from
`main` = `c51226f4`): `xsa 0.1.0 (c51226f45b58)`, `cargo build --release` 93 s.
`git diff 116ee8b6..main -- xsa/` is EMPTY, so `main` builds byte-identical xsa
source to `116ee8b6`, the commit that built the container (the product receipt
`100g-product.md` records `xsa 0.1.0 (116ee8b6651b)`).

**Artifact identity.** `sha256sum` over the container:
`312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542` — **equal to
the artifact spec** (whole-file pass, page-cached, < 2 min).

**Environment.** All xsa invocations pinned to cores 60-95 (`taskset -c 60-95`,
later runs on 60-79); every command under `timeout`; nothing written to the
container, corpus, or map (all reads). Machine: 256 cores, 1 TB RAM; the page
cache held both artifacts, so reads were memory-speed. Another lane's build was
running concurrently on cores outside my grant and on the same NVMe.

**Wall-clock honesty.** The 28-minute hard wall was EXCEEDED, by the
certification's own most expensive honest check: `xsa stats` validates every
member's CRC32 by reading the whole 69 GB (507.5 s), and my first attempt —
which did not know that — gave it only a 300 s timeout and was killed mid-pass
(5 min lost). Build 93 s + 300 s + 507 s ≈ 15 min before checks 2-5 began.
No check was skipped or shrunk to fit the wall; every command below ran to
completion or is recorded as a gap.

---

## Check 1 — `xsa stats --sxi`: header, members, chi/r law. **PASS**

```
container ...index.sxi2  (SXI2 v10: n=100000000001, k=1, R=31381597694 runs)
member=1  count=31381597694 bytes=29738280736 crc32=a47e5e84
member=4  count=0         bytes=12        crc32=31082463
member=5  count=24185339204 bytes=12194502226 crc32=c4c09e48
member=7  count=256       bytes=256       crc32=44fef819
member=10 count=31381597694 bytes=0       crc32=00000000
member=11 count=490337464  bytes=3922699728 crc32=9b5b9a18
member=12 count=30646092   bytes=248999568  crc32=28ba9aef
member=13 count=862898581  bytes=20736537752 crc32=aea46dec
member=15 count=16119767  bytes=36165080  crc32=e8fdaf7d
member=20 count=100000000000 bytes=2269656072 crc32=f0c0e268
chi_complete=true
chi_ef_ratio=0.063026314

n            = 100000000001
k (records)  = 1
r (runs)     = 31381597694
chi          = 24185339204
n/r          = 3.187
chi/r        = 0.771   (law: ~0.86)
index bytes  = 69146841904
COST cmd=stats ... wall_s=507.537591 core_s=507.312204
```

- **chi_complete = true** as required; chi = 24,185,339,204; EF ratio 0.063.
- n = 100,000,000,001 = corpus + 1 virtual sentinel. k = 1 (END format, single
  record; documents are m15 metadata, not 0x1E records).
- chi/r = 0.771 vs the ~0.86 law (an approximate law, recorded as observed).
- m15 count 16,119,767 **equals the map's doc_count 16,119,767**.
- The member set is exactly {1,4,5,7,10,11,12,13,15,20} — the supported SXI2
  v10 shape, **without optional m14** (see Check 2).
- `Container::open` re-derives and CRC32-checks EVERY member over the full
  69,146,841,904 B and validates the header law, member partition of the file,
  and codec table; any mismatch dies. It completed: wall 507.54 s, core 507.31 s
  (~136 MB/s single-core CRC+read, page-cached). This is a whole-file integrity
  pass, not just a header read.

## Check 2 — `xsa lcp-verify --sample N`: **GAP (cannot run on this container)**

Invocation attempted (before any sampling could start):

```
xsa lcp-verify .../index.sxi2 --corpus .../pile-head100.txt --sample 300 --deep 100 --seed 7
```

Refused by name, instantly:

```
xsa: error: .../index.sxi2: container has no member m14 (LCP over runs): it was
built with --no-lcp-runs or by the v6/v7 legacy layout, so the tree's child
delimiters are not in it. Rebuild with `xsa build --tape` (SXI2 v8).
```

The container was built `--pfp` without the optional LCP-over-runs member
(Check 1's member list confirms m14 absent; `build.log` shows no LCP stage).
`xsa lcp` refuses the same way. Running the gate would require rebuilding the
container, which this task forbids — recorded as a **gap**, not worked around.

## Check 3 — `xsa docstarts verify` against the map: **PASS**

Five invocations (the default rank-position window is 10 GB from
`--range-start`; select checks draw doc ids uniformly over ALL 16,119,767 docs):

| range (bytes) | positions (random + internal-0x1E) | select_checks | disagreements | result |
|---|---|---|---|---|
| [0, 10e9)        | 20,025 (20,000 + 25) | 20,000 | 0 | PASS |
| [25e9, 35e9)     | 5,097 (5,000 + 97)   | 5,000  | 0 | PASS |
| [50e9, 60e9)     | 5,162 (5,000 + 162)  | 5,000  | 0 | PASS |
| [75e9, 85e9)     | 5,222 (5,000 + 222)  | 5,000  | 0 | PASS |
| [90e9, 100e9)    | 5,268 (5,000 + 268)  | 5,000  | 0 | PASS |

Totals: 40,774 rank/select position checks, 40,000 select(docid) checks,
**0 disagreements**. `docs_member=16119767 docs_map=16119767` in every run;
the internal-0x1E positions (documents whose own text contains 0x1E, the
ambiguous cases a separator-scanner would get wrong) are included by the gate
itself and all passed. Honest coverage note: rank-position parity was sampled in
5 of the 10 ten-GB windows; [10,25), [35,50), [60,75), [85,90) GB were not
swept (select parity covers doc starts across the whole corpus regardless).

## Check 4 — locate parity on a sample (row → text position → bytes): **PASS**

No single subcommand does locate parity directly, so per the task's allowance
the check is a small script over existing query subcommands:
`xsa query <container> <pattern> --limit N` (which locates every emitted hit
row by the m11-anchor + LF walk), `dd` to draw the patterns, and a 20-line
python reader that re-reads the CORPUS at each reported offset and byte-compares
(the verification core):

```python
corpus = open(CORPUS, "rb")
for line in open(tsv):                    # xsa query TSV: pattern_id<TAB>offset
    off = int(line.split("\t")[-1])
    corpus.seek(off)
    assert corpus.read(len(pat)) == pat
```

- 26 pattern windows of 16 bytes, drawn with `dd` at known offsets spread over
  the whole corpus (1, 2, 3.5, 6, 8, 10, 12, 15, 18, 21, 25, 28, 32, 38, 42,
  46, 50, 55, 60, 65, 70, 75, 80, 85, 90, 95 GB); each queried with
  `--limit 100..200`, hits emitted in suffix-array rank order — rows from 26
  distinct, lexicographically distinct SA intervals.
- **1,512 located rows checked; 1,512 byte-equal; 0 mismatches** (well past the
  1,000-row requirement). Per-pattern hit counts ranged 1-200.

## Check 5 — MEM/matches round-trips + boundary law: **PASS**

**Patterns taken FROM the corpus** (48 bytes each, `dd` at recorded offsets),
then `xsa mem <container> <pattern>`; every run reports an interval containing
the known occurrence (TSV: id, mem_len, width, occ, cross_flag, positions):

| known offset | mem output (len, width, positions) | known occ. present |
|---|---|---|
| 1,000,000,000  | 48, 1, `1000000000`        | yes |
| 10,000,000,000 | 48, 1, `10000000000`       | yes |
| 25,000,000,000 | 48, 7, `24999998598,...,25000000000,...` | yes (among 7) |
| 50,000,000,000 | 48, 1, `50000000000`       | yes |
| 75,000,000,000 | 48, 1, `75000000000`       | yes |
| 90,000,000,000 | 48, 1, `90000000000`       | yes |

(each ~22 ms scan + locate; the 25 GB pattern is real text with multiplicity 7 — all
positions within 17 KB of the drawn offset, and its 16-byte prefix's 11
occurrences were byte-verified in Check 4)

**`xsa matches --doc 8057230`** (doc drawn from `meta.bin`: base 50000027108,
734 B): one MEM, `start=0 len=735 occurrences=1 located pos=50000027108` — the
located base **equals the map's doc start**; `doc_bounded=1
maximal=within_document`, wall 1.08 s. Also recorded: `--doc 8057229` (60,916 B)
is **REFUSED** past `--doc-max-bytes 2048` — the bound refuses rather than
truncating, as its law says.

**Boundary law** (the NO-CROSS law, `xsa search`, structure = member m15).
Pattern: 32 bytes at offset 50000027091 = last 16 bytes of doc 8057229 + the
0x1E separator (at 50000027107) + first 15 bytes of doc 8057230 — it exists in
the raw text and crosses the boundary:

```
default (no-cross):
SEARCH_BOUNDARY mode=no-cross-default ... excluded_cross_doc=1 matches_kept=0
  verified=1 law=no_match_may_cross_a_document_boundary

--cross-doc opt-in:
0  50000027091  32  1
SEARCH_BOUNDARY ... excluded_cross_doc=0 matches_kept=1 verified=1
```

The crossing hit is **excluded from the default output** (excluded_cross_doc=1,
matches_kept=0) and appears only under the explicit `--cross-doc` opt-in, at
exactly the known offset, byte-verified against the corpus by the command
itself. The exclusion law holds.

---

## VERDICT: **certified-with-gaps**

The one gap: **Check 2 (`lcp-verify`) could not be run** — the container has no
m14 (LCP over runs) member; the gate refuses by name and re-running it needs a
rebuild, which this task forbids. Everything that can be checked against this
artifact as built passed: whole-file sha256 identity, full member CRC32
integrity + header/member/chi law (Check 1), document-starts parity over
40,774 positions + 40,000 selects with 0 disagreements (Check 3), locate
parity over 1,512 rows with 0 byte mismatches (Check 4), and MEM/matches
round-trips + the no-cross boundary law (Check 5).
