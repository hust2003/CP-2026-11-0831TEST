import ThermaNexusFormal.Common
import Mathlib

open Set

-- ============================================================
-- Theorem 1: Weighted-sum counterexample
-- From docs/derivations/algorithm/02-epsilon-constraint-pareto.md §2
-- Demonstrates that weighted sum can miss Pareto points when the
-- Pareto front is non-convex, while ε-constraint reaches all.
-- ============================================================

section Theorem1

/-- Four system combinations in the two-zone discrete counterexample:
    S₁ = A₁+A₂, S₂ = A₁+B₂, S₃ = B₁+A₂, S₄ = B₁+B₂. -/
inductive System : Type where
  | s1 | s2 | s3 | s4
  deriving DecidableEq, Fintype

open System

/-- Cost objective f₁ (万元/年). -/
def f₁_val : System → ℝ
  | s1 => 0
  | s2 => 40
  | s3 => 100
  | s4 => 140

/-- Emission objective f₂ (tCO₂/年). -/
def f₂_val : System → ℝ
  | s1 => 120
  | s2 => 100
  | s3 => 20
  | s4 => 0

/-- Feasible set: all four systems are feasible. -/
def X : Set System := Set.univ

/-- Lemma 1: All four system combinations are Pareto optimal.
    Uses exhaustive case analysis (16 pairs, norm_num). -/
theorem all_pareto_optimal : ∀ s : System, ParetoOptimal X f₁_val f₂_val s := by
  intro s
  have hmem : s ∈ X := by simp [X]
  refine ⟨hmem, ?_⟩
  simp only [X, Set.mem_univ, true_imp_iff]
  push_neg
  intro y
  cases s <;> cases y <;> simp [f₁_val, f₂_val] <;> norm_num

/-- Lemma 2: S₂ is never the minimizer of any weighted sum λ·f₁ + (1-λ)·f₂
    for λ ∈ (0,1). The proof partitions (0,1) into four intervals and exhibits
    a strictly better system in each. -/
