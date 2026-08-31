# Procedural City Generation — Stages 5-6 Design Spec

**Date**: 2026-08-25
**Status**: Draft — ready for user review
**Author**: Claude Code
**Scope**: Replace `composer/virtual_city.py` building stock with CGA Shape-style procedural placement (Stage 5) + optional SLEUTH urban growth (Stage 6).
**Supersedes**: `2026-07-28-virtual-city-design.md` §5.1 (Neyman-Thomas simple rectangles).

---

## Table of Contents

1. [Context & Inputs](#1-context--inputs)
2. [Stage 5: Building Placement (CGA Shape)](#2-stage-5-building-placement-cga-shape)
   - 2.1 [CGA Shape Fundamentals](#21-cga-shape-fundamentals)
   - 2.2 [Building Generation Pipeline](#22-building-generation-pipeline)
   - 2.3 [Terrain Adaptation](#23-terrain-adaptation)
   - 2.4 [Output Format](#24-output-format)
   - 2.5 [Integration with building_factory.py](#25-integration-with-building_factorypy)
   - 2.6 [Parameters](#26-parameters)
3. [Stage 6: Urban Growth Simulation (SLEUTH CA)](#3-stage-6-urban-growth-simulation-sleuth-ca)
   - 3.1 [SLEUTH Cellular Automata](#31-sleuth-cellular-automata)
   - 3.2 [Transition Probability Formula](#32-transition-probability-formula)
   - 3.3 [Time-stepped Simulation](#33-time-stepped-simulation)
   - 3.4 [Self-modification](#34-self-modification)
   - 3.5 [Parameters](#35-parameters)
4. [Implementation Architecture](#4-implementation-architecture)
5. [Pseudocode](#5-pseudocode)
6. [Parameter Tables (Authoritative)](#6-parameter-tables-authoritative)
7. [References](#7-references)

---

## 1. Context & Inputs

The procedural city pipeline generates synthetic virtual cities **without real GIS data**. Stages 1-4 (defined elsewhere) produce:

| Stage | Output | Type |
|-------|--------|------|
| 1 | `heightmap` | `np.ndarray[H,W]` — elevation [m] |
| 1 | `river_mask` | `np.ndarray[H,W]` bool — water cells |
| 1 | `slope_map` | `np.ndarray[H,W]` — slope angle [°] |
| 2 | `buildability_mask` | `np.ndarray[H,W]` bool — 1 = can build |
| 3 | `road_graph` | `nx.Graph` + `road_edges_gdf` (LineString) |
| 4 | `land_use_raster` | `np.ndarray[H,W]` int — see `LAND_USE_MAP` below |

**Land-use int → building_type string mapping** (`LAND_USE_MAP` — used wherever `land_use_raster` values become `building_type` strings):

| int value | `building_type` str | meaning |
|:---------:|---------------------|---------|
| 0 | `"residential"` | residential |
| 1 | `"commercial"` | commercial |
| 2 | `"industrial"` | industrial |
| 3 | `"public"` | public |
| 255 | *nodata* | excluded from placement (skip cell) |

> `building_factory._types = ["residential", "commercial", "industrial", "public"]` expects strings. The raw `land_use_raster` int8 values MUST be mapped through `LAND_USE_MAP` before assignment to `building_type`. Passing the raw integer (0–3) would produce an invalid `building_type` and fail downstream envelope lookup.

**Stage 5 consumes**: all of the above + `VirtualCityConfig`.
**Stage 5 produces**: `buildings_raw` GeoDataFrame — the same schema that `building_factory.py:generate_buildings()` expects via the `pre_sampled_types` virtual-city path.

**Stage 6 (optional)** consumes: `buildability_mask`, `road_graph`, `land_use_raster` + seed-year land use.
**Stage 6 produces**: time-series of urbanized-cell masks → feeds back into Stage 5 as a *growth-constrained* building density field.

> **Backward compatibility**: The output `buildings_raw` is **schema-identical** to the current `virtual_city.py` output. `compose_city(virtual=data)` runs unchanged. The improvement is *geometric realism* (parcel-aligned, terrain-adapted footprints) and *semantic richness* (floor count, height, roof type, glazing ratio) that maps onto the 24 Tier-1 thermal columns.

---

## 2. Stage 5: Building Placement (CGA Shape)

### 2.1 CGA Shape Fundamentals

CGA Shape (Müller et al. 2006, SIGGRAPH) is a procedural grammar for architecture. A **Shape** is a tuple `(scope, geometry)` where:

- **scope**: a local coordinate frame (origin + x-axis + y-axis) that anchors the shape in world space.
- **geometry**: a list of polygons/boxes referenced to the scope's local frame.

The grammar operates by **derivation**: start with an axiom (a lot shape), apply production rules iteratively until terminal shapes (buildings with roofs, windows, etc.) remain.

**Core operations** (our subset):

| Operation | Signature | Effect |
|-----------|-----------|--------|
| **Split** | `Split(scope, axis, ratios[], sizes[], operation)` | Subdivides scope along axis into child scopes. Ratios define relative proportions; sizes define absolute min/max. |
| **Repeat-Split** | `Repeat(scope, axis, size, operation)` | Tile scope along axis at fixed size until exhausted. |
| **Component split** | `ComponentSplit(scope, front, side, top, bottom)` | Decomposes a box into its 6 faces (we use front/back/side = façade, top = roof, bottom = foundation). |
| **Insert/Substitute** | `Insert(scope, model)` / `Substitute(scope, shape)` | Replaces scope with an external model or another shape (e.g., insert window into wall). |
| **Snap/Align** | `Snap(scope, target_edge, mode)` | Aligns scope's edge to a target (e.g., snap building front to road centerline). |

> **Why CGA Shape over simple rectangles?** Current `_generate_footprint_polygon` produces random rectangles with uniform rotation. Real cities exhibit: (a) parcel-aligned buildings (most faces parallel to a street), (b) floor-band repetition, (c) setbacks for towers, (d) roof-type variety. CGA Split/Repeat-Split/Component-split produces these *by construction* from a compact rule set.

### 2.2 Building Generation Pipeline

The pipeline is a **derivation tree** per building:

```
Lot (parcel polygon)
  └─ Split("vertical", ratios=[1.0])  → extrude to box (footprint × height)
       └─ ComponentSplit(front, side, top, bottom)
            ├─ front/side → Repeat-Split("horizontal", floor_height) → floor bands
            │    └─ each floor band → Split("vertical", [0.3, 0.4, 0.3]) → window + wall + window
            │         └─ window → Insert("window", glazing_ratio)
            ├─ top → Substitute("roof", roof_type)
            └─ bottom → foundation (stepped if slope > threshold)
```

**Algorithm 5.1 — Single-building derivation** (per building `i`):

```
Input:  parcel_i (Polygon in UTM coords), style_i (dict), terrain_i (dict)
Output: building record with geometry + derived attributes

1. EXTRUDE footprint → box:
   a. base_footprint = parcel_i (or offset by setback)
   b. height = sample_height(style_i, terrain_i)        // §2.6 Table H
   c. floor_count = ceil(height / style_i.floor_height)
   d. floor_height = height / floor_count               // exact divisible

2. SPLIT into floor bands:
   a. For each floor f ∈ [0, floor_count):
      band_f = base_footprint extruded to [f·floor_height, (f+1)·floor_height]
      b. For each face ∈ {front, back, left, right}:
         i. Classify face by road proximity → "street_facing" or "courtyard"
         ii. wwr = sample_wwr(style_i, face_type, floor_f)   // window-to-wall ratio
         iii. Split face into wall/window bands per wwr

3. GENERATE roof:
   a. roof_type = sample_roof_type(style_i, height, land_use)   // §2.6 Table D
   b. Apply roof geometry: flat / gable / hip / setback_tower
   c. If roof_type == "setback_tower": apply upper-floor setback (§2.6 Table E)

4. GENERATE foundation (terrain adaptation, §2.3):
   a. Query slope_map under footprint centroid → slope_angle
   b. If slope_angle > slope_threshold (§2.6 Table J):
      i. Generate stepped foundation: 1 step per `step_height` (default 1.5 m) of elevation change
      ii. Align longest building edge to contour (minimize cut/fill)

5. ASSEMBLE output record:
   a. geometry = base_footprint (2D Polygon, EPSG:4326) — 3D info stored as attributes
   b. centroid = footprint.centroid → (lon, lat)
   c. footprint_area_m2 = geodesic area of footprint
   d. derived: floor_count, height, roof_type, glazing_ratio, has_street_front
```

**Style table** (`StyleTable` — see §2.6 Table A for full parameter set):

```python
@dataclass
class StyleTable:
    """Per-land-use style parameters driving CGA derivation.

    Encapsulates all tunable aesthetic/geometric parameters keyed by
    land-use category. Sampled once per city, applied to all buildings.
    """
    # Floor height distribution [m] — keyed by land_use
    floor_height_mean: dict[str, float]   # res: 2.8, com: 3.5, ind: 4.0, pub: 3.2
    floor_height_std:  dict[str, float]   # ~0.15×mean

    # Setback [m] — distance from parcel edge to building face
    setback_front_m: float                # street-facing setback
    setback_side_m: float                # side/rear setback
    setback_std_m: float                # per-building variation

    # Roof type probabilities — P(roof | land_use, height_bucket)
    roof_probs: dict[str, dict[str, float]]  # {land_use: {flat: _, gable: _, hip: _, tower: _}}

    # Window-to-wall ratio — by face_type × land_use
    wwr_street: dict[str, float]       # street-facing façade WWR
    wwr_courtyard: dict[str, float]     # courtyard-facing façade WWR
    wwr_std: float                     # per-building variation

    # Material palette (for future rendering, not thermal)
    facade_color_palette: dict[str, list[tuple[int, int, int]]]
    roof_color_palette:  dict[str, list[tuple[int, int, int]]]

    # Height distribution by land_use × city_tier — truncated lognormal
    height_lognormal: dict[str, tuple[float, float]]  # (mu, sigma) per land_use
    height_max_m: dict[str, float]                   # absolute cap per type

    # Era distribution — P(era | land_use)
    era_probs: dict[str, dict[str, float]]           # {land_use: {pre-1980: _, 1980-2000: _, post-2000: _}}
```

**Style-sampling helpers** (used by Algorithm 5.1):

```python
def sample_era(
    style: StyleTable,
    building_type: str,            # "residential" | "commercial" | "industrial" | "public"
    rng: np.random.Generator,
) -> str:                          # "pre-1980" | "1980-2000" | "post-2000"
    """Sample building era from P(era | building_type)."""
```


### 2.3 Terrain Adaptation

Buildings adapt to slope via **stepped foundations** and **contour alignment**:

**Algorithm 5.2 — Terrain adaptation**:

```
Input: footprint (Polygon UTM), slope_map, heightmap, config
Output: adapted footprint + foundation metadata

1. Sample slope_angle = slope_map[centroid]  (bilinear interpolation)
2. Sample elevation_range = max(heightmap[footprint]) − min(heightmap[footprint])
3. IF slope_angle > slope_threshold (default 8°):
   a. n_steps = ceil(elevation_range / step_height)   // step_height default 1.5 m
   b. foundation_type = "stepped"
   c. Align building's longest edge to elevation contour:
      - Compute footprint edge lengths
      - Rotate building so longest edge ∝ contour lines
        (derived from gradient of heightmap)
   d. foundation_volume_m3 ≈ footprint_area × elevation_range / 2  (for cost/reporting)
4. ELSE:
   a. foundation_type = "slab"
   b. n_steps = 0
5. Water avoidance: IF footprint ∩ river_mask (dilated by min_river_distance):
   a. Reject footprint → resample location (§2.6 Algorithm 5.3 step 6)
```

**Road alignment**: Buildings align to nearest road edge:

```
1. Find nearest road segment within `road_snap_radius` (default 80 m) via cKDTree on road edge midpoints
2. IF found:
   a. Compute perpendicular distance from footprint centroid to road centerline
   b. Snap building front face to road-facing orientation (rotate to align)
   c. Set `setback_front_m` = max(setback_front_m, distance_to_road − road_half_width)
   d. Tag face as "street_facing" → drives higher WWR (§2.6 Table C)
```

### 2.4 Output Format

`buildings_raw` GeoDataFrame — **schema-identical** to current `virtual_city.py` output, with **extra derived columns** that map onto Tier-1 thermal params:

| Column | dtype | Source | Maps to Tier-1 |
|--------|-------|--------|----------------|
| `building_id` | int | sequential | — |
| `building_type` | str | land_use raster + mix | `building_type` |
| `geometry` | Polygon (EPSG:4326) | CGA extruded footprint | — |
| `centroid_lon` | float | geometry.centroid.x | `centroid_lon` |
| `centroid_lat` | float | geometry.centroid.y | `centroid_lat` |
| `footprint_area_m2` | float | geodesic area | `footprint_area_m2` |
| `building` | bool | always True | — |
| **↓ NEW derived columns ↓** | | | |
| `floor_count` | int | CGA split count | → `n_floors` (Step 3) |
| `height_m` | float | floor_count × floor_height | → `height_m` (Step 3) |
| `roof_type` | str | CGA roof substitution | → future `roof_type` (Tier-2) |
| `glazing_ratio` | float | area-weighted WWR | → `SHGC` modifier (Step 4) |
| `foundation_type` | str | terrain adapt | → future `foundation_type` |
| `n_floors` | int | = floor_count (alias) | → `n_floors` (Step 3) |
| `street_facing` | bool | road snap | → `WWR` selector |
| `era` | str | procedural (era distribution × zone) | → `era` (envelope Tier-1) |

> **Critical**: `building_factory.py` Step 3 reads `n_floors` from input if `using_gba=True`. Virtual path (`pre_sampled_types != None`) falls through to `_estimate_n_floors()`. The new columns `floor_count` / `height_m` / `n_floors` are carried forward into the `building_factory()` input and, **if present in the input GeoDataFrame**, are used by Step 3's `row.get("n_floors")` path — giving Stage 5's CGA-derived values precedence over Poisson fallback (§2.5).

### 2.5 Integration with building_factory.py

The mapping from Stage 5 derived attributes to `building_factory.py`'s 24 Tier-1 columns:

| Stage 5 output | → building_factory input | → Tier-1 column | Mechanism |
|----------------|---------------------------|-----------------|-----------|
| `building_type` | `pre_sampled_types[i]` | `building_type` | Direct (skips tag inference) |
| `n_floors` / `floor_count` | input GDF column | `n_floors` | Step 3 reads `row.get("n_floors")` |
| `height_m` | input GDF column | `height_m` | Carried forward (GBA path) |
| `glazing_ratio` | — | `SHGC` (modifier) | **Proposed extension**: `building_factory` Step 4 multiplies base SHGC by `0.7 + 0.3×glazing_ratio` (NOT yet implemented; flagged `EXT` in code) |
| `roof_type` | — | future `roof_type` | Tier-2 placeholder (post-2015) |
| `footprint_area_m2` | input GDF column | `footprint_area_m2` | Direct |
| `street_facing` | — | `WWR` → `SHGC` | **Proposed extension**: Step 4b WWR-scaled SHGC (NOT yet implemented; flagged `EXT`) |
| `era` | input GDF column | `era` | Direct (carried into envelope lookup) |

**What comes from `VirtualCityConfig` vs. procedurally generated**:

| Parameter | Source | Rationale |
|-----------|--------|-----------|
| `building_type` | config `building_type_mix` + land_use raster | Downstream optimization needs configured type mix |
| `climate_zone` | config | Drives GB 50736 envelope lookup (thermal correctness) |
| `floor_count` | **procedural** (CGA height ÷ floor_height) | Geometric realism |
| `height_m` | **procedural** (floor_count × floor_height) | Geometric realism |
| `roof_type` | **procedural** (style table × land_use) | Visual realism |
| `glazing_ratio` | **procedural** (style table × face_type) | Thermal realism (SHGC modifier) |
| `footprint_area_m2` | **procedural** (parcel subdivision) | Urban form realism |
| `era` | **procedural** (era distribution × zone) | Spatial correlation (via land_use polygons) |

### 2.6 Parameters

**Table A — `StyleTable` per-land-use defaults** (NOT flat `ProceduralCityConfig` fields — these are the dict-typed fields of `StyleTable` in §2.2, keyed by `building_type` str. `ProceduralCityConfig` holds only the global scalar controls in Table G; per-land-use variation lives here and is loaded from the `style:` YAML block via `StyleTable.from_config()`).

| Parameter | residential | commercial | industrial | public | type | range |
|-----------|:-----------:|:----------:|:----------:|:------:|------|-------|
| `floor_height_mean` | 2.8 | 3.5 | 4.0 | 3.2 | float [2.0, 6.0] | m |
| `floor_height_std` | 0.3 | 0.5 | 0.8 | 0.4 | float [0.0, 1.0] | m |
| `setback_front_m` | 3.0 | 5.0 | 4.0 | 6.0 | float [0.0, 20.0] | m |
| `setback_side_m` | 1.5 | 2.0 | 3.0 | 2.5 | float [0.0, 10.0] | m |
| `setback_std_m` | 1.0 | 1.5 | 2.0 | 1.5 | float [0.0, 5.0] | m |
| `wwr_street` | 0.35 | 0.55 | 0.30 | 0.45 | float [0.1, 0.9] | ratio |
| `wwr_courtyard` | 0.20 | 0.35 | 0.15 | 0.25 | float [0.05, 0.7] | ratio |
| `wwr_std` | 0.05 | 0.08 | 0.04 | 0.06 | float [0.0, 0.2] | ratio |
| `slope_threshold` | 8° | 8° | 6° | 8° | float [0°, 30°] | degrees |
| `step_height` | 1.5 | 1.5 | 2.0 | 1.5 | float [0.5, 3.0] | m |
| `road_snap_radius` | 80 | 80 | 120 | 80 | float [0, 500] | m |
| `min_river_distance` | 30 | 30 | 50 | 30 | float [0, 200] | m |

**Table B — Height distribution** (truncated lognormal, `μ, σ` of underlying normal):

| land_use | tiny | small | medium | large | xlarge |
|---------|:----:|:-----:|:------:|:-----:|:------:|
| residential | (3.0, 0.4) | (3.2, 0.5) | (3.4, 0.5) | (3.5, 0.6) | (3.6, 0.6) |
| commercial | (3.5, 0.5) | (3.8, 0.6) | (4.0, 0.7) | (4.2, 0.7) | (4.4, 0.8) |
| industrial | (2.5, 0.3) | (2.8, 0.4) | (3.0, 0.4) | (3.2, 0.5) | (3.3, 0.5) |
| public | (3.2, 0.4) | (3.5, 0.5) | (3.8, 0.6) | (4.0, 0.6) | (4.1, 0.7) |

> **Note**: lognormal μ is over height-in-metres. Mean ≈ exp(μ + σ²/2). E.g., residential small: mean ≈ exp(3.2 + 0.125) ≈ 25.7 m ≈ 9 floors.

**Table C — Window-to-wall ratio by face_type** (multiplier on base WWR):

| face_type | multiplier | rationale |
|-----------|:---------:|----------|
| street_facing | 1.0 | full WWR from Table A |
| courtyard | 0.6 | less glazing on private sides |
| rear | 0.5 | service/minimal glazing |
| corner (street+court) | 0.8 | intermediate |

**Table D — Roof type probabilities** (conditioned on land_use × height_bucket):

| land_use | height_bucket | flat | gable | hip | setback_tower |
|---------|:---------------|:----:|:----:|:---:|:------------:|
| residential | < 12 m | 0.2 | 0.5 | 0.3 | 0.0 |
| residential | 12–30 m | 0.4 | 0.3 | 0.2 | 0.1 |
| residential | > 30 m | 0.6 | 0.1 | 0.1 | 0.2 |
| commercial | < 15 m | 0.7 | 0.1 | 0.2 | 0.0 |
| commercial | 15–50 m | 0.8 | 0.0 | 0.1 | 0.1 |
| commercial | > 50 m | 0.7 | 0.0 | 0.0 | 0.3 |
| industrial | any | 0.9 | 0.05 | 0.05 | 0.0 |
| public | < 15 m | 0.5 | 0.2 | 0.3 | 0.0 |
| public | 15–40 m | 0.6 | 0.1 | 0.2 | 0.1 |
| public | > 40 m | 0.5 | 0.0 | 0.2 | 0.3 |

**Table E — Setback tower parameters** (when roof_type == "setback_tower"):

| Parameter | Value | Type | Range |
|-----------|-------|------|-------|
| `setback_floors` | top 30% of floors | float (fraction) | [0.1, 0.5] |
| `setback_depth_m` | 4.0 | float | [2.0, 10.0] |
| `setback_height_trigger_m` | 25.0 | float | [15.0, 60.0] |

**Table F — Parcel subdivision**:

| Parameter | Value | Type | Range |
|-----------|-------|------|-------|
| `parcel_min_area_m2` | 150 | float | [50, 500] |
| `parcel_max_area_m2` | 2000 | float | [500, 10000] |
| `parcel_aspect_ratio_max` | 4.0 | float | [2.0, 8.0] |
| `parcel_subdivision_prob` | 0.3 | float | [0.0, 1.0] |
| `parcel_meridian` | "road-facing" | enum | {road-facing, contour, random} |

**Table G — Global CGA controls**:

| Parameter | Value | Type | Range |
|-----------|-------|------|-------|
| `max_floors` | 50 | int | [10, 100] |
| `min_floor_height_m` | 2.4 | float | [2.0, 3.0] |
| `max_floor_height_m` | 6.0 | float | [4.0, 8.0] |
| `height_noise_std_m` | 0.5 | float | [0.0, 2.0] |
| `footprint_jitter_pct` | 0.03 | float | [0.0, 0.1] |

**Table H — Height sampling** (Algorithm 5.1 step 1b):

```
height ~ LogNormal(μ=height_lognormal[land_use][0],
                    σ=height_lognormal[land_use][1])
height = clip(height, 2×floor_height, height_max_m[land_use])
height += Normal(0, height_noise_std_m)   // per-building micro-variation
```

**Table J — Terrain adaptation**:

| Parameter | Value | Type | Range |
|-----------|-------|------|-------|
| `slope_threshold_deg` | 8.0 | float | [3.0, 20.0] |
| `step_height_m` | 1.5 | float | [0.5, 3.0] |
| `max_steps` | 6 | int | [2, 12] |
| `contour_alignment_prob` | 0.7 | float | [0.0, 1.0] |

---

## 3. Stage 6: Urban Growth Simulation (SLEUTH CA)

> **Status**: Optional. Provides historical urban growth trajectories for scenarios that need *temporal* land-use evolution (e.g., phased investment, brownfield/greenfield analysis). Not required for baseline virtual cities.

### 3.1 SLEUTH Cellular Automata

SLEUTH (Clarke et al. 1997, 2007) is a **rural-urban conversion** cellular automata modeling four growth rules that drive urbanization from a seed:

| Rule | Name | Physics | Rate coeff. |
|------|------|---------|:-----------:|
| **R1** Spontaneous growth | Random rural cell becomes urban (new development) | `d` (diffusion) |
| **R2** New spreading center | Spontaneous growth begets a new urban center | `b` (breed) |
| **R3** Edge growth | Existing urban perimeter cells grow outward | `g` (spread) |
| **R4** Road-influenced growth | Road-adjacent cells pulled into urban fabric | `r` (road_gravity) |

Each growth rule fires per time-step (year) with a probability modulated by the **resistance layer** (slope, exclusion, road gravity).

### 3.2 Transition Probability Formula

The probability that a non-urban cell `(i, j)` becomes urban at time `t`:

```
P_ij(t) = SLOPE_PENALTY(θ_ij) × SPREADING_ij × EDGE_ij × ROAD_GRAVITY_ij × EXCLUSION_ij
```

> **Note**: `SLOPE_PENALTY` is a *resistance* factor in [0, 1], so it multiplies the product directly (not `1 +`). Flat terrain (θ→0) keeps full probability; steep terrain (θ→θ_max) drives probability to zero. The old `1 + SLOPE_PENALTY` form erroneously *doubled* probability on flat ground.

Where:

```
SLOPE_PENALTY(θ) = 1 − (θ / θ_max)^p_slope       # θ ∈ [0, 90°], θ_max=45°, p_slope=2
                                                # → 0 at θ=θ_max (full resistance), 1 at θ=0

SPREADING_ij = 1 − (1 − d)^(n_neighbors_urban / 8)    # Moore neighborhood
                                                # d = diffusion coefficient [0, 1]

EDGE_ij = 1 − (1 − g)^(n_edge_perimeter)              # g = spread coefficient [0, 1]
                                                # n_edge_perimeter = count of urban edge cells within 3×3 window

ROAD_GRAVITY_ij = tanh(Σ_routes exp(−dist_ij / L)) / tanh(1)   # L = road_gravity_length (decay distance in cells)
                                                # dist_ij = distance to nearest road cell (pixels)
                                                # summed over all road cells within road_gravity_radius window
                                                # tanh-normalized → [0, 1] (bounds the raw exp-sum)
                                                # NOTE: road_gravity coefficient r ∈ [0,1] is a *scaling* factor
                                                # applied to R4 growth — it is NOT the decay distance (fixes the
                                                # dimensional inconsistency of using a [0,1] coefficient as a
                                                # pixel-scale decay denominator)

EXCLUSION_ij = exclusion_mask[i, j]                 # exclusion_mask ∈ [0, 1]
                                                # 0 = fully excluded (water, parks), 1 = fully developable
                                                # (used directly — NOT 1 − mask — so developable cells
                                                # keep full probability)
```

**Self-modification** (SLEUTH's negative feedback): all four coefficients `d, b, g, r` adapt based on growth rate mismatch:

```
ramp = (actual_rate − modeled_rate) / modeled_rate
IF actual_growth_rate > modeled_growth_rate:
    d ← clip(d × (1 + ramp), 0, 1)                  # increase growth
    b ← clip(b × (1 + ramp), 0, 1)
    g ← clip(g × (1 + ramp), 0, 1)
    r ← clip(r × (1 + ramp), 0, 1)
ELSE IF actual_growth_rate < modeled_growth_rate:
    d ← clip(d × (1 − ramp), 0, 1)                  # decrease growth
    b ← clip(b × (1 − ramp), 0, 1)
    g ← clip(g × (1 − ramp), 0, 1)
    r ← clip(r × (1 − ramp), 0, 1)
```

> For **synthetic cities**, self-modification is optional — coefficients are set from `VirtualCityConfig` and held fixed unless `sleuth_self_modify=True`.

### 3.3 Time-stepped Simulation

**Algorithm 6.1 — SLEUTH time-step loop**:

```
Input:  urban_seed[H,W] (initial urbanized cells, year=0),
        slope_map[H,W], exclusion_mask[H,W], road_mask[H,W],
        coefficients {d, b, g, r}, n_years
Output: urban_mask_series[0..n_years] (one binary mask per year)

1. urban_t = urban_seed.copy()
2. FOR year ∈ 1..n_years:
   a. P_grid = compute_transition_prob(urban_t, slope_map, exclusion_mask, road_mask, coeffs)
      // Vectorized: P_grid shape [H,W], one evaluation per cell per year
   b. RANDOM_FIRE (R1 — Spontaneous):
      - For each non-urban cell: if random() < P_grid[i,j] × d_weight:
         urban_t[i,j] = 1
         if random() < b: create_spreading_center(i, j)   // R2
   c. EDGE_GROWTH (R3):
      - For each non-urban cell adjacent to urban: if random() < P_grid[i,j] × g_weight:
         urban_t[i,j] = 1
   d. ROAD_INFLUENCED (R4):
      - For each non-urban cell within road_gravity_radius of a road:
         if random() < P_grid[i,j] × r_weight × road_gravity_factor:
            urban_t[i,j] = 1
   e. APPLY self-modification (if enabled, §3.4):
      - compare actual vs target growth rate, adjust coeffs
   f. RECORD urban_mask_series[year] = urban_t.copy()
3. RETURN urban_mask_series
```

**Helper functions** (all referenced in Algorithm 6.1; defined here for completeness):

```python
def compute_transition_prob_vectorized(
    urban_t: np.ndarray,          # [H,W] bool — current urbanized cells
    slope_penalty: np.ndarray,    # [H,W] float [0,1]
    exclusion_mask: np.ndarray,   # [H,W] float [0,1]
    road_gravity_field: np.ndarray,  # [H,W] float [0,1]
    coeffs: dict[str, float],     # {diffusion, breed, spread, road_gravity}
    urban_threshold: float,       # fraction threshold for "urban cluster"
) -> np.ndarray:                 # [H,W] float — P_ij per cell
    """Vectorized transition probability: P = SLOPE × SPREADING × EDGE × ROAD_GRAVITY × EXCLUSION."""

def compute_edge_growth(
    urban_t: np.ndarray,          # [H,W] bool
    P_grid: np.ndarray,           # [H,W] float
    spread_coeff: float,          # g ∈ [0,1]
) -> np.ndarray:                 # [H,W] bool — cells to urbanize via R3
    """R3 edge growth: urban perimeter cells grow outward, probability ∝ P_grid × g."""

def compute_road_influenced(
    urban_t: np.ndarray,          # [H,W] bool
    road_gravity_field: np.ndarray,  # [H,W] float [0,1]
    P_grid: np.ndarray,           # [H,W] float
    road_gravity_coeff: float,    # r ∈ [0,1]
) -> np.ndarray:                 # [H,W] bool — cells to urbanize via R4
    """R4 road-influenced growth: road-adjacent cells pulled into urban fabric."""

def compute_road_gravity_field(
    road_mask: np.ndarray,        # [H,W] bool
    road_gravity_length: float,   # L ∈ [0.5, 10] (decay distance in cells)
    road_gravity_radius: int,     # search window radius (cells)
) -> np.ndarray:                 # [H,W] float [0,1]
    """Distance-transform-based road gravity field: tanh-normalized exp(−dist / L) summed over road cells within road_gravity_radius window."""

def urban_area_km2(
    urban_mask: np.ndarray,       # [H,W] bool
    cell_size_m: float,           # pixel size in metres
) -> float:                       # urbanized area in km²
    """Count urban cells × cell area → km²."""

def self_modify_coeffs(
    coeffs: dict[str, float],     # current {diffusion, breed, spread, road_gravity}
    area_series: list[float],     # urban area history [km²]
    target_growth_curve: list[float] | None,  # target area per year
    year: int,                    # current year index
) -> dict[str, float]:            # adjusted coefficients (clipped to [0,1])
    """Adjust d, b, g, r based on actual vs modeled growth rate mismatch (§3.4)."""

def make_urban_seed(
    config: ProceduralCityConfig,
    land_use_raster: np.ndarray,  # [H,W] int8 — Stage 4 output
) -> np.ndarray:                 # [H,W] bool — initial urbanized cells
    """Build the SLEUTH urban seed: a small cluster at the city center with
    exclusion_mask < 0.3 and slope > slope_max cells removed (§3.3)."""

def make_exclusion_mask(
    buildability_mask: np.ndarray,  # [H,W] bool — Stage 2 output
    river_mask: np.ndarray,         # [H,W] bool — Stage 1 output
) -> np.ndarray:                   # [H,W] float [0,1] — development resistance
    """Convert buildability + river masks into a [0,1] exclusion layer
    (0 = excluded, 1 = developable) for SLEUTH."""
```

**Seed construction**: The initial urban seed is a small cluster of cells at the city center:

```
urban_seed = zeros(H, W)
seed_radius_cells = int(seed_radius_m / cell_size_m)
urban_seed[center − seed_radius_cells : center + seed_radius_cells,
             center − seed_radius_cells : center + seed_radius_cells] = 1
# Remove cells where exclusion_mask < 0.3 or slope > slope_max
urban_seed[exclusion_mask < 0.3] = 0
urban_seed[slope_map > slope_max] = 0
```

**From urban masks to building density**: The final urban fraction per cell drives Stage 5 building density:

```
building_density[i,j] = urban_fraction[i,j] × FAR_max × coverage_ratio
    where urban_fraction = mean(urban_mask_series[year−window : year])
```

### 3.4 Self-modification

Self-modification calibrates the four coefficients to match a **target growth trajectory** (e.g., historical population). For synthetic cities, we may either:

1. **Fixed coefficients** (`sleuth_self_modify=False`): coefficients from config; deterministic given seed.
2. **Calibrated coefficients** (`sleuth_self_modify=True`): run SLEUTH in "calibration mode" (brute-force or least-squares) to fit `target_population[t]` or `target_urban_area_km2[t]` time series.

**Calibration cost function**:

```
loss(coeffs) = Σ_t (urban_area_km2(coeffs, t) − target_urban_area_km2[t])²
```

For synthetic cities, calibration is only needed when matching a **specific real-city growth curve** (e.g., training on Shenyang 1990–2020). Default: fixed coefficients.

### 3.5 Parameters

**Table K — SLEUTH growth coefficients**:

| Parameter | Symbol | Default | Type | Range | Effect |
|-----------|:------:|:-------:|------|-------|--------|
| diffusion | `d` | 0.1 | float [0, 1] | Spontaneous growth probability scaling (baked into SPREADING term) |
| breed | `b` | 0.05 | float [0, 1] | New spreading center probability |
| spread | `g` | 0.2 | float [0, 1] | Edge growth probability scaling |
| road_gravity | `r` | 0.1 | float [0, 1] | Road-influenced growth **scaling** factor (applied to R4) |
| road_gravity_length | `L` | 3.0 | float [0.5, 10] | Road gravity decay distance (cells) — denominator in `exp(−dist/L)` |
| slope_critical | `θ_max` | 45° | float [10°, 80°] | Slope at which growth = 0 |
| slope_exponent | `p_slope` | 2.0 | float [1, 4] | Slope penalty curve steepness |
| exclusion_max | `e_max` | 100 | int [0, 100] | Max exclusion value (SLEUTH legacy scale) |

**Table L — SLEUTH simulation controls**:

| Parameter | Default | Type | Range |
|-----------|:-------:|------|-------|
| `n_years` | 30 | int [1, 100] |
| `seed_radius_m` | 500 | float [100, 5000] |
| `cell_size_m` | 50 | float [10, 500] |
| `sleuth_self_modify` | False | bool |
| `target_growth_curve` | None | `list[float]` or None |
| `growth_calibration_mode` | "none" | enum {none, brute, leastsq} |
| `road_gravity_radius` | 3 | int [1, 10] (cells) | Search window radius for road-gravity field summation |
| `urban_threshold` | 0.5 | float [0.1, 0.9] | fraction of neighbors to count as "urban cluster" |
| `monte_carlo_runs` | 10 | int [1, 100] | Ensemble for stochastic growth |

---

## 4. Implementation Architecture

### 4.1 New modules

```
composer/
  procedural_city/
    __init__.py          # Public API exports
    config.py            # ProceduralCityConfig (extends VirtualCityConfig)
    cga_shape.py         # CGA Shape operations (Split, Repeat-Split, Component-Split, Insert, Snap)
    parcel.py            # Parcel subdivision from road graph
    building_placement.py # Algorithm 5.1 + 5.2 (Stage 5 main)
    style.py            # StyleTable + material palettes
    terrain.py           # Terrain adaptation (slope, water, contour alignment)
    growth.py            # SLEUTH CA (Stage 6)
    raster_utils.py      # Shared raster operations (slope sampling, neighborhood)
```

### 4.2 Public API

```python
# composer/procedural_city/__init__.py
from composer.procedural_city.config import ProceduralCityConfig, load_procedural_config
from composer.procedural_city.building_placement import generate_buildings_procedural
from composer.procedural_city.growth import sleuth_growth, SleuthResult

__all__ = [
    "ProceduralCityConfig",
    "load_procedural_config",
    "generate_buildings_procedural",
    "sleuth_growth",
    "SleuthResult",
]
```

### 4.3 Python function signatures

```python
# composer/procedural_city/config.py

@dataclass
class ProceduralCityConfig:
    """Extends VirtualCityConfig with procedural-generation parameters.

    All Stage 5 + 6 parameters. Fields are flattened (not nested) for
    YAML serialization. Defaults mirror §6 parameter tables.
    """
    # --- Inherited from VirtualCityConfig (see virtual_city.py) ---
    city: str
    province: str
    climate_zone: str
    center_lon: float
    center_lat: float
    seed: int
    n_buildings: int
    n_clusters: int
    radius_km: float
    cluster_std_km: float
    road_grid_spacing_m: float
    building_type_mix: dict[str, float]
    population_total: int
    heating_area_10k_m2: float | None = None
    heating_area_residential_10k_m2: float | None = None
    heating_area_public_10k_m2: float | None = None
    n_centers: int = 1
    center_spread_km: float = 5.0

    # --- Stage 5: CGA controls ---
    max_floors: int = 50
    min_floor_height_m: float = 2.4
    max_floor_height_m: float = 6.0
    height_noise_std_m: float = 0.5
    footprint_jitter_pct: float = 0.03

    # --- Stage 5: Parcel subdivision ---
    parcel_min_area_m2: float = 150.0
    parcel_max_area_m2: float = 2000.0
    parcel_aspect_ratio_max: float = 4.0
    parcel_subdivision_prob: float = 0.3
    parcel_meridian: str = "road-facing"

    # --- Stage 5: Setback / WWR / Roof ---
    setback_front_m: float = 3.0
    setback_side_m: float = 1.5
    setback_std_m: float = 1.0
    wwr_street: float = 0.35
    wwr_courtyard: float = 0.20
    wwr_std: float = 0.05
    slope_threshold_deg: float = 8.0
    step_height_m: float = 1.5
    road_snap_radius_m: float = 80.0
    min_river_distance_m: float = 30.0

    # --- Stage 6: SLEUTH ---
    sleuth_enabled: bool = False
    sleuth_n_years: int = 30
    sleuth_seed_radius_m: float = 500.0
    sleuth_cell_size_m: float = 50.0
    sleuth_diffusion: float = 0.1
    sleuth_breed: float = 0.05
    sleuth_spread: float = 0.2
    sleuth_road_gravity: float = 0.1
    sleuth_road_gravity_length: float = 3.0
    sleuth_road_gravity_radius: int = 3
    sleuth_slope_critical_deg: float = 45.0
    sleuth_slope_exponent: float = 2.0
    sleuth_self_modify: bool = False
    sleuth_monte_carlo_runs: int = 10
    # SLEUTH → Stage 5 feedback (building density field)
    sleuth_far_max: float = 4.0
    sleuth_coverage_ratio: float = 0.6


def load_procedural_config(yaml_path: str | Path) -> ProceduralCityConfig:
    """Parse YAML → ProceduralCityConfig with defaults."""
    ...


# composer/procedural_city/building_placement.py

def generate_buildings_procedural(
    config: ProceduralCityConfig,
    heightmap: np.ndarray,
    river_mask: np.ndarray,
    slope_map: np.ndarray,
    buildability_mask: np.ndarray,
    road_graph: nx.Graph,
    road_edges_gdf: gpd.GeoDataFrame,
    land_use_raster: np.ndarray,
    building_density: np.ndarray | None = None,
    rng: np.random.Generator | None = None,
) -> gpd.GeoDataFrame:
    """Stage 5 main entry point.

    Parameters
    ----------
    config : ProceduralCityConfig
        All tuning parameters.
    heightmap : np.ndarray[H,W]
        Elevation [m].
    river_mask : np.ndarray[H,W] bool
        Water cells.
    slope_map : np.ndarray[H,W]
        Slope angle [°].
    buildability_mask : np.ndarray[H,W] bool
        Buildable cells (Stage 2 output).
    road_graph : networkx.Graph
        Road network (Stage 3 output).
    road_edges_gdf : gpd.GeoDataFrame
        Road edges with LineString geometry.
    land_use_raster : np.ndarray[H,W] int
        Land-use classification (Stage 4 output).
    building_density : np.ndarray[H,W] float [0,1], optional
        SLEUTH-derived building density field (Stage 6 feedback). If None,
        density is driven purely by parcel subdivision (no growth feedback).
    rng : np.random.Generator, optional
        RNG for reproducibility.

    Returns
    -------
    gpd.GeoDataFrame
        `buildings_raw` with columns: building_id, building_type, geometry,
        centroid_lon, centroid_lat, footprint_area_m2, building,
        floor_count, height_m, roof_type, glazing_ratio, foundation_type,
        n_floors, street_facing, era.
    """
    ...


# composer/procedural_city/growth.py

@dataclass
class SleuthResult:
    """Output of SLEUTH urban growth simulation.

    Attributes
    ----------
    urban_masks : list[np.ndarray[H,W] bool]
        One binary mask per year (len = n_years + 1, index 0 = seed).
    coefficients_final : dict[str, float]
        Calibrated {diffusion, breed, spread, road_gravity}.
    urban_area_km2_series : list[float]
        Urbanized area per year [km²].
    growth_rate_series : list[float]
        Year-over-year growth rate.
    """
    urban_masks: list[np.ndarray]
    coefficients_final: dict[str, float]
    urban_area_km2_series: list[float]
    growth_rate_series: list[float]


def sleuth_growth(
    config: ProceduralCityConfig,
    urban_seed: np.ndarray,
    slope_map: np.ndarray,
    exclusion_mask: np.ndarray,
    road_mask: np.ndarray,
    heightmap: np.ndarray,
    rng: np.random.Generator | None = None,
) -> SleuthResult:
    """Stage 6 — SLEUTH cellular automata urban growth simulation.

    Parameters
    ----------
    config : ProceduralCityConfig
        SLEUTH coefficients (Table K) + controls (Table L).
    urban_seed : np.ndarray[H,W] bool
        Initial urbanized cells (year 0).
    slope_map : np.ndarray[H,W]
        Slope [°].
    exclusion_mask : np.ndarray[H,W] float [0,1]
        Development resistance (0=excluded, 1=developable).
    road_mask : np.ndarray[H,W] bool
        Road cells.
    heightmap : np.ndarray[H,W]
        Unused (reserved for future water-body inference).
    rng : np.random.Generator, optional
        RNG for reproducibility.

    Returns
    -------
    SleuthResult
        Full growth trajectory + calibrated coefficients.
    """
    ...
```

### 4.4 Integration with existing `virtual_city.py`

```python
# composer/virtual_city.py — modified generate_virtual_city()

def generate_virtual_city(
    config: VirtualCityConfig,
    rng: np.random.Generator | None = None,
) -> VirtualCityData:
    if rng is None:
        rng = np.random.default_rng(config.seed)

    # NEW: delegate to procedural city generator if config is ProceduralCityConfig
    if isinstance(config, ProceduralCityConfig):
        from composer.procedural_city import (
            generate_stages_1_4,          # heightmap, river, slope, buildability, road_graph, landuse
            generate_buildings_procedural,   # Stage 5
        )
        stage1_4 = generate_stages_1_4(config, rng)

        # Stage 6 (optional): SLEUTH urban growth → building density field
        building_density = None
        if config.sleuth_enabled:
            from composer.procedural_city.growth import sleuth_growth
            sleuth_result = sleuth_growth(
                config,
                urban_seed=make_urban_seed(config, stage1_4.land_use_raster),
                slope_map=stage1_4.slope_map,
                exclusion_mask=make_exclusion_mask(stage1_4.buildability_mask, stage1_4.river_mask),
                road_mask=stage1_4.road_mask,
                heightmap=stage1_4.heightmap,
                rng=rng,
            )
            # Feedback: urban fraction → building density field (§3.3)
            final_year = config.sleuth_n_years
            window = max(final_year - 4, 0)  # 5-year trailing mean
            urban_fraction = np.mean(
                [sleuth_result.urban_masks[t].astype(float)
                 for t in range(window, final_year + 1)],
                axis=0,
            )
            building_density = urban_fraction * config.sleuth_far_max * config.sleuth_coverage_ratio

        buildings = generate_buildings_procedural(
            config,
            heightmap=stage1_4.heightmap,
            river_mask=stage1_4.river_mask,
            slope_map=stage1_4.slope_map,
            buildability_mask=stage1_4.buildability_mask,
            road_graph=stage1_4.road_graph,
            road_edges_gdf=stage1_4.road_edges_gdf,
            land_use_raster=stage1_4.land_use_raster,
            building_density=building_density,   # SLEUTH feedback (None if disabled)
            rng=rng,
        )
        center_lons = stage1_4.center_lons
        center_lats = stage1_4.center_lats
    else:
        # Legacy path (unchanged)
        buildings, center_lons, center_lats = _generate_building_stock(config, rng)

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
        using_gba=True,
        pre_sampled_types=buildings["building_type"].tolist(),
        center_lons=center_lons,
        center_lats=center_lats,
    )
```

---

## 5. Pseudocode

### 5.1 Stage 5 — Full pipeline

```python
def generate_buildings_procedural(config, heightmap, river_mask, slope_map,
                                 buildability_mask, road_graph, road_edges_gdf,
                                 land_use_raster, rng=None):
    """Stage 5: CGA Shape building placement."""
    if rng is None:
        rng = np.random.default_rng(config.seed)

    # 1. Build StyleTable from config
    style = StyleTable.from_config(config)

    # 2. Subdivide road blocks into parcels (CGA "lot" shapes)
    parcels_gdf = subdivide_into_parcels(
        road_graph, road_edges_gdf,
        min_area=config.parcel_min_area_m2,
        max_area=config.parcel_max_area_m2,
        aspect_max=config.parcel_aspect_ratio_max,
        subdivision_prob=config.parcel_subdivision_prob,
        rng=rng,
    )

    # 3. Filter parcels by buildability + water + slope
    parcels_gdf = filter_parcels(
        parcels_gdf, buildability_mask, river_mask, slope_map,
        min_river_distance=config.min_river_distance_m,
        slope_max=config.slope_threshold_deg,
    )

    # 4. Sample building count per parcel (Poisson, λ = parcel_area / avg_footprint)
    parcels_gdf["n_buildings"] = sample_buildings_per_parcel(
        parcels_gdf, config.n_buildings, rng,
    )

    # 5. Derive each building via CGA
    records = []
    building_id = 0
    for parcel in parcels_gdf.itertuples():
        # Map land_use int → building_type str ONCE per parcel (§1 LAND_USE_MAP).
        # All StyleTable lookups below use this string key (dicts are NOT int-keyed).
        building_type = LAND_USE_MAP[int(parcel.land_use)]
        for _ in range(parcel.n_buildings):
            # 5a. Subdivide parcel into building footprint
            footprint = subdivide_parcel(
                parcel, style, rng,
                setback_front=config.setback_front_m,
                setback_side=config.setback_side_m,
                setback_std=config.setback_std_m,
            )

            # 5b. Sample height + floor count
            # NOTE: height_lognormal lives in StyleTable (not config)
            height = sample_height(
                mu=style.height_lognormal[building_type][0],
                sigma=style.height_lognormal[building_type][1],
                floor_height_mean=style.floor_height_mean[building_type],
                floor_height_std=style.floor_height_std[building_type],
                noise_std=config.height_noise_std_m,
                max_height=style.height_max_m[building_type],
                max_floors=config.max_floors,
                rng=rng,
            )
            floor_count = int(np.ceil(height / floor_height_mean))
            floor_height = height / floor_count   # exact divisible

            # 5c. Terrain adaptation
            slope_angle = sample_raster(slope_map, footprint.centroid)
            foundation_type, n_steps, adapted_footprint = adapt_to_terrain(
                footprint, slope_map, heightmap, config, rng,
            )

            # 5d. Road alignment
            street_facing, snapped_footprint = align_to_road(
                footprint, road_edges_gdf, config.road_snap_radius_m,
            )

            # 5e. Compute glazing ratio (area-weighted WWR)
            glazing_ratio = compute_glazing_ratio(
                style, building_type, street_facing, rng,
            )

            # 5f. Sample roof type + era
            roof_type = sample_roof_type(style, height, building_type, rng)
            era = sample_era(style, building_type, rng)   # §2.5 procedural era

            # 5g. Record
            records.append({
                "building_id": building_id,
                "building_type": building_type,
                "geometry": snapped_footprint,        # EPSG:4326 Polygon
                "centroid_lon": snapped_footprint.centroid.x,
                "centroid_lat": snapped_footprint.centroid.y,
                "footprint_area_m2": geodesic_area(snapped_footprint),
                "building": True,
                "floor_count": floor_count,
                "height_m": round(height, 2),
                "roof_type": roof_type,
                "glazing_ratio": round(glazing_ratio, 3),
                "foundation_type": foundation_type,
                "n_floors": floor_count,
                "street_facing": street_facing,
                "era": era,
            })
            building_id += 1

    return gpd.GeoDataFrame(records, crs="EPSG:4326")
```

### 5.2 Stage 6 — SLEUTH

```python
def sleuth_growth(config, urban_seed, slope_map, exclusion_mask,
                  road_mask, heightmap, rng=None):
    """Stage 6: SLEUTH urban growth cellular automata."""
    if rng is None:
        rng = np.random.default_rng(config.seed)

    H, W = slope_map.shape
    coeffs = {
        "diffusion": config.sleuth_diffusion,
        "breed": config.sleuth_breed,
        "spread": config.sleuth_spread,
        "road_gravity": config.sleuth_road_gravity,
    }

    # Precompute road gravity field (distance transform from roads)
    road_gravity_field = compute_road_gravity_field(
        road_mask,
        road_gravity_length=config.sleuth_road_gravity_length,
        road_gravity_radius=config.sleuth_road_gravity_radius,
    )

    # Slope penalty field
    slope_penalty = 1.0 - np.clip(slope_map / config.sleuth_slope_critical_deg, 0, 1) ** config.sleuth_slope_exponent

    urban_t = urban_seed.copy().astype(bool)
    urban_masks = [urban_t.copy()]
    area_series = [urban_area_km2(urban_t, config.sleuth_cell_size_m)]
    rate_series = [0.0]

    for year in range(1, config.sleuth_n_years + 1):
        # Transition probability per cell (vectorized)
        P_grid = compute_transition_prob_vectorized(
            urban_t, slope_penalty, exclusion_mask, road_gravity_field,
            coeffs, config.urban_threshold,
        )

        # R1 + R2: Spontaneous + new spreading center
        # NOTE: d (diffusion) is already baked into the SPREADING term inside P_grid,
        # so we do NOT multiply by coeffs["diffusion"] again here (avoids double-counting d).
        spontaneous = (rng.random((H, W)) < P_grid) & ~urban_t
        new_centers = spontaneous & (rng.random((H, W)) < coeffs["breed"])
        urban_t = urban_t | spontaneous

        # R3: Edge growth
        edge_growth = compute_edge_growth(urban_t, P_grid, coeffs["spread"])
        urban_t = urban_t | edge_growth

        # R4: Road-influenced
        road_growth = compute_road_influenced(
            urban_t, road_gravity_field, P_grid, coeffs["road_gravity"],
        )
        urban_t = urban_t | road_growth

        # Self-modification
        if config.sleuth_self_modify:
            coeffs = self_modify_coeffs(
                coeffs, area_series, target_growth_curve, year,
            )

        urban_masks.append(urban_t.copy())
        area_series.append(urban_area_km2(urban_t, config.sleuth_cell_size_m))
        rate_series.append(
            (area_series[-1] - area_series[-2]) / max(area_series[-2], 1e-6)
        )

    return SleuthResult(
        urban_masks=urban_masks,
        coefficients_final=coeffs,
        urban_area_km2_series=area_series,
        growth_rate_series=rate_series,
    )
```

---

## 6. Parameter Tables (Authoritative)

> **All tunable parameters for Stages 5-6, consolidated.** These are the `ProceduralCityConfig` YAML keys. Defaults shown; ranges are validation bounds.

### 6.1 Raster/Stage inputs (shared)

| Key | Default | Type | Range | Description |
|-----|:-------:|------|-------|-------------|
| `raster_resolution_m` | 25.0 | float | [5, 200] | Cell size for all rasters |

### 6.2 Stage 5 — CGA controls (§2.6 Tables A, G, H, J)

(See §2.6 Tables A, B, C, D, E, F, G, H, J — reproduced verbatim in `ProceduralCityConfig` defaults.)

### 6.3 Stage 6 — SLEUTH (§3.5 Tables K, L)

(See §3.5 Tables K, L — reproduced verbatim in `ProceduralCityConfig` defaults.)

### 6.4 YAML example

```yaml
city: "virtual-procedural-001"
province: "陕西省"
climate_zone: "2"
center: {lon: 108.94, lat: 34.26}
seed: 42

scale:
  preset: small

layout:
  cluster_std_km: 0.8
  road_grid_spacing_m: 200
  building_type_mix:
    residential: 0.65
    commercial: 0.20
    public: 0.10
    industrial: 0.05

procedural:
  # Stage 5: CGA controls
  max_floors: 50
  min_floor_height_m: 2.4
  max_floor_height_m: 6.0
  height_noise_std_m: 0.5
  footprint_jitter_pct: 0.03

  # Parcel subdivision
  parcel_min_area_m2: 150
  parcel_max_area_m2: 2000
  parcel_aspect_ratio_max: 4.0
  parcel_subdivision_prob: 0.3
  parcel_meridian: road-facing

  # Setback / WWR / Roof
  setback_front_m: 3.0
  setback_side_m: 1.5
  setback_std_m: 1.0
  wwr_street: 0.35
  wwr_courtyard: 0.20
  wwr_std: 0.05

  # Terrain
  slope_threshold_deg: 8.0
  step_height_m: 1.5
  road_snap_radius_m: 80.0
  min_river_distance_m: 30.0

  # Stage 6: SLEUTH (optional)
  sleuth_enabled: false
  sleuth_n_years: 30
  sleuth_seed_radius_m: 500
  sleuth_cell_size_m: 50
  sleuth_diffusion: 0.1
  sleuth_breed: 0.05
  sleuth_spread: 0.2
  sleuth_road_gravity: 0.1
  sleuth_road_gravity_length: 3.0
  sleuth_road_gravity_radius: 3
  sleuth_slope_critical_deg: 45
  sleuth_slope_exponent: 2.0
  sleuth_self_modify: false
  sleuth_monte_carlo_runs: 10
  sleuth_far_max: 4.0
  sleuth_coverage_ratio: 0.6
```

---

## 7. References

1. **Müller, P., Wonka, P., Haegler, S., Ulmer, A., & Van Gool, L. (2006).**
   *Procedural Modeling of Buildings.* ACM SIGGRAPH 2006.
   DOI: [10.1145/1179352.1141931](https://doi.org/10.1145/1179352.1141931).
   — **CGA Shape grammar** (scope + geometry + Split/Repeat-Split/Component-split/Insert/Substitute/Snap). The foundation for Stage 5.

2. **Müller, P., Vereenooghe, T., Van Gool, L., & Jurdi, B. (2006).**
   *Procedural 3D Reconstruction of Buildings Directed by Grammars.*
   *IEEE Computer Graphics and Applications*, 26(3), 32–42.
   — Component split → façade decomposition (floor bands, windows).

3. **Clarke, K. C., Hoppen, S., & Gaydos, L. (1997).**
   *A self-modifying cellular automaton model of historical urbanization in the San Francisco Bay area.* *Environment and Planning B: Planning and Design*, 24(2), 247–261.
   — **SLEUTH** cellular automata (R1–R4 growth rules + self-modification). The foundation for Stage 6.

4. **Clarke, K. C., & Gaydos, L. J. (1998).**
   *Loose-coupling a cellular automaton model and GIS: long-term urban growth prediction for San Francisco and Washington/Baltimore.* *International Journal of Geographical Information Science*, 12(7), 699–714.
   — SLEUTH calibration methodology (brute-force + least-squares).

5. **Silva, E. A., & Clarke, K. C. (2002).**
   *Calibration of the SLEUTH urban growth model for Lisbon and Porto, Portugal.* *Computers, Environment and Urban Systems*, 26(6), 525–552.
   — SLEUTH coefficient ranges + Monte Carlo ensemble.

6. **Chaudhuri, P., & Clarke, K. C. (2013).**
   *The SLEUTH land use change model: A review.* *International Journal of Environmental Studies*, 70(6), 873–887.
   — SLEUTH review + self-modification dynamics.

7. **Wonka, P., Wimmer, M., Sillion, F., & Ribarsky, W. (2003).**
   *Instant Architecture.* ACM SIGGRAPH 2003.
   — Split grammar with absolute/relative sizes; influenced our Split operator design.

8. **Smelik, R. M., Tutenel, T., de Kraker, K. J., & Bidarra, R. (2014).**
   *A survey on procedural modelling for virtual worlds.* *Computer Graphics Forum*, 33(6), 31–50.
   — Procedural city grammar survey (CGA Shape position + alternatives).

9. **Parish, Y. I. H., & Müller, P. (2001).**
   *Procedural Modeling of Cities.* ACM SIGGRAPH 2001.
   — L-System street generation (precursor to road-graph approach; cited for road-graph → parcel subdivision).

10. **Vanegas, C. A., Aliaga, D. G., Beneš, B., Müller, P., Waddell, P., & Watson, B. (2010).**
    *Procedural generation of parcels and alternative scenarios for urban developments.* *Eurographics 2010 — Short Papers.*
    — Parcel subdivision from road networks; our Algorithm 5.3 step 1.

11. **GB 50736-2012.** *民用建筑供暖通风与空气调节设计规范* (Code for design of heating ventilation and air conditioning of civil buildings).
    — Chinese building code driving climate-zone envelope parameters (U-values, SHGC, ACH).

---

## Appendix A — Raster conventions

All rasters share shape `[H, W]` with origin at **top-left** (row 0 = north). Coordinates are in the **same projected CRS** (UTM zone inferred from `center_lon/lat`). Conversion to/from EPSG:4326 for `buildings_raw.geometry` happens at the final assembly step (geodesic area computed via `pyproj.Geod`).

| Raster | dtype | Range | Source |
|--------|-------|-------|--------|
| `heightmap` | float32 | [−50, 5000] m | Stage 1 |
| `river_mask` | bool | {0, 1} | Stage 1 |
| `slope_map` | float32 | [0, 90] ° | Stage 1 |
| `buildability_mask` | bool | {0, 1} | Stage 2 |
| `land_use_raster` | int8 | {0, 1, 2, 3, 255} | Stage 4 |

## Appendix B — Derivation tree example

```
Lot(Polygon, area=800 m², land_use=residential)
│
├─ Split("vertical", ratios=[1.0], mode="relative")
│  └─ Box(footprint = Lot shrunk by setback 3m front / 1.5m sides)
│
├─ ComponentSplit(front, back, left, right, top, bottom)
│  │
│  ├─ FRONT face (street-facing)
│  │   └─ Repeat-Split("horizontal", size=2.8m)
│  │       ├─ Floor 0: band(height=2.8m)
│  │       │   └─ Split("vertical", ratios=[0.3, 0.4, 0.3])
│  │       │       ├─ Wall(left, width=30%)
│  │       │       ├─ Window(center, width=40%, glazing_ratio=0.35)
│  │       │       └─ Wall(right, width=30%)
│  │       ├─ Floor 1: band(height=2.8m)
│  │       │   └─ …
│  │       └─ Floor N: band(height=2.8m)
│  │           └─ …
│  │
│  ├─ BACK face (courtyard)
│  │   └─ Repeat-Split("horizontal", size=2.8m)
│  │       └─ Floor k: Split("vertical", [0.25, 0.5, 0.25])   # lower WWR
│  │           └─ Window(glazing_ratio=0.20)
│  │
│  ├─ LEFT/RIGHT faces
│  │   └─ Repeat-Split("horizontal", size=2.8m)
│  │       └─ Side windows (WWR=0.25)
│  │
│  ├─ TOP → Substitute("roof", roof_type="gable", height=3.0m)
│  │
│  └─ BOTTOM → foundation("stepped", n_steps=2, step_height=1.5m)
│
└─ Output:
    geometry = footprint (2D Polygon)
    floor_count = N
    height = N × 2.8m
    roof_type = "gable"
    glazing_ratio = area_weighted_mean(front=0.35, back=0.20, sides=0.25) ≈ 0.28
    foundation_type = "stepped"
```

## Appendix C — Output schema (authoritative column list)

```
buildings_raw GeoDataFrame (EPSG:4326)

Required (schema-compatible with existing building_factory.py):
  building_id        int       sequential 0..N
  building_type      str       "residential" | "commercial" | "industrial" | "public"
  geometry          Polygon   footprint in EPSG:4326
  centroid_lon      float     degrees
  centroid_lat      float     degrees
  footprint_area_m2  float     m² (geodesic)
  building          bool      always True

Derived (NEW — map to Tier-1 thermal columns):
  floor_count       int       CGA split count → n_floors
  height_m          float     m → height_m (Step 3 GBA path)
  roof_type         str       "flat" | "gable" | "hip" | "setback_tower" → future Tier-2
  glazing_ratio     float     area-weighted WWR → SHGC modifier
  foundation_type   str       "slab" | "stepped" → future Tier-2
  n_floors          int       = floor_count (alias for building_factory compat)
  street_facing     bool      road-snap flag → WWR selector
  era               str       "pre-1980" | "1980-2000" | "post-2000" → envelope Tier-1

Optional (carried forward if present in input):
  osm_id            int|None  None for virtual
  gba_id            str|None  None for virtual
```
