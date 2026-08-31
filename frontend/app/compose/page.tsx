"use client";

import { useState, useEffect } from "react";
import type { CityMeta, CitySummary } from "@/types/city";
import { fetchCityMeta, fetchCitySummaries } from "@/lib/city-data";
import KpiCards from "@/components/compose/KpiCards";
import ZoneMatrix from "@/components/compose/ZoneMatrix";
import ZoneChoropleth from "@/components/compose/ZoneChoropleth";
import TypicalYearChart from "@/components/compose/TypicalYearChart";

type Phase = "idle" | "loading" | "result" | "error";

export default function ComposePage() {
  const [cities, setCities] = useState<CitySummary[]>([]);
  const [city, setCity] = useState<string>("");
  const [meta, setMeta] = useState<CityMeta | null>(null);
  const [phase, setPhase] = useState<Phase>("idle");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchCitySummaries().then(setCities).catch(() => setCities([]));
  }, []);

  useEffect(() => {
    if (!city) {
      setMeta(null);
      setPhase("idle");
      return;
    }
    setPhase("loading");
    setError(null);
    fetchCityMeta(city)
      .then((m) => {
        setMeta(m);
        setPhase("result");
      })
      .catch((e) => {
        setError(e instanceof Error ? e.message : "加载失败");
        setMeta(null);
        setPhase("error");
      });
  }, [city]);

  const selectCity = (name: string) => {
    setCity(name);
  };

  return (
    <main className="mx-auto max-w-6xl space-y-6 p-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-foreground">
            Compose 总览
          </h1>
          <p className="mt-1 text-sm text-muted">
            composer 产出的 zone 分区统计、城市级元数据与典型年气象。
          </p>
        </div>
        <div className="w-64">
          <select
            value={city}
            onChange={(e) => selectCity(e.target.value)}
            className="w-full rounded border border-border-strong bg-surface-2 px-2 py-1.5
                       text-sm text-foreground focus:border-accent focus:outline-none"
          >
            <option value="">选择城市…</option>
            {cities.map((c) => (
              <option key={c.name} value={c.name}>
                {c.name}
              </option>
            ))}
          </select>
        </div>
      </header>

      {!city && (
        <div className="rounded-lg border border-border bg-surface/60 p-12 text-center text-sm text-muted">
          选择上方城市查看 compose 产出。
          <div className="mx-auto mt-6 grid max-w-2xl grid-cols-2 gap-3 sm:grid-cols-3">
            {cities.map((c) => (
              <button
                key={c.name}
                onClick={() => selectCity(c.name)}
                className="rounded-lg border border-border bg-surface/60 p-3 text-left transition-colors hover:border-border-strong hover:bg-surface"
              >
                <p className="font-medium text-foreground">{c.name}</p>
                <p className="mt-1 text-xs text-muted">
                  {c.tileCount.toLocaleString()} 栋 · {c.populationWan} 万人
                </p>
              </button>
            ))}
          </div>
        </div>
      )}

      {phase === "loading" && (
        <div className="grid gap-4">
          <div className="h-32 animate-pulse rounded-lg bg-surface-2" />
          <div className="h-64 animate-pulse rounded-lg bg-surface-2" />
        </div>
      )}

      {phase === "error" && error && (
        <div className="rounded-lg border border-red-800 bg-red-950/40 p-4 text-sm text-red-300">
          {error}
        </div>
      )}

      {phase === "result" && meta && (
        <div className="space-y-6">
          <div className="flex flex-wrap items-center gap-3 text-xs text-muted">
            <span className="rounded bg-surface-2 px-2 py-0.5 font-mono text-muted">
              compose v{meta.composerVersion}
            </span>
            <span>{meta.composedAt}</span>
            <span>
              {meta.nBuildings.toLocaleString()} 栋 · {meta.nRoads.toLocaleString()} 路 ·{" "}
              {meta.nLanduse.toLocaleString()} 用地
            </span>
          </div>

          <KpiCards meta={meta} />

          <div className="grid gap-6 lg:grid-cols-2">
            <ZoneChoropleth stats={meta.zoneStats ?? []} />
            <ZoneMatrix stats={meta.zoneStats ?? []} />
          </div>

          <TypicalYearChart meta={meta} />
        </div>
      )}
    </main>
  );
}
