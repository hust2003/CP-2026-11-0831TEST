"use client";

import { useEffect, useRef } from "react";
import { Deck } from "@deck.gl/core";
import { MVTLayer, TripsLayer } from "@deck.gl/geo-layers";
import { ArcLayer } from "@deck.gl/layers";
import { HeatmapLayer } from "@deck.gl/aggregation-layers";
import { MVTLoader } from "@loaders.gl/mvt";
import { createPmtilesFetch } from "./bridge";

// ---------------------------------------------------------------------------
// 共享常量（西安市区范围）
// ---------------------------------------------------------------------------

const XIAN: { longitude: number; latitude: number; zoom: number } = {
  longitude: 108.94,
  latitude: 34.26,
  zoom: 13.5,
};

// 合成数据范围：西安主城区 bbox
const BBOX = {
  minLon: 108.8,
  maxLon: 109.08,
  minLat: 34.15,
  maxLat: 34.37,
};

function rand(a: number, b: number): number {
  return a + Math.random() * (b - a);
}

// ---------------------------------------------------------------------------
// 场景 1 — 3D 建筑夜景色（本地 pmtiles）
// ---------------------------------------------------------------------------

function BuildingsScene() {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ref.current) return;
    const deck = new Deck({
      parent: ref.current,
      initialViewState: { ...XIAN, pitch: 50, bearing: -25 },
      controller: true,
      layers: [
        new MVTLayer({
          id: "buildings-night",
          data: "{z}/{x}/{y}",
          loaders: [MVTLoader],
          loadOptions: {
            fetch: createPmtilesFetch(),
            mvt: { layers: ["buildings"] },
          },
          maxZoom: 18,
          minZoom: 10,
          binary: false,
          extruded: true,
          // 真实高度 × 1.5 视觉夸张
          getElevation: (f: { properties: { height_m?: number | null } }) =>
            (f.properties.height_m ?? 3) * 1.5,
          // 夜景高度渐变：低-深蓝 → 高-暖黄
          getFillColor: (f: { properties: { height_m?: number | null } }) => {
            const h = f.properties.height_m ?? 3;
            if (h > 30) return [255, 190, 90, 230];
            if (h > 15) return [130, 170, 240, 230];
            return [45, 65, 130, 230];
          },
          material: { ambient: 0.35, diffuse: 0.65, shininess: 24, specularColor: [80, 100, 160] },
        }),
      ],
    });
    return () => deck.finalize();
  }, []);
  return <div ref={ref} className="h-full w-full" />;
}

// ---------------------------------------------------------------------------
// 场景 2 — TripsLayer 轨迹动画（合成数据）
// ---------------------------------------------------------------------------

interface Trip {
  path: [number, number][];
  /** 每顶点一个时间戳（长度 === path.length）——TripsLayer 按顶点 instanced 插值，
    长度不匹配会让顶点 2+ 的 vTime=NaN。 */
  timestamps: number[];
  color: [number, number, number];
}

function generateTrips(count: number): Trip[] {
  const trips: Trip[] = [];
  for (let i = 0; i < count; i++) {
    // 随机起点 + 3~6 段折线
    let lon = rand(BBOX.minLon, BBOX.maxLon);
    let lat = rand(BBOX.minLat, BBOX.maxLat);
    const path: [number, number][] = [[lon, lat]];
    const segs = 3 + Math.floor(Math.random() * 4);
    for (let s = 0; s < segs; s++) {
      lon += rand(-0.004, 0.004);
      lat += rand(-0.004, 0.004);
      path.push([lon, lat]);
    }
    const t0 = Math.random() * 900;
    const dt = rand(30, 120);
    trips.push({
      path,
      timestamps: path.map((_, i) => t0 + (dt * i) / (path.length - 1)),
      color: Math.random() > 0.5 ? [120, 220, 255] : [255, 170, 90],
    });
  }
  return trips;
}

// 模块级稳定 accessor——避免每帧新建闭包触发 deck.gl 属性失效重算
const getTripPath = (d: Trip) => d.path;
const getTripTimestamps = (d: Trip) => d.timestamps;
const getTripColor = (d: Trip) => d.color;

