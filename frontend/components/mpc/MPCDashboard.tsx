"use client";

import type { MPCDashboardProps } from "@/types/scenario";

export function MPCDashboard({
    timesteps,
    currentStep,
    zoneIds,
    sourceIds,
    storageIds,
}: MPCDashboardProps) {
    if (timesteps.length === 0) {
        return <p className="text-sm text-muted">无 MPC 数据</p>;
    }

    const step = timesteps[currentStep];
    if (!step) {
        return <p className="text-sm text-muted">当前步无数据</p>;
    }

    return (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            {/* Panel 1: Current dispatch */}
            <div className="rounded border bg-surface p-4 shadow-sm">
                <h3 className="mb-2 text-sm font-semibold">
                    当前调度 (t={step.t})
                </h3>
                <div className="space-y-1">
                    {sourceIds.map((src) => {
                        const val = step.executed[src];
                        if (!val) return null;
                        return (
                            <div key={src} className="flex justify-between text-sm">
                                <span>{src}</span>
                                <span className="font-medium">
                                    {Object.values(val).reduce((a, b) => a + b, 0).toFixed(1)} MW
                                </span>
                            </div>
                        );
                    })}
                </div>
            </div>

            {/* Panel 2: Indoor temperature */}
            <div className="rounded border bg-surface p-4 shadow-sm">
                <h3 className="mb-2 text-sm font-semibold">室内温度</h3>
                <div className="space-y-1">
                    {zoneIds.map((zone) => {
                        const temp = step.indoorTemp[zone];
                        if (temp == null) return null;
                        const isComfort = temp >= 18 && temp <= 22;
                        return (
                            <div key={zone} className="flex justify-between text-sm">
                                <span>{zone}</span>
                                <span
                                    className={`font-medium ${isComfort ? "text-accent-2" : "text-accent"}`}
                                >
                                    {temp.toFixed(1)} °C
                                </span>
                            </div>
                        );
                    })}
                </div>
            </div>

            {/* Panel 3: Storage SOC */}
            <div className="rounded border bg-surface p-4 shadow-sm">
                <h3 className="mb-2 text-sm font-semibold">储热 SOC</h3>
                <div className="space-y-1">
                    {storageIds.map((stor) => {
                        const soc = step.soc[stor];
                        if (soc == null) return null;
                        return (
                            <div key={stor} className="flex justify-between text-sm">
                                <span>{stor}</span>
                                <span className="font-medium">
                                    {soc.toFixed(1)} MWh
                                </span>
                            </div>
                        );
                    })}
                    {storageIds.length === 0 && (
                        <p className="text-sm text-muted">无储热设备</p>
                    )}
                </div>
            </div>
        </div>
    );
}
