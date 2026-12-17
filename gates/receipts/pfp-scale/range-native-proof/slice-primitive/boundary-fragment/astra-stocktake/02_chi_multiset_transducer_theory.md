Implemented a read-only theory and source analysis. **An exact compact χ output transducer exists for the witness multiset consumed by m5.** It removes χ’s mathematical requirement for a second row expansion. It does not by itself remove every replay dependency of the current fragment writer.

Changed files: none.

Validation: reproduced M3’s census; independently checked 1,992,900 scalar cases and 25,613 prefix-state/output comparisons on actual suffix arrays. No builds or production gates run.

## 1. The compact transducer

The key distinction is between **ordered witness emissions** and **the witness multiset**. Production m5 sorts and deduplicates the latter (`range_fragment.cpp:1472–1849`). It does not require the former.

### Exact transition

Let a maximal run be \(R_i=(c_i,h_i,t_i,b_i,d_i)\), where \(b_i\) is its top LCP and \(d_i\) is its minimum interior LCP, infinity for a singleton.

For consecutive different-code runs, define

\[
a_i=\min(d_{i-1},b_i),\qquad a_i\le b_i.
\]

The general nonmaximal version also includes the intervening accumulated `m` in this minimum.

Each nonzero column has state \((x,v)\), where \(x\) is its threshold and \(v\) is either an active witness or inactive. A character-change event:

1. If \(x>a_i\), emits \(v\) if active, then sets \((x,v)=(a_i,\bot)\).
2. For the two participating codes only, if \(x<b_i\), sets \((x,v)=(b_i,w_i)\), replacing any previous witness **without emitting it**. Here \(w_i\) is the transformed previous tail or current head position.
3. `finish()` applies a clamp to \(-1\).

This is the actual strict-comparison rule in `xsa/runtime/bit6/xsa_finish.cpp:2689–2760`. Code zero never emits; its retained metadata needs separate handling for exact state parity.

### First-touch lemma

Consider a fixed block of internal events, excluding the incoming seam. For a column \(c\), let \(j\) be its first participating event and define

\[
P_c=\min_{i\le j}a_i,\qquad B_c=b_j.
\]

Before its first raise, the column threshold is \(\min(x,P_c)\). Since \(P_c\le B_c\), immediately afterward its threshold is **exactly \(B_c\), independent of the incoming threshold**.

Only the payload may differ.

- If \(x>P_c\), emit the incoming witness if active, then clear it.
- If \(\min(x,P_c)<B_c\), install the local first witness.
- Otherwise, preserve the surviving incoming payload, possibly inactive.

From this point forward, cold and carried executions have identical thresholds and therefore make identical reset/raise decisions. At most one payload can still differ: the first cold candidate. Its eventual fate is exactly one of:

- **EMITTED:** a subsequent strict clamp emits it.
- **OVERWRITTEN:** a subsequent strict raise replaces it without emission.
- **LIVE:** it survives to the end of the block.

After it is emitted or overwritten, all subsequent state and emissions for that column coincide.

For a column never touched, only the minimum clamp of the entire block matters.

This proves the multiset correction is bounded independently of the number of runs.

### Representation and evaluation

During the cold scan, retain per column:

- first-touch prefix minimum \(P_c\);
- first top \(B_c\) and first witness \(w_c\);
- first candidate fate;
- cold terminal state;
- a touched flag.

Also retain the whole-block minimum clamp and the existing edge metadata.

Stream every ordinary cold emission directly into the existing χ fragment, **except the emission of a tagged first candidate**. No deletion or negative correction is necessary.

When the incoming carry becomes available:

1. Apply the first-touch rule above.
2. If the tagged candidate’s fate was EMITTED, append its selected payload if active.
3. If LIVE, substitute its selected payload into the terminal state.
4. If OVERWRITTEN, use the cold terminal state unchanged.

An untouched column simply clamps its incoming state against the block minimum.

The result is the exact witness multiset and exact outgoing state, with \(O(256)\) summary words and at most two deferred emissions per nonzero column. The ordinary witness output is not a new spool: it is the existing m5 input.

A straightforward layout would cost tens of KiB per range, not tens of bytes per run. At 297 ranges this is on the order of megabytes, versus the forbidden approximately 139 GB run log.

**Important implementation detail:** tag the candidate by its origin/lifetime, not by comparing witness positions. A singleton can supply equal head/tail positions, and zero is a legitimate witness value.

## 2. Associativity and range seams

The semantic composition law is

\[
(T_A,O_A)\circ(T_B,O_B):
\quad s\mapsto
\left(T_B(T_A(s)),\,
O_A(s)\uplus O_B(T_A(s))\right).
\]

