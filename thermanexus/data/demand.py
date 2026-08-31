"""热需求生成 — 1R1C 稳态逐时逐区热需求。

调用 physics.Building1R1C 进行逐建筑热平衡计算。
输出格式：扁平 dict {(t_idx, zone_id): demand_kw}——供
demand_source.py 和 pipeline.py 消费。

南方间歇供暖 setback
---------------------
夏热冬冷地区供暖具有强间歇性（赛题场景三）：夜间/无人时段降低室内
设定温度（setback）。``generate_demand_profiles(..., southern_setback=True)``
对 ``southern_residential``/``southern_commercial`` 原型生成逐时
``T_indoor`` 数组——夜间 22:00–06:00 设定值下调 ``setback_delta_c``
（默认 3°C，时段与降幅均可参数化）。非南方原型不受影响。

口径说明（重要）：
- **setback 只作用于需求生成侧（规划需求估算）**，C7 舒适度硬约束
  （T ∈ [18, 22]°C，optimization/constraints 层）保持不变。
- 本模块为 **稳态原型近似，无热惰性**——夜间降设定值立即反映为
  需求下降，不模拟降温/再加热的延迟过程。
- 现有 ``_ARCHETYPE_SCHEDULES`` 无周末/工作日维度，setback 逐日
  一致生效；非采暖日（T_out ≥ 设定值）需求已被 ``net_heat_demand``
  夹取为零，setback 自然不起作用。

References
----------
A1 — 1R1C building model (five-flux heat balance)
A2 — building archetype parameters (ARCHETYPES)
A5 — orientation decomposition (I_solar_ori parameter)
"""

from __future__ import annotations

import dataclasses
from typing import Any

import numpy as np

from contracts import BuildingStats, ZoneConfig, occupancy_curve
from thermanexus.physics.building import ARCHETYPES, Building1R1C

# Hourly occupancy/equipment schedule by archetype (dimensionless, [0, 1]).
# Each list is 24 values indexed by hour-of-day (0–23).  The schedule
# modulates the base 1R1C demand to reflect occupancy-driven internal-
# gain and ventilation patterns: lower values → less internal gain →
# higher net heating demand (and vice-versa).
#
# Profiles are illustrative placeholders; calibrate against SCADA data
# via ``thermanexus.data.calibration`` for production use.
_ARCHETYPE_SCHEDULES: dict[str, list[float]] = {
    # Residential — morning (7–9) + evening (18–22) peaks, night setback.
    "residential_heavy": [
        0.3, 0.3, 0.3, 0.3, 0.3, 0.4, 0.7, 0.9, 0.7, 0.4, 0.3, 0.3,
        0.3, 0.3, 0.3, 0.3, 0.4, 0.6, 0.8, 0.9, 0.9, 0.7, 0.5, 0.3,
    ],
    "residential_light": [
        0.3, 0.3, 0.3, 0.3, 0.3, 0.4, 0.7, 0.9, 0.7, 0.4, 0.3, 0.3,
        0.3, 0.3, 0.3, 0.3, 0.4, 0.6, 0.8, 0.9, 0.9, 0.7, 0.5, 0.3,
    ],
    # Southern residential — similar double-peak, slightly higher daytime.
    "southern_residential": [
        0.3, 0.3, 0.3, 0.3, 0.3, 0.4, 0.6, 0.8, 0.6, 0.4, 0.4, 0.4,
        0.4, 0.4, 0.4, 0.4, 0.5, 0.7, 0.8, 0.9, 0.9, 0.7, 0.5, 0.3,
    ],
    # Commercial — occupied 8:00–20:00, unoccupied at night.
    "commercial": [
        0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.2, 0.5, 0.8, 0.9, 0.9, 0.9,
        0.9, 0.9, 0.9, 0.9, 0.8, 0.6, 0.4, 0.2, 0.1, 0.1, 0.1, 0.1,
    ],
    # Southern commercial — similar to commercial, slightly later start.
    "southern_commercial": [
        0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.2, 0.5, 0.8, 0.9, 0.9, 0.9,
        0.9, 0.9, 0.9, 0.9, 0.8, 0.6, 0.4, 0.2, 0.1, 0.1, 0.1, 0.1,
    ],
    # Industrial — relatively flat (continuous process), slight daytime bump.
    "industrial": [
        0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.6, 0.7, 0.8, 0.8, 0.8, 0.8,
        0.8, 0.8, 0.8, 0.8, 0.7, 0.6, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5,
    ],
}


def _zone_cooling_ach_shgc(
    building_stats: BuildingStats | None,
    zone_id: str,
) -> tuple[float | None, float | None]:
    """zone 聚合 ACH/SHGC（冷却分支 archetype 覆盖，2026-08-15 b1）。

    数据源：composer meta building_stats（面积加权 Σ(v_i·floor_i)/Σfloor_i，
    制冷能力建筑集 commercial/public/industrial——与 sim 逐栋 2R1C 同源）。
    None 语义：无 building_stats / zone 缺键 / 聚合值为 None（zone 无制冷
    能力建筑）→ 返回 ``(None, None)``——调用方回退 archetype 值，旧场景
    （无 building_stats 块）零影响、采暖路径位级不变。
    """
    if building_stats is None:
        return None, None
    key = f"zone_{zone_id}"
    return (
        building_stats.ach_floor_area_weighted.get(key),
        building_stats.shgc_floor_area_weighted.get(key),
    )


def _zone_heating_ach_shgc(
    building_stats: BuildingStats | None,
    zone_id: str,
) -> tuple[float | None, float | None]:
    """zone 聚合 ACH/SHGC（**采暖集**——2026-08-16 P1-1 供热口径）。

    数据源：composer meta building_stats ``*_heated`` 键（is_heated 面积
    加权——与 sim 采暖子集 emitter_UA > 0 同源同集）。None 语义同冷却集：
    无 building_stats / zone 缺键 / 聚合值为 None → ``(None, None)``——
    调用方回退 archetype 值，旧场景（无 building_stats 块）零影响。
    """
    if building_stats is None:
        return None, None
    key = f"zone_{zone_id}"
    return (
        building_stats.ach_floor_area_weighted_heated.get(key),
        building_stats.shgc_floor_area_weighted_heated.get(key),
    )


def _zone_heating_geometry(
    building_stats: BuildingStats | None,
    zone_id: str,
) -> tuple[float | None, float | None, float | None, float | None]:
    """zone 聚合几何/内热/U_wall（**采暖集**——2026-08-16 P1-1 供热口径）。

    同 ``_zone_heating_ach_shgc`` 同数据源同 None 语义（``*_heated`` 键；
    几何已按 ``height_m ≤ 3.0 且 n_floors > 1 → 总高 = 3.0 × n_floors``
    还原多层——与 sim envelope_to_rc 同规则）。U_wall 面积加权——供热需求
    是 loss−gain 两个大数之差，U 残差（archetype 0.5-1.0 vs 逐栋 0.44）
    被放大数倍（供热闭环过供根因）。
    """
    if building_stats is None:
        return None, None, None, None
    key = f"zone_{zone_id}"
    return (
        building_stats.volume_floor_area_ratio_heated.get(key),
        building_stats.envelope_floor_area_ratio_heated.get(key),
        building_stats.internal_gains_W_per_m2_heated.get(key),
        building_stats.u_wall_floor_area_weighted_heated.get(key),
    )


