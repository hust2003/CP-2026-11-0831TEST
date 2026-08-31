"""数据管线持久化——缓存 weather/demand/clusters 到 data/derived/{scenario_id}/cache/。

避免重复计算。每个 scenario_id 一个子目录，文件独立校验，
上游输入变化自动失效（基于 hash）。

Usage::

    from thermanexus.data.persistence import (
        save_weather, load_weather_cache,
        save_demand, load_demand_cache,
        save_clusters, load_clusters_cache,
        pipeline_hash, clear_scenario_cache, clear_all_cache,
        list_cached_scenarios,
    )
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from contracts import ModelInput
from contracts.fingerprint import stable_hash
from thermanexus.data.weather import WeatherData

# Default cache root — matches data/derived/ convention
DEFAULT_CACHE_DIR = Path("data/derived")


# =============================================================================
# Helpers
# =============================================================================


def _cache_dir(scenario_id: str, base_dir: Path | str = DEFAULT_CACHE_DIR) -> Path:
    """Ensure and return the per-scenario cache directory.

    Cache lives under ``data/derived/{scenario_id}/cache/`` to co-locate
    all per-scenario artifacts while keeping the cache separate from
    the scenario.json seed and thermasim bridge files.
    """
    d = Path(base_dir) / scenario_id / "cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


# =============================================================================
# Weather persistence
# =============================================================================


def _weather_to_dataframe(w: WeatherData) -> pd.DataFrame:
    """Convert WeatherData to DataFrame for parquet serialization."""
    df = pd.DataFrame({
        "timestamp": w.timestamps,
        "T_out": w.T_out,
        "GHI": w.GHI,
        "DNI": w.DNI if w.DNI is not None else np.full(len(w.T_out), np.nan),
        "DHI": w.DHI if w.DHI is not None else np.full(len(w.T_out), np.nan),
        "relative_humidity": w.relative_humidity,
        "wind_speed": w.wind_speed,
        "ground_temp": w.ground_temp,
    })
    return df


def _dataframe_to_weather(df: pd.DataFrame) -> WeatherData:
    """Restore WeatherData from DataFrame."""
    dni = df["DNI"].to_numpy()
    dhi = df["DHI"].to_numpy()
    return WeatherData(
        timestamps=df["timestamp"].dt.to_pydatetime().tolist(),
        T_out=df["T_out"].to_numpy(),
        GHI=df["GHI"].to_numpy(),
        DNI=None if np.all(np.isnan(dni)) else dni,
        DHI=None if np.all(np.isnan(dhi)) else dhi,
        relative_humidity=df["relative_humidity"].to_numpy(),
        wind_speed=df["wind_speed"].to_numpy(),
        ground_temp=df["ground_temp"].to_numpy(),
    )


def save_weather(
    weather: WeatherData,
    scenario_id: str,
    lat: float,
    lon: float,
    year: int,
    season_start: str,
    season_end: str,
    base_dir: Path | str = DEFAULT_CACHE_DIR,
) -> Path:
    """Save WeatherData to parquet, keyed by input parameters.

    Parameters
    ----------
    weather : WeatherData
        The computed weather data to cache.
    scenario_id : str
        Scenario identifier (used as directory name).
    lat, lon, year, season_start, season_end :
        Inputs that determine the weather.  Changing any invalidates cache.
    base_dir : Path or str
        Root cache directory.

    Returns
    -------
    Path
        Path to the written parquet file.
    """
    cache_dir = _cache_dir(scenario_id, base_dir)
    inp_hash = stable_hash(lat, lon, year, season_start, season_end)
    path = cache_dir / f"weather_{inp_hash}.parquet"
    _weather_to_dataframe(weather).to_parquet(path, index=False)
    return path


def load_weather_cache(
    scenario_id: str,
    lat: float,
    lon: float,
    year: int,
    season_start: str,
    season_end: str,
    base_dir: Path | str = DEFAULT_CACHE_DIR,
) -> WeatherData | None:
    """Load cached WeatherData if inputs match.

    Returns
    -------
    WeatherData or None
        None if cache miss.
    """
    cache_dir = _cache_dir(scenario_id, base_dir)
    inp_hash = stable_hash(lat, lon, year, season_start, season_end)
    path = cache_dir / f"weather_{inp_hash}.parquet"
    if path.exists():
        return _dataframe_to_weather(pd.read_parquet(path))
    return None


# =============================================================================
# Demand persistence
# =============================================================================


def save_demand(
    demand_dict: dict[tuple[int, str], float],
    zone_ids: list[str],
    scenario_id: str,
    n_clusters: int | None = None,
    base_dir: Path | str = DEFAULT_CACHE_DIR,
) -> Path:
    """Save demand dict as [T, Z] numpy array + zone_ids metadata.

    Parameters
    ----------
    demand_dict : dict[tuple[int, str], float]
        Per-timestep per-zone demand in kW.
    zone_ids : list[str]
        Ordered zone identifiers.
    scenario_id : str
        Scenario identifier.
    n_clusters : int or None
        If not None, this is a clustered (typical day) slice;
        used in filename to distinguish full vs typical day demand.
    base_dir : Path or str
        Root cache directory.

    Returns
    -------
    Path
        Path to the written .npz file.
    """
    cache_dir = _cache_dir(scenario_id, base_dir)
    T = max(k[0] for k in demand_dict) + 1 if demand_dict else 0
    arr = np.zeros((T, len(zone_ids)))
    for (t, zid), val in demand_dict.items():
        if zid in zone_ids:
            j = zone_ids.index(zid)
            arr[t, j] = val
    suffix = f"_k{n_clusters}" if n_clusters is not None else ""
    path = cache_dir / f"demand{suffix}.npz"
    np.savez_compressed(path, demand=arr, zone_ids=np.array(zone_ids))
    return path


def load_demand_cache(
    scenario_id: str,
    zone_ids: list[str],
    n_clusters: int | None = None,
    base_dir: Path | str = DEFAULT_CACHE_DIR,
) -> dict[tuple[int, str], float] | None:
    """Load cached demand dict.

    Returns
    -------
    dict or None
        None if cache miss or zone_ids mismatch.
    """
    cache_dir = _cache_dir(scenario_id, base_dir)
    suffix = f"_k{n_clusters}" if n_clusters is not None else ""
    path = cache_dir / f"demand{suffix}.npz"
    if not path.exists():
        return None
    data = np.load(path)
    cached_zones = data["zone_ids"].tolist()
    if cached_zones != zone_ids:
        return None  # zone_ids changed → invalidate
    arr = data["demand"]
    result: dict[tuple[int, str], float] = {}
    for t in range(arr.shape[0]):
        for j, zid in enumerate(zone_ids):
            result[(t, zid)] = float(arr[t, j])
    return result


# =============================================================================
# Clusters persistence
# =============================================================================


def save_clusters(
    medoid_indices: list[int],
    weights: list[float],
    scenario_id: str,
    n_clusters: int,
    base_dir: Path | str = DEFAULT_CACHE_DIR,
) -> Path:
    """Save clustering result to JSON.

    Parameters
    ----------
    medoid_indices : list[int]
        Representative day indices.
    weights : list[float]
        Normalised cluster weights (sum ≈ 1).
    scenario_id : str
        Scenario identifier.
    n_clusters : int
        Number of clusters (K).  Used in filename.
    base_dir : Path or str
        Root cache directory.

    Returns
    -------
    Path
        Path to the written JSON file.
    """
    cache_dir = _cache_dir(scenario_id, base_dir)
    path = cache_dir / f"clusters_k{n_clusters}.json"
    data = {"medoid_indices": medoid_indices, "weights": weights, "n_clusters": n_clusters}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_clusters_cache(
    scenario_id: str,
    n_clusters: int,
    base_dir: Path | str = DEFAULT_CACHE_DIR,
) -> tuple[list[int], list[float]] | None:
    """Load cached clustering result.

    Returns
    -------
    tuple or None
        (medoid_indices, weights) or None if cache miss.
    """
    cache_dir = _cache_dir(scenario_id, base_dir)
    path = cache_dir / f"clusters_k{n_clusters}.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("n_clusters") != n_clusters:
        return None
    return data["medoid_indices"], data["weights"]


# =============================================================================
# ModelInput persistence (debug / replay)
# =============================================================================


def save_model_input(
    mi: ModelInput,
    scenario_id: str,
    suffix: str = "",
    base_dir: Path | str = DEFAULT_CACHE_DIR,
) -> Path:
    """Save assembled ModelInput to .npz for debugging or replay.

    Parameters
    ----------
    mi : ModelInput
        The assembled model input.
    scenario_id : str
        Scenario identifier.
    suffix : str
        Optional suffix (e.g. "_investment", "_operation").
    base_dir : Path or str
        Root cache directory.

    Returns
    -------
    Path
        Path to the written .npz file.
    """
    cache_dir = _cache_dir(scenario_id, base_dir)
    filename = f"model_input{suffix}.npz"
    path = cache_dir / filename
    kwargs: dict[str, Any] = {
        "demand": mi.demand,
        "T_ambient": mi.T_ambient,
        "solar_irradiance": mi.solar_irradiance,
        "electricity_price": mi.electricity_price,
        "zone_ids": np.array(mi.zone_ids),
        "source_ids": np.array(mi.source_ids),
        "storage_ids": np.array(mi.storage_ids),
        "timesteps": np.array(mi.timesteps),
    }
    if mi.cluster_weights is not None:
        kwargs["cluster_weights"] = np.array(mi.cluster_weights)
    if mi.building_C_MW_per_K_per_h is not None:
        kwargs["building_C"] = mi.building_C_MW_per_K_per_h
        kwargs["building_UA"] = mi.building_UA_MW_per_K
        kwargs["building_T_set"] = mi.building_T_setpoint_C
    # 三级层次映射（Phase 4）——station/super-zone ID + 双向映射。
    # 空列表/字典同样持久化（空数组），供下游缓存命中判定。
    kwargs["station_ids"] = np.array(mi.station_ids)
    kwargs["super_zone_ids"] = np.array(mi.super_zone_ids)
    kwargs["station_to_zone"] = np.array(
        list(mi.station_to_zone.items()), dtype=object
    )
    kwargs["zone_to_super_zone"] = np.array(
        list(mi.zone_to_super_zone.items()), dtype=object
    )
    np.savez_compressed(path, **kwargs)
    return path


# =============================================================================
# Pipeline hash — unified fingerprint for all inputs
# =============================================================================


def pipeline_hash(
    scenario_id: str,
    lat: float,
    lon: float,
    year: int,
    season_start: str,
    season_end: str,
    zone_ids: list[str],
    n_clusters: int | None = None,
    electricity_price_profile: list[float] | None = None,
) -> str:
    """Compute a unified hash fingerprint for all pipeline inputs.

    This hash identifies the exact input state.  Changing any parameter
    produces a different hash, which invalidates all cached outputs.
    Use this to check whether cached data is still valid.

    Parameters
    ----------
    scenario_id : str
        Scenario identifier.
    lat, lon, year, season_start, season_end :
        Weather input parameters.
    zone_ids : list[str]
        Ordered zone identifiers.
    n_clusters : int or None
        Number of clusters for typical day selection.
    electricity_price_profile : list[float] or None
        TOU electricity price profile.

    Returns
    -------
    str
        12-character hex hash.
    """
    return stable_hash(
        lat, lon, year, season_start, season_end,
        tuple(zone_ids),
        n_clusters,
        tuple(electricity_price_profile) if electricity_price_profile else None,
    )


# =============================================================================
# Cache management
# =============================================================================


def clear_scenario_cache(
    scenario_id: str,
    base_dir: Path | str = DEFAULT_CACHE_DIR,
) -> bool:
    """Delete all cached data for a single scenario.

    Clears both the ``cache/`` subdirectory and any legacy files
    directly under ``{base_dir}/{scenario_id}/``.

    Parameters
    ----------
    scenario_id : str
        Scenario identifier.
    base_dir : Path or str
        Root cache directory.

    Returns
    -------
    bool
        True if a cache was found and deleted, False if none existed.
    """
    scenario_dir = Path(base_dir) / scenario_id
    cache_dir = scenario_dir / "cache"

    found = False
    if cache_dir.exists():
        shutil.rmtree(cache_dir)
        found = True
    # Legacy: remove files directly under the scenario dir (pre-reorg)
    if scenario_dir.exists():
        for f in scenario_dir.iterdir():
            if f.is_file():
                f.unlink()
                found = True
        # Remove empty scenario dir if nothing else remains
        try:
            if not any(scenario_dir.iterdir()):
                scenario_dir.rmdir()
        except OSError:
            pass
    return found


def clear_all_cache(
    base_dir: Path | str = DEFAULT_CACHE_DIR,
) -> int:
    """Delete all cached data for all scenarios.

    Parameters
    ----------
    base_dir : Path or str
        Root cache directory.

    Returns
    -------
    int
        Number of scenario directories deleted.
    """
    base = Path(base_dir)
    if not base.exists():
        return 0
    count = 0
    for child in base.iterdir():
        if child.is_dir() and child.name != "zone_sweep":
            # Only remove cache/ subdir, preserve scenario.json etc.
            cache_dir = child / "cache"
            if cache_dir.exists():
                shutil.rmtree(cache_dir)
                count += 1
    return count


def list_cached_scenarios(
    base_dir: Path | str = DEFAULT_CACHE_DIR,
) -> list[str]:
    """List scenario IDs that have cached data.

    Parameters
    ----------
    base_dir : Path or str
        Root cache directory.

    Returns
    -------
    list[str]
        Sorted list of scenario IDs with cached data.
    """
    base = Path(base_dir)
    if not base.exists():
        return []
    result = []
    for d in base.iterdir():
        if d.is_dir() and d.name != "zone_sweep":
            cache_dir = d / "cache"
            if cache_dir.exists() and any(cache_dir.iterdir()):
                result.append(d.name)
    return sorted(result)
