# CLAUDE.md — thermanexus/optimization/

连续优化引擎（LP + SOS2）——投资 LP、运行 LP、MPC 共享约束工厂与模型基类。本文件是 agent 开发 optimization/ 模块时的唯一上下文入口。

## 依赖规则

```
optimization/ 只依赖:
  - contracts/       (Pydantic models + ModelInput dataclass)
  - physics/         (仅调 public API: 类的构造 + 物理属性方法)
  - Pyomo + HiGHS    (建模 + 求解)
  - NumPy            (ModelInput 内的数值数组)

optimization/ 禁止导入:
  - data/            (R7: 数据通过 ModelInput 注入)
  - forge/           (R12: LP 消费的场景 JSON 来源无关)
  - control/         (单向依赖: control/ → optimization/)
  - api/ 或 frontend/
```

## 外部依赖清单

optimization/ 从 thermanexus 内部包 import 的确切符号：

| 导入符号 | 来源模块 | 用途 |
|---------|---------|------|
| `Config` | `contracts` | 顶层配置——所有模型构建器 |
| `ModelInput` | `contracts` | 数据注入——_base_model.py 创建 Pyomo Set/Param |
| `SourceParams` | `contracts` | 热源参数——constraints/ 各工厂读取 |
| `StorageParams` | `contracts` | 储热参数——constraints/_storage.py |
| `EconomicParams` | `contracts` | 经济参数——objectives.py |
| `NetworkParams` | `contracts` | 管网物理参数——经 `config.network_params` 读取（_base_model.py：HeatingCurve 供回温曲线/grade_temp_map/热损系数；investment.py 投资 LP） |
| `SitingConstraints` | `contracts` | 选址约束——constraints/_siting.py |
| `ComfortConfig` | `contracts` | 室内温度界限——constraints/_comfort.py |
| `PipeDef` | `contracts` | 管段定义——`m._pipe_defs[p]` 按索引 P 对齐（constraints/_thermal_balance.py、_cascade.py、_pipe_cost.py、objectives.py） |
| `PiecewiseLinear1D, PiecewiseLinear2D` | `thermanexus.physics.piecewise` | 分段线性化数据——constraints/_piecewise.py 工具工厂 |
| `ConvexHull` | `thermanexus.physics.piecewise` | CHP 可行域——constraints/_piecewise.py |
| `SegmentedPipe` | `thermanexus.physics.piecewise` | 管段分段热损——constraints/_piecewise.py |
| `TwoNodeStorage` | `thermanexus.physics.piecewise` | 储热双节点——constraints/_piecewise.py |
| `HeatSource` (ABC) | `thermanexus.physics.heat_source` | 热源物理属性——constraints/ 各工厂读取 COP/ramp/min_load/feasible_region |
| `ThermalStorage` (ABC) | `thermanexus.physics.storage` | 储热物理属性——constraints/_storage.py 读取 soc_recurrence_coeffs |
| `SOCRecurrenceCoeffs` | `thermanexus.physics.storage` | SOC 递推系数 dataclass |
| `PipeSegment` | `thermanexus.physics.network` | ~~管段物理系数——constraints/_network.py~~（S1 T6：_network.py 已删，optimization 已不 import——仅 physics 内部 distribution.py 复用 + tests） |
| `DistrictHeatingNetwork` | `thermanexus.physics.network` | ~~图拓扑——constraints/_network.py~~（S1 T6：_network.py 已删，optimization 已不 import——仅 tests） |
| `HydraulicFeasibilityReport` | `thermanexus.physics.network` | 水力校核结果——orchestration/api/routes/hydraulic.py |
| `HydraulicInput`, `HydraulicCheckReport`, `check_hydraulic_feasibility` | `thermanexus.physics.network` | Hardy-Cross 一次后验——orchestration/api/routes/hydraulic.py（S1 T6 起逐管索引 P） |
| `SecondaryNetwork` | `thermanexus.physics.distribution` | 二次管网——constraints/_tree.py |
| `CarbonCaptureUnit` | `thermanexus.physics.capture_unit` | 碳捕集物理——constraints/_capture.py |
| `pyo.ConcreteModel, Var, Param, Set, Constraint, Objective` | `pyomo.environ` | Pyomo 建模——所有模块 |
| `numpy.ndarray` | `numpy` | 数值数组——ModelInput 消费 |
| `HiGHS` | `pyomo.solvers` | LP 求解——solver.py |
| `numpy.ndarray` | `numpy` | 数值数组——hypergraph/coupling/warmstart_mlp 构建 Pyomo Param、SimpleMLP 推理 |
| `SimpleMLP` (class, 纯 NumPy) | `thermanexus.optimization.warmstart_mlp` | warmstart_mlp 内部——无 PyTorch 依赖，推理 <1ms |

