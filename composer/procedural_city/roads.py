"""Stage 3: Parish-Muller L-system road network generation.

Implements the Parish & Muller (SIGGRAPH 2001,
DOI: 10.1145/383259.383292) parametric, stochastic, context-sensitive
L-system for organic road network generation.

The generator creates two road classes (highway, street) that follow global
goals (population density, water avoidance, slope) and respect local
constraints (self-intersection, min length, snap-to-grid). Roads are grown
iteratively via a frontier queue (not recursive string rewriting). Land
parcels are extracted from the resulting road graph via a raster buffer +
connected-components approach.

The main entry point is :func:`generate_road_network`, which takes a
:class:`~composer.procedural_city.config.ProceduralCityData` (Stage 1-2
terrain output) and a
:class:`~composer.procedural_city.config.ProceduralCityConfig`, and returns
a list of :class:`RoadSegment` and a list of :class:`Parcel`.

Units & numerical stability
--------------------------
* ``RoadState.length`` is in **meters** (budget), NOT pixels.  Convert at
  the ``_advance()`` call site: ``length_px = length_m / cell_size_m``.
* Highway branch segments use the fixed ``highway_segment_m`` cap (NOT
  ``state.length * 0.5`` which gives absurd lengths for large budgets).
* All speed/distance/length values are in **meters** (physically
  reasonable), never pixels or km.
* ``slope_map`` is in **radians** (see
  :meth:`~composer.procedural_city.config.ProceduralCityData.slope_map`);
  ``max_slope_deg`` is converted to radians for comparison.

Parcel extraction
----------------
The spec references ``skimage.measure.find_contours`` for raster-to-vector
conversion, but scikit-image is not a project dependency.  We implement
marching-squares contour finding directly in :func:`_find_contours` using
only NumPy, producing equivalent results.

Dependencies: ``numpy``, ``scipy`` (ndimage, cKDTree), ``shapely``,
``pyproj``, ``affine``.

References
----------
* Parish, Y. I. H., & Muller, P. (2001). Procedural Modeling of Cities.
  SIGGRAPH 2001. DOI: 10.1145/383259.383292.
* Stage 3-4 spec: ``docs/superpowers/specs/2026-08-25-procedural-city-stages-3-4.md``
"""

from __future__ import annotations

import enum
import math
from collections import deque, namedtuple
from typing import Any

import numpy as np
from affine import Affine
from pyproj import Geod
from scipy.ndimage import binary_dilation
from scipy.ndimage import label as ndi_label
from scipy.spatial import cKDTree
from shapely.geometry import Point, Polygon

from composer.procedural_city.config import ProceduralCityConfig, ProceduralCityData

# ============================================================================
# Output types
# ============================================================================

RoadSegment = namedtuple(
    "RoadSegment",
    ["x0", "y0", "x1", "y1", "road_class", "width"],
)
"""A single road segment in world coordinates (EPSG:4326).

Attributes
----------
x0, y0 : float
    Start point (longitude, latitude) [degrees].
x1, y1 : float
    End point (longitude, latitude) [degrees].
road_class : str
    ``"highway"`` or ``"street"``.
width : float
    Road width [m] (for visualization / buffering).
"""

Parcel = namedtuple(
    "Parcel",
    ["polygon", "land_use", "area_m2", "centroid"],
)
"""A land parcel extracted from the road network.

Attributes
----------
polygon : shapely.geometry.Polygon
    Parcel boundary in EPSG:4326.
land_use : str
    Preliminary land-use label (``"vacant"`` at Stage 3; refined by
    Stage 4 zoning).
area_m2 : float
    Geodesic area [m²].
centroid : tuple[float, float]
    Parcel centroid ``(lon, lat)`` [degrees].
"""


# ============================================================================
# Enumerations & state
# ============================================================================


class RoadClass(enum.Enum):
    """Road hierarchy classes.

    HIGHWAY — long, low-curvature, radiates from center, goal-seeking.
    STREET  — short, snaps to orthogonal grid, branches frequently.
    """

    HIGHWAY = "highway"
    STREET = "street"


# Road widths by class [m] — used for visualization and buffering.
_ROAD_WIDTH_M: dict[RoadClass, float] = {
    RoadClass.HIGHWAY: 20.0,
    RoadClass.STREET: 10.0,
}

# Geodesic calculator (WGS84) — reused across parcel area computations.
_GEOD = Geod(ellps="WGS84")


# ============================================================================
# L-system state
# ============================================================================


class RoadState:
    """Current L-system interpretation state.

    .. note::
        ``length`` is in **meters** (remaining segment-length budget),
        NOT pixels.  Convert to pixels at the ``_advance()`` call site via
        ``length_px = length_m / cell_size_m``.

    Attributes
    ----------
    x, y : float
        Current tip position [pixels].
    angle : float
        Current heading [degrees] (0 = +x/East, 90 = +y/North).
    length : float
        Remaining segment-length budget [meters].
    road_class : RoadClass
        Current road class (HIGHWAY or STREET).
    """

    __slots__ = ("x", "y", "angle", "length", "road_class")

    def __init__(
        self,
        x: float,
        y: float,
        angle: float,
        length: float,
        road_class: RoadClass,
    ) -> None:
        self.x = x
        self.y = y
        self.angle = angle
        self.length = length
        self.road_class = road_class


class GlobalGoals:
    """Top-down guidance fields for road growth.

    All fields are ``[H, W]`` float32 rasters in ``[0, 1]`` (higher = more
    attractive).  Sampled at candidate tips to bias road direction.

    Attributes
    ----------
    population_density : np.ndarray
        Target population density (roads seek high density).
    water_avoidance : np.ndarray
        ``1 - river_mask`` (roads avoid water; 0 = impassable).
    slope_tolerance : np.ndarray
        ``1 - clamp(slope / max_slope, 0, 1)`` (roads avoid steep slopes).
    """

    __slots__ = ("population_density", "water_avoidance", "slope_tolerance")

    def __init__(
        self,
        population_density: np.ndarray,
        water_avoidance: np.ndarray,
        slope_tolerance: np.ndarray,
    ) -> None:
        self.population_density = population_density
        self.water_avoidance = water_avoidance
        self.slope_tolerance = slope_tolerance


class LocalConstraints:
    """Bottom-up rejection criteria for candidate road segments.

    Attributes
    ----------
    min_segment_length_m : float
        Minimum segment length [m]. Shorter segments are rejected.
    min_distance_to_road_m : float
        Minimum distance from new tip to any existing road [m].
        Prevents parallel roads closer than this threshold.
    max_slope_deg : float
        Maximum slope angle [degrees]. Segments steeper than this are
        rejected.
    snap_distance_m : float
        If tip is within this distance of an existing road, snap to it [m].
    snap_grid_angle_deg : float
        Street mode: snap turn angle to nearest multiple of this [degrees].
        Default 90.0 (orthogonal grid).
    """

    __slots__ = (
        "min_segment_length_m",
        "min_distance_to_road_m",
        "max_slope_deg",
        "snap_distance_m",
        "snap_grid_angle_deg",
    )

    def __init__(
        self,
        min_segment_length_m: float = 50.0,
        min_distance_to_road_m: float = 30.0,
        max_slope_deg: float = 15.0,
        snap_distance_m: float = 50.0,
        snap_grid_angle_deg: float = 90.0,
    ) -> None:
        self.min_segment_length_m = min_segment_length_m
        self.min_distance_to_road_m = min_distance_to_road_m
        self.max_slope_deg = max_slope_deg
        self.snap_distance_m = snap_distance_m
        self.snap_grid_angle_deg = snap_grid_angle_deg


# ============================================================================
# Population density synthesis
# ============================================================================


