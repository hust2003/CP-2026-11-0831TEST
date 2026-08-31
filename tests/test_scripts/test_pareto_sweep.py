"""P0-3 pareto_sweep——S2 契约映射与膝点提取纯函数测试。"""
from __future__ import annotations

from orchestration.experiments.pareto_sweep import extract_knee, to_pareto_front_contract


def test_to_pareto_front_contract_analysis_keys() -> None:
    """run_epsilon_constraint 富化点（_cost/_emission 键）→ S2 契约。"""
    points = [
        {"_cost": 1.2e8, "_emission": 5000.0},
        {"_cost": 1.5e8, "_emission": 3000.0},
    ]
    assert to_pareto_front_contract(points) == [
        {"cost": 1.2e8, "emission": 5000.0, "status": "optimal"},
        {"cost": 1.5e8, "emission": 3000.0, "status": "optimal"},
    ]


def test_to_pareto_front_contract_api_keys() -> None:
    """run_pareto_pipeline 点（cost_cny/emission_tco2 键）同契约。"""
    points = [{"cost_cny": 1.2e8, "emission_tco2": 5000.0}]
    assert to_pareto_front_contract(points) == [
        {"cost": 1.2e8, "emission": 5000.0, "status": "optimal"},
    ]


def test_to_pareto_front_contract_skips_missing_coords() -> None:
    """缺任一坐标的点跳过（防御——filter_pareto_set 只留 optimal，理论不达）。"""
    assert to_pareto_front_contract([{"_cost": 1.0}]) == []
    assert to_pareto_front_contract([{"_emission": 1.0}]) == []


def test_extract_knee_needs_two_points() -> None:
    """点数 < 2 → None（无决策含义，不调 knee_point 退化路径）。"""
    assert extract_knee([{"cost": 1.0, "emission": 1.0}]) is None
    assert extract_knee([]) is None


def test_extract_knee_returns_point_with_angle() -> None:
    """≥2 点 → knee_point 结果（含 knee_angle_deg 增强键）。"""
    contract = [
        {"cost": 100.0, "emission": 90.0, "status": "optimal"},
        {"cost": 200.0, "emission": 40.0, "status": "optimal"},
        {"cost": 300.0, "emission": 10.0, "status": "optimal"},
    ]
    knee = extract_knee(contract)
    assert knee is not None
    assert "knee_angle_deg" in knee
    assert knee["cost"] in (100.0, 200.0, 300.0)
