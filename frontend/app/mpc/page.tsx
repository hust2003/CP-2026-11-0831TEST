"use client";

import { useState, useRef, useEffect, useCallback } from "react";
import type { MPCLog, ScenarioMeta } from "@/types/scenario";
import { runMPC, listScenarios } from "@/lib/api";
import { ThermasimView } from "@/components/mpc/ThermasimView";
import { MPCConnectionPanel } from "@/components/mpc/MPCConnectionPanel";
import { MPCDashboard } from "@/components/mpc/MPCDashboard";
import { MPCSlider } from "@/components/mpc/MPCSlider";

type PageState =
  | { phase: "idle" }
  | { phase: "running" }
  | { phase: "playing"; log: MPCLog }
  | { phase: "error"; message: string };

function computeComfort(log: MPCLog): number {
  let total = 0;
  let ok = 0;
  for (const s of log.timesteps) {
    for (const t of Object.values(s.indoorTemp)) {
      total++;
      if (t >= 18 && t <= 22) ok++;
    }
  }
  return total > 0 ? (ok / total) * 100 : 100;
}

const ZONES = ["zone_a", "zone_b", "zone_c", "zone_d"] as const;
const PIPES: [string, number, number][] = [
  ["pipe_N→A", 80, 15],
  ["pipe_A→B", 55, 10],
  ["pipe_B→C", 35, 8],
  ["pipe_C→D", 20, 5],
];

