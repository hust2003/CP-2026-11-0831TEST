"use client";

import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  ReferenceLine,
  LabelList,
  Cell,
} from "recharts";

export interface TornadoDataItem {
  parameter: string;
  lowValue: number;
  highValue: number;
  baseValue: number;
}

export interface TornadoChartProps {
  data: TornadoDataItem[];
  height?: number;
  lowLabel?: string;
  highLabel?: string;
  unit?: string;
}

export function TornadoChart({
  data,
  height = 300,
  lowLabel = "低值",
  highLabel = "高值",
  unit = "",
}: TornadoChartProps) {
  if (data.length === 0) {
    return <p className="text-sm text-muted">无敏感性数据</p>;
  }

  const sorted = [...data]
    .map((d) => ({
      ...d,
      lowImpact: d.baseValue - d.lowValue,
      highImpact: d.highValue - d.baseValue,
      totalSpread: Math.abs(d.highValue - d.lowValue),
    }))
    .sort((a, b) => a.totalSpread - b.totalSpread);

  const chartData = sorted.map((d) => ({
    parameter: d.parameter,
    low: d.lowImpact,
    high: d.highImpact,
    lowValue: d.lowValue,
    highValue: d.highValue,
    baseValue: d.baseValue,
  }));

  const maxImpact = Math.max(
    ...chartData.map((d) => Math.max(Math.abs(d.low), Math.abs(d.high))),
  );

  return (
    <div data-testid="tornado-chart">
      <ResponsiveContainer width="100%" height={height}>
        <BarChart
          data={chartData}
          layout="vertical"
          margin={{ top: 16, right: 32, bottom: 8, left: 96 }}
          barGap={0}
          barCategoryGap={2}
        >
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis
            type="number"
            domain={[-maxImpact * 1.15, maxImpact * 1.15]}
            tickFormatter={(v: number) => (v >= 0 ? `+${v.toFixed(1)}` : v.toFixed(1))}
            label={{
              value: `偏离基准值 (${unit || "单位"})`,
              position: "bottom",
            }}
          />
          <YAxis
            type="category"
            dataKey="parameter"
            width={90}
            tick={{ fontSize: 11 }}
          />
          <Tooltip
            formatter={(value: unknown, name: unknown) => {
              const n = typeof value === "number" ? value : 0;
              const label = name === lowLabel ? lowLabel : highLabel;
              const sign = n >= 0 ? "+" : "";
              return [`${sign}${n.toFixed(2)}${unit}`, label];
            }}
            content={({ active, payload }) => {
              if (!active || !payload || payload.length === 0) return null;
              const row = payload[0]?.payload as
                | {
                    parameter: string;
                    lowValue: number;
                    highValue: number;
                    baseValue: number;
                    low: number;
                    high: number;
                  }
                | undefined;
              if (!row) return null;
              return (
                <div className="rounded border border-border bg-surface/95 px-3 py-2 text-xs shadow-lg">
                  <div className="mb-1 font-medium">{row.parameter}</div>
                  <div className="text-muted">基准值：{row.baseValue.toFixed(2)}{unit}</div>
                  <div className="text-blue-400">
                    {lowLabel}：{row.lowValue.toFixed(2)}{unit}
                    <span className="ml-1 text-[10px] text-muted">
                      ({row.low >= 0 ? "+" : ""}{row.low.toFixed(2)})
                    </span>
                  </div>
                  <div className="text-orange-400">
                    {highLabel}：{row.highValue.toFixed(2)}{unit}
                    <span className="ml-1 text-[10px] text-muted">
                      ({row.high >= 0 ? "+" : ""}{row.high.toFixed(2)})
                    </span>
                  </div>
                </div>
              );
            }}
          />
          <ReferenceLine x={0} stroke="#94a3b8" strokeWidth={1.5} />
          <Bar dataKey="low" stackId="tornado" name={lowLabel} fill="#3b82f6">
            {chartData.map((_, index) => (
              <Cell key={`low-${index}`} fill="#3b82f6" />
            ))}
          </Bar>
          <Bar dataKey="high" stackId="tornado" name={highLabel} fill="#f97316">
            {chartData.map((_, index) => (
              <Cell key={`high-${index}`} fill="#f97316" />
            ))}
            <LabelList
              dataKey="high"
              position="right"
              formatter={(v: unknown) => (typeof v === "number" ? (v >= 0 ? `+${v.toFixed(1)}` : v.toFixed(1)) : "")}
              style={{ fontSize: 10, fill: "#94a3b8" }}
            />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
