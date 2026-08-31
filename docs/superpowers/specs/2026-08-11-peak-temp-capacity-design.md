# 投资容量温度分级兜底设计——极端冷日可行源容量下限（I-1 根因治本）

> 前置：op 全季 infeasible 根因已确诊（`data/derived/op_infeasible_root_cause.json`，
> 2026-08-11 诊断链）——**非管径**（管径兜底已完成，spec 2026-08-11-pipe-peak-flow
> floor）而是**源温度分级容量缺口**：
>
> 1. 投资典型日（K5 medoid 日）T_out 温和（10.4~−2.5°C）→ 所需供水温度
>    t_req 47.8~71.8°C → biomass（medium 75°C）/electric_boiler（low 55°C）
>    典型日全部可行 → 投资 LP 按成本选低温源（biomass 10,380 MW + electric
>    21,394 MW）。
> 2. C1b 只保证**总量** `Σ_i x_cap ≥ peak_demand_mw × margin`（87,475 ≥
>    83,309×1.05 精确满足）——**不按温度分级**。
> 3. op 全季极端冷日（t=1976，T_out −8.4°C）→ t_req=**82.7°C** →
>    supply_temp（C6）禁 biomass/electric_boiler（75/55 < 82.7）。
> 4. 有效容量 = coal_chp 20,159 + gas_boiler 35,542 = **55,701 MW < 峰值
>    83,309**（缺口 27,608）→ 节点平衡（C2）infeasible。
>
> 旁证自洽：168h 温和窗口 optimal（低温源可行）、wuhan 温和气候 optimal、
> 删除 supply_temp 组件后从快速 infeasible 变 timeout、ipm/simplex 双方法
> 一致（非数值误判）。本设计 = 投资侧治本（C1b 温度分级镜像），与既有
> C1b 高温级分支（`peak_demand_high_mw`，仅 20% 需求）互补不冲突。

## 1. 背景与缺口

- **缺口**：投资 LP 容量决策只按典型日温度可行性（C6 feasible 矩阵按典型日
  timesteps 烘焙）+ 总量 C1b——**极端冷日温度分级下可行源容量无下限保证**。
  低温源（medium/low 级）在典型日可行、极端冷日不可行 → 极端日有效容量
  不足 → op 全季 C2 infeasible。
- **先例**：C1b `_peak_demand.py` 已对**总量**做全季峰值兜底（
  `Σ x_cap ≥ peak_demand_mw × margin`）与**高温级**做分级兜底（
  `Σ_{high_grade} x_cap ≥ peak_demand_high_mw × margin`）——本设计是
  **按温度可行性（t_req 阈值）的容量兜底**：极端冷日（t_req 最大日）可行的
  源容量 ≥ 全季峰值需求 × margin。
- **范围**：投资侧容量约束（新参数注入 + 新约束工厂）；op 侧零改动
  （C6 supply_temp 已正确）。

## 2. 设计

### 2.1 机制与数据流

```
投资 LP 新增容量约束（与 C1b 同模式，参数注入才激活）：
    Σ_{i ∈ I: t_max[i] ≥ t_req_peak} x_cap[i, z] ≥ peak_demand_mw[z] × margin   ∀z

- t_req_peak = 全季最冷日（max_t t_req(t)）所需供水温度 [°C]
    t_req(t) = HeatingCurve.t_supply(T_out[t])（与 C6 feasible 同口径）
  ——用最冷日而非峰值日：极端日可行源集最小（保守方向）；峰值日
  （max 总需求日）与最冷日不同日（54-zone：峰值 1972 / 最冷 1976），
  需求侧仍用全季逐区峰值（与现有 C1b 同口径）。
- feasible_peak[i] = 1 if source_t_max[i] ≥ t_req_peak else 0
  按源（非按 zone）——源 t_max 与 zone 无关（derating 忽略，见 §2.1b）。
- margin 复用现有 peak_capacity_margin（默认 1.05）。
```

### 2.1b 设计决策（审查修正已并入）

- **数据注入形式：`t_req_peak: float | None`（非预计算掩码）**——pipeline
  只算最冷日所需供水温度（HeatingCurve 口径，与 C6 一致），工厂内从已构建
  的 `m.source_t_max` 计算每源可行掩码。避免 data/ 复制 `_source_grade`
  分级逻辑（data/ 禁止 import optimization/，R7；复制即漂移）。
- **激活契约：direct-read + `add_investment_variables` 重建**——工厂
  dispatch 时 `model_input.t_req_peak` 非 None 即激活，约束引用
  `_capacity_var`（x_new if present else x_capacity）；`add_investment_variables`
  增重建段（mirror `_invest_peak_rule`，investment.py:303-319）——否则
  dispatch 时 x_capacity 默认 1e9 → 约束平凡满足 → **静默惰性陷阱**
  （CLAUDE.md 已知 x_new 陷阱）。重建后 x_new 生效。
