/** TypeScript type definitions mirroring ``orchestration/api/schemas.py``.

Naming convention: Pydantic ``snake_case`` → TypeScript ``camelCase``.
Optional/nullable fields use ``?:`` (Pydantic defaults) or ``| null`` (Pydantic ``None``).

Synchronisation contract — change ``schemas.py`` first, then mirror here:
- Structural change (new field, renamed field, type change)
- ``tsc --noEmit`` must pass with zero errors after sync
*/

// ============================================================================
// 1. Primitive types — mirrors models.py §1
// ============================================================================

/** Techno-economic parameters for a single heat source technology. Mirrors ``SourceParams``. */
export interface SourceParams {
    name: string;
    grade: "high" | "medium" | "low";
    sourceType: "existing" | "new" | "must_run";
    capexCnyPerKw: number;
    opexFixedCnyPerKwYear: number;
    opexVariableCnyPerMwh: number;
    lifetimeYears: number;
    efficiency: number;
    rampRatePctPerH: number;
    minLoadPct: number;
    maxLoadMw: number;
    fuelType: string | null;
    emissionFactorTco2PerMwh: number;
    biomassAnnualMwh: number | null;
    biomassMonthlyAvailability: number[] | null;
    decaySchedule: number[] | null;
    /** Back-pressure power-to-heat ratio for CHP (convex-hull coupling); null = physics default (0.20 coal / 0.60 gas). */
    powerToHeatRatio: number | null;
    /** Distance to the existing network [m]; 0 = local, no extension needed (reuse spatial dimension). */
    distanceToNetworkM: number;
    /** Weather-constrained source flag; true for availability-limited sources (solar/wind/industrial waste heat). */
    intermittent: boolean;
}

/** Spatial siting constraints for one zone. Mirrors ``SitingConstraints``. */
export interface SitingConstraints {
    solarMaxMw: number;
    waterSourceAvailable: boolean;
    wasteHeatMaxMw: number;
    aquiferAvailable: boolean;
    boreholeAvailable: boolean;
}

/** Fuel prices in CNY/MWh LHV. Mirrors ``FuelPrices``. */
export interface FuelPrices {
    naturalGasCNYPerMWh: number;
    biomassCNYPerMWh: number;
    coalCNYPerMWh: number;
}

// ============================================================================
// 2. Scenario composition types — mirrors models.py §2
// ============================================================================

/** Scenario identification metadata. Mirrors ``ScenarioMeta``. */
export interface ScenarioMeta {
    id: string;
    name: string;
    description: string;
    basePreset: string;
    created: string;
    tags: string[];
    /** Urban scenario classification: retrofit (北方大城市), consolidation (北方小县城), greenfield (南方新兴城市). */
    cityType: "retrofit" | "consolidation" | "greenfield";
}

/** Reference to a building archetype within a zone. Mirrors ``BuildingArchetypeRef``. */
export interface BuildingArchetypeRef {
    type: string;
    count: number;
    totalFloorAreaM2: number;
}

/** Single spatial zone configuration. Mirrors ``ZoneConfig``. */
export interface ZoneConfig {
    id: string;
    name: string;
    buildingArchetypes: BuildingArchetypeRef[];
    siting: SitingConstraints;
    existingSources: Record<string, number>;
}

/** A single pipe segment in the primary network topology. Mirrors ``PipeDef``. */
export interface PipeDef {
    fromZone: string;
    toZone: string;
    lengthM: number;
    diameterMm: number;
    isExisting: boolean;
    /** Design pressure drop [Pa]; null = not backfilled (runtime falls back to initial diameter). */
    deltaP?: number | null;
    /** Network level: "primary" (inter-zone trunk) or "secondary" (intra-zone distribution). Default "primary". */
    level?: "primary" | "secondary";
    /** Per-pipe polyline coordinates [[lon, lat], ...]. Optional — absent for pipes without geometry. */
    path?: [number, number][];
}

/** Primary district heating network topology. Mirrors ``NetworkConfig``. */
export interface NetworkConfig {
    pipes: PipeDef[];
    pumpMaxHeadM: number;
    pumpEfficiency: number;
    /** Primary network replacement cost [CNY/m]; null = no data (green baseline rebuild + economic reuse rate). */
    pipeReplacementCostCnyPerM: number | null;
    /** Pipe economic lifetime [yr]; used for annualising extension CAPEX (pipes differ from source lifetimes). */
    pipeLifetimeYears: number;
}

/** A single existing pipe segment in the legacy network. Mirrors ``LegacyPipeDef``. */
export interface LegacyPipeDef {
    fromZone: string;
    toZone: string;
    lengthM: number;
    diameterMm: number;
    maxCapacityMw: number;
}

