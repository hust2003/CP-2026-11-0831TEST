# Composer Implementation Plan

**Date**: 2026-07-16
**Based on**: [composer-design.md](../../superpowers/specs/2026-07-16-composer-design.md)
**Strategy**: TDD — each phase: write tests → implement → verify

---

## Phase 0: Schema Foundation

**Files**: `contracts/physical.py`, `composer/types.py`, `composer/constants.py`

### 0.1 contracts/physical.py
Pydantic models + dataclasses as described in design §3. Pure type definitions, no logic.

### 0.2 composer/types.py
Thin re-export of `contracts/physical.py` — all dataclass and Pydantic types.
No independent definitions; `contracts/physical.py` is the single source of truth.

### 0.3 composer/constants.py
Lookup tables as module-level dicts:

```
OSM_TAG_TO_BUILDING_TYPE:  "apartments" → "residential", ...
ERA_DEFAULTS:  (climate_zone, building_type) → {era: probability}
GB50736_TABLE:  (climate_zone, era, building_type) → {U_wall, U_roof, SHGC, ACH}
PROVINCIAL_TOU_RATIOS:  province_name → float  (to be populated from DRC catalogs)
PROVINCIAL_FLAT_PRICES:  province_name → float (CNY/MWh)
```

Default fallbacks for unimplemented provinces:
- Gas: 356 CNY/MWh, Coal: 138 CNY/MWh, Biomass: None
- TOU ratio: 1.5, Flat electricity: 650 CNY/MWh
- TOU period structure: sharp_peak (10-12,14-17) × peak_mult; peak (8-10,12-14,17-19) × peak_mult; flat (6-8,19-22) × 1.0; valley (22-6) × 0.5

**Verify**: `python -c "from composer.constants import *"` — all tables load without error, U-values ∈ [0.05, 5.0], era probabilities sum to 1.0

---

## Phase 1: External Data Readers

**Dependencies**: Phase 0

### 1.1 composer/osm_reader.py

```python
def read_city(pbf_path: str) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """
    Returns (buildings, roads, landuse).
    buildings: Polygon GeoDataFrame, all columns from OSM tags preserved
    roads:     LineString GeoDataFrame, highway=* ways only
    landuse:   Polygon GeoDataFrame, landuse=* ways/relations
    """
```

Uses `osmium.SimpleHandler` (same pattern as `scripts/viz_city.py`). Collects node coords, resolves ways to WKT geometries.

**Edge cases**:
- Invalid geometry → `shapely.make_valid()`, skip if still broken
- Empty city (no buildings) → return empty GeoDataFrame with correct columns

### 1.2 composer/demography.py

```python
def extract_demographics(city: str, cnki_db_path: str) -> Demographics:
    """
    Query CNKI v_values view for P0 indicators.
    Fallback chain: city → province → national.
    """
```

- Read P0 indicators from `v_values` where `region LIKE '%{city}%'`
- For each NULL: try same-province cities → national average
- Record fallback path per field

### 1.3 composer/weather_mapper.py

```python
def find_station(city: str, lon: float, lat: float, xauat_db_path: str) -> WeatherProfile:
    """
    1. Normalise city name: strip "市"/"县"/"区" suffixes, strip whitespace
    2. Exact match on normalised name → return
    3. Same-province, haversine < 200km → nearest
    4. Nation-wide → nearest
    """
```

City name normalisation is needed because xauat.db uses bare names (e.g. "西安")
while CNKI uses suffixed names (e.g. "西安市").

Haversine in pure Python (no extra deps). JSON blob deserialization matches xauat.db README format.

**Verify for Phase 1**:
- `osm_reader.read_city("data/osm/xian.osm.pbf")` → 3 GeoDataFrames, buildings > 80K rows
- `demography.extract_demographics("西安", ...)` → Demographics with all fields, at least province-level data
- `weather_mapper.find_station("西安", 108.94, 34.26, ...)` → station_id integer, typical_year_288h not None (西安 has data)

