/-!
# PfpRunConcat — run-length encodings concatenate across band cuts

Soundness of band-parallel container writing. A band writer emits the BWT of one
input band as a run-length encoding of maximal equal-symbol blocks; the container
is the concatenation of those per-band encodings. That is only the encoding of the
whole sequence if no BWT run *spans* a band cut, and a run cannot span a cut placed
where the symbol changes. This file proves exactly that, over `List Nat` and Lean
core only (no Mathlib).

* `runs xs` — maximal equal-symbol blocks of `xs`, as `(symbol, length)` pairs,
  left to right.
* `expand rs` — the inverse decoder; `expand (runs xs) = xs` (`expand_runs`).
* `IsRunBoundary ys zs` — the cut `ys | zs` is a run boundary: the last symbol of
  `ys` differs from the first symbol of `zs`. Empty sides carry no symbol, so both
  empty cases hold vacuously.

Theorems:

* (a) `runs_append_of_boundary` — at a run boundary,
  `runs (ys ++ zs) = runs ys ++ runs zs`. So per-band encodings concatenate.
* (b) `runs_append_merge` — at a cut that is *not* a run boundary (equal boundary
  symbols), exactly two entries of `runs ys ++ runs zs` merge, into
  `(a, n1 + n2)`, and every other entry is untouched.
* (c) `expand_runs_append_of_boundary` — consequently the concatenated per-band
  encodings decode to `ys ++ zs`, i.e. to the whole sequence.
* (d) `demo_*` — the worked instance `[1,1,2,2,2,3]` with one boundary cut and one
  non-boundary cut.
-/

namespace PfpRunConcat

/-- One run: a symbol and its length. -/
abbrev Run : Type := Nat × Nat

/-- Push a run onto the front of a run list, merging it with the head run when the
symbols agree. Only the front can merge, which is what makes `runs` structural. -/
def push (p : Run) (rs : List Run) : List Run :=
  match rs with
  | [] => [p]
  | q :: qs => if p.1 = q.1 then (q.1, p.2 + q.2) :: qs else p :: q :: qs

/-- Maximal equal-symbol blocks of a sequence, left to right, as `(symbol, length)`
pairs. Built from the right, so the first block absorbs the rest. -/
def runs : List Nat → List Run
  | [] => []
  | a :: t => push (a, 1) (runs t)

/-- Decode a run list back into the symbol sequence. -/
def expand : List Run → List Nat
  | [] => []
  | (a, n) :: rs => List.replicate n a ++ expand rs

/-- The cut `ys | zs` is a run boundary: the last symbol of `ys` differs from the
first symbol of `zs`. An empty `ys` (resp. `zs`) has no last (resp. first) symbol,
so those cuts satisfy the condition vacuously — this matches "`ys = []` or `zs = []`
or the boundary symbols differ". -/
def IsRunBoundary (ys zs : List Nat) : Prop :=
  ∀ a b, ys.getLast? = some a → zs.head? = some b → a ≠ b

/-- The boundary condition in the form `ys = [] ∨ zs = [] ∨` the boundary symbols
differ: equivalent to `IsRunBoundary`, since an empty side has no boundary symbol. -/
theorem isRunBoundary_iff (ys zs : List Nat) :
    IsRunBoundary ys zs ↔
      ys = [] ∨ zs = [] ∨ ∀ a b, ys.getLast? = some a → zs.head? = some b → a ≠ b := by
  constructor
  · intro h
    exact Or.inr (Or.inr h)
  · rintro (rfl | rfl | h)
    · intro a b ha _
      simp at ha
    · intro a b _ hb
      simp at hb
    · exact h

/-! ## Push and decode -/

/-- `push` merges only at the front, so it distributes over an append whose left
part is nonempty. -/
theorem push_append (p : Run) (u v : List Run) (hu : u ≠ []) :
    push p (u ++ v) = push p u ++ v := by
  cases u with
  | nil => exact absurd rfl hu
  | cons q qs =>
    obtain ⟨b, m⟩ := q
    show (if p.1 = b then (b, p.2 + m) :: (qs ++ v) else p :: (b, m) :: (qs ++ v)) =
      (if p.1 = b then (b, p.2 + m) :: qs else p :: (b, m) :: qs) ++ v
    by_cases h : p.1 = b <;> simp [h]

