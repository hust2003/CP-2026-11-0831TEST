"""orchestration API 的 Pydantic 请求/响应模型。

合并自 thermanexus/api/schemas.py（camelCase 响应模型，与
``frontend/types/scenario.ts`` 手动同步）与 thermasim/api/schemas.py
（``GenerationParams`` 家族——CitySpec/ZoneSpec/TemporalSpec/EnergySpec/
TechMixSpec，thermasim 数据生成端点契约）。

薄模式层——无业务逻辑；类名与字段保持原样（契约不变）。
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from contracts import ScenarioModel
from contracts.boundary import WeatherProfile

# --- Generic ---

class ErrorResponse(BaseModel):
    """Unified error response for all endpoints."""
    status: str = "error"
    detail: str
    error_code: str


# --- Scenario CRUD ---

class ScenarioMetaResponse(BaseModel):
    """Lightweight scenario listing item."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    id: str
    name: str
    description: str
    base_preset: str
    created: str
    tags: list[str]


class ScenarioCreateResponse(BaseModel):
    """Response after creating a scenario."""
    id: str
    status: str = "ok"


class ScenarioUpdateResponse(BaseModel):
    """Response after updating or deleting a scenario."""
    status: str = "ok"


# --- POST /scenario/compose ---

class ComposeRequest(BaseModel):
    """Request body for POST /scenario/compose.

    Synced with ``frontend/types/scenario.ts ComposeRequest``.
    """
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    city: str
    force: bool = False
    procedural: dict[str, Any] | None = Field(
        default=None,
        description="Procedural city generation config. "
        "When set, generates a synthetic city procedurally (no real GIS data). "
        "Keys: preset (str), overrides (dict). "
        "Preset options: small, medium, large. "
        "Overrides: grid_shape, resolution_m, seed, n_droplets, etc.",
    )


class ComposeQueuedResponse(BaseModel):
    """202 response after queueing a compose job.

    Synced with ``frontend/types/scenario.ts ComposeQueuedResponse``.
    """
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    job_id: str
    status: str          # "queued" | "running" | "completed" | "error"
    city: str


class ComposeStatusResponse(BaseModel):
    """Response body for GET /scenario/compose/{job_id}.

    Synced with ``frontend/types/scenario.ts ComposeStatusResponse``.
    """
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    job_id: str
    city: str
    status: str          # "queued" | "running" | "completed" | "error"
    force: bool = False
    created_at: float
    finished_at: float | None = None
    error: str | None = None
    result: dict[str, Any] | None = None


# --- POST /optimize ---

class CostBreakdown(BaseModel):
    """CAPEX/fuel/electricity/carbon cost decomposition."""
    capex_cny: float
    fuel_cny: float
    electricity_cny: float
    carbon_cny: float
    total_cny: float


class SankeyFlow(BaseModel):
    """One energy-flow edge for the Sankey diagram [MWh]."""
    source: str
    target: str
    value: float


# --- S11: 供热季系统能流（energy_flow 数据契约） ---
# Mirrors ``analysis.energy_flow`` dataclasses（planning.py asdict 直通）——
# 与 frontend/types/scenario.ts EnergyFlowSummary 手动同步。


class EnergyFlowTotalsSchema(BaseModel):
    """供热季总量汇总 [MWh]（S11）。

    Mirrors ``analysis.energy_flow.EnergyFlowTotals``（camelCase wire）。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    source_mwh: float
    demand_mwh: float
    pipe_loss_mwh: float
    substation_loss_mwh: float
    storage_net_mwh: float  # 储净放（Σ放 − Σ充；负 = 净充）
    storage_charge_mwh: float
    storage_discharge_mwh: float
    pump_elec_mwh: float  # 电侧（不参与热守恒）
    residual_mwh: float  # 守恒残差 = 源 − 需求 − 管损 − 换热站损 − 储净充


class EnergyFlowConservationSchema(BaseModel):
    """守恒报告（S11）。

    Mirrors ``analysis.energy_flow.EnergyFlowConservation``（camelCase wire）。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    balanced: bool
    residual_mwh: float


