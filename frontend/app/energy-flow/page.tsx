"use client";

import { useState } from "react";
import type { OperationResult } from "@/types/scenario";
import { runOperation } from "@/lib/api";
import { useAppStore } from "@/store/useAppStore";
import { buildEnergyFlowFlows, energyFlowMetrics } from "@/lib/energy-flow";
import { SankeyChart } from "@/components/charts/SankeyChart";
import { PageContent } from "@/components/PageContent";

type RunState =
  | { phase: "idle" }
  | { phase: "loadingScenarios" }
  | { phase: "running"; scenarioId: string; label: string }
  | { phase: "error"; message: string };

interface ComparisonRow {
  label: string;
  values: Array<string | number>;
}

/** 每万千瓦时缩放展示（MWh → 万 MWh），保留 1 位小数。 */
function fmtMwh(mwh: number): string {
  return `${(mwh / 10000).toFixed(1)} 万MWh`;
}

function fmtPct(x: number): string {
  return `${(x * 100).toFixed(2)}%`;
}

function fmtCny(cny: number): string {
  return `${(cny / 10000).toFixed(0)} 万元`;
}

/** 单场景能流结果卡片（Sankey + 统计 + 管网成本 + 管段表）。 */
function EnergyFlowCard({
  label,
  result,
}: {
  label: string;
  result: OperationResult;
}) {
  const ef = result.energyFlow;
  if (!ef) {
    return (
      <p className="text-sm text-muted">
        {label}：无能流数据（status={result.status}）
      </p>
    );
  }
  const flows = buildEnergyFlowFlows(ef);
  const m = energyFlowMetrics(ef);
  const t = ef.totals;
  const pipes = Object.entries(ef.pipes);

  return (
    <div className="rounded-lg border border-border bg-surface p-4">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold text-foreground">{label}</h3>
        {ef.conservation.balanced ? (
          <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-xs text-emerald-600">
            守恒校验通过（残差 {t.residualMwh.toFixed(3)} MWh）
          </span>
        ) : (
          <span className="rounded-full bg-red-500/15 px-2 py-0.5 text-xs text-red-500">
            守恒偏差 {t.residualMwh.toFixed(1)} MWh
          </span>
        )}
        <span className="text-xs text-muted">
          求解 {result.solverTimeS.toFixed(0)}s · {result.seasonHours} h
        </span>
      </div>

      {/* 总量统计 */}
      <div className="mb-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat label="源出力" value={fmtMwh(t.sourceMwh)} />
        <Stat label="需求送达" value={fmtMwh(t.demandMwh)} />
        <Stat label="管损" value={fmtMwh(t.pipeLossMwh)} />
        <Stat
          label="换热站损"
          value={t.substationLossMwh > 0 ? fmtMwh(t.substationLossMwh) : "—"}
        />
        <Stat
          label="储净"
          value={`${t.storageNetMwh >= 0 ? "放" : "充"} ${fmtMwh(
            Math.abs(t.storageNetMwh),
          )}`}
        />
        <Stat label="泵耗电" value={fmtMwh(t.pumpElecMwh)} />
        <Stat label="输配效率" value={fmtPct(m.deliveryEfficiency)} />
        <Stat label="系统效率" value={fmtPct(m.systemEfficiency)} />
      </div>

      {/* 能流 Sankey（源→一级网→zone→需求/储 + 损失边） */}
      <div className="mb-3 rounded-lg border border-border/60 bg-background/40 p-2">
        <SankeyChart flows={flows} />
        <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
          <LegendDot color="#3b82f6" label="热源" />
          <LegendDot color="#10b981" label="分区节点" />
          <LegendDot color="#8b5cf6" label="储热" />
          <LegendDot color="#f59e0b" label="需求" />
          <LegendDot color="#06b6d4" label="一级网" />
          <LegendDot color="#ef4444" label="管损" />
          <LegendDot color="#f97316" label="换热站损" />
          <LegendDot color="#ec4899" label="泵耗（电）" />
        </div>
      </div>

      {/* 成本构成叠加（管径 CAPEX 可视化） */}
      {(result.pipeCapexCny !== null || result.pumpCostCny !== null) && (
        <div className="mb-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
          <Stat
            label="管网投资"
            value={result.pipeCapexCny !== null ? fmtCny(result.pipeCapexCny) : "—"}
          />
          <Stat
            label="泵耗年成本"
            value={result.pumpCostCny !== null ? fmtCny(result.pumpCostCny) : "—"}
          />
          <Stat
            label="储循环能量"
            value={fmtMwh(t.storageDischargeMwh)}
          />
          <Stat label="泵耗电热比" value={fmtPct(m.pumpEnergyRate)} />
        </div>
      )}

      {/* 管段能流明细 */}
      {pipes.length > 0 && (
        <table className="w-full text-xs">
          <thead>
            <tr className="text-muted">
              <th className="py-1 text-left font-medium">管段</th>
              <th className="py-1 text-left font-medium">方向</th>
              <th className="py-1 text-right font-medium">输送 [MWh]</th>
              <th className="py-1 text-right font-medium">管损 [MWh]</th>
              <th className="py-1 text-right font-medium">泵耗 [MWh]</th>
              <th className="py-1 text-right font-medium">管损率</th>
            </tr>
          </thead>
          <tbody>
            {pipes.map(([p, pipe]) => {
              const transport = pipe.plusMwh + pipe.minusMwh;
              const rate = transport > 0 ? pipe.lossMwh / transport : 0;
              return (
                <tr key={p} className="border-t border-border/40">
                  <td className="py-1">{p}</td>
                  <td className="py-1">
                    {pipe.from} → {pipe.to}
                  </td>
                  <td className="py-1 text-right">
                    {transport.toFixed(0)}
                  </td>
                  <td className="py-1 text-right">{pipe.lossMwh.toFixed(1)}</td>
                  <td className="py-1 text-right">
                    {pipe.pumpElecMwh.toFixed(1)}
                  </td>
                  <td className="py-1 text-right">{fmtPct(rate)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-border/60 bg-background/40 px-3 py-2">
      <div className="text-xs text-muted">{label}</div>
      <div className="text-sm font-semibold text-foreground">{value}</div>
    </div>
  );
}

function LegendDot({ color, label }: { color: string; label: string }) {
  return (
    <span className="flex items-center gap-1">
      <span
        className="inline-block h-2.5 w-2.5 rounded-sm"
        style={{ backgroundColor: color }}
      />
      {label}
    </span>
  );
}

export default function EnergyFlowPage() {
  const [runState, setRunState] = useState<RunState>({ phase: "idle" });
  const [main, setMain] = useState<OperationResult | null>(null);
  const [compare, setCompare] = useState<OperationResult | null>(null);
  // 对比模式：第二方案（本地选择，独立于全局主场景）
  const [compareId, setCompareId] = useState<string>("");
  // 全局场景选择（TopBar 下拉）
  const scenarioId = useAppStore((s) => s.scenarioId);

  const run = async (id: string | null, isCompare: boolean) => {
    if (!id) return;
    setRunState({ phase: "running", scenarioId: id, label: isCompare ? "对比" : "主" });
    try {
      const result = await runOperation(id);
      if (isCompare) {
        setCompare(result);
      } else {
        setMain(result);
      }
      setRunState({ phase: "idle" });
    } catch (e) {
      setRunState({
        phase: "error",
        message: e instanceof Error ? e.message : "全季能流分析失败",
      });
    }
  };

  const comparisonRows: ComparisonRow[] =
    main?.energyFlow && compare?.energyFlow
      ? [
          {
            label: "源出力 [万MWh]",
            values: [
              main.energyFlow.totals.sourceMwh / 10000,
              compare.energyFlow.totals.sourceMwh / 10000,
            ],
          },
          {
            label: "需求送达 [万MWh]",
            values: [
              main.energyFlow.totals.demandMwh / 10000,
              compare.energyFlow.totals.demandMwh / 10000,
            ],
          },
          {
            label: "管损率",
            values: [
              energyFlowMetrics(main.energyFlow).networkLossRate,
              energyFlowMetrics(compare.energyFlow).networkLossRate,
            ],
          },
          {
            label: "输配效率",
            values: [
              energyFlowMetrics(main.energyFlow).deliveryEfficiency,
              energyFlowMetrics(compare.energyFlow).deliveryEfficiency,
            ],
          },
          {
            label: "系统效率",
            values: [
              energyFlowMetrics(main.energyFlow).systemEfficiency,
              energyFlowMetrics(compare.energyFlow).systemEfficiency,
            ],
          },
          {
            label: "泵耗电 [MWh]",
            values: [
              main.energyFlow.totals.pumpElecMwh,
              compare.energyFlow.totals.pumpElecMwh,
            ],
          },
        ]
      : [];

  return (
    <div className="flex flex-1 flex-col">
      <PageContent title="系统能流图">
      <p className="mb-4 text-sm text-muted">
        供热季全时序运行 LP 解 → 源 → 一级网 → 分区 → 需求/储 的能流聚合
        （含管损 / 换热站损 / 泵耗三类损失，C2 守恒校验）
      </p>

      {/* 控制面板 */}
      <div className="mb-4 rounded-lg border border-border bg-surface p-4">
        {runState.phase === "loadingScenarios" ? (
          <p className="text-muted">加载场景列表...</p>
        ) : runState.phase === "error" ? (
          <p className="text-sm text-red-500">{runState.message}</p>
        ) : (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div>
              <label className="mb-2 block text-sm font-semibold text-muted">
                对比方案（可选——Pareto 端点 / 基线场景）
              </label>
              <CompareScenarioSelect
                value={compareId}
                onChange={setCompareId}
              />
            </div>
            <div className="flex items-end gap-2">
              <button
                onClick={() => run(scenarioId, false)}
                disabled={!scenarioId || runState.phase === "running"}
                className="rounded-md bg-accent px-4 py-2 text-sm font-semibold text-accent-foreground disabled:opacity-50"
              >
                {runState.phase === "running" &&
                runState.label === "主" ? (
                  <span className="inline-flex items-center gap-2">
                    <span className="inline-block h-3 w-3 animate-spin rounded-full border-2 border-current border-t-transparent" />
                    运行全季能流分析…
                  </span>
                ) : (
                  "运行全季能流分析"
                )}
              </button>
              {main && compareId && compareId !== scenarioId && (
                <button
                  onClick={() => run(compareId, true)}
                  disabled={runState.phase === "running"}
                  className="rounded-md border border-border px-4 py-2 text-sm font-semibold text-foreground disabled:opacity-50"
                >
                  {runState.phase === "running" &&
                  runState.label === "对比" ? (
                    "对比求解中…"
                  ) : (
                    "运行对比"
                  )}
                </button>
              )}
            </div>
          </div>
        )}
        <p className="mt-3 text-xs text-muted">
          提示：全季操作 LP 求解耗时约 1–2 分钟（virtual-small 实测 ~82s；
          xian 全季可达 20+ 分钟，建议演示用 virtual-small-001）
        </p>
      </div>

      {/* 结果 */}
      {main && (
        <div className="grid grid-cols-1 gap-4">
        <EnergyFlowCard label={`主方案：${main.scenarioId}`} result={main} />
          {compare && (
            <>
              <EnergyFlowCard
                label={`对比方案：${compare.scenarioId}`}
                result={compare}
              />
              {comparisonRows.length > 0 && (
                <div className="rounded-lg border border-border bg-surface p-4">
                  <h3 className="mb-2 text-sm font-semibold text-foreground">
                    多方案能流对比
                  </h3>
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="text-muted">
                        <th className="py-1 text-left font-medium">指标</th>
                        <th className="py-1 text-right font-medium">
                          {main.scenarioId}
                        </th>
                        <th className="py-1 text-right font-medium">
                          {compare.scenarioId}
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {comparisonRows.map((row) => (
                        <tr
                          key={row.label}
                          className="border-t border-border/40"
                        >
                          <td className="py-1">{row.label}</td>
                          {row.values.map((v, i) => (
                            <td
                              key={i}
                              className="py-1 text-right tabular-nums"
                            >
                              {typeof v === "number" && row.label.includes("率")
                                ? fmtPct(v)
                                : typeof v === "number"
                                  ? v.toFixed(1)
                                  : v}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <p className="mt-2 text-xs text-muted">
                    守恒校验（C2）：源出力 + 储净放 = 需求送达 + 管损 +
                    换热站损；泵耗电为电侧输入，不参与热守恒。
                  </p>
                </div>
              )}
            </>
          )}
        </div>
      )}
      </PageContent>
    </div>
  );
}

/**
 * 对比方案下拉——读全局 store 的场景列表（不重复加载）。
 * 用于 energy-flow 页的对比模式。
 */
function CompareScenarioSelect({
  value,
  onChange,
}: {
  value: string;
  onChange: (id: string) => void;
}) {
  const scenarios = useAppStore((s) => s.scenarioList);
  return (
    <select
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
    >
      <option value="">不对比</option>
      {scenarios.map((s) => (
        <option key={s.id} value={s.id}>
          {s.name} ({s.id})
        </option>
      ))}
    </select>
  );
}
