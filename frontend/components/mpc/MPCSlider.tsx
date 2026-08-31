"use client";

import type { MPCSliderProps } from "@/types/scenario";

export function MPCSlider({
    playing,
    speed,
    currentStep,
    totalSteps,
    onPlayPause,
    onSpeedChange,
    onStepChange,
}: MPCSliderProps) {
    return (
        <div className="flex items-center gap-4 rounded border bg-surface p-4 shadow-sm">
            {/* Play/Pause */}
            <button
                onClick={onPlayPause}
                aria-label={playing ? "暂停" : "播放"}
                className="rounded bg-accent px-4 py-2 text-on-accent hover:opacity-90 transition-opacity"
            >
                {playing ? "⏸ 暂停" : "▶ 播放"}
            </button>

            {/* Speed selector */}
            <select
                value={speed}
                onChange={(e) => onSpeedChange(Number(e.target.value))}
                aria-label="播放速度"
                className="rounded border p-2 text-sm"
            >
                {[1, 2, 5, 10].map((s) => (
                    <option key={s} value={s}>
                        {s}×
                    </option>
                ))}
            </select>

            {/* Step indicator */}
            <span className="min-w-24 text-sm text-muted">
                步 {currentStep + 1} / {totalSteps}
            </span>

            {/* Timeline slider */}
            <input
                type="range"
                min={0}
                max={totalSteps - 1}
                value={currentStep}
                onChange={(e) => onStepChange(Number(e.target.value))}
                aria-label={`时间轴 (${totalSteps} 步)`}
                aria-valuemin={0}
                aria-valuemax={totalSteps - 1}
                aria-valuenow={currentStep}
                className="flex-1"
            />
        </div>
    );
}
