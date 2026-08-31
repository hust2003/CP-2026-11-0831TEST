"""peak_flow_floor 工厂测试——w_p 全季峰值流量下限（I-1 治本，spec 2026-08-11）。

spec §2.1：``solve_investment`` 第 ③ 步把全季峰值日流量（峰值日辅助 LP
提取的逐管 q⁺+q⁻ 峰值）注入 ``peak_flow_param[p]``，本工厂追加::

    w_p[p] >= peak_flow_param[p]      ∀p

与 ``_pipe_flow`` 的 ``w_p ≥ q⁺+q⁻`` 同式并存（max 语义）；无参数注入
（旧调用方/测试）零影响。组件名避开 ``_pipe_flow.py:141`` 已占用的
``pipe_peak_flow``。
"""

import numpy as np
import pyomo.environ as pyo
import pytest

from contracts import ModelInput
from thermanexus.optimization._base_model import _build_base_model
from thermanexus.optimization.constraints import (
    CONSTRAINT_REGISTRY,
    INVESTMENT_CONSTRAINTS,
)


class _Pipe:
    """最小 PipeDef 存根（与 contracts.PipeDef 字段对齐；test_pipe_flow 同款）。"""

    def __init__(
        self,
        from_zone: str,
        to_zone: str,
        length_m: float = 1000.0,
        diameter_mm: float = 500.0,
        is_existing: bool = False,
    ):
        self.from_zone = from_zone
        self.to_zone = to_zone
        self.length_m = length_m
        self.diameter_mm = diameter_mm
        self.is_existing = is_existing


class _DummyConfig:
    """含管段的极小 Config——_build_base_model 构建条件齐备（test_pipe_flow 同款）。"""

    def __init__(self, pipes: list[_Pipe]):
        self.spatial = type(
            "Sp",
            (),
            {
                "zones": [type("Z", (), {"id": z})() for z in ("z1", "z2")],
                "network": type("Net", (), {"pipes": pipes})(),
                "heat_source_sites": [],
            },
        )()
        self.comfort = type("C", (), {"T_min": 18, "T_max": 22})()
        self.network_params = type(
            "NP",
            (),
            {
                "heat_loss_coefficient_W_per_mK_default": 0.6,
                "supply_temp_C": 110,
                "return_temp_C": 45,
                "ground_temp_C": 10,
                "return_temp_min_C": 45,
                "return_temp_max_C": 60,
                "temp_drop_degC_per_km": 5.0,
                "emission_type": "radiator",
                "heating_curve": None,
            },
        )()
        self.economic = type(
            "E",
            (),
            {
                "discount_rate": 0.05,
                "electricity_price_CNY_per_MWh": 650,
                "fuel_prices": type(
                    "F",
                    (),
                    {
                        "coal_CNY_per_MWh": 120,
                        "natural_gas_CNY_per_MWh": 200,
                        "biomass_CNY_per_MWh": 150,
                    },
                )(),
            },
        )()
        self.techno_economic = None


class TestPeakFlowFloor:
    """w_p[p] ≥ peak_flow_param[p]；无参数注入 → no-op（向后兼容）。"""

    def _build(self, with_param: bool, n_pipes: int = 2) -> pyo.ConcreteModel:
        config = _DummyConfig([_Pipe("z1", "z2") for _ in range(n_pipes)])
        mi = ModelInput(
            demand=np.ones((2, 2)) * 100.0,
            T_ambient=np.full(2, -5.0),
            solar_irradiance=np.zeros(2),
            electricity_price=np.full(2, 650.0),
            zone_ids=["z1", "z2"],
            source_ids=["gas_boiler"],
            storage_ids=[],
            timesteps=[0, 1],
        )
        model = _build_base_model(config, mi, ["pipe_flow", "peak_flow_floor"])
        if with_param:
            # solve_investment 第 ③ 步的注入模式：构建后挂 Param + 重放工厂。
            # 与 investment.py 对 capacity_limit/peak_demand 的重建不同——后者
            # 在 add_investment_variables 固定钩子内由 build_investment_model
            # 机械执行；本工厂重放是调用方手动责任（构建期 dispatch 时无参
            # 必然 no-op），须恰好一次，无机制强制。
            model.peak_flow_param = pyo.Param(
                model.P, initialize=dict.fromkeys(model.P, 500.0)
            )
            CONSTRAINT_REGISTRY["peak_flow_floor"](model, config, mi)
        return model

    def test_registered_in_investment_constraints(self) -> None:
        """注册进 INVESTMENT_CONSTRAINTS（投资 LP 调度）+ CONSTRAINT_REGISTRY。"""
        assert "peak_flow_floor" in INVESTMENT_CONSTRAINTS
        assert "peak_flow_floor" in CONSTRAINT_REGISTRY

    def test_floor_binds(self) -> None:
        """注入 peak_flow_param=500 → w_p[p] 下限 500；低于违约、等于满足。"""
        model = self._build(with_param=True)
        assert hasattr(model, "peak_flow_floor_constr")
        assert len(model.peak_flow_floor_constr) == len(model.P)
        for p in model.P:
            assert pyo.value(
                model.peak_flow_floor_constr[p].lower
            ) == pytest.approx(500.0)

        model.w_p[0].fix(499.0)
        violation = (
            pyo.value(model.peak_flow_floor_constr[0].body)
            - pyo.value(model.peak_flow_floor_constr[0].lower)
        )
        assert violation < -1e-9, f"w_p=499 应违约，violation={violation}"

        model.w_p[0].fix(500.0)
        violation = (
            pyo.value(model.peak_flow_floor_constr[0].body)
            - pyo.value(model.peak_flow_floor_constr[0].lower)
        )
        assert violation >= -1e-9, f"w_p=500 恰在界上，violation={violation}"

    def test_floor_coexists_with_pipe_flow_binding(self) -> None:
        """与 pipe_flow 的 w_p ≥ q⁺+q⁻ 并存：q 峰更高时由 q 绑定、下限仍挂。"""
        model = self._build(with_param=True)
        assert hasattr(model, "pipe_peak_flow")  # pipe_flow 峰值绑定在场
        model.q_plus[0, 0].fix(600.0)
        model.q_minus[0, 0].fix(0.0)
        # pipe_peak_flow 归一化为 body = q⁺+q⁻−w_p ≤ 0（LHS 单变量折叠）
        model.w_p[0].fix(600.0)
        assert pyo.value(model.pipe_peak_flow[0, 0].body) <= 1e-9
        model.w_p[0].fix(599.0)  # 低于 q 峰 → q 绑定违约（body > 0）
        assert pyo.value(model.pipe_peak_flow[0, 0].body) > 1e-9
        # 下限独立仍挂：floor 要求 w_p ≥ 500
        assert pyo.value(model.peak_flow_floor_constr[0].lower) == pytest.approx(500.0)

    def test_no_param_noop(self) -> None:
        """无参数注入（旧调用方/测试）→ 不建约束、不建 param。"""
        model = self._build(with_param=False)
        assert not hasattr(model, "peak_flow_floor_constr")
        assert not hasattr(model, "peak_flow_param")

    def test_empty_p_noop(self) -> None:
        """P 空（单 zone 退化）→ no-op。"""
        model = self._build(with_param=True, n_pipes=0)
        assert not hasattr(model, "peak_flow_floor_constr")
