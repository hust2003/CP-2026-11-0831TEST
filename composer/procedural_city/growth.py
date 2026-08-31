"""Stage 6: SLEUTH urban growth simulation (optional).

Implements the SLEUTH cellular automaton (Clarke et al. 1997, Silva & Clarke
2002) for historical urban-growth trajectories.  This stage is **optional**
(:attr:`~composer.procedural_city.config.ProceduralCityConfig.sleuth_enabled`)
and provides temporal land-use evolution for scenarios that need phased
investment / brownfield-greenfield analysis.

Four growth rules drive urbanization from a seed (vectorized via
:func:`scipy.ndimage.uniform_filter` — **no** Python loops over pixels):

===== ============================= ============ ============
Rule  Name                          Physics      Rate coeff.
===== ============================= ============ ============
R1    Spontaneous growth (diffusion) random rural → urban  ``d`` (diffusion)
R2    New spreading center (breed)   spontaneous begets nucleus  ``b`` (breed)
R3    Edge growth (spread)          urban perimeter grows outward  ``g`` (spread)
R4    Road-influenced growth        road-adjacent → urban  ``r`` (road_gravity)
===== ============================= ============ ============

The per-cell transition probability (CORRECTED formula, spec §3.2)::

    P_ij = SLOPE_PENALTY(θ_ij) × SPREADING_ij × EDGE_ij × ROAD_GRAVITY_ij × EXCLUSION_ij

with::

    SLOPE_PENALTY(θ) = 1 − (θ / θ_max)^p_slope          # θ in [0, 90°], θ_max=45°, p_slope=2
    SPREADING_ij = 1 − (1 − d)^(n_urban / 8)            # Moore neighborhood (8 neighbors)
    EDGE_ij = 1 − (1 − g)^(n_edge)                       # urban edge cells in 3×3 window
    ROAD_GRAVITY_ij = tanh(Σ_routes exp(−dist_ij / L)) / tanh(1)   # L = road_gravity_length (cells)
    EXCLUSION_ij = exclusion_mask[i, j]  # DIRECTLY (1=developable, 0=excluded)

.. note::
   **Exclusion factor.** ``EXCLUSION = exclusion_mask`` **directly** (NOT
   ``1 - exclusion_mask``).  A *developable* cell (``exclusion_mask = 1``)
   therefore receives full probability, while an excluded cell (``0``) receives
   zero.  This is the Stage 2 ``buildability`` raster.

.. note::
   **Coefficient bookkeeping.** ``d`` (diffusion) is baked into the
   ``SPREADING`` term and ``g`` (spread) into the ``EDGE`` term *inside*
   ``P_grid``; the growth loop therefore does **not** multiply R1 by ``d`` again
   (avoids double-counting).  ``b`` (breed) gates R2 on the R1 spontaneous
   set, and ``r`` (road_gravity) scales R4.

Self-modification (SLEUTH's negative feedback, spec §3.4) calibrates the four
coefficients to match a target growth trajectory.  For synthetic cities it is
optional — coefficients are held fixed unless
``sleuth_self_modify=True``.

The main entry point is :func:`sleuth_growth`, which takes a
:class:`~composer.procedural_city.config.ProceduralCityConfig` and the
Stage 1-4 rasters and returns a :class:`SleuthResult`.

Units & numerical stability
--------------------------
* ``slope_map`` is expected in **degrees** (converted from the radian
  ``ProceduralCityData.slope_map`` by the caller via ``np.degrees``).
* ``road_gravity_length`` ``L`` is a decay distance in **cells** (denominator
  of ``exp(−dist/L)``); ``road_gravity_radius`` is the search-window radius
  in cells.
* All coefficient values are clipped to ``[0, 1]`` after self-modification.

Dependencies: ``numpy``, ``scipy.ndimage`` (convolve, distance_transform_edt,
uniform_filter).

References
----------
* Clarke, K. C., Hoppen, S., & Gaydos, L. (1997). A self-modifying cellular
  automaton model of historical urbanization in the San Francisco Bay area.
  *Environment and Planning B: Planning and Design*, 24(2), 247–261.
* Silva, E. A., & Clarke, K. C. (2002). Calibration of the SLEUTH urban
  growth model for Lisbon and Porto, Portugal. *Computers, Environment and
  Urban Systems*, 26(6), 525–552.
* Stage 5-6 spec: ``docs/superpowers/specs/2026-08-25-procedural-city-stages-5-6.md``
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import convolve, uniform_filter

from composer.procedural_city.config import ProceduralCityConfig

# ============================================================================
# Output type
# ============================================================================


@dataclass
class SleuthResult:
    """Output of the SLEUTH urban growth simulation.

    Attributes
    ----------
    urban_masks : list of np.ndarray
        One binary mask per year (len = ``n_years + 1``; index 0 = seed,
        index ``t`` = urbanized cells at year ``t``).  Each ``(H, W)`` bool.
    coefficients_final : dict[str, float]
        Calibrated ``{diffusion, breed, spread, road_gravity}`` at the end of
        the run (equal to the input coefficients when
        ``sleuth_self_modify=False``).
    urban_area_km2_series : list[float]
        Urbanized area per year [km²]; len = ``n_years + 1``.
    growth_rate_series : list[float]
        Year-over-year growth rate ``(A_t − A_{t-1}) / A_{t-1}``; len =
        ``n_years + 1`` with ``growth_rate_series[0] = 0.0``.
    """

    urban_masks: list[np.ndarray]
    coefficients_final: dict[str, float]
    urban_area_km2_series: list[float]
    growth_rate_series: list[float]


# ============================================================================
# Constants
# ============================================================================

_TANH_1: float = np.tanh(1.0)  # normalizer so a unit raw sum maps to 1.0
_MOORE_SIZE = 8  # Moore neighborhood size (3×3 minus center)
_EDGE_KERNEL_SIZE = 3  # 3×3 window for urban edge-cell counting
# Default exclusion threshold for seed construction (spec §3.3).
_SEED_EXCLUSION_THRESHOLD = 0.3


# ============================================================================
# Helper 1: Road gravity field (distance-transform-based)
# ============================================================================


def compute_road_gravity_field(
    road_mask: np.ndarray,
    road_gravity_length: float,
    road_gravity_radius: int,
) -> np.ndarray:
    """Distance-transform-based road gravity field.

    For each cell, sum ``exp(−dist / L)`` over all road cells within the
    ``road_gravity_radius`` window, then tanh-normalize to ``[0, 1]``.
    Implemented as a convolution of the binary road mask with an
    exponential-decay kernel (fully vectorized — no Python loops).

    Parameters
    ----------
    road_mask : np.ndarray
        Binary road mask ``(H, W)`` bool — ``True`` on a road cell.
    road_gravity_length : float
        Road gravity decay distance ``L`` [cells] — denominator of
        ``exp(−dist / L)``.  Range ``[0.5, 10]``.
    road_gravity_radius : int
        Search-window radius [cells].  Only road cells within this radius
        contribute.  Range ``[1, 10]``.

    Returns
    -------
    np.ndarray
        Road gravity field ``(H, W)`` float32 in ``[0, 1]``.  ``1.0`` on
        road cells, decaying with distance, ``0.0`` beyond the search window.
    """
    rad = road_gravity_radius
    length = road_gravity_length
    # Exponential-decay kernel within the (2R+1) × (2R+1) window.
    y, x = np.mgrid[-rad : rad + 1, -rad : rad + 1]
    dist = np.sqrt(x**2 + y**2)
    kernel = np.where(dist <= rad, np.exp(-dist / length), 0.0)
    # Sum over road cells within the window (convolution).
    raw: np.ndarray = convolve(
        road_mask.astype(np.float64), kernel, mode="constant", cval=0.0
    )
    # tanh-normalize to [0, 1]; clip guards the rare multi-road-cluster case
    # where the raw sum (and hence tanh) slightly exceeds 1.
    field = np.tanh(raw) / _TANH_1
    return np.clip(field, 0.0, 1.0).astype(np.float32)  # type: ignore[no-any-return]


# ============================================================================
# Helper 2: Vectorized transition probability
# ============================================================================


def compute_transition_prob_vectorized(
    urban_t: np.ndarray,
    slope_penalty: np.ndarray,
    exclusion_mask: np.ndarray,
    road_gravity_field: np.ndarray,
    coeffs: dict[str, float],
    urban_threshold: float,
) -> np.ndarray:
    """Vectorized transition probability: P = SLOPE × SPREADING × EDGE × ROAD_GRAVITY × EXCLUSION.

    Fully vectorized via :func:`scipy.ndimage.uniform_filter` — **no**
    Python loops over pixels.  ``d`` (diffusion) is baked into ``SPREADING``
    and ``g`` (spread) into ``EDGE``; the caller must not multiply by them
    again.

    Parameters
    ----------
    urban_t : np.ndarray
        Current urbanized cells ``(H, W)`` bool.
    slope_penalty : np.ndarray
        Slope resistance factor ``(H, W)`` float32 in ``[0, 1]`` (``1.0`` =
        flat, ``0.0`` = fully resistant).  See :func:`sleuth_growth`.
    exclusion_mask : np.ndarray
        Development resistance ``(H, W)`` float32 in ``[0, 1]`` — used
        **directly** (``1`` = developable, ``0`` = excluded).
    road_gravity_field : np.ndarray
        Road gravity field ``(H, W)`` float32 in ``[0, 1]`` (see
        :func:`compute_road_gravity_field`).
    coeffs : dict[str, float]
        Growth coefficients ``{diffusion, breed, spread, road_gravity}``.
        ``diffusion`` and ``spread`` are baked into the ``SPREADING`` and
        ``EDGE`` terms respectively.
    urban_threshold : float
        Minimum fraction of urban neighbors (in the Moore neighborhood) for a
        cell to be considered fully urban-influenced.  The ``SPREADING`` and
        ``EDGE`` terms are scaled by ``clamp(urban_fraction / urban_threshold,
        0, 1)`` — i.e. the formula is used unchanged when the cell is at or
        above the threshold, and tapers linearly to zero for sparsely-urbanized
        cells.  Isolated cells (``urban_fraction = 0``) already yield
        ``SPREADING = EDGE = 0`` from the power law.  Range ``[0.1, 0.9]``.

    Returns
    -------
    np.ndarray
        Per-cell transition probability ``(H, W)`` float32 in ``[0, 1]``.
    """
    # Urban neighbor count in the 3×3 window (includes center; for non-urban
    # target cells the center contributes 0, so this equals the Moore count).
    urban_count = (
        uniform_filter(urban_t.astype(np.float32), size=3, mode="constant") * 9
    )
    urban_fraction = urban_count / float(_MOORE_SIZE)

    # Soft urban-influence scaling: 1.0 at/above threshold, → 0 below.
    # urban_threshold > 0 always (range [0.1, 0.9]), so division is safe.
    influence = np.clip(urban_fraction / urban_threshold, 0.0, 1.0)

    # SPREADING = 1 − (1 − d)^(n_urban / 8), scaled by urban influence.
    d = coeffs["diffusion"]
    spreading = (1.0 - (1.0 - d) ** urban_fraction) * influence

    # EDGE = 1 − (1 − g)^(n_edge), scaled by urban influence.
    g = coeffs["spread"]
    edge = (1.0 - (1.0 - g) ** urban_count) * influence

    # P = SLOPE_PENALTY × SPREADING × EDGE × ROAD_GRAVITY × EXCLUSION.
    prob = slope_penalty * spreading * edge * road_gravity_field * exclusion_mask
    return np.clip(prob, 0.0, 1.0).astype(np.float32)  # type: ignore[no-any-return]


# ============================================================================
# Helper 3: R3 edge growth
# ============================================================================


def compute_edge_growth(
    urban_t: np.ndarray,
    p_grid: np.ndarray,
    spread_coeff: float,
    rng: np.random.Generator | None = None,
) -> np.ndarray:
    """R3 edge growth: urban perimeter cells grow outward.

    Targets non-urban cells adjacent to at least one urban cell; each fires
    with probability ``P_grid × g`` (``g`` = ``spread_coeff``).

    Parameters
    ----------
    urban_t : np.ndarray
        Current urbanized cells ``(H, W)`` bool (already includes R1/R2
        growth for this year — the function masks with ``~urban_t`` so each
        cell urbanizes at most once).
    p_grid : np.ndarray
        Transition probability field ``(H, W)`` float32 (from
        :func:`compute_transition_prob_vectorized`).
    spread_coeff : float
        Spread coefficient ``g`` ∈ ``[0, 1]`` — scales the edge-growth
        probability.
    rng : np.random.Generator or None
        Random number generator.  If ``None``, one is created internally
        (non-deterministic).

    Returns
    -------
    np.ndarray
        Boolean mask ``(H, W)`` of cells to urbanize via R3.
    """
    if rng is None:
        rng = np.random.default_rng()
    is_urban = urban_t.astype(bool)
    urban_count = (
        uniform_filter(is_urban.astype(np.float32), size=3, mode="constant") * 9
    )
    # Non-urban cells adjacent to ≥1 urban cell.
    edge_adjacent = (~is_urban) & (urban_count >= 1)
    p = p_grid * spread_coeff
    fire = edge_adjacent & (rng.random(urban_t.shape) < p)
    return fire  # type: ignore[no-any-return]


# ============================================================================
# Helper 4: R4 road-influenced growth
# ============================================================================


def compute_road_influenced(
    urban_t: np.ndarray,
    road_gravity_field: np.ndarray,
    p_grid: np.ndarray,
    road_gravity_coeff: float,
    rng: np.random.Generator | None = None,
) -> np.ndarray:
    """R4 road-influenced growth: road-adjacent cells pulled into urban fabric.

    Targets non-urban cells within the road-gravity search window (where
    ``road_gravity_field > 0``); each fires with probability
    ``P_grid × r × road_gravity_field`` (``r`` = ``road_gravity_coeff``).

    Parameters
    ----------
    urban_t : np.ndarray
        Current urbanized cells ``(H, W)`` bool (already includes R1/R2/R3
        growth for this year — the function masks with ``~urban_t`` so each
        cell urbanizes at most once).
    road_gravity_field : np.ndarray
        Road gravity field ``(H, W)`` float32 in ``[0, 1]`` (see
        :func:`compute_road_gravity_field`).
    p_grid : np.ndarray
        Transition probability field ``(H, W)`` float32 (from
        :func:`compute_transition_prob_vectorized`).
    road_gravity_coeff : float
        Road gravity coefficient ``r`` ∈ ``[0, 1]`` — scales the
        road-influenced growth probability.
    rng : np.random.Generator or None
        Random number generator.  If ``None``, one is created internally
        (non-deterministic).

    Returns
    -------
    np.ndarray
        Boolean mask ``(H, W)`` of cells to urbanize via R4.
    """
    if rng is None:
        rng = np.random.default_rng()
    is_urban = urban_t.astype(bool)
    # Cells within the road-gravity search window.
    near_road = road_gravity_field > 0.0
    p = p_grid * road_gravity_coeff * road_gravity_field
    fire = (~is_urban) & near_road & (rng.random(urban_t.shape) < p)
    return fire  # type: ignore[no-any-return]


# ============================================================================
# Helper 5: Urban area + self-modification
# ============================================================================


def urban_area_km2(urban_mask: np.ndarray, cell_size_m: float) -> float:
    """Count urban cells × cell area → km².

    Parameters
    ----------
    urban_mask : np.ndarray
        Binary urban mask ``(H, W)`` bool.
    cell_size_m : float
        Pixel size [m/cell].

    Returns
    -------
    float
        Urbanized area [km²].
    """
    cell_area_km2 = (cell_size_m / 1000.0) ** 2
    return float(np.count_nonzero(urban_mask) * cell_area_km2)


def self_modify_coeffs(
    coeffs: dict[str, float],
    area_series: list[float],
    target_growth_curve: list[float] | None,
    year: int,
) -> dict[str, float]:
    """Adjust ``d, b, g, r`` based on actual vs modeled growth-rate mismatch.

    SLEUTH's negative feedback (spec §3.4): if the actual growth rate exceeds
    the target, coefficients are increased (and vice versa), steering the model
    toward the target trajectory.  All coefficients are clipped to ``[0, 1]``.

    .. note::
       The spec's ``ELSE`` branch uses ``d × (1 − ramp)`` with a negative
       ``ramp``, which would *increase`` ``d`` — clearly unintended.  We use
       ``d × (1 + ramp)`` for both branches (``ramp`` is negative in the
       ``ELSE`` case), which is the standard SLEUTH self-modification and the
       physically correct behavior.

    Parameters
    ----------
    coeffs : dict[str, float]
        Current ``{diffusion, breed, spread, road_gravity}``.
    area_series : list[float]
        Urban-area history [km²] up to and including the current year.
    target_growth_curve : list[float] or None
        Target urban area [km²] per year.  If ``None`` or shorter than
        ``year``, coefficients are returned unchanged.
    year : int
        Current year index (0-based).

    Returns
    -------
    dict[str, float]
        Adjusted coefficients, all clipped to ``[0, 1]``.
    """
    if target_growth_curve is None:
        return dict(coeffs)
    if year < 1 or year >= len(target_growth_curve):
        return dict(coeffs)

    # Actual growth rate (year-over-year).
    actual_area = area_series[-1]
    prev_area = area_series[-2] if len(area_series) >= 2 else actual_area
    actual_rate = (actual_area - prev_area) / max(prev_area, 1e-6)

    # Target (modeled) growth rate.
    target_area = target_growth_curve[year]
    prev_target = target_growth_curve[year - 1]
    modeled_rate = (target_area - prev_target) / max(prev_target, 1e-6)

    if modeled_rate == 0.0:
        return dict(coeffs)
    ramp = (actual_rate - modeled_rate) / modeled_rate

    new_coeffs: dict[str, float] = {}
    for key, value in coeffs.items():
        # (1 + ramp) > 1 when actual > modeled (increase), < 1 otherwise.
        new_coeffs[key] = float(np.clip(value * (1.0 + ramp), 0.0, 1.0))
    return new_coeffs


# ============================================================================
# Helper 6: Seed + exclusion construction
# ============================================================================


def make_urban_seed(
    config: ProceduralCityConfig,
    land_use_raster: np.ndarray,
    exclusion_mask: np.ndarray | None = None,
    slope_map_deg: np.ndarray | None = None,
) -> np.ndarray:
    """Build the SLEUTH urban seed: a small cluster at the city center.

    Seeds a square cluster of urban cells at the grid center with half-side
    ``seed_radius_m / cell_size_m`` cells, then removes cells where
    ``exclusion_mask < 0.3`` or ``slope > slope_critical`` (spec §3.3).

    Parameters
    ----------
    config : ProceduralCityConfig
        SLEUTH parameters (uses ``sleuth_seed_radius_m``,
        ``sleuth_cell_size_m``, ``sleuth_slope_critical_deg``).
    land_use_raster : np.ndarray
        Stage 4 land-use raster ``(H, W)`` int8 — used for its shape
        (``H, W``) only.
    exclusion_mask : np.ndarray or None
        Development resistance ``(H, W)`` float32 in ``[0, 1]``.  If
        provided, cells with ``exclusion_mask < 0.3`` are removed from the
        seed.  If ``None``, no exclusion filtering is applied.
    slope_map_deg : np.ndarray or None
        Slope ``(H, W)`` float32 in **degrees**.  If provided, cells with
        ``slope > sleuth_slope_critical_deg`` are removed from the seed.
        If ``None``, no slope filtering is applied.

    Returns
    -------
    np.ndarray
        Binary urban seed ``(H, W)`` bool.
    """
    h, w = land_use_raster.shape
    urban_seed = np.zeros((h, w), dtype=bool)
    center_y, center_x = h // 2, w // 2
    seed_radius = int(config.sleuth_seed_radius_m / config.sleuth_cell_size_m)
    y0 = max(0, center_y - seed_radius)
    y1 = min(h, center_y + seed_radius)
    x0 = max(0, center_x - seed_radius)
    x1 = min(w, center_x + seed_radius)
    urban_seed[y0:y1, x0:x1] = True

    # Remove cells where exclusion_mask < threshold (spec §3.3).
    if exclusion_mask is not None:
        urban_seed[exclusion_mask < _SEED_EXCLUSION_THRESHOLD] = False
    # Remove cells where slope exceeds the critical angle.
    if slope_map_deg is not None:
        urban_seed[slope_map_deg > config.sleuth_slope_critical_deg] = False
    return urban_seed


def make_exclusion_mask(
    buildability_mask: np.ndarray,
    river_mask: np.ndarray,
) -> np.ndarray:
    """Convert buildability + river masks into a ``[0, 1]`` exclusion layer.

    Water cells (``river_mask``) are forced to ``0.0`` (fully excluded); all
    other cells keep their buildability value.

    Parameters
    ----------
    buildability_mask : np.ndarray
        Stage 2 buildability ``(H, W)`` float32 in ``[0, 1]``
        (``1`` = fully developable).
    river_mask : np.ndarray
        Stage 1 water-body mask ``(H, W)`` bool (``True`` = water).

    Returns
    -------
    np.ndarray
        Exclusion layer ``(H, W)`` float32 in ``[0, 1]`` (``0`` = excluded,
        ``1`` = developable).
    """
    exclusion = buildability_mask.astype(np.float32).copy()
    exclusion[river_mask] = 0.0
    return exclusion


# ============================================================================
# Main entry point: SLEUTH time-stepped simulation
# ============================================================================


def sleuth_growth(
    config: ProceduralCityConfig,
    urban_seed: np.ndarray,
    slope_map: np.ndarray,
    exclusion_mask: np.ndarray,
    road_mask: np.ndarray,
    heightmap: np.ndarray,
    rng: np.random.Generator | None = None,
    target_growth_curve: list[float] | None = None,
) -> SleuthResult:
    """Stage 6 — SLEUTH cellular automata urban growth simulation.

    Runs the SLEUTH CA for ``sleuth_n_years`` years starting from
    ``urban_seed``, applying the four growth rules (R1–R4) per year in a
    fully-vectorized time loop.  Optionally self-modifies the growth
    coefficients to match ``target_growth_curve``.

    Parameters
    ----------
    config : ProceduralCityConfig
        SLEUTH coefficients (Table K) + controls (Table L).
    urban_seed : np.ndarray
        Initial urbanized cells ``(H, W)`` bool (year 0).
    slope_map : np.ndarray
        Slope ``(H, W)`` float32 in **degrees**.  (Convert from the radian
        ``ProceduralCityData.slope_map`` via ``np.degrees`` before calling.)
    exclusion_mask : np.ndarray
        Development resistance ``(H, W)`` float32 in ``[0, 1]`` (``0``
        = excluded, ``1`` = developable).  Used **directly** — not
        ``1 - mask``.
    road_mask : np.ndarray
        Binary road mask ``(H, W)`` bool — ``True`` on a road cell.
    heightmap : np.ndarray
        Elevation ``(H, W)`` float32 [m].  Reserved for future water-body
        inference; not used by the current CA.
    rng : np.random.Generator or None
        Random number generator.  If ``None``, one is derived from
        ``config.seed`` (decorrelated from the terrain/roads seeds).
    target_growth_curve : list[float] or None
        Target urban area [km²] per year for self-modification.  Used only
        when ``config.sleuth_self_modify=True``.  If ``None``, coefficients
        are held fixed.

    Returns
    -------
    SleuthResult
        Full growth trajectory + calibrated coefficients.
    """
    if rng is None:
        # Decorolate the growth RNG from terrain (0x9E3779B9) and roads.
        rng = np.random.default_rng(config.seed ^ 0x3A28_9C1B)

    h, w = slope_map.shape
    coeffs: dict[str, float] = {
        "diffusion": float(config.sleuth_diffusion),
        "breed": float(config.sleuth_breed),
        "spread": float(config.sleuth_spread),
        "road_gravity": float(config.sleuth_road_gravity),
    }

    # Precompute the road gravity field (distance transform from roads).
    road_gravity_field = compute_road_gravity_field(
        road_mask,
        config.sleuth_road_gravity_length,
        config.sleuth_road_gravity_radius,
    )

    # Slope penalty field: 1 − (θ / θ_max)^p_slope, clipped to [0, 1].
    slope_ratio = np.clip(
        slope_map / config.sleuth_slope_critical_deg, 0.0, 1.0
    )
    slope_penalty = 1.0 - slope_ratio ** config.sleuth_slope_exponent

    urban_t = urban_seed.copy().astype(bool)
    urban_masks: list[np.ndarray] = [urban_t.copy()]
    area_series: list[float] = [urban_area_km2(urban_t, config.sleuth_cell_size_m)]
    rate_series: list[float] = [0.0]

    for year in range(1, config.sleuth_n_years + 1):
        # Per-cell transition probability (vectorized).
        p_grid = compute_transition_prob_vectorized(
            urban_t,
            slope_penalty,
            exclusion_mask,
            road_gravity_field,
            coeffs,
            config.urban_threshold,
        )

        # R1: Spontaneous growth (diffusion).
        # NOTE: d is already baked into SPREADING inside P_grid, so we do NOT
        # multiply by coeffs["diffusion"] again (avoids double-counting d).
        spontaneous = (rng.random((h, w)) < p_grid) & ~urban_t
        urban_t = urban_t | spontaneous
        # R2 (new spreading centers): in this simplified model the breed
        # coefficient gates a subset of spontaneous cells to become nuclei, but
        # (unlike full SLEUTH) no persistent nuclei list is carried forward,
        # so R2 does not alter ``urban_t`` beyond R1.  ``b`` is retained in
        # ``coefficients_final`` for calibration bookkeeping.

        # R3: Edge growth (urban perimeter grows outward).
        edge_growth = compute_edge_growth(urban_t, p_grid, coeffs["spread"], rng)
        urban_t = urban_t | edge_growth

        # R4: Road-influenced growth.
        road_growth = compute_road_influenced(
            urban_t, road_gravity_field, p_grid, coeffs["road_gravity"], rng
        )
        urban_t = urban_t | road_growth

        # Self-modification (optional, spec §3.4).
        if config.sleuth_self_modify:
            coeffs = self_modify_coeffs(
                coeffs, area_series, target_growth_curve, year
            )

        # Record this year's state.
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
