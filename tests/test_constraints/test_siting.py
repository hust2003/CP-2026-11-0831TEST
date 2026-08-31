"""C10 选址约束工厂的测试。"""

import pyomo.environ as pyo


def test_c10_siting_zero_cap_for_unavailable_tech():
    """Siting constraints cap x_new for spatially limited technologies."""
    m = pyo.ConcreteModel("c10_test")
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["solar_thermal", "water_source_hp"])
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new["solar_thermal", "z1"].setub(1e9)
    m.x_new["water_source_hp", "z1"].setub(1e9)

    class Siting:
        solar_max_mw = 20.0
        water_source_available = False
        waste_heat_max_mw = 0.0
        aquifer_available = False
        borehole_available = False
        gas_available = True

    class Zone:
        id = "z1"
        siting = Siting()

    cfg = type("Cfg", (), {
        "spatial": type("Sp", (), {"zones": [Zone()]})(),
        "technologies": type("Tech", (), {
            "sources": {
                "solar_thermal": type(

                    "Ov", (), {"enabled": True, "is_existing": False, "overrides": {}}

                )(),
                "water_source_hp": type(

                    "Ov", (), {"enabled": True, "is_existing": False, "overrides": {}}

                )(),
            }
        })(),
    })()

    import thermanexus.optimization.constraints._siting  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    CONSTRAINT_REGISTRY["siting"](m, cfg, None)

    # solar: cap at solar_max_mw
    assert pyo.value(m.x_new["solar_thermal", "z1"].ub) == 20.0
    # water_source: unavailable -> zero cap
    assert pyo.value(m.x_new["water_source_hp", "z1"].ub) == 0.0
