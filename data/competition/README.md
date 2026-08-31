# ThermaNexus 赛题数据集

城镇供热系统低碳规划寻优平台的输入输出数据集，供 Challenge Cup 2026 "揭榜挂帅" 赛题评审使用。

## 目录结构

```
data/competition/
├── README.md                          # 本文件：字段定义 + 预处理说明 + 格式规范
├── virtual-north-001/                 # 场景一：北方大型供热（5 热源站、7 管段）
│   ├── input/
│   │   └── summary.json               # 输入数据摘要（场景参数、技术配置、建筑统计）
│   └── output/
│       └── summary.json               # 输出数据摘要（投资解、运行解、能效流、Pareto前沿）
├── virtual-smallcity-001/             # 场景二：小型城市供热（3 热源站、3 管段）
│   ├── input/
│   │   └── summary.json
│   └── output/
│       └── summary.json
└── virtual-south-001/                 # 场景三：南方新建供热（4 热源站、6 管段）
    ├── input/
    │   └── summary.json
    └── output/
        └── summary.json
```

## 场景概述

| 场景 | 描述 | 气候区 | 供热期 | 供热面积 (万 m²) | 管段数 | 热源技术 |
|------|------|--------|--------|-------------------|--------|----------|
| virtual-north-001 | 北方大型城市既有管网改造 | 寒冷 | 11-01 → 03-31 (151天) | 2,255 | 7 | 燃煤CHP、燃气锅炉、空气源热泵、生物质锅炉、电锅炉、水源热泵 |
| virtual-smallcity-001 | 小型城市既有管网改造 | 寒冷 | 11-01 → 02-28 (120天) | 730 | 3 | 燃煤CHP、燃气锅炉、空气源热泵、生物质锅炉 |
| virtual-south-001 | 南方新建管网 | 寒冷 | 12-01 → 02-28 (90天) | 1,181 | 6 | 燃煤CHP、燃气锅炉、空气源热泵、生物质锅炉 |

> **注**：三个场景均为虚拟生成的标准测试场景（seed=42），用于验证优化算法在不同规模、气候和管网拓扑下的表现。

## 数据来源与生成方式

| 数据 | 生成方式 |
|------|----------|
| 场景输入 (`scenario.json`) | `forge/scenario_builder.py` — 基于 seed 的确定性虚拟生成器（S1b档位） |
| 热源设计 (`sources.json`) | `forge/derived_writer.py` — 按 zone 负荷 + 技术库生成 |
| 管网设计 (`pipes.json`) | `forge/derived_writer.py` — 设计负荷 + 经济比摩阻选径 |
| 网络参数 (`network.json`) | 工程规范（供/回水温度、地面温度、热损失系数） |
| 投资 LP 解 (`results/investment_*.json`) | `thermanexus/optimization/investment_lp.py` + HiGHS 求解器 |
| 运行 LP 解 (`operation_result.json`) | `thermanexus/optimization/operation_lp.py` + HiGHS 求解器 |
| 能效流 (`energy_flow.json`) | 后处理：LP 解 → 源-网-荷能量平衡 |
| Pareto 前沿 (`pareto_front.json`) | ε-约束法：投资 LP 在成本-排放二维扫描 |
| 典型日 (`typical_days.json`) | K-Medoids 聚类：全季 3648h → 12 典型日 |

---

## 输入数据字段定义 (`input/summary.json`)

### 顶层结构

```json
{
  "scenario_id": "virtual-north-001",
  "meta": { ... },
  "temporal": { ... },
  "comfort": { ... },
  "economic": { ... },
  "network_params": { ... },
  "optimization": { ... },
  "pricing": { ... },
  "demand_source": { ... },
  "city_type": "retrofit",
  "spatial_summary": { ... },
  "technologies": { ... },
  "network_design": { ... },
  "building_stats": { ... },
  "reuse_scoring": { ... }
}
```

### `meta` — 场景元数据

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | string | 场景唯一标识 |
| `name` | string | 显示名称 |
| `description` | string | 生成说明（档位、seed、管网配置） |
| `tags` | string[] | 气候标签（"寒冷"/"夏热冬冷"等） |
| `station_id` | int | 气象站 ID（0=虚拟生成） |
| `city_type` | string | "retrofit"（改造）/ "new_build"（新建） |

### `temporal` — 时间参数

| 字段 | 类型 | 说明 |
|------|------|------|
| `heating_season.start` | string | 供热季开始日期（MM-DD） |
| `heating_season.end` | string | 供热季结束日期（MM-DD） |
| `time_resolution_h` | int | 时间步长（小时），固定为 1 |
| `n_typical_days` | int | 典型日数量（K-Medoids 聚类数），固定为 12 |