class PipeFlowSummarySchema(BaseModel):
    """单管段供热季能流（S11）——``from``/``to`` 与 NetworkPipe 同款别名。

    Mirrors ``analysis.energy_flow.EnergyFlowSummary.pipes`` 元素。
    显式 ``alias``（非 serialization_alias）：嵌套在 EnergyFlowSummarySchema
    时校验别名即 wire 形式（``from``/``to``），``populate_by_name`` 同时
    接受 core dict 的 ``from_zone``/``to_zone`` 键（planning asdict 直通）。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    from_zone: str = Field(alias="from")
    to_zone: str = Field(alias="to")
    plus_mwh: float
    minus_mwh: float
    loss_mwh: float
    pump_elec_mwh: float


class EnergyFlowSummarySchema(BaseModel):
    """供热季系统能流汇总——S11 能流图数据契约（源/管段/储/需求 + 损失）。

    守恒公式（C2 节点流平衡季节总合）：Σ源出力 = Σ需求送达 + Σ管损 +
    Σ换热站损 + Σ储净充。需求送达含 C7 建筑热动态修正。

    Mirrors ``analysis.energy_flow.EnergyFlowSummary``（asdict 直通）。
    Synced with ``frontend/types/scenario.ts EnergyFlowSummary``.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    sources: dict[str, dict[str, float]]  # {sourceId: {zoneId: MWh}}
    demand: dict[str, float]  # {zoneId: MWh}（含建筑热动态修正）
    pipes: dict[str, PipeFlowSummarySchema]  # {pipeIdx: {...}}
    substation_loss: dict[str, float]  # {zoneId: MWh}
    storage: dict[str, dict[str, float]]  # {storageId: {zoneId: 净放 MWh}}
    totals: EnergyFlowTotalsSchema
    conservation: EnergyFlowConservationSchema


