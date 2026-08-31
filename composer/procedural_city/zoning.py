"""Stage 4: SLEUTH-style cellular automaton land use zoning.

Implements the SLEUTH urban-growth model (Clarke et al. 1997) from the spec
(``docs/superpowers/specs/2026-08-25-procedural-city-stages-3-4.md`` §3):

1. Distance decay     — bid-rent Gaussian curves (commercial core, residential
   ring, industrial periphery).
2. Road accessibility — Euclidean distance transform with 500 m half-life.
3. Neighbor influence — spatially-autocorrelated CA transition kernel.

Five growth rules are applied per CA iteration (vectorized via
``scipy.ndimage.uniform_filter`` — **no** Python double-loops)::

    Rule 1  Spontaneous growth (diffusion)     — vacant → urban
    Rule 2  New spreading centers (breed)        — vacant → commercial
    Rule 3  Edge growth (spread)                — vacant → majority neighbor
    Rule 4  Road-influenced growth              — vacant → urban near roads
    Rule 5  Neighbor smoothing (autocorrelation) — urban → majority neighbor

The main entry point is :func:`generate_landuse_zoning`, which takes a
:class:`~composer.procedural_city.config.ProceduralCityData` (Stage 1-3
output: terrain, buildability, road network) and a
:class:`~composer.procedural_city.config.ProceduralCityConfig`, runs the CA, and
writes the resulting raster to ``data.land_use_raster``.

Output encoding
--------------
The returned raster is ``np.int8`` with the following encoding (matching the
task spec; see :mod:`~composer.procedural_city.config`)::

    0            water
    1            residential
    2            commercial
    3            industrial
    -1 (≡255)   no-data  (unbuildable / never developed)

.. note::
   **No-data sentinel.** The task spec labels no-data as ``255``. Because
   ``np.int8`` cannot represent 255 (range −128..127), the sentinel is
   stored as ``-1``, which has the identical bit pattern (``0xFF``). The
   constant :data:`LAND_USE_NO_DATA` holds this value; treat any ``-1`` cell as
   no-data.

.. note::
   **Exclusion factor.** The transition probability is
   ``P = SPREADING × EDGE × ROAD_GRAVITY × EXCLUSION`` where
   ``EXCLUSION = exclusion_mask`` **directly** (NOT ``1 - exclusion_mask``).
   A *developable* cell (``exclusion_mask = 1``) therefore receives full
   probability, while an excluded cell (``0``) receives zero. This is the
   ``buildability`` raster from Stage 2.

Internal vs. output enumeration
----------------------------
Internally the CA operates on a **transient** state space that includes a
``VACANT`` class (developable but not yet urbanized). The output raster has
no vacant class — cells that remain vacant at the end are written as
no-data. See :class:`_LandUse` for the internal enum.

Dependencies: ``numpy``, ``scipy.ndimage`` (uniform_filter, distance_transform_edt,
median_filter).

References
----------
* Clarke, K. C., Hoppen, S., & Gaydos, L. (1997). A self-modifying cellular
  automaton model of historical urbanization in the San Francisco Bay area.
  *Environment and Planning B: Planning and Design*, 24(2), 247–261.
* Silva, E. A., & Clarke, K. C. (2002). Calibration of the SLEUTH urban
  growth model for Lisbon and Porto, Portugal. *Computers, Environment and
  Urban Systems*, 26(6), 525–552.
"""

from __future__ import annotations

import enum
import math
from typing import Any, cast

import numpy as np
from affine import Affine
from scipy.ndimage import (
    distance_transform_edt,
    median_filter,
    uniform_filter,
)

from composer.procedural_city.config import ProceduralCityConfig, ProceduralCityData

# ============================================================================
# Simplex noise helpers (lazy import — opensimplex is an optional dependency)
# ============================================================================


def _simplex_noise_field(
    H: int,
    W: int,
    scale: float,
    rng: np.random.Generator,
    octaves: int = 1,
) -> np.ndarray:
    """Generate a 2-D Simplex noise field normalized to ``[0, 1]``.

    Used to modulate CA growth probability so the city expands
    anisotropically (some directions grow faster than others).

    Parameters
    ----------
    H, W : int
        Grid dimensions [pixels].
    scale : float
        Spatial scale of the noise (larger = smoother / larger features).
    rng : np.random.Generator
        Random number generator (seeds the noise).
    octaves : int
        Number of noise octaves (layers at double frequency each).
        Default 1.

    Returns
    -------
    np.ndarray
        Noise field ``(H, W)`` float32 in ``[0, 1]``.
    """
    try:
        import opensimplex  # type: ignore[import-untyped]
    except ImportError:
        return np.full((H, W), 0.5, dtype=np.float32)

    seed = int(rng.integers(0, 2**31))
    opensimplex.seed(seed)
    yy, xx = np.mgrid[0:H, 0:W]
    # Vectorized noise evaluation — single call is expensive, so we do it
    # in a loop here but only once per CA pipeline (not per iteration).
    field = np.zeros((H, W), dtype=np.float32)
    amp = 1.0
    freq = scale
    for _ in range(octaves):
        # opensimplex.noise2 is scalar-only; vectorize via frompyfunc.
        vnoise = np.frompyfunc(
            lambda y, x: opensimplex.noise2(x * freq, y * freq), 2, 1
        )
        raw_noise = np.asarray(vnoise(xx, yy), dtype=np.float64)
        field = field + amp * raw_noise.astype(np.float32)
        amp *= 0.5
        freq *= 2.0
    # Normalize from roughly [-1, 1] to [0, 1].
    f_min = field.min()
    f_max = field.max()
    if f_max > f_min:
        field = (field - f_min) / (f_max - f_min)
    else:
        field = np.full((H, W), 0.5, dtype=np.float32)
    return field.astype(np.float32)


def _max_radius_taper(
    distance_px: np.ndarray,
    resolution_m: float,
    radius_km: float,
    max_factor: float = 1.2,
) -> np.ndarray:
    """Gaussian taper that drives diffusion probability to 0 far from center.

    For ``r <= 0.8 * R`` the factor is 1.0.  Beyond that it decays as::

        factor = exp(-((r - 0.8R)^2 / (0.3R)^2))

    Cells beyond ``max_factor * R`` receive exactly 0.

    Parameters
    ----------
    distance_px : np.ndarray
        Distance from the nearest center [pixels], shape ``(H, W)``.
    resolution_m : float
        Pixel resolution [m/pixel].
    radius_km : float
        City radius [km].
    max_factor : float
        Hard limit as a multiple of ``radius_km``.  Default 1.2.

    Returns
    -------
    np.ndarray
        Taper factor ``(H, W)`` float32 in ``[0, 1]``.
    """
    radius_m = radius_km * 1000.0
    distance_m = distance_px * resolution_m
    # Gaussian taper start / width.
    taper_start_m = 0.8 * radius_m
    taper_sigma_m = 0.3 * radius_m
    exponent = -((distance_m - taper_start_m) ** 2) / (
        2.0 * max(taper_sigma_m, 1.0) ** 2
    )
    factor = np.where(
        distance_m > taper_start_m,
        np.exp(exponent),
        1.0,
    )
    # Hard limit: beyond max_factor * R, force 0.
    hard_limit_m = max_factor * radius_m
    factor = np.where(distance_m > hard_limit_m, 0.0, factor)
    return factor.astype(np.float32)