## 公开接口

optimization/ 对外导出的符号（通过 `thermanexus.optimization` 或子模块 import）：

| 导出符号 | 来源模块 | 消费方 |
|---------|---------|--------|
| `ModelInput` | `contracts` | 数据注入——_base_model.py 创建 Pyomo Set/Param |
| `ConstraintFactory` (type alias) | `thermanexus.optimization.constraints._registry` | optimization/ 内部 |
| `CONSTRAINT_REGISTRY` | `thermanexus.optimization.constraints._registry` | optimization/ 内部 |
| `register(name)` | `thermanexus.optimization.constraints._registry` | 各约束工厂模块（装饰器） |
| `dispatch(model, config, input, names)` | `thermanexus.optimization.constraints._registry` | _base_model.py |
| `INVESTMENT_CONSTRAINTS` | `thermanexus.optimization.constraints` | investment.py |
| `OPERATION_CONSTRAINTS` | `thermanexus.optimization.constraints` | operation.py |
| `_build_base_model(config, input, names, pipe_diameter_mm=None, *, t_indoor_init=None) → ConcreteModel`（t_indoor_init：MPC 闭环注入当前室内状态作 C7 初始条件，B1 2026-08-07；缺省=设定值） | `thermanexus.optimization._base_model` | investment.py, operation.py, control/mpc.py（pipe_diameter_mm：投资定径，dispatch() 前挂载——构建期消费工厂按回填管径烘焙，P2-15） |
| `build_investment_model(config, input, ...) → ConcreteModel` | `thermanexus.optimization.investment` | api/, scripts/, forge/（通过注入） |
| `build_operation_model(config, input, capacities, pipe_diameter_mm=None) → ConcreteModel` | `thermanexus.optimization.operation` | api/, scripts/, control/mpc.py（48h LP fallback）（pipe_diameter_mm：投资定径——**必须先算再传参**，构建后设属性对已烘焙 vel_cap 闭包无效） |
| `build_cost_objective(model, config) → None` | `thermanexus.optimization.objectives` | solver.py |
| `build_emission_objective(model, config) → None` | `thermanexus.optimization.objectives` | solver.py, pareto.py |
| `SolveResult` (dataclass) | `thermanexus.optimization.solver` | api/, control/, analysis/, forge/（通过注入） |
| `solve(model, objective, timeout) → SolveResult` | `thermanexus.optimization.solver` | api/, scripts/, forge/（通过注入） |
| `invested_pipe_diameters_mm(model) → dict[int, float]` | `thermanexus.optimization.solver` | orchestration/api/routes/operation.py, orchestration/api/routes/validate.py（P2-15：投资定径 → 运行 LP 内存传递源） |
| `run_epsilon_constraint(config, input, n_points) → list[SolveResult]` | `thermanexus.optimization.pareto` | orchestration/api/routes/pareto.py |
| `filter_pareto_set(results) → list[SolveResult]` | `thermanexus.optimization.pareto` | orchestration/api/routes/pareto.py |
| `run_persistence_benchmark(config, input, capacities) → dict` | `thermanexus.optimization.benchmarks` | api/, scripts/ |
| `compute_gap(lp_result, baseline_result) → dict` | `thermanexus.optimization.benchmarks` | api/, scripts/ |
| `compare_routes(config, input, routes, timeout) → RouteComparisonReport` | `thermanexus.optimization.route_compare` | orchestration/api/routes/compare.py |
| `get_route_constraints(route_type) → list[str]` | `thermanexus.optimization.route_compare` | orchestration/api/routes/compare.py |
| `available_routes() → list[str]` | `thermanexus.optimization.route_compare` | orchestration/api/routes/compare.py |
| `compute_reuse_report(config, capacities, dispatch, demand, storage_net) → ReuseReport` | `thermanexus.optimization.reuse` | route_compare.py, tests/ |
| `HypergraphModel` (dataclass) | `thermanexus.optimization.hypergraph` | optimization/ 内部（三层子模型 + 耦合变量容器） |
| `LayerConfig` (dataclass) | `thermanexus.optimization.hypergraph` | optimization/ 内部（单层配置） |
| `CouplingVariable` (dataclass) | `thermanexus.optimization.hypergraph` | optimization/ 内部（层间耦合变量） |
| `build_hypergraph_model(config, model_input) → HypergraphModel` | `thermanexus.optimization.hypergraph` | coupling.py, warmstart_mlp.py, tests/ |
| `compute_coupling_violation(hg) → dict[str, float]` | `thermanexus.optimization.hypergraph` | coupling.py, tests/ |
| `BCDConfig` (dataclass) | `thermanexus.optimization.coupling` | optimization/ 内部（BCD 算法参数） |
| `BCDIteration` (dataclass) | `thermanexus.optimization.coupling` | optimization/ 内部（迭代记录） |
| `BCDResult` (dataclass) | `thermanexus.optimization.coupling` | optimization/ 内部（求解结果） |
| `solve_bcd(config, model_input, bcd_config?, solver_timeout_s) → BCDResult` | `thermanexus.optimization.coupling` | tests/（未来接 API 层） |
| `MLPWeights` (dataclass) | `thermanexus.optimization.warmstart_mlp` | optimization/ 内部（MLP 权重容器） |
| `SimpleMLP` (class, 纯 NumPy) | `thermanexus.optimization.warmstart_mlp` | optimization/ 内部（3 层 MLP 回归器） |
| `WarmStartPrediction` (dataclass) | `thermanexus.optimization.warmstart_mlp` | optimization/ 内部（热启动预测结果） |
| `extract_demand_features(model_input, n_features) → np.ndarray` | `thermanexus.optimization.warmstart_mlp` | optimization/ 内部 |
| `predict_initial_solution(model_input, mlp?) → WarmStartPrediction | None` | `thermanexus.optimization.warmstart_mlp` | optimization/ 内部 |
| `apply_warmstart_to_hypergraph(hg, prediction) → None` | `thermanexus.optimization.warmstart_mlp` | optimization/ 内部 |
| `generate_warmstart_training_data(model_input, n_samples, noise_scale) → (X, Y)` | `thermanexus.optimization.warmstart_mlp` | optimization/ 内部 |
| `train_warmstart_mlp(model_input, n_samples, epochs, hidden) → SimpleMLP` | `thermanexus.optimization.warmstart_mlp` | tests/ |

