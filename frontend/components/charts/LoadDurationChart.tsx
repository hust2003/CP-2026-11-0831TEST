"use client";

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
import type { LoadDurationChartProps } from "@/types/scenario";

/**
 * 负荷持续曲线 — hours sorted by descending load.
 *
 * When `fullSeasonDemand` (WP-5 full-season consumption, [zone][hour]) is
 * provided it is aggregated + sorted instead of the typical-day `demand`;
 * otherwise the legacy behaviour is unchanged.
 */
export function LoadDurationChart({
  demand,
  zoneIds,
  fullSeasonDemand,
}: LoadDurationChartProps) {
  const source = fullSeasonDemand ?? demand;
  if (zoneIds.length === 0 || source.length === 0) {
    return <p className="text-sm text-muted">无数据</p>;
  }

  const nT = source[0]?.length ?? 0;
  const aggregated: number[] = [];
  for (let t = 0; t < nT; t++) {
    let sum = 0;
    for (let z = 0; z < zoneIds.length; z++) {
      sum += source[z]?.[t] ?? 0;
    }
    aggregated.push(sum);
  }
  aggregated.sort((a, b) => b - a);

  const data = aggregated.map((val, i) => ({
    hour: i + 1,
    demand: val,
  }));

  return (
    <div data-testid="load-duration-chart">
      <ResponsiveContainer width="100%" height={300}>
        <LineChart data={data}>
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis
            dataKey="hour"
            label={{
              value: fullSeasonDemand ? "小时 (全季排序)" : "小时 (排序)",
              position: "bottom",
            }}
          />
          <YAxis
            label={{ value: "MW", angle: -90, position: "insideLeft" }}
          />
          <Tooltip />
          <Legend />
          <Line
            type="stepAfter"
            dataKey="demand"
            stroke="#3b82f6"
            dot={false}
            name="负荷"
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
