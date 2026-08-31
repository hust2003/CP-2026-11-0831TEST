# 仿真结果数据表体系设计

> **赛题**：Challenge Cup 2026「揭榜挂帅」— 城镇供热源荷匹配与规划寻优
> **生成日期**：2026-08-22 | **版本**：2.0（管价幂律模型 + LCOH 修复后）
> **场景**：virtual-north-001（北方大型）/ virtual-smallcity-001（中小城）/ virtual-south-001（南方新建）

---

## 设计原则

1. **逐时分辨率**：所有运行数据时间分辨率 = 1h（赛题要求）
2. **三场景覆盖**：每表均含三场景数据（跨场景对比分析基础）
3. **评分点对齐**：每表标注对应赛题评分维度
4. **输入+输出+字典**：完整工程文件 = 输入数据 + 输出数据 + 字段定义

---

## A. 场景配置数据表（输入）

### A1. `scenario_config.csv` — 场景基础配置

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| scenario_name_cn | — | 中文档位名 |
| n_zones | — | zone 数量 |
| zone_ids | — | zone ID 列表（逗号分隔） |
| heating_season_start | — | 供热季开始（MM-DD） |
| heating_season_end | — | 供热季结束（MM-DD） |
| season_hours | h | 供热季时长 |
| n_heat_sources | — | 热源数量 |
| source_ids | — | 热源 ID 列表 |
| source_types | — | 热源类型列表 |
| existing_capacity_mw | MW | 既有热源总容量 |
| discount_rate | — | 折现率 |
| carbon_price_cny_per_tco2 | CNY/tCO₂ | 碳价 |
| electricity_price_cny_per_mwh | CNY/MWh | 平均电价 |
| fuel_coal_cny_per_mwh | CNY/MWh | 煤价 |
| fuel_gas_cny_per_mwh | CNY/MWh | 气价 |

**粒度**：每场景 1 行  
**来源**：`data/derived/{id}/scenario.json`  
**评分点**：模型架构构建

### A2. `zone_config.csv` — 分区配置

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| zone_id | — | zone 标识 |
| total_floor_area_m2 | m² | 总建筑面积 |
| peak_heat_demand_mw | MW | 峰值热负荷 |
| annual_heat_demand_mwh | MWh | 年热负荷 |
| dhw_avg_load_kw | kW | 生活热水平均负荷 |
| existing_sources | — | 既有热源（tech:MW） |
| has_existing_network | bool | 是否有既有管网 |

**粒度**：每场景 × 每 zone  
**来源**：`scenario.json → spatial.zones[]`  
**评分点**：模型架构构建 / 多尺度耦合

### A3. `source_config.csv` — 热源参数配置

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| source_id | — | 热源标识 |
| technology | — | 技术类型 |
| max_capacity_mw | MW | 最大容量上限 |
| min_load_pct | — | 最小出力百分比 |
| ramp_rate_mw_per_min | MW/min | 爬坡速率 |
| efficiency_pct | — | 效率 |
| emission_factor_tco2_per_mwh | tCO₂/MWh | 排放因子 |
| fuel_cost_cny_per_mwh | CNY/MWh | 燃料成本 |
| lifetime_years | 年 | 使用寿命 |
| capex_cny_per_kw | CNY/kW | 单位投资成本 |
| is_renewable | bool | 是否可再生 |
| is_existing | bool | 是否既有 |

**粒度**：每场景 × 每热源  
**来源**：`scenario.json → techno_economic.sources[]`  
**评分点**：模型架构构建

### A4. `building_archetypes.csv` — 建筑原型逐栋热工参数

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| zone_id | — | zone 标识 |
| building_type | — | 建筑类型 |
| total_floor_area_m2 | m² | 建筑面积 |
| qf_w_per_m2 | W/m² | 热指标 |
| tn_C | — | 室内设定温度 |
| ua_w_per_m2_k | W/(m²·K) | 围护结构传热系数 |
| window_ratio | — | 窗墙比 |
| occupancy_density_m2_per_person | m²/人员 | 人员密度 |
| internal_gains_w_per_m2 | W/m² | 内得热 |
| schedule_seed | — | 时变曲线种子 |

**粒度**：每场景 × 每 zone × 每建筑原型  
**来源**：`scenario.json → zones[].building_archetypes[]`  
**评分点**：模型架构构建 / 多尺度耦合

---

## B. 规划设计数据表（投资 LP 输出）

