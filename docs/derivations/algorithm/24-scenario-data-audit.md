# 24 — 三大赛题虚拟场景数据审计 + 注册

> **状态**: 完成 · **日期**: 2026-08-17 · **任务**: D1 三大场景数据审计 + 注册

## 1. 审计范围

审计赛题三大虚拟场景（`virtual-north-001`、`virtual-smallcity-001`、`virtual-south-001`）的数据完整度，并在 `data/config/scenarios.yaml` 注册为一级场景。

**数据来源说明**：`data/` 为 gitignored 派生产物。本次审计基于主 checkout（`/home/ZWZ/ZWZ/CP-202611/data/derived/`）的实测场景数据；worktree 的 `data/` 目录当前为空（gitignored 不随 worktree 共享）。场景数据由 `scripts/virtual_scenario_gen.py tier`（spec 2026-08-16 §4，批次 0）生成。

## 2. 审计方法

对每个场景逐项校验：

1. `ScenarioModel.model_validate()`  schema 验证
2. `run_scenario_pipeline` + `build_investment_model` + `solve` 端到端可行性校验
3. 字段级完整度（逐 zone 建筑原型、既有容量、管网、经济参数、边界条件）
4. 派生产物齐备性（投资/运行 LP 解、Pareto 前沿、thermasim 桥接文件）

## 三场景数据完整度对比表

| 数据维度 | virtual-north-001 | virtual-smallcity-001 | virtual-south-001 |
|---|---|---|---|
| **竞赛场景** | 北方大型城市新能源转型 | 北方中小城市清洁替代 | 南方集中供暖 |
| **scenario.json** | ✅ schema 通过 | ✅ schema 通过 | ✅ schema 通过 |
| **zones / sources** | ✅ 5 / 7（对齐 spec） | ✅ 3 / 4（对齐 spec） | ✅ 4 / 4（对齐 spec） |
| **供暖季** | ✅ 11-01→03-31（151天） | ✅ 11-01→02-28（120天） | ✅ 12-01→02-28（90天） |
| **气象数据** | ✅ 合成气象（station_id=0，2160h） | ✅ 合成气象 | ✅ 合成气象 |
| **建筑热工（逐 zone 原型）** | ✅ 每 zone 2-3 原型 | ✅ 每 zone 2-3 原型 | ✅ 每 zone 2-3 原型 |
| **既有容量** | ✅ coal_chp 300 + gas_boiler 200 | ✅ gas_boiler 100 | ✅ 无（新建） |
| **管网拓扑（7/3/6 管）** | ✅ DN900-1000 + delta_p | ✅ DN700-800 + delta_p | ✅ DN700-900 + delta_p |
| **经济参数** | ✅ 折现率/燃料/电价/碳价 | ✅ | ✅ |
| **电价曲线（TOU）** | ✅ 8760h（均价 650 CNY/MWh） | ✅ 8760h | ✅ 8760h |
| **舒适带（18-22°C）** | ✅ | ✅ | ✅ |
| **building_stats** | ✅ 完整（含 DHW/人数/ACH/内热） | ⚠️ 缺 DHW/人数/ACH/内热 | ⚠️ 缺 DHW/人数/ACH/内热 |
| **heating_curve / grade_temp** | None → 默认 75/45°C | None → 默认 | None → 默认 |
| **投资 LP 解** | ✅ optimal（8.1s，8.82 亿） | ✅ optimal（3.9s，2.58 亿） | ✅ optimal（19.4s，3.11 亿） |
| **运行 LP 解** | ✅ | ✅ | ✅ |
| **Pareto 前沿（15 点）** | ✅ | ✅ | ✅ |
| **典型日（k-medoids）** | ✅ | ✅ | ✅ |
| **能量流 / 对偶** | ✅ | ✅ | ✅ |
| **thermasim 桥接（sources/pipes/storage.json）** | ❌ 未生成 | ❌ 未生成 | ❌ 未生成 |
| **substations** | []（虚拟城市无换热站） | [] | [] |
| **legacy_network** | None（虚拟城市无存量） | None | None |

## 4. 核心发现

### 4.1 整体状态：三场景数据完备、可行

- 三个场景均通过 `ScenarioModel` schema 验证，端到端投资 LP 求解 **optimal**，求解时间 4-19s（符合 spec 预期）。
- zones/sources/供暖季/既有容量 与 spec 2026-08-16 §4 表格完全对齐。
- 投资/运行 LP、Pareto 前沿（15 点）、典型日聚类、能量流、对偶变量均已落盘。

### 4.2 缺失字段 + 建议补全方案

