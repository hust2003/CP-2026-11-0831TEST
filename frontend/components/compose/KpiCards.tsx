"use client";

import type { CityMeta } from "@/types/city";

interface KpiCardsProps {
  meta: CityMeta;
}

/** A single KPI tile. */
function Kpi({
  label,
  value,
  unit,
  accent = "text-accent",
}: {
  label: string;
  value: string;
  unit?: string;
  accent?: string;
}) {
  return (
    <div className="rounded-lg border border-border bg-surface/60 p-4">
      <p className="text-xs text-muted">{label}</p>
      <p className={`mt-1 font-mono text-xl font-semibold ${accent}`}>
        {value}
        {unit && <span className="ml-1 text-xs font-normal text-muted">{unit}</span>}
      </p>
    </div>
  );
}

export default function KpiCards({ meta }: KpiCardsProps) {
  const ep = meta.energyPrices;
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <Kpi
        label="人口"
        value={meta.populationWan.toLocaleString()}
        unit="万"
      />
      <Kpi
        label="供热面积"
        value={meta.totalFloorAreaWanM2.toLocaleString()}
        unit="万m²"
        accent="text-emerald-400"
      />
      <Kpi
        label="建筑数"
        value={meta.nBuildings.toLocaleString()}
        accent="text-sky-400"
      />
      <Kpi
        label="分区数"
        value={meta.zonePartition ? `${meta.zonePartition.nZones}` : "1"}
        unit={meta.zonePartition ? "zones" : "single"}
        accent="text-violet-400"
      />
      <Kpi label="气候区" value={meta.climateZone} accent="text-accent" />
      <Kpi
        label="热力站"
        value={meta.weather.stationName}
        unit={`${meta.weather.distanceKm.toFixed(1)} km`}
      />
      <Kpi
        label="电价(平)"
        value={ep.electricityFlat.toString()}
        unit="CNY/MWh"
        accent="text-emerald-400"
      />
      <Kpi
        label="气价"
        value={ep.gasPriceCNYPerMWh.toString()}
        unit="CNY/MWh"
        accent="text-sky-400"
      />
    </div>
  );
}
