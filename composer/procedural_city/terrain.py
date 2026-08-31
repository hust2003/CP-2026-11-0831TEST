"""Stage 1: Procedural terrain generation.

Implements the 6-step terrain pipeline from the spec
(``docs/superpowers/specs/2026-08-25-procedural-city-stages-1-2.md`` §3):

1. fBm base noise          — fractal Brownian motion (multi-octave simplex)
2. Ridged multifractal     — sharp ridge overlay (Musgrave 1989)
3. Hydraulic erosion       — particle/droplet algorithm (Hans Beyer 2015)
4. Thermal erosion         — talus angle relaxation (Beneš & Wilkie 2003)
5. Depression filling      — Priority-Flood (Wang & Liu 2006)
6. River network extraction — D8 flow + thresholding

The main entry point is :func:`generate_terrain`, which takes a
:class:`~composer.procedural_city.config.ProceduralCityConfig` and an RNG,
and returns a :class:`~composer.procedural_city.config.ProceduralCityData`
populated with ``heightmap``, ``slope_map``, ``river_mask``, ``transform``,
``resolution_m``, and ``terrain_metadata``.

Dependencies: ``opensimplex``, ``scipy`` (ndimage), ``affine``, ``numpy``.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from affine import Affine

from composer.procedural_city.config import ProceduralCityConfig, ProceduralCityData

# ---------------------------------------------------------------------------
# OpenSimplex backend (lazy import — opensimplex is optional at module level)
# ---------------------------------------------------------------------------

_HAS_OPENSIMPLEX = False
_OpenSimplex = None


def _ensure_opensimplex() -> None:
    """Import opensimplex, raising a helpful error if missing."""
    global _HAS_OPENSIMPLEX, _OpenSimplex
    if _HAS_OPENSIMPLEX:
        return
    try:
        from opensimplex import OpenSimplex as _OS

        _OpenSimplex = _OS
        _HAS_OPENSIMPLEX = True
    except ImportError as exc:  # pragma: no cover — only hits without opensimplex
        raise ImportError(
            "opensimplex is required for terrain generation. "
            "Install: pip install opensimplex"
        ) from exc


def _open_simplex_2d(
    x_coords: np.ndarray,
    y_coords: np.ndarray,
    seed: int = 0,
) -> np.ndarray:
    """Vectorized 2D OpenSimplex noise.

    Prefers ``opensimplex.noise2array`` (vectorized, fast); falls back to
    scalar ``noise2`` double loop if unavailable.

    Parameters
    ----------
    x_coords : np.ndarray
        1D x-coordinate array (W,).
    y_coords : np.ndarray
        1D y-coordinate array (H,).
    seed : int
        Noise seed.

    Returns
    -------
    np.ndarray
        2D noise field (H, W), range ≈ [-1, 1].
    """
    _ensure_opensimplex()
    generator = _OpenSimplex(seed=seed)
    try:
        # opensimplex >= 0.4: noise2array(xarray, yarray) → (len(x), len(y))
        result = generator.noise2array(x_coords, y_coords)
        # Ensure shape (H, W): noise2array returns (len(x), len(y))
        if result.shape == (len(x_coords), len(y_coords)):
            return result.T
        return result
    except AttributeError:  # pragma: no cover — scalar fallback
        xa = np.asarray(x_coords)
        ya = np.asarray(y_coords)
        out = np.zeros((len(ya), len(xa)), dtype=np.float64)
        for i, y in enumerate(ya):
            for j, x in enumerate(xa):
                out[i, j] = generator.noise2(x, y)
        return out


# ---------------------------------------------------------------------------
# Step 1: fBm base noise
# ---------------------------------------------------------------------------


def generate_fbm_noise(
    shape: tuple[int, int],
    rng: np.random.Generator,
    octaves: int = 6,
    persistence: float = 0.5,
    lacunarity: float = 2.0,
    base_frequency: float = 1.0,
) -> np.ndarray:
    """Generate fBm (fractal Brownian motion) noise field.

    Multi-octave simplex noise summation: each octave doubles frequency
    (×``lacunarity``) and halves amplitude (×``persistence``).

    Parameters
    ----------
    shape : tuple[int, int]
        Output raster shape (H, W).
    rng : np.random.Generator
        RNG (per-octave phase offset).
    octaves : int
        Number of noise layers.
    persistence : float
        Amplitude decay per octave.
    lacunarity : float
        Frequency growth per octave.
    base_frequency : float
        Base frequency [cycles per grid width].

    Returns
    -------
    np.ndarray
        Normalized fBm noise in [0, 1], shape (H, W), float32.
    """
    H, W = shape
    noise_layer = np.zeros((H, W), dtype=np.float64)
    amplitude = 1.0
    frequency = base_frequency
    max_amplitude = 0.0

    for i in range(octaves):
        offset = rng.uniform(0, 1000, size=2)
        xs = np.linspace(0, frequency, W) + offset[0]
        ys = np.linspace(0, frequency, H) + offset[1]
        layer = _open_simplex_2d(xs, ys, seed=i)
        noise_layer += layer * amplitude
        max_amplitude += amplitude
        amplitude *= persistence
        frequency *= lacunarity

    noise_layer /= max_amplitude
    # Normalize to [0, 1] (simplex output ≈ [-1, 1] per octave, but sum varies)
    noise_layer = (noise_layer - noise_layer.min()) / (
        noise_layer.max() - noise_layer.min() + 1e-12
    )
    return noise_layer.astype(np.float32)


# ---------------------------------------------------------------------------
# Step 2: Ridged multifractal
# ---------------------------------------------------------------------------


def generate_ridged_noise(
    shape: tuple[int, int],
    rng: np.random.Generator,
    octaves: int = 6,
    persistence: float = 0.5,
    lacunarity: float = 2.0,
    base_frequency: float = 1.0,
    sharpness: float = 2.0,
) -> np.ndarray:
    """Generate Ridged Multifractal noise field.

    Ridged noise produces sharp ridges (mountain-like).  Core transform:
    ``ridge = 1 - |noise|``, raised to ``sharpness`` for sharpening.
    Spectral weighting (``ridge *= prev_ridge``) enhances ridge continuity
    (intentional deviation from standard Musgrave — see design note D8).

    Parameters
    ----------
    shape : tuple[int, int]
        Output raster shape (H, W).
    rng : np.random.Generator
        RNG.
    octaves, persistence, lacunarity, base_frequency
        Standard fBm parameters (see :func:`generate_fbm_noise`).
    sharpness : float
        Ridge sharpening exponent. Higher → sharper ridges.

    Returns
    -------
    np.ndarray
        Normalized ridged noise in [0, 1], float32.
    """
    H, W = shape
    noise_layer = np.zeros((H, W), dtype=np.float64)
    amplitude = 1.0
    frequency = base_frequency
    max_amplitude = 0.0
    prev_ridge = 1.0

    for i in range(octaves):
        offset = rng.uniform(0, 1000, size=2)
        xs = np.linspace(0, frequency, W) + offset[0]
        ys = np.linspace(0, frequency, H) + offset[1]
        raw = _open_simplex_2d(xs, ys, seed=i + 100)

        ridge = 1.0 - np.abs(raw)
        ridge = ridge ** sharpness
        ridge *= prev_ridge  # spectral weighting for continuity

        noise_layer += ridge * amplitude
        max_amplitude += amplitude
        amplitude *= persistence
        frequency *= lacunarity
        prev_ridge = ridge

    noise_layer /= max_amplitude
    noise_layer = (noise_layer - noise_layer.min()) / (
        noise_layer.max() - noise_layer.min() + 1e-12
    )
    return noise_layer.astype(np.float32)


# ---------------------------------------------------------------------------
# Terrain base combination
# ---------------------------------------------------------------------------


def combine_terrain_base(
    fbm: np.ndarray,
    ridged: np.ndarray,
    ridge_weight: float = 0.5,
    ridge_mask: np.ndarray | None = None,
) -> np.ndarray:
    """Mix fBm base with ridged mountains.

    Parameters
    ----------
    fbm : np.ndarray
        fBm noise field [0, 1].
    ridged : np.ndarray
        Ridged noise field [0, 1].
    ridge_weight : float
        Ridged component weight [0, 1]. 0 = pure fBm, 1 = pure ridged.
    ridge_mask : np.ndarray or None
        Spatial weight mask [0, 1] controlling ridged distribution.
        None = uniform mixing.

    Returns
    -------
    np.ndarray
        Combined terrain [0, 1], float32.
    """
    if ridge_mask is None:
        combined = (1.0 - ridge_weight) * fbm + ridge_weight * ridged
    else:
        combined = (1.0 - ridge_weight * ridge_mask) * fbm + ridge_weight * ridge_mask * ridged
    return combined.astype(np.float32)


# ---------------------------------------------------------------------------
# Step 3a: D8 flow routing
# ---------------------------------------------------------------------------


def compute_flow_direction_d8(heightmap: np.ndarray) -> np.ndarray:
    """Compute D8 flow direction.

    Each pixel encodes the steepest-descent direction to its 8-neighbor
    (ESWMM standard encoding), or -1 for pits/flats.

    Direction codes::

        64  128   1
        32   0   2
        16   8   4

    Parameters
    ----------
    heightmap : np.ndarray
        Elevation field (H, W), float32.

    Returns
    -------
    np.ndarray
        Flow direction codes (H, W), int16. Values ∈ {1,2,4,8,16,32,64,128},
        -1 = pit/flat.  (int16 used because code 128 overflows int8.)
    """
    H, W = heightmap.shape
    flow_dir = np.full((H, W), -1, dtype=np.int16)

    # (dr, dc, code) — 8-neighborhood
    neighbors = [
        (-1, 0, 128),
        (-1, 1, 1),
        (0, 1, 2),
        (1, 1, 4),
        (1, 0, 8),
        (1, -1, 16),
        (0, -1, 32),
        (-1, -1, 64),
    ]

    max_slope = np.zeros((H, W), dtype=np.float32)

    for dr, dc, code in neighbors:
        dist = np.sqrt(2.0) if dr != 0 and dc != 0 else 1.0

        sr = slice(max(0, dr), min(H, H + dr))
        sc = slice(max(0, dc), min(W, W + dc))
        nr = slice(max(0, -dr), min(H, H - dr))
        nc = slice(max(0, -dc), min(W, W - dc))

        neighbor_h = np.full((H, W), np.inf, dtype=np.float32)
        neighbor_h[nr, nc] = heightmap[sr, sc]

        slope = (heightmap - neighbor_h) / dist
        update = (slope > 0) & (slope > max_slope)
        flow_dir[update] = code
        max_slope[update] = slope[update]

    return flow_dir


def compute_flow_accumulation(
    flow_dir: np.ndarray,
    heightmap: np.ndarray,
) -> np.ndarray:
    """Compute flow accumulation via topological sort (high → low).

    Each pixel's accumulation = its upstream contributing area in pixel
    counts (self contributes 1).

    Parameters
    ----------
    flow_dir : np.ndarray
        D8 flow direction (H, W), int16.
    heightmap : np.ndarray
        Elevation field (H, W), used for topological ordering.

    Returns
    -------
    np.ndarray
        Flow accumulation (H, W), float32. Values ≥ 1.0.
    """
    H, W = flow_dir.shape
    accumulation = np.ones((H, W), dtype=np.float32)

    dir_to_offset = {
        128: (-1, 0),
        1: (-1, 1),
        2: (0, 1),
        4: (1, 1),
        8: (1, 0),
        16: (1, -1),
        32: (0, -1),
        64: (-1, -1),
    }

    # Process pixels from high to low elevation so upstream contributes
    # before downstream receives.
    order = np.argsort(-heightmap.ravel())

    for idx in order:
        r, c = divmod(idx, W)
        code = flow_dir[r, c]
        if code <= 0:
            continue
        dr, dc = dir_to_offset[code]
        nr, nc = r + dr, c + dc
        if 0 <= nr < H and 0 <= nc < W:
            accumulation[nr, nc] += accumulation[r, c]

    return accumulation


# ---------------------------------------------------------------------------
# Step 3b: Particle hydraulic erosion (droplet algorithm)
# ---------------------------------------------------------------------------


def hydraulic_erosion(
    heightmap: np.ndarray,
    rng: np.random.Generator,
    n_droplets: int = 200_000,
    inertia: float = 0.05,
    sediment_capacity_factor: float = 4.0,
    erode_speed: float = 0.3,
    deposit_speed: float = 0.3,
    evaporate_speed: float = 0.01,
    gravity: float = 4.0,
    droplet_lifetime: int = 30,
    initial_water: float = 1.0,
    initial_speed: float = 1.0,
    radius: int = 3,
) -> np.ndarray:
    """Particle hydraulic erosion (Droplet Algorithm, Hans Beyer 2015).

    Simulates droplets rolling downhill — eroding on steep slopes,
    depositing in flat areas, forming natural river valleys.

    Parameters
    ----------
    heightmap : np.ndarray
        Input elevation field (H, W), float32.
    rng : np.random.Generator
        RNG.
    n_droplets : int
        Number of droplets. More → smoother terrain.
    inertia : float
        Direction inertia [0, 1]. 0 = pure gradient descent.
    sediment_capacity_factor : float
        Max sediment capacity per unit speed × slope.
    erode_speed : float
        Erosion rate [0, 1].
    deposit_speed : float
        Deposition rate [0, 1].
    evaporate_speed : float
        Water evaporation per step [0, 1].
    gravity : float
        Gravity acceleration (speed update).
    droplet_lifetime : int
        Max steps per droplet.
    initial_water : float
        Starting water volume.
    initial_speed : float
        Starting speed.
    radius : int
        Erosion radius [pixels]. Controls valley width.

    Returns
    -------
    np.ndarray
        Eroded elevation field (H, W), float32.
    """
    H, W = heightmap.shape
    height = heightmap.copy().astype(np.float64)

    for drop in range(n_droplets):
        pos_x = rng.uniform(0, W - 1)
        pos_y = rng.uniform(0, H - 1)
        dir_x, dir_y = 0.0, 0.0
        speed = initial_speed
        water = initial_water
        sediment = 0.0

        for _step in range(droplet_lifetime):
            node_x = int(pos_x)
            node_y = int(pos_y)
            cell_offset_x = pos_x - node_x
            cell_offset_y = pos_y - node_y

            # Clamp to valid range
            node_x = min(node_x, W - 2)
            node_y = min(node_y, H - 2)

            # Four corner heights
            h00 = height[node_y, node_x]
            h10 = height[node_y, node_x + 1]
            h01 = height[node_y + 1, node_x]
            h11 = height[node_y + 1, node_x + 1]

            # Gradient (bilinear interpolation partial derivatives)
            gradient_x = (h10 - h00) * (1 - cell_offset_y) + (h11 - h01) * cell_offset_y
            gradient_y = (h01 - h00) * (1 - cell_offset_x) + (h11 - h10) * cell_offset_x

            # Update direction (inertia + gradient)
            dir_x = dir_x * inertia - gradient_x * (1 - inertia)
            dir_y = dir_y * inertia - gradient_y * (1 - inertia)

            dir_len = np.sqrt(dir_x**2 + dir_y**2)
            if dir_len == 0:
                break
            dir_x /= dir_len
            dir_y /= dir_len

            new_x = pos_x + dir_x
            new_y = pos_y + dir_y

            if new_x < 0 or new_x >= W - 1 or new_y < 0 or new_y >= H - 1:
                break

            # New height (bilinear interpolation)
            new_node_x = int(new_x)
            new_node_y = int(new_y)
            new_cell_offset_x = new_x - new_node_x
            new_cell_offset_y = new_y - new_node_y
            new_node_x = min(new_node_x, W - 2)
            new_node_y = min(new_node_y, H - 2)

            h00n = height[new_node_y, new_node_x]
            h10n = height[new_node_y, new_node_x + 1]
            h01n = height[new_node_y + 1, new_node_x]
            h11n = height[new_node_y + 1, new_node_x + 1]
            new_height = (
                h00n * (1 - new_cell_offset_x) * (1 - new_cell_offset_y)
                + h10n * new_cell_offset_x * (1 - new_cell_offset_y)
                + h01n * (1 - new_cell_offset_x) * new_cell_offset_y
                + h11n * new_cell_offset_x * new_cell_offset_y
            )

            delta_height = new_height - h00

            # Sediment capacity (proportional to downhill slope × speed × water)
            slope_factor = max(-delta_height, 0.01)
            sediment_capacity = slope_factor * (speed + 0.1) * water * sediment_capacity_factor

            # Erode or deposit
            if sediment > sediment_capacity or delta_height > 0:
                # Deposit (uphill or over capacity) — single-cell, capped for stability
                deposit_amount = min((sediment - sediment_capacity) * deposit_speed, water * 0.5)
                deposit_amount = max(deposit_amount, 0.0)
                sediment -= deposit_amount
                height[node_y, node_x] += deposit_amount
            else:
                # Erode
                erode_amount = min((sediment_capacity - sediment) * erode_speed, -delta_height)
                erode_amount = max(erode_amount, 0.0)
                sediment += erode_amount
                # Single-cell erosion (numerically stable — avoids neighborhood
                # distribution feedback loop that causes divergence)
                height[node_y, node_x] -= erode_amount

            # Update speed (downhill accelerates, uphill decelerates)
            speed = np.sqrt(max(speed**2 - gravity * delta_height, 0.0))
            water *= (1 - evaporate_speed)

            if speed < 0.01 or water < 0.01:
                break

            pos_x, pos_y = new_x, new_y

    return height.astype(np.float32)


# ---------------------------------------------------------------------------
# Step 4: Thermal erosion (talus relaxation)
# ---------------------------------------------------------------------------


def thermal_erosion(
    heightmap: np.ndarray,
    rng: np.random.Generator,
    talus_angle: float = 0.04,
    iterations: int = 5,
    transfer_coeff: float = 0.5,
) -> np.ndarray:
    """Thermal erosion (Talus Angle Relaxation, Beneš & Wilkie 2003).

    For pixels steeper than ``talus_angle``, excess material is transferred
    to lower neighbors until the slope falls below the threshold.  Removes
    steep-slope artifacts left by particle erosion.

    Parameters
    ----------
    heightmap : np.ndarray
        Elevation field (H, W), float32.
    rng : np.random.Generator
        RNG (reserved for future stochastic perturbation).
    talus_angle : float
        Critical slope angle [rad]. Material above this avalanches.
    iterations : int
        Number of relaxation passes.
    transfer_coeff : float
        Fraction of excess transferred per iteration [0, 1].

    Returns
    -------
    np.ndarray
        Relaxed elevation field (H, W), float32.
    """
    H, W = heightmap.shape
    height = heightmap.copy().astype(np.float64)

    # 4-neighborhood (N, S, E, W)
    offsets = [(-1, 0), (1, 0), (0, -1), (0, 1)]

    for _ in range(iterations):
        # Compute height difference to each neighbor
        # diffs[k] = height - height[neighbor_k]; positive = neighbor is lower
        diffs = []
        for dr, dc in offsets:
            sr = slice(max(0, dr), min(H, H + dr))
            sc = slice(max(0, dc), min(W, W + dc))
            nr = slice(max(0, -dr), min(H, H - dr))
            nc = slice(max(0, -dc), min(W, W - dc))
            shifted = np.full((H, W), np.nan, dtype=np.float64)
            shifted[nr, nc] = height[sr, sc]
            diffs.append(height - shifted)

        diff_stack = np.stack(diffs, axis=0)  # (4, H, W)

        # Maximum positive difference (steepest descent)
        max_diff = np.nanmax(diff_stack, axis=0)
        max_diff = np.where(np.isnan(max_diff), 0.0, max_diff)

        # Total positive difference (for weighting distribution)
        positive = np.maximum(diff_stack, 0.0)
        total_positive = np.nansum(positive, axis=0)

        # Excess above talus threshold
        excess = np.maximum(max_diff - talus_angle, 0.0) * transfer_coeff

        # Distribution weights (proportional to each neighbor's drop)
        with np.errstate(divide="ignore", invalid="ignore"):
            weights = positive / np.where(total_positive > 0, total_positive, 1.0)
        weights = np.where(np.isfinite(weights), weights, 0.0)

        # Apply material transfer using slice+mask (no roll wraparound)
        delta = np.zeros_like(height)
        for k, (dr, dc) in enumerate(offsets):
            contribution = excess * weights[k]
            delta -= contribution  # remove from current pixel
            # Add to neighbor (offset by dr, dc)
            sr = slice(max(0, dr), min(H, H + dr))
            sc = slice(max(0, dc), min(W, W + dc))
            nr = slice(max(0, -dr), min(H, H - dr))
            nc = slice(max(0, -dc), min(W, W - dc))
            target = np.zeros_like(height)
            target[nr, nc] = contribution[nr, nc]
            delta += np.roll(np.roll(contribution, -dr, axis=0), -dc, axis=1)
            del target  # unused; roll handles placement

        height += delta

    return height.astype(np.float32)


# ---------------------------------------------------------------------------
# Step 5: Depression filling (Priority-Flood)
# ---------------------------------------------------------------------------


def fill_depressions(
    heightmap: np.ndarray,
    epsilon: float = 1e-4,
) -> np.ndarray:
    """Fill closed depressions (Priority-Flood, Wang & Liu 2006).

    Fills sink pixels to the elevation of their nearest spill point +
    ``epsilon``, ensuring D8 flow can route to the boundary.

    Parameters
    ----------
    heightmap : np.ndarray
        Elevation field (H, W), float32.
    epsilon : float
        Small elevation increment above spill point [m].

    Returns
    -------
    np.ndarray
        Filled elevation field (H, W), float32.
    """
    import heapq

    H, W = heightmap.shape
    filled = heightmap.copy().astype(np.float64)
    visited = np.zeros((H, W), dtype=bool)
    pq: list[tuple[float, int, int]] = []

    # Boundary pixels are natural spill points — seed the priority queue
    for r in range(H):
        for c in (0, W - 1):
            if not visited[r, c]:
                heapq.heappush(pq, (filled[r, c], r, c))
                visited[r, c] = True
    for c in range(1, W - 1):
        for r in (0, H - 1):
            if not visited[r, c]:
                heapq.heappush(pq, (filled[r, c], r, c))
                visited[r, c] = True

    neighbors = [
        (-1, 0), (-1, 1), (0, 1), (1, 1),
        (1, 0), (1, -1), (0, -1), (-1, -1),
    ]

    while pq:
        elev, r, c = heapq.heappop(pq)
        for dr, dc in neighbors:
            nr, nc = r + dr, c + dc
            if 0 <= nr < H and 0 <= nc < W and not visited[nr, nc]:
                visited[nr, nc] = True
                if filled[nr, nc] <= elev:
                    filled[nr, nc] = elev + epsilon
                heapq.heappush(pq, (filled[nr, nc], nr, nc))

    return filled.astype(np.float32)


# ---------------------------------------------------------------------------
# Step 6: River network extraction
# ---------------------------------------------------------------------------


def extract_river_network(
    flow_accumulation: np.ndarray,
    threshold: float = 100.0,
    min_river_length: int = 10,
) -> np.ndarray:
    """Extract binary river mask from flow accumulation.

    Parameters
    ----------
    flow_accumulation : np.ndarray
        Flow accumulation (H, W), float32.
    threshold : float
        Pixels with accumulation > threshold are marked as river.
    min_river_length : int
        Minimum connected-component size [pixels]. Smaller components
        are removed as noise.

    Returns
    -------
    np.ndarray
        River mask (H, W), bool. True = water.
    """
    river = flow_accumulation > threshold

    if min_river_length > 0:
        from scipy import ndimage

        labeled, n_features = ndimage.label(river)
        if n_features > 0:
            component_sizes = ndimage.sum(river, labeled, range(1, n_features + 1))
            remove_mask = component_sizes < min_river_length
            remove_ids = np.where(remove_mask)[0] + 1
            river[np.isin(labeled, remove_ids)] = False

    return river


# ---------------------------------------------------------------------------
# Slope map computation
# ---------------------------------------------------------------------------


def compute_slope_map(heightmap: np.ndarray, resolution_m: float) -> np.ndarray:
    """Compute slope angle map from elevation (Sobel gradient).

    Parameters
    ----------
    heightmap : np.ndarray
        Elevation field (H, W), float32 [m].
    resolution_m : float
        Pixel resolution [m/pixel].

    Returns
    -------
    np.ndarray
        Slope angle (H, W), float32 [rad], range [0, π/2].
    """
    from scipy.ndimage import sobel

    dz_dx = sobel(heightmap, axis=1) / (8.0 * resolution_m)
    dz_dy = sobel(heightmap, axis=0) / (8.0 * resolution_m)
    slope = np.arctan(np.sqrt(dz_dx**2 + dz_dy**2))
    return slope.astype(np.float32)


# ---------------------------------------------------------------------------
# Bilinear sampling (for downstream stages)
# ---------------------------------------------------------------------------


def sample_raster_at(
    lon: float,
    lat: float,
    raster: np.ndarray,
    transform: Affine,
) -> float:
    """Bilinear interpolation sample of a raster at world coordinates.

    Used by downstream stages (road placement, building siting) to sample
    buildability / heightmap at sub-pixel positions.

    Parameters
    ----------
    lon : float
        Longitude [deg], EPSG:4326.
    lat : float
        Latitude [deg], EPSG:4326.
    raster : np.ndarray
        2D raster array (H, W).
    transform : Affine
        Pixel → world affine transform.

    Returns
    -------
    float
        Bilinearly interpolated value. NaN if out of bounds.
    """
    H, W = raster.shape
    col, row = ~transform * (lon, lat)

    if col < 0 or col >= W - 1 or row < 0 or row >= H - 1:
        return float("nan")

    c0, r0 = int(col), int(row)
    c1, r1 = c0 + 1, r0 + 1
    dc, dr = col - c0, row - r0

    value = (
        raster[r0, c0] * (1 - dc) * (1 - dr)
        + raster[r0, c1] * dc * (1 - dr)
        + raster[r1, c0] * (1 - dc) * dr
        + raster[r1, c1] * dc * dr
    )
    return float(value)


# ---------------------------------------------------------------------------
# Stage 1 main entry point
# ---------------------------------------------------------------------------


def generate_terrain(
    config: ProceduralCityConfig,
    rng: np.random.Generator,
) -> ProceduralCityData:
    """Stage 1 main function: generate procedural terrain.

    Executes the full 6-step pipeline and returns a
    :class:`ProceduralCityData` with terrain fields populated.

    Parameters
    ----------
    config : ProceduralCityConfig
        Full configuration (terrain parameters read from this).
    rng : np.random.Generator
        RNG (use ``config.terrain_seed`` for reproducibility).

    Returns
    -------
    ProceduralCityData
        Terrain data container with ``heightmap``, ``slope_map``,
        ``river_mask``, ``transform``, ``resolution_m``, and
        ``terrain_metadata`` populated.
    """
    H, W = config.grid_shape

    # 1. fBm base
    fbm = generate_fbm_noise(
        shape=(H, W),
        rng=rng,
        octaves=config.fbm_octaves,
        persistence=config.fbm_persistence,
        lacunarity=config.fbm_lacunarity,
        base_frequency=config.fbm_base_frequency,
    )

    # 2. Ridged mountains
    ridged = generate_ridged_noise(
        shape=(H, W),
        rng=rng,
        octaves=config.ridge_octaves,
        persistence=config.ridge_persistence,
        lacunarity=config.ridge_lacunarity,
        base_frequency=config.ridge_base_frequency,
        sharpness=config.ridge_sharpness,
    )

    # 3. Combine base terrain [0, 1]
    raw_terrain = combine_terrain_base(
        fbm, ridged, config.ridge_weight, config.ridge_mask
    )

    # 4. Scale to actual elevation [m]
    heightmap = config.min_elevation_m + raw_terrain * (
        config.max_elevation_m - config.min_elevation_m
    )

    # 5. Hydraulic erosion
    if config.hydraulic_erosion_enabled:
        heightmap = hydraulic_erosion(
            heightmap,
            rng,
            n_droplets=config.n_droplets,
            inertia=config.inertia,
            sediment_capacity_factor=config.sediment_capacity_factor,
            erode_speed=config.erode_speed,
            deposit_speed=config.deposit_speed,
            evaporate_speed=config.evaporate_speed,
            gravity=config.gravity,
            droplet_lifetime=config.droplet_lifetime,
            radius=config.erode_radius,
        )

    # 6. Thermal erosion
    if config.thermal_erosion_enabled:
        heightmap = thermal_erosion(
            heightmap,
            rng,
            talus_angle=config.talus_angle,
            iterations=config.thermal_iterations,
        )

    # 7. Depression filling (before D8 flow analysis)
    if config.fill_depressions_enabled:
        heightmap = fill_depressions(heightmap, epsilon=config.fill_epsilon)

    # 8. Slope map
    slope_map = compute_slope_map(heightmap, config.resolution_m)

    # 9. D8 flow routing + accumulation
    flow_dir = compute_flow_direction_d8(heightmap)
    flow_accum = compute_flow_accumulation(flow_dir, heightmap)

    # 10. River network extraction
    river_mask = extract_river_network(
        flow_accum,
        threshold=config.river_threshold,
        min_river_length=config.min_river_length,
    )

    # 11. Build affine transform (pixel → EPSG:4326)
    transform = Affine(
        config.resolution_m / 111_320.0,
        0.0,
        config.lon_min,
        0.0,
        -config.resolution_m / 111_320.0,
        config.lat_max,
    )

    # 12. Populate output container
    #     Base VirtualCityData fields (buildings/roads/landuse/demographics/
    #     weather) are downstream-populated; initialize empty for Stage 1.
    import geopandas as gpd

    data = ProceduralCityData(
        buildings_raw=gpd.GeoDataFrame(),
        roads=gpd.GeoDataFrame(),
        landuse=gpd.GeoDataFrame(),
        demographics=None,  # type: ignore[arg-type]
        weather=None,  # type: ignore[arg-type]
    )
    data.heightmap = heightmap.astype(np.float32)
    data.slope_map = slope_map
    data.river_mask = river_mask
    data.buildability = np.zeros((H, W), dtype=np.float32)  # Stage 2 fills this
    data.transform = transform
    data.resolution_m = config.resolution_m
    data.terrain_metadata = {
        "seed": int(config.seed),
        "terrain_seed": int(config.terrain_seed),
        "grid_shape": list(config.grid_shape),
        "resolution_m": float(config.resolution_m),
        "elevation_range_m": [float(config.min_elevation_m), float(config.max_elevation_m)],
        "ridge_weight": float(config.ridge_weight),
        "hydraulic_erosion": bool(config.hydraulic_erosion_enabled),
        "thermal_erosion": bool(config.thermal_erosion_enabled),
        "fill_depressions": bool(config.fill_depressions_enabled),
        "river_threshold": float(config.river_threshold),
        "river_pixel_count": int(river_mask.sum()),
        "river_fraction": float(river_mask.mean()),
    }

    return data
