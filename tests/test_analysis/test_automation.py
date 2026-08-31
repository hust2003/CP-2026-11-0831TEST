"""Tests for automation.py (教材§17 自动化/SCADA)."""

from thermanexus.analysis.automation import (
    ForecastResult,
    feedforward_pid,
    heat_load_forecast_24h,
    hydraulic_balance_control,
)


class TestHeatLoadForecast24h:
    """Tests for heat_load_forecast_24h()."""

    def test_output_length(self):
        """Test forecast returns 24 values."""
        result = heat_load_forecast_24h([100.0] * 24, [5.0] * 24)
        assert len(result.hourly_loads) == 24

    def test_non_negative(self):
        """Test forecast is non-negative."""
        result = heat_load_forecast_24h([100.0] * 24, [5.0] * 24)
        assert all(v >= 0 for v in result.hourly_loads)

    def test_cold_weather_increases_load(self):
        """Test cold weather increases load."""
        warm = heat_load_forecast_24h([100.0] * 24, [15.0] * 24)
        cold = heat_load_forecast_24h([100.0] * 24, [-5.0] * 24)
        assert sum(cold.hourly_loads) > sum(warm.hourly_loads)


class TestHydraulicBalanceControl:
    """Tests for hydraulic_balance_control()."""

    def test_basic_control(self):
        """Test basic pressure balance control."""
        state = {"source": 4.0, "user1": 2.0, "user2": 1.5}
        actions = hydraulic_balance_control(state, target_pressure_bar=3.0)
        assert "source" in actions
        assert "user1" in actions
        assert "user2" in actions

    def test_lowest_node_gets_most_adjustment(self):
        """Test lowest pressure node gets most adjustment."""
        state = {"source": 4.0, "user1": 2.0, "user2": 1.0}
        actions = hydraulic_balance_control(state, target_pressure_bar=3.0)
        # user2 has lowest pressure → highest adjustment
        assert actions["user2"] >= actions["user1"]

    def test_empty_state(self):
        """Test empty state returns empty dict."""
        actions = hydraulic_balance_control({})
        assert len(actions) == 0


class TestFeedforwardPID:
    """Tests for feedforward_pid()."""

    def test_basic_pid(self):
        """Test basic PID computation."""
        output, integral = feedforward_pid(100.0, 80.0)
        assert output > 0  # Positive error → positive output

    def test_zero_error(self):
        """Test zero error → small output."""
        output, _ = feedforward_pid(80.0, 80.0)
        assert abs(output) < 1e-6

    def test_integral_anti_windup(self):
        """Test integral anti-windup."""
        _, integral = feedforward_pid(100.0, 0.0, integral=10.0)
        assert integral <= 10.0  # Clamped to max 10

    def test_negative_error(self):
        """Test negative error → negative output."""
        output, _ = feedforward_pid(80.0, 100.0)
        assert output < 0
