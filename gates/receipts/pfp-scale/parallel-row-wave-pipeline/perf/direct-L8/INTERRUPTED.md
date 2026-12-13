# Interrupted arm

The final direct L=8 arm was launched at 2026-12-13T20:49:00Z but was
terminated by the parent orchestrator before it produced a complete
`metrics.json`.  No result from this directory is exactness or performance
evidence.  The retained stderr/stdout are partial diagnostics only.

Completed L=8 arms: `control-L8` and `parallel-L8` (metrics and logs present).
Their product-set digest is
`e3ae1c5248165a5bdb8c0313e8d81c8ea31e7fa283e48c772e23dc7e176d07da`
(8 shards, 1,000,000,665-byte input, 4 GiB grant); they were not paired with
a completed final direct L=8 run.
