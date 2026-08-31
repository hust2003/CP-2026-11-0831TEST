"use client";

import { useState } from "react";
import dynamic from "next/dynamic";

// deck.gl 有 WebGL 依赖 — 仅客户端加载
const Showcase = dynamic(() => import("./showcase"), { ssr: false });

const SCENES = [
  "3D 建筑夜景色",
  "Trips 轨迹动画",
  "Heatmap 热力分布",
  "Arc 供能连线",
];

/**
 * deck.gl 高级视觉展示页 —— 独立于主应用（零项目模块 import），
 * 仅 Chrome 可看（deck.gl 9 shader 在本项目其余浏览器渲染失败）。
 */
export default function DeckShowcasePage() {
  const [scene, setScene] = useState(0);

  return (
    <main className="flex h-screen w-screen flex-col bg-[#0b1020] text-slate-200">
      <header className="flex items-center justify-between border-b border-slate-800 px-4 py-2">
        <h1 className="text-sm font-medium">deck.gl 高级视觉展示</h1>
        <span className="text-xs text-slate-500">
          deck.gl 9.3.7 · 本地 pmtiles · 仅 Chrome 可看
        </span>
      </header>

      <div className="flex flex-1 overflow-hidden">
        <nav className="flex w-44 flex-col gap-1 border-r border-slate-800 p-2">
          {SCENES.map((name, i) => (
            <button
              key={name}
              onClick={() => setScene(i)}
              className={`rounded px-3 py-2 text-left text-xs transition-colors ${
                scene === i
                  ? "bg-slate-700 text-white"
                  : "text-slate-400 hover:bg-slate-800 hover:text-slate-200"
              }`}
            >
              {name}
            </button>
          ))}
        </nav>

        <div className="flex-1">
          <Showcase scene={scene} />
        </div>
      </div>
    </main>
  );
}
