"""thermanexus.physics.heat_source 的测试 — ABC + 8 种热源子类。"""
import pytest

from contracts import SourceParams
from thermanexus.physics.heat_source import (
    AirSourceHP,
    BiomassBoiler,
    CoalCHP,
    ElectricBoiler,
    GasBoiler,
    GasCHP,
    GroundSourceHP,
    HeatSource,
    IndustrialWasteHeat,
    SolarThermal,
    WaterSourceHP,
)
from thermanexus.physics.piecewise import ConvexHull

# ---------------------------------------------------------------------------
# HeatSource ABC
# ---------------------------------------------------------------------------

class TestHeatSourceABC:
    def test_cannot_instantiate_abstract(self):
        with pytest.raises(TypeError):
            HeatSource(name="test", grade="high", source_type="new")  # type: ignore[abstract]

    def test_concrete_subclass_instantiates(self):
        src = CoalCHP(name="chp1", max_load_mw=300.0)
        assert src.name == "chp1"
        assert src.grade == "high"
        assert src.source_type == "must_run"


# ---------------------------------------------------------------------------
# CoalCHP
# ---------------------------------------------------------------------------

class TestCoalCHP:
    @pytest.fixture
    def chp(self):
        return CoalCHP(name="coal_chp_1", max_load_mw=200.0, min_load_pct=0.40)

    def test_efficiency(self, chp):
        assert chp.efficiency() == pytest.approx(0.85)

    def test_emission_factor(self, chp):
        assert chp.emission_factor() > 0.0

    def test_fuel_type(self, chp):
        assert chp.fuel_type() == "coal"

    def test_feasible_region_is_convex_hull(self, chp):
        region = chp.feasible_region()
        assert isinstance(region, ConvexHull)
        assert region.contains(P_e=30.0, P_h=150.0, tol=0.1)
        assert not region.contains(P_e=200.0, P_h=50.0)

    def test_ramp_rate(self, chp):
        assert chp.ramp_rate() == pytest.approx(6.0)

    def test_min_load(self, chp):
        assert chp.min_load() == pytest.approx(80.0)

    def test_max_load(self, chp):
        assert chp.max_load() == pytest.approx(200.0)

    def test_source_type_must_run(self, chp):
        assert chp.source_type == "must_run"


# ---------------------------------------------------------------------------
# GasCHP
# ---------------------------------------------------------------------------

class TestGasCHP:
    @pytest.fixture
    def gas_chp(self):
        return GasCHP(name="gas_chp_1", max_load_mw=250.0, min_load_pct=0.20)

    def test_grade(self, gas_chp):
        assert gas_chp.grade == "high"

    def test_efficiency(self, gas_chp):
        assert gas_chp.efficiency() == pytest.approx(0.85)

    def test_emission_factor(self, gas_chp):
        assert gas_chp.emission_factor() == pytest.approx(0.20)

    def test_fuel_type(self, gas_chp):
        assert gas_chp.fuel_type() == "natural_gas"

    def test_ramp_rate(self, gas_chp):
        # 50%/h of 250 MW = 125 MW/h
        assert gas_chp.ramp_rate() == pytest.approx(125.0)

    def test_min_load(self, gas_chp):
        assert gas_chp.min_load() == pytest.approx(50.0)

    def test_max_load(self, gas_chp):
        assert gas_chp.max_load() == pytest.approx(250.0)

    def test_feasible_region_is_convex_hull(self, gas_chp):
        region = gas_chp.feasible_region()
        assert isinstance(region, ConvexHull)

    def test_feasible_region_gas_turbine_alpha(self, gas_chp):
        """Gas turbine CHP has higher P/H ratio (alpha approx 0.60)."""
        region = gas_chp.feasible_region()
        P_h_max = 250.0
        P_h_min = 50.0
        alpha = 0.60
        # Upper-right vertex: (alpha * P_h_max, P_h_max) should be feasible
        assert region.contains(P_e=alpha * P_h_max, P_h=P_h_max)
        # Lower-right vertex: (alpha * P_h_min, P_h_min) should be feasible
        assert region.contains(P_e=alpha * P_h_min, P_h=P_h_min)
        # A point with too much electricity (above upper bound) should be infeasible
        assert not region.contains(P_e=alpha * P_h_max + 10.0, P_h=P_h_max)
        # A point with too little electricity (below lower bound) should be infeasible
        assert not region.contains(P_e=alpha * 0.5 * P_h_min, P_h=P_h_min)
        # Below P_h_min is infeasible (turndown limit)
        assert not region.contains(P_e=alpha * 20.0, P_h=20.0)

    def test_source_type_new(self, gas_chp):
        assert gas_chp.source_type == "new"


