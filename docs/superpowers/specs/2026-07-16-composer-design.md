# Composer Module Design

**Date**: 2026-07-16
**Status**: Approved — ready for implementation plan

---

## 0. Architecture Position

```
OSM PBF + CNKI DB + XAUAT DB
           │
      [ composer ]          ← 静态前置，跑一次就停
           │
           ▼
data/composed/{city}/
  {city}.gpkg               ← 空间图层
  {city}_meta.json          ← 非空间数据
           │
           ▼
      config/               ← 合并 physical + human overrides
           │
           ▼
thermanexus/ + thermasim/   ← 只读 config，不碰 composer
```

**Hard rules**:
- composer/ does NOT import from `thermanexus/`, `thermasim/`, or `forge/`
- composer/ imports from `contracts/physical.py` (pure Pydantic, no geometry deps)
- composer runs once per city; output is immutable thereafter

---

## 1. Module Structure

```
composer/
├── __init__.py              # Package identity
├── cli.py                   # CLI: composer compose {city} [--seed N]
├── pipeline.py              # Orchestrator: run all steps in order
├── osm_reader.py            # Read OSM PBF → geopandas GeoDataFrames
├── building_factory.py      # Tag inference, era/floor/U-value generation
├── weather_mapper.py        # Map city → nearest xauat station
├── price_deriver.py         # Derive TOU electricity, gas/coal/biomass prices
├── demography.py            # Extract population, built-up area, heating area from CNKI
├── validation.py            # Sanity checks, ML imputation, discrepancy flags
├── constants.py             # GB 50736 U-value tables, era defaults, OSM tag mappings
├── gpkg_writer.py           # Write spatial layers to GeoPackage
├── meta_writer.py           # Write non-spatial data to JSON
└── types.py                 # Internal dataclasses (NOT from contracts/)
```

### Responsibilities

| Module | One-sentence |
|--------|-------------|
| `pipeline.py` | Top-level orchestrator: calls each sub-module in order, passes data between them. |
| `osm_reader.py` | Reads a city's `.osm.pbf` into three GeoDataFrames: buildings (Polygon), roads (LineString), landuse (Polygon). |
| `building_factory.py` | Assigns building_type, era, n_floors, U-values per building, with spatial correlation via landuse polygons. |
| `weather_mapper.py` | Finds nearest xauat station (haversine, province-filtered) and produces weather data bundles. |
| `price_deriver.py` | Derives 8760h TOU prices from provincial TOU ratios and flat annual price. |
| `demography.py` | Queries CNKI for city-level P0 indicators; falls back to provincial averages. |
| `validation.py` | Post-generation sanity checks; flags discrepancies between generated and CNKI aggregates. |
| `constants.py` | Centralized lookup tables: GB 50736, era distributions, OSM tag hierarchies. |
| `gpkg_writer.py` | Writes buildings, roads, landuse layers to GeoPackage. |
| `meta_writer.py` | Writes weather, prices, demographics, provenance to JSON. |

### New Dependencies

```toml
[project.optional-dependencies]
composer = [
    "geopandas>=1.0",
    "pyogrio>=0.9",
    "shapely>=2.0",
    "pyproj>=3.6",
    "scikit-learn>=1.5",
]
```

`osmnx` is NOT added — composer reads raw OSM tags and geometries directly.

---

## 2. Output Format

Two files per city under `data/composed/{city}/`:

### `{city}.gpkg` — Spatial Layers

| Layer | Geometry | Key columns |
|-------|----------|-------------|
| `buildings` | Polygon | building_id, building_type, era, n_floors, floor_area_m2, U_wall, U_roof, SHGC, ACH, is_heated, centroid_lon, centroid_lat, osm_id |
| `road_network` | LineString | road_id, highway_type, length_m, osm_id |
| `land_use` | Polygon | landuse_id, landuse_type, area_m2, osm_id |

### `{city}_meta.json` — Non-Spatial Data

```json
{
  "city": "西安",
  "composer_version": "0.1.0",
  "composed_at": "2026-07-16T12:00:00",
  "random_seed": 1234567890,
  "climate_zone": "2A",
  "station_id": 57036,
  "weather": { ... },
  "energy_prices": { ... },
  "demographics": { ... },
  "validation_warnings": []
}
```

---

## 3. contracts/physical.py Schema

