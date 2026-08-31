# ThermaNexus analysis/ — 子系统设计规格

> 版本 1.0 · 2026-06-19 · 后处理指标（纯函数，零 Pyomo 依赖）
> 依赖：config/ · 被依赖：visualization/ + API 层 + LLM 协驾

## 1. 模块结构

```
analysis/
├── __init__.py               # 导出 public API
├── decision.py               # ✅ Pareto knee point（91 行）
├── economics.py              # 🔲 LCOH + 成本分解（~80 行）
├── emissions.py              # 🔲 总排放 + 排放强度（~30 行）
├── metrics.py                # 🔲 capacity_factor + renewable_penetration + storage_utilization（~60 行）
├── sensitivity.py            # 🔲 参数扫描（~40 行）
├── comfort_quality.py        # 🔲 舒适满意度指标——Sprint 4（~30 行）
├── explain.py                # 🔲 决策解释层——dual → 工程语言——Sprint 5（~100 行）
├── exergy.py                 # 🔲 㶲效率分解——Sprint 4（~100 行）
├── capture.py                # 🔲 CC 分析——MAC 曲线 + 热回收分解 + 碳价盈亏平衡——Sprint 5（~120 行）
├── exergy_storage.py         # 🔲 TCES 品位-时间图谱——Sprint 5（~120 行）
└── coupling_diagnostics.py   # 🔲 耦合诊断——Sprint 5–6（~70 行）
```

**架构规则**：analysis/ 不持有 Pyomo model 引用——纯函数：`(result, config) → float | dict | dataclass`。analysis/ 不 import optimization/（R8）或 forge/（R13）。

## 2. 核心接口

### economics.py

```python
@dataclass
class CostBreakdown:
    capex: float          # 年化投资成本 [CNY]
    fuel: float           # 燃料成本 [CNY]
    electricity: float    # 购电成本 [CNY]
    carbon: float         # 碳成本 [CNY]
    total: float          # 总成本 [CNY]

def levelized_cost_of_heat(result: SolveResult, config: Config) -> float:
    """LCOH = total_annual_cost / total_heat_delivered [CNY/MWh]"""

def cost_breakdown(result: SolveResult, config: Config) -> CostBreakdown: ...
```

### emissions.py

```python
def total_emissions(result: SolveResult, config: Config) -> float:  # tCO₂
def emission_intensity(result: SolveResult, config: Config) -> float:  # tCO₂/MWh
```

### metrics.py

```python
def capacity_factor(dispatch: dict, capacities: dict) -> dict[str, float]:  # ∈ [0,1]
def renewable_penetration(dispatch: dict, config: Config) -> float:  # ∈ [0,1]
def storage_utilization(soc_trajectory: dict) -> dict[str, float]:  # ∈ [0,1]
```

### sensitivity.py

```python
def parametric_sweep(
    param_name: str, values: list[float], config: Config, solve_fn: Callable,
) -> list[dict]:
    """参数扫描——返回每参数值的目标函数 + 容量 + 排放。solve_fn 由调用方注入。"""
```

### comfort_quality.py

```python
def comfort_satisfaction_hours(T_indoor: np.ndarray, bounds: tuple[float, float]) -> float:
    """带内小时占比 ∈ [0,1]"""
def temperature_volatility(T_indoor: np.ndarray) -> float:  # σ_T
def overshoot_frequency(T_indoor: np.ndarray, upper_bound: float) -> int:
```

### explain.py

```python
def explain_binding_constraints(result: SolveResult, config: Config) -> list[str]:
    """dual values → binding constraint → 工程语言解释。
    例："工业余热接入容量（当前 30 MW）是限制减碳的主要因素。松弛此约束的边际价值为 42 元/吨 CO₂。"
    """
```

### exergy.py

```python
def exergy_efficiency_by_grade(result, config) -> dict[str, float]:    # high/medium/low
def exergy_efficiency_by_tech(result, config) -> dict[str, float]:     # per technology
def exergy_efficiency_by_period(result, config) -> dict[str, float]:   # monthly/seasonal
```

### capture.py (Sprint 5)

```python
@dataclass
class MACCurve:   # 边际减排成本曲线
    emission: list[float]   # tCO₂
    mac: list[float]        # CNY/tCO₂

def marginal_abatement_cost(pareto_results: list[SolveResult]) -> MACCurve: ...
def heat_recovery_contribution(results_with, results_without) -> HeatRecoveryDecomp: ...
def carbon_break_even(capture_results, economic_params) -> float:
    """CC 全生命周期 NPV=0 的盈亏平衡碳价 [CNY/tCO₂]"""
```

### exergy_storage.py (Sprint 5)

```python
@dataclass
class GradeTimeMatrix:   # 品位-时间矩阵
    high_band: np.ndarray
    medium_band: np.ndarray
    low_band: np.ndarray
    tces_charge: np.ndarray

def grade_time_map(dispatch) -> GradeTimeMatrix: ...
def tces_charging_penalty(dispatch_tces, dispatch_ptes) -> ChargingPenalty: ...
def high_grade_utilization(dispatch) -> HighGradeUtil: ...
```

### coupling_diagnostics.py (Sprint 5–6)

```python
def coupling_strength(lambda_grade: np.ndarray, electricity_price: np.ndarray) -> CouplingReport:
    """耦合强度系数——品位影子价格与电价的统计关联。"""
```

## 3. TDD 测试策略

| 模块 | 测试数（预估） | 关键断言 |
|------|--------------|---------|
| `economics.py` | ~6 | LCOH > 0、cost_breakdown 分量和 = total |
| `emissions.py` | ~4 | emission ≥ 0、intensity ≥ 0 |
| `metrics.py` | ~6 | capacity_factor ∈ [0,1]、renewable_penetration ∈ [0,1] |
| `sensitivity.py` | ~4 | sweep 输出长度 = len(values)、目标单调性 |
| `comfort_quality.py` | ~4 | satisfaction ∈ [0,1]、σ_T > 0 |
| `explain.py` | ~4 | 输出非空字符串列表 |
| `exergy.py` | ~5 | efficiency_by_grade 分量和 = 1 |
| `capture.py` | ~5 | MAC 曲线单调递增、break_even > 0 |
| `exergy_storage.py` | ~4 | grade_time_map bands 覆盖全部时段 |
| `coupling_diagnostics.py` | ~4 | 耦合系数 ∈ [−1, 1] |

**覆盖率目标**：≥90%（纯函数——输入确定则输出确定，路径有限）。

---

*analysis/ 设计规格 · 版本 1.0 · 2026-06-19*
