# Procedural City Generation — Stages 3-4: Road Network & Land Use Zoning

> **Date**: 2026-08-25 · **Status**: Draft (Revised) · **Scope**: Parish-Müller L-system road network + SLEUTH-style cellular automaton land use
> **Inputs**: Stage 1 (heightmap, river_mask, slope_map [H,W]) + Stage 2 (buildability [H,W])
> **Outputs**: roads GeoDataFrame (EPSG:4326) + landuse GeoDataFrame (EPSG:4326) — compatible with `compose_city(virtual=data)`
> **Replaces**: `composer/virtual_city.py` `_generate_road_network()` (grid) + `_generate_landuse()` (Voronoi)

---

## 1. Context & Goals

### 1.1 Problem Statement

The current `composer/virtual_city.py` generates roads as a **pruned orthogonal grid** and land use as **random Voronoi cells**. This produces unrealistic cities: roads are perfectly axis-aligned with no hierarchy, and land use has no spatial structure (no commercial core, no residential ring, no industrial periphery).

We replace these with a two-stage procedural generator:

| Stage | Method | Output | Key Property |
|-------|--------|--------|--------------|
| 3 | Parish-Müller L-system | Road graph + parcels | Hierarchical (highway/street), goal-seeking, obstacle-avoiding |
| 4 | SLEUTH-style cellular automaton | Land use polygons | Realistic zoning (core/ring/periphery), spatially autocorrelated |

### 1.2 Design Goals

1. **Realistic hierarchy**: Highways radiate from center with long, gentle curves; streets form dense orthogonal grids in blocks.
2. **Goal-seeking**: Roads follow population density, avoid water, respect slope.
3. **Spatial structure**: Land use exhibits distance-decay zoning (commercial core → residential ring → industrial periphery).
4. **Downstream compatibility**: Output GeoDataFrames are drop-in replacements for the current grid/Voronoi outputs — `connect_buildings_to_roads()` and `generate_buildings()` (ERA_BY_LANDUSE) work unchanged.
5. **Deterministic**: Same seed → identical output (reproducible virtual cities).
6. **Scalable**: O(n) in number of road segments; handles tiny→xlarge presets.

### 1.3 Non-Goals

- Not a traffic simulation (no congestion, no signal timing).
- Not a demographic microsimulation (no agent-level behavior).
- Not a replacement for real-city OSM data (virtual cities only).
- Not a high-fidelity architectural generator (building footprints remain Neyman-Thomas).

### 1.4 Inputs from Stages 1-2

```
Stage 1 (Terrain):
  heightmap:   np.ndarray [H,W] float32  — elevation [m]
  river_mask:  np.ndarray [H,W] bool      — True = water (impassable)
  slope_map:   np.ndarray [H,W] float32  — slope angle [degrees]

Stage 2 (Suitability):
  buildability: np.ndarray [H,W] float32  — [0,1] construction suitability
```

All rasters share the same grid dimensions `[H, W]` and georeferencing:

```python
@dataclass(frozen=True)
class GridSpec:
    """Raster georeferencing — pixel ↔ geographic conversion.

    Attributes
    ----------
    H, W : int
        Grid dimensions [pixels].
    center_lon, center_lat : float
        City center in EPSG:4326 [degrees].
    cell_size_m : float
        Cell size [m] (square cells).
    """
    H: int
    W: int
    center_lon: float
    center_lat: float
    cell_size_m: float

    def pixel_to_lon(self, x: float) -> float:
        """Convert pixel x-coordinate to longitude [degrees]."""
        return self.center_lon + (x - self.W / 2) * self.cell_size_deg_lon

    def pixel_to_lat(self, y: float) -> float:
        """Convert pixel y-coordinate to latitude [degrees]."""
        return self.center_lat - (y - self.H / 2) * self.cell_size_deg_lat

    @property
    def cell_size_deg_lon(self) -> float:
        """Longitude cell size [degrees] (latitude-compressed)."""
        return self.cell_size_m / (111_320.0 * math.cos(math.radians(self.center_lat)))

    @property
    def cell_size_deg_lat(self) -> float:
        """Latitude cell size [degrees]."""
        return self.cell_size_m / 111_320.0
```

Grid dimensions are derived from the city radius:

```python
def compute_grid_spec(center_lon: float, center_lat: float,
                     radius_km: float, cell_size_m: float = 100.0,
                     pad: float = 1.5) -> GridSpec:
    """Compute grid spec from city parameters.

    The grid covers ``pad * radius_km`` in each direction (default 1.5×),
    giving roads room to radiate beyond the building cluster.
    """
    extent_m = pad * radius_km * 1000.0
    n_pixels = int(math.ceil(extent_m / cell_size_m))
    return GridSpec(H=n_pixels, W=n_pixels,
                   center_lon=center_lon, center_lat=center_lat,
                   cell_size_m=cell_size_m)
```

---

## 2. Stage 3: Road Network Generation (Parish-Müller L-system)

### 2.1 L-system Fundamentals

A **parametric, stochastic, context-sensitive L-system** is a triple `(Σ, ω, P)`:

| Component | Definition |
|-----------|-----------|
| Alphabet `Σ` | Set of symbols with parameters (F, +, -, [, ], H) |
| Axiom `ω` | Initial string (seed roads radiating from center) |
| Productions `P` | Rewrite rules `A → β` with probability `p` |

**Parametric**: Each symbol carries parameters (position, direction, length). The rewrite operates on geometric state, not just syntax.

**Stochastic**: Multiple productions for the same predecessor, selected by probability. Enables varied road patterns from the same rules.

**Context-sensitive**: Productions can inspect the neighborhood (e.g., "branch only if no road within distance d"). Implemented via constraint checking during interpretation.

### 2.2 Symbol Alphabet

```
Symbol    Parameters              Meaning
─────────────────────────────────────────────────────────
F(l)      l: float [meters]    Draw road segment of length l
+(θ)      θ: float [degrees]    Rotate left by θ
-(θ)      θ: float [degrees]    Rotate right by θ
[         —                     Push state (start branch)
]         —                     Pop state (end branch)
H         —                     Halt (terminal — dead end)
```

**State tuple** (maintained during interpretation):

```python
@dataclass
class RoadState:
    """Current L-system interpretation state.

    .. note::
        All length quantities are in **meters** (consistent with
        ``RoadNetworkParams``). Conversion to pixels happens at the
        ``_advance()`` call site via ``length_px = length_m / cell_size_m``.

    Attributes
    ----------
    x, y : float
        Current tip position [pixels].
    angle : float
        Current heading [degrees] (0 = +x axis, 90 = +y axis/North).
    length : float
        Remaining segment length budget [meters].
    road_class : RoadClass
        Current road class (HIGHWAY or STREET).
    """
    x: float
    y: float
    angle: float
    length: float
    road_class: RoadClass
```

```python
class RoadClass(enum.Enum):
    """Road hierarchy classes.

    HIGHWAY — long, low-curvature, radiates from center, goal-seeking.
    STREET  — short, snaps to orthogonal grid, branches frequently.
    """
    HIGHWAY = "highway"
    STREET = "street"
```

### 2.3 Two Road Classes

| Property | Highway | Street |
|----------|--------|--------|
| Segment length `l_seg` | 800–1500 m | 100–300 m |
| Turn angle `θ_max` | ±15° | ±90° (snap to orthogonal) |
| Curvature | Low (gentle curves) | High (grid-aligned) |
| Branch probability | 0.05–0.15 | 0.3–0.5 |
| Goal-seeking weight | Strong (0.6) | Weak (0.2) |
| Snap-to-grid | No | Yes (90° increments) |
| Max total length | 5000–15000 m | 1000–3000 m |
| Color (visualization) | `#d62728` (red) | `#1f77b4` (blue) |

### 2.4 Global Goals (Top-Down)

Roads are guided by scalar fields sampled at candidate tips. These implement the "global goals" from Parish & Müller §4.1.

```python
@dataclass
class GlobalGoals:
    """Top-down guidance fields for road growth.

    All fields are [H,W] float32 rasters in [0,1] (higher = more attractive).

    Attributes
    ----------
    population_density : np.ndarray [H,W]
        Target population density (roads seek high density).
    water_avoidance : np.ndarray [H,W]
        1 - river_mask (roads avoid water; 0 = impassable).
    slope_tolerance : np.ndarray [H,W]
        1 - clamp(slope / max_slope, 0, 1) (roads avoid steep slopes).
    """
    population_density: np.ndarray
    water_avoidance: np.ndarray
    slope_tolerance: np.ndarray
```

**Population density field** — synthesized from the Neyman-Thomas cluster centers (reuses Stage 2 building distribution):

```python
def synthesize_population_density(
    grid_spec: GridSpec,
    cluster_lons: np.ndarray,    # from Neyman-Thomas
    cluster_lats: np.ndarray,
    cluster_weights: np.ndarray,  # Pareto weights
    sigma_px: float = 50.0,       # spread [pixels]
) -> np.ndarray:
    """Generate population density field as Gaussian mixture of cluster centers.

    Parameters
    ----------
    grid_spec : GridSpec
        Grid georeferencing.
    cluster_lons, cluster_lats : np.ndarray
        Cluster center coordinates [degrees].
    cluster_weights : np.ndarray
        Per-cluster Pareto weights (normalized).
    sigma_px : float
        Gaussian spread [pixels]. Default 50.0.

    Returns
    -------
    np.ndarray [H,W] float32
        Population density field normalized to [0,1].
    """
    density = np.zeros((grid_spec.H, grid_spec.W), dtype=np.float32)
    xs = np.arange(grid_spec.W)
    ys = np.arange(grid_spec.H)
    xx, yy = np.meshgrid(xs, ys)
    for lon, lat, w in zip(cluster_lons, cluster_lats, cluster_weights):
        cx = (lon - grid_spec.center_lon) / grid_spec.cell_size_deg_lon + grid_spec.W / 2
        cy = (grid_spec.center_lat - lat) / grid_spec.cell_size_deg_lat + grid_spec.H / 2
        dist2 = (xx - cx) ** 2 + (yy - cy) ** 2
        density += w * np.exp(-dist2 / (2 * sigma_px ** 2))
    # Normalize to [0,1]
    if density.max() > 0:
        density /= density.max()
    return density
```

**Goal evaluation** at candidate tip `(x, y)`:

