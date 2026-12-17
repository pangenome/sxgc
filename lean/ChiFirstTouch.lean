/-!
# First-touch χ transducer, one column

Input is a finite list of *fixed* change events as seen by this column. Every
column clamps; only a participating column also attempts a raise. Witnesses
are already mapped positions. A seam that depends on incoming run metadata
must be evaluated separately before supplying these events. We do not derive
events from rows, model a heap, or claim byte/chronology equivalence.

`build` returns a bounded summary and a separate ordinary output stream.
`resolve` has no access to events or ordinary output. We compare emissions by
`List.Perm`, i.e. with multiplicities, before any deduplication.
-/

namespace ChiFirstTouch

structure Payload where
  active : Bool
  pos : Nat
  deriving DecidableEq, Repr

def inactive : Payload := ⟨false, 0⟩

def emit (v : Payload) : List Nat := if v.active then [v.pos] else []

structure State where
  x : Int
  v : Payload
  deriving DecidableEq, Repr

structure Result where
  next : State
  out : List Nat
  deriving DecidableEq, Repr

def Result.bind (r : Result) (f : State → Result) : Result :=
  let t := f r.next
  ⟨t.next, r.out ++ t.out⟩

theorem bind_assoc (r : Result) (f g : State → Result) :
    (r.bind f).bind g = r.bind (fun s => (f s).bind g) := by simp [Result.bind]

/-- Code zero follows threshold changes but never emits or clears on reset.
An inactive incoming position is not assumed to be zero. -/
def clamp (c : Nat) (a : Int) (s : State) : Result :=
  if c ≠ 0 ∧ a < s.x then ⟨⟨a, inactive⟩, emit s.v⟩
  else ⟨⟨min s.x a, s.v⟩, []⟩

def finish (c : Nat) := clamp c (-1)

theorem zero_reset (a : Int) (s : State) :
    clamp 0 a s = ⟨⟨min s.x a, s.v⟩, []⟩ := by simp [clamp]

theorem clamp_pair (c : Nat) (a b : Int) (s : State) :
    (clamp c a s).bind (clamp c b) = clamp c (min a b) s := by
  by_cases hc : c = 0
  · simp [hc, zero_reset, Result.bind, Int.min_assoc]
  simp only [Result.bind, clamp, hc, ne_eq, not_false_eq_true, true_and]
  split <;> simp only <;> split <;> split <;>
    simp [emit, inactive, Int.min_assoc] <;> omega

inductive Event where
  | idle (a : Int)
  | touch (a b : Int) (w : Nat) (le : a ≤ b)

def Event.low : Event → Int
  | .idle a | .touch a .. => a

/-- Only a strict raise installs a new payload. No emission on overwrite. -/
def Event.install (e : Event) (x : Int) : Option State :=
  match e with
  | .idle _ => none
  | .touch _ b w _ => if x < b then some ⟨b, true, w⟩ else none

def Event.raise (e : Event) (s : State) := (e.install s.x).getD s

def step (c : Nat) (e : Event) (s : State) : Result :=
  let r := clamp c e.low s
  ⟨e.raise r.next, r.out⟩

def sweep (c : Nat) : List Event → State → Result
  | [], s => ⟨s, []⟩
  | e :: es, s => (step c e s).bind (sweep c es)

theorem zero_never_emits (es : List Event) (s : State) : (sweep 0 es s).out = [] := by
  induction es generalizing s with
  | nil => rfl
  | cons e es ih => simp [sweep, Result.bind, step, zero_reset, ih]

theorem sweep_append (c : Nat) (es fs : List Event) (s : State) :
    sweep c (es ++ fs) s = (sweep c es s).bind (sweep c fs) := by
  induction es generalizing s with
  | nil => simp [sweep, Result.bind]
  | cons e es ih =>
    rw [List.cons_append, sweep, sweep, bind_assoc]
    exact congrArg (step c e s).bind (funext ih)

/-! ## The lifetime of the first candidate