class FinancialMetricsSchema(BaseModel):
    """Financial metrics（S10 T3）——payback/IRR/NPV 汇总。

    Mirrors ``analysis.economics.FinancialMetrics``（camelCase wire）。
    Synced with ``frontend/types/scenario.ts FinancialMetrics``.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    caliber: str  # "incremental" | "full"
    total_investment_cny: float
    annual_net_cny: float
    npv_cny: float
    irr: float | None = None
    payback_years: float | None = None
    discounted_payback_years: float | None = None
    horizon_years: int


class OptimizeResult(BaseModel):
    """Single optimisation run result.

    Synced with ``frontend/types/scenario.ts OptimizeResult``.
    """
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    scenario_id: str
    status: str  # "optimal" | "infeasible" | "timeout" | "error"
    objective: float | None = None
    solver_time_s: float
    capacities: dict[str, dict[str, float]] = Field(default_factory=dict)
    storage_capacities: dict[str, dict[str, float]] = Field(default_factory=dict)
    dispatch: dict[str, dict[str, list[float]]] = Field(default_factory=dict)
    storage_soc: dict[str, dict[str, list[float]]] = Field(default_factory=dict)
    cost_breakdown: CostBreakdown | None = None
    total_emission_tco2: float | None = None
    lcoh_cny_per_mwh: float | None = None
    renewable_share: float | None = None
    # S1 T5（P2-19）：管径 CAPEX / 泵耗年成本单列（PWL 精确值；无管段/无
    # 造价表 → None）——与 frontend/types/scenario.ts OptimizeResult 同步
    pipe_capex_cny: float | None = None
    pump_cost_cny: float | None = None
    # S10 T3：未年化 CAPEX / 分年 OPEX + 全量口径财务指标（SolveResult 直通）
    capex_cny: float | None = None
    opex_annual_cny: float | None = None
    financials: FinancialMetricsSchema | None = None
    dual_values: dict[str, float] | None = None
    slack_report: dict[str, float] | None = None
    # --- chart data (B2: wire LoadDuration / Heatmap / Sankey to real data) ---
    demand: list[list[float]] = Field(default_factory=list)  # [zoneIdx][timestep] MW
    zone_ids: list[str] = Field(default_factory=list)
    timestep_labels: list[str] = Field(default_factory=list)
    flows: list[SankeyFlow] = Field(default_factory=list)  # source -> zone MWh


class OptimizeRequest(BaseModel):
    """Request body for POST /optimize."""
    scenario_id: str
    pareto: bool = False


# --- POST /operation (B1: full-season dispatch validation) ---

class OperationRequest(BaseModel):
    """Request body for POST /operation.

    Runs the full-season dispatch LP with capacities fixed from the
    investment LP, then returns the hourly supply/demand balance.
    """
    scenario_id: str


class OperationResult(BaseModel):
    """Full-season dispatch validation result.

    Demonstrates hourly supply/demand balance over the entire heating
    season (dynamic simulation capability).
    """
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    scenario_id: str
    status: str  # "optimal" | "infeasible" | "timeout" | "error"
    objective: float | None = None
    solver_time_s: float
    season_hours: int = 0
    total_supply_mwh: float = 0.0
    total_demand_mwh: float = 0.0
    max_hourly_balance_mwh: float = 0.0  # max |supply - demand| per hour (losses + storage)
    supply_by_source: dict[str, float] = Field(default_factory=dict)
    demand_by_zone: dict[str, float] = Field(default_factory=dict)
    hourly_balance: list[float] = Field(default_factory=list)  # supply - demand per hour
    demand: list[list[float]] = Field(default_factory=list)  # [zoneIdx][timestep] MW
    zone_ids: list[str] = Field(default_factory=list)
    timestep_labels: list[str] = Field(default_factory=list)
    flows: list[SankeyFlow] = Field(default_factory=list)
    comfort_violation_hours: int = 0
    slack_report: dict[str, float] | None = None
    # S11：供热季系统能流汇总（全季操作 LP 解聚合——能流图数据契约）
    energy_flow: EnergyFlowSummarySchema | None = None
    # S11：成本构成叠加——管径 CAPEX / 泵耗年成本（投资 LP 同管线求解，
    # SolveResult 直通；无造价表/无管段 → None，同 OptimizeResult 语义）
    pipe_capex_cny: float | None = None
    pump_cost_cny: float | None = None


# --- POST /pareto ---

class ParetoPoint(BaseModel):
    """One point on the Pareto front.

    Synced with ``frontend/types/scenario.ts ParetoPoint``.
    """
    cost_cny: float
    emission_tco2: float
    capacities: dict[str, dict[str, float]] = Field(default_factory=dict)
    renewable_share: float
    lcoh_cny_per_mwh: float
    exergy_efficiency: float | None = None
    """Carnot-approximation exergy efficiency η_ex [0, 1].  ``None`` when
    the model has no ``x_out`` / ``source_t_max`` (e.g. infeasible point).
    See ``thermanexus/optimization/pareto.py`` for the proxy formula."""


class ParetoResponse(BaseModel):
    """Response body for POST /pareto."""
    scenario_id: str
    points: list[ParetoPoint]
    n_filtered: int = 0


class ParetoRequest(BaseModel):
    """Request body for POST /pareto."""
    scenario_id: str
    n_points: int = 15


# --- POST /mpc/run ---

class MPCTimestep(BaseModel):
    """Single MPC simulation step record.

    ``soc`` 为站级储热观测——storage_id → SOC [MWh]，无 zone 维度
    （与 ``frontend/types/scenario.ts MPCTimestep.soc`` 同步）。
    """
    t: int
    forecast: dict[str, dict[str, list[float]]] = Field(default_factory=dict)
    executed: dict[str, dict[str, float]] = Field(default_factory=dict)
    indoor_temp: dict[str, float] = Field(default_factory=dict)
    soc: dict[str, float] = Field(default_factory=dict)


class MPCMetrics(BaseModel):
    """Aggregate MPC simulation metrics."""
    total_cost_cny: float
    total_emission_tco2: float
    comfort_violation_count: int
    regret_pct: float


class MPCLog(BaseModel):
    """MPC closed-loop simulation log.

    Synced with ``frontend/types/scenario.ts MPCLog``.
    """
    scenario_id: str
    mode: Literal["lp", "nn"]
    timesteps: list[MPCTimestep]
    metrics: MPCMetrics


class MPCRequest(BaseModel):
    """Request body for POST /mpc/run."""
    scenario_id: str
    n_steps: int = 168
    mode: Literal["lp", "nn"] = "lp"
    simulation: Literal["internal", "thermasim"] = "internal"


# --- POST /llm/chat ---

class LLMMessage(BaseModel):
    """A single chat message."""
    role: Literal["user", "assistant", "system", "tool"]
    content: str
    tool_call_id: str | None = None
    name: str | None = None


class LLMRequest(BaseModel):
    """Request body for POST /llm/chat."""
    messages: list[LLMMessage]
    model: str = "claude-sonnet-4-6"
    scenario_id: str | None = None


class LLMResponse(BaseModel):
    """Response body for POST /llm/chat."""
    reply: str
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    finish_reason: str = "stop"


# ── Network topology ────────────────────────────────────────

class NetworkNode(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    id: str
    lon: float | None = None
    lat: float | None = None
    type: str = "junction"  # "source" | "demand" | "junction"


class NetworkPipe(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    from_zone: str = Field(serialization_alias="from")
    to_zone: str = Field(serialization_alias="to")
    length_m: float
    diameter_mm: float
    path: list[list[float]] = Field(default_factory=list)  # [[lon, lat], ...] polyline
    level: str = "primary"  # "primary" (inter-zone) or "secondary" (intra-zone)


class NetworkSource(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    id: str
    lon: float | None = None
    lat: float | None = None
    capacity_mw: float = 0.0
    type: str = ""


class NetworkStorage(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    id: str
    lon: float | None = None
    lat: float | None = None
    capacity_mwh: float = 0.0


class NetworkZone(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    id: str
    polygon: list[list[float]] = Field(default_factory=list)  # [[lon, lat], ...] ring
    demand_mw: float = 0.0


class NetworkResult(BaseModel):
    """Network topology + geometry for map visualization.

    Geometry fields are optional so the endpoint degrades gracefully
    (frontend "Tier C") when a scenario has topology but no coordinates:
    ``path``/``polygon``/``lon``/``lat`` are simply absent rather than
    forcing the route to fail.  Pipes always come from the scenario JSON;
    geometry is best-effort from the composed gpkg, if present.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    scenario_id: str
    nodes: list[NetworkNode] = Field(default_factory=list)
    pipes: list[NetworkPipe]
    heat_sources: list[NetworkSource] = Field(default_factory=list)
    storage: list[NetworkStorage] = Field(default_factory=list)
    zones: list[NetworkZone] = Field(default_factory=list)