def _heating_override_params(
    params: Any,
    *,
    ach: float | None,
    shgc: float | None,
    vol_ratio: float | None,
    env_ratio: float | None,
    int_gains: float | None,
    u_wall: float | None = None,
) -> Any:
    """供热分支 archetype 覆盖（2026-08-16 P1-1）：采暖集 zone 聚合值替换
    archetype 参数（``dataclasses.replace``，仅供热路径调用——与冷却分支
    ``_cooling_override_params`` 同模式同换算：比值 × archetype
    floor_area_m2 得单栋等价几何）。与冷却分支的差异：**无条件覆盖**
    （zone 聚合是逐栋真实数据的面积加权，LP 供热需求须与 sim 采暖子集
    同口径，方向无关——冷却分支的"聚合 < archetype 才覆盖"是制冷校准
    的实证特例，供热无此特例）。
    """
    return dataclasses.replace(
        params,
        ach_total=ach if ach is not None else params.ach_total,
        shgc=shgc if shgc is not None else params.shgc,
        volume_m3=(
            vol_ratio * params.floor_area_m2
            if vol_ratio is not None
            else params.volume_m3
        ),
        envelope_area_m2=(
            env_ratio * params.floor_area_m2
            if env_ratio is not None
            else params.envelope_area_m2
        ),
        internal_gains_W_per_m2=(
            int_gains
            if int_gains is not None
            else params.internal_gains_W_per_m2
        ),
        U_wall_W_per_m2K=(
            u_wall
            if u_wall is not None
            else params.U_wall_W_per_m2K
        ),
    )


def _zone_cooling_geometry(
    building_stats: BuildingStats | None,
    zone_id: str,
) -> tuple[float | None, float | None, float | None]:
    """zone 聚合几何/内热（冷却分支 archetype 覆盖，2026-08-15 b1 收官）。

    数据源：composer meta building_stats——与 ACH/SHGC 同口径同集
    （制冷能力建筑面积加权；volume/envelope 为 Σv_i/Σfloor_i 比值、内热
    为 Σ(q_i·floor_i)/Σfloor_i 密度）。None 语义同
    ``_zone_cooling_ach_shgc``：返回 ``(None, None, None)``——调用方回退
    archetype 值（旧场景零影响、采暖路径位级不变）。
    """
    if building_stats is None:
        return None, None, None
    key = f"zone_{zone_id}"
    return (
        building_stats.volume_floor_area_ratio.get(key),
        building_stats.envelope_floor_area_ratio.get(key),
        building_stats.internal_gains_W_per_m2.get(key),
    )


def _cooling_override_params(
    params: Any,
    *,
    ach: float | None,
    shgc: float | None,
    vol_ratio: float | None,
    env_ratio: float | None,
    int_gains: float | None,
) -> Any:
    """冷却分支 archetype 覆盖（2026-08-15 b1 + 收官）：zone 聚合值替换
    archetype 参数（``dataclasses.replace``，仅冷却路径调用——采暖位级
    不变）。返回值经 ``_cooling_params`` 分发朝向（envelope 先覆盖再
    分解 wwr×A_env——顺序不可反）。

    覆盖语义（与 sim 逐栋 2R1C 同源数据对齐）：
    - ``ach_total``：无条件（zone 聚合非 None 即覆盖——逐栋真实通风低于
      archetype 是普遍方向）
    - ``shgc`` / ``internal_gains_W_per_m2``：条件化——仅当聚合 <
      archetype 才覆盖（wuhan 聚合 SHGC 0.43 > 制冷集 mix 0.30-0.35、
      内热 19.6 处于 mix 15-30 之间，无条件覆盖会逆向上行）
    - ``volume_m3`` / ``envelope_area_m2``：无条件——单栋换算 = 聚合比值
      × archetype floor_area_m2（params 的 volume/envelope 是单栋绝对量，
      替换为按 zone 聚合 V/floor、A_env/floor 比值推导的等价单栋几何）
    """
    return dataclasses.replace(
        params,
        ach_total=ach if ach is not None else params.ach_total,
        shgc=shgc if shgc is not None and shgc < params.shgc else params.shgc,
        volume_m3=(
            vol_ratio * params.floor_area_m2
            if vol_ratio is not None
            else params.volume_m3
        ),
        envelope_area_m2=(
            env_ratio * params.floor_area_m2
            if env_ratio is not None
            else params.envelope_area_m2
        ),
        internal_gains_W_per_m2=(
            int_gains
            if int_gains is not None
            and int_gains < params.internal_gains_W_per_m2
            else params.internal_gains_W_per_m2
        ),
    )


def _cooling_params(
    params: Any,
    ori_enabled: bool,
) -> Any:
    """冷却路径的 BuildingParams 副本——朝向分解启用时给 5 朝向均分
    wwr/shgc（窗面积守恒：每朝向 wwr·A_env/5，总量 = wwr·A_env 不变；
    仅辐照改按朝向取）。关闭时原样返回（采暖路径位级不变）。"""
    if not ori_enabled:
        return params
    return dataclasses.replace(
        params,
        **{f"wwr_{o}": params.window_to_wall_ratio for o in _ORIENTATIONS},
        **{f"shgc_{o}": params.shgc for o in _ORIENTATIONS},
    )


def _ori_at_t(
    I_solar_ori: dict[str, np.ndarray] | None,
    t: int,
) -> dict[str, float] | None:
    """朝向分解辐照在 t 时刻的标量快照——``cooling_load`` 的 ``I_solar_ori``
    参数（``solar_gain`` 朝向分支按朝向取窗面积 × 辐照）。None → None
    （solar_gain 回退 lumped 公式）。"""
    if I_solar_ori is None:
        return None
    return {o: float(v[t]) for o, v in I_solar_ori.items()}


def _schedule_factor(archetype_type: str, hour_of_day: int) -> float:
    """Return the dimensionless schedule factor for an archetype at a given hour.

    Falls back to 1.0 (no modulation) when the archetype is not in the
    lookup table.

    Parameters
    ----------
    archetype_type : str
        Archetype key (e.g. ``"residential_heavy"``).
    hour_of_day : int
        Hour of day (0–23).

    Returns
    -------
    float
        Dimensionless factor in [0, 1].
    """
    schedule = _ARCHETYPE_SCHEDULES.get(archetype_type)
    if schedule is None:
        return 1.0
    return schedule[hour_of_day % 24]


# archetype → occupancy schedule_type 映射（2026-08-16 曲线对齐）：冷却分支
# 内热时变与 sim 逐栋同源（``contracts.schedule.occupancy_curve``——夏季
# 工作日基准曲线，seed=None 无扰动）。sim 侧 BuildingEnsemble 按逐栋
# schedule_type 取曲线；LP 侧 archetype 聚合映射到对应 stype。
_ARCHETYPE_TO_OCCUPANCY: dict[str, str] = {
    "commercial": "commercial",
    "southern_commercial": "commercial",
    "industrial": "industrial_shift",
    "residential_heavy": "residential_24h",
    "residential_light": "residential_24h",
    "southern_residential": "residential_24h",
}


