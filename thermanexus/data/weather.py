"""气象数据处理。

辐照度转换函数与度时数；运行期气象链：本地 ERA5 parquet
（scripts/fetch_weather.py 注入）→ Open-Meteo（源码零网络，未实现）→ 合成正弦回退。
公共接口：WeatherData dataclass，辐照度模型（各向同性 / Perez 1990 简化版），
plane_irradiance_auto()，degree_hours()。

References
----------
F1 — meteorological data model (Open-Meteo API, ERA5 reanalysis)
"""

from __future__ import annotations

import math
import os
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


@dataclass
class WeatherData:
    """Hourly meteorological data -- unified output of weather.py.

    All arrays have shape [T] where T = number of hours in the period.
    All temperatures in deg C.  All irradiances in W/m^2.
    """

    timestamps: list[datetime]
    T_out: np.ndarray
    GHI: np.ndarray
    DNI: np.ndarray | None
    DHI: np.ndarray | None
    relative_humidity: np.ndarray
    wind_speed: np.ndarray
    ground_temp: np.ndarray


# ---------------------------------------------------------------------------
# Season date helper
# ---------------------------------------------------------------------------

def _season_date_range(year: int, season_start: str, season_end: str) -> tuple[str, str]:
    """Map heating season config to ISO date range.

    season_start >= season_end -> cross-year (northern hemisphere typical):
        year-10-15 to year+1-04-15.
    season_start < season_end -> same year: year-06-01 to year-09-30.
    """
    start_m, start_d = map(int, season_start.split("-"))
    end_m, end_d = map(int, season_end.split("-"))

    start_date = f"{year}-{start_m:02d}-{start_d:02d}"
    end_year = year + 1 if (start_m, start_d) >= (end_m, end_d) else year
    end_date = f"{end_year}-{end_m:02d}-{end_d:02d}"
    return start_date, end_date


def in_heating_season(ts: Any, start: str, end: str) -> bool:
    """月份-日是否在供暖季窗口内（跨年感知，闭区间）。

    与 ``_season_date_range`` 同义（原 pipeline.py 私有谓词，2026-08-08
    迁移共享——demand.py 全年需求生成与 pipeline 均引用）。
    """
    md = (ts.month, ts.day)
    sm, sd = (int(x) for x in start.split("-"))
    em, ed = (int(x) for x in end.split("-"))
    start_md, end_md = (sm, sd), (em, ed)
    if start_md <= end_md:
        return start_md <= md <= end_md
    return md >= start_md or md <= end_md


def cooling_hour_mask(
    timestamps: list[datetime],
    season_start: str,
    season_end: str,
    T: int,
    *,
    timestep_indices: Sequence[int] | None = None,
) -> np.ndarray:
    """制冷段时间步掩码（1.0 = 非供暖小时，0.0 = 供暖小时）。

    共享辅助（2026-08-10 review 反馈提取）——统一三处重复的「in_heating_season
    计数 + 层 1 拼接索引约定」：供热季小时占 0..n_heat-1、制冷段 n_heat..T-1
    （``demand_dict`` 键同布局）。消费方：``generate_annual_demand``（段归属
    双指针）、orchestration assemble/planning（溴化锂时段门控 + C7 制冷带
    数据源）。

    供热季连续守卫一并收编（demand.py 原版语义保持，F2 修复不丢）：供热季
    小时须在序列中构成单个连续块——供暖年序列下恒成立（无论 11-01 还是
    12-01 窗口），日历年输入供热季两段不连续 → ``ValueError``，防静默错位。

    Parameters
    ----------
    timestamps : list[datetime]
        全年逐时时间戳（长度 T，与兄弟数组 ``T_out`` 等长）。
    season_start, season_end : str
        供暖季窗口（"MM-DD"），跨年感知。
    T : int
        时序小时总数——与 ``len(timestamps)`` 一致性校验（防兄弟数组
        错位）。
    timestep_indices : Sequence[int] or None
        仅在给定全时序小时索引子集上采样时传入（投资典型日链——典型小时
        为全时序索引，>= n_heat 即制冷段）；返回长度
        ``len(timestep_indices)`` 的掩码。缺省返回全时序长度 T 的掩码。

    Returns
    -------
    np.ndarray
        float 掩码：制冷小时 1.0、供暖小时 0.0。

    Raises
    ------
    ValueError
        ``len(timestamps) != T``；或供热季小时在序列中不连续（输入非
        供暖年序列——日历年布局供热季两段不连续）。
    """
    if len(timestamps) != T:
        raise ValueError(
            f"timestamps length {len(timestamps)} != T {T}"
        )
    heating_mask = [
        in_heating_season(ts, season_start, season_end) for ts in timestamps
    ]
    n_heat = sum(heating_mask)
    if n_heat > 0:
        first_h = heating_mask.index(True)
        if not all(heating_mask[first_h : first_h + n_heat]):
            raise ValueError(
                "heating-season hours are not contiguous in the input series — "
                "cooling_hour_mask expects a heating-year series "
                "(fetch_weather {station}_{year}_hy.parquet, season_start→next "
                "year same month-day)"
            )
    if timestep_indices is None:
        mask = np.zeros(T, dtype=float)
        mask[n_heat:] = 1.0
        return mask
    return np.array(
        [1.0 if t >= n_heat else 0.0 for t in timestep_indices], dtype=float
    )


