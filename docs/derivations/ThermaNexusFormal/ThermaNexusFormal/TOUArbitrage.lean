import ThermaNexusFormal.Common
import Mathlib

open Real

/-!
# TOU Storage Arbitrage Optimality Condition

Formalization of the Time-of-Use (TOU) electricity pricing storage arbitrage
optimality condition for district heating systems with heat pump-driven storage.

## Physical context

A district heating system uses heat pumps to meet demand Q₀ (off-peak) and
Q₁ (peak). Electricity prices differ: p₀ off-peak, p₁ peak, with p₁ > p₀ > 0.
Heat pumps convert electricity to heat with coefficients of performance COP₀
and COP₁. Adding thermal storage with charge/discharge efficiencies ηc, ηd
allows load shifting: charge Q_store units of heat off-peak (requiring
Q_store/ηc extra electricity output from the heat pump), discharge ηd·Q_store
at peak (reducing heat pump load). The round-trip efficiency is RTE = ηc·ηd.

## Main results

- **Theorem 1**: Storage arbitrage is strictly profitable (∃ Q_store > 0
  such that ΔC > 0) iff p₁/p₀ > COP₁/(COP₀ · ηc · ηd) = COP₁/(COP₀ · RTE).
- **Theorem 2**: When COP₀ = COP₁, the condition simplifies to
  p₁/p₀ > 1/(ηc·ηd) = 1/RTE.

## Proof sketch

Cost without storage: C₀ = p₀·Q₀/COP₀ + p₁·Q₁/COP₁
Cost with storage:    C_s = p₀·(Q₀ + Q_store/ηc)/COP₀ + p₁·(Q₁ − Q_store·ηd)/COP₁
Saving: ΔC = C₀ − C_s = Q_store · (p₁·ηd/COP₁ − p₀/(COP₀·ηc))

ΔC > 0 ⇔ p₁·ηd/COP₁ > p₀/(COP₀·ηc)
       ⇔ p₁·ηd·COP₀·ηc > p₀·COP₁          (cross-multiply positive denominators)
       ⇔ p₁/p₀ > COP₁/(COP₀·ηc·ηd)        (divide by p₀·COP₀·ηc·ηd > 0)
       ⇔ p₁/p₀ > COP₁/(COP₀·RTE)           (RTE = ηc·ηd)
-/

section TOUArbitrage

/-! ### Cost definitions -/

/-- Cost without storage: electricity cost for base demand Q₀, Q₁.
    Each period's cost = price × heat demand / COP. -/
def costWithoutStorage (p₀ p₁ COP₀ COP₁ Q₀ Q₁ : ℝ) : ℝ :=
  p₀ * Q₀ / COP₀ + p₁ * Q₁ / COP₁

/-- Cost with storage: base demand plus Q_store charge (off-peak) and discharge
    (peak). The term Q_store/ηc accounts for charge losses: storing Q_store heat
    requires Q_store/ηc extra electricity from the heat pump. Discharge ηd·Q_store
    reduces the heat pump load at peak. -/
def costWithStorage (p₀ p₁ COP₀ COP₁ ηc ηd Q₀ Q₁ Q_store : ℝ) : ℝ :=
  p₀ * (Q₀ + Q_store / ηc) / COP₀ + p₁ * (Q₁ - Q_store * ηd) / COP₁

/-- Cost saving from storage arbitrage: ΔC = C₀ − C_s.
    Positive value means storage reduces total electricity cost. -/
def costSaving (p₀ p₁ COP₀ COP₁ ηc ηd Q₀ Q₁ Q_store : ℝ) : ℝ :=
  costWithoutStorage p₀ p₁ COP₀ COP₁ Q₀ Q₁ -
  costWithStorage p₀ p₁ COP₀ COP₁ ηc ηd Q₀ Q₁ Q_store

/-- Round-trip efficiency: RTE = ηc·ηd. -/
def rte (ηc ηd : ℝ) : ℝ := ηc * ηd

/-! ### Lemma 1: Cost saving algebraic simplification -/

/-- **Lemma 1** (Cost saving formula).
    The cost saving simplifies to Q_store · (p₁·ηd/COP₁ − p₀/(COP₀·ηc)).
    The base demand terms Q₀, Q₁ cancel exactly because storage only shifts
    load temporally, it does not create or destroy heat demand.

    Requires all denominators nonzero: COP₀ ≠ 0, COP₁ ≠ 0, ηc ≠ 0.
    These hold in the physical setting where efficiencies are positive. -/
