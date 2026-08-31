"""源荷匹配矩阵（Source–Load Matching Matrix）指标。

纯函数：按逐时需求分位把各热源的逐时出力归类到负荷区间，得到
"源 × 负荷分位区间" 的 MWh 匹配矩阵。零 Pyomo 依赖。
消费方：API 层与前端图表。

分位归类约定
------------
bin k（0 起）覆盖需求分位在 ``(quantiles[k], quantiles[k+1]]`` 区间的
小时；落在分位边界上的小时归入较低 bin。bin 标签为
``"{q_lo:.2f}-{q_hi:.2f}"``。
"""

from __future__ import annotations

from typing import Any

import numpy as np

_DEFAULT_QUANTILES = [0.0, 0.25, 0.5, 0.75, 1.0]


def _quantile_bin_labels(quantiles: list[float]) -> list[str]:
    """Build string bin labels from quantile boundaries."""
    return [
        f"{quantiles[i]:.2f}-{quantiles[i + 1]:.2f}"
        for i in range(len(quantiles) - 1)
    ]


def source_load_matching(
    dispatch: dict[str, Any],
    demand: np.ndarray,
    source_ids: list[str],
    zone_ids: list[str],
    load_quantiles: list[float] | None = None,
) -> dict[str, Any]:
    """Build the source-load matching matrix over the season.

    Each timestep is assigned to a load-level bin by its demand quantile;
    each source's hourly output [MW × 1 h = MWh] is accumulated into that
    bin.  The result is a ``source × quantile-bin`` matrix of MWh.

    Parameters
    ----------
    dispatch : dict[str, np.ndarray | dict[str, np.ndarray]]
        Two dispatch shapes are supported (semantic difference):

        - **Flat (operation)** — ``{source_id: np.ndarray [T]}``, hourly
          output of each source aggregated over zones [MW].  This is the
          shape produced by :func:`orchestration.core.planning.run_operation_pipeline`
          (``flat_dispatch`` / ``hourly_supply``).  ``zone_ids`` is
          ignored.
        - **Nested (optimize)** — ``{source_id: {zone_id: np.ndarray
          [T]}}``, per-source per-zone hourly output [MW].  This is the
          shape produced by ``extract_dispatch(inv_model).dispatch``
          (``dr.dispatch`` in
          :func:`orchestration.core.planning.run_full_optimize_pipeline`).
          Only zones listed in ``zone_ids`` are summed per source; all
          zones present in the value are used when ``zone_ids`` is empty.

        All arrays must share the same length ``T`` as ``demand``.
    demand : np.ndarray
        Hourly demand ``[T]`` in MW, or ``[T, Z]`` (summed over zones).
        Full-season chronology, same timesteps as ``dispatch``.
    source_ids : list[str]
        Source IDs to include as matrix rows, in output order.
    zone_ids : list[str]
        Zones to aggregate per source for the nested dispatch shape
        (ignored for the flat shape).
    load_quantiles : list[float] | None
        Demand quantile boundaries in ``[0, 1]`` (non-decreasing, at
        least two entries).  Default ``[0, 0.25, 0.5, 0.75, 1.0]`` →
        four bins.

    Returns
    -------
    dict
        Keys:

        - ``matrix`` : dict[str, dict[str, float]] —
          ``{source_id: {bin_label: mwh}}``, MWh per source per
          load-level bin.
        - ``quantile_bins`` : list[float] — the quantile boundaries used.
        - ``total_mwh`` : float — total dispatched heat of all sources
          (== sum of all matrix entries).

    Raises
    ------
    ValueError
        If a source in ``source_ids`` is missing from ``dispatch``, an
        array length mismatches ``T``, or ``load_quantiles`` is invalid.
    """
    quantiles = list(load_quantiles if load_quantiles is not None else _DEFAULT_QUANTILES)
    if len(quantiles) < 2:
        raise ValueError("load_quantiles must contain at least two boundaries")
    if any(q < 0.0 or q > 1.0 for q in quantiles):
        raise ValueError(f"load_quantiles must lie in [0, 1], got {quantiles}")
    if any(quantiles[i + 1] < quantiles[i] for i in range(len(quantiles) - 1)):
        raise ValueError(f"load_quantiles must be non-decreasing, got {quantiles}")

    demand_arr = np.asarray(demand, dtype=np.float64)
    if demand_arr.ndim == 1:
        hourly_demand = demand_arr
    elif demand_arr.ndim == 2:
        hourly_demand = demand_arr.sum(axis=1)
    else:
        raise ValueError(
            f"demand must be 1-D [T] or 2-D [T, Z], got shape {demand_arr.shape}"
        )

    n_t = len(hourly_demand)
    labels = _quantile_bin_labels(quantiles)
    if n_t == 0:
        return {
            "matrix": {src: dict.fromkeys(labels, 0.0) for src in source_ids},
            "quantile_bins": quantiles,
            "total_mwh": 0.0,
        }

    missing = [s for s in source_ids if s not in dispatch]
    if missing:
        raise ValueError(f"sources missing from dispatch: {missing}")

    # Hourly output per source [MW], flat shape.
    src_hourly: dict[str, np.ndarray] = {}
    for src in source_ids:
        val = dispatch[src]
        if isinstance(val, dict):
            zones = zone_ids if zone_ids else list(val)
            out = np.zeros(n_t, dtype=np.float64)
            for z in zones:
                if z in val:
                    zarr = np.asarray(val[z], dtype=np.float64)
                    if zarr.ndim != 1 or len(zarr) != n_t:
                        raise ValueError(
                            f"dispatch[{src!r}][{z!r}] must be 1-D of length {n_t}, "
                            f"got shape {zarr.shape}"
                        )
                    out += zarr
            src_hourly[src] = out
        else:
            arr = np.asarray(val, dtype=np.float64)
            if arr.ndim != 1 or len(arr) != n_t:
                raise ValueError(
                    f"dispatch[{src!r}] must be 1-D of length {n_t}, got shape {arr.shape}"
                )
            src_hourly[src] = arr

    # Bin assignment: bin index = number of *interior* quantile thresholds
    # strictly below the hour's demand (ties fall into the lower bin).
    thresholds = np.quantile(hourly_demand, quantiles)
    interior = thresholds[1:-1]
    bin_idx = np.array(
        [int(np.count_nonzero(interior < d)) for d in hourly_demand], dtype=np.int64
    )

    matrix: dict[str, dict[str, float]] = {
        src: dict.fromkeys(labels, 0.0) for src in source_ids
    }
    for src in source_ids:
        out = src_hourly[src]
        for i, lab in enumerate(labels):
            matrix[src][lab] = float(out[bin_idx == i].sum())

    total_mwh = float(sum(v for row in matrix.values() for v in row.values()))
    return {
        "matrix": matrix,
        "quantile_bins": quantiles,
        "total_mwh": total_mwh,
    }
