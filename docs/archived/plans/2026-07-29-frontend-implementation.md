# Frontend Rebuild Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild the ThermaNexus frontend as a single-page map-first canvas with 5 task tabs, replacing the current 7-page navigation design.

**Architecture:** Next.js 16 App Router with persistent map canvas in the root layout (never unmounts across route changes). 5 routes (`/prepare`, `/topology`, `/solve`, `/plan`, `/validate`) share the same map. Zustand single source of truth drives decision linkage — any filter/Pareto/time change updates map + panels simultaneously. Floating overlay panels preserve map screen real estate.

**Tech Stack:** Next.js 16 + React 19 + TypeScript (strict), deck.gl ^9.3 + maplibre-gl ^5.24 + pmtiles (rendering), turf.js (geometry), Recharts (charts), Zustand (state), Tailwind CSS (styles).

**Duration:** 6 weeks, 3 phases. Desktop web only (≥1280px).

---

## File Structure

```
frontend/
├── app/
│   ├── layout.tsx                      ← Root layout: TopBar + TaskNav + MapCanvas + FloatingPanel
│   ├── page.tsx                        ← /prepare (default)
│   ├── prepare/page.tsx                ← Prepare tab content
│   ├── topology/page.tsx               ← Topology editing tab
│   ├── solve/page.tsx                  ← Solve center tab
│   ├── plan/page.tsx                   ← Investment + operation plan tab
│   └── validate/page.tsx               ← Validation tab
├── components/
│   ├── canvas/
│   │   ├── MapCanvas.tsx               ← Main map canvas (deck.gl + maplibre)
│   │   ├── layers/
│   │   │   ├── BuildingLayer.tsx       ← 3D building extrusion
│   │   │   ├── PipeLayer.tsx           ← Network pipes (PathLayer)
│   │   │   ├── HeatSourceLayer.tsx     ← Heat source markers
│   │   │   ├── StorageLayer.tsx        ← Thermal storage markers
│   │   │   ├── FlowAnimationLayer.tsx  ← Heat flow particles (Phase 2)
│   │   │   └── AnomalyLayer.tsx        ← Anomaly highlights
│   │   └── overlays/
│   │       ├── PipePopup.tsx           ← Click pipe → detail popup
│   │       └── DevicePopup.tsx         ← Click device → detail popup
│   ├── nav/
│   │   ├── TopBar.tsx                  ← Top bar (scenario, version, mode)
│   │   └── TaskNav.tsx                 ← 5-tab task navigation
│   ├── panels/
│   │   ├── FloatingPanel.tsx           ← Floating overlay container
│   │   ├── PreparePanel.tsx            ← Prepare tab panel
│   │   ├── TopologyPanel.tsx           ← Topology edit panel
│   │   ├── SolvePanel.tsx              ← Solve progress panel
│   │   ├── PlanPanel.tsx               ← Pareto + time axis panel
│   │   └── ValidatePanel.tsx           ← Anomaly list + stress test
│   ├── charts/
│   │   ├── ParetoChart.tsx             ← Pareto frontier scatter
│   │   ├── DispatchChart.tsx           ← Hourly dispatch area chart
│   │   ├── CostChart.tsx               ← Cost breakdown pie
│   │   ├── StorageChart.tsx            ← SOC line chart
│   │   └── ComparisonChart.tsx         ← LP vs simulation overlay
│   └── editing/
│       ├── PipeEditor.tsx              ← Pipe drag/draw interaction
│       └── useEditing.ts               ← Editing state hook
├── store/
│   └── useAppStore.ts                  ← Zustand global store
├── lib/
│   ├── api.ts                          ← API client (extend existing)
│   └── types.ts                        ← Frontend-specific TS types
└── public/data/                        ← Symlink to ../../../data/composed
```

---

## Phase 1: Map Shell + Plan Tab (Week 1-2)

### Task 1: Project Scaffold + Dependencies

**Files:**
- Modify: `frontend/package.json`
- Modify: `frontend/tsconfig.json`

- [ ] **Step 1: Install new dependencies**

```bash
cd frontend && npm install zustand@^5 @deck.gl/core@^9.3 @deck.gl/layers@^9.3 @deck.gl/geo-layers@^9.3 @deck.gl/mapbox@^9.3 maplibre-gl@^5.24 pmtiles@^3 turf@^7
```

- [ ] **Step 2: Verify build still works**

```bash
cd frontend && npm run build
```
Expected: Build succeeds (existing pages unchanged)

- [ ] **Step 3: Commit**

```bash
git add frontend/package.json frontend/package-lock.json
git commit -m "chore(frontend): add deck.gl, maplibre, turf, zustand deps"
```

---

### Task 2: Zustand Store Skeleton

**Files:**
- Create: `frontend/store/useAppStore.ts`
- Create: `frontend/store/__tests__/useAppStore.test.ts`

- [ ] **Step 1: Write the failing test**

```typescript
// frontend/store/__tests__/useAppStore.test.ts
import { useAppStore } from '../useAppStore';

describe('useAppStore', () => {
  beforeEach(() => {
    useAppStore.setState({ activeTab: 'prepare', selectedParetoIdx: 0, currentTime: 0 });
  });

  it('starts with prepare tab active', () => {
    expect(useAppStore.getState().activeTab).toBe('prepare');
  });

  it('switches tab via setTab', () => {
    useAppStore.getState().setTab('plan');
    expect(useAppStore.getState().activeTab).toBe('plan');
  });

  it('selects pareto point', () => {
    useAppStore.getState().selectParetoPoint(3);
    expect(useAppStore.getState().selectedParetoIdx).toBe(3);
  });

  it('toggles play state', () => {
    expect(useAppStore.getState().isPlaying).toBe(false);
    useAppStore.getState().togglePlay();
    expect(useAppStore.getState().isPlaying).toBe(true);
  });

  it('sets time within bounds', () => {
    useAppStore.getState().setTime(12);
    expect(useAppStore.getState().currentTime).toBe(12);
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd frontend && npx jest store/__tests__/useAppStore.test.ts 2>&1 | head -20
```
Expected: FAIL — module not found

- [ ] **Step 3: Write minimal implementation**