lemma cost_saving_formula (p₀ p₁ COP₀ COP₁ ηc ηd Q₀ Q₁ Q_store : ℝ)
    (hCOP0 : COP₀ ≠ 0) (hCOP1 : COP₁ ≠ 0) (hηc : ηc ≠ 0) :
    costSaving p₀ p₁ COP₀ COP₁ ηc ηd Q₀ Q₁ Q_store =
    Q_store * (p₁ * ηd / COP₁ - p₀ / (COP₀ * ηc)) := by
  dsimp [costSaving, costWithoutStorage, costWithStorage]
  field_simp [hCOP0, hCOP1, hηc]
  ring

/-! ### Lemma 2: Sign of savings determined by marginal term -/

/-- **Lemma 2** (Sign equivalence).
    When Q_store > 0, the cost saving is positive iff the marginal arbitrage
    term (p₁·ηd/COP₁ − p₀/(COP₀·ηc)) is positive. This separates the storage
    quantity decision from the price/efficiency parameters. -/
lemma cost_saving_pos_iff (p₀ p₁ COP₀ COP₁ ηc ηd Q₀ Q₁ Q_store : ℝ)
    (hCOP0 : COP₀ ≠ 0) (hCOP1 : COP₁ ≠ 0) (hηc : ηc ≠ 0)
    (hQstore : 0 < Q_store) :
    0 < costSaving p₀ p₁ COP₀ COP₁ ηc ηd Q₀ Q₁ Q_store ↔
    0 < p₁ * ηd / COP₁ - p₀ / (COP₀ * ηc) := by
  rw [cost_saving_formula p₀ p₁ COP₀ COP₁ ηc ηd Q₀ Q₁ Q_store hCOP0 hCOP1 hηc]
  constructor
  · intro h
    by_contra! hle
    -- hle : p₁*ηd/COP₁ − p₀/(COP₀*ηc) ≤ 0
    -- Since Q_store > 0, the product Q_store * X ≤ 0, contradicting h > 0
    have h_nonpos : Q_store * (p₁ * ηd / COP₁ - p₀ / (COP₀ * ηc)) ≤ 0 := by
      calc
        Q_store * (p₁ * ηd / COP₁ - p₀ / (COP₀ * ηc)) ≤ Q_store * 0 :=
          mul_le_mul_of_nonneg_left hle (by linarith)
        _ = 0 := by ring
    linarith
  · intro h
    exact mul_pos hQstore h

/-! ### Lemma 3: Core algebraic equivalence (cross-multiplication) -/

/-- **Lemma 3** (Arbitrage condition equivalence).
    The inequality with division (p₁·ηd/COP₁ > p₀/(COP₀·ηc)) is equivalent to
    the price-ratio form (p₁/p₀ > COP₁/(COP₀·ηc·ηd)) via cross-multiplication
    by positive denominators. All three cross-multiplied forms are equivalent
    by commutativity of multiplication.

    Proof: apply `div_lt_div_iff` twice (requires positive denominators) and
    use `ring` to show the resulting polynomial inequalities are identical. -/
lemma arbitrage_condition_equiv (p₀ p₁ COP₀ COP₁ ηc ηd : ℝ)
    (hp0 : 0 < p₀) (hCOP0 : 0 < COP₀) (hCOP1 : 0 < COP₁)
    (hηc : 0 < ηc) (hηd : 0 < ηd) :
    (p₀ / (COP₀ * ηc) < p₁ * ηd / COP₁) ↔ (p₁ / p₀ > COP₁ / (COP₀ * ηc * ηd)) := by
  have h_den1 : 0 < COP₀ * ηc := mul_pos hCOP0 hηc
  have h_den2 : 0 < COP₀ * ηc * ηd := mul_pos h_den1 hηd
  -- Step 1: clear COP₀, ηc, COP₁ from the marginal inequality
  have h_cross1 : p₀ / (COP₀ * ηc) < p₁ * ηd / COP₁ ↔ p₀ * COP₁ < p₁ * ηd * (COP₀ * ηc) := by
    rw [div_lt_div_iff h_den1 hCOP1]
    ring
  -- Step 2: reorder factors (commutativity of multiplication)
  have h_cross2 : p₀ * COP₁ < p₁ * ηd * (COP₀ * ηc) ↔ p₀ * COP₁ < p₁ * (COP₀ * ηc * ηd) := by
    ring
  -- Step 3: introduce p₀, COP₀*ηc*ηd denominators for the ratio form
  have h_cross3 : p₀ * COP₁ < p₁ * (COP₀ * ηc * ηd) ↔ COP₁ / (COP₀ * ηc * ηd) < p₁ / p₀ := by
    rw [div_lt_div_iff h_den2 hp0]
    ring
  -- Compose the chain of equivalences; final step is a > b ↔ b < a
  rw [h_cross1, h_cross2, h_cross3, gt_iff_lt]

