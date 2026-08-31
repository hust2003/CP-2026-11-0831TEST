# ThermaNexus optimization/ — 子系统设计规格

> 版本 1.3 · 2026-06-19 · 连续优化引擎（LP + SOS2）——增补 _build_base_model() 变量索引维度表
> 依赖：config/ + physics/ · 被依赖：control/ + api/

## 1. 模块结构与依赖拓扑

```
optimization/
├── __init__.py              # 导出 public API
├── _base_model.py           # _build_base_model() — 通用 LP 框架（~120 行）
├── investment.py            # build_investment_model() — 容量规划（~40 行）
├── operation.py             # build_operation_model() — 调度验证（~40 行）
├── objectives.py            # build_cost_objective() / build_emission_objective()（~50 行）
├── solver.py                # solve() + SolveResult + solve_with_hydraulic_feedback()（~120 行）
├── pareto.py                # run_epsilon_constraint() + filter_pareto_set()（~80 行）
├── benchmarks.py            # LP vs 数据驱动基线对比（~80 行）
├── warmstart.py             # 热启动 MLP — Sprint 5（~300 行）
├── hypergraph.py            # 超图分解 — Sprint 5（~200 行）
├── coupling.py              # 块坐标下降框架 — Sprint 5–6（~80 行）
├── capture_subproblem.py    # CC 子 LP — Sprint 5–6（~60 行）
├── tces_subproblem.py       # TCES 子 LP — Sprint 5–6（~60 行）
└── constraints/
    ├── __init__.py           # 导出所有工厂 + ConstraintRegistry
    ├── _registry.py          # ConstraintRegistry + dispatch()（~15 行）
    ├── _piecewise.py         # ✅ 5 个分段线性化工具工厂——piecewise 重构已前置完成（~150 行）
    ├── _capacity.py          # C1（~25 行）
    ├── _thermal_balance.py   # C2（~30 行）
    ├── _storage.py           # C3（~45 行）
    ├── _network.py           # C4（~40 行）
    ├── _ramp.py              # C5（~20 行）
    ├── _supply_temp.py       # C6（~25 行）
    ├── _comfort.py           # C7（~30 行）
    ├── _tree.py              # C8（~35 行）
    ├── _capture.py           # C9（~30 行）
    ├── _siting.py            # C10（~20 行）
    ├── _electric_balance.py  # C11（~25 行）
    ├── _high_grade.py        # C12（~20 行）
    ├── _seasonal_storage.py  # C13 — 跨典型日 SOC 递推（~40 行）
    ├── _retrofit.py          # 灵活性改造（~25 行）
    └── _carbon_capture.py    # 碳捕集约束扩展（~35 行）
```

**内部依赖拓扑**：

```
model_input.py     ← ⚠️ 已迁至 config/model_input.py（2026-06-19）
                     ↓
constraints/       ← 依赖 model_input.py（通过 model 上的 Param 间接访问）
     ↓
_base_model.py     ← 依赖 constraints/ + model_input.py
     ↓
investment.py      ← 依赖 _base_model.py
operation.py       ← 依赖 _base_model.py
     ↓
objectives.py      ← 依赖 model_input.py
solver.py          ← 依赖 model_input.py（SolveResult 定义于此）
     ↓
pareto.py          ← 依赖 solver.py + objectives.py
benchmarks.py      ← 依赖 solver.py + _base_model.py
warmstart.py       ← 依赖 solver.py（Sprint 5）
coupling.py        ← 依赖 solver.py（Sprint 5–6）
```

**对外依赖**：`config/`（Pydantic models）、`physics/`（物理模型 API）、Pyomo、HiGHS、NumPy。

**被依赖**：`control/`（MPC 复用 `_build_base_model()` + `ModelInput`）、`api/`（调用 `build_xxx_model()` + `solve()`）。

**架构规则**：
- optimization/ 不 import data/（R7）——数据通过 `ModelInput` 注入
- optimization/ 不 import forge/（R12）——LP 消费的场景 JSON 来源无关
- optimization/ 不 import control/ ——单向依赖：control/ → optimization/

## 2. ModelInput — 数据注入接口

