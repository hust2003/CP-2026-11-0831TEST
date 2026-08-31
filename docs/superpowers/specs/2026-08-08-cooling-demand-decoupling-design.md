# 制冷需求生成解耦设计——cooling_demand 场景标志 + 全年需求生成（层 1）

> 日期：2026-08-08（brainstorming 定稿 + subagent 审查 approve-with-changes，F1-F7/R1-R4 修正已整合）
> 前置：B3 联动过供热诊断（2026-08-08）已排除 B3 标志——过供热根因是全季运行 LP infeasible + /validate 静默回退，与制冷需求无关；本设计将制冷需求从 `include_summer_periods` 解耦为独立需求侧能力。
> 参考：《供热工程》第六章（空气调节属季节性热负荷）、第七章（热电厂溴化锂机组夏季制冷为正当用途，能源分级利用率 85% 以上）。

## 1. 目标

层 1：**需求侧制冷能力独立于 B3 投资标志**——`cooling_demand` 场景标志开启时，全年需求生成包含非供暖季溴化锂吸收制冷折算的热网制冷需求；投资典型日链保持供热季不变；模型接入（层 2：运行 LP/闭环时间范围扩展）待 B3 诊断后续定。

- **正交**：`cooling_demand` 与 `include_summer_periods` 互不影响（B3 夏季代表时段逻辑保留）
- **零回归**：默认 false——现有 13 场景需求口径不变；`generate_demand_profiles` 签名不动
- **消费边界**：层 1 生成即可，制冷数据存于 `demand_dict`（全年），供层 2 消费；投资/运行/闭环现有时间范围不变

## 2. 架构与数据流

```
scripts/fetch_weather.py（改造，已完成 2026-08-08）
  产出供暖年连续序列 parquet：{station}_{start_year}_hy.parquet
  时间范围：{year}-11-01 → {year+1}-10-31（8760h）——供热季段（11-01→03-31，
  3624h）与制冷段（04-01→10-31，5136h）物理小时自洽，真实时间戳无重标 hack
  （F2 错位根因修复）。7 城已重拉（2024_hy）。

composer（新增全年气象物化步骤，架构决策 2026-08-08）
  输入：ERA5 供暖年 parquet（data/external/weather/{station}_2024_hy.parquet）
  处理：按城市映射 station → 提取供暖年序列
  输出：data/composed/city/{城市}/{城市}_weather_full.parquet（供暖年，含 timestamps）

contracts/scenario.py
  OptimizationConfig.cooling_demand: bool = False   ← 新字段（与 include_summer_periods 正交）

thermanexus/data/weather.py（消费改造）
  load_weather(full_year=True) 优先读 {station}_{year}_hy.parquet（供暖年序列）
    ——供热季切片（full_year=False）从同序列截取，无月-日重标 hack
  _slice_to_season：跨年窗口直接按真实 timestamps 截取（2024-11-01→2025-03-31）

thermanexus/data/demand.py
  generate_annual_demand(zones, T_out, I_solar, T_indoor, season_start, season_end,
                         timestamps, cooling_setpoint_c=26.0, absorption_cop=1.0,
                         southern_setback=False, setback_start_h=22, setback_end_h=6,
                         setback_delta_c=3.0, I_solar_ori=None)
  → dict[(t, zone_id)] 全年需求 [kW]
  输入供暖年序列：供热段 = 序列前段（供热季，索引 0..n_heat-1 与切片天然同序同源）；
  制冷段 = 序列后段（索引 n_heat..T-1）

thermanexus/data/pipeline.py::run_scenario_pipeline
  if config.optimization.cooling_demand:
      load_weather(full_year=True)                  ← 供暖年气象（读 _hy.parquet）
      demand_dict = generate_annual_demand(...)     ← 全年生成
  else:
      现有路径（供热季 weather + generate_demand_profiles）
  # 投资典型日切片（sliced_demand_dict）仍只取供热季 medoid 日——制冷数据存于 demand_dict 供层 2
```

### 2.1 制冷公式（审查 F1 修正：复用 cooling_load，不做 max(-net,0)）

**禁止** `max(-net_heat_demand, 0)` 形式：`net_heat_demand` 内部已把负向截断为 0（demand.py:289，建筑不能向管网反供），`-net ≤ 0` 恒成立 → 输出恒为 0，冷却信号在钳位时已丢失。

