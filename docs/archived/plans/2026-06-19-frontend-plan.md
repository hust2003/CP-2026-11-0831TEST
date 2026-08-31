# frontend/ — Next.js 16 Display Layer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the complete Next.js frontend — 5 pages, 9 chart components, 2 network components, 2 MPC components. Pages own state and call `lib/api.ts`; components are pure `(props) => JSX`.

**Architecture:** App Router pages manage all state (loading/error/data) and call `lib/api.ts`. Each page passes data slices as props to child components. Components never fetch. NetworkEditor and FlowAnimation communicate only through shared page state. Charts share types from `types/scenario.ts` but no common base class.

**Tech Stack:** Next.js 16 App Router, React 19, Recharts, Cytoscape.js, Tailwind CSS 4, TypeScript strict

**Prerequisites:** Node.js 22+, pnpm. Backend API running at `http://localhost:8000` (or `NEXT_PUBLIC_API_URL`).

---

## File Structure

```
frontend/
├── types/
│   └── scenario.ts              # Modify: add 14 component prop interfaces + update 3 response types
├── lib/
│   └── api.ts                   # Modify: align 6 function signatures with spec endpoints
├── app/
│   ├── layout.tsx               # Exists ✅ — root layout with metadata
│   ├── page.tsx                 # Create: navigation hub
│   ├── globals.css              # Exists ✅ — Tailwind import
│   ├── scenario/
│   │   └── page.tsx             # Create: scenario management
│   ├── optimize/
│   │   └── page.tsx             # Create: optimisation runner
│   ├── dashboard/
│   │   └── page.tsx             # Create: results dashboard
│   └── mpc/
│       └── page.tsx             # Create: MPC live demo
├── components/
│   ├── charts/
│   │   ├── index.ts             # Create: barrel export
│   │   ├── CapacityChart.tsx    # Create: bar chart per zone per technology
│   │   ├── DispatchChart.tsx    # Create: stacked area (24h typical day)
│   │   ├── CostChart.tsx        # Create: pie chart (CAPEX/fuel/electricity/carbon)
│   │   ├── EmissionChart.tsx    # Create: multi-scenario comparison bars
│   │   ├── StorageChart.tsx     # Create: SOC time series
│   │   ├── ParetoChart.tsx      # Create: interactive scatter
│   │   ├── SankeyChart.tsx      # Create: energy flow diagram
│   │   ├── LoadDurationChart.tsx # Create: load duration curve
│   │   └── HeatmapChart.tsx     # Create: source-load matching heatmap (deferred — complex grid)
│   ├── network/
│   │   ├── NetworkEditor.tsx    # Create: Cytoscape.js drag-drop pipe editor
│   │   └── FlowAnimation.tsx    # Create: WebGPU particle flow animation
│   └── mpc/
│       ├── MPCDashboard.tsx     # Create: 3-panel MPC display
│       └── MPCSlider.tsx        # Create: playback controls
```

**Design units:**
- `types/scenario.ts` — Pure interfaces, zero imports from components or lib. Consumed by all.
- `lib/api.ts` — Single HTTP entry point. Consumed by pages only.
- Pages — One per route. Own state, call api.ts, pass props down.
- Chart components — One file per chart. Props in, Recharts JSX out.
- Network components — Isolated: NetworkEditor edits topology, FlowAnimation renders it. No direct communication.
- MPC components — MPCDashboard displays, MPCSlider controls.

---

### Task 1: Update types/scenario.ts — add component props interfaces and align response types

**Files:**
- Modify: `frontend/types/scenario.ts`

**What changes:** Add 14 component props interfaces from spec §4. Update `OptimizeResult`, `ParetoPoint`, `MPCLog` to match spec §2.1 response schemas (add `CostBreakdown`, nested structures, etc.).

- [ ] **Step 1: Read current types/scenario.ts to confirm baseline**

Already read in session — currently 209 lines with 11 interfaces. The response types (`OptimizeResult`, `ParetoPoint`, `MPCLog`) use simplified shapes that don't match the spec.

- [ ] **Step 2: Replace the API response types section (§4) with spec-aligned versions**

Replace lines 169–208 (the `// 4. API response types` block) with:

```typescript
// ============================================================================
// 4. API response types — mirrors api/schemas.py
// ============================================================================

/** CAPEX/fuel/electricity/carbon cost breakdown. Mirrors ``CostBreakdown``. */
export interface CostBreakdown {
    capex: number;
    fuel: number;
    electricity: number;
    carbon: number;
    total: number;
}

/** Result of a single optimisation run. Mirrors ``OptimizeResult``. */
export interface OptimizeResult {
    scenarioId: string;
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
    dualValues: Record<string, number> | null;
    slackReport: Record<string, number> | null;
}

/** A single point on the Pareto front. Mirrors ``ParetoPoint``. */
export interface ParetoPoint {
    cost: number;
    emission: number;
    capacities: Record<string, Record<string, number>>;
    renewableShare: number;
    lcoh: number;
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
    soc: Record<string, Record<string, number>>;
}

/** MPC closed-loop simulation log. Mirrors ``MPCLog``. */
export interface MPCLog {
    scenarioId: string;
    mode: "lp" | "nn";
    timesteps: MPCTimestep[];
    metrics: MPCMetrics;
}
```

- [ ] **Step 3: Append component props interfaces per spec §4**

Append after the response types:

```typescript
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
    points: Array<{
        cost: number;
        emission: number;
        renewableShare: number;
        lcoh: number;
    }>;
    onPointClick?: (pointIndex: number) => void;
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
}

/** Props for HeatmapChart */
export interface HeatmapChartProps {
    demand: number[][];
    zoneIds: string[];
    timestepLabels: string[];
}

/** Props for NetworkEditor */
export interface NetworkEditorProps {
    zones: Array<{ id: string; name: string; lat?: number; lon?: number }>;
    pipes: PipeDef[];
    onPipesChange: (pipes: PipeDef[]) => void;
    violationHighlight?: Record<string, boolean>;   // {`from→to`: isViolating}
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
```

- [ ] **Step 4: Verify TypeScript compiles**

```bash
cd frontend && npx tsc --noEmit
```
Expected: zero errors (may have pre-existing errors in lib/api.ts — acceptable for this step; fix in Task 2)

- [ ] **Step 5: Commit**

```bash
git add frontend/types/scenario.ts
git commit -m "feat(frontend): add 14 component props interfaces + align response types with spec"
```

---

### Task 2: Update lib/api.ts — align function signatures with spec endpoints

**Files:**
- Modify: `frontend/lib/api.ts`

**What changes:** The existing `api.ts` has 6 functions but some parameter shapes don't match the spec. `runMPC` needs `nSteps` and `mode` params. `runOptimize` request body shape confirmed. `runPareto` needs `n_points` → `nPoints` mapping. Response types now use the updated interfaces from Task 1.

- [ ] **Step 1: Rewrite lib/api.ts with corrected signatures**

```typescript
/** FastAPI backend call wrapper — single fetch() exit point for the entire app. */

import type {
  Scenario,
  ScenarioMeta,
  OptimizeResult,
  ParetoPoint,
  MPCLog,
} from "@/types/scenario";

const BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function fetchJSON<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || `API error: ${res.status}`);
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

export async function runPareto(
  scenarioId: string,
  nPoints: number = 15
): Promise<{ scenario_id: string; points: ParetoPoint[]; n_filtered: number }> {
  return fetchJSON<{ scenario_id: string; points: ParetoPoint[]; n_filtered: number }>(
    `${BASE}/pareto`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ scenario_id: scenarioId, n_points: nPoints }),
    }
  );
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
```

- [ ] **Step 2: Verify TypeScript compiles**

```bash
cd frontend && npx tsc --noEmit
```
Expected: zero errors

- [ ] **Step 3: Commit**

```bash
git add frontend/lib/api.ts
git commit -m "fix(frontend): align api.ts function signatures with spec endpoints"
```

---

### Task 3: app/page.tsx — home navigation hub

**Files:**
- Create: `frontend/app/page.tsx`

- [ ] **Step 1: Write the page**

```typescript
"use client";

import Link from "next/link";

const PAGES = [
  {
    href: "/scenario",
    title: "场景管理",
    description: "创建、编辑和管理供热规划场景。支持预设选择、JSON 上传和表单编辑。",
  },
  {
    href: "/optimize",
    title: "优化计算",
    description: "一键触发投资与运行优化。实时进度显示，支持 Pareto 前沿计算。",
  },
  {
    href: "/dashboard",
    title: "结果仪表盘",
    description: "9 张交互图表：装机容量、调度、成本、排放、储热、Pareto、Sankey、负荷持续曲线、热力图。",
  },
  {
    href: "/mpc",
    title: "MPC 演示",
    description: "模型预测控制闭环仿真。3 面板实时显示 + 回放控件。",
  },
];

export default function HomePage() {
  return (
    <main className="min-h-screen bg-gray-50 p-8">
      <header className="mb-12 text-center">
        <h1 className="text-3xl font-bold text-gray-900">
          温故知新 · ThermaNexus
        </h1>
        <p className="mt-2 text-gray-600">
          面向供热格局变革的城镇供热源荷匹配与规划寻优平台
        </p>
      </header>

      <nav className="mx-auto grid max-w-4xl grid-cols-1 gap-6 sm:grid-cols-2">
        {PAGES.map((p) => (
          <Link
            key={p.href}
            href={p.href}
            className="block rounded-lg border border-gray-200 bg-white p-6 shadow-sm transition hover:shadow-md hover:border-blue-400"
          >
            <h2 className="text-xl font-semibold text-gray-900">{p.title}</h2>
            <p className="mt-2 text-sm text-gray-600">{p.description}</p>
          </Link>
        ))}
      </nav>
    </main>
  );
}
```