- **幻影容量排除（审查 F）**：容量求和排除 `_cooling_gated_sources`
  （mirror `_invest_peak_rule`）——absorption_chiller 等制冷门控源在
  供热季不可运行，计入会让 LP 用幻影容量买温度下限（0.1.41 已知 bug
  同类）。
- **derating 忽略（v1）**：54-zone `heat_source_sites` 空 → 全部 zone 为
  源 zone → Dijkstra 距离 0 → `zone_temp_derating_C[z]=0` 结构性惰性。
  per-zone 掩码为已知扩展点（未来场景源本地化时启用）。
- **约束激活条件**：`model_input.t_req_peak` 非 None（默认 None 向后兼容）。
- **空可行集诊断**：若 `t_req_peak > max_i t_max`（可行集空）→ 投资 LP
  infeasible 属正确行为，但工厂需 emit 明确诊断（t_req_peak vs 逐源
  t_max）而非裸 infeasible。

- **derating 忽略**（第一版）：`supply_temp_zone_derating`（C13）使远端
  zone 有效 t_req 更高（t_req + derating[z]）→ 严格约束需 per-zone 可行
  掩码 `feasible_peak[i, z]`。第一版按**最冷日全局 t_req**（无 derating）——
  对 derating 大的场景保守性不足。若 54-zone 验收仍 infeasible（derating
  生效），升级为 per-zone 掩码（数据源已可扩展）。**spec 明示：per-zone
  为已知扩展点，验收门槛以 op 全季 optimal 为准**。
- **约束激活条件**：参数注入才激活（与 C1b 同模式）——`peak_demand_mw`
  非 None 时 C1b 激活；本约束以 `feasible_peak`（或等价参数）非 None 为
  激活条件。无注入（旧调用/测试）→ no-op，向后兼容。
- **源类型过滤语义**：可行源集 = `source_t_max[i] ≥ t_req_peak`。
  `source_t_max` 已由 `_base_model.py:307` 按 `_source_grade` 计算
  （grade_temp_map：high 120 / medium 75 / low 55）——约束工厂直接读
  `model.source_t_max`（构建期已存在），无需重复计算。
- **与高温级分支（C1b）关系**：`peak_demand_high_mw` 保证高温级 ≥ 20%
  需求；本约束保证极端日可行源 ≥ 100% 需求。54-zone 极端日 t_req=82.7 →
  可行源 = high 级（coal/gas）→ 本约束实际要求 high 级容量 ≥ 全季峰值
  （比 high-grade 分支强 5×）。**两约束并存**（各自独立注入），不冲突。

### 2.2 实现位置

- **数据装配**（thermanexus/data/pipeline.py `run_scenario_pipeline`）：
  C1b `peak_demand_mw` 计算段之后，补算 `t_req_peak`（全季最冷日所需
  供水温度，float）→ 注入 ModelInput 新字段 `t_req_peak: float | None`。
  - 全季最冷日从 weather.T_out 全量计算（与 peak_demand_mw 同源）；
    `HeatingCurve.resolve(config.network_params).t_supply(T_out.min())`，
    contracts 是依赖叶（无循环 import）。
- **契约**（contracts/model_input.py）：`ModelInput` 增
  `t_req_peak: float | None = None`（默认 None 向后兼容）。**`slice_time`
  用显式 ModelInput(...) 构造器（contracts/model_input.py:240-288）——
  必须显式透传该字段**（否则静默丢 None → 约束 no-op 回归；测试覆盖）。
- **约束工厂**（thermanexus/optimization/constraints/）：新
  `_peak_temp_capacity.py`，注册名 `peak_temp_capacity`，进
  INVESTMENT_CONSTRAINTS（`_registry.py`）：
  ```
  @register("peak_temp_capacity")
  def add_peak_temp_capacity(model, config, model_input):
      t_peak = model_input.t_req_peak
      if t_peak is None: return                      # 未注入 no-op
      if not hasattr(model, "x_capacity"): return    # 防御
      feasible = {i: model.source_t_max[i] >= t_peak for i in model.I}
      gated = getattr(model, "_cooling_gated_sources", set())
      # Σ_{i: feasible and not gated} _capacity_var[i,z]
      #   ≥ peak_demand_mw[z] × margin   ∀z     （margin 复用 peak_capacity_margin）
  ```
  约束引用 `_capacity_var`（x_new if present else x_capacity）——
  `add_investment_variables` 增重建段（mirror `_invest_peak_rule`，
  investment.py:303-319：delete 旧约束 → 对 x_new 重建；含
  `_cooling_gated_sources` 排除）。
