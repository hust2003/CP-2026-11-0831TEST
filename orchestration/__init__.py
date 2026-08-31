"""orchestration — 顶级编排层：决策流程编排 + 唯一后端服务。

core/ 零 HTTP（装配、闭环、pipeline、诊断）；api/ 薄 HTTP 壳。
依赖 thermanexus + thermasim + contracts（进程内组合）。
spec：docs/superpowers/specs/2026-08-06-orchestration-top-level-design.md
"""

from orchestration.core.assemble import (
    ClosedLoopInputs,
    assemble_closed_loop_inputs,
    ensure_derived,
    load_techno_economic,
    materialize_derived,
    shifted_weather_profile,
)
from orchestration.core.closed_loop import (
    ClosedLoopResult,
    SimulatorBackend,
    run_mpc_closed_loop,
)

__all__ = [
    "ClosedLoopInputs",
    "ClosedLoopResult",
    "SimulatorBackend",
    "assemble_closed_loop_inputs",
    "ensure_derived",
    "load_techno_economic",
    "materialize_derived",
    "run_mpc_closed_loop",
    "shifted_weather_profile",
]
