"""Pareto 前沿决策支持工具。

纯函数，对 Pareto 最优点集进行操作。不引用 Pyomo，
不依赖 thermanexus 内部模块——仅依赖 numpy。

膝点是二维 Pareto 前沿上边际替代率变化最剧烈的解——即收益递减点，
越过此点后，进一步改善某一目标需以另一目标的超比例牺牲为代价。

TOPSIS 是多准则决策方法（Hwang & Yoon, 1981），通过计算各方案与
理想解和负理想解的欧氏距离进行排序。适用于任意维度的 Pareto 前沿。
"""

from __future__ import annotations

from typing import Any

import numpy as np

# =============================================================================
# 膝点检测（二维 Pareto）
# =============================================================================


def knee_point(
    pareto_points: list[dict[str, Any]],
    x_key: str = "cost",
    y_key: str = "emission",
) -> dict[str, Any]:
    """Detect the knee point on a 2-D Pareto front via the angle method.

    The Pareto front is assumed to be sorted by *x_key* ascending (which
    implies *y_key* descending for a cost-emission trade-off).  The
    algorithm normalises both axes to [0, 1], then computes the angle
    between successive edge vectors for each interior point.  The point
    with the largest angle is the knee — it sits at the sharpest bend of
    the frontier.

    Parameters
    ----------
    pareto_points : list[dict]
        Pareto-optimal solutions.  Each dict must contain at least
        ``x_key`` and ``y_key`` as numeric values.
    x_key : str
        Dict key for the x-axis criterion (default ``"cost"``).
    y_key : str
        Dict key for the y-axis criterion (default ``"emission"``).

    Returns
    -------
    dict
        The knee-point dict from the input list, augmented with
        ``"knee_angle_deg"`` (float).

    Notes
    -----
    - Two or fewer points: returns the point with the median x value
      without computing angles (degenerate case).
    - If the frontier is nearly flat (all angles < 5°), the knee is
      weak — the returned point is still mathematically the sharpest
      bend but may not represent a meaningful decision threshold.
    """
    if len(pareto_points) <= 2:
        idx = len(pareto_points) // 2
        result = dict(pareto_points[idx])
        result["knee_angle_deg"] = 0.0
        return result

    xs = np.array([p[x_key] for p in pareto_points], dtype=float)
    ys = np.array([p[y_key] for p in pareto_points], dtype=float)

    # Normalise to [0, 1]
    xs_norm = _minmax_scale(xs)
    ys_norm = _minmax_scale(ys)

    # Edge vectors between consecutive points
    vecs = np.column_stack([np.diff(xs_norm), np.diff(ys_norm)])  # shape (N-1, 2)

    # Angle at each interior point i = angle between vecs[i-1] and vecs[i]
    angles = np.zeros(len(pareto_points))
    for i in range(1, len(vecs)):
        v1 = vecs[i - 1]
        v2 = vecs[i]
        cos_theta = np.dot(v1, v2) / (np.linalg.norm(v1) * np.linalg.norm(v2))
        cos_theta = float(np.clip(cos_theta, -1.0, 1.0))
        angles[i] = np.degrees(np.arccos(cos_theta))

    knee_idx = int(np.argmax(angles))
    result = dict(pareto_points[knee_idx])
    result["knee_angle_deg"] = float(angles[knee_idx])
    return result


# =============================================================================
# TOPSIS 多准则决策（N 维 Pareto）
# =============================================================================