export default function MPCPage() {
  // ── Standalone simulation state ──
  const [simStep, setSimStep] = useState(0);
  const [supplyTemps, setSupplyTemps] = useState<number[]>(Array.from({ length: 48 }, () => 70));
  const [indoorTemps, setIndoorTemps] = useState<Record<string, number>>({});
  const [pipeFlows, setPipeFlows] = useState<Record<string, number>>({});
  const [storageLayers, setStorageLayers] = useState<{ layer: number; temp: number }[]>([]);
  const [outdoorTemp, setOutdoorTemp] = useState(5);
  const [isDaytime, setIsDaytime] = useState(false);
  const [timestamp, setTimestamp] = useState("");

  // ── MPC state ──
  const [mpcConnected, setMpcConnected] = useState(false);
  const [state, setState] = useState<PageState>({ phase: "idle" });
  const [scenarioId, setScenarioId] = useState("");
  const [scenarios, setScenarios] = useState<ScenarioMeta[]>([]);
  const [nSteps, setNSteps] = useState(168);
  const [mode, setMode] = useState<"lp" | "nn">("lp");
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [currentStep, setCurrentStep] = useState(0);

  // 加载场景列表（下拉数据源）
  useEffect(() => {
    listScenarios()
      .then(setScenarios)
      .catch(() => setScenarios([]));
  }, []);

  const simTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // ── Standalone simulation: advance step ──
  useEffect(() => {
    simTimerRef.current = setInterval(() => setSimStep((p) => p + 1), 750);
    return () => {
      if (simTimerRef.current) clearInterval(simTimerRef.current);
    };
  }, []);

  // ── Standalone simulation: derive synthetic data from simStep ──
  useEffect(() => {
    const h = simStep % 24;
    const tOut = 5 + 8 * Math.sin((2 * Math.PI * (h - 14)) / 24);
    setOutdoorTemp(tOut);
    setIsDaytime(h >= 6 && h < 18);
    setTimestamp(`第${simStep}步 · ${String(h).padStart(2, "0")}:00`);

    const sup = 85 - tOut * 0.8 + (Math.random() - 0.5) * 2;
    setSupplyTemps((prev) => [...prev.slice(-47), sup]);

    setIndoorTemps({
      zone_a: 20.0 + Math.sin(simStep * 0.3) * 0.8 + (Math.random() - 0.5) * 0.3,
      zone_b: 19.5 + Math.cos(simStep * 0.25) * 0.6 + (Math.random() - 0.5) * 0.3,
      zone_c: 20.5 + Math.sin(simStep * 0.2 + 1) * 0.5 + (Math.random() - 0.5) * 0.3,
      zone_d: 19.0 + Math.cos(simStep * 0.35) * 0.7 + (Math.random() - 0.5) * 0.3,
    });

    const flows: Record<string, number> = {};
    for (const [name, base, amp] of PIPES) {
      flows[name] = base + Math.sin(simStep * (0.1 + (name.length % 5) * 0.03)) * amp;
    }
    setPipeFlows(flows);

    setStorageLayers([
      { layer: 0, temp: 82 + Math.sin(simStep * 0.1) * 3 + (Math.random() - 0.5) * 0.5 },
      { layer: 1, temp: 62 + Math.sin(simStep * 0.12) * 5 + (Math.random() - 0.5) * 0.5 },
      { layer: 2, temp: 44 + Math.sin(simStep * 0.14) * 4 + (Math.random() - 0.5) * 0.5 },
    ]);
  }, [simStep]);

  // ── MPC: run ──
  const handleRun = useCallback(async () => {
    if (!scenarioId) return;
    setState({ phase: "running" });
    try {
      const log = await runMPC(scenarioId, nSteps, mode);
      setState({ phase: "playing", log });
      setCurrentStep(0);
    } catch (e) {
      setState({
        phase: "error",
        message: e instanceof Error ? e.message : "MPC 仿真失败",
      });
    }
  }, [scenarioId, nSteps, mode]);

  // ── MPC: playback timer ──
  useEffect(() => {
    if (state.phase !== "playing") return;
    if (playing) {
      const iv = 1000 / speed;
      timerRef.current = setInterval(() => {
        setCurrentStep((prev) => {
          if (prev >= state.log.timesteps.length - 1) {
            setPlaying(false);
            return prev;
          }
          return prev + 1;
        });
      }, iv);
    }
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, [playing, speed, state]);

  // ── Derived values ──
  const totalSteps = state.phase === "playing" ? state.log.timesteps.length : 0;
  const mpcDetails =
    state.phase === "playing"
      ? {
          totalCost: state.log.metrics.totalCost,
          totalEmission: state.log.metrics.totalEmission,
          regretPct: state.log.metrics.regretPct,
          comfortSatisfaction: computeComfort(state.log),
        }
      : undefined;

  // ── Render ──
  return (
    <div className="animate-fade-in-up">
      <h2 className="mb-6 text-lg font-semibold text-foreground">MPC 闭环仿真</h2>

      {/* ThermasimView — always visible standalone simulation */}
      <div className="animate-fade-in-scale">
        <ThermasimView
        outdoorTemp={outdoorTemp}
        isDaytime={isDaytime}
        timestamp={timestamp}
        simMode="2R1C"
        currentStep={simStep}
        totalSteps={Math.max(simStep, 1)}
        supplyTemps={supplyTemps}
        indoorTemps={indoorTemps}
        pipeFlows={pipeFlows}
        storageLayers={storageLayers}
        />
      </div>

      {/* MPCConnectionPanel — nested below ThermasimView */}
      <div className="mt-4">
        <MPCConnectionPanel
          connected={mpcConnected}
          onToggle={() => {
            setMpcConnected((prev) => {
              if (prev) {
                setState({ phase: "idle" });
                setPlaying(false);
              }
              return !prev;
            });
          }}
          mpcDetails={mpcDetails}
          onRunMPC={mpcConnected ? handleRun : undefined}
          playing={playing}
          speed={speed}
          onPlayPause={() => setPlaying((p) => !p)}
          onSpeedChange={setSpeed}
        />
      </div>

      {/* MPC scenario controls — shown when connected and not playing/running */}
      {mpcConnected && state.phase !== "playing" && state.phase !== "running" && (
        <div className="mt-4 rounded-lg border border-border bg-surface/60 p-6">
          <div className="mb-4 flex flex-wrap gap-4">
            <div>
              <label htmlFor="mpc-scenario-select" className="mb-1 block text-sm font-semibold text-muted">场景</label>
              <select
                id="mpc-scenario-select"
                value={scenarioId}
                onChange={(e) => setScenarioId(e.target.value)}
                className="rounded-md border border-border-strong bg-background p-2 text-foreground focus:border-accent focus:outline-none"
              >
                <option value="">-- 选择场景 --</option>
                {scenarios.map((s) => (
                  <option key={s.id} value={s.id}>{s.name} ({s.id})</option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-sm font-semibold text-muted">步数</label>
              <input
                type="number"
                value={nSteps}
                onChange={(e) => setNSteps(Number(e.target.value))}
                min={1}
                max={8760}
                className="w-24 rounded-md border border-border-strong bg-background p-2 text-foreground focus:border-accent focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-sm font-semibold text-muted">模式</label>
              <select
                value={mode}
                onChange={(e) => setMode(e.target.value as "lp" | "nn")}
                className="rounded-md border border-border-strong bg-background p-2 text-foreground focus:border-accent focus:outline-none"
              >
                <option value="lp">LP (精确)</option>
                <option value="nn">NN (加速)</option>
              </select>
            </div>
          </div>
        </div>
      )}

      {/* Running indicator */}
      {state.phase === "running" && (
        <div className="mt-4 rounded-lg border border-accent bg-accent-soft/20 p-4 text-accent">
          正在运行 MPC 闭环仿真...（{nSteps} 步，{mode} 模式）
        </div>
      )}

      {/* MPC playback — MPCSlider + MPCDashboard */}
      {state.phase === "playing" && (
        <div className="mt-4 space-y-4">
          <MPCSlider
            playing={playing}
            speed={speed}
            currentStep={currentStep}
            totalSteps={totalSteps}
            onPlayPause={() => setPlaying((p) => !p)}
            onSpeedChange={setSpeed}
            onStepChange={setCurrentStep}
          />
          <MPCDashboard
            timesteps={state.log.timesteps}
            currentStep={currentStep}
            zoneIds={Object.keys(state.log.timesteps[0]?.indoorTemp || {})}
            sourceIds={Object.keys(state.log.timesteps[0]?.executed || {})}
            storageIds={Object.keys(state.log.timesteps[0]?.soc || {})}
          />
        </div>
      )}

      {/* Error */}
      {state.phase === "error" && (
        <div className="mt-4 error-box">
          {state.message}
          <button
            onClick={() => setState({ phase: "idle" })}
            className="ml-4 text-sm text-accent underline"
          >
            重试
          </button>
        </div>
      )}
    </div>
  );
}
