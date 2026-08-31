"""thermanexus.data.weather 的测试 — WeatherData、辐照度、degree_hours。"""
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from thermanexus.data.weather import (
    WeatherData,
    _season_date_range,
    degree_hours,
    plane_irradiance_auto,
    plane_irradiance_isotropic,
    plane_irradiance_perez,
)

# ---------------------------------------------------------------------------
# WeatherData
# ---------------------------------------------------------------------------

class TestWeatherData:
    def test_construction(self):
        n = 24
        w = WeatherData(
            timestamps=[datetime(2026, 1, 15, h) for h in range(n)],
            T_out=np.full(n, -5.0),
            GHI=np.full(n, 200.0),
            DNI=np.full(n, 150.0),
            DHI=np.full(n, 50.0),
            relative_humidity=np.full(n, 0.65),
            wind_speed=np.full(n, 3.0),
            ground_temp=np.full(n, 8.0),
        )
        assert len(w.timestamps) == 24
        assert w.T_out[0] == pytest.approx(-5.0)
        assert w.DNI is not None
        assert w.DHI is not None

    def test_dni_dhi_optional(self):
        n = 10
        w = WeatherData(
            timestamps=[datetime(2026, 1, 1, h) for h in range(n)],
            T_out=np.full(n, 0.0),
            GHI=np.full(n, 100.0),
            DNI=None,
            DHI=None,
            relative_humidity=np.full(n, 0.5),
            wind_speed=np.full(n, 2.0),
            ground_temp=np.full(n, 10.0),
        )
        assert w.DNI is None
        assert w.DHI is None


# ---------------------------------------------------------------------------
# degree_hours
# ---------------------------------------------------------------------------

class TestDegreeHours:
    def test_heating_demand(self):
        T_out = np.array([-10.0, 0.0, 10.0, 18.0, 20.0, 25.0])
        dh = degree_hours(T_out, T_base=18.0)
        expected = np.array([28.0, 18.0, 8.0, 0.0, 0.0, 0.0])
        np.testing.assert_array_almost_equal(dh, expected)

    def test_all_values_nonnegative(self):
        T_out = np.random.uniform(-30, 40, size=1000)
        dh = degree_hours(T_out, T_base=15.0)
        assert np.all(dh >= 0.0)

    def test_custom_base(self):
        T_out = np.array([5.0, 10.0, 15.0])
        dh = degree_hours(T_out, T_base=10.0)
        expected = np.array([5.0, 0.0, 0.0])
        np.testing.assert_array_almost_equal(dh, expected)


# ---------------------------------------------------------------------------
# plane_irradiance_isotropic
# ---------------------------------------------------------------------------

class TestPlaneIrradianceIsotropic:
    def test_horizontal_surface_equals_GHI(self):
        """Tilt=0 → plane irradiance ≈ GHI during daytime."""
        # Use daytime hours only (8-16) to avoid night-zero artifact
        GHI = np.full(9, 500.0)
        timestamps = [datetime(2026, 3, 21, h) for h in range(8, 17)]
        result = plane_irradiance_isotropic(
            GHI=GHI, lat=39.9, timestamps=timestamps, tilt=0.0, azimuth=180.0,
        )
        assert result.shape == (9,)
        assert np.allclose(result, GHI, rtol=0.05)

    def test_output_shape(self):
        n = 48
        GHI = np.random.uniform(0, 800, size=n)
        timestamps = [datetime(2026, 1, 15, h % 24) for h in range(n)]
        result = plane_irradiance_isotropic(
            GHI=GHI, lat=39.9, timestamps=timestamps, tilt=45.0, azimuth=180.0,
        )
        assert len(result) == n
        assert np.all(result >= 0.0)

    def test_night_zero(self):
        """At midnight, GHI=0 → plane irradiance=0."""
        n = 6
        GHI = np.zeros(n)
        timestamps = [datetime(2026, 1, 15, h) for h in range(n)]
        result = plane_irradiance_isotropic(
            GHI=GHI, lat=39.9, timestamps=timestamps, tilt=45.0, azimuth=180.0,
        )
        assert np.all(result == pytest.approx(0.0))


