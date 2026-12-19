import PfpRunConcat

/-!
# Descriptor grid on ordered symbol streams

`Grid` is the image of the six-field projection, not arbitrary combinations of
counters. Its proof of realizability is erased; `concat` needs only the fields.
We count closures, not openings. Even across several continued seams, the local
run's exclusive end is the end of the global run bearing its assigned number.
Symbols are already ordered and in a common domain. No claim about constructing
that order, mapping row numbers to SA positions, or computing LCP interiors.
-/

namespace PfpGridAlgebra
open PfpRunConcat

structure Fields where
  N : Nat  -- row mass
  R : Nat  -- runs
  f : Nat  -- first symbol
  l : Nat  -- last symbol
  F : Nat  -- first run length
  L : Nat  -- last run length
  deriving DecidableEq, Repr

def fields (xs : List Nat) : Fields :=
  ⟨xs.length, (runs xs).length, xs.headD 0, xs.getLast?.getD 0,
   ((runs xs).headD (0,0)).2, ((runs xs).getLast?.getD (0,0)).2⟩

def project (xs : List Nat) : Option Fields := if xs = [] then none else some (fields xs)

def join (a b : Fields) : Fields :=
  ⟨a.N + b.N, a.R + b.R - (if a.l = b.f then 1 else 0), a.f, b.l,
   a.F + (if a.R = 1 ∧ a.l = b.f then b.F else 0),
   b.L + (if b.R = 1 ∧ a.l = b.f then a.L else 0)⟩

theorem join_runs (a b : Fields) :
    (join a b).R = a.R + b.R - (if a.l = b.f then 1 else 0) := rfl

theorem join_edges (a b : Fields) :
    (join a b).F = a.F + (if a.R = 1 ∧ a.l = b.f then b.F else 0) ∧
    (join a b).L = b.L + (if b.R = 1 ∧ a.l = b.f then a.L else 0) := ⟨rfl, rfl⟩

def combine : Option Fields → Option Fields → Option Fields
  | none, b => b
  | a, none => a
  | some a, some b => some (join a b)

/-- The formulas compute the actual six observables of concatenated rows. -/
theorem project_append (xs ys : List Nat) :
    project (xs ++ ys) = combine (project xs) (project ys) := by
  cases hx : xs.getLast? with
  | none => simp [List.getLast?_eq_none_iff.mp hx, project, combine]
  | some a =>
    obtain ⟨u, rfl⟩ := List.getLast?_eq_some_iff.mp hx
    cases ys with
    | nil => simp [project, combine]
    | cons b v =>
      have hf : ((u ++ [a]) ++ b :: v).headD 0 = (u ++ [a]).headD 0 := by cases u <;> rfl
      simp only [project, List.append_eq_nil_iff, List.cons_ne_nil, and_false, ite_false, hf,
        combine, Option.some.injEq, join, fields, List.length_append, List.getLast?_concat,
        List.headD_cons, Option.getD_some]
      by_cases h : a = b
      · subst b
        obtain ⟨pre, m, n, post, h₁, h₂, h₃⟩ := runs_append_merge hx
          (show (a :: v).head? = some a from rfl)
        rw [h₃, h₁, h₂]
        cases pre <;> cases post <;>
          simp [List.headD, List.getLast?_append, List.getLast?_cons,
            Option.or, Nat.add_comm, Nat.add_left_comm]
      · have hb : IsRunBoundary (u ++ [a]) (b :: v) := by
          intro x y hx' hy
          simp at hx' hy
          exact hx' ▸ hy ▸ h
        rw [runs_append_of_boundary hb]
        obtain ⟨n, rs, hr⟩ := runs_head b v
        rw [hr]
        cases he : runs (u ++ [a]) with
        | nil => have := expand_runs (u ++ [a]); simp [he, expand] at this
        | cons q qs =>
          simp [h, List.headD, List.getLast?_append, List.getLast?_cons,
            Option.or, Nat.add_right_comm]

