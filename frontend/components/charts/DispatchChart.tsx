"use client";

import {
  AreaChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ResponsiveContainer,
} from "recharts";
import type { DispatchChartProps } from "@/types/scenario";

export function DispatchChart({
  dispatch,
  zoneIds,
  sourceIds,
  timestepLabels,
}: DispatchChartProps) {
  if (zoneIds.length === 0 || sourceIds.length === 0 || timestepLabels.length === 0) {
    return <p className="text-sm text-muted">无数据</p>;
  }

  const data = timestepLabels.map((label, t) => {
    const row: Record<string, number | string> = { time: label };
    for (const src of sourceIds) {
      let sum = 0;
      for (const zone of zoneIds) {
        sum += dispatch[src]?.[zone]?.[t] ?? 0;
      }
      row[src] = sum;
    }
    return row;
  });

  const COLORS = ["#3b82f6", "#ef4444", "#10b981", "#f59e0b", "#8b5cf6", "#ec4899", "#06b6d4", "#84cc16"];

  return (
    <ResponsiveContainer width="100%" height={300}>
      <AreaChart data={data}>
        <CartesianGrid strokeDasharray="3 3" />
        <XAxis dataKey="time" />
        <YAxis label={{ value: "MW", angle: -90, position: "insideLeft" }} />
        <Tooltip />
        <Legend />
        {sourceIds.map((src, i) => (
          <Area
            key={src}
            type="monotone"
            dataKey={src}
            stackId="1"
            fill={COLORS[i % COLORS.length]}
            stroke={COLORS[i % COLORS.length]}
            name={src}
          />
        ))}
      </AreaChart>
    </ResponsiveContainer>
  );
}
