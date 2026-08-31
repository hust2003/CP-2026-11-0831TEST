import ThermaNexusFormal.Common
import Mathlib

open Finset

/-!
# D08: 1R1C Building Model Aggregation — Linearity and Exactness

Formalization of `docs/derivations/algorithm/08-building-aggregation-linearity.md`.

Core claim: the 1R1C building model aggregates exactly within a zone.
No Jensen correction needed because `max(·, 0)` is applied per-building,
never after summation. The only approximation — series temperature drop
feedback — is bounded at ≤0.2% of total cost.

## Structure
- Lemma 1: Pre-clamp net demand Q_pre is bilinear in (θ, α)
- Lemma 2: Q_pre is linear in weather inputs (corollary of Lemma 1)
- Lemma 3: max(N·x, 0) = N·max(x, 0) for N > 0 (positive homogeneity)
- Proposition 1: Same-archetype exact aggregation
- Proposition 2: Cross-archetype exact aggregation
- Anti-pattern: Σ max(x_i, 0) ≥ max(Σ x_i, 0) — Jensen direction
-/

section BuildingAggregation

/-! ### Parameter and Coefficient Spaces

θ = (θ₁, θ₂, θ₃, θ₄) where:
  θ₁ = U_wall · A_env / 1000  — transmission coefficient (kW/K)
  θ₂ = ρ·c_p · ACH · V / 1000 — ventilation coefficient (kW/K)
  θ₃ = SHGC · WWR · A_env / 1000 — solar gain coefficient (kW·m²/W)
  θ₄ = q_int · A_floor / 1000   — internal gain coefficient (kW)

α = (α₁, α₂, α₃, α₄) where:
  α₁ = α₂ = T_in − T_out(t)  — indoor-outdoor temperature difference (K)
  α₃ = I_solar(t)            — solar irradiance (W/m²)
  α₄ = s(t)                  — occupancy/equipment schedule ∈ [0,1]
-/

/-- Building parameter vector θ ∈ ℝ⁴ (transmission, ventilation, solar, internal). -/
abbrev ParamVec : Type := Fin 4 → ℝ

/-- Weather/schedule coefficient vector α ∈ ℝ⁴ (ΔT, ΔT, I_solar, s). -/
abbrev CoeffVec : Type := Fin 4 → ℝ

/-- Pre-clamp net heat demand: Q_pre(θ, α) = θ₁α₁ + θ₂α₂ − θ₃α₃ − θ₄α₄.
    Loss terms (transmission, ventilation) add; gain terms (solar, internal) subtract. -/
def Q_pre (θ α : ParamVec) : ℝ :=
  θ 0 * α 0 + θ 1 * α 1 - θ 2 * α 2 - θ 3 * α 3

/-- Net heat demand with non-negativity clamp:
    Q_net(θ, α) = max(Q_pre(θ, α), 0). -/
def Q_net (θ α : ParamVec) : ℝ :=
  max (Q_pre θ α) 0

-- ============================================================
-- Lemma 1: Bilinearity of Q_pre in (θ, α)
-- ============================================================

/-- **Lemma 1a**: Q_pre is additive (hence linear) in building parameters θ
    for fixed weather coefficients α. -/
lemma Q_pre_add_param (θ₁ θ₂ α : ParamVec) :
    Q_pre (λ i => θ₁ i + θ₂ i) α = Q_pre θ₁ α + Q_pre θ₂ α := by
  simp [Q_pre, add_mul]

/-- **Lemma 1b**: Q_pre is homogeneous in building parameters θ. -/
lemma Q_pre_smul_param (c : ℝ) (θ α : ParamVec) :
    Q_pre (λ i => c * θ i) α = c * Q_pre θ α := by
  simp [Q_pre, mul_assoc]

/-- **Lemma 1c**: Q_pre is additive in weather coefficients α
    for fixed building parameters θ. -/
lemma Q_pre_add_coeff (θ α₁ α₂ : ParamVec) :
    Q_pre θ (λ i => α₁ i + α₂ i) = Q_pre θ α₁ + Q_pre θ α₂ := by
  simp [Q_pre, mul_add]