## 模块职责与实现状态

### 两阶段分解（investment/operation 路径）

| 模块 | 职责 | 状态 | 关键推导 |
|------|------|------|---------|
| `constraints/` | 24 个工厂模块——12 核心约束 + 峰值容量 + 辅助工厂 + registry | ✅ Task 2–13 | CLAUDE.md Constraint Suite 表 |
| `_base_model.py` | `_build_base_model()`——通用 LP 框架（投资/运行/MPC 复用） | ✅ Task 16 | algorithm/03, 04 |
| `investment.py` | `build_investment_model()`——容量规划 LP（典型日） | ✅ Task 17 | algorithm/03 两阶段分解 |
| `operation.py` | `build_operation_model()`——全季节调度验证 LP | ✅ Task 18 | algorithm/03 两阶段分解 |
| `objectives.py` | `build_cost_objective()` / `build_emission_objective()` | ✅ Task 14 | algorithm/02 ε-约束 Pareto |
| `solver.py` | `SolveResult` dataclass + `solve()` | ✅ Task 15 | — |
| `pareto.py` | `run_epsilon_constraint()` + `filter_pareto_set()` | ✅ Task 19 | algorithm/02 ε-约束 Pareto |
| `benchmarks.py` | `run_persistence_benchmark()` + `compute_gap()` | ✅ Task 20 | — |
| `reuse.py` | 利旧匹配四维评分（空间/时间/温度/经济）+ 资产类别（纯函数，迁自 analysis/，8/4） | ✅ Task 6 | — |
| `route_compare.py` | 三路线对比——两阶段 LP + 三维 Pareto 汇总（迁自 analysis/，8/4） | ✅ | — |

