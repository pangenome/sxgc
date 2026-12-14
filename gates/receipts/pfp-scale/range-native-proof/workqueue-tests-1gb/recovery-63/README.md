# Single-group recovery with lazy boundary tiles

The 1 GB journal was rewound to remove only group 63's completion record and
artifacts. Wires, carries, and the other 63 group records remained validated.

Resume adopted Wires/carries and started only group 63's context/writer. The
final token-driven mux reported `expanded_jobs=3`: the two boundary jobs
touched by group 63 and its one interior job. The 63 boundary tiles and all
other valid group artifacts were not rebuilt. `final-0/group` mtime is
unchanged, group 63 was recreated, and the reassembled container is canonical:

```
5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b
846,903,896 bytes
```

`time.txt`, `run.log`, `exec-mux.stderr`, and `mtimes.txt` are the receipt.
