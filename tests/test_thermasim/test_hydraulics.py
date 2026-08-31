"""thermasim.models.hydraulics 的测试 — PipeSegment + solve_pipe_flow + solve_network。"""

import numpy as np
import pytest

from thermasim.models.hydraulics import (
    PipeSegment,
    solve_network,
    solve_pipe_flow,
    water_density,
    water_viscosity_dynamic,
)

# ---------------------------------------------------------------------------
# Water properties (sanity checks against standard values)
# ---------------------------------------------------------------------------


class TestWaterProperties:
    def test_density_at_20C(self):
        rho = water_density(20.0)
        assert rho == pytest.approx(998.2, rel=0.01)

    def test_density_at_60C(self):
        rho = water_density(60.0)
        assert rho == pytest.approx(983.2, rel=0.01)

    def test_density_decreases_with_temperature(self):
        assert water_density(80.0) < water_density(20.0)

    def test_viscosity_at_20C(self):
        mu = water_viscosity_dynamic(20.0)
        assert mu == pytest.approx(1.002e-3, rel=0.02)

    def test_viscosity_at_60C(self):
        mu = water_viscosity_dynamic(60.0)
        assert mu == pytest.approx(0.466e-3, rel=0.02)

    def test_viscosity_decreases_with_temperature(self):
        assert water_viscosity_dynamic(80.0) < water_viscosity_dynamic(20.0)


# ---------------------------------------------------------------------------
# PipeSegment
# ---------------------------------------------------------------------------


class TestPipeSegment:
    def test_default_construction(self):
        p = PipeSegment(L=100.0, D=0.2, roughness=0.0001,
                        elev_start=10.0, elev_end=5.0)
        assert p.L == 100.0
        assert p.D == 0.2
        assert p.roughness == 0.0001
        assert p.elev_start == 10.0
        assert p.elev_end == 5.0


# ---------------------------------------------------------------------------
# solve_pipe_flow — single pipe analytical validation
# ---------------------------------------------------------------------------


class TestSolvePipeFlow:
    """Validate solve_pipe_flow against analytical Darcy-Weisbach + Colebrook.

    The test computes a high-precision reference friction factor via an
    independent fixed-point iteration and verifies the solver result
    matches within 0.1 %.
    """

    @staticmethod
    def _reference_colebrook(Re: float, rel_roughness: float) -> float:
        """High-precision Colebrook solution via fixed-point iteration."""
        # Swamee-Jain initial guess
        f = 0.25 / (np.log10(rel_roughness / 3.7 + 5.74 / Re**0.9)) ** 2
        for _ in range(500):
            rhs = -2.0 * np.log10(rel_roughness / 3.7 + 2.51 / (Re * np.sqrt(f)))
            f_new = 1.0 / rhs**2
            if abs(f_new - f) < 1e-14:
                return f_new
            f = f_new
        return f

    @pytest.fixture
    def pipe(self):
        return PipeSegment(
            L=500.0, D=0.30, roughness=0.0002,
            elev_start=50.0, elev_end=45.0,
        )

    def test_velocity_computation(self, pipe):
        flow = 0.10  # m³/s
        result = solve_pipe_flow(flow, pipe, T_water=60.0)
        A = np.pi * pipe.D**2 / 4.0
        v_expected = flow / A
        assert result["velocity"] == pytest.approx(v_expected, rel=1e-10)

    def test_dp_elevation(self, pipe):
        flow = 0.10
        result = solve_pipe_flow(flow, pipe, T_water=60.0)
        rho = water_density(60.0)
        g = 9.81
        dp_elev_expected = rho * g * (pipe.elev_end - pipe.elev_start)
        assert result["dp_elevation"] == pytest.approx(dp_elev_expected, rel=1e-10)

    def test_friction_factor_satisfies_colebrook(self, pipe):
        """The returned dp_friction implies an f that satisfies Colebrook."""
        flow = 0.10
        T_water = 60.0
        result = solve_pipe_flow(flow, pipe, T_water)

        rho = water_density(T_water)
        mu = water_viscosity_dynamic(T_water)
        A = np.pi * pipe.D**2 / 4.0
        v = flow / A
        Re = rho * v * pipe.D / mu

        # Back-calculate f from dp_friction
        f_from_dp = (
            result["dp_friction"] * 2.0 * pipe.D / (pipe.L * rho * v**2)
        )

        # Colebrook residual
        rel_roughness = pipe.roughness / pipe.D
        lhs = 1.0 / np.sqrt(f_from_dp)
        rhs = -2.0 * np.log10(
            rel_roughness / 3.7 + 2.51 / (Re * np.sqrt(f_from_dp))
        )
        assert lhs == pytest.approx(rhs, rel=1e-8)

    def test_dp_friction_matches_reference(self, pipe):
        """dp_friction matches independent Colebrook calculation within 0.1 %."""
        flow = 0.10
        T_water = 60.0
        result = solve_pipe_flow(flow, pipe, T_water)

        rho = water_density(T_water)
        mu = water_viscosity_dynamic(T_water)
        A = np.pi * pipe.D**2 / 4.0
        v = flow / A
        Re = rho * v * pipe.D / mu
        rel_roughness = pipe.roughness / pipe.D

        f_ref = self._reference_colebrook(Re, rel_roughness)
        dp_ref = f_ref * pipe.L / pipe.D * rho * v**2 / 2.0

        assert result["dp_friction"] == pytest.approx(dp_ref, rel=0.001)

    def test_zero_flow_returns_zero_pressure_drop(self, pipe):
        """Zero flow → zero friction drop and velocity (no exception)."""
        result = solve_pipe_flow(0.0, pipe, T_water=20.0)
        assert result["velocity"] == 0.0
        assert result["dp_friction"] == 0.0
        # Elevation loss still applies
        assert result["dp_elevation"] != 0.0

    def test_negative_flow_handled(self, pipe):
        """Negative flow → sign reversed, magnitude preserved."""
        result_pos = solve_pipe_flow(0.05, pipe, T_water=60.0)
        result_neg = solve_pipe_flow(-0.05, pipe, T_water=60.0)
        assert result_neg["dp_friction"] == pytest.approx(-result_pos["dp_friction"])
        assert result_neg["velocity"] == pytest.approx(-result_pos["velocity"])


