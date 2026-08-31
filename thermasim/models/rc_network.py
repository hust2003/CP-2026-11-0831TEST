"""RC 网络热模型 —— 状态空间表述，采用矩阵指数离散化。

提供 RCNode（具有热容、热阻和温度的单一热节点）和 RCNetwork
（由室外温度、太阳辐射、内部得热和供热驱动的 N 节点网络）。

使用 scipy.linalg.expm 对连续时间状态空间系统进行精确离散化，
避免显式 Euler 法的累积误差。
"""

from dataclasses import dataclass, field

import numpy as np
from scipy.linalg import expm


@dataclass
class RCNode:
    """A single thermal node in an RC network.

    Parameters
    ----------
    C : float
        Heat capacity [J/K].
    R : dict[str, float]
        Thermal resistances to boundary conditions [K/W].  Keys such as
        ``"outdoor"`` connect the node to a boundary temperature source.
    T : float
        Initial temperature [degC].
    """

    C: float
    R: dict[str, float] = field(default_factory=dict)
    T: float = 20.0


class RCNetwork:
    """N-node thermal network driven by weather and heating inputs.

    The continuous-time dynamics are

        C dT/dt = A_cond T + B_ext u

    where *C* is the diagonal capacitance matrix and *u* stacks outdoor
    temperature, solar gain, internal gains, and heating supply.  The
    system is discretized exactly (zero-order hold on *u*) via the matrix
    exponential, yielding

        T_{k+1} = A_d T_k + B_d u_k.

    Parameters
    ----------
    nodes : list[RCNode]
        Thermal nodes.  Node 0 is treated as the indoor-air node and
        receives solar, internal, and supply heat inputs.
    connections : list[tuple[int, int, float]]
        Inter-node connections as ``(i, j, R_ij)`` where *R_ij* is the
        thermal resistance [K/W] between nodes *i* and *j*.
    """

    def __init__(
        self,
        nodes: list[RCNode],
        connections: list[tuple[int, int, float]],
    ) -> None:
        if not nodes:
            raise ValueError("At least one node is required.")

        self._n_nodes = len(nodes)
        self._C = np.array([n.C for n in nodes], dtype=float)
        self._T = np.array([n.T for n in nodes], dtype=float)

        # --- continuous-time state matrix A_c --------------------------------
        self._A_c = np.zeros((self._n_nodes, self._n_nodes))

        for i, j, R_ij in connections:
            g_ij = 1.0 / R_ij  # conductance
            self._A_c[i, j] += g_ij / self._C[i]
            self._A_c[j, i] += g_ij / self._C[j]
            self._A_c[i, i] -= g_ij / self._C[i]
            self._A_c[j, j] -= g_ij / self._C[j]

        # --- continuous-time input matrix B_c (4 columns) --------------------
        # u = [T_out, GHI * Q_solar_fraction, Q_int, Q_supply]^T
        self._B_c = np.zeros((self._n_nodes, 4))

        for idx, node in enumerate(nodes):
            if "outdoor" in node.R:
                self._B_c[idx, 0] = 1.0 / (self._C[idx] * node.R["outdoor"])
                self._A_c[idx, idx] -= 1.0 / (self._C[idx] * node.R["outdoor"])

        # Node 0 receives solar / internal / supply heat by convention.
        if self._n_nodes > 0:
            c0_inv = 1.0 / self._C[0]
            self._B_c[0, 1] = c0_inv  # GHI * Q_solar_fraction
            self._B_c[0, 2] = c0_inv  # Q_int
            self._B_c[0, 3] = c0_inv  # Q_supply

        # --- discretisation cache --------------------------------------------
        self._dt_cached: float | None = None
        self._A_d: np.ndarray | None = None
        self._B_d: np.ndarray | None = None

        # --- default emitter parameters --------------------------------------
        self.T_supply_default: float = 75.0  # degC
        self._m_dot_cp: float = 500.0  # W/K, nominal water-side capacity rate

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def step(
        self,
        T_out: float,
        GHI: float,
        Q_solar_fraction: float,
        Q_int: float,
        Q_supply: float,
        dt_h: float,
    ) -> dict[str, float]:
        """Advance the thermal network by one time step.

        Parameters
        ----------
        T_out : float
            Outdoor air temperature [degC].
        GHI : float
            Global horizontal irradiance [W/m^2].
        Q_solar_fraction : float
            Fraction of *GHI* converted to solar heat gain (dimensionless).
        Q_int : float
            Internal heat gains (occupants, equipment) [W].
        Q_supply : float
            Heat supplied by the heating system [W].
        dt_h : float
            Time-step length [h].

        Returns
        -------
        dict[str, float]
            Keys ``"T_indoor"`` [degC], ``"T_return"`` [degC],
            ``"Q_demand"`` [W].
        """
        dt_s = dt_h * 3600.0
        self._discretize(dt_s)

        # input vector (zero-order hold over this step)
        u = np.array(
            [T_out, GHI * Q_solar_fraction, Q_int, Q_supply], dtype=float
        )

        self._T = self._A_d @ self._T + self._B_d @ u

        T_indoor = float(self._T[0])

        # return-water temperature (simple emitter model)
        if Q_supply <= 0.0:
            T_return = T_indoor
        else:
            T_return = self.T_supply_default - Q_supply / self._m_dot_cp
            T_return = max(T_indoor, min(self.T_supply_default, T_return))

        # heating demand: net rate of heat loss at node 0 before supply
        heat_loss = -self._C[0] * (
            float(np.dot(self._A_c[0, :], self._T))
            + self._B_c[0, 0] * T_out
            + self._B_c[0, 1] * GHI * Q_solar_fraction
            + self._B_c[0, 2] * Q_int
        )
        Q_demand = max(0.0, heat_loss)

        return {
            "T_indoor": T_indoor,
            "T_return": float(T_return),
            "Q_demand": float(Q_demand),
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _discretize(self, dt_s: float) -> None:
        """Compute (or retrieve cached) discrete-time matrices for *dt_s*."""
        if self._dt_cached == dt_s:
            return

        n = self._n_nodes

        # augmented matrix  [[A_c, I], [0, 0]]  scaled by dt_s
        M = np.zeros((2 * n, 2 * n))
        M[:n, :n] = self._A_c * dt_s
        M[:n, n:] = np.eye(n) * dt_s

        exp_m = expm(M)

        self._A_d = exp_m[:n, :n]
        gamma = exp_m[:n, n:]  # integral  ∫₀ᵈᵗ exp(A_c τ) dτ
        self._B_d = gamma @ self._B_c
        self._dt_cached = dt_s
