# XSTK3 rebuilds — 1 GB, 10 GB, 100 GB

Fresh product `xsa token-build` rebuilds of the XSTK3 virtual-END token tables from
the canonical inputs, under the operator resource policy (no arbitrary fixed
caps; output/scratch on nvme2; 100 GB run in a dedicated 512 GiB `systemd-run`
user scope with `MemoryMax=549755813888`, `MemoryHigh=515396075520`,
`MemorySwapMax=0`, `memory.oom.group=1`, and `prlimit --as/--data` backstops).
Runner: `gates/xstk3_rebuild_scale.py`; live state/build records under
`/mnt/nvme2n1/erikg/xstk3-rebuild/{1g,10g,100g}/`.

## Results

| scale | out bytes | out SHA-256 | logical index SHA-256 | build wall | avg cores |
|---|---:|---|---|---:|---:|
| 1 GB | 616,934,176 | `42cfe9a4…` | `19674e31ef9744c80ebcffaea3e043d522f1a519e0123f6b6e0c075d08c3f0a2` | 483.096 s | 6.76 |
| 10 GB | 6,200,800,816 | `d8cfc5ba…` | `2238fa53ad6296dc20c76985a9a5116ced7c92dc89c1d28c5dc1a2f65a43bd21` | 3,310.184 s | 7.12 |
| 100 GB | 61,879,750,720 | `a3a7bd79…` | `8d2860f4ab67321ee1f8d2e75888102a5539e323eca02dbc790d48c5edc4918c` | 37,975.042 s (10h32m55s) | 9.08 |

All builds: XSTK3 header/format checks pass; docs/tokens exact vs old XSTK2 on
the same inputs; content identity hashes equal old (`tokenizer`, `raw`, `seps`,
`meta`, `token_id_stream`, `token_counts`); query smoke rc0 on the known pattern.

- **1 GB:** docs 165,626 / tokens 243,864,412 / symbols 243,864,413. Host load
  was 110–276 during the build (483 s wall is not a clean timing vs W8 377 s
  or W10 272 s).
- **10 GB:** docs 1,606,585 / tokens 2,454,373,233 / symbols 2,454,373,234;
  wall 3,310.2 s vs W8 3,498.6 s (−5.4%); CPU 23,570 s vs 30,844 s (−24%);
  system time 2,681 s vs 8,635 s (−69%); scratch allocated peak 39.97 GB.
- **100 GB:** docs 16,119,767 / tokens 24,495,312,919 / symbols 24,495,312,920.
  Wall 37,975.0 s vs W9 45,679.4 s (−16.9%) but still 2.41× W131 15,743.4 s.
  CPU 344,666 s vs W9 438,587 s (−21.4%); avg cores 9.08. cgroup memory peak
  **416,443,060,224 B (387.8 GiB)**, events max/oom/oom_kill all 0; scratch
  allocated peak **395,950,800,896 B** (vs W9 443,865,329,664 B, −10.8%),
  logical peak 1,553,382,779,872 B; tree RSS peak 136,013,092 KiB; query smoke
  rc0 in 121.0 s after build.

## Interpretation

- XSTK3 format change is tiny for build speed (SEP/TERM removal = ~0.07% fewer
  symbols; output −0.48% bytes). The 10 GB / 100 GB improvements over W8/W9
  come from W10-A IO/grouping work; the remaining 2.4× gap to W131 is the
  S3-LAYERFLAT external-memory pass structure and low occupancy (~9 cores vs
  W118 byte path ~94 cores).
- 1 TB rebuild is not possible on current nvme2 free space (~5.28 TB free vs
  ~5.41 TB admission requirement) and remains a separate authorization/design
  question after route-width (`prev_sym`) and parallelism work.
