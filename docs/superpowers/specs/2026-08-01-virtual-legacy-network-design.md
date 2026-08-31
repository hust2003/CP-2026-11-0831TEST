# 虚拟既有供热管网生成器（legacy_generator）——整体设计

> Generated: 2026-08-01
> Status: Draft
> Related: `docs/superpowers/specs/2026-07-31-legacy-reuse-scoring-design.md`、`composer/CLAUDE.md`、`contracts/scenario.py`

## Context

揭榜挂帅题目核心是大型集中供热**低碳改造**——利旧（既有管网/热源/换热站的资产利用）是题眼。但系统没有任何既有供热管网数据：公开数据源（GBA/OSM/CNKI/xauat）不含供热管网；`existing_pipe_capacity`（C17 数据源）在管线中恒为 `None`（C17 休眠）；`LegacyNetworkConfig`、`ZoneConfig.existing_sources`、`SubstationDef.is_existing` 等利旧建模插槽全部空置。

**决策**：新增 `composer legacy` 独立子命令，虚拟生成存量资产（管网 + 热源 + 换热站），由真实统计数据（CNKI）标定成熟度，激活 C16/C17/利旧评分/前端可视化的全链路能力。方案对比见对话记录——独立子命令（方案 A）优于集成进 compose（语义混杂）与 forge 侧合成（违背"不要绕过 composer 查询任何 .db"硬约束）。

**核心原则**：
- **真实数据定总量，空间随机化定分布**——管网总长、供热能力、覆盖率来自 CNKI 实际值（真实城市）或城市自身推导（虚拟城市）；管段走向、落位由种子驱动（**默认从 compose `meta.json` 已记录的 `random_seed` 读取**——`hash(city)` 因 PYTHONHASHSEED 每进程随机化、跨进程不可复现，故不直接使用）
- **规模自洽**——虚拟城市按自身建筑规模推导存量（供热面积 YAML → 覆盖率 → 接网建筑 → 拓扑 → 容量），参考城市只贡献形态特征（构成比例、热指标、管径系数），**不做供热强度线性缩放**（小城大网比例失真）
- **假设留痕**——每个假设参数写入 `legacy_meta.json` 的 `calibration.assumptions`，答辩可追溯
- **零破坏**——compose 主流程、现有 gpkg/meta.json 不动；forge 读到 legacy_meta.json 才填新字段，没有则保持现状（纯新增）

## Architecture

```
CNKI 供热指标（composer/demography.py 已有读取模式）
  #36 一级管网长度  #37 二级管网长度  #18 供热能力
  #21 热电厂能力   #33 锅炉房能力    #40 集中供热面积
        │
        ▼
composer/legacy_generator.py  ← 新模块（种子 + YAML 假设参数）
        │  输入：compose 输出（gpkg/meta.json 的 zone 质心、zone_stats、建筑属性）
        │        + 标定参数（见双层标定）
        ▼
data/composed/city/{city}/
  ├── legacy_network.gpkg     ← 新：存量管段/热源/换热站空间图层
  └── legacy_meta.json        ← 新：LegacyNetworkConfig + existing_sources
                                 + SubstationDef + 标定摘要
        │
        ▼
forge/scenario_builder.py  ← 读 legacy_meta.json，填入 ScenarioModel
        │  （legacy_network、zones[].existing_sources、substations 字段）
        ▼
ScenarioModel JSON → data/pipeline.assemble_model_input()
        │  从 config.legacy_network.per_zone_remaining_capacity_mw
        │  → existing_pipe_capacity[Z]（C17 激活）
        ▼
投资/运行 LP（C16/C17——需注册表激活，见消费改造 5；扩展成本）+ reuse 利旧评分 + 前端可视化（pmtiles 图层，渲染后置）
```

## 双层标定

| 层级 | 触发条件 | 管网长度 / 供热能力 | 供热面积 |
|------|----------|---------------------|----------|
| L1 真实城市 | 城市名在 CNKI 命中 | CNKI 实际值（#36/#37/#18）——总量校准目标 | CNKI 实际值（#40） |
| L2 虚拟城市 | 城市名无 CNKI 记录 | **自身推导**（见生成算法）——规模自洽 | YAML `demographics.heating_area_10k_m2` |
| L3 兜底 | 虚拟城市 YAML 也未提供供热面积 | defaults.yaml 默认经验参数 | 按 defaults.yaml 默认覆盖率（0.6）× 建筑总面积推算 |

