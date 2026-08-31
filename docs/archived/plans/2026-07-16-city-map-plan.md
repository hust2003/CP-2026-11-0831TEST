# City Physical Map — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在浏览器中交互式展示 7 城市的物理模型（275K+ 建筑），悬停/点击查看属性，2D/3D 双模式切换，按类型/年代/供暖筛选着色。

**Architecture:** deck.gl (GPU 渲染建筑 3D + 热力 + 交互) 插在 MapLibre (路网 + 用地 + 底图) 之上，数据源为 composer 生成的 .pmtiles 静态文件 + meta.json。

**Tech Stack:** Next.js 16 App Router, deck.gl 9.x, MapLibre GL JS 4.x, pmtiles 3.x, d3-ease, Recharts (已有), Tailwind CSS v4

**Spec:** [docs/superpowers/specs/2026-07-16-city-map-design.md](../../superpowers/specs/2026-07-16-city-map-design.md)

---

## File Structure

```
# 新建
frontend/app/city/page.tsx                    ← 城市选择首页（/city）
frontend/app/city/[city]/page.tsx             ← 单城市地图页（/city/西安）
frontend/components/city/DeckGLMap.tsx         ← deck.gl + MapLibre 集成核心
frontend/components/city/BuildingTooltip.tsx   ← hover 弹窗
frontend/components/city/BuildingSidebar.tsx   ← click 侧边栏
frontend/components/city/PropertyTable.tsx     ← 建筑属性表
frontend/components/city/WeatherContext.tsx    ← 气候背景 Recharts 图
frontend/components/city/ControlPanel.tsx      ← 左上浮动控制面板
frontend/components/city/CityStatsBar.tsx      ← 底部统计条
frontend/components/city/Legend.tsx            ← 颜色图例
frontend/components/city/CitySelector.tsx      ← 下拉框 + 子序列匹配（首页用）
frontend/types/city.ts                         ← 城市相关类型定义
frontend/lib/city-data.ts                      ← meta.json / pmtiles 数据访问

# 修改
frontend/app/layout.tsx                        ← 或 TabNav，新增 "城市" tab
frontend/package.json                          ← 新增 deck.gl / maplibre-gl / pmtiles / d3-ease

# Python（composer 模块）
composer/tile.py                               ← 新增 tile 子命令
```

---

### Task 0: 安装依赖 + 类型定义

**前置：无**

- [ ] **0.1 安装前端依赖**

```bash
cd frontend && pnpm add @deck.gl/core @deck.gl/layers @deck.gl/geo-layers @deck.gl/mapbox maplibre-gl pmtiles d3-ease
pnpm add -D @types/geojson
```

- [ ] **0.2 创建 `frontend/types/city.ts`**

定义城市地图相关的 TypeScript 类型。核心类型：

```
CityMeta        ← meta.json 结构：city_name, population, total_floor_area,
                  weather (HDD/CDD, monthly_temps), electrity_prices 等
BuildingProps   ← 单栋建筑属性（feature.properties）：
                  building_type, era, n_floors, floor_area,
                  u_wall, u_roof, shgc, ach, is_heated
CitySummary     ← 城市列表摘要：name, population, floor_area, tile_count
ColorByMode     ← 'building_type' | 'era' | 'n_floors' | 'u_wall' | 'floor_area'
ViewMode        ← '2d' | '3d'
```

- [ ] **0.3 运行类型检查**

```bash
cd frontend && pnpm tsc --noEmit
```
期望：无新增类型错误（新文件通过 strict + noUncheckedIndexedAccess）。

- [ ] **0.4 创建 `frontend/lib/city-data.ts`**

封装城市数据读取。核心函数签名（伪代码）：

```
fetchCityMeta(city: string): Promise<CityMeta>
  → fetch(`/data/${city}/${city}_meta.json`)

fetchCitySummaries(): Promise<CitySummary[]>
  → fetch('/data/cities.json')  // 7 城摘要索引，composer tile 阶段生成

getPmtilesUrl(city: string): string
  → `/data/${city}/${city}.pmtiles`
```

- [ ] **0.5 Commit**

```bash
git add frontend/package.json frontend/pnpm-lock.yaml \
        frontend/types/city.ts frontend/lib/city-data.ts
git commit -m "feat(city-map): add dependencies and types for city map module"
```

