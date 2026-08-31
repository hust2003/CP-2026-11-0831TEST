"""peak_temp_capacity 工厂测试——极端冷日可行源容量下限（spec 2026-08-11）。

温度分级容量兜底（I-1 根因治本）：::

    Σ_{i ∈ I: t_max[i] ≥ t_req_peak, i ∉ 制冷门控} x_cap[i,z]
        ≥ peak_demand_mw[z] × margin      ∀z

``t_req_peak``（全季最冷日所需供水温度）注入时激活；None → no-op
（向后兼容）。源可行掩码按 ``source_t_max``（grade 由命名推断——
coal→high 120 / biomass→medium 75 / electric→low 55）；溴化锂等制冷
门控源排除（``_cooling_gated_sources``）。约束经
``add_investment_variables`` 重建到 x_new（非 1e9 惰性）。
"""

import numpy as np
import pyomo.environ as pyo
import pytest

import thermanexus.optimization.constraints._peak_temp_capacity  # noqa: F401
from contracts import ModelInput
from tests.test_investment import DummyConfig
from thermanexus.optimization.constraints import (
    CONSTRAINT_REGISTRY,
    INVESTMENT_CONSTRAINTS,
)
from thermanexus.optimization.investment import build_investment_model

# 源温度级（grade_temp_map 默认：high 120 / medium 75 / low 55）——
# _base_model 的 _source_grade 按命名推断，无需手动配置。
_SOURCES = ["coal_chp", "biomass_boiler", "electric_boiler"]
_GATED_SOURCE = "absorption_chiller"  # 制冷门控（cooling_mask 注入时）


