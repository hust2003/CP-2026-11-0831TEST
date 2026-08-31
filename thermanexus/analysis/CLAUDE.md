# CLAUDE.md — thermanexus/analysis/

后处理指标包——纯函数，零 Pyomo 依赖。本文件是 agent 开发 analysis/ 模块时的唯一上下文入口。

## 依赖规则

```
analysis/ 只依赖:
  - contracts/       (Pydantic models——从 SolveResult 提数据 + Config 取经济参数)
  - NumPy            (数值计算)
  - scipy            (stats——quality.py 耦合强度)
  - 标准库

analysis/ 禁止导入:
  - physics/         (纯后处理——物理参数从 contracts 读取，不调 physics API)
  - optimization/    (R8: 不持有 Pyomo model 引用——函数签名接受 SolveResult dict/dataclass)
  - forge/           (R13: 诊断功能已归入 forge/diagnostics.py；hydraulic_checker 已迁入 forge/)
  - control/、api/、frontend/
```

> **已迁出（8/4 P1 审查修复）**：`reuse.py`（利旧评分）与 `route_compare.py`
> （三路线对比）已迁往 `optimization/`——二者消费 LP 模型/求解器，违反本包
> 零 Pyomo 规则。本包现无任何例外。

## 外部依赖清单

| 导入符号 | 来源模块 | 用途 |
|---------|---------|------|
| `Config` | `contracts` | 顶层配置——economics.py 读取经济参数, exergy.py 读取品位定义 |
| `EconomicParams` | `contracts` | 经济参数——LCOH 计算、碳价 |
| `ComfortConfig` | `contracts` | 室内温度界限——quality.py |
| `numpy.ndarray` | `numpy` | 数值数组——所有模块 |
| `scipy.stats` | `scipy` | 统计检验——quality.py (coupling_strength) |

## 模块职责与实现状态

| 模块 | 职责 | 行数 | 状态 |
|------|------|------|------|
| `building_load_validation.py` | 跨源负荷校验——qf 静态设计 vs 1R1C 物理需求（zone/type 对比 + 城市汇总 + markdown 渲染） | ~150 | ✅ T4（7 tests） |
| `commissioning.py` | 初调节方法（教材§12）——比例/补偿/回水温度/模拟分析四种调节法 | ~480 | ✅ P1 |
| `decision.py` | Pareto 膝点——最大边际成本-排放比 | 91 | ✅ 完成（9 tests） |
| `economics.py` | LCOH + 成本分解（CAPEX/燃料/电力/碳）+ LMP 分解 | ~80 | ✅ Sprint 2 |
| `emissions.py` | 总排放 + 排放强度 | ~30 | ✅ Sprint 2 |
| `metrics.py` | capacity_factor + renewable_penetration + storage_utilization | ~60 | ✅ Sprint 2 |
| `quality.py` | 舒适度 + 温度波动 + 超调 + 耦合强度诊断 | ~150 | ✅ Sprint 4–6 |
| `exergy.py` | 㶲效率按品位/技术/时段 + 储热品位-时间分析 | ~230 | ✅ Sprint 4–5 |
| `sensitivity.py` | 参数扫描——`parametric_sweep(param_name, values, solve_fn)` | ~40 | ✅ Sprint 5 |
| `explain.py` | dual → 工程语言解释——binding constraint 的自然语言描述 | ~100 | ✅ Sprint 5 |
| `capture.py` | MAC 曲线 + 热回收三分量分解 + 盈亏平衡碳价 | ~120 | ✅ Sprint 5 |
| `duration.py` | 全季负荷持续曲线（LDC）——聚合全区、降序排列、峰值/能量/CDF | ~85 | ✅ WP-5 |
| `heat_load_duration.py` | 无因次热负荷延续时间图（教材§6 式6-12~6-21）——β₀/μ/b 参数 + Q̄(N) 曲线 | ~130 | ✅ P1 |
| `matching.py` | 源荷匹配矩阵——按需求分位归类（flat/nested 两种 dispatch 形状） | ~170 | ✅ WP-5 |
| `supply_gap.py` | 过供热/欠供热 MWh 指标 + 欠供热峰值缺口 | ~84 | ✅ WP-5 |

## 公开接口

