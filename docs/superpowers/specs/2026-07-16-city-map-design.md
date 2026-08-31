# City Physical Map — Frontend Design

**Data date**: 2026-07-16
**Status**: Approved — ready for implementation plan

---

## 0. Overview

在浏览器中交互式展示 composer 产出的城市物理模型。用户可悬停/点击建筑查看属性，按类型/年代/供暖筛选，在 2D 和 3D 模式间切换。

**渲染引擎：deck.gl 主渲染 + MapLibre 底图**。deck.gl 负责建筑 3D / 热力图 / 交互（GPU picking），MapLibre 负责路网 / 用地 / 底图标签。选型理由见 §7.1。

---

## 1. Architecture

```
                        ┌─ static file server ─┐
composer ─→ .pmtiles ──→│  Next.js public/      │──→ deck.gl (建筑3D + 热力 + 交互)
composer ─→ meta.json ─→│                       │──→ MapLibre GL JS (路网 + 用地 + 底图)
                         └──────────────────────┘
```

- **零后端计算**——矢量瓦片为静态文件，HTTP Range Request 按需加载
- **meta.json** 由 Next.js `getStaticProps` 在服务端读取，首屏 SSR
- deck.gl 通过 `MVTLayer` 消费 pmtiles 中的建筑 MVT 瓦片，路网/用地层由 MapLibre 原生处理
- 唯一新增的后端工作：composer 输出阶段多一步 `gpkg → pmtiles` 转换

---

## 2. Data Pipeline

### 2.1 瓦片生成

composer 新增子命令：

```bash
uv run python -m composer tile 西安
```

内部调用 `tippecanoe`：

```
tippecanoe \
  -o data/composed/西安/西安.pmtiles \
  -L buildings:data/composed/西安/buildings.geojson \
  -L roads:data/composed/西安/roads.geojson \
  -L landuse:data/composed/西安/landuse.geojson \
  --minimum-zoom=10 --maximum-zoom=18 \
  --coalesce-densest-as-needed \
  --drop-rate=0 \
  --no-feature-limit \
  --no-tile-size-limit
```

- `--coalesce-densest-as-needed`：密集区域合并相邻同属性 feature 而非丢弃（保留市中心高楼）
- `--drop-rate=0`：buildings 层不丢弃任何 feature，geometry 精度由 zoom 层级自然控制
- 路网和用地图层属性少、面积大，默认参数即可，无需特殊处理

tippecanoe 通过 `pip install tippecanoe` 或系统包安装。中间 GeoJSON 由 geopandas 从 gpkg 导出（临时文件，瓦片生成后删除）。

### 2.2 文件布局

```
data/composed/西安/
  西安.gpkg              ← 原始数据（composer 产出）
  西安_meta.json         ← 天气/价格/人口（composer 产出）
  西安.pmtiles           ← 矢量瓦片（tile 子命令产出）

frontend/public/data/    ← 软链接或 cp → data/composed/
  西安/
    西安.pmtiles
    西安_meta.json
  成都/
    ...
```

`meta.json` 和 `.pmtiles` 都放 `public/data/`，Next.js 直接静态 serve：

- `GET /data/西安/西安.pmtiles` → 矢量瓦片
- `GET /data/西安/西安_meta.json` → 城市元数据（SSR 期间 self-fetch）

注意：`data/composed/` 在 `.gitignore` 中，构建前需确保软链接存在或文件已复制。

### 2.3 .pmtiles 属性保留

tippecanoe 默认保留所有 feature properties，缩放时属性合并策略：

| zoom < 14 | 抽稀合并，数值取均值、类别取众数 |
| zoom ≥ 14 | 完整几何 + 完整属性 |

---

## 3. Frontend Components

### 3.1 新增依赖

```json
{
  "dependencies": {
    "@deck.gl/core": "^9.x",
    "@deck.gl/layers": "^9.x",
    "@deck.gl/geo-layers": "^9.x",
    "@deck.gl/mapbox": "^9.x",
    "maplibre-gl": "^4.x",
    "pmtiles": "^3.x",
    "@turf/turf": "^7.x",
    "recharts": "^2.x",
    "d3-ease": "^3.x"
  },
  "devDependencies": {
    "@types/geojson": "^7946.x"
  }
}
```

