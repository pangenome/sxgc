# IO amplification receipts

`gates/pfp_io_amplification.py` writes `io-amplification.json`, `samples.jsonl`,
`build.log`, plus the built `index.sxi2` and the `scratch/` tree it drove.

ONLY the JSON, the samples and the log are committed. The product and the scratch
columns are deliberately NOT in git: they are hundreds of megabytes each (an 807 MB
`index.sxi2` and 242 MB `parse.u64` in the 1 GB arm), which GitHub refuses above
100 MB and which are reproducible from the documented command anyway.
