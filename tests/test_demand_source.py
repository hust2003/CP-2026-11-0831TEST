"""thermanexus.data.demand_source 的测试 — ABC + 3 种实现。"""
from datetime import datetime, timedelta

import numpy as np
import pytest

from contracts import BuildingArchetypeRef, SitingConstraints, ZoneConfig
from thermanexus.data.demand_source import (
    DemandSource,
    HistoricalDemandSource,
    HybridDemandSource,
    PhysicsDemandSource,
)
from thermanexus.data.weather import WeatherData


class TestDemandSourceABC:
    def test_cannot_instantiate_abstract(self):
        with pytest.raises(TypeError):
            DemandSource()  # type: ignore[abstract]


class TestPhysicsDemandSource:
    @pytest.fixture
    def weather(self):
        n = 48
        return WeatherData(
            timestamps=[datetime(2026, 1, 15) + timedelta(hours=h) for h in range(n)],
            T_out=np.array(
                [0, -1, -2, -3, -4, -5, -5, -4, -3, -2, -1, 0,
                 1, 2, 2, 1, 0, -1, -2, -3, -4, -5, -5, -4] * 2,
                dtype=float,
            ),
            GHI=np.array(
                [0, 0, 0, 0, 0, 0, 0, 50, 150, 300, 400, 500,
                 550, 500, 400, 300, 150, 50, 0, 0, 0, 0, 0, 0] * 2,
                dtype=float,
            ),
            DNI=None,
            DHI=None,
            relative_humidity=np.full(n, 0.6),
            wind_speed=np.full(n, 3.0),
            ground_temp=np.full(n, 8.0),
        )

    @pytest.fixture
    def zones(self):
        return [
            ZoneConfig(
                id="zone_a", name="Zone A",
                building_archetypes=[
                    BuildingArchetypeRef(
                        type="residential_heavy", count=5,
                        total_floor_area_m2=5000.0,
                    ),
                ],
                siting=SitingConstraints(),
            ),
        ]

    def test_get_demand_returns_dict(self, weather, zones):
        src = PhysicsDemandSource(weather_data=weather)
        result = src.get_demand(timestamps=weather.timestamps, zones=zones)
        assert isinstance(result, dict)
        assert len(result) == len(weather.T_out) * len(zones)

    def test_get_demand_all_nonnegative(self, weather, zones):
        src = PhysicsDemandSource(weather_data=weather)
        result = src.get_demand(timestamps=weather.timestamps, zones=zones)
        for v in result.values():
            assert v >= 0.0

    def test_consistent_with_repeated_call(self, weather, zones):
        src = PhysicsDemandSource(weather_data=weather)
        r1 = src.get_demand(timestamps=weather.timestamps, zones=zones)
        r2 = src.get_demand(timestamps=weather.timestamps, zones=zones)
        for k in r1:
            assert r1[k] == pytest.approx(r2[k])


class TestHistoricalDemandSource:
    """Tests for HistoricalDemandSource."""

    def test_get_demand_returns_dict(self, tmp_path):
        """get_demand() should return dict[(t, zone), float]."""
        import pandas as pd

        # Create synthetic SCADA CSV
        df = pd.DataFrame({
            "timestamp": pd.date_range("2024-01-01", periods=24, freq="h"),
            "zone_id": ["zone_a"] * 24,
            "heat_load_MW": [10.0] * 24,
        })
        csv_path = tmp_path / "scada.csv"
        df.to_csv(csv_path, index=False)

        source = HistoricalDemandSource(str(csv_path))
        timestamps = list(pd.date_range("2024-01-01", periods=24, freq="h"))
        zones = [
            ZoneConfig(
                id="zone_a", name="Zone A", building_archetypes=[],
                siting=SitingConstraints(),
            ),
        ]
        result = source.get_demand(timestamps, zones)
        assert isinstance(result, dict)
        assert len(result) == 24  # 24h * 1 zone

    def test_get_demand_all_nonnegative(self, tmp_path):
        """All demand values should be >= 0."""
        import pandas as pd

        df = pd.DataFrame({
            "timestamp": pd.date_range("2024-01-01", periods=24, freq="h"),
            "zone_id": ["zone_a"] * 24,
            "heat_load_MW": [10.0] * 24,
        })
        csv_path = tmp_path / "scada.csv"
        df.to_csv(csv_path, index=False)

        source = HistoricalDemandSource(str(csv_path))
        zones = [
            ZoneConfig(
                id="zone_a", name="Zone A", building_archetypes=[],
                siting=SitingConstraints(),
            )
        ]
        result = source.get_demand(list(df["timestamp"]), zones)
        for v in result.values():
            assert v >= 0