### `comfort` — 室内舒适约束

| 字段 | 类型 | 说明 |
|------|------|------|
| `T_min` | float | 最低室内温度 (°C) |
| `T_max` | float | 最高室内温度 (°C) |
| `southern_setback` | bool | 南方降档模式（夜间降温） |

### `economic` — 经济参数

| 字段 | 类型 | 说明 |
|------|------|------|
| `discount_rate` | float | 折现率 |
| `fuel_prices.natural_gas_CNY_per_MWh` | float | 天然气价格 (元/MWh) |
| `fuel_prices.biomass_CNY_per_MWh` | float | 生物质价格 (元/MWh) |
| `fuel_prices.coal_CNY_per_MWh` | float | 煤炭价格 (元/MWh) |
| `electricity_price_CNY_per_MWh` | float | 平均电价 (元/MWh) |
| `grid_emission_factor_tCO2_per_MWh` | float | 电网排放因子 (tCO₂/MWh) |

### `optimization` — 优化控制参数

| 字段 | 类型 | 说明 |
|------|------|------|
| `pareto` | bool | 是否启用 Pareto 扫描 |
| `pareto_points` | int | Pareto 采样点数 |
| `solver_timeout_s` | int | 投资 LP 求解超时 (秒) |
| `mpc_solver_timeout_s` | int | MPC 求解超时 (秒) |
| `hydraulic_penalty_base_CNY` | float | 水力罚项基数 (元) |
| `existing_first` | bool | 优先消纳既有热源 |
| `allow_storage_investment` | bool | 是否允许储热投资 |
| `cooling_demand` | bool | 是否包含制冷需求 |

### `pricing` — 热费定价

| 字段 | 类型 | 说明 |
|------|------|------|
| `mode` | string | 定价模式："area"（面积计价）/ "metered"（计量计价） |
| `area_cny_per_m2_year` | float | 面积热价 (元/m²·年) |
| `heat_cny_per_mwh` | float | 计量热价 (元/MWh) |

### `spatial_summary` — 空间聚合

| 字段 | 类型 | 说明 |
|------|------|------|
| `n_zones` | int | 供热分区数 |
| `total_heated_floor_area_m2` | float | 总供热建筑面积 (m²) |
| `total_cooling_floor_area_m2` | float | 总制冷建筑面积 (m²) |
| `building_types` | string[] | 建筑类型列表 |
| `zones` | array | 分区明细（见下方） |

### `spatial_summary.zones[]` — 分区明细

| 字段 | 类型 | 说明 |
|------|------|------|
| `zone_id` | string | 分区标识 |
| `heated_floor_area_m2` | float | 分区供热面积 (m²) |
| `cooling_floor_area_m2` | float | 分区制冷面积 (m²) |
| `building_archetypes` | array | 建筑原型列表（type/count/total_floor_area_m2） |
| `siting` | object | 选址约束（solar_max_mw, water_source_available 等） |
| `existing_sources` | object | 既有热源容量 (MW) |

### `technologies.sources[]` — 热源技术列表

可选技术：`coal_chp`（燃煤CHP）、`gas_boiler`（燃气锅炉）、`air_source_hp`（空气源热泵）、`biomass_boiler`（生物质锅炉）、`electric_boiler`（电锅炉）、`solar_thermal`（太阳能集热）、`water_source_hp`（水源热泵）

### `technologies.source_details[]` — 热源设计参数

| 字段 | 类型 | 说明 |
|------|------|------|
| `source_id` | string | 热源唯一标识 |
| `node` | string | 所在分区 |
| `technology` | string | 技术类型 |
| `capacity_MW` | float | 设计容量 (MW) |
| `cop_or_efficiency` | float | COP（热泵）或效率（锅炉） |
| `ramp_rate_pct_per_h` | float | 爬坡率 (%/h) |
| `min_load_pct` | float | 最小出力 (%) |
| `fuel_type` | string | 燃料类型（coal/natural_gas/biomass/null） |
| `emission_factor_tCO2_per_MWh` | float | 排放因子 (tCO₂/MWh) |

### `network_design` — 管网设计

| 字段 | 类型 | 说明 |
|------|------|------|
| `pipes` | array | 管段列表（pipe_id/from_node/to_node/length_m/diameter_mm/roughness_mm） |
| `supply_temperature_C` | float | 供水温度 (°C) |
| `return_temperature_C` | float | 回水温度 (°C) |
| `ground_temperature_C` | float | 土壤温度 (°C) |
| `heat_loss_coefficient_W_per_mK` | float | 热损失系数 (W/m·K) |

### `building_stats` — 建筑统计（聚合指标）

