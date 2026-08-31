"""thermanexus 与 thermasim 之间的共享数据契约。

仅依赖 Pydantic v2 与 NumPy——不依赖 Pyomo、FastAPI 或任何项目内部包。
thermanexus、thermasim、composer 均从此处导入，以确保使用相同的数据语言。

包结构：
    scenario.py    — 场景配置模式（权威定义）+ scenario_to_config()
    config_defaults.py — 共享配置默认常量（纯 Python，零依赖）
    boundary.py    — 气象、热需求、电价数据格式
    mpc.py         — MPC 控制指令与状态观测协议
    physical.py    — composer 物理世界数据 schema（BuildingRecord 等）
    pipe_physics.py — 单源化管道物理基座（物性常量 + 水力公式，纯 stdlib）
    archetypes.py  — 权威建筑原型目录（ARCHETYPES, ARCHETYPES_ZONE_AGGREGATED）
    model_input.py — 纯数据注入接口（ModelInput dataclass）
    schedule.py    — 时变需求曲线纯函数（occupancy/DHW/质调节，seed 确定性重建）
"""

from contracts.archetypes import ARCHETYPES, ARCHETYPES_ZONE_AGGREGATED
from contracts.network_node import NetworkNode, StationNode
from contracts.boundary import (
    DemandProfile,
    ElectricityPriceCurve,
    GeneratedScenario,
    WeatherProfile,
)
from contracts.config_defaults import (
    DEFAULT_AREA_PRICE_CNY_PER_M2_YEAR,
    DEFAULT_CARBON_PRICE_CNY_PER_T,
    DEFAULT_COMFORT_T_MAX_C,
    DEFAULT_COMFORT_T_MIN_C,
    DEFAULT_INDOOR_SETPOINT_C,
    NATIONAL_BIOMASS_PRICE_CNY,
    NATIONAL_COAL_PRICE_CNY,
    NATIONAL_ELECTRICITY_PRICE_CNY_PER_MWH,
    NATIONAL_GAS_PRICE_CNY,
    SYNTHETIC_T_OUTDOOR_C,
    SYNTHETIC_WIND_SPEED_M_PER_S,
)
from contracts.fingerprint import stable_hash
from contracts.model_input import ModelInput
from contracts.mpc import ControlCommand, NoiseFlags, Observation
from contracts.physical import (
    GB50736_ZONE_NAME,
    BranchPipeRecord,
    BuildingRecord,
    DemandNodeRecord,
    Demographics,
    EnergyPriceProfile,
    LandUseRecord,
    MonthlyNormals,
    OutdoorDesignParams,
    RoadSegmentRecord,
    SystemParams,
    TypicalYearHourly,
    gb50736_zone_name,
)
from contracts.physical import (
    WeatherProfile as ComposerWeatherProfile,
)
from contracts.pipe_physics import (
    CP_J_PER_KG_K,
    DN_MM,
    DN_VELOCITY_LIMIT_THRESHOLD_MM,
    FRICTION_LIMIT_PA_PER_M,
    GAMMA_M2_PER_S,
    K_MM,
    RHO_KG_PER_M3,
    VELOCITY_LIMIT_M_PER_S,
    diameter_for_flow_mm,
    pipe_cost_cny_per_m,
    specific_friction_pa_per_m,
    v_max_dual_index,
    vel_cap_mw,
)
from contracts.scenario import (
    AggregatorConfig,
    BuildingArchetype,
    BuildingArchetypeRef,
    BuildingStats,
    CityType,
    ComfortConfig,
    Config,
    EconomicParams,
    FuelPrices,
    HeatingCurve,
    HeatingSeason,
    HeatSourceSite,
    LegacyNetworkConfig,
    LegacyPipeDef,
    LowTempNetworkConfig,
    NetworkConfig,
    NetworkParams,
    OptimizationConfig,
    PipeDef,
    PricingModel,
    ReuseScoringConfig,
    ScenarioMeta,
    ScenarioModel,
    SitingConstraints,
    SourceParams,
    SpatialConfig,
    StationDef,
    StorageParams,
    SubstationDef,
    SuperZoneConfig,
    TechnoEconomicConfig,
    TechnologyConfig,
    TechnologyOverride,
    TemporalConfig,
    ZoneConfig,
    load_techno_economic,
    scenario_to_config,
)
from contracts.schedule import (
    WEEKEND_FACTOR,
    dhw_hourly_factor,
    occupancy_curve,
    parse_design_temps,
    quality_adjust_curve,
    quality_adjust_return_curve,
)
from contracts.sim_spec import (
    BUILDING_TYPE_DEFAULTS,
    THERMAL_MASS_BY_ERA,
    BuildingSpec,
    BuildingTypeDefaults,
    ComfortBounds,
    DerivedDesign,
    NetworkDesign,
    PipeSpec,
    RCParams,
    SimSpec,
    SourceSpec,
    StorageSpec,
    envelope_to_rc,
    scenario_to_derived,
    scenario_to_sim_spec,
)
from contracts.weather import WeatherForecast