形态参数（构成比例、热指标档位、管径系数）两城共用：`province`/`climate_zone` → defaults.yaml 字典。坐标反查（虚拟城市 `center` 匹配 composer `CITY_COORDS`）仅在城市未标省份/气候区时作推断，为主要路径的可选降级。

**zone id 约定**：legacy_meta.json 内全部 zone 引用使用 compose 的整数 zone id（`0..K-1`，生成器自有 schema）；forge 组装时映射为 ScenarioModel 的字符串 zone id——MultiZoneBuilder 为 `str(zid)`，**SingleZoneBuilder（单 zone 回退/小样本虚拟城）为城市名**，映射规则按实际使用的 builder 分支。

## 生成算法

### 1. 接网建筑（is_served = is_heated，直接复用）

**不引入独立的 is_served 采样**。`building_factory.py` 的 `is_heated` 已经就是用 CNKI 供热面积生成的接网掩码（`_compute_heated_coverage`：`heating_area_10k_m2 × 1e4 / 非工业 floor_area`，clamp [0,1]；实测西安 = 0.848，与 #40 吻合）。存量生成直接以 `is_heated` 为接网集——**再采样一次会双重应用覆盖率**，存量规模系统性偏小 ~15%。

覆盖率仅作**校验/留痕**：`coverage_check = 目标供热面积 / 非工业 floor_area`（与 building_factory 同口径），与 `is_heated` 实测覆盖率比对，差异 >5% 写入 `calibration.assumptions`。边界：=0 → 无存量（合法，仅新建场景）。

### 2. 一级网（zone 间主干，环状）

- 复用 `zone_centroids` + `generate_pipe_candidates`（Delaunay 候选边，`composer/zone_partition.py`）
- 从候选边中选**环状子集**：Kruskal MST（距离权重）+ 凸包补边闭合（连通 + 环路冗余，`is_looped=True`）
- 单 zone（K=1）→ 无一级网；K=2 → 双线平行连接成环
- **L1 长度校准（软）**：生成长度 vs CNKI #36 实际长度，差异 >30% 时写入 `calibration.assumptions`（不阻塞生成、不强制重构）。**口径注记**：CNKI #36 为全市域口径、composer 仅覆盖 GBA 主城区，Delaunay 骨架长度与 #36 差异大概率常态化 >30%——留痕属预期行为，不做强制缩放（缩放会扭曲空间结构）

### 3. 二级网（zone 内枝状）

- 每 zone：换热站 → 已接网建筑质心，星形/树形（借鉴 `connector.py` 投影模式，投影目标为换热站）
- 树结构：换热站为根，已接网建筑按角度排序分组成枝，避免 O(N²) 全连接
- L1 长度校准同上（对照 CNKI #37）

### 4. 管径与输送能力

- 管径从标准序列 {DN100…DN1000} 选：按下游接网建筑峰值负荷（floor_area × 热指标 × 修正）查表选最小满足管径
- 输送能力（MW）= c·ρ·ΔT·v·A（ΔT = 25°C 供回水温差，v = 2.0 m/s 经验流速）——物理公式
- 段级剩余容量 = 输送能力 − 段下游现状负荷

### 5. 换热站落位

- 数量：`ceil(zone 已接网负荷 / 单站容量区间中值)`（YAML 假设区间，默认 5–20 MW/站）
- 落位：zone 内已接网建筑**负荷加权 KMeans**（scikit-learn）→ 站容量 = 簇负荷 × (1+裕度)
- `is_existing=True`；`replacement_value_CNY` = 经验单价 × 容量（假设参数）

### 6. 既有热源落位

- **L1 总量**：#18 供热能力按 #21/#33（热电厂/锅炉房）比例拆分 → `existing_sources[zone]` 按 zone 现状负荷比例分配
- **L2**：供热能力 = Σ(已接网 floor_area × 热指标) × 裕度；构成比例取形态参数字典
- **现状负荷统一口径**（无循环依赖）：`现状负荷(z) = Σ(zone 已接网 floor_area × 热指标)`——不依赖既有热源容量，供 3.4 管径选型、3.5 换热站容量与 3.7 剩余容量共用
- **LP 语义边界**：`existing_sources` 容量当前只进利旧评分，**不进 LP 容量变量**（投资 LP `x_new` 无既有容量下界）；存量热源对 LP 的影响通过 C17 既有源豁免（`techno_economic` 目录 `source_type="existing"`）与 C16 温度折算间接体现。既有容量免费进入 LP（如作为 `x_capacity` 初始值）需另行设计，不在本 spec 范围

