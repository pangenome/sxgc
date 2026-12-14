# Structural plan/Wire refusal tests

Each command ran the freshly compiled private `range_native` helper against a
mutation of the canonical 100 MB plan (or a Wires file). These tests do not
rely on the journal; they exercise the plan parser itself.

| mutation | refusal |
|---|---|
| header truncated to 100 B | `RANGE_NATIVE_PLAN_REFUSED path=... reason=truncated range-native plan header` |
| trailing bytes | `... reason=range-native plan extent/length mismatch` |
| bad magic | `... reason=range-native plan magic/version` |
| job count `1<<39` | refused by closed-form length before allocation |
| group rows made discontinuous | `... reason=range-native group continuity` |
| plan missing | `... reason=open range-native plan` |
| Wires truncated to 100 B | `RANGE_NATIVE_WIRE_REFUSED path=... reason=range-native Wire truncated/missing/size mismatch` |

The full journal test suite (plan/Wires/groups/journal corrupt, truncated,
missing, plus validated adoption) is in `../summary.json` and the adjacent
stderr files.
