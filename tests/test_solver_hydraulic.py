"""S1 T6 反馈环降级后 solver 测试——罚项不存在（回归）+ 符号删除。"""

import importlib

import pyomo.environ as pyo
import pytest

from thermanexus.optimization.solver import solve

_FEEDBACK_SYMBOLS = (
    "solve_with_hydraulic_feedback",
    "_hydraulic_penalty_weight",
    "_build_hydraulic_input",
    "HydraulicIterationFrame",
)


class _MinimalConfig:
    """最小 config 存根，满足 build_cost_objective 对 techno_economic 的访问。"""

    class _Eco:
        discount_rate = 0.05
        # Field names match contracts.ScenarioModel (mixedCase via Pydantic alias).
        carbon_price_CNY_per_tCO2 = 50.0  # noqa: N815
        grid_emission_factor_tCO2_per_MWh = 0.5  # noqa: N815

    class _TE:
        source_params: dict = {}

    economic = _Eco()
    techno_economic = _TE()


def _build_simple_model() -> pyo.ConcreteModel:
    """构建可求解的简单 LP 模型（成本目标无约束 → x_out 全 0）。"""
    m = pyo.ConcreteModel("simple")
    m._config = _MinimalConfig()
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["src1"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals, bounds=(0, 100))
    m.demand = pyo.Param(
        m.T, m.Z,
        initialize={(t, z): 50.0 for t in [0, 1] for z in ["z1"]},
    )
    m.fuel_cost = pyo.Param(m.I, initialize={"src1": 10.0})
    m.electricity_price = pyo.Param(m.T, initialize={0: 0.5, 1: 0.5})
    m.objective = pyo.Objective(
        expr=sum(m.x_out[t, i, z] for t in m.T for i in m.I for z in m.Z),
        sense=pyo.minimize,
    )
    return m


class TestFeedbackRemoved:
    """T6 删除清单：反馈环专用符号全部不存在。"""

    def test_feedback_symbols_deleted(self):
        import thermanexus.optimization.solver as solver_mod

        for name in _FEEDBACK_SYMBOLS:
            assert not hasattr(solver_mod, name), f"{name} 应已删除"

    def test_velocity_soft_constraint_factory_deleted(self):
        """_network.py 软约束工厂随反馈环删除（模块整体移除）。"""
        with pytest.raises(ImportError):
            importlib.import_module(
                "thermanexus.optimization.constraints._network",
            )

    def test_no_feedback_symbols_in_solver_sources(self):
        """solver.py 源码不再引用任何反馈环符号。"""
        import inspect

        import thermanexus.optimization.solver as solver_mod

        src = inspect.getsource(solver_mod)
        for name in _FEEDBACK_SYMBOLS + ("slack_velocity", "_hydraulic_penalty"):
            assert name not in src, f"solver.py 残留引用: {name}"


class TestNoPenaltyRegression:
    """回归（T5 implementer 交接）：solve() cost 目标不得残留 penalty 死项。

    若 ``_hydraulic_penalty * slack_velocity`` 死项残留，即使模型未走反馈
    环，只要对象上带有这两个属性（历史模型对象），cost 目标就会被顶到
    ~1e9·slack 量级——emission/cost 目标残项。
    """

    def test_cost_objective_unaffected_by_leftover_penalty_attrs(self):
        m = _build_simple_model()
        # 模拟历史模型对象上的残留属性（反馈环已删除，solve() 必须忽略）。
        # slack 固定为 1.0——若 penalty 死项残留，目标必被顶到 ~1e9 量级
        # （求解器无法通过置零 slack 规避）。
        m.P = pyo.Set(initialize=[0])
        m._hydraulic_penalty = pyo.Param(mutable=True, initialize=1e9)
        m.slack_velocity = pyo.Var(m.P, domain=pyo.NonNegativeReals)
        m.slack_velocity[0].fix(1.0)

        result = solve(m, objective="cost")

        assert result.status == "optimal"
        assert result.objective is not None
        # 无罚项 → objective = 纯成本（x_out 自由最小化 → 0）
        assert result.objective == pytest.approx(0.0, abs=1e-6)

    def test_emission_objective_unaffected_by_leftover_penalty_attrs(self):
        m = _build_simple_model()
        m.P = pyo.Set(initialize=[0])
        m._hydraulic_penalty = pyo.Param(mutable=True, initialize=1e9)
        m.slack_velocity = pyo.Var(m.P, domain=pyo.NonNegativeReals)
        m.slack_velocity[0].fix(1.0)

        result = solve(m, objective="emission")

        assert result.status == "optimal"
        assert result.objective is not None
        assert result.objective < 1e6
