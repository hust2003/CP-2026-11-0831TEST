"""Composer module-level lookup tables and default constants.

All tables are read-only module-level dicts.  They encode domain knowledge
about Chinese building codes, energy pricing, and OSM tag semantics.
"""

from contracts import (
    NATIONAL_BIOMASS_PRICE_CNY as NATIONAL_BIOMASS_PRICE,
)
from contracts import (
    NATIONAL_COAL_PRICE_CNY as NATIONAL_COAL_PRICE,
)
from contracts import (
    NATIONAL_ELECTRICITY_PRICE_CNY_PER_MWH as NATIONAL_FLAT_ELECTRICITY,
)
from contracts import (
    NATIONAL_GAS_PRICE_CNY as NATIONAL_GAS_PRICE,
)
from contracts.physical import MonthlyNormals

__all__ = [
    "OSM_TAG_TO_BUILDING_TYPE",
    "PUBLIC_AMENITY_TAGS",
    "ERA_BINS",
    "TOU_PERIODS",
    "NATIONAL_GAS_PRICE",
    "NATIONAL_BIOMASS_PRICE",
    "NATIONAL_COAL_PRICE",
    "NATIONAL_FLAT_ELECTRICITY",
    "DEFAULT_TOU_RATIO",
    "DEFAULT_COVERAGE_RATIO",
    "DEFAULT_AVG_BUILDING_AREA_M2",
    "NET_TO_GROSS_FACTOR",
    "ERA_DEFAULTS",
    "GB50736_TABLE",
    "PROVINCIAL_TOU_RATIOS",
    "PROVINCIAL_FLAT_PRICES",
    "PROVINCIAL_GAS_PRICES",
    "PROVINCIAL_COAL_PRICES",
    "FOOTPRINT_LOGNORMAL_PARAMS",
    "CLIMATE_ZONE_NORMALS",
    "ERA_TO_ENERGY_LEVEL",
    "QF_BY_TYPE_W_PER_M2",
    "DHW_HOURLY_VARIATION_KR_TABLE",
    "TERMINAL_DEFAULTS",
    "TERMINAL_TYPE_WEIGHTS",
    "AREA_PER_PERSON_M2",
    "DHW_UNIT_RANGES_L_PER_PERSON_DAY",
    "SCHEDULE_TYPE_BY_BUILDING_TYPE",
    "AMENITY_TO_SCHEDULE",
]

# ============================================================================
# OSM tag → internal type mappings
# ============================================================================

OSM_TAG_TO_BUILDING_TYPE: dict[str, str] = {
    # Residential
    "apartments": "residential",
    "residential": "residential",
    "house": "residential",
    "detached": "residential",
    "semidetached_house": "residential",
    "terrace": "residential",
    "dormitory": "residential",
    # Commercial
    "commercial": "commercial",
    "retail": "commercial",
    "office": "commercial",
    "hotel": "commercial",
    # Industrial
    "industrial": "industrial",
    "warehouse": "industrial",
    "factory": "industrial",
    "manufacture": "industrial",
    # Public
    "school": "public",
    "university": "public",
    "hospital": "public",
    "public": "public",
    "government": "public",
    "civic": "public",
    "library": "public",
    "sports_centre": "public",
    "train_station": "public",
}

# Public amenity tags used as hint when building=yes is encountered
PUBLIC_AMENITY_TAGS: set[str] = {
    "school",
    "university",
    "college",
    "hospital",
    "library",
    "townhall",
    "courthouse",
    "police",
    "fire_station",
    "place_of_worship",
}

# ============================================================================
# Era bins
# ============================================================================

ERA_BINS: list[str] = ["pre-1980", "1980-2000", "2001-2015", "post-2015"]

# ============================================================================
# TOU period definitions (hours of day, 0–23)
# ============================================================================

TOU_PERIODS: dict[str, list[int]] = {
    "sharp_peak": [10, 11, 14, 15, 16],
    "peak": [8, 9, 12, 13, 17, 18],
    "flat": [6, 7, 19, 20, 21],
    "valley": [0, 1, 2, 3, 4, 5, 22, 23],
}

