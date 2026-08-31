"""run_operation_pipeline 可选 capacities 参数——跳过内部投资 LP 段。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from orchestration.core.planning import run_operation_pipeline


@pytest.fixture
def tiny_scenario(tmp_path: Path) -> Path:
    """1-zone 微型场景 JSON（供热季 2 天）。"""
    scenario = {
        "meta": {"id": "prof-test", "name": "prof-test", "version": "1.0"},
        "spatial": {
            "zones": [
                {
                    "id": "0",
                    "name": "0",
                    "building_archetypes": [
                        {"type": "residential_light", "count": 100,
                         "total_floor_area_m2": 50000.0}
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
            "heating_season": {"start": "01-01", "end": "01-03"},
            "time_resolution_h": 1,
            "n_typical_days": 1,
        },
        "comfort": {"T_min": 18.0, "T_max": 22.0},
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
        "technologies": {"sources": {}, "storage": {}},
        "optimization": {"pareto": False, "pareto_points": 10,
                         "solver_timeout_s": 60, "dispatch_variation_penalty": 0.0,
                         "uptime_slack_penalty_CNY_per_MWh": 1000.0,
                         "hydraulic_penalty_base_CNY": 1000000.0,
                         "existing_first": False, "include_summer_periods": False,
                         "absorption_cop": 1.0, "cooling_setpoint_c": 26.0},
        "demand_source": "physics",
        "city_type": "northern_large",
        "legacy_network": None,
        "substations": [],
        "reuse_scoring": {},
    }
    p = tmp_path / "prof-test" / "scenario.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps(scenario), encoding="utf-8")
    return p


def test_capacities_skips_internal_investment(tmp_path: Path, tiny_scenario: Path) -> None:
    """传 capacities：跳过内部投资 LP 求解，直接进入 operation 段。"""
    capacities = {"gas_boiler": {"0": 5.0}}
    with patch.dict(os.environ, {"THERMANEXUS_CONFIG_DIR": str(tmp_path)}), \
         patch("thermanexus.optimization.investment.build_investment_model") as mock_build, \
         patch("thermanexus.optimization.solver.solve") as mock_solve:
        # 关键断言：投资模型构建不被调用（build 仅投资段使用）
        result = run_operation_pipeline(
            "prof-test",
            capacities=capacities,
            storage_capacities={},
            initial_soc={},
        )
    mock_build.assert_not_called()
    # 注：patch 的 solve 亦被 operation 段调用（op LP 求解）——投资 LP 跳过
    # 由 mock_build.assert_not_called() 证明（build 仅投资段使用，未被调用即
    # 无内部投资求解）；solve 仅应被 op 段调用一次。
    mock_solve.assert_called_once()
    assert isinstance(result, dict)
    assert "status" in result


def test_capacities_injection_success_path(tmp_path: Path, tiny_scenario: Path) -> None:
    """注入路径成功分支：op 段 solve 返回 ok 时结果提取段真实执行。

    回归目标：此前结果提取段以 ``inv_model.I/Z`` 索引（注入路径无投资模型
    → UnboundLocalError）。改以 op_model 自己的集索引后，成功分支返回
    dict 键齐全；投资段 build/solve 零调用；投资段成本字段（管径 CAPEX /
    泵耗）回退 None（口径：调用方负责）。

    mock 策略（3 patch，全确定性）：build_operation_model → fake op_model
    （T/I/Z/x_out 最小组件，plain dict 值经 pyo.value 直通）；solve →
    SolveResult(status="ok")；extract_energy_flow → 最小 EnergyFlowInput
    dict（aggregate_energy_flow 真实执行，None 字段按空处理）。
    """
    from types import SimpleNamespace

    from thermanexus.optimization.solver import SolveResult

    capacities = {"gas_boiler": {"0": 5.0}}
    fake_op_model = SimpleNamespace(
        T=range(24),
        I=list(capacities),
        Z=list(capacities["gas_boiler"]),
        x_out={(t, "gas_boiler", "0"): 1.0 for t in range(24)},
    )
    fake_op_result = SolveResult(
        status="ok", objective=0.0, solver_time_s=0.0,
        slack_report=None, termination_condition="",
    )
    fake_ef = {
        "source_output_mwh": {"gas_boiler": {"0": 24.0}},
        "demand_mwh": {"0": 24.0},
    }

    with patch.dict(os.environ, {"THERMANEXUS_CONFIG_DIR": str(tmp_path)}), \
         patch("thermanexus.optimization.investment.build_investment_model") as mock_build, \
         patch("thermanexus.optimization.operation.build_operation_model",
               return_value=fake_op_model), \
         patch("thermanexus.optimization.solver.solve",
               return_value=fake_op_result) as mock_solve, \
         patch("thermanexus.optimization.solver.extract_energy_flow",
               return_value=fake_ef):
        result = run_operation_pipeline(
            "prof-test",
            capacities=capacities,
            storage_capacities={},
            initial_soc={},
        )

    mock_build.assert_not_called()
    # solve 仅被 op 段调用一次（op LP 求解）——投资段求解零调用
    mock_solve.assert_called_once()
    assert result["status"] == "ok"
    assert result["pipe_capex_cny"] is None
    assert result["pump_cost_cny"] is None
    # 结果提取段在 op_model 集上真实执行（T=24h × 1.0 MW）
    assert result["supply_by_source"] == {"gas_boiler": 24.0}
    assert result["total_supply_mwh"] == 24.0
    assert result["flows"] == [{"source": "gas_boiler", "target": "0", "value": 24.0}]
    assert result["comfort_violation_hours"] == 0
    assert result["energy_flow"] is not None
    # 键齐全——与内部路径同 shape（含成本字段 None 回退）
    for key in (
        "scenario_id", "status", "objective", "solver_time_s", "season_hours",
        "total_supply_mwh", "total_demand_mwh", "max_hourly_balance_mwh",
        "supply_by_source", "demand_by_zone", "hourly_balance", "demand",
        "zone_ids", "timestep_labels", "flows", "comfort_violation_hours",
        "slack_report", "energy_flow", "pipe_capex_cny", "pump_cost_cny",
    ):
        assert key in result