def _cooling_schedule_factor(
    archetype_type: str,
    hour_of_day: int,
    *,
    weekday: bool = True,
) -> float:
    """冷却分支内热 schedule 因子——sim 同源 occupancy 曲线（2026-08-16）。

    与供热分支的 ``_schedule_factor``（``_ARCHETYPE_SCHEDULES`` 自家表）
    区分：制冷闭环实证 LP 表夜间 0.1-0.5 高估 sim occupancy 0.04-0.09
    （2.5-5×）→ 等式分派过量 → 持续过冷。冷却分支改用
    ``occupancy_curve(stype, "summer", weekday, seed=None)``——与
    BuildingEnsemble 逐栋同曲线同参数（夏季；``weekday`` 感知周末——
    sim 引擎按实际日期判定，周末 ×WEEKEND_FACTOR 内热低；None 日历
    时默认工作日 True）。未映射原型 → 1.0（内热全量，sim 侧该类建筑
    不参与制冷集）。
    """
    stype = _ARCHETYPE_TO_OCCUPANCY.get(archetype_type)
    if stype is None:
        return 1.0
    return float(
        occupancy_curve(stype, "summer", weekday, seed=None)[hour_of_day % 24]
    )


def _heating_schedule_factor(
    archetype_type: str,
    hour_of_day: int,
) -> float:
    """供热分支内热 schedule 因子——sim 同源 occupancy 曲线（2026-08-16 P1-1）。

    与制冷分支的 ``_cooling_schedule_factor`` 同模式，但季节固定
    ``"winter"``、weekday 固定 ``True``——与 sim 引擎口径一致（引擎无
    日历状态 → weekday 固定 True 第一版；season 由室外温度判定——供热季
    内 T_amb < 10°C 阈值的翻转是引擎建模细节，LP 稳态需求恒取冬季曲线）。

    供热需求从此按 **内热 × occupancy** 计算（与 sim 2R1C 的
    ``Q_int_eff = Q_int × occupancy`` 同口径），替代旧 ``(2 − sf)``
    全需求缩放（旧式把围护/通风/太阳项一并缩放——LP-sim 供热口径偏差
    根因之一；制冷分支已于 2026-08-15/16 完成同款对齐）。未映射原型
    → 1.0（内热全量）。
    """
    stype = _ARCHETYPE_TO_OCCUPANCY.get(archetype_type)
    if stype is None:
        return 1.0
    return float(
        occupancy_curve(stype, "winter", True, seed=None)[hour_of_day % 24]
    )


# ---------------------------------------------------------------------------
# Southern intermittent-heating setback (夏热冬冷强间歇性供暖)
# ---------------------------------------------------------------------------

# Archetypes that receive the night setback when ``southern_setback`` is
# enabled.  Northern archetypes keep continuous heating at the full setpoint.
_SOUTHERN_SETBACK_ARCHETYPES: frozenset[str] = frozenset(
    {"southern_residential", "southern_commercial"}
)

# Archetypes whose cooling demand enters the district network via LiBr
# absorption chillers (集中供冷口径, 2026-08-08): public buildings only —
# residential cooling is served by split AC units (分体空调) off the
# district network.  Heating-season demand is unaffected for all archetypes.
_COOLING_ARCHETYPES: frozenset[str] = frozenset(
    {"commercial", "southern_commercial", "industrial"}
)

# 制冷季通风折减系数（2026-08-14 需求模型校准——制冷闭环）：空调运行期
# 机械通风按新风量+热回收等效 ACH 折算（GB 50189 新风按人计 + 显热回收
# 60-70%），仅作用于 ``cooling_load`` 的 RHO_CP·ACH·V 通风项。与
# thermasim/simulation/building_ensemble.py 的冷却成员折减**同值同步**
# （LP 需求与 sim 2R1C 导纳同口径——否则 LP 折减而 sim 全量通风 → 闭环
# 观测违例）。0.4 = 采暖季全量 ACH 的 40%（industrial 2.0→0.8 等效新风）。
_COOLING_ACH_FACTOR: float = 0.4

# solar_gain 朝向分解的 5 朝向（与 physics/building.py 的 solar_gain 分支
# 同序）。冷却路径启用朝向分解时给 params 副本均分 wwr/shgc（窗面积守恒：
# 每朝向 wwr·A_env/5 × 5 = wwr·A_env 总量不变），仅辐照按朝向取。
_ORIENTATIONS: tuple[str, ...] = ("east", "south", "west", "north", "roof")

# Default night setback window (hour-of-day, wraps midnight):
# active 22:00–06:00, i.e. hours {22, 23} ∪ {0, ..., 5}.
_SOUTHERN_SETBACK_START_H: int = 22
_SOUTHERN_SETBACK_END_H: int = 6


def _is_setback_hour(
    hour_of_day: int,
    start_h: int = _SOUTHERN_SETBACK_START_H,
    end_h: int = _SOUTHERN_SETBACK_END_H,
) -> bool:
    """Whether an hour-of-day falls inside the night setback window.

    The window wraps midnight: active from ``start_h`` (inclusive) until
    ``end_h`` (exclusive), so with the defaults (22 → 6) it covers
    22:00–06:00.

    Parameters
    ----------
    hour_of_day : int
        Hour of day (0–23).
    start_h : int
        Setback window start hour (default 22).
    end_h : int
        Setback window end hour, exclusive, wrapped past midnight
        (default 6).

    Returns
    -------
    bool
        ``True`` when the hour falls in the setback window.
    """
    return hour_of_day >= start_h or hour_of_day < end_h


