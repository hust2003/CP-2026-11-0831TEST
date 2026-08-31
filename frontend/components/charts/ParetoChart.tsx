"use client";

import { useCallback } from "react";
import {
  ScatterChart,
  Scatter,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  ZAxis,
  ReferenceDot,
  Label,
} from "recharts";
import type { ParetoChartProps } from "@/types/scenario";

export function ParetoChart({
  points,
  selectedIdx,
  onSelect,
  onPointClick,
  height = 300,
  kneePoint,
  topsisPoint,
}: ParetoChartProps) {
  const handleClick = useCallback(
    (entry: unknown) => {
      const payload = entry as unknown as { index?: number };
      if (payload.index == null) return;
      if (onSelect) onSelect(payload.index);
      else if (onPointClick) onPointClick(payload.index);
    },
    [onSelect, onPointClick],
  );

  if (points.length === 0) {
    return <p className="text-sm text-muted">无 Pareto 数据</p>;
  }

  const data = points.map((p, i) => ({
    x: p.emissionTco2,
    y: p.costCny,
    z: Math.max(p.renewableShare * 50, 10),
    index: i,
    lcoh: p.lcohCnyPerMwh,
    ren: p.renewableShare,
  }));

  const clickable = Boolean(onSelect || onPointClick);

  const kneeIdx = kneePoint
    ? points.findIndex(
        (p) =>
          p.costCny === kneePoint.costCny &&
          p.emissionTco2 === kneePoint.emissionTco2,
      )
    : -1;

  const topsisIdx = topsisPoint
    ? points.findIndex(
        (p) =>
          p.costCny === topsisPoint.costCny &&
          p.emissionTco2 === topsisPoint.emissionTco2,
      )
    : -1;

  return (
    <div data-testid="pareto-chart">
      <ResponsiveContainer width="100%" height={height}>
        <ScatterChart>
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis
            dataKey="x"
            name="排放"
            unit=" MtCO₂"
            label={{ value: "排放 (MtCO₂)", position: "bottom" }}
          />
          <YAxis
            dataKey="y"
            name="成本"
            unit=" 亿元"
            label={{ value: "成本 (亿元)", angle: -90, position: "insideLeft" }}
          />
          <ZAxis dataKey="z" range={[30, 200]} />
          <Tooltip
            formatter={(value: unknown, name: unknown) => {
              const n = typeof value === "number" ? value : 0;
              if (name === "排放") return `${n.toFixed(2)} MtCO₂`;
              if (name === "成本") return `${n.toFixed(1)} 亿元`;
              return n;
            }}
            content={({ active, payload }) => {
              if (!active || !payload || payload.length === 0) return null;
              const pt = payload[0]?.payload as
                | { x: number; y: number; lcoh: number; ren: number; index: number }
                | undefined;
              if (!pt) return null;
              const isKnee = kneeIdx === pt.index;
              const isTopsis = topsisIdx === pt.index;
              return (
                <div className="rounded border border-border bg-surface/95 px-3 py-2 text-xs shadow-lg">
                  <div className="mb-1 font-medium">
                    方案 #{pt.index + 1}
                    {isKnee && (
                      <span className="ml-2 rounded bg-red-500/20 px-1.5 py-0.5 text-[10px] text-red-300">
                        推荐方案
                      </span>
                    )}
                    {isTopsis && !isKnee && (
                      <span className="ml-2 rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] text-amber-300">
                        TOPSIS 最优
                      </span>
                    )}
                  </div>
                  <div className="text-muted">成本：{pt.y.toFixed(1)} 亿元</div>
                  <div className="text-muted">排放：{pt.x.toFixed(2)} MtCO₂</div>
                  <div className="text-muted">LCOH：{pt.lcoh.toFixed(1)} CNY/MWh</div>
                  <div className="text-muted">可再生占比：{(pt.ren * 100).toFixed(1)}%</div>
                </div>
              );
            }}
          />
          <Scatter
            data={data}
            fill="#3b82f6"
            onClick={clickable ? handleClick : undefined}
            cursor={clickable ? "pointer" : "default"}
            shape={(props: unknown) => {
              const { cx, cy, payload } = props as {
                cx: number;
                cy: number;
                payload: { index?: number };
              };
              const idx = payload?.index;
              const isSelected = selectedIdx != null && idx === selectedIdx;
              const isKnee = kneeIdx === idx;
              const isTopsis = topsisIdx === idx;
              const r = isSelected ? 9 : isKnee ? 8 : isTopsis ? 7 : 5;
              let fill = "#3b82f6";
              let stroke: string | undefined;
              let strokeWidth = 0;
              if (isSelected) {
                fill = "#10b981";
                stroke = "#047857";
                strokeWidth = 2;
              } else if (isKnee) {
                fill = "#ef4444";
                stroke = "#991b1b";
                strokeWidth = 2;
              } else if (isTopsis) {
                fill = "#f59e0b";
                stroke = "#92400e";
                strokeWidth = 2;
              }
              return (
                <circle
                  cx={cx}
                  cy={cy}
                  r={r}
                  fill={fill}
                  stroke={stroke}
                  strokeWidth={strokeWidth}
                />
              );
            }}
          />
          {kneeIdx >= 0 && data[kneeIdx] && (
            <ReferenceDot
              x={data[kneeIdx].x}
              y={data[kneeIdx].y}
              r={10}
              fill="none"
              stroke="#ef4444"
              strokeWidth={2}
              strokeDasharray="4 2"
            >
              <Label
                value="膝点"
                position="top"
                offset={8}
                style={{ fontSize: 11, fill: "#ef4444", fontWeight: 600 }}
              />
            </ReferenceDot>
          )}
          {topsisIdx >= 0 && topsisIdx !== kneeIdx && data[topsisIdx] && (
            <ReferenceDot
              x={data[topsisIdx].x}
              y={data[topsisIdx].y}
              r={10}
              fill="none"
              stroke="#f59e0b"
              strokeWidth={2}
              strokeDasharray="4 2"
            >
              <Label
                value="TOPSIS"
                position="bottom"
                offset={8}
                style={{ fontSize: 11, fill: "#f59e0b", fontWeight: 600 }}
              />
            </ReferenceDot>
          )}
        </ScatterChart>
      </ResponsiveContainer>
    </div>
  );
}
