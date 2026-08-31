"""C6 — 经济参数/需求单变量敏感性 sweep（Tornado 数据）。

单变量扰动（每参数独立，互不叠加）：煤价 ±30% / 气价 ±30% / 碳价
0-500 元/tCO2 / 需求 ±10%、±20% / 折现率 3-10%。每个扰动点：深拷贝
scenario.json → 修改对应参数 → 投资 LP → LCOH（年化总成本 / 年供热量）。
输出 Tornado 数据：每参数相对基线 LCOH 的最大偏差 %，按影响降序。

需求敏感性极低（virtual-medium-001 实测 ~0.47%）属物理合理而非 bug：
LCOH = 年化总成本 / 年供热量，需求缩放同时等比放大年供热量与可变 OPEX
（燃料等可变成本随供热量线性），仅 CAPEX 与固定成本不随需求缩放——需求
对 LCOH 的影响只经由固定成本摊薄/投资规模，故幅度极小。输出 JSON 的
``notes`` 字段含同口径注记，防读者误读为 bug。

用法::

    uv run python -m orchestration.experiments.sensitivity_sweep --scenario virtual-medium-001
    # 单参数调试
    uv run python -m orchestration.experiments.sensitivity_sweep \
        --scenario virtual-medium-001 --params carbon_price
    # 大城略需求（耗时）
    uv run python -m orchestration.experiments.sensitivity_sweep \
        --scenario xian-54-001 --skip-demand
    # 单点模式（SLURM 数组作业内部调用）：索引 0 = 基线，1-20 = 扰动点
    uv run python -m orchestration.experiments.sensitivity_sweep \
        --scenario xian-54-001 --single-point-index 3
    # 汇总各单点输出 → 完整 Tornado JSON（数组作业全部完成后运行）
    uv run python -m orchestration.experiments.sensitivity_sweep \
        --scenario xian-54-001 --merge-points

输出: ``data/derived/sensitivity_tornado_{scenario}.json``（按场景后缀，
参照 clustering_compare 惯例）。全量网格 = 基线 + 20 扰动点 ≈ 21 次投资
LP（virtual-medium 单次 ~99s，实测）；xian-54-001（单次 ≥4174s）必须走
SLURM 数组作业：``sbatch scripts/sbatch_sensitivity_xian.sbatch``（21 job
并行，每 job 一个扰动点，输出按索引落盘
``sensitivity_tornado_{scenario}_ptNN.json``，数组完成后 --merge-points
汇总）——串行 21× ≈ 24.5h 不实用。

参数在场景 JSON 中的字段路径（2026-08-13 virtual-medium-001 实测）:
    - 煤价:  ``economic.fuel_prices.coal_CNY_per_MWh``（倍数扰动）
    - 气价:  ``economic.fuel_prices.natural_gas_CNY_per_MWh``（倍数扰动）
    - 碳价:  ``economic.carbon_price_CNY_per_tCO2``（绝对值覆盖）
    - 需求:  ``spatial.zones[].building_archetypes[].total_floor_area_m2``
      整体缩放——需求生成对楼面面积严格线性（data/demand.py 的 scale =
      total_floor_area_m2 / params.floor_area_m2），等价于需求系数缩放，
      且经完整管线（全季峰值约束 / 典型日聚类）一致传导
    - 折现率: ``economic.discount_rate``（绝对值覆盖）

LCOH 口径: 投资 LP objective（年化总成本 CNY/yr）/ 年供热量
（Σ_t scale[t] × Σ_z demand[t,z]，scale = 簇权重 × 供热季天数——与
objective 的 OPEX 年化系数同源，objectives._operating_scale）。C7 需求
按设定点硬约束满足 → 供热量 = 需求。单位 CNY/MWh。
"""

from __future__ import annotations

import argparse
import copy
import json
import logging
import tempfile
from pathlib import Path
from typing import Any

import pyomo.environ as pyo

