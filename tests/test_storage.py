"""thermanexus.physics.storage 的测试 — ABC + 5 种储热子类。"""
import pytest

from contracts import StorageParams
from thermanexus.physics.storage import (
    AquiferStorage,
    BoreholeStorage,
    PitStorage,
    SOCRecurrenceCoeffs,
    TankStorage,
    ThermalStorage,
    ThermochemicalStorage,
)

# ---------------------------------------------------------------------------
# SOCRecurrenceCoeffs
# ---------------------------------------------------------------------------

class TestSOCRecurrenceCoeffs:
    def test_coefficients_in_valid_ranges(self):
        c = SOCRecurrenceCoeffs(alpha=0.998, beta=0.938, gamma=1.066)
        assert 0.0 < c.alpha <= 1.0
        assert 0.0 < c.beta <= 1.0
        assert c.gamma >= 1.0

    def test_perfect_storage(self):
        """rte=1.0, sigma=0 -> no losses."""
        c = SOCRecurrenceCoeffs(alpha=1.0, beta=1.0, gamma=1.0)
        assert c.alpha == 1.0
        assert c.beta == 1.0
        assert c.gamma == 1.0


# ---------------------------------------------------------------------------
# ThermalStorage ABC
# ---------------------------------------------------------------------------

class TestThermalStorageABC:
    def test_cannot_instantiate_abstract(self):
        with pytest.raises(TypeError):
            ThermalStorage()  # type: ignore[abstract]


# ---------------------------------------------------------------------------
# TankStorage (TTES)
# ---------------------------------------------------------------------------

class TestTankStorage:
    @pytest.fixture
    def tank(self):
        return TankStorage()

    def test_rte(self, tank):
        assert tank.rte == pytest.approx(0.88)

    def test_self_discharge_rate(self, tank):
        assert tank.self_discharge_rate_per_h == pytest.approx(0.002)

    def test_c_rate(self, tank):
        assert tank.c_rate == pytest.approx(0.3)

    def test_soc_recurrence_coeffs(self, tank):
        c = tank.soc_recurrence_coeffs()
        # alpha = 1 - 0.002 = 0.998
        assert c.alpha == pytest.approx(0.998)
        # beta = sqrt(0.88) ~ 0.938
        assert c.beta == pytest.approx(0.938, rel=0.01)
        # gamma = 1/sqrt(0.88) ~ 1.066
        assert c.gamma == pytest.approx(1.066, rel=0.01)

    def test_soc_bounds(self, tank):
        lo, hi = tank.soc_bounds(capacity_mwh=100.0)
        assert lo == 0.0
        assert hi == pytest.approx(100.0)

    def test_min_charge_source_temp_none(self, tank):
        assert tank.min_charge_source_temp_C() is None


# ---------------------------------------------------------------------------
# PitStorage (PTES)
# ---------------------------------------------------------------------------

class TestPitStorage:
    @pytest.fixture
    def pit(self):
        return PitStorage()

    def test_rte(self, pit):
        assert 0.62 <= pit.rte <= 0.75

    def test_c_rate_none(self, pit):
        """Seasonal storage — no C-rate limit."""
        assert pit.c_rate is None

    def test_self_discharge_low(self, pit):
        """PTES self-discharge much lower than diurnal tank."""
        assert pit.self_discharge_rate_per_h < 0.001

    def test_soc_recurrence_coeffs_alpha_near_one(self, pit):
        c = pit.soc_recurrence_coeffs()
        # alpha ~ 1 - 0.0003 -> ~0.9997
        assert c.alpha > 0.999

    def test_min_charge_source_temp_none(self, pit):
        assert pit.min_charge_source_temp_C() is None


# ---------------------------------------------------------------------------
# BoreholeStorage (BTES)
# ---------------------------------------------------------------------------

class TestBoreholeStorage:
    @pytest.fixture
    def btes(self):
        return BoreholeStorage()

    def test_rte(self, btes):
        assert btes.rte == pytest.approx(0.70)
        assert 0.65 <= btes.rte <= 0.75

    def test_c_rate_none(self, btes):
        assert btes.c_rate is None

    def test_self_discharge_low(self, btes):
        assert btes.self_discharge_rate_per_h < 0.0005


# ---------------------------------------------------------------------------
# AquiferStorage (ATES)
# ---------------------------------------------------------------------------