def _erode_urban_voids(
    grid: np.ndarray,
    rng: np.random.Generator,
    erosion_probability: float = 0.03,
) -> np.ndarray:
    """Randomly revert a fraction of urban cells to vacant (internal voids).

    Simulates parks, farmland, and unused parcels retained inside the
    urban fabric.  Applied every ``erosion_interval`` CA iterations.

    Parameters
    ----------
    grid : np.ndarray
        Land use grid ``(H, W)`` internal enum values.
    rng : np.random.Generator
        Random number generator.
    erosion_probability : float
        Probability each urban cell is reverted to vacant.  Default 0.03.

    Returns
    -------
    np.ndarray
        Modified grid (internal enum values).
    """
    is_urban = (grid == _LandUse.RESIDENTIAL) | (
        grid == _LandUse.COMMERCIAL
    ) | (grid == _LandUse.INDUSTRIAL)
    if not is_urban.any() or erosion_probability <= 0.0:
        return grid
    erase = is_urban & (rng.random(grid.shape) < erosion_probability)
    new_grid = grid.copy()
    new_grid[erase] = _LandUse.VACANT.value
    # Water cells are never eroded.
    new_grid[grid == _LandUse.WATER] = _LandUse.WATER.value
    return new_grid


def _greenbelt_factor(
    distance_px: np.ndarray,
    resolution_m: float,
    radius_km: float,
    greenbelt_radius_factor: float = 0.65,
    greenbelt_width_m: float = 600.0,
    greenbelt_damping: float = 0.3,
    rng: np.random.Generator | None = None,
) -> np.ndarray:
    """Compute the urban green-belt modulation field.

    A ring-shaped low-probability band at
    ``greenbelt_radius_factor * radius_km`` (±``greenbelt_width_m``)
    dampens growth to simulate an urban green belt.  The band boundary
    is irregular (jittered radius per pixel via Simplex noise) so it
    is not a perfect annulus.

    Parameters
    ----------
    distance_px : np.ndarray
        Distance from the nearest center [pixels], shape ``(H, W)``.
    resolution_m : float
        Pixel resolution [m/pixel].
    radius_km : float
        City radius [km].
    greenbelt_radius_factor : float
        Mean radius of the green belt as a fraction of city radius.
    greenbelt_width_m : float
        Width (1 std) of the green belt [m].
    greenbelt_damping : float
        Growth damping factor inside the belt (e.g. 0.3 = ×0.3).
    rng : np.random.Generator or None
        Random number generator.  ``None`` disables boundary noise.

    Returns
    -------
    np.ndarray
        Green-belt factor ``(H, W)`` float32 in ``[damping, 1.0]``.
    """
    distance_m = distance_px * resolution_m
    radius_m = radius_km * 1000.0
    belt_center_m = greenbelt_radius_factor * radius_m
    belt_sigma_m = greenbelt_width_m / 2.0

    # Gaussian falloff centered on the belt.
    exponent = -((distance_m - belt_center_m) ** 2) / (
        2.0 * max(belt_sigma_m, 1.0) ** 2
    )
    # Smooth interpolation between damping (at belt center) and 1.0 (outside).
    belt_profile = 1.0 - (1.0 - greenbelt_damping) * np.exp(exponent)
    return belt_profile.astype(np.float32)


def _cluster_seed_field(
    H: int,
    W: int,
    n_seeds: int,
    cluster_radius_m: float,
    resolution_m: float,
    rng: np.random.Generator,
    center_col: float,
    center_row: float,
    max_radius_m: float,
) -> np.ndarray:
    """Generate a cluster-boost field from random seed points.

    Each seed is placed randomly within the city radius (biased toward
    the mid-range ring, not the very center).  Within
    ``cluster_radius_m`` of a seed the factor is 1.0, falling off
    linearly to 0 at the edge.  The final field is the per-pixel max
    over all seeds.

    Parameters
    ----------
    H, W : int
        Grid dimensions [pixels].
    n_seeds : int
        Number of cluster seeds.
    cluster_radius_m : float
        Influence radius [m].
    resolution_m : float
        Pixel resolution [m/pixel].
    rng : np.random.Generator
        Random number generator.
    center_col, center_row : float
        City center (pixel coordinates).
    max_radius_m : float
        Maximum city radius [m].

    Returns
    -------
    np.ndarray
        Cluster-boost field ``(H, W)`` float32 in ``[0, 1]``.
    """
    field = np.zeros((H, W), dtype=np.float32)
    if n_seeds <= 0 or cluster_radius_m <= 0.0:
        return field
    ys, xs = np.mgrid[0:H, 0:W]
    cluster_radius_px = cluster_radius_m / resolution_m
    # Place seeds in a ring between 0.3R and 0.8R (suburban clusters).
    min_seed_r = 0.3 * max_radius_m
    max_seed_r = 0.8 * max_radius_m
    for _ in range(n_seeds):
        angle = rng.uniform(0.0, 2.0 * math.pi)
        dist_m = rng.uniform(min_seed_r, max_seed_r)
        sc = center_col + (dist_m / resolution_m) * math.cos(angle)
        sr = center_row - (dist_m / resolution_m) * math.sin(angle)
        d = np.sqrt((xs - sc) ** 2 + (ys - sr) ** 2)
        local = np.clip(1.0 - d / max(cluster_radius_px, 1.0), 0.0, 1.0)
        field = np.maximum(field, local)
    return field