# ---------------------------------------------------------------------------
# plane_irradiance_perez
# ---------------------------------------------------------------------------

class TestPlaneIrradiancePerez:
    def test_output_shape(self):
        n = 24
        GHI = np.full(n, 400.0)
        DNI = np.full(n, 300.0)
        DHI = np.full(n, 100.0)
        timestamps = [datetime(2026, 3, 21, h) for h in range(n)]
        result = plane_irradiance_perez(
            GHI=GHI, DNI=DNI, DHI=DHI,
            lat=39.9, timestamps=timestamps, tilt=45.0, azimuth=180.0,
        )
        assert len(result) == n
        assert np.all(result >= 0.0)

    def test_north_vs_south_winter(self):
        """Winter: south-facing receives 5-8x more than north-facing."""
        n = 24
        GHI = np.full(n, 200.0)
        DNI = np.full(n, 300.0)
        DHI = np.full(n, 50.0)
        timestamps = [datetime(2026, 1, 15, h) for h in range(n)]  # winter
        I_south = plane_irradiance_perez(
            GHI=GHI, DNI=DNI, DHI=DHI,
            lat=39.9, timestamps=timestamps, tilt=90.0, azimuth=180.0,
        )
        I_north = plane_irradiance_perez(
            GHI=GHI, DNI=DNI, DHI=DHI,
            lat=39.9, timestamps=timestamps, tilt=90.0, azimuth=0.0,
        )
        ratio = np.mean(I_south) / max(np.mean(I_north), 0.01)
        assert ratio > 3.0


# ---------------------------------------------------------------------------
# plane_irradiance_auto
# ---------------------------------------------------------------------------

class TestPlaneIrradianceAuto:
    def test_uses_perez_when_components_available(self):
        n = 10
        GHI = np.full(n, 400.0)
        DNI = np.full(n, 300.0)
        DHI = np.full(n, 100.0)
        timestamps = [datetime(2026, 3, 21, 12 + h) for h in range(n)]
        result = plane_irradiance_auto(
            GHI=GHI, DNI=DNI, DHI=DHI,
            lat=39.9, timestamps=timestamps, tilt=45.0, azimuth=180.0,
        )
        perez_result = plane_irradiance_perez(
            GHI=GHI, DNI=DNI, DHI=DHI,
            lat=39.9, timestamps=timestamps, tilt=45.0, azimuth=180.0,
        )
        assert len(result) == n
        np.testing.assert_array_equal(result, perez_result)

    def test_falls_back_to_isotropic(self):
        n = 10
        GHI = np.full(n, 400.0)
        timestamps = [datetime(2026, 3, 21, 12 + h) for h in range(n)]
        result = plane_irradiance_auto(
            GHI=GHI, DNI=None, DHI=None,
            lat=39.9, timestamps=timestamps, tilt=45.0, azimuth=180.0,
        )
        assert len(result) == n
        assert np.all(result >= 0.0)


# ---------------------------------------------------------------------------
# _season_date_range
# ---------------------------------------------------------------------------

class TestSeasonDateRange:
    def test_cross_year_northern(self):
        start, end = _season_date_range(2026, "10-15", "04-15")
        assert start == "2026-10-15"
        assert end == "2027-04-15"

    def test_same_year(self):
        start, end = _season_date_range(2026, "06-01", "09-30")
        assert start == "2026-06-01"
        assert end == "2026-09-30"


# ---------------------------------------------------------------------------
# load_weather
# ---------------------------------------------------------------------------