After first touch the threshold is known, but the payload may vary. Track
that lifetime, not equality of witness values. Once it ends, all remaining
output is independent of the incoming state. -/

inductive Fate where
  | live (x : Int)
  | emitted (terminal : State)
  | overwritten (terminal : State)

def Fate.select (v : Payload) : Fate → Result
  | .live x => ⟨⟨x, v⟩, []⟩
  | .emitted t => ⟨t, emit v⟩
  | .overwritten t => ⟨t, []⟩

def track (c : Nat) : List Event → Int → Fate × List Nat
  | [], x => (.live x, [])
  | e :: es, x =>
    if c ≠ 0 ∧ e.low < x then
      let r := sweep c es (e.raise ⟨e.low, inactive⟩)
      (.emitted r.next, r.out)
    else
      match e.install (min x e.low) with
      | some t =>
        let r := sweep c es t
        (.overwritten r.next, r.out)
      | none => track c es (min x e.low)

def Result.followedBy (r : Result) (ordinary : List Nat) : Result :=
  ⟨r.next, r.out ++ ordinary⟩

theorem track_correct (c : Nat) (es : List Event) (x : Int) (v : Payload) :
    sweep c es ⟨x, v⟩ = (Fate.select v (track c es x).1).followedBy (track c es x).2 := by
  induction es generalizing x with
  | nil => rfl
  | cons e es ih =>
    by_cases h : c ≠ 0 ∧ e.low < x
    · simp [sweep, step, clamp, h, track, Fate.select, Result.followedBy, Result.bind]
    · cases hi : e.install (min x e.low) with
      | some t =>
        simp [sweep, step, clamp, h, track, Event.raise, hi, Fate.select, Result.followedBy,
          Result.bind]
      | none =>
        simp only [sweep, step, clamp, h, ite_false, track, Event.raise, hi, Option.getD_none]
        simpa [Result.bind] using ih (min x e.low)

/-! ## Prefix minimum and first touch -/

inductive Summary where
  | empty
  | untouched (p : Int)
  | touched (p b : Int) (w : Nat) (fate : Fate)

def prepend (a : Int) : Summary → Summary
  | .empty => .untouched a
  | .untouched p => .untouched (min a p)
  | .touched p b w f => .touched (min a p) b w f

/-- `p` includes the first participating clamp. The second component is
ordinary output, NOT part of the bounded summary. -/
def build (c : Nat) : List Event → Summary × List Nat
  | [] => (.empty, [])
  | .idle a :: es =>
    let r := build c es
    (prepend a r.1, r.2)
  | .touch a b w _ :: es =>
    let r := track c es b
    (.touched a b w r.1, r.2)

def choose (b : Int) (w : Nat) (s : State) : Payload :=
  if s.x < b then ⟨true, w⟩ else s.v

def resolve (c : Nat) : Summary → State → Result
  | .empty, s => ⟨s, []⟩
  | .untouched p, s => clamp c p s
  | .touched p b w f, s => (clamp c p s).bind (fun t => f.select (choose b w t))

theorem resolve_prepend (c : Nat) (a : Int) (m : Summary) (s : State) :
    resolve c (prepend a m) s = (clamp c a s).bind (resolve c m) := by
  cases m with
  | empty => simp [prepend, resolve, Result.bind]
  | untouched p => exact (clamp_pair c a p s).symm
  | touched p b w f =>
    rw [prepend, resolve, ← clamp_pair, bind_assoc]
    rfl

/-- The post-touch threshold is `b` even if there was no strict raise. -/
theorem first_touch (c : Nat) (a b : Int) (w : Nat) (h : a ≤ b) (s : State) :
    step c (.touch a b w h) s =
      ⟨⟨b, choose b w (clamp c a s).next⟩, (clamp c a s).out⟩ := by
  have le : (clamp c a s).next.x ≤ b := by
    unfold clamp
    split <;> simp only <;> omega
  have aux (t : State) (ht : t.x ≤ b) :
      (Event.touch a b w h).raise t = ⟨b, choose b w t⟩ := by
    by_cases lt : t.x < b
    · simp [Event.raise, Event.install, choose, lt]
    · have he : b = t.x := by omega
      simp [Event.raise, Event.install, choose, he]
  exact congrArg (fun t => Result.mk t (clamp c a s).out) (aux _ le)

