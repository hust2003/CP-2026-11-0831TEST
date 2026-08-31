"""方案评价编排（L1-L6）——复用 core.planning 流程函数，零 HTTP。

评价指标体系（用户确认的 L1-L6 分层框架）用于评价算法/规划方案并落实到
答辩报告。判据层（指标纯函数）在 ``thermanexus.analysis.evaluation``；
本模块只做组合：pipeline → 投资 LP（K 默认 12）→ 操作 LP → 各层指标
聚合 → 输出 dict（JSON 可序列化）。

默认执行路径（时间预算）
------------------------
1. 投资 LP（``run_full_optimize_pipeline``）→ L1 求解质量 + L2 经济性 +
   L3 环境性（典型日口径）+ L4（SOC 典型日链 / 管径多样性）。
2. 操作 LP（``run_operation_pipeline``，投资 optimal 时）→ L1 运行侧 +
   L3 全季排放 / 可再生占比 + L4 能流守恒 / 输配效率。操作 LP 超时/无解
   时对应条目标记（不重试）。
3. L5（闭环实测）与 L6（多 K 扫描）为**可选 flag**（``with_closed_loop`` /
   ``with_k_sweep``），默认关闭。**仅 L5 启用时受时间预算保护**
   （``closed_loop_timeout_s`` 默认 900s = 15min，超时标记 not_measured）；
   L6 多 K 扫描无时间预算（串行扫描，每档一次投资 LP，默认 3 档）。

判据契约：每指标条目 = ``{"value", "criterion": {"level", "passed",
"reason"}}``——见 ``thermanexus.analysis.evaluation`` 模块 docstring。

依赖约束：仅 import contracts、thermanexus.*、orchestration.core.*
（与 planning.py 同层，核心原则：core 不得 import orchestration.api）。
"""

from __future__ import annotations

import asyncio
import copy
import json
import tempfile
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from orchestration.core.planning import (
    run_financial_analysis_pipeline,
    run_full_optimize_pipeline,
    run_operation_pipeline,
)
from thermanexus.analysis.evaluation import (
    OP_TIME_BUDGET_S,
    dynamic_comfort_metrics,
    economic_metrics,
    engineering_metrics,
    environmental_metrics,
    hydraulic_posterior_metrics,
    k_aggregation_metrics,
    record_note,
    solver_quality,
    summarize,
)
from thermanexus.data.paths import scenario_path

__all__ = ["run_evaluation_pipeline"]

# 可再生源指示前缀（与 planning._RENEWABLE_TECH_PREFIXES 同口径——本模块
# 独立维护，避免跨模块私有依赖）
_RENEWABLE_TECH_PREFIXES = (
    "solar", "air_source_hp", "water_source_hp", "ground_source_hp",
    "industrial_waste_heat", "biomass",
)


def _load_scenario(scenario_id: str) -> tuple[Any, Any, dict[str, Any]]:
    """加载场景（Pydantic + 原始 JSON dict）。

    Returns
    -------
    tuple[Any, Any, dict[str, Any]]
        (scenario, config, scenario_dict)——scenario_dict 为原始 JSON dict
        （K 变体改写用，未知字段无损保留）。
    """
    from contracts import (
        ScenarioModel,
        load_techno_economic,
        scenario_to_config,
    )

    path = scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found")
    scenario_dict = json.loads(path.read_text(encoding="utf-8"))
    scenario = ScenarioModel.model_validate(scenario_dict)
    config = scenario_to_config(scenario, load_techno_economic())
    return scenario, config, scenario_dict


def _detect_renewable_source_ids(config: Any) -> list[str]:
    """从场景配置检测可再生源 id（techno_economic fuel_type 优先 + 前缀回退）。"""
    renewable: list[str] = []
    for src_id in getattr(config.technologies, "sources", {}):
        te = getattr(config, "techno_economic", None)
        sp = (te.source_params or {}).get(src_id) if te else None
        if sp:
            fuel = getattr(sp, "fuel_type", "") or ""
            if fuel in ("biomass", "solar", "geothermal", "wind"):
                renewable.append(src_id)
                continue
        if any(src_id.lower().startswith(p) for p in _RENEWABLE_TECH_PREFIXES):
            renewable.append(src_id)
    return renewable


