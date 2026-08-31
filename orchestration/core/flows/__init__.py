"""orchestration.core.flows — 按域拆分的流程函数子包。

实现从 ``orchestration.core.planning`` 按域迁移而来。各子模块：

- ``_shared`` —— 跨模块共享的常量、类型与 helper
- ``optimize`` —— 投资优化流程（run_full_optimize_pipeline）
- ``operation`` —— 运行 LP 流程（run_operation_pipeline）
- ``sensitivity`` —— 敏感性扫描（run_sensitivity_sweep）
- ``analysis`` —— 财务分析（run_financial_analysis_pipeline）
- ``pareto`` —— Pareto 计算（run_pareto_pipeline）
- ``mpc`` —— MPC 闭环（run_mpc_closed_loop_pipeline）
- ``simulation`` —— 全季节仿真（run_full_season_simulation_pipeline）
"""

from orchestration.core.flows._shared import *  # noqa: F401,F403,F405
from orchestration.core.flows.analysis import *  # noqa: F401,F403,F405
from orchestration.core.flows.mpc import *  # noqa: F401,F403,F405
from orchestration.core.flows.operation import *  # noqa: F401,F403,F405
from orchestration.core.flows.optimize import *  # noqa: F401,F403,F405
from orchestration.core.flows.pareto import *  # noqa: F401,F403,F405
from orchestration.core.flows.sensitivity import *  # noqa: F401,F403,F405
from orchestration.core.flows.simulation import *  # noqa: F401,F403,F405

__all__ = [  # noqa: F405
    # TypedDict 结果类型
    "OptimizePipelineResult",
    "FullSeasonResult",
    # optimize
    "run_full_optimize_pipeline",
    "_build_result_dict",
    "_full_financials_dict",
    # operation
    "run_operation_pipeline",
    # sensitivity
    "run_sensitivity_sweep",
    "_set_dotted",
    "_build_solve_fn",
    # analysis
    "run_financial_analysis_pipeline",
    "_legacy_baseline_id",
    # pareto
    "run_pareto_pipeline",
    # mpc
    "run_mpc_closed_loop_pipeline",
    "_nn_stage_timing_summary",
    # simulation
    "run_full_season_simulation_pipeline",
    "_map_dispatch_to_control_commands",
    # shared helpers (private)
    "_RENEWABLE_TECH_PREFIXES",
    "_SLACK_KEY_HINT_MAP",
    "_infer_conflict_hints",
    "_detect_renewable_source_ids",
    "_estimate_total_emissions",
    "_to_sankey_flows",
    "_extract_investment_outputs",
    "_mpc_windows",
    "_ensure_derived_with_solve",
    "scenario_path",
]