### 超图三层分解（hypergraph/coupling/warmstart 路径）

| 模块 | 职责 | 状态 | 关键推导 |
|------|------|------|---------|
| `hypergraph.py` | 超图三层分解协调器——城市级/区域级/用户级子模型 + 耦合变量 | ✅ | algorithm/12 超图三层分解 + 多尺度耦合 |
| `coupling.py` | 块坐标下降框架——Gauss-Seidel 交替优化 + ADMM 对偶更新 | ✅ | algorithm/21 块坐标下降 + ADMM |
| `warmstart_mlp.py` | 热启动 MLP——纯 NumPy 3 层 MLP 预测 BCD 初始解 | ✅ | algorithm/05 最优基分段常数性质 |
| `capture_subproblem.py` | 碳捕集子 LP——Gauss-Seidel 分解 | 🔲 Sprint 5–6 | algorithm/21 |
| `tces_subproblem.py` | TCES 子 LP——品位-储热双层分解 | 🔲 Sprint 5–6 | algorithm/21 |

## 架构决策（D29–D31）

### 约束工厂：注册表 + 显式声明（D29）

每个工厂是独立文件 `constraints/_xxx.py`，`@register("name")` 装饰即注册。模型构建器显式声明所需约束名称列表——可读、可测。

```python
# constraints/_registry.py
CONSTRAINT_REGISTRY: dict[str, ConstraintFactory] = {}

def register(name: str): ...    # 装饰器
def dispatch(model, config, input, names: list[str]): ...  # 调度循环

# 激活集——模块级常量（D29 时代示例；S1 T2 起无 "network"——C4 已移除，
# 管损并入 C2 节点平衡，见下方约束工厂清单）
INVESTMENT_CONSTRAINTS = ["capacity", "thermal_balance", "storage_dynamics",
                      "ramp", "supply_temp", "tree",
                      "siting", "electric_balance", "high_grade",
                      "seasonal_storage"]   # 10 项，不含 comfort
OPERATION_CONSTRAINTS = ["capacity", "thermal_balance", "storage_dynamics",
                         "ramp", "supply_temp", "comfort", "tree",
                         "siting", "electric_balance", "high_grade"]  # 10 项
```

### 数据注入：ModelInput dataclass（D30）

定义于 `contracts/model_input.py`——纯数据 dataclass，零 Pyomo/Pydantic 依赖。
被 data/、forge/、optimization/、control/ 共同消费。

```python
from contracts import ModelInput
```

API 层或 scripts/ 调用 data/ 管线生成 ModelInput 后注入 optimization/。

### 模型构建：共享基类 + 目标分离（D31）

```
_build_base_model(config, input, constraint_names)  ← 通用 LP 框架
    ↓ 被复用
build_investment_model(...)   ← 加 x_new 变量
build_operation_model(...)    ← 固定 x_capacity Param
control/mpc.py                ← 48h ModelInput 子切片, 固定初始状态
```

目标函数不设在构建时——`solve()` 在求解前调用 `build_cost_objective()` 或 `build_emission_objective()`。

### solve() 返回值：SolveResult dataclass（D30）

```python
@dataclass
class SolveResult:
    status: str                        # "optimal" | "infeasible" | "timeout" | "error"
    objective: float | None = None
    solver_time_s: float = 0.0
    slack_report: dict[str, float] | None = None   # infeasible 时
    dual_values: dict[str, float] | None = None    # optimal 时
    termination_condition: str = ""
    is_local_optimum: bool = False     # S1 T4（P2-3）：定径不动点（SLP）路径
                                       # 的解——可行且管成本精确，但全局最优
                                       # 性未证明；消费者（pareto/benchmarks/
                                       # API）可据此标注/警示
    pipe_capex_CNY: float | None = None  # S1 T5（P2-19）：P_new 管径 CAPEX
    pump_cost_CNY: float | None = None   # 年化 + 泵耗年成本单列（PWL 精确值
                                         # 非松弛；无造价表/非 optimal → None）
```

零 Pyomo 依赖——API 层、benchmarks.py、LLM 协驾均消费此结构。

