import type {
  Anomaly,
  DiagnosticsResponse,
  HydraulicResult,
  HydraulicStreamFrame,
  NetworkResult,
  OptimizeResult,
  ParetoPoint,
  ScenarioMeta,
  ValidationResult,
} from '@/types/scenario';

// ============================================================================
// Source / zone topology
// ============================================================================

const ZONES = ['zone_0', 'zone_1', 'zone_2', 'zone_3'] as const;
const SOURCES = ['air_source_hp', 'gas_boiler', 'electric_boiler'] as const;
const STORAGES = ['hot_water_tank', 'pit_thermal'] as const;

/** Capacities (MW) — single source of truth for dispatch generation. */
const DEMO_CAPACITIES: Record<string, Record<string, number>> = {
  air_source_hp: { zone_0: 8000, zone_1: 6000, zone_2: 5000, zone_3: 4344 },
  gas_boiler: { zone_0: 1000, zone_1: 800, zone_2: 700, zone_3: 847 },
  electric_boiler: { zone_0: 4000, zone_1: 3000, zone_2: 3500, zone_3: 2787 },
};

/** Average load factor per technology (fraction of capacity dispatched). */
const LOAD_FACTOR: Record<string, number> = {
  air_source_hp: 0.65,
  gas_boiler: 0.5,
  electric_boiler: 0.4,
};

// ============================================================================
// Synthetic time-series generation
// ============================================================================

const HOURS = 288; // 12 typical days × 24 h (matches PlanPanel slider max=287)

/** Hourly labels "00:00", "01:00", ... (repeating every 24 h) */
function makeTimestepLabels(n: number): string[] {
  const labels: string[] = [];
  for (let i = 0; i < n; i++) {
    const h = i % 24;
    labels.push(`${String(h).padStart(2, '0')}:00`);
  }
  return labels;
}

/** Deterministic PRNG so demo data is reproducible across reloads. */
function seeded(seed: number): () => number {
  let s = seed >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 0xffffffff;
  };
}

/**
 * Generate one source-zone dispatch profile (MW).
 *
 * Shape: two daily peaks (morning 7-9, evening 18-22) superimposed on a
 * base load factor, plus ±10 % uniform noise. Values are capped at capacity.
 */
function generateDispatch(capacity: number, baseLoad: number, seed: number): number[] {
  const rand = seeded(seed);
  const out: number[] = [];
  for (let t = 0; t < HOURS; t++) {
    const h = t % 24;
    const morning = Math.exp(-((h - 8) ** 2) / 4);
    const evening = Math.exp(-((h - 20) ** 2) / 8);
    const daily = 0.55 + 0.45 * Math.max(morning, evening);
    const noise = 0.9 + rand() * 0.2;
    const v = capacity * baseLoad * daily * noise;
    out.push(Math.round(Math.min(v, capacity) * 10) / 10);
  }
  return out;
}

/** Generate a storage SOC profile (0-1): charge at night, discharge by day. */
function generateSoc(seed: number): number[] {
  const rand = seeded(seed);
  const out: number[] = [];
  let soc = 0.5;
  for (let t = 0; t < HOURS; t++) {
    const h = t % 24;
    if (h >= 23 || h < 6) soc += 0.012; // off-peak charge
    else if (h >= 7 && h < 10) soc -= 0.018; // morning discharge
    else if (h >= 18 && h < 22) soc -= 0.022; // evening discharge
    soc += (rand() - 0.5) * 0.008;
    soc = Math.max(0.1, Math.min(0.95, soc));
    out.push(Math.round(soc * 100) / 100);
  }
  return out;
}

/**
 * Generate one zone demand profile (MW).
 *
 * Heating demand is highest when outdoor temperature is lowest (night/early
 * morning), so we use a cosine peaking at hour 4.
 */
function generateDemand(baseLoadMw: number, seed: number): number[] {
  const rand = seeded(seed);
  const out: number[] = [];
  for (let t = 0; t < HOURS; t++) {
    const h = t % 24;
    const coldFactor = 1.0 + 0.3 * Math.cos(((h - 4) / 24) * 2 * Math.PI);
    const noise = 0.95 + rand() * 0.1;
    out.push(Math.round(baseLoadMw * coldFactor * noise * 10) / 10);
  }
  return out;
}

// ============================================================================
// Derived demo time-series
// ============================================================================

