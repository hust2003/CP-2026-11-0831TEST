"""Tests for POST /operation — full-season dispatch validation.

B1 gap: the operation LP module existed but was never exposed via any route.
These tests verify the endpoint returns hourly supply/demand balance over
the complete heating season.

T16：流程函数下沉 core/planning.run_operation_pipeline——路由为薄壳
（``from core.planning import run_operation_pipeline`` 直绑）——测试
patch **路由模块**的同名绑定（patch core 模块不生效：from-import 直绑）。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from orchestration.api.main import app
from orchestration.api.routes import operation as operation_module

CLIENT = TestClient(app)

SCENARIO_ID = "xian-001"


def _cooling_full_year_scenario() -> dict:
    """1-zone 微型制冷场景（跨年窗口 11-01→03-31 + cooling_demand: true）。

    层 2 时间扩展测试专用：southern_commercial 原型（集中供冷口径——制冷
    段需求计入）+ residential_light（制冷段为 0）+ gas_boiler 单一热源。
    投资典型日 n_typical_days=1（24h）定容 → 全季运行 LP（8760h）。
    """
    return {
        "meta": {"id": "cool-full-001", "name": "cool-full-001", "version": "1.0"},
        "spatial": {
            "zones": [
                {
                    "id": "0",
                    "name": "0",
                    "building_archetypes": [
                        {"type": "southern_commercial", "count": 20,
                         "total_floor_area_m2": 20000.0},
                        {"type": "residential_light", "count": 100,
                         "total_floor_area_m2": 50000.0},
                    ],
                    "siting": {"solar_max_mw": 0.0, "water_source_available": False,
                               "waste_heat_max_mw": 0.0, "aquifer_available": False,
                               "borehole_available": False},
                    "existing_sources": {},
                    "high_temp_demand_fraction": 0.2,
                }
            ],
            "network": {
                "pipes": [],
                "pump_max_head_m": 50.0,
                "pump_efficiency": 0.72,
                "pipe_replacement_cost_CNY_per_m": None,
                "pipe_lifetime_years": 30,
                "pipe_pump_equivalent_hours": 3504.0,
            },
            "heat_source_sites": [],
        },
        "temporal": {
            "heating_season": {"start": "11-01", "end": "03-31"},
            "n_typical_days": 1,
        },
        "comfort": {"T_min": 18.0, "T_max": 22.0, "southern_setback": True},
        "economic": {
            "discount_rate": 0.05,
            "fuel_prices": {"natural_gas_CNY_per_MWh": 356.0,
                            "biomass_CNY_per_MWh": 200.0,
                            "coal_CNY_per_MWh": 138.0},
            "electricity_price_CNY_per_MWh": 650.0,
            "grid_emission_factor_tCO2_per_MWh": 0.5817,
            "electricity_price_profile": None,
        },
        "network_params": {},
        "technologies": {
            "sources": {
                "gas_boiler": {"enabled": True, "is_existing": False, "overrides": {}},
            },
            "storage": {},
        },
        "optimization": {"pareto": False, "pareto_points": 10,
                         "solver_timeout_s": 120, "dispatch_variation_penalty": 0.0,
                         "uptime_slack_penalty_CNY_per_MWh": 1000.0,
                         "hydraulic_penalty_base_CNY": 1000000.0,
                         "existing_first": False, "include_summer_periods": False,
                         "absorption_cop": 1.0, "cooling_setpoint_c": 26.0,
                         "cooling_demand": True},
        "demand_source": "physics",
        "city_type": "southern_new",
        "legacy_network": None,
    }


def _pipeline_result(status: str = "optimal") -> dict:
    """Minimal pipeline result mirroring run_operation_pipeline output."""
    return {
        "scenario_id": SCENARIO_ID,
        "status": status,
        "objective": 12345.0,
        "solver_time_s": 1.2,
        "season_hours": 100,
        "total_supply_mwh": 500.0,
        "total_demand_mwh": 498.0,
        "max_hourly_balance_mwh": 0.5,
        "supply_by_source": {"gas_boiler": 400.0, "air_source_hp": 100.0},
        "demand_by_zone": {"zone_a": 200.0, "zone_b": 298.0},
        "hourly_balance": [0.5, 0.3],
        "demand": [[1.0, 2.0], [3.0, 4.0]],
        "zone_ids": ["zone_a", "zone_b"],
        "timestep_labels": ["0", "1"],
        "flows": [
            {"source": "gas_boiler", "target": "zone_a", "value": 200.0},
        ],
        "comfort_violation_hours": 0,
        "slack_report": None,
    }


def test_operation_endpoint_returns_200() -> None:
    """POST /operation returns 200 with full-season balance fields."""
    with patch.object(
        operation_module,
        "run_operation_pipeline",
        return_value=_pipeline_result(),
    ):
        resp = CLIENT.post("/operation", json={"scenario_id": SCENARIO_ID})

    assert resp.status_code == 200
    body = resp.json()
    assert body["scenarioId"] == SCENARIO_ID
    assert body["status"] == "optimal"
    assert body["seasonHours"] == 100
    assert body["totalSupplyMwh"] == 500.0
    assert body["totalDemandMwh"] == 498.0
    assert body["maxHourlyBalanceMwh"] == 0.5
    assert body["comfortViolationHours"] == 0
    assert body["supplyBySource"]["gas_boiler"] == 400.0
    assert len(body["flows"]) == 1
    assert body["flows"][0]["source"] == "gas_boiler"
    assert len(body["hourlyBalance"]) == 2
    assert len(body["demand"]) == 2


def test_operation_endpoint_scenario_not_found() -> None:
    """Unknown scenario -> 404."""
    resp = CLIENT.post("/operation", json={"scenario_id": "does-not-exist-xyz"})
    assert resp.status_code == 404


def test_operation_endpoint_infeasible_propagates_status() -> None:
    """Infeasible operation LP is reported, not 500."""
    with patch.object(
        operation_module,
        "run_operation_pipeline",
        return_value=_pipeline_result(status="infeasible"),
    ):
        resp = CLIENT.post("/operation", json={"scenario_id": SCENARIO_ID})

    assert resp.status_code == 200
    assert resp.json()["status"] == "infeasible"


def test_operation_endpoint_internal_error_is_500() -> None:
    """Unexpected pipeline exception -> 500."""
    def _boom(_scenario_id: str) -> dict:
        raise RuntimeError("solver crashed")

    with patch.object(
        operation_module,
        "run_operation_pipeline",
        side_effect=_boom,
    ):
        resp = CLIENT.post("/operation", json={"scenario_id": SCENARIO_ID})

    assert resp.status_code == 500
    assert "solver crashed" in resp.json()["detail"]


def test_operation_pipeline_activates_comfort_and_cascade() -> None:
    """运行 LP 经 assemble_model_input 补齐 C7/C14 输入（P1 审查修复）。

    直接走 ``core.planning.run_operation_pipeline`` 真实求解，捕获 op_model 断言 C7
    （``x_T_indoor`` + ``comfort_lower``）与 C14（``cascade_high_balance``）
    激活——旧手工 ModelInput 构造丢失 building 热动力学参数与需求温度分级，
    两约束静默跳过。virtual-small-001 未定义 legacy_network，C17 不激活属
    预期（C17 条件激活由 test_legacy_network.py 工厂级测试覆盖）。

    需真实求解（投资 + 全季运行 LP，~90s）：这是 C7/C14 激活后
    infeasible 回归的唯一真实防护——曾因投资阶段漏传 peak_demand_mw
    导致冷窗容量缺口 + cascade 禁净进口而 infeasible（8/4 P1 修复）。
    """
    import pyomo.environ as pyo

    from thermanexus.optimization import operation as op_module

    captured: list[pyo.ConcreteModel] = []
    real_build = op_module.build_operation_model

    def _capture(
        config,
        model_input,
        capacities,
        pipe_diameter_mm=None,
        storage_capacities=None,
        initial_soc=None,
    ) -> pyo.ConcreteModel:
        # S1 T5（P2-15）：路由先算 op_diams 再传参——捕获包装镜像真实签名
        # （vel_cap 在构建期烘焙，必须经参数线程化；2026-08-06 审查 P1）
        # S6 T2：投资储热容量 + 季初 SOC 一并线程化传入运行 LP。
        m = real_build(
            config, model_input, capacities, pipe_diameter_mm=pipe_diameter_mm,
            storage_capacities=storage_capacities, initial_soc=initial_soc,
        )
        captured.append(m)
        return m

    # T16：路由为薄壳（直绑 core/planning）——直测下沉的流程函数
    from orchestration.core.planning import run_operation_pipeline

    with patch.object(op_module, "build_operation_model", side_effect=_capture):
        result = run_operation_pipeline("virtual-small-001")

    assert result["status"] == "optimal"
    assert len(captured) == 1
    m = captured[0]
    assert hasattr(m, "x_T_indoor")  # C7 室内温度变量
    assert hasattr(m, "comfort_lower")  # C7 约束激活
    assert hasattr(m, "cascade_high_balance")  # C14 级联约束激活
    # P2-15：投资定径经参数传入（virtual-small 全 P_new——定径非空）
    assert m._pipe_diameter_mm is not None
    assert all(v > 0 for v in m._pipe_diameter_mm.values())


def test_operation_pipeline_cooling_demand_full_year(tmp_path: Path) -> None:
    """cooling_demand=true 场景：运行 LP 全季（供暖年 8760h，含制冷段）。

    层 2 时间范围扩展（2026-08-09）：run_operation_pipeline 在
    cooling_demand=true 时用供暖年气象（``load_weather(full_year=True)``，
    8760h）+ ``generate_annual_demand`` 全年需求（供热段 + 制冷段拼接，
    索引 0..T-1 连续）。默认供热季路径（3648h）下 season_hours == 3648
    且制冷段无需求——本断言必红（TDD）。
    """
    from datetime import datetime, timedelta

    from orchestration.core.planning import run_operation_pipeline
    from thermanexus.data.weather import in_heating_season

    scenario = _cooling_full_year_scenario()
    p = tmp_path / "cool-full-001" / "scenario.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps(scenario), encoding="utf-8")

    with patch.dict(os.environ, {"THERMANEXUS_CONFIG_DIR": str(tmp_path)}):
        result = run_operation_pipeline("cool-full-001")

    # 供暖年序列（11-01→次年 10-31，含制冷段）。window 2023-11-01→
    # 2024-10-31 落在 2024 闰年 → 8784h（非闰年 8760h）——期望值按日期
    # 实算（与 _load_local_weather.expected_hours 同口径），默认供热季
    # 切片（3648h）路径必红。
    start = datetime(2023, 11, 1)
    # 供暖年窗口 11-01 → 次年 10-31（含端点当日 24h）——与
    # _load_local_weather.expected_hours 同口径
    expected_hours = int(
        (datetime(2024, 11, 1) - start).total_seconds() / 3600
    )
    ts = [start + timedelta(hours=h) for h in range(expected_hours)]
    assert result["season_hours"] == expected_hours
    assert expected_hours > 8000  # 供暖年量级（8760/8784），非供热季 3648
    # 全季运行 LP 可行（不因时域错位/制冷段语义失败）
    assert result["status"] == "optimal"
    # 制冷段需求计入 C2（需求项）：7 月小时需求非零——供热季-only 路径必红
    n_heat = sum(in_heating_season(t, "11-01", "03-31") for t in ts)
    july_idx = [i for i in range(n_heat, expected_hours) if ts[i].month == 7]
    assert july_idx, "制冷段应含 7 月小时"
    assert sum(result["demand"][0][i] for i in july_idx) > 0.0


def test_optimize_returns_demand_and_flows() -> None:
    """POST /optimize now includes demand matrix + Sankey flows (B2)."""
    # Run against a real (small) scenario via the mocked heavy lifting is
    # avoided by hitting the actual pipeline — but to keep the test fast and
    # hermetic we assert the schema accepts the new fields at minimum.
    from orchestration.api.schemas import OptimizeResult, SankeyFlow

    obj = OptimizeResult(
        scenario_id="x",
        status="optimal",
        objective=1.0,
        solver_time_s=0.1,
        demand=[[1.0, 2.0]],
        zone_ids=["z1"],
        timestep_labels=["0", "1"],
        flows=[SankeyFlow(source="s1", target="z1", value=3.0)],
    )
    assert len(obj.demand) == 1
    assert obj.zone_ids == ["z1"]
    assert obj.flows[0].value == 3.0
