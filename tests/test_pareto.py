"""epsilon-约束 Pareto 前沿的测试。"""

import pyomo.environ as pyo

from thermanexus.optimization.solver import SolveResult


def test_filter_pareto_set_removes_dominated():
    """Dominated solutions are removed by filter_pareto_set."""
    from thermanexus.optimization.pareto import filter_pareto_set

    # Create results where objective=emission, and we store cost in dual
    r1 = SolveResult(status="optimal", objective=100, dual_values={"_cost": 1000})
    r2 = SolveResult(status="optimal", objective=80, dual_values={"_cost": 900})
    r3 = SolveResult(status="optimal", objective=90, dual_values={"_cost": 1100})  # dominated by r2
    r4 = SolveResult(status="optimal", objective=50, dual_values={"_cost": 1200})

    results = [r1, r2, r3, r4]
    pareto = filter_pareto_set(results)

    # r3 is dominated: higher cost AND higher emission than r2
    objectives = [p.objective for p in pareto]
    assert r3.objective not in objectives


def test_filter_pareto_set_infeasible_filtered():
    """Infeasible results are excluded."""
    from thermanexus.optimization.pareto import filter_pareto_set

    r1 = SolveResult(status="infeasible", objective=None)
    r2 = SolveResult(status="optimal", objective=100, dual_values={"_cost": 1000})

    pareto = filter_pareto_set([r1, r2])
    assert len(pareto) == 1
    assert pareto[0].objective == 100


def test_filter_pareto_set_empty():
    """Empty list returns empty list."""
    from thermanexus.optimization.pareto import filter_pareto_set
    assert filter_pareto_set([]) == []


def test_enrich_result_exergy_efficiency():
    """_enrich_result computes _exergy_efficiency when x_out exists."""
    from thermanexus.optimization.pareto import _enrich_result

    # Build a minimal ConcreteModel with x_out, source_t_max, T_ambient
    m = pyo.ConcreteModel()
    m.T = pyo.Set(initialize=[0, 1])
    m.I = pyo.Set(initialize=["coal", "hp"])
    m.Z = pyo.Set(initialize=["z1"])
    m.source_t_max = pyo.Param(
        m.I, initialize={"coal": 120.0, "hp": 55.0},
    )
    m.T_ambient = pyo.Param(
        m.T, initialize={0: -5.0, 1: 5.0},
    )
    m.x_out = pyo.Var(m.T, m.I, m.Z, initialize=10.0)
    # No cluster_weights → _operating_scale returns None → scale = 1.0

    base = SolveResult(status="optimal", objective=1000.0)

    enriched = _enrich_result(m, base, None, None)

    assert "_exergy_efficiency" in enriched.dual_values
    eta = enriched.dual_values["_exergy_efficiency"]
    # coal (120°C) has higher Carnot than hp (55°C) → η_ex between them
    assert 0.0 < eta < 1.0
    # coal carnot ≈ 1 - 283/(273+120) ≈ 0.28; hp carnot ≈ 1 - 283/(273+55) ≈ 0.10
    # weighted average with T_amb varying -5 to 5 → ~0.15-0.25
    assert 0.10 < eta < 0.35
