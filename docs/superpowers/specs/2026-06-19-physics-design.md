# ThermaNexus physics/ — 子系统设计规格

> 版本 1.2 · 2026-06-19 · 物理组件模型（纯物理计算，零 Pyomo 依赖）——piecewise 重构已前置完成；补全缺失 dataclass 定义
> 依赖：config/ · 被依赖：optimization/ + data/ + forge/

## 1. 模块结构与依赖

```
physics/
├── __init__.py          # 导出 public API
├── building.py          # ✅ 1R1C 建筑热模型（383 行）
├── piecewise.py         # ✅ 分段线性化纯数据类——build_constraints() 已迁出（~160 行，零 Pyomo）
├── heat_source.py       # 🔲 热源 ABC + 8 子类
├── storage.py           # 🔲 储热 ABC + 5 子类
├── network.py           # 🔲 一次管网：PipeSegment + DistrictHeatingNetwork
├── distribution.py      # 🔲 二次管网：SecondaryNetwork
└── capture_unit.py      # 🔲 碳捕集单元
```

**依赖拓扑**：

```
config/          ← 零内部依赖
    ↓
physics/         ← 仅依赖 config/（Pydantic models）+ NumPy
    ↓
data/            ← 依赖 config/ + physics/
optimization/    ← 依赖 config/ + physics/
```

**硬规则**：
- physics/ 不 import optimization/（R6）——物理模型不依赖 LP 形式
- physics/ 不 import Pyomo——纯物理计算，所有 `build_constraints()` 迁入 optimization/constraints/
- physics/ 提供结构化系数（dataclass），optimization/ 将它们写入 Pyomo Param/Var/Constraint

## 2. heat_source.py — 热源 ABC + 8 子类

```python
class HeatSource(ABC):
    """热源物理模型基类——纯物理计算，零 Pyomo 依赖。"""
    name: str
    grade: Literal["high", "medium", "low"]
    source_type: Literal["existing", "new", "must_run"]

    @abstractmethod
    def efficiency(self, T_ambient: float | None = None,
                   T_supply: float | None = None) -> float: ...

    def max_load(self, T_ambient: float | None = None) -> float:
        """最大出力 [MW]。热泵可含环境温度折减。"""

    def min_load(self) -> float:
        """最低稳定出力 [MW]。"""

    def ramp_rate(self) -> float:
        """爬坡率 [MW/h]——max_load × ramp_rate_pct_per_h。"""

    def feasible_region(self) -> ConvexHull | None:
        """CHP 电-热可行域。非 CHP 返回 None。"""

    def emission_factor(self) -> float:
        """直接碳排放因子 [tCO₂/MWh fuel]。"""

    def fuel_type(self) -> str | None:
        """燃料标识符，无燃料源返回 None。"""
```

**子类覆盖矩阵**（8 类，每子类 ~20–40 行）：

| 子类 | 覆盖方法 |
|------|---------|
| `CoalCHP` | `feasible_region()` → 凸多边形, `ramp_rate()` → 3%/h, `efficiency()` → 0.85 |
| `GasBoiler` | `ramp_rate()` → 50%/h, `min_load()` → 10% |
| `AirSourceHP` | `efficiency(T_amb, T_supply)` → 2D SOS2 网格, `max_load(T_ambient)` → Bischi 2014 线性折减 |
| `WaterSourceHP` | `efficiency(T_amb)` → 1D COP 曲线, `ramp_rate()` → 20%/h |
| `SolarThermal` | `max_load()` → 依赖 I_solar[t] + HWB 方程 |
| `IndustrialWaste` | `max_load()` → 工业时间表约束 |
| `BiomassBoiler` | `emission_factor()` → 0（碳中性） |
| `ElectricBoiler` | `efficiency()` → 0.99, `ramp_rate()` → 100%/h |

**工厂方法**：`HeatSource.from_params(params: SourceParams) -> HeatSource`——根据 `source_type` 自动选择子类。新增热源类型时仅需添一个子类 + 注册到工厂，不改已有代码。

**Bischi 环境温度折减**：`max_load(T_ambient) = max_load × (1 − k × max(0, T_ref − T_ambient))`。`k` 从 `SourceParams` 读取（默认 0），默认无折减。