/** Existing legacy network description — for reuse matching. Mirrors ``LegacyNetworkConfig``. */
export interface LegacyNetworkConfig {
    pipes: LegacyPipeDef[];
    maxHeatTransferMw: number;
    supplyTempC: number;
    isLooped: boolean;
    /** Network extension cost unit price [CNY/(MW·m)]; null = extension cost term inactive. */
    pipeUnitCostCnyPerMWm: number | null;
}

/** A physical heat source site with geographic placement. Mirrors ``HeatSourceSite``. */
export interface HeatSourceSite {
    id: string;
    name: string;
    technology: string;
    maxCapacityMw: number;
}

/** Full spatial configuration. Mirrors ``SpatialConfig``. */
export interface SpatialConfig {
    zones: ZoneConfig[];
    network: NetworkConfig;
    heatSourceSites: HeatSourceSite[];
}

/** Heating season start and end dates (MM-DD format). Mirrors ``HeatingSeason``. */
export interface HeatingSeason {
    start: string;
    end: string;
}

/** Temporal discretisation parameters. Mirrors ``TemporalConfig``. */
export interface TemporalConfig {
    heatingSeason: HeatingSeason;
    timeResolutionH: number;
    nTypicalDays: number;
}

/** Indoor thermal comfort constraints. Mirrors ``ComfortConfig``. */
export interface ComfortConfig {
    TMin: number;
    TMax: number;
}

/** Economic parameters for a scenario. Mirrors ``EconomicParams``. */
export interface EconomicParams {
    discountRate: number;
    fuelPrices: FuelPrices;
    electricityPriceCNYPerMWh: number;
    gridEmissionFactorTCO2PerMWh: number;
    electricityPriceProfile: number[] | null;
    carbonPriceCNYPerTCO2: number;
    /** Peak-shaving compensation [CNY/MWh] paid for storage discharge during electricity peak windows (以电定热, batch 0.1.40). Default 0 = disabled. */
    peakShavingCompensationCNYPerMWh: number;
    /** Curtailment windows as [startHour, endHour] pairs; reserved for layer 2 (弃电随层 2). null = no curtailment. */
    curtailmentWindows: number[][] | null;
    /** Electricity price during curtailment windows [CNY/MWh]; reserved for layer 2. null = disabled. */
    curtailmentPriceCNYPerMWh: number | null;
}

/** Physical parameters for the district heating network. Mirrors ``NetworkParams``. */
export interface NetworkParams {
    supplyTempC: number;
    returnTempC: number;
    groundTempC: number;
    heatLossCoefficientWPerMKDefault: number;
}

/** Per-technology enable/disable flag with optional parameter overrides. Mirrors ``TechnologyOverride``. */
export interface TechnologyOverride {
    enabled: boolean;
    isExisting: boolean;
    overrides: Record<string, unknown>;
}

/** Technology selection and parameter overrides for a scenario. Mirrors ``TechnologyConfig``. */
export interface TechnologyConfig {
    sources: Record<string, TechnologyOverride>;
    storage: Record<string, TechnologyOverride>;
}

/** Optimisation solver settings. Mirrors ``OptimizationConfig``. */
export interface OptimizationConfig {
    pareto: boolean;
    paretoPoints: number;
    solverTimeoutS: number;
    dispatchVariationPenalty: number;
    uptimeSlackPenaltyCnyPerMWh: number;
    hydraulicPenaltyBaseCny: number;
}

/** 换热站资产定义。Mirrors ``SubstationDef``. */
export interface SubstationDef {
    id: string;
    zoneId: string;
    capacityMw: number;
    isExisting: boolean;
    replacementValueCny: number;
    heatLossPct: number;
    deltaTRatio: number;
}

/** 利旧评分权重配置。Mirrors ``ReuseScoringConfig``. */
export interface ReuseScoringConfig {
    spatialWeight: number | null;
    temporalWeight: number | null;
    temperatureWeight: number | null;
    economicWeight: number | null;
}

// ============================================================================
// 3. Root scenario type — mirrors ``ScenarioModel``
// ============================================================================

/** zone 级静态热指标（composer meta building_stats，优化层预备——LP 公式不消费）。
  Mirrors ``BuildingStats``；keys = composer zone id（"zone_<id>"）。 */
export interface BuildingStats {
  /** 设计热负荷 [kW]，按 zone 聚合。 */
  designHeatLoadKw: Record<string, number>;
  /** 平均 DHW 负荷 [kW]，按 zone 聚合。 */
  dhwAvgLoadKw: Record<string, number>;
  /** 人数，按 zone 聚合。 */
  persons: Record<string, number>;
  /** 供热建筑面积 [m²]，按 zone 聚合。 */
  heatedFloorAreaM2: Record<string, number>;
  /** DHW 同时使用系数 kr（附录 6-4 插值），按 zone。 */
  simultaneityFactorKr: Record<string, number>;
}

