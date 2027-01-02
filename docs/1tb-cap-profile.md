# Retired 1 TB cap profile (`xstk2-1tb-v1`)

> **Historical naming note:** the `xstk2-*` profile/runner names are retained
> historical identifiers; the current token format is XSTK3
> (`docs/xstk3-token-virtual-end-format.md`).

The versioned cap-profile selector (`xsa token-build --cap-profile NAME`) and
the `xstk2-default-v1` / `xstk2-1tb-v1` numeric admission envelopes are
**retired** by the operator-approved resource policy recorded in
`gates/receipts/architecture-b/token-space-index/operator_resource_policy_direction_1tb.json`.

**Current policy:** see [`docs/resource-policy.md`](resource-policy.md).

Summary: the product has **no fixed output, scratch, stage/tree RSS or wall
refusal caps**; it projects resource use, checks actual target filesystem free
space with a documented 10% safety margin (`TOKEN_INDEX_FREE_SPACE_REFUSED`
when physically insufficient), and leaves physical memory enforcement to the
gate runner's cgroup v2 `memory.max`/`memory.high`/swap/`oom.group` controls
and RLIMIT backstops. Passing `--cap-profile` now returns
`TOKEN_INDEX_CAP_PROFILE_RETIRED`.

Historical receipts and scripts that reference `xstk2-1tb-v1` remain
unchanged as read-only history; new main behavior is described only in
`docs/resource-policy.md`. **No 1 TB build, verify, or query is authorized or
was performed by this change.**

**Placement (operator decision, 2027-01-02):** 1 TB build scratch/output,
runner logs/results and verifier scratch may live under either
`/mnt/nvme2n1/erikg` or `/mnt/nvme1n1/erikg` (nvme1n1 added to the runner
and verifier preflight allowed roots); `/tmp` and all other roots remain
refused, and scratch/output must stay disjoint. See
`docs/resource-policy.md` and `docs/1tb-verifier-order-lite-preflight.md`.