### B1. `capacity_allocation.csv` — 热源容量分配

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| zone_id | — | zone 标识 |
| technology | — | 技术类型 |
| new_capacity_mw | MW | 新增容量 |
| existing_capacity_mw | MW | 既有容量 |
| total_capacity_mw | MW | 总容量 |
| capacity_factor | — | 容量因子 |
| annual_generation_gwh | MWh | 年供热量 |
| capex_cny | CAPEX | 投资成本 |
| annualized_capex_cny | CNY/年 | 年化投资成本 |

**粒度**：每场景 × 每 zone × 每技术  
**来源**：`investment_results → capacities + cost_breakdown`  
**评分点**：模型架构构建（源-荷）

### B2. `storage_capacity.csv` — 储热容量分配

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| zone_id | — | zone 标识 |
| storage_type | — | 储热类型 |
| capacity_mwh | MWh | 储热容量 |
| charge_power_mw | MW | 充电功率 |
| discharge_power_mw | MW | 放电功率 |
| rte | — | 往返效率 |
| annual_cycles | 次 | 年循环次数 |
| capex_cny | CAPEX | 投资成本 |

**粒度**：每场景 × 每 zone × 每储热类型  
**来源**：`investment_results → storage_capacities`  
**评分点**：模型架构构建（储）

### B3. `pipe_network.csv` — 管网拓扑

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| pipe_id | — | 管段标识 |
| from_node | — | 起始节点 |
| to_node | — | 终止节点 |
| length_m | m | 管长 |
| diameter_mm | mm | 公称直径 |
| roughness_mm | mm | 粗糙度 |
| cost_per_m_cny | CNY/m | 单位造价 |
| total_cost_cny | CNY | 总造价 |
| design_velocity_m_s | m/s | 设计流速 |
| design_pressure_drop_kPa | kPa | 设计压降 |
| heat_loss_kw | kW | 热损失 |

**粒度**：每场景 × 每管段  
**来源**：`pipes.json + pipe_cost_cny_per_m`  
**评分点**：模型架构构建（网）

### B4. `investment_capex_detail.csv` — 投资明细

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| category | — | 投资类别（热源/储热/管网/泵） |
| technology | — | 技术类型 |
| capacity_mw | MW | 容量 |
| unit_cny | CNY | 投资额 |
| share_pct | — | 占比 |

**粒度**：每场景 × 每投资项  
**来源**：`investment_results → cost_breakdown + capacities + pipe_capex`  
**评分点**：经济性分析

---

## C. 运行调度数据表（运行 LP 输出）

### C1. `hourly_dispatch.csv` — 逐时调度（核心！）

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| timestamp | — | 时间戳（YYYY-MM-DD HH:MM） |
| timestep | — | 时间步（0-based） |
| zone_id | — | zone 标识 |
| demand_mw | MW | 热负荷 |
| {source_id}_mw | MW | 各热源出力（每源一热源类型） |
| storage_charge_mw | MW | 储热充电功率 |
| storage_discharge_mw | MW | 储热放电功率 |
| grid_import_mw | MW | 电网购电 |
| grid_export_mw | MW | 电网售电 |
| supply_mw | MW | 总出力 |
| balance_mw | MW | 供需平衡（supply-demand） |

**粒度**：每场景 × 每 zone × 每小时（north 5×3648=18240 行）  
**来源**：`operation_result → supply_mwh + demand_mwh`  
**评分点**：动态仿真能力（1h 分辨率）/ 多尺度耦合

### C2. `hourly_storage_dynamics.csv` — 储热逐时动态

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| timestamp | — | 时间步 |
| zone_id | — | zone 标识 |
| storage_id | — | 储热标识 |
| soc_mwh | MWh | 荷电状态 |
| charge_mw | MW | 充电功率 |
| discharge_mw | MW | 放电功率 |
| soc_pct | — | SOC 百分比 |

**粒度**：每场景 × 每 zone × 每储热 × 每小时  
**来源**：`operation_result → soc_by_storage`  
**评分点**：动态仿真能力

### C3. `hourly_indoor_comfort.csv` — 室内温度逐时数据

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| timestamp | — | 时间步 |
| zone_id | — | zone 标识 |
| indoor_temp_C | °C | 室内温度 |
| ambient_temp_C | °C | 室外温度 |
| comfort_lo_C | °C | 舒适带下限 |
| comfort_hi_C | °C | 舒适带上限 |
| in_comfort_band | bool | 是否在舒适带内 |
| violation_deg_C | °C | 偏离舒适带度数 |