- [ ] **Step 2: Verify build and visually check**

```bash
cd frontend && npx tsc --noEmit && echo "TypeScript OK"
```
Expected: zero errors

- [ ] **Step 3: Commit**

```bash
git add frontend/app/page.tsx
git commit -m "feat(frontend): add home page with navigation hub"
```

---

### Task 4: app/scenario/page.tsx — scenario management

**Files:**
- Create: `frontend/app/scenario/page.tsx`

- [ ] **Step 1: Write the scenario management page**

```typescript
"use client";

import { useState, useEffect, useCallback } from "react";
import type { Scenario, ScenarioMeta } from "@/types/scenario";
import {
  listScenarios,
  getScenario,
  createScenario,
  updateScenario,
  deleteScenario,
} from "@/lib/api";

type PageState =
  | { phase: "loading" }
  | { phase: "error"; message: string }
  | { phase: "list"; scenarios: ScenarioMeta[] }
  | { phase: "editor"; scenario: Scenario; isNew: boolean }
  | { phase: "viewer"; scenario: Scenario };

export default function ScenarioPage() {
  const [state, setState] = useState<PageState>({ phase: "loading" });

  const loadList = useCallback(async () => {
    setState({ phase: "loading" });
    try {
      const scenarios = await listScenarios();
      setState({ phase: "list", scenarios });
    } catch (e) {
      setState({
        phase: "error",
        message: e instanceof Error ? e.message : "加载场景列表失败",
      });
    }
  }, []);

  useEffect(() => {
    loadList();
  }, [loadList]);

  const handleCreate = () => {
    // Start with empty scenario template
    const template: Scenario = {
      meta: {
        id: `scenario-${Date.now()}`,
        name: "新场景",
        description: "",
        basePreset: "",
        created: new Date().toISOString().slice(0, 10),
        tags: [],
      },
      spatial: {
        zones: [],
        network: { pipes: [], pumpMaxHeadM: 50, pumpEfficiency: 0.72 },
        heatSourceSites: [],
      },
      temporal: {
        heatingSeason: { start: "11-15", end: "03-01" },
        timeResolutionH: 1,
        nTypicalDays: 12,
      },
      comfort: { TMin: 18, TMax: 22 },
      economic: {
        discountRate: 0.05,
        fuelPrices: {
          naturalGasCNYPerMWh: 200,
          biomassCNYPerMWh: 180,
          coalCNYPerMWh: 120,
        },
        electricityPriceCNYPerMWh: 600,
        gridEmissionFactorTCO2PerMWh: 0.6,
        electricityPriceProfile: null,
        carbonPriceCNYPerTCO2: 0,
      },
      networkParams: {
        supplyTempC: 75,
        returnTempC: 45,
        groundTempC: 10,
        heatLossCoefficientWPerMKDefault: 0.6,
      },
      technologies: { sources: {}, storage: {} },
      optimization: { pareto: false, paretoPoints: 10, solverTimeoutS: 600 },
      demandSource: "physics",
    };
    setState({ phase: "editor", scenario: template, isNew: true });
  };

  const handleEdit = async (id: string) => {
    try {
      const scenario = await getScenario(id);
      setState({ phase: "editor", scenario, isNew: false });
    } catch (e) {
      setState({
        phase: "error",
        message: e instanceof Error ? e.message : "加载场景失败",
      });
    }
  };

  const handleSave = async (scenario: Scenario, isNew: boolean) => {
    try {
      if (isNew) {
        await createScenario(scenario);
      } else {
        await updateScenario(scenario.meta.id, scenario);
      }
      await loadList();
    } catch (e) {
      setState({
        phase: "error",
        message: e instanceof Error ? e.message : "保存失败",
      });
    }
  };

  const handleDelete = async (id: string) => {
    if (!confirm(`确定删除场景 "${id}"？`)) return;
    try {
      await deleteScenario(id);
      await loadList();
    } catch (e) {
      setState({
        phase: "error",
        message: e instanceof Error ? e.message : "删除失败",
      });
    }
  };

  const handleJSONUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        const scenario = JSON.parse(reader.result as string) as Scenario;
        await createScenario(scenario);
        await loadList();
      } catch (err) {
        setState({
          phase: "error",
          message: err instanceof Error ? err.message : "JSON 解析失败",
        });
      }
    };
    reader.readAsText(file);
  };

  // ── Render: loading ──
  if (state.phase === "loading") {
    return (
      <main className="p-8">
        <p className="text-gray-500">加载中...</p>
      </main>
    );
  }

  // ── Render: error ──
  if (state.phase === "error") {
    return (
      <main className="p-8">
        <div className="rounded border border-red-300 bg-red-50 p-4 text-red-700">
          {state.message}
        </div>
        <button onClick={loadList} className="mt-4 text-blue-600 underline">
          重试
        </button>
      </main>
    );
  }

  // ── Render: list ──
  if (state.phase === "list") {
    return (
      <main className="min-h-screen bg-gray-50 p-8">
        <div className="mx-auto max-w-4xl">
          <div className="mb-6 flex items-center justify-between">
            <h1 className="text-2xl font-bold">场景管理</h1>
            <div className="flex gap-3">
              <label className="cursor-pointer rounded bg-gray-600 px-4 py-2 text-white hover:bg-gray-700">
                上传 JSON
                <input
                  type="file"
                  accept=".json"
                  onChange={handleJSONUpload}
                  className="hidden"
                />
              </label>
              <button
                onClick={handleCreate}
                className="rounded bg-blue-600 px-4 py-2 text-white hover:bg-blue-700"
              >
                新建场景
              </button>
            </div>
          </div>

          {state.scenarios.length === 0 ? (
            <p className="text-gray-500">暂无场景。点击"新建场景"或上传 JSON 文件。</p>
          ) : (
            <div className="space-y-3">
              {state.scenarios.map((s) => (
                <div
                  key={s.id}
                  className="flex items-center justify-between rounded border bg-white p-4 shadow-sm"
                >
                  <div>
                    <h2 className="font-semibold">{s.name}</h2>
                    <p className="text-sm text-gray-500">
                      {s.id} · {s.description}
                    </p>
                    <div className="mt-1 flex gap-2">
                      {s.tags.map((t) => (
                        <span
                          key={t}
                          className="rounded bg-gray-100 px-2 py-0.5 text-xs text-gray-600"
                        >
                          {t}
                        </span>
                      ))}
                    </div>
                  </div>
                  <div className="flex gap-2">
                    <button
                      onClick={() => handleEdit(s.id)}
                      className="text-blue-600 hover:underline"
                    >
                      编辑
                    </button>
                    <button
                      onClick={() => handleDelete(s.id)}
                      className="text-red-600 hover:underline"
                    >
                      删除
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </main>
    );
  }

  // ── Render: editor ──
  if (state.phase === "editor") {
    return (
      <main className="min-h-screen bg-gray-50 p-8">
        <div className="mx-auto max-w-2xl">
          <h1 className="mb-6 text-2xl font-bold">
            {state.isNew ? "新建场景" : `编辑：${state.scenario.meta.name}`}
          </h1>
          <div className="rounded border bg-white p-6 shadow-sm">
            <p className="mb-4 text-gray-600">
              完整表单编辑器在 Sprint 3 实现。当前支持 JSON 文本编辑。
            </p>
            <textarea
              className="h-96 w-full rounded border p-3 font-mono text-sm"
              value={JSON.stringify(state.scenario, null, 2)}
              onChange={(e) => {
                try {
                  const parsed = JSON.parse(e.target.value) as Scenario;
                  setState({ phase: "editor", scenario: parsed, isNew: state.isNew });
                } catch {
                  // Allow editing even when temporarily invalid JSON
                }
              }}
            />
            <div className="mt-4 flex gap-3">
              <button
                onClick={() => handleSave(state.scenario, state.isNew)}
                className="rounded bg-blue-600 px-4 py-2 text-white hover:bg-blue-700"
              >
                保存
              </button>
              <button
                onClick={loadList}
                className="rounded border px-4 py-2 hover:bg-gray-50"
              >
                取消
              </button>
            </div>
          </div>
        </div>
      </main>
    );
  }

  // ── Render: viewer (fallback) ──
  return null;
}
```

