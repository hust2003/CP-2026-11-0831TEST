"""Tests for safety_violations.py (教材§9.4五项基本要求)."""

from thermanexus.analysis.safety_violations import (
    SafetyViolation,
    SafetyViolationReport,
    _vapor_pressure,
    check_safety_violations,
)
from thermanexus.physics.network import HydraulicCheckReport


def _make_report(
    pressures: dict[str, float],
    temps: dict[str, float] | None = None,
) -> HydraulicCheckReport:
    """Create a minimal HydraulicCheckReport for testing."""
    return HydraulicCheckReport(
        is_feasible=True,
        max_velocity_m_s=1.0,
        min_node_pressure_bar=min(pressures.values()) if pressures else 0.0,
        critical_path=[],
        required_pump_head_bar=10.0,
        pump_power_kw=10.0,
        violating_pipes=[],
        node_pressures_bar=pressures,
        pipe_velocities_m_s={},
        pipe_flows_kg_s={},
        iterations=10,
        residual=1e-6,
        residual_kg_s=0.001,
        flow_scale_kg_s=1.0,
        pipe_outlet_temps_c={},
        node_temps_c=temps or {n: 75.0 for n in pressures},
        pipe_heat_loss_kw={},
        total_heat_loss_kw=10.0,
        min_return_temp_c=45.0,
    )


class TestVaporPressure:
    """Tests for _vapor_pressure()."""

    def test_known_values(self):
        """Test known values from textbook table 9-4."""
        assert _vapor_pressure(100.0) == 1.013
        assert _vapor_pressure(150.0) == 4.759
        assert _vapor_pressure(200.0) == 15.54

    def test_interpolation(self):
        """Test linear interpolation between known points."""
        # 110°C → 1.433 bar
        assert abs(_vapor_pressure(110.0) - 1.433) < 0.01
        # 105°C → midpoint between 100°C and 110°C
        p_105 = _vapor_pressure(105.0)
        assert 1.013 < p_105 < 1.433

    def test_out_of_range(self):
        """Test out-of-range temperatures."""
        # Below 100°C → clamped to 100°C value
        assert _vapor_pressure(80.0) == 1.013
        # Above 200°C → clamped to 200°C value
        assert _vapor_pressure(250.0) == 15.54


class TestCheckSafetyViolations:
    """Tests for check_safety_violations()."""

    def test_all_safe(self):
        """Test system with all safety requirements satisfied."""
        report = _make_report(
            pressures={"source": 3.5, "user1": 2.5, "user2": 2.0},
            temps={"source": 75.0, "user1": 60.0, "user2": 55.0},
        )
        result = check_safety_violations(report)
        assert result.is_safe
        assert len(result.violations) == 0

    def test_vaporization_violation(self):
        """Test vaporization detection (temp > 100°C, low pressure)."""
        report = _make_report(
            pressures={"source": 1.0},  # Low pressure
            temps={"source": 150.0},  # High temperature
        )
        result = check_safety_violations(report)
        assert not result.is_safe
        vapor_violations = [
            v for v in result.violations if v.violation_type == "vaporization"
        ]
        assert len(vapor_violations) == 1
        assert vapor_violations[0].margin < 0

    def test_emptying_violation(self):
        """Test emptying detection (pressure too low)."""
        report = _make_report(
            pressures={"user1": 0.1},  # Very low pressure
            temps={"user1": 75.0},
        )
        result = check_safety_violations(report)
        assert not result.is_safe
        emptying_violations = [
            v for v in result.violations if v.violation_type == "emptying"
        ]
        assert len(emptying_violations) == 1

    def test_overpressure_violation(self):
        """Test overpressure detection (pressure too high)."""
        report = _make_report(
            pressures={"user1": 5.0},  # Exceeds 4 bar limit
            temps={"user1": 75.0},
        )
        result = check_safety_violations(report)
        assert not result.is_safe
        overpressure_violations = [
            v for v in result.violations if v.violation_type == "overpressure"
        ]
        assert len(overpressure_violations) == 1

    def test_multiple_violations(self):
        """Test multiple violations at different nodes."""
        report = _make_report(
            pressures={
                "source": 5.0,  # Safe
                "user1": 0.1,  # Emptying
                "user2": 5.0,  # Overpressure
            },
            temps={"source": 75.0, "user1": 75.0, "user2": 75.0},
        )
        result = check_safety_violations(report)
        assert not result.is_safe
        assert len(result.violations) >= 2

    def test_custom_limits(self):
        """Test custom pressure limits."""
        report = _make_report(
            pressures={"user1": 3.0},
            temps={"user1": 75.0},
        )
        # With default 4 bar limit → safe
        result = check_safety_violations(report)
        assert result.is_safe
        # With 2 bar limit → overpressure
        result = check_safety_violations(report, max_pressure_bar=2.0)
        assert not result.is_safe

    def test_min_margin(self):
        """Test minimum margin calculation."""
        report = _make_report(
            pressures={"user1": 0.1},  # Very low
            temps={"user1": 75.0},
        )
        result = check_safety_violations(report)
        assert result.min_margin_bar < 0