/** Dispatch[source][zone][t] — derived from capacities × load factor. */
const dispatch: Record<string, Record<string, number[]>> = {};
let seed = 42;
for (const src of SOURCES) {
  dispatch[src] = {};
  for (const z of ZONES) {
    const cap = DEMO_CAPACITIES[src]?.[z] ?? 0;
    dispatch[src][z] = generateDispatch(cap, LOAD_FACTOR[src] ?? 0.5, seed++);
  }
}

/** Storage capacities (MWh) — added for demo completeness. */
const storageCapacities: Record<string, Record<string, number>> = {
  hot_water_tank: { zone_0: 5000, zone_2: 3000 },
  pit_thermal: { zone_1: 4000, zone_3: 2500 },
};

/** Storage SOC[storage][zone][t]. */
const storageSoc: Record<string, Record<string, number[]>> = {};
for (const sto of STORAGES) {
  storageSoc[sto] = {};
  for (const z of ZONES) {
    if (storageCapacities[sto]?.[z] != null) {
      storageSoc[sto][z] = generateSoc(seed++);
    }
  }
}

/**
 * Demand per zone — base load set so total demand ≈ 70 % of total capacity
 * (realistic: not all sources run at full capacity simultaneously).
 */
const totalCapacity = SOURCES.reduce(
  (sum, s) => sum + ZONES.reduce((a, z) => a + (DEMO_CAPACITIES[s]?.[z] ?? 0), 0),
  0,
);
const zoneShare: Record<string, number> = {
  zone_0: 0.3, zone_1: 0.26, zone_2: 0.24, zone_3: 0.2,
};
const demand: number[][] = ZONES.map((z) =>
  generateDemand(totalCapacity * 0.7 * (zoneShare[z] ?? 0), seed++),
);

/** Aggregate source→zone flows (MWh over the whole series) for Sankey. */
const flows: { source: string; target: string; value: number }[] = [];
for (const src of SOURCES) {
  for (const z of ZONES) {
    const series = dispatch[src]?.[z];
    if (series && series.length > 0) {
      const total = series.reduce((a, b) => a + b, 0);
      flows.push({ source: src, target: z, value: Math.round(total) });
    }
  }
}

const timestepLabels = makeTimestepLabels(HOURS);

// ============================================================================
// Demo result
// ============================================================================

/**
 * Pre-loaded Xi'an optimisation demo result.
 *
 * Wired into the Zustand store on layout mount so that the Plan tab
 * immediately shows Pareto points, the map shows anomalies, and the
 * user can interact without waiting for API calls.
 */
export const DEMO_RESULT: OptimizeResult & {
  paretoPoints: ParetoPoint[];
  anomalies: Anomaly[];
} = {
  scenarioId: 'xian-001',
  status: 'optimal',
  objective: 48.23e8,
  solverTimeS: 12.4,
  capacities: DEMO_CAPACITIES,
  storageCapacities,
  dispatch,
  storageSoc,
  costBreakdown: {
    capex: 12.5e8,
    fuel: 18.3e8,
    electricity: 9.6e8,
    carbon: 7.83e8,
    total: 48.23e8,
  },
  totalEmissionTco2: 1.2e6,
  lcohCnyPerMwh: 48.7,
  renewableShare: 0.62,
  // S1 T5 (P2-19): pipe diameter CAPEX / pump cost annualised single columns
  pipeCapexCny: 5.7e6,
  pumpCostCny: 5.85e5,
  // S10 T3: finance stream + full-caliber metrics (demo values)
  capexCny: 2.1e9,
  opexAnnualCny: 1.7e9,
  financials: {
    caliber: 'full',
    totalInvestmentCny: 2.1e9,
    annualNetCny: -1.7e9,
    npvCny: -2.82e10,
    irr: null,
    paybackYears: null,
    discountedPaybackYears: null,
    horizonYears: 30,
  },
  dualValues: null,
  slackReport: null,
  demand,
  zoneIds: [...ZONES],
  timestepLabels,
  flows,
  paretoPoints: [
    { costCny: 35, emissionTco2: 2.5, capacities: {}, renewableShare: 0.2, lcohCnyPerMwh: 52.1 },
    { costCny: 48, emissionTco2: 1.2, capacities: {}, renewableShare: 0.62, lcohCnyPerMwh: 48.7 },
    { costCny: 65, emissionTco2: 0.8, capacities: {}, renewableShare: 0.8, lcohCnyPerMwh: 55.3 },
    { costCny: 90, emissionTco2: 0.3, capacities: {}, renewableShare: 0.95, lcohCnyPerMwh: 68.9 },
  ],
  anomalies: [
    { id: 'pipe_1', type: 'velocity', message: 'DN300 流速超限', lon: 108.94, lat: 34.26 },
    { id: 'zone_2', type: 'temperature', message: '室内温度越限', lon: 108.96, lat: 34.28 },
  ],
};