Multiset union and function composition make this associative.

The compact form is closed under composition:

- If A does not touch a column, prepend its clamp minimum to B’s first-touch prefix minimum.
- If A touches it, retain A’s first candidate as the only possible input-dependent local payload.
- If that candidate is still live, propagate it symbolically through B. B can emit it, overwrite it, or preserve it.
- All remaining B corrections become fixed outputs because the threshold entering B is already independent of the original input.

A prefix scan is therefore possible. For the current geometry, even a serial scan over a few hundred **summaries**, rather than billions of runs, should be a reasonable first prototype.

The existing separation in `LocalWiresSink` and `LocalWireComposer` is favorable:

- Keep first and last runs explicit.
- Apply the seam into `mid.first_run` with real carry.
- Evaluate the compact transducer over the remaining middle events.
- Handle the last closed run explicitly.
- Carry an unfinished run without advancing the sweep.

Preserve M3’s corrected open-run merge:

\[
d_{\rm merged}=\min(d_{\rm left},b_{\rm right},d_{\rm right}).
\]

Single-run ranges, zero-closed-run ranges, and runs spanning multiple ranges need explicit tests. Flush only at corpus end.

## 3. What M3 establishes—and what it does not

I reproduced `chi_carry_census.py` exactly:

```
trials=2000 differing=1862 mean_symdiff=2.914
max_symdiff=9 max_per_column_count_diff=2
```

The existing selftest receipt also confirms cold=3, hot=5.

These establish that a naive cold sweep is insufficient. They do **not** rule out a compact correction transducer.

There is also a subtle error in the census commentary: it measures differences in per-column **counts**, not per-column symmetric differences of positions. Including a seam, two positions per column is not a valid symmetric-difference bound.

A genuine counterexample is text `AABBAB$`:

- SA = `[6,0,4,1,5,3,2]`
- BWT = `B$BAABA`
- Cut before rank 5.
- Column A, carried output after cut: `{6,2}`.
- Column A, cold output after cut: `{5}`.

The symmetric difference has three positions. The first-touch lemma applies to a fixed internal event sequence; the additional seam must be processed explicitly.

The Python census also resets/emits code zero like ordinary columns, unlike production. I accounted for this difference in the independent suffix-array checks.

Finally, M3’s same-m1 examples use abstract run records with altered positions. They demonstrate insufficiency of the **local projection**, not information-theoretic impossibility of reconstructing χ from a complete valid BWT with a unique terminator. The latter determines the original text through inversion, albeit potentially at prohibitive cost.

## 4. Actual obstructions and lower bounds

**Ordered output:** If exact emission chronology is required, the compact multiset argument is insufficient. An incoming untouched column can fire at the first clamp below its incoming threshold. The corresponding prefix-minimum staircase can have linearly many distinct records.

For abstract sweep streams, alternating two codes with strictly decreasing boundary levels gives a family where ordinary witness order is fixed but the insertion point of an additional incoming witness depends on every level. Varying the descending levels produces exponentially many insertion maps. Thus a constant-size general ordered-output summary cannot encode all such maps without retaining comparable information elsewhere. This is an abstract-stream argument, not a claimed lower bound for every realizable suffix-array family.

**Output size:** The fixed cold output itself may have \(\Theta(r)\) witnesses. It must be streamed to the required output representation, not retained inside a supposedly compact state summary.

**State-only summaries:** `min_clamp`, `max_raise`, and cold terminal state generally lose the first candidate’s fate and position. The existing cold-summary counterexample in `xsa_finish.cpp:2769` remains valid. The new summary stores precisely the bounded missing information.

## 5. Remaining full-pipeline problem: m11

There is a separate dependency in `FragEncoder::close_run`, `range_fragment.cpp:374–394`:

- m1 block boundaries require global run indices.
- m12 samples the global run grid.
- m13 needs incoming occurrence/cumulative/sample state.
- **m11 records the SA tail of every globally aligned \(2^{\text{sa_stride}}\)-th run**, normally every 64th.

At 10 GB, the receipt records 54,295,061 m11 samples. Unknown incoming run phase means a naive local sampler cannot know which tails to retain. Retaining all 64 possible phases is effectively a forbidden per-run tail spool.

Two possible approaches:

### A. Recommended: compact run-count prepass over ordered descriptors

Before the single full expansion, calculate the global run grid from sorted descriptor predecessor symbols:

