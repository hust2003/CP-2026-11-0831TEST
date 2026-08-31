"""Composer physical-world data schema.

Pydantic models + dataclasses defining the output schema of the composer
pre-processing pipeline.  Two-tier design:

- ``@dataclass(slots=True)`` for per-row records (100K+ instances, need speed)
- ``BaseModel`` for aggregate containers (few instances, need validation)

These types are the *output* of composer and the *input* to downstream
thermanexus modules (forge, data, optimization).
"""

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict

# ============================================================================
# GB 50736 climate-zone code → Chinese name lookup
# ============================================================================

GB50736_ZONE_NAME: dict[str, str] = {
    "1": "严寒",
    "2": "寒冷",
    "3": "夏热冬冷",
    "4": "夏热冬暖",
    "5": "温和",
}


def gb50736_zone_name(climate_zone: str) -> str:
    """Resolve a GB 50736 climate-zone code to its Chinese name.

    Sub-zone codes (e.g. ``"3A"``, ``"2B"``) are reduced to the major zone
    (``"3"``, ``"2"``) before lookup so they no longer fall through to the
    silent default.  Unknown codes default to ``"寒冷"`` (northern,
    conservative default).

    This function is intentionally pure and warning-free so it is safe to
    call from ``contracts/`` (which has no logger import).  Consumers that
    want the unknown-code warning should log it themselves, matching the
    pattern in ``thermanexus.forge.scenario_builder._map_building_type``.

    Parameters
    ----------
    climate_zone : str
        GB 50736 climate-zone code, e.g. ``"2"``, ``"3A"``.

    Returns
    -------
    str
        Chinese climate-zone name, e.g. ``"夏热冬冷"``.
    """
    major = climate_zone.strip().rstrip("ABCD")
    name = GB50736_ZONE_NAME.get(major)
    if name is not None:
        return name
    return "寒冷"


# ============================================================================
# Per-row records — dataclass for memory efficiency at scale
# ============================================================================


@dataclass(slots=True)
class BuildingRecord:
    """A single building — minimal fields.

    Thermal parameters (U_wall, U_roof, SHGC, ACH) are resolved from
    archetype lookup via ``(building_type, era, climate_zone)`` against the
    GB 50736 archetype table, so only the index keys need to be stored per row.

    Attributes
    ----------
    building_id : int
        Unique integer identifier within the city dataset.
    building_type : str
        One of ``"residential"``, ``"commercial"``, ``"industrial"``, ``"public"``.
    era : str or None
        Construction era: ``"pre-1980"``, ``"1980-2000"``, ``"2001-2015"``,
        ``"post-2015"``, or ``None`` if unknown.
    floor_area_m2 : float
        Total heated floor area [m²].
    footprint_area_m2 : float
        Building footprint (ground-level area) [m²].
    n_floors : int or None
        Number of storeys above ground, or ``None`` if unknown.
    centroid_lon : float
        Longitude of building centroid [degrees].
    centroid_lat : float
        Latitude of building centroid [degrees].
    is_heated : bool
        Whether the building participates in the district heating system.
        Default ``True``.
    zone_id : int
        Spatial zone identifier (OPTICS partition, 0-based).  ``0`` for
        legacy single-zone composes.  Default ``0``.
    station_id : int
        Atomic station identifier (0-based, ~200 buildings each).  ``-1``
        means unassigned (legacy composer output without three-level
        hierarchy).  Default ``-1``.
    super_zone_id : int
        Super-zone identifier (0-based, ~10 000 buildings each).  ``-1``
        means unassigned (legacy composer output without three-level
        hierarchy).  Default ``-1``.
    """

    building_id: int
    building_type: str
    era: str | None
    floor_area_m2: float
    footprint_area_m2: float
    n_floors: int | None
    centroid_lon: float
    centroid_lat: float
    is_heated: bool = True
    zone_id: int = 0
    station_id: int = -1
    super_zone_id: int = -1


