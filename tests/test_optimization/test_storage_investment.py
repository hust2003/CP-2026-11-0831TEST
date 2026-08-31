"""S6 T2 —— 投资层储热容量决策测试。

x_new_storage(s,z) 容量变量 + CAPEX 目标（capex_CNY_per_kWh × 1000 ×
_crf，P2-1 换算钉死）+ SOC 上限 + 目录容量上限 + c_rate 功率约束。
"""

import numpy as np
import pyomo.environ as pyo
import pytest

from contracts import ModelInput, StorageParams, TechnoEconomicConfig
from tests.test_investment import DummyConfig


def _config() -> DummyConfig:
    zone_ids = ["z1"]
    source_ids = ["gas_boiler"]
    storage_ids = ["water_tank", "pit_storage"]
    config = DummyConfig(zone_ids, source_ids, storage_ids)
    config.techno_economic = TechnoEconomicConfig(
        storage_params={
            "water_tank": StorageParams(
                name="water_tank",
                capex_CNY_per_kWh=50.0,
                rte=0.88,
                self_discharge_rate_per_h=0.002,
                capacity_MWh=500.0,
                c_rate=0.3,
            ),
            "pit_storage": StorageParams(
                name="pit_storage",
                capex_CNY_per_kWh=30.0,
                rte=0.7,
                self_discharge_rate_per_h=0.0004,
                capacity_MWh=2000.0,
                c_rate=0.1,
                lifetime_years=30,
            ),
        }
    )
    return config


def _model_input(n_t: int = 24) -> ModelInput:
    return ModelInput(
        demand=np.ones((n_t, 1)) * 100.0,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=["z1"],
        source_ids=["gas_boiler"],
        storage_ids=["water_tank", "pit_storage"],
        timesteps=list(range(n_t)),
    )


def test_storage_capacity_variable_in_investment():
    """投资 LP 含 x_new_storage 变量；CAPEX 单位换算钉死：
    ann = capex_CNY_per_kWh × 1000 × _crf(discount_rate, lifetime_years)。"""
    from thermanexus.optimization._base_model import _crf
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.objectives import (
        _storage_capex_annualised,
        build_cost_objective,
    )

    config = _config()
    model = build_investment_model(config, _model_input())
    assert hasattr(model, "x_new_storage")

    # P2-1 pinned conversion: CNY/kWh -> CNY/MWh requires ×1000.
    ann = _storage_capex_annualised(config)
    assert ann["water_tank"] == pytest.approx(
        50.0 * 1000.0 * _crf(0.05, 20)
    )
    assert ann["pit_storage"] == pytest.approx(
        30.0 * 1000.0 * _crf(0.05, 30)
    )
    # Regression pin: without ×1000 the ann would be 1000× smaller.
    assert ann["water_tank"] > 50.0 * _crf(0.05, 20) * 500.0

    # Evaluate the cost objective at a fixed point: zero dispatch means
    # the only non-zero term is the storage CAPEX.
    build_cost_objective(model, config)
    for t in model.T:
        model.x_out[t, "gas_boiler", "z1"].fix(0.0)
        for s in model.S:
            model.x_charge[t, s, "z1"].fix(0.0)
            model.x_discharge[t, s, "z1"].fix(0.0)
            model.x_soc[t, s, "z1"].fix(0.0)
    model.x_new["gas_boiler", "z1"].fix(0.0)
    model.x_new_storage["water_tank", "z1"].fix(100.0)
    model.x_new_storage["pit_storage", "z1"].fix(0.0)

    cost = pyo.value(model.cost_expr)
    assert cost == pytest.approx(100.0 * ann["water_tank"])


def test_soc_bounded_by_invested_capacity():
    """x_soc[t,s,z] <= x_new_storage(s,z) —— 投资 LP 内 SOC 上限绑定容量决策。"""
    from thermanexus.optimization.investment import build_investment_model

    model = build_investment_model(_config(), _model_input(n_t=4))
    model.x_new_storage["water_tank", "z1"].fix(200.0)
    model.x_soc[0, "water_tank", "z1"].fix(300.0)
    body = pyo.value(model.soc_upper[0, "water_tank", "z1"].body)
    # 300 > 200 —— 若绑定的是静态 storage_cap(500) 则 body 为负，测试失败
    assert body == pytest.approx(100.0)


def test_crate_limits_charge_and_discharge():
    """c_rate 功率约束：x_charge/x_discharge <= c_rate(s) × x_new_storage。
    pit c_rate=0.1 → 2000 MWh 池每小时至多充/放 200 MW（一小时不能放空整池）。"""
    from thermanexus.optimization.investment import build_investment_model

    model = build_investment_model(_config(), _model_input(n_t=4))
    model.x_new_storage["pit_storage", "z1"].fix(2000.0)
    model.x_discharge[0, "pit_storage", "z1"].fix(300.0)
    body = pyo.value(model.storage_c_rate_discharge[0, "pit_storage", "z1"].body)
    assert body == pytest.approx(300.0 - 0.1 * 2000.0)

    model.x_charge[1, "pit_storage", "z1"].fix(250.0)
    body = pyo.value(model.storage_c_rate_charge[1, "pit_storage", "z1"].body)
    assert body == pytest.approx(250.0 - 0.1 * 2000.0)

    # water_tank c_rate=0.3
    model.x_new_storage["water_tank", "z1"].fix(500.0)
    model.x_discharge[2, "water_tank", "z1"].fix(151.0)
    body = pyo.value(model.storage_c_rate_discharge[2, "water_tank", "z1"].body)
    assert body == pytest.approx(151.0 - 0.3 * 500.0)


