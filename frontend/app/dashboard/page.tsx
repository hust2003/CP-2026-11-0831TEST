"use client";

import React, { useState, useEffect } from "react";
import type { OptimizeResult, ParetoPoint, ScenarioMeta } from "@/types/scenario";
import { runOptimize, runPareto, listScenarios } from "@/lib/api";
import { CapacityChart } from "@/components/charts/CapacityChart";
import { CostChart } from "@/components/charts/CostChart";
import { DispatchChart } from "@/components/charts/DispatchChart";
import { StorageChart } from "@/components/charts/StorageChart";
import { EmissionChart } from "@/components/charts/EmissionChart";
import { ParetoChart } from "@/components/charts/ParetoChart";
import { SankeyChart } from "@/components/charts/SankeyChart";
import { LoadDurationChart } from "@/components/charts/LoadDurationChart";
import { HeatmapChart } from "@/components/charts/HeatmapChart";

// ── Types ──

type PageState =
  | { phase: "idle" }
  | { phase: "loading" }
  | { phase: "result"; result: OptimizeResult }
  | { phase: "error"; message: string };

interface ParetoResult {
  scenarioId: string;
  points: ParetoPoint[];
  nFiltered: number;
}

// ── Skeleton loading placeholder ──

function ChartSkeleton({ height = "h-48" }: { height?: string }) {
  return (
    <div className={`rounded-lg border border-border bg-surface/60 p-4 ${height}`}>
      <div className="mb-3 h-4 w-24 animate-pulse rounded bg-surface-2" />
      <div className="h-full animate-pulse rounded bg-surface-2/50" />
    </div>
  );
}

// ── Error boundary (class-based) ──

class ErrorBoundary extends React.Component<
  { children: React.ReactNode; onError: () => void },
  { hasError: boolean }
> {
  constructor(props: { children: React.ReactNode; onError: () => void }) {
    super(props);
    this.state = { hasError: false };
  }
  static getDerivedStateFromError() {
    return { hasError: true };
  }
  componentDidCatch() {
    this.props.onError();
  }
  render() {
    if (this.state.hasError) return null;
    return this.props.children;
  }
}

// ── Chart card wrapper with error boundary ──

function ChartCard({
  title,
  className,
  children,
}: {
  title: string;
  className?: string;
  children: React.ReactNode;
}) {
  const [hasError, setHasError] = useState(false);
  if (hasError) {
    return (
      <section
        className={`rounded-lg border border-red-800 bg-red-950/20 p-4 ${className ?? ""}`}
      >
        <h3 className="mb-2 text-sm font-semibold text-muted">{title}</h3>
        <p className="text-xs text-red-400">图表渲染失败</p>
        <button
          onClick={() => setHasError(false)}
          className="mt-1 text-xs text-accent hover:underline"
        >
          重试
        </button>
      </section>
    );
  }
  return (
    <ErrorBoundary onError={() => setHasError(true)}>
      <section
        className={`rounded-lg border border-border bg-surface/60 p-4 ${className ?? ""}`}
      >
        <h3 className="mb-3 text-sm font-semibold text-muted">{title}</h3>
        {children}
      </section>
    </ErrorBoundary>
  );
}

// ── Helpers ──

function makeTimestepLabels(length: number): string[] {
  return Array.from({ length }, (_, i) => `${i}:00`);
}

// ── Page ──

