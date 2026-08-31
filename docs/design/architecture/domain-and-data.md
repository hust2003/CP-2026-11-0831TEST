# 领域模型与数据组织

> 拆分自 [architecture-overall.md](../architecture-overall.md)
## 3. 领域模型

ThermaNexus 的领域模型由四个正交维度构成：空间（网络层级分解）、时间（三级闭环）、技术（源-储目录）、配置（自包含场景 JSON）。四者共同定义了优化问题的搜索空间。

### 3.1 空间分解——从城市到楼宇

供热系统的物理空间被建模为两级（可扩展为三级）层次结构：**一次管网图**（介观, zone 级）和 **二次管网树**（微观, building cluster 级）；Z > 20 时增加可选的**超图层**（宏观, super-zone 级）以控制求解规模——参见 §3.1.6。

#### 3.1.1 一次管网图（Primary Network Graph）

```
        zone_a (城市核心区) ──── pipe ──── zone_b (东部居住区)
         │    ╲                                    │
         │     ╲                                   │
        pipe    pipe                              pipe
         │       ╲                                 │
         │        ╲                                │
        zone_c    zone_d ──────────── pipe ──── zone_e
      (西部工业区) (南部新城区)                  (北部大学城)
```

- **节点** = 空间分区 (`ZoneConfig`)，每区含若干建筑集群
- **边** = 管段 (`PipeDef`)，承载热流（双向连续变量），具有长度/直径/是否既有属性
- **热源站点** = 物理热源设施 (`HeatSourceSite`)，通过管段接入特定 zone
- 图规模：典型 4–6 节点，6–10 条边——由城市空间结构决定
- 管段候选集生成：Delaunay 三角化所有 zone 质心 → GIS 过滤（剔除穿越水体/保护区的边）→ 沿道路网络计算管段路径长度。既有管段（`existing: true`）固定保留；候选集 = 所有 Delaunay+GIS 边中非既有的部分——无论该 zone 对是否已有管段（允许加并行管段扩容或走不同路由提高冗余）。由 `forge/topology.py` 实现，参见 §7.8

**关键假设：一次网单供温**。中国既有集中供热一次管网为标准两管制（CJJ/T 34）——一根供水管、一根回水管，全管网在时刻 t 只输送一个供温 T_supply(t)。不存在多根不同温度的供水管同时运行。此物理约束决定了㶲级联必须是**时间性的**（寒潮日高温、温和日降温）而非空间性的（同一时刻分区分温输送）——这是 §7.4 层级网络与推导 07 供温可行性约束的物理前提。此假设在以下情形中放宽：(a) 南方新建场景中多范式拓扑并存（§7.11），不同子图运行在各自供温水平，互不连通故不产生混合㶲损失；(b) 低温热源（T_max < 45°C）直供地板供暖，不经一次网（B3 §4）。此二情形下的空间品位分化通过图分离和一次网 bypass 实现，而非多温一次供水管——后者在 DH 工程中无已知先例（4GDH 文献主张降低供温，非增加管数）。详见 E2 §2.6、E2 §4 假设 3、推导 07 §1.1。

#### 3.1.2 二次管网（Secondary Distribution）

每 zone 内部的二次管网默认为**径向树**——单一热力站为根，父节点流向子节点方向固定：

```
        heat_source_node (热力站)
           ├── building_cluster_1 (住宅重型, 200 栋)
           ├── building_cluster_2 (商业, 40 栋)
           └── building_cluster_3 (住宅轻型, 50 栋)
```

- 树结构消除流向变量——父→子方向固定，每子树是独立微型 LP (~500 变量)
- 二次管网在 primary LP 确定跨 zone 传输后**并行求解**
- 建筑级仿真精度意味着需求计算可分辨不同建筑原型的热惰性差异

**双源/多源 zone 例外**：当关键 zone 标记 `redundancy ≥ 2` 且 Steiner MILP 为其选择了两个不同热源站的接入路径，该 zone 的二次管网有两个入口节点——热流方向不再唯一，树结构退化为小图。此时该 zone 的二次管网以微型图 LP（非树 LP）求解——变量规模仍 ~500（zone 内集群数 ≤5），仅取消方向固定假设，以节点流平衡方程替代父→子方向约束。求解时间增量可忽略（<0.1s）。

#### 3.1.3 建筑集群（Building Archetype + Cluster）

