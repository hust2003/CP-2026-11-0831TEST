"""Stage 2: Buildability mask computation.

Implements the buildability overlay from the spec
(``docs/superpowers/specs/2026-08-25-procedural-city-stages-1-2.md`` §4):

1. Slope suitability     — sigmoid decay between max_slope and steep_slope
2. Water exclusion       — distance-based buffer around rivers
3. Elevation suitability  — optional elevation limits + flood-plain decay
4. Weighted overlay      — multiplicative combination (weakest-link)

The main entry point is :func:`compute_buildability`, which takes a
:class:`~composer.procedural_city.config.ProceduralCityConfig` and a
terrain container (with ``heightmap``, ``slope_map``, ``river_mask``), and
returns the [0, 1] buildability raster.

Dependencies: ``scipy.ndimage`` (distance_transform_edt, gaussian_filter).
"""

from __future__ import annotations

import numpy as np

from composer.procedural_city.config import ProceduralCityConfig, ProceduralCityData

# ---------------------------------------------------------------------------
# Step 1: Slope suitability
# ---------------------------------------------------------------------------


def slope_suitability(
    slope_map: np.ndarray,
    max_slope_rad: float = 0.52,
    steep_slope_rad: float = 0.78,
    transition_width: float = 0.087,
) -> np.ndarray:
    """Slope suitability score.

    Piecewise function:
    - slope ≤ max_slope: fully suitable (1.0)
    - max_slope < slope < steep_slope: sigmoid decay
    - slope ≥ steep_slope: fully unsuitable (0.0)

    Parameters
    ----------
    slope_map : np.ndarray
        Slope angle [rad], (H, W), float32.
    max_slope_rad : float
        Max buildable slope [rad]. Decay starts above this.
    steep_slope_rad : float
        Critical slope [rad]. Fully unsuitable above this.
    transition_width : float
        Transition zone width [rad]. Controls decay steepness.

    Returns
    -------
    np.ndarray
        Slope suitability [0, 1], (H, W), float32.
    """
    suitability = np.ones_like(slope_map, dtype=np.float32)

    # Transition zone: sigmoid decay
    transition_mask = (slope_map > max_slope_rad) & (slope_map < steep_slope_rad)
    if transition_mask.any():
        t = (slope_map[transition_mask] - max_slope_rad) / transition_width
        suitability[transition_mask] = 1.0 / (1.0 + np.exp(t * 6.0 - 3.0))

    # Critical zone: fully excluded
    suitability[slope_map >= steep_slope_rad] = 0.0

    return suitability


# ---------------------------------------------------------------------------
# Step 2: Water exclusion
# ---------------------------------------------------------------------------


def water_exclusion(
    river_mask: np.ndarray,
    buffer_distance_m: float = 50.0,
    resolution_m: float = 30.0,
) -> np.ndarray:
    """Water exclusion score.

    Distance-based buffer around water bodies:
    - distance = 0 (water itself): 0.0
    - 0 < distance < buffer: linear ramp
    - distance ≥ buffer: 1.0

    Parameters
    ----------
    river_mask : np.ndarray
        Water mask (H, W), bool. True = water.
    buffer_distance_m : float
        Buffer distance [m]. Exclusion zone around water.
    resolution_m : float
        Pixel resolution [m/pixel].

    Returns
    -------
    np.ndarray
        Water exclusion score [0, 1], (H, W), float32.
    """
    from scipy.ndimage import distance_transform_edt

    # Distance from each pixel to nearest water pixel
    # distance_transform_edt computes distance to False (non-water) pixels
    distance_to_water = distance_transform_edt(~river_mask) * resolution_m

    # Linear buffer ramp
    buffer_pixels = buffer_distance_m / resolution_m
    suitability: np.ndarray = np.clip(
        np.asarray(distance_to_water) / buffer_pixels, 0.0, 1.0,
    ).astype(np.float32)

    return suitability


# ---------------------------------------------------------------------------
# Step 3: Elevation suitability
# ---------------------------------------------------------------------------