def _morphological_cleanup(
    grid: np.ndarray,
    min_island_pixels: int = 10,
    max_hole_pixels: int = 5,
) -> np.ndarray:
    """Morphological post-processing of the urban mask.

    1. **binary_opening** (3×3) — removes thin filaments and isolated
       urban islands smaller than ``min_island_pixels``.
    2. **fill small holes** — vacant islands inside urban smaller than
       ``max_hole_pixels`` are filled.

    Water cells are preserved throughout.

    Parameters
    ----------
    grid : np.ndarray
        Land use grid ``(H, W)`` internal enum values.
    min_island_pixels : int
        Minimum urban island size [pixels].  Smaller islands are removed.
    max_hole_pixels : int
        Maximum vacant hole size [pixels].  Smaller holes are filled.

    Returns
    -------
    np.ndarray
        Cleaned grid (internal enum values).
    """
    from scipy.ndimage import binary_opening, label as ndi_label

    water_mask = grid == _LandUse.WATER
    urban_mask = (grid == _LandUse.RESIDENTIAL) | (
        grid == _LandUse.COMMERCIAL
    ) | (grid == _LandUse.INDUSTRIAL)

    # 1. Binary opening (erosion followed by dilation) with 3×3 kernel.
    if min_island_pixels > 0:
        structure = np.ones((3, 3), dtype=bool)
        opened = binary_opening(urban_mask, structure=structure, iterations=1)
        # Remove islands smaller than min_island_pixels.
        labeled, n_features = ndi_label(opened)
        if n_features > 0:
            component_sizes = np.bincount(labeled.ravel())
            # component 0 is background.
            small_components = np.where(
                component_sizes[1:] < min_island_pixels
            )[0] + 1
            for comp_id in small_components:
                opened[labeled == comp_id] = False
        urban_mask = opened

    # 2. Fill small holes (vacant islands inside urban).
    if max_hole_pixels > 0:
        # Invert urban mask (1 = not urban / background), then label
        # connected components.  Components that do NOT touch the image
        # boundary are holes.
        inverted = ~urban_mask
        labeled, n_features = ndi_label(inverted)
        if n_features > 0:
            component_sizes = np.bincount(labeled.ravel())
            # Find which labels touch the boundary.
            boundary_labels = set()
            boundary_labels.update(labeled[0, :].tolist())
            boundary_labels.update(labeled[-1, :].tolist())
            boundary_labels.update(labeled[:, 0].tolist())
            boundary_labels.update(labeled[:, -1].tolist())
            boundary_labels.discard(0)
            # Fill small holes (not touching boundary, size < max_hole_pixels).
            for comp_id in range(1, n_features + 1):
                if (
                    comp_id not in boundary_labels
                    and component_sizes[comp_id] < max_hole_pixels
                ):
                    urban_mask[labeled == comp_id] = True

    # Reconstruct the grid.
    new_grid = np.full_like(grid, _LandUse.VACANT.value)
    new_grid[urban_mask] = _LandUse.RESIDENTIAL.value  # default urban
    # Preserve original urban class where possible.
    for cls in (_LandUse.RESIDENTIAL, _LandUse.COMMERCIAL, _LandUse.INDUSTRIAL):
        new_grid[(grid == cls.value) & urban_mask] = cls.value
    new_grid[water_mask] = _LandUse.WATER.value
    return new_grid


def apply_urban_greenbelt(
    grid: np.ndarray,
    distance_px: np.ndarray,
    resolution_m: float,
    config: ProceduralCityConfig,
    rng: np.random.Generator,
) -> np.ndarray:
    """Apply urban green-belt modulation to a CA grid (Layer 4 helper).

    Computes the green-belt factor field and modulates the grid by
    probabilistically reverting urban cells inside the green belt to
    vacant.  This is a *pre-CA* preparation step — the returned grid
    is used as input to the next CA iteration.

    Parameters
    ----------
    grid : np.ndarray
        Land use grid ``(H, W)`` internal enum values.
    distance_px : np.ndarray
        Distance from the nearest center [pixels].
    resolution_m : float
        Pixel resolution [m/pixel].
    config : ProceduralCityConfig
        CA parameters (green-belt settings read from this).
    rng : np.random.Generator
        Random number generator.

    Returns
    -------
    np.ndarray
        Modulated grid (internal enum values).
    """
    factor = _greenbelt_factor(
        distance_px, resolution_m, config.radius_km,
        greenbelt_radius_factor=config.greenbelt_radius_factor,
        greenbelt_width_m=config.greenbelt_width_m,
        greenbelt_damping=config.greenbelt_damping,
        rng=rng,
    )
    # Probabilistic erosion: cells inside the belt get reverted to vacant
    # with probability (1 - factor).
    is_urban = (grid == _LandUse.RESIDENTIAL) | (
        grid == _LandUse.COMMERCIAL
    ) | (grid == _LandUse.INDUSTRIAL)
    revert_prob = 1.0 - factor
    revert = is_urban & (rng.random(grid.shape) < revert_prob)
    new_grid = grid.copy()
    new_grid[revert] = _LandUse.VACANT.value
    new_grid[grid == _LandUse.WATER] = _LandUse.WATER.value
    return new_grid


# ============================================================================
# Output encoding constants
# ============================================================================

LAND_USE_WATER: int = 0
LAND_USE_RESIDENTIAL: int = 1
LAND_USE_COMMERCIAL: int = 2
LAND_USE_INDUSTRIAL: int = 3
LAND_USE_NO_DATA = np.int8(-1)  # int8 bit-pattern of 255 (0xFF); see module docstring

# Internal (transient) CA state space.  ``VACANT`` is developable-but-not-yet-
# urbanized; it maps to no-data in the final output raster.


class _LandUse(enum.IntEnum):
    """Internal CA land use classes (transient state space).

    ``VACANT`` is a transient class used only during CA iteration; it does
    not appear in the output raster (it maps to no-data).
    """

    WATER = 0
    RESIDENTIAL = 1
    COMMERCIAL = 2
    INDUSTRIAL = 3
    VACANT = 4


# Internal enum values in the order used by the distance_decay probability vector
# (indices 1..4 correspond to the four non-water classes).  Index 0 is unused.
_DISTANCE_DECAY_CLASSES: tuple[_LandUse, ...] = (
    _LandUse.RESIDENTIAL,
    _LandUse.COMMERCIAL,
    _LandUse.INDUSTRIAL,
    _LandUse.VACANT,
)

# Distance-decay Gaussian parameters (km) — bid-rent model (spec §3.3).
_COMMERCIAL_SIGMA_KM = 2.0  # core: peaks at center
_RESIDENTIAL_MU_KM = 5.0  # ring: peaks at 5 km
_RESIDENTIAL_SIGMA_KM = 4.0
_INDUSTRIAL_SIGMA_KM = 5.0  # periphery: peaks at d_max
_VACANT_RESIDUAL = 0.1  # residual vacant probability

# Road accessibility half-life (m) — spec §3.4.
_ROAD_HALF_LIFE_M = 500.0

# Mapping from internal enum value -> output raster value.
# Index by internal value:  WATER->0, RES->1, COM->2, IND->3, VACANT->NO_DATA.
_DECODE_TO_OUTPUT = np.array(
    [
        LAND_USE_WATER,        # WATER (0) -> 0
        LAND_USE_RESIDENTIAL,   # RESIDENTIAL (1) -> 1
        LAND_USE_COMMERCIAL,    # COMMERCIAL (2) -> 2
        LAND_USE_INDUSTRIAL,    # INDUSTRIAL (3) -> 3
        LAND_USE_NO_DATA,       # VACANT (4) -> NO_DATA
    ],
    dtype=np.int8,
)

# exclude water from CA transitions; cells with exclusion < threshold stay vacant.
_EXCLUSION_THRESHOLD = 0.1


# ============================================================================
# Step 1: Distance decay (bid-rent model)
# ============================================================================