/-- In a single column the input-dependent emissions precede the ordinary
ones. The actual delayed writer is free to append them instead. -/
theorem sweep_eq (c : Nat) (es : List Event) (s : State) :
    sweep c es s = (resolve c (build c es).1 s).followedBy (build c es).2 := by
  induction es generalizing s with
  | nil => rfl
  | cons e es ih =>
    cases e with
    | idle a =>
      have hi : step c (.idle a) s = clamp c a s := rfl
      simp only [sweep, hi, build, resolve_prepend, Result.bind, ih, Result.followedBy,
        List.append_assoc]
    | touch a b w h =>
      simp only [sweep, first_touch, build, resolve, Result.bind, track_correct,
        Result.followedBy, List.append_assoc]

/-- The delayed output order, with all ordinary emissions already written. -/
def delayed (c : Nat) (es : List Event) (s : State) : Result :=
  let r := build c es
  let d := resolve c r.1 s
  ⟨d.next, r.2 ++ d.out⟩

def Equivalent (r t : Result) := r.next = t.next ∧ r.out.Perm t.out

theorem first_touch_correct (c : Nat) (es : List Event) (s : State) :
    Equivalent (delayed c es s) (sweep c es s) := by
  rw [sweep_eq]
  exact ⟨rfl, List.perm_append_comm⟩

theorem deferred_bound (c : Nat) (m : Summary) (s : State) :
    (resolve c m s).out.length ≤ 2 := by
  have one (a : Int) : (clamp c a s).out.length ≤ 1 := by
    unfold clamp
    split <;> simp [emit] <;> split <;> simp
  cases m with
  | empty => simp [resolve]
  | untouched p => exact Nat.le_trans (one p) (by decide)
  | touched p b w f =>
    rw [resolve, Result.bind, List.length_append]
    refine Nat.add_le_add (one p) (show _ ≤ 1 from ?_)
    cases f <;> simp [Fate.select, emit] <;> split <;> simp

/-! ## Composition

No inter-column or inter-segment independence of the *input states* is
required. The event lists must be the same ones used by the carried sweep.
No finish is inserted at a segment boundary. -/

theorem bind_equivalent {r t : Result} (h : Equivalent r t) {f g : State → Result}
    (k : ∀ s, Equivalent (f s) (g s)) : Equivalent (r.bind f) (t.bind g) := by
  simp only [Equivalent, Result.bind, h.1]
  exact ⟨(k t.next).1, h.2.append (k t.next).2⟩

def segments (c : Nat) : List (List Event) → State → Result
  | [], s => ⟨s, []⟩
  | es :: rest, s => (delayed c es s).bind (segments c rest)

theorem segments_correct (c : Nat) (blocks : List (List Event)) (s : State) :
    Equivalent (segments c blocks s) (sweep c blocks.flatten s) := by
  induction blocks generalizing s with
  | nil => exact ⟨rfl, .nil⟩
  | cons es rest ih =>
    rw [segments, List.flatten_cons, sweep_append]
    exact bind_equivalent (first_touch_correct c es s) ih

theorem finish_correct (c : Nat) (blocks : List (List Event)) (s : State) :
    Equivalent ((segments c blocks s).bind (finish c))
      ((sweep c blocks.flatten s).bind (finish c)) :=
  bind_equivalent (segments_correct c blocks s) (fun _ => ⟨rfl, List.Perm.refl _⟩)

