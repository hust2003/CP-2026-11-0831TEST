"use client";

import {
  Legend,
  PolarAngleAxis,
  PolarGrid,
  PolarRadiusAxis,
  Radar,
  RadarChart,
  ResponsiveContainer,
  Tooltip,
} from "recharts";

/** 一个雷达维度：原始值 + 归一化方向。 */
export interface BenchmarkDim {
  /** 维度键（series.values 的键）。 */
  key: string;
  /** 中文维度名。 */
  label: string;
  /** 单位（tooltip 显示）。 */
  unit: string;
  /** 方向：true = 越大越好（如新能源消纳），false = 越小越好（如投资）。 */
  higherIsBetter: boolean;
}

/** 一个对比系列（如 单区 / 多区）。 */
export interface BenchmarkSeries {
  name: string;
  /** key → 原始值。 */
  values: Record<string, number>;
}

interface Props {
  dims: BenchmarkDim[];
  series: BenchmarkSeries[];
}

const SERIES_COLORS = ["#21918c", "#fde725", "#3b528b", "#440154"];

/**
 * 五维方案对比雷达图（slide-outline 第 7 页）。
 *
 * 每维按所有系列的最大值归一化到 0–100：higherIsBetter 维度取
 * value/max，"越小越好"维度取 1 − value/max——雷达面积越大 = 综合越优。
 * Tooltip 显示原始值，避免归一化掩盖量纲。
 */
export function BenchmarkRadarChart({ dims, series }: Props) {
  if (dims.length === 0 || series.length === 0) {
    return <p className="text-xs text-muted">无对比数据</p>;
  }

  const rows = dims.map((d) => {
    const rawValues = series.map((s) => s.values[d.key] ?? 0);
    const max = Math.max(...rawValues, 1e-9);
    const row: Record<string, number | string> = {
      dim: d.label,
      unit: d.unit,
    };
    series.forEach((s, i) => {
      const raw = s.values[d.key] ?? 0;
      const norm =
        d.higherIsBetter
          ? (raw / max) * 100
          : (1 - raw / max) * 100;
      row[s.name] = norm;
      row[`${s.name}_raw`] = raw;
    });
    return row;
  });

  return (
    <div className="h-64" data-testid="benchmark-radar">
      <ResponsiveContainer width="100%" height="100%">
        <RadarChart data={rows} outerRadius="70%">
          <PolarGrid />
          <PolarAngleAxis dataKey="dim" tick={{ fontSize: 12 }} />
          <PolarRadiusAxis domain={[0, 100]} tick={false} axisLine={false} />
          {series.map((s, i) => (
            <Radar
              key={s.name}
              name={s.name}
              dataKey={s.name}
              stroke={SERIES_COLORS[i % SERIES_COLORS.length]}
              fill={SERIES_COLORS[i % SERIES_COLORS.length]}
              fillOpacity={0.35}
            />
          ))}
          <Tooltip
            formatter={(value, name, entry) => {
              const row = entry?.payload as Record<string, unknown> | undefined;
              const raw = row?.[`${String(name)}_raw`];
              const unit = row?.["unit"];
              return [
                `${Number(raw ?? value).toLocaleString("zh-CN", { maximumFractionDigits: 1 })} ${String(unit ?? "")}`,
                String(name),
              ];
            }}
          />
          <Legend wrapperStyle={{ fontSize: 12 }} />
        </RadarChart>
      </ResponsiveContainer>
    </div>
  );
}
