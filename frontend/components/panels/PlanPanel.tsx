"use client";

import { useState } from "react";
import { useAppStore } from "@/store/useAppStore";
import { computePareto } from "@/store/asyncActions";
import { ParetoChart } from "@/components/charts/ParetoChart";
import { TechMixChart } from "@/components/charts/TechMixChart";

/**
 * Plan tab — the demo's 70% centerpiece (spec §9.4):
 * Pareto front + ε slider → selected point's tech-mix pie + metric cards.
 */
export function PlanPanel() {
  const scenarioId = useAppStore((s) => s.scenarioId);
  const paretoPoints = useAppStore((s) => s.paretoPoints);
  const selectedIdx = useAppStore((s) => s.selectedParetoIdx);
  const selectPareto = useAppStore((s) => s.selectParetoPoint);
  const paretoRunning = useAppStore((s) => s.paretoRunning);

  const [nPoints, setNPoints] = useState(7);
  const [epsilon, setEpsilon] = useState(0.5);

  const n = paretoPoints.length;
  const idx = n > 0 ? Math.min(Math.round(epsilon * (n - 1)), n - 1) : 0;
  const point = paretoPoints[idx];
  const totalEm = point?.emissionTco2 ?? 0;

  const handleEpsilon = (v: number) => {
    setEpsilon(v);
    const next = n > 0 ? Math.min(Math.round(v * (n - 1)), n - 1) : 0;
    selectPareto(next);
  };

  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
        <div className="mb-2 flex items-center justify-between">
          <h3 className="text-sm font-medium">Pareto 前沿</h3>
          <div className="flex items-center gap-1">
            <select
              value={nPoints}
              onChange={(e) => setNPoints(Number(e.target.value))}
              disabled={paretoRunning}
              className="rounded border border-border bg-surface-2 px-1.5 py-0.5 text-[10px]"
            >
              <option value={7}>7 点</option>
              <option value={11}>11 点</option>
              <option value={15}>15 点</option>
            </select>
            <button
              onClick={() => scenarioId && void computePareto(scenarioId, nPoints)}
              disabled={paretoRunning || !scenarioId}
              className="rounded bg-accent-2/20 px-2 py-0.5 text-[10px] text-accent-2 disabled:opacity-40"
            >
              {paretoRunning ? "计算中…" : "计算"}
            </button>
          </div>
        </div>

        {paretoPoints.length === 0 ? (
          <p className="py-6 text-center text-xs text-muted">
            {paretoRunning
              ? `Pareto 计算中（约 ${nPoints + 2} 次 LP 求解，请稍候）…`
              : "尚未计算 — 点击「计算」生成前沿"}
          </p>
        ) : (
          <>
            <ParetoChart
              points={paretoPoints}
              selectedIdx={idx}
              onSelect={selectPareto}
            />

            {/* ε slider — the interactive tradeoff control */}
            <div className="mt-3">
              <label className="flex items-center justify-between text-[10px] text-muted">
                <span>ε 排放约束 ← 滑向低碳</span>
                <span>方案 {idx + 1}/{n}</span>
              </label>
              <input
                type="range"
                min={0}
                max={1}
                step={0.01}
                value={epsilon}
                onChange={(e) => handleEpsilon(Number(e.target.value))}
                className="w-full accent-emerald-500"
              />
            </div>

            {point && (
              <>
                <div className="mt-3 grid grid-cols-3 gap-2 text-xs">
                  <div className="rounded bg-surface-2/60 p-2">
                    <div className="text-[10px] text-muted">年化成本</div>
                    <div className="font-semibold tabular-nums">
                      {(point.costCny / 1e8).toFixed(0)} 亿元
                    </div>
                  </div>
                  <div className="rounded bg-surface-2/60 p-2">
                    <div className="text-[10px] text-muted">碳排放</div>
                    <div className="font-semibold tabular-nums">
                      {(point.emissionTco2 / 1e4).toFixed(1)} 万 t
                      {totalEm > 0 && (
                        <span className="text-[10px] text-muted">
                          {" "}
                          （
                          {((point.emissionTco2 / totalEm) * 100).toFixed(0)}
                          % 基线）
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="rounded bg-surface-2/60 p-2">
                    <div className="text-[10px] text-muted">可再生占比</div>
                    <div className="font-semibold tabular-nums">
                      {(point.renewableShare * 100).toFixed(0)}%
                    </div>
                  </div>
                </div>

                <h4 className="mt-3 mb-1 text-[10px] font-medium text-muted">
                  技术组合（方案 {idx + 1}）
                </h4>
                <TechMixChart capacities={point.capacities} />
              </>
            )}
          </>
        )}
      </div>
    </div>
  );
}
