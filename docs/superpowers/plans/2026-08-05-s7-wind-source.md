# S7 风电源 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** wind_heat 源接入（source_params + 逐时可用度 + LP 约束）+ xian 有/无风电 Pareto 对比（S7 spec v2）。

**Architecture:** 权威规格 docs/superpowers/specs/2026-08-05-s7-wind-source-spec.md（v2）。依赖：A 批稳定（LP 结果结构）。实证：逐时风速 = ERA5 parquet（data/external/weather/）→ `WeatherData.wind_speed`（**非 xauat 典型年**）；逐时可用度是**新机制**（solar 现仅静态 max_load_mw 上限）。

**Tech Stack:** Python / Pyomo / pandas / pytest / ruff / mypy --strict

---

### Task 1: wind_heat 源参数 + 逐时可用度

**Files:** Modify: `data/resources/techno_economic.json`（source_params 增 wind_heat——照抄 solar_thermal 模板：name/grade="low"/**source_type="new"**/capex_CNY_per_kW/opex 双项/**lifetime_years**/efficiency/ramp_rate/min_load_pct/max_load_mw/fuel_type="wind"/emission_factor=0）；Modify: `thermanexus/data/weather.py` 或 ModelInput 组装链（`wind_capacity_factor[t]`：ERA5 风速 → 功率曲线参数化：切入 3/额定 12/切出 25 m/s + 幂律指数）；Modify: `contracts/model_input.py`（字段）；Test: 功率曲线 + 字段注入

- [ ] **Step 1: Write failing test** — 风速序列 → capacity_factor ∈ [0,1] 单调分段（切入/额定/切出行为）；ModelInput 字段存在
- [ ] **Step 2: Run to verify failure**
- [ ] **Step 3: Implement** — source_params + 功率曲线纯函数 + ModelInput 字段 + pipeline 组装（7 城 ERA5 parquet 读取）
- [ ] **Step 4: Run to verify pass**
- [ ] **Step 5: Commit** — `feat(contracts,data): wind_heat source params and hourly capacity factor (S7 T1)`

---

### Task 2: LP 逐时可用度约束 + 场景启用

**Files:** Modify: `thermanexus/optimization/constraints/_capacity.py`（或新约束：`x_out[wind,i,z,t] ≤ wind_capacity_factor[t] × x_new[wind,i,z]`——逐时上界，**天然隐式弃风**，spec v2 P1-2 明示）；Modify: 场景 enabled 源（xian 对比实验启用 wind_heat）；Test: 约束语义 + 弃风行为

- [ ] **Step 1: Write failing test** — 逐时上界生效（某时步可用度低 → x_out 受限）；弃风合法（上界非强制满发）；投资层 x_new 容量决策（source_type="new"）
- [ ] **Step 2: Run to verify failure**
- [ ] **Step 3: Implement** — 约束 + 场景启用
- [ ] **Step 4: Run to verify pass** — virtual-small 单测 LP 可行
- [ ] **Step 5: Commit** — `feat(optimization): wind hourly availability constraint with implicit curtailment (S7 T2)`

---

### Task 3: 对比报告

- [ ] **Step 1: xian 有/无风电** — Pareto 前沿对比（成本/排放/源组合；风电电耗 emission=0 口径——风→电锅炉无燃料成本 vs 电网电按 grid_emission_factor 计碳，spec v2 P1-2 口径）
- [ ] **Step 2: 报告** — docs/demo/ 风电接入价值段（高波动可再生叙事）
- [ ] **Step 3: 全量回归** + Commit — `docs(demo): wind integration Pareto comparison (S7 T3)`