```python
def evaluate_goal(fields: GlobalGoals, x: float, y: float) -> float:
    """Sample global goals at a candidate tip.

    Returns attractiveness score in [0,1]. 0 = impassable (water/steep).
    """
    ix, iy = int(round(x)), int(round(y))
    if not (0 <= ix < fields.population_density.shape[1] and
            0 <= iy < fields.population_density.shape[0]):
        return 0.0  # out of bounds
    water = fields.water_avoidance[iy, ix]
    slope = fields.slope_tolerance[iy, ix]
    if water <= 0.01 or slope <= 0.01:
        return 0.0  # impassable
    pop = fields.population_density[iy, ix]
    # Weighted combination
    return 0.6 * pop + 0.2 * water + 0.2 * slope
```

**Goal gradient** (used by `sample_turn_angle` to bias turn direction):

```python
def _goal_gradient(fields: GlobalGoals, x: float, y: float) -> tuple[float, float]:
    """Compute the goal attractiveness gradient at a pixel position.

    Uses central differences on the population density field (the dominant
    term in ``evaluate_goal``) to determine the direction of steepest
    attractiveness increase.

    Parameters
    ----------
    fields : GlobalGoals
        Top-down guidance fields.
    x, y : float
        Pixel position.

    Returns
    -------
    tuple[float, float]
        Gradient vector ``(d_density/dx, d_density/dy)`` in pixel units.
        Returns ``(0.0, 0.0)`` if the position is out of bounds or on
        an edge (no bias).
    """
    ix, iy = int(round(x)), int(round(y))
    H, W = fields.population_density.shape
    if ix <= 0 or ix >= W - 1 or iy <= 0 or iy >= H - 1:
        return (0.0, 0.0)
    # Central differences on population density (dominant goal term)
    gx = (fields.population_density[iy, ix + 1] -
          fields.population_density[iy, ix - 1]) / 2.0
    gy = (fields.population_density[iy + 1, ix] -
          fields.population_density[iy - 1, ix]) / 2.0
    return (gx, gy)
```

### 2.5 Local Constraints (Bottom-Up)

```python
@dataclass
class LocalConstraints:
    """Bottom-up rejection criteria for candidate road segments.

    Attributes
    ----------
    min_segment_length_m : float
        Minimum segment length [m]. Shorter segments are merged/rejected.
    min_distance_to_road_m : float
        Minimum distance from new tip to any existing road [m].
        Prevents parallel roads closer than this threshold.
    max_slope_deg : float
        Maximum slope angle [degrees]. Segments steeper than this are rejected.
    snap_distance_m : float
        If tip is within this distance of an existing road, snap to it [m].
    snap_grid_angle_deg : float
        Street mode: snap turn angle to nearest multiple of this [degrees].
        Default 90.0 (orthogonal grid).
    """
    min_segment_length_m: float = 50.0
    min_distance_to_road_m: float = 30.0
    max_slope_deg: float = 15.0
    snap_distance_m: float = 50.0
    snap_grid_angle_deg: float = 90.0
```

**Constraint checking** (per candidate segment):

```python
def check_constraints(
    seg_start: tuple[float, float],
    seg_end: tuple[float, float],
    existing_roads: cKDTree,          # KDTree of road segment midpoints
    road_segments: list[np.ndarray],   # list of (2,2) segment arrays
    heightmap: np.ndarray,
    slope_map: np.ndarray,
    constraints: LocalConstraints,
    grid_spec: GridSpec,
) -> tuple[bool, str]:
    """Check all local constraints for a candidate segment.

    Returns
    -------
    (accepted: bool, reason: str)
        accepted=True if segment passes all constraints.
    """
    dx = seg_end[0] - seg_start[0]
    dy = seg_end[1] - seg_start[1]
    length_px = math.hypot(dx, dy)
    length_m = length_px * grid_spec.cell_size_m

    # 1. Min segment length
    if length_m < constraints.min_segment_length_m:
        return False, "too_short"

    # 2. Slope check (sample along segment)
    n_samples = max(2, int(length_px / 5))
    for t in np.linspace(0, 1, n_samples):
        sx = seg_start[0] + t * dx
        sy = seg_start[1] + t * dy
        ix, iy = int(round(sx)), int(round(sy))
        if 0 <= ix < grid_spec.W and 0 <= iy < grid_spec.H:
            if slope_map[iy, ix] > constraints.max_slope_deg:
                return False, "too_steep"

    # 3. Min distance to existing roads (KDTree query)
    mid = ((seg_start[0] + seg_end[0]) / 2, (seg_start[1] + seg_end[1]) / 2)
    if existing_roads.n > 0:
        dist_px, _ = existing_roads.query(mid)
        dist_m = dist_px * grid_spec.cell_size_m
        if dist_m < constraints.min_distance_to_road_m:
            return False, "too_close"

    # 4. Self-intersection (check against recent segments)
    #    (Full check is O(n); approximate with spatial hash for performance)
    new_seg = np.array([seg_start, seg_end])
    for seg in road_segments[-100:]:  # check last 100 segments
        if _segments_intersect(new_seg, seg):
            return False, "self_intersect"

    return True, "ok"
```

**Segment intersection** (used by `check_constraints`):

```python
def _segments_intersect(seg1: np.ndarray, seg2: np.ndarray) -> bool:
    """Check if two line segments intersect using orientation test.

    Parameters
    ----------
    seg1, seg2 : np.ndarray
        Segment arrays of shape ``(2, 2)`` — ``[[x1, y1], [x2, y2]]``.

    Returns
    -------
    bool
        True if the segments properly intersect (excluding shared endpoints).
    """
    def _orientation(p: np.ndarray, q: np.ndarray, r: np.ndarray) -> int:
        val = (q[1] - p[1]) * (r[0] - q[0]) - (q[0] - p[0]) * (r[1] - q[1])
        if abs(val) < 1e-10:
            return 0  # collinear
        return 1 if val > 0 else 2  # clockwise or counterclockwise

    def _on_segment(p: np.ndarray, q: np.ndarray, r: np.ndarray) -> bool:
        return (min(p[0], r[0]) <= q[0] <= max(p[0], r[0]) and
                min(p[1], r[1]) <= q[1] <= max(p[1], r[1]))

    p1, q1 = seg1[0], seg1[1]
    p2, q2 = seg2[0], seg2[1]

    # Skip if segments share an endpoint (connected roads are allowed)
    if (np.allclose(p1, p2) or np.allclose(p1, q2) or
            np.allclose(q1, p2) or np.allclose(q1, q2)):
        return False

    o1 = _orientation(p1, q1, p2)
    o2 = _orientation(p1, q1, q2)
    o3 = _orientation(p2, q2, p1)
    o4 = _orientation(p2, q2, q1)

    if o1 != o2 and o3 != o4:
        return True

    # Special cases: collinear and on segment
    if o1 == 0 and _on_segment(p1, p2, q1):
        return True
    if o2 == 0 and _on_segment(p1, q2, q1):
        return True
    if o3 == 0 and _on_segment(p2, p1, q2):
        return True
    if o4 == 0 and _on_segment(p2, q1, q2):
        return True

    return False
```

### 2.6 Production Rules

**Highway mode** (long, gentle, goal-seeking):

```
Rule                                              Probability    Effect
─────────────────────────────────────────────────────────────────────────
F(l) → F(l_seg) + (θ) F(l - l_seg)                  p_hw_branch   Branch left
F(l) → F(l_seg) - (θ) F(l - l_seg)                  p_hw_branch   Branch right
F(l) → F(l_seg)                                       p_hw_straight Continue straight
F(l) → H                                             p_hw_halt     Terminate

where:
  l_seg = min(highway_segment_m, l)   [segment length, capped]
  θ ~ Uniform(5°, 15°) biased by goal gradient
```

.. note::
   **Segment length cap**: Each production draws a segment of length
   ``l_seg = min(highway_segment_m, state.length)`` — never exceeding
   ``highway_segment_m`` (default 1000 m, within the stated 800–1500 m
   range). The remaining budget ``state.length - l_seg`` is passed to
   child states. This replaces the old ``state.length * 0.5`` fraction
   which produced 5000 m segments for a 10000 m budget (far beyond range).

**Street mode** (short, grid-snapped, frequent branching):

```
Rule                                              Probability    Effect
─────────────────────────────────────────────────────────────────────────
F(l) → F(l_seg) [ + (90°) F(l_seg) ] F(l - 2*l_seg) p_st_t       T-junction
F(l) → F(l_seg) [ + (90°) F(l - l_seg) ]           p_st_l       L-junction
F(l) → F(l_seg) [ - (90°) F(l - l_seg) ]           p_st_l       L-junction (mirror)
F(l) → F(l_seg)                                       p_st_straight Continue straight
F(l) → H                                             p_st_halt     Terminate

where:
  l_seg = min(street_segment_m, l)    [segment length, capped]
  All turns snap to nearest 90°
```

**Goal-biased angle sampling**: The turn angle `θ` is biased toward the direction of highest goal attractiveness:

```python
def sample_turn_angle(
    state: RoadState,
    fields: GlobalGoals,
    road_class: RoadClass,
    rng: np.random.Generator,
) -> float:
    """Sample turn angle biased by global goal gradient.

    For highways: small angles (±15°) biased toward population gradient.
    For streets: snap to nearest 90° (orthogonal grid).
    """
    if road_class == RoadClass.HIGHWAY:
        # Compute goal gradient at current tip
        grad = _goal_gradient(fields, state.x, state.y)
        grad_norm = math.hypot(grad[0], grad[1])
        if grad_norm < 1e-6:
            # No gradient information — fall back to small random angle
            return float(rng.uniform(-15.0, 15.0))
        preferred_angle = math.degrees(math.atan2(grad[1], grad[0]))
        # Bias toward preferred angle with noise
        angle = rng.normal(preferred_angle, 10.0)  # σ = 10°
        # Clamp to ±15°
        return float(np.clip(angle, -15.0, 15.0))
    else:
        # Street: snap to orthogonal grid
        base = round(state.angle / 90.0) * 90.0
        turn = rng.choice([-90.0, 90.0])
        return base + turn
```

### 2.7 Algorithm: Iterative Frontier Queue

The L-system is interpreted iteratively via a **frontier queue** (not recursive string rewriting — avoids stack overflow and enables constraint checking at each step).

```python
def generate_road_network(
    grid_spec: GridSpec,
    fields: GlobalGoals,
    constraints: LocalConstraints,
    params: RoadNetworkParams,
    rng: np.random.Generator,
) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Generate road network via Parish-Müller L-system.

    Parameters
    ----------
    grid_spec : GridSpec
        Raster georeferencing.
    fields : GlobalGoals
        Top-down guidance fields.
    constraints : LocalConstraints
        Bottom-up rejection criteria.
    params : RoadNetworkParams
        Tunable parameters (see §2.9).
    rng : np.random.Generator
        Random number generator.

    Returns
    -------
    (roads_gdf, parcels_gdf) : tuple of GeoDataFrames
        roads_gdf — LineString segments with columns:
            road_id, geometry, highway, length_m.
        parcels_gdf — Polygon parcels with columns:
            parcel_id, geometry, area_m2.
        Both in EPSG:4326.
    """
```