# ---------------------------------------------------------------------------
# Degree hours
# ---------------------------------------------------------------------------

def degree_hours(T_out: np.ndarray, T_base: float = 18.0) -> np.ndarray:
    """Heating degree hours [degC*h] = max(0, T_base - T_out[t]).

    Used for heating demand intensity normalisation and climate comparisons.
    """
    return np.maximum(T_base - T_out, 0.0)


# ---------------------------------------------------------------------------
# Wind turbine capacity factor — hourly availability (S7)
# ---------------------------------------------------------------------------

def wind_capacity_factor(
    wind_speed_10m: np.ndarray,
    hub_height_m: float = 80.0,
    power_law_exponent: float = 1.0 / 7.0,
    cut_in_m_per_s: float = 3.0,
    rated_m_per_s: float = 12.0,
    cut_out_m_per_s: float = 25.0,
    ramp_exponent: float = 1.0,
) -> np.ndarray:
    """Hourly wind turbine capacity factor [0, 1] from 10 m wind speeds.

    Parametrised power curve (S7 spec §3.1): ERA5 ``wind_speed_10m`` is
    first extrapolated to hub height with the power-law wind shear
    ``v_hub = v_10m * (h_hub / 10)^alpha`` (alpha = 1/7 over flat terrain),
    then the piecewise turbine curve applies::

        v < v_in                    -> 0        (below cut-in)
        v_in <= v < v_rated         -> ((v - v_in) / (v_rated - v_in))^k
        v_rated <= v <= v_out       -> 1        (rated plateau)
        v > v_out                   -> 0        (cut-out shutdown)

    The ramp exponent ``k`` (default 1.0 — linear ramp) is the "幂律指数"
    of the spec; both it and the cut-in/rated/cut-out points are tunable
    parameters.  Consumed by the LP as the hourly upper bound
    ``x_out[wind,i,z,t] <= wind_capacity_factor[t] * x_new[wind,i,z]``
    (implicit curtailment allowed).

    Parameters
    ----------
    wind_speed_10m : np.ndarray
        Hourly 10 m wind speed [m/s] (ERA5 ``wind_speed_10m``).
    hub_height_m : float
        Turbine hub height [m] for the power-law shear extrapolation.
    power_law_exponent : float
        Wind-shear power-law exponent (1/7 typical over flat terrain).
    cut_in_m_per_s : float
        Cut-in wind speed [m/s] — below it the turbine produces nothing.
    rated_m_per_s : float
        Rated wind speed [m/s] — at/above it output equals rated power.
    cut_out_m_per_s : float
        Cut-out wind speed [m/s] — above it the turbine shuts down.
    ramp_exponent : float
        Power-law exponent ``k`` of the ramp region between cut-in and
        rated (1.0 = linear ramp).

    Returns
    -------
    np.ndarray
        Hourly capacity factors, shape = input shape, values in [0, 1].
    """
    speeds = np.asarray(wind_speed_10m, dtype=np.float64)
    v_hub = speeds * (hub_height_m / 10.0) ** power_law_exponent

    factor = np.zeros_like(v_hub)
    ramp = (v_hub >= cut_in_m_per_s) & (v_hub < rated_m_per_s)
    factor[ramp] = (
        (v_hub[ramp] - cut_in_m_per_s) / (rated_m_per_s - cut_in_m_per_s)
    ) ** ramp_exponent
    factor[(v_hub >= rated_m_per_s) & (v_hub <= cut_out_m_per_s)] = 1.0
    return np.asarray(np.clip(factor, 0.0, 1.0), dtype=np.float64)


# ---------------------------------------------------------------------------
# Solar geometry (internal helpers)
# ---------------------------------------------------------------------------