### 7. 剩余容量（C17 数据源）

```
输送能力(段) = 段下游峰值负荷 × (1 + 裕度系数)      ← 裕度隐含在设计能力里
existing_pipe_capacity[z] = Σ(zone 一级网段输送能力) − 现状负荷(z)
                          = 裕度 × 现状负荷(z) > 0    ← 裕度 0.35 保证 C17 不锁死新源
裕度 = YAML 假设参数（默认 0.35）
```

## 输出

### `legacy_meta.json`（非空间）

```json
{
  "city": "西安",
  "generator_version": "0.1.0",
  "random_seed": 123,
  "coverage_pct": 68.5,
  "network": {
    "pipes": [{"from": 0, "to": 1, "length_m": 3200.0,
               "diameter_mm": 500.0, "max_capacity_mw": 380.0}],
    "max_heat_transfer_mw": 22000.0,
    "supply_temp_c": 95.0,
    "is_looped": true,
    "pipe_unit_cost_CNY_per_MW_m": null,
    "per_zone_remaining_capacity_mw": [182.3, 95.6]
  },
  "existing_sources": {"0": {"coal_chp": 320.5, "gas_boiler": 150.0}},
  "substations": [{"id": "sub_0_1", "zoneId": 0, "capacityMW": 18.2,
                   "isExisting": true, "replacementValueCNY": 3600000}],
  "calibration": {
    "source": "cnki_2024",
    "indicators": {"36": 2271.0, "37": 990.0, "18": 22264.0,
                   "21": 4310.0, "33": 15045.0},
    "assumptions": ["裕度 0.35", "热指标 55 W/m²", "一级网长度与 #36 差异 +8%"]
  }
}
```

### `legacy_network.gpkg`（空间，前端可视化用）

| 图层 | 几何 | 字段 |
|------|------|------|
| `existing_primary_pipes` | LineString | from_zone/to_zone/length_m/diameter_mm/capacity_mw/remaining_mw |
| `existing_secondary_pipes` | LineString | zone_id/length_m/diameter_mm |
| `existing_sources` | Point | zone_id/technology/capacity_mw |
| `substations` | Point | zone_id/capacity_mw |

### CLI

```
uv run python -m composer legacy 西安
uv run python -m composer legacy virtual-small-001 --city-dir data/composed/virtual
```

城市归属判定：`city_dir` 下 compose `meta.json` → CNKI 城市名匹配 → L1；否则虚拟城市 YAML（`data/config/virtual/*.yaml` 的 `city` 字段）→ L2；都没有 → L3。沿用 compose 的 skip/force 模式（`legacy_meta.json` 存在且非空 → 跳过，`--force` 重跑）。种子默认取 compose `meta.json` 的 `random_seed` 字段（`--seed` 可覆盖）。`legacy_meta.json` 为生成器自有 schema（zone id 用整数；`substations` 段按 SubstationDef camelCase 序列化约定，`zoneId` 仍为整数），forge 组装时统一转换。

## 消费改造（七处，全部向后兼容）

1. **contracts/scenario.py**：`LegacyNetworkConfig` + `per_zone_remaining_capacity_mw: list[float] | None = None`（向后兼容）——C17 数据源由 forge 直接填入，data 侧无需重复推导
2. **forge/scenario_builder.py**：新增 `_load_legacy(city_dir)`（读 legacy_meta.json，缺失返回 None）；组装时填 `scenario.legacy_network`（zone id 映射为字符串，单 zone 分支见 zone id 约定）、`zones[].existing_sources`、`scenario.substations`
3. **data/pipeline.py**：`assemble_model_input` 从 `config.legacy_network.per_zone_remaining_capacity_mw` 填 `existing_pipe_capacity`（None → C17 保持休眠；有值 → 形状 + 顺序校验，顺序按 `config.spatial.zones` 与 composer `0..K-1` 升序对齐——`ModelInput` 已有形状校验，需补顺序约定）
4. **tile.py**：改为**多 gpkg 合并导出**——`GPKG_TO_SOURCE_LAYER` 扩展为 `{gpkg: {layer: src}}` 两层结构，支持 `{city}.gpkg` + `legacy_network.gpkg` 两个源文件，`existing_primary_pipes`/`existing_secondary_pipes`/`existing_sources`/`substations` 4 个图层进同一 pmtiles（前端渲染后置）
5. **optimization/constraints/_registry.py**：`INVESTMENT_CONSTRAINTS` 追加 `legacy_temp` + `legacy_network`（当前仅 OPERATION 列表含二者，投资 LP 不会 dispatch C16/C17——两个工厂对 `x_new` 路径已兼容，纯注册表名单问题）
6. **composer/demography.py**：`_INDICATOR_SPECS` 扩展提取 **#36 一级管网长度 / #37 二级管网长度 / #21 热电厂能力 / #33 锅炉房能力**（当前仅提取 #40/#8/#10/#18；新指标只服务 legacy 生成，字段由 legacy_generator 独立持有，不扩展 Demographics）
7. **thermanexus/analysis/reuse.py**：一次管网利旧数据源改为**优先 `legacy_network.pipes`**（保留管段置换价值 = Σ length × `network.pipe_replacement_cost_CNY_per_m`），`spatial.network.pipes` 仅计新建管段——当前实现读 `spatial.network.pipes[*].is_existing`（与 reuse spec 声明的 `LegacyNetworkConfig.pipes` 数据源偏离，且 LegacyPipeDef 无 is_existing 字段，管网利旧维度实际恒中性）

