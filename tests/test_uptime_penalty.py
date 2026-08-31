"""P3-A: 验证 uptime_slack 惩罚项已接入目标函数。"""

import pyomo.environ as pyo

import thermanexus.optimization.constraints._min_uptime  # noqa: F401
from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
from thermanexus.optimization.objectives import build_cost_objective


class _MinimalConfig:
    """最小 config 存根。"""

    class _Eco:
        discount_rate = 0.05
        carbon_price_CNY_per_tCO2 = 0.0  # noqa: N815
        grid_emission_factor_tCO2_per_MWh = 0.0  # noqa: N815

    class _TE:
        source_params: dict = {}

    class _Opt:
        dispatch_variation_penalty = 0.0
        uptime_slack_penalty_CNY_per_MWh = 1000.0  # noqa: N815

    economic = _Eco()
    techno_economic = _TE()
    optimization = _Opt()


def _build_model_with_uptime():
    """构建含 min_up_hours > 0 的模型。"""
    m = pyo.ConcreteModel("uptime_test")
    m._config = _MinimalConfig()
    m.T = pyo.Set(initialize=list(range(24)))
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["gas_boiler"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals, bounds=(0, 100))
    m.x_capacity = pyo.Param(m.I, m.Z, initialize=100.0, mutable=True)
    m.demand = pyo.Param(m.T, m.Z, initialize=50.0)
    m.fuel_cost = pyo.Param(m.I, initialize=10.0)
    m.efficiency = pyo.Param(m.I, initialize=0.9)
    m.emission_factor = pyo.Param(m.I, initialize=0.2)
    m.electricity_price = pyo.Param(m.T, initialize=0.5)
    m.min_up_hours = pyo.Param(m.I, initialize=4)
    return m


class TestUptimeSlackPenalty:
    def test_objective_includes_slack_penalty(self):
        """目标函数包含 uptime_slack 惩罚项。"""
        m = _build_model_with_uptime()
        CONSTRAINT_REGISTRY["min_uptime"](m, None, None)
        # Fix x_out so objective evaluation works.
        for t in m.T:
            m.x_out[t, "gas_boiler", "z1"].fix(10.0)
        build_cost_objective(m, _MinimalConfig())
        # Fix slack to 1.0 → objective should include penalty.
        m.uptime_slack.fix(1.0)
        obj_val = pyo.value(m.objective)
        # Penalty = 1000 * 1.0 * (1 source * 1 zone * 24 timesteps) = 24000.
        assert obj_val >= 24000.0

    def test_zero_slack_no_penalty(self):
        """零松弛 = 零惩罚。"""
        m = _build_model_with_uptime()
        CONSTRAINT_REGISTRY["min_uptime"](m, None, None)
        build_cost_objective(m, _MinimalConfig())
        m.uptime_slack.fix(0.0)
        # Fix x_out to small value.
        for t in m.T:
            m.x_out[t, "gas_boiler", "z1"].fix(1.0)
        obj_val = pyo.value(m.objective)
        # No slack penalty, only fuel cost (small).
        assert obj_val < 24000.0

    def test_slack_penalty_reads_config(self):
        """uptime_slack 惩罚系数应从 config.optimization 读取（场景可调）。"""
        m = _build_model_with_uptime()
        CONSTRAINT_REGISTRY["min_uptime"](m, None, None)
        for t in m.T:
            m.x_out[t, "gas_boiler", "z1"].fix(10.0)

        cfg = _MinimalConfig()
        cfg.optimization.uptime_slack_penalty_CNY_per_MWh = 500.0
        build_cost_objective(m, cfg)
        m.uptime_slack.fix(1.0)

        obj_val = pyo.value(m.objective)
        # 惩罚 = 500 × 1.0 × 24 = 12000（而非默认 1000 × 24 = 24000）
        assert obj_val >= 12000.0
        assert obj_val < 24000.0