def synthesize_population_density(
    H: int,
    W: int,
    transform: Affine,
    resolution_m: float,
    n_centers: int,
    center_spread_m: float,
    rng: np.random.Generator,
    sigma_px: float = 50.0,
) -> np.ndarray:
    """Generate population density field as a Gaussian mixture of cluster centers.

    Cluster centers are placed around the city center (grid midpoint) with
    Gaussian spread ``center_spread_m`` and assigned Pareto weights,
    reproducing the Neyman-Thomas building-distribution concept without
    requiring Stage 5 building data.

    Parameters
    ----------
    H, W : int
        Grid dimensions [pixels].
    transform : affine.Affine
        Pixel-to-world affine transform.
    resolution_m : float
        Pixel resolution [m/pixel].
    n_centers : int
        Number of population centers.
    center_spread_m : float
        Gaussian spread of centers around city center [m].
    rng : np.random.Generator
        Random number generator.
    sigma_px : float
        Gaussian spread of each center [pixels]. Default 50.0.

    Returns
    -------
    np.ndarray
        Population density field normalized to ``[0, 1]``, shape ``(H, W)``,
        float32.
    """
    density = np.zeros((H, W), dtype=np.float32)
    xs = np.arange(W, dtype=np.float64)
    ys = np.arange(H, dtype=np.float64)
    xx, yy = np.meshgrid(xs, ys)

    center_x = W / 2.0
    center_y = H / 2.0
    spread_px = center_spread_m / resolution_m

    for _ in range(n_centers):
        # Offset cluster center around grid midpoint.
        offset_x = rng.normal(0.0, spread_px)
        offset_y = rng.normal(0.0, spread_px)
        cx = center_x + offset_x
        cy = center_y + offset_y
        # Pareto weight (heavy-tailed — a few dominant centers).
        weight = rng.pareto(1.5) + 1.0
        dist2 = (xx - cx) ** 2 + (yy - cy) ** 2
        density += weight * np.exp(-dist2 / (2.0 * sigma_px**2))

    # Normalize to [0, 1].
    dens_max = density.max()
    if dens_max > 0.0:
        density /= dens_max
    return density.astype(np.float32)


# ============================================================================
# Goal evaluation
# ============================================================================


def _goal_gradient(
    fields: GlobalGoals,
    x: float,
    y: float,
) -> tuple[float, float]:
    """Compute the goal attractiveness gradient at a pixel position.

    Uses central differences on the population density field (the dominant
    term in :func:`evaluate_goal`) to determine the direction of steepest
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
    ix = int(round(x))
    iy = int(round(y))
    H, W = fields.population_density.shape
    if ix <= 0 or ix >= W - 1 or iy <= 0 or iy >= H - 1:
        return (0.0, 0.0)
    pop = fields.population_density
    gx = (pop[iy, ix + 1] - pop[iy, ix - 1]) / 2.0
    gy = (pop[iy + 1, ix] - pop[iy - 1, ix]) / 2.0
    return (gx, gy)


def evaluate_goal(fields: GlobalGoals, x: float, y: float) -> float:
    """Sample global goals at a candidate tip.

    Returns attractiveness score in ``[0, 1]``.  ``0`` = impassable
    (water / steep).

    Parameters
    ----------
    fields : GlobalGoals
        Top-down guidance fields.
    x, y : float
        Candidate tip position [pixels].

    Returns
    -------
    float
        Attractiveness score in ``[0, 1]``.
    """
    ix = int(round(x))
    iy = int(round(y))
    pop = fields.population_density
    if not (0 <= ix < pop.shape[1] and 0 <= iy < pop.shape[0]):
        return 0.0  # out of bounds
    water = fields.water_avoidance[iy, ix]
    slope = fields.slope_tolerance[iy, ix]
    if water <= 0.01 or slope <= 0.01:
        return 0.0  # impassable
    pop_val = pop[iy, ix]
    # Weighted combination (population dominates).
    return float(0.6 * pop_val + 0.2 * water + 0.2 * slope)


# ============================================================================
# Angle sampling
# ============================================================================


def sample_turn_angle(
    state: RoadState,
    fields: GlobalGoals,
    road_class: RoadClass,
    rng: np.random.Generator,
) -> float:
    """Sample turn angle biased by global goal gradient.

    For highways: small angles (±15°) biased toward population gradient.
    For streets: snap to nearest 90° (orthogonal grid).

    Parameters
    ----------
    state : RoadState
        Current L-system state.
    fields : GlobalGoals
        Top-down guidance fields.
    road_class : RoadClass
        Road class to sample for.
    rng : np.random.Generator
        Random number generator.

    Returns
    -------
    float
        Turn angle [degrees].
    """
    if road_class == RoadClass.HIGHWAY:
        grad = _goal_gradient(fields, state.x, state.y)
        grad_norm = math.hypot(grad[0], grad[1])
        if grad_norm < 1e-6:
            # No gradient information — fall back to small random angle.
            return float(rng.uniform(-15.0, 15.0))
        preferred_angle = math.degrees(math.atan2(grad[1], grad[0]))
        # Bias toward preferred angle with noise (sigma = 10°).
        angle = rng.normal(preferred_angle, 10.0)
        # Clamp to ±15°.
        return float(np.clip(angle, -15.0, 15.0))
    else:
        # Street: snap to orthogonal grid.
        base = round(state.angle / 90.0) * 90.0
        turn = rng.choice([-90.0, 90.0])
        return float(base + turn)


# ============================================================================
# Geometry helpers
# ============================================================================


def _advance(
    state: RoadState,
    angle: float,
    length_px: float,
) -> RoadState:
    """Compute new tip position after advancing ``length_px`` at ``angle``.

    .. note::
        ``length_px`` is in **pixels** (the natural unit for pixel-space
        geometry).  Callers must convert from meters:
        ``length_px = length_m / cell_size_m``.

    Parameters
    ----------
    state : RoadState
        Current state.
    angle : float
        Heading [degrees] (0 = +x/East, 90 = +y/North).
    length_px : float
        Segment length [pixels].

    Returns
    -------
    RoadState
        New state at the tip (``length`` set to 0; caller updates).
    """
    rad = math.radians(angle)
    dx = length_px * math.cos(rad)
    dy = -length_px * math.sin(rad)  # negative: +y is South in pixel coords
    return RoadState(
        x=state.x + dx,
        y=state.y + dy,
        angle=angle,
        length=0.0,  # caller sets remaining budget
        road_class=state.road_class,
    )


def _segments_intersect(seg1: np.ndarray, seg2: np.ndarray) -> bool:
    """Check if two line segments properly intersect (excluding shared endpoints).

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
        # Chained comparison on numpy scalars yields np.bool_; coerce to bool.
        return bool(
            min(p[0], r[0]) <= q[0] <= max(p[0], r[0])
            and min(p[1], r[1]) <= q[1] <= max(p[1], r[1])
        )

    p1, q1 = seg1[0], seg1[1]
    p2, q2 = seg2[0], seg2[1]

    # Skip if segments share an endpoint (connected roads are allowed).
    if (
        np.allclose(p1, p2)
        or np.allclose(p1, q2)
        or np.allclose(q1, p2)
        or np.allclose(q1, q2)
    ):
        return False

    o1 = _orientation(p1, q1, p2)
    o2 = _orientation(p1, q1, q2)
    o3 = _orientation(p2, q2, p1)
    o4 = _orientation(p2, q2, q1)

    if o1 != o2 and o3 != o4:
        return True

    # Special cases: collinear and on segment.  _on_segment returns np.bool_
    # (it operates on numpy arrays), so coerce the disjunction to Python bool.
    return bool(
        (o1 == 0 and _on_segment(p1, p2, q1))
        or (o2 == 0 and _on_segment(p1, q2, q1))
        or (o3 == 0 and _on_segment(p2, p1, q2))
        or (o4 == 0 and _on_segment(p2, q1, q2))
    )


# ============================================================================
# Constraint checking
# ============================================================================