**正确实现**：直接复用 `Building1R1C.cooling_load()`（building.py:291-325，未钳位热平衡的对偶信号 `max(inflow + gain, 0)`，已有测试）：

```python
# 逐时（generate_annual_demand 内部，与现有 cooling_mode 路径 demand.py:314-320 同构）
demand_kw = bld.cooling_load(
    T_outdoor=float(T_out[t]),
    I_solar_W_per_m2=I_use,
    T_indoor_setpoint=t_in,          # cooling_setpoint_c
) / absorption_cop
if use_schedule:
    demand_kw *= _schedule_factor(ref.type, t % 24)   # 占用小时 ×sf（与供暖 (2−sf) 反向）
```

### 2.2 generate_annual_demand 语义

- **索引约定（审查 F2 定死——正确性级）**：**供热季 t = 季内相对索引 `0..n_heat-1`，非供暖季制冷时段追加于其后（`t ≥ n_heat`）**。理由：供暖季是跨年连续窗口（如 11-01→次年 03-31）——**供暖年序列（fetch_weather 产出，11-01→次年 10-31）内供热季是连续前段、制冷段是连续后段**：供热段索引 0..n_heat-1 与下游供热季切片（`t in range(len(weather.T_out))`）天然同序同源（同一物理小时），聚类/峰值/切片循环零改动成立。层 2 消费的索引↔时间戳映射：供热季段 = 序列前段 timestamps；制冷段 = 序列后段 timestamps——映射契约随 PipelineResult 扩展（层 2 范畴，本 spec 只定索引约定）。
- 逐 zone 计算：供热季 t → 供暖 1R1C（`T_indoor` 设定点，含 setback 语义）；非供暖季 t → 制冷（`cooling_setpoint_c` 设定点）→ `cooling_load / absorption_cop`（§2.1）
- 供热季判定：谓词提取到 `thermanexus/data/weather.py`（审查 F3：`_in_heating_season` 现居 pipeline.py:271 且 docstring 自称与 `weather._season_date_range` 同义——提取为 `weather.in_heating_season(ts, start, end)`，pipeline 与 demand 均从 weather.py 引用，避免 demand（叶子）import pipeline（编排者）的依赖倒置）
- 全年无供热/制冷重叠：供热季不产制冷、非供暖季不产供热
- 返回 dict 键 `(t, zone_id)` 与 `generate_demand_profiles` 同构——`assemble_model_input`/切片逻辑零改动
- **签名钉死**（审查 F5）：`use_schedule: bool = True`（与 pipeline 路径默认一致）；`setback` 参数沿用现有语义（供热季 setback 仅供暖曲线；**制冷设定点不减 setback**——夜间 23°C 反而增加夜冷是物理倒置，审查 F5 建议排除，实现时对制冷分支不应用 `setback_delta_c`）

### 2.3 pipeline 接线

第 4 步（现 505-516 行）分支：

```python
opt = getattr(config, "optimization", None)
if getattr(opt, "cooling_demand", False):
    with profiling.timed("pipeline.demand"):
        demand_dict = generate_annual_demand(
            zones=config.spatial.zones,
            T_out=weather_full.T_out,
            I_solar=weather_full.GHI,
            T_indoor=config.comfort.T_max,
            season_start=config.temporal.heating_season.start,
            season_end=config.temporal.heating_season.end,
            timestamps=weather_full.timestamps,
            cooling_setpoint_c=opt.cooling_setpoint_c,
            absorption_cop=opt.absorption_cop,
            southern_setback=config.comfort.southern_setback,
        )
else:
    ...现有 generate_demand_profiles 路径...
```

**气象加载**：cooling_demand=true 时 `load_weather(..., full_year=True)` 读**供暖年序列**（`{station}_{year}_hy.parquet`，8760h）——供热季段（前 3624h）与制冷段（后 5136h）同源自洽。后续步骤消费的 `weather` 保持供热季切片（聚类典型日、峰值计算、model_input_weather 均基于 `weather.T_out` 的季内索引）——供暖年气象仅用于 `generate_annual_demand` 输入。

### 2.4 峰值兜底语义（审查 F4 修正：索引定死后自动成立）