# ── Hydraulic check ─────────────────────────────────────────

class PipeFlowResult(BaseModel):
    """Per-pipe hydraulic check result.

    ``from_zone`` / ``to_zone`` serialize as ``from`` / ``to`` to match
    the frontend contract (``NetworkPipe`` uses the same alias).
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    from_zone: str = Field(serialization_alias="from")
    to_zone: str = Field(serialization_alias="to")
    flow_mw: float
    velocity_m_s: float
    pressure_drop_bar: float
    outlet_temp_c: float
    heat_loss_kw: float
    diameter_mm: float
    is_violating: bool
    violation_type: str | None = None
    suggestion: str = ""


class HydraulicResult(BaseModel):
    """Full hydraulic feasibility report for a solved investment LP.

    S1 T6 验证层一次后验：红绿（``is_feasible`` / 每管 ``is_violating``）
    + 压降/泵耗/流速报告（summary 字段直接透传
    ``physics.network.HydraulicCheckReport``）。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    scenario_id: str
    pipes: list[PipeFlowResult]
    critical_path: list[str]
    total_pump_power_kw: float
    is_feasible: bool
    # ── 报告 summary（S1 T6）──
    required_pump_head_bar: float
    max_velocity_m_s: float
    # 观测值（report 透传）——与 HydraulicInput.min_node_pressure_bar（阈值）
    # 同名不同义，API 侧以 _observed_bar 后缀区分（审阅收尾 M8）
    min_node_pressure_observed_bar: float
    total_heat_loss_kw: float
    min_return_temp_c: float
    iterations: int
    # 收敛残差（审查 2026-08-08 §2.2 口径修复）：residual 为归一化判据
    # （相对流量尺度、无量纲）；residual_kg_s 为原始流量修正（绝对 kg/s）
    residual: float
    residual_kg_s: float
    # 口径注记（包络/快照语义、velocity_low info 级解释、节点失衡警告）
    notes: list[str]


