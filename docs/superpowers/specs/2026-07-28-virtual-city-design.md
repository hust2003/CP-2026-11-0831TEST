# Virtual City Generator — Design Spec

**Date**: 2026-07-28
**Status**: Draft
**Author**: Claude Code

## 1. Purpose & Scope

Add a **virtual city generator** to `composer/` that produces random-but-realistic
synthetic cities at a user-specified scale. Output feeds seamlessly into the
existing pipeline (`forge` -> `optimization` -> `MPC`) with zero modifications
to downstream consumers.

### Non-goals

- Not a replacement for real-city compose (`compose_city()` remains untouched).
- Not a high-fidelity urban simulation (no traffic, no demographics microdata).
- Not a replacement for `thermasim/generation/scenario.py` (that generates
  `ScenarioModel` JSON; this generates physical-world GeoDataFrames).

## 2. Approach Summary

**Chosen approach: B — Memory-inject via `virtual` parameter on `compose_city()`.**

A new module `composer/virtual_city.py` generates three GeoDataFrames + two
Pydantic objects in memory, then calls `compose_city()` with a `virtual` parameter
that bypasses Steps 1-3 (file reading). Steps 4-12 run unchanged.

### Rejected alternatives

| Approach | Reason for rejection |
|----------|---------------------|
| A: Call downstream functions directly | Parallel orchestration path (~680 lines), format drift risk |
| C: Generate real OSM PBF + GBA files | `pyosmium` not installed, binary format complexity, zero benefit |
| D: Generate GPKG then read back | GPKG is output format, not input contract |

## 3. YAML Configuration

### 3.1 Scale presets (in `data/config/virtual/scale_presets.yaml`)