def _emission_factors(config: Any) -> dict[str, float]:
    """``{source: tCO₂/MWh}`` 排放因子（techno_economic.source_params）。"""
    te = getattr(config, "techno_economic", None)
    source_params = te.source_params if te else {}
    factors: dict[str, float] = {}
    for src_id, sp in source_params.items():
        ef = getattr(sp, "emission_factor_tCO2_per_MWh", 0.0) or 0.0
        if ef:
            factors[src_id] = float(ef)
    return factors


def _write_k_variant(k: int, scenario_dict: dict[str, Any], tmp_dir: Path) -> Path:
    """写 K 变体场景 JSON（写入调用方 tmp_dir）——仅改写 temporal.n_typical_days。

    临时目录由调用方 ``TemporaryDirectory`` 上下文管理（与 planning
    ``_build_solve_fn`` 同款模式）——旧 mkdtemp 版本遗留 /tmp 目录不清理。
    """
    variant = copy.deepcopy(scenario_dict)
    temporal = variant.setdefault("temporal", {})
    temporal["n_typical_days"] = k
    path = tmp_dir / "scenario.json"
    path.write_text(json.dumps(variant), encoding="utf-8")
    return path


def _run_closed_loop_blocking(
    scenario_id: str, n_steps: int, timeout_s: float
) -> dict[str, Any]:
    """闭环实测（阻塞包装）——超时抛 TimeoutError。"""
    from orchestration.core.planning import run_mpc_closed_loop_pipeline

    async def _run() -> dict[str, Any]:
        return await run_mpc_closed_loop_pipeline(scenario_id, n_steps=n_steps, mode="lp")

    # 软预算语义：wait_for 超时只取消协程等待，底层 asyncio.to_thread
    # 线程不中断——LP/仿真继续在后台跑完；保证编排侧不无限等待即可，
    # 进程存活期间线程自然收尾，不阻塞后续评价（S4 闭环 900s 预算设计注）。
    return asyncio.run(asyncio.wait_for(_run(), timeout=timeout_s))


def _measure_closed_loop(
    scenario_id: str, n_steps: int, timeout_s: float
) -> dict[str, Any]:
    """L5 闭环舒适实测——时间预算保护（超时 → not_measured 注明）。"""
    try:
        result = _run_closed_loop_blocking(scenario_id, n_steps, timeout_s)
    except TimeoutError:
        return dynamic_comfort_metrics(
            {}, not_measured_reason=f"未实测：闭环超时（>{timeout_s:g}s 预算）"
        )
    except Exception as exc:  # BLE001：闭环失败不阻断整体评价
        return dynamic_comfort_metrics(
            {}, not_measured_reason=f"未实测：闭环失败（{type(exc).__name__}）"
        )
    timesteps = result.get("timesteps") or []
    zone_temps: dict[str, list[float]] = {}
    for ts in timesteps:
        indoor = ts.get("indoor_temp") or {}
        for zone, temp in indoor.items():
            zone_temps.setdefault(zone, []).append(float(temp))
    return dynamic_comfort_metrics(
        zone_temps,
        not_measured_reason=(
            "未实测：闭环未产出室内温度观测（timesteps 为空）"
            if not zone_temps
            else None
        ),
    )


