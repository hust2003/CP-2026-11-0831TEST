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
import type { EmissionChartProps } from "@/types/scenario";

export function EmissionChart({ scenarios }: EmissionChartProps) {
  if (scenarios.length === 0) {
    return <p className="text-sm text-muted">无数据</p>;
  }

  const data = scenarios.map((s) => ({
    name: s.name,
    "排放 (万 tCO₂)": s.totalEmissionTco2 / 1e4,
    "排放强度 (tCO₂/MWh)": s.emissionIntensity,
  }));

  return (
    <ResponsiveContainer width="100%" height={300}>
      <BarChart data={data}>
        <CartesianGrid strokeDasharray="3 3" />
        <XAxis dataKey="name" />
        <YAxis />
        <Tooltip />
        <Legend />
        <Bar dataKey="排放 (万 tCO₂)" fill="#ef4444" />
        <Bar dataKey="排放强度 (tCO₂/MWh)" fill="#f59e0b" />
      </BarChart>
    </ResponsiveContainer>
  );
}