Two-tier design:
- **`@dataclass(slots=True)`** for per-row records (100K+ instances)
- **`BaseModel`** for aggregate containers (few instances, need validation)

### Building Record

```python
@dataclass(slots=True)
class BuildingRecord:
    building_id: int
    building_type: str       # residential | commercial | industrial | public
    era: str | None           # pre-1980 | 1980-2000 | 2001-2015 | post-2015
    floor_area_m2: float
    footprint_area_m2: float
    n_floors: int | None
    U_wall_W_per_m2K: float
    U_roof_W_per_m2K: float
    SHGC: float
    ACH: float
    climate_zone: str
    centroid_lon: float
    centroid_lat: float
    is_heated: bool = True
    osm_id: int | None = None
```

### Road & Land Use Records

```python
@dataclass(slots=True)
class RoadSegmentRecord:
    road_id: int
    highway_type: str        # motorway | trunk | primary | secondary | ...
    length_m: float
    osm_id: int | None = None

@dataclass(slots=True)
class LandUseRecord:
    landuse_id: int
    landuse_type: str         # residential | commercial | industrial | public | ...
    area_m2: float
    osm_id: int | None = None
```

### Aggregate Containers (Pydantic)

```python
class MonthlyNormals(BaseModel):
    """12-month climate normals. All lists length 12 (Jan–Dec)."""
    temperature_day_avg: list[float]     # °C
    temperature_day_max: list[float]     # °C
    temperature_day_min: list[float]     # °C
    humidity_avg: list[float]            # %
    solar_daily_sum: list[float]         # MJ/m²
    wind_speed_avg: list[float]          # m/s

class TypicalYearHourly(BaseModel):
    """288-hour typical meteorological year (12 days × 24h). Each list length 288."""
    dry_bulb_temperature: list[float]    # °C
    relative_humidity: list[float]       # %
    solar_radiation: list[float]         # W/m²
    wind_speed: list[float]              # m/s
    wind_direction: list[float]          # degrees

class OutdoorDesignParams(BaseModel):
    """Key HVAC design parameters. Stored as a flat dict for the full 42-parameter set."""
    temper_win_air_ct_48h: float         # °C, winter heating 48h non-guarantee
    temper_win_air_ct_24h: float         # °C, winter AC 24h non-guarantee
    extra: dict = {}                     # remaining 40 parameters preserved as-is

class WeatherProfile(BaseModel):
    city: str
    station_id: int
    station_name: str
    distance_km: float
    monthly_normals: MonthlyNormals
    typical_year_288h: TypicalYearHourly | None   # None for 32 stations
    outdoor_design: OutdoorDesignParams

class EnergyPriceProfile(BaseModel):
    city: str
    electricity_tou_8760h: list[float] | None
    electricity_flat: float
    electricity_tou_ratio: float | None
    gas_price_CNY_per_MWh: float
    coal_price_CNY_per_MWh: float
    biomass_price_CNY_per_MWh: float | None
    source_note: str

class Demographics(BaseModel):
    city: str
    province: str
    population_total: int | None = None
    population_urban: int | None = None
    built_up_area_km2: float | None = None
    heating_area_10k_m2: float | None = None
    heating_area_residential_10k_m2: float | None = None
    heating_area_public_10k_m2: float | None = None
    gdp_per_capita_CNY: float | None = None
    population_density_per_km2: float | None = None
    heating_capacity_mw: float | None = None
    year_of_data: int = 2024
```

---

## 4. Random Generation Pipeline

### 4.0 Deterministic Seed

```python
seed = hash(city_name) % 2**32
rng = np.random.default_rng(seed)
```

### 4.1 Spatial Correlation via Landuse (NEW)

```python
# Step 1: assign era to each landuse polygon ONCE
for poly in landuse_polygons:
    poly.era = rng.choice(eras, p=era_fractions_by_climate_zone_and_type[climate_zone][poly.landuse_type])

# Step 2: spatial join — building inherits landuse era
# Use centroid within (not polygon within) — buildings may cross landuse boundaries
buildings['centroid'] = buildings.geometry.centroid
buildings = gpd.sjoin(buildings, landuse[['era', 'landuse_type']],
                       how='left', predicate='within')

# Step 3: within each landuse polygon, all buildings get same era
# Fallback: buildings outside any landuse → independent sampling
```