---

## Phase 2: Building Factory

**Dependencies**: Phase 1 (osm_reader output, demography output, constants)

### 2.1 composer/building_factory.py

Pipeline inside `generate_buildings(buildings_gdf, landuse_gdf, demog, rng) → gpd.GeoDataFrame`:

```
Step 1: ERA_BY_LANDUSE
  landuse rows → assign era via weighted random
    (keyed by climate_zone × landuse_type from ERA_DEFAULTS)
  gpd.sjoin: building centroid within landuse polygon
    (use centroid not polygon — buildings may cross boundaries)
  buildings outside all landuse → independent random assignment

Step 2: TAG_INFERENCE
  precedence: OSM explicit tag > OSM hint tags > landuse polygon type > CNKI random
  for each building:
    if OSM building tag in DIRECT_MAP → assign type
    elif hint tags (amenity=school→public, shop/office→commercial) → infer type
    elif building is inside landuse polygon → inherit landuse_type
    else → weighted random using demog land-use proportions

Step 3: FLOOR_ESTIMATION
  for each building:
    if OSM has building:levels → use it
    elif OSM has height → height / 3.0
    else → Poisson(mean = cnki.FAR / coverage_ratio)
    floor_area = footprint × n_floors × 0.8
  coverage_ratio defaults to 0.3 (typical Chinese city)

Step 4: ENVELOPE_LOOKUP
  for each building:
    base = GB50736[climate_zone][era][building_type]
    apply ±10% uniform noise
    clamp SHGC to [0.1, 0.9], ACH to [0.1, 3.0]

Step 5: SYNTHETIC_INFILL (if needed)
  estimated_n = cnki.total_floor_area / city_avg_building_area
    (city_avg_building_area defaults to 2000 m² for mid-rise Chinese avg)
  shortfall = max(0, estimated_n - n_osm_buildings)
  if shortfall > 0:
    compute built-up area convex hull from existing OSM building centroids
    uniform-random sample points within that hull
    generate centroid-only buildings (osm_id = None, geometry = None)
    assign type/era/floors/U-values same as Steps 1-4
```

**Verify**:
- Type fractions within ±20pp of CNKI for 西安 (best OSM coverage)
- All U_wall ∈ [0.10, 3.00]
- Spatial correlation: buildings in same landuse polygon share same era
- Seed reproducibility: same city + same seed → identical output

---

## Phase 3: Price Deriver

**Dependencies**: Phase 1.2 (demography for province)

### 3.1 composer/price_deriver.py

```python
def derive_prices(city: str, province: str, demog: Demographics) -> EnergyPriceProfile:
    # Electricity TOU 8760h
    flat_price = PROVINCIAL_FLAT_PRICES.get(province, NATIONAL_FLAT)
    tou_ratio = PROVINCIAL_TOU_RATIOS.get(province, 1.5)
    # Solve: base × Σ(hours_in_period × multiplier) / 8760 = flat_price
    #   given peak_mult / valley_mult = tou_ratio, valley_mult = 0.5

    # Gas: city CNKI → provincial benchmark → national (356 CNY/MWh)
    # Coal: provincial benchmark → national (138 CNY/MWh)
    # Biomass: provincial → None (disable tech)
    # Unit conversion: CNY/m³ → CNY/MWh uses 10.0 kWh/m³ LHV for gas
```

**Verify**:
- 8760h TOU array length == 8760, all values > 0
- abs(mean(TOU) - flat_price) / flat_price < 0.001 (revenue-neutral)

---

## Phase 4: Output Writers

**Dependencies**: Phase 1, 2, 3

### 4.1 composer/gpkg_writer.py

```python
def write_spatial(out_dir: str, city: str, buildings, roads, landuse) -> Path:
    """
    Write 3 layers to {out_dir}/{city}/{city}.gpkg.
    No JSON blobs — weather/prices go to meta.json.
    """
```