建筑不单独建模——按原型聚合为集群。原型 (`BuildingArchetype`) 定义 1R1C 热参数（围护结构 U 值、热容、窗墙比、换气次数、内部得热密度），集群 (`BuildingArchetypeRef`) 定义每原型的栋数和总面积。

原型目录（`thermanexus/physics/building.py` `ARCHETYPES` dict）：

| 原型 key | 名称 | 围护结构 | 典型热指标 [W/m²] |
|----------|------|---------|-------------------|
| `residential_heavy` | 既有住宅（重型） | 砖混, U=1.0 | 45–60 |
| `residential_light` | 新建住宅（轻型） | 剪力墙, U=0.5 | 25–35 |
| `commercial` | 商业/办公 | 玻璃幕墙, U=1.5 | 50–80 |
| `industrial` | 工业厂房 | 钢结构, U=2.0 | 70–120 |
| `southern_commercial` | 南方商业 | 轻质围护, U=0.8 | 20–40 |
| `southern_residential` | 南方住宅 | 砌体, U=0.7 | 15–30 |

#### 3.1.4 多范式拓扑（含新建/扩建区域场景）

含新建/扩建区域的场景可能混合三种供热范式于单场景：

| 范式 | 拓扑 | 适用条件 |
|------|------|---------|
| 集中环网 | 多 zone 互连图 | 城市核心区, 热密度 >50 W/m² |
| 微网集群 | 孤立 sub-graph (2–3 zone) | 热密度 20–50 W/m² |
| 楼宇独立热泵 | 单建筑子树（热源在建筑节点, 零管段流） | 热密度 <20 W/m² |

场景 JSON 的 `spatial.network` 支持 `list[NetworkConfig]`——多图并存, 共享碳预算。范式分类由 `forge/classification.py` 规则引擎自动完成, 也支持人工指定。LP 结构无需变更——~50 行配置扩展即可支持。

#### 3.1.5 统一空间选址约束

每 zone 的 `siting` 对象 (`SitingConstraints`) 编码 GIS 空间约束：

| 字段 | 类型 | 含义 |
|------|------|------|
| `solar_max_mw` | float | 太阳能集热器最大可安装容量 (用地面积约束) |
| `water_source_available` | bool | 是否有可用水体（江/河/湖/污水）供江水源热泵 |
| `waste_heat_max_mw` | float | 可回收工业余热最大量 |
| `aquifer_available` | bool | 是否有可用含水层供 ATES |
| `borehole_available` | bool | 地质条件是否允许 BTES 钻孔 |

约束工厂 (`add_siting_constraints`) 读取这些值 → 不可用技术设零容量上限 → LP 自然排除。新增空间约束仅需在 `SitingConstraints` 中加一个字段——零 LP 代码修改。选址优化（热源站 MILP + 热力站 MST + 储热站 GIS）由 `forge/siting.py` 实现——从候选站址集中选择最优站点，写入场景 JSON（§4.4.2）。

#### 3.1.6 超图分解——超大城市扩展（可选）

Z > 20 时（如北京 30–50 供热分区），两层分解的 Graph LP 规模约 O(Z²) 可超 850K 变量。引入可选的**超图层**（hypergraph）将 Z 个区集聚为 S 个**超区**（super-zone），形成三层递归聚合：超图（跨超区的骨干管段）→ 图（超区内的一次管网）→ 树（区内的二次管网）。

超区通过空间约束的密度聚类（OPTICS, Marquant 2017）或遗传算法联合优化（Guo 2024）自动生成——条件为质心距离 ≤ 5 km 且负荷 Pearson r ≥ 0.7。S ≈ √Z 时达到最优降阶：Z = 36, S = 6 时变量约 210K（vs 全系统 ~1,500K），求解约 16 s（2 轮块 Gauss-Seidel 协调，vs 两层 ~60 s）。三层 NodeResponse 算法以热价为协调变量自底向上求解，保证 LP 凸性下收敛到全局最优。正常工况总聚合误差 <1.5%。加速盈亏平衡约在 Z = 12，但推荐启用阈值 Z > 20 基于保守判据——两层在 10–20 s 可接受，精度代价和调试复杂度不值得。

**关键设计属性**：超图层是求解期分解策略——非新物理模型。约束工厂、物理模型、目标函数全部复用。场景 JSON 仅增加可选字段 `partition: list[list[str]] | None`（`null` 时退化至两层分解，零破坏性变更）。详细推导与误差上界见推导 12。

