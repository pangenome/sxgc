# The byte-reproducibility pins (FULL shas - the authoritative list)

Every byte-touching change must reproduce these exactly. Prose elsewhere
truncates with "..."; THIS file is the machine-greppable source of truth
(extract with: git grep -h -oE '<prefix>[0-9a-f]{56}' -- gates/receipts/pfp-scale/PINS.md).

| scale | sha256 | provenance |
|---|---|---|
| 100 MB (real-v10-map100 inputs, raw+map) | ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c | 91,598,584 B; independently reproduced at the onemode and vocab merges |
| 1 GB (rolling-build-1g anchor, stride 6) | 5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b | 846,903,896 B; reproduced at onemode, vocab, pparse, ffin2 merges |
| 10 GB (packed-10g anchor + pilemap100) | 5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7 | 7,780,454,408 B; consumers-1 and consumers-4 runs byte-identical; reproduced at the onemode merge |
| 100 GB (pile-head100 + pilemap100) | 312958d1f52a479394773f4142dfc74405d3dd5a3d6620b7d706a5b18a27d542 | 69,146,841,904 B; the certified container (100g-product.md, 100g-certification.md) |
| yeast235 (manual path and --agc end to end) | 921f20cfccc097f3f5c94d14687ff716e4b2c22799ddf7925843554f1f315304 | 208,413,712 B; yeast235-agc.md |

Older pins ee8d83b1-era trivia and the stride-10-era shas (e99fb40e...,
afb6fb60...) are STALE; do not gate against them.