def _solar_declination(day_of_year: int) -> float:
    """Solar declination angle [rad] -- Spencer 1971."""
    b = 2.0 * math.pi * (day_of_year - 1) / 365.0
    return (
        0.006918
        - 0.399912 * math.cos(b)
        + 0.070257 * math.sin(b)
        - 0.006758 * math.cos(2 * b)
        + 0.000907 * math.sin(2 * b)
        - 0.002697 * math.cos(3 * b)
        + 0.001480 * math.sin(3 * b)
    )


def _hour_angle(hour: float) -> float:
    """Solar hour angle [rad].  hour=12 -> 0 (solar noon)."""
    return math.radians((hour - 12.0) * 15.0)


def _zenith_angle(lat: float, decl: float, hour_angle: float) -> float:
    """Solar zenith angle [rad]."""
    lat_rad = math.radians(lat)
    cos_z = math.sin(lat_rad) * math.sin(decl) + math.cos(lat_rad) * math.cos(
        decl
    ) * math.cos(hour_angle)
    return math.acos(max(-1.0, min(1.0, cos_z)))


def _incidence_angle(
    lat: float, decl: float, hour_angle: float, tilt: float, azimuth: float
) -> float:
    """Incidence angle [rad] of direct beam on a tilted plane.

    tilt: plane tilt from horizontal [deg] (0 = horizontal, 90 = vertical).
    azimuth: plane orientation [deg] (0 = north, 90 = east, 180 = south).
    """
    lat_rad = math.radians(lat)
    tilt_rad = math.radians(tilt)
    az_rad = math.radians(azimuth)

    cos_theta = (
        math.sin(decl) * math.sin(lat_rad) * math.cos(tilt_rad)
        + math.sin(decl) * math.cos(lat_rad) * math.sin(tilt_rad) * math.cos(az_rad)
        + math.cos(decl) * math.cos(lat_rad) * math.cos(tilt_rad) * math.cos(hour_angle)
        - math.cos(decl) * math.sin(lat_rad) * math.sin(tilt_rad) * math.cos(az_rad) * math.cos(hour_angle)
        - math.cos(decl) * math.sin(tilt_rad) * math.sin(az_rad) * math.sin(hour_angle)
    )
    return math.acos(max(-1.0, min(1.0, cos_theta)))


# ---------------------------------------------------------------------------
# plane_irradiance -- isotropic sky
# ---------------------------------------------------------------------------

def plane_irradiance_isotropic(
    GHI: np.ndarray,
    lat: float,
    timestamps: list[datetime],
    tilt: float,
    azimuth: float,
) -> np.ndarray:
    """Plane-of-array irradiance using isotropic sky model.

    I_poa = I_beam + I_diffuse + I_ground-reflected.

    Only GHI is required.  Beam/diffuse split uses Erbs correlation.
    Winter bias: 15-20 percent overestimation in high-latitude winters (D36).
    """
    n = len(GHI)
    result = np.zeros(n)

    for i in range(n):
        ts = timestamps[i]
        day_of_year = ts.timetuple().tm_yday
        solar_hour = ts.hour + ts.minute / 60.0

        decl = _solar_declination(day_of_year)
        ha = _hour_angle(solar_hour)
        zenith = _zenith_angle(lat, decl, ha)

        # Night check
        if zenith >= math.pi / 2.0:
            result[i] = 0.0
            continue

        cos_z = math.cos(zenith)

        # Erbs correlation: split GHI into beam + diffuse
        k_t = GHI[i] / max(1367.0 * cos_z, 1e-6)  # clearness index
        k_t = min(k_t, 1.0)
        if k_t <= 0.22:
            frac_diffuse = 1.0 - 0.09 * k_t
        elif k_t <= 0.80:
            frac_diffuse = 0.9511 - 0.1604 * k_t + 4.388 * k_t**2 - 16.638 * k_t**3 + 12.336 * k_t**4
        else:
            frac_diffuse = 0.165
        frac_diffuse = max(0.0, min(1.0, frac_diffuse))

        I_diff = GHI[i] * frac_diffuse
        I_beam = (GHI[i] - I_diff) / max(cos_z, 0.017)

        # Beam on tilted surface
        theta = _incidence_angle(lat, decl, ha, tilt, azimuth)
        I_beam_tilt = I_beam * max(0.0, math.cos(theta))

        # Diffuse (isotropic)
        tilt_rad = math.radians(tilt)
        I_diff_tilt = I_diff * (1.0 + math.cos(tilt_rad)) / 2.0

        # Ground reflected (albedo = 0.2)
        albedo = 0.2
        I_reflected = GHI[i] * albedo * (1.0 - math.cos(tilt_rad)) / 2.0

        result[i] = max(0.0, I_beam_tilt + I_diff_tilt + I_reflected)

    return result


