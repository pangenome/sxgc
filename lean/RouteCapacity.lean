/-!
# RouteCapacity — fixed-grant slot-capacity clamp and the fit-only obstruction

Instrumentation of the M4/M5 Route geometry (`RANGE_NATIVE_PLAN_CAPACITY`,
`RANGE_NATIVE_CAPACITY`, `RANGE_NATIVE_POOL`) records three numbers per lane:

* preliminary slot capacity `S` fitted into the lane grant `G` by `RowsFloor`,
* requested Route target `R`,
* effective target `T = min R (3 * S / 4)`.

`effectiveTarget` is the exact clamp used by `rn::Engine` in
`xsa/runtime/pfp/range_native.cpp`.  The first group of theorems proves what
the clamp guarantees: `T <= S`, `T <= R`, and the quarter-capacity headroom
`4*T <= 3*S` that absorbs final-metadata growth (as observed when final slots
fall slightly below preliminary slots).

The second group is the arithmetic core of the stocktake's fit-only flat-layout
obstruction.  If a per-lane layout with `S` slots and `D` descriptors costs
`G - F >= a*S + b*D/S`, then multiplying by `S` gives
`(a*S^2 + b*D)^2 >= 4*a*b*D*S^2`, i.e. the minimum over `S` is at least
`2*sqrt(a*b*D)`.  `fit_only_square_lower_bound` proves the cross-multiplied
inequality directly over `Nat`, so a fixed grant cannot fit arbitrary `D`
without changing the layout (a bounded directory/active window, or refusal).

Lean core only: no Mathlib, no `sorry`, no new axioms.
-/

namespace RouteCapacity

/-- Exact effective Route target: request clamped to 3/4 of preliminary slots. -/
def effectiveTarget (request capacity : Nat) : Nat :=
  min request ((3 * capacity) / 4)

theorem effectiveTarget_le_request (request capacity : Nat) :
    effectiveTarget request capacity <= request := by
  unfold effectiveTarget
  exact Nat.min_le_left _ _

theorem effectiveTarget_le_capacity (request capacity : Nat) :
    effectiveTarget request capacity <= capacity := by
  unfold effectiveTarget
  have hquarter : (3 * capacity) / 4 <= capacity := by omega
  have hmin : min request ((3 * capacity) / 4) <= (3 * capacity) / 4 :=
    Nat.min_le_right _ _
  omega

/-- The clamp leaves at least a quarter of slot capacity outside the target. -/
theorem four_mul_effectiveTarget_le_three_mul_capacity
    (request capacity : Nat) :
    4 * effectiveTarget request capacity <= 3 * capacity := by
  unfold effectiveTarget
  have hmin : min request ((3 * capacity) / 4) <= (3 * capacity) / 4 :=
    Nat.min_le_right _ _
  have hquarter : 4 * ((3 * capacity) / 4) <= 3 * capacity := by omega
  omega

theorem effectiveTarget_eq_request_of_le (request capacity : Nat)
    (h : request <= (3 * capacity) / 4) :
    effectiveTarget request capacity = request := by
  unfold effectiveTarget
  exact Nat.min_eq_left h

theorem effectiveTarget_eq_quarter_of_ge (request capacity : Nat)
    (h : (3 * capacity) / 4 <= request) :
    effectiveTarget request capacity = (3 * capacity) / 4 := by
  unfold effectiveTarget
  exact Nat.min_eq_right h

/-- `(a+b)^2 = a^2 + 2ab + b^2` over `Nat`. -/
theorem sq_add (a b : Nat) :
    (a + b) * (a + b) = a * a + 2 * (a * b) + b * b := by
  rw [Nat.add_mul, Nat.mul_add, Nat.mul_add, Nat.mul_comm b a]
  have h2 : 2 * (a * b) = a * b + a * b := by rw [Nat.two_mul]
  omega

private theorem mul_ac_22 (x : Nat) : (2 * x) * (2 * x) = 4 * (x * x) := by
  ac_rfl

private theorem mul_ac_2_2 (x d : Nat) : 2 * ((2 * x) * d) = 4 * (x * d) := by
  ac_rfl

private theorem mul_dist4 (x d : Nat) :
    4 * x * (x + d) = 4 * (x * x) + 4 * (x * d) := by
  rw [Nat.mul_add, Nat.mul_assoc, Nat.mul_assoc]

private theorem mul_dist4_right (y d : Nat) :
    4 * (y + d) * y = 4 * (y * y) + 4 * (y * d) := by
  rw [Nat.mul_assoc, Nat.add_mul, Nat.mul_add, Nat.mul_comm d y]

/-- AM-GM for two naturals: `4xy <= (x+y)^2`. -/
theorem four_mul_le_sq_add (x y : Nat) :
    (x + y) * (x + y) >= 4 * x * y := by
  cases Nat.le_total x y with
  | inl h =>
    let d := y - x
    have hy : y = x + d := by omega
    rw [hy]
    have hsum : x + (x + d) = 2 * x + d := by omega
    rw [hsum, sq_add (2 * x) d, mul_ac_22 x, mul_ac_2_2 x d, mul_dist4 x d]
    omega
  | inr h =>
    let d := x - y
    have hx : x = y + d := by omega
    rw [hx]
    have hsum : y + d + y = 2 * y + d := by omega
    rw [hsum, sq_add (2 * y) d, mul_ac_22 y, mul_ac_2_2 y d, mul_dist4_right y d]
    omega

