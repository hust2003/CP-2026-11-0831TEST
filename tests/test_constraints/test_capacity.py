"""C1 容量约束工厂的测试。"""

import numpy as np
import pyomo.environ as pyo
import pytest


@pytest.fixture
def tiny_model():
    """Minimal model with only what C1 needs: T, Z, I, x_out, x_new."""
    m = pyo.ConcreteModel("c1_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["coal_chp", "air_source_hp"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    return m


class DummySiting:
    solar_max_mw = 10.0
    water_source_available = False
    waste_heat_max_mw = 0.0
    aquifer_available = False
    borehole_available = False
    gas_available = True


class DummyZone:
    def __init__(self, zone_id):
        self.id = zone_id
        self.siting = DummySiting()


class DummyConfig:
    spatial = None  # set below
    technologies = None  # set below


def test_c1_adds_capacity_constraint(tiny_model):
    """C1 adds a constraint limiting x_out by installed capacity."""
    # force re-registration
    import thermanexus.optimization.constraints._capacity  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    assert "capacity" in CONSTRAINT_REGISTRY

    # build a minimal config
    cfg = DummyConfig()
    cfg.spatial = type("Spatial", (), {"zones": [DummyZone("z1")]})()
    cfg.technologies = type("Tech", (), {
        "sources": {
            "coal_chp": type(
                "Ov", (), {"enabled": True, "is_existing": False, "overrides": {}}
            )(),
            "air_source_hp": type(
                "Ov", (), {"enabled": True, "is_existing": False, "overrides": {}}
            )(),
        }
    })()

    dummy_input = type("MI", (), {
        "n_timesteps": 2, "n_zones": 1, "n_sources": 2,
        "demand": None, "T_ambient": None,
    })()

    CONSTRAINT_REGISTRY["capacity"](tiny_model, cfg, dummy_input)

    assert hasattr(tiny_model, "capacity_limit")
    # fix variables and check constraint body
    tiny_model.x_new["coal_chp", "z1"].fix(50)
    tiny_model.x_out[0, "coal_chp", "z1"].fix(30)
    body = pyo.value(tiny_model.capacity_limit[0, "coal_chp", "z1"].body)
    # x_out <= x_new  => 30 - 50 <= 0
    assert body <= 0


def test_c1_disabled_technology_zero_cap(tiny_model):
    """Disabled technology has zero capacity upper bound."""
    import thermanexus.optimization.constraints._capacity  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    cfg = DummyConfig()
    cfg.spatial = type("Spatial", (), {"zones": [DummyZone("z1")]})()
    cfg.technologies = type("Tech", (), {
        "sources": {
            "coal_chp": type(
                "Ov", (), {"enabled": False, "is_existing": False, "overrides": {}}
            )(),
            "air_source_hp": type(
                "Ov", (), {"enabled": True, "is_existing": False, "overrides": {}}
            )(),
        }
    })()

    dummy_input = type("MI", (), {
        "n_timesteps": 2, "n_zones": 1, "n_sources": 2,
        "demand": None, "T_ambient": None,
    })()

    CONSTRAINT_REGISTRY["capacity"](tiny_model, cfg, dummy_input)
    # coal_chp disabled — x_new should be fixed to 0
    assert pyo.value(tiny_model.x_new["coal_chp", "z1"].ub) == 0


def test_c1_siting_caps_bound_x_new(tiny_model):
    """Siting constraints impose per-technology capacity limits."""
    import thermanexus.optimization.constraints._capacity  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    zone = DummyZone("z1")
    zone.siting = DummySiting()
    zone.siting.solar_max_mw = 50.0
    zone.siting.water_source_available = True

    cfg = DummyConfig()
    cfg.spatial = type("Spatial", (), {"zones": [zone]})()
    cfg.technologies = type("Tech", (), {
        "sources": {
            "solar_thermal": type(

                "Ov", (), {"enabled": True, "is_existing": False, "overrides": {}}

            )(),
            "water_source_hp": type(

                "Ov", (), {"enabled": True, "is_existing": False, "overrides": {}}

            )(),
            "industrial_waste_heat": type(

                "Ov", (), {"enabled": True, "is_existing": False, "overrides": {}}

            )(),
        }
    })()

    # rebuild model with the right source IDs
    m = pyo.ConcreteModel("c1_siting_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["solar_thermal", "water_source_hp", "industrial_waste_heat"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)

    dummy_input = type("MI", (), {
        "n_timesteps": 2, "n_zones": 1, "n_sources": 3,
        "demand": None, "T_ambient": None,
    })()

    CONSTRAINT_REGISTRY["capacity"](m, cfg, dummy_input)

    # solar_thermal capped to solar_max_mw=50
    assert pyo.value(m.x_new["solar_thermal", "z1"].ub) == pytest.approx(50.0)
    # water_source_hp: water available, no siting cap → effectively unbounded
    assert pyo.value(m.x_new["water_source_hp", "z1"].ub) == pytest.approx(1e9)
    # industrial_waste_heat: waste_heat_max_mw=0 → zero cap
    assert pyo.value(m.x_new["industrial_waste_heat", "z1"].ub) == pytest.approx(0.0)


def test_c1_water_source_hp_blocked_without_water():
    """Water-source HP blocked when water_source_available is False."""
    import thermanexus.optimization.constraints._capacity  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    m = pyo.ConcreteModel("c1_ws_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["water_source_hp"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)

    cfg = DummyConfig()
    cfg.spatial = type("Spatial", (), {"zones": [DummyZone("z1")]})()
    cfg.technologies = type("Tech", (), {
        "sources": {
            "water_source_hp": type(

                "Ov", (), {"enabled": True, "is_existing": False, "overrides": {}}

            )(),
        }
    })()

    dummy_input = type("MI", (), {
        "n_timesteps": 2, "n_zones": 1, "n_sources": 1,
        "demand": None, "T_ambient": None,
    })()

    CONSTRAINT_REGISTRY["capacity"](m, cfg, dummy_input)
    # water_source_available=False on DummySiting → zero cap
    assert pyo.value(m.x_new["water_source_hp", "z1"].ub) == 0


def test_c1_missing_zone_returns_zero_cap(tiny_model):
    """Source in a zone not in spatial config gets zero capacity."""
    import thermanexus.optimization.constraints._capacity  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    # model has zone "z1" but config has zone "z2"
    cfg = DummyConfig()
    cfg.spatial = type("Spatial", (), {"zones": [DummyZone("z2")]})()
    cfg.technologies = type("Tech", (), {
        "sources": {
            "coal_chp": type(
                "Ov", (), {"enabled": True, "is_existing": False, "overrides": {}}
            )(),
        }
    })()

    dummy_input = type("MI", (), {
        "n_timesteps": 2, "n_zones": 1, "n_sources": 1,
        "demand": None, "T_ambient": None,
    })()

    CONSTRAINT_REGISTRY["capacity"](tiny_model, cfg, dummy_input)
    # coal_chp in z1 (not in config.spatial) → zero cap
    assert pyo.value(tiny_model.x_new["coal_chp", "z1"].ub) == 0


def test_c1_unknown_source_technology_zero_cap(tiny_model):
    """Source ID not in technology config gets zero capacity."""
    import thermanexus.optimization.constraints._capacity  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    cfg = DummyConfig()
    cfg.spatial = type("Spatial", (), {"zones": [DummyZone("z1")]})()
    # solar_thermal not listed in sources dict
    cfg.technologies = type("Tech", (), {
        "sources": {
            "coal_chp": type(
                "Ov", (), {"enabled": True, "is_existing": False, "overrides": {}}
            )(),
        }
    })()

    dummy_input = type("MI", (), {
        "n_timesteps": 2, "n_zones": 1, "n_sources": 2,
        "demand": None, "T_ambient": None,
    })()

    CONSTRAINT_REGISTRY["capacity"](tiny_model, cfg, dummy_input)
    # air_source_hp not in technology.sources → zero cap
    assert pyo.value(tiny_model.x_new["air_source_hp", "z1"].ub) == 0


def _chiller_cfg() -> DummyConfig:
    """Config with absorption_chiller + gas_boiler enabled in zone z1."""
    cfg = DummyConfig()
    cfg.spatial = type("Spatial", (), {
        "zones": [DummyZone("z1")],
        "network": type("Net", (), {"pipes": []})(),
    })()
    cfg.technologies = type("Tech", (), {
        "sources": {
            "absorption_chiller": type(
                "Ov", (), {"enabled": True, "is_existing": False, "overrides": {}}
            )(),
            "gas_boiler": type(
                "Ov", (), {"enabled": True, "is_existing": False, "overrides": {}}
            )(),
        },
        "storage": {},
    })()
    return cfg


def _chiller_tiny_model() -> pyo.ConcreteModel:
    """最小模型（运行口径）：x_capacity + waste_heat_factor + 源集。

    余热因子仿 wind_capacity_factor：白天 1.0 / 夜间 0.2。
    """
    m = pyo.ConcreteModel("chiller_waste_heat_test")
    m.T = pyo.Set(initialize=[0, 1, 2])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["absorption_chiller", "gas_boiler"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_capacity = pyo.Param(
        m.I, m.Z,
        initialize={
            ("absorption_chiller", "z1"): 100.0,
            ("gas_boiler", "z1"): 200.0,
        },
    )
    m.waste_heat_factor = pyo.Param(m.T, initialize={0: 1.0, 1: 0.2, 2: 1.0})
    m.waste_heat_sources = pyo.Set(initialize=["absorption_chiller"])
    return m


def _apply_capacity_factory(m: pyo.ConcreteModel, cfg: DummyConfig) -> None:
    """对模型执行 C1 工厂（需先 import 模块注册——同既有用例模式）。"""
    import thermanexus.optimization.constraints._capacity  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    dummy_input = type("MI", (), {
        "n_timesteps": 3, "n_zones": 1, "n_sources": 2,
        "demand": None, "T_ambient": None,
    })()
    CONSTRAINT_REGISTRY["capacity"](m, cfg, dummy_input)


class TestChillerWasteHeatUpperBound:
    """C1 with waste-heat sources（spec §4.1，2026-08-12）:

    x_out[absorption_chiller] <= waste_heat_factor[t] * x_cap——仿 wind
    逐时上界，无 must_run 下限（余热"有就免费利用"，不是"必须烧掉"）。
    """

    @pytest.fixture
    def model(self):
        m = _chiller_tiny_model()
        _apply_capacity_factory(m, _chiller_cfg())
        return m

    def test_day_step_plain_capacity(self, model):
        """白天 factor=1.0 -> 上界 = 1.0×100（回退普通容量上限）."""
        c = model.capacity_limit[0, "absorption_chiller", "z1"]
        model.x_out[0, "absorption_chiller", "z1"].fix(100.0)
        assert pyo.value(c.body) <= pyo.value(c.upper) + 1e-6
        model.x_out[0, "absorption_chiller", "z1"].fix(101.0)
        assert pyo.value(c.body) > pyo.value(c.upper) + 1e-6

    def test_night_step_bound_shrinks_to_factor_times_cap(self, model):
        """夜间 factor=0.2 -> 上界 = 0.2×100 = 20 MW（余热白天多、夜里少）.

        Pyomo 把 ``x_out − cap <= 0`` 归一为 ``body(x_out) <= upper(cap)``
        ——直接断言 upper = factor × x_cap（同 test_wind_availability 口径）。
        """
        c = model.capacity_limit[1, "absorption_chiller", "z1"]
        assert pyo.value(c.upper) == pytest.approx(0.2 * 100.0)
        model.x_out[1, "absorption_chiller", "z1"].fix(20.0)
        assert pyo.value(c.body) <= pyo.value(c.upper) + 1e-6
        model.x_out[1, "absorption_chiller", "z1"].fix(21.0)
        assert pyo.value(c.body) > pyo.value(c.upper) + 1e-6

    def test_curtailment_is_legal(self, model):
        """无 must_run 下限——出力可低于逐时上界（含零出力）."""
        c = model.capacity_limit[1, "absorption_chiller", "z1"]
        model.x_out[1, "absorption_chiller", "z1"].fix(5.0)
        assert pyo.value(c.body) <= pyo.value(c.upper) + 1e-6
        model.x_out[1, "absorption_chiller", "z1"].fix(0.0)
        assert pyo.value(c.body) <= pyo.value(c.upper) + 1e-6

    def test_non_waste_heat_source_unaffected(self, model):
        """gas_boiler 不在 waste_heat_sources -> 保持普通容量上界."""
        c = model.capacity_limit[1, "gas_boiler", "z1"]
        model.x_out[1, "gas_boiler", "z1"].fix(200.0)
        assert pyo.value(c.body) <= pyo.value(c.upper) + 1e-6
        model.x_out[1, "gas_boiler", "z1"].fix(201.0)
        assert pyo.value(c.body) > pyo.value(c.upper) + 1e-6

    def test_without_waste_heat_sources_plain_capacity(self):
        """未挂 waste_heat_sources -> 普通容量上界（夜间也不缩放）."""
        m = _chiller_tiny_model()
        m.del_component("waste_heat_sources")
        _apply_capacity_factory(m, _chiller_cfg())
        c = m.capacity_limit[1, "absorption_chiller", "z1"]
        m.x_out[1, "absorption_chiller", "z1"].fix(100.0)
        assert pyo.value(c.body) <= pyo.value(c.upper) + 1e-6
        m.x_out[1, "absorption_chiller", "z1"].fix(101.0)
        assert pyo.value(c.body) > pyo.value(c.upper) + 1e-6


class TestInvestmentLPWasteHeat:
    """投资 LP 重建（add_investment_variables → _invest_capacity_rule）后
    余热逐时上界仍生效——仿 wind：投资侧 capacity_limit 在此重建，
    分支必须同步（否则典型日调度夜间余热免费无限，投资口径与运行 LP
    不一致）。"""

    def test_invest_rebuild_keeps_waste_heat_bound(self):
        from contracts import ModelInput
        from thermanexus.optimization.investment import build_investment_model

        cfg = _chiller_cfg()
        cfg.temporal = type("T", (), {
            "heating_season": type(
                "HS", (), {"start": "11-15", "end": "03-15"}
            )()
        })()
        # _build_base_model 追加消费的配置块（DummyConfig 最小集之外）。
        cfg.comfort = type("Comfort", (), {"T_min": 18.0, "T_max": 22.0})()
        cfg.network_params = type("NP", (), {
            "heat_loss_coefficient_W_per_mK_default": 0.6,
            "supply_temp_C": 110,
            "ground_temp_C": 10,
            "emission_type": "radiator",
            "heating_curve": None,
            "grade_temp_map": {"high": 90.0, "low": 55.0},
        })()
        cfg.economic = type("Eco", (), {
            "discount_rate": 0.05,
            "fuel_prices": type("Fuel", (), {
                "coal_CNY_per_MWh": 120.0,
                "natural_gas_CNY_per_MWh": 200.0,
                "biomass_CNY_per_MWh": 150.0,
            })(),
            "electricity_price_CNY_per_MWh": 650.0,
        })()
        cfg.techno_economic = None
        mi = ModelInput(
            demand=np.full((3, 1), 60.0),
            T_ambient=np.full(3, -5.0),
            solar_irradiance=np.zeros(3),
            electricity_price=np.full(3, 650.0),
            zone_ids=["z1"],
            source_ids=["absorption_chiller", "gas_boiler"],
            storage_ids=[],
            timesteps=[0, 1, 2],
            waste_heat_factor=np.array([1.0, 0.2, 1.0]),
        )
        m = build_investment_model(cfg, mi)

        # 夜间步：上界 = 0.2 × x_new
        m.x_new["absorption_chiller", "z1"].fix(100.0)
        c = m.capacity_limit[1, "absorption_chiller", "z1"]
        m.x_out[1, "absorption_chiller", "z1"].fix(20.0)
        assert pyo.value(c.body) <= pyo.value(c.upper) + 1e-6
        m.x_out[1, "absorption_chiller", "z1"].fix(21.0)
        assert pyo.value(c.body) > pyo.value(c.upper) + 1e-6

        # 白天步：上界 = 1.0 × x_new（不缩放）
        c0 = m.capacity_limit[0, "absorption_chiller", "z1"]
        m.x_out[0, "absorption_chiller", "z1"].fix(100.0)
        assert pyo.value(c0.body) <= pyo.value(c0.upper) + 1e-6
        m.x_out[0, "absorption_chiller", "z1"].fix(101.0)
        assert pyo.value(c0.body) > pyo.value(c0.upper) + 1e-6


# ---------------------------------------------------------------------------
# C4 — 投资 LP 联动：老化管道容量上限 = 原容量 × aging_factor
# ---------------------------------------------------------------------------


def _aging_model(
    sources: list[str],
    legacy_capacity: float,
    aging_factor: float | None,
) -> pyo.ConcreteModel:
    """最小投资模型：T/Z/I/x_out/x_new + 双 Param（legacy + 可选 aging）。"""
    m = pyo.ConcreteModel("c4_aging_test")
    m.T = pyo.Set(initialize=[0, 1])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=sources)
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m._legacy_capacity = pyo.Param(m.Z, initialize={"z1": legacy_capacity})
    if aging_factor is not None:
        m._pipe_aging_factor = pyo.Param(m.Z, initialize={"z1": aging_factor})
    return m


def _cfg_with_existing_sources(existing: set[str]) -> DummyConfig:
    """DummyConfig——techno_economic.source_params 含 source_type 区分既有/新建。"""
    cfg = DummyConfig()
    cfg.spatial = type("Spatial", (), {"zones": [DummyZone("z1")]})()
    source_params = {}
    for sid in ["coal_chp", "gas_boiler", "heat_pump", "solar_thermal"]:
        sp_src = "existing" if sid in existing else "new"
        source_params[sid] = type("SP", (), {"source_type": sp_src})()
    cfg.techno_economic = type("TE", (), {"source_params": source_params})()
    cfg.technologies = type("Tech", (), {
        "sources": {
            sid: type("Ov", (), {"enabled": True, "overrides": {}})()
            for sid in ["coal_chp", "gas_boiler", "heat_pump", "solar_thermal"]
        }
    })()
    return cfg


def _apply_capacity(m: pyo.ConcreteModel, cfg: DummyConfig) -> None:
    """调 C1 工厂（import 模块注册——同既有用例模式）。"""
    import thermanexus.optimization.constraints._capacity  # noqa: F401
    from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

    dummy_input = type("MI", (), {
        "n_timesteps": 2, "n_zones": 1, "n_sources": len(list(m.I)),
        "demand": None, "T_ambient": None,
    })()
    CONSTRAINT_REGISTRY["capacity"](m, cfg, dummy_input)


class TestAgingCapacityLimit:
    """C4 投资 LP 联动：``aging_capacity_limit[z]`` ——

    ``sum(x_new[i, z] for i in new_sources) <= _legacy_capacity[z] × _pipe_aging_factor[z]``

    仅当既有管网剩余能力 + 老化系数同时注入时激活；既有热源（
    ``source_type == "existing"``）已占用管网能力，不参与新源求和。
    """

    def test_c4_aging_constraint_created_when_both_params_present(self):
        """双 Param 注入 + 新建源 → 创建 aging_capacity_limit 约束。"""
        m = _aging_model(
            sources=["coal_chp", "heat_pump"],
            legacy_capacity=80.0,
            aging_factor=0.7,
        )
        cfg = _cfg_with_existing_sources(existing=set())
        _apply_capacity(m, cfg)

        assert hasattr(m, "aging_capacity_limit")
        # upper = legacy × factor = 80 × 0.7 = 56
        c = m.aging_capacity_limit["z1"]
        assert pyo.value(c.upper) == pytest.approx(56.0)

    def test_c4_aging_upper_bound_is_capacity_times_factor(self):
        """边界行为：新源总和 ≤ capacity × factor（56 MW）。"""
        m = _aging_model(
            sources=["coal_chp", "heat_pump"],
            legacy_capacity=80.0,
            aging_factor=0.7,
        )
        cfg = _cfg_with_existing_sources(existing=set())
        _apply_capacity(m, cfg)

        c = m.aging_capacity_limit["z1"]
        # 两新源各 28 → 总和 56 = 边界（可行）
        m.x_new["coal_chp", "z1"].fix(28.0)
        m.x_new["heat_pump", "z1"].fix(28.0)
        assert pyo.value(c.body) <= pyo.value(c.upper) + 1e-6
        # 超 1 MW → 不可行
        m.x_new["heat_pump", "z1"].fix(29.0)
        assert pyo.value(c.body) > pyo.value(c.upper) + 1e-6

    def test_c4_no_aging_constraint_without_factor_param(self):
        """缺 _pipe_aging_factor → 不创建 aging_capacity_limit（向后兼容）。"""
        m = _aging_model(
            sources=["coal_chp"],
            legacy_capacity=80.0,
            aging_factor=None,  # 不注入老化系数
        )
        cfg = _cfg_with_existing_sources(existing=set())
        _apply_capacity(m, cfg)

        assert not hasattr(m, "aging_capacity_limit")

    def test_c4_no_aging_constraint_without_legacy_capacity(self):
        """缺 _legacy_capacity → 不创建 aging_capacity_limit。"""
        m = pyo.ConcreteModel("c4_no_legacy_test")
        m.T = pyo.Set(initialize=[0, 1])
        m.Z = pyo.Set(initialize=["z1"])
        m.I = pyo.Set(initialize=["coal_chp"])
        m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
        m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
        # 仅注入 aging_factor，不注入 legacy_capacity
        m._pipe_aging_factor = pyo.Param(m.Z, initialize={"z1": 0.7})

        cfg = _cfg_with_existing_sources(existing=set())
        _apply_capacity(m, cfg)

        assert not hasattr(m, "aging_capacity_limit")

    def test_c4_existing_sources_excluded_from_new_source_sum(self):
        """既有热源（source_type=="existing"）不计入新源求和。

        coal_chp 为既有 → 其 x_new 自由（不受 aging 约束）；
        heat_pump 为新建 → 仅其 x_new 受限于 56 MW。
        """
        m = _aging_model(
            sources=["coal_chp", "heat_pump"],
            legacy_capacity=80.0,
            aging_factor=0.7,
        )
        cfg = _cfg_with_existing_sources(existing={"coal_chp"})
        _apply_capacity(m, cfg)

        assert hasattr(m, "aging_capacity_limit")
        c = m.aging_capacity_limit["z1"]

        # 既有 coal_chp 给 100 MW（超出边界也不应受限——不在求和里）
        m.x_new["coal_chp", "z1"].fix(100.0)
        # 新建 heat_pump 给 56 MW（= 边界，可行）
        m.x_new["heat_pump", "z1"].fix(56.0)
        assert pyo.value(c.body) <= pyo.value(c.upper) + 1e-6

        # 新建 heat_pump 超 1 MW → 不可行（既有 coal_chp 不参与求和）
        m.x_new["heat_pump", "z1"].fix(57.0)
        assert pyo.value(c.body) > pyo.value(c.upper) + 1e-6

    def test_c4_all_sources_existing_means_no_constraint(self):
        """全部源为既有时 → 无新建源 → 不创建 aging_capacity_limit。"""
        m = _aging_model(
            sources=["coal_chp", "gas_boiler"],
            legacy_capacity=80.0,
            aging_factor=0.7,
        )
        cfg = _cfg_with_existing_sources(existing={"coal_chp", "gas_boiler"})
        _apply_capacity(m, cfg)

        assert not hasattr(m, "aging_capacity_limit")