## 3. storage.py — 储热 ABC + 5 子类

```python
class ThermalStorage(ABC):
    """储热物理模型基类——纯物理计算，零 Pyomo 依赖。"""

    rte: float
    self_discharge_rate_per_h: float
    c_rate: float | None       # None = 无速率限制（跨季节储热）

    def soc_recurrence_coeffs(self) -> SOCRecurrenceCoeffs:
        """SOC 递推系数 (α, β, γ):
        SOC[t+1] = α·SOC[t] + β·charge[t] − γ·discharge[t]
        α = 1 − σ, β = √(rte), γ = 1/√(rte)
        """

    def soc_bounds(self, capacity_mwh: float) -> tuple[float, float]:
        """SOC 可行范围 (min, max) [MWh]。默认 (0, capacity_mwh)。"""

    def min_charge_source_temp_C(self) -> float | None:
        """充电所需热源最低温度 [°C]。TCES 返回 150，其余返回 None。"""

    def max_storage_capacity_mwh(self, params: StorageParams) -> float: ...
```

**子类**（5 类，每子类 ~15–25 行）：

| 子类 | 特殊属性 |
|------|---------|
| `TankStorage` | c_rate=0.3, σ=0.2%/h, rte=0.88 |
| `PitStorage` | c_rate=None, σ=0.03–0.05%/h, rte=0.62–0.75 |
| `BoreholeStorage` | c_rate=None, σ=0.02–0.03%/h, rte≈0.70 |
| `AquiferStorage` | c_rate=0.2, σ=0.03–0.05%/h, rte=0.60–0.80 |
| `ThermochemicalStorage` | `min_charge_source_temp_C()` → 150, σ≈0.01%/h, rte=0.75 |

工厂方法：`ThermalStorage.from_params(params: StorageParams) -> ThermalStorage`。

## 4. network.py — 一次管网

```python
@dataclass
class PipeSegment:
    """单管段物理模型——纯物理计算，零 Pyomo 依赖。"""
    from_node: str
    to_node: str
    length_m: float
    diameter_mm: float
    is_existing: bool

    # 可选动态特性（D32 决策）
    transport_delay_h: float = 0.0
    thermal_inertia_enabled: bool = False
    R_conv: float | None = None       # 对流热阻 [K/W]
    C_pipe: float | None = None       # 管壁热容 [J/K]
    R_insul: float | None = None      # 保温层热阻 [K/W]

    def heat_loss_coeff(self, network_params: NetworkParams) -> float:
        """热损系数 k = U·π·D/(ṁ·cp) [1/m]"""

    def pressure_loss_coeff(self) -> float:
        """压损系数 R = 8f/(ρ·π²·D⁵) [Pa·s²/kg²·m]"""

    def thermal_inertia_coeffs(self) -> ThermalInertiaCoeffs | None:
        """热惰性 RC 参数 (R_eff, C_eff)，未启用时返回 None。与 1R1C 同构。"""

    def delay_timesteps(self, time_resolution_h: float = 1.0) -> int:
        """传输延迟 d = ceil(τ_res / Δt)，delay_h=0 时返回 0"""


class DistrictHeatingNetwork:
    """一次管网图拓扑 + 物理计算。纯物理模型，零 Pyomo。"""

    def __init__(self, config: NetworkConfig, network_params: NetworkParams): ...

    pipes: dict[tuple[str, str], PipeSegment]
    nodes: list[str]
    adjacency: dict[str, list[str]]

    def hydraulic_feasibility(
        self, flows: dict[tuple[str, str], float]
    ) -> HydraulicFeasibilityReport:
        """给定各管段流量 [kg/s]，检查压损 ≤ 泵扬程。"""

    def pump_power(self, flows: dict) -> float:
        """P_pump = Σ ΔP_i · Q_i / η_pump [MW]"""
```

**关键设计**：
- 四个物理效应（热损/压损/延迟/热惰性）全是纯数学计算——系数 → 系数数组
- `thermal_inertia_enabled` 默认 False（D32：阈值 3km 推荐启用，但不硬编码在代码中）
- `transport_delay_h` 和 `thermal_inertia_enabled` 从 `PipeDef` JSON 配置读取
- `DistrictHeatingNetwork` 从 `config.spatial.network` 构造

