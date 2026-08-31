"""thermasim.generation.weather 的测试 — generate_weather 合成天气。"""


import numpy as np
import pytest

from contracts.boundary import WeatherProfile
from thermasim.generation.weather import generate_weather

# ---------------------------------------------------------------------------
# Output validation
# ---------------------------------------------------------------------------


class TestOutputShape:
    """Output structure matches WeatherProfile schema."""

    def test_weather_profile_model_validate(self):
        """generate_weather output must pass WeatherProfile.model_validate."""
        result = generate_weather(lat=39.9, lng=116.4, timesteps=list(range(168)))
        validated = WeatherProfile.model_validate(result)
        assert isinstance(validated, WeatherProfile)

    @pytest.mark.parametrize("n_hours", [1, 24, 168, 720])
    def test_output_length_matches_timesteps(self, n_hours):
        """All output arrays have length T = len(timesteps)."""
        timesteps = list(range(n_hours))
        result = generate_weather(lat=39.9, lng=116.4, timesteps=timesteps)
        assert len(result.timesteps) == n_hours
        assert len(result.T_ambient) == n_hours
        assert len(result.GHI) == n_hours
        assert len(result.wind_speed) == n_hours

    def test_timesteps_preserved(self):
        """Timesteps returned unchanged."""
        timesteps = [10, 11, 12, 13, 14]
        result = generate_weather(lat=39.9, lng=116.4, timesteps=timesteps)
        assert result.timesteps == timesteps


# ---------------------------------------------------------------------------
# Physical reasonableness
# ---------------------------------------------------------------------------


class TestPhysicalBounds:
    """Generated values fall within physically plausible ranges."""

    def test_temperature_bounds(self):
        """All T_ambient in [-40, 45] degC."""
        result = generate_weather(lat=39.9, lng=116.4, timesteps=list(range(8760)))
        T = np.array(result.T_ambient)
        assert T.min() >= -40.0, f"T_min={T.min()} below -40"
        assert T.max() <= 45.0, f"T_max={T.max()} above 45"

    def test_ghi_bounds(self):
        """All GHI in [0, 1200] W/m2."""
        result = generate_weather(lat=39.9, lng=116.4, timesteps=list(range(8760)))
        G = np.array(result.GHI)
        assert G.min() >= 0.0, f"GHI_min={G.min()} below 0"
        assert G.max() <= 1200.0, f"GHI_max={G.max()} above 1200"

    def test_wind_speed_bounds(self):
        """All wind_speed in [0, 40] m/s."""
        result = generate_weather(lat=39.9, lng=116.4, timesteps=list(range(8760)))
        ws = np.array(result.wind_speed)
        assert ws.min() >= 0.0, f"wind_speed_min={ws.min()} below 0"
        assert ws.max() <= 40.0, f"wind_speed_max={ws.max()} above 40"

    def test_temperature_step_constraint(self):
        """Hour-to-hour temperature change within [-5, 5] degC."""
        result = generate_weather(lat=39.9, lng=116.4, timesteps=list(range(8760)))
        T = np.array(result.T_ambient)
        diffs = np.diff(T)
        assert diffs.min() >= -5.0, f"Max negative step: {diffs.min()}"
        assert diffs.max() <= 5.0, f"Max positive step: {diffs.max()}"

    def test_ghi_zero_at_night(self):
        """GHI should be zero during nighttime hours (0-5 and 20-23)."""
        # Use a single clear winter day — no cloud, low sun
        # Generate 24 hours and check that midnight GHI is 0
        result = generate_weather(lat=39.9, lng=116.4, timesteps=list(range(24)))
        G = np.array(result.GHI)
        # Night hours: 0-5 and 21-23 should be zero
        night_indices = list(range(0, 6)) + list(range(21, 24))
        assert np.all(G[night_indices] == 0.0), (
            f"GHI non-zero at night: {G[night_indices]}"
        )