/**
 * Self-contained scenario definition.  A single object of this type contains
 * everything needed to reproduce an optimisation run.
 */
export interface Scenario {
    meta: ScenarioMeta;
    spatial: SpatialConfig;
    temporal: TemporalConfig;
    comfort: ComfortConfig;
    economic: EconomicParams;
    networkParams: NetworkParams;
    technologies: TechnologyConfig;
    optimization: OptimizationConfig;
    demandSource: "physics" | "historical" | "hybrid";
    substations: SubstationDef[];
    reuseScoring: ReuseScoringConfig;
    /** zone 级静态热指标；null/absent = 无（老 compose / 单 zone 城市）。 */
    buildingStats?: BuildingStats;
}

// ============================================================================
// 4. API response types — mirrors orchestration/api/schemas.py
// ============================================================================

/** CAPEX/fuel/electricity/carbon cost breakdown. Mirrors ``CostBreakdown``. */
export interface CostBreakdown {
    capex: number;
    fuel: number;
    electricity: number;
    carbon: number;
    total: number;
}

/** One energy-flow edge for the Sankey diagram [MWh]. Mirrors ``SankeyFlow``. */
export interface SankeyFlow {
    source: string;
    target: string;
    value: number;
}

/** 单管段供热季能流（S11）——``from``/``to`` 与 NetworkPipe 同款别名。Mirrors ``PipeFlowSummarySchema``. */
export interface PipeFlowSummary {
    from: string;
    to: string;
    plusMwh: number;
    minusMwh: number;
    lossMwh: number;
    pumpElecMwh: number;
}

/** 供热季总量汇总 [MWh]（S11）。Mirrors ``EnergyFlowTotalsSchema``. */
export interface EnergyFlowTotals {
    sourceMwh: number;
    demandMwh: number;
    pipeLossMwh: number;
    substationLossMwh: number;
    /** 储净放（Σ放 − Σ充；负 = 净充） */
    storageNetMwh: number;
    storageChargeMwh: number;
    storageDischargeMwh: number;
    /** 电侧（不参与热守恒） */
    pumpElecMwh: number;
    /** 守恒残差 = 源 − 需求 − 管损 − 换热站损 − 储净充 */
    residualMwh: number;
}

/** 守恒报告（S11）。Mirrors ``EnergyFlowConservationSchema``. */
export interface EnergyFlowConservation {
    balanced: boolean;
    residualMwh: number;
}

/**
 * 供热季系统能流汇总——S11 能流图数据契约（源/管段/储/需求 + 损失）。
 * 守恒公式（C2 节点流平衡季节总合）：Σ源出力 = Σ需求送达 + Σ管损 +
 * Σ换热站损 + Σ储净充。需求送达含 C7 建筑热动态修正。
 * Mirrors ``EnergyFlowSummarySchema``（camelCase wire）和
 * ``analysis.energy_flow.EnergyFlowSummary``。
 */
export interface EnergyFlowSummary {
    /** {sourceId: {zoneId: MWh}} */
    sources: Record<string, Record<string, number>>;
    /** {zoneId: MWh}（含建筑热动态修正） */
    demand: Record<string, number>;
    /** {pipeIdx: {from, to, plusMwh, minusMwh, lossMwh, pumpElecMwh}} */
    pipes: Record<string, PipeFlowSummary>;
    /** {zoneId: MWh} */
    substationLoss: Record<string, number>;
    /** {storageId: {zoneId: 净放 MWh}} */
    storage: Record<string, Record<string, number>>;
    totals: EnergyFlowTotals;
    conservation: EnergyFlowConservation;
}

/**
 * Financial metrics (S10 T3) — payback / IRR / NPV.
 * Mirrors ``FinancialMetricsSchema`` (camelCase wire) and
 * ``analysis.economics.FinancialMetrics``.
 */
export interface FinancialMetrics {
    /** "incremental" (改造增量—年省费用) | "full" (新建全量—成本口径) */
    caliber: "incremental" | "full";
    /** 第 0 期净投入 [CNY] */
    totalInvestmentCny: number;
    /** 年净现金流 [CNY/年]（增量 = 年省费用；全量 = −年 OPEX） */
    annualNetCny: number;
    /** 净现值 [CNY]（30 年外推 + 残值 0 + 场景折现率） */
    npvCny: number;
    /** 内部收益率（年化）；纯成本流 → null */
    irr: number | null;
    /** 静态回收期 [年]；永不回收 → null */
    paybackYears: number | null;
    /** 动态回收期 [年]；永不回收 → null */
    discountedPaybackYears: number | null;
    /** 外推年限 */
    horizonYears: number;
}