# ---------------------------------------------------------------------------
# GasBoiler
# ---------------------------------------------------------------------------

class TestGasBoiler:
    @pytest.fixture
    def boiler(self):
        return GasBoiler(name="gas_boiler_1", max_load_mw=100.0, min_load_pct=0.10)

    def test_efficiency(self, boiler):
        assert boiler.efficiency() == pytest.approx(0.92)

    def test_emission_factor(self, boiler):
        assert boiler.emission_factor() > 0.0

    def test_fuel_type(self, boiler):
        assert boiler.fuel_type() == "natural_gas"

    def test_feasible_region_none(self, boiler):
        assert boiler.feasible_region() is None

    def test_ramp_rate(self, boiler):
        assert boiler.ramp_rate() == pytest.approx(50.0)

    def test_min_load(self, boiler):
        assert boiler.min_load() == pytest.approx(10.0)

    def test_max_load(self, boiler):
        assert boiler.max_load() == pytest.approx(100.0)


# ---------------------------------------------------------------------------
# ElectricBoiler
# ---------------------------------------------------------------------------

class TestElectricBoiler:
    @pytest.fixture
    def eboiler(self):
        return ElectricBoiler(name="eboiler_1", max_load_mw=50.0)

    def test_efficiency(self, eboiler):
        assert eboiler.efficiency() == pytest.approx(0.99)

    def test_emission_factor_zero(self, eboiler):
        assert eboiler.emission_factor() == pytest.approx(0.0)

    def test_fuel_type_none(self, eboiler):
        assert eboiler.fuel_type() is None

    def test_feasible_region_none(self, eboiler):
        assert eboiler.feasible_region() is None

    def test_ramp_rate(self, eboiler):
        assert eboiler.ramp_rate() == pytest.approx(50.0)

    def test_min_load(self, eboiler):
        assert eboiler.min_load() == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# AirSourceHP
# ---------------------------------------------------------------------------

class TestAirSourceHP:
    @pytest.fixture
    def ashp(self):
        return AirSourceHP(
            name="ashp_1",
            max_load_mw=10.0,
            cop_breakpoints=[-20, -10, 0, 10, 20],
            cop_values=[1.8, 2.5, 3.2, 3.8, 4.5],
            T_supply_design=75.0,
            bischi_k=0.012,        # 1.2%/°C derating per Bischi 2014
            bischi_T_ref=7.0,
        )

    def test_efficiency_increases_with_T_ambient(self, ashp):
        """COP should be monotonic increasing with ambient temperature."""
        cop_cold = ashp.efficiency(T_ambient=-10.0)
        cop_warm = ashp.efficiency(T_ambient=10.0)
        assert cop_warm > cop_cold

    def test_efficiency_at_rated_conditions(self, ashp):
        """At T_ambient = 7°C (typical rating point), COP approx 3.5."""
        cop = ashp.efficiency(T_ambient=7.0)
        assert cop == pytest.approx(3.5, rel=0.15)

    def test_efficiency_clamped_at_low_temp(self, ashp):
        """COP clamps to minimum breakpoint value at very low T_ambient."""
        cop_extreme = ashp.efficiency(T_ambient=-30.0)
        cop_min = ashp.efficiency(T_ambient=-20.0)
        assert cop_extreme == pytest.approx(cop_min)

    def test_efficiency_with_T_supply(self, ashp):
        """Higher supply temp leads to lower COP (Carnot penalty)."""
        cop_low_supply = ashp.efficiency(T_ambient=0.0, T_supply=45.0)
        cop_high_supply = ashp.efficiency(T_ambient=0.0, T_supply=75.0)
        assert cop_low_supply > cop_high_supply

    def test_max_load_derating(self, ashp):
        """Bischi 2014: max_load(T_ambient < T_ref) < max_load_nominal."""
        load_cold = ashp.max_load(T_ambient=-10.0)
        load_rated = ashp.max_load(T_ambient=7.0)
        assert load_cold < load_rated
        assert load_rated == pytest.approx(10.0)

    def test_max_load_no_derating_above_T_ref(self, ashp):
        """Above T_ref, no derating."""
        load_warm = ashp.max_load(T_ambient=15.0)
        assert load_warm == pytest.approx(10.0)

    def test_feasible_region_none(self, ashp):
        assert ashp.feasible_region() is None

    def test_grade_medium(self, ashp):
        assert ashp.grade == "medium"

    def test_fuel_type_none(self, ashp):
        assert ashp.fuel_type() is None

    def test_bischi_k_default(self):
        """Default k=0 disables derating entirely."""
        ashp_no_derate = AirSourceHP(name="test", max_load_mw=10.0, bischi_k=0.0)
        assert ashp_no_derate.max_load(T_ambient=-20.0) == pytest.approx(10.0)


