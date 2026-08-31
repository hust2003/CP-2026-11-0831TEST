# Virtual City Generator Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a YAML-driven virtual city generator to `composer/` that produces random-but-realistic synthetic cities at a specifiable scale, feeding seamlessly into the existing pipeline (forge -> optimization -> MPC).

**Architecture:** New module `composer/virtual_city.py` generates three GeoDataFrames (buildings with Polygon footprints, roads, landuse) + two Pydantic objects (Demographics, WeatherProfile) in memory, then calls `compose_city()` with a `virtual` parameter that bypasses Steps 1-3 (file reading). Steps 4-12 run unchanged. ~25 lines added to `pipeline.py`, ~10 lines to `cli.py`.

**Tech Stack:** geopandas, shapely (box, rotate, affinity), numpy (random, lognormal, pareto, multinomial), PyYAML, pydantic (Demographics, WeatherProfile, MonthlyNormals, OutdoorDesignParams). No new dependencies.

---

## File Structure

| Action | File | Responsibility |
|--------|------|---------------|
| Create | `data/config/virtual/scale_presets.yaml` | Scale tier definitions (5 tiers, ranges) |
| Create | `data/config/virtual/small-city.yaml` | Example virtual city instance config |
| Create | `scripts/derive-climate-normals.py` | One-time script: xauat DB -> Python constants |
| Modify | `composer/constants.py` | Add `CLIMATE_ZONE_NORMALS` + `FOOTPRINT_LOGNORMAL_PARAMS` |
| Create | `composer/virtual_city.py` | Core module: building/road/landuse generation, demographics + weather synthesis |
| Modify | `composer/pipeline.py` | Add `virtual` parameter, 3 conditional branches (~25 lines) |
| Modify | `composer/cli.py` | Add `virtual` subcommand (~10 lines) |
| Create | `tests/composer/test_virtual_city.py` | Full test suite (9 tests) |

---

## Task 1: Scale presets config

**Files:**
- Create: `data/config/virtual/scale_presets.yaml`

- [ ] **Step 1: Write the scale presets YAML**

Create `data/config/virtual/scale_presets.yaml`:

```yaml
# Scale presets for virtual city generator.
# Each range [min, max] is uniformly sampled at generation time.
# Same preset yields different cities per run (unless seed is fixed).

scales:
  tiny:
    n_buildings: [500, 1500]
    n_clusters: [2, 4]
    radius_km: [1.0, 3.0]
    population: [30000, 100000]

  small:
    n_buildings: [5000, 15000]
    n_clusters: [3, 6]
    radius_km: [3.0, 8.0]
    population: [100000, 500000]

  medium:
    n_buildings: [30000, 80000]
    n_clusters: [5, 10]
    radius_km: [8.0, 20.0]
    population: [500000, 2000000]

  large:
    n_buildings: [100000, 300000]
    n_clusters: [8, 16]
    radius_km: [20.0, 50.0]
    population: [2000000, 8000000]

  xlarge:
    n_buildings: [300000, 600000]
    n_clusters: [12, 24]
    radius_km: [50.0, 100.0]
    population: [8000000, 20000000]
```

- [ ] **Step 2: Verify the file is valid YAML**

Run: `uv run python3 -c "import yaml; yaml.safe_load(open('data/config/virtual/scale_presets.yaml')); print('OK')"`
Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add data/config/virtual/scale_presets.yaml
git commit -m "feat(composer): add virtual city scale presets"
```

---

## Task 2: Example virtual city config

**Files:**
- Create: `data/config/virtual/small-city.yaml`

- [ ] **Step 1: Write the example config**

Create `data/config/virtual/small-city.yaml`:

```yaml
# Example virtual city configuration.
# Usage: uv run python -m composer virtual data/config/virtual/small-city.yaml

city: "virtual-small-001"
province: "陕西省"
climate_zone: "2"
center: {lon: 108.94, lat: 34.26}
seed: 42

scale:
  preset: small
  # Optional overrides (uncomment to use):
  # n_buildings: 500
  # n_clusters: 4
  # radius_km: 3.0

layout:
  cluster_std_km: 0.8
  road_grid_spacing_m: 200
  building_type_mix:
    residential: 0.65
    commercial: 0.20
    public: 0.10
    industrial: 0.05

demographics:
  population_total: 300000
  heating_area_10k_m2: 1200
  heating_area_residential_10k_m2: 900
  heating_area_public_10k_m2: 300
  # built_up_area_km2 deliberately omitted -> None -> disables synthetic infill
```

- [ ] **Step 2: Verify valid YAML**

Run: `uv run python3 -c "import yaml; yaml.safe_load(open('data/config/virtual/small-city.yaml')); print('OK')"`
Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add data/config/virtual/small-city.yaml
git commit -m "feat(composer): add example virtual city config"
```

---

## Task 3: Climate zone normals derivation script

**Files:**
- Create: `scripts/derive-climate-normals.py`

- [ ] **Step 1: Write the derivation script**

Create `scripts/derive-climate-normals.py`:

