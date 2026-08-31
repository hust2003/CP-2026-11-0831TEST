import { create } from 'zustand';
import type {
  Anomaly,
  DiagnosticsResponse,
  HydraulicResult,
  HydraulicStreamFrame,
  NetworkResult,
  ParetoPoint,
  Scenario,
  ScenarioMeta,
  ValidationResult,
} from '@/types/scenario';

export type Tab = 'prepare' | 'topology' | 'solve' | 'plan' | 'validate';

export interface PipeInfo {
  id: string;
  from: string;
  to: string;
  diameterMm: number;
  flowMw: number;
  velocityMs: number;
  pressureDropBar: number;
  isViolating: boolean;
  suggestion: string;
  x: number;
  y: number;
}

export interface AppState {
  // Navigation
  activeTab: Tab;

  // Scenario & results
  scenarioId: string | null;
  scenarioList: ScenarioMeta[];
  scenarioData: Scenario | null;

  // City (global map selection)
  cityId: string | null;
  paretoPoints: ParetoPoint[];
  selectedParetoIdx: number;

  // Network / hydraulic (TopologyPanel)
  network: NetworkResult | null;
  hydraulicResult: HydraulicResult | null;
  hydraulicFrames: HydraulicStreamFrame[];
  streamRunning: boolean;

  // Validation / diagnostics (ValidatePanel)
  validationResult: ValidationResult | null;
  diagnosticsResult: DiagnosticsResponse | null;

  // Async flags
  paretoRunning: boolean;

  // Decision linkage
  carbonPrice: number;

  // Filters & selection
  highlightDevice: string | null;
  selectedPipe: PipeInfo | null;

  // Simulation
  anomalies: Anomaly[];

  // Async UI state
  isLoading: boolean;
  error: string | null;

  // Actions
  setTab: (tab: Tab) => void;
  setScenario: (id: string | null) => void;
  setCity: (id: string | null) => void;
  setNetwork: (network: NetworkResult | null) => void;
  setHydraulicResult: (result: HydraulicResult | null) => void;
  setHydraulicFrames: (frames: HydraulicStreamFrame[]) => void;
  setStreamRunning: (running: boolean) => void;
  setValidationResult: (result: ValidationResult | null) => void;
  setDiagnosticsResult: (result: DiagnosticsResponse | null) => void;
  setParetoRunning: (running: boolean) => void;
  selectParetoPoint: (idx: number) => void;
  selectPipe: (info: PipeInfo | null) => void;
  reset: () => void;
}

export const useAppStore = create<AppState>((set) => ({
  // Navigation
  activeTab: 'prepare',

  // Scenario & results
  scenarioId: null,
  scenarioList: [],
  scenarioData: null,
  paretoPoints: [],
  selectedParetoIdx: 0,

  // City (global map selection)
  cityId: null,
  // Network / hydraulic (TopologyPanel)
  network: null,
  hydraulicResult: null,
  hydraulicFrames: [],
  streamRunning: false,

  // Validation / diagnostics (ValidatePanel)
  validationResult: null,
  diagnosticsResult: null,

  // Async flags
  paretoRunning: false,

  // Decision linkage
  carbonPrice: 80,

  // Filters & selection
  highlightDevice: null,
  selectedPipe: null,

  // Simulation
  anomalies: [],

  // Async UI state
  isLoading: false,
  error: null,

  // Actions
  setTab: (tab) => set({ activeTab: tab }),
  setScenario: (id) => set({ scenarioId: id }),
  setCity: (id) => set({ cityId: id }),
  setNetwork: (network) => set({ network }),
  setHydraulicResult: (result) => set({ hydraulicResult: result }),
  setHydraulicFrames: (frames) => set({ hydraulicFrames: frames }),
  setStreamRunning: (running) => set({ streamRunning: running }),
  setValidationResult: (result) => set({ validationResult: result }),
  setDiagnosticsResult: (result) => set({ diagnosticsResult: result }),
  setParetoRunning: (running) => set({ paretoRunning: running }),
  selectParetoPoint: (idx) => set({ selectedParetoIdx: idx }),
  selectPipe: (id) => set({ selectedPipe: id }),
  reset: () =>
    set({
      activeTab: 'prepare',
      scenarioId: null,
      scenarioList: [],
      scenarioData: null,
      paretoPoints: [],
      selectedParetoIdx: 0,
      network: null,
      hydraulicResult: null,
      hydraulicFrames: [],
      streamRunning: false,
      validationResult: null,
      diagnosticsResult: null,
      paretoRunning: false,
      carbonPrice: 80,
      highlightDevice: null,
      selectedPipe: null,
      anomalies: [],
      isLoading: false,
      error: null,
    }),
}));
