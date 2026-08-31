"""生物质供应链约束（§5B.4）测试。"""

import pyomo.environ as pyo

import thermanexus.optimization.constraints._biomass  # noqa: F401
from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY


def _build_model(with_biomass_cap: bool = True):
    """构建含生物质热源的最小模型。"""
    m = pyo.ConcreteModel("biomass_test")
    m.T = pyo.Set(initialize=list(range(24)))
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["biomass_boiler", "gas_boiler"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.demand = pyo.Param(
        m.T, m.Z,
        initialize={(t, z): 50.0 for t in range(24) for z in ["z1"]},
    )
    if with_biomass_cap:
        m._biomass_caps = {"biomass_boiler": 1000.0}
    return m


class TestBiomassSupply:
    def test_skips_without_caps(self):
        """无生物质 cap 时静默跳过。"""
        m = _build_model(with_biomass_cap=False)
        CONSTRAINT_REGISTRY["biomass_supply"](m, None, None)
        assert not hasattr(m, "biomass_annual_cap")

    def test_creates_annual_cap_constraint(self):
        """有生物质 cap 时创建年度总量约束。"""
        m = _build_model(with_biomass_cap=True)
        CONSTRAINT_REGISTRY["biomass_supply"](m, None, None)
        assert hasattr(m, "biomass_annual_cap")
        assert "biomass_boiler" in m.biomass_annual_cap

    def test_cap_value_correct(self):
        """年度 cap 值正确传递。"""
        m = _build_model(with_biomass_cap=True)
        CONSTRAINT_REGISTRY["biomass_supply"](m, None, None)
        cap_con = m.biomass_annual_cap["biomass_boiler"]
        # body = sum(x_out[t, biomass_boiler, z1] for t in T) <= 1000
        assert cap_con.upper() == 1000.0 or cap_con.ub == 1000.0

    def test_non_biomass_not_constrained(self):
        """非生物质热源不受约束。"""
        m = _build_model(with_biomass_cap=True)
        CONSTRAINT_REGISTRY["biomass_supply"](m, None, None)
        assert "gas_boiler" not in m.biomass_annual_cap
