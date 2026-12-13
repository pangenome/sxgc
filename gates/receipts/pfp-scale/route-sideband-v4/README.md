# Route-cache + sideband tree, 10 GB (superseded by the route revert)

This tree (`b468e060`, before reverting the route cache) was exact at
`5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7`.

It measured the automatic sideband and sorted assembly on the full 10 GB
input. The load average at completion was about 277/247/224; wall 3,616.44 s
is only an upper bound and must not be compared against a quiet run.

The same-window 1 GB A/B favored the sideband default (direct 361.88 s,
auto 346.04 s, both exact). At 10 GB the sideband schedule was 180.5 s and
shard max RSS fell substantially, but the row stage was slower under this
contended window. The route cache was then A/B'd on the identical 10 GB
columns and rejected (see `../route-cache-10g/`: encode_s 476.285 s vs
518.627 s, identical posting bytes). Production is the route-reverted tree,
with sideband still automatic for shards.

This directory is retained as a component measurement, not as the final
source identity. The canonical final runs are recorded separately.