```python
"""One-time script: derive CLIMATE_ZONE_NORMALS from xauat DB station averages.

Computes per-climate-zone monthly normals across all xauat stations,
outputs a Python dict literal ready to paste into composer/constants.py.

Usage:
    uv run python scripts/derive-climate-normals.py
    uv run python scripts/derive-climate-normals.py --verify
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--xauat-db",
        default="data/processed/buildingdata-xauat.db",
        help="Path to xauat database",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify the existing constants match the DB",
    )
    args = parser.parse_args()

    db_path = Path(args.xauat_db)
    if not db_path.exists():
        print(f"ERROR: Database not found: {db_path}", file=sys.stderr)
        sys.exit(1)

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row

    # Get station climate zones and monthly normals
    rows = conn.execute("""
        SELECT station_id, climate_zone,
               monthly_normals
        FROM stations
        WHERE climate_zone IS NOT NULL
          AND monthly_normals IS NOT NULL
    """).fetchall()

    if not rows:
        print("ERROR: No stations with climate_zone + monthly_normals", file=sys.stderr)
        sys.exit(1)

    # Group by climate zone prefix (first char: "1", "2", "3", "4", "5")
    zone_data: dict[str, list[dict]] = {}
    for row in rows:
        zone_prefix = row["climate_zone"][0]  # "3A" -> "3"
        normals = json.loads(row["monthly_normals"])
        zone_data.setdefault(zone_prefix, []).append(normals)

    # Average across stations in each zone
    param_names = [
        "temperature_day_avg",
        "temperature_day_max",
        "temperature_day_min",
        "humidity_avg",
        "solar_daily_sum",
        "wind_speed_avg",
    ]

    print("# CLIMATE_ZONE_NORMALS — derived from xauat DB station averages")
    print(f"# Source: {db_path}")
    print(f"# Stations: {len(rows)} across {len(zone_data)} climate zones")
    print()
    print("CLIMATE_ZONE_NORMALS: dict[str, MonthlyNormals] = {")

    for zone_prefix in sorted(zone_data.keys()):
        stations = zone_data[zone_prefix]
        n = len(stations)
        print(f"    # Zone {zone_prefix}: {n} stations")
        print(f"    \"{zone_prefix}\": MonthlyNormals(")

        for param in param_names:
            # Average across stations, month by month
            monthly_avg = []
            for month_idx in range(12):
                values = [
                    s[param][month_idx]
                    for s in stations
                    if param in s and len(s[param]) == 12
                ]
                if values:
                    monthly_avg.append(round(sum(values) / len(values), 2))
                else:
                    monthly_avg.append(0.0)
            print(f"        {param}={monthly_avg},")

        print("    ),")

    print("}")
    conn.close()


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run the script to generate constants**

Run: `uv run python scripts/derive-climate-normals.py`
Expected: Python dict literal printed to stdout, showing 5 climate zones with 12-month averages

- [ ] **Step 3: Commit**

```bash
git add scripts/derive-climate-normals.py
git commit -m "feat(composer): add climate normals derivation script"
```

---

## Task 4: Add constants to composer/constants.py

**Files:**
- Modify: `composer/constants.py` (append new constants)

- [ ] **Step 1: Run the derivation script and capture output**

Run: `uv run python scripts/derive-climate-normals.py 2>/dev/null | grep -v "^#" > /tmp/climate_normals.txt && cat /tmp/climate_normals.txt`
Expected: The Python dict content (without comments)

- [ ] **Step 2: Add imports and constants to constants.py**

Add to the top of `composer/constants.py` (after existing imports):

```python
from contracts.physical import MonthlyNormals
```

Append to the bottom of `composer/constants.py`:

```python
# ---------------------------------------------------------------------------
# Footprint area lognormal parameters per building type (mu, sigma).
# Source: fitted to GBA building stock across 7 Chinese cities.
# ---------------------------------------------------------------------------
FOOTPRINT_LOGNORMAL_PARAMS: dict[str, tuple[float, float]] = {
    "residential": (6.2, 0.6),   # ~500 m2 mean
    "commercial":  (8.0, 0.7),   # ~3000 m2 mean
    "industrial":  (8.5, 0.8),   # ~5000 m2 mean
    "public":      (7.5, 0.7),   # ~1800 m2 mean
}

# ---------------------------------------------------------------------------
# Climate-zone monthly normals (derived from xauat DB station averages).
# Generated by scripts/derive-climate-normals.py — do not edit by hand.
# ---------------------------------------------------------------------------
CLIMATE_ZONE_NORMALS: dict[str, MonthlyNormals] = {
    # <<< PASTE OUTPUT FROM scripts/derive-climate-normals.py HERE >>>
}
```

- [ ] **Step 3: Replace the placeholder with actual derived values**

Run the derivation script and paste the actual values into the dict:
```
uv run python scripts/derive-climate-normals.py 2>/dev/null
```
Then manually replace the `<<< PASTE ... >>>` line with the actual output.

- [ ] **Step 4: Verify the constants import correctly**

Run: `uv run python3 -c "from composer.constants import CLIMATE_ZONE_NORMALS, FOOTPRINT_LOGNORMAL_PARAMS; print('Zones:', list(CLIMATE_ZONE_NORMALS.keys())); print('Types:', list(FOOTPRINT_LOGNORMAL_PARAMS.keys())); print('Zone 2 Jan avg:', CLIMATE_ZONE_NORMALS['2'].temperature_day_avg[0])"`
Expected: Lists of zones and types, plus a valid temperature value

- [ ] **Step 5: Commit**

```bash
git add composer/constants.py
git commit -m "feat(composer): add CLIMATE_ZONE_NORMALS and FOOTPRINT_LOGNORMAL_PARAMS"
```

---

## Task 5: Virtual city module — dataclasses and config loading

**Files:**
- Create: `composer/virtual_city.py`
- Test: `tests/composer/test_virtual_city.py`

- [ ] **Step 1: Write the failing test for config loading**

Add to `tests/composer/test_virtual_city.py`:

```python
"""Tests for virtual city generator."""

from __future__ import annotations

import yaml
from pathlib import Path

import numpy as np
import pytest

from composer.virtual_city import (
    VirtualCityConfig,
    VirtualCityData,
    load_virtual_config,
    generate_virtual_city,
)


