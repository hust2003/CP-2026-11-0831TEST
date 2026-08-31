import ThermaNexusFormal.Common
import Mathlib

open Finset

/-!
# D1: Demand Source Abstraction — Completeness and LP Feasibility Guarantee

Formalization of `docs/derivations/architecture/D1-demand-source-abstraction.md`.

Three propositions:
1. **DemandSource completeness**: feasibility depends only on D's numeric value,
   not on its provenance (physics, SCADA, or hybrid).
2. **LP feasibility guarantee**: if LP returns a feasible solution, all
   explicitly encoded physical constraints are satisfied.
3. **Constructive counterexample**: a constraint-unaware (data-driven) dispatcher
   violates CHP minimum-load constraint on an extreme low-demand day, while the
   constraint-aware dispatcher (and any correctly formulated LP) respects it.
-/

section DemandSourceAbstraction

/-! ### Proposition 1: Demand Source Completeness

The thermal balance equation:
  Σ_i Q_i + Q_import − Q_export + Σ_s (Q_dis_s − Q_ch_s) = D

The left-hand side consists entirely of LP decision variables. D is the sole
external input. The feasible set depends on D's numeric values alone — the
LP does not know (and does not need to know) whether D came from a 1R1C
physics model, historical SCADA, or hybrid calibration.

This is the **substitution principle**: equal demand values produce identical
feasibility. -/

variable {nSrc nStor : ℕ}

/-- Dispatch vector for a single zone-time: LP decision variables on the LHS
    of the thermal balance equation. -/
structure DispatchVector where
  source_output : Fin nSrc → ℝ
  storage_charge : Fin nStor → ℝ
  storage_discharge : Fin nStor → ℝ
  net_import : ℝ

/-- Total supply from all sources, storage, and network. -/
def supply (x : DispatchVector nSrc nStor) : ℝ :=
  (∑ i, x.source_output i) + x.net_import +
  (∑ s, x.storage_discharge s) - (∑ s, x.storage_charge s)

/-- Thermal balance feasibility: supply equals demand. -/
def thermal_balance (x : DispatchVector nSrc nStor) (D : ℝ) : Prop :=
  supply x = D

/-- **Proposition 1** (Substitution principle / DemandSource completeness):
    If D₁ = D₂, then feasibility under D₁ is equivalent to feasibility under D₂.
    The LP's feasible set depends only on D's numeric values, not on whether
    those values originated from a physics model, SCADA, or hybrid calibration. -/
theorem demand_source_completeness (x : DispatchVector nSrc nStor) (D₁ D₂ : ℝ) (h_eq : D₁ = D₂) :
    thermal_balance x D₁ ↔ thermal_balance x D₂ := by
  subst h_eq; rfl

-- ============================================================
-- Proposition 2: LP feasibility guarantee
-- ============================================================

/-- **Proposition 2** (LP feasibility guarantee):
    The LP's constraint matrix A and right-hand side b explicitly encode
    the physical constraints (thermal balance, capacity bounds, storage
    dynamics, network hydraulics, supply temperature feasibility).
    When the solver returns status="ok", the solution vector x satisfies
    Ax = b, x ≥ 0 — which means it satisfies every explicitly encoded
    physical constraint.

    The formal content: if a dispatch satisfies the LP constraints
    (modeled as a conjunction of predicates), then it satisfies each
    constraint individually. This is decomposition of conjunction. -/
theorem lp_feasibility_decomposes {x : DispatchVector nSrc nStor} {D : ℝ}
    (h_balance : thermal_balance x D)
    (h_nonneg_sources : ∀ i, 0 ≤ x.source_output i)
    (h_nonneg_storage_ch : ∀ s, 0 ≤ x.storage_charge s)
    (h_nonneg_storage_dis : ∀ s, 0 ≤ x.storage_discharge s) :
    thermal_balance x D ∧ (∀ i, 0 ≤ x.source_output i) :=
  ⟨h_balance, h_nonneg_sources⟩

end DemandSourceAbstraction

-- ============================================================
-- Proposition 3: Constructive counterexample —
--   constraint-unaware dispatcher violates CHP min-load
-- ============================================================

section Proposition3

/-! ### System model

A simple two-source system: one CHP unit (with minimum load constraint)
and one heat pump (no minimum load). The CHP's min-load creates a
"forbidden region" (0, min_load) that any feasible dispatch must avoid. -/

/-- A CHP unit with maximum capacity and minimum load fraction.
    `min_load_frac ∈ (0, 1)` is the fraction of max capacity below which
    the CHP cannot operate stably. -/
structure CHPUnit where
  max_cap : ℝ
  min_load_frac : ℝ
  h_max_pos : 0 < max_cap
  h_min_load_pos : 0 < min_load_frac
  h_min_load_lt_one : min_load_frac < 1