纯数据 dataclass——定义于 `thermanexus/config/model_input.py`。
被 config/、data/、forge/、optimization/、control/ 共同消费。
optimization/ 从 config/ import。

```python
from dataclasses import dataclass
import numpy as np

@dataclass
class ModelInput:
    demand: np.ndarray          # [T, Z] — 逐时热需求 [MW]
    T_ambient: np.ndarray       # [T] — 逐时室外温度 [°C]
    solar_irradiance: np.ndarray  # [T] — 逐时水平面太阳辐照度 [W/m²]
    electricity_price: np.ndarray  # [T] — 逐时电价 [CNY/MWh]；若未提供 TOU profile 则为常数

    zone_ids: list[str]         # Z 个 zone 标识符
    source_ids: list[str]       # I 个热源技术标识符
    storage_ids: list[str]      # S 个储热技术标识符
    timesteps: list[int]        # T 个时间步索引

    I_solar_ori: dict[str, np.ndarray] | None = None  # 朝向分解启用时传入
    cluster_weights: list[float] | None = None   # |K| 个典型日权重，仅投资 LP 非空（C13 跨日 SOC 递推依赖）

    @property
    def n_timesteps(self) -> int: return len(self.timesteps)
    @property
    def n_zones(self) -> int: return len(self.zone_ids)
    @property
    def n_sources(self) -> int: return len(self.source_ids)
    @property
    def n_storages(self) -> int: return len(self.storage_ids)
```

**设计要点**：
- 零 Pyomo/Pydantic 依赖，仅 NumPy + dataclass
- `electricity_price` 若 TOU profile 提供则为逐时数组，否则广播常数
- `I_solar_ori` 可选——朝向分解未启用时为 None，`solar_gain()` 使用集总 `solar_irradiance`
- MPC 通过子切片传入 48h 窗口：`ModelInput(timesteps=t[0:48], demand=demand[0:48, :], ...)`

## 3. 约束工厂——注册表 + 显式声明

### 注册表

```python
# optimization/constraints/_registry.py
from collections.abc import Callable

ConstraintFactory = Callable[[ConcreteModel, object, ModelInput], None]
CONSTRAINT_REGISTRY: dict[str, ConstraintFactory] = {}

def register(name: str) -> Callable:
    def decorator(fn: ConstraintFactory) -> ConstraintFactory:
        CONSTRAINT_REGISTRY[name] = fn
        return fn
    return decorator

def dispatch(model, config, input, constraint_names: list[str]) -> None:
    for name in constraint_names:
        CONSTRAINT_REGISTRY[name](model, config, input)
```

### 激活集

```python
INVESTMENT_CONSTRAINTS = [
    "capacity", "thermal_balance", "storage_dynamics",
    "network", "ramp", "supply_temp", "tree",
    "siting", "electric_balance", "high_grade",
    "seasonal_storage",
]

OPERATION_CONSTRAINTS = [
    "capacity", "thermal_balance", "storage_dynamics",
    "network", "ramp", "supply_temp", "comfort", "tree",
    "siting", "electric_balance", "high_grade",
]
```

**设计要点**：
- 每个工厂文件 ~20–60 行，`@register("name")` 装饰即注册
- 模型构建器显式声明所需约束名称列表——可读、可测
- `dispatch()` 零分支——纯循环
- `constraints/__init__.py` import 所有工厂模块即完成注册

### 12 约束清单

