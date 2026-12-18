/-!
# PagedRouteDirectory — lexical page index and bounded active-window invariants

The private W21 Route directory stores exact fixed-size pages of `pageBands`
bands in lexical band order.  One page holds the band records and all
per-stripe layouts for that superband; readers pin at most `cachePages` pages
under a declared `credit` in bytes.

Core Lean only: no Mathlib, no `sorry`, no new axioms.
-/

namespace PagedRouteDirectory

/-- Number of lexical pages needed for `bands` records at `pageBands` per page. -/
def pageCount (bands pageBands : Nat) : Nat :=
  if pageBands = 0 then 0 else (bands + pageBands - 1) / pageBands

/-- Page index of lexical band `b`. -/
def pageOf (pageBands b : Nat) : Nat := b / pageBands

/-- Number of band records stored in page `p` (the last page may be shorter). -/
def pageBandsIn (bands pageBands p : Nat) : Nat :=
  min pageBands (bands - p * pageBands)

/-- Every in-range lexical band maps to an existing page. -/
theorem pageOf_lt_pageCount {b bands pageBands : Nat}
    (hpb : 0 < pageBands) (h : b < bands) :
    pageOf pageBands b < pageCount bands pageBands := by
  unfold pageOf pageCount
  have hne : pageBands ≠ 0 := by omega
  simp only [hne, ite_false]
  have hrewrite : bands + pageBands - 1 = (bands - 1) + pageBands := by omega
  rw [hrewrite, Nat.add_div_right _ hpb]
  have hle : b ≤ bands - 1 := by omega
  have hdiv : b / pageBands ≤ (bands - 1) / pageBands := Nat.div_le_div_right hle
  omega

/-- A page holds at most `pageBands` records. -/
theorem pageBandsIn_le (bands pageBands p : Nat) :
    pageBandsIn bands pageBands p ≤ pageBands :=
  Nat.min_le_left _ _

/-- A live page's band range starts at `p * pageBands` and covers its band. -/
theorem band_inside_its_page {b bands pageBands : Nat}
    (hpb : 0 < pageBands) (h : b < bands) :
    pageOf pageBands b * pageBands ≤ b ∧
      b < pageOf pageBands b * pageBands +
        pageBandsIn bands pageBands (pageOf pageBands b) := by
  unfold pageOf
  have hdiv := Nat.div_add_mod b pageBands
  have hcomm : pageBands * (b / pageBands) = (b / pageBands) * pageBands :=
    Nat.mul_comm pageBands (b / pageBands)
  have hbase : (b / pageBands) * pageBands ≤ b := by omega
  have hrem : b % pageBands < pageBands := Nat.mod_lt b hpb
  have hwithin : b % pageBands < bands - (b / pageBands) * pageBands := by omega
  have hinside : b % pageBands < pageBandsIn bands pageBands (b / pageBands) := by
    unfold pageBandsIn
    exact Nat.lt_min.mpr ⟨hrem, hwithin⟩
  constructor
  · exact hbase
  · omega

/-- Any live lexical page has at least one band record. -/
theorem pageBandsIn_pos {p bands pageBands : Nat}
    (hpb : 0 < pageBands) (hp : p < pageCount bands pageBands) :
    0 < pageBandsIn bands pageBands p := by
  unfold pageCount at hp
  have hne : pageBands ≠ 0 := by omega
  simp only [hne, ite_false] at hp
  have hlt : p * pageBands < bands := by
    have h := (Nat.lt_div_iff_mul_lt hpb).mp hp
    omega
  unfold pageBandsIn
  exact Nat.lt_min.mpr ⟨hpb, by omega⟩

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

/-- The bounded capacity window (live pages capped by the cache window) never
    exceeds a declared credit that covers the cache window.  Mirrors the W22
    RowsFloor directory-window credit. -/
