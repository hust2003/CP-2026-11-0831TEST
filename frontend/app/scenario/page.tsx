"use client";

import { useState, useEffect, useCallback, Suspense } from "react";
import { useSearchParams } from "next/navigation";
import type { Scenario, ScenarioMeta, ZoneConfig } from "@/types/scenario";
import { useAppStore } from "@/store/useAppStore";
import {
  listScenarios, getScenario, createScenario,
  updateScenario, deleteScenario,
} from "@/lib/api";

// ── State machine ──
type PageState =
  | { phase: "loading" }
  | { phase: "error"; message: string }
  | { phase: "list"; scenarios: ScenarioMeta[] }
  | { phase: "editor"; scenario: Scenario; isNew: boolean };

// ── Section tab definition ──
const SECTION_TABS = ["meta", "spatial", "temporal", "economic", "technologies", "JSON"] as const;
type SectionTab = (typeof SECTION_TABS)[number];

// ═══════════════════════════════════════════════════════════
//  Sub-components
// ═══════════════════════════════════════════════════════════

function MetaSection({
  meta, onChange,
}: {
  meta: ScenarioMeta;
  onChange: (m: ScenarioMeta) => void;
}) {
  const [tagInput, setTagInput] = useState("");
  return (
    <div className="space-y-3">
      <div>
        <label htmlFor="meta-name" className="block text-xs text-muted mb-1">名称</label>
        <input
          id="meta-name"
          type="text"
          value={meta.name}
          onChange={(e) => onChange({ ...meta, name: e.target.value })}
          className="w-full rounded-md border border-border-strong bg-background p-2 text-sm text-foreground focus:border-accent focus:outline-none"
        />
      </div>
      <div>
        <label htmlFor="meta-description" className="block text-xs text-muted mb-1">描述</label>
        <textarea
          id="meta-description"
          value={meta.description}
          onChange={(e) => onChange({ ...meta, description: e.target.value })}
          rows={2}
          className="w-full rounded-md border border-border-strong bg-background p-2 text-sm text-foreground focus:border-accent focus:outline-none"
        />
      </div>
      <div>
        <label htmlFor="meta-tag-input" className="block text-xs text-muted mb-1">标签</label>
        <div className="flex flex-wrap gap-1 mb-2">
          {meta.tags.map((t, i) => (
            <span key={t} className="inline-flex items-center gap-1 rounded bg-surface-2 px-2 py-0.5 text-xs text-muted">
              {t}
              <button
                type="button"
                onClick={() => onChange({ ...meta, tags: meta.tags.filter((_, j) => j !== i) })}
                className="text-muted hover:text-red-400"
              >
                ×
              </button>
            </span>
          ))}
        </div>
        <div className="flex gap-2">
          <input
            id="meta-tag-input"
            type="text"
            value={tagInput}
            onChange={(e) => setTagInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && tagInput.trim()) {
                e.preventDefault();
                onChange({ ...meta, tags: [...meta.tags, tagInput.trim()] });
                setTagInput("");
              }
            }}
            placeholder="输入标签后回车"
            className="flex-1 rounded-md border border-border-strong bg-background p-1.5 text-xs text-foreground focus:border-accent focus:outline-none"
          />
        </div>
      </div>
      <div>
        <label htmlFor="meta-preset" className="block text-xs text-muted mb-1">预设</label>
        <select
          id="meta-preset"
          value={meta.basePreset}
          onChange={(e) => onChange({ ...meta, basePreset: e.target.value })}
          className="w-full rounded-md border border-border-strong bg-background p-2 text-sm text-foreground focus:border-accent focus:outline-none"
        >
          <option value="default">default (北方大城市改造)</option>
          <option value="small_city_clean">small_city_clean (北方小城清洁化)</option>
          <option value="southern_new_build">southern_new_build (南方新建)</option>
        </select>
      </div>
    </div>
  );
}