def generate_demand_profiles(
    zones: list[ZoneConfig],
    T_out: np.ndarray,
    I_solar: np.ndarray,
    I_solar_ori: dict[str, np.ndarray] | None = None,
    T_indoor: float | np.ndarray = 20.0,
    use_schedule: bool = True,
    southern_setback: bool = False,
    setback_delta_c: float = 3.0,
    setback_start_h: int = _SOUTHERN_SETBACK_START_H,
    setback_end_h: int = _SOUTHERN_SETBACK_END_H,
    cooling_mode: bool = False,
    cooling_setpoint_c: float = 26.0,
    absorption_cop: float = 1.0,
    cooling_ach_factor: float = _COOLING_ACH_FACTOR,
    building_stats: BuildingStats | None = None,
    weekdays: np.ndarray | None = None,
) -> dict[tuple[int, str], float]:
    """Generate hourly per-zone heating demand.

    For each zone, iterates over building archetypes, instantiates
    ``Building1R1C``, computes ``net_heat_demand()`` for each timestep,
    and aggregates by zone.

    When ``use_schedule`` is ``True`` (default), the base demand is
    modulated by an archetype-specific hourly occupancy/equipment schedule
    that reflects diurnal internal-gain patterns.  The schedule reduces
    net heating demand during occupied hours (more internal gain) and
    increases it during unoccupied hours.

    When ``southern_setback`` is ``True``, southern archetypes
    (``southern_residential`` / ``southern_commercial``) use a time-varying
    indoor setpoint: during the night setback window
    (``setback_start_h`` → ``setback_end_h``, default 22:00–06:00) the
    setpoint is reduced by ``setback_delta_c`` (default 3 °C), modelling the
    strong intermittency of southern hot-summer-cold-winter heating.
    Northern archetypes are unaffected.  See the module docstring for the
    relationship to the C7 comfort constraint.

    When ``cooling_mode`` is ``True`` (B3, 2026-08-08), the output is the
    heat-network-side thermal demand of district cooling via lithium-bromide
    absorption chillers (溴化锂吸收式制冷): the 1R1C net heat demand at
    ``cooling_setpoint_c`` (default 26 °C) is negative in summer (heat must
    be removed), and its magnitude / ``absorption_cop`` is the network-side
    heat the chillers consume:

        demand = max(-net_heat_demand, 0) / absorption_cop

    The occupancy schedule is inverted in cooling mode: occupied hours carry
    more internal gains → higher cooling load (× ``sf`` instead of
    ``(2 - sf)``).  Heating-season (positive) net demand yields zero cooling
    demand — no heating/cooling overlap in the windowed summer slice.

    **制冷能力原型集（方案 D，2026-08-13）**：``cooling_mode=True`` 时
    优先消费 ``ZoneConfig.cooling_building_archetypes``（commercial/
    public/industrial 全量，无论采暖——溴化锂集中供冷服务对象，由 forge
    双集聚合产生）；该集为空（旧场景 JSON 无字段 → 默认空列表）时回退
    ``building_archetypes``（采暖集）——既有行为零影响。供暖模式恒用
    采暖集。

    Parameters
    ----------
    zones : list[ZoneConfig]
        Zone configurations with building archetype references.
    T_out : np.ndarray, shape [T]
        Hourly outdoor air temperature [°C].
    I_solar : np.ndarray, shape [T]
        Hourly horizontal global solar irradiance [W/m²].
    I_solar_ori : dict[str, np.ndarray] or None
        Orientation-decomposed irradiance.  Keys are orientation labels
        (e.g. "south", "north"); values are [T] arrays.  None → use
        ``I_solar`` uniformly for all orientations.
    T_indoor : float or np.ndarray
        Indoor air setpoint temperature [°C] (default 20.0).  A scalar
        applies a constant setpoint to all hours; a 1-D array of length T
        provides a per-hour setpoint (raises ``ValueError`` when the length
        does not match the number of timesteps).  Ignored in cooling mode
        (``cooling_setpoint_c`` applies).
    use_schedule : bool
        Whether to apply archetype-specific hourly schedule modulation
        (default ``True``).  Set ``False`` for backward-compatible
        unscaled output.
    southern_setback : bool
        Apply the southern intermittent-heating night setback to southern
        archetypes (default ``False``).  When ``False`` the output is
        bitwise identical to the pre-setback behavior.
    setback_delta_c : float
        Night setpoint reduction [°C] during the setback window
        (default 3.0).  Ignored when ``southern_setback`` is ``False``.
    setback_start_h : int
        Setback window start hour-of-day, inclusive (default 22).
    setback_end_h : int
        Setback window end hour-of-day, exclusive, wrapped past midnight
        (default 6).
    cooling_mode : bool
        Generate cooling-thermal demand instead of heating demand
        (default ``False``).  When ``False`` the output is bitwise
        identical to the pre-B3 behavior.
    cooling_setpoint_c : float
        Summer indoor setpoint for the cooling load [°C] (default 26.0).
        Ignored when ``cooling_mode`` is ``False``.
    absorption_cop : float
        Lithium-bromide absorption chiller thermal COP — cooling load
        divided by COP to get the network-side heat demand (default 1.0).
    building_stats : BuildingStats or None
        zone 聚合静态热指标（composer meta → forge 透传）。``cooling_mode``
        冷却分支用 ``ach_floor_area_weighted`` / ``shgc_floor_area_weighted``
        / ``volume_floor_area_ratio`` / ``envelope_floor_area_ratio`` /
        ``internal_gains_W_per_m2`` 覆盖 archetype ACH/SHGC/几何/内热
        （2026-08-15 b1 + 收官——与 sim 逐栋 2R1C 同源）；None / 缺键 /
        聚合值为 None → 回退 archetype（旧场景零影响）。采暖路径恒不
        消费（位级不变）。

    Returns
    -------
    dict[tuple[int, str], float]
        Map {(timestep_index, zone_id): demand_kw}.

    Raises
    ------
    ValueError
        If ``T_indoor`` is an array whose length differs from ``len(T_out)``.
    """
    T = len(T_out)
    if isinstance(T_indoor, np.ndarray):
        if T_indoor.ndim != 1 or T_indoor.shape[0] != T:
            raise ValueError(
                f"T_indoor array must be 1-D of length T={T}, "
                f"got shape {T_indoor.shape}"
            )
        base_t_indoor: float | np.ndarray = np.asarray(T_indoor, dtype=float)
    else:
        base_t_indoor = float(T_indoor)

    if cooling_mode and absorption_cop <= 0.0:
        raise ValueError(f"absorption_cop must be > 0, got {absorption_cop}")

    result: dict[tuple[int, str], float] = {}

    for zone in zones:
        zone_demand = np.zeros(T)

        # 2026-08-15 b1：zone 聚合 ACH/SHGC（composer 面积加权，与 sim 同源）
        # ——覆盖 archetype 值仅作用于冷却分支；采暖侧不受影响（位级不变）。
        # b1 收官：几何/内热三字段同 helper 同 None 语义。
        zone_ach, zone_shgc = _zone_cooling_ach_shgc(building_stats, zone.id)
        zone_vr, zone_er, zone_ig = _zone_cooling_geometry(building_stats, zone.id)
        # 2026-08-16 P1-1：采暖集 zone 聚合（is_heated 面积加权，与 sim 采暖
        # 子集同源同集）——供热分支覆盖 archetype ACH/SHGC/几何/内热（LP
        # 供热需求与 sim 逐栋 2R1C 同口径）。None 语义：缺 building_stats /
        # zone 缺键 / 聚合 None → 回退 archetype（旧场景零影响）。
        zone_ach_h, zone_shgc_h = _zone_heating_ach_shgc(building_stats, zone.id)
        zone_vr_h, zone_er_h, zone_ig_h, zone_uw_h = _zone_heating_geometry(
            building_stats, zone.id
        )

        # 方案 D（2026-08-13）：cooling_mode 优先消费制冷能力原型集
        # （cooling_building_archetypes——commercial/public/industrial
        # 全量，无论采暖——溴化锂集中供冷服务对象）；空集/缺字段（旧场景
        # JSON）回退采暖集 building_archetypes——既有行为零影响。供暖模式
        # 恒用采暖集——供热只服务采暖建筑。
        refs = (
            zone.cooling_building_archetypes
            if cooling_mode
            and getattr(zone, "cooling_building_archetypes", None)
            else zone.building_archetypes
        )

        for ref in refs:
            archetype_params = ARCHETYPES.get(ref.type)
            if archetype_params is None:
                raise ValueError(
                    f"Unknown archetype {ref.type!r} in zone {zone.id!r}"
                )

            if isinstance(base_t_indoor, np.ndarray):
                # Per-step setpoint passed explicitly to net_heat_demand();
                # the dataclass field keeps the archetype default as fallback.
                params = archetype_params
            else:
                params = dataclasses.replace(
                    archetype_params, T_indoor_setpoint=base_t_indoor
                )
            # 2026-08-16 P1-1：采暖集 zone 聚合覆盖 archetype（供热分支——
            # 无条件覆盖，见 _heating_override_params docstring；None 语义
            # 回退 archetype，旧场景零影响）。仅供热（非 cooling_mode）路径
            # 应用；冷却路径走下方 _cooling_override_params（集不同、语义
            # 不同，二者互不干扰）。
            if not cooling_mode and (
                zone_ach_h is not None
                or zone_shgc_h is not None
                or zone_vr_h is not None
                or zone_er_h is not None
                or zone_ig_h is not None
                or zone_uw_h is not None
            ):
                params = _heating_override_params(
                    params,
                    ach=zone_ach_h,
                    shgc=zone_shgc_h,
                    vol_ratio=zone_vr_h,
                    env_ratio=zone_er_h,
                    int_gains=zone_ig_h,
                    u_wall=zone_uw_h,
                )
            bld = Building1R1C(params)
            # 2026-08-14 校准：冷却路径用等效 ACH 副本（朝向分解启用时给
            # 5 朝向均分 wwr/shgc——窗面积守恒）。采暖侧恒用原 bld，位级不变。
            # 2026-08-15 b1：zone 聚合 ACH/SHGC 先覆盖 params（再经
            # _cooling_params 分发到 5 朝向 shgc_{ori}——顺序不可反，否则
            # 朝向副本沿用 archetype 旧值）。b1 收官：几何/内热同块覆盖
            # （envelope 覆盖同样须在 _cooling_params 之前——wwr×A_env 分解
            # 用替换后的围护面积）。
            cool_params = params
            if cooling_mode and (
                zone_ach is not None
                or zone_shgc is not None
                or zone_vr is not None
                or zone_er is not None
                or zone_ig is not None
            ):
                # 覆盖语义见 _cooling_override_params docstring——SHGC/内热
                # 条件化（聚合 < archetype 才覆盖，wuhan 聚合高于 mix 时
                # 无条件覆盖会逆向上行），ACH/几何无条件。
                cool_params = _cooling_override_params(
                    params,
                    ach=zone_ach,
                    shgc=zone_shgc,
                    vol_ratio=zone_vr,
                    env_ratio=zone_er,
                    int_gains=zone_ig,
                )
            bld_cool = Building1R1C(
                _cooling_params(cool_params, I_solar_ori is not None)
            ) if cooling_mode else bld

            scale = ref.total_floor_area_m2 / max(params.floor_area_m2, 1.0)

            apply_setback = southern_setback and ref.type in _SOUTHERN_SETBACK_ARCHETYPES

            for t in range(T):
                # 采暖分支恒用 GHI（lumped）——I_solar_ori 仅作用于冷却朝向
                # 分解；采暖侧与 ori 无关位级不变（2026-08-14 校准承诺）。
                # 冷却分支 lumped 回退（无 ori）同样用 GHI。
                if I_solar_ori is not None:
                    I_use = float(np.mean([v[t] for v in I_solar_ori.values()]))
                else:
                    I_use = float(I_solar[t])

                if cooling_mode:
                    t_in = cooling_setpoint_c
                elif isinstance(base_t_indoor, np.ndarray):
                    t_in = float(base_t_indoor[t])
                else:
                    t_in = base_t_indoor
                if apply_setback and _is_setback_hour(t % 24, setback_start_h, setback_end_h):
                    t_in = t_in - setback_delta_c

                if cooling_mode:
                    # 供冷负荷（cooling_load——net_heat_demand 截断的负向信号
                    # 在此恢复）→ 网络侧热需求 = 负荷 / 溴化锂 COP。占用小时
                    # 内热增益更多 → 冷却负荷更高（内热项 ×sf——2026-08-15
                    # 夜间内热 sf 对齐：schedule 只缩放内热项，围护/通风/太阳
                    # 不缩放——与 sim 逐栋 occupancy 时变内热同口径。旧实现
                    # 总乘 sf 双重缩放 → LP 分派远低于 sim 稳态 gain → 夜间
                    # 过冷，probe 实证 LP 12.2 vs sim 17.1 W/m²）。
                    # 2026-08-14 校准：通风项按 cooling_ach_factor 折减（制冷
                    # 运行等效 ACH）；I_solar_ori 提供时启用朝向分解（竖直窗面
                    # 实际辐照——几何口径修正，非遮阳假设）。二者仅作用于冷却
                    # 路径，采暖侧位级不变。
                    demand_kw = bld_cool.cooling_load(
                        T_outdoor=float(T_out[t]),
                        I_solar_W_per_m2=I_use,
                        T_indoor_setpoint=t_in,
                        ach_factor=cooling_ach_factor,
                        I_solar_ori=_ori_at_t(I_solar_ori, t),
                        schedule_factor=(
                            _cooling_schedule_factor(
                                ref.type,
                                t % 24,
                                weekday=(
                                    bool(weekdays[t])
                                    if weekdays is not None
                                    else True
                                ),
                            )
                            if use_schedule
                            else 1.0
                        ),
                    ) / absorption_cop
                else:
                    # 供热分支（2026-08-16 P1-1 口径对齐）：内热 × occupancy
                    # 曲线（sim 同源 occupancy_curve，weekday=True 同引擎）
                    # ——替代旧 ``(2 − sf)`` 全需求缩放（旧式把围护/通风/
                    # 太阳项一并缩放，LP-sim 供热口径偏差根因之一）。sf 只
                    # 作用于内热项（net_heat_demand 的 schedule_factor 参数
                    # 内部调用 internal_gains(sf)），围护/通风/太阳不缩放
                    # ——与 sim 2R1C ``Q_int_eff = Q_int × occupancy`` 同口径。
                    # 热负荷修正率（教材式1-14）由 net_heat_demand 内部应用
                    # （Building1R1C.correction_factor()——朝向/风力/高度/
                    # 间歇四项乘数）；physics.BuildingParams 默认 0.0 →
                    # correction_factor() ≡ 1.0，旧场景位级不变。
                    demand_kw = bld.net_heat_demand(
                        T_outdoor=float(T_out[t]),
                        I_solar_W_per_m2=float(I_solar[t]),
                        T_indoor_setpoint=t_in,
                        schedule_factor=(
                            _heating_schedule_factor(ref.type, t % 24)
                            if use_schedule
                            else 1.0
                        ),
                    )
                zone_demand[t] += demand_kw * scale

        for t in range(T):
            result[(t, zone.id)] = float(zone_demand[t])

    return result