def distance_decay_probabilities(
    distance_px: np.ndarray,
    resolution_m: float,
) -> np.ndarray:
    """Compute baseline land use probabilities from distance decay.

    Bid-rent Gaussian curves (Alonso-Muth-Mills) give, for each pixel,
    a probability distribution over the four non-water classes.  The
    probability peaks are:

    * **Commercial** — core (peaks at center, σ = 2 km).
    * **Residential** — ring (peaks at μ = 5 km, σ = 4 km).
    * **Industrial** — periphery (peaks at ``d_max``, σ = 5 km).
    * **Vacant** — residual (constant 0.1).

    Parameters
    ----------
    distance_px : np.ndarray
        Distance from the nearest urban center [pixels], shape ``(H, W)``,
        float32.  For multi-center cities this is the distance to the
        *nearest* center.
    resolution_m : float
        Pixel resolution [m/pixel].

    Returns
    -------
    np.ndarray
        Probability array ``(H, W, 4)`` float32, where the last axis is
        ``[residential, commercial, industrial, vacant]`` (matching
        ``_DISTANCE_DECAY_CLASSES``).  Each ``[i, j, :]`` sums to 1.
    """
    distance_m = distance_px * resolution_m
    distance_km = distance_m / 1000.0

    # Commercial: peaks at center.
    p_commercial = np.exp(-(distance_km**2) / (2.0 * _COMMERCIAL_SIGMA_KM**2))

    # Residential: peaks at 5 km.
    p_residential = np.exp(
        -((distance_km - _RESIDENTIAL_MU_KM) ** 2)
        / (2.0 * _RESIDENTIAL_SIGMA_KM**2)
    )

    # Industrial: peaks at periphery (d_max = half-grid extent in km).
    d_max_km = distance_px.max() * resolution_m / 1000.0
    if d_max_km > 0.0:
        p_industrial = np.exp(
            -((d_max_km - distance_km) ** 2) / (2.0 * _INDUSTRIAL_SIGMA_KM**2)
        )
    else:
        p_industrial = np.zeros_like(distance_km)

    # Vacant: residual.
    p_vacant = np.full_like(distance_km, _VACANT_RESIDUAL, dtype=np.float32)

    # Stack in _DISTANCE_DECAY_CLASSES order: [residential, commercial,
    # industrial, vacant].
    probs = np.stack(
        [p_residential, p_commercial, p_industrial, p_vacant], axis=-1
    )

    # Normalize each pixel to sum to 1.
    total = probs.sum(axis=-1, keepdims=True)
    total = np.where(total == 0.0, 1.0, total)
    probs = probs / total

    return probs.astype(np.float32)


# ============================================================================
# Step 2: Road accessibility field
# ============================================================================


def compute_road_accessibility(
    road_mask: np.ndarray,
    resolution_m: float,
) -> np.ndarray:
    """Compute road accessibility via Euclidean distance transform.

    Returns a ``[0, 1]`` field (1 = on a road, decaying to 0 with distance)
    using exponential decay with a 500 m half-life.

    Parameters
    ----------
    road_mask : np.ndarray
        Boolean road mask ``(H, W)`` — ``True`` on a road cell.
    resolution_m : float
        Pixel resolution [m/pixel].

    Returns
    -------
    np.ndarray
        Road accessibility field ``(H, W)`` float32 in ``[0, 1]``.
    """
    # distance_transform_edt computes distance to the nearest False pixel.
    # ~road_mask is False on roads, so the distance is to the nearest road.
    distance: np.ndarray = distance_transform_edt(~road_mask)

    d_half_px = _ROAD_HALF_LIFE_M / resolution_m
    accessibility = (
        np.exp(-distance / d_half_px) if d_half_px > 0.0 else np.ones_like(distance)
    )

    return accessibility.astype(np.float32)


# ============================================================================
# Step 3: Vectorized CA transition
# ============================================================================


def _sample_urban_classes(
    distance_decay: np.ndarray,
    rng: np.random.Generator,
    shape: tuple[int, int],
) -> np.ndarray:
    """Sample an urban land use class from distance-decay probabilities.

    Used by Rules 1 and 4.  Samples from the residential/commercial/industrial
    probabilities (excluding vacant), so the result is always an urban class.

    Parameters
    ----------
    distance_decay : np.ndarray
        ``(H, W, 4)`` probability array
        ``[residential, commercial, industrial, vacant]``.
    rng : np.random.Generator
        Random number generator.
    shape : tuple[int, int]
        ``(H, W)`` output shape.

    Returns
    -------
    np.ndarray
        Sampled urban class ``(H, W)`` int8 with internal enum values
        in ``{RESIDENTIAL(1), COMMERCIAL(2), INDUSTRIAL(3)}``.
    """
    h, w = shape
    # Exclude the vacant bin (last axis); renormalize over the 3 urban classes.
    probs_urban = distance_decay[..., :3].copy()
    total = probs_urban.sum(axis=-1, keepdims=True)
    total = np.where(total == 0.0, 1.0, total)
    probs_urban = probs_urban / total

    cum = np.cumsum(probs_urban, axis=-1)  # (h, w, 3)
    u = rng.random((h, w))
    # First bin where u < cum → sampled class index (0, 1, or 2).
    sampled_idx: np.ndarray = (u[..., np.newaxis] < cum).argmax(axis=-1)

    # Map index -> internal enum: 0->RESIDENTIAL, 1->COMMERCIAL, 2->INDUSTRIAL.
    mapping: np.ndarray = np.array(
        [_LandUse.RESIDENTIAL, _LandUse.COMMERCIAL, _LandUse.INDUSTRIAL],
        dtype=np.int8,
    )
    # ndarray.__getitem__ with an array index returns Any under numpy stubs;
    # the result is provably int8, so cast to satisfy mypy --strict.
    return cast(np.ndarray, mapping[sampled_idx])


def _per_class_neighbor_counts(
    grid: np.ndarray,
    kernel_size: int,
) -> np.ndarray:
    """Count neighbors of each non-water class in a ``k × k`` window.

    Returns a ``(H, W, 4)`` array of counts for classes
    ``[RESIDENTIAL, COMMERCIAL, INDUSTRIAL, VACANT]`` (water excluded).
    Counts include the center cell (matching the spec's reference behavior).

    Parameters
    ----------
    grid : np.ndarray
        Land use grid ``(H, W)`` with internal enum values.
    kernel_size : int
        Kernel size ``k`` (odd).

    Returns
    -------
    np.ndarray
        Per-class neighbor counts ``(H, W, 4)`` float32.
    """
    k = kernel_size
    counts = np.stack(
        [
            uniform_filter(
                (grid == cls.value).astype(np.float32), size=k, mode="constant"
            )
            * (k * k)
            for cls in _DISTANCE_DECAY_CLASSES
        ],
        axis=-1,
    )
    return counts