/-- Decoding distributes over concatenation of encodings: this is the step that
makes per-band encodings add up. -/
theorem expand_append : ∀ (u v : List Run), expand (u ++ v) = expand u ++ expand v
  | [], v => by simp [expand]
  | (a, n) :: u, v => by
    show List.replicate n a ++ expand (u ++ v) =
      (List.replicate n a ++ expand u) ++ expand v
    rw [expand_append u v, List.append_assoc]

/-- Prepending run `(a, 1)` to an encoding prepends exactly the symbol `a` on
decode, whether or not it merges with the head run. -/
theorem expand_push (a : Nat) (rs : List Run) : expand (push (a, 1) rs) = a :: expand rs := by
  cases rs with
  | nil => rfl
  | cons q qs =>
    obtain ⟨b, n⟩ := q
    by_cases h : a = b
    · subst h
      have hlen : 1 + n = n + 1 := Nat.add_comm 1 n
      simp [push, expand, hlen, List.replicate_succ]
    · simp [push, expand, h]

/-- (part of c) The decoder inverts the encoder. -/
theorem expand_runs (xs : List Nat) : expand (runs xs) = xs := by
  induction xs with
  | nil => rfl
  | cons a t ih => simp only [runs, expand_push, ih]

/-- An encoding of a nonempty sequence is nonempty. -/
theorem runs_cons_ne_nil (b : Nat) (t : List Nat) : runs (b :: t) ≠ [] := by
  have h : runs (b :: t) = push (b, 1) (runs t) := rfl
  rw [h]
  cases hr : runs t with
  | nil => simp [push]
  | cons q qs =>
    obtain ⟨c, m⟩ := q
    by_cases hbc : b = c <;> simp [push, hbc]

/-- The first run of an encoding carries the first symbol of the sequence. -/
theorem runs_head (b : Nat) (t : List Nat) : ∃ n rs, runs (b :: t) = (b, n) :: rs := by
  have h : runs (b :: t) = push (b, 1) (runs t) := rfl
  rw [h]
  cases hr : runs t with
  | nil => exact ⟨1, [], by simp [push]⟩
  | cons q qs =>
    obtain ⟨c, m⟩ := q
    by_cases hbc : b = c
    · subst hbc
      exact ⟨1 + m, qs, by simp [push]⟩
    · exact ⟨1, (c, m) :: qs, by simp [push, hbc]⟩

/-! ## (a) A run cannot span a cut placed where the symbol changes -/

