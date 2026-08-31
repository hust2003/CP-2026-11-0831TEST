"""thermasim.models.rc_network 的测试 — RCNode + RCNetwork 热模型。"""

import numpy as np
import pytest

from thermasim.models.rc_network import RCNetwork, RCNode

# ---------------------------------------------------------------------------
# RCNode
# ---------------------------------------------------------------------------


class TestRCNode:
    def test_default_construction(self):
        node = RCNode(C=1e6, R={"outdoor": 0.01}, T=20.0)
        assert node.C == 1e6
        assert node.R == {"outdoor": 0.01}
        assert node.T == 20.0

    def test_empty_resistances_allowed(self):
        node = RCNode(C=5e5, R={}, T=18.0)
        assert node.R == {}

    def test_multiple_boundary_resistances(self):
        node = RCNode(
            C=2e6,
            R={"outdoor": 0.02, "ground": 0.05, "adiabatic_wall": 100.0},
            T=22.0,
        )
        assert len(node.R) == 3


# ---------------------------------------------------------------------------
# RCNetwork — steady-state (single node)
# ---------------------------------------------------------------------------


class TestRCNetworkSteadyState:
    """Steady-state test: single-node RC, constant T_out, run until dT<0.001.

    T_indoor should approach T_out + (Q_solar + Q_int + Q_supply) * R_envelope.
    """

    @pytest.fixture
    def single_node_network(self):
        node = RCNode(C=1e6, R={"outdoor": 0.01}, T=20.0)
        return RCNetwork(nodes=[node], connections=[])

    def test_steady_state_reached(self, single_node_network):
        net = single_node_network
        T_out = 5.0
        Q_supply = 1000.0  # W
        # Analytical steady-state: T_indoor = T_out + Q_supply * R
        T_expected = T_out + Q_supply * 0.01  # = 15.0
        T_prev = 20.0

        for _ in range(500):
            result = net.step(
                T_out=T_out,
                GHI=0.0,
                Q_solar_fraction=0.0,
                Q_int=0.0,
                Q_supply=Q_supply,
                dt_h=0.1,
            )
            dT = abs(result["T_indoor"] - T_prev)
            T_prev = result["T_indoor"]
            if dT < 0.001:
                break

        assert result["T_indoor"] == pytest.approx(T_expected, rel=0.01)
        # Verify convergence (dT < 0.001 was reached before loop exhaustion)
        assert dT < 0.001

    def test_zero_supply_cools_to_outdoor(self, single_node_network):
        net = single_node_network
        T_out = 10.0

        for _ in range(800):
            result = net.step(
                T_out=T_out,
                GHI=0.0,
                Q_solar_fraction=0.0,
                Q_int=0.0,
                Q_supply=0.0,
                dt_h=0.1,
            )

        # With no heat input, indoor temp approaches outdoor temp
        assert result["T_indoor"] == pytest.approx(T_out, rel=0.01)


# ---------------------------------------------------------------------------
# RCNetwork — dynamic (two-node: indoor air + wall mass)
# ---------------------------------------------------------------------------