| 包 | 角色 |
|---|---|
| `@deck.gl/core` + `@deck.gl/layers` | 核心渲染：`PolygonLayer`（建筑 3D 挤出）、`GeoJsonLayer` |
| `@deck.gl/geo-layers` | `MVTLayer`：直接消费 pmtiles 中的 MVT 二进制 |
| `@deck.gl/mapbox` | `MapboxOverlay`：将 deck.gl 图层插在 MapLibre 之上 |
| `maplibre-gl` | 底图渲染（路网 + 用地 + 标签），deck.gl 的 underlay |
| `pmtiles` | JS SDK：HTTP Range 读取，桥接给 MVTLayer |
| `@turf/turf` | 客户端空间计算（视口内聚合统计） |
| `recharts` | 侧边栏图表（已有） |

### 3.2 组件树

```
pages/index.tsx                      ← 首页: CitySelector 城市选择入口
  └─ CitySelector                    ← 下拉框 + 子序列匹配，跳转 /city/[city]

pages/city/[city].tsx               ← SSR: 读取 meta.json，渲染首屏概要
  ├─ CitySelector (compact)          ← 顶部紧凑版，可切换城市
  └─ CityMapView                     ← CSR: 地图容器
       ├─ MapLibreBasemap            ← MapLibre 实例（路网 + 用地 + 标签）
       │    └─ DeckGLOverlay         ← MapboxOverlay: deck.gl 插入
       │         ├─ BuildingLayer     ← PolygonLayer (extruded=2D/3D)
       │         │                     autoHighlight + pickable 内置高亮
       │         └─ HeatmapLayer      ← deck.gl HeatmapLayer (zoom<14)
       ├─ BuildingTooltip            ← hover 弹窗，absolute 跟随鼠标
       ├─ BuildingSidebar            ← click 侧边详情
       │    ├─ PropertyTable          ← 该栋全部属性
       │    └─ WeatherContext         ← 城市气候背景（Recharts）
       ├─ ControlPanel               ← 左上浮动面板
       │    ├─ ModeSwitch             ← 2D ↔ 3D
       │    ├─ TypeFilter             ← 住宅/商业/工业/公共 toggle
       │    ├─ EraFilter              ← 年代 slider
       │    ├─ ColorBySelect          ← 按类型/年代/U值/楼层着色
       │    └─ HeatedOnlyToggle       ← 仅看供暖建筑
       ├─ CityStatsBar               ← 底部统计条
       │    ├─ BuildingCount, AvgUValue, AvgFloors, HeatingCoverage
       │    └─ 筛选后自动更新
       └─ Legend                      ← 颜色图例
```

### 3.3 2D / 3D 双模式

deck.gl `PolygonLayer` 的 `extruded` 属性控制 2D/3D，切换不重载数据、不闪烁。`transitions` 提供平滑动画：

```typescript
import { easeCubicInOut } from 'd3-ease';

const buildingsLayer = new PolygonLayer({
  id: 'buildings',
  data: mvtData,
  // 2D/3D 一键切换
  extruded: mode === '3d',
  getElevation: d => mode === '3d' ? d.properties.n_floors * 3 : 0,
  getFillColor: d => colorAccessor(d.properties),
  getLineColor: [50, 50, 50],
  getLineWidth: 1,
  // 3D 材质
  material: {
    ambient: 0.6,
    diffuse: 0.4,
    shininess: 32,
    specularColor: [60, 60, 60],
  },
  // 平滑过渡动画（高度 + 颜色）
  transitions: {
    getElevation: { duration: 600, easing: easeCubicInOut },
    getFillColor: { duration: 400 },
  },
  pickable: true,
  autoHighlight: true,
  highlightColor: [255, 255, 0, 200],
});
```

| 模式 | 建筑图层 | 路网 / 用地 / 底图 |
|------|---------|-------------------|
| 2D | `extruded: false`, 平面填充色 | MapLibre 不变 |
| 3D | `extruded: true`, height=n_floors×3, 光照材质 | MapLibre 不变 |

路网和用地图层始终由 MapLibre 渲染，模式切换不涉及它们。

### 3.4 关键交互

**悬停高亮**

deck.gl GPU picking——不触发 CPU 重绘：

```typescript
// PolygonLayer 配置
pickable: true,
autoHighlight: true,  // 内置：hover → 高亮，GPU 端完成
highlightColor: [255, 255, 0, 200],

// DeckGL 回调
const handleHover = ({ object, x, y }) => {
  if (object) {
    setHoveredBuilding(object.properties);  // 更新 tooltip 内容
    setTooltipPos({ x, y });                // 更新 tooltip 位置
  } else {
    setHoveredBuilding(null);
  }
};
```

**点击侧边栏**

```typescript
const handleClick = ({ object }) => {
  if (object) {
    setSelectedBuilding(object.properties);
    // 侧边栏滑入，显示属性表 + 能耗估算
  }
};
```