class HydraulicRequest(BaseModel):
    """Request body for POST /hydraulic."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    scenario_id: str


class HydraulicStreamRequest(BaseModel):
    """Request body for POST /hydraulic/stream (single-frame NDJSON).

    S1 T6（spec P1-2）：反馈环降级——**单帧一次后验，无迭代帧**；
    ``max_iterations`` 已移除。``solver_timeout_s`` 覆盖单次投资 LP
    求解——定径不动点（SLP）virtual-small 实测 ~41s（精确 SOS2 MIP
    在 HiGHS 上不可行，见 solver.py::_solve_pipe_cost_fixed_point），
    60s 为单帧求解的合理上限（120s 为多帧迭代的过渡值，随反馈环删除
    一并收敛）。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    scenario_id: str
    solver_timeout_s: int = 60
    # None → 逐管 v_max_dual_index（与 LP vel_cap 同源，审查 F9）；显式值 → 覆盖
    velocity_limit_m_s: float | None = None


# --- POST /validate (LP vs simulation comparison) ---


class HourlyComparison(BaseModel):
    """Single-timestep LP vs simulation dispatch comparison."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    time: int
    lp_dispatch: dict[str, float] = Field(default_factory=dict)
    sim_dispatch: dict[str, float] = Field(default_factory=dict)
    indoor_temp: dict[str, float] = Field(default_factory=dict)
    supply_temp: float = 0.0
    return_temp: float = 0.0


class ZoneComfort(BaseModel):
    """Comfort statistics for a single zone."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    violation_hours: int = 0
    min_temp: float = 0.0
    max_temp: float = 0.0


class ComfortSummary(BaseModel):
    """Aggregate comfort statistics across all zones."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    total_hours: int = 0
    violation_hours: int = 0
    max_overshoot_c: float = 0.0
    zones: dict[str, ZoneComfort] = Field(default_factory=dict)


class StressTestResult(BaseModel):
    """Stress test outcome (device failure injection)."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    scenario: str = ""
    survived: bool = True
    failure_time: float | None = None
    recovery_time: float | None = None
    critical_device: str | None = None


class ZoneOversupply(BaseModel):
    """单分区过供热/欠供热定位指标（后验校验带）。

    ``first_violation_h`` / ``last_violation_h`` 为该分区首个/最末越限小时
    （0-indexed，带内为 ``None``）——校验失败时的定位信息（哪 zone 何时段）。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    oversupply_hours: int = 0
    undersupply_hours: int = 0
    max_overshoot_c: float = 0.0
    max_undershoot_c: float = 0.0
    first_violation_h: int | None = None
    last_violation_h: int | None = None


class OversupplyCheck(BaseModel):
    """过供热/欠供热校验段——/validate 闭环结果的后验验收。

    校验带 ``[t_lower, t_upper]``（默认 18–24°C）是**后验校验带**，与 LP
    舒适约束 C7（``ComfortConfig`` 默认 [18, 22]°C）是两套语义，不混用。

    超限占比（= 1 − ``in_band_ratio``）> ``threshold``（默认 10%）时
    ``exceeds_threshold`` 为 True——仅报告定位信息（哪 zone 何时段，见
    ``zones``），**不自动改调度**（S5 设计决策）。

    Synced with ``frontend/types/scenario.ts OversupplyCheck``.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    t_upper: float = 24.0
    t_lower: float = 18.0
    total_hours: int = 0
    oversupply_hours: int = 0
    undersupply_hours: int = 0
    in_band_ratio: float = 1.0
    max_overshoot_c: float = 0.0
    max_undershoot_c: float = 0.0
    threshold: float = 0.1
    exceeds_threshold: bool = False
    zones: dict[str, ZoneOversupply] = Field(default_factory=dict)


