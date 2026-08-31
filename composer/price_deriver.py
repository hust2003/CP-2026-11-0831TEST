"""Energy price derivation from CNKI data and provincial benchmarks.

Produces ``EnergyPriceProfile`` for a city by combining provincial
benchmark tables, national fallback values, and standard Chinese TOU
period definitions.  The TOU profile is revenue-neutral: the 8760-hour
arithmetic mean equals the flat electricity price.

Usage::

    >>> from composer.price_deriver import derive_prices
    >>> p = derive_prices("西安", "陕西省")
    >>> assert len(p.electricity_tou_8760h) == 8760
    >>> mean = sum(p.electricity_tou_8760h) / 8760
    >>> assert abs(mean - p.electricity_flat) / p.electricity_flat < 0.001
"""

from __future__ import annotations

from composer.constants import (
    DEFAULT_TOU_RATIO,
    NATIONAL_COAL_PRICE,
    NATIONAL_FLAT_ELECTRICITY,
    NATIONAL_GAS_PRICE,
    PROVINCIAL_COAL_PRICES,
    PROVINCIAL_FLAT_PRICES,
    PROVINCIAL_GAS_PRICES,
    PROVINCIAL_TOU_RATIOS,
    TOU_PERIODS,
)
from composer.types import Demographics, EnergyPriceProfile

# =============================================================================
# Provincial biomass price table (to be populated from CABR platform fixtures)
# =============================================================================

_PROVINCIAL_BIOMASS_PRICES: dict[str, float] = {}

# =============================================================================
# TOU construction
# =============================================================================


def _build_tou_8760h(flat_price: float, tou_ratio: float) -> list[float]:
    """Build a revenue-neutral 8760-hour TOU electricity price array.

    Uses standard Chinese TOU period definitions from
    :data:`composer.constants.TOU_PERIODS`.  The valley multiplier is
    fixed at 0.5 and the peak multiplier is derived from *tou_ratio* as
    ``peak_mult = tou_ratio * 0.5``.  The base price is solved so that
    the 8760-hour arithmetic mean equals *flat_price*.

    Parameters
    ----------
    flat_price : float
        Desired flat (24h-average) electricity price [CNY/MWh].
    tou_ratio : float
        Peak-to-valley price ratio (peak_mult / 0.5).

    Returns
    -------
    list[float]
        8760 hourly electricity prices [CNY/MWh].
    """
    valley_mult = 0.5
    peak_mult = tou_ratio * valley_mult

    # Build hour-of-day → multiplier lookup for fast inner-loop dispatch
    hour_mult: dict[int, float] = {}
    for h in TOU_PERIODS["sharp_peak"]:
        hour_mult[h] = peak_mult
    for h in TOU_PERIODS["peak"]:
        hour_mult[h] = peak_mult
    for h in TOU_PERIODS["flat"]:
        hour_mult[h] = 1.0
    for h in TOU_PERIODS["valley"]:
        hour_mult[h] = valley_mult

    # Validate: all 24 hours covered, no overlaps
    assert len(hour_mult) == 24, (
        f"TOU_PERIODS must cover all 24 hours; got {len(hour_mult)} distinct hours"
    )

    # Daily weighted sum: Σ (hours_in_period × multiplier) for one 24h day
    daily_weighted = sum(hour_mult.values())

    # Revenue-neutral base price:
    #   base * daily_weighted / 24 = flat_price
    #   → base = flat_price * 24 / daily_weighted
    base = flat_price * 24.0 / daily_weighted

    # Build 8760h array: 365 identical days
    prices: list[float] = []
    for _ in range(365):
        for h in range(24):
            prices.append(base * hour_mult[h])

    return prices


# =============================================================================
# Public API
# =============================================================================


def derive_prices(
    city: str,
    province: str,
    demographics: Demographics | None = None,
) -> EnergyPriceProfile:
    """Derive energy prices for a city.

    Resolves electricity (flat + TOU), gas, coal, and biomass prices
    through a three-tier chain: provincial benchmark table, CNKI
    statistical database, national fallback.  Currently CNKI lookups
    are not yet implemented; the chain is ``provincial → national``.

    Parameters
    ----------
    city : str
        City name, e.g. ``"西安"``.
    province : str
        Province or autonomous region name, e.g. ``"陕西省"``.
    demographics : Demographics or None, optional
        City demographics (reserved for future CNKI price lookups;
        currently unused).

    Returns
    -------
    EnergyPriceProfile
        City-level energy price profile.  ``electricity_tou_8760h`` is
        always a length-8760 list.  ``biomass_price_CNY_per_MWh`` is
        ``None`` when no provincial or national data exists.
    """
    # ---- Electricity flat price ------------------------------------------
    if province in PROVINCIAL_FLAT_PRICES:
        flat_price = PROVINCIAL_FLAT_PRICES[province]
        elec_source = f"provincial benchmark ({province})"
    else:
        flat_price = NATIONAL_FLAT_ELECTRICITY
        elec_source = "national fallback"

    # ---- TOU ratio --------------------------------------------------------
    if province in PROVINCIAL_TOU_RATIOS:
        tou_ratio = PROVINCIAL_TOU_RATIOS[province]
        tou_source = f"provincial benchmark ({province})"
    else:
        tou_ratio = DEFAULT_TOU_RATIO
        tou_source = "national fallback"

    # ---- Build 8760h TOU array -------------------------------------------
    tou_8760h = _build_tou_8760h(flat_price, tou_ratio)

    # ---- Gas price --------------------------------------------------------
    if province in PROVINCIAL_GAS_PRICES:
        gas_price = PROVINCIAL_GAS_PRICES[province]
        gas_source = f"provincial benchmark ({province})"
    else:
        gas_price = NATIONAL_GAS_PRICE
        gas_source = "national fallback"

    # ---- Coal price -------------------------------------------------------
    if province in PROVINCIAL_COAL_PRICES:
        coal_price = PROVINCIAL_COAL_PRICES[province]
        coal_source = f"provincial benchmark ({province})"
    else:
        coal_price = NATIONAL_COAL_PRICE
        coal_source = "national fallback"

    # ---- Biomass price ----------------------------------------------------
    if province in _PROVINCIAL_BIOMASS_PRICES:
        biomass_price: float | None = _PROVINCIAL_BIOMASS_PRICES[province]
        biomass_source = f"provincial benchmark ({province})"
    else:
        biomass_price = None
        biomass_source = "unavailable (no provincial benchmark)"

    # ---- Source note ------------------------------------------------------
    source_note = (
        f"Electricity: flat={flat_price} CNY/MWh (source={elec_source}), "
        f"TOU ratio={tou_ratio} (source={tou_source}). "
        f"Gas: {gas_price} CNY/MWh, source={gas_source}. "
        f"Coal: {coal_price} CNY/MWh, source={coal_source}. "
        f"Biomass: {biomass_price if biomass_price is not None else 'N/A'} CNY/MWh, "
        f"source={biomass_source}."
    )

    return EnergyPriceProfile(
        city=city,
        electricity_tou_8760h=tou_8760h,
        electricity_flat=flat_price,
        electricity_tou_ratio=tou_ratio,
        gas_price_CNY_per_MWh=gas_price,
        coal_price_CNY_per_MWh=coal_price,
        biomass_price_CNY_per_MWh=biomass_price,
        source_note=source_note,
    )