**粒度**：每场景 × 每 zone × 每小时  
**来源**：`operation_result → indoor_temp + t_ambient`  
**评分点**：约束验证（室内温度约束）

### C4. `typical_day_profile.csv` — 典型日负荷曲线

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| zone_id | — | zone 标识 |
| typical_day_rank | — | 典型日序号（1-based） |
| hour_of_day | — | 日内小时（0-23） |
| heat_demand_mw | MW | 热负荷 |
| weight | — | 该典型日代表天数 |

**粒度**：每场景 × 每 zone × 每典型日 × 24h  
**来源**：`typical_days.json + investment_results → demand`  
**评分点**：动态仿真能力

---

## D. 能量平衡与流数据表

### D1. `energy_flow_sankey.csv` — 能流桑基图数据

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| source | — | 源节点 |
| target | — | 目标节点 |
| value_mwh | MWh | 能量流量 |
| category | — | 类别（generation/storage/loss/demand） |

**粒度**：每场景 × 每能流边  
**来源**：`investment_results → flows + energy_flow.json`  
**评分点**：可视化（系统能流图）

### D2. `load_duration_curve.csv` — 负荷持续曲线（LDC）

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| zone_id | — | zone 标识 |
| rank | — | 降序排名 |
| load_mw | MW | 负荷 |
| duration_hours | h | 持续小时 |
| cumulative_hours | h | 累计小时 |
| exceedance_probability | — | 超越概率 |

**粒度**：每场景 × 每 zone × 每典型日小时  
**来源**：`operation_result → demand_mwh`（降序排列）  
**评分点**：可视化（负荷持续曲线）

### D3. `source_load_matching.csv` — 源荷匹配（对偶边际成本）

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| zone_id | — | zone 标识 |
| timestep | — | 时间步 |
| marginal_cost_cny_per_mwh | CNY/MWh | 边际供热成本 |
| electricity_price_cny_per_mwh | CNY/MWh | 电价 |
| heat_demand_mw | MW | 热负荷 |

**粒度**：每场景 × 每 zone × 每典型日小时  
**来源**：`duals.json + operation_result`  
**评分点**：源荷匹配热力图 / 多尺度耦合

### D4. `energy_balance_zone.csv` — 逐 zone 能量平衡

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| zone_id | — | zone 标识 |
| total_supply_mwh | MWh | 总供给 |
| total_demand_mwh | MWh | 总需求 |
| network_loss_mwh | MWh | 管网损失 |
| storage_charge_mwh | MWh | 储热充电 |
| storage_discharge_mwh | MWh | 储热放电 |
| balance_error_mwh | MWh | 平衡误差 |
| conservation_satisfied | bool | 能量守恒是否满足 |

**粒度**：每场景 × 每 zone  
**来源**：`energy_flow.json`  
**评分点**：动态仿真能力 / 能量守恒验证

### D5. `source_generation_annual.csv` — 分源年发电量

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| source_id | — | 热源标识 |
| technology | — | 技术类型 |
| annual_generation_mwh | MWh | 年发电量 |
| share_pct | — | 占比 |
| capacity_factor | — | 容量因子 |
| full_load_hours | h | 满负荷小时数 |
| fuel_consumption_mwh | MWh | 燃料消耗 |
| electricity_consumption_mwh | MWh | 电耗 |

**粒度**：每场景 × 每热源  
**来源**：`energy_flow.json → source_gwh`  
**评分点**：模型架构 / 源荷匹配

---

## E. 经济性分析数据表

### E1. `financial_summary.csv` — 财务摘要

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| total_investment_cny | CNY | 总投资 |
| annual_opex_cny | CNY/年 | 年运行成本 |
| annual_revenue_cny | CNY/年 | 年收入（售热/调峰） |
| annual_net_cny | CNY/年 | 年净现金流 |
| npv_cny | CNY | 净现值（30年） |
| irr | — | 内部收益率 |
| payback_years | 年 | 静态回收期 |
| discounted_payback_years | 年 | 动态回收期 |
| lcoh_cny_per_mwh | CNY/MWh | 平准化供热成本 |
| horizon_years | 年 | 外推年限 |
| discount_rate | — | 折现率 |

**粒度**：每场景 1 行  
**来源**：`investment_results → financials`  
**评分点**：经济性分析（投资回报）

### E2. `cost_breakdown.csv` — 成本分解

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| category | — | 成本类别 |
| subcategory | — | 子类 |
| annual_cost_cny | CNY/年 | 年成本 |
| share_pct | — | 占比 |
| unit | — | 单位 |

