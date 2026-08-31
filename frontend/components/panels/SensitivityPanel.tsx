"use client";

import { useEffect, useState } from "react";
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
import { runSensitivity } from "@/lib/api";
import { useAppStore } from "@/store/useAppStore";
import { TornadoChart, type TornadoDataItem } from "@/components/charts/TornadoChart";
import type {
  ScenarioMeta,
  SensitivityPoint,
  SensitivityResponse,
} from "@/types/scenario";

/**
 * 可扫描参数清单 — 点号路径直指场景 JSON 字段（snake_case 文件键）。
 * 与后端 POST /sensitivity 的 param 契约一致。
 */
export const SENSITIVITY_PARAMS: ReadonlyArray<{
  path: string;
  label: string;
  unit: string;
  defaultValues: number[];
}> = [
  {
    path: "economic.discount_rate",
    label: "贴现率",
    unit: "0–1",
    defaultValues: [0.03, 0.04, 0.05, 0.06, 0.07],
  },
  {
    path: "economic.carbon_price_CNY_per_tCO2",
    label: "碳价",
    unit: "CNY/tCO₂",
    defaultValues: [0, 50, 100, 150, 200],
  },
  {
    path: "economic.electricity_price_CNY_per_MWh",
    label: "电价",
    unit: "CNY/MWh",
    defaultValues: [500, 600, 650, 700, 800],
  },
  {
    path: "economic.fuel_prices.natural_gas_CNY_per_MWh",
    label: "天然气价格",
    unit: "CNY/MWh",
    defaultValues: [200, 250, 300, 350, 400],
  },
  {
    path: "economic.fuel_prices.coal_CNY_per_MWh",
    label: "燃煤价格",
    unit: "CNY/MWh",
    defaultValues: [80, 100, 120, 140, 160],
  },
  {
    path: "economic.grid_emission_factor_tCO2_per_MWh",
    label: "电网排放因子",
    unit: "tCO₂/MWh",
    defaultValues: [0.4, 0.5, 0.58, 0.7, 0.8],
  },
];

const FIRST_PARAM = SENSITIVITY_PARAMS[0];
const DEFAULT_PARAM = FIRST_PARAM ? FIRST_PARAM.path : "";
const DEFAULT_VALUES = FIRST_PARAM ? FIRST_PARAM.defaultValues : [];

function parseValues(text: string): number[] {
  return text
    .split(/[,，\s]+/)
    .map((s) => s.trim())
    .filter((s) => s.length > 0)
    .map((s) => Number(s))
    .filter((n) => Number.isFinite(n));
}

