"use client";

import { useEffect, useMemo } from "react";
import { useAppStore } from "@/store/useAppStore";
import { loadNetwork, runHydraulicStream } from "@/store/asyncActions";
import { HydraulicConvergence } from "@/components/network/HydraulicConvergence";
import { PipeSizingTable, type PipeSizingRow } from "@/components/charts/PipeSizingTable";
import { NetworkEditor } from "@/components/network/NetworkEditor";
import type { PipeDef } from "@/types/scenario";

/**
 * Topology tab — real network from /network/{id}, hydraulic validation
 * (one-shot post-check, S1 T6) from /hydraulic/stream, per-pipe table
 * with click-to-inspect.
 */
export function TopologyPanel() {
  const scenarioId = useAppStore((s) => s.scenarioId);
  const network = useAppStore((s) => s.network);
  const hydraulicResult = useAppStore((s) => s.hydraulicResult);
  const hydraulicFrames = useAppStore((s) => s.hydraulicFrames);
  const streamRunning = useAppStore((s) => s.streamRunning);
  const selectedPipe = useAppStore((s) => s.selectedPipe);

  useEffect(() => {
    if (scenarioId) void loadNetwork(scenarioId);
  }, [scenarioId]);

  // NetworkResult → NetworkEditor props (zones + PipeDef pipes).
  const zones = useMemo(
    () =>
      (network?.zones ?? []).map((z) => ({
        id: z.id,
        name: z.id,
        lon: undefined,
        lat: undefined,
      })),
    [network],
  );
  const pipes: PipeDef[] = useMemo(
    () =>
      (network?.pipes ?? []).map((p) => ({
        fromZone: p.from,
        toZone: p.to,
        lengthM: p.lengthM,
        diameterMm: p.diameterMm,
        isExisting: false,
        level: p.level ?? ("primary" as const),
      })),
    [network],
  );
  const violationHighlight = useMemo(() => {
    const out: Record<string, boolean> = {};
    for (const p of hydraulicResult?.pipes ?? []) {
      out[`${p.from}→${p.to}`] = p.isViolating;
    }
    return out;
  }, [hydraulicResult]);

  const tableRows: PipeSizingRow[] = useMemo(
    () =>
      (hydraulicResult?.pipes ?? []).map((p) => {
        // utilization vs the velocity-based flow cap at the default limit.
        const cap = 980 * Math.PI * (p.diameterMm / 1000) ** 2 * 3.0 * 4184 * 40 / 4 / 1e6;
        return {
          fromZone: p.from,
          toZone: p.to,
          diameterMm: p.diameterMm,
          designFlowMw: p.flowMw,
          utilizationPct: cap > 0 ? (p.flowMw / cap) * 100 : 0,
        };
      }),
    [hydraulicResult],
  );

  const handleRunHydraulic = () => {
    if (!scenarioId) return;
    void runHydraulicStream(scenarioId, {
      // 与后端默认值一致 (thermanexus/api/schemas.py: velocity_limit_m_s=3.0)
      velocityLimitMS: 3.0,
      onFrame: () => {},
    });
  };

  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">管网拓扑</h3>
        {network ? (
          <div className="max-h-48 overflow-hidden rounded border border-border/50">
            <NetworkEditor
              zones={zones}
              pipes={pipes}
              onPipesChange={() => {}}
              violationHighlight={violationHighlight}
            />
          </div>
        ) : (
          <p className="text-xs text-muted">加载管网…（后端离线时使用演示数据）</p>
        )}
        <p className="mt-2 text-[10px] text-muted">
          {network?.pipes.length ?? 0} 管段 · {network?.zones.length ?? 0} 区 ·{" "}
          {network?.heatSources.length ?? 0} 热源
        </p>
      </div>

      <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-sm font-medium">水力校核（一次后验）</h3>
          <button
            onClick={handleRunHydraulic}
            disabled={streamRunning || !scenarioId}
            className="rounded bg-accent-2/20 px-3 py-1 text-xs text-accent-2 disabled:opacity-40"
          >
            {streamRunning ? "求解中…" : "运行校核"}
          </button>
        </div>
        <HydraulicConvergence
          frames={hydraulicFrames}
          running={streamRunning}
        />
        {hydraulicResult && !streamRunning && (
          <div className="mt-2 space-y-0.5 text-[10px] text-muted">
            <p>
              泵功率 {hydraulicResult.totalPumpPowerKw.toFixed(1)} kW · 最大流速{" "}
              {hydraulicResult.maxVelocityMS.toFixed(2)} m/s · 所需扬程{" "}
              {hydraulicResult.requiredPumpHeadBar.toFixed(1)} bar · 最小节点压力（观测）{" "}
              {hydraulicResult.minNodePressureObservedBar.toFixed(2)} bar · 热损{" "}
              {hydraulicResult.totalHeatLossKw.toFixed(1)} kW
            </p>
            <p className={hydraulicResult.isFeasible ? "text-accent-2" : "text-accent"}>
              {hydraulicResult.isFeasible ? "校验通过" : "存在违规管段（需管网改造）"}
            </p>
          </div>
        )}
      </div>

      {tableRows.length > 0 && (
        <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
          <h3 className="mb-2 text-sm font-medium">管段明细</h3>
          <div className="max-h-48 overflow-y-auto">
            <PipeSizingTable rows={tableRows} />
          </div>
          <p className="mt-2 text-[10px] text-muted">点击行可查看详情</p>
        </div>
      )}

      {selectedPipe && (
        <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
          <h3 className="mb-2 text-sm font-medium">管段详情</h3>
          <p className="text-xs text-muted">
            {selectedPipe.from} → {selectedPipe.to} · DN{selectedPipe.diameterMm} ·{" "}
            {selectedPipe.flowMw.toFixed(1)} MW · {selectedPipe.velocityMs.toFixed(2)} m/s
            {selectedPipe.isViolating && (
              <span className="ml-1 text-red-400">⚠ {selectedPipe.suggestion}</span>
            )}
          </p>
        </div>
      )}
    </div>
  );
}