**Full pseudocode**:

```
ALGORITHM: Parish-Müller Road Network Generation
─────────────────────────────────────────────────
INPUT:  grid_spec, fields, constraints, params, rng
OUTPUT: roads_gdf, parcels_gdf

1. INITIALIZE frontier queue:
   a. center ← (W/2, H/2)  [city center in pixels]
   b. n_seeds ← params.n_highway_seeds  [default 6]
   c. FOR i IN 0..n_seeds:
      angle ← i * 360° / n_seeds
      // NOTE: state.length is in METERS (budget). _advance() takes PIXELS.
      state ← RoadState(center.x, center.y, angle,
                        params.highway_max_length, HIGHWAY)
      PUSH queue, state

2. INITIALIZE spatial index:
   a. road_segments ← []          // list of (2,2) numpy arrays
   b. road_midpoints ← []        // list of (x,y) tuples
   c. kdtree ← EMPTY

3. INITIALIZE statistics:
   a. n_highway ← 0
   b. n_street ← 0
   c. n_rejected ← 0

4. WHILE queue NOT EMPTY AND (n_highway + n_street) < params.max_segments:
   a. state ← POP queue (priority by road_class: HIGHWAY first)

   b. IF state.length ≤ 0:
      CONTINUE  // exhausted length budget

   c. // ── Sample production rule ──
      r ← rng.uniform()
      IF state.road_class == HIGHWAY:
         // Cap segment length to highway_segment_m (keeps within 800-1500m range)
         seg_len_m ← min(state.length, params.highway_segment_m)
         seg_len_px ← seg_len_m / grid_spec.cell_size_m

         IF r < params.p_hw_branch:
            // Branch: push two children
            θ ← sample_turn_angle(state, fields, HIGHWAY, rng)
            new_angle_l ← state.angle + θ
            new_angle_r ← state.angle - θ
            // Compute new tips (seg_len_px in PIXELS)
            tip_l ← _advance(state, new_angle_l, seg_len_px, grid_spec)
            tip_r ← _advance(state, new_angle_r, seg_len_px, grid_spec)
            // Check constraints for both
            FOR tip, angle IN [(tip_l, new_angle_l), (tip_r, new_angle_r)]:
               seg ← (state.x, state.y), (tip.x, tip.y)
               accepted, reason ← check_constraints(seg, ...)
               IF accepted:
                  ADD seg to road_segments
                  // Remaining budget = state.length - seg_len_m (in METERS)
                  PUSH RoadState(tip.x, tip.y, angle,
                                 state.length - seg_len_m, HIGHWAY) to queue
                  n_highway ← n_highway + 1
               ELSE:
                  n_rejected ← n_rejected + 1
         ELIF r < params.p_hw_branch + params.p_hw_straight:
            // Continue straight
            tip ← _advance(state, state.angle, seg_len_px, grid_spec)
            seg ← (state.x, state.y), (tip.x, tip.y)
            accepted, reason ← check_constraints(seg, ...)
            IF accepted:
               ADD seg to road_segments
               PUSH RoadState(tip.x, tip.y, state.angle,
                              state.length - seg_len_m, HIGHWAY) to queue
               // Spawn street branch with probability p_street_spawn
               IF rng.uniform() < params.p_street_spawn:
                  street_angle ← state.angle + rng.choice([-90, 90])
                  PUSH RoadState(tip.x, tip.y, street_angle,
                                 params.street_max_length, STREET) to queue
         ELSE:
            // Halt (terminal)
            CONTINUE
      ELSE:  // STREET mode
         // Cap segment length to street_segment_m (keeps within 100-300m range)
         seg_len_m ← min(state.length, params.street_segment_m)
         seg_len_px ← seg_len_m / grid_spec.cell_size_m

         IF r < params.p_st_t:
            // T-junction: draw segment, branch perpendicular, continue
            // F(l_seg) [ + (90°) F(l_seg) ] F(l - 2*l_seg)
            tip_1 ← _advance(state, state.angle, seg_len_px, grid_spec)
            seg_1 ← (state.x, state.y), (tip_1.x, tip_1.y)
            accepted, reason ← check_constraints(seg_1, ...)
            IF NOT accepted:
               n_rejected ← n_rejected + 1
            ELSE:
               ADD seg_1 to road_segments
               n_street ← n_street + 1
               // Perpendicular branch (snap to 90°)
               branch_angle ← state.angle + rng.choice([-90, 90])
               tip_branch ← _advance(tip_1, branch_angle, seg_len_px, grid_spec)
               seg_branch ← (tip_1.x, tip_1.y), (tip_branch.x, tip_branch.y)
               accepted_b, _ ← check_constraints(seg_branch, ...)
               IF accepted_b:
                  ADD seg_branch to road_segments
                  PUSH RoadState(tip_branch.x, tip_branch.y, branch_angle,
                                 state.length - 2 * seg_len_m, STREET) to queue
                  n_street ← n_street + 1
               // Continue straight after junction
               tip_2 ← _advance(tip_1, state.angle, seg_len_px, grid_spec)
               seg_2 ← (tip_1.x, tip_1.y), (tip_2.x, tip_2.y)
               accepted_2, _ ← check_constraints(seg_2, ...)
               IF accepted_2:
                  ADD seg_2 to road_segments
                  PUSH RoadState(tip_2.x, tip_2.y, state.angle,
                                 state.length - 2 * seg_len_m, STREET) to queue
                  n_street ← n_street + 1
               ELSE:
                  n_rejected ← n_rejected + 1
         ELIF r < params.p_st_t + params.p_st_l:
            // L-junction: draw segment, turn 90°, continue
            // F(l_seg) [ + (90°) F(l - l_seg) ]  (or mirror)
            tip_1 ← _advance(state, state.angle, seg_len_px, grid_spec)
            seg_1 ← (state.x, state.y), (tip_1.x, tip_1.y)
            accepted, reason ← check_constraints(seg_1, ...)
            IF NOT accepted:
               n_rejected ← n_rejected + 1
            ELSE:
               ADD seg_1 to road_segments
               n_street ← n_street + 1
               // Turn 90° (left or right, snap to orthogonal)
               turn_dir ← rng.choice([-90, 90])
               new_angle ← state.angle + turn_dir
               remaining_m ← state.length - seg_len_m
               PUSH RoadState(tip_1.x, tip_1.y, new_angle,
                              remaining_m, STREET) to queue
         ELIF r < params.p_st_t + params.p_st_l + params.p_st_straight:
            // Continue straight
            tip ← _advance(state, state.angle, seg_len_px, grid_spec)
            seg ← (state.x, state.y), (tip.x, tip.y)
            accepted, reason ← check_constraints(seg, ...)
            IF accepted:
               ADD seg to road_segments
               PUSH RoadState(tip.x, tip.y, state.angle,
                              state.length - seg_len_m, STREET) to queue
            ELSE:
               n_rejected ← n_rejected + 1
         ELSE:
            // Halt (terminal)
            CONTINUE

   d. // ── Update spatial index ──
      REBUILD kdtree from road_midpoints (every 100 segments for efficiency)

5. CONVERT road_segments to roads_gdf (EPSG:4326)

6. EXTRACT parcels from road network (see §2.8)

7. RETURN (roads_gdf, parcels_gdf)
```

**Helper: advance tip position**:

```python
def _advance(state: RoadState, angle: float, length_px: float,
             grid_spec: GridSpec) -> RoadState:
    """Compute new tip position after advancing length at angle.

    .. note::
        ``length_px`` is in **pixels** (the natural unit for pixel-space
        geometry). Callers must convert from meters: ``length_px = length_m / cell_size_m``.

    Parameters
    ----------
    state : RoadState
        Current state.
    angle : float
        Heading [degrees] (0 = +x/East, 90 = +y/North).
    length_px : float
        Segment length [pixels].
    grid_spec : GridSpec
        Grid georeferencing.

    Returns
    -------
    RoadState
        New state at the tip (length set to 0; caller updates).
    """
    rad = math.radians(angle)
    dx = length_px * math.cos(rad)
    dy = -length_px * math.sin(rad)  # negative: +y is South in pixel coords
    return RoadState(
        x=state.x + dx,
        y=state.y + dy,
        angle=angle,
        length=0,  # caller sets remaining
        road_class=state.road_class,
    )
```

### 2.8 Parcel Extraction (Raster Approach)

From the road graph, extract land parcels using a **raster buffer + connected components** approach:

```python
def extract_parcels(
    road_segments: list[np.ndarray],
    grid_spec: GridSpec,
    road_buffer_m: float = 20.0,
) -> gpd.GeoDataFrame:
    """Extract land parcels from road network.

    Algorithm:
    1. Rasterize road segments onto a binary mask [H,W].
    2. Dilate by road_buffer_m (morphological dilation).
    3. Subtract from city box → buildable mask.
    4. Label connected components (scipy.ndimage.label).
    5. Convert each component to a polygon (raster → vector).
    6. Filter tiny parcels (< min_parcel_area_m2).

    Parameters
    ----------
    road_segments : list of np.ndarray
        List of (2,2) segment arrays in pixel coordinates.
    grid_spec : GridSpec
        Grid georeferencing.
    road_buffer_m : float
        Road buffer width [m] (half-width of road + setback).

    Returns
    -------
    gpd.GeoDataFrame
        Parcel polygons with columns: parcel_id, geometry, area_m2.
    """
    from scipy.ndimage import binary_dilation, label as ndi_label
    from skimage.measure import find_contours  # scikit-image

    # 1. Rasterize roads
    road_mask = np.zeros((grid_spec.H, grid_spec.W), dtype=bool)
    for seg in road_segments:
        _rasterize_line(road_mask, seg[0], seg[1])

    # 2. Dilate (buffer)
    buffer_px = int(math.ceil(road_buffer_m / grid_spec.cell_size_m))
    structure = np.ones((2 * buffer_px + 1, 2 * buffer_px + 1), dtype=bool)
    buffered = binary_dilation(road_mask, structure=structure)

    # 3. Buildable mask (city box minus buffered roads)
    city_mask = np.ones((grid_spec.H, grid_spec.W), dtype=bool)
    buildable = city_mask & ~buffered

    # 4. Label connected components
    labeled, n_components = ndi_label(buildable)

    # 5. Convert to polygons
    parcels = []
    for i in range(1, n_components + 1):
        component = (labeled == i)
        # Find contours
        contours = find_contours(component, 0.5)
        if not contours:
            continue
        # Take largest contour
        contour = max(contours, key=len)
        # Convert pixel coords to geographic
        geo_coords = [
            (grid_spec.pixel_to_lon(p[1]), grid_spec.pixel_to_lat(p[0]))
            for p in contour
        ]
        poly = Polygon(geo_coords)
        # Handle MultiPolygon decomposition (m4 fix)
        if poly.geom_type == "MultiPolygon":
            # Take largest component polygon
            poly = max(poly.geoms, key=lambda g: g.area)
        if poly.is_valid and poly.area > 0:
            area_m2 = _geodesic_area_m2(poly)  # reuse from gba_reader
            parcels.append({
                "parcel_id": len(parcels),
                "geometry": poly,
                "area_m2": area_m2,
            })

    # 6. Filter tiny parcels
    min_area = 500.0  # m²
    parcels = [p for p in parcels if p["area_m2"] >= min_area]

    return gpd.GeoDataFrame(parcels, crs="EPSG:4326")
```