/**
 * Deep financial analysis (POST /analysis/financials) request.
 * Mirrors ``FinancialAnalysisRequest``.  ``baselineScenarioId`` omitted →
 * auto-resolve ``{city}-legacy-001`` sibling (do-nothing baseline).
 */
export interface FinancialAnalysisRequest {
    scenarioId: string;
    baselineScenarioId?: string | null;
    discountRate?: number | null;
    horizonYears?: number;
}

/**
 * Deep financial analysis response.
 * Mirrors ``FinancialAnalysisResponse``.  ``finance``/``baselineFinance``
 * are raw dict passthroughs (snake_case inner keys — same exception as
 * /pareto end-to-end).
 */
export interface FinancialAnalysisResponse {
    scenarioId: string;
    baselineScenarioId: string | null;
    caliber: "incremental" | "full" | "unavailable" | "error";
    discountRate: number | null;
    horizonYears: number;
    finance: { capex_cny: number | null; opex_annual_cny: number | null } | null;
    baselineFinance: { capex_cny: number | null; opex_annual_cny: number | null } | null;
    financials: FinancialMetrics | null;
    diagnosis: Record<string, unknown> | null;
    note: string | null;
}

/** Result of a single optimisation run. Mirrors ``OptimizeResult``. */
export interface OptimizeResult {
    scenarioId: string;
    /**
     * T12 行为变更后，infeasible 不再以 200 形态返回——investment LP 无解
     * 时后端转 422 + 诊断建议（suggestion）。此处保留 "infeasible" 是
     * 防御性兼容（历史 200 语义），正常路径只会看到 "optimal" / "timeout" / "error"。
     */
    status: "optimal" | "infeasible" | "timeout" | "error";
    objective: number | null;
    solverTimeS: number;
    capacities: Record<string, Record<string, number>>;       // {sourceId: {zoneId: MW}}
    storageCapacities: Record<string, Record<string, number>>; // {storageId: {zoneId: MWh}}
    dispatch: Record<string, Record<string, number[]>>;        // {sourceId: {zoneId: [t0, t1, ...]}}
    storageSoc: Record<string, Record<string, number[]>>;      // {storageId: {zoneId: [t0, t1, ...]}}
    costBreakdown: CostBreakdown | null;
    totalEmissionTco2: number | null;
    lcohCnyPerMwh: number | null;
    renewableShare: number | null;
    // S1 T5 (P2-19): pipe diameter CAPEX / pump cost annualised single columns
    pipeCapexCny: number | null;
    pumpCostCny: number | null;
    // S10 T3: unannualised CAPEX / annual OPEX + full-caliber financial metrics
    capexCny: number | null;
    opexAnnualCny: number | null;
    financials: FinancialMetrics | null;
    dualValues: Record<string, number> | null;
    slackReport: Record<string, number> | null;
    // --- chart data (wire LoadDuration / Heatmap / Sankey to real data) ---
    demand: number[][];          // [zoneIdx][timestep] MW
    zoneIds: string[];
    timestepLabels: string[];
    flows: SankeyFlow[];         // source -> zone total MWh
}

/** Full-season dispatch validation result. Mirrors ``OperationResult``. */
export interface OperationResult {
    scenarioId: string;
    status: "optimal" | "infeasible" | "timeout" | "error";
    objective: number | null;
    solverTimeS: number;
    seasonHours: number;
    totalSupplyMwh: number;
    totalDemandMwh: number;
    maxHourlyBalanceMwh: number;
    supplyBySource: Record<string, number>;
    demandByZone: Record<string, number>;
    hourlyBalance: number[];
    demand: number[][];
    zoneIds: string[];
    timestepLabels: string[];
    flows: SankeyFlow[];
    comfortViolationHours: number;
    slackReport: Record<string, number> | null;
    // S11: 供热季系统能流汇总（全季操作 LP 解聚合——能流图数据契约）
    energyFlow: EnergyFlowSummary | null;
    // S11: 成本构成叠加——管径 CAPEX / 泵耗年成本（投资 LP 同管线求解；
    // 无造价表/无管段 → null，同 OptimizeResult 语义）
    pipeCapexCny: number | null;
    pumpCostCny: number | null;
}

/** A single point on the Pareto front. Mirrors ``ParetoPoint``. */
export interface ParetoPoint {
    costCny: number;
    emissionTco2: number;
    capacities: Record<string, Record<string, number>>;
    renewableShare: number;
    lcohCnyPerMwh: number;
    /** Carnot-approximation exergy efficiency η_ex [0, 1]. */
    exergyEfficiency: number | null;
}

