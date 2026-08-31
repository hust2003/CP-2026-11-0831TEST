"""Configuration data model for the procedural city generator.

Defines :class:`ProceduralCityData` (Stage 1-2 terrain output) and
:class:`ProceduralCityConfig` (full parameter set for all 6 stages, flattened
for YAML serialization).

Design decision
---------------
``ProceduralCityData`` carries **only** the Stage 1-2 terrain fields
(``heightmap``, ``slope_map``, ``river_mask``, ``buildability``,
``transform``, ``resolution_m``, ``terrain_metadata``).  It does **not**
declare ``land_use_raster`` (Stage 4 output) or ``growth_steps``
(Stage 6 output) — those are added by subclassing ``ProceduralCityData``
in Stage 4/6.  This keeps the inheritance contract intact: a Stage 1-2
instance is a valid terrain container without optional land-use/growth
fields floating as ``None`` (see DECISIONS.md D60).

``ProceduralCityConfig`` extends :class:`~composer.virtual_city.VirtualCityConfig`
with the full parameter set for all 6 stages, **flattened** (not nested)
so the YAML representation is a single flat mapping per stage block.

Unit notes
---------
* ``slope_map`` raster is in **radians** (see ``compute_slope_map``).
* Slope *thresholds* (``max_slope_deg``, ``slope_threshold_deg``,
  ``sleuth_slope_critical_deg``) are in **degrees** per the spec tables.
  Stage code converts as needed.
* Length quantities in parameter classes are in **meters**; conversion to
  pixels happens at the ``_advance()`` call site (``length_px = length_m /
  cell_size_m``).

References
----------
* Stage 1-2 spec: ``docs/superpowers/specs/2026-08-25-procedural-city-stages-1-2.md``
* Stage 3-4 spec: ``docs/superpowers/specs/2026-08-25-procedural-city-stages-3-4.md``
* Stage 5-6 spec: ``docs/superpowers/specs/2026-08-25-procedural-city-stages-5-6.md``
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from affine import Affine

from composer.virtual_city import VirtualCityConfig, VirtualCityData

# ============================================================================
# Stage 1-2 output: terrain data container
# ============================================================================


@dataclass
class ProceduralCityData(VirtualCityData):
    """Programmatic city data — extends VirtualCityData with terrain rasters.

    All raster arrays share shape ``(H, W)``; pixel coordinates map to
    EPSG:4326 via ``transform``.  When consumed by
    ``compose_city(virtual=data)``, raster fields are written to a separate
    NPZ + ``meta.json`` ``terrain`` block, while vector fields
    (``buildings_raw``, ``roads``, ``landuse``) follow the existing GPKG
    path.

    Only Stage 1-2 terrain fields are declared here.  ``land_use_raster``
    (Stage 4 output, ``np.int8``) is declared with default ``None`` and
    populated by :func:`~composer.procedural_city.zoning.generate_landuse_zoning`;
    ``growth_steps`` (Stage 6) is **not** declared — Stage 6 subclasses
    ``ProceduralCityData`` to add it (DECISIONS.md D60).

    Attributes
    ----------
    heightmap : np.ndarray
        Elevation raster [m], shape ``(H, W)``, float32.
    slope_map : np.ndarray
        Slope angle [rad], shape ``(H, W)``, float32, range ``[0, π/2]``.
    river_mask : np.ndarray
        Water-body mask, shape ``(H, W)``, bool.  ``True`` = water.
    buildability : np.ndarray
        Construction suitability [0, 1], shape ``(H, W)``, float32.
        1.0 = fully suitable.
    transform : affine.Affine
        Pixel → world affine transform (rasterio style).
        ``world_x, world_y = transform * (col, row)``.
    resolution_m : float
        Ground distance per pixel [m].  Default 30.0 (Landsat scale).
    terrain_metadata : dict[str, Any]
        Terrain generation metadata (seed, parameters, river rank, etc.)
        — written to ``meta.json``.
    land_use_raster : np.ndarray or None
        Stage 4 land use raster ``(H, W)`` ``np.int8`` (see
        :mod:`~composer.procedural_city.zoning`).  ``None`` until Stage 4
        runs.  Populated by
        :func:`~composer.procedural_city.zoning.generate_landuse_zoning`.
    """

    heightmap: np.ndarray = field(
        default_factory=lambda: np.zeros((1, 1), dtype=np.float32)
    )
    slope_map: np.ndarray = field(
        default_factory=lambda: np.zeros((1, 1), dtype=np.float32)
    )
    river_mask: np.ndarray = field(
        default_factory=lambda: np.zeros((1, 1), dtype=bool)
    )
    buildability: np.ndarray = field(
        default_factory=lambda: np.zeros((1, 1), dtype=np.float32)
    )
    transform: Affine = field(default_factory=Affine.identity)
    resolution_m: float = 30.0
    terrain_metadata: dict[str, Any] = field(default_factory=dict)
    land_use_raster: np.ndarray | None = None

    # ── Stage 3-6 intermediate data (populated by pipeline) ──────────────
    road_segments: list = field(default_factory=list)
    """Road segments from Stage 3 (RoadSegment namedtuples)."""
    parcels: list = field(default_factory=list)
    """Land parcels from Stage 3 (Parcel namedtuples)."""


# ============================================================================
# Full configuration (all 6 stages, flattened)
# ============================================================================


@dataclass
class ProceduralCityConfig(VirtualCityConfig):
    target_building_area_m2: float = 200.0
    """Target footprint area per building [m2]. Used for dense building placement."""
    """Full parameter set for the 6-stage procedural city generator.

    Extends :class:`~composer.virtual_city.VirtualCityConfig` (which provides
    the city identity fields: ``city``, ``province``, ``climate_zone``,
    ``center_lon``, ``center_lat``, ``seed``, ``n_buildings``, ``n_clusters``,
    ``radius_km``, ``cluster_std_km``, ``road_grid_spacing_m``,
    ``building_type_mix``, ``population_total``, ``heating_area_10k_m2``,
    ``heating_area_residential_10k_m2``, ``heating_area_public_10k_m2``,
    ``n_centers``, ``center_spread_km``).

    All stage parameters are **flattened** (not nested dataclasses) for
    direct YAML serialization.  Defaults mirror the spec parameter tables.

    Stage 1-2: terrain + buildability
    ----------------------------------
    grid_shape : tuple[int, int]
        Raster dimensions ``(H, W)``.  Default ``(512, 512)``.
    resolution_m : float
        Pixel resolution [m/pixel].  Default 30.0.
    min_elevation_m, max_elevation_m : float
        Terrain elevation range [m].  Default 10.0 / 500.0.
    fbm_octaves, fbm_persistence, fbm_lacunarity, fbm_base_frequency
        fBm noise parameters.
    ridge_octaves, ridge_persistence, ridge_lacunarity, ridge_base_frequency, ridge_sharpness, ridge_weight
        Ridged multifractal parameters.
    ridge_mask : np.ndarray or None
        Spatial weight mask for ridged component (None = uniform).
    hydraulic_erosion_enabled, n_droplets, inertia, sediment_capacity_factor, erode_speed, deposit_speed, evaporate_speed, gravity, droplet_lifetime, erode_radius
        Particle hydraulic erosion parameters.
    thermal_erosion_enabled, talus_angle, thermal_iterations
        Thermal (talus) erosion parameters.
    fill_depressions_enabled, fill_epsilon
        Depression-filling (Priority-Flood) parameters.
    river_threshold, min_river_length
        River-network extraction parameters.
    max_slope_rad, steep_slope_rad, slope_transition_width
        Buildability slope suitability [rad].
    water_buffer_m : float
        Water exclusion buffer [m].
    buildability_min_elevation_m, buildability_max_elevation_m, buildability_flood_plain_m
        Buildability elevation limits [m].
    slope_weight, water_weight, elevation_weight, smooth_sigma
        Buildability overlay weights + Gaussian smoothing.

    Stage 3: road network (Parish-Müller L-system)
    ------------------------------------------------
    n_highway_seeds : int
        Radial highway seeds from center.
    highway_segment_m, highway_max_length : float
        Highway segment cap + total budget [m].
    street_segment_m, street_max_length : float
        Street segment cap + total budget [m].
    p_hw_branch, p_hw_straight, p_hw_halt : float
        Highway production probabilities (sum to 1.0).
    p_st_t, p_st_l, p_st_straight, p_st_halt : float
        Street production probabilities (sum to 1.0).
    p_street_spawn : float
        Probability a highway spawns a street branch.
    max_segments : int
        Safety cap on total road segments.
    road_buffer_m : float
        Road buffer for parcel extraction [m].
    sigma_px : float
        Population density Gaussian spread [pixels].
    min_segment_length_m, min_distance_to_road_m, max_slope_deg, snap_distance_m, snap_grid_angle_deg
        Local road constraints (meters / degrees).
    road_mode : str
        Road generator selector: ``"grid"`` (ring+radial+grid) or
        ``"lsystem"`` (Parish-Müller L-system).  Default ``"grid"``.
    n_rings : int
        Number of ring roads (grid mode).
    n_radials : int
        Number of radial arterials (grid mode).
    secondary_grid_spacing_m : float
        Secondary road grid spacing [m] (grid mode).
    local_street_spacing_m : float
        Local street grid spacing [m] (grid mode).  If 0, local
        streets are skipped (performance).
    road_jitter_m : float
        Lateral jitter applied to grid intersections [m] (grid mode).
    road_angle_jitter_deg : float
        Angular jitter applied to ring/radial curvature [degrees]
        (grid mode).

    Stage 4: land use (SLEUTH-style CA)
    ------------------------------------
    diffusion_coefficient, breed_coefficient, spread_coefficient, road_coefficient, slope_resistance
        SLEUTH CA growth coefficients.
    n_iterations : int
        Number of CA iterations.
    neighbor_kernel_size : int
        Neighbor influence kernel size (odd).
    core_radius_m, core_seed_probability
        Commercial core seeding parameters.
    road_accessibility_threshold, neighbor_flip_probability
        Rule 4 / Rule 5 thresholds.
    n_sub_centers : int
        Number of sub-centers (multi-center seeding, grid mode).
    sub_center_radius_m : float
        Sub-center influence radius [m].
    sub_center_seed_probability : float
        Seed probability for sub-center cells.
    n_industrial_clusters : int
        Number of industrial clusters (periphery seeding).
    industrial_radius_m : float
        Industrial cluster influence radius [m].
    industrial_seed_probability : float
        Seed probability for industrial cells.
    industrial_ring_min_m, industrial_ring_max_m : float
        Industrial cluster radial band [m] (min / max distance from center).

    # Layer 2: non-uniform diffusion
    growth_noise_scale, max_urban_radius_factor, erosion_interval, erosion_probability
        See dataclass field docstrings above (defined inline).

    # Layer 3: terrain-constrained zoning
    river_corridor_cut_m, buildability_noise_strength
        See dataclass field docstrings above (defined inline).

    # Layer 4: clustered growth + green belt
    greenbelt_radius_factor, greenbelt_width_m, greenbelt_damping, cluster_seeds_per_iteration, cluster_radius_m, cluster_boost, min_island_pixels, max_hole_pixels
        See dataclass field docstrings above (defined inline).

    Stage 5: buildings (CGA Shape)
    -------------------------------
    max_floors, min_floor_height_m, max_floor_height_m, height_noise_std_m, footprint_jitter_pct
        Global CGA controls.
    parcel_min_area_m2, parcel_max_area_m2, parcel_aspect_ratio_max, parcel_subdivision_prob, parcel_meridian
        Parcel subdivision parameters.
    setback_front_m, setback_side_m, setback_std_m
        Building setback [m].
    wwr_street, wwr_courtyard, wwr_std
        Window-to-wall ratio parameters.
    slope_threshold_deg, step_height_m, road_snap_radius_m, min_river_distance_m
        Terrain adaptation + road alignment.

    Stage 6: urban growth (SLEUTH CA, optional)
    --------------------------------------------
    sleuth_enabled : bool
        Enable SLEUTH urban growth simulation.
    sleuth_n_years, sleuth_seed_radius_m, sleuth_cell_size_m
        Growth simulation controls.
    sleuth_diffusion, sleuth_breed, sleuth_spread, sleuth_road_gravity, sleuth_road_gravity_length, sleuth_road_gravity_radius, sleuth_slope_critical_deg, sleuth_slope_exponent
        SLEUTH growth coefficients.
    sleuth_self_modify, sleuth_monte_carlo_runs
        Self-modification + ensemble controls.
    sleuth_far_max, sleuth_coverage_ratio
        SLEUTH → Stage 5 building density feedback.
    """

    # ── Stage 1: terrain generation ──────────────────────────────────────
    grid_shape: tuple[int, int] = (512, 512)
    resolution_m: float = 30.0

    # elevation scaling
    min_elevation_m: float = 10.0
    max_elevation_m: float = 500.0

    # fBm
    fbm_octaves: int = 6
    fbm_persistence: float = 0.5
    fbm_lacunarity: float = 2.0
    fbm_base_frequency: float = 1.0

    # ridged multifractal
    ridge_octaves: int = 6
    ridge_persistence: float = 0.5
    ridge_lacunarity: float = 2.0
    ridge_base_frequency: float = 1.0
    ridge_sharpness: float = 2.0
    ridge_weight: float = 0.5
    ridge_mask: np.ndarray | None = None

    # particle hydraulic erosion
    hydraulic_erosion_enabled: bool = True
    n_droplets: int = 200_000
    inertia: float = 0.05
    sediment_capacity_factor: float = 4.0
    erode_speed: float = 0.3
    deposit_speed: float = 0.3
    evaporate_speed: float = 0.01
    gravity: float = 4.0
    droplet_lifetime: int = 30
    erode_radius: int = 3

    # thermal erosion
    thermal_erosion_enabled: bool = True
    talus_angle: float = 0.04
    thermal_iterations: int = 5

    # depression filling
    fill_depressions_enabled: bool = True
    fill_epsilon: float = 1e-4

    # river network extraction
    river_threshold: float = 100.0
    min_river_length: int = 10

    # ── Stage 2: buildability ──────────────────────────────────────────
    # slope suitability [rad]
    max_slope_rad: float = 0.52
    steep_slope_rad: float = 0.78
    slope_transition_width: float = 0.087

    # water exclusion
    water_buffer_m: float = 100.0

    # elevation suitability [m]
    buildability_min_elevation_m: float = -float("inf")
    buildability_max_elevation_m: float = float("inf")
    buildability_flood_plain_m: float | None = None

    # overlay weights + smoothing
    slope_weight: float = 0.5
    water_weight: float = 0.3
    elevation_weight: float = 0.2
    smooth_sigma: float = 1.0

    # ── Stage 3: road network (Parish-Müller L-system) ──────────────────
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

    # local road constraints
    min_segment_length_m: float = 50.0
    min_distance_to_road_m: float = 30.0
    max_slope_deg: float = 15.0
    snap_distance_m: float = 50.0
    snap_grid_angle_deg: float = 90.0

    # grid-mode road network parameters
    road_mode: str = "grid"
    n_rings: int = 3
    n_radials: int = 10
    secondary_grid_spacing_m: float = 300.0
    local_street_spacing_m: float = 100.0
    road_jitter_m: float = 50.0
    road_angle_jitter_deg: float = 15.0

    # ── Stage 4: land use (SLEUTH-style CA) ─────────────────────────────
    diffusion_coefficient: float = 0.02
    breed_coefficient: float = 0.05
    spread_coefficient: float = 0.30
    road_coefficient: float = 0.15
    slope_resistance: float = 0.80
    n_iterations: int = 80
    neighbor_kernel_size: int = 3
    core_radius_m: float = 1500.0
    core_seed_probability: float = 0.7
    road_accessibility_threshold: float = 0.3
    neighbor_flip_probability: float = 0.2

    # Layer 2: non-uniform diffusion
    growth_noise_scale: float = 0.33
    """Spatial scale of the growth-probability Simplex noise field as a
    fraction of the city radius (0.33 ≈ city-radius / 3)."""
    max_urban_radius_factor: float = 1.2
    """Hard urban limit as a multiple of ``radius_km``.  Beyond
    ``0.8 * radius_km``, a Gaussian taper drives the diffusion
    probability to zero."""
    erosion_interval: int = 5
    """Run the internal-void erosion pass every this many CA iterations."""
    erosion_probability: float = 0.03
    """Probability that an urban cell is ``eroded`` (reverted to vacant)
    during an erosion pass (simulates parks / farmland inside the city)."""

    # Layer 3: terrain-constrained zoning
    river_corridor_cut_m: float = 200.0
    """Within this distance [m] of a river, urban cells are reverted to
    no-data (simulates a green corridor through the city)."""
    buildability_noise_strength: float = 0.15
    """Fraction of Simplex noise mixed into the final buildability raster
    (``b *= 0.85 + 0.15 * noise``) for irregular development boundaries."""

    # Layer 4: clustered growth + green belt
    greenbelt_radius_factor: float = 0.65
    """Mean radius of the urban green belt as a fraction of the city
    radius.  Growth probability inside the belt is multiplied by
    ``greenbelt_damping``."""
    greenbelt_width_m: float = 600.0
    """Width [m] of the green belt band (±1 std)."""
    greenbelt_damping: float = 0.3
    """Growth damping factor inside the green belt (×0.3)."""
    cluster_seeds_per_iteration: int = 4
    """Number of cluster seeds added per CA iteration for clustered growth."""
    cluster_radius_m: float = 200.0
    """Radius [m] within which cluster seeds boost growth probability."""
    cluster_boost: float = 1.5
    """Growth probability multiplier near cluster seeds."""
    min_island_pixels: int = 10
    """Post-processing: remove urban islands smaller than this many pixels."""
    max_hole_pixels: int = 5
    """Post-processing: fill vacant holes inside urban smaller than this."""

    # multi-center seeding (grid mode)
    n_sub_centers: int = 3
    sub_center_radius_m: float = 800.0
    sub_center_seed_probability: float = 0.5
    n_industrial_clusters: int = 2
    industrial_radius_m: float = 600.0
    industrial_seed_probability: float = 0.6
    industrial_ring_min_m: float = 5000.0
    industrial_ring_max_m: float = 8000.0

    # ── Stage 5: buildings (CGA Shape) ──────────────────────────────────
    max_floors: int = 50
    min_floor_height_m: float = 2.4
    max_floor_height_m: float = 6.0
    height_noise_std_m: float = 0.5
    footprint_jitter_pct: float = 0.03

    # parcel subdivision
    parcel_min_area_m2: float = 150.0
    parcel_max_area_m2: float = 2000.0
    parcel_aspect_ratio_max: float = 4.0
    parcel_subdivision_prob: float = 0.3
    parcel_meridian: str = "road-facing"

    # setback / WWR / roof
    setback_front_m: float = 3.0
    setback_side_m: float = 1.5
    setback_std_m: float = 1.0
    wwr_street: float = 0.35
    wwr_courtyard: float = 0.20
    wwr_std: float = 0.05

    # terrain adaptation + road alignment
    slope_threshold_deg: float = 8.0
    step_height_m: float = 1.5
    road_snap_radius_m: float = 80.0
    min_river_distance_m: float = 30.0

    # ── Stage 6: urban growth (SLEUTH CA, optional) ────────────────────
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
    sleuth_far_max: float = 4.0
    sleuth_coverage_ratio: float = 0.6
    urban_threshold: float = 0.5

    # ── Derived properties ──────────────────────────────────────────────

    @property
    def lon_min(self) -> float:
        """Left-bound longitude [deg] — grid is centered on ``center_lon``.

        The grid spans ``[lon_min, lon_min + W * res_m / (111320 * cos(lat))]``
        with ``center_lon`` at its midpoint.
        """
        W = self.grid_shape[1]
        return self.center_lon - (W * self.resolution_m) / (
            2 * 111_320.0 * np.cos(np.radians(self.center_lat))
        )

    @property
    def lat_max(self) -> float:
        """Top-bound latitude [deg] — grid is centered on ``center_lat``.

        The grid spans ``[lat_max - H * res_m / 111320, lat_max]``
        with ``center_lat`` at its midpoint.
        """
        H = self.grid_shape[0]
        return self.center_lat + (H * self.resolution_m) / (2 * 111_320.0)

    @property
    def terrain_seed(self) -> int:
        """Terrain RNG seed — derived from main seed (golden-ratio hash).

        Terrain, buildings, and roads use independent derived seeds to
        avoid cross-module correlation.
        """
        return self.seed ^ 0x9E3779B9

    # ── Validation ──────────────────────────────────────────────────────

    def __post_init__(self) -> None:
        """Validate probability invariants and parameter ranges.

        Raises
        ------
        ValueError
            If highway/street production probabilities do not sum to 1.0
            (within tolerance ``1e-6``), or if any probability lies
            outside ``[0, 1]``.
        """
        hw_sum = self.p_hw_branch + self.p_hw_straight + self.p_hw_halt
        if abs(hw_sum - 1.0) > 1e-6:
            raise ValueError(
                f"Highway probabilities must sum to 1.0, got {hw_sum} "
                f"(p_hw_branch={self.p_hw_branch}, "
                f"p_hw_straight={self.p_hw_straight}, "
                f"p_hw_halt={self.p_hw_halt})"
            )
        st_sum = (
            self.p_st_t + self.p_st_l + self.p_st_straight + self.p_st_halt
        )
        if abs(st_sum - 1.0) > 1e-6:
            raise ValueError(
                f"Street probabilities must sum to 1.0, got {st_sum} "
                f"(p_st_t={self.p_st_t}, p_st_l={self.p_st_l}, "
                f"p_st_straight={self.p_st_straight}, "
                f"p_st_halt={self.p_st_halt})"
            )
        # Range-check probabilities
        _prob_fields = {
            "p_hw_branch": self.p_hw_branch,
            "p_hw_straight": self.p_hw_straight,
            "p_hw_halt": self.p_hw_halt,
            "p_st_t": self.p_st_t,
            "p_st_l": self.p_st_l,
            "p_st_straight": self.p_st_straight,
            "p_st_halt": self.p_st_halt,
            "diffusion_coefficient": self.diffusion_coefficient,
            "breed_coefficient": self.breed_coefficient,
            "spread_coefficient": self.spread_coefficient,
            "road_coefficient": self.road_coefficient,
            "sleuth_diffusion": self.sleuth_diffusion,
            "sleuth_breed": self.sleuth_breed,
            "sleuth_spread": self.sleuth_spread,
            "sleuth_road_gravity": self.sleuth_road_gravity,
        }
        if not 0.0 <= self.urban_threshold <= 1.0:
            raise ValueError(
                f"urban_threshold must be in [0, 1], got {self.urban_threshold}"
            )
        for name, value in _prob_fields.items():
            if not 0.0 <= value <= 1.0:
                raise ValueError(
                    f"{name} must be in [0, 1], got {value}"
                )


    @classmethod
    def from_request(
        cls, data: dict[str, Any], city: str | None = None,
    ) -> ProceduralCityConfig:
        """Build a ProceduralCityConfig from a dict (e.g. API request).

        Parameters
        ----------
        data : dict
            Configuration values. Supported keys:
            - ``preset`` (str): "small", "medium", or "large" → applies
              default parameter sets.
            - ``overrides`` (dict): nested overrides for any field.
            - All other keys are treated as flat field overrides.

        city : str or None
            City name (if None, extracted from data["city"]).

        Returns
        -------
        ProceduralCityConfig
            Resolved configuration.
        """
        if city is None:
            city = data.pop("city", "procedural-city")
        # Pop preset BEFORE computing identity/overrides (preset is consumed
        # by the preset logic and must not reach cls(**merged)).
        preset_name = data.pop("preset", None)
        # Separate identity fields from override fields
        identity_fields = {
            "province", "climate_zone", "center_lon", "center_lat",
            "seed", "n_buildings", "radius_km", "n_clusters",
            "cluster_std_km", "road_grid_spacing_m",
            "building_type_mix", "population_total",
            "heating_area_10k_m2", "heating_area_residential_10k_m2",
            "heating_area_public_10k_m2", "n_centers", "center_spread_km",
        }
        identity = {k: v for k, v in data.items() if k in identity_fields}
        overrides = {k: v for k, v in data.items() if k not in identity_fields}
        # Apply preset overrides
        if preset_name is not None:
            presets = {
                "small": {"grid_shape": (256, 256), "resolution_m": 50.0, "min_elevation_m": 20.0, "max_elevation_m": 200.0},
                "medium": {"grid_shape": (512, 512), "resolution_m": 30.0, "min_elevation_m": 10.0, "max_elevation_m": 500.0},
                "large": {"grid_shape": (1024, 1024), "resolution_m": 20.0, "min_elevation_m": 0.0, "max_elevation_m": 1000.0},
            }
            if preset_name in presets:
                overrides = {**presets[preset_name], **overrides}
        # Flatten nested dict if provided
        if "overrides" in data:
            overrides = data["overrides"]
        merged = {**identity, "city": city, **overrides}
        # Fill defaults for missing required fields
        _defaults: dict[str, Any] = {
            "province": "陕西省",
            "climate_zone": "2",
            "center_lon": 108.94,
            "center_lat": 34.26,
            "seed": 42,
            "n_buildings": 500,
            "n_clusters": 4,
            "radius_km": 5.0,
            "cluster_std_km": 1.0,
            "road_grid_spacing_m": 200.0,
            "building_type_mix": {
                "residential": 0.65,
                "commercial": 0.2,
                "public": 0.1,
                "industrial": 0.05,
            },
            "population_total": 300_000,
            "heating_area_10k_m2": 1200.0,
            "heating_area_residential_10k_m2": 900.0,
            "heating_area_public_10k_m2": 300.0,
        }
        for field_name, default_value in _defaults.items():
            if field_name not in merged:
                merged[field_name] = default_value
        return cls(**merged)


# ============================================================================
# YAML loader
# ============================================================================


def load_procedural_config(yaml_path: str | Path) -> ProceduralCityConfig:
    """Parse a procedural-city YAML configuration file.

    The YAML file follows the structure of :class:`ProceduralCityConfig`:
    city-identity fields at the top level, stage parameters in ``terrain``,
    ``buildability``, ``road_params``, ``sleuth_params``, ``cga``, and
    ``sleuth_growth`` blocks (see the spec §5.4 for an example).

    Missing blocks fall back to :class:`ProceduralCityConfig` defaults.

    Parameters
    ----------
    yaml_path : str or Path
        Path to the YAML configuration file.

    Returns
    -------
    ProceduralCityConfig
        Fully-resolved configuration.

    Raises
    ------
    FileNotFoundError
        If the YAML file does not exist.
    ValueError
        If probability invariants are violated (see
        :meth:`ProceduralCityConfig.__post_init__`).
    """
    yaml_path = Path(yaml_path)
    with yaml_path.open("r", encoding="utf-8") as f:
        raw: dict[str, Any] = yaml.safe_load(f)

    center = raw["center"]
    terrain = raw.get("terrain", {}) or {}
    buildability = raw.get("buildability", {}) or {}
    road_params = raw.get("road_params", {}) or {}
    sleuth_params = raw.get("sleuth_params", {}) or {}
    cga = raw.get("cga", {}) or {}
    sleuth_growth = raw.get("sleuth_growth", {}) or {}

    elevation = terrain.get("elevation", {}) or {}
    fbm = terrain.get("fbm", {}) or {}
    ridged = terrain.get("ridged", {}) or {}
    hydraulic = terrain.get("hydraulic_erosion", {}) or {}
    thermal = terrain.get("thermal_erosion", {}) or {}
    fill = terrain.get("fill_depressions", {}) or {}
    river = terrain.get("river", {}) or {}

    bldg_slope = buildability.get("slope", {}) or {}
    bldg_water = buildability.get("water", {}) or {}
    bldg_elev = buildability.get("elevation", {}) or {}

    # Build the config — base identity from VirtualCityConfig
    config = ProceduralCityConfig(
        city=raw["city"],
        province=raw["province"],
        climate_zone=str(raw["climate_zone"]),
        center_lon=float(center["lon"]),
        center_lat=float(center["lat"]),
        seed=int(raw.get("seed", 0)),
        n_buildings=int(raw.get("n_buildings", 5000)),
        n_clusters=int(raw.get("n_clusters", 4)),
        radius_km=float(raw.get("radius_km", 5.0)),
        cluster_std_km=float(raw.get("cluster_std_km", 0.8)),
        road_grid_spacing_m=float(
            raw.get("road_grid_spacing_m", 200.0)
        ),
        building_type_mix=dict(raw.get("building_type_mix", {
            "residential": 0.65,
            "commercial": 0.20,
            "public": 0.10,
            "industrial": 0.05,
        })),
        population_total=int(raw.get("population_total", 100_000)),
        heating_area_10k_m2=raw.get("heating_area_10k_m2"),
        heating_area_residential_10k_m2=raw.get(
            "heating_area_residential_10k_m2"
        ),
        heating_area_public_10k_m2=raw.get("heating_area_public_10k_m2"),
        n_centers=int(raw.get("n_centers", 1)),
        center_spread_km=float(raw.get("center_spread_km", 5.0)),
        # ── Stage 1: terrain ──
        grid_shape=tuple(terrain.get("grid_shape", [512, 512])),
        resolution_m=float(terrain.get("resolution_m", 30.0)),
        min_elevation_m=float(elevation.get("min_m", 10.0)),
        max_elevation_m=float(elevation.get("max_m", 500.0)),
        fbm_octaves=int(fbm.get("octaves", 6)),
        fbm_persistence=float(fbm.get("persistence", 0.5)),
        fbm_lacunarity=float(fbm.get("lacunarity", 2.0)),
        fbm_base_frequency=float(fbm.get("base_frequency", 1.0)),
        ridge_octaves=int(ridged.get("octaves", 6)),
        ridge_persistence=float(ridged.get("persistence", 0.5)),
        ridge_lacunarity=float(ridged.get("lacunarity", 2.0)),
        ridge_base_frequency=float(ridged.get("base_frequency", 1.0)),
        ridge_sharpness=float(ridged.get("sharpness", 2.0)),
        ridge_weight=float(ridged.get("weight", 0.5)),
        hydraulic_erosion_enabled=bool(
            hydraulic.get("enabled", True)
        ),
        n_droplets=int(hydraulic.get("n_droplets", 200_000)),
        inertia=float(hydraulic.get("inertia", 0.05)),
        sediment_capacity_factor=float(
            hydraulic.get("sediment_capacity_factor", 4.0)
        ),
        erode_speed=float(hydraulic.get("erode_speed", 0.3)),
        deposit_speed=float(hydraulic.get("deposit_speed", 0.3)),
        evaporate_speed=float(hydraulic.get("evaporate_speed", 0.01)),
        gravity=float(hydraulic.get("gravity", 4.0)),
        droplet_lifetime=int(hydraulic.get("droplet_lifetime", 30)),
        erode_radius=int(hydraulic.get("radius", 3)),
        thermal_erosion_enabled=bool(thermal.get("enabled", True)),
        talus_angle=float(thermal.get("talus_angle", 0.04)),
        thermal_iterations=int(thermal.get("iterations", 5)),
        fill_depressions_enabled=bool(fill.get("enabled", True)),
        fill_epsilon=float(fill.get("epsilon", 1e-4)),
        river_threshold=float(river.get("threshold", 100.0)),
        min_river_length=int(river.get("min_length", 10)),
        # ── Stage 2: buildability ──
        max_slope_rad=float(bldg_slope.get("max_rad", 0.52)),
        steep_slope_rad=float(bldg_slope.get("steep_rad", 0.78)),
        slope_transition_width=float(
            bldg_slope.get("transition_width", 0.087)
        ),
        water_buffer_m=float(bldg_water.get("buffer_m", 100.0)),
        buildability_min_elevation_m=_nullable_float(
            bldg_elev.get("min_m")
        ),
        buildability_max_elevation_m=_nullable_float(
            bldg_elev.get("max_m")
        ),
        buildability_flood_plain_m=_nullable_float(
            bldg_elev.get("flood_plain_m")
        ),
        slope_weight=float(bldg_slope.get("weight", 0.5)),
        water_weight=float(bldg_water.get("weight", 0.3)),
        elevation_weight=float(bldg_elev.get("weight", 0.2)),
        smooth_sigma=float(buildability.get("smooth_sigma", 1.0)),
        # ── Stage 3: road network ──
        n_highway_seeds=int(road_params.get("n_highway_seeds", 6)),
        highway_segment_m=float(
            road_params.get("highway_segment_m", 1000.0)
        ),
        highway_max_length=float(
            road_params.get("highway_max_length", 10000.0)
        ),
        street_segment_m=float(
            road_params.get("street_segment_m", 200.0)
        ),
        street_max_length=float(
            road_params.get("street_max_length", 2000.0)
        ),
        p_hw_branch=float(road_params.get("p_hw_branch", 0.10)),
        p_hw_straight=float(road_params.get("p_hw_straight", 0.85)),
        p_hw_halt=float(road_params.get("p_hw_halt", 0.05)),
        p_st_t=float(road_params.get("p_st_t", 0.20)),
        p_st_l=float(road_params.get("p_st_l", 0.20)),
        p_st_straight=float(road_params.get("p_st_straight", 0.50)),
        p_st_halt=float(road_params.get("p_st_halt", 0.10)),
        p_street_spawn=float(road_params.get("p_street_spawn", 0.30)),
        max_segments=int(road_params.get("max_segments", 5000)),
        road_buffer_m=float(road_params.get("road_buffer_m", 20.0)),
        sigma_px=float(road_params.get("sigma_px", 50.0)),
        min_segment_length_m=float(
            road_params.get("min_segment_length_m", 50.0)
        ),
        min_distance_to_road_m=float(
            road_params.get("min_distance_to_road_m", 30.0)
        ),
        max_slope_deg=float(road_params.get("max_slope_deg", 15.0)),
        snap_distance_m=float(road_params.get("snap_distance_m", 50.0)),
        snap_grid_angle_deg=float(
            road_params.get("snap_grid_angle_deg", 90.0)
        ),
        # grid-mode road network
        road_mode=str(road_params.get("road_mode", "grid")),
        n_rings=int(road_params.get("n_rings", 3)),
        n_radials=int(road_params.get("n_radials", 10)),
        secondary_grid_spacing_m=float(
            road_params.get("secondary_grid_spacing_m", 300.0)
        ),
        local_street_spacing_m=float(
            road_params.get("local_street_spacing_m", 100.0)
        ),
        road_jitter_m=float(road_params.get("road_jitter_m", 50.0)),
        road_angle_jitter_deg=float(
            road_params.get("road_angle_jitter_deg", 15.0)
        ),
        # ── Stage 4: land use ──
        diffusion_coefficient=float(
            sleuth_params.get("diffusion_coefficient", 0.04)
        ),
        breed_coefficient=float(
            sleuth_params.get("breed_coefficient", 0.05)
        ),
        spread_coefficient=float(
            sleuth_params.get("spread_coefficient", 0.30)
        ),
        road_coefficient=float(
            sleuth_params.get("road_coefficient", 0.15)
        ),
        slope_resistance=float(
            sleuth_params.get("slope_resistance", 0.80)
        ),
        n_iterations=int(sleuth_params.get("n_iterations", 80)),
        neighbor_kernel_size=int(
            sleuth_params.get("neighbor_kernel_size", 3)
        ),
        core_radius_m=float(sleuth_params.get("core_radius_m", 1500.0)),
        core_seed_probability=float(
            sleuth_params.get("core_seed_probability", 0.7)
        ),
        road_accessibility_threshold=float(
            sleuth_params.get("road_accessibility_threshold", 0.3)
        ),
        neighbor_flip_probability=float(
            sleuth_params.get("neighbor_flip_probability", 0.2)
        ),
        # multi-center seeding
        n_sub_centers=int(sleuth_params.get("n_sub_centers", 3)),
        sub_center_radius_m=float(
            sleuth_params.get("sub_center_radius_m", 800.0)
        ),
        sub_center_seed_probability=float(
            sleuth_params.get("sub_center_seed_probability", 0.5)
        ),
        n_industrial_clusters=int(
            sleuth_params.get("n_industrial_clusters", 2)
        ),
        industrial_radius_m=float(
            sleuth_params.get("industrial_radius_m", 600.0)
        ),
        industrial_seed_probability=float(
            sleuth_params.get("industrial_seed_probability", 0.6)
        ),
        industrial_ring_min_m=float(
            sleuth_params.get("industrial_ring_min_m", 5000.0)
        ),
        industrial_ring_max_m=float(
            sleuth_params.get("industrial_ring_max_m", 8000.0)
        ),
        # Layer 2: non-uniform diffusion
        growth_noise_scale=float(
            sleuth_params.get("growth_noise_scale", 0.33)
        ),
        max_urban_radius_factor=float(
            sleuth_params.get("max_urban_radius_factor", 1.2)
        ),
        erosion_interval=int(sleuth_params.get("erosion_interval", 5)),
        erosion_probability=float(
            sleuth_params.get("erosion_probability", 0.03)
        ),
        # Layer 3: terrain-constrained zoning
        river_corridor_cut_m=float(
            sleuth_params.get("river_corridor_cut_m", 200.0)
        ),
        buildability_noise_strength=float(
            sleuth_params.get("buildability_noise_strength", 0.15)
        ),
        # Layer 4: clustered growth + green belt
        greenbelt_radius_factor=float(
            sleuth_params.get("greenbelt_radius_factor", 0.65)
        ),
        greenbelt_width_m=float(
            sleuth_params.get("greenbelt_width_m", 600.0)
        ),
        greenbelt_damping=float(
            sleuth_params.get("greenbelt_damping", 0.3)
        ),
        cluster_seeds_per_iteration=int(
            sleuth_params.get("cluster_seeds_per_iteration", 4)
        ),
        cluster_radius_m=float(
            sleuth_params.get("cluster_radius_m", 200.0)
        ),
        cluster_boost=float(sleuth_params.get("cluster_boost", 1.5)),
        min_island_pixels=int(sleuth_params.get("min_island_pixels", 10)),
        max_hole_pixels=int(sleuth_params.get("max_hole_pixels", 5)),
        # ── Stage 5: CGA buildings ──
        max_floors=int(cga.get("max_floors", 50)),
        min_floor_height_m=float(cga.get("min_floor_height_m", 2.4)),
        max_floor_height_m=float(cga.get("max_floor_height_m", 6.0)),
        height_noise_std_m=float(cga.get("height_noise_std_m", 0.5)),
        footprint_jitter_pct=float(cga.get("footprint_jitter_pct", 0.03)),
        parcel_min_area_m2=float(cga.get("parcel_min_area_m2", 150.0)),
        parcel_max_area_m2=float(cga.get("parcel_max_area_m2", 2000.0)),
        parcel_aspect_ratio_max=float(
            cga.get("parcel_aspect_ratio_max", 4.0)
        ),
        parcel_subdivision_prob=float(
            cga.get("parcel_subdivision_prob", 0.3)
        ),
        parcel_meridian=str(cga.get("parcel_meridian", "road-facing")),
        setback_front_m=float(cga.get("setback_front_m", 3.0)),
        setback_side_m=float(cga.get("setback_side_m", 1.5)),
        setback_std_m=float(cga.get("setback_std_m", 1.0)),
        wwr_street=float(cga.get("wwr_street", 0.35)),
        wwr_courtyard=float(cga.get("wwr_courtyard", 0.20)),
        wwr_std=float(cga.get("wwr_std", 0.05)),
        slope_threshold_deg=float(cga.get("slope_threshold_deg", 8.0)),
        step_height_m=float(cga.get("step_height_m", 1.5)),
        road_snap_radius_m=float(cga.get("road_snap_radius_m", 80.0)),
        min_river_distance_m=float(
            cga.get("min_river_distance_m", 30.0)
        ),
        # ── Stage 6: SLEUTH urban growth ──
        sleuth_enabled=bool(sleuth_growth.get("enabled", False)),
        sleuth_n_years=int(sleuth_growth.get("n_years", 30)),
        sleuth_seed_radius_m=float(
            sleuth_growth.get("seed_radius_m", 500.0)
        ),
        sleuth_cell_size_m=float(sleuth_growth.get("cell_size_m", 50.0)),
        sleuth_diffusion=float(sleuth_growth.get("diffusion", 0.1)),
        sleuth_breed=float(sleuth_growth.get("breed", 0.05)),
        sleuth_spread=float(sleuth_growth.get("spread", 0.2)),
        sleuth_road_gravity=float(
            sleuth_growth.get("road_gravity", 0.1)
        ),
        sleuth_road_gravity_length=float(
            sleuth_growth.get("road_gravity_length", 3.0)
        ),
        sleuth_road_gravity_radius=int(
            sleuth_growth.get("road_gravity_radius", 3)
        ),
        sleuth_slope_critical_deg=float(
            sleuth_growth.get("slope_critical_deg", 45.0)
        ),
        sleuth_slope_exponent=float(
            sleuth_growth.get("slope_exponent", 2.0)
        ),
        sleuth_self_modify=bool(sleuth_growth.get("self_modify", False)),
        sleuth_monte_carlo_runs=int(
            sleuth_growth.get("monte_carlo_runs", 10)
        ),
        sleuth_far_max=float(sleuth_growth.get("far_max", 4.0)),
        sleuth_coverage_ratio=float(
            sleuth_growth.get("coverage_ratio", 0.6)
        ),
    )

    # lon_min / lat_max are computed properties — not stored
    return config


def _nullable_float(value: Any) -> float | None:
    """Convert a YAML value to float or None (``null``/``None`` → None)."""
    if value is None:
        return None
    return float(value)
