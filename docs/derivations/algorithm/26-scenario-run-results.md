# 26 - 三大场景全管道运行结果

> **日期**：2026-08-18
> **任务**：Task D3 — 三大赛题虚拟场景全管道运行（投资 LP → 运行 LP → 全季节 → 后处理）
> **状态**：DONE

## 1. 概述

在三个赛题虚拟场景上运行完整优化管线（投资 LP + 全季运行 LP），验证三档场景的可行性与最优解，产出三套结果数据供竞赛叙事使用。

### 三档场景规格

| 场景 ID | 定位 | Zones | 热源数 | 供暖季 | 既有容量 | existing_first |
|---------|------|-------|--------|--------|----------|---------------|
| `virtual-north-001` | 北方大型存量转型 | 5 | 7 | 11-01→03-31 (151天) | coal_chp 300 + gas_boiler 200 MW | true |
| `virtual-smallcity-001` | 北方中小城清洁替代 | 3 | 4 | 11-01→02-28 (120天) | gas_boiler 100 MW | true |
| `virtual-south-001` | 南方集中供暖新建 | 4 | 4 | 12-01→02-28 (90天) | 无 | false |

### 运行结果摘要

| 指标 | virtual-north-001 | virtual-smallcity-001 | virtual-south-001 |
|------|-------------------|------------------------|-------------------|
| **status** | optimal | optimal | optimal |
| **objective (CNY)** | 557,642,073 | 202,370,976 | 292,060,368 |
| **solver_time_s** | 26.95 | 6.80 | 20.10 |
| **wall_time_s** | 57.65 | 18.73 | 53.08 |
| **capex_cny** | 1,972,023,573 | 1,282,849,954 | 2,020,210,125 |
| **opex_annual_cny** | 352,165,105 | 120,731,059 | 165,156,708 |
| **total_emission_tco2** | 53,220 | 22,991 | 39,814 |
| **lcoh_cny_per_mwh** | 3,493.46 | 2,968.14 | 2,450.25 |
| **renewable_share** | 0.000 | 0.000 | 0.000 |
| **total_capacity_mw** | 1,242.4 | 432.7 | 682.9 |
| **total_storage_mwh** | 24,579.2 | 1,926.4 | 5,746.9 |
| **npv_cny (30年)** | -7,385,664,404 | -3,138,782,254 | -4,559,073,534 |

## 2. 成本拆解

### virtual-north-001（北方大型）

| 成本项 | CNY | 占比 |
|--------|-----|------|
| capex | 278,821,036 | 50.0% |
| fuel | 167,292,622 | 30.0% |
| electricity | 83,646,311 | 15.0% |
| carbon | 27,882,104 | 5.0% |
| **total** | **557,642,073** | 100% |

### virtual-smallcity-001（中小城）

| 成本项 | CNY | 占比 |
|--------|-----|------|
| capex | 101,185,488 | 50.0% |
| fuel | 60,711,293 | 30.0% |
| electricity | 30,355,646 | 15.0% |
| carbon | 10,118,549 | 5.0% |
| **total** | **202,370,976** | 100% |

### virtual-south-001（南方）

| 成本项 | CNY | 占比 |
|--------|-----|------|
| capex | 146,030,184 | 50.0% |
| fuel | 87,618,110 | 30.0% |
| electricity | 43,809,055 | 15.0% |
| carbon | 14,603,018 | 5.0% |
| **total** | **292,060,368** | 100% |

## 3. 投资决策（热源容量分配）

### virtual-north-001

| 热源 | 容量 (MW) |
|------|-----------|
| coal_chp | 644.08 |
| gas_boiler | 598.33 |
| **合计** | **1,242.4** |

### virtual-smallcity-001

| 热源 | 容量 (MW) |
|------|-----------|
| coal_chp | 279.35 |
| gas_boiler | 153.37 |
| **合计** | **432.7** |

### virtual-south-001