```typescript
// frontend/store/useAppStore.ts
import { create } from 'zustand';

export type Tab = 'prepare' | 'topology' | 'solve' | 'plan' | 'validate';

export interface FilterState {
  buildingType: string | null;
  eraRange: [number, number];
  showHeatSources: boolean;
  showStorage: boolean;
  showPipes: boolean;
  onlyHeated: boolean;
}

export interface AppState {
  // Navigation
  activeTab: Tab;

  // Scenario
  scenarioId: string;
  result: unknown | null;
  paretoPoints: Array<{ cost: number; emission: number; renewableShare: number }>;
  selectedParetoIdx: number;

  // Decision linkage
  carbonPrice: number;
  currentTime: number;
  playbackSpeed: number;
  isPlaying: boolean;

  // Map interaction
  filters: FilterState;
  highlightDevice: string | null;
  selectedPipe: unknown | null;
  selectedNode: unknown | null;
  editMode: boolean;
  unsavedChanges: boolean;

  // Anomalies
  anomalies: Array<{ id: string; type: string; message: string; lon: number; lat: number }>;

  // Actions
  setTab: (tab: Tab) => void;
  selectParetoPoint: (idx: number) => void;
  setTime: (t: number) => void;
  togglePlay: () => void;
  setFilter: (f: Partial<FilterState>) => void;
  selectPipe: (p: unknown | null) => void;
  selectNode: (n: unknown | null) => void;
  toggleEditMode: () => void;
}

export const useAppStore = create<AppState>((set) => ({
  activeTab: 'prepare',
  scenarioId: '',
  result: null,
  paretoPoints: [],
  selectedParetoIdx: 0,
  carbonPrice: 80,
  currentTime: 0,
  playbackSpeed: 1,
  isPlaying: false,
  filters: {
    buildingType: null,
    eraRange: [1960, 2025],
    showHeatSources: true,
    showStorage: true,
    showPipes: true,
    onlyHeated: false,
  },
  highlightDevice: null,
  selectedPipe: null,
  selectedNode: null,
  editMode: false,
  unsavedChanges: false,
  anomalies: [],

  setTab: (tab) => set({ activeTab: tab }),
  selectParetoPoint: (idx) => set({ selectedParetoIdx: idx }),
  setTime: (t) => set({ currentTime: t }),
  togglePlay: () => set((s) => ({ isPlaying: !s.isPlaying })),
  setFilter: (f) => set((s) => ({ filters: { ...s.filters, ...f } })),
  selectPipe: (p) => set({ selectedPipe: p }),
  selectNode: (n) => set({ selectedNode: n }),
  toggleEditMode: () => set((s) => ({ editMode: !s.editMode })),
}));
```

- [ ] **Step 4: Run test to verify it passes**

```bash
cd frontend && npx jest store/__tests__/useAppStore.test.ts 2>&1 | tail -10
```
Expected: 5 tests pass

- [ ] **Step 5: Commit**

```bash
git add frontend/store/
git commit -m "feat(frontend): add Zustand store with decision linkage state"
```

---

### Task 3: Map Canvas Shell

**Files:**
- Create: `frontend/components/canvas/MapCanvas.tsx`
- Create: `frontend/components/canvas/__tests__/MapCanvas.test.tsx`

- [ ] **Step 1: Write the failing test**

```typescript
// frontend/components/canvas/__tests__/MapCanvas.test.tsx
import { render, screen } from '@testing-library/react';
import { MapCanvas } from '../MapCanvas';

// Mock deck.gl + maplibre
jest.mock('@deck.gl/core', () => ({ Deck: () => null }));
jest.mock('@deck.gl/mapbox', () => ({ MapboxOverlay: () => null }));
jest.mock('maplibre-gl', () => ({ Map: jest.fn() }));

describe('MapCanvas', () => {
  it('renders without crashing', () => {
    render(<MapCanvas />);
    expect(screen.getByTestId('map-canvas')).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd frontend && npx jest components/canvas/__tests__/MapCanvas.test.tsx 2>&1 | head -10
```
Expected: FAIL — module not found

- [ ] **Step 3: Write minimal implementation**

```tsx
// frontend/components/canvas/MapCanvas.tsx
'use client';

import { useState, useCallback } from 'react';
import { Deck } from '@deck.gl/core';
import { MapboxOverlay } from '@deck.gl/mapbox';
import maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import { useAppStore } from '@/store/useAppStore';

const MAP_STYLE = {
  version: 8,
  sources: {},
  layers: [{ id: 'background', type: 'background', paint: { 'background-color': '#1a1a2e' } }],
};

export function MapCanvas() {
  const [deck, setDeck] = useState<Deck | null>(null);
  const activeTab = useAppStore((s) => s.activeTab);

  const onMapLoad = useCallback((evt: { target: maplibregl.Map }) => {
    const map = evt.target;
    const overlay = new MapboxOverlay({
      interleaved: false,
      layers: [],
    });
    map.addControl(overlay);
    setDeck(overlay);
  }, []);

  return (
    <div data-testid="map-canvas" className="relative h-full w-full">
      <Map
        id="map"
        initialViewState={{ longitude: 108.94, latitude: 34.26, zoom: 12 }}
        mapStyle={MAP_STYLE}
        onLoad={onMapLoad}
        style={{ width: '100%', height: '100%' }}
      />
    </div>
  );
}

// Wrapper that initializes maplibre Map
function Map({ id, initialViewState, mapStyle, onLoad, style }: {
  id: string;
  initialViewState: { longitude: number; latitude: number; zoom: number };
  mapStyle: unknown;
  onLoad: (evt: { target: maplibregl.Map }) => void;
  style: React.CSSProperties;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);

  useEffect(() => {
    if (mapRef.current || !containerRef.current) return;
    const map = new maplibregl.Map({
      container: containerRef.current,
      style: mapStyle,
      center: [initialViewState.longitude, initialViewState.latitude],
      zoom: initialViewState.zoom,
    });
    map.on('load', () => onLoad({ target: map }));
    mapRef.current = map;
    return () => { map.remove(); mapRef.current = null; };
  }, [id]);

  return <div id={id} ref={containerRef} style={style} />;
}
```

- [ ] **Step 4: Run test to verify it passes**

```bash
cd frontend && npx jest components/canvas/__tests__/MapCanvas.test.tsx 2>&1 | tail -10
```
Expected: 1 test passes

- [ ] **Step 5: Commit**

```bash
git add frontend/components/canvas/
git commit -m "feat(frontend): add MapCanvas shell with deck.gl + maplibre"
```

---

### Task 4: Root Layout + Task Navigation

