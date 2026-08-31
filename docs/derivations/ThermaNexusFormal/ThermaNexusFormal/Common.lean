import Mathlib

open Set

variable {α β : Type} [LinearOrder β]

/-- Pareto optimality: `x` is Pareto optimal if no feasible point dominates it.
    Domination means weakly better in both objectives with at least one strict. -/
def ParetoOptimal (X : Set α) (f₁ f₂ : α → β) (x : α) : Prop :=
  x ∈ X ∧ ¬∃ y ∈ X, (f₁ y ≤ f₁ x ∧ f₂ y ≤ f₂ x) ∧ (f₁ y < f₁ x ∨ f₂ y < f₂ x)

/-- Weak Pareto optimality: no feasible point is strictly better in both objectives. -/
def WeakParetoOptimal (X : Set α) (f₁ f₂ : α → β) (x : α) : Prop :=
  x ∈ X ∧ ¬∃ y ∈ X, f₁ y < f₁ x ∧ f₂ y < f₂ x

/-- Pareto front: the set of objective vectors attained by Pareto optimal points. -/
def ParetoFront (X : Set α) (f₁ f₂ : α → β) : Set (β × β) :=
  {(f₁ x, f₂ x) | x ∈ X ∧ ParetoOptimal X f₁ f₂ x}

/-- Objective space: the set of all reachable objective vectors. -/
def ObjectiveSpace (X : Set α) (f₁ f₂ : α → β) : Set (β × β) :=
  {(f₁ x, f₂ x) | x ∈ X}

/-- ε-constraint optimality: `x` minimizes `f₁` subject to `f₂ ≤ ε`. -/
def EpsConstraintOptimal (X : Set α) (f₁ f₂ : α → β) (ε : β) (x : α) : Prop :=
  x ∈ X ∧ f₂ x ≤ ε ∧ ∀ y ∈ X, f₂ y ≤ ε → f₁ x ≤ f₁ y
