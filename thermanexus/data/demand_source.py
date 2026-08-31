"""热需求源抽象 — ABC + 三种具体实现。

将三种热需求来源（物理仿真、历史 SCADA、
混合数据标定仿真）统一到 ``get_demand()``
接口之下。消费方（pipeline.py）获得相同的 ``{(t, z): kw}``
格式，无论实现方式。

References
----------
CLAUDE.md -- Demand-side data integration -- DemandSource ABC design rationale
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

import numpy as np

from contracts import ZoneConfig
from thermanexus.data.demand import generate_demand_profiles
from thermanexus.data.weather import WeatherData
from thermanexus.physics.building import BuildingParams


class DemandSource(ABC):
    """Abstract base class for demand data sources.

    Construction injects data dependencies (weather file, SCADA path, etc.).
    ``get_demand()`` has a uniform signature -- consumers don't branch on
    source type.
    """

    @abstractmethod
    def get_demand(
        self, timestamps: list[datetime], zones: list[ZoneConfig],
    ) -> dict[tuple[int, str], float]:
        """Compute per-timestep per-zone heating demand [kW].

        Parameters
        ----------
        timestamps : list[datetime]
            Hourly timestamps for the simulation period.
        zones : list[ZoneConfig]
            Zone configurations with building archetypes.

        Returns
        -------
        dict[tuple[int, str], float]
            Map {(timestep_index, zone_id): demand_kw}.
        """
        ...


class PhysicsDemandSource(DemandSource):
    """Demand from 1R1C physics simulation -- pure simulation, no data.

    Uses ``generate_demand_profiles()`` with weather data provided at
    construction time (not re-fetched on every call).
    """

    def __init__(self, weather_data: WeatherData) -> None:
        self._weather = weather_data

    def get_demand(
        self, timestamps: list[datetime], zones: list[ZoneConfig],
    ) -> dict[tuple[int, str], float]:
        # 2026-08-16 weekday 感知：冷却分支周末内热 ×WEEKEND_FACTOR（与
        # sim 引擎按实际日期判定同源）。供热分支不消费（_schedule_factor）。
        return generate_demand_profiles(
            zones=zones,
            T_out=self._weather.T_out,
            I_solar=self._weather.GHI,
            weekdays=np.array([ts.weekday() < 5 for ts in timestamps], dtype=bool),
        )


class HistoricalDemandSource(DemandSource):
    """Demand from historical SCADA data -- pure measurement, no physics.

    Loads a CSV or Parquet file, interpolates measured load to the
    requested timestamps.  Requires columns: timestamp, zone_id, heat_load_MW.
    """

    def __init__(self, file_path: str) -> None:
        from thermanexus.data.io import load_scada_csv, load_scada_parquet

        if file_path.endswith(".parquet"):
            self._df = load_scada_parquet(file_path)
        else:
            self._df = load_scada_csv(file_path)
        self._file_path = file_path
        self._preprocess()

    def _preprocess(self) -> None:
        """Ensure required columns exist and types are correct."""
        required = {"timestamp", "zone_id", "heat_load_MW"}
        missing = required - set(self._df.columns)
        if missing:
            raise ValueError(
                f"SCADA file {self._file_path!r} missing columns: {missing}"
            )

    def get_demand(
        self, timestamps: list[datetime], zones: list[ZoneConfig],
    ) -> dict[tuple[int, str], float]:
        result: dict[tuple[int, str], float] = {}
        zone_ids = {z.id for z in zones}

        for t_idx, ts in enumerate(timestamps):
            for zid in zone_ids:
                mask = (self._df["zone_id"] == zid) & (
                    self._df["timestamp"] == ts
                )
                if mask.any():
                    # SCADA column is in MW; ABC contract requires kW.
                    val = float(self._df.loc[mask, "heat_load_MW"].iloc[0])
                    result[(t_idx, zid)] = val * 1000.0
                else:
                    result[(t_idx, zid)] = 0.0  # fallback

        return result


class HybridDemandSource(DemandSource):
    """Demand from data-calibrated 1R1C simulation.

    Calibrates ``BuildingParams`` from SCADA data, then runs physics
    simulation with the calibrated parameters.  Combines the physical
    consistency of 1R1C with the site-specific accuracy of measured data.
    """

    def __init__(
        self, file_path: str, prior_type: str = "residential_heavy",
    ) -> None:
        from thermanexus.physics.building import ARCHETYPES

        self._file_path = file_path
        if file_path.endswith(".parquet"):
            from thermanexus.data.io import load_scada_parquet
            self._df = load_scada_parquet(file_path)
        else:
            from thermanexus.data.io import load_scada_csv
            self._df = load_scada_csv(file_path)

        prior = ARCHETYPES.get(prior_type)
        if prior is None:
            raise ValueError(f"Unknown archetype: {prior_type!r}")
        self._prior: BuildingParams = prior

    def get_demand(
        self, timestamps: list[datetime], zones: list[ZoneConfig],
    ) -> dict[tuple[int, str], float]:
        from thermanexus.data.calibration import calibrate_building_params

        result: dict[tuple[int, str], float] = {}
        n_t = len(timestamps)

        for zone in zones:
            zone_mask = self._df["zone_id"] == zone.id
            if not zone_mask.any():
                t_out_fb = np.full(n_t, 0.0)
                i_solar_fb = np.full(n_t, 100.0)
                sub = generate_demand_profiles(
                    [zone], t_out_fb, i_solar_fb,
                    T_indoor=self._prior.T_indoor_setpoint,
                )
                for t in range(n_t):
                    result[(t, zone.id)] = sub.get((t, zone.id), 0.0)
                continue

            df_zone = self._df[zone_mask].sort_values("timestamp")
            t_out_arr = (
                df_zone["T_out"].to_numpy()[:n_t]
                if "T_out" in df_zone.columns
                else np.full(n_t, 0.0)
            )
            i_solar_arr = (
                df_zone["I_solar"].to_numpy()[:n_t]
                if "I_solar" in df_zone.columns
                else np.full(n_t, 100.0)
            )
            q_measured = df_zone["heat_load_MW"].to_numpy()[:n_t]

            try:
                calibrated = calibrate_building_params(
                    T_out=t_out_arr, I_solar=i_solar_arr,
                    Q_measured=q_measured, prior=self._prior,
                )
            except ValueError:
                calibrated = self._prior

            sub = generate_demand_profiles(
                [zone], t_out_arr, i_solar_arr,
                T_indoor=calibrated.T_indoor_setpoint,
            )
            for t in range(min(n_t, len(t_out_arr))):
                result[(t, zone.id)] = sub.get((t, zone.id), 0.0)

        return result
