# The full-Pile map — 2026-12-04

`xsa corpus --pile-map --pile /mnt/nvme2n1/erikg/pile.txt --shards
/mnt/nvme2n1/erikg/pile/EleutherAI_ThePile_v1/pile/train --out pilemap-full`

**Wall 814.55 s (13.5 min), peak RSS 58 GB.** Every one of the 210,607,728
documents was checked against the pile bytes (the tool's built-in parity).

| artifact | bytes | what |
|---|---|---|
| `seps.bin` | 868,756,928 | XSEP v1 document starts — the build input |
| `titles.bin` | 3,626,765,255 | names (pile_set_name per doc) — the m16 source |
| `meta.bin` | 7,160,663,742 | offset, length, shard, record, set, internal-0x1E flags |
| `MANIFEST.json` | 20,844 | the accounting below |

- `corpus_bytes = 1,307,910,802,540` — exactly `pile.txt`, complete.
- `doc_count = 210,607,728`; `documents_owning_separator = 210,607,728` (the
  full corpus is complete — unlike the 100 GB head, whose final document was
  cut mid-text).
- internal `0x1E` (inside document text, correctly NOT boundaries): **78,715
  across 22 components** — the FreeLaw/PhilPapers/Ubuntu-IRC class, handled by
  shard accounting, never by scanning.
- construction: `zstdcat train/*.zst | json2bytes --null-delim` — same rule as
  the certified 100 GB head's map, so `pile-head100.txt` + `pilemap100` remain
  the exact head-prefix of this corpus+map pair.

Location: `/mnt/nvme2n1/erikg/TAPEREADER/sandbox/pilemap-full-*/pilemap-full`.

This completes the input set for the 1.31 TB build: corpus (existing
`pile.txt`) + full map + names. The remaining pre-launch question is the RAM
dial, under measurement by the `-m 60G` 100 GB rehearsal.
