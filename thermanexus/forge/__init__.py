"""离散决策引擎（MILP / 启发式 / 规则 / GIS）。

从城市空间数据生成场景 JSON。所有模块均可独立调用——数据通过
编排层在模块间流转，而非通过 forge 内部 import。

公共 API——请从此处而非子模块直接导入：
    - CandEdge, generate_candidate_pipes
    - select_topology_steiner
    - HeatSourceCandidate, SelectedSite, select_heat_source_sites
    - BuildingCluster, RootCandidate, suggest_substation_location
    - StorageFeasibilityReport, check_storage_feasibility
    - ZonePartitioningSuggestion, suggest_zone_partitioning, density_coefficient
    - ParadigmLabel, classify_zone, classify_all_zones
    - pipe_investment_cost, decide_pipe_investment
    - enumerate_pipe_diameters, size_pipe_diameter_mm, pipe_cost_CNY_per_m
    - SurrogateMLP, SecondaryChromosome, train_surrogate, predict
    - build_and_train_surrogate, evaluate_with_calibration
    - HomogeneityReport, AggregationAuditReport, LeidenReport
    - audit_homogeneity, audit_aggregation_error, cross_validate_leiden
"""

from thermanexus.forge.classification import (
    ParadigmLabel,
    classify_all_zones,
    classify_zone,
)
from thermanexus.forge.diagnostics import (
    AggregationAuditReport,
    HomogeneityReport,
    LeidenReport,
    audit_aggregation_error,
    audit_homogeneity,
    cross_validate_leiden,
)
from thermanexus.forge.pipe_cost import pipe_cost_CNY_per_m
from thermanexus.forge.pipe_diameter import size_pipe_diameter_mm
from thermanexus.forge.pipe_investment import (
    decide_pipe_investment,
    pipe_investment_cost,
)
from thermanexus.forge.pipe_sizing import enumerate_pipe_diameters
from thermanexus.forge.scenario_builder import (
    MultiZoneBuilder,
    ScenarioBuilder,
    SingleZoneBuilder,
    backfill_pipe_delta_p_pa,
    build_scenario_from_composer,
)
from thermanexus.forge.siting_source import (
    HeatSourceCandidate,
    SelectedSite,
    select_heat_source_sites,
)
from thermanexus.forge.siting_storage import (
    StorageFeasibilityReport,
    check_storage_feasibility,
)
from thermanexus.forge.siting_substation import (
    BuildingCluster,
    RootCandidate,
    suggest_substation_location,
)
from thermanexus.forge.spatial_clustering import (
    ZonePartitioningSuggestion,
    density_coefficient,
    suggest_zone_partitioning,
)
from thermanexus.forge.surrogate_mlp import (
    SurrogateMLP,
    build_and_train_surrogate,
    evaluate_with_calibration,
    predict,
    train_surrogate,
)
from thermanexus.forge.topology_candidate import (
    CandEdge,
    generate_candidate_pipes,
)
from thermanexus.forge.topology_steiner import select_topology_steiner

__all__ = [
    # topology_candidate
    "CandEdge",
    "generate_candidate_pipes",
    # topology_steiner
    "select_topology_steiner",
    # siting_source
    "HeatSourceCandidate",
    "SelectedSite",
    "select_heat_source_sites",
    # siting_substation
    "BuildingCluster",
    "RootCandidate",
    "suggest_substation_location",
    # siting_storage
    "StorageFeasibilityReport",
    "check_storage_feasibility",
    # spatial_clustering
    "ZonePartitioningSuggestion",
    "suggest_zone_partitioning",
    "density_coefficient",
    # classification
    "ParadigmLabel",
    "classify_zone",
    "classify_all_zones",
    # pipe_investment
    "pipe_investment_cost",
    "decide_pipe_investment",
    # pipe_sizing
    "enumerate_pipe_diameters",
    # surrogate_mlp
    "SurrogateMLP",
    "train_surrogate",
    "predict",
    "build_and_train_surrogate",
    "evaluate_with_calibration",
    # pipe_cost
    "pipe_cost_CNY_per_m",
    # pipe_diameter
    "size_pipe_diameter_mm",
    # scenario_builder
    "MultiZoneBuilder",
    "ScenarioBuilder",
    "SingleZoneBuilder",
    "backfill_pipe_delta_p_pa",
    "build_scenario_from_composer",
    # diagnostics
    "HomogeneityReport",
    "AggregationAuditReport",
    "LeidenReport",
    "audit_homogeneity",
    "audit_aggregation_error",
    "cross_validate_leiden",
]