/-- A finite product (e.g. `List.range 256`): outgoing states agree pointwise,
and even after pooling outputs without column labels, multiplicities agree. -/
theorem columns_correct (cols : List Nat) (blocks : Nat → List (List Event)) (s : Nat → State) :
    let parallel := fun c => (segments c (blocks c) (s c)).bind (finish c)
    let carried := fun c => (sweep c (blocks c).flatten (s c)).bind (finish c)
    (∀ c, (parallel c).next = (carried c).next) ∧
      (cols.flatMap (fun c => (parallel c).out)).Perm (cols.flatMap (fun c => (carried c).out)) := by
  refine ⟨fun c => (finish_correct c (blocks c) (s c)).1, ?_⟩
  induction cols with
  | nil => exact .nil
  | cons c cols ih =>
    rw [List.flatMap_cons, List.flatMap_cons]
    exact (finish_correct c (blocks c) (s c)).2.append ih

/-! ## Checked probes -/

/-- M3's singleton-interior case: both participating columns see `a = b`.
The two positions are already transformed by `w = 10000 - pos`. -/
def change (c p q wp wq : Nat) (b : Int) : Event :=
  if c = p then .touch b b wp (Int.le_refl _)
  else if c = q then .touch b b wq (Int.le_refl _)
  else .idle b

def cold : State := ⟨-1, inactive⟩

/-- The cold run swallows the first event. The carried run sees the extra
9 → 1 seam and an active column 4. Pool by column, not by time. -/
def m3 (hot : Bool) : List Nat :=
  [1,2,3,4,9].flatMap fun c =>
    let s := if hot && c == 4 then State.mk 10 ⟨true, 9500⟩ else cold
    let mid := [change c 1 2 9989 9980 3, change c 2 3 9979 9970 1]
    let es := if hot then change c 9 1 9599 9990 5 :: mid else mid
    ((sweep c es s).bind (finish c)).out

theorem m3_cold_ne_hot :
    m3 false = [9989,9980,9970] ∧ m3 true = [9990,9980,9970,9500,9599] ∧
    (m3 false).length ≠ (m3 true).length := by decide

theorem zero_retains_payload :
    let es := [Event.touch 1 1 7 (by decide), .idle 0]
    delayed 0 es cold = ⟨⟨0, true, 7⟩, []⟩ ∧
    (delayed 0 es cold).bind (finish 0) = ⟨⟨-1, true, 7⟩, []⟩ := by decide

/-- A zero-valued first candidate and an equal ordinary witness are two
occurrences, not one. Both are distinct from the incoming active witness. -/
theorem duplicate_zero_witness :
    let es := [Event.touch 0 2 0 (by decide), .idle 1, .touch 1 2 0 (by decide), .idle 0]
    let s := State.mk 3 ⟨true, 9⟩
    (build 1 es).2 = [0] ∧ (resolve 1 (build 1 es).1 s).out = [9,0] ∧
    (delayed 1 es s).out = [0,9,0] ∧ (sweep 1 es s).out = [9,0,0] := by decide

end ChiFirstTouch

#print axioms ChiFirstTouch.bind_assoc
#print axioms ChiFirstTouch.zero_reset
#print axioms ChiFirstTouch.clamp_pair
#print axioms ChiFirstTouch.zero_never_emits
#print axioms ChiFirstTouch.sweep_append
#print axioms ChiFirstTouch.track_correct
#print axioms ChiFirstTouch.resolve_prepend
#print axioms ChiFirstTouch.first_touch
#print axioms ChiFirstTouch.sweep_eq
#print axioms ChiFirstTouch.first_touch_correct
#print axioms ChiFirstTouch.deferred_bound
#print axioms ChiFirstTouch.bind_equivalent
#print axioms ChiFirstTouch.segments_correct
#print axioms ChiFirstTouch.finish_correct
#print axioms ChiFirstTouch.columns_correct
#print axioms ChiFirstTouch.m3_cold_ne_hot
#print axioms ChiFirstTouch.zero_retains_payload
#print axioms ChiFirstTouch.duplicate_zero_witness