export default function DashboardPage() {
  const [state, setState] = useState<PageState>({ phase: "idle" });
  const [selectedId, setSelectedId] = useState("");
  const [scenarios, setScenarios] = useState<ScenarioMeta[]>([]);
  const [paretoData, setParetoData] = useState<ParetoResult | null>(null);
  const [selectedParetoIndex, setSelectedParetoIndex] = useState(0);

  // 加载场景列表（下拉数据源）
  useEffect(() => {
    listScenarios()
      .then(setScenarios)
      .catch(() => setScenarios([]));
  }, []);

  const handleRun = async () => {
    if (!selectedId) return;
    setState({ phase: "loading" });
    setParetoData(null);
    setSelectedParetoIndex(0);
    try {
      const result = await runOptimize(selectedId);
      setState({ phase: "result", result });
      // Load Pareto data after optimize succeeds; failure is non-blocking
      try {
        const pd = await runPareto(selectedId);
        setParetoData({
          scenarioId: pd.scenarioId,
          points: pd.points,
          nFiltered: pd.nFiltered,
        });
      } catch {
        // Pareto data is optional — result dashboard already visible
      }
    } catch (e) {
      setState({
        phase: "error",
        message: e instanceof Error ? e.message : "加载失败",
      });
    }
  };

  // ── Idle ──
  if (state.phase === "idle") {
    return (
      <div>
        <h2 className="mb-6 text-lg font-semibold text-foreground">结果仪表盘</h2>
        <div className="rounded-lg border border-border bg-surface/60 p-6">
          <p className="mb-4 text-sm text-muted">
            选择一个已优化场景查看结果。
          </p>
          <div className="flex gap-3">
            <select
              value={selectedId}
              onChange={(e) => setSelectedId(e.target.value)}
              className="flex-1 rounded-md border border-border-strong bg-background p-2 text-foreground focus:border-accent focus:outline-none"
            >
              <option value="">-- 选择场景 --</option>
              {scenarios.map((s) => (
                <option key={s.id} value={s.id}>{s.name} ({s.id})</option>
              ))}
            </select>
            <button
              onClick={handleRun}
              disabled={!selectedId}
              className="rounded-md bg-accent px-6 py-2 text-sm text-on-accent hover:bg-accent disabled:opacity-50 transition-colors"
            >
              加载
            </button>
          </div>
        </div>
      </div>
    );
  }

  // ── Loading ──
  if (state.phase === "loading") {
    return (
      <div>
        <h2 className="mb-6 text-lg font-semibold text-foreground">结果仪表盘</h2>
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <ChartSkeleton />
          <ChartSkeleton />
          <ChartSkeleton />
          <ChartSkeleton />
        </div>
      </div>
    );
  }

  // ── Error ──
  if (state.phase === "error") {
    return (
      <div className="error-box">
        <p>{state.message}</p>
        <button
          onClick={() => setState({ phase: "idle" })}
          className="mt-2 text-sm text-accent hover:underline"
        >
          返回重试
        </button>
      </div>
    );
  }

  // ── Result ──
  const { result } = state;

  // Derive data from selectedParetoIndex: 0 = base result, 1..n = ParetoPoint
  const isParetoPoint =
    selectedParetoIndex > 0 &&
    paretoData &&
    selectedParetoIndex <= paretoData.points.length;
  const activeParetoPoint = isParetoPoint
    ? paretoData!.points[selectedParetoIndex - 1]
    : null;

  const activeCapacities = activeParetoPoint?.capacities ?? result.capacities;
  const sourceIds = Object.keys(activeCapacities);
  // Prefer explicit zone list from backend; fall back to capacity keys.
  const zoneIds =
    result.zoneIds.length > 0
      ? result.zoneIds
      : (() => {
          const firstSource = sourceIds[0];
          return firstSource
            ? Object.keys(activeCapacities[firstSource] ?? {})
            : [];
        })();
  const totalParetoPoints = paretoData?.points.length ?? 0;

  const dispatchTimesteps = (() => {
    const firstSrc = sourceIds[0];
    const firstZone = zoneIds[0];
    if (!firstSrc || !firstZone) return 24;
    return result.dispatch[firstSrc]?.[firstZone]?.length ?? 24;
  })();

  const storageTimesteps = (() => {
    const storageIdsList = Object.keys(result.storageSoc);
    const firstStorage = storageIdsList[0];
    const firstZone = firstStorage
      ? Object.keys(result.storageSoc[firstStorage]!)[0]
      : undefined;
    return firstStorage && firstZone
      ? result.storageSoc[firstStorage]![firstZone]!.length
      : 24;
  })();

  return (
    <div className="animate-fade-in-up">
      <h2 className="mb-6 text-lg font-semibold text-foreground">结果仪表盘</h2>

      {/* Pareto selector bar */}
      {paretoData && paretoData.points.length > 0 && (
        <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-accent/50 bg-surface/60 p-3 animate-fade-in-up">
          <button
            onClick={() =>
              setSelectedParetoIndex(Math.max(0, selectedParetoIndex - 1))
            }
            disabled={selectedParetoIndex === 0}
            className="rounded p-1 text-accent hover:bg-surface-2 disabled:opacity-30"
            aria-label="上一个方案"
          >
            ◄
          </button>
          <span className="text-sm font-medium text-accent">
            {selectedParetoIndex === 0
              ? "基准方案"
              : `方案 ${selectedParetoIndex}/${totalParetoPoints}`}
          </span>
          <button
            onClick={() =>
              setSelectedParetoIndex(
                Math.min(totalParetoPoints, selectedParetoIndex + 1),
              )
            }
            disabled={selectedParetoIndex >= totalParetoPoints}
            className="rounded p-1 text-accent hover:bg-surface-2 disabled:opacity-30"
            aria-label="下一个方案"
          >
            ►
          </button>
          <span className="text-xs text-muted">|</span>
          {activeParetoPoint ? (
            <>
              <span className="text-xs text-muted">
                成本:{" "}
                <span className="text-accent">
                  {(activeParetoPoint.costCny / 1e4).toFixed(0)} 万元
                </span>
              </span>
              <span className="text-xs text-muted">
                排放:{" "}
                <span className="text-accent">
                  {(activeParetoPoint.emissionTco2 / 1e4).toFixed(1)} 万 tCO₂
                </span>
              </span>
              <span className="text-xs text-muted">
                可再生:{" "}
                <span className="text-accent">
                  {(activeParetoPoint.renewableShare * 100).toFixed(0)}%
                </span>
              </span>
              <span className="text-xs text-muted">
                LCOH:{" "}
                <span className="text-accent">
                  {activeParetoPoint.lcohCnyPerMwh.toFixed(3)} CNY/kWh
                </span>
              </span>
            </>
          ) : (
            <>
              <span className="text-xs text-muted">
                成本:{" "}
                <span className="text-accent">
                  {result.costBreakdown
                    ? (result.costBreakdown.total / 1e4).toFixed(0)
                    : "—"}{" "}
                  万元
                </span>
              </span>
              <span className="text-xs text-muted">
                排放:{" "}
                <span className="text-accent">
                  {result.totalEmissionTco2 != null
                    ? (result.totalEmissionTco2 / 1e4).toFixed(1)
                    : "—"}{" "}
                  万 tCO₂
                </span>
              </span>
              <span className="text-xs text-muted">
                可再生:{" "}
                <span className="text-accent">
                  {result.renewableShare != null
                    ? (result.renewableShare * 100).toFixed(0)
                    : "—"}
                  %
                </span>
              </span>
              {result.lcohCnyPerMwh != null && (
                <span className="text-xs text-muted">
                  LCOH:{" "}
                  <span className="text-accent">
                    {result.lcohCnyPerMwh.toFixed(3)} CNY/kWh
                  </span>
                </span>
              )}
            </>
          )}
          {selectedParetoIndex > 0 && (
            <button
              onClick={() => setSelectedParetoIndex(0)}
              className="text-xs text-muted hover:text-accent"
            >
              返回基准
            </button>
          )}
        </div>
      )}

      {/* Chart grid — 交错入场 */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 stagger-children">
        <ChartCard title="装机容量">
          <CapacityChart
            capacities={activeCapacities}
            zoneIds={zoneIds}
            sourceIds={sourceIds}
          />
        </ChartCard>

        {result.costBreakdown && (
          <ChartCard title="成本构成">
            <CostChart costBreakdown={result.costBreakdown} />
          </ChartCard>
        )}

        <ChartCard title="调度出力">
          <DispatchChart
            dispatch={result.dispatch}
            zoneIds={zoneIds}
            sourceIds={sourceIds}
            timestepLabels={makeTimestepLabels(dispatchTimesteps)}
          />
        </ChartCard>

        <ChartCard title="储热状态">
          <StorageChart
            storageSoc={result.storageSoc}
            storageIds={Object.keys(result.storageSoc)}
            zoneIds={zoneIds}
            timestepLabels={makeTimestepLabels(storageTimesteps)}
          />
        </ChartCard>

        <ChartCard title="排放对比">
          <EmissionChart
            scenarios={[
              {
                name: activeParetoPoint
                  ? `Pareto 方案 ${selectedParetoIndex}`
                  : "当前场景",
                totalEmissionTco2: activeParetoPoint
                  ? activeParetoPoint.emissionTco2
                  : (result.totalEmissionTco2 ?? 0),
                emissionIntensity: 0,
              },
            ]}
          />
        </ChartCard>

        <ChartCard title="Pareto 前沿">
          {paretoData && paretoData.points.length > 0 ? (
            <ParetoChart
              points={paretoData.points}
              selectedIdx={
                selectedParetoIndex > 0 ? selectedParetoIndex - 1 : undefined
              }
              onSelect={(i: number) => setSelectedParetoIndex(i + 1)}
            />
          ) : (
            <p className="text-sm text-muted">
              Pareto 数据需通过 /pareto 端点获取
            </p>
          )}
        </ChartCard>

        <ChartCard title="能流 Sankey">
          <SankeyChart
            flows={
              result.flows.length > 0
                ? result.flows
                : sourceIds.flatMap((src) =>
                    zoneIds.map((zone) => ({
                      source: src,
                      target: zone,
                      value: (activeCapacities[src]?.[zone] ?? 0) * 1000,
                    })),
                  )
            }
          />
        </ChartCard>

        <ChartCard title="负荷持续曲线">
          <LoadDurationChart
            demand={result.demand}
            zoneIds={result.zoneIds}
          />
        </ChartCard>

        <ChartCard
          title="源荷匹配热力图"
          className="lg:col-span-2"
        >
          <HeatmapChart
            demand={result.demand}
            zoneIds={result.zoneIds}
            timestepLabels={
              result.timestepLabels.length > 0
                ? result.timestepLabels
                : makeTimestepLabels(
                    result.demand[0]?.length ?? dispatchTimesteps,
                  )
            }
          />
        </ChartCard>
      </div>
    </div>
  );
}