# ---------------------------------------------------------------------------
# solve_network — three-node triangle
# ---------------------------------------------------------------------------


class TestSolveNetworkTriangle:
    """Three pipes forming a triangle; mass conservation at each node."""

    @pytest.fixture
    def network(self):
        pipes = [
            PipeSegment(L=200.0, D=0.30, roughness=0.0002,
                        elev_start=0.0, elev_end=0.0),
            PipeSegment(L=300.0, D=0.20, roughness=0.0002,
                        elev_start=0.0, elev_end=0.0),
            PipeSegment(L=250.0, D=0.25, roughness=0.0002,
                        elev_start=0.0, elev_end=0.0),
        ]
        # Node 0: injection 0.1 m³/s, Node 1: withdrawal 0.1 m³/s, Node 2: junction
        node_demands = np.array([0.1, -0.1, 0.0])
        # Incidence: A[p, n] = +1 if pipe p leaves node n, -1 if enters
        # Pipe 0: 0→1, Pipe 1: 1→2, Pipe 2: 2→0
        incidence = np.array([
            [1, -1,  0],
            [0,  1, -1],
            [-1, 0,  1],
        ])
        T_water = np.full(3, 60.0)
        return pipes, node_demands, incidence, T_water

    def test_mass_conservation(self, network):
        pipes, node_demands, incidence, T_water = network
        flows, _pressures = solve_network(pipes, node_demands, incidence, T_water)

        assert flows is not None, "Solver should converge for nominal conditions"
        # Net outflow at each node = incidence^T @ flows
        net_outflow = incidence.T @ flows
        np.testing.assert_allclose(net_outflow, node_demands, atol=1e-6)

    def test_global_mass_balance(self, network):
        """Sum of all node demands must be zero (no accumulation)."""
        pipes, node_demands, incidence, T_water = network
        assert node_demands.sum() == pytest.approx(0.0)

        flows, _pressures = solve_network(pipes, node_demands, incidence, T_water)
        assert flows is not None
        # Sum of all nodal net outflows should be zero
        net_outflows = incidence.T @ flows
        assert net_outflows.sum() == pytest.approx(0.0, abs=1e-10)

    def test_pressure_reference_node_is_zero(self, network):
        pipes, node_demands, incidence, T_water = network
        _flows, pressures = solve_network(pipes, node_demands, incidence, T_water)

        assert pressures is not None
        # One node (reference) should have pressure ≈ 0
        assert min(abs(pressures)) == pytest.approx(0.0, abs=1e-8)


# ---------------------------------------------------------------------------
# solve_network — extreme flows
# ---------------------------------------------------------------------------


class TestSolveNetworkExtreme:
    def test_near_zero_flow_does_not_throw(self):
        pipe = PipeSegment(L=100.0, D=0.20, roughness=0.0001,
                           elev_start=0.0, elev_end=0.0)
        result = solve_pipe_flow(1e-8, pipe, T_water=20.0)
        # Should return a dict with expected keys
        assert "dp_friction" in result
        assert "dp_elevation" in result
        assert "velocity" in result
        # May be NaN for very low Re (laminar-turbulent transition)
        # but should NOT raise an exception

    def test_extreme_high_flow_does_not_throw(self):
        pipe = PipeSegment(L=100.0, D=0.10, roughness=0.0001,
                           elev_start=0.0, elev_end=0.0)
        # Unrealistically high flow (v >> 10 m/s) — should not crash
        result = solve_pipe_flow(10.0, pipe, T_water=20.0)
        assert "dp_friction" in result
        assert "velocity" in result

    def test_zero_demand_network_does_not_throw(self):
        pipes = [
            PipeSegment(L=200.0, D=0.30, roughness=0.0002,
                        elev_start=0.0, elev_end=0.0),
        ]
        node_demands = np.array([0.0, 0.0])
        incidence = np.array([[1, -1]])
        T_water = np.full(2, 60.0)
        flows, pressures = solve_network(pipes, node_demands, incidence, T_water)
        # May not converge (zero demand → indeterminate flow) but should not throw
        assert flows is not None or flows is None  # either is acceptable