def check_constraints(
    seg_start: tuple[float, float],
    seg_end: tuple[float, float],
    kdtree: cKDTree | None,
    road_segments: list[np.ndarray],
    heightmap: np.ndarray,
    slope_map: np.ndarray,
    constraints: LocalConstraints,
    cell_size_m: float,
) -> tuple[bool, str]:
    """Check all local constraints for a candidate segment.

    Parameters
    ----------
    seg_start : tuple[float, float]
        Segment start ``(x, y)`` [pixels].
    seg_end : tuple[float, float]
        Segment end ``(x, y)`` [pixels].
    kdtree : scipy.spatial.cKDTree or None
        KDTree of existing road-segment midpoints (None if no roads yet).
    road_segments : list of np.ndarray
        List of ``(2, 2)`` segment arrays (for self-intersection check).
    heightmap : np.ndarray
        Elevation raster ``[H, W]`` [m] (unused currently; reserved).
    slope_map : np.ndarray
        Slope angle raster ``[H, W]`` [rad].
    constraints : LocalConstraints
        Bottom-up rejection criteria.
    cell_size_m : float
        Pixel resolution [m/pixel].

    Returns
    -------
    (accepted: bool, reason: str)
        ``accepted=True`` if the segment passes all constraints.
    """
    dx = seg_end[0] - seg_start[0]
    dy = seg_end[1] - seg_start[1]
    length_px = math.hypot(dx, dy)
    length_m = length_px * cell_size_m

    # 1. Min segment length.
    if length_m < constraints.min_segment_length_m:
        return False, "too_short"

    # 2. Slope check (sample along segment).
    #    slope_map is in radians; convert threshold to radians.
    max_slope_rad = math.radians(constraints.max_slope_deg)
    n_samples = max(2, int(length_px / 5))
    H, W = slope_map.shape
    for t in np.linspace(0, 1, n_samples):
        sx = seg_start[0] + t * dx
        sy = seg_start[1] + t * dy
        ix = int(round(sx))
        iy = int(round(sy))
        if 0 <= ix < W and 0 <= iy < H and slope_map[iy, ix] > max_slope_rad:
            return False, "too_steep"

    # 3. Min distance to existing roads (KDTree query on midpoints).
    mid = ((seg_start[0] + seg_end[0]) / 2.0, (seg_start[1] + seg_end[1]) / 2.0)
    if kdtree is not None and kdtree.n > 0:
        dist_px, _ = kdtree.query(mid)
        dist_m = dist_px * cell_size_m
        if dist_m < constraints.min_distance_to_road_m:
            return False, "too_close"

    # 4. Self-intersection (check against recent segments for performance).
    new_seg = np.array([seg_start, seg_end], dtype=np.float64)
    check_window = road_segments[-100:]
    for seg in check_window:
        if _segments_intersect(new_seg, seg):
            return False, "self_intersect"

    return True, "ok"


# ============================================================================
# Main generator
# ============================================================================


def generate_road_network(
    data: ProceduralCityData,
    config: ProceduralCityConfig,
    rng: np.random.Generator | None = None,
) -> tuple[list[RoadSegment], list[Parcel]]:
    """Generate a road network via the Parish-Muller L-system.

    Implements the iterative frontier-queue algorithm from the spec
    (§2.7): highway seeds radiate from the city center and grow via
    stochastic, goal-biased production rules; streets spawn from highways
    and snap to an orthogonal grid.

    Parameters
    ----------
    data : ProceduralCityData
        Stage 1-2 terrain output (``heightmap``, ``slope_map``,
        ``river_mask``, ``buildability``, ``transform``, ``resolution_m``).
    config : ProceduralCityConfig
        Full parameter set (road parameters in Stage 3 block).
    rng : np.random.Generator or None
        Random number generator.  If None, one is derived from
        ``config.seed``.

    Returns
    -------
    tuple[list[RoadSegment], list[Parcel]
        Road segments (world coordinates, EPSG:4326) and land parcels.
    """
    if rng is None:
        rng = np.random.default_rng(config.seed ^ 0x9E3779B9)

    H, W = data.heightmap.shape
    cell_size_m = data.resolution_m
    transform = data.transform

    # ── Build global goals ──────────────────────────────────────────────
    pop_density = synthesize_population_density(
        H=H,
        W=W,
        transform=transform,
        resolution_m=cell_size_m,
        n_centers=config.n_centers,
        center_spread_m=config.center_spread_km * 1000.0,
        rng=rng,
        sigma_px=config.sigma_px,
    )
    water_avoidance = (~data.river_mask).astype(np.float32)
    max_slope_rad = math.radians(config.max_slope_deg)
    slope_tolerance = 1.0 - np.clip(data.slope_map / max_slope_rad, 0.0, 1.0)
    slope_tolerance = slope_tolerance.astype(np.float32)

    fields = GlobalGoals(
        population_density=pop_density,
        water_avoidance=water_avoidance,
        slope_tolerance=slope_tolerance,
    )

    # ── Build local constraints ────────────────────────────────────────
    constraints = LocalConstraints(
        min_segment_length_m=config.min_segment_length_m,
        min_distance_to_road_m=config.min_distance_to_road_m,
        max_slope_deg=config.max_slope_deg,
        snap_distance_m=config.snap_distance_m,
        snap_grid_angle_deg=config.snap_grid_angle_deg,
    )

    # ── Initialize frontier queue ──────────────────────────────────────
    center_x = W / 2.0
    center_y = H / 2.0
    hw_queue: deque[RoadState] = deque()  # highway queue (high priority)
    st_queue: deque[RoadState] = deque()  # street queue (low priority)

    for i in range(config.n_highway_seeds):
        angle = i * 360.0 / config.n_highway_seeds
        state = RoadState(
            x=center_x,
            y=center_y,
            angle=angle,
            length=config.highway_max_length,
            road_class=RoadClass.HIGHWAY,
        )
        hw_queue.append(state)

    # ── Spatial index ──────────────────────────────────────────────────
    road_segments: list[np.ndarray] = []  # (2,2) arrays in pixel coords
    road_midpoints: list[tuple[float, float]] = []
    kdtree: cKDTree | None = None

    # ── Output accumulators ────────────────────────────────────────────
    result_segments: list[RoadSegment] = []

    # ── Statistics ─────────────────────────────────────────────────────
    n_highway = 0
    n_street = 0
    n_rejected = 0

    # ── Main loop ──────────────────────────────────────────────────────
    while (hw_queue or st_queue) and (n_highway + n_street) < config.max_segments:
        # Pop priority: HIGHWAY first.
        state = hw_queue.popleft() if hw_queue else st_queue.popleft()

        if state.length <= 0.0:
            continue  # exhausted length budget

        r = rng.uniform()

        if state.road_class == RoadClass.HIGHWAY:
            # Cap segment length to highway_segment_m (keeps within range).
            seg_len_m = min(state.length, config.highway_segment_m)
            seg_len_px = seg_len_m / cell_size_m

            if r < config.p_hw_branch:
                # Branch: push two children (left + right).
                theta = sample_turn_angle(state, fields, RoadClass.HIGHWAY, rng)
                for sign in (+1, -1):
                    new_angle = state.angle + sign * theta
                    tip = _advance(state, new_angle, seg_len_px)
                    seg = (state.x, state.y), (tip.x, tip.y)
                    accepted, _reason = check_constraints(
                        seg[0], seg[1], kdtree, road_segments,
                        data.heightmap, data.slope_map, constraints,
                        cell_size_m,
                    )
                    if accepted:
                        _add_segment(
                            seg, road_segments, road_midpoints,
                            result_segments, transform, RoadClass.HIGHWAY,
                        )
                        hw_queue.append(RoadState(
                            tip.x, tip.y, new_angle,
                            state.length - seg_len_m, RoadClass.HIGHWAY,
                        ))
                        n_highway += 1
                    else:
                        n_rejected += 1
            elif r < config.p_hw_branch + config.p_hw_straight:
                # Continue straight.
                tip = _advance(state, state.angle, seg_len_px)
                seg = (state.x, state.y), (tip.x, tip.y)
                accepted, _reason = check_constraints(
                    seg[0], seg[1], kdtree, road_segments,
                    data.heightmap, data.slope_map, constraints,
                    cell_size_m,
                )
                if accepted:
                    _add_segment(
                        seg, road_segments, road_midpoints,
                        result_segments, transform, RoadClass.HIGHWAY,
                    )
                    hw_queue.append(RoadState(
                        tip.x, tip.y, state.angle,
                        state.length - seg_len_m, RoadClass.HIGHWAY,
                    ))
                    n_highway += 1
                    # Spawn street branch with probability p_street_spawn.
                    if rng.uniform() < config.p_street_spawn:
                        street_angle = state.angle + rng.choice([-90.0, 90.0])
                        st_queue.append(RoadState(
                            tip.x, tip.y, street_angle,
                            config.street_max_length, RoadClass.STREET,
                        ))
                else:
                    n_rejected += 1
            else:
                # Halt (terminal).
                continue
        else:
            # ── STREET mode ──────────────────────────────────────────
            seg_len_m = min(state.length, config.street_segment_m)
            seg_len_px = seg_len_m / cell_size_m

            if r < config.p_st_t:
                # T-junction: F(l_seg) [ + (90°) F(l_seg) ] F(l - 2*l_seg)
                tip_1 = _advance(state, state.angle, seg_len_px)
                seg_1 = (state.x, state.y), (tip_1.x, tip_1.y)
                accepted, _reason = check_constraints(
                    seg_1[0], seg_1[1], kdtree, road_segments,
                    data.heightmap, data.slope_map, constraints,
                    cell_size_m,
                )
                if not accepted:
                    n_rejected += 1
                else:
                    _add_segment(
                        seg_1, road_segments, road_midpoints,
                        result_segments, transform, RoadClass.STREET,
                    )
                    n_street += 1
                    # Perpendicular branch (snap to 90°).
                    branch_angle = state.angle + rng.choice([-90.0, 90.0])
                    tip_branch = _advance(tip_1, branch_angle, seg_len_px)
                    seg_branch = (tip_1.x, tip_1.y), (tip_branch.x, tip_branch.y)
                    accepted_b, _ = check_constraints(
                        seg_branch[0], seg_branch[1], kdtree, road_segments,
                        data.heightmap, data.slope_map, constraints,
                        cell_size_m,
                    )
                    if accepted_b:
                        _add_segment(
                            seg_branch, road_segments, road_midpoints,
                            result_segments, transform, RoadClass.STREET,
                        )
                        st_queue.append(RoadState(
                            tip_branch.x, tip_branch.y, branch_angle,
                            state.length - 2.0 * seg_len_m, RoadClass.STREET,
                        ))
                        n_street += 1
                    # Continue straight after junction.
                    tip_2 = _advance(tip_1, state.angle, seg_len_px)
                    seg_2 = (tip_1.x, tip_1.y), (tip_2.x, tip_2.y)
                    accepted_2, _ = check_constraints(
                        seg_2[0], seg_2[1], kdtree, road_segments,
                        data.heightmap, data.slope_map, constraints,
                        cell_size_m,
                    )
                    if accepted_2:
                        _add_segment(
                            seg_2, road_segments, road_midpoints,
                            result_segments, transform, RoadClass.STREET,
                        )
                        st_queue.append(RoadState(
                            tip_2.x, tip_2.y, state.angle,
                            state.length - 2.0 * seg_len_m, RoadClass.STREET,
                        ))
                        n_street += 1
                    else:
                        n_rejected += 1
            elif r < config.p_st_t + config.p_st_l:
                # L-junction: F(l_seg) [ + (90°) F(l - l_seg) ].
                tip_1 = _advance(state, state.angle, seg_len_px)
                seg_1 = (state.x, state.y), (tip_1.x, tip_1.y)
                accepted, _reason = check_constraints(
                    seg_1[0], seg_1[1], kdtree, road_segments,
                    data.heightmap, data.slope_map, constraints,
                    cell_size_m,
                )
                if not accepted:
                    n_rejected += 1
                else:
                    _add_segment(
                        seg_1, road_segments, road_midpoints,
                        result_segments, transform, RoadClass.STREET,
                    )
                    n_street += 1
                    # Turn 90° (left or right, snap to orthogonal).
                    turn_dir = rng.choice([-90.0, 90.0])
                    new_angle = state.angle + turn_dir
                    remaining_m = state.length - seg_len_m
                    st_queue.append(RoadState(
                        tip_1.x, tip_1.y, new_angle,
                        remaining_m, RoadClass.STREET,
                    ))
            elif r < config.p_st_t + config.p_st_l + config.p_st_straight:
                # Continue straight.
                tip = _advance(state, state.angle, seg_len_px)
                seg = (state.x, state.y), (tip.x, tip.y)
                accepted, _reason = check_constraints(
                    seg[0], seg[1], kdtree, road_segments,
                    data.heightmap, data.slope_map, constraints,
                    cell_size_m,
                )
                if accepted:
                    _add_segment(
                        seg, road_segments, road_midpoints,
                        result_segments, transform, RoadClass.STREET,
                    )
                    st_queue.append(RoadState(
                        tip.x, tip.y, state.angle,
                        state.length - seg_len_m, RoadClass.STREET,
                    ))
                    n_street += 1
                else:
                    n_rejected += 1
            else:
                # Halt (terminal).
                continue

        # ── Rebuild spatial index periodically ─────────────────────────
        total = n_highway + n_street
        if total > 0 and total % 100 == 0:
            kdtree = cKDTree(road_midpoints)

    # ── Extract parcels ────────────────────────────────────────────────
    parcels = extract_parcels(
        road_segments, H, W, cell_size_m, config.road_buffer_m, transform,
    )

    return result_segments, parcels