export function SensitivityPanel() {
  const [param, setParam] = useState(DEFAULT_PARAM);
  const [valuesText, setValuesText] = useState(DEFAULT_VALUES.join(","));
  const [result, setResult] = useState<SensitivityResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // 全局场景选择（TopBar 下拉）
  const scenarioId = useAppStore((s) => s.scenarioId);

  const handleParamChange = (p: string) => {
    setParam(p);
    const def = SENSITIVITY_PARAMS.find((x) => x.path === p);
    if (def) setValuesText(def.defaultValues.join(","));
    setResult(null);
    setError(null);
  };

  const handleRun = async () => {
    if (!scenarioId || loading) return;
    const values = parseValues(valuesText);
    if (values.length === 0) {
      setError("请输入至少一个参数取值（逗号分隔）");
      return;
    }
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      const res = await runSensitivity(scenarioId, param, values);
      setResult(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : "敏感性扫描失败");
    } finally {
      setLoading(false);
    }
  };

  // 图表按轴量纲换算：成本 [亿元]、排放 [MtCO₂]（与 ParetoChart 轴约定一致）
  const chartData =
    result?.results.map((r) => ({
      value: r.value,
      cost: r.costCny / 1e8,
      emission: r.emissionTco2 / 1e6,
    })) ?? [];

  const selectedParam = SENSITIVITY_PARAMS.find((x) => x.path === param);

  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">参数敏感性扫描</h3>
        <div className="space-y-2">
          <p className="text-xs text-muted">
            {scenarioId ? `当前场景：${scenarioId}` : "请先选择场景"}
          </p>
          <label className="block">
            <span className="text-xs text-muted">参数</span>
            <select
              value={param}
              onChange={(e) => handleParamChange(e.target.value)}
              className="mt-1 w-full rounded border border-border bg-surface px-2 py-1.5 text-xs"
            >
              {SENSITIVITY_PARAMS.map((p) => (
                <option key={p.path} value={p.path}>
                  {p.label}（{p.path}）
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="text-xs text-muted">
              取值列表（逗号分隔，单位：{selectedParam?.unit ?? ""}）
            </span>
            <input
              value={valuesText}
              onChange={(e) => setValuesText(e.target.value)}
              className="mt-1 w-full rounded border border-border bg-surface px-2 py-1.5 text-xs font-mono"
            />
          </label>
          <button
            onClick={handleRun}
            disabled={loading || !scenarioId}
            className="w-full rounded bg-accent-2/20 px-3 py-1.5 text-xs text-accent-2 disabled:opacity-40"
          >
            {loading ? "扫描中…（每点重跑完整优化管线）" : "▶ 运行敏感性扫描"}
          </button>
          <p className="text-[10px] text-muted">
            每个取值重跑一次投资+运行 LP，约 15–120 s/点。
          </p>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-xs text-red-200">
          {error}
        </div>
      )}

      {result && (
        <>
          <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
            <h4 className="mb-2 text-sm font-medium">
              {selectedParam?.label ?? param} 敏感性 — 成本 / 排放
            </h4>
            {chartData.length > 0 ? (
              <div data-testid="sensitivity-chart">
                <ResponsiveContainer width="100%" height={260}>
                  <LineChart data={chartData}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis
                      dataKey="value"
                      type="number"
                      domain={["dataMin", "dataMax"]}
                      label={{
                        value: `${selectedParam?.label ?? param} (${selectedParam?.unit ?? ""})`,
                        position: "bottom",
                      }}
                    />
                    <YAxis
                      yAxisId="cost"
                      label={{ value: "成本 (亿元)", angle: -90, position: "insideLeft" }}
                    />
                    <YAxis
                      yAxisId="emission"
                      orientation="right"
                      label={{ value: "排放 (MtCO₂)", angle: 90, position: "insideRight" }}
                    />
                    <Tooltip
                      formatter={(value: unknown, name: unknown) => {
                        const n = typeof value === "number" ? value : 0;
                        if (name === "成本") return [`${n.toFixed(2)} 亿元`, "成本"];
                        if (name === "排放") return [`${n.toFixed(2)} MtCO₂`, "排放"];
                        return n;
                      }}
                    />
                    <Legend />
                    <Line
                      yAxisId="cost"
                      type="monotone"
                      dataKey="cost"
                      stroke="#3b82f6"
                      dot
                      name="成本"
                    />
                    <Line
                      yAxisId="emission"
                      type="monotone"
                      dataKey="emission"
                      stroke="#10b981"
                      dot
                      name="排放"
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            ) : (
              <p className="text-sm text-muted">无数据</p>
            )}
          </div>

          {result && result.results.length >= 2 && (
            <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
              <h4 className="mb-2 text-sm font-medium">Tornado 图 — 参数影响排序</h4>
              <TornadoChart
                data={
                  selectedParam
                    ? [
                        {
                          parameter: selectedParam.label,
                          lowValue: Math.min(...result.results.map((r) => r.costCny)) / 1e8,
                          highValue: Math.max(...result.results.map((r) => r.costCny)) / 1e8,
                          baseValue: result.results[Math.floor(result.results.length / 2)]
                            ? result.results[Math.floor(result.results.length / 2)]!.costCny / 1e8
                            : 0,
                        },
                        {
                          parameter: `${selectedParam.label} (排放)`,
                          lowValue: Math.min(...result.results.map((r) => r.emissionTco2)) / 1e6,
                          highValue: Math.max(...result.results.map((r) => r.emissionTco2)) / 1e6,
                          baseValue: result.results[Math.floor(result.results.length / 2)]
                            ? result.results[Math.floor(result.results.length / 2)]!.emissionTco2 / 1e6
                            : 0,
                        },
                      ]
                    : []
                }
                height={180}
                unit=" 亿元"
              />
            </div>
          )}

          <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
            <h4 className="mb-2 text-sm font-medium">逐点结果</h4>
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-muted">
                  <th className="py-1 pr-2">取值</th>
                  <th className="py-1 pr-2">年化成本 (CNY)</th>
                  <th className="py-1 pr-2">排放 (tCO₂)</th>
                  <th className="py-1">状态</th>
                </tr>
              </thead>
              <tbody>
                {result.results.map((r: SensitivityPoint, i: number) => (
                  <tr key={`${r.value}-${i}`} className="border-t border-border/40">
                    <td className="py-1 pr-2 font-mono">{r.value}</td>
                    <td className="py-1 pr-2 font-mono">
                      {r.costCny.toLocaleString("zh-CN", { maximumFractionDigits: 0 })}
                    </td>
                    <td className="py-1 pr-2 font-mono">
                      {r.emissionTco2.toLocaleString("zh-CN", { maximumFractionDigits: 1 })}
                    </td>
                    <td className="py-1">{r.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