## 实现顺序（对齐依赖拓扑）

```
constraints/_registry.py ← Task 2:  零内部依赖
constraints/_*.py     ← Task 3–13: 每个独立, 零内部依赖
    ↓
_base_model.py        ← Task 16: 依赖 constraints/
objectives.py         ← Task 14: 依赖 model Param
solver.py             ← Task 15: 依赖 objectives.py
    ↓
investment.py         ← Task 17: 依赖 _base_model.py
operation.py          ← Task 18: 依赖 _base_model.py
    ↓
pareto.py             ← Task 19: 依赖 solver.py + _base_model.py
benchmarks.py         ← Task 20: 依赖 solver.py（独立，只需 SolveResult API）
```

> **Task 1 已前置**：`ModelInput` dataclass 已实现于 `contracts/model_input.py`，
> 所有包统一通过 `from contracts import ModelInput` 引用。

完整实现计划见 `docs/archived/plans/2026-06-19-optimization-plan.md`（24 任务，21 commits）。

## 超图三层分解架构（algorithm/12 + algorithm/21）

> 新增路径（2026-08-17）——与现有 investment/operation 两阶段分解**并行存在**，
> 不修改现有接口。适用于需要多尺度耦合分析的场景（城市级热源 → 区域级换热站 → 用户级热泵）。

### 三层分解

```
investment.py (投资 LP) ──→ x_new[i,z] ──→ 城市级容量注入
operation.py (运行 LP) ──→ x_out[t,i,z] ──→ 用户级约束校验
        ↓
hypergraph.py (超图三层分解)
  ├── 城市级子模型：x_city_supply[t,i,z], x_city_cross_zone[t,z_src,z_dst]
  ├── 区域级子模型：x_zone_exchange[t,z], x_zone_storage_charge/discharge[t,s,z]
  └── 用户级子模型：x_building_heat_pump[t,z], x_building_demand_response[t,z]
        ↓
coupling.py (块坐标下降)
  ├── Gauss-Seidel 交替：city → zone → building
  ├── 增广拉格朗日耦合项：L_k = f_k + λ^T(Ax-b) + (ρ/2)||Ax-b||²
  └── ADMM 对偶更新：λ^{k+1} = λ^k + ρ(actual - target)
        ↓
warmstart_mlp.py (热启动 MLP)
  ├── 特征提取：[T,Z] 需求 → 12 维特征向量
  ├── SimpleMLP（纯 NumPy，hidden=64）：特征 → 各 zone 平均出力 [MW]
  └── apply_warmstart_to_hypergraph()：预测值 → coupling variable 初始值
```

### 与 _base_model.py 的关系

hypergraph/coupling/warmstart **不经过** `_build_base_model` + constraints/ 工厂——
它们各自构建独立的 Pyomo 模型（每层一个 `ConcreteModel`），
直接定义 Set/Param/Var/Constraint/Objective。

**原因**：三层分解的各层约束结构差异显著（城市级含跨区调度、区域级含储热 SOC、
用户级含 1R1C 热动态），复用约束工厂的边际收益低，且层间耦合需要直接操作变量值。

### 数据流

```python
from thermanexus.optimization import (
    build_hypergraph_model, solve_bcd, BCDConfig,
    train_warmstart_mlp, predict_initial_solution, apply_warmstart_to_hypergraph,
)

# 1. 构建超图（三层子模型 + 耦合变量）
hg = build_hypergraph_model(config, model_input)

# 2. 可选：热启动（减少 BCD 迭代轮数）
mlp = train_warmstart_mlp(model_input, n_samples=50, epochs=100)
pred = predict_initial_solution(model_input, mlp=mlp)
if pred:
    apply_warmstart_to_hypergraph(hg, pred)

# 3. BCD 求解
result = solve_bcd(config, model_input, BCDConfig(max_iter=50))
# result.status ∈ {"optimal", "max_iter", "error"}
# result.iterations → 收敛历史
```

