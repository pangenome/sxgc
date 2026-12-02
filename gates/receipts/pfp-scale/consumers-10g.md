# Consumer parallelism at 10 GB: 2.55x, byte-identical, RSS flat

Input: `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/packed-10g-l2-b1-t4-r1-GWrxev/in/corpus`
(10,000,000,000 B), docs-map `/mnt/nvme2n1/erikg/pilemap100`, `-j 32 -m 120G`,
`taskset -c 64-95`, same binary and machine for both arms, run sequentially on an
otherwise idle box. Binary: git `b5785f15` (merged parallel-encoder work).

| arm | wall | user-time | peak RSS | product |
|---|---:|---:|---:|---|
| `--consumers 1` | 6,605.05 s | 27,820.39 s | 112,212,360 KiB (107 GB) | `5f133df37dd24cea…` |
| `--consumers 4` | **2,592.60 s** | **21,820.32 s** | 112,206,008 KiB (107 GB) | `5f133df37dd24cea…` |
| | **2.55x** | **-22 % CPU** | **Δ 6 MB** | **SAME=YES** |

Product size 7,780,454,408 B in both arms; shas identical.

## Reading

- **The speedup grows with size**: 2.04x at 100 MB, 1.84x at 1 GB, **2.55x at 10 GB**.
  Consistent with Amdahl against the measured serial fraction: run formation is
  **5.595 ns/row = 1.37 % of emission** (receipt `xsa/tests/receipts/run_encoders.json`).
- **Total CPU FELL 22 %.** This is not work moved onto other cores; it is less work
  done twice. Whatever the serial path was doing redundantly, the segmented path does not.
- **Peak RSS is flat to 6 MB.** At 1 GB the parallel encoders cost 1.46x consumer RSS,
  which looked like a scaling hazard. At 10 GB the resident set is dominated by SHARED
  state (scanner, columns, trie), so the per-encoder working set is noise. The earlier
  1.46x was an artefact of a small base, and the projection from it (which would have
  predicted ~156 GB here, past the 120 G grant) was WRONG.
- Per byte: **259 s/GB** against 635 s/GB for the original 10 GB arm - 2.45x - and faster
  than the 430 s/GB measured on the 16x-compressible yeast corpus.

## Limit of this receipt

Measured at 10 GB only. The 100 GB projection (~7.2 h at 259 s/GB) is a PROJECTION; the
risks that bit at 100 GB before (memory at the grant, 1.9 of 32 cores) are now different
in kind but unmeasured at that size.