| 字段 | 说明 |
|------|------|
| `designHeatLoadKw` | 设计热负荷 (kW)，按 zone 聚合 |
| `dhwAvgLoadKw` | 生活水平均负荷 (kW) |
| `persons` | 用热人数 |
| `heatedFloorAreaM2` | 供热建筑面积 (m²) |
| `simultaneityFactorKr` | 同时使用系数 |
| `uWallFloorAreaWeightedHeated` | 外墙 U 值 (W/m²·K)，面积加权 |

---

## 输出数据字段定义 (`output/summary.json`)

### 顶层结构

```json
{
  "investment": { ... },
  "operation": { ... },
  "energy_flow": { ... },
  "pareto_front": [ ... ],
  "typical_days": { ... }
}
```

### `investment` — 投资决策结果

| 字段 | 类型 | 说明 |
|------|------|------|
| `status` | string | 求解状态（"optimal"/"infeasible"/"timeout"） |
| `objective_cny` | float | 目标函数值 (元) — 年度化总成本 |
| `solver_time_s` | float | 求解时间 (秒) |
| `capacities_MW` | object | 各技术分区容量 (MW)，按 `{technology: {zone: capacity}}` 索引 |
| `storage_capacities` | object | 储热容量 (MWh) |
| `cost_breakdown_cny` | object | 成本分解：capex_cny（投资）、fuel_cny（燃料）、electricity_cny（电费）、carbon_cny（碳成本） |
| `financials` | object | 财务指标：total_investment_cny、npv_cny、irr、payback_years、horizon_years |
| `total_emission_tco2` | float | 年总排放 (tCO₂) |
| `renewable_share` | float | 可再生能源占比 |
| `lcoh_cny_per_mwh` | float | 平准化供热成本 (元/MWh) |

### `operation` — 运行调度结果

| 字段 | 类型 | 说明 |
|------|------|------|
| `status` | string | 求解状态 |
| `objective_cny` | float | 运行成本目标 (元) |
| `season_hours` | int | 全季时长（小时） |
| `source_ids` | string[] | 热源标识列表 |
| `zone_ids` | string[] | 分区标识列表 |
| `storage_ids` | string[] | 储热标识列表 |

### `energy_flow` — 能量流汇总

| 字段 | 类型 | 说明 |
|------|------|------|
| `source_gwh` | object | 各热源供热量 (GWh) |
| `demand_gwh` | object | 各分区需热量 (GWh) |
| `storage_in_gwh` | float | 储热充热量 (GWh) |
| `storage_out_gwh` | float | 储热放热量 (GWh) |
| `network_loss_gwh` | float | 管网热损失 (GWh) |
| `conservation.balanced` | bool | 能量守恒校验 |
| `totals` | object | 总汇：source_mwh、demand_mwh、pipe_loss_mwh、pump_elec_mwh 等 |

### `pareto_front[]` — Pareto 前沿

| 字段 | 类型 | 说明 |
|------|------|------|
| `cost` | float | 年度化成本 (元) |
| `emission` | float | 年排放 (tCO₂) |
| `status` | string | 求解状态 |

### `typical_days` — 典型日

| 字段 | 类型 | 说明 |
|------|------|------|
| `medoid_indices` | int[] | 典型日在全季中的索引位置 |
| `weights` | float[] | 每个典型日的权重（代表天数/总天数） |

---

## 数据预处理说明

### 1. 场景生成 (Scenario Generation)

所有场景由确定性虚拟生成器生成，输入为 `(seed,档位)` 元组：

```
seed = 42（固定）
档位 → {max_zones, n_sources, heating_season, existing_sources, technology_mix}
```

- **virtual-north-001**: 5 区 7 管、11-01→03-31、既有燃煤CHP+燃气锅炉
- **virtual-smallcity-001**: 3 区 3 管、11-01→02-28、既有燃气锅炉
- **virtual-south-001**: 4 区 6 管、12-01→02-28、无既有热源（新建）

### 2. 需求聚合 (Demand Aggregation)

分区热负荷由建筑原型逐时模拟结果聚合：

```
zone_demand(t) = Σ_buildings [floor_area × (q_envelope×ΔT(t) + q_internal_gains - q_solar) × simultaneity_factor]
```

- 建筑原型类型：`residential_light`（住宅-节能）、`residential_heavy`（住宅-非节能）、`commercial`（公建）、`industrial`（工业）
- 同时使用系数 `kr` 按建筑类型插值（附录 6-4）
- 设计负荷按 `qf` 查附录 6-1（已含 5% 管网损失，不重复加）

### 3. 典型日聚类 (Typical Day Clustering)

全季 3648 小时（151 天 × 24h）经 K-Medoids 压缩为 12 个典型日：