## 5. distribution.py — 二次管网

```python
class SecondaryNetwork:
    """二次管网——树或图拓扑。纯物理计算，零 Pyomo 依赖。"""

    def __init__(self, zone_id: str, clusters: list[BuildingCluster],
                 entry_nodes: list[str]): ...

    entry_nodes: list[str]                          # 热源接入点（≥1）
    nodes: list[str]
    pipe_segments: dict[tuple[str, str], PipeSegment]  # 复用 PipeSegment

    @property
    def is_tree(self) -> bool:
        """单入口 → 树拓扑（流向固定）；多入口 → 图拓扑（节点流平衡）。"""
        return len(self.entry_nodes) == 1

    def parent_child_order(self) -> list[tuple[str, str]] | None:
        """BFS 遍历 → 父→子边有序列表。非树返回 None。"""

    def node_flow_balance(self) -> dict[str, list[str]]:
        """各节点的流入边/流出边列表。"""
```

**关键设计**：
- `is_tree` 是属性——取决于构造时 `entry_nodes` 长度，不依赖运行时判断
- `_tree.py` 约束工厂读取 `is_tree` 选择树 LP（方向固定）或图 LP（节点流平衡）
- `pipe_segments` 复用 `PipeSegment`——二次管网与一次网共享同一物理模型
- 不包含 `leaf_demand_bounds()`——时序需求从 `ModelInput.demand[:, zone_id]` 直接读取
- MST 热力站选址 `suggest_substation_location()` 归属 `forge/siting.py`（组合优化，非物理计算）

## 6. capture_unit.py — 碳捕集单元

```python
class CarbonCaptureUnit:
    """MEA 吸收法碳捕集——纯物理计算，零 Pyomo 依赖。"""

    capture_rate: float = 0.90
    regeneration_heat_GJ_per_tCO2: float = 3.0
    electricity_MWh_per_tCO2: float = 0.30
    heat_recovery_fraction: float = 0.65     # Beiron 2023

    def heat_demand_mw(self, co2_captured_t: float) -> float:
        """再生热需求 [MW] = co2_captured · regen_heat / 3.6"""

    def electricity_demand_mw(self, co2_captured_t: float) -> float: ...
    def recovered_heat_mw(self, co2_captured_t: float) -> float:
        """回热至一次网 [MW] = heat_demand · heat_recovery_fraction"""
```

## 7. 共享 dataclass — physics/ 包的公共类型

三个 dataclass 被多个 physics 模块使用，定义在各自使用它们的模块中，此处统一列出以消除引用歧义。

### SOCRecurrenceCoeffs（storage.py 导出，被 constraints/_storage.py 消费）

```python
@dataclass
class SOCRecurrenceCoeffs:
    """储热 SOC 递推公式系数。
    SOC[t+1] = alpha * SOC[t] + beta * charge[t] - gamma * discharge[t]
    """
    alpha: float   # 自放热衰减因子：1 - sigma * dt
    beta: float    # 充电效率因子：sqrt(rte)
    gamma: float   # 放电效率因子：1/sqrt(rte)
```

### HydraulicFeasibilityReport（network.py 导出，被 solver.py 消费）

```python
@dataclass
class HydraulicFeasibilityReport:
    """管网水力可行性检查报告。"""
    is_feasible: bool                               # 所有管段压损 ≤ 泵扬程
    violating_pipes: dict[tuple[str, str], float]    # {(from, to): 超出扬程的压降 [m]}
    total_pump_power_mw: float                       # 总泵功率 [MW]
```

### ThermalInertiaCoeffs（network.py 导出，被 constraints/_network.py 消费）

```python
@dataclass
class ThermalInertiaCoeffs:
    """管段热惰性 RC 参数——与 1R1C 建筑模型同构。"""
    R_eff: float   # 等效热阻（对流 + 保温层）[K/W]
    C_eff: float   # 等效热容（管壁 + 管内水）[J/K]
```

这三个 dataclass 均为纯数据结构——零 Pyomo 依赖，零方法或仅含简单的 `__post_init__` 校验。