class TestLatitudeEffect:
    """Temperature and GHI scale sensibly with latitude."""

    def test_colder_at_higher_latitude_winter(self):
        """Harbin (45.8N) colder than Guangzhou (23.1N) in January."""
        january_hours = list(range(0, 744))  # ~Jan
        north = generate_weather(lat=45.8, lng=126.8, timesteps=january_hours)
        south = generate_weather(lat=23.1, lng=113.3, timesteps=january_hours)
        assert np.mean(north.T_ambient) < np.mean(south.T_ambient), (
            f"Harbin Jan mean {np.mean(north.T_ambient):.1f} >= "
            f"Guangzhou Jan mean {np.mean(south.T_ambient):.1f}"
        )

    def test_hotter_at_lower_latitude_summer(self):
        """Guangzhou (23.1N) warmer than Harbin (45.8N) in July."""
        july_hours = list(range(4344, 5088))  # ~Jul
        north = generate_weather(lat=45.8, lng=126.8, timesteps=july_hours)
        south = generate_weather(lat=23.1, lng=113.3, timesteps=july_hours)
        assert np.mean(south.T_ambient) > np.mean(north.T_ambient), (
            f"Guangzhou Jul mean {np.mean(south.T_ambient):.1f} <= "
            f"Harbin Jul mean {np.mean(north.T_ambient):.1f}"
        )

    def test_seasonal_cycle_exists(self):
        """Winter months colder than summer months for same location."""
        result = generate_weather(lat=39.9, lng=116.4, timesteps=list(range(8760)))
        T = np.array(result.T_ambient)
        # Jan: hours 0-743, Jul: hours 4344-5087
        T_jan_mean = T[0:744].mean()
        T_jul_mean = T[4344:5088].mean()
        assert T_jan_mean < T_jul_mean, (
            f"Jan mean {T_jan_mean:.1f} >= Jul mean {T_jul_mean:.1f}"
        )

    def test_diurnal_cycle_exists(self):
        """Within a day, temperature varies by at least 0.5 degC."""
        # Generate 7 spring days, check each day has variation
        result = generate_weather(lat=39.9, lng=116.4, timesteps=list(range(168)))
        T = np.array(result.T_ambient)
        daily_ranges = []
        for d in range(7):
            day_T = T[d * 24 : (d + 1) * 24]
            daily_ranges.append(day_T.max() - day_T.min())
        mean_range = np.mean(daily_ranges)
        assert mean_range > 0.5, f"Mean diurnal range {mean_range:.2f} too small"


# ---------------------------------------------------------------------------
# Reproducibility
# ---------------------------------------------------------------------------


class TestReproducibility:
    """Same random_seed produces identical output."""

    def test_same_seed_same_output(self):
        """Two calls with same seed return identical arrays."""
        timesteps = list(range(720))
        r1 = generate_weather(lat=39.9, lng=116.4, timesteps=timesteps, random_seed=42)
        r2 = generate_weather(lat=39.9, lng=116.4, timesteps=timesteps, random_seed=42)
        assert r1.timesteps == r2.timesteps
        assert r1.T_ambient == r2.T_ambient
        assert r1.GHI == r2.GHI
        assert r1.wind_speed == r2.wind_speed

    def test_different_seed_different_output(self):
        """Two calls with different seeds produce different output."""
        timesteps = list(range(720))
        r1 = generate_weather(lat=39.9, lng=116.4, timesteps=timesteps, random_seed=1)
        r2 = generate_weather(lat=39.9, lng=116.4, timesteps=timesteps, random_seed=2)
        assert r1.T_ambient != r2.T_ambient

    def test_none_seed_not_equal(self):
        """None seed produces different results each call."""
        timesteps = list(range(720))
        r1 = generate_weather(lat=39.9, lng=116.4, timesteps=timesteps, random_seed=None)
        r2 = generate_weather(lat=39.9, lng=116.4, timesteps=timesteps, random_seed=None)
        # Extremely unlikely to be identical
        assert r1.T_ambient != r2.T_ambient


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


class TestEdgeCases:
    """Boundary inputs handled correctly."""

    def test_single_timestep(self):
        """Single hour produces valid output."""
        result = generate_weather(lat=39.9, lng=116.4, timesteps=[0])
        assert len(result.T_ambient) == 1
        assert isinstance(result.T_ambient[0], float)

    def test_empty_timesteps(self):
        """Empty timesteps produces empty arrays."""
        result = generate_weather(lat=39.9, lng=116.4, timesteps=[])
        assert result.timesteps == []
        assert result.T_ambient == []
        assert result.GHI == []
        assert result.wind_speed == []

    def test_non_zero_start_timesteps(self):
        """Timesteps starting at arbitrary offset."""
        timesteps = list(range(5000, 5100))
        result = generate_weather(lat=39.9, lng=116.4, timesteps=timesteps)
        assert len(result.T_ambient) == 100
        assert result.timesteps == timesteps

    def test_equatorial_latitude(self):
        """Latitude near 0 should not crash."""
        result = generate_weather(lat=0.0, lng=100.0, timesteps=list(range(720)))
        assert len(result.T_ambient) == 720
        T = np.array(result.T_ambient)
        assert T.min() >= -40.0
        assert T.max() <= 45.0