**Line rasterization** (Bresenham, used by `extract_parcels`):

```python
def _rasterize_line(mask: np.ndarray, start: np.ndarray, end: np.ndarray) -> None:
    """Rasterize a line segment onto a binary mask using Bresenham's algorithm.

    Modifies ``mask`` in-place.

    Parameters
    ----------
    mask : np.ndarray [H,W] bool
        Binary mask to rasterize onto.
    start, end : np.ndarray
        Segment endpoints ``[x, y]`` in pixel coordinates.
    """
    H, W = mask.shape
    x0, y0 = int(round(start[0])), int(round(start[1]))
    x1, y1 = int(round(end[0])), int(round(end[1]))
    dx = abs(x1 - x0)
    dy = abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx - dy
    while True:
        if 0 <= x0 < W and 0 <= y0 < H:
            mask[y0, x0] = True
        if x0 == x1 and y0 == y1:
            break
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x0 += sx
        if e2 < dx:
            err += dx
            y0 += sy
```

### 2.9 Parameters

```python
@dataclass
class RoadNetworkParams:
    """Tunable parameters for Parish-Müller road generation.

    Attributes
    ----------
    n_highway_seeds : int
        Number of initial highway seeds radiating from center.
    highway_segment_m : float
        Highway segment length [m]. Each production draws at most this length.
    highway_max_length : float
        Total length budget per highway [m].
    street_segment_m : float
        Street segment length [m]. Each production draws at most this length.
    street_max_length : float
        Total length budget per street [m].
    p_hw_branch : float
        Highway branch probability.
    p_hw_straight : float
        Highway straight continuation probability.
    p_hw_halt : float
        Highway halt probability.
    p_st_t : float
        Street T-junction probability.
    p_st_l : float
        Street L-junction probability.
    p_st_straight : float
        Street straight continuation probability.
    p_st_halt : float
        Street halt probability.
    p_street_spawn : float
        Probability a highway spawns a street branch.
    max_segments : int
        Maximum total road segments (safety cap).
    road_buffer_m : float
        Road buffer width for parcel extraction [m].
    sigma_px : float
        Population density Gaussian spread [pixels] (for goal field).
    """
    n_highway_seeds: int = 6
    highway_segment_m: float = 1000.0
    highway_max_length: float = 10000.0
    street_segment_m: float = 200.0
    street_max_length: float = 2000.0
    p_hw_branch: float = 0.10
    p_hw_straight: float = 0.85
    p_hw_halt: float = 0.05
    p_st_t: float = 0.20
    p_st_l: float = 0.20
    p_st_straight: float = 0.50
    p_st_halt: float = 0.10
    p_street_spawn: float = 0.30
    max_segments: int = 5000
    road_buffer_m: float = 20.0
    sigma_px: float = 50.0

    def __post_init__(self) -> None:
        """Validate probability invariants.

        Raises
        ------
        ValueError
            If highway or street production probabilities do not sum to 1.0
            (within tolerance ``1e-6``).
        """
        hw_sum = self.p_hw_branch + self.p_hw_straight + self.p_hw_halt
        if abs(hw_sum - 1.0) > 1e-6:
            raise ValueError(
                f"Highway probabilities must sum to 1.0, got {hw_sum} "
                f"(p_hw_branch={self.p_hw_branch}, "
                f"p_hw_straight={self.p_hw_straight}, "
                f"p_hw_halt={self.p_hw_halt})"
            )
        st_sum = self.p_st_t + self.p_st_l + self.p_st_straight + self.p_st_halt
        if abs(st_sum - 1.0) > 1e-6:
            raise ValueError(
                f"Street probabilities must sum to 1.0, got {st_sum} "
                f"(p_st_t={self.p_st_t}, p_st_l={self.p_st_l}, "
                f"p_st_straight={self.p_st_straight}, "
                f"p_st_halt={self.p_st_halt})"
            )
```

| Parameter | Type | Range | Default | Effect |
|-----------|------|-------|---------|--------|
| `n_highway_seeds` | int | [3, 12] | 6 | Number of radial highways from center |
| `highway_segment_m` | float | [500, 2000] | 1000 | Highway segment length cap (each production draws ≤ this) |
| `highway_max_length` | float | [5000, 20000] | 10000 | Total highway length budget |
| `street_segment_m` | float | [100, 500] | 200 | Street segment length cap (each production draws ≤ this) |
| `street_max_length` | float | [1000, 5000] | 2000 | Total street length budget |
| `p_hw_branch` | float | [0.05, 0.20] | 0.10 | Highway branching frequency |
| `p_hw_straight` | float | [0.70, 0.90] | 0.85 | Highway straight continuation |
| `p_hw_halt` | float | [0.02, 0.10] | 0.05 | Highway termination |
| `p_st_t` | float | [0.10, 0.30] | 0.20 | Street T-junction frequency |
| `p_st_l` | float | [0.10, 0.30] | 0.20 | Street L-junction frequency |
| `p_st_straight` | float | [0.40, 0.60] | 0.50 | Street straight continuation |
| `p_st_halt` | float | [0.05, 0.20] | 0.10 | Street termination |
| `p_street_spawn` | float | [0.10, 0.50] | 0.30 | Highway→street branching |
| `max_segments` | int | [1000, 20000] | 5000 | Safety cap on total segments |
| `road_buffer_m` | float | [10, 40] | 20 | Road buffer for parcel extraction |
| `sigma_px` | float | [20, 100] | 50 | Population density Gaussian spread [pixels] |

---

## 3. Stage 4: Land Use Zoning (SLEUTH-style Cellular Automaton)

### 3.1 Three Forces Model

Land use is determined by three competing forces (following SLEUTH / Clarke et al. 1997):

| Force | Description | Implementation |
|-------|-------------|----------------|
| **Distance decay** | Commercial core → residential ring → industrial periphery | Radial distance from nearest center modulates class probabilities |
| **Road accessibility** | Development clusters near roads | Road proximity field (distance transform) |
| **Neighbor influence** | Spatial autocorrelation (like attracts like) | CA transition kernel |

### 3.2 Land Use State Space

```python
class LandUse(enum.Enum):
    """Land use classes (compatible with ERA_BY_LANDUSE downstream).

    WATER     — river/lake (impassable, no development)
    COMMERCIAL — commercial/service (core)
    RESIDENTIAL — residential (ring)
    INDUSTRIAL — industrial (periphery)
    VACANT    — undeveloped (transient state)
    """
    WATER = 0
    COMMERCIAL = 1
    RESIDENTIAL = 2
    INDUSTRIAL = 3
    VACANT = 4
```

**State raster**: `landuse_grid: np.ndarray [H,W]` of `LandUse` values.

### 3.3 Distance Decay (Bid-Rent Model)

The **bid-rent curve** (Alonso-Muth-Mills model) determines baseline land use probability as a function of distance from the **nearest urban center** (supports multi-center cities):

```python
def distance_decay_probabilities(
    distance_px: np.ndarray,  # [H,W] distance from nearest center [pixels]
    grid_spec: GridSpec,
) -> np.ndarray:
    """Compute baseline land use probabilities from distance decay.

    Returns [H,W,4] float32 array of probabilities for
    [COMMERCIAL, RESIDENTIAL, INDUSTRIAL, VACANT].

    Model (Gaussian bid-rent curves):
      P(commercial | d) ∝ exp(-d² / 2σ_c²)
      P(residential | d) ∝ exp(-(d - μ_r)² / 2σ_r²)
      P(industrial | d) ∝ exp(-(d_max - d)² / 2σ_i²)  [peaks at periphery]
    """
    distance_m = distance_px * grid_spec.cell_size_m
    distance_km = distance_m / 1000.0

    # Commercial: peaks at center, σ_c = 2 km
    p_commercial = np.exp(-distance_km ** 2 / (2 * 2.0 ** 2))

    # Residential: peaks at 5 km, σ_r = 4 km
    p_residential = np.exp(-(distance_km - 5.0) ** 2 / (2 * 4.0 ** 2))

    # Industrial: peaks at periphery (d_max = radius), σ_i = 5 km
    d_max_km = grid_spec.W / 2 * grid_spec.cell_size_m / 1000.0
    p_industrial = np.exp(-(d_max_km - distance_km) ** 2 / (2 * 5.0 ** 2))

    # VACANT: residual
    p_vacant = 0.1 * np.ones_like(distance_km)

    # Stack and normalize
    probs = np.stack([p_commercial, p_residential, p_industrial, p_vacant], axis=-1)
    probs /= probs.sum(axis=-1, keepdims=True)
    return probs.astype(np.float32)
```

### 3.4 Road Accessibility Field

```python
def compute_road_accessibility(
    road_mask: np.ndarray,  # [H,W] boolean (rasterized roads)
    grid_spec: GridSpec,
) -> np.ndarray:
    """Compute road accessibility field via distance transform.

    Returns [H,W] float32 in [0,1] (1 = on road, →0 with distance).

    Uses scipy.ndimage.distance_transform_edt for Euclidean distance
    transform, then exponential decay.
    """
    from scipy.ndimage import distance_transform_edt

    # Distance from nearest road [pixels]
    distance = distance_transform_edt(~road_mask)  # distance to False (road) cells

    # Exponential decay: accessibility = exp(-d / d_half)
    d_half_px = 500.0 / grid_spec.cell_size_m  # 500m half-life
    accessibility = np.exp(-distance / d_half_px)

    return accessibility.astype(np.float32)
```