@dataclass(slots=True)
class RoadSegmentRecord:
    """A single road segment extracted from OSM.

    Attributes
    ----------
    road_id : int
        Unique integer identifier within the city dataset.
    highway_type : str
        OSM highway tag value, e.g. ``"primary"``, ``"secondary"``,
        ``"residential"``, ``"trunk"``.
    length_m : float
        Segment length in metres [m].
    osm_id : int or None
        Original OSM way ID, or ``None`` if inferred.
    """

    road_id: int
    highway_type: str
    length_m: float
    osm_id: int | None = None


@dataclass(slots=True)
class LandUseRecord:
    """A single land-use polygon from OSM.

    Attributes
    ----------
    landuse_id : int
        Unique integer identifier within the city dataset.
    landuse_type : str
        OSM land-use tag value, e.g. ``"residential"``, ``"commercial"``,
        ``"industrial"``, ``"farmland"``.
    area_m2 : float
        Polygon area in square metres [m²].
    osm_id : int or None
        Original OSM way/relation ID, or ``None`` if inferred.
    """

    landuse_id: int
    landuse_type: str
    area_m2: float
    osm_id: int | None = None


@dataclass(slots=True)
class DemandNodeRecord:
    """A demand node: one or more buildings condensed onto the nearest road segment.

    Attributes
    ----------
    node_id : int
        Unique integer identifier within the city dataset.
    zone_id : int
        Spatial zone this node belongs to.
    road_segment_id : int
        ID of the road segment this node condenses onto.
    fraction_along : float
        Normalised position along the road segment ``[0, 1]``.
    total_heat_load_kw : float
        Aggregated heating load of all buildings condensed to this node [kW].
    centroid_lon : float
        Longitude of the node (projection location on the road) [degrees].
    centroid_lat : float
        Latitude of the node [degrees].
    building_ids : list[int]
        IDs of buildings condensed to this node.
    total_floor_area_m2 : float
        Sum of floor areas of the condensed buildings [m²].
    """

    node_id: int
    zone_id: int
    road_segment_id: int
    fraction_along: float
    total_heat_load_kw: float
    centroid_lon: float
    centroid_lat: float
    building_ids: list[int]
    total_floor_area_m2: float


@dataclass(slots=True)
class BranchPipeRecord:
    """A branch pipe from a zone's primary distribution point to a demand node.

    Attributes
    ----------
    pipe_id : int
        Unique integer identifier within the city dataset.
    zone_id : int
        Spatial zone this branch serves.
    from_node_id : int
        Origin node ID (zone distribution point, e.g. zone centroid, or
        ``-1`` for the zone main header).
    to_node_id : int
        Destination demand node ID.
    length_m : float
        Pipe length in metres [m].
    """

    pipe_id: int
    zone_id: int
    from_node_id: int
    to_node_id: int
    length_m: float


# ============================================================================
# Aggregate containers — Pydantic for validation
# ============================================================================


class MonthlyNormals(BaseModel):
    """12-month climate normals for a weather station.

    All lists must have length 12 (January through December).

    Attributes
    ----------
    temperature_day_avg : list[float]
        Monthly mean daily average temperature [°C].  Length 12.
    temperature_day_max : list[float]
        Monthly mean daily maximum temperature [°C].  Length 12.
    temperature_day_min : list[float]
        Monthly mean daily minimum temperature [°C].  Length 12.
    humidity_avg : list[float]
        Monthly mean relative humidity [%].  Length 12.
    solar_daily_sum : list[float]
        Monthly mean daily total solar radiation on horizontal surface
        [MJ/m²].  Length 12.
    wind_speed_avg : list[float]
        Monthly mean wind speed [m/s].  Length 12.
    """

    temperature_day_avg: list[float]
    temperature_day_max: list[float]
    temperature_day_min: list[float]
    humidity_avg: list[float]
    solar_daily_sum: list[float]
    wind_speed_avg: list[float]

    model_config = ConfigDict(extra="ignore")