def generate_type_demand_profiles(
    zones: list[ZoneConfig],
    T_out: np.ndarray,
    I_solar: np.ndarray,
    **kwargs: Any,
) -> dict[str, np.ndarray]:
    """按建筑类型聚合的逐时需求曲线（跨 zone 汇总，键为 ARCHETYPES 键）。

    复用 :func:`generate_demand_profiles`——对每个类型构造仅含该类型
    archetype 引用的 zone 副本（Pydantic ``model_copy``），分类型调用后
    跨 zone 累加。总计算量与一次全量调用相同；不改动
    ``generate_demand_profiles`` 本体（位级兼容零风险）。

    Parameters
    ----------
    zones : list[ZoneConfig]
        同 ``generate_demand_profiles``。
    T_out, I_solar : np.ndarray
        同 ``generate_demand_profiles``。
    **kwargs : Any
        透传给 ``generate_demand_profiles``（T_indoor/southern_setback/
        use_schedule/cooling_mode 等）。

    Returns
    -------
    dict[str, np.ndarray]
        ``{archetype_type: [T] 逐时需求 kW}``——键为 ARCHETYPES 键
        （residential_heavy/residential_light/commercial/industrial/
        southern_residential/southern_commercial），跨 zone 聚合；
        与 ``generate_demand_profiles`` 同参数调用时跨类型求和等于
        全量聚合曲线（rtol=1e-12 内，浮点累加顺序差异量级）。
    """
    # 方案 D（2026-08-13）：类型键与生成消费集一致——cooling_mode 且制冷
    # 集非空时用制冷集（否则未采暖制冷能力类型缺失曲线键）；副本须同时
    # 过滤两集，否则 sub-zone 残留整个制冷集 → 每个类型曲线都含全量制冷
    # 需求 → 跨类型求和翻倍（求和不变式破坏）。
    consumed = [
        r
        for z in zones
        for r in (
            z.cooling_building_archetypes
            if kwargs.get("cooling_mode", False)
            and getattr(z, "cooling_building_archetypes", None)
            else z.building_archetypes
        )
    ]
    types = sorted({ref.type for ref in consumed})
    curves: dict[str, np.ndarray] = {}
    for t in types:
        sub_zones = [
            z.model_copy(
                update={
                    "building_archetypes": [
                        r for r in z.building_archetypes if r.type == t
                    ],
                    "cooling_building_archetypes": [
                        r
                        for r in getattr(z, "cooling_building_archetypes", [])
                        if r.type == t
                    ],
                }
            )
            for z in zones
        ]
        res = generate_demand_profiles(sub_zones, T_out, I_solar, **kwargs)
        curve = np.zeros(len(T_out), dtype=float)
        for (idx, _zid), v in res.items():
            curve[idx] += v
        curves[t] = curve
    return curves


