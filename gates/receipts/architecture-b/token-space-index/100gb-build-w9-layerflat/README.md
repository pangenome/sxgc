# W9 100 GB S3-LAYERFLAT build under 512 GiB cgroup

Operator-authorized 100 GB validation build on main `6fa16c4b` with binary
`8cf7fe57…`, run under `systemd-run --user --scope` with `MemoryMax=512 GiB`,
`MemoryHigh=480 GiB`, `MemorySwapMax=0`, and RLIMIT_AS/DATA backstops; no fixed
product caps. Raw `/mnt/nvme2n1/erikg/pile-head100.txt` 100,000,000,000 B SHA
`de79fe96…`, canonical 100 GB docs map and tokenizer.

## Result: build succeeded — exact global index

- **Wall:** **45,679.416 s = 12 h 41 m 19 s** (loadavg 77.72→140.80; host load varied).
- **Output:** `out/pile-head100.xstk2` **62,178,216,088 B**,
  SHA `1f4f8f98…`; counts file SHA `e37036f2…`.
- **Logical index:** `12928f050edffa9493339f4c05999333ce1d6993e829f2eb908496b4dac73802` — **exact W130/W131 pin**.
- **Token id stream:** `41f9c78da019df5db27cf9d1944f14c19b66db0abb07fda9dba01074237f54d6` — exact.
- **Token counts:** `e37036f266e4b460fc8f33931a1c15065955b2354af228e7ffd11cdae1aae55b` — exact.
- **Geometry:** docs 16,119,767; tokens 24,495,312,919; symbols 24,511,432,687; header file_bytes 62,178,216,088.
- **Identity query:** rc0, 285.96 s, support 516, direct tokenizer; open validation 154.0 s, max RSS 66.8 GB.
- **Container byte difference vs W131:** -8 B (62,178,216,088 vs 62,178,216,096), manifest-only:
  raw path is shorter on nvme2 and tokenizer compiled/source hashes differ; manifest
  bytes 6,755 vs 6,767 B; logical/payload digests are identical. The initial runner's
  exact-container-bytes check and stdout-only logical-string check produced a
  false `postbuild exactness failed`; original evidence is preserved in
  `tooling_false_failure_original.json`, and all real pins pass.

## Resource measurements
- Tree RSS peak **136,076,380 kB (~129.8 GiB)**; max single proc 130,789,092 kB (~124.7 GiB, S2 helper); xsa peak 71,489,588 kB (~68.2 GiB).
- Scratch allocated peak **443,865,329,664 B** (vs 430,055,328,251 B projected, +3.2%); logical sparse peak 1,559,613,308,799 B; 6,096 files.
- Cgroup `memory.peak` **450,293,854,208 B (~419.3 GiB) < 512 GiB**, no max/oom events (`max 0`, `oom 0`, `oom_kill 0`); memory.current ended ~226 GB; anon 5.2 GB / file 220.7 GB; pgmajfault 1,566,311; refault_file 98,241,634; memory pressure total ~49.8 s.
- Disk nvme2 4.8 TB free at end.

## Interpretation
S3-LAYERFLAT produces the exact 100 GB global token index under the 512 GiB cgroup with no OOM/max events. It trades wall (12h41m vs W131 4h22m) and scratch (444 GB vs 266 GB) for a bounded anonymous/cgroup envelope; 1 TB scaling still needs its own gate/verifier approval and expected multi-day wall.
