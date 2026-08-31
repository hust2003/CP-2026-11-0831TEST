"""通过 Delaunay 三角化 + GIS 过滤 + OSM 路由生成候选管段。

生成连接 zone 质心的稀疏候选管段集。既有管段被排除；
结果输入 topology_steiner.py 进行基于 MILP 的子集选择。

参考文献
----------
- 推导 10：GIS 候选管段生成
- 推导 15：弱完备性——Delaunay + 道路过滤在道路度量下为 2-近似
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import yaml
from scipy.spatial import Delaunay, QhullError

if TYPE_CHECKING:
    import osmnx as ox  # type: ignore[import-not-found]

# ---------------------------------------------------------------------------
# R11 合规：直接读 YAML 取 sinuosity_factor，不导入 optimization/ 包
# ---------------------------------------------------------------------------

_SINUOSITY_CACHE: float | None = None
_SINUOSITY_LOCK = threading.Lock()
_DEFAULT_SINUOSITY = 1.3  # 与 data/config/default_optimization.yaml 默认值一致


def _load_network_sinuosity() -> float:
    """从 data/config/default_optimization.yaml 读 network.sinuosity_factor。

    R11 合规：forge/ 禁止导入 optimization/。YAML 路径与
    ``thermanexus.optimization._default_params._DEFAULTS_PATH`` 同源，
    直接读取避免反向依赖。缺失/解析失败时回退默认值 1.3。
    """
    global _SINUOSITY_CACHE
    if _SINUOSITY_CACHE is not None:
        return _SINUOSITY_CACHE
    with _SINUOSITY_LOCK:
        if _SINUOSITY_CACHE is not None:
            return _SINUOSITY_CACHE
        try:
            raw: dict[str, Any] = yaml.safe_load(
                Path("data/config/default_optimization.yaml").read_text(encoding="utf-8")
            )
            _SINUOSITY_CACHE = float(raw["network"]["sinuosity_factor"])
        except (FileNotFoundError, KeyError, TypeError, ValueError):
            _SINUOSITY_CACHE = _DEFAULT_SINUOSITY
        return _SINUOSITY_CACHE


@dataclass
class CandEdge:
    """A candidate pipe segment between two zones.

    Attributes
    ----------
    from_zone : str
        Source zone identifier.
    to_zone : str
        Destination zone identifier.
    length_m : float
        Pipe length in metres (OSM road path length, or Euclidean x 1.3 if
        no road graph available).
    geometry : list[tuple[float, float]] or None
        Ordered list of (lat, lon) coordinates along the pipe path.
        None when the path is a straight-line approximation.
    """

    from_zone: str
    to_zone: str
    length_m: float
    geometry: list[tuple[float, float]] | None = None


def _euclidean_distance_m(
    lat1: float, lon1: float, lat2: float, lon2: float
) -> float:
    """Approximate Euclidean distance in metres between two (lat, lon) points.

    Uses the equirectangular approximation — sufficient for city-scale
    distances (< 100 km) where curvature error is < 0.5 %.
    """
    dlat = (lat2 - lat1) * 111_320.0
    dlon = (lon2 - lon1) * 111_320.0 * np.cos(np.radians((lat1 + lat2) / 2.0))
    return float(np.sqrt(dlat**2 + dlon**2))


def _gis_filter_water(
    geometry: list[tuple[float, float]],
) -> bool:
    """Check whether a pipe path crosses water bodies or protected areas.

    Simplified implementation — validates geometry sanity (non-degenerate,
    minimum length).  Full GIS intersection with water/polygon layers
    requires wiring actual GIS data via a future config key.

    Parameters
    ----------
    geometry : list[tuple[float, float]]
        List of (lat, lon) coordinates defining the pipe path.

    Returns
    -------
    bool
        True if the edge is feasible (does not cross excluded areas).
    """
    # Validate: at least 2 points, no degenerate zero-length segments.
    if len(geometry) < 2:
        return False

    # Check minimum segment length (> 1 m) to avoid degenerate pipes.
    for i in range(len(geometry) - 1):
        lat1, lon1 = geometry[i]
        lat2, lon2 = geometry[i + 1]
        dlat = (lat2 - lat1) * 111_320.0
        dlon = (lon2 - lon1) * 111_320.0 * np.cos(np.radians((lat1 + lat2) / 2.0))
        seg_len_m = float(np.sqrt(dlat ** 2 + dlon ** 2))
        if seg_len_m < 1.0:
            return False

    # TODO: wire shapely intersection with water/protected polygon layers.
    return True


def _compute_pipe_length_m(
    lat1: float, lon1: float,
    lat2: float, lon2: float,
    road_graph: ox.MultiDiGraph | None = None,
) -> tuple[float, list[tuple[float, float]] | None]:
    """Compute pipe length using OSM roads if available, else Euclidean x 1.3.

    Args:
        lat1, lon1: Start point in decimal degrees.
        lat2, lon2: End point in decimal degrees.
        road_graph: OSM road network graph, or None for fallback.

    Returns:
        (length_m, geometry): Length in metres and optional list of (lat, lon)
        waypoints along the road path. geometry is None for Euclidean fallback.
    """
    if road_graph is not None:
        try:
            import osmnx as ox
            orig = ox.nearest_nodes(road_graph, lon1, lat1)
            dest = ox.nearest_nodes(road_graph, lon2, lat2)
            if orig == dest:
                # Same node -- use Euclidean
                dist = _euclidean_distance_m(lat1, lon1, lat2, lon2) * 1.3
                return dist, None
            route = ox.shortest_path(road_graph, orig, dest, weight="length")
            if route is not None:
                gdf = ox.routing.route_to_gdf(road_graph, route)
                length_m = float(gdf["length"].sum())
                # Extract waypoints from route geometry
                from shapely.geometry import LineString
                geometry: list[tuple[float, float]] = []
                for geom in gdf.geometry:
                    if isinstance(geom, LineString):
                        for coord in geom.coords:
                            geometry.append((coord[1], coord[0]))  # lon,lat -> lat,lon
                return length_m, geometry
        except Exception:
            pass  # Fall through to Euclidean

    # Euclidean fallback with road-sinuosity factor (R11 合规：直接读 YAML)
    _sinuosity = _load_network_sinuosity()
    dist_m = _euclidean_distance_m(lat1, lon1, lat2, lon2) * _sinuosity
    return dist_m, None


def generate_candidate_pipes(
    zone_centroids: dict[str, tuple[float, float]],
    existing_pipes: set[tuple[str, str]],
    road_graph: ox.MultiDiGraph | None = None,
) -> list[CandEdge]:
    """Generate candidate pipe segments via Delaunay triangulation + GIS filter.

    Parameters
    ----------
    zone_centroids : dict[str, tuple[float, float]]
        Mapping from zone_id to (latitude, longitude) in decimal degrees.
    existing_pipes : set[tuple[str, str]]
        Set of (from_zone, to_zone) pairs that already have pipes.
        These are excluded from the candidate set.
    road_graph : osmnx.MultiDiGraph or None, optional
        OpenStreetMap road network graph.  If provided, pipe lengths are
        computed as shortest-path distances along the road network.
        If None, Euclidean distance x 1.3 is used as a road-distance proxy.

    Returns
    -------
    list[CandEdge]
        Candidate pipe segments.  Length 1.5-3 x |Z| for typical urban
        configurations.

    Notes
    -----
    The algorithm:
    1. Compute Delaunay triangulation of zone centroids (2D: lat, lon).
    2. For each Delaunay edge, compute the OSM shortest path (if road_graph
       provided) or Euclidean x 1.3 fallback.
    3. Filter edges that cross water bodies or protected areas.
    4. Exclude edges already in ``existing_pipes``.
    """
    zones = list(zone_centroids.keys())
    if len(zones) < 3:
        # Delaunay requires >= 3 points in general position
        return []

    points_raw = np.array(
        [[zone_centroids[z][0], zone_centroids[z][1]] for z in zones],
        dtype=np.float64,
    )
    # 2D Delaunay is scale/translation invariant.
    # Center and normalise to unit range to avoid Qhull precision errors
    # when raw coordinates are far from zero (e.g. lat ~40, lon ~116).
    center = points_raw.mean(axis=0)
    scale = float(np.ptp(points_raw, axis=0).max())
    if scale < 1e-9:
        # All points coincident — no meaningful triangulation
        return []
    points = (points_raw - center) / scale
    try:
        tri = Delaunay(points)
    except QhullError:
        # Degenerate input (e.g. all points collinear) — no meaningful
        # triangulation possible.
        return []

    existing_set = existing_pipes.copy()
    # Also exclude reverse direction
    for a, b in list(existing_set):
        existing_set.add((b, a))

    candidates: list[CandEdge] = []
    seen: set[tuple[str, str]] = set()

    for simplex in tri.simplices:
        for i in range(3):
            for j in range(i + 1, 3):
                idx_a, idx_b = simplex[i], simplex[j]
                za, zb = zones[idx_a], zones[idx_b]
                key = (za, zb)
                rev_key = (zb, za)
                if key in seen or rev_key in seen:
                    continue
                seen.add(key)
                if key in existing_set or rev_key in existing_set:
                    continue

                lat1, lon1 = zone_centroids[za]
                lat2, lon2 = zone_centroids[zb]

                length_m, geometry = _compute_pipe_length_m(
                    lat1, lon1, lat2, lon2, road_graph=road_graph,
                )

                # GIS water filter
                if geometry is not None:
                    if not _gis_filter_water(geometry):
                        continue
                else:
                    # Straight-line fallback for water filter
                    if not _gis_filter_water([(lat1, lon1), (lat2, lon2)]):
                        continue

                candidates.append(
                    CandEdge(
                        from_zone=za,
                        to_zone=zb,
                        length_m=round(length_m, 1),
                        geometry=geometry,
                    )
                )

    return candidates