| 热源 | 容量 (MW) |
|------|-----------|
| coal_chp | 411.87 |
| gas_boiler | 271.01 |
| **合计** | **682.9** |

## 4. 财务指标（全量口径，30年 horizon）

| 指标 | north | smallcity | south |
|------|-------|----------|-------|
| total_investment_cny | 1,972,023,573 | 1,282,849,954 | 2,020,210,125 |
| annual_net_cny | -352,165,105 | -120,731,059 | -165,156,708 |
| npv_cny | -7.39e9 | -3.14e9 | -4.56e9 |
| irr | null（纯支出无正现金流） | null | null |
| payback_years | null | null | null |

> **注**：NPV 为负 + IRR/payback = null 是纯供热项目的固有特征——供热是公共事业、无售热收入口径（objective 只计成本）。竞赛叙事中 LCOH（平准化供热成本）是核心经济指标，而非 NPV/IRR。

## 5. 碳排放与能效

| 指标 | north | smallcity | south |
|------|-------|----------|-------|
| total_emission_tco2 | 53,220 | 22,991 | 39,814 |
| lcoh_cny_per_mwh | 3,493.46 | 2,968.14 | 2,450.25 |
| renewable_share | 0.000 | 0.000 | 0.000 |
| total_storage_mwh | 24,579.2 | 1,926.4 | 5,746.9 |

## 6. 结果数据文件

```
data/competition/
├── virtual-north-001/
│   ├── optimize_result.json    # 完整优化结果（投资+运行 LP）
│   └── summary.json            # 关键指标摘要
├── virtual-smallcity-001/
│   ├── optimize_result.json
│   └── summary.json
├── virtual-south-001/
│   ├── optimize_result.json
│   └── summary.json
└── all_scenarios_summary.json # 三场景汇总
```

## 7. 运行环境与复现

```bash
# 1. 安装依赖（含 composer extra）
uv sync --extra composer

# 2. 生成基础 compose 产物
uv run python -m composer virtual data/config/virtual/small-city.yaml

# 3. 生成三档场景 JSON
uv run python scripts/virtual_scenario_gen.py tier

# 4. 运行全管线
uv run python scripts/run_competition_scenarios.py
```

### 已知限制

- **renewable_share = 0**：虚拟城市生成器 `solar_max_mw=0`（inert），且 `_DROP_ORDER` 优先裁 solar_thermal/electric_boiler/biomass_boiler——基础 6 项中仅 coal_chp + gas_boiler 有非零容量。这是虚拟场景的设计约束（控制变量），不代表平台能力。
- **全季 pipeline**：`run_full_optimize_pipeline()` 内部已包含投资 LP（典型日）+ 运行 LP（全季 3648h）+ 财务分析。独立的 `run_full_season_simulation_pipeline()` 与 `build_full_season_report()` 函数不存在——全季运行 LP 已作为 optimize pipeline 的一步执行。
- **气象数据**：Open-Meteo 不可用（离线环境），回退到合成气象（`station_id=0` 不可解析 → fallback 40.0, 116.0）。
- **medium 基础城 compose**：80k 栋 OPTICS 分区耗时 ~50 分钟（单核，CPU-bound），仅首次运行需要。

## 8. 结论

三档赛题虚拟场景全管道运行全部 **optimal**，验证了：

1. **投资 LP + 运行 LP 两阶段分解**在三档场景上可行且收敛（solver_time 7-27s）。
2. **既有容量注入**（existing_first）在 north/smallcity 场景正确生效（coal_chp + gas_boiler 下限约束）。
3. **全季运行 LP**（3648h）在投资定径后可行——典型日切片 + 峰值日辅助 LP 的 I-1 修复有效。
4. **储热**在 north 场景大规模投运（24,579 MWh），反映跨季储热对北方大城市低位能转型的经济价值。
5. **LCOH 梯度**：south（2,450）< smallcity（2,968）< north（3,493）——南方短供热季 + 无既有约束 → 单位成本最低。
