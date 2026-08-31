"""orchestration.assemble — 闭环装配：同源气象 + derived 物化。

职责（spec §3/§4/§5）：把 scenario + LP 结果装配成可仿真的闭环输入。
零 HTTP（SimulatorBackend 由 api/ 注入闭环循环）。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from contracts import (
    ModelInput,
    ScenarioModel,
    TechnoEconomicConfig,
    WeatherProfile,
    load_techno_economic,
)
from contracts.scenario import HeatSourceSite
from thermanexus.forge.derived_writer import write_derived

logger = logging.getLogger(__name__)

__all__ = [
    "ClosedLoopInputs",
    "assemble_closed_loop_inputs",
    "ensure_derived",
    "load_techno_economic",
    "materialize_derived",
    "shifted_weather_profile",
]

# LP 结果容量单位防御上限（评审 P1-3）：2026-08-05 实证 LP 域 = MW——
# 真实场景单站峰值 < 1e5 为正常；若峰值 ≥ 1e5，视为单位已漂移成 kW
# （×1000 泄漏），拒绝物化避免 1000× 错误。常量名保留（阈值语义不变）。
_LP_UNIT_GUARD_KW = 1e5

_DERIVED_FILES = ("sources.json", "pipes.json", "storage.json", "network.json")


def _assert_mw_domain(capacities_mw: dict[str, dict[str, float]]) -> None:
    """防御断言：LP 域 MW 下单站峰值 < 1e5 为正常；≥1e5 视为 kW 泄漏拒绝。"""
    peak = max(
        (v for zones in capacities_mw.values() for v in zones.values()),
        default=0.0,
    )
    if peak >= _LP_UNIT_GUARD_KW:
        raise ValueError(
            f"LP capacities 峰值 {peak} 超 MW 域上限 {_LP_UNIT_GUARD_KW}"
            "——疑似 kW 泄漏（×1000，spec §4 单位一致性）"
        )


def materialize_derived(
    scenario: ScenarioModel,
    capacities_mw: dict[str, dict[str, float]],
    out_dir: str | Path,
    catalogue: TechnoEconomicConfig | None = None,
) -> Path:
    """LP 结果 + scenario → derived 四 JSON（spec §5 三步）。

    Parameters
    ----------
    scenario : ScenarioModel
        规划场景（heat_source_sites 可为空——站点由 LP 结果物化）。
    capacities_mw : dict
        LP 投资解容量 ``{tech: {zone: MW}}``（results/investment_*.json，
        LP 域 = MW，直接使用不换算——2026-08-05 实证）。
    out_dir : path
        ``data/derived/{scenario_id}/`` 目录。
    catalogue : TechnoEconomicConfig or None
        技术目录默认值，透传给 ``write_derived``。

    Returns
    -------
    Path
        写入目录。
    """
    _assert_mw_domain(capacities_mw)

    # ① sites 物化 + 容量重组 {site_id: capacity_MW}（LP 域 MW → MW，直接）
    sites: list[HeatSourceSite] = []
    site_capacities: dict[str, float] = {}
    for tech, zones in capacities_mw.items():
        for zone, cap_mw in zones.items():
            if cap_mw <= 0:
                continue
            site_id = f"site_{zone}_{tech}"
            sites.append(
                HeatSourceSite(
                    id=site_id,
                    name=f"{tech} 站 {zone}",
                    technology=tech,
                    max_capacity_mw=cap_mw,
                )
            )
            site_capacities[site_id] = cap_mw

    # ② scenario 副本（heat_source_sites 物化；管道/网络取既有值）
    scenario_copy = scenario.model_copy(
        update={
            "spatial": scenario.spatial.model_copy(
                update={"heat_source_sites": sites}
            )
        }
    )

    # ③ 写盘（write_derived 内部 scenario_to_derived 的 sites 遍历照常工作）
    return write_derived(
        scenario_copy, site_capacities, out_dir, catalogue=catalogue
    )


def _load_investment_capacities(
    results_dir: Path, scenario_id: str
) -> dict[str, dict[str, float]] | None:
    """读取投资解容量（``results/investment_{id}.json`` 的 ``capacities`` 字段）。

    ``ensure_derived``（物化）与 planning（MPC 容量注入）共用同一读取——
    文件缺失 / JSON 损坏 / 缺 ``capacities`` 字段 → None（调用方决定语义：
    planning 回退无界 1e9，``ensure_derived`` 显式报错）。损坏文件不向上
    抛 JSONDecodeError（评审 Minor：损坏结果不 500 路由）。

    Parameters
    ----------
    results_dir : Path
        ``data/derived/{scenario_id}/results/`` 目录。
    scenario_id : str
        场景 id（文件名 ``investment_{id}.json``）。

    Returns
    -------
    dict or None
        ``{source: {zone: MW}}``；文件缺失 / 损坏 / 无字段 → None。
    """
    inv_json = results_dir / f"investment_{scenario_id}.json"
    if not inv_json.is_file():
        return None
    try:
        raw = json.loads(inv_json.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        logger.warning(
            "投资解结果读取失败（JSON 损坏或不可读，容量注入跳过）: %s",
            inv_json,
        )
        return None
    capacities: dict[str, dict[str, float]] | None = raw.get("capacities")
    if not capacities:
        logger.warning(
            "投资解结果缺 capacities 字段（容量注入跳过）: %s", inv_json
        )
        return None
    return capacities


def ensure_derived(scenario: ScenarioModel, derived_dir: Path) -> None:
    """懒物化（spec §5 触发）：四 JSON 任一缺失 → LP 结果 + scenario 写盘。

    ``thermasim.data.derived.load_derived`` 对缺失文件静默兜底——只查一个
    文件会静默退化为 default_design 单锅炉，故四 JSON 任一缺失即物化。

    Parameters
    ----------
    scenario : ScenarioModel
        规划场景。
    derived_dir : Path
        ``data/derived/{scenario_id}/`` 目录。

    Raises
    ------
    FileNotFoundError
        缺少 ``results/investment_{id}.json``（需先跑 /optimize）。
    ValueError
        results 无 ``capacities`` 字段（含 JSON 损坏——调用方严格语义）。
    """
    if all((derived_dir / f).is_file() for f in _DERIVED_FILES):
        return
    results_dir = derived_dir / "results"
    results_file = results_dir / f"investment_{scenario.meta.id}.json"
    if not results_file.is_file():
        raise FileNotFoundError(
            f"缺少 LP 投资解 {results_file}——请先运行 /optimize 生成"
        )
    capacities_mw = _load_investment_capacities(results_dir, scenario.meta.id)
    if not capacities_mw:
        raise ValueError(f"{results_file} 无 capacities 字段")
    materialize_derived(scenario, capacities_mw, derived_dir)


def _cooling_window_start(
    demand: np.ndarray,
    cooling_mask: np.ndarray | None,
    window_hours: int,
) -> int | None:
    """峰值制冷周起点——制冷段内 max ``window_hours`` 块需求（逐区之和）的首小时。

    制冷段内滑动 ``window_hours`` 窗口取和最大者（平局取最早起点）；块必须
    完全落在制冷段内（``s + window_hours - 1 <= 段末``）。None = 无制冷段
    （mask 缺失或全 0）或段长不足一个窗口——调用方回退供热语义 / 显式报错。

    Parameters
    ----------
    demand : np.ndarray
        逐时逐区需求 [T, Z]。
    cooling_mask : np.ndarray or None
        [T] 制冷段时间步掩码（1 = 制冷段）。None → 返回 None。
    window_hours : int
        窗口长度（小时）——MPC 请求步数封顶值。

    Returns
    -------
    int or None
        峰值块起点（全季节小时索引），无制冷段返回 None。
    """
    if cooling_mask is None or cooling_mask.sum() <= 0:
        return None
    n_z = max(demand.shape[1], 1)
    demand_sum = demand.sum(axis=1)
    best_start: int | None = None
    best_load = -1.0
    cooling_hours = np.flatnonzero(cooling_mask > 0)
    for s in cooling_hours:
        if s + window_hours - 1 > cooling_hours[-1]:
            break
        # 归一化除以 n_z 是为跨区可比（不同区数场景需求量级不同）
        load = float(demand_sum[s : s + window_hours].sum() / n_z)
        if load > best_load:
            best_load = load
            best_start = int(s)
    return best_start


def _resolve_cooling_window(
    model_input: ModelInput,
    n_steps: int,
    total_horizon: int,
    horizon: int,
) -> tuple[int, int]:
    """冷却窗口解析——峰值制冷周起点 + 尾部收缩后的窗口步数。

    评审 Minor 修复（2026-08-10）：
    1. 错误归因——``_cooling_window_start`` 返回 None 有两种原因（mask
       缺失/全 0，以及制冷段短于窗口），旧实现一律报"掩码缺失"；本函数
       先单独判 mask（None 或全 0 → "掩码缺失"），其余 None → 长度信息。
    2. 尾部越界——偏移后 ``window_start + n_capped - 1 + horizon`` 可能
       超过总时序 T（制冷段延伸到序列末尾），``slice_time`` 静默截断 →
       尾部切片长度不足喂固定宽度 TFT/ONNX；本函数在 offset 后收缩窗口
       （``n_window = min(n_capped, total_horizon - window_start - horizon)``）。

    Parameters
    ----------
    model_input : ModelInput
        全时序模型输入（``cooling_mask`` 与 ``demand`` 必需）。
    n_steps : int
        请求的仿真步数（会按季节长度封顶）。
    total_horizon : int
        总时序长度 T（``model_input.n_timesteps``）。
    horizon : int
        MPC 控制时域（切片长度）。

    Returns
    -------
    tuple[int, int]
        ``(window_start, n_window)``——峰值制冷周起点（全季节小时索引）与
        尾部收缩后的窗口步数（调用方用它构造 slices 与 weather_profile）。

    Raises
    ------
    ValueError
        制冷段掩码缺失或全 0（"掩码缺失"）；制冷段长度短于窗口（带长度
        信息）；峰值周越出总时序——收缩后无可用步。
    """
    cooling_mask = model_input.cooling_mask
    if cooling_mask is None or int(cooling_mask.sum()) <= 0:
        raise ValueError("制冷段掩码缺失——冷却窗口无法定位峰值制冷周")
    # n_capped 与调用方 heating 路径同式（保持既有封顶逻辑不动）
    n_capped = min(n_steps, max(total_horizon - horizon, 0))
    if n_capped <= 0:
        n_capped = min(n_steps, total_horizon)
    ws = _cooling_window_start(model_input.demand, cooling_mask, n_capped)
    if ws is None:
        raise ValueError(
            f"制冷段长度 {int(cooling_mask.sum())} < 窗口 {n_capped}"
            "——冷却窗口无法定位峰值制冷周"
        )
    # 偏移后尾部收缩（制冷段延伸到序列末尾时 slice_time 会静默截断）
    n_window = min(n_capped, total_horizon - ws - horizon)
    if n_window <= 0:
        raise ValueError(
            "峰值制冷周不可用——窗口越出总时序，收缩后无可用步"
        )
    return ws, n_window


def shifted_weather_profile(
    weather: Any, window: int, window_start: int = 0,
) -> WeatherProfile:
    """构造 ThermaSim init 天气——前置 72h 预热段 + 窗口期对齐。

    引擎 warm-up 72h 消费 weather idx 0..71，之后命令步 ti 读 idx 72+ti
    （engine._timestep 每步 +1，天气按 min(_timestep, T-1) 索引）。
    前置段取季节末尾 72h（热惯性初始化合理），窗口段取 ``window_start`` 起
    window 小时 → 命令 ti 对应天气小时 window_start + ti，与 LP 基线时间线
    一致。``window_start`` 默认 0（季节开头）；/validate 审查 F7（2026-08-08）
    传冬季 medoid 周起点，使带内率测量落在代表时段（季初过渡季白昼需求≈0，
    测量无代表性）。

    （2026-08-04 从 thermanexus/api/routes/validate.py 迁移共享。）

    Parameters
    ----------
    weather : WeatherData
        全季节天气（T_out/GHI/wind_speed 列表）。
    window : int
        仿真窗口小时数。
    window_start : int
        窗口起点（全季节小时索引，对齐 LP 基线时间线）。默认 0 = 季节开头。

    Returns
    -------
    WeatherProfile
        timesteps = 72 + window 的天气（前置段 + 窗口段）。
    """
    prepend = 72
    t_out = list(weather.T_out)
    ghi = list(weather.GHI)
    wind = list(weather.wind_speed)
    # 显式 alias 构造：mypy（pydantic 2.13 内置集成）只认 TAmbient=/GHI=
    return WeatherProfile(
        timesteps=list(range(prepend + window)),
        TAmbient=(
            t_out[-prepend:] + t_out[window_start:window_start + window]
        ),
        GHI=(ghi[-prepend:] + ghi[window_start:window_start + window]),
        wind_speed=(
            wind[-prepend:] + wind[window_start:window_start + window]
        ),
    )


@dataclass
class ClosedLoopInputs:
    """MPC 闭环装配输入（同源气象，spec §3）。"""

    config: Any
    model_inputs: list[Any]                  # 每步 horizon 切片（MPC step 输入）
    zone_ids: list[str]
    storage_ids: list[str]
    weather_profile: WeatherProfile          # thermasim init（72h 前置 + 窗口）
    n_steps_capped: int                      # 实际仿真步数（封顶后）
    horizon: int
    t_min: float
    t_max: float
    t_out_recent: list[float]                # TFT 过去窗口（全季前 72h，独立于切片）
    weather: Any | None = None               # 全季天气（oracle 预报源；测试 stand-in 缺省 None）
    window_start: int = 0                    # 窗口起点（绝对季节小时索引，oracle fetch 用）
    window: str = "heating"                  # 窗口类型（cooling → 初始 T 钉设定点）


def assemble_closed_loop_inputs(
    scenario_id: str,
    n_steps: int,
    horizon: int = 48,
    past_window: int = 72,
    window: str = "heating",
) -> ClosedLoopInputs:
    """同源气象装配：load_weather → demand → ModelInput → 切片 + WeatherProfile。

    一份真实气象同时驱动 MPC 侧（demand/ModelInput）与 thermasim 侧
    （WeatherProfile + 72h 预热）——控制变量成立（spec §3 决策 4）。

    ``window="cooling"`` 时走全供暖年路径（spec 2026-08-10-mpc-cooling-window）：
    ``load_weather(full_year=True)``（8760h）+ ``generate_annual_demand``
    （供热段 + 制冷段需求，COP 已折算）→ 制冷段内定位峰值制冷周（168h 块
    max 和，``_cooling_window_start``）→ 切片与天气前置段按周起点偏移——
    与运行 LP 全时序时间线对齐。

    Parameters
    ----------
    scenario_id : str
        场景 id（data/derived/{id}/scenario.json）。
    n_steps : int
        请求的仿真步数（会按季节长度封顶）。
    horizon : int
        MPC 控制时域（切片长度），默认 48。
    past_window : int
        TFT 过去窗口（``t_out_recent`` 长度，全季前 N 小时），默认 72——
        评审 Minor-3：与 ``_mpc_windows()[0]`` 对齐，消除 72 魔数。
    window : str
        "heating"（默认，供热季切片，现状语义）或 "cooling"（全供暖年 +
        峰值制冷周偏移）。

    Returns
    -------
    ClosedLoopInputs
        闭环装配输入。

    Raises
    ------
    FileNotFoundError
        场景 JSON 不存在。
    ValueError
        ``window="cooling"`` 但场景 ``optimization.cooling_demand`` 为 False
        （无制冷段），或峰值制冷周无法定位（掩码缺失/全 0、制冷段短于
        窗口、越出总时序——见 ``_resolve_cooling_window``）。
    """
    from contracts import scenario_to_config
    from thermanexus.data.demand import generate_demand_profiles
    from thermanexus.data.paths import scenario_path
    from thermanexus.data.pipeline import assemble_model_input
    from thermanexus.data.station_registry import resolve_weather_coords
    from thermanexus.data.weather import load_weather, orientation_irradiance

    path = scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found")

    scenario = ScenarioModel.model_validate(
        json.loads(path.read_text(encoding="utf-8"))
    )
    tech_econ = load_techno_economic()
    config = scenario_to_config(scenario, tech_econ)

    lat, lon = resolve_weather_coords(
        config.meta.station_id,
        center_lat=config.meta.center_lat,
        center_lon=config.meta.center_lon,
    )

    # 气象/需求装配：heating = 供热季切片（现状语义）；cooling = 全供暖年
    # （层 2 时间扩展 2026-08-09，与 run_operation_pipeline 全时序路径同源）。
    # load_weather 两分支仅 full_year 参数不同——合并为单次调用（评审 Minor）。
    _opt_cfg = getattr(config, "optimization", None)
    if window == "cooling" and not getattr(_opt_cfg, "cooling_demand", False):
        raise ValueError(
            f"window='cooling' 但场景 {scenario_id} 无 cooling_demand"
        )
    weather = load_weather(
        lat=lat,
        lon=lon,
        year=getattr(config.temporal, "year", 2023),
        season_start=config.temporal.heating_season.start,
        season_end=config.temporal.heating_season.end,
        full_year=(window == "cooling"),
    )
    if window == "cooling":
        from thermanexus.data.demand import generate_annual_demand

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
            # 2026-08-15 制冷闭环 b1：zone 聚合 ACH/SHGC 覆盖 archetype
            # （LP 与 sim 逐栋 2R1C 同源数据；None → 回退，旧场景零影响）
            building_stats=config.building_stats,
        )
    else:
        demand_dict = generate_demand_profiles(
            zones=config.spatial.zones,
            T_out=weather.T_out,
            I_solar=weather.GHI,
            T_indoor=config.comfort.T_max,
            # 2026-08-16 P1-1 供热口径：采暖集 zone 聚合覆盖 archetype
            # （LP 供热需求与 sim 采暖子集同源同集；None → 回退，旧场景
            # 零影响）。旧实现供热分支不传——LP 需求与 sim 逐栋物理脱节
            # （供热闭环零分派/过热根因之一）。
            building_stats=config.building_stats,
        )
    # 制冷段时间步掩码（批次 0.1.41）——溴化锂时段门控 + C7 制冷带的数据源。
    # 冷却窗口必需：_resolve_cooling_window 依赖 mask 定位峰值制冷周。
    # 构造与 run_operation_pipeline 的 _full_mask 同式（共享辅助
    # cooling_hour_mask——层 1 拼接索引约定：demand_dict 键 0..n_heat-1
    # 供热、n_heat 起制冷，段归属按 in_heating_season 掩码计数）；
    # 供热窗口维持 None（无掩码 → 门控不激活，供热段 MPC 旧语义零回归——
    # 溴化锂供热窗口自由出力问题属后续批次，不在本窗口验收范围）。
    _cooling_mask = None
    if window == "cooling":
        from thermanexus.data.weather import cooling_hour_mask

        _cooling_mask = cooling_hour_mask(
            weather.timestamps,
            config.temporal.heating_season.start,
            config.temporal.heating_season.end,
            len(weather.T_out),
        )
    model_input = assemble_model_input(
        config, weather, demand_dict, None, cooling_mask=_cooling_mask
    )

    total_horizon = model_input.n_timesteps
    n_capped = min(n_steps, max(total_horizon - horizon, 0))
    if n_capped <= 0:
        n_capped = min(n_steps, total_horizon)
    # 切片起点：cooling 定位峰值制冷周（制冷段内 max n_capped 块需求起点），
    # 切片与 WeatherProfile 窗口段同源偏移（与运行 LP 全时序时间线对齐）。
    # cooling 额外做尾部收缩（峰值周越出总时序时 slice_time 静默截断）；
    # heating 恒 n_window == n_capped（现状语义不变）。
    window_start = 0
    n_window = n_capped
    if window == "cooling":
        window_start, n_window = _resolve_cooling_window(
            model_input, n_steps, total_horizon, horizon
        )
    model_inputs = [
        model_input.slice_time(t, t + horizon)
        for t in range(window_start, window_start + n_window)
    ]

    return ClosedLoopInputs(
        config=config,
        model_inputs=model_inputs,
        zone_ids=[z.id for z in config.spatial.zones],
        storage_ids=list(config.technologies.storage.keys()),
        weather_profile=shifted_weather_profile(
            weather, n_window, window_start=window_start
        ),
        n_steps_capped=n_window,
        horizon=horizon,
        # 季节感知舒适带（C7 同式，2026-08-10）：冷却窗口 t_min/t_max 取
        # 冷却设定点带 [sp ± Δ/2]（wuhan 26±2 → [24,28]）——planning 的
        # comfort_violation_count 指标按此口径统计；供热窗口维持供暖带。
        t_min=(
            float(getattr(_opt_cfg, "cooling_setpoint_c", 26.0))
            - 0.5 * (config.comfort.T_max - config.comfort.T_min)
            if window == "cooling"
            else float(config.comfort.T_min)
        ),
        t_max=(
            float(getattr(_opt_cfg, "cooling_setpoint_c", 26.0))
            + 0.5 * (config.comfort.T_max - config.comfort.T_min)
            if window == "cooling"
            else float(config.comfort.T_max)
        ),
        # TFT 过去窗口：全季前 past_window 小时（weather 独立于切片，
        # n_capped=0 时仍满长度）
        t_out_recent=list(weather.T_out[:past_window]),
        weather=weather,
        window_start=window_start,
        window=window,
    )
