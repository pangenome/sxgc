# Measured dead ends (removed from the final tree)

These experiments were run only in the private lab to test whether chi could
be made prefix-free by starting every range cold.  The hooks were removed
after measurement; they are not part of the implementation or public source.

## Cold sweep without local finalization

K=4, otherwise exact full build:

```
BOUNDARY_FULL_M5 fragments=4 raw=29716339 chi=29716339 overlaps=0 bytes=13679141
canonical m5 bytes=13679143 (29,716,347 positions)
```

Result: missing 8 witnesses; m5 and full container differ.

## Cold sweep plus local `sweep.finish()`

K=4 was accidentally exact, so it was not accepted as evidence.  Repeating the
same experiment exposed the defect:

```
K=16: raw=chi=29,716,331, m5 bytes=13,679,139 (16 positions missing)
K=64: raw=chi=29,716,272, m5 bytes=13,679,124 (75 positions missing)
```

Both full containers failed canonical `cmp`.

## Cold/local-finish with a real mid-run boundary

The fresh-boundary local-finish heuristic was extended to advance and finish
the local open suffix.  K=4 mid-run produced the **same length** m5 as
canonical but different bytes:

```
local m5 bytes=13,679,143, canonical m5 bytes=13,679,143, member equal=0
full sha256=54ff65b41f60a0f594cc91bd9a4e91d1ccb0b822bd135f5f6f1660275cfea288
full cmp_rc=1
```

This rules out treating local finalization as a prefix-free chi substitute.
The exact m5 path in the committed implementation always uses the correct
global `GroupCarry` sweep state.