| # | 工厂 | 职责 | 激活条件 |
|---|------|------|---------|
| C1 | `add_capacity_constraints` | 容量上限 + 既有保留下限 + 改造最低负荷 | 始终 |
| C2 | `add_thermal_balance` | 热平衡：`Σ source + Σ discharge − Σ charge + Σ transfer = demand` | 始终 |
| C3 | `add_storage_dynamics` | SOC 上下界 + 自放热 + 充放速率 + RTE | 当 `hasattr(model, "x_stor")` |
| C4 | `add_network_constraints` | 管段热损 + 节点压力平衡 + 泵功率 | 始终 |
| C5 | `add_ramp_constraints` | `|P[t]−P[t−1]| ≤ ramp_rate · capacity` | 始终 |
| C6 | `add_supply_temperature_feasibility` | 逐时 `feasible[i,t]` 矩阵——供暖曲线映射 | 始终 |
| C7 | `add_comfort_constraint` | 1R1C 动态，T ∈ [18,22]°C | 运行 LP + MPC |
| C8 | `add_tree_constraints` | 二次管网树 LP / 图 LP（冗余 zone） | 当 `DistributionTree` 提供 |
| C9 | `add_carbon_capture_constraints` | 再生热 + 电耗 | 当碳捕集启用 |
| C10 | `add_siting_constraints` | 每 zone siting 约束 → 不可用技术零容量 | 始终 |
| C11 | `add_electric_balance` | CHP 发电 + 碳捕集电耗 + 电网交换 | 当 CHP 或碳捕集启用 |
| C12 | `add_high_grade_source_constraint` | TCES 充电仅允许 T_max ≥ 150°C 的热源 | 当 TCES 启用 |
| C13 | `add_seasonal_storage_linking` | 跨典型日 SOC 递推——日 k 末 SOC → 日 k+1 首 SOC，按 weight_k 缩放 | 投资 LP（仅当典型日含非采暖季） |

### 3.1 C13 — 跨典型日 SOC 递推（季调节容量决策）

**问题**：投资 LP 使用时序降维（典型日 |T|=144–576 h），典型日按日切分。日调节储热（TTES，C-rate 0.3）的日内 SOC 递推由 C3 覆盖，但跨季节储热（PTES/BTES/ATES/TCES）的核心行为——夏季充热、冬季放热——需要跨越多个典型日的连续时序。纯典型日聚类（仅采暖季）完全看不到非采暖季月份，无法对季调节容量做经济性决策。

**方案**：典型日扩展至全年 365 天（含非采暖季），C13 在相邻典型日之间建立 SOC 递推链接。投资 LP 因此看到"夏季有廉价余热可充、冬季可放"的价格信号，可对 PTES/BTES/ATES 容量做自动经济性选择。

**约束形式**：

```
对每对相邻典型日 (k, k+1)，每储热 s，每 zone z：

SOC_start[k+1, s, z] = SOC_end[k, s, z] · (1 − σ_s)^(w_k · 24)

其中：
- SOC_end[k, s, z]     = x_soc[|T|−1, s, z]（典型日 k 的最终 SOC）
- SOC_start[k+1, s, z] = x_soc[0, s, z]（典型日 k+1 的初始 SOC）
- w_k                   = 典型日 k 的 cluster weight（代表该日覆盖的实际天数）
- σ_s                   = 储热 s 的自放热率 [1/h]
```

**关键性质**：
- 线性约束——`SOC_start[k+1] − SOC_end[k] · (1−σ_s)^(w_k·24) = 0`
- 仅投资 LP 激活——运行 LP 和 MPC 使用全连续时序，C3 的逐时递推已覆盖
- 不影响 TTES（日调节储热）——TTES 的自放热率高（0.2%/h），跨日链接的 `(1−σ)^(w_k·24)` 因子使跨典型日 SOC 近乎归零，等价于"每日独立"
- 跨季节储热（σ < 0.05%/h）的跨日链接因子接近 1——SOC 可从一个典型日传递至下一个
- 最后一个典型日需链接回第一个（周期性边界条件），消除终端效应

**典型日扩展（forge/clustering.py 侧）**：k-medoids 选日范围从仅采暖季（151 天）扩展至全年（365 天）。非采暖季日自动聚类为 2–4 个"充热典型日"，权重反映非采暖季总时长。聚类总数 K 建议从 12 增至 24（采暖季 ~18 + 非采暖季 ~4 + 过渡季 ~2）。投资 LP 变量增量约 2×，求解仍在 ~20s 内。

**ModelInput 扩展**：`ModelInput` 需额外携带 `cluster_weights: list[float] | None = None`（|K| 个典型日权重数组，仅在投资 LP 模式非空）。C13 通过 `hasattr(model, "cluster_weights")` 检测模式。

---

## 4. _build_base_model() — 通用 LP 框架