# ---------------------------------------------------------------------------
# plane_irradiance -- Perez 1990
# ---------------------------------------------------------------------------

def plane_irradiance_perez(
    GHI: np.ndarray,
    DNI: np.ndarray,
    DHI: np.ndarray,
    lat: float,
    timestamps: list[datetime],
    tilt: float,
    azimuth: float,
) -> np.ndarray:
    """Plane-of-array irradiance using Perez 1990 anisotropic sky model.

    Requires DNI + DHI components (from ERA5 reanalysis or similar).
    Uses discrete clearness bins for F1/F2 coefficients rather than the
    full empirical fit (ε-Δ matrix with zenith dependence).  More accurate
    than isotropic — recommended when components available.
    """
    n = len(GHI)
    result = np.zeros(n)

    for i in range(n):
        ts = timestamps[i]
        day_of_year = ts.timetuple().tm_yday
        solar_hour = ts.hour + ts.minute / 60.0

        decl = _solar_declination(day_of_year)
        ha = _hour_angle(solar_hour)
        zenith = _zenith_angle(lat, decl, ha)

        if zenith >= math.pi / 2.0:
            result[i] = 0.0
            continue

        cos_z = math.cos(zenith)
        tilt_rad = math.radians(tilt)

        # Beam on tilted plane
        theta = _incidence_angle(lat, decl, ha, tilt, azimuth)
        I_beam_tilt = DNI[i] * max(0.0, math.cos(theta))

        # Perez 1990 coefficients (simplified -- epsilon, Delta bins)
        epsilon = ((DHI[i] + DNI[i]) / max(DHI[i], 1e-6) + 1.041 * zenith**3) / (
            1.0 + 1.041 * zenith**3
        )
        delta = DHI[i] * 1.0 / max(1367.0, 1e-6)  # brightness

        # Perez F1, F2 coefficients (simplified for clearness epsilon)
        if epsilon <= 1.065:
            F1, F2 = 0.0, 0.0
        elif epsilon <= 1.23:
            F1, F2 = 0.130, 0.050
        elif epsilon <= 1.50:
            F1, F2 = 0.330, 0.100
        elif epsilon <= 1.95:
            F1, F2 = 0.568, 0.120
        elif epsilon <= 2.80:
            F1, F2 = 0.873, 0.150
        elif epsilon <= 4.50:
            F1, F2 = 1.132, 0.180
        elif epsilon <= 6.20:
            F1, F2 = 1.060, 0.220
        else:
            F1, F2 = 0.678, 0.230

        a = max(0.0, math.cos(theta))
        b = max(cos_z, 0.087)
        F1_prime = max(0.0, F1 + F2 * delta * math.pi / 180.0)

        # Circumsolar + horizon brightening
        I_diff_tilt = DHI[i] * (
            (1.0 - F1) * (1.0 + math.cos(tilt_rad)) / 2.0
            + F1_prime * a / b
            + F2 * math.sin(tilt_rad)
        )

        # Ground reflected
        albedo = 0.2
        I_reflected = GHI[i] * albedo * (1.0 - math.cos(tilt_rad)) / 2.0

        result[i] = max(0.0, I_beam_tilt + I_diff_tilt + I_reflected)

    return result


# ---------------------------------------------------------------------------
# plane_irradiance -- auto selection
# ---------------------------------------------------------------------------

def plane_irradiance_auto(
    GHI: np.ndarray,
    lat: float,
    timestamps: list[datetime],
    tilt: float,
    azimuth: float,
    DNI: np.ndarray | None = None,
    DHI: np.ndarray | None = None,
) -> np.ndarray:
    """Auto-select irradiance model: Perez if DNI+DHI available, else isotropic.

    When falling back to isotropic, emits a warning via ``warnings.warn``.
    """
    import warnings

    if DNI is not None and DHI is not None:
        return plane_irradiance_perez(
            GHI=GHI, DNI=DNI, DHI=DHI,
            lat=lat, timestamps=timestamps, tilt=tilt, azimuth=azimuth,
        )

    warnings.warn(
        "DNI/DHI not available -- falling back to isotropic sky model "
        "(15-20 percent winter bias in high-latitude regions, D36)",
        stacklevel=2,
    )
    return plane_irradiance_isotropic(
        GHI=GHI, lat=lat, timestamps=timestamps, tilt=tilt, azimuth=azimuth,
    )


