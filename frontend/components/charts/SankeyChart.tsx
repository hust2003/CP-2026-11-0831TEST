"use client";

import type { SankeyChartProps, SankeyFlow } from "@/types/scenario";

/**
 * Minimal multi-layer Sankey diagram using SVG rects + paths (no dependency).
 *
 * Generic renderer: any flows array in, layered columns out.  Node depth is
 * the longest-path distance from the sources (DAG assumed — the S11 flows
 * builder in ``lib/energy-flow.ts`` guarantees acyclic + balanced edges);
 * within each layer nodes stack top-down by total flow.
 *
 * Node colors follow the S11 system-energy-flow node kinds
 * (源/zone/储/需求/一级网/管损/换热站损/泵耗/电网泵电); unknown kinds fall
 * back to slate.
 */
export function SankeyChart({ flows }: SankeyChartProps) {
  if (flows.length === 0) {
    return <p className="text-sm text-muted">无数据</p>;
  }

  const byTarget = new Map<string, SankeyFlow[]>();
  const nodeValue = new Map<string, number>();
  for (const f of flows) {
    byTarget.set(f.target, [...(byTarget.get(f.target) ?? []), f]);
    nodeValue.set(f.source, (nodeValue.get(f.source) ?? 0) + f.value);
    nodeValue.set(f.target, (nodeValue.get(f.target) ?? 0) + f.value);
  }

  // Longest-path depth (cycle-defensive: revisiting a node in the stack → 0).
  const depth = new Map<string, number>();
  const visit = (id: string, stack: Set<string>): number => {
    const cached = depth.get(id);
    if (cached !== undefined) return cached;
    const preds = byTarget.get(id) ?? [];
    if (preds.length === 0 || stack.has(id)) {
      depth.set(id, 0);
      return 0;
    }
    stack.add(id);
    const d = 1 + Math.max(...preds.map((f) => visit(f.source, stack)));
    stack.delete(id);
    depth.set(id, d);
    return d;
  };
  for (const f of flows) {
    visit(f.source, new Set());
    visit(f.target, new Set());
  }

  const maxDepth = Math.max(0, ...depth.values());
  const layers: string[][] = Array.from({ length: maxDepth + 1 }, () => []);
  for (const [id, d] of depth) {
    layers[d]!.push(id);
  }
  for (const layer of layers) {
    layer.sort((a, b) => (nodeValue.get(b) ?? 0) - (nodeValue.get(a) ?? 0));
  }

  const W = 960;
  const H = 540;
  const PAD = 14;
  const NODE_W = 18;
  const colW = (W - 2 * PAD) / (maxDepth + 1);
  const colX = (d: number) => PAD + d * colW + colW / 2 - NODE_W / 2;
  const maxValue = Math.max(1, ...nodeValue.values());
  const edgeScale = 130 / maxValue;

  // y offsets per layer (stacked by node value, layer fills the height)
  const yOffset = new Map<string, number>();
  for (const layer of layers) {
    const total = layer.reduce((s, id) => s + (nodeValue.get(id) ?? 0), 0) || 1;
    let y = PAD;
    for (const id of layer) {
      yOffset.set(id, y);
      y += ((nodeValue.get(id) ?? 0) / total) * (H - 2 * PAD);
    }
  }
  const nodeH = (id: string) =>
    Math.max(
      ((nodeValue.get(id) ?? 0) /
        (layers[depth.get(id) ?? 0]!.reduce(
          (s, n) => s + (nodeValue.get(n) ?? 0),
          0,
        ) || 1)) *
        (H - 2 * PAD),
      4,
    );
  const nodeY = (id: string) => yOffset.get(id) ?? PAD;
  const nodeX = (id: string) => colX(depth.get(id) ?? 0);
  const nodeCX = (id: string) => nodeX(id) + NODE_W / 2;
  const nodeCY = (id: string) => nodeY(id) + nodeH(id) / 2;

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full">
      {/* layers */}
      {layers.map((layer, d) => (
        <g key={d} data-testid={`sankey-layer-${d}`}>
          {layer.map((id) => (
            <g key={id}>
              <rect
                x={nodeX(id)}
                y={nodeY(id)}
                width={NODE_W}
                height={nodeH(id)}
                fill={nodeColor(id)}
                rx={3}
              />
              <text
                x={nodeCX(id) + NODE_W / 2 + 6}
                y={nodeCY(id) + 4}
                className="text-xs fill-foreground"
              >
                {id}
              </text>
            </g>
          ))}
        </g>
      ))}
      {/* edges */}
      {flows.map((f) => {
        const sx = nodeCX(f.source);
        const sy = nodeCY(f.source);
        const tx = nodeCX(f.target);
        const ty = nodeCY(f.target);
        const w = Math.max(Math.min(f.value * edgeScale, 40), 1);
        const mx = (sx + tx) / 2;
        return (
          <path
            key={`${f.source}→${f.target}`}
            data-testid="sankey-edge"
            d={`M ${sx} ${sy} C ${mx} ${sy}, ${mx} ${ty}, ${tx} ${ty}`}
            fill="none"
            stroke={nodeColor(f.source)}
            strokeWidth={w}
            opacity={0.4}
          />
        );
      })}
    </svg>
  );
}

function nodeColor(id: string): string {
  if (id.startsWith("源:")) return "#3b82f6";
  if (id.startsWith("zone:")) return "#10b981";
  if (id.startsWith("储:")) return "#8b5cf6";
  if (id.startsWith("需求:")) return "#f59e0b";
  if (id === "一级网") return "#06b6d4";
  if (id === "管损") return "#ef4444";
  if (id === "换热站损") return "#f97316";
  if (id === "泵耗" || id === "电网泵电") return "#ec4899";
  return "#64748b";
}
