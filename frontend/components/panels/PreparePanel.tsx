"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useAppStore } from "@/store/useAppStore";
import { loadScenarioList, loadScenarioData } from "@/store/asyncActions";
import { BenchmarkRadarChart } from "@/components/charts";

/** zone_comparison.json 单条记录（single vs multi 分区粒度对比）。 */
interface ZoneComparisonRow {
  builder: string;
  n_zones: number;
  objective_cny: number;
  total_capacity_mw: number;
  total_emission_tco2: number | null;
  renewable_share: number;
  reliability: number;
}

const TECH_LABELS: Record<string, string> = {
  coal_chp: "燃煤热电",
  gas_boiler: "燃气锅炉",
  air_source_hp: "空气源热泵",
  water_source_hp: "水源热泵",
  solar_thermal: "太阳能",
  biomass_boiler: "生物质",
  electric_boiler: "电锅炉",
  industrial_waste_heat: "工业余热",
};

interface BenchmarkRow {
  city: string;
  lp_cost_cny: number;
  peak_cost_cny: number;
  savings_pct: number;
}

export function PreparePanel() {
  const carbonPrice = useAppStore((s) => s.carbonPrice);
  const scenarioId = useAppStore((s) => s.scenarioId);
  const scenarioList = useAppStore((s) => s.scenarioList);
  const scenarioData = useAppStore((s) => s.scenarioData);

  const [benchmark, setBenchmark] = useState<BenchmarkRow[] | null>(null);
  const [zoneComparison, setZoneComparison] = useState<
    ZoneComparisonRow[] | null
  >(null);

  useEffect(() => {
    void loadScenarioList();
  }, []);

  useEffect(() => {
    if (scenarioId) void loadScenarioData(scenarioId);
  }, [scenarioId]);

  useEffect(() => {
    fetch("/data/peak_design_comparison.json")
      .then((r) => (r.ok ? r.json() : null))
      .then((rows: BenchmarkRow[] | null) => setBenchmark(rows))
      .catch(() => setBenchmark(null));
    fetch("/data/zone_comparison.json")
      .then((r) => (r.ok ? r.json() : null))
      .then((rows: ZoneComparisonRow[] | null) => setZoneComparison(rows))
      .catch(() => setZoneComparison(null));
  }, []);

  const enabledSources = Object.entries(
    scenarioData?.technologies?.sources ?? {},
  )
    .filter(([, v]) => v.enabled)
    .map(([id]) => id);

  const zoneCount = scenarioData?.spatial?.zones?.length ?? 0;
  const pipeCount = scenarioData?.spatial?.network?.pipes?.length ?? 0;
  const sourceCount = enabledSources.length;
  const completeness =
    zoneCount > 0
      ? Math.min(
          100,
          20 +
            zoneCount * 15 +
            pipeCount * 3 +
            sourceCount * 4 +
            (scenarioData?.spatial?.heatSourceSites?.length ? 5 : 0),
        )
      : 0;

  return (
    <div className="space-y-3">
      {/* ── Scenario selector ── */}
      <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">场景</h3>
        <select
          value={scenarioId ?? ""}
          onChange={(e) => {
            useAppStore.setState({ scenarioId: e.target.value });
          }}
          className="w-full rounded border border-border bg-surface-2 px-2 py-1.5 text-xs"
        >
          {scenarioList.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}（{s.id}）
            </option>
          ))}
        </select>
        {scenarioData && (
          <p className="mt-2 text-xs text-muted">
            {scenarioData.meta.description || "—"} · {zoneCount} 区 / {pipeCount} 管
            / {sourceCount} 源
          </p>
        )}
      </div>

      {/* ── Carbon constraint ── */}
      <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">碳约束</h3>
        <label className="text-xs text-muted">
          碳价: {carbonPrice} CNY/tCO₂
        </label>
        <input
          type="range"
          min={0}
          max={500}
          step={1}
          value={carbonPrice}
          onChange={(e) =>
            useAppStore.setState({ carbonPrice: Number(e.target.value) })
          }
          className="w-full"
        />
      </div>

      {/* ── Technology options (read-only) ── */}
      <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">技术选项</h3>
        {enabledSources.length > 0 ? (
          <div className="space-y-1">
            {enabledSources.map((id) => (
              <p key={id} className="flex items-center gap-2 text-xs">
                <span className="text-accent-2">✓</span>
                <span>{TECH_LABELS[id] ?? id}</span>
              </p>
            ))}
          </div>
        ) : (
          <p className="text-xs text-muted">
            加载场景后显示可用技术（后端离线时不可用）
          </p>
        )}
      </div>

      {/* ── Data completeness ── */}
      <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
        <h3 className="mb-2 text-sm font-medium">数据完整度</h3>
        {completeness > 0 ? (
          <>
            <div className="text-xs text-accent-2">{completeness}% ✅</div>
            <p className="text-xs text-muted">
              {zoneCount} 区 / {pipeCount} 管段 / {sourceCount} 源配置
              {zoneCount > 0 && "（Tier C：无 zone 多边形）"}
            </p>
          </>
        ) : (
          <p className="text-xs text-muted">等待场景数据…</p>
        )}
      </div>

      {/* ── Benchmark card (static, from peak_design_comparison.json) ── */}
      {benchmark?.[0] && (
        <div className="rounded-lg border border-accent-2/40 bg-accent-soft/30 p-3 backdrop-blur">
          <h3 className="mb-1 text-sm font-medium">协同优化 vs 峰值设计</h3>
          <p className="text-xs text-muted">
            {benchmark[0].city}：LP 最优 {(benchmark[0].lp_cost_cny / 1e8).toFixed(0)}{" "}
            亿元 vs 峰值设计 {(benchmark[0].peak_cost_cny / 1e8).toFixed(0)} 亿元
          </p>
          <p className="mt-1 text-sm font-semibold text-accent-2">
            节省 {(benchmark[0].savings_pct ?? 0).toFixed(1)}%
          </p>
        </div>
      )}

      {/* ── Five-dim benchmark radar (zone granularity, slide 7) ── */}
      {(() => {
        const single = zoneComparison?.find((r) => r.n_zones === 1);
        const multi = zoneComparison?.reduce(
          (a, b) => (b.n_zones > (a?.n_zones ?? 0) ? b : a),
          undefined as ZoneComparisonRow | undefined,
        );
        if (!single || !multi) return null;
        const emissionValid =
          single.total_emission_tco2 != null &&
          multi.total_emission_tco2 != null;
        const series = [
          {
            name: `单区（${single.n_zones} 区）`,
            values: {
              invest: single.objective_cny / 1e8,
              emission: emissionValid
                ? (single.total_emission_tco2 as number) / 1e4
                : 0,
              capacity: single.total_capacity_mw / 1e3,
              renewable: single.renewable_share * 100,
              reliability: single.reliability * 100,
            },
          },
          {
            name: `多区（${multi.n_zones} 区）`,
            values: {
              invest: multi.objective_cny / 1e8,
              emission: emissionValid
                ? (multi.total_emission_tco2 as number) / 1e4
                : 0,
              capacity: multi.total_capacity_mw / 1e3,
              renewable: multi.renewable_share * 100,
              reliability: multi.reliability * 100,
            },
          },
        ];
        const dims = [
          { key: "invest", label: "投资", unit: "亿元/年", higherIsBetter: false },
          { key: "emission", label: "碳排", unit: "万tCO₂", higherIsBetter: false },
          { key: "capacity", label: "峰值容量", unit: "GW", higherIsBetter: false },
          { key: "renewable", label: "新能源消纳", unit: "%", higherIsBetter: true },
          { key: "reliability", label: "可靠性", unit: "%", higherIsBetter: true },
        ];
        return (
          <div className="rounded-lg border border-border bg-surface/95 p-3 backdrop-blur">
            <h3 className="mb-1 text-sm font-medium">五维方案对比（分区粒度）</h3>
            <p className="mb-2 text-[10px] text-muted">
              面积越大越优 · 数据：zone_comparison.json（投资/碳排/容量越低越好）
            </p>
            <BenchmarkRadarChart dims={dims} series={series} />
          </div>
        );
      })()}

      {/* ── Dev hub link ── */}
      <Link
        href="/dev-hub"
        className="block text-center text-[10px] text-muted underline-offset-2 hover:underline"
      >
        开发入口（旧页面）
      </Link>
    </div>
  );
}
