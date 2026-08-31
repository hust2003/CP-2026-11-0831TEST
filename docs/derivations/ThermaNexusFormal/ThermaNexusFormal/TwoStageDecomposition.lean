import ThermaNexusFormal.Common
import Mathlib

open Set

/-!
# D03: Two-Stage Decomposition — LP Vertex Stability

Formalization of `docs/derivations/algorithm/03-two-stage-decomposition.md` §3.

## Main result
**Lemma (LP vertex stability)**: If the typical-day approximate objective `Ĵ`
is uniformly ε-close to the true full-season objective `J`, then the
Ĵ-optimal decision `x̂*` is at most `2ε` suboptimal under J:
`J(x̂*) ≤ J(x*) + 2ε`.

The proof is a 3-line triangle inequality:
`J(x̂*) ≤ Ĵ(x̂*) + ε ≤ Ĵ(x*) + ε ≤ J(x*) + 2ε`

## Structure
1. Abstract lemma: ε-approximation → 2ε suboptimality (no LP structure needed)
2. Connection to k-medoids: ε = L·Φ_K via LP Lipschitz sensitivity (hypothesis)
3. Discrete toy example: 5 capacity choices, 2 demand days, exhaustive
-/

-- ============================================================
-- Section 1: Abstract lemma — vertex stability
-- ============================================================

section VertexStabilityLemma

variable {X : Type}

/-- **LP vertex stability lemma** (D03 §3).

    Given objective functions `J` (true, full-season) and `Ĵ` (approximate,
    typical-day) uniformly ε-close on the decision space, the Ĵ-optimal
    decision is at most 2ε suboptimal under J.

    The decision space `X` carries no structure — the lemma holds for any
    type, reflecting that LP constraints play no role in the bound itself.
    The LP structure enters through the Lipschitz estimate that establishes
    `|J − Ĵ| ≤ ε` (see Section 2). -/
theorem vertex_stability {J Ĵ : X → ℝ} {ε : ℝ} (hε_nonneg : 0 ≤ ε)
    (h_approx : ∀ x, |J x - Ĵ x| ≤ ε)
    (x_star : X) (hJ_opt : ∀ x, J x_star ≤ J x)
    (x_hat_star : X) (hĴ_opt : ∀ x, Ĵ x_hat_star ≤ Ĵ x) :
    J x_hat_star ≤ J x_star + 2 * ε := by
  have h1 : J x_hat_star ≤ Ĵ x_hat_star + ε := by
    have h := h_approx x_hat_star
    have h_abs := abs_le.mp h
    linarith
  have h2 : Ĵ x_hat_star ≤ Ĵ x_star := hĴ_opt x_star
  have h3 : Ĵ x_star ≤ J x_star + ε := by
    have h := h_approx x_star
    have h_abs := abs_le.mp h
    linarith
  linarith

/-- Corollary: suboptimality expressed as a difference bounded by 2ε. -/
theorem suboptimality_bound {J Ĵ : X → ℝ} {ε : ℝ} (hε_nonneg : 0 ≤ ε)
    (h_approx : ∀ x, |J x - Ĵ x| ≤ ε)
    (x_star : X) (hJ_opt : ∀ x, J x_star ≤ J x)
    (x_hat_star : X) (hĴ_opt : ∀ x, Ĵ x_hat_star ≤ Ĵ x) :
    J x_hat_star - J x_star ≤ 2 * ε := by
  linarith [vertex_stability hε_nonneg h_approx x_star hJ_opt x_hat_star hĴ_opt]

/-- When ε = 0 (perfect approximation), the Ĵ-optimal decision is J-optimal. -/
theorem perfect_approximation {J Ĵ : X → ℝ}
    (h_exact : ∀ x, J x = Ĵ x)
    (x_hat_star : X) (hĴ_opt : ∀ x, Ĵ x_hat_star ≤ Ĵ x) :
    ∀ x, J x_hat_star ≤ J x := by
  intro x
  have : Ĵ x_hat_star ≤ Ĵ x := hĴ_opt x
  simpa [h_exact] using this

end VertexStabilityLemma

-- ============================================================
-- Section 2: Connection to k-medoids clustering error
-- ============================================================

section ClusteringConnection

/-!
### From clustering error to approximation bound

Derivation §2–4 establishes a chain connecting the abstract lemma to
concrete algorithmic choices:

1. **Lipschitz property**: The per-hour running cost `c(x, d)` as a function
   of demand `d` is L-Lipschitz (LP weak duality: the shadow price on the
   thermal balance constraint bounds sensitivity of optimal value to RHS
   perturbations). Formal proof requires LP duality infrastructure
   (Dvorak & Kolmogorov 2024, `madvorak/duality`).

2. **Clustering error**: `Φ_K = Σ_k w_k·Σ_{d∈C_k} ‖d − d̂_k‖₁` is the
   k-medoids total within-cluster ℓ₁-distance.

3. **Combined bound**: `|J(x) − Ĵ(x)| ≤ L·Φ_K` for all capacity decisions `x`,
   yielding `J(x̂*) ≤ J(x*) + 2L·Φ_K`.

This section states the combined result with the Lipschitz property as an
explicit hypothesis, following the same pattern as D09 (building drift bound).
-/

/-- **Combined theorem** (D03 main result, with Lipschitz hypothesis).

    Given `J` = true objective, `Ĵ` = typical-day approximation, Lipschitz
    constant `L ≥ 0`, k-medoids total error `Φ_K ≥ 0`, and the hypothesis
    `|J − Ĵ| ≤ L·Φ_K` (derivation §2, eq. after Lipschitz chain), the
    typical-day optimum is at most `2L·Φ_K` suboptimal under J. -/
theorem two_stage_suboptimality_bound {X : Type}
    (J Ĵ : X → ℝ) (L : ℝ) (hL_nonneg : 0 ≤ L) (phi_K : ℝ) (h_phi_nonneg : 0 ≤ phi_K)
    (h_approx : ∀ x, |J x - Ĵ x| ≤ L * phi_K)
    (x_star : X) (hJ_opt : ∀ x, J x_star ≤ J x)
    (x_hat_star : X) (hĴ_opt : ∀ x, Ĵ x_hat_star ≤ Ĵ x) :
    J x_hat_star ≤ J x_star + 2 * L * phi_K := by
  have h_eps_nonneg : 0 ≤ L * phi_K := by nlinarith
  have h_result := vertex_stability h_eps_nonneg h_approx x_star hJ_opt x_hat_star hĴ_opt
  -- h_result : J x_hat_star ≤ J x_star + 2 * (L * phi_K)
  simpa [mul_assoc] using h_result

/-!
### Numerical instantiation (derivation §4)

| Scenario | L (¥/MWh) | Φ_K (% annual) | ε = L·Φ_K | Bound 2ε |
|---|---|---|---|---|
| Northern large city | 400 | ~2% | ~8 ¥/MWh | ~16 ¥/MWh |
| Southern new build | 550 | ~1.5% | ~8.25 ¥/MWh | ~16.5 ¥/MWh |

Relative to total annual cost: ~2–5% (northern), ~1–2% (southern).
These are conservative worst-case bounds; actual suboptimality is typically
smaller (§4 lists three reasons: peak-driven decisions, operation LP
compensation, and unbiased typical-day weights).
-/

end ClusteringConnection

-- ============================================================
-- Section 3: Discrete toy example (5 capacities, 2 days)
-- ============================================================

section DiscreteExample

/-!
### 5-capacity, 2-demand-day example

**Setting**:
- Capacity decision: x ∈ {40, 50, 60, 70, 80} MW
- Day 1 (medoid/typical): demand = 60 MW, cluster weight = 0.7
- Day 2 (cold day): demand = 80 MW, cluster weight = 0.3
- Running cost: c(x, d) = 0.4·min(x, d) + 0.6·max(0, d − x)
  (base fuel 0.4 ¥/kWh, peaking penalty 0.6 ¥/kWh)
- True objective: J(x) = 0.7·c(x, 60) + 0.3·c(x, 80)
- Typical-day objective: Ĵ(x) = c(x, 60)

**Results**:
- x* = 80: J(80) = 26.4 (true optimum)
- x̂* = 60: J(60) = 27.6 (typical-day optimum)
- ε = max |J − Ĵ| = 3.6
- Actual suboptimality: 27.6 − 26.4 = 1.2
- Vertex stability bound: 2ε = 7.2 ✓ (conservative, as expected)
-/

/-- Capacity choices. -/
inductive Capacity : Type where
  | c40 | c50 | c60 | c70 | c80
  deriving DecidableEq, Fintype

