"""thermanexus/optimization/warmstart.py 单元测试。"""

import numpy as np
import pyomo.environ as pyo
import pytest

from thermanexus.optimization.warmstart import (
    DemandPCA,
    apply_basis_warmstart,
    encode_optimal_basis,
    sample_demand_perturbation,
    solve_with_warmstart,
)


@pytest.fixture
def tiny_lp():
    """Build a tiny LP for testing basis encoding and warm-start."""
    m = pyo.ConcreteModel("warmstart_test")
    m.T = pyo.Set(initialize=[0, 1, 2])
    m.I = pyo.Set(initialize=["s1", "s2"])
    m.Z = pyo.Set(initialize=["z1"])

    m.demand = pyo.Param(m.T, m.Z, initialize={(t, "z1"): 50.0 + t * 10 for t in range(3)})
    m.fuel_cost = pyo.Param(m.I, initialize={"s1": 100.0, "s2": 200.0})
    m.cap = pyo.Param(m.I, m.Z, initialize={("s1", "z1"): 80.0, ("s2", "z1"): 60.0})

    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals, bounds=(0, 100))

    # NOTE: Do NOT pre-define an Objective here — solve() adds model.objective
    # via build_cost_objective().  A second Objective would cause HiGHS to
    # report "Multiple active objectives found".

    def _bal(m, t, z):
        return sum(m.x_out[t, i, z] for i in m.I) >= m.demand[t, z]
    m.bal = pyo.Constraint(m.T, m.Z, rule=_bal)

    def _cap(m, t, i, z):
        return m.x_out[t, i, z] <= m.cap[i, z]
    m.cap_c = pyo.Constraint(m.T, m.I, m.Z, rule=_cap)

    m._config = None
    return m


def test_encode_optimal_basis_basic(tiny_lp):
    """Basis encoding produces a non-empty status dict."""
    from thermanexus.optimization.solver import solve
    result = solve(tiny_lp, objective="cost")
    assert result.status == "optimal"

    basis = encode_optimal_basis(tiny_lp)
    assert len(basis.var_status) > 0
    # All statuses are 0, 1, or 2.
    assert all(s in (0, 1, 2) for s in basis.var_status.values())


def test_apply_basis_warmstart_sets_values(tiny_lp):
    """apply_basis_warmstart sets variable values without error."""
    from thermanexus.optimization.solver import solve
    solve(tiny_lp, objective="cost")
    basis = encode_optimal_basis(tiny_lp)

    # Build a fresh model with same structure.
    m2 = pyo.ConcreteModel("warmstart_apply")
    m2.T = pyo.Set(initialize=[0, 1, 2])
    m2.I = pyo.Set(initialize=["s1", "s2"])
    m2.Z = pyo.Set(initialize=["z1"])
    m2.x_out = pyo.Var(m2.T, m2.I, m2.Z, domain=pyo.NonNegativeReals, bounds=(0, 100))

    apply_basis_warmstart(m2, basis)
    # All variables should have a value set.
    for t in m2.T:
        for i in m2.I:
            for z in m2.Z:
                assert m2.x_out[t, i, z].value is not None


def test_solve_with_warmstart_cold_fallback(tiny_lp):
    """When basis=None, solve_with_warmstart falls back to cold start."""
    result = solve_with_warmstart(tiny_lp, basis=None)
    assert result.status == "optimal"
    assert result.objective is not None
    assert result.objective > 0
    assert result.used_warmstart is False


def test_solve_with_warmstart_with_basis(tiny_lp):
    """Warm-started solve produces the same objective as cold start."""
    from thermanexus.optimization.solver import solve

    # Cold-start baseline.
    cold_result = solve(tiny_lp, objective="cost")
    cold_obj = cold_result.objective

    # Encode basis from a solved model.
    basis = encode_optimal_basis(tiny_lp)

    # Build fresh model and warm-start.
    m2 = pyo.ConcreteModel("warmstart_solve")
    m2.T = pyo.Set(initialize=[0, 1, 2])
    m2.I = pyo.Set(initialize=["s1", "s2"])
    m2.Z = pyo.Set(initialize=["z1"])
    m2.demand = pyo.Param(m2.T, m2.Z, initialize={(t, "z1"): 50.0 + t * 10 for t in range(3)})
    m2.fuel_cost = pyo.Param(m2.I, initialize={"s1": 100.0, "s2": 200.0})
    m2.cap = pyo.Param(m2.I, m2.Z, initialize={("s1", "z1"): 80.0, ("s2", "z1"): 60.0})
    m2.x_out = pyo.Var(m2.T, m2.I, m2.Z, domain=pyo.NonNegativeReals, bounds=(0, 100))

    # NOTE: Do NOT pre-define an Objective — solve_with_warmstart adds it.

    def _bal(m, t, z):
        return sum(m.x_out[t, i, z] for i in m.I) >= m.demand[t, z]
    m2.bal = pyo.Constraint(m2.T, m2.Z, rule=_bal)

    def _cap(m, t, i, z):
        return m.x_out[t, i, z] <= m.cap[i, z]
    m2.cap_c = pyo.Constraint(m2.T, m2.I, m2.Z, rule=_cap)
    m2._config = None

    warm_result = solve_with_warmstart(m2, basis=basis)
    assert warm_result.status == "optimal"
    assert warm_result.used_warmstart is True
    # Same objective (within tolerance).
    assert warm_result.objective == pytest.approx(cold_obj, rel=1e-3)


def test_demand_pca_fit_transform():
    """DemandPCA.fit_transform produces correct output shape."""
    rng = np.random.default_rng(42)
    X = rng.standard_normal((50, 200))
    pca = DemandPCA(n_components=10)
    Z = pca.fit_transform(X)
    assert Z.shape == (50, 10)


def test_demand_pca_inverse_consistency():
    """PCA transform of a zero vector is near-zero (centered)."""
    rng = np.random.default_rng(42)
    X = rng.standard_normal((30, 100))
    pca = DemandPCA(n_components=5)
    pca.fit(X)
    # Transform the mean → should be near zero.
    z = pca.transform(pca._mean)
    assert np.allclose(z, 0.0, atol=1e-10)


def test_demand_pca_save_load(tmp_path):
    """DemandPCA round-trips through save/load."""
    rng = np.random.default_rng(42)
    X = rng.standard_normal((20, 50))
    pca = DemandPCA(n_components=5)
    pca.fit(X)

    path = tmp_path / "pca.npz"
    pca.save(path)

    pca2 = DemandPCA.load(path)
    z1 = pca.transform(X)
    z2 = pca2.transform(X)
    assert np.allclose(z1, z2)


def test_sample_demand_perturbation():
    """Perturbation produces non-negative values with correct shape."""
    rng = np.random.default_rng(42)
    base = np.ones(24) * 100.0
    perturbed = sample_demand_perturbation(base, rng, scale=0.15)
    assert perturbed.shape == base.shape
    assert (perturbed >= 0).all()
    # Mean should be close to base (unbiased).
    assert np.mean(perturbed) == pytest.approx(100.0, rel=0.1)


def test_warmstart_result_dataclass():
    """WarmStartResult fields are accessible."""
    from thermanexus.optimization.warmstart import WarmStartResult
    r = WarmStartResult(
        status="optimal",
        objective=1234.5,
        solver_time_s=0.5,
        used_warmstart=True,
        iterations_used=42,
    )
    assert r.status == "optimal"
    assert r.objective == 1234.5
    assert r.used_warmstart is True
    assert r.iterations_used == 42
