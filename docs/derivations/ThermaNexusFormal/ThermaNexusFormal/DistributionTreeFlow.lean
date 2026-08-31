import ThermaNexusFormal.Common
import Mathlib

open Finset

/-!
# C4: Distribution Tree Flow Direction Determinism

Formalization of `docs/derivations/physics/C4-distribution-tree.md` §2.1 Theorem 1.

In a single-source radial distribution tree (secondary heating network),
flow on every edge is a priori fixed: parent → child. This eliminates
|E_z| binary direction variables compared to meshed networks.

## Mathematical statement

Given a rooted tree with parent function `parent : V → V`:
- `parent root = root` (convention)
- From any non-root node, iterating `parent` eventually reaches `root`

And given:
- `Q(u,v)` = heat flow on edge `(u,v)` where `u = parent(v)` (MW)
- Flow conservation at each non-root node `v`:
  `Q(parent(v), v) = Σ_{c ∈ children(v)} Q(v, c) + sink(v)`
- `sink(v) ≥ 0` for all `v`

Then `Q(parent(v), v) ≥ 0` for all `v ≠ root`.

Proof: by induction from leaves (max depth) to root (depth 0), using
the depth function `depth(v) = min {n | parentⁿ(v) = root}`.
-/

section DistributionTreeFlow

variable {V : Type} [Fintype V] [DecidableEq V]

/-- A rooted tree on a finite vertex set. Models the secondary heating network
    topology where the root is the heat exchange station (唯一热源). -/
structure RootedTree where
  /-- Root node: the thermal substation, sole heat entry point. -/
  root : V
  /-- Parent mapping: `parent v` is the unique predecessor on the path from `root` to `v`.
      `parent root = root` by convention. -/
  parent : V → V
  /-- The root is its own parent. -/
  h_root : parent root = root
  /-- From any non-root node, iterating `parent` eventually reaches `root`,
      and the path has strictly positive length. -/
  h_reaches_root : ∀ v, v ≠ root → ∃ n : ℕ, 0 < n ∧ Nat.iterate parent n v = root

namespace RootedTree

variable (T : RootedTree)

/-- The set of children of node `u`: nodes whose parent is `u`, excluding `u` itself. -/
def children (u : V) : Finset V :=
  (univ.filter λ v => T.parent v = u).erase u

/-- An edge in the distribution tree: `u = parent(v)` and `v ≠ root`.
    Direction is `u → v` (heat flows from parent to child). -/
def isEdge (u v : V) : Prop :=
  T.parent v = u ∧ v ≠ T.root

/-- The set of non-root nodes — these have a well-defined incoming edge. -/
def nonroot : Finset V :=
  univ.erase T.root

/-- `depth v` is the minimal number of `parent`-steps to reach `root`.
    `depth root = 0`. For `v ≠ root`, `depth v > 0`. -/
noncomputable def depth (v : V) : ℕ :=
  if hv : v = T.root then 0
  else Nat.find (T.h_reaches_root v hv)

@[simp]
lemma depth_root : T.depth T.root = 0 := by
  dsimp [depth]; rw [dif_pos rfl]

lemma depth_pos_of_ne_root {v : V} (hv : v ≠ T.root) : 0 < T.depth v := by
  dsimp [depth]
  rw [dif_pos hv]
  -- Nat.find returns the minimal n with n > 0 ∧ parentⁿ(v) = root
  exact Nat.find_pos (T.h_reaches_root v hv)

/-- Key lemma: following `parent` strictly decreases `depth`.
    For any non-root node `v`, `depth (parent v) < depth v`. -/
