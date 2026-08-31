"""Post-generation sanity checks on building stock and weather data.

Runs after :func:`composer.building_factory.generate_buildings` to flag
potential data-quality issues before downstream modules consume the output.

All checks are non-fatal — they return warning strings rather than raising
exceptions.  An empty list means all checks passed.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import TYPE_CHECKING

import geopandas as gpd
import pandas as pd

from composer.constants import ERA_BINS, ERA_DEFAULTS

if TYPE_CHECKING:
    from composer.types import Demographics, WeatherProfile

logger = logging.getLogger(__name__)

# ============================================================================
# Internal helpers
# ============================================================================


def _column_missing(df: gpd.GeoDataFrame, col: str) -> bool:
    """Return True if *col* is absent or all-null."""
    if col not in df.columns:
        return True
    return bool(df[col].isna().all())


def _warn_missing_col(check_name: str, col: str) -> str:
    msg = f"[{check_name}] Required column '{col}' missing or all-null — skipped"
    logger.warning(msg)
    return msg


# ============================================================================
# Check 1 — total heated floor area
# ============================================================================


def _check_total_area(
    buildings: gpd.GeoDataFrame,
    demographics: Demographics,
) -> str | None:
    """Compare generated heated floor area against CNKI statistical total."""
    cnki_raw = demographics.heating_area_10k_m2
    if cnki_raw is None or cnki_raw <= 0:
        return None

    cnki_total = cnki_raw * 10000.0  # 10⁴ m² → m²

    if not buildings["is_heated"].any():
        return "No heated buildings found; cannot compare with CNKI total"

    generated_total = float(buildings.loc[buildings["is_heated"], "floor_area_m2"].sum())

    if generated_total <= 0:
        return f"Generated heated floor area is zero (CNKI total = {cnki_total:.0f} m²)"

    discrepancy = abs(generated_total - cnki_total) / cnki_total
    if discrepancy > 0.30:
        return (
            f"Total heated floor area discrepancy: {discrepancy:.1%} "
            f"(generated={generated_total:.0f} m², CNKI={cnki_total:.0f} m²)"
        )

    return None


# ============================================================================
# Check 2 — building type fractions
# ============================================================================


def _estimate_cnki_fraction(
    demographics: Demographics,
    building_type: str,
) -> float | None:
    """Estimate expected fraction of *building_type* from CNKI demographics.

    Returns
    -------
    float or None
        Expected fraction in [0, 1], or ``None`` if data insufficient.
    """
    res_raw = demographics.heating_area_residential_10k_m2
    pub_raw = demographics.heating_area_public_10k_m2

    if res_raw is None and pub_raw is None:
        return None

    res = res_raw or 0.0
    pub = pub_raw or 0.0
    total = res + pub

    if total <= 0:
        return None

    if building_type == "residential":
        return res / total
    if building_type in ("commercial", "industrial", "public"):
        # Non-residential remainder is split: public 40%, commercial 40%, industrial 20%
        non_res_frac = pub / total
        if building_type == "public":
            return non_res_frac * 0.40
        if building_type == "commercial":
            return non_res_frac * 0.40
        if building_type == "industrial":
            return non_res_frac * 0.20

    return None


def _check_type_fractions(
    buildings: gpd.GeoDataFrame,
    demographics: Demographics,
) -> list[str]:
    """Compare generated building-type fractions against CNKI land-use proportions."""
    warnings: list[str] = []

    generated_fractions = buildings["building_type"].value_counts(normalize=True)

    for btype in ("residential", "commercial", "industrial", "public"):
        gen_frac = float(generated_fractions.get(btype, 0.0))
        cnki_frac = _estimate_cnki_fraction(demographics, btype)

        if cnki_frac is None:
            continue

        if abs(gen_frac - cnki_frac) > 0.15:
            warnings.append(
                f"Building type '{btype}' fraction discrepancy: "
                f"generated={gen_frac:.1%}, CNKI-derived={cnki_frac:.1%}"
            )

    return warnings


# ============================================================================
# Check 3 — U-value sanity
# ============================================================================


def _check_u_values(buildings: gpd.GeoDataFrame) -> list[str]:
    """Check mean U_wall per building type is within physically plausible range.

    GB 50736 references: residential 0.30–0.70, commercial 0.35–0.75,
    industrial 0.40–0.90 W/(m²·K).  Extended guard-band uses [0.15, 2.5].
    """
    warnings: list[str] = []

    for btype in sorted(buildings["building_type"].unique()):
        subset = buildings[buildings["building_type"] == btype]
        mean_u = float(subset["U_wall_W_per_m2K"].mean())

        if mean_u < 0.15 or mean_u > 2.5:
            warnings.append(
                f"Mean U_wall for '{btype}': {mean_u:.3f} W/(m²·K) "
                f"outside plausible range [0.15, 2.5]"
            )

    return warnings


# ============================================================================
# Check 4 — floor count bounds
# ============================================================================


def _check_floor_count(buildings: gpd.GeoDataFrame) -> str | None:
    """Flag buildings whose ``n_floors`` falls outside [1, 50]."""
    bad = buildings[(buildings["n_floors"] < 1) | (buildings["n_floors"] > 50)]
    n_bad = len(bad)
    if n_bad > 0:
        return f"{n_bad} buildings have n_floors outside [1, 50]"
    return None


# ============================================================================
# Check 5 — empty era bins
# ============================================================================


def _check_era_empty(buildings: gpd.GeoDataFrame) -> list[str]:
    """Flag era bins that are completely empty and expected to be non-trivial.

    An era is considered "expected" if any ``ERA_DEFAULTS`` entry assigns
    it > 10 % probability — i.e. it should appear in a typical city.
    """
    warnings: list[str] = []

    # Determine which eras are "expected" (>10 % in any ERA_DEFAULTS entry)
    expected_eras: set[str] = set()
    for dist in ERA_DEFAULTS.values():
        for era, prob in dist.items():
            if prob > 0.10:
                expected_eras.add(era)

    for era in ERA_BINS:
        count = int((buildings["era"] == era).sum())
        if count == 0 and era in expected_eras:
            warnings.append(
                f"Era bin '{era}' has 0 buildings (expected >10 % in at least one zone group)"
            )

    return warnings


# ============================================================================
# Check 6 — per-building thermal parameters (2026-08-10 spec)
# ============================================================================

#: 数值列允许范围 [lo, hi]（逐栋热工参数，见 docs/superpowers/specs/
#: 2026-08-10-building-thermal-params-design.md §3.1）
_THERMAL_RANGES: dict[str, tuple[float, float]] = {
    "tn_C": (16.0, 24.0),
    "thermal_mass_kJ_per_m2K": (30.0, 250.0),
    "internal_gains_W_per_m2": (0.0, 50.0),
    "ventilation_ratio": (0.0, 0.6),
    "dhw_unit_L_per_person_day": (0.0, 200.0),
    "indoor_pressure_drop_kPa": (5.0, 80.0),
    "radiator_exp_b": (0.0, 0.5),
}

#: 枚举列允许取值（TEXT 列）
_THERMAL_ENUMS: dict[str, set[str]] = {
    "terminal_type": {
        "radiator", "floor_heating", "radiant_panel", "warm_air", "electric",
    },
    "schedule_type": {
        "residential_24h", "office", "commercial", "school",
        "industrial_shift", "public_24h",
    },
    "connection_type": {"direct", "water_ejector", "mixing_pump", "indirect"},
    "existing_or_planned": {"existing", "planned"},
}


def _check_thermal_params(buildings: gpd.GeoDataFrame) -> list[str]:
    """Check per-building thermal parameter ranges and enum values.

    Only columns present in *buildings* are checked — older city GeoPackages
    without the 2026-08-10 thermal columns pass silently.  Null and
    non-numeric values are skipped (building_factory never emits them, but
    foreign data may).
    """
    warnings: list[str] = []

    for col, (lo, hi) in _THERMAL_RANGES.items():
        if col not in buildings.columns:
            continue
        vals = pd.to_numeric(buildings[col], errors="coerce")
        for val in vals[(vals < lo) | (vals > hi)]:
            warnings.append(f"{col} 越界: {val}（允许范围 [{lo}, {hi}]）")

    for col, allowed in _THERMAL_ENUMS.items():
        if col not in buildings.columns:
            continue
        for val in buildings[col].dropna():
            if str(val) not in allowed:
                warnings.append(
                    f"{col} 非法值: {val}（允许: {', '.join(sorted(allowed))}）"
                )

    for col, min_val in (("persons", 1.0), ("schedule_seed", 0.0)):
        if col not in buildings.columns:
            continue
        vals = pd.to_numeric(buildings[col], errors="coerce")
        for val in vals[vals < min_val]:
            warnings.append(f"{col} 非法: {val}（需 >= {min_val:g}）")

    return warnings


# ============================================================================
# Public API
# ============================================================================


def validate(
    buildings: gpd.GeoDataFrame,
    demographics: Demographics,
) -> list[str]:
    """Run post-generation sanity checks.  Returns list of warning strings.

    Never raises — all issues are warnings.  An empty list means all checks
    passed.

    Parameters
    ----------
    buildings : GeoDataFrame
        Output of :func:`composer.building_factory.generate_buildings`.
    demographics : Demographics
        City-level demographic statistics used during generation.

    Returns
    -------
    list[str]
        Warning messages, one per issue found.  May be empty.
    """
    warnings: list[str] = []

    required_cols = {
        "building_type",
        "is_heated",
        "floor_area_m2",
        "n_floors",
        "U_wall_W_per_m2K",
        "era",
    }

    for col in required_cols:
        if _column_missing(buildings, col):
            warnings.append(_warn_missing_col("validate", col))

    # Return early if essential columns are absent — remaining checks
    # cannot run meaningfully.
    essential = {"building_type", "is_heated", "floor_area_m2", "n_floors", "era"}
    if any(_column_missing(buildings, c) for c in essential):
        return warnings

    # -- Check 1: total heated floor area -------------------------------------
    msg = _check_total_area(buildings, demographics)
    if msg is not None:
        warnings.append(msg)

    # -- Check 2: building type fractions --------------------------------------
    warnings.extend(_check_type_fractions(buildings, demographics))

    # -- Check 3: U-value sanity ------------------------------------------------
    warnings.extend(_check_u_values(buildings))

    # -- Check 4: floor count bounds --------------------------------------------
    msg = _check_floor_count(buildings)
    if msg is not None:
        warnings.append(msg)

    # -- Check 5: empty era bins ------------------------------------------------
    warnings.extend(_check_era_empty(buildings))

    # -- Check 6: per-building thermal parameter ranges/enums -------------------
    warnings.extend(_check_thermal_params(buildings))

    return warnings


# ============================================================================
# Weather validation
# ============================================================================


def _validate_monthly_normals(weather: WeatherProfile) -> list[str]:
    """Check monthly temperature values are within physical bounds."""
    warnings: list[str] = []
    mn = weather.monthly_normals

    temp_fields: list[tuple[str, Sequence[float]]] = [
        ("temperature_day_avg", mn.temperature_day_avg),
        ("temperature_day_max", mn.temperature_day_max),
        ("temperature_day_min", mn.temperature_day_min),
    ]

    for field_name, values in temp_fields:
        if len(values) != 12:
            warnings.append(
                f"Monthly normals '{field_name}' has {len(values)} values (expected 12)"
            )
            continue
        for i, val in enumerate(values):
            if val < -40.0 or val > 40.0:
                warnings.append(
                    f"Monthly normals '{field_name}' month {i + 1}: "
                    f"{val:.1f} °C outside plausible range [-40, 40]"
                )

    return warnings


def _validate_typical_year(weather: WeatherProfile) -> list[str]:
    """Check typical year has 288 values per parameter if present."""
    warnings: list[str] = []
    ty = weather.typical_year_288h

    if ty is None:
        return warnings

    param_names = [
        "dry_bulb_temperature",
        "solar_radiation",
        "dew_point_temperature",
        "direct_radiation",
        "scattered_radiation",
        "dry_bulb_temperature_max",
        "dry_bulb_temperature_min",
    ]

    for param in param_names:
        values = getattr(ty, param, None)
        if values is None:
            warnings.append(f"Typical year parameter '{param}' is None")
            continue
        n = len(values)
        if n != 288:
            warnings.append(
                f"Typical year parameter '{param}' has {n} values (expected 288)"
            )

    return warnings


def _validate_design_params(weather: WeatherProfile) -> list[str]:
    """Check outdoor design winter temperatures are sane."""
    warnings: list[str] = []
    od = weather.outdoor_design

    if od.temper_win_air_ct_48h >= 10.0:
        warnings.append(
            f"Winter heating design temperature (48h): {od.temper_win_air_ct_48h:.1f} °C "
            f"— expected < 10 °C for a heating-dominated climate"
        )

    if od.temper_win_air_ct_24h >= 10.0:
        warnings.append(
            f"Winter AC design temperature (24h): {od.temper_win_air_ct_24h:.1f} °C "
            f"— expected < 10 °C for a heating-dominated climate"
        )

    return warnings


def validate_weather(weather: WeatherProfile) -> list[str]:
    """Basic weather data sanity checks.

    Parameters
    ----------
    weather : WeatherProfile
        City-level climate profile from the composer pipeline.

    Returns
    -------
    list[str]
        Warning messages, one per issue found.  May be empty.
    """
    warnings: list[str] = []

    try:
        warnings.extend(_validate_monthly_normals(weather))
    except Exception as exc:
        warnings.append(f"Monthly normals validation failed: {exc}")

    try:
        warnings.extend(_validate_typical_year(weather))
    except Exception as exc:
        warnings.append(f"Typical year validation failed: {exc}")

    try:
        warnings.extend(_validate_design_params(weather))
    except Exception as exc:
        warnings.append(f"Outdoor design validation failed: {exc}")

    return warnings


# ============================================================================
# Connector validation
# ============================================================================


def validate_connector(
    demand_nodes: gpd.GeoDataFrame | None,
    branch_pipes: gpd.GeoDataFrame | None,
    zones: int,
) -> list[str]:
    """Run sanity checks on connector output.

    Returns list of warning strings (never raises).

    Checks:

    - demand_nodes is not None and not empty
    - Every node has zone_id in [0, zones)
    - fraction_along in [0, 1]
    - total_heat_load_kw > 0
    - No duplicate node_id or pipe_id

    Parameters
    ----------
    demand_nodes : GeoDataFrame or None
        Output of :func:`composer.connector.connect_buildings_to_roads`.
    branch_pipes : GeoDataFrame or None
        Output of :func:`composer.connector.connect_buildings_to_roads`.
    zones : int
        Number of zones expected.

    Returns
    -------
    list[str]
        Warning messages, one per issue found.  May be empty.
    """
    warnings: list[str] = []

    if demand_nodes is None or len(demand_nodes) == 0:
        warnings.append("Connector: no demand nodes produced (empty)"
                        " — check road network connectivity")
        return warnings

    # Check zone_id range
    if "zone_id" in demand_nodes.columns:
        too_high = (demand_nodes["zone_id"] >= zones).sum()
        if too_high:
            warnings.append(f"Connector: {too_high} demand nodes have "
                           f"zone_id >= {zones}")

    # Check fraction_along
    if "fraction_along" in demand_nodes.columns:
        out_of_range = (
            (demand_nodes["fraction_along"] < 0) |
            (demand_nodes["fraction_along"] > 1)
        ).sum()
        if out_of_range:
            warnings.append(f"Connector: {out_of_range} demand nodes have "
                           f"fraction_along outside [0, 1]")

    # Check heat load > 0
    if "total_heat_load_kw" in demand_nodes.columns:
        zero_load = (demand_nodes["total_heat_load_kw"] <= 0).sum()
        if zero_load:
            warnings.append(f"Connector: {zero_load} demand nodes have "
                           f"non-positive heat load")

    # Check duplicate node_id
    if "node_id" in demand_nodes.columns and demand_nodes["node_id"].duplicated().any():
        warnings.append("Connector: duplicate node_id detected")

    # Check branch pipes
    if branch_pipes is None or len(branch_pipes) == 0:
        warnings.append("Connector: no branch pipes produced")
    elif "pipe_id" in branch_pipes.columns and branch_pipes["pipe_id"].duplicated().any():
        warnings.append("Connector: duplicate pipe_id detected")

    return warnings
