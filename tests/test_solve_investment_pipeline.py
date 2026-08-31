"""solve_investment 管线集成——run_scenario_pipeline 装配的峰值日 ModelInput
经统一入口生效（spec 2026-08-11，Task 4 调用点迁移）。

覆盖调用点迁移的接线：``PipelineResult.peak_day_model_input`` →
``solve_investment(config, mi, peak_day_model_input=...)`` 全链路
（①典型日投资 LP → ②峰值日辅助 LP → ③ w_p 下限重解 → ④ P_old 报告）——
断言 status optimal、``pipe_peak_flow_report`` 非 None、①/③ P 对齐
无 KeyError。

夹具：2-zone 链式管网 + legacy_network 逐 zone 剩余容量不对称
（[1e9, 0.0]——C17 禁 zone 1 **新建**源出力，biomass_boiler 目录
source_type="new" 受绑）→ 跨 zone 需求必须经管段输送 → 管道流量
确定性非零（与 test_solve_investment.py 的 siting 不对称同构；C17 为
场景路径的天然不对称，非手工 ModelInput）。扁平 55°C 供暖曲线覆写——
中温级（75°C）biomass 全时段可行（默认 radiator 曲线在 T_amb ≤ -5°C
时 t_supply > 75°C 会使中温源不可行）。

峰值流量下限绑定（评审 F2/F3）：平滑合成天气下峰值日 ≈ 典型日——峰值
日流量（~1.25 MW）低于典型日 w_p（1.388 MW，DN100 档顶），地板天然
惰性，旧集成断言即使地板完全惰性也通过。本文件对峰值日 zone 1 需求
spike ×2（``_spiked_peak_day``）→ 峰值日逐管流量 ~2.56 MW 越过 DN100
档 → 地板**真实绑定**（③ 重解 w_p 贴峰值日流量）——solve_investment
接线测试与 ``run_epsilon_constraint`` ε 路径测试（评审 F3）共用此 spike。
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import numpy as np
import pyomo.environ as pyo
import pytest

from contracts import ModelInput


def _scenario_json(tmp_path: Path) -> Path:
    """2-zone 链式管网供热场景（biomass_boiler 单一新建源，供热季 12-02 月）。"""
    from contracts import ScenarioModel
    from contracts.scenario import (
        BuildingArchetypeRef,
        ComfortConfig,
        EconomicParams,
        FuelPrices,
        HeatingCurve,
        HeatingSeason,
        LegacyNetworkConfig,
        LegacyPipeDef,
        NetworkConfig,
        NetworkParams,
        OptimizationConfig,
        PipeDef,
        ScenarioMeta,
        SpatialConfig,
        TechnologyConfig,
        TemporalConfig,
        ZoneConfig,
    )

    def _zone(zid: str) -> ZoneConfig:
        return ZoneConfig(
            id=zid, name=f"Z{zid}",
            building_archetypes=[
                BuildingArchetypeRef(
                    type="residential_heavy", count=10,
                    total_floor_area_m2=10000.0,
                ),
            ],
        )

    scenario = ScenarioModel(
        meta=ScenarioMeta(
            id="test-peak-pipe", name="PeakPipe", created="2026-08-11"
        ),
        spatial=SpatialConfig(
            zones=[_zone("0"), _zone("1")],
            network=NetworkConfig(
                pipes=[
                    PipeDef(
                        from_zone="0", to_zone="1",
                        # 2026-08-21：短管（10m）+ 小口径（DN100）使传输时滞
                        # τ = L·ρ·A·c·ΔT / Q ≪ 0.1h 门槛——pipe_dynamics 工厂
                        # no-op（pipe_delay_steps=None）。原 1000m×DN500 在
                        # 0.668 MW 低负荷下 τ ≈ 11h → zone 1 首 11 小时无热源
                        # （C17 禁新建源出力 + 延迟未到达）→ 热平衡硬不可行。
                        length_m=10.0, diameter_mm=100.0,
                        is_existing=False,
                    ),
                ],
            ),
            heat_source_sites=[],
        ),
        temporal=TemporalConfig(
            heating_season=HeatingSeason(start="12-01", end="02-28"),
            n_typical_days=5,
        ),
        comfort=ComfortConfig(T_min=18.0, T_max=22.0),
        economic=EconomicParams(
            discount_rate=0.05,
            fuel_prices=FuelPrices(
                natural_gas_CNY_per_MWh=300.0,
                biomass_CNY_per_MWh=200.0,
                coal_CNY_per_MWh=150.0,
            ),
            electricity_price_CNY_per_MWh=600.0,
            grid_emission_factor_tCO2_per_MWh=0.57,
        ),
        network_params=NetworkParams(
            heating_curve=HeatingCurve(
                T_sup_high=55.0, T_amb_high=20.0,
                T_sup_low=55.0, T_amb_low=-20.0,
            ),
        ),
        technologies=TechnologyConfig(
            sources={
                "biomass_boiler": {
                    "enabled": True, "is_existing": False, "overrides": {},
                }
            },
            storage={},
        ),
        optimization=OptimizationConfig(cooling_demand=False),
        legacy_network=LegacyNetworkConfig(
            pipes=[
                LegacyPipeDef(
                    from_zone="0", to_zone="1",
                    length_m=100.0, diameter_mm=400.0, max_capacity_mw=50.0,
                ),
            ],
            max_heat_transfer_mw=100.0,
            supply_temp_c=75.0,
            per_zone_remaining_capacity_mw=[1e9, 0.0],
        ),
    )
    path = tmp_path / "peak_pipe.json"
    path.write_text(
        json.dumps(json.loads(scenario.model_dump_json(by_alias=True))),
        encoding="utf-8",
    )
    return path


def _spiked_peak_day(
    peak_day: ModelInput, zone_ids: list[str], factor: float = 2.0
) -> ModelInput:
    """峰值日 zone 1 需求 spike——让峰值流量下限真实绑定（评审 F2/F3）。

    zone 1 无自有出力（C17 ``per_zone_remaining_capacity_mw=[1e9, 0.0]``
    禁新建源出力）——其全部需求经管段输送：峰值日 zone 1 需求 ×factor
    后逐管流量确定性地越过典型日 w_p（DN100 档顶）→ ``peak_flow_floor``
    真实绑定。zone 0 容量（C1b 1.05× 全季峰值 + 典型日跨区输送）仍覆盖
    spiked 峰值日 → ②峰值日辅助 LP 保持可行。``factor`` 上限由该容量
    余量决定（2026-08-16 P1-1 通风 /3600 后需求减半：×2 流量 1.27 MW <
    典型日 w_p 1.39 MW 不再绑定——×2.5（1.60 MW）恢复绑定；×3 起辅助
    LP infeasible）。
    """
    z1 = zone_ids.index("1")
    demand = np.array(peak_day.demand, dtype=float).copy()
    demand[:, z1] *= factor
    return dataclasses.replace(peak_day, demand=demand)


class TestSolveInvestmentPipeline:
    """run_scenario_pipeline → solve_investment 全链路（Task 4 调用点接线）。"""

    def test_pipeline_peak_day_feeds_solve_investment(self, tmp_path) -> None:
        """管线装配的峰值日 ModelInput → 统一入口：optimal + 报告非 None。

        峰值日 zone 1 需求 spike ×2（评审 F2：平滑天气下地板惰性——峰值
        日 ≈ 典型日，旧断言即使地板完全惰性也通过）→ 地板**真实绑定**：
        spike 后峰值日流量（~2.56 MW）越过典型日 w_p（1.388 MW），③
        重解 w_p 必须贴峰值日流量下限。
        """
        from thermanexus.data.pipeline import run_scenario_pipeline
        from thermanexus.optimization.investment import solve_investment

        pipeline = run_scenario_pipeline(
            "test-peak-pipe", scenario_path=_scenario_json(tmp_path),
            n_typical_days=5,
        )
        pdi = pipeline.peak_day_model_input
        assert pdi is not None
        assert pdi.n_timesteps == 24
        # 2026-08-16 P1-1 通风 /3600 后需求减半——×2 spike 流量（1.27 MW）
        # 不再越过典型日 w_p（1.39 MW）→ ×2.5（1.60 MW）恢复真实绑定
        spiked = _spiked_peak_day(
            pdi, pipeline.model_input.zone_ids, factor=2.5
        )

        result, model = solve_investment(
            pipeline.config, pipeline.model_input,
            peak_day_model_input=spiked,
            solver_timeout_s=60,
            return_model=True,
        )
        assert result.status == "optimal"
        # ② 成功后报告必非 None（solve_investment 契约）。
        report = result.pipe_peak_flow_report
        assert report is not None
        assert report["w_p_peak_mw"] != {}
        # ①/③ P 对齐：报告逐管键与最终模型 P 索引一致（KeyError 即此暴露）。
        assert {int(k) for k in report["w_p_peak_mw"]} == {
            int(p) for p in model.P
        }
        # 流量的确定性非零：C17 禁 zone 1 新建源出力（x_out 恒 0）→
        # 跨 zone 需求全部经管段输送——峰值流量为 zone 1 峰值小时需求，
        # 与求解器退化解耦。
        from thermanexus.optimization.solver import extract_dispatch

        dr = extract_dispatch(model)
        assert max(dr.dispatch.get("biomass_boiler", {}).get("1", [0.0])) == 0.0
        assert all(v > 0.0 for v in report["w_p_peak_mw"].values())
        # 地板绑定（spike 后峰值日流量 > 典型日 w_p）：③ 重解 w_p 贴
        # 峰值日流量下限（w_p == peak_flow_param——评审 F3 断言形态）。
        for p in model.P:
            peak = report["w_p_peak_mw"][str(p)]
            assert pyo.value(model.w_p[p]) == pytest.approx(peak, rel=1e-6)

    def test_epsilon_constraint_peak_floor_genuinely_binds(
        self, tmp_path,
    ) -> None:
        """run_epsilon_constraint + 峰值日下限：地板真实绑定（评审 F3）。

        平滑合成天气下峰值日 ≈ 典型日 → 地板惰性（峰值日流量 < 典型日
        w_p，带/不带地板成本逐位相同——旧集成测试不捕此回归）。本测试
        spike 峰值日 zone 1 需求 ×2（C17 禁 zone 1 新建源出力——全部需求
        经管段输送）→ 峰值日逐管流量 ~2.56 MW 越过 DN100 档（w_1=1.388
        MW）→ 地板**真实绑定**。断言：

        1) 前沿最便宜端点（r_cmin，成本最低不可支配淘汰）成本**严格高于**
           无下限基线——F1 回归哨兵：修复前 r_cmin 为挂下限前解（成本与
           基线相同），本断言失败；
        2) 同 spike 下 solve_investment ③ 重解 w_p 贴峰值日流量下限
           （``w_p == peak_flow_param`` 机制核验）。
        """
        from thermanexus.data.pipeline import run_scenario_pipeline
        from thermanexus.optimization.investment import solve_investment
        from thermanexus.optimization.pareto import run_epsilon_constraint

        pipeline = run_scenario_pipeline(
            "test-peak-pipe", scenario_path=_scenario_json(tmp_path),
            n_typical_days=5,
        )
        pdi = pipeline.peak_day_model_input
        assert pdi is not None
        # 2026-08-16 P1-1 通风 /3600 后需求减半——×2 spike 流量（1.27 MW）
        # 不再越过典型日 w_p（1.39 MW）→ ×2.5（1.60 MW）恢复真实绑定
        spiked = _spiked_peak_day(
            pdi, pipeline.model_input.zone_ids, factor=2.5
        )

        # 同一模型输入，仅峰值日下限注入与否不同——成本差只可能来自地板。
        frontier_floor = run_epsilon_constraint(
            pipeline.config, pipeline.model_input,
            n_points=4, solver_timeout_s=120,
            peak_day_model_input=spiked,
        )
        frontier_base = run_epsilon_constraint(
            pipeline.config, pipeline.model_input,
            n_points=4, solver_timeout_s=120,
            peak_day_model_input=None,
        )
        cost_floor = min(r.dual_values["_cost"] for r in frontier_floor)
        cost_base = min(r.dual_values["_cost"] for r in frontier_base)
        # 地板绑定 → 最便宜端点成本严格上升（F1 回归哨兵）。
        assert cost_floor > cost_base

        # 机制核验：同 spike 下 ③ 重解 w_p 贴峰值日流量下限。
        result, model = solve_investment(
            pipeline.config, pipeline.model_input,
            peak_day_model_input=spiked,
            solver_timeout_s=60,
            return_model=True,
        )
        assert result.status == "optimal"
        assert result.pipe_peak_flow_report is not None
        for p in model.P:
            peak = result.pipe_peak_flow_report["w_p_peak_mw"][str(p)]
            assert pyo.value(model.w_p[p]) == pytest.approx(peak, rel=1e-6)

    def test_peak_day_none_keeps_legacy_report_none(self, tmp_path) -> None:
        """peak_day_model_input=None → 仅 ①，报告保持 None（向后兼容契约）。"""
        from thermanexus.data.pipeline import run_scenario_pipeline
        from thermanexus.optimization.investment import solve_investment

        pipeline = run_scenario_pipeline(
            "test-peak-pipe", scenario_path=_scenario_json(tmp_path),
            n_typical_days=5,
        )
        result = solve_investment(
            pipeline.config, pipeline.model_input,
            peak_day_model_input=None,
            solver_timeout_s=60,
        )
        assert result.status == "optimal"
        assert result.pipe_peak_flow_report is None
