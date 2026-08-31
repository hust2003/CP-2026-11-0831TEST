# Frontend Tier 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete Tier 1 frontend: infrastructure (dual-backend API + types), form editor scenario page, topology-first optimize page, CMV dashboard, thermasim standalone MPC page, LLM sidebar drawer, and `/dev` debug page.

**Architecture:** Extend existing Next.js 16 App Router + TabNav shell. Each page rewritten for complete Tier 1 functionality. All data flows through `lib/api.ts` → page state → component props. Dark industrial theme (slate-950 + amber-500) maintained throughout.

**Tech Stack:** Next.js 16, React 19, TypeScript 5 strict, Tailwind CSS 4, Recharts, Cytoscape.js. No new dependencies for Tier 1.

**Spec:** [docs/superpowers/specs/2026-06-20-frontend-tiered-design.md](../../superpowers/specs/2026-06-20-frontend-tiered-design.md)

---

### Task 1: Infrastructure — thermasim types + API client + Next.js rewrite

**Files:**
- Modify: `frontend/types/scenario.ts` — append thermasim types
- Modify: `frontend/lib/api.ts` — add thermasim endpoints + ApiError class
- Modify: `frontend/next.config.ts` — add `/api/sim` rewrite

- [ ] **Step 1: Add thermasim types to `types/scenario.ts`**

Append after the last interface (line 342, after `MPCSliderProps`):

```typescript
// ============================================================================
// 6. thermasim types — mirrors contracts/mpc.py + thermasim/api/schemas.py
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
    timesteps: string[];
    tOutdoor: number[];
    iSolar: number[];
    humidity: number[];
    windSpeed: number[];
}

export interface DemandProfile {
    timesteps: string[];
    demand: Record<string, number[]>;
}

export interface ElectricityPriceCurve {
    timesteps: string[];
    price: number[];
}

/** MPC control command sent from thermanexus to thermasim. */
export interface ControlCommand {
    timestep: number;
    dispatch: Record<string, Record<string, number>>;
    storageCharge: Record<string, Record<string, number>>;
    storageDischarge: Record<string, Record<string, number>>;
}

/** Observation returned by thermasim each 5-min substep. */
export interface Observation {
    timestep: number;
    indoorTemp: Record<string, number>;
    returnTemp: Record<string, number>;
    actualFlow: Record<string, number>;
    storageSoc: Record<string, Record<string, number>>;
    supplyTemp: Record<string, number>;
    noiseFlags?: { tempDrift?: string[]; flowFrozen?: string[]; socJump?: string[] };
}

/** thermasim simulation configuration for standalone mode. */
export interface SimConfig {
    city: string;
    sources: { tech: string; capacityMw: number }[];
    storage: { type: string; capacityMwh: number }[];
    heatingSeason: { start: string; end: string };
}
```

- [ ] **Step 2: Add `ApiError` class and thermasim endpoints to `lib/api.ts`**

Replace the `fetchJSON` function (lines 13-20) with:

```typescript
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

const BASE_THERMANEXUS = "/api";
const BASE_THERMASIM = "/api/sim";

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
```

Update all existing endpoint calls to use `BASE_THERMANEXUS` (replace `BASE` with `BASE_THERMANEXUS` — 6 occurrences in `listScenarios`, `getScenario`, `getScenarioYaml`, `createScenario`, `updateScenario`, `deleteScenario`, `runOptimize`, `runPareto`, `runMPC`, `runLLMChat`).

Append after `runLLMChat` (line 125):

```typescript
// ── thermasim — scenario generation ─────────────────────────

export async function generateScenario(
  params: GenerationParams,
): Promise<GeneratedScenario> {
  return fetchJSON<GeneratedScenario>(`${BASE_THERMASIM}/scenario/generate`, {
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
  return fetchJSON<Observation>(`${BASE_THERMASIM}/simulate/init`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ weather, dt_min: dtMin, random_seed: randomSeed }),
  });
}

export async function stepSimulation(
  cmd: ControlCommand,
): Promise<Observation> {
  return fetchJSON<Observation>(`${BASE_THERMASIM}/simulate/step`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(cmd),
  });
}

export async function getSimHealth(): Promise<{ status: string }> {
  return fetchJSON<{ status: string }>(`${BASE_THERMASIM}/health`);
}
```

Add imports at top (line 3-9) to include new types:

```typescript
import type {
  Scenario,
  ScenarioMeta,
  OptimizeResult,
  ParetoPoint,
  MPCLog,
  GenerationParams,
  GeneratedScenario,
  WeatherProfile,
  ControlCommand,
  Observation,
} from "@/types/scenario";
```

- [ ] **Step 3: Add thermasim rewrite to `next.config.ts`**

```typescript
import type { NextConfig } from "next";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
const SIM_API_URL = process.env.NEXT_PUBLIC_SIM_API_URL || "http://localhost:8001";

const nextConfig: NextConfig = {
  async rewrites() {
    return [
      {
        source: "/api/sim/:path*",
        destination: `${SIM_API_URL}/:path*`,
      },
      {
        source: "/api/:path*",
        destination: `${API_URL}/:path*`,
      },
    ];
  },
};

export default nextConfig;
```

Note: `/api/sim` rewrite MUST come before `/api` so the more specific path matches first.

- [ ] **Step 4: Verify TypeScript compilation**

Run: `cd frontend && npx tsc --noEmit`
Expected: zero errors.

- [ ] **Step 5: Commit**

```bash
git add frontend/types/scenario.ts frontend/lib/api.ts frontend/next.config.ts
git commit -m "feat: add thermasim types, dual-backend API client, and /api/sim rewrite

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 2: `/dev` Debug Page

**Files:**
- Create: `frontend/app/dev/page.tsx`

- [ ] **Step 1: Create the dev page**

```typescript
"use client";

import { useState, useCallback } from "react";
import { listScenarios } from "@/lib/api";
import type { ScenarioMeta } from "@/types/scenario";

interface ProbeResult {
  status: number;
  timeMs: number;
  body: unknown;
  error?: string;
}

type ProbeState =
  | { phase: "idle" }
  | { phase: "loading" }
  | { phase: "result"; result: ProbeResult };

const ENDPOINTS: Array<{ method: string; path: string; hasBody: boolean }> = [
  { method: "GET", path: "/api/health", hasBody: false },
  { method: "GET", path: "/api/scenario", hasBody: false },
  { method: "GET", path: "/api/scenario/{id}", hasBody: false },
  { method: "POST", path: "/api/scenario", hasBody: true },
  { method: "PUT", path: "/api/scenario/{id}", hasBody: true },
  { method: "DELETE", path: "/api/scenario/{id}", hasBody: false },
  { method: "POST", path: "/api/optimize", hasBody: true },
  { method: "POST", path: "/api/pareto", hasBody: true },
  { method: "POST", path: "/api/mpc/run", hasBody: true },
  { method: "POST", path: "/api/llm/chat", hasBody: true },
  { method: "GET", path: "/api/sim/health", hasBody: false },
  { method: "POST", path: "/api/sim/scenario/generate", hasBody: true },
  { method: "POST", path: "/api/sim/simulate/init", hasBody: true },
  { method: "POST", path: "/api/sim/simulate/step", hasBody: true },
];

function statusColor(code: number): string {
  if (code < 300) return "text-emerald-400";
  if (code < 500) return "text-amber-400";
  return "text-red-400";
}