### 3.5 SLEUTH-style Growth Rules

Five growth rules (following Clarke et al. 1997, Silva & Clarke 2002):

```python
@dataclass
class SLEUTHParams:
    """Tunable parameters for SLEUTH-style land use CA.

    Attributes
    ----------
    diffusion_coefficient : float
        Spontaneous growth rate (vacant → urban).
    breed_coefficient : float
        New spreading center probability.
    spread_coefficient : float
        Edge growth rate.
    road_coefficient : float
        Road-influenced growth weight.
    slope_resistance : float
        Slope resistance factor (higher = more slope-sensitive).
    n_iterations : int
        Number of CA iterations.
    neighbor_kernel_size : int
        Size of neighbor influence kernel (odd).
    core_radius_m : float
        Commercial core seeding radius [m].
    core_seed_probability : float
        Probability a core cell becomes commercial at initialization.
    road_accessibility_threshold : float
        Minimum road accessibility for Rule 4 (road-influenced growth).
    neighbor_flip_probability : float
        Probability a cell flips to majority neighbor class (Rule 5).
    """
    diffusion_coefficient: float = 0.01
    breed_coefficient: float = 0.05
    spread_coefficient: float = 0.20
    road_coefficient: float = 0.30
    slope_resistance: float = 0.50
    n_iterations: int = 50
    neighbor_kernel_size: int = 3
    core_radius_m: float = 1000.0
    core_seed_probability: float = 0.7
    road_accessibility_threshold: float = 0.3
    neighbor_flip_probability: float = 0.3
```

**Growth rules** (applied per iteration):

```
RULE 1: Spontaneous Growth (Diffusion)
────────────────────────────────────────
FOR each VACANT cell (i,j):
  IF buildability[i,j] > threshold AND slope[i,j] < max_slope:
    p_grow ← diffusion_coefficient * road_accessibility[i,j]
    IF rng.uniform() < p_grow:
      TRANSITION (i,j) → urban class (sampled from distance decay)

RULE 2: New Spreading Centers (Breed)
────────────────────────────────────────
FOR each VACANT cell (i,j):
  n_urban_neighbors ← count urban cells in kernel
  IF n_urban_neighbors >= 2:
    p_breed ← breed_coefficient * road_accessibility[i,j]
    IF rng.uniform() < p_breed:
      TRANSITION (i,j) → COMMERCIAL (new center)

RULE 3: Edge Growth (Spread)
────────────────────────────────────────
FOR each VACANT cell (i,j):
  n_urban_neighbors ← count urban cells in kernel
  IF n_urban_neighbors >= 1:
    p_spread ← spread_coefficient * (n_urban_neighbors / kernel_size²)
    IF rng.uniform() < p_spread:
      TRANSITION (i,j) → same class as majority neighbor

RULE 4: Road-Influenced Growth
────────────────────────────────────────
FOR each VACANT cell (i,j) within road_influence_distance of a road:
  p_road ← road_coefficient * road_accessibility[i,j]
  IF rng.uniform() < p_road:
    TRANSITION (i,j) → urban class (sampled from distance decay)

RULE 5: Neighbor Influence (Spatial Autocorrelation)
────────────────────────────────────────
FOR each cell (i,j):
  neighbor_counts ← histogram of classes in kernel
  p_same ← neighbor_counts[current_class] / kernel_size²
  IF p_same < 0.5 AND rng.uniform() < neighbor_flip_probability:
    TRANSITION (i,j) → majority neighbor class
```

### 3.6 Cellular Automaton Transition

.. note::
   **Vectorized implementation**: The reference Python implementation below
   uses a double ``for`` loop for clarity. The production implementation
   MUST vectorize using ``scipy.ndimage.uniform_filter`` for neighbor
   counts and boolean masking for rule application. A 300×300 grid × 50
   iterations double-loop runs in minutes; the vectorized version runs in
   seconds. See §5.2 for the vectorized reference.

```python
def ca_transition(
    landuse_grid: np.ndarray,
    fields: GlobalGoals,
    road_accessibility: np.ndarray,
    buildability: np.ndarray,
    slope_map: np.ndarray,
    distance_decay: np.ndarray,
    params: SLEUTHParams,
    rng: np.random.Generator,
) -> np.ndarray:
    """Single CA iteration — apply all five growth rules.

    Parameters
    ----------
    landuse_grid : np.ndarray [H,W]
        Current land use grid (LandUse values).
    fields : GlobalGoals
        Top-down guidance fields.
    road_accessibility : np.ndarray [H,W]
        Road accessibility field [0,1].
    buildability : np.ndarray [H,W]
        Construction suitability [0,1].
    slope_map : np.ndarray [H,W]
        Slope angle [degrees].
    distance_decay : np.ndarray [H,W,4]
        Baseline land use probabilities from distance decay.
    params : SLEUTHParams
        CA parameters.
    rng : np.random.Generator
        Random number generator.

    Returns
    -------
    np.ndarray [H,W]
        Updated land use grid.
    """
    from scipy.ndimage import uniform_filter

    H, W = landuse_grid.shape
    new_grid = landuse_grid.copy()

    # Precompute urban neighbor count (for rules 2, 3, 5)
    is_urban = (landuse_grid != LandUse.WATER.value) & (landuse_grid != LandUse.VACANT.value)
    urban_count = uniform_filter(is_urban.astype(np.float32),
                                  size=params.neighbor_kernel_size,
                                  mode='constant') * (params.neighbor_kernel_size ** 2)

    # Slope resistance factor (vectorized)
    slope_factor = 1.0 - params.slope_resistance * (slope_map / 45.0)
    slope_factor = np.clip(slope_factor, 0.0, 1.0)

    # --- VECTORIZED RULE APPLICATION (production implementation) ---
    # The following double-loop is the REFERENCE implementation.
    # Production code MUST replace this with vectorized operations:
    #
    # 1. Compute masks for each condition:
    #    - vacant_mask: (landuse_grid == VACANT) & (buildability >= 0.1)
    #    - urban_mask: is_urban & (buildability >= 0.1)
    #    - water_mask: landuse_grid == WATER
    #
    # 2. For each rule, compute probability raster p_rule[mask] and compare
    #    against a uniform random raster rng.random((H,W)).
    #
    # 3. Apply transitions via boolean indexing:
    #    new_grid[rule_mask] = sampled_classes[rule_mask]
    #
    # 4. Rule priority: apply rules 1→4 (vacant) then rule 5 (urban),
    #    using mutually-exclusive masks to prevent double-transitions.
    #
    # Reference double-loop (DO NOT use in production — too slow):
    for j in range(H):
        for i in range(W):
            current = LandUse(landuse_grid[j, i])

            # Water is immutable
            if current == LandUse.WATER:
                continue

            # Unbuildable cells stay vacant
            if buildability[j, i] < 0.1:
                new_grid[j, i] = LandUse.VACANT.value
                continue

            sf = slope_factor[j, i]

            if current == LandUse.VACANT:
                # Rule 1: Spontaneous growth
                p_grow = params.diffusion_coefficient * road_accessibility[j, i] * sf
                if rng.uniform() < p_grow:
                    # Sample class from distance decay
                    probs = distance_decay[j, i]
                    new_class = _sample_class(probs, rng)
                    new_grid[j, i] = new_class.value
                    continue

                # Rule 2: New spreading center
                if urban_count[j, i] >= 2:
                    p_breed = params.breed_coefficient * road_accessibility[j, i]
                    if rng.uniform() < p_breed:
                        new_grid[j, i] = LandUse.COMMERCIAL.value
                        continue

                # Rule 3: Edge growth
                if urban_count[j, i] >= 1:
                    p_spread = params.spread_coefficient * (urban_count[j, i] / params.neighbor_kernel_size ** 2)
                    if rng.uniform() < p_spread:
                        new_grid[j, i] = _majority_neighbor_class(landuse_grid, i, j, params.neighbor_kernel_size)
                        continue

                # Rule 4: Road-influenced growth
                if road_accessibility[j, i] > params.road_accessibility_threshold:
                    p_road = params.road_coefficient * road_accessibility[j, i] * sf
                    if rng.uniform() < p_road:
                        probs = distance_decay[j, i]
                        new_class = _sample_class(probs, rng)
                        new_grid[j, i] = new_class.value
                        continue

            else:
                # Rule 5: Neighbor influence (spatial autocorrelation)
                # Already urban — check if should flip to majority
                neighbor_class = _majority_neighbor_class(landuse_grid, i, j, params.neighbor_kernel_size)
                if neighbor_class != current:
                    same_count = _count_same_neighbors(landuse_grid, i, j, current, params.neighbor_kernel_size)
                    p_same = same_count / params.neighbor_kernel_size ** 2
                    if p_same < 0.5 and rng.uniform() < params.neighbor_flip_probability:
                        new_grid[j, i] = neighbor_class.value

    return new_grid
```

**Helper: sample class from probability vector** (used by Rules 1, 4):

```python
def _sample_class(probs: np.ndarray, rng: np.random.Generator) -> LandUse:
    """Sample a LandUse class from a probability vector.

    Parameters
    ----------
    probs : np.ndarray [4]
        Probabilities for [COMMERCIAL, RESIDENTIAL, INDUSTRIAL, VACANT].
    rng : np.random.Generator
        Random number generator.

    Returns
    -------
    LandUse
        Sampled land use class (never VACANT — resamples if VACANT drawn).
    """
    r = rng.uniform()
    cumulative = 0.0
    for i, p in enumerate(probs):
        cumulative += p
        if r < cumulative:
            cls = LandUse(i)
            # Never transition TO vacant — resample among urban classes
            if cls == LandUse.VACANT:
                return _sample_class(
                    np.array([probs[0], probs[1], probs[2], 0.0], dtype=np.float32),
                    rng,
                )
            return cls
    return LandUse.RESIDENTIAL  # fallback
```

**Helper: majority neighbor class** (used by Rules 3, 5):

```python
def _majority_neighbor_class(
    landuse_grid: np.ndarray,
    i: int,
    j: int,
    kernel_size: int,
) -> LandUse:
    """Find the majority land use class in a cell's neighborhood.

    Parameters
    ----------
    landuse_grid : np.ndarray [H,W]
        Land use grid.
    i, j : int
        Cell column and row.
    kernel_size : int
        Kernel size (odd).

    Returns
    -------
    LandUse
        Majority class in the ``kernel_size × kernel_size`` neighborhood
        (excluding WATER cells). Ties broken by lowest enum value.
    """
    H, W = landuse_grid.shape
    half = kernel_size // 2
    i0, i1 = max(0, i - half), min(W, i + half + 1)
    j0, j1 = max(0, j - half), min(H, j + half + 1)
    neighborhood = landuse_grid[j0:j1, i0:i1]
    # Exclude water from majority vote
    counts = np.bincount(neighborhood.ravel(), minlength=5)[:5]
    counts[LandUse.WATER.value] = 0
    if counts.sum() == 0:
        return LandUse.VACANT
    return LandUse(int(np.argmax(counts)))
```