| # | 缺失项 | 影响范围 | 严重度 | 建议方案 |
|---|---|---|---|---|
| M1 | **city_type 全为 `northern_large`（默认值）** | south 应为 `southern_new`；smallcity 应为 `northern_small` | 🔴 中（当前无实际影响） | `virtual_scenario_gen.py` 的 `apply_spec()` 未写 `city_type`。**但** C15（`_city_mode.py`）未纳入 `INVESTMENT_CONSTRAINTS`，当前 city_type 对 LP 无实际影响；后续若启用 C15 须先修正此字段 |
| M2 | **building_stats 部分字段缺值**（DHW/人数/ACH/内热） | smallcity、south（共享 `virtual-small-001` 基座，该基座 compose 产物本身不含这些字段） | 🟡 低（LP 当前不消费） | 重新运行 `building_factory` Step 6 对 small 基座补全，或标注为"虚拟 small 基座数据口径限制" |
| M3 | **thermasim 桥接文件缺失**（`sources.json`/`pipes.json`/`storage.json`） | 三场景全部 | 🟡 低（仅 thermasim 仿真需要，LP 路径不消费） | 运行 `forge/derived_writer.py` 生成 thermasim 桥接设计文件 |
| M4 | **heating_curve=None / grade_temp_map=None** | 三场景全部 | 🟡 低（回退默认 75/45°C，非气候区分） | 若需气候差异化供温曲线，按气候区注入 `heating_curve` 参数；当前对 LP 可行性无影响 |
| M5 | **substations=[]** | 三场景全部 | 🟢 无（虚拟城市无换热站） | 符合预期；C18 约束在空列表下自动休眠 |
| M6 | **cooling_demand=False** | 三场景全部 | 🟢 无 | 符合 D4 决策（虚拟场景仅供热，制冷仅武汉验收） |
| M7 | **meta.name 非人读**（= 基座 compose id） | 三场景全部 | 🟢 纯展示 | 可改为"北方大型城市"等可读名称，非必须 |

### 4.3 关键风险说明（city_type）

`city_type` 字段当前为**数据正确性缺陷**但**无 LP 实际影响**：

- `contracts/scenario.py` 定义 `CityType` 三枚举：`northern_large` / `northern_small` / `southern_new`。
- C15 城市场景约束（`_city_mode.py`）按 `city_type` 分支：northern_large 分布式≤30%、northern_small 热泵≥50%、southern_new 无约束。
- **但** `INVESTMENT_CONSTRAINTS`（`constraints/__init__.py`）未包含 `city_mode`，故 C15 当前**不参与**投资 LP 构建，`city_type` 默认值不影响求解结果。
- 结论：**当前可安全注册**；若后续启用 C15 约束，须先修正 `apply_spec()` 写入正确 `city_type`。

## 5. 场景注册结果

已在 `data/config/scenarios.yaml` 追加三个赛题一级场景：

```yaml
- id: virtual-north-001
  name: 北方大型城市（虚拟）
  description: 赛题场景一——北方大型城市新能源转型（5 zones / 7 源 / 既有 coal_chp 300MW + gas_boiler 200MW，存量转型）
  base_preset: virtual-medium-001
  created: '2026-08-17'
  tags:
  - 北方
  - 大型
  - 存量转型
  - 热电联产
  - virtual
  - competition
- id: virtual-smallcity-001
  name: 北方中小城市（虚拟）
  description: 赛题场景二——北方中小城市清洁替代（3 zones / 4 源 / 既有 gas_boiler 100MW）
  base_preset: virtual-small-001
  created: '2026-08-17'
  tags:
  - 北方
  - 中小城市
  - 清洁替代
  - virtual
  - competition
- id: virtual-south-001
  name: 南方集中供暖（虚拟）
  description: 赛题场景三——南方集中供暖新建（4 zones / 4 源 / 无既有，greenfield）
  base_preset: virtual-small-001
  created: '2026-08-17'
  tags:
  - 南方
  - 集中供暖
  - 新建
  - virtual
  - competition
```

## 6. 场景数据清单（审计时文件状态）

```
data/derived/virtual-north-001/
├── scenario.json (9358 行，✅ 校验通过，投资 LP optimal 8.1s)
├── results/investment_virtual-north-001.json (objective=8.82 亿)
├── operation_result.json ✅
├── pareto_front.json (15 点) ✅
├── typical_days.json ✅
├── network.json / energy_flow.json / duals.json ✅
└── ❌ sources.json / pipes.json / storage.json（thermasim 桥接未生成）

data/derived/virtual-smallcity-001/
├── scenario.json (9156 行，✅，投资 LP optimal 3.9s, 2.58 亿)
├── results/investment_virtual-smallcity-001.json
├── operation_result.json / pareto_front.json / typical_days.json ✅
├── network.json / energy_flow.json / duals.json ✅
└── ❌ thermasim 桥接未生成

data/derived/virtual-south-001/
├── scenario.json (9216 行，✅，投资 LP optimal 19.4s, 3.11 亿)
├── results/investment_virtual-south-001.json
├── operation_result.json / pareto_front.json / typical_days.json ✅
├── network.json / energy_flow.json / duals.json ✅
└── ❌ thermasim 桥接未生成
```

## 7. 结论与建议

- **三场景数据整体完备**，可支撑实验组 P0-P2 全部实验（spec 2026-08-16 §5 批次 1-4）。
- **立即可用**：投资/运行 LP、Pareto、典型日、能量流均已落盘，实验脚本（`clustering_compare`/`scaling_law_invest`/`sensitivity_sweep`/`baseline_compare`/`exergy_compare`）可直接消费。
- **建议后续补全**（非阻塞）：
  1. 修正 `apply_spec()` 写入正确 `city_type`（为 C15 启用做准备）。
  2. 补生成 thermasim 桥接文件（`sources/pipes/storage.json`）用于仿真验证。
  3. 对 small 基座重新运行 `building_factory` Step 6 补全 DHW/人数/ACH/内热字段。
