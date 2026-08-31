"""POST /validate — LP vs simulation comparison.

Runs the investment LP to obtain capacities, then the operation LP over the
full heating season to obtain the LP hourly-dispatch baseline.  For each
timestep in the comparison window we drive the **real ThermaSim closed loop**
(in-process engine → 2R1C buildings + non-linear hydraulics): the LP
dispatch is sent as ``ControlCommand.source_setpoints``, and the returned
``Observation.zone_indoor_temps`` (ensemble-mean indoor temperature per zone)
yields the comfort summary — a genuine LP-assumptions vs physics check.

When the engine errors the endpoint falls back to the synthetic placeholder
(LP dispatch + noise + heuristic indoor drift) so the route stays available;
``FileNotFoundError`` propagates (→ 404).

The heavy lifting lives in ``_run_validation_pipeline()`` so tests can mock
it cheaply — the operation LP alone takes ~40-90s for a small scenario.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict
from typing import Any, cast

import numpy as np
import pyomo.environ as pyo
from fastapi import APIRouter, HTTPException

from orchestration.api.routes._paths import scenario_path
from orchestration.api.schemas import (
    ComfortSummary,
    HourlyComparison,
    OversupplyCheck,
    StressTestResult,
    ValidateRequest,
    ValidationResult,
    ZoneComfort,
)

# 共享装配函数（orchestration 层，spec §3）。原 validate.py 本地
# `_load_techno_economic` 为死代码（从未调用），故只迁移实际使用项。
from orchestration.core.assemble import shifted_weather_profile

# I-1（2026-08-08）：op LP infeasible 报错诊断复用 core 的 slack→hint 映射
# （T12 帮手，planning.py 与 optimize 路由同源）——禁止静默回退。
from orchestration.core.diagnostics import diagnose_infeasible
from orchestration.core.planning import _infer_conflict_hints
from thermanexus.analysis.oversupply import zone_summary

logger = logging.getLogger(__name__)

router = APIRouter(tags=["validate"])

# 过供热/欠供热校验带（S5 spec v2 默认值）——**后验校验带** [18, 24]°C，
# 与 LP 舒适约束 C7（ComfortConfig 默认 [18, 22]°C）是两套语义，不混用。
_OVERSUPPLY_T_UPPER = 24.0
_OVERSUPPLY_T_LOWER = 18.0
# 超限占比阈值（v2 默认 10%）——仅报告定位信息，不自动改调度（设计决策）。
_OVERSUPPLY_THRESHOLD = 0.1


def _build_oversupply_check(
    hourly: list[dict[str, Any]],
    t_upper: float = _OVERSUPPLY_T_UPPER,
    t_lower: float = _OVERSUPPLY_T_LOWER,
    threshold: float = _OVERSUPPLY_THRESHOLD,
) -> dict[str, Any] | None:
    """从 hourly 室内温度轨迹构建过供热/欠供热校验段。

    重建每分区逐时序列（``hourly[ti]["indoor_temp"][z]``）→
    :func:`thermanexus.analysis.oversupply.zone_summary`（纯函数，后验校验带
    指标）。无 hourly 数据时返回 ``None``（响应 ``oversupply_check`` 为 null）。

    Returns
    -------
    dict or None
        ``OversupplyCheck`` 同构 dict；``exceeds_threshold`` = 超限占比
        （1 − 命中率）> ``threshold``。
    """
    zone_temps: dict[str, list[float]] = {}
    for h in hourly:
        for z, v in h.get("indoor_temp", {}).items():
            zone_temps.setdefault(z, []).append(float(v))
    if not zone_temps:
        return None

    summary = zone_summary(zone_temps, t_upper=t_upper, t_lower=t_lower)
    total = summary["total"]
    exceeds = (1.0 - total["in_band_ratio"]) > threshold
    return {
        "t_upper": t_upper,
        "t_lower": t_lower,
        "total_hours": total["total_hours"],
        "oversupply_hours": total["oversupply_hours"],
        "undersupply_hours": total["undersupply_hours"],
        "in_band_ratio": total["in_band_ratio"],
        "max_overshoot_c": total["max_overshoot_c"],
        "max_undershoot_c": total["max_undershoot_c"],
        "threshold": threshold,
        "exceeds_threshold": exceeds,
        "zones": {
            z: {
                "oversupply_hours": v["oversupply_hours"],
                "undersupply_hours": v["undersupply_hours"],
                "max_overshoot_c": v["max_overshoot_c"],
                "max_undershoot_c": v["max_undershoot_c"],
                "first_violation_h": v["first_violation_h"],
                "last_violation_h": v["last_violation_h"],
            }
            for z, v in summary["zones"].items()
        },
    }


def _synthesize_sim_dispatch(
    lp_dispatch: dict[str, float],
    rng: np.random.Generator,
    noise_std: float = 0.05,
) -> dict[str, float]:
    """Synthetic simulation dispatch = LP dispatch + zero-mean relative noise.

    Clipped to be non-negative (a source cannot produce negative heat).
    """
    sim: dict[str, float] = {}
    for src_id, val in lp_dispatch.items():
        noisy = float(val) * (1.0 + rng.normal(0.0, noise_std))
        sim[src_id] = max(0.0, noisy)
    return sim


def _synthesize_indoor_temps(
    supply_by_zone: dict[str, float],
    demand_by_zone: dict[str, float],
    zone_ids: list[str],
    setpoint: float,
    rng: np.random.Generator,
) -> dict[str, float]:
    """Synthetic indoor temperature from the supply/demand balance.

    For each zone, a positive supply/demand gap pushes the indoor temp toward
    the setpoint and beyond; a negative gap lets it drift down.  The mapping
    is a soft saturation (tanh) scaled by the zone's peak demand so it is
    magnitude-invariant, plus a small sensor-noise term.  This reproduces the
    qualitative behaviour of a 2R1C building without invoking ThermaSim.
    """
    indoor: dict[str, float] = {}
    for z in zone_ids:
        supply = supply_by_zone.get(z, 0.0)
        demand = demand_by_zone.get(z, 0.0)
        scale = max(demand, 1e-3)
        # Fractional imbalance in [-1, ~1]; negative = undersupplied.
        imbalance = (supply - demand) / scale
        # Soft saturation: ±2 MW imbalance ≈ ±2°C around setpoint.
        drift = 2.0 * float(np.tanh(imbalance))
        noise = rng.normal(0.0, 0.3)
        indoor[z] = setpoint + drift + noise
    return indoor


def _summarize_comfort(
    zone_temps: dict[str, list[float]],
    t_min: float,
    t_max: float,
) -> dict[str, Any]:
    """从分区室内温度轨迹汇总舒适度统计（real/synthetic 两路径共用）。

    Returns
    -------
    dict
        ``total_hours`` / ``violation_hours`` / ``max_overshoot_c`` /
        ``zones``（每区 violation_hours / min_temp / max_temp）。
    """
    total_hours = sum(len(v) for v in zone_temps.values())
    violation_hours = 0
    max_overshoot = 0.0
    zones: dict[str, dict[str, Any]] = {}
    for z, temps in zone_temps.items():
        if not temps:
            continue
        z_violations = sum(1 for v in temps if v < t_min or v > t_max)
        overshoots = [max(0.0, t_min - v, v - t_max) for v in temps]
        zones[z] = {
            "violation_hours": z_violations,
            "min_temp": float(min(temps)),
            "max_temp": float(max(temps)),
        }
        violation_hours += z_violations
        max_overshoot = max(max_overshoot, max(overshoots))
    return {
        "total_hours": total_hours,
        "violation_hours": violation_hours,
        "max_overshoot_c": max_overshoot,
        "zones": zones,
    }


def _build_closed_loop_engine(
    scenario_id: str,
    weather_profile: Any,
    capacities_by_site: dict[str, float],
    dt_min: int,
    random_seed: int = 42,
) -> Any:
    """构建闭环仿真引擎——场景 SimSpec + **LP 定址热源物化**。

    S5 T4 实证：LP 定址场景（``heat_source_sites`` 为空——定址是 LP 决策）
    经 ``scenario_to_sim_spec`` 构造的引擎**零热源**——``source_setpoints``
    逐站查收 0 → 闭环零供热，室内温度停在自由运行值（8/4 基线 27.5-29.4°C
    是幻影 75°C 注入伪影，恰好掩盖了零热源缺口；修复后该伪影消失，缺口
    显形）。本函数把 LP 容量解（``capacities_by_site`` =
    ``{site_{zone}_{tech}: MW}``，P1 接线键形）物化为引擎 ``SourceSpec``，
    使闭环真正被 LP 调度驱动。

    ``random_seed`` 固定默认 42（S5 review 严重项修复）：引擎内部
    ``default_rng(None)`` 每次从 OS 熵取种 → 气象随机游走 + 传感器噪声路径
    不可复现（同一 /validate 请求命中率 1.0/0.917/0.0）。显式播种使闭环
    测量可复现（实测数字见 docs/demo/s5-oversupply-elimination.md）。

    ``FileNotFoundError`` 穿透（→ 404，路由层映射）。
    """
    import json

    from contracts import ScenarioModel
    from contracts.sim_spec import (
        SourceSpec,
        resolve_source_params,
        scenario_to_sim_spec,
    )
    from thermasim.simulation.engine import SimulationEngine

    path = scenario_path(scenario_id)
    scenario = ScenarioModel.model_validate(
        json.loads(path.read_text(encoding="utf-8"))
    )
    base = scenario_to_sim_spec(scenario)
    sited: list[SourceSpec] = []
    for site_id, cap_mw in capacities_by_site.items():
        if cap_mw <= 1e-3:
            # LP 定址只选中少数候选站——零容量站点是常态，debug 级即可
            # （无 x_new/空容量解时整个 capacities_by_site 为空，此处静默）。
            logger.debug(
                "跳过零容量热源站点 %s（cap_mw=%.4f）", site_id, cap_mw
            )
            continue
        # site_{zone}_{tech}（P1 接线键形）。split("_", 2) 假设 zone id 不含
        # 下划线——当前场景 zone id 全为数字（LP 枚举索引），已核实安全；
        # 若未来 zone id 允许下划线，需改用前缀匹配（_site_node 先例）。
        _prefix, zone, tech = site_id.split("_", 2)
        src_params = resolve_source_params(scenario, tech, None)
        sited.append(
            SourceSpec(
                source_id=site_id,
                node=zone,
                technology=tech,
                capacity_MW=float(cap_mw),
                cop_or_efficiency=float(src_params.efficiency),
                ramp_rate_pct_per_h=float(src_params.ramp_rate_pct_per_h),
                min_load_pct=float(src_params.min_load_pct),
                fuel_type=src_params.fuel_type,
                emission_factor_tCO2_per_MWh=float(
                    src_params.emission_factor_tCO2_per_MWh
                ),
            )
        )
    sim_spec = base.model_copy(update={"sources": [*base.sources, *sited]})
    return SimulationEngine(
        sim_spec=sim_spec,
        weather=weather_profile,
        dt_min=dt_min,
        random_seed=random_seed,
    )


def _winter_medoid_window_start(
    cluster_result: tuple[list[int], list[float]] | None,
    weather: Any,
) -> int:
    """审查 F7：窗口起点（全季节小时索引）= 冬季 medoid 日 × 24。

    投资 LP 的 k-medoids 典型日聚类（``run_scenario_pipeline`` →
    ``PipelineResult.cluster_result``）给出季内 medoid 日索引（相对
    ``weather.T_out`` 的日粒度行索引，直接映射天气切片）。冬季代表日 =
    平均室外温度最低的 medoid 日（供暖需求最高、室内温度最代表带内率
    测量）；窗口起点 = 该日 0 时（medoid 周 = 该日起 7 天，168h 不变，
    仅位置）。

    Parameters
    ----------
    cluster_result : tuple[list[int], list[float]] or None
        ``(medoid_indices, weights)``——聚类未启用（季长 ≤ 典型日数）时
        ``None``。
    weather : WeatherData
        全季节天气（与 medoid 日索引同时间线）。

    Returns
    -------
    int
        窗口起点小时索引；聚类未启用时返回 0（季初语义保留）。
    """
    if cluster_result is None:
        return 0
    medoid_indices, _ = cluster_result
    winter_medoid_day = min(
        medoid_indices,
        key=lambda d: float(np.mean(weather.T_out[d * 24:(d + 1) * 24])),
    )
    return int(winter_medoid_day) * 24


async def _run_thermasim_closed_loop(
    scenario_id: str,
    weather: Any,
    dispatch_by_site: dict[str, list[float]],
    zone_ids: list[str],
    window: int,
    supply_temp: float,
    return_temp: float,
    t_min: float,
    t_max: float,
    capacities_by_site: dict[str, float],
    random_seed: int = 42,
    window_start: int = 0,
) -> dict[str, Any] | None:
    """ThermaSim in-process 闭环——LP 调度命令驱动 2R1C 物理仿真。

    步骤：``_build_closed_loop_engine``（LP 定址热源物化；前置 72h 预热；
    ``random_seed`` 显式参数化——B4 2026-08-08 起跨 seed 口径测量（默认
    42 与 S5 review 修复一致，闭环测量可复现））→ 每窗口小时
    ``engine.step``（``ControlCommand.source_setpoints`` = LP 各源出力）→
    观测取 ``zone_indoor_temps``（引擎 ensemble-mean 室内温度）→ 舒适度
    统计。仿真天气与 LP 基线同源（``shifted_weather_profile`` 对齐时间线）；
    审查 F7（2026-08-08）：``window_start`` 偏移窗口起点到冬季 medoid 周
    （季初过渡季白昼需求≈0，测量无代表性）——命令步 ti 对应 LP 基线小时
    ``window_start + ti``。

    ``dispatch_by_site`` 键 = site_id（``site_{zone}_{tech}``）——与
    thermasim 引擎的 ``SourceSpec.source_id`` 匹配（P1 接线修复
    2026-08-06：旧实现用 tech 名聚合键，engine 逐站查收 0 → 闭环零供热）。

    ``sim_dispatch`` 即下发命令（Observation 不含热源出力观测；LP 调度是
    仿真的控制输入）；真实物理证据是 ``indoor_temp`` 与舒适度违例。

    Returns
    -------
    dict or None
        成功返回 ``{"hourly": [...], "comfort": {...}}``；引擎异常时返回
        ``None``（调用方回退合成占位）；``FileNotFoundError`` 穿透
        （→ 404，路由层映射）。
    """
    from contracts import ControlCommand

    try:
        profile = shifted_weather_profile(
            weather, window, window_start=window_start
        )
        # 同步段（场景加载 + 热源物化 + warm_up）→ 线程池，不阻塞事件循环。
        # 局部 engine 引用逐步推进，不写单槽 SimulateEngineState——并发
        # /validate 或 MPC 闭环的槽位不被本循环篡改（评审 Important 1）
        engine = await asyncio.to_thread(
            _build_closed_loop_engine,
            scenario_id=scenario_id,
            weather_profile=profile,
            capacities_by_site=capacities_by_site,
            dt_min=60,  # 小时级（与 LP/MPC 时间线一致，同 ThermasimBackend 默认）
            # 显式确定化（S5 review 严重项修复 + B4 参数化）：引擎默认
            # default_rng(None) 从 OS 熵取种 → 气象随机游走不可复现，同一
            # /validate 请求命中率 1.0/0.917/0.0；播种后同 seed 两次运行
            # 结果一致，跨 seed 均值给出口径稳定估计（B4）。
            random_seed=random_seed,
        )
        await asyncio.to_thread(engine.warm_up, hours=72.0)

        hourly: list[dict[str, Any]] = []
        zone_temps: dict[str, list[float]] = {z: [] for z in zone_ids}
        for ti in range(window):
            command = ControlCommand(
                timestep=ti,
                # LP 调度 MW → ControlCommand MW 契约，直接下发（2026-08-05
                # 实证 LP 域 = MW；初版 ÷1000 引入 1000× 欠供 bug，已撤销）；
                # 键 = site_id（P1 接线修复，见函数 docstring）
                source_setpoints={
                    # 命令步 ti 对应 LP 基线小时 window_start + ti
                    # （F7 medoid 周窗口起点）
                    site: dispatch_by_site[site][window_start + ti]
                    for site in dispatch_by_site
                },
            )
            obs = await asyncio.to_thread(engine.step, command)
            indoor = obs.zone_indoor_temps
            for z in zone_ids:
                v = indoor.get(z)
                if v is not None:
                    zone_temps[z].append(float(v))
            hourly.append({
                "time": ti,
                "lp_dispatch": {
                    # 命令步 ti ↔ LP 基线小时 window_start + ti（F7）
                    site: dispatch_by_site[site][window_start + ti]
                    for site in dispatch_by_site
                },
                "sim_dispatch": {
                    site: dispatch_by_site[site][window_start + ti]
                    for site in dispatch_by_site
                },
                "indoor_temp": {
                    z: float(v) for z, v in indoor.items() if z in zone_ids
                },
                "supply_temp": supply_temp,
                "return_temp": return_temp,
            })

        return {
            "hourly": hourly,
            "comfort": _summarize_comfort(zone_temps, t_min, t_max),
        }
    except FileNotFoundError:
        # 场景文件缺失 → 穿透（→ 404 语义，路由层映射）
        raise
    except Exception as exc:
        logger.warning(
            "ThermaSim closed loop failed (%s: %s); "
            "falling back to synthetic simulation",
            type(exc).__name__, exc,
        )
        return None


async def _run_validation_pipeline(
    scenario_id: str,
    window_hours: int = 168,
    random_seed: int = 42,
) -> dict[str, Any]:
    """Full validation pipeline: investment LP → operation LP → comparison.

    Returns a flat dict matching the ``ValidationResult`` schema.  The real
    ThermaSim in-process closed loop is preferred; synthetic simulation data
    (LP + noise) stands in when the engine errors.

    The LP baseline is the full-season operation LP dispatch.  If that is
    infeasible (typical-day capacities can't cover full-season peaks — a
    known two-stage-decomposition limitation) the endpoint reports an error
    with ``status`` + ``diagnosis`` and ``baseline=None`` (I-1 2026-08-08:
    **no silent fallback** to the investment LP's typical-day dispatch —
    that fallback was the B3 root cause, masking the broken two-stage
    premise).

    Parameters
    ----------
    scenario_id : str
        Scenario identifier.
    window_hours : int
        Window length in hours (default 168) included in the hourly
        comparison and comfort summary. 审查 F7（2026-08-08）：时长不变，
        仅位置——窗口起点 = 冬季 medoid 周（投资 LP 典型日聚类的最冷
        medoid 日 0 时），非季初（Nov 1 过渡季白昼需求≈0，测量无代表性）。
    random_seed : int
        闭环引擎随机种子（B4 2026-08-08：显式参数化——跨 seed 口径测量
        的输入；默认 42 与 S5 review 修复一致）。
    """
    path = scenario_path(scenario_id)
    if not path.exists():
        raise HTTPException(
            status_code=404, detail=f"Scenario '{scenario_id}' not found"
        )

    # --- Step 1: Investment LP on typical days (canonical pipeline) ---
    # run_scenario_pipeline encapsulates weather → demand → clustering →
    # assemble_model_input.  Using it (rather than re-deriving it here) avoids
    # the flaky ``x_new`` initialisation pitfall documented in CLAUDE.md.
    from thermanexus.data.pipeline import run_scenario_pipeline

    pipeline_result = run_scenario_pipeline(
        scenario_id=scenario_id, scenario_path=path,
    )
    config = pipeline_result.config
    # 审查 F7：保留投资 LP 典型日聚类结果（medoid 日索引，季内日粒度——
    # 窗口起点取冬季 medoid 周用）。
    cluster_result = pipeline_result.cluster_result

    # Task 4 评审修复：统一入口 solve_investment（①典型日 LP → ②峰值日
    # 辅助 LP → ③ w_p 下限重解）——峰值流量下限全端点同口径。超时/线程
    # 保持原 solve(inv_model) 默认（600s / None）；return_model=True 取回
    # 已求解模型（下方 capacities 提取 + invested_pipe_diameters_mm 消费）。
    from thermanexus.optimization.investment import solve_investment

    inv_result, inv_model = cast(
        tuple[Any, Any],
        solve_investment(
            config,
            pipeline_result.model_input,
            peak_day_model_input=pipeline_result.peak_day_model_input,
            solver_timeout_s=600,
            threads=None,
            return_model=True,
        ),
    )

    if inv_result.status not in ("ok", "optimal"):
        # 失败空壳键（与 op infeasible 同构，审查 F8：失败 baseline=None）
        return {
            "scenario_id": scenario_id,
            "status": inv_result.status,
            "objective": inv_result.objective,
            "solver_time_s": inv_result.solver_time_s,
            "slack_report": inv_result.slack_report,
            "diagnosis": asdict(diagnose_infeasible(
                stage="investment",
                conflict_hints=_infer_conflict_hints(inv_result.slack_report),
                detail="Investment LP infeasible — no baseline",
            )),
            "baseline": None,
            "hourly": [],
            "comfort": ComfortSummary().model_dump(),
            "stress_test_result": None,
        }

    # Extract capacities {source: {zone: MW}}
    capacities: dict[str, dict[str, float]] = {}
    for i in inv_model.I:
        zone_vals: dict[str, float] = {}
        for z in inv_model.Z:
            val = pyo.value(inv_model.x_new[i, z])
            if val is not None and val > 1e-3:
                zone_vals[str(z)] = float(val)
        if zone_vals:
            capacities[str(i)] = zone_vals

    src_ids = [str(i) for i in inv_model.I]
    sto_ids = [str(s) for s in inv_model.S]
    z_ids_model = [str(z) for z in inv_model.Z]

    # --- Full-season weather + demand for the operation LP + charts ---
    from thermanexus.data.demand import generate_demand_profiles
    from thermanexus.data.station_registry import station_to_latlon
    from thermanexus.data.weather import load_weather

    station_id = config.meta.station_id
    resolved = station_to_latlon(station_id)
    lat, lon = resolved if resolved else (40.0, 116.0)

    weather = load_weather(
        lat=lat,
        lon=lon,
        year=getattr(config.temporal, "year", 2023),
        season_start=config.temporal.heating_season.start,
        season_end=config.temporal.heating_season.end,
    )
    demand_dict = generate_demand_profiles(
        zones=config.spatial.zones,
        T_out=weather.T_out,
        I_solar=weather.GHI,
        T_indoor=config.comfort.T_max,
    )
    n_timesteps = len(weather.T_out)

    # --- Step 2: Full-season ModelInput ---
    # 复用 assemble_model_input 补齐 C7/C14/C17 输入（与 /operation 同一
    # 修复，8/4 P1）——building 热动力学参数（C7 comfort）、需求温度分级
    # （C14 cascade）、既有管网剩余容量（C17 legacy_network）。旧手工构造
    # 只填核心时序字段（且 demand 未做 kW→MW 换算——dd7e675 在 /operation
    # 修过同类 1000× 放大），运行 LP 与投资 LP 的激活约束集不一致。
    from dataclasses import replace

    from thermanexus.data.pipeline import assemble_model_input

    price_profile = config.economic.electricity_price_profile
    model_input_full = assemble_model_input(
        config, weather, demand_dict, None,
        electricity_price_profile=(
            price_profile
            if price_profile is not None and len(price_profile) == n_timesteps
            else None
        ),
    )
    # 模型源/储集以投资 LP 的 I/S 为准（与 capacities 键对齐；构造上等价，
    # 保留旧语义以防投资侧未来过滤源集）。
    model_input_full = replace(
        model_input_full, source_ids=src_ids, storage_ids=sto_ids
    )
    demand_mat = model_input_full.demand  # [T, Z] MW（assemble 内部已 ÷1000）

    from thermanexus.optimization.operation import build_operation_model
    from thermanexus.optimization.solver import invested_pipe_diameters_mm, solve

    # S1 T5（P2-15）：投资定径 → 运行 LP 内存传递（不落盘）——**必须先算
    # 再传参**：vel_cap 在模型构建期烘焙进约束闭包，构建后设属性无效
    # （2026-08-06 审查 P1 缺陷）；投资解不可得时回退场景管径。
    # **I-1 两阶段峰值可行性前提**：op 全时序峰值 ≤ 投资典型日峰值——
    # 前提不保时运行 LP 可能 infeasible，本端点**直接报错**（不回退——
    # B3 诊断根因，见下 use_operation 分支）；/operation 无（运维建议见
    # routes/operation.py docstring）。
    op_diams = invested_pipe_diameters_mm(inv_model)
    op_model = build_operation_model(
        config, model_input_full, capacities, pipe_diameter_mm=op_diams or None
    )
    op_result = solve(op_model)

    # Decide the LP baseline source.  Preferred: operation LP (full season).
    # I-1 两阶段前提根治后（2026-08-08）op LP 应可行——infeasible 时
    # **禁止静默回退**投资典型日调度（B3 诊断根因：回退掩盖两阶段前提
    # 破裂）；直接报错 + 空壳键 + diagnosis（审查 F8：失败 baseline=None）。
    use_operation = op_result.status in ("ok", "optimal")

    if not use_operation:
        return {
            "scenario_id": scenario_id,
            "status": op_result.status,
            "objective": op_result.objective,
            "solver_time_s": op_result.solver_time_s,
            "slack_report": op_result.slack_report,
            "diagnosis": asdict(diagnose_infeasible(
                stage="operation",
                conflict_hints=_infer_conflict_hints(op_result.slack_report),
                detail="I-1 two-stage peak feasibility premise violated — "
                       "operation LP infeasible (no fallback)",
            )),
            "baseline": None,
            "hourly": [],
            "comfort": ComfortSummary().model_dump(),
            "stress_test_result": None,
        }

    baseline_model = op_model
    baseline_n_t = len(list(op_model.T))

    # --- Step 3: Extract LP baseline (per-source total dispatch per hour) ---
    n_t = baseline_n_t
    # dispatch_by_source[t][i] = total output of source i at time t (sum zones)
    dispatch_by_source: dict[str, list[float]] = {
        i_str: [0.0] * n_t for i_str in src_ids
    }
    # dispatch_by_site[t][site] = 逐站出力（site_{zone}_{tech}，P1 接线——
    # thermasim engine 按 SourceSpec.source_id 匹配）
    dispatch_by_site: dict[str, list[float]] = {
        f"site_{z}_{i_str}": [0.0] * n_t for i_str in src_ids for z in inv_model.Z
    }
    # supply_to_zone[t][z] = total heat supplied to zone z at time t
    supply_to_zone: dict[str, list[float]] = {z: [0.0] * n_t for z in z_ids_model}
    for i_str, i in zip(src_ids, inv_model.I, strict=True):
        for zi, z in enumerate(inv_model.Z):
            site_id = f"site_{z}_{i_str}"
            for ti, t in enumerate(baseline_model.T):
                val = pyo.value(baseline_model.x_out[t, i, z])
                if val is not None:
                    dispatch_by_source[i_str][ti] += float(val)
                    dispatch_by_site[site_id][ti] += float(val)
                    supply_to_zone[z_ids_model[zi]][ti] += float(val)

    # Design supply/return temperature (constant placeholder)
    supply_temp = float(getattr(config.network_params, "supply_temp_C", 75.0))
    return_temp = float(getattr(config.network_params, "return_temp_C", 45.0))

    # Comfort setpoint = midpoint of [T_min, T_max]
    t_min = float(getattr(config.comfort, "T_min", 18.0))
    t_max = float(getattr(config.comfort, "T_max", 22.0))
    setpoint = 0.5 * (t_min + t_max)

    # --- Step 4: Build hourly comparison over the window ---
    # 审查 F7（2026-08-08）：窗口起点从季初（Nov 1 过渡季白昼需求≈0，测量
    # 无代表性）移到冬季 medoid 日——带内率测量代表时段（时长 168h 不变，
    # 仅位置）。medoid 日索引是季内日索引（相对 weather.T_out）；本端点的
    # 全季 weather 与 run_scenario_pipeline 内部加载参数一致（同 station/
    # year=2023/season——TemporalConfig 无 year 字段），直接映射。
    window_start_idx = _winter_medoid_window_start(
        cluster_result, weather
    )
    window = min(window_hours, n_t - window_start_idx)

    # S5 T4：LP 定址热源容量 → 闭环引擎物化（site_{zone}_{tech}，P1 接线键形）。
    # heat_source_sites 为空场景（定址是 LP 决策）经旧路径构造的引擎零热源
    # → 闭环零供热（实证见 _build_closed_loop_engine docstring）。
    capacities_by_site: dict[str, float] = {
        f"site_{z}_{i_str}": val
        for i_str, zones_cap in capacities.items()
        for z, val in zones_cap.items()
    }

    # 优先真实 ThermaSim in-process 闭环（LP 调度命令 → 2R1C 物理仿真 →
    # 室内温度观测）；引擎异常时回退合成占位（历史行为，LP + noise）。
    sim_data = await _run_thermasim_closed_loop(
        scenario_id, weather, dispatch_by_site, z_ids_model,
        window, supply_temp, return_temp, t_min, t_max,
        capacities_by_site,
        random_seed=random_seed,
        # F7：窗口起点 = 冬季 medoid 周（非季初）
        window_start=window_start_idx,
    )

    if sim_data is not None:
        return {
            "scenario_id": scenario_id,
            "hourly": sim_data["hourly"],
            "comfort": sim_data["comfort"],
            "stress_test_result": None,
            # 基线来源：op LP 全季调度（I-1 2026-08-08 起唯一基线）
            "baseline": "operation",
        }

    # ---- 合成回退：LP 调度 + 噪声（占位，引擎异常时）--------------------
    rng = np.random.default_rng(42)
    hourly: list[dict[str, Any]] = []
    zone_temps: dict[str, list[float]] = {z: [] for z in z_ids_model}

    # Demand aligned to the baseline timesteps——禁止回退后恒为全季 demand_mat
    # （I-1 2026-08-08：投资典型日回退路径已删除）。

    for ti in range(window):
        # 合成回退与闭环同时间线：命令步 ti ↔ LP 基线小时 window_start + ti
        # （F7 medoid 周窗口起点）
        lp_dispatch = {
            i_str: dispatch_by_source[i_str][window_start_idx + ti]
            for i_str in src_ids
        }
        sim_dispatch = _synthesize_sim_dispatch(lp_dispatch, rng)

        supply_z = {
            z: supply_to_zone[z][window_start_idx + ti] for z in z_ids_model
        }
        demand_z = {
            z: float(demand_mat[window_start_idx + ti, zi])
            for zi, z in enumerate(z_ids_model)
        }
        indoor = _synthesize_indoor_temps(
            supply_z, demand_z, z_ids_model, setpoint, rng
        )

        for z in z_ids_model:
            zone_temps[z].append(indoor[z])

        hourly.append({
            "time": ti,
            "lp_dispatch": lp_dispatch,
            "sim_dispatch": sim_dispatch,
            "indoor_temp": indoor,
            "supply_temp": supply_temp,
            "return_temp": return_temp,
        })

    # --- Step 5: Comfort summary ---
    comfort = _summarize_comfort(zone_temps, t_min, t_max)

    return {
        "scenario_id": scenario_id,
        "hourly": hourly,
        "comfort": comfort,
        "stress_test_result": None,
        # 合成占位仍是 op LP 基线的 LP+noise——注明来源（I-1 2026-08-08）
        "baseline": "operation",
    }


@router.post("", response_model=ValidationResult)
async def validate(req: ValidateRequest) -> ValidationResult:
    """Run LP vs simulation comparison for a scenario.

    Investment LP → capacities → operation LP → hourly baseline → ThermaSim
    in-process closed loop（引擎异常时回退合成仿真）→ comfort summary.
    Returns the structured comparison.
    """
    try:
        result = await _run_validation_pipeline(
            req.scenario_id,
            req.window_hours,
            random_seed=req.random_seed if req.random_seed is not None else 42,
        )
    except HTTPException:
        raise
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Validation failed: {str(e)}",
        ) from e

    comfort_data = result.get("comfort", {})
    zones_data = comfort_data.get("zones", {})
    comfort = ComfortSummary(
        total_hours=comfort_data.get("total_hours", 0),
        violation_hours=comfort_data.get("violation_hours", 0),
        max_overshoot_c=comfort_data.get("max_overshoot_c", 0.0),
        zones={
            z: ZoneComfort(
                violation_hours=v.get("violation_hours", 0),
                min_temp=v.get("min_temp", 0.0),
                max_temp=v.get("max_temp", 0.0),
            )
            for z, v in zones_data.items()
        },
    )

    stress_raw = result.get("stress_test_result")
    stress = StressTestResult(**stress_raw) if stress_raw else None

    # 过供热/欠供热校验段（S5 T2）——从 hourly 室内温度轨迹计算（后验校验带
    # [18, 24]°C）；超限占比 > 10% 仅报告定位信息，不自动改调度。
    check_raw = _build_oversupply_check(result.get("hourly", []))
    oversupply_check = OversupplyCheck(**check_raw) if check_raw else None

    return ValidationResult(
        scenario_id=result["scenario_id"],
        hourly=[HourlyComparison(**h) for h in result.get("hourly", [])],
        comfort=comfort,
        stress_test_result=stress,
        oversupply_check=oversupply_check,
        # I-1（2026-08-08）：op LP infeasible → status + diagnosis + baseline
        # 空壳键（禁止静默回退，B3 诊断根因）；成功路径 baseline="operation"
        status=result.get("status", "ok"),
        diagnosis=result.get("diagnosis"),
        baseline=result.get("baseline"),
    )
