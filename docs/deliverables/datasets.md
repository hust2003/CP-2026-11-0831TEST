# 输入输出数据集说明（提交物：输入输出数据集 + 字段定义）

> 赛题 §五 工程文件要求：对应场景的**输入输出数据集（附带数据预处理说明、字段定义等说明文档）**。
> 本文件为字段定义主文档；数据实体随源代码包提供（`data/derived/{scenario_id}/` 目录结构见
> `data/derived/README.md`，数据库见 `data/processed/README.md`——两库均由脚本从原始数据可复现）。
> 单位约定：LP 域功率 MW、能量 MWh、金额 CNY、温度 °C、管径 mm。

## 1. 数据流总览（预处理说明）

```
外部原始数据（仅经 composer 注入，架构硬约束）
  ├─ data/raw/buildingdata-xauat/ → build-db-xauat.py → data/processed/buildingdata-xauat.db（1045 站气象/气候区）
  ├─ data/raw/statistical-data-cnki/ → build-db-cnki.py → data/processed/statistical-data-cnki.db（105 指标/378 地域）
  └─ data/external/weather/{station}_2024.parquet（ERA5 再分析：温度/辐照/风速，本地化逐时）
        ↓ composer（城市合成管线：建筑工厂/气象映射/需求生成/分区/管网/利旧评分/校验）
data/composed/city/{city}/（空间产出 gpkg/meta.json）＋ forge（scenario_builder）→
data/derived/{scenario_id}/scenario.json（单文件自含场景定义，seed 锚文件）
        ↓ data/pipeline（天气加载 → 1R1C 需求生成 → k-medoids 典型日聚类 → ModelInput 装配，缓存于 cache/）
ModelInput（optimization/contracts 共享数据注入接口）
        ↓ investment LP / operation LP / MPC / pareto
runs/{run_id}/（investment_result.npz / operation_result.npz / pareto_front.json / analysis.json）
```

预处理要点：① 数据只经 composer 单向注入，禁止绕过 composer 直接查询 .db；② 气象本地 ERA5
parquet 为主路径（缺失时合成回退，须注明）；③ 投资 LP 用典型日切片（冬季 K 典型日 ×24h，可选
并入夏季充储代表时段——`include_summer_periods` 开启时 6-8 月窗口 k-medoids M=1，权重同归一化；
xian-001/virtual-small-001 已开启，典型日链 312h = 288h 冬 + 24h 夏，B3）；运行 LP 用全季时序
（~3648 h），切片在编排层完成；④ 单位口径：CNY（objective 已修复"万元"误读）、MW、tCO₂。

## 2. 输入数据集——场景定义 scenario.json（字段定义）

单文件自含 JSON，Pydantic 模型定义于 `contracts/scenario.py`（字段与校验的权威源）。顶层段：

