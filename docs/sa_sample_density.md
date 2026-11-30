# Sampled-SA density (m11 stride) — **1/64 is the new default**

**Decision.** m11's sampled-SA stride moves from 1/1024 run tails to **1/64 for
every new build**. Existing containers keep the stride in their own header and
are read exactly as built — the header already carries it, so this is a default
change plus a reader generalisation, not a format break.

**Why the 6 % is not a cost.** 3.92 GB on a 62 GB index takes it to ~66 GB,
which is still comfortably DRAM-resident on a 1 TB box (and 1 TB of text still
lands at ~660 GB, still resident). The 6 % does not cross any tier boundary, and
the thing it buys — a 75–150× cut in LF walk per locate — is what makes the
content path (sample / read / matches) practical at all. Paying 6 % of a
non-binding resource for an order of magnitude on the binding one is not a
trade-off; it is the obvious move we should have made before the SAL campaigns
spent a night measuring content paths gated by a locate that cost 4,900 steps.

## Arithmetic (runs = 31,381,597,694 on the pinned 100 GB container)

m11 keys on **run tails**, not rows, so size is `8 · runs / 2^k`:

| stride | samples | m11 bytes | index growth | mean walk |
|---|---|---|---|---|
| 1/1024 (old default) | 30.6 M | 245 MB | — | ~512 runs |
| **1/64 (new default)** | **490 M** | **3.92 GB** | **+6 %** | **~32 runs** |
| 1/16 (measure only) | 1.96 G | 15.7 GB | +25 % | ~8 runs |

Measured today: `seeds` locate ≈ 4,900 LF steps per position (~50 µs);
`consult` shows ~2,505 rank probes per position, 7.6 ms CPU per position,
25–30 % parallel efficiency, memory-latency bound against a 5.9 GB directory
that cannot live in 32 MB/CCD L3. Every LF step is another random probe, so
cutting the walk is cutting the dominant term.

At ~32 steps the walk stops being the bottleneck — the fixed cost of touching
the arena takes over. That is why 1/64 is the knee and 1/16 is a *measurement
point*, not the default.

## What it touches

| site | change |
|---|---|
| `xsa/runtime/bit6/xsa_finish.cpp` (`m11 sparse 1/1024 tails`, ~6089, ~6135, ~8362) | emit at the configured stride; the writer already walks run tails |
| m11 header `stride` field | default 6; the union/assembly check `pf_check(stride == 10 …)` must **generalise**: groups must agree, and the union records the stride it saw |
| `xsa/src/qlite.rs` (~1295, ~2057) | derive the walk from the **member's** stride, never a constant; refuse an unknown stride by name |
| `xsa/src/build_pfp.rs`, container flags/version | plumb the default; the stride is part of a container's identity |

## Gates

1. **Superset identity (free and exact).** 64 divides 1024, so a 1/64 build's
   sample set strictly contains a 1/1024 build's. Build the **1 GB fixture** at
   both strides and assert every 1/1024 value reappears byte-identically.
2. **Locate parity.** For N sampled rows, `locate` under both strides equals the
   brute-force SA values and equals each other.
3. **Walk accounting.** The journal reports stride, sample count, and measured
   mean LF steps per locate.
4. **No silent fallback.** A reader given a stride it does not know refuses, by
   name, naming the stride.

## Rollout order (non-negotiable)

1. Frankly default the writer to 6 and generalise the reader; **1 GB fixture**,
   gates 1–3.
2. Cost curve at 10 GB (both strides, one sitting).
3. Only then rebuild the 100 GB container. It is sha-bound into SAL-1…5 and the
   C14 chain, so rebuilding invalidates those receipts and is a separate,
   deliberate decision — not a side effect of flipping a default.

---

## Implementation prompt (copy verbatim to the implementing agent)

> **Task: change m11's sampled-SA stride to 1/64 as the default, and generalise
> the reader.**
>
> Context. `m11` holds sampled SA values at BWT run tails. Today the writer
> emits one sample every 1024 runs (`stride == 10`, hard-checked in
> `xsa/runtime/bit6/xsa_finish.cpp` around the `m11 sparse 1/1024 tails`
> comments and the group-union `pf_check`). `locate` (row → text position) LF-
> walks from the nearest sample, so its cost is linear in the stride; measured
> on the 100 GB container it is ~4,900 LF steps (~50 µs) per position, and that
> walk is the dominant cost of every content-path operation (`sample`, `read`,
> `matches`). Stride 6 (1/64) costs 3.92 GB on a 62 GB index (+6 %) and cuts the
> mean walk to ~32 runs.
>
> Requirements.
> 1. Writer: emit at a stride taken from the build configuration, **default 6**.
>    Do not hard-code 10 anywhere. The m11 header's `stride` field must carry the
>    value actually used.
> 2. Group assembly: the check that all groups share the union's stride must
>    accept any stride in a declared supported range (at least 4..=10), must
>    refuse mixed strides across groups, and must record the stride in the union
>    header and in the build journal.
> 3. Reader (`xsa/src/qlite.rs`): derive the walk length from the **member's**
>    header stride. Remove any assumption that the sampling interval is 1024.
>    An unknown stride is refused by name; never fall back silently.
> 4. Existing containers must be read exactly as built (stride 10). No behaviour
>    change for them beyond the generalised arithmetic.
>
> Gates (all must pass and be quoted in the report, with file:line evidence).
> - **G1 superset identity.** On the 1 GB fixture, build at stride 10 and at
>   stride 6; every stride-10 sample value must reappear byte-identically in the
>   stride-6 build (64 divides 1024, so the sample set is a strict superset).
> - **G2 locate parity.** For at least 10,000 rows, `locate` equals the
>   brute-force suffix-array position under both strides, and the two agree.
> - **G3 walk accounting.** The journal reports stride, sample count, and the
>   measured mean LF steps per locate, for both builds.
> - **G4 refusal.** A container header with an unsupported stride is refused with
>   the stride named.
>
> Cost report (required, per the tier contract): `positions/s`,
> `core_seconds per position`, `block_decodes per position` for a fixed
> consultation workload at each stride, plus `locate` steps per position. Do not
> report throughput alone.
>
> Do not: rebuild the pinned 100 GB container; change any other member's layout;
> alter the row/flag contract; or make the reader guess.
>
> Report: the two fixture builds with their sizes and shas, G1–G4 evidence, and
> the cost table. If G1 or G2 fails, stop and report the failing row — do not
> adjust the gate.

---

## Companion change (same principle, separate decision)

Sampling should be billed at the **transfer unit**: a 4 KB page of sampled
positions holds ~512 entries, so a `sample(node, k)` that must pay a page fault
should draw *pages* and use their contents, under a document-space prior
(uniform over occurrences vs uniform over documents vs stratified by
doc/theme/time — requirement 5.5 pins the first; the others are the modulation
axis). That is where "learn to sample in a pattern across document space"
attaches, and it is measurable: report the prior, the seed, the population, the
acceptance rate, and the exclusion mode for every sampled number.
