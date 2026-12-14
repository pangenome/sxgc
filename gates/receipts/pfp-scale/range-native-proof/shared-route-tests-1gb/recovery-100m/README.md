# Partial-group recovery with muxed boundary tiles

A completed 100 MB mux run was copied to a new work path (journal paths
rewritten). Group 2's journal record, final artifacts, trailer, and index were
removed while groups 0, 1, 3, all Wires, and all carries stayed validated.

Resume adopted Wires/carries, rebuilt only group 2's context/group artifacts,
re-folded, and reassembled the exact canonical 100 MB container. The mux still
expanded each backend job once; frames for already-validated groups were
drained without writing their artifacts. `final-0/group` mtime remained
unchanged while `final-2/group` was recreated.

See `stdout`, `stderr`, and `time`; the exact comparison is in the test log.