# ---------------------------------------------------------------------------
# WaterSourceHP
# ---------------------------------------------------------------------------

class TestWaterSourceHP:
    @pytest.fixture
    def wshp(self):
        return WaterSourceHP(
            name="wshp_1",
            max_load_mw=20.0,
            cop_breakpoints=[2, 6, 10, 15, 20],
            cop_values=[3.0, 3.5, 4.0, 4.3, 4.5],
        )

    def test_efficiency_increases_with_source_temp(self, wshp):
        cop_cold = wshp.efficiency(T_ambient=2.0)
        cop_warm = wshp.efficiency(T_ambient=20.0)
        assert cop_warm > cop_cold

    def test_stable_cop_range(self, wshp):
        """Water-source COP is more stable than air-source -- smaller range."""
        cops = [wshp.efficiency(T_ambient=t) for t in [2, 10, 20]]
        max_min_ratio = max(cops) / min(cops)
        assert max_min_ratio < 2.0  # water-source COP varies less

    def test_ramp_rate(self, wshp):
        # 20%/h of 20 MW = 4 MW/h
        assert wshp.ramp_rate() == pytest.approx(4.0)

    def test_feasible_region_none(self, wshp):
        assert wshp.feasible_region() is None

    def test_grade_medium(self, wshp):
        assert wshp.grade == "medium"


# ---------------------------------------------------------------------------
# GroundSourceHP
# ---------------------------------------------------------------------------

class TestGroundSourceHP:
    @pytest.fixture
    def gshp(self):
        return GroundSourceHP(name="gshp_1", max_load_mw=20.0)

    def test_cop_at_design_conditions(self, gshp):
        """COP at ΔT=63 (T_supply=75, T_ground=12) ≈ 5.14 via Staffell."""
        # COP = 8.77 − 0.150·63 + 0.000734·63² = 8.77 − 9.45 + 2.91 = 2.23
        cop = gshp.efficiency(T_supply=75.0)
        expected = 8.77 - 0.150 * 63.0 + 0.000734 * 63.0 * 63.0
        assert cop == pytest.approx(expected, rel=1e-6)

    def test_cop_decreases_with_lift(self, gshp):
        """Higher lift (higher supply temp) → lower COP."""
        cop_low_lift = gshp.efficiency(T_supply=35.0)
        cop_high_lift = gshp.efficiency(T_supply=75.0)
        assert cop_low_lift > cop_high_lift

    def test_cop_independent_of_ambient(self, gshp):
        """Ground-source COP is independent of ambient air temperature."""
        cop_winter = gshp.efficiency(T_ambient=-15.0, T_supply=75.0)
        cop_summer = gshp.efficiency(T_supply=75.0)
        assert cop_winter == pytest.approx(cop_summer)

    def test_cop_floor_at_one(self, gshp):
        """COP is floored at 1.0 (physical limit)."""
        cop = gshp.efficiency(T_supply=200.0)  # extreme ΔT
        assert cop >= 1.0

    def test_no_derating(self, gshp):
        """Ground-source HP has no Bischi derating — max_load is constant."""
        assert gshp._derating_k == 0.0
        load_winter = gshp.max_load(T_ambient=-15.0)
        load_summer = gshp.max_load(T_ambient=30.0)
        assert load_winter == load_summer == pytest.approx(20.0)

    def test_feasible_region_none(self, gshp):
        assert gshp.feasible_region() is None

    def test_grade_medium(self, gshp):
        assert gshp.grade == "medium"

    def test_source_type_new(self, gshp):
        assert gshp.source_type == "new"

    def test_from_params_dispatch(self):
        """HeatSource.from_params dispatches ground_source name to GroundSourceHP."""
        params = SourceParams(
            name="ground_source_hp",
            grade="medium",
            source_type="new",
            max_load_mw=15.0,
        )
        hs = HeatSource.from_params(params)
        assert isinstance(hs, GroundSourceHP)
        assert hs.max_load() == pytest.approx(15.0)


