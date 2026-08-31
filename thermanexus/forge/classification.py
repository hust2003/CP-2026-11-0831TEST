"""供热系统分类的多范式规则引擎。

基于热密度、建筑密度和既有基础设施，将每个 zone 归入三种范式之一。
零 ML/统计模型——纯阈值决策逻辑。

微网集群分区（§5B.6）：负荷时序互补性主导的聚类——
哪些建筑的负荷峰谷互补，共享同一热泵站可降低总装机。

参考文献
----------
- 推导 D4：分类阈值断点分析
- §5B.6：微网 vs 集中管网分区逻辑区分
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

import numpy as np

if TYPE_CHECKING:
    from contracts import ZoneConfig


@dataclass
class ParadigmLabel:
    """Classification result for a single zone.

    Attributes
    ----------
    zone_id : str
        Zone identifier.
    paradigm : Literal["centralized_loop", "microgrid", "standalone_hp"]
        Recommended heating system paradigm.
    heat_density_W_per_m2 : float
        Zone-average heat demand density [W/m²].
    confidence : float
        Classification confidence in [0, 1].  Higher values indicate the
        zone is far from decision boundaries.
    """

    zone_id: str
    paradigm: Literal["centralized_loop", "microgrid", "standalone_hp"]
    heat_density_W_per_m2: float  # noqa: N815
    confidence: float


def classify_zone(
    zone_id: str,
    heat_density_W_per_m2: float,  # noqa: N803
    density_coeff: float | None = None,
    has_existing_pipes: bool = False,
) -> ParadigmLabel:
    """Classify a single zone into a heating paradigm.

    Decision rules (derived in D4):
    1. Existing pipes → always ``centralized_loop`` (retrofit scenario).
    2. Heat density > 50 W/m² → ``centralized_loop``.
    3. Heat density 20–50 W/m² → ``microgrid``.
    4. Heat density < 20 W/m² → ``standalone_hp``.
    5. If ``density_coeff`` < 0.3, downgrade one tier (loop → microgrid,
       microgrid → standalone).

    Parameters
    ----------
    zone_id : str
        Zone identifier.
    heat_density_W_per_m2 : float
        Zone-average annual heat demand density [W/m² floor area].
    density_coeff : float or None, optional
        Building density coefficient from ``density_coefficient()``.
        None → density adjustment is skipped (GIS data unavailable).
    has_existing_pipes : bool, default False
        Whether the zone has existing district heating pipes.

    Returns
    -------
    ParadigmLabel
    """
    # Rule 1: existing pipes → always retrofit to centralized loop
    if has_existing_pipes:
        return ParadigmLabel(
            zone_id=zone_id,
            paradigm="centralized_loop",
            heat_density_W_per_m2=heat_density_W_per_m2,
            confidence=1.0,
        )

    # Determine base paradigm from heat density
    if heat_density_W_per_m2 >= 50.0:
        paradigm: Literal["centralized_loop", "microgrid", "standalone_hp"] = \
            "centralized_loop"
        # Confidence: distance from 50 W/m² threshold, capped at 1.0
        confidence = min((heat_density_W_per_m2 - 50.0) / 50.0, 1.0)
    elif heat_density_W_per_m2 >= 20.0:
        paradigm = "microgrid"
        # Confidence: distance from nearest boundary (20 or 50), normalised
        dist_low = heat_density_W_per_m2 - 20.0
        dist_high = 50.0 - heat_density_W_per_m2
        confidence = min(dist_low, dist_high) / 15.0
    else:
        paradigm = "standalone_hp"
        confidence = min((20.0 - heat_density_W_per_m2) / 20.0, 1.0)

    # Rule 5: density coefficient downgrade
    if density_coeff is not None and density_coeff < 0.3:
        if paradigm == "centralized_loop":
            paradigm = "microgrid"
            confidence *= 0.7
        elif paradigm == "microgrid":
            paradigm = "standalone_hp"
            confidence *= 0.7

    return ParadigmLabel(
        zone_id=zone_id,
        paradigm=paradigm,
        heat_density_W_per_m2=heat_density_W_per_m2,
        confidence=round(confidence, 3),
    )


def classify_all_zones(
    zones: list[ZoneConfig],
    heat_densities: dict[str, float],
    density_coeffs: dict[str, float] | None = None,
    existing_pipes: set[str] | None = None,
) -> list[ParadigmLabel]:
    """Classify all zones in a scenario.

    Parameters
    ----------
    zones : list[ZoneConfig]
        Zone configurations from the scenario.
    heat_densities : dict[str, float]
        Mapping from zone_id to heat demand density [W/m²].
    density_coeffs : dict[str, float] or None, optional
        Mapping from zone_id to density coefficient.  None → density
        adjustment is skipped for all zones.
    existing_pipes : set[str] or None, optional
        Set of zone_ids that have existing district heating pipes.

    Returns
    -------
    list[ParadigmLabel]
        One label per zone, in the same order as ``zones``.
    """
    if density_coeffs is None:
        density_coeffs = {}
    if existing_pipes is None:
        existing_pipes = set()

    results: list[ParadigmLabel] = []
    for zone in zones:
        zid = zone.id
        results.append(
            classify_zone(
                zone_id=zid,
                heat_density_W_per_m2=heat_densities[zid],
                density_coeff=density_coeffs.get(zid),
                has_existing_pipes=zid in existing_pipes,
            )
        )
    return results


# ---------------------------------------------------------------------------
# Microgrid clustering — load complementarity (§5B.6)
# ---------------------------------------------------------------------------


@dataclass
class MicrogridCluster:
    """A cluster of buildings suitable for a shared heat pump station.

    Attributes
    ----------
    cluster_id : str
        Cluster identifier (e.g. "mg_0").
    building_ids : list[str]
        Building identifiers in this cluster.
    peak_kw : float
        Aggregate peak demand [kW] after complementarity benefit.
    annual_kwh : float
        Total annual demand [kWh].
    """

    cluster_id: str
    building_ids: list[str]
    peak_kw: float
    annual_kwh: float


def classify_microgrid_clusters(
    building_ids: list[str],
    coords: list[tuple[float, float]],
    daily_load_profiles: np.ndarray,
    max_cluster_radius_m: float = 500.0,
    min_buildings_per_cluster: int = 2,
) -> list[MicrogridCluster]:
    """Cluster buildings into microgrid groups by load complementarity.

    Unlike zone partitioning (which uses spatial proximity), microgrid
    clustering prioritizes *load shape complementarity*: buildings whose
    peak demands occur at different times can share a smaller heat pump
    station, reducing total installed capacity.

    Feature vector = [x, y, normalized_daily_profile...].  Clustering
    uses a simple greedy approach: iteratively merge the pair with
    highest complementarity (lowest combined peak).

    Parameters
    ----------
    building_ids : list[str]
        Building identifiers (N buildings).
    coords : list[tuple[float, float]]
        (x, y) coordinates [m] for each building.
    daily_load_profiles : np.ndarray
        Shape (N, 24) — daily load profile [kW] for each building.
    max_cluster_radius_m : float
        Maximum spatial radius for a cluster [m].
    min_buildings_per_cluster : int
        Minimum buildings per valid cluster.

    Returns
    -------
    list[MicrogridCluster]
        Cluster assignments.
    """
    n = len(building_ids)
    if n == 0:
        return []

    # Normalize daily profiles for complementarity calculation.
    profiles = np.asarray(daily_load_profiles, dtype=np.float64)
    if profiles.ndim == 1:
        profiles = profiles.reshape(1, -1)

    # Greedy clustering: merge most complementary pairs.
    # Complementarity = reduction in combined peak vs sum of individual peaks.
    active: dict[int, list[str]] = {i: [building_ids[i]] for i in range(n)}
    active_peaks: dict[int, float] = {
        i: float(np.max(profiles[i])) for i in range(n)
    }
    active_coords: dict[int, list[tuple[float, float]]] = {
        i: [coords[i]] for i in range(n)
    }
    next_id = n

    while len(active) > 1:
        best_pair = None
        best_complementarity = -1.0

        ids = list(active.keys())
        for idx in range(len(ids)):
            for jdx in range(idx + 1, len(ids)):
                i, j = ids[idx], ids[jdx]
                # Spatial constraint: check radius.
                combined_coords = active_coords[i] + active_coords[j]
                cx = np.mean([c[0] for c in combined_coords])
                cy = np.mean([c[1] for c in combined_coords])
                max_dist = max(
                    np.sqrt((c[0] - cx) ** 2 + (c[1] - cy) ** 2)
                    for c in combined_coords
                )
                if max_dist * 2 > max_cluster_radius_m:
                    continue

                # Complementarity: combined peak vs sum of peaks.
                combined_profile = np.zeros(profiles.shape[1])
                for bld_idx, bld_id in enumerate(building_ids):
                    if bld_id in active[i]:
                        combined_profile += profiles[bld_idx]
                    if bld_id in active[j]:
                        combined_profile += profiles[bld_idx]
                combined_peak = float(np.max(combined_profile))
                sum_peaks = active_peaks[i] + active_peaks[j]
                complementarity = sum_peaks - combined_peak

                if complementarity > best_complementarity:
                    best_complementarity = complementarity
                    best_pair = (i, j)

        if best_pair is None or best_complementarity <= 0:
            break

        i, j = best_pair
        # Merge j into i.
        merged_ids = active[i] + active[j]
        merged_coords = active_coords[i] + active_coords[j]
        active[next_id] = merged_ids
        active_coords[next_id] = merged_coords
        # Recompute peak.
        merged_profile = np.zeros(profiles.shape[1])
        for bld_idx, bld_id in enumerate(building_ids):
            if bld_id in merged_ids:
                merged_profile += profiles[bld_idx]
        active_peaks[next_id] = float(np.max(merged_profile))
        del active[i]
        del active[j]
        del active_coords[i]
        del active_coords[j]
        del active_peaks[i]
        del active_peaks[j]
        next_id += 1

    # Build output.
    clusters: list[MicrogridCluster] = []
    for cid, bld_ids in enumerate(active.values()):
        if len(bld_ids) < min_buildings_per_cluster:
            continue
        indices = [building_ids.index(b) for b in bld_ids]
        cluster_profile = sum(profiles[idx] for idx in indices)
        annual_kwh = float(np.sum(cluster_profile))
        clusters.append(
            MicrogridCluster(
                cluster_id=f"mg_{cid}",
                building_ids=bld_ids,
                peak_kw=float(np.max(cluster_profile)),
                annual_kwh=annual_kwh,
            )
        )

    return clusters
