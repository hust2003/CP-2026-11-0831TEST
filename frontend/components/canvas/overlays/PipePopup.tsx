"use client";

import { useAppStore } from "@/store/useAppStore";

export function PipePopup() {
  const selectedPipe = useAppStore((s) => s.selectedPipe);
  const selectPipe = useAppStore((s) => s.selectPipe);

  if (!selectedPipe) return null;

  return (
    <div
      className="absolute z-50 rounded-lg border border-border bg-surface/95 p-3 shadow-xl backdrop-blur"
      style={{ left: selectedPipe.x + 10, top: selectedPipe.y - 10 }}
    >
      <div className="mb-2 flex items-center justify-between">
        <h4 className="text-xs font-medium">
          {selectedPipe.from} → {selectedPipe.to}
        </h4>
        <button
          onClick={() => selectPipe(null)}
          className="text-muted hover:text-foreground"
        >
          ✕
        </button>
      </div>
      <div className="space-y-1 text-xs">
        <div className="flex justify-between">
          <span className="text-muted">DN</span>
          <span>{selectedPipe.diameterMm}mm</span>
        </div>
        <div className="flex justify-between">
          <span className="text-muted">流量</span>
          <span>{selectedPipe.flowMw} MW</span>
        </div>
        <div className="flex justify-between">
          <span className="text-muted">流速</span>
          <span className={selectedPipe.isViolating ? "text-red-400" : ""}>
            {selectedPipe.velocityMs} m/s
          </span>
        </div>
        <div className="flex justify-between">
          <span className="text-muted">压降</span>
          <span>{selectedPipe.pressureDropBar} bar</span>
        </div>
        {selectedPipe.isViolating && (
          <p className="mt-1 text-xs text-red-400">
            ⚠ {selectedPipe.suggestion}
          </p>
        )}
      </div>
    </div>
  );
}
