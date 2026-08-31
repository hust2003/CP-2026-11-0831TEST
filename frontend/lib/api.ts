/** FastAPI backend call wrapper — single fetch() exit point for the entire app. */

import type {
  Scenario,
  ScenarioMeta,
  OptimizeResult,
  OperationResult,
  ParetoPoint,
  ParetoPointWire,
  MPCLog,
  GenerationParams,
  GeneratedScenario,
  WeatherProfile,
  ControlCommand,
  Observation,
  NetworkResult,
  HydraulicResult,
  ValidationResult,
  CompareResponse,
  DiagnosticsResponse,
  HydraulicStreamEvent,
  SensitivityResponse,
  FinancialAnalysisRequest,
  FinancialAnalysisResponse,
} from "@/types/scenario";

const BASE = "/api";

/**
 * Heavy endpoints call the backend DIRECTLY, not through the Next rewrite:
 * the Next.js dev-server proxy has a hard 30s timeout and validate
 * (~40s) / compare (minutes) / pareto (n+2 solves) / diagnostics (~20s)
 * exceed it.  CORS already allows http://localhost:3000.  In production
 * set NEXT_PUBLIC_API_URL to the reachable backend origin.
 */
const DIRECT_API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8002";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public code?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function fetchJSON<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new ApiError(
      res.status,
      body.detail || `API error: ${res.status}`,
      body.error_code,
    );
  }
  return res.json();
}

// ── Scenario CRUD ────────────────────────────────────────────

export async function listScenarios(): Promise<ScenarioMeta[]> {
  return fetchJSON<ScenarioMeta[]>(`${BASE}/scenario`);
}

export async function getScenario(id: string): Promise<Scenario> {
  return fetchJSON<Scenario>(`${BASE}/scenario/${id}`);
}

export async function getScenarioYaml(id: string): Promise<string> {
  const res = await fetch(`${BASE}/scenario/${id}?format=yaml`);
  if (!res.ok) throw new Error(`API error: ${res.status}`);
  return res.text();
}

export async function createScenario(
  scenario: Scenario,
  format: "json" | "yaml" = "json"
): Promise<{ id: string; status: string }> {
  const contentType =
    format === "yaml" ? "application/x-yaml" : "application/json";
  const body = format === "yaml" ? "(YAML serialisation delegated to page)" : JSON.stringify(scenario);
  // Pages handle YAML serialisation with `js-yaml`; the common case is JSON.
  return fetchJSON<{ id: string; status: string }>(`${BASE}/scenario`, {
    method: "POST",
    headers: { "Content-Type": contentType },
    body,
  });
}

export async function updateScenario(
  id: string,
  scenario: Scenario
): Promise<{ status: string }> {
  return fetchJSON<{ status: string }>(`${BASE}/scenario/${id}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(scenario),
  });
}

export async function deleteScenario(id: string): Promise<{ status: string }> {
  return fetchJSON<{ status: string }>(`${BASE}/scenario/${id}`, {
    method: "DELETE",
  });
}

// ── Optimisation ─────────────────────────────────────────────

export async function runOptimize(
  scenarioId: string,
  pareto: boolean = false
): Promise<OptimizeResult> {
  return fetchJSON<OptimizeResult>(`${BASE}/optimize`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scenario_id: scenarioId, pareto }),
  });
}

export async function runOperation(scenarioId: string): Promise<OperationResult> {
  // 全季操作 LP（virtual-small ~80s，xian 分钟级）→ DIRECT_API 直连
  // （Next dev 代理 30s 硬超时）
  return fetchJSON<OperationResult>(`${DIRECT_API}/operation`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scenario_id: scenarioId }),
  });
}

export async function runPareto(
  scenarioId: string,
  nPoints: number = 15
): Promise<{ scenarioId: string; points: ParetoPoint[]; nFiltered: number }> {
  // /pareto is snake_case end-to-end (request AND response) — unlike the
  // other new endpoints.  Map the wire form to the camelCase ParetoPoint.
  const raw = await fetchJSON<{
    scenario_id: string;
    points: ParetoPointWire[];
    n_filtered: number;
  }>(`${DIRECT_API}/pareto`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scenario_id: scenarioId, n_points: nPoints }),
  });
  return {
    scenarioId: raw.scenario_id,
    nFiltered: raw.n_filtered,
    points: raw.points.map((p) => ({
      costCny: p.cost_cny,
      emissionTco2: p.emission_tco2,
      capacities: p.capacities,
      renewableShare: p.renewable_share,
      lcohCnyPerMwh: p.lcoh_cny_per_mwh,
    })),
  };
}

// ── MPC ──────────────────────────────────────────────────────

export async function runMPC(
  scenarioId: string,
  nSteps: number = 168,
  mode: "lp" | "nn" = "lp"
): Promise<MPCLog> {
  return fetchJSON<MPCLog>(`${BASE}/mpc/run`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scenario_id: scenarioId, n_steps: nSteps, mode }),
  });
}

// ── LLM (Sprint 4–5) ────────────────────────────────────────

export async function runLLMChat(
  messages: Array<{ role: string; content: string }>,
  model: string = "claude-sonnet-4-6"
): Promise<{ reply: string; tool_calls: unknown[]; finish_reason: string }> {
  return fetchJSON<{ reply: string; tool_calls: unknown[]; finish_reason: string }>(
    `${BASE}/llm/chat`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages, model }),
    }
  );
}

// ── thermasim — scenario generation ─────────────────────────

export async function generateScenario(
  params: GenerationParams,
): Promise<GeneratedScenario> {
  return fetchJSON<GeneratedScenario>(`${BASE}/scenario/generate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(params),
  });
}