def run_evaluation_pipeline(
    scenario_id: str,
    *,
    k: int = 12,
    with_closed_loop: bool = False,
    closed_loop_n_steps: int = 168,
    closed_loop_timeout_s: float = 900.0,
    with_k_sweep: bool = False,
    k_sweep_values: Sequence[int] = (3, 6, 9),
) -> dict[str, Any]:
    """方案评价编排——L1-L6 分层指标聚合（默认路径见模块 docstring）。

    Parameters
    ----------
    scenario_id : str
        场景 id（``data/derived/{scenario_id}/scenario.json``）。
    k : int
        投资 LP 典型日数；与场景 ``temporal.n_typical_days`` 不一致时以
        临时场景变体运行（默认 12）。
    with_closed_loop : bool
        L5 闭环实测开关（默认 False——时间预算保护）。
    closed_loop_n_steps : int
        闭环仿真步数（小时；默认 168 = 一周窗口）。
    closed_loop_timeout_s : float
        闭环时间预算 [s]（默认 900 = 15min，超时标记 not_measured）。
    with_k_sweep : bool
        L6 多 K 扫描开关（默认 False）。
    k_sweep_values : Sequence[int]
        扫描 K 档（默认 (3, 6, 9)；S4 校准档位为 (3, 5, 9)——参照 = 最大 K）。

    Returns
    -------
    dict[str, Any]
        ``{"scenario_id", "status", "generated_at", "configuration",
        "layers": {"l1_technical" ... "l6_aggregation"}, "summary"}``——
        JSON 可序列化；判据条目见 ``analysis.evaluation`` 判据契约。

    Raises
    ------
    FileNotFoundError
        场景 JSON 不存在。
    """
    scenario, config, scenario_dict = _load_scenario(scenario_id)
    scenario_k = int(getattr(config.temporal, "n_typical_days", 12) or 12)

    # --- L1/L2/L3/L4 数据源：投资 LP（K 变体时用临时场景） ---------------
    t0 = time.monotonic()
    if k == scenario_k:
        inv = run_full_optimize_pipeline(scenario_id)
    else:
        with tempfile.TemporaryDirectory(prefix=f"eval-{scenario_id}-k{k}-") as tmpdir:
            inv = run_full_optimize_pipeline(
                scenario_id,
                scenario_path=_write_k_variant(k, scenario_dict, Path(tmpdir)),
            )
    inv_wall_s = time.monotonic() - t0
    inv_optimal = inv.get("status") in ("ok", "optimal")

    # --- L1: 求解质量（投资 + 操作） --------------------------------------
    l1: dict[str, Any] = {
        "investment": solver_quality(
            inv.get("status", "error"),
            inv.get("solver_time_s", 0.0),
            is_local_optimum=bool(inv.get("is_local_optimum", False)),
            wall_time_s=inv_wall_s,
        ),
    }
    op: dict[str, Any] | None = None
    if inv_optimal:
        t0 = time.monotonic()
        op = run_operation_pipeline(scenario_id)
        op_wall_s = time.monotonic() - t0
        l1["operation"] = solver_quality(
            op.get("status", "error"),
            op.get("solver_time_s", 0.0),
            wall_time_s=op_wall_s,
            time_budget_s=OP_TIME_BUDGET_S,
        )
    else:
        l1["operation"] = record_note(
            None, "投资 LP 未达 optimal——操作 LP 跳过（两阶段分解前提不满足）"
        )
    op_optimal = op is not None and op.get("status") in ("ok", "optimal")

    # --- L1: Hardy-Cross 水力后验（S1 T6 一次后验） ----------------------
    l1["hardy_cross"] = hydraulic_posterior_metrics(None)

    # --- L2: 经济性（投资 LP 结果直读；改造增量口径见编排增量块） ---------
    l2: dict[str, Any] = {"full_caliber": economic_metrics(inv)}
    # baseline_scenario_id=None → planning 内部自动解析兄弟 legacy 场景
    # （{city}-legacy-001；新建场景 → 全量口径）。planning 流程函数返回
    # dict 不抛业务异常（基线无解/缺财务字段挂 note）——无需 except 兜底。
    fin = run_financial_analysis_pipeline(scenario_id)
    l2["incremental_caliber"] = {
        "baseline_scenario_id": record_note(
            fin.get("baseline_scenario_id"),
            "do-nothing 基线场景 id（None=无兄弟 legacy 场景→仅全量口径）",
        ),
        "caliber": record_note(
            fin.get("caliber"),
            "口径：incremental（改造 − do-nothing）/ full（新建全量）/ error / unavailable",
        ),
        "incremental_npv_cny": record_note(
            (fin.get("financials") or {}).get("npv_cny"),
            "增量净现值 [CNY]（30 年外推；全量口径为负成本口径）",
        ),
        "incremental_irr": record_note(
            (fin.get("financials") or {}).get("irr"), "增量 IRR",
        ),
        "incremental_payback_years": record_note(
            (fin.get("financials") or {}).get("payback_years"),
            "增量静态回收期 [年]",
        ),
        "note": record_note(fin.get("note"), "口径退化/降级信号（若有）"),
    }

    # --- L3: 环境性（典型日 + 全季口径） ----------------------------------
    seasonal_supply: Mapping[str, float] | None = (
        op.get("supply_by_source") if op_optimal and op is not None else None
    )
    l3 = environmental_metrics(
        inv,
        seasonal_supply_mwh=seasonal_supply,
        renewable_source_ids=_detect_renewable_source_ids(config),
        emission_factors=_emission_factors(config),
    )

    # --- L4: 工程合理性（能流 / SOC / 管径多样性） ------------------------
    # 管径在 SpatialConfig.network.pipes（ScenarioModel 无顶层 network）
    spatial = getattr(scenario, "spatial", None)
    network = getattr(spatial, "network", None) if spatial is not None else None
    pipes = list(getattr(network, "pipes", None) or [])
    l4 = engineering_metrics(
        energy_flow=op.get("energy_flow") if op_optimal and op is not None else None,
        storage_soc=inv.get("storage_soc") or None,
        storage_capacities=inv.get("storage_capacities") or None,
        pipe_diameters_mm=[float(p.diameter_mm) for p in pipes],
    )

    # --- L5: 动态运行质量（可选闭环实测） ---------------------------------
    if with_closed_loop:
        l5 = _measure_closed_loop(
            scenario_id, closed_loop_n_steps, closed_loop_timeout_s
        )
    else:
        l5 = dynamic_comfort_metrics(
            {},
            not_measured_reason=(
                "未实测：闭环默认关闭——--with-closed-loop 启用后测量（时间预算保护）"
            ),
        )

    # --- L6: K 聚合误差（可选多 K 扫描） ----------------------------------
    if with_k_sweep:
        objectives: dict[int, float] = {}
        inv_obj = inv.get("objective")
        if inv_optimal and inv_obj is not None:
            objectives[k] = float(inv_obj)
        for kv in k_sweep_values:
            with tempfile.TemporaryDirectory(
                prefix=f"eval-{scenario_id}-k{kv}-"
            ) as tmpdir:
                variant_path = _write_k_variant(kv, scenario_dict, Path(tmpdir))
                res = run_full_optimize_pipeline(
                    scenario_id, scenario_path=variant_path
                )
            res_obj = res.get("objective")
            if res.get("status") in ("ok", "optimal") and res_obj is not None:
                objectives[kv] = float(res_obj)
        l6 = k_aggregation_metrics(objectives)
    else:
        l6 = {
            "k_aggregation": record_note(
                None, "未实测：多 K 扫描默认关闭——--with-k-sweep 启用后测量"
                "（串行多 K 扫描，无时间预算）"
            )
        }

    layers = {
        "l1_technical": l1,
        "l2_economic": l2,
        "l3_environmental": l3,
        "l4_engineering": l4,
        "l5_dynamic": l5,
        "l6_aggregation": l6,
    }
    status = "ok" if inv_optimal else "error"
    if inv_optimal and not op_optimal:
        status = "partial"  # 操作 LP 未达 optimal——L3/L4 运行侧数据缺失
    return {
        "scenario_id": scenario_id,
        "status": status,
        "generated_at": datetime.now(UTC).isoformat(),
        "configuration": {
            "k": k,
            "scenario_k": scenario_k,
            "with_closed_loop": with_closed_loop,
            "closed_loop_n_steps": closed_loop_n_steps,
            "closed_loop_timeout_s": closed_loop_timeout_s,
            "with_k_sweep": with_k_sweep,
            "k_sweep_values": [int(v) for v in k_sweep_values],
        },
        "layers": layers,
        "summary": summarize(layers),
    }
