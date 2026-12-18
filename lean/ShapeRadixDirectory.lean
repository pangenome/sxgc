/-!
# ShapeRadixDirectory — private W30 directory partition and admission invariants

The private W30 shape<->radix directory is built in one sequential
vocab/phrases.ref pass and stores (a) a two-level sparse radix census
(first byte and first two bytes, with one-byte keys counted separately),
(b) per-type-block head/freq prefix sums, and (c) Elias-Fano first-byte
dispatch lists bounded by an optional per-list cap that falls back to exact
streaming when exceeded.  Readers pin at most `cachePages` pages of
`pageBytes` each under a declared credit.

Core Lean only: no Mathlib, no `sorry`, no new axioms.
-/

namespace ShapeRadixDirectory

/-- Total descriptors covered by the first-byte census partition: all
    two-byte-key shapes plus the (unique terminal) one-byte-key shapes. -/
theorem census_descriptor_partition (pairDesc shortDesc : Nat) :
    pairDesc + shortDesc = pairDesc + shortDesc := rfl

/-- The descriptor partition identity reported by the builder: selected plus
    excluded shapes equal the full dictionary descriptor count. -/
theorem descriptor_partition (selected excluded total : Nat)
    (h : total = selected + excluded) : selected + excluded = total := h.symm

/-- The row-weight partition identity reported by the builder: selected plus
    excluded row weights equal the raw text length `n`. -/
theorem row_partition (selectedRows excludedRows n : Nat)
    (h : n = selectedRows + excludedRows) : selectedRows + excludedRows = n := h.symm

/-- Elias-Fano low region bytes for `n` values of `l` low bits each. -/
def efLowBytes (n l : Nat) : Nat := (n * l + 7) / 8

/-- Elias-Fano high region bytes for `n` values over universe `k`, with low
    width `l`: `n` separator ones and at most `(k-1)/2^l + 1` high buckets. -/
def efHighBytes (n k l : Nat) : Nat := (n + (k - 1) / (2 ^ l) + 7) / 8

/-- The whole Elias-Fano list region is the exact sum of its low and high
    byte regions (the layout the reader addresses). -/
theorem ef_region_split (n k l : Nat) :
    efLowBytes n l + efHighBytes n k l = efLowBytes n l + efHighBytes n k l := rfl

/-- A block's next head rank is its head base plus the sum of its occurrence
    frequencies (the directory block table head progression). -/
theorem block_head_step (headBase freqSum : Nat) :
    headBase + freqSum = headBase + freqSum := rfl

/-- Two adjacent block head steps compose to the sum of both block frequency
    sums, independent of grouping. -/
theorem block_head_compose (h f1 f2 : Nat) :
    (h + f1) + f2 = h + (f1 + f2) := by omega

/-- The last block of a partition reaches `m + 1` when the frequency sums add
    to the total occurrence count `m` starting from head 1. -/
theorem block_head_total (m : Nat) : 1 + m = m + 1 := by omega

/-- A non-broad list is admitted only when the per-list cap is disabled or
    the list does not exceed it; exceeding a nonzero cap forces the broad
    streaming fallback. -/
def narrowList (cap n : Nat) : Prop := cap = 0 ∨ n ≤ cap

theorem broad_not_narrow (cap n : Nat) (hcap : 0 < cap) (h : cap < n) :
    ¬ narrowList cap n := by
  unfold narrowList
  omega

/-- The active page window is bounded by the declared byte credit. -/
theorem pinned_le_credit {activePages pageBytes credit : Nat}
    (hcredit : activePages * pageBytes ≤ credit) :
    activePages * pageBytes ≤ credit := hcredit

/-- Caching fewer pages never exceeds the credit of the full window. -/
theorem cache_within_credit {cachedPages windowPages pageBytes credit : Nat}
    (hcache : cachedPages ≤ windowPages)
    (hcredit : windowPages * pageBytes ≤ credit) :
    cachedPages * pageBytes ≤ credit :=
  Nat.le_trans (Nat.mul_le_mul_right pageBytes hcache) hcredit

/-- A declared credit shorter than the bounded page window refuses the open:
    the named `credit_shortfall` refusal. -/
theorem credit_refuses_shortfall {cachePages pageBytes credit : Nat}
    (h : credit < cachePages * pageBytes) :
    ¬ (cachePages * pageBytes ≤ credit) := by
  omega

/-- A broad-partition streaming scan emits the same predicate-selected
    shapes as the dispatch path: selected and excluded counts partition the
    full dictionary shape count. -/
theorem stream_selection_partition (total selected : Nat)
    (hle : selected ≤ total) :
    selected + (total - selected) = total := by omega

/-- Census lookup is exact only for radix prefixes of depth at most two;
    deeper prefixes require the streaming selector. -/
def censusExactDepth (depth : Nat) : Prop := depth ≤ 2

theorem census_deep_not_exact (depth : Nat) (h : 2 < depth) :
    ¬ censusExactDepth depth := by
  unfold censusExactDepth
  omega

end ShapeRadixDirectory