| 段 | 字段（节选） | 定义 |
|---|---|---|
| `meta` | `id` / `name` / `description` / `tags` / `created` | 场景标识（文件名须与 id 一致）；tags 标记气候区（`寒冷`/`夏热冬冷`）与场景身份 |
| `temporal` | `heating_season` / `timesteps` / `cluster_k` / `random_seed` | 供暖季起止（xian 11-01~03-31、南方 12-01~02-28）；典型日数 K=12；可复现种子 |
| `weather` | `station_id` / `lat` / `lon` / `year` | 气象站与气象年份（ERA5 parquet 检索键） |
| `demand` | `demand_source` / `archetype_mix` / `southern_setback` | 需求源（PhysicsDemandSource 1R1C）；六类建筑原型混合；南方间歇供暖开关（**已接线 B5，2026-08-08**——wuhan-001/chengdu-001 `comfort.southern_setback: true`，夜间 22:00–06:00 设定点下调 3°C，只改需求生成侧、C7 不变；wuhan 实测节能 10.78%） |
| `siting` | `per_zone_siting` / `solar_max_mw` / `waste_heat_max_mw` | 每区可选技术集合与容量上限（C10 消费） |
| `technologies.sources[]` | `source_id` / `name` / `grade` / `source_type` / `efficiency` / `ramp_rate_pct_per_h` / `min_load_pct` / `max_load_mw` / `fuel_type` / `capex_CNY_per_MW` / `opex_fixed_CNY_per_kW_year` / `emission_factor` / `fuel_cost` / `lifetime_years` / `biomass_annual_mwh` / `intermittent` | 热源参数：品位（high/medium/low，C14 消费）、类型（existing/new/must_run）、效率/爬坡/最低负荷/容量、燃料与排放因子、CAPEX/OPEX/寿命、生物质年总量上限、间歇源标志（风电逐时可用度） |
| `technologies.storage[]` | `storage_id` / `storage_type` / `capacity_MWh` / `rte` / `self_discharge_rate_per_h` / `c_rate` / `capex_CNY_per_kWh` / `lifetime_years` | 储热：类型（water_tank/pit_storage/…）、容量上限、往返效率、自放热、功率倍率、造价、寿命（S6 容量决策消费） |
| `network` | `zones[]`（id/archetype_mix/floor_area_m2） / `pipes[]`（from_zone/to_zone/`diameter_mm`/`length_m`/`is_existing`/`delta_p_pa`） / `supply_temp_C` / `return_temp_C` / `emission_type` / `heating_curve` | 分区与管段（**管段是显式决策对象**：q± 按此索引 P）；供回温制度；末端类型（radiator/floor_heating/fan_coil） |
| `legacy_network` | `supply_temp_C` / `existing_pipe_capacity` / `per_zone_remaining_capacity_mw` / `reuse_scoring` | 既有管网（改造场景）：供温折算（C16）、剩余输送能力（C17）、利旧评分；南方场景为空 |
| `substations[]` | `zone_id` / `capacity_MW` / `delta_T_ratio` / `loss_fraction` | 换热站容量与热损（C18） |
| `optimization` | `solver` / `timeout_s` / `carbon_price` / `emission_objective` / `peak_capacity_margin` / `include_summer_periods` / `absorption_cop` / `cooling_setpoint_c` / `existing_first` | 求解器（ipm/simplex）、超时、碳价（80 CNY/t）、排放目标、峰值裕度（1.05）；**B3 夏季充储**：夏季代表时段开关 + 溴化锂吸收制冷 COP（默认 1.0）+ 供冷设定点（默认 26 °C，供冷负荷 = 1R1C 冷却负荷 / COP 折算热网侧热需求）；**B2 do-nothing 基线**：`existing_first`（既有源保留下限 + 禁新建储热，最小补缺口径） |
| `economic` | `discount_rate` / `fuel_prices` / `electricity_price_profile` / `capex_CRF` | 折现率 0.05、燃料价（天然气 356、煤 138 CNY/MWh）、电价（TOU 452↔904）、年化系数 |

## 3. 输入数据集——时序数据（weather / demand / ModelInput）

| 产物 | 文件 | 字段（节选） | 说明 |
|---|---|---|---|
| 气象 | `data/external/weather/{station}_2024.parquet` | `temperature_2m` / `surface_solar_radiation_downwards` / `wind_speed_10m` / `timestamp` | ERA5 逐时（8784 h）；`WeatherData` 含供暖季切片与温度驱动需求计算 |
| 需求 | cache `demand.npz`（dict of arrays） | `demand` [T, Z] / `solar_irradiance` [T] / `electricity_price` [T] | 1R1C 逐时分区需求（MW），与气象同源；投资层按典型日切片；**B3 夏季模式**：`cooling_load()` 恢复截断的负向供冷信号（围护/通风传入热 + 太阳 + 内热增益），供冷负荷 / COP 折算热网侧热需求，占用调度反向（B5 setback 夜间降设定点 → 需求侧节能 10.78%） |
| 聚类 | cache `clusters_k{n}.json` | `medoid_days` / `weights` / `assignments` | k-medoids 结果；权重 × 24 h × 季节天数 = 运行成本缩放；**B3 开启夏季代表时段**（M=1）时权重分母 = 供暖季 + 夏季窗口（同归一化），全年 TOU 按典型日实际小时取价 |
| **ModelInput** | cache `model_input.npz`（dataclass `contracts/model_input.py`） | `demand` [T,Z] / `solar_irradiance` [T] / `electricity_price` [T] / `zone_ids` / `source_ids` / `storage_ids` / `timesteps` / `cluster_weights` / `demand_high_grade`、`demand_low_grade` [T,Z]（C14 注入）/ `existing_pipe_capacity` [Z] / `peak_demand_mw` [Z] / `wind_capacity_factor` [T] | 优化层的唯一数据注入接口（D30）；四参装配：`assemble_model_input(config, weather, demand_dict, cluster_result)` |