- [ ] **Step 2: Verify TypeScript compiles**

```bash
cd frontend && npx tsc --noEmit
```
Expected: zero errors

- [ ] **Step 3: Commit**

```bash
git add frontend/app/scenario/page.tsx
git commit -m "feat(frontend): add scenario management page with CRUD + JSON upload"
```

---

### Task 5: app/optimize/page.tsx — optimisation runner

**Files:**
- Create: `frontend/app/optimize/page.tsx`

- [ ] **Step 1: Write the optimisation page**

```typescript
"use client";

import { useState } from "react";
import type { OptimizeResult, ScenarioMeta } from "@/types/scenario";
import { listScenarios, runOptimize } from "@/lib/api";

type PageState =
  | { phase: "idle"; scenarios: ScenarioMeta[] | null }
  | { phase: "loading_scenarios" }
  | { phase: "running"; scenarioId: string }
  | { phase: "result"; result: OptimizeResult }
  | { phase: "error"; message: string };

export default function OptimizePage() {
  const [state, setState] = useState<PageState>({ phase: "idle", scenarios: null });
  const [selectedId, setSelectedId] = useState<string>("");
  const [withPareto, setWithPareto] = useState(false);

  const loadScenarios = async () => {
    setState({ phase: "loading_scenarios" });
    try {
      const scenarios = await listScenarios();
      setState({ phase: "idle", scenarios });
    } catch (e) {
      setState({
        phase: "error",
        message: e instanceof Error ? e.message : "加载场景列表失败",
      });
    }
  };

  const handleRun = async () => {
    if (!selectedId) return;
    setState({ phase: "running", scenarioId: selectedId });
    try {
      const result = await runOptimize(selectedId, withPareto);
      setState({ phase: "result", result });
    } catch (e) {
      setState({
        phase: "error",
        message: e instanceof Error ? e.message : "优化失败",
      });
    }
  };

  // On first render, load scenarios if not loaded
  if (state.phase === "idle" && state.scenarios === null) {
    loadScenarios();
  }

  return (
    <main className="min-h-screen bg-gray-50 p-8">
      <div className="mx-auto max-w-4xl">
        <h1 className="mb-6 text-2xl font-bold">优化计算</h1>

        {/* Scenario selector */}
        <div className="mb-6 rounded border bg-white p-6 shadow-sm">
          <label className="mb-2 block font-semibold">选择场景</label>
          {state.phase === "loading_scenarios" ? (
            <p className="text-gray-500">加载场景列表...</p>
          ) : state.scenarios && state.scenarios.length > 0 ? (
            <select
              value={selectedId}
              onChange={(e) => setSelectedId(e.target.value)}
              className="w-full rounded border p-2"
            >
              <option value="">-- 选择场景 --</option>
              {state.scenarios.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} ({s.id})
                </option>
              ))}
            </select>
          ) : (
            <p className="text-gray-500">
              暂无可用的场景。请先在"场景管理"页面创建场景。
            </p>
          )}

          <label className="mt-4 flex items-center gap-2">
            <input
              type="checkbox"
              checked={withPareto}
              onChange={(e) => setWithPareto(e.target.checked)}
            />
            <span className="text-sm">同时计算 Pareto 前沿</span>
          </label>

          <button
            onClick={handleRun}
            disabled={!selectedId || state.phase === "running"}
            className="mt-4 rounded bg-blue-600 px-6 py-2 text-white hover:bg-blue-700 disabled:opacity-50"
          >
            {state.phase === "running" ? "求解中..." : "开始优化"}
          </button>
        </div>

        {/* Running indicator */}
        {state.phase === "running" && (
          <div className="rounded border border-blue-200 bg-blue-50 p-4 text-blue-700">
            正在求解场景 &quot;{state.scenarioId}&quot;...
            <div className="mt-2 h-2 w-full overflow-hidden rounded bg-blue-200">
              <div className="h-full animate-pulse bg-blue-500" style={{ width: "60%" }} />
            </div>
          </div>
        )}

        {/* Result */}
        {state.phase === "result" && (
          <div className="rounded border bg-white p-6 shadow-sm">
            <h2 className="mb-4 text-xl font-semibold">优化结果</h2>

            <div
              className={`mb-4 inline-block rounded px-3 py-1 text-sm font-medium ${
                state.result.status === "optimal"
                  ? "bg-green-100 text-green-700"
                  : state.result.status === "infeasible"
                  ? "bg-red-100 text-red-700"
                  : "bg-yellow-100 text-yellow-700"
              }`}
            >
              {state.result.status === "optimal"
                ? "最优解"
                : state.result.status === "infeasible"
                ? "不可行"
                : state.result.status}
            </div>

            <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
              <div>
                <dt className="text-sm text-gray-500">目标函数</dt>
                <dd className="text-lg font-semibold">
                  {state.result.objective != null
                    ? `${(state.result.objective / 1e4).toFixed(1)} 万元`
                    : "—"}
                </dd>
              </div>
              <div>
                <dt className="text-sm text-gray-500">求解耗时</dt>
                <dd className="text-lg font-semibold">
                  {state.result.solverTimeS.toFixed(2)} s
                </dd>
              </div>
              <div>
                <dt className="text-sm text-gray-500">LCOH</dt>
                <dd className="text-lg font-semibold">
                  {state.result.lcohCnyPerMwh != null
                    ? `${state.result.lcohCnyPerMwh.toFixed(0)} CNY/MWh`
                    : "—"}
                </dd>
              </div>
              <div>
                <dt className="text-sm text-gray-500">总排放</dt>
                <dd className="text-lg font-semibold">
                  {state.result.totalEmissionTco2 != null
                    ? `${(state.result.totalEmissionTco2 / 1e4).toFixed(1)} 万 tCO₂`
                    : "—"}
                </dd>
              </div>
              <div>
                <dt className="text-sm text-gray-500">可再生能源占比</dt>
                <dd className="text-lg font-semibold">
                  {state.result.renewableShare != null
                    ? `${(state.result.renewableShare * 100).toFixed(1)}%`
                    : "—"}
                </dd>
              </div>
            </dl>

            {state.result.costBreakdown && (
              <div className="mt-6">
                <h3 className="mb-2 font-semibold">成本分解</h3>
                <div className="grid grid-cols-5 gap-2 text-center text-sm">
                  {[
                    ["CAPEX", state.result.costBreakdown.capex],
                    ["燃料", state.result.costBreakdown.fuel],
                    ["电力", state.result.costBreakdown.electricity],
                    ["碳", state.result.costBreakdown.carbon],
                    ["合计", state.result.costBreakdown.total],
                  ].map(([label, value]) => (
                    <div key={label} className="rounded bg-gray-100 p-2">
                      <div className="text-gray-500">{label}</div>
                      <div className="font-semibold">
                        {(value as number / 1e4).toFixed(0)} 万
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {/* Error */}
        {state.phase === "error" && (
          <div className="rounded border border-red-300 bg-red-50 p-4 text-red-700">
            {state.message}
          </div>
        )}
      </div>
    </main>
  );
}
```

- [ ] **Step 2: Verify TypeScript compiles**

```bash
cd frontend && npx tsc --noEmit
```
Expected: zero errors

- [ ] **Step 3: Commit**

```bash
git add frontend/app/optimize/page.tsx
git commit -m "feat(frontend): add optimisation runner page"
```

---

### Task 6: app/dashboard/page.tsx — results dashboard

**Files:**
- Create: `frontend/app/dashboard/page.tsx`

- [ ] **Step 1: Write the dashboard page**