/** A detected anomaly in the simulation/validation phase. Mirrors thermasim validation output. */
export interface Anomaly {
    id: string;
    type:
        | "velocity"
        | "temperature"
        | "pressure"
        | "flow"
        | "utilization"
        | "efficiency"
        | "other";
    message: string;
    lon: number;
    lat: number;
}

/** MPC simulation metrics. Mirrors ``MPCMetrics``. */
export interface MPCMetrics {
    totalCost: number;
    totalEmission: number;
    violationCount: number;
    regretPct: number;
}

/** Single MPC simulation timestep. Mirrors ``MPCTimestep``. */
export interface MPCTimestep {
    t: number;
    forecast: Record<string, Record<string, number[]>>;
    executed: Record<string, Record<string, number>>;
    indoorTemp: Record<string, number>;
    /**
     * 储热 SOC（站级）——storageId → SOC [MWh]。
     * 同步 orchestration/api/schemas.py MPCTimestep.soc（扁平，无 zone 维度）。
     */
    soc: Record<string, number>;
}

/** MPC closed-loop simulation log. Mirrors ``MPCLog``. */
export interface MPCLog {
    scenarioId: string;
    mode: "lp" | "nn";
    timesteps: MPCTimestep[];
    metrics: MPCMetrics;
}

// ============================================================================
// 5. Component props interfaces — per spec §4
// ============================================================================

/** Props for CapacityChart */
export interface CapacityChartProps {
    capacities: Record<string, Record<string, number>>;
    zoneIds: string[];
    sourceIds: string[];
}

/** Props for DispatchChart */
export interface DispatchChartProps {
    dispatch: Record<string, Record<string, number[]>>;
    zoneIds: string[];
    sourceIds: string[];
    timestepLabels: string[];
}

/** Props for CostChart */
export interface CostChartProps {
    costBreakdown: CostBreakdown;
}

/** Props for EmissionChart */
export interface EmissionChartProps {
    scenarios: Array<{
        name: string;
        totalEmissionTco2: number;
        emissionIntensity: number;    // tCO₂/MWh
    }>;
}

/** Props for StorageChart */
export interface StorageChartProps {
    storageSoc: Record<string, Record<string, number[]>>;
    storageIds: string[];
    zoneIds: string[];
    timestepLabels: string[];
}

/** Props for ParetoChart */
export interface ParetoChartProps {
    points: ParetoPoint[];
    /** Index of the currently selected point (rendered larger + green) */
    selectedIdx?: number;
    /** Preferred click handler — use this for new consumers */
    onSelect?: (pointIndex: number) => void;
    /** Legacy click handler — kept for backward compatibility */
    onPointClick?: (pointIndex: number) => void;
    /** Height of the chart in pixels */
    height?: number;
    /** Knee point to highlight (from backend angle-method detection) */
    kneePoint?: ParetoPoint;
    /** TOPSIS optimal point to highlight (from backend TOPSIS decision) */
    topsisPoint?: ParetoPoint;
}

/** Props for SankeyChart */
export interface SankeyChartProps {
    flows: Array<{
        source: string;
        target: string;
        value: number;  // MWh
    }>;
}

/** Props for LoadDurationChart */
export interface LoadDurationChartProps {
    demand: number[][];   // [zone][timestep]
    zoneIds: string[];
    /** Full-season hourly demand [zone][hour] (WP-5 output). When provided, the chart sorts and plots this instead of the typical-day `demand`. */
    fullSeasonDemand?: number[][];
}

/** Props for HeatmapChart */
export interface HeatmapChartProps {
    demand: number[][];
    zoneIds: string[];
    timestepLabels: string[];
    /** Optional source-load matching matrix (WP-5 output shape `{source: {bin: mwh}}`).
     *  When provided, rendered as rows=sources × columns=bins heatmap instead of the demand matrix. */
    sourceLoadMatrix?: Record<string, Record<string, number>>;
}

/** Props for NetworkEditor */
export interface NetworkEditorProps {
    zones: Array<{ id: string; name: string; lat?: number; lon?: number }>;
    pipes: PipeDef[];
    onPipesChange: (pipes: PipeDef[]) => void;
    violationHighlight?: Record<string, boolean>;   // {`from→to`: isViolating}
}

/**
 * Props for GISMapView — MapLibre GL JS GIS map overlay.
 *
 * Three-tier rendering:
 * - Tier A (CABR coordinates): GeoJSON overlay on real map.
 * - Tier B (OSM pseudo-coordinates): map-like visualization.
 * - Tier C (no coordinates): zero-cost fallback to NetworkEditor.
 *
 * Page-level conditional rendering: has coordinates → `<GISMapView>`,
 * none → `<NetworkEditor>` (current default).
 */
