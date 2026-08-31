"""C5 — NN+Projection LP vs 纯 LP MPC 对比（48h 闭环，wuhan-001）。

指标: 单步耗时(ms) / 48h 总成本差 % / 约束违反次数。

用法::

    uv run python -m orchestration.experiments.mpc_mode_compare  # 默认 wuhan-001, 48 步, 双模式
    uv run python -m orchestration.experiments.mpc_mode_compare \
        --city wuhan-001 --steps 48 --mode nn
    uv run python -m orchestration.experiments.mpc_mode_compare --city wuhan-001 \
        --out data/derived/mpc_compare_wuhan-001.json         # 直落每城文件

输出: ``--out``（默认 ``data/derived/mpc_compare.json``，不变）。落盘前 inf
→ null 净化（裸 ``Infinity`` 非严格 JSON，TS 消费者会炸；Python json.loads
兼容，报告口径 null=无真实加速）。双 Y 轴对比图在 F1 统一出图阶段
（make_deliverable_figures.py 扩展）消费本 JSON 产出，或在 mpc_policy.onnx
就绪后补做

指标口径
^^^^^^^^
- **cost_total**：48h OPEX_fuel = Σ_t Σ_src 边际供热成本(CNY/MWh) × 该时该源
  出力(MW, 1h → MWh)。边际成本与 ``_base_model.py`` fuel_cost/eff 路由同式
  （``_is_grid_electric`` 单点引用；煤/气/生物质按目录价、电网电源按电价、
  太阳能/余热免费；效率取 techno_economic 目录，缺省 0.85——fuel_defaults
  三键与 0.85 为稳定常量留复制，测试守卫等价性）。不含泵电耗（~1-2%）与
  CAPEX（48h 运行窗口无容量决策）——两模式同式，成本差 % 不受系统项影响。
  ``res["metrics"]["total_cost_cny"]`` 恒为 0.0（planning.py 占位未实现），
  故从 ``res["timesteps"][t]["executed"]``（首小时 dispatch）汇总。
- **violations**：室温越界 [18,22]°C 的 zone-hour 次数（B1 验收带，b1 同口径；
  res 无带外计数字段时自算，planning.py 的 comfort_violation_count 用季节
  感知带，仅作参考）。
- **step_ms**：res 无逐步耗时字段 → 按墙钟全闭环总耗时 / 步数估算（含
  仿真器推进，两模式同代价，加速比方向不受影响）。该墙钟含一次性投资 LP
  物化（derived results 缺失时 ~40-90s，计入首个模式）。NN 模型缺失/不可
  加载回退 LP 时记 ``step_ms=[0.0]`` → ``speedup_x=inf``（无真实加速可言，
  见 ``nn_fallback``）。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import math
import os
import statistics
import time
from pathlib import Path
from typing import Any

from contracts import Config
from orchestration.backends.thermasim_paths import scenario_path
from orchestration.core.planning import run_mpc_closed_loop_pipeline
from thermanexus.optimization._base_model import _is_grid_electric

_PROJECT_ROOT = Path(__file__).resolve().parents[2]

logger = logging.getLogger(__name__)

# B1 验收带（wuhan 供热窗口舒适带 = scenario.comfort [18,22]，b1 同式）
_BAND_MIN, _BAND_MAX = 18.0, 22.0

# NN 模式要求两个 ONNX（thermanexus/control/mpc.py MPCController.__init__：
# 任一路径缺失/加载失败 → 静默回退 LP）
_NN_MODELS = ("load_forecast.onnx", "mpc_policy.onnx")

# 单步 LP 5s 求解超时（_step_lp solver_timeout_s=5）在 54-zone 场景上是
# 负载相关 flake（实测 ~20s/步，模型构建为主）——闭环整体重试上限。
_MAX_RETRIES = 3


def cost_diff_pct(*, cost_nn: float, cost_lp: float) -> float:
    """NN 相对 LP 的 48h 总成本偏差 %（(NN-LP)/LP×100）。

    分母为 0（LP 成本退化——如全部出力来自免费源，LP 模型自身 fuel_cost
    路由即记 0）时：两模式同为 0 → 0.0；NN 非 0 → ``inf``（无 LP 基准）。
    """
    if cost_lp == 0.0:
        return 0.0 if cost_nn == 0.0 else float("inf")
    return (cost_nn - cost_lp) / cost_lp * 100.0


def summarize_modes(lp: dict[str, Any], nn: dict[str, Any]) -> dict[str, Any]:
    """两模式汇总：speedup_x、cost_diff_pct、violations。

    speedup_x = LP 平均单步耗时 / NN 平均单步耗时；NN 平均耗时为 0（模型
    缺失回退标记，见 ``run_mode``）时记 ``inf``——无真实 NN 加速。
    """
    lp_mean = sum(lp["step_ms"]) / len(lp["step_ms"])
    nn_mean = sum(nn["step_ms"]) / len(nn["step_ms"])
    return {
        "lp": {**lp, "mean_step_ms": lp_mean},
        "nn": {
            **nn,
            "mean_step_ms": nn_mean,
            "speedup_x": lp_mean / nn_mean if nn_mean > 0 else float("inf"),
            "cost_diff_pct": cost_diff_pct(
                cost_nn=nn["cost_total"], cost_lp=lp["cost_total"]
            ),
        },
    }


def summarize_stage_timing(
    trajectory: list[Any],
) -> dict[str, dict[str, float]] | None:
    """Aggregate per-stage NN timing across all closed-loop steps.

    Computes mean / P50 / P95 for each stage (``preprocess_ms``, ``tft_ms``,
    ``resmlp_ms``, ``proj_ms``) from ``MPCStepResult.timing_ms``. Returns
    ``None`` when no step recorded any timing (LP mode, or NN fallback).

    Parameters
    ----------
    trajectory : list[MPCStepResult]
        Closed-loop trajectory returned by ``run_mpc_closed_loop``.

    Returns
    -------
    dict[str, dict[str, float]] or None
        ``{stage: {"mean_ms": float, "p50_ms": float, "p95_ms": float}}``
        keyed by stage name; ``None`` when timing data is absent.
    """
    # Collect per-stage series across all steps that recorded timing.
    stages: dict[str, list[float]] = {}
    for step in trajectory:
        timing = getattr(step, "timing_ms", None)
        if not timing:
            continue
        for key, value in timing.items():
            stages.setdefault(key, []).append(value)

    if not stages:
        return None

    summary: dict[str, dict[str, float]] = {}
    for key, values in stages.items():
        if not values:
            continue
        sorted_vals = sorted(values)
        n = len(sorted_vals)
        # P95 index (nearest-rank): ceil(0.95 * n) - 1, clamped.
        p95_idx = min(math.ceil(0.95 * n) - 1, n - 1)
        p50_idx = min(math.ceil(0.50 * n) - 1, n - 1)
        summary[key] = {
            "mean_ms": round(statistics.mean(sorted_vals), 3),
            "p50_ms": round(sorted_vals[p50_idx], 3),
            "p95_ms": round(sorted_vals[p95_idx], 3),
            "n_samples": n,
        }
    return summary


def _json_safe(obj: Any) -> Any:
    """递归净化：inf → None（裸 Infinity 非严格 JSON，TS 消费者会炸）。

    仅序列化层净化——内存口径不变（summarize_modes 仍返回 inf，报告打印
    依赖），落盘后 null 与 Python json.loads 兼容；报告口径 null=无真实加速
    （nn_fallback=true 同源）。
    """
    if isinstance(obj, float) and math.isinf(obj):
        return None
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json_safe(v) for v in obj]
    return obj


def write_summary(summary: dict[str, Any], out_path: Path) -> None:
    """落盘汇总到 ``out_path``（inf→null 严格 JSON；父目录自建）。"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(_json_safe(summary), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _build_parser() -> argparse.ArgumentParser:
    """CLI 解析器（--out 可测；默认保持 legacy 路径兼容既有落盘契约）。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", default="wuhan-001")
    parser.add_argument("--steps", type=int, default=48)
    parser.add_argument(
        "--mode",
        choices=("both", "lp", "nn"),
        default="both",
        help="跑哪些模式（默认 both；单模式时 JSON 原样落盘）",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=_PROJECT_ROOT / "data" / "derived" / "mpc_compare.json",
        help="输出 JSON 路径（默认 data/derived/mpc_compare.json；数组作业每城"
             "直落传 data/derived/mpc_compare_${city}.json——消除写→cp 两步并发"
             "覆盖竞态）",
    )
    return parser


def _count_violations(timesteps: list[dict[str, Any]]) -> int:
    """室温越界 [18,22]°C 次数（zone-hour 粒度，b1 同口径）。"""
    n = 0
    for ts in timesteps:
        for v in ts["indoor_temp"].values():
            if v < _BAND_MIN or v > _BAND_MAX:
                n += 1
    return n


def _marginal_cost_routing(
    config: Config, source_ids: list[str]
) -> dict[str, float]:
    """每源边际供热成本 CNY/MWh——与 _base_model.py:501-528 的
    fuel_cost/efficiency 初始化循环同式。

    煤/气/生物质源按 scenario.economic.fuel_prices 目录价；电网电热源
    （电锅炉/热泵）按电价（eff = COP）；太阳能/余热免费。效率优先取
    techno_economic 目录 source_params（缺省 0.85，与 _base_model 一致）。
    ``_is_grid_electric`` 已从 _base_model 单点引用；fuel_defaults 三键与
    0.85 为稳定常量留复制，等价性由 test_mpc_mode_compare 守卫。
    """
    fp = config.economic.fuel_prices
    fuel_defaults = {
        "coal_chp": fp.coal_CNY_per_MWh,
        "gas_boiler": fp.natural_gas_CNY_per_MWh,
        "biomass_boiler": fp.biomass_CNY_per_MWh,
    }
    elec_price = config.economic.electricity_price_CNY_per_MWh
    te = config.techno_economic

    out: dict[str, float] = {}
    for i in source_ids:
        fuel = fuel_defaults.get(i)
        if fuel is None and _is_grid_electric(i):
            fuel = elec_price
        if fuel is None:
            out[i] = 0.0  # 太阳能/余热免费
            continue
        eff = 0.85
        if te is not None and te.source_params is not None:
            sp = te.source_params.get(i)
            if sp is not None and sp.efficiency:
                eff = float(sp.efficiency)
        out[i] = fuel / eff
    return out


def _marginal_cost_map(city: str) -> dict[str, float]:
    """每源边际供热成本 CNY/MWh（场景装配 → 转发 _marginal_cost_routing）。"""
    from contracts import ScenarioModel, scenario_to_config
    from contracts.scenario import load_techno_economic

    path = scenario_path(city)
    scenario = ScenarioModel.model_validate(
        json.loads(path.read_text(encoding="utf-8"))
    )
    config = scenario_to_config(
        scenario,
        load_techno_economic(
            _PROJECT_ROOT / "data" / "resources" / "techno_economic.json"
        ),
    )
    return _marginal_cost_routing(config, list(scenario.technologies.sources))


def _dispatch_cost_cny(
    timesteps: list[dict[str, Any]], marginal_cost: dict[str, float]
) -> float:
    """48h OPEX_fuel：Σ_t Σ_src 边际成本 × 该时该源全 zone 出力（MW→MWh/h）。"""
    total = 0.0
    for ts in timesteps:
        for src, zone_mw in ts["executed"].items():
            total += marginal_cost.get(src, 0.0) * sum(zone_mw.values())
    return total


def _nn_models_available() -> bool:
    """NN 两个 ONNX 是否真实可加载（存在 + onnxruntime 可建 InferenceSession）。

    与 planning.py 的 THERMANEXUS_MODEL_DIR 同源。仅查存在性会漏掉损坏模型
    /ORT 不可用——MPCController 对加载失败静默回退 LP 且无日志，脚本在此
    预检并用 logger.warning 注明原因，落盘 ``nn_fallback`` 反映真实可加载性。
    """
    model_dir = Path(os.environ.get("THERMANEXUS_MODEL_DIR", "./models/"))
    if not all((model_dir / m).is_file() for m in _NN_MODELS):
        return False
    try:
        import onnxruntime as ort

        for m in _NN_MODELS:
            ort.InferenceSession(str(model_dir / m))
    except Exception as exc:
        logger.warning(
            "NN ONNX 预检加载失败（%s: %s）——MPCController 将静默回退 LP，"
            "nn_fallback=true 落盘",
            type(exc).__name__,
            exc,
        )
        return False
    return True


async def run_mode(city: str, steps: int, mode: str) -> dict[str, Any]:
    """跑一次闭环（b1 先例），提取 cost_total / violations / step_ms。

    Returns
    -------
    dict
        ``{mode, step_ms, cost_total, violations, n_steps, nn_fallback}``——
        step_ms 为单元素列表（墙钟总耗时/步数，见模块 docstring 口径）。
    """
    # NN 模式：模型缺失/损坏/ORT 不可用时 MPCController 静默回退 LP
    # （res["mode"] 仍报请求值，不可信）——运行前预检真实可加载性。回退时
    # step_ms 记 [0.0] → summarize_modes 的 speedup_x 记 inf（无真实加速），
    # ``nn_fallback`` 标记落盘说明原因。
    nn_fallback = mode == "nn" and not _nn_models_available()

    # 54-zone 场景单步 LP 求解可能撞 5s 超时（负载相关 flake）→ 闭环任一
    # 步非 optimal 抛 RuntimeError。重试整体闭环：求解实例完全确定性（合成
    # 气象纯正弦零随机、Open-Meteo 分支直接 raise、demand 无 np.random）——
    # 每次重试是同一问题实例，仅对轻负载时机的 5s 超时 flake 有效。
    res: dict[str, Any] | None = None
    t0 = time.perf_counter()
    for attempt in range(_MAX_RETRIES):
        try:
            res = await run_mpc_closed_loop_pipeline(city, n_steps=steps, mode=mode)
            break
        except RuntimeError as exc:
            if attempt == _MAX_RETRIES - 1:
                raise
            print(
                f"  [run_mode {mode}] 第 {attempt + 1} 次闭环失败"
                f"（{exc}）——重试（实例确定性不变，仅对负载 flake 有效）"
            )
            t0 = time.perf_counter()
    assert res is not None
    wall_s = time.perf_counter() - t0

    marginal_cost = _marginal_cost_map(city)
    cost_total = _dispatch_cost_cny(res["timesteps"], marginal_cost)
    violations = _count_violations(res["timesteps"])
    # 墙钟估算：含仿真器推进（backend.step），两模式同代价——加速比方向
    # 不受影响；res 无逐步耗时字段（timesteps 仅 t/forecast/executed/
    # indoor_temp/soc）。
    step_ms = (
        [0.0]
        if nn_fallback
        else [round(wall_s * 1000.0 / len(res["timesteps"]), 3)]
    )
    return {
        "mode": mode,
        "step_ms": step_ms,
        "cost_total": round(cost_total, 3),
        "violations": violations,
        "n_steps": len(res["timesteps"]),
        "nn_fallback": nn_fallback,
        "wall_total_s": round(wall_s, 2),
        "profile": res.get("profile"),
    }


def main() -> int:
    parser = _build_parser()
    args = parser.parse_args()

    modes = ("lp", "nn") if args.mode == "both" else (args.mode,)
    results: dict[str, dict[str, Any]] = {}
    for m in modes:
        results[m] = asyncio.run(run_mode(args.city, args.steps, m))

    if "lp" in results and "nn" in results:
        summary = summarize_modes(lp=results["lp"], nn=results["nn"])
        nn, lp = summary["nn"], summary["lp"]
        print(
            f"NN speedup={nn['speedup_x']:.1f}x  "
            f"cost_diff={nn['cost_diff_pct']:.2f}%  "
            f"violations lp/nn={lp['violations']}/{nn['violations']}  "
            f"nn_fallback={nn.get('nn_fallback', False)}"
        )
        # Per-stage NN timing summary (P5 reviewer request).
        _print_stage_timing(nn.get("profile"))
    else:
        summary = results
        print(json.dumps(results, ensure_ascii=False, indent=2)[:1200])

    write_summary(summary, args.out)
    print(f"written: {args.out}")
    return 0


def _print_stage_timing(profile: dict[str, dict[str, float]] | None) -> None:
    """Print per-stage NN timing summary table (mean/P50/P95).

    P5 reviewer request: decompose total NN inference wall time into
    preprocessing, TFT, ResMLP, and projection LP stages. Always-on
    timing lives in ``MPCStepResult.timing_ms``; this aggregates the
    closed-loop trajectory into a compact table.

    Parameters
    ----------
    profile : dict or None
        ``{stage: {"mean_ms", "p50_ms", "p95_ms", "n_samples"}}`` from
        ``run_mpc_closed_loop_pipeline``["profile"]. ``None`` (LP mode or
        NN fallback) prints a single "no data" line.
    """
    print("\n── Per-stage NN inference timing ──")
    if not profile:
        print("  (no timing data — LP mode or NN fallback)")
        return
    # Stage display order: preprocessing → TFT → ResMLP → projection.
    ordered_keys = ["preprocess_ms", "tft_ms", "resmlp_ms", "proj_ms"]
    print(f"  {'stage':<16} {'mean_ms':>9} {'p50_ms':>9} {'p95_ms':>9}  (n)")
    for key in ordered_keys:
        if key not in profile:
            continue
        s = profile[key]
        print(
            f"  {key:<16} {s['mean_ms']:>9.3f} {s['p50_ms']:>9.3f} "
            f"{s['p95_ms']:>9.3f}  ({s['n_samples']})"
        )
    print()


if __name__ == "__main__":
    raise SystemExit(main())
