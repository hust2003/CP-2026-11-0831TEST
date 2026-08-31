"""初调节方法（教材§12）——枝状/环状管网水力工况调节分析。

纯函数，零 Pyomo 依赖。基于教材§12 四种初调节方法：

1. 比例调节法——流量比仅取决于下游阻抗，从远到近调节。
2. 补偿调节法——通过合作阀再调节，按阻抗比例分配流量使各用户
   流量比一致（教材§12 补偿法）。
3. 回水温度调节法——调各用户回水温度到相等，由热负荷反推所需流量。
4. 模拟分析法——节点方程（流量平衡）+ 回路方程（压力平衡）建立
   管网模型，Hardy-Cross 平差求解。

本模块自包含管网拓扑与管段物性计算（不导入 physics/），以
``CommissioningTree`` 纯数据类描述管网结构，供 orchestration 层
将 ``SecondaryNetwork`` 转换后注入。

参考文献
--------
- 教材§12：初调节方法（比例法/补偿法/回水温度法/模拟分析法）
- C2——管段压力损失（Darcy-Weisbach，ΔP = S·G²）
- C3——水力可行性（节点压力平衡）
- C4——树状流量（BFS 父子排序，节点流量平衡）
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# 物性常数（与 physics/network.py 一致）
# ---------------------------------------------------------------------------
_RHO = 980.0          # 水的密度 [kg/m³]（~75 °C）
_FRICTION = 0.02      # 近似 Darcy 摩擦因子（DH 管道）
_CP = 4184.0          # 水的比热 [J/(kg·K)]
_G = 9.81             # 重力加速度 [m/s²]
_PSI_TO_BAR = 1e5     # Pa → bar


# ---------------------------------------------------------------------------
# 纯数据类（零 physics 依赖）
# ---------------------------------------------------------------------------

@dataclass
class PipeSegmentDef:
    """管段几何定义（physics.PipeSegment 的纯数据投影）。

    Attributes
    ----------
    from_node : str
        起点节点标识。
    to_node : str
        终点节点标识。
    length_m : float
        管段长度 [m]。
    diameter_mm : float
        管段内径 [mm]。
    """

    from_node: str
    to_node: str
    length_m: float
    diameter_mm: float


@dataclass
class CommissioningTree:
    """枝状/环状管网拓扑（physics.SecondaryNetwork 的纯数据投影）。

    Attributes
    ----------
    zone_id : str
        管网所在 zone 标识。
    entry_nodes : list[str]
        热力入口节点（子站）列表。枝状管网 len==1，环状管网 len>1。
    building_nodes : list[str]
        建筑（用户）节点列表——初调节的终端调节对象。
    pipes : list[PipeSegmentDef]
        管段列表。
    """

    zone_id: str
    entry_nodes: list[str]
    building_nodes: list[str]
    pipes: list[PipeSegmentDef]


@dataclass
class CommissioningResult:
    """初调节计算结果。

    Attributes
    ----------
    method : str
        调节方法名（``"proportional"`` / ``"compensation"`` /
        ``"return_temp"`` / ``"simulation"``）。
    pipe_flows_kg_s : dict[tuple[str, str], float]
        各管段流量 [kg/s]，key 为 ``(from_node, to_node)``。
    valve_drops_pa : dict[tuple[str, str], float]
        各管段所需阀门节流压降 [Pa]（0 = 无需节流）。
    node_pressures_bar : dict[str, float]
        各节点相对压力 [bar]（表压）。
    pump_head_m : float
        所需水泵扬程 [m]。
    flow_ratios : dict[str, float]
        各用户节点实际流量 / 设计流量（1.0 = 达到设计）。
    iterations : int
        迭代次数（模拟分析法/补偿法）。
    converged : bool
        是否收敛。
    notes : list[str]
        诊断注记。
    """

    method: str
    pipe_flows_kg_s: dict[tuple[str, str], float]
    valve_drops_pa: dict[tuple[str, str], float]
    node_pressures_bar: dict[str, float]
    pump_head_m: float
    flow_ratios: dict[str, float]
    iterations: int = 1
    converged: bool = True
    notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# 内部物性 / 拓扑 helper（模块私有，_ 前缀）
# ---------------------------------------------------------------------------

def _impedance(diameter_mm: float, length_m: float) -> float:
    """管段阻抗 S [Pa·s²/kg²]（C2 Eq. 5）。

    ΔP = S · G²，G 为质量流量 [kg/s]。
    """
    d_m = diameter_mm / 1000.0
    if d_m <= 0:
        return 0.0
    return 8.0 * _FRICTION * length_m / (_RHO ** 2 * math.pi ** 2 * d_m ** 5)


def _pressure_drop(s: float, flow_kg_s: float) -> float:
    """管段压降 [Pa] = S · G²。"""
    return s * flow_kg_s * abs(flow_kg_s)


def _build_topology(
    tree: CommissioningTree,
) -> tuple[
    dict[str, list[str]],
    dict[str, str | None],
    list[str],
    dict[tuple[str, str], PipeSegmentDef],
]:
    """BFS 建立枝状拓扑（单入口）。

    返回 ``(children, parent, border, seg_map)``：
    - children: 节点 → 子节点列表（沿流向）
    - parent: 节点 → 父节点（入口为 None）
    - border: BFS 遍历序（近→远）
    - seg_map: (parent, child) → PipeSegmentDef

    环状管网（多入口）回退为无根邻接表（parent 全 None）。
    """
    seg_map: dict[tuple[str, str], PipeSegmentDef] = {}
    for p in tree.pipes:
        seg_map[(p.from_node, p.to_node)] = p

    adj: dict[str, list[str]] = {n: [] for n in tree.entry_nodes + tree.building_nodes}
    for p in tree.pipes:
        adj.setdefault(p.from_node, []).append(p.to_node)
        adj.setdefault(p.to_node, []).append(p.from_node)

    children: dict[str, list[str]] = {n: [] for n in adj}
    parent: dict[str, str | None] = dict.fromkeys(adj)
    border: list[str] = []

    if len(tree.entry_nodes) == 1:
        root = sorted(tree.entry_nodes)[0]
        queue = deque([root])
        parent[root] = None
        visited: set[str] = {root}
        while queue:
            u = queue.popleft()
            border.append(u)
            for v in sorted(adj.get(u, [])):
                if v not in visited:
                    visited.add(v)
                    parent[v] = u
                    children[u].append(v)
                    queue.append(v)
    # 环状（多入口）/ 孤立节点：children 保持空，parent 全 None

    return children, parent, border, seg_map


def _accumulate_pipe_flows(
    tree: CommissioningTree,
    children: dict[str, list[str]],
    parent: dict[str, str | None],
    target_flows: dict[str, float],
) -> dict[tuple[str, str], float]:
    """由终端目标流量按流量守恒累加各管段流量（远→近后序）。

    对树状管网，管段流量 = 其下游所有用户目标流量之和。
    """
    # 后序：按 BFS 序逆序（远→近）
    order = [n for n in tree.entry_nodes + tree.building_nodes if parent.get(n) is not None]
    order.sort(key=lambda n: 0 if n in tree.entry_nodes else 1)
    # 更可靠的后序：递归
    subtree: dict[str, float] = {}
    seg_flow: dict[tuple[str, str], float] = {}

    def _sub(u: str) -> float:
        total = target_flows.get(u, 0.0)
        for v in children.get(u, []):
            child_flow = _sub(v)
            seg_flow[(u, v)] = child_flow
            total += child_flow
        subtree[u] = total
        return total

    for n in tree.entry_nodes:
        if parent.get(n) is None:
            _sub(n)
    return seg_flow


def _proportional_core(
    tree: CommissioningTree,
    target_flows: dict[str, float],
    min_node_head_m: float = 10.0,
) -> CommissioningResult:
    """比例调节法核心：从远到近确定阀降与水泵扬程。

    原理（教材§12 比例法）：树状管网流量由守恒唯一确定；调节
    目标是各节点压力不低于最小服务水头。从远→近（叶→根）逐段
    累加压降，最不利环路决定泵扬程，其余支路阀门节流消耗过剩压头。
    """
    children, parent, border, seg_map = _build_topology(tree)
    seg_flow = _accumulate_pipe_flows(tree, children, parent, target_flows)

    # 管段阻抗 + 设计压降
    s_map: dict[tuple[str, str], float] = {}
    dp_map: dict[tuple[str, str], float] = {}
    for key, seg in seg_map.items():
        s = _impedance(seg.diameter_mm, seg.length_m)
        s_map[key] = s
        dp_map[key] = _pressure_drop(s, seg_flow.get(key, 0.0))

    # 后序（远→近）计算各节点所需扬程
    req_head: dict[str, float] = {}
    for u in reversed(border):
        child_heads = [
            req_head[v] + dp_map.get((u, v), 0.0)
            for v in children.get(u, [])
        ]
        req_head[u] = max(child_heads) if child_heads else min_node_head_m

    # 阀降 = 节点所需扬程 −（子节点所需扬程 + 管段压降）
    valve: dict[tuple[str, str], float] = {}
    for key in seg_flow:
        u, v = key
        need = req_head[u] - (req_head.get(v, min_node_head_m) + dp_map.get(key, 0.0))
        valve[key] = max(need, 0.0)

    # 节点压力（扬程传播，近→远）
    press: dict[str, float] = {}
    pump_head = 0.0
    for n in tree.entry_nodes:
        if parent.get(n) is None:
            press[n] = req_head[n]
            pump_head = max(pump_head, req_head[n])
    for u in border:
        for v in children.get(u, []):
            dp = dp_map.get((u, v), 0.0) + valve.get((u, v), 0.0)
            press[v] = press[u] - dp

    press_bar = {n: h * _RHO * _G / _PSI_TO_BAR for n, h in press.items()}

    ratios = dict.fromkeys(tree.building_nodes, 1.0)
    notes = []
    if len(tree.entry_nodes) > 1:
        notes.append(
            "环状管网（多入口）：比例法按单入口近似，建议用 simulation_analysis 精确平差。"
        )

    return CommissioningResult(
        method="proportional",
        pipe_flows_kg_s=seg_flow,
        valve_drops_pa=valve,
        node_pressures_bar=press_bar,
        pump_head_m=pump_head,
        flow_ratios=ratios,
        iterations=1,
        converged=True,
        notes=notes,
    )


# ---------------------------------------------------------------------------
# 1. 比例调节法
# ---------------------------------------------------------------------------

def proportional_adjustment(
    tree: CommissioningTree,
    target_flows: dict[str, float],
    min_node_head_m: float = 10.0,
) -> CommissioningResult:
    """比例调节法（教材§12）。

    基于"流量比仅取决于下游阻抗"，从远到近调节。树状管网中
    流量由守恒唯一确定；本法确定各支路阀门节流压降与所需泵扬程，
    使最不利环路刚好满足最小服务水头、其余支路阀门消耗过剩压头。

    Parameters
    ----------
    tree : CommissioningTree
        管网拓扑。
    target_flows : dict[str, float]
        各用户节点设计流量 [kg/s]（key = 节点标识）。
    min_node_head_m : float
        最小节点服务水头 [m]（默认 10 m ≈ 1 bar 表压）。

    Returns
    -------
    CommissioningResult
        调节结果（阀降、泵扬程、节点压力、流量比）。
    """
    return _proportional_core(tree, target_flows, min_node_head_m)


# ---------------------------------------------------------------------------
# 2. 补偿调节法
# ---------------------------------------------------------------------------

def compensation_adjustment(
    tree: CommissioningTree,
    target_flows: dict[str, float],
    base_valve: str,
    min_node_head_m: float = 10.0,
    *,
    rel_tol: float = 1e-3,
    max_iter: int = 50,
) -> CommissioningResult:
    """补偿调节法（教材§12）——通过合作阀再调节。

    原理：指定某用户管段为"合作阀"（base_valve），调节其阻抗
    使所有终端用户的流量比（实际/设计）趋于一致。流量分配按
    "流量比仅取决于下游阻抗"——各终端沿路径总阻抗 S_path，
    流量 ∝ 1/√S_path（并联阻抗分配，教材§12 补偿法）。

    Parameters
    ----------
    tree : CommissioningTree
        管网拓扑。
    target_flows : dict[str, float]
        各用户节点设计流量 [kg/s]。
    base_valve : str
        合作阀所在用户节点标识——该节点阀降可调，其余固定为比例法
        计算值。
    min_node_head_m : float
        最小节点服务水头 [m]。
    rel_tol : float
        流量比收敛容差（相对）。
    max_iter : int
        最大迭代次数。

    Returns
    -------
    CommissioningResult
        补偿后调节结果；``flow_ratios`` 为各终端流量比。
    """
    # 比例法基准（固定非合作阀的阀降）
    base = _proportional_core(tree, target_flows, min_node_head_m)
    children, parent, border, seg_map = _build_topology(tree)

    # 各终端路径阻抗（沿流向从入口累加到该终端）与对应管段 key
    def _path_impedance(node: str) -> float:
        total = 0.0
        cur: str | None = node
        while cur is not None:
            p = parent.get(cur)
            if p is None:
                break
            key = (p, cur) if (p, cur) in seg_map else (cur, p)
            if key not in seg_map:
                break
            total += _impedance(seg_map[key].diameter_mm, seg_map[key].length_m)
            cur = p
        return total

    terminal_edges: dict[str, tuple[tuple[str, str], float]] = {}
    for n in tree.building_nodes:
        p = parent.get(n)
        edge = (p, n) if p is not None and (p, n) in seg_map else None
        if edge is not None:
            terminal_edges[n] = (edge, _path_impedance(n))

    # 非合作阀固定阻抗：S_valve = ΔP_valve / G_design²
    fixed_s_valve: dict[str, float] = {}
    for n, (edge, _s_pipe) in terminal_edges.items():
        if n == base_valve:
            continue
        dp_valve = base.valve_drops_pa.get(edge, 0.0)
        g = target_flows.get(n, 0.0)
        fixed_s_valve[n] = dp_valve / (g * g) if g > 0 else 0.0

    # 合作阀阻抗搜索：使 min(ratio) 最大化（各终端比一致）
    total_g = sum(target_flows.get(n, 0.0) for n in terminal_edges)

    def _ratios(s_base_valve: float) -> dict[str, float]:
        inv_sqrt: dict[str, float] = {}
        for n, (_edge, s_pipe) in terminal_edges.items():
            sv = s_base_valve if n == base_valve else fixed_s_valve.get(n, 0.0)
            s_tot = s_pipe + sv
            inv_sqrt[n] = 1.0 / math.sqrt(s_tot) if s_tot > 0 else 0.0
        denom = sum(inv_sqrt.values())
        if denom <= 0:
            return dict.fromkeys(terminal_edges, 0.0)
        return {
            n: total_g * inv_sqrt[n] / denom / target_flows[n]
            if target_flows.get(n, 0.0) > 0 else 0.0
            for n in terminal_edges
        }

    # 二分搜索合作阀阻抗 S ∈ [0, S_max]
    lo, hi = 0.0, max(fixed_s_valve.values()) * 10.0 + 1.0
    best_s, best_ratio = lo, 0.0
    iters = 0
    for iters in range(1, max_iter + 1):  # noqa: B007  # iters 在循环外用于报告
        mid = (lo + hi) / 2.0
        r = _ratios(mid)
        min_r = min(r.values()) if r else 0.0
        # 合作阀阻抗↑ → 其流量↓ → 其余↑；找 min_r 最接近 1 的点
        base_r = r.get(base_valve, 0.0)
        if min_r > best_ratio:
            best_ratio = min_r
            best_s = mid
        # 若合作阀占比过高，增大其阻抗；否则减小
        if base_r > 1.0:
            lo = mid
        else:
            hi = mid
        if hi - lo < rel_tol * max(mid, 1e-9):
            break

    final_r = _ratios(best_s)
    # 合作阀阀降
    base_edge, base_s_pipe = terminal_edges.get(base_valve, (("", ""), 0.0))
    g_base = target_flows.get(base_valve, 0.0)
    base_valve_drop = best_s * g_base * g_base if g_base > 0 else 0.0

    valve = dict(base.valve_drops_pa)
    if base_edge:
        valve[base_edge] = base_valve_drop

    converged = all(abs(r - 1.0) < 0.1 for r in final_r.values()) or (hi - lo < rel_tol)
    notes = [f"合作阀节点：{base_valve}，迭代 {iters} 次"]
    if not converged:
        notes.append("补偿法未完全收敛：建议增大 max_iter 或检查设计流量。")

    return CommissioningResult(
        method="compensation",
        pipe_flows_kg_s=base.pipe_flows_kg_s,
        valve_drops_pa=valve,
        node_pressures_bar=base.node_pressures_bar,
        pump_head_m=base.pump_head_m,
        flow_ratios=final_r,
        iterations=iters,
        converged=converged,
        notes=notes,
    )


# ---------------------------------------------------------------------------
# 3. 回水温度调节法
# ---------------------------------------------------------------------------

def return_temp_adjustment(
    tree: CommissioningTree,
    target_return_temp: float,
    supply_temp_c: float = 75.0,
    heat_loads_kw: dict[str, float] | None = None,
    min_node_head_m: float = 10.0,
) -> CommissioningResult:
    """回水温度调节法（教材§12）——调各用户回水温度到相等。

    原理：用户 i 回水温度 T_r,i = T_supply − Q_i / (G_i·cp)。
    令各用户回水温度均等于 ``target_return_temp``，反推所需流量
    G_i = Q_i / (cp·(T_supply − T_r))，再按比例法确定阀降与泵扬程。

    Parameters
    ----------
    tree : CommissioningTree
        管网拓扑。
    target_return_temp : float
        目标回水温度 [°C]。
    supply_temp_c : float
        供水温度 [°C]（默认 75）。
    heat_loads_kw : dict[str, float] or None
        各用户节点热负荷 [kW]。``None`` 时各用户取均匀 1.0 kW
        （退化情形，仅用于拓扑验证）。
    min_node_head_m : float
        最小节点服务水头 [m]。

    Returns
    -------
    CommissioningResult
        调节结果；``flow_ratios`` 为所需流量与等温分配基准之比。
    """
    dt = supply_temp_c - target_return_temp
    notes: list[str] = []
    if dt <= 0:
        raise ValueError(
            f"供水温度 {supply_temp_c}°C 必须高于回水目标 {target_return_temp}°C"
        )

    if heat_loads_kw is None:
        heat_loads_kw = dict.fromkeys(tree.building_nodes, 1.0)
        notes.append("未提供 heat_loads_kw：各用户按 1.0 kW 均匀负荷退化计算。")

    # 由回水温度相等 → 所需流量
    required_flows: dict[str, float] = {}
    for n in tree.building_nodes:
        q = heat_loads_kw.get(n, 0.0)
        # Q [kW] = G [kg/s] · cp [kJ/(kg·K)] · ΔT  →  G = Q / (cp·ΔT)
        required_flows[n] = q / (_CP / 1000.0 * dt) if dt > 0 else 0.0

    result = _proportional_core(tree, required_flows, min_node_head_m)
    result.method = "return_temp"
    result.notes = notes + [f"目标回水温度 {target_return_temp}°C，供回水温差 {dt}°C"]

    # 流量比：所需流量 / 等温基准（均值）
    avg = sum(required_flows.values()) / len(required_flows) if required_flows else 1.0
    result.flow_ratios = {
        n: required_flows[n] / avg if avg > 0 else 0.0
        for n in tree.building_nodes
    }
    return result


# ---------------------------------------------------------------------------
# 4. 模拟分析法
# ---------------------------------------------------------------------------

def simulation_analysis(
    tree: CommissioningTree,
    node_eqs: dict[str, float],
    loop_eqs: list[list[tuple[str, str]]],
    *,
    rel_tol: float = 1e-4,
    max_iter: int = 100,
    supply_node: str | None = None,
    supply_pressure_bar: float = 3.0,
) -> CommissioningResult:
    """模拟分析法（教材§12）——节点方程 + 回路方程建立管网模型。

    节点方程（流量平衡，C4）：Σ G_in − Σ G_out = node_eqs[node]。
    回路方程（压力平衡，C3）：Σ ΔP = 0，用 Hardy-Cross 平差求解。

    Parameters
    ----------
    tree : CommissioningTree
        管网拓扑。
    node_eqs : dict[str, float]
        节点流量注入 [kg/s]（正 = 流入/水源，负 = 用户消耗）。
        入口节点 = 总供给，用户节点 = −设计流量。
    loop_eqs : list[list[tuple[str, str]]]
        回路列表，每个回路为有向边 ``(from, to)`` 列表。
        枝状管网传 ``[]`` 即可（无需平差）。
    rel_tol : float
        平差收敛容差（相对流量尺度，无量纲）。
    max_iter : int
        最大平差迭代次数。
    supply_node : str or None
        定压点节点（压力固定）。``None`` 时取首个入口。
    supply_pressure_bar : float
        定压点压力 [bar]（表压）。

    Returns
    -------
    CommissioningResult
        平差结果（管段流量、节点压力、迭代次数、收敛标志）。
    """
    # 建立管段映射 + 初始流量（节点平衡 BFS 分配）
    seg_map: dict[tuple[str, str], PipeSegmentDef] = {}
    for p in tree.pipes:
        seg_map[(p.from_node, p.to_node)] = p

    # 节点集 = 入口 + 建筑 + 管段中间节点（拓扑节点全集）
    nodes = list(tree.entry_nodes + tree.building_nodes)
    for p in tree.pipes:
        nodes.extend([p.from_node, p.to_node])
    nodes = sorted(set(nodes))
    adj: dict[str, list[str]] = {n: [] for n in nodes}
    for p in tree.pipes:
        adj.setdefault(p.from_node, []).append(p.to_node)
        adj.setdefault(p.to_node, []).append(p.from_node)

    # 初始流量：按阻抗倒数分配（近似）
    s_map = {k: _impedance(v.diameter_mm, v.length_m) for k, v in seg_map.items()}
    flows = _initial_flows_from_balance(nodes, adj, seg_map, node_eqs, s_map)

    # Hardy-Cross 平差（回路方程）
    iterations, converged = 0, True
    if loop_eqs:
        flows, iterations, converged = _hardy_cross(
            flows, loop_eqs, s_map, rel_tol, max_iter,
        )

    # 节点压力传播（从定压点 BFS）
    press_bar = _propagate_pressure(
        nodes, adj, flows, seg_map, supply_node, supply_pressure_bar,
        entry_nodes=tree.entry_nodes,
    )

    # 泵扬程 = 定压点压力 − 最低节点压力（若定压点在入口即其自身）
    min_p = min(press_bar.values()) if press_bar else 0.0
    pump_head = max((supply_pressure_bar - min_p) * _PSI_TO_BAR / (_RHO * _G), 0.0)

    # 用户流量比
    ratios: dict[str, float] = {}
    for n in tree.building_nodes:
        target = abs(node_eqs.get(n, 0.0))
        actual = sum(
            abs(flows.get((u, n), 0.0)) for u in adj.get(n, [])
        )  # 近似：流入用户的净流量
        ratios[n] = actual / target if target > 0 else 0.0

    notes = [f"平差迭代 {iterations} 次"]
    if not converged:
        notes.append(f"模拟分析法未收敛（容差 {rel_tol}），建议增大 max_iter。")

    return CommissioningResult(
        method="simulation",
        pipe_flows_kg_s=flows,
        valve_drops_pa=dict.fromkeys(flows, 0.0),
        node_pressures_bar=press_bar,
        pump_head_m=pump_head,
        flow_ratios=ratios,
        iterations=iterations,
        converged=converged,
        notes=notes,
    )


def _initial_flows_from_balance(
    nodes: list[str],
    adj: dict[str, list[str]],
    seg_map: dict[tuple[str, str], PipeSegmentDef],
    node_eqs: dict[str, float],
    s_map: dict[tuple[str, str], float],
) -> dict[tuple[str, str], float]:
    """由节点流量平衡求初始管段流量（两遍：建拓扑 → 后序累加）。

    第一遍 BFS 建立 parent/children 树（从水源节点向下游）；
    第二遍后序累加各管段流量 = 下游子树需求之和。
    """
    flows: dict[tuple[str, str], float] = dict.fromkeys(seg_map, 0.0)
    net = dict(node_eqs)
    # 水源节点（net > 0）BFS 向下游建立拓扑
    sources = sorted([n for n in nodes if net.get(n, 0.0) > 0])
    visited: set[str] = set(sources)
    queue: deque[str] = deque(sources)
    parent: dict[str, str] = {}
    children: dict[str, list[str]] = {n: [] for n in nodes}
    order: list[str] = []
    while queue:
        u = queue.popleft()
        order.append(u)
        for v in sorted(adj.get(u, [])):
            if v in visited:
                continue
            visited.add(v)
            parent[v] = u
            children[u].append(v)
            queue.append(v)
    # 后序（远→近）累加子树需求
    subtree: dict[str, float] = {}
    for u in reversed(order):
        total = abs(net.get(u, 0.0)) if net.get(u, 0.0) < 0 else 0.0
        for c in children.get(u, []):
            total += subtree[c]
        subtree[u] = total
        p = parent.get(u)
        if p is not None:
            # 管段 key 方向与 seg_map 一致（兼容正反定向）
            if (p, u) in seg_map:
                flows[(p, u)] = total
            elif (u, p) in seg_map:
                flows[(u, p)] = -total  # 反向：流量为负
    return flows


def _find_edge(
    flows: dict[tuple[str, str], float], a: str, b: str,
) -> tuple[str, str] | None:
    if (a, b) in flows:
        return (a, b)
    if (b, a) in flows:
        return (b, a)
    return None


def _hardy_cross(
    flows: dict[tuple[str, str], float],
    loops: list[list[tuple[str, str]]],
    s_map: dict[tuple[str, str], float],
    rel_tol: float,
    max_iter: int,
) -> tuple[dict[tuple[str, str], float], int, bool]:
    """Hardy-Cross 平差（C3 回路压力平衡，ΔP = S·G·|G|）。"""
    md = dict(flows)
    flow_scale = max((abs(f) for f in md.values()), default=0.0)
    if flow_scale <= 0:
        return md, 0, True
    iterations, converged = 0, True
    for it in range(1, max_iter + 1):
        max_corr = 0.0
        for loop in loops:
            dp_sum, denom = 0.0, 0.0
            for a, b in loop:
                key = _find_edge(md, a, b)
                if key is None:
                    continue
                s = s_map.get(key, 0.0)
                f = md[key] if key == (a, b) else -md[key]
                dp_sum += s * f * abs(f)
                denom += 2.0 * abs(s * f)
            if denom <= 0:
                continue
            corr = -dp_sum / denom
            max_corr = max(max_corr, abs(corr))
            for a, b in loop:
                key = _find_edge(md, a, b)
                if key is not None:
                    md[key] += corr if key == (a, b) else -corr
        iterations = it
        if max_corr / flow_scale < rel_tol:
            break
    else:
        converged = max_corr / flow_scale < rel_tol
    return md, iterations, converged


def _propagate_pressure(
    nodes: list[str],
    adj: dict[str, list[str]],
    flows: dict[tuple[str, str], float],
    seg_map: dict[tuple[str, str], PipeSegmentDef],
    supply_node: str | None,
    supply_pressure_bar: float,
    entry_nodes: list[str] | None = None,
) -> dict[str, float]:
    """从定压点 BFS 传播节点压力（沿流向降压）。"""
    press: dict[str, float] = {}
    node_set = set(nodes)
    source: str | None = None
    if supply_node is not None and supply_node in node_set:
        source = supply_node
    else:
        # 优先取入口节点作为定压点（字母序首个，确定性）
        if entry_nodes is not None:
            entries_in_tree = sorted([n for n in entry_nodes if n in node_set])
            if entries_in_tree:
                source = entries_in_tree[0]
    if source is None and nodes:
        source = sorted(nodes)[0]
    if source is None:
        return press
    press[source] = supply_pressure_bar
    queue: deque[str] = deque([source])
    while queue:
        u = queue.popleft()
        for v in sorted(adj.get(u, [])):
            if v in press:
                continue
            key = _find_edge(flows, u, v)
            if key is None:
                continue
            mdot = flows.get(key, 0.0)
            if mdot == 0:
                continue
            s = _impedance(seg_map[key].diameter_mm, seg_map[key].length_m)
            dp_bar = s * mdot * abs(mdot) / _PSI_TO_BAR
            # 沿流向降压：若 key==(u,v) 且 mdot>0 则从 u→v
            if key == (u, v):
                press[v] = press[u] - dp_bar if mdot > 0 else press[u] + dp_bar
            else:
                press[v] = press[u] + dp_bar if mdot > 0 else press[u] - dp_bar
            queue.append(v)
    return press
