"""Run full pipeline for the three competition scenarios and collect results.

Produces ``data/competition/<scenario_id>/`` with:
  - ``optimize_result.json`` — full optimize pipeline result (investment + operation)
  - ``summary.json`` — key metrics snapshot

Usage:
    uv run python scripts/run_competition_scenarios.py
    uv run python scripts/run_competition_scenarios.py --ids virtual-south-001
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

_DERIVED = PROJECT_ROOT / "data" / "derived"
_OUT = PROJECT_ROOT / "data" / "competition"

# ipympl / matplotlib non-interactive backend
import matplotlib
matplotlib.use("Agg")


def _optimize_scenario(scenario_id: str) -> dict[str, Any]:
    """Run the full optimize pipeline (investment + operation LP) for a scenario."""
    from orchestration.core.planning import run_full_optimize_pipeline

    print(f"  [{scenario_id}] running optimize pipeline...", flush=True)
    t0 = time.perf_counter()
    result = run_full_optimize_pipeline(scenario_id)
    wall = time.perf_counter() - t0
    result["wall_time_s"] = round(wall, 2)
    print(
        f"  [{scenario_id}] optimize done: status={result['status']} "
        f"objective={result.get('objective')} wall={wall:.1f}s",
        flush=True,
    )
    return result


def _summarize(scenario_id: str, result: dict[str, Any]) -> dict[str, Any]:
    """Extract key competition metrics from an optimize result."""
    caps = result.get("capacities", {})
    storage_caps = result.get("storage_capacities", {})
    return {
        "scenario_id": scenario_id,
        "status": result.get("status"),
        "objective": result.get("objective"),
        "solver_time_s": result.get("solver_time_s"),
        "wall_time_s": result.get("wall_time_s"),
        "is_local_optimum": result.get("is_local_optimum"),
        "capex_cny": result.get("capex_cny"),
        "opex_annual_cny": result.get("opex_annual_cny"),
        "total_emission_tco2": result.get("total_emission_tco2"),
        "lcoh_cny_per_mwh": result.get("lcoh_cny_per_mwh"),
        "renewable_share": result.get("renewable_share"),
        "pipe_capex_cny": result.get("pipe_capex_cny"),
        "pump_cost_cny": result.get("pump_cost_cny"),
        "n_zones": len(result.get("zone_ids", [])),
        "zone_ids": result.get("zone_ids", []),
        "capacities_mw": {k: sum(v.values()) for k, v in caps.items()},
        "total_capacity_mw": sum(
            sum(v.values()) for v in caps.values()
        ),
        "storage_capacities_mwh": {k: sum(v.values()) for k, v in storage_caps.items()},
        "total_storage_mwh": sum(
            sum(v.values()) for v in storage_caps.values()
        ),
        "financials": result.get("financials"),
        "diagnosis": result.get("diagnosis"),
    }


def run_scenario(scenario_id: str) -> dict[str, Any]:
    """Run pipeline for one scenario, persist results, return summary."""
    out_dir = _OUT / scenario_id
    out_dir.mkdir(parents=True, exist_ok=True)

    result = _optimize_scenario(scenario_id)
    # Persist full result (non-serializable sanitized)
    result_path = out_dir / "optimize_result.json"
    result_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )

    summary = _summarize(scenario_id, result)
    summary_path = out_dir / "summary.json"
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return summary


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--ids", nargs="+", default=None,
        help="Scenario ids (default: all three competition scenarios)",
    )
    args = parser.parse_args()

    scenario_ids = args.ids or [
        "virtual-north-001",
        "virtual-smallcity-001",
        "virtual-south-001",
    ]

    results: list[dict[str, Any]] = []
    for sid in scenario_ids:
        path = _DERIVED / sid / "scenario.json"
        if not path.exists():
            print(f"SKIP {sid}: scenario.json not found at {path}", file=sys.stderr)
            continue
        print(f"\n=== {sid} ===", flush=True)
        try:
            summary = run_scenario(sid)
            results.append(summary)
        except Exception as exc:
            print(f"  ERROR {sid}: {exc}", file=sys.stderr)
            results.append({"scenario_id": sid, "status": "error", "error": str(exc)})

    # Combined summary
    combined_path = _OUT / "all_scenarios_summary.json"
    combined_path.write_text(
        json.dumps(results, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\nWrote combined summary: {combined_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
