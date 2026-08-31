"""orchestration.core.flows.operation —— 运行 LP 流程。

从 ``orchestration.core.planning`` 迁移的全季运行 LP 管线：
``run_operation_pipeline``。
"""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any, cast

from contracts import (
    HeatingCurve,
    ModelInput,
    ScenarioModel,
    load_techno_economic,
    scenario_to_config,
)
from orchestration.core.diagnostics import diagnose_infeasible
from orchestration.core.flows._shared import (
    _extract_investment_outputs,
    _infer_conflict_hints,
)
from thermanexus.data.paths import scenario_path
from thermanexus.data.weather import cooling_hour_mask, orientation_irradiance

__all__ = [
    "run_operation_pipeline",
]


def run_operation_pipeline(
    scenario_id: str,
    capacities: dict[str, dict[str, float]] | None = None,
    storage_capacities: dict[str, dict[str, float]] | None = None,
    initial_soc: dict[str, dict[str, float]] | None = None,
    pipe_diameter_mm: dict[int, float] | None = None,
    peak_day_model_input: ModelInput | None = None,
    return_model: bool = False,
) -> dict[str, Any]:
    """Full-season dispatch validation pipeline（T16 自 api/routes/operation.py 下沉）。

    1. Load scenario -> config.
    2. Build INVESTMENT LP on typical days -> extract capacities.
    3. Build full-season ModelInput (all timesteps).
    4. Build + solve OPERATION LP with capacities fixed.
    5. Return hourly supply/demand balance + demand matrix + flows.

    **I-1 两阶段峰值可行性前提**：第 4 步运行 LP 的 P_new 硬 vel_cap 按
    投资定径管径（P2-15 内存传递）——可行性依赖"**全时序 op 峰值 ≤ 投资
    典型日峰值**"前提。典型日切片漏真实峰值（或外延域定径，见
    ``invested_pipe_diameters_mm`` 告警）时本端点会**硬 infeasible**（本
    端点无基线回退，/validate 有）。
    **运维建议**：op-infeasible 时可用**场景管径重试**（不传
    ``pipe_diameter_mm``——P_new 回到场景初始管径的宽松 vel_cap），或先
    检查投资典型日切片是否覆盖全季峰值。

    Parameters
    ----------
    scenario_id : str
        场景 id（``data/derived/{scenario_id}/scenario.json``）。
    capacities : dict[str, dict[str, float]] | None, optional
        投资 LP 输出注入（{source: {zone: MW}}）。为 None 时内部先跑投资 LP
        再提取（原行为）；非 None 时跳过内部投资 LP 段（调用方已求解，去重
        避免重复求解——profiling runner 场景）。
    storage_capacities : dict[str, dict[str, float]] | None, optional
        投资 LP 输出的储能容量 {storage: {zone: MWh}}（S6 T2）。仅
        ``capacities`` 注入路径需要；默认 None。
    initial_soc : dict[str, dict[str, float]] | None, optional
        投资 LP 输出的季节初 SOC（C13 循环闭合典型日）{storage: {zone: MWh}}。
        仅 ``capacities`` 注入路径需要；默认 None。
    pipe_diameter_mm : dict[int, float] | None, optional
        投资定径管径 [mm]（P2-15 内存传递，S1 T5）。``capacities`` 注入路径
        下由调用方传入；默认 None（内部投资路径时由
        ``invested_pipe_diameters_mm`` 回填；None → 场景管径回退）。
    peak_day_model_input : ModelInput | None, optional
        全季 max 总需求日的 24h ModelInput（``PipelineResult.peak_day_model_input``）。
        内部投资段（``capacities is None`` 时）经 ``solve_investment`` 注入
        峰值流量下限（与 run_full_optimize_pipeline 同口径）；None → 仅
        ① 典型日投资 LP（现状行为）。``capacities`` 注入路径不消费。

    Returns
    -------
    dict[str, Any]
        与旧路由 ``_run_operation_pipeline`` 同 shape 的扁平 dict；status
        非 ok/optimal 时返回键齐备的空壳 dict + ``diagnosis``（T16：与
        ``run_full_optimize_pipeline`` 同模式，pipeline 阶段透传诊断）。

    Raises
    ------
    FileNotFoundError
        场景 JSON 不存在（路由层映射 404）。
    """
    from dataclasses import replace

    import numpy as np
    import pyomo.environ as pyo

    path = scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found")

    scenario = ScenarioModel.model_validate(json.loads(path.read_text(encoding="utf-8")))
    tech_econ = load_techno_economic()
    config = scenario_to_config(scenario, tech_econ)

    from thermanexus.data.station_registry import resolve_weather_coords
    from thermanexus.data.weather import WeatherData, load_weather

    lat, lon = resolve_weather_coords(
        config.meta.station_id,
        center_lat=config.meta.center_lat,
        center_lon=config.meta.center_lon,
    )

    # --- Full-season weather + demand (all timesteps) ---
    # 层 2 时间扩展（2026-08-09）：cooling_demand=true 时用供暖年序列
    # （load_weather(full_year=True)，8760h）——供热段 + 制冷段物理小时
    # 自洽（层 1 数据架构）；false 保持供热季切片（3648h）零回归。
    _opt_cfg = getattr(config, "optimization", None)
    if getattr(_opt_cfg, "cooling_demand", False):
        from thermanexus.data.demand import generate_annual_demand

        weather = load_weather(
            lat=lat, lon=lon,
            year=getattr(config.temporal, "year", 2023),
            season_start=config.temporal.heating_season.start,
            season_end=config.temporal.heating_season.end,
            full_year=True,
        )
        demand_dict = generate_annual_demand(
            zones=config.spatial.zones,
            T_out=weather.T_out,
            I_solar=weather.GHI,
            I_solar_ori=orientation_irradiance(weather, lat),
            T_indoor=config.comfort.T_max,
            season_start=config.temporal.heating_season.start,
            season_end=config.temporal.heating_season.end,
            timestamps=weather.timestamps,
            cooling_setpoint_c=getattr(_opt_cfg, "cooling_setpoint_c", 26.0),
            absorption_cop=getattr(_opt_cfg, "absorption_cop", 1.0),
            # B5：南方场景夜间 setback（供热季段应用；制冷段不应用）
            southern_setback=config.comfort.southern_setback,
        )
    else:
        from thermanexus.data.demand import generate_demand_profiles

        weather = load_weather(
            lat=lat, lon=lon,
            year=getattr(config.temporal, "year", 2023),
            season_start=config.temporal.heating_season.start,
            season_end=config.temporal.heating_season.end,
        )
        demand_dict = generate_demand_profiles(
            zones=config.spatial.zones,
            T_out=weather.T_out,
            I_solar=weather.GHI,
            T_indoor=config.comfort.T_max,
            # B5：南方场景夜间 setback（场景配置 → 需求生成侧，C7 不变）
            southern_setback=config.comfort.southern_setback,
        )

    n_timesteps = len(weather.T_out)
    zone_ids = [z.id for z in config.spatial.zones]
    n_zones = len(zone_ids)

    # Demand matrix [t, z] in MW — demand_dict 为 kW（assemble_model_input
    # 内部 ÷1000；此处手动构造 ModelInput 与图表展示均为 MW，必须同源转换，
    # 否则需求放大 1000 倍 → 全季运行 LP 必然 infeasible）。
    demand_mat = np.array(
        [[demand_dict.get((t, z.id), 0.0) for z in config.spatial.zones]
         for t in range(n_timesteps)]
    ) / 1000.0

    # --- Step 1: Investment LP on typical days -> capacities ---
    from thermanexus.data.clustering import select_typical_days
    from thermanexus.data.pipeline import assemble_model_input

    n_days = n_timesteps // 24
    demand_2d = np.zeros((n_days, 24 * n_zones))
    for d in range(n_days):
        for z_idx, z in enumerate(config.spatial.zones):
            for h in range(24):
                t = d * 24 + h
                demand_2d[d, z_idx * 24 + h] = demand_dict.get((t, z.id), 0.0)

    n_clusters = getattr(config.temporal, "n_typical_days", 12)
    cluster_result = select_typical_days(demand_2d, n_clusters)
    medoid_indices, weights = cluster_result

    typical_timesteps: list[int] = []
    typical_demand: dict[tuple[int, str], float] = {}
    for day_idx in medoid_indices:
        for h in range(24):
            old_t = day_idx * 24 + h
            new_t = len(typical_timesteps)
            typical_timesteps.append(old_t)
            for z in config.spatial.zones:
                typical_demand[(new_t, z.id)] = demand_dict.get((old_t, z.id), 0.0)

    typical_weather = WeatherData(
        timestamps=[weather.timestamps[t] for t in typical_timesteps],
        T_out=weather.T_out[np.array(typical_timesteps)],
        GHI=weather.GHI[np.array(typical_timesteps)],
        DNI=None,
        DHI=None,
        relative_humidity=weather.relative_humidity[np.array(typical_timesteps)],
        wind_speed=weather.wind_speed[np.array(typical_timesteps)],
        ground_temp=weather.ground_temp[np.array(typical_timesteps)],
    )

    # 全季逐区峰值需求 [MW]——投资 LP 峰值容量约束（C1b）的独立数据源。
    # run_scenario_pipeline 内建此步；本路由手工组装投资输入时必须显式传入，
    # 否则容量只按典型日（k-medoids 不含极端日）定，冷期高峰小时每区容量
    # 缺口 1-2%，运行 LP 只能靠跨区传输兜底——C14 cascade 激活后净进口与
    # high-balance 冲突（推导见 _cascade.py），必然 infeasible。
    peak_demand_mw = np.array(
        [
            max(
                (demand_dict.get((t, z.id), 0.0) for t in range(n_timesteps)),
                default=0.0,
            )
            / 1000.0
            for z in config.spatial.zones
        ],
        dtype=float,
    )
    # 高温级全季峰值 [MW]（2026-08-09，54-zone capacity 族修复）：与
    # run_scenario_pipeline 的 peak_demand_high_mw 同源同口径——C14 cascade
    # 品位分级约束的高温级数据源（全季 max_t demand × high_temp_demand_fraction）。
    peak_demand_high_mw = np.array(
        [
            max(
                (
                    demand_dict.get((t, z.id), 0.0)
                    * getattr(z, "high_temp_demand_fraction", 0.2)
                    for t in range(n_timesteps)
                ),
                default=0.0,
            )
            / 1000.0
            for z in config.spatial.zones
        ],
        dtype=float,
    )
    # 制冷段时间步掩码（批次 0.1.41）——溴化锂机组时段门控数据源。
    # 制冷段 = 非供暖小时（共享辅助 cooling_hour_mask，层 1 拼接索引约定：
    # demand_dict 键 0..n_heat-1 供热、n_heat 起制冷）；非 cooling 场景
    # 全 0（机组不参与供热）。投资典型日链：典型小时（全时序小时索引）
    # >= n_heat → 制冷段（timestep_indices 采样）。
    if getattr(_opt_cfg, "cooling_demand", False):
        _inv_mask = cooling_hour_mask(
            weather.timestamps,
            config.temporal.heating_season.start,
            config.temporal.heating_season.end,
            n_timesteps,
            timestep_indices=typical_timesteps,
        )
    else:
        _inv_mask = np.zeros(len(typical_timesteps), dtype=float)
    # 全季最冷日所需供水温度 [°C]（spec 2026-08-11 温度分级兜底）——
    # HeatingCurve 口径与 _base_model 的 C6 feasible 同源（mirror
    # run_scenario_pipeline 4b2 块）。内部投资段手工组装投资输入时必须
    # 显式注入（与 C1b peak_demand_mw 同模式），否则 peak_temp_capacity
    # 温度分级容量约束静默 no-op（I-1 根因路径）。
    t_req_peak: float | None = None
    if n_timesteps >= 24:
        t_req_peak = float(
            HeatingCurve.resolve(config.network_params)
            .t_supply(float(min(weather.T_out)))
        )
    # 制冷段逐区峰值（2026-08-14，C1b 制冷口径——与 run_scenario_pipeline
    # 4b 段同源同口径：非供暖季小时 max。weather 全年，掩码段取）。
    peak_demand_cooling_mw: np.ndarray | None = None
    if getattr(_opt_cfg, "cooling_demand", False):
        _cool_mask_full = cooling_hour_mask(
            weather.timestamps,
            config.temporal.heating_season.start,
            config.temporal.heating_season.end,
            n_timesteps,
        )
        _cool_ts = np.flatnonzero(_cool_mask_full > 0)
        peak_demand_cooling_mw = np.array(
            [
                max(
                    (demand_dict.get((int(t), z.id), 0.0) for t in _cool_ts),
                    default=0.0,
                )
                / 1000.0
                for z in config.spatial.zones
            ],
            dtype=float,
        )
    model_input_inv = assemble_model_input(
        config, typical_weather, typical_demand, cluster_result,
        peak_demand_mw=peak_demand_mw,
        peak_demand_high_mw=peak_demand_high_mw,
        peak_demand_cooling_mw=peak_demand_cooling_mw,
        t_req_peak=t_req_peak,
        cooling_mask=_inv_mask,
    )

    # --- Step 1: Investment LP on typical days -> capacities ---
    # capacities 非 None（调用方注入投资输出）时整段跳过——profiling runner
    # 已求解投资 LP，传内存结果避免重复求解（去重）。
    if capacities is None:
        # Task 4 评审修复：统一入口 solve_investment（①典型日 LP → ②峰值日
        # 辅助 LP → ③ w_p 下限重解）——峰值流量下限与 run_full_optimize_pipeline
        # /validate /hydraulic /diagnostics 同口径。peak_day_model_input 由
        # 调用方注入（None → 仅 ① 现状行为）；超时/线程保持原 solve(inv_model)
        # 默认（600s / None）；return_model=True 取回已求解模型供
        # _extract_investment_outputs / invested_pipe_diameters_mm 提取。
        from thermanexus.optimization.investment import solve_investment
        from thermanexus.optimization.solver import invested_pipe_diameters_mm

        # 2026-08-13：求解超时读场景配置（optimization.solver_timeout_s，
        # 缺省 600——与 run_full_optimize_pipeline 同口径，见上）。
        _inv_timeout = int(
            float(
                getattr(
                    getattr(config, "optimization", None),
                    "solver_timeout_s",
                    600,
                )
            )
        )
        inv_result, inv_model = cast(
            tuple[Any, Any],
            solve_investment(
                config,
                model_input_inv,
                peak_day_model_input=peak_day_model_input,
                solver_timeout_s=_inv_timeout,
                threads=None,
                return_model=True,
            ),
        )

        if inv_result.status not in ("ok", "optimal"):
            return {
                "scenario_id": scenario_id,
                "status": inv_result.status,
                "objective": inv_result.objective,
                "solver_time_s": inv_result.solver_time_s,
                "season_hours": n_timesteps,
                "total_supply_mwh": 0.0,
                "total_demand_mwh": float(demand_mat.sum()),
                "max_hourly_balance_mwh": 0.0,
                "supply_by_source": {},
                "demand_by_zone": {z: float(demand_mat[:, zi].sum())
                                   for zi, z in enumerate(zone_ids)},
                "hourly_balance": [],
                "demand": demand_mat.T.tolist(),  # [zone][timestep]
                "zone_ids": zone_ids,
                "timestep_labels": [str(t) for t in range(n_timesteps)],
                "flows": [],
                "comfort_violation_hours": 0,
                "energy_flow": None,
                "slack_report": inv_result.slack_report,
                # T16：与 run_full_optimize_pipeline 同模式——无解分支挂针对性
                # 诊断（slack_report → conflict_hints），pipeline 阶段透传
                "diagnosis": asdict(
                    diagnose_infeasible(
                        stage="operation",
                        conflict_hints=_infer_conflict_hints(inv_result.slack_report),
                        detail=inv_result.termination_condition or None,
                    )
                ),
            }

        # Extract capacities / storage / initial SOC
        capacities, storage_capacities, initial_soc = _extract_investment_outputs(
            inv_model
        )
        pipe_diameter_mm = invested_pipe_diameters_mm(inv_model) or None

        # Set IDs from the investment model (ground truth for the LP sets)
        # —— 注意：src_ids 必须含**全部**投资源（含零容量源），与 op 模型
        # 构建的 source_ids 及结果提取的 zip(src_ids, op_model.I) 对齐
        # （2026-08-08 回归实证：virtual-small-001 投资解含零容量
        # air_source_hp，按 capacities 键推导会让 op 模型缺源 →
        # x_out KeyError）。
        src_ids = [str(i) for i in inv_model.I]
        sto_ids = [str(s) for s in inv_model.S]
        z_ids_model = [str(z) for z in inv_model.Z]
    else:
        # 注入路径：无投资模型——从注入 dict 推导（op 模型以这些 id 构建，
        # 与 src_ids 键一致）。
        src_ids = [str(i) for i in capacities]
        sto_ids = [str(s) for s in (storage_capacities or {})]
        # op 模型 zone 集 = model_input_full.zone_ids = config 全 zone 序
        # （flows target 索引与 op_model.Z 枚举对齐）。
        z_ids_model = [z.id for z in config.spatial.zones]
        # 注入路径：投资段成本（管径 CAPEX/泵耗）由调用方负责——结果回退
        # None（与 SolveResult 无字段时 None 语义一致）。
        inv_result = None

    # --- Step 2: Full-season ModelInput ---
    # 复用 assemble_model_input 而非手工构造——补齐 building 1R1C 热动力学
    # 参数（C7 comfort 激活）、需求温度分级（C14 cascade 激活）与既有管网
    # 剩余容量（C17 legacy_network 激活）。旧手工构造只填核心时序字段，
    # 三项约束静默跳过，运行 LP 与投资 LP 的激活约束集不一致（投资 LP 走
    # 同一管线，C14 恒激活）。
    price_profile = config.economic.electricity_price_profile
    # 制冷段全时序掩码（非供暖小时）——与投资典型日链掩码同式同源
    # （共享辅助 cooling_hour_mask）；非 cooling 场景空集（机组不参与供热）。
    _full_mask = (
        cooling_hour_mask(
            weather.timestamps,
            config.temporal.heating_season.start,
            config.temporal.heating_season.end,
            n_timesteps,
        )
        if getattr(_opt_cfg, "cooling_demand", False)
        else np.zeros(n_timesteps, dtype=float)
    )
    model_input_full = assemble_model_input(
        config, weather, demand_dict, None,
        electricity_price_profile=(
            price_profile
            if price_profile is not None and len(price_profile) == n_timesteps
            else None
        ),
        cooling_mask=_full_mask,
    )
    # 模型源/储集以投资 LP 的 I/S 为准（与 capacities 键对齐；当前构造上
    # 二者等价，保留旧语义以防投资侧未来过滤源集）。
    model_input_full = replace(
        model_input_full, source_ids=src_ids, storage_ids=sto_ids
    )

    from thermanexus.optimization.operation import build_operation_model
    from thermanexus.optimization.solver import solve

    # S1 T5（P2-15）：投资定径 → 运行 LP 内存传递（不落盘；S2 T2 才落盘
    # 场景 JSON 字段）——**必须先算再传参**：vel_cap 在模型构建期烘焙进
    # 约束闭包，构建后设 ``model._pipe_diameter_mm`` 无效（2026-08-06
    # 审查 P1 缺陷）；投资解不可得（无 SOS2 表 / 非 optimal）时回退场景管径。
    # **I-1 两阶段峰值可行性前提**：op 全时序峰值 ≤ 投资典型日峰值——前提
    # 不保时 P_new 硬 vel_cap 收紧 → 本端点硬 infeasible（无基线回退；
    # 运维建议：以场景管径重试，见本函数 docstring）。
    # 内部投资路径时 pipe_diameter_mm 已由 ``invested_pipe_diameters_mm``
    # 回填；capacities 注入路径由调用方传入（None → 场景管径回退）。
    op_diams = pipe_diameter_mm
    op_model = build_operation_model(
        config, model_input_full, capacities, pipe_diameter_mm=op_diams or None,
        storage_capacities=storage_capacities or None,
        initial_soc=initial_soc or None,
    )
    op_result = solve(op_model)

    if op_result.status not in ("ok", "optimal"):
        return {
            "scenario_id": scenario_id,
            "status": op_result.status,
            "objective": op_result.objective,
            "solver_time_s": op_result.solver_time_s,
            "season_hours": n_timesteps,
            "total_supply_mwh": 0.0,
            "total_demand_mwh": float(demand_mat.sum()),
            "max_hourly_balance_mwh": 0.0,
            "supply_by_source": {},
            "demand_by_zone": {z: float(demand_mat[:, zi].sum())
                               for zi, z in enumerate(zone_ids)},
            "hourly_balance": [],
            "demand": demand_mat.T.tolist(),
            "zone_ids": zone_ids,
            "timestep_labels": [str(t) for t in range(n_timesteps)],
            "flows": [],
            "comfort_violation_hours": 0,
            "energy_flow": None,
            "slack_report": op_result.slack_report,
            "diagnosis": asdict(
                diagnose_infeasible(
                    stage="operation",
                    conflict_hints=_infer_conflict_hints(op_result.slack_report),
                    detail=op_result.termination_condition or None,
                )
            ),
        }

    # --- Step 3: Extract hourly supply/demand balance ---
    n_t = len(list(op_model.T))

    # --- S11: 供热季系统能流聚合（energy_flow 数据契约）------------------
    # 模型侧逐时求和提取（solver.extract_energy_flow）→ 纯函数聚合
    # （analysis.energy_flow，守恒 = C2 季节总合）→ asdict 直通 schema。
    from thermanexus.analysis.energy_flow import (
        EnergyFlowInput,
        aggregate_energy_flow,
    )
    from thermanexus.optimization.solver import extract_energy_flow

    ef_input = extract_energy_flow(op_model, config)
    energy_flow = asdict(aggregate_energy_flow(EnergyFlowInput(**ef_input)))

    # Sum dispatch over zones per source per timestep
    supply_by_source = {i_str: [0.0] * n_t for i_str in src_ids}
    # 结果提取以 op_model 自己的集索引（I/Z 由 model_input_full.source_ids
    # 构建——注入路径下已被 replace 为 src_ids，两路径元素一致）。
    for i_str, i in zip(src_ids, op_model.I, strict=True):
        for _zi, z in enumerate(op_model.Z):
            for ti, t in enumerate(op_model.T):
                val = pyo.value(op_model.x_out[t, i, z])
                if val is not None:
                    supply_by_source[i_str][ti] += float(val)

    hourly_supply = [sum(supply_by_source[i][t] for i in src_ids) for t in range(n_t)]
    hourly_demand = [float(demand_mat[t, :].sum()) for t in range(n_t)]
    hourly_balance = [hourly_supply[t] - hourly_demand[t] for t in range(n_t)]
    max_hourly_balance = max(abs(b) for b in hourly_balance) if hourly_balance else 0.0

    total_supply = sum(hourly_supply)
    total_demand = sum(hourly_demand)

    # Supply totals per source [MWh over season]
    supply_totals = {i: sum(v) for i, v in supply_by_source.items() if sum(v) > 1e-3}
    demand_by_zone = {z: float(demand_mat[:, zi].sum())
                      for zi, z in enumerate(zone_ids)}

    # Flows for Sankey: source -> zone total MWh
    flows: list[dict[str, Any]] = []
    for i_str, i in zip(src_ids, op_model.I, strict=True):
        for zi, z in enumerate(op_model.Z):
            total_mwh = sum(
                float(pyo.value(op_model.x_out[t, i, z]) or 0.0)
                for t in op_model.T
            )
            if total_mwh > 1e-3:
                flows.append({"source": i_str, "target": z_ids_model[zi], "value": total_mwh})

    # Comfort violation hours (if indoor temp variable exists)
    # C7 季节感知口径（2026-08-10 Task 7 实测暴露）：约束侧已按制冷段切换
    # 冷却带（_comfort.py，同式 [sp ± Δ/2]），指标侧却仍用固定供暖带——
    # wuhan C7 修复后实测 86112 违规（制冷段 24-28°C 全被 18-22°C 带误计）。
    # 按 cooling_mask 逐时间步选带，与约束同源同式。
    comfort_violations = 0
    if hasattr(op_model, "x_T_indoor"):
        t_min = getattr(config.comfort, "T_min", 18.0)
        t_max = getattr(config.comfort, "T_max", 22.0)
        cooling_mask = getattr(model_input_full, "cooling_mask", None)
        half = 0.5 * (t_max - t_min)
        sp = float(getattr(_opt_cfg, "cooling_setpoint_c", 26.0))
        for _zi, z in enumerate(op_model.Z):
            for ti, t in enumerate(op_model.T):
                if (
                    cooling_mask is not None
                    and ti < len(cooling_mask)
                    and cooling_mask[ti] > 0.5
                ):
                    c_lo, c_hi = sp - half, sp + half
                else:
                    c_lo, c_hi = t_min, t_max
                val = pyo.value(op_model.x_T_indoor[t, z])
                if val is not None and (val < c_lo - 1e-6 or val > c_hi + 1e-6):
                    comfort_violations += 1

    result: dict[str, Any] = {
        "scenario_id": scenario_id,
        "status": op_result.status,
        "objective": op_result.objective,
        "solver_time_s": op_result.solver_time_s,
        "season_hours": n_timesteps,
        "total_supply_mwh": total_supply,
        "total_demand_mwh": total_demand,
        "max_hourly_balance_mwh": max_hourly_balance,
        "supply_by_source": supply_totals,
        "demand_by_zone": demand_by_zone,
        "hourly_balance": hourly_balance,
        "demand": demand_mat.T.tolist(),  # [zone][timestep]
        "zone_ids": zone_ids,
        "timestep_labels": [str(t) for t in range(n_timesteps)],
        "flows": flows,
        "comfort_violation_hours": comfort_violations,
        "slack_report": op_result.slack_report,
        # S11：供热季系统能流汇总（energy_flow 数据契约）
        "energy_flow": energy_flow,
        # S11：成本构成叠加——投资 LP 已在本管线求解（零额外求解）：
        # 管径 CAPEX / 泵耗年成本单列（SolveResult 直通，P2-19 口径）
        # 注入路径 inv_result 为 None——投资段成本（管径 CAPEX/泵耗）由
        # 调用方负责，回退 None（与 SolveResult 无字段时 None 语义一致）。
        "pipe_capex_cny": inv_result.pipe_capex_CNY if inv_result else None,
        "pump_cost_cny": inv_result.pump_cost_CNY if inv_result else None,
    }
    if return_model:
        # R1 实验 runner：逐时轨迹（x_out/x_soc/x_T_indoor）从模型提取。
        # 私有键——API response schema 不消费（Pydantic extra ignore）。
        result["_op_model"] = op_model
    return result
