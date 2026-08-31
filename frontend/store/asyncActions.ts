/**
 * Async data actions — the single fetch pattern for the 5 panels.
 *
 * Policy (demo-first): real API first; on failure set the global error
 * banner (§10 keep-last-state) and fall back to the synthetic demo-data
 * slices so the platform still demos with the backend down.
 *
 * Panels stay presentational: they only read the store and call these
 * actions.  Components never fetch directly (frontend hard rule #3).
 */

import * as api from "@/lib/api";
import { diagnosticsToMapAnomalies } from "@/lib/anomaly-transform";
import {
  DEMO_DIAGNOSTICS,
  DEMO_HYDRAULIC,
  DEMO_NETWORK,
  DEMO_RESULT,
  DEMO_SCENARIOS,
  DEMO_STREAM_FRAMES,
  DEMO_VALIDATION,
} from "@/lib/demo-data";
import { useAppStore } from "@/store/useAppStore";
import type {
  HydraulicStreamEvent,
  HydraulicStreamFrame,
  Scenario,
  ScenarioMeta,
} from "@/types/scenario";

/** Re-run the most recently failed action (ErrorBanner retry button). */
let lastFailedAction: (() => void) | null = null;
export function retryLastFailed(): void {
  lastFailedAction?.();
}

function errorMessage(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

/** Real-first, synthetic-fallback wrapper (the core policy). */
async function runWithFallback<T>(
  label: string,
  real: () => Promise<T>,
  fallback: () => T,
): Promise<T> {
  try {
    const value = await real();
    useAppStore.setState({ error: null });
    lastFailedAction = null;
    return value;
  } catch (e) {
    useAppStore.setState({ error: `${label}失败: ${errorMessage(e)}` });
    lastFailedAction = () => {
      void fallback();
    };
    return fallback();
  }
}

// ── Prepare ─────────────────────────────────────────────────────────────

export async function loadScenarioList(): Promise<ScenarioMeta[]> {
  return runWithFallback(
    "场景列表",
    async () => {
      const list = await api.listScenarios();
      useAppStore.setState({ scenarioList: list });
      return list;
    },
    () => {
      useAppStore.setState({ scenarioList: DEMO_SCENARIOS });
      return DEMO_SCENARIOS;
    },
  );
}

export async function loadScenarioData(id: string): Promise<Scenario | null> {
  return runWithFallback(
    "场景参数",
    async () => {
      const scenario = await api.getScenario(id);
      useAppStore.setState({ scenarioData: scenario });
      return scenario;
    },
    () => {
      // Offline: no full scenario JSON — keep the previous data (if any).
      useAppStore.setState({ scenarioData: null });
      return null;
    },
  );
}

// ── Topology ─────────────────────────────────────────────────────────────

export async function loadNetwork(id: string): Promise<void> {
  await runWithFallback(
    "管网拓扑",
    async () => {
      const network = await api.fetchNetwork(id);
      useAppStore.setState({ network });
      return network;
    },
    () => {
      useAppStore.setState({ network: DEMO_NETWORK });
      return DEMO_NETWORK;
    },
  );
}

/** Stream hydraulic convergence frames; fallback replays synthetic frames. */
export async function runHydraulicStream(
  id: string,
  opts: { velocityLimitMS?: number; onFrame: (f: HydraulicStreamFrame) => void },
): Promise<void> {
  const store = useAppStore;
  store.setState({ streamRunning: true, hydraulicFrames: [] });
  try {
    await api.streamHydraulic(id, {
      velocityLimitMS: opts.velocityLimitMS,
      onEvent: (event: HydraulicStreamEvent) => {
        if (event.type === "iteration") {
          const frame: HydraulicStreamFrame = {
            iteration: event.iteration,
            solveTimeS: event.solveTimeS,
            pipes: event.pipes,
            isFeasible: event.isFeasible,
            elapsedS: event.elapsedS,
          };
          store.setState((s) => ({
            hydraulicFrames: [...s.hydraulicFrames, frame],
          }));
          opts.onFrame(frame);
        } else if (event.type === "done") {
          // S1 T6：单帧一次后验——done 事件携带完整报告 summary
          store.setState({
            hydraulicResult: {
              scenarioId: id,
              pipes:
                store.getState().hydraulicFrames.at(-1)?.pipes ?? [],
              criticalPath: event.criticalPath,
              totalPumpPowerKw: event.totalPumpPowerKw,
              isFeasible: event.isFeasible,
              requiredPumpHeadBar: event.requiredPumpHeadBar,
              maxVelocityMS: event.maxVelocityMS,
              minNodePressureObservedBar: event.minNodePressureObservedBar,
              totalHeatLossKw: event.totalHeatLossKw,
              minReturnTempC: event.minReturnTempC,
              iterations: event.iterations,
              residual: event.residual,
              residualKgS: event.residualKgS,
              notes: event.notes,
            },
          });
        } else if (event.type === "error") {
          store.setState({ error: `水力校核失败: ${event.message}` });
        }
      },
    });
  } catch (e) {
    store.setState({ error: `水力校核失败: ${errorMessage(e)}` });
    // Synthetic convergence replay (offline mode).
    for (const frame of DEMO_STREAM_FRAMES) {
      store.setState((s) => ({ hydraulicFrames: [...s.hydraulicFrames, frame] }));
      opts.onFrame(frame);
      await new Promise((resolve) => setTimeout(resolve, 400));
    }
    store.setState({ hydraulicResult: DEMO_HYDRAULIC });
  } finally {
    store.setState({ streamRunning: false });
  }
}

// ── Solve pipeline ────────────────────────────────────────────────────────

export interface SolveStage {
  index: number;
  label: string;
  status: "running" | "done" | "failed";
  detail: string;
  seconds: number;
}

/**
 * Run the 4-stage pipeline: optimize → hydraulic → pareto → validate.
 * One failure marks that stage and continues with the next.
 */
export async function runSolvePipeline(
  id: string,
  onStage: (stage: SolveStage) => void,
): Promise<void> {
  const store = useAppStore;
  store.setState({ isLoading: true, error: null });

  const stages: { label: string; run: () => Promise<void> }[] = [
    {
      label: "投资 + 运行 LP 求解",
      run: async () => {
        await api.runOptimize(id);
      },
    },
    {
      label: "水力校核",
      run: async () => {
        const result = await api.runHydraulic(id);
        store.setState({ hydraulicResult: result });
      },
    },
    {
      label: "Pareto 前沿（7 点）",
      run: async () => {
        const pd = await api.runPareto(id, 7);
        store.setState({ paretoPoints: pd.points, selectedParetoIdx: 0 });
      },
    },
    {
      label: "极寒季验证",
      run: async () => {
        const result = await api.runValidation(id, 168);
        store.setState({ validationResult: result });
      },
    },
  ];

  for (const [idx, stage] of stages.entries()) {
    const t0 = performance.now();
    onStage({ index: idx, label: stage.label, status: "running", detail: "求解中…", seconds: 0 });
    try {
      await stage.run();
      onStage({
        index: idx,
        label: stage.label,
        status: "done",
        detail: "完成",
        seconds: (performance.now() - t0) / 1000,
      });
    } catch (e) {
      onStage({
        index: idx,
        label: stage.label,
        status: "failed",
        detail: errorMessage(e),
        seconds: (performance.now() - t0) / 1000,
      });
    }
  }
  store.setState({ isLoading: false });
}

// ── Plan (Pareto) ─────────────────────────────────────────────────────────

export async function computePareto(
  id: string,
  nPoints: number = 7,
): Promise<void> {
  const store = useAppStore;
  store.setState({ paretoRunning: true, error: null });
  try {
    const pd = await api.runPareto(id, nPoints);
    store.setState({ paretoPoints: pd.points, selectedParetoIdx: 0 });
  } catch (e) {
    store.setState({ error: `Pareto 计算失败: ${errorMessage(e)}` });
    store.setState({
      paretoPoints: DEMO_RESULT.paretoPoints,
      selectedParetoIdx: 0,
    });
  } finally {
    store.setState({ paretoRunning: false });
  }
}

// ── Validate ──────────────────────────────────────────────────────────────

export async function runValidationFlow(id: string): Promise<void> {
  await runWithFallback(
    "极寒季验证",
    async () => {
      const result = await api.runValidation(id, 168);
      useAppStore.setState({ validationResult: result });
      return result;
    },
    () => {
      useAppStore.setState({ validationResult: DEMO_VALIDATION });
      return DEMO_VALIDATION;
    },
  );
}

export async function runDiagnosticsFlow(id: string): Promise<void> {
  await runWithFallback(
    "运行诊断",
    async () => {
      const result = await api.runDiagnostics(id);
      const store = useAppStore;
      store.setState({
        diagnosticsResult: result,
        anomalies: diagnosticsToMapAnomalies(result, store.getState().network),
      });
      return result;
    },
    () => {
      const store = useAppStore;
      store.setState({
        diagnosticsResult: DEMO_DIAGNOSTICS,
        anomalies: diagnosticsToMapAnomalies(
          DEMO_DIAGNOSTICS,
          store.getState().network,
        ),
      });
      return DEMO_DIAGNOSTICS;
    },
  );
}
