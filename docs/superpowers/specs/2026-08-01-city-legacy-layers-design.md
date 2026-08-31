# City 地图渲染 legacy 存量供热资产图层

> Date: 2026-08-01 | Status: approved (brainstorming) | Scope: 前端 city 地图 + composer meta 摘要

## 1. Context

composer legacy 全链路已交付（`composer legacy 西安` 生成存量一级/二级管网、既有热源、换热站，
`tile.py` 已支持多 gpkg 合并）。**spec 范围外后置项**：前端 city 地图尚未渲染 legacy 图层。
pmtiles 已带 4 个 source-layer（existing_primary_pipes / existing_secondary_pipes /
existing_sources / substations），前端 city 组件 + types/city.ts + 图层样式待做。

### 已验证事实（2026-08-01，西安实测）

- `composer legacy 西安` 产物：17 条一级管（DN1000，单管 ~160 MW）、39 个 (zone×tech) 热源
  条目（coal_chp/gas_boiler/coal_boiler 构成拆分）、1943 换热站、`coverage_pct: 84.8`。
- 重建后的 `西安.pmtiles`（366.6 MB）经 MVT 扫描确认包含：**buildings / landuse /
  existing_primary_pipes / existing_sources / substations**。
- **existing_secondary_pipes 被 tippecanoe 丢弃**——二级网是零长线段
  （`LineString([(0,0),(0,0)]`，[legacy_generator.py](../../../composer/legacy_generator.py) 已知简化），
  458,955 条全部未进入瓦片。→ 二级网不可渲染，**本次范围外**（顺手更新生成器注释）。

## 2. Goals / Non-goals

**Goals**
- city 地图渲染 3 个 legacy 图层：一级管网（线）、既有热源（点）、换热站（点）
- ControlPanel「既有管网」总开关，仅对含 legacy 资产的城市显示
- 热源/换热站点支持 hover tooltip（技术类型 + 容量 MW），答辩可指向讲解
- composer 侧把 legacy 存在性物化进 `{city}_meta.json`（架构：composer 是唯一数据注入点）

**Non-goals**
- 二级网渲染（零长线已丢，几何修复另行评估）
- 城市列表页 legacy 徽标
- 开关的图层级细分（粒度由用户确认为单总开关）

## 3. Design

### 3.1 数据侧（composer）

`composer legacy {city}` 收尾时更新 `{city}_meta.json`，写入 `legacy_network` 摘要字段；
`compose_city` 重写 meta 时检测 `legacy_outputs_exist()` 补回——防 `--force` 重跑冲掉字段。

新函数 `write_legacy_meta_summary(city_dir: str | Path, city: str) -> Path`（[legacy_generator.py](../../../composer/legacy_generator.py)，
cli 与 pipeline 共用）：

- 读 `{city}_meta.json`（不存在则跳过——legacy 命令应先于 compose 产物存在性检查）
- 摘要取 `{city}_legacy_meta.json` 顶层缩减：
  ```json
  "legacy_network": {
    "primary_pipes_km": 290.3,   // Σ network.pipes[].length_m / 1000
    "n_sources": 39,             // Σ zone×tech 条目数
    "n_substations": 1943,       // len(substations)
    "coverage_pct": 84.8         // 供热面积/总建筑面积 %
  }
  ```
- 写回 meta.json（保留其余键不变）
- pipeline.compose_city 在 `write_meta` 之后调用同一函数（幂等：无 legacy 文件时不动 meta）

### 3.2 前端类型

[types/city.ts](../../../frontend/types/city.ts)：
```typescript
export interface LegacyNetworkSummary {
  primaryPipesKm: number;
  nSources: number;
  nSubstations: number;
  coveragePct: number;
}
// CityMeta 增加
legacyNetwork?: LegacyNetworkSummary;
```

[city-data.ts](../../../frontend/lib/city-data.ts)：`RawCityMeta` 加 `legacy_network?`，
transform 映射 snake→camel（缺省 undefined——与 `zone_partition` 同模式）。

### 3.3 前端组件

**FilterState**（types/city.ts）：`showLegacy: boolean`（默认 false）。

**ControlPanel**：新增 `hasLegacy?: boolean` prop；图层区（道路/土地利用之后）渲染
「既有管网」checkbox，仅当 `hasLegacy === true` 时显示；切换写 `filter.showLegacy`。

