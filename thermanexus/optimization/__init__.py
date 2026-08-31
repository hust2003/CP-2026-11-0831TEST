"""线性规划优化引擎。

公共 API——请从此处而非子模块直接导入。
"""

from thermanexus.optimization._base_model import _build_base_model
from thermanexus.optimization.benchmarks import compute_gap, run_persistence_benchmark
from thermanexus.optimization.investment import build_investment_model
from thermanexus.optimization.operation import build_operation_model
from thermanexus.optimization.pareto import filter_pareto_set, run_epsilon_constraint
from thermanexus.optimization.reuse import ReuseReport, compute_reuse_report
from thermanexus.optimization.route_compare import (
    RouteComparisonReport,
    available_routes,
    compare_routes,
    get_route_constraints,
)
from thermanexus.optimization.benders_decomposition import (
    BendersConfig,
    BendersResult,
    solve_benders_decomposition,
)
from thermanexus.optimization.column_generation import (
    ColumnCandidate,
    ColumnGenerationConfig,
    ColumnGenerationResult,
    solve_column_generation,
)
from thermanexus.optimization.coupling import (
    BCDConfig,
    BCDIteration,
    BCDResult,
    solve_bcd,
)
from thermanexus.optimization.hypergraph import (
    CouplingVariable,
    HypergraphModel,
    LayerConfig,
    build_hypergraph_model,
    compute_coupling_violation,
)
from thermanexus.optimization.solver import (
    DispatchResult,
    SolveResult,
    extract_dispatch,
    invested_pipe_diameters_mm,
    invested_pipe_peak_flow_mw,
    solve,
)
from thermanexus.optimization.warmstart_mlp import (
    MLPWeights,
    SimpleMLP,
    WarmStartPrediction,
    apply_warmstart_to_hypergraph,
    extract_demand_features,
    generate_warmstart_training_data,
    predict_initial_solution,
    train_warmstart_mlp,
)

__all__ = [
    "BCDConfig",
    "BCDIteration",
    "BCDResult",
    "BendersConfig",
    "BendersResult",
    "ColumnCandidate",
    "ColumnGenerationConfig",
    "ColumnGenerationResult",
    "CouplingVariable",
    "DispatchResult",
    "HypergraphModel",
    "LayerConfig",
    "MLPWeights",
    "ReuseReport",
    "RouteComparisonReport",
    "SimpleMLP",
    "SolveResult",
    "WarmStartPrediction",
    "_build_base_model",
    "apply_warmstart_to_hypergraph",
    "available_routes",
    "build_hypergraph_model",
    "build_investment_model",
    "build_operation_model",
    "compare_routes",
    "compute_coupling_violation",
    "compute_gap",
    "compute_reuse_report",
    "extract_demand_features",
    "extract_dispatch",
    "filter_pareto_set",
    "generate_warmstart_training_data",
    "get_route_constraints",
    "invested_pipe_diameters_mm",
    "invested_pipe_peak_flow_mw",
    "predict_initial_solution",
    "run_epsilon_constraint",
    "run_persistence_benchmark",
    "solve",
    "solve_bcd",
    "solve_benders_decomposition",
    "solve_column_generation",
    "train_warmstart_mlp",
]