**Helper: count same-class neighbors** (used by Rule 5):

```python
def _count_same_neighbors(
    landuse_grid: np.ndarray,
    i: int,
    j: int,
    cls: LandUse,
    kernel_size: int,
) -> int:
    """Count neighbors of the same land use class.

    Parameters
    ----------
    landuse_grid : np.ndarray [H,W]
        Land use grid.
    i, j : int
        Cell column and row.
    cls : LandUse
        Class to count.
    kernel_size : int
        Kernel size (odd).

    Returns
    -------
    int
        Number of cells in the ``kernel_size × kernel_size`` neighborhood
        (including center) that match ``cls``.
    """
    H, W = landuse_grid.shape
    half = kernel_size // 2
    i0, i1 = max(0, i - half), min(W, i + half + 1)
    j0, j1 = max(0, j - half), min(H, j + half + 1)
    neighborhood = landuse_grid[j0:j1, i0:i1]
    return int(np.sum(neighborhood == cls.value))
```

### 3.7 CA Smoothing (Neighbor Majority Kernel)

```python
def ca_smooth(
    landuse_grid: np.ndarray,
    kernel_size: int = 5,
) -> np.ndarray:
    """Apply neighbor majority kernel for spatial autocorrelation.

    Removes salt-and-pepper noise by assigning each cell to the majority
    class in its neighborhood. Water cells are preserved.

    Parameters
    ----------
    landuse_grid : np.ndarray [H,W]
        Land use grid.
    kernel_size : int
        Kernel size (odd). Default 5.

    Returns
    -------
    np.ndarray [H,W]
        Smoothed land use grid.
    """
    from scipy.ndimage import median_filter

    # Median filter (mode for categorical) — preserves water
    smoothed = median_filter(landuse_grid, size=kernel_size, mode='nearest')
    return smoothed
```

### 3.8 Full CA Pipeline

```python
def generate_landuse_zoning(
    grid_spec: GridSpec,
    road_mask: np.ndarray,
    fields: GlobalGoals,
    buildability: np.ndarray,
    slope_map: np.ndarray,
    river_mask: np.ndarray,
    center_lons: np.ndarray,
    center_lats: np.ndarray,
    params: SLEUTHParams,
    rng: np.random.Generator,
) -> gpd.GeoDataFrame:
    """Generate land use zoning via SLEUTH-style cellular automaton.

    Parameters
    ----------
    grid_spec : GridSpec
        Grid georeferencing.
    road_mask : np.ndarray [H,W]
        Rasterized road network (boolean).
    fields : GlobalGoals
        Top-down guidance fields.
    buildability : np.ndarray [H,W]
        Construction suitability [0,1].
    slope_map : np.ndarray [H,W]
        Slope angle [degrees].
    river_mask : np.ndarray [H,W]
        Water mask (boolean).
    center_lons : np.ndarray
        Longitudes of urban center(s) [deg]. Length 1 for single-center,
        length ``n_centers`` for multi-center.
    center_lats : np.ndarray
        Latitudes of urban center(s) [deg].
    params : SLEUTHParams
        CA parameters.
    rng : np.random.Generator
        Random number generator.

    Returns
    -------
    gpd.GeoDataFrame
        Land use polygons with columns: landuse_id, geometry, landuse.
        Compatible with generate_buildings() ERA_BY_LANDUSE.
    """
    H, W = grid_spec.H, grid_spec.W

    # 1. Initialize grid
    landuse_grid = np.full((H, W), LandUse.VACANT.value, dtype=np.int32)
    landuse_grid[river_mask] = LandUse.WATER.value

    # 2. Compute distance decay field (multi-center: distance to NEAREST center)
    ys, xs = np.mgrid[0:H, 0:W]
    # Convert all centers to pixel coordinates
    center_xs = (center_lons - grid_spec.center_lon) / grid_spec.cell_size_deg_lon + grid_spec.W / 2
    center_ys = (grid_spec.center_lat - center_lats) / grid_spec.cell_size_deg_lat + grid_spec.H / 2
    # Distance to nearest center (multi-center support)
    distance_px = np.full((H, W), np.inf, dtype=np.float32)
    for cx, cy in zip(center_xs, center_ys):
        d = np.sqrt((xs - cx) ** 2 + (ys - cy) ** 2)
        distance_px = np.minimum(distance_px, d)
    # Fallback: if no centers provided, use grid center
    if np.isinf(distance_px).any():
        center_x, center_y = W / 2, H / 2
        distance_px = np.sqrt((xs - center_x) ** 2 + (ys - center_y) ** 2)
    distance_decay = distance_decay_probabilities(distance_px, grid_spec)

    # 3. Compute road accessibility
    road_accessibility = compute_road_accessibility(road_mask, grid_spec)

    # 4. Seed initial commercial core (cells within core_radius_m of nearest center)
    core_radius_px = params.core_radius_m / grid_spec.cell_size_m
    core_mask = (distance_px < core_radius_px) & ~river_mask
    # Vectorized core seeding (replaces double-loop)
    core_random = rng.random((H, W))
    landuse_grid[core_mask & (core_random < params.core_seed_probability)] = LandUse.COMMERCIAL.value

    # 5. Run CA iterations
    for iteration in range(params.n_iterations):
        landuse_grid = ca_transition(
            landuse_grid, fields, road_accessibility,
            buildability, slope_map, distance_decay, params, rng,
        )

    # 6. Final smoothing pass
    landuse_grid = ca_smooth(landuse_grid, kernel_size=5)

    # 7. Vectorize to polygons
    landuse_gdf = _vectorize_landuse(landuse_grid, grid_spec, river_mask)

    return landuse_gdf
```

### 3.9 Vectorization (Raster → Polygons)

```python
def _vectorize_landuse(
    landuse_grid: np.ndarray,
    grid_spec: GridSpec,
    river_mask: np.ndarray,
) -> gpd.GeoDataFrame:
    """Vectorize land use raster to polygons.

    Groups contiguous cells of the same class into polygons.
    Uses skimage.measure.find_contours for each class.

    Returns
    -------
    gpd.GeoDataFrame
        Land use polygons with columns: landuse_id, geometry, landuse.
    """
    from skimage.measure import find_contours

    landuse_map = {
        LandUse.COMMERCIAL.value: "commercial",
        LandUse.RESIDENTIAL.value: "residential",
        LandUse.INDUSTRIAL.value: "industrial",
    }

    polygons = []
    for class_value, class_name in landuse_map.items():
        # Binary mask for this class
        class_mask = (landuse_grid == class_value).astype(np.float32)
        if not class_mask.any():
            continue
        # Find contours
        contours = find_contours(class_mask, 0.5)
        for contour in contours:
            # Convert pixel coords to geographic
            geo_coords = [
                (grid_spec.pixel_to_lon(p[1]), grid_spec.pixel_to_lat(p[0]))
                for p in contour
            ]
            if len(geo_coords) < 3:
                continue
            poly = Polygon(geo_coords)
            # Handle open/invalid polygons (m3 fix)
            if not poly.is_valid:
                poly = poly.buffer(0)  # fix self-intersection
            # Handle MultiPolygon decomposition (m4 fix)
            if poly.geom_type == "MultiPolygon":
                # Take largest component
                poly = max(poly.geoms, key=lambda g: g.area)
            if poly.is_valid and poly.area > 0:
                polygons.append({
                    "landuse_id": len(polygons),
                    "geometry": poly,
                    "landuse": class_name,
                })

    # Degenerate case: no polygons found (m2 fix)
    if not polygons:
        # Fallback: return single residential polygon covering the city box
        city_poly = shapely_box(
            grid_spec.pixel_to_lon(0), grid_spec.pixel_to_lat(grid_spec.H),
            grid_spec.pixel_to_lon(grid_spec.W), grid_spec.pixel_to_lat(0),
        )
        polygons = [{
            "landuse_id": 0,
            "geometry": city_poly,
            "landuse": "residential",
        }]

    return gpd.GeoDataFrame(polygons, crs="EPSG:4326")
```

### 3.10 Parameters

| Parameter | Type | Range | Default | Effect |
|-----------|------|-------|---------|--------|
| `diffusion_coefficient` | float | [0.001, 0.05] | 0.01 | Spontaneous growth rate |
| `breed_coefficient` | float | [0.01, 0.10] | 0.05 | New spreading center probability |
| `spread_coefficient` | float | [0.10, 0.40] | 0.20 | Edge growth rate |
| `road_coefficient` | float | [0.10, 0.50] | 0.30 | Road-influenced growth weight |
| `slope_resistance` | float | [0.10, 0.80] | 0.50 | Slope sensitivity |
| `n_iterations` | int | [20, 100] | 50 | CA iterations (more = more growth) |
| `neighbor_kernel_size` | int | [3, 7] (odd) | 3 | Neighbor influence kernel |
| `commercial_sigma_km` | float | [1.0, 4.0] | 2.0 | Commercial core spread |
| `residential_mu_km` | float | [3.0, 8.0] | 5.0 | Residential ring center |
| `residential_sigma_km` | float | [2.0, 6.0] | 4.0 | Residential ring spread |
| `industrial_sigma_km` | float | [3.0, 8.0] | 5.0 | Industrial periphery spread |
| `road_influence_half_life_m` | float | [200, 1000] | 500 | Road accessibility decay |
| `core_radius_m` | float | [500, 2000] | 1000 | Commercial core seeding radius [m] |
| `core_seed_probability` | float | [0.3, 0.9] | 0.7 | Probability a core cell becomes commercial |
| `road_accessibility_threshold` | float | [0.1, 0.5] | 0.3 | Min road accessibility for Rule 4 |
| `neighbor_flip_probability` | float | [0.1, 0.5] | 0.3 | Probability of flipping to majority neighbor |

---

## 4. Integration with Existing Pipeline

### 4.1 Modified `virtual_city.py` API

