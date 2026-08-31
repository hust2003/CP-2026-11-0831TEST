"""基于最小生成树枚举的热力站选址。

将每个候选建筑作为潜在热力站根节点，计算该根节点到集群中所有其他
建筑的 MST 边权和，按总管道长度排名返回前 3 个候选。

参考文献
----------
- 推导 24：热力站 MST 最优性
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TypedDict

import numpy as np
from scipy.sparse.csgraph import minimum_spanning_tree
from scipy.spatial.distance import cdist


class BuildingCluster(TypedDict, total=False):
    """A building cluster with location and load info for MST substation siting.

    Attributes
    ----------
    id : str
        Cluster identifier.
    x : float
        X coordinate (projected, metres).
    y : float
        Y coordinate (projected, metres).
    peak_kw : float, optional
        Peak thermal demand [kW].
    annual_kwh : float, optional
        Annual thermal demand [kWh].
    """

    id: str
    x: float
    y: float
    peak_kw: float
    annual_kwh: float


@dataclass
class RootCandidate:
    """A candidate substation root node.

    Attributes
    ----------
    building_id : str
        Building identifier for the proposed substation location.
    total_pipe_length_m : float
        Sum of MST edge lengths when rooted at this building [m].
    annualized_cost_CNY : float
        Estimated annualised pipe cost for this topology [CNY/year].
    """

    building_id: str
    total_pipe_length_m: float
    annualized_cost_CNY: float  # noqa: N815


def _dijkstra_distances(
    csgraph: np.ndarray,
    indices: int,
) -> np.ndarray:
    """Typed wrapper for scipy.sparse.csgraph.dijkstra.

    Computes shortest-path distances from the given node to all other
    nodes in an undirected graph.

    Parameters
    ----------
    csgraph : np.ndarray
        N x N adjacency matrix (dense).
    indices : int
        Source node index.

    Returns
    -------
    np.ndarray
        1-D array of shortest-path distances to all nodes.
    """
    from scipy.sparse.csgraph import dijkstra as _dijkstra

    result = _dijkstra(
        csgraph, directed=False, indices=indices, return_predecessors=False
    )
    return np.asarray(result, dtype=float)


def suggest_substation_location(
    clusters: list[BuildingCluster],
    candidates: list[str],
    distance_fn: Callable[[BuildingCluster, BuildingCluster], float] | None = None,
) -> list[RootCandidate]:
    """Suggest top-3 substation locations via MST enumeration.

    For each candidate building, compute the MST over all buildings in
    the cluster and record the total edge length.  Rank by total length
    and return the top 3.

    Parameters
    ----------
    clusters : list[BuildingCluster]
        List of building dicts, each with at least ``id`` (str), ``x`` (float),
        ``y`` (float) in projected coordinates (metres).
    candidates : list[str]
        Building IDs eligible as substation roots.  If empty, returns an
        empty list.
    distance_fn : Callable[[BuildingCluster, BuildingCluster], float] or None, optional
        Function ``(a, b) -> float`` returning the distance between two
        buildings in metres.  None → Euclidean distance on (x, y).

    Returns
    -------
    list[RootCandidate]
        Top 3 candidates, sorted by ``total_pipe_length_m`` ascending.
    """
    if len(clusters) < 2:
        if len(clusters) == 1:
            b = clusters[0]
            return [
                RootCandidate(
                    building_id=b["id"],
                    total_pipe_length_m=0.0,
                    annualized_cost_CNY=0.0,
                )
            ]
        return []

    # Build coordinate matrix
    ids = [b["id"] for b in clusters]
    coords = np.array([[b["x"], b["y"]] for b in clusters])

    if distance_fn is not None:
        dist = np.zeros((len(clusters), len(clusters)))
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                d = distance_fn(clusters[i], clusters[j])
                dist[i, j] = d
                dist[j, i] = d
    else:
        dist = cdist(coords, coords, metric="euclidean")

    if not candidates:
        return []

    # Determine candidate indices
    candidate_indices = [ids.index(c) for c in candidates if c in ids]

    results: list[RootCandidate] = []
    # Approximate annualised pipe cost: ~200 CNY/(m·year) for DN200-DN400
    # (order-of-magnitude estimate for ranking, not precise cost accounting)
    PIPE_ANNUAL_COST_CNY_PER_M = 200.0  # noqa: N806

    # Compute MST once, then evaluate each candidate root by the sum of
    # shortest-path distances from that root to all other nodes along MST edges.
    mst = minimum_spanning_tree(dist).tocoo()

    # Build adjacency from MST edges for shortest-path computation
    n = len(clusters)
    mst_adj = np.zeros((n, n))
    for i_signed, j_signed, d in zip(mst.row, mst.col, mst.data, strict=False):
        i = int(i_signed)
        j = int(j_signed)
        mst_adj[i, j] = d
        mst_adj[j, i] = d

    for root_idx in candidate_indices:
        # Shortest-path distances from root to all nodes along MST
        sp_dist = _dijkstra_distances(mst_adj, indices=root_idx)
        # Sum of distances to all reachable nodes
        total_rooted = float(np.sum(sp_dist[sp_dist < np.inf]))
        annual_cost = total_rooted * PIPE_ANNUAL_COST_CNY_PER_M

        results.append(
            RootCandidate(
                building_id=ids[root_idx],
                total_pipe_length_m=round(total_rooted, 1),
                annualized_cost_CNY=round(annual_cost, 1),
            )
        )

    # Sort by total pipe length ascending, return top 3
    results.sort(key=lambda r: r.total_pipe_length_m)
    return results[:3]
