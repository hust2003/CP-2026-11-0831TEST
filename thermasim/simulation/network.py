"""管网仿真器 —— 带热惯性效应的水力求解器。

提供 NetworkSimulator，将非线性水力求解器
（thermasim.models.hydraulics）与每段管道的集总热容热模型耦合。
管壁温度作为实例状态保存，支持跨时间步的瞬态温度跟踪。

热 ODE 采用解析求解（一阶线性系统的精确积分），
避免了显式 Euler 法对亚小时热时间常数管道的稳定性约束。
"""

import numpy as np

from contracts.sim_spec import NetworkDesign, PipeSpec
from thermasim.models.hydraulics import PipeSegment, solve_network


class NetworkSimulator:
    """Transient pipe network simulator with hydraulic-thermal coupling.

    At each step: (1) convert source flows [MW] to volumetric flows [m^3/s]
    via local supply/return temperatures, (2) solve the hydraulic network,
    (3) update pipe wall temperatures analytically using the first-order
    linear thermal ODE.

    Parameters
    ----------
    pipes : list[PipeSpec]
        Pipe segments connecting nodes (from_node -> to_node).
    network_design : NetworkDesign
        Global network physical parameters (supply/return temperatures,
        ground temperature, default heat loss coefficient).

    Notes
    -----
    The thermal model for each pipe *p* is:

        C dT_pipe/dt = (T_water - T_pipe)/R_conv - (T_pipe - T_ground)/R_insul

    This is solved analytically within each step (zero-order hold on
    T_water), which is unconditionally stable regardless of step size.
    """

    # Material / geometry defaults
    _CP_WATER: float = 4180.0  # J/(kg.K)
    _RHO_WATER: float = 990.0  # kg/m^3 (approx at 45 degC)
    _CP_STEEL: float = 500.0  # J/(kg.K)
    _RHO_STEEL: float = 7850.0  # kg/m^3
    _T_WALL: float = 0.008  # m (steel wall thickness)
    _H_CONV: float = 400.0  # W/(m^2.K) (turbulent water-side HTC)
    _ROUGHNESS: float = 0.0002  # m (cast iron equivalent)

    def __init__(
        self,
        pipes: list[PipeSpec],
        network_design: NetworkDesign,
    ) -> None:
        self._pipes_def: list[PipeSpec] = list(pipes)
        self._empty: bool = not bool(pipes)
        self._net_design: NetworkDesign = network_design
        self._n_pipes: int = len(pipes)

        if self._empty:
            self._node_names: list[str] = []
            self._n_nodes: int = 0
            self._incidence: np.ndarray = np.array([])
            self._pipe_segments: list[PipeSegment] = []
            self._C_pipe: np.ndarray = np.array([])
            self._R_conv_arr: np.ndarray = np.array([])
            self._R_insul_arr: np.ndarray = np.array([])
            self._T_pipe: np.ndarray = np.array([])
            self._pipe_diameters_m: np.ndarray = np.array([])
            return

        # ---- Build node set --------------------------------------------
        nodes_set: dict[str, int] = {}
        for p in pipes:
            if p.from_node not in nodes_set:
                nodes_set[p.from_node] = len(nodes_set)
            if p.to_node not in nodes_set:
                nodes_set[p.to_node] = len(nodes_set)
        self._node_names = [""] * len(nodes_set)
        for name, idx in nodes_set.items():
            self._node_names[idx] = name
        self._n_nodes = len(nodes_set)

        # ---- Incidence matrix A[p, n] = +1 if pipe leaves n, -1 if enters ---
        self._incidence = np.zeros((self._n_pipes, self._n_nodes))
        for p_idx, p in enumerate(pipes):
            i = nodes_set[p.from_node]
            j = nodes_set[p.to_node]
            self._incidence[p_idx, i] = 1.0
            self._incidence[p_idx, j] = -1.0

        # ---- Hydraulic pipe segments ----------------------------------
        self._pipe_segments = []
        for p in pipes:
            self._pipe_segments.append(
                PipeSegment(
                    L=float(p.length_m),
                    D=float(p.diameter_mm) / 1000.0,
                    roughness=self._ROUGHNESS,
                    elev_start=0.0,
                    elev_end=0.0,
                )
            )

        # ---- Thermal parameters per pipe ------------------------------
        self._C_pipe = np.zeros(self._n_pipes)  # [J/K]
        self._R_conv_arr = np.zeros(self._n_pipes)  # [K/W]
        self._R_insul_arr = np.zeros(self._n_pipes)  # [K/W]

        for idx, (_p, seg) in enumerate(zip(pipes, self._pipe_segments, strict=False)):
            D = seg.D
            L = seg.L

            # Steel wall capacitance
            c_steel = (
                np.pi * D * self._T_WALL * self._RHO_STEEL * self._CP_STEEL * L
            )
            # Water content capacitance
            c_water = (
                (np.pi * D**2 / 4.0) * self._RHO_WATER * self._CP_WATER * L
            )
            self._C_pipe[idx] = c_steel + c_water

            # Convective resistance (water -> pipe wall)
            A_inner = np.pi * D * L
            self._R_conv_arr[idx] = (
                1.0 / (self._H_CONV * A_inner) if A_inner > 0 else 1e-6
            )

            # Insulation resistance (pipe wall -> ground)
            U_loss = self._net_design.heat_loss_coefficient_W_per_mK_default
            self._R_insul_arr[idx] = (
                1.0 / (U_loss * L) if (U_loss > 0 and L > 0) else 1e6
            )

        # ---- State ----------------------------------------------------
        # Pipe wall temperatures initialised to ground temperature
        self._T_pipe = np.full(
            self._n_pipes, float(network_design.ground_temp_C)
        )

        self._T_ground: float = float(network_design.ground_temp_C)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def step(
        self,
        source_flows: dict[str, float],
        T_supply_sources: dict[str, float],
        dt_h: float,
        T_return_nodes: dict[str, float] | None = None,
        commit: bool = True,
    ) -> dict[str, object]:
        """Advance the network by one time step.

        ``commit=False`` 时仅求值不推进 ``_T_pipe``（引擎 Gauss-Seidel
        干跑评估；收敛后提交一次，每个引擎步恰好积分 dt 的真实时间，
        与 building/source/storage 语义一致，2026-08-05 标定）。

        Parameters
        ----------
        source_flows : dict[str, float]
            Map from node name to thermal injection [MW].  Positive = source.
        T_supply_sources : dict[str, float]
            Map from source node name to supply temperature [degC].
        dt_h : float
            Time-step length [h].
        commit : bool
            Whether to commit the advanced pipe-wall temperatures as state
            (default ``True``).  When ``False`` the thermal ODE is evaluated
            against the last committed pipe state without mutating it.
        T_return_nodes : dict[str, float] or None
            Per-node *actual* return-water temperature [degC] (e.g. building
            return temps).  When a node has no source output (``source_flows``
            ≈ 0) this is the physically correct "no thermal head" water
            temperature — the design return temperature only applies at
            design conditions.  Falls back to the design ``return_temp_C``
            for nodes not present (or when ``None`` — legacy behaviour).

            物理依据（2026-08-05 标定）：零供热自由运行（warm-up）时旧代码
            以设计回水 45°C 作为无热源节点的水温，散热器以
            ``Q = UA·max(0, 45 − T_indoor)`` 持续注入（自由运行实测 83.5%
            建筑仍有 ~58 W 残余供热）——"零供热"并非真零。真实回水温度在
            无供热时收敛到建筑室内温度，以此作基准时 Q_supply → 0。

        Returns
        -------
        dict
            ``node_temperatures`` : dict[str, float]
                Computed temperature at each node [degC].
            ``pipe_flows`` : dict[str, float]
                Flow rate in each pipe, keyed by ``"from_zone->to_zone"`` [m^3/s].
            ``T_supply_nodes`` : dict[str, float]
                Supply temperature at nodes with sources [degC].
        """
        dt_s = dt_h * 3600.0
        T_return = float(self._net_design.return_temp_C)

        # Per-node actual return temperatures ("no thermal head" baseline)
        if T_return_nodes is not None:
            T_return_arr = np.full(self._n_nodes, T_return)
            for node_name, t_ret in T_return_nodes.items():
                if node_name in self._node_names:
                    T_return_arr[self._node_names.index(node_name)] = float(t_ret)
        else:
            T_return_arr = np.full(self._n_nodes, T_return)

        if self._empty:
            T_supply_first = float(self._net_design.supply_temp_C)
            return {
                "node_temperatures": {},
                "pipe_flows": {},
                "T_supply_nodes": dict.fromkeys(self._node_names, T_supply_first),
            }

        # ---- Build node demands [m^3/s] from source flows -------------------
        node_demands = np.zeros(self._n_nodes)
        # "No thermal head" baseline for non-injector nodes = their own actual
        # return temperature (per-node), not the design return — the latter
        # would masquerade as a source when compared against the per-node
        # return in _compute_node_temperatures (2026-08-05 标定).
        T_water_node = T_return_arr.copy()

        injector_nodes: list[int] = []
        for node_name, flow_mw in source_flows.items():
            # Skip ~zero flows: the engine fills every node with an explicit
            # 0.0; treating zero-flow nodes as injectors leaves the hydraulic
            # system with injection but no withdrawal -> singular/NaN
            # (2026-08-05 标定：闭环供热时下游区段收不到热量的根因).
            if node_name not in self._node_names or abs(flow_mw) < 1e-9:
                continue
            n_idx = self._node_names.index(node_name)
            T_supply = T_supply_sources.get(
                node_name, self._net_design.supply_temp_C
            )
            T_water_node[n_idx] = float(T_supply)

            # Convert MW -> m^3/s: Q [W] = m_dot * cp * dT
            dT = max(float(T_supply) - T_return, 1.0)  # Avoid div by zero
            m_dot = flow_mw * 1e6 / (self._CP_WATER * dT)
            vol_flow = m_dot / self._RHO_WATER
            node_demands[n_idx] = vol_flow
            injector_nodes.append(n_idx)

        # Distribute withdrawal equally among non-injector nodes
        sink_nodes = [i for i in range(self._n_nodes) if i not in injector_nodes]
        total_vol_flow = float(np.sum(node_demands))
        if sink_nodes and total_vol_flow > 0:
            per_sink = -total_vol_flow / len(sink_nodes)
            for i in sink_nodes:
                node_demands[i] = per_sink

        # ---- Hydraulic solve ------------------------------------------------
        T_avg = float(np.mean(T_water_node))
        flows, _pressures = solve_network(
            self._pipe_segments,
            node_demands,
            self._incidence,
            np.full(self._n_nodes, T_avg),
        )

        if np.any(np.isnan(flows)):
            # Solver failed -- return last known state
            pipe_flows_dict: dict[str, float] = {
                f"{self._pipes_def[i].from_node}->{self._pipes_def[i].to_node}": 0.0
                for i in range(self._n_pipes)
            }
            T_nodes = self._compute_node_temperatures(
                T_water_node, np.zeros(self._n_pipes), T_return, T_return_arr
            )
            return {
                "node_temperatures": T_nodes,
                "pipe_flows": pipe_flows_dict,
                "T_supply_nodes": dict(T_supply_sources),
            }

        # ---- Compute node temperatures (before thermal update) ---------------
        # Pass T_water_node (source temps) and use current T_pipe for losses
        T_nodes_mixed = self._compute_node_temperatures(
            T_water_node, flows, T_return, T_return_arr
        )

        # ---- Thermal update (analytical solution) ---------------------------
        # Use the actual flow direction to determine the upstream node for each
        # pipe.  If flow[p] >= 0, the upstream is the nominal "from" node
        # (incidence == +1).  If flow[p] < 0, flow is reversed and the upstream
        # is the nominal "to" node (incidence == -1).  Falls back to return
        # temperature if the incidence matrix has no matching entry.
        T_water_pipes = np.zeros(self._n_pipes)
        for p_idx in range(self._n_pipes):
            # Determine upstream node based on actual flow direction
            flow_p = flows[p_idx]
            target_val = 1.0 if flow_p >= 0 else -1.0
            matches = np.where(self._incidence[p_idx, :] == target_val)[0]
            upstream_name = (
                self._node_names[int(matches[0])] if len(matches) > 0 else ""
            )
            T_water_pipes[p_idx] = float(T_nodes_mixed.get(upstream_name, T_return))

        # Analytical solution of: C * dT_pipe/dt = -(a1 + a2)*T_pipe + a1*T_water + a2*T_ground
        T_pipe_new = np.empty_like(self._T_pipe)
        for p_idx in range(self._n_pipes):
            a1 = 1.0 / self._R_conv_arr[p_idx]
            a2 = 1.0 / self._R_insul_arr[p_idx]
            C = self._C_pipe[p_idx]

            lam = (a1 + a2) / C  # [1/s]
            b = (a1 * T_water_pipes[p_idx] + a2 * self._T_ground) / C  # [K/s]
            T_inf = b / lam if lam > 1e-20 else self._T_pipe[p_idx]

            decay = np.exp(-lam * dt_s)
            T_pipe_new[p_idx] = float(
                T_inf + (self._T_pipe[p_idx] - T_inf) * decay
            )

        # Dry runs (engine Gauss-Seidel) evaluate on the last committed pipe
        # state; only the converged commit pass advances _T_pipe by dt.
        if commit:
            self._T_pipe = T_pipe_new

        # ---- Recompute node temperatures with updated pipe state ------------
        # Pass the first-pass mixed node temperatures as upstream temperatures
        # for the arrival computation — using the injection-water array here
        # would transport the upstream node's *return* temperature instead of
        # its actual (mixed) temperature to downstream nodes
        # (2026-08-05 标定：下游区段收不到上游实际水温的传热缺陷).
        T_nodes = self._compute_node_temperatures(
            T_water_node, flows, T_return, T_return_arr, T_nodes_mixed
        )

        # ---- Build output dicts --------------------------------------------
        pipe_flows_dict = {
            f"{self._pipes_def[i].from_node}->{self._pipes_def[i].to_node}": float(
                flows[i]
            )
            for i in range(self._n_pipes)
        }

        return {
            "node_temperatures": T_nodes,
            "pipe_flows": pipe_flows_dict,
            "T_supply_nodes": dict(T_supply_sources),
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _compute_node_temperatures(
        self,
        T_source_nodes: np.ndarray,
        flows: np.ndarray,
        T_return: float,
        T_return_arr: np.ndarray | None = None,
        T_node_mixed: dict[str, float] | None = None,
    ) -> dict[str, float]:
        """Estimate node temperatures accounting for pipe heat loss.

        Source nodes keep their supply temperature.  Non-source nodes
        receive a flow-weighted average of incoming pipe temperatures
        adjusted for heat loss along each pipe.

        The "no thermal head" baseline (nodes with no injection and no
        incoming flow) is the *actual* per-node return temperature when
        ``T_return_arr`` is given, falling back to the design return
        temperature (``T_return``) otherwise.

        Upstream temperatures for the arrival computation come from
        ``T_node_mixed`` when given (first-pass mixed node temps — the
        physically correct upstream temperature for downstream transport);
        otherwise fall back to the injection-water array ``T_source_nodes``.
        """
        n = self._n_nodes
        if T_return_arr is None:
            T_return_arr = np.full(n, T_return)
        T_nodes = T_return_arr.copy().astype(float)

        # Upstream temperatures for arrival computation (node-indexed array)
        if T_node_mixed is not None:
            upstream_arr = np.array(
                [float(T_node_mixed[self._node_names[i]]) for i in range(n)]
            )
        else:
            upstream_arr = T_source_nodes

        # Source nodes get their supply temperature
        for i in range(n):
            if T_source_nodes[i] > T_return_arr[i] + 0.1:
                T_nodes[i] = float(T_source_nodes[i])

        # For non-source nodes, compute flow-weighted incoming pipe temperature
        for node_idx in range(n):
            if T_source_nodes[node_idx] > T_return_arr[node_idx] + 0.1:
                continue  # Source node already set

            weighted_sum = 0.0
            total_flow_in = 0.0
            for p_idx in range(self._n_pipes):
                # Pipe enters node if incidence[p, node] == -1
                if self._incidence[p_idx, node_idx] < -0.5:
                    q = abs(flows[p_idx])
                    if q < 1e-10:
                        continue

                    # Find upstream node temperature (prefer the computed
                    # mixed node temps — the actual water temperature arriving
                    # downstream; fall back to the injection-water array)
                    T_source_end = _get_upstream_node_temp(
                        self._incidence, p_idx, upstream_arr
                    )
                    # Temperature drop due to pipe heat loss
                    Q_loss_pipe = (
                        self._T_pipe[p_idx] - self._T_ground
                    ) / self._R_insul_arr[p_idx]
                    m_dot = q * self._RHO_WATER
                    T_drop = (
                        abs(Q_loss_pipe) / (m_dot * self._CP_WATER)
                        if m_dot > 1e-6
                        else 0.0
                    )
                    T_arriving = T_source_end - T_drop

                    weighted_sum += T_arriving * q
                    total_flow_in += q

            if total_flow_in > 1e-10:
                T_nodes[node_idx] = float(weighted_sum / total_flow_in)

        return {self._node_names[i]: float(T_nodes[i]) for i in range(n)}


def _get_upstream_node_temp(
    incidence: np.ndarray,
    pipe_idx: int,
    T_source_nodes: np.ndarray,
) -> float:
    """Return temperature of the upstream (source-end) node of a pipe.

    Falls back to the first non-zero incidence node if the nominal
    source node is not found (e.g. due to flow reversal or malformed
    incidence matrix).
    """
    n_nodes = incidence.shape[1]
    for j in range(n_nodes):
        if incidence[pipe_idx, j] > 0.5:
            return float(T_source_nodes[j])
    # Fallback: return temperature of any connected node
    for j in range(n_nodes):
        if abs(incidence[pipe_idx, j]) > 0.5:
            return float(T_source_nodes[j])
    # Last resort: no connected node found — return 0.0
    return 0.0
