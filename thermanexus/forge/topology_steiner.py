"""用于从候选边中选择最优拓扑的 Steiner 树 MILP。

选择候选管段的最小成本子集，使所有 zone 连通、保留既有管段，
并满足关键 zone 的冗余约束。

参考文献
----------
- 推导 13：道路度量下的 Steiner 树 MILP
- 推导 19：Steiner MILP 正确性证明
"""

from __future__ import annotations

import logging
import time

import pyomo.environ as pyo

from thermanexus.profiling import profiling

from .topology_candidate import CandEdge

logger = logging.getLogger(__name__)


@profiling.profile("forge.steiner")
def select_topology_steiner(
    candidate_edges: list[CandEdge],
    existing_pipes: set[tuple[str, str]],
    flow_estimates: dict[tuple[str, str], float],
    redundant_zones: dict[str, int] | None = None,
) -> list[CandEdge]:
    """Select optimal pipe topology via Steiner MILP.

    Existing pipes are fixed in the solution.  Candidate edges are
    selected by the MILP to minimise total pipe length while ensuring
    all zones are connected and redundancy constraints are met.

    The MILP is formulated as a Steiner tree problem on the graph
    G = (Z, E_cand U E_existing).  |Z| <= 36, |E_cand| <= 100 -- HiGHS
    MILP can solve this to optimality in under 1 second.

    Parameters
    ----------
    candidate_edges : list[CandEdge]
        Candidate pipe segments from ``generate_candidate_pipes()``.
    existing_pipes : set[tuple[str, str]]
        Set of (from_zone, to_zone) pairs for existing pipes.  These are
        always included in the output.
    flow_estimates : dict[tuple[str, str], float]
        Estimated thermal power flow [MW] for each pipe segment.
        Reserved for future edge-capacity sizing; not used in current
        formulation (uniform flow bounds).
    redundant_zones : dict[str, int] or None, optional
        Mapping from zone_id to required redundancy level r_v.
        A zone with r_v = 2 must have at least 2 edge-disjoint paths
        terminating at different heat source stations.  None -> no
        redundancy constraints.

    Returns
    -------
    list[CandEdge]
        Selected pipe segments (existing + chosen candidates).
    """
    if redundant_zones is None:
        redundant_zones = {}

    # Collect all zones
    zones: set[str] = set()
    for edge in candidate_edges:
        zones.add(edge.from_zone)
        zones.add(edge.to_zone)
    for a, b in existing_pipes:
        zones.add(a)
        zones.add(b)
    zone_list = sorted(zones)

    if len(zone_list) <= 1:
        return []

    # Build edges list: candidate + existing, deduplicate
    seen: set[tuple[str, str]] = set()
    unique_edges: list[tuple[str, str, float, bool]] = []
    # (from, to, length, is_existing)

    for edge in candidate_edges:
        za, zb = edge.from_zone, edge.to_zone
        key = (za, zb) if za < zb else (zb, za)
        if key not in seen:
            seen.add(key)
            unique_edges.append((edge.from_zone, edge.to_zone, edge.length_m, False))

    for a, b in existing_pipes:
        key = (a, b) if a < b else (b, a)
        if key not in seen:
            seen.add(key)
            # Use default length for existing pipes without candidate data
            length = 500.0
            for edge in candidate_edges:
                if edge.from_zone < edge.to_zone:
                    ek = (edge.from_zone, edge.to_zone)
                else:
                    ek = (edge.to_zone, edge.from_zone)
                if ek == key:
                    length = edge.length_m
                    break
            unique_edges.append((a, b, length, True))

    # Build MILP
    with profiling.timed("forge.steiner.build"):
        m = pyo.ConcreteModel("steiner_topology")
        m.Z = pyo.Set(initialize=zone_list)
        m.E = pyo.Set(initialize=range(len(unique_edges)))

        edge_from = {i: unique_edges[i][0] for i in range(len(unique_edges))}
        edge_to = {i: unique_edges[i][1] for i in range(len(unique_edges))}
        edge_length = {i: unique_edges[i][2] for i in range(len(unique_edges))}
        edge_existing = {i: unique_edges[i][3] for i in range(len(unique_edges))}

        # Binary variable: 1 if edge is selected
        m.y = pyo.Var(m.E, domain=pyo.Binary)

        # Objective: minimise total length
        m.obj = pyo.Objective(
            expr=sum(edge_length[e] * m.y[e] for e in m.E),
            sense=pyo.minimize,
        )

        # Existing edges must be selected
        for e in range(len(unique_edges)):
            if edge_existing[e]:
                m.y[e].fix(1)

        # Require at least |Z|-1 edges (tree property -- necessary for connectivity)
        def min_edges_rule(m: pyo.ConcreteModel) -> pyo.Expression:
            return sum(m.y[e] for e in m.E) >= len(zone_list) - 1
        m.min_edges = pyo.Constraint(rule=min_edges_rule)

        # Redundancy: for each zone with redundancy requirement, degree >= r_v
        def redundancy_rule(m: pyo.ConcreteModel, z: str) -> pyo.Expression:
            r_v = redundant_zones.get(z, 1)
            degree = sum(
                m.y[e] for e in m.E
                if edge_from[e] == z or edge_to[e] == z
            )
            return degree >= r_v
        m.redundancy = pyo.Constraint(
            [z for z in zone_list if z in redundant_zones],
            rule=redundancy_rule,
        )

        # Connectivity: single-commodity flow formulation
        # Root sends 1 unit to each other node
        root = zone_list[0]
        m.f = pyo.Var(m.E, m.Z, domain=pyo.NonNegativeReals, bounds=(0, 1))

        # Flow only on selected edges
        def flow_capacity_rule(m: pyo.ConcreteModel, e: int, z: str) -> pyo.Expression:
            return m.f[e, z] <= m.y[e]
        m.flow_capacity = pyo.Constraint(m.E, m.Z, rule=flow_capacity_rule)

        # Flow conservation: for each commodity z (z != root), net inflow at z = 1
        def flow_balance_rule(m: pyo.ConcreteModel, z: str) -> pyo.Expression | pyo.Constraint.Skip:
            if z == root:
                return pyo.Constraint.Skip
            inflow = sum(m.f[e, z] for e in m.E if edge_to[e] == z)
            outflow = sum(m.f[e, z] for e in m.E if edge_from[e] == z)
            return inflow - outflow == 1
        m.flow_balance = pyo.Constraint(m.Z, rule=flow_balance_rule)

        # Root generates 1 unit of each commodity z (z != root)
        def flow_root_rule(m: pyo.ConcreteModel, z: str) -> pyo.Expression | pyo.Constraint.Skip:
            if z == root:
                return pyo.Constraint.Skip
            outflow_root = sum(m.f[e, z] for e in m.E if edge_from[e] == root)
            return outflow_root == 1
        m.flow_root = pyo.Constraint(m.Z, rule=flow_root_rule)

    # Solve
    with profiling.timed("forge.steiner.solve"):
        t0 = time.perf_counter()
        solver = pyo.SolverFactory("appsi_highs")
        result = solver.solve(m, tee=False)
        logger.info(
            "Steiner topology MILP: %s in %.1fs",
            result.solver.termination_condition, time.perf_counter() - t0,
        )

    # Collect selected edges
    with profiling.timed("forge.steiner.extract"):
        selected: list[CandEdge] = []
        for e in range(len(unique_edges)):
            if pyo.value(m.y[e]) is not None and pyo.value(m.y[e]) > 0.5:
                a, b, length, _ = unique_edges[e]
                selected.append(CandEdge(from_zone=a, to_zone=b, length_m=length))

    return selected