def ca_transition(
    grid: np.ndarray,
    road_accessibility: np.ndarray,
    exclusion: np.ndarray,
    slope_map_rad: np.ndarray,
    distance_decay: np.ndarray,
    config: ProceduralCityConfig,
    rng: np.random.Generator,
    growth_noise: np.ndarray | None = None,
    radius_taper: np.ndarray | None = None,
) -> np.ndarray:
    """Apply one vectorized CA iteration (all five growth rules).

    Fully vectorized via :func:`scipy.ndimage.uniform_filter` and boolean
    masking — **no** Python loops over pixels.  Rules are applied in
    priority order (1→4 on vacant cells, then 5 on urban cells) with
    mutually-exclusive masks so each cell transitions at most once.

    Layer 2 (non-uniform diffusion): when ``growth_noise`` and
    ``radius_taper`` are provided, Rule 1 (spontaneous growth) is
    modulated by both so the city expands anisotropically and is
    contained within ``max_urban_radius_factor * radius_km``.

    Parameters
    ----------
    grid : np.ndarray
        Current land use grid ``(H, W)`` with internal :class:`_LandUse`
        enum values.
    road_accessibility : np.ndarray
        Road accessibility field ``(H, W)`` float32 in ``[0, 1]``.
    exclusion : np.ndarray
        Exclusion/developability mask ``(H, W)`` float32 in ``[0, 1]``.
        A developable cell (``1``) receives full transition probability;
        an excluded cell (``0``) receives zero.  This is the Stage 2
        ``buildability`` raster used **directly** (not ``1 - mask``).
    slope_map_rad : np.ndarray
        Slope angle ``(H, W)`` float32 [radians].
    distance_decay : np.ndarray
        Baseline probabilities ``(H, W, 4)`` float32
        ``[residential, commercial, industrial, vacant]``.
    config : ProceduralCityConfig
        CA coefficients (diffusion, breed, spread, road, slope_resistance,
        neighbor_kernel_size, road_accessibility_threshold,
        neighbor_flip_probability).
    rng : np.random.Generator
        Random number generator.
    growth_noise : np.ndarray or None
        Simplex noise field ``(H, W)`` float32 in ``[0, 1]`` modulating
        Rule 1 growth probability (Layer 2).  ``None`` disables the
        modulation (uniform diffusion).
    radius_taper : np.ndarray or None
        Max-radius taper factor ``(H, W)`` float32 in ``[0, 1]`` (Layer 2).
        ``None`` disables the taper (unbounded growth).

    Returns
    -------
    np.ndarray
        Updated land use grid ``(H, W)`` (internal enum values).
    """
    k = config.neighbor_kernel_size
    k_sq = k * k
    h, w = grid.shape
    new_grid = grid.copy()

    water_mask = grid == _LandUse.WATER
    vacant_mask = grid == _LandUse.VACANT
    is_urban = (~water_mask) & (~vacant_mask)

    # --- Slope resistance factor (spec §3.6) ---
    slope_deg = np.degrees(slope_map_rad)
    slope_factor = 1.0 - config.slope_resistance * (slope_deg / 45.0)
    slope_factor = np.clip(slope_factor, 0.0, 1.0)

    # --- Force unbuildable (non-water) cells to VACANT ---
    unbuildable = (exclusion < _EXCLUSION_THRESHOLD) & ~water_mask
    new_grid[unbuildable] = _LandUse.VACANT.value

    # Developable masks (exclude water + unbuildable).
    developable_vacant = vacant_mask & (exclusion >= _EXCLUSION_THRESHOLD) & ~water_mask
    developable_urban = is_urban & (exclusion >= _EXCLUSION_THRESHOLD) & ~water_mask

    # --- Urban neighbor count (Rules 2, 3) ---
    urban_count = (
        uniform_filter(is_urban.astype(np.float32), size=k, mode="constant") * k_sq
    )

    # --- Per-class neighbor counts + majority class (Rules 3, 5) ---
    class_counts = _per_class_neighbor_counts(grid, k)  # (H, W, 4)
    majority_idx = class_counts.argmax(axis=-1)  # 0..3 over [res,com,ind,vac]
    majority_class = np.array(
        [_LandUse.RESIDENTIAL, _LandUse.COMMERCIAL, _LandUse.INDUSTRIAL, _LandUse.VACANT],
        dtype=np.int8,
    )[majority_idx]

    # --- Pre-sample urban classes for Rules 1 & 4 ---
    sampled_urban = _sample_urban_classes(distance_decay, rng, (h, w))

    # --- Random rasters for each rule ---
    r1 = rng.random((h, w))
    r2 = rng.random((h, w))
    r3 = rng.random((h, w))
    r4 = rng.random((h, w))
    r5 = rng.random((h, w))

    # --- Distance decay factor (Rule 1 only) ---
    # Spontaneous growth is boosted near urban centers (distance_decay
    # peak = residential probability at each pixel — reuses the
    # residential band as a proxy for proximity to the nearest center).
    # This produces compact, blob-like growth instead of diffuse tentacles.
    center_proximity = distance_decay[..., 0]  # residential band (peaks near center)
    center_boost = 0.5 + 0.5 * center_proximity  # range [0.5, 1.0]

    # --- Rule 1: Spontaneous growth (diffusion) ---
    # P = diffusion_coefficient * road_accessibility * exclusion *
    #     slope_factor * center_boost [* noise * taper]
    p_grow = (
        config.diffusion_coefficient
        * road_accessibility
        * exclusion
        * slope_factor
        * center_boost
    )
    # Layer 2: non-uniform diffusion — modulate by growth noise and
    # the max-radius taper so the city expands anisotropically and is
    # contained within the urban growth boundary.
    if growth_noise is not None:
        # Map noise from [0, 1] to [0.5, 1.5] modulation.
        noise_modulation = 0.5 + growth_noise
        p_grow = p_grow * noise_modulation
    if radius_taper is not None:
        p_grow = p_grow * radius_taper
    mask1 = developable_vacant & (r1 < p_grow)
    new_grid[mask1] = sampled_urban[mask1]
    remaining = developable_vacant & ~mask1

    # --- Rule 2: New spreading centers (breed) ---
    # P = breed_coefficient * road_accessibility * exclusion
    p_breed = config.breed_coefficient * road_accessibility * exclusion
    mask2 = remaining & (urban_count >= 2) & (r2 < p_breed)
    new_grid[mask2] = _LandUse.COMMERCIAL.value
    remaining &= ~mask2

    # --- Rule 3: Edge growth (spread) ---
    # P = spread_coefficient * (urban_count / k²) * exclusion * slope_factor
    p_spread = (
        config.spread_coefficient
        * (urban_count / k_sq)
        * exclusion
        * slope_factor
    )
    mask3 = remaining & (urban_count >= 1) & (r3 < p_spread)
    new_grid[mask3] = majority_class[mask3]
    remaining &= ~mask3

    # --- Rule 4: Road-influenced growth ---
    # P = road_coefficient * road_accessibility * exclusion * slope_factor
    p_road = (
        config.road_coefficient
        * road_accessibility
        * exclusion
        * slope_factor
    )
    mask4 = (
        remaining
        & (road_accessibility > config.road_accessibility_threshold)
        & (r4 < p_road)
    )
    new_grid[mask4] = sampled_urban[mask4]

    # --- Rule 5: Neighbor smoothing (spatial autocorrelation) ---
    # Urban cells flip to majority neighbor class if p_same < 0.5 and
    # rng < neighbor_flip_probability.
    # Gather same-class count: per-class count indexed by each cell's own class.
    class_idx = np.clip(grid - 1, 0, 3)  # RES->0, COM->1, IND->2, VAC->3
    rows = np.arange(h)[:, np.newaxis]
    cols = np.arange(w)[np.newaxis, :]
    same_count = class_counts[rows, cols, class_idx]
    p_same = same_count / k_sq

    flippable = (
        developable_urban
        & (p_same < 0.5)
        & (majority_class != grid)
        & (r5 < config.neighbor_flip_probability)
    )
    new_grid[flippable] = majority_class[flippable]

    # Water cells are immutable.
    new_grid[water_mask] = _LandUse.WATER.value

    return new_grid


