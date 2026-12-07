# The planner, whole: four descriptions of one record, three stale

Consolidates: Concresca's plan-only sweep (7 Dec 13:32Z message), the
plan-fix gist (d7c72535), our repro lane (tape-plan-disagree.md), and
the 5 GB differential receipt. The tape route's wave record has ONE
real per-row cost, described in four places that were never
re-synchronized when the sorter changed. Every observation in the
exchange is one of these four sites disagreeing.

## The four sites

1. **plan.rs `tape_bytes_per_row`** - was 90/41 (the RETIRED merge
   sorter; the plan was last touched 13 Nov). The gate in chain.rs
   compares this against the sorter's own price and refuses on
   disagreement -> the 90-vs-116 refusal. *Fixed by the plan-fix gist
   (116/31, 22 B records, min(arena, disk window) waves, GiB naming).*

2. **The band-geometry derivation** - `rows_per_band = 0.6 x budget /
   (41 x 4 x threads)`: a STALE 41 that survives the plan fix. With the
   need priced at honest 116 but bands still sized from 41x4:
   need = (116/164) x 0.6 x budget = **0.424 x budget**, checked against
   an arena of **0.40 x budget** - short by ~6% at EVERY dial, every
   thread count, every corpus size, because need and arena BOTH scale
   with --memory-gb. The dial cannot fix a ratio. n appears in no term
   (6.79 GiB needed at 5 GB and at 30 GB alike; the same 7290967024 B
   the sorter printed 6 Dec). The ONLY passing configuration class is
   one where the disk window binds rows_per_band before the stale arena
   formula does (Concresca's passing case: 5 GB, 22 threads,
   --memory-gb 48, disk window 4,907,024 rows < budget unit 8,570,888;
   11.66 needed against 19.27). Their sweep: refused at 16/24/32/48/
   64/96 GiB, threads 8/22/32/48, both corpus sizes, patched planner.

3. **The sorter's own arm pricing** (our lane's finding) - 116 with LCP
   / 31 without underprices SIMULTANEOUSLY-LIVE allocation on dense
   deep ties: logged cardinalities imply 122.39 B/row; the all-tied
   32-byte extraction case reaches 130 before span vectors; the no-LCP
   arm budgets 31 against >=44 of record planes alone. The at-write
   guard remains the backstop, so the failure mode stays refuse-not-
   corrupt - but an admitted plan can still be refused mid-flight on
   adversarial tie-dense text.

4. **The retired-flag UX chain** - `--scratch-budget-gb` is retired and
   ignored, but the help still says the band window is sized from it
   and XSA_PLAN_ALTERNATIVE tells the user to raise it; the budget
   prints 16.000 GiB at every value passed. A user following the
   machine's own advice chases a dead flag.

## How the observations map

- 90-vs-116 refusal: site 1 stale (fixed by the patch).
- PLAN_INFEASIBLE everywhere post-patch: site 2 stale - the patch made
  the need honest against a dishonestly-derived geometry.
- "needs --memory-gb 18 cannot succeed": site 2 - the need grows with
  the dial (0.424 x budget vs 0.40 x arena).
- The one passing config: disk window (site 2's other branch) binds
  first - bypassing the stale term.
- The 5 GB run completing on UNPATCHED main: the old underpriced plan
  admitted a config the honest planner refuses - the work itself was
  never infeasible, only the algebra.
- Site 3 is independent of 1+2: even fully synchronized prices still
  under-bound live allocation on dense ties.

## The complete fix (operator approval required - resource law)

a. Merge the plan fix (in gates at time of writing).
b. Synchronize the geometry site: rows_per_band's denominator must use
   the SAME named constant as the need check; no local 41s. Then
   need/arena = 0.375 x budget / 0.40 x budget - closes with margin.
c. Site 3: price the arms at MEASURED live allocation (conservative,
   admits fewer configs, never weakens a check) or bound the extraction
   buffers (allocation change). Pricing is the fail-safe direction.
d. Site 4: fix the help text and XSA_PLAN_ALTERNATIVE to name live
   flags.

Acceptance, written before code: the need/arena ratio closes with
explicit margin; every behavior change is a refusal moved earlier,
never a check weakened; the Concresca config matrix (16-96 GiB, threads
8/22/32/48, n in {5 GB, 30 GB}) is printed plan-only before and after;
pins 100 MB/1 GB and the three suites are exact; the 4.4 MB repro goes
green and stays green.

## What this does NOT gate

The 30 GB end-to-end sentinel receipt: it runs disk-window-bound (the
passing config class), and the fix it confirms (f0835744) is merged and
externally confirmed at 5 GB. The geometry work changes which configs
are ADMITTED, never the product's bytes.