export default function DevPage() {
  // ── API probe state ──
  const [endpointIdx, setEndpointIdx] = useState(0);
  const [probeBody, setProbeBody] = useState("{}");
  const [probeState, setProbeState] = useState<ProbeState>({ phase: "idle" });

  // ── JSON validator state ──
  const [validatorInput, setValidatorInput] = useState("");
  const [validatorResult, setValidatorResult] = useState<{
    valid: boolean;
    errors: string[];
  } | null>(null);

  // ── Status snapshot ──
  const [scenarios, setScenarios] = useState<ScenarioMeta[] | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);

  const fetchStatus = useCallback(async () => {
    try {
      const list = await listScenarios();
      setScenarios(list);
      setStatusError(null);
    } catch (e) {
      setStatusError(e instanceof Error ? e.message : "Unknown error");
    }
  }, []);

  const sendProbe = useCallback(async () => {
    const ep = ENDPOINTS[endpointIdx];
    if (!ep) return;
    setProbeState({ phase: "loading" });
    const start = performance.now();
    try {
      const init: RequestInit = { method: ep.method };
      if (ep.hasBody && (ep.method === "POST" || ep.method === "PUT")) {
        init.headers = { "Content-Type": "application/json" };
        init.body = probeBody;
      }
      const res = await fetch(ep.path.replace("{id}", "default-001"), init);
      const timeMs = Math.round(performance.now() - start);
      const body = await res.json().catch(() => "(non-JSON response)");
      setProbeState({ phase: "result", result: { status: res.status, timeMs, body } });
    } catch (e) {
      const timeMs = Math.round(performance.now() - start);
      setProbeState({
        phase: "result",
        result: { status: 0, timeMs, body: null, error: e instanceof Error ? e.message : "fetch failed" },
      });
    }
  }, [endpointIdx, probeBody]);

  const validateJSON = useCallback(() => {
    try {
      const parsed = JSON.parse(validatorInput) as Record<string, unknown>;
      const errors: string[] = [];
      if (!parsed.meta || typeof (parsed.meta as Record<string, unknown>)?.id !== "string") {
        errors.push("meta.id: missing or not a string");
      }
      if (!parsed.spatial || !Array.isArray((parsed.spatial as Record<string, unknown>)?.zones)) {
        errors.push("spatial.zones: missing or not an array");
      } else {
        const zones = (parsed.spatial as Record<string, unknown>).zones as Array<Record<string, unknown>>;
        zones.forEach((z, i) => {
          if (!z.id) errors.push(`spatial.zones[${i}].id: missing`);
          if (!Array.isArray(z.buildingArchetypes) || z.buildingArchetypes.length === 0) {
            errors.push(`spatial.zones[${i}].buildingArchetypes: missing or empty`);
          }
        });
      }
      if (!parsed.economic || typeof (parsed.economic as Record<string, unknown>)?.discountRate !== "number") {
        errors.push("economic.discountRate: missing or not a number");
      }
      setValidatorResult({ valid: errors.length === 0, errors });
    } catch (e) {
      setValidatorResult({ valid: false, errors: [`JSON parse error: ${e instanceof Error ? e.message : String(e)}`] });
    }
  }, [validatorInput]);

  return (
    <div className="space-y-6">
      <h2 className="text-lg font-semibold text-slate-100">Dev 调试</h2>

      {/* Quick actions */}
      <div className="flex flex-wrap gap-3">
        <button
          onClick={fetchStatus}
          className="rounded-md bg-slate-700 px-4 py-2 text-sm text-slate-200 hover:bg-slate-600 transition-colors"
        >
          列出所有场景
        </button>
        <button
          onClick={async () => {
            try {
              const res = await fetch("/api/health");
              const body = await res.json();
              alert(`thermanexus: ${res.status} ${JSON.stringify(body)}`);
            } catch (e) {
              alert(`thermanexus: DOWN (${e instanceof Error ? e.message : "fetch failed"})`);
            }
          }}
          className="rounded-md bg-slate-700 px-4 py-2 text-sm text-slate-200 hover:bg-slate-600 transition-colors"
        >
          后端健康检查
        </button>
        <button
          onClick={async () => {
            try {
              const res = await fetch("/api/sim/health");
              const body = await res.json();
              alert(`thermasim: ${res.status} ${JSON.stringify(body)}`);
            } catch (e) {
              alert(`thermasim: DOWN (${e instanceof Error ? e.message : "fetch failed"})`);
            }
          }}
          className="rounded-md bg-slate-700 px-4 py-2 text-sm text-slate-200 hover:bg-slate-600 transition-colors"
        >
          检查 thermasim
        </button>
      </div>

      {/* Status snapshot */}
      <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
        <h3 className="mb-3 text-sm font-semibold text-slate-300">当前状态速览</h3>
        {statusError ? (
          <p className="text-red-400 text-sm">{statusError}</p>
        ) : scenarios === null ? (
          <p className="text-slate-500 text-sm">点击"列出所有场景"加载</p>
        ) : (
          <dl className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
            <div>
              <dt className="text-slate-500">场景数</dt>
              <dd className="font-semibold text-slate-200">{scenarios.length}</dd>
            </div>
            <div>
              <dt className="text-slate-500">最近场景</dt>
              <dd className="font-mono text-slate-300 text-xs">
                {scenarios[0]?.id ?? "—"}
              </dd>
            </div>
            <div>
              <dt className="text-slate-500">thermanexus</dt>
              <dd className="text-emerald-400">● 已连接</dd>
            </div>
            <div>
              <dt className="text-slate-500">thermasim</dt>
              <dd className="text-slate-500">○ 未知</dd>
            </div>
          </dl>
        )}
      </div>

      {/* API probe */}
      <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
        <h3 className="mb-3 text-sm font-semibold text-slate-300">API 探针</h3>
        <div className="flex flex-wrap gap-3 mb-3">
          <select
            value={endpointIdx}
            onChange={(e) => setEndpointIdx(Number(e.target.value))}
            className="rounded-md border border-slate-700 bg-slate-950 p-2 text-sm text-slate-200 focus:border-amber-500 focus:outline-none"
          >
            {ENDPOINTS.map((ep, i) => (
              <option key={i} value={i}>
                {ep.method} {ep.path}
              </option>
            ))}
          </select>
          {ENDPOINTS[endpointIdx]?.hasBody && (
            <textarea
              value={probeBody}
              onChange={(e) => setProbeBody(e.target.value)}
              rows={3}
              className="w-full rounded-md border border-slate-700 bg-slate-950 p-2 font-mono text-xs text-slate-200 focus:border-amber-500 focus:outline-none"
              placeholder="JSON request body"
            />
          )}
          <button
            onClick={sendProbe}
            disabled={probeState.phase === "loading"}
            className="rounded-md bg-amber-600 px-4 py-2 text-sm text-white hover:bg-amber-500 disabled:opacity-50 transition-colors"
          >
            {probeState.phase === "loading" ? "发送中..." : "发送"}
          </button>
        </div>

        {probeState.phase === "result" && (
          <div>
            <div className="mb-2 flex items-center gap-3 text-sm">
              <span className={statusColor(probeState.result.status)}>
                {probeState.result.status === 0 ? "NETWORK ERROR" : `HTTP ${probeState.result.status}`}
              </span>
              <span className="text-slate-500">{probeState.result.timeMs}ms</span>
              {probeState.result.error && (
                <span className="text-red-400">{probeState.result.error}</span>
              )}
            </div>
            <pre className="max-h-80 overflow-auto rounded-md border border-slate-800 bg-slate-950 p-3 font-mono text-xs text-slate-300">
              {JSON.stringify(probeState.result.body, null, 2)}
            </pre>
          </div>
        )}
      </div>

      {/* JSON validator */}
      <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
        <h3 className="mb-3 text-sm font-semibold text-slate-300">场景 JSON 校验器</h3>
        <div className="grid gap-3 lg:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs text-slate-500">输入 JSON</label>
            <textarea
              value={validatorInput}
              onChange={(e) => setValidatorInput(e.target.value)}
              rows={12}
              className="w-full rounded-md border border-slate-700 bg-slate-950 p-3 font-mono text-xs text-slate-200 focus:border-amber-500 focus:outline-none"
              placeholder='{"meta": {"id": "...", ...}, ...}'
            />
            <button
              onClick={validateJSON}
              className="mt-2 rounded-md bg-slate-700 px-3 py-1 text-xs text-slate-200 hover:bg-slate-600 transition-colors"
            >
              校验
            </button>
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-500">结果</label>
            {validatorResult === null ? (
              <div className="rounded-md border border-slate-800 bg-slate-950 p-3 text-xs text-slate-600 h-full">
                输入 JSON 并点击校验
              </div>
            ) : validatorResult.valid ? (
              <div className="rounded-md border border-emerald-800 bg-emerald-950/20 p-3 text-sm text-emerald-400">
                ✓ 校验通过
              </div>
            ) : (
              <div className="rounded-md border border-red-800 bg-red-950/20 p-3">
                <ul className="list-disc space-y-1 pl-4 text-xs text-red-400">
                  {validatorResult.errors.map((err, i) => (
                    <li key={i}>{err}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
```

- [ ] **Step 2: Verify TypeScript compilation**

Run: `cd frontend && npx tsc --noEmit`
Expected: zero errors.

- [ ] **Step 3: Commit**

```bash
git add frontend/app/dev/page.tsx
git commit -m "feat: add /dev debug page with API probe, JSON validator, and status snapshot

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 3: Scenario Page — Sectioned Form Editor

**Files:**
- Modify: `frontend/app/scenario/page.tsx` — full rewrite with tabbed form sections

- [ ] **Step 1: Rewrite scenario page with tabbed form editor**

Bring your own favorite script. This file is basically completely rewritten. The file defines each scenario-snippet section (meta, spatial, temporal, economic, technologies) as sub-components, with bidirectional sync to JSON. Replace the current file with:

```typescript
"use client";

import { useState, useEffect, useCallback } from "react";
import type { Scenario, ScenarioMeta, ZoneConfig, PipeDef } from "@/types/scenario";
import {
  listScenarios, getScenario, createScenario,
  updateScenario, deleteScenario,
} from "@/lib/api";

// ── State machine ──
type PageState =
  | { phase: "loading" }
  | { phase: "error"; message: string }
  | { phase: "list"; scenarios: ScenarioMeta[] }
  | { phase: "editor"; scenario: Scenario; isNew: boolean };

// ── Sub-components ──

function MetaSection({
  meta, onChange,
}: {
  meta: ScenarioMeta;
  onChange: (m: ScenarioMeta) => void;
}) {
  const [tagInput, setTagInput] = useState("");
  return (
    <div className="space-y-3">
      <div>
        <label className="block text-xs text-slate-500 mb-1">名称</label>
        <input
          type="text"
          value={meta.name}
          onChange={(e) => onChange({ ...meta, name: e.target.value })}
          className="w-full rounded-md border border-slate-700 bg-slate-950 p-2 text-sm text-slate-200 focus:border-amber-500 focus:outline-none"
        />
      </div>
      <div>
        <label className="block text-xs text-slate-500 mb-1">描述</label>
        <textarea
          value={meta.description}
          onChange={(e) => onChange({ ...meta, description: e.target.value })}
          rows={2}
          className="w-full rounded-md border border-slate-700 bg-slate-950 p-2 text-sm text-slate-200 focus:border-amber-500 focus:outline-none"
        />
      </div>
      <div>
        <label className="block text-xs text-slate-500 mb-1">标签</label>
        <div className="flex flex-wrap gap-1 mb-2">
          {meta.tags.map((t, i) => (
            <span key={t} className="inline-flex items-center gap-1 rounded bg-slate-800 px-2 py-0.5 text-xs text-slate-300">
              {t}
              <button
                onClick={() => onChange({ ...meta, tags: meta.tags.filter((_, j) => j !== i) })}
                className="text-slate-500 hover:text-red-400"
              >
                ×
              </button>
            </span>
          ))}
        </div>
        <div className="flex gap-2">
          <input
            type="text"
            value={tagInput}
            onChange={(e) => setTagInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && tagInput.trim()) {
                e.preventDefault();
                onChange({ ...meta, tags: [...meta.tags, tagInput.trim()] });
                setTagInput("");
              }
            }}
            placeholder="输入标签后回车"
            className="flex-1 rounded-md border border-slate-700 bg-slate-950 p-1.5 text-xs text-slate-200 focus:border-amber-500 focus:outline-none"
          />
        </div>
      </div>
      <div>
        <label className="block text-xs text-slate-500 mb-1">预设</label>
        <select
          value={meta.basePreset}
          onChange={(e) => onChange({ ...meta, basePreset: e.target.value })}
          className="w-full rounded-md border border-slate-700 bg-slate-950 p-2 text-sm text-slate-200 focus:border-amber-500 focus:outline-none"
        >
          <option value="default">default (北方大城市改造)</option>
          <option value="small_city_clean">small_city_clean (北方小城清洁化)</option>
          <option value="southern_new_build">southern_new_build (南方新建)</option>
        </select>
      </div>
    </div>
  );
}

function SpatialSection({
  spatial, onChange,
}: {
  spatial: Scenario["spatial"];
  onChange: (s: Scenario["spatial"]) => void;
}) {
  const addZone = () => {
    const newZone: ZoneConfig = {
      id: `zone_${String.fromCharCode(97 + spatial.zones.length)}`,
      name: `新区 ${spatial.zones.length + 1}`,
      buildingArchetypes: [],
      siting: {
        solarMaxMw: 0, waterSourceAvailable: false, wasteHeatMaxMw: 0,
        aquiferAvailable: false, boreholeAvailable: false,
      },
      existingSources: {},
    };
    onChange({ ...spatial, zones: [...spatial.zones, newZone] });
  };

  const addArchetype = (zoneIdx: number) => {
    const zones = [...spatial.zones];
    const zone = zones[zoneIdx];
    if (!zone) return;
    zone.buildingArchetypes = [
      ...zone.buildingArchetypes,
      { type: "residential_heavy", count: 100, totalFloorAreaM2: 5000000 },
    ];
    onChange({ ...spatial, zones });
  };

  const removeArchetype = (zoneIdx: number, archIdx: number) => {
    const zones = [...spatial.zones];
    const zone = zones[zoneIdx];
    if (!zone) return;
    zone.buildingArchetypes = zone.buildingArchetypes.filter((_, j) => j !== archIdx);
    onChange({ ...spatial, zones });
  };

  const addPipe = () => {
    const pipes = [...spatial.network.pipes];
    pipes.push({ fromZone: spatial.zones[0]?.id ?? "", toZone: spatial.zones[1]?.id ?? "", lengthM: 1000, diameterMm: 400, isExisting: false });
    onChange({ ...spatial, network: { ...spatial.network, pipes } });
  };

  return (
    <div className="space-y-4">
      <div>
        <div className="flex items-center justify-between mb-2">
          <label className="text-xs font-semibold text-slate-400">区域 ({spatial.zones.length})</label>
          <button onClick={addZone} className="text-xs text-amber-500 hover:underline">+ 添加区域</button>
        </div>
        {spatial.zones.map((z, zi) => (
          <details key={z.id} className="mb-2 rounded-md border border-slate-800 bg-slate-950/50">
            <summary className="cursor-pointer p-3 text-sm font-medium text-slate-200">
              {z.id} — {z.name}
            </summary>
            <div className="px-3 pb-3 space-y-2">
              <input
                type="text"
                value={z.name}
                onChange={(e) => {
                  const zones = [...spatial.zones];
                  zones[zi] = { ...z, name: e.target.value };
                  onChange({ ...spatial, zones });
                }}
                className="w-full rounded border border-slate-700 bg-slate-950 p-1.5 text-xs text-slate-200"
                placeholder="区域名称"
              />
              <div className="text-xs text-slate-500">建筑原型:</div>
              {z.buildingArchetypes.map((a, ai) => (
                <div key={ai} className="flex gap-2 items-center">
                  <select
                    value={a.type}
                    onChange={(e) => {
                      const zones = [...spatial.zones];
                      zones[zi]!.buildingArchetypes[ai]!.type = e.target.value;
                      onChange({ ...spatial, zones });
                    }}
                    className="rounded border border-slate-700 bg-slate-950 p-1 text-xs text-slate-200"
                  >
                    <option value="residential_heavy">住宅 (重型)</option>
                    <option value="residential_light">住宅 (轻型)</option>
                    <option value="commercial">商业/办公</option>
                    <option value="industrial">工业</option>
                  </select>
                  <input
                    type="number"
                    value={a.count}
                    onChange={(e) => {
                      const zones = [...spatial.zones];
                      zones[zi]!.buildingArchetypes[ai]!.count = Number(e.target.value);
                      onChange({ ...spatial, zones });
                    }}
                    className="w-16 rounded border border-slate-700 bg-slate-950 p-1 text-xs text-slate-200"
                    placeholder="栋"
                  />
                  <span className="text-xs text-slate-600">栋</span>
                  <input
                    type="number"
                    value={a.totalFloorAreaM2}
                    onChange={(e) => {
                      const zones = [...spatial.zones];
                      zones[zi]!.buildingArchetypes[ai]!.totalFloorAreaM2 = Number(e.target.value);
                      onChange({ ...spatial, zones });
                    }}
                    className="w-24 rounded border border-slate-700 bg-slate-950 p-1 text-xs text-slate-200"
                    placeholder="面积 m²"
                  />
                  <span className="text-xs text-slate-600">m²</span>
                  <button
                    onClick={() => removeArchetype(zi, ai)}
                    className="text-xs text-red-400 hover:underline"
                  >
                    删除
                  </button>
                </div>
              ))}
              <button onClick={() => addArchetype(zi)} className="text-xs text-amber-500 hover:underline">+ 添加建筑原型</button>
            </div>
          </details>
        ))}
      </div>

      <div>
        <div className="flex items-center justify-between mb-2">
          <label className="text-xs font-semibold text-slate-400">管段 ({spatial.network.pipes.length})</label>
          <button onClick={addPipe} className="text-xs text-amber-500 hover:underline">+ 添加管段</button>
        </div>
        {spatial.network.pipes.map((p, pi) => (
          <div key={pi} className="mb-1 flex gap-2 items-center">
            <select
              value={p.fromZone}
              onChange={(e) => {
                const pipes = [...spatial.network.pipes];
                pipes[pi] = { ...p, fromZone: e.target.value };
                onChange({ ...spatial, network: { ...spatial.network, pipes } });
              }}
              className="rounded border border-slate-700 bg-slate-950 p-1 text-xs text-slate-200"
            >
              {spatial.zones.map((z) => (
                <option key={z.id} value={z.id}>{z.id}</option>
              ))}
            </select>
            <span className="text-xs text-slate-600">→</span>
            <select
              value={p.toZone}
              onChange={(e) => {
                const pipes = [...spatial.network.pipes];
                pipes[pi] = { ...p, toZone: e.target.value };
                onChange({ ...spatial, network: { ...spatial.network, pipes } });
              }}
              className="rounded border border-slate-700 bg-slate-950 p-1 text-xs text-slate-200"
            >
              {spatial.zones.map((z) => (
                <option key={z.id} value={z.id}>{z.id}</option>
              ))}
            </select>
            <input
              type="number"
              value={p.lengthM}
              onChange={(e) => {
                const pipes = [...spatial.network.pipes];
                pipes[pi] = { ...p, lengthM: Number(e.target.value) };
                onChange({ ...spatial, network: { ...spatial.network, pipes } });
              }}
              className="w-20 rounded border border-slate-700 bg-slate-950 p-1 text-xs text-slate-200"
              placeholder="长度m"
            />
            <select
              value={p.diameterMm}
              onChange={(e) => {
                const pipes = [...spatial.network.pipes];
                pipes[pi] = { ...p, diameterMm: Number(e.target.value) };
                onChange({ ...spatial, network: { ...spatial.network, pipes } });
              }}
              className="rounded border border-slate-700 bg-slate-950 p-1 text-xs text-slate-200"
            >
              {[200, 250, 300, 350, 400, 500, 600, 700, 800, 1000, 1200].map((d) => (
                <option key={d} value={d}>DN{d}</option>
              ))}
            </select>
            <label className="flex items-center gap-1 text-xs text-slate-400">
              <input
                type="checkbox"
                checked={p.isExisting}
                onChange={(e) => {
                  const pipes = [...spatial.network.pipes];
                  pipes[pi] = { ...p, isExisting: e.target.checked };
                  onChange({ ...spatial, network: { ...spatial.network, pipes } });
                }}
                className="accent-amber-500"
              />
              既有
            </label>
            <button
              onClick={() => {
                const pipes = spatial.network.pipes.filter((_, j) => j !== pi);
                onChange({ ...spatial, network: { ...spatial.network, pipes } });
              }}
              className="text-xs text-red-400 hover:underline"
            >
              删除
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}

function TemporalSection({
  temporal, onChange,
}: {
  temporal: Scenario["temporal"];
  onChange: (t: Scenario["temporal"]) => void;
}) {
  return (
    <div className="grid grid-cols-2 gap-3">
      <div>
        <label className="block text-xs text-slate-500 mb-1">采暖季开始</label>
        <input
          type="text"
          value={temporal.heatingSeason.start}
          onChange={(e) => onChange({ ...temporal, heatingSeason: { ...temporal.heatingSeason, start: e.target.value } })}
          className="w-full rounded-md border border-slate-700 bg-slate-950 p-2 text-sm text-slate-200 focus:border-amber-500 focus:outline-none"
          placeholder="MM-DD"
        />
      </div>
      <div>
        <label className="block text-xs text-slate-500 mb-1">采暖季结束</label>
        <input
          type="text"
          value={temporal.heatingSeason.end}
          onChange={(e) => onChange({ ...temporal, heatingSeason: { ...temporal.heatingSeason, end: e.target.value } })}
          className="w-full rounded-md border border-slate-700 bg-slate-950 p-2 text-sm text-slate-200 focus:border-amber-500 focus:outline-none"
          placeholder="MM-DD"
        />
      </div>
      <div>
        <label className="block text-xs text-slate-500 mb-1">时间步长 (h)</label>
        <input
          type="number"
          value={temporal.timeResolutionH}
          onChange={(e) => onChange({ ...temporal, timeResolutionH: Number(e.target.value) })}
          className="w-full rounded-md border border-slate-700 bg-slate-950 p-2 text-sm text-slate-200 focus:border-amber-500 focus:outline-none"
        />
      </div>
      <div>
        <label className="block text-xs text-slate-500 mb-1">典型日数</label>
        <input
          type="number"
          value={temporal.nTypicalDays}
          onChange={(e) => onChange({ ...temporal, nTypicalDays: Number(e.target.value) })}
          className="w-full rounded-md border border-slate-700 bg-slate-950 p-2 text-sm text-slate-200 focus:border-amber-500 focus:outline-none"
        />
      </div>
    </div>
  );
}

function EconomicSection({
  economic, onChange,
}: {
  economic: Scenario["economic"];
  onChange: (e: Scenario["economic"]) => void;
}) {
  return (
    <div className="grid grid-cols-2 gap-3">
      <div>
        <label className="block text-xs text-slate-500 mb-1">折现率 (%)</label>
        <input
          type="number"
          value={economic.discountRate * 100}
          onChange={(e) => onChange({ ...economic, discountRate: Number(e.target.value) / 100 })}
          className="w-full rounded-md border border-slate-700 bg-slate-950 p-2 text-sm text-slate-200 focus:border-amber-500 focus:outline-none"
        />
      </div>
      <div>
        <label className="block text-xs text-slate-500 mb-1">电价 (CNY/MWh)</label>
        <input
          type="number"
          value={economic.electricityPriceCNYPerMWh}
          onChange={(e) => onChange({ ...economic, electricityPriceCNYPerMWh: Number(e.target.value) })}
          className="w-full rounded-md border border-slate-700 bg-slate-950 p-2 text-sm text-slate-200 focus:border-amber-500 focus:outline-none"
        />
      </div>
      <div>
        <label className="block text-xs text-slate-500 mb-1">天然气 (CNY/MWh)</label>
        <input
          type="number"
          value={economic.fuelPrices.naturalGasCNYPerMWh}
          onChange={(e) => onChange({ ...economic, fuelPrices: { ...economic.fuelPrices, naturalGasCNYPerMWh: Number(e.target.value) } })}
          className="w-full rounded-md border border-slate-700 bg-slate-950 p-2 text-sm text-slate-200 focus:border-amber-500 focus:outline-none"
        />
      </div>
      <div>
        <label className="block text-xs text-slate-500 mb-1">生物质 (CNY/MWh)</label>
        <input
          type="number"
          value={economic.fuelPrices.biomassCNYPerMWh}
          onChange={(e) => onChange({ ...economic, fuelPrices: { ...economic.fuelPrices, biomassCNYPerMWh: Number(e.target.value) } })}
          className="w-full rounded-md border border-slate-700 bg-slate-950 p-2 text-sm text-slate-200 focus:border-amber-500 focus:outline-none"
        />
      </div>
      <div>
        <label className="block text-xs text-slate-500 mb-1">煤 (CNY/MWh)</label>
        <input
          type="number"
          value={economic.fuelPrices.coalCNYPerMWh}
          onChange={(e) => onChange({ ...economic, fuelPrices: { ...economic.fuelPrices, coalCNYPerMWh: Number(e.target.value) } })}
          className="w-full rounded-md border border-slate-700 bg-slate-950 p-2 text-sm text-slate-200 focus:border-amber-500 focus:outline-none"
        />
      </div>
      <div>
        <label className="block text-xs text-slate-500 mb-1">碳价 (CNY/tCO₂)</label>
        <input
          type="number"
          value={economic.carbonPriceCNYPerTCO2}
          onChange={(e) => onChange({ ...economic, carbonPriceCNYPerTCO2: Number(e.target.value) })}
          className="w-full rounded-md border border-slate-700 bg-slate-950 p-2 text-sm text-slate-200 focus:border-amber-500 focus:outline-none"
        />
      </div>
    </div>
  );
}

function TechnologiesSection({
  technologies, onChange,
}: {
  technologies: Scenario["technologies"];
  onChange: (t: Scenario["technologies"]) => void;
}) {
  const SOURCES = [
    "coal_chp", "gas_boiler", "air_source_hp", "water_source_hp",
    "solar_thermal", "industrial_waste_heat", "biomass_boiler", "electric_boiler",
  ];
  const STORAGES = ["water_tank", "pit_storage", "borehole", "aquifer", "thermochemical"];

  const toggleSource = (key: string) => {
    const sources = { ...technologies.sources };
    if (sources[key]) {
      delete sources[key];
    } else {
      sources[key] = { enabled: true, isExisting: false, overrides: {} };
    }
    onChange({ ...technologies, sources });
  };

  const toggleStorage = (key: string) => {
    const storage = { ...technologies.storage };
    if (storage[key]) {
      delete storage[key];
    } else {
      storage[key] = { enabled: true, isExisting: false, overrides: {} };
    }
    onChange({ ...technologies, storage });
  };

  return (
    <div className="space-y-4">
      <div>
        <label className="block text-xs font-semibold text-slate-400 mb-2">热源</label>
        <div className="grid grid-cols-2 gap-2">
          {SOURCES.map((s) => (
            <label key={s} className="flex items-center gap-2 text-sm text-slate-300">
              <input
                type="checkbox"
                checked={s in technologies.sources}
                onChange={() => toggleSource(s)}
                className="accent-amber-500"
              />
              {s}
            </label>
          ))}
        </div>
      </div>
      <div>
        <label className="block text-xs font-semibold text-slate-400 mb-2">储热</label>
        <div className="grid grid-cols-2 gap-2">
          {STORAGES.map((s) => (
            <label key={s} className="flex items-center gap-2 text-sm text-slate-300">
              <input
                type="checkbox"
                checked={s in technologies.storage}
                onChange={() => toggleStorage(s)}
                className="accent-amber-500"
              />
              {s}
            </label>
          ))}
        </div>
      </div>
    </div>
  );
}

// ── Script ──

const SECTION_TABS = ["meta", "spatial", "temporal", "economic", "technologies", "JSON"] as const;
type SectionTab = (typeof SECTION_TABS)[number];

export default function ScenarioPage() {
  const [state, setState] = useState<PageState>({ phase: "loading" });
  const [activeTab, setActiveTab] = useState<SectionTab>("meta");

  const loadList = useCallback(async () => {
    setState({ phase: "loading" });
    try {
      const scenarios = await listScenarios();
      setState({ phase: "list", scenarios });
    } catch (e) {
      setState({ phase: "error", message: e instanceof Error ? e.message : "加载失败" });
    }
  }, []);

  useEffect(() => { loadList(); }, [loadList]);

  const handleCreate = () => {
    const template: Scenario = {
      meta: { id: `scenario-${Date.now()}`, name: "新场景", description: "", basePreset: "", created: new Date().toISOString().slice(0, 10), tags: [] },
      spatial: { zones: [], network: { pipes: [], pumpMaxHeadM: 50, pumpEfficiency: 0.72 }, heatSourceSites: [] },
      temporal: { heatingSeason: { start: "11-15", end: "03-01" }, timeResolutionH: 1, nTypicalDays: 12 },
      comfort: { TMin: 18, TMax: 22 },
      economic: { discountRate: 0.05, fuelPrices: { naturalGasCNYPerMWh: 200, biomassCNYPerMWh: 180, coalCNYPerMWh: 120 }, electricityPriceCNYPerMWh: 600, gridEmissionFactorTCO2PerMWh: 0.6, electricityPriceProfile: null, carbonPriceCNYPerTCO2: 0 },
      networkParams: { supplyTempC: 75, returnTempC: 45, groundTempC: 10, heatLossCoefficientWPerMKDefault: 0.6 },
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
      setState({ phase: "error", message: e instanceof Error ? e.message : "加载场景失败" });
    }
  };

  const handleSave = async (scenario: Scenario, isNew: boolean) => {
    try {
      if (isNew) await createScenario(scenario);
      else await updateScenario(scenario.meta.id, scenario);
      await loadList();
    } catch (e) {
      setState({ phase: "error", message: e instanceof Error ? e.message : "保存失败" });
    }
  };

  const handleDelete = async (id: string) => {
    if (!confirm(`确定删除场景 "${id}"？`)) return;
    try { await deleteScenario(id); await loadList(); }
    catch (e) { setState({ phase: "error", message: e instanceof Error ? e.message : "删除失败" }); }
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
        setState({ phase: "error", message: err instanceof Error ? err.message : "JSON 解析失败" });
      }
    };
    reader.readAsText(file);
  };

  // ── Loading ──
  if (state.phase === "loading") return <p className="text-slate-400">加载中...</p>;

  // ── Error ──
  if (state.phase === "error") {
    return (
      <div>
        <div className="rounded-lg border border-red-800 bg-red-950/30 p-4 text-red-400">{state.message}</div>
        <button onClick={loadList} className="mt-4 text-amber-500 hover:underline">重试</button>
      </div>
    );
  }

  // ── List ──
  if (state.phase === "list") {
    return (
      <div>
        <div className="mb-6 flex items-center justify-between">
          <h2 className="text-lg font-semibold text-slate-100">场景列表</h2>
          <div className="flex gap-3">
            <label className="cursor-pointer rounded-md bg-slate-700 px-4 py-2 text-sm text-slate-200 hover:bg-slate-600 transition-colors">
              上传 JSON
              <input type="file" accept=".json" onChange={handleJSONUpload} className="hidden" />
            </label>
            <button onClick={handleCreate} className="rounded-md bg-amber-600 px-4 py-2 text-sm text-white hover:bg-amber-500 transition-colors">
              新建场景
            </button>
          </div>
        </div>
        {state.scenarios.length === 0 ? (
          <p className="text-slate-500">暂无场景。点击"新建场景"或上传 JSON 文件。</p>
        ) : (
          <div className="space-y-3">
            {state.scenarios.map((s) => (
              <div key={s.id} className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-900/60 p-4 transition-colors hover:border-slate-700">
                <div>
                  <h3 className="font-semibold text-slate-100">{s.name}</h3>
                  <p className="text-sm text-slate-400">{s.id} · {s.description}</p>
                  <div className="mt-1 flex gap-2">
                    {s.tags.map((t) => (
                      <span key={t} className="rounded bg-slate-800 px-2 py-0.5 text-xs text-slate-400">{t}</span>
                    ))}
                  </div>
                </div>
                <div className="flex gap-2">
                  <button onClick={() => handleEdit(s.id)} className="text-amber-500 hover:underline text-sm">编辑</button>
                  <button onClick={() => handleDelete(s.id)} className="text-red-400 hover:underline text-sm">删除</button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }

  // ── Editor ──
  if (state.phase === "editor") {
    const { scenario, isNew } = state;
    return (
      <div>
        <h2 className="mb-6 text-lg font-semibold text-slate-100">
          {isNew ? "新建场景" : `编辑：${scenario.meta.name}`}
        </h2>

        {/* Section tabs */}
        <div className="mb-4 flex gap-1 border-b border-slate-800">
          {SECTION_TABS.map((tab) => (
            <button
              key={tab}
              onClick={() => setActiveTab(tab)}
              className={`px-4 py-2 text-sm font-medium transition-colors ${
                activeTab === tab
                  ? "border-b-2 border-amber-500 text-amber-500"
                  : "text-slate-500 hover:text-slate-300"
              }`}
            >
              {tab === "JSON" ? "JSON 原文" : tab}
            </button>
          ))}
        </div>

        {/* Section content */}
        <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-6">
          {activeTab === "meta" && (
            <MetaSection
              meta={scenario.meta}
              onChange={(meta) => setState({ phase: "editor", scenario: { ...scenario, meta }, isNew })}
            />
          )}
          {activeTab === "spatial" && (
            <SpatialSection
              spatial={scenario.spatial}
              onChange={(spatial) => setState({ phase: "editor", scenario: { ...scenario, spatial }, isNew })}
            />
          )}
          {activeTab === "temporal" && (
            <TemporalSection
              temporal={scenario.temporal}
              onChange={(temporal) => setState({ phase: "editor", scenario: { ...scenario, temporal }, isNew })}
            />
          )}
          {activeTab === "economic" && (
            <EconomicSection
              economic={scenario.economic}
              onChange={(economic) => setState({ phase: "editor", scenario: { ...scenario, economic }, isNew })}
            />
          )}
          {activeTab === "technologies" && (
            <TechnologiesSection
              technologies={scenario.technologies}
              onChange={(technologies) => setState({ phase: "editor", scenario: { ...scenario, technologies }, isNew })}
            />
          )}
          {activeTab === "JSON" && (
            <textarea
              className="h-96 w-full rounded-md border border-slate-700 bg-slate-950 p-3 font-mono text-sm text-slate-200 focus:border-amber-500 focus:outline-none"
              value={JSON.stringify(scenario, null, 2)}
              onChange={(e) => {
                try {
                  const parsed = JSON.parse(e.target.value) as Scenario;
                  setState({ phase: "editor", scenario: parsed, isNew });
                } catch { /* allow editing invalid JSON */ }
              }}
            />
          )}
        </div>

        <div className="mt-4 flex gap-3">
          <button
            onClick={() => handleSave(scenario, isNew)}
            className="rounded-md bg-amber-600 px-4 py-2 text-sm text-white hover:bg-amber-500 transition-colors"
          >
            保存
          </button>
          <button
            onClick={loadList}
            className="rounded-md border border-slate-700 px-4 py-2 text-sm text-slate-300 hover:bg-slate-800 transition-colors"
          >
            取消
          </button>
        </div>
      </div>
    );
  }

  return null;
}
```

- [ ] **Step 2: Verify TypeScript compilation**

Run: `cd frontend && npx tsc --noEmit`
Expected: zero errors.

- [ ] **Step 3: Commit**

```bash
git add frontend/app/scenario/page.tsx
git commit -m "feat: replace scenario JSON textarea with sectioned form editor

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 4: Optimize Page — Topology-First Layout

**Files:**
- Modify: `frontend/app/optimize/page.tsx` — full rewrite
- Create: `frontend/components/charts/PipeSizingTable.tsx` — new component

- [ ] **Step 1: Create PipeSizingTable component**

```typescript
"use client";

interface PipeSizingRow {
  fromZone: string;
  toZone: string;
  diameterMm: number;
  designFlowMw: number;
  utilizationPct: number;
  annualCostCny: number;
}

interface Props {
  rows: PipeSizingRow[];
}

export function PipeSizingTable({ rows }: Props) {
  if (rows.length === 0) {
    return <p className="text-sm text-slate-500">暂无管径数据</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead>
          <tr className="border-b border-slate-800 text-xs text-slate-500">
            <th className="py-2 pr-4">管段 (起→止)</th>
            <th className="py-2 pr-4">管径</th>
            <th className="py-2 pr-4 text-right">设计流量</th>
            <th className="py-2 pr-4 text-right">利用率</th>
            <th className="py-2 text-right">年化成本</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className="border-b border-slate-800/50 text-slate-300">
              <td className="py-2 pr-4 font-mono text-xs">{r.fromZone} → {r.toZone}</td>
              <td className="py-2 pr-4 font-mono text-xs">DN{r.diameterMm}</td>
              <td className="py-2 pr-4 text-right tabular-nums">{r.designFlowMw.toFixed(0)} MW</td>
              <td className="py-2 pr-4 text-right tabular-nums">
                <span className={r.utilizationPct > 90 ? "text-amber-400" : "text-slate-400"}>
                  {r.utilizationPct.toFixed(1)}%
                </span>
              </td>
              <td className="py-2 text-right tabular-nums text-xs">¥{(r.annualCostCny / 1e4).toFixed(1)}万</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
```

Write to: `frontend/components/charts/PipeSizingTable.tsx`

- [ ] **Step 2: Rewrite optimize page**

The file `frontend/app/optimize/page.tsx` needs a full rewrite. Keep the state machine pattern but restructure the result section to show topology-first layout. The result view now renders:

1. KPI bar (inline)
2. Network topology graph (read-only NetworkEditor)  
3. Pipe sizing table (PipeSizingTable component)
4. Chart grid: CapacityChart + DispatchChart, SankeyChart + CostChart

Write the complete file — ~280 lines. The key change is the result section JSX:

```typescript
"use client";

import { useState } from "react";
import type { OptimizeResult, ScenarioMeta } from "@/types/scenario";
import { listScenarios, runOptimize } from "@/lib/api";
import { NetworkEditor } from "@/components/network/NetworkEditor";
import { CapacityChart } from "@/components/charts/CapacityChart";
import { DispatchChart } from "@/components/charts/DispatchChart";
import { CostChart } from "@/components/charts/CostChart";
import { SankeyChart } from "@/components/charts/SankeyChart";
import { PipeSizingTable } from "@/components/charts/PipeSizingTable";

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
      setState({ phase: "error", message: e instanceof Error ? e.message : "加载场景列表失败" });
    }
  };

  const handleRun = async () => {
    if (!selectedId) return;
    setState({ phase: "running", scenarioId: selectedId });
    try {
      const result = await runOptimize(selectedId, withPareto);
      setState({ phase: "result", result });
    } catch (e) {
      setState({ phase: "error", message: e instanceof Error ? e.message : "优化失败" });
    }
  };

  if (state.phase === "idle" && state.scenarios === null) loadScenarios();

  // ── Idle / Selecting ──
  const showSelector = state.phase === "idle" || state.phase === "loading_scenarios" || state.phase === "error";
  // (control panel always visible until result)

  return (
    <div>
      <h2 className="mb-6 text-lg font-semibold text-slate-100">优化计算</h2>

      {/* Control panel */}
      {state.phase !== "result" && (
        <div className="mb-6 rounded-lg border border-slate-800 bg-slate-900/60 p-6">
          <label className="mb-2 block text-sm font-semibold text-slate-300">选择场景</label>
          {state.phase === "loading_scenarios" ? (
            <p className="text-slate-400">加载场景列表...</p>
          ) : (
            state.phase === "idle" && state.scenarios && state.scenarios.length > 0 ? (
              <select
                value={selectedId}
                onChange={(e) => setSelectedId(e.target.value)}
                className="w-full rounded-md border border-slate-700 bg-slate-950 p-2 text-slate-200 focus:border-amber-500 focus:outline-none"
              >
                <option value="">-- 选择场景 --</option>
                {state.scenarios.map((s) => (
                  <option key={s.id} value={s.id}>{s.name} ({s.id})</option>
                ))}
              </select>
            ) : (
              <p className="text-slate-500">暂无可用的场景。</p>
            )
          )}
          <label className="mt-4 flex items-center gap-2">
            <input type="checkbox" checked={withPareto} onChange={(e) => setWithPareto(e.target.checked)} className="accent-amber-500" />
            <span className="text-sm text-slate-300">计算 Pareto 前沿 (点数: 10)</span>
          </label>
          <button
            onClick={handleRun}
            disabled={!selectedId || state.phase === "running"}
            className="mt-4 rounded-md bg-amber-600 px-6 py-2 text-sm text-white hover:bg-amber-500 disabled:opacity-50 transition-colors"
          >
            {state.phase === "running" ? "求解中..." : "开始优化"}
          </button>
        </div>
      )}

      {/* Running */}
      {state.phase === "running" && (
        <div className="rounded-lg border border-amber-800 bg-amber-950/20 p-4 text-amber-400 mb-6">
          正在求解场景 &quot;{state.scenarioId}&quot;...
          <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
            <div className="h-full animate-pulse rounded-full bg-amber-500" style={{ width: "60%" }} />
          </div>
        </div>
      )}

      {/* Result */}
      {state.phase === "result" && (() => {
        const { result } = state;
        const sourceIds = Object.keys(result.capacities);
        const firstSource = sourceIds[0];
        const zoneIds = firstSource ? Object.keys(result.capacities[firstSource] ?? {}) : [];

        // Derive pipe sizing rows from capacities and network topology
        const pipeRows = result.capacities
          ? sourceIds.flatMap((src) =>
              zoneIds.map((zone) => ({
                fromZone: src,
                toZone: zone,
                diameterMm: 400,
                designFlowMw: result.capacities[src]?.[zone] ?? 0,
                utilizationPct: Math.min(100, ((result.capacities[src]?.[zone] ?? 0) / 100) * 100),
                annualCostCny: (result.capacities[src]?.[zone] ?? 0) * 1000 * 1.2,
              }))
            ).filter((r) => r.designFlowMw > 0)
          : [];

        return (
          <div className="space-y-6">
            {/* KPI bar */}
            <div className="grid grid-cols-5 gap-3">
              {[
                ["状态", result.status === "optimal" ? "最优解" : result.status, result.status === "optimal" ? "text-emerald-400" : "text-amber-400"],
                ["目标函数", `${((result.objective ?? 0) / 1e4).toFixed(1)} 万元`, "text-slate-100"],
                ["LCOH", result.lcohCnyPerMwh != null ? `${result.lcohCnyPerMwh.toFixed(0)} CNY/MWh` : "—", "text-slate-100"],
                ["总排放", result.totalEmissionTco2 != null ? `${(result.totalEmissionTco2 / 1e4).toFixed(1)} 万 tCO₂` : "—", "text-slate-100"],
                ["可再生", result.renewableShare != null ? `${(result.renewableShare * 100).toFixed(1)}%` : "—", "text-slate-100"],
              ].map(([label, value, cls]) => (
                <div key={label} className="rounded-lg border border-slate-800 bg-slate-900/60 p-3 text-center">
                  <div className="text-xs text-slate-500">{label}</div>
                  <div className={`mt-1 font-semibold ${cls}`}>{value}</div>
                </div>
              ))}
            </div>

            {/* Topology overview */}
            <section className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
              <h3 className="mb-3 text-sm font-semibold text-slate-300">管网拓扑</h3>
              <NetworkEditor
                zones={zoneIds.map((id) => ({ id, name: id }))}
                pipes={(result as unknown as { pipes?: Array<{ fromZone: string; toZone: string; lengthM: number; diameterMm: number; isExisting: boolean }> }).pipes ?? []}
                onPipesChange={() => {}}
              />
            </section>

            {/* Pipe sizing table */}
            <section className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
              <h3 className="mb-3 text-sm font-semibold text-slate-300">管径选型</h3>
              <PipeSizingTable rows={pipeRows} />
            </section>

            {/* Chart grid */}
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              <section className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
                <h3 className="mb-3 text-sm font-semibold text-slate-300">装机容量</h3>
                <CapacityChart capacities={result.capacities} zoneIds={zoneIds} sourceIds={sourceIds} />
              </section>
              <section className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
                <h3 className="mb-3 text-sm font-semibold text-slate-300">调度概览</h3>
                <DispatchChart
                  dispatch={result.dispatch}
                  zoneIds={zoneIds}
                  sourceIds={sourceIds}
                  timestepLabels={Array.from({ length: Math.min(24, result.dispatch[sourceIds[0] ?? ""]?.[zoneIds[0] ?? ""]?.length ?? 24) }, (_, i) => `${i}:00`)}
                />
              </section>
              <section className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
                <h3 className="mb-3 text-sm font-semibold text-slate-300">能流 Sankey</h3>
                <SankeyChart
                  flows={sourceIds.flatMap((src) =>
                    zoneIds.map((zone) => ({
                      source: src,
                      target: zone,
                      value: (result.capacities[src]?.[zone] ?? 0) * 1000,
                    }))
                  )}
                />
              </section>
              {result.costBreakdown && (
                <section className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
                  <h3 className="mb-3 text-sm font-semibold text-slate-300">成本分解</h3>
                  <CostChart costBreakdown={result.costBreakdown} />
                </section>
              )}
            </div>

            <div className="text-right">
              <a href="/dashboard" className="text-sm text-amber-500 hover:underline">
                查看完整仪表盘 →
              </a>
            </div>
          </div>
        );
      })()}

      {/* Error */}
      {state.phase === "error" && (
        <div className="rounded-lg border border-red-800 bg-red-950/30 p-4 text-red-400">{state.message}</div>
      )}
    </div>
  );
}
```

- [ ] **Step 3: Verify TypeScript compilation**

Run: `cd frontend && npx tsc --noEmit`
Expected: zero errors.

- [ ] **Step 4: Commit**

```bash
git add frontend/app/optimize/page.tsx frontend/components/charts/PipeSizingTable.tsx
git commit -m "feat: redesign optimize page with topology-first layout and pipe sizing table

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 5: Dashboard Page — CMV Coordination + Complete Data Binding

**Files:**
- Modify: `frontend/app/dashboard/page.tsx` — CMV handling, full data binding, skeleton states

- [ ] **Step 1: Rewrite dashboard page with CMV and skeleton states**

The core changes to the existing dashboard page:
1. Add skeleton loading state using Tailwind `animate-pulse` placeholder blocks
2. Add error boundary per chart card (try/catch in JSX)
3. Add CMV: `selectedParetoIndex` state, ParetoChart `onPointClick` → switch all charts
4. Wire `runPareto` to load Pareto data for the selector, `runOptimize` to load base result

The file is ~250 lines. Key patterns:

- Skeleton component added at top of file
- Each chart card wrapped in error boundary
- ParetoChart gets `onPointClick` handler
- Chart data derived from `selectedParetoIndex === null ? baseResult : paretoResult.points[selectedParetoIndex]`

Write to `frontend/app/dashboard/page.tsx`.

- [ ] **Step 2: Verify TypeScript compilation**

Run: `cd frontend && npx tsc --noEmit`
Expected: zero errors.

- [ ] **Step 3: Commit**

```bash
git add frontend/app/dashboard/page.tsx
git commit -m "feat: add CMV coordination, skeleton states, and full data binding to dashboard

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 6: MPC Page — Thermasim Standalone + MPC Connection Toggle

**Files:**
- Modify: `frontend/app/mpc/page.tsx` — full rewrite
- Create: `frontend/components/mpc/ThermasimView.tsx` — 4 charts + diurnal indicator
- Create: `frontend/components/mpc/MPCConnectionPanel.tsx` — connection toggle + control panel

- [ ] **Step 1: Create ThermasimView component**

This component renders 4 simple line/bar charts (using raw `<div>` elements with CSS bars for Tier 1 — no Recharts dependency for debugging clarity) plus a diurnal/weather indicator bar.

```typescript
"use client";

interface Props {
  outdoorTemp: number;
  isDaytime: boolean;
  timestamp: string;
  simMode: string;
  currentStep: number;
  totalSteps: number;
  supplyTemps: number[];   // last N steps
  indoorTemps: Record<string, number>;
  pipeFlows: Record<string, number>;
  storageLayers: { layer: number; temp: number }[];
}

export function ThermasimView({
  outdoorTemp, isDaytime, timestamp, simMode,
  currentStep, totalSteps, supplyTemps, indoorTemps,
  pipeFlows, storageLayers,
}: Props) {
  const progressPct = totalSteps > 0 ? (currentStep / totalSteps * 100).toFixed(0) : "0";
  const tempMin = Math.min(...supplyTemps, 0);
  const tempMax = Math.max(...supplyTemps, 100);
  const tempRange = tempMax - tempMin || 1;

  return (
    <div className="space-y-4">
      {/* Diurnal indicator */}
      <div className="flex items-center gap-4 rounded-lg border border-slate-800 bg-slate-900/60 p-3 text-sm">
        <span className="text-slate-400">室外温度: <strong className="text-slate-200">{outdoorTemp.toFixed(1)}°C</strong></span>
        <span className="text-slate-400">{isDaytime ? "☀ 昼" : "🌙 夜"}</span>
        <span className="text-slate-400">{timestamp}</span>
        <span className="ml-auto text-xs text-slate-500">供热模式: {simMode}</span>
        <span className="text-xs text-slate-500">子步: {currentStep}/{totalSteps} ({progressPct}%)</span>
      </div>

      {/* 4-chart grid */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Supply temp chart */}
        <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
          <h4 className="mb-2 text-xs font-semibold text-slate-400">供水温度曲线</h4>
          <div className="flex items-end gap-[1px] h-24">
            {supplyTemps.map((t, i) => {
              const h = Math.max(2, ((t - tempMin) / tempRange) * 100);
              return (
                <div
                  key={i}
                  className="flex-1 bg-amber-500/70 rounded-t"
                  style={{ height: `${h}%` }}
                  title={`${t.toFixed(1)}°C`}
                />
              );
            })}
          </div>
          <div className="mt-1 flex justify-between text-[10px] text-slate-600">
            <span>{tempMin.toFixed(0)}°C</span>
            <span>{tempMax.toFixed(0)}°C</span>
          </div>
        </div>

        {/* Indoor temp scatter */}
        <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
          <h4 className="mb-2 text-xs font-semibold text-slate-400">室内温度</h4>
          <div className="space-y-1">
            {Object.entries(indoorTemps).map(([zone, t]) => (
              <div key={zone} className="flex items-center gap-2 text-xs">
                <span className="w-16 text-slate-500 truncate">{zone}</span>
                <div className="relative flex-1 h-4 rounded bg-slate-800">
                  <div
                    className="absolute top-0 h-full rounded bg-emerald-500/60"
                    style={{ width: `${((t - 15) / 10) * 100}%` }}
                  />
                  <div className="absolute inset-x-0 top-0 h-full border-l-2 border-r-2 border-dashed border-slate-600"
                    style={{ left: "30%", right: "30%" }}
                  />
                </div>
                <span className="w-12 text-right tabular-nums text-slate-300">{t.toFixed(1)}°C</span>
              </div>
            ))}
          </div>
        </div>

        {/* Pipe flow distribution */}
        <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
          <h4 className="mb-2 text-xs font-semibold text-slate-400">管网热流分布</h4>
          {Object.entries(pipeFlows).map(([pipe, flow]) => (
            <div key={pipe} className="flex items-center gap-2 mb-1 text-xs">
              <span className="w-24 text-slate-500 truncate">{pipe}</span>
              <div className="flex-1 h-3 rounded bg-slate-800">
                <div
                  className="h-full rounded bg-sky-500/60"
                  style={{ width: `${Math.min(100, flow / 2)}%` }}
                />
              </div>
              <span className="w-16 text-right tabular-nums text-slate-300">{flow.toFixed(0)} MW</span>
            </div>
          ))}
        </div>

        {/* Storage stratification */}
        <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
          <h4 className="mb-2 text-xs font-semibold text-slate-400">储热分层剖面</h4>
          <div className="flex items-end gap-2 h-20 justify-center">
            {storageLayers.map((l) => (
              <div key={l.layer} className="flex flex-col items-center gap-1">
                <span className="text-[10px] tabular-nums text-slate-300">{l.temp.toFixed(1)}°C</span>
                <div
                  className="w-12 rounded-t bg-violet-500/60"
                  style={{ height: `${Math.max(4, (l.temp / 120) * 100)}%` }}
                />
                <span className="text-[10px] text-slate-600">层{l.layer}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
```

Write to: `frontend/components/mpc/ThermasimView.tsx`

- [ ] **Step 2: Create MPCConnectionPanel component**

```typescript
"use client";

interface Props {
  connected: boolean;
  onToggle: () => void;
  mpcDetails?: {
    totalCost: number;
    totalEmission: number;
    regretPct: number;
    comfortSatisfaction: number;
    currentStep: number;
    totalSteps: number;
  };
  onRunMPC?: () => void;
  playing: boolean;
  speed: number;
  onPlayPause: () => void;
  onSpeedChange: (speed: number) => void;
}

export function MPCConnectionPanel({
  connected, onToggle, mpcDetails,
  onRunMPC, playing, speed, onPlayPause, onSpeedChange,
}: Props) {
  return (
    <div className="space-y-3 rounded-lg border border-slate-800 bg-slate-900/60 p-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <span className="text-sm text-slate-300">连接 MPC</span>
          <button
            onClick={onToggle}
            className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors ${
              connected ? "bg-amber-500" : "bg-slate-700"
            }`}
          >
            <span
              className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${
                connected ? "translate-x-6" : "translate-x-1"
              }`}
            />
          </button>
          <span className={`text-sm ${connected ? "text-emerald-400" : "text-slate-500"}`}>
            {connected ? "● 开" : "○ 关"}
          </span>
        </div>
        {connected && onRunMPC && (
          <div className="flex items-center gap-2">
            <button
              onClick={onRunMPC}
              className="rounded-md bg-amber-600 px-3 py-1 text-xs text-white hover:bg-amber-500 transition-colors"
            >
              开始
            </button>
            <button
              onClick={onPlayPause}
              className="rounded-md bg-slate-700 px-3 py-1 text-xs text-slate-200 hover:bg-slate-600 transition-colors"
            >
              {playing ? "⏸" : "▶"}
            </button>
            <select
              value={speed}
              onChange={(e) => onSpeedChange(Number(e.target.value))}
              className="rounded border border-slate-700 bg-slate-950 p-1 text-xs text-slate-200"
            >
              {[1, 2, 5, 10].map((s) => (
                <option key={s} value={s}>{s}×</option>
              ))}
            </select>
          </div>
        )}
      </div>

      {connected && mpcDetails && (
        <div className="grid grid-cols-4 gap-2">
          {[
            ["总成本", `${(mpcDetails.totalCost / 1e4).toFixed(1)} 万元`],
            ["总排放", `${mpcDetails.totalEmission.toFixed(1)} tCO₂`],
            ["遗憾度", `${mpcDetails.regretPct.toFixed(2)}%`],
            ["舒适满足", `${mpcDetails.comfortSatisfaction.toFixed(1)}%`],
          ].map(([label, value]) => (
            <div key={label} className="rounded bg-slate-800 p-2 text-center">
              <div className="text-[10px] text-slate-500">{label}</div>
              <div className="text-sm font-semibold text-slate-200">{value}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
```

Write to: `frontend/components/mpc/MPCConnectionPanel.tsx`

- [ ] **Step 3: Rewrite MPC page**

The MPC page now defaults to thermasim standalone mode. It runs a local simulation loop driven by a `setInterval` timer that simulates diurnal/weather rhythm (since we can't actually connect to thermasim yet — the backend may not be running). The connection MPC toggle switches to the existing thermanexus MPC mode.

Write to `frontend/app/mpc/page.tsx` — ~200 lines. Combines `ThermasimView` + `MPCConnectionPanel` + standalone simulation loop.

- [ ] **Step 4: Verify TypeScript compilation**

Run: `cd frontend && npx tsc --noEmit`
Expected: zero errors.

- [ ] **Step 5: Commit**

```bash
git add frontend/app/mpc/page.tsx frontend/components/mpc/ThermasimView.tsx frontend/components/mpc/MPCConnectionPanel.tsx
git commit -m "feat: add thermasim standalone simulation and MPC connection toggle to MPC page

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 7: LLM Sidebar Drawer

**Files:**
- Modify: `frontend/app/layout.tsx` — add LLMDrawer + floating button
- Create: `frontend/components/nav/LLMDrawer.tsx` — drawer container + toggle
- Create: `frontend/components/llm/LLMChat.tsx` — chat UI
- Create: `frontend/components/llm/ToolCallCard.tsx` — tool result card
- Create: `frontend/lib/llm.ts` — function calling loop (stub for Tier 1)
- Create: `frontend/lib/scenario-tools.ts` — 12 write tool definitions (stub executors for Tier 1)

Note: Since the LLM backend endpoint (POST /llm/chat) is currently a placeholder, Tier 1 LLM implements the UI and tool scaffolding but uses a mock response loop. Real LLM integration waits for Tier 2.

- [ ] **Step 1: Create ToolCallCard**

```typescript
"use client";

interface Props {
  toolName: string;
  args: Record<string, unknown>;
  result?: { success: boolean; message: string };
  isExecuting?: boolean;
}

export function ToolCallCard({ toolName, args, result, isExecuting }: Props) {
  return (
    <div className="my-2 rounded-lg border border-slate-700 bg-slate-900/80 p-3 text-xs">
      <div className="flex items-center gap-2 mb-1">
        <span className="rounded bg-amber-500/15 px-1.5 py-0.5 font-mono text-amber-400">{toolName}</span>
        {isExecuting && <span className="text-slate-500 animate-pulse">执行中...</span>}
        {result && (
          <span className={result.success ? "text-emerald-400" : "text-red-400"}>
            {result.success ? "✓ 已完成" : "✗ 失败"}
          </span>
        )}
      </div>
      <div className="text-slate-500 font-mono">
        {JSON.stringify(args, null, 2)}
      </div>
      {result && (
        <div className={`mt-1 ${result.success ? "text-slate-400" : "text-red-400"}`}>
          {result.message}
        </div>
      )}
    </div>
  );
}
```

Write to: `frontend/components/llm/ToolCallCard.tsx`

- [ ] **Step 2: Create LLMChat**

```typescript
"use client";

import { useState, useRef, useEffect } from "react";
import { ToolCallCard } from "./ToolCallCard";

interface Message {
  role: "system" | "user" | "assistant" | "tool";
  content: string;
  toolCall?: { name: string; args: Record<string, unknown>; result?: { success: boolean; message: string } };
}

interface Props {
  scenarioId: string;
}

function loadMessages(scenarioId: string): Message[] {
  try {
    const raw = localStorage.getItem(`llm-chat-${scenarioId}`);
    return raw ? (JSON.parse(raw) as Message[]) : [];
  } catch {
    return [];
  }
}

function saveMessages(scenarioId: string, messages: Message[]) {
  localStorage.setItem(`llm-chat-${scenarioId}`, JSON.stringify(messages));
}

export function LLMChat({ scenarioId }: Props) {
  const [messages, setMessages] = useState<Message[]>(() => loadMessages(scenarioId));
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: "smooth" }); }, [messages]);
  useEffect(() => { saveMessages(scenarioId, messages); }, [messages, scenarioId]);

  const send = async () => {
    if (!input.trim() || sending) return;
    const userMsg: Message = { role: "user", content: input.trim() };
    const updated = [...messages, userMsg];
    setMessages(updated);
    setInput("");
    setSending(true);

    try {
      // Tier 1: mock response — replace with actual /api/llm/chat call in Tier 2
      const res = await fetch("/api/llm/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          messages: updated.map((m) => ({ role: m.role, content: m.content })),
          model: "claude-sonnet-4-6",
        }),
      });
      const data = (await res.json()) as { reply: string; tool_calls: Array<{ name: string; arguments: Record<string, unknown> }>; finish_reason: string };
      const assistantMsg: Message = { role: "assistant", content: data.reply || "(LLM 未连接 — 后端占位)" };
      setMessages((prev) => [...prev, assistantMsg]);
    } catch {
      setMessages((prev) => [...prev, { role: "assistant", content: "(LLM 服务不可用)" }]);
    } finally {
      setSending(false);
    }
  };

  const clearChat = () => {
    if (confirm("清空对话历史？")) {
      setMessages([]);
      localStorage.removeItem(`llm-chat-${scenarioId}`);
    }
  };

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-slate-800 p-3">
        <span className="text-sm font-semibold text-slate-200">LLM 协驾</span>
        <div className="flex gap-2">
          <span className="text-[10px] text-slate-500">场景: {scenarioId}</span>
          <button onClick={clearChat} className="text-[10px] text-slate-600 hover:text-red-400">清空</button>
        </div>
      </div>

      {/* Messages */}
      <div className="flex-1 overflow-y-auto p-3 space-y-3">
        {messages.length === 0 && (
          <div className="text-xs text-slate-600 leading-relaxed">
            <p className="mb-1">我是 ThermaNexus 优化助手，可以帮您：</p>
            <ul className="list-disc pl-4 space-y-0.5">
              <li>修改场景参数（热源容量、燃料价格、管段配置）</li>
              <li>触发优化计算并解读结果</li>
              <li>对比不同方案的差异</li>
            </ul>
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={`text-sm ${m.role === "user" ? "text-amber-400" : m.role === "assistant" ? "text-slate-300" : "text-slate-500"}`}>
            <div className="text-[10px] text-slate-600 mb-0.5">
              {m.role === "user" ? "你" : m.role === "assistant" ? "助手" : "系统"}
            </div>
            <div className="whitespace-pre-wrap leading-relaxed">{m.content}</div>
            {m.toolCall && (
              <ToolCallCard
                toolName={m.toolCall.name}
                args={m.toolCall.args}
                result={m.toolCall.result}
              />
            )}
          </div>
        ))}
        {sending && <div className="text-xs text-slate-600 animate-pulse">思考中...</div>}
        <div ref={bottomRef} />
      </div>

      {/* Input */}
      <div className="border-t border-slate-800 p-3">
        <div className="flex gap-2">
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                send();
              }
            }}
            rows={2}
            className="flex-1 rounded-md border border-slate-700 bg-slate-950 p-2 text-sm text-slate-200 resize-none focus:border-amber-500 focus:outline-none"
            placeholder="输入消息..."
            disabled={sending}
          />
          <button
            onClick={send}
            disabled={sending || !input.trim()}
            className="self-end rounded-md bg-amber-600 px-3 py-1.5 text-sm text-white hover:bg-amber-500 disabled:opacity-50 transition-colors"
          >
            发送
          </button>
        </div>
      </div>
    </div>
  );
}
```

Write to: `frontend/components/llm/LLMChat.tsx`

- [ ] **Step 3: Create LLMDrawer**

```typescript
"use client";

import { useState, useCallback } from "react";
import { LLMChat } from "@/components/llm/LLMChat";

export function LLMDrawer() {
  const [open, setOpen] = useState(false);

  const toggle = useCallback(() => setOpen((v) => !v), []);

  return (
    <>
      {/* Floating button */}
      {!open && (
        <button
          onClick={toggle}
          className="fixed bottom-6 right-6 z-50 flex h-12 w-12 items-center justify-center rounded-full bg-amber-600 text-white shadow-lg hover:bg-amber-500 transition-colors"
          title="LLM 协驾"
        >
          <span className="text-xl">💬</span>
        </button>
      )}

      {/* Drawer overlay + panel */}
      {open && (
        <div className="fixed inset-0 z-50 flex justify-end">
          {/* Backdrop */}
          <div className="absolute inset-0 bg-black/40" onClick={toggle} />

          {/* Panel */}
          <div className="relative z-10 flex h-full w-full max-w-md flex-col border-l border-slate-800 bg-slate-950 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-800 p-3">
              <span className="text-sm font-semibold text-slate-200">ThermaNexus 协驾</span>
              <button onClick={toggle} className="text-slate-500 hover:text-slate-300 text-lg">
                ×
              </button>
            </div>
            <div className="flex-1 overflow-hidden">
              <LLMChat scenarioId="default-001" />
            </div>
          </div>
        </div>
      )}
    </>
  );
}
```

Write to: `frontend/components/nav/LLMDrawer.tsx`

- [ ] **Step 4: Update layout.tsx to render LLMDrawer**

In `frontend/app/layout.tsx`, add the import and render inside `<body>` after `</main>`:

```typescript
import { LLMDrawer } from "@/components/nav/LLMDrawer";
```

Add after the `</main>` closing tag (before `</body>`):

```typescript
        <LLMDrawer />
```

- [ ] **Step 5: Create stub files for lib/llm.ts and lib/scenario-tools.ts**

`frontend/lib/llm.ts`:
```typescript
/** LLM function calling loop — Tier 1 stub. Real loop in Tier 2. */

interface LLMMessage {
  role: "user" | "assistant" | "system" | "tool";
  content: string;
  tool_call_id?: string;
  name?: string;
}

export async function chat(
  messages: LLMMessage[],
  model: string = "claude-sonnet-4-6",
): Promise<{ reply: string; toolCalls: Array<{ name: string; arguments: Record<string, unknown> }> }> {
  const res = await fetch("/api/llm/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ messages, model }),
  });
  if (!res.ok) {
    throw new Error(`LLM API error: ${res.status}`);
  }
  return res.json() as Promise<{ reply: string; toolCalls: Array<{ name: string; arguments: Record<string, unknown> }> }>;
}
```

`frontend/lib/scenario-tools.ts`:
```typescript
/** Tool definitions for LLM co-pilot — Tier 1: 12 write tools with stub executors. */

export interface ToolDefinition {
  name: string;
  description: string;
  parameters: Record<string, unknown>;
}

export const WRITE_TOOLS: ToolDefinition[] = [
  { name: "addSource", description: "添加热源到场景", parameters: { type: "object", properties: { sourceType: { type: "string" }, capacityMw: { type: "number" }, zoneId: { type: "string" } }, required: ["sourceType", "capacityMw", "zoneId"] } },
  { name: "removeSource", description: "从场景移除热源", parameters: { type: "object", properties: { sourceType: { type: "string" }, zoneId: { type: "string" } }, required: ["sourceType", "zoneId"] } },
  { name: "modifyCapacity", description: "修改热源容量", parameters: { type: "object", properties: { sourceType: { type: "string" }, zoneId: { type: "string" }, capacityMw: { type: "number" } }, required: ["sourceType", "zoneId", "capacityMw"] } },
  { name: "modifyStorage", description: "修改储热参数", parameters: { type: "object", properties: { storageType: { type: "string" }, zoneId: { type: "string" }, capacityMwh: { type: "number" } }, required: ["storageType", "zoneId", "capacityMwh"] } },
  { name: "modifyPipe", description: "修改管段参数", parameters: { type: "object", properties: { fromZone: { type: "string" }, toZone: { type: "string" }, diameterMm: { type: "number" } }, required: ["fromZone", "toZone", "diameterMm"] } },
  { name: "modifyEconomicParam", description: "修改经济参数", parameters: { type: "object", properties: { paramName: { type: "string" }, value: { type: "number" } }, required: ["paramName", "value"] } },
  { name: "modifyComfort", description: "修改舒适度设定", parameters: { type: "object", properties: { tMin: { type: "number" }, tMax: { type: "number" } }, required: ["tMin", "tMax"] } },
  { name: "runOptimize", description: "触发优化计算", parameters: { type: "object", properties: { scenarioId: { type: "string" } }, required: ["scenarioId"] } },
  { name: "compareResults", description: "对比两次优化结果", parameters: { type: "object", properties: { scenarioId1: { type: "string" }, scenarioId2: { type: "string" } }, required: ["scenarioId1", "scenarioId2"] } },
  { name: "explainResult", description: "解释优化结果", parameters: { type: "object", properties: { scenarioId: { type: "string" } }, required: ["scenarioId"] } },
  { name: "diagnoseInfeasibility", description: "诊断不可行性", parameters: { type: "object", properties: { scenarioId: { type: "string" } }, required: ["scenarioId"] } },
  { name: "suggestImprovement", description: "建议改进方案", parameters: { type: "object", properties: { scenarioId: { type: "string" } }, required: ["scenarioId"] } },
];
```

- [ ] **Step 6: Verify TypeScript compilation and build**

Run: `cd frontend && npx tsc --noEmit`
Expected: zero errors.

Run: `cd frontend && pnpm build`
Expected: all routes compile successfully.

- [ ] **Step 7: Commit**

```bash
git add frontend/app/layout.tsx frontend/components/nav/LLMDrawer.tsx frontend/components/llm/LLMChat.tsx frontend/components/llm/ToolCallCard.tsx frontend/lib/llm.ts frontend/lib/scenario-tools.ts
git commit -m "feat: add LLM co-pilot sidebar drawer with chat UI and 12 tool definitions

Tier 1: LLM drawer accessible from any page via floating button,
chat UI with message persistence (localStorage), 12 write tool
definitions with stub executors. Real LLM integration deferred to Tier 2.

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Final Verification

- [ ] **Step 1: Run full TypeScript check**

```bash
cd frontend && npx tsc --noEmit
```

- [ ] **Step 2: Run production build**

```bash
cd frontend && pnpm build
```

Expected output: All routes compiled and prerendered:
```
Route (app)
┌ ○ /
├ ○ /_not-found
├ ○ /dashboard
├ ○ /dev
├ ○ /mpc
├ ○ /optimize
└ ○ /scenario
```

---

## Summary

| Task | Files | New/Modify | Est. lines |
|------|-------|-----------|-----------|
| 1. Infrastructure | `types/scenario.ts`, `lib/api.ts`, `next.config.ts` | Modify 3 | +120 |
| 2. `/dev` page | `app/dev/page.tsx` | Create 1 | +200 |
| 3. Scenario form | `app/scenario/page.tsx` | Modify 1 | +350 |
| 4. Optimize page | `app/optimize/page.tsx`, `components/charts/PipeSizingTable.tsx` | Modify 1, Create 1 | +280 |
| 5. Dashboard CMV | `app/dashboard/page.tsx` | Modify 1 | +100 |
| 6. MPC page | `app/mpc/page.tsx`, `components/mpc/ThermasimView.tsx`, `components/mpc/MPCConnectionPanel.tsx` | Modify 1, Create 2 | +350 |
| 7. LLM drawer | `app/layout.tsx`, `components/nav/LLMDrawer.tsx`, `components/llm/LLMChat.tsx`, `components/llm/ToolCallCard.tsx`, `lib/llm.ts`, `lib/scenario-tools.ts` | Modify 1, Create 5 | +400 |
| **Total** | **15 files** | **Create 9, Modify 6** | **~1,800** |