def elevation_suitability(
    heightmap: np.ndarray,
    min_elevation_m: float = -np.inf,
    max_elevation_m: float = np.inf,
    flood_plain_m: float | None = None,
) -> np.ndarray:
    """Elevation suitability score.

    Parameters
    ----------
    heightmap : np.ndarray
        Elevation field (H, W), float32 [m].
    min_elevation_m : float
        Minimum buildable elevation [m]. Below this = flood risk.
    max_elevation_m : float
        Maximum buildable elevation [m]. Above this = high altitude.
    flood_plain_m : float or None
        Flood-plain elevation [m]. If set, linear decay between
        ``min_elevation_m`` and ``flood_plain_m``.

    Returns
    -------
    np.ndarray
        Elevation suitability [0, 1], (H, W), float32.
    """
    suitability = np.ones_like(heightmap, dtype=np.float32)

    # High-altitude exclusion
    if np.isfinite(max_elevation_m):
        suitability = np.where(heightmap > max_elevation_m, 0.0, suitability)

    # Low-elevation / flood-plain decay
    if flood_plain_m is not None and np.isfinite(min_elevation_m):
        flood_zone = (heightmap >= min_elevation_m) & (heightmap < flood_plain_m)
        if flood_zone.any():
            suitability[flood_zone] = (heightmap[flood_zone] - min_elevation_m) / (
                flood_plain_m - min_elevation_m
            )

    # Below minimum fully excluded (only when no flood-plain decay active)
    if np.isfinite(min_elevation_m) and flood_plain_m is None:
        suitability[heightmap < min_elevation_m] = 0.0

    return suitability


# ---------------------------------------------------------------------------
# Step 4: Weighted overlay
# ---------------------------------------------------------------------------


def compute_buildability(
    config: ProceduralCityConfig,
    data: ProceduralCityData,
) -> ProceduralCityData:
    """Compute the composite buildability mask (Stage 2 main function).

    Weighted multiplicative overlay::

        buildability = slope_s^w_s × water_s^w_w × elev_s^w_e × ridge × noise_mod

    where w_s + w_w + w_e = 1 (normalized weights).  The multiplicative form
    enforces a "weakest-link" constraint: any factor near zero drives the
    composite near zero.

    Layer 3 (terrain constraints) adds two more multiplicative factors:

    * **Ridge barrier** — pixels near ridge lines (high slope + high
      curvature) are marked low-buildability, simulating mountain ridges
      that block urban expansion.
    * **Buildability noise** — a small Simplex noise term
      (``b *= 0.85 + 0.15 * noise``) irregularizes the development
      boundary so cities don't end on a perfect rectangle.

    The function mutates ``data`` in place (populates ``data.buildability``)
    and returns it for chaining.

    Parameters
    ----------
    config : ProceduralCityConfig
        Full configuration (buildability parameters read from this).
    data : ProceduralCityData
        Terrain data from Stage 1 (``heightmap``, ``slope_map``,
        ``river_mask`` must be populated).

    Returns
    -------
    ProceduralCityData
        The same container, with ``data.buildability`` populated.
    """
    # 1. Slope suitability
    slope_s = slope_suitability(
        data.slope_map,
        max_slope_rad=config.max_slope_rad,
        steep_slope_rad=config.steep_slope_rad,
        transition_width=config.slope_transition_width,
    )

    # 2. Water exclusion (primary buffer from config).
    water_s = water_exclusion(
        data.river_mask,
        buffer_distance_m=config.water_buffer_m,
        resolution_m=data.resolution_m,
    )

    # 2b. River-corridor buffer (200 m) — keeps urbanization set back
    #     from riverbanks for ecological corridors (spec Layer 3).
    river_corridor_s = water_exclusion(
        data.river_mask,
        buffer_distance_m=200.0,
        resolution_m=data.resolution_m,
    )

    # 3. Elevation suitability
    elev_s = elevation_suitability(
        data.heightmap,
        min_elevation_m=config.buildability_min_elevation_m,
        max_elevation_m=config.buildability_max_elevation_m,
        flood_plain_m=config.buildability_flood_plain_m,
    )

    # 4. Weighted multiplicative overlay — includes the river-corridor
    #    buffer as an additional multiplicative factor (weakest-link).
    total_weight = config.slope_weight + config.water_weight + config.elevation_weight
    if total_weight <= 0:
        # Degenerate: all weights zero → uniform suitability
        buildability = np.ones_like(data.slope_map, dtype=np.float32)
    else:
        w_s = config.slope_weight / total_weight
        w_w = config.water_weight / total_weight
        w_e = config.elevation_weight / total_weight
        buildability = (
            (slope_s**w_s) * (water_s**w_w) * (elev_s**w_e) * river_corridor_s
        )

    # 4b. Layer 3: ridge-barrier factor — detect ridge-like terrain
    #     (high slope + high curvature) and suppress buildability in a
    #     100–200 m buffer on either side.
    ridge_factor = _ridge_barrier_factor(
        data.heightmap,
        data.slope_map,
        data.river_mask,
        resolution_m=data.resolution_m,
    )
    buildability = buildability * ridge_factor

    # 5. Optional Gaussian smoothing (removes grid artifacts)
    if config.smooth_sigma > 0:
        from scipy.ndimage import gaussian_filter

        buildability = gaussian_filter(buildability, sigma=config.smooth_sigma)

    # 5b. Layer 3: buildability noise — mixes a small Simplex noise term
    #     into the final buildability so the urban boundary is irregular
    #     (not a clean rectangle).
    if config.buildability_noise_strength > 0.0:
        h, w = data.heightmap.shape
        noise_field = _buildability_noise(
            h, w, data.resolution_m, config.buildability_noise_strength,
        )
        buildability = (
            buildability * (1.0 - config.buildability_noise_strength)
            + buildability * config.buildability_noise_strength * noise_field
        )

    data.buildability = buildability.astype(np.float32)

    return data


