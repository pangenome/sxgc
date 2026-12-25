# W131 — fresh 100GB global XSTK2 build and fast query parity (operator authorized)

- **Lane:** W131-100GB. Operator statement: `authorized. don't wait! do W131!`
- **Binary:** W131 main local release `1c199efa…` (main merge `3c8a887d`; gate commits after do not touch `xsa`).
- **Build:** rc=0, wall **15,743.366 s (4 h 22 m 26 s)** vs W130 72,889.672 s = **4.63× faster**. Output **62,178,216,096 B** (same bytes as W130); container SHA `5201b9ab…` differs only via manifest/direct-binding tokenizer source hash; logical index `12928f05…` is **exact equal** to the independently verified W130 container.
- **Exact identity:** docs 16,119,767; tokens 24,495,312,919; N 24,511,432,687; token stream `41f9c78d…`; counts `e37036f2…`. All 9 post-build checks true.
- **Resources:** peak tree RSS **134.15 GiB** < 256 GiB cap (~122 GiB headroom); scratch peak **265,728,492,708 B** < 512 GB amended ceiling; no cap breach; wall kill disabled per operator extension.
- **Stage times:** tokenizer 3,022 s; S4 wavelet 381 s; inverse 253 s; LF walk 5,108 s; total expansion 11,714 s; pack 143 s; CPU 616% (load 110–122).
- **Fast queries on fresh container (W131 binary):** next-token 113.4 s, count 112.6 s, branch 106.8 s, **query 469.4 s (7 m 49 s)** vs old W130 query 5,338.7 s = **11.37× faster**. Index open validation 101–108 s; query startup 185.6 s; max RSS 98.2 GB.
- **Parity:** next-token/count/branch **122/122**, exact-query **112/112**, zero bad vs accepted W130 sidecar-free oracle.
- **Honest limits:** no fresh 17.7 h independent verifier rerun and no oracle rerun; equality is through exact logical index/members and token stream/count digests against the verified W130 container plus exact query parity. Direct-span query on the fresh container correctly used the post-W131 binary (source hash matches). Development-only; no production/serving/scale/G4/Pile/Tier2-100GB claim.
