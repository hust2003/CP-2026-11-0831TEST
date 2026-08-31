# piecewise.py 重构——build_constraints() 迁出

> 版本 1.0 · 2026-06-19 · 一次性迁移：physics/ 零 Pyomo
> 依赖：physics/piecewise.py（当前 279 行）→ optimization/constraints/_piecewise.py（新建 ~150 行）

## 1. 背景

当前 `physics/piecewise.py` 的 5 个类各含 `build_constraints(model, ...)` 方法——全部操作 Pyomo Var/Constraint。按 physics/ 纯物理边界（physics/ 零 Pyomo），这些方法需迁入 `optimization/constraints/`。迁移后 `piecewise.py` 保留纯数据类，~160 行。

## 2. 迁移清单

| physics/piecewise.py 当前类 | 保留在 physics/ | 迁入 optimization/constraints/_piecewise.py |
|----------------------------|----------------|------------------------------------------|
| `PiecewiseLinear1D` | ✅ 断点坐标 + `evaluate()` | `add_piecewise_1d_constraints(model, ...)` |
| `PiecewiseLinear2D` | ✅ 网格点 + `evaluate()` | `add_piecewise_2d_constraints(model, ...)` |
| `ConvexHull` | ✅ 顶点数组 + `contains()` | `add_convex_hull_constraints(model, ...)` |
| `SegmentedPipe` | ✅ 段数 + 分段长度 + `outlet_temp()` | `add_segmented_pipe_constraints(model, ...)` |
| `TwoNodeStorage` | ✅ V_hot, V_cold + `avg_temperature()` | `add_two_node_storage_constraints(model, ...)` |

## 3. 目标文件结构

### physics/piecewise.py（重构后 ~160 行）

```python
"""分段线性化纯数据类——断点、凸包、分段管段、双节点储热。零 Pyomo 依赖。"""
from dataclasses import dataclass
import numpy as np

@dataclass
class PiecewiseLinear1D:
    x_breakpoints: np.ndarray
    y_breakpoints: np.ndarray
    def evaluate(self, x: float) -> float: ...

@dataclass
class PiecewiseLinear2D:
    x_breakpoints: np.ndarray
    y_breakpoints: np.ndarray
    z_values: np.ndarray   # shape (n_x, n_y)
    def evaluate(self, x: float, y: float) -> float: ...

@dataclass
class ConvexHull:
    vertices: np.ndarray   # shape (n, 2) — [(P_e, P_h), ...]
    def contains(self, p_e: float, p_h: float) -> bool: ...

@dataclass
class SegmentedPipe:
    n_segments: int
    segment_lengths: np.ndarray   # shape (n_segments,)
    def outlet_temp(self, T_in: float, T_ground: float, k: float) -> float:
        """首段入口 T_in → 逐段热损递推 → 末段出口温度。"""

@dataclass
class TwoNodeStorage:
    V_hot: float     # 热水体积 [m³]
    V_cold: float    # 冷水体积 [m³]
    def avg_temperature(self, T_hot: float, T_cold: float) -> float: ...
```

### optimization/constraints/_piecewise.py（新建 ~150 行）

```python
"""分段线性化约束工厂——注册到 ConstraintRegistry。"""

from thermanexus.physics.piecewise import (
    PiecewiseLinear1D, PiecewiseLinear2D, ConvexHull, SegmentedPipe, TwoNodeStorage,
)
from ._registry import register

@register("piecewise_1d")
def add_piecewise_1d_constraints(model, config, input) -> None:
    """将 PiecewiseLinear1D 的 SOS2 约束写入 Pyomo model。"""
    # SOS2: y_var = Σ λ_k · y_k; x_var = Σ λ_k · x_k; Σ λ_k = 1; SOS2(λ)

@register("piecewise_2d")
def add_piecewise_2d_constraints(model, config, input) -> None: ...

@register("convex_hull")
def add_convex_hull_constraints(model, config, input) -> None:
    """CHP 可行域: A · [P_e, P_h] ≤ b。"""

@register("segmented_pipe")
def add_segmented_pipe_constraints(model, config, input) -> None: ...

@register("two_node_storage")
def add_two_node_storage_constraints(model, config, input) -> None: ...
```

## 4. 迁移步骤

1. **新建** `optimization/constraints/_piecewise.py`——从 `physics/piecewise.py` 复制 5 个 `build_constraints()` 方法体，包装为注册工厂
2. **修改** `physics/piecewise.py`——删除 5 个 `build_constraints()` 方法，删除 `import pyomo`，`evaluate()` 和 `contains()` 和 `outlet_temp()` 切换为纯 NumPy
3. **更新** `physics/__init__.py`——删除 Pyomo 相关 import（如有），确认导出的 5 个 dataclass 不含 Pyomo 引用
4. **更新** `optimization/constraints/__init__.py`——import `_piecewise` 模块（触发 `@register` 自动注册）
5. **更新** `tests/test_piecewise.py`——删除 `build_constraints()` 相关测试（28 个中的 ~8 个），保留纯数据测试（~20 个）。`build_constraints` 的新测试在 `tests/test_constraints/test_piecewise.py`
6. **新建** `tests/test_constraints/test_piecewise.py`——从旧的 `test_piecewise.py` 迁移约束相关测试，适配新的工厂函数签名
7. **验证**：
   - `uv run pytest tests/test_piecewise.py -v` → 全部绿（纯数据测试）
   - `uv run pytest tests/test_constraints/test_piecewise.py -v` → 全部绿（约束工厂测试）
   - `uv run ruff check thermanexus/physics/piecewise.py` → 零 Pyomo import
   - `uv run pytest --cov=thermanexus --cov-fail-under=80` → 覆盖率保持

## 5. 影响范围

| 文件 | 变更 |
|------|------|
| `physics/piecewise.py` | 279→~160 行，删 ~120 行 `build_constraints()` |
| `optimization/constraints/_piecewise.py` | **新建** ~150 行 |
| `optimization/constraints/__init__.py` | 加 1 行 import |
| `physics/__init__.py` | 微调——确认无 Pyomo 导入 |
| `tests/test_piecewise.py` | 删 ~8 约束测试，保留 ~20 纯数据测试 |
| `tests/test_constraints/test_piecewise.py` | **新建** ~8 测试（迁移 + 适配） |

## 6. 约束工厂注册名

| 工厂函数 | 注册名 | 激活于 |
|---------|--------|--------|
| `add_piecewise_1d_constraints` | `piecewise_1d` | 按需——由其他约束工厂间接调用（非独立激活） |
| `add_piecewise_2d_constraints` | `piecewise_2d` | 同上 |
| `add_convex_hull_constraints` | `convex_hull` | 同上 |
| `add_segmented_pipe_constraints` | `segmented_pipe` | 同上 |
| `add_two_node_storage_constraints` | `two_node_storage` | 同上 |

这些工厂是**工具工厂**——不在 `INVESTMENT_CONSTRAINTS` 或 `OPERATION_CONSTRAINTS` 列表中直接激活，而是由其他工厂（如 `_network.py` 的 C4 调用 `segmented_pipe`，`_storage.py` 的 C3 调用 `two_node_storage`）作为子例程调用。注册到 registry 使它们可被独立测试和替换。

---

*piecewise 重构 spec · 版本 1.0 · 2026-06-19*