```typescript
"use client";

import { useState } from "react";
import type { OptimizeResult, ScenarioMeta } from "@/types/scenario";
import { listScenarios, runOptimize } from "@/lib/api";
import { CapacityChart } from "@/components/charts/CapacityChart";
import { CostChart } from "@/components/charts/CostChart";

type PageState =
  | { phase: "idle" }
  | { phase: "loading" }
  | { phase: "result"; result: OptimizeResult }
  | { phase: "error"; message: string };

export default function DashboardPage() {
  const [state, setState] = useState<PageState>({ phase: "idle" });
  const [selectedId, setSelectedId] = useState("");

  const handleRun = async () => {
    if (!selectedId) return;
    setState({ phase: "loading" });
    try {
      const result = await runOptimize(selectedId);
      setState({ phase: "result", result });
    } catch (e) {
      setState({
        phase: "error",
        message: e instanceof Error ? e.message : "加载失败",
      });
    }
  };

  // ── Idle: prompt to select and run ──
  if (state.phase === "idle") {
    return (
      <main className="min-h-screen bg-gray-50 p-8">
        <div className="mx-auto max-w-4xl">
          <h1 className="mb-6 text-2xl font-bold">结果仪表盘</h1>
          <div className="rounded border bg-white p-6 shadow-sm">
            <p className="mb-4 text-gray-600">
              选择一个已优化场景查看结果，或输入场景 ID 直接加载。
            </p>
            <div className="flex gap-3">
              <input
                type="text"
                value={selectedId}
                onChange={(e) => setSelectedId(e.target.value)}
                placeholder="场景 ID，如 default-001"
                className="flex-1 rounded border p-2"
              />
              <button
                onClick={handleRun}
                disabled={!selectedId}
                className="rounded bg-blue-600 px-6 py-2 text-white hover:bg-blue-700 disabled:opacity-50"
              >
                加载
              </button>
            </div>
          </div>
        </div>
      </main>
    );
  }

  // ── Loading ──
  if (state.phase === "loading") {
    return (
      <main className="p-8">
        <p className="text-gray-500">加载优化结果...</p>
      </main>
    );
  }

  // ── Error ──
  if (state.phase === "error") {
    return (
      <main className="p-8">
        <div className="rounded border border-red-300 bg-red-50 p-4 text-red-700">
          {state.message}
        </div>
      </main>
    );
  }

  // ── Result: render chart grid ──
  const { result } = state;
  const zoneIds = Object.keys(result.capacities[Object.keys(result.capacities)[0]] || {});
  const sourceIds = Object.keys(result.capacities);

  return (
    <main className="min-h-screen bg-gray-50 p-8">
      <h1 className="mb-6 text-2xl font-bold">结果仪表盘</h1>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <section className="rounded border bg-white p-4 shadow-sm">
          <h2 className="mb-3 text-lg font-semibold">装机容量</h2>
          <CapacityChart
            capacities={result.capacities}
            zoneIds={zoneIds}
            sourceIds={sourceIds}
          />
        </section>

        {result.costBreakdown && (
          <section className="rounded border bg-white p-4 shadow-sm">
            <h2 className="mb-3 text-lg font-semibold">成本构成</h2>
            <CostChart costBreakdown={result.costBreakdown} />
          </section>
        )}

        {/* Remaining 7 charts are wired in Tasks 8 — they render null until implemented */}
        <section className="rounded border bg-white p-4 shadow-sm">
          <h2 className="mb-3 text-lg font-semibold">调度出力</h2>
          <p className="text-sm text-gray-400">图表组件待 Task 8 实现</p>
        </section>

        <section className="rounded border bg-white p-4 shadow-sm">
          <h2 className="mb-3 text-lg font-semibold">储热状态</h2>
          <p className="text-sm text-gray-400">图表组件待 Task 8 实现</p>
        </section>

        <section className="rounded border bg-white p-4 shadow-sm">
          <h2 className="mb-3 text-lg font-semibold">排放对比</h2>
          <p className="text-sm text-gray-400">图表组件待 Task 8 实现</p>
        </section>

        <section className="rounded border bg-white p-4 shadow-sm">
          <h2 className="mb-3 text-lg font-semibold">Pareto 前沿</h2>
          <p className="text-sm text-gray-400">图表组件待 Task 8 实现</p>
        </section>

        <section className="rounded border bg-white p-4 shadow-sm">
          <h2 className="mb-3 text-lg font-semibold">能流 Sankey</h2>
          <p className="text-sm text-gray-400">图表组件待 Task 8 实现</p>
        </section>

        <section className="rounded border bg-white p-4 shadow-sm">
          <h2 className="mb-3 text-lg font-semibold">负荷持续曲线</h2>
          <p className="text-sm text-gray-400">图表组件待 Task 8 实现</p>
        </section>

        <section className="rounded border bg-white p-4 shadow-sm lg:col-span-2">
          <h2 className="mb-3 text-lg font-semibold">源荷匹配热力图</h2>
          <p className="text-sm text-gray-400">图表组件待 Task 8 实现</p>
        </section>
      </div>
    </main>
  );
}
```

- [ ] **Step 2: Verify TypeScript compiles (expect import errors for charts not yet created)**

```bash
cd frontend && npx tsc --noEmit 2>&1 | head -20
```
Expected: import errors for `@/components/charts/CapacityChart` and `CostChart` — these don't exist yet. This is expected; they're created in Task 8. The page serves as the integration scaffold.

- [ ] **Step 3: Commit**

```bash
git add frontend/app/dashboard/page.tsx
git commit -m "feat(frontend): add dashboard page with chart grid scaffold"
```

---

### Task 7: app/mpc/page.tsx — MPC live demo

**Files:**
- Create: `frontend/app/mpc/page.tsx`

- [ ] **Step 1: Write the MPC page**

```typescript
"use client";

import { useState, useRef, useCallback, useEffect } from "react";
import type { MPCLog } from "@/types/scenario";
import { runMPC } from "@/lib/api";
import { MPCDashboard } from "@/components/mpc/MPCDashboard";
import { MPCSlider } from "@/components/mpc/MPCSlider";

type PageState =
  | { phase: "idle" }
  | { phase: "running" }
  | { phase: "playing"; log: MPCLog }
  | { phase: "error"; message: string };

export default function MPCPage() {
  const [state, setState] = useState<PageState>({ phase: "idle" });
  const [scenarioId, setScenarioId] = useState("");
  const [nSteps, setNSteps] = useState(168);
  const [mode, setMode] = useState<"lp" | "nn">("lp");
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [currentStep, setCurrentStep] = useState(0);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const handleRun = async () => {
    if (!scenarioId) return;
    setState({ phase: "running" });
    try {
      const log = await runMPC(scenarioId, nSteps, mode);
      setState({ phase: "playing", log });
      setCurrentStep(0);
    } catch (e) {
      setState({
        phase: "error",
        message: e instanceof Error ? e.message : "MPC 仿真失败",
      });
    }
  };

  // Playback timer
  useEffect(() => {
    if (state.phase !== "playing") return;
    if (playing) {
      const intervalMs = 1000 / speed;
      timerRef.current = setInterval(() => {
        setCurrentStep((prev) => {
          if (prev >= state.log.timesteps.length - 1) {
            setPlaying(false);
            return prev;
          }
          return prev + 1;
        });
      }, intervalMs);
    }
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, [playing, speed, state]);

  const totalSteps =
    state.phase === "playing" ? state.log.timesteps.length : 0;

  return (
    <main className="min-h-screen bg-gray-50 p-8">
      <div className="mx-auto max-w-6xl">
        <h1 className="mb-6 text-2xl font-bold">MPC 闭环仿真</h1>

        {/* Controls */}
        {state.phase !== "playing" && (
          <div className="mb-6 rounded border bg-white p-6 shadow-sm">
            <div className="mb-4 flex flex-wrap gap-4">
              <div>
                <label className="mb-1 block text-sm font-semibold">场景 ID</label>
                <input
                  type="text"
                  value={scenarioId}
                  onChange={(e) => setScenarioId(e.target.value)}
                  placeholder="default-001"
                  className="rounded border p-2"
                />
              </div>
              <div>
                <label className="mb-1 block text-sm font-semibold">步数</label>
                <input
                  type="number"
                  value={nSteps}
                  onChange={(e) => setNSteps(Number(e.target.value))}
                  min={1}
                  max={8760}
                  className="w-24 rounded border p-2"
                />
              </div>
              <div>
                <label className="mb-1 block text-sm font-semibold">模式</label>
                <select
                  value={mode}
                  onChange={(e) => setMode(e.target.value as "lp" | "nn")}
                  className="rounded border p-2"
                >
                  <option value="lp">LP (精确)</option>
                  <option value="nn">NN (加速)</option>
                </select>
              </div>
            </div>
            <button
              onClick={handleRun}
              disabled={!scenarioId || state.phase === "running"}
              className="rounded bg-blue-600 px-6 py-2 text-white hover:bg-blue-700 disabled:opacity-50"
            >
              {state.phase === "running" ? "仿真中..." : "开始仿真"}
            </button>
          </div>
        )}

        {/* Running indicator */}
        {state.phase === "running" && (
          <div className="rounded border border-blue-200 bg-blue-50 p-4 text-blue-700">
            正在运行 MPC 闭环仿真...（{nSteps} 步，{mode} 模式）
          </div>
        )}

        {/* MPC playback */}
        {state.phase === "playing" && (
          <div className="space-y-4">
            <MPCSlider
              playing={playing}
              speed={speed}
              currentStep={currentStep}
              totalSteps={totalSteps}
              onPlayPause={() => setPlaying(!playing)}
              onSpeedChange={setSpeed}
              onStepChange={setCurrentStep}
            />

            <div className="grid grid-cols-3 gap-2 text-center text-sm">
              <div className="rounded bg-white p-2 shadow-sm">
                <span className="text-gray-500">总成本</span>
                <span className="ml-2 font-semibold">
                  {(state.log.metrics.totalCost / 1e4).toFixed(1)} 万元
                </span>
              </div>
              <div className="rounded bg-white p-2 shadow-sm">
                <span className="text-gray-500">总排放</span>
                <span className="ml-2 font-semibold">
                  {state.log.metrics.totalEmission.toFixed(1)} tCO₂
                </span>
              </div>
              <div className="rounded bg-white p-2 shadow-sm">
                <span className="text-gray-500">遗憾度</span>
                <span className="ml-2 font-semibold">
                  {state.log.metrics.regretPct.toFixed(2)}%
                </span>
              </div>
            </div>

            <MPCDashboard
              timesteps={state.log.timesteps}
              currentStep={currentStep}
              zoneIds={Object.keys(
                state.log.timesteps[0]?.indoorTemp || {}
              )}
              sourceIds={Object.keys(
                state.log.timesteps[0]?.executed || {}
              )}
              storageIds={Object.keys(
                state.log.timesteps[0]?.soc || {}
              )}
            />
          </div>
        )}

        {/* Error */}
        {state.phase === "error" && (
          <div className="rounded border border-red-300 bg-red-50 p-4 text-red-700">
            {state.message}
          </div>
        )}
      </div>
    </main>
  );
}
```