```python
def _build_base_model(
    config: Config,
    input: ModelInput,
    constraint_names: list[str],
) -> ConcreteModel:
    """构建通用 LP 框架——不含容量决策变量和目标函数。

    职责：
    1. 创建 Pyomo Set（T, Z, I, S, P）
    2. 从 ModelInput 创建 Pyomo Param
    3. 创建通用调度变量（x_out, x_charge, x_discharge, x_transfer, x_soc）
    4. 调用 dispatch() 执行约束工厂
    """
```

**创建的 Pyomo Set**：

| Set | 索引来源 | 示例 |
|-----|---------|------|
| `model.T` | `input.timesteps` | `RangeSet(0, 575)` 投资 LP / `RangeSet(0, 3623)` 运行 LP |
| `model.Z` | `input.zone_ids` | `Set(initialize=["zone_a", "zone_b", "zone_c"])` |
| `model.I` | `input.source_ids` | `Set(initialize=["coal_chp", "gas_boiler", ...])` |
| `model.S` | `input.storage_ids` | `Set(initialize=["tank_ttes", "pit_ptes"])` |
| `model.P` | 管段索引（从 config 构造） | `Set(initialize=[("zone_a","zone_b"), ...])` |

**创建的 Pyomo Var——完整索引维度**：

| Var | 索引维度 | domain | 说明 |
|-----|---------|--------|------|
| `x_out` | `I × Z × T` | NonNegativeReals | 热源 i 在 zone z 时刻 t 出力 [MW] |
| `x_charge` | `S × Z × T` | NonNegativeReals | 储热 s 在 zone z 时刻 t 充电功率 [MW] |
| `x_discharge` | `S × Z × T` | NonNegativeReals | 储热 s 在 zone z 时刻 t 放电功率 [MW] |
| `x_soc` | `S × Z × T` | NonNegativeReals | 储热 s 在 zone z 时刻 t 末 SOC [MWh] |
| `x_transfer` | `P × T` | Reals | 管段 p 在时刻 t 的净传输功率 [MW]（正 = 顺向） |
| `x_capacity` | `I × Z` | NonNegativeReals | 热源 i 在 zone z 的装机容量 [MW]（仅投资 LP 创建；运行 LP 固定为 Param） |
| `x_stor_capacity` | `S × Z` | NonNegativeReals | 储热 s 在 zone z 的储能容量 [MWh]（仅投资 LP 创建） |
| `x_stor_power` | `S × Z` | NonNegativeReals | 储热 s 在 zone z 的充放功率上限 [MW]（仅投资 LP 创建） |

**创建的 Pyomo Param**（从 ModelInput 填充）：

| Param | 索引维度 | 来源 |
|-------|---------|------|
| `demand` | `Z × T` | `input.demand` |
| `T_ambient` | `T` | `input.T_ambient` |
| `solar_irradiance` | `T` | `input.solar_irradiance` |
| `electricity_price` | `T` | `input.electricity_price`（np.ndarray——若配置为常数则全时段广播同一值） |

**MPC 模式差异**：MPC 调用 `_build_base_model()` 时 `x_capacity` 和 `x_stor_capacity` 不创建——容量来自投资 LP 结果，作为 Param 注入。初始 `x_soc[*, *, 0]` 和 `T_indoor[*, 0]` 固定为当前实测值。

**关键设计**：
- 变量创建和约束添加集中在基函数——投资 LP、运行 LP、MPC 三者复用
- `constraint_names` 是唯一差异化参数
- 目标函数和投资变量留给外层包装函数
- `|T|` 无关——约束工厂只遍历 model 上的 Set 和 Param

### 投资 LP 包装

```python
def build_investment_model(config, input, *, enable_retrofit=False):
    names = list(INVESTMENT_CONSTRAINTS)
    if not enable_retrofit:
        names.remove("retrofit")
    model = _build_base_model(config, input, names)
    # 添加 x_new 变量 + 容量目标
    model.x_new = pyo.Var(model.I, model.Z, domain=pyo.NonNegativeReals)
    return model
```

### 运行 LP 包装