class TypicalYearHourly(BaseModel):
    """288-hour typical meteorological year slice (12 days x 24 hours).

    Each list must have length 288, representing 24 consecutive hours for
    each of 12 representative (medoid) days, one per month.

    The seven parameters are sourced from the xauat buildingdata platform
    (GB 50736 design typical meteorological year format).

    Attributes
    ----------
    dry_bulb_temperature : list[float]
        Dry-bulb air temperature [°C].  Length 288.
    solar_radiation : list[float]
        Global horizontal solar radiation [W/m²].  Length 288.
    dew_point_temperature : list[float]
        Dew-point temperature [°C].  Length 288.
    direct_radiation : list[float]
        Direct normal solar radiation [W/m²].  Length 288.
    scattered_radiation : list[float]
        Diffuse (scattered) solar radiation [W/m²].  Length 288.
    dry_bulb_temperature_max : list[float]
        Maximum dry-bulb temperature for each hour's sampling window [°C].
        Length 288.
    dry_bulb_temperature_min : list[float]
        Minimum dry-bulb temperature for each hour's sampling window [°C].
        Length 288.
    """

    dry_bulb_temperature: list[float]
    solar_radiation: list[float]
    dew_point_temperature: list[float]
    direct_radiation: list[float]
    scattered_radiation: list[float]
    dry_bulb_temperature_max: list[float]
    dry_bulb_temperature_min: list[float]

    model_config = ConfigDict(extra="ignore")


class OutdoorDesignParams(BaseModel):
    """Key HVAC outdoor design parameters per GB 50736.

    The two mandatory fields are the most-used values in heating load
    calculations.  All remaining ~40 parameters (summer design temps,
    dew-point, barometric pressure, extreme annual values, etc.) are
    preserved in ``extra``.

    Attributes
    ----------
    temper_win_air_ct_48h : float
        Winter heating design temperature — 48-hour non-guarantee [°C].
    temper_win_air_ct_24h : float
        Winter air-conditioning design temperature — 24-hour non-guarantee
        [°C].
    extra : dict
        Catch-all for the remaining GB 50736 outdoor design parameters
        (summer dry/wet bulb, dew-point, barometric pressure, extreme
        annual values, etc.).  Preserved as-is for future reference.
    """

    temper_win_air_ct_48h: float
    temper_win_air_ct_24h: float
    extra: dict[str, object] = {}

    model_config = ConfigDict(extra="ignore")


class WeatherProfile(BaseModel):
    """City-level climate profile aggregating normals, typical year, and design params.

    This is the composer's *output* weather model — distinct from the
    hourly simulation ``WeatherProfile`` in ``contracts.boundary``.  It
    represents stationary climate characteristics of a city rather than a
    time-series for a specific simulation period.

    Attributes
    ----------
    city : str
        City name, e.g. ``"北京"``, ``"哈尔滨"``.
    station_id : int
        WMO or national weather station identifier.
    station_name : str
        Human-readable station name.
    distance_km : float
        Distance from station to city centre [km].
    monthly_normals : MonthlyNormals
        12-month climate normals.
    typical_year_288h : TypicalYearHourly or None
        288-hour representative meteorological year slice.  ``None`` if not
        yet computed.
    outdoor_design : OutdoorDesignParams
        Key HVAC outdoor design parameters.
    """

    city: str
    station_id: int
    station_name: str
    distance_km: float
    climate_zone: str = ""
    monthly_normals: MonthlyNormals
    typical_year_288h: TypicalYearHourly | None
    outdoor_design: OutdoorDesignParams
    center_lat: float | None = None
    center_lon: float | None = None

    model_config = ConfigDict(extra="ignore")