**类别**：CAPEX（热源/储热/管网/泵）/ OPEX（燃料/电力/碳/维护）  
**粒度**：每场景 × 每成本项  
**来源**：`investment_results → cost_breakdown`  
**评分点**：经济性分析

### E3. `lcoh_waterfall.csv` — LCOH 瀑布分解

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| component | — | 成本构成 |
| cost_cny_per_mwh | CNY/MWh | 单位成本 |
| cumulative_cny_per_mwh | CNY/MWh | 累计成本 |
| share_pct | — | 占比 |

**构成**：年化 CAPEX + 燃料 + 电力 + 碳 + 维护  
**粒度**：每场景 × 每成本构成  
**来源**：`cost_breakdown + financials`  
**评分点**：经济性分析

### E4. `incremental_finance.csv` — 增量财务（改造 vs 不改造）

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| case | — | 方案（改造/do-nothing） |
| capex_cny | CAPEX | 投资 |
| annual_opex_cny | CNY/年 | 年运行成本 |
| peak_coverage_pct | — | 峰值覆盖 |
| peak_deficit_mw | MW | 峰值缺口 |
| emission_intensity_tco2_per_mwh | tCO₂/MWh | 排放强度 |
| lcoh_cny_per_mwh | CNY/MWh | LCOH |

**粒度**：每场景 × 2（改造/不改造）  
**来源**：需实验（`financial_compare.py`）  
**评分点**：多方案对比分析

---

## F. 排放分析数据表

### F1. `emission_summary.csv` — 排放摘要

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| total_emission_tco2 | tCO₂ | 总排放 |
| total_heat_gwh | MWh | 总供热量 |
| emission_intensity_tco2_per_mwh | tCO₂/MWh | 排放强度 |
| emission_intensity_kgco2_per_m2 | kgCO₂/m² | 单位面积排放强度 |
| renewable_share_pct | — | 可再生能源占比 |
| carbon_price_cny_per_tco2 | CNY/tCO₂ | 碳价 |
| carbon_cost_cny | CNY | 碳成本 |

**粒度**：每场景 1 行  
**来源**：`investment_results → total_emission_tco2 + energy_flow`  
**评分点**：环保性分析

### F2. `emission_by_source.csv` — 分源排放

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| source_id | — | 热源标识 |
| technology | — | 技术类型 |
| emission_tco2 | tCO₂ | 排放量 |
| generation_mwh | MWh | 供热量 |
| emission_factor_tco2_per_mwh | tCO₂/MWh | 排放因子 |
| share_pct | — | 占比 |

**粒度**：每场景 × 每热源  
**来源**：`energy_flow → source_gwh × emission_factor`  
**评分点**：环保性分析

### F3. `carbon_price_sensitivity.csv` — 碳价敏感性

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| carbon_price_cny_per_tco2 | CNY/tCO₂ | 碳价 |
| total_emission_tco2 | tCO₂ | 总排放 |
| emission_intensity_tco2_per_mwh | tCO₂/MWh | 排放强度 |
| coal_share_pct | — | 煤电占比 |
| biomass_share_pct | — | 生物质占比 |
| waste_heat_share_pct | — | 余热占比 |
| storage_soc_max_mwh | MWh | 储热最大 SOC |
| lcoh_cny_per_mwh | CNY/MWh | LCOH |

**粒度**：每场景 × 每碳价档位（80/200/500）  
**来源**：需实验（`carbon_sweep.py`）  
**评分点**：多方案对比 / 敏感性分析

---

## G. 多目标与方案对比数据表

### G1. `pareto_front.csv` — 成本-排放 Pareto 前沿

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| point_index | — | Pareto 点序号 |
| cost_cny | CNY | 成本目标值 |
| emission_tco2 | tCO₂ | 排放目标值 |
| is_knee_point | bool | 是否为膝点 |
| dominant_tech | — | 主导技术 |

**粒度**：每场景 × 每 Pareto 点（~15 点）  
**来源**：需实验（`pareto_sweep.py`）  
**评分点**：多目标协同与收敛性

### G2. `sensitivity_tornado.csv` — 敏感性龙卷塔

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| parameter | — | 参数名 |
| perturbation_pct | — | 扰动百分比 |
| lcoh_cny_per_mwh | CNY/MWh | LCOH |
| impact_pct | — | 相对基线影响 |
| direction | — | 方向（+/−） |

