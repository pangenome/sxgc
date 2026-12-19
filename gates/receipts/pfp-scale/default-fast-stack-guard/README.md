# Default fast-stack guard

Main baseline: after W47 (`b23d330e` / plan commit `ca43524f`).

Hard rule: the W47 fast stack is **not** the default `xsa build` path.

Evidence:
- `xsa/build_tools.py`: every private fast-stack gate (`XSA_BUILD_*`) is an
  opt-in `== '1'` flag list with an empty default; fast macros are never
  unconditional; `xsa/build.rs` only records `rerun-if-env-changed`.
- `xsa/src/build_pfp.rs`: `select_build_route` contains no fast runtime gate;
  default compiled binaries ignore the fast runtime env names.
- W46 receipt (`wide-lane-accounting/README.md` §3): default binary with all
  runtime gates on 100 MB 64-wide emitted **0** `PFP_WIDE_LANE_POLICY` lines
  and exact pin `ee8d83b1...`; gated binary with env unset also emitted 0.
- `xsa/tests/default_fast_stack_guard.py`:
  `DEFAULT_FAST_STACK_GUARD_PASS gates=6 macros=5 opt_in_only=1 runtime_auto_enable=0`.

Operator ruling: **no rollback**. The shipped fast PFP + boundary-fragment
range-native production route remains the ordinary `xsa build` default. The
W47+ experimental fast stack is not default and is not promoted merely on
speed; promotion requires full exact gates (100 MB/1 GB/10 GB/100 GB), Pile
qualification, and explicit operator approval.
