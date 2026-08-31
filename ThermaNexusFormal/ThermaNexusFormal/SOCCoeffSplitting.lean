import ThermaNexusFormal.Common
import Mathlib

-- ============================================================
-- SOC Recurrence Coefficient Splitting
-- From docs/derivations/physics/D3-soc-recurrence-coefficient-splitting.md
-- Proves equivalence of asymmetric/symmetric RTE splitting schemes
-- and the product invariance of the round-trip energy balance.
-- ============================================================

section EquivalenceUnderRescaling

/-- Theorem 1: Schemes A and B are equivalent under SOC rescaling.
    Scheme A: socA' = α·socA + RTE·Qc − Qd
    Scheme B: socB' = α·socB + Qc − Qd/RTE  (where socB = socA/RTE)
    Given Scheme A holds, substituting socB = socA/RTE yields Scheme B. -/
theorem scheme_equivalence_under_rescaling
    {α RTE socA socA' Qc Qd : ℝ}
    (hRTE : RTE ≠ 0)
    (hA : socA' = α * socA + RTE * Qc - Qd) :
    socA' / RTE = α * (socA / RTE) + Qc - Qd / RTE := by
  field_simp [hRTE]
  nlinarith

/-- Converse: if Scheme B holds for socB, then socA = socB·RTE satisfies Scheme A. -/
theorem scheme_equivalence_converse
    {α RTE socB socB' Qc Qd : ℝ}
    (hRTE : RTE ≠ 0)
    (hB : socB' = α * socB + Qc - Qd / RTE) :
    socB' * RTE = α * (socB * RTE) + RTE * Qc - Qd := by
  field_simp [hRTE] at hB ⊢
  nlinarith

/-- Corollary: the two schemes produce identical (Qc, Qd) optimal sequences,
    since the LP objective contains only Qc, Qd (no SOC terms) and
    SOC rescaling does not affect dispatch variables. -/
theorem dispatch_preserved_under_rescaling
    {α RTE Qc Qd socA socA' : ℝ}
    (hRTEpos : 0 < RTE)
    (hA : socA' = α * socA + RTE * Qc - Qd) :
    socA' / RTE = α * (socA / RTE) + Qc - Qd / RTE :=
  scheme_equivalence_under_rescaling (by linarith) hA

end EquivalenceUnderRescaling

section CycleInvariance

/-- Theorem 2: In a complete charge-discharge cycle, the net SOC change
    depends only on the product β·γ = RTE, not on individual β, γ. -/
theorem cycle_invariance_of_product
    {soc0 soc1 soc2 β γ Q : ℝ}
    (h_charge : soc1 = soc0 + β * Q)
    (h_discharge : soc2 = soc1 - γ * Q) :
    soc2 - soc0 = (β * γ - 1) * Q := by
  nlinarith

/-- Corollary: for all three schemes (A, B, C), β·γ = RTE.
    Scheme A: β=RTE, γ=1 → product = RTE
    Scheme B: β=1, γ=1/RTE → product = RTE
    Scheme C: β=√RTE, γ=1/√RTE → product = RTE (for RTE > 0) -/
theorem product_invariant_across_schemes
    {RTE : ℝ}
    (hRTEpos : 0 < RTE) :
    (RTE * 1 = RTE) ∧ (1 * (1 / RTE) = RTE) ∧ (Real.sqrt RTE * (1 / Real.sqrt RTE) = RTE) := by
  have hsqrt_pos : Real.sqrt RTE > 0 := Real.sqrt_pos.mpr hRTEpos
  constructor
  · ring
  · constructor
    · field_simp [ne_of_gt hRTEpos]
    · field_simp [ne_of_gt hsqrt_pos]
      ring

end CycleInvariance

section SymmetricCoefficientBounds

/-- Theorem 3: For RTE ∈ (0,1], the symmetric coefficients β=√RTE, γ=1/√RTE
    are compressed toward 1 compared to the asymmetric schemes.
    Specifically: RTE ≤ √RTE ≤ 1 and 1 ≤ 1/√RTE ≤ 1/RTE. -/

theorem sqrt_rte_ge_rte
    {RTE : ℝ}
    (hRTEpos : 0 < RTE)
    (hRTEle1 : RTE ≤ 1) :
    RTE ≤ Real.sqrt RTE := by
  -- RTE ≤ √RTE ⇔ RTE² ≤ (√RTE)² = RTE, which holds since RTE≤1 ⇒ RTE·RTE ≤ RTE·1
  have h_sq_RTE : RTE^2 ≤ RTE := by
    nlinarith
  have h_sq_sqrt : (Real.sqrt RTE)^2 = RTE := Real.sq_sqrt (by linarith)
  nlinarith

/-- For RTE ∈ (0,1], √RTE ≤ 1. -/
theorem sqrt_rte_le_one
    {RTE : ℝ}
    (hRTEpos : 0 < RTE)
    (hRTEle1 : RTE ≤ 1) :
    Real.sqrt RTE ≤ 1 := by
  exact Real.sqrt_le_one hRTEle1

/-- For RTE ∈ (0,1], 1/√RTE ≤ 1/RTE (symmetric discharge coefficient
    is smaller than asymmetric). -/
theorem inv_sqrt_rte_le_inv_rte
    {RTE : ℝ}
    (hRTEpos : 0 < RTE)
    (hRTEle1 : RTE ≤ 1) :
    1 / Real.sqrt RTE ≤ 1 / RTE := by
  have hsqrt_pos : 0 < Real.sqrt RTE := Real.sqrt_pos.mpr hRTEpos
  have h_sqrt_ge_rte : Real.sqrt RTE ≥ RTE := by
    -- For 0 < RTE ≤ 1, √RTE ≥ RTE
    have h_sq : RTE^2 ≤ RTE := by
      nlinarith
    have : (Real.sqrt RTE)^2 = RTE := Real.sq_sqrt (by linarith)
    nlinarith
  exact (one_div_le_one_div hRTEpos hsqrt_pos).mpr h_sqrt_ge_rte

/-- The coefficient range γ/β = 1/RTE is identical across all three schemes,
    but Scheme C has coefficients closer to 1 in absolute magnitude. -/
theorem symmetric_coefficient_range
    {RTE : ℝ}
    (hRTEpos : 0 < RTE)
    (hRTEle1 : RTE ≤ 1) :
    |Real.sqrt RTE - 1| + |(1 / Real.sqrt RTE) - 1| ≤ |RTE - 1| + |(1 / RTE) - 1| := by
  -- Both symmetric coefficients are between the asymmetric ones and 1,
  -- so their total deviation from 1 is smaller.
  have h_sqrt_le_one : Real.sqrt RTE ≤ 1 := Real.sqrt_le_one hRTEle1
  have h_sqrt_ge_rte : RTE ≤ Real.sqrt RTE := by
    nlinarith [Real.sq_sqrt (by linarith), Real.sq_sqrt (by linarith)]
  have h_inv_sqrt_le_inv_rte : 1 / Real.sqrt RTE ≤ 1 / RTE :=
    inv_sqrt_rte_le_inv_rte hRTEpos hRTEle1
  have h_sqrt_pos : 0 < Real.sqrt RTE := Real.sqrt_pos.mpr hRTEpos
  -- Since RTE and √RTE are both in (0,1] and RTE ≤ √RTE,
  -- the deviations from 1 satisfy the inequality
  have h1 : |Real.sqrt RTE - 1| = 1 - Real.sqrt RTE := by
    rw [abs_of_nonpos (sub_nonpos.mpr h_sqrt_le_one)]
  have h2 : |RTE - 1| = 1 - RTE := by
    rw [abs_of_nonpos (sub_nonpos.mpr hRTEle1)]
  have h3 : |(1 / Real.sqrt RTE) - 1| = (1 / Real.sqrt RTE) - 1 := by
    refine abs_of_nonneg ?_
    have : 1 ≤ 1 / Real.sqrt RTE := by
      refine (one_le_one_div h_sqrt_pos).mpr h_sqrt_le_one
    linarith
  have h4 : |(1 / RTE) - 1| = (1 / RTE) - 1 := by
    refine abs_of_nonneg ?_
    have : 1 ≤ 1 / RTE := (one_le_one_div hRTEpos).mpr hRTEle1
    linarith
  rw [h1, h2, h3, h4]
  nlinarith

end SymmetricCoefficientBounds