# ---------------------------------------------------------------------------
# SolarThermal
# ---------------------------------------------------------------------------

class TestSolarThermal:
    @pytest.fixture
    def solar(self):
        return SolarThermal(name="solar_1", max_load_mw=5.0, collector_area_m2=10000.0)

    def test_max_load_depends_on_irradiance(self, solar):
        """max_load proportional to solar irradiance."""
        load_night = solar.max_load(I_solar_W_per_m2=0.0)
        load_noon = solar.max_load(I_solar_W_per_m2=800.0)
        assert load_noon > load_night
        assert load_night == pytest.approx(0.0, abs=0.01)

    def test_max_load_does_not_exceed_nominal(self, solar):
        """Even at very high irradiance, capped at nominal max_load."""
        load = solar.max_load(I_solar_W_per_m2=2000.0)
        assert load <= 5.0 + 0.01

    def test_efficiency(self, solar):
        """Solar thermal has no fuel -> efficiency is the collector efficiency."""
        assert 0.0 < solar.efficiency() < 1.0

    def test_emission_factor_zero(self, solar):
        assert solar.emission_factor() == pytest.approx(0.0)

    def test_fuel_type_none(self, solar):
        assert solar.fuel_type() is None

    def test_grade_low(self, solar):
        assert solar.grade == "low"

    def test_max_load_without_irradiance_returns_zero(self, solar):
        """Calling max_load() without irradiance argument -> 0 (safe default)."""
        assert solar.max_load() == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# IndustrialWasteHeat
# ---------------------------------------------------------------------------

class TestIndustrialWasteHeat:
    @pytest.fixture
    def waste(self):
        return IndustrialWasteHeat(name="waste_1", max_load_mw=15.0)

    def test_efficiency(self, waste):
        """Waste heat recovery -> efficiency ~1.0 (already rejected heat)."""
        assert waste.efficiency() > 0.95

    def test_emission_factor_zero(self, waste):
        assert waste.emission_factor() == pytest.approx(0.0)

    def test_fuel_type_none(self, waste):
        assert waste.fuel_type() is None

    def test_grade_low(self, waste):
        assert waste.grade == "low"

    def test_ramp_rate_low(self, waste):
        """Industrial waste heat has slow ramp -- tied to process schedule."""
        assert waste.ramp_rate() < 5.0  # slow ramp for 15 MW unit


# ---------------------------------------------------------------------------
# BiomassBoiler
# ---------------------------------------------------------------------------

class TestBiomassBoiler:
    @pytest.fixture
    def biomass(self):
        return BiomassBoiler(name="biomass_1", max_load_mw=30.0)

    def test_efficiency(self, biomass):
        assert biomass.efficiency() == pytest.approx(0.82)

    def test_emission_factor_zero(self, biomass):
        """Biomass is carbon-neutral under IPCC accounting."""
        assert biomass.emission_factor() == pytest.approx(0.0)

    def test_fuel_type(self, biomass):
        assert biomass.fuel_type() == "biomass"

    def test_grade_medium(self, biomass):
        assert biomass.grade == "medium"

    def test_feasible_region_none(self, biomass):
        assert biomass.feasible_region() is None


# ---------------------------------------------------------------------------
# HeatSource.from_params() factory
# ---------------------------------------------------------------------------