def test_capacity_upper_bound_from_catalogue():
    """x_new_storage <= catalogue capacity_MWh（场景覆盖参数化；pit 2000 MWh
    上限对跨季叙事可能绑死——实际取值与敏感性记录在 S6 报告）。"""
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.solver import solve

    config = _config()
    model = build_investment_model(config, _model_input())
    assert pyo.value(model.x_new_storage["water_tank", "z1"].ub) == pytest.approx(500.0)
    assert pyo.value(model.x_new_storage["pit_storage", "z1"].ub) == pytest.approx(2000.0)

    result = solve(model, objective="cost", solver_timeout_s=60)
    assert result.status == "optimal", f"Got status: {result.status}"
    for s in model.S:
        for z in model.Z:
            val = pyo.value(model.x_new_storage[s, z], exception=False) or 0.0
            ub = pyo.value(model.x_new_storage[s, z].ub)
            assert val <= ub + 1e-6


def test_capacity_override_wiring_from_scenario():
    """P2-2 场景覆盖接线（2026-08-07 审查修复）：``technologies.storage[s]
    .overrides["capacity_MWh"]`` 覆盖 catalogue 目录上限——与 source 侧
    ``max_capacity_mw`` 覆盖同模式（override 优先、缺省回退 catalogue）。

    修复前投资 LP 只读 catalogue ``capacity_MWh``，场景 overrides 全库
    无处消费——S6 报告 §5"场景 JSON 覆盖 catalogue capacity_MWh 即生效"
    的表述在接线前不成立。
    """
    from thermanexus.optimization.investment import build_investment_model

    config = _config()
    assert pyo.value(
        build_investment_model(config, _model_input()).x_new_storage[
            "pit_storage", "z1"
        ].ub
    ) == pytest.approx(2000.0)

    # 场景 overrides 覆盖 pit 上限（4000 > catalogue 2000）
    config.technologies.storage["pit_storage"].overrides = {"capacity_MWh": 4000.0}
    model = build_investment_model(config, _model_input())
    assert pyo.value(
        model.x_new_storage["pit_storage", "z1"].ub
    ) == pytest.approx(4000.0)
    assert pyo.value(model.max_storage_capacity["pit_storage"]) == pytest.approx(
        4000.0
    )
    # 未覆盖的 water_tank 仍回退 catalogue 上限
    assert pyo.value(
        model.x_new_storage["water_tank", "z1"].ub
    ) == pytest.approx(500.0)

    # 覆盖值生效于求解：x_new_storage ≤ 覆盖上限
    from thermanexus.optimization.solver import solve

    result = solve(model, objective="cost", solver_timeout_s=60)
    assert result.status == "optimal", f"Got status: {result.status}"
    for s in model.S:
        for z in model.Z:
            val = pyo.value(model.x_new_storage[s, z], exception=False) or 0.0
            ub = pyo.value(model.x_new_storage[s, z].ub)
            assert val <= ub + 1e-6


def test_operation_lp_fixed_storage_capacity():
    """运行 LP 用固定容量：storage_capacities 传入后 storage_cap / soc_upper /
    c_rate 约束重建到投资容量（而非目录静态值）。"""
    from thermanexus.optimization.operation import build_operation_model

    capacities = {"gas_boiler": {"z1": 100.0}}
    storage_capacities = {"pit_storage": {"z1": 1200.0}}
    model = build_operation_model(
        _config(), _model_input(n_t=4), capacities,
        storage_capacities=storage_capacities,
    )
    assert pyo.value(model.storage_cap["pit_storage", "z1"]) == pytest.approx(1200.0)
    # 未投资的储热技术容量 = 0（固定容量语义：投资 LP 未建 → 运行 LP 无容量）
    assert pyo.value(model.storage_cap["water_tank", "z1"]) == pytest.approx(0.0)

    # soc_upper rebuilt against the fixed capacity (500 catalogue would pass)
    model.x_soc[0, "pit_storage", "z1"].fix(1300.0)
    assert pyo.value(model.soc_upper[0, "pit_storage", "z1"].upper) == pytest.approx(1200.0)
    assert pyo.value(model.soc_upper[0, "pit_storage", "z1"].body) == pytest.approx(1300.0)

    # c_rate rebuilt against the fixed capacity: 0.1 × 1200 = 120
    model.x_discharge[1, "pit_storage", "z1"].fix(200.0)
    assert pyo.value(
        model.storage_c_rate_discharge[1, "pit_storage", "z1"].body
    ) == pytest.approx(200.0)
    assert pyo.value(
        model.storage_c_rate_discharge[1, "pit_storage", "z1"].upper
    ) == pytest.approx(120.0)


def test_operation_lp_initial_soc_pin():
    """运行 LP 可钉初始 SOC（投资 LP 循环稳态季初 SOC 传入）——首时步
    x_soc 必须等于给定值，不能免费置满。"""
    from thermanexus.optimization.operation import build_operation_model
    from thermanexus.optimization.solver import solve

    capacities = {"gas_boiler": {"z1": 100.0}}
    model = build_operation_model(
        _config(), _model_input(n_t=4), capacities,
        initial_soc={"pit_storage": {"z1": 500.0}},
    )
    assert hasattr(model, "soc_init_pin")
    result = solve(model, objective="cost", solver_timeout_s=60)
    assert result.status == "optimal", f"Got status: {result.status}"
    assert pyo.value(model.x_soc[0, "pit_storage", "z1"]) == pytest.approx(500.0)
