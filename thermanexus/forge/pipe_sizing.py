"""基于经济流速 + LP 比选的离散管径枚举。

在经济流速初始估计值附近枚举中国标准公称直径（DN200–DN1200），
对每种管径组合运行投资 LP，选取各管道成本最低的管径。

求解通过注入的 ``solve_fn`` 执行——forge/ 绝不从 optimization/ 导入（R11）。

参考文献
----------
- 推导 D3：管径固定参数论证
  （第 3.4–3.6 节：5 管径枚举的最优性间隙 ≤ 4%）
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from contracts import Config, ModelInput, PipeDef

if TYPE_CHECKING:
    from pyomo.environ import ConcreteModel

    from thermanexus.optimization.solver import SolveResult

# Chinese standard nominal diameters [mm] — LP 枚举档位（经济流速初估 ±2 档）。
# 注意：与 pipe_diameter.py 的 `CHINESE_DN_MM`（即 contracts.pipe_physics
# .DN_MM，100–1600 设计选径全档，供热工程附录 9-1）**保持分离**——本表
# 是**枚举域**（LP 比选常用档 200–1200），选径表是**设计域**（全档定径），
# 两域语义不同、不收敛（S2 T1 单源化只收敛 forge 公式到 pp，不合并此表）。
_CHINESE_DN_TABLE: list[float] = [
    200.0, 250.0, 300.0, 350.0, 400.0, 450.0, 500.0,
    600.0, 700.0, 800.0, 900.0, 1000.0, 1200.0,
]


def enumerate_pipe_diameters(
    pipes: list[PipeDef],
    config: Config,
    model_input: ModelInput,
    solve_fn: Callable[[ConcreteModel, str, int], SolveResult],
    build_investment_fn: Callable[..., ConcreteModel] | None = None,
    diameter_options: list[float] | None = None,
) -> dict[tuple[str, str], float]:
    """Enumerate standard diameters per pipe and select minimum-cost option.

    Algorithm:
    1. For each new pipe, compute D0 via economic velocity (v ≈ 2.0 m/s),
       with flow estimated from ``model_input.demand``.
    2. Enumerate nearby diameters from the DN table.
    3. For each combination, run investment LP via ``solve_fn``.
    4. Existing pipes are skipped (return current diameter).

    Parameters
    ----------
    pipes : list[PipeDef]
        Pipe segments, each with ``from_zone``, ``to_zone``, ``length_m``,
        ``diameter_mm``, and ``is_existing`` attributes.
    config : Config
        Top-level configuration object (in-memory).
    model_input : ModelInput
        Pure data contract with ``demand`` [T, Z], ``zone_ids``, etc.
    solve_fn : Callable[[ConcreteModel, str, int], SolveResult]
        Function ``(model, objective_name, solver_timeout_s) -> SolveResult``,
        injected by the orchestration layer.
    build_investment_fn : Callable or None, optional
        Function ``(pipe, d_mm, all_pipes) -> model`` to build the
        investment LP model for a single pipe/diameter trial.
        If None, LP-based enumeration is skipped (returns D0 estimates).
    diameter_options : list[float] or None, optional
        Sorted list of candidate diameters [mm].  None -> Chinese standard
        DN table (DN200–DN1200).

    Returns
    -------
    dict[tuple[str, str], float]
        Mapping from (from_zone, to_zone) to optimal diameter [mm].
    """
    if diameter_options is None:
        diameter_options = _CHINESE_DN_TABLE

    result: dict[tuple[str, str], float] = {}

    for pipe in pipes:
        key = (pipe.from_zone, pipe.to_zone)

        # Existing pipes: keep current diameter
        if getattr(pipe, "is_existing", False):
            result[key] = pipe.diameter_mm
            continue

        # Economic velocity estimate: D0 = 18.8 * sqrt(Q)
        # Q estimated from model_input demand data; fallback to
        # pipe-length heuristic when zone lookup fails.
        typical_flow_mw = _estimate_pipe_flow(pipe, model_input)
        d0_mm = 18.8 * (typical_flow_mw ** 0.5)

        # Find nearby diameters
        candidates = _select_nearby_diameters(d0_mm, diameter_options, n_steps=2)

        if build_investment_fn is None or len(candidates) <= 1:
            result[key] = candidates[0] if candidates else diameter_options[0]
            continue

        # LP enumeration: try each candidate, pick minimum cost
        best_diameter = candidates[0]
        best_cost = float("inf")

        for d_mm in candidates:
            try:
                model = build_investment_fn(pipe, d_mm, pipes)
                solve_result = solve_fn(model, "cost", 120)
                if (
                    solve_result.objective is not None
                    and solve_result.objective < best_cost
                ):
                    best_cost = solve_result.objective
                    best_diameter = d_mm
            except Exception:
                continue

        result[key] = best_diameter

    return result


def _estimate_pipe_flow(
    pipe: PipeDef,
    model_input: ModelInput,
) -> float:
    """Estimate flow through a pipe from demand data; fallback to heuristic.

    Uses the time-averaged demand of the zones connected by the pipe as a
    proxy for the thermal power flowing through it.  Falls back to a
    pipe-length heuristic when the zone identifiers are not found in
    ``model_input.zone_ids``.

    Parameters
    ----------
    pipe : PipeDef
        Pipe segment with ``from_zone`` and ``to_zone`` fields.
    model_input : ModelInput
        Data contract with ``demand`` [T, Z] and ``zone_ids``.

    Returns
    -------
    float
        Estimated flow [MW], >= 1.0.
    """
    zone_ids = model_input.zone_ids
    demand_mean = model_input.demand.mean(axis=0)  # [Z]

    try:
        from_idx = zone_ids.index(pipe.from_zone)
        to_idx = zone_ids.index(pipe.to_zone)
        flow = (demand_mean[from_idx] + demand_mean[to_idx]) / 2.0
        return max(float(flow), 1.0)
    except (ValueError, IndexError):
        pass

    # Fallback: pipe-length heuristic (0.5–1.5 MW per 100 m)
    return max(pipe.length_m / 100.0 * 1.0, 1.0)


def _select_nearby_diameters(
    d0_mm: float,
    dn_table: list[float],
    n_steps: int = 2,
) -> list[float]:
    """Select diameters from DN table within +/-n_steps of D0.

    Parameters
    ----------
    d0_mm : float
        Economic-velocity-based initial diameter estimate [mm].
    dn_table : list[float]
        Sorted list of standard nominal diameters [mm].
    n_steps : int, default 2
        Number of steps above and below the initial estimate.

    Returns
    -------
    list[float]
        Slice of ``dn_table`` centred on the nearest diameter to ``d0_mm``.
    """
    idx = 0
    for i, d in enumerate(dn_table):
        if d >= d0_mm:
            idx = i
            break
    else:
        idx = len(dn_table) - 1

    start = max(0, idx - n_steps)
    end = min(len(dn_table), idx + n_steps + 1)
    return dn_table[start:end]