class ValidationResult(BaseModel):
    """LP vs simulation comparison result.

    Synced with ``frontend/types/scenario.ts ValidationResult``.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    scenario_id: str
    hourly: list[HourlyComparison] = Field(default_factory=list)
    comfort: ComfortSummary = Field(default_factory=ComfortSummary)
    stress_test_result: StressTestResult | None = None
    oversupply_check: OversupplyCheck | None = None
    # I-1（2026-08-08）：op LP infeasible 不再静默回退（B3 诊断根因）——
    # status + diagnosis + baseline 空壳键；成功路径 baseline="operation"
    status: str = "ok"  # "ok" | "optimal" | "infeasible" | "timeout" | "error"
    diagnosis: dict[str, Any] | None = None
    baseline: str | None = None  # "operation"（op LP 基线）| None（infeasible）


class ValidateRequest(BaseModel):
    """Request body for POST /validate.

    Runs the investment LP, then the operation LP to get the LP baseline,
    generates a synthetic simulation (LP + noise) for comparison, and
    computes comfort metrics over the comparison window.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    scenario_id: str
    window_hours: int = 168
    random_seed: int | None = Field(
        default=None,
        description=(
            "闭环引擎随机种子（B4 2026-08-08）——气象随机游走/传感器噪声路径"
            "的确定化种子；None → 42（S5 review 默认）。跨 seed 平均给出口径"
            "稳定估计。"
        ),
    )


# --- POST /api/compare (three-route comparison) ---


class CompareRequest(BaseModel):
    """Request body for POST /api/compare.

    Runs the three-route comparison LP (large_network / district / distributed)
    and returns cost-emission coordinates plus the Pareto front.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    scenario_id: str
    routes: list[str] | None = Field(default=None)
    solver_timeout_s: int = 600


class RouteResultSchema(BaseModel):
    """Single route result in the comparison report."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    route_type: str = Field(alias="routeType")
    status: str
    total_cost_cny: float = Field(alias="totalCostCNY")
    total_emission_tco2: float = Field(alias="totalEmissionTCO2")
    solve_time_s: float = Field(alias="solveTimeS")
    reuse_score: float = Field(alias="reuseScore", default=0.0)
    """利旧综合分 [0,1]——路线对比第三轴（reuse.py composite）。"""

    reuse_breakdown: dict[str, float] | None = Field(
        alias="reuseBreakdown", default=None
    )
    """四维分项 spatial/temporal/temperature/economic；阶段 1 失败时为 null。"""


class CompareResponse(BaseModel):
    """Response body for POST /api/compare."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    scenario_id: str = Field(alias="scenarioId")
    routes: list[RouteResultSchema]
    pareto_front: list[RouteResultSchema] = Field(alias="paretoFront")


# --- POST /api/diagnostics ---


class DiagnosticsRequest(BaseModel):
    """Request body for POST /api/diagnostics.

    Runs the investment LP, then diagnoses the dispatch result for
    constraint violations, source utilization, and anomalies.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    scenario_id: str


class ConstraintViolationSchema(BaseModel):
    """Single constraint violation record."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    constraint_name: str = Field(alias="constraintName")
    timestep: int | None = None
    zone: str | None = None
    severity: float


class AnomalySchema(BaseModel):
    """Detected anomaly in dispatch results."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    device_type: str = Field(alias="deviceType")
    device_id: str = Field(alias="deviceId")
    anomaly_type: str = Field(alias="anomalyType")
    description: str
    severity: float


class DiagnosticsResponse(BaseModel):
    """Response body for POST /api/diagnostics."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    scenario_id: str = Field(alias="scenarioId")
    constraint_violations: list[ConstraintViolationSchema] = Field(
        alias="constraintViolations"
    )
    source_utilization: dict[str, float] = Field(alias="sourceUtilization")
    network_efficiency: float = Field(alias="networkEfficiency")
    anomalies: list[AnomalySchema]


# --- POST /sensitivity ---


class SensitivityRequest(BaseModel):
    """Request body for POST /sensitivity.

    ``param`` is a dot-separated path into the scenario JSON (e.g.
    ``economic.discount_rate``); ``values`` are the sweep points.

    Synced with ``frontend/types/scenario.ts SensitivityRequest``.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    scenario_id: str
    param: str
    values: list[float]


class SensitivityPoint(BaseModel):
    """One sweep point — cost/emission/financials for a parameter value.

    Synced with ``frontend/types/scenario.ts SensitivityPoint``.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    value: float
    cost_cny: float
    emission_tco2: float
    status: str  # "optimal" | "infeasible" | "timeout" | "error"
    # S10 T3：逐点全量口径财务指标（NPV/IRR/回收期——评分 3 敏感性表）
    financials: FinancialMetricsSchema | None = None


class SensitivityResponse(BaseModel):
    """Response body for POST /sensitivity.

    Synced with ``frontend/types/scenario.ts SensitivityResponse``.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    param: str
    values: list[float]
    results: list[SensitivityPoint]


