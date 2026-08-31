"""一次集中供热管网——图拓扑 + 管道物理 + 水力校核。

纯物理计算。零 Pyomo 依赖。提供管道系数和水力
可行性校核，供 orchestration/api/routes/hydraulic.py（验证层）消费。

本模块同时包含 Hardy-Cross 水力后验校核（HydraulicInput →
HydraulicCheckReport），原为 forge/hydraulic_checker.py——迁移
至 physics/ 因为它是纯物理计算，零 Pyomo 依赖，且仅依赖
physics.network.PipeSegment。S1 T6 起为**验证层唯一消费者**：
solver.py 的反馈环（solve_with_hydraulic_feedback + 罚项）已删除，
校核改为一次后验。

S1 T6 逐管索引 P：``HydraulicInput.flows_mw`` 与报告 dict 均以
**管段索引**（``dict[int, ...]``，与传入 ``pipes`` 列表按序对齐）为
key——同 from/to 多管（并行管）可逐管校核不冲突（spec P1-3）。Hardy-
Cross 平差在节点对（edge）层面进行：并行管聚合为一条边（代表管段 =
该边首管），平差后按各管原始份额比例回分。

参考文献
----------
C1——管段热损失（指数衰减 → 分段线性）
C2——管段压力损失（Darcy-Weisbach，二次型 → SOS2）
C3——水力可行性（节点压力平衡，水泵扬程）
C4——树状流量（分配管网，BFS 父子排序）
C5——管道热惰性（RC 模型，1R1C 同构）
C6——传输延迟（柱塞流，时间步离散化）
H1——管道成本经济性（管径 → 成本映射）
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

from contracts import NetworkConfig, NetworkParams, PipeDef, v_max_dual_index

# ---------------------------------------------------------------------------
# PipeSegment
# ---------------------------------------------------------------------------

@dataclass
class PipeSegment:
    """A single pipe segment in the primary or secondary network.

    Four optional physical effects — all pure coefficient computation:
    1. Heat loss (always computed)
    2. Pressure loss (always computed)
    3. Transport delay (enabled when transport_delay_h > 0)
    4. Thermal inertia (enabled when thermal_inertia_enabled=True, D32)
    """

    from_node: str
    to_node: str
    length_m: float
    diameter_mm: float
    is_existing: bool = False

    # Optional dynamic properties
    transport_delay_h: float = 0.0
    thermal_inertia_enabled: bool = False
    R_conv: float | None = None
    C_pipe: float | None = None
    R_insul: float | None = None

    # Derived
    @property
    def diameter_m(self) -> float:
        return self.diameter_mm / 1000.0

    @property
    def cross_section_m2(self) -> float:
        return math.pi * (self.diameter_m / 2.0) ** 2

    # -- Heat loss -----------------------------------------------------------

    def heat_loss_coeff(self, network_params: NetworkParams) -> float:
        """Heat loss coefficient k = U*pi*D / (mdot*cp) [1/m] (C1 Eq. 3).

        Uses default U-value from network_params.  The actual mass flow mdot
        is unknown at the physics level — returns the per-unit-mdot coefficient
        that the optimization layer multiplies by the flow variable.
        """
        u_coeff = network_params.heat_loss_coefficient_W_per_mK_default  # W/(m*K)
        k = u_coeff * math.pi * self.diameter_m
        return k * self.length_m  # total [W/K] for this pipe

    # -- Pressure loss -------------------------------------------------------

    def pressure_loss_coeff(self) -> float:
        """Pressure loss coefficient R = 8f/(rho^2*pi^2*D^5) [Pa*s^2/kg^2*m] (C2 Eq. 5).

        Uses Blasius correlation for friction factor: f ≈ 0.316*Re^(-0.25).
        Returns the coefficient R that satisfies deltaP = R * L * mdot^2.
        """
        rho = 980.0       # water density at ~75 deg C [kg/m3]
        f = 0.02          # approximate friction factor for DH pipes
        r_coeff = 8.0 * f / (rho * math.pi ** 2 * self.diameter_m ** 5)
        return r_coeff * self.length_m

    # -- Thermal inertia -----------------------------------------------------

    def thermal_inertia_coeffs(self) -> ThermalInertiaCoeffs | None:
        """RC parameters for pipe thermal inertia (C5, D32).

        Returns None when disabled.  When enabled, computes effective
        R (convection + insulation in series) and C (pipe wall + water).
        """
        if not self.thermal_inertia_enabled:
            return None
        if self.R_conv is None or self.C_pipe is None or self.R_insul is None:
            raise ValueError(
                "thermal_inertia_enabled requires R_conv, C_pipe, and R_insul"
            )
        r_eff = self.R_conv + self.R_insul
        c_water = (
            self.cross_section_m2 * self.length_m * 4.18e6
        )  # water thermal mass [J/K]
        return ThermalInertiaCoeffs(R_eff=r_eff, C_eff=self.C_pipe + c_water)

    # -- Transport delay -----------------------------------------------------

    def delay_timesteps(self, time_resolution_h: float = 1.0) -> int:
        """Number of timesteps of transport delay (C6).

        d = ceil(tau_res / delta_t).  Returns 0 when transport_delay_h=0.
        """
        if self.transport_delay_h <= 0.0:
            return 0
        return math.ceil(self.transport_delay_h / time_resolution_h)


# ---------------------------------------------------------------------------
# ThermalInertiaCoeffs
# ---------------------------------------------------------------------------

@dataclass
class ThermalInertiaCoeffs:
    """Pipe thermal inertia RC parameters — 1R1C-isomorphic (C5)."""

    R_eff: float   # effective thermal resistance [K/W]
    C_eff: float   # effective thermal capacitance [J/K]


# ---------------------------------------------------------------------------
# HydraulicFeasibilityReport
# ---------------------------------------------------------------------------

@dataclass
class HydraulicFeasibilityReport:
    """Result of post-optimization hydraulic feasibility check (C3)."""

    is_feasible: bool
    violating_pipes: dict[tuple[str, str], float]  # (from, to) -> excess head [m]
    total_pump_power_mw: float


# ---------------------------------------------------------------------------
# DistrictHeatingNetwork
# ---------------------------------------------------------------------------

class DistrictHeatingNetwork:
    """Primary district heating network — graph topology + physical checks.

    Constructed from scenario JSON's network.pipes list.  Provides adjacency
    list, hydraulic feasibility check, and total pump power computation.

    All computation is post-optimization verification — the LP solves
    thermal balance first, then hydraulic feasibility is checked afterwards.
    """

    def __init__(
        self,
        config: NetworkConfig,
        network_params: NetworkParams,
    ) -> None:
        self._config = config
        self._network_params = network_params

        # Build pipes dict from PipeDef list
        self.pipes: dict[tuple[str, str], PipeSegment] = {}
        for pd in config.pipes:
            seg = PipeSegment(
                from_node=pd.from_zone,
                to_node=pd.to_zone,
                length_m=pd.length_m,
                diameter_mm=pd.diameter_mm,
                is_existing=pd.is_existing,
            )
            self.pipes[(pd.from_zone, pd.to_zone)] = seg

        # Build node set and adjacency
        self.nodes: list[str] = sorted(
            {pd.from_zone for pd in config.pipes}
            | {pd.to_zone for pd in config.pipes}
        )
        self.adjacency: dict[str, list[str]] = {n: [] for n in self.nodes}
        for (u, v) in self.pipes:
            self.adjacency[u].append(v)
            # Undirected adjacency for topology queries
            if v not in self.adjacency:
                self.adjacency[v] = []
            if u not in self.adjacency[v]:
                self.adjacency[v].append(u)

    @property
    def n_nodes(self) -> int:
        return len(self.nodes)

    @property
    def n_pipes(self) -> int:
        return len(self.pipes)

    def hydraulic_feasibility(
        self, flows: dict[tuple[str, str], float]
    ) -> HydraulicFeasibilityReport:
        """Check if given pipe flows [kg/s] satisfy deltaP <= pump head (C3).

        flows : dict[(from, to), mass_flow_kg_per_s]
        """
        g = 9.81  # [m/s2]
        rho = 980.0  # [kg/m3]
        violating: dict[tuple[str, str], float] = {}
        total_power_mw = 0.0

        for (u, v), seg in self.pipes.items():
            m_dot = flows.get((u, v), 0.0)
            if m_dot <= 0.0:
                continue
            r_coeff = seg.pressure_loss_coeff()
            delta_p_pa = r_coeff * m_dot** 2
            head_loss_m = delta_p_pa / (rho * g)

            if head_loss_m > self._config.pump_max_head_m:
                violating[(u, v)] = head_loss_m - self._config.pump_max_head_m

            total_power_mw += delta_p_pa * m_dot / (rho * self._config.pump_efficiency) / 1e6

        return HydraulicFeasibilityReport(
            is_feasible=len(violating) == 0,
            violating_pipes=violating,
            total_pump_power_mw=total_power_mw,
        )

    def pump_power(self, flows: dict[tuple[str, str], float]) -> float:
        """Total pump power [MW] = sum deltaP_i * Q_i / eta_pump (C3 Eq. 7)."""
        rho = 980.0
        total_w = 0.0
        for (u, v), seg in self.pipes.items():
            m_dot = flows.get((u, v), 0.0)
            if m_dot <= 0.0:
                continue
            r_coeff = seg.pressure_loss_coeff()
            delta_p_pa = r_coeff * m_dot** 2
            total_w += delta_p_pa * m_dot / (rho * self._config.pump_efficiency)
        return total_w / 1e6  # W -> MW


# ---------------------------------------------------------------------------
# Hardy-Cross Hydraulic Post-Check (moved from forge/hydraulic_checker.py)
# ---------------------------------------------------------------------------

_HYDRAULIC_RHO = 980.0
_HYDRAULIC_CP = 4184.0
_HYDRAULIC_G = 9.81
_HYDRAULIC_PSI_TO_BAR = 1e5
# 平差收敛判据（审查 2026-08-08 §2.2）：相对流量尺度（无量纲）——
# 原绝对判据 max_corr < 1e-4 kg/s 在大流量下过严 → 残差虚高（54-zone 1.44）。
_HC_REL_TOL = 1e-4


@dataclass
class HydraulicInput:
    """水力校核输入。

    S1 T6（P1-3）：``flows_mw`` 以**管段索引 P** 为 key（``dict[int,
    float]``，与 ``pipes`` 列表按序对齐）——同 from/to 多管（并行管）
    可逐管校核不冲突；不再以 (from,to) 节点对为 key。

    ``max_velocity_m_s``：``None``（默认）→ 逐管按
    ``contracts.pipe_physics.v_max_dual_index`` 判定（DN≥400 → 3.5
    m/s；DN<400 → R≤300 Pa/m 反解——与 LP vel_cap 同源，审查 F9
    2026-08-08）；显式 float → 全局覆盖（向后兼容）。
    """

    pipes: list[PipeDef]
    flows_mw: dict[int, float]
    supply_temp_c: float
    return_temp_c: float
    pump_max_head_m: float
    pump_efficiency: float
    min_node_pressure_bar: float = 1.0
    max_velocity_m_s: float | None = None
    min_velocity_m_s: float = 0.1
    ground_temp_c: float = 10.0
    heat_loss_coeff_w_per_mk: float = 0.6
    min_return_temp_c: float = 40.0


@dataclass
class PipeViolation:
    """单管段水力约束违反。

    S1 T6：``pipe`` = 违反管段的**索引 P**（int）；``None`` 表示网络级
    违反（pressure_low / head_exceeded——无单一管段归因）。
    """

    pipe: int | None
    violation_type: str
    actual_value: float
    limit_value: float
    suggestion: str


@dataclass
class HydraulicCheckReport:
    """水力可行性校核报告。

    S1 T6：逐管 dict 全部以**管段索引 P** 为 key（``dict[int, ...]``）。
    """

    is_feasible: bool
    max_velocity_m_s: float
    min_node_pressure_bar: float
    critical_path: list[str]
    required_pump_head_bar: float
    pump_power_kw: float
    violating_pipes: list[PipeViolation]
    node_pressures_bar: dict[str, float]
    pipe_velocities_m_s: dict[int, float]
    pipe_flows_kg_s: dict[int, float]
    iterations: int
    # 收敛残差（审查 2026-08-08 §2.2）：residual 为归一化（相对流量尺度、
    # 无量纲）判据；residual_kg_s 为最后一次流量修正 max_corr（绝对 kg/s，
    # 原始值保留进报告）；flow_scale_kg_s 为归一化尺度（最大边流量）。
    residual: float
    residual_kg_s: float
    flow_scale_kg_s: float
    pipe_outlet_temps_c: dict[int, float]
    node_temps_c: dict[str, float]
    pipe_heat_loss_kw: dict[int, float]
    total_heat_loss_kw: float
    min_return_temp_c: float
    # 口径注记（审查 2026-08-08）：velocity_low info 级解释等——报告消费方
    # （orchestration 路由）可继续追加包络/快照口径注记。
    notes: list[str] = field(default_factory=list)


def check_hydraulic_feasibility(inp: HydraulicInput) -> HydraulicCheckReport:
    """Verify hydraulic feasibility of LP output flows.

    S1 T6（P1-3）：逐管索引 P。``inp.flows_mw`` 以管段索引为 key
    （``dict[int, float]``，与 ``inp.pipes`` 按序对齐）。Hardy-Cross
    平差在节点对（edge）层面进行——并行管（同 from/to）聚合为一条边
    （代表管段 = 该边首管），平差后按各管原始份额比例回分；流速/压降/
    出口温度/热损逐管独立计算。
    """
    dt = inp.supply_temp_c - inp.return_temp_c
    cp_dt = _HYDRAULIC_CP * dt
    segs: dict[int, PipeSegment] = {}
    flows: dict[int, float] = {}
    nodes: set[str] = set()
    adj: dict[str, list[str]] = {}
    for p, pd in enumerate(inp.pipes):
        segs[p] = PipeSegment(
            from_node=pd.from_zone, to_node=pd.to_zone,
            length_m=pd.length_m, diameter_mm=pd.diameter_mm,
        )
        flows[p] = inp.flows_mw.get(p, 0.0) * 1e6 / cp_dt if cp_dt > 0 else 0.0
        nodes.update([pd.from_zone, pd.to_zone])
        adj.setdefault(pd.from_zone, []).append(pd.to_zone)
        adj.setdefault(pd.to_zone, []).append(pd.from_zone)

    # 节点对（edge）聚合——并行管归入同一边（首管方向为规范方向）。
    edges: dict[tuple[str, str], list[int]] = {}
    for p, pd in enumerate(inp.pipes):
        key = (pd.from_zone, pd.to_zone)
        if key in edges:
            edges[key].append(p)
        elif (pd.to_zone, pd.from_zone) in edges:
            edges[(pd.to_zone, pd.from_zone)].append(p)  # 反向并行管
        else:
            edges[key] = [p]

    def _signed(p: int, key: tuple[str, str]) -> float:
        pd = inp.pipes[p]
        sign = 1.0 if (pd.from_zone, pd.to_zone) == key else -1.0
        return sign * flows[p]

    edge_flows: dict[tuple[str, str], float] = {}
    edge_segs: dict[tuple[str, str], PipeSegment] = {}
    for key, plist in edges.items():
        edge_flows[key] = sum(_signed(p, key) for p in plist)
        edge_segs[key] = segs[plist[0]]

    edge_flows, iterations, residual, residual_kg_s, flow_scale_kg_s = (
        _hc_solve_network(nodes, adj, edge_flows, edge_segs)
    )
    pressures, crit_path, req_head_m = _hc_pressures_and_path(
        nodes, adj, edge_flows, edge_segs, inp.pump_max_head_m,
    )

    # 平差后回分到逐管（按各管原始份额比例；原始全零则均分）。
    for key, plist in edges.items():
        raw_total = sum(_signed(p, key) for p in plist)
        corrected = edge_flows[key]
        if abs(raw_total) > 1e-12:
            for p in plist:
                flows[p] = corrected * _signed(p, key) / raw_total
        else:
            for p in plist:
                pd = inp.pipes[p]
                sign = 1.0 if (pd.from_zone, pd.to_zone) == key else -1.0
                flows[p] = sign * corrected / len(plist)

    velocities = {
        p: (
            abs(flows.get(p, 0.0)) / (_HYDRAULIC_RHO * segs[p].cross_section_m2)
            if segs[p].cross_section_m2 > 0
            else 0.0
        )
        for p in segs
    }

    violations: list[PipeViolation] = []
    for p, vel in velocities.items():
        # 流速阈值与 LP vel_cap 同源（审查 F9，2026-08-08）：默认逐管
        # v_max_dual_index（DN≥400 → 3.5 m/s；DN<400 → R≤300 Pa/m 反解，
        # contracts/pipe_physics.py 权威源）；显式 float → 覆盖。
        limit = (
            inp.max_velocity_m_s
            if inp.max_velocity_m_s is not None
            else v_max_dual_index(segs[p].diameter_m)
        )
        if vel > limit:
            suggested = segs[p].diameter_mm * math.sqrt(vel / 2.0)
            violations.append(PipeViolation(
                pipe=p, violation_type="velocity_high",
                actual_value=vel, limit_value=limit,
                suggestion=f"建议增大管段 {p} 管径至 {suggested:.0f}mm",
            ))
        elif 0 < vel < inp.min_velocity_m_s:
            violations.append(PipeViolation(
                pipe=p, violation_type="velocity_low",
                actual_value=vel, limit_value=inp.min_velocity_m_s,
                suggestion=f"建议减小管段 {p} 管径或增加流量",
            ))
    if pressures:
        min_p = min(pressures.values())
        if min_p < inp.min_node_pressure_bar:
            violations.append(PipeViolation(
                pipe=None, violation_type="pressure_low",
                actual_value=min_p, limit_value=inp.min_node_pressure_bar,
                suggestion="建议增加泵扬程或增大低压段管径",
            ))
    if req_head_m > inp.pump_max_head_m:
        head_pipe: int | None = None
        if len(crit_path) >= 2:
            edge = (crit_path[0], crit_path[1])
            # 临界路径首边对应的管段（该边首管）
            head_pipe = edges[edge][0] if edge in edges else None
        violations.append(PipeViolation(
            pipe=head_pipe, violation_type="head_exceeded",
            actual_value=req_head_m, limit_value=inp.pump_max_head_m,
            suggestion=f"建议增加泵扬程至 {req_head_m:.1f} m 或增大临界路径管径",
        ))

    pump_kw = 0.0
    for p, mdot in flows.items():
        if mdot > 0:
            r = segs[p].pressure_loss_coeff()
            pump_kw += r * mdot ** 3 / (_HYDRAULIC_RHO * inp.pump_efficiency)
    pump_kw /= 1000.0

    # 温度：edge 层 BFS 得节点温度（含混合）；逐管出口温度按各管自身流量
    # 重算（并行管各自热损/温降，互不覆盖）。
    _edge_outlet_temps, node_temps, _edge_losses = _hc_compute_temperatures(
        nodes, adj, edge_flows, edge_segs, inp.supply_temp_c, inp.ground_temp_c,
        inp.heat_loss_coeff_w_per_mk,
    )
    outlet_temps: dict[int, float] = {}
    heat_losses: dict[int, float] = {}
    for p, pd in enumerate(inp.pipes):
        mdot = flows.get(p, 0.0)
        if mdot <= 0:
            continue
        t_in = node_temps.get(pd.from_zone, inp.supply_temp_c)
        k = inp.heat_loss_coeff_w_per_mk * math.pi * segs[p].diameter_m * segs[p].length_m
        t_out = inp.ground_temp_c + (t_in - inp.ground_temp_c) * math.exp(
            -k / (mdot * _HYDRAULIC_CP),
        )
        outlet_temps[p] = t_out
        heat_losses[p] = mdot * _HYDRAULIC_CP * (t_in - t_out) / 1e3
    total_loss = sum(heat_losses.values())
    min_return = min(outlet_temps.values()) if outlet_temps else inp.supply_temp_c

    for p, t_out in outlet_temps.items():
        if t_out < inp.min_return_temp_c:
            violations.append(PipeViolation(
                pipe=p, violation_type="return_temp_low",
                actual_value=t_out, limit_value=inp.min_return_temp_c,
                suggestion=f"建议增加管段 {p} 保温层厚度或减小流量",
            ))

    # 口径注记（审查 2026-08-08 §2.2）：PipeViolation 无 severity 字段 →
    # velocity_low 以 report 注记表达 info 级语义（不新增字段、不改判据）。
    notes: list[str] = []
    if any(v.violation_type == "velocity_low" for v in violations):
        notes.append(
            "velocity_low 为 info 级提示：大管低流速属正常冗余（定径按全时序"
            "峰值包络，逐管峰值不同时发生，非峰值管段低流速为预期）——"
            "建议核对管径经济性，非硬性不可行。",
        )

    return HydraulicCheckReport(
        is_feasible=len(violations) == 0,
        max_velocity_m_s=max(velocities.values()) if velocities else 0.0,
        min_node_pressure_bar=min(pressures.values()) if pressures else 0.0,
        critical_path=crit_path,
        required_pump_head_bar=req_head_m * _HYDRAULIC_RHO * _HYDRAULIC_G / _HYDRAULIC_PSI_TO_BAR,
        pump_power_kw=pump_kw,
        violating_pipes=violations,
        node_pressures_bar=pressures,
        pipe_velocities_m_s=velocities,
        pipe_flows_kg_s=flows,
        iterations=iterations,
        residual=residual,
        residual_kg_s=residual_kg_s,
        flow_scale_kg_s=flow_scale_kg_s,
        pipe_outlet_temps_c=outlet_temps,
        node_temps_c=node_temps,
        pipe_heat_loss_kw=heat_losses,
        total_heat_loss_kw=total_loss,
        min_return_temp_c=min_return,
        notes=notes,
    )


def _hc_pk(flows: dict[tuple[str, str], float], a: str, b: str) -> tuple[str, str] | None:
    """查找管段 key——支持正反方向。"""
    return (a, b) if (a, b) in flows else (b, a) if (b, a) in flows else None


def _hc_solve_network(
    nodes: set[str],
    adj: dict[str, list[str]],
    flows: dict[tuple[str, str], float],
    segs: dict[tuple[str, str], PipeSegment],
) -> tuple[dict[tuple[str, str], float], int, float, float, float]:
    """环路检测 + Hardy-Cross 平差。树网络直接返回。

    返回 ``(平差流量, 迭代次数, 归一化残差, 原始残差 kg/s, 流量尺度 kg/s)``。

    确定性（审查 2026-08-08 §2.2）：BFS 根节点取 ``min(nodes)``（原名
    ``next(iter(nodes))`` 随 PYTHONHASHSEED 变化），环路按
    ``sorted(all_edges - tree_edges)`` 固定序（原 set 迭代顺序不定）——
    否则平差迭代次数/残差/压力跨进程不可复现（54-zone 诊断"残差不可复现"
    根因）。

    收敛判据（审查 2026-08-08 §2.2）：``max_corr / flow_scale`` 相对流量
    尺度（无量纲）< ``_HC_REL_TOL``（1e-4）——原绝对判据 1e-4 kg/s 在
    大流量下过严（残差虚高）；``flow_scale`` = 平差前最大边流量（kg/s）。
    原始 ``max_corr``（kg/s）随返回值保留，报告如实呈现。迭代上限 100。
    """
    if not nodes:
        return flows, 0, 0.0, 0.0, 0.0
    root = min(nodes)
    parent: dict[str, str | None] = {root: None}
    queue = deque([root])
    while queue:
        u = queue.popleft()
        for v in adj.get(u, []):
            if v not in parent:
                parent[v] = u
                queue.append(v)
    tree_edges = {(min(v, u), max(v, u)) for v, u in parent.items() if u is not None}
    all_edges: set[tuple[str, str]] = set()
    for u in adj:
        for v in adj[u]:
            all_edges.add((min(u, v), max(u, v)))
    loops: list[list[tuple[str, str]]] = []
    for u, v in sorted(all_edges - tree_edges):
        pu: list[str] = []
        n: str | None = u
        while n is not None:
            pu.append(n)
            n = parent.get(n)
        pv: list[str] = []
        n = v
        while n is not None:
            pv.append(n)
            n = parent.get(n)
        lca, idx_v = None, 0
        for i, node in enumerate(pv):
            if node in set(pu):
                lca, idx_v = node, i
                break
        if lca is None:
            continue
        path = pu[: pu.index(lca) + 1]
        path.extend(reversed(pv[:idx_v]))
        loops.append([(path[i], path[i + 1]) for i in range(len(path) - 1)] + [(v, u)])
    if not loops:
        return flows, 0, 0.0, 0.0, 0.0

    md = dict(flows)
    flow_scale = max((abs(f) for f in md.values()), default=0.0)
    iterations, residual, residual_kg_s = 0, 0.0, 0.0
    for _ in range(100):
        max_corr = 0.0
        for loop in loops:
            dp_sum, denom = 0.0, 0.0
            for a, b in loop:
                key = _hc_pk(md, a, b)
                if key is None:
                    continue
                r = segs[key].pressure_loss_coeff()
                f = md[key] if key == (a, b) else -md[key]
                dp_sum += r * f * abs(f)
                denom += 2.0 * abs(r * f)
            if denom <= 0:
                continue
            corr = -dp_sum / denom
            max_corr = max(max_corr, abs(corr))
            for a, b in loop:
                key = _hc_pk(md, a, b)
                if key is not None:
                    md[key] += corr if key == (a, b) else -corr
        iterations += 1
        residual_kg_s = max_corr
        residual = max_corr / flow_scale if flow_scale > 0 else 0.0
        if residual < _HC_REL_TOL:
            break
    return md, iterations, residual, residual_kg_s, flow_scale


def _hc_pressures_and_path(
    nodes: set[str],
    adj: dict[str, list[str]],
    flows: dict[tuple[str, str], float],
    segs: dict[tuple[str, str], PipeSegment],
    pump_head_m: float,
) -> tuple[dict[str, float], list[str], float]:
    """按平差后流向传播节点压力 + 临界路径 + 所需扬程 [m]。

    BFS 首达传播（修复 2026-08-09，54-zone 负压根因）：旧实现做
    min-pressure 松弛（p 沿路径累积 dp 取最小）——在含**有向环**的流场上
    沿环反复累积 dp（临界路径节点重复，如 54-zone 44→50→48→26→43→44，
    min_p −44/−111 bar 而真实需求 ~5 bar）。平差收敛态下压降路径无关，
    首达传播树即正确压力场；非收敛态取传播树近似——路径无环、压力有界。
    压降方向沿**带符号流量**（f<0 的反向边从 to 向 from 降压——旧实现
    方向盲按规范边降压，反向边压降错向）。
    """
    if not nodes:
        return {}, [], 0.0
    net: dict[str, float] = {}
    for (u, v), mdot in flows.items():
        net[u] = net.get(u, 0.0) + mdot
        net[v] = net.get(v, 0.0) - mdot
    # 确定性：net 空（全零流）回退取 min(nodes)（原 next(iter(nodes)) 随
    # hash seed 变，见 _hc_solve_network 注记）
    source = max(net, key=lambda k: net[k]) if net else min(nodes)
    p0 = pump_head_m * _HYDRAULIC_RHO * _HYDRAULIC_G / _HYDRAULIC_PSI_TO_BAR

    # 沿流向出边表：f>0 → 从 from 出；f<0 → 从 to 出；f=0 无边压降。
    out_edges: dict[str, list[tuple[str, float]]] = {n: [] for n in nodes}
    for (u, v), mdot in flows.items():
        if mdot == 0:
            continue
        dp_bar = segs[(u, v)].pressure_loss_coeff() * mdot * mdot / _HYDRAULIC_PSI_TO_BAR
        (out_edges[u] if mdot > 0 else out_edges[v]).append((v if mdot > 0 else u, dp_bar))

    pressures: dict[str, float] = {source: p0}
    parent: dict[str, str] = {}
    queue = deque([source])
    while queue:
        u = queue.popleft()
        for v, dp_bar in out_edges.get(u, []):
            if v in pressures:
                continue
            pressures[v] = pressures[u] - dp_bar
            parent[v] = u
            queue.append(v)

    target = min(pressures, key=lambda k: pressures[k])
    path = [target]
    cur = target
    # Parent pointers form a forest (each node assigned once); bound defensively.
    for _ in range(len(nodes)):
        if cur not in parent:
            break
        cur = parent[cur]
        path.append(cur)
        if cur == source:
            break
    path.reverse()
    req_head_pa = (p0 - pressures[target]) * _HYDRAULIC_PSI_TO_BAR
    return pressures, path, req_head_pa / (_HYDRAULIC_RHO * _HYDRAULIC_G)


def _hc_compute_temperatures(
    nodes: set[str],
    adj: dict[str, list[str]],
    flows: dict[tuple[str, str], float],
    segs: dict[tuple[str, str], PipeSegment],
    supply_temp_c: float,
    ground_temp_c: float,
    heat_loss_coeff_w_per_mk: float,
) -> tuple[
    dict[tuple[str, str], float],
    dict[str, float],
    dict[tuple[str, str], float],
]:
    """计算管段出口温度 + 节点混合温度 + 管段热损。"""
    if not nodes:
        return {}, {}, {}
    net: dict[str, float] = {}
    for (u, v), mdot in flows.items():
        net[u] = net.get(u, 0.0) + mdot
        net[v] = net.get(v, 0.0) - mdot
    sources = [n for n in nodes if net.get(n, 0.0) > 0]
    if not sources:
        # 确定性：全零流回退取 min(nodes)（见 _hc_solve_network 注记）
        sources = [min(nodes)]

    outlet_temps: dict[tuple[str, str], float] = {}
    node_temps: dict[str, float] = {}
    heat_losses: dict[tuple[str, str], float] = {}
    inflows: dict[str, list[tuple[str, float]]] = {n: [] for n in nodes}

    queue: deque[str] = deque(sources)
    visited: set[str] = set(sources)
    for s in sources:
        node_temps[s] = supply_temp_c

    while queue:
        u = queue.popleft()
        for v in adj.get(u, []):
            key = _hc_pk(flows, u, v)
            if key is None or key not in segs:
                continue
            mdot = abs(flows[key]) if key in flows else 0.0
            if mdot <= 0:
                continue
            seg = segs[key]
            k = heat_loss_coeff_w_per_mk * math.pi * seg.diameter_m * seg.length_m
            t_in = node_temps.get(u, supply_temp_c)
            t_out = ground_temp_c + (t_in - ground_temp_c) * math.exp(
                -k / (mdot * _HYDRAULIC_CP),
            )
            outlet_temps[key] = t_out
            loss_kw = mdot * _HYDRAULIC_CP * (t_in - t_out) / 1e3
            heat_losses[key] = loss_kw
            inflows[v].append((u, mdot))
            if v not in visited:
                visited.add(v)
                queue.append(v)
            if v not in node_temps:
                node_temps[v] = t_in

    for node, ins in inflows.items():
        if len(ins) <= 1:
            if ins:
                u = ins[0][0]
                key = _hc_pk(flows, u, node)
                if key is not None:
                    node_temps[node] = outlet_temps.get(key, supply_temp_c)
            continue
        total_mdot = sum(m for _, m in ins)
        if total_mdot <= 0:
            continue
        mixed = 0.0
        for u, mdot in ins:
            key = _hc_pk(flows, u, node)
            t_out = outlet_temps.get(key, supply_temp_c) if key else supply_temp_c
            mixed += mdot * t_out
        node_temps[node] = mixed / total_mdot

    return outlet_temps, node_temps, heat_losses
