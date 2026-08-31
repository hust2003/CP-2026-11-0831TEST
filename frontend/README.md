# ThermaNexus — 前端

城镇供热源荷匹配闭环寻优平台（温故知新 · ThermaNexus）的 Next.js 16 前端。纯展示 + 交互，所有计算在 FastAPI 后端完成。

## 快速开始

```bash
npm install
npm run dev     # http://localhost:3000
```

后端需先启动（唯一后端服务）：`uv run uvicorn orchestration.api.main:app --reload`（默认 `http://localhost:8002`）。

## 目录结构

```
frontend/
├── app/                    # App Router 页面
│   ├── layout.tsx          # 根 layout + metadata
│   ├── page.tsx            # 首页（导航 hub）
│   ├── scenario/           # 场景管理
│   ├── optimize/           # 优化计算
│   ├── dashboard/          # 结果仪表盘
│   ├── mpc/                # MPC 演示
│   ├── city/               # 3D 城市地图（deck.gl + MapLibre GL JS）
│   │   ├── [city]/         # 单城市动态路由
│   │   └── ...
│   └── dev/                # 开发/调试面板
├── components/             # 组件
│   ├── charts/             # 可视化图表（Recharts，10 组件含 index）
│   ├── network/            # 管网编辑（Cytoscape.js）+ 流动画（WebGPU）
│   ├── mpc/                # MPC 仪表盘 + 回放 + ThermasimView
│   ├── llm/                # LLM 对话 + ToolCallCard
│   ├── city/               # 3D 城市（DeckGLMap, BuildingSidebar, ControlPanel 等）
│   └── nav/                # TabNav + LLMDrawer
├── lib/                    # API 客户端 + 工具
│   ├── api.ts              # 后端通信唯一入口
│   ├── city-data.ts        # 城市静态数据（gpkg/meta.json）
│   ├── onnx.ts             # ONNX Runtime Web 封装
│   ├── llm.ts              # LLM function calling loop
│   └── scenario-tools.ts   # tool definitions (Zod)
├── types/                  # TypeScript 接口（与后端手动同步）
│   ├── scenario.ts         # 优化契约（↔ orchestration/api/schemas.py）
│   └── city.ts             # 城市地图契约（↔ contracts/physical.py）
└── public/                 # 静态资源
```

## 技术栈

| 技术 | 用途 |
|------|------|
| Next.js 16 (App Router) | 框架 |
| React 19 | UI |
| Recharts | 声明式图表 |
| Cytoscape.js | 管网拓扑编辑 |
| WebGPU / Canvas | 管段粒子流动画 |
| deck.gl + MapLibre GL JS | 3D 城市可视化 |
| ONNX Runtime Web | 浏览器端 NN 推理 |
| PMTiles | 矢量瓦片协议 |
| Tailwind CSS 4 | 样式 |
| ESLint | 代码检查 |

## 环境变量

| 变量 | 用途 | 默认值 |
|------|------|--------|
| `NEXT_PUBLIC_API_URL` | FastAPI 后端地址（orchestration 唯一后端） | `http://localhost:8002` |

## 开发约定

- `tsc --noEmit` 零错误
- `@/lib/api.ts` 是所有后端通信的唯一入口（不直接 fetch）
- 组件纯函数：`(props) => JSX`，不直接 fetch
- `types/scenario.ts` 与 `orchestration/api/schemas.py` 手动同步（snake_case ↔ camelCase）
- `types/city.ts` 与 `contracts/physical.py` + composer gpkg/meta.json schema 同步
- NetworkEditor ↔ FlowAnimation 通过 page state 通信，不直接 import

## 上下文文档

- [frontend/CLAUDE.md](CLAUDE.md) — 页面、组件、lib/ 与 types/ 开发指南（单一根级文档，二级 CLAUDE.md 已合并）
