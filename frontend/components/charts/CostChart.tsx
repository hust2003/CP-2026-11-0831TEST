"use client";

import { PieChart, Pie, Cell, Tooltip, Legend, ResponsiveContainer } from "recharts";
import type { CostChartProps } from "@/types/scenario";

const COLORS = ["#3b82f6", "#f59e0b", "#10b981", "#ef4444"];

export function CostChart({ costBreakdown }: CostChartProps) {
  const data = [
    { name: "CAPEX", value: costBreakdown.capex },
    { name: "燃料", value: costBreakdown.fuel },
    { name: "电力", value: costBreakdown.electricity },
    { name: "碳", value: costBreakdown.carbon },
  ].filter((d) => d.value > 0);

  if (data.length === 0) {
    return <p className="text-sm text-muted">无成本数据</p>;
  }

  return (
    <ResponsiveContainer width="100%" height={300}>
      <PieChart>
        <Pie
          data={data}
          cx="50%"
          cy="50%"
          outerRadius={100}
          dataKey="value"
          label={({ name, percent }) => {
            const n = typeof name === "string" ? name : "";
            const p = typeof percent === "number" ? percent : 0;
            return `${n} ${(p * 100).toFixed(0)}%`;
          }}
        >
          {data.map((_, i) => (
            <Cell key={i} fill={COLORS[i % COLORS.length]} />
          ))}
        </Pie>
        <Tooltip
          formatter={(value: unknown) => {
            const n = typeof value === "number" ? value : 0;
            return `${(n / 1e4).toFixed(1)} 万元`;
          }}
        />
        <Legend />
      </PieChart>
    </ResponsiveContainer>
  );
}
