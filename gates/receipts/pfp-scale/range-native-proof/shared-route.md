# Shared Route/Planner prototype (follow-up to the 1 GB checkpoint)

This is the optimization track requested after the accepted `1gb-64` proof.
It is still private/experimental. The accepted deep per-group route-builder
proof remains the fallback.

## What changed

The old `wire` and `exec` commands each constructed a full `Engine`:

* map `vocab` and read `parse.u64`, `phrases.ref`, and `inverse`;
* build `route64::Route` (radix bands, slices, stripes, pages, and the
  packed posting payload) and its planning arrays;
* prepare `finiteemit::Emit`, slot arenas, per-lane Marks, and job maps;
* then expand the jobs intersecting one group, including both whole boundary
  jobs.

At 64 groups this meant 128 independent route-building consumers for Wires and
the final phase, plus the plan. Wires logged 1,260,552,953 whole-job row
expansions to deliver 1,000,000,666 logical rows, and wrote 49,186,430,976
block-I/O bytes.

The new primitives are different:

* `wire-all` and `exec-mux` construct one `Engine` per phase. One immutable
  `Route` is shared by bounded `LaneEngine`s; only Emits, arenas, and Marks are
  per lane.
* `wire-all` expands each backend job once into bounded row tiles and scans the
  global row order into the exact per-group `ScanSink`s. It does not re-expand
  a job at a group boundary. Wires/carries remain byte-identical.
* `exec-mux` expands each backend job once. Jobs that cross group boundaries
  are cached once as boundary tiles; all other jobs are expanded by their one
  owning group. Framed row tiles from all groups interleave on a pipe, and the
  Rust side feeds bounded per-group channels so contexts/writers progress
  concurrently without row files.
* The final group cut boundaries are exact, so scan/Wires/trailer/container
  bytes are preserved. Resume still validates and adopts old Wires/groups and
  regenerates only missing group artifacts.

## Scaling target

The intended invariant is:

* route builds per fresh run: **3**, independent of group count (was 129 at 64
  groups);
* backend-job expansions per Wires or final mux phase: one per job (278 at the
  accepted 1 GB plan), so extra whole-job boundary expansion is zero;
* no group's transient row tile or context writer is a regular file;
* if a Route capsule is not produced, route construction remains a fixed
  per-phase cost and is not hidden in the accounting.

The 1 GB shared-route result, including the remaining Route-build contribution
and the boundary tile RAM, is recorded in `shared-route-1gb/`. A matched 100 MB
result and before/after CPU/wall/I/O table are recorded there as well. No
10 GB run is authorized by this checkpoint.

## Result

`shared-route-1gb/` is the exact 1 GB / 64-group checkpoint for this design:

* canonical `846,903,896` B,
  `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b`,
  byte-identical to the accepted canonical/lab/compiled-production containers;
* all 64 Wires, all 63 carries, and the compact plan match the accepted proof;
* 3 Route builds total (plan, Wires, final mux) independent of group count;
* 278 backend jobs expanded once per Wires and final mux phase, with zero
  whole-job boundary re-expansion;
* boundary jobs are expanded once into 3,126,627,456 bytes of transient RAM
  tiles (not written to disk);
* overall wall 686.60 s, CPU 6,105.10 s, max RSS 52,984,576 KiB; Wires CPU
  1,927.11 s (was 28,859.83 s), final mux helper CPU 1,968.04 s (was
  28,690.08 s for the final generator alone);
* total wall improved 1.59x versus the accepted 1 GB lab run and 1.90x versus
  the accepted compiled run, with 11.5x lower CPU than that compiled run.

`shared-route-100m/` is the matched 4-group comparison. The 1 GB/100 MB CPU
ratio is about 14x for 10x bytes, not 177x; the remaining superlinear term is
the one-time global Route/Planner build per phase. That is explicitly not a
claim of linear route construction or a one-day result. The design also keeps
the direct-raw context limitation and the in-memory boundary-tile/RAM cost;
neither a streamed sideband nor a reduced-RAM lower tier is claimed.

`shared-route-tests-1gb/` contains the full 64-group corruption/refusal suite
and the 100 MB partial-group recovery proof.

## Barrier-free work-queue follow-up

`workqueue-1gb/` and `workqueue-100m/` remove the remaining lane-batch barriers:

* Wires uses one atomic job claim queue and a bounded ready-ring of per-job row
  tiles (32 slots at 16 lanes), then one exact ordered consumer. Worker
  expansion sum is about 14.5 lanes busy; the old lane-batched expansion phase
  was 194.06 s and the work-queue expansion is 105.40 s;
* final uses a token/credit-driven per-group Unix-socket mux. A control socket
  grants groups as Rust context/writer slots become free; one data socket per
  group prevents head-of-line blocking between groups;
* the all-groups proof has 64 live contexts. `sliding16` restricts live
  contexts/writers to 16 with no batch tail and finishes within 1.4% of the
  all-groups wall, with lower context occupancy (but helper RSS still
  dominates total RSS);
* both 1 GB runs are exact and have byte-identical plan/Wires/carries to the
  accepted proof.

The work-queue whole-run result is 583.64 s wall / 6,002.94 s CPU (all64) and
591.77 s / 6,045.12 s CPU (16 slots), versus 686.60 s / 6,105.10 s for the
previous shared-route checkpoint. The normal direct range-summary route
(159.61 s / 4,765.25 s / 8.95 GB RSS) remains a context only; it writes row
artifacts. This private no-row path is not a one-day claim.