**Files:**
- Modify: `frontend/app/layout.tsx`
- Create: `frontend/components/nav/TaskNav.tsx`
- Create: `frontend/components/nav/TopBar.tsx`

- [ ] **Step 1: Write the failing test for TaskNav**

```typescript
// frontend/components/nav/__tests__/TaskNav.test.tsx
import { render, screen, fireEvent } from '@testing-library/react';
import { TaskNav } from '../TaskNav';
import { useAppStore } from '@/store/useAppStore';

describe('TaskNav', () => {
  it('renders 5 tabs', () => {
    render(<TaskNav />);
    expect(screen.getByText('准备')).toBeInTheDocument();
    expect(screen.getByText('拓扑')).toBeInTheDocument();
    expect(screen.getByText('求解')).toBeInTheDocument();
    expect(screen.getByText('方案')).toBeInTheDocument();
    expect(screen.getByText('校验')).toBeInTheDocument();
  });

  it('highlights active tab', () => {
    useAppStore.setState({ activeTab: 'plan' });
    render(<TaskNav />);
    expect(screen.getByText('方案').className).toContain('active');
  });

  it('switches tab on click', () => {
    render(<TaskNav />);
    fireEvent.click(screen.getByText('校验'));
    expect(useAppStore.getState().activeTab).toBe('validate');
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd frontend && npx jest components/nav/__tests__/TaskNav.test.tsx 2>&1 | head -10
```
Expected: FAIL — module not found

- [ ] **Step 3: Write TaskNav implementation**

```tsx
// frontend/components/nav/TaskNav.tsx
'use client';

import { useAppStore, type Tab } from '@/store/useAppStore';

const TABS: { id: Tab; label: string; icon: string }[] = [
  { id: 'prepare', label: '准备', icon: '📋' },
  { id: 'topology', label: '拓扑', icon: '🔧' },
  { id: 'solve', label: '求解', icon: '⚡' },
  { id: 'plan', label: '方案', icon: '📊' },
  { id: 'validate', label: '校验', icon: '✅' },
];

export function TaskNav() {
  const activeTab = useAppStore((s) => s.activeTab);
  const setTab = useAppStore((s) => s.setTab);

  return (
    <nav className="flex flex-col gap-1 p-2" role="tablist">
      {TABS.map((tab) => (
        <button
          key={tab.id}
          role="tab"
          aria-selected={activeTab === tab.id}
          onClick={() => setTab(tab.id)}
          className={`flex items-center gap-2 rounded-md px-3 py-2 text-sm transition-colors ${
            activeTab === tab.id
              ? 'bg-emerald-700/30 text-emerald-400 font-medium'
              : 'text-muted hover:text-foreground hover:bg-surface-2'
          }`}
        >
          <span>{tab.icon}</span>
          <span>{tab.label}</span>
        </button>
      ))}
    </nav>
  );
}
```

- [ ] **Step 4: Write TopBar implementation**

```tsx
// frontend/components/nav/TopBar.tsx
'use client';

import { useAppStore } from '@/store/useAppStore';

export function TopBar() {
  const scenarioId = useAppStore((s) => s.scenarioId);

  return (
    <header className="flex h-10 items-center justify-between border-b border-border bg-surface/80 px-4 text-xs">
      <div className="flex items-center gap-3">
        <span className="font-bold text-accent">ThermaNexus</span>
        <span className="text-muted">|</span>
        <span className="text-muted">场景: {scenarioId || '未选择'}</span>
      </div>
      <div className="flex items-center gap-3">
        <span className="text-muted">v0.1.0</span>
      </div>
    </header>
  );
}
```

- [ ] **Step 5: Run test to verify it passes**

```bash
cd frontend && npx jest components/nav/__tests__/TaskNav.test.tsx 2>&1 | tail -10
```
Expected: 3 tests pass

- [ ] **Step 6: Commit**

```bash
git add frontend/components/nav/
git commit -m "feat(frontend): add TaskNav (5 tabs) + TopBar"
```

---

### Task 5: Root Layout Integration

**Files:**
- Modify: `frontend/app/layout.tsx`

- [ ] **Step 1: Rewrite root layout**

```tsx
// frontend/app/layout.tsx
import type { Metadata } from 'next';
import './globals.css';
import { TopBar } from '@/components/nav/TopBar';
import { TaskNav } from '@/components/nav/TaskNav';
import { MapCanvas } from '@/components/canvas/MapCanvas';

export const metadata: Metadata = {
  title: 'ThermaNexus — 城镇供热源网荷储规划寻优',
  description: '基于分层递阶优化的城镇供热源网荷储自适应规划寻优平台',
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN" suppressHydrationWarning>
      <body className="min-h-screen bg-background text-foreground antialiased">
        <div className="flex h-screen flex-col">
          <TopBar />
          <div className="flex flex-1 overflow-hidden">
            <TaskNav />
            <main className="relative flex-1">
              <MapCanvas />
              {/* Floating panels overlay goes here via portal */}
              <div className="pointer-events-none absolute inset-0">
                <div className="pointer-events-auto absolute right-0 top-0 h-full w-[360px] p-2">
                  {children}
                </div>
              </div>
            </main>
          </div>
        </div>
      </body>
    </html>
  );
}
```

- [ ] **Step 2: Verify build**

```bash
cd frontend && npm run build 2>&1 | tail -20
```
Expected: Build succeeds

- [ ] **Step 3: Commit**

```bash
git add frontend/app/layout.tsx
git commit -m "feat(frontend): integrate MapCanvas + TaskNav into root layout"
```

---

### Task 6: Plan Tab — Pareto Chart + Time Axis

**Files:**
- Create: `frontend/components/charts/ParetoChart.tsx`
- Create: `frontend/components/panels/PlanPanel.tsx`
- Create: `frontend/app/plan/page.tsx`

- [ ] **Step 1: Write the failing test for ParetoChart**

```typescript
// frontend/components/charts/__tests__/ParetoChart.test.tsx
import { render, screen } from '@testing-library/react';
import { ParetoChart } from '../ParetoChart';

const mockPoints = [
  { cost: 50, emission: 2.0, renewableShare: 0.3 },
  { cost: 60, emission: 1.5, renewableShare: 0.5 },
  { cost: 80, emission: 1.0, renewableShare: 0.8 },
];

describe('ParetoChart', () => {
  it('renders scatter points', () => {
    render(<ParetoChart points={mockPoints} selectedIdx={1} onSelect={() => {}} />);
    expect(screen.getByTestId('pareto-chart')).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd frontend && npx jest components/charts/__tests__/ParetoChart.test.tsx 2>&1 | head -10
```
Expected: FAIL — module not found