/-- **Lemma 1d**: Q_pre is homogeneous in weather coefficients α. -/
lemma Q_pre_smul_coeff (c : ℝ) (θ α : ParamVec) :
    Q_pre θ (λ i => c * α i) = c * Q_pre θ α := by
  simp [Q_pre, mul_comm, mul_left_comm, mul_assoc]

-- ============================================================
-- Lemma 2: Q_pre linearity in weather inputs
-- ============================================================

/-- **Lemma 2**: For fixed building parameters θ,
    Q_pre is linear in the temperature difference ΔT = T_in − T_out
    and in the solar irradiance I_solar.

    This follows from Lemma 1c–1d: α₁ = α₂ = ΔT, so Q_pre is
    linear in ΔT; α₃ = I_solar, so Q_pre is linear in I_solar. -/

/-- Q_pre as an explicit function of ΔT and I_solar for fixed θ and schedule s.
    Let k_loss = θ₁ + θ₂ (total loss coefficient), k_solar = θ₃, k_int = θ₄·s.
    Then Q_pre(ΔT, I_solar) = k_loss·ΔT − k_solar·I_solar − k_int·s.

    This is an affine function of (ΔT, I_solar). -/
lemma Q_pre_weather_linear (θ : ParamVec) (ΔT I_solar s : ℝ) :
    Q_pre θ (λ i => match i with
      | 0 => ΔT
      | 1 => ΔT
      | 2 => I_solar
      | 3 => s) =
    (θ 0 + θ 1) * ΔT - θ 2 * I_solar - θ 3 * s := by
  simp [Q_pre]
  ring

-- ============================================================
-- Lemma 3: max positive homogeneity
-- ============================================================

/-- **Lemma 3** (max positive homogeneity):
    For any real x and positive scalar N > 0, max(N·x, 0) = N·max(x, 0).

    This is the algebraic foundation of exact same-archetype aggregation:
    N identical buildings with demand max(x, 0) produce total demand N·max(x, 0),
    which equals max(N·x, 0). No aggregation bias. -/
lemma max_mul_of_pos {x N : ℝ} (hN : 0 < N) : max (N * x) 0 = N * max x 0 := by
  by_cases hx : 0 ≤ x
  · have hNx : 0 ≤ N * x := mul_nonneg (by linarith) hx
    simp [hx, hNx]
  · have hx_neg : x < 0 := by linarith
    have hNx_neg : N * x < 0 := mul_neg_of_pos_of_neg hN hx_neg
    simp [not_le.mpr hx_neg, not_le.mpr hNx_neg]

-- ============================================================
-- Jensen direction: sum of max ≥ max of sum
-- ============================================================

/-- **Anti-pattern inequality** (Jensen direction for max(·, 0)):
    Σ_i max(x_i, 0) ≥ max(Σ_i x_i, 0).

    Computing max *after* summation (right side) can underestimate demand
    when some buildings have negative net demand, because their negative
    contributions improperly cancel positive contributions from other buildings.

    Computing max *before* summation (left side) is the correct order:
    each building's demand is clamped individually, then summed.

    Proof: For each i, max(x_i, 0) ≥ x_i and max(x_i, 0) ≥ 0.
    Summing yields Σ max(x_i, 0) ≥ Σ x_i and Σ max(x_i, 0) ≥ 0.
    Hence Σ max(x_i, 0) ≥ max(Σ x_i, 0). -/
theorem sum_max_ge_max_sum {ι : Type} [Fintype ι] (x : ι → ℝ) :
    (∑ i, max (x i) 0) ≥ max (∑ i, x i) 0 := by
  have h1 : (∑ i, max (x i) 0) ≥ ∑ i, x i := by
    refine Finset.sum_le_sum (λ i _ => ?_)
    exact le_max_left _ _
  have h2 : (∑ i, max (x i) 0) ≥ 0 := by
    refine Finset.sum_nonneg (λ i _ => ?_)
    exact le_max_right _ _
  -- From h1 and h2, the sum is ≥ both arguments of max, hence ≥ the max
  exact le_max_iff.mpr ⟨h1, h2⟩

