"""C6 供水温度可行性约束的测试。"""

import pyomo.environ as pyo
import pytest

from contracts.scenario import HeatingCurve


def test_c6_feasibility_matrix():
    """Supply temp feasibility: x_out <= feasible * cap."""
    m = pyo.ConcreteModel("c6_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp", "air_source_hp"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new["coal_chp", "z1"].fix(100)
    m.x_new["air_source_hp", "z1"].fix(50)

    # feasible[t,i] = 1 if source i can meet supply temp at time t
    m.feasible = pyo.Param(
        m.T, m.I,
        initialize={
            (0, "coal_chp"): 1, (0, "air_source_hp"): 0,
            (1, "coal_chp"): 1, (1, "air_source_hp"): 1,
        },
    )

    import thermanexus.optimization.constraints._supply_temp  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["supply_temp"](m, None, None)

    assert hasattr(m, "supply_temp_feasibility")
    m.x_out[0, "air_source_hp", "z1"].fix(0)  # feasible=0, must be 0
    body = pyo.value(m.supply_temp_feasibility[0, "air_source_hp", "z1"].body)
    # x_out - feasible * cap <= 0 -> 0 - 0*50 = 0
    assert abs(body) <= 1e-9


# ---- HeatingCurve parametrised tests ----

_curve_radiator = HeatingCurve(
    T_amb_low=-15, T_sup_high=95, T_amb_high=20, T_sup_low=30,
)
_curve_floor = HeatingCurve(
    T_amb_low=-15, T_sup_high=55, T_amb_high=20, T_sup_low=15,
)
_curve_fancoil = HeatingCurve(
    T_amb_low=-15, T_sup_high=60, T_amb_high=20, T_sup_low=10,
)


@pytest.mark.parametrize(
    "curve,ambient,expected",
    [
        # Radiator: 30 C at 20 C ambient, 95 C at -15 C ambient
        (_curve_radiator, -15, 95.0),
        (_curve_radiator, -10, 85.71),
        (_curve_radiator, 5, 57.86),
        (_curve_radiator, 20, 30.0),
        (_curve_radiator, 25, 30.0),        # clamp above T_amb_high
        # Floor heating: 15 C at 20 C ambient, 55 C at -15 C ambient
        (_curve_floor, -15, 55.0),
        (_curve_floor, -10, 49.29),
        (_curve_floor, 5, 32.14),
        (_curve_floor, 20, 15.0),
        (_curve_floor, 25, 15.0),           # clamp
        # Fan coil: 10 C at 20 C ambient, 60 C at -15 C ambient
        (_curve_fancoil, -15, 60.0),
        (_curve_fancoil, -10, 52.86),
        (_curve_fancoil, 20, 10.0),
        (_curve_fancoil, 25, 10.0),          # clamp
    ],
)
def test_heating_curve_t_supply(curve, ambient, expected):
    """Linear interpolation correctly clamped for all three emission types."""
    result = curve.t_supply(ambient)
    assert result == pytest.approx(expected, abs=0.5)


@pytest.mark.parametrize(
    "emission_type,ambient,expected",
    [
        ("radiator", -10, 85.71),
        ("radiator", 5, 57.86),
        ("radiator", 20, 30.0),
        ("floor_heating", -10, 49.29),
        ("floor_heating", 5, 32.14),
        ("floor_heating", 20, 15.0),
        ("fan_coil", -10, 52.86),
        ("fan_coil", 20, 10.0),
    ],
)
def test_heating_curve_default_for(emission_type, ambient, expected):
    """HeatingCurve.default_for resolves correct curve per emission_type."""
    curve = HeatingCurve.default_for(emission_type)
    result = curve.t_supply(ambient)
    assert result == pytest.approx(expected, abs=0.5)


def test_heating_curve_default_for_unknown_falls_back():
    """Unknown emission_type falls back to radiator curve."""
    curve = HeatingCurve.default_for("unknown_type")
    # Radiator curve at -10 → 85.71
    assert curve.t_supply(-10) == pytest.approx(85.71, abs=0.5)


@pytest.mark.parametrize("T_amb", [-5, 0, 5])
def test_heating_curve_degenerate_delta(T_amb):
    """T_amb_low == T_amb_high returns midpoint."""
    c = HeatingCurve(T_amb_low=0, T_sup_high=50, T_amb_high=0, T_sup_low=30)
    t = c.t_supply(T_amb)
    assert t == 40.0  # (50+30)/2
