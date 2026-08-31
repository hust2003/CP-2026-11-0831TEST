"""利旧评分端到端 smoke——存在真实场景数据时执行。

数据依赖（data/derived/*/scenario.json 由 composer 生成、非 git 跟踪）
缺失时跳过（对齐 5d86dda 的 skip 约定）。

已知限制：无网络时 Open-Meteo 回退合成天气，xian-001 全场景 LP
不可行（Task 8 记录）。此时测试仍无条件校验 C18 激活与 delta_T 手算
值，LP 相关断言按实际状态放宽并在 skip 原因中注明。
"""

import json
from pathlib import Path

import numpy as np
import pytest

_SCENARIO = Path("data/derived/xian-001/scenario.json")

pytestmark = pytest.mark.skipif(
    not _SCENARIO.exists(), reason="scenario JSON not present (composer output)"
)


def test_reuse_e2e_with_substations():
    """真实场景 + 注入换热站 → 投资/运行 LP 求解 + reuse 报告可算。"""
    import pyomo.environ as pyo

    from contracts import ScenarioModel, load_techno_economic, scenario_to_config
    from thermanexus.data.pipeline import run_scenario_pipeline
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.operation import build_operation_model
    from thermanexus.optimization.reuse import compute_reuse_report
    from thermanexus.optimization.solver import solve

    # 注入换热站（C18 约束与利旧评分的数据源）
    raw = json.loads(_SCENARIO.read_text(encoding="utf-8"))
    raw["substations"] = [
        {
            "id": "st_01",
            "zoneId": raw["spatial"]["zones"][0]["id"],
            "capacityMw": 80.0,
            "isExisting": True,
            "replacementValueCny": 4_000_000.0,
            "heatLossPct": 0.03,
            "deltaTRatio": 1.4,
        }
    ]
    scenario = ScenarioModel.model_validate(raw)
    assert scenario.substations[0].capacity_MW == 80.0  # camelCase round-trip

    # 数据管线：weather → demand → 典型日聚类 → 切片 → ModelInput
    pipeline = run_scenario_pipeline(
        scenario_id="xian-001", scenario_path=_SCENARIO
    )
    model_input = pipeline.model_input
    config = scenario_to_config(scenario, techno_economic=load_techno_economic())
    demand = np.array(model_input.demand, dtype=float)

    # 投资 LP（C18 substation 约束集在 INVESTMENT_CONSTRAINTS 内，默认激活）
    inv_model = build_investment_model(config, model_input)
    assert hasattr(inv_model, "substation_capacity_limit"), "C18 应激活"
    inv_result = solve(inv_model, objective="cost", solver_timeout_s=300)

    if inv_result.status != "optimal":
        # 结构校验不依赖求解状态：报告在任意合法 dispatch 下可算，
        # delta_T_upscale 是 config 纯函数（80 × 0.4 = 32）。
        zeros = {i: np.zeros_like(demand) for i in inv_model.I}
        zero_caps = {i: dict.fromkeys(inv_model.Z, 0.0) for i in inv_model.I}
        report = compute_reuse_report(config, zero_caps, zeros, demand)
        assert 0.0 <= report.composite <= 1.0
        assert report.delta_T_upscale_MW == pytest.approx(32.0)  # 80 × 0.4
        pytest.skip(
            "investment LP not optimal "
            f"({inv_result.status}): {inv_result.termination_condition}"
        )

    capacities = {
        i: {z: float(inv_model.x_new[i, z].value) for z in inv_model.Z}
        for i in inv_model.I
    }
    op_model = build_operation_model(config, model_input, capacities)
    op_result = solve(op_model, objective="emission", solver_timeout_s=300)
    if op_result.status != "optimal":
        pytest.skip(
            "operation LP not optimal "
            f"({op_result.status}): {op_result.termination_condition}"
        )

    dispatch = {
        i: np.array(
            [
                [
                    pyo.value(op_model.x_out[t, i, z], exception=False) or 0.0
                    for z in op_model.Z
                ]
                for t in op_model.T
            ]
        )
        for i in op_model.I
    }
    report = compute_reuse_report(config, capacities, dispatch, demand)
    assert 0.0 <= report.composite <= 1.0
    assert report.delta_T_upscale_MW == pytest.approx(32.0)  # 80 × 0.4
