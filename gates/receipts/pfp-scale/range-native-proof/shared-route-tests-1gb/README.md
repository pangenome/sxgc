# Shared-route journal/refusal tests at 1 GB

`full-test.log` runs `xsa/tests/range_native_journal.py` through the private
`xsa build --pfp --range-native-internal` entry against the final 64-group
shared-route work. It mutates and restores:

* plan: corrupt, truncated, trailing bytes, missing;
* Wires: corrupt, truncated, missing at groups 0, 32, 63;
* group 63 fragment: corrupt and missing;
* journal: truncated.

Every case failed closed with the artifact named in stderr (`summary.json`,
`*-corrupt.stderr`, `*-truncated.stderr`, `*-missing.stderr`). The validated
resume control then adopted Wires/carries/groups and the exact index without
rewriting them.

`recovery-100m/` is the complementary partial-work resume test: only group 2
was missing, and mux streamed the one-pass job expansion while executing only
that group's context/writer. The valid groups' artifact mtimes were unchanged
and the recreated container is byte-exact.