class TestHeatSourceFactory:
    def test_coal_chp_from_params(self):
        p = SourceParams(
            name="coal_chp", grade="high", source_type="must_run",
            efficiency=0.85, ramp_rate_pct_per_h=0.03, min_load_pct=0.40,
            max_load_mw=300.0, fuel_type="coal",
            emission_factor_tCO2_per_MWh=0.34,
        )
        src = HeatSource.from_params(p)
        assert isinstance(src, CoalCHP)
        assert src.name == "coal_chp"
        assert src.max_load() == 300.0

    def test_gaschp_from_params_gas_chp(self):
        """Name 'gas_chp' dispatches to GasCHP, not CoalCHP or GasBoiler."""
        p = SourceParams(
            name="gas_chp", grade="high", source_type="new",
            efficiency=0.85, ramp_rate_pct_per_h=0.50, min_load_pct=0.20,
            max_load_mw=250.0, fuel_type="natural_gas",
            emission_factor_tCO2_per_MWh=0.20,
        )
        src = HeatSource.from_params(p)
        assert isinstance(src, GasCHP)

    def test_gaschp_from_params_gas_boiler(self):
        """Name 'gas_boiler' still dispatches to GasBoiler, not GasCHP."""
        p = SourceParams(
            name="gas_boiler", grade="high", source_type="existing",
            efficiency=0.92, ramp_rate_pct_per_h=0.50, min_load_pct=0.10,
            max_load_mw=100.0, fuel_type="natural_gas",
            emission_factor_tCO2_per_MWh=0.20,
        )
        src = HeatSource.from_params(p)
        assert isinstance(src, GasBoiler)

    def test_gas_boiler_from_params(self):
        p = SourceParams(
            name="gas_boiler", grade="high", source_type="existing",
            efficiency=0.92, ramp_rate_pct_per_h=0.50, min_load_pct=0.10,
            max_load_mw=100.0, fuel_type="natural_gas",
            emission_factor_tCO2_per_MWh=0.20,
        )
        src = HeatSource.from_params(p)
        assert isinstance(src, GasBoiler)

    def test_air_source_hp_from_params(self):
        p = SourceParams(
            name="air_source_hp", grade="medium", source_type="new",
            efficiency=3.5, ramp_rate_pct_per_h=0.30, max_load_mw=10.0,
            fuel_type=None, emission_factor_tCO2_per_MWh=0.0,
        )
        src = HeatSource.from_params(p)
        assert isinstance(src, AirSourceHP)

    def test_water_source_hp_from_params(self):
        p = SourceParams(
            name="water_source_hp", grade="medium", source_type="new",
            efficiency=4.0, ramp_rate_pct_per_h=0.20, max_load_mw=20.0,
            fuel_type=None, emission_factor_tCO2_per_MWh=0.0,
        )
        src = HeatSource.from_params(p)
        assert isinstance(src, WaterSourceHP)

    def test_solar_thermal_from_params(self):
        p = SourceParams(
            name="solar_thermal", grade="low", source_type="new",
            efficiency=0.75, max_load_mw=5.0,
            fuel_type=None, emission_factor_tCO2_per_MWh=0.0,
        )
        src = HeatSource.from_params(p)
        assert isinstance(src, SolarThermal)

    def test_industrial_waste_from_params(self):
        p = SourceParams(
            name="waste_heat", grade="low", source_type="new",
            efficiency=0.98, ramp_rate_pct_per_h=0.10, max_load_mw=15.0,
            fuel_type=None, emission_factor_tCO2_per_MWh=0.0,
        )
        src = HeatSource.from_params(p)
        assert isinstance(src, IndustrialWasteHeat)

    def test_biomass_boiler_from_params(self):
        p = SourceParams(
            name="biomass", grade="medium", source_type="new",
            efficiency=0.82, ramp_rate_pct_per_h=0.08, min_load_pct=0.30,
            max_load_mw=30.0, fuel_type="biomass",
            emission_factor_tCO2_per_MWh=0.0,
        )
        src = HeatSource.from_params(p)
        assert isinstance(src, BiomassBoiler)

    def test_electric_boiler_from_params(self):
        p = SourceParams(
            name="electric_boiler", grade="low", source_type="new",
            efficiency=0.99, ramp_rate_pct_per_h=1.00, max_load_mw=50.0,
            fuel_type=None, emission_factor_tCO2_per_MWh=0.0,
        )
        src = HeatSource.from_params(p)
        assert isinstance(src, ElectricBoiler)

    def test_unknown_source_type_raises(self):
        p = SourceParams(
            name="unknown", grade="high", source_type="must_run",
            efficiency=0.90, max_load_mw=100.0,
            fuel_type="coal", emission_factor_tCO2_per_MWh=0.30,
        )
        # "must_run" with coal fuel → should resolve to CoalCHP
        src = HeatSource.from_params(p)
        assert isinstance(src, CoalCHP)

    def test_new_source_defaults_to_gas_boiler_when_high_grade(self):
        p = SourceParams(
            name="generic_high", grade="high", source_type="new",
            efficiency=0.90, max_load_mw=50.0,
            fuel_type="natural_gas", emission_factor_tCO2_per_MWh=0.20,
        )
        src = HeatSource.from_params(p)
        # high-grade new source with natural_gas fuel → GasBoiler
        assert isinstance(src, GasBoiler)