### 配置参数（config.hypergraph）

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `primary_network_loss_pct` | 0.05 | 主干管网热损（城市级需求放大） |
| `secondary_network_loss_pct` | 0.03 | 二次管网热损（区域级需求放大） |
| `cross_zone_dispatch_cost` | 10.0 | 跨区调度成本 [CNY/MWh] |
| `exchange_operating_cost` | 5.0 | 换热站运行成本 [CNY/MWh] |
| `storage_operating_cost` | 1.0 | 储热运行成本 [CNY/MWh] |
| `demand_response_penalty` | 50.0 | 需求响应惩罚系数 |
| `heat_pump_cop` | 3.0 | 热泵性能系数 |

### 收敛判据

| 判据 | 默认值 | 说明 |
|------|--------|------|
| 目标函数相对变化 < `tol_objective` | 1e-4 | 目标稳定 |
| 耦合违反量 < `tol_coupling` | 1e-3 MW | 层间 consensus |
| 最大迭代次数 | 50 | 上限兜底 |

### 向后兼容

新增模块完全向后兼容——不修改 `investment.py`、`operation.py`、`solver.py` 任何接口。
现有调用路径零影响。详见 `docs/derivations/algorithm/21-hypergraph-bcd-integration.md`。

## 约束工厂清单（C1–C18 + 附加工厂）