def topsis(
    pareto_points: list[dict[str, Any]],
    criteria: dict[str, str],
    weights: dict[str, float] | None = None,
) -> dict[str, Any]:
    """TOPSIS multi-criteria decision making on a Pareto front.

    For each criterion the user specifies whether lower values are better
    (``"min"``) or higher values are better (``"max"``).  The method
    normalises the decision matrix via Euclidean norm, identifies the ideal
    and negative-ideal solutions, computes Euclidean distances to both, and
    returns the point with the highest relative closeness to the ideal.

    Implements the method from Hwang & Yoon (1981), as applied in
    Lin et al. (2026) Energy 349, 140645.

    Parameters
    ----------
    pareto_points : list[dict]
        Pareto-optimal solutions.  Each dict must contain all criterion
        keys listed in ``criteria`` as numeric values.
    criteria : dict[str, str]
        Mapping of criterion key → optimization direction.
        ``"min"`` = smaller is better (e.g. cost, emission).
        ``"max"`` = larger is better (e.g. exergy efficiency).
    weights : dict[str, float] or None
        Optional per-criterion weights (must sum to 1).  If ``None``,
        all criteria are equally weighted.

    Returns
    -------
    dict
        The best-compromise solution from the Pareto front, augmented
        with ``"topsis_score"`` (float in [0, 1]) and ``"topsis_rank"``
        (int, 1 = best).

    Raises
    ------
    ValueError
        If *pareto_points* is empty or fewer than 2 points.
        If a criterion key is missing from any point.
        If *weights* keys do not match *criteria* keys.
    """
    if len(pareto_points) < 1:
        raise ValueError("pareto_points must not be empty")
    if len(pareto_points) < 2:
        result = dict(pareto_points[0])
        result["topsis_score"] = 1.0
        result["topsis_rank"] = 1
        return result

    n_criteria = len(criteria)
    n_points = len(pareto_points)

    # Validate and parse
    criteria_keys = list(criteria.keys())
    for pt in pareto_points:
        for k in criteria_keys:
            if k not in pt:
                raise ValueError(f"Pareto point missing required criterion {k!r}")

    if weights is not None:
        if set(weights.keys()) != set(criteria_keys):
            raise ValueError(
                f"weights keys {set(weights.keys())} do not match "
                f"criteria keys {set(criteria_keys)}"
            )
        w = np.array([weights[k] for k in criteria_keys], dtype=float)
        if not np.isclose(w.sum(), 1.0):
            raise ValueError("weights must sum to 1")
    else:
        w = np.full(n_criteria, 1.0 / n_criteria, dtype=float)

    # Build decision matrix: shape (n_points, n_criteria)
    mat = np.array(
        [[pt[k] for k in criteria_keys] for pt in pareto_points],
        dtype=float,
    )

    # Step 1: Euclidean normalisation (Eq. 45)
    norms = np.sqrt(np.sum(mat ** 2, axis=0, keepdims=True))
    norms = np.where(norms < 1e-15, 1.0, norms)  # avoid division by zero
    mat_norm = mat / norms

    # Step 2: Determine ideal and negative-ideal points
    is_min = np.array([criteria[k] == "min" for k in criteria_keys], dtype=bool)

    ideal = np.where(is_min, mat_norm.min(axis=0), mat_norm.max(axis=0))
    neg_ideal = np.where(is_min, mat_norm.max(axis=0), mat_norm.min(axis=0))

    # Step 3: Weighted Euclidean distances (Eq. 46-47)
    diff_ideal = mat_norm - ideal[np.newaxis, :]  # (n, p) - (p,)
    diff_neg = mat_norm - neg_ideal[np.newaxis, :]

    ed_plus = np.sqrt(np.sum(w[np.newaxis, :] * (diff_ideal ** 2), axis=1))
    ed_minus = np.sqrt(np.sum(w[np.newaxis, :] * (diff_neg ** 2), axis=1))

    # Step 4: Relative closeness (Eq. 48)
    denom = ed_plus + ed_minus
    denom = np.where(denom < 1e-15, 1.0, denom)
    scores = ed_minus / denom

    # Step 5: Rank and return best
    rank_order = np.argsort(-scores)  # descending: highest score first
    best_idx = int(rank_order[0])

    result = dict(pareto_points[best_idx])
    result["topsis_score"] = float(scores[best_idx])
    result["topsis_rank"] = 1

    # Attach rank info (auxiliary, not in returned dict)
    result["_topsis_scores"] = {
        pareto_points[i].get("label", str(i)): float(scores[i])
        for i in range(n_points)
    }

    return result


# =============================================================================
# 内部工具
# =============================================================================


def _minmax_scale(arr: np.ndarray) -> np.ndarray:
    """Scale array to [0, 1].  Returns zeros if all values are equal."""
    rng = float(arr.max() - arr.min())
    if rng < 1e-12:
        return np.zeros_like(arr)
    # np.min() returns Any for generic ndarray — wrap in asarray so the
    # declared ndarray return type holds.
    return np.asarray((arr - arr.min()) / rng)
