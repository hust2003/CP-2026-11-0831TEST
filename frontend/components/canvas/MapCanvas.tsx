"use client";

import { useEffect, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { useAppStore } from "@/store/useAppStore";
import { getPmtilesUrl } from "@/lib/city-data";
import { matchExpr, registerPmtilesProtocol } from "@/lib/maplibre";

// ---------------------------------------------------------------------------
// Constants — initial view centered on Xi'an (demo city)
// ---------------------------------------------------------------------------

const XIAN_CENTER: [number, number] = [108.94, 34.26];
const INITIAL_ZOOM = 12;
const MIN_ZOOM = 10; // 瓦片数据下限，缩小到此不再减小

/** 全局舞台默认渲染的城市（demo 即西安：DemoDataLoader 默认 xian-001）。 */
const DEFAULT_CITY = "西安";

/** 浅色宣纸底图 — 与 light 主题（globals.css --background #faf9f6）协调。 */
const PAPER_BG = "#faf9f6";

/**
 * landuse 色块（hex）— 对比背景 #faf9f6 加深 30–60，浅底上可辨但保持暖调。
 * 底图全部经 maplibre 原生渲染（match 表达式）——deck.gl 9 在本项目所有浏览器
 * shader 编译失败，底图不能依赖 deck.gl 渲染管线。
 */
const LANDUSE_HEX: Record<string, string> = {
  residential: "#e6dbc8",
  commercial: "#eee0ce",
  industrial: "#dedad0",
  retail: "#f0e0c6",
  farmland: "#e4dcba",
  meadow: "#d8e4cc",
  forest: "#d0e2c4",
  grass: "#d4e2c4",
  allotments: "#e0d6b4",
  construction: "#d8d4ca",
  landfill: "#dad4c6",
  military: "#d4d4ca",
  railway: "#d8d4ce",
  depot: "#ded8cc",
  parking: "#dedac8",
  recreation_ground: "#d2e0c6",
  institutional: "#d4dae4",
  education: "#cedae6",
  hospital: "#e2d4d4",
  cemetery: "#d2dec8",
  residential_urban: "#ded8c6",
};
const LANDUSE_FALLBACK_HEX = "#e2dcd2";

/** roads 深灰棕线（hex）— 底图主视觉，对比背景深 90+，浅底上清晰可辨。 */
const ROAD_HEX: Record<string, string> = {
  motorway: "#a85e3a",
  trunk: "#b06c42",
  primary: "#b87e52",
  secondary: "#b29e80",
  tertiary: "#a89e8e",
  residential: "#968e82",
  service: "#9e988c",
  unclassified: "#98928a",
  living_street: "#9c968c",
  pedestrian: "#9a948a",
  track: "#a29684",
  bus_guideway: "#a098a8",
  escape: "#a69494",
  raceway: "#aa9494",
  road: "#969086",
  footway: "#a09c92",
  cycleway: "#96a08e",
  path: "#a29e94",
  steps: "#9e9c94",
  construction: "#d8d4ca",
};
const ROAD_FALLBACK_HEX = "#948c80";

/** 建筑类型色块（res/com/ind/pub，building_type_idx 0–3）— 与 CityMap 一致。 */
const BUILDING_CATEGORY_HEX: Record<string, string> = {
  "0": "#4c9a8c",
  "1": "#e87d4b",
  "2": "#7b5ea7",
  "3": "#3b88c7",
};
const BUILDING_CATEGORY_FALLBACK = "#b4b4b4";

/**
 * 建筑 + 质心图层规格（插入到 roads-line 之后、anomalies-circle 之前）。
 * 2D fill / 3D extrusion 互斥（由 building3D 状态驱动），outline 随多边形显示。
 */
function buildingLayers(): maplibregl.LayerSpecification[] {
  return [
    {
      id: "buildings-2d",
      type: "fill",
      source: "city-base",
      "source-layer": "buildings",
      minzoom: 14,
      paint: {
        "fill-color": matchExpr("building_type_idx", BUILDING_CATEGORY_HEX, BUILDING_CATEGORY_FALLBACK),
        "fill-opacity": 0.85,
      },
    } as maplibregl.FillLayerSpecification,
    {
      id: "buildings-3d",
      type: "fill-extrusion",
      source: "city-base",
      "source-layer": "buildings",
      minzoom: 14,
      paint: {
        "fill-extrusion-color": matchExpr("building_type_idx", BUILDING_CATEGORY_HEX, BUILDING_CATEGORY_FALLBACK),
        "fill-extrusion-height": ["coalesce", ["get", "height_m"], 3],
        "fill-extrusion-opacity": 0.9,
      },
    } as maplibregl.FillExtrusionLayerSpecification,
    {
      id: "buildings-outline",
      type: "line",
      source: "city-base",
      "source-layer": "buildings",
      minzoom: 14,
      paint: { "line-color": "#6b6459", "line-width": 0.5 },
    } as maplibregl.LineLayerSpecification,
    {
      id: "buildings-centroid",
      type: "circle",
      source: "city-base",
      "source-layer": "building_centroids",
      minzoom: 14,
      paint: {
        "circle-color": matchExpr("building_type_idx", BUILDING_CATEGORY_HEX, BUILDING_CATEGORY_FALLBACK),
        "circle-radius": [
          "interpolate", ["linear"], ["sqrt", ["coalesce", ["get", "floor_area_m2"], 200]],
          0, 2, 2500, 6, 50000, 12,
        ],
        "circle-opacity": 0.9,
        "circle-stroke-color": "#6b6459",
        "circle-stroke-width": 0.5,
      },
    } as maplibregl.CircleLayerSpecification,
  ];
}

/** 异常点 type → color（原 deck AnomalyLayer 配色）。 */
const ANOMALY_HEX: Record<string, string> = {
  pressure: "#d73027",
  velocity: "#d73027",
  temperature: "#fc8d59",
};
const ANOMALY_FALLBACK_HEX = "#808080";

// ---------------------------------------------------------------------------
// PMTiles protocol — register once so maplibre can consume local .pmtiles
// ---------------------------------------------------------------------------

registerPmtilesProtocol();
const PMTILES_SOURCE_URL = `pmtiles://${getPmtilesUrl(DEFAULT_CITY)}`;

/** Light basemap style — landuse + roads + anomalies rendered natively by
  maplibre from the local pmtiles (no external tile server, no deck.gl). */
const LIGHT_STYLE: maplibregl.StyleSpecification = {
  version: 8,
  sources: {
    "xi-an-base": {
      type: "vector",
      url: PMTILES_SOURCE_URL,
    },
    // 异常点动态 GeoJSON source（数据经 setData 注入；promoteId 供 feature-state 高亮）
    anomalies: {
      type: "geojson",
      data: { type: "FeatureCollection", features: [] },
      promoteId: "id",
    },
    // 二次网（intra-zone 配热管网）动态 GeoJSON source
    "secondary-pipes": {
      type: "geojson",
      data: { type: "FeatureCollection", features: [] },
    },
  },
  layers: [
    {
      id: "paper-bg",
      type: "background",
      paint: { "background-color": PAPER_BG },
    },
    {
      id: "landuse-fill",
      type: "fill",
      source: "xi-an-base",
      "source-layer": "landuse",
      minzoom: 10,
      paint: {
        "fill-color": matchExpr("landuse_type", LANDUSE_HEX, LANDUSE_FALLBACK_HEX),
      },
    },
    {
      id: "roads-line",
      type: "line",
      source: "xi-an-base",
      "source-layer": "roads",
      minzoom: 10,
      paint: {
        "line-color": matchExpr("highway_type", ROAD_HEX, ROAD_FALLBACK_HEX),
        "line-width": 1.5,
      },
    },
    ...buildingLayers(),
    {
      id: "secondary-pipes-line",
      type: "line",
      source: "secondary-pipes",
      minzoom: 14,
      paint: {
        "line-color": "#e87d4b",
        "line-width": 1.5,
        "line-dasharray": [2, 1],
      },
    } as maplibregl.LineLayerSpecification,
    {
      id: "anomalies-circle",
      type: "circle",
      source: "anomalies",
      paint: {
        // 半径随 zoom 放大；highlight 的 feature-state 翻倍
        "circle-radius": [
          "interpolate",
          ["linear"],
          ["zoom"],
          10,
          ["case", ["boolean", ["feature-state", "highlight"], false], 24, 12],
          16,
          ["case", ["boolean", ["feature-state", "highlight"], false], 48, 24],
        ],
        "circle-color": matchExpr("type", ANOMALY_HEX, ANOMALY_FALLBACK_HEX),
        "circle-opacity": 0.85,
        "circle-stroke-color": "#ffffff",
        "circle-stroke-width": 2,
      },
    },
  ],
};

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

/**
 * Persistent map canvas — the root-level map that never unmounts when
 * switching tabs. Renders a light "rice-paper" basemap (landuse + roads)
 * **natively via maplibre** from the local city pmtiles, plus an anomaly
 * scatter layer (maplibre circle, driven by the store).
 *
 * Why maplibre-native instead of deck.gl: deck.gl 9 / luma.gl 9 shader
 * compilation silently fails on all browsers (incl. Chrome), dropping all
 * deck-rendered layers. maplibre's own GLSL pipeline renders correctly there.
 * All map data comes from local files — no external tile server.
 */
export function MapCanvas() {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const highlightedIdRef = useRef<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [currentCity, setCurrentCity] = useState(DEFAULT_CITY);

  // 建筑 / 质心 / 3D 视图 toggle（多边形默认开，质心默认关，2D 默认）
  const [showBuildings, setShowBuildings] = useState(true);
  const [showCentroids, setShowCentroids] = useState(false);
  const [building3D, setBuilding3D] = useState(false);
  const [showSecondaryNetwork, setShowSecondaryNetwork] = useState(true);

  // Subscribe to store for reactive layer updates
  const anomalies = useAppStore((s) => s.anomalies);
  const highlightDevice = useAppStore((s) => s.highlightDevice);
  const globalCityId = useAppStore((s) => s.cityId);
  const network = useAppStore((s) => s.network);

  // 全局城市变化时更新底图
  useEffect(() => {
    const city = globalCityId ?? DEFAULT_CITY;
    if (city === currentCity && mapRef.current) return;
    setCurrentCity(city);
    if (mapRef.current) {
      // 已初始化：flyTo 到新城市
      mapRef.current.flyTo({ center: cityCenter(city), zoom: INITIAL_ZOOM, duration: 800 });
      // 更新 PMTiles 源
      const style = buildStyleForCity(city);
      mapRef.current.setStyle(style);
    }
  }, [globalCityId]);

  // Initialize map once
  useEffect(() => {
    if (mapRef.current || !containerRef.current) return;

    const city = globalCityId ?? DEFAULT_CITY;
    setCurrentCity(city);
    const style = buildStyleForCity(city);
    const center = cityCenter(city);
    const map = new maplibregl.Map({
      container: containerRef.current,
      style,
      center,
      zoom: INITIAL_ZOOM,
      minZoom: MIN_ZOOM, // 瓦片数据下限，避免缩小过多地图消失
    });
    mapRef.current = map;
    map.on("load", () => {
      setLoaded(true);
      fitToContainer(map); // 初始加载：计算 zoom 适配容器
    });

    // 容器尺寸变化时重新计算 zoom（面板拖拽/窗口 resize）
    const ro = new ResizeObserver(() => {
      if (mapRef.current) fitToContainer(mapRef.current);
    });
    if (containerRef.current) ro.observe(containerRef.current);

    return () => {
      ro.disconnect();
      map.remove();
      mapRef.current = null;
      setLoaded(false);
    };
  }, []);

  // Push anomaly data into the geojson source（style load 后才可写）
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !loaded) return;
    const src = map.getSource("anomalies");
    if (!src || src.type !== "geojson") return;
    const geojsonSrc = src as maplibregl.GeoJSONSource;

    geojsonSrc.setData({
      type: "FeatureCollection",
      features: anomalies.map((a) => ({
        type: "Feature",
        id: a.id,
        properties: a,
        geometry: { type: "Point", coordinates: [a.lon, a.lat] },
      })),
    });
  }, [anomalies, loaded]);

  // Highlight feature-state：清旧设新（独立于数据推送，避免每次高亮变化全量 setData）
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !loaded) return;
    const prev = highlightedIdRef.current;
    if (prev && prev !== highlightDevice) {
      map.removeFeatureState({ source: "anomalies", id: prev });
    }
    highlightedIdRef.current = highlightDevice;
    if (highlightDevice) {
      map.setFeatureState(
        { source: "anomalies", id: highlightDevice },
        { highlight: true },
      );
    }
  }, [highlightDevice, loaded]);

  // Push secondary pipe data into the geojson source
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !loaded) return;
    const src = map.getSource("secondary-pipes");
    if (!src || src.type !== "geojson") return;
    const geojsonSrc = src as maplibregl.GeoJSONSource;

    const secondaryFeatures: GeoJSON.Feature[] = [];
    if (network?.pipes) {
      for (const pipe of network.pipes) {
        // Filter secondary pipes (level="secondary"); default primary for backward compat
        if ((pipe as { level?: string }).level === "secondary" && pipe.path && pipe.path.length >= 2) {
          secondaryFeatures.push({
            type: "Feature",
            properties: { from: pipe.from, to: pipe.to, diameterMm: pipe.diameterMm },
            geometry: { type: "LineString", coordinates: pipe.path },
          });
        }
      }
    }

    geojsonSrc.setData({
      type: "FeatureCollection",
      features: secondaryFeatures,
    });
  }, [network, loaded]);

  // 建筑 / 质心 / 2D|3D / 二次网 toggle — 通过 setLayoutProperty 控制 visibility
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !loaded) return;
    const setVis = (id: string, v: boolean) => {
      if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", v ? "visible" : "none");
    };
    setVis("buildings-2d", showBuildings && !building3D);
    setVis("buildings-3d", showBuildings && building3D);
    setVis("buildings-outline", showBuildings);
    setVis("buildings-centroid", showCentroids);
    setVis("secondary-pipes-line", showSecondaryNetwork);
  }, [showBuildings, showCentroids, building3D, showSecondaryNetwork, loaded]);

  return (
    <div data-testid="map-canvas" className="relative h-full w-full">
      <div ref={containerRef} style={{ width: "100%", height: "100%" }} />

      {/* 图层 toggle — 左上（页面面板在右侧 360px，不遮挡） */}
      <div className="absolute left-3 top-3 z-20 pointer-events-auto flex items-center gap-1.5">
        <div
          role="group"
          aria-label="建筑图层"
          className="flex items-center gap-0.5 rounded-lg border border-border bg-surface/95 px-1 py-1 text-xs shadow-lg"
        >
          <span className="px-1.5 text-muted">图层</span>
          {(
            [
              { label: "多边形", sb: true, sc: false },
              { label: "质心", sb: false, sc: true },
              { label: "两者", sb: true, sc: true },
              { label: "关闭", sb: false, sc: false },
            ] as const
          ).map((seg) => {
            const active = showBuildings === seg.sb && showCentroids === seg.sc;
            return (
              <button
                key={seg.label}
                type="button"
                onClick={() => {
                  setShowBuildings(seg.sb);
                  setShowCentroids(seg.sc);
                }}
                className={[
                  "rounded-md px-2 py-1 transition-colors",
                  active
                    ? "bg-accent/15 text-accent"
                    : "text-muted hover:bg-surface-2",
                ].join(" ")}
              >
                {seg.label}
              </button>
            );
          })}
        </div>

        {/* 2D / 3D toggle — 仅在多边形开启时有意义 */}
        <button
          type="button"
          onClick={() => setBuilding3D((v) => !v)}
          disabled={!showBuildings}
          title="建筑 2D / 3D 视图"
          className={[
            "rounded-lg border border-border bg-surface/95 px-2 py-1 text-xs shadow-lg transition-colors",
            building3D ? "bg-accent/15 text-accent" : "text-muted hover:bg-surface-2",
            !showBuildings ? "pointer-events-none opacity-40" : "",
          ].join(" ")}
        >
          {building3D ? "3D" : "2D"}
        </button>

        {/* 二次网 toggle — 橙色虚线标识 intra-zone 配热管网 */}
        <button
          type="button"
          onClick={() => setShowSecondaryNetwork((v) => !v)}
          title="二次网（intra-zone 配热管网）显示开关"
          className={[
            "rounded-lg border border-border bg-surface/95 px-2 py-1 text-xs shadow-lg transition-colors",
            showSecondaryNetwork
              ? "bg-[#e87d4b]/15 text-[#e87d4b]"
              : "text-muted hover:bg-surface-2",
          ].join(" ")}
        >
          二次网
        </button>
      </div>
    </div>
  );
}

