"""水力求解器 —— Darcy-Weisbach 管流与 Newton-Raphson 管网分析。

提供 PipeSegment（管道几何与粗糙度）、solve_pipe_flow
（基于 Colebrook 摩擦因子的单管压降计算）和 solve_network
（基于全局梯度算法的多管 Newton-Raphson 求解）。

包含水物性辅助函数（密度、动力黏度），用于温度相关的水力计算。
"""

from dataclasses import dataclass

import numpy as np
from scipy.optimize import fsolve
from scipy.sparse import csr_array

# ---------------------------------------------------------------------------
# Water property helpers
# ---------------------------------------------------------------------------


def water_density(T_degC: float) -> float:
    """Return water density [kg/m^3] at temperature *T_degC* [degC].

    Uses the IAPWS simplified density equation accurate to ~0.1 % over
    0--100 degC (relative to the density maximum at 4 degC).
    """
    T = T_degC
    rho_max = 1000.0  # approximate density at 4 degC [kg/m^3]
    factor = (T - 4.0) ** 2 * (T + 288.9414) / (508929.2 * (T + 68.12963))
    return rho_max * (1.0 - factor)


def water_viscosity_dynamic(T_degC: float) -> float:
    """Return dynamic viscosity of water [Pa.s] at temperature *T_degC* [degC]."""
    return 2.414e-5 * 10 ** (247.8 / (T_degC + 133.15))


# ---------------------------------------------------------------------------
# Pipe segment
# ---------------------------------------------------------------------------


@dataclass
class PipeSegment:
    """Geometric and hydraulic parameters of a single pipe segment.

    Parameters
    ----------
    L : float
        Pipe length [m].
    D : float
        Internal diameter [m].
    roughness : float
        Absolute surface roughness [m] (e.g. 0.0002 for cast iron).
    elev_start : float
        Elevation at the start node [m].
    elev_end : float
        Elevation at the end node [m].
    """

    L: float
    D: float
    roughness: float
    elev_start: float = 0.0
    elev_end: float = 0.0


# ---------------------------------------------------------------------------
# Single-pipe solver
# ---------------------------------------------------------------------------


def solve_pipe_flow(
    flow: float,
    pipe: PipeSegment,
    T_water: float,
) -> dict[str, float]:
    """Compute pressure drop for a single pipe using the Darcy-Weisbach equation.

    Parameters
    ----------
    flow : float
        Volumetric flow rate [m^3/s].  Positive in the start-to-end direction.
    pipe : PipeSegment
        Pipe geometry and roughness.
    T_water : float
        Water temperature [degC] for fluid properties.

    Returns
    -------
    dict[str, float]
        ``dp_friction`` [Pa], ``dp_elevation`` [Pa], ``velocity`` [m/s].
    """
    rho = water_density(T_water)
    mu = water_viscosity_dynamic(T_water)
    g = 9.81

    A_cross = np.pi * pipe.D**2 / 4.0
    velocity = flow / A_cross

    # Elevation pressure change (independent of flow direction)
    dp_elev = rho * g * (pipe.elev_end - pipe.elev_start)

    if abs(flow) < 1e-15:
        return {
            "dp_friction": 0.0,
            "dp_elevation": dp_elev,
            "velocity": 0.0,
        }

    f = _colebrook_friction_factor(abs(flow), pipe, rho, mu)

    # Darcy-Weisbach: dp = f * L/D * rho * v*|v| / 2
    dp_friction = f * pipe.L / pipe.D * rho * velocity * abs(velocity) / 2.0

    return {
        "dp_friction": float(dp_friction),
        "dp_elevation": float(dp_elev),
        "velocity": float(velocity),
    }


