"use client";

import { useState } from "react";
import { useAppStore } from "@/store/useAppStore";
import { runSolvePipeline, type SolveStage } from "@/store/asyncActions";

const STAGE_LABELS = [
  "投资 + 运行 LP 求解",
  "水力校核",
  "Pareto 前沿（7 点）",
  "极寒季验证",
];

const ICONS = ["💰", "🔧", "📈", "❄️"];

export function SolvePanel() {
  const scenarioId = useAppStore((s) => s.scenarioId);
  const [stages, setStages] = useState<SolveStage[]>([]);
  const [running, setRunning] = useState(false);

  const handleStart = () => {
    if (!scenarioId || running) return;
    setStages([]);
    setRunning(true);
    void runSolvePipeline(scenarioId, (stage) => {
      setStages((prev) => {
        const rest = prev.filter((s) => s.index !== stage.index);
        return [...rest, stage].sort((a, b) => a.index - b.index);
      });
      if (stage.index === STAGE_LABELS.length - 1 && stage.status !== "running") {
        setRunning(false);
      }
    });
  };

  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="text-sm font-medium">求解管线</h3>
          <button
            onClick={handleStart}
            disabled={running || !scenarioId}
            className="rounded bg-accent-2/20 px-3 py-1.5 text-xs text-accent-2 disabled:opacity-40"
          >
            {running ? "求解中…" : "⚡ 开始求解"}
          </button>
        </div>
        <div className="space-y-2">
          {STAGE_LABELS.map((label, i) => {
            const stage = stages.find((s) => s.index === i);
            const glyph = stage
              ? stage.status === "done"
                ? "✅"
                : stage.status === "failed"
                  ? "⚠️"
                  : "🔄"
              : "⬜";
            const seconds =
              stage && stage.status !== "running" ? `${stage.seconds.toFixed(1)}s` : "";
            return (
              <div key={label} className="flex items-center gap-2">
                <span className="text-lg">{ICONS[i]}</span>
                <span className="flex-1 text-xs">{label}</span>
                <span className="text-[10px] text-muted">{seconds}</span>
                <span className="text-xs">{glyph}</span>
              </div>
            );
          })}
        </div>
        {!scenarioId && (
          <p className="mt-2 text-[10px] text-muted">先在「准备」选择场景</p>
        )}
      </div>

      <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">日志</h3>
        <div className="max-h-32 overflow-y-auto text-xs text-muted font-mono">
          {stages.length === 0 && <p>尚未运行 — 点击「开始求解」</p>}
          {stages.map((s) => (
            <p key={s.index}>
              {s.status === "done"
                ? `✔ ${s.label} 完成 (${s.seconds.toFixed(1)}s)`
                : s.status === "failed"
                  ? `✘ ${s.label} 失败: ${s.detail}`
                  : `… ${s.label} 求解中`}
            </p>
          ))}
        </div>
      </div>
    </div>
  );
}