/** 根据容器尺寸计算最佳 zoom，使地图 fit 容器。 */
function fitToContainer(map: maplibregl.Map) {
  const container = map.getContainer();
  const { width, height } = container.getBoundingClientRect();

  // 用容器四角像素坐标转 LngLat，计算能容纳容器的 bounds
  const topLeft = map.unproject([0, 0]);
  const bottomRight = map.unproject([width, height]);

  map.fitBounds(
    [topLeft, bottomRight],
    { padding: 20, duration: 0, maxZoom: 15 }
  );
}

/** 城市中心坐标（硬编码回退）。 */
function cityCenter(city: string): [number, number] {
  const coords: Record<string, [number, number]> = {
    西安: [108.94, 34.26],
    成都: [104.07, 30.57],
    武汉: [114.31, 30.59],
    沈阳: [123.43, 41.80],
    济南: [117.00, 36.65],
  };
  return coords[city] ?? XIAN_CENTER;
}

/** 构建指定城市的底图样式。 */
function buildStyleForCity(city: string): maplibregl.StyleSpecification {
  const url = `pmtiles://${getPmtilesUrl(city)}`;
  return {
    version: 8,
    sources: {
      "city-base": { type: "vector", url },
      anomalies: {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
        promoteId: "id",
      },
      "secondary-pipes": {
        type: "geojson",
        data: { type: "FeatureCollection", features: [] },
      },
    },
    layers: [
      {
        id: "paper-bg",
        type: "background",
        paint: { "background-color": PAPER_BG },
      },
      {
        id: "landuse-fill",
        type: "fill",
        source: "city-base",
        "source-layer": "landuse",
        minzoom: 10,
        paint: {
          "fill-color": matchExpr("landuse_type", LANDUSE_HEX, LANDUSE_FALLBACK_HEX),
        },
      },
      {
        id: "roads-line",
        type: "line",
        source: "city-base",
        "source-layer": "roads",
        minzoom: 10,
        paint: {
          "line-color": matchExpr("highway_type", ROAD_HEX, ROAD_FALLBACK_HEX),
          "line-width": 1.5,
        },
      },
      ...buildingLayers(),
      {
        id: "secondary-pipes-line",
        type: "line",
        source: "secondary-pipes",
        minzoom: 14,
        paint: {
          "line-color": "#e87d4b",
          "line-width": 1.5,
          "line-dasharray": [2, 1],
        },
      } as maplibregl.LineLayerSpecification,
      {
        id: "anomalies-circle",
        type: "circle",
        source: "anomalies",
        paint: {
          "circle-radius": [
            "interpolate",
            ["linear"],
            ["zoom"],
            10,
            ["case", ["boolean", ["feature-state", "highlight"], false], 24, 12],
            16,
            ["case", ["boolean", ["feature-state", "highlight"], false], 48, 24],
          ],
          "circle-color": matchExpr("type", ANOMALY_HEX, ANOMALY_FALLBACK_HEX),
          "circle-opacity": 0.85,
          "circle-stroke-color": "#ffffff",
          "circle-stroke-width": 2,
        },
      },
    ],
  };
}
