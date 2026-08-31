"use client";

export interface PipeSizingRow {
  fromZone: string;
  toZone: string;
  diameterMm: number;
  designFlowMw: number;
  utilizationPct: number;
  /** Optional — renders "—" when absent (hydraulic results carry no cost). */
  annualCostCny?: number;
}

interface Props {
  rows: PipeSizingRow[];
}

export function PipeSizingTable({ rows }: Props) {
  if (rows.length === 0) {
    return <p className="text-sm text-muted">暂无管径数据</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead>
          <tr className="border-b border-border text-xs text-muted">
            <th className="py-2 pr-4">管段 (起→止)</th>
            <th className="py-2 pr-4">管径</th>
            <th className="py-2 pr-4 text-right">设计流量</th>
            <th className="py-2 pr-4 text-right">利用率</th>
            <th className="py-2 text-right">年化成本</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className="border-b border-border/50 text-muted">
              <td className="py-2 pr-4 font-mono text-xs">{r.fromZone} → {r.toZone}</td>
              <td className="py-2 pr-4 font-mono text-xs">DN{r.diameterMm}</td>
              <td className="py-2 pr-4 text-right tabular-nums">{r.designFlowMw.toFixed(0)} MW</td>
              <td className="py-2 pr-4 text-right tabular-nums">
                <span className={r.utilizationPct > 90 ? "text-accent" : "text-muted"}>
                  {r.utilizationPct.toFixed(1)}%
                </span>
              </td>
              <td className="py-2 text-right tabular-nums text-xs">
                {r.annualCostCny != null
                  ? `¥${(r.annualCostCny / 1e4).toFixed(1)}万`
                  : "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
