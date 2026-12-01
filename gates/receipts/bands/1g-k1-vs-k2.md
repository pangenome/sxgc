# Bands at 1 GB: K=2 is correct, adoptable — and slower, with 3.8x the RSS

Input: `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/rolling-build-1g-U4MRbhru/in/{raw,map}`
(1 GB anchor), cores 36-43, `-j 8 -m 48G`, stride-6 default, 2026-11-30.

| arm | wall s | user s | maxrss | product sha256 |
|---|---:|---:|---:|---|
| K=1 | **501.67** | 1,226.72 | 45,392,036 KB (45.4 GB) | `5aa10baceb00b657…` |
| K=2 | 888.62 | 1,518.81 | **171,139,332 KB (171.1 GB)** | `5aa10baceb00b657…` |

**Byte-identical: SAMESHA=YES.** This run also establishes the first valid
stride-6 1 GB reference pin: `5aa10baceb00b657…` (K=1 and K=2 agree).

## Reading

- K=2 costs **1.77x the wall** and **1.24x the CPU** for the same bytes.
- K=2 costs **3.8x the peak RSS** (171.1 GB vs 45.4 GB). That is the decisive
  number: the two bands run *concurrently inside one process*, so each takes an
  arena of its own and the peaks add. A band split that raises peak memory by
  3.8x is not a scaling lever — at 260 GB of grant it would not fit at all.

## Consequence for the design

Bands as implemented are a **resumability** tool, not a throughput tool: their
proven value is adoption (delete one band's fragment, only that band re-runs, same
sha). To get the throughput win the bands must be **independent processes**, each
with its own grant and its own scratch, so a band's peak is the peak of one band
rather than the sum. That is also what "bands as independent as possible" in
CONSULT.md literally asks for; the current implementation shares one process, which
is why the memory adds up.

Do not quote K=2 as a speedup anywhere. It is not one at 100 MB (2-2.7x slower) or
at 1 GB (1.77x slower).
