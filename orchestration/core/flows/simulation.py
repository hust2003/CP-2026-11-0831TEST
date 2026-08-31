"""orchestration.core.flows.simulation —— 全季节仿真。

从 ``orchestration.core.planning`` 迁移的全季节仿真五阶段 pipeline：
``_map_dispatch_to_control_commands``、``run_full_season_simulation_pipeline``。
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import numpy as np
import pyomo.environ as pyo

from contracts import Observation, ScenarioModel, scenario_to_config
from orchestration.backends.thermasim import ThermasimBackend
from orchestration.core.assemble import shifted_weather_profile
from orchestration.core.flows._shared import (
    FullSeasonResult,
)
from thermanexus.data.paths import scenario_path
from thermanexus.data.weather import load_weather

__all__ = [
    "FullSeasonResult",
    "_map_dispatch_to_control_commands",
    "run_full_season_simulation_pipeline",
]


def _map_dispatch_to_control_commands(op_model: Any) -> list[Any]:
    """Map operation-LP dispatch to a thermasim ``ControlCommand`` sequence.

    Per-timestep mapping（design doc §3）:

    - **热源出力** :math:`P_{i,z}[t]` (``x_out[t, i, z]``) → per-zone 键
      ``"site_{zone}_{tech}"`` [MW]——thermasim 引擎按 ``site_id`` 逐站
      匹配（``HeatSourceModel`` 位于管网节点，不按 zone 聚合；聚合是 LP
      域的"生产决策"，管网决定"怎么流"）。逐 zone 传值与引擎实际接口
      一致（closed_loop.py 实证）。
    - **蓄冷净充放** :math:`x_{c,s,z}[t] - x_{d,s,z}[t]` → per-zone 键
      ``"cold_storage_{zone}"`` [MW]（引擎按 ``cold_storage_`` 前缀逐 zone
      路由，spec §4.4）。
    - **其它储能**（water_tank / thermochemical 等）→ zone 聚合净充放，
      键 = 储能 id ``s``（引擎按 ``store_id`` 路由 ``LayeredStorage``，
      design doc §3.2）。

    Returns
    -------
    list[ControlCommand]
        与 ``op_model.T`` 等长的命令序列（index = LP 时间步）。
    """
    from contracts import ControlCommand

    src_ids = [str(i) for i in op_model.I]
    sto_ids = [str(s) for s in op_model.S]
    zone_ids = [str(z) for z in op_model.Z]
    has_cold = "cold_storage" in sto_ids

    commands: list[ControlCommand] = []
    for ti, t in enumerate(op_model.T):
        # 热源：逐 zone 键 site_{zone}_{tech}，值 = x_out[t,i,z]（MW）。
        source_setpoints = {
            f"site_{z}_{i}": float(pyo.value(op_model.x_out[t, i, z]) or 0.0)
            for i in src_ids
            for z in zone_ids
        }
        # 储能：蓄冷逐 zone；其它储能 zone 聚合。
        storage_commands: dict[str, float] = {}
        for s in sto_ids:
            if has_cold and s == "cold_storage":
                for z in zone_ids:
                    charge = float(
                        pyo.value(op_model.x_charge[t, s, z]) or 0.0
                    )
                    discharge = float(
                        pyo.value(op_model.x_discharge[t, s, z]) or 0.0
                    )
                    storage_commands[f"cold_storage_{z}"] = charge - discharge
            else:
                # zone 聚合净充放（design doc §3.2 — 键 = store_id）。
                net = float(
                    sum(
                        (pyo.value(op_model.x_charge[t, s, z]) or 0.0)
                        - (pyo.value(op_model.x_discharge[t, s, z]) or 0.0)
                        for z in zone_ids
                    )
                )
                storage_commands[s] = net
        commands.append(
            ControlCommand(
                timestep=int(t),
                source_setpoints=source_setpoints,
                storage_commands=storage_commands,
            )
        )
    return commands


async def run_full_season_simulation_pipeline(
    scenario_id: str,
    *,
    dt_sim_min: int = 60,
) -> FullSeasonResult:
    """全季节闭环仿真单一入口（五阶段 pipeline，design doc §2）。

    ① 投资 LP（典型日 ~288h）→ ② 运行 LP（全季 ~3648h）——复用
    ``run_operation_pipeline(return_model=True)``；③ LP 调度 → thermasim
    ``ControlCommand`` 序列（``_map_dispatch_to_control_commands``）；
    ④ thermasim 全季连续驱动（``ThermasimBackend.step`` 循环，**不修改
    引擎**，仅编排层包装）；⑤ 后处理纯函数（过欠热 / 源荷匹配 / 经济）。

    运行 LP 非 optimal 时**短路**——返回 ``status != "ok"`` 的
    ``FullSeasonResult``（保留 ``lp_result`` 供诊断），不进物理段。

    Parameters
    ----------
    scenario_id : str
        场景 id（``data/derived/{id}/scenario.json``）。
    dt_sim_min : int
        thermasim 时间步长 [min]。默认 60（小时级，与 LP 时域对齐，
        design doc §4.2）。

    Returns
    -------
    FullSeasonResult
        五阶段统一输出（TypedDict，schema 映射留在路由层）。

    Raises
    ------
    FileNotFoundError
        场景 JSON 不存在（路由层映射 404）。
    """
    from orchestration.core.flows.operation import run_operation_pipeline
    from thermanexus.data.station_registry import resolve_weather_coords

    # -- 场景 + config -------------------------------------------------------
    path = scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found")
    scenario = ScenarioModel.model_validate(
        json.loads(path.read_text(encoding="utf-8"))
    )
    config = scenario_to_config(scenario)

    # -- ①② 投资 LP + 运行 LP（复用现有管线，同步段 → 线程池）-----------
    # 覆盖全季（含冷却段），~40-90s + 30-120s；不阻塞事件循环。
    lp_result = await asyncio.to_thread(
        run_operation_pipeline, scenario_id, return_model=True,
    )
    status = lp_result.get("status", "error")
    op_model = lp_result.get("_op_model")
    if status not in ("ok", "optimal") or op_model is None:
        # 短路：未加载解的模型不进物理段（T12 教训）。
        return {
            "scenario_id": scenario_id,
            "status": status,
            "season_hours": lp_result.get("season_hours", 0),
            "lp_result": lp_result,
            "trajectory": {},
            "oversupply": {},
            "source_load_matching": {},
            "supply_gap": {},
            "cost_breakdown": None,
            "lcoh_cny_per_mwh": None,
            "lp_solver_time_s": lp_result.get("solver_time_s", 0.0),
            "sim_wall_time_s": 0.0,
        }

    season_hours = int(lp_result["season_hours"])
    zone_ids_lp = [str(z) for z in op_model.Z]
    src_ids = [str(i) for i in op_model.I]
    n_t = len(list(op_model.T))

    # -- ③ LP 调度 → ControlCommand 序列 -----------------------------------
    commands = _map_dispatch_to_control_commands(op_model)
    assert len(commands) == n_t, (
        f"command length {len(commands)} != op timesteps {n_t}"
    )

    # -- ④ thermasim 全季驱动 ----------------------------------------------
    # 物化 derived（缺 → 现场求解投资 LP + 落盘；同步 → 线程池）。引擎无
    # derived 时会回退到单 default_boiler——多源 LP 场景物理错误，必须
    # 先物化（assemble_sim_spec 兜底语义）。
    # lazy import 避免循环依赖；经 ``planning`` 模块 lookup 调用，保证
    # ``patch("orchestration.core.planning._ensure_derived_with_solve")`` 生效（测试契约）。
    from orchestration.core import planning

    await asyncio.to_thread(planning._ensure_derived_with_solve, scenario, path)

    # 同源气象重载（op 管线不返回 weather；天气加载纯+确定性+有缓存）。
    _opt_cfg = getattr(config, "optimization", None)
    lat, lon = resolve_weather_coords(
        config.meta.station_id,
        center_lat=config.meta.center_lat,
        center_lon=config.meta.center_lon,
    )
    if getattr(_opt_cfg, "cooling_demand", False):
        weather = load_weather(
            lat=lat, lon=lon,
            year=getattr(config.temporal, "year", 2023),
            season_start=config.temporal.heating_season.start,
            season_end=config.temporal.heating_season.end,
            full_year=True,
        )
    else:
        weather = load_weather(
            lat=lat, lon=lon,
            year=getattr(config.temporal, "year", 2023),
            season_start=config.temporal.heating_season.start,
            season_end=config.temporal.heating_season.end,
        )

    # shifted 天气对齐 warm_up(72) + 主循环 idx 72..(72+T-1)（assemble.py
    # 共享辅助，前置 72h 取季节末尾 + T 小时窗口段）。
    weather_profile = shifted_weather_profile(
        weather, window=season_hours, window_start=0,
    )

    # 供热窗口：观测 = 采暖子集均值（LP 供热模型同源同集，spec §5.2）；
    # 初始 T_indoor 钉舒适带中点（运营状态起步，非自由漂移）。
    t_min = float(config.comfort.T_min)
    t_max = float(config.comfort.T_max)
    backend = ThermasimBackend(dt_min=dt_sim_min)
    await backend.init(
        city=scenario.meta.name,
        scenario_id=scenario_id,
        weather_profile=weather_profile,
        pin_t_indoor_setpoint=0.5 * (t_min + t_max),
        observation_subset="heated",
    )

    # 全季连续 step 循环（编排层包装，**不修改引擎**；引擎状态跨步持续）。
    t_wall = time.perf_counter()
    observations: list[Observation] = []
    for cmd in commands:
        obs = await backend.step(cmd)
        observations.append(obs)
    sim_wall_time_s = time.perf_counter() - t_wall

    # -- ⑤ 后处理（纯函数，零 Pyomo）---------------------------------------
    # 轨迹提取（Observation → {quantity: {id: [T]}}）。
    trajectory: dict[str, dict[str, list[float]]] = {}
    t_indoor_by_zone: dict[str, list[float]] = {z: [] for z in zone_ids_lp}
    source_out_map: dict[str, list[float]] = {
        f"site_{z}_{i}": [] for i in src_ids for z in zone_ids_lp
    }
    storage_soc_map: dict[str, list[float]] = {}
    for obs in observations:
        for z in zone_ids_lp:
            t_indoor_by_zone[z].append(
                float(obs.zone_indoor_temps.get(z, float("nan")))
            )
        # 热源实际出力：node_temperatures 不含出力，以 LP 计划 setpoint 占位
        # （引擎 Observation 未暴露逐源实际出力；物理供热量从供回温差/流量
        #  反算需管网后处理，此处保留 site 键 namespace，值置 0）。
        for site_key in source_out_map:
            source_out_map[site_key].append(0.0)
        for k, v in obs.storage_soc.items():
            storage_soc_map.setdefault(k, []).append(float(v))
    trajectory = {
        "T_indoor": t_indoor_by_zone,
        "source_setpoints": source_out_map,
        "storage_soc": storage_soc_map,
    }

    # 过欠热统计（后验校验带 18-24°C，非 LP C7 约束带）。
    from thermanexus.analysis.oversupply import zone_summary

    oversupply = zone_summary(
        zone_temps=t_indoor_by_zone, t_upper=24.0, t_lower=18.0,
    )

    # 源荷匹配：逐源逐时出力（zone 聚合 flat shape，匹配 analysis 契约）。
    from thermanexus.analysis.matching import source_load_matching

    dispatch_flat: dict[str, list[float]] = {}
    for i in src_ids:
        dispatch_flat[i] = [
            float(
                sum(
                    (pyo.value(op_model.x_out[t, i, z]) or 0.0)
                    for z in zone_ids_lp
                )
            )
            for t in op_model.T
        ]
    demand_arr = np.array(lp_result["demand"])  # [zone][timestep]
    if demand_arr.ndim == 2:
        demand_for_matching: np.ndarray = demand_arr.T  # → [timestep, zone]
    else:
        demand_for_matching = demand_arr
    source_load_matching = source_load_matching(
        dispatch=dispatch_flat,
        demand=demand_for_matching,
        source_ids=src_ids,
        zone_ids=zone_ids_lp,
    )

    # 过供热/欠供热 MWh（LP 域 MW 逐时供需）。
    from thermanexus.analysis.supply_gap import over_under_supply_mwh

    hourly_supply = np.array(
        [sum(dispatch_flat[i][t] for i in src_ids) for t in range(n_t)]
    )
    hourly_demand = np.array(
        [float(demand_for_matching[t, :].sum()) for t in range(n_t)]
        if demand_for_matching.ndim == 2
        else [float(demand_for_matching[t]) for t in range(n_t)]
    )
    supply_gap = over_under_supply_mwh(hourly_supply, hourly_demand)

    # 经济指标（缺输入字段时回退 None，不抛）。
    from thermanexus.analysis.economics import (
        cost_breakdown,
        levelized_cost_of_heat,
    )

    cost_breakdown_result: dict[str, float] | None = None
    lcoh: float | None = None
    try:
        lcoh = levelized_cost_of_heat(
            {
                "total_cost": lp_result.get("objective", 0.0),
                "total_heat_delivered_mwh": lp_result.get(
                    "total_supply_mwh", 0.0
                ),
            },
            config,
        )
    except Exception:
        # total_supply_mwh=0 或缺失 → ValueError，回退 None。
        lcoh = None
    try:
        cb = cost_breakdown(lp_result, config)
        cost_breakdown_result = {
            "capex": cb.capex,
            "fuel": cb.fuel,
            "electricity": cb.electricity,
            "carbon": cb.carbon,
            "total": cb.total,
        }
    except Exception:
        # op 管线输出缺 capex_annual/fuel_cost/electricity_cost/carbon_cost
        # → KeyError，回退 None（TypedDict 允许）。
        cost_breakdown_result = None

    return {
        "scenario_id": scenario_id,
        "status": status,
        "season_hours": season_hours,
        "lp_result": lp_result,
        "trajectory": trajectory,
        "oversupply": oversupply,
        "source_load_matching": source_load_matching,
        "supply_gap": supply_gap,
        "cost_breakdown": cost_breakdown_result,
        "lcoh_cny_per_mwh": lcoh,
        "lp_solver_time_s": lp_result.get("solver_time_s", 0.0),
        "sim_wall_time_s": sim_wall_time_s,
    }