export interface GISMapViewProps {
    zones: Array<{ id: string; name: string; lat: number; lon: number }>;
    pipes: Array<{ fromZone: string; toZone: string; geometry?: [number, number][] }>;
    heatSourceSites: Array<{ id: string; lat: number; lon: number; technology: string }>;
    center?: [number, number];   // [lng, lat] map center (auto-computed if absent)
    zoom?: number;               // initial zoom level (default 11)
}

/** Props for FlowAnimation */
export interface FlowAnimationProps {
    pipes: Array<{ fromZone: string; toZone: string }>;
    flows: Record<string, number[]>;  // {`from→to`: [flow_t0, flow_t1, ...]}
    timestepIndex: number;
    playing: boolean;
}

/** Props for MPCDashboard */
export interface MPCDashboardProps {
    timesteps: MPCTimestep[];
    currentStep: number;
    zoneIds: string[];
    sourceIds: string[];
    storageIds: string[];
}

/** Props for MPCSlider */
export interface MPCSliderProps {
    playing: boolean;
    speed: number;           // 1×, 2×, 5×, 10×
    currentStep: number;
    totalSteps: number;
    onPlayPause: () => void;
    onSpeedChange: (speed: number) => void;
    onStepChange: (step: number) => void;
}

// ============================================================================
// 6. thermasim types — mirrors contracts/mpc.py + orchestration/api/schemas.py
//    （原 thermasim/api/schemas.py 于 orchestration 重构时并入）
// ============================================================================

/** Scenario generation request. */
export interface GenerationParams {
    city: { name: string; lat: number; lng: number };
    zones: { name: string; buildingMix: Record<string, number>; populationDensity: number }[];
    temporal: { heatingSeasonStart: string; heatingSeasonEnd: string; timeResolutionH: number };
    energy: { carbonPrice: number; electricityPrice: number; fuelPrices: Record<string, number> };
    techMix: { sourceTypes: string[]; storageTypes: string[] };
    networkPipeDensity: number;
    randomSeed?: number;
}

/** Generated scenario with weather, demand, and electricity data. */
export interface GeneratedScenario {
    scenario: Scenario;
    weather: WeatherProfile;
    demand: DemandProfile;
    electricity: ElectricityPriceCurve;
}

export interface WeatherProfile {
    timesteps: number[];
    TAmbient: number[];
    GHI: number[];
    windSpeed: number[];
}

export interface DemandProfile {
    zoneIds: string[];
    timesteps: number[];
    demand: number[][];
    source: "physics" | "historical" | "hybrid" | "synthetic" | "experimental";
}

export interface ElectricityPriceCurve {
    timesteps: number[];
    prices: number[];
}

/** MPC control command sent from thermanexus to thermasim. */
export interface ControlCommand {
    timestep: number;
    sourceSetpoints: Record<string, number>;
    storageCommands: Record<string, number>;
    pumpSpeeds: Record<string, number>;
}

/** Observation returned by thermasim each 5-min substep. */
export interface Observation {
    timestep: number;
    nodeTemperatures: Record<string, number>;
    pipeFlows: Record<string, number>;
    storageSoc: Record<string, number>;
    noiseFlags?: {
        temperatureSensorFault: boolean;
        flowSensorFault: boolean;
        socSensorFault: boolean;
    };
}

/** thermasim simulation configuration for standalone mode. */
export interface SimConfig {
    city: string;
    sources: { tech: string; capacityMw: number }[];
    storage: { type: string; capacityMwh: number }[];
    heatingSeason: { start: string; end: string };
}

// ── Network topology (GET /network/{id}) ────────────────────────────────────
// Mirrors orchestration/api/schemas.py NetworkResult (camelCase wire).

export interface NetworkNode {
    id: string;
    lon: number | null;
    lat: number | null;
    type: string;
}

export interface NetworkPipe {
    from: string;
    to: string;
    lengthM: number;
    diameterMm: number;
    path: [number, number][];
    /** Network level: "primary" (inter-zone trunk) or "secondary" (intra-zone distribution). Default "primary". */
    level?: "primary" | "secondary";
}

export interface NetworkSource {
    id: string;
    lon: number | null;
    lat: number | null;
    capacityMw: number;
    type: string;
}

export interface NetworkStorage {
    id: string;
    lon: number | null;
    lat: number | null;
    capacityMwh: number;
}

export interface NetworkZone {
    id: string;
    polygon: [number, number][];
    demandMw: number;
}

export interface NetworkResult {
    scenarioId: string;
    nodes: NetworkNode[];
    pipes: NetworkPipe[];
    heatSources: NetworkSource[];
    storage: NetworkStorage[];
    zones: NetworkZone[];
}

