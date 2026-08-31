"""Procedural city generator — synthetic virtual cities without real GIS data.

Implements the 6-stage procedural generation pipeline:

1. Terrain      — fBm + ridged multifractal + D8 flow + hydraulic/thermal erosion
2. Buildability — slope/water/elevation suitability overlay
3. Roads        — Parish-Müller L-system road network + parcel extraction
4. Land use    — SLEUTH-style cellular automaton zoning
5. Buildings    — CGA Shape building placement + terrain adaptation
6. Growth       — SLEUTH urban growth (optional, time-stepped)

All stages are pure Python + NumPy + SciPy; outputs are GeoDataFrames
compatible with ``compose_city(virtual=data)``.

Dependencies: geopandas, shapely, scipy, numpy, scikit-image, opensimplex, affine.
"""

__all__ = [
    # Config + data
    "ProceduralCityConfig",
    "ProceduralCityData",
    "load_procedural_config",
    # Top-level orchestrator
    "generate_procedural_city",
]

__version__ = "0.1.0"

from composer.procedural_city.config import (
    ProceduralCityConfig,
    ProceduralCityData,
    load_procedural_config,
)
from composer.procedural_city.orchestrator import generate_procedural_city