def compute_aggregate_occupancy(
    zones: list[ZoneConfig],
    T_out: np.ndarray,
    *,
    weekdays: np.ndarray | None = None,
    cooling_mode: bool = False,
) -> np.ndarray:
    """Area-weighted aggregate occupancy curve per timestep [T].

    The zone-sum demand that :func:`generate_demand_profiles` produces is
    primarily modulated by building-occupancy patterns.  The TFT load
    forecaster currently sees only temperature + calendar features and
    therefore cannot learn the occupancy-driven component — it collapses
    to predicting the training mean (the MSE-optimal constant) and
    over-estimates demand by ~2× on virtual scenarios.

    This function reproduces the same floor-area-weighted occupancy
    aggregation that modulates the internal-gain term inside
    ``generate_demand_profiles`` (heating path uses
    ``_heating_schedule_factor`` → ``occupancy_curve(..., "winter", True)``;
    cooling path uses ``_cooling_schedule_factor`` →
    ``occupancy_curve(..., "summer", weekday)``), producing a single
    scalar in [0, 1] per timestep that tracks the diurnal
    occupancy-driven variation in the aggregate demand.

    Parameters
    ----------
    zones : list[ZoneConfig]
        Zone configurations (each carries ``building_archetypes`` refs with
        ``total_floor_area_m2``).
    T_out : np.ndarray, shape [T]
        Hourly outdoor air temperature (used only for length / weekday).
    weekdays : np.ndarray or None
        Boolean array [T] — ``True`` = weekday, ``False`` = weekend.
        ``None`` → treat every hour as a weekday (matches the LP-side
        baseline that ``_heating_schedule_factor`` uses;
        ``_cooling_schedule_factor`` is weekday-aware and needs this).
    cooling_mode : bool
        Use summer occupancy curves (cooling path) vs winter (heating).

    Returns
    -------
    np.ndarray, shape [T]
        Floor-area-weighted aggregate occupancy in [0, 1].  When the
        total floor area is zero (degenerate), falls back to an
        unweighted mean across all archetype refs.
    """
    T = len(T_out)
    total_weighted_occ = np.zeros(T)
    total_floor = 0.0
    unweighted_terms: list[float] = []
    n_refs = 0

    for zone in zones:
        refs = (
            zone.cooling_building_archetypes
            if cooling_mode
            and getattr(zone, "cooling_building_archetypes", None)
            else zone.building_archetypes
        )
        for ref in refs:
            stype = _ARCHETYPE_TO_OCCUPANCY.get(ref.type)
            if stype is None:
                # Archetype not in the occupancy mapping → internal-gain
                # passes through unmodulated (factor 1.0) on both paths.
                occ = np.ones(T, dtype=float)
            else:
                season = "summer" if cooling_mode else "winter"
                if weekdays is None:
                    wd = np.ones(T, dtype=bool)  # weekday baseline
                else:
                    wd = np.asarray(weekdays, dtype=bool)
                # Vectorised: evaluate the 24-hour base curve once, then
                # index by hour-of-day and apply the weekend factor per row.
                base_curve = np.asarray(
                    occupancy_curve(stype, season, True, seed=None),
                    dtype=float,
                )
                hours = np.arange(T) % 24
                occ = base_curve[hours]
                if cooling_mode:
                    # Cooling path is weekend-aware (matches
                    # _cooling_schedule_factor).  Heating path pins
                    # weekday=True (matches _heating_schedule_factor).
                    weekend_curve = np.asarray(
                        occupancy_curve(stype, season, False, seed=None),
                        dtype=float,
                    )
                    occ = np.where(wd, occ, weekend_curve[hours])

            area = float(getattr(ref, "total_floor_area_m2", 0.0))
            total_weighted_occ += occ * area
            total_floor += area
            unweighted_terms.append(float(np.mean(occ)))
            n_refs += 1

    if total_floor > 0.0:
        return (total_weighted_occ / total_floor).astype(float)
    if n_refs > 0:
        return np.full(T, float(np.mean(unweighted_terms)), dtype=float)
    return np.ones(T, dtype=float)


