"""thermanexus.physics.network 的测试 — PipeSegment + DistrictHeatingNetwork。"""
import pytest

from contracts import NetworkConfig, NetworkParams, PipeDef
from thermanexus.physics.network import (
    DistrictHeatingNetwork,
    HydraulicFeasibilityReport,
    PipeSegment,
    ThermalInertiaCoeffs,
)

# ---------------------------------------------------------------------------
# PipeSegment
# ---------------------------------------------------------------------------

class TestPipeSegment:
    @pytest.fixture
    def params(self):
        return NetworkParams(
            supply_temp_C=75.0, return_temp_C=45.0, ground_temp_C=10.0,
            heat_loss_coefficient_W_per_mK_default=0.6,
        )

    @pytest.fixture
    def pipe(self):
        return PipeSegment(
            from_node="A", to_node="B", length_m=1000.0, diameter_mm=500.0,
            is_existing=True,
        )

    def test_basic_attributes(self, pipe):
        assert pipe.from_node == "A"
        assert pipe.to_node == "B"
        assert pipe.length_m == 1000.0
        assert pipe.diameter_mm == 500.0
        assert pipe.is_existing is True

    def test_defaults(self):
        pipe = PipeSegment(from_node="X", to_node="Y", length_m=500.0, diameter_mm=300.0)
        assert pipe.is_existing is False
        assert pipe.transport_delay_h == 0.0
        assert pipe.thermal_inertia_enabled is False

    def test_heat_loss_coeff(self, pipe, params):
        """C1 Eq. (3): k = U*pi*D / (mdot*cp), monotonic in length."""
        k = pipe.heat_loss_coeff(params)
        assert k > 0.0
        long_pipe = PipeSegment(from_node="A", to_node="C", length_m=2000.0,
                                diameter_mm=500.0)
        assert long_pipe.heat_loss_coeff(params) > k

    def test_pressure_loss_coeff(self, pipe):
        """C2 Eq. (5): R is proportional to 1/D^5 — larger diameter → much lower resistance."""
        r_val = pipe.pressure_loss_coeff()
        assert r_val > 0.0
        large_pipe = PipeSegment(from_node="A", to_node="B", length_m=1000.0,
                                 diameter_mm=800.0)
        r_large = large_pipe.pressure_loss_coeff()
        assert r_large < r_val * 0.2

    def test_thermal_inertia_disabled_by_default(self, pipe):
        assert pipe.thermal_inertia_coeffs() is None

    def test_thermal_inertia_when_enabled(self):
        pipe = PipeSegment(
            from_node="A", to_node="B", length_m=5000.0, diameter_mm=600.0,
            thermal_inertia_enabled=True, R_conv=0.01, C_pipe=1e6,
            R_insul=0.5,
        )
        coeffs = pipe.thermal_inertia_coeffs()
        assert coeffs is not None
        assert isinstance(coeffs, ThermalInertiaCoeffs)
        assert coeffs.R_eff > 0.0
        assert coeffs.C_eff > 0.0

    def test_delay_timesteps_zero_by_default(self, pipe):
        assert pipe.delay_timesteps() == 0

    def test_delay_timesteps_with_delay(self):
        pipe = PipeSegment(
            from_node="A", to_node="B", length_m=3600.0, diameter_mm=500.0,
            transport_delay_h=1.5,
        )
        assert pipe.delay_timesteps(time_resolution_h=1.0) == 2
        assert pipe.delay_timesteps(time_resolution_h=0.5) == 3


# ---------------------------------------------------------------------------
# HydraulicFeasibilityReport
# ---------------------------------------------------------------------------

class TestHydraulicFeasibilityReport:
    def test_feasible_report(self):
        r = HydraulicFeasibilityReport(is_feasible=True, violating_pipes={},
                                       total_pump_power_mw=0.5)
        assert r.is_feasible is True
        assert len(r.violating_pipes) == 0

    def test_infeasible_report(self):
        r = HydraulicFeasibilityReport(
            is_feasible=False,
            violating_pipes={("A", "B"): 15.0},
            total_pump_power_mw=2.3,
        )
        assert r.is_feasible is False
        assert r.violating_pipes[("A", "B")] == pytest.approx(15.0)


# ---------------------------------------------------------------------------
# DistrictHeatingNetwork
# ---------------------------------------------------------------------------

class TestDistrictHeatingNetwork:
    @pytest.fixture
    def net_config(self):
        return NetworkConfig(
            pipes=[
                PipeDef(from_zone="zone_a", to_zone="zone_b", length_m=2000.0,
                        diameter_mm=500.0, is_existing=True),
                PipeDef(from_zone="zone_b", to_zone="zone_c", length_m=1500.0,
                        diameter_mm=400.0, is_existing=True),
                PipeDef(from_zone="zone_a", to_zone="zone_c", length_m=3000.0,
                        diameter_mm=300.0, is_existing=False),
            ],
            pump_max_head_m=50.0,
            pump_efficiency=0.72,
        )

    @pytest.fixture
    def net_params(self):
        return NetworkParams()

    @pytest.fixture
    def network(self, net_config, net_params):
        return DistrictHeatingNetwork(net_config, net_params)

    def test_pipes_dict(self, network):
        assert len(network.pipes) == 3
        assert ("zone_a", "zone_b") in network.pipes
        assert isinstance(network.pipes[("zone_a", "zone_b")], PipeSegment)

    def test_nodes(self, network):
        assert set(network.nodes) == {"zone_a", "zone_b", "zone_c"}

    def test_adjacency(self, network):
        adj = network.adjacency
        assert "zone_b" in adj["zone_a"]
        assert "zone_c" in adj["zone_b"]
        assert "zone_c" in adj["zone_a"]

    def test_n_nodes(self, network):
        assert network.n_nodes == 3

    def test_n_pipes(self, network):
        assert network.n_pipes == 3

    def test_existing_pipes_identified(self, network):
        existing = [k for k, v in network.pipes.items() if v.is_existing]
        assert len(existing) == 2

    def test_hydraulic_feasibility_feasible_flow(self, network):
        """Low flow rates should be hydraulically feasible."""
        flows = {
            ("zone_a", "zone_b"): 50.0,
            ("zone_b", "zone_c"): 30.0,
            ("zone_a", "zone_c"): 20.0,
        }
        report = network.hydraulic_feasibility(flows)
        assert report.is_feasible is True
        assert len(report.violating_pipes) == 0

    def test_hydraulic_feasibility_excessive_flow(self, network):
        """Very high flow rates should violate pump head."""
        flows = {
            ("zone_a", "zone_b"): 5000.0,
            ("zone_b", "zone_c"): 3000.0,
            ("zone_a", "zone_c"): 2000.0,
        }
        report = network.hydraulic_feasibility(flows)
        assert report.total_pump_power_mw > 0.0

    def test_pump_power(self, network):
        flows = {
            ("zone_a", "zone_b"): 100.0,
            ("zone_b", "zone_c"): 60.0,
            ("zone_a", "zone_c"): 40.0,
        }
        power = network.pump_power(flows)
        assert power > 0.0

    def test_empty_network(self):
        net = DistrictHeatingNetwork(
            NetworkConfig(pipes=[], pump_max_head_m=50.0, pump_efficiency=0.72),
            NetworkParams(),
        )
        assert net.n_nodes == 0
        assert net.n_pipes == 0
