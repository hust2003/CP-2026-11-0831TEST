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
import type { StorageChartProps } from "@/types/scenario";

export function StorageChart({
  storageSoc,
  storageIds,
  zoneIds,
  timestepLabels,
}: StorageChartProps) {
  if (storageIds.length === 0 || zoneIds.length === 0 || timestepLabels.length === 0) {
    return <p className="text-sm text-muted">无数据</p>;
  }

  const data = timestepLabels.map((label, t) => {
    const row: Record<string, number | string> = { time: label };
    for (const stor of storageIds) {
      for (const zone of zoneIds) {
        const key = `${stor}·${zone}`;
        row[key] = storageSoc[stor]?.[zone]?.[t] ?? 0;
      }
    }
    return row;
  });

  const keys = storageIds.flatMap((stor) =>
    zoneIds.map((zone) => `${stor}·${zone}`)
  );

  const COLORS = ["#3b82f6", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6", "#ec4899"];

  return (
    <ResponsiveContainer width="100%" height={300}>
      <LineChart data={data}>
        <CartesianGrid strokeDasharray="3 3" />
        <XAxis dataKey="time" />
        <YAxis label={{ value: "MWh", angle: -90, position: "insideLeft" }} />
        <Tooltip />
        <Legend />
        {keys.map((key, i) => (
          <Line
            key={key}
            type="monotone"
            dataKey={key}
            stroke={COLORS[i % COLORS.length]}
            dot={false}
            name={key}
          />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}
