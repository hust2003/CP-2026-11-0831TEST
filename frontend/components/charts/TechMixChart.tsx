"use client";

import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";

/** Viridis-scale colors per source technology (frontend spec §11). */
const SOURCE_COLORS: Record<string, string> = {
  coal_chp: "#440154",
  gas_boiler: "#3b528b",
  air_source_hp: "#21918c",
  water_source_hp: "#5ec962",
  solar_thermal: "#fde725",
  biomass_boiler: "#31688e",
  electric_boiler: "#440154",
  industrial_waste_heat: "#35b779",
};

interface Props {
  /** {sourceId: {zoneId: MW}} — a Pareto point's capacity mix. */
  capacities: Record<string, Record<string, number>>;
}

/** Source-technology capacity mix pie for a Pareto point. */
export function TechMixChart({ capacities }: Props) {
  const rows = Object.entries(capacities)
    .map(([source, zones]) => ({
      name: source,
      value: Object.values(zones).reduce((a, b) => a + b, 0),
    }))
    .filter((r) => r.value > 0)
    .sort((a, b) => b.value - a.value);

  if (rows.length === 0) {
    return <p className="text-xs text-muted">该方案无容量数据</p>;
  }

  const total = rows.reduce((a, r) => a + r.value, 0);

  return (
    <div className="h-44">
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie
            data={rows}
            dataKey="value"
            nameKey="name"
            innerRadius={38}
            outerRadius={62}
            paddingAngle={2}
          >
            {rows.map((r) => (
              <Cell key={r.name} fill={SOURCE_COLORS[r.name] ?? "#999" } />
            ))}
          </Pie>
          <Tooltip
            formatter={(value, name) => [
              `${(Number(value) / 1e3).toFixed(1)} GW (${((Number(value) / total) * 100).toFixed(0)}%)`,
              name,
            ]}
          />
        </PieChart>
      </ResponsiveContainer>
    </div>
  );
}