lemma depth_parent_lt {v : V} (hv : v ≠ T.root) : T.depth (T.parent v) < T.depth v := by
  dsimp [depth]
  rw [dif_pos hv]
  set n := Nat.find (T.h_reaches_root v hv) with hn_def
  have hn_spec := Nat.find_spec (T.h_reaches_root v hv)
  rcases hn_spec with ⟨hn_pos, hn_eq⟩
  -- hn_eq: Nat.iterate parent n v = root,  n > 0

  by_cases hparent_eq_root : T.parent v = T.root
  · -- parent v = root, so depth(parent v) = 0 < n = depth(v)
    have h_depth_parent : T.depth (T.parent v) = 0 := by
      rw [hparent_eq_root, depth_root]
    rw [h_depth_parent]
    exact hn_pos
  · -- parent v ≠ root, need depth(parent v) ≤ n-1 < n
    have h_depth_parent_le : T.depth (T.parent v) ≤ n - 1 := by
      dsimp [depth]
      rw [dif_pos hparent_eq_root]
      apply Nat.find_min' (T.h_reaches_root (T.parent v) hparent_eq_root)
      -- Show: parent v reaches root in n-1 steps
      -- Nat.iterate parent n v = Nat.iterate parent (n-1) (parent v)
      have h_iter : Nat.iterate T.parent (n - 1) (T.parent v) = T.root := by
        calc
          Nat.iterate T.parent (n - 1) (T.parent v) = Nat.iterate T.parent n v := by
            rw [← Nat.iterate_succ', Nat.sub_add_cancel (Nat.one_le_of_lt hn_pos)]
          _ = T.root := hn_eq
      refine ⟨by
        -- Need 0 < n-1. Since parent v ≠ root, n cannot be 1
        -- (if n=1, parent¹(v)=root means parent v=root, contradiction)
        by_contra! hzero
        have hn1 : n = 1 := by omega
        subst hn1
        simp [Nat.iterate_one] at hn_eq
        exact hparent_eq_root hn_eq
      , h_iter⟩
    have h_lt : n - 1 < n := by omega
    have h_depth_parent : T.depth (T.parent v) ≤ n - 1 := h_depth_parent_le
    omega

/-- For any child `c` of `v`, `depth(v) < depth(c)`.
    Children are strictly deeper than their parent. -/
lemma depth_lt_of_mem_children {v c : V} (hc : c ∈ T.children v) : T.depth v < T.depth c := by
  have hmem : c ∈ (univ.filter λ w => T.parent w = v).erase v := hc
  rcases Finset.mem_erase.mp hmem with ⟨hc_ne_v, hc_mem⟩
  have hparent : T.parent c = v := by
    simpa using Finset.mem_filter.mp hc_mem |>.2
  -- c ≠ v and parent c = v, so c is a proper descendant
  have hc_ne_root : c ≠ T.root := by
    intro hc_eq_root
    rw [hc_eq_root, T.h_root] at hparent
    exact hc_ne_v hparent.symm
  -- Now: depth(parent c) < depth c → depth v < depth c
  rw [← hparent]
  exact T.depth_parent_lt hc_ne_root

/-- The maximum depth among all nodes. Well-defined since V is finite and nonempty. -/
noncomputable def maxDepth : ℕ :=
  Finset.max' (Finset.image T.depth Finset.univ) (by
    have hne : Finset.Nonempty (Finset.image T.depth (Finset.univ : Finset V)) := by
      refine Finset.one_nonempty.image ?_
      exact λ a ha b hb => rfl
    exact Finset.max'_mem _ hne)

lemma depth_le_maxDepth (v : V) : T.depth v ≤ T.maxDepth := by
  apply Finset.le_max'
  apply Finset.mem_image.mpr
  exact ⟨v, Finset.mem_univ _, rfl⟩

/-- A node at maximum depth has no children (it is a leaf). -/
lemma maxDepth_implies_no_children {v : V} (hdepth : T.depth v = T.maxDepth) :
    T.children v = ∅ := by
  by_contra! hne
  have hne' : T.children v ≠ ∅ := hne
  rcases Finset.nonempty_iff_ne_empty.mpr hne' with ⟨c, hc⟩
  have hlt : T.depth v < T.depth c := T.depth_lt_of_mem_children hc
  have hle : T.depth c ≤ T.maxDepth := T.depth_le_maxDepth c
  rw [hdepth] at hlt
  linarith

end RootedTree

end DistributionTreeFlow

-- ============================================================
-- Theorem 1: Flow direction determinism
-- ============================================================

section Theorem1

variable {V : Type} [Fintype V] [DecidableEq V]
variable (T : RootedTree V)

/-- **Theorem 1 (Flow direction determinism)**.
    In a single-source distribution tree where the root is the unique heat source
    and all non-root nodes are pure heat sinks, the flow on every edge is
    nonnegative — i.e., heat flows from parent to child.

    The proof uses induction on `M - depth(v)`, where `M = maxDepth`.
    This goes from leaves (depth = M, distance-to-leaf = 0) upward to root. -/
theorem flow_direction_nonneg {Q : V → V → ℝ} {sink : V → ℝ}
    (h_sink_nonneg : ∀ v, 0 ≤ sink v)
    (h_conservation : ∀ (v : V), v ≠ T.root →
      Q (T.parent v) v = (∑ c in T.children v, Q v c) + sink v) :
    ∀ (u v : V), T.isEdge u v → 0 ≤ Q u v := by
  -- M = maximum node depth in the tree
  set M := T.maxDepth with hM
  have hM_max : ∀ v, T.depth v ≤ M := T.depth_le_maxDepth

  -- distToLeaf(v) = M - depth(v). Leaves have distToLeaf = 0.
  -- We prove by induction on k = distToLeaf.
  -- P(k): all nodes with distToLeaf ≤ k have nonnegative incoming edge flow.
  let distToLeaf (v : V) : ℕ := M - T.depth v
  have hdist_sub_add (v : V) : distToLeaf v + T.depth v = M :=
    Nat.add_sub_cancel' (hM_max v)

  -- Base case k = 0 (leaves)
  have h_base : ∀ (v : V), v ≠ T.root → distToLeaf v = 0 → 0 ≤ Q (T.parent v) v := by
    intro v hv hdist0
    have hdepthM : T.depth v = M := by
      have : distToLeaf v = M - T.depth v := rfl
      rw [hdist0] at this
      omega
    -- At max depth, v has no children
    have h_no_children : T.children v = ∅ := T.maxDepth_implies_no_children hdepthM
    -- Conservation: Q(parent v, v) = (sum over empty set) + sink v
    rw [h_conservation v hv, h_no_children]
    simp [h_sink_nonneg v]

  -- Inductive step: assume P holds for all nodes with distToLeaf ≤ k,
  -- prove P for nodes with distToLeaf = k+1.
  have h_step : ∀ (k : ℕ), (∀ (v : V), v ≠ T.root → distToLeaf v ≤ k → 0 ≤ Q (T.parent v) v) →
      (∀ (v : V), v ≠ T.root → distToLeaf v = k + 1 → 0 ≤ Q (T.parent v) v) := by
    intro k IH v hv hdist
    rw [h_conservation v hv]
    -- Goal: 0 ≤ (∑ c in T.children v, Q v c) + sink v
    -- h_sink_nonneg gives 0 ≤ sink v, so we need 0 ≤ sum
    have h_sink : 0 ≤ sink v := h_sink_nonneg v
    -- For each child c: Q v c = Q(parent c, c)
    -- Since depth c > depth v, distToLeaf c < distToLeaf v = k+1, so distToLeaf c ≤ k
    -- By IH, Q(parent c, c) ≥ 0
    have h_children_nonneg : 0 ≤ ∑ c in T.children v, Q v c := by
      refine Finset.sum_nonneg (λ c hc => ?_)
      -- c ∈ children v → parent c = v and c ≠ root
      have hmem : c ∈ (univ.filter λ w => T.parent w = v).erase v := hc
      rcases Finset.mem_erase.mp hmem with ⟨hc_ne_v, hc_mem⟩
      have hparent : T.parent c = v := by
        simpa using Finset.mem_filter.mp hc_mem |>.2
      have hc_ne_root : c ≠ T.root := by
        intro heq; rw [heq, T.h_root] at hparent; exact hc_ne_v hparent.symm
      -- Q(v, c) = Q(parent c, c)
      rw [hparent]
      -- distToLeaf c < distToLeaf v = k+1, so distToLeaf c ≤ k
      have hdepth_lt : T.depth v < T.depth c := T.depth_lt_of_mem_children hc
      have hdistToLeaf_c : distToLeaf c ≤ k := by
        dsimp [distToLeaf]
        have hdv : T.depth v = M - distToLeaf v := by
          omega
        -- Actually: distToLeaf v = k+1, so depth v = M - (k+1)
        -- depth c > depth v = M - (k+1), so distToLeaf c = M - depth c < k+1 → ≤ k
        omega
      exact IH c hc_ne_root hdistToLeaf_c
    nlinarith

  -- Combine base and step using Nat.le_induction
  have h_all : ∀ (v : V), v ≠ T.root → 0 ≤ Q (T.parent v) v := by
    intro v hv
    -- By Nat.le_induction on k = distToLeaf v
    have hk : distToLeaf v ≤ distToLeaf v := le_rfl
    refine Nat.le_induction h_base (λ m ih => h_step m ih) (distToLeaf v) hk v hv rfl

  -- Convert to isEdge formulation
  intro u v hedge
  rcases hedge with ⟨hparent, hv_ne_root⟩
  rw [← hparent]
  exact h_all v hv_ne_root

end Theorem1
