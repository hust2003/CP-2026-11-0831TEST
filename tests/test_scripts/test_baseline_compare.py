"""P1-3 baseline_compare——LP vs 经济调度基准差% 纯函数测试。"""
from __future__ import annotations

from orchestration.experiments.baseline_compare import compute_gap_pcts


def test_gap_pcts_positive_means_lp_better() -> None:
    """正值 = LP 更优（分母 = 基准，benchmarks.compute_gap 同式）。"""
    gaps = compute_gap_pcts(
        lp_cost=90.0, lp_emission=8.0,
        baseline={"total_cost": 100.0, "total_emission": 10.0, "violation_count": 3},
    )
    assert gaps == {
        "cost_gap_pct": 10.0,
        "emission_gap_pct": 20.0,
        "baseline_violations": 3,
    }


def test_gap_pcts_zero_denominator_safe() -> None:
    """基准成本/排放为 0（退化）→ 0.0，不除零。"""
    gaps = compute_gap_pcts(
        lp_cost=1.0, lp_emission=1.0,
        baseline={"total_cost": 0.0, "total_emission": 0.0, "violation_count": 0},
    )
    assert gaps["cost_gap_pct"] == 0.0
    assert gaps["emission_gap_pct"] == 0.0
    assert gaps["baseline_violations"] == 0


def test_gap_pcts_lp_worse_is_negative() -> None:
    """LP 劣于基准 → 负值（不变量：差% 有符号）。"""
    gaps = compute_gap_pcts(
        lp_cost=120.0, lp_emission=12.0,
        baseline={"total_cost": 100.0, "total_emission": 10.0, "violation_count": 0},
    )
    assert gaps["cost_gap_pct"] == -20.0
    assert gaps["emission_gap_pct"] == -20.0
