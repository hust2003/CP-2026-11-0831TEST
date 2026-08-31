"""run 子命令——跑场景全链路采集 registry 快照。

用法::

    uv run python -m orchestration.core.profiling.run --scenario xian-54-001 \
        --threads 8 [--with-operation] [--with-mpc] [--repeat N] [--timeout 900] \
        [--out data/derived/profiling/xian-54-001.json]
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from orchestration.core.planning import (  # noqa: E402
    run_mpc_closed_loop_pipeline,
)
from thermanexus.profiling import profiling  # noqa: E402


def _extract_investment_outputs(
    inv_model: Any,
) -> tuple[dict[str, dict[str, float]], dict[str, dict[str, float]], dict[str, dict[str, float]]]:
    """从投资 LP 模型提取 capacities / storage_capacities / initial_soc。"""
    import pyomo.environ as pyo

    capacities: dict[str, dict[str, float]] = {}
    for i in inv_model.I:
        zone_vals: dict[str, float] = {}
        for z in inv_model.Z:
            val = pyo.value(inv_model.x_new[i, z])
            if val is not None and val > 1e-3:
                zone_vals[str(z)] = float(val)
        if zone_vals:
            capacities[str(i)] = zone_vals

    storage_capacities: dict[str, dict[str, float]] = {}
    initial_soc: dict[str, dict[str, float]] = {}
    for s in inv_model.S:
        sc_zone: dict[str, float] = {}
        soc_zone: dict[str, float] = {}
        for z in inv_model.Z:
            val = pyo.value(inv_model.x_new_storage[s, z], exception=False)
            if val is not None and val > 1e-3:
                sc_zone[str(z)] = float(val)
            soc_val = pyo.value(
                inv_model.x_soc[inv_model.T.first(), s, z], exception=False
            )
            if soc_val is not None:
                soc_zone[str(z)] = float(soc_val)
        if sc_zone:
            storage_capacities[str(s)] = sc_zone
        if soc_zone:
            initial_soc[str(s)] = soc_zone
    return capacities, storage_capacities, initial_soc


def _collect_mpc_elapsed(tree: dict[str, Any]) -> dict[str, list[float]]:
    """递归收集 snapshot 树中所有 mpc.* 节点的 elapsed_s（按 name 聚合）。

    真实嵌套深度为 3（stage.mpc → mpc.total → mpc.step_lp → mpc.fallback：
    _fallback_dispatch 在 _step_lp 内部调用）——一级查找会漏掉 mpc.fallback，
    此处整体递归，任何深度下的 mpc.* 节点都不丢失。
    """
    out: dict[str, list[float]] = {}
    for name, node in tree.items():
        if name.startswith("mpc."):
            out.setdefault(name, []).append(node["elapsed_s"])
        children = node.get("children", {})
        if children:
            for k, v in _collect_mpc_elapsed(children).items():
                out.setdefault(k, []).extend(v)
    return out


def _zone_count(scenario: str) -> int:
    import json as _json

    p = Path(f"data/derived/{scenario}/scenario.json")
    if not p.exists():
        return 0
    data = _json.loads(p.read_text(encoding="utf-8"))
    return len(data.get("spatial", {}).get("zones", []))


def run_profile(
    scenario: str,
    threads: int = 8,
    with_operation: bool = False,
    with_mpc: bool = False,
    repeat: int = 10,
    timeout: int = 900,
    out: Path | None = None,
) -> dict[str, Any]:
    """执行 profiling 运行并落盘 JSON。

    使用 ``run_full_optimize_pipeline``（自适应策略选择）：
    - ≤8 zones → 标准两阶段（investment LP → operation LP）
    - >8 zones → 级联分解（超图投资层 → 按区运行层 ADMM）
    """
    scenario_path = f"data/derived/{scenario}/scenario.json"
    profiling.reset()
    profiling.enable()
    status = "ok"
    tree: dict[str, Any]
    mpc_entries: dict[str, list[float]] = {}
    try:
        # 使用 run_full_optimize_pipeline（含自适应策略选择 + profiling 埋点）
        from orchestration.core.flows.optimize import run_full_optimize_pipeline

        with profiling.timed("stage.optimize"):
            result = run_full_optimize_pipeline(
                scenario_id=scenario,
                scenario_path=scenario_path,
            )
            status = result.get("status", "ok")

        # 主运行快照
        tree = profiling.snapshot()

        # MPC 循环（可选）
        if with_mpc and status in ("ok", "optimal"):
            for _ in range(repeat):
                profiling.reset()
                profiling.enable()
                with profiling.timed("stage.mpc"):
                    asyncio.run(
                        run_mpc_closed_loop_pipeline(
                            scenario, n_steps=1, mode="lp"
                        )
                    )
                snap = profiling.snapshot()
                for key, values in _collect_mpc_elapsed(snap).items():
                    mpc_entries.setdefault(key, []).extend(values)
            profiling.reset()
            profiling.enable()

        if mpc_entries:
            tree["mpc.p50"] = {
                k: sorted(v)[len(v) // 2] for k, v in mpc_entries.items()
            }
            tree["mpc.p95"] = {
                k: sorted(v)[int(len(v) * 0.95)] for k, v in mpc_entries.items()
            }
    finally:
        profiling.disable()

    payload = {
        "scenario": scenario,
        "scenario_caliber": _zone_count(scenario),
        "threads": threads,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "status": status,
        "tree": tree,
        "meta": {
            "with_operation": with_operation,
            "with_mpc": with_mpc,
            "repeat": repeat if with_mpc else 1,
            "timeout_s": timeout,
        },
    }
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload
