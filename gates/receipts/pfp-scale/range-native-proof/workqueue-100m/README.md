# 100 MB barrier-free smoke gate

Private `xsa build --pfp --range-native-internal`, 4 groups, 16 expansion
lanes, 2 context/writer slots. Fresh run with the final work-queue/dynamic
scheduler.

* exact `91,598,584` B,
  `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c`;
* Wires work queue: 92 jobs, 16 lanes, ring 32, one ordered consumer;
* final mux: `expanded_jobs=92`, 2 context/writer slots, dynamic group
  completion order;
* all Wires/carries match the accepted 100 MB proof, with no row/sideband/
  transport/runs files;
* `../workqueue-tests-100m/` includes fresh corruption/refusal tests and a
  one-group recovery (`expanded_jobs=21`).

`run.log`, `stderr` (in the tests directory), `samples.jsonl.gz`, and
`phases.json` are the raw timing/state evidence. Use
`gates/prototypes/range-native/sample_run.py` and
`summarize_samples.py` to regenerate it.