/-- Cross-multiplied fit-only obstruction with `a = 48 + 8/63 + ... <= 57`,
`b = 5168` bytes/band per stripe set, `S` slots and `D` descriptors:
`(a*S^2 + b*D)^2 >= 4*a*b*D*S^2`. -/
theorem fit_only_square_lower_bound (a b slots descriptors : Nat) :
    (a * slots * slots + b * descriptors) *
      (a * slots * slots + b * descriptors)
      >= 4 * a * b * descriptors * slots * slots := by
  have h := four_mul_le_sq_add (a * slots * slots) (b * descriptors)
  have hr : 4 * (a * slots * slots) * (b * descriptors)
      = 4 * a * b * descriptors * slots * slots := by ac_rfl
  rw [hr] at h
  exact h


/-- Byte-credit admission: if each concurrent unit needs `unit > 0` bytes
and `tasks` concurrent units fit inside `credit`, then `tasks` is at most
`credit / unit`.  Mirrors `refine_parallel` admitting classification histograms
or encoder fan-out batches only while their byte credit fits. -/
theorem credit_task_bound (credit unit tasks : Nat) (hpos : 0 < unit)
    (h : tasks * unit <= credit) : tasks <= credit / unit := by
  exact (Nat.le_div_iff_mul_le hpos).2 h

/-- Explicit refusal below one unit: a credit smaller than a single unit
admits no positive number of concurrent units.  Mirrors
`PFP_ROUTE_REFINE_REFUSED kind=classify_credit|encode_credit` when the
declared byte budget cannot hold one minimum task. -/
theorem credit_refuses_below_unit (credit unit : Nat)
    (h : credit < unit) : ∀ n : Nat, 0 < n -> ¬ (n * unit <= credit) := by
  intro n hn hfit
  have hle : unit <= n * unit := by
    have := Nat.mul_le_mul_right unit hn
    simpa using this
  omega

/-- Fixed lexical window arithmetic: a wave of `n` nodes processed in
windows of positive width `W` needs `ceil(n / W)` windows, each of at most
`W` nodes.  Mirrors `PARALLEL_ROUTE_WINDOW` in `refine_parallel`, where the
extent allocation/encode/release window is a constant independent of the
pool size and byte credits. -/
def windowCount (W n : Nat) : Nat := (n + W - 1) / W

/-- Positive fixed windows cover every node of the wave: no node is left
unprocessed at a window boundary. -/
theorem windowCount_cover (W n : Nat) (hW : 0 < W) :
    n <= windowCount W n * W := by
  unfold windowCount
  have hdm := Nat.div_add_mod (n + W - 1) W
  have hmod : (n + W - 1) % W < W := Nat.mod_lt _ hW
  rw [Nat.mul_comm] at hdm
  omega

/-- A fixed window cannot need more windows than there are wave nodes. -/
theorem windowCount_le_nodes (W n : Nat) (hW : 0 < W) :
    windowCount W n <= n := by
  unfold windowCount
  cases n with
  | zero =>
    have hzero : (0 + W - 1) / W = 0 := by
      apply Nat.div_eq_of_lt
      omega
    rw [hzero]
    exact Nat.le_refl 0
  | succ k =>
    have hle : k + 1 + W - 1 <= W * (k + 1) := by
      have hk : k <= W * k := Nat.le_mul_of_pos_left k hW
      rw [Nat.mul_add, Nat.mul_one]
      omega
    exact Nat.div_le_of_le_mul hle

/-- Bins emitted by a bounded first-divergence window of `L` digits: one
`lower(h)` and one `higher(h)` bin per divergence position plus the `match`
bin.  Mirrors the hard `PARALLEL_LOOKAHEAD_BINS = 2*256 + 1 = 513` cap in
`refine_lookahead`. -/
def lookaheadBins (L : Nat) : Nat := 2 * L + 1

/-- A window bounded by the hard lookahead cap never exceeds the declared
per-parent bin fan-out cap. -/
theorem lookaheadBins_le_hard_cap (L : Nat) (h : L <= 256) :
    lookaheadBins L <= 513 := by
  unfold lookaheadBins
  omega

/-- A matching lookahead window of `L` digits advances the proven common
prefix width from `w` to `w + L`; mirrors the `match` band width in
`refine_lookahead`. -/
def lookaheadWidth (w L : Nat) : Nat := w + L

/-- A nonempty lookahead window strictly advances the proven prefix, so a
single-bucket no-divergence step makes bounded progress one block at a time. -/
theorem lookaheadWidth_gt (w L : Nat) (h : 0 < L) :
    w < lookaheadWidth w L := by
  unfold lookaheadWidth
  omega

#eval ("RouteCapacity: effectiveTarget(100, 18) = " ++
  toString (effectiveTarget 100 18) ++ "; effectiveTarget(10, 18) = " ++
  toString (effectiveTarget 10 18))

#print axioms effectiveTarget_le_capacity
#print axioms four_mul_effectiveTarget_le_three_mul_capacity
#print axioms four_mul_le_sq_add
#print axioms fit_only_square_lower_bound
#print axioms credit_task_bound
#print axioms credit_refuses_below_unit
#print axioms windowCount_cover
#print axioms windowCount_le_nodes
#print axioms lookaheadBins_le_hard_cap
#print axioms lookaheadWidth_gt

end RouteCapacity