// ── thermasim — simulation ──────────────────────────────────

export async function initSimulation(
  weather: WeatherProfile,
  dtMin: number = 5,
  randomSeed?: number,
): Promise<Observation> {
  return fetchJSON<Observation>(`${BASE}/simulate/init`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ weather, dt_min: dtMin, random_seed: randomSeed }),
  });
}

export async function stepSimulation(
  cmd: ControlCommand,
): Promise<Observation> {
  return fetchJSON<Observation>(`${BASE}/simulate/step`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(cmd),
  });
}

export async function getSimHealth(): Promise<{ status: string }> {
  return fetchJSON<{ status: string }>(`${BASE}/health`);
}

// ── Network topology ──

export async function fetchNetwork(scenarioId: string): Promise<NetworkResult> {
  return fetchJSON<NetworkResult>(
    `${BASE}/network/${encodeURIComponent(scenarioId)}`
  );
}

// ── Hydraulic check ──

export async function runHydraulic(scenarioId: string): Promise<HydraulicResult> {
  // 水力校核耗时 ~41s（virtual-small），超过 Next dev 代理 30s 硬超时 → 直连后端
  return fetchJSON<HydraulicResult>(`${DIRECT_API}/hydraulic`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scenarioId }),
  });
}

/** Stream the one-shot hydraulic validation frame (NDJSON over POST).

S1 T6：反馈环降级——单帧一次后验，无迭代帧、无 maxIterations。
 */
export async function streamHydraulic(
  scenarioId: string,
  opts: {
    solverTimeoutS?: number;
    velocityLimitMS?: number;
    onEvent: (event: HydraulicStreamEvent) => void;
    signal?: AbortSignal;
  },
): Promise<void> {
  const res = await fetch(`${DIRECT_API}/hydraulic/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      scenarioId,
      solverTimeoutS: opts.solverTimeoutS ?? 60,
      velocityLimitMS: opts.velocityLimitMS ?? 3.0,
    }),
    signal: opts.signal,
  });
  if (!res.ok || !res.body) {
    throw new ApiError(res.status, `hydraulic stream failed: ${res.status}`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";
    for (const line of lines) {
      const trimmed = line.trim();
      if (!trimmed) continue;
      try {
        opts.onEvent(JSON.parse(trimmed) as HydraulicStreamEvent);
      } catch {
        // Malformed line — skip rather than abort the stream.
      }
    }
  }
}

// ── Validation ──

export async function runValidation(
  scenarioId: string,
  windowHours: number = 168,
): Promise<ValidationResult> {
  return fetchJSON<ValidationResult>(`${DIRECT_API}/validate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scenarioId, windowHours }),
  });
}

// ── Route comparison ──

export async function runCompare(
  scenarioId: string,
  routes?: string[],
  solverTimeoutS: number = 600,
): Promise<CompareResponse> {
  return fetchJSON<CompareResponse>(`${DIRECT_API}/compare`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scenarioId, routes, solverTimeoutS }),
  });
}

// ── Sensitivity sweep (POST /sensitivity) ────────────────────────────
// Heavy: each value re-runs the full investment+operation LP, so it
// calls the backend DIRECTLY (Next dev-server proxy would time out).

export async function runSensitivity(
  scenarioId: string,
  param: string,
  values: number[],
): Promise<SensitivityResponse> {
  return fetchJSON<SensitivityResponse>(`${DIRECT_API}/sensitivity`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scenarioId, param, values }),
  });
}

// ── Deep financial analysis (S10 T3) ──

/**
 * Deep financial analysis — retrofit incremental vs do-nothing baseline
 * (auto-resolved ``{city}-legacy-001`` sibling) or full-NPV for new-build.
 * Heavy endpoint (1–2 investment LPs) → DIRECT_API, bypassing the Next dev
 * proxy 30s timeout.
 */
export async function runFinancialAnalysis(
  req: FinancialAnalysisRequest,
): Promise<FinancialAnalysisResponse> {
  return fetchJSON<FinancialAnalysisResponse>(`${DIRECT_API}/analysis/financials`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      scenarioId: req.scenarioId,
      baselineScenarioId: req.baselineScenarioId ?? null,
      discountRate: req.discountRate ?? null,
      horizonYears: req.horizonYears ?? 30,
    }),
  });
}

// ── Diagnostics ──

export async function runDiagnostics(scenarioId: string): Promise<DiagnosticsResponse> {
  return fetchJSON<DiagnosticsResponse>(`${DIRECT_API}/diagnostics`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scenarioId }),
  });
}
