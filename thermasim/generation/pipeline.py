"""数据生成流水线，编排场景、气象、需求和电价生成。

编排四步合成数据生成流程：(1) 场景结构，(2) 气象剖面，(3) 热需求，
(4) 电价曲线。返回一个纯字典，供下游任务消费
（Task 6 将封装为 ``GeneratedScenario`` Pydantic 模型）。

不导入 thermanexus 任何模块；仅依赖 contracts + 同级 generation 模块。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from contracts.boundary import ElectricityPriceCurve
from thermasim.generation.demand import generate_demand
from thermasim.generation.scenario import generate_scenario
from thermasim.generation.weather import generate_weather

# ---------------------------------------------------------------------------
# Chinese general-commercial time-of-use period classification
# ---------------------------------------------------------------------------

# Each tuple is (start_hour, end_hour) where the interval is [start, end).
# Classification follows standard Chinese TOU tariff structure.

_SHARP_PEAK_INTERVALS: list[tuple[int, int]] = [
    (10, 12),
    (14, 17),
]
_PEAK_INTERVALS: list[tuple[int, int]] = [
    (8, 10),
    (12, 14),
    (17, 19),
]
_FLAT_INTERVALS: list[tuple[int, int]] = [
    (6, 8),
    (19, 22),
]
# Valley: 22-6 (everything not covered above)


# ---------------------------------------------------------------------------
# Timestep computation
# ---------------------------------------------------------------------------


def _compute_timesteps(temporal_config: dict[str, Any]) -> list[int]:
    """Compute hour-index list from heating-season dates and time resolution.

    Parameters
    ----------
    temporal_config : dict
        Must contain ``heating_season`` with ``start`` and ``end`` as
        ``"MM-DD"`` strings, and optionally ``time_resolution_h`` (default 1).

    Returns
    -------
    list[int]
        Hour indices ``[0, 1, ..., T-1]`` where *T* = n_days * 24 / resolution.
    """
    hs = temporal_config.get("heating_season", {})
    start_str: str = hs.get("start", "11-01")
    end_str: str = hs.get("end", "03-31")
    resolution_h: int = temporal_config.get("time_resolution_h", 1)

    start_month, start_day = map(int, start_str.split("-"))
    end_month, end_day = map(int, end_str.split("-"))

    # Use a fixed non-leap reference year for consistent day counting.
    ref_year = 2025
    start_date = datetime(ref_year, start_month, start_day)
    end_date = datetime(ref_year, end_month, end_day)

    # If end is on or before start in the calendar year, it wraps to next year
    # (e.g., Nov 1 -> Mar 31 of the following year).
    if end_date <= start_date:
        end_date = datetime(ref_year + 1, end_month, end_day)

    n_days = (end_date - start_date).days + 1  # inclusive both ends
    n_hours = n_days * 24 // resolution_h
    return list(range(n_hours))


# ---------------------------------------------------------------------------
# Electricity price generation
# ---------------------------------------------------------------------------


def _classify_hour(hour_of_day: int) -> str:
    """Classify an hour (0-23) into TOU period.

    Returns one of ``"sharp_peak"``, ``"peak"``, ``"flat"``, ``"valley"``.
    """
    for start, end in _SHARP_PEAK_INTERVALS:
        if start <= hour_of_day < end:
            return "sharp_peak"
    for start, end in _PEAK_INTERVALS:
        if start <= hour_of_day < end:
            return "peak"
    for start, end in _FLAT_INTERVALS:
        if start <= hour_of_day < end:
            return "flat"
    return "valley"


# Multipliers: peak/sharp_peak = 1.5, flat = 1.0, valley = 0.5
# This yields a peak-to-valley ratio of 1.5 / 0.5 = 3:1.
_TOU_MULTIPLIER: dict[str, float] = {
    "sharp_peak": 1.5,
    "peak": 1.5,
    "flat": 1.0,
    "valley": 0.5,
}


def generate_electricity_price(
    timesteps: list[int],
    price_level: float,
) -> ElectricityPriceCurve:
    """Generate time-of-use electricity price curve for Chinese TOU tariff.

    Parameters
    ----------
    timesteps : list[int]
        Hour indices for which to generate prices.
    price_level : float
        Base price level (flat-period price) in CNY/MWh.

    Returns
    -------
    ElectricityPriceCurve
        With ``prices`` array matching *timesteps* length and TOU variation.

    Notes
    -----
    Chinese general-commercial TOU periods:
    - Sharp peak: 10-12, 14-17 (multiplier 1.5)
    - Peak: 8-10, 12-14, 17-19 (multiplier 1.5)
    - Flat: 6-8, 19-22 (multiplier 1.0)
    - Valley: 22-6 (multiplier 0.5)

    Peak-to-valley ratio = 1.5 / 0.5 = 3:1.
    """
    prices = [
        round(price_level * _TOU_MULTIPLIER[_classify_hour(t % 24)], 6)
        for t in timesteps
    ]
    return ElectricityPriceCurve(
        timesteps=list(timesteps),
        prices=prices,
        currency="CNY",
        unit="MWh",
    )


# ---------------------------------------------------------------------------
# Full pipeline
# ---------------------------------------------------------------------------


def run_generation_pipeline(params: dict[str, Any]) -> dict[str, Any]:
    """Run the complete four-step data generation pipeline.

    Pipeline steps:
    1. ``generate_scenario(params)`` -> ScenarioModel
    2. ``generate_weather(lat, lng, timesteps, seed)`` -> WeatherProfile
    3. ``generate_demand(scenario, weather)`` -> DemandProfile
    4. ``generate_electricity_price(timesteps, price_level)`` -> ElectricityPriceCurve

    Parameters
    ----------
    params : dict
        Parameter dictionary with all fields required by
        :func:`~thermasim.generation.scenario.generate_scenario`, plus:

        - ``city``: dict with ``lat`` (float) and ``lng`` (float).
        - ``random_seed``: int seed for weather generation.
        - ``economic``: dict with ``electricity_price_CNY_per_MWh`` for the
          base price level.

    Returns
    -------
    dict
        With keys ``"scenario"`` (ScenarioModel), ``"weather"``
        (WeatherProfile dict), ``"demand"`` (DemandProfile dict),
        ``"electricity"`` (ElectricityPriceCurve dict).
    """
    # --- Step 0: extract pipeline-level parameters ---
    city: dict[str, Any] = params.get("city", {})
    lat: float = float(city.get("lat", 39.9))
    lng: float = float(city.get("lng", 116.4))
    random_seed: int | None = params.get("random_seed")

    temporal_config: dict[str, Any] = params.get("temporal", {})
    timesteps = _compute_timesteps(temporal_config)

    economic: dict[str, Any] = params.get("economic", {})
    electricity_price_level: float = float(
        economic.get("electricity_price_CNY_per_MWh", 650.0)
    )

    # --- Step 1: scenario ---
    scenario = generate_scenario(params)

    # --- Step 2: weather ---
    weather = generate_weather(
        lat=lat,
        lng=lng,
        timesteps=timesteps,
        random_seed=random_seed,
    )

    # --- Step 3: demand ---
    # B5：南方间歇供暖夜间 setback——场景配置 → 生成侧（C7 不变）
    demand = generate_demand(
        scenario, weather,
        southern_setback=scenario.comfort.southern_setback,
    )

    # --- Step 4: electricity price ---
    electricity = generate_electricity_price(
        timesteps=timesteps,
        price_level=electricity_price_level,
    )

    return {
        "scenario": scenario,
        "weather": weather.model_dump(),
        "demand": demand.model_dump(),
        "electricity": electricity.model_dump(),
    }