```python
def build_operation_model(config, input, capacities):
    model = _build_base_model(config, input, OPERATION_CONSTRAINTS)
    # 固定容量为已知 Param
    model.x_capacity = pyo.Param(model.I, model.Z, initialize=capacities)
    return model
```

## 5. 目标函数

```python
def build_cost_objective(model: ConcreteModel, config: Config) -> None:
    """成本最小化。

    成本 = Σ capex_annualised[i] · x_cap[i,z]
         + Σ fuel_cost[t,i,z] · x_out[t,i,z]
         + Σ electricity_price[t] · P_net[t]
         + Σ carbon_price · emission[t]
         + penalty · dispatch_variation  (若启用)

    capex_annualised[i] = capex[i] · CRF(discount_rate, lifetime[i])
    CRF = r(1+r)^n / ((1+r)^n - 1)
    """

def build_emission_objective(model: ConcreteModel, config: Config) -> None:
    """排放最小化。

    排放 = Σ emission_factor[i] · x_out[t,i,z] / efficiency[i]
         + grid_emission_factor · P_grid_import[t]
    """
```

**目标切换**：模型构建时不设目标。`solve()` 在求解前调用对应 builder：
```python
model.del_component("objective")
build_cost_objective(model, config)  # 或 build_emission_objective
```

`dispatch_variation_penalty` 从 `config.optimization` 读取（新增可选字段，默认 0）。

## 6. SolveResult + solve()

```python
@dataclass
class SolveResult:
    status: str                             # "optimal" | "infeasible" | "timeout" | "error"
    objective: float | None = None          # 目标函数值
    solver_time_s: float = 0.0             # HiGHS 求解耗时
    slack_report: dict[str, float] | None = None   # infeasible 时绑定约束 + 松弛量
    dual_values: dict[str, float] | None = None    # optimal 时对偶价格
    termination_condition: str = ""


def solve(
    model: ConcreteModel,
    objective: Literal["cost", "emission"] = "cost",
    solver_timeout_s: int = 600,
) -> SolveResult:
    """求解 LP。幂等——同一 model 可多次调用不同 objective。"""
```

**设计要点**：
- `SolveResult` 零 Pyomo 依赖
- `solve()` 接受 `objective` 参数——目标在求解时设定（D31 决策）
- `solve_with_hydraulic_feedback()` 是 generator——yield 中间状态驱动前端动画（Sprint 4）

## 7. Pareto ε-约束

```python
def run_epsilon_constraint(
    config, input, n_points=20, objective="cost", solver_timeout_s=600,
) -> list[SolveResult]:
    """ε-约束 Pareto 前沿——串行求解。

    流程:
    1. _build_base_model() 一次
    2. solve(model, "emission") → emission_min
    3. solve(model, "cost") → emission_max（无约束最小成本对应的排放）
    4. [emission_min, emission_max] 等距取 n_points 个 ε_k
    5. for ε_k: model.emission_rhs = ε_k; solve(model, "cost")
    6. filter_pareto_set() → 去除非支配解
    """

def filter_pareto_set(results: list[SolveResult]) -> list[SolveResult]:
    """去除非支配解。纯函数，独立可测。"""
```

**Sprint 5 perf 阶段**：串行循环 → `concurrent.futures` 多进程并行（n 个独立 LP，HiGHS 释放 GIL）。

## 8. benchmarks.py

```python
def run_persistence_benchmark(config, input, capacities) -> dict:
    """持续性预测 + 规则调度基线。
    持续性: demand_forecast[t+k] = demand[t]
    规则: merit order —— 按可变成本升序出力。
    """

def compute_gap(lp_result: SolveResult, baseline_result: dict) -> dict:
    """LP vs 基线——成本差、排放差、违规次数。"""
```

- 独立于 LP 模块——零耦合
- 输出被前端 Dashboard 和 LLM 协驾消费

## 9. MPC LP 集成

`control/mpc.py` 复用 `_build_base_model()` + `ModelInput` 48h 子切片：

```python
mpc_input = ModelInput(
    timesteps=full_input.timesteps[t:t+48],
    demand=full_input.demand[t:t+48, :],
    # ... 其他字段同理子切片 ...
)
model = _build_base_model(config, mpc_input, OPERATION_CONSTRAINTS)
# 固定初始 SOC 和 T_indoor 为当前实测值
model.x_soc[0, :, :].fix(current_soc)
```

