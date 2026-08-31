"""POST /optimize 端点的集成测试。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from orchestration.api.main import app

client = TestClient(app)


def test_optimize_requires_scenario_id():
    """POST /optimize with empty body returns 422."""
    response = client.post("/optimize", json={})
    assert response.status_code == 422


def test_optimize_missing_scenario_returns_error():
    """POST /optimize with nonexistent scenario returns 404."""
    response = client.post("/optimize", json={"scenario_id": "nonexistent"})
    assert response.status_code == 404


def test_optimize_result_pipe_cost_columns_serialize_camelcase():
    """P2-19：OptimizeResult 单列字段 pipeCapexCny/pumpCostCny（camelCase）。

    schemas 与 frontend/types/scenario.ts 手动同步——camelCase 别名序列化
    是前端消费的前提（alias_generator 惯例）。
    """
    from orchestration.api.schemas import OptimizeResult

    r = OptimizeResult(
        scenario_id="s1",
        status="optimal",
        solver_time_s=1.5,
        pipe_capex_cny=123456.78,
        pump_cost_cny=234567.89,
    )
    data = r.model_dump(by_alias=True)
    assert data["pipeCapexCny"] == pytest.approx(123456.78)
    assert data["pumpCostCny"] == pytest.approx(234567.89)
    # 无造价表场景 → None（默认）
    r2 = OptimizeResult(scenario_id="s2", status="optimal", solver_time_s=0.5)
    assert r2.model_dump(by_alias=True)["pipeCapexCny"] is None
    assert r2.model_dump(by_alias=True)["pumpCostCny"] is None


def test_optimize_infeasible_returns_422_with_suggestion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T12：投资 LP 无解 → 422 + 诊断建议（suggestion 进响应 detail）。

    管线各段 monkeypatch（LP 求解真实场景耗时 ~40-90s，单测不实跑）：
    slack_report 带 capacity_limit 违例 → hint source_capacity → 热源建议。
    """
    from types import SimpleNamespace

    from thermanexus.optimization.solver import SolveResult

    monkeypatch.setattr(
        "thermanexus.data.pipeline.run_scenario_pipeline",
        lambda *args, **kwargs: SimpleNamespace(
            config=None, model_input=None, peak_day_model_input=None
        ),
    )
    # Task 4：投资求解统一入口——mock 点从 build_investment_model+solve
    # 两段迁移到 solve_investment（run_full_optimize_pipeline 以
    # return_model=True 解包二元组）。
    monkeypatch.setattr(
        "thermanexus.optimization.investment.solve_investment",
        lambda *args, **kwargs: (
            SolveResult(
                status="infeasible",
                slack_report={"capacity_limit[src_a]": -5.0},
                termination_condition="infeasible",
            ),
            None,
        ),
    )
    monkeypatch.setattr(
        "orchestration.core.planning._build_result_dict",
        lambda sid, pr, im, sr: {"scenario_id": sid, "status": sr.status},
    )

    response = client.post("/optimize", json={"scenario_id": "s1"})
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "热源" in detail  # capacity_limit → source_capacity hint 的针对性建议


def test_optimize_infeasible_unknown_slacks_generic_suggestion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T12：无 slack 线索 → 422 + 通用降级建议（不崩溃）。"""
    from types import SimpleNamespace

    from thermanexus.optimization.solver import SolveResult

    monkeypatch.setattr(
        "thermanexus.data.pipeline.run_scenario_pipeline",
        lambda *args, **kwargs: SimpleNamespace(
            config=None, model_input=None, peak_day_model_input=None
        ),
    )
    monkeypatch.setattr(
        "thermanexus.optimization.investment.solve_investment",
        lambda *args, **kwargs: (SolveResult(status="infeasible"), None),
    )
    monkeypatch.setattr(
        "orchestration.core.planning._build_result_dict",
        lambda sid, pr, im, sr: {"scenario_id": sid, "status": sr.status},
    )

    response = client.post("/optimize", json={"scenario_id": "s1"})
    assert response.status_code == 422
    assert response.json()["detail"]  # 非空建议


def test_optimize_infeasible_shortcircuits_before_build_result_dict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T12 审查回归：诊断短路必须先于 _build_result_dict（真实无解路径）。

    现有 2 个测试 monkeypatch 掉 _build_result_dict，掩盖了真实路径问题——
    无解时求解器 load_solutions=False 不加载解，extract_dispatch 内部
    pyo.value(x_new[...]) 抛 ValueError。本测试**不 mock _build_result_dict**，
    仅让 extract_dispatch 按真实行为抛 ValueError：若短路顺序正确，路由
    返回 422 + 针对性建议；顺序错误则 extract_dispatch 抛错 → 500。
    """
    from types import SimpleNamespace

    from thermanexus.optimization.solver import SolveResult

    def _raise_uninitialized(*args: object, **kwargs: object) -> None:
        raise ValueError("No value for uninitialized VarData x_new[...]")

    monkeypatch.setattr(
        "thermanexus.data.pipeline.run_scenario_pipeline",
        lambda *args, **kwargs: SimpleNamespace(
            config=None, model_input=None, peak_day_model_input=None
        ),
    )
    monkeypatch.setattr(
        "thermanexus.optimization.investment.solve_investment",
        lambda *args, **kwargs: (
            SolveResult(
                status="infeasible",
                slack_report={"capacity_limit[src_a]": -5.0},
                termination_condition="infeasible",
            ),
            None,
        ),
    )
    monkeypatch.setattr(
        "thermanexus.optimization.solver.extract_dispatch",
        _raise_uninitialized,
    )

    response = client.post("/optimize", json={"scenario_id": "s1"})
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "热源" in detail  # capacity_limit → source_capacity hint


def test_infer_conflict_hints_budget_carbon() -> None:
    """T12 审查补测：budget / carbon slack 键 → 对应 hint。"""
    from orchestration.core.planning import _infer_conflict_hints

    hints = _infer_conflict_hints({"budget[inv]": -1.0, "carbon_cap[t0]": -0.5})
    assert hints == ["budget", "carbon_cap"]


def test_infer_conflict_hints_specific_key_wins() -> None:
    """T12 审查补测：子串歧义——更具体的键先匹配。

    substation_capacity_limit / legacy_capacity_limit 均包含 "capacity_limit"，
    map 必须按先长后短匹配，否则会被短键 capacity_limit 抢占归属。
    """
    from orchestration.core.planning import _infer_conflict_hints

    assert _infer_conflict_hints(
        {"substation_capacity_limit[z0]": -5.0}
    ) == ["source_capacity"]
    assert _infer_conflict_hints(
        {"legacy_capacity_limit[t0, z0]": -5.0}
    ) == ["pipe_flow"]
    assert _infer_conflict_hints(
        {"capacity_limit[src_a]": -5.0}
    ) == ["source_capacity"]
    assert _infer_conflict_hints({"peak_demand[t0, z0]": -5.0}) == ["demand_peak"]
    assert _infer_conflict_hints({"pipe_flow[p0]": -5.0}) == ["pipe_flow"]


def test_infer_conflict_hints_thermal_balance_generic() -> None:
    """T12 审查补测：thermal_balance（供需平衡）无专属 hint → 空列表。

    语义上与 demand_peak 松散，故意不映射——core 侧降级为通用建议。
    """
    from orchestration.core.planning import _infer_conflict_hints

    assert _infer_conflict_hints({"thermal_balance[t0, z0]": -5.0}) == []
