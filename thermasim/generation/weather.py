"""从纬度、经度和时间步合成气象数据。

纯 NumPy + 标准库 —— 无外部 API 调用。生成 ``WeatherProfile`` 对象，
可同时供 thermanexus 和 thermasim 消费。
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Sequence

import numpy as np

from contracts.boundary import WeatherProfile

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Wind speed Weibull scale by latitude band
_WIND_SCALE_LAT_BANDS = [
    (25.0, 5.5),   # coastal south: higher mean wind
    (35.0, 4.5),   # central
    (45.0, 3.5),   # northern plains
    (90.0, 3.0),   # far north
]


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _wind_scale(lat: float) -> float:
    """Weibull scale parameter (m/s) for a given latitude."""
    for bound, scale in _WIND_SCALE_LAT_BANDS:
        if abs(lat) < bound:
            return scale
    return _WIND_SCALE_LAT_BANDS[-1][1]


def _seasonal_term(doy: int) -> float:
    """Continuous seasonal temperature anomaly for a given day-of-year.

    Minimum at doy ~15 (Jan 15, coldest), maximum at doy ~197 (Jul 16).
    Amplitude ±15 °C approximates the monthly-mean formula when averaged
    over calendar months.
    """
    return -15.0 * math.cos(2.0 * math.pi * (doy - 15) / 365.0)


def _daily_mean_temp(lat: float, doy: int, year_bias: float) -> float:
    """Daily mean temperature from latitude regression (continuous in doy).

    T_daily ≈ 26 - 0.8 × |lat - 23| + seasonal_term(doy) + interannual_bias
    """
    lat_term = 26.0 - 0.8 * abs(lat - 23.0)
    return lat_term + _seasonal_term(doy) + year_bias


def _diurnal_range(lat: float, doy: int) -> float:
    """Diurnal temperature range in °C, continuous in day-of-year.

    Returns range in [3, 18] °C.  Peak near summer solstice (~15 °C),
    minimum near winter solstice (~5 °C).  Modestly larger at higher latitudes.
    """
    d_base = 10.0
    d_season = -5.0 * math.cos(2.0 * math.pi * (doy - 15) / 365.0)
    raw = d_base + d_season
    raw *= 1.0 + 0.01 * (abs(lat) - 30.0)
    return max(3.0, min(18.0, raw))


def _diurnal_temp(hour_of_day: int, amplitude: float) -> float:
    """Asymmetric sinusoidal diurnal temperature deviation.

    Minimum at 05:00, maximum at 14:00.  Rising phase 9 h, falling phase 15 h.
    Returns deviation in °C to add to daily mean.
    """
    hour_norm = (hour_of_day - 5) % 24
    if hour_norm < 9:  # 5:00 → 14:00, rising
        return float(amplitude * math.sin(math.pi * hour_norm / 9.0 - math.pi / 2.0))
    else:  # 14:00 → 29:00 (= 5:00 next day), falling
        return float(
            amplitude * math.sin(math.pi * (hour_norm - 9.0) / 15.0 + math.pi / 2.0)
        )


def _solar_declination(doy: int) -> float:
    """Solar declination angle in radians for day-of-year (1-indexed)."""
    return math.radians(23.45) * math.sin(2.0 * math.pi * (284 + doy) / 365.0)


def _solar_elevation_sin(
    lat_rad: float, decl_rad: float, hour_angle_rad: float
) -> float:
    """Sine of solar elevation angle (clipped to >= 0)."""
    raw = math.sin(lat_rad) * math.sin(decl_rad) + math.cos(lat_rad) * math.cos(
        decl_rad
    ) * math.cos(hour_angle_rad)
    return max(0.0, raw)


def _hour_angle_rad(hour_of_day: float, lng: float) -> float:
    """Solar hour angle in radians.

    Accounts for longitude offset from 120°E (China Standard Time meridian).
    """
    solar_hour = hour_of_day - 12.0 + (lng - 120.0) / 15.0
    return math.radians(15.0 * solar_hour)


def _seasonal_cloud_base(doy: int) -> float:
    """Base cloud fraction by day-of-year (0=clear, 1=overcast).

    Peak cloudiness near winter solstice, minimum near summer solstice
    (North China pattern).
    """
    return 0.4 + 0.2 * math.cos(2.0 * math.pi * (doy - 15) / 365.0)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def generate_weather(
    lat: float,
    lng: float,
    timesteps: Sequence[int],
    random_seed: int | None = None,
) -> WeatherProfile:
    """Generate synthetic hourly weather data for a given location.

    Parameters
    ----------
    lat : float
        Latitude in degrees (positive = North).
    lng : float
        Longitude in degrees (positive = East).
    timesteps : sequence of int
        Hour indices for which to generate weather.
    random_seed : int or None, optional
        Seed for reproducibility.  ``None`` yields non-deterministic output.

    Returns
    -------
    WeatherProfile
        With fields ``timesteps``, ``T_ambient``, ``GHI``, ``wind_speed``,
        all of length len(timesteps).

    Notes
    -----
    Temperature model: latitude regression for monthly mean + asymmetric
    sine diurnal cycle (min 05:00, max 14:00) + N(0, 0.5 °C) interannual
    bias.  No day-to-day stochastic perturbation — the diurnal cycle alone
    guarantees |Δt| ≤ 5 °C/h.

    GHI model: clear-sky solar geometry + two-state cloud Markov chain.

    Wind model: Weibull(k=2) with scale parameter determined by latitude band.
    """
    n_steps = len(timesteps)
    rng = np.random.default_rng(random_seed)

    if n_steps == 0:
        return WeatherProfile(timesteps=[], TAmbient=[], GHI=[], wind_speed=[])

    # Interannual perturbation — constant offset for the whole profile
    year_bias = float(rng.normal(0.0, 0.5))

    # Wind speed Weibull scale
    wind_scale = _wind_scale(lat)

    # Cloud Markov chain state (0=clear, 1=cloudy)
    cloud_state = 0

    # Pre-compute lat in radians
    lat_rad = math.radians(lat)

    # Output buffers
    t_out_list: list[float] = []
    ghi_list: list[float] = []
    wind_list: list[float] = []

    t_gen = time.perf_counter()
    for t in timesteps:
        hour_of_year = t % 8760
        hour_of_day = hour_of_year % 24
        doy = (hour_of_year // 24) + 1  # 1-indexed day of year

        # ---- Temperature ----
        t_daily = _daily_mean_temp(lat, doy, year_bias)
        d_range = _diurnal_range(lat, doy)
        t_diurnal = _diurnal_temp(hour_of_day, d_range / 2.0)
        t_out_list.append(round(t_daily + t_diurnal, 6))

        # ---- GHI ----
        decl = _solar_declination(doy)
        h_angle = _hour_angle_rad(float(hour_of_day), lng)
        sin_el = _solar_elevation_sin(lat_rad, decl, h_angle)
        ghi_clear = 1000.0 * sin_el

        if ghi_clear > 0.0:
            # Cloud Markov transition
            cloud_base = _seasonal_cloud_base(doy)
            if cloud_state == 0:
                p_stay = 0.85 + 0.05 * (1.0 - cloud_base)
                if rng.random() > p_stay:
                    cloud_state = 1
            else:
                p_stay = 0.75 + 0.10 * cloud_base
                if rng.random() > p_stay:
                    cloud_state = 0

            # Cloud attenuation
            if cloud_state == 0:
                atten = float(rng.uniform(0.85, 1.0))
            else:
                atten = float(rng.uniform(0.10, 0.40))

            ghi_list.append(round(ghi_clear * atten, 6))
        else:
            ghi_list.append(0.0)

        # ---- Wind speed ----
        ws = float(wind_scale) * float(rng.weibull(2.0))
        wind_list.append(round(min(ws, 40.0), 6))

    logger.info(
        "synthetic weather: %d hours in %.1fs (lat=%.1f, lng=%.1f)",
        n_steps, time.perf_counter() - t_gen, lat, lng,
    )
    return WeatherProfile(
        timesteps=list(timesteps),
        TAmbient=t_out_list,
        GHI=ghi_list,
        wind_speed=wind_list,
    )