def _colebrook_friction_factor(
    flow: float,
    pipe: PipeSegment,
    rho: float,
    mu: float,
) -> float:
    """Solve Colebrook equation for Darcy friction factor *f*.

    Uses fsolve with a Swamee-Jain initial guess.  For laminar flow
    (Re < 2300) the analytical f = 64/Re is returned.
    """
    A_cross = np.pi * pipe.D**2 / 4.0
    v = flow / A_cross
    if v < 1e-15:
        return 0.0

    Re = rho * v * pipe.D / mu

    # Laminar regime
    if Re < 2300.0:
        return 64.0 / Re

    rel_roughness = pipe.roughness / pipe.D

    # Swamee-Jain initial guess (valid for 1e-6 < rel_roughness < 1e-2, Re > 5e3)
    f_guess = 0.25 / (np.log10(rel_roughness / 3.7 + 5.74 / Re**0.9)) ** 2

    def _colebrook_residual(f_root: float) -> float:
        if f_root <= 0:
            return 1e10
        return float(1.0 / np.sqrt(f_root) + 2.0 * np.log10(
            rel_roughness / 3.7 + 2.51 / (Re * np.sqrt(f_root))
        ))

    # Try fsolve; if it fails, fall back to fixed-point iteration
    try:
        f_solution = fsolve(_colebrook_residual, f_guess, xtol=1e-12, maxfev=100)
        f = float(f_solution[0])
    except Exception:
        f = _colebrook_fixed_point(Re, rel_roughness, f_guess)

    # Ensure solution is in physical range
    if f <= 0 or f > 1.0 or not np.isfinite(f):
        # Fall back to Swamee-Jain
        f = f_guess

    return f


def _colebrook_fixed_point(
    Re: float,
    rel_roughness: float,
    f_guess: float,
    max_iter: int = 200,
) -> float:
    """Fixed-point iteration for Colebrook (robust fallback)."""
    f = f_guess
    for _ in range(max_iter):
        rhs = -2.0 * np.log10(rel_roughness / 3.7 + 2.51 / (Re * np.sqrt(f)))
        f_new = 1.0 / float(rhs) ** 2
        if abs(f_new - f) < 1e-14:
            return f_new
        f = f_new
    return f


# ---------------------------------------------------------------------------
# Network solver (global gradient algorithm)
# ---------------------------------------------------------------------------


