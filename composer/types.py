"""Thin re-export of contracts/physical.py types.

These types form the output schema of the composer pipeline.  Downstream
modules should import from here rather than reaching into contracts/ directly,
so the composer package is the single source of truth for physical-world data.
"""

from contracts.physical import (
    BuildingRecord,
    Demographics,
    EnergyPriceProfile,
    LandUseRecord,
    MonthlyNormals,
    OutdoorDesignParams,
    RoadSegmentRecord,
    TypicalYearHourly,
    WeatherProfile,
)

__all__ = [
    "BuildingRecord",
    "Demographics",
    "EnergyPriceProfile",
    "LandUseRecord",
    "MonthlyNormals",
    "OutdoorDesignParams",
    "RoadSegmentRecord",
    "TypicalYearHourly",
    "WeatherProfile",
]
