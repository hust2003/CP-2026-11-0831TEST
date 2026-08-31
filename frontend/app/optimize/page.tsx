"use client";

import { useState } from "react";
import type { OptimizeResult } from "@/types/scenario";
import { runOptimize } from "@/lib/api";
import { useAppStore } from "@/store/useAppStore";
import { NetworkEditor } from "@/components/network/NetworkEditor";
import { CapacityChart } from "@/components/charts/CapacityChart";
import { DispatchChart } from "@/components/charts/DispatchChart";
import { CostChart } from "@/components/charts/CostChart";
import { SankeyChart } from "@/components/charts/SankeyChart";
import { PipeSizingTable } from "@/components/charts/PipeSizingTable";
import { FinancialMetricsPanel } from "@/components/panels/FinancialMetricsPanel";
import { PageContent } from "@/components/PageContent";

type PageState =
  | { phase: "idle" }
  | { phase: "running"; scenarioId: string }
  | { phase: "result"; result: OptimizeResult }
  | { phase: "error"; message: string };

export default function OptimizePage() {
  const [state, setState] = useState<PageState>({ phase: "idle" });
  const [withPareto, setWithPareto] = useState(false);
  // 全局场景选择（TopBar 下拉）
  const scenarioId = useAppStore((s) => s.scenarioId);

  const handleRun = async () => {
    if (!scenarioId) return;
    setState({ phase: "running", scenarioId });
    try {
      const result = await runOptimize(scenarioId, withPareto);
      setState({ phase: "result", result });
    } catch (e) {
      setState({ phase: "error", message: e instanceof Error ? e.message : "优化失败" });
    }
  };

  return (
    <div className="flex flex-1 flex-col">
      <PageContent title="优化计算">
      {/* Control panel */}
      {state.phase !== "result" && (
        <div className="mb-4 rounded-lg border border-border bg-surface p-4">
          <p className="mb-3 text-sm text-muted">
            {scenarioId ? `当前场景：${scenarioId}` : "请先在顶部栏选择场景"}
          </p>
          <label htmlFor="optimize-pareto-checkbox" className="mb-4 flex items-center gap-2">
            <input id="optimize-pareto-checkbox" type="checkbox" checked={withPareto} onChange={(e) => setWithPareto(e.target.checked)} className="accent-amber-500" />
            <span className="text-sm text-muted">计算 Pareto 前沿 (点数: 10)</span>
          </label>
          <button
            onClick={handleRun}
            disabled={!scenarioId || state.phase === "running"}
            className="mt-4 rounded-md bg-accent px-6 py-2 text-sm text-on-accent hover:opacity-90 disabled:opacity-50 transition-opacity"
          >
            {state.phase === "running" ? "求解中..." : "开始优化"}
          </button>
        </div>
      )}

      {/* Running */}
      {state.phase === "running" && (
        <div className="rounded-lg border border-accent bg-accent-soft/20 p-4 text-accent mb-6">
          正在求解场景 &quot;{state.scenarioId}&quot;...
          <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-surface-2">
            <div className="h-full animate-pulse rounded-full bg-accent" style={{ width: "60%" }} />
          </div>
        </div>
      )}

      {/* Result */}
      {state.phase === "result" && (() => {
        const { result } = state;
        const sourceIds = Object.keys(result.capacities);
        const firstSource = sourceIds[0];
        const zoneIds = firstSource ? Object.keys(result.capacities[firstSource] ?? {}) : [];

        const pipeRows = sourceIds.flatMap((src) =>
          zoneIds.map((zone) => ({
            fromZone: src,
            toZone: zone,
            diameterMm: 400,
            designFlowMw: result.capacities[src]?.[zone] ?? 0,
            utilizationPct: Math.min(100, ((result.capacities[src]?.[zone] ?? 0) / 100) * 100),
            annualCostCny: (result.capacities[src]?.[zone] ?? 0) * 1000 * 1.2,
          }))
        ).filter((r) => r.designFlowMw > 0);

        return (
          <div className="space-y-4">
            {/* KPI bar — 交错入场 */}
            <div className="grid grid-cols-5 gap-3 stagger-children">
              {[
                ["状态", result.status === "optimal" ? "最优解" : result.status, result.status === "optimal" ? "text-accent-2" : "text-accent"],
                ["目标函数", `${((result.objective ?? 0) / 1e4).toFixed(1)} 万元`, "text-foreground"],
                ["LCOH", result.lcohCnyPerMwh != null ? `${result.lcohCnyPerMwh.toFixed(0)} CNY/MWh` : "—", "text-foreground"],
                ["总排放", result.totalEmissionTco2 != null ? `${(result.totalEmissionTco2 / 1e4).toFixed(1)} 万 tCO₂` : "—", "text-foreground"],
                ["可再生", result.renewableShare != null ? `${(result.renewableShare * 100).toFixed(1)}%` : "—", "text-accent-2"],
              ].map(([label, value, cls]) => (
                <div key={label} className="rounded-lg border border-border bg-surface p-3 text-center card" style={{ boxShadow: "var(--shadow-sm)" }}>
                  <div className="text-xs text-muted">{label}</div>
                  <div className={`mt-1 text-lg stat-value ${cls}`}>{value}</div>
                </div>
              ))}
            </div>

            {/* Financial metrics (S10 T3) */}
            <section className="rounded-lg border border-border bg-surface p-4">
              <h3 className="mb-3 text-sm font-semibold text-muted">财务指标</h3>
              <FinancialMetricsPanel
                financials={result.financials}
                capexCny={result.capexCny}
                opexAnnualCny={result.opexAnnualCny}
                scenarioId={scenarioId ?? undefined}
              />
              <p className="mt-3 text-[11px] text-muted">
                外推假设：30 年重复 + 残值 0 + 场景折现率（spec v2 P2）。改造场景（如西安）
                建议点"深度分析"以增量口径（vs do-nothing 基线）评估投资回报。
              </p>
            </section>

            {/* Topology overview */}
            <section className="rounded-lg border border-border bg-surface p-4">
              <h3 className="mb-3 text-sm font-semibold text-muted">管网拓扑</h3>
              <NetworkEditor
                zones={zoneIds.map((id) => ({ id, name: id }))}
                pipes={[]}
                onPipesChange={() => {}}
              />
            </section>

            {/* Pipe sizing table */}
            <section className="rounded-lg border border-border bg-surface p-4">
              <h3 className="mb-3 text-sm font-semibold text-muted">管径选型</h3>
              <PipeSizingTable rows={pipeRows} />
            </section>

            {/* Chart grid — 交错入场 */}
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 stagger-children">
              <section className="rounded-lg border border-border bg-surface p-4">
                <h3 className="mb-3 text-sm font-semibold text-muted">装机容量</h3>
                <CapacityChart capacities={result.capacities} zoneIds={zoneIds} sourceIds={sourceIds} />
              </section>
              <section className="rounded-lg border border-border bg-surface p-4">
                <h3 className="mb-3 text-sm font-semibold text-muted">调度概览</h3>
                <DispatchChart
                  dispatch={result.dispatch}
                  zoneIds={zoneIds}
                  sourceIds={sourceIds}
                  timestepLabels={Array.from(
                    { length: Math.min(24, result.dispatch[sourceIds[0] ?? ""]?.[zoneIds[0] ?? ""]?.length ?? 24) },
                    (_, i) => `${i}:00`
                  )}
                />
              </section>
              <section className="rounded-lg border border-border bg-surface p-4">
                <h3 className="mb-3 text-sm font-semibold text-muted">能流 Sankey</h3>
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
                <section className="rounded-lg border border-border bg-surface p-4">
                  <h3 className="mb-3 text-sm font-semibold text-muted">成本分解</h3>
                  <CostChart costBreakdown={result.costBreakdown} />
                </section>
              )}
            </div>

            <div className="text-right">
              <a href="/dashboard" className="text-sm text-accent hover:underline">
                查看完整仪表盘 →
              </a>
            </div>
          </div>
        );
      })()}

      {/* Error */}
      {state.phase === "error" && (
        <div className="error-box">{state.message}</div>
      )}
      </PageContent>
    </div>
  );
}