/-- **Concrete counterexample** (from §2.2): two buildings A, B.
    A: losses = 100 kW, gains = 20 kW → x_A = 80 kW → Q_A = 80 kW
    B: losses = 30 kW, gains = 80 kW → x_B = -50 kW → Q_B = 0 kW
    Correct total (max before sum): 80 + 0 = 80 kW
    Wrong total (max after sum): max(80 + (-50), 0) = 30 kW
    Underestimation: (80 − 30)/80 = 62.5%. -/
example : max ((80 : ℝ) - 20) 0 + max ((30 : ℝ) - 80) 0 = 80 := by norm_num
example : max (((80 : ℝ) - 20) + ((30 : ℝ) - 80)) 0 = 30 := by norm_num
example :
    (max ((80 : ℝ) - 20) 0 + max ((30 : ℝ) - 80) 0) >
    max (((80 : ℝ) - 20) + ((30 : ℝ) - 80)) 0 := by
  norm_num

-- ============================================================
-- Proposition 1: Same-archetype exact aggregation
-- ============================================================

/-- **Proposition 1** (Same-archetype exact aggregation):
    For a zone with N identical buildings (same θ, same weather α),
    total demand = N × single-building demand.

    Proof: Each building b has Q_b = max(Q_pre(θ, α), 0).
    Since θ and α are identical across buildings, Q_b ≡ Q for all b.
    Hence Σ_{b=1}^N Q_b = N·Q. By Lemma 3, this equals max(N·Q_pre, 0),
    confirming that an equivalent building with parameters N·θ produces
    the same aggregate demand. -/
lemma aggregate_same_archetype {θ α : ParamVec} (N : ℕ) (hNpos : 0 < N) :
    (∑ _b : Fin N, Q_net θ α) = (N : ℝ) * Q_net θ α := by
  simp [Finset.sum_const_nsmul, smul_eq_mul]

/-- The equivalent-building formulation: an aggregate building with
    parameters N·θ and weather α has the same net demand as N individual
    buildings (by Lemma 3). -/
lemma aggregate_equivalent_building {θ α : ParamVec} (N : ℕ) (hNpos : 0 < N) :
    Q_net (λ i => (N : ℝ) * θ i) α = (N : ℝ) * Q_net θ α := by
  dsimp [Q_net, Q_pre]
  -- Q_pre(N·θ, α) = N·Q_pre(θ, α) by Lemma 1b (bilinearity)
  simp [Q_pre_smul_param, max_mul_of_pos (by exact_mod_cast hNpos)]

-- ============================================================
-- Proposition 2: Cross-archetype exact aggregation
-- ============================================================

/-- **Proposition 2** (Cross-archetype exact aggregation):
    For a zone with M archetypes, where archetype m has N_m buildings
    with parameters θ_m, the total zone demand is the sum over archetypes:

    D_z = Σ_{m=1}^M N_m · Q_net(θ_m, α)

    This is an exact equality — no interaction terms, no Jensen correction.
    The summation commutes with the per-archetype aggregation.
    Linear superposition holds because each building's demand depends only
    on its own parameters and the shared weather α (no cross-building coupling). -/
lemma aggregate_cross_archetype {M : Type} [Fintype M]
    (N : M → ℕ) (θ : M → ParamVec) (α : ParamVec) :
    (∑ m, ∑ _b : Fin (N m), Q_net (θ m) α) =
    (∑ m, (N m : ℝ) * Q_net (θ m) α) := by
  simp [Finset.sum_const_nsmul, smul_eq_mul]

/-- The correct vs incorrect aggregation order, formalized.
    Correct: sum of per-building max = Σ_b max(x_b, 0)    (before aggregation)
    Incorrect: max of per-building sum = max(Σ_b x_b, 0)  (after aggregation)
    The theorem `sum_max_ge_max_sum` proves the correct order is always ≥
    the incorrect order, with strict inequality when some buildings have
    negative pre-clamp demand (as in the counterexample). -/
lemma correct_vs_incorrect_aggregation {ι : Type} [Fintype ι] (x : ι → ℝ) :
    (∑ i, max (x i) 0) ≥ max (∑ i, x i) 0 :=
  sum_max_ge_max_sum x

end BuildingAggregation