# 项目包（thermanexus/contracts）在函数内按需 import——脚本可从任意 cwd 运行。
_PROJECT_ROOT = Path(__file__).resolve().parents[2]

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

_DERIVED = _PROJECT_ROOT / "data" / "derived"


def perturbation_grid() -> dict[str, list[float]]:
    """单变量扰动网格（每参数独立，互不叠加）。

    倍数型（煤/气价、需求）以基值为 1.0；绝对型（碳价、折现率）直接列出
    扰动档位。碳价基值（virtual-medium-001 = 80）不在档位内——Tornado
    的影响度量以基线 LCOH 为参照（max|v − base|/base），无需档位含基值。
    """
    return {
        "coal_price": [0.7, 1.0, 1.3],                    # 相对倍数（±30%）
        "gas_price": [0.7, 1.0, 1.3],                     # 相对倍数（±30%）
        "carbon_price": [0.0, 60.0, 100.0, 300.0, 500.0],  # 元/tCO2
        "demand": [0.8, 0.9, 1.0, 1.1, 1.2],              # 相对倍数（±10%/±20%）
        "discount_rate": [0.03, 0.05, 0.08, 0.10],        # 年折现率（3-10%）
    }


def output_notes() -> list[str]:
    """输出 JSON 的 ``notes`` 字段——物理口径注记，防读者误读。

    需求敏感性 ~0.47% 物理合理（需求缩放同时等比放大供热量与可变 OPEX，
    仅 CAPEX/固定成本打破比例性）；碳价最敏感（20.10%）为预期确认。
    """
    return [
        "需求敏感性仅 ~0.47% 物理合理：LCOH = 年化总成本 / 年供热量，需求"
        "缩放同时等比放大年供热量与可变 OPEX（燃料等可变成本随供热量线性），"
        "仅 CAPEX 与固定成本不随需求缩放——需求对 LCOH 的影响只经由固定成本"
        "摊薄/投资规模，幅度极小属预期而非 bug。",
        "碳价预期为最敏感参数（virtual-medium-001 实测 20.10%）：若本输出"
        "榜首非 carbon_price，先核对扰动网格档位与基线 LCOH 口径。",
    ]


def flattened_points(grid: dict[str, list[float]]) -> list[tuple[str, float]]:
    """展平扰动网格 → 有序 ``(param, value)`` 点列表。

    顺序 = grid 键序 × 各参数档位序。SLURM 数组索引 1-20 与之对应
    （``--single-point-index N`` 取 ``points[N-1]``；0 为基线）。
    """
    return [(param, value) for param, values in grid.items() for value in values]


def _apply_perturbation(
    data: dict[str, Any], param: str, value: float
) -> dict[str, Any]:
    """深拷贝场景 dict 并施加单变量扰动（``param == "base"`` 时不改动）。

    字段路径见模块 docstring（2026-08-13 virtual-medium-001 实测）。
    """
    data = copy.deepcopy(data)
    if param == "base":
        return data
    economic = data["economic"]
    if param == "coal_price":
        economic["fuel_prices"]["coal_CNY_per_MWh"] *= value
    elif param == "gas_price":
        economic["fuel_prices"]["natural_gas_CNY_per_MWh"] *= value
    elif param == "carbon_price":
        economic["carbon_price_CNY_per_tCO2"] = value
    elif param == "discount_rate":
        economic["discount_rate"] = value
    elif param == "demand":
        # 需求对楼面面积严格线性（data/demand.py scale 因子）——整体缩放
        # 等价于"需求系数 ±x%"，且经完整管线一致传导。
        for zone in data["spatial"]["zones"]:
            for archetype in zone["building_archetypes"]:
                archetype["total_floor_area_m2"] *= value
    else:
        raise ValueError(f"unknown perturbation param {param!r}")
    return data


