"""离散-连续双层筛选框架（§5B.1）。

枚举离散技术组合（技术开关 × 拓扑变体 × 存量退出深度），
对每个变体独立跑投资 LP + ε-约束 Pareto 扫描，
最后用 ``merge_pareto_frontiers`` 聚合全局 Pareto 前沿。

用法::

    uv run python -m orchestration.experiments.technology_screening \\
        --config data/derived/xian-001/scenario.json \\
        --variants '{"coal_chp": [true, false], "ground_source_hp": [true, false]}' \\
        --output data/derived/screening_results.json

设计决策见 DECISIONS.md D49。
"""

from __future__ import annotations

import argparse
import copy
import json
import logging
import sys
import time
from itertools import product
from pathlib import Path
from typing import Any

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


def generate_variants(
    base_config: Any,
    discrete_dims: dict[str, list[str]],
) -> list[tuple[str, Any]]:
    """Generate scenario variants from discrete dimension Cartesian product.

    Parameters
    ----------
    base_config : Config
        Base configuration to clone and modify.
    discrete_dims : dict[str, list[str]]
        Mapping of dimension name to list of option labels.
        Example: ``{"storage": ["none", "ttes", "ptes"]}``

    Returns
    -------
    list[tuple[str, Config]]
        (variant_label, variant_config) pairs.
    """
    dim_names = list(discrete_dims.keys())
    dim_values = [discrete_dims[n] for n in dim_names]

    variants: list[tuple[str, Any]] = []
    for combo in product(*dim_values):
        label_parts = []
        # Deep-copy config to avoid cross-variant contamination.
        variant = copy.deepcopy(base_config)
        for dim_name, option in zip(dim_names, combo, strict=False):
            label_parts.append(f"{dim_name}={option}")
            _apply_variant_override(variant, dim_name, option)
        label = " + ".join(label_parts) if label_parts else "baseline"
        variants.append((label, variant))

    return variants


def _apply_variant_override(variant: Any, dim_name: str, option: str) -> None:
    """Apply a single dimension override to a variant config.

    Supported dimensions:
    - ``<tech>`` (e.g. ``"coal_chp"``): enable/disable via ``option``
      values ``"on"`` / ``"off"``.
    """
    techs = getattr(getattr(variant, "technologies", None), "sources", {})
    if dim_name in techs:
        if option == "off":
            techs[dim_name].enabled = False
        elif option == "on":
            techs[dim_name].enabled = True
        else:
            # Treat as technology-specific option (e.g. storage type).
            techs[dim_name].enabled = True


def screen_variants(
    base_config: Any,
    model_input: Any,
    discrete_dims: dict[str, list[str]] | None = None,
    n_pareto_points: int = 10,
    solver_timeout_s: int = 120,
) -> tuple[list[Any], dict[str, list[Any]]]:
    """Run screening over discrete technology variants.

    For each variant: build investment LP, run epsilon-constraint Pareto
    sweep, collect frontier.  Returns global merged Pareto + per-variant
    results.

    Parameters
    ----------
    base_config : Config
        Base scenario configuration.
    model_input : ModelInput
        Pre-assembled data injection.
    discrete_dims : dict or None
        Discrete dimensions to enumerate. None = single baseline run.
    n_pareto_points : int
        Epsilon-constraint grid points per variant.
    solver_timeout_s : int
        HiGHS time limit per solve.

    Returns
    -------
    global_frontier : list[SolveResult]
        Merged non-dominated set across all variants.
    variant_results : dict[str, list[SolveResult]]
        Per-variant Pareto frontiers keyed by variant label.
    """
    from thermanexus.optimization.pareto import (
        merge_pareto_frontiers,
        run_epsilon_constraint,
    )

    if discrete_dims:
        variants = generate_variants(base_config, discrete_dims)
    else:
        variants = [("baseline", base_config)]

    variant_results: dict[str, list[Any]] = {}
    all_frontiers: list[list[Any]] = []

    for label, vconfig in variants:
        logger.info("Solving variant: %s", label)
        t0 = time.perf_counter()
        try:
            frontier = run_epsilon_constraint(
                vconfig, model_input,
                n_points=n_pareto_points,
                solver_timeout_s=solver_timeout_s,
            )
            # Tag each result with variant label.
            for r in frontier:
                duals: dict[str, Any] = dict(r.dual_values or {})
                duals["_variant"] = label
                r.dual_values = duals
            variant_results[label] = frontier
            all_frontiers.append(frontier)
            logger.info(
                "  -> %d Pareto points in %.1fs",
                len(frontier), time.perf_counter() - t0,
            )
        except Exception as exc:
            logger.warning("  -> FAILED: %s", exc)
            variant_results[label] = []

    global_frontier = merge_pareto_frontiers(*all_frontiers) if all_frontiers else []
    return global_frontier, variant_results


def _serialize_results(
    global_frontier: list[Any],
    variant_results: dict[str, list[Any]],
) -> dict[str, Any]:
    """Serialize screening results to JSON-compatible dict."""
    def _result_to_dict(r: Any) -> dict[str, Any]:
        return {
            "status": r.status,
            "objective": r.objective,
            "solver_time_s": r.solver_time_s,
            "variant": (r.dual_values or {}).get("_variant", ""),
            "cost": (r.dual_values or {}).get("_cost"),
        }

    return {
        "n_variants": len(variant_results),
        "n_global_pareto": len(global_frontier),
        "global_frontier": [_result_to_dict(r) for r in global_frontier],
        "variant_frontiers": {
            label: [_result_to_dict(r) for r in frontier]
            for label, frontier in variant_results.items()
        },
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(description="Technology screening (§5B.1)")
    parser.add_argument("--config", required=True, help="Path to scenario JSON")
    parser.add_argument(
        "--variants", default=None,
        help='JSON dict of discrete dims, e.g. \'{"coal_chp": ["on","off"]}\'',
    )
    parser.add_argument("--output", default=None, help="Output JSON path")
    parser.add_argument("--n-pareto", type=int, default=10)
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args(argv)

    # Load scenario.
    from contracts import ScenarioModel, scenario_to_config
    from contracts.scenario import load_techno_economic

    scenario = ScenarioModel.model_validate_json(Path(args.config).read_text())
    techno_economic = load_techno_economic()
    config = scenario_to_config(scenario, techno_economic=techno_economic)

    # Parse discrete dimensions.
    discrete_dims = json.loads(args.variants) if args.variants else None

    # NOTE: model_input requires weather + demand pipeline.  This script
    # expects the caller to provide a pre-built ModelInput via --input
    # or to wire the full pipeline.  For now, we demonstrate the variant
    # enumeration + Pareto merge pattern with a placeholder.
    logger.warning(
        "Full pipeline (weather -> demand -> ModelInput) not wired in CLI. "
        "Use screen_variants() as a library function with pre-built ModelInput."
    )

    if discrete_dims:
        variants = generate_variants(config, discrete_dims)
        for label, _vconfig in variants:
            logger.info("Variant: %s", label)

    if args.output:
        Path(args.output).write_text(json.dumps({
            "status": "placeholder",
            "message": "Wire ModelInput to run full screening",
        }, indent=2))

    return 0


if __name__ == "__main__":
    sys.exit(main())