- [ ] **Step 2: Commit**

```bash
git add frontend/app/mpc/page.tsx
git commit -m "feat(frontend): add MPC demo page with playback controls"
```

---

### Task 8: components/charts/ — 9 chart components

**Files:**
- Create: `frontend/components/charts/CapacityChart.tsx`
- Create: `frontend/components/charts/DispatchChart.tsx`
- Create: `frontend/components/charts/CostChart.tsx`
- Create: `frontend/components/charts/EmissionChart.tsx`
- Create: `frontend/components/charts/StorageChart.tsx`
- Create: `frontend/components/charts/ParetoChart.tsx`
- Create: `frontend/components/charts/SankeyChart.tsx`
- Create: `frontend/components/charts/LoadDurationChart.tsx`
- Create: `frontend/components/charts/HeatmapChart.tsx`
- Create: `frontend/components/charts/index.ts`
- Modify: `frontend/app/dashboard/page.tsx` (wire all 9 charts)

Each chart is an independent file. All follow the same pattern: import Recharts, define `Props` interface from types, return `<ResponsiveContainer><RechartsComponent data={...} /></ResponsiveContainer>`.

- [ ] **Step 1: Install Recharts**

```bash
cd frontend && pnpm add recharts
```

- [ ] **Step 2: Write CapacityChart.tsx**

```typescript
"use client";

import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ResponsiveContainer,
} from "recharts";
import type { CapacityChartProps } from "@/types/scenario";

export function CapacityChart({ capacities, zoneIds, sourceIds }: CapacityChartProps) {
  if (zoneIds.length === 0 || sourceIds.length === 0) {
    return <p className="text-sm text-gray-400">无数据</p>;
  }

  // Transform: {source: {zone: MW}} → [{zone: "zone_a", coal_chp: 500, ...}, ...]
  const data = zoneIds.map((zone) => {
    const row: Record<string, number | string> = { zone };
    for (const src of sourceIds) {
      row[src] = capacities[src]?.[zone] ?? 0;
    }
    return row;
  });

  const COLORS = ["#3b82f6", "#ef4444", "#10b981", "#f59e0b", "#8b5cf6", "#ec4899", "#06b6d4", "#84cc16"];

  return (
    <ResponsiveContainer width="100%" height={300}>
      <BarChart data={data}>
        <CartesianGrid strokeDasharray="3 3" />
        <XAxis dataKey="zone" />
        <YAxis label={{ value: "MW", angle: -90, position: "insideLeft" }} />
        <Tooltip />
        <Legend />
        {sourceIds.map((src, i) => (
          <Bar key={src} dataKey={src} fill={COLORS[i % COLORS.length]} name={src} />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}
```

- [ ] **Step 3: Write DispatchChart.tsx**

```typescript
"use client";

import {
  AreaChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ResponsiveContainer,
} from "recharts";
import type { DispatchChartProps } from "@/types/scenario";

export function DispatchChart({
  dispatch,
  zoneIds,
  sourceIds,
  timestepLabels,
}: DispatchChartProps) {
  if (zoneIds.length === 0 || sourceIds.length === 0 || timestepLabels.length === 0) {
    return <p className="text-sm text-gray-400">无数据</p>;
  }

  // Aggregate dispatch across zones, then build per-timestep rows
  const data = timestepLabels.map((label, t) => {
    const row: Record<string, number | string> = { time: label };
    for (const src of sourceIds) {
      let sum = 0;
      for (const zone of zoneIds) {
        sum += dispatch[src]?.[zone]?.[t] ?? 0;
      }
      row[src] = sum;
    }
    return row;
  });

  const COLORS = ["#3b82f6", "#ef4444", "#10b981", "#f59e0b", "#8b5cf6", "#ec4899", "#06b6d4", "#84cc16"];

  return (
    <ResponsiveContainer width="100%" height={300}>
      <AreaChart data={data}>
        <CartesianGrid strokeDasharray="3 3" />
        <XAxis dataKey="time" />
        <YAxis label={{ value: "MW", angle: -90, position: "insideLeft" }} />
        <Tooltip />
        <Legend />
        {sourceIds.map((src, i) => (
          <Area
            key={src}
            type="monotone"
            dataKey={src}
            stackId="1"
            fill={COLORS[i % COLORS.length]}
            stroke={COLORS[i % COLORS.length]}
            name={src}
          />
        ))}
      </AreaChart>
    </ResponsiveContainer>
  );
}
```

- [ ] **Step 4: Write CostChart.tsx**

```typescript
"use client";

import { PieChart, Pie, Cell, Tooltip, Legend, ResponsiveContainer } from "recharts";
import type { CostChartProps } from "@/types/scenario";

const COLORS = ["#3b82f6", "#f59e0b", "#10b981", "#ef4444"];

export function CostChart({ costBreakdown }: CostChartProps) {
  const data = [
    { name: "CAPEX", value: costBreakdown.capex },
    { name: "燃料", value: costBreakdown.fuel },
    { name: "电力", value: costBreakdown.electricity },
    { name: "碳", value: costBreakdown.carbon },
  ].filter((d) => d.value > 0);

  if (data.length === 0) {
    return <p className="text-sm text-gray-400">无成本数据</p>;
  }

  return (
    <ResponsiveContainer width="100%" height={300}>
      <PieChart>
        <Pie
          data={data}
          cx="50%"
          cy="50%"
          outerRadius={100}
          dataKey="value"
          label={({ name, percent }) =>
            `${name} ${(percent * 100).toFixed(0)}%`
          }
        >
          {data.map((_, i) => (
            <Cell key={i} fill={COLORS[i % COLORS.length]} />
          ))}
        </Pie>
        <Tooltip formatter={(value: number) => `${(value / 1e4).toFixed(1)} 万元`} />
        <Legend />
      </PieChart>
    </ResponsiveContainer>
  );
}
```

- [ ] **Step 5: Write EmissionChart.tsx**

```typescript
"use client";

import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ResponsiveContainer,
} from "recharts";
import type { EmissionChartProps } from "@/types/scenario";

export function EmissionChart({ scenarios }: EmissionChartProps) {
  if (scenarios.length === 0) {
    return <p className="text-sm text-gray-400">无数据</p>;
  }

  const data = scenarios.map((s) => ({
    name: s.name,
    "排放 (万 tCO₂)": s.totalEmissionTco2 / 1e4,
    "排放强度 (tCO₂/MWh)": s.emissionIntensity,
  }));

  return (
    <ResponsiveContainer width="100%" height={300}>
      <BarChart data={data}>
        <CartesianGrid strokeDasharray="3 3" />
        <XAxis dataKey="name" />
        <YAxis />
        <Tooltip />
        <Legend />
        <Bar dataKey="排放 (万 tCO₂)" fill="#ef4444" />
        <Bar dataKey="排放强度 (tCO₂/MWh)" fill="#f59e0b" />
      </BarChart>
    </ResponsiveContainer>
  );
}
```

- [ ] **Step 6: Write StorageChart.tsx**

```typescript
"use client";

import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ResponsiveContainer,
} from "recharts";
import type { StorageChartProps } from "@/types/scenario";

export function StorageChart({
  storageSoc,
  storageIds,
  zoneIds,
  timestepLabels,
}: StorageChartProps) {
  if (storageIds.length === 0 || zoneIds.length === 0 || timestepLabels.length === 0) {
    return <p className="text-sm text-gray-400">无数据</p>;
  }

  // Aggregate across zones, one line per storage × zone
  const data = timestepLabels.map((label, t) => {
    const row: Record<string, number | string> = { time: label };
    for (const stor of storageIds) {
      for (const zone of zoneIds) {
        const key = `${stor}·${zone}`;
        row[key] = storageSoc[stor]?.[zone]?.[t] ?? 0;
      }
    }
    return row;
  });

  const keys = storageIds.flatMap((stor) =>
    zoneIds.map((zone) => `${stor}·${zone}`)
  );

  const COLORS = ["#3b82f6", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6", "#ec4899"];

  return (
    <ResponsiveContainer width="100%" height={300}>
      <LineChart data={data}>
        <CartesianGrid strokeDasharray="3 3" />
        <XAxis dataKey="time" />
        <YAxis label={{ value: "MWh", angle: -90, position: "insideLeft" }} />
        <Tooltip />
        <Legend />
        {keys.map((key, i) => (
          <Line
            key={key}
            type="monotone"
            dataKey={key}
            stroke={COLORS[i % COLORS.length]}
            dot={false}
            name={key}
          />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}
```