# ============================================================================
# Default fallback energy prices (national benchmarks, CNY/MWh LHV)
# ============================================================================

# 全国基准价单一来源在 contracts/config_defaults.py（子项目 3 配置集中）——
# 模块顶部 re-export 并保留历史符号名（composer/price_deriver.py 消费），同时新增
# NATIONAL_BIOMASS_PRICE 填补此前缺项（yaml 侧 biomass = 200.0 同值）。
# 与 data/config/scenario_defaults.yaml 的 fuel_prices / electricity_price 同步
# 由 tests/composer/test_config_consistency.py 锁定。
DEFAULT_TOU_RATIO: float = 1.5

# ============================================================================
# Building estimation defaults
# ============================================================================

# Typical building coverage ratio for Chinese cities (built footprint / land area)
DEFAULT_COVERAGE_RATIO: float = 0.3

# Average building floor area for mid-rise Chinese stock [m²]
DEFAULT_AVG_BUILDING_AREA_M2: float = 2000.0

# Net-to-gross floor area factor (heated area / total built area)
NET_TO_GROSS_FACTOR: float = 0.8

# ============================================================================
# Era distribution defaults by climate zone and building type
#
# Probabilities sum to 1.0 for each (zone_group, type_category) key.
# ============================================================================

ERA_DEFAULTS: dict[tuple[str, str], dict[str, float]] = {
    ("1", "residential"): {
        "pre-1980": 0.10,
        "1980-2000": 0.35,
        "2001-2015": 0.40,
        "post-2015": 0.15,
    },
    ("1", "non-residential"): {
        "pre-1980": 0.05,
        "1980-2000": 0.30,
        "2001-2015": 0.45,
        "post-2015": 0.20,
    },
    ("2", "residential"): {
        "pre-1980": 0.08,
        "1980-2000": 0.30,
        "2001-2015": 0.42,
        "post-2015": 0.20,
    },
    ("2", "non-residential"): {
        "pre-1980": 0.05,
        "1980-2000": 0.28,
        "2001-2015": 0.45,
        "post-2015": 0.22,
    },
    ("3", "all"): {
        "pre-1980": 0.05,
        "1980-2000": 0.25,
        "2001-2015": 0.45,
        "post-2015": 0.25,
    },
    ("4", "all"): {
        "pre-1980": 0.02,
        "1980-2000": 0.20,
        "2001-2015": 0.50,
        "post-2015": 0.28,
    },
    ("5", "all"): {
        "pre-1980": 0.05,
        "1980-2000": 0.30,
        "2001-2015": 0.40,
        "post-2015": 0.25,
    },
}

# ============================================================================
# GB 50736 envelope performance table
#
# GB50736_TABLE[climate_zone][era][building_type] = {
#     "U_wall": float,   # W/(m²·K)
#     "U_roof": float,   # W/(m²·K)
#     "SHGC": float,     # dimensionless
#     "ACH": float,      # 1/h
# }
#
# Climate zones: "1A","1B","1C" (severe cold), "2" (cold),
#   "3A","3B","3C" (HSCW), "4A","4B" (HSWW), "5" (mild).
# Eras: pre-1980, 1980-2000, 2001-2015, post-2015.
# Building types: residential, commercial, industrial, public.
#
# Sub-zone fallback: if a specific sub-zone (e.g. "3B") is not in the table,
# look up the parent zone group ("3").  The table includes all concrete
# sub-zones explicitly for direct look-up speed; groups sharing identical
# values are built from a single base definition below.
# ============================================================================

_ZoneGroup = str
_Era = str
_BType = str
_Params = dict[str, float]

