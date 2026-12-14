# Shared-route journal / corruption tests at 100 MB

`full-test.log` is a fresh `xsa/tests/range_native_journal.py` run through the
hidden `xsa build --pfp --range-native-internal` mode on the final mux code.
It verifies the exact 100 MB container, then refuses plan corrupt/truncated/
trailing/missing, Wires corrupt/truncated/missing, group corrupt/missing, and
truncated journal by name. Each mutated file is restored; the positive control
adopts the validated index and confirms Wires/group mtimes and hashes did not
change.

`shared-route-tests-1gb/` has the same suite at 64 groups plus the
partial-group recovery proof. Both use the final 16-lane boundary-tile mux.
