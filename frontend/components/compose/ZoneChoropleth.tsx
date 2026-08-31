"use client";

import { useMemo } from "react";
import { featureCollection } from "@turf/helpers";
import { voronoi } from "@turf/voronoi";
import type { ZoneStat } from "@/types/city";

/** Zone palette — must match DeckGLMap ZONE_PALETTE. */
const ZONE_COLORS = [
  "#1F77B4",
  "#FF7F0E",
  "#2CA02C",
  "#D62728",
  "#9467BD",
  "#8C564B",
  "#E377C2",
  "#7F7F7F",
  "#BCBD22",
  "#17BECF",
  "#AED9E2",
  "#FFBB78",
];

interface ZoneChoroplethProps {
  stats: ZoneStat[];
  /** Optional city bbox [west, south, east, north] to clip Voronoi cells. */
  bbox?: [number, number, number, number];
}

/** Build Voronoi polygons from zone centroids, clipped to the city bbox.
  Returns a GeoJSON FeatureCollection keyed by zone_id for coloring. */
function buildVoronoi(
  stats: ZoneStat[],
  bbox?: [number, number, number, number],
) {
  if (stats.length < 2) return null;
  const points = featureCollection(
    stats.map((s) => ({
      type: "Feature" as const,
      properties: { zoneId: s.zoneId },
      geometry: {
        type: "Point" as const,
        coordinates: [s.centroidLon, s.centroidLat],
      },
    })),
  );
  // Default bbox: pad the centroid extent by 10%.
  let clipBbox: [number, number, number, number];
  if (bbox) {
    clipBbox = bbox;
  } else {
    const lons = stats.map((s) => s.centroidLon);
    const lats = stats.map((s) => s.centroidLat);
    const pad = 0.1;
    const w = Math.min(...lons);
    const e = Math.max(...lons);
    const s = Math.min(...lats);
    const n = Math.max(...lats);
    const dx = (e - w) * pad || 0.05;
    const dy = (n - s) * pad || 0.05;
    clipBbox = [w - dx, s - dy, e + dx, n + dy];
  }
  try {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const v: any = voronoi(points as any, { bbox: clipBbox });
    // Tag each Voronoi cell with its source zone_id.
    v.features.forEach((f: any, i: number) => {
      f.properties = { ...f.properties, zoneId: stats[i]?.zoneId ?? i };
    });
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    return v as any;
  } catch {
    return null;
  }
}

export default function ZoneChoropleth({
  stats,
  bbox,
}: ZoneChoroplethProps) {
  const voronoiFc = useMemo(() => buildVoronoi(stats, bbox), [stats, bbox]);

  if (!stats || stats.length < 2) {
    return (
      <div className="flex h-64 items-center justify-center rounded-lg border border-border bg-surface/60 text-sm text-muted">
        单 zone 模式 — 无分区 choropleth
      </div>
    );
  }

  // Project lon/lat → SVG using the centroid extent.
  const lons = stats.map((s) => s.centroidLon);
  const lats = stats.map((s) => s.centroidLat);
  const minLon = Math.min(...lons);
  const maxLon = Math.max(...lons);
  const minLat = Math.min(...lats);
  const maxLat = Math.max(...lats);
  const W = 480;
  const H = 360;
  const pad = 20;
  const sx = (lon: number) =>
    pad + ((lon - minLon) / (maxLon - minLon || 1)) * (W - 2 * pad);
  const sy = (lat: number) =>
    H - pad - ((lat - minLat) / (maxLat - minLat || 1)) * (H - 2 * pad);

  const pathFor = (coords: number[][][]): string =>
    coords
      .map((ring) =>
        ring
          .map(
            (p, i) =>
              `${i === 0 ? "M" : "L"}${sx(p[0] ?? 0).toFixed(1)},${sy(p[1] ?? 0).toFixed(1)}`,
          )
          .join(" "),
      )
      .join(" ") + " Z";

  return (
    <div className="rounded-lg border border-border bg-surface/60 p-4">
      <h3 className="mb-3 text-sm font-semibold text-foreground">
        分区 Voronoi 图
        <span className="ml-2 font-mono text-xs font-normal text-muted">
          (zone 质心 Delaunay 对偶)
        </span>
      </h3>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full">
        {voronoiFc?.features.map((f: any) => {
          const zid = f.properties?.zoneId ?? 0;
          const color = ZONE_COLORS[zid % ZONE_COLORS.length] ?? "#888";
          const geom = f.geometry;
          const coords =
            geom.type === "Polygon"
              ? geom.coordinates
              : geom.type === "MultiPolygon"
                ? geom.coordinates[0]
                : null;
          if (!coords) return null;
          return (
            <path
              key={zid}
              d={pathFor(coords)}
              fill={color}
              fillOpacity={0.35}
              stroke={color}
              strokeWidth={1.5}
            />
          );
        })}
        {stats.map((s) => {
          const color = ZONE_COLORS[s.zoneId % ZONE_COLORS.length] ?? "#888";
          return (
            <g key={`c-${s.zoneId}`}>
              <circle
                cx={sx(s.centroidLon)}
                cy={sy(s.centroidLat)}
                r={4}
                fill={color}
                stroke="var(--foreground)"
                strokeWidth={1}
              />
              <text
                x={sx(s.centroidLon) + 6}
                y={sy(s.centroidLat) + 3}
                fontSize={10}
                fill="var(--muted)"
                fontFamily="monospace"
              >
                Z{s.zoneId}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