# -- Base values per zone group, era (residential baseline) -------------------
# Format: {zone_group: {era: {U_wall, U_roof, SHGC, ACH}}}
_ZONE_BASE: dict[_ZoneGroup, dict[_Era, _Params]] = {
    "1": {  # Severe Cold — 1A, 1B, 1C
        "pre-1980":    {"U_wall": 0.65, "U_roof": 0.50, "SHGC": 0.55, "ACH": 1.20},
        "1980-2000":   {"U_wall": 0.52, "U_roof": 0.40, "SHGC": 0.50, "ACH": 0.90},
        "2001-2015":   {"U_wall": 0.45, "U_roof": 0.32, "SHGC": 0.45, "ACH": 0.60},
        "post-2015":   {"U_wall": 0.35, "U_roof": 0.25, "SHGC": 0.40, "ACH": 0.40},
    },
    "2": {  # Cold — Beijing, Tianjin, etc.
        "pre-1980":    {"U_wall": 0.60, "U_roof": 0.48, "SHGC": 0.55, "ACH": 1.10},
        "1980-2000":   {"U_wall": 0.50, "U_roof": 0.38, "SHGC": 0.50, "ACH": 0.85},
        "2001-2015":   {"U_wall": 0.42, "U_roof": 0.30, "SHGC": 0.45, "ACH": 0.55},
        "post-2015":   {"U_wall": 0.38, "U_roof": 0.28, "SHGC": 0.42, "ACH": 0.45},
    },
    "3": {  # Hot Summer Cold Winter — Shanghai, Nanjing, Wuhan
        "pre-1980":    {"U_wall": 0.80, "U_roof": 0.60, "SHGC": 0.60, "ACH": 1.30},
        "1980-2000":   {"U_wall": 0.65, "U_roof": 0.50, "SHGC": 0.55, "ACH": 1.00},
        "2001-2015":   {"U_wall": 0.55, "U_roof": 0.40, "SHGC": 0.48, "ACH": 0.70},
        "post-2015":   {"U_wall": 0.45, "U_roof": 0.35, "SHGC": 0.42, "ACH": 0.55},
    },
    "4": {  # Hot Summer Warm Winter — Guangzhou, Shenzhen
        "pre-1980":    {"U_wall": 0.85, "U_roof": 0.65, "SHGC": 0.65, "ACH": 1.40},
        "1980-2000":   {"U_wall": 0.70, "U_roof": 0.55, "SHGC": 0.58, "ACH": 1.10},
        "2001-2015":   {"U_wall": 0.55, "U_roof": 0.42, "SHGC": 0.50, "ACH": 0.75},
        "post-2015":   {"U_wall": 0.50, "U_roof": 0.38, "SHGC": 0.45, "ACH": 0.60},
    },
    "5": {  # Mild — Kunming, Guiyang
        "pre-1980":    {"U_wall": 0.70, "U_roof": 0.55, "SHGC": 0.60, "ACH": 1.20},
        "1980-2000":   {"U_wall": 0.58, "U_roof": 0.45, "SHGC": 0.53, "ACH": 0.90},
        "2001-2015":   {"U_wall": 0.48, "U_roof": 0.35, "SHGC": 0.46, "ACH": 0.60},
        "post-2015":   {"U_wall": 0.42, "U_roof": 0.30, "SHGC": 0.42, "ACH": 0.50},
    },
}

# -- Type-specific multipliers applied to the residential baseline -------------
# Industrial: historically less insulated, fewer windows → higher U, lower SHGC
# Commercial: more glazing → slightly higher SHGC, similar U
# Public: similar to commercial but potentially stricter post-2001
_TYPE_ADJUST: dict[_BType, dict[str, float]] = {
    "residential": {"U_wall_mul": 1.00, "U_roof_mul": 1.00, "SHGC_mul": 1.00, "ACH_mul": 1.00},
    "commercial":  {"U_wall_mul": 1.05, "U_roof_mul": 1.02, "SHGC_mul": 1.15, "ACH_mul": 1.05},
    "industrial":  {"U_wall_mul": 1.10, "U_roof_mul": 1.05, "SHGC_mul": 0.75, "ACH_mul": 1.20},
    "public":      {"U_wall_mul": 1.02, "U_roof_mul": 1.00, "SHGC_mul": 1.10, "ACH_mul": 1.00},
}


