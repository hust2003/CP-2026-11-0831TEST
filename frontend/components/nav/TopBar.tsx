"use client";

import { useEffect, useState } from "react";
import { APP_VERSION } from "@/lib/version";
import { useAppStore } from "@/store/useAppStore";
import { loadScenarioList } from "@/store/asyncActions";
import { fetchCitySummaries } from "@/lib/city-data";
import type { CitySummary } from "@/types/city";

/**
 * 顶部栏——品牌 + 城市/场景选择 + 版本。
 * 选择后需点"应用"按钮才生效（避免误切换）。
 */
export function TopBar() {
  const globalScenarioId = useAppStore((s) => s.scenarioId);
  const scenarios = useAppStore((s) => s.scenarioList);
  const setScenario = useAppStore((s) => s.setScenario);
  const globalCityId = useAppStore((s) => s.cityId);
  const setCity = useAppStore((s) => s.setCity);

  // 待确认的选择（点"应用"后才写入全局）
  const [pendingCity, setPendingCity] = useState<string | null>(null);
  const [pendingScenario, setPendingScenario] = useState<string | null>(null);

  // 城市列表（静态白名单，仅加载一次）
  const [cities, setCities] = useState<CitySummary[]>([]);

  // 全局场景列表仅加载一次（缓存于 store）
  useEffect(() => {
    if (scenarios.length === 0) loadScenarioList();
    if (cities.length === 0) {
      fetchCitySummaries().then(setCities).catch(() => setCities([]));
    }
  }, [scenarios.length, cities.length]);

  // 全局选择变化时同步到待确认区
  useEffect(() => {
    setPendingCity(globalCityId);
  }, [globalCityId]);
  useEffect(() => {
    setPendingScenario(globalScenarioId);
  }, [globalScenarioId]);

  const hasChanges =
    pendingCity !== globalCityId || pendingScenario !== globalScenarioId;

  const handleApply = () => {
    if (pendingCity !== globalCityId) setCity(pendingCity);
    if (pendingScenario !== globalScenarioId) setScenario(pendingScenario);
  };

  return (
    <header className="flex h-10 items-center justify-between border-b border-border bg-surface/80 px-4 backdrop-blur-sm">
      <div className="flex items-center gap-3">
        <span className="flex h-7 w-7 items-center justify-center rounded-md bg-accent/15 text-sm font-bold text-accent select-none">
          T
        </span>
        <div className="leading-tight">
          <h1 className="text-sm font-semibold tracking-tight text-foreground">
            ThermaNexus
          </h1>
          <p className="text-[10px] leading-tight text-muted">
            城镇供热源网荷储规划寻优
          </p>
        </div>
      </div>

      <div className="flex items-center gap-2">
        {/* 城市选择（待确认） */}
        <select
          value={pendingCity ?? ""}
          onChange={(e) => setPendingCity(e.target.value || null)}
          className="rounded-md border border-border-strong bg-background px-2 py-1 text-xs text-foreground focus:border-accent focus:outline-none"
          aria-label="城市选择"
        >
          <option value="">未选城市</option>
          {cities.map((c) => (
            <option key={c.name} value={c.name}>{c.name}</option>
          ))}
        </select>
        {/* 场景选择（待确认） */}
        <select
          value={pendingScenario ?? ""}
          onChange={(e) => setPendingScenario(e.target.value || null)}
          className="rounded-md border border-border-strong bg-background px-2 py-1 text-xs text-foreground focus:border-accent focus:outline-none"
          aria-label="场景选择"
        >
          <option value="">未选场景</option>
          {scenarios.map((s) => (
            <option key={s.id} value={s.id}>{s.name} ({s.id})</option>
          ))}
        </select>
        {/* 应用按钮——有变化时高亮 */}
        <button
          onClick={handleApply}
          disabled={!hasChanges}
          className={`rounded-md px-3 py-1 text-xs font-medium transition-all ${
            hasChanges
              ? "bg-accent text-on-accent hover:opacity-90"
              : "bg-surface-2 text-muted opacity-50 cursor-not-allowed"
          }`}
        >
          应用
        </button>
        <span className="select-none rounded bg-surface-2 px-2 py-0.5 font-mono text-[10px] tracking-widest text-muted">
          {APP_VERSION}
        </span>
      </div>
    </header>
  );
}