open Capacity

/-- Running cost: c(x, d) = 0.4·min(x, d) + 0.6·max(0, d − x). -/
def runningCost (x d : ℝ) : ℝ :=
  0.4 * min x d + 0.6 * max (0 : ℝ) (d - x)

/-- Capacity value in MW. -/
def capVal : Capacity → ℝ
  | c40 => 40 | c50 => 50 | c60 => 60 | c70 => 70 | c80 => 80

/-- True objective: J(x) = 0.7·c(x, 60) + 0.3·c(x, 80). -/
def J_true (x : Capacity) : ℝ :=
  0.7 * runningCost (capVal x) 60 + 0.3 * runningCost (capVal x) 80

/-- Typical-day objective: Ĵ(x) = c(x, 60) (medoid day only). -/
def J_approx (x : Capacity) : ℝ :=
  runningCost (capVal x) 60

/-- Pre-computed running costs (verified by norm_num). -/
@[simp] lemma runningCost_vals :
    runningCost 40 60 = 28 ∧ runningCost 40 80 = 40 ∧
    runningCost 50 60 = 26 ∧ runningCost 50 80 = 38 ∧
    runningCost 60 60 = 24 ∧ runningCost 60 80 = 36 ∧
    runningCost 70 60 = 24 ∧ runningCost 70 80 = 34 ∧
    runningCost 80 60 = 24 ∧ runningCost 80 80 = 32 := by
  dsimp [runningCost]
  norm_num

/-- J values: J(40)=31.6, ..., J(80)=26.4. -/
@[simp] lemma J_true_vals :
    J_true c40 = 31.6 ∧ J_true c50 = 29.6 ∧ J_true c60 = 27.6 ∧
    J_true c70 = 27.0 ∧ J_true c80 = 26.4 := by
  dsimp [J_true, capVal]
  norm_num

/-- Ĵ values: Ĵ(x) = 28, 26, 24, 24, 24. -/
@[simp] lemma J_approx_vals :
    J_approx c40 = 28 ∧ J_approx c50 = 26 ∧ J_approx c60 = 24 ∧
    J_approx c70 = 24 ∧ J_approx c80 = 24 := by
  dsimp [J_approx, capVal]
  norm_num

/-- True minimizer: x* = 80 (J(80) = 26.4). -/
def x_star_ex : Capacity := c80

/-- Typical-day minimizer: x̂* = 60 (Ĵ(60) = 24, ties with 70, 80). -/
def x_hat_star_ex : Capacity := c60

/-- 80 is a J-minimizer. -/
theorem ex_hJ_opt : ∀ x : Capacity, J_true x_star_ex ≤ J_true x := by
  intro x
  cases x <;> unfold x_star_ex <;> simp

/-- 60 is a Ĵ-minimizer. -/
theorem ex_hĴ_opt : ∀ x : Capacity, J_approx x_hat_star_ex ≤ J_approx x := by
  intro x
  cases x <;> unfold x_hat_star_ex <;> simp

/-- Uniform approximation: |J − Ĵ| ≤ 3.6 (verified by exhaustive cases). -/
theorem ex_approx_bound : ∀ x : Capacity, |J_true x - J_approx x| ≤ (3.6 : ℝ) := by
  intro x
  cases x <;> simp <;> norm_num

/-- **Lemma applied**: J(x̂*) ≤ J(x*) + 2·3.6 = 33.6. Actual J(60) = 27.6 ≤ 33.6 ✓. -/
theorem ex_vertex_stability : J_true x_hat_star_ex ≤ J_true x_star_ex + 2 * (3.6 : ℝ) := by
  have hε_nonneg : 0 ≤ (3.6 : ℝ) := by norm_num
  exact vertex_stability hε_nonneg ex_approx_bound x_star_ex ex_hJ_opt x_hat_star_ex ex_hĴ_opt

/-- Actual suboptimality: 27.6 − 26.4 = 1.2 (far below the 7.2 bound).
    The bound is conservative because the LP vertex doesn't jump
    to the worst-case alternate optimum. -/
theorem ex_actual_suboptimality : J_true x_hat_star_ex - J_true x_star_ex = (1.2 : ℝ) := by
  unfold x_hat_star_ex x_star_ex
  simp

end DiscreteExample