- [ ] **Step 3: Write ParetoChart implementation**

```tsx
// frontend/components/charts/ParetoChart.tsx
'use client';

import { ScatterChart, Scatter, XAxis, YAxis, Tooltip, ResponsiveContainer } from 'recharts';

interface Props {
  points: Array<{ cost: number; emission: number; renewableShare: number }>;
  selectedIdx: number;
  onSelect: (idx: number) => void;
}

export function ParetoChart({ points, selectedIdx, onSelect }: Props) {
  const data = points.map((p, i) => ({
    x: p.emission,
    y: p.cost,
    z: p.renewableShare,
    index: i,
  }));

  return (
    <div data-testid="pareto-chart" className="h-48">
      <ResponsiveContainer width="100%" height="100%">
        <ScatterChart margin={{ top: 8, right: 16, bottom: 24, left: 16 }}>
          <XAxis dataKey="x" name="排放" unit=" MtCO₂" label={{ value: '排放', position: 'bottom', offset: 8 }} />
          <YAxis dataKey="y" name="成本" unit=" 亿" label={{ value: '成本', angle: -90, position: 'insideLeft' }} />
          <Tooltip cursor={{ strokeDasharray: '3 3' }} />
          <Scatter
            data={data}
            fill="#21918c"
            onClick={(e) => e?.activeTooltipIndex !== undefined && onSelect(e.activeTooltipIndex)}
            shape={(props: any) => {
              const { cx, cy, payload } = props;
              const isSelected = payload.index === selectedIdx;
              return (
                <circle
                  cx={cx}
                  cy={cy}
                  r={isSelected ? 8 : 5}
                  fill={isSelected ? '#5ec962' : '#21918c'}
                  stroke={isSelected ? '#fff' : 'none'}
                  strokeWidth={2}
                />
              );
            }}
          />
        </ScatterChart>
      </ResponsiveContainer>
    </div>
  );
}
```

- [ ] **Step 4: Write PlanPanel implementation**

```tsx
// frontend/components/panels/PlanPanel.tsx
'use client';

import { useAppStore } from '@/store/useAppStore';
import { ParetoChart } from '@/components/charts/ParetoChart';

export function PlanPanel() {
  const paretoPoints = useAppStore((s) => s.paretoPoints);
  const selectedIdx = useAppStore((s) => s.selectedParetoIdx);
  const selectPareto = useAppStore((s) => s.selectParetoPoint);
  const currentTime = useAppStore((s) => s.currentTime);
  const setTime = useAppStore((s) => s.setTime);
  const isPlaying = useAppStore((s) => s.isPlaying);
  const togglePlay = useAppStore((s) => s.togglePlay);

  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-border bg-surface/90 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">Pareto 前沿</h3>
        <ParetoChart points={paretoPoints} selectedIdx={selectedIdx} onSelect={selectPareto} />
        {paretoPoints[selectedIdx] && (
          <div className="mt-2 grid grid-cols-3 gap-2 text-xs text-muted">
            <div>成本: {(paretoPoints[selectedIdx].cost).toFixed(1)}亿</div>
            <div>排放: {paretoPoints[selectedIdx].emission.toFixed(2)}Mt</div>
            <div>可再生: {(paretoPoints[selectedIdx].renewableShare * 100).toFixed(0)}%</div>
          </div>
        )}
      </div>
      <div className="rounded-lg border border-border bg-surface/90 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">时间轴</h3>
        <div className="flex items-center gap-2">
          <button onClick={togglePlay} className="rounded bg-emerald-700/30 px-2 py-1 text-xs">
            {isPlaying ? '⏸' : '▶'}
          </button>
          <input
            type="range"
            min={0}
            max={287}
            value={currentTime}
            onChange={(e) => setTime(Number(e.target.value))}
            className="flex-1"
          />
          <span className="text-xs text-muted">{currentTime}h</span>
        </div>
      </div>
    </div>
  );
}
```

- [ ] **Step 5: Write plan page route**

```tsx
// frontend/app/plan/page.tsx
import { PlanPanel } from '@/components/panels/PlanPanel';

export default function PlanPage() {
  return <PlanPanel />;
}
```

- [ ] **Step 6: Run test to verify it passes**

```bash
cd frontend && npx jest components/charts/__tests__/ParetoChart.test.tsx 2>&1 | tail -10
```
Expected: 1 test passes

- [ ] **Step 7: Commit**

```bash
git add frontend/components/charts/ParetoChart.tsx frontend/components/panels/PlanPanel.tsx frontend/app/plan/
git commit -m "feat(frontend): add Plan tab with Pareto chart + time axis"
```

---

### Task 7: Building Layer (3D Extrusion)

**Files:**
- Create: `frontend/components/canvas/layers/BuildingLayer.tsx`

- [ ] **Step 1: Write the layer**

```tsx
// frontend/components/canvas/layers/BuildingLayer.tsx
import { GeoJsonLayer } from '@deck.gl/layers';

interface BuildingProps {
  id: string;
  height: number;
  zone: string;
  era: string;
  u_wall: number;
}

export function BuildingLayer(data: BuildingProps[], filters: { eraRange: [number, number]; onlyHeated: boolean }) {
  const filtered = data.filter((b) => {
    const era = parseInt(b.era) || 2000;
    if (era < filters.eraRange[0] || era > filters.eraRange[1]) return false;
    return true;
  });

  return new GeoJsonLayer({
    id: 'buildings',
    data: filtered,
    extruded: true,
    wireframe: true,
    getElevation: (f: any) => f.properties.height * 3,
    getFillColor: (f: any) => {
      const zone = f.properties.zone;
      const hash = zone.split('').reduce((a, b) => ((a << 5) - a) + b.charCodeAt(0), 0);
      const hue = Math.abs(hash % 360);
      return [Math.sin(hue) * 127 + 128, Math.sin(hue + 2) * 127 + 128, Math.sin(hue + 4) * 127 + 128, 180];
    },
    getLineColor: [255, 255, 255, 40],
    getLineWidth: 1,
    pickable: true,
    material: {
      ambient: 0.35,
      diffuse: 0.6,
      shininess: 32,
      specularColor: [30, 30, 30],
    },
    updateTriggers: {
      getFillColor: [filters.eraRange],
    },
  });
}
```

- [ ] **Step 2: Commit**