def _add_segment(
    seg: tuple[tuple[float, float], tuple[float, float]],
    road_segments: list[np.ndarray],
    road_midpoints: list[tuple[float, float]],
    result_segments: list[RoadSegment],
    transform: Affine,
    road_class: RoadClass,
) -> None:
    """Add an accepted segment to all accumulators.

    Converts pixel coordinates to world coordinates (EPSG:4326) for the
    output :class:`RoadSegment`.

    Parameters
    ----------
    seg : tuple
        ``((x0, y0), (x1, y1))`` in pixel coordinates.
    road_segments : list
        Pixel-space segment list (mutated in place).
    road_midpoints : list
        Pixel-space midpoint list (mutated in place).
    result_segments : list
        World-coordinate output list (mutated in place).
    transform : affine.Affine
        Pixel-to-world transform.
    road_class : RoadClass
        Road class (determines width).
    """
    (x0, y0), (x1, y1) = seg
    road_segments.append(np.array([[x0, y0], [x1, y1]], dtype=np.float64))
    road_midpoints.append(((x0 + x1) / 2.0, (y0 + y1) / 2.0))
    # Convert to world coordinates (EPSG:4326).
    wx0, wy0 = transform * (x0, y0)
    wx1, wy1 = transform * (x1, y1)
    result_segments.append(RoadSegment(
        x0=wx0, y0=wy0, x1=wx1, y1=wy1,
        road_class=road_class.value,
        width=_ROAD_WIDTH_M[road_class],
    ))


# ============================================================================
# Line rasterization (Bresenham)
# ============================================================================