def tornado_rows(
    base_lcoh: float,
    results: dict[str, list[float | None]],
    grid: dict[str, list[float]],
) -> list[dict[str, Any]]:
    """Tornado 行：每参数影响幅度 = max|v − base|/base，按影响降序。

    ``results`` 为 ``{param: [LCOH, ...]}``，索引与 ``grid[param]`` 档位
    一一对应；求解失败点为 None——不参与 min/max/偏差（整参数全失败时
    跳过该行）。行含 ``param / low / high / base / impact / low_value /
    high_value`` 七键：impact 为相对基线的最大偏差百分比（Tornado 条宽
    口径：条形居中于基线，半宽 = 影响）；low_value/high_value 为 low/high
    LCOH 处对应的扰动值（出图消费者免重新 import 网格配对）。

    Raises
    ------
    ValueError
        ``grid`` 缺该参数或档位数与 ``results`` 长度不一致（配对前提）。
    """
    if base_lcoh <= 0.0:
        raise ValueError(f"base_lcoh must be > 0, got {base_lcoh}")
    rows: list[dict[str, Any]] = []
    for param, values in results.items():
        valid = [(i, v) for i, v in enumerate(values) if v is not None]
        if not valid:
            continue
        grid_values = grid.get(param)
        if grid_values is None or len(grid_values) != len(values):
            raise ValueError(
                f"grid[{param!r}] must align 1:1 with results "
                f"(got {len(grid_values) if grid_values is not None else 'missing'} "
                f"vs {len(values)} values)"
            )
        low_idx, low = min(valid, key=lambda t: t[1])
        high_idx, high = max(valid, key=lambda t: t[1])
        impact = max(abs(low - base_lcoh), abs(high - base_lcoh)) / base_lcoh * 100.0
        rows.append(
            {
                "param": param,
                "low": low,
                "high": high,
                "base": base_lcoh,
                "impact": impact,
                "low_value": grid_values[low_idx],
                "high_value": grid_values[high_idx],
            }
        )
    return sorted(rows, key=lambda r: r["impact"], reverse=True)


def run_one(scenario_id: str, param: str, value: float) -> float:
    """单扰动求解：深拷贝场景 → 修改参数 → 投资 LP → LCOH [CNY/MWh]。

    Parameters
    ----------
    scenario_id : str
        场景 id（``data/derived/{scenario_id}/scenario.json``）。
    param : str
        扰动参数名（``perturbation_grid`` 键或 ``"base"``）。
    value : float
        扰动值（倍数或绝对值，见模块 docstring）。

    Returns
    -------
    float
        LCOH = 年化总成本 / 年供热量 [CNY/MWh]。

    Raises
    ------
    FileNotFoundError
        场景 JSON 不存在。
    RuntimeError
        投资 LP 非 optimal / objective 缺失 / 年供热量 <= 0。
    """
    from thermanexus.data.paths import scenario_path
    from thermanexus.data.pipeline import run_scenario_pipeline
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.objectives import _operating_scale
    from thermanexus.optimization.solver import solve

    src = scenario_path(scenario_id)
    if not src.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found at {src}")
    data = _apply_perturbation(
        json.loads(src.read_text(encoding="utf-8")), param, value
    )

    # 修改后的场景经临时文件走规范管线（run_scenario_pipeline 7 步装配）——
    # 磁盘上的原场景不被改动，各扰动点在内存中隔离。
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) / "scenario.json"
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        pipeline = run_scenario_pipeline(scenario_id, scenario_path=tmp)

    config = pipeline.config
    model_input = pipeline.model_input
    inv_model = build_investment_model(config, model_input)
    timeout_s = int(getattr(config.optimization, "solver_timeout_s", 600))
    result = solve(inv_model, solver_timeout_s=timeout_s)
    if result.status != "optimal":
        raise RuntimeError(
            f"{scenario_id} {param}={value}: investment LP {result.status}"
        )
    if result.objective is None:
        raise RuntimeError(f"{scenario_id} {param}={value}: objective missing")

    # LCOH = 年化总成本 [CNY/yr] / 年供热量 [MWh/yr]。年供热量 =
    # Σ_t scale[t] × Σ_z demand[t,z]（MW×h）——scale 与 objective 的 OPEX
    # 年化系数同源（_operating_scale：簇权重 × 供热季天数）；C7 需求按
    # 设定点硬约束满足 → 供热量 = 需求（口径注记见模块 docstring）。
    scale = _operating_scale(inv_model, config)
    annual_heat_mwh = 0.0
    for ti, t in enumerate(inv_model.T):
        s = scale[ti] if scale is not None else 1.0
        annual_heat_mwh += s * sum(
            float(pyo.value(inv_model.demand[t, z])) for z in inv_model.Z
        )
    if annual_heat_mwh <= 0.0:
        raise RuntimeError(f"{scenario_id} {param}={value}: annual heat <= 0")
    return float(result.objective) / annual_heat_mwh