```
输入: 3648h × n_zones 负荷矩阵 + 3648h 气温序列
算法: K-Medoids (曼哈顿距离)
输出: 12 个 medoid 日 + 权重（代表天数比例）
用途: 投资 LP 仅在 12×288h 上构建（降低求解规模 ~30×）
```

### 4. 热源设计 (Source Design)

各 zone 热源容量按以下规则生成：

- 既有热源：按 zone 负荷比例分配
- 新建热源：按技术潜力上限（siting 约束 + 负荷需求）
- 热泵容量：COP 按环境温度折减（空气源 COP=2.5 为额定值，随 T_amb 降低）

### 5. 管网设计 (Pipe Sizing)

管径按设计负荷 + 经济比摩阻选径：

```
设计准则: ΔT = 30 K（供回水温差）
经济比摩阻: 30–70 Pa/m
流速限制: DN≥400 → v≤3.5 m/s; DN<400 → R≤300 Pa/m
```

### 6. 优化求解 (Optimization)

| 阶段 | 模型 | 规模 | 求解器 |
|------|------|------|--------|
| 投资 LP | 典型日 288h × (I×Z) 变量 | <20,000 变量 | HiGHS IPM |
| 运行 LP | 全季 3648h × (I×Z) 变量 | <100,000 变量 | HiGHS Simplex |
| Pareto | ε-约束扫描 N 点 | 投资 LP × N | HiGHS IPM |

- 目标函数：年度化总成本 = CAPEX（投资年化）+ OPEX（燃料+电费+碳成本）
- 约束：能量平衡、热源出力上下限、爬坡、管网传输、舒适温度
- 碳成本 = 排放量 × 碳价（碳价通过 `cost_breakdown.carbon_cny` 反推）

---

## 格式规范

### 数据格式

| 项目 | 规范 |
|------|------|
| 编码 | UTF-8 (无 BOM) |
| 换行 | LF |
| 缩进 | 2 空格 (JSON) |
| 数字 | 浮点保留原始精度（不人为截断） |
| 日期 | MM-DD（供热季）/ ISO 8601（时间戳） |
| 货币 | CNY（人民币元） |

### 单位约定

| 物理量 | 单位 |
|--------|------|
| 功率 | MW |
| 能量 | MWh（或 GWh，字段名标明） |
| 温度 | °C |
| 面积 | m² |
| 长度 | m |
| 管径 | mm |
| 成本 | CNY |
| 排放 | tCO₂ |
| 热价 | CNY/MWh 或 CNY/(m²·年) |
| U 值 | W/(m²·K) |
| 热损失系数 | W/(m·K) |

### 索引约定

| 索引 | 含义 |
|------|------|
| `zone_id` | 供热分区编号（"0", "1", ...） |
| `source_id` | 热源编号（"{zone}_{technology}"） |
| `pipe_id` | 管段编号（"pipe_{n}"） |
| `t` | 时间步（0-based，步长 1h） |

---

## 结果对比摘要

| 指标 | virtual-north-001 | virtual-smallcity-001 | virtual-south-001 |
|------|-------------------|----------------------|-------------------|
| 求解状态 | optimal | optimal | optimal |
| 投资 LP 耗时 (s) | 8.12 | — | — |
| 年总成本 (万元) | 88,215 | — | — |
| 年排放 (tCO₂) | 26,437 | — | — |
| 可再生能源占比 | 38.5% | — | — |
| LCOH (元/MWh) | 5,072 | — | — |
| NPV (万元) | -121,441 | — | — |
| 供热总能量 (GWh) | 2,236 | — | — |
| 管网热损失 (GWh) | 1.99 | — | — |

> 运行 LP 和 Pareto 前沿数据见各场景 `output/summary.json`。

---

## 复现方式

```bash
# 1. 安装依赖
uv sync

# 2. 重生成场景（可选，需要 composer 数据）
uv run python -m composer compose <city>

# 3. 运行投资 LP
uv run python -c "
from thermanexus.data.pipeline import run_investment;
result = run_investment('virtual-north-001')
"

# 4. 运行全季运行 LP
uv run python -c "
from thermanexus.data.pipeline import run_operation;
result = run_operation('virtual-north-001')
"

# 5. Pareto 扫描
uv run python -c "
from thermanexus.analysis.pareto import compute_pareto_front;
front = compute_pareto_front('virtual-north-001', n_points=15)
"
```

## 许可与引用

本数据集由 ThermaNexus 团队生成，仅供 Challenge Cup 2026 赛题评审使用。

---

*生成时间: 2026-08-17*
*ThermaNexus 版本: 见 `pyproject.toml`*
