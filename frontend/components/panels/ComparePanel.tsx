"use client";

import { useState } from "react";
import { runCompare } from "@/lib/api";
import { ParetoChart } from "@/components/charts/ParetoChart";
import { SankeyChart } from "@/components/charts/SankeyChart";
import { CarbonReductionChart, type CarbonReductionDataItem } from "@/components/charts/CarbonReductionChart";
import type {
  CompareResponse,
  ParetoPoint,
  RouteResult,
} from "@/types/scenario";
import { useAppStore } from "@/store/useAppStore";

export function ComparePanel() {
  const [result, setResult] = useState<CompareResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // 全局场景选择（TopBar 下拉）
  const scenarioId = useAppStore((s) => s.scenarioId);

  const handleRun = async () => {
    if (!scenarioId || loading) return;
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const res = await runCompare(scenarioId);
      setResult(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : "多路线对比失败");
    } finally {
      setLoading(false);
    }
  };

  // ParetoChart 轴量纲：成本 [亿元]、排放 [MtCO₂]
  const paretoPoints: ParetoPoint[] =
    result?.paretoFront.map((r) => ({
      costCny: r.totalCostCNY / 1e8,
      emissionTco2: r.totalEmissionTCO2 / 1e6,
      capacities: {},
      renewableShare: r.reuseScore,
      lcohCnyPerMwh: 0,
    })) ?? [];

  // compare 响应暂无能流字段 — 由路线 KPI 派生 Sankey（路线 → 成本/排放）。
  const flows =
    result?.routes.flatMap((r) => [
      { source: r.routeType, target: "成本 (亿元)", value: r.totalCostCNY / 1e8 },
      { source: r.routeType, target: "排放 (MtCO₂)", value: r.totalEmissionTCO2 / 1e6 },
    ]) ?? [];

  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">多路线方案对比</h3>
        <p className="text-xs text-muted">
          {scenarioId ? `当前场景：${scenarioId}` : "请先选择场景"}
        </p>
        <button
          onClick={handleRun}
          disabled={loading || !scenarioId}
          className="mt-2 w-full rounded bg-accent-2/20 px-3 py-1.5 text-xs text-accent-2 disabled:opacity-40"
        >
          {loading ? "对比中…（3 路线 LP 求解）" : "▶ 运行多路线对比"}
        </button>
        <p className="mt-1 text-[10px] text-muted">
          对比大网 / 分区 / 分布式三条改造路线的成本、排放与利旧分。
        </p>
      </div>

      {error && (
        <div className="rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-xs text-red-200">
          {error}
        </div>
      )}

      {result && (
        <>
          <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
            <h4 className="mb-2 text-sm font-medium">路线对比表</h4>
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-muted">
                  <th className="py-1 pr-2">路线</th>
                  <th className="py-1 pr-2">状态</th>
                  <th className="py-1 pr-2">总成本 (亿元)</th>
                  <th className="py-1 pr-2">总排放 (MtCO₂)</th>
                  <th className="py-1 pr-2">求解时间 (s)</th>
                  <th className="py-1 pr-2">利旧分</th>
                  <th className="py-1">利旧分项</th>
                </tr>
              </thead>
              <tbody>
                {result.routes.map((r: RouteResult) => (
                  <tr key={r.routeType} className="border-t border-border/40">
                    <td className="py-1 pr-2 font-medium">{r.routeType}</td>
                    <td className="py-1 pr-2">{r.status}</td>
                    <td className="py-1 pr-2 font-mono">
                      {(r.totalCostCNY / 1e8).toFixed(2)}
                    </td>
                    <td className="py-1 pr-2 font-mono">
                      {(r.totalEmissionTCO2 / 1e6).toFixed(2)}
                    </td>
                    <td className="py-1 pr-2 font-mono">{r.solveTimeS.toFixed(1)}</td>
                    <td className="py-1 pr-2 font-mono">{r.reuseScore.toFixed(2)}</td>
                    <td className="py-1 text-[10px] text-muted">
                      {r.reuseBreakdown
                        ? Object.entries(r.reuseBreakdown)
                            .map(([k, v]) => `${k}: ${v.toFixed(2)}`)
                            .join(" · ")
                        : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
            <h4 className="mb-2 text-sm font-medium">成本-排放 Pareto</h4>
            <ParetoChart points={paretoPoints} height={260} />
          </div>

          <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
            <h4 className="mb-2 text-sm font-medium">路线 → 成本/排放 能流</h4>
            <SankeyChart flows={flows} />
          </div>

          <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
            <h4 className="mb-2 text-sm font-medium">碳减排对比</h4>
            <CarbonReductionChart
              data={
                result?.routes.map((r) => ({
                  scenario: r.routeType,
                  baseline: r.totalEmissionTCO2 / 1e4,
                  optimized: r.totalEmissionTCO2 / 1e4 * (1 - r.reuseScore),
                  reduction: r.reuseScore,
                })) ?? []
              }
              height={240}
            />
          </div>
        </>
      )}
    </div>
  );
}