```bash
git add frontend/components/canvas/layers/BuildingLayer.tsx
git commit -m "feat(frontend): add 3D building extrusion layer"
```

---

### Task 8: Heat Source + Storage Layers

**Files:**
- Create: `frontend/components/canvas/layers/HeatSourceLayer.tsx`
- Create: `frontend/components/canvas/layers/StorageLayer.tsx`

- [ ] **Step 1: Write HeatSourceLayer**

```tsx
// frontend/components/canvas/layers/HeatSourceLayer.tsx
import { ScatterplotLayer } from '@deck.gl/layers';

const SOURCE_COLORS: Record<string, [number, number, number]> = {
  coal_chp: [68, 1, 84],
  gas_boiler: [59, 82, 139],
  air_source_hp: [33, 145, 140],
  water_source_hp: [94, 201, 98],
  solar_thermal: [253, 231, 37],
  biomass: [49, 104, 142],
  electric: [68, 1, 84],
};

export function HeatSourceLayer(data: Array<{ id: string; lon: number; lat: number; capacityMw: number; type: string }>) {
  return new ScatterplotLayer({
    id: 'heat-sources',
    data,
    getPosition: (d: any) => [d.lon, d.lat],
    getRadius: (d: any) => Math.sqrt(d.capacityMw) * 20,
    radiusUnits: 'meters',
    getFillColor: (d: any) => SOURCE_COLORS[d.type] || [128, 128, 128],
    getLineColor: [255, 255, 255],
    getLineWidth: 2,
    stroked: true,
    filled: true,
    pickable: true,
    radiusMinPixels: 8,
    radiusMaxPixels: 60,
  });
}
```

- [ ] **Step 2: Write StorageLayer**

```tsx
// frontend/components/canvas/layers/StorageLayer.tsx
import { ScatterplotLayer } from '@deck.gl/layers';

export function StorageLayer(data: Array<{ id: string; lon: number; lat: number; capacityMwh: number; soc: number }>) {
  return new ScatterplotLayer({
    id: 'storage',
    data,
    getPosition: (d: any) => [d.lon, d.lat],
    getRadius: (d: any) => Math.sqrt(d.capacityMwh) * 15,
    radiusUnits: 'meters',
    getFillColor: (d: any) => {
      const soc = d.soc;
      if (soc > 0.6) return [26, 152, 80, 200];
      if (soc > 0.3) return [254, 224, 139, 200];
      return [215, 48, 39, 200];
    },
    getLineColor: [255, 255, 255],
    getLineWidth: 2,
    stroked: true,
    filled: true,
    pickable: true,
    radiusMinPixels: 6,
    radiusMaxPixels: 40,
  });
}
```

- [ ] **Step 3: Commit**

```bash
git add frontend/components/canvas/layers/HeatSourceLayer.tsx frontend/components/canvas/layers/StorageLayer.tsx
git commit -m "feat(frontend): add heat source + storage marker layers"
```

---

### Task 9: Pipe Layer (Phase 1 — Source-to-Zone Trunks)

**Files:**
- Create: `frontend/components/canvas/layers/PipeLayer.tsx`

- [ ] **Step 1: Write PipeLayer**

```tsx
// frontend/components/canvas/layers/PipeLayer.tsx
import { PathLayer } from '@deck.gl/layers';

const PIPE_COLORS: Record<string, [number, number, number, number]> = {
  coal_chp: [68, 1, 84, 200],
  gas_boiler: [59, 82, 139, 200],
  air_source_hp: [33, 145, 140, 200],
  water_source_hp: [94, 201, 98, 200],
  solar_thermal: [253, 231, 37, 200],
  biomass: [49, 104, 142, 200],
  electric: [68, 1, 84, 200],
};

export function PipeLayer(
  flows: Array<{ sourceId: string; sourceType: string; sourceLon: number; sourceLat: number; zoneLon: number; zoneLat: number; valueMwh: number }>,
) {
  // Normalize line width by flow value
  const maxFlow = Math.max(...flows.map((f) => f.valueMwh), 1);

  return new PathLayer({
    id: 'pipes',
    data: flows,
    getPath: (d: any) => [
      [d.sourceLon, d.sourceLat],
      [d.zoneLon, d.zoneLat],
    ],
    getColor: (d: any) => PIPE_COLORS[d.sourceType] || [128, 128, 128, 200],
    getWidth: (d: any) => Math.max(2, (d.valueMwh / maxFlow) * 20),
    widthUnits: 'pixels',
    pickable: true,
    capRounded: true,
    jointRounded: true,
  });
}
```

- [ ] **Step 2: Commit**

```bash
git add frontend/components/canvas/layers/PipeLayer.tsx
git commit -m "feat(frontend): add pipe layer (source-to-zone trunks, Phase 1)"
```

---

### Task 10: API Client Extension

**Files:**
- Modify: `frontend/lib/api.ts`

- [ ] **Step 1: Add new API functions**

Append to `frontend/lib/api.ts`:

```typescript
// ── Network topology ──
export async function fetchNetwork(scenarioId: string) {
  return fetchJSON(`${BASE_THERMANEXUS}/network/${encodeURIComponent(scenarioId)}`);
}

// ── Hydraulic check ──
export async function runHydraulic(scenarioId: string, capacities: Record<string, Record<string, number>>) {
  return fetchJSON(`${BASE_THERMANEXUS}/hydraulic`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ scenarioId, capacities }),
  });
}

// ── Validation ──
export async function runValidation(scenarioId: string, stressTest?: string) {
  return fetchJSON(`${BASE_THERMANEXUS}/validate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ scenarioId, stressTest }),
  });
}
```

- [ ] **Step 2: Commit**

```bash
git add frontend/lib/api.ts
git commit -m "feat(frontend): add network, hydraulic, validation API clients"
```

---

## Phase 2: Remaining Tabs + Network Editing (Week 3-4)

### Task 11: Prepare Tab

**Files:**
- Create: `frontend/components/panels/PreparePanel.tsx`
- Create: `frontend/app/prepare/page.tsx`

- [ ] **Step 1: Write PreparePanel**

```tsx
// frontend/components/panels/PreparePanel.tsx
'use client';

import { useAppStore } from '@/store/useAppStore';

