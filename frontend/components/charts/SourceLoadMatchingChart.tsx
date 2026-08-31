"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type {
  MatchingReport,
  SourceLoadMatchingChartProps,
} from "@/types/scenario";

/** 过/欠供热配色——viridis 色阶对齐。 */
const OVER_COLOR = "#f87171"; // 过供热（红）
const UNDER_COLOR = "#60a5fa"; // 欠供热（蓝）

/**
 * 源荷匹配综合图——单一综合报告的可视化。
 *
 * 三块内容：
 * 1. KPI 摘要行（匹配度 %、过/欠热小时、负荷峰谷差、峰值缺口）。
 * 2. 源荷匹配热力图（source × 需求分位 bin，颜色 ∝ MWh）。
 * 3. 过/欠供热时段图（能量 + 小时双指标分组条形）。
 *
 * 纯展示：props 进 → JSX 出，无副作用 / 无 API 调用。
 */
export function SourceLoadMatchingChart({
  report,
  heatmapMode = "source",
  zoneDemand,
  zoneIds,
}: SourceLoadMatchingChartProps) {
  const hasMatrix =
    report.sourceLoadMatrix && Object.keys(report.sourceLoadMatrix).length > 0;

  return (
    <div data-testid="source-load-matching-chart" className="space-y-6">
      {/* 1. KPI 摘要 */}
      <KpiRow report={report} />

      {/* 2. 热力图 */}
      {heatmapMode === "zone" && zoneDemand && zoneIds ? (
        <ZoneDemandHeatmap demand={zoneDemand} zoneIds={zoneIds} />
      ) : hasMatrix ? (
        <SourceLoadMatrixHeatmap matrix={report.sourceLoadMatrix} />
      ) : (
        <p className="text-sm text-muted">无数据</p>
      )}

      {/* 3. 过/欠供热时段图 */}
      <OverUnderSupplyChart report={report} />
    </div>
  );
}

/** KPI 摘要行——四个关键数字。 */
function KpiRow({ report }: { report: MatchingReport }) {
  const items = [
    { label: "匹配度", value: `${report.matchingDegreePct.toFixed(1)}%`, testid: "kpi-matching" },
    { label: "过供热", value: `${report.overSupplyMwh.toFixed(0)} MWh`, testid: "kpi-over" },
    { label: "欠供热", value: `${report.underSupplyMwh.toFixed(0)} MWh`, testid: "kpi-under" },
    { label: "负荷峰谷差", value: `${report.peakValleyGapMw.toFixed(1)} MW`, testid: "kpi-peak-valley" },
    { label: "欠热峰值缺口", value: `${report.peakGapMw.toFixed(1)} MW`, testid: "kpi-peak-gap" },
  ];
  return (
    <div className="grid grid-cols-5 gap-2">
      {items.map((it) => (
        <div
          key={it.label}
          data-testid={it.testid}
          className="rounded border border-border bg-surface p-2 text-center"
        >
          <div className="text-xs text-muted">{it.label}</div>
          <div className="text-sm font-semibold">{it.value}</div>
        </div>
      ))}
    </div>
  );
}