- [ ] **Step 7: Write ParetoChart.tsx**

```typescript
"use client";

import {
  ScatterChart,
  Scatter,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  ZAxis,
} from "recharts";
import type { ParetoChartProps } from "@/types/scenario";

export function ParetoChart({ points, onPointClick }: ParetoChartProps) {
  if (points.length === 0) {
    return <p className="text-sm text-gray-400">无 Pareto 数据</p>;
  }

  const data = points.map((p, i) => ({
    x: p.emission / 1e4,
    y: p.cost / 1e4,
    z: Math.max(p.renewableShare * 50, 10),
    index: i,
    lcoh: p.lcoh,
    ren: p.renewableShare,
  }));

  return (
    <ResponsiveContainer width="100%" height={300}>
      <ScatterChart>
        <CartesianGrid strokeDasharray="3 3" />
        <XAxis
          dataKey="x"
          name="排放"
          unit=" 万 tCO₂"
          label={{ value: "排放 (万 tCO₂)", position: "bottom" }}
        />
        <YAxis
          dataKey="y"
          name="成本"
          unit=" 万元"
          label={{ value: "成本 (万元)", angle: -90, position: "insideLeft" }}
        />
        <ZAxis dataKey="z" range={[30, 200]} />
        <Tooltip
          formatter={(value: number, name: string) => {
            if (name === "排放") return `${value.toFixed(1)} 万 tCO₂`;
            if (name === "成本") return `${value.toFixed(1)} 万元`;
            return value;
          }}
        />
        <Scatter
          data={data}
          fill="#3b82f6"
          onClick={(e) => {
            if (onPointClick && e?.index != null) onPointClick(e.index);
          }}
          cursor={onPointClick ? "pointer" : "default"}
        />
      </ScatterChart>
    </ResponsiveContainer>
  );
}
```

- [ ] **Step 8: Write SankeyChart.tsx**

```typescript
"use client";

import type { SankeyChartProps } from "@/types/scenario";

/** Minimal Sankey diagram using SVG rects and paths — no external dependency. */
export function SankeyChart({ flows }: SankeyChartProps) {
  if (flows.length === 0) {
    return <p className="text-sm text-gray-400">无数据</p>;
  }

  // Collect unique nodes
  const sources = [...new Set(flows.map((f) => f.source))];
  const targets = [...new Set(flows.map((f) => f.target))];

  const sourceY = 20;
  const targetY = 260;

  return (
    <svg viewBox="0 0 600 300" className="w-full">
      {sources.map((src, i) => {
        const x = 50 + i * 120;
        const outFlows = flows.filter((f) => f.source === src);
        const totalOut = outFlows.reduce((s, f) => s + f.value, 0) || 1;
        let y = sourceY;

        return (
          <g key={src}>
            <rect
              x={x}
              y={sourceY}
              width={40}
              height={Math.max(totalOut / 100, 5)}
              fill="#3b82f6"
              rx={3}
            />
            <text x={x + 45} y={sourceY + 12} className="text-xs fill-gray-700">
              {src}
            </text>
            {outFlows.map((f) => {
              const tIdx = targets.indexOf(f.target);
              const tx = 50 + tIdx * 120;
              const h = Math.max(f.value / 100, 3);
              const yStart = y;
              y += h + 2;

              return (
                <path
                  key={`${f.source}→${f.target}`}
                  d={`M ${x + 40} ${yStart + h / 2} C ${(x + tx + 40) / 2} ${yStart + h / 2}, ${(x + tx + 40) / 2} ${targetY + h / 2}, ${tx} ${targetY + h / 2}`}
                  fill="none"
                  stroke="#93c5fd"
                  strokeWidth={h}
                  opacity={0.6}
                />
              );
            })}
          </g>
        );
      })}

      {targets.map((tgt, i) => {
        const x = 50 + i * 120;
        const inFlows = flows.filter((f) => f.target === tgt);
        const totalIn = inFlows.reduce((s, f) => s + f.value, 0) || 1;

        return (
          <g key={tgt}>
            <rect
              x={x}
              y={targetY}
              width={40}
              height={Math.max(totalIn / 100, 5)}
              fill="#10b981"
              rx={3}
            />
            <text x={x + 45} y={targetY + 12} className="text-xs fill-gray-700">
              {tgt}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
```

- [ ] **Step 9: Write LoadDurationChart.tsx**

```typescript
"use client";

import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ResponsiveContainer,
} from "recharts";
import type { LoadDurationChartProps } from "@/types/scenario";

export function LoadDurationChart({ demand, zoneIds }: LoadDurationChartProps) {
  if (zoneIds.length === 0 || demand.length === 0) {
    return <p className="text-sm text-gray-400">无数据</p>;
  }

  // Aggregate across zones, sort descending
  const nT = demand[0]?.length ?? 0;
  const aggregated: number[] = [];
  for (let t = 0; t < nT; t++) {
    let sum = 0;
    for (let z = 0; z < zoneIds.length; z++) {
      sum += demand[z]?.[t] ?? 0;
    }
    aggregated.push(sum);
  }
  aggregated.sort((a, b) => b - a);

  const data = aggregated.map((val, i) => ({
    hour: i + 1,
    demand: val,
  }));

  return (
    <ResponsiveContainer width="100%" height={300}>
      <LineChart data={data}>
        <CartesianGrid strokeDasharray="3 3" />
        <XAxis
          dataKey="hour"
          label={{ value: "小时 (排序)", position: "bottom" }}
        />
        <YAxis
          label={{ value: "MW", angle: -90, position: "insideLeft" }}
        />
        <Tooltip />
        <Legend />
        <Line
          type="stepAfter"
          dataKey="demand"
          stroke="#3b82f6"
          dot={false}
          name="负荷"
        />
      </LineChart>
    </ResponsiveContainer>
  );
}
```

- [ ] **Step 10: Write HeatmapChart.tsx**

```typescript
"use client";

import type { HeatmapChartProps } from "@/types/scenario";

/** Minimal heatmap using an HTML table with color scale. No canvas dependency. */
export function HeatmapChart({ demand, zoneIds, timestepLabels }: HeatmapChartProps) {
  if (zoneIds.length === 0 || demand.length === 0 || timestepLabels.length === 0) {
    return <p className="text-sm text-gray-400">无数据</p>;
  }

  // Find min/max for color scale
  let minVal = Infinity;
  let maxVal = -Infinity;
  for (let z = 0; z < zoneIds.length; z++) {
    const row = demand[z];
    if (!row) continue;
    for (let t = 0; t < row.length; t++) {
      const v = row[t] ?? 0;
      if (v < minVal) minVal = v;
      if (v > maxVal) maxVal = v;
    }
  }
  if (!isFinite(minVal)) minVal = 0;
  if (!isFinite(maxVal)) maxVal = 1;

  // Downsample for display: max 200 cols, 30 rows
  const colStep = Math.max(1, Math.floor(timestepLabels.length / 200));
  const displayLabels = timestepLabels.filter((_, i) => i % colStep === 0);

  function colorFor(val: number): string {
    const t = maxVal > minVal ? (val - minVal) / (maxVal - minVal) : 0.5;
    // Blue (cold) → Red (hot)
    const r = Math.round(255 * t);
    const b = Math.round(255 * (1 - t));
    return `rgb(${r}, 50, ${b})`;
  }

  return (
    <div className="overflow-x-auto">
      <table className="border-collapse text-xs">
        <thead>
          <tr>
            <th className="sticky left-0 bg-white p-1 text-left">区域</th>
            {displayLabels.map((label, i) => (
              <th key={i} className="p-1 text-gray-500" style={{ writingMode: "vertical-rl" }}>
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {zoneIds.map((zone, z) => (
            <tr key={zone}>
              <td className="sticky left-0 bg-white p-1 font-medium">{zone}</td>
              {displayLabels.map((_, di) => {
                const t = di * colStep;
                const val = demand[z]?.[t] ?? 0;
                return (
                  <td
                    key={di}
                    className="h-5 w-5 border border-gray-100"
                    style={{ backgroundColor: colorFor(val) }}
                    title={`${zone} @ t${t}: ${val.toFixed(1)} MW`}
                  />
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
```

- [ ] **Step 11: Write components/charts/index.ts (barrel export)**