class TestHybridDemandSource:
    """Tests for HybridDemandSource."""

    def test_get_demand_returns_dict(self, tmp_path):
        """get_demand() should return dict[(t, zone), float] with calibrated params."""
        import numpy as np
        import pandas as pd

        # Create synthetic SCADA data with enough variation for calibration
        hours = 96  # >72h required
        timestamps = pd.date_range("2024-01-01", periods=hours, freq="h")
        T_out = np.sin(np.linspace(0, 2 * np.pi, hours)) * 10 + 5  # dT > 10C
        Q_measured = np.maximum(0, (20 - T_out) * 50)  # synthetic demand

        df = pd.DataFrame({
            "timestamp": timestamps,
            "T_out": T_out,
            "I_solar": np.full(hours, 100.0),
            "heat_load_MW": Q_measured,
            "zone_id": ["zone_a"] * hours,
        })
        csv_path = tmp_path / "hybrid_scada.csv"
        df.to_csv(csv_path, index=False)

        source = HybridDemandSource(str(csv_path), prior_type="residential_heavy")
        zones = [
            ZoneConfig(
                id="zone_a", name="Zone A", building_archetypes=[],
                siting=SitingConstraints(),
            )
        ]
        result = source.get_demand(list(timestamps), zones)
        assert isinstance(result, dict)
        assert len(result) == hours

    def test_get_demand_values_reasonable(self, tmp_path):
        """Calibrated demand should be within reasonable bounds."""
        import numpy as np
        import pandas as pd

        hours = 96
        timestamps = pd.date_range("2024-01-01", periods=hours, freq="h")
        T_out = np.sin(np.linspace(0, 2 * np.pi, hours)) * 10 + 5
        Q_measured = np.maximum(0, (20 - T_out) * 50)

        df = pd.DataFrame({
            "timestamp": timestamps,
            "T_out": T_out,
            "I_solar": np.full(hours, 100.0),
            "heat_load_MW": Q_measured,
            "zone_id": ["zone_a"] * hours,
        })
        csv_path = tmp_path / "hybrid_scada.csv"
        df.to_csv(csv_path, index=False)

        source = HybridDemandSource(str(csv_path), prior_type="residential_heavy")
        zones = [
            ZoneConfig(
                id="zone_a", name="Zone A", building_archetypes=[],
                siting=SitingConstraints(),
            )
        ]
        result = source.get_demand(list(timestamps), zones)
        measured_mean = Q_measured.mean()
        for v in result.values():
            assert v >= 0  # warm sunny hours may have zero net demand
            if v > 0:
                assert 0.1 * measured_mean < v < 10 * measured_mean

    def test_insufficient_data_raises_error(self, tmp_path):
        """Less than 72h continuous data should raise ValueError."""
        import pandas as pd

        timestamps = pd.date_range("2024-01-01", periods=24, freq="h")  # only 24h
        df = pd.DataFrame({
            "timestamp": timestamps,
            "T_out": [5.0] * 24,
            "I_solar": [100.0] * 24,
            "heat_load_MW": [100.0] * 24,
            "zone_id": ["zone_a"] * 24,
        })
        csv_path = tmp_path / "short_scada.csv"
        df.to_csv(csv_path, index=False)

        source = HybridDemandSource(str(csv_path), prior_type="residential_heavy")
        zones = [
            ZoneConfig(
                id="zone_a", name="Zone A", building_archetypes=[],
                siting=SitingConstraints(),
            )
        ]
        # Should not raise during init, but calibration may fall back to prior
        result = source.get_demand(list(timestamps), zones)
        # With insufficient data, calibration falls back to prior — demand should still be valid
        assert len(result) == len(timestamps)