class TestLoadWeather:
    def test_returns_weather_data(self):
        """load_weather() should return WeatherData with correct shapes."""
        from thermanexus.data.weather import load_weather

        w = load_weather(40.0, 116.0, 2024)
        assert isinstance(w, WeatherData)
        assert len(w.timestamps) > 0
        assert len(w.T_out) == len(w.timestamps)
        assert len(w.GHI) == len(w.timestamps)
        assert w.DNI is None  # synthetic fallback doesn't produce DNI
        assert w.DHI is None

    def test_cross_year_season(self):
        """Cross-year heating season should produce ~151 days of data."""
        from thermanexus.data.weather import load_weather

        w = load_weather(40.0, 116.0, 2024, season_start="10-15", season_end="04-15")
        hours = len(w.timestamps)
        assert 3500 < hours < 4500  # ~151 days * 24h
        assert w.T_out.min() < 0  # Beijing winter has sub-zero temps
        assert w.GHI.max() > 0  # some solar during the day

    def test_caching(self):
        """load_weather LRU cache should return same object on repeated calls."""
        from thermanexus.data.weather import load_weather

        w1 = load_weather(40.0, 116.0, 2024)
        w2 = load_weather(40.0, 116.0, 2024)
        assert w1 is w2  # LRU cache returns identical object

    def test_full_year_synthetic_heating_year(self):
        """Synthetic fallback for full_year=True spans the full heating year
        (8760 h, 2024-11-01 → 2025-10-31) — same window as the _hy files."""
        from thermanexus.data.weather import load_weather

        w = load_weather(40.0, 116.0, 2024, full_year=True)
        assert len(w.timestamps) == 8760
        assert w.timestamps[0] == datetime(2024, 11, 1, 0)
        assert w.timestamps[-1] == datetime(2025, 10, 31, 23)


# ---------------------------------------------------------------------------
# load_weather -- local ERA5 parquet chain
# ---------------------------------------------------------------------------

def _write_weather_parquet(
    path: Path,
    lat: float = 30.75,
    lon: float = 103.867,
    station_id: int = 56187,
    year: int = 2024,
    t_offset: float = 0.0,
    hy: bool = False,
) -> Path:
    """Hand-built hourly ERA5-shaped parquet fixture (naive local time).

    ``hy=True`` writes a heating-year series (``{station}_{year}_hy.parquet``,
    11-01 → next-year 10-31, 8760 h, F2 fix); otherwise a calendar-year file
    (``{station}_{year}.parquet``, 8784/8760 h).  Constant values
    (T_out=5, ground=8, DNI=250...) prove that load_weather prefers the
    local file over the synthetic sinusoid.
    """
    import pandas as pd

    if hy:
        hours = 8760
        times = pd.date_range(f"{year}-11-01", periods=hours, freq="h")
    else:
        hours = 8784 if year % 4 == 0 else 8760
        times = pd.date_range(f"{year}-01-01", periods=hours, freq="h")
    n = len(times)
    df = pd.DataFrame({
        "time": times,
        "temperature_2m": np.full(n, 5.0 + t_offset),
        "shortwave_radiation": np.full(n, 300.0),
        "direct_normal_irradiance": np.full(n, 250.0),
        "diffuse_radiation": np.full(n, 60.0),
        "relative_humidity_2m": np.full(n, 55.0),
        "wind_speed_10m": np.full(n, 4.0),
        "soil_temperature_0_to_7cm": np.full(n, 8.0 + t_offset),
        "station_id": station_id,
        "lat": lat,
        "lon": lon,
    })
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, index=False)
    return path