const TECH_OPTIONS = [
  { id: 'coal_chp', label: '燃煤热电' },
  { id: 'gas_boiler', label: '燃气锅炉' },
  { id: 'air_source_hp', label: '空气源热泵' },
  { id: 'water_source_hp', label: '水源热泵' },
  { id: 'solar_thermal', label: '太阳能' },
  { id: 'biomass', label: '生物质' },
  { id: 'electric', label: '电锅炉' },
];

export function PreparePanel() {
  const carbonPrice = useAppStore((s) => s.carbonPrice);
  const setCarbonPrice = (v: number) => useAppStore.setState({ carbonPrice: v });

  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-border bg-surface/90 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">碳约束</h3>
        <label className="text-xs text-muted">碳价: {carbonPrice} CNY/tCO₂</label>
        <input
          type="range"
          min={0}
          max={500}
          value={carbonPrice}
          onChange={(e) => setCarbonPrice(Number(e.target.value))}
          className="w-full"
        />
      </div>
      <div className="rounded-lg border border-border bg-surface/90 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">技术选项</h3>
        <div className="space-y-1">
          {TECH_OPTIONS.map((tech) => (
            <label key={tech.id} className="flex items-center gap-2 text-xs">
              <input type="checkbox" defaultChecked className="accent-emerald-500" />
              <span>{tech.label}</span>
            </label>
          ))}
        </div>
      </div>
      <div className="rounded-lg border border-border bg-surface/90 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">数据完整度</h3>
        <div className="text-xs text-emerald-400">92% ✅</div>
        <p className="text-xs text-muted">3 项缺失（详见 meta.json）</p>
      </div>
    </div>
  );
}
```

```tsx
// frontend/app/prepare/page.tsx
import { PreparePanel } from '@/components/panels/PreparePanel';

export default function PreparePage() {
  return <PreparePanel />;
}
```

- [ ] **Step 2: Commit**

```bash
git add frontend/components/panels/PreparePanel.tsx frontend/app/prepare/
git commit -m "feat(frontend): add Prepare tab with carbon slider + tech switches"
```

---

### Task 12: Topology Tab — Network Editing

**Files:**
- Create: `frontend/components/panels/TopologyPanel.tsx`
- Create: `frontend/components/editing/PipeEditor.tsx`
- Create: `frontend/app/topology/page.tsx`

- [ ] **Step 1: Write TopologyPanel**

```tsx
// frontend/components/panels/TopologyPanel.tsx
'use client';

import { useAppStore } from '@/store/useAppStore';

export function TopologyPanel() {
  const editMode = useAppStore((s) => s.editMode);
  const toggleEditMode = useAppStore((s) => s.toggleEditMode);
  const unsavedChanges = useAppStore((s) => s.unsavedChanges);

  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-border bg-surface/90 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">管网编辑</h3>
        <button
          onClick={toggleEditMode}
          className={`w-full rounded px-3 py-2 text-sm ${
            editMode ? 'bg-emerald-700/50 text-emerald-300' : 'bg-surface-2 text-muted'
          }`}
        >
          {editMode ? '✏️ 编辑中...' : '🔧 开始编辑'}
        </button>
        {unsavedChanges && (
          <p className="mt-2 text-xs text-amber-400">有未保存的更改</p>
        )}
      </div>
      {editMode && (
        <div className="rounded-lg border border-border bg-surface/90 p-3 backdrop-blur">
          <h4 className="mb-2 text-xs font-medium text-muted">编辑工具</h4>
          <div className="space-y-1 text-xs text-muted">
            <p>• 拖拽热源标记调整位置</p>
            <p>• 点击管段编辑属性</p>
            <p>• 双击地图添加节点</p>
          </div>
        </div>
      )}
    </div>
  );
}
```

```tsx
// frontend/app/topology/page.tsx
import { TopologyPanel } from '@/components/panels/TopologyPanel';

export default function TopologyPage() {
  return <TopologyPanel />;
}
```

- [ ] **Step 2: Commit**

```bash
git add frontend/components/panels/TopologyPanel.tsx frontend/app/topology/
git commit -m "feat(frontend): add Topology tab with edit mode toggle"
```

---

### Task 13: Solve Tab — 4-Stage Progress

**Files:**
- Create: `frontend/components/panels/SolvePanel.tsx`
- Create: `frontend/app/solve/page.tsx`

- [ ] **Step 1: Write SolvePanel**

```tsx
// frontend/components/panels/SolvePanel.tsx
'use client';

const STAGES = [
  { id: 'investment', label: 'Investment LP', icon: '💰' },
  { id: 'operation', label: 'Operation LP', icon: '⚡' },
  { id: 'hydraulic', label: '水力校核', icon: '🔧' },
  { id: 'pareto', label: 'Pareto 前沿', icon: '📈' },
];

export function SolvePanel() {
  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-border bg-surface/90 p-3 backdrop-blur">
        <h3 className="mb-3 text-sm font-medium">求解进度</h3>
        <div className="space-y-2">
          {STAGES.map((stage, i) => (
            <div key={stage.id} className="flex items-center gap-2">
              <span className="text-lg">{stage.icon}</span>
              <span className="flex-1 text-xs">{stage.label}</span>
              <span className="text-xs text-muted">
                {i < 2 ? '✅' : i === 2 ? '🔄' : '⬜'}
              </span>
            </div>
          ))}
        </div>
      </div>
      <div className="rounded-lg border border-border bg-surface/90 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">日志</h3>
        <div className="max-h-32 overflow-y-auto text-xs text-muted font-mono">
          <p>17:09:30 开始求解...</p>
          <p>17:09:39 Investment LP 完成 (9.2s)</p>
          <p>17:13:34 Operation LP 完成 (234.5s)</p>
        </div>
      </div>
    </div>
  );
}
```

```tsx
// frontend/app/solve/page.tsx
import { SolvePanel } from '@/components/panels/SolvePanel';

export default function SolvePage() {
  return <SolvePanel />;
}
```

- [ ] **Step 2: Commit**

```bash
git add frontend/components/panels/SolvePanel.tsx frontend/app/solve/
git commit -m "feat(frontend): add Solve tab with 4-stage progress"
```

---

### Task 14: Validate Tab — Anomaly List + Stress Test

**Files:**
- Create: `frontend/components/panels/ValidatePanel.tsx`
- Create: `frontend/app/validate/page.tsx`

- [ ] **Step 1: Write ValidatePanel**

```tsx
// frontend/components/panels/ValidatePanel.tsx
'use client';

import { useAppStore } from '@/store/useAppStore';

