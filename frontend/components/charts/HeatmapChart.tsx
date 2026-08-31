"use client";

import type { HeatmapChartProps } from "@/types/scenario";

/**
 * Minimal heatmap using an HTML table with a color scale. No canvas dependency.
 *
 * Two modes:
 * - demand mode (legacy): rows = zones, columns = timesteps.
 * - source-load matching mode: when `sourceLoadMatrix` (WP-5 output shape
 *   `{source: {bin: mwh}}`) is provided, rows = sources, columns = bins.
 */
export function HeatmapChart({
  demand,
  zoneIds,
  timestepLabels,
  sourceLoadMatrix,
}: HeatmapChartProps) {
  if (sourceLoadMatrix) {
    return <SourceLoadMatrixHeatmap matrix={sourceLoadMatrix} />;
  }

  if (zoneIds.length === 0 || demand.length === 0 || timestepLabels.length === 0) {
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

  const colStep = Math.max(1, Math.floor(timestepLabels.length / 200));
  const displayLabels = timestepLabels.filter((_, i) => i % colStep === 0);

  function colorFor(val: number): string {
    const t = maxVal > minVal ? (val - minVal) / (maxVal - minVal) : 0.5;
    const r = Math.round(255 * t);
    const b = Math.round(255 * (1 - t));
    return `rgb(${r}, 50, ${b})`;
  }

  return (
    <div data-testid="heatmap-chart" className="overflow-x-auto">
      <table className="border-collapse text-xs">
        <thead>
          <tr>
            <th className="sticky left-0 bg-surface p-1 text-left">区域</th>
            {displayLabels.map((label, i) => (
              <th key={i} className="p-1 text-muted" style={{ writingMode: "vertical-rl" }}>
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {zoneIds.map((zone, z) => (
            <tr key={zone}>
              <td className="sticky left-0 bg-surface p-1 font-medium">{zone}</td>
              {displayLabels.map((_, di) => {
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

/** Source-load matching matrix: rows = sources, columns = bins, color ∝ MWh. */
function SourceLoadMatrixHeatmap({
  matrix,
}: {
  matrix: Record<string, Record<string, number>>;
}) {
  const sources = Object.keys(matrix);
  if (sources.length === 0) {
    return <p className="text-sm text-muted">无数据</p>;
  }

  // Bin columns sorted by numeric value when parseable, else lexicographic.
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
    const r = Math.round(255 * t);
    const b = Math.round(255 * (1 - t));
    return `rgb(${r}, 50, ${b})`;
  }

  return (
    <div data-testid="source-load-heatmap" className="overflow-x-auto">
      <table className="border-collapse text-xs">
        <thead>
          <tr>
            <th className="sticky left-0 bg-surface p-1 text-left">源</th>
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