零约束逻辑重复——MPC 额外需要的是"固定初始状态"工具函数（~15 行）。

## 10. TDD 测试策略

三层测试金字塔：

| 层 | 测试对象 | 示例 |
|----|---------|------|
| **单元** | 每个约束工厂 | 构造最小 model（T=2, Z=1, I=2），调工厂，`assert hasattr(model, "constraint_name")`，固定变量后 `assert pyo.value(constraint.body)` |
| **契约** | `_build_base_model()` + `solve()` | `ModelInput` 人造数据（T=24, Z=2），构建 → `solve()` → 断言 `status == "optimal"` |
| **集成** | 投资 LP + 运行 LP 全管道 | 加载 `config/default.json` → `scenario_to_config()` → `ModelInput` → `build_xxx_model()` → `solve()` → capacity 合理范围 |

**TDD 顺序**（对齐依赖拓扑——`_piecewise.py` 工具工厂已前置完成）：
1. `constraints/` 各文件逐一（除 `_piecewise.py` 已完成）：单测 → 实现 → 通过
2. `_base_model.py`：契约测试
4. `objectives.py`：契约测试——固定变量，手算目标值对比
5. `solver.py`：集成测试——人造数据上 LP 收敛
6. `investment.py` + `operation.py`：集成测试——预设场景端到端

测试文件与源文件平行：`tests/test_constraints/test_capacity.py`。

## 11. 关键决策记录

| # | 决策 | 选择 | DECISIONS.md |
|---|------|------|-------------|
| 1 | 求解器 | HiGHS（纯 LP + SOS2） | CLAUDE.md §7.1 |
| 2 | 热启动 MLP | 先离线训练 (A)，后在线自适应 (B) | — |
| 3 | 约束工厂组合模式 | 注册表 + 显式声明 | D29 |
| 4 | 数据注入接口 | ModelInput dataclass，放 config/（从 optimization/ 迁出） | D30 |
| 5 | 投资/运行 LP 代码共享 | 共享 _build_base_model() + 差异化包装 | D31 |
| 6 | 目标函数切换 | 模型构建与目标分离，solve() 时设定 | D31 |
| 7 | ε-约束 Pareto 求解 | 先串行，perf 阶段并行化 | — |
| 8 | MPC LP 集成 | 复用 _build_base_model() + ModelInput 子切片 | — |
| 9 | retrofit/capture 组织 | 独立文件，放 constraints/ 目录 | D29 |
| 10 | solve() 返回值 | 结构化 SolveResult dataclass | D30 |

## 12. 依赖的推导文档

| # | 推导 | 支撑的 design 节 |
|---|------|-----------------|
| 01 | 分段线性化误差传播 | §3 约束工厂的 SOS2 精度辩护 |
| 02 | ε-约束 Pareto 完备性 | §7 Pareto |
| 03 | 两阶段分解 | §4 投资/运行 LP 架构 |
| 04 | 层级分解误差 | §4 模型构建 |
| 05 | 热启动学习界 | warmstart.py（Sprint 5） |
| 06 | 水力解耦误差 | §4 C4 约束 + §6 solve_with_hydraulic_feedback |
| 07 | 㶲级联涌现 | §3 C6 约束 |
| 08 | 建筑聚合线性性 | §2 ModelInput 需求数组 |
| 17 | 投影 LP 可行性 | §9 MPC 集成 |
| 18 | k-medoids Φ_K 上界 | §4 投资 LP 典型日 |
| 20 | dispatch_variation_penalty（🔲） | §5 objectives.py |
| 21 | CC/TCES 耦合分解（🔲） | coupling.py（Sprint 5–6） |
| 22 | TOU 储热套利（🔲） | §2 ModelInput electricity_price |
| 23 | Pareto 并行加速比（🔲） | §7 perf 阶段 |
| 24 | 跨典型日 SOC 递推（🔲） | §3.1 C13 季调节容量决策 |

---

*optimization/ 设计规格 · 版本 1.3 · 2026-06-19*