def _point_path(scenario_id: str, index: int) -> Path:
    """单点输出路径：``sensitivity_tornado_{scenario}_pt{index:02d}.json``。"""
    return _DERIVED / f"sensitivity_tornado_{scenario_id}_pt{index:02d}.json"


def _write_full_output(
    scenario_id: str,
    base_lcoh: float,
    results: dict[str, list[float | None]],
    errors: dict[str, str],
    grid: dict[str, list[float]],
) -> Path:
    """构建并落盘完整 Tornado JSON（全量/汇总两模式共用），返回路径。"""
    rows = tornado_rows(base_lcoh=base_lcoh, results=results, grid=grid)
    out = {
        "scenario": scenario_id,
        "base_lcoh": base_lcoh,
        "rows": rows,
        "results": results,
        "errors": errors,
        "notes": output_notes(),
    }
    _DERIVED.mkdir(parents=True, exist_ok=True)
    path = _DERIVED / f"sensitivity_tornado_{scenario_id}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    if rows:
        print(
            f"base LCOH={base_lcoh:.2f}  top impact: {rows[0]['param']} "
            f"({rows[0]['impact']:.2f}%)"
        )
    else:
        print("no valid rows (all params failed?)")
    return path


def _run_single_point(scenario_id: str, index: int, grid: dict[str, list[float]]) -> int:
    """单点模式：只求解一个扰动点并落盘 ``*_pt{index:02d}.json``。

    SLURM 数组作业每 job 调一次本函数（``--array=0-20``：0 = 基线，1-20 =
    展平扰动网格的 20 个点），输出按索引落盘避免 job 间互相覆盖；数组全部
    完成后由 ``--merge-points`` 汇总为完整 Tornado JSON。
    """
    points = flattened_points(grid)
    if index == 0:
        param, value = "base", 1.0
    elif 1 <= index <= len(points):
        param, value = points[index - 1]
    else:
        logger.error(
            "point index %d out of range [0, %d] (grid has %d perturbation points)",
            index, len(points), len(points),
        )
        return 1

    out: dict[str, Any] = {
        "scenario": scenario_id,
        "point_index": index,
        "param": param,
        "value": value,
        "base_lcoh": None,
        "lcoh": None,
        "error": None,
        "notes": output_notes(),
    }
    logger.info("=== %s point %d: %s = %s ===", scenario_id, index, param, value)
    try:
        lcoh = run_one(scenario_id, param, value)
        out["lcoh"] = lcoh
        if index == 0:
            out["base_lcoh"] = lcoh
    except Exception as exc:
        logger.error("point %d FAILED: %s", index, exc)
        out["error"] = str(exc)
    _DERIVED.mkdir(parents=True, exist_ok=True)
    path = _point_path(scenario_id, index)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("wrote %s", path)
    return 0


