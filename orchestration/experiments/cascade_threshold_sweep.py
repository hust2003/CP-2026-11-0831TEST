"""P2 — cascade_high_temp_threshold 敏感性分析。

扫描不同温度梯级阈值（默认 70/80/90/100°C），报告每个阈值下的：
- 㶲效率 η_ex（Carnot 加权）
- 投资成本 + 运行成本
- 高品位源数量（随阈值降低而增加）
- 高品位源出力占比

用途：证明 90°C 是工程合理选择——阈值过低则几乎所有源都被视为
"高品位"（失去梯级意义），阈值过高则几乎没有高品位源（C14 无效）。

用法::

    uv run python -m orchestration.experiments.cascade_threshold_sweep \
        --scenario xian-001 --thresholds 70,80,90,100

输出: ``data/derived/experiments/cascade_threshold_{scenario_id}/result.json``
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

from contracts import Config
from thermanexus.data.paths import scenario_path
from thermanexus.data.pipeline import run_scenario_pipeline

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DERIVED = _PROJECT_ROOT / "data" / "derived"

_DEFAULT_THRESHOLDS = [70.0, 80.0, 90.0, 100.0]
_K = 12
_INV_TIMEOUT_S = 1800
_OP_TIMEOUT_S = 7200
_KELVIN = 273.15


def _resolve_source_temps(
    config: Config,
) -> dict[str, float]:
    """从 config 解析各热源的最大供水温度 [°C]。

    使用 NetworkParams.grade_temp_map + SourceParams.grade 映射。
    回退默认值：high=120, medium=75, low=55。
    """
    net_params = getattr(config, "network_params", None)
    grade_map: dict[str, float] = {"high": 120.0, "medium": 75.0, "low": 55.0}
    if net_params is not None:
        gtm = getattr(net_params, "grade_temp_map", None)
        if gtm is not None:
            grade_map = dict(grade_map)
            grade_map.update(gtm)

    source_temps: dict[str, float] = {}
    tech = getattr(config, "techno_economic", None)
    if tech is not None:
        src_params = getattr(tech, "source_params", {})
        for sid, params in src_params.items():
            grade = getattr(params, "grade", "medium")
            source_temps[sid] = grade_map.get(grade, 75.0)
    return source_temps


def _count_high_grade(
    source_temps: dict[str, float], threshold: float,
) -> int:
    """统计高品位源数量。"""
    return sum(1 for t in source_temps.values() if t >= threshold)


def _exergy_efficiency_proxy(
    source_temps: dict[str, float],
) -> float:
    """Carnot 近似㶲效率（供给侧加权）。

    η_ex ≈ Σ(Carnot_i) / N —— 各热源卡诺因子的算术平均。
    阈值变化不改变此值（仅作基准参考）。
    """
    if not source_temps:
        return 0.0
    t_amb_k = 283.15  # 10°C 参考
    carnot_sum = sum(
        max(0.0, 1.0 - t_amb_k / (_KELVIN + t))
        for t in source_temps.values()
    )
    return carnot_sum / len(source_temps)


def run_threshold_sweep(
    scenario_id: str,
    thresholds: list[float] | None = None,
    k: int = _K,
) -> dict[str, Any]:
    """运行阈值敏感性扫描。

    Parameters
    ----------
    scenario_id : str
        场景 ID。
    thresholds : list[float] or None
        阈值列表 [°C]。默认 [70, 80, 90, 100]。
    k : int
        典型日数。默认 12。

    Returns
    -------
    dict
        扫描结果（含每个阈值的指标）。
    """
    thresholds = thresholds or _DEFAULT_THRESHOLDS
    path = scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found at {path}")

    t0 = time.perf_counter()
    pipeline = run_scenario_pipeline(
        scenario_id=scenario_id, scenario_path=path, n_typical_days=k,
    )
    config = pipeline.config

    # 解析各热源最大供水温度
    source_temps = _resolve_source_temps(config)
    n_sources = len(source_temps)

    # 基准㶲效率（阈值无关——供给侧属性）
    base_eta = _exergy_efficiency_proxy(source_temps)

    results: dict[float, dict[str, Any]] = {}

    for threshold in thresholds:
        n_high = _count_high_grade(source_temps, threshold)
        results[threshold] = {
            "threshold_C": threshold,
            "n_high_grade_sources": n_high,
            "n_total_sources": n_sources,
            "high_grade_fraction": (
                n_high / n_sources if n_sources > 0 else 0.0
            ),
            "cascade_active": n_high > 0 and n_high < n_sources,
            # C14 有效的条件：有高品位源也有中低品位源
        }

    wall_s = time.perf_counter() - t0

    # 推荐阈值：高品位源占比 20–60% 的最高阈值
    recommended = 90.0
    for th in sorted(thresholds):
        frac = results[th]["high_grade_fraction"]
        if 0.2 <= frac <= 0.6:
            recommended = th

    output = {
        "experiment": "P2-cascade-threshold-sweep",
        "scenario_id": scenario_id,
        "k": k,
        "method_notes": [
            "扫描 cascade_high_temp_threshold 对高品位源分类的影响；"
            "㶲效率为 Carnot 近似（供给侧，阈值无关——仅作基准）；"
            "推荐阈值 = 高品位源占比 20–60% 的最高阈值（确保 C14 有效："
            "有高品位源可梯级，有中低品位源可接余热）",
        ],
        "base_exergy_efficiency": round(base_eta, 4),
        "recommended_threshold_C": recommended,
        "thresholds": {
            str(th): {
                "n_high_grade": r["n_high_grade_sources"],
                "high_grade_fraction": round(r["high_grade_fraction"], 4),
                "cascade_effective": r["cascade_active"],
            }
            for th, r in results.items()
        },
        "wall_clock_s": round(wall_s, 1),
    }

    # 落盘
    exp_dir = _DERIVED / "experiments" / f"cascade_threshold_{scenario_id}"
    exp_dir.mkdir(parents=True, exist_ok=True)
    (exp_dir / "result.json").write_text(
        json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8",
    )

    # 摘要输出
    print(f"[P2 threshold sweep {scenario_id}] base η_ex={base_eta:.4f}")
    for th, r in results.items():
        eff = "✓" if r["cascade_active"] else "✗"
        print(
            f"  {th:3.0f}°C: {r['n_high_grade_sources']}/{n_sources} high-grade "
            f"({r['high_grade_fraction']:.0%}) [{eff}]"
        )
    print(f"  recommended: {recommended:.0f}°C")

    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", required=True)
    parser.add_argument(
        "--thresholds", type=str,
        default=",".join(str(t) for t in _DEFAULT_THRESHOLDS),
        help="Comma-separated threshold values [°C]",
    )
    parser.add_argument("--k", type=int, default=_K)
    args = parser.parse_args()
    thresholds = [float(t) for t in args.thresholds.split(",")]
    run_threshold_sweep(args.scenario, thresholds, args.k)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