```typescript
export { CapacityChart } from "./CapacityChart";
export { DispatchChart } from "./DispatchChart";
export { CostChart } from "./CostChart";
export { EmissionChart } from "./EmissionChart";
export { StorageChart } from "./StorageChart";
export { ParetoChart } from "./ParetoChart";
export { SankeyChart } from "./SankeyChart";
export { LoadDurationChart } from "./LoadDurationChart";
export { HeatmapChart } from "./HeatmapChart";
```

- [ ] **Step 12: Verify TypeScript compiles**

```bash
cd frontend && npx tsc --noEmit
```
Expected: zero errors (all chart imports now resolve)

- [ ] **Step 13: Commit**

```bash
git add frontend/components/charts/ frontend/package.json frontend/pnpm-lock.yaml
git commit -m "feat(frontend): add 9 chart components (Recharts + SVG)"
```

---

### Task 9: components/network/NetworkEditor.tsx — Cytoscape.js pipe editor

**Files:**
- Create: `frontend/components/network/NetworkEditor.tsx`
- Modify: `frontend/package.json` (add cytoscape dep)

- [ ] **Step 1: Install Cytoscape.js**

```bash
cd frontend && pnpm add cytoscape @types/cytoscape
```

- [ ] **Step 2: Write NetworkEditor.tsx**

```typescript
"use client";

import { useEffect, useRef, useCallback } from "react";
import cytoscape, { type Core } from "cytoscape";
import type { NetworkEditorProps, PipeDef } from "@/types/scenario";

export function NetworkEditor({
  zones,
  pipes,
  onPipesChange,
  violationHighlight,
}: NetworkEditorProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);

  // Initialise Cytoscape
  useEffect(() => {
    if (!containerRef.current) return;

    const elements: cytoscape.ElementDefinition[] = [
      ...zones.map((z) => ({
        data: { id: z.id, label: z.name },
        classes: "zone",
      })),
      ...pipes.map((p, i) => ({
        data: {
          id: `pipe-${i}`,
          source: p.fromZone,
          target: p.toZone,
          label: `${p.lengthM}m`,
        },
        classes: p.isExisting ? "pipe existing" : "pipe",
      })),
    ];

    const cy = cytoscape({
      container: containerRef.current,
      elements,
      style: [
        {
          selector: ".zone",
          style: {
            "background-color": "#3b82f6",
            label: "data(label)",
            color: "#fff",
            "font-size": "12px",
            "text-valign": "center",
            width: 60,
            height: 60,
          },
        },
        {
          selector: ".pipe",
          style: {
            width: 3,
            "line-color": "#94a3b8",
            "target-arrow-color": "#94a3b8",
            "target-arrow-shape": "triangle",
            "curve-style": "bezier",
            label: "data(label)",
            "font-size": "10px",
            "text-rotation": "autorotate",
          },
        },
        {
          selector: ".pipe.existing",
          style: {
            "line-color": "#64748b",
            width: 4,
          },
        },
      ],
      layout: { name: "circle" },
    });

    cyRef.current = cy;

    return () => {
      cy.destroy();
    };
  }, [zones, pipes]);

  // Violation highlight
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy || !violationHighlight) return;

    cy.edges().forEach((edge) => {
      const key = `${edge.source().id()}→${edge.target().id()}`;
      const altKey = `${edge.target().id()}→${edge.source().id()}`;
      const isViolating = violationHighlight[key] || violationHighlight[altKey];
      edge.style("line-color", isViolating ? "#ef4444" : "#94a3b8");
    });
  }, [violationHighlight]);

  return (
    <div className="relative">
      <div ref={containerRef} className="h-96 w-full rounded border bg-white" />
      {pipes.length === 0 && zones.length === 0 && (
        <p className="mt-2 text-center text-sm text-gray-400">
          暂无管网数据。在场景编辑器中添加区域和管段。
        </p>
      )}
    </div>
  );
}
```

- [ ] **Step 3: Commit**

```bash
git add frontend/components/network/NetworkEditor.tsx frontend/package.json frontend/pnpm-lock.yaml
git commit -m "feat(frontend): add NetworkEditor with Cytoscape.js + violation highlight"
```

---

### Task 10: components/network/FlowAnimation.tsx — WebGPU particle flow

**Files:**
- Create: `frontend/components/network/FlowAnimation.tsx`

- [ ] **Step 1: Write FlowAnimation.tsx**

```typescript
"use client";

import { useEffect, useRef } from "react";
import type { FlowAnimationProps } from "@/types/scenario";

/**
 * Canvas-based particle flow animation along pipe segments.
 * Each pipe renders particles whose density and speed reflect flow magnitude.
 *
 * WebGPU upgrade (Sprint 4) replaces the Canvas 2D renderer for
 * smoother playback at higher particle counts.
 */
export function FlowAnimation({
  pipes,
  flows,
  timestepIndex,
  playing,
}: FlowAnimationProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const animFrameRef = useRef<number | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const W = canvas.width;
    const H = canvas.height;

    // Compute pipe positions (simplified: evenly space nodes in a circle)
    const nodeIds = [...new Set(pipes.flatMap((p) => [p.fromZone, p.toZone]))];
    const nodePos: Record<string, { x: number; y: number }> = {};
    const cx = W / 2;
    const cy = H / 2;
    const r = Math.min(cx, cy) * 0.7;
    nodeIds.forEach((id, i) => {
      const angle = (2 * Math.PI * i) / nodeIds.length - Math.PI / 2;
      nodePos[id] = { x: cx + r * Math.cos(angle), y: cy + r * Math.sin(angle) };
    });

    // Animate
    let phase = 0;
    const render = () => {
      ctx.clearRect(0, 0, W, H);

      // Draw nodes
      for (const [id, pos] of Object.entries(nodePos)) {
        ctx.beginPath();
        ctx.arc(pos.x, pos.y, 15, 0, 2 * Math.PI);
        ctx.fillStyle = "#3b82f6";
        ctx.fill();
        ctx.fillStyle = "#fff";
        ctx.font = "10px sans-serif";
        ctx.textAlign = "center";
        ctx.fillText(id, pos.x, pos.y + 4);
      }

      // Draw pipe edges
      for (const pipe of pipes) {
        const from = nodePos[pipe.fromZone];
        const to = nodePos[pipe.toZone];
        if (!from || !to) continue;

        ctx.beginPath();
        ctx.moveTo(from.x, from.y);
        ctx.lineTo(to.x, to.y);
        ctx.strokeStyle = "#94a3b8";
        ctx.lineWidth = 2;
        ctx.stroke();

        // Flow particles
        const key1 = `${pipe.fromZone}→${pipe.toZone}`;
        const key2 = `${pipe.toZone}→${pipe.fromZone}`;
        const flowArr = flows[key1] || flows[key2];
        const flowVal = flowArr?.[timestepIndex] ?? 0;
        const absFlow = Math.abs(flowVal);

        if (absFlow > 0.1) {
          const nParticles = Math.min(Math.ceil(absFlow / 20), 20);
          const dx = to.x - from.x;
          const dy = to.y - from.y;
          const len = Math.sqrt(dx * dx + dy * dy);

          for (let p = 0; p < nParticles; p++) {
            const t = ((phase / 100 + p / nParticles) % 1 + 1) % 1;
            const px = from.x + dx * t;
            const py = from.y + dy * t;
            ctx.beginPath();
            ctx.arc(px, py, 3, 0, 2 * Math.PI);
            ctx.fillStyle = flowVal > 0 ? "#10b981" : "#ef4444";
            ctx.fill();
          }
        }
      }

      if (playing) {
        phase += 2;
        animFrameRef.current = requestAnimationFrame(render);
      }
    };

    render();

    return () => {
      if (animFrameRef.current) cancelAnimationFrame(animFrameRef.current);
    };
  }, [pipes, flows, timestepIndex, playing]);

  if (pipes.length === 0) {
    return (
      <div className="flex h-64 items-center justify-center rounded border bg-gray-100">
        <p className="text-sm text-gray-400">无管网数据</p>
      </div>
    );
  }

  return (
    <canvas
      ref={canvasRef}
      width={800}
      height={400}
      className="w-full rounded border bg-white"
    />
  );
}
```

- [ ] **Step 2: Commit**

```bash
git add frontend/components/network/FlowAnimation.tsx
git commit -m "feat(frontend): add FlowAnimation with Canvas 2D particle rendering"
```

---

### Task 11: components/mpc/ — MPCDashboard + MPCSlider

**Files:**
- Create: `frontend/components/mpc/MPCDashboard.tsx`
- Create: `frontend/components/mpc/MPCSlider.tsx`

- [ ] **Step 1: Write MPCSlider.tsx**