侧边栏内容：
- 属性表：类型、年代、楼层、面积、U值、SHGC、ACH
- 能耗估算卡片：基于 `floor_area × HDD × U_wall × 24 / 1000` 粗略计算年度供暖能耗（kWh）
- 城市气候背景：该城市 12 月气温折线图（Recharts，数据来自 meta.json）

**筛选联动**

deck.gl `getFillColor` / `getElevation` 是 JS 函数，直接闭包捕获筛选状态，性能优于 MapLibre expression 的动态插值：

```typescript
getFillColor: (d) => {
  if (heatingOnly && !d.properties.is_heated) return [0, 0, 0, 0]; // 透明
  return colorByType(d.properties.building_type);
},
```

筛选器改变 → layer 自动更新 → 底部统计条重算（turf 聚合视口内可见要素）。

**着色切换**

ColorBySelect 改变 → 更新 `colorAccessor` 函数引用 → deck.gl 自动 diff 并重绘受影响的 attribute，不重新上传几何数据。

### 3.5 性能策略

deck.gl 依托 WebGL2 GPU 渲染管线，性能上限远高于 MapLibre 的 CPU 抽稀：

| 场景 | 策略 |
|------|------|
| zoom < 14 | 建筑切换为 `HexagonLayer` / `HeatmapLayer`（GPU 聚合），不渲染单栋 |
| zoom ≥ 14 | 单栋 `PolygonLayer`，MVTLayer 仅加载视口内瓦片 |
| 视口内 >5000 栋 | deck.gl 自动 LOD + GPU instancing，60fps 无压力 |
| 275K 栋全城 | 瓦片化后每帧实际渲染 ≤5000 栋（视口裁剪） |
| meta.json | SSR 首屏，不占客户端主线程 |
| .pmtiles | HTTP Range，首次 ~500KB，后续增量 <100KB/帧 |
| Recharts 图表 | 只在侧边栏打开时渲染（lazy） |

deck.gl `transitions` 的着色切换、3D 切换均为 WebGL uniform 变化，不重新上传几何，延迟 < 1 帧。

### 3.6 错误与加载状态

| 状态 | 处理方式 |
|------|---------|
| pmtiles 加载失败 | 地图区域显示错误提示卡片，含城市名 + "瓦片数据不可用"，提供返回首页链接 |
| meta.json 读取失败 | `getStaticProps` 返回 `notFound: true` → Next.js 404 页面 |
| pmtiles 加载中 | 地图区域显示骨架屏（灰色矩形 + 脉动动画），与地图等比例 |
| MVTLayer 瓦片渐进加载 | deck.gl 原生行为：瓦片到达即渲染，无需额外处理 |
| 空城市（无建筑数据） | 底图可见（路网+用地），底部统计条全为 0，空状态提示"该城市暂无建筑数据" |

实现要点：
- 用 React `ErrorBoundary` 包裹 `DeckGLMap`，捕获初始化异常
- pmtiles 加载在 `useEffect` 中 try/catch，失败即 setError

### 3.7 着色策略

deck.gl accessor 函数比 MapLibre expression 更灵活：直接写 JS，无需 expression DSL：

```typescript
// 分类着色（类型）—— accessor 直接返回 RGB
const CATEGORY_COLORS = {
  residential: [76, 154, 140],
  commercial: [232, 125, 75],
  industrial: [123, 94, 167],
  public: [59, 140, 199],
};
getFillColor: d => CATEGORY_COLORS[d.properties.building_type] || [204, 204, 204];

// 连续着色（U值：0.2–3.0 W/m²K → 绿→黄→红）
getFillColor: d => {
  const u = d.properties.u_wall;
  if (u <= 1.0) return lerpColor([26, 152, 80], [254, 224, 139], (u - 0.2) / 0.8);
  return lerpColor([254, 224, 139], [215, 48, 39], (u - 1.0) / 2.0);
};
```

| 着色维度 | 类型 | 值域 | 色阶 |
|---------|------|------|------|
| building_type | 分类 | 4 类 | qualitative（固定 4 色） |
| era | 分类 | 5–6 段 | qualitative |
| n_floors | 连续 | 1–40 | sequential（浅→深蓝） |
| u_wall / u_roof | 连续 | 0.2–3.0 | diverging（绿→黄→红） |
| floor_area | 连续 | 50–50000 | sequential（浅→深紫） |

图例需感知当前着色维度：分类着色用离散色块列表，连续着色用渐变条。

### 3.8 样式与容器

```typescript
// DeckGLMap.tsx 顶部
import 'maplibre-gl/dist/maplibre-gl.css';
```