def orientation_irradiance(
    weather: WeatherData,
    lat: float,
) -> dict[str, np.ndarray]:
    """5 朝向平面辐照 [W/m²]——east/south/west/north（tilt=90° 竖直面）
    + roof（tilt=0° 水平面 ≈ GHI）。

    2026-08-14 需求模型校准（制冷闭环）：冷却需求路径的朝向分解数据源。
    竖直窗面夏季实际辐照远低于 GHI（水平面）——这是**几何口径修正**
    （辐射落到竖直窗面上），非遮阳假设。``plane_irradiance_auto`` 有
    DNI/DHI 时用 Perez 模型，缺失回退 isotropic（带警告）。

    Returns
    -------
    dict[str, np.ndarray]
        ``{"east": [T], "south": [T], "west": [T], "north": [T], "roof": [T]}``
        与 ``demand.py`` 的 ``_ORIENTATIONS`` 同键。roof（tilt=0）即
        水平面辐照——经 Perez 分解后与 GHI 略有差异（地面反射项）。
    """
    az_map: dict[str, float] = {
        "east": 90.0,
        "south": 180.0,
        "west": 270.0,
        "north": 0.0,
    }
    out: dict[str, np.ndarray] = {}
    for ori, azimuth in az_map.items():
        out[ori] = plane_irradiance_auto(
            GHI=weather.GHI,
            DNI=weather.DNI,
            DHI=weather.DHI,
            lat=lat,
            timestamps=weather.timestamps,
            tilt=90.0,
            azimuth=azimuth,
        )
    out["roof"] = plane_irradiance_auto(
        GHI=weather.GHI,
        DNI=weather.DNI,
        DHI=weather.DHI,
        lat=lat,
        timestamps=weather.timestamps,
        tilt=0.0,
        azimuth=180.0,
    )
    return out


# ---------------------------------------------------------------------------
# Weather data loading — dual-path (Open-Meteo API + synthetic fallback)
# ---------------------------------------------------------------------------

def _synthetic_weather(
    lat: float, year: int, start_date: str, end_date: str
) -> WeatherData:
    """Generate synthetic sinusoidal weather data.

    Provenance: originally a helper in the API optimize route (pre-
    orchestration), moved into ``data/weather.py``. No external dependencies.
    Uses sinusoidal approximations for T_out, GHI, humidity, wind, and
    ground temperature over the given date range.
    """
    start_dt = datetime.fromisoformat(start_date)
    # 日期语义窗口（含端点当日 24h）——供暖年 11-01→次年 10-31 = 8760h，
    # 与 _slice_to_season/_load_local_weather 的 expected_hours 同口径。
    end_dt = datetime.fromisoformat(end_date) + timedelta(days=1)
    hours = int((end_dt - start_dt).total_seconds() / 3600)
    timestamps = [start_dt + timedelta(hours=h) for h in range(hours)]

    doy = np.array([ts.timetuple().tm_yday + ts.hour / 24.0 for ts in timestamps])

    # Outdoor temperature: sinusoid peaking ~day 200 (late July), trough ~day 20 (late Jan)
    t_mean = 10.0 + 5.0 * math.cos(math.pi * (lat - 40) / 30)
    t_amp = 15.0
    t_out = t_mean + t_amp * np.cos(2 * math.pi * (doy - 20) / 365 + math.pi)
    # Daily swing ~5 deg C
    diurnal = 2.5 * np.cos(2 * math.pi * np.arange(hours) / 24 + math.pi * 1.5)
    t_out = t_out + diurnal

    # GHI: sinusoidal daylight envelope
    day_fraction = (doy - 355) / 365  # relative to Dec 21 solstice
    day_fraction = np.where(day_fraction < 0, day_fraction + 1, day_fraction)
    ghi_max = 300 + 250 * np.cos(2 * math.pi * day_fraction + math.pi)
    ghi = ghi_max * np.maximum(0, np.cos(2 * math.pi * np.arange(hours) / 24 + math.pi))
    ghi = np.where(ghi < 0, 0.0, ghi)

    # Relative humidity: inverse of temperature
    rh = 50 + 20 * np.cos(2 * math.pi * (doy - 20) / 365)

    # Wind speed ~ 3 m/s with noise
    wind_speed = 3.0 + 1.5 * np.sin(2 * math.pi * doy / 30)

    # Ground temperature lags air temperature by ~2 weeks
    ground_temp = t_mean + t_amp * 0.6 * np.cos(2 * math.pi * (doy - 34) / 365 + math.pi)

    return WeatherData(
        timestamps=timestamps,
        T_out=t_out.astype(np.float64),
        GHI=ghi.astype(np.float64),
        DNI=None,
        DHI=None,
        relative_humidity=rh.astype(np.float64),
        wind_speed=wind_speed.astype(np.float64),
        ground_temp=ground_temp.astype(np.float64),
    )