### 3.2 时间闭环——三级时间尺度

供热系统的运行跨越三个时间尺度，ThermaNexus 以三级 LP 分别求解并互为验证：

```
Investment LP (年度 — 容量规划)
    |T| = n_typical_days × 24h = 144–576 h
    k-medoids 聚类选取典型日 → 保留概率密度的核心区域
    决策: 各源各 zone 的新增容量 [MW]
    ↓ 固定容量
Operation LP (采暖季 — 调度验证)
    |T| = 3624 h (151 天 × 24h)
    全采暖季逐时调度, 使用投资 LP 确定的容量
    验证: 极端冷波序列下是否 infeasible?
    ↓ 若 infeasible → 输出修正信号 (slack report)
    ↓ 若 feasible → 容量决策验证通过
MPC (48h 滚动 — 控制闭环)
    |T| = 48 h (lookahead), 1 h (控制步长)
    滚动时域: 每 1h 重解 48h LP, 仅执行首小时调度
    验证: 不完美预测 (TFT 分位数输出) 下室内温度是否保持 [18,22]°C?
```

**典型日聚类的双重角色与张力**：典型日同时服务于两个目标——无偏成本估算（需要"平均日"靠近概率密度峰值）和容量可行性（需要"极端日"覆盖分布尾部）。k-medoids（`forge/clustering.py`）服务于前者；后者通过单独的全季节最大需求约束保证——典型日不承担极端日容量确定的职责。

**两级验证逻辑**：投资 LP 是近似决策（典型日 + 分段线性化），运行 LP 是精确验证（全时序 + 固定容量）。运行 LP 不重优化容量——它的 slack 报告标识哪些约束绑定及松弛量，作为投资 LP 的修正信号。两级形成"近似决策 → 精确验证 → 修正"闭环，而非一次性 pipeline。

### 3.3 技术目录——源与储

#### 3.3.1 热源（8 类）

| ID | 品位 | 类型 | 特征行为 | 备注 |
|----|------|------|---------|------|
| `coal_chp` | high | existing, must-run | 爬坡 3%/h, 最低负荷 40% | 燃煤热电联产——基荷 |
| `gas_boiler` | high | existing, peaking | 爬坡 50%/h, 最低负荷 10% | 燃气调峰——快速响应 |
| `air_source_hp` | medium | new | COP = f(T_ambient), 2D SOS2 建模 | 空气源热泵——主力增量 |
| `water_source_hp` | medium | new | COP 稳定, 需水体 (siting 约束) | 江水源热泵——高效但受限于选址 |
| `solar_thermal` | low | new | 仅昼间产出, 冬季低容量因子 | 太阳能集热——辅助热源 |
| `industrial_waste_heat` | low | new | 稳定产出, 受工业时间表约束 | 工业余热回收 |
| `biomass_boiler` | medium | new | 碳中性燃料, 高运行成本 | 生物质锅炉——可再生基荷 |
| `electric_boiler` | low | new | η≈0.99, 全范围, 快速爬坡 | 电锅炉——调峰 + 消纳弃电 |

#### 3.3.2 储热（4 类, 按中国部署成熟度排序）

| 类型 | ID | 类别 | RTE | 自放热 | C-rate | 中国实证 | 约束 |
|------|----|------|-----|--------|--------|---------|------|
| 水罐 | `water_tank` | 日调节 (TTES) | 88% | 0.2%/h | 0.3 | SPIC ~100,000 m³ 累计 | — |
| 坑储 | `pit_storage` | 跨季节 (PTES), 默认 | 62–75% | 0.03–0.05%/h | — | 济南唐冶 81,000 m³ (2024) | — |
| 钻孔 | `borehole` | 跨季节 (BTES), GIS 门控 | ~70% | 0.02–0.03%/h | — | 赤峰 468 孔 (2016, 世界最大 HT-BTES) | 需 `borehole_available` |
| 含水层 | `aquifer` | 跨季节 (ATES), GIS 门控 | 60–80% | 0.03–0.05%/h | 0.2 | 上海鲜花港 (2015) | 需 `aquifer_available` |
| 热化学 | `thermochemical` | 跨季节 (TCES), 未来 | 75% | ~0.01%/h | — | 浙大/清华中试级, 无运营 DH 部署 | 充电需 T ≥ 150°C |