def solve_network(
    pipes: list[PipeSegment],
    node_demands: np.ndarray,
    incidence: np.ndarray,
    T_water: np.ndarray,
    max_iter: int = 100,
    tol: float = 1e-8,
) -> tuple[np.ndarray, np.ndarray]:
    """Solve pipe network hydraulics via the global gradient algorithm.

    Parameters
    ----------
    pipes : list[PipeSegment]
        Pipe segments in the network.
    node_demands : np.ndarray, shape (n_nodes,)
        Demand at each node [m^3/s].  Positive = injection, negative = withdrawal.
    incidence : np.ndarray, shape (n_pipes, n_nodes)
        Incidence matrix.  ``A[p, n] = +1`` if pipe *p* leaves node *n*,
        ``-1`` if pipe *p* enters node *n*.
    T_water : np.ndarray, shape (n_nodes,)
        Water temperature at each node [degC].
    max_iter : int
        Maximum Newton-Raphson iterations.
    tol : float
        Convergence tolerance on mass-balance residual (L-infinity norm).

    Returns
    -------
    flows : np.ndarray, shape (n_pipes,)
        Converged pipe flows [m^3/s], or NaN array if not converged.
    node_pressures : np.ndarray, shape (n_nodes,)
        Gauge pressures at nodes [Pa] (reference node set to zero), or NaN
        array if not converged.
    """
    A = incidence  # n_pipes × n_nodes
    d = np.asarray(node_demands, dtype=float)  # n_nodes
    n_pipes = len(pipes)
    n_nodes = len(d)

    g = 9.81

    # Pre-compute pipe geometry arrays
    L_arr = np.array([p.L for p in pipes])
    D_arr = np.array([p.D for p in pipes])
    A_cross = np.pi * D_arr**2 / 4.0
    dz_arr = np.array([p.elev_end - p.elev_start for p in pipes])

    # Water properties (use average temperature if per-node)
    T_avg = float(np.mean(T_water))
    rho = water_density(T_avg)
    mu = water_viscosity_dynamic(T_avg)
    nu = mu / rho

    # --- initial flow estimate (minimum-norm solution of A^T q = d) ---------
    flows = _min_norm_flow(A, d)

    # --- Newton-Raphson (GGA) ------------------------------------------------
    for _iteration in range(max_iter):
        # Head loss and derivative for each pipe
        h_L = np.zeros(n_pipes)
        D_diag = np.zeros(n_pipes)

        for p in range(n_pipes):
            q = flows[p]
            v = q / A_cross[p]
            Re = rho * abs(v) * D_arr[p] / mu if abs(v) > 1e-15 else 0.0

            if abs(v) < 1e-15 or Re < 1e-15:
                f = 0.0
                h_L[p] = 0.0
                D_diag[p] = 1e4  # large inverse → small D^-1
                continue

            f = _colebrook_friction_factor(abs(q), pipes[p], rho, mu)

            # Head loss: h_L = f * L * q|q| / (2g * D * A²)
            K_head = f * L_arr[p] / (2.0 * g * D_arr[p] * A_cross[p]**2)
            h_L[p] = K_head * q * abs(q)

            # Derivative d(h_L)/dq
            if Re < 2300.0:
                # Laminar: h_L = (32*nu*L/(g*D²*A)) * q, derivative constant
                D_diag[p] = 32.0 * nu * L_arr[p] / (g * D_arr[p]**2 * A_cross[p])
            else:
                # Turbulent: treat f as locally constant
                D_diag[p] = 2.0 * K_head * abs(q)

            # Regularise near-zero derivative
            if D_diag[p] < 1e-8:
                D_diag[p] = 1e-8

        # Build D^{-1} as diagonal
        D_inv_diag = 1.0 / D_diag

        # Form H = A^T * D^{-1} * A  (n_nodes × n_nodes)
        # Use sparse representation
        A_sp = csr_array(A)
        D_inv_sp = csr_array(
            (D_inv_diag, (np.arange(n_pipes), np.arange(n_pipes))),
            shape=(n_pipes, n_pipes),
        )
        H = A_sp.T @ D_inv_sp @ A_sp  # n_nodes × n_nodes (sparse)

        # RHS = A^T * q_k - d - A^T * D^{-1} * h_L
        rhs = A_sp.T @ flows - d - A_sp.T @ (D_inv_diag * h_L)

        # Fix reference node (node 0) to pressure = 0
        H_reduced = H[1:, 1:].toarray()  # dense for small systems
        rhs_reduced = rhs[1:]

        try:
            h_reduced = np.linalg.solve(H_reduced, rhs_reduced)
        except np.linalg.LinAlgError:
            # Singular system → return NaN
            return (
                np.full(n_pipes, np.nan),
                np.full(n_nodes, np.nan),
            )

        h = np.zeros(n_nodes)
        h[1:] = h_reduced

        # Update flows: q_new = q - D^{-1} * (A * h + h_L)
        flows_new = flows - D_inv_diag * (A @ h + h_L)

        # Check mass-balance convergence
        residual = A_sp.T @ flows_new - d
        if np.max(np.abs(residual)) < tol:
            # Convert heads to gauge pressures
            # h = p/(rho*g) + z  → p = rho * g * (h - z)
            # Node elevations: average of adjacent pipe ends (simplified)
            node_elev = _compute_node_elevations(A, dz_arr)
            pressures = rho * g * (h - node_elev)
            # Set reference pressure to zero
            pressures -= pressures[0]
            return flows_new, pressures

        flows = flows_new

    # Not converged
    return (
        np.full(n_pipes, np.nan),
        np.full(n_nodes, np.nan),
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _min_norm_flow(A: np.ndarray, d: np.ndarray) -> np.ndarray:
    """Compute minimum-norm pipe flow vector satisfying A^T * q = d."""
    # Least-squares minimum-norm solution
    q, residuals, rank, s = np.linalg.lstsq(A.T, d, rcond=None)
    return np.asarray(q)


def _compute_node_elevations(
    A: np.ndarray,
    dz_arr: np.ndarray,
) -> np.ndarray:
    """Approximate node elevations from pipe elevation differences.

    Sets the first node to elevation 0 and propagates through the
    incidence matrix.
    """
    n_nodes = A.shape[1]  # noqa: F841 (used for clarity)

    # Build a simple least-squares system: for each pipe p from i to j,
    # z_j - z_i = dz_arr[p]
    # (A[p,:] has +1 at i and -1 at j, so -(A[p,:] @ z) = z_j - z_i... wait)

    # Actually: A[p,i] = +1 (start), A[p,j] = -1 (end)
    # elev_end - elev_start = dz
    # z_j - z_i = dz
    # If A[p,i]=+1 and A[p,j]=-1, then (A[p,:] @ z) = z_i - z_j = -dz[p]
    # So (-A[p,:] @ z) = z_j - z_i = dz[p]
    # We want: (-A) @ z = dz, with z[0] = 0

    # Solve: (-A)[:, 1:] @ z[1:] = dz - (-A)[:, 0] * 0 = dz
    #        (-A)[:, 1:] @ z[1:] = dz

    B = -A[:, 1:]  # n_pipes × (n_nodes-1)
    z_reduced, _residuals, _rank, _s = np.linalg.lstsq(B, dz_arr, rcond=None)
    z = np.zeros(n_nodes)
    z[1:] = z_reduced
    return z