**新增文件**：`composer/legacy_generator.py`（生成器）、`composer/cli.py` 注册 `legacy` 子命令、`data/config/legacy/defaults.yaml`（形态参数字典：构成比例/热指标/管径系数/默认覆盖率 0.6）、`data/config/legacy/legacy.yaml`（假设参数：裕度 0.35、利用系数、单站容量区间、supply_temp_c）

## 数据与假设

| 数据 | 来源 | 备注 |
|------|------|------|
| 管网总长（一级/二级） | CNKI #36/#37（L1） | 西安 2024：2271 km / 990 km |
| 供热能力 / 构成 | CNKI #18/#21/#33（L1） | 西安：22264 MW（热电厂 19.4% / 锅炉房 67.6%） |
| 供热面积 | CNKI #40（L1）/ YAML（L2） | 西安：44023.5 万 m² |
| 热指标 | defaults.yaml（按 climate_zone） | 40–70 W/m² |
| 管径-流速 | 物理公式 | ΔT=25°C，v=2.0 m/s |
| 容量裕度 | legacy.yaml 假设 | 默认 0.35 |
| 热源利用系数 | legacy.yaml 假设 | 0.7–0.85 |
| 单站容量区间 | legacy.yaml 假设 | 5–20 MW/站 |
| supply_temp_c | legacy.yaml 假设 | 默认 95（老网可配 110） |

## 测试计划

| 层 | 测试 |
|----|------|
| composer | 种子确定性（同种子同输出）；覆盖率 0/100% 边界；单 zone 无一级网、K=2 双线成环；L1 长度校准（差异留痕，不做强制缩放）；剩余容量 = 裕度 × 现状负荷 > 0；热源构成和=总量；coverage_check 与 is_heated 实测覆盖率差异 ≤5%；demography 新指标（#36/#37/#21/#33）提取正确；无 legacy 输出时 compose 行为不变 |
| registry | C16/C17 在 INVESTMENT + OPERATION 双列表均激活（注册表级测试） |
| forge | `_load_legacy` 缺失 → None（零行为变更）；有 legacy → ScenarioModel 四字段正确（legacy_network/existing_sources/substations）；单 zone（SingleZoneBuilder）与多 zone（MultiZoneBuilder）zone id 映射各一例 |
| data | `per_zone_remaining_capacity_mw=None` → `existing_pipe_capacity=None`（C17 休眠）；有值 → 注入且形状/顺序校验 |
| reuse | legacy_network 存在 → 一次管网利旧数据取 legacy 管段；不存在 → 维持现状分支 |
| tile | 无 legacy 文件时 tile 行为不变；有 legacy 文件 → pmtiles 含 4 个新 source-layer |
| 集成 | 西安：compose → legacy → scenario → 投资 LP 可解、C16/C17 激活、reuse 评分四维出非中性管网利旧数；虚拟小城同流程 |

## Scope（范围外）

- 前端 city 地图渲染 4 个新图层（types/city.ts + 组件 + 样式）——后置迭代；pmtiles 已带数据
- 管段/换热站更换的 LP 内离散决策（保持纯 LP，走场景变体——见 reuse spec）
- 既有热源的真实运行数据标定（SCADA 级）——虚拟存量为假设世界
- 坐标反查的完整城市坐标库（仅 composer CITY_COORDS 7 城，作可选降级）