class EnergyPriceProfile(BaseModel):
    """City-level energy price profile.

    Supports both flat and time-of-use (TOU) electricity pricing.
    The TOU ratio is the peak-to-valley price ratio; when
    ``electricity_tou_8760h`` is ``None``, the flat price is used for all
    hours.

    Attributes
    ----------
    city : str
        City name.
    electricity_tou_8760h : list[float] or None
        Hourly electricity price for 8760 hours [CNY/MWh].  ``None`` if
        TOU data is unavailable.
    electricity_flat : float
        Flat (non-TOU) electricity price [CNY/MWh].
    electricity_tou_ratio : float or None
        Peak-to-valley price ratio when TOU is available, else ``None``.
    gas_price_CNY_per_MWh : float
        Natural gas price [CNY/MWh LHV].
    coal_price_CNY_per_MWh : float
        Coal price [CNY/MWh LHV].
    biomass_price_CNY_per_MWh : float or None
        Biomass fuel price [CNY/MWh LHV], or ``None`` if not available.
    source_note : str
        Free-text note describing data provenance (e.g. ``"NDRC 2025
        provincial benchmark"``).
    """

    city: str
    electricity_tou_8760h: list[float] | None
    electricity_flat: float
    electricity_tou_ratio: float | None
    gas_price_CNY_per_MWh: float
    coal_price_CNY_per_MWh: float
    biomass_price_CNY_per_MWh: float | None
    source_note: str

    model_config = ConfigDict(extra="ignore")


class Demographics(BaseModel):
    """City-level demographic and heating statistics.

    Sourced from statistical yearbooks and the CABR platform fixtures.
    All fields except ``city`` and ``province`` are optional — Chinese
    statistical data is often incomplete at the city level.

    Attributes
    ----------
    city : str
        City name.
    province : str
        Province or autonomous region name.
    population_total : int or None
        Total registered population.
    population_urban : int or None
        Urban (非农) population.
    built_up_area_km2 : float or None
        Built-up area [km²].
    heating_area_10k_m2 : float or None
        Total heating area in units of 10 000 m² (statistical convention).
    heating_area_residential_10k_m2 : float or None
        Residential heating area in units of 10 000 m².
    heating_area_public_10k_m2 : float or None
        Public (non-residential) heating area in units of 10 000 m².
    gdp_per_capita_CNY : float or None
        GDP per capita [CNY].
    population_density_per_km2 : float or None
        Population density [persons/km²].
    heating_capacity_mw : float or None
        Installed district heating capacity [MW].
    year_of_data : int
        Year the statistics refer to.  Default 2024.
    """

    city: str
    province: str
    population_total: int | None = None
    population_urban: int | None = None
    built_up_area_km2: float | None = None
    heating_area_10k_m2: float | None = None
    heating_area_residential_10k_m2: float | None = None
    heating_area_public_10k_m2: float | None = None
    gdp_per_capita_CNY: float | None = None
    population_density_per_km2: float | None = None
    heating_capacity_mw: float | None = None
    year_of_data: int = 2024
    source_note: str = ""

    model_config = ConfigDict(extra="ignore")


class SystemParams(BaseModel):
    """City-level system parameters for heating network design.

    Attributes
    ----------
    supply_temp_C : float
        Design supply temperature [°C].  Default 95.0.
    return_temp_C : float
        Design return temperature [°C].  Default 70.0.
    roughness_mm : float
        Pipe absolute roughness [mm].  Default 0.5.
    archetype_table : dict[str, dict[str, float]]
        GB 50736 archetype envelope lookup table keyed by
        ``"{type}_{era}"``.  Values carry U_wall, U_roof, SHGC, ACH.
        Default empty.
    climate_zone_labels : dict[int, str]
        Map from GB 50736 zone integer code to sub-zone label,
        e.g. ``{2: "2", 3: "3A"}``.  Default empty.
    """

    supply_temp_C: float = 95.0
    return_temp_C: float = 70.0
    roughness_mm: float = 0.5
    # dict[str, Any] —— 值可以是标量或参数 dict（GB50736 原表），
    # Pydantic 注解即校验 schema，不可过度收紧
    archetype_table: dict[str, dict[str, Any]] = {}
    climate_zone_labels: dict[int, str] = {}
    model_config = ConfigDict(extra="ignore")