---

### Task 1: composer tile 子命令（Python）

**前置：无**
**涉及：** `composer/tile.py`（新建）+ 可能修改 `composer/__main__.py`

- [ ] **1.1 检查 composer 现有 CLI 入口**

确认 `composer/__main__.py` 的子命令注册方式（argparse / click / typer），保持一致。

- [ ] **1.2 实现 `composer/tile.py`**

功能：将 gpkg 导出为 GeoJSON，调 tippecanoe 生成 .pmtiles。

伪代码：
```
def tile_city(city: str, output_dir: Path, public_dir: Path):
    gpkg = output_dir / city / f"{city}.gpkg"
    # 1. 用 geopandas 读 gpkg 三个图层，分别导出 GeoJSON（临时文件）
    # 2. 调 subprocess: tippecanoe -o output.pmtiles -L buildings:... -L roads:... -L landuse:...
    #    参数：--minimum-zoom=10 --maximum-zoom=18 --coalesce-densest-as-needed --drop-rate=0
    #    参数：--no-feature-limit --no-tile-size-limit
    # 3. 输出到 public_dir / city / {city}.pmtiles
    # 4. 复制 meta.json 到 public_dir / city / {city}_meta.json
    # 5. 更新 cities.json 索引（7 城摘要列表）
    # 6. 清理临时 GeoJSON
```

- [ ] **1.3 注册 `tile` 子命令**

在 `composer/__main__.py` 中添加 `tile` 子命令，参数：`city`（必填）+ `--public-dir`（默认 `frontend/public/data`）。

- [ ] **1.4 验证：西安瓦片生成**

```bash
uv run python -m composer tile 西安
pmtiles show frontend/public/data/西安/西安.pmtiles  # 检查元数据
```

期望：生成 .pmtiles，`pmtiles show` 显示 3 个 source-layer（buildings/roads/landuse），zoom 10-18。

- [ ] **1.5 Commit**

```bash
git add composer/tile.py composer/__main__.py
git commit -m "feat(composer): add tile subcommand for pmtiles generation"
```

---

### Task 2: CitySelector 首页 + /city 路由

**前置：Task 0、Task 1**
**涉及：** `app/city/page.tsx`、`components/city/CitySelector.tsx`

- [ ] **2.1 实现 `CitySelector.tsx`**

下拉搜索组件。子序列匹配：用户输入拼音首字母（`xa`→西安）或汉字子串（`安`→西安/济南）。

伪代码：
```
CitySelector:
  state: query, cities[], filtered[]
  UI: 输入框 + 下拉列表
  匹配逻辑:
    - 汉字匹配: city.name.includes(query)
    - 拼音匹配: pinyin_initials.includes(query.toLowerCase())
      （用硬编码拼音映射表，7 城而已，不需要 pinyin 库）
  每个下拉项显示: 城市名 + 人口 + 供热面积
  选中 → router.push(`/city/${city}`)
```

- [ ] **2.2 实现 `app/city/page.tsx`**

城市选择首页。"use client"，渲染 `CitySelector` + 简单的 hero 文案。

- [ ] **2.3 验证：城市搜索**

```bash
cd frontend && pnpm dev
# 浏览器打开 /city
# 输入 "xi" → 显示 "西安"
# 输入 "安" → 显示 "西安" "济南"
# 点击"西安" → 跳转 /city/西安
```

- [ ] **2.4 Commit**

```bash
git add frontend/app/city/page.tsx frontend/components/city/CitySelector.tsx
git commit -m "feat(city-map): add CitySelector and city index page"
```

---

### Task 3: DeckGLMap 核心渲染

**前置：Task 0**
**涉及：** `components/city/DeckGLMap.tsx`（新建）、`app/city/[city]/page.tsx`（新建）

这是整个功能的引擎——deck.gl `MVTLayer` 消费 pmtiles，`PolygonLayer` 渲染建筑，`MapboxOverlay` 插在 MapLibre 之上。

- [ ] **3.1 实现 `DeckGLMap.tsx`——MapLibre 底图初始化**

```
1. 创建 MapLibre 实例（useRef），挂到 DOM 容器
2. 导入 css: import 'maplibre-gl/dist/maplibre-gl.css'
3. 底图 style：road + landuse 图层从 pmtiles source 加载（MapLibre 原生处理）
4. 导航控件：map.addControl(new NavigationControl(), 'top-right')
```