__all__ = [
    # Fingerprint (共享散列原语)
    "stable_hash",
    # Config defaults (共享配置默认常量)
    "DEFAULT_AREA_PRICE_CNY_PER_M2_YEAR",
    "DEFAULT_CARBON_PRICE_CNY_PER_T",
    "DEFAULT_COMFORT_T_MAX_C",
    "DEFAULT_COMFORT_T_MIN_C",
    "DEFAULT_INDOOR_SETPOINT_C",
    "NATIONAL_BIOMASS_PRICE_CNY",
    "NATIONAL_COAL_PRICE_CNY",
    "NATIONAL_ELECTRICITY_PRICE_CNY_PER_MWH",
    "NATIONAL_GAS_PRICE_CNY",
    "SYNTHETIC_T_OUTDOOR_C",
    "SYNTHETIC_WIND_SPEED_M_PER_S",
    # Archetypes
    "ARCHETYPES",
    "ARCHETYPES_ZONE_AGGREGATED",
    # Scenario loader
    "load_techno_economic",
    # Scenario (Pydantic models)
    "AggregatorConfig",
    "BuildingArchetype",
    "BuildingArchetypeRef",
    "BuildingStats",
    "CityType",
    "ComfortConfig",
    "Config",
    "EconomicParams",
    "FuelPrices",
    "HeatingCurve",
    "HeatingSeason",
    "HeatSourceSite",
    "LegacyNetworkConfig",
    "LegacyPipeDef",
    "LowTempNetworkConfig",
    "NetworkConfig",
    "NetworkParams",
    "OptimizationConfig",
    "PipeDef",
    "PricingModel",
    "ReuseScoringConfig",
    "ScenarioMeta",
    "ScenarioModel",
    "SitingConstraints",
    "SourceParams",
    "SpatialConfig",
    "StationDef",
    "StorageParams",
    "SubstationDef",
    "SuperZoneConfig",
    "TechnoEconomicConfig",
    "TechnologyConfig",
    "TechnologyOverride",
    "TemporalConfig",
    "ZoneConfig",
    "scenario_to_config",
    # SimSpec (物理仿真契约)
    "BUILDING_TYPE_DEFAULTS",
    "THERMAL_MASS_BY_ERA",
    "BuildingSpec",
    "BuildingTypeDefaults",
    "ComfortBounds",
    "DerivedDesign",
    "NetworkDesign",
    "PipeSpec",
    "RCParams",
    "SimSpec",
    "SourceSpec",
    "StorageSpec",
    "envelope_to_rc",
    "scenario_to_derived",
    "scenario_to_sim_spec",
    # Boundary
    "DemandProfile",
    "ElectricityPriceCurve",
    "GeneratedScenario",
    "WeatherForecast",
    "WeatherProfile",
    # MPC
    "ControlCommand",
    "NoiseFlags",
    "Observation",
    # ModelInput
    "ModelInput",
    # Physical (composer)
    "BranchPipeRecord",
    "BuildingRecord",
    "Demographics",
    "DemandNodeRecord",
    "EnergyPriceProfile",
    "GB50736_ZONE_NAME",
    "LandUseRecord",
    "MonthlyNormals",
    "OutdoorDesignParams",
    "RoadSegmentRecord",
    "SystemParams",
    "TypicalYearHourly",
    "ComposerWeatherProfile",
    # GB 50736 climate-zone lookup
    "gb50736_zone_name",
    # Pipe physics (单源化管道物理基座)
    "CP_J_PER_KG_K",
    "DN_MM",
    "DN_VELOCITY_LIMIT_THRESHOLD_MM",
    "FRICTION_LIMIT_PA_PER_M",
    "GAMMA_M2_PER_S",
    "K_MM",
    "RHO_KG_PER_M3",
    "VELOCITY_LIMIT_M_PER_S",
    "diameter_for_flow_mm",
    "pipe_cost_cny_per_m",
    "specific_friction_pa_per_m",
    "v_max_dual_index",
    "vel_cap_mw",
    # Schedule (时变需求曲线)
    "WEEKEND_FACTOR",
    "dhw_hourly_factor",
    "occupancy_curve",
    "parse_design_temps",
    "quality_adjust_curve",
    "quality_adjust_return_curve",
]
