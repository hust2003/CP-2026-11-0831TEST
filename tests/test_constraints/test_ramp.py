"""C5 爬坡率约束的测试。"""

import pyomo.environ as pyo


def test_c5_ramp_constraint_smoke():
    m = pyo.ConcreteModel("c5_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_out[0, "coal_chp", "z1"].setub(200)
    m.x_out[1, "coal_chp", "z1"].setub(200)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new["coal_chp", "z1"].fix(100)

    # ramp rate param (3%/h of capacity)
    m.ramp_rate = pyo.Param(m.I, initialize={"coal_chp": 0.03})

    import thermanexus.optimization.constraints._ramp  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
    CONSTRAINT_REGISTRY["ramp"](m, None, None)

    assert hasattr(m, "ramp_up")
    assert hasattr(m, "ramp_down")
    # fix outputs: 50 at t=0, 53 at t=1 -> Δ=3, allowed ramp = 0.03*100 = 3
    m.x_out[0, "coal_chp", "z1"].fix(50)
    m.x_out[1, "coal_chp", "z1"].fix(53)  # Δ=3, should be feasible
    body = pyo.value(m.ramp_up[1, "coal_chp", "z1"].body)
    assert body <= 0


def test_c5_investment_model_ramp_binds_x_new():
    """build_investment_model 重建 ramp_up/ramp_down 引用 x_new（回归）。

    修复前 C5 在投资 LP 中回退到 x_capacity（默认 1e9）——爬坡约束从未
    激活（xian-001 "optimal" 解实测 2510 个违例）。重建后 Δ 必须受
    ramp_rate × x_new 约束。
    """
    import numpy as np

    from contracts import ModelInput
    from tests.test_investment import DummyConfig
    from thermanexus.optimization.investment import build_investment_model

    zone_ids = ["z1"]
    source_ids = ["coal_chp"]
    n_t = 2
    config = DummyConfig(zone_ids, source_ids, [])
    config.technologies.sources["coal_chp"].overrides = {"max_capacity_mw": 100.0}

    mi = ModelInput(
        demand=np.ones((n_t, len(zone_ids))) * 100,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=[],
        timesteps=list(range(n_t)),
    )

    model = build_investment_model(config, mi)
    assert hasattr(model, "ramp_up") and hasattr(model, "ramp_down")

    # 容量 100 MW、ramp 3%/h → 每小时允许 ±3 MW
    model.x_new["coal_chp", "z1"].fix(100.0)
    model.x_out[0, "coal_chp", "z1"].fix(50.0)
    model.x_out[1, "coal_chp", "z1"].fix(53.0)  # Δ=3 → 边界可行
    body = pyo.value(model.ramp_up[1, "coal_chp", "z1"].body)
    assert body <= 1e-9, f"ramp Δ=3 应可行，body={body}"

    model.x_out[1, "coal_chp", "z1"].fix(57.0)  # Δ=7 > 3 → 违例
    body = pyo.value(model.ramp_up[1, "coal_chp", "z1"].body)
    assert body > 1e-9, f"ramp Δ=7 应违例（若仍引用 x_capacity=1e9 则不会），body={body}"