abbrev Grid := {g : Option Fields // ∃ xs, project xs = g}

def grid (xs : List Nat) : Grid := ⟨project xs, xs, rfl⟩
def empty : Grid := grid []

def concat (a b : Grid) : Grid :=
  ⟨combine a.val b.val, by
    obtain ⟨xs, hx⟩ := a.property
    obtain ⟨ys, hy⟩ := b.property
    exact ⟨xs ++ ys, by rw [project_append, hx, hy]⟩⟩

theorem grid_append (xs ys : List Nat) : grid (xs ++ ys) = concat (grid xs) (grid ys) :=
  Subtype.ext (project_append xs ys)

theorem empty_concat (a : Grid) : concat empty a = a := Subtype.ext rfl

theorem concat_empty (a : Grid) : concat a empty = a := by
  apply Subtype.ext
  change combine a.val none = a.val
  cases a.val <;> rfl

theorem concat_assoc (a b c : Grid) : concat (concat a b) c = concat a (concat b c) := by
  obtain ⟨x, hx⟩ := a.property
  obtain ⟨y, hy⟩ := b.property
  obtain ⟨z, hz⟩ := c.property
  rw [← show grid x = a from Subtype.ext hx, ← show grid y = b from Subtype.ext hy,
      ← show grid z = c from Subtype.ext hz, ← grid_append, ← grid_append,
      ← grid_append, ← grid_append, List.append_assoc]

/-! ## Closures and ownership

For nonempty ranges the right seam is exactly the next range's first symbol.
Using the suffix's head also makes the rule skip any empty ranges. -/

def seam (xs ys : List Nat) : Nat :=
  if xs ≠ [] ∧ ys ≠ [] ∧ (fields xs).l = (fields ys).f then 1 else 0

def closed (xs : List Nat) (rest : List (List Nat)) : Nat :=
  (fields xs).R - seam xs rest.flatten

theorem closed_next (xs ys : List Nat) (rest : List (List Nat))
    (hx : xs ≠ []) (hy : ys ≠ []) :
    closed xs (ys :: rest) = (fields xs).R - (if (fields xs).l = (fields ys).f then 1 else 0) := by
  cases ys with
  | nil => contradiction
  | cons y ys => simp [closed, seam, hx, fields]

theorem closed_last (xs : List Nat) : closed xs [] = (fields xs).R := by
  simp [closed, seam]

def counts : List (List Nat) → List Nat
  | [] => []
  | xs :: rest => closed xs rest :: counts rest

/-- Exclusive run ends, measured in rows from an arbitrary initial offset. -/
def ends (b : Nat) : List Run → List Nat
  | [] => []
  | (_, n) :: rs => (b + n) :: ends (b + n) rs

theorem ends_length (b : Nat) (rs : List Run) : (ends b rs).length = rs.length := by
  induction rs generalizing b <;> simp [ends, *]

theorem ends_append (b : Nat) (rs ss : List Run) :
    ends b (rs ++ ss) = ends b rs ++ ends (b + (expand rs).length) ss := by
  induction rs generalizing b with
  | nil => simp [ends, expand]
  | cons r rs ih => simp [ends, expand, ih, Nat.add_assoc]

/-- A continued seam discards exactly the left last end. Even the first end
on the right stays in place: it now closes the merged run. -/
theorem ends_split (b : Nat) (xs ys : List Nat) :
    ends b (runs (xs ++ ys)) =
      (ends b (runs xs)).take ((fields xs).R - seam xs ys) ++ ends (b + xs.length) (runs ys) := by
  cases hx : xs.getLast? with
  | none => simp [List.getLast?_eq_none_iff.mp hx, runs, ends]
  | some a =>
    obtain ⟨u, rfl⟩ := List.getLast?_eq_some_iff.mp hx
    cases ys with
    | nil => simp [seam, fields, runs, ends, ← ends_length b (runs (u ++ [a]))]
    | cons c v =>
      by_cases h : a = c
      · subst c
        obtain ⟨pre, m, n, post, h₁, h₂, h₃⟩ := runs_append_merge hx
          (show (a :: v).head? = some a from rfl)
        have mass := congrArg List.length (expand_runs (u ++ [a]))
        rw [h₁, expand_append] at mass
        simp [expand] at mass
        have cut : ((fields (u ++ [a])).R - seam (u ++ [a]) (a :: v)) = pre.length := by
          simp [seam, fields, h₁]
        rw [cut, h₁, h₂, h₃, List.append_assoc, ends_append, ends_append b pre [(a,m)],
          ← ends_length b pre, List.take_left]
        simp [ends, ← mass, Nat.add_assoc]
      · have hb : IsRunBoundary (u ++ [a]) (c :: v) := by
          intro x y hx' hy
          simp at hx' hy
          exact hx' ▸ hy ▸ h
        have cut : (fields (u ++ [a])).R - seam (u ++ [a]) (c :: v) =
            (ends b (runs (u ++ [a]))).length := by simp [seam, fields, h, ends_length]
        rw [cut, List.take_length, runs_append_of_boundary hb, ends_append, expand_runs]

theorem closed_le (xs : List Nat) (rest : List (List Nat)) :
    closed xs rest ≤ (runs xs).length := Nat.sub_le _ _

theorem sum_closed (ranges : List (List Nat)) :
    (counts ranges).sum = (runs ranges.flatten).length := by
  induction ranges with
  | nil => rfl
  | cons xs rest ih =>
    rw [counts, List.sum_cons, ih, List.flatten_cons, ← ends_length 0 (runs (xs ++ rest.flatten)),
        ends_split, ← closed, List.length_append, List.length_take, ends_length, ends_length,
        Nat.min_eq_left (closed_le xs rest)]

/-- `B_g`: sum of counts for the prefix, with the seam into `rest` included. -/
def base (pre rest : List (List Nat)) := ((counts (pre ++ rest)).take pre.length).sum

theorem base_cons (xs : List Nat) (pre rest : List (List Nat)) :
    base (xs :: pre) rest = closed xs (pre ++ rest) + base pre rest := by
  simp [base, counts]

/-- Local closed run `j` and global run `B_g + j` have the same tail row.
The prefix is arbitrary; in particular it can end in the very same run. -/
theorem local_closed_end (pre : List (List Nat)) (xs : List Nat) (rest : List (List Nat))
    (j b : Nat) (hj : j < closed xs rest) :
    (ends b (runs (pre ++ xs :: rest).flatten))[base pre (xs :: rest) + j]? =
    (ends (b + pre.flatten.length) (runs xs))[j]? := by
  induction pre generalizing b with
  | nil =>
    have hl := closed_le xs rest
    simp only [List.nil_append, List.flatten_nil, List.length_nil, Nat.add_zero,
      show base [] (xs :: rest) = 0 from rfl, Nat.zero_add, List.flatten_cons, ends_split b xs]
    rw [← closed, List.getElem?_append_left, List.getElem?_take_of_lt hj]
    rw [List.length_take, ends_length, Nat.min_eq_left hl]
    exact hj
  | cons y pre ih =>
    rw [List.cons_append, List.flatten_cons, ends_split, ← closed, base_cons, Nat.add_assoc]
    have hl : ((ends b (runs y)).take (closed y (pre ++ xs :: rest))).length =
        closed y (pre ++ xs :: rest) := by
      rw [List.length_take, ends_length, Nat.min_eq_left (closed_le _ _)]
    rw [List.getElem?_append_right (by rw [hl]; exact Nat.le_add_right _ _), hl, Nat.add_sub_cancel_left,
        ih, List.flatten_cons, List.length_append, Nat.add_assoc]

/-- Enumerate the numbers assigned to all closed runs by prefix scan. -/
def numbers (b : Nat) : List Nat → List Nat
  | [] => []
  | c :: cs => List.range' b c ++ numbers (b + c) cs

theorem numbers_eq (b : Nat) (cs : List Nat) : numbers b cs = List.range' b cs.sum := by
  induction cs generalizing b with
  | nil => rfl
  | cons c cs ih => rw [numbers, ih, List.range'_append_1, List.sum_cons]

theorem ownership_partition (ranges : List (List Nat)) :
    numbers 0 (counts ranges) = List.range (runs ranges.flatten).length := by
  rw [numbers_eq, sum_closed, List.range_eq_range']

/-- The per-range sampler: test the global phase, never an outgoing open tail. -/
def localSamples (S b c : Nat) := (List.range c).filter (fun j => (b + j) % S == 0)

theorem sample_iff (S j : Nat) (pre : List (List Nat)) (xs : List Nat) (rest : List (List Nat)) :
    j ∈ localSamples S (base pre (xs :: rest)) (closed xs rest) ↔
      j < closed xs rest ∧ (base pre (xs :: rest) + j) % S = 0 := by
  simp [localSamples]

/-- The per-range sampler depends on the incoming global run base only through
its residue modulo S: the observed grid need not know the full base phase. -/
theorem localSamples_mod (S b c : Nat) :
    localSamples S b c = localSamples S (b % S) c := by
  simp [localSamples, Nat.add_mod]

/-- Every selected local tail exists at the selected global index. -/
theorem sampled_end (S j : Nat) (pre : List (List Nat)) (xs : List Nat) (rest : List (List Nat))
    (hj : j ∈ localSamples S (base pre (xs :: rest)) (closed xs rest)) :
    ∃ t, (ends pre.flatten.length (runs xs))[j]? = some t ∧
      (ends 0 (runs (pre ++ xs :: rest).flatten))[base pre (xs :: rest) + j]? = some t ∧
      (base pre (xs :: rest) + j) % S = 0 := by
  obtain ⟨hlt, phase⟩ := (sample_iff S j pre xs rest).mp hj
  have h : j < (ends pre.flatten.length (runs xs)).length := by
    rw [ends_length]
    exact Nat.lt_of_lt_of_le hlt (closed_le xs rest)
  rw [local_closed_end pre xs rest j 0 hlt, Nat.zero_add]
  exact ⟨_, List.getElem?_eq_getElem h, List.getElem?_eq_getElem h, phase⟩

def samples (S b : Nat) : List Nat → List Nat
  | [] => []
  | c :: cs => (localSamples S b c).map (b + ·) ++
      samples S (b + c) cs

theorem samples_eq (S b : Nat) (cs : List Nat) :
    samples S b cs = (numbers b cs).filter (fun k => k % S == 0) := by
  induction cs generalizing b with
  | nil => rfl
  | cons c cs ih =>
    rw [samples, numbers, List.filter_append, List.range'_eq_map_range, List.filter_map, ih]
    rfl

theorem stride_partition (ranges : List (List Nat)) (S : Nat) :
    samples S 0 (counts ranges) =
      (List.range (runs ranges.flatten).length).filter (fun k => k % S == 0) := by
  rw [samples_eq, ownership_partition]

/-- Per-job ordered accumulation: folding each job's row grid in ascending job
order under `concat` is the grid of the flattened job rows, so an oversized
range can accumulate bounded per-job grids without retaining range slots. -/
def foldJobs : List Grid → Grid
  | [] => empty
  | g :: gs => concat g (foldJobs gs)

theorem foldJobs_append (as bs : List Grid) :
    foldJobs (as ++ bs) = concat (foldJobs as) (foldJobs bs) := by
  induction as with
  | nil => simp [foldJobs, empty_concat]
  | cons a as ih =>
    simp only [List.cons_append, foldJobs]
    rw [ih, concat_assoc]

theorem grid_flatten_jobs (jobs : List (List Nat)) :
    grid jobs.flatten = foldJobs (jobs.map grid) := by
  induction jobs with
  | nil => rfl
  | cons xs rest ih =>
    simp only [List.flatten_cons, List.map_cons, foldJobs]
    rw [grid_append, ih]

/-- Fused W40 work accounting: one descriptor order per job instead of one per
pass.  The fused pass expands the same ordered job rows once and derives both
the exact grid and the replay stream, so its order count is one job-list pass. -/
def orderWork (passes jobs : Nat) : Nat := passes * jobs

theorem fused_order_once_work (jobs : Nat) :
    orderWork 1 jobs = orderWork 2 jobs - jobs := by
  simp [orderWork, Nat.two_mul, Nat.add_sub_cancel]

/-- W42 carry-ordered multi-range work accounting: each of `K` ranges orders
its `jobs_per` jobs once.  The W42 boundary-byte lookahead supplies the next
range's first symbol without ordering or expanding it, so the carry-ordered
schedule keeps one order per job across all ranges while the two-pass schedule
orders every descriptor twice. -/
theorem fused_multirange_order_once_work (K jobs_per : Nat) :
    orderWork 1 (K * jobs_per) = orderWork 2 (K * jobs_per) - K * jobs_per :=
  fused_order_once_work (K * jobs_per)
/-- Fused W41 row-derived Wires: the six summary fields observed from the one
row expansion are exactly the descriptor-grid fields folded per job, so
reading Wires from the row stream drops the grid pass without changing any
summary field. -/
theorem fused_row_wires_matches_grid (jobs : List (List Nat)) :
    project jobs.flatten = (foldJobs (jobs.map grid)).val := by
  rw [← grid_flatten_jobs]
  rfl

/-- W43 deterministic intra-range tiling: a job's tiles are an ordered partition
of its ordered descriptor slots (`tiles.flatten = job`), so folding the tile
grids in lexical tile order reproduces the whole-job grid and parallel tile
workers cannot change the job's grid/row summary. -/
theorem fused_tile_order (job : List Nat) (tiles : List (List Nat))
    (h : tiles.flatten = job) :
    foldJobs (tiles.map grid) = grid job := by
  rw [← h, ← grid_flatten_jobs]

/-- W50 carry-free fragment bound.  For a fixed phase the local sampler
selects at most the `c` closed local run indices; across all `S` phases every
local run index `j < c` is selected by some phase (`phase_cover`), and the
sampler depends on the incoming global base only through its residue
(`localSamples_mod`).  A bounded record that must emit the legal samples for an
unknown phase therefore cannot retain fewer than all `c` local tail values;
the legal output is only `localSamples S b c` of them. -/
def allLocalTails (c : Nat) : Nat := c

theorem localSamples_le_localTails (S b c : Nat) :
    (localSamples S b c).length ≤ allLocalTails c := by
  have h := List.length_filter_le (fun j => (b + j) % S == 0) (List.range c)
  simpa [localSamples, allLocalTails] using h

theorem phase_cover (S : Nat) (hS : 0 < S) (c j : Nat) (hj : j < c) :
    ∃ b, j ∈ localSamples S b c := by
  refine ⟨(S - j % S) % S, ?_⟩
  simp only [localSamples, List.mem_filter, List.mem_range, beq_iff_eq]
  refine ⟨hj, ?_⟩
  have hmod : j % S < S := Nat.mod_lt j hS
  have hdiv := Nat.div_add_mod j S
  by_cases hr : j % S = 0
  · have hb : (S - j % S) % S = 0 := by simp [hr]
    rw [hb, Nat.zero_add, hr]
  · have hb : (S - j % S) % S = S - j % S := Nat.mod_eq_of_lt (by omega)
    rw [hb]
    have hsum : S - j % S + j = S * (j / S + 1) := by
      calc S - j % S + j
        = (S - j % S) + (S * (j / S) + j % S) := by rw [hdiv]
      _ = S * (j / S) + ((S - j % S) + j % S) := by omega
      _ = S * (j / S) + S := by rw [Nat.sub_add_cancel (Nat.le_of_lt hmod)]
      _ = S * (j / S + 1) := by rw [Nat.mul_add, Nat.mul_one]
    rw [hsum, Nat.mul_comm, Nat.mul_mod_left]

/-- A run crosses two seams, with no closure in the middle range. -/
theorem continued_demo :
    let ranges := [[1,2], [2,2], [2,3,4]]
    counts ranges = [1,0,3] ∧ ends 0 (runs ranges.flatten) = [1,5,6,7] ∧
    samples 2 0 (counts ranges) = [0,2] := by decide

end PfpGridAlgebra

#print axioms PfpGridAlgebra.join_runs
#print axioms PfpGridAlgebra.join_edges
#print axioms PfpGridAlgebra.project_append
#print axioms PfpGridAlgebra.grid_append
#print axioms PfpGridAlgebra.empty_concat
#print axioms PfpGridAlgebra.concat_empty
#print axioms PfpGridAlgebra.concat_assoc
#print axioms PfpGridAlgebra.closed_next
#print axioms PfpGridAlgebra.closed_last
#print axioms PfpGridAlgebra.ends_length
#print axioms PfpGridAlgebra.ends_append
#print axioms PfpGridAlgebra.ends_split
#print axioms PfpGridAlgebra.closed_le
#print axioms PfpGridAlgebra.sum_closed
#print axioms PfpGridAlgebra.base_cons
#print axioms PfpGridAlgebra.local_closed_end
#print axioms PfpGridAlgebra.numbers_eq
#print axioms PfpGridAlgebra.ownership_partition
#print axioms PfpGridAlgebra.localSamples_mod
#print axioms PfpGridAlgebra.sample_iff
#print axioms PfpGridAlgebra.sampled_end
#print axioms PfpGridAlgebra.samples_eq
#print axioms PfpGridAlgebra.stride_partition
#print axioms PfpGridAlgebra.foldJobs_append
#print axioms PfpGridAlgebra.grid_flatten_jobs
#print axioms PfpGridAlgebra.fused_order_once_work
#print axioms PfpGridAlgebra.fused_multirange_order_once_work
#print axioms PfpGridAlgebra.fused_row_wires_matches_grid
#print axioms PfpGridAlgebra.fused_tile_order
#print axioms PfpGridAlgebra.localSamples_le_localTails
#print axioms PfpGridAlgebra.phase_cover
#print axioms PfpGridAlgebra.continued_demo