| # | 文件 | 注册名 | 职责 | 激活条件 |
|---|------|--------|------|---------|
| C1 | `_capacity.py` | `capacity` | 容量上限 + 既有保留下限 + siting 读取 | 始终 |
| C2 | `_thermal_balance.py` | `thermal_balance` | 节点流平衡（Kirchhoff I，S1 D57）：Σ source + Σ storage net + q± 管段流项 = demand；到达端折换热站损 (1−sl_z)、管损单扣 src 端 | 始终 |
| C3 | `_storage.py` | `storage_dynamics` | SOC 递推 + 上下界 + RTE + 自放热 | hasattr(model, "x_stor") |
| ~~C4~~ | ~~`_network.py`~~ | ~~`network`~~ | ~~管段热损 + 节点压力平衡 + 泵功率~~——**S1 T2 已移除**：管损并入 C2 的每管常量 `pipe_loss`（单扣 src 端）；**S1 T6 `_network.py` 随反馈环整体删除**（水力校核降级为一次后验） | ~~始终~~ |
| — | `_pipe_flow.py` | `pipe_flow` | **峰值/管容（S1 T3）**：w_p ≥ q⁺+q⁻ 峰值绑定（T4 SOS2 定径）；容量硬约束 P1-4 作用域——投资 LP 仅 P_old（is_existing=True，v_max 双指标 P2-14），运行 LP 全管恒硬 | P 非空时始终（INV + OP 双注册） |
| — | `_pipe_cost.py` | `pipe_cost` | **管径 CAPEX + 泵耗年成本 SOS2 双列表（S1 T4，仅 P_new）**：18 档 DN 断点 (w_k, capex_k 年化, pump_k 年化) + 末档线性外延（第 19 断点锚 1e6 MW，P1-6）；增量 δ 公式 + 排序二进制实现 SOS2 邻接（appsi_highs 不支持 pyo.SOSConstraint；精确 MIP 在 HiGHS 上不可行——**solver.py 对含此组件的模型走定径不动点（SLP）求解路径**，见 `_solve_pipe_cost_fixed_point`）；另提供运行口径泵耗闭式系数 `pipe_pump_power_coef_mw_per_mw`（P0-2，ΔP 按场景管径） | INVESTMENT_CONSTRAINTS 含 "pipe_cost"（P 非空且 P_new 非空时激活） |
| C5 | `_ramp.py` | `ramp` | \|P[t]−P[t−1]\| ≤ ramp_rate · capacity | 始终 |
| C6 | `_supply_temp.py` | `supply_temp` | feasible[i,t] 矩阵——供暖曲线映射 | 始终 |
| C7 | `_comfort.py` | `comfort` | 1R1C 动态，T ∈ [18,22]°C；cooling_mask 注入且覆盖全 T 时按步切制冷带 [cooling_setpoint_c ± (T_max−T_min)/2]（2026-08-10 季节感知，op/MPC 共享工厂，自有参数 comfort_cooling_lo/hi/mask） | hasattr(model, "x_T_indoor") |
| C8 | `_tree.py` | `tree` | 二次网枝状 LP / 环状 LP——多 zone 入口流平衡（`_secondary_pipe_flow_{zone_id}`） | `model._secondary_networks` 非空时激活 |
| C9 | `_capture.py` | `carbon_capture` | 再生热 + 电耗 | hasattr(model, "_capture_unit") |
| C10 | `_siting.py` | `siting` | 每 zone siting → 不可用技术零容量 | 始终 |
| C11 | `_electric_balance.py` | `electric_balance` | CHP 发电 + 碳捕集电耗 + 电网交换 + 电网电热源出力（**泵耗段 S1 T4 已移除**——泵耗进 cost 目标显式项，P2-16） | hasattr(model, "x_chp_elec") or hasattr(model, "x_capture_elec") |
| C11b | `_grid_interaction.py` | `grid_interaction` | **以电定热调峰（E1）**：高峰窗口购电功率上限 ``x_grid_import[t] <= peak_demand_limit_MW``——强制低谷蓄热/高峰放热（**缺省 None = 不激活**，仅运行 LP） | `peak_demand_limit_MW` is not None and hasattr(model, "x_grid_import") |
| C12 | `_high_grade.py` | `high_grade` | TCES 充电仅允许 T_max ≥ 150°C 热源 | "thermochemical" in model.S |
| C13 | `_seasonal_storage.py` | `seasonal_storage` | 跨典型日 SOC 递推——日 k 末 SOC → 日 k+1 首 SOC，按 weight_k·24h 自放热衰减；**循环闭合（S6 T1）**：末典型日末 SOC → 首典型日初 SOC 同衰减率链接（weight 取末典型日）——闭合前首 SOC 免费置满放热（"免费午餐"漏洞，已修复） | hasattr(model, "cluster_weights") |
| C14 | `_cascade.py` | `cascade` | 温度梯级利用——高品位（T_max ≥ 90°C）先供高温需求，中/低品位仅供低温需求，高品位余热降级复用 | demand_high_grade / demand_low_grade 注入时 |
| C15 | `_city_mode.py` | `city_mode` | 城市场景热源组合限制（northern_large / northern_small / southern_new） | x_new 存在（投资 LP） |
| C16 | `_legacy_temp.py` | `legacy_temp` | 低温热源接入高温管网按 T_max / T_network 折算出力上界 | legacy_network.supply_temp_C 定义时 |
| C17 | `_legacy_network.py` | `legacy_network` | 新热源出力总和 ≤ zone 既有管网剩余输送能力 | existing_pipe_capacity 注入时 |
| C18 | `_substation.py` | `substation` | 换热站容量——一次侧到达量 ≤ Σ capacity × delta_T_ratio；C18b 热损在 C2 内就地折减 | config.substations 定义时（INV + OP 双注册） |
| C19 | `_low_temp_network.py` | `low_temp_network` | 4GDH 低温二次网：C19a 低温网能量平衡 + C19b 产消者注入容量 + C19c 旁通资格/容量；C2' 修正（C2 LHS 添加产消者项） | config.low_temp_network enabled 时（INV + OP 双注册，algorithm/22） |
| C20 | `_thermal_imbalance.py` | `thermal_imbalance` | 并联环路不平衡率（GB50736 §5.9.1）：\|ΔP_a−ΔP_b\|/max ≤ limit，线性化 ΔP ∝ flow·L/D�5 | `model._secondary_networks` 非空时激活 |
| C11b | `_grid_interaction.py` | `grid_interaction` | 电网交互约束：高峰 TOU 窗口购电功率上限（以电定热调峰） | peak_demand_limit_MW 注入时（仅运行 LP） |
| C1b | `_peak_demand.py` | `peak_demand` | 峰值容量兜底：Σ x_cap ≥ 全季峰值需求 × margin（1.05，可经 peak_capacity_margin 覆盖）；投资 LP 重建到 x_new | peak_demand_mw 注入时（仅投资 LP） |
| — | `_cooling_gate.py` | `cooling_gate` | 溴化锂时段门控（0.1.41）——absorption_chiller 出力仅限制冷段（mask 1 的步），供热季零出力；mask 按位置对齐全局时间步（0.1.42 修复 MPC 切片 IndexError） | cooling_mask 注入且源集含 absorption_chiller |
| — | `_carbon_capture.py` | `carbon_capture_economics` | 碳捕集经济扩展（Sprint 5） | hasattr(model, "_capture_unit") |
| — | `_biomass.py` | `biomass_supply` | 生物质年度总量上限 + 月度可用性 | biomass_annual_mwh 设置时 |
| — | `_chp.py` | `chp_min_load` | CHP 最低稳燃出力（O8） | hasattr(model, "_chp_units") |
| — | `_chp_coupling.py` | `chp_coupling` | CHP 电-热凸可行域（O9），创建 x_chp_elec | hasattr(model, "_chp_units") |
| — | `_min_uptime.py` | `min_uptime` | 最小启停时间软约束（二元 + 松弛，默认关闭） | min_up_hours > 0 |
| 工具 | `_piecewise.py` | `piecewise_1d` / `piecewise_2d` / `convex_hull` / `segmented_pipe` / `two_node_storage` | 分段线性化工具工厂（由其他约束工厂间接调用，非独立约束） | 调用方触发 |

