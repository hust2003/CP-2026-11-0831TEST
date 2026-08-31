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
  { method: "GET", path: "/api/health", hasBody: false },
  { method: "POST", path: "/api/scenario/generate", hasBody: true },
  { method: "POST", path: "/api/simulate/init", hasBody: true },
  { method: "POST", path: "/api/simulate/step", hasBody: true },
];

function statusColor(code: number): string {
  if (code < 300) return "text-accent-2";
  if (code < 500) return "text-accent";
  return "text-accent";
}

export default function DevPage() {
  const [endpointIdx, setEndpointIdx] = useState(0);
  const [probeBody, setProbeBody] = useState("{}");
  const [probeState, setProbeState] = useState<ProbeState>({ phase: "idle" });

  const [validatorInput, setValidatorInput] = useState("");
  const [validatorResult, setValidatorResult] = useState<{
    valid: boolean;
    errors: string[];
  } | null>(null);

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
      const res = await fetch(ep.path.replace("{id}", "xian-001"), init);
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
      <h2 className="text-lg font-semibold text-foreground">Dev 调试</h2>

      <div className="flex flex-wrap gap-3">
        <button
          onClick={fetchStatus}
          className="rounded-md bg-surface-hover px-4 py-2 text-sm text-foreground hover:bg-surface-hover transition-colors"
        >
          列出所有场景
        </button>
        <button
          onClick={async () => {
            try {
              const res = await fetch("/api/health");
              const body = await res.json();
              alert(`orchestration: ${res.status} ${JSON.stringify(body)}`);
            } catch (e) {
              alert(`orchestration: DOWN (${e instanceof Error ? e.message : "fetch failed"})`);
            }
          }}
          className="rounded-md bg-surface-hover px-4 py-2 text-sm text-foreground hover:bg-surface-hover transition-colors"
        >
          后端健康检查
        </button>
        <button
          onClick={async () => {
            try {
              const res = await fetch("/api/health");
              const body = await res.json();
              alert(`orchestration: ${res.status} ${JSON.stringify(body)}`);
            } catch (e) {
              alert(`orchestration: DOWN (${e instanceof Error ? e.message : "fetch failed"})`);
            }
          }}
          className="rounded-md bg-surface-hover px-4 py-2 text-sm text-foreground hover:bg-surface-hover transition-colors"
        >
          检查 orchestration
        </button>
      </div>

      <div className="rounded-lg border border-border bg-surface/60 p-4">
        <h3 className="mb-3 text-sm font-semibold text-muted">当前状态速览</h3>
        {statusError ? (
          <p className="text-red-400 text-sm">{statusError}</p>
        ) : scenarios === null ? (
          <p className="text-muted text-sm">点击"列出所有场景"加载</p>
        ) : (
          <dl className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
            <div>
              <dt className="text-muted">场景数</dt>
              <dd className="font-semibold text-foreground">{scenarios.length}</dd>
            </div>
            <div>
              <dt className="text-muted">最近场景</dt>
              <dd className="font-mono text-muted text-xs">
                {scenarios[0]?.id ?? "—"}
              </dd>
            </div>
            <div>
              <dt className="text-muted">thermanexus</dt>
              <dd className="text-accent-2">● 已连接</dd>
            </div>
            <div>
              <dt className="text-muted">thermasim</dt>
              <dd className="text-muted">○ 未知</dd>
            </div>
          </dl>
        )}
      </div>

      <div className="rounded-lg border border-border bg-surface/60 p-4">
        <h3 className="mb-3 text-sm font-semibold text-muted">API 探针</h3>
        <div className="flex flex-wrap gap-3 mb-3">
          <select
            value={endpointIdx}
            onChange={(e) => setEndpointIdx(Number(e.target.value))}
            className="rounded-md border border-border-strong bg-background p-2 text-sm text-foreground focus:border-accent focus:outline-none"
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
              className="w-full rounded-md border border-border-strong bg-background p-2 font-mono text-xs text-foreground focus:border-accent focus:outline-none"
              placeholder="JSON request body"
            />
          )}
          <button
            onClick={sendProbe}
            disabled={probeState.phase === "loading"}
            className="rounded-md bg-accent px-4 py-2 text-sm text-on-accent hover:bg-accent disabled:opacity-50 transition-colors"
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
              <span className="text-muted">{probeState.result.timeMs}ms</span>
              {probeState.result.error && (
                <span className="text-red-400">{probeState.result.error}</span>
              )}
            </div>
            <pre className="max-h-80 overflow-auto rounded-md border border-border bg-background p-3 font-mono text-xs text-muted">
              {JSON.stringify(probeState.result.body, null, 2)}
            </pre>
          </div>
        )}
      </div>

      <div className="rounded-lg border border-border bg-surface/60 p-4">
        <h3 className="mb-3 text-sm font-semibold text-muted">场景 JSON 校验器</h3>
        <div className="grid gap-3 lg:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs text-muted">输入 JSON</label>
            <textarea
              value={validatorInput}
              onChange={(e) => setValidatorInput(e.target.value)}
              rows={12}
              className="w-full rounded-md border border-border-strong bg-background p-3 font-mono text-xs text-foreground focus:border-accent focus:outline-none"
              placeholder='{"meta": {"id": "...", ...}, ...}'
            />
            <button
              onClick={validateJSON}
              className="mt-2 rounded-md bg-surface-hover px-3 py-1 text-xs text-foreground hover:bg-surface-hover transition-colors"
            >
              校验
            </button>
          </div>
          <div>
            <label className="mb-1 block text-xs text-muted">结果</label>
            {validatorResult === null ? (
              <div className="rounded-md border border-border bg-background p-3 text-xs text-muted h-full">
                输入 JSON 并点击校验
              </div>
            ) : validatorResult.valid ? (
              <div className="rounded-md border border-accent-2/40 bg-accent-soft/30 p-3 text-sm text-accent-2">
                ✓ 校验通过
              </div>
            ) : (
              <div className="rounded-md border border-accent/40 bg-accent-soft/20 p-3">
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