/-! ### Theorem 1: TOU storage arbitrage profitability condition -/

/-- **Theorem 1** (TOU Storage Arbitrage Optimality Condition).

    Given physical parameters satisfying:
    - p₁ > p₀ > 0: peak electricity price strictly exceeds off-peak price
    - COP₀, COP₁ > 0: heat pump coefficients of performance are positive
    - ηc, ηd ∈ (0,1]: charge/discharge efficiencies are positive, bounded by 1
    - Q₀, Q₁ ≥ 0: base heat demands are nonnegative

    Storage arbitrage is strictly profitable — there exists a positive storage
    quantity Q_store achieving positive cost saving — if and only if the
    electricity price ratio exceeds the COP-adjusted reciprocal of the
    round-trip efficiency:

        p₁ / p₀ > COP₁ / (COP₀ · ηc · ηd) = COP₁ / (COP₀ · RTE)

    The efficiency upper bounds (ηc ≤ 1, ηd ≤ 1) are stated for physical
    completeness but are not needed in the algebraic proof — only positivity
    of all parameters is required.
-/
theorem theorem1_arbitrage_profitable_iff
    (p₀ p₁ COP₀ COP₁ ηc ηd Q₀ Q₁ : ℝ)
    (hp0 : 0 < p₀) (hp1 : 0 < p₁) (hp_gt : p₀ < p₁)
    (hCOP0 : 0 < COP₀) (hCOP1 : 0 < COP₁)
    (hηc : 0 < ηc) (hηc_le : ηc ≤ 1)
    (hηd : 0 < ηd) (hηd_le : ηd ≤ 1)
    (hQ0 : 0 ≤ Q₀) (hQ1 : 0 ≤ Q₁) :
    ((∃ Q_store : ℝ, 0 < Q_store ∧
      0 < costSaving p₀ p₁ COP₀ COP₁ ηc ηd Q₀ Q₁ Q_store) ↔
     p₁ / p₀ > COP₁ / (COP₀ * ηc * ηd)) := by
  have hCOP0_ne : COP₀ ≠ 0 := by linarith
  have hCOP1_ne : COP₁ ≠ 0 := by linarith
  have hηc_ne : ηc ≠ 0 := by linarith
  constructor
  · -- (→) If storage arbitrage is profitable, then price ratio exceeds threshold
    intro h_ex
    rcases h_ex with ⟨Q_store, hQpos, hCsaving⟩
    -- By Lemma 2, the marginal arbitrage term must be positive
    have h_marginal : 0 < p₁ * ηd / COP₁ - p₀ / (COP₀ * ηc) :=
      ((cost_saving_pos_iff p₀ p₁ COP₀ COP₁ ηc ηd Q₀ Q₁ Q_store
        hCOP0_ne hCOP1_ne hηc_ne hQpos).mp hCsaving)
    -- h_marginal: 0 < p₁·ηd/COP₁ − p₀/(COP₀·ηc) ⇒ p₀/(COP₀·ηc) < p₁·ηd/COP₁
    have h_div_ineq : p₀ / (COP₀ * ηc) < p₁ * ηd / COP₁ := by linarith
    -- Apply Lemma 3 to convert to the price-ratio form
    exact ((arbitrage_condition_equiv p₀ p₁ COP₀ COP₁ ηc ηd
      hp0 hCOP0 hCOP1 hηc hηd).mp h_div_ineq)
  · -- (←) If price ratio exceeds threshold, we can exhibit a profitable Q_store
    intro h_ratio
    -- h_ratio: p₁/p₀ > COP₁/(COP₀·ηc·ηd)
    -- Convert to the marginal inequality via Lemma 3
    have h_div_ineq : p₀ / (COP₀ * ηc) < p₁ * ηd / COP₁ :=
      ((arbitrage_condition_equiv p₀ p₁ COP₀ COP₁ ηc ηd
        hp0 hCOP0 hCOP1 hηc hηd).mpr h_ratio)
    have h_marginal : 0 < p₁ * ηd / COP₁ - p₀ / (COP₀ * ηc) := by linarith
    -- Choose any positive Q_store; Q_store = 1 suffices as the condition is
    -- independent of storage quantity (Lemma 2)
    use 1
    constructor
    · norm_num
    · -- costSaving(Q_store=1) = 1 · (marginal term) > 0
      rw [cost_saving_formula p₀ p₁ COP₀ COP₁ ηc ηd Q₀ Q₁ 1
        hCOP0_ne hCOP1_ne hηc_ne]
      nlinarith

