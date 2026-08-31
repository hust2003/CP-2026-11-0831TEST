"use client";

import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Legend,
  LabelList,
  Cell,
} from "recharts";

export interface CarbonReductionDataItem {
  scenario: string;
  baseline: number;
  optimized: number;
  reduction: number;
}

export interface CarbonReductionChartProps {
  data: CarbonReductionDataItem[];
  height?: number;
}

export function CarbonReductionChart({
  data,
  height = 300,
}: CarbonReductionChartProps) {
  if (data.length === 0) {
    return <p className="text-sm text-muted">无碳减排数据</p>;
  }

  const chartData = data.map((d) => ({
    scenario: d.scenario,
    baseline: d.baseline,
    optimized: d.optimized,
    reduction: d.reduction,
    reductionPct: d.baseline > 0 ? ((d.baseline - d.optimized) / d.baseline) * 100 : 0,
  }));

  return (
    <div data-testid="carbon-reduction-chart">
      <ResponsiveContainer width="100%" height={height}>
        <BarChart
          data={chartData}
          margin={{ top: 24, right: 16, bottom: 8, left: 16 }}
          barGap={4}
        >
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis dataKey="scenario" tick={{ fontSize: 11 }} />
          <YAxis
            label={{
              value: "碳排放 (万 tCO₂)",
              angle: -90,
              position: "insideLeft",
            }}
          />
          <Tooltip
            formatter={(value: unknown, name: unknown) => {
              const n = typeof value === "number" ? value : 0;
              const label = typeof name === "string" ? name : "";
              return [`${n.toFixed(1)} 万 tCO₂`, label];
            }}
            content={({ active, payload }) => {
              if (!active || !payload || payload.length === 0) return null;
              const row = payload[0]?.payload as
                | {
                    scenario: string;
                    baseline: number;
                    optimized: number;
                    reductionPct: number;
                  }
                | undefined;
              if (!row) return null;
              return (
                <div className="rounded border border-border bg-surface/95 px-3 py-2 text-xs shadow-lg">
                  <div className="mb-1 font-medium">{row.scenario}</div>
                  <div className="text-gray-400">基准：{row.baseline.toFixed(1)} 万 tCO₂</div>
                  <div className="text-emerald-400">优化后：{row.optimized.toFixed(1)} 万 tCO₂</div>
                  <div className="text-amber-400">
                    减排：{row.reductionPct.toFixed(1)}%
                  </div>
                </div>
              );
            }}
          />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          <Bar dataKey="baseline" name="基准" fill="#9ca3af" radius={[4, 4, 0, 0]}>
            {chartData.map((_, index) => (
              <Cell key={`baseline-${index}`} fill="#9ca3af" />
            ))}
          </Bar>
          <Bar dataKey="optimized" name="优化后" fill="#10b981" radius={[4, 4, 0, 0]}>
            {chartData.map((_, index) => (
              <Cell key={`optimized-${index}`} fill="#10b981" />
            ))}
            <LabelList
              dataKey="reductionPct"
              position="top"
              formatter={(v: unknown) => (typeof v === "number" ? `−${v.toFixed(1)}%` : "")}
              style={{ fontSize: 11, fill: "#f59e0b", fontWeight: 600 }}
            />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
