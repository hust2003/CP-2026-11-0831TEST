"use client";

import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ResponsiveContainer,
} from "recharts";
import type { CapacityChartProps } from "@/types/scenario";

export function CapacityChart({ capacities, zoneIds, sourceIds }: CapacityChartProps) {
  if (zoneIds.length === 0 || sourceIds.length === 0) {
    return <p className="text-sm text-muted">无数据</p>;
  }

  const data = zoneIds.map((zone) => {
    const row: Record<string, number | string> = { zone };
    for (const src of sourceIds) {
      row[src] = capacities[src]?.[zone] ?? 0;
    }
    return row;
  });

  const COLORS = ["#3b82f6", "#ef4444", "#10b981", "#f59e0b", "#8b5cf6", "#ec4899", "#06b6d4", "#84cc16"];

  return (
    <ResponsiveContainer width="100%" height={300}>
      <BarChart data={data}>
        <CartesianGrid strokeDasharray="3 3" />
        <XAxis dataKey="zone" />
        <YAxis label={{ value: "MW", angle: -90, position: "insideLeft" }} />
        <Tooltip />
        <Legend />
        {sourceIds.map((src, i) => (
          <Bar key={src} dataKey={src} fill={COLORS[i % COLORS.length]} name={src} />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}