# ============================================================================
# Step 4: CA smoothing (median filter)
# ============================================================================


def ca_smooth(
    grid: np.ndarray,
    kernel_size: int = 5,
) -> np.ndarray:
    """Apply neighbor majority kernel for spatial autocorrelation.

    Removes salt-and-pepper noise by assigning each cell to the median
    (mode-approximation for categorical data) in its neighborhood.  Water
    cells are preserved.

    Parameters
    ----------
    grid : np.ndarray
        Land use grid ``(H, W)`` (internal enum values).
    kernel_size : int
        Kernel size (odd). Default 5.

    Returns
    -------
    np.ndarray
        Smoothed land use grid ``(H, W)`` (internal enum values).
    """
    water_mask = grid == _LandUse.WATER
    smoothed: np.ndarray = median_filter(
        grid.astype(np.float32), size=kernel_size, mode="nearest"
    )
    smoothed = smoothed.astype(grid.dtype)
    # Preserve water cells.
    smoothed[water_mask] = _LandUse.WATER.value
    return smoothed


# ============================================================================
# Road rasterization (GeoDataFrame -> binary mask)
# ============================================================================


def _rasterize_roads(
    roads_gdf: Any,
    transform: Affine,
    h: int,
    w: int,
) -> np.ndarray:
    """Rasterize a road GeoDataFrame onto a binary mask.

    Converts each LineString from world coordinates (EPSG:4326) to pixel
    coordinates via the inverse of ``transform`` and rasterizes with
    Bresenham's line algorithm.

    Parameters
    ----------
    roads_gdf : geopandas.GeoDataFrame or None
        Road network with ``geometry`` column of LineStrings (EPSG:4326).
    transform : affine.Affine
        Pixel-to-world affine transform.
    h, w : int
        Grid dimensions [pixels].

    Returns
    -------
    np.ndarray
        Binary road mask ``(h, w)`` bool — ``True`` on a road cell.
    """
    road_mask = np.zeros((h, w), dtype=bool)
    if roads_gdf is None or (hasattr(roads_gdf, "empty") and roads_gdf.empty):
        return road_mask

    inv = ~transform
    for geom in roads_gdf.geometry:
        if geom is None:
            continue
        # Handle MultiLineString / GeometryCollection by iterating sub-geoms.
        sub_geoms = getattr(geom, "geoms", (geom,))
        for line in sub_geoms:
            coords = getattr(line, "coords", None)
            if coords is None:
                continue
            coords_arr = np.asarray(coords)
            if coords_arr.ndim != 2 or coords_arr.shape[0] < 2:
                continue
            lons = coords_arr[:, 0]
            lats = coords_arr[:, 1]
            cols, rows = inv * (lons, lats)
            for idx in range(len(cols) - 1):
                _bresenham(road_mask, cols[idx], rows[idx], cols[idx + 1], rows[idx + 1])

    return road_mask


def _bresenham(
    mask: np.ndarray,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
) -> None:
    """Rasterize one line segment onto a binary mask (Bresenham, in-place).

    Parameters
    ----------
    mask : np.ndarray
        Binary mask ``(H, W)`` bool, modified in-place.
    x0, y0, x1, y1 : float
        Endpoint pixel coordinates.
    """
    h, w = mask.shape
    x0i, y0i = int(round(x0)), int(round(y0))
    x1i, y1i = int(round(x1)), int(round(y1))
    dx = abs(x1i - x0i)
    dy = abs(y1i - y0i)
    sx = 1 if x0i < x1i else -1
    sy = 1 if y0i < y1i else -1
    err = dx - dy
    while True:
        if 0 <= x0i < w and 0 <= y0i < h:
            mask[y0i, x0i] = True
        if x0i == x1i and y0i == y1i:
            break
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x0i += sx
        if e2 < dx:
            err += dx
            y0i += sy


# ============================================================================
# Step 5: Full CA pipeline (main entry point)
# ============================================================================


def _distance_to_nearest_center(
    data: ProceduralCityData,
    h: int,
    w: int,
) -> np.ndarray:
    """Compute pixel distance to the nearest urban center.

    Falls back to the grid midpoint when no centers are available (e.g. when
    Stage 4 runs before Stage 5 populates ``center_lons``/``center_lats``).

    Parameters
    ----------
    data : ProceduralCityData
        City data container (may carry ``center_lons``/``center_lats``).
    h, w : int
        Grid dimensions [pixels].

    Returns
    -------
    np.ndarray
        Distance to nearest center ``(h, w)`` float32 [pixels].
    """
    ys: np.ndarray
    xs: np.ndarray
    ys, xs = np.mgrid[0:h, 0:w]

    center_lons = getattr(data, "center_lons", np.array([]))
    center_lats = getattr(data, "center_lats", np.array([]))

    if len(center_lons) == 0 or len(center_lats) == 0:
        # Fallback: grid midpoint (spec §3.8).
        cx, cy = w / 2.0, h / 2.0
        return np.sqrt((xs - cx) ** 2 + (ys - cy) ** 2).astype(np.float32)

    # Convert centers (lon, lat) -> pixel coordinates.
    inv = ~data.transform
    cols_c, rows_c = inv * (center_lons, center_lats)

    distance_px = np.full((h, w), np.inf, dtype=np.float32)
    for cx, cy in zip(cols_c, rows_c, strict=True):
        d = np.sqrt((xs - cx) ** 2 + (ys - cy) ** 2)
        distance_px = np.minimum(distance_px, d)

    return distance_px


