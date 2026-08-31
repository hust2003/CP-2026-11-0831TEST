"""二次集中供热管网——枝状或环状。

纯物理计算。零 Pyomo 依赖。提供拓扑信息，
供 optimization/constraints/_tree.py 消费。

SecondaryNetwork 类表示单个 zone 内的分配管道，
将一个或多个热力入口点（热力站）连接至建筑集群。

约束构建（Pyomo Var/Constraint）已迁入
optimization/constraints/_tree.py。

参考文献
----------
C4——分配管网枝状流量（BFS 父子排序，节点流量平衡）
"""

from __future__ import annotations

from collections import deque

import numpy as np

from thermanexus.physics.network import PipeSegment


class SecondaryNetwork:
    """Secondary distribution network within one zone.

    Branched topology when entry_nodes = 1 (flow direction fixed by
    parent->child BFS order).  Looped topology when entry_nodes > 1
    (node flow balance needed).

    Parameters
    ----------
    zone_id : str
        Zone identifier, e.g. "zone_a".
    building_nodes : list[str]
        Building cluster node identifiers.
    entry_nodes : list[str]
        Heat entry point node identifiers (substations + heat sources
        + storage units).  Must be >= 1.
    pipe_defs : list[tuple[str, str, float, float]]
        Each tuple: (from_node, to_node, length_m, diameter_mm).
    bidirectional : bool
        4GDH 双向流模式（默认 False = 单向枝/环流）。True 时启用
        ``signed_flow_balance()`` 有符号流守恒——产消者注入可致流向反转。
    """

    def __init__(
        self,
        zone_id: str,
        building_nodes: list[str],
        entry_nodes: list[str],
        pipe_defs: list[tuple[str, str, float, float]],
        bidirectional: bool = False,
    ) -> None:
        if len(entry_nodes) < 1:
            raise ValueError("SecondaryNetwork requires at least one entry node")

        self.zone_id = zone_id
        self.entry_nodes = list(entry_nodes)
        self._building_nodes = list(building_nodes)
        self.bidirectional = bidirectional  # 4GDH 双向流模式

        # Build pipe segments — reuse PipeSegment from network.py
        self.pipe_segments: dict[tuple[str, str], PipeSegment] = {}
        for (u, v, length, diam) in pipe_defs:
            seg = PipeSegment(
                from_node=u, to_node=v,
                length_m=length, diameter_mm=diam,
                is_existing=False,
            )
            self.pipe_segments[(u, v)] = seg

        # Node set = entry nodes + building nodes
        self.nodes: list[str] = (
            self.entry_nodes + self._building_nodes
        )

    @property
    def is_branched(self) -> bool:
        """Single entry -> branched.  Multiple entries -> looped."""
        return len(self.entry_nodes) == 1

    def parent_child_order(self) -> list[tuple[str, str]] | None:
        """BFS traversal -> ordered list of (parent, child) edges.

        Only valid for branched topology (single entry).  Returns None for
        looped networks (multiple entries).
        """
        if not self.is_branched:
            return None

        root = self.entry_nodes[0]
        # Build adjacency
        adj: dict[str, list[str]] = {n: [] for n in self.nodes}
        for (u, v) in self.pipe_segments:
            adj[u].append(v)
            adj[v].append(u)

        # BFS from root
        visited: set[str] = set()
        order: list[tuple[str, str]] = []
        queue: deque[str] = deque([root])
        visited.add(root)

        while queue:
            parent = queue.popleft()
            for neighbor in adj[parent]:
                if neighbor not in visited:
                    visited.add(neighbor)
                    order.append((parent, neighbor))
                    queue.append(neighbor)

        return order

    def node_flow_balance(self) -> dict[str, list[str]]:
        """Per-node inflow/outflow edge lists.

        Returns dict mapping node_id -> list of connected pipe keys as
        "(from_node,to_node)" strings.  Used by optimization to build
        node-level flow conservation constraints.
        """
        balance: dict[str, list[str]] = {n: [] for n in self.nodes}
        for (u, v) in self.pipe_segments:
            key = f"{u}->{v}"
            balance[u].append(key)
            balance[v].append(key)
        return balance

    def signed_flow_balance(self) -> dict[str, list[tuple[str, bool]]]:
        """双向流模式的节点流入/流出边列表（有符号流守恒）。

        返回 dict 映射 ``node_id -> list of (pipe_key, is_inflow)`` 元组。
        ``is_inflow=True`` 表示该管段在节点处为流入，``False`` 表示流出。

        流向约定（4GDH 双向流）：对每个管段 ``(u, v)``，名义流向为
        ``u -> v``（即 ``pipe_key = "u>v"``）。节点 ``v`` 处为流入
        ``(key, True)``，节点 ``u`` 处为流出 ``(key, False)``。
        双向流模式下实际流向可反转（LP 变量取负值），此处的
        is_inflow 仅定义符号约定，供 optimization 构建节点级有符号流守恒约束
        （C19a 低温二次网平衡，推导 22 §4.1）。

        单向模式（``bidirectional=False``）下亦可调用——返回值与
        ``node_flow_balance()`` 同拓扑，但附带符号约定。
        """
        balance: dict[str, list[tuple[str, bool]]] = {n: [] for n in self.nodes}
        for (u, v) in self.pipe_segments:
            key = f"{u}>{v}"
            balance[v].append((key, True))   # v 端：名义流入
            balance[u].append((key, False))  # u 端：名义流出
        return balance

    def aggregate_prosumer_potential(
        self,
        building_net_demand: dict[str, list[float]],
    ) -> np.ndarray:
        """Zone 级产消者注入上界 [T]（4GDH 式 3 的数值实现）。

        对无 clamp 净需求取负部求和 → zone 级可注入热量上限。产消者
        建筑（``Q_net < 0``，即日间过剩热量）的负需求聚合为可注入
        热量；正值需求（纯消费者）贡献 0。

        Parameters
        ----------
        building_net_demand : dict[str, list[float]]
            ``{building_id: [T] 无 clamp 净需求}``——1R1C 无 clamp
            净热需求（可取负值，A3 式 2）。仅本 zone 内的建筑
            （``self._building_nodes``）参与聚合；缺失的 building_id
            静默跳过（视为零注入）。

        Returns
        -------
        np.ndarray, shape [T]
            zone 级产消者注入上界 [MW]——``P_prosumer[t,z]``，即
            ``ModelInput.prosumer_potential[:, z]`` 的数据源。
        """
        n_t = 0
        # 确定时间步长：优先从已知需求数组推断，否则回退 0
        for q_net in building_net_demand.values():
            n_t = len(q_net)
            break

        potential = np.zeros(n_t)
        for bld in self._building_nodes:
            q_net_bld = building_net_demand.get(bld)
            if q_net_bld is None:
                continue  # 缺失建筑静默跳过（零注入）
            q_arr = np.asarray(q_net_bld, dtype=float)
            # 负部求和：max(-Q_net, 0) → 可注入热量
            potential += np.maximum(-q_arr, 0.0)
        return potential
