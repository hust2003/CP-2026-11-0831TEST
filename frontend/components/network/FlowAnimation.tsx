"use client";

import { useEffect, useRef } from "react";
import type { FlowAnimationProps } from "@/types/scenario";
import { cssVar } from "@/lib/css-var";

/**
 * Canvas-based particle flow animation along pipe segments.
 * Each pipe renders particles whose density and speed reflect flow magnitude.
 *
 * WebGPU upgrade (Sprint 4) replaces the Canvas 2D renderer for
 * smoother playback at higher particle counts.
 */
export function FlowAnimation({
  pipes,
  flows,
  timestepIndex,
  playing,
}: FlowAnimationProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const animFrameRef = useRef<number | null>(null);
  // Track the previous timestepIndex so we can respond to step changes
  // without reinitializing the entire animation loop.
  const stepRef = useRef(timestepIndex);
  stepRef.current = timestepIndex;

  // 响应式 canvas 尺寸——跟随容器宽度，避免固定 800×400 溢出/模糊
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const { width } = entry.contentRect;
        const dpr = window.devicePixelRatio || 1;
        const height = Math.max(200, Math.round(width * 0.5));
        canvas.width = Math.round(width * dpr);
        canvas.height = height * dpr;
        canvas.style.height = `${height}px`;
        const ctx = canvas.getContext("2d");
        if (ctx) ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      }
    });
    ro.observe(canvas);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const W = canvas.width / (window.devicePixelRatio || 1);
    const H = canvas.height / (window.devicePixelRatio || 1);

    // Compute pipe positions (simplified: evenly space nodes in a circle)
    const nodeIds = [...new Set(pipes.flatMap((p) => [p.fromZone, p.toZone]))];
    const nodePos: Record<string, { x: number; y: number }> = {};
    const cx = W / 2;
    const cy = H / 2;
    const r = Math.min(cx, cy) * 0.7;
    nodeIds.forEach((id, i) => {
      const angle = (2 * Math.PI * i) / nodeIds.length - Math.PI / 2;
      nodePos[id] = { x: cx + r * Math.cos(angle), y: cy + r * Math.sin(angle) };
    });

    // Animate
    let phase = 0;
    const render = () => {
      const currentStep = stepRef.current;
      ctx.clearRect(0, 0, W, H);

      // Draw nodes
      for (const [id, pos] of Object.entries(nodePos)) {
        ctx.beginPath();
        ctx.arc(pos.x, pos.y, 15, 0, 2 * Math.PI);
        ctx.fillStyle = cssVar("--accent-2");
        ctx.fill();
        ctx.fillStyle = cssVar("--surface");
        ctx.font = "10px sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(id, pos.x, pos.y);
      }

      // Draw pipe edges
      for (const pipe of pipes) {
        const from = nodePos[pipe.fromZone];
        const to = nodePos[pipe.toZone];
        if (!from || !to) continue;

        ctx.beginPath();
        ctx.moveTo(from.x, from.y);
        ctx.lineTo(to.x, to.y);
        ctx.strokeStyle = cssVar("--muted");
        ctx.lineWidth = 2;
        ctx.stroke();

        // Flow particles
        const key1 = `${pipe.fromZone}→${pipe.toZone}`;
        const key2 = `${pipe.toZone}→${pipe.fromZone}`;
        const flowArr = flows[key1] ?? flows[key2];
        const flowVal = flowArr?.[currentStep] ?? 0;
        const absFlow = Math.abs(flowVal);

        if (absFlow > 0.1) {
          const nParticles = Math.min(Math.ceil(absFlow / 20), 20);
          const dx = to.x - from.x;
          const dy = to.y - from.y;
          const len = Math.sqrt(dx * dx + dy * dy);

          for (let p = 0; p < nParticles; p++) {
            // Advance phase continuously; p/nParticles stagger particles along the pipe
            const t = ((phase / 100 + p / nParticles) % 1 + 1) % 1;
            const px = from.x + dx * t;
            const py = from.y + dy * t;
            ctx.beginPath();
            ctx.arc(px, py, 3, 0, 2 * Math.PI);
            ctx.fillStyle = flowVal > 0 ? cssVar("--accent-2") : cssVar("--accent");
            ctx.fill();
          }
        }
      }

      if (playing) {
        phase += 2;
        animFrameRef.current = requestAnimationFrame(render);
      }
    };

    render();

    return () => {
      if (animFrameRef.current) cancelAnimationFrame(animFrameRef.current);
    };
  }, [pipes, flows, playing]); // timestepIndex read via stepRef, not needed as dep

  if (pipes.length === 0) {
    return (
      <div className="flex h-64 items-center justify-center rounded border bg-surface-2">
        <p className="text-sm text-muted">无管网数据</p>
      </div>
    );
  }

  return (
    <canvas
      ref={canvasRef}
      width={800}
      height={400}
      className="w-full rounded border bg-surface"
      style={{ aspectRatio: "2 / 1" }}
    />
  );
}