LP 在启用的储热类型中基于成本与㶲兼容性自动选择。TCES 因其高品位充电要求（仅 `coal_chp` 与高温工业余热满足），在北方改造场景中可能被选用于消纳 CHP 过剩高温出力。

#### 3.3.3 碳捕集单元

`CarbonCaptureUnit`（`thermanexus/physics/capture_unit.py`）：吸收法 CO₂ 捕集——再生热 2.5–3.5 GJ/tCO₂（蒸气抽出汽轮机中压缸）, 电耗 0.25–0.35 MWh/tCO₂, 捕集率 90%。LP 中作为附加热负荷与电负荷参与热平衡与电平衡约束。Beiron et al. (2023) 的再生热回收（65% 回热至一次网）纳入 1 参数模型 (`heat_recovery_fraction`)。

### 3.4 场景配置系统

#### 3.4.1 自包含单文件原则

场景 JSON 是 ThermaNexus 的核心数据交换格式——单个 `.json` 文件包含重现优化运行所需的全部参数。无外部数据库依赖，无环境变量依赖。三个预设场景直接通过 `ScenarioModel.model_validate()` 校验。

```json
{
  "meta": { "id": "default-001", "name": "...", "base_preset": "default", ... },
  "spatial": {
    "zones": [{ "id": "zone_a", "name": "核心商业区",
      "building_archetypes": [{ "type": "residential_heavy", "count": 200, "total_floor_area_m2": 8e6 }],
      "siting": { "solar_max_mw": 50, "water_source_available": false, ... },
      "existing_sources": { "coal_chp": 300 }
    }],
    "network": { "pipes": [...], "pump_max_head_m": 60, "pump_efficiency": 0.75 },
    "heat_source_sites": [{ "id": "site_chp_coal", "technology": "coal_chp", "max_capacity_mw": 300 }]
  },
  "temporal": { "heating_season": { "start": "11-01", "end": "03-31" }, "time_resolution_h": 1, "n_typical_days": 12 },
  "comfort": { "T_min": 18, "T_max": 22 },
  "economic": {
    "discount_rate": 0.05,
    "fuel_prices": { "coal_CNY_per_MWh": 120, "natural_gas_CNY_per_MWh": 300, "biomass_CNY_per_MWh": 200 },
    "electricity_price_CNY_per_MWh": 650,
    "grid_emission_factor_tCO2_per_MWh": 0.58,
    "electricity_price_profile": null,
    "carbon_price_CNY_per_tCO2": 0
  },
  "network_params": { "supply_temp_C": 110, "return_temp_C": 50, ... },
  "technologies": { "sources": {...}, "storage": {...} },
  "optimization": { "pareto": true, "pareto_points": 20, "solver_timeout_s": 600 },
  "demand_source": "physics"
}
```

完整 JSON Schema 定义于 `thermanexus/config/models.py` 的 `ScenarioModel`（780 行, 29 Pydantic 类），TypeScript 镜像定义于 `frontend/types/scenario.ts`。

**双格式支持**：系统以 JSON 为规范格式（机器可读、Pydantic 原生校验），同时接受用户 YAML 输入/输出（人类可读、支持注释）。无论输入格式为何，校验路径统一：`yaml.safe_load()` → `dict` → `ScenarioModel.model_validate()`——YAML 无宽松处理，与 JSON 共享同一 Pydantic 校验门禁。

| 方向 | 默认格式 | 可选格式 | 说明 |
|------|---------|---------|------|
| 预设场景（源码） | JSON | — | 保证机器可读，CI 自动校验 |
| 用户上传 | JSON | YAML | 后端自动检测 `Content-Type`，YAML 先转 dict 再校验 |
| 用户下载/导出 | YAML | JSON | 默认 YAML（更清晰），可选 JSON（机器处理） |

实现成本：后端 `yaml.safe_load()`（上传）+ `yaml.dump()`（下载），~20 行。`pyyaml` 为传递依赖，不增加新包。

#### 3.4.2 三预设场景

| 预设 | 场景类型 | 区数 | 供暖天数 | 核心问题 |
|------|---------|------|---------|---------|
| `default` | 北方大城市改造 | 5 | 151 | 保留骨干管网, 燃煤 CHP + 燃气调峰基荷, 热泵 + 太阳能 + 储热增量 |
| `small_city_clean` | 北方小城市清洁化 | 3 | 151 | 拆除小型燃煤锅炉, 热泵 + 生物质 + 储热主导 |
| `southern_new_build` | 南方新建 | 4 | 90 | 零既有管网——GIS 生成候选管段; 混合拓扑; 建筑热泵可行 |