class TestPeakTempCapacity:
    """Σ_{可行} x_cap ≥ peak_demand_mw × margin；t_req_peak=None → no-op。"""

    def _build(self, t_req_peak, with_gated_source: bool = False):
        """1 zone + 多源（high/medium/low 级）投资模型。

        t_req_peak=82.7 → 仅 coal_chp（120）可行；60 → coal + biomass +
        absorption_chiller（75）可行、electric_boiler（55）不可行。
        """
        zone_ids = ["z1"]
        source_ids = list(_SOURCES)
        cooling_mask = None
        if with_gated_source:
            source_ids.append(_GATED_SOURCE)
            cooling_mask = np.zeros(2, dtype=float)  # 供热季：全 0 门控
        config = DummyConfig(zone_ids, source_ids, [])
        mi = ModelInput(
            demand=np.ones((2, len(zone_ids))) * 100.0,
            T_ambient=np.full(2, -5.0),
            solar_irradiance=np.zeros(2),
            electricity_price=np.full(2, 650.0),
            zone_ids=zone_ids,
            source_ids=source_ids,
            storage_ids=[],
            timesteps=[0, 1],
            peak_demand_mw=np.array([200.0]),
            t_req_peak=t_req_peak,
            cooling_mask=cooling_mask,
        )
        return build_investment_model(config, mi)

    def _violation(self, model, z: str = "z1") -> float:
        """有界方向违约量——≥约束 body−lower <0 违约；≤约束（空可行集
        Constraint.Infeasible 表示为 body=1 ≤ upper=0）body−upper >0 违约。"""
        con = model.peak_temp_capacity_constr[z]
        body = pyo.value(con.body)
        if con.has_lb():
            return body - pyo.value(con.lower)
        return body - pyo.value(con.upper)

    def test_registered_in_investment_constraints(self) -> None:
        """注册进 INVESTMENT_CONSTRAINTS（投资 LP 调度）+ CONSTRAINT_REGISTRY。"""
        assert "peak_temp_capacity" in INVESTMENT_CONSTRAINTS
        assert "peak_temp_capacity" in CONSTRAINT_REGISTRY

    def test_floor_binds_high_temp(self) -> None:
        """t_req_peak=82.7 → 仅 high 级计入；medium/low 不计入且约束绑定。"""
        model = self._build(t_req_peak=82.7)
        assert hasattr(model, "peak_temp_capacity_constr")
        # target = 200 × 1.05（默认 margin）
        assert pyo.value(
            model.peak_temp_capacity_target["z1"]
        ) == pytest.approx(210.0)

        # medium/low 容量再大也不计入——body 只含 coal_chp 的 100
        model.x_new["coal_chp", "z1"].fix(100.0)
        model.x_new["biomass_boiler", "z1"].fix(1000.0)
        model.x_new["electric_boiler", "z1"].fix(1000.0)
        assert self._violation(model) < -1e-9, (
            "低温源容量不应计入可行和——body 应仅为 high 级容量"
        )

        # 补足 high 级 → 恰在界上
        model.x_new["coal_chp", "z1"].fix(210.0)
        assert self._violation(model) >= -1e-9

    def test_no_req_noop(self) -> None:
        """t_req_peak=None（旧调用方/MPC/运行 LP）→ 不建约束、不建 target。"""
        model = self._build(t_req_peak=None)
        assert not hasattr(model, "peak_temp_capacity_constr")
        assert not hasattr(model, "peak_temp_capacity_target")

    def test_gated_sources_excluded(self) -> None:
        """absorption_chiller（制冷门控）不计入容量和（幻影容量排除）。"""
        model = self._build(t_req_peak=60.0, with_gated_source=True)
        assert hasattr(model, "peak_temp_capacity_constr")
        # t_req_peak=60 → 可行 = coal(120) + biomass(75) + chiller(75)；
        # electric_boiler(55) 不可行。门控排除 chiller → body = coal + biomass。
        assert model._cooling_gated_sources == frozenset({_GATED_SOURCE})

        # coal + biomass 恰为 target=210 → 满足；chiller 容量 1000 不计入
        model.x_new["coal_chp", "z1"].fix(140.0)
        model.x_new["biomass_boiler", "z1"].fix(70.0)
        model.x_new[_GATED_SOURCE, "z1"].fix(1000.0)
        assert self._violation(model) >= -1e-9
        # 若 chiller 被计入，body 应为 1210——验证 body 恰为 210
        assert pyo.value(
            model.peak_temp_capacity_constr["z1"].body
        ) == pytest.approx(210.0)

    def test_rebuilt_against_x_new(self) -> None:
        """经 add_investment_variables 重建后约束引用 x_new（非 1e9 惰性）。"""
        model = self._build(t_req_peak=82.7)
        assert hasattr(model, "x_new")
        # x_capacity 默认 1e9——若约束仍引用它，固定 x_new 再低也不会违约
        model.x_new["coal_chp", "z1"].fix(50.0)
        model.x_new["biomass_boiler", "z1"].fix(1000.0)
        model.x_new["electric_boiler", "z1"].fix(1000.0)
        assert self._violation(model) < -1e-9, (
            "peak_temp_capacity 应绑定 x_new（重建）而非惰性 x_capacity"
        )

    def test_empty_feasible_set_diagnostics(self) -> None:
        """t_req_peak > max t_max → 可行集空，约束 0 ≥ target 必违约（正确
        infeasible）；诊断属性记录 t_req_peak vs 逐源 t_max（spec §4——
        明确诊断而非裸 infeasible）。"""
        model = self._build(t_req_peak=130.0)  # > max 120
        assert hasattr(model, "peak_temp_capacity_constr")
        diag = model._peak_temp_capacity_diag
        assert diag["t_req_peak"] == pytest.approx(130.0)
        assert diag["source_t_max"]["coal_chp"] == pytest.approx(120.0)
        assert diag["source_t_max"]["electric_boiler"] == pytest.approx(55.0)
        assert diag["feasible"] == []
        assert diag["empty_feasible_set"] is True
        # Constraint.Infeasible（1 ≤ 0）——模型可构建、求解必 infeasible
        assert self._violation(model) > 1e-9