theorem s2_not_weighted_sum_min :
    ¬∃ (λ : ℝ), λ ∈ Set.Ioo (0 : ℝ) 1 ∧
    ∀ (s' : System), λ * f₁_val s2 + (1 - λ) * f₂_val s2 ≤ λ * f₁_val s' + (1 - λ) * f₂_val s' := by
  push_neg
  intro λ ⟨hλ_pos, hλ_lt_one⟩
  by_cases h_third : (3 : ℝ) * λ ≤ 1
  · -- λ ≤ 1/3: S₄ has 140λ < 100 - 60λ (since 200λ < 100 ⟺ λ < 1/2)
    refine ⟨s4, ?_⟩
    nlinarith
  · -- λ > 1/3
    by_cases h_half : (2 : ℝ) * λ ≤ 1
    · -- 1/3 < λ ≤ 1/2: S₁ has 120 - 120λ < 100 - 60λ (since 20 < 60λ)
      refine ⟨s1, ?_⟩
      nlinarith
    · -- λ > 1/2
      by_cases h_four7 : (7 : ℝ) * λ < 4
      · -- 1/2 < λ < 4/7: S₃ has 20 + 80λ < 100 - 60λ (since 140λ < 80)
        refine ⟨s3, ?_⟩
        nlinarith
      · -- λ ≥ 4/7: S₁ has 120 - 120λ < 100 - 60λ (since 20 < 60λ, λ ≥ 4/7 > 1/3)
        refine ⟨s1, ?_⟩
        nlinarith

/-- Lemma 3: All four systems are reachable via ε-constraint by choosing
    appropriate emission caps (120, 110, 30, 0 respectively). -/
theorem eps_constraint_reaches_all :
    (∃ ε : ℝ, EpsConstraintOptimal X f₁_val f₂_val ε s1) ∧
    (∃ ε : ℝ, EpsConstraintOptimal X f₁_val f₂_val ε s2) ∧
    (∃ ε : ℝ, EpsConstraintOptimal X f₁_val f₂_val ε s3) ∧
    (∃ ε : ℝ, EpsConstraintOptimal X f₁_val f₂_val ε s4) := by
  have hX : ∀ s : System, s ∈ X := by simp [X]
  refine ⟨?_, ?_, ?_, ?_⟩
  · -- ε = 120 reaches S₁ (all systems feasible, S₁ has minimal f₁ = 0)
    refine ⟨120, hX s1, by simp [f₂_val], ?_⟩
    intro y _hy _hy_eps
    have h0 : f₁_val s1 = 0 := rfl
    rw [h0]
    cases y <;> simp [f₁_val, f₂_val] <;> norm_num
  · -- ε = 110 reaches S₂ (excludes S₁, S₂ has minimal f₁ among {S₂, S₃, S₄})
    refine ⟨110, hX s2, by simp [f₂_val], ?_⟩
    intro y _hy hy_eps
    cases y <;> simp [f₁_val, f₂_val] at hy_eps ⊢ <;> norm_num
  · -- ε = 30 reaches S₃ (excludes S₁, S₂; S₃ has minimal f₁ among {S₃, S₄})
    refine ⟨30, hX s3, by simp [f₂_val], ?_⟩
    intro y _hy hy_eps
    cases y <;> simp [f₁_val, f₂_val] at hy_eps ⊢ <;> norm_num
  · -- ε = 0 reaches S₄ (only S₄ feasible, trivially optimal)
    refine ⟨0, hX s4, by simp [f₂_val], ?_⟩
    intro y _hy hy_eps
    cases y <;> simp [f₁_val, f₂_val] at hy_eps ⊢ <;> norm_num

end Theorem1

-- ============================================================
-- Theorem 2: ε-constraint Pareto completeness
-- From docs/derivations/algorithm/02-epsilon-constraint-pareto.md §3
-- Proves that ε-constraint can reach every Pareto optimal point,
-- with no convexity assumption on the objective space.
-- ============================================================

section Theorem2

variable {α : Type} (X : Set α) (f₁ f₂ : α → ℝ)

/-- (⟹) Every Pareto optimal point x is optimal for the ε-constraint problem
    with ε = f₂(x). Proof by contradiction: if some y were ε-feasible with
    strictly lower f₁, then y would dominate x. -/
theorem pareto_imp_eps_constraint {x : α} (h_pareto : ParetoOptimal X f₁ f₂ x) :
    EpsConstraintOptimal X f₁ f₂ (f₂ x) x := by
  rcases h_pareto with ⟨hx, h_non_dominated⟩
  refine ⟨hx, le_rfl, ?_⟩
  intro y hy hy_eps
  by_contra! h_lt
  -- h_lt : f₁ y < f₁ x, hy_eps : f₂ y ≤ f₂ x → y dominates x
  have h_dominates : (f₁ y ≤ f₁ x ∧ f₂ y ≤ f₂ x) ∧ (f₁ y < f₁ x ∨ f₂ y < f₂ x) :=
    ⟨⟨le_of_lt h_lt, hy_eps⟩, Or.inl h_lt⟩
  exact h_non_dominated ⟨y, hy, h_dominates⟩

/-- (⟸) Every ε-constraint optimal point is weakly Pareto optimal.
    If some y were strictly better in both objectives, y would be ε-feasible
    and contradict the optimality of x. -/
theorem eps_constraint_imp_weak_pareto {x : α} {ε : ℝ}
    (h_opt : EpsConstraintOptimal X f₁ f₂ ε x) :
    WeakParetoOptimal X f₁ f₂ x := by
  rcases h_opt with ⟨hx, h_eps, h_min⟩
  refine ⟨hx, ?_⟩
  intro h_weak
  rcases h_weak with ⟨y, hy, h₁_lt, h₂_lt⟩
  have hy_eps : f₂ y ≤ ε := le_trans (le_of_lt h₂_lt) h_eps
  have h_le := h_min y hy hy_eps
  linarith

/-- (⟸) If the ε-constraint optimal solution is unique, it is strictly
    Pareto optimal. When f₁(y) < f₁(x): contradicts optimality (as above).
    When f₁(y) = f₁(x) but f₂(y) < f₂(x): y is also ε-optimal (by transitivity
    of ≤), contradicting uniqueness. -/
theorem unique_eps_constraint_imp_pareto {x : α} {ε : ℝ}
    (h_opt : EpsConstraintOptimal X f₁ f₂ ε x)
    (h_unique : ∀ y ∈ X, EpsConstraintOptimal X f₁ f₂ ε y → y = x) :
    ParetoOptimal X f₁ f₂ x := by
  rcases h_opt with ⟨hx, h_eps, h_min⟩
  refine ⟨hx, ?_⟩
  intro h_dominated
  rcases h_dominated with ⟨y, hy, ⟨⟨h₁_le, h₂_le⟩, h_strict⟩⟩
  rcases h_strict with (h₁_lt | h₂_lt)
  · -- f₁ y < f₁ x: contradicts ε-constraint optimality
    have hy_eps : f₂ y ≤ ε := le_trans h₂_le h_eps
    have h_le := h_min y hy hy_eps
    linarith
  · -- f₂ y < f₂ x and f₁ y ≤ f₁ x: y is also ε-optimal, contradicts uniqueness
    have hy_eps : f₂ y ≤ ε := le_trans (le_of_lt h₂_lt) h_eps
    have h_opt_y : EpsConstraintOptimal X f₁ f₂ ε y := by
      refine ⟨hy, hy_eps, ?_⟩
      intro z hz hz_eps
      have hx_le_z := h_min z hz hz_eps
      exact le_trans h₁_le hx_le_z
    have hy_eq_x := h_unique y hy h_opt_y
    rw [hy_eq_x] at h₂_lt
    linarith

end Theorem2
