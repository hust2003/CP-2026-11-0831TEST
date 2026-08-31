# S7 Spec — 风电源接入：高波动可再生能源叙事

> 日期: 2026-08-05 | 总设计: 2026-08-05-network-restructure-design.md 批次 D | 依赖: A 批稳定

## 1. 目标

赛题题目明确"高波动可再生能源接入"——现状源目录仅 solar_thermal（供热型），
无风电。S7 新增风电供热源（风电→电锅炉/热泵耦合或直接风电供热），补全
"高波动可再生"叙事（答辩：可再生能源消纳 + 电热耦合）。

## 2. 事实基础（2026-08-05 实证）

- techno_economic.json：顶层 [_meta, source_params, storage_params]——源参数在 source_params
  （实际 8 源：多出 water_source_hp/industrial_waste_heat；solar_thermal 字段模板：
  name/grade/source_type/capex_CNY_per_kW/opex_fixed_CNY_per_kW_year/opex_variable_CNY_per_MWh/
  lifetime_years/efficiency/ramp_rate_pct_per_h/min_load_pct/max_load_mw/fuel_type/
  emission_factor_tCO2_per_MWh，grade="low"）
- 现有源：coal_chp/gas_boiler/air_source_hp/solar_thermal/biomass_boiler/electric_boiler
  （default_enabled_sources，scenario_defaults.yaml:52-58；场景 JSON 实际键为
  `technologies.sources`，v2 命名修正）
- 电热耦合已有：electric_boiler + air_source_hp（电价逐时 → LP 电热耦合）
- **风速数据（v2 P1-1 修正）**：composer weather_mapper 的 wind 仅 12 个全年均值
  （`_compute_wind_speed_avg`，来自 8 档频次矩阵 wind_json）；typical_year_json 不含 wind。
  **逐时风速已有：ERA5 parquet（data/external/weather/，D55 单注入）→
  `thermanexus/data/weather.py::WeatherData.wind_speed`（wind_speed_10m 逐时）**——
  功率曲线基于此生成；composer 年均风速仅作校验

## 3. 规格

### 3.1 风电供热源（推荐形态：wind_heat——风电直供电锅炉/热泵耦合）

- source_params 新增 `wind_heat`：照抄 solar_thermal 模板（v2 补全）：
  `source_type:"new"`（进 x_new 投资决策）、grade="low"、capex_CNY_per_kW、opex 双项、
  **lifetime_years**、efficiency（电热转换=1 或热泵 COP 场景配置）、ramp_rate、min_load、
  max_load_mw、fuel_type="wind"、emission_factor=0
- **逐时可用度是新机制（v2 P1-2 修正，非复用）**：现状 solar_thermal 在 LP 仅受静态
  `max_load_mw` 上限（_capacity.py:57/_siting.py:25），solar_irradiance 透传不被消费。
  新增：ModelInput 字段 `wind_capacity_factor[t]`（ERA5 风速 → 风机功率曲线参数化：
  切入/额定/切出风速 + 幂律指数）→ LP 约束 `x_out[wind,i,z,t] ≤
  wind_capacity_factor[t] × x_new[wind,i,z]`（逐时上界，**天然允许隐式弃风**，明示）
- **电耗口径（v2 钉死）**：风→电锅炉/热泵耗电 emission=0、无燃料成本（燃料 OPEX 0）——
  与电网电（按 grid_emission_factor 计碳）的电热耦合经济性来源；对比叙事
  "风电替代电网电"的碳减排量化
- 高波动叙事：风电出力逐时波动 → LP 逐时调度（与电价/负荷互动）——运行 LP 全季验证

### 3.2 场景启用

- enabled_sources 增加 wind_heat（默认关闭，场景配置开启——新增 xian 对比实验：
  有/无风电的 Pareto 前沿）
- 答辩素材：风电接入前后成本/排放/源组合对比

## 4. 验收标准

1. wind_heat 源参数 + 出力曲线进 ModelInput + LP 可行（virtual-small 单测）
2. xian 有/无风电 Pareto 对比报告
3. 全量回归绿
