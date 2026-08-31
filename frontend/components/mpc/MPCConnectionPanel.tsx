"use client";

interface Props {
  connected: boolean;
  onToggle: () => void;
  mpcDetails?: {
    totalCost: number;
    totalEmission: number;
    regretPct: number;
    comfortSatisfaction: number;
  };
  onRunMPC?: () => void;
  playing: boolean;
  speed: number;
  onPlayPause: () => void;
  onSpeedChange: (speed: number) => void;
}

export function MPCConnectionPanel({
  connected, onToggle, mpcDetails,
  onRunMPC, playing, speed, onPlayPause, onSpeedChange,
}: Props) {
  return (
    <div className="space-y-3 rounded-lg border border-accent bg-accent-soft/10 p-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <span className="text-sm font-semibold text-muted">连接 MPC</span>
          <button
            onClick={onToggle}
            className={`relative inline-flex h-6 w-11 items-center rounded-full transition-colors ${
              connected ? "bg-accent" : "bg-surface-hover"
            }`}
          >
            <span className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${
              connected ? "translate-x-6" : "translate-x-1"
            }`} />
          </button>
          <span className={`text-sm ${connected ? "text-accent-2" : "text-muted"}`}>
            {connected ? "● 开" : "○ 关"}
          </span>
        </div>
        {connected && onRunMPC && (
          <div className="flex items-center gap-2">
            <button onClick={onRunMPC}
              className="rounded-md bg-accent px-3 py-1 text-xs text-on-accent hover:bg-accent transition-colors">
              开始
            </button>
            <button onClick={onPlayPause}
              className="rounded-md bg-surface-hover px-3 py-1 text-xs text-foreground hover:bg-surface-hover transition-colors">
              {playing ? "⏸" : "▶"}
            </button>
            <select value={speed} onChange={(e) => onSpeedChange(Number(e.target.value))}
              className="rounded border border-border-strong bg-background p-1 text-xs text-foreground">
              {[1, 2, 5, 10].map((s) => (<option key={s} value={s}>{s}×</option>))}
            </select>
          </div>
        )}
      </div>
      {connected && mpcDetails && (
        <div className="grid grid-cols-4 gap-2">
          {[
            ["总成本", `${(mpcDetails.totalCost / 1e4).toFixed(1)} 万元`],
            ["总排放", `${mpcDetails.totalEmission.toFixed(1)} tCO₂`],
            ["遗憾度", `${mpcDetails.regretPct.toFixed(2)}%`],
            ["舒适满足", `${mpcDetails.comfortSatisfaction.toFixed(1)}%`],
          ].map(([label, value]) => (
            <div key={label} className="rounded bg-surface-2 p-2 text-center">
              <div className="text-[10px] text-muted">{label}</div>
              <div className="text-sm font-semibold text-foreground">{value}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