/-- (a) At a run boundary the encoding of the concatenation is the concatenation
of the encodings: no run spans the cut. This is the theorem that makes band-parallel
container writing sound — bands cut where the symbol changes can be encoded
independently and their encodings concatenated. -/
theorem runs_append_of_boundary {ys zs : List Nat} (h : IsRunBoundary ys zs) :
    runs (ys ++ zs) = runs ys ++ runs zs := by
  induction ys with
  | nil => rfl
  | cons a t ih =>
    cases t with
    | nil =>
      cases zs with
      | nil => rfl
      | cons b s =>
        obtain ⟨n, rs, hb⟩ := runs_head b s
        have hab : a ≠ b := h a b rfl rfl
        show push (a, 1) (runs (b :: s)) = [(a, 1)] ++ runs (b :: s)
        rw [hb]
        simp [push, hab]
    | cons c t' =>
      have h' : IsRunBoundary (c :: t') zs := by
        intro x y hx hy
        exact h x y (by rw [List.getLast?_cons_cons]; exact hx) hy
      have hih : runs ((c :: t') ++ zs) = runs (c :: t') ++ runs zs := ih h'
      show push (a, 1) (runs ((c :: t') ++ zs)) = push (a, 1) (runs (c :: t')) ++ runs zs
      rw [hih, push_append (a, 1) (runs (c :: t')) (runs zs) (runs_cons_ne_nil c t')]

/-! ## (b) A cut inside a run merges exactly two entries -/

/-- (b) If the cut is *not* a run boundary — the last symbol of `ys` equals the
first symbol of `zs` — then `runs (ys ++ zs)` is `runs ys ++ runs zs` with exactly
two entries replaced by their merge: the last entry `(a, n1)` of `runs ys` and the
first entry `(a, n2)` of `runs zs` become the single entry `(a, n1 + n2)`. Every
other entry, and their order, is unchanged. -/
theorem runs_append_merge {ys zs : List Nat} {a : Nat}
    (hys : ys.getLast? = some a) (hzs : zs.head? = some a) :
    ∃ (pre : List Run) (n1 n2 : Nat) (post : List Run),
      runs ys = pre ++ [(a, n1)] ∧
      runs zs = (a, n2) :: post ∧
      runs (ys ++ zs) = pre ++ [(a, n1 + n2)] ++ post := by
  induction ys with
  | nil => simp at hys
  | cons a' t ih =>
    cases t with
    | nil =>
      have ha' : a' = a := by simpa using hys
      cases zs with
      | nil => simp at hzs
      | cons b s =>
        have hb : b = a := by simpa using hzs
        rw [ha', hb]
        obtain ⟨n2, post, hz⟩ := runs_head a s
        refine ⟨[], 1, n2, post, by simp [runs, push], hz, ?_⟩
        show push (a, 1) (runs (a :: s)) = [(a, 1 + n2)] ++ post
        rw [hz]
        simp [push]
    | cons c t' =>
      have hys' : (c :: t').getLast? = some a := by
        rw [← List.getLast?_cons_cons]
        exact hys
      obtain ⟨pre, n1, n2, post, hpre, hzs', hres⟩ := ih hys'
      cases pre with
      | nil =>
        by_cases haa : a' = a
        · rw [haa]
          refine ⟨[], 1 + n1, n2, post, ?_, hzs', ?_⟩
          · show push (a, 1) (runs (c :: t')) = [] ++ [(a, 1 + n1)]
            rw [hpre]
            simp [push]
          · show push (a, 1) (runs ((c :: t') ++ zs)) = [] ++ [(a, 1 + n1 + n2)] ++ post
            rw [hres]
            simp [push, Nat.add_assoc]
        · refine ⟨[(a', 1)], n1, n2, post, ?_, hzs', ?_⟩
          · show push (a', 1) (runs (c :: t')) = [(a', 1)] ++ [(a, n1)]
            rw [hpre]
            simp [push, haa]
          · show push (a', 1) (runs ((c :: t') ++ zs)) = [(a', 1)] ++ [(a, n1 + n2)] ++ post
            rw [hres]
            simp [push, haa]
      | cons q qs =>
        obtain ⟨b, m⟩ := q
        refine ⟨push (a', 1) ((b, m) :: qs), n1, n2, post, ?_, hzs', ?_⟩
        · show push (a', 1) (runs (c :: t')) = push (a', 1) ((b, m) :: qs) ++ [(a, n1)]
          rw [hpre, push_append (a', 1) ((b, m) :: qs) [(a, n1)] (by simp)]
        · show push (a', 1) (runs ((c :: t') ++ zs)) =
            push (a', 1) ((b, m) :: qs) ++ [(a, n1 + n2)] ++ post
          rw [hres, List.append_assoc]
          rw [push_append (a', 1) ((b, m) :: qs) ([(a, n1 + n2)] ++ post) (by simp)]
          rw [List.append_assoc]

/-! ## (c) Per-band encodings decode to the whole sequence -/

/-- (c) Concatenated per-band encodings, with bands cut at run boundaries, decode
to the concatenation of the bands — the whole sequence. -/
theorem expand_runs_append_of_boundary {ys zs : List Nat} (h : IsRunBoundary ys zs) :
    expand (runs ys ++ runs zs) = ys ++ zs := by
  rw [← runs_append_of_boundary h, expand_runs]

/-! ## (d) Worked instance: `[1,1,2,2,2,3]` -/

/-- The encoding of the worked instance: symbols `1,1 | 2,2,2 | 3`. -/
theorem demo_runs : runs [1, 1, 2, 2, 2, 3] = [(1, 2), (2, 3), (3, 1)] := by decide

/-- (d) Cut after position 5: `[1,1,2,2,2] | [3]`, last symbol `2`, first symbol `3`.
A run boundary, so the two per-band encodings concatenate to the whole encoding. -/
theorem demo_boundary :
    runs ([1, 1, 2, 2, 2] ++ [3]) = runs [1, 1, 2, 2, 2] ++ runs [3] := by
  apply runs_append_of_boundary
  intro x y hx hy
  have h1 : ([1, 1, 2, 2, 2] : List Nat).getLast? = some 2 := by decide
  have h2 : ([3] : List Nat).head? = some 3 := by decide
  rw [h1] at hx
  rw [h2] at hy
  have hx' : x = 2 := (Option.some.inj hx).symm
  have hy' : y = 3 := (Option.some.inj hy).symm
  omega

/-- (c)+(d) The same boundary cut decoded: the concatenated per-band encodings
read back as the whole sequence. -/
theorem demo_boundary_decode :
    expand (runs [1, 1, 2, 2, 2] ++ runs [3]) = [1, 1, 2, 2, 2, 3] := by
  apply expand_runs_append_of_boundary
  intro x y hx hy
  have h1 : ([1, 1, 2, 2, 2] : List Nat).getLast? = some 2 := by decide
  have h2 : ([3] : List Nat).head? = some 3 := by decide
  rw [h1] at hx
  rw [h2] at hy
  have hx' : x = 2 := (Option.some.inj hx).symm
  have hy' : y = 3 := (Option.some.inj hy).symm
  omega

/-- (d) Cut after position 3: `[1,1,2] | [2,2,3]`, last symbol `2` equals first
symbol `2`. Not a run boundary: four band entries collapse to three, the boundary
blocks `(2,1)` and `(2,2)` merging to `(2, 1+2)`. -/
theorem demo_merge :
    runs [1, 1, 2] = [(1, 2), (2, 1)] ∧
    runs [2, 2, 3] = [(2, 2), (3, 1)] ∧
    runs [1, 1, 2] ++ runs [2, 2, 3] = [(1, 2), (2, 1), (2, 2), (3, 1)] ∧
    runs ([1, 1, 2] ++ [2, 2, 3]) = [(1, 2), (2, 1 + 2), (3, 1)] := by
  refine ⟨by decide, by decide, by decide, by decide⟩

/-- (d) `runs_append_merge` instantiated at that cut: some `pre`, boundary run
lengths `n1`, `n2` and some `post` exhibit the merge. -/
theorem demo_merge_exists :
    ∃ (pre : List Run) (n1 n2 : Nat) (post : List Run),
      runs [1, 1, 2] = pre ++ [(2, n1)] ∧
      runs [2, 2, 3] = (2, n2) :: post ∧
      runs ([1, 1, 2] ++ [2, 2, 3]) = pre ++ [(2, n1 + n2)] ++ post :=
  runs_append_merge (a := 2) (by decide) (by decide)

/-- (d) The exact merged result at that cut, written out with the witnesses
`pre = [(1,2)]`, `n1 = 1`, `n2 = 2`, `post = [(3,1)]` of the merge shape. -/
theorem demo_merge_decomposition :
    runs [1, 1, 2] = [(1, 2)] ++ [(2, 1)] ∧
    runs [2, 2, 3] = (2, 2) :: [(3, 1)] ∧
    runs ([1, 1, 2] ++ [2, 2, 3]) = [(1, 2)] ++ [(2, 1 + 2)] ++ [(3, 1)] := by
  refine ⟨by decide, by decide, by decide⟩

end PfpRunConcat