- **solver/investment**：`solve_investment` 无需改动（约束在
  build_investment_model 内随 INVESTMENT_CONSTRAINTS 激活 + 重建段生效）。
- **调用点**：无需迁移（经 build_investment_model 自动生效——planning/
  scripts 均已走 solve_investment；直接 build 的筛选脚本也自动获得
  该约束——口径统一）。

### 2.3 测试

- 工厂单测（tests/test_constraints/test_peak_temp_capacity.py）：
  - t_req_peak 注入（如 82.7）→ 绑定（高温源容量 ≥ peak×margin；低温源
    容量不计入）；
  - 未注入（None）→ no-op（向后兼容）；
  - `_cooling_gated_sources` 排除（absorption_chiller 不计入）；
  - 经 `add_investment_variables` 重建后 x_new 绑定（非 1e9 惰性）；
  - 空可行集（t_req_peak > 全部源 t_max）→ 诊断信息而非裸 infeasible。
- 装配测试（tests/test_pipeline.py）：`t_req_peak` 非 None（全季场景）、
  `slice_time` 透传该字段（24h 切片保留）——对照 HeatingCurve 手算
  （xian-54-001 预期 ≈82.7）。
- 集成测试（tests/test_solve_investment.py 或新）：温度缺口场景（low 级
  源大容量 + 极端 T_out）→ 投资解高温源容量 ≥ 峰值×margin。
- 回归：全量 pytest。

## 3. 验收

1. **主门槛**：54-zone K5 op 全季 **optimal**（job 3739 infeasible →
   修复后可行）；投资 objective 变化（coal/gas 增、biomass/electric 减）。
2. **回归**：13-zone K12 op 全季、wuhan 全季保持 optimal；全量测试通过。
3. **数字**：投资 objective（374.06 亿→新）、IRR（16.91%→新，b2 重跑）、
   S9 组合（35/42→新）——报告注记演进。
4. **性能**：54-zone K5 投资 ≤1000s（新增约束为纯参数约束，增量可忽略）。
5. **derating 升级触发条件**：54-zone `heat_source_sites` 空 → derating
   结构性为 0（不可触发）；若未来场景源本地化（derating 生效）后主门槛
   infeasible 且 slack 指向 supply_temp 相关约束 → 升级 per-zone 可行掩码
   （§2.1b 扩展点）。

### §3 实测回填（2026-08-12，job 3755/3756/3757）

1. **主门槛 ✅**：54-zone K5 op 全季 **optimal**（249.8 亿，3,855 s，舒适
   违规 0）；投资 **380.42 亿**（506 s ≤1000s 预算），capacities 收敛为
   2 源（coal_chp+gas_boiler，dispatch 64.5/35.5%）——biomass/electric
   被温度分级挤出（spec 预期行为）。
2. **回归 ✅**：13-zone K12 投资 494.51 亿 → op 全季 optimal（350.15 亿，
   275 s）；wuhan 全季 optimal（3.34 亿，1,197 s，舒适违规 0）。
3. **数字演进**：54-zone 投资 374.06（管径兜底后）→ 380.42 亿（+温度
   分级）；13-zone 483.61 → 494.51 亿；wuhan 3.43 → 3.34 亿——report.md
   注记④ 已记录（旧口径保留）。
4. **性能 ✅**：投资 506 s（含 ①②③ 三步）——温度约束为参数级增量。
5. **derating 未触发**（结构性 0，符合 §2.1b 预期）；空可行集诊断属性
   （`_peak_temp_capacity_diag`）已挂载，诊断层消费待接入（TempT5 注记）。

## 4. 风险

- **投资数字全面变化**（容量结构重组：低温源→高温源）→ 报告/文档多处
  更新（注记演进，保留旧口径历史值）。
- **derating 忽略的保守性**：54-zone derating 结构性为 0（无本地化源）；
  未来场景源本地化时按 §2.1b 升级。
- **源 t_max 参数敏感**：grade_temp_map（high/medium/low 温度值）与
  `_source_grade` 命名推断决定可行集——biomass 默认 medium（75°C）是
  54-zone 缺口主因；若场景配置覆盖 grade → 可行集变化（约束随参数正确
  反映）。
- **空可行集**：`t_req_peak > max_i t_max`（如 >120°C）→ 投资 LP
  infeasible（正确行为）——工厂 emit 明确诊断（t_req_peak vs 逐源
  t_max）避免裸 infeasible。54-zone 不可达（82.7 < 120；radiator 曲线
  T_out ≤ −15°C 时 t_req 钳位 95°C）。