**参数**：coal_price / gas_price / carbon_price / demand_scale / discount_rate  
**粒度**：每场景 × 每参数 × 每扰动  
**来源**：需实验（`sensitivity_sweep.py`）  
**评分点**：多方案对比 / 敏感性分析

### G3. `technology_screening.csv` — 技术组合筛选

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| variant_id | — | 变体标识 |
| coal_chp_enabled | bool | 煤电是否启用 |
| gas_boiler_enabled | bool | 燃气是否启用 |
| biomass_enabled | bool | 生物质是否启用 |
| heat_pump_enabled | bool | 热泵是否启用 |
| solar_enabled | bool | 太阳能是否启用 |
| status | — | 求解状态 |
| cost_cny | CNY | 成本 |
| emission_tco2 | tCO₂ | 排放 |
| lcoh_cny_per_mwh | CNY/MWh | LCOH |

**粒度**：每场景 × 每技术组合变体  
**来源**：需实验（`technology_screening.py`）  
**评分点**：方案遍历广度（L19）

### G4. `scenario_comparison.csv` — 三场景对比汇总

| 字段 | 单位 | 说明 |
|------|------|------|
| indicator | — | 指标名 |
| unit | — | 单位 |
| virtual_north_001 | — | 北方大型值 |
| virtual_smallcity_001 | — | 中小城值 |
| virtual_south_001 | — | 南方新建值 |
| best_scenario | — | 最优场景 |
| note | — | 说明 |

**指标**：投资/LCOH/排放/可再生占比/储热容量/IRR/NPV/...  
**粒度**：每指标 1 行（跨场景对比）  
**来源**：汇总以上各表  
**评分点**：多方案对比分析

### G5. `traditional_scheme_comparison.csv` — 传统方案对比

| 字段 | 单位 | 说明 |
|------|------|------|
| scenario_id | — | 场景标识 |
| scheme | — | 方案（LP优化/总量平衡/经验定容/merit-order） |
| capex_cny | CNY | 投资 |
| annual_opex_cny | CNY/年 | 运行成本 |
| emission_tco2 | tCO₂ | 排放 |
| lcoh_cny_per_mwh | CNY/MWh | LCOH |
| cost_gap_pct | — | 成本差异 |
| emission_gap_pct | — | 排放差异 |

**粒度**：每场景 × 每方案  
**来源**：需实验（`traditional_scheme.py`）  
**评分点**：多方案对比分析

---

## H. 数据字典与说明文档

### H1. `data_dictionary.csv` — 字段定义总表

| 字段 | 说明 |
|------|------|
| table_name | 所属报表 |
| field_name | 字段名 |
| unit | 单位 |
| dtype | 数据类型 |
| description | 说明 |
| value_range | 取值范围 |
| source | 数据来源 |

**粒度**：每报表 × 每字段  
**评分点**：工程文件完整性

### H2. `data_preprocessing_notes.md` — 数据预处理说明

内容包括：
- 数据来源与生成流程
- 典型日聚类方法（K=12, k-medoids）
- 投资 LP → 运行 LP 两阶段分解
- 缺失值处理
- 单位换算说明
- 数据质量检查

---

## 汇总表

| 类别 | 表数 | 已有数据可生成 | 需额外实验 |
|------|------|--------------|-----------|
| A. 场景配置 | 4 | 4 | 0 |
| B. 规划设计 | 4 | 4 | 0 |
| C. 运行调度 | 4 | 4 | 0 |
| D. 能量平衡 | 5 | 5 | 0 |
| E. 经济性 | 4 | 3 | 1（增量财务） |
| F. 排放 | 3 | 2 | 1（碳价敏感性） |
| G. 多目标对比 | 5 | 1（场景对比） | 4 |
| H. 数据字典 | 2 | 0（文档） | 0（文档） |
| **合计** | **31** | **23** | **6** |

---

## 实施优先级

| 优先级 | 表 | 理由 |
|---------|---|------|
| P0 | A1-A4, B1-B4, C1, D1-D2, E1, F1, G4 | 赛题基础交付，已有数据可生成 |
| P0 | C2-C4, D3-D5, E2-E3, F2 | 核心分析数据，已有数据 |
| P1 | G1（Pareto）, G2（敏感性） | 多目标协同评分点，需实验 |
| P1 | E4（增量财务）, F3（碳价敏感性） | 多方案对比，需实验 |
| P2 | G3（技术筛选）, G5（传统对比） | 差异化亮点，需实验 |
| P2 | H1-H2（数据字典） | 工程文档，可最后生成 |