# --- POST /analysis/financials（S10 T3）---


class FinancialAnalysisRequest(BaseModel):
    """Request body for POST /analysis/financials.

    改造增量口径：显式传 ``baseline_scenario_id`` 或留空自动解析
    ``{city}-legacy-001`` 兄弟场景；无基线（新建场景）→ 全量 NPV 口径。
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    scenario_id: str
    baseline_scenario_id: str | None = None
    discount_rate: float | None = None
    # S10 审查：边界校验——0/负数会 500，超大值致 IRR 二分下溢
    horizon_years: int = Field(default=30, ge=1, le=200)


class FinancialAnalysisResponse(BaseModel):
    """Response body for POST /analysis/financials.

    Synced with ``frontend/types/scenario.ts FinancialAnalysisResponse``.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    scenario_id: str
    baseline_scenario_id: str | None = None
    caliber: str  # "incremental" | "full" | "unavailable" | "error"
    discount_rate: float | None = None
    horizon_years: int
    finance: dict[str, float | None] | None = None
    baseline_finance: dict[str, float | None] | None = None
    financials: FinancialMetricsSchema | None = None
    diagnosis: dict[str, Any] | None = None
    note: str | None = None


# --- POST /scenario/forge ---


class ForgeRequest(BaseModel):
    """Request body for POST /scenario/forge.

    Not part of the frontend scenario.ts contract yet.
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    city: str = Field(description="City name matching composer output directory")
    builder: Literal["single", "multi"] = Field(
        default="single", description="Scenario builder: single-zone or multi-zone"
    )


class ForgeResponse(BaseModel):
    """Editable scenario draft generated from composer output.

    Not persisted — the caller saves via ``POST /scenario``.  The nested
    ``scenario`` keeps ScenarioModel's native snake_case (identical to the
    on-disk scenario.json shape, so the draft is directly POST-able).
    """

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    scenario_id: str = Field(description="Suggested scenario id (meta.id)")
    scenario: ScenarioModel = Field(description="Editable scenario draft")


# --- POST /scenario/generate (thermasim 数据生成参数, 原 thermasim/api/schemas.py) ---


class CitySpec(BaseModel):
    """City location specification."""

    name: str = Field(default="Beijing", description="City name (display label)")
    lat: float = Field(default=39.9, ge=-90, le=90, description="Latitude in decimal degrees")
    lng: float = Field(default=116.4, ge=-180, le=180, description="Longitude in decimal degrees")

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class ZoneSpec(BaseModel):
    """Single zone specification with building mix and population density."""

    name: str = Field(description="Zone display name")
    building_mix: dict[str, float] = Field(
        default_factory=dict,
        description="Mapping from archetype name to proportional weight",
    )
    population_density: float = Field(default=0.0, ge=0.0, description="Population density index")

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    def to_pipeline_dict(self, index: int, city_name: str) -> dict[str, Any]:
        """Convert to the dict shape expected by the generation pipeline.

        Auto-derives a zone ``id`` from the zone name.
        """
        slug = re.sub(r"[^a-z0-9]+", "_", self.name.strip().lower()).strip("_")
        default_id = f"zone_{slug}" if slug else f"zone_{index}"
        return {
            "id": default_id,
            "name": self.name,
            "building_mix": self.building_mix,
        }


class TemporalSpec(BaseModel):
    """Temporal configuration for the heating season."""

    heating_season_start: str = Field(
        default="11-01",
        pattern=r"^\d{2}-\d{2}$",
        description="Heating season start date (MM-DD)",
    )
    heating_season_end: str = Field(
        default="03-31",
        pattern=r"^\d{2}-\d{2}$",
        description="Heating season end date (MM-DD)",
    )
    time_resolution_h: int = Field(
        default=1, ge=1, le=24, description="Time resolution in hours"
    )

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    def to_pipeline_dict(self) -> dict[str, Any]:
        """Convert to the nested dict shape expected by the generation pipeline."""
        return {
            "heating_season": {
                "start": self.heating_season_start,
                "end": self.heating_season_end,
            },
            "time_resolution_h": self.time_resolution_h,
        }


class EnergySpec(BaseModel):
    """Economic and energy price parameters."""

    carbon_price: float = Field(default=0.0, ge=0.0, description="Carbon price [CNY/tCO2]")
    electricity_price: float = Field(
        default=650.0, ge=0.0, description="Base electricity price [CNY/MWh]"
    )
    fuel_prices: dict[str, float] = Field(
        default_factory=dict,
        description="Fuel prices keyed by fuel type (e.g. natural_gas_CNY_per_MWh)",
    )

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    def to_pipeline_dict(self) -> dict[str, Any]:
        """Convert to the ``economic`` dict shape expected by the pipeline."""
        return {
            "fuel_prices": self.fuel_prices,
            "electricity_price_CNY_per_MWh": self.electricity_price,
            "carbon_price_CNY_per_tCO2": self.carbon_price,
        }


class TechMixSpec(BaseModel):
    """Technology mix specification."""

    source_types: list[str] = Field(
        default_factory=list, description="Heat source technology keys"
    )
    storage_types: list[str] = Field(
        default_factory=list, description="Storage technology keys"
    )

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class GenerationParams(BaseModel):
    """Request body for ``POST /scenario/generate``.

    All fields have sensible defaults so a minimal ``{}`` payload produces
    a valid three-zone scenario in northern China.
    """

    city: CitySpec = Field(default_factory=CitySpec, description="City location")
    zones: list[ZoneSpec] = Field(
        default_factory=list, description="Zone specifications"
    )
    temporal: TemporalSpec = Field(
        default_factory=TemporalSpec, description="Heating season temporal config"
    )
    energy: EnergySpec = Field(
        default_factory=EnergySpec, description="Economic and energy price params"
    )
    tech_mix: TechMixSpec = Field(
        default_factory=TechMixSpec, description="Technology mix"
    )
    network_pipe_density: float = Field(
        default=1.0, gt=0.0, description="Delaunay edge-length multiplier for pipe filtering"
    )
    random_seed: int | None = Field(
        default=None, description="Random seed for reproducibility"
    )

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    def to_pipeline_dict(self) -> dict[str, Any]:
        """Convert to the flat dict shape expected by ``run_generation_pipeline``.

        Maps API-friendly field names (``energy``, ``temporal.heating_season_start``)
        to pipeline-internal keys (``economic``, ``temporal.heating_season.start``).
        """
        city_dict = self.city.model_dump()
        zone_specs = [
            z.to_pipeline_dict(i, self.city.name) for i, z in enumerate(self.zones)
        ]
        return {
            "city": city_dict,
            "zones": zone_specs,
            "temporal": self.temporal.to_pipeline_dict(),
            "economic": self.energy.to_pipeline_dict(),
            "tech_mix": self.tech_mix.model_dump(),
            "network_pipe_density": self.network_pipe_density,
            "random_seed": self.random_seed,
            "seed": self.random_seed,
        }


# --- POST /simulate/init（原 thermasim/api/server.py 请求体） ---


class SimulateInitRequest(BaseModel):
    """Request body for ``POST /simulate/init``.

    新主路径：提供 ``city`` 从 composer 产出（建筑 + 天气）+ thermanexus
    设计（derived）组装 ``SimSpec``。``scenario_id`` 此时表示 derived 子目录名
    （可选，缺省用默认设计）。

    旧路径（deprecated）：不提供 ``city`` 时，``scenario_id`` 表示
    ``data/composed/{scenario_id}.json`` 的场景 JSON 文件（保留兼容）。
    """

    weather: WeatherProfile
    dt_min: int = Field(default=5, gt=0, description="Simulation time step in minutes")
    city: str | None = Field(
        default=None,
        description="City name — assemble SimSpec from composed + derived",
    )
    scenario_id: str | None = Field(
        default=None,
        description=(
            "With ``city``: derived subdirectory name (data/derived/{id}/). "
            "Without ``city`` (deprecated): scenario JSON file id (data/composed/{id}.json)"
        ),
    )
    random_seed: int | None = Field(
        default=None, description="Random seed for reproducibility"
    )

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
