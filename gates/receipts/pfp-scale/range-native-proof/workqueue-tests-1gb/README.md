# Work-queue journal/refusal tests at 1 GB

`full-test.log` runs the complete plan/Wires/group/journal corruption,
truncation, and missing-file suite against the final dynamic-socket work.
The suite passed: every mutation is refused by name, restored, and the
validated resume adopts the canonical index without changing Wires/groups.

`recovery-63/` is the stronger partial-work case. Only group 63's record and
artifacts were removed from a completed 1 GB journal. Resume adopted all
Wires/carries and the other 63 group records, then executed only group 63's
context/writer. The lazy token-driven mux expanded just three backend jobs
(the two boundary jobs group 63 touches plus its one interior job), not the
278 jobs in a full phase. Group 0's artifact mtime is unchanged; group 63 was
recreated and the exact canonical container was reassembled. See
`recovery-63/README.md`.