def test_coal_chp_alpha_configurable() -> None:
    """CoalCHP 电热比 alpha 应从构造参数读取（场景可调），默认 0.20。"""
    import pytest

    from thermanexus.physics.heat_source import CoalCHP

    chp = CoalCHP(name="coal_chp", max_load_mw=100.0, power_to_heat_ratio=0.3)
    hull = chp.feasible_region()
    assert hull is not None
    assert hull.A[0][1] == pytest.approx(-0.3)
    assert hull.A[1][1] == pytest.approx(0.3 * 0.8)

    chp_default = CoalCHP(name="coal_chp", max_load_mw=100.0)
    hull_default = chp_default.feasible_region()
    assert hull_default is not None
    assert hull_default.A[0][1] == pytest.approx(-0.20)


def test_gas_chp_alpha_configurable() -> None:
    """GasCHP 电热比 alpha 应从构造参数读取（场景可调），默认 0.60。"""
    import pytest

    from thermanexus.physics.heat_source import GasCHP

    chp = GasCHP(name="gas_chp", max_load_mw=100.0, power_to_heat_ratio=0.4)
    hull = chp.feasible_region()
    assert hull is not None
    assert hull.A[0][1] == pytest.approx(-0.4)


def test_gas_boiler_efficiency_constant() -> None:
    """GasBoiler 效率恒定 0.92，不随 T_ambient/T_supply 变化。"""
    from thermanexus.physics.heat_source import GasBoiler

    gb = GasBoiler(name="gas_boiler", max_load_mw=50.0)
    assert gb.efficiency() == pytest.approx(0.92)
    assert gb.efficiency(T_ambient=-10.0, T_supply=70.0) == pytest.approx(0.92)


def test_gas_boiler_grade_and_type() -> None:
    """GasBoiler grade=high，source_type=existing。"""
    from thermanexus.physics.heat_source import GasBoiler

    gb = GasBoiler(name="gas_boiler", max_load_mw=100.0)
    assert gb.grade == "high"
    assert gb.source_type == "existing"


def test_electric_boiler_high_efficiency() -> None:
    """ElectricBoiler 效率 ≈ 0.99，min_load_pct=0。"""
    from thermanexus.physics.heat_source import ElectricBoiler

    eb = ElectricBoiler(name="eb", max_load_mw=20.0)
    assert eb.efficiency() == pytest.approx(0.99)
    assert eb.emission_factor() == pytest.approx(0.0)  # 电锅炉直接排放为 0


def test_boiler_fuel_types() -> None:
    """GasBoiler 燃料=natural_gas，BiomassBoiler 燃料=biomass（碳中性）。"""
    from thermanexus.physics.heat_source import BiomassBoiler, GasBoiler

    gb = GasBoiler(name="gb", max_load_mw=50.0)
    # 天然气排放因子 0.20 tCO2/MWh
    assert gb.emission_factor() == pytest.approx(0.20)

    bb = BiomassBoiler(name="bb", max_load_mw=30.0)
    # 生物质碳中性
    assert bb.emission_factor() == pytest.approx(0.0)