def _build_gb50736_table() -> dict[str, dict[str, dict[str, dict[str, float]]]]:
    """Build the full GB50736 lookup table from zone bases and type adjustments.

    Returns a dict of shape:
        table[climate_sub_zone][era][building_type] = {U_wall, U_roof, SHGC, ACH}

    Sub-zones sharing the same group (e.g. 1A, 1B, 1C) receive identical
    values derived from their parent group's residential baseline multiplied
    by per-type adjustment factors.
    """
    # Map climate sub-zone to parent group
    zone_to_group: dict[str, str] = {
        "1A": "1", "1B": "1", "1C": "1",
        "2": "2",
        "3A": "3", "3B": "3", "3C": "3",
        "4A": "4", "4B": "4",
        "5": "5",
    }

    building_types = ["residential", "commercial", "industrial", "public"]
    eras = ERA_BINS

    table: dict[str, dict[str, dict[str, dict[str, float]]]] = {}

    for sub_zone, group in zone_to_group.items():
        base = _ZONE_BASE[group]
        table[sub_zone] = {}
        for era in eras:
            residential_params = base[era]
            table[sub_zone][era] = {}
            for btype in building_types:
                adj = _TYPE_ADJUST[btype]
                table[sub_zone][era][btype] = {
                    "U_wall": round(residential_params["U_wall"] * adj["U_wall_mul"], 3),
                    "U_roof": round(residential_params["U_roof"] * adj["U_roof_mul"], 3),
                    "SHGC": round(residential_params["SHGC"] * adj["SHGC_mul"], 2),
                    "ACH": round(residential_params["ACH"] * adj["ACH_mul"], 2),
                }

    return table


GB50736_TABLE = _build_gb50736_table()

# ============================================================================
# Provincial energy price tables (to be populated from CABR platform fixtures)
# ============================================================================

PROVINCIAL_TOU_RATIOS: dict[str, float] = {}
PROVINCIAL_FLAT_PRICES: dict[str, float] = {}
PROVINCIAL_GAS_PRICES: dict[str, float] = {}
PROVINCIAL_COAL_PRICES: dict[str, float] = {}

# ---------------------------------------------------------------------------
# Footprint area lognormal parameters per building type (mu, sigma).
# Source: fitted to GBA building stock across 7 Chinese cities.
# ---------------------------------------------------------------------------
FOOTPRINT_LOGNORMAL_PARAMS: dict[str, tuple[float, float]] = {
    "residential": (6.2, 0.6),   # ~500 m2 mean
    "commercial":  (8.0, 0.7),   # ~3000 m2 mean
    "industrial":  (8.5, 0.8),   # ~5000 m2 mean
    "public":      (7.5, 0.7),   # ~1800 m2 mean
}

