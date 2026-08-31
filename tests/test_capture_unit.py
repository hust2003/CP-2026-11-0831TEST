"""thermanexus.physics.capture_unit — CarbonCaptureUnit 纯物理测试。

约束构建（add_to_model）已迁入 optimization/constraints/_capture.py，
约束测试见 tests/test_constraints/test_capture.py。
"""
import pytest

from thermanexus.physics.capture_unit import CarbonCaptureUnit


class TestCarbonCaptureUnit:
    @pytest.fixture
    def unit(self):
        return CarbonCaptureUnit()

    def test_default_capture_rate(self, unit):
        assert unit.capture_rate == pytest.approx(0.90)

    def test_heat_demand(self, unit):
        """Capturing 1 tCO2 requires ~3.0 GJ regeneration heat -> 0.833 MW at 1 t/h."""
        q = unit.heat_demand_mw(co2_captured_t=1.0)
        assert q == pytest.approx(3.0 / 3.6, rel=0.01)

    def test_heat_demand_scales_linearly(self, unit):
        q1 = unit.heat_demand_mw(co2_captured_t=1.0)
        q5 = unit.heat_demand_mw(co2_captured_t=5.0)
        assert q5 == pytest.approx(5.0 * q1)

    def test_electricity_demand(self, unit):
        """0.30 MWh per tCO2 captured."""
        e = unit.electricity_demand_mw(co2_captured_t=1.0)
        assert e == pytest.approx(0.30)

    def test_recovered_heat(self, unit):
        """65% of regeneration heat is recoverable (Beiron 2023)."""
        q_recovered = unit.recovered_heat_mw(co2_captured_t=1.0)
        q_regeneration = unit.heat_demand_mw(co2_captured_t=1.0)
        assert q_recovered == pytest.approx(0.65 * q_regeneration)

    def test_zero_capture_zero_demand(self, unit):
        assert unit.heat_demand_mw(0.0) == pytest.approx(0.0)
        assert unit.electricity_demand_mw(0.0) == pytest.approx(0.0)
        assert unit.recovered_heat_mw(0.0) == pytest.approx(0.0)

    def test_recovered_heat_less_than_input(self, unit):
        """Recovered heat < regeneration heat (2nd law)."""
        for t in [0.5, 2.0, 10.0]:
            assert unit.recovered_heat_mw(t) < unit.heat_demand_mw(t)

    def test_custom_parameters(self):
        unit = CarbonCaptureUnit(
            capture_rate=0.95,
            regeneration_heat_gj_per_tco2=2.5,
            electricity_mwh_per_tco2=0.25,
            heat_recovery_fraction=0.70,
        )
        assert unit.capture_rate == 0.95
        q = unit.heat_demand_mw(1.0)
        assert q == pytest.approx(2.5 / 3.6, rel=0.01)