```python
@dataclass
class VirtualCityConfig:
    # ... existing fields ...
    cell_size_m: float = 100.0        # NEW: raster resolution
    road_params: RoadNetworkParams = field(default_factory=RoadNetworkParams)  # NEW
    sleuth_params: SLEUTHParams = field(default_factory=SLEUTHParams)  # NEW


def generate_virtual_city(
    config: VirtualCityConfig,
    rng: np.random.Generator | None = None,
) -> VirtualCityData:
    """Generate a complete virtual city.

    NEW pipeline:
      Stage 1-2: _generate_terrain(config) -> (heightmap, river_mask, slope_map, buildability)
      Stage 3:   _generate_road_network(config, terrain) -> (roads, parcels)
      Stage 4:   _generate_landuse(config, terrain, roads, centers) -> landuse
    """
    if rng is None:
        rng = np.random.default_rng(config.seed)

    # Stage 1-2: Terrain generation
    heightmap, river_mask, slope_map, buildability = _generate_terrain(config, rng)

    # Stage 3: Road network (Parish-Müller L-system)
    grid_spec = compute_grid_spec(
        config.center_lon, config.center_lat,
        config.radius_km, config.cell_size_m,
    )
    fields = _assemble_global_goals(grid_spec, heightmap, river_mask,
                                     slope_map, config, rng)
    constraints = LocalConstraints()  # defaults
    roads, parcels = generate_road_network(
        grid_spec, fields, constraints, config.road_params, rng,
    )

    # Stage 4: Land use zoning (SLEUTH-style CA)
    road_mask = _rasterize_roads(roads, grid_spec)
    landuse = generate_landuse_zoning(
        grid_spec, road_mask, fields, buildability,
        slope_map, river_mask, config.center_lons, config.center_lats,
        config.sleuth_params, rng,
    )

    # Existing: buildings, demographics, weather
    buildings, center_lons, center_lats = _generate_building_stock(config, rng)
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

**Road rasterization** (used by `generate_virtual_city`):

```python
def _rasterize_roads(roads_gdf: gpd.GeoDataFrame, grid_spec: GridSpec) -> np.ndarray:
    """Rasterize road GeoDataFrame onto a binary mask.

    Parameters
    ----------
    roads_gdf : gpd.GeoDataFrame
        Road network with LineString geometries (EPSG:4326).
    grid_spec : GridSpec
        Grid georeferencing.

    Returns
    -------
    np.ndarray [H,W] bool
        Binary road mask.
    """
    from shapely.geometry import LineString

    road_mask = np.zeros((grid_spec.H, grid_spec.W), dtype=bool)
    for geom in roads_gdf.geometry:
        if geom is None:
            continue
        if geom.geom_type == "MultiLineString":
            for line in geom.geoms:
                _rasterize_linestring(line, road_mask, grid_spec)
        elif geom.geom_type == "LineString":
            _rasterize_linestring(geom, road_mask, grid_spec)
    return road_mask


def _rasterize_linestring(
    line: LineString, road_mask: np.ndarray, grid_spec: GridSpec
) -> None:
    """Rasterize a single LineString onto a binary mask."""
    coords = np.array(line.coords)
    # Convert geographic to pixel coordinates
    px = (coords[:, 0] - grid_spec.center_lon) / grid_spec.cell_size_deg_lon + grid_spec.W / 2
    py = (grid_spec.center_lat - coords[:, 1]) / grid_spec.cell_size_deg_lat + grid_spec.H / 2
    for k in range(len(px) - 1):
        _rasterize_line(road_mask, np.array([px[k], py[k]]), np.array([px[k + 1], py[k + 1]]))
```

**Global goals assembly** (used by `generate_virtual_city`):

```python
def _assemble_global_goals(
    grid_spec: GridSpec,
    heightmap: np.ndarray,
    river_mask: np.ndarray,
    slope_map: np.ndarray,
    config: VirtualCityConfig,
    rng: np.random.Generator,
) -> GlobalGoals:
    """Assemble top-down guidance fields for road growth.

    Parameters
    ----------
    grid_spec : GridSpec
        Grid georeferencing.
    heightmap : np.ndarray [H,W]
        Elevation [m].
    river_mask : np.ndarray [H,W]
        Water mask (boolean).
    slope_map : np.ndarray [H,W]
        Slope angle [degrees].
    config : VirtualCityConfig
        City configuration (for cluster centers).
    rng : np.random.Generator
        Random number generator.

    Returns
    -------
    GlobalGoals
        Assembled guidance fields.
    """
    # Synthesize population density from cluster centers
    # (cluster centers are derived from the Neyman-Thomas process)
    # For now, use a radial Gaussian centered on the city center
    ys, xs = np.mgrid[0:grid_spec.H, 0:grid_spec.W]
    center_x, center_y = grid_spec.W / 2, grid_spec.H / 2
    distance_px = np.sqrt((xs - center_x) ** 2 + (ys - center_y) ** 2)
    sigma_px = config.road_params.sigma_px
    population_density = np.exp(-distance_px ** 2 / (2 * sigma_px ** 2))
    population_density = population_density.astype(np.float32)

    water_avoidance = (~river_mask).astype(np.float32)
    max_slope = 15.0
    slope_tolerance = 1.0 - np.clip(slope_map / max_slope, 0, 1).astype(np.float32)

    return GlobalGoals(
        population_density=population_density,
        water_avoidance=water_avoidance,
        slope_tolerance=slope_tolerance,
    )
```

### 4.2 Downstream Compatibility

| Consumer | Required columns | Provided by new generator |
|----------|----------------|--------------------------|
| `connect_buildings_to_roads()` | `roads.geometry` (LineString) | ✅ roads_gdf |
| `generate_buildings()` ERA_BY_LANDUSE | `landuse.geometry` (Polygon), `landuse.landuse` (str) | ✅ landuse_gdf |
| `tile.py` (pmtiles) | `roads.geometry`, `landuse.geometry` | ✅ both GeoDataFrames |

**No changes required** to `pipeline.py`, `connector.py`, `building_factory.py`, or `gpkg_writer.py`.

### 4.3 Output Schema

```python
# roads_gdf (EPSG:4326)
# ├── road_id: int
# ├── geometry: LineString
# ├── highway: str  ("highway" | "street")
# └── length_m: float

# landuse_gdf (EPSG:4326)
# ├── landuse_id: int
# ├── geometry: Polygon
# └── landuse: str  ("commercial" | "residential" | "industrial")
```

### 4.4 Backward Incompatibility Notice

.. warning::
   **Breaking change**: The `highway` column values change from
   ``{"primary", "secondary", "residential"}`` (old grid generator) to
   ``{"highway", "street"}`` (new L-system generator).

   **Affected test**: ``tests/composer/test_virtual_city.py:202-204`` asserts:
   ```python
   assert set(data.roads["highway"].unique()).issubset(
       {"primary", "secondary", "residential"}
   )
   ```
   This assertion MUST be updated to:
   ```python
   assert set(data.roads["highway"].unique()).issubset(
       {"highway", "street"}
   )
   ```

   **Downstream impact**: ``connect_buildings_to_roads()`` only uses
   ``roads.geometry`` (LineString) — the ``highway`` column is NOT consumed
   by the connector. No other downstream code depends on the old values.

---

## 5. Implementation Details

### 5.1 Dependencies

| Package | Purpose | Already in project? |
|---------|---------|-------------------|
| `numpy` | Raster operations, RNG | ✅ |
| `scipy.ndimage` | Distance transform, connected components, dilation | ✅ |
| `scipy.spatial.cKDTree` | Spatial index for road constraints | ✅ |
| `skimage.measure` | `find_contours` for vectorization | ❌ NEW |
| `shapely` | Polygon/LineString geometry | ✅ |
| `geopandas` | GeoDataFrame output | ✅ |

**New dependency**: `scikit-image` (for `find_contours`). Add to `pyproject.toml`:

```toml
[project.dependencies]
scikit-image = ">=0.22"
```

.. note::
   **Alternative**: ``rasterio.features.shapes`` could replace
   ``skimage.measure.find_contours`` for the raster→vector step, but
   ``rasterio.features.shapes`` returns ALL shapes (including tiny
   artifacts) and requires careful filtering. ``skimage.measure.find_contours``
   gives cleaner contour extraction with level-set control. Since
   ``scikit-image`` is lightweight and already a common companion to
   ``scipy``, prefer ``skimage``. If dependency bloat is a concern,
   ``rasterio`` (already available via ``geopandas``/``pyogrio``) is
   the fallback.

### 5.2 Performance Considerations

| Operation | Complexity | Optimization |
|-----------|-----------|--------------|
| L-system interpretation | O(n_segments) | Frontier queue, incremental KDTree rebuild |
| Constraint checking | O(1) amortized | Spatial hash for self-intersection (last 100 segments) |
| CA iteration | O(H×W) per iteration | **Vectorized** with ``scipy.ndimage.uniform_filter`` + boolean masking |
| Vectorization | O(H×W) | `find_contours` per class |
| Total (medium city, ~50km²) | ~2-5s | Acceptable for offline generation |

.. note::
   **CA vectorization**: The reference ``ca_transition`` implementation
   uses a double ``for`` loop for clarity. The production implementation
   MUST vectorize: a 300×300 grid × 50 iterations double-loop runs in
   ~3-5 minutes; the vectorized version (``uniform_filter`` for neighbor
   counts, boolean masks for rule application) runs in ~2-3 seconds.
   See §3.6 for the vectorization strategy.

### 5.3 Coordinate System Handling

All internal computation uses **pixel coordinates** (integer grid indices). Conversion to EPSG:4326 happens only at the final GeoDataFrame construction step. This avoids repeated pyproj calls during L-system interpretation.

**Meters ↔ pixels conversion**: All length quantities in parameter classes are in **meters**. The ``RoadState.length`` budget is in meters. Conversion to pixels happens at the ``_advance()`` call site:

```python
length_px = length_m / grid_spec.cell_size_m
```

``_advance()`` always takes pixels. ``check_constraints()`` converts back via ``length_m = length_px * grid_spec.cell_size_m``.

```python
def _pixel_to_geo_coords(
    pixels: np.ndarray,  # (N, 2) pixel coordinates
    grid_spec: GridSpec,
) -> np.ndarray:
    """Batch convert pixel coordinates to geographic (lon, lat).

    Parameters
    ----------
    pixels : np.ndarray (N, 2)
        Pixel coordinates (x, y).
    grid_spec : GridSpec
        Grid georeferencing.

    Returns
    -------
    np.ndarray (N, 2)
        Geographic coordinates (lon, lat).
    """
    lons = grid_spec.center_lon + (pixels[:, 0] - grid_spec.W / 2) * grid_spec.cell_size_deg_lon
    lats = grid_spec.center_lat - (pixels[:, 1] - grid_spec.H / 2) * grid_spec.cell_size_deg_lat
    return np.column_stack([lons, lats])