**DeckGLMap**：
- 新增 prop `hasLegacy?: boolean`；仅当 hasLegacy 时构建 3 个 MVTLayer（复用现有
  `makeVectorLayer` 模式，pmtiles fetch bridge 不变）：
  - `existing_primary_pipes-mvt`（线）：`getLineWidth` 按 `diameter_mm` 映射（min~max 线性），
    `getLineColor` 按 `capacity_mw` 深浅渐变（深蓝系 [40,80,160] → [180,210,255]）；不 pickable
  - `existing_sources-mvt`（点）：`getFillColor` 按 `technology` 分类色
    （coal_chp [90,90,100] / gas_boiler [59,140,199] / coal_boiler [120,110,100] / 其他 FALLBACK）；
    `getRadius` 按 `capacity_mw` 缩放（2→8px）；**pickable**
  - `substations-mvt`（点）：固定琥珀 [245,166,35] 小圆点（radius 3px）；**pickable**
  - 三层 `visible` 联动 `filter.showLegacy`（与 roads/landuse 的 visibility effect 同模式）
- 图层顺序：landuse → legacy 线 → legacy 点 → roads → buildings（legacy 在建筑之下）

**hover 扩展**（DeckGLMap + BuildingTooltip）：
- hover 负载改为判别联合（types/city.ts 或 components/city 内定义）：
  ```typescript
  type CityHoverInfo =
    | { kind: "building"; props: BuildingProps }
    | { kind: "source"; zoneId: number; technology: string; capacityMw: number }
    | { kind: "substation"; zoneId: number; capacityMw: number };
  ```
- DeckGLMap picking：建筑层回调沿用 `onHover(BuildingProps)`；两个 legacy 点层回调
  按 `info.layer.id` 区分来源、构造 `CityHoverInfo`。onHover/onClick 签名升级为
  `(info: CityHoverInfo | null, x, y)`——page 侧 `BuildingTooltip`/`BuildingSidebar`
  适配（tooltip 按 kind 渲染：热源显示「技术 + 容量 MW」，换热站显示「容量 MW」，
  建筑沿用现状；**点击非建筑对象在侧边栏显示紧凑信息卡（kind + 技术/容量 + zone id），
  不进入 PropertyTable 建筑属性表**）。
- 管线层不参与 picking（与现有 roads/landuse 一致）。

### 3.4 边界与错误处理

- 无 legacy 城市（成都等 7 城）：meta 无 `legacy_network` → 开关不渲染、图层不构建
- legacy 文件存在但 pmtiles 未重建（旧瓦片）：图层请求空响应，静默空渲染（pmtiles
  fetch bridge 对缺瓦片返回空 buffer，已具备）
- 单 zone 无一级网：空图层静默，与现有行为一致
- `compose --force` 重跑：pipeline 补写摘要，字段不丢（3.1 保留点）

### 3.5 测试

| 层 | 文件 | 断言 |
|----|------|------|
| composer | `tests/composer/test_legacy_meta_summary.py`（新） | legacy 命令后 meta 含 legacy_network 摘要且数值正确；无 legacy 文件时 compose 不动 meta |
| composer | `tests/composer/test_legacy_cli.py`（追加） | 摘要写入幂等 |
| 前端类型 | `tsc --noEmit` | 零错误 |
| city-data | `frontend/lib/__tests__/city-data.test.ts`（追加） | transform 解析 legacy_network → camelCase |
| ControlPanel | `frontend/components/city/__tests__/ControlPanel.test.tsx` | hasLegacy=true 渲染开关 / false 不渲染；勾选写 filter.showLegacy |
| BuildingTooltip | 组件测试 | 三种 kind 渲染各自内容 |
| DeckGLMap | 现有测试不回归（图层构建逻辑有 mock 难度，由 tsc + 组件测试兜底） | — |

### 3.6 验收

- 西安 city 页面：出现「既有管网」开关；打开后显示 17 条一级管、39 热源点、1943 换热站；
  hover 热源/换热站显示 tooltip；建筑 hover 不受影响
- 成都 city 页面：无开关
- 全量回归：pytest + ruff + mypy + tsc 全绿

## 4. 人工验证数据（西安，2026-08-01 已生成）

- `frontend/public/data/city/西安/西安_legacy_meta.json`（453,899 B）
- `frontend/public/data/city/西安/西安_legacy_network.gpkg`（70.6 MB）
- `frontend/public/data/city/西安/西安.pmtiles`（366.6 MB，重建于 14:04，含 3 legacy 层）

## 5. 范围外（后续评估）

- 二级网几何修复（生成器侧：站→建筑链段真实几何）——零长线已被 tippecanoe 丢弃，
  渲染前需先生成器改造 + 重新生成
- 城市列表页 legacy 徽标
