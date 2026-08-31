"""基于 GIS 叠加的储热选址可行性分析。

检查 PTES（坑式）、BTES（钻孔式）和 ATES（含水层式）储热技术
在地形、地质和含水层属性方面的空间可行性。

参考文献
----------
- 推导 24：储热选址准则
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal


@dataclass
class StorageFeasibilityReport:
    """GIS feasibility check result for a single storage site.

    Attributes
    ----------
    zone_id : str
        Zone identifier.
    storage_type : Literal["ptes", "btes", "ates"]
        Storage technology type checked.
    feasible : bool
        True if the site is spatially feasible for this storage type.
    reason : str
        Explanation when infeasible; empty string when feasible.
    """

    zone_id: str
    storage_type: Literal["ptes", "btes", "ates"]
    feasible: bool
    reason: str = ""


def check_storage_feasibility(
    zone_id: str,
    storage_type: Literal["ptes", "btes", "ates"],
    gis_layers: dict[str, Any],
) -> StorageFeasibilityReport:
    """Check spatial feasibility for a thermal storage technology.

    Parameters
    ----------
    zone_id : str
        Zone identifier.
    storage_type : Literal["ptes", "btes", "ates"]
        Storage technology to check.  PTES = pit storage, BTES = borehole,
        ATES = aquifer.
    gis_layers : dict[str, Any]
        GIS data layers for the zone.  Expected keys depend on storage type:

        - PTES: ``slope_deg`` (float), ``flood_zone`` (bool)
        - BTES: ``geology`` (str)
        - ATES: ``aquifer_transmissivity`` (float, m²/day),
          ``aquifer_thickness_m`` (float)

    Returns
    -------
    StorageFeasibilityReport
    """
    if storage_type == "ptes":
        slope = float(gis_layers.get("slope_deg", 0.0))
        flood = bool(gis_layers.get("flood_zone", False))
        if slope > 15.0:
            return StorageFeasibilityReport(
                zone_id=zone_id,
                storage_type="ptes",
                feasible=False,
                reason=f"Slope {slope:.1f}° exceeds 15° threshold for pit storage",
            )
        if flood:
            return StorageFeasibilityReport(
                zone_id=zone_id,
                storage_type="ptes",
                feasible=False,
                reason="Site is in a flood zone — unsuitable for pit storage",
            )
        return StorageFeasibilityReport(
            zone_id=zone_id, storage_type="ptes", feasible=True
        )

    elif storage_type == "btes":
        geology = str(gis_layers.get("geology", "")).lower()
        unsuitable = {"granite", "basalt", "karst"}
        if geology in unsuitable:
            return StorageFeasibilityReport(
                zone_id=zone_id,
                storage_type="btes",
                feasible=False,
                reason=f"Geology '{geology}' unsuitable for borehole drilling",
            )
        return StorageFeasibilityReport(
            zone_id=zone_id, storage_type="btes", feasible=True
        )

    elif storage_type == "ates":
        transmissivity = float(gis_layers.get("aquifer_transmissivity", 0.0))
        thickness = float(gis_layers.get("aquifer_thickness_m", 0.0))
        if transmissivity <= 0.0 or thickness <= 0.0:
            return StorageFeasibilityReport(
                zone_id=zone_id,
                storage_type="ates",
                feasible=False,
                reason="No suitable aquifer present (zero transmissivity or thickness)",
            )
        return StorageFeasibilityReport(
            zone_id=zone_id, storage_type="ates", feasible=True
        )

    else:
        raise ValueError(f"Unknown storage type: {storage_type}")