// ── Hydraulic check (POST /hydraulic, /hydraulic/stream) ───────────────────
// Mirrors schemas.py PipeFlowResult / HydraulicResult (camelCase wire).

export interface PipeFlowResult {
    from: string;
    to: string;
    flowMw: number;
    velocityMS: number;
    pressureDropBar: number;
    outletTempC: number;
    heatLossKw: number;
    diameterMm: number;
    isViolating: boolean;
    violationType: string | null;
    suggestion: string;
}

export interface HydraulicResult {
    scenarioId: string;
    pipes: PipeFlowResult[];
    criticalPath: string[];
    totalPumpPowerKw: number;
    isFeasible: boolean;
    // ── 报告 summary（S1 T6 一次后验）──
    requiredPumpHeadBar: number;
    maxVelocityMS: number;
    // 观测值——与 HydraulicInput.minNodePressureBar（阈值）同名不同义，API 侧 _observed 后缀区分（M8）
    minNodePressureObservedBar: number;
    totalHeatLossKw: number;
    minReturnTempC: number;
    iterations: number;
    // 收敛残差（2026-08-08 口径修复）：residual 为归一化判据（无量纲）；
    // residualKgS 为原始流量修正（绝对 kg/s）
    residual: number;
    residualKgS: number;
    // 口径注记（包络/快照语义、velocity_low info 级解释、节点失衡警告）
    notes: string[];
}

/** One validation frame of the one-shot hydraulic post-check (S1 T6). */
export interface HydraulicStreamFrame {
    iteration: number;
    solveTimeS: number;
    pipes: PipeFlowResult[];
    isFeasible: boolean;
    elapsedS: number;
}

/** NDJSON event union from POST /hydraulic/stream. */
export type HydraulicStreamEvent =
    | {
          type: "start";
          scenarioId: string;
          pipeCount: number;
          elapsedS: number;
      }
    | {
          type: "iteration";
          iteration: number;
          solveTimeS: number;
          pipes: PipeFlowResult[];
          isFeasible: boolean;
          elapsedS: number;
      }
    | {
          type: "done";
          isFeasible: boolean;
          totalPumpPowerKw: number;
          criticalPath: string[];
          iterations: number;
          requiredPumpHeadBar: number;
          maxVelocityMS: number;
          minNodePressureObservedBar: number;
          totalHeatLossKw: number;
          minReturnTempC: number;
          residual: number;
          residualKgS: number;
          notes: string[];
          elapsedS: number;
      }
    | { type: "error"; message: string };

// ── Validation (POST /validate) ─────────────────────────────────────────────
// Mirrors schemas.py ValidationResult family (camelCase wire).

export interface HourlyComparison {
    time: number;
    lpDispatch: Record<string, number>;
    simDispatch: Record<string, number>;
    indoorTemp: Record<string, number>;
    supplyTemp: number;
    returnTemp: number;
}

export interface ZoneComfort {
    violationHours: number;
    minTemp: number;
    maxTemp: number;
}

export interface ComfortSummary {
    totalHours: number;
    violationHours: number;
    maxOvershootC: number;
    zones: Record<string, ZoneComfort>;
}

export interface StressTestResult {
    scenario: string;
    survived: boolean;
    failureTime: number | null;
    recoveryTime: number | null;
    criticalDevice: string | null;
}

export interface ZoneOversupply {
    oversupplyHours: number;
    undersupplyHours: number;
    maxOvershootC: number;
    maxUndershootC: number;
    firstViolationH: number | null;
    lastViolationH: number | null;
}

export interface OversupplyCheck {
    tUpper: number;
    tLower: number;
    totalHours: number;
    oversupplyHours: number;
    undersupplyHours: number;
    inBandRatio: number;
    maxOvershootC: number;
    maxUndershootC: number;
    threshold: number;
    exceedsThreshold: boolean;
    zones: Record<string, ZoneOversupply>;
}

export interface ValidationResult {
    scenarioId: string;
    hourly: HourlyComparison[];
    comfort: ComfortSummary;
    stressTestResult: StressTestResult | null;
    oversupplyCheck: OversupplyCheck | null;
    // I-1 (2026-08-08): op LP infeasible → no silent fallback (B3 root
    // cause); status + diagnosis + baseline stub keys on failure.
    status: string; // "ok" | "optimal" | "infeasible" | ...
    diagnosis: Record<string, unknown> | null; // InfeasibleDiagnosis asdict
    baseline: string | null; // "operation" (op LP baseline) | null (infeasible)
}

// ── Route comparison (POST /compare) ────────────────────────────────────────
// Mirrors schemas.py CompareResponse (camelCase wire).