- [ ] **3.2 实现 PMTiles → MVTLayer 桥接**

实现设计文档 §3.9 的桥接代码。核心：

```
1. new PMTiles(`/data/${city}/${city}.pmtiles`)
2. 自定义 fetch 函数：从 URL 解析 z/x/y → pmtiles.getTile(z, x, y) → Response
3. MVTLayer 配置 loadOptions.fetch 指向该函数
4. PolygonLayer 从 MVTLayer 的 data 消费 MVT features
```

- [ ] **3.3 实现 2D 建筑渲染（PolygonLayer）**

```
PolygonLayer:
  extruded: false (初始 2D)
  getFillColor: 按 building_type 分类着色（4 色 map）
  getLineColor: [50, 50, 50], getLineWidth: 1
  pickable: true
  autoHighlight: true
  highlightColor: [255, 255, 0, 200]
```

- [ ] **3.4 实现错误与加载状态**

按设计文档 §3.6：

```pseudo
if pmtiles 加载失败 → map 区域显示 ErrorCard（城市名 + 提示 + 返回首页链接）
if meta.json fetch 失败 → next.js notFound() → 404
if pmtiles 加载中 → 骨架屏（灰色矩形 + pulse 动画）
if 空城市 → 底图仍渲染（路网+用地），stats bar 全 0，tooltip 提示"暂无建筑数据"
```

实现：React `ErrorBoundary` 包裹 `DeckGLMap`；`useEffect` 中 try/catch pmtiles 初始化。

- [ ] **3.5 实现 Zoom 自适应：HeatmapLayer (<14) ↔ PolygonLayer (≥14)**

```
useEffect 监听 viewState.zoom:
  if zoom < 14:
    buildingLayer.visible = false
    heatmapLayer.visible = true
  else:
    buildingLayer.visible = true
    heatmapLayer.visible = false
```

- [ ] **3.6 实现 `app/city/[city]/page.tsx`**

```
- "use client"
- 读取 searchParams.city，显示顶部导航条（< CitySelector compact/>）
- 渲染 DeckGLMap
- 布局：flex row，左侧地图 flex-1，右侧侧边栏（预留，Task 4 填充）
```

- [ ] **3.7 验证：西安地图渲染**

```bash
cd frontend && pnpm dev
# /city/西安 → 地图显示，可拖动缩放
# zoom < 14 → 热力图
# zoom >= 14 → 单栋建筑，按类型着色
# 确认 200K+ 建筑不卡顿（60fps）
```

- [ ] **3.8 Commit**

```bash
git add frontend/components/city/DeckGLMap.tsx \
        frontend/app/city/[city]/page.tsx
git commit -m "feat(city-map): add DeckGLMap with MVTLayer + PolygonLayer + HeatmapLayer"
```

---

### Task 4: 交互——Tooltip + Sidebar

**前置：Task 3**

- [ ] **4.1 实现 `BuildingTooltip.tsx`**

```
- absolute 定位，跟随鼠标
- 内容：building_type, era, n_floors 楼层, floor_area
- DeckGLMap 的 onHover 回调传入 { object, x, y }
- 无 hover 时 visibility: hidden
```

- [ ] **4.2 实现 `PropertyTable.tsx`**

```
展示单栋建筑的全部属性：
  类型, 年代, 楼层, 建筑面积, 供暖面积,
  U值(墙), U值(顶), SHGC, ACH, 是否供暖
```

- [ ] **4.3 实现 `WeatherContext.tsx`**

```
Recharts LineChart:
  x: 月份 (1-12)
  y: 月均气温 (°C)
  数据来源：meta.json.weather.monthly_temps
```

- [ ] **4.4 实现能耗估算卡片**

```
公式: floor_area × HDD × U_wall × 24 / 1000 (kWh/年)
显示在 Sidebar 内 PropertyTable 下方
```

- [ ] **4.5 实现 `BuildingSidebar.tsx`**

```
- click 事件 → 选中建筑 → 侧边栏从右侧滑入 (width: 360px)
- 内容: PropertyTable + 能耗估算卡片 + WeatherContext
- 关闭按钮 / 点击地图空白 → 侧边栏滑出
```