class TestAquiferStorage:
    @pytest.fixture
    def ates(self):
        return AquiferStorage()

    def test_rte_range(self, ates):
        assert 0.60 <= ates.rte <= 0.80

    def test_c_rate(self, ates):
        """ATES has a C-rate limit due to aquifer permeability."""
        assert ates.c_rate == pytest.approx(0.2)


# ---------------------------------------------------------------------------
# ThermochemicalStorage (TCES)
# ---------------------------------------------------------------------------

class TestThermochemicalStorage:
    @pytest.fixture
    def tces(self):
        return ThermochemicalStorage()

    def test_rte(self, tces):
        assert tces.rte == pytest.approx(0.75)

    def test_min_charge_source_temp(self, tces):
        """TCES requires high-grade heat (>=150C)."""
        assert tces.min_charge_source_temp_C() == 150.0

    def test_self_discharge_very_low(self, tces):
        """TCES has near-zero self-discharge."""
        assert tces.self_discharge_rate_per_h < 0.0002

    def test_c_rate_none(self, tces):
        assert tces.c_rate is None

    def test_soc_bounds_with_overload(self, tces):
        """TCES allows slight overload above capacity for sorption enthalpy."""
        lo, hi = tces.soc_bounds(capacity_mwh=100.0)
        assert lo == 0.0
        # absorption enthalpy may push SOC slightly above nominal capacity
        assert hi >= 100.0


# ---------------------------------------------------------------------------
# ThermalStorage.from_params() factory
# ---------------------------------------------------------------------------

class TestStorageFactory:
    def test_tank_from_params(self):
        p = StorageParams(name="water_tank", storage_type="water_tank")
        s = ThermalStorage.from_params(p)
        assert isinstance(s, TankStorage)

    def test_pit_from_params(self):
        p = StorageParams(name="pit_storage", storage_type="pit_storage")
        s = ThermalStorage.from_params(p)
        assert isinstance(s, PitStorage)

    def test_borehole_from_params(self):
        p = StorageParams(name="borehole", storage_type="borehole")
        s = ThermalStorage.from_params(p)
        assert isinstance(s, BoreholeStorage)

    def test_aquifer_from_params(self):
        p = StorageParams(name="aquifer", storage_type="aquifer")
        s = ThermalStorage.from_params(p)
        assert isinstance(s, AquiferStorage)

    def test_thermochemical_from_params(self):
        p = StorageParams(name="tces", storage_type="thermochemical")
        s = ThermalStorage.from_params(p)
        assert isinstance(s, ThermochemicalStorage)

    def test_unknown_type_raises(self):
        with pytest.raises(ValueError):
            p = StorageParams(name="unknown", storage_type="invalid_type")
            ThermalStorage.from_params(p)

    def test_tank_soc_recurrence_coeffs(self):
        """TankStorage: alpha=1-σ, beta=sqrt(rte), gamma=1/sqrt(rte)。"""
        tank = TankStorage()
        coeffs = tank.soc_recurrence_coeffs()
        # rte=0.95 → beta≈0.9747, gamma≈1.026, alpha≈0.9995
        assert 0.0 < coeffs.alpha <= 1.0
        assert 0.0 < coeffs.beta <= 1.0
        assert coeffs.gamma >= 1.0
        # beta * gamma = sqrt(rte) * 1/sqrt(rte) = 1.0
        assert coeffs.beta * coeffs.gamma == pytest.approx(1.0)
        # alpha = 1 - self_discharge_rate_per_h
        assert coeffs.alpha == pytest.approx(1.0 - tank.self_discharge_rate_per_h)

    def test_tank_soc_bounds(self):
        """TankStorage SOC ∈ [0, capacity]。"""
        tank = TankStorage()
        lo, hi = tank.soc_bounds(capacity_mwh=50.0)
        assert lo == 0.0
        assert hi == 50.0

    def test_storage_min_charge_temp_default_none(self):
        """默认储热 min_charge_source_temp_C=None（无温度限制）。"""
        tank = TankStorage()
        assert tank.min_charge_source_temp_C() is None

    def test_max_storage_capacity_default(self):
        """max_storage_capacity_mwh 默认返回 params.capacity_MWh。"""
        tank = TankStorage()
        params = StorageParams(
            name="tank", storage_type="water_tank", capacity_MWh=100.0
        )
        assert tank.max_storage_capacity_mwh(params) == 100.0