#### 3.4.3 技术经济参数目录

`config/techno_economic.json` 提供 8 类热源 + 4 类储热的默认技术经济参数（capex, opex, 寿命, 效率, 爬坡率等）。场景 JSON 的 `technologies.sources.<id>.overrides` 逐项覆盖。合并逻辑：目录默认 → 场景 override → 生成最终 `SourceParams`（配置系统 §4.2 详述）。

#### 3.4.4 需求端抽象

`DemandSource` 抽象基类（`thermanexus/data/demand_source.py`）统一三种需求来源：

| 来源 | 类 | 数据需求 | 精度 |
|------|-----|---------|------|
| `"physics"` | `PhysicsDemandSource` | 建筑原型 + 气象数据 | 1R1C 稳态, 建筑级 |
| `"historical"` | `HistoricalDemandSource` | SCADA CSV/Parquet | 计量精度, zone 级 |
| `"hybrid"` | `HybridDemandSource` | 历史数据校准 1R1C 参数 | 数据校准后物理模型 |

优化层接收 `demand[t, z]`——与来源无关。调度侧保持 LP-only（需求反事实推理 + 硬约束需求显式物理建模）。

### 3.5 场景生成——从空间数据到场景 JSON

对于含无管网覆盖区域的场景（新建/扩建），场景 JSON 可由 forge/ 从空间原始数据自动生成——既有部分（`existing: true`）原样保留，forge/ 管线仅对无覆盖区域生成候选。用户无需手写 JSON。生成管线：

1. **空间分区**（`forge/clustering.py`）：建筑坐标 → OPTICS 自动聚类 → zone 建议边界 → 用户确认/调整 → zone 定义写入 `spatial.zones`
2. **范式分类**（`forge/classification.py`）：每 zone 热密度 + 建筑密度 + 既有管网存在性 → 规则引擎 → 集中环网 / 微网集群 / 独立热泵 → 写入 `spatial.network`
3. **管网候选生成**（`forge/topology.py`）：所有 zone 质心 → Delaunay 三角化 → GIS 过滤（剔除穿越水体/保护区的边）→ 道路网络最短路径 → 候选管段集（= 非既有的全部 Delaunay 边——无论该 zone 对是否已有管段）
4. **管网拓扑选择**（`forge/topology.py`）：既有管段固定保留；Steiner MILP 从候选管段集中选择新增管段的最优子集。关键 zone（标记 `redundancy: 2`）施加源多样性约束——两条边不相交通路须终止于不同热源站（等价于电力"双电源"，非"双回路"），冗余成本由 MILP 自动权衡
5. **站址优化**（`forge/siting.py`）：既有站点固定保留；热源站 MILP（zone 内多候选, 既有站点排除）+ 热力站 MST 枚举（无热力站的 zone）+ 储热站 GIS 叠加（既有储热站排除）→ 仅新增站点写入 `heat_source_sites` + storage sites
6. **管径选型**（`forge/pipe_sizing.py`）：每候选管段枚举标准公称直径 → 逐管段多场景比选 → 最优直径写入 `pipes[].diameter_mm`
7. **诊断验证**（`forge/diagnostics.py`）：HI 均一性指数 + 聚合误差审计 + Leiden 交叉验证 → 若不合格 → 建议重分区/重分类
8. **水力验证**（`analysis/hydraulic_checker.py`，见 §4.8, §7.10）：LP 输出流量 + 管网拓扑 → Hardy-Cross 环路迭代 → 实际流量分配 + 节点压力 + 临界路径 → 校核流速/压力/泵扬程 → 若不合格 → 输出违规管段 + 调整建议（增大管径或增加泵扬程）

输出：自包含 scenario JSON。随后进入两阶段求解——编排层（API route 或 `scripts/run_all.py`）协调**内层** forge/ ↔ 投资 LP（典型日, ~10s/轮，forge 模块通过注入的 `solve_fn` 调 LP）迭代至收敛，**外层** 运行 LP（全采暖季 3624h, ~60s）做最终全时序验证。用户也可完全跳过 forge/，直接上传手写的 scenario JSON——optimization/ 无差别对待两者。