def generate_annual_demand(
    zones: list[ZoneConfig],
    T_out: np.ndarray,
    I_solar: np.ndarray,
    T_indoor: float,
    season_start: str,
    season_end: str,
    timestamps: list[Any],
    cooling_setpoint_c: float = 26.0,
    absorption_cop: float = 1.0,
    southern_setback: bool = False,
    setback_start_h: int = _SOUTHERN_SETBACK_START_H,
    setback_end_h: int = _SOUTHERN_SETBACK_END_H,
    setback_delta_c: float = 3.0,
    use_schedule: bool = True,
    I_solar_ori: dict[str, np.ndarray] | None = None,
    cooling_ach_factor: float = _COOLING_ACH_FACTOR,
    building_stats: BuildingStats | None = None,
) -> dict[tuple[int, str], float]:
    """全年需求生成（层 1，cooling_demand 2026-08-08）。

    输入为**供暖年连续序列**（``load_weather(full_year=True)`` 的 11-01 →
    次年 10-31，8760h）：供热季（``season_start``→``season_end``，跨年
    感知）段产出供暖热需求（含 southern_setback 语义）；非供暖季段产出
    溴化锂吸收制冷折算的网络侧制冷热需求
    （``Building1R1C.cooling_load / absorption_cop``）——**集中供冷口径
    （2026-08-08）**：仅公共建筑原型（``_COOLING_ARCHETYPES``：
    commercial/southern_commercial/industrial）计入，住宅（分体空调
    不接集中管网）制冷段为 0；供热段所有原型不受影响。

    **制冷能力原型集（方案 D，2026-08-13）**：制冷段优先消费
    ``ZoneConfig.cooling_building_archetypes``（commercial/public/
    industrial 全量，**无论采暖**——forge 双集聚合产物；供热段仍只由
    采暖集 ``building_archetypes`` 驱动）；制冷集为空（旧场景 JSON 无
    字段 → 默认空列表）时回退采暖集——既有行为零影响（位级兼容）。

    **索引约定（掩码双指针，F2 修复 2026-08-08）**：供热段 = 序列中供热季
    小时按序——索引 ``0..n_heat-1`` 为供热季物理小时（掩码序 = 切片序，
    任意窗口；与下游供热季切片 ``weather.T_out`` 同序同源，供热季内索引
    即小时索引）；制冷段 = 序列中非供暖季小时按序——索引 ``n_heat..T-1``
    连续拼接。段归属按 ``in_heating_season`` 逐 t **掩码**双指针分配
    （非位置判定 ``t < n_heat``）——北方窗口（11-01 起，序列前段）与南方
    窗口（12-01 起，序列 12-01→02-28 连续块）均正确。布局守卫验证供热季
    小时在序列中**连续**（单个连续区间）；日历年输入（供热季为两段不连续
    块）报 ``ValueError``，防静默错位。

    **无供热/制冷重叠**：供热段 t 恒为供暖公式（不产制冷）；制冷段恒为
    制冷公式（不产供热）。

    **制冷不应用 setback**：非供暖季设定点恒为 ``cooling_setpoint_c``
    （夜间减 setpoint 反而增加夜冷——物理倒置，审查 F5 排除）。

    Parameters
    ----------
    zones : list[ZoneConfig]
        分区配置（含建筑原型引用）。
    T_out : np.ndarray
        全年逐时室外温度 [°C]（长度 T，供暖年序列）。
    I_solar : np.ndarray
        全年逐时水平太阳辐照 [W/m²]。
    T_indoor : float
        供暖室内设定温度 [°C]。
    season_start, season_end : str
        供暖季窗口（"MM-DD"），跨年感知。
    timestamps : list[datetime]
        供暖年时间戳（长度 T；供热季小时数 ``n_heat`` 与掩码双指针分配
        用；供热季小时须在序列中连续——供暖年序列下恒成立，日历年输入
        两段不连续报 ``ValueError``）。
    cooling_setpoint_c : float
        夏季室内设定温度 [°C]（默认 26.0）。
    absorption_cop : float
        溴化锂吸收制冷热 COP（默认 1.0）。
    southern_setback : bool
        南方间歇供暖夜间 setback（默认 False；仅供热季段应用）。
    setback_start_h, setback_end_h, setback_delta_c
        setback 窗口与降幅（供热季段；制冷段不应用）。
    use_schedule : bool
        是否应用占用调度调制（默认 True）。
    I_solar_ori : dict[str, np.ndarray] or None
        朝向分解辐照（默认 None → 各朝向同 I_solar）。
    building_stats : BuildingStats or None
        zone 聚合静态热指标（composer meta → forge 透传）。制冷段冷却分支
        用 ``ach_floor_area_weighted`` / ``shgc_floor_area_weighted`` /
        ``volume_floor_area_ratio`` / ``envelope_floor_area_ratio`` /
        ``internal_gains_W_per_m2`` 覆盖 archetype ACH/SHGC/几何/内热
        （2026-08-15 b1 + 收官——与 sim 逐栋 2R1C 同源数据）；None / 缺键 /
        聚合值为 None → 回退 archetype（旧场景零影响）。供热段恒不消费
        （采暖位级不变）。

    Returns
    -------
    dict[tuple[int, str], float]
        ``{(timestep_index, zone_id): demand_kw}``——全年（供热季段 +
        制冷段，索引 0..T-1 连续）。

    Raises
    ------
    ValueError
        ``absorption_cop`` 非正；timestamps 长度与 T_out 不一致；或供热季
        小时在序列中不连续（输入非供暖年序列——日历年布局供热季两段不
        连续，防静默错位）。
    """
    if absorption_cop <= 0.0:
        raise ValueError(f"absorption_cop must be > 0, got {absorption_cop}")

    from thermanexus.data.weather import cooling_hour_mask, in_heating_season

    T = len(T_out)
    # 掩码双指针布局：供热季小时数（n_heat）由共享冷却掩码
    # （cooling_hour_mask——层 1 拼接索引约定：demand_dict 键 0..n_heat-1
    # 供热、n_heat 起制冷）计数；供热季连续守卫（供暖年序列下恒为连续块，
    # 日历年输入两段不连续 → ValueError，防静默错位 F2）在辅助内。
    n_heat = T - int(
        cooling_hour_mask(timestamps, season_start, season_end, T).sum()
    )
    heating_mask = [
        in_heating_season(ts, season_start, season_end) for ts in timestamps
    ]
    # 2026-08-16 weekday 感知：sim 引擎按实际日期判定 weekday（周末内热
    # ×WEEKEND_FACTOR 低）——LP 冷却分支同日历（周末 demand 低，防分派
    # 过剩过冷——3905 失败根因：168h 窗口前 48h 为周六日，LP 恒工作日
    # 曲线 → 周末分派过剩 → 持续过冷）。
    weekdays = np.array([ts.weekday() < 5 for ts in timestamps], dtype=bool)

    result: dict[tuple[int, str], float] = {}
    # 方案 D（2026-08-13）：供热段由采暖集（building_archetypes）驱动——
    # 供热只服务采暖建筑；制冷段优先消费制冷能力集
    # （cooling_building_archetypes——commercial/public/industrial 全量，
    # 无论采暖），空集/缺字段（旧场景 JSON）回退采暖集——既有行为零影响。
    # 两段索引各自 0..n_heat-1 / n_heat..T-1 连续，逐键累加顺序与单循环
    # 等价（位级兼容）。
    for zone in zones:
        zone_demand: dict[int, float] = {}
        # 2026-08-15 b1：zone 聚合 ACH/SHGC（composer 面积加权，与 sim 同源）
        # ——覆盖仅作用于制冷段冷却分支；供热段不受影响（位级不变）。
        # b1 收官：几何/内热三字段同 helper 同 None 语义。
        zone_ach, zone_shgc = _zone_cooling_ach_shgc(building_stats, zone.id)
        zone_vr, zone_er, zone_ig = _zone_cooling_geometry(building_stats, zone.id)
        # 2026-08-16 P1-1：采暖集 zone 聚合（同 generate_demand_profiles——
        # is_heated 面积加权，与 sim 采暖子集同源同集；None 回退 archetype）。
        zone_ach_h, zone_shgc_h = _zone_heating_ach_shgc(building_stats, zone.id)
        zone_vr_h, zone_er_h, zone_ig_h, zone_uw_h = _zone_heating_geometry(
            building_stats, zone.id
        )
        cool_refs = (
            zone.cooling_building_archetypes
            if getattr(zone, "cooling_building_archetypes", None)
            else zone.building_archetypes
        )
        for ref in zone.building_archetypes:
            params = ARCHETYPES.get(ref.type)
            if params is None:
                raise ValueError(
                    f"Unknown archetype {ref.type!r} in zone {zone.id!r}"
                )
            params_heat = dataclasses.replace(
                params, T_indoor_setpoint=float(T_indoor)
            )
            # 2026-08-16 P1-1：采暖集 zone 聚合覆盖（无条件，供热段路径——
            # 与 generate_demand_profiles 供热分支同口径同语义）。
            if (
                zone_ach_h is not None
                or zone_shgc_h is not None
                or zone_vr_h is not None
                or zone_er_h is not None
                or zone_ig_h is not None
                or zone_uw_h is not None
            ):
                params_heat = _heating_override_params(
                    params_heat,
                    ach=zone_ach_h,
                    shgc=zone_shgc_h,
                    vol_ratio=zone_vr_h,
                    env_ratio=zone_er_h,
                    int_gains=zone_ig_h,
                    u_wall=zone_uw_h,
                )
            bld = Building1R1C(params_heat)
            scale = ref.total_floor_area_m2 / max(params.floor_area_m2, 1.0)
            apply_setback = (
                southern_setback and ref.type in _SOUTHERN_SETBACK_ARCHETYPES
            )
            heat_idx = 0
            for t in range(T):
                if not heating_mask[t]:
                    continue
                # 供热段恒用 GHI（lumped）——I_solar_ori 仅作用于制冷段朝向
                # 分解；采暖侧与 ori 无关位级不变（2026-08-14 校准承诺）。
                # 供热段（掩码序前 n_heat 个，0..n_heat-1）——供暖公式 + setback
                t_in = float(T_indoor)
                if (
                    apply_setback
                    and _is_setback_hour(t % 24, setback_start_h, setback_end_h)
                ):
                    t_in = t_in - setback_delta_c
                # 2026-08-16 P1-1：内热 × occupancy（sim 同源曲线）替代旧
                # ``(2 − sf)`` 全需求缩放——与 generate_demand_profiles 供热
                # 分支同口径（验收链走本函数，061d99e 同款对齐必须同步）。
                demand_kw = bld.net_heat_demand(
                    T_outdoor=float(T_out[t]),
                    I_solar_W_per_m2=float(I_solar[t]),
                    T_indoor_setpoint=t_in,
                    schedule_factor=(
                        _heating_schedule_factor(ref.type, t % 24)
                        if use_schedule
                        else 1.0
                    ),
                )
                zone_demand[heat_idx] = zone_demand.get(heat_idx, 0.0) + (
                    demand_kw * scale
                )
                heat_idx += 1
        for ref in cool_refs:
            params = ARCHETYPES.get(ref.type)
            if params is None:
                raise ValueError(
                    f"Unknown archetype {ref.type!r} in zone {zone.id!r}"
                )
            bld = Building1R1C(dataclasses.replace(
                params, T_indoor_setpoint=float(T_indoor)
            ))
            # 2026-08-14 校准（同 generate_demand_profiles）：冷却等效 ACH
            # 副本 + 朝向分解时 wwr/shgc 均分。采暖侧用 bld 不受影响。
            # 2026-08-15 b1：zone 聚合 ACH/SHGC 先覆盖 params（再经
            # _cooling_params 分发到 5 朝向 shgc_{ori}——顺序不可反）。
            # b1 收官：几何/内热同块覆盖（envelope 覆盖须在 _cooling_params
            # 之前——wwr×A_env 分解用替换后的围护面积，同 b1 顺序注释）。
            cool_params = params
            if (
                zone_ach is not None
                or zone_shgc is not None
                or zone_vr is not None
                or zone_er is not None
                or zone_ig is not None
            ):
                # 覆盖语义见 _cooling_override_params docstring——SHGC/内热
                # 条件化（聚合 < archetype 才覆盖，同 generate_demand_profiles；
                # wuhan 聚合 SHGC 0.43 > mix 0.30-0.35、内热 19.6 处于 mix
                # 15-30 之间，无条件覆盖逆向上行），ACH/几何无条件。
                cool_params = _cooling_override_params(
                    params,
                    ach=zone_ach,
                    shgc=zone_shgc,
                    vol_ratio=zone_vr,
                    env_ratio=zone_er,
                    int_gains=zone_ig,
                )
            bld_cool = Building1R1C(
                _cooling_params(cool_params, I_solar_ori is not None)
            )
            scale = ref.total_floor_area_m2 / max(params.floor_area_m2, 1.0)
            cool_idx = 0
            for t in range(T):
                if heating_mask[t]:
                    continue
                if I_solar_ori is not None:
                    I_use = float(np.mean([v[t] for v in I_solar_ori.values()]))
                else:
                    I_use = float(I_solar[t])
                # 制冷段（掩码序非供暖小时，n_heat..T-1 连续拼接）——
                # 溴化锂吸收制冷（不应用 setback，F5）。集中供冷口径：
                # 仅公共建筑原型计入（住宅分体空调不接集中管网）。
                if ref.type in _COOLING_ARCHETYPES:
                    # 2026-08-14 校准（同 generate_demand_profiles 冷却分支）：
                    # 通风项按 cooling_ach_factor 折减 + 朝向分解（几何口径
                    # 修正，无遮阳假设）。bld_cool 为 ref 级副本（t 循环外）。
                    # 2026-08-16 同步 generate_demand_profiles：拆项（内热
                    # ×sf 传 cooling_load）+ occ 曲线（occupancy_curve 同源）
                    # + weekday 感知（周末 ×WEEKEND_FACTOR——sim 引擎按实际
                    # 日期判定）。此前总乘 sf + LP 表——与主路径不一致
                    # （验收链走本函数——061d99e 未生效的 bug）。
                    demand_kw = bld_cool.cooling_load(
                        T_outdoor=float(T_out[t]),
                        I_solar_W_per_m2=I_use,
                        T_indoor_setpoint=cooling_setpoint_c,
                        ach_factor=cooling_ach_factor,
                        I_solar_ori=_ori_at_t(I_solar_ori, t),
                        schedule_factor=(
                            _cooling_schedule_factor(
                                ref.type,
                                t % 24,
                                weekday=bool(weekdays[t]),
                            )
                            if use_schedule
                            else 1.0
                        ),
                    ) / absorption_cop
                else:
                    demand_kw = 0.0
                zone_demand[n_heat + cool_idx] = zone_demand.get(
                    n_heat + cool_idx, 0.0
                ) + (demand_kw * scale)
                cool_idx += 1
        for t, v in zone_demand.items():
            result[(t, zone.id)] = v
    return result