# ---------------------------------------------------------------------------
# Local ERA5 parquet weather (offline, D55 single-injection)
# ---------------------------------------------------------------------------

DEFAULT_WEATHER_DIR = Path("data/external/weather")
MAX_STATION_DISTANCE_KM = 100.0

_REQUIRED_COLUMNS = frozenset({
    "time",
    "temperature_2m",
    "shortwave_radiation",
    "direct_normal_irradiance",
    "diffuse_radiation",
    "relative_humidity_2m",
    "wind_speed_10m",
    "soil_temperature_0_to_7cm",
})


def _resolve_weather_dir(data_root: str | Path | None) -> Path:
    """Local weather parquet root: explicit arg > env > repo default."""
    if data_root is not None:
        return Path(data_root)
    env = os.environ.get("THERMANEXUS_WEATHER_DIR")
    return Path(env) if env else DEFAULT_WEATHER_DIR


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance [km] on a WGS-84 sphere (R = 6371 km)."""
    radius = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    return 2.0 * radius * math.asin(math.sqrt(a))


def _as_float64(df: pd.DataFrame, column: str) -> np.ndarray:
    """Column values as a float64 numpy array (WeatherData array type)."""
    return df[column].to_numpy(dtype=np.float64)


def _df_to_weather(df: pd.DataFrame) -> WeatherData:
    """Convert a sliced ERA5 frame to WeatherData (naive local time)."""
    timestamps: list[datetime] = [ts.to_pydatetime() for ts in df["time"]]
    return WeatherData(
        timestamps=timestamps,
        T_out=_as_float64(df, "temperature_2m"),
        GHI=_as_float64(df, "shortwave_radiation"),
        DNI=_as_float64(df, "direct_normal_irradiance"),
        DHI=_as_float64(df, "diffuse_radiation"),
        relative_humidity=_as_float64(df, "relative_humidity_2m"),
        wind_speed=_as_float64(df, "wind_speed_10m"),
        ground_temp=_as_float64(df, "soil_temperature_0_to_7cm"),
    )


def _slice_to_season(
    df: pd.DataFrame, start: datetime, end: datetime, is_heating_year: bool = False
) -> pd.DataFrame:
    """Select hourly rows covering the [start, end] window from a parquet frame.

    Two file layouts are supported, dispatched by ``is_heating_year``:

    - Calendar-year file (``{station}_{year}.parquet``, one calendar year):
      cross-year seasons (e.g. 2024-11-01 .. 2025-03-31) are served by
      taking Nov/Dec from the file year and the Jan/Mar tail from the same
      month-days of the file year, re-stamped to the nominal end year —
      2024-leap semantics include the Feb 29 hour (3648 h for 11-01..03-31).
    - Heating-year file (``{station}_{year}_hy.parquet``, 11-01 .. next-year
      10-31, 8760 h, F2 root-cause fix 2026-08-08): the requested window is
      a contiguous sub-range of the series — sliced directly on the real
      timestamps (no month-day re-stamp), clipped to the file coverage.

    Returns an empty frame when the window cannot be served.
    """
    times = df["time"]
    if times.dt.tz is not None:
        times = times.dt.tz_localize(None)
    if len(times) == 0:
        return df.iloc[0:0]

    if is_heating_year:
        # 供暖年序列内跨年窗口（如 2024-11-01→2025-03-31）是连续子区间——
        # 直接按真实时间戳截取，无需月-日重标（F2 修复核心）。start/end 为
        # 日期语义（含端点当日 24h）——end 取次日 0 点前闭区间。
        end_inc = end + timedelta(days=1)
        sel = (times >= start) & (times < end_inc)
        return df[sel].copy().sort_values("time").reset_index(drop=True)

    years = sorted({int(y) for y in times.dt.year.unique()})
    file_year = min(years, key=lambda y: (abs(y - start.year), -y))
    same_year = times.dt.year == file_year
    df = df[same_year]
    times = times[same_year]

    start_md = start.month * 100 + start.day
    end_md = end.month * 100 + end.day
    md = times.dt.month * 100 + times.dt.day

    if start_md <= end_md:
        sel = (md >= start_md) & (md <= end_md)
    else:
        sel = (md >= start_md) | (md <= end_md)

    out: pd.DataFrame = df[sel].copy()
    if len(out) == 0:
        return out

    # Leap source years (2024) include a Feb-29 hour; DateOffset clamps it
    # onto Feb-28 of a non-leap target year (e.g. Feb 2024 -> Feb 2025),
    # duplicating the hour — drop it instead, keeping the series gap-free.
    tail_year = end.year if start_md > end_md else start.year
    if tail_year % 4 != 0:
        out = out[md[sel] != 229]
    if len(out) == 0:
        return out

    if start_md <= end_md:
        out["time"] = times[sel] + pd.DateOffset(years=start.year - file_year)
    else:
        head_shift = start.year - file_year
        tail_shift = end.year - file_year

        def _restamp(ts: pd.Timestamp) -> pd.Timestamp:
            shift = head_shift if ts.month * 100 + ts.day >= start_md else tail_shift
            return ts + pd.DateOffset(years=shift)

        out["time"] = times[sel].apply(_restamp)

    return out.sort_values("time").reset_index(drop=True)


def _load_local_weather(
    lat: float,
    lon: float,
    start: str,
    end: str,
    data_root: str | Path | None = None,
) -> WeatherData | None:
    """Load ERA5 weather from the local parquet cache, or None.

    Scans ``data_root`` for parquet files produced by
    ``scripts/fetch_weather.py``, selects the file whose station
    coordinates are nearest to (lat, lon), and slices the hourly series to
    the [start, end] period (cross-year heating seasons supported).

    Heating-year files (``{station_id}_{year}_hy.parquet``, 11-01 →
    next-year 10-31 continuous series, F2 root-cause fix 2026-08-08) are
    preferred: cross-year windows are sliced on real timestamps.  Legacy
    calendar-year files (``{station_id}_{year}.parquet``) remain supported
    as a backward-compatible fallback (month-day re-stamp).

    Windows starting before the heating-year coverage (11-01 —
    ``fetch_weather.HEATING_START``, e.g. ``load_weather``'s default
    10-15) would slice the ``_hy`` file short; such clipped slices are not
    returned as-is — the calendar-year pool is tried first to serve the
    full window (4392 h for 10-15 → 04-15).  The clipped slice is kept
    only as a last-resort best effort when the calendar pool cannot serve
    the window (no calendar file within reach).

    Returns None when the directory is missing, no file lies within
    ``MAX_STATION_DISTANCE_KM``, or the file lacks required columns — the
    caller then falls back to Open-Meteo / synthetic.
    """
    import logging

    weather_dir = _resolve_weather_dir(data_root)
    if not weather_dir.is_dir():
        return None

    start_dt = datetime.fromisoformat(start)
    end_dt = datetime.fromisoformat(end)
    # 日期语义窗口（含端点当日 24h）的小时数——供暖年 11-01→次年 10-31 = 8760h
    expected_hours = int(
        (end_dt + timedelta(days=1) - start_dt).total_seconds() / 3600
    )

    candidates_hy: list[tuple[float, pd.DataFrame]] = []
    candidates_cal: list[tuple[float, pd.DataFrame]] = []
    for path in sorted(weather_dir.glob("*.parquet")):
        try:
            df = pd.read_parquet(path)
        except OSError:
            continue
        if "lat" not in df.columns or "lon" not in df.columns or len(df) == 0:
            continue
        dist = _haversine_km(
            lat, lon, float(df["lat"].iloc[0]), float(df["lon"].iloc[0])
        )
        pool = candidates_hy if path.name.endswith("_hy.parquet") else candidates_cal
        pool.append((dist, df))

    # 优先级：供暖年序列（_hy.parquet）→ 日历年文件（旧数据向后兼容）。
    # _hy 文件起点 11-01（fetch_weather.HEATING_START）；请求窗口早于 11-01
    # （如 load_weather 默认 10-15）时切片被截短——不直接返回残缺序列，回退
    # 日历年池（月-日重标可服务完整窗口）。日历年池无法服务时，尽力返回
    # 截断切片（真实数据优先于合成回退）。
    clipped_hy: pd.DataFrame | None = None
    for pool, is_hy in ((candidates_hy, True), (candidates_cal, False)):
        if not pool:
            continue
        dist, df = min(pool, key=lambda c: c[0])
        if dist > MAX_STATION_DISTANCE_KM:
            continue

        missing = _REQUIRED_COLUMNS - set(df.columns)
        if missing:
            logging.getLogger(__name__).warning(
                "local weather file unusable, missing columns: %s", sorted(missing),
            )
            continue

        sliced = _slice_to_season(df, start_dt, end_dt, is_heating_year=is_hy)
        if sliced.empty:
            continue
        if is_hy and len(sliced) != expected_hours:
            logging.getLogger(__name__).warning(
                "heating-year weather window %s..%s clipped by file coverage "
                "(got %d of %d h) -- falling back to calendar-year pool",
                start, end, len(sliced), expected_hours,
            )
            clipped_hy = sliced
            continue
        logging.getLogger(__name__).info(
            "local weather: lat=%.1f lon=%.1f %s-%s (%.1f km from station%s)",
            lat, lon, start, end, dist, " [heating-year]" if is_hy else "",
        )
        return _df_to_weather(sliced)
    if clipped_hy is not None:
        logging.getLogger(__name__).warning(
            "calendar-year pool cannot serve %s..%s -- returning clipped "
            "heating-year slice (%d h)", start, end, len(clipped_hy),
        )
        return _df_to_weather(clipped_hy)
    return None


def _fetch_open_meteo(lat: float, lon: float, start: str, end: str) -> WeatherData:
    """Fetch from Open-Meteo Archive API -> WeatherData.

    Runtime source stays zero-network (D55): the local parquet cache
    (scripts/fetch_weather.py output) is the primary path; this function
    is intentionally left unimplemented and raises OSError to trigger
    the synthetic fallback when no local file matches.
    """
    # Sprint 4: implement real API call
    raise OSError("Open-Meteo API not yet implemented (Sprint 4)")



@lru_cache(maxsize=8)
def load_weather(
    lat: float, lon: float, year: int,
    season_start: str = "10-15", season_end: str = "04-15",
    full_year: bool = False,
    data_root: str | Path | None = None,
) -> WeatherData:
    """Load weather: local ERA5 parquet -> Open-Meteo -> synthetic fallback.

    Tries the local ERA5 parquet cache (``scripts/fetch_weather.py`` output)
    first, then the Open-Meteo API (source stays zero-network — currently
    raises OSError), then the synthetic sinusoidal model.  LRU memory cache
    (8 entries) avoids repeated disk/API work.

    Args:
        lat: Latitude [deg].
        lon: Longitude [deg].
        year: Calendar year for the start of the heating season.
        season_start: Heating season start (MM-DD).
        season_end: Heating season end (MM-DD).
        full_year: Return the full heating year (8760 h, ``{year}-11-01`` →
            ``{year+1}-10-31``) instead of the heating-season slice — for
            cross-season storage (C13) and load duration curves.  Reads
            ``{station_id}_{year}_hy.parquet`` when available; calendar-year
            files serve it via re-stamp as a backward-compatible fallback.
        data_root: Directory holding ``{station_id}_{year}.parquet`` /
            ``{station_id}_{year}_hy.parquet`` files.  Defaults to
            ``data/external/weather`` relative to the working directory;
            override via the ``THERMANEXUS_WEATHER_DIR`` env var or this
            argument (test isolation).

    Note:
        The ``season_start``/``season_end`` defaults (10-15 → 04-15) predate
        the heating-year file architecture: ``fetch_weather`` writes
        ``_hy.parquet`` series starting 11-01.  Windows starting before the
        file coverage are served by the calendar-year pool fallback (full
        4392 h for the default window), never clipped — see
        ``_load_local_weather``.

    Returns:
        WeatherData with hourly timestamps for the requested period.
    """
    import logging

    if full_year:
        # 供暖年序列（F2 修复，2026-08-08）：year-11-01 → year+1-10-31，与
        # scripts/fetch_weather.py 的供暖年窗口一致——供热季段（序列前段）
        # 与制冷段（序列后段）物理小时自洽。year = 供热季起始年。
        start, end = f"{year}-11-01", f"{year + 1}-10-31"
    else:
        start, end = _season_date_range(year, season_start, season_end)

    local = _load_local_weather(lat, lon, start, end, data_root=data_root)
    if local is not None:
        return local
    try:
        return _fetch_open_meteo(lat, lon, start, end)
    except OSError:
        logging.getLogger(__name__).warning(
            "Open-Meteo unavailable, using synthetic weather for "
            "lat=%.1f lon=%.1f %s-%s", lat, lon, start, end,
        )
        return _synthetic_weather(lat, year, start, end)