/-! ### Theorem 2: Constant COP simplification -/

/-- **Theorem 2** (Constant COP simplification).

    When the heat pump COP is the same in both periods (COP₀ = COP₁ = COP),
    the arbitrage condition simplifies to the familiar energy-storage result:

        p₁ / p₀ > 1 / (ηc · ηd) = 1 / RTE

    The COP cancels because it affects both periods equally — the heat pump
    efficiency does not interact with the time-shifting decision when it is
    symmetric across periods.

    Physical interpretation: storage is profitable when the peak-to-off-peak
    price ratio exceeds the reciprocal of the round-trip efficiency. For
    example, with ηc = ηd = 0.9 (RTE = 0.81), the condition is p₁/p₀ > 1.235.
-/
theorem theorem2_constant_cop_simplification
    (p₀ p₁ COP ηc ηd Q₀ Q₁ : ℝ)
    (hp0 : 0 < p₀) (hp1 : 0 < p₁) (hp_gt : p₀ < p₁)
    (hCOP : 0 < COP)
    (hηc : 0 < ηc) (hηc_le : ηc ≤ 1)
    (hηd : 0 < ηd) (hηd_le : ηd ≤ 1)
    (hQ0 : 0 ≤ Q₀) (hQ1 : 0 ≤ Q₁) :
    ((∃ Q_store : ℝ, 0 < Q_store ∧
      0 < costSaving p₀ p₁ COP COP ηc ηd Q₀ Q₁ Q_store) ↔
     p₁ / p₀ > 1 / (ηc * ηd)) := by
  -- Instantiate Theorem 1 with COP₀ = COP₁ = COP
  have h_theorem1 := theorem1_arbitrage_profitable_iff
    p₀ p₁ COP COP ηc ηd Q₀ Q₁
    hp0 hp1 hp_gt hCOP hCOP hηc hηc_le hηd hηd_le hQ0 hQ1
  -- h_theorem1: (∃ Q_store > 0, costSaving > 0) ↔ p₁/p₀ > COP/(COP·ηc·ηd)
  -- Simplify RHS: COP/(COP·ηc·ηd) = 1/(ηc·ηd)
  rw [h_theorem1]
  -- Goal: p₁/p₀ > COP/(COP * ηc * ηd) ↔ p₁/p₀ > 1/(ηc * ηd)
  -- The right-hand sides are equal by algebraic cancellation
  have h_simplify : COP / (COP * ηc * ηd) = 1 / (ηc * ηd) := by
    field_simp [hCOP.ne.symm, (mul_pos hηc hηd).ne.symm]
    ring
  rw [h_simplify]

/-! ### Numerical examples

    These examples verify the theorems with concrete district heating parameters
    and demonstrate both profitable and unprofitable arbitrage scenarios. -/

/-- **Example 1** (Profitable arbitrage).

    Off-peak: p₀ = 0.3 ¥/kWh, COP₀ = 3.5
    Peak:     p₁ = 1.0 ¥/kWh, COP₁ = 3.0
    Storage:  ηc = 0.95, ηd = 0.95 → RTE = 0.9025

    Condition check:
    p₁/p₀ = 1.0/0.3 ≈ 3.333
    COP₁/(COP₀·RTE) = 3.0/(3.5 × 0.9025) ≈ 0.950
    3.333 > 0.950 → arbitrage is strictly profitable.

    With Q_store = 1 MWh, the cost saving is approximately 240 ¥. -/