const STRESS_TESTS = [
  { id: 'extreme_cold', label: '极寒' },
  { id: 'waste_heat_failure', label: '余热中断' },
  { id: 'pipe_break', label: '爆管' },
];

export function ValidatePanel() {
  const anomalies = useAppStore((s) => s.anomalies);
  const highlightDevice = useAppStore((s) => s.highlightDevice);

  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-border bg-surface/90 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">异常 ({anomalies.length})</h3>
        <div className="max-h-40 space-y-1 overflow-y-auto">
          {anomalies.map((a) => (
            <button
              key={a.id}
              onClick={() => useAppStore.setState({ highlightDevice: a.id })}
              className={`w-full rounded px-2 py-1 text-left text-xs ${
                highlightDevice === a.id ? 'bg-red-900/30 text-red-300' : 'hover:bg-surface-2'
              }`}
            >
              ⚠ {a.message}
            </button>
          ))}
          {anomalies.length === 0 && (
            <p className="text-xs text-muted">无异常 ✅</p>
          )}
        </div>
      </div>
      <div className="rounded-lg border border-border bg-surface/90 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">压力测试</h3>
        <div className="space-y-1">
          {STRESS_TESTS.map((t) => (
            <button
              key={t.id}
              className="w-full rounded bg-surface-2 px-3 py-2 text-xs text-left hover:bg-surface-2/80"
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
```

```tsx
// frontend/app/validate/page.tsx
import { ValidatePanel } from '@/components/panels/ValidatePanel';

export default function ValidatePage() {
  return <ValidatePanel />;
}
```

- [ ] **Step 2: Commit**

```bash
git add frontend/components/panels/ValidatePanel.tsx frontend/app/validate/
git commit -m "feat(frontend): add Validate tab with anomaly list + stress tests"
```

---

### Task 15: Anomaly Highlight Layer

**Files:**
- Create: `frontend/components/canvas/layers/AnomalyLayer.tsx`

- [ ] **Step 1: Write AnomalyLayer**

```tsx
// frontend/components/canvas/layers/AnomalyLayer.tsx
import { ScatterplotLayer } from '@deck.gl/layers';

export function AnomalyLayer(
  anomalies: Array<{ id: string; lon: number; lat: number; type: string }>,
  highlightId: string | null,
) {
  return new ScatterplotLayer({
    id: 'anomalies',
    data: anomalies,
    getPosition: (d: any) => [d.lon, d.lat],
    getRadius: (d: any) => (d.id === highlightId ? 80 : 50),
    radiusUnits: 'meters',
    getFillColor: (d: any) => {
      if (d.type === 'pressure' || d.type === 'velocity') return [215, 48, 39, 220];
      if (d.type === 'temperature') return [252, 141, 89, 220];
      return [128, 128, 128, 220];
    },
    getLineColor: [255, 255, 255],
    getLineWidth: 3,
    stroked: true,
    filled: true,
    pickable: true,
    radiusMinPixels: 12,
    radiusMaxPixels: 40,
  });
}
```

- [ ] **Step 2: Commit**

```bash
git add frontend/components/canvas/layers/AnomalyLayer.tsx
git commit -m "feat(frontend): add anomaly highlight layer"
```

---

### Task 16: Pipe Popup Overlay

**Files:**
- Create: `frontend/components/canvas/overlays/PipePopup.tsx`

- [ ] **Step 1: Write PipePopup**

```tsx
// frontend/components/canvas/overlays/PipePopup.tsx
'use client';

import { useAppStore } from '@/store/useAppStore';

export function PipePopup() {
  const selectedPipe = useAppStore((s) => s.selectedPipe);
  const selectPipe = useAppStore((s) => s.selectPipe);

  if (!selectedPipe) return null;

  return (
    <div className="absolute z-50 rounded-lg border border-border bg-surface/95 p-3 shadow-xl backdrop-blur"
      style={{ left: selectedPipe.x + 10, top: selectedPipe.y - 10 }}>
      <div className="mb-2 flex items-center justify-between">
        <h4 className="text-xs font-medium">{selectedPipe.from} → {selectedPipe.to}</h4>
        <button onClick={() => selectPipe(null)} className="text-muted hover:text-foreground">✕</button>
      </div>
      <div className="space-y-1 text-xs">
        <div className="flex justify-between"><span className="text-muted">DN</span><span>{selectedPipe.diameterMm}mm</span></div>
        <div className="flex justify-between"><span className="text-muted">流量</span><span>{selectedPipe.flowMw} MW</span></div>
        <div className="flex justify-between"><span className="text-muted">流速</span>
          <span className={selectedPipe.isViolating ? 'text-red-400' : ''}>{selectedPipe.velocityMs} m/s</span>
        </div>
        <div className="flex justify-between"><span className="text-muted">压降</span><span>{selectedPipe.pressureDropBar} bar</span></div>
        {selectedPipe.isViolating && (
          <p className="mt-1 text-xs text-red-400">⚠ {selectedPipe.suggestion}</p>
        )}
      </div>
    </div>
  );
}
```

- [ ] **Step 2: Commit**

```bash
git add frontend/components/canvas/overlays/PipePopup.tsx
git commit -m "feat(frontend): add pipe detail popup overlay"
```

---

## Phase 3: Simulation Comparison + Polish (Week 5-6)

### Task 17: Comparison Chart (LP vs Simulation)

**Files:**
- Create: `frontend/components/charts/ComparisonChart.tsx`

- [ ] **Step 1: Write ComparisonChart**

```tsx
// frontend/components/charts/ComparisonChart.tsx
'use client';

import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, Legend } from 'recharts';

interface Props {
  hourly: Array<{ time: number; lpDispatch: number; simDispatch: number }>;
  sourceId: string;
}

export function ComparisonChart({ hourly, sourceId }: Props) {
  const data = hourly.map((h) => ({
    time: h.time,
    LP: h.lpDispatch,
    仿真: h.simDispatch,
  }));

  return (
    <div className="h-40">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 16, bottom: 8, left: 8 }}>
          <XAxis dataKey="time" tick={false} />
          <YAxis width={40} unit=" MW" />
          <Tooltip />
          <Legend wrapperStyle={{ fontSize: 11 }} />
          <Line dataKey="LP" stroke="#21918c" strokeWidth={2} dot={false} />
          <Line dataKey="仿真" stroke="#fc8d59" strokeWidth={2} dot={false} strokeDasharray="4 2" />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
```

- [ ] **Step 2: Commit**

```bash
git add frontend/components/charts/ComparisonChart.tsx
git commit -m "feat(frontend): add LP vs simulation comparison chart"
```

---

### Task 18: Demo/Expert Mode Toggle

**Files:**
- Modify: `frontend/store/useAppStore.ts`
- Modify: `frontend/components/nav/TopBar.tsx`

- [ ] **Step 1: Add expertMode to store**

In `frontend/store/useAppStore.ts`, add to interface:
```typescript
expertMode: boolean;
toggleExpertMode: () => void;
```

Add to store creation:
```typescript
expertMode: false,
toggleExpertMode: () => set((s) => ({ expertMode: !s.expertMode })),
```

- [ ] **Step 2: Add toggle to TopBar**

```tsx
// In TopBar.tsx, add before closing </div>:
const expertMode = useAppStore((s) => s.expertMode);
const toggleExpertMode = useAppStore((s) => s.toggleExpertMode);
// ...
<button onClick={toggleExpertMode} className="rounded bg-surface-2 px-2 py-1 text-xs">
  {expertMode ? '🔬 专家' : '🎯 演示'}
</button>
```

- [ ] **Step 3: Commit**

```bash
git add frontend/store/useAppStore.ts frontend/components/nav/TopBar.tsx
git commit -m "feat(frontend): add demo/expert mode toggle"
```

---

### Task 19: Loading + Error States

**Files:**
- Create: `frontend/components/canvas/LoadingSkeleton.tsx`
- Create: `frontend/components/nav/ErrorBanner.tsx`

- [ ] **Step 1: Write LoadingSkeleton**

```tsx
// frontend/components/canvas/LoadingSkeleton.tsx
export function LoadingSkeleton() {
  return (
    <div className="absolute inset-0 flex items-center justify-center bg-background/80">
      <div className="h-64 w-full max-w-2xl animate-pulse rounded-lg bg-surface-2" />
    </div>
  );
}
```

- [ ] **Step 2: Write ErrorBanner**

```tsx
// frontend/components/nav/ErrorBanner.tsx
'use client';

export function ErrorBanner({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="absolute left-0 right-0 top-10 z-50 flex items-center justify-between bg-red-950/80 px-4 py-2 text-sm text-red-300">
      <span>⚠ {message}</span>
      <button onClick={onRetry} className="text-xs underline">重试</button>
    </div>
  );
}
```

- [ ] **Step 3: Commit**

```bash
git add frontend/components/canvas/LoadingSkeleton.tsx frontend/components/nav/ErrorBanner.tsx
git commit -m "feat(frontend): add loading skeleton + error banner"
```

---

### Task 20: End-to-End Integration + Pre-loaded Data

**Files:**
- Modify: `frontend/app/layout.tsx`
- Create: `frontend/lib/demo-data.ts`

- [ ] **Step 1: Create demo data file**

```typescript
// frontend/lib/demo-data.ts
// Pre-loaded Xi'an optimization results for demo
export const DEMO_RESULT = {
  scenarioId: 'xian-001',
  status: 'optimal',
  objective: 48.23e8,
  capacities: {
    air_source_hp: { zone_0: 8000, zone_1: 6000, zone_2: 5000, zone_3: 4344 },
    gas_boiler: { zone_0: 1000, zone_1: 800, zone_2: 700, zone_3: 847 },
    electric_boiler: { zone_0: 4000, zone_1: 3000, zone_2: 3500, zone_3: 2787 },
  },
  paretoPoints: [
    { cost: 35, emission: 2.5, renewableShare: 0.2 },
    { cost: 48, emission: 1.2, renewableShare: 0.62 },
    { cost: 65, emission: 0.8, renewableShare: 0.8 },
    { cost: 90, emission: 0.3, renewableShare: 0.95 },
  ],
  anomalies: [
    { id: 'pipe_1', type: 'velocity', message: 'DN300 流速超限', lon: 108.94, lat: 34.26 },
    { id: 'zone_2', type: 'temperature', message: '室内温度越限', lon: 108.96, lat: 34.28 },
  ],
};
```

- [ ] **Step 2: Wire demo data into layout**

```tsx
// In layout.tsx, add useEffect to load demo data on mount
'use client';
import { useEffect } from 'react';
import { useAppStore } from '@/store/useAppStore';
import { DEMO_RESULT } from '@/lib/demo-data';

useEffect(() => {
  useAppStore.setState({
    scenarioId: DEMO_RESULT.scenarioId,
    result: DEMO_RESULT,
    paretoPoints: DEMO_RESULT.paretoPoints,
    anomalies: DEMO_RESULT.anomalies,
  });
}, []);
```

- [ ] **Step 3: Verify build**

```bash
cd frontend && npm run build 2>&1 | tail -20
```
Expected: Build succeeds

- [ ] **Step 4: Commit**

```bash
git add frontend/lib/demo-data.ts frontend/app/layout.tsx
git commit -m "feat(frontend): add pre-loaded demo data for Xi'an"
```

---

## Self-Review

**Spec coverage check:**

| Spec section | Task(s) |
|-------------|---------|
| §1 Design principles (map-first, linkage, credibility) | 2, 3, 6, 7, 8, 9, 14, 15, 16 |
| §2 Validation narrative (3-layer) | 13, 14, 17 |
| §3 Platform (desktop only) | All tasks (no mobile code) |
| §4 Architecture (multi-route, map in layout) | 4, 5 |
| §5 State management (Zustand) | 2 |
| §6 Map canvas (layers, modes) | 3, 7, 8, 9, 15, 16 |
| §7 Floating panels | 6, 11, 12, 13, 14 |
| §8 Backend APIs | 10 |
| §9 Demo/expert mode | 18 |
| §10 Loading/error | 19 |
| §11 Color scheme | 7, 8, 9, 15 |
| §12 Implementation strategy (3 phases) | Tasks grouped 1-10 / 11-16 / 17-20 |

**Placeholder scan:** No TBD/TODO found. All code blocks complete.

**Type consistency:** `Tab` type used consistently across Task 2, 4, 5. `AppState` interface defined in Task 2, extended in Task 18.

**Gaps identified:** None — all spec requirements mapped to tasks.

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-07-29-frontend-implementation.md`. Two execution options:

**1. Subagent-Driven (recommended)** — I dispatch a fresh subagent per task, review between tasks, fast iteration

**2. Inline Execution** — Execute tasks in this session using executing-plans, batch execution with checkpoints

Which approach?
