"use client";

import type { HydraulicStreamFrame } from "@/types/scenario";

interface Props {
  frames: HydraulicStreamFrame[];
  running: boolean;
}

// 状态语义色（随主题翻转）
const VIOLATING = "var(--hydraulic-violating, #d73027)"; // red — 超速
const OK = "var(--hydraulic-ok, #1a9850)"; // green — 合规
const AMBER = "var(--hydraulic-warn, #fc8d59)"; // 警告（低流速/低回温）
const NODE_FILL = "var(--surface-2)";
const NODE_STROKE = "var(--border-strong)";
const NODE_TEXT = "var(--foreground)";

/**
 * Hydraulic validation static rendering (S1 T6).
 *
 * 反馈环已降级：无迭代帧、无收敛动画——单帧一次后验结果静态渲染。
 * SVG 管网图：边色 = 违反（红，非 velocity_high 用琥珀）vs 合规（绿），
 * 边宽 ∝ 流量；帧尾覆盖"校验通过 / 存在违规"结论。
 */
export function HydraulicConvergence({ frames, running }: Props) {
  if (frames.length === 0) {
    return (
      <div className="flex h-40 items-center justify-center text-xs text-muted">
        {running ? "投资 LP 求解中…" : "尚未运行水力校核"}
      </div>
    );
  }

  const frame = frames[frames.length - 1];
  if (!frame) return null;

  // Layout: nodes on a circle, edges between them.
  const nodeIds = [
    ...new Set(frame.pipes.flatMap((p) => [p.from, p.to])),
  ];
  const W = 260;
  const H = 170;
  const cx = W / 2;
  const cy = H / 2;
  const r = Math.min(cx, cy) * 0.72;
  const pos: Record<string, { x: number; y: number }> = {};
  nodeIds.forEach((id, i) => {
    const angle = (2 * Math.PI * i) / nodeIds.length - Math.PI / 2;
    pos[id] = { x: cx + r * Math.cos(angle), y: cy + r * Math.sin(angle) };
  });

  const maxFlow = Math.max(...frame.pipes.map((p) => p.flowMw), 1);

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between text-xs">
        <span className="text-muted">
          一次后验 · 求解 {frame.solveTimeS}s
        </span>
      </div>

      <svg viewBox={`0 0 ${W} ${H}`} className="w-full">
        {frame.pipes.map((p, idx) => {
          const a = pos[p.from];
          const b = pos[p.to];
          if (!a || !b) return null;
          const color = p.isViolating
            ? p.violationType === "velocity_high"
              ? VIOLATING
              : AMBER
            : OK;
          const width = 2 + 6 * (p.flowMw / maxFlow);
          return (
            <line
              key={`${p.from}→${p.to}#${idx}`}
              x1={a.x}
              y1={a.y}
              x2={b.x}
              y2={b.y}
              stroke={color}
              strokeWidth={width}
              strokeLinecap="round"
            />
          );
        })}
        {nodeIds.map((id) => (
          <g key={id}>
            <circle cx={pos[id]?.x} cy={pos[id]?.y} r={11} fill={NODE_FILL} stroke={NODE_STROKE} strokeWidth={1.5} />
            <text x={pos[id]?.x} y={pos[id]?.y} textAnchor="middle" dominantBaseline="central" fontSize={9} fill={NODE_TEXT}>
              {id}
            </text>
          </g>
        ))}
      </svg>

      <div className="flex flex-wrap gap-2 text-[10px] text-muted">
        <span className="flex items-center gap-1">
          <span className="inline-block h-2 w-2 rounded-full" style={{ background: VIOLATING }} /> 超速
        </span>
        <span className="flex items-center gap-1">
          <span className="inline-block h-2 w-2 rounded-full" style={{ background: AMBER }} /> 警告
        </span>
        <span className="flex items-center gap-1">
          <span className="inline-block h-2 w-2 rounded-full" style={{ background: OK }} /> 合规
        </span>
        <span className={frame.isFeasible ? "text-accent-2" : "text-accent"}>
          {frame.isFeasible ? "✔ 校验通过" : "✘ 存在违规管段（需管网改造）"}
        </span>
      </div>
    </div>
  );
}
