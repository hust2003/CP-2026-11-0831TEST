"""管造价模型校准实验（4 模型 × 3 场景 + 敏感性扫描）。

实验目标：校准 ``contracts.pipe_physics.pipe_cost_cny_per_m`` 参数（当前
hardcode 600 + 2.0·D），对比行业基准数据，量化管价低估对投资决策的影响。

行业基准数据来源（2024 年城镇供热直埋预制保温管全包造价）：
- 中国城镇供热协会 (CDHA) 行业报告
- 住建部建设工程造价指标
- 各省造价站地方定额

四档校准模型：
- M0（当前）：civil=600, m=2.0（线性，基准）
- M1（线性重拟合）：行业数据最小二乘线性拟合
- M2（幂律）：civil + m·D^n 非线性回归（捕捉大管径规模效应）
- M3（分档线性）：按 DN 分档（≤300/400-600/≥800）分段拟合

用法::

    # 全量运行（4 模型 × 3 场景，串行；推荐 SLURM 数组作业）
    uv run python -m orchestration.experiments.pipe_cost_calibration

    # 单模型调试
    uv run python -m orchestration.experiments.pipe_cost_calibration \\
        --model M0 --scenario virtual-north-001

    # 敏感性扫描（civil ±30%, m ±30%）
    uv run python -m orchestration.experiments.pipe_cost_calibration \\
        --sensitivity --scenario virtual-north-001

    # 仅拟合（不运行 LP，快速查看拟合参数）
    uv run python -m orchestration.experiments.pipe_cost_calibration --fit-only

输出: ``data/derived/experiments/pipe_calibration/``
- ``calibration.json``（全量对比表）
- ``sensitivity.json``（敏感性 tornado 数据）
- ``fit_quality.json``（拟合质量：R²/MAPE/参数）
"""

from __future__ import annotations

import argparse
import copy
import json
import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DERIVED = _PROJECT_ROOT / "data" / "derived"
_EXPERIMENT_DIR = _DERIVED / "experiments" / "pipe_calibration"

# ---------------------------------------------------------------------------
# 行业基准数据（2024 年直埋预制保温管全包造价，CNY/m）
# 来源：CDHA 行业报告 + 各省造价站定额 + 文献调研
# 口径：含管材+保温+安装+土建（不含设计/监理/措施费）
# ---------------------------------------------------------------------------
INDUSTRY_BENCHMARKS: dict[int, tuple[float, float]] = {
    # DN: (低值, 高值) — 按地区/地质/品牌差异
    100: (500.0, 800.0),
    200: (1000.0, 1500.0),
    300: (1300.0, 2200.0),
    400: (1800.0, 3000.0),
    500: (2500.0, 4200.0),
    600: (3200.0, 5500.0),
    800: (4500.0, 7500.0),
    1000: (6000.0, 10000.0),
}

# 4 档校准模型参数
MODELS: dict[str, dict[str, Any]] = {
    "M0_current": {
        "formula": "600 + 2.0*D",
        "params": {"civil": 600.0, "material_coef": 2.0},
        "type": "linear",
    },
    "M1_linear_fit": {
        "formula": "civil + m*D (OLS)",
        "params": None,  # 运行时拟合
        "type": "linear",
    },
    "M2_power_law": {
        "formula": "civil + m*D^n (非线性)",
        "params": None,  # 运行时拟合
        "type": "power",
    },
    "M3_piecewise": {
        "formula": "分档线性 (≤300/400-600/≥800)",
        "params": None,  # 运行时拟合
        "type": "piecewise",
        "breakpoints": [300, 600, 800],
    },
}


