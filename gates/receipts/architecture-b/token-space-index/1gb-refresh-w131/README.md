# W131 — 1GB token-space XSTK2 refresh (current-source direct-query compatible)

- New container: `/mnt/nvme2n1/erikg/xstk2-1gb-w131/out/1gb.xstk2`, **619,998,856 B**, SHA-256 **9636ce9afaf2ceb3497a0db7ab9aa32b44ee7c9ce1f96e07e201cd918ea445fb**.
- Exact logical pin preserved: **bd051d5aa95b6093c7c584fd65d264e2e8aafe234ae9277a3df42d994a736ae5**; docs 165,626; tokens 243,864,412; N 244,030,039.
- Old asset `/mnt/nvme2n1/erikg/w131-p3-run/final_1g/out.xstk2` unchanged (SHA `8adf24da…`).
- Build: current W131 binary `1c199efa…`, wall **107.005 s**, scratch peak 2,475,466,718 B, tree RSS ~3.61 GB, caps OK.
- Old/new count JSONL semantic equal for all 122 patterns (excluding per-query `query_us_*` timing fields).
- Current-binary direct-span `--op query` works on new 1GB: 116 exact-budget patterns, rc0, `span_source=direct_tokenizer`, wall **16.951 s**, RSS ~3.17 GB.
- Four-scale direct-query smoke with current binary: 100MB rc0 (0.79 s), new 1GB rc0 (16.95 s), 10GB A10 rc0 (24.36 s one-pattern), 100GB W131 rc0 (469.4 s full exact set).
- Caveats: new container SHA differs only by manifest/direct-binding source hash; direct query requires read-only raw/map/tokenizer paths; 1GB prefix policy `xsep_v1_flags1_last_partial_tail`; 6 of 122 patterns have support>20000 on 1GB and need higher exact-budget or separate handling. Development-only; no Tier2/G4/Pile/serving/scale claim.