def _merge_points(scenario_id: str, grid: dict[str, list[float]]) -> int:
    """汇总 ``*_ptNN.json`` 单点输出 → 完整 Tornado JSON（同全量 schema）。

    SLURM 数组作业全部完成后调用。缺失/失败的点按求解失败处理（results 中
    None + errors 记录），其余点照常汇总。
    """
    base_path = _point_path(scenario_id, 0)
    if not base_path.exists():
        logger.error(
            "baseline point file missing: %s（先跑 --single-point-index 0）",
            base_path,
        )
        return 1
    base_out = json.loads(base_path.read_text(encoding="utf-8"))
    base_lcoh = base_out.get("base_lcoh")
    if base_lcoh is None:
        logger.error("baseline file %s has no base_lcoh（基线求解失败？）", base_path)
        return 1

    points = flattened_points(grid)
    results: dict[str, list[float | None]] = {p: [] for p in grid}
    errors: dict[str, str] = {}
    for i, (param, value) in enumerate(points, start=1):
        path = _point_path(scenario_id, i)
        if not path.exists():
            logger.error("point file missing: %s", path)
            results[param].append(None)
            errors[f"{param}={value}"] = f"missing point file {path.name}"
            continue
        rec = json.loads(path.read_text(encoding="utf-8"))
        if rec.get("param") != param or rec.get("value") != value:
            logger.warning(
                "point %d mismatch: file has %s=%s, expected %s=%s",
                i, rec.get("param"), rec.get("value"), param, value,
            )
        if rec.get("error") is not None:
            results[param].append(None)
            errors[f"{param}={value}"] = rec["error"]
        else:
            results[param].append(rec.get("lcoh"))

    path = _write_full_output(
        scenario_id, float(base_lcoh), results, errors, grid
    )
    logger.info("merged %d points -> %s", len(points), path)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", default="virtual-medium-001")
    parser.add_argument(
        "--params", nargs="+", default=None,
        help="参数子集（调试/冒烟，如 carbon_price coal_price；缺省全 5 参数）",
    )
    parser.add_argument(
        "--skip-demand", action="store_true",
        help="跳过 demand 参数（xian-54-001 大城耗时）",
    )
    parser.add_argument(
        "--single-point-index", type=int, default=None,
        help="单点模式：只跑一个扰动点（0 = 基线，1-N = 展平网格第 N 个扰动点，"
             "N = Σ 各参数档位数）。输出按索引落盘 *_ptNN.json，供 SLURM 数组作业"
             "并行（scripts/sbatch_sensitivity_xian.sbatch）",
    )
    parser.add_argument(
        "--merge-points", action="store_true",
        help="汇总 *_ptNN.json 单点输出 → 完整 Tornado JSON（数组作业完成后运行）",
    )
    args = parser.parse_args()

    grid = perturbation_grid()
    if args.params is not None:
        unknown = [p for p in args.params if p not in grid]
        if unknown:
            parser.error(
                f"unknown --params: {', '.join(unknown)}"
                f" (known: {', '.join(grid)})"
            )
        grid = {p: grid[p] for p in args.params}
    if args.skip_demand:
        grid.pop("demand", None)

    if args.single_point_index is not None:
        return _run_single_point(args.scenario, args.single_point_index, grid)
    if args.merge_points:
        return _merge_points(args.scenario, grid)

    logger.info("=== %s: baseline ===", args.scenario)
    base = run_one(args.scenario, "base", 1.0)
    logger.info("base LCOH = %.2f CNY/MWh", base)

    results: dict[str, list[float | None]] = {}
    errors: dict[str, str] = {}
    for param, values in grid.items():
        lcohs: list[float | None] = []
        for v in values:
            logger.info("  %s = %s ...", param, v)
            try:
                lcoh = run_one(args.scenario, param, v)
                lcohs.append(lcoh)
                logger.info("    -> LCOH = %.2f CNY/MWh", lcoh)
            except Exception as exc:
                logger.error("    FAILED %s=%s: %s", param, v, exc)
                lcohs.append(None)
                errors[f"{param}={v}"] = str(exc)
        results[param] = lcohs

    _write_full_output(args.scenario, base, results, errors, grid)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