def _ridge_barrier_factor(
    heightmap: np.ndarray,
    slope_map: np.ndarray,
    river_mask: np.ndarray,
    resolution_m: float,
    ridge_slope_threshold_rad: float = 0.35,
    barrier_distance_m: float = 150.0,
) -> np.ndarray:
    """Compute a ridge-barrier factor (1 = no barrier, 0 = fully blocked).

    Ridges are detected as pixels where slope is above
    ``ridge_slope_threshold_rad`` (~20°).  A buffer of
    ``barrier_distance_m`` is dilated around each ridge pixel; within
    the buffer buildability is linearly ramped from 0 (at the ridge)
    to 1 (at the buffer edge).

    Parameters
    ----------
    heightmap : np.ndarray
        Elevation [m], ``(H, W)``, float32.
    slope_map : np.ndarray
        Slope [rad], ``(H, W)``, float32.
    river_mask : np.ndarray
        Water mask ``(H, W)`` bool (excluded from ridge detection).
    resolution_m : float
        Pixel resolution [m/pixel].
    ridge_slope_threshold_rad : float
        Slope above which a pixel is considered a ridge [rad].  Default 0.35.
    barrier_distance_m : float
        Buffer distance [m] around ridges where buildability is suppressed.

    Returns
    -------
    np.ndarray
        Ridge-barrier factor ``(H, W)`` float32 in ``[0, 1]``.
    """
    from scipy.ndimage import distance_transform_edt

    # Ridge pixels = steep + not water.
    is_ridge = (slope_map > ridge_slope_threshold_rad) & (~river_mask)
    if not is_ridge.any():
        return np.ones_like(slope_map, dtype=np.float32)

    # Distance from each pixel to the nearest ridge pixel.
    distance_to_ridge = distance_transform_edt(~is_ridge) * resolution_m
    barrier_px = barrier_distance_m / max(resolution_m, 1.0)

    # Linear ramp: 0 at ridge → 1 at barrier_distance_m.
    factor: np.ndarray = np.clip(
        np.asarray(distance_to_ridge) / max(barrier_px, 1.0), 0.0, 1.0,
    )
    # Ridge pixels themselves get 0.
    factor[is_ridge] = 0.0
    return factor.astype(np.float32)


def _buildability_noise(
    H: int,
    W: int,
    resolution_m: float,
    strength: float,
    spatial_scale_m: float = 1000.0,
) -> np.ndarray:
    """Generate a smooth Simplex noise field for buildability irregularization.

    Used to perturb the buildability raster so the urban boundary is
    organic (not a clean rectangle / bar code).

    Parameters
    ----------
    H, W : int
        Grid dimensions [pixels].
    resolution_m : float
        Pixel resolution [m/pixel].
    strength : float
        Noise strength (0 = no noise, 1 = full noise modulation).
    spatial_scale_m : float
        Spatial scale of the noise [m].  Default 1000.0 (≈ 1 km features).

    Returns
    -------
    np.ndarray
        Noise field ``(H, W)`` float32 in ``[0, 1]``.
    """
    try:
        import opensimplex  # type: ignore[import-untyped]
    except ImportError:
        return np.full((H, W), 0.5, dtype=np.float32)

    opensimplex.seed(H * 1000 + W)  # deterministic per grid shape
    yy, xx = np.mgrid[0:H, 0:W]
    freq = 1.0 / max(spatial_scale_m / max(resolution_m, 1.0), 1.0)
    vnoise = np.frompyfunc(
        lambda y, x: opensimplex.noise2(x * freq, y * freq), 2, 1
    )
    raw_noise = np.asarray(vnoise(xx, yy), dtype=np.float64)
    field = raw_noise.astype(np.float32)
    # Map from roughly [-1, 1] to [0, 1].
    f_min = field.min()
    f_max = field.max()
    if f_max > f_min:
        field = (field - f_min) / (f_max - f_min)
    else:
        field = np.full((H, W), 0.5, dtype=np.float32)
    return field.astype(np.float32)