## 4. 输出数据集——求解结果（字段定义）

| 产物 | 文件 | 字段（节选） | 说明 |
|---|---|---|---|
| 投资 LP | runs `investment_result.npz` / API `OptimizeResult` | `objective` [CNY]（年化总成本）/ `capex_source_CNY` / `capex_pipe_CNY` / `capex_storage_CNY` / `capex_CNY` / `opex_annual_CNY` / `pipe_capex_CNY`（管径 CAPEX 单列）/ `pump_cost_CNY`（泵耗单列）/ `x_new`（容量解）/ `x_soc` / `is_local_optimum` / `status` / `solver_time_s` | S10 财务字段（CRF 反算年化，构造性恒等 residual=0.0）；SLP 定径本地最优标注 |
| 运行 LP | runs `operation_result.npz` / API `OperationResult` | `objective`（纯运行成本）/ `x_out` / `energy_flow`（源/管段/储/需求分节 + 三类损失 + totals + `conservation`） | 全季校核；能流守恒公式 Σ源 = Σ需求送达 + Σ管损 + Σ换热站损 + Σ储净充 |
| Pareto | runs `pareto_front.json` / API `ParetoResult` | `[{cost, emission, capacities, source_mix, renewable_share, pipe_capex_CNY, pump_cost_CNY}]` | ε-约束前沿（7–20 点），每点附装机清单 |
| 财务 | API `/analysis/financials` / `financials` 段 | `npv_30y` / `irr` / `payback_period` / `discounted_payback_period` / `capex_total` / `opex_annual` | 改造增量 vs 新建全量自动选口径（`{city}-legacy-001` 兄弟场景解析） |
| 评价 | `data/derived/{id}/evaluation_{id}.json` | `[{metric, value, criterion: {level, passed, reason}}]` | L1–L6 六层判据（87 条，virtual-small 实测） |
| 校验 | API `/validate` | `indoor_temps` / `oversupplyCheck`（`oversupply_hours` / `undersupply_hours` / `in_band_ratio` / `max_overshoot_c` / `max_undershoot_c`） | 2R1C 闭环室温与舒适度（`random_seed` 参数化，B4 跨 seed 口径验证——默认 seed=42 可复现） |
| 水力 | API `/hydraulic` | `flows_mw` [按管段 P] / `velocity` / `pressure_drop_pa` / `pump_power` / 逐管红绿 | LP 一次到位 + Hardy-Cross 一次后验 |
| 能流图 | API `/operation` `energy_flow` + frontend Sankey | `totals` / `conservation.balanced` / `pipes[{plusMwh, minusMwh, lossMwh, pumpElecMwh}]` | 系统能流图数据（S11） |

## 5. 可复现性说明

- 场景：`forge/scenario_builder` 重建 + `regenerate_scenarios_s2.py` 校验（zones/pipes 一致性断言）。
- 求解：`scripts/` 各 spec 脚本 + sbatch 批量（SLURM 数组作业断点续跑，结果 JSON 落盘即跳过）。
- 随机性：闭环引擎 `random_seed=42` 固定（同请求双跑逐位一致）；`/validate` 的 random_seed 可参数化
  （B4 跨 seed 口径）；气象随机游走未播种样本不可复现（S5 警示，引用时注明 seed）。
- 基线/口径验证脚本：`scripts/b2_legacy_baseline_verify.py`（do-nothing 增量口径，IRR 15.83%）、
  `scripts/b3_summer_periods_verify.py`（夏季充储判据，诊断性失败 17.9%）、`scripts/b1_wuhan48_retest.py`
  （wuhan 48h 闭环）——结果 JSON 落盘 `data/derived/`。
- 数据库：`scripts/build-db-xauat.py` / `build-db-cnki.py`（`--verify` 校验模式），原始数据在
  `data/raw/`；口径选用表见 `ref/survey/cnki-database/COMPOSER-FIELDS-TO-USE.md`。