### 4.2 Tag Inference

| OSM tag | → building_type |
|---------|----------------|
| `building=apartments/residential/house/dormitory/terrace` | residential |
| `building=commercial/retail/office/hotel` | commercial |
| `building=industrial/warehouse/factory` | industrial |
| `building=school/university/hospital/public/government/civic` | public |
| `building=yes` or unknown | use landuse polygon type if building is inside one; otherwise weighted random by CNKI land-use proportions |
| Hint tags: `amenity=school` → public, `shop=*` → commercial | (checked before landuse/CNKI fallback) |

**Precedence**: OSM explicit tag > OSM hint tags > landuse polygon type > CNKI random

### 4.3 Floor Estimation

Priority: OSM `building:levels` > OSM `height` > CNKI floor-area-ratio × Poisson

```python
if osm_tag("building:levels"):
    n_floors = int(osm_tag("building:levels"))
elif osm_tag("height"):
    n_floors = max(1, round(float(osm_tag("height")) / 3.0))
else:
    far = cnki.total_floor_area / cnki.built_up_area
    coverage = 0.3  # typical Chinese city
    mean_floors = far / coverage
    n_floors = max(1, rng.poisson(mean_floors))

floor_area_m2 = footprint_area_m2 * n_floors * 0.8  # net-to-gross
```

### 4.4 Era Assignment

CNKI has construction-by-year → cumulative distribution. Fallback: national table by climate zone × building type.

| Climate Zone | Type | pre-1980 | 1980-2000 | 2001-2015 | post-2015 |
|-------------|------|----------|-----------|-----------|-----------|
| Severe Cold (1) | Residential | 0.10 | 0.35 | 0.40 | 0.15 |
| Cold (2) | Residential | 0.08 | 0.30 | 0.42 | 0.20 |
| HSCW (3) | All | 0.05 | 0.25 | 0.45 | 0.25 |

### 4.5 Envelope Parameters

Pure lookup from GB 50736 table (era × type × climate_zone) + ±10% uniform noise:

```python
base = GB50736[climate_zone][era][building_type]
building.U_wall = base.U_wall * rng.uniform(0.90, 1.10)
building.U_roof = base.U_roof * rng.uniform(0.90, 1.10)
building.SHGC   = max(0.1, min(0.9, base.SHGC * rng.uniform(0.90, 1.10)))
building.ACH    = max(0.1, min(3.0, base.ACH  * rng.uniform(0.90, 1.10)))
```

### 4.6 Synthetic Infill

When OSM building count << CNKI estimate:

```python
shortfall = max(0, estimated_n_buildings - n_osm_buildings)
# Generate centroid-only synthetic buildings:
#   1. Compute built-up area convex hull from existing OSM building centroids
#   2. Uniform-random sample points within that hull
#   3. Assign type/era/floors/U-values same as regular pipeline
#   4. osm_id = None, geometry = None (centroid-only)
#   5. Flag in validation: "Synthetic buildings: {n}"
# estimated_n_buildings = cnki.total_floor_area / city_avg_building_area
#   where city_avg_building_area defaults to 2000 m² (mid-rise Chinese avg)
```

---

## 5. Weather Mapping

Haversine distance, province-filtered:

1. Try exact match on city name (strip "市"/"县" suffix, try both)
2. Same-province stations within 200 km → nearest by haversine
3. No same-province → nation-wide nearest
4. If station missing `typical_year` → use it for monthly/outdoor, set `typical_year_288h = None`

City name normalisation: strip "市", "县", "区" suffixes and whitespace before comparison.
xauat.db uses bare names (e.g., "西安"); CNKI uses suffixed names (e.g., "西安市").

---

## 6. Energy Price Derivation

### TOU Electricity

```python
flat_price = PROVINCIAL_FLAT_PRICES.get(province, 650)  # CNY/MWh
tou_ratio = PROVINCIAL_TOU_RATIOS.get(province, 1.5)

# Standard Chinese TOU periods:
#   Sharp peak: 10-12, 14-17 (peak_mult)
#   Peak:       8-10, 12-14, 17-19 (peak_mult)
#   Flat:       6-8, 19-22 (1.0)
#   Valley:     22-6 (valley_mult = 0.5)

# Solve for base and peak_mult:
#   revenue-neutral: mean(8760h prices) = flat_price
#   tou_ratio = peak_mult / valley_mult
```