```css
/* MapLibre 容器（deck.gl 自动插入到此容器上方） */
#maplibre-container {
  width: 100%;
  height: calc(100vh - 64px); /* 减去 CitySelector 高度 */
}
```

deck.gl `DeckGL` 通过 `MapboxOverlay` 插入 MapLibre，无需额外容器。Canvas 由 deck.gl 自动管理，z-index 高于 MapLibre 的 WebGL canvas。`DeckGL` 组件的 `controller` 设为 `false`（由 MapLibre 接管地图导航）。

### 3.9 MVTLayer ↔ pmtiles 桥接

deck.gl `MVTLayer` 默认按 `{z}/{x}/{y}` URL 模板请求 MVT 瓦片。接入 pmtiles 需要自定义 `loadOptions.fetch`，将 URL 解析为 tile 坐标后调 `PMTiles.getTile()`：

```typescript
import { PMTiles } from 'pmtiles';
import { MVTLayer } from '@deck.gl/geo-layers';
import { MVTLoader } from '@loaders.gl/mvt';

// 1. 初始化 pmtiles 实例
const pmtiles = new PMTiles(`/data/${city}/${city}.pmtiles`);

// 2. 自定义 fetch：拦截 MVT 请求，转发给 pmtiles SDK
function pmtilesFetch(url: string): Promise<Response> {
  // url 格式: "{z}/{x}/{y}"（MVTLayer data 属性值）
  const match = url.match(/^(\d+)\/(\d+)\/(\d+)$/);
  if (!match) throw new Error(`Unexpected tile URL: ${url}`);
  const [, z, x, y] = match;
  const tile = pmtiles.getTile(+z, +x, +y);
  // getTile 可能返回 Promise（async PMTiles）或同步结果
  return Promise.resolve(tile).then(result => new Response(result.data));
}

// 3. MVTLayer 配置
const mvtLayer = new MVTLayer({
  id: 'buildings-mvt',
  data: '{z}/{x}/{y}', // 模板字符串，MVTLayer 自动替换 z/x/y
  loaders: [MVTLoader],
  loadOptions: {
    fetch: { 'text/plain': pmtilesFetch },
  },
  // ...
});
```

关键点：
- `PMTiles` 构造函数接受 URL 或 ArrayBuffer，浏览器端用 URL（HTTP Range）
- `getTile()` 返回 `{ data: ArrayBuffer }`，包装为 `Response` 对象即可被 MVTLayer 消费
- `MVTLoader` 来自 `@loaders.gl/mvt`（deck.gl 已依赖此包），负责解析 MVT 二进制 → GeoJSON features
- 路网/用地层不需要经过 MVTLayer —— 由 MapLibre 原生加载同一份 pmtiles source

---

## 4. API / Data Access

### 4.1 Static（本地 public/，无需后端）

| 端点 | 内容 |
|------|------|
| `GET /data/{city}/{city}.pmtiles` | 矢量瓦片（Next.js public/ 静态文件） |
| `GET /data/{city}/{city}_meta.json` | 城市元数据（SSR 期间 self-fetch） |

### 4.2 Next.js 数据流

meta.json 在 `getStaticProps` 构建期通过 `fetch` self-fetch（`localhost` 在构建期可用，或使用 `getServerSideProps`）：

```typescript
// pages/city/[city].tsx
export async function getStaticProps({ params }) {
  const base = process.env.NEXT_PUBLIC_BASE_URL || 'http://localhost:3000';
  const res = await fetch(`${base}/data/${params.city}/${params.city}_meta.json`);
  if (!res.ok) return { notFound: true };
  const meta = await res.json();
  return { props: { meta, city: params.city }, revalidate: 3600 };
}

export async function getStaticPaths() {
  return {
    paths: ['沈阳','西安','济南','乌海','酒泉','武汉','成都'].map(c => ({params:{city:c}})),
    fallback: false,
  };
}
```

若构建期 self-fetch 不可行（CI 环境），退化为 `getServerSideProps` 直接从文件系统读（本地部署可用）：

```typescript
export async function getServerSideProps({ params }) {
  const fs = await import('fs');
  const path = `data/composed/${params.city}/${params.city}_meta.json`;
  if (!fs.existsSync(path)) return { notFound: true };
  const meta = JSON.parse(fs.readFileSync(path, 'utf-8'));
  return { props: { meta, city: params.city } };
}
```

---

## 5. Implementation Phases

### Phase A: Tile Generation
- composer 新增 `tile` 子命令（调 tippecanoe）
- 输出验证：.pmtiles 文件可用 `pmtiles show` 检查

