"use client";

import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Legend,
} from "recharts";
import type { CityMeta } from "@/types/city";

interface TypicalYearChartProps {
  meta: CityMeta;
}

export default function TypicalYearChart({ meta }: TypicalYearChartProps) {
  const series = meta.weather.typicalYear288h;
  const temps = series.dry_bulb_temperature;
  const solar = series.solar_radiation;

  if (!temps || temps.length === 0) {
    return (
      <div className="rounded-lg border border-border bg-surface/60 p-4 text-sm text-muted">
        典型年数据缺失 (typical_year_288h.dry_bulb_temperature) — 该城市 compose 时气象站无典型年记录。
      </div>
    );
  }

  const data = temps.map((t, i) => ({
    hour: i,
    temp: Number(t.toFixed(1)),
    solar: solar ? Number(solar[i]?.toFixed(0) ?? 0) : 0,
  }));

  return (
    <div className="rounded-lg border border-border bg-surface/60 p-4">
      <h3 className="mb-3 text-sm font-semibold text-foreground">
        典型年 288h 气象
        <span className="ml-2 font-mono text-xs font-normal text-muted">
          (12 天 × 24h · {meta.weather.stationName})
        </span>
      </h3>
      <ResponsiveContainer width="100%" height={240}>
        <LineChart data={data} margin={{ top: 8, right: 16, left: -8, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
          <XAxis
            dataKey="hour"
            tick={{ fontSize: 10, fill: "var(--muted)" }}
            label={{
              value: "hour",
              position: "insideBottom",
              offset: -2,
              fontSize: 10,
              fill: "var(--muted)",
            }}
          />
          <YAxis
            yAxisId="temp"
            tick={{ fontSize: 10, fill: "var(--muted)" }}
            unit="°C"
          />
          <YAxis
            yAxisId="solar"
            orientation="right"
            tick={{ fontSize: 10, fill: "var(--muted)" }}
            unit="W/m²"
          />
          <Tooltip
            contentStyle={{
              background: "var(--surface)",
              border: "1px solid var(--border-strong)",
              fontSize: 12,
            }}
            labelStyle={{ color: "var(--muted)" }}
          />
          <Legend wrapperStyle={{ fontSize: 11, color: "var(--muted)" }} />
          <Line
            yAxisId="temp"
            type="monotone"
            dataKey="temp"
            stroke="#f59e0b"
            strokeWidth={1.5}
            dot={false}
            name="温度 (°C)"
          />
          {solar && (
            <Line
              yAxisId="solar"
              type="monotone"
              dataKey="solar"
              stroke="#38bdf8"
              strokeWidth={1.5}
              dot={false}
              name="太阳辐射 (W/m²)"
            />
          )}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