function TripsScene() {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ref.current) return;
    const trips = generateTrips(300);
    const layer = (time: number) =>
      new TripsLayer({
        id: "trips",
        data: trips,
        getPath: getTripPath,
        getTimestamps: getTripTimestamps,
        getColor: getTripColor,
        currentTime: time,
        trailLength: 100,
        widthMinPixels: 2.5,
        fadeTrail: true,
      });
    const deck = new Deck({
      parent: ref.current,
      initialViewState: { ...XIAN, pitch: 45, bearing: 0 },
      controller: true,
      layers: [layer(0)],
    });
    let raf = 0;
    let t = 0;
    const tick = () => {
      t = (t + 0.6) % 1000;
      deck.setProps({ layers: [layer(t)] });
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(raf);
      deck.finalize();
    };
  }, []);
  return <div ref={ref} className="h-full w-full" />;
}

// ---------------------------------------------------------------------------
// 场景 3 — HeatmapLayer 热力（合成高斯簇）
// ---------------------------------------------------------------------------

function generateHeatPoints(count: number): { lon: number; lat: number; weight: number }[] {
  const points: { lon: number; lat: number; weight: number }[] = [];
  // 3 个热点簇
  const clusters = [
    { lon: 108.91, lat: 34.26, spread: 0.012, w: 6 },
    { lon: 108.96, lat: 34.23, spread: 0.015, w: 4 },
    { lon: 108.985, lat: 34.3, spread: 0.01, w: 5 },
  ];
  for (let i = 0; i < count; i++) {
    const c = clusters[i % clusters.length]!;
    points.push({
      lon: c.lon + (Math.random() - 0.5) * 2 * c.spread,
      lat: c.lat + (Math.random() - 0.5) * 2 * c.spread,
      weight: c.w * (0.5 + Math.random()),
    });
  }
  return points;
}

function HeatmapScene() {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ref.current) return;
    const deck = new Deck({
      parent: ref.current,
      initialViewState: XIAN,
      controller: true,
      layers: [
        new HeatmapLayer({
          id: "heat",
          data: generateHeatPoints(2000),
          getPosition: (d: { lon: number; lat: number }) => [d.lon, d.lat],
          getWeight: (d: { weight: number }) => d.weight,
          radiusPixels: 32,
          intensity: 0.7,
          threshold: 0.05,
        }),
      ],
    });
    return () => deck.finalize();
  }, []);
  return <div ref={ref} className="h-full w-full" />;
}

// ---------------------------------------------------------------------------
// 场景 4 — ArcLayer 连线（合成供能关系）
// ---------------------------------------------------------------------------

function generateArcs(count: number): { from: [number, number]; to: [number, number]; value: number }[] {
  const arcs: { from: [number, number]; to: [number, number]; value: number }[] = [];
  for (let i = 0; i < count; i++) {
    arcs.push({
      from: [rand(BBOX.minLon, BBOX.maxLon), rand(BBOX.minLat, BBOX.maxLat)],
      to: [rand(BBOX.minLon, BBOX.maxLon), rand(BBOX.minLat, BBOX.maxLat)],
      value: rand(5, 100),
    });
  }
  return arcs;
}

function ArcScene() {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ref.current) return;
    const deck = new Deck({
      parent: ref.current,
      initialViewState: XIAN,
      controller: true,
      layers: [
        new ArcLayer({
          id: "arcs",
          data: generateArcs(120),
          getSourcePosition: (d: { from: [number, number] }) => d.from,
          getTargetPosition: (d: { to: [number, number] }) => d.to,
          getSourceColor: (d: { value: number }) =>
            d.value > 50 ? [255, 120, 60, 200] : [255, 160, 80, 160],
          getTargetColor: (d: { value: number }) =>
            d.value > 50 ? [80, 220, 255, 200] : [120, 200, 255, 160],
          strokeWidth: 2,
        }),
      ],
    });
    return () => deck.finalize();
  }, []);
  return <div ref={ref} className="h-full w-full" />;
}

// ---------------------------------------------------------------------------
// 宿主 — 场景切换
// ---------------------------------------------------------------------------

export default function Showcase({ scene }: { scene: number }) {
  if (scene === 1) return <TripsScene />;
  if (scene === 2) return <HeatmapScene />;
  if (scene === 3) return <ArcScene />;
  return <BuildingsScene />;
}