**用户交互模式**：迭代对用户透明——前端单个"生成并优化"按钮触发全流程（forge → 编排层协调内层迭代 → 运行 LP）。进度条展示当前阶段（"正在生成管网拓扑…"→"正在验证容量匹配…"→"正在全采暖季调度校核…"）。Forge 产出（拓扑图、站址标记、分类标签、管径表）在投资 LP 运行前以预览形式展示——用户可审查并手动覆盖任意决策后点"确认并优化"，也可直接跳过审查进入自动流程。若外层运行 LP 检出不可行，slack 报告以自然语言提示呈现（如"1 月 15–20 日 zone_b 管段容量不足——建议增加管径或加建并行管段"），用户可选择"自动修正"（编排层触发 forge/ 调整并重跑）或手动编辑场景 JSON 后重跑。

端到端耗时（北京规模 Z = 36）：~40 s（不含聚合审计，审计额外 ~30 s 并发）。北方改造场景（Z ≤ 6）：~10 s。

---


## 8. 数据流

### 8.1 端到端——场景 JSON → 优化结果

```
0a. [可选: forge/ 管线] 用户上传城市坐标 + 建筑分布 + OSM 区域
     → forge/ 生成场景候选（拓扑 + 选址 + 分区 + 分类 + 候选管径）
     → 编排层协调内层迭代: 调 forge 候选 → 调 optimization LP 验证 → 偏离则回传 forge 修正（≤2 轮）
     → 用户确认 → scenario JSON
0b. [或: 跳过 forge/] 用户直接上传手写的 scenario JSON（或选择预设）

1. 统一校验入口: api/routes/optimize.py:
   a. 检测 Content-Type → YAML 则 yaml.safe_load() → dict → 统一校验入口
   b. ScenarioModel.model_validate(data)          → 校验通过（JSON/YAML 同一门禁）
   c. scenario_to_config(scenario, tech_econ)     → Config
   d. generate_demand_profiles(config)            → demand[t, z]
   e. select_typical_days(demand, n_typical_days) → medoids + weights
   f. build_investment_model(config, typical_days) → Pyomo ConcreteModel
   g. solve(investment_model)                     → capacities {tech: {zone: MW}}
   h. build_operation_model(config, capacities)   → Pyomo ConcreteModel
   i. solve(operation_model)                      → dispatch, cost, emission
       → 若不可行: slack report → 回到步骤 f 或触发 forge/ 修正
   j. levelized_cost_of_heat(result, config)      → LCOH
   k. capacity_factor(), renewable_penetration(), ... → metrics
   l. return OptimizeResponse JSON
2. frontend: Dashboard re-renders 9 charts from response
```

### 8.2 MPC 实时推理链

```
每 1h 控制周期:
  1. 获取最新气象 forecast (Open-Meteo, 48h ahead)
  2. 读取当前 state: storage SOC[t], T_indoor[t]
  3. IF mode == "nn":
       forecast = LoadForecasterTFT(weather, history)   → 48h demand (P10/P50/P90)
       dispatch = MPCPolicy(forecast, state)            → 1h dispatch
       dispatch = ProjectionLP(dispatch, model)          → feasible dispatch
     ELSE:  # LP fallback
       model = build_operation_model(config, 48h window)
       model.fix_initial_state(state)
       dispatch = solve(model)
  4. Execute dispatch[0] (首小时调度)
  5. Simulate building 1R1C (T_indoor[t+1] = ...)
  6. Update storage SOC[t+1]
  7. Log (t, forecast, executed, T_indoor, SOC)
  8. t += 1, repeat
```

### 8.3 LLM 协驾闭环

```
用户: "zone_b 的太阳能容量似乎不足——增加 20MW 会怎样?"

LLM Agent loop:
  1. LLM → tool_call: modifyCapacity("solar_thermal", "zone_b", +20)
  2. executor: 修改场景 JSON → validate → return new scenario
  3. LLM → tool_call: runOptimize(new_scenario_id)
  4. executor: POST /optimize → return result
  5. LLM → tool_call: compareResults(old_result, new_result)
  6. executor: diff capacities, dispatch, cost, emission → return structured diff
  7. LLM: "太阳能从 40MW 增至 60MW——LCOH 降低 3.2%, 可再生渗透率从 18% 升至 24%。
          但 11–12 月夜间出现 15h 不足——建议同步增加水罐储热 50MWh。要试试吗？"
```

---

