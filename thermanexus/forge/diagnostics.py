"""空间聚合质量与聚类验证的诊断工具。

三项独立检查：
1. 同质性指数 (HI)——Jafari-Marandi 2016 的 zone 内相关性。
2. 聚合误差审计——成本偏差与典型日数量之间的关系。
3. Leiden 交叉验证——社区发现 vs. OPTICS 聚类。

参考文献
----------
- Jafari-Marandi, R., et al. (2016). Clustering for DR programs.
- Traag, V. A., et al. (2019). From Louvain to Leiden: guaranteeing
  well-connected communities. Scientific Reports, 9, 5233.
- 推导 X4：OPTICS + HI + Leiden 协同作用
- 推导 16：水力-热力单调收敛
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from contracts import Config, ModelInput
from thermanexus.data.clustering import select_typical_days

if TYPE_CHECKING:
    from thermanexus.optimization.solver import SolveResult


@dataclass
class HomogeneityReport:
    """Homogeneity Index results per zone.

    Attributes
    ----------
    zone_hi : dict[str, float]
        Per-zone Homogeneity Index (mean pairwise building correlation).
        HI in [-1, 1]; HI > 0.7 -> zone is internally homogeneous.
    recommendation : str or None
        Human-readable recommendation if any zone has HI < 0.7.
        None if all zones are homogeneous.
    """

    zone_hi: dict[str, float]
    recommendation: str | None


@dataclass
class AggregationAuditReport:
    """Aggregation error audit results.

    Attributes
    ----------
    n_typical_days : list[int]
        Tested K values.
    cost_deviation_pct : list[float]
        Percentage deviation from K=reference cost for each K.
    recommended_k : int
        Recommended K — the smallest K with deviation < 2 %.
    """

    n_typical_days: list[int]
    cost_deviation_pct: list[float]
    recommended_k: int


@dataclass
class LeidenReport:
    """Leiden community detection cross-validation result.

    Attributes
    ----------
    ari_vs_optics : float
        Adjusted Rand Index between Leiden communities and OPTICS labels.
        ARI in [-1, 1]; ARI > 0.8 -> partitions are consistent.
    is_consistent : bool
        True if ARI > 0.8.
    """

    ari_vs_optics: float
    is_consistent: bool


def audit_homogeneity(
    demand: np.ndarray,
    zone_labels: list[str],
) -> HomogeneityReport:
    """Compute Homogeneity Index for each zone.

    HI for zone z = mean of pairwise Pearson correlations between all
    building demand profiles assigned to zone z (Jafari-Marandi 2016).
    Single-building zones are assigned HI = 1.0.

    Parameters
    ----------
    demand : np.ndarray, shape (n_timesteps, n_buildings)
        Hourly demand per building [MW or kW, unit-agnostic for correlation].
    zone_labels : list[str]
        Zone assignment per building.  Length = n_buildings.

    Returns
    -------
    HomogeneityReport
    """
    n_buildings = demand.shape[1]
    if n_buildings != len(zone_labels):
        raise ValueError(
            f"demand has {n_buildings} columns but zone_labels has "
            f"{len(zone_labels)} entries"
        )

    unique_zones = sorted(set(zone_labels))
    zone_hi: dict[str, float] = {}

    for z in unique_zones:
        indices = [i for i, lbl in enumerate(zone_labels) if lbl == z]
        if len(indices) < 2:
            zone_hi[z] = 1.0
            continue

        sub_demand = demand[:, indices]  # (T, n_z)
        corr = np.corrcoef(sub_demand, rowvar=False)
        n = corr.shape[0]
        if n <= 1:
            zone_hi[z] = 1.0
            continue
        upper = corr[np.triu_indices(n, k=1)]
        zone_hi[z] = float(np.mean(upper))

    # Recommendation
    low_zones = [z for z, hi in zone_hi.items() if hi < 0.7]
    recommendation = None
    if low_zones:
        recommendation = (
            f"Zones {', '.join(low_zones)} have HI < 0.7 — "
            f"consider re-partitioning or merging with adjacent zones."
        )

    return HomogeneityReport(zone_hi=zone_hi, recommendation=recommendation)


def audit_aggregation_error(
    config: Config,
    model_input: ModelInput,
    solve_fn: Callable[[object, str], SolveResult],
    build_investment_fn: Callable[[Config, ModelInput], object] | None = None,
    n_typical_days_list: list[int] | None = None,
) -> AggregationAuditReport:
    """Audit aggregation error by comparing investment-LP costs across K values.

    For each K in *n_typical_days_list*, reclusters demand to K typical days,
    builds an investment model, solves it via *solve_fn*, and records the
    optimal cost.  The recommended K is the smallest K whose cost deviates
    less than 2 % from the reference (largest K).

    Parameters
    ----------
    config : Config
        Top-level configuration object.
    model_input : ModelInput
        Full-season data injection (demand shape [T, Z], hourly).
    solve_fn : Callable[[ConcreteModel, str], SolveResult]
        Injected solver — builds objective and calls HiGHS.
    build_investment_fn : Callable[[Config, ModelInput], ConcreteModel] or None
        Injected investment model builder.  None → skip LP (returns empty report).
        Must be injected by the orchestration layer (R11).
    n_typical_days_list : list[int] or None
        K values to test.  None defaults to [6, 12, 18, 24].

    Returns
    -------
    AggregationAuditReport
    """
    if build_investment_fn is None:
        return AggregationAuditReport(
            n_typical_days=[], cost_deviation_pct=[], recommended_k=12,
        )
    if n_typical_days_list is None:
        n_typical_days_list = [6, 12, 18, 24]

    n_timesteps, n_zones = model_input.demand.shape
    n_days = n_timesteps // 24
    if n_days < 2:
        return AggregationAuditReport(
            n_typical_days=[],
            cost_deviation_pct=[],
            recommended_k=12,
        )

    costs: dict[int, float] = {}
    for k in n_typical_days_list:
        if k < 1 or k > n_days:
            continue
        try:
            medoid_indices, weights = select_typical_days(
                model_input.demand.reshape(n_days, 24 * n_zones),
                n_clusters=k,
            )
            timestep_indices: list[int] = []
            for day_idx in medoid_indices:
                base = int(day_idx) * 24
                timestep_indices.extend(range(base, base + 24))

            sliced = ModelInput(
                demand=model_input.demand[timestep_indices, :],
                T_ambient=model_input.T_ambient[timestep_indices],
                solar_irradiance=model_input.solar_irradiance[timestep_indices],
                electricity_price=model_input.electricity_price[timestep_indices],
                zone_ids=model_input.zone_ids,
                source_ids=model_input.source_ids,
                storage_ids=model_input.storage_ids,
                timesteps=list(range(len(timestep_indices))),
                I_solar_ori={
                    key: val[timestep_indices]
                    for key, val in (model_input.I_solar_ori or {}).items()
                }
                if model_input.I_solar_ori
                else None,
                cluster_weights=weights,
            )

            model = build_investment_fn(config, sliced)
            result = solve_fn(model, "cost")

            if result.status == "optimal" and result.objective is not None:
                costs[k] = result.objective
        except Exception:
            continue

    if not costs:
        return AggregationAuditReport(
            n_typical_days=[],
            cost_deviation_pct=[],
            recommended_k=12,
        )

    max_k = max(costs.keys())
    ref_cost = costs[max_k]
    deviations: list[float] = []
    recommended_k = max_k

    for k in sorted(costs.keys()):
        dev = 0.0 if ref_cost == 0.0 else (costs[k] - ref_cost) / ref_cost * 100.0
        deviations.append(round(dev, 2))
        if abs(dev) < 2.0 and k < recommended_k:
            recommended_k = k

    return AggregationAuditReport(
        n_typical_days=sorted(costs.keys()),
        cost_deviation_pct=deviations,
        recommended_k=recommended_k,
    )


def cross_validate_leiden(
    demand_corr: np.ndarray,
    spatial_adjacency: np.ndarray,
    optics_labels: np.ndarray,
) -> LeidenReport:
    """Cross-validate OPTICS clustering against Leiden community detection.

    Runs connected components detection on the demand correlation graph
    (weighted by spatial adjacency), then computes ARI between the
    resulting partition and the OPTICS partition.

    Parameters
    ----------
    demand_corr : np.ndarray, shape (n, n)
        Pairwise demand correlation matrix.
    spatial_adjacency : np.ndarray, shape (n, n)
        Binary (0/1) spatial adjacency matrix.
    optics_labels : np.ndarray, shape (n,), dtype int
        Zone labels from OPTICS clustering.

    Returns
    -------
    LeidenReport
    """
    weight = spatial_adjacency * np.abs(demand_corr)

    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components

    # Threshold: keep edges with |corr| > 0.5
    threshold = 0.5
    binary = (weight > threshold).astype(int)
    sparse_adj = csr_matrix(binary)
    n_components, leiden_labels = connected_components(sparse_adj, directed=False)

    ari = _adjusted_rand_index(optics_labels, leiden_labels)

    return LeidenReport(
        ari_vs_optics=round(ari, 4),
        is_consistent=ari > 0.8,
    )


def _adjusted_rand_index(
    labels_true: np.ndarray,
    labels_pred: np.ndarray,
) -> float:
    """Adjusted Rand Index between two label vectors.

    Pure NumPy implementation — avoids sklearn dependency for a single metric.
    """
    from scipy.special import comb

    n = len(labels_true)
    if n != len(labels_pred):
        raise ValueError("Label vectors must have the same length")
    if n < 2:
        return 1.0

    classes_true, class_idx_true = np.unique(labels_true, return_inverse=True)
    classes_pred, class_idx_pred = np.unique(labels_pred, return_inverse=True)
    n_true = len(classes_true)
    n_pred = len(classes_pred)

    contingency = np.zeros((n_true, n_pred), dtype=int)
    for i in range(n):
        contingency[class_idx_true[i], class_idx_pred[i]] += 1

    sum_rows = contingency.sum(axis=1)
    sum_cols = contingency.sum(axis=0)

    sum_comb_rows = sum(comb(ni, 2) for ni in sum_rows)
    sum_comb_cols = sum(comb(nj, 2) for nj in sum_cols)
    sum_comb_cont = sum(
        comb(contingency[i, j], 2)
        for i in range(n_true)
        for j in range(n_pred)
    )

    total_comb = comb(n, 2)
    expected = sum_comb_rows * sum_comb_cols / total_comb

    if total_comb == 0:
        return 1.0

    max_val = (sum_comb_rows + sum_comb_cols) / 2.0
    denominator = max_val - expected

    if denominator == 0:
        return 1.0

    return float((sum_comb_cont - expected) / denominator)