每个工厂签名：`(model: ConcreteModel, config: Config, model_input: ModelInput) -> None`。

## Contract Test 规范

| 测试对象 | 测试文件 | 最低覆盖 | 关键断言 |
|---------|---------|---------|---------|
| 每个约束工厂 | `tests/test_constraints/test_<name>.py` | 90% | 调工厂后 hasattr(model, constraint_name)；固定变量后 pyo.value(body) 正确 |
| _base_model | `tests/test_base_model.py` | 80% | 构建后含全部 Set/Param/Var；dispatch 激活全部声明约束 |
| objectives | `tests/test_objectives.py` | 80% | 固定变量后 pyo.value(model.objective) 匹配手算值 |
| solver | `tests/test_solver.py` | 80% | 人造数据 LP 收敛 → SolveResult.status == "optimal" |
| investment | `tests/test_investment.py` | 80% | 加载 data/config/default.json → build → solve → optimal |
| operation | `tests/test_operation.py` | 80% | 给定投资 LP 容量 → 全季 feasible |
| pareto | `tests/test_pareto.py` | 80% | Pareto 点 cost 单调增 ↔ emission 单调减（去除非支配解后） |
| benchmarks | `tests/test_benchmarks.py` | 80% | LP gap ≥ 0（LP 不应比基线差） |

## 常见问题

### x_new 变量未初始化（investment model）

**症状**：`No value for uninitialized VarData object x_new[coal_chp,zone_a]`，求解器返回 optimal 但 `x_new` 无值，`x_out` 全为零。

**根因**：`build_investment_model` 调用 `_build_base_model` → `dispatch(constraints)`，此时 `x_new` 尚未加入模型。`_capacity.py` 的 `_capacity_var()` 检测不到 `x_new`，fallback 到 `x_capacity`（mutable Param，默认 1e9）。约束实质为 `x_out[t,i,z] <= 1e9`。

**修复**：`build_investment_model` 中删旧 `capacity_limit` 并重建，显式引用 `x_new`，重设 siting 上界。详见 `investment.py:30-63`。

### 投资 LP 应使用典型日而非全采暖季

`assemble_model_input` 不会自动裁剪时间步。投资 LP 使用 `cluster_result` 但需手动将 `demand_dict` 和 `WeatherData` 切片到 medoid 日（~288 h for K=12），否则模型规模爆炸（~3600 h × 8 sources × 6 zones → 超时/内存溢出）。

## 上下文引用

- 全局约定 → [CLAUDE.md](../../CLAUDE.md)（Layer 0）
- 设计规格 → [docs/superpowers/specs/2026-06-19-optimization-design.md](../../docs/superpowers/specs/2026-06-19-optimization-design.md)
- 实现计划 → [docs/archived/plans/2026-06-19-optimization-plan.md](../../docs/archived/plans/2026-06-19-optimization-plan.md)
- 关键决策 → [DECISIONS.md](../../DECISIONS.md) D29–D31
- 接口契约 → [docs/archived/interface-contracts.md](../../docs/archived/interface-contracts.md) §3
- 算法推导 → [docs/derivations/algorithm/](../../docs/derivations/algorithm/)
- 推导总目 → [docs/derivations/TOC.md](../../docs/derivations/TOC.md)
- 物理共享符号 → [docs/derivations/physics/_shared/](../../docs/derivations/physics/_shared/)