def _cost_function(
    model: dict[str, Any], dn_mm: float
) -> float:
    """按模型参数计算管价 [CNY/m]（连续函数，任意 DN>0）。"""
    mtype = model["type"]
    params = model["params"]
    if mtype == "linear":
        return params["civil"] + params["material_coef"] * dn_mm
    if mtype == "power":
        return params["civil"] + params["material_coef"] * dn_mm ** params["exponent"]
    if mtype == "piecewise":
        # 分档线性：按 DN 所在区间插值
        bp = model["breakpoints"]
        seg_params = params["segments"]
        seg_idx = 0
        for i, threshold in enumerate(bp):
            if dn_mm <= threshold:
                seg_idx = i
                break
        else:
            seg_idx = len(bp)
        seg = seg_params[min(seg_idx, len(seg_params) - 1)]
        return seg["civil"] + seg["material_coef"] * dn_mm
    raise ValueError(f"unknown model type: {mtype}")


def fit_models() -> dict[str, dict[str, Any]]:
    """拟合 M1-M3 到行业基准数据，返回带参数的 MODELS 副本。"""
    dns = np.array(sorted(INDUSTRY_BENCHMARKS.keys()), dtype=float)
    # 用区间中点作为拟合目标
    costs = np.array(
        [
            (INDUSTRY_BENCHMARKS[int(dn)][0] + INDUSTRY_BENCHMARKS[int(dn)][1]) / 2
            for dn in dns
        ]
    )

    fitted = copy.deepcopy(MODELS)

    # M1：线性 OLS（cost = a + b*D），约束 a ≥ 0（物理意义）
    from scipy.optimize import lsq_linear

    a_mat = np.vstack([np.ones_like(dns), dns]).T
    # 边界：civil ≥ 0, material_coef > 0
    res = lsq_linear(a_mat, costs, bounds=([0, 0], [np.inf, np.inf]))
    fitted["M1_linear_fit"]["params"] = {
        "civil": round(float(res.x[0]), 4),
        "material_coef": round(float(res.x[1]), 4),
    }

    # M2：幂律（cost = a + b*D^n），约束 a ≥ 0, n ∈ [0.3, 1.2]
    from scipy.optimize import curve_fit as scipy_curve_fit

    def _power_fn(diameter, a, b, n):
        return a + b * diameter ** n

    try:
        popt, _ = scipy_curve_fit(
            _power_fn, dns, costs,
            p0=[100.0, 3.0, 0.8],
            bounds=([0, 0, 0.3], [2000, 50, 1.2]),
            maxfev=20000,
        )
        fitted["M2_power_law"]["params"] = {
            "civil": round(float(popt[0]), 4),
            "material_coef": round(float(popt[1]), 4),
            "exponent": round(float(popt[2]), 4),
        }
    except Exception as e:
        # 拟合失败回退到 M1 参数
        logger.warning(f"M2 power law fit failed ({e}), fallback to M1 params")
        fitted["M2_power_law"]["params"] = {
            "civil": fitted["M1_linear_fit"]["params"]["civil"],
            "material_coef": fitted["M1_linear_fit"]["params"]["material_coef"],
            "exponent": 1.0,
        }

    # M3：分档线性（按 breakpoints 分段 OLS）
    bp = fitted["M3_piecewise"]["breakpoints"]
    boundaries = [0] + bp + [float("inf")]
    segments = []
    # 用 M1 结果作为单点区间的回退
    fallback = {
        "civil": float(res.x[0]),
        "material_coef": float(res.x[1]),
    }
    for i in range(len(boundaries) - 1):
        lo_idx = boundaries[i]
        hi_idx = boundaries[i + 1]
        mask = (dns > lo_idx) & (dns <= hi_idx)
        if mask.sum() < 2:
            # 单点区间：用相邻段斜率
            if segments:
                segments.append(segments[-1].copy())
            else:
                segments.append(fallback.copy())
            continue
        seg_dns = dns[mask]
        seg_costs = costs[mask]
        a_seg = np.vstack([np.ones_like(seg_dns), seg_dns]).T
        from scipy.optimize import lsq_linear as _lsq_lin
        seg_res = _lsq_lin(a_seg, seg_costs, bounds=([0, 0], [np.inf, np.inf]))
        segments.append({
            "civil": round(float(seg_res.x[0]), 4),
            "material_coef": round(float(seg_res.x[1]), 4),
        })
    fitted["M3_piecewise"]["params"] = {"segments": segments}

    return fitted