## 8. piecewise.py — 已完成重构

**状态**：piecewise 重构已于本 spec 实现前单独执行（见 [2026-06-19-piecewise-refactor.md](2026-06-19-piecewise-refactor.md)）。当前 `physics/piecewise.py`（~160 行）仅含 5 个纯数据类——零 Pyomo 依赖。5 个 `build_constraints()` 方法已迁入 `optimization/constraints/_piecewise.py`。

## 9. TDD 测试策略

**单元测试**：每个 physics 类测试纯物理计算——给定输入 → 断言输出数值。零 Pyomo/HiGHS 依赖，秒级完成。

| 模块 | 测试数（预估） | 示例断言 |
|------|--------------|---------|
| `heat_source.py` | ~25 | `AirSourceHP.efficiency(-10, 75)` 在 Carnot/Lorenz 理论界限内 |
| `storage.py` | ~15 | `TankStorage().soc_recurrence_coeffs()` → (0.998, 0.938, 1.066) |
| `network.py` | ~20 | `PipeSegment(L=1000, D=500).heat_loss_coeff(params)` → 匹配 C1 推导公式 |
| `distribution.py` | ~12 | `SecondaryNetwork(n_entries=1).is_tree` → True |
| `capture_unit.py` | ~6 | `unit.recovered_heat_mw(1.0)` → 匹配 G1 推导公式 |
| `piecewise.py` | ~20（已完成重构） | 纯数据类测试；约束测试已迁至 `tests/test_constraints/test_piecewise.py` |

**TDD 顺序**（对齐依赖拓扑——piecewise 重构已前置完成）：
1. `heat_source.py`——单测 → 实现 → 通过
2. `storage.py`
3. `network.py`
4. `distribution.py`
5. `capture_unit.py`

**覆盖率目标**：≥90%（纯物理模块，计算路径有限且可枚举）。

## 10. 关键决策记录

| # | 决策 | 选择 | DECISIONS.md |
|---|------|------|-------------|
| 1 | physics 纯物理边界 | 物理模块零 Pyomo，约束逻辑在 optimization/ | — |
| 2 | physics→optimization 边界 | physics 提供结构化系数 dataclass，optimization 写入 Pyomo | — |
| 3 | 热源多态 | ABC + 8 子类 + 工厂方法 | — |
| 4 | 储热多态 | ABC + 5 子类 + 工厂方法（与热源一致） | — |
| 5 | 管段建模 | 单一 PipeSegment + 可选热惰性参数，阈值 3km 配置推荐 | D32 |
| 6 | piecewise.py 重构 | 一次性迁出 `build_constraints()` → optimization/constraints/_piecewise.py | — |
| 7 | distribution.py 二次管网 | 统一 SecondaryNetwork 类，is_tree 属性区分树/图 | — |
| 8 | MST 热力站选址归属 | `suggest_substation_location()` → forge/siting.py | — |

## 11. 依赖的推导文档

| # | 推导 | 支撑的模块 |
|---|------|----------|
| A1–A4 | 建筑 1R1C + 原型参数 + 反向潮流 + 误差上界 | `building.py` |
| A5 🔲 | 1R1C 朝向分解 | `building.py` 扩展 |
| B1–B5 | 热泵 COP / CHP 可行域 / 太阳能 / 燃烧源 / 余热+电锅炉 | `heat_source.py` |
| B6 🔲 | 热泵环境温度折减 | `heat_source.py` |
| C1–C4 | 管段热损 / 压损 / 水力 / 分布树 | `network.py`, `distribution.py` |
| C5–C6 🔲 | 管段热惰性 / 传输延迟 | `network.py` |
| D1–D2 | 储热能量平衡 / 热化学 | `storage.py` |
| E1–E2 | 供暖曲线 / 㶲基础 | `heat_source.py` (feasible_region / T_supply) |
| F1 | 气象数据模型 | `building.py` (solar_gain) |
| G1 | 碳捕集 | `capture_unit.py` |
| H1 | 管段成本经济学 | `network.py` (管径→成本映射) |

---

*physics/ 设计规格 · 版本 1.2 · 2026-06-19*