function SpatialSection({
  spatial, onChange,
}: {
  spatial: Scenario["spatial"];
  onChange: (s: Scenario["spatial"]) => void;
}) {
  const addZone = () => {
    const newZone: ZoneConfig = {
      id: `zone_${String.fromCharCode(97 + spatial.zones.length)}`,
      name: `新区 ${spatial.zones.length + 1}`,
      buildingArchetypes: [],
      siting: {
        solarMaxMw: 0, waterSourceAvailable: false, wasteHeatMaxMw: 0,
        aquiferAvailable: false, boreholeAvailable: false,
      },
      existingSources: {},
    };
    onChange({ ...spatial, zones: [...spatial.zones, newZone] });
  };

  const addArchetype = (zoneIdx: number) => {
    const zones = [...spatial.zones];
    const zone = zones[zoneIdx];
    if (!zone) return;
    zone.buildingArchetypes = [
      ...zone.buildingArchetypes,
      { type: "residential_heavy", count: 100, totalFloorAreaM2: 5000000 },
    ];
    onChange({ ...spatial, zones });
  };

  const removeArchetype = (zoneIdx: number, archIdx: number) => {
    const zones = [...spatial.zones];
    const zone = zones[zoneIdx];
    if (!zone) return;
    zone.buildingArchetypes = zone.buildingArchetypes.filter((_, j) => j !== archIdx);
    onChange({ ...spatial, zones });
  };

  const addPipe = () => {
    const pipes = [...spatial.network.pipes];
    pipes.push({
      fromZone: spatial.zones[0]?.id ?? "",
      toZone: spatial.zones[1]?.id ?? "",
      lengthM: 1000, diameterMm: 400, isExisting: false,
    });
    onChange({ ...spatial, network: { ...spatial.network, pipes } });
  };

  const removeZone = (zoneIdx: number) => {
    const zones = spatial.zones.filter((_, j) => j !== zoneIdx);
    onChange({ ...spatial, zones });
  };

  const removePipe = (pipeIdx: number) => {
    const pipes = spatial.network.pipes.filter((_, j) => j !== pipeIdx);
    onChange({ ...spatial, network: { ...spatial.network, pipes } });
  };

  return (
    <div className="space-y-4">
      <div>
        <div className="flex items-center justify-between mb-2">
          <label className="text-xs font-semibold text-muted">区域 ({spatial.zones.length})</label>
          <button type="button" onClick={addZone} className="text-xs text-accent hover:underline">+ 添加区域</button>
        </div>
        {spatial.zones.length === 0 && (
          <p className="text-xs text-muted">暂无区域。点击"+ 添加区域"创建。</p>
        )}
        {spatial.zones.map((z, zi) => (
          <details key={z.id} className="mb-2 rounded-md border border-border bg-background/50">
            <summary className="cursor-pointer p-3 text-sm font-medium text-foreground">
              {z.id} — {z.name}
              <button
                type="button"
                onClick={(e) => { e.preventDefault(); removeZone(zi); }}
                className="ml-2 text-xs text-red-400 hover:underline"
              >
                删除
              </button>
            </summary>
            <div className="px-3 pb-3 space-y-2">
              <input
                type="text"
                value={z.name}
                onChange={(e) => {
                  const zones = [...spatial.zones];
                  zones[zi] = { ...z, name: e.target.value };
                  onChange({ ...spatial, zones });
                }}
                className="w-full rounded border border-border-strong bg-background p-1.5 text-xs text-foreground"
                placeholder="区域名称"
              />
              <div className="text-xs text-muted">建筑原型:</div>
              {(z.buildingArchetypes ?? []).map((a, ai) => (
                <div key={ai} className="flex gap-2 items-center flex-wrap">
                  <select
                    value={a.type}
                    onChange={(e) => {
                      const zones = [...spatial.zones];
                      const zone = zones[zi];
                      if (!zone) return;
                      zone.buildingArchetypes[ai] = { ...a, type: e.target.value };
                      onChange({ ...spatial, zones });
                    }}
                    className="rounded border border-border-strong bg-background p-1 text-xs text-foreground"
                  >
                    <option value="residential_heavy">住宅 (重型)</option>
                    <option value="residential_light">住宅 (轻型)</option>
                    <option value="commercial">商业/办公</option>
                    <option value="industrial">工业</option>
                    <option value="southern_commercial">南方商业</option>
                    <option value="southern_residential">南方住宅</option>
                  </select>
                  <input
                    type="number"
                    value={a.count}
                    onChange={(e) => {
                      const zones = [...spatial.zones];
                      const zone = zones[zi];
                      if (!zone) return;
                      zone.buildingArchetypes[ai] = { ...a, count: Number(e.target.value) };
                      onChange({ ...spatial, zones });
                    }}
                    className="w-16 rounded border border-border-strong bg-background p-1 text-xs text-foreground"
                    placeholder="栋"
                  />
                  <span className="text-xs text-muted">栋</span>
                  <input
                    type="number"
                    value={a.totalFloorAreaM2}
                    onChange={(e) => {
                      const zones = [...spatial.zones];
                      const zone = zones[zi];
                      if (!zone) return;
                      zone.buildingArchetypes[ai] = { ...a, totalFloorAreaM2: Number(e.target.value) };
                      onChange({ ...spatial, zones });
                    }}
                    className="w-24 rounded border border-border-strong bg-background p-1 text-xs text-foreground"
                    placeholder="面积 m²"
                  />
                  <span className="text-xs text-muted">m²</span>
                  <button
                    type="button"
                    onClick={() => removeArchetype(zi, ai)}
                    className="text-xs text-red-400 hover:underline"
                  >
                    删除
                  </button>
                </div>
              ))}
              <button type="button" onClick={() => addArchetype(zi)} className="text-xs text-accent hover:underline">
                + 添加建筑原型
              </button>
            </div>
          </details>
        ))}
      </div>

      <div>
        <div className="flex items-center justify-between mb-2">
          <label className="text-xs font-semibold text-muted">管段 ({spatial.network.pipes.length})</label>
          <button type="button" onClick={addPipe} className="text-xs text-accent hover:underline">+ 添加管段</button>
        </div>
        {spatial.network.pipes.length === 0 && (
          <p className="text-xs text-muted">暂无管段。</p>
        )}
        {spatial.network.pipes.map((p, pi) => (
          <div key={pi} className="mb-1 flex gap-2 items-center flex-wrap">
            <select
              value={p.fromZone}
              onChange={(e) => {
                const pipes = [...spatial.network.pipes];
                pipes[pi] = { ...p, fromZone: e.target.value };
                onChange({ ...spatial, network: { ...spatial.network, pipes } });
              }}
              className="rounded border border-border-strong bg-background p-1 text-xs text-foreground"
            >
              {spatial.zones.map((z) => (
                <option key={z.id} value={z.id}>{z.id}</option>
              ))}
            </select>
            <span className="text-xs text-muted">→</span>
            <select
              value={p.toZone}
              onChange={(e) => {
                const pipes = [...spatial.network.pipes];
                pipes[pi] = { ...p, toZone: e.target.value };
                onChange({ ...spatial, network: { ...spatial.network, pipes } });
              }}
              className="rounded border border-border-strong bg-background p-1 text-xs text-foreground"
            >
              {spatial.zones.map((z) => (
                <option key={z.id} value={z.id}>{z.id}</option>
              ))}
            </select>
            <input
              type="number"
              value={p.lengthM}
              onChange={(e) => {
                const pipes = [...spatial.network.pipes];
                pipes[pi] = { ...p, lengthM: Number(e.target.value) };
                onChange({ ...spatial, network: { ...spatial.network, pipes } });
              }}
              className="w-20 rounded border border-border-strong bg-background p-1 text-xs text-foreground"
              placeholder="长度m"
            />
            <select
              value={p.diameterMm}
              onChange={(e) => {
                const pipes = [...spatial.network.pipes];
                pipes[pi] = { ...p, diameterMm: Number(e.target.value) };
                onChange({ ...spatial, network: { ...spatial.network, pipes } });
              }}
              className="rounded border border-border-strong bg-background p-1 text-xs text-foreground"
            >
              {[200, 250, 300, 350, 400, 500, 600, 700, 800, 1000, 1200].map((d) => (
                <option key={d} value={d}>DN{d}</option>
              ))}
            </select>
            <label className="flex items-center gap-1 text-xs text-muted">
              <input
                type="checkbox"
                checked={p.isExisting}
                onChange={(e) => {
                  const pipes = [...spatial.network.pipes];
                  pipes[pi] = { ...p, isExisting: e.target.checked };
                  onChange({ ...spatial, network: { ...spatial.network, pipes } });
                }}
                className="accent-amber-500"
              />
              既有
            </label>
            <button
              type="button"
              onClick={() => removePipe(pi)}
              className="text-xs text-red-400 hover:underline"
            >
              删除
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}

function TemporalSection({
  temporal, onChange,
}: {
  temporal: Scenario["temporal"];
  onChange: (t: Scenario["temporal"]) => void;
}) {
  return (
    <div className="grid grid-cols-2 gap-3">
      <div>
        <label className="block text-xs text-muted mb-1">采暖季开始</label>
        <input
          type="text"
          value={temporal.heatingSeason.start}
          onChange={(e) => onChange({
            ...temporal,
            heatingSeason: { ...temporal.heatingSeason, start: e.target.value },
          })}
          className="w-full rounded-md border border-border-strong bg-background p-2 text-sm text-foreground focus:border-accent focus:outline-none"
          placeholder="MM-DD"
        />
      </div>
      <div>
        <label className="block text-xs text-muted mb-1">采暖季结束</label>
        <input
          type="text"
          value={temporal.heatingSeason.end}
          onChange={(e) => onChange({
            ...temporal,
            heatingSeason: { ...temporal.heatingSeason, end: e.target.value },
          })}
          className="w-full rounded-md border border-border-strong bg-background p-2 text-sm text-foreground focus:border-accent focus:outline-none"
          placeholder="MM-DD"
        />
      </div>
      <div>
        <label className="block text-xs text-muted mb-1">时间步长 (h)</label>
        <input
          type="number"
          value={temporal.timeResolutionH}
          onChange={(e) => onChange({ ...temporal, timeResolutionH: Number(e.target.value) })}
          className="w-full rounded-md border border-border-strong bg-background p-2 text-sm text-foreground focus:border-accent focus:outline-none"
        />
      </div>
      <div>
        <label className="block text-xs text-muted mb-1">典型日数</label>
        <input
          type="number"
          value={temporal.nTypicalDays}
          onChange={(e) => onChange({ ...temporal, nTypicalDays: Number(e.target.value) })}
          className="w-full rounded-md border border-border-strong bg-background p-2 text-sm text-foreground focus:border-accent focus:outline-none"
        />
      </div>
    </div>
  );
}

function EconomicSection({
  economic, onChange,
}: {
  economic: Scenario["economic"];
  onChange: (e: Scenario["economic"]) => void;
}) {
  return (
    <div className="grid grid-cols-2 gap-3">
      <div>
        <label className="block text-xs text-muted mb-1">折现率 (%)</label>
        <input
          type="number"
          value={economic.discountRate * 100}
          onChange={(e) => onChange({ ...economic, discountRate: Number(e.target.value) / 100 })}
          className="w-full rounded-md border border-border-strong bg-background p-2 text-sm text-foreground focus:border-accent focus:outline-none"
          step="0.1"
        />
      </div>
      <div>
        <label className="block text-xs text-muted mb-1">电价 (CNY/MWh)</label>
        <input
          type="number"
          value={economic.electricityPriceCNYPerMWh}
          onChange={(e) => onChange({ ...economic, electricityPriceCNYPerMWh: Number(e.target.value) })}
          className="w-full rounded-md border border-border-strong bg-background p-2 text-sm text-foreground focus:border-accent focus:outline-none"
        />
      </div>
      <div>
        <label className="block text-xs text-muted mb-1">天然气 (CNY/MWh)</label>
        <input
          type="number"
          value={economic.fuelPrices.naturalGasCNYPerMWh}
          onChange={(e) => onChange({
            ...economic,
            fuelPrices: { ...economic.fuelPrices, naturalGasCNYPerMWh: Number(e.target.value) },
          })}
          className="w-full rounded-md border border-border-strong bg-background p-2 text-sm text-foreground focus:border-accent focus:outline-none"
        />
      </div>
      <div>
        <label className="block text-xs text-muted mb-1">生物质 (CNY/MWh)</label>
        <input
          type="number"
          value={economic.fuelPrices.biomassCNYPerMWh}
          onChange={(e) => onChange({
            ...economic,
            fuelPrices: { ...economic.fuelPrices, biomassCNYPerMWh: Number(e.target.value) },
          })}
          className="w-full rounded-md border border-border-strong bg-background p-2 text-sm text-foreground focus:border-accent focus:outline-none"
        />
      </div>
      <div>
        <label className="block text-xs text-muted mb-1">煤 (CNY/MWh)</label>
        <input
          type="number"
          value={economic.fuelPrices.coalCNYPerMWh}
          onChange={(e) => onChange({
            ...economic,
            fuelPrices: { ...economic.fuelPrices, coalCNYPerMWh: Number(e.target.value) },
          })}
          className="w-full rounded-md border border-border-strong bg-background p-2 text-sm text-foreground focus:border-accent focus:outline-none"
        />
      </div>
      <div>
        <label className="block text-xs text-muted mb-1">碳价 (CNY/tCO₂)</label>
        <input
          type="number"
          value={economic.carbonPriceCNYPerTCO2}
          onChange={(e) => onChange({ ...economic, carbonPriceCNYPerTCO2: Number(e.target.value) })}
          className="w-full rounded-md border border-border-strong bg-background p-2 text-sm text-foreground focus:border-accent focus:outline-none"
        />
      </div>
    </div>
  );
}

function TechnologiesSection({
  technologies, onChange,
}: {
  technologies: Scenario["technologies"];
  onChange: (t: Scenario["technologies"]) => void;
}) {
  const SOURCES = [
    "coal_chp", "gas_boiler", "air_source_hp", "water_source_hp",
    "solar_thermal", "industrial_waste_heat", "biomass_boiler", "electric_boiler",
  ];
  const STORAGES = ["water_tank", "pit_storage", "borehole", "aquifer", "thermochemical"];

  const toggleSource = (key: string) => {
    const sources = { ...technologies.sources };
    if (sources[key]) {
      delete sources[key];
    } else {
      sources[key] = { enabled: true, isExisting: false, overrides: {} };
    }
    onChange({ ...technologies, sources });
  };

  const toggleStorage = (key: string) => {
    const storage = { ...technologies.storage };
    if (storage[key]) {
      delete storage[key];
    } else {
      storage[key] = { enabled: true, isExisting: false, overrides: {} };
    }
    onChange({ ...technologies, storage });
  };

  return (
    <div className="space-y-4">
      <div>
        <label className="block text-xs font-semibold text-muted mb-2">热源</label>
        <div className="grid grid-cols-2 gap-2">
          {SOURCES.map((s) => (
            <label key={s} className="flex items-center gap-2 text-sm text-muted">
              <input
                type="checkbox"
                checked={s in technologies.sources}
                onChange={() => toggleSource(s)}
                className="accent-amber-500"
              />
              {s}
            </label>
          ))}
        </div>
      </div>
      <div>
        <label className="block text-xs font-semibold text-muted mb-2">储热</label>
        <div className="grid grid-cols-2 gap-2">
          {STORAGES.map((s) => (
            <label key={s} className="flex items-center gap-2 text-sm text-muted">
              <input
                type="checkbox"
                checked={s in technologies.storage}
                onChange={() => toggleStorage(s)}
                className="accent-amber-500"
              />
              {s}
            </label>
          ))}
        </div>
      </div>
    </div>
  );
}

// ═══════════════════════════════════════════════════════════
//  Page component
// ═══════════════════════════════════════════════════════════

export default function ScenarioPage() {
  return (
    <Suspense fallback={<p className="text-muted">加载中...</p>}>
      <ScenarioPageInner />
    </Suspense>
  );
}

function ScenarioPageInner() {
  const [state, setState] = useState<PageState>({ phase: "loading" });
  const [activeTab, setActiveTab] = useState<SectionTab>("meta");
  const searchParams = useSearchParams();

  const loadList = useCallback(async () => {
    setState({ phase: "loading" });
    try {
      const scenarios = await listScenarios();
      setState({ phase: "list", scenarios });
    } catch (e) {
      setState({ phase: "error", message: e instanceof Error ? e.message : "加载失败" });
    }
  }, []);

  const setGlobalScenario = useAppStore((s) => s.setScenario);

  // 入口：?new=true → 新建编辑器，?id=xxx → 编辑指定场景（同步全局选择）
  useEffect(() => {
    const newParam = searchParams.get("new");
    const idParam = searchParams.get("id");
    if (newParam === "true") {
      handleCreate();
    } else if (idParam) {
      setGlobalScenario(idParam);
      handleEdit(idParam);
    } else {
      loadList();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleCreate = () => {
    const template: Scenario = {
      meta: {
        id: `scenario-${Date.now()}`,
        name: "新场景",
        description: "",
        basePreset: "",
        created: new Date().toISOString().slice(0, 10),
        tags: [],
        cityType: "retrofit",
      },
      spatial: {
        zones: [],
        network: {
          pipes: [],
          pumpMaxHeadM: 50,
          pumpEfficiency: 0.72,
          pipeReplacementCostCnyPerM: null,
          pipeLifetimeYears: 30,
        },
        heatSourceSites: [],
      },
      temporal: {
        heatingSeason: { start: "11-15", end: "03-01" },
        timeResolutionH: 1,
        nTypicalDays: 12,
      },
      comfort: { TMin: 18, TMax: 22 },
      economic: {
        discountRate: 0.05,
        fuelPrices: {
          naturalGasCNYPerMWh: 200,
          biomassCNYPerMWh: 180,
          coalCNYPerMWh: 120,
        },
        electricityPriceCNYPerMWh: 600,
        gridEmissionFactorTCO2PerMWh: 0.6,
        electricityPriceProfile: null,
        carbonPriceCNYPerTCO2: 0,
        peakShavingCompensationCNYPerMWh: 0,
        curtailmentWindows: null,
        curtailmentPriceCNYPerMWh: null,
      },
      networkParams: {
        supplyTempC: 75,
        returnTempC: 45,
        groundTempC: 10,
        heatLossCoefficientWPerMKDefault: 0.6,
      },
      technologies: { sources: {}, storage: {} },
      optimization: {
        pareto: false,
        paretoPoints: 10,
        solverTimeoutS: 600,
        dispatchVariationPenalty: 0,
        uptimeSlackPenaltyCnyPerMWh: 1000,
        hydraulicPenaltyBaseCny: 10000,
      },
      demandSource: "physics",
      substations: [],
      reuseScoring: {
        spatialWeight: null,
        temporalWeight: null,
        temperatureWeight: null,
        economicWeight: null,
      },
    };
    setState({ phase: "editor", scenario: template, isNew: true });
    setActiveTab("meta");
  };

  const handleEdit = async (id: string) => {
    try {
      const scenario = await getScenario(id);
      setState({ phase: "editor", scenario, isNew: false });
      setActiveTab("meta");
    } catch (e) {
      setState({
        phase: "error",
        message: e instanceof Error ? e.message : "加载场景失败",
      });
    }
  };

  const handleSave = async (scenario: Scenario, isNew: boolean) => {
    try {
      if (isNew) await createScenario(scenario);
      else await updateScenario(scenario.meta.id, scenario);
      await loadList();
    } catch (e) {
      setState({
        phase: "error",
        message: e instanceof Error ? e.message : "保存失败",
      });
    }
  };

  const handleDelete = async (id: string) => {
    if (!confirm(`确定删除场景 "${id}"？`)) return;
    try {
      await deleteScenario(id);
      await loadList();
    } catch (e) {
      setState({
        phase: "error",
        message: e instanceof Error ? e.message : "删除失败",
      });
    }
  };

  const handleJSONUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        const scenario = JSON.parse(reader.result as string) as Scenario;
        await createScenario(scenario);
        await loadList();
      } catch (err) {
        setState({
          phase: "error",
          message: err instanceof Error ? err.message : "JSON 解析失败",
        });
      }
    };
    reader.readAsText(file);
  };

  // ── Loading ──
  if (state.phase === "loading") {
    return <p className="text-muted">加载中...</p>;
  }

  // ── Error ──
  if (state.phase === "error") {
    return (
      <div>
        <div className="error-box">
          {state.message}
        </div>
        <button onClick={loadList} className="mt-4 text-accent hover:underline">
          重试
        </button>
      </div>
    );
  }

  // ── List ──
  if (state.phase === "list") {
    return (
      <div>
        <div className="mb-6 flex items-center justify-between">
          <h2 className="text-lg font-semibold text-foreground">场景列表</h2>
          <div className="flex gap-3">
            <label className="cursor-pointer rounded-md bg-surface-hover px-4 py-2 text-sm text-foreground hover:bg-surface-hover transition-colors">
              上传 JSON
              <input type="file" accept=".json" onChange={handleJSONUpload} className="hidden" />
            </label>
            <button
              onClick={handleCreate}
              className="rounded-md bg-accent px-4 py-2 text-sm text-on-accent hover:bg-accent transition-colors"
            >
              新建场景
            </button>
          </div>
        </div>

        {state.scenarios.length === 0 ? (
          <p className="text-muted">暂无场景。点击"新建场景"或上传 JSON 文件。</p>
        ) : (
          <div className="space-y-3">
            {state.scenarios.map((s) => (
              <div
                key={s.id}
                className="flex items-center justify-between rounded-lg border border-border bg-surface/60 p-4 transition-colors hover:border-border-strong"
              >
                <div>
                  <h3 className="font-semibold text-foreground">{s.name}</h3>
                  <p className="text-sm text-muted">
                    {s.id} · {s.description}
                  </p>
                  <div className="mt-1 flex gap-2">
                    {s.tags.map((t) => (
                      <span key={t} className="rounded bg-surface-2 px-2 py-0.5 text-xs text-muted">
                        {t}
                      </span>
                    ))}
                  </div>
                </div>
                <div className="flex gap-2">
                  <button
                    onClick={() => handleEdit(s.id)}
                    className="text-accent hover:underline text-sm"
                  >
                    编辑
                  </button>
                  <button
                    onClick={() => handleDelete(s.id)}
                    className="text-red-400 hover:underline text-sm"
                  >
                    删除
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }

  // ── Editor ──
  if (state.phase === "editor") {
    const { scenario, isNew } = state;
    return (
      <div>
        <h2 className="mb-6 text-lg font-semibold text-foreground">
          {isNew ? "新建场景" : `编辑：${scenario.meta.name}`}
        </h2>

        {/* Section tabs */}
        <div className="mb-4 flex gap-1 border-b border-border">
          {SECTION_TABS.map((tab) => (
            <button
              key={tab}
              type="button"
              onClick={() => setActiveTab(tab)}
              className={`px-4 py-2 text-sm font-medium transition-colors ${
                activeTab === tab
                  ? "border-b-2 border-accent text-accent"
                  : "text-muted hover:text-muted"
              }`}
            >
              {tab === "JSON" ? "JSON 原文" : tab}
            </button>
          ))}
        </div>

        {/* Section content */}
        <div className="rounded-lg border border-border bg-surface/60 p-6">
          {activeTab === "meta" && (
            <MetaSection
              meta={scenario.meta}
              onChange={(meta) => setState({
                phase: "editor", scenario: { ...scenario, meta }, isNew,
              })}
            />
          )}
          {activeTab === "spatial" && (
            <SpatialSection
              spatial={scenario.spatial}
              onChange={(spatial) => setState({
                phase: "editor", scenario: { ...scenario, spatial }, isNew,
              })}
            />
          )}
          {activeTab === "temporal" && (
            <TemporalSection
              temporal={scenario.temporal}
              onChange={(temporal) => setState({
                phase: "editor", scenario: { ...scenario, temporal }, isNew,
              })}
            />
          )}
          {activeTab === "economic" && (
            <EconomicSection
              economic={scenario.economic}
              onChange={(economic) => setState({
                phase: "editor", scenario: { ...scenario, economic }, isNew,
              })}
            />
          )}
          {activeTab === "technologies" && (
            <TechnologiesSection
              technologies={scenario.technologies}
              onChange={(technologies) => setState({
                phase: "editor", scenario: { ...scenario, technologies }, isNew,
              })}
            />
          )}
          {activeTab === "JSON" && (
            <textarea
              className="h-96 w-full rounded-md border border-border-strong bg-background p-3 font-mono text-sm text-foreground focus:border-accent focus:outline-none"
              value={JSON.stringify(scenario, null, 2)}
              onChange={(e) => {
                try {
                  const parsed = JSON.parse(e.target.value) as Scenario;
                  setState({ phase: "editor", scenario: parsed, isNew });
                } catch {
                  /* allow editing invalid JSON during edit */
                }
              }}
            />
          )}
        </div>

        <div className="mt-4 flex gap-3">
          <button
            type="button"
            onClick={() => handleSave(scenario, isNew)}
            className="rounded-md bg-accent px-4 py-2 text-sm text-on-accent hover:bg-accent transition-colors"
          >
            保存
          </button>
          <button
            type="button"
            onClick={loadList}
            className="rounded-md border border-border-strong px-4 py-2 text-sm text-muted hover:bg-surface-2 transition-colors"
          >
            取消
          </button>
        </div>
      </div>
    );
  }

  return null;
}