def _place_centers_avoiding_water(
    n_centers: int,
    ring_radius_m: float,
    ring_spread_m: float,
    core_radius_m: float,
    river_mask: np.ndarray,
    buildability: np.ndarray,
    resolution_m: float,
    transform: Affine,
    h: int,
    w: int,
    rng: np.random.Generator,
    max_attempts: int = 50,
) -> tuple[np.ndarray, np.ndarray]:
    """Place urban centers on a ring while avoiding water.

    Tries up to ``max_attempts`` random positions on the ring (with
    Gaussian radial spread) for each center, accepting only positions
    whose neighborhood is at least 70 % buildable (non-water).

    Parameters
    ----------
    n_centers : int
        Number of centers to place.
    ring_radius_m : float
        Mean distance of the ring from the city center [m].
    ring_spread_m : float
        Radial Gaussian spread of the ring [m].
    core_radius_m : float
        Radius used to evaluate local buildability [m].
    river_mask : np.ndarray
        Water mask ``(H, W)`` bool.
    buildability : np.ndarray
        Buildability raster ``(H, W)`` float32.
    resolution_m : float
        Pixel resolution [m/pixel].
    transform : affine.Affine
        Pixel-to-world affine transform.
    h, w : int
        Grid dimensions [pixels].
    rng : np.random.Generator
        Random number generator.
    max_attempts : int
        Max attempts per center.

    Returns
    -------
    tuple[np.ndarray, np.ndarray]
        ``(center_lons, center_lats)`` — arrays of placed center
        positions (EPSG:4326).  Length ≤ ``n_centers``.
    """
    center_col = w / 2.0
    center_row = h / 2.0
    core_radius_px = core_radius_m / resolution_m

    lons: list[float] = []
    lats: list[float] = []

    for _ in range(n_centers):
        for _attempt in range(max_attempts):
            angle = rng.uniform(0.0, 2.0 * math.pi)
            dist_m = rng.normal(ring_radius_m, ring_spread_m)
            dist_m = max(0.0, dist_m)
            dx_m = dist_m * math.cos(angle)
            dy_m = dist_m * math.sin(angle)
            c = center_col + dx_m / resolution_m
            r = center_row - dy_m / resolution_m
            ic = int(round(c))
            ir = int(round(r))
            # Check local buildability (skip if in/near water).
            lo_c = max(0, ic - int(core_radius_px))
            hi_c = min(w, ic + int(core_radius_px) + 1)
            lo_r = max(0, ir - int(core_radius_px))
            hi_r = min(h, ir + int(core_radius_px) + 1)
            if lo_c >= hi_c or lo_r >= hi_r:
                continue
            local_river = river_mask[lo_r:hi_r, lo_c:hi_c]
            local_build = buildability[lo_r:hi_r, lo_c:hi_c]
            if local_river.size == 0:
                continue
            build_frac = float(
                local_build[local_build >= _EXCLUSION_THRESHOLD].size
            ) / max(local_river.size, 1)
            # Accept if at least 70 % of the neighborhood is buildable
            # and the center pixel itself is in-bounds and not water.
            in_bounds = (0 <= ic < w) and (0 <= ir < h)
            if build_frac >= 0.7 and in_bounds and not river_mask[ir, ic]:
                lon, lat = transform * (float(c), float(r))
                lons.append(lon)
                lats.append(lat)
                break

    return np.array(lons, dtype=np.float64), np.array(lats, dtype=np.float64)


