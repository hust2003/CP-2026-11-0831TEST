"""run_scenario_pipeline cooling_demand 分支——全年需求生成（层 1）。

冷却分支语义：cooling_demand=true 时第 4 步改用全年气象（8760h）+
``generate_annual_demand``（供热季段供暖 + 非供暖季溴化锂制冷折算）；
默认 false 路径保持原供热季 ``generate_demand_profiles`` 不变。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from thermanexus.data.pipeline import run_scenario_pipeline


@pytest.fixture
def cooling_scenario(tmp_path: Path) -> Path:
    """1-zone 微型场景（跨年供热季窗口 11-01→03-31 + cooling_demand: true）。"""
    scenario = {
        "meta": {"id": "cool-test", "name": "cool-test", "version": "1.0"},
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
        "technologies": {"sources": {}, "storage": {}},
        "optimization": {"pareto": False, "pareto_points": 10,
                         "solver_timeout_s": 60, "dispatch_variation_penalty": 0.0,
                         "uptime_slack_penalty_CNY_per_MWh": 1000.0,
                         "hydraulic_penalty_base_CNY": 1000000.0,
                         "existing_first": False, "include_summer_periods": False,
                         "absorption_cop": 1.0, "cooling_setpoint_c": 26.0,
                         "cooling_demand": True},
        "demand_source": "physics",
        "city_type": "northern_large",
        "legacy_network": None,
    }
    p = tmp_path / "cool-test" / "scenario.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps(scenario), encoding="utf-8")
    return p


def test_cooling_demand_pipeline_annual_demand(
    tmp_path: Path, cooling_scenario: Path
) -> None:
    """cooling_demand=true：demand_dict 覆盖全年（供热季段+制冷段），
    投资切片仍供热季。"""
    with patch.dict(os.environ, {"THERMANEXUS_CONFIG_DIR": str(tmp_path)}):
        result = run_scenario_pipeline(
            scenario_id="cool-test", scenario_path=cooling_scenario
        )
    mi = result.model_input
    # 投资模型输入：典型日切片仍供热季（n_typical_days=1 → 24h）
    assert mi.n_timesteps == 24
    # 全年需求（供热季段 + 制冷段）：demand_dict 覆盖小时数 > 供热季切片
    #（默认路径 demand_dict 长度 == 供热季切片长度 → 本断言必红）
    season_len = len(result.weather.T_out)
    assert len(result.demand_dict) > season_len
    # 拼接索引约定：供热季段为季内相对索引 0..n_heat-1，制冷段自 n_heat 起
    # 连续拼接——供热季切片长度索引处必为制冷键（峰值/聚类零污染判据）。
    # 默认路径 demand_dict 键仅 0..season_len-1 → 本断言必红。
    assert (season_len, "0") in result.demand_dict
    # 制冷段非退化：demand_dict 末键（全年末小时）存在
    max_t = max(t for t, _ in result.demand_dict)
    assert max_t == len(result.demand_dict) - 1  # 索引 0..T-1 连续
