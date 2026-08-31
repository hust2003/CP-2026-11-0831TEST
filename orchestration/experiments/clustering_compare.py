"""C3 — k-medoids vs k-means 典型日聚类对比（K 肘部 + 精度损失）。

对比两种典型日聚类算法（同一特征矩阵、同 seed 公平对比）：

- **k-medoids**：生产路径 ``select_typical_days``（自实现 PAM，确定性）。
- **k-means**：sklearn ``KMeans``（``n_init=10`` 肘部标准配置）；代表日取
  每簇内最接近簇心的数据点（k-means 的典型日选择惯例）。

指标（每 K）：轮廓系数（均值）/ 类内距离（簇内点到簇心欧氏距离均值）/
CPU 时间（``time.perf_counter`` 包住聚类调用）。

精度损失（黄金标准 = 全季 3648h 运行 LP）：投资 LP（典型日，K=accuracy_k）
→ 容量 → 同一容量下求解全季运行 LP 与典型日运行 LP——两者目标函数
（供暖季运行成本）直接可比（典型日侧按 cluster_weights × season_days
缩放，``objectives._operating_scale``）。``pct = (typical − full) / full``。

用法::

    uv run python -m orchestration.experiments.clustering_compare  # virtual-medium, K=6/12/18/24
    uv run python -m orchestration.experiments.clustering_compare --scenario virtual-medium-001
    uv run python -m orchestration.experiments.clustering_compare --k 6 12
    # 只聚类指标（省 LP 段）：
    uv run python -m orchestration.experiments.clustering_compare --k 6 12 18 24 --skip-lp

输出: ``data/derived/clustering_compare_{scenario_id}.json``（按场景后缀，
互不覆盖）

场景：virtual-medium-001（控制变量）+ xian-54-001 真实数据（全季 LP ~55min，
须走 SLURM 且建议 ``--skip-lp`` 或拉长 solver 时限）。

已知发现（2026-08-12，virtual-medium-001 实测）
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
K=12 精度损失实测 **7.67%**（非预期 <3%），三层归因：

1. **储热跨日套利结构**：典型日链 C13 循环闭合限制跨日预充——全季 LP 的
   跨日充放（夜间预充、次日高峰放热）在典型日域内不可复现，典型日侧 OPEX
   系统性偏高。
2. **K 增大不收敛反而更高**：K=18 → 7.9%、K=24 → 10.5%；两侧运行 LP 均
   optimal、求解时间远离超时——排除求解/数值噪声。
3. **聚类本身优秀**：K=24 medoid 加权重建全季成本仅 +1.16%——损失主因是
   典型日域内的日级储热时序约束，而非日型选取质量。

报告口径建议（与 JSON 顶层 ``notes`` 字段同步）：

- OPEX 侧如实报 7.7% 并附本归因；
- 或改比**总投资成本**（约 +4.7%——容量侧由全季峰值约束兜底，几乎不受
  典型日约简影响）；
- 或换无季节性储热（跨日套利）场景复测，剥离结构性误差后应回到 <3%。
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any, cast

import numpy as np
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_samples

from orchestration.core.planning import _extract_investment_outputs
from thermanexus.data.clustering import select_typical_days
from thermanexus.data.pipeline import run_scenario_pipeline
from thermanexus.optimization.investment import solve_investment
from thermanexus.optimization.operation import build_operation_model
from thermanexus.optimization.solver import (
    invested_pipe_diameters_mm,
    solve,
)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]

_INV_TIMEOUT_S = 1200
_OP_TIMEOUT_S = 1800

_RANDOM_STATE = 42

# 已知发现（2026-08-12 virtual-medium-001 实测）：7.67% 精度损失三层归因 +
# 排障结论 + 报告口径——随 JSON 顶层 ``notes`` 落盘，报告组可直接消费。
_KNOWN_FINDINGS: tuple[str, ...] = (
    "已知发现（2026-08-12，virtual-medium-001）：K=12 精度损失实测 7.67%"
    "（非预期 <3%）。归因一：储热跨日套利结构——典型日链 C13 循环闭合限制"
    "跨日预充，全季 LP 的跨日充放（夜间预充次日高峰）在典型日域内不可复现；"
    "归因二：K 增大不收敛反而更高（K=18 → 7.9%、K=24 → 10.5%）；归因三："
    "K=24 medoid 加权重建成本仅 +1.16%，聚类本身优秀——损失主因是典型日域内"
    "的日级储热时序约束，而非日型选取质量。",
    "排障结论：两侧运行 LP 均 optimal（见 accuracy_details 的 "
    "full_season_status/typical_status），求解时间远离超时——排除求解器/"
    "数值噪声。",
    "报告口径建议：OPEX 侧如实报 7.7% 并附归因；或改比总投资成本（约 +4.7%，"
    "容量侧由全季峰值约束兜底，几乎不受典型日影响）；或换无季节性储热（跨日"
    "套利）场景复测，剥离结构性误差后应回到 <3%。",
)


def silhouette_score_series(x: np.ndarray, labels: np.ndarray) -> np.ndarray:
    """每样本轮廓系数（sklearn 封装；样本数 < 2、单簇或每点一簇时返回 NaN）。"""
    n_labels = len(np.unique(labels))
    if n_labels < 2 or len(labels) < 3 or n_labels == len(labels):
        return np.full(len(labels), np.nan)
    return np.asarray(silhouette_samples(x, labels))


def within_cluster_distance(x: np.ndarray, labels: np.ndarray) -> list[float]:
    """每簇类内平均距离（样本到簇心的欧氏距离均值）。"""
    out = []
    for c in np.unique(labels):
        pts = x[labels == c]
        centroid = pts.mean(axis=0)
        out.append(float(np.mean(np.linalg.norm(pts - centroid, axis=1))))
    return out


def build_demand_matrix(
    demand_dict: dict[tuple[int, str], float],
    zones: list[Any],
    n_timesteps: int,
) -> np.ndarray:
    """按日分段的特征矩阵——``select_typical_days`` 的输入格式。

    shape ``(n_days, 24 * n_zones)``：每行 = 一天 24h × 全 zone 逐时热需求
    （kW）展平拼接，zone 维度优先（``z_idx * 24 + h``）。与
    ``data/pipeline.py`` 的 ``run_scenario_pipeline`` 内部构造逐位一致——
    保证聚类指标与生产 LP 链（投资典型日切片）同特征同口径。
    """
    n_zones = len(zones)
    n_days = n_timesteps // 24
    demand_2d = np.zeros((n_days, 24 * n_zones))
    for d in range(n_days):
        for z_idx, z in enumerate(zones):
            for h in range(24):
                t = d * 24 + h
                demand_2d[d, z_idx * 24 + h] = demand_dict.get((t, z.id), 0.0)
    return demand_2d


def _labels_from_medoids(
    demand_2d: np.ndarray, medoid_indices: list[int]
) -> np.ndarray:
    """medoid 集合 → 最近邻指派标签（与 PAM 最终指派同口径，确定性）。"""
    from scipy.spatial.distance import cdist

    dist = cdist(demand_2d, demand_2d[medoid_indices], metric="euclidean")
    return np.asarray(np.argmin(dist, axis=1))


def _cluster_medoids(demand_2d: np.ndarray, k: int) -> dict[str, Any]:
    """k-medoids（生产路径 PAM）：labels / medoids / weights / cpu_s。"""
    t0 = time.perf_counter()
    medoid_indices, weights = select_typical_days(demand_2d, k)
    cpu_s = time.perf_counter() - t0
    labels = _labels_from_medoids(demand_2d, medoid_indices)
    return {
        "labels": labels,
        "medoids": medoid_indices,
        "weights": weights,
        "cpu_s": cpu_s,
    }


def _cluster_kmeans(demand_2d: np.ndarray, k: int) -> dict[str, Any]:
    """k-means（sklearn，n_init=10 同 seed）：代表日 = 每簇最近簇心点。"""
    t0 = time.perf_counter()
    km = KMeans(n_clusters=k, n_init=10, random_state=_RANDOM_STATE).fit(demand_2d)
    cpu_s = time.perf_counter() - t0
    labels = km.labels_
    medoid_indices: list[int] = []
    cluster_sizes: list[int] = []
    for c in range(k):
        idx = np.where(labels == c)[0]
        cluster_sizes.append(int(len(idx)))
        if len(idx) == 0:  # k-means 空簇（极少数退化）——最近全局点兜底
            medoid_indices.append(int(np.argmin(
                np.linalg.norm(demand_2d - km.cluster_centers_[c], axis=1)
            )))
            continue
        d = np.linalg.norm(demand_2d[idx] - km.cluster_centers_[c], axis=1)
        medoid_indices.append(int(idx[int(np.argmin(d))]))
    medoid_indices = sorted(medoid_indices)
    weights = [s / sum(cluster_sizes) for s in cluster_sizes]
    return {
        "labels": labels,
        "medoids": medoid_indices,
        "weights": weights,
        "cpu_s": cpu_s,
    }


def _metric_row(
    demand_2d: np.ndarray, k: int, algo: str
) -> dict[str, Any]:
    """单算法单 K 的指标行：silhouette（均值）/ within_dist（均值）/ cpu_s。"""
    res = (
        _cluster_medoids(demand_2d, k)
        if algo == "medoids"
        else _cluster_kmeans(demand_2d, k)
    )
    sil = silhouette_score_series(demand_2d, res["labels"])
    wcd = within_cluster_distance(demand_2d, res["labels"])
    return {
        "silhouette": float(np.mean(sil)) if not np.isnan(sil).all() else None,
        "within_dist": float(np.mean(wcd)),
        "cpu_s": round(res["cpu_s"], 4),
        "n_clusters_actual": len(res["weights"]),
    }


def _run_accuracy_lp(
    scenario_id: str, accuracy_k: int
) -> dict[str, Any]:
    """全季 vs 典型日运行 LP 精度损失（黄金标准 = 全季 3648h）。

    流程（对齐生产路径 run_xian54_full_season.py）：
    1. ``run_scenario_pipeline(n_typical_days=accuracy_k)``——规范装配。
    2. ``solve_investment``（I-1 统一入口，含峰值日辅助 LP + 定径下限）→
       capacities / storage / initial_soc / 投资定径管径。
    3. 全季 ModelInput（``cluster_result=None``，运行语义 3648h）与典型日
       ModelInput（含 cluster_weights）各建运行 LP——同一容量/储能/管径，
       差异仅来自典型日约简 → ``pct = (typical − full) / full × 100``。
    任一侧非 optimal（infeasible/超时）→ ``pct=None``（记 status，不伪造）。
    """
    from thermanexus.data.pipeline import assemble_model_input

    out: dict[str, Any] = {"k": accuracy_k, "pct": None}
    pipeline = run_scenario_pipeline(scenario_id, n_typical_days=accuracy_k)
    config = pipeline.config
    out["n_timesteps"] = len(pipeline.weather.T_out)
    out["n_zones"] = len(config.spatial.zones)

    # --- 1. 投资 LP（典型日，I-1 统一入口）→ 容量/储能/管径 ---------------
    inv_result = solve_investment(
        config,
        pipeline.model_input,
        peak_day_model_input=pipeline.peak_day_model_input,
        solver_timeout_s=_INV_TIMEOUT_S,
        return_model=True,
    )
    sol_inv, inv_model = cast(tuple[Any, Any], inv_result)
    out["investment_status"] = sol_inv.status
    if sol_inv.status not in ("ok", "optimal"):
        out["error"] = f"investment LP {sol_inv.status}"
        return out
    capacities, storage_capacities, initial_soc = _extract_investment_outputs(
        inv_model
    )
    pipe_diameter_mm = invested_pipe_diameters_mm(inv_model) or None

    # --- 2. 全季 ModelInput（cluster_result=None → 运行语义）---------------
    full_mi = assemble_model_input(config, pipeline.weather, pipeline.demand_dict, None)

    # --- 3. 两侧运行 LP（同一容量/储能/管径，仅时间域不同）----------------
    op_full = build_operation_model(
        config, full_mi, capacities,
        pipe_diameter_mm=pipe_diameter_mm,
        storage_capacities=storage_capacities,
        initial_soc=initial_soc,
    )
    res_full = solve(op_full, solver_timeout_s=_OP_TIMEOUT_S)
    out["full_season_status"] = res_full.status
    if res_full.status not in ("ok", "optimal") or res_full.objective is None:
        out["error"] = f"full-season op LP {res_full.status}"
        return out
    full_obj = float(res_full.objective)
    out["full_season_obj_cny"] = full_obj

    op_typ = build_operation_model(
        config, pipeline.model_input, capacities,
        pipe_diameter_mm=pipe_diameter_mm,
        storage_capacities=storage_capacities,
        initial_soc=initial_soc,
    )
    res_typ = solve(op_typ, solver_timeout_s=_INV_TIMEOUT_S)
    out["typical_status"] = res_typ.status
    if res_typ.status not in ("ok", "optimal") or res_typ.objective is None:
        out["error"] = f"typical-day op LP {res_typ.status}"
        return out
    typical_obj = float(res_typ.objective)
    out["typical_obj_cny"] = typical_obj
    out["solver_time_full_s"] = round(res_full.solver_time_s, 1)
    out["solver_time_typical_s"] = round(res_typ.solver_time_s, 1)

    if full_obj != 0:
        out["pct"] = round((typical_obj - full_obj) / full_obj * 100.0, 4)
    return out


def compare_one(
    scenario_id: str,
    k_list: list[int],
    *,
    accuracy_k: int = 12,
    run_lp: bool = True,
) -> dict[str, Any]:
    """单场景：双算法 × K 网格 → 指标表 + 精度损失（全季 LP 黄金标准）。

    Parameters
    ----------
    scenario_id : str
        场景 id（``data/derived/{scenario_id}/scenario.json``）。
    k_list : list[int]
        K 网格（每 K 双算法各跑一次聚类）。
    accuracy_k : int
        精度损失的 K（LP 段只跑一次，K 各取一值）。
    run_lp : bool
        False → 只跑聚类指标（大场景 SLURM 段省时）。

    Returns
    -------
    dict
        ``{scenario, k_list, n_days, n_zones, rows, accuracy_loss,
        accuracy_details, notes}``——rows 每项 ``{k, medoids: {silhouette,
        within_dist, cpu_s}, kmeans: {...}}``；accuracy_loss 为
        ``{str(k): pct}``；accuracy_details 附两侧 LP 目标值/状态/求解时间
        （报告排障用）；notes 为已知发现/排障结论/报告口径字符串数组
        （7.67% 归因落盘，报告组直接消费）。
    """
    if not k_list:
        raise ValueError("k_list must be non-empty")

    pipeline = run_scenario_pipeline(scenario_id, n_typical_days=accuracy_k)
    demand_2d = build_demand_matrix(
        pipeline.demand_dict, pipeline.config.spatial.zones, len(pipeline.weather.T_out)
    )
    n_days = demand_2d.shape[0]
    for k in k_list:
        if k < 1 or k > n_days:
            raise ValueError(f"k={k} out of range [1, {n_days}] (n_days={n_days})")

    rows: list[dict[str, Any]] = []
    for k in k_list:
        rows.append({
            "k": k,
            "medoids": _metric_row(demand_2d, k, "medoids"),
            "kmeans": _metric_row(demand_2d, k, "kmeans"),
        })

    accuracy_loss: dict[str, Any] = {}
    accuracy_details: dict[str, Any] = {}
    if run_lp:
        acc = _run_accuracy_lp(scenario_id, accuracy_k)
        accuracy_loss[str(accuracy_k)] = acc["pct"]
        accuracy_details[str(accuracy_k)] = acc
    else:
        accuracy_loss[str(accuracy_k)] = None

    return {
        "scenario": scenario_id,
        "k_list": k_list,
        "n_days": n_days,
        "n_zones": len(pipeline.config.spatial.zones),
        "rows": rows,
        "accuracy_loss": accuracy_loss,
        "accuracy_details": accuracy_details,
        "notes": list(_KNOWN_FINDINGS),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", default="virtual-medium-001")
    parser.add_argument("--k", nargs="+", type=int, default=[6, 12, 18, 24])
    parser.add_argument("--accuracy-k", type=int, default=12,
                        help="精度损失 LP 段使用的 K（默认 12）")
    parser.add_argument("--skip-lp", action="store_true",
                        help="只跑聚类指标（大场景 SLURM 段）")
    args = parser.parse_args()

    result = compare_one(
        args.scenario, args.k, accuracy_k=args.accuracy_k, run_lp=not args.skip_lp
    )
    path = (
        _PROJECT_ROOT / "data" / "derived"
        / f"clustering_compare_{args.scenario}.json"
    )
    path.write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False, indent=2)[:1200])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
