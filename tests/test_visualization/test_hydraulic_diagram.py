"""Tests for hydraulic_diagram.py."""

import os
import tempfile

import pytest

from thermanexus.physics.network import HydraulicCheckReport
from thermanexus.visualization.hydraulic_diagram import plot_hydraulic_diagram


def _make_report(
    pressures: dict[str, float],
    temps: dict[str, float] | None = None,
    critical_path: list[str] | None = None,
) -> HydraulicCheckReport:
    """Create a minimal HydraulicCheckReport for testing."""
    return HydraulicCheckReport(
        is_feasible=True,
        max_velocity_m_s=1.0,
        min_node_pressure_bar=min(pressures.values()),
        critical_path=critical_path or [],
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


class TestPlotHydraulicDiagram:
    """Tests for plot_hydraulic_diagram()."""

    def test_basic_plot(self):
        """Test basic diagram generation."""
        report = _make_report(
            pressures={"source": 5.0, "user1": 3.0, "user2": 2.5},
        )
        fig = plot_hydraulic_diagram(report)
        assert fig is not None

    def test_empty_pressures(self):
        """Test with empty pressure data."""
        report = _make_report(pressures={"dummy": 1.0})
        report.node_pressures_bar = {}  # Force empty
        fig = plot_hydraulic_diagram(report)
        assert fig is not None

    def test_critical_path_highlight(self):
        """Test critical path node highlighting."""
        report = _make_report(
            pressures={"source": 5.0, "user1": 3.0, "user2": 2.5},
            critical_path=["source", "user1"],
        )
        fig = plot_hydraulic_diagram(report)
        assert fig is not None

    def test_save_to_file(self):
        """Test saving diagram to file."""
        report = _make_report(
            pressures={"source": 5.0, "user1": 3.0},
        )
        fig = plot_hydraulic_diagram(report)
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            fig.savefig(f.name)
            assert os.path.exists(f.name)
            assert os.path.getsize(f.name) > 0
        os.unlink(f.name)