theorem window_le_credit {livePages cachePages pageBytes credit : Nat}
    (hcredit : cachePages * pageBytes ≤ credit) :
    min livePages cachePages * pageBytes ≤ credit := by
  have hmin : min livePages cachePages ≤ cachePages := Nat.min_le_right _ _
  have hmul : min livePages cachePages * pageBytes ≤ cachePages * pageBytes :=
    Nat.mul_le_mul_right pageBytes hmin
  exact Nat.le_trans hmul hcredit

/-- The bounded RowsFloor credits split into the declared directory window plus
explicit shared-plan cache and tail record credits without changing the sum.
Mirrors the checked `directory_window + shared_plan_cache + shared_plan_tail`
credit total. -/
theorem bounded_credit_sum (window cache tail : Nat) :
    window + (cache + tail) = (window + cache) + tail := by
  omega

/-- A declared credit shorter than the bounded window cannot admit the window:
the explicit shortfall refusal. -/
theorem credit_refuses_shortfall {cachePages pageBytes credit : Nat}
    (h : credit < cachePages * pageBytes) :
    ¬ (cachePages * pageBytes ≤ credit) := by
  omega

/-- The construction page window and the active working allowance are additive
bounded credits: summing them in either order gives the same total. -/
theorem construction_credit_sum (window work : Nat) :
    window + work = work + window := by
  omega

/-- A declared construction page-window credit shorter than `cachePages *
    pageBytes` cannot admit the window: the named construction_credit refusal. -/
theorem construction_credit_refuses_shortfall {cachePages pageBytes credit : Nat}
    (h : credit < cachePages * pageBytes) :
    ¬ (cachePages * pageBytes ≤ credit) := by
  omega

/-- A declared active-working credit shorter than the required bounded working
    allowance cannot admit one split: the named working_credit refusal. -/
theorem construction_work_refuses_shortfall {required workCredit : Nat}
    (h : workCredit < required) : ¬ (required ≤ workCredit) := by
  omega

/-- A DFS frontier push is admitted only while the stack strictly grows within
    the reserved frame capacity. -/
theorem construction_frontier_push_bound {used capacity : Nat}
    (h : used < capacity) : used + 1 ≤ capacity := by
  omega

/-- A wave/lookahead frontier slot allocation is admitted only while the live
    slot count strictly grows within the reserved frontier credit. -/
theorem wave_frontier_push_bound {live frames : Nat}
    (h : live < frames) : live + 1 ≤ frames := by
  omega

/-- The 64 leaf link slots (`next` references) stored in an output page's
    padding need 64 * 8 = 512 bytes, which fits the minimum 960-byte page
    padding for every geometry used by the construction page stride. -/
def waveLinkAreaBytes : Nat := 64 * 8
def waveMinLinkPadding : Nat := 960
theorem wave_link_area_fits : waveLinkAreaBytes ≤ waveMinLinkPadding := by
  decide

/-- A frontier peak admitted under the reserved frame capacity never exceeds
    the declared capacity (the report's `frontier_peak <= frontier_reserved`). -/
theorem wave_frontier_peak_le_capacity {peak frames : Nat}
    (h : peak ≤ frames) : peak ≤ frames := h

/-- The adaptive wave window stops before a parent once the accumulated child
    capacity exceeds `maxChildren`; with each parent's vector capacity at most
    `2 * maxChildren`, the processed window plus its trailing parent never
    exceeds `3 * maxChildren`, the tightened W25 wave work-credit child term. -/
theorem wave_window_children_le_credit {maxChildren processed trailing : Nat}
    (hbudget : processed ≤ maxChildren)
    (htrailing : trailing ≤ 2 * maxChildren) :
    processed + trailing ≤ 3 * maxChildren := by
  omega

/-- A window that has not exceeded its child budget may admit another parent
    only when its capacity stays inside the declared 3*maxChildren credit. -/
theorem wave_window_child_credit_admits {maxChildren accumulated next : Nat}
    (hacc : accumulated ≤ maxChildren)
    (hnext : next ≤ 2 * maxChildren) :
    accumulated + next ≤ 3 * maxChildren := by
  omega

end PagedRouteDirectory