- [ ] **4.6 集成到 DeckGLMap**

```
在 DeckGLMap 中:
  onHover → tooltip 状态更新
  onClick → sidebar 状态更新
  渲染 <BuildingTooltip> 和 <BuildingSidebar> 作为 DeckGLMap 的兄弟节点
```

- [ ] **4.7 验证交互**

```
/city/西安:
  hover 建筑 → tooltip 出现
  click 建筑 → 侧边栏滑入，显示属性和能耗
  click 空白 → 侧边栏关闭
  weather chart 显示 12 月气温
```

- [ ] **4.8 Commit**

```bash
git add frontend/components/city/BuildingTooltip.tsx \
        frontend/components/city/PropertyTable.tsx \
        frontend/components/city/WeatherContext.tsx \
        frontend/components/city/BuildingSidebar.tsx
git commit -m "feat(city-map): add tooltip, sidebar, property table, and energy estimate"
```

---

### Task 5: ControlPanel——筛选 + 着色切换

**前置：Task 3**

- [ ] **5.1 实现 `ControlPanel.tsx`——TypeFilter**

```
4 个 toggle button：住宅/商业/工业/公共
选中 → setFilter
传递给 DeckGLMap 的 getFillColor accessor：
  未选中类型 → fillColor = [0,0,0,0] (透明)
```

- [ ] **5.2 实现 EraFilter**

```
Slider: 年代范围 (1960-2025)
双向拖拽，选中范围外的建筑透明
```

- [ ] **5.3 实现 ColorBySelect**

```
下拉选项：按类型 / 按年代 / 按U值 / 按楼层
改变 colorAccessor:
  - 类型/年代 → 分类色 map
  - U值 → diverging lerpColor（绿→黄→红）
  - 楼层 → sequential（浅→深蓝）
```

- [ ] **5.4 实现 HeatedOnlyToggle**

```
开关 → 仅显示 is_heated === true 的建筑
```

- [ ] **5.5 集成到 page.tsx**

```
ControlPanel 固定在左上角，z-10，半透明背景
筛选状态提升到 page.tsx 级别（DeckGLMap 和 CityStatsBar 共享）
```

- [ ] **5.6 验证筛选**

```
切换 type toggle → 对应类型建筑消失/出现
拖动 era slider → 建筑按年代筛选
切换 ColorBy → 建筑颜色变化，图例同步更新（Task 7 做图例）
```

- [ ] **5.7 Commit**

```bash
git add frontend/components/city/ControlPanel.tsx
git commit -m "feat(city-map): add ControlPanel with type/era/color/heating filters"
```

---

### Task 6: 3D 模式

**前置：Task 3**

- [ ] **6.1 实现 2D ↔ 3D 切换**

在 ControlPanel 中加入 `ModeSwitch`（或独立组件）。

```
切换逻辑：
  setViewMode('2d' | '3d')
  → PolygonLayer props 更新:
      extruded: mode === '3d'
      getElevation: mode === '3d' ? n_floors * 3 : 0
  → transitions: { getElevation: { duration: 600, easing: easeCubicInOut } }
```

- [ ] **6.2 配置 3D 材质**

```
material: {
  ambient: 0.6,
  diffuse: 0.4,
  shininess: 32,
  specularColor: [60, 60, 60],
}
```

光照默认由 deck.gl 的 `LightingEffect` + `DirectionalLight` + `AmbientLight` 提供。

- [ ] **6.3 添加相机控制**

```
3D 模式启用 deck.gl controller（dragRotate, keyboard），允许旋转视角
2D 模式禁用，由 MapLibre 接管
```

- [ ] **6.4 验证 3D**

```
切换 3D → 建筑挤出 (n_floors×3m)，有光照明暗
旋转视角（dragRotate）→ 可看到建筑侧面
切换回 2D → 平滑回到平面，无闪烁
```

- [ ] **6.5 Commit**

```bash
git add frontend/components/city/DeckGLMap.tsx  # 3D 逻辑在此
git commit -m "feat(city-map): add 3D mode with extrusion, lighting, and smooth transitions"
```

---

### Task 7: 润色——StatsBar + Legend

**前置：Task 5**

- [ ] **7.1 实现 `CityStatsBar.tsx`**