### Phase B: Base Map + deck.gl Integration
- `DeckGLMap.tsx`：初始化 MapLibre + deck.gl `MapboxOverlay`
- `MVTLayer` 桥接 pmtiles：自定义 tile loader 从 `PMTiles.getTile()` 读 MVT ArrayBuffer
- 建筑 `PolygonLayer`（2D 模式，building_type 分类着色）
- 路网 / 用地层由 MapLibre 原生处理
- **验证**：200K+ 栋城市 60fps 稳定渲染

### Phase C: Interaction
- BuildingTooltip（hover，GPU picking + absolute 定位）
- BuildingSidebar（click）+ PropertyTable + 能耗估算
- ControlPanel 基础版（type filter + color select）

### Phase D: 3D Mode
- `PolygonLayer.extruded: true` + `getElevation` (n_floors×3)
- 材质配置（ambient/diffuse/shininess）
- ModeSwitch → transitions 平滑动画
- **验证**：2D ↔ 3D 切换无闪烁，过渡动画 .ttf=.6s

### Phase E: Polish
- zoom < 14 → `HeatmapLayer` / `HexagonLayer` 自动切换（deck.gl GPU 聚合）
- CityStatsBar + 筛选联动
- WeatherContext Recharts 图表
- Legend 图例

### Phase F: 7 City Deploy
- 生成全部 7 城 pmtiles
- 首页城市选择入口
- 性能调优（瓦片精度、数据传输量、首次加载时间）

---

## 6. Dependencies Summary

| 包 | 用途 |
|---|---|
| `@deck.gl/core` `@deck.gl/layers` `@deck.gl/geo-layers` `@deck.gl/mapbox` | GPU 渲染管线：3D 建筑 / 热力 / 交互 |
| `maplibre-gl` | 底图渲染（路网 + 用地 + 标签） |
| `pmtiles` | 矢量瓦片 JS SDK（HTTP Range 读取，桥接 MVTLayer） |
| `@turf/turf` | 客户端空间计算 |
| `recharts` | 侧边栏图表（已有） |
| `tippecanoe` | CLI 瓦片生成（composer 阶段） |

---

## 7. Decisions

### 7.1 渲染引擎选型：deck.gl vs MapLibre-only

| 维度 | MapLibre-only | deck.gl + MapLibre (选择) |
|------|--------------|---------------------------|
| 3D 光照 | 单光源，无 AO | 多光源 + 自定义 material |
| 大量建筑 (275K) | CPU 抽稀（tippecanoe 预处理） | GPU LOD + instancing，60fps |
| hover 高亮 | `setFeatureState` → 重绘整层 | GPU picking，零重绘 |
| 着色切换 | `setPaintProperty` → 重新编译 shader | accessor 函数 diff，uniform 变化 |
| 2D↔3D 过渡 | `removeLayer` + `addLayer`，会闪烁 | `extruded` 开关 + transitions，平滑 |
| 热力图 (zoom<14) | CPU 栅格，275K 点吃力 | GPU `HeatmapLayer`，3-5x 快 |
| pmtiles 兼容 | 原生 | 需 ~50 行桥接代码（MVTLayer + pmtiles SDK） |
| Bundle | ~200KB | ~450KB (~80KB gzipped 增量) |

**决策**：deck.gl 主渲染 + MapLibre 底图。250KB bundle 增量换取 3D 效果、交互流畅度、着色切换性能的质变。pmtiles 桥接成本低（~50 行），一次投入无后续重构风险。

**触发重新评估的条件**：pmtiles 2.0 协议变更使 MVTLayer 桥接复杂化；或 deck.gl 9.x → 10.x 出现破坏性 API 变更。

### 7.2 其他决策

| 问题 | 决定 |
|------|------|
| 瓦片文件托管 | 本地 Next.js `public/` 目录，不引入 CDN |
| 城市选择 | 下拉框 + 子序列匹配（输入 "xi" 匹配 "西安"） |
| 能耗估算 | 简化公式 `floor_area × HDD × U_wall × 24 / 1000`，先跑通，后续可接 1R1C |

## 8. City Selector UI

```
┌──────────────────────────┐
│  🔍  西安          ▾     │   ← 输入框，实时过滤
│──────────────────────────│
│  西安  1218万  4.4亿m²   │   ← 下拉项：城市名 + 人口/供热面积摘要
│  成都  2094万  6361万m²  │
│  ...                     │
└──────────────────────────┘
```

子序列匹配：用户输入拼音首字母（`xa` → 西安）或汉字子串（`安` → 西安/济南）均可命中。