def fit_quality(fitted: dict[str, dict[str, Any]]) -> dict[str, dict[str, float]]:
    """计算各模型拟合质量（R² / MAPE / 参数）。"""
    dns = np.array(sorted(INDUSTRY_BENCHMARKS.keys()), dtype=float)
    costs = np.array(
        [
            (INDUSTRY_BENCHMARKS[int(dn)][0] + INDUSTRY_BENCHMARKS[int(dn)][1]) / 2
            for dn in dns
        ]
    )
    quality = {}
    for name, model in fitted.items():
        if model["params"] is None:
            continue
        pred = np.array([_cost_function(model, dn) for dn in dns])
        ss_res = np.sum((costs - pred) ** 2)
        ss_tot = np.sum((costs - costs.mean()) ** 2)
        r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0
        mape = np.mean(np.abs((costs - pred) / costs)) * 100
        quality[name] = {
            "r2": round(float(r2), 4),
            "mape_pct": round(float(mape), 2),
            "formula": model["formula"],
            "params": {k: round(v, 4) if isinstance(v, float) else v
                      for k, v in model["params"].items()},
        }
    return quality


# ---------------------------------------------------------------------------
# 运行管线（mock.patch 注入管价模型）
# ---------------------------------------------------------------------------

def _patched_cost_factory(model: dict[str, Any]) -> Callable[[float], float]:
    """生成用于 mock.patch 的管价函数。"""
    def _fn(diameter_mm: float) -> float:
        if not (diameter_mm > 0.0):
            raise ValueError(f"diameter_mm must be > 0, got {diameter_mm:g}")
        return _cost_function(model, diameter_mm)
    return _fn


def run_single_model(
    model_name: str,
    model: dict[str, Any],
    scenario_id: str,
    inv_timeout_s: int = 3600,
    op_timeout_s: int = 14000,
) -> dict[str, Any]:
    """单模型单场景求解（mock.patch 注入管价函数）。"""
    from unittest.mock import patch

    from thermanexus.competition import run_scenario

    t0 = time.perf_counter()
    patched_fn = _patched_cost_factory(model)

    # patch 所有 pipe_cost_cny_per_m 导入位置（from-import 绑定到各模块命名空间）
    with (
        patch("contracts.pipe_physics.pipe_cost_cny_per_m", new=patched_fn),
        patch("thermanexus.optimization.constraints._pipe_cost.pipe_cost_cny_per_m",
              new=patched_fn),
    ):
        result = run_scenario(scenario_id, write_artifacts=False)

    result["model"] = model_name
    result["model_formula"] = model["formula"]
    result["wall_time_s"] = round(time.perf_counter() - t0, 2)
    return result


