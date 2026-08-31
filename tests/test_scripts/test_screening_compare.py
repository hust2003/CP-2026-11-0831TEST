"""S9-screening——变体汇总 / 基准对比 / 零碳化溢价纯函数测试。"""
from __future__ import annotations

from orchestration.experiments.screening_compare import (
    baseline_comparison,
    point_to_dict,
    summarize_variant,
    validate_grid_dimensions,
    zero_carbon_analysis,
)


def _pt(cost: float, emission: float, variant: str) -> dict:
    return {
        "variant": variant,
        "status": "optimal",
        "cost_cny": cost,
        "emission_tco2": emission,
        "capacities": {},
        "storage_capacities": {},
        "renewable_share": 0.5,
        "lcoh_cny_per_mwh": 300.0,
    }


def test_summarize_variant_optimal() -> None:
    """optimal 变体：n_frontier / min_cost / min_emission 汇总。"""
    class _R:
        status = "optimal"
        objective = 1.0
        dual_values = {"_cost": 2e8, "_emission": 5000.0}

    raw = [_R()]
    summary = summarize_variant("coal_chp=off", raw, raw)
    assert summary["status"] == "optimal"
    assert summary["n_frontier"] == 1
    assert summary["min_cost_cny"] == 2e8
    assert summary["min_emission_tco2"] == 5000.0
    assert summary["points"][0]["variant"] == "coal_chp=off"


def test_summarize_variant_infeasible() -> None:
    """infeasible 变体：状态透传、frontier 空、min 为 None。"""
    class _R:
        status = "infeasible"
        dual_values = None

    summary = summarize_variant("coal_chp=off", [_R()], [])
    assert summary["status"] == "infeasible"
    assert summary["n_frontier"] == 0
    assert summary["min_cost_cny"] is None


def test_summarize_variant_error() -> None:
    """error 变体（existing_first 关闭既有技术）：message 记录、不产出点。"""
    summary = summarize_variant(
        "gas_boiler=off", [], [],
        error="existing_first: existing 24.7 MW of gas_boiler/0 超过上限 0.0 MW",
    )
    assert summary["status"] == "error"
    assert summary["n_frontier"] == 0
    assert "existing 24.7 MW" in summary["error"]
    assert summary["points"] == []


def test_baseline_comparison_improvement() -> None:
    """全局前沿更优 → 改善为负百分比（成本/减排）。"""
    baseline = [_pt(100.0, 60.0, "all_on"), _pt(150.0, 30.0, "all_on")]
    global_pts = [
        _pt(80.0, 40.0, "A"), _pt(120.0, 10.0, "B"), _pt(90.0, 20.0, "A"),
    ]
    cmp = baseline_comparison(baseline, global_pts)
    assert cmp["baseline_cost_cny"] == 100.0
    assert cmp["baseline_emission_tco2"] == 30.0  # 基准自身前沿的最低排放
    assert cmp["min_cost_cny"] == 80.0
    assert cmp["min_cost_variant"] == "A"
    assert cmp["cost_improvement_pct"] == -20.0
    assert cmp["min_emission_tco2"] == 10.0
    assert cmp["min_emission_variant"] == "B"
    assert cmp["emission_reduction_pct"] == (10.0 - 30.0) / 30.0 * 100.0


def test_baseline_comparison_missing_baseline() -> None:
    """基准档无 optimal 点 → error 键（防御，不抛异常）。"""
    cmp = baseline_comparison([], [_pt(1.0, 1.0, "A")])
    assert "error" in cmp


def test_zero_carbon_analysis_premium() -> None:
    """存在近零排放端点（≤ 前沿最高排放 1%）→ 溢价 = (成本−最低)/最低。"""
    pts = [
        _pt(100.0, 50.0, "A"),
        _pt(150.0, 0.1, "B"),  # ≤ 1% × 50 = 0.5 → 零碳化端点
        _pt(140.0, 1.0, "C"),  # > 0.5 → 不算零碳化
    ]
    zc = zero_carbon_analysis(pts)
    assert zc is not None
    assert zc["variant"] == "B"
    assert zc["emission_tco2"] == 0.1
    assert zc["premium_pct_vs_min_cost"] == 50.0


def test_zero_carbon_analysis_anchors_to_max_emission() -> None:
    """阈值锚定前沿最高排放——基准本身近零碳时不漏判近零端点。"""
    pts = [
        _pt(258.4, 23075.8, "cost_opt"),
        _pt(409.0, 14.0, "near_zero"),  # ≤ 1% × 23075.8 = 230.8 → 零碳化
    ]
    zc = zero_carbon_analysis(pts)
    assert zc is not None
    assert zc["variant"] == "near_zero"
    assert zc["premium_pct_vs_min_cost"] == (409.0 - 258.4) / 258.4 * 100.0


def test_zero_carbon_analysis_none_when_unreachable() -> None:
    """无近零排放端点 → None（'若适用'语义）。"""
    pts = [_pt(100.0, 50.0, "A"), _pt(110.0, 40.0, "B")]
    assert zero_carbon_analysis(pts) is None
    assert zero_carbon_analysis([]) is None


def test_validate_grid_dimensions_rejects_unknown() -> None:
    """未知技术维度 → ValueError（防 technology_screening 静默 no-op）。"""

    class _Techs:
        sources = {"coal_chp": object()}

    class _Config:
        technologies = _Techs()

    validate_grid_dimensions(_Config(), {"coal_chp": ["on", "off"]})  # 不抛
    try:
        validate_grid_dimensions(_Config(), {"nuclear": ["on", "off"]})
    except ValueError as exc:
        assert "nuclear" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected ValueError for unknown dim")


def test_point_to_dict_solve_result() -> None:
    """SolveResult → 报告点 dict（含 variant 标签 + status）。"""

    class _R:
        status = "optimal"
        objective = 1.0
        dual_values = {
            "_cost": 2e8, "_emission": 5000.0,
            "_capacities": {"coal_chp": {"0": 10.0}},
            "_storage_capacities": {},
            "_renewable_share": 0.6, "_lcoh": 320.0,
        }

    d = point_to_dict(_R(), "coal_chp=off")
    assert d == {
        "variant": "coal_chp=off", "status": "optimal",
        "cost_cny": 2e8, "emission_tco2": 5000.0,
        "capacities": {"coal_chp": {"0": 10.0}},
        "storage_capacities": {}, "renewable_share": 0.6,
        "lcoh_cny_per_mwh": 320.0,
    }