```

### 5.4 Determinism & Reproducibility

- All randomness via explicit `np.random.Generator` (seeded from `config.seed`).
- No `hash()` calls (non-deterministic across Python processes).
- L-system rule selection via `rng.uniform()` — deterministic given seed.
- CA transitions via `rng.uniform()` — deterministic given seed.
- **Same seed + same config → byte-identical output** (verified by test).

### 5.5 Degenerate Case Handling

The following degenerate cases are handled with explicit fallbacks:

| Degenerate case | Fallback behavior |
|-----------------|-------------------|
| All highway seeds rejected (constraints too strict) | Log warning; proceed with streets only. If no streets spawned, return empty roads_gdf with correct schema (same as current fallback). |
| No streets spawned from highways | Roads consist of highways only — valid output. |
| `find_contours` returns empty for a class | Skip that class (no polygons generated). |
| `find_contours` returns open/invalid polygon | Apply `poly.buffer(0)` to fix self-intersection; if still invalid, skip. |
| `find_contours` returns MultiPolygon | Decompose and take largest component polygon. |
| CA produces single-class city | Distance decay guarantees multi-class; if still single-class after smoothing, log warning. |
| Land use doesn't cover all parcels | Fallback: assign nearest land use polygon to uncovered buildings (downstream in `generate_buildings`). |
| Multi-center with `n_centers > 1` | Distance decay uses distance to NEAREST center; core seeding applies to all centers. |

---

## 6. Testing Strategy

| Test | Type | Assertion |
|------|------|-----------|
| `test_road_network_basic` | Unit | Roads generated, all within bounds, no self-intersections |
| `test_road_network_hierarchy` | Unit | Highway segments longer than street segments (mean) |
| `test_road_network_avoids_water` | Unit | No road segment intersects river_mask |
| `test_road_network_avoids_slope` | Unit | No road segment on slope > max_slope |
| `test_road_network_reproducible` | Unit | Same seed → identical road network |
| `test_road_network_highway_values` | Unit | `highway` column values ⊆ `{"highway", "street"}` (updated) |
| `test_parcel_extraction` | Unit | Parcels cover city box minus roads, no overlaps |
| `test_parcel_multipolygon` | Unit | MultiPolygon components decomposed correctly |
| `test_landuse_zoning_basic` | Unit | All three classes present, water preserved |
| `test_landuse_distance_decay` | Unit | Commercial fraction decreases with distance from center |
| `test_landuse_road_influence` | Unit | Urban fraction higher near roads |
| `test_landuse_reproducible` | Unit | Same seed → identical land use grid |
| `test_landuse_multicenter` | Unit | Multi-center: distance decay uses nearest center |
| `test_landuse_degenerate`` | Unit | Empty contours → fallback polygon; invalid polygons handled |
| `test_ca_vectorized_matches_reference` | Unit | Vectorized CA produces same output as reference double-loop |
| `test_probability_sum_validation` | Unit | `RoadNetworkParams`/`SLEUTHParams` with bad probs raise `ValueError` |
| `test_connector_compatible` | Unit | `connect_buildings_to_roads()` runs without error |
| `test_building_factory_compatible` | Unit | `generate_buildings()` ERA_BY_LANDUSE works |
| `test_compose_virtual_procedural` | Integration | End-to-end: gpkg + meta.json exist, forge loads |
| `test_compose_virtual_scale_sweep` | Integration | tiny→xlarge: road/landuse counts scale monotonically |

---

## 7. Risk Assessment

| Risk | Likelihood | Impact | Mitigation |
|------|-----------|--------|------------|
| L-system produces disconnected road network | Medium | Buildings can't connect to roads | Ensure highway seeds reach all clusters; fallback: connect isolated components |
| CA produces single-class city (no variety) | Low | Unrealistic zoning | Distance decay guarantees multi-class; verify with test |
| `scikit-image` dependency bloat | Low | Added dependency | Only `find_contours` used; could replace with `rasterio.features.shapes` if needed |
| Performance on xlarge cities (100km radius) | Medium | Slow generation | Cap `max_segments`; use coarser `cell_size_m` for xlarge |
| Self-intersection check O(n²) | Medium | Slow for large networks | Spatial hash approximation (last 100 segments) |
| Vectorization produces invalid polygons | Low | GeoDataFrame write fails | `poly.buffer(0)` fix; filter invalid polygons; MultiPolygon decomposition |
| Land use doesn't cover all parcels | Medium | Some buildings have no land use | Fallback: assign nearest land use polygon |
| CA double-loop too slow in production | **High** (if not vectorized) | Generation takes minutes | **MUST vectorize** — see §3.6, §5.2 |
| Highway branch segments exceed stated range | **Fixed** | — | Segment length capped to `highway_segment_m` |
| Unit mismatch (meters vs pixels) | **Fixed** | — | `RoadState.length` in meters; convert at `_advance()` call site |

---

## 8. Implementation Order

1. **`composer/procedural_city.py`** — new module containing:
   - `GridSpec` dataclass
   - `compute_grid_spec()` helper
   - Stage 3: `generate_road_network()`, `extract_parcels()`, helpers
   - Stage 4: `generate_landuse_zoning()`, `ca_transition()`, `ca_smooth()`, helpers
   - `RoadNetworkParams`, `SLEUTHParams`, `LocalConstraints` dataclasses
   - `RoadState`, `RoadClass`, `LandUse` types
   - Public API (see §8.1)

2. **`composer/virtual_city.py`** — modify:
   - Add `cell_size_m`, `road_params`, `sleuth_params` to `VirtualCityConfig`
   - Replace `_generate_road_network()` body with call to `procedural_city.generate_road_network()`
   - Replace `_generate_landuse()` body with call to `procedural_city.generate_landuse_zoning()`
   - Add `_generate_terrain()` (Stage 1-2) — or import from separate module
   - Update `load_virtual_config()` to pass `n_centers` through

3. **`pyproject.toml`** — add `scikit-image` dependency

4. **`tests/composer/test_procedural_city.py`** — full test suite

5. **`tests/composer/test_virtual_city.py`** — update highway assertion (§4.4)

6. **`data/config/virtual/*.yaml`** — add procedural parameters (optional overrides)

### 8.1 Public API (``procedural_city.py``)

.. note::
   The new ``procedural_city.py`` module exposes the following public
   API. All other helpers are prefixed ``_`` (private).

```python
# composer/procedural_city.py
__all__ = [
    # Types
    "GridSpec",
    "RoadClass",
    "RoadState",
    "LandUse",
    "GlobalGoals",
    "LocalConstraints",
    # Parameters
    "RoadNetworkParams",
    "SLEUTHParams",
    # Stage 3: Road Network
    "compute_grid_spec",
    "synthesize_population_density",
    "evaluate_goal",
    "sample_turn_angle",
    "check_constraints",
    "generate_road_network",
    "extract_parcels",
    # Stage 4: Land Use
    "distance_decay_probabilities",
    "compute_road_accessibility",
    "ca_transition",
    "ca_smooth",
    "generate_landuse_zoning",
]
```

**``composer/__init__.py``** — add re-exports:

```python
from composer.procedural_city import (
    compute_grid_spec,
    generate_road_network,
    extract_parcels,
    generate_landuse_zoning,
    RoadNetworkParams,
    SLEUTHParams,
    LocalConstraints,
    GridSpec,
    RoadClass,
    LandUse,
)

__all__ = [
    # ... existing exports ...
    "compute_grid_spec",
    "generate_road_network",
    "extract_parcels",
    "generate_landuse_zoning",
    "RoadNetworkParams",
    "SLEUTHParams",
    "LocalConstraints",
    "GridSpec",
    "RoadClass",
    "LandUse",
]
```

---

## 9. References

1. **Parish, Y. I. H., & Müller, P. (2001)**. Procedural Modeling of Cities. *Proceedings of SIGGRAPH 2001*, 301–308. DOI: [10.1145/383259.383292](https://doi.org/10.1145/383259.383292)
   - Foundational paper for L-system road generation. Two road classes, global goals, local constraints.

2. **Clarke, K. C., Hoppen, S., & Gaydos, L. (1997)**. A self-modifying cellular automaton model of historical urbanization in the San Francisco Bay area. *Environment and Planning B: Planning and Design*, 24(2), 247–261.
   - Original SLEUTH model. Five growth rules (diffusion, spontaneous, breed, spread, road).

3. **Clarke, K. C., & Gaydos, L. J. (1998)**. Loose-coupling a cellular automaton model and GIS: long-term urban growth prediction for San Francisco and Washington/Baltimore. *International Journal of Geographical Information Science*, 12(7), 699–714.
   - SLEUTH calibration methodology.

4. **Silva, E. A., & Clarke, K. C. (2002)**. Calibration of the SLEUTH urban growth model for Lisbon and Porto, Portugal. *Computers, Environment and Urban Systems*, 26(6), 525–552.
   - SLEUTH parameter sensitivity analysis and calibration.

5. **Dietzel, C., & Clarke, K. C. (2007)**. Toward optimal calibration of the SLEUTH land use change model. *Transactions in GIS*, 11(1), 29–45.
   - SLEUTH optimization and Monte Carlo calibration.

6. **Waddell, P. (2002)**. UrbanSim: Modeling urban development for land use, transportation, and environmental planning. *Journal of the American Planning Association*, 68(3), 297–314.
   - Urban simulation framework; bid-rent model reference.

7. **Alonso, W. (1964)**. *Location and Land Use: Toward a General Theory of Land Rent*. Harvard University Press.
   - Foundational bid-rent theory (distance decay of land use).

8. **Müller, P., Wonka, P., Haegler, S., Ulmer, A., & Van Gool, L. (2006)**. Procedural modeling of buildings. *ACM Transactions on Graphics*, 25(3), 614–623.
   - Parish & Müller L-system extension to buildings (CGA shape).

9. **Smelik, R. M., Tutenel, T., de Kraker, K. J., & Bidarra, R. (2014)**. A survey on procedural modelling for virtual worlds. *Computer Graphics Forum*, 33(6), 31–50.
   - Comprehensive survey of procedural city generation methods.

10. **Vanegas, C. A., Aliaga, D. G., Beneš, B., Müller, P., Waddell, P., & Watson, B. (2010)**. Procedural generation of parcels in urban modeling. *Computer Graphics Forum*, 29(6), 1881–1890.
    - Parcel extraction from road networks (alternative to raster approach).
