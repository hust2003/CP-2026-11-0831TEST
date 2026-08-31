"""溴化锂吸收制冷机组容量投资测试（层 2 第二批，批次 0.1.41）。

场景级链路（plan 2026-08-09-lithium-bromide-investment.md Task 1-2）：

    cooling_demand=true + include_summer_periods=true
      → 投资典型日链 = 供热典型日 + 夏季代表日（溴化锂吸收制冷折算的
        网络侧热需求 = cooling_load / absorption_cop）
      → 投资 LP 决策 x_new[absorption_chiller]（制冷段峰值需求驱动）

关键语义：
- 溴化锂 = 新源技术（SourceParams 目录项，grade=high）——参数在
  ``data/resources/techno_economic.json``（场景 JSON 的 sources 只声明启用）。
- COP 已含需求侧（层 1 折算网络侧热需求）——机组出力 1:1 满足，不二次折算。
- fuel_cost=0（余热驱动简化）——若不加时段门控，LP 会把零燃料机组当免费
  锅炉在供热季出力（制冷段仅制冷语义被破坏）。_cooling_gate.py 门控：
  溴化锂机组只在制冷段时间步出力（cooling_mask，供热季段 0 / 制冷段 1）。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pyomo.environ as pyo
import pytest

from thermanexus.data.pipeline import PipelineResult, run_scenario_pipeline
from thermanexus.optimization.investment import build_investment_model
from thermanexus.optimization.operation import build_operation_model
from thermanexus.optimization.solver import solve

_COOLING_ARCHETYPES = ("commercial", "southern_commercial")


def _make_scenario(
    *,
    cooling_demand: bool,
    include_summer_periods: bool,
    absorption_cop: float,
) -> dict[str, object]:
    """1-zone 微型场景——公共建筑（集中供冷口径）+ 溴化锂/燃气锅炉双源。

    制冷需求非退化前提：commercial + southern_commercial 原型计入
    ``_COOLING_ARCHETYPES``（住宅分体空调不接集中管网，不计入）。
    """
    return {
        "meta": {"id": "cool-inv-test", "name": "cool-inv-test", "version": "1.0"},
        "spatial": {
            "zones": [
                {
                    "id": "0",
                    "name": "0",
                    "building_archetypes": [
                        {"type": "commercial", "count": 50,
                         "total_floor_area_m2": 50000.0},
                        {"type": "southern_commercial", "count": 50,
                         "total_floor_area_m2": 40000.0},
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
        "technologies": {
            "sources": {
                "absorption_chiller": {"enabled": True, "is_existing": False,
                                       "overrides": {}},
                "gas_boiler": {"enabled": True, "is_existing": False,
                               "overrides": {}},
            },
            "storage": {},
        },
        "optimization": {
            "pareto": False,
            "pareto_points": 10,
            "solver_timeout_s": 120,
            "dispatch_variation_penalty": 0.0,
            "uptime_slack_penalty_CNY_per_MWh": 1000.0,
            "hydraulic_penalty_base_CNY": 1000000.0,
            "existing_first": False,
            "include_summer_periods": include_summer_periods,
            "absorption_cop": absorption_cop,
            "cooling_setpoint_c": 26.0,
            "cooling_demand": cooling_demand,
        },
        "demand_source": "physics",
        "city_type": "southern_new",
        "legacy_network": None,
    }


@pytest.fixture
def scenario_dir(tmp_path: Path) -> Path:
    return tmp_path


def _run_pipeline(
    scenario_dir: Path, scenario: dict[str, object]
) -> PipelineResult:
    p = scenario_dir / "cool-inv-test" / "scenario.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(scenario), encoding="utf-8")
    with patch.dict(os.environ, {"THERMANEXUS_CONFIG_DIR": str(scenario_dir)}):
        return run_scenario_pipeline(
            scenario_id="cool-inv-test", scenario_path=p
        )


def _solve_investment(result: PipelineResult) -> pyo.ConcreteModel:
    """投资 LP → 求解 → 返回带解模型。"""
    model = build_investment_model(result.config, result.model_input)
    res = solve(model, objective="cost")
    assert res.status == "optimal", f"investment LP infeasible: {res.status}"
    return model


def test_lithium_bromide_investment_driven_by_cooling_demand(
    scenario_dir: Path,
) -> None:
    """制冷段峰值需求存在 → 投资 LP 决策 x_new[absorption_chiller] > 0。"""
    result = _run_pipeline(
        scenario_dir,
        _make_scenario(
            cooling_demand=True,
            include_summer_periods=True,
            absorption_cop=1.0,
        ),
    )
    model = _solve_investment(result)

    # 投资典型日链 = 供热典型日(24h) + 峰值周包络日(24h) + medoid 日(24h)
    # ——2026-08-14 阶段 3：夏季代表时段 = 峰值周逐时包络 + medoid 日。
    assert result.model_input.n_timesteps == 24 + 48

    cap = pyo.value(model.x_new["absorption_chiller", "0"])
    assert cap > 0.0, "溴化锂机组容量应为正（制冷段峰值需求驱动）"

    # 制冷段仅制冷：供热典型日（t < 24）溴化锂出力必须为 0（时段门控）
    winter_out = [
        pyo.value(model.x_out[t, "absorption_chiller", "0"])
        for t in range(24)
    ]
    assert all(v == 0.0 for v in winter_out), "供热季溴化锂出力应被门控为 0"
    # 峰值周包络日 + medoid 日（t >= 24）溴化锂实际出力（容量 > 0 且被使用）
    summer_out = [
        pyo.value(model.x_out[t, "absorption_chiller", "0"])
        for t in range(24, 24 + 48)
    ]
    assert any(v > 0.0 for v in summer_out), "制冷段溴化锂应实际出力"


def test_lithium_bromide_zero_without_cooling_demand(
    scenario_dir: Path,
) -> None:
    """无制冷需求（cooling_demand=false，投资链无制冷段）→ x_new == 0。"""
    result = _run_pipeline(
        scenario_dir,
        _make_scenario(
            cooling_demand=False,
            include_summer_periods=False,
            absorption_cop=1.0,
        ),
    )
    model = _solve_investment(result)

    # 投资典型日链仅供热典型日（24h）
    assert result.model_input.n_timesteps == 24

    cap = pyo.value(model.x_new["absorption_chiller", "0"])
    assert cap == 0.0, (
        "无制冷需求时溴化锂机组不应获得容量——零燃料锅炉效应需被时段门控消解"
    )


def test_lithium_bromide_cop_sensitivity(scenario_dir: Path) -> None:
    """COP 敏感性：制冷段需求 = cooling_load / absorption_cop——
    COP 高 → 网络侧热需求小 → 溴化锂投资容量小（单调递减）。"""
    caps: dict[float, float] = {}
    for cop in (0.7, 1.0, 1.3):
        result = _run_pipeline(
            scenario_dir,
            _make_scenario(
                cooling_demand=True,
                include_summer_periods=True,
                absorption_cop=cop,
            ),
        )
        model = _solve_investment(result)
        caps[cop] = pyo.value(model.x_new["absorption_chiller", "0"])

    assert caps[0.7] > caps[1.0] > caps[1.3], (
        f"COP 单调性违反：{caps}"
    )


def test_lithium_bromide_operation_full_year_gate(scenario_dir: Path) -> None:
    """运行 LP 全时序（供热段 + 制冷段）：溴化锂出力仅制冷段（门控生效）。"""
    result = _run_pipeline(
        scenario_dir,
        _make_scenario(
            cooling_demand=True,
            include_summer_periods=True,
            absorption_cop=1.0,
        ),
    )
    model = _solve_investment(result)

    # 投资解容量 → 运行 LP（全时序）
    capacities = {
        i: {z: pyo.value(model.x_new[i, z]) for z in model.Z}
        for i in model.I
    }
    n_heat = len(result.weather.T_out)  # 供热季段小时数
    full_demand = result.demand_dict
    T = max(t for t, _ in full_demand) + 1

    from thermanexus.data.pipeline import assemble_model_input
    from thermanexus.data.weather import load_weather

    weather_full = load_weather(
        lat=40.0, lon=116.0, year=2023,
        season_start="11-01", season_end="03-31", full_year=True,
    )
    cooling_mask = np.zeros(T, dtype=float)
    cooling_mask[n_heat:] = 1.0
    model_input_full = assemble_model_input(
        result.config, weather_full, full_demand, None,
        cooling_mask=cooling_mask,
    )
    op_model = build_operation_model(
        result.config, model_input_full, capacities
    )
    op_res = solve(op_model, objective="cost")
    assert op_res.status == "optimal", f"operation LP: {op_res.status}"

    # 供热段溴化锂出力恒 0；制冷段存在正出力
    winter_max = max(
        pyo.value(op_model.x_out[t, "absorption_chiller", "0"])
        for t in range(0, n_heat, 24)  # 抽样每 24h 一步，控制断言成本
    )
    assert winter_max == 0.0, "运行 LP 供热段溴化锂出力应恒为 0（门控）"
    summer_any = any(
        pyo.value(op_model.x_out[t, "absorption_chiller", "0"]) > 0.0
        for t in range(n_heat, T, 24)
    )
    assert summer_any, "运行 LP 制冷段溴化锂应有正出力"


def test_cooling_peak_binds_lithium_bromide_only(scenario_dir: Path) -> None:
    """C1b 制冷峰值兜底只计溴化锂（对称门控：制冷段锅炉出力 0，锅炉容量
    不能兑付制冷峰值——wuhan zone 4 实证：锅炉 23 MW 顶替 → 溴化锂仅
    2.4 < 峰值 12.2 → 闭环过热 32.7°C fallback）。

    手注 peak_demand_cooling_mw=100（zone 0）——溴化锂容量必须单独 ≥ 100
    （旧实现全源求和：锅炉顶替 → 溴化锂 < 100）。
    """
    from dataclasses import replace

    result = _run_pipeline(
        scenario_dir,
        _make_scenario(
            cooling_demand=True,
            include_summer_periods=True,
            absorption_cop=1.0,
        ),
    )
    mi = replace(
        result.model_input,
        peak_demand_cooling_mw=np.array([100.0], dtype=float),
    )
    model = build_investment_model(result.config, mi)
    res = solve(model, objective="cost")
    assert res.status == "optimal", f"investment LP infeasible: {res.status}"

    cap = pyo.value(model.x_new["absorption_chiller", "0"])
    assert cap >= 99.0, (
        f"溴化锂容量 {cap:.1f} < 制冷峰值 100——锅炉容量不得兑付制冷峰值"
    )