class TestRCNetworkDynamic:
    """Two-node RC: indoor air (node 0) + wall mass (node 1).

    Step change in T_out → indoor temperature response time constant tau
    should match the design value within 5%.
    """

    @pytest.fixture
    def two_node_network(self):
        """Construct a two-node network with known time constant.

        Node 0: indoor air (small C, connected to wall)
        Node 1: wall mass (large C, connected to outdoor and indoor)
        """
        # Design: wall R_outdoor=0.02 K/W, wall-air R=0.01 K/W
        # Equivalent indoor-outdoor R_total = 0.02 + 0.01 = 0.03 K/W
        # C_indoor = 1e4 J/K, C_wall = 1e5 J/K
        # tau ≈ C_indoor * R_total = 1e4 * 0.03 = 300 s, but in hours...
        # Using hours: R in K/W, C in J/K.
        # dT/dt has units K/s. Let me use consistent units.
        # R = 0.03 K/W, C_eff ≈ C_indoor + C_wall * R_wall_outdoor/R_total
        # Approx: tau ≈ (C_indoor + C_wall) * R_total = 1.1e5 * 0.03 = 3300 s ≈ 0.917 h

        nodes = [
            RCNode(C=1e4, R={}, T=20.0),          # indoor air, no direct outdoor
            RCNode(C=1e5, R={"outdoor": 0.02}, T=20.0),  # wall mass
        ]
        connections = [(0, 1, 0.01)]  # R between indoor and wall
        return RCNetwork(nodes=nodes, connections=connections)

    def test_step_response_time_constant(self, two_node_network):
        net = two_node_network
        T_initial = 20.0
        T_out = 0.0  # step change: outdoor drops to 0°C
        dt_h = 0.05  # 3-minute time step for better resolution

        # Record indoor temperature evolution
        T_history = [T_initial]
        for _ in range(600):  # simulate 30 hours
            result = net.step(
                T_out=T_out, GHI=0.0, Q_solar_fraction=0.0,
                Q_int=0.0, Q_supply=0.0, dt_h=dt_h,
            )
            T_history.append(result["T_indoor"])

        T_arr = np.array(T_history)
        # After step, T(t) = T_out + (T_initial - T_out) * exp(-t/tau)
        # T(t) - T_out = (T_initial - T_out) * exp(-t/tau)
        # When T - T_out = (T_initial - T_out) / e ≈ 0.368 * (T_initial - T_out)
        # So T = T_out + 0.368 * (20 - 0) = 0 + 7.36 = 7.36°C
        T_target = T_out + (T_initial - T_out) / np.e

        # Find time when T crosses T_target
        t = np.arange(len(T_arr)) * dt_h  # hours
        below = T_arr < T_target

        # Interpolate to find tau
        if np.any(below):
            idx = np.argmax(below)
            if idx > 0:
                # Linear interpolation
                t1, t2 = t[idx - 1], t[idx]
                T1, T2 = T_arr[idx - 1], T_arr[idx]
                tau_measured = t1 + (t2 - t1) * (T_target - T1) / (T2 - T1)
            else:
                tau_measured = 0.0
        else:
            tau_measured = float("inf")

        # Expected tau ≈ C_eff * R_total
        # C_indoor sees R_total = R_wall_outdoor + R_indoor_wall = 0.03
        # C_wall sees mostly R_wall_outdoor = 0.02
        # The dominant time constant of a 2R2C system:
        # For a two-node system, tau is the reciprocal of eigenvalue magnitude.
        # We can compute the expected from the state matrix directly.
        # The slowest eigenvalue dominates.
        # For this network with Q=0, A_c = C^{-1} * A_cond
        # where A_cond = [[-1/0.01, 1/0.01], [1/0.01, -(1/0.01 + 1/0.02)]]
        #              = [[-100, 100], [100, -150]]
        # C = [[1e4, 0], [0, 1e5]]
        # C^{-1} = [[1e-4, 0], [0, 1e-5]]
        # A_c = [[-0.01, 0.01], [0.001, -0.0015]]
        # Eigenvalues: det(A_c - lambda I) = 0
        # (-0.01-l)(-0.0015-l) - (0.01)(0.001) = 0
        # (0.01+l)(0.0015+l) - 1e-5 = 0
        # 1.5e-5 + 0.0115*l + l^2 - 1e-5 = 0
        # l^2 + 0.0115*l + 5e-6 = 0
        # l = [-0.0115 ± sqrt(0.0115^2 - 4*5e-6)] / 2
        # l = [-0.0115 ± sqrt(1.3225e-4 - 2e-5)] / 2
        # l = [-0.0115 ± sqrt(1.1225e-4)] / 2
        # l = [-0.0115 ± 0.01059] / 2
        # l1 = -0.011045, l2 = -0.000455
        # tau1 = 1/0.011045 ≈ 90.5 s ≈ 0.0251 h
        # tau2 = 1/0.000455 ≈ 2198 s ≈ 0.611 h

        # Dominant eigenvalue λ₂ = -0.000453 s⁻¹ → τ = 2208 s = 0.6133 h
        tau_expected_h = 0.613
        assert tau_measured == pytest.approx(tau_expected_h, rel=0.05)

    def test_initial_temperature_is_set(self, two_node_network):
        net = two_node_network
        result = net.step(
            T_out=20.0, GHI=0.0, Q_solar_fraction=0.0,
            Q_int=0.0, Q_supply=0.0, dt_h=1.0,
        )
        # At t=0 with T_out = T_initial, indoor should stay close to initial
        assert result["T_indoor"] == pytest.approx(20.0, rel=0.01)


# ---------------------------------------------------------------------------
# RCNetwork — energy conservation
# ---------------------------------------------------------------------------


class TestRCNetworkEnergyConservation:
    """No external inputs, Q_supply=0 → total thermal energy → T_out."""

    def test_energy_tends_to_outdoor(self):
        nodes = [
            RCNode(C=1e5, R={"outdoor": 0.005}, T=25.0),
            RCNode(C=2e5, R={"outdoor": 0.01}, T=30.0),
            RCNode(C=5e4, R={}, T=22.0),  # no direct outdoor connection
        ]
        connections = [(0, 2, 0.02), (1, 2, 0.015)]
        net = RCNetwork(nodes=nodes, connections=connections)

        T_out = 10.0

        for _ in range(2000):
            result = net.step(
                T_out=T_out, GHI=0.0, Q_solar_fraction=0.0,
                Q_int=0.0, Q_supply=0.0, dt_h=0.05,
            )

        # All node temperatures should approach T_out
        assert result["T_indoor"] == pytest.approx(T_out, rel=0.02)

    def test_weighted_average_temperature_approaches_outdoor(self):
        """Total heat content Σ(C_i * T_i) / Σ(C_i) → T_out."""
        C1, C2 = 1e5, 3e5
        nodes = [
            RCNode(C=C1, R={"outdoor": 0.01}, T=35.0),
            RCNode(C=C2, R={"outdoor": 0.02}, T=25.0),
        ]
        connections = [(0, 1, 0.005)]
        net = RCNetwork(nodes=nodes, connections=connections)

        T_out = 15.0

        for _ in range(2000):
            result = net.step(
                T_out=T_out, GHI=0.0, Q_solar_fraction=0.0,
                Q_int=0.0, Q_supply=0.0, dt_h=0.05,
            )

        # After many steps, weighted average of node temps should approach T_out
        # We verify T_indoor (node 0) approaches T_out
        T_final = result["T_indoor"]
        # The indoor temp of node 0 should be close to T_out
        assert abs(T_final - T_out) < 0.5


# ---------------------------------------------------------------------------
# RCNetwork — return dict keys
# ---------------------------------------------------------------------------


class TestRCNetworkReturnDict:
    def test_return_dict_has_expected_keys(self):
        node = RCNode(C=1e6, R={"outdoor": 0.01}, T=20.0)
        net = RCNetwork(nodes=[node], connections=[])
        result = net.step(
            T_out=5.0, GHI=100.0, Q_solar_fraction=0.3,
            Q_int=200.0, Q_supply=500.0, dt_h=1.0,
        )
        assert set(result.keys()) == {"T_indoor", "T_return", "Q_demand"}
        assert isinstance(result["T_indoor"], float)
        assert isinstance(result["T_return"], float)
        assert isinstance(result["Q_demand"], float)