def _rasterize_line(
    mask: np.ndarray,
    start: np.ndarray,
    end: np.ndarray,
) -> None:
    """Rasterize a line segment onto a binary mask using Bresenham's algorithm.

    Modifies ``mask`` in-place.

    Parameters
    ----------
    mask : np.ndarray
        Binary mask ``[H, W]`` bool to rasterize onto.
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


# ============================================================================
# Contour finding (marching squares — scikit-image replacement)
# ============================================================================


def _find_contours(
    mask: np.ndarray,
    level: float = 0.5,
) -> list[np.ndarray]:
    """Find contours in a binary mask using marching squares.

    This replaces ``skimage.measure.find_contours`` (scikit-image is not a
    project dependency).  For each 2x2 cell we compute the case index from
    which corners exceed ``level``, interpolate crossing points on edges, and
    chain the resulting segments into closed contours.

    Parameters
    ----------
    mask : np.ndarray
        Binary (or float) mask ``[H, W]``.
    level : float
        Contour level. Default 0.5 (for binary masks).

    Returns
    -------
    list of np.ndarray
        Contours, each an ``(N, 2)`` float array of ``(row, col)``
        coordinates.  Outer contours are ordered counter-clockwise.
    """
    H, W = mask.shape
    if H < 2 or W < 2:
        return []

    # We collect undirected segments as pairs of rounded vertex keys, then
    # chain them into contours via an adjacency walk.
    # Vertex key: (round(row, 6), round(col, 6)) to avoid float noise.
    adjacency: dict[tuple[float, float], list[tuple[float, float]]] = {}

    def _add_edge(
        v1: tuple[float, float],
        v2: tuple[float, float],
    ) -> None:
        if v1 == v2:
            return
        adjacency.setdefault(v1, []).append(v2)
        adjacency.setdefault(v2, []).append(v1)

    for i in range(H - 1):
        for j in range(W - 1):
            tl = mask[i, j]
            tr = mask[i, j + 1]
            bl = mask[i + 1, j]
            br = mask[i + 1, j + 1]

            # Case index: bit 0=TL, 1=TR, 2=BR, 3=BL.
            case = 0
            if tl > level:
                case |= 1
            if tr > level:
                case |= 2
            if br > level:
                case |= 4
            if bl > level:
                case |= 8

            if case == 0 or case == 15:
                continue

            # Interpolated crossing points on the 4 edges.
            # Top edge (TL -> TR): row = i, col in [j, j+1].
            # Right edge (TR -> BR): col = j+1, row in [i, i+1].
            # Bottom edge (BL -> BR): row = i+1, col in [j, j+1].
            # Left edge (TL -> BL): col = j, row in [i, i+1].
            top = _interp_edge(tl, tr, level)
            right = _interp_edge(tr, br, level)
            bottom = _interp_edge(bl, br, level)
            left = _interp_edge(tl, bl, level)

            # Vertex coordinates (row, col).
            vt = (float(i), j + top)
            vr = (i + right, float(j + 1))
            vb = (float(i + 1), j + bottom)
            vl = (i + left, float(j))

            # Case table: which edge-pairs to connect.
            if case == 1:  # TL only
                _add_edge(_key(vl), _key(vt))
            elif case == 2:  # TR only
                _add_edge(_key(vt), _key(vr))
            elif case == 3:  # TL, TR
                _add_edge(_key(vl), _key(vr))
            elif case == 4:  # BR only
                _add_edge(_key(vr), _key(vb))
            elif case == 5:  # TL, BR (saddle)
                # Resolve by center average.
                center = (tl + tr + br + bl) / 4.0
                if center > level:
                    _add_edge(_key(vl), _key(vt))
                    _add_edge(_key(vr), _key(vb))
                else:
                    _add_edge(_key(vl), _key(vb))
                    _add_edge(_key(vt), _key(vr))
            elif case == 6:  # TR, BR
                _add_edge(_key(vt), _key(vb))
            elif case == 7 or case == 8:  # TL, TR, BR
                _add_edge(_key(vl), _key(vb))
            elif case == 9:  # TL, BL
                _add_edge(_key(vt), _key(vb))
            elif case == 10:  # TR, BL (saddle)
                center = (tl + tr + br + bl) / 4.0
                if center > level:
                    _add_edge(_key(vl), _key(vb))
                    _add_edge(_key(vt), _key(vr))
                else:
                    _add_edge(_key(vl), _key(vt))
                    _add_edge(_key(vr), _key(vb))
            elif case == 11:  # TL, TR, BL
                _add_edge(_key(vr), _key(vb))
            elif case == 12:  # BR, BL
                _add_edge(_key(vl), _key(vr))
            elif case == 13:  # TL, BR, BL
                _add_edge(_key(vt), _key(vr))
            elif case == 14:  # TR, BR, BL
                _add_edge(_key(vl), _key(vt))

    # Chain segments into contours via adjacency walk.
    contours: list[np.ndarray] = []
    visited: set[tuple[float, float]] = set()
    for start in adjacency:
        if start in visited:
            continue
        if len(adjacency[start]) != 2:
            continue  # skip dangling endpoints
        contour: list[tuple[float, float]] = []
        cur = start
        prev: tuple[float, float] | None = None
        while True:
            visited.add(cur)
            contour.append(cur)
            neighbors = adjacency[cur]
            nxt = None
            for nb in neighbors:
                if nb != prev:
                    nxt = nb
                    break
            if nxt is None or nxt in visited:
                break
            prev = cur
            cur = nxt
        if len(contour) >= 3:
            contours.append(np.array(contour, dtype=np.float64))

    return contours


def _interp_edge(v1: float, v2: float, level: float) -> float:
    """Interpolate the fractional position along an edge where value crosses level.

    Returns a fraction in ``[0, 1]`` from the ``v1`` endpoint.

    Parameters
    ----------
    v1, v2 : float
        Values at the two endpoints.
    level : float
        Contour level.

    Returns
    -------
    float
        Fractional position in ``[0, 1]``.
    """
    if abs(v2 - v1) < 1e-12:
        return 0.5
    return float(np.clip((level - v1) / (v2 - v1), 0.0, 1.0))


def _key(vertex: tuple[float, float]) -> tuple[float, float]:
    """Round a vertex to a stable key for adjacency chaining."""
    return (round(vertex[0], 6), round(vertex[1], 6))


# ============================================================================
# Parcel extraction
# ============================================================================


def extract_parcels(
    road_segments: list[np.ndarray],
    H: int,
    W: int,
    cell_size_m: float,
    road_buffer_m: float,
    transform: Affine,
    min_parcel_area_m2: float = 500.0,
) -> list[Parcel]:
    """Extract land parcels from the road network.

    Raster approach:
    1. Rasterize road segments onto a binary mask ``[H, W]``.
    2. Dilate by ``road_buffer_m`` (morphological dilation).
    3. Subtract from city box -> buildable mask.
    4. Label connected components (``scipy.ndimage.label``).
    5. Convert each component to a polygon (marching squares).
    6. Filter tiny parcels (< ``min_parcel_area_m2``).

    Parameters
    ----------
    road_segments : list of np.ndarray
        List of ``(2, 2)`` segment arrays in pixel coordinates.
    H, W : int
        Grid dimensions [pixels].
    cell_size_m : float
        Pixel resolution [m/pixel].
    road_buffer_m : float
        Road buffer width [m] (half-width of road + setback).
    transform : affine.Affine
        Pixel-to-world affine transform.
    min_parcel_area_m2 : float
        Minimum parcel area [m²]. Smaller parcels are discarded.
        Default 500.0.

    Returns
    -------
    list[Parcel]
        Extracted parcels (preliminary land_use = ``"vacant"``).
    """
    # 1. Rasterize roads.
    road_mask = np.zeros((H, W), dtype=bool)
    for seg in road_segments:
        _rasterize_line(road_mask, seg[0], seg[1])

    # 2. Dilate (buffer).
    buffer_px = int(math.ceil(road_buffer_m / cell_size_m))
    if buffer_px > 0 and road_mask.any():
        structure = np.ones((2 * buffer_px + 1, 2 * buffer_px + 1), dtype=bool)
        buffered = binary_dilation(road_mask, structure=structure)
    else:
        buffered = road_mask

    # 3. Buildable mask (city box minus buffered roads).
    city_mask = np.ones((H, W), dtype=bool)
    buildable = city_mask & ~buffered

    # Pad with a 1-pixel background border.  Components touching the image
    # boundary would otherwise produce open contours (the marching-squares
    # chainer requires every vertex to have degree 2); the padding ensures
    # every parcel is fully surrounded by background.  We offset contour
    # coordinates back by 1 px below to compensate.
    buildable_padded = np.pad(buildable, 1, mode="constant", constant_values=False)

    # 4. Label connected components.
    labeled, n_components = ndi_label(buildable_padded)

    # 5. Convert to polygons.
    parcels: list[Parcel] = []
    for i in range(1, n_components + 1):
        component = labeled == i
        contours = _find_contours(component.astype(np.float64), level=0.5)
        if not contours:
            continue
        # Take largest contour (outer boundary).
        contour = max(contours, key=len)
        # Convert pixel coords (row, col) to world coords (lon, lat).
        # Subtract 1 to undo the padding offset (contours are in padded space).
        geo_coords = [
            (transform * (float(p[1] - 1.0), float(p[0] - 1.0))) for p in contour
        ]
        if len(geo_coords) < 3:
            continue
        try:
            poly = Polygon(geo_coords)
        except (ValueError, Exception):
            continue
        # Handle potential MultiPolygon decomposition.
        if poly.geom_type == "MultiPolygon":
            poly = max(poly.geoms, key=lambda g: g.area)
        if not poly.is_valid or poly.area <= 0:
            # Attempt to fix with buffer(0).
            poly = poly.buffer(0)
            if not poly.is_valid or poly.area <= 0:
                continue
        # buffer(0) may return a MultiPolygon — take the largest component.
        if poly.geom_type == "MultiPolygon":
            poly = max(poly.geoms, key=lambda g: g.area)
        if poly.geom_type != "Polygon" or poly.area <= 0:
            continue
        area_m2 = _geodesic_area_m2(poly)
        if area_m2 < min_parcel_area_m2:
            continue
        centroid = poly.centroid
        parcels.append(Parcel(
            polygon=poly,
            land_use="vacant",
            area_m2=area_m2,
            centroid=(centroid.x, centroid.y),
        ))

    return parcels


def _geodesic_area_m2(polygon: Polygon) -> float:
    """Compute the geodesic area of a polygon on the WGS84 ellipsoid.

    Uses ``pyproj.Geod.polygon_area_perimeter`` for an equal-area result
    (shoelace on lon/lat degrees is NOT area-preserving).

    Parameters
    ----------
    polygon : shapely.geometry.Polygon
        Polygon in EPSG:4326 (lon/lat).

    Returns
    -------
    float
        Absolute geodesic area [m²].
    """
    # Defensive: sum geodesic area over all polygon parts (handles the rare
    # case where a MultiPolygon slips past the extraction filter).
    if polygon.geom_type == "MultiPolygon":
        return sum(_geodesic_area_m2(p) for p in polygon.geoms)
    exterior = polygon.exterior
    if exterior is None:
        return 0.0
    coords = np.array(exterior.coords)
    lons = coords[:, 0]
    lats = coords[:, 1]
    area, _perimeter = _GEOD.polygon_area_perimeter(lons, lats)
    return abs(area)


# ============================================================================
# GeoDataFrame conversion (for downstream integration)
# ============================================================================


def roads_to_geodataframe(
    segments: list[RoadSegment],
) -> Any:
    """Convert road segments to a GeoDataFrame (EPSG:4326).

    Thin integration helper for downstream stages (zoning, building
    placement).  Lazily imports ``geopandas`` to avoid a hard dependency
    at module import time.

    Parameters
    ----------
    segments : list[RoadSegment]
        Road segments in world coordinates.

    Returns
    -------
    geopandas.GeoDataFrame
        LineString segments with columns: road_id, road_class, width_m,
        length_m, geometry.
    """
    import geopandas as gpd
    from shapely.geometry import LineString

    records = []
    for idx, seg in enumerate(segments):
        line = LineString([(seg.x0, seg.y0), (seg.x1, seg.y1)])
        length_m = line.length * 111_320.0  # rough degree->m
        records.append({
            "road_id": idx,
            "road_class": seg.road_class,
            "width_m": seg.width,
            "length_m": length_m,
            "geometry": line,
        })
    return gpd.GeoDataFrame(records, crs="EPSG:4326")


def parcels_to_geodataframe(
    parcels: list[Parcel],
) -> Any:
    """Convert parcels to a GeoDataFrame (EPSG:4326).

    Parameters
    ----------
    parcels : list[Parcel]
        Land parcels.

    Returns
    -------
    geopandas.GeoDataFrame
        Polygon parcels with columns: parcel_id, land_use, area_m2,
        centroid, geometry.
    """
    import geopandas as gpd

    records = []
    for idx, parcel in enumerate(parcels):
        records.append({
            "parcel_id": idx,
            "land_use": parcel.land_use,
            "area_m2": parcel.area_m2,
            "centroid": Point(parcel.centroid),
            "geometry": parcel.polygon,
        })
    return gpd.GeoDataFrame(records, crs="EPSG:4326")


# ============================================================================
# Grid-mode road network (rings + radials + secondary grid)
# ============================================================================

def _lonlat_to_pixel(lon: float, lat: float, inv: Affine) -> tuple[float, float]:
    """Convert world (lon, lat) to pixel (col, row) via the inverse transform.

    Parameters
    ----------
    lon, lat : float
        World coordinates (EPSG:4326).
    inv : affine.Affine
        Inverse of the pixel-to-world transform (``~transform``).

    Returns
    -------
    tuple[float, float]
        ``(col, row)`` pixel coordinates.
    """
    col, row = inv * (lon, lat)
    return float(col), float(row)


def _pixel_to_lonlat(col: float, row: float, transform: Affine) -> tuple[float, float]:
    """Convert pixel (col, row) to world (lon, lat).

    Parameters
    ----------
    col, row : float
        Pixel coordinates.
    transform : affine.Affine
        Pixel-to-world affine transform.

    Returns
    -------
    tuple[float, float]
        ``(lon, lat)`` world coordinates (EPSG:4326).
    """
    lon, lat = transform * (col, row)
    return float(lon), float(lat)


def _point_buildable(
    col: float,
    row: float,
    buildability: np.ndarray,
    river_mask: np.ndarray,
    exclusion_threshold: float = 0.1,
) -> bool:
    """Check whether a pixel position is buildable (not water, not excluded).

    Parameters
    ----------
    col, row : float
        Pixel coordinates.
    buildability : np.ndarray
        Buildability raster ``(H, W)`` float32.
    river_mask : np.ndarray
        Water mask ``(H, W)`` bool.
    exclusion_threshold : float
        Minimum buildability score to consider a cell buildable.

    Returns
    -------
    bool
        True if the cell is buildable.
    """
    H, W = buildability.shape
    ic = int(round(col))
    ir = int(round(row))
    if ic < 0 or ic >= W or ir < 0 or ir >= H:
        return False
    if river_mask[ir, ic]:
        return False
    return bool(buildability[ir, ic] >= exclusion_threshold)


def _clip_line_to_buildable(
    pts: list[tuple[float, float]],
    buildability: np.ndarray,
    river_mask: np.ndarray,
) -> list[list[tuple[float, float]]]:
    """Clip a polyline to buildable regions, splitting at gaps.

    Walks the polyline and breaks it into contiguous runs of buildable
    pixels, dropping any run shorter than 2 points.

    Parameters
    ----------
    pts : list of tuple
        Polyline vertices in pixel coordinates ``(col, row)``.
    buildability : np.ndarray
        Buildability raster ``(H, W)`` float32.
    river_mask : np.ndarray
        Water mask ``(H, W)`` bool.

    Returns
    -------
    list of list of tuple
        Contiguous buildable sub-polylines (each ≥ 2 points).
    """
    if len(pts) < 2:
        return []
    runs: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []
    for c, r in pts:
        if _point_buildable(c, r, buildability, river_mask):
            current.append((c, r))
        else:
            if len(current) >= 2:
                runs.append(current)
            current = []
    if len(current) >= 2:
        runs.append(current)
    return runs


def _displace_polyline_noise(
    pts: list[tuple[float, float]],
    rng: np.random.Generator,
    amplitude_m: float = 40.0,
    scale: float = 0.02,
) -> list[tuple[float, float]]:
    """Displace a polyline using Simplex noise for organic curvature.

    Each vertex is offset by a smooth noise field, producing gently curved
    road segments instead of straight lines.  Uses a deterministic offset
    (dx, dy) per vertex from a 2-D Simplex noise field.

    Parameters
    ----------
    pts : list of tuple
        Polyline vertices ``(col, row)`` in pixel coordinates.
    rng : np.random.Generator
        Random number generator (seeds the noise offset).
    amplitude_m : float
        Maximum displacement amplitude [m].  Default 40.0.
    scale : float
        Spatial scale of the noise (smaller = smoother).  Default 0.02.

    Returns
    -------
    list of tuple
        Displaced polyline vertices ``(col, row)``.
    """
    try:
        import opensimplex  # type: ignore[import-untyped]
    except ImportError:
        # Fallback: no displacement if opensimplex unavailable.
        return pts

    seed = int(rng.integers(0, 2**31))
    opensimplex.seed(seed)
    result: list[tuple[float, float]] = []
    for c, r in pts:
        nx = opensimplex.noise2(c * scale, r * scale)
        ny = opensimplex.noise2(c * scale + 100.0, r * scale + 100.0)
        # amplitude_m is in pixels (caller converts from meters).
        result.append((c + nx * amplitude_m, r + ny * amplitude_m))
    return result


def _b_spline_ring(
    center_col: float,
    center_row: float,
    radius_px: float,
    n_points: int,
    rng: np.random.Generator,
    radial_perturb_pct: float = 0.10,
    ellipticity: tuple[float, float] = (1.0, 1.0),
    noise_amplitude_px: float = 15.0,
    noise_scale: float = 0.03,
) -> list[tuple[float, float]]:
    """Generate an irregular ring road using a perturbed B-spline-like curve.

    The ring is approximated by a polygon with ``n_points`` vertices.  Each
    vertex gets a random radial perturbation (±``radial_perturb_pct``) and
    the whole ring is elliptically scaled (``ellipticity = (a, b)``) and
    then displaced by a smooth Simplex noise field for an organic feel.

    Parameters
    ----------
    center_col, center_row : float
        Ring center (pixel coordinates).
    radius_px : float
        Mean ring radius [pixels].
    n_points : int
        Number of vertices.
    rng : np.random.Generator
        Random number generator.
    radial_perturb_pct : float
        Max radial perturbation as a fraction of radius.  Default 0.10 (±10%).
    ellipticity : tuple of float
        ``(x_scale, y_scale)`` ellipse scaling.  ``(1.0, 1.0)`` = circle.
    noise_amplitude_px : float
        Simplex noise displacement amplitude [pixels].
    noise_scale : float
        Spatial scale of the noise.

    Returns
    -------
    list of tuple
        Ring vertices ``(col, row)`` in pixel coordinates.
    """
    try:
        import opensimplex
    except ImportError:
        opensimplex = None

    seed = int(rng.integers(0, 2**31))
    if opensimplex is not None:
        opensimplex.seed(seed)

    pts: list[tuple[float, float]] = []
    for k in range(n_points + 1):
        theta = 2.0 * math.pi * k / n_points
        # Radial perturbation: ±radial_perturb_pct of the radius.
        r_factor = 1.0 + rng.uniform(-radial_perturb_pct, radial_perturb_pct)
        r = radius_px * r_factor
        # Elliptical scaling.
        c_ell = center_col + r * ellipticity[0] * math.cos(theta)
        r_ell = center_row - r * ellipticity[1] * math.sin(theta)
        # Simplex noise displacement.
        if opensimplex is not None:
            nx = opensimplex.noise2(c_ell * noise_scale, r_ell * noise_scale)
            ny = opensimplex.noise2(
                c_ell * noise_scale + 100.0, r_ell * noise_scale + 100.0
            )
            c_ell += nx * noise_amplitude_px
            r_ell += ny * noise_amplitude_px
        pts.append((c_ell, r_ell))
    return pts


def _spatially_varying_offsets(
    center_col: float,
    center_row: float,
    half_extent_m: float,
    base_spacing_m: float,
    max_radius_m: float,
    rng: np.random.Generator,
) -> np.ndarray:
    """Compute grid line offsets with spatially varying density.

    Road spacing grows with distance from center (denser core, sparser
    periphery)::

        spacing(r) = base_spacing * (1 + (r / R)^2 * 3)

    Parameters
    ----------
    center_col, center_row : float
        City center (pixel coordinates, unused — kept for API symmetry).
    half_extent_m : float
        Half-grid extent [m].
    base_spacing_m : float
        Base (core) road spacing [m].
    max_radius_m : float
        City radius [m] — normalizing length for the Gaussian falloff.
    rng : np.random.Generator
        Random number generator (reserved for future use).

    Returns
    -------
    np.ndarray
        Array of offsets [m] from the center, covering
        ``[-half_extent_m, half_extent_m]``.
    """
    # Build offsets from the center outward with increasing step size.
    offsets: list[float] = []
    # Forward direction (positive).
    pos = 0.0
    while pos <= half_extent_m:
        offsets.append(pos)
        r_ratio = pos / max(max_radius_m, 1.0)
        spacing = base_spacing_m * (1.0 + r_ratio**2 * 3.0)
        pos += spacing
    # Backward direction (negative).
    neg = 0.0
    while neg <= half_extent_m:
        if neg > 0.0:
            offsets.append(-neg)
        r_ratio = neg / max(max_radius_m, 1.0)
        spacing = base_spacing_m * (1.0 + r_ratio**2 * 3.0)
        neg += spacing
    offsets_arr = np.array(sorted(offsets), dtype=np.float64)
    return offsets_arr


def generate_road_network_grid(
    data: ProceduralCityData,
    config: ProceduralCityConfig,
    rng: np.random.Generator | None = None,
) -> tuple[list[RoadSegment], list[Parcel]]:
    """Generate a grid-style road network: rings + radials + secondary grid.

    Replaces the Parish-Müller L-system with a structured grid that
    produces compact, blob-like urban forms instead of dendritic tentacles:

    * **Ring roads** — 2–3 concentric irregular rings (elliptical, radially
      perturbed, B-spline-smoothed with Simplex noise displacement).
    * **Radial arterials** — 8–12 spokes from center to outer edge.
    * **Secondary grid** — spatially-varying road density (denser core,
      sparser periphery) with Simplex-noise displacement for curvature.
      10–15 % of peripheral roads terminate as cul-de-sacs.
    * **Local streets** — 80–120 m roads inside secondary cells (optional).

    All roads are clipped against the buildability mask (water / steep
    excluded) and output as :class:`RoadSegment` namedtuples in world
    coordinates (EPSG:4326).

    Parameters
    ----------
    data : ProceduralCityData
        Stage 1-2 terrain output (``heightmap``, ``slope_map``,
        ``river_mask``, ``buildability``, ``transform``, ``resolution_m``).
    config : ProceduralCityConfig
        Full parameter set (Stage 3 block, grid-mode fields).
    rng : np.random.Generator or None
        Random number generator.  If ``None``, one is derived from
        ``config.seed``.

    Returns
    -------
    tuple[list[RoadSegment], list[Parcel]
        Road segments (world coordinates) and land parcels.
    """
    if rng is None:
        rng = np.random.default_rng(config.seed ^ 0x9E3779B9)

    H, W = data.heightmap.shape
    cell_size_m = data.resolution_m
    transform = data.transform
    inv_transform = ~transform
    buildability = data.buildability
    river_mask = data.river_mask

    # City center in pixel coords.
    center_col = W / 2.0
    center_row = H / 2.0

    # Maximum radius (in meters) — half the smaller grid dimension.
    max_radius_m = min(H, W) * cell_size_m / 2.0

    # Accumulator of pixel-space polylines (each a list of (col, row)).
    pixel_lines: list[list[tuple[float, float]]] = []

    # ── 1. Ring roads (irregular B-spline rings) ──────────────────────
    n_rings = max(1, int(config.n_rings))
    # Evenly space rings at fractions of max radius; radii in meters.
    ring_radii_m = [
        max_radius_m * (i + 1) / (n_rings + 1) for i in range(n_rings)
    ]
    ring_points = 32  # vertices per ring (24–32 for organic polygon)
    for radius_m in ring_radii_m:
        radius_px = radius_m / cell_size_m
        # Each ring gets a random ellipticity (x/y axis 0.8–1.2 scaling).
        ellip_x = rng.uniform(0.85, 1.15)
        ellip_y = rng.uniform(0.85, 1.15)
        pts = _b_spline_ring(
            center_col=center_col,
            center_row=center_row,
            radius_px=radius_px,
            n_points=ring_points,
            rng=rng,
            radial_perturb_pct=0.10,
            ellipticity=(ellip_x, ellip_y),
            noise_amplitude_px=radius_px * 0.05,
            noise_scale=0.02,
        )
        pixel_lines.append(pts)

    # ── 2. Radial arterials ─────────────────────────────────────────
    n_radials = max(2, int(config.n_radials))
    angle_step = 2.0 * math.pi / n_radials
    for i in range(n_radials):
        base_angle = i * angle_step
        angle_jitter = math.radians(config.road_angle_jitter_deg)
        angle = base_angle + rng.uniform(-angle_jitter, angle_jitter)
        pts = []
        n_steps = int(max_radius_m / cell_size_m) + 1
        for s in range(n_steps + 1):
            dist_m = s * cell_size_m
            if dist_m > max_radius_m:
                break
            dx = dist_m * math.cos(angle)
            dy = dist_m * math.sin(angle)
            c = center_col + dx / cell_size_m
            r = center_row - dy / cell_size_m
            pts.append((c, r))
        pixel_lines.append(pts)

    # ── 3. Secondary grid (noise-displaced, spatially varying) ───────
    sec_spacing_m = config.secondary_grid_spacing_m
    if sec_spacing_m > 0.0:
        # Use spatially varying offsets: denser in the core, sparser at
        # the periphery (Gaussian-like spacing growth).
        half_extent_m = max_radius_m
        offsets_m = _spatially_varying_offsets(
            center_col=center_col,
            center_row=center_row,
            half_extent_m=half_extent_m,
            base_spacing_m=sec_spacing_m,
            max_radius_m=max_radius_m,
            rng=rng,
        )

        # Cul-de-sac probability increases toward the periphery.
        cul_de_sac_core = 0.10  # 10% in the core
        cul_de_sac_periph = 0.30  # 30% at the periphery

        for off_m in offsets_m:
            for sign_axis in (0.1, 1.0):
                grid_pts: list[tuple[float, float]] = []
                n_span = int(2.0 * half_extent_m / (sec_spacing_m / 4.0)) + 1
                for t_i in range(n_span + 1):
                    t_m = -half_extent_m + (
                        t_i * 2.0 * half_extent_m / max(n_span, 1)
                    )
                    if sign_axis > 0.5:
                        off_x_m = off_m
                        off_y_m = t_m
                    else:
                        off_x_m = t_m
                        off_y_m = off_m
                    c = center_col + off_x_m / cell_size_m
                    r = center_row - off_y_m / cell_size_m
                    grid_pts.append((c, r))

                # Apply Simplex noise displacement for curvature.
                grid_pts = _displace_polyline_noise(
                    grid_pts,
                    rng,
                    amplitude_m=config.road_jitter_m,
                    scale=0.015,
                )

                # Cul-de-sac: terminate the road before it crosses the full
                # extent.  Probability grows with |off_m| / half_extent_m.
                off_abs = abs(off_m)
                if off_abs > sec_spacing_m:
                    # Interpolate cul-de-sac probability from core to periphery.
                    r_ratio = min(off_abs / max(max_radius_m, 1.0), 1.0)
                    p_cul = cul_de_sac_core + (
                        cul_de_sac_periph - cul_de_sac_core
                    ) * r_ratio
                    if rng.uniform() < p_cul:
                        # Truncate the polyline at a random fraction (0.3–0.8).
                        trunc_frac = rng.uniform(0.3, 0.8)
                        n_keep = max(2, int(len(grid_pts) * trunc_frac))
                        grid_pts = grid_pts[:n_keep]

                pixel_lines.append(grid_pts)

    # ── 4. Local streets (optional, finer grid) ────────────────────────
    local_spacing_m = config.local_street_spacing_m
    if local_spacing_m > 0.0 and local_spacing_m < sec_spacing_m:
        # Only fill near the inner rings (city core) for performance.
        core_radius_m = ring_radii_m[0] if ring_radii_m else max_radius_m / 2.0
        core_radius_m = min(core_radius_m, max_radius_m * 0.4)
        half_extent_m = core_radius_m
        n_lines = int(2.0 * half_extent_m / local_spacing_m) + 2
        offsets_m = np.linspace(
            -half_extent_m, half_extent_m, n_lines
        )
        for off_m in offsets_m:
            for sign_axis in (0.1, 1.0):
                local_pts: list[tuple[float, float]] = []
                n_span = int(2.0 * half_extent_m / (local_spacing_m / 4.0)) + 1
                for t_i in range(n_span + 1):
                    t_m = -half_extent_m + (
                        t_i * 2.0 * half_extent_m / max(n_span, 1)
                    )
                    if sign_axis > 0.5:
                        off_x_m = off_m
                        off_y_m = t_m
                    else:
                        off_x_m = t_m
                        off_y_m = off_m
                    c = center_col + off_x_m / cell_size_m
                    r = center_row - off_y_m / cell_size_m
                    local_pts.append((c, r))
                pixel_lines.append(local_pts)

    # ── 5. Clip polylines to buildable area + convert to RoadSegments ─
    road_segments: list[RoadSegment] = []
    seen_segments: set[tuple[float, float, float, float]] = set()
    max_seg_len_px = (config.highway_segment_m if config.highway_segment_m > 0
                      else 1000.0) / cell_size_m

    for polyline in pixel_lines:
        # Clip against buildability.
        clipped_runs = _clip_line_to_buildable(polyline, buildability, river_mask)
        for run in clipped_runs:
            if len(run) < 2:
                continue
            # Subdivide long runs into output segments (bounded length).
            prev = run[0]
            for k in range(1, len(run)):
                curr = run[k]
                seg_dx = curr[0] - prev[0]
                seg_dy = curr[1] - prev[1]
                seg_len = math.hypot(seg_dx, seg_dy)
                if seg_len < 1e-6:
                    continue
                if seg_len > max_seg_len_px:
                    # Split into sub-segments.
                    n_sub = int(math.ceil(seg_len / max_seg_len_px))
                    for s in range(n_sub):
                        t0 = s / n_sub
                        t1 = (s + 1) / n_sub
                        mid_c = prev[0] + seg_dx * t0
                        mid_r = prev[1] + seg_dy * t0
                        mid_c1 = prev[0] + seg_dx * t1
                        mid_r1 = prev[1] + seg_dy * t1
                        _append_grid_segment(
                            mid_c, mid_r, mid_c1, mid_r1,
                            transform, road_segments, seen_segments,
                        )
                else:
                    _append_grid_segment(
                        prev[0], prev[1], curr[0], curr[1],
                        transform, road_segments, seen_segments,
                    )
                prev = curr

    # ── 6. Extract parcels (reuse L-system parcel extractor) ──────────
    # Build (2, 2) segment arrays in pixel coords for the parcel extractor.
    pixel_segs: list[np.ndarray] = []
    for seg in road_segments:
        c0, r0 = _lonlat_to_pixel(seg.x0, seg.y0, inv_transform)
        c1, r1 = _lonlat_to_pixel(seg.x1, seg.y1, inv_transform)
        pixel_segs.append(np.array([[c0, r0], [c1, r1]], dtype=np.float64))
    parcels = extract_parcels(
        pixel_segs, H, W, cell_size_m, config.road_buffer_m, transform,
    )

    return road_segments, parcels


def _append_grid_segment(
    c0: float,
    r0: float,
    c1: float,
    r1: float,
    transform: Affine,
    road_segments: list[RoadSegment],
    seen_segments: set[tuple[float, float, float, float]],
) -> None:
    """Convert a pixel-space segment to a world RoadSegment, deduplicating.

    Segments are keyed by quantized endpoint coordinates to suppress
    duplicate sub-segments produced by overlapping grid lines.

    Parameters
    ----------
    c0, r0, c1, r1 : float
        Pixel-space endpoints (col, row).
    transform : affine.Affine
        Pixel-to-world affine transform.
    road_segments : list
        Output accumulator (mutated).
    seen_segments : set
        Dedup keys (mutated).
    """
    wx0, wy0 = _pixel_to_lonlat(c0, r0, transform)
    wx1, wy1 = _pixel_to_lonlat(c1, r1, transform)
    # Quantize to 6 decimal places (~0.1 m) for dedup.
    key = (
        round(wx0, 6), round(wy0, 6),
        round(wx1, 6), round(wy1, 6),
    )
    rev_key = (key[2], key[3], key[0], key[1])
    if key in seen_segments or rev_key in seen_segments:
        return
    seen_segments.add(key)
    road_segments.append(RoadSegment(
        x0=wx0, y0=wy0, x1=wx1, y1=wy1,
        road_class="highway",
        width=_ROAD_WIDTH_M[RoadClass.HIGHWAY],
    ))