export interface RouteResult {
    routeType: string;
    status: string;
    totalCostCNY: number;
    totalEmissionTCO2: number;
    solveTimeS: number;
    reuseScore: number;
    reuseBreakdown: { [dimension: string]: number } | null;
}

export interface CompareResponse {
    scenarioId: string;
    routes: RouteResult[];
    paretoFront: RouteResult[];
}

// ── Diagnostics (POST /diagnostics) ─────────────────────────────────────────
// Mirrors schemas.py DiagnosticsResponse (camelCase wire).

export interface ConstraintViolation {
    constraintName: string;
    timestep: number | null;
    zone: string | null;
    severity: number;
}

export interface DiagnosticsAnomaly {
    deviceType: string;
    deviceId: string;
    anomalyType: string;
    description: string;
    severity: number;
}

export interface DiagnosticsResponse {
    scenarioId: string;
    constraintViolations: ConstraintViolation[];
    sourceUtilization: Record<string, number>;
    networkEfficiency: number;
    anomalies: DiagnosticsAnomaly[];
}

// ── Pareto wire format (POST /pareto is snake_case end-to-end) ──────────────
// Mirrors schemas.py ParetoPoint / ParetoResponse — distinct from the
// camelCase ParetoPoint used by the app; runPareto maps between them.

export interface ParetoPointWire {
    cost_cny: number;
    emission_tco2: number;
    capacities: Record<string, Record<string, number>>;
    renewable_share: number;
    lcoh_cny_per_mwh: number;
}

// ── Sensitivity sweep (POST /sensitivity) ───────────────────────────────────
// Mirrors schemas.py SensitivityRequest / SensitivityPoint / SensitivityResponse
// (camelCase wire). `param` is a dot path into the scenario JSON, e.g.
// "economic.discount_rate".

export interface SensitivityRequest {
    scenarioId: string;
    param: string;
    values: number[];
}

export interface SensitivityPoint {
    value: number;
    costCny: number;
    emissionTco2: number;
    status: string;   // "optimal" | "infeasible" | "timeout" | "error"
    // S10 T3: per-point full-caliber financial metrics (payback/IRR/NPV)
    financials: FinancialMetrics | null;
}

export interface SensitivityResponse {
    param: string;
    values: number[];
    results: SensitivityPoint[];
}

// ── Source–load matching composite report (F1/F2) ──────────────────────────
// Mirrors thermanexus.analysis.matching_report.MatchingReport (camelCase wire).

/**
 * 源荷匹配综合报告——三组指标的统一结构（matching_report.py MatchingReport
 * 的 TS 镜像）。整合源荷匹配矩阵、过欠热能量/小时、负荷峰谷差、per-zone
 * 室内温度过欠供热。
 */
export interface MatchingReport {
    /** 匹配度 %（需求满足率 = balanced / totalDemand × 100） */
    matchingDegreePct: number;
    /** 负荷峰谷差 [MW] = max(demand) − min(demand) */
    peakValleyGapMw: number;
    /** 过供热能量 [MWh] */
    overSupplyMwh: number;
    /** 欠供热能量 [MWh] */
    underSupplyMwh: number;
    /** 匹配能量 [MWh] = Σ min(s, d) */
    balancedMwh: number;
    /** 过供热小时数 */
    overHours: number;
    /** 欠供热小时数 */
    underHours: number;
    /** 供热季总小时数 */
    totalHours: number;
    /** 总供热量 [MWh] */
    totalSupplyMwh: number;
    /** 总需求热量 [MWh] */
    totalDemandMwh: number;
    /** 欠供热峰值缺口 [MW] */
    peakGapMw: number;
    /** 源荷匹配矩阵 {source: {bin: mwh}} */
    sourceLoadMatrix: Record<string, Record<string, number>>;
    /** 需求分位边界 */
    quantileBins: number[];
    /** 矩阵总 MWh */
    totalMwh: number;
    /** per-zone 过欠热室内温度汇总（zone_summary 输出，可选） */
    zoneOversupply?: Record<string, unknown>;
    /** 校验带上界 [°C] */
    tUpper: number;
    /** 校验带下界 [°C] */
    tLower: number;
}

/** Props for SourceLoadMatchingChart */
export interface SourceLoadMatchingChartProps {
    report: MatchingReport;
    /** 热力图行维度：按源（source × bin）或按分区（zone × timeslot） */
    heatmapMode?: "source" | "zone";
    /** zone × timeslot 需求矩阵 [zone][timesteps]（heatmapMode="zone" 时使用） */
    zoneDemand?: number[][];
    /** 分区 ID 列表（heatmapMode="zone" 时使用） */
    zoneIds?: string[];
}