// ============================================================================
// Fallback slices for the new panels (used when the backend is unreachable)
// ============================================================================

/** Fallback scenario metadata (PreparePanel selector). */
export const DEMO_SCENARIOS: ScenarioMeta[] = [
  { id: "virtual-small-001", name: "演示快速场景", description: "4 区 / 6 管，秒级计算", basePreset: "xian", created: "2026-07-31", tags: ["demo"], cityType: "retrofit" },
  { id: "xian-001", name: "西安", description: "13 区 / 29 管（重型计算）", basePreset: "xian", created: "2026-07-31", tags: ["demo"], cityType: "retrofit" },
];

/** Fallback network topology (4 zones, 6 pipes — mirrors virtual-small-001). */
export const DEMO_NETWORK: NetworkResult = {
  scenarioId: "virtual-small-001",
  nodes: [],
  pipes: [
    { from: "0", to: "1", lengthM: 1200, diameterMm: 300, path: [], level: "primary" },
    { from: "1", to: "2", lengthM: 900, diameterMm: 300, path: [], level: "primary" },
    { from: "0", to: "3", lengthM: 1500, diameterMm: 300, path: [], level: "primary" },
    { from: "2", to: "3", lengthM: 1100, diameterMm: 300, path: [], level: "primary" },
    { from: "0", to: "2", lengthM: 800, diameterMm: 300, path: [], level: "primary" },
    { from: "1", to: "3", lengthM: 1300, diameterMm: 300, path: [], level: "primary" },
  ],
  heatSources: [
    { id: "coal_chp", lon: null, lat: null, capacityMw: 0, type: "coal_chp" },
    { id: "gas_boiler", lon: null, lat: null, capacityMw: 0, type: "gas_boiler" },
    { id: "air_source_hp", lon: null, lat: null, capacityMw: 0, type: "air_source_hp" },
    { id: "biomass_boiler", lon: null, lat: null, capacityMw: 0, type: "biomass_boiler" },
    { id: "electric_boiler", lon: null, lat: null, capacityMw: 0, type: "electric_boiler" },
  ],
  storage: [],
  zones: [
    { id: "0", polygon: [], demandMw: 0 },
    { id: "1", polygon: [], demandMw: 0 },
    { id: "2", polygon: [], demandMw: 0 },
    { id: "3", polygon: [], demandMw: 0 },
  ],
};

/** Fallback hydraulic result — 2 violating pipes for visual interest. */
export const DEMO_HYDRAULIC: HydraulicResult = {
  scenarioId: "virtual-small-001",
  pipes: [
    { from: "0", to: "1", flowMw: 12.4, velocityMS: 1.05, pressureDropBar: 0.42, outletTempC: 87.2, heatLossKw: 48.1, diameterMm: 300, isViolating: true, violationType: "velocity_high", suggestion: "建议增大管段 0→1 管径至 350mm" },
    { from: "1", to: "2", flowMw: 8.1, velocityMS: 0.68, pressureDropBar: 0.21, outletTempC: 88.1, heatLossKw: 31.4, diameterMm: 300, isViolating: false, violationType: null, suggestion: "" },
    { from: "0", to: "3", flowMw: 14.9, velocityMS: 1.26, pressureDropBar: 0.55, outletTempC: 86.8, heatLossKw: 52.3, diameterMm: 300, isViolating: true, violationType: "velocity_high", suggestion: "建议增大管段 0→3 管径至 400mm" },
    { from: "2", to: "3", flowMw: 6.2, velocityMS: 0.52, pressureDropBar: 0.14, outletTempC: 88.7, heatLossKw: 24.9, diameterMm: 300, isViolating: false, violationType: null, suggestion: "" },
    { from: "0", to: "2", flowMw: 5.4, velocityMS: 0.45, pressureDropBar: 0.11, outletTempC: 88.9, heatLossKw: 21.8, diameterMm: 300, isViolating: false, violationType: null, suggestion: "" },
    { from: "1", to: "3", flowMw: 4.8, velocityMS: 0.4, pressureDropBar: 0.09, outletTempC: 89.0, heatLossKw: 19.6, diameterMm: 300, isViolating: false, violationType: null, suggestion: "" },
  ],
  criticalPath: ["0", "1", "3"],
  totalPumpPowerKw: 312.5,
  isFeasible: false,
  requiredPumpHeadBar: 24.6,
  maxVelocityMS: 1.26,
  minNodePressureObservedBar: 1.8,
  totalHeatLossKw: 198.1,
  minReturnTempC: 44.2,
  iterations: 1,
  residual: 0.0004,
  residualKgS: 0.012,
  notes: ["包络工况后验（288h 典型日 peak 快照）", "velocity_low: 管段 1→2/2→3/0→2/1→3 流速偏低（<0.3 m/s），info 级"],
};

