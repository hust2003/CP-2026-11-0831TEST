"""thermanexus.analysis.emissions 的测试 — 排放指标。"""

import pytest

from thermanexus.analysis.emissions import emission_intensity, total_emissions


def _make_result(**overrides):
    data = {
        "total_emission_tco2": 5000.0,
        "total_heat_delivered_mwh": 10_000.0,
    }
    data.update(overrides)
    return data


class TestTotalEmissions:
    def test_positive(self):
        result = _make_result(total_emission_tco2=5000.0)
        assert total_emissions(result, config=None) == pytest.approx(5000.0)

    def test_zero(self):
        result = _make_result(total_emission_tco2=0.0)
        assert total_emissions(result, config=None) == 0.0


class TestEmissionIntensity:
    def test_basic(self):
        result = _make_result(total_emission_tco2=5000.0, total_heat_delivered_mwh=10_000.0)
        assert emission_intensity(result, config=None) == pytest.approx(0.5)

    def test_zero_heat_raises(self):
        result = _make_result(total_heat_delivered_mwh=0.0)
        with pytest.raises(ValueError, match="must be positive"):
            emission_intensity(result, config=None)

    def test_intensity_nonnegative(self):
        result = _make_result(total_emission_tco2=0.0, total_heat_delivered_mwh=100.0)
        assert emission_intensity(result, config=None) >= 0
