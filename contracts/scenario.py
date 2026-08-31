"""场景配置的权威 Pydantic 数据模型。

通过 contracts/ 包在 thermanexus 与 thermasim 之间共享。
仅依赖 Pydantic——不从 thermanexus 或 thermasim 导入任何模块。

模型按三个层次组织：

1. **基础参数对象**——``SourceParams``、``StorageParams``、
   ``BuildingArchetype``、``SitingConstraints``、``EconomicParams``、
   ``NetworkParams``。

2. **场景组合对象**——``ZoneConfig``、``PipeDef``、
   ``TechnologyOverride`` 等。

3. **根模型与 IO**——``ScenarioModel`` 是验证自包含场景 JSON 文件的
   根 Pydantic 模型。``scenario_to_config()`` 从中提取扁平的
   ``Config`` 对象。
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from contracts.config_defaults import (
    DEFAULT_AREA_PRICE_CNY_PER_M2_YEAR,
    DEFAULT_CARBON_PRICE_CNY_PER_T,
    DEFAULT_COMFORT_T_MAX_C,
    DEFAULT_COMFORT_T_MIN_C,
    DEFAULT_INDOOR_SETPOINT_C,
)

# ============================================================================
# 1. Primitive parameter objects — consumed by physics/ and optimisation/
# ============================================================================


class SourceParams(BaseModel):
    """Techno-economic parameters for a single heat source technology.

    These are the *catalogue* defaults, read from ``techno_economic.yaml``.
    Per-scenario overrides live in ``TechnologyOverride.overrides`` inside the
    scenario JSON, not here.

    Attributes
    ----------
    name : str
        Unique identifier, e.g. ``"coal_chp"``, ``"air_source_hp"``.
    grade : Literal["high", "medium", "low"]
        Temperature grade.  "high" sources can supply ≥90 °C, "medium" can
        supply 60–90 °C, "low" can supply ≤60 °C.
    source_type : Literal["existing", "new", "must_run"]
        Operational category: "existing" is a legacy asset, "new" is a
        candidate for investment, "must_run" cannot be shut down.
    capex_CNY_per_kW : float
        Capital expenditure per kW of installed capacity [CNY/kW].
    opex_fixed_CNY_per_kW_year : float
        Fixed annual O&M cost [CNY/(kW·year)].
    opex_variable_CNY_per_MWh : float
        Variable O&M cost per unit of heat output [CNY/MWh].
    lifetime_years : int
        Economic lifetime for annualisation [years].
    efficiency : float
        Nominal thermal efficiency (dimensionless, 0–1).  For heat pumps
        this is the design COP at rated conditions; actual COP varies with
        ambient and supply temperatures.
    ramp_rate_pct_per_h : float
        Maximum ramp rate as fraction of installed capacity per hour [1/h].
        E.g. 0.03 = 3 %/h.
    min_load_pct : float
        Minimum stable output as fraction of installed capacity (0–1).
    max_load_mw : float
        Maximum thermal output [MW].  Acts as a default cap; per-scenario
        siting constraints may further restrict this.
    fuel_type : str or None
        Fuel identifier, e.g. ``"coal"``, ``"natural_gas"``, ``"biomass"``.
        ``None`` for fuel-free sources (solar, waste heat, electric boiler).
    emission_factor_tCO2_per_MWh : float
        Direct CO₂ emission factor for fuel combustion [tCO₂/MWh fuel].
        Zero for fuel-free sources (grid emissions are accounted separately
        via ``EconomicParams.grid_emission_factor_tCO2_per_MWh``).
    biomass_annual_mwh : float or None
        Annual biomass supply cap [MWh] for biomass-fired sources.
        ``None`` = no supply constraint (default).  When set, the LP
        total annual heat output from this source is capped at this value,
        reflecting feedstock availability within economic transport radius.
    biomass_monthly_availability : list[float] or None
        Monthly availability coefficients [0–1] (12 values), reflecting
        seasonal harvest patterns (e.g. post-autumn straw surge).
        ``None`` = uniform availability.  When set, each timestep's
        output is scaled by its month's coefficient.
    decay_schedule : list[float] or None
        Annual capacity decay factors (multiplicative), e.g.
        ``[1.0, 0.95, 0.9, ...]``.  Index 0 = year 1 (no decay).  When
        set, the LP capacity for this source is scaled by the first-year
        factor at model build time.  Full multi-year support (per-year
        capacity tracking) is deferred — see TODO in ``_base_model.py``.
    power_to_heat_ratio : float or None
        Back-pressure power-to-heat ratio for CHP units (alpha in the
        convex-hull coupling constraint).  ``None`` uses the physics-layer
        default (0.20 coal CHP / 0.60 gas CHP).
    """

    name: str
    grade: Literal["high", "medium", "low"] = "medium"
    source_type: Literal["existing", "new", "must_run"] = "new"
    capex_CNY_per_kW: float = 0.0
    opex_fixed_CNY_per_kW_year: float = 0.0
    opex_variable_CNY_per_MWh: float = 0.0
    lifetime_years: int = 20
    efficiency: float = 0.9
    ramp_rate_pct_per_h: float = 0.1
    min_load_pct: float = 0.0
    max_load_mw: float = 100.0
    fuel_type: str | None = None
    emission_factor_tCO2_per_MWh: float = 0.0
    biomass_annual_mwh: float | None = None
    biomass_monthly_availability: list[float] | None = None
    decay_schedule: list[float] | None = None
    power_to_heat_ratio: float | None = None
    distance_to_network_m: float = 0.0
    """接入既有管网的距离 [m]——0 = 本地无需扩展（利旧空间维度）。"""

    intermittent: bool = False
    """天气约束源标记——时间匹配度识别用；按可用性限出力（太阳能/风电/
    工业余热）时置 True；``source_type == "must_run"`` 不依赖此字段。"""

    model_config = ConfigDict(extra="ignore")


class StorageParams(BaseModel):
    """Techno-economic parameters for a single thermal storage technology.

    These are the *catalogue* defaults.  Four storage types are supported
    (see ``type`` field).  The LP auto-selects among enabled types based on
    cost and exergy compatibility.

    Attributes
    ----------
    name : str
        Unique identifier, e.g. ``"water_tank"``, ``"pit_storage"``.
    storage_type : Literal["water_tank", "pit_storage", "borehole", "aquifer", "thermochemical"]
        Storage technology type.
    capex_CNY_per_kWh : float
        Capital expenditure per kWh of storage capacity [CNY/kWh].
    opex_fixed_CNY_per_kWh_year : float
        Fixed annual O&M cost [CNY/(kWh·year)].
    lifetime_years : int
        Economic lifetime for annualisation [years].
    rte : float
        Round-trip efficiency (dimensionless, 0–1).  Accounts for heat loss
        during charge-store-discharge cycle.
    self_discharge_rate_per_h : float
        Fraction of stored energy lost per hour [1/h].
    c_rate : float
        Maximum charge/discharge rate as fraction of capacity per hour [1/h].
    capacity_MWh : float
        Default storage capacity [MWh].
    power_MW : float
        Default charge/discharge power rating [MW].
    charge_temp_threshold_C : float or None
        Minimum source temperature required for charging [°C].  Only
        relevant for thermochemical storage (≥150 °C).
    """

    name: str
    storage_type: Literal[
        "water_tank", "pit_storage", "borehole", "aquifer", "thermochemical"
    ] = "water_tank"
    capex_CNY_per_kWh: float = 0.0
    opex_fixed_CNY_per_kWh_year: float = 0.0
    lifetime_years: int = 20
    rte: float = 0.85
    self_discharge_rate_per_h: float = 0.002
    c_rate: float = 0.3
    capacity_MWh: float = 100.0
    power_MW: float = 30.0
    charge_temp_threshold_C: float | None = None

    model_config = ConfigDict(extra="ignore")


class SitingConstraints(BaseModel):
    """Spatial siting constraints for one zone.

    Each zone carries a ``siting`` object in the scenario JSON.  The
    constraint factory reads these per-zone caps and sets capacity upper
    bounds — unavailable technologies get zero cap, the LP naturally
    excludes them.  Adding a new spatial constraint requires only a new key
    here; no LP code change.

    Attributes
    ----------
    solar_max_mw : float
        Maximum solar thermal capacity installable in this zone [MW].
        Default 0.0 disables solar unless overridden.
    water_source_available : bool
        Whether a suitable water body (river, lake, sewage) exists for
        water-source heat pumps.
    waste_heat_max_mw : float
        Maximum recoverable industrial waste heat [MW].
    aquifer_available : bool
        Whether a suitable aquifer exists for ATES.
    borehole_available : bool
        Whether suitable geology exists for BTES borehole drilling.
    gas_available : bool
        Whether natural gas pipeline infrastructure reaches this zone.
        Remote/rural zones far from the urban core typically lack gas
        distribution; setting this to ``false`` zeroes the capacity upper
        bound of gas-fired technologies (gas_chp, gas_boiler) via the
        C10 siting constraint factory.  Defaults to ``true`` (urban
        assumption) so existing scenarios are unaffected.
    """

    solar_max_mw: float = 0.0
    water_source_available: bool = False
    waste_heat_max_mw: float = 0.0
    aquifer_available: bool = False
    borehole_available: bool = False
    gas_available: bool = True

    model_config = ConfigDict(extra="ignore")


class BuildingArchetype(BaseModel):
    """1R1C thermal parameters for a building archetype.

    Mirrors the fields of ``thermanexus.physics.building.BuildingParams``
    (a ``@dataclass``) but as a Pydantic model so it can participate in
    JSON validation and serialisation.

    The physics module consumes ``BuildingParams`` at runtime; conversion
    from this model to the dataclass is a simple ``**dict()`` unpack.

    Attributes
    ----------
    floor_area_m2 : float
        Heated floor area per building [m²].
    envelope_area_m2 : float
        Total envelope area in contact with outdoor air [m²].
    volume_m3 : float
        Heated building volume [m³].
    U_wall_W_per_m2K : float
        Area-weighted average envelope U-value [W/(m²·K)].
    shgc : float
        Solar Heat Gain Coefficient of windows (dimensionless, 0–1).
    window_to_wall_ratio : float
        Ratio of window area to envelope area (dimensionless).
    ach_total : float
        Total air change rate (infiltration + mechanical ventilation) [1/h].
    internal_gains_W_per_m2 : float
        Average internal heat gain density [W/m² floor area].
    thermal_mass_kJ_per_m2K : float
        Effective thermal capacitance per unit floor area [kJ/(m²·K)].
    T_indoor_setpoint : float
        Indoor air temperature setpoint [°C].
    """

    floor_area_m2: float = 100.0
    envelope_area_m2: float = 250.0
    volume_m3: float = 300.0
    U_wall_W_per_m2K: float = 1.0
    shgc: float = 0.6
    window_to_wall_ratio: float = 0.2
    ach_total: float = 0.5
    internal_gains_W_per_m2: float = 5.0
    thermal_mass_kJ_per_m2K: float = 200.0
    # 平行值：contracts/sim_spec.py BUILDING_TYPE_DEFAULTS.setpoint_C = 20.0。
    T_indoor_setpoint: float = DEFAULT_INDOOR_SETPOINT_C

    # 热负荷修正率（教材式1-14，默认0=不修正，向后兼容）
    # Q'₁ = (1+x_jx)(1+x_g)·ΣαKF(t_n−t_w')(1+x_ch+x_f)
    x_ch: float = 0.0  # 朝向修正率（北0~10%，南-15~-30%）
    x_f: float = 0.0  # 风力附加率（5~10%，不避风高地/河边/海岸/旷野）
    x_g: float = 0.0  # 高度附加率（>4m每米+2%，总≤15%）
    x_jx: float = 0.0  # 间歇附加率（仅白天使用+20%，不经常使用+30%）

    # 冷风渗透缝隙法参数（教材式1-15/1-16，默认0=不计算）
    crack_length_m: float = 0.0  # 缝隙总长度 [m]
    crack_width_mm: float = 0.0  # 缝隙宽度 [mm]
    crack_orientation_factor: float = 1.0  # 朝向修正系数 n

    model_config = ConfigDict(extra="ignore")


class FuelPrices(BaseModel):
    """Fuel price dictionary used inside ``EconomicParams``.

    All prices in CNY per MWh of fuel lower heating value (LHV).  Prices
    are annual averages; TOU variation applies only to electricity.

    Attributes
    ----------
    natural_gas_CNY_per_MWh : float
        Natural gas price [CNY/MWh LHV].
    biomass_CNY_per_MWh : float
        Biomass fuel price (pellets or chips) [CNY/MWh LHV].
    coal_CNY_per_MWh : float
        Coal price [CNY/MWh LHV].
    """

    natural_gas_CNY_per_MWh: float
    biomass_CNY_per_MWh: float
    coal_CNY_per_MWh: float

    model_config = ConfigDict(extra="ignore")


class EconomicParams(BaseModel):
    """Economic parameters for a scenario.

    Supports both flat and time-of-use electricity pricing.  When
    ``electricity_price_profile`` is ``None`` the flat price is used for all
    hours.  TOU prices are significant for heat pump dispatch and storage
    arbitrage (China's C&I TOU ratio can reach 3:1).

    Attributes
    ----------
    discount_rate : float
        Annual discount rate for levelised cost calculations (0.05 = 5 %).
    fuel_prices : FuelPrices
        Per-fuel prices.
    electricity_price_CNY_per_MWh : float
        Flat electricity price [CNY/MWh].
    electricity_price_profile : list[float] or None
        Hourly-varying electricity price [CNY/MWh].  Length must equal
        ``|T|`` (the number of hours in the simulation period) when set.
        ``None`` means use the flat price for all hours.
    grid_emission_factor_tCO2_per_MWh : float
        Grid-average CO₂ emission factor [tCO₂/MWh electricity].
    carbon_price_CNY_per_tCO2 : float
        Carbon price for emissions costing [CNY/tCO₂].  Default 0.0.
    peak_shaving_compensation_CNY_per_MWh : float
        Peak-shaving compensation paid per MWh of thermal storage discharge
        during electricity peak windows [CNY/MWh].  Default 0.0 (disabled).
        以电定热：供热系统作为电力系统柔性资源（审查 F12——只对电驱动
        储热放电计收益；F1——本批只做冬季高峰窗口的调峰部分）。
    curtailment_windows : list[list[int]] or None
        Curtailment windows as ``[start_hour, end_hour]`` pairs.  ``None``
        means no curtailment.  Reserved for layer 2 (full-year chronology,
        review F1/F13)——弃电电价覆盖常态（非叠加），本批不启用。
    curtailment_price_CNY_per_MWh : float or None
        Electricity price during curtailment windows [CNY/MWh].  ``None``
        means no curtailment pricing.  Reserved for layer 2.
    """

    discount_rate: float
    fuel_prices: FuelPrices
    electricity_price_CNY_per_MWh: float
    grid_emission_factor_tCO2_per_MWh: float
    electricity_price_profile: list[float] | None = None
    # 契约层"未指定"语义（0.0 = 不激活碳税项）；forge 装配默认在
    # data/config/scenario_defaults.yaml = 80.0——值不同是语义分层，非漂移。
    carbon_price_CNY_per_tCO2: float = DEFAULT_CARBON_PRICE_CNY_PER_T
    # 以电定热（2026-08-09，讲座差异化叙事）：供热系统作为电力系统柔性
    # 资源——储热/电锅炉在电力高峰放电获调峰补偿（冬季高峰窗口，供热季
    # 内可行——审查 F1 限定调峰先行、弃电随层 2）；弃电时段电价覆盖常态
    # （防双重计数，审查 F13——本批字段预留，随层 2 全季时域落地后启用）。
    peak_shaving_compensation_CNY_per_MWh: float = 0.0
    curtailment_windows: list[list[int]] | None = None  # [[start_h, end_h], ...]（弃电随层 2 启用）
    curtailment_price_CNY_per_MWh: float | None = None
    peak_demand_limit_MW: float | None = None
    # ^ 电网交互峰值需求上限 [MW]（以电定热调峰——高峰窗口购电功率上限，
    #   强制模型低谷蓄热/高峰放热）。None = 不激活（向后兼容）。仅运行 LP 生效
    #   （投资 LP 无 x_grid_import 变量）。

    model_config = ConfigDict(extra="ignore")


class HeatingCurve(BaseModel):
    """Linear heating curve: outdoor temperature to supply temperature (GB 50736).

    Provides a piecewise-linear mapping from ambient outdoor temperature to
    required supply temperature, clamped at the design endpoints.  Different
    emission types (radiator, floor heating, fan coil) use different default
    curves per GB 50736 design conventions.

    Attributes
    ----------
    T_amb_low : float
        Outdoor design temperature (coldest) [C].
    T_sup_high : float
        Supply temperature at T_amb_low [C].
    T_amb_high : float
        Outdoor temperature above which heating stops [C].
    T_sup_low : float
        Supply temperature at T_amb_high (minimum supply) [C].
    """

    T_amb_low: float
    T_sup_high: float
    T_amb_high: float
    T_sup_low: float

    model_config = ConfigDict(extra="ignore")

    def t_supply(self, t_ambient: float) -> float:
        """Linear interpolation between the two design points, then clamp.

        Parameters
        ----------
        t_ambient : float
            Outdoor ambient temperature [C].

        Returns
        -------
        float
            Required supply temperature [C], clamped to [T_sup_low, T_sup_high].
        """
        delta_t = self.T_amb_high - self.T_amb_low
        if delta_t < 1e-9:
            # Degenerate case: single-point design, return midpoint.
            return 0.5 * (self.T_sup_high + self.T_sup_low)
        if t_ambient <= self.T_amb_low:
            return self.T_sup_high
        if t_ambient >= self.T_amb_high:
            return self.T_sup_low
        fraction = (self.T_amb_high - t_ambient) / delta_t
        return self.T_sup_low + fraction * (self.T_sup_high - self.T_sup_low)

    @classmethod
    def default_for(cls, emission_type: str) -> HeatingCurve:
        """Look up the default heating curve for a given emission type.

        Falls back to the radiator curve for unknown emission types.

        Parameters
        ----------
        emission_type : str
            One of ``"radiator"``, ``"floor_heating"``, ``"fan_coil"``.

        Returns
        -------
        HeatingCurve
        """
        return _DEFAULT_HEATING_CURVES.get(
            emission_type, _DEFAULT_HEATING_CURVES["radiator"]
        )

    def t_return(self, t_ambient: float) -> float:
        """Return-water temperature estimate (linear approximation).

        Uses the same linear interpolation as ``t_supply`` but offset by
        a typical supply-return temperature difference.  This is a
        simplified estimate; for precise return-water scheduling, use
        ``contracts.schedule.quality_adjust_return_curve``.

        Parameters
        ----------
        t_ambient : float
            Outdoor ambient temperature [°C].

        Returns
        -------
        float
            Estimated return-water temperature [°C].
        """
        # Approximate: return water ≈ supply − 20°C (typical ΔT),
        # clamped to reasonable bounds.
        supply = self.t_supply(t_ambient)
        return max(supply - 20.0, 10.0)

    @classmethod
    def resolve(cls, network_params: NetworkParams) -> HeatingCurve:
        """Resolve the heating curve from NetworkParams.

        Precedence: explicit ``heating_curve`` override, then lookup via
        ``emission_type`` in the default catalogue.  Unknown emission types
        trigger a warning and fall back to the radiator curve.

        Parameters
        ----------
        network_params : NetworkParams
            Network physical parameters carrying ``heating_curve`` and
            ``emission_type``.

        Returns
        -------
        HeatingCurve
        """
        if network_params.heating_curve is not None:
            return network_params.heating_curve
        curve = _DEFAULT_HEATING_CURVES.get(network_params.emission_type)
        if curve is None:
            import warnings
            warnings.warn(
                f"Unknown emission_type={network_params.emission_type!r}; "
                f"falling back to radiator curve",
                stacklevel=2,
            )
            return _DEFAULT_HEATING_CURVES["radiator"]
        return curve


_DEFAULT_HEATING_CURVES: dict[str, HeatingCurve] = {
    "radiator": HeatingCurve(
        T_amb_low=-15, T_sup_high=95, T_amb_high=20, T_sup_low=30,
    ),
    "floor_heating": HeatingCurve(
        T_amb_low=-15, T_sup_high=55, T_amb_high=20, T_sup_low=15,
    ),
    "fan_coil": HeatingCurve(
        T_amb_low=-15, T_sup_high=60, T_amb_high=20, T_sup_low=10,
    ),
}


class NetworkParams(BaseModel):
    """Physical parameters for the district heating network.

    These apply to all pipes in the primary network unless a specific pipe
    has per-pipe overrides.

    Attributes
    ----------
    supply_temp_C : float
        Design supply temperature at the heat source outlet [°C].
    return_temp_C : float
        Design return temperature at the heat source inlet [°C].
    return_temp_min_C : float
        Minimum allowable return temperature [°C] (bounds x_return_temp Var).
        Default 25.0.
    return_temp_max_C : float
        Maximum allowable return temperature [°C] (bounds x_return_temp Var).
        Default 60.0.
    ground_temp_C : float
        Average ground temperature at pipe burial depth [°C].
    heat_loss_coefficient_W_per_mK_default : float
        Default heat loss coefficient per metre of pipe per Kelvin of
        temperature difference [W/(m·K)].
    temp_drop_degC_per_km : float
        Approximate supply temperature drop per km of pipe length [°C/km],
        used by the zone-temperature-derating preprocessor.  Default 1.0.
    grade_temp_map : dict[str, float] or None
        Mapping from temperature grade name to maximum supply temperature [°C].
        Keys are ``"high"``, ``"medium"``, ``"low"``.  When ``None``, falls
        back to ``{"high": 120.0, "medium": 75.0, "low": 55.0}``.  Used by
        ``_base_model.py`` to build the ``source_t_max`` Param.
    emission_type : Literal["radiator", "floor_heating", "fan_coil"]
        Terminal emission device type, which determines the heating curve
        (supply temperature vs outdoor temperature).  Default ``"radiator"``.
    heating_curve : HeatingCurve or None
        Explicit per-scenario heating curve override.  When ``None``, the
        curve is resolved from ``emission_type`` via the default catalogue.
        Default ``None``.
    design_outdoor_temp_C : float or None
        供暖室外计算温度 [°C]（"不保证 5 天"原则）。用于质调曲线
        （式11-16/11-17）。None = 回退线性加热曲线。
    radiator_exp_b : float
        散热器指数 b（式11-16 指数）。柱形/M-132 型取 0.3，
        地板辐射取 0.1~0.2。默认 0.3。
    connection_type : str
        管网连接形式（"direct"=直接连接，其他=混水/间接）。影响质调曲线形态。
        默认 "direct"。
    """

    supply_temp_C: float = 75.0
    return_temp_C: float = 45.0
    return_temp_min_C: float = 25.0
    return_temp_max_C: float = 60.0
    ground_temp_C: float = 10.0
    heat_loss_coefficient_W_per_mK_default: float = 0.6
    temp_drop_degC_per_km: float = 1.0
    grade_temp_map: dict[str, float] | None = None
    emission_type: Literal["radiator", "floor_heating", "fan_coil"] = "radiator"
    heating_curve: HeatingCurve | None = None
    design_outdoor_temp_C: float | None = None
    radiator_exp_b: float = 0.3
    connection_type: str = "direct"

    model_config = ConfigDict(extra="ignore")


# ============================================================================
# 2. Scenario composition objects
# ============================================================================


class ScenarioMeta(BaseModel):
    """Scenario identification metadata.

    Attributes
    ----------
    id : str
        Unique scenario identifier, e.g. ``"xian-001"``.
    name : str
        Human-readable short name.
    description : str
        Longer prose description.  Default ``""``.
    base_preset : str
        Name of the preset this scenario derives from.  Default ``""``
        (preset mechanism removed 2026-08-04 — always empty for new scenarios).
    created : str
        ISO 8601 date string, e.g. ``"2026-06-13"``.  Default ``""``.
    tags : list[str]
        Free-form tags for filtering and search.  Default ``[]``.
    station_id : int or None
        WMO/CMA weather-station ID used to derive ``(lat, lon)`` for the
        synthetic weather model.  Carried from the composer ``meta.json``
        ``station_id`` field.  ``None`` means the caller must fall back to
        a default coordinate (Beijing lat=40, lon=116).  Default ``None``.
    center_lat : float or None
        Explicit city-center latitude, carried from the composer
        ``meta.json`` ``center_lat`` field.  When present, takes
        precedence over ``station_id`` for weather-coordinate resolution
        (virtual cities whose ``station_id`` is not a real WMO id).
        Default ``None``.
    center_lon : float or None
        Explicit city-center longitude.  See ``center_lat``.
        Default ``None``.
    city_type : Literal["retrofit", "consolidation", "greenfield"]
        Urban heating scenario classification per 胡景童 §7:
        - ``"retrofit"`` — 北方大城市：保留管网，替换热源（默认）
        - ``"consolidation"`` — 北方小县城：小锅炉整合为区域供热
        - ``"greenfield"`` — 南方新兴城市：高起点新建规划
        Default ``"retrofit"``.
    """

    id: str
    name: str
    description: str = ""
    base_preset: str = ""
    created: str = ""
    tags: list[str] = Field(default_factory=list)
    station_id: int | None = None
    center_lat: float | None = None
    center_lon: float | None = None
    city_type: Literal["retrofit", "consolidation", "greenfield"] = "retrofit"

    model_config = ConfigDict(extra="ignore")


class BuildingArchetypeRef(BaseModel):
    """Reference to a building archetype within a zone.

    This is a *pointer*, not the full 1R1C parameter set.  The ``type``
    field keys into the ``ARCHETYPES`` dictionary in
    ``thermanexus.physics.building``.

    Attributes
    ----------
    type : str
        Archetype key, e.g. ``"residential_heavy"``, ``"southern_commercial"``.
    count : int
        Number of buildings of this archetype in the zone.
    total_floor_area_m2 : float
        Aggregate heated floor area for all buildings of this archetype [m²].
    """

    type: str
    count: int
    total_floor_area_m2: float

    model_config = ConfigDict(extra="ignore")


class ZoneConfig(BaseModel):
    """Single spatial zone configuration.

    Each zone aggregates one or more building archetypes, carries siting
    constraints that determine which technologies are feasible, and may
    have existing heat sources.

    Attributes
    ----------
    id : str
        Unique zone identifier, e.g. ``"zone_a"``.
    name : str
        Human-readable zone name, e.g. ``"核心商业区"``.
    building_archetypes : list[BuildingArchetypeRef]
        Building archetypes present in this zone.
    cooling_building_archetypes : list[BuildingArchetypeRef]
        制冷能力建筑原型聚合（commercial/public/industrial 全量，无论
        采暖——溴化锂集中供冷服务对象；供热仍用 ``building_archetypes``
        采暖集）。默认空列表——旧场景 JSON 无该字段 → 制冷需求生成回退
        ``building_archetypes``（既有行为零影响）。
    siting : SitingConstraints
        Spatial constraints for this zone.  Defaults to all-disabled.
    existing_sources : dict[str, float]
        Map of source technology ID to installed capacity [MW] for
        pre-existing assets.  Default empty.
    high_temp_demand_fraction : float
        Fraction of zone demand that requires high-temperature supply
        (>= 90 °C, e.g. industrial processes, high-temp radiators).
        The remainder is low-temperature demand (<= 60 °C, e.g. floor
        heating, domestic hot water, heat-pump heating).
        Default 0.2 = 20% high-temp, 80% low-temp.
    """

    id: str
    name: str
    building_archetypes: list[BuildingArchetypeRef] = Field(default_factory=list)
    cooling_building_archetypes: list[BuildingArchetypeRef] = Field(
        default_factory=list,
        description="制冷能力建筑原型聚合（commercial/public/industrial 全量，"
        "无论采暖——集中供冷服务对象；供热用 building_archetypes 采暖集）",
    )
    siting: SitingConstraints = Field(default_factory=SitingConstraints)
    existing_sources: dict[str, float] = Field(default_factory=dict)
    high_temp_demand_fraction: float = 0.2
    heat_exchanger_efficiency: float = 0.97
    super_zone_id: str = ""
    """Parent super-zone identifier.  Empty string means unassigned (legacy
    scenario JSON without three-level hierarchy — backward compatible)."""
    stations: list[StationDef] = Field(default_factory=list)
    """Child stations aggregated into this zone.  Empty list for legacy
    scenarios or zones without station-level decomposition."""

    model_config = ConfigDict(extra="ignore")


class StationDef(BaseModel):
    """Atomic unit: 1 thermal station + 1 secondary network.

    A station is the smallest spatial unit in the three-level hierarchy,
    serving ~200 buildings through a single substation and one secondary
    (intra-station) distribution network.

    Attributes
    ----------
    id : str
        Unique station identifier, e.g. ``"station_0"``.
    zone_id : str
        Parent zone identifier.
    super_zone_id : str
        Parent super-zone identifier.
    capacity_MW : float
        Installed thermal capacity at this station [MW].  Default 0.0.
    centroid_lon : float
        Longitude of the station centroid (substation location) [degrees].
    centroid_lat : float
        Latitude of the station centroid (substation location) [degrees].
    is_existing : bool
        Whether the station is a pre-existing asset.  Default ``False``.
    heat_loss_pct : float
        Secondary network heat loss fraction (0–1).  Default 0.03 = 3 %.
    delta_T_ratio : float
        Ratio of actual-to-design temperature difference.  Default 1.0.
    """

    id: str
    zone_id: str
    super_zone_id: str
    centroid_lon: float
    centroid_lat: float
    capacity_MW: float = 0.0
    is_existing: bool = False
    heat_loss_pct: float = 0.03
    delta_T_ratio: float = 1.0

    model_config = ConfigDict(extra="ignore")


class SuperZoneConfig(BaseModel):
    """LP operating unit: aggregates multiple zones for optimisation.

    A super-zone is the coarsest spatial unit in the three-level hierarchy,
    serving ~10 000 buildings (~10 zones).  The investment/operation LP
    treats each super-zone as an atomic unit for capacity allocation.

    Attributes
    ----------
    id : str
        Unique super-zone identifier, e.g. ``"super_zone_0"``.
    zones : list[ZoneConfig]
        Child zones contained in this super-zone.
    centroid_lon : float
        Longitude of the super-zone centroid [degrees].  Default 0.0.
    centroid_lat : float
        Latitude of the super-zone centroid [degrees].  Default 0.0.
    """

    id: str
    zones: list[ZoneConfig] = Field(default_factory=list)
    centroid_lon: float = 0.0
    centroid_lat: float = 0.0

    model_config = ConfigDict(extra="ignore")


class PipeDef(BaseModel):
    """A single pipe segment in the network topology.

    ``from`` and ``to`` are Python reserved words, so the Pydantic fields
    are ``from_zone`` and ``to_zone`` with JSON aliases ``from`` and ``to``.

    Attributes
    ----------
    from_zone : str
        Source node/zone identifier (JSON key: ``from``).
    to_zone : str
        Destination node/zone identifier (JSON key: ``to``).
    length_m : float
        Pipe length [m].
    diameter_mm : float or None
        Pipe inner diameter [mm]. ``None`` = 未定（列生成待选）.
    is_existing : bool
        Whether the pipe already exists (affects CAPEX accounting).
        Default ``False``.
    delta_p_pa : float or None
        每管设计压降 [Pa]（运行 LP 泵耗的 ΔP 常数，spec S2 §3.2）。
        ``None`` = 未回填——运行 LP 回退到按场景管径初始直径计算
        （S1 已定义回退）；旧 JSON 无此字段经 ``extra="ignore"`` 天然
        可解析。重生成（forge 回填）时按该管峰值流量满流口径落盘：
        投资解 w_p 存在 → d = diameter_for_flow_mm(w_p) →
        ΔP = specific_friction(峰值流量)·L；否则按初始管径 v_max
        容量流量（与 S1 泵耗口径一致）。
    level : str
        管网层级——``"primary"``（inter-zone 主干管网）或
        ``"secondary"``（intra-zone 配热管网）。默认 ``"primary"``
        保证旧 JSON 向后兼容（无此字段解析为一级网）。
    """

    from_zone: str = Field(validation_alias="from")
    to_zone: str = Field(validation_alias="to")
    length_m: float
    diameter_mm: float | None = None
    is_existing: bool = False
    delta_p_pa: float | None = None
    level: str = "primary"

    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class NetworkConfig(BaseModel):
    """Primary district heating network topology and pump parameters.

    Attributes
    ----------
    pipes : list[PipeDef]
        Pipe segments connecting zones and heat source sites.
    pump_max_head_m : float
        Maximum pump head [m].  Default 50.0.
    pump_efficiency : float
        Pump isentropic efficiency (dimensionless, 0–1).  Default 0.72.
    pipe_pump_equivalent_hours : float
        管泵年等效满负荷小时 [h]——SOS2 泵耗年化（P2-18：8760×0.4，
        "量级合理、S4 标定"；非严格上界——w_p 是典型日 max）。
    """

    pipes: list[PipeDef]
    pump_max_head_m: float = 50.0
    pump_efficiency: float = 0.72
    pipe_replacement_cost_CNY_per_m: float | None = None
    """一次管网置换造价 [CNY/m]——绿色基线重建与经济利旧率用；None = 无数据。"""

    pipe_lifetime_years: int = 30
    """管道经济寿命 [yr]——扩展 CAPEX 年化用（管道与热源寿命不同）。"""

    pipe_pump_equivalent_hours: float = 3504.0
    """管泵年等效满负荷小时 [h]（8760×0.4）——SOS2 泵耗年化（P2-18）。"""

    model_config = ConfigDict(extra="ignore")


class HeatSourceSite(BaseModel):
    """A physical heat source site with geographic placement.

    Source sites are connected to zones via pipes.  Each site hosts one
    technology.

    Attributes
    ----------
    id : str
        Site identifier, e.g. ``"site_hp1_river"``.
    name : str
        Human-readable site name, e.g. ``"江水源热泵站"``.
    technology : str
        Technology identifier matching a key in ``TechnologyConfig.sources``,
        e.g. ``"water_source_hp"``.
    max_capacity_mw : float
        Maximum installable capacity at this site [MW].
    """

    id: str
    name: str
    technology: str
    max_capacity_mw: float

    model_config = ConfigDict(extra="ignore")


class SpatialConfig(BaseModel):
    """Full spatial configuration: zones, network, and heat source sites.

    Supports an optional three-level spatial hierarchy (Station/Zone/
    Super-Zone).  All hierarchy fields default to empty lists so legacy
    scenario JSON (without stations/super-zones) loads unchanged.

    Attributes
    ----------
    zones : list[ZoneConfig]
        All spatial zones in the scenario.
    network : NetworkConfig
        Primary network topology.
    heat_source_sites : list[HeatSourceSite]
        Physical heat source site placements.  Default empty.
    stations : list[StationDef]
        All atomic stations across every zone.  Flat list for O(1) lookup
        by station ID.  Empty for legacy scenarios.
    super_zones : list[SuperZoneConfig]
        Super-zone groupings of zones.  Empty for legacy scenarios.
    """

    zones: list[ZoneConfig]
    network: NetworkConfig
    heat_source_sites: list[HeatSourceSite] = Field(default_factory=list)
    stations: list[StationDef] = Field(default_factory=list)
    super_zones: list[SuperZoneConfig] = Field(default_factory=list)

    model_config = ConfigDict(extra="ignore")


class HeatingSeason(BaseModel):
    """Heating season start and end dates.

    Dates are in ``MM-DD`` format (month-day, no year).  The simulation
    engine resolves these against a reference year.

    Attributes
    ----------
    start : str
        Season start date, e.g. ``"11-15"`` (15 November).
    end : str
        Season end date, e.g. ``"03-01"`` (1 March).
    """

    start: str
    end: str

    model_config = ConfigDict(extra="ignore")


class TemporalConfig(BaseModel):
    """Temporal discretisation parameters.

    Attributes
    ----------
    heating_season : HeatingSeason
        Start and end dates of the heating season.
    time_resolution_h : int
        Simulation time step in hours.  Fixed at 1 for all current models.
    n_typical_days : int
        Number of k-medoids typical days for the investment LP.
        Default 12.
    """

    heating_season: HeatingSeason
    time_resolution_h: int = 1
    n_typical_days: int = 12

    model_config = ConfigDict(extra="ignore")


class ComfortConfig(BaseModel):
    """Indoor thermal comfort constraints.

    Used by the comfort constraint in the operation LP and MPC.

    Attributes
    ----------
    T_min : float
        Minimum acceptable indoor temperature [°C].  Default 18.0.
    T_max : float
        Maximum acceptable indoor temperature [°C].  Default 22.0.
    southern_setback : bool
        B5（2026-08-08）：南方间歇供暖夜间 setback——需求生成侧对
        ``southern_residential``/``southern_commercial`` 原型在夜间窗口
        （22:00–06:00，``setback_delta_c`` 默认 3 °C）下调室内设定点，
        模拟夏热冬冷地区强间歇供暖。设计口径：**只改需求生成侧，C7 舒适
        度硬约束不变**（S8 review backlog B3）。南方场景（wuhan/chengdu）
        启用；北方场景保持 False（行为不变）。
    """

    T_min: float = DEFAULT_COMFORT_T_MIN_C
    T_max: float = DEFAULT_COMFORT_T_MAX_C
    southern_setback: bool = False

    model_config = ConfigDict(extra="ignore")


class TechnologyOverride(BaseModel):
    """Per-technology enable/disable flag with optional parameter overrides.

    Corresponds to one entry in ``technology.sources`` or
    ``technology.storage`` in the scenario JSON.

    Attributes
    ----------
    enabled : bool
        Whether this technology is available in the scenario.
    is_existing : bool
        Whether the capacity is pre-existing (no investment CAPEX).
        Default ``False``.
    overrides : dict
        Arbitrary key-value overrides merged on top of the technology
        catalogue defaults.  Keys are parameter names from ``SourceParams``
        or ``StorageParams``.  Default empty.
    """

    enabled: bool = True
    is_existing: bool = False
    overrides: dict[str, Any] = Field(default_factory=dict)

    model_config = ConfigDict(extra="ignore")


class TechnologyConfig(BaseModel):
    """Technology selection and parameter overrides for a scenario.

    Each key in ``sources`` and ``storage`` is a technology ID
    (e.g. ``"coal_chp"``, ``"water_tank"``).

    Attributes
    ----------
    sources : dict[str, TechnologyOverride]
        Heat source technologies and their overrides.
    storage : dict[str, TechnologyOverride]
        Thermal storage technologies and their overrides.
    """

    sources: dict[str, TechnologyOverride]
    storage: dict[str, TechnologyOverride]

    model_config = ConfigDict(extra="ignore")


class OptimizationConfig(BaseModel):
    """Optimisation solver settings.

    Attributes
    ----------
    pareto : bool
        Whether to compute a Pareto front via ε-constraint method.
        Default ``False``.
    pareto_points : int
        Number of ε-constraint points if ``pareto`` is ``True``.
        Default 10.
    solver_timeout_s : int
        Solver time limit in seconds.  Default 600 (10 min).
    dispatch_variation_penalty : float
        Quadratic penalty on dispatch change |P[t] - P[t-1]|^2 in
        CNY/MW^2.  Discourages rapid cycling in LP dispatch.  0.0
        disables the penalty entirely.  Default 0.0.
    uptime_slack_penalty_CNY_per_MWh : float
        Linear penalty on minimum-uptime slack violations [CNY/MWh]
        (soft C14 constraint).  High enough to discourage unnecessary
        cycling while allowing true infeasibility.  Default 1000.0.
    hydraulic_penalty_base_CNY : float
        **历史遗留、不再生效（spec §3.4 字段保留）**——热-水反馈环的
        逐管流速软约束罚项基权 [CNY/MW]（slack 为逐管 MW，年化目标；
        每轮迭代乘以 (iteration + 1)）。S1 T6 起水力反馈环已删除
        （校核降级为一次后验验证层），该字段不再被任何代码读取，
        仅保留以兼容旧场景 JSON。Default 1e6.
    """

    pareto: bool = False
    pareto_points: int = 10
    solver_timeout_s: int = 600
    mpc_solver_timeout_s: float | None = None
    """MPC 每步 LP 求解超时 [s]；None → mpc.py 默认 5s（54-zone 大模型
    场景可上调——2026-08-13 制冷闭环实测 step-98 超时）。"""
    dispatch_variation_penalty: float = 0.0
    # ^ CNY/MW^2 -- 0 = disabled; L1 linearisation for LP-only solvers deferred to Sprint 4
    uptime_slack_penalty_CNY_per_MWh: float = 1000.0
    hydraulic_penalty_base_CNY: float = 1_000_000.0
    existing_first: bool = False
    # ^ B2（2026-08-07）：do-nothing 基线口径——既有源保留下限（沉没成本零
    #   CAPEX）+ 最小补缺新建。投资 LP 强制 x_new ≥ zone.existing_sources，
    #   财务报告 CAPEX 抵扣既有容量。严格禁新建在 xian 数据下不可行（既有源
    #   仅覆盖 27% 峰值），本字段即"既有优先、最小补缺"语义。
    allow_storage_investment: bool | None = None
    # ^ B2 例外（2026-08-16）：existing_first 下允许新建储热。None → 回退
    #   既有规则（existing_first 禁新建储热——do-nothing 基线口径：既有储热
    #   未建模，一律禁新建）；显式 True → 跨季储热/水罐等新投资选项在既有
    #   优先场景可投（赛题点名"跨季节储热"的 virtual-north-waste-001 档语义：
    #   既有源保留下限不变，储热解禁）。False 与 None 同语义（禁新建）。
    include_summer_periods: bool = False
    # ^ B3（2026-08-08）：投资 LP 典型日链并入非供暖季（夏季）代表时段——
    #   跨季储热（C13）获得真实"夏季充储"语义，否则供热季窗口内跨季储热
    #   退化为日间套利（S6 P2-4 触底判据失败的结构缺口）。夏季代表日含：
    #   溴化锂吸收式制冷折算的热网供冷热需求（absorption_cop）+ 高太阳
    #   辐射 + 夏季 TOU 电价。启用后投资 LP 结果与未启用场景不同口径——
    #   仅需要跨季语义的场景显式开启（xian-001 / virtual-small-001）。
    # 制冷需求解耦（层 1，2026-08-08）：独立于 include_summer_periods 的
    # 需求侧开关——开启时全年需求生成含非供暖季溴化锂吸收制冷折算的
    # 热网制冷需求（demand.py::generate_annual_demand）。与 B3 夏季代表
    # 时段正交：B3 是投资典型日链扩展（跨季储热语义），本标志只影响
    # 需求生成；默认 False（现有场景零回归）。
    cooling_demand: bool = False
    absorption_cop: float = 1.0
    # ^ B3：溴化锂吸收式机组热力系数（COP）——夏季供冷负荷 / COP 折算为
    #   热网侧热需求（热水型溴化锂机组典型 0.7–1.3，默认 1.0）。
    cooling_setpoint_c: float = 26.0
    # ^ B3：夏季供冷室内设定温度 [°C]——1R1C 在此设定点下负热需求（冷却
    #   负荷）为供冷量来源。
    # 2026-08-12 spec §3.3：溴化锂余热逐时可用因子参数——data pipeline 据此
    # 构造 [T] 曲线（白天高/夜间低，day_start_h ≤ h < day_end_h 为白天窗）。
    # None（默认）= 现状免费无限语义（曲线不注入，向后兼容）。
    waste_heat_day_factor: float | None = None
    waste_heat_night_factor: float | None = None
    waste_heat_day_start_h: int = 8
    waste_heat_day_end_h: int = 18
    decomposition_threshold_zones: int = 8
    """Cascaded decomposition zone-count threshold.  When the scenario
    zone count exceeds this value AND the adaptive strategy selector
    returns ``"hypergraph_then_district"``, the orchestration flow
    switches from the standard ``solve_investment()`` path to the new
    ``solve_cascaded_decomposition_full()``.  Default 8 preserves the
    existing standard path for all small scenarios (≤8 zones)."""

    model_config = ConfigDict(extra="ignore")


# ============================================================================
# Competition differentiation — scenario classification, legacy network, pricing
# ============================================================================


class CityType(StrEnum):
    """城市场景分类——胡景童演讲三类场景。

    - ``NORTHERN_LARGE``——北方大城市：替代（保留管网，替换热源）。
    - ``NORTHERN_SMALL``——北方小县城：整合（小锅炉 → 区域供热）。
    - ``SOUTHERN_NEW``——南方新兴城市：新建（高起点规划）。
    """

    NORTHERN_LARGE = "northern_large"
    NORTHERN_SMALL = "northern_small"
    SOUTHERN_NEW = "southern_new"


class LegacyPipeDef(BaseModel):
    """既有管段定义——利旧匹配。

    Attributes
    ----------
    from_zone : str
        起始 zone 标识符（JSON key: ``from``）。
    to_zone : str
        终止 zone 标识符（JSON key: ``to``）。
    length_m : float
        管段长度 [m]。
    diameter_mm : float
        管段直径 [mm]。
    max_capacity_mw : float
        管段剩余输送能力 [MW]。
    """

    from_zone: str = Field(validation_alias="from")
    to_zone: str = Field(validation_alias="to")
    length_m: float
    diameter_mm: float
    max_capacity_mw: float

    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class LegacyNetworkConfig(BaseModel):
    """存量管网描述——用于利旧匹配约束。

    Attributes
    ----------
    pipes : list[LegacyPipeDef]
        既有管段列表。
    max_heat_transfer_mw : float
        管网最大输送能力 [MW]。
    supply_temp_c : float
        管网供水温度 [°C]。
    is_looped : bool
        环状（True）/ 枝状（False）拓扑。
    """

    pipes: list[LegacyPipeDef]
    max_heat_transfer_mw: float
    supply_temp_c: float
    is_looped: bool = False
    pipe_unit_cost_CNY_per_MW_m: float | None = None
    """管网扩展成本单价 [CNY/(MW·m)]——新源接入距离 × 单价进投资成本目标；
    None = 不激活扩展成本项。"""
    per_zone_remaining_capacity_mw: list[float] | None = None
    """逐 zone 既有管网剩余输送能力 [MW]（顺序 = config.spatial.zones 顺序）——
    C17 数据源；None = C17 休眠。"""

    model_config = ConfigDict(extra="ignore")


class LowTempNetworkConfig(BaseModel):
    """4GDH 低温二次网配置——双温网拓扑参数（与 LegacyNetworkConfig 同模式）。

    激活后（``enabled=True``），低温二次网（60/35 °C）与高温一次网
    构成双温网拓扑，支持产消者反向注入与热源旁通。关闭时
    （``enabled=False``，默认）整个块不注入，LP 行为与现状逐位一致。

    Attributes
    ----------
    enabled : bool
        激活低温二次网（默认 False = 高温网单网，与现状一致）。
    low_temp_supply_C : float
        低温二次网供水温度 [°C]（默认 60.0）。
    low_temp_return_C : float
        低温二次网回水温度 [°C]（默认 35.0）。
    low_temp_bypass_threshold_C : float
        旁通判定阈值 [°C]（默认 45.0）。热源 T_max < 此值 → 旁通一次网、
        直供低温二次网。
    prosumer_max_inject_MW : float
        产消者向低温二次网注入的热量上界 [MW]（zone 级聚合，式 3 的
        ``P_prosumer`` 全局统一上界；更细粒度的逐时逐区上界由
        ``ModelInput.prosumer_potential`` 提供）。默认 1e6 = 实际上不限。
    high_temp_demand_fraction : float
        zone 级总需求中高温需求份额（默认 0.2）——式 (1) 的
        :math:`f_{\\mathrm{high}}[z]` 全局默认值。更细粒度的逐 zone 值由
        ``ZoneConfig.high_temp_demand_fraction`` 提供。
    heat_exchanger_efficiency : float
        换热站效率（默认 0.97）——一次网→二次网的换热损失。
    """

    enabled: bool = False
    low_temp_supply_C: float = 60.0
    low_temp_return_C: float = 35.0
    low_temp_bypass_threshold_C: float = 45.0
    prosumer_max_inject_MW: float = 1e6
    high_temp_demand_fraction: float = 0.2
    heat_exchanger_efficiency: float = 0.97

    model_config = ConfigDict(extra="ignore")


class CityModeParams(BaseModel):
    """城市场景约束参数（C15）——外部化硬编码比例。

    用于 ``_city_mode.py`` 工厂；所有字段均有默认值，与历史硬编码值一致，
    保持向后兼容。

    Attributes
    ----------
    distributed_cap_fraction : float
        大城市分布式热源容量占比上限（默认 0.3 = 30%）。
    heat_pump_min_fraction : float
        小县城热泵容量占比下限（默认 0.5 = 50%）。
    """

    distributed_cap_fraction: float = 0.3
    heat_pump_min_fraction: float = 0.5

    model_config = ConfigDict(extra="ignore")


class AggregatorConfig(BaseModel):
    """分布式能源聚合体配置（VPP / 产消者联盟）。

    将多个分布式热源 / 产消者聚合成一个虚拟实体参与调度。
    默认 disabled = 向后兼容（不聚合）。

    Attributes
    ----------
    enabled : bool
        启用聚合体建模（默认 False）。
    aggregator_id : str
        聚合体标识符。
    member_zone_ids : list[str]
        成员 zone 列表（属于该聚合体的 zone ID）。
    p2p_trading_enabled : bool
        允许聚合体内部 P2P 交易（默认 False）。
    renewable_target_fraction : float
        可再生能源渗透率目标（0.0 = 无目标）。
    internal_settlement_price_CNY_per_MWh : float or None
        内部结算价格 [CNY/MWh]。None = 使用外部电价。
    """

    enabled: bool = False
    aggregator_id: str = ""
    member_zone_ids: list[str] = Field(default_factory=list)
    p2p_trading_enabled: bool = False
    renewable_target_fraction: float = 0.0
    internal_settlement_price_CNY_per_MWh: float | None = None
    base_load_source_ids: list[str] = Field(default_factory=list)
    peak_source_ids: list[str] = Field(default_factory=list)
    operation_mode: str = "parallel"

    model_config = ConfigDict(extra="ignore")


class PricingModel(BaseModel):
    """热定价模型——用于按需服务分析。

    Attributes
    ----------
    mode : Literal["area", "heat", "two_part"]
        定价模式。``area`` 按面积收费，``heat`` 按热量收费，
        ``two_part`` 两部制（基本费 + 计量费）。
    area_cny_per_m2_year : float
        按面积收费单价 [CNY/m²/年]。默认 25.0。
    heat_cny_per_mwh : float
        按热量收费单价 [CNY/MWh]。默认 0.0。
    basic_charge_cny_per_m2_year : float
        两部制基本费单价 [CNY/m²/年]。默认 0.0。
    metered_charge_cny_per_mwh : float
        两部制计量费单价 [CNY/MWh]。默认 0.0。
    """

    mode: Literal["area", "heat", "two_part"]
    area_cny_per_m2_year: float = DEFAULT_AREA_PRICE_CNY_PER_M2_YEAR
    heat_cny_per_mwh: float = 0.0
    basic_charge_cny_per_m2_year: float = 0.0
    metered_charge_cny_per_mwh: float = 0.0

    model_config = ConfigDict(extra="ignore")


def _default_pricing() -> PricingModel:
    """Return a fresh area-mode default ``PricingModel``.

    Used via ``Field(default_factory=...)`` in ``ScenarioModel`` and ``Config``
    (the two default ``PricingModel(mode="area", ...)`` instances deduped here).
    A fresh instance per model construction avoids any shared-mutable-default
    risk from a single module-level instance.
    """
    return PricingModel(
        mode="area",
        area_cny_per_m2_year=DEFAULT_AREA_PRICE_CNY_PER_M2_YEAR,
    )


class SubstationDef(BaseModel):
    """换热站资产定义——利旧评分与 C18 约束的数据源。

    Attributes
    ----------
    id : str
        换热站唯一标识。
    zone_id : str
        所属 zone 标识。
    capacity_MW : float
        换热站额定容量 [MW]。
    is_existing : bool
        是否为既有资产（保留则沉没，greenfield 按置换价值计费）。
    replacement_value_CNY : float
        置换价值 [CNY]——经济利旧率与绿色基线用。
    heat_loss_pct : float
        换热站热损比例 [0,1]，文献 2-5%，默认 3%。
    delta_T_ratio : float
        大温差升级系数——升级后同管输送能力倍率（太原案例 1.3-1.5），
        默认 1.0（未升级）。
    """

    id: str
    zone_id: str
    capacity_MW: float
    is_existing: bool = False
    replacement_value_CNY: float = 0.0
    heat_loss_pct: float = 0.03
    delta_T_ratio: float = 1.0

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class ReuseScoringConfig(BaseModel):
    """利旧评分权重配置。

    默认等权 0.25（归一化 Σw = 1）；显式设置某维度后按相对比例归一化
    （未设置维度按默认 0.25 参与）。
    """

    spatial_weight: float | None = None
    temporal_weight: float | None = None
    temperature_weight: float | None = None
    economic_weight: float | None = None

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class BuildingStats(BaseModel):
    """zone 级静态热指标（composer meta.json building_stats，LP 预备）。

    优化层接入前用于负荷校准与公式原型验证；LP 公式不消费（2026-08-10
    spec）。例外（2026-08-15 制冷闭环 b1）：``ach_floor_area_weighted`` /
    ``shgc_floor_area_weighted`` 与几何/内热三字段（``volume_floor_area_ratio`` /
    ``envelope_floor_area_ratio`` / ``internal_gains_W_per_m2``）被
    ``thermanexus.data.demand`` 冷却分支消费——覆盖 archetype ACH/SHGC/
    几何/内热（LP 需求与 sim 逐栋 2R1C 同源数据）。
    """

    design_heat_load_kW: dict[str, float] = Field(default_factory=dict)
    dhw_avg_load_kW: dict[str, float] = Field(default_factory=dict)
    persons: dict[str, float] = Field(default_factory=dict)
    heated_floor_area_m2: dict[str, float] = Field(default_factory=dict)
    simultaneity_factor_kr: dict[str, float] = Field(default_factory=dict)
    # 2026-08-12 spec §3.2/3.3：蓄冷 zone 聚合（composer meta 键 → forge 透传 →
    # data pipeline 装配 [Z] 数组供 LP 消费）。缺省空 dict——旧 meta 无键 → 全 0。
    zone_cold_storage_MWh: dict[str, float] = Field(default_factory=dict)
    zone_cold_storage_power_MW: dict[str, float] = Field(default_factory=dict)
    # 2026-08-15 制冷闭环 b1：制冷能力建筑（commercial/public/industrial）
    # 面积加权 ACH/SHGC zone 聚合——LP 冷却需求与 sim 逐栋 2R1C 同源数据
    # （composer gpkg 逐栋 → building_stats → demand 冷却分支覆盖 archetype）。
    # 键格式 ``zone_<id>`` 与蓄冷同；None 语义：zone 无制冷能力建筑 / 旧
    # meta 缺键 → None（LP 冷却分支回退 archetype 值，旧场景零影响）。
    ach_floor_area_weighted: dict[str, float | None] = Field(default_factory=dict)
    shgc_floor_area_weighted: dict[str, float | None] = Field(default_factory=dict)
    # 2026-08-15 制冷闭环 b1 收官：制冷能力建筑（commercial/public/industrial）
    # 面积加权几何/内热 zone 聚合——与 ACH/SHGC 同口径同数据源。volume/
    # envelope 为逐栋几何比值按面积加权（Σv_i/Σfloor_i，m³/m² 与 m²/m²——
    # 逐栋体积 = footprint×height、围护 = wall+roof，sim envelope_to_rc
    # 同公式）；internal_gains_W_per_m2 为面积加权内热密度 Σ(q_i·floor_i)/
    # Σfloor_i。键格式 ``zone_<id>``、None 语义均同 ACH/SHGC（LP 冷却分支
    # 回退 archetype 值，旧场景零影响）。
    volume_floor_area_ratio: dict[str, float | None] = Field(default_factory=dict)
    envelope_floor_area_ratio: dict[str, float | None] = Field(default_factory=dict)
    internal_gains_W_per_m2: dict[str, float | None] = Field(default_factory=dict)
    # 2026-08-16 P1-1 供热口径：采暖集（is_heated）面积加权 ACH/SHGC/几何/
    # 内热 zone 聚合——LP 供热需求与 sim 采暖子集（emitter_UA > 0）同源同集
    # （与冷却集五字段同公式同 None 语义，仅参与集合不同）。几何按
    # ``height_m ≤ 3.0 且 n_floors > 1 → 总高 = 3.0 × n_floors`` 还原多层
    # （与 contracts.sim_spec.building_total_height_m 同规则）。LP 供热分支
    # 消费覆盖 archetype 值；旧 meta 缺键 → None → 回退（旧场景零影响）。
    ach_floor_area_weighted_heated: dict[str, float | None] = Field(default_factory=dict)
    shgc_floor_area_weighted_heated: dict[str, float | None] = Field(default_factory=dict)
    volume_floor_area_ratio_heated: dict[str, float | None] = Field(default_factory=dict)
    envelope_floor_area_ratio_heated: dict[str, float | None] = Field(default_factory=dict)
    internal_gains_W_per_m2_heated: dict[str, float | None] = Field(default_factory=dict)
    u_wall_floor_area_weighted_heated: dict[str, float | None] = Field(default_factory=dict)

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# ============================================================================
# 3. Root model and IO
# ============================================================================


class ScenarioModel(BaseModel):
    """Root Pydantic model for a self-contained scenario JSON file.

    A single ``.json`` file contains everything needed to reproduce an
    optimisation run.  This model validates the structure on load.

    Attributes
    ----------
    meta : ScenarioMeta
        Identification metadata.
    spatial : SpatialConfig
        Zones, network topology, and heat source sites.
    temporal : TemporalConfig
        Heating season dates and time discretisation.
    comfort : ComfortConfig
        Indoor temperature bounds.
    economic : EconomicParams
        Discount rate, energy prices, and emission factors.
    network_params : NetworkParams
        Pipe and hydraulic physical parameters.
    technologies : TechnologyConfig
        Technology enable/disable flags and per-scenario overrides.
    optimization : OptimizationConfig
        Solver settings.
    demand_source : Literal["physics", "historical", "hybrid"]
        Demand data origin.  ``"physics"`` uses 1R1C steady-state
        calculation, ``"historical"`` reads SCADA data, ``"hybrid"``
        calibrates 1R1C against measured data.  Default ``"physics"``.
    """

    meta: ScenarioMeta
    spatial: SpatialConfig
    temporal: TemporalConfig
    comfort: ComfortConfig
    economic: EconomicParams
    network_params: NetworkParams
    technologies: TechnologyConfig
    optimization: OptimizationConfig
    demand_source: Literal["physics", "historical", "hybrid"] = "physics"
    city_type: CityType = CityType.NORTHERN_LARGE
    legacy_network: LegacyNetworkConfig | None = None
    low_temp_network: LowTempNetworkConfig | None = None
    """4GDH 低温网配置；None = 不激活（默认，向后兼容）。"""
    pricing: PricingModel = Field(default_factory=_default_pricing)
    substations: list[SubstationDef] = Field(default_factory=list)
    reuse_scoring: ReuseScoringConfig = Field(default_factory=ReuseScoringConfig)
    building_stats: BuildingStats | None = None
    low_temp_network: LowTempNetworkConfig | None = None
    # ^ 4GDH 低温网配置；None = 不激活（默认，向后兼容）。

    model_config = ConfigDict(extra="ignore")


# ============================================================================
# Config bundle
# ============================================================================


class TechnoEconomicConfig(BaseModel):
    """Technology catalogue aggregating all source and storage defaults.

    This is normally loaded from ``config/techno_economic.yaml`` and
    provides the baseline parameters that per-scenario
    ``TechnologyOverride`` entries modify.

    Attributes
    ----------
    source_params : dict[str, SourceParams]
        Default parameters for each heat source technology, keyed by
        technology ID.
    storage_params : dict[str, StorageParams]
        Default parameters for each storage technology, keyed by
        technology ID.
    """

    source_params: dict[str, SourceParams] = Field(default_factory=dict)
    storage_params: dict[str, StorageParams] = Field(default_factory=dict)

    model_config = ConfigDict(extra="ignore")


class Config(BaseModel):
    """Top-level configuration object.

    This is the in-memory representation extracted from a ``ScenarioModel``
    by ``scenario_to_config()``.  It bundles all sub-config objects that
    the physics, optimisation, and data modules consume.

    Attributes
    ----------
    meta : ScenarioMeta
        Scenario metadata.
    spatial : SpatialConfig
        Zones and network topology.
    temporal : TemporalConfig
        Time discretisation.
    comfort : ComfortConfig
        Comfort bounds.
    economic : EconomicParams
        Energy prices and emission factors.
    network_params : NetworkParams
        Pipe physical parameters.
    technologies : TechnologyConfig
        Technology selection.
    optimization : OptimizationConfig
        Solver settings.
    demand_source : Literal["physics", "historical", "hybrid"]
        Demand data origin.
    techno_economic : TechnoEconomicConfig or None
        Technology catalogue.  ``None`` until loaded from YAML.
    low_temp_network : LowTempNetworkConfig or None
        4GDH 低温二次网配置。``None`` = 不激活（默认，向后兼容）。
    """

    meta: ScenarioMeta
    spatial: SpatialConfig
    temporal: TemporalConfig
    comfort: ComfortConfig
    economic: EconomicParams
    network_params: NetworkParams
    technologies: TechnologyConfig
    optimization: OptimizationConfig
    demand_source: Literal["physics", "historical", "hybrid"] = "physics"
    techno_economic: TechnoEconomicConfig | None = None
    city_type: CityType = CityType.NORTHERN_LARGE
    legacy_network: LegacyNetworkConfig | None = None
    low_temp_network: LowTempNetworkConfig | None = None
    """4GDH 低温网配置；None = 不激活（默认，向后兼容）。"""
    pricing: PricingModel = Field(default_factory=_default_pricing)
    substations: list[SubstationDef] = Field(default_factory=list)
    reuse_scoring: ReuseScoringConfig = Field(default_factory=ReuseScoringConfig)
    city_mode_params: CityModeParams | None = None
    cascade_high_temp_threshold: float = 90.0
    route_constraints_override: dict[str, list[str]] | None = None
    building_stats: BuildingStats | None = None
    # ^ 2026-08-12 spec §3.3：composer meta building_stats zone 聚合（forge
    #   透传）——data pipeline 装配蓄冷 [Z] 数组的数据源。None = 无块（全 0）。
    low_temp_network: LowTempNetworkConfig | None = None
    # ^ 4GDH 低温网配置；None = 不激活（默认，向后兼容）。

    model_config = ConfigDict(extra="ignore")


def scenario_to_config(
    scenario: ScenarioModel,
    techno_economic: TechnoEconomicConfig | None = None,
) -> Config:
    """Extract a flat ``Config`` from a ``ScenarioModel``.

    Parameters
    ----------
    scenario : ScenarioModel
        Validated scenario JSON model.
    techno_economic : TechnoEconomicConfig or None, optional
        Technology catalogue.  If ``None``, the ``Config`` is created
        without catalogue defaults (caller must supply them later).

    Returns
    -------
    Config
        Flat configuration object suitable for passing to physics and
        optimisation constructors.
    """
    return Config(
        meta=scenario.meta,
        spatial=scenario.spatial,
        temporal=scenario.temporal,
        comfort=scenario.comfort,
        economic=scenario.economic,
        network_params=scenario.network_params,
        technologies=scenario.technologies,
        optimization=scenario.optimization,
        demand_source=scenario.demand_source,
        techno_economic=techno_economic,
        city_type=scenario.city_type,
        legacy_network=scenario.legacy_network,
        low_temp_network=scenario.low_temp_network,
        pricing=scenario.pricing,
        substations=scenario.substations,
        reuse_scoring=scenario.reuse_scoring,
        building_stats=scenario.building_stats,
    )


# ============================================================================
# Technology catalogue loader
# ============================================================================

import json  # noqa: E402
from pathlib import Path  # noqa: E402

DEFAULT_TECHNO_ECONOMIC_PATH = Path("data/resources/techno_economic.json")


def load_techno_economic(path: Path | str = DEFAULT_TECHNO_ECONOMIC_PATH) -> TechnoEconomicConfig:
    """Load the techno-economic catalogue from JSON.

    Parameters
    ----------
    path : Path or str
        Path to the catalogue JSON.  Defaults to ``data/techno_economic.json``.

    Returns
    -------
    TechnoEconomicConfig
        Parsed catalogue.  Returns an empty catalogue (no per-tech defaults)
        if the file is missing, so callers can still build a ``Config``
        without a catalogue file present.
    """
    p = Path(path)
    if not p.exists():
        return TechnoEconomicConfig()
    data = json.loads(p.read_text(encoding="utf-8"))
    return TechnoEconomicConfig(
        source_params={
            sid: SourceParams(**params)
            for sid, params in data.get("source_params", {}).items()
        },
        storage_params={
            sid: StorageParams(**params)
            for sid, params in data.get("storage_params", {}).items()
        },
    )