/** Fallback stream frame: 单帧（S1 T6 一次后验，无迭代帧）。 */
export const DEMO_STREAM_FRAMES: HydraulicStreamFrame[] = [
  {
    iteration: 0,
    solveTimeS: 3.2,
    pipes: DEMO_HYDRAULIC.pipes,
    isFeasible: DEMO_HYDRAULIC.isFeasible,
    elapsedS: 3.2,
  },
];

/** Fallback validation result (48 hourly points). */
export const DEMO_VALIDATION: ValidationResult = {
  scenarioId: "virtual-small-001",
  hourly: Array.from({ length: 48 }, (_, t) => ({
    time: t,
    lpDispatch: { air_source_hp: 20 + (t % 12) * 1.4, gas_boiler: 10 + (t % 8) * 0.9 },
    simDispatch: { air_source_hp: 19 + (t % 12) * 1.3, gas_boiler: 10.5 + (t % 8) * 0.8 },
    indoorTemp: { "0": 20.3 + 0.6 * Math.sin(t / 4), "1": 20.1 + 0.5 * Math.sin(t / 4) },
    supplyTemp: 90 - (t % 24) * 0.3,
    returnTemp: 50 + (t % 24) * 0.15,
  })),
  comfort: {
    totalHours: 48,
    violationHours: 1,
    maxOvershootC: 0.4,
    zones: {
      "0": { violationHours: 0, minTemp: 19.8, maxTemp: 21.2 },
      "1": { violationHours: 1, minTemp: 19.5, maxTemp: 21.6 },
    },
  },
  stressTestResult: null,
  // I-1 (2026-08-08): 与 schemas.py ValidationResult 同步
  status: "ok",
  diagnosis: null,
  baseline: "operation",
  oversupplyCheck: {
    tUpper: 24,
    tLower: 18,
    totalHours: 96,
    oversupplyHours: 2,
    undersupplyHours: 0,
    inBandRatio: 94 / 96,
    maxOvershootC: 0.6,
    maxUndershootC: 0.0,
    threshold: 0.1,
    exceedsThreshold: false,
    zones: {
      "0": {
        oversupplyHours: 0,
        undersupplyHours: 0,
        maxOvershootC: 0.0,
        maxUndershootC: 0.0,
        firstViolationH: null,
        lastViolationH: null,
      },
      "1": {
        oversupplyHours: 2,
        undersupplyHours: 0,
        maxOvershootC: 0.6,
        maxUndershootC: 0.0,
        firstViolationH: 30,
        lastViolationH: 44,
      },
    },
  },
};

/** Fallback diagnostics result. */
export const DEMO_DIAGNOSTICS: DiagnosticsResponse = {
  scenarioId: "virtual-small-001",
  constraintViolations: [
    { constraintName: "supply_temp", timestep: 46, zone: "2", severity: 0.8 },
    { constraintName: "ramp", timestep: 92, zone: null, severity: 0.3 },
  ],
  sourceUtilization: {
    coal_chp: 0.87, gas_boiler: 0.55, air_source_hp: 0.41,
    biomass_boiler: 0.62, electric_boiler: 0.12,
  },
  networkEfficiency: 0.93,
  anomalies: [
    { deviceType: "source", deviceId: "coal_chp", anomalyType: "under_utilized", description: "煤电机组利用率偏低（过渡季）", severity: 0.4 },
    { deviceType: "source", deviceId: "electric_boiler", anomalyType: "over_utilized", description: "电锅炉峰值时段过载运行", severity: 0.7 },
  ],
};