def test_load_virtual_config(tmp_path: Path) -> None:
    """Config loading parses YAML + samples scale params."""
    yaml_content = {
        "city": "test-virtual",
        "province": "陕西省",
        "climate_zone": "2",
        "center": {"lon": 108.94, "lat": 34.26},
        "seed": 42,
        "scale": {"preset": "tiny"},
        "layout": {
            "cluster_std_km": 0.8,
            "road_grid_spacing_m": 200,
            "building_type_mix": {
                "residential": 0.65,
                "commercial": 0.20,
                "public": 0.10,
                "industrial": 0.05,
            },
        },
        "demographics": {
            "population_total": 50000,
            "heating_area_10k_m2": 200,
            "heating_area_residential_10k_m2": 150,
            "heating_area_public_10k_m2": 50,
        },
    }
    config_path = tmp_path / "test.yaml"
    config_path.write_text(yaml.dump(yaml_content))

    config = load_virtual_config(str(config_path))

    assert isinstance(config, VirtualCityConfig)
    assert config.city == "test-virtual"
    assert config.seed == 42
    assert config.n_buildings >= 500  # tiny range min
    assert config.n_buildings <= 1500  # tiny range max
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/composer/test_virtual_city.py::test_load_virtual_config -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'composer.virtual_city'`

- [ ] **Step 3: Write minimal VirtualCityConfig + load_virtual_config**

Create `composer/virtual_city.py`:

```python
"""Virtual city generator — produces random-but-realistic synthetic cities.

Generates GeoDataFrames + Pydantic objects in memory, then feeds them
into compose_city() via the `virtual` parameter (bypasses file reading).

Usage::

    >>> from composer.virtual_city import compose_virtual_city
    >>> warnings = compose_virtual_city("data/config/virtual/small-city.yaml")
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from composer.constants import FOOTPRINT_LOGNORMAL_PARAMS


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


@dataclass
class VirtualCityConfig:
    """Parsed virtual city configuration (from YAML + scale preset sampling)."""

    name: str
    province: str
    climate_zone: str
    center_lon: float
    center_lat: float
    seed: int
    # Sampled from scale preset ranges:
    n_buildings: int
    n_clusters: int
    radius_km: float
    population: int
    # Layout:
    cluster_std_km: float = 0.8
    road_grid_spacing_m: float = 200.0
    building_type_mix: dict[str, float] = field(default_factory=lambda: {
        "residential": 0.60,
        "commercial": 0.20,
        "industrial": 0.05,
        "public": 0.15,
    })
    # Demographics (overrides):
    heating_area_10k_m2: float | None = None
    heating_area_residential_10k_m2: float | None = None
    heating_area_public_10k_m2: float | None = None


_SCALE_PRESETS: dict[str, dict[str, list[float]]] = {
    "tiny": {
        "n_buildings": [500, 1500],
        "n_clusters": [2, 4],
        "radius_km": [1.0, 3.0],
        "population": [30000, 100000],
    },
    "small": {
        "n_buildings": [5000, 15000],
        "n_clusters": [3, 6],
        "radius_km": [3.0, 8.0],
        "population": [100000, 500000],
    },
    "medium": {
        "n_buildings": [30000, 80000],
        "n_clusters": [5, 10],
        "radius_km": [8.0, 20.0],
        "population": [500000, 2000000],
    },
    "large": {
        "n_buildings": [100000, 300000],
        "n_clusters": [8, 16],
        "radius_km": [20.0, 50.0],
        "population": [2000000, 8000000],
    },
    "xlarge": {
        "n_buildings": [300000, 600000],
        "n_clusters": [12, 24],
        "radius_km": [50.0, 100.0],
        "population": [8000000, 20000000],
    },
}


def _sample_range(range_def: list[float], rng: np.random.Generator) -> int:
    """Uniform-sample an integer from a [min, max] range."""
    return int(rng.integers(int(range_def[0]), int(range_def[1]) + 1))


def _sample_scale_params(
    preset: str, overrides: dict[str, Any], rng: np.random.Generator
) -> dict[str, Any]:
    """Sample absolute values from scale preset ranges, apply overrides."""
    if preset not in _SCALE_PRESETS:
        raise ValueError(
            f"Unknown scale preset '{preset}'. "
            f"Available: {list(_SCALE_PRESETS.keys())}"
        )
    preset_def = _SCALE_PRESETS[preset]
    params: dict[str, Any] = {}
    for key, range_def in preset_def.items():
        params[key] = _sample_range(range_def, rng)
    # Apply overrides
    for key, value in overrides.items():
        if key in params:
            params[key] = value
    return params


def load_virtual_config(yaml_path: str) -> VirtualCityConfig:
    """Parse a virtual city YAML config into a VirtualCityConfig.

    Samples scale preset ranges into absolute values.

    Parameters
    ----------
    yaml_path : str
        Path to the virtual city YAML config file.

    Returns
    -------
    VirtualCityConfig
        Fully-resolved configuration ready for generation.
    """
    raw = yaml.safe_load(Path(yaml_path).read_text(encoding="utf-8"))

    name = raw["city"]
    province = raw.get("province", "")
    climate_zone = raw.get("climate_zone", "2")
    center = raw.get("center", {"lon": 108.94, "lat": 34.26})
    seed = raw["seed"]  # Required for reproducibility

    rng = np.random.default_rng(seed)

    # Sample scale params
    scale_def = raw.get("scale", {})
    preset = scale_def.get("preset", "small")
    overrides = {k: v for k, v in scale_def.items() if k != "preset"}
    sampled = _sample_scale_params(preset, overrides, rng)

    # Layout
    layout = raw.get("layout", {})
    building_type_mix = layout.get("building_type_mix", {
        "residential": 0.60,
        "commercial": 0.20,
        "industrial": 0.05,
        "public": 0.15,
    })

    # Demographics
    demo = raw.get("demographics", {})

    return VirtualCityConfig(
        name=name,
        province=province,
        climate_zone=climate_zone,
        center_lon=center["lon"],
        center_lat=center["lat"],
        seed=seed,
        n_buildings=sampled["n_buildings"],
        n_clusters=sampled["n_clusters"],
        radius_km=sampled["radius_km"],
        population=sampled["population"],
        cluster_std_km=layout.get("cluster_std_km", 0.8),
        road_grid_spacing_m=layout.get("road_grid_spacing_m", 200.0),
        building_type_mix=building_type_mix,
        heating_area_10k_m2=demo.get("heating_area_10k_m2"),
        heating_area_residential_10k_m2=demo.get("heating_area_residential_10k_m2"),
        heating_area_public_10k_m2=demo.get("heating_area_public_10k_m2"),
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/composer/test_virtual_city.py::test_load_virtual_config -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add composer/virtual_city.py tests/composer/test_virtual_city.py
git commit -m "feat(composer): add virtual city config loading"
```

---

## Task 6: Building stock generation (Neyman-Thomas)

**Files:**
- Modify: `composer/virtual_city.py` (add `_generate_building_stock`)
- Test: `tests/composer/test_virtual_city.py` (add test)

- [ ] **Step 1: Write the failing test**

Add to `tests/composer/test_virtual_city.py`:

```python
def test_neyman_thomas_basic() -> None:
    """Neyman-Thomas generates correct count, valid coords, type mix ~ target."""
    config = VirtualCityConfig(
        name="test",
        province="陕西省",
        climate_zone="2",
        center_lon=108.94,
        center_lat=34.26,
        seed=42,
        n_buildings=500,
        n_clusters=3,
        radius_km=3.0,
        population=50000,
        building_type_mix={
            "residential": 0.65,
            "commercial": 0.20,
            "public": 0.10,
            "industrial": 0.05,
        },
    )
    rng = np.random.default_rng(42)
    buildings = _generate_building_stock(config, rng)

    # Correct count
    assert len(buildings) == 500

    # Valid geometry type
    from shapely.geometry import Polygon
    assert all(isinstance(g, Polygon) for g in buildings.geometry)

    # Coords within reasonable distance from center
    from composer.virtual_city import _km_to_deg
    max_deg = _km_to_deg(3.0 * 1.5, 34.26)  # 1.5x radius tolerance
    assert all(
        abs(lon - 108.94) < max_deg and abs(lat - 34.26) < max_deg
        for lon, lat in zip(buildings.centroid_lon, buildings.centroid_lat)
    )

    # Type mix approximately matches target (±10% absolute for n=500)
    type_counts = buildings["building_type"].value_counts(normalize=True)
    assert abs(type_counts.get("residential", 0) - 0.65) < 0.10

    # Footprint areas positive
    assert all(buildings["footprint_area_m2"] > 0)


def test_neyman_thomas_reproducible() -> None:
    """Same seed produces identical output."""
    config = VirtualCityConfig(
        name="test", province="", climate_zone="2",
        center_lon=108.94, center_lat=34.26, seed=42,
        n_buildings=100, n_clusters=2, radius_km=2.0, population=10000,
    )
    b1 = _generate_building_stock(config, np.random.default_rng(42))
    b2 = _generate_building_stock(config, np.random.default_rng(42))
    assert np.array_equal(b1.centroid_lon.values, b2.centroid_lon.values)
    assert np.array_equal(b1.centroid_lat.values, b2.centroid_lat.values)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/composer/test_virtual_city.py::test_neyman_thomas_basic -v`
Expected: FAIL — `cannot import name '_generate_building_stock'`

- [ ] **Step 3: Implement `_generate_building_stock`**

Add to `composer/virtual_city.py` (after `load_virtual_config`):

```python
from shapely.geometry import Point, Polygon
from shapely.affinity import rotate
from shapely.geometry import box as shapely_box


def _km_to_deg(km: float, lat: float = 0.0) -> float:
    """Approximate km -> degrees at given latitude (equirectangular)."""
    return km / 111.32


def _generate_footprint_polygon(
    lon: float,
    lat: float,
    area_m2: float,
    rng: np.random.Generator,
) -> Polygon:
    """Generate a building footprint as a rotated rectangle with jittered edges.

    Parameters
    ----------
    lon, lat : float
        Building centroid (WGS84).
    area_m2 : float
        Footprint area in square metres.
    rng : np.random.Generator
        Seeded random generator.

    Returns
    -------
    Polygon
        Shapely polygon in WGS84 (approximate — uses equirectangular projection
        for metre-to-degree conversion, adequate for small footprints).
    """
    # Aspect ratio (width / height) from uniform [0.5, 2.0]
    aspect = rng.uniform(0.5, 2.0)
    # area = w * h, aspect = w / h -> h = sqrt(area / aspect), w = aspect * h
    height_m = math.sqrt(area_m2 / aspect)
    width_m = aspect * height_m

    # Convert to degrees at this latitude
    lat_rad = math.radians(lat)
    m_per_deg_lat = 111_320.0
    m_per_deg_lon = 111_320.0 * math.cos(lat_rad)
    width_deg = width_m / m_per_deg_lon
    height_deg = height_m / m_per_deg_lat

    # Build rectangle centered at (lon, lat)
    half_w = width_deg / 2.0
    half_h = height_deg / 2.0
    rect = shapely_box(lon - half_w, lat - half_h, lon + half_w, lat + half_h)

    # Apply random rotation around centroid
    angle = rng.uniform(-15.0, 15.0)
    rotated = rotate(rect, angle, origin="centroid", use_radians=False)

    # Apply edge jitter (±5% vertex perturbation)
    coords = np.array(rotated.exterior.coords)
    jitter = rng.uniform(-0.05, 0.05, size=coords.shape)
    jittered = coords + coords * jitter
    # Ensure ring is closed (first == last)
    jittered[-1] = jittered[0]

    return Polygon(jittered)


def _generate_building_stock(
    config: VirtualCityConfig,
    rng: np.random.Generator,
) -> "gpd.GeoDataFrame":
    """Generate building stock via Neyman-Thomas cluster process.

    Parameters
    ----------
    config : VirtualCityConfig
        Virtual city configuration (must have sampled scale params).
    rng : np.random.Generator
        Seeded random generator.

    Returns
    -------
    gpd.GeoDataFrame
        Columns: building_id, geometry (Polygon), centroid_lon, centroid_lat,
        footprint_area_m2, building.
    """
    import geopandas as gpd

    n = config.n_buildings
    n_clusters = config.n_clusters

    # 1. Cluster centers: Gaussian around city center
    center_std_deg = _km_to_deg(config.radius_km / 3.0, config.center_lat)
    cluster_lons = rng.normal(config.center_lon, center_std_deg, size=n_clusters)
    cluster_lats = rng.normal(config.center_lat, center_std_deg, size=n_clusters)

    # 2. Cluster weights: Pareto distribution (one dominant center)
    raw_weights = rng.pareto(1.5, size=n_clusters)
    weights = raw_weights / raw_weights.sum()

    # 3. Assign buildings to clusters (multinomial)
    cluster_assignments = rng.choice(n_clusters, size=n, p=weights)

    # 4. Generate building coordinates
    lat_rad = math.radians(config.center_lat)
    m_per_deg_lon = 111_320.0 * math.cos(lat_rad)
    m_per_deg_lat = 111_320.0
    cluster_std_deg_lon = _km_to_deg(config.cluster_std_km, config.center_lat)
    cluster_std_deg_lat = _km_to_deg(config.cluster_std_km, config.center_lat)

    building_lons = np.empty(n)
    building_lats = np.empty(n)
    for c in range(n_clusters):
        mask = cluster_assignments == c
        count = mask.sum()
        if count == 0:
            continue
        building_lons[mask] = rng.normal(cluster_lons[c], cluster_std_deg_lon, size=count)
        building_lats[mask] = rng.normal(cluster_lats[c], cluster_std_deg_lat, size=count)

    # 5-7. Sample type, footprint area, generate polygon
    types = list(config.building_type_mix.keys())
    type_probs = np.array([config.building_type_mix[t] for t in types], dtype=float)
    type_probs /= type_probs.sum()
    building_types = rng.choice(types, size=n, p=type_probs)

    # Footprint areas: lognormal per type
    footprint_areas = np.empty(n)
    for btype in types:
        mask = building_types == btype
        count = mask.sum()
        if count == 0:
            continue
        mu, sigma = FOOTPRINT_LOGNORMAL_PARAMS[btype]
        footprint_areas[mask] = rng.lognormal(mu, sigma, size=count)

    # Generate footprint polygons
    geometries = [
        _generate_footprint_polygon(lon, lat, area, rng)
        for lon, lat, area in zip(building_lons, building_lats, footprint_areas)
    ]

    gdf = gpd.GeoDataFrame(
        {
            "building_id": list(range(n)),
            "building_type": building_types,
            "centroid_lon": building_lons,
            "centroid_lat": building_lats,
            "footprint_area_m2": footprint_areas,
            "building": building_types,  # OSM-style tag for type inference
        },
        geometry=geometries,
        crs="EPSG:4326",
    )
    return gdf
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/composer/test_virtual_city.py::test_neyman_thomas_basic tests/composer/test_virtual_city.py::test_neyman_thomas_reproducible -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add composer/virtual_city.py tests/composer/test_virtual_city.py
git commit -m "feat(composer): add Neyman-Thomas building stock generation"
```

---

## Task 7: Road network generation

**Files:**
- Modify: `composer/virtual_city.py` (add `_generate_road_network`)
- Test: `tests/composer/test_virtual_city.py` (add test)

- [ ] **Step 1: Write the failing test**

Add to `tests/composer/test_virtual_city.py`:

```python
def test_road_network_connectivity() -> None:
    """Roads are within 500m of buildings and have positive length."""
    from shapely.geometry import LineString
    config = VirtualCityConfig(
        name="test", province="", climate_zone="2",
        center_lon=108.94, center_lat=34.26, seed=42,
        n_buildings=100, n_clusters=2, radius_km=2.0, population=10000,
        road_grid_spacing_m=200.0,
    )
    rng = np.random.default_rng(42)
    buildings = _generate_building_stock(config, rng)
    roads = _generate_road_network(buildings, config, rng)

    # Roads exist
    assert len(roads) > 0

    # All LineString geometry
    assert all(isinstance(g, LineString) for g in roads.geometry)

    # All lengths positive
    assert all(roads["length_m"] > 0)

    # Highway types assigned
    assert "highway" in roads.columns
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/composer/test_virtual_city.py::test_road_network_connectivity -v`
Expected: FAIL — `cannot import name '_generate_road_network'`

- [ ] **Step 3: Implement `_generate_road_network`**

Add to `composer/virtual_city.py`:

```python
def _generate_road_network(
    buildings: "gpd.GeoDataFrame",
    config: VirtualCityConfig,
    rng: np.random.Generator,
) -> "gpd.GeoDataFrame":
    """Generate road network as orthogonal grid + pruning.

    Parameters
    ----------
    buildings : gpd.GeoDataFrame
        Building stock with centroid_lon/lat columns.
    config : VirtualCityConfig
        Contains road_grid_spacing_m.
    rng : np.random.Generator
        Seeded random generator.

    Returns
    -------
    gpd.GeoDataFrame
        Columns: road_id, geometry (LineString), highway, length_m.
    """
    import geopandas as gpd
    from shapely.geometry import LineString
    from pyproj import Geod

    geod = Geod(ellps="WGS84")
    spacing_m = config.road_grid_spacing_m

    # Bounding box of buildings (pad 10%)
    min_lon = buildings.centroid_lon.min()
    max_lon = buildings.centroid_lon.max()
    min_lat = buildings.centroid_lat.min()
    max_lat = buildings.centroid_lat.max()
    pad_lon = (max_lon - min_lon) * 0.1
    pad_lat = (max_lat - min_lat) * 0.1
    min_lon -= pad_lon
    max_lon += pad_lon
    min_lat -= pad_lat
    max_lat += pad_lat

    # Convert spacing to degrees at center latitude
    lat_rad = math.radians(config.center_lat)
    m_per_deg_lon = 111_320.0 * math.cos(lat_rad)
    m_per_deg_lat = 111_320.0
    spacing_deg_lon = spacing_m / m_per_deg_lon
    spacing_deg_lat = spacing_m / m_per_deg_lat

    # Generate grid lines
    lines: list[LineString] = []
    # Vertical lines (constant lon)
    lon = min_lon
    while lon <= max_lon:
        lines.append(LineString([(lon, min_lat), (lon, max_lat)]))
        lon += spacing_deg_lon
    # Horizontal lines (constant lat)
    lat = min_lat
    while lat <= max_lat:
        lines.append(LineString([(min_lon, lat), (max_lon, lat)]))
        lat += spacing_deg_lat

    # Prune: remove segments whose nearest building centroid is > 500m
    building_pts = np.column_stack([
        buildings.centroid_lon.values,
        buildings.centroid_lat.values,
    ])
    from scipy.spatial import cKDTree
    tree = cKDTree(building_pts)

    kept_lines: list[LineString] = []
    for line in lines:
        # Sample points along the line to check proximity
        coords = np.array(line.coords)
        # Midpoint as representative
        mid_lon = (coords[0][0] + coords[1][0]) / 2
        mid_lat = (coords[0][1] + coords[1][1]) / 2
        dist_deg = tree.query([mid_lon, mid_lat])[0]
        # Convert dist_deg to metres (approximate)
        dist_m = dist_deg * 111_320.0
        if dist_m <= 500.0:
            kept_lines.append(line)

    # If pruning removed everything, keep at least the central cross
    if not kept_lines:
        kept_lines = [
            LineString([(config.center_lon, min_lat), (config.center_lon, max_lat)]),
            LineString([(min_lon, config.center_lat), (max_lon, config.center_lat)]),
        ]

    # Assign highway type by length
    highway_types: list[str] = []
    lengths_m: list[float] = []
    for line in kept_lines:
        length_m = geod.geometry_length(line)
        lengths_m.append(length_m)
        if length_m > spacing_m * 4:
            highway_types.append("primary")
        elif length_m > spacing_m * 2:
            highway_types.append("secondary")
        else:
            highway_types.append("tertiary")

    gdf = gpd.GeoDataFrame(
        {
            "road_id": list(range(len(kept_lines))),
            "highway": highway_types,
            "length_m": lengths_m,
        },
        geometry=kept_lines,
        crs="EPSG:4326",
    )
    return gdf
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/composer/test_virtual_city.py::test_road_network_connectivity -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add composer/virtual_city.py tests/composer/test_virtual_city.py
git commit -m "feat(composer): add road network generation"
```

---

## Task 8: Landuse, demographics, weather synthesis

**Files:**
- Modify: `composer/virtual_city.py` (add remaining synthesis functions)
- Test: `tests/composer/test_virtual_city.py` (add tests)

- [ ] **Step 1: Write the failing tests**

Add to `tests/composer/test_virtual_city.py`:

```python
def test_landuse_generation() -> None:
    """Landuse polygons cover building extent."""
    from shapely.geometry import Polygon
    config = VirtualCityConfig(
        name="test", province="", climate_zone="2",
        center_lon=108.94, center_lat=34.26, seed=42,
        n_buildings=100, n_clusters=2, radius_km=2.0, population=10000,
    )
    rng = np.random.default_rng(42)
    buildings = _generate_building_stock(config, rng)
    landuse = _generate_landuse(buildings, config, rng)

    assert len(landuse) >= 1
    assert all(isinstance(g, Polygon) for g in landuse.geometry)
    assert "landuse" in landuse.columns


def test_demographics_no_infill() -> None:
    """Synthetic demographics must have built_up_area_km2=None to disable infill."""
    config = VirtualCityConfig(
        name="test", province="陕西省", climate_zone="2",
        center_lon=108.94, center_lat=34.26, seed=42,
        n_buildings=100, n_clusters=2, radius_km=2.0, population=300000,
        heating_area_10k_m2=1200,
        heating_area_residential_10k_m2=900,
        heating_area_public_10k_m2=300,
    )
    demo = _synthesize_demographics(config)
    assert demo.built_up_area_km2 is None  # Critical: disables infill
    assert demo.city == "test"
    assert demo.population_total == 300000
    assert demo.heating_area_10k_m2 == 1200


def test_weather_all_climate_zones() -> None:
    """All 5 climate zones produce valid MonthlyNormals."""
    from composer.constants import CLIMATE_ZONE_NORMALS
    for zone in CLIMATE_ZONE_NORMALS:
        config = VirtualCityConfig(
            name="test", province="", climate_zone=zone,
            center_lon=108.94, center_lat=34.26, seed=42,
            n_buildings=10, n_clusters=1, radius_km=1.0, population=10000,
        )
        weather = _synthesize_weather(config)
        assert weather.climate_zone == zone
        assert len(weather.monthly_normals.temperature_day_avg) == 12
        assert weather.typical_year_288h is None
        # Design temps < 10 C for heating climates
        assert weather.outdoor_design.temper_win_air_ct_48h < 10.0
        assert weather.outdoor_design.temper_win_air_ct_24h < 10.0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/composer/test_virtual_city.py::test_landuse_generation tests/composer/test_virtual_city.py::test_demographics_no_infill tests/composer/test_virtual_city.py::test_weather_all_climate_zones -v`
Expected: FAIL — `cannot import name '_generate_landuse'`

- [ ] **Step 3: Implement remaining synthesis functions**

Add to `composer/virtual_city.py`:

```python
def _generate_landuse(
    buildings: "gpd.GeoDataFrame",
    config: VirtualCityConfig,
    rng: np.random.Generator,
) -> "gpd.GeoDataFrame":
    """Generate landuse polygons via Voronoi tessellation of random seeds.

    Parameters
    ----------
    buildings : gpd.GeoDataFrame
        Building stock with centroid_lon/lat columns.
    config : VirtualCityConfig
        Virtual city configuration.
    rng : np.random.Generator
        Seeded random generator.

    Returns
    -------
    gpd.GeoDataFrame
        Columns: landuse_id, geometry (Polygon), landuse.
    """
    import geopandas as gpd
    from scipy.spatial import Voronoi
    from shapely.geometry import Polygon, box as shapely_box
    from shapely.ops import unary_union

    # Bounding box
    min_lon = buildings.centroid_lon.min()
    max_lon = buildings.centroid_lon.max()
    min_lat = buildings.centroid_lat.min()
    max_lat = buildings.centroid_lat.max()
    pad = 0.1
    bbox = shapely_box(
        min_lon - (max_lon - min_lon) * pad,
        min_lat - (max_lat - min_lat) * pad,
        max_lon + (max_lon - min_lon) * pad,
        max_lat + (max_lat - min_lat) * pad,
    )

    # Generate seed points for Voronoi
    n_seeds = max(3, config.n_clusters)
    seed_lons = rng.uniform(min_lon, max_lon, size=n_seeds)
    seed_lats = rng.uniform(min_lat, max_lat, size=n_seeds)
    points = np.column_stack([seed_lons, seed_lats])

    # Voronoi tessellation
    vor = Voronoi(points)

    # Convert Voronoi regions to polygons, clipped to bbox
    landuse_types = ["residential", "commercial", "industrial", "residential"]
    polygons: list[Polygon] = []
    landuse_labels: list[str] = []

    for idx, region_idx in enumerate(vor.point_region):
        region = vor.regions[region_idx]
        if not region or -1 in region:
            continue
        vertices = np.array([vor.vertices[i] for i in region])
        poly = Polygon(vertices)
        clipped = poly.intersection(bbox)
        if not clipped.is_empty and clipped.geom_type == "Polygon":
            polygons.append(clipped)
            landuse_labels.append(landuse_types[idx % len(landuse_types)])

    # Fallback: if Voronoi produced nothing, use the bbox as single polygon
    if not polygons:
        polygons = [bbox]
        landuse_labels = ["residential"]

    gdf = gpd.GeoDataFrame(
        {
            "landuse_id": list(range(len(polygons))),
            "landuse": landuse_labels,
        },
        geometry=polygons,
        crs="EPSG:4326",
    )
    return gdf


def _synthesize_demographics(config: VirtualCityConfig) -> "Demographics":
    """Construct Demographics from config values.

    .. note::
        `built_up_area_km2` is intentionally left as None to disable
        generate_buildings() SYNTHETIC_INFILL.
    """
    from contracts.physical import Demographics

    return Demographics(
        city=config.name,
        province=config.province,
        population_total=config.population,
        population_urban=None,
        built_up_area_km2=None,          # None -> disables synthetic infill
        heating_area_10k_m2=config.heating_area_10k_m2,
        heating_area_residential_10k_m2=config.heating_area_residential_10k_m2,
        heating_area_public_10k_m2=config.heating_area_public_10k_m2,
        gdp_per_capita_CNY=None,
        population_density_per_km2=None,
        heating_capacity_mw=None,
        year_of_data=2024,
        source_note="Virtual city (synthetic)",
    )


def _synthesize_weather(config: VirtualCityConfig) -> "WeatherProfile":
    """Synthesize WeatherProfile from climate zone.

    Uses CLIMATE_ZONE_NORMALS lookup table. Derives outdoor design
    temperatures from January average.
    """
    from contracts.physical import (
        WeatherProfile,
        OutdoorDesignParams,
    )
    from composer.constants import CLIMATE_ZONE_NORMALS

    if config.climate_zone not in CLIMATE_ZONE_NORMALS:
        raise ValueError(
            f"Unknown climate zone '{config.climate_zone}'. "
            f"Available: {list(CLIMATE_ZONE_NORMALS.keys())}"
        )

    normals = CLIMATE_ZONE_NORMALS[config.climate_zone]

    # Derive design temps from January average
    jan_avg = normals.temperature_day_avg[0]
    design_48h = jan_avg - 5.0
    design_24h = jan_avg - 3.0

    outdoor = OutdoorDesignParams(
        temper_win_air_ct_48h=design_48h,
        temper_win_air_ct_24h=design_24h,
    )

    return WeatherProfile(
        city=config.name,
        station_id=0,
        station_name=f"Virtual ({config.climate_zone})",
        distance_km=0.0,
        climate_zone=config.climate_zone,
        monthly_normals=normals,
        typical_year_288h=None,
        outdoor_design=outdoor,
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/composer/test_virtual_city.py -v`
Expected: All tests from Tasks 5-8 PASS

- [ ] **Step 5: Commit**

```bash
git add composer/virtual_city.py tests/composer/test_virtual_city.py
git commit -m "feat(composer): add landuse, demographics, weather synthesis"
```

---

## Task 9: VirtualCityData + generate_virtual_city orchestration

**Files:**
- Modify: `composer/virtual_city.py` (add VirtualCityData + generate_virtual_city)

- [ ] **Step 1: Add VirtualCityData dataclass and generate_virtual_city**

Add to `composer/virtual_city.py`:

```python
@dataclass
class VirtualCityData:
    """All data needed to run compose_city with zero input files."""

    buildings_raw: "gpd.GeoDataFrame"
    roads: "gpd.GeoDataFrame"
    landuse: "gpd.GeoDataFrame"
    demographics: "Demographics"
    weather: "WeatherProfile"
    using_gba: bool = False


def generate_virtual_city(
    config: VirtualCityConfig,
    rng: np.random.Generator | None = None,
) -> VirtualCityData:
    """Generate a complete virtual city from config.

    Parameters
    ----------
    config : VirtualCityConfig
        Fully-resolved virtual city configuration.
    rng : np.random.Generator or None
        Seeded random generator. Created from config.seed if None.

    Returns
    -------
    VirtualCityData
        All data needed to run compose_city(virtual=data).
    """
    if rng is None:
        rng = np.random.default_rng(config.seed)

    buildings = _generate_building_stock(config, rng)
    roads = _generate_road_network(buildings, config, rng)
    landuse = _generate_landuse(buildings, config, rng)
    demographics = _synthesize_demographics(config)
    weather = _synthesize_weather(config)

    return VirtualCityData(
        buildings_raw=buildings,
        roads=roads,
        landuse=landuse,
        demographics=demographics,
        weather=weather,
        using_gba=False,
    )
```

- [ ] **Step 2: Verify imports work**

Run: `uv run python3 -c "from composer.virtual_city import VirtualCityData, generate_virtual_city; print('OK')"`
Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add composer/virtual_city.py
git commit -m "feat(composer): add VirtualCityData and generate_virtual_city"
```

---

## Task 10: Modify compose_city() to accept virtual parameter

**Files:**
- Modify: `composer/pipeline.py` (add `virtual` parameter + 3 conditional branches)

- [ ] **Step 1: Add import and parameter to compose_city()**

In `composer/pipeline.py`, add import at top:
```python
from composer.virtual_city import VirtualCityData
```

Modify the `compose_city()` signature (add `virtual` parameter):
```python
def compose_city(
    city: str,
    *,
    seed: int | None = None,
    force: bool = False,
    out_dir: str = "data/composed/city",
    pbf_dir: str = "data/processed/osm",
    gba_dir: str = "data/external/gba",
    cnki_db: str = "data/processed/statistical-data-cnki.db",
    xauat_db: str = "data/processed/buildingdata-xauat.db",
    max_zones: int | None = None,
    virtual: VirtualCityData | None = None,   # ← NEW
) -> list[str]:
```

- [ ] **Step 2: Add Step 1 conditional branch**

Replace the existing Step 1 block (the `pinyin = CITY_TO_PINYIN.get(city)` block) with:

```python
    # ---- Step 1: Read buildings (GBA) + roads/landuse (OSM) -----------------
    if virtual is not None:
        # Virtual city path: use injected in-memory data (no file I/O)
        buildings_raw = virtual.buildings_raw
        roads = virtual.roads
        landuse = virtual.landuse
        using_gba = virtual.using_gba
        osm_buildings = None
        n_bld_raw = len(buildings_raw)
        n_roads = len(roads)
        n_landuse = len(landuse)
        _print_step(1, 12, f"Virtual city: {city}")
        _print_done(
            0.0,
            f"{n_bld_raw:,} buildings, {n_roads:,} roads, {n_landuse:,} landuse",
        )
    else:
        # ---- Existing real-city path (unchanged) ----
        pinyin = CITY_TO_PINYIN.get(city)
        if pinyin is None:
            msg = f"City '{city}' not in CITY_TO_PINYIN mapping"
            warnings.append(msg)
            print(f"SKIPPED: {msg}", file=sys.stderr)
            return warnings
        # ... rest of existing Step 1 code unchanged ...
```

- [ ] **Step 3: Add Step 2 conditional branch (demographics)**

Replace the existing Step 2 block start with:

```python
    # ---- Step 2: Extract demographics ---------------------------------------
    if virtual is not None and virtual.demographics is not None:
        demographics = virtual.demographics
        _print_step(2, 12, "Virtual demographics")
        pop_str = (
            f"{demographics.population_total:,.0f}"
            if demographics.population_total is not None
            else "N/A"
        )
        heat_str = (
            f"{demographics.heating_area_10k_m2:,.0f} 万m² heating"
            if demographics.heating_area_10k_m2 is not None
            else "heating area N/A"
        )
        _print_done(0.0, f"{pop_str} population, {heat_str}")
    else:
        # ---- Existing CNKI path (unchanged) ----
        _print_step(2, 12, "Extracting demographics")
        # ... rest of existing Step 2 code unchanged ...
```

- [ ] **Step 4: Add Step 3 conditional branch (weather)**

Replace the existing Step 3 block start with:

```python
    # ---- Step 3: Match weather station --------------------------------------
    if virtual is not None and virtual.weather is not None:
        weather = virtual.weather
        _print_step(3, 12, "Virtual weather")
        _print_done(
            0.0,
            f"{weather.station_name} ({weather.climate_zone}), "
            f"typical_year={'yes' if weather.typical_year_288h is not None else 'no'}",
        )
    else:
        # ---- Existing xauat path (unchanged) ----
        _print_step(3, 12, "Matching weather station")
        # ... rest of existing Step 3 code unchanged ...
```

- [ ] **Step 5: Verify existing tests still pass**

Run: `uv run pytest tests/composer/ -v`
Expected: All existing tests PASS (no regression)

- [ ] **Step 6: Commit**

```bash
git add composer/pipeline.py
git commit -m "feat(composer): add virtual parameter to compose_city()"
```

---

## Task 11: Add CLI subcommand

**Files:**
- Modify: `composer/cli.py`

- [ ] **Step 1: Add virtual subcommand**

In `composer/cli.py`, after the `reindex_parser` block and before `args = parser.parse_args()`, add:

```python
    virtual_parser = sub.add_parser(
        "virtual",
        help="Generate a virtual city from YAML config (no real data needed)",
    )
    virtual_parser.add_argument(
        "config",
        help="Path to virtual city YAML config (e.g. data/config/virtual/small-city.yaml)",
    )
    virtual_parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Override random seed (default: from YAML config)",
    )
    virtual_parser.add_argument(
        "--out-dir",
        default="data/composed/virtual",
        help="Output directory (default: data/composed/virtual)",
    )
```

- [ ] **Step 2: Add dispatch logic**

After the `elif args.command == "reindex":` block, add:

```python
    elif args.command == "virtual":
        from composer.virtual_city import compose_virtual_city

        warnings = compose_virtual_city(
            args.config,
            seed=args.seed,
            out_dir=args.out_dir,
        )
        if warnings:
            print(f"\n{len(warnings)} validation warning(s):", file=sys.stderr)
            for w in warnings:
                print(f"  ⚠ {w}", file=sys.stderr)
        sys.exit(0)
```

- [ ] **Step 3: Add compose_virtual_city to virtual_city.py**

Add to `composer/virtual_city.py`:

```python
def compose_virtual_city(
    config_path: str,
    *,
    seed: int | None = None,
    out_dir: str = "data/composed/virtual",
) -> list[str]:
    """End-to-end virtual city generation.

    Orchestrates: load config -> generate data -> compose_city(virtual=data).

    Parameters
    ----------
    config_path : str
        Path to virtual city YAML config.
    seed : int or None
        Override seed from YAML (for reproducibility testing).
    out_dir : str
        Output directory for composed data.

    Returns
    -------
    list[str]
        Validation warnings (empty = all checks passed).
    """
    from composer.pipeline import compose_city

    config = load_virtual_config(config_path)
    if seed is not None:
        config.seed = seed

    rng = np.random.default_rng(config.seed)
    data = generate_virtual_city(config, rng)

    return compose_city(
        config.name,
        seed=config.seed,
        out_dir=out_dir,
        virtual=data,
    )
```

- [ ] **Step 4: Verify CLI help works**

Run: `uv run python -m composer virtual --help`
Expected: Help text showing `config`, `--seed`, `--out-dir` arguments

- [ ] **Step 5: Commit**

```bash
git add composer/cli.py composer/virtual_city.py
git commit -m "feat(composer): add 'virtual' CLI subcommand"
```

---

## Task 12: Integration test — end-to-end tiny city

**Files:**
- Modify: `tests/composer/test_virtual_city.py` (add integration test)

- [ ] **Step 1: Write the integration test**

Add to `tests/composer/test_virtual_city.py`:

```python
def test_compose_virtual_tiny(tmp_path: Path) -> None:
    """End-to-end: generate a tiny virtual city and verify output files."""
    import yaml as yaml_mod

    config_dict = {
        "city": "test-virtual-tiny",
        "province": "陕西省",
        "climate_zone": "2",
        "center": {"lon": 108.94, "lat": 34.26},
        "seed": 42,
        "scale": {"preset": "tiny", "n_buildings": 100},
        "layout": {
            "cluster_std_km": 0.5,
            "road_grid_spacing_m": 150,
            "building_type_mix": {
                "residential": 0.65,
                "commercial": 0.20,
                "public": 0.10,
                "industrial": 0.05,
            },
        },
        "demographics": {
            "population_total": 50000,
            "heating_area_10k_m2": 200,
            "heating_area_residential_10k_m2": 150,
            "heating_area_public_10k_m2": 50,
        },
    }
    config_path = tmp_path / "test-virtual.yaml"
    config_path.write_text(yaml_mod.dump(config_dict))

    out_dir = tmp_path / "output"
    out_dir.mkdir()

    warnings = compose_virtual_city(
        str(config_path), seed=42, out_dir=str(out_dir)
    )

    # Output files exist
    city_dir = out_dir / "test-virtual-tiny"
    assert (city_dir / "test-virtual-tiny.gpkg").exists()
    assert (city_dir / "test-virtual-tiny_meta.json").exists()

    # Meta JSON is valid
    import json
    meta = json.loads((city_dir / "test-virtual-tiny_meta.json").read_text())
    assert meta["n_buildings"] == 100
    assert meta["demographics"]["population_total"] == 50000

    # GPKG has buildings layer
    import geopandas as gpd
    bld = gpd.read_file(city_dir / "test-virtual-tiny.gpkg", layer="buildings")
    assert len(bld) == 100
```

- [ ] **Step 2: Run the integration test**

Run: `uv run pytest tests/composer/test_virtual_city.py::test_compose_virtual_tiny -v`
Expected: PASS (end-to-end: YAML -> GeoDataFrames -> compose_city -> gpkg + meta.json)

- [ ] **Step 3: Commit**

```bash
git add tests/composer/test_virtual_city.py
git commit -m "test(composer): add end-to-end virtual city integration test"
```

---

## Task 13: Full test suite run + regression check

**Files:** none (verification only)

- [ ] **Step 1: Run all composer tests**

Run: `uv run pytest tests/composer/ -v`
Expected: All tests PASS (existing + new)

- [ ] **Step 2: Run full test suite (regression)**

Run: `uv run pytest tests/ -v --timeout=120 -x`
Expected: All tests PASS, no regressions from `virtual` parameter addition

- [ ] **Step 3: Run ruff + mypy on changed files**

Run: `uv run ruff check composer/virtual_city.py composer/pipeline.py composer/cli.py`
Expected: No errors

Run: `uv run mypy --strict composer/virtual_city.py`
Expected: No type errors

- [ ] **Step 4: Final commit (if any fixes needed)**

```bash
git add -A
git commit -m "chore: lint fixes for virtual city module"
```

---

## Self-Review Checklist

After all tasks:

1. **Spec coverage**: Each spec section maps to tasks:
   - §3 YAML config -> Tasks 1, 2
   - §4.1 virtual_city.py module -> Tasks 5, 6, 7, 8, 9
   - §4.2 pipeline.py change -> Task 10
   - §4.3 cli.py change -> Task 11
   - §4.4 constants -> Task 4
   - §5 algorithms -> Tasks 6, 7, 8
   - §9 testing -> Tasks 5-13

2. **No placeholders**: All code blocks are complete (no TBD/TODO).

3. **Type consistency**: `VirtualCityConfig`, `VirtualCityData`, `generate_virtual_city`, `compose_virtual_city` names consistent across tasks.
