"use client";

interface Props {
  outdoorTemp: number;
  isDaytime: boolean;
  timestamp: string;
  simMode: string;
  currentStep: number;
  totalSteps: number;
  supplyTemps: number[];
  indoorTemps: Record<string, number>;
  pipeFlows: Record<string, number>;
  storageLayers: { layer: number; temp: number }[];
}

export function ThermasimView({
  outdoorTemp, isDaytime, timestamp, simMode,
  currentStep, totalSteps, supplyTemps, indoorTemps,
  pipeFlows, storageLayers,
}: Props) {
  const progressPct = totalSteps > 0 ? (currentStep / totalSteps * 100).toFixed(0) : "0";
  const tempMin = Math.min(...supplyTemps, 0);
  const tempMax = Math.max(...supplyTemps, 100);
  const tempRange = tempMax - tempMin || 1;

  return (
    <div className="space-y-4">
      {/* Diurnal indicator */}
      <div className="flex items-center gap-4 rounded-lg border border-border bg-surface/60 p-3 text-sm">
        <span className="text-muted">
          室外温度: <strong className="text-foreground">{outdoorTemp.toFixed(1)}°C</strong>
        </span>
        <span className="text-muted">{isDaytime ? "☀ 昼" : "🌙 夜"}</span>
        <span className="text-muted">{timestamp}</span>
        <span className="ml-auto text-xs text-muted">供热模式: {simMode}</span>
        <span className="text-xs text-muted">子步: {currentStep}/{totalSteps} ({progressPct}%)</span>
      </div>

      {/* 4-chart grid */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Supply temp */}
        <div className="rounded-lg border border-border bg-surface/60 p-4">
          <h4 className="mb-2 text-xs font-semibold text-muted">供水温度曲线</h4>
          <div className="flex items-end gap-[1px] h-24">
            {supplyTemps.map((t, i) => {
              const h = Math.max(2, ((t - tempMin) / tempRange) * 100);
              return (
                <div key={i} className="flex-1 bg-accent/60 rounded-t"
                  style={{ height: `${h}%` }} title={`${t.toFixed(1)}°C`} />
              );
            })}
          </div>
          <div className="mt-1 flex justify-between text-[10px] text-muted">
            <span>{tempMin.toFixed(0)}°C</span>
            <span>{tempMax.toFixed(0)}°C</span>
          </div>
        </div>

        {/* Indoor temp */}
        <div className="rounded-lg border border-border bg-surface/60 p-4">
          <h4 className="mb-2 text-xs font-semibold text-muted">室内温度</h4>
          <div className="space-y-1">
            {Object.entries(indoorTemps).map(([zone, t]) => (
              <div key={zone} className="flex items-center gap-2 text-xs">
                <span className="w-16 text-muted truncate">{zone}</span>
                <div className="relative flex-1 h-4 rounded bg-surface-2">
                  <div className="absolute top-0 h-full rounded bg-accent-2/60"
                    style={{ width: `${Math.min(100, Math.max(0, ((t - 15) / 10) * 100))}%` }} />
                  <div className="absolute inset-x-0 top-0 h-full border-l-2 border-r-2 border-dashed border-border-strong"
                    style={{ left: "30%", right: "30%" }} />
                </div>
                <span className="w-12 text-right tabular-nums text-muted">{t.toFixed(1)}°C</span>
              </div>
            ))}
          </div>
        </div>

        {/* Pipe flow */}
        <div className="rounded-lg border border-border bg-surface/60 p-4">
          <h4 className="mb-2 text-xs font-semibold text-muted">管网热流分布</h4>
          {Object.entries(pipeFlows).map(([pipe, flow]) => (
            <div key={pipe} className="flex items-center gap-2 mb-1 text-xs">
              <span className="w-24 text-muted truncate">{pipe}</span>
              <div className="flex-1 h-3 rounded bg-surface-2">
                <div className="h-full rounded bg-accent/50"
                  style={{ width: `${Math.min(100, flow / 2)}%` }} />
              </div>
              <span className="w-16 text-right tabular-nums text-muted">{flow.toFixed(0)} MW</span>
            </div>
          ))}
        </div>

        {/* Storage stratification */}
        <div className="rounded-lg border border-border bg-surface/60 p-4">
          <h4 className="mb-2 text-xs font-semibold text-muted">储热分层剖面</h4>
          <div className="flex items-end gap-2 h-20 justify-center">
            {storageLayers.map((l) => (
              <div key={l.layer} className="flex flex-col items-center gap-1">
                <span className="text-[10px] tabular-nums text-muted">{l.temp.toFixed(1)}°C</span>
                <div className="w-12 rounded-t bg-accent-2/50"
                  style={{ height: `${Math.max(4, (l.temp / 120) * 100)}%` }} />
                <span className="text-[10px] text-muted">层{l.layer}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