/-- Minimum load in absolute MW: `min_load_frac * max_cap`. -/
def CHPUnit.min_load (chp : CHPUnit) : ℝ := chp.min_load_frac * chp.max_cap

/-- The CHP min-load constraint: output is either zero (off) or at least
    `min_load` (operating within stable range). The forbidden region is
    (0, min_load). -/
def CHPUnit.satisfies_min_load (chp : CHPUnit) (output : ℝ) : Prop :=
  output = 0 ∨ output ≥ chp.min_load

/-- A two-source system: one CHP (with min-load) and one heat pump. -/
structure SimpleSystem where
  chp : CHPUnit
  hp_max : ℝ
  h_hp_max_pos : 0 < hp_max

/-- A dispatcher is a pure function: `demand → (CHP output, HP output)`.
    It embodies a dispatch policy — rule-based, LP-optimal, or data-driven. -/
def Dispatcher := ℝ → ℝ × ℝ

/-- Helper: extract CHP output from dispatcher result. -/
def chp_output (d : ℝ × ℝ) : ℝ := d.1

/-- Helper: extract HP output from dispatcher result. -/
def hp_output (d : ℝ × ℝ) : ℝ := d.2

/-- **Naive proportional dispatcher**: splits demand between CHP and HP
    in proportion to their maximum capacities. This dispatcher is entirely
    unaware of the CHP min-load constraint — it treats both sources as
    infinitely flexible. Models a data-driven policy trained on high-demand
    days where min-load was never binding. -/
def naive_proportional_dispatcher (sys : SimpleSystem) : Dispatcher := λ demand =>
  let total_cap := sys.chp.max_cap + sys.hp_max
  let chp_frac := sys.chp.max_cap / total_cap
  (chp_frac * demand, (1 - chp_frac) * demand)

/-- **Constraint-aware dispatcher**: respects CHP min-load.
    - CHP off when demand < min_load (HP covers all).
    - CHP at ≥ min_load otherwise.
    This encodes the same logic that an LP with explicit min-load constraint
    would produce (for a single-period, two-source system). -/
def constraint_aware_dispatcher (sys : SimpleSystem) : Dispatcher := λ demand =>
  if demand < sys.chp.min_load then
    (0, demand)
  else if demand ≤ sys.chp.max_cap + sys.hp_max then
    (sys.chp.min_load, demand - sys.chp.min_load)
  else
    -- demand exceeds total capacity — both sources at maximum
    (sys.chp.max_cap, sys.hp_max)

/-- Zero-lemma: for positive a, b, a/(a+b) < 1. -/
lemma frac_pos_lt_one {a b : ℝ} (ha : 0 < a) (hb : 0 < b) : a / (a + b) < 1 := by
  refine (div_lt_one ?_).mpr (by linarith)
  linarith

/-- Zero-lemma: min_load < max_cap (since min_load_frac < 1). -/
lemma min_load_lt_max_cap (chp : CHPUnit) : chp.min_load < chp.max_cap := by
  dsimp [CHPUnit.min_load]
  nlinarith [chp.h_min_load_lt_one, chp.h_max_pos]

/-- **Proposition 3** (Constructive counterexample).

    Concrete scenario:
    - CHP: max = 100 MW, min load = 40 MW (40%)
    - HP: max = 100 MW
    - Demand = 30 MW (extreme low-demand, e.g., early winter mild day)

    The naive dispatcher allocates CHP = (100/200)·30 = 15 MW, which falls
    in the forbidden region (0, 40) — a physical infeasibility.

    The constraint-aware dispatcher keeps CHP off (0 MW) and covers demand
    entirely with HP (30 MW), respecting the min-load constraint.

    This demonstrates that a constraint-unaware (data-driven) dispatcher
    can produce physically infeasible solutions on out-of-distribution
    demand scenarios, while LP encoding prevents this via explicit constraints. -/
