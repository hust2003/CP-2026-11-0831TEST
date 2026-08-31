# 竞赛差异化增强包——实现计划

## Context

胡景童演讲对标分析已完成，5 个剩余缺口需要实现。设计 spec 已写入 `docs/superpowers/specs/2026-07-30-competition-differentiation-design.md`。本计划将设计转化为可执行的 9 个步骤，每步独立可验证。

**原则**：每步产出可独立测试，不依赖后续步骤；每步 commit 独立。

---

## Step 1: Scenario Layer — Config 扩展

**目标**：在 `contracts/scenario.py` 中添加城市场景分类、存量管网、热定价模型。

**修改文件**：
- `contracts/scenario.py` — 新增 `CityType`、`LegacyPipeDef`、`LegacyNetworkConfig`、`PricingModel`，扩展 `ScenarioModel`
- `contracts/model_input.py` — 新增 `existing_pipe_capacity` 可选数组

**验证**：
```bash
uv run python -c "from contracts import CityType, PricingModel; print(CityType.NORTHERN_LARGE)"
```

**Commit**：`feat(contracts): add CityType, LegacyNetworkConfig, PricingModel`

---

## Step 2: Optimization Layer — 城市场景约束

**目标**：根据 `city_type` 限制可用热源组合。

**新建文件**：
- `thermanexus/optimization/constraints/_city_mode.py`

**修改文件**：
- `thermanexus/optimization/constraints/__init__.py` — 注册到 `INVESTMENT_CONSTRAINTS` 和 `OPERATION_CONSTRAINTS` 两个列表
- `thermanexus/optimization/_base_model.py` — 注入 `city_type` Param

**关键逻辑**：
- `northern_large`：must_run CHP 保留，分布式热源容量上界 = 总容量 × 30%
- `northern_small`：无 must_run，热泵容量下界 = 总容量 × 50%
- `southern_new`：全类型可用
- 必须注册到两个约束列表：投资 LP 决定容量（x_new 受 city_type 限制），运行 LP 决定调度（x_out 受 city_type 限制）

**新建测试**：`tests/test_constraints/test_city_mode.py`

**验证**：
```bash
uv run pytest tests/test_constraints/test_city_mode.py -v
```

**Commit**：`feat(optimization): add city_mode constraint — scenario-based source gating`

---

## Step 3: Optimization Layer — 温度匹配约束

**目标**：低温热源接入高温管网时，有效出力按温度比例折算。

**新建文件**：
- `thermanexus/optimization/constraints/_legacy_temp.py`

**修改文件**：
- `thermanexus/optimization/constraints/__init__.py` — 注册（条件激活）
- `thermanexus/optimization/_base_model.py` — 注入 `_legacy_network` Param

**关键逻辑**：
- 当 `source_t_max[i] < legacy_network.supply_temp_C` 时
- 可用容量按温度比例折减：`x_out[t, i, z] ≤ cap[i, z] × (source_t_max / network_supply_temp)`
- 无新变量——仅一条容量上界约束

**新建测试**：`tests/test_constraints/test_legacy_temp.py`

**验证**：
```bash
uv run pytest tests/test_constraints/test_legacy_temp.py -v
```

**Commit**：`feat(optimization): add legacy_temp constraint — temperature derating for low-grade sources`

---

## Step 4: Optimization Layer — 管网输送约束

**目标**：新热源出力受限于既有管网剩余输送能力。

**新建文件**：
- `thermanexus/optimization/constraints/_legacy_network.py`

**修改文件**：
- `thermanexus/optimization/constraints/__init__.py` — 注册（条件激活）

**关键逻辑**：
- `sum(x_out[t, new_sources, z]) ≤ remaining_capacity[z]`
- `remaining_capacity = legacy_network.max_heat_transfer_MW - sum(existing_source_output)`

**新建测试**：`tests/test_constraints/test_legacy_network.py`

**验证**：
```bash
uv run pytest tests/test_constraints/test_legacy_network.py -v
```

**Commit**：`feat(optimization): add legacy_network constraint — pipe capacity limits for new sources`

---

## Step 5: Analysis Layer — 收入/利润分析

**目标**：纯函数计算不同定价模式下的收入、利润。

**新建文件**：
- `thermanexus/analysis/revenue.py`

**关键逻辑**：
- 输入：`SolveResult`（`objective`——注意不是 `total_cost`）+ `Config`（项目配置）+ `PricingModel`
- 建筑面积来源：`sum(z.building_archetypes[].total_floor_area_m2 for z in config.spatial.zones)`
- LP 总供热量从 `model_input`（`ModelInput.demand` 数组）或已求解模型的 `x_out` 变量提取
- 前提：LP 需以 cost objective 求解（emission objective 下 `objective` 值是碳排放成本）
- 输出：`ProfitReport`（收入、成本、利润、分项收入）
- 三种模式：`area`、`heat`、`two_part`