| 导出符号 | 来源模块 | 消费方 |
|---------|---------|--------|
| `knee_point(points) → int` | `thermanexus.analysis.decision` | api/, frontend/ |
| `CostBreakdown` (dataclass) | `thermanexus.analysis.economics` | api/, frontend/ |
| `levelized_cost_of_heat(result, config) → float` | `thermanexus.analysis.economics` | api/, scripts/ |
| `cost_breakdown(result, config) → CostBreakdown` | `thermanexus.analysis.economics` | api/, frontend/ |
| `total_emissions(result, config) → float` | `thermanexus.analysis.emissions` | api/ |
| `emission_intensity(result, config) → float` | `thermanexus.analysis.emissions` | api/ |
| `capacity_factor(dispatch, capacities) → dict[str, float]` | `thermanexus.analysis.metrics` | api/ |
| `renewable_penetration(dispatch, config) → float` | `thermanexus.analysis.metrics` | api/ |
| `storage_utilization(soc_trajectory) → dict[str, float]` | `thermanexus.analysis.metrics` | api/ |
| `comfort_satisfaction_hours(T_indoor, bounds) → float` | `thermanexus.analysis.quality` | api/ |
| `temperature_volatility(T_indoor) → float` | `thermanexus.analysis.quality` | api/ |
| `overshoot_frequency(T_indoor, upper_bound) → int` | `thermanexus.analysis.quality` | api/ |
| `coupling_strength(lambda_grade, electricity_price) → dict` | `thermanexus.analysis.quality` | api/ |
| `exergy_efficiency_by_grade(result, config) → dict` | `thermanexus.analysis.exergy` | api/ |
| `exergy_efficiency_by_tech(result, config) → dict` | `thermanexus.analysis.exergy` | api/ |
| `exergy_efficiency_by_period(result, config) → dict` | `thermanexus.analysis.exergy` | api/ |
| `GradeTimeMatrix` (dataclass) | `thermanexus.analysis.exergy` | api/ |
| `grade_time_map(dispatch) → GradeTimeMatrix` | `thermanexus.analysis.exergy` | api/ |
| `tces_charging_penalty(dispatch_tces, dispatch_ptes) → dict` | `thermanexus.analysis.exergy` | api/ |
| `high_grade_utilization(dispatch, high_grade_ids) → float` | `thermanexus.analysis.exergy` | api/ |
| `parametric_sweep(param_name, values, config, solve_fn) → list[dict]` | `thermanexus.analysis.sensitivity` | api/, scripts/ |
| `explain_binding_constraints(result, config) → list[str]` | `thermanexus.analysis.explain` | api/ |
| `MACCurve` (dataclass) | `thermanexus.analysis.capture` | api/ |
| `marginal_abatement_cost(pareto_results) → MACCurve` | `thermanexus.analysis.capture` | api/ |
| `heat_recovery_contribution(results_with, results_without) → dict` | `thermanexus.analysis.capture` | api/ |
| `carbon_break_even(capture_results, economic_params) → float` | `thermanexus.analysis.capture` | api/ |
| `load_duration_curve(demand) → dict` | `thermanexus.analysis.duration` | api/, frontend/ |
| `dimensionless_heat_load_curve(t_w_prime, t_pj, t_n, N_zh, n_points) → DimensionlessCurveResult` | `thermanexus.analysis.heat_load_duration` | api/, frontend/ |
| `source_load_matching(dispatch, demand, source_ids, zone_ids, load_quantiles) → dict` | `thermanexus.analysis.matching` | api/, frontend/ |
| `over_under_supply_mwh(hourly_supply, hourly_demand) → dict` | `thermanexus.analysis.supply_gap` | api/, frontend/ |
| `proportional_adjustment(tree, target_flows) → CommissioningResult` | `thermanexus.analysis.commissioning` | api/ |
| `compensation_adjustment(tree, target_flows, base_valve) → CommissioningResult` | `thermanexus.analysis.commissioning` | api/ |
| `return_temp_adjustment(tree, target_return_temp) → CommissioningResult` | `thermanexus.analysis.commissioning` | api/ |
| `simulation_analysis(tree, node_eqs, loop_eqs) → CommissioningResult` | `thermanexus.analysis.commissioning` | api/ |

## 上下文引用

- 全局约定 → [CLAUDE.md](../../CLAUDE.md)
- contracts → [contracts/CLAUDE.md](../../contracts/CLAUDE.md)
- forge → [thermanexus/forge/CLAUDE.md](../forge/CLAUDE.md)