```yaml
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

Each range is uniformly sampled at generation time -> same preset yields
different cities per run (unless `seed` is fixed).

### 3.2 Virtual city instance (`data/config/virtual/*.yaml`)

```yaml
city: "virtual-small-001"          # Output directory name
province: "陕西省"                  # Drives energy prices via derive_prices()
climate_zone: "2"                  # GB 50736 zone -> envelope params + weather
center: {lon: 108.94, lat: 34.26}  # City center (lon, lat)
seed: 42

scale:
  preset: small                    # Selects from scale_presets.yaml
  # Optional overrides (uncomment to override preset defaults):
  # n_buildings: 500
  # n_clusters: 4
  # radius_km: 3.0

layout:
  cluster_std_km: 0.8              # Building clustering tightness
  road_grid_spacing_m: 200         # Road grid cell size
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

## 4. Architecture

### 4.1 Module: `composer/virtual_city.py` (~400 lines)

```
VirtualCityConfig (dataclass)
  Parsed from YAML + scale preset sampling.

VirtualCityData (dataclass)
  buildings_raw: gpd.GeoDataFrame
  roads: gpd.GeoDataFrame
  landuse: gpd.GeoDataFrame
  demographics: Demographics
  weather: WeatherProfile
  using_gba: bool = False

Public API:
  load_virtual_config(yaml_path) -> VirtualCityConfig
  generate_virtual_city(config: VirtualCityConfig, rng) -> VirtualCityData
  compose_virtual_city(config_path, **kwargs) -> list[str]
      # Orchestrates: load_virtual_config -> generate_virtual_city -> compose_city(virtual=data)

Internal:
  _sample_scale_params(scale_def, rng) -> dict
  _generate_building_stock(config, rng) -> gpd.GeoDataFrame
  _generate_road_network(buildings, config, rng) -> gpd.GeoDataFrame
  _generate_landuse(buildings, config, rng) -> gpd.GeoDataFrame
  _synthesize_demographics(config) -> Demographics
  _synthesize_weather(config) -> WeatherProfile
```

### 4.2 Change to `composer/pipeline.py` (~25 lines)

Add `virtual: VirtualCityData | None = None` parameter to `compose_city()`.

**Step 1** — conditional branch:
```python
if virtual is not None:
    buildings_raw = virtual.buildings_raw
    roads = virtual.roads
    landuse = virtual.landuse
    using_gba = virtual.using_gba   # False
    osm_buildings = None
else:
    # ... existing PBF/GBA/OSM read logic (unchanged) ...
```

**Step 2** — demographics:
```python
if virtual is not None:
    demographics = virtual.demographics
else:
    # ... existing CNKI logic ...
```

**Step 3** — weather:
```python
if virtual is not None:
    weather = virtual.weather
else:
    # ... existing xauat logic ...
```

Steps 4-12: **completely unchanged.**

### 4.3 Change to `composer/cli.py` (~10 lines)

Add `virtual` subcommand:
```python
virtual_parser = sub.add_parser("virtual", help="Generate a virtual city from YAML config")
virtual_parser.add_argument("config", help="Path to virtual city YAML config")
virtual_parser.add_argument("--seed", type=int, default=None)
virtual_parser.add_argument("--out-dir", default="data/composed/city")
```

### 4.4 New constants in `composer/constants.py`

```python
# 5 climate zones x 7 monthly-normal parameters x 12 months
# Derived from xauat station averages (one-time script: scripts/derive-climate-normals.py)
CLIMATE_ZONE_NORMALS: dict[str, MonthlyNormals]

# Footprint area lognormal parameters per building type (mu, sigma)
FOOTPRINT_LOGNORMAL_PARAMS: dict[str, tuple[float, float]] = {
    "residential": (6.2, 0.6),
    "commercial":  (8.0, 0.7),
    "industrial":  (8.5, 0.8),
    "public":      (7.5, 0.7),
}
```

## 5. Algorithm Details

### 5.1 Neyman-Thomas Building Generation

**Input**: center (lon, lat), n_buildings, n_clusters, radius_km,
cluster_std_km, building_type_mix

**Steps**:

1. **Generate cluster centers**: Sample `n_clusters` points from a Gaussian
   distribution centered at `center` with std = `radius_km / 3`.
2. **Assign weights to clusters**: Sample `n_clusters` values from
   Pareto(alpha=1.5), normalize to sum=1. This makes one dominant center
   (main city) + smaller satellites.
3. **Assign buildings to clusters**: Multinomial draw with cluster weights.
4. **Generate building coordinates**: For each building, sample from Gaussian
   around its assigned cluster center with std = `cluster_std_km`.
5. **Convert to lon/lat**: Project from km offset using equirectangular
   approximation (cos(lat) correction).
6. **Sample footprint area**: Lognormal distribution per building type.
7. **Assign building type**: Categorical draw from `building_type_mix`.
8. **Generate footprint polygon**: From centroid + footprint_area_m2, construct
   a rectangle (aspect ratio sampled from uniform [0.5, 2.0]), apply small
   random rotation (uniform [-15°, 15°]) and edge jitter (±5%) for realism.
   Uses `shapely.geometry.box()` + `shapely.affinity.rotate()` + vertex
   perturbation. No new dependencies (shapely already required).
9. **Build GeoDataFrame**: Columns = `building_id`, `geometry` (Polygon),
   `centroid_lon`, `centroid_lat`, `footprint_area_m2`, `building`.

### 5.2 Road Network Generation

**Input**: buildings_raw, road_grid_spacing_m

**Steps**:

1. **Compute bounding box** of all building centroids (pad by 10%).
2. **Generate orthogonal grid**: Horizontal + vertical lines at
   `road_grid_spacing_m` intervals, converted to lon/lat degrees.
3. **Prune**: Remove road segments whose nearest building is > 500m away.
4. **Assign highway_type**: By segment length — long=`primary`,
   medium=`secondary`, short=`tertiary`.
5. **Compute length_m**: Pyproj Geod geodesic length.
6. **Build GeoDataFrame**: Columns = `road_id`, `geometry` (LineString),
   `highway`, `length_m`.

### 5.3 Landuse Generation

**Input**: buildings_raw, building_type_mix

**Steps**:

1. **Generate 3-5 large polygons** covering the building extent, each tagged
   with a landuse type (residential/commercial/industrial).
2. Voronoi tessellation of random seed points, clipped to bounding box.
3. **Build GeoDataFrame**: Columns = `landuse_id`, `geometry` (Polygon),
   `landuse`.

This enables `generate_buildings()` Step 1 (ERA_BY_LANDUSE) to assign
construction eras via spatial join, improving realism over pure random assignment.

### 5.4 Weather Synthesis

**Input**: climate_zone

**Steps**:

1. Look up `CLIMATE_ZONE_NORMALS[climate_zone]` for `monthly_normals`.
2. Derive `outdoor_design`:
   - `temper_win_air_ct_48h`: 48-hour sinusoidal around January avg - 5 C
   - `temper_win_air_ct_24h`: 24-hour sinusoidal around January avg - 5 C
3. Set `typical_year_288h = None` (downstream handles gracefully).
4. Set `station_name = f"Virtual ({climate_zone})"`, `distance_km = 0.0`.

### 5.5 Demographics Synthesis

**Input**: YAML `demographics` section + scale params

**Steps**:

1. Construct `Demographics` directly from YAML values.
2. **Critical**: Leave `built_up_area_km2 = None` to disable
   `generate_buildings()` SYNTHETIC_INFILL (which would double building count).
3. If `heating_area_public_10k_m2` is omitted but total + residential are
   given, compute public = total - residual (same logic as `demography.py`).

## 6. Data Flow

```
YAML config
    |
    v
load_virtual_config() -> VirtualCityConfig
    |
    v
generate_virtual_city(config) -> VirtualCityData
    |
    +-- _generate_building_stock()    -> buildings_raw (GeoDataFrame)
    +-- _generate_road_network()      -> roads (GeoDataFrame)
    +-- _generate_landuse()           -> landuse (GeoDataFrame)
    +-- _synthesize_demographics()    -> demographics (Demographics)
    +-- _synthesize_weather()         -> weather (WeatherProfile)
    |
    v
compose_city(city, virtual=data)
    |
    +-- Step 1:  SKIP file read, use injected buildings/roads/landuse
    +-- Step 2:  SKIP CNKI, use injected demographics
    +-- Step 3:  SKIP xauat, use injected weather
    +-- Step 4:  derive_prices(demographics.province)  [UNCHANGED]
    +-- Step 5:  generate_buildings()                  [UNCHANGED]
    +-- Step 6:  partition_zones()                      [UNCHANGED]
    +-- Step 7:  connect_buildings_to_roads()          [UNCHANGED]
    +-- Step 8:  Delaunay pipe candidates               [UNCHANGED]
    +-- Step 9:  validate()                             [UNCHANGED]
    +-- Step 10: write_matrices()                       [UNCHANGED]
    +-- Step 11: write_spatial()                        [UNCHANGED]
    +-- Step 12: write_meta() + cities.json             [UNCHANGED]
    |
    v
data/composed/city/{city}/
  |-- {city}.gpkg          (forge-readable)
  |-- {city}_meta.json     (forge-readable)
  |-- {city}.npz           (optimization-readable)
```

## 7. Injection Schema Requirements

### Tier 1 — Spatial GeoDataFrames (Step 1)

| GDF | Required columns | Optional columns |
|-----|-----------------|------------------|
| `buildings_raw` | `geometry` (Polygon, EPSG:4326), `centroid_lon` (float), `centroid_lat` (float), `footprint_area_m2` (float) | `building` (str), `n_floors` (int), `osm_id` |
| `roads` | `geometry` (LineString, EPSG:4326) | `highway` (str), `length_m` (float) |
| `landuse` | `geometry` (Polygon, EPSG:4326) | `landuse` (str) |

### Tier 2 — Pydantic scalars (Steps 2-3)

| Object | Key fields | Critical setting |
|--------|-----------|------------------|
| `Demographics` | `city`, `province`, `population_total`, `heating_area_10k_m2`, `heating_area_residential_10k_m2`, `heating_area_public_10k_m2` | `built_up_area_km2 = None` (disables infill) |
| `WeatherProfile` | `city`, `station_id`, `station_name`, `distance_km`, `climate_zone`, `monthly_normals`, `outdoor_design` | `typical_year_288h = None` (OK) |

### Tier 3 — Auto-derived (Step 4+)

`derive_prices()` reads `demographics.province` from injected Demographics.
No additional injection needed. Steps 5-12 operate on `generate_buildings()`
output, which is fully determined by Tier 1 + Tier 2 inputs.

## 8. CLI Interface

```bash
# Generate a virtual city from YAML config
uv run python -m composer virtual data/config/virtual/small-city.yaml

# With overrides
uv run python -m composer virtual data/config/virtual/small-city.yaml --seed 42 --out-dir data/composed/virtual

# Generate pmtiles for a virtual city (existing tile command works unchanged)
uv run python -m composer tile virtual-small-001
```

## 9. Testing Strategy

| Test | Type | Assertion |
|------|------|-----------|
| `test_neyman_thomas_basic` | Unit | n_buildings correct, coords within radius, type mix ~ target |
| `test_neyman_thomas_reproducible` | Unit | Same seed -> identical output |
| `test_road_network_connectivity` | Unit | All roads within 500m of a building, lengths > 0 |
| `test_landuse_spatial_join` | Unit | Buildings within landuse polygons inherit era |
| `test_demographics_no_infill` | Unit | `built_up_area_km2 is None` |
| `test_weather_all_climate_zones` | Unit | 5 zones produce valid MonthlyNormals (12 months each) |
| `test_compose_virtual_tiny` | Integration | End-to-end: gpkg + meta.json exist, forge loads successfully |
| `test_compose_virtual_scale_sweep` | Integration | tiny->xlarge: building counts monotonically increasing |
| `test_compose_real_unchanged` | Regression | Existing `compose_city()` tests pass without modification |

## 10. Risk Assessment

| Risk | Likelihood | Mitigation |
|------|-----------|------------|
| Synthetic infill double-counts buildings | Low | `built_up_area_km2=None`; assert in `generate_virtual_city` |
| Empty landuse breaks downstream | Low | `generate_buildings()` guards `len(landuse_gdf) > 0`; generate >= 1 polygon |
| Weather synthesis unrealistic | Medium | Derive `CLIMATE_ZONE_NORMALS` from real xauat DB averages; validate with `validate_weather` |
| Virtual city name collides with real city in `cities.json` | Low | Use `虚拟-` prefix or separate `out_dir` |
| Seed non-reproducibility across Python processes | Medium | For virtual cities, derive seed from `hash(yaml_content)` or require explicit `seed` in YAML |
| `pyosmium` temptation for "realism" | Low | Don't. Approach B needs no new native deps. |

## 11. Implementation Order

1. `scripts/derive-climate-normals.py` — one-time script to generate
   `CLIMATE_ZONE_NORMALS` constants from xauat DB.
2. `composer/constants.py` — add `CLIMATE_ZONE_NORMALS` + `FOOTPRINT_LOGNORMAL_PARAMS`.
3. `composer/virtual_city.py` — core module (building/road/landuse generation,
   demographics + weather synthesis).
4. `composer/pipeline.py` — add `virtual` parameter (~25 lines).
5. `composer/cli.py` — add `virtual` subcommand (~10 lines).
6. `data/config/virtual/scale_presets.yaml` — scale preset definitions.
7. `data/config/virtual/small-city.yaml` — example virtual city config.
8. `tests/composer/test_virtual_city.py` — full test suite.

## 12. Design Decisions

1. **Climate zone normals**: Commit the derived `CLIMATE_ZONE_NORMALS` to the
   repo (in `constants.py`). Rationale: reproducible, no runtime dependency on
   xauat DB for virtual cities. The derivation script (`scripts/derive-climate-normals.py`)
   is a one-time tool; its output is baked into `constants.py`.

2. **Virtual city output directory**: Use a separate `out_dir`
   (`data/composed/virtual/`) to avoid any collision with real-city
   `cities.json` index and `is_city_composed()` skip logic.

3. **Footprint geometry**: Use **Polygon** (rectangle + rotation + edge jitter).
   Rationale: frontend deck.gl renders building footprints as 3D extruded
   polygons; Point geometry would render as cylinders/scatterplot, which is
   not representative of real building stock. Polygon generation uses shapely
   (already a dependency) with no new packages required. Rectangle aspect ratio
   ~ U(0.5, 2.0), rotation ~ U(-15°, 15°), edge jitter ±5%.

4. **Seed derivation for virtual cities**: Require explicit `seed` in YAML
   config (no default `hash(city)` fallback). Rationale: `hash(city)` is
   randomized per Python process (PYTHONHASHSEED), which would make virtual
   cities non-reproducible across runs. Explicit seed guarantees reproducibility.

5. **Weather derivation**: Synthesize from climate zone, NOT match xauat station.
   Rationale: virtual cities have no real-world location; xauat station would
   be arbitrary. Climate-zone-derived monthly normals are sufficient for
   downstream optimization (which uses clustered typical days, not full chronology).