class TestFloorSurfaceTempCheck:
    """Tests for floor radiation surface temperature limit (教材§2 表1-13)."""

    def test_no_floor_temps_skips_check(self):
        """Not providing floor_surface_temps_c skips the check (backward compat)."""
        report = _make_report(
            pressures={"user1": 2.0},
            temps={"user1": 75.0},
        )
        result = check_safety_violations(report)
        assert result.is_safe
        floor_violations = [
            v for v in result.violations if v.violation_type == "floor_surface_temp"
        ]
        assert len(floor_violations) == 0

    def test_floor_temp_within_limit(self):
        """Floor surface temp below 29°C limit → safe."""
        report = _make_report(
            pressures={"user1": 2.0},
            temps={"user1": 75.0},
        )
        result = check_safety_violations(
            report,
            floor_surface_temps_c={"zone1": 25.0, "zone2": 28.0},
        )
        floor_violations = [
            v for v in result.violations if v.violation_type == "floor_surface_temp"
        ]
        assert len(floor_violations) == 0
        assert result.is_safe

    def test_floor_temp_exceeds_limit(self):
        """Floor surface temp exceeds 29°C limit → violation."""
        report = _make_report(
            pressures={"user1": 2.0},
            temps={"user1": 75.0},
        )
        result = check_safety_violations(
            report,
            floor_surface_temps_c={"zone1": 30.0},  # > 29°C
        )
        assert not result.is_safe
        floor_violations = [
            v for v in result.violations if v.violation_type == "floor_surface_temp"
        ]
        assert len(floor_violations) == 1
        assert floor_violations[0].margin < 0
        assert floor_violations[0].value == 30.0
        assert floor_violations[0].limit == 29.0

    def test_floor_temp_short_stay_limit(self):
        """Short-stay area uses 32°C limit (教材§2 表1-13)."""
        report = _make_report(
            pressures={"user1": 2.0},
            temps={"user1": 75.0},
        )
        # 30°C < 32°C short-stay limit → safe
        result = check_safety_violations(
            report,
            floor_surface_temps_c={"zone1": 30.0},
            floor_temp_limit_c=32.0,
        )
        floor_violations = [
            v for v in result.violations if v.violation_type == "floor_surface_temp"
        ]
        assert len(floor_violations) == 0

        # 33°C > 32°C short-stay limit → violation
        result = check_safety_violations(
            report,
            floor_surface_temps_c={"zone1": 33.0},
            floor_temp_limit_c=32.0,
        )
        floor_violations = [
            v for v in result.violations if v.violation_type == "floor_surface_temp"
        ]
        assert len(floor_violations) == 1

    def test_floor_temp_unoccupied_limit(self):
        """Unoccupied area uses 42°C limit (教材§2 表1-13)."""
        report = _make_report(
            pressures={"user1": 2.0},
            temps={"user1": 75.0},
        )
        # 40°C < 42°C unoccupied limit → safe
        result = check_safety_violations(
            report,
            floor_surface_temps_c={"zone1": 40.0},
            floor_temp_limit_c=42.0,
        )
        assert result.is_safe

        # 43°C > 42°C unoccupied limit → violation
        result = check_safety_violations(
            report,
            floor_surface_temps_c={"zone1": 43.0},
            floor_temp_limit_c=42.0,
        )
        assert not result.is_safe

    def test_multiple_zones_mixed(self):
        """Multiple zones: some safe, some violating."""
        report = _make_report(
            pressures={"user1": 2.0},
            temps={"user1": 75.0},
        )
        result = check_safety_violations(
            report,
            floor_surface_temps_c={
                "zone1": 25.0,  # Safe
                "zone2": 30.0,  # Violation (>29)
                "zone3": 28.0,  # Safe
            },
        )
        floor_violations = [
            v for v in result.violations if v.violation_type == "floor_surface_temp"
        ]
        assert len(floor_violations) == 1
        assert floor_violations[0].node == "zone2"

    def test_floor_temp_combined_with_pressure_violations(self):
        """Floor temp check works alongside pressure safety checks."""
        report = _make_report(
            pressures={"user1": 5.0},  # Overpressure
            temps={"user1": 75.0},
        )
        result = check_safety_violations(
            report,
            floor_surface_temps_c={"zone1": 30.0},  # Floor temp violation
        )
        assert not result.is_safe
        violation_types = {v.violation_type for v in result.violations}
        assert "overpressure" in violation_types
        assert "floor_surface_temp" in violation_types