class TestLocalWeatherChain:
    def test_load_prefers_local_file(self, tmp_path):
        """A parquet file within MAX_STATION_DISTANCE_KM wins over synthetic."""
        from thermanexus.data.weather import load_weather

        _write_weather_parquet(tmp_path / "weather" / "56187_2024.parquet")
        w = load_weather(30.75, 103.867, 2024, "11-01", "03-31",
                         data_root=tmp_path / "weather")
        # constant fixture values differ from the synthetic sinusoid
        assert np.all(w.T_out == 5.0)
        assert np.all(w.ground_temp == 8.0)
        assert w.DNI is not None and np.all(w.DNI == 250.0)
        assert w.DHI is not None
        assert w.relative_humidity[0] == pytest.approx(55.0)

    def test_local_missing_falls_back_synthetic(self, tmp_path):
        """No parquet files at all -> identical to pre-WP1 behavior."""
        from thermanexus.data.weather import load_weather

        missing_dir = tmp_path / "no_such_weather_dir"
        w = load_weather(40.0, 116.0, 2024, data_root=missing_dir)
        assert isinstance(w, WeatherData)
        assert w.DNI is None
        assert w.DHI is None
        assert len(w.T_out) == len(w.timestamps)

    def test_local_too_far_falls_back_synthetic(self, tmp_path):
        """Station beyond MAX_STATION_DISTANCE_KM -> synthetic (e.g. Beijing)."""
        from thermanexus.data.weather import load_weather

        _write_weather_parquet(tmp_path / "weather" / "54823_2024.parquet",
                               lat=36.6, lon=117.0, station_id=54823)
        w = load_weather(40.0, 116.0, 2024, data_root=tmp_path / "weather")
        assert w.DNI is None  # ~390 km away -> synthetic fallback

    def test_cross_year_slice(self, tmp_path):
        """11-01..03-31 served from a 2024 file: Nov/Dec + Jan/Mar wrap.

        2024 leap: Feb-29 hour is dropped when it would land in non-leap
        2025, so the season has 3624 h — the real 2024/25 season length.
        """
        from thermanexus.data.weather import load_weather

        _write_weather_parquet(tmp_path / "weather" / "56187_2024.parquet")
        w = load_weather(30.75, 103.867, 2024, "11-01", "03-31",
                         data_root=tmp_path / "weather")
        assert w.timestamps[0] == datetime(2024, 11, 1, 0)
        assert w.timestamps[-1] == datetime(2025, 3, 31, 23)
        assert len(w.timestamps) == 3624  # Nov-Dec 61d + Jan-Mar 90d (2025 Feb)
        assert all(b > a for a, b in zip(w.timestamps, w.timestamps[1:], strict=False))

    def test_full_year(self, tmp_path):
        """full_year=True returns the heating-year series (_hy.parquet):
        2024-11-01 → 2025-10-31, 8760 h — heating segment (front 3624 h)
        + cooling segment (back 5136 h), physically consistent (F2 fix)."""
        from thermanexus.data.weather import load_weather

        _write_weather_parquet(tmp_path / "weather" / "56187_2024_hy.parquet",
                               hy=True)
        w = load_weather(30.75, 103.867, 2024, full_year=True,
                         data_root=tmp_path / "weather")
        assert len(w.timestamps) == 8760
        assert w.timestamps[0] == datetime(2024, 11, 1, 0)
        assert w.timestamps[-1] == datetime(2025, 10, 31, 23)
        # 序列前段 = 供热季（跨年窗口 11-01→03-31，2024-11 + 2025-01..03，
        # 3624h）；后段 = 制冷段（5136h）
        heating_seg = [
            ts for ts in w.timestamps
            if (ts.month, ts.day) >= (11, 1) or (ts.month, ts.day) <= (3, 31)
        ]
        assert len(heating_seg) == 3624
        assert len(w.timestamps) - len(heating_seg) == 5136
        assert all(b > a for a, b in zip(w.timestamps, w.timestamps[1:], strict=False))
        assert w.DNI is not None

    def test_calendar_file_serves_full_heating_year(self, tmp_path):
        """Backward compat: no _hy file → calendar-year file serves the full
        heating-year window (2024-11-01 → 2025-10-31) via month-day re-stamp
        (Feb-29 dropped, 8760 h)."""
        from thermanexus.data.weather import load_weather

        _write_weather_parquet(tmp_path / "weather" / "56187_2024.parquet")
        w = load_weather(30.75, 103.867, 2024, full_year=True,
                         data_root=tmp_path / "weather")
        assert len(w.timestamps) == 8760
        assert w.timestamps[0] == datetime(2024, 11, 1, 0)
        assert w.timestamps[-1] == datetime(2025, 10, 31, 23)
        assert np.all(w.T_out == 5.0)

    def test_heating_year_file_season_slice(self, tmp_path):
        """Season slice (full_year=False) from the _hy file serves the real
        cross-year window 2024-11-01 → 2025-03-31 (3624 h) — contiguous
        sub-range of the heating-year series, real timestamps, no re-stamp."""
        from thermanexus.data.weather import load_weather

        _write_weather_parquet(tmp_path / "weather" / "56187_2024_hy.parquet",
                               hy=True)
        w = load_weather(30.75, 103.867, 2024, "11-01", "03-31",
                         data_root=tmp_path / "weather")
        assert w.timestamps[0] == datetime(2024, 11, 1, 0)
        assert w.timestamps[-1] == datetime(2025, 3, 31, 23)
        assert len(w.timestamps) == 3624
        assert all(b > a for a, b in zip(w.timestamps, w.timestamps[1:], strict=False))
        assert np.all(w.T_out == 5.0)

    def test_hy_file_preferred_over_calendar(self, tmp_path):
        """Both file types present → the _hy series wins (heating-year file
        preferred over the legacy calendar-year file, F2 fix)."""
        from thermanexus.data.weather import load_weather

        _write_weather_parquet(tmp_path / "weather" / "56187_2024_hy.parquet",
                               hy=True, t_offset=10.0)
        _write_weather_parquet(tmp_path / "weather" / "56187_2024.parquet")
        w = load_weather(30.75, 103.867, 2024, full_year=True,
                         data_root=tmp_path / "weather")
        assert np.all(w.T_out == 15.0)  # _hy file (offset 10 → 5+10)

    def test_hy_clipped_window_falls_back_to_calendar(self, tmp_path):
        """Requested window starts before the _hy file coverage (10-15 →
        04-15, file starts 11-01): the clipped _hy slice (3984 h) is NOT
        returned — the calendar-year pool serves the full 4392 h window via
        month-day re-stamp (fix: 3984h → 4392h)."""
        from thermanexus.data.weather import load_weather

        _write_weather_parquet(tmp_path / "weather" / "56187_2024_hy.parquet",
                               hy=True, t_offset=10.0)
        _write_weather_parquet(tmp_path / "weather" / "56187_2024.parquet")
        w = load_weather(30.75, 103.867, 2024, "10-15", "04-15",
                         data_root=tmp_path / "weather")
        assert w.timestamps[0] == datetime(2024, 10, 15, 0)
        assert w.timestamps[-1] == datetime(2025, 4, 15, 23)
        assert len(w.timestamps) == 4392  # 183 d full window, not 3984 h clipped
        assert np.all(w.T_out == 5.0)  # calendar-year file (hy offset 10 → 15.0)
        assert all(b > a for a, b in zip(w.timestamps, w.timestamps[1:], strict=False))

    def test_hy_only_clipped_window_best_effort(self, tmp_path):
        """Only a _hy file present (new fetch_weather layout) + window before
        11-01: the calendar pool cannot serve the full window, so the clipped
        real slice (3984 h) is returned best-effort — local data wins over
        the synthetic fallback."""
        from thermanexus.data.weather import load_weather

        _write_weather_parquet(tmp_path / "weather" / "56187_2024_hy.parquet",
                               hy=True)
        w = load_weather(30.75, 103.867, 2024, "10-15", "04-15",
                         data_root=tmp_path / "weather")
        assert len(w.timestamps) == 3984  # Nov 1 → Apr 15 (166 d), not synthetic 4392
        assert w.timestamps[0] == datetime(2024, 11, 1, 0)
        assert w.timestamps[-1] == datetime(2025, 4, 15, 23)
        assert np.all(w.T_out == 5.0)  # real local data, not the synthetic sinusoid


# ---------------------------------------------------------------------------
# in_heating_season
# ---------------------------------------------------------------------------

def test_in_heating_season_cross_year_window() -> None:
    """跨年窗口（11-01→次年 03-31）闭区间语义。"""
    from thermanexus.data.weather import in_heating_season

    start, end = "11-01", "03-31"
    assert in_heating_season(datetime(2023, 11, 1), start, end)
    assert in_heating_season(datetime(2024, 1, 15), start, end)
    assert in_heating_season(datetime(2024, 3, 31), start, end)
    assert not in_heating_season(datetime(2024, 4, 1), start, end)
    assert not in_heating_season(datetime(2024, 10, 31), start, end)


def test_in_heating_season_same_year_window() -> None:
    """非跨年窗口（01-01→03-31）语义。"""
    from thermanexus.data.weather import in_heating_season

    start, end = "01-01", "03-31"
    assert in_heating_season(datetime(2023, 1, 1), start, end)
    assert in_heating_season(datetime(2023, 3, 31), start, end)
    assert not in_heating_season(datetime(2023, 4, 1), start, end)