example : (∃ Q_store : ℝ, 0 < Q_store ∧
    0 < costSaving (0.3 : ℝ) (1.0 : ℝ) (3.5 : ℝ) (3.0 : ℝ)
    (0.95 : ℝ) (0.95 : ℝ) (5.0 : ℝ) (8.0 : ℝ) Q_store) := by
  refine ⟨1, by norm_num, ?_⟩
  unfold costSaving costWithoutStorage costWithStorage
  norm_num

/-- **Example 2** (Theorem 1 verified numerically).
    The price ratio exceeds the threshold for the example parameters. -/
example : (1.0 : ℝ) / (0.3 : ℝ) > (3.0 : ℝ) / ((3.5 : ℝ) * (0.95 : ℝ) * (0.95 : ℝ)) := by
  norm_num

/-- **Example 3** (Theorem 2 verified: constant COP).
    With COP₀ = COP₁ = 3.5, condition simplifies to p₁/p₀ > 1/(ηc·ηd) ≈ 1.108. -/
example :
    let p₀ : ℝ := 0.3; let p₁ : ℝ := 1.0; let COP : ℝ := 3.5
    let ηc : ℝ := 0.95; let ηd : ℝ := 0.95
    p₁ / p₀ > 1 / (ηc * ηd) := by
  norm_num

/-- **Example 4** (Counterexample: price ratio too low for profitable arbitrage).

    p₀ = 0.3 ¥/kWh, p₁ = 0.315 ¥/kWh (only 5% peak premium)
    COP₀ = COP₁ = 3.0, ηc = ηd = 0.9 → RTE = 0.81

    p₁/p₀ = 1.05
    1/RTE = 1/0.81 ≈ 1.235
    Since 1.05 < 1.235, condition fails → no Q_store > 0 can yield positive savings.

    This uses Theorem 2 (constant COP) for the proof. -/
theorem no_arbitrage_when_ratio_insufficient :
    ¬ (∃ Q_store : ℝ, 0 < Q_store ∧
      0 < costSaving (0.3 : ℝ) (0.315 : ℝ) (3.0 : ℝ) (3.0 : ℝ)
      (0.9 : ℝ) (0.9 : ℝ) (5.0 : ℝ) (8.0 : ℝ) Q_store) := by
  -- By Theorem 2, profitability ⇔ p₁/p₀ > 1/(ηc·ηd)
  -- Here p₁/p₀ = 0.315/0.3 = 1.05, and 1/(0.9·0.9) = 1/0.81 ≈ 1.2346
  -- Since 1.05 < 1.2346, the condition fails
  have h_ratio_not_gt : ¬ ((0.315 : ℝ) / (0.3 : ℝ) > 1 / ((0.9 : ℝ) * (0.9 : ℝ))) := by
    norm_num
  -- Instantiate Theorem 2 with the example parameters
  have h_equiv := theorem2_constant_cop_simplification
    (0.3 : ℝ) (0.315 : ℝ) (3.0 : ℝ) (0.9 : ℝ) (0.9 : ℝ) (5.0 : ℝ) (8.0 : ℝ)
    (by norm_num) (by norm_num) (by norm_num) (by norm_num)
    (by norm_num) (by norm_num) (by norm_num) (by norm_num)
    (by norm_num) (by norm_num)
  -- h_equiv: (∃ Q_store > 0, costSaving > 0) ↔ p₁/p₀ > 1/(ηc·ηd)
  rw [h_equiv]
  exact h_ratio_not_gt

/-- **Example 5** (RTE interpretation).

    Verify that the RTE function correctly computes ηc·ηd and that Theorem 1
    can be expressed using RTE as: p₁/p₀ > COP₁/(COP₀ · RTE). -/
example (COP₀ COP₁ ηc ηd : ℝ) : rte ηc ηd = ηc * ηd := rfl

/-- With RTE notation, the threshold is COP₁/(COP₀ · RTE(ηc, ηd)). -/
example (p₀ p₁ COP₀ COP₁ ηc ηd : ℝ) (hp0 : 0 < p₀) (hCOP0 : 0 < COP₀)
    (hηc : 0 < ηc) (hηd : 0 < ηd) :
    (COP₁ / (COP₀ * ηc * ηd) = COP₁ / (COP₀ * rte ηc ηd)) := by
  simp [rte, mul_assoc]

end TOUArbitrage