```
底部横条，显示当前筛选范围内的统计：
  - 建筑数量 (count)
  - 平均 U 值 (avg u_wall)
  - 平均楼层 (avg n_floors)
  - 供暖覆盖率 (% heated)

计算方式：用 @turf/turf 在视口内聚合可见要素
或从 deck.gl picking 结果中聚合（更简单）
```

- [ ] **7.2 实现 `Legend.tsx`**

```
根据当前 ColorBy 模式显示对应图例：
  - 分类着色 → 离散色块 + 标签
  - 连续着色 → 渐变条 + min/max 标签
```

- [ ] **7.3 验证润色**

```
/city/西安:
  筛选后底部统计条自动更新
  切换 ColorBy → 图例同步变化
  U值着色时图例显示渐变条
```

- [ ] **7.4 Commit**

```bash
git add frontend/components/city/CityStatsBar.tsx \
        frontend/components/city/Legend.tsx
git commit -m "feat(city-map): add CityStatsBar and Legend for polish"
```

---

### Task 8: 导航集成 + 7 城部署

**前置：Task 1–7 全部完成**

- [ ] **8.1 将 /city 加入 TabNav**

在 `TabNav.tsx` 中新增第 6 个 tab：`{ label: "城市", href: "/city" }`。

- [ ] **8.2 主页入口优化**

可选：在 `app/page.tsx` 首页模块卡片中新增 "城市物理地图" 卡片，链接 `/city`。

- [ ] **8.3 生成全部 7 城 pmtiles**

```bash
for city in 沈阳 西安 济南 乌海 酒泉 武汉 成都; do
  uv run python -m composer tile $city
done
```

- [ ] **8.4 验证 7 城**

```
/city → 7 城可选
每个城市页面正常渲染：
  沈阳 / 西安 / 济南 / 乌海 / 酒泉 / 武汉 / 成都
快速抽查 3 城：西安 (最大)，乌海 (最小)，酒泉 (特殊气候)
```

- [ ] **8.5 性能检查**

```
1. pmtiles 文件总大小（7 城）
2. 西安首次加载时间（FCP / LCP）
3. 切换着色方案响应时间
4. 2D ↔ 3D 过渡帧率
```

- [ ] **8.6 运行全量类型检查**

```bash
cd frontend && pnpm tsc --noEmit
```

期望：无错误。

- [ ] **8.7 Commit**

```bash
git add frontend/components/nav/TabNav.tsx frontend/app/page.tsx
git commit -m "feat(city-map): integrate city map into navigation and deploy 7 cities"
```

---

## Task Dependency Graph

```
Task 0 (deps + types) ──┬── Task 1 (composer tile, Python)
                        │
                        ├── Task 2 (CitySelector) ← depends on Task 0
                        │
                        ├── Task 3 (DeckGLMap)    ← depends on Task 0
                        │     ├── Task 4 (Tooltip + Sidebar) ← depends on Task 3
                        │     ├── Task 5 (ControlPanel)      ← depends on Task 3
                        │     └── Task 6 (3D Mode)           ← depends on Task 3
                        │           └── Task 7 (StatsBar + Legend) ← depends on Task 5
                        │
                        └── Task 8 (Nav + 7-city deploy) ← depends on ALL
```

Task 1（Python）与 Task 2-7（前端）可并行。Task 2、3、4、5 之间尽量独立以减少等待。

---

## Verification Checklist

最终验证清单：

- [ ] `uv run python -m composer tile 西安` 成功生成 .pmtiles 和 meta.json
- [ ] `pnpm tsc --noEmit` 零错误
- [ ] /city 页面 7 城可搜索（拼音/汉字均可）
- [ ] /city/西安 地图正常渲染，200K+ 建筑不卡顿
- [ ] zoom <14 热力图，zoom ≥14 单栋建筑
- [ ] hover → tooltip，click → sidebar + 属性表 + 能耗
- [ ] 筛选器（类型/年代/供暖）正常工作
- [ ] 着色切换（类型/年代/U值/楼层）正常工作
- [ ] 2D ↔ 3D 切换平滑无闪烁
- [ ] 底部统计条 + 图例随筛选和着色同步更新
- [ ] WeatherContext 显示 12 月气温
- [ ] 7 城全部可访问
