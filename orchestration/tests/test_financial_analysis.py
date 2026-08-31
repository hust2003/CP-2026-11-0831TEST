"""S10 T3 深度财务分析——core 流程函数 + /analysis/financials 路由契约。

LP 求解在 pipeline 层 mock（与 test_sensitivity_api.py 同款）——测试断言
口径选择（incremental/full）、指标数值（手算）、camelCase 序列化与错误
传播。
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from orchestration.api.main import app
from orchestration.core import planning as planning_module

CLIENT = TestClient(app)

# ---------------------------------------------------------------------------
# _legacy_baseline_id
# ---------------------------------------------------------------------------


class _FakePaths:
    def __init__(self, existing: set[str]) -> None:
        self._existing = existing

    def __call__(self, scenario_id: str) -> Any:
        existing = self._existing

        class _P:
            def exists(self) -> bool:
                return scenario_id in existing

        return _P()


def test_legacy_baseline_id_resolves_sibling():
    with patch.object(planning_module, "scenario_path", _FakePaths({"xian-legacy-001"})):
        assert planning_module._legacy_baseline_id("xian-001") == "xian-legacy-001"


def test_legacy_baseline_id_none_when_missing():
    with patch.object(planning_module, "scenario_path", _FakePaths(set())):
        assert planning_module._legacy_baseline_id("wuhan-001") is None


# ---------------------------------------------------------------------------
# _full_financials_dict
# ---------------------------------------------------------------------------


def test_full_financials_dict_hand_computed():
    class Econ:
        discount_rate = 0.05

    cfg = type("Cfg", (), {"economic": Econ()})()
    out = planning_module._full_financials_dict(100.0, 5.0, cfg)
    assert out is not None
    assert out["caliber"] == "full"
    # NPV = -100 - 5 × PVIFA(5%,30) = -100 - 76.86 = -176.86
    assert out["npv_cny"] == pytest.approx(-100.0 - 5.0 * 15.372451, rel=1e-4)
    assert out["payback_years"] is None
    assert out["irr"] is None


def test_full_financials_dict_none_on_missing_fields():
    class Econ:
        discount_rate = 0.05

    cfg = type("Cfg", (), {"economic": Econ()})()
    assert planning_module._full_financials_dict(None, 5.0, cfg) is None
    assert planning_module._full_financials_dict(100.0, None, cfg) is None


# ---------------------------------------------------------------------------
# run_financial_analysis_pipeline
# ---------------------------------------------------------------------------


def _pipeline_result(capex: float | None, opex: float | None) -> dict[str, Any]:
    return {
        "scenario_id": "x",
        "status": "optimal",
        "objective": 1.0,
        "capex_cny": capex,
        "opex_annual_cny": opex,
        "financials": None,
        "pipe_capex_cny": None,
        "pump_cost_cny": None,
    }


def test_pipeline_incremental_caliber_hand_computed():
    """改造增量：-50 投入 + 年省 10 × 30 年 → IRR ∈ (0.19, 0.20)、静态 5 年。"""
    retrofit = _pipeline_result(50.0, 20.0)
    baseline = _pipeline_result(0.0, 30.0)

    with (
        patch.object(planning_module, "run_full_optimize_pipeline",
                     side_effect=[retrofit, baseline]),
        patch.object(planning_module, "_legacy_baseline_id",
                     return_value="xian-legacy-001"),
    ):
        out = planning_module.run_financial_analysis_pipeline(
            "xian-001", discount_rate=0.05,
        )
    assert out["caliber"] == "incremental"
    assert out["baseline_scenario_id"] == "xian-legacy-001"
    f = out["financials"]
    assert f is not None
    assert f["total_investment_cny"] == pytest.approx(50.0)
    assert f["annual_net_cny"] == pytest.approx(10.0)
    assert f["payback_years"] == pytest.approx(5.0)
    assert f["npv_cny"] == pytest.approx(-50.0 + 10.0 * 15.372451, rel=1e-4)
    assert 0.19 < f["irr"] < 0.20


def test_pipeline_full_caliber_when_no_baseline():
    """新建场景（无兄弟 legacy）→ 全量 NPV 口径。"""
    finance = _pipeline_result(100.0, 5.0)

    with (
        patch.object(planning_module, "run_full_optimize_pipeline",
                     return_value=finance),
        patch.object(planning_module, "_legacy_baseline_id", return_value=None),
    ):
        out = planning_module.run_financial_analysis_pipeline(
            "wuhan-001", discount_rate=0.05,
        )
    assert out["caliber"] == "full"
    assert out["baseline_scenario_id"] is None
    assert out["baseline_finance"] is None
    assert out["financials"] is not None
    assert out["financials"]["caliber"] == "full"


def test_pipeline_infeasible_short_circuits():
    """投资 LP 无解 → 短路挂诊断，不跑基线。"""
    bad = {"status": "infeasible", "objective": None, "diagnosis": {"suggestion": "x"}}
    calls: list[str] = []

    def _fake(scenario_id: str, *_: Any, **__: Any) -> dict[str, Any]:
        calls.append(scenario_id)
        return dict(bad)

    with patch.object(planning_module, "run_full_optimize_pipeline", side_effect=_fake):
        out = planning_module.run_financial_analysis_pipeline("xian-001")
    assert out["caliber"] == "error"
    assert out["diagnosis"] == {"suggestion": "x"}
    assert calls == ["xian-001"]  # 基线未求解


def test_pipeline_finance_missing_returns_unavailable():
    with patch.object(planning_module, "run_full_optimize_pipeline",
                      return_value=_pipeline_result(None, None)):
        out = planning_module.run_financial_analysis_pipeline("xian-001")
    assert out["caliber"] == "unavailable"
    assert out["financials"] is None


def test_pipeline_incremental_degraded_note():
    """增量口径退化信号：改造 CAPEX ≤ 基线（CF0 ≥ 0，全正流）→ 挂 note 警示。

    S10 审查：xian-legacy-001 是 1 区聚合、无既有源的基线——do-nothing
    在 LP 中被迫从零建源，改造 CAPEX 反而更低 → 增量口径退化为"改造占优"
    （回收期 0.0、IRR 无定义），数字不可作为回收期证据——必须显式挂 note。
    """
    retrofit = _pipeline_result(50.0, 20.0)
    baseline = _pipeline_result(60.0, 30.0)  # 基线 CAPEX 更高 → CF0 = +10

    with (
        patch.object(planning_module, "run_full_optimize_pipeline",
                     side_effect=[retrofit, baseline]),
        patch.object(planning_module, "_legacy_baseline_id",
                     return_value="xian-legacy-001"),
    ):
        out = planning_module.run_financial_analysis_pipeline(
            "xian-001", discount_rate=0.05,
        )
    assert out["caliber"] == "incremental"
    assert out["financials"] is not None
    assert out["financials"]["payback_years"] == 0.0  # 全正流 → 首期即回收
    assert out["note"] is not None
    assert "增量口径退化" in out["note"]


def test_pipeline_baseline_unavailable_falls_back_with_note():
    """基线存在但 LP 无解 → 不得静默降级全量口径：挂 note 告知调用方。"""
    finance = _pipeline_result(100.0, 5.0)
    bad_base = {
        "status": "infeasible",
        "objective": None,
        "capex_cny": None,
        "opex_annual_cny": None,
        "diagnosis": {"suggestion": "x"},
    }

    with (
        patch.object(planning_module, "run_full_optimize_pipeline",
                     side_effect=[finance, bad_base]),
        patch.object(planning_module, "_legacy_baseline_id",
                     return_value="xian-legacy-001"),
    ):
        out = planning_module.run_financial_analysis_pipeline(
            "xian-001", discount_rate=0.05,
        )
    assert out["caliber"] == "full"
    assert out["baseline_finance"] is None
    assert out["note"] is not None
    assert "降级" in out["note"]


# ---------------------------------------------------------------------------
# POST /analysis/financials 路由
# ---------------------------------------------------------------------------


def test_route_financials_contract():
    """路由契约：camelCase 序列化 + 指标字段直通。"""
    fake = {
        "scenario_id": "xian-001",
        "baseline_scenario_id": "xian-legacy-001",
        "caliber": "incremental",
        "discount_rate": 0.05,
        "horizon_years": 30,
        "finance": {"capex_cny": 50.0, "opex_annual_cny": 20.0},
        "baseline_finance": {"capex_cny": 0.0, "opex_annual_cny": 30.0},
        "financials": {
            "caliber": "incremental",
            "total_investment_cny": 50.0,
            "annual_net_cny": 10.0,
            "npv_cny": 103.7245,
            "irr": 0.199139,
            "payback_years": 5.0,
            "discounted_payback_years": 5.8986,
            "horizon_years": 30,
        },
        "diagnosis": None,
        "note": None,
    }

    with patch(
        "orchestration.api.routes.analysis.run_financial_analysis_pipeline",
        return_value=fake,
    ):
        resp = CLIENT.post("/analysis/financials", json={"scenarioId": "xian-001"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["caliber"] == "incremental"
    assert body["baselineScenarioId"] == "xian-legacy-001"
    assert body["financials"]["totalInvestmentCny"] == 50.0
    assert body["financials"]["discountedPaybackYears"] == pytest.approx(5.8986)
    assert body["finance"]["capex_cny"] == 50.0  # 内嵌 dict 键 snake_case 直通
    # 显式基线 + 折现率覆盖传递
    with patch(
        "orchestration.api.routes.analysis.run_financial_analysis_pipeline",
        return_value=fake,
    ) as mocked:
        CLIENT.post(
            "/analysis/financials",
            json={
                "scenarioId": "xian-001",
                "baselineScenarioId": "xian-legacy-002",
                "discountRate": 0.06,
            },
        )
    kwargs = mocked.call_args.kwargs
    assert kwargs["baseline_scenario_id"] == "xian-legacy-002"
    assert kwargs["discount_rate"] == 0.06


def test_route_financials_diagnosis_422():
    fake = {
        "scenario_id": "xian-001",
        "baseline_scenario_id": None,
        "caliber": "error",
        "discount_rate": None,
        "horizon_years": 30,
        "finance": None,
        "baseline_finance": None,
        "financials": None,
        "diagnosis": {"suggestion": "冲突提示"},
        "note": None,
    }
    with patch(
        "orchestration.api.routes.analysis.run_financial_analysis_pipeline",
        return_value=fake,
    ):
        resp = CLIENT.post("/analysis/financials", json={"scenarioId": "xian-001"})
    assert resp.status_code == 422
    assert resp.json()["detail"] == "冲突提示"
