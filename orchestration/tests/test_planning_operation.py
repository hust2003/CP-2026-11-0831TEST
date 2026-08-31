"""orchestration.core.planning.run_operation_pipeline — 错误路径 + 集成测试。"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from orchestration.core import planning as planning_module

# ---------------------------------------------------------------------------
# Tier 1：场景缺失 → FileNotFoundError（确定性、快速）
# ---------------------------------------------------------------------------


def test_run_operation_pipeline_raises_when_scenario_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """scenario_path 解析到不存在的路径 → FileNotFoundError。

    ``run_operation_pipeline`` 在解析场景路径后、解析 JSON 前校验存在性
    （planning.py:628-630）——路由层将其映射 404（operation.py:40-41）。
    直接 patch 模块全局 ``scenario_path`` 使解析到 tmp_path 下不存在的文件，
    无需触碰真实数据目录。
    """
    monkeypatch.setattr(
        planning_module, "scenario_path",
        lambda scenario_id: tmp_path / f"{scenario_id}.json",
    )
    with pytest.raises(FileNotFoundError):
        planning_module.run_operation_pipeline("does-not-exist")


# ---------------------------------------------------------------------------
# Tier 2：最小可解场景的全管线集成测试（真实求解，~0.3s）
# ---------------------------------------------------------------------------


def _minimal_scenario() -> dict[str, Any]:
    """1-zone / 1-new-source（gas_boiler）/ 72h 供热季的最小可解场景。

    设计要点：
    - 单 zone（"0"）+ 单新建气炉：投资 LP 定容极简、运行 LP 无跨区耦合；
    - 供热季 01-01→01-03（72h）+ n_typical_days=1：运行 LP 仅 72 时序，
      真实求解 ~0.3s（对比 virtual-small-001 全季 4 区 6 源 ~90s）；
    - ``center_lat/lon=40.0/116.0``（北京）兜底合成气象——无网络依赖、
      确定性强（Open-Meteo 不可用时 load_weather 回退合成曲线）；
    - legacy_network=None、无储热、cooling_demand 缺省：关闭 C17 / 制冷段
      等附加约束，降低不可行风险。
    """
    return {
        "meta": {
            "id": "t2-micro", "name": "t2-micro", "version": "1.0",
            "center_lat": 40.0, "center_lon": 116.0,
        },
        "spatial": {
            "zones": [
                {
                    "id": "0", "name": "0",
                    "building_archetypes": [
                        {
                            "type": "residential_light", "count": 50,
                            "total_floor_area_m2": 20000.0,
                        }
                    ],
                    "siting": {
                        "solar_max_mw": 0.0, "water_source_available": False,
                        "waste_heat_max_mw": 0.0, "aquifer_available": False,
                        "borehole_available": False,
                    },
                    "existing_sources": {},
                    "high_temp_demand_fraction": 0.2,
                }
            ],
            "network": {
                "pipes": [], "pump_max_head_m": 50.0, "pump_efficiency": 0.72,
                "pipe_replacement_cost_CNY_per_m": None,
                "pipe_lifetime_years": 30,
                "pipe_pump_equivalent_hours": 3504.0,
            },
            "heat_source_sites": [],
        },
        "temporal": {
            "heating_season": {"start": "01-01", "end": "01-03"},
            "time_resolution_h": 1, "n_typical_days": 1,
        },
        "comfort": {"T_min": 18.0, "T_max": 22.0},
        "economic": {
            "discount_rate": 0.05,
            "fuel_prices": {
                "natural_gas_CNY_per_MWh": 356.0,
                "biomass_CNY_per_MWh": 200.0,
                "coal_CNY_per_MWh": 138.0,
            },
            "electricity_price_CNY_per_MWh": 650.0,
            "grid_emission_factor_tCO2_per_MWh": 0.5817,
            "electricity_price_profile": None,
        },
        "network_params": {},
        "technologies": {
            "sources": {
                "gas_boiler": {
                    "enabled": True, "is_existing": False, "overrides": {},
                }
            },
            "storage": {},
        },
        "optimization": {
            "pareto": False, "pareto_points": 10, "solver_timeout_s": 60,
            "dispatch_variation_penalty": 0.0,
            "uptime_slack_penalty_CNY_per_MWh": 1000.0,
            "hydraulic_penalty_base_CNY": 1000000.0,
            "existing_first": False, "include_summer_periods": False,
            "absorption_cop": 1.0, "cooling_setpoint_c": 26.0,
        },
        "demand_source": "physics",
        "city_type": "northern_large",
        "legacy_network": None,
        "substations": [],
        "reuse_scoring": {},
    }


@pytest.fixture
def micro_scenario(tmp_path: Path) -> Path:
    """将 :func:`_minimal_scenario` 写入 ``tmp_path/t2-micro/scenario.json``。"""
    scenario = _minimal_scenario()
    p = tmp_path / "t2-micro" / "scenario.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps(scenario), encoding="utf-8")
    return p


def test_run_operation_pipeline_full_season_optimal(
    tmp_path: Path, micro_scenario: Path,
) -> None:
    """全管线真实求解（投资 LP 定容 + 72h 运行 LP）→ optimal + 键齐全。

    覆盖 ``run_operation_pipeline`` 主成功路径：场景加载 → 气象/需求生成
    → 投资 LP（典型日）→ 运行 LP（全季）→ 结果 dict 装配。72h 单区单源
    真实求解 ~0.3s，确定性强（合成气象兜底，无网络/数据目录依赖）。
    """
    with patch.dict(os.environ, {"THERMANEXUS_CONFIG_DIR": str(tmp_path)}):
        result = planning_module.run_operation_pipeline("t2-micro")

    assert result["status"] in ("ok", "optimal")
    assert "total_supply_mwh" in result
    # 供需平衡：72h 单源全季供给 ≈ 总需求（热平衡约束紧）
    assert result["total_supply_mwh"] == pytest.approx(
        result["total_demand_mwh"], rel=1e-3
    )
    assert result["season_hours"] == 72
    # 结果 dict 键齐全（与路由层 OperationResult 消费口径一致）
    for key in (
        "scenario_id", "status", "objective", "solver_time_s", "season_hours",
        "total_supply_mwh", "total_demand_mwh", "max_hourly_balance_mwh",
        "supply_by_source", "demand_by_zone", "hourly_balance", "demand",
        "zone_ids", "timestep_labels", "flows", "comfort_violation_hours",
    ):
        assert key in result
    # 单源逐时出力非负；需求矩阵 shape = (n_zones=1, season_hours=72)
    assert result["zone_ids"] == ["0"]
    demand = result["demand"]
    assert len(demand) == 1  # 单 zone
    assert len(demand[0]) == 72  # 72 时序
    assert all(v >= 0.0 for v in result["supply_by_source"].values())