- For a singleton descriptor with positive phrase offset, every occurrence of the same phrase has the same preceding byte. Count the entire descriptor mass as one constant-symbol interval.
- Offset-zero descriptors may have differing predecessors. Inspect their parse occurrences.
- Equal-key unions whose predecessor symbols are all identical also collapse to a single interval. Mixed unions need their true successor ordering.
- Combine adjacent intervals with the associative summary `(mass, first symbol, last symbol, run count)`, extending it to occurrence/sample summaries as needed.

This follows the existing descriptor grouping in `rolling/finite_emit64.hpp:461–479` and phrase predecessor semantics in `raw_rank_view64.hpp:169–173,219–225`.

It can determine the grid without computing all positions, LCPs, sideband bytes, or χ. Boundary open-run fields not needed for sampling can be finalized after the full expansion.

**Uncertainty:** mixed ties may force substantial byte-level traversal; descriptor count itself is 9.129B at 10 GB. Existing `expand<2>` still visits every occurrence, so merely switching modes does **not** establish elimination of the second full row walk. Measure the compressed interval fast-path coverage first.

### B. Exact alternative: sparse text-coordinate anchors

During the sole expansion, retain `(BWT rank, SA position)` only where position is divisible by \(q\). Once globally aligned m11 target ranks are known from m1, use LF until an anchor is reached. At most \(q-1\) steps are needed before position zero.

This replaces the tail spool with \(O(n/q)\) sparse anchors and \(O((r/64)q)\) bounded LF work. It is exact given correct rank support, but likely expensive in random access and memory. Treat it as a fallback experiment, not a recommended production architecture.

The context sideband itself can be consumed during the sole exact expansion. The current journal also authenticates `group`, `chi`, `tail`, and `chi-carry` (`xsa/src/range_fragment.rs:458–476`); changing writer ownership must preserve those contracts or explicitly redesign them.

## 6. Alternative fork computation

The sweep also admits an endpoint-only formulation:

- Run interior minimum equals the LCE of the run’s first and last suffix for nonsingletons.
- Boundary top equals the LCE of the preceding run tail and current run head.
- For each column, a new candidate is installed iff its top strictly exceeds the prior participating top after intervening clamps.
- It emits iff a strict drop occurs before a strict higher participating raise overwrites it, with final flush supplying the terminal drop.

Thus exact run-endpoint resolution plus LCE queries suffice mathematically; a per-row LCP log is unnecessary. However, `tools/chi_rspace_proto.py` explicitly still uses an all-row fallback for identifying its event cells, and the current PFP rank-slice machinery can require rebuilding tie unions. I found no verified shortcut that makes this alternative preferable to the first-touch transducer.

## 7. Bounded experiment and acceptance gates

1. **Pure transducer oracle:** implement the first-touch tag alongside the existing scalar sweep. Compare per-column raw output multisets, outgoing state, and assembled union at every split; exhaust small alphabets, arbitrary incoming states, ties, zero, clamping, overwrites, and open seams.
2. **100 MB shadow:** retain current production replay as oracle. Emit stable+deferred χ from first expansion and compare each range’s sorted raw positions and carry with replay. Instrument deferred counts and summary bytes. No run logs.
3. **Descriptor census:** measure singleton-positive-offset mass, offset-zero occurrences, homogeneous and mixed tie mass, actual predecessor visits, and run-grid equality. Reject claims of one-pass work if a hidden whole-row prepass remains.
4. **Integrated 100 MB, then 1 GB, then 10 GB:** eliminate replay only after m11/grid and writer-artifact equivalence are demonstrated. Require one order per job and one full row expansion, with any residual census work separately accounted for.

| Gate | Exact bytes | SHA-256 |
|---|---:|---|
| 100 MB | 91,598,584 | `ee8d83b1d41a9cca4609f02c36e4af02cfefac0f7d1449610270011be8570a9c` |
| 1 GB | 846,903,896 | `5aa10baceb00b657af078683d5f151b386b7fb4c469c92c7871913117192ee8b` |
| 10 GB | 7,780,454,408 | `5f133df37dd24cea64d410a66320b8c60831b1d565edf1df78e779e9eedaf9c7` |

At 10 GB additionally require 3,474,883,891 runs, raw=distinct=2,676,925,006 witnesses, zero duplicates, m5=1,294,231,276 bytes, exact m11/m12/m13, all contexts `text_at_calls=0`, refusal/resume/cancellation parity, and no forbidden files or grant regressions. Compare raw counts before deduplication: the earlier M3 bug demonstrated why the final pin alone is insufficient.

**Recommended next step:** prototype the first-touch multiset transducer independently of scheduler changes. In parallel planning, treat the m11 run-grid census—not χ carry dependence—as the remaining major algorithmic obstacle to full one-expansion production.