# ---------------------------------------------------------------------------
# Climate-zone monthly normals (derived from xauat DB station averages).
# Generated by scripts/derive-climate-normals.py — do not edit by hand.
# ---------------------------------------------------------------------------
CLIMATE_ZONE_NORMALS: dict[str, MonthlyNormals] = {
    "1": MonthlyNormals(
        temperature_day_avg=[
            -14.66, -10.01, -2.11, 7.13, 14.16, 19.02,
            21.3, 19.73, 13.82, 5.97, -4.09, -12.18,
        ],
        temperature_day_max=[
            -8.29, -3.21, 4.26, 13.69, 20.58, 24.94,
            26.61, 25.38, 20.46, 12.6, 1.8, -6.36,
        ],
        temperature_day_min=[
            -19.78, -15.75, -7.95, 0.75, 7.59, 13.17,
            16.38, 14.7, 8.06, 0.43, -8.89, -16.93,
        ],
        humidity_avg=[
            59.62, 54.57, 48.33, 43.24, 46.18, 57.85,
            67.85, 69.2, 63.13, 56.41, 57.92, 60.58,
        ],
        solar_daily_sum=[
            214.25, 282.37, 433.69, 523.08, 616.86, 607.38,
            585.31, 542.33, 444.09, 335.47, 219.49, 182.43,
        ],
        wind_speed_avg=[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    ),
    "2": MonthlyNormals(
        temperature_day_avg=[
            -3.09, 0.33, 5.9, 12.57, 17.68, 21.71,
            23.64, 22.41, 17.96, 11.95, 4.74, -1.17,
        ],
        temperature_day_max=[
            2.72, 6.24, 12.01, 18.93, 23.86, 27.61,
            28.76, 27.51, 23.52, 17.96, 10.69, 4.54,
        ],
        temperature_day_min=[
            -7.49, -4.23, 0.89, 6.87, 11.93, 16.38,
            19.32, 18.32, 13.59, 7.33, 0.29, -5.39,
        ],
        humidity_avg=[
            55.95, 54.59, 52.32, 52.47, 56.4, 61.12,
            70.84, 73.44, 71.14, 66.27, 61.91, 57.85,
        ],
        solar_daily_sum=[
            247.47, 286.09, 417.59, 513.12, 589.26, 564.46,
            533.81, 497.25, 405.55, 339.26, 258.41, 230.68,
        ],
        wind_speed_avg=[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    ),
    "3": MonthlyNormals(
        temperature_day_avg=[
            5.11, 7.24, 11.08, 16.59, 20.84, 24.04,
            26.76, 26.08, 22.54, 17.63, 12.26, 7.01,
        ],
        temperature_day_max=[
            8.97, 11.41, 15.63, 21.54, 25.67, 28.42,
            31.32, 30.75, 27.09, 22.27, 16.91, 11.35,
        ],
        temperature_day_min=[
            2.37, 4.25, 7.72, 12.83, 17.11, 20.75,
            23.34, 22.78, 19.3, 14.32, 8.94, 3.93,
        ],
        humidity_avg=[
            73.34, 72.92, 72.48, 72.12, 72.92, 76.15,
            74.7, 75.61, 75.26, 73.88, 73.66, 71.81,
        ],
        solar_daily_sum=[
            189.25, 216.13, 308.49, 389.45, 440.76, 424.5,
            515.67, 482.72, 372.98, 306.18, 236.01, 205.45,
        ],
        wind_speed_avg=[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    ),
    "4": MonthlyNormals(
        temperature_day_avg=[
            13.72, 15.26, 17.93, 21.89, 24.71, 26.45,
            27.03, 26.78, 25.55, 22.8, 19.02, 15.12,
        ],
        temperature_day_max=[
            18.4, 19.92, 22.43, 26.34, 29.04, 30.54,
            31.36, 31.3, 30.08, 27.48, 23.99, 20.11,
        ],
        temperature_day_min=[
            10.64, 12.12, 14.81, 18.74, 21.65, 23.65,
            24.09, 23.82, 22.51, 19.6, 15.7, 11.81,
        ],
        humidity_avg=[
            72.65, 73.87, 74.93, 75.42, 76.54, 78.82,
            77.84, 78.11, 75.82, 71.8, 71.3, 70.01,
        ],
        solar_daily_sum=[
            273.11, 275.41, 325.33, 386.36, 446.35, 450.59,
            514.0, 495.26, 443.51, 403.41, 322.54, 294.72,
        ],
        wind_speed_avg=[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    ),
    "5": MonthlyNormals(
        temperature_day_avg=[
            7.9, 10.16, 13.46, 16.79, 19.1, 20.46,
            20.59, 20.24, 18.58, 15.72, 11.85, 8.44,
        ],
        temperature_day_max=[
            15.13, 17.5, 20.85, 23.86, 25.11, 25.51,
            25.48, 25.56, 23.96, 21.25, 18.52, 15.44,
        ],
        temperature_day_min=[
            2.72, 4.53, 7.65, 11.15, 14.48, 16.96,
            17.45, 16.93, 15.3, 12.28, 7.47, 3.75,
        ],
        humidity_avg=[
            65.49, 60.28, 57.82, 59.11, 65.36, 73.88,
            77.97, 77.91, 77.52, 76.55, 72.26, 69.89,
        ],
        solar_daily_sum=[
            358.66, 393.45, 498.45, 540.28, 534.84, 452.23,
            442.16, 452.49, 393.35, 356.57, 345.57, 326.57,
        ],
        wind_speed_avg=[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    ),
    "6": MonthlyNormals(
        temperature_day_avg=[
            -6.61, -4.02, -0.25, 3.95, 7.58, 10.64,
            12.23, 11.68, 8.92, 4.03, -1.37, -5.35,
        ],
        temperature_day_max=[
            1.61, 3.8, 7.16, 11.13, 14.48, 17.1,
            18.63, 18.26, 15.55, 11.1, 6.66, 3.12,
        ],
        temperature_day_min=[
            -13.07, -10.41, -6.29, -2.01, 1.76, 5.31,
            7.1, 6.66, 4.14, -1.06, -7.2, -11.64,
        ],
        humidity_avg=[
            44.03, 43.78, 45.1, 47.1, 51.24, 57.31,
            61.27, 61.96, 61.82, 56.27, 48.08, 44.11,
        ],
        solar_daily_sum=[
            348.66, 377.42, 484.48, 564.94, 602.39, 590.11,
            586.73, 554.51, 481.2, 435.61, 369.02, 333.19,
        ],
        wind_speed_avg=[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    ),
    "7": MonthlyNormals(
        temperature_day_avg=[
            -9.02, -4.46, 3.18, 11.41, 17.04, 21.41,
            23.12, 21.56, 16.49, 9.04, 0.65, -6.45,
        ],
        temperature_day_max=[
            -2.64, 2.15, 9.83, 18.42, 23.89, 28.02,
            29.69, 28.3, 23.67, 16.49, 7.27, -0.48,
        ],
        temperature_day_min=[
            -14.08, -9.92, -2.63, 4.85, 10.29, 14.84,
            16.95, 15.46, 10.31, 3.15, -4.33, -11.05,
        ],
        humidity_avg=[
            57.9, 50.96, 42.5, 34.35, 35.32, 39.69,
            45.76, 47.75, 47.92, 49.6, 54.04, 58.91,
        ],
        solar_daily_sum=[
            244.85, 300.63, 447.58, 558.79, 666.51, 679.15,
            668.53, 615.82, 501.43, 397.54, 270.56, 214.43,
        ],
        wind_speed_avg=[0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    ),
}

# ============================================================================
# 逐栋热工参数补充（2026-08-10 spec）—— 类型级查表
# ============================================================================

# era → 节能等级（附录 6-1 三档）
ERA_TO_ENERGY_LEVEL: dict[str, str] = {
    "pre-1980": "no_retrofit",
    "1980-2000": "step2",
    "2001-2015": "step3",
    "post-2015": "step3",
}

# 供暖面积热指标 qf [W/m²]（《城镇供热管网设计标准》CJJ34 附录 6-1，取区间中值；
# 已含 ~5% 管网热损失，zone 聚合不重复加）。工业无表，按学校办公近似。
QF_BY_TYPE_W_PER_M2: dict[str, dict[str, float]] = {
    "residential": {"no_retrofit": 61.0, "step2": 42.5, "step3": 35.0},
    "commercial": {"no_retrofit": 72.5, "step2": 62.5, "step3": 57.5},  # 商店
    "public": {"no_retrofit": 72.5, "step2": 62.5, "step3": 55.0},      # 医院/幼托
    "industrial": {"no_retrofit": 70.0, "step2": 60.0, "step3": 52.5},  # 按学校办公近似
}

# 附录 6-4 住宅小时变化系数表（zone 人数 → 同时间使用系数 kr；
# 供 pipeline._compute_building_stats 插值——≤100 下钳、≥6000 上钳）
DHW_HOURLY_VARIATION_KR_TABLE: list[tuple[float, float]] = [
    (100.0, 5.12), (150.0, 4.49), (200.0, 4.13), (250.0, 3.88),
    (300.0, 3.70), (500.0, 3.28), (1000.0, 2.86), (3000.0, 2.48),
    (6000.0, 2.34),
]

# 末端类型默认配置（§2-3 章）：supply_return_C 按节能等级演进（95/70→85/60→75/50）
TERMINAL_DEFAULTS: dict[str, dict[str, object]] = {
    "radiator": {
        "supply_return_C": "95/70",
        "supply_return_by_era": {
            "no_retrofit": "95/70", "step2": "85/60", "step3": "75/50",
        },
        "b": 0.3,
        "radiant_reduction": 1.0,
    },
    "floor_heating": {
        "supply_return_C": "45/35",
        "supply_return_by_era": {
            "no_retrofit": "45/35", "step2": "45/35", "step3": "45/35",
        },
        "b": 0.0,  # 地暖散热量按温差线性近似（非幂律）
        "radiant_reduction": 0.85,
    },
    "radiant_panel": {
        "supply_return_C": "85/60",
        "supply_return_by_era": {
            "no_retrofit": "85/60", "step2": "85/60", "step3": "85/60",
        },
        "b": 0.0,
        "radiant_reduction": 0.85,
    },
    "warm_air": {
        "supply_return_C": "95/70",
        "supply_return_by_era": {
            "no_retrofit": "95/70", "step2": "95/70", "step3": "95/70",
        },
        "b": 0.0,
        "radiant_reduction": 1.0,
    },
    "electric": {
        "supply_return_C": "45/35",
        "supply_return_by_era": {
            "no_retrofit": "45/35", "step2": "45/35", "step3": "45/35",
        },
        "b": 0.0,
        "radiant_reduction": 1.0,
    },
}

# 末端类型默认概率（按建筑类型）：住宅→散热器 0.6 / 地暖 0.4（2010 后新建地暖为主）
TERMINAL_TYPE_WEIGHTS: dict[str, dict[str, float]] = {
    "residential": {"radiator": 0.55, "floor_heating": 0.45},
    "commercial": {"radiator": 0.35, "floor_heating": 0.25, "warm_air": 0.40},
    "public": {"radiator": 0.45, "floor_heating": 0.20, "warm_air": 0.35},
    "industrial": {"warm_air": 0.60, "radiant_panel": 0.25, "radiator": 0.15},
}

# 人均建筑面积 [m²/人]（§6.1 m 值；住宅 ~32、办公 ~10、商业 ~15、公共 ~20）
AREA_PER_PERSON_M2: dict[str, float] = {
    "residential": 32.0,
    "commercial": 15.0,
    "industrial": 25.0,
    "public": 20.0,
}

# 热水用水定额区间 [L/(人·d)]（附录 6-2，取类型区间）
DHW_UNIT_RANGES_L_PER_PERSON_DAY: dict[str, tuple[float, float]] = {
    "residential": (40.0, 80.0),
    "commercial": (5.0, 12.0),    # 餐饮/商店
    "industrial": (0.0, 0.0),     # 工业 has_dhw=False，占位
    "public": (10.0, 60.0),       # 办公 5~10 / 医院 60~130 / 学校宿舍 40~100
}

# building_type → schedule_type 映射（public 按提示标签细分，见 building_factory）
SCHEDULE_TYPE_BY_BUILDING_TYPE: dict[str, str] = {
    "residential": "residential_24h",
    "commercial": "commercial",
    "industrial": "industrial_shift",
    "public": "public_24h",
}

# public 建筑的提示标签细分（OSM amenity）
AMENITY_TO_SCHEDULE: dict[str, str] = {
    "school": "school",
    "college": "school",
    "university": "school",
    "office": "office",
    "government": "office",
    "townhall": "office",
}