**新建测试**：`tests/test_analysis/test_revenue.py`

**验证**：
```bash
uv run pytest tests/test_analysis/test_revenue.py -v
```

**Commit**：`feat(analysis): add revenue/profit analysis for pricing models`

---

## Step 6: Analysis Layer — 能效诊断

**目标**：纯函数分析 LP 结果的约束违反、热源利用率、异常检测。

**新建文件**：
- `thermanexus/analysis/diagnostics.py`

**关键逻辑**：
- 从已求解 Pyomo model 读取 `x_out[t,i,z]`，对比 `x_capacity[i,z]` 计算各热源利用率
- 异常类型：`under_utilized`（<30%）、`over_utilized`（>95%）
- 注意：不依赖 `SolveResult.slack_report`——该字段仅在 LP infeasible 时有值，optimal 解时空
- 不包含 `constraint_violation` 诊断：需 solver 层暴露约束表达式 body 才能对比边界，当前不实现

**新建测试**：`tests/test_analysis/test_diagnostics.py`

**验证**：
```bash
uv run pytest tests/test_analysis/test_diagnostics.py -v
```

**Commit**：`feat(analysis): add dispatch diagnostics — violations, utilization, anomalies`

---

## Step 7: Analysis Layer — 三路线对比

**目标**：同一城市运行三种技术路线 LP，汇总 Pareto 对比。

**新建文件**：
- `thermanexus/analysis/route_compare.py`

**关键逻辑**：
- 三条路线的 LP 配置差异通过不同的约束激活列表实现：
  - `large_network`：激活全部约束（含 network, tree, high_grade, city_mode, legacy_temp, legacy_network）
  - `district`：激活除 tree 和 high_grade 外的约束（小区域无枝状二次网和 TCES）
  - `distributed`：仅激活基础约束 capacity, thermal_balance, ramp, supply_temp, comfort, siting, electric_balance（户级热泵，无管网）
- 每条路线分别以 cost 和 emission objective 求解两次，记录成本-排放坐标
- 串行求解——HiGHS 是 CPU-bound 进程内求解，asyncio.gather 不提供加速
- 输出 `RouteComparisonReport`（含 Pareto 前沿）

**新建测试**：`tests/test_analysis/test_route_compare.py`

**验证**：
```bash
uv run pytest tests/test_analysis/test_route_compare.py -v
```

**Commit**：`feat(analysis): add three-route comparison with Pareto front`

---

## Step 8: API Layer — compare + diagnostics 端点

**目标**：暴露三路线对比和能效诊断为 HTTP API。

**新建文件**：
- `thermanexus/api/routes/compare.py` — `POST /api/compare`（同步，无 async flag）
- `thermanexus/api/routes/diagnostics.py` — `POST /api/diagnostics`

**修改文件**：
- `thermanexus/api/schemas.py` — 新增 `CompareResponse`、`DiagnosticsResponse`
- `thermanexus/api/main.py` — 注册路由

**新建测试**：
- `tests/test_api/test_compare.py`
- `tests/test_api/test_diagnostics.py`

**验证**：
```bash
uv run pytest tests/test_api/test_compare.py tests/test_api/test_diagnostics.py -v
```

**Commit**：`feat(api): add /api/compare and /api/diagnostics endpoints`

---

## Step 9: 全量测试 + 集成验证

**目标**：确保所有新模块协同工作，无回归。

**验证步骤**：
```bash
# 全量测试
uv run pytest tests/ -x -q --cov=thermanexus --cov-report=term-missing

# 集成验证：西安场景端到端
uv run python -c "
from thermanexus.data.pipeline import run_scenario_pipeline
result = run_scenario_pipeline('default')
print('Pipeline OK:', result.model_input.validate_shapes())
"
```

**Commit**：`test: full integration verification for competition package`

---

## Verification Summary

| 步骤 | 验证命令 | 预期 |
|------|----------|------|
| Step 1 | import 检查 | 无报错 |
| Step 2 | `pytest test_city_mode.py` | 通过 |
| Step 3 | `pytest test_legacy_temp.py` | 通过 |
| Step 4 | `pytest test_legacy_network.py` | 通过 |
| Step 5 | `pytest test_revenue.py` | 通过 |
| Step 6 | `pytest test_diagnostics.py` | 通过 |
| Step 7 | `pytest test_route_compare.py` | 通过 |
| Step 8 | `pytest test_api/test_compare.py test_diagnostics.py` | 通过 |
| Step 9 | `pytest tests/ -x -q` | 全量通过 |

---

## 关键文件参考

- 设计 spec：`docs/superpowers/specs/2026-07-30-competition-differentiation-design.md`
- 约束工厂模式参考：`thermanexus/optimization/constraints/_cascade.py`（温度梯级利用）
- 分析层模式参考：`thermanexus/analysis/economics.py`（现有经济分析）
- API 路由模式参考：`thermanexus/api/routes/operation.py`（现有 LP 调用）
