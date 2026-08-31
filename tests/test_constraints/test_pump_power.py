"""C11 泵耗段移除后的测试（S1 T4，P2-16）。

泵耗不再折算进电力平衡——改为 cost 目标显式泵耗成本项（spec §3.3：
``pump[t] = Σ_p (q⁺+q⁻)·ΔP_p/(ρ·cp·ΔT·η_pump)``），闭式系数由
``constraints/_pipe_cost.py::pipe_pump_power_coef_mw_per_mw`` 提供
（本文件对 C11 的断言：x_grid_import = x_out/η 即平衡，无泵项）。

C11 保留：CHP 发电 + 碳捕集电耗 + 电网交换 + 电网电热源出力折算。
"""

import pyomo.environ as pyo

import thermanexus.optimization.constraints._electric_balance  # noqa: F401
from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY


def _pump_config(H: float = 50.0, eta: float = 0.72,
                 supply_c: float = 75.0, return_c: float = 45.0):
    """Minimal config stub with pump + network temperature params.

    pump_max_head_m / pump_efficiency 字段存在（历史 fixture 语义），
    验证 C11 即使有泵参数也不再折算泵项。
    """
    return type("Cfg", (), {
        "spatial": type("Sp", (), {
            "network": type("Net", (), {
                "pump_max_head_m": H, "pump_efficiency": eta,
            })(),
        })(),
        "network_params": type("NP", (), {
            "supply_temp_C": supply_c, "return_temp_C": return_c,
        })(),
    })()


def _balance_model():
    """Minimal grid-electric model (like test_electric_balance)."""
    m = pyo.ConcreteModel("electric_balance_no_pump_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["air_source_hp"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_grid_import = pyo.Var(m.T, domain=pyo.NonNegativeReals)
    m.x_grid_export = pyo.Var(m.T, domain=pyo.NonNegativeReals)
    m.efficiency = pyo.Param(m.I, initialize={"air_source_hp": 3.0})
    return m


def test_electric_balance_has_no_pump_term():
    """带泵参数的 config 下：x_grid_import = x_out/eta 即平衡（无泵折算）。

    旧口径（C11 泵段）会要求额外 g·H/(cp·ΔT·η_pump)·heat 的电——S1 T4
    移除（P2-16：泵耗进 cost 目标，不在电力平衡折算）。
    """
    cfg = _pump_config()
    m = _balance_model()
    CONSTRAINT_REGISTRY["electric_balance"](m, cfg, None)

    heat_mw = 30.0
    m.x_out[0, "air_source_hp", "z1"].fix(heat_mw)
    m.x_grid_import[0].fix(heat_mw / 3.0)
    m.x_grid_export[0].fix(0.0)
    body = pyo.value(m.electric_balance[0].body)
    assert abs(body) <= 1e-9, f"body={body}, expected 0（无泵项）"

    # 旧口径的泵项会要求额外 ~0.16 MW（30 MW × g·50/(4184·30·0.72)）——
    # 若泵项残留，x_grid_import = heat/eta 会使 balance 失衡
    m.x_grid_import[0].fix(heat_mw / 3.0 + 0.1628)
    body2 = pyo.value(m.electric_balance[0].body)
    assert abs(body2) > 0.1  # 泵项残留则 body 归零——此断言钉死其移除


def test_pump_power_factor_function_removed():
    """pump_power_factor_mw_per_mw 已移除——泵耗系数迁至 _pipe_cost。"""
    import thermanexus.optimization.constraints._electric_balance as eb
    from thermanexus.optimization.constraints._pipe_cost import (
        pipe_pump_power_coef_mw_per_mw,
    )

    assert not hasattr(eb, "pump_power_factor_mw_per_mw")
    assert callable(pipe_pump_power_coef_mw_per_mw)


def test_pump_power_no_pump_without_config():
    """config=None（最小测试模型）行为不变：无泵项、平衡 = 电网源折算。"""
    m = _balance_model()
    CONSTRAINT_REGISTRY["electric_balance"](m, None, None)

    m.x_out[0, "air_source_hp", "z1"].fix(30.0)
    m.x_grid_import[0].fix(10.0)
    m.x_grid_export[0].fix(0.0)
    body = pyo.value(m.electric_balance[0].body)
    assert abs(body) <= 1e-9