```typescript
"use client";

import type { MPCSliderProps } from "@/types/scenario";

export function MPCSlider({
  playing,
  speed,
  currentStep,
  totalSteps,
  onPlayPause,
  onSpeedChange,
  onStepChange,
}: MPCSliderProps) {
  return (
    <div className="flex items-center gap-4 rounded border bg-white p-4 shadow-sm">
      {/* Play/Pause */}
      <button
        onClick={onPlayPause}
        className="rounded bg-blue-600 px-4 py-2 text-white hover:bg-blue-700"
      >
        {playing ? "⏸ 暂停" : "▶ 播放"}
      </button>

      {/* Speed selector */}
      <select
        value={speed}
        onChange={(e) => onSpeedChange(Number(e.target.value))}
        className="rounded border p-2 text-sm"
      >
        {[1, 2, 5, 10].map((s) => (
          <option key={s} value={s}>
            {s}×
          </option>
        ))}
      </select>

      {/* Step indicator */}
      <span className="min-w-24 text-sm text-gray-600">
        步 {currentStep + 1} / {totalSteps}
      </span>

      {/* Timeline slider */}
      <input
        type="range"
        min={0}
        max={totalSteps - 1}
        value={currentStep}
        onChange={(e) => onStepChange(Number(e.target.value))}
        className="flex-1"
      />
    </div>
  );
}
```

- [ ] **Step 2: Write MPCDashboard.tsx**

```typescript
"use client";

import type { MPCDashboardProps } from "@/types/scenario";
import { DispatchChart } from "@/components/charts/DispatchChart";

export function MPCDashboard({
  timesteps,
  currentStep,
  zoneIds,
  sourceIds,
  storageIds,
}: MPCDashboardProps) {
  if (timesteps.length === 0) {
    return <p className="text-sm text-gray-400">无 MPC 数据</p>;
  }

  const step = timesteps[currentStep];
  if (!step) {
    return <p className="text-sm text-gray-400">当前步无数据</p>;
  }

  // --- Panel 1: Dispatch ---
  const dispatchData: Record<string, Record<string, number[]>> = {};
  for (const src of sourceIds) {
    dispatchData[src] = {};
    for (const zone of zoneIds) {
      dispatchData[src][zone] = [
        step.executed[src]?.[zone] ?? 0,
      ];
    }
  }

  // --- Panel 2: Indoor temperature ---
  // --- Panel 3: Storage SOC ---

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
      {/* Panel 1: Current dispatch */}
      <div className="rounded border bg-white p-4 shadow-sm">
        <h3 className="mb-2 text-sm font-semibold">当前调度 (t={step.t})</h3>
        <div className="space-y-1">
          {sourceIds.map((src) => {
            const val = step.executed[src];
            if (!val) return null;
            return (
              <div key={src} className="flex justify-between text-sm">
                <span>{src}</span>
                <span className="font-medium">
                  {Object.values(val).reduce((a, b) => a + b, 0).toFixed(1)} MW
                </span>
              </div>
            );
          })}
        </div>
      </div>

      {/* Panel 2: Indoor temperature */}
      <div className="rounded border bg-white p-4 shadow-sm">
        <h3 className="mb-2 text-sm font-semibold">室内温度</h3>
        <div className="space-y-1">
          {zoneIds.map((zone) => {
            const temp = step.indoorTemp[zone];
            if (temp == null) return null;
            const isComfort = temp >= 18 && temp <= 22;
            return (
              <div key={zone} className="flex justify-between text-sm">
                <span>{zone}</span>
                <span
                  className={`font-medium ${isComfort ? "text-green-600" : "text-red-600"}`}
                >
                  {temp.toFixed(1)} °C
                </span>
              </div>
            );
          })}
        </div>
      </div>

      {/* Panel 3: Storage SOC */}
      <div className="rounded border bg-white p-4 shadow-sm">
        <h3 className="mb-2 text-sm font-semibold">储热 SOC</h3>
        <div className="space-y-1">
          {storageIds.map((stor) => {
            const soc = step.soc[stor];
            if (!soc) return null;
            return (
              <div key={stor} className="flex justify-between text-sm">
                <span>{stor}</span>
                <span className="font-medium">
                  {Object.values(soc).reduce((a, b) => a + b, 0).toFixed(1)} MWh
                </span>
              </div>
            );
          })}
          {storageIds.length === 0 && (
            <p className="text-sm text-gray-400">无储热设备</p>
          )}
        </div>
      </div>
    </div>
  );
}
```

- [ ] **Step 3: Verify TypeScript compiles**

```bash
cd frontend && npx tsc --noEmit
```
Expected: zero errors

- [ ] **Step 4: Commit**

```bash
git add frontend/components/mpc/
git commit -m "feat(frontend): add MPC dashboard and slider components"
```

---

### Task 12: Final integration — wire all components, update dashboard page

**Files:**
- Modify: `frontend/app/dashboard/page.tsx` (replace placeholder sections with real chart components)
- Modify: `frontend/app/page.tsx` (verify unchanged task 3)
- Modify: `frontend/package.json` (verify dependencies)

- [ ] **Step 1: Update dashboard page to wire all 9 chart components**

Replace the placeholder sections in `app/dashboard/page.tsx` (the "图表组件待 Task 8 实现" text) with actual imports and component calls:

```typescript
// Add imports at top
import { DispatchChart } from "@/components/charts/DispatchChart";
import { StorageChart } from "@/components/charts/StorageChart";
import { EmissionChart } from "@/components/charts/EmissionChart";
import { ParetoChart } from "@/components/charts/ParetoChart";
import { SankeyChart } from "@/components/charts/SankeyChart";
import { LoadDurationChart } from "@/components/charts/LoadDurationChart";
import { HeatmapChart } from "@/components/charts/HeatmapChart";
```

Then replace each placeholder section. For the DispatchChart section:
```typescript
<section className="rounded border bg-white p-4 shadow-sm">
  <h2 className="mb-3 text-lg font-semibold">调度出力</h2>
  <DispatchChart
    dispatch={result.dispatch}
    zoneIds={zoneIds}
    sourceIds={sourceIds}
    timestepLabels={Array.from(
      { length: result.dispatch[sourceIds[0]]?.[zoneIds[0]]?.length ?? 24 },
      (_, i) => `${i}:00`
    )}
  />
</section>
```

For the remaining charts, similarly extract data from `result`. Since `demand` data may not be present in `OptimizeResult` (it's in `ModelInput`), LoadDurationChart and HeatmapChart render "No data" until the API exposes demand alongside results (Sprint 3).

- [ ] **Step 2: Verify TypeScript compiles with full component tree**

```bash
cd frontend && npx tsc --noEmit
```
Expected: zero errors

- [ ] **Step 3: Verify Next.js builds**

```bash
cd frontend && pnpm build 2>&1 | tail -10
```
Expected: successful build (may have warnings about large bundles from Cytoscape.js — acceptable)

- [ ] **Step 4: Commit**

```bash
git add frontend/app/dashboard/page.tsx
git commit -m "feat(frontend): wire all 9 chart components into dashboard page"
```

- [ ] **Step 5: Run the full frontend lint and type check**

```bash
cd frontend && npx tsc --noEmit && echo "TypeScript: OK"
```
Expected: `TypeScript: OK`

- [ ] **Step 6: Final commit for integration**

```bash
git add -A frontend/
git commit -m "feat(frontend): complete frontend implementation — 5 pages, 9 charts, 2 network, 2 MPC"
```

---

## Completion Checklist

- [ ] types/scenario.ts updated — 14 component props + 3 aligned response types
- [ ] lib/api.ts aligned — 10 functions matching spec endpoints
- [ ] app/page.tsx — navigation hub with 4 links
- [ ] app/scenario/page.tsx — CRUD list + JSON upload + text editor
- [ ] app/optimize/page.tsx — scenario selector → run → result display
- [ ] app/dashboard/page.tsx — 9-chart grid
- [ ] app/mpc/page.tsx — MPC run + playback + 3-panel dashboard
- [ ] 9 chart components — all pure (props) => JSX, all typed
- [ ] NetworkEditor — Cytoscape.js with violation highlight
- [ ] FlowAnimation — Canvas 2D particle rendering
- [ ] MPCDashboard — 3-panel (dispatch, temp, SOC)
- [ ] MPCSlider — play/pause, speed, timeline
- [ ] tsc --noEmit — zero errors
- [ ] All pages handle loading / error / data three-state rendering

## Deferred to Sprint 3–5

| Component | Reason | Sprint |
|-----------|--------|--------|
| GISMapView.tsx | Requires MapLibre GL JS + coordinate data | 4 |
| LLMChat / LLMSettings / LLMDiff | Requires LLM function-calling backend | 4–5 |
| lib/llm.ts | LLM function-calling loop | 4–5 |
| lib/scenario-tools.ts | 12 tool definitions | 4–5 |
| lib/onnx.ts browser testing | Requires ONNX models in frontend | 4 |
| NetworkEditor hydraulic animation SSE | Requires backend generator endpoint | 4 |
| E2E Playwright tests | Requires fully running stack | 3 |
| Scenario form editor (structured) | JSON text editor is MVP; structured forms in Sprint 3 | 3 |
| Demand data in OptimizeResult | LoadDurationChart + HeatmapChart need demand arrays from API | 3 |