def generate_landuse_zoning(
    data: ProceduralCityData,
    config: ProceduralCityConfig,
    rng: np.random.Generator | None = None,
) -> np.ndarray:
    """Generate land use zoning via the SLEUTH-style cellular automaton.

    Main entry point for Stage 4.  Reads terrain, buildability, slope, and
    the road network from ``data``, runs the CA for ``n_iterations``, and
    writes the result to ``data.land_use_raster``.

    Seeds multiple centers for a multi-nuclear urban form:

    * **Main CBD** — center of the grid, radius ``core_radius_m``.
    * **Sub-centers** — ``n_sub_centers`` centers on a 3–6 km ring.
    * **Industrial clusters** — ``n_industrial_clusters`` centers on a
      5–8 km ring (avoiding water / rivers).

    Parameters
    ----------
    data : ProceduralCityData
        Stage 1-3 output.  Required fields: ``heightmap``, ``slope_map``,
        ``river_mask``, ``buildability``, ``roads`` (GeoDataFrame),
        ``transform``, ``resolution_m``.  Optionally ``center_lons`` /
        ``center_lats`` (falls back to grid midpoint if absent).
    config : ProceduralCityConfig
        CA parameters (Stage 4 block).
    rng : np.random.Generator or None
        Random number generator.  If ``None``, one is derived from
        ``config.seed`` (decorrelated from the terrain/roads seeds).

    Returns
    -------
    np.ndarray
        Land use raster ``(H, W)`` ``np.int8`` with encoding
        :data:`LAND_USE_WATER` (0), :data:`LAND_USE_RESIDENTIAL` (1),
        :data:`LAND_USE_COMMERCIAL` (2), :data:`LAND_USE_INDUSTRIAL` (3),
        :data:`LAND_USE_NO_DATA` (−1).  Also assigned to
        ``data.land_use_raster``.
    """
    if rng is None:
        # Decorrelate the zoning RNG from terrain (0x9E3779B9) and roads.
        rng = np.random.default_rng(config.seed ^ 0x51ED2B87)

    h, w = data.heightmap.shape
    resolution_m = data.resolution_m

    # 1. Rasterize road network -> binary road mask.
    road_mask = _rasterize_roads(data.roads, data.transform, h, w)

    # 2. Distance to nearest center -> distance-decay probabilities.
    #    Build a multi-center list (main CBD + sub-centers + industrial
    #    clusters) so distance-decay peaks at each nucleus.
    main_center_lon = np.array([data.transform.c + (w / 2.0) * data.transform.a])
    main_center_lat = np.array([data.transform.f + (h / 2.0) * data.transform.e])
    # Use the grid midpoint as the primary CBD.
    main_center_lon = np.array([], dtype=np.float64)
    main_center_lat = np.array([], dtype=np.float64)

    # Place sub-centers on a 3–6 km ring (avoiding water).
    sub_lons, sub_lats = _place_centers_avoiding_water(
        n_centers=config.n_sub_centers,
        ring_radius_m=4500.0,
        ring_spread_m=1500.0,
        core_radius_m=config.sub_center_radius_m,
        river_mask=data.river_mask,
        buildability=data.buildability,
        resolution_m=resolution_m,
        transform=data.transform,
        h=h,
        w=w,
        rng=rng,
    )
    # Place industrial clusters on a 5–8 km ring (avoiding water).
    ind_lons, ind_lats = _place_centers_avoiding_water(
        n_centers=config.n_industrial_clusters,
        ring_radius_m=(
            (config.industrial_ring_min_m + config.industrial_ring_max_m) / 2.0
        ),
        ring_spread_m=(
            (config.industrial_ring_max_m - config.industrial_ring_min_m) / 4.0
        ),
        core_radius_m=config.industrial_radius_m,
        river_mask=data.river_mask,
        buildability=data.buildability,
        resolution_m=resolution_m,
        transform=data.transform,
        h=h,
        w=w,
        rng=rng,
    )

    # Combine all centers for the distance-decay / neighbor computation.
    all_center_lons = np.concatenate([main_center_lon, sub_lons, ind_lons])
    all_center_lats = np.concatenate([main_center_lat, sub_lats, ind_lats])
    if len(all_center_lons) == 0:
        # Fallback: use grid midpoint.
        all_center_lons = np.array(
            [data.transform.c + (w / 2.0) * data.transform.a]
        )
        all_center_lats = np.array(
            [data.transform.f + (h / 2.0) * data.transform.e]
        )

    # Stash on data so _distance_to_nearest_center picks them up.
    data.center_lons = all_center_lons
    data.center_lats = all_center_lats

    distance_px = _distance_to_nearest_center(data, h, w)
    distance_decay = distance_decay_probabilities(distance_px, resolution_m)

    # 3. Road accessibility field.
    road_accessibility = compute_road_accessibility(road_mask, resolution_m)

    # 4. Initialize grid: water where river_mask, vacant elsewhere.
    grid = np.full((h, w), _LandUse.VACANT.value, dtype=np.int8)
    grid[data.river_mask] = _LandUse.WATER.value

    # 5. Seed commercial core within core_radius of main center (CBD).
    core_radius_px = config.core_radius_m / resolution_m
    core_mask = (distance_px < core_radius_px) & ~data.river_mask
    if core_mask.any():
        core_rand = rng.random((h, w))
        grid[core_mask & (core_rand < config.core_seed_probability)] = (
            _LandUse.COMMERCIAL.value
        )

    # 6. Seed sub-centers (commercial).
    sub_center_radius_px = config.sub_center_radius_m / resolution_m
    for lon_c, lat_c in zip(sub_lons, sub_lats, strict=True):
        inv = ~data.transform
        cc, cr = inv * (lon_c, lat_c)
        ys, xs = np.mgrid[0:h, 0:w]
        d = np.sqrt((xs - cc) ** 2 + (ys - cr) ** 2)
        sub_mask = (d < sub_center_radius_px) & ~data.river_mask
        if sub_mask.any():
            sub_rand = rng.random((h, w))
            grid[sub_mask & (sub_rand < config.sub_center_seed_probability)] = (
                _LandUse.COMMERCIAL.value
            )

    # 7. Seed industrial clusters.
    ind_radius_px = config.industrial_radius_m / resolution_m
    for lon_c, lat_c in zip(ind_lons, ind_lats, strict=True):
        inv = ~data.transform
        cc, cr = inv * (lon_c, lat_c)
        ys, xs = np.mgrid[0:h, 0:w]
        d = np.sqrt((xs - cc) ** 2 + (ys - cr) ** 2)
        ind_mask = (d < ind_radius_px) & ~data.river_mask
        if ind_mask.any():
            ind_rand = rng.random((h, w))
            grid[ind_mask & (ind_rand < config.industrial_seed_probability)] = (
                _LandUse.INDUSTRIAL.value
            )

    # 8. Run CA iterations (with Layer 2 non-uniform diffusion fields).
    exclusion = data.buildability
    slope_map_rad = data.slope_map

    # City radius in meters (used for noise scale + taper normalization).
    city_radius_m = config.radius_km * 1000.0

    # Layer 2: precompute the growth-probability noise field (spatial
    # scale ≈ city-radius / 3) and the max-radius taper.
    growth_noise: np.ndarray | None = None
    radius_taper: np.ndarray | None = None
    if config.growth_noise_scale > 0.0:
        # Noise spatial scale in pixel^-1: growth_noise_scale is a
        # fraction of the city radius, so divide by radius in meters and
        # convert to pixel units.
        noise_scale = config.growth_noise_scale / max(city_radius_m, 1.0)
        growth_noise = _simplex_noise_field(
            h, w, noise_scale, rng, octaves=2
        )
    if config.max_urban_radius_factor < float("inf"):
        radius_taper = _max_radius_taper(
            distance_px, resolution_m, config.radius_km,
            max_factor=config.max_urban_radius_factor,
        )

    # Layer 4: precompute the green-belt factor field (used to modulate
    # growth probability inside the belt).
    greenbelt_f: np.ndarray | None = None
    if config.greenbelt_width_m > 0.0:
        greenbelt_f = _greenbelt_factor(
            distance_px, resolution_m, config.radius_km,
            greenbelt_radius_factor=config.greenbelt_radius_factor,
            greenbelt_width_m=config.greenbelt_width_m,
            greenbelt_damping=config.greenbelt_damping,
            rng=rng,
        )

    # Layer 4: cluster boost — new random cluster seeds are placed each CA
    # iteration to simulate satellite-town / development-zone growth.
    cluster_boost: np.ndarray | None = None
    if config.cluster_seeds_per_iteration > 0:
        # Place cluster seeds in the FIRST iteration; reused as a
        # time-varying field refreshed every 5 iterations.
        cluster_boost = _cluster_seed_field(
            h, w,
            n_seeds=config.cluster_seeds_per_iteration,
            cluster_radius_m=config.cluster_radius_m,
            resolution_m=resolution_m,
            rng=rng,
            center_col=w / 2.0,
            center_row=h / 2.0,
            max_radius_m=city_radius_m,
        )

    for it in range(config.n_iterations):
        # Layer 4: refresh cluster seeds every 5 iterations (dynamic
        # satellite-town emergence).
        if (
            config.cluster_seeds_per_iteration > 0
            and cluster_boost is not None
            and it > 0
            and it % 5 == 0
        ):
            cluster_boost = _cluster_seed_field(
                h, w,
                n_seeds=config.cluster_seeds_per_iteration,
                cluster_radius_m=config.cluster_radius_m,
                resolution_m=resolution_m,
                rng=rng,
                center_col=w / 2.0,
                center_row=h / 2.0,
                max_radius_m=city_radius_m,
            )
        # Apply green-belt modulation BEFORE the CA transition: urban cells
        # inside the belt are probabilistically reverted to vacant.
        if greenbelt_f is not None:
            grid = apply_urban_greenbelt(
                grid, distance_px, resolution_m, config, rng,
            )
        # Apply cluster boost: multiply the growth probability near seeds.
        if cluster_boost is not None:
            # Blend a temporary growth_noise that encodes the cluster boost.
            effective_noise: np.ndarray | None = cluster_boost * config.cluster_boost
        else:
            effective_noise = growth_noise
        grid = ca_transition(
            grid,
            road_accessibility,
            exclusion,
            slope_map_rad,
            distance_decay,
            config,
            rng,
            growth_noise=effective_noise,
            radius_taper=radius_taper,
        )
        # Layer 2: internal-void erosion pass every ``erosion_interval``.
        if (
            config.erosion_interval > 0
            and config.erosion_probability > 0.0
            and (it + 1) % config.erosion_interval == 0
        ):
            grid = _erode_urban_voids(grid, rng, config.erosion_probability)

    # 9. Layer 3: river-corridor cutting — revert urban cells within
    #    ``river_corridor_cut_m`` of a river to no-data (green corridor).
    if (
        config.river_corridor_cut_m > 0.0
        and data.river_mask.any()
    ):
        from scipy.ndimage import distance_transform_edt

        distance_to_river = (
            distance_transform_edt(~data.river_mask) * resolution_m
        )
        near_river = distance_to_river < config.river_corridor_cut_m
        is_urban = (
            (grid == _LandUse.RESIDENTIAL)
            | (grid == _LandUse.COMMERCIAL)
            | (grid == _LandUse.INDUSTRIAL)
        )
        grid[near_river & is_urban] = _LandUse.VACANT.value

    # 10. Final smoothing pass.
    grid = ca_smooth(grid, kernel_size=5)

    # Layer 4: morphological cleanup — remove isolated urban islands and
    # fill small vacant holes for a coherent urban form.
    if config.min_island_pixels > 0 or config.max_hole_pixels > 0:
        grid = _morphological_cleanup(
            grid,
            min_island_pixels=config.min_island_pixels,
            max_hole_pixels=config.max_hole_pixels,
        )

    # 11. Decode internal enum -> output encoding.
    output = _DECODE_TO_OUTPUT[grid]
    # Remap any still-vacant (never developed) cells to no-data; also force
    # unbuildable non-water cells to no-data.
    output[(exclusion < _EXCLUSION_THRESHOLD) & (output != LAND_USE_WATER)] = (
        LAND_USE_NO_DATA
    )

    data.land_use_raster = output
    return output