### Gas / Coal / Biomass

Priority: CNKI city-level → provincial benchmark → national average.
Unit conversion when needed (CNY/m³ → CNY/MWh, assuming 10.0 kWh/m³ LHV for natural gas).

Provincial price tables in `composer/constants.py` to be populated during implementation
from CABR platform fixtures and provincial DRC catalogs.  Default fallbacks:
- Gas: 356 CNY/MWh (national C&I average)
- Coal: 138 CNY/MWh (national thermal coal average)
- Biomass: None (disable biomass if no provincial data)

---

## 7. Validation

### Pre-generation (in demography.py)

- NULL CNKI value → provincial average → KNN (3 nearest cities by population) → national average
- Always record fallback path in `source_note`

### Post-generation (in validation.py)

| Check | Threshold | Action |
|-------|-----------|--------|
| Total heated floor area vs CNKI | ±30% | Warn |
| Building type fraction vs CNKI land-use | ±15pp | Warn |
| Mean U_wall per type in GB 50736 range | outside range | Warn |
| n_floors ∈ [1, 50] | outside | Warn |
| All U-values ∈ [0.10, 3.00] | outside | Error (data corruption) |

Warnings go to `validation_warnings` in meta.json. Pipeline never aborts — config layer decides.

---

## 8. Dependency Rules (Final)

```
composer/ ──imports──→ contracts/physical.py  (pure Pydantic)
composer/ ──imports──→ geopandas, shapely, pyproj, numpy, scipy, sklearn
composer/ ──READS───→ data/osm/{city}.osm.pbf
composer/ ──READS───→ data/processed/buildingdata-xauat.db
composer/ ──READS───→ data/processed/statistical-data-cnki.db
composer/ ──WRITES──→ data/composed/{city}/{city}.gpkg
composer/ ──WRITES──→ data/composed/{city}/{city}_meta.json

composer/ ──DOES NOT IMPORT──→ thermanexus/  (any sub-package)
composer/ ──DOES NOT IMPORT──→ thermasim/
composer/ ──DOES NOT IMPORT──→ forge/
```

### Schema Sync Strategy

`composer/types.py` and `contracts/physical.py` define structurally identical dataclasses.
They stay in sync by convention:
- `contracts/physical.py` is the **authoritative** definition — consumed by config layer
- `composer/types.py` re-exports from `contracts/physical.py` for the dataclass types
  that have no Pydantic dependencies (BuildingRecord, RoadSegmentRecord, LandUseRecord)
- The Pydantic aggregate types (WeatherProfile, EnergyPriceProfile, Demographics)
  are imported by composer directly from `contracts/physical.py`

```python
# composer/types.py
from contracts.physical import (BuildingRecord, RoadSegmentRecord,
                                 LandUseRecord, WeatherProfile,
                                 EnergyPriceProfile, Demographics)
__all__ = ["BuildingRecord", ...]
```

No double-maintenance — composer's `types.py` is a thin re-export of `contracts/physical.py`.

---

## 9. Success Criteria

### osm_reader
- All 7 city PBFs parse without error, produce non-empty GeoDataFrames
- Building count for 西安 in [80000, 200000]
- Road network has ≥3 distinct highway_type values per city

### building_factory
- Building type fractions within ±20pp of CNKI proportions
- Total heated floor area within ±30% of CNKI for cities with P0 coverage
- All U-values in [0.10, 3.00] W/(m²·K)
- Mean n_floors ≥ 1.5 for population density > 5000/km²

### weather_mapper
- All 7 cities find station within 200 km, OR distance recorded + typical_year=None
- Monthly temperature has exactly 12 elements, all in [-40, +40] °C

### price_deriver
- TOU array has exactly 8760 elements, all > 0
- Revenue-neutral check: abs(mean(TOU) - flat_price) / flat_price < 0.001

### demography
- All 24 P0 fields populated for ≥5 of 7 cities
- population_total > 0 for all 7 cities (via provincial fallback)

### validation
- Discrepancy flag fires when generated total deviates >30% from CNKI
- No city has n_floors=None on >50% of buildings when CNKI FAR data exists

### gpkg_writer
- Output readable by `geopandas.read_file()` with exactly 3 layers
- Round-trip: written buildings match source within float64 tolerance
- File size < 500 MB for 西安
