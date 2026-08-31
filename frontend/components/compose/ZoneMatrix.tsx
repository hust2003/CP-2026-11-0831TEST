"use client";

import type { ZoneStat } from "@/types/city";

/** Zone palette — must match DeckGLMap ZONE_PALETTE. */
const ZONE_COLORS = [
  "#1F77B4",
  "#FF7F0E",
  "#2CA02C",
  "#D62728",
  "#9467BD",
  "#8C564B",
  "#E377C2",
  "#7F7F7F",
  "#BCBD22",
  "#17BECF",
  "#AED9E2",
  "#FFBB78",
];

interface ZoneMatrixProps {
  stats: ZoneStat[];
}

export default function ZoneMatrix({ stats }: ZoneMatrixProps) {
  if (!stats || stats.length === 0) {
    return (
      <div className="rounded-lg border border-border bg-surface/60 p-4 text-sm text-muted">
        单 zone 模式的 compose 不产生分区统计。
      </div>
    );
  }

  const maxArea = Math.max(...stats.map((s) => s.totalFloorAreaM2), 1);

  return (
    <div className="rounded-lg border border-border bg-surface/60 p-4">
      <h3 className="mb-3 text-sm font-semibold text-foreground">
        分区统计矩阵
        <span className="ml-2 font-mono text-xs font-normal text-muted">
          (n={stats.reduce((a, s) => a + s.buildingCount, 0).toLocaleString()})
        </span>
      </h3>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs text-muted">
          <thead className="text-muted">
            <tr>
              <th className="pb-2 pr-3">Zone</th>
              <th className="pb-2 pr-3">栋数</th>
              <th className="pb-2 pr-3">平均U值</th>
              <th className="pb-2 pr-3">平均层数</th>
              <th className="pb-2 pr-3">总面积 (m²)</th>
              <th className="pb-2 pr-3">面积占比</th>
            </tr>
          </thead>
          <tbody>
            {stats.map((s) => {
              const color = ZONE_COLORS[s.zoneId % ZONE_COLORS.length] ?? "#888";
              const pct = (s.totalFloorAreaM2 / maxArea) * 100;
              return (
                <tr key={s.zoneId} className="border-t border-border/60">
                  <td className="py-1.5 pr-3">
                    <span className="flex items-center gap-1.5">
                      <span
                        className="inline-block h-2.5 w-2.5 rounded-sm"
                        style={{ backgroundColor: color }}
                      />
                      <span className="font-mono text-foreground">Zone {s.zoneId}</span>
                    </span>
                  </td>
                  <td className="py-1.5 pr-3 font-mono">{s.buildingCount.toLocaleString()}</td>
                  <td className="py-1.5 pr-3 font-mono">
                    {s.avgUWall !== null ? s.avgUWall.toFixed(2) : "—"}
                  </td>
                  <td className="py-1.5 pr-3 font-mono">
                    {s.avgFloors !== null ? s.avgFloors.toFixed(1) : "—"}
                  </td>
                  <td className="py-1.5 pr-3 font-mono">
                    {s.totalFloorAreaM2.toLocaleString(undefined, {
                      maximumFractionDigits: 0,
                    })}
                  </td>
                  <td className="py-1.5 pr-3">
                    <div className="flex items-center gap-2">
                      <div className="h-2 w-24 rounded bg-surface-2">
                        <div
                          className="h-2 rounded"
                          style={{
                            width: `${pct}%`,
                            backgroundColor: color,
                          }}
                        />
                      </div>
                      <span className="font-mono text-muted">
                        {pct.toFixed(0)}%
                      </span>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