/** 源荷匹配矩阵：rows = sources, columns = bins, color ∝ MWh. */
function SourceLoadMatrixHeatmap({
  matrix,
}: {
  matrix: Record<string, Record<string, number>>;
}) {
  const sources = Object.keys(matrix);
  const binSet = new Set<string>();
  for (const src of sources) {
    const row = matrix[src];
    if (!row) continue;
    for (const bin of Object.keys(row)) binSet.add(bin);
  }
  const bins = Array.from(binSet).sort((a, b) => {
    const na = Number.parseFloat(a);
    const nb = Number.parseFloat(b);
    if (!Number.isNaN(na) && !Number.isNaN(nb)) return na - nb;
    return a.localeCompare(b);
  });

  let minVal = Infinity;
  let maxVal = -Infinity;
  for (const src of sources) {
    const row = matrix[src];
    if (!row) continue;
    for (const bin of bins) {
      const v = row[bin] ?? 0;
      if (v < minVal) minVal = v;
      if (v > maxVal) maxVal = v;
    }
  }
  if (!isFinite(minVal)) minVal = 0;
  if (!isFinite(maxVal)) maxVal = 1;

  function colorFor(val: number): string {
    const t = maxVal > minVal ? (val - minVal) / (maxVal - minVal) : 0.5;
    // viridis 近似：低值紫、高值黄
    const r = Math.round(68 + t * (253 - 68));
    const g = Math.round(1 + t * (231 - 1));
    const b = Math.round(84 + t * (37 - 84));
    return `rgb(${r}, ${g}, ${b})`;
  }

  return (
    <div data-testid="matching-matrix-heatmap" className="overflow-x-auto">
      <h4 className="mb-2 text-sm font-medium">源荷匹配矩阵（source × 需求分位）</h4>
      <table className="border-collapse text-xs">
        <thead>
          <tr>
            <th className="sticky left-0 bg-surface p-1 text-left">源 \\ 分位</th>
            {bins.map((bin) => (
              <th key={bin} className="p-1 text-muted" style={{ writingMode: "vertical-rl" }}>
                {bin}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {sources.map((src) => {
            const row = matrix[src] ?? {};
            return (
              <tr key={src}>
                <td className="sticky left-0 bg-surface p-1 font-medium">{src}</td>
                {bins.map((bin) => {
                  const val = row[bin] ?? 0;
                  return (
                    <td
                      key={bin}
                      className="h-5 w-5 border border-border"
                      style={{ backgroundColor: colorFor(val) }}
                      title={`${src} @ ${bin}: ${val.toFixed(1)} MWh`}
                    />
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** zone × timeslot 需求热力图（heatmapMode="zone"）。 */
function ZoneDemandHeatmap({
  demand,
  zoneIds,
}: {
  demand: number[][];
  zoneIds: string[];
}) {
  if (zoneIds.length === 0 || demand.length === 0) {
    return <p className="text-sm text-muted">无数据</p>;
  }

  let minVal = Infinity;
  let maxVal = -Infinity;
  for (let z = 0; z < zoneIds.length; z++) {
    const row = demand[z];
    if (!row) continue;
    for (let t = 0; t < row.length; t++) {
      const v = row[t] ?? 0;
      if (v < minVal) minVal = v;
      if (v > maxVal) maxVal = v;
    }
  }
  if (!isFinite(minVal)) minVal = 0;
  if (!isFinite(maxVal)) maxVal = 1;

  function colorFor(val: number): string {
    const t = maxVal > minVal ? (val - minVal) / (maxVal - minVal) : 0.5;
    const r = Math.round(68 + t * (253 - 68));
    const g = Math.round(1 + t * (231 - 1));
    const b = Math.round(84 + t * (37 - 84));
    return `rgb(${r}, ${g}, ${b})`;
  }

  const nT = demand[0]?.length ?? 0;
  const colStep = Math.max(1, Math.floor(nT / 200));

  return (
    <div data-testid="zone-demand-heatmap" className="overflow-x-auto">
      <h4 className="mb-2 text-sm font-medium">分区负荷热力图（zone × timeslot）</h4>
      <table className="border-collapse text-xs">
        <thead>
          <tr>
            <th className="sticky left-0 bg-surface p-1 text-left">区域</th>
            {Array.from({ length: Math.ceil(nT / colStep) }, (_, di) => (
              <th key={di} className="p-1 text-muted" style={{ writingMode: "vertical-rl" }}>
                t{di * colStep}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {zoneIds.map((zone, z) => (
            <tr key={zone}>
              <td className="sticky left-0 bg-surface p-1 font-medium">{zone}</td>
              {Array.from({ length: Math.ceil(nT / colStep) }, (_, di) => {
                const t = di * colStep;
                const val = demand[z]?.[t] ?? 0;
                return (
                  <td
                    key={di}
                    className="h-5 w-5 border border-border"
                    style={{ backgroundColor: colorFor(val) }}
                    title={`${zone} @ t${t}: ${val.toFixed(1)} MW`}
                  />
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** 过/欠供热时段图——能量 + 小时双指标分组条形。 */
function OverUnderSupplyChart({ report }: { report: MatchingReport }) {
  const data = [
    {
      name: "过供热",
      mwh: Number(report.overSupplyMwh.toFixed(1)),
      hours: report.overHours,
    },
    {
      name: "欠供热",
      mwh: Number(report.underSupplyMwh.toFixed(1)),
      hours: report.underHours,
    },
  ];

  return (
    <div data-testid="over-under-supply-chart">
      <h4 className="mb-2 text-sm font-medium">过/欠供热时段</h4>
      <ResponsiveContainer width="100%" height={220}>
        <BarChart data={data} layout="vertical">
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis type="number" />
          <YAxis type="category" dataKey="name" width={50} />
          <Tooltip
            content={({ active, payload }) => {
              if (!active || !payload || payload.length === 0) return null;
              const d = payload[0]?.payload as (typeof data)[number] | undefined;
              if (!d) return null;
              return (
                <div className="rounded border border-border bg-surface p-2 text-xs">
                  <div className="font-medium">{d.name}</div>
                  <div>能量: {d.mwh} MWh</div>
                  <div>小时: {d.hours} h</div>
                </div>
              );
            }}
          />
          <Legend />
          <Bar dataKey="mwh" fill={OVER_COLOR} name="能量 (MWh)" />
          <Bar dataKey="hours" fill={UNDER_COLOR} name="小时 (h)" />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