def run_calibration(
    models: dict[str, dict[str, Any]] | None = None,
    scenario_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """全量校准运行（多模型 × 多场景）。"""
    if models is None:
        models = fit_models()
    if scenario_ids is None:
        scenario_ids = [
            "virtual-north-001",
            "virtual-smallcity-001",
            "virtual-south-001",
        ]
    results = []
    for mname, model in models.items():
        for sid in scenario_ids:
            logger.info(f"[{mname}] {sid} ...")
            try:
                r = run_single_model(mname, model, sid)
                results.append(r)
                logger.info(
                    f"  status={r.get('status')} "
                    f"lcoh={r.get('lcoh_cny_per_mwh')} "
                    f"pipe_capex={r.get('pipe_capy_cny', 0):.2f} "
                    f"wall={r.get('wall_time_s')}s"
                )
            except Exception as e:
                logger.error(f"  FAILED: {e}")
                results.append({
                    "model": mname,
                    "scenario_id": sid,
                    "status": "error",
                    "error": str(e),
                })
    return results


# ---------------------------------------------------------------------------
# 敏感性扫描
# ---------------------------------------------------------------------------

def run_sensitivity(
    scenario_id: str,
    base_model: dict[str, Any] | None = None,
    perturbations: list[float] | None = None,
) -> dict[str, Any]:
    """单场景敏感性扫描（civil ±30%, m ±30%）。"""
    if base_model is None:
        base_model = MODELS["M0_current"]
    if perturbations is None:
        perturbations = [-0.3, -0.15, 0.15, 0.3]

    base_result = run_single_model("M0_baseline", base_model, scenario_id)
    base_lcoh = base_result.get("lcoh_cny_per_mwh") or 0.0

    tornado = []
    labels = [
        ("civil_coef", "土建系数"),
        ("material_coef", "材料系数"),
    ]
    for param_key, label in labels:
        for pct in perturbations:
            model = copy.deepcopy(base_model)
            if model["params"] is None:
                continue
            old_val = model["params"].get(param_key, 0.0)
            model["params"][param_key] = old_val * (1 + pct)
            tag = f"{label}_{pct:+.0%}"
            try:
                r = run_single_model(tag, model, scenario_id)
                lcoh = r.get("lcoh_cny_per_mwh") or 0.0
                impact = (lcoh - base_lcoh) / base_lcoh * 100 if base_lcoh else 0.0
                tornado.append({
                    "parameter": label,
                    "perturbation_pct": round(pct * 100, 1),
                    "lcoh_cny_per_mwh": lcoh,
                    "impact_pct": round(impact, 3),
                })
            except Exception as e:
                tornado.append({
                    "parameter": label,
                    "perturbation_pct": round(pct * 100, 1),
                    "error": str(e),
                })

    return {
        "scenario_id": scenario_id,
        "base_lcoh_cny_per_mwh": base_lcoh,
        "tornado": tornado,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="管造价模型校准实验")
    parser.add_argument(
        "--model", default=None,
        choices=list(MODELS.keys()),
        help="单模型运行（默认全部）",
    )
    parser.add_argument(
        "--scenario", default=None,
        help="单场景运行（默认全部三档）",
    )
    parser.add_argument(
        "--sensitivity", action="store_true",
        help="敏感性扫描模式",
    )
    parser.add_argument(
        "--fit-only", action="store_true",
        help="仅拟合不运行 LP",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    fitted = fit_models()

    if args.fit_only:
        quality = fit_quality(fitted)
        _EXPERIMENT_DIR.mkdir(parents=True, exist_ok=True)
        out_path = _EXPERIMENT_DIR / "fit_quality.json"
        out_path.write_text(
            json.dumps(quality, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(json.dumps(quality, ensure_ascii=False, indent=2))
        return

    if args.sensitivity:
        sid = args.scenario or "virtual-north-001"
        result = run_sensitivity(sid, fitted.get(args.model))
        _EXPERIMENT_DIR.mkdir(parents=True, exist_ok=True)
        out_path = _EXPERIMENT_DIR / f"sensitivity_{sid}.json"
        out_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    # 全量校准
    models = (
        {args.model: fitted[args.model]} if args.model else fitted
    )
    scenarios = (
        [args.scenario] if args.scenario else
        ["virtual-north-001", "virtual-smallcity-001", "virtual-south-001"]
    )
    results = run_calibration(models, scenarios)

    _EXPERIMENT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = _EXPERIMENT_DIR / "calibration.json"
    out_path.write_text(
        json.dumps(results, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 同时输出拟合质量
    quality = fit_quality(fitted)
    (_EXPERIMENT_DIR / "fit_quality.json").write_text(
        json.dumps(quality, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"\n=== 校准结果（{len(results)} 条）===")
    for r in results:
        print(
            f"  [{r.get('model'):12s}] {r.get('scenario_id'):24s} "
            f"status={r.get('status','?'):8s} "
            f"lcoh={r.get('lcoh_cny_per_mwh')!s:>8} "
            f"pipe_capex={r.get('pipe_capex_cny', 0):>12.0f}"
        )
    print("\n=== 拟合质量 ===")
    for name, q in quality.items():
        print(f"  {name}: R²={q['r2']:.4f}, MAPE={q['mape_pct']:.2f}%, "
              f"formula={q['formula']}")


if __name__ == "__main__":
    main()
