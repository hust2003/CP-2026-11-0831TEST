"""物理仿真契约 —— thermasim 的输入接口。

``SimSpec`` 只含非线性仿真需要的 5 样物理量：

    1. 热用户动态（每栋楼的围护结构参数 → 2R1C）
    2. 管网（物理管段：拓扑 + 管径 + 长度）
    3. 热源（选址 + 容量 + 技术 + 爬坡/最小出力）
    4. 储热（容量 + 功率 + 效率）
    5. 控制器（MPC ``ControlCommand``，在线传入，不在此处）

与 ``contracts.scenario.ScenarioModel``（优化契约，含 zone 划分、
archetype 直方图、经济参数、LP 配置）明确分离。

数据来源：

    ``buildings`` ← ``data/composed/city/{city}/{city}.gpkg`` (buildings 层)
    ``pipes/sources/storage/network`` ← ``data/derived/{scenario_id}/``
    ``weather`` ← ``data/composed/city/{city}/{city}_meta.json`` (单独传入引擎)

thermasim 不 import thermanexus/，不 import composer/。
thermanexus 通过 ``scenario_to_derived()`` 把优化解写入 derived，
thermasim 通过 ``load_derived()`` 读回。双方只共享本模块的类型。
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from contracts.archetypes import ARCHETYPES
from contracts.scenario import (
    BuildingArchetype,
    ScenarioModel,
    SourceParams,
    StorageParams,
    TechnoEconomicConfig,
    TechnologyOverride,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 建筑默认值查表（从 ARCHETYPES 提取知识，但按 era/type 扁平化键控）
# ---------------------------------------------------------------------------

# 建造年代 → 围护结构热惰性 [kJ/(m2.K)]。
# residential heavy/light 的本质就是 era 区分，这里直接按 era 查。
THERMAL_MASS_BY_ERA: dict[str | None, float] = {
    "pre-1980": 300.0,
    "1980-2000": 250.0,
    "2001-2015": 120.0,
    "post-2015": 80.0,
    None: 200.0,  # unknown era → 保守中间值
}


@dataclass(frozen=True, slots=True)
class BuildingTypeDefaults:
    """按 building_type 的补充参数（gpkg 不直接携带的）。"""

    wwr: float  # 窗墙比（太阳辐射得热用）
    internal_gains_W_per_m2: float  # 内热源 [W/m2]
    setpoint_C: float  # 室内设定温度 [°C]


BUILDING_TYPE_DEFAULTS: dict[str, BuildingTypeDefaults] = {
    "residential": BuildingTypeDefaults(wwr=0.25, internal_gains_W_per_m2=4.0, setpoint_C=20.0),
    "commercial": BuildingTypeDefaults(wwr=0.40, internal_gains_W_per_m2=15.0, setpoint_C=20.0),
    "industrial": BuildingTypeDefaults(wwr=0.10, internal_gains_W_per_m2=30.0, setpoint_C=16.0),
    "public": BuildingTypeDefaults(wwr=0.30, internal_gains_W_per_m2=10.0, setpoint_C=20.0),
}

# 朝向标签与太阳辐射因子（与 BuildingCluster 一致）
_ORIENT_LABELS: tuple[str, ...] = ("S", "N", "E", "W")
_ORIENT_FACTORS: tuple[float, ...] = (1.0, 0.3, 0.55, 0.55)

# 与 BuildingCluster 共享的物理常数
_RHO_AIR: float = 1.2  # kg/m3
_CP_AIR: float = 1005.0  # J/(kg.K)
_H_INDOOR: float = 8.0  # W/(m2.K), 室内表面换热系数
_T_OUTDOOR_DESIGN: float = -10.0  # °C, 设计室外温度
_T_SUPPLY_DESIGN: float = 75.0  # °C, 设计供水温度
_M_DOT_CP_FACTOR: float = 2.0  # m_dot*cp = factor * emitter_UA

# 窗户综合传热系数 [W/(m2.K)]（2026-08-05 标定）。
# 物理依据：外墙 U 值只代表墙体本体；真实围护中 wwr 比例的窗面积是
# 主要导热路径（寒冷地区双玻窗 U ≈ 2.5，GB 50189 严寒/寒冷区 2.2-2.8）。
# 旧模型把整面墙按 U_wall 视为不透明体——围护导热被低估，自由运行
# （零供热）平衡温度虚高 ~2-3°C。按 wwr 加权：g_env = U_wall·(1-wwr)·wall
# + U_WIN·wwr·wall + U_roof·roof。
_U_WIN: float = 2.5  # W/(m2.K)


# ---------------------------------------------------------------------------
# 物理规格模型
# ---------------------------------------------------------------------------


class BuildingSpec(BaseModel):
    """单栋楼物理参数（直接来自 gpkg buildings 层）。

    ``zone_id`` 为**规划单元**标签（composer OPTICS 聚类结果），
    不是 thermanexus 的 ``ZoneConfig`` 概念。默认 ``"0"`` 表示单区。

    三级递阶（Phase 2）：``station_id`` 为原子单元（1 换热站 + 1 二次网，
    ~200 栋），``zone_id`` 为规划单元（~2000 栋），``super_zone_id``
    为 LP 单元（~10000 栋）。``station_id`` 缺省 ``"0"`` 时引擎回退到
    ``zone_id`` 分组（向后兼容：无 station_id 列的旧 gpkg/场景行为不变）。
    """

    building_id: str
    building_type: str = "residential"
    era: str | None = None
    floor_area_m2: float
    footprint_area_m2: float
    height_m: float
    n_floors: int = 1
    U_wall_W_per_m2K: float = 0.8
    U_roof_W_per_m2K: float = 0.5
    SHGC: float = 0.5
    ACH: float = 0.5
    is_heated: bool = True
    climate_zone: str = "2"
    zone_id: str = "0"
    station_id: str = "0"
    super_zone_id: str = "0"
    centroid_lon: float = 0.0
    centroid_lat: float = 0.0

    # ---- 逐栋热工/末端/时段/水力学补充（2026-08-10 spec）----
    terminal_type: str = "radiator"  # radiator/floor_heating/radiant_panel/warm_air/electric
    design_supply_return_C: str = "95/70"          # "95/70"、"85/60"、"75/50"、"45/35"
    radiator_exp_b: float = 0.3                    # 散热器指数 b（K=a·Δt^b）
    system_layout: str = "double_pipe"             # single_pipe/double_pipe、household/central
    radiant_reduction: float = 1.0                 # 辐射供暖修正 φ（地暖 0.8~0.9，其余 1.0）
    tn_C: float | None = None  # 室内设计温度 [°C]；None→BUILDING_TYPE_DEFAULTS 回退
    tn_range_C: float = 2.0                        # 室温允许波动 [°C]（MPC 可调空间）
    thermal_mass_kJ_per_m2K: float | None = None   # 逐栋热容；None→THERMAL_MASS_BY_ERA 查表
    internal_gains_W_per_m2: float | None = None   # 逐栋内热；None→BUILDING_TYPE_DEFAULTS
    ventilation_ratio: float = 0.0  # 通风新风负荷系数 Kt（公共/商业 0.3~0.5，住宅/工业 0）
    has_dhw: bool = True
    persons: int | None = None                     # 居住/使用人数（DHW 的 m 值）
    dhw_unit_L_per_person_day: float | None = None
    dhw_storage: bool = False                      # 有储水箱→平均小时量；无→最大小时量
    schedule_type: str = "residential_24h"
    schedule_seed: int | None = None               # None→类型级默认曲线（无扰动）
    connection_type: str = "direct"                # direct/water_ejector/mixing_pump/indirect
    indoor_pressure_drop_kPa: float = 15.0         # 室内系统压降需求（+10% 附加值后）
    design_flow_t_per_h: float | None = None       # 设计流量（热水 0.86Q/Δt；蒸汽 3.6Q/r）
    existing_or_planned: str = "existing"          # existing/planned
    metering_and_thermostat: bool = False          # 分户计量/温控阀（量调节可行性）

    # ---- 蓄冷（制冷段闭环，2026-08-12 spec：None 语义）----
    cold_storage_capacity_MWh: float | None = None
    """建筑蓄冷容量 [MWh 冷]；None = 无蓄冷（零容量）。"""
    cold_storage_power_MW: float | None = None
    """建筑最大充/放冷功率 [MW]；None = 无蓄冷。"""
    cold_storage_rte: float | None = None
    """蓄冷充放综合效率（round-trip）；None → 0.85。"""
    cold_storage_cop: float | None = None
    """充冷电耗 COP（电驱扩展预留）；None = 余热充能。"""

    # ---- 地板辐射采暖（教材§2 表1-13 地表面温度限值）----
    floor_heating_max_surface_temp_C: float = 29.0
    """地表面最高温度限值 [°C]（人员长期停留区域默认 29°C）。

    教材§2 表1-13 三档限值：
        - 人员长期停留区域：≤ 29°C（默认）
        - 人员短期停留区域：≤ 32°C
        - 无人区域：≤ 42°C
    """
    floor_heating_t_supply_C: float = 45.0
    """地板辐射供水温度 [°C]（典型 35~45°C）。"""

    model_config = {"extra": "ignore"}


class PipeSpec(BaseModel):
    """物理管段。"""

    pipe_id: str
    from_node: str
    to_node: str
    length_m: float
    diameter_mm: float
    roughness_mm: float = 0.0002

    model_config = {"extra": "ignore"}


class SourceSpec(BaseModel):
    """物理热源。"""

    source_id: str
    node: str
    technology: str
    capacity_MW: float
    cop_or_efficiency: float
    ramp_rate_pct_per_h: float = 0.1
    min_load_pct: float = 0.0
    fuel_type: str | None = None
    emission_factor_tCO2_per_MWh: float = 0.0

    model_config = {"extra": "ignore"}


class StorageSpec(BaseModel):
    """物理储热。"""

    storage_id: str
    node: str
    storage_type: str = "water_tank"
    capacity_MWh: float
    power_MW: float
    rte: float = 0.85
    self_discharge_rate_per_h: float = 0.002

    model_config = {"extra": "ignore"}


class NetworkDesign(BaseModel):
    """管网设计参数。

    字段语义与 ``contracts.scenario.NetworkParams`` 一致（同名同单位），
    这样 ``NetworkSimulator`` 可无缝切换至此类型而无需单位换算。
    """

    supply_temp_C: float = 75.0
    return_temp_C: float = 45.0
    ground_temp_C: float = 10.0
    heat_loss_coefficient_W_per_mK_default: float = 0.6

    model_config = {"extra": "ignore"}


class ComfortBounds(BaseModel):
    """室内舒适约束（用于观测 / 越限标记）。"""

    T_indoor_setpoint_C: float = 20.0
    T_indoor_min_C: float = 18.0
    T_indoor_max_C: float = 24.0

    model_config = {"extra": "ignore"}


class SimSpec(BaseModel):
    """仿真物理契约根节点。"""

    scenario_id: str
    city: str
    buildings: list[BuildingSpec] = Field(default_factory=list)
    pipes: list[PipeSpec] = Field(default_factory=list)
    sources: list[SourceSpec] = Field(default_factory=list)
    storage: list[StorageSpec] = Field(default_factory=list)
    network: NetworkDesign = Field(default_factory=NetworkDesign)
    comfort: ComfortBounds = Field(default_factory=ComfortBounds)

    model_config = {"extra": "ignore"}


# ---------------------------------------------------------------------------
# derived 规格（SimSpec 去掉 buildings，供 thermanexus 写入 / thermasim 读回）
# ---------------------------------------------------------------------------


class DerivedDesign(BaseModel):
    """thermanexus → thermasim 的设计产物（不含建筑，建筑来自 composed）。"""

    scenario_id: str
    city: str
    pipes: list[PipeSpec] = Field(default_factory=list)
    sources: list[SourceSpec] = Field(default_factory=list)
    storage: list[StorageSpec] = Field(default_factory=list)
    network: NetworkDesign = Field(default_factory=NetworkDesign)

    model_config = {"extra": "ignore"}


# ---------------------------------------------------------------------------
# 纯函数
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class RCParams:
    """单栋楼 2R1C 参数（由 ``envelope_to_rc`` 算出）。"""

    c_air: float  # J/K, 室内热容
    c_envelope: float  # J/K, 围护结构热容
    r_inf: float  # K/W, 渗透风热阻
    r_env_out: float  # K/W, 围护结构-室外热阻
    r_indoor_env: float  # K/W, 室内-围护结构热阻
    solar_base: float  # m2, 太阳有效采光面积（已含 wwr、SHGC，未含朝向）
    Q_int: float  # W, 内热源
    emitter_UA: float  # W/K, 散热器传热系数
    m_dot_cp: float  # W/K, 散热器流量×比热
    setpoint: float  # °C, 室内设定温度


# 层高标准高度 [m]（2026-08-16 P1-1 修复）：composer gpkg 缺 ``height_m``
# 列时 composer_bridge ``_DEFAULTS`` 以 3.0 兜底——该值是**层高**而非总高。
# 虚拟城市（无 GBA/OSM 高度数据）建筑 n_floors 1-6，旧公式按单层建模：
# 墙面积/体积低估 n_floors×，2R1C 损失系数虚低 → 温和季自由运行平衡温度
# 虚高（供热闭环 20→26.5°C 漂移、LP 拉回不可行——P1-1 批次 3 根因之一）。
DEFAULT_FLOOR_HEIGHT_M: float = 3.0


def building_total_height_m(b: BuildingSpec) -> float:
    """建筑总高 [m]——``height_m ≤ 3.0``（缺省/层高语义）且多层时补乘 n_floors。

    语义判定（2026-08-16 P1-1）：真实城市（GBA/OSM）的 ``height_m`` 是
    **总高**（如武汉中位 5.5 m ≈ 2 层）——直接采用；``height_m ≤ 3.0``
    说明数据是层高（虚拟城市 bridge 默认 3.0 或脏数据），多层建筑按
    ``3.0 × n_floors`` 还原总高（标准层高 3 m）。单层（n_floors ≤ 1）不变。
    """
    height = max(b.height_m, 1.0)
    if b.height_m <= DEFAULT_FLOOR_HEIGHT_M and b.n_floors > 1:
        return DEFAULT_FLOOR_HEIGHT_M * b.n_floors
    return height


def envelope_to_rc(b: BuildingSpec, ach_factor: float = 1.0) -> RCParams:
    """从围护结构参数直接算 2R1C（不查 archetype 表）。

    几何估算（gpkg 无 envelope_area / volume）：
        volume = footprint * height          （height = building_total_height_m——
                 height_m ≤ 3.0 且多层时按 3.0×n_floors 还原总高，见该函数）
        perimeter ≈ 4 * sqrt(footprint)（方形假设）
        wall_area = perimeter * height
        roof_area = footprint
        envelope_area = wall_area + roof_area
        g_env = U_wall * wall_area + U_roof * roof_area

    补充参数：逐栋值优先，缺失时查表回退——
        thermal_mass   ← thermal_mass_kJ_per_m2K 或 THERMAL_MASS_BY_ERA[era]
        internal_gains ← internal_gains_W_per_m2 或 BUILDING_TYPE_DEFAULTS[type]
        setpoint       ← tn_C（非 None 时）或 BUILDING_TYPE_DEFAULTS[type]
        wwr            ← BUILDING_TYPE_DEFAULTS[type]（无逐栋字段，查表）
    """
    footprint = max(b.footprint_area_m2, 1.0)
    height = building_total_height_m(b)

    volume = footprint * height
    perimeter = 4.0 * math.sqrt(footprint)
    wall_area = perimeter * height
    roof_area = footprint
    envelope_area = wall_area + roof_area

    # 热容：逐栋值优先，回退 THERMAL_MASS_BY_ERA 查表
    c_air = volume * _RHO_AIR * _CP_AIR
    if b.thermal_mass_kJ_per_m2K is not None:
        mass = float(b.thermal_mass_kJ_per_m2K)
    else:
        mass = THERMAL_MASS_BY_ERA.get(b.era, THERMAL_MASS_BY_ERA[None])
    c_envelope = mass * b.floor_area_m2 * 1000.0  # kJ -> J

    # 渗透风热阻——通风项按 ach_factor 折减（2026-08-14 制冷校准：
    # 空调运行期机械通风按新风量+热回收等效 ACH，与 thermanexus
    # ``data.demand._COOLING_ACH_FACTOR=0.4`` 同值同步——LP 需求与
    # sim 2R1C 导纳同口径，否则 LP 折减而 sim 全量通风 → 闭环观测违例）。
    # 默认 1.0 = 采暖/既有路径位级不变；building_ensemble 对制冷能力
    # 建筑传 ``_COOLING_ACH_FACTOR``。
    g_inf = volume * b.ACH * _RHO_AIR * _CP_AIR / 3600.0 * ach_factor
    r_inf = 1.0 / g_inf if g_inf > 1e-9 else 1e9

    # 太阳有效采光面积（wwr * SHGC * wall_area；朝向因子在 step 时乘）
    type_defaults = BUILDING_TYPE_DEFAULTS.get(
        b.building_type, BUILDING_TYPE_DEFAULTS["commercial"]
    )

    # 围护结构热阻（墙 + 屋顶并联）。墙体按 wwr 加权窗传导
    # （``_U_WIN``，2026-08-05 标定——见常量 docstring）。
    wwr = type_defaults.wwr
    g_env = (
        b.U_wall_W_per_m2K * wall_area * (1.0 - wwr)
        + _U_WIN * wall_area * wwr
        + b.U_roof_W_per_m2K * roof_area
    )
    r_env_out = 1.0 / g_env if g_env > 1e-9 else 1e9

    # 室内表面换热热阻
    g_conv = _H_INDOOR * envelope_area
    r_indoor_env = 1.0 / g_conv if g_conv > 1e-9 else 1e9

    solar_base = wall_area * type_defaults.wwr * b.SHGC

    # 内热源：逐栋值优先，回退 BUILDING_TYPE_DEFAULTS
    if b.internal_gains_W_per_m2 is not None:
        Q_int = float(b.internal_gains_W_per_m2) * b.floor_area_m2
    else:
        Q_int = type_defaults.internal_gains_W_per_m2 * b.floor_area_m2

    # 设定温度：逐栋 tn_C 优先（None 语义，20.0 是合法显式值），回退类型默认
    setpoint = float(b.tn_C) if b.tn_C is not None else type_defaults.setpoint_C
    Q_design = (g_env + g_inf) * (setpoint - _T_OUTDOOR_DESIGN)
    dT_design = _T_SUPPLY_DESIGN - setpoint
    emitter_UA = Q_design / dT_design if dT_design > 0 else max(Q_design, 0.0)
    m_dot_cp = emitter_UA * _M_DOT_CP_FACTOR

    return RCParams(
        c_air=c_air,
        c_envelope=c_envelope,
        r_inf=r_inf,
        r_env_out=r_env_out,
        r_indoor_env=r_indoor_env,
        solar_base=solar_base,
        Q_int=Q_int,
        emitter_UA=emitter_UA,
        m_dot_cp=m_dot_cp,
        setpoint=setpoint,
    )


def scenario_to_derived(
    scenario: ScenarioModel,
    capacities: dict[str, float],
    catalogue: TechnoEconomicConfig | None = None,
) -> DerivedDesign:
    """纯函数：thermanexus 的 ``ScenarioModel`` + LP 容量解 → derived 规格。

    Parameters
    ----------
    scenario : ScenarioModel
        优化后的场景配置（含 heat_source_sites、network.pipes、technology）。
    capacities : dict[str, float]
        LP 解出的各站点装机 ``{site_id: built_capacity_MW}``。
        若某 site_id 不在 capacities 中，回退到 ``max_capacity_mw``。
    catalogue : TechnoEconomicConfig or None
        技术目录（``source_params``/``storage_params`` 默认值）。
        ``ScenarioModel.technology`` 只存 override，完整参数 =
        catalogue 默认值 + override 合并。为 ``None`` 时使用硬编码回退值。

    Returns
    -------
    DerivedDesign
        供 ``derived_writer`` 序列化到 ``data/derived/{scenario_id}/``。
    """
    # 热源
    sources: list[SourceSpec] = []
    for site in scenario.spatial.heat_source_sites:
        # 储热类技术归入 storage（与 engine 一致）
        if site.technology in {
            "water_tank",
            "pit_storage",
            "borehole",
            "aquifer",
            "thermochemical",
        }:
            continue
        cap = capacities.get(site.id, site.max_capacity_mw)
        src_params = resolve_source_params(scenario, site.technology, catalogue)
        sources.append(
            SourceSpec(
                source_id=site.id,
                node=_site_node(site.id, scenario),
                technology=site.technology,
                capacity_MW=float(cap),
                cop_or_efficiency=float(src_params.efficiency),
                ramp_rate_pct_per_h=float(src_params.ramp_rate_pct_per_h),
                min_load_pct=float(src_params.min_load_pct),
                fuel_type=src_params.fuel_type,
                emission_factor_tCO2_per_MWh=float(src_params.emission_factor_tCO2_per_MWh),
            )
        )

    # 储热
    storage: list[StorageSpec] = []
    for site in scenario.spatial.heat_source_sites:
        if site.technology not in {
            "water_tank",
            "pit_storage",
            "borehole",
            "aquifer",
            "thermochemical",
        }:
            continue
        cap = capacities.get(site.id, site.max_capacity_mw)
        store_params = _resolve_storage_params(scenario, site.technology, catalogue)
        storage.append(
            StorageSpec(
                storage_id=site.id,
                node=_site_node(site.id, scenario),
                storage_type=site.technology,
                capacity_MWh=float(cap),
                power_MW=float(cap) * float(store_params.c_rate),
                rte=float(store_params.rte),
                self_discharge_rate_per_h=float(store_params.self_discharge_rate_per_h),
            )
        )

    # 管网
    pipes: list[PipeSpec] = []
    for idx, p in enumerate(scenario.spatial.network.pipes):
        pipes.append(
            PipeSpec(
                pipe_id=f"pipe_{idx}",
                from_node=p.from_zone,
                to_node=p.to_zone,
                length_m=float(p.length_m),
                diameter_mm=float(p.diameter_mm),
            )
        )

    # 管网设计参数
    net = scenario.network_params
    network = NetworkDesign(
        supply_temp_C=float(net.supply_temp_C),
        return_temp_C=float(net.return_temp_C),
        ground_temp_C=float(net.ground_temp_C),
        heat_loss_coefficient_W_per_mK_default=float(
            net.heat_loss_coefficient_W_per_mK_default
        ),
    )

    return DerivedDesign(
        scenario_id=scenario.meta.id,
        city="",
        pipes=pipes,
        sources=sources,
        storage=storage,
        network=network,
    )


# ---------------------------------------------------------------------------
# 内部辅助
# ---------------------------------------------------------------------------


# 储热技术集合（与 engine / forge 一致）
_STORAGE_TECHS: frozenset[str] = frozenset(
    {"water_tank", "pit_storage", "borehole", "aquifer", "thermochemical"}
)


# ---------------------------------------------------------------------------
# 技术默认参数表（与 thermasim.simulation.engine 的兜底表一致）
# 用于 scenario_to_derived 在 catalogue 为 None 且 override 不完整时兜底。
# ---------------------------------------------------------------------------


def _default_source_params(tech: str) -> dict[str, Any]:
    """Return sensible default source parameters for a technology key."""
    defaults: dict[str, dict[str, Any]] = {
        "gas_boiler": {
            "name": "gas_boiler",
            "efficiency": 0.90,
            "ramp_rate_pct_per_h": 0.5,
            "min_load_pct": 0.2,
            "fuel_type": "natural_gas",
            "emission_factor_tCO2_per_MWh": 0.2,
        },
        "coal_chp": {
            "name": "coal_chp",
            "efficiency": 0.85,
            "ramp_rate_pct_per_h": 0.03,
            "min_load_pct": 0.4,
            "fuel_type": "coal",
            "emission_factor_tCO2_per_MWh": 0.35,
        },
        "biomass_boiler": {
            "name": "biomass_boiler",
            "efficiency": 0.85,
            "ramp_rate_pct_per_h": 0.05,
            "min_load_pct": 0.3,
            "fuel_type": "biomass",
            "emission_factor_tCO2_per_MWh": 0.0,
        },
        "air_source_hp": {
            "name": "air_source_hp",
            "efficiency": 2.5,
            "ramp_rate_pct_per_h": 0.3,
            "min_load_pct": 0.1,
            "fuel_type": None,
            "emission_factor_tCO2_per_MWh": 0.0,
        },
        "water_source_hp": {
            "name": "water_source_hp",
            "efficiency": 3.5,
            "ramp_rate_pct_per_h": 0.2,
            "min_load_pct": 0.15,
            "fuel_type": None,
            "emission_factor_tCO2_per_MWh": 0.0,
        },
        "electric_boiler": {
            "name": "electric_boiler",
            "efficiency": 0.99,
            "ramp_rate_pct_per_h": 1.0,
            "min_load_pct": 0.0,
            "fuel_type": None,
            "emission_factor_tCO2_per_MWh": 0.0,
        },
        "geothermal": {
            "name": "geothermal",
            "efficiency": 4.0,
            "ramp_rate_pct_per_h": 0.1,
            "min_load_pct": 0.2,
            "fuel_type": None,
            "emission_factor_tCO2_per_MWh": 0.0,
        },
        "industrial_waste_heat": {
            "name": "industrial_waste_heat",
            "efficiency": 0.95,
            "ramp_rate_pct_per_h": 0.05,
            "min_load_pct": 0.5,
            "fuel_type": None,
            "emission_factor_tCO2_per_MWh": 0.0,
        },
        "solar_thermal": {
            "name": "solar_thermal",
            "efficiency": 0.7,
            "ramp_rate_pct_per_h": 1.0,
            "min_load_pct": 0.0,
            "fuel_type": None,
            "emission_factor_tCO2_per_MWh": 0.0,
        },
        "absorption_chiller": {
            # 溴化锂吸收式制冷（2026-08-14 制冷闭环）：热驱动制冷机组——
            # fuel-free（燃料价表不含 → 零燃料成本，LP 口径"免费源"），
            # efficiency = 热 COP（场景 optimization.absorption_cop 覆盖
            # 优先；默认 1.0 与 wuhan 场景一致）。此前回退 gas_boiler
            # （fuel_type=natural_gas）语义错误——燃料消耗被计入 + COP 0.9。
            "name": "absorption_chiller",
            "efficiency": 1.0,
            "ramp_rate_pct_per_h": 0.5,
            "min_load_pct": 0.1,
            "fuel_type": None,
            "emission_factor_tCO2_per_MWh": 0.0,
        },
    }
    if tech not in defaults:
        # S5 review：未知技术静默回落 gas_boiler 参数会掩盖数据错误——显式
        # warning 使回退可见（LP 技术名笔误、新技术未入表等）。
        logger.warning("未知技术 %s 回退 gas_boiler 物理参数", tech)
    return dict(defaults.get(tech, defaults["gas_boiler"]))


def _default_storage_params(tech: str) -> dict[str, Any]:
    """Return sensible default storage parameters for a technology key."""
    defaults: dict[str, dict[str, Any]] = {
        "water_tank": {
            "name": "water_tank",
            "storage_type": "water_tank",
            "capacity_MWh": 50.0,
            "power_MW": 10.0,
            "rte": 0.85,
            "self_discharge_rate_per_h": 0.001,
            "c_rate": 0.3,
        },
        "pit_storage": {
            "name": "pit_storage",
            "storage_type": "pit_storage",
            "capacity_MWh": 200.0,
            "power_MW": 30.0,
            "rte": 0.75,
            "self_discharge_rate_per_h": 0.002,
            "c_rate": 0.15,
        },
        "borehole": {
            "name": "borehole",
            "storage_type": "borehole",
            "capacity_MWh": 500.0,
            "power_MW": 20.0,
            "rte": 0.5,
            "self_discharge_rate_per_h": 0.0005,
            "c_rate": 0.04,
        },
        "aquifer": {
            "name": "aquifer",
            "storage_type": "aquifer",
            "capacity_MWh": 1000.0,
            "power_MW": 50.0,
            "rte": 0.7,
            "self_discharge_rate_per_h": 0.0003,
            "c_rate": 0.05,
        },
        "thermochemical": {
            "name": "thermochemical",
            "storage_type": "thermochemical",
            "capacity_MWh": 100.0,
            "power_MW": 20.0,
            "rte": 0.5,
            "self_discharge_rate_per_h": 0.0001,
            "c_rate": 0.2,
            "charge_temp_threshold_C": 150.0,
        },
    }
    return dict(defaults.get(tech, defaults["water_tank"]))


def _site_node(site_id: str, scenario: ScenarioModel) -> str:
    """把 site_id 映射到网络节点（zone_id）。

    site_id 形如 ``"site_{zone_id}_{tech}"`` 或 ``"storage_{zone_id}_{tech}"``。
    回退到第一个 zone 的 id。
    """
    for prefix in ("storage_", "site_"):
        if site_id.startswith(prefix):
            remainder = site_id[len(prefix):]
            zone_ids = [z.id for z in scenario.spatial.zones]
            best = ""
            for zid in zone_ids:
                if remainder.startswith(zid) and len(zid) > len(best):
                    best = zid
            if best:
                return best
            break
    return scenario.spatial.zones[0].id if scenario.spatial.zones else "0"


def resolve_source_params(
    scenario: ScenarioModel,
    technology: str,
    catalogue: TechnoEconomicConfig | None = None,
) -> SourceParams:
    """合并 默认表 + catalogue + override → 完整 SourceParams。

    优先级：override > catalogue > 默认表（``_default_source_params``）。
    保证即使 catalogue 为 ``None`` 且 override 只含部分字段，也能构造
    完整的 ``SourceParams``。

    ``catalogue`` 默认 ``None``（公开 API 默认值友好——大多数调用方只按
    技术名取默认表 + override 合并，无技术目录可传）。

    S5 review：从 ``_resolve_source_params`` 提为公开 API（orchestration
    闭环引擎物化 LP 定址热源时跨包消费，不再使用私有前缀）。
    """
    base: dict[str, Any] = _default_source_params(technology)
    if catalogue is not None and technology in catalogue.source_params:
        base.update(catalogue.source_params[technology].model_dump())
    override = _find_override(scenario.technologies.sources, technology)
    if override is not None:
        base.update(override.overrides)
    return SourceParams(**base)


# 向后兼容别名（旧内部调用面；新代码用公开名）
_resolve_source_params = resolve_source_params


def _resolve_storage_params(
    scenario: ScenarioModel,
    technology: str,
    catalogue: TechnoEconomicConfig | None,
) -> StorageParams:
    """合并 默认表 + catalogue + override → 完整 StorageParams。

    优先级：override > catalogue > 默认表（``_default_storage_params``）。
    """
    base: dict[str, Any] = _default_storage_params(technology)
    if catalogue is not None and technology in catalogue.storage_params:
        base.update(catalogue.storage_params[technology].model_dump())
    override = _find_override(scenario.technologies.storage, technology)
    if override is not None:
        base.update(override.overrides)
    return StorageParams(**base)


def _find_override(
    container: dict[str, TechnologyOverride], technology: str
) -> TechnologyOverride | None:
    """从 technology.sources / technology.storage 取某技术的 override。"""
    return container.get(technology)


# ---------------------------------------------------------------------------
# ScenarioModel → SimSpec 转换（向后兼容旧场景 JSON）
# ---------------------------------------------------------------------------


def scenario_to_sim_spec(
    scenario: ScenarioModel, capacities: dict[str, float] | None = None
) -> SimSpec:
    """把 thermanexus 的 ``ScenarioModel`` 转为 ``SimSpec``（向后兼容）。

    旧场景 JSON 用 archetype 直方图（``BuildingArchetypeRef``）描述建筑，
    这里按每栋 archetype 展开成代表楼（用 archetype 的围护结构参数 +
    ref 的总建筑面积）。展开粒度：每个 ``BuildingArchetypeRef`` 生成
    ``max(1, count)`` 栋代表楼，每栋面积 = ``total_floor_area_m2 / count``。

    Parameters
    ----------
    scenario : ScenarioModel
        旧场景配置。
    capacities : dict or None
        热源容量解。为 ``None`` 时回退到 ``max_capacity_mw``。
    """
    capacities = capacities or {}

    # 建筑：按 zone 展开 archetype 直方图
    buildings: list[BuildingSpec] = []
    for zone in scenario.spatial.zones:
        for ref in zone.building_archetypes:
            archetype: BuildingArchetype | None = ARCHETYPES.get(ref.type)
            if archetype is None:
                continue
            count = max(1, int(ref.count))
            floor_per_building = (
                ref.total_floor_area_m2 / count
                if count > 0
                else ref.total_floor_area_m2
            )
            # footprint 估算：假设每层 ~ floor_per_building / n_floors，方形
            n_floors = max(1, int(archetype.floor_area_m2 / 100.0))
            footprint = floor_per_building / n_floors if n_floors > 0 else floor_per_building
            height = 3.0 * n_floors
            for i in range(count):
                buildings.append(
                    BuildingSpec(
                        building_id=f"{zone.id}_{ref.type}_{i}",
                        building_type=_archetype_to_building_type(ref.type),
                        era=None,
                        floor_area_m2=round(floor_per_building, 2),
                        footprint_area_m2=round(footprint, 2),
                        height_m=round(height, 2),
                        n_floors=n_floors,
                        U_wall_W_per_m2K=archetype.U_wall_W_per_m2K,
                        U_roof_W_per_m2K=archetype.U_wall_W_per_m2K,
                        SHGC=archetype.shgc,
                        ACH=archetype.ach_total,
                        is_heated=True,
                        zone_id=zone.id,
                    )
                )

    derived = scenario_to_derived(scenario, capacities)

    return SimSpec(
        scenario_id=scenario.meta.id,
        city="",
        buildings=buildings,
        pipes=derived.pipes,
        sources=derived.sources,
        storage=derived.storage,
        network=derived.network,
    )


def _archetype_to_building_type(archetype_key: str) -> str:
    """把 archetype 名映射回 building_type（gpkg 用）。"""
    key = archetype_key.lower()
    if "residential" in key:
        return "residential"
    if "commercial" in key or "public" in key:
        return "commercial"
    if "industrial" in key:
        return "industrial"
    return "commercial"  # 保守回退


__all__ = [
    # 查表
    "THERMAL_MASS_BY_ERA",
    "BUILDING_TYPE_DEFAULTS",
    "BuildingTypeDefaults",
    "_ORIENT_LABELS",
    "_ORIENT_FACTORS",
    # 物理规格
    "BuildingSpec",
    "PipeSpec",
    "SourceSpec",
    "StorageSpec",
    "NetworkDesign",
    "ComfortBounds",
    "SimSpec",
    "DerivedDesign",
    # 纯函数
    "RCParams",
    "envelope_to_rc",
    "resolve_source_params",
    "scenario_to_derived",
    "scenario_to_sim_spec",
]