### 4.2 composer/meta_writer.py

```python
def write_meta(out_dir: str, city: str, weather, prices, demog, warnings) -> Path:
    """
    Write {out_dir}/{city}/{city}_meta.json.
    Pydantic model_dump_json(indent=2).
    """
```

**Verify**:
- gpkg readable by `geopandas.read_file(path, layer="buildings")`
- Round-trip: written buildings match source within float64 tolerance
- meta.json parses back to `WeatherProfile`, `EnergyPriceProfile`, `Demographics`

---

## Phase 5: Validation

**Dependencies**: Phase 2 (building output), Phase 1.2 (demography for targets)

### 5.1 composer/validation.py

```python
def validate(buildings, demog) -> list[str]:
    """
    Run sanity checks. Returns list of warning strings.
    Never raises — all issues are warnings.
    """
```

Checks (each returns None or warning string):
- `_check_total_area`: sum(floor_area) vs CNKI heating_area → ±30%
- `_check_type_fractions`: generated vs CNKI land-use → ±15pp
- `_check_u_values`: mean per type in GB 50736 range
- `_check_floor_count`: n_floors ∈ [1, 50] (lower bound redundant in practice — factory clamps ≥1 — but catches data corruption)
- `_check_era_empty`: no era bin that CNKI expects >10% is empty

**Verify**:
- Artificially set all n_floors=1 → validation warns about floor count
- Artificially set total floor area to 0 → validation warns about total area
- Normal 西安 data → few or no warnings (good CNKI coverage)

---

## Phase 6: Pipeline & CLI

**Dependencies**: All phases above

### 6.1 composer/pipeline.py

```python
def compose_city(city: str, *, seed: int = None, out_dir: str = "data/composed") -> list[str]:
    """
    Full pipeline for one city. Returns list of warning strings.

    Steps:
      osm = osm_reader.read_city(pbf_path)
      demog = demography.extract_demographics(city, cnki_db)
      weather = weather_mapper.find_station(city, lon, lat, xauat_db)
      prices = price_deriver.derive_prices(city, province, demog)
      buildings = building_factory.generate(osm, demog, weather.climate_zone, rng)
      warnings = validation.validate(buildings, demog)
      gpkg_writer.write(out_dir, city, buildings, osm.roads, osm.landuse)
      meta_writer.write(out_dir, city, weather, prices, demog, warnings)
      return warnings
    """
```

### 6.2 composer/cli.py

```python
# argparse: composer compose CITY [--seed N] [--out-dir DIR]
# Calls pipeline.compose_city(), prints summary
```

**Verify**:
- `composer compose 西安` → exits 0, produces `data/composed/西安/西安.gpkg` + `_meta.json`
- `composer compose 酒泉` → exits 0, synthetic infill triggered (only 953 OSM buildings)
- Same city × same seed → identical output files (compare hashes)

---

## Phase 7: End-to-End — All 7 Cities

**Verify**:
- All 7 cities run without error
- Per-city runtime < 60 seconds
- Each `{city}_meta.json` has `composer_version` and `composed_at` populated
- Summary: total buildings across all cities × floor area ≈ order-of-magnitude reasonable

---

## Implementation Order by Dependency

```
Phase 0  (contracts + types + constants)     ← 0 deps
Phase 1  (osm_reader, demography, weather)   ← Phase 0
Phase 2  (building_factory)                  ← Phase 1
Phase 3  (price_deriver)                     ← Phase 1.2
Phase 4  (gpkg_writer, meta_writer)           ← Phase 1, 2, 3
Phase 5  (validation)                        ← Phase 2
Phase 6  (pipeline, cli)                     ← Phase 4, 5
Phase 7  (7-city run)                        ← Phase 6
```

Phases 1.1/1.2/1.3 and 3 are independent of each other and can be parallelized.