`peak_demand_mw`（4b 步，517-534）用 `demand_dict` 全季 max 作为供热峰值容量兜底（C1b）。§2.2 拼接索引约定下，`range(full_n_t)` 只覆盖供热季小时（索引 0..full_n_t-1 = 季内），制冷时段（t ≥ full_n_t）**不在循环范围内——峰值无污染，无需过滤**。供热峰值由 ΔT≈25°C 温差 + `(2-sf)` 放大驱动，制冷由增益 + `sf≤1` 折减 + COP≥1 折算，供热峰值大概率占优——但该数据判断不作设计依据，索引约定已保证正确性。

## 3. 测试

- `tests/test_demand.py` 追加：
  - `cooling_load / absorption_cop` 折算单测（复用 Building1R1C.cooling_load 已有测试；热天产出正制冷需求、冷天为 0）
  - `generate_annual_demand`：供热季产出正热需求、非供暖季产出制冷需求（构造合成 T_out 曲线——跨年窗口 11-01→03-31 覆盖两段不连续供热块）；全年无重叠（供热季制冷=0、非供暖季供热=0）；**索引约定单测**（供热季段 = 季内相对索引、制冷段追加其后、与现有 `t in range(len(weather.T_out))` 循环兼容）；返回键与 zones 对齐
  - 制冷分支不应用 setback（夜间设定点不减 `setback_delta_c`）
- `tests/test_pipeline.py` 或 `tests/test_data/` 追加：cooling_demand=true 场景（构造含 `cooling_demand: true` 的微型场景 JSON）跑 `run_scenario_pipeline`——demand_dict 覆盖全年（供热季段 + 制冷段）、投资切片仍供热季、`generate_demand_profiles` 路径不受影响
- `tests/test_weather.py`：`in_heating_season` 谓词迁移单测（闭区间语义保持）
- 回归：现有 `tests/test_data/`、`tests/test_building.py`、`tests/test_weather.py` 全绿（默认 false 零影响）

## 4. 版本与文档

- 版本 0.1.36 → **0.1.37**（pyproject.toml + uv.lock + frontend/package.json + package-lock 四处）
- `contracts/scenario.py` OptimizationConfig 增补 `cooling_demand` 字段（默认 False，docstring 说明与 include_summer_periods 正交语义）
- **TS 契约声明（审查 F6）**：cross-stack 规则要求 `frontend/types/scenario.ts` 与 Pydantic 同步——但 B3 的 existing_first/include_summer_periods/absorption_cop/cooling_setpoint_c **从未同步**（已核实缺失，scenario.ts:196-203）。本 spec 明确：**不新增 TS 同步义务**（沿用 B3 先例——前端 PUT 场景经 extra="ignore" 不丢字段，TS 类型不覆盖 optimization 扩展字段）；若后续统一 TS 契约时补全全部 optimization 字段（含 B3 组）另立任务
- `docs/demo/b3-summer-periods.md` 或新报告注记：制冷需求已解耦（层 1），B3 诊断结论（B3 标志排除、根因为 op LP infeasible + 静默回退）
- 场景 JSON：xian-001（54-zone）**暂不设** cooling_demand（等层 2 模型接入后统一启用）——本设计只交付能力

## 5. 验收标准

1. `pytest tests/test_demand.py tests/test_data/ tests/test_building.py tests/test_weather.py` 全绿（含新增单测）
2. 默认 false：现有 13 场景需求口径零变化（全量回归）
3. cooling_demand=true 微型场景：demand_dict 覆盖全年（供热季段 + 制冷段拼接索引）、投资切片仍供热季、峰值兜底无污染（§2.4 索引约定自动成立）
4. 版本 0.1.37 四处一致
5. 层 2 不在本 spec 范围（运行 LP/闭环时间范围扩展待 B3 诊断后续定）

## 6. 已知边界（本 spec 不含）

- 层 2：运行 LP/闭环时间范围扩展到非供暖季（含制冷需求的模型接入）——待 B3 诊断后续决策（op LP infeasibility 修复优先：`validate.py` 静默回退暴露 baseline 字段、C7 slack/C17+vel_cap 两阶段前提修复）
- B3 夏季代表时段逻辑（include_summer_periods）保留不动
- 溴化锂制冷"源侧"模型（热源夏季供冷出力）不在本设计——层 2 范畴
- 两标志同开（cooling_demand + include_summer_periods）的叠加语义：B3 夏季代表时段走 `_extend_with_summer_periods` 内部制冷逻辑（不传 southern_setback），年生成走 `generate_annual_demand`——数值可能略有差异，属预期（正交语义，非 bug；实现时测试记录实际差异，不强行统一）