theorem prop3_data_driven_infeasibility :
    let chp : CHPUnit :=
      { max_cap := 100
        min_load_frac := 0.4
        h_max_pos := by norm_num
        h_min_load_pos := by norm_num
        h_min_load_lt_one := by norm_num }
    let sys : SimpleSystem :=
      { chp := chp
        hp_max := 100
        h_hp_max_pos := by norm_num }
    let demand : ℝ := 30
    let r_naive := naive_proportional_dispatcher sys demand
    let r_aware := constraint_aware_dispatcher sys demand
    let chp_naive := chp_output r_naive
    let hp_naive := hp_output r_naive
    let chp_aware := chp_output r_aware
    let hp_aware := hp_output r_aware
    in
    -- (a) Naive dispatcher violates CHP min-load
    (¬ chp.satisfies_min_load chp_naive) ∧
    -- (b) Constraint-aware dispatcher satisfies CHP min-load
    chp.satisfies_min_load chp_aware ∧
    -- (c) Constraint-aware dispatch meets demand exactly
    chp_aware + hp_aware = demand ∧
    -- (d) The forbidden region (0, min_load) is nonempty: there exist
    --     outputs that the naive dispatcher can produce but CHP cannot
    (∃ (x : ℝ), 0 < x ∧ x < chp.min_load ∧ x = chp_naive) := by
  intro chp sys demand r_naive r_aware chp_naive hp_naive chp_aware hp_aware
  have h_chp_naive_val : chp_naive = (100 : ℝ) / ((100 : ℝ) + (100 : ℝ)) * (30 : ℝ) := rfl
  have h_chp_aware_val : chp_aware = (0 : ℝ) := rfl
  have h_min_load_val : chp.min_load = (0.4 : ℝ) * (100 : ℝ) := rfl
  have h_all : chp_naive = (15 : ℝ) ∧ chp_aware = (0 : ℝ) ∧ hp_aware = (30 : ℝ)
      ∧ chp.min_load = (40 : ℝ) := by
    subst h_chp_naive_val h_chp_aware_val h_min_load_val
    dsimp [hp_output]
    norm_num
  rcases h_all with ⟨hcn, hca, hha, hml⟩
  have h_forbidden : 0 < chp_naive ∧ chp_naive < chp.min_load := by
    rw [hcn, hml]; norm_num
  refine ⟨?_, ?_, ?_, ?_⟩
  · -- (a) naive violates min-load: chp_naive = 15 ∉ {0} ∪ [40, ∞)
    rw [CHPUnit.satisfies_min_load, hcn, hml]
    norm_num
  · -- (b) constraint-aware satisfies: chp_aware = 0 is allowed
    rw [CHPUnit.satisfies_min_load, hca]
    left; rfl
  · -- (c) constraint-aware sums to demand
    rw [hca, hha]; norm_num
  · -- (d) forbidden region witness
    rw [hcn]
    refine ⟨15, by norm_num, ?_, rfl⟩
    rw [hml]; norm_num

/-- **Generalization**: For any system with `min_load > 0`, there exists a demand
    value `D` such that the naive proportional dispatcher violates min-load.
    The threshold is `D < min_load / chp_frac` where `chp_frac = chp_max / (chp_max + hp_max)`.

    Specifically, for any demand satisfying `0 < D < min_load * (chp_max + hp_max) / chp_max`,
    the naive dispatcher allocates `chp_frac * D < min_load`, falling in the forbidden region. -/
theorem data_driven_infeasibility_general (sys : SimpleSystem) :
    ∃ (D : ℝ), 0 < D ∧ D < sys.chp.min_load * (sys.chp.max_cap + sys.hp_max) / sys.chp.max_cap ∧
    let chp_out := chp_output (naive_proportional_dispatcher sys D) in
    chp_out > 0 ∧ chp_out < sys.chp.min_load := by
  -- Choose D at the midpoint of (0, threshold)
  set threshold : ℝ := sys.chp.min_load * (sys.chp.max_cap + sys.hp_max) / sys.chp.max_cap
    with h_thresh
  have h_thresh_pos : 0 < threshold := by
    dsimp [threshold]
    refine div_pos (mul_pos (by
      dsimp [CHPUnit.min_load]
      nlinarith [sys.chp.h_min_load_pos, sys.chp.h_max_pos, sys.chp.h_hp_max_pos])
      (by linarith)) sys.chp.h_max_pos
  set D : ℝ := threshold / 2 with hD
  have hD_pos : 0 < D := by linarith
  have hD_lt_thresh : D < threshold := by
    linarith
  have h_chp_out : chp_output (naive_proportional_dispatcher sys D) =
      sys.chp.max_cap / (sys.chp.max_cap + sys.hp_max) * D := rfl
  have h_chp_pos : 0 < chp_output (naive_proportional_dispatcher sys D) := by
    rw [h_chp_out]
    refine mul_pos (div_pos sys.chp.h_max_pos (by linarith)) hD_pos
  have h_chp_lt_min : chp_output (naive_proportional_dispatcher sys D) < sys.chp.min_load := by
    rw [h_chp_out]
    calc
      sys.chp.max_cap / (sys.chp.max_cap + sys.hp_max) * D
          < sys.chp.max_cap / (sys.chp.max_cap + sys.hp_max) * threshold := by
        apply mul_lt_mul_of_pos_left hD_lt_thresh
        refine div_pos sys.chp.h_max_pos (by linarith)
      _ = sys.chp.max_cap / (sys.chp.max_cap + sys.hp_max) *
          (sys.chp.min_load * (sys.chp.max_cap + sys.hp_max) / sys.chp.max_cap) := by rfl
      _ = sys.chp.min_load := by
        field_simp [ne_of_gt sys.chp.h_max_pos]
        ring
  exact ⟨D, hD_pos, hD_lt_thresh, h_chp_pos, h_chp_lt_min⟩

end Proposition3
