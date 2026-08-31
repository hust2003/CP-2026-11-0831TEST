"use client";

import { useState } from "react";
import { runFinancialAnalysis } from "@/lib/api";
import type {
  FinancialAnalysisResponse,
  FinancialMetrics,
} from "@/types/scenario";

/** 金额格式化——亿元 / 万元 / 元 三级。 */
function fmtCny(v: number): string {
  const abs = Math.abs(v);
  if (abs >= 1e8) return `${(v / 1e8).toFixed(2)} 亿元`;
  if (abs >= 1e4) return `${(v / 1e4).toFixed(0)} 万元`;
  return `${v.toFixed(0)} 元`;
}

function fmtYears(v: number | null): string {
  return v == null ? "—" : `${v.toFixed(1)} 年`;
}

function fmtPct(v: number | null): string {
  return v == null ? "—" : `${(v * 100).toFixed(2)}%`;
}

interface Row {
  label: string;
  value: string;
  hint?: string;
}

function rowsOf(f: FinancialMetrics): Row[] {
  return [
    {
      label: "口径",
      value: f.caliber === "incremental" ? "改造增量（vs do-nothing）" : "新建全量（成本口径）",
    },
    { label: "总投入（第 0 期）", value: fmtCny(f.totalInvestmentCny) },
    { label: "年净现金流", value: fmtCny(f.annualNetCny), hint: "增量 = 年省费用" },
    {
      label: `NPV（${f.horizonYears} 年）`,
      value: fmtCny(f.npvCny),
      hint: "残值 0 · 场景折现率",
    },
    {
      label: "IRR",
      value: fmtPct(f.irr),
      // IRR 无定义需区分符号：纯成本流（全负）vs 全收益流（全正，如增量
      // 口径退化——CF0 ≥ 0 时 "纯成本流" 表述不准）
      hint:
        f.irr == null
          ? f.totalInvestmentCny < 0
            ? "全收益流（增量节支为净收益，无投入项）无符号变化 → —"
            : "纯成本流无符号变化 → —"
          : undefined,
    },
    { label: "静态回收期", value: fmtYears(f.paybackYears) },
    { label: "动态回收期", value: fmtYears(f.discountedPaybackYears) },
  ];
}

interface Props {
  /** 优化结果自带的全量口径指标（POST /optimize 返回）。 */
  financials: FinancialMetrics | null;
  capexCny?: number | null;
  opexAnnualCny?: number | null;
  /** 传入时渲染"深度分析（增量口径）"按钮——调 POST /analysis/financials。 */
  scenarioId?: string;
  baselineScenarioId?: string | null;
}

/**
 * 财务指标面板（S10 T3）——回收期 / IRR / NPV 表格。
 *
 * 展示优化结果自带的**全量口径**指标；传入 ``scenarioId`` 时提供
 * "深度分析"按钮（改造场景自动解析 ``{city}-legacy-001`` do-nothing
 * 基线 → 增量口径 IRR/回收期；每次点击跑 1–2 个投资 LP，xian 分钟级）。
 */
export function FinancialMetricsPanel({
  financials,
  capexCny = null,
  opexAnnualCny = null,
  scenarioId,
  baselineScenarioId = null,
}: Props) {
  const [deep, setDeep] = useState<FinancialAnalysisResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleDeep = async () => {
    if (!scenarioId) return;
    setLoading(true);
    setError(null);
    try {
      setDeep(await runFinancialAnalysis({ scenarioId, baselineScenarioId }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "深度财务分析失败");
    } finally {
      setLoading(false);
    }
  };

  const rows = financials ? rowsOf(financials) : [];

  return (
    <div className="space-y-4">
      {financials && (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {rows.map((r) => (
            <div
              key={r.label}
              className="rounded-lg border border-border bg-surface/60 p-3"
            >
              <div className="text-xs text-muted">{r.label}</div>
              <div className="mt-1 font-semibold text-foreground">{r.value}</div>
              {r.hint && <div className="mt-0.5 text-[11px] text-muted">{r.hint}</div>}
            </div>
          ))}
          {capexCny != null && (
            <div className="rounded-lg border border-border bg-surface/60 p-3">
              <div className="text-xs text-muted">未年化 CAPEX</div>
              <div className="mt-1 font-semibold text-foreground">{fmtCny(capexCny)}</div>
            </div>
          )}
          {opexAnnualCny != null && (
            <div className="rounded-lg border border-border bg-surface/60 p-3">
              <div className="text-xs text-muted">分年 OPEX</div>
              <div className="mt-1 font-semibold text-foreground">
                {fmtCny(opexAnnualCny)}/年
              </div>
            </div>
          )}
        </div>
      )}

      {scenarioId && (
        <div className="flex flex-wrap items-center gap-3">
          <button
            onClick={handleDeep}
            disabled={loading}
            className="rounded-md border border-accent px-3 py-1.5 text-sm text-accent hover:bg-accent/10 disabled:opacity-50"
          >
            {loading ? "求解中（1–2 个 LP，分钟级）..." : "深度分析（增量 IRR / 回收期）"}
          </button>
          {error && <span className="text-xs text-accent">{error}</span>}
        </div>
      )}

      {deep?.note && (
        <div
          role="alert"
          className="rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-500"
        >
          {deep.note}
        </div>
      )}

      {deep?.financials && (
        <div className="rounded-lg border border-accent/30 bg-accent/5 p-3">
          <div className="mb-2 text-xs font-semibold text-muted">
            增量口径（改造方案 − do-nothing 基线
            {deep.baselineScenarioId ? ` ${deep.baselineScenarioId}` : ""} ·
            NPV@{deep.discountRate != null ? (deep.discountRate * 100).toFixed(1) : "?"}%
            · {deep.horizonYears} 年外推）
          </div>
          <FinancialMetricsPanel financials={deep.financials} />
        </div>
      )}
    </div>
  );
}
