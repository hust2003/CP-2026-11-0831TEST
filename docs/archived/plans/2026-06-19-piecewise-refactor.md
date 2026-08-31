# piecewise.py 重构 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将 `physics/piecewise.py` 的 5 个 `build_constraints()` 方法迁入 `optimization/constraints/_piecewise.py`，使 physics/ 零 Pyomo 依赖。

**Architecture:** 一次性迁移——新建 `_piecewise.py`（5 个注册工厂函数），删 `piecewise.py` 中 ~120 行 Pyomo 代码，保留 5 个纯数据 dataclass（~160 行）。约束测试从 `tests/test_piecewise.py` 迁入 `tests/test_constraints/test_piecewise.py`。

**Tech Stack:** Python 3.14, Pyomo, pytest, ruff

---

### Task 1: 新建 `optimization/constraints/` 包骨架

**Files:**
- Create: `thermanexus/optimization/constraints/__init__.py`
- Create: `thermanexus/optimization/constraints/_registry.py`

- [ ] **Step 1: 创建 `_registry.py`**

```python
"""约束工厂注册表——装饰器注册 + 按名调度。"""

from collections.abc import Callable

# 每个工厂签名: (model, config, input) -> None
ConstraintFactory = Callable[..., None]

CONSTRAINT_REGISTRY: dict[str, ConstraintFactory] = {}


def register(name: str):
    """装饰器：将约束工厂注册到全局注册表。"""

    def decorator(fn: ConstraintFactory) -> ConstraintFactory:
        CONSTRAINT_REGISTRY[name] = fn
        return fn

    return decorator


def dispatch(model, config, model_input, constraint_names: list[str]) -> None:
    """按名调度——仅激活 constraint_names 中声明的约束。

    Raises
    ------
    KeyError
        若 constraint_name 未注册。
    """
    for name in constraint_names:
        CONSTRAINT_REGISTRY[name](model, config, model_input)
```

- [ ] **Step 2: 创建 `__init__.py`**

```python
"""约束工厂包——注册表 + 工具工厂 + 核心工厂。

导入每个工厂模块即触发 ``@register`` 装饰器完成注册。
新增工厂文件时在此添加 import。
"""

from thermanexus.optimization.constraints._registry import (
    CONSTRAINT_REGISTRY,
    register,
    dispatch,
)

# 工厂模块——导入即注册（按需增量添加）
import thermanexus.optimization.constraints._piecewise  # noqa: F401  5 个工具工厂

__all__ = ["CONSTRAINT_REGISTRY", "register", "dispatch"]
```

- [ ] **Step 3: 验证导入（预期失败——`_piecewise` 尚未创建）**

Run: `uv run python -c "from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY; print('OK')"`
Expected: ImportError (no `_piecewise` yet — 这是预期行为，Task 2 创建后解决)

- [ ] **Step 4: Commit**

```bash
git add thermanexus/optimization/constraints/__init__.py thermanexus/optimization/constraints/_registry.py
git commit -m "feat: add optimization/constraints/ package skeleton with registry"
```

---

### Task 2: 新建 `optimization/constraints/_piecewise.py`（5 个注册工厂）

**Files:**
- Create: `thermanexus/optimization/constraints/_piecewise.py`

- [ ] **Step 1: 写入完整文件**

```python
"""分段线性化约束工厂——5 个工具工厂，由其他约束工厂间接调用。

从 ``thermanexus.physics.piecewise`` 迁入。纯 Pyomo 约束构建——不包含
物理计算（物理计算保留在 physics/piecewise.py 的纯数据类中）。

所有工厂注册到 ``CONSTRAINT_REGISTRY``，作为工具工厂（不在
INVESTMENT_CONSTRAINTS / OPERATION_CONSTRAINTS 列表中直接激活，
而是由其他工厂作为子例程调用）。注册使它们可被独立测试和替换。
"""

import math

from thermanexus.optimization.constraints._registry import register
from thermanexus.physics.piecewise import (
    PiecewiseLinear1D,
    PiecewiseLinear2D,
    ConvexHull,
    SegmentedPipe,
    TwoNodeStorage,
)


@register("piecewise_1d")
def add_piecewise_1d_constraints(model, config, model_input) -> None:
    """1D SOS2 约束——从 PiecewiseLinear1D 对象写入 Pyomo model。

    调用方式：由其他约束工厂（如 _supply_temp.py C6）在需要时调用。
    此工厂期望 model 上已有分段线性化所需的对象作为属性：
        model._pwl_1d_objects: list[PiecewiseLinear1D]
        model._pwl_1d_x_vars: list[pyo.Var]   # 输入变量
        model._pwl_1d_y_vars: list[pyo.Var]   # 输出变量
        model._pwl_1d_lambdas: list[list[pyo.Var]]  # SOS2 权重
    """
    if not hasattr(model, "_pwl_1d_objects"):
        return
    for idx, (pwl, x_var, y_var, lam) in enumerate(
        zip(
            model._pwl_1d_objects,
            model._pwl_1d_x_vars,
            model._pwl_1d_y_vars,
            model._pwl_1d_lambdas,
        )
    ):
        n = len(pwl.breakpoints)
        setattr(
            model,
            f"_pwl_1d_sum_{idx}",
            sum(lam[i] for i in range(n)) == 1.0,
        )
        setattr(
            model,
            f"_pwl_1d_x_{idx}",
            sum(lam[i] * pwl.breakpoints[i] for i in range(n)) == x_var,
        )
        setattr(
            model,
            f"_pwl_1d_y_{idx}",
            sum(lam[i] * pwl.values[i] for i in range(n)) == y_var,
        )


@register("piecewise_2d")
def add_piecewise_2d_constraints(model, config, model_input) -> None:
    """2D SOS2 双线性网格约束。

    此工厂期望 model 上已有：
        model._pwl_2d_objects: list[PiecewiseLinear2D]
        model._pwl_2d_x_vars: list[pyo.Var]
        model._pwl_2d_y_vars: list[pyo.Var]
        model._pwl_2d_z_vars: list[pyo.Var]
        model._pwl_2d_lambdas: list[list[list[pyo.Var]]]  # [obj][i][j]
    """
    if not hasattr(model, "_pwl_2d_objects"):
        return
    for idx, (pwl, x_var, y_var, z_var, lam) in enumerate(
        zip(
            model._pwl_2d_objects,
            model._pwl_2d_x_vars,
            model._pwl_2d_y_vars,
            model._pwl_2d_z_vars,
            model._pwl_2d_lambdas,
        )
    ):
        nx, ny = pwl.nx, pwl.ny
        setattr(
            model,
            f"_pwl_2d_sum_{idx}",
            sum(sum(lam[i][j] for j in range(ny)) for i in range(nx)) == 1.0,
        )
        setattr(
            model,
            f"_pwl_2d_x_{idx}",
            sum(sum(lam[i][j] * pwl.x_breakpoints[i] for j in range(ny)) for i in range(nx))
            == x_var,
        )
        setattr(
            model,
            f"_pwl_2d_y_{idx}",
            sum(sum(lam[i][j] * pwl.y_breakpoints[j] for j in range(ny)) for i in range(nx))
            == y_var,
        )
        setattr(
            model,
            f"_pwl_2d_z_{idx}",
            sum(sum(lam[i][j] * pwl.z_values[i][j] for j in range(ny)) for i in range(nx))
            == z_var,
        )


@register("convex_hull")
def add_convex_hull_constraints(model, config, model_input) -> None:
    """CHP 电-热可行域凸多边形约束。

    此工厂期望 model 上已有：
        model._convex_hulls: list[ConvexHull]
        model._chp_P_e: list[pyo.Var]   # 电出力变量
        model._chp_P_h: list[pyo.Var]   # 热出力变量
    """
    if not hasattr(model, "_convex_hulls"):
        return
    for hull_idx, (hull, P_e, P_h) in enumerate(
        zip(model._convex_hulls, model._chp_P_e, model._chp_P_h)
    ):
        for k, (row, rhs) in enumerate(zip(hull.A, hull.b)):
            constraint = row[0] * P_e + row[1] * P_h <= rhs
            setattr(model, f"_chp_hull_{hull_idx}_{k}", constraint)


@register("segmented_pipe")
def add_segmented_pipe_constraints(model, config, model_input) -> None:
    """分段管段热损约束。

    此工厂期望 model 上已有：
        model._segmented_pipes: list[SegmentedPipe]
        model._pipe_T_in: list[pyo.Var]
        model._pipe_T_out: list[pyo.Var]
        model._pipe_T_segments: list[list[pyo.Var]]  # [pipe][n_segments+1]
    """
    if not hasattr(model, "_segmented_pipes"):
        return
    for p_idx, (pipe, T_in, T_out, T_seg) in enumerate(
        zip(
            model._segmented_pipes,
            model._pipe_T_in,
            model._pipe_T_out,
            model._pipe_T_segments,
        )
    ):
        L_seg = pipe.length_m / pipe.n_segments
        k_eff = pipe.heat_loss_coeff * L_seg
        alpha = 1.0 - math.exp(-k_eff) if k_eff > 1e-6 else k_eff
        for i in range(pipe.n_segments):
            seg_constraint = (
                T_seg[i + 1]
                == T_seg[i] - alpha * (T_seg[i] - pipe.ground_temp)
            )
            setattr(model, f"_pipe_seg_{p_idx}_{i}", seg_constraint)
        setattr(model, f"_pipe_T_in_{p_idx}", T_in == T_seg[0])
        setattr(model, f"_pipe_T_out_{p_idx}", T_out == T_seg[-1])


@register("two_node_storage")
def add_two_node_storage_constraints(model, config, model_input) -> None:
    """双节点储热温度分层约束。

    此工厂期望 model 上已有：
        model._two_node_storages: list[TwoNodeStorage]
        model._storage_E: list[pyo.Var]
        model._storage_V_hot: list[pyo.Var]
        model._storage_V_cold: list[pyo.Var]
    """
    if not hasattr(model, "_two_node_storages"):
        return
    rho_cp = 4.18  # MJ/(m³·K) for water
    for s_idx, (storage, E, V_hot, V_cold) in enumerate(
        zip(
            model._two_node_storages,
            model._storage_E,
            model._storage_V_hot,
            model._storage_V_cold,
        )
    ):
        setattr(
            model,
            f"_storage_energy_{s_idx}",
            E == rho_cp * (V_hot * storage.T_hot + V_cold * storage.T_cold),
        )
        setattr(
            model,
            f"_storage_volume_{s_idx}",
            V_hot + V_cold == storage.V_total,
        )
```

- [ ] **Step 2: 验证导入——`__init__.py` 自动触发注册**

Run: `uv run python -c "
from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
for name in ['piecewise_1d', 'piecewise_2d', 'convex_hull', 'segmented_pipe', 'two_node_storage']:
    assert name in CONSTRAINT_REGISTRY, f'{name} not registered'
    print(f'{name}: registered')
print('All 5 factories registered — via __init__.py auto-import')
"`
Expected: All 5 factories registered — via __init__.py auto-import

- [ ] **Step 3: Commit**

```bash
git add thermanexus/optimization/constraints/_piecewise.py thermanexus/optimization/constraints/__init__.py
git commit -m "feat: add piecewise constraint factories (5 registered utility factories)"
```

---

### Task 3: 从 `physics/piecewise.py` 删除 `build_constraints()` 方法

**Files:**
- Modify: `thermanexus/physics/piecewise.py`

- [ ] **Step 1: 重写 `piecewise.py`——删 Pyomo 相关代码**

将文件内容替换为以下（保留 5 个纯数据 dataclass，移除 Pyomo import 和 `build_constraints` 方法，新增 `evaluate()` / `contains()` / `outlet_temp()` / `avg_temperature()` 纯方法）：

```python
"""分段线性化纯数据类。

统一处理热力系统中的非线性关系——断点坐标、凸包顶点、分段管段参数、
双节点储热参数。零 Pyomo 依赖。纯物理计算。

LP 约束构建已迁入 ``thermanexus.optimization.constraints._piecewise``。

Classes:
    PiecewiseLinear1D — 单变量分段线性函数 y = f(x)
    PiecewiseLinear2D — 双变量分段双线性函数 z = f(x, y)
    ConvexHull        — 热电可行域凸多边形约束
    SegmentedPipe     — 分段管段热损模型
    TwoNodeStorage    — 双节点储热温度分层模型
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


@dataclass
class PiecewiseLinear1D:
    """Single-variable piecewise linear function using SOS2.

    Given breakpoints (x_0, ..., x_n) and values (y_0, ..., y_n),
    models y = f(x) as a convex combination of adjacent breakpoints.

    Usage:
        pwl = PiecewiseLinear1D(
            breakpoints=[-20, -10, 0, 10, 20],
            values=[2.0, 2.5, 3.2, 3.8, 4.5],
        )
        cop = pwl.evaluate(T_ambient)
    """

    breakpoints: list[float]
    values: list[float]

    def __post_init__(self) -> None:
        if len(self.breakpoints) != len(self.values):
            raise ValueError("breakpoints and values must have same length")
        if len(self.breakpoints) < 2:
            raise ValueError("need at least 2 breakpoints")

    def evaluate(self, x: float) -> float:
        """Evaluate the piecewise linear function at x.

        Linear interpolation between enclosing breakpoints.
        Extrapolation clamps to endpoint values.
        """
        if x <= self.breakpoints[0]:
            return self.values[0]
        if x >= self.breakpoints[-1]:
            return self.values[-1]
        for i in range(len(self.breakpoints) - 1):
            if self.breakpoints[i] <= x <= self.breakpoints[i + 1]:
                t = (x - self.breakpoints[i]) / (
                    self.breakpoints[i + 1] - self.breakpoints[i]
                )
                return self.values[i] + t * (self.values[i + 1] - self.values[i])
        return self.values[-1]  # unreachable; safety fallback


@dataclass
class PiecewiseLinear2D:
    """Two-variable piecewise bilinear function z = f(x, y).

    Models COP = f(T_ambient, T_supply) on an n_x × n_y grid.
    Each cell is a bilinear patch.

    Usage:
        cop_2d = PiecewiseLinear2D(
            x_breakpoints=[-20, -10, 0, 10, 20],
            y_breakpoints=[35, 45, 55, 65],
            z_values=[[1.8, 2.0, 2.2, 2.5],
                      [2.3, 2.6, 2.9, 3.2],
                      [2.9, 3.3, 3.6, 4.0],
                      [3.4, 3.8, 4.2, 4.6],
                      [3.8, 4.2, 4.6, 5.0]],
        )
    """

    x_breakpoints: list[float]
    y_breakpoints: list[float]
    z_values: list[list[float]]  # [i][j] where i indexes x, j indexes y

    @property
    def nx(self) -> int:
        return len(self.x_breakpoints)

    @property
    def ny(self) -> int:
        return len(self.y_breakpoints)

    def __post_init__(self) -> None:
        if len(self.z_values) != self.nx:
            raise ValueError("z_values must have nx rows")
        for row in self.z_values:
            if len(row) != self.ny:
                raise ValueError("each z_values row must have ny columns")

    def evaluate(self, x: float, y: float) -> float:
        """Bilinear interpolation at (x, y).

        Finds the enclosing grid cell and interpolates z from 4 corners.
        Extrapolation clamps to nearest grid boundary.
        """
        xi = max(0, min(self.nx - 2,
                 next((i for i in range(self.nx - 1)
                       if self.x_breakpoints[i] <= x <= self.x_breakpoints[i + 1]),
                      self.nx - 2 if x >= self.x_breakpoints[-1] else 0)))
        yj = max(0, min(self.ny - 2,
                 next((j for j in range(self.ny - 1)
                       if self.y_breakpoints[j] <= y <= self.y_breakpoints[j + 1]),
                      self.ny - 2 if y >= self.y_breakpoints[-1] else 0)))

        tx = (x - self.x_breakpoints[xi]) / (
            self.x_breakpoints[xi + 1] - self.x_breakpoints[xi]
        ) if self.x_breakpoints[xi + 1] != self.x_breakpoints[xi] else 0.0
        ty = (y - self.y_breakpoints[yj]) / (
            self.y_breakpoints[yj + 1] - self.y_breakpoints[yj]
        ) if self.y_breakpoints[yj + 1] != self.y_breakpoints[yj] else 0.0

        tx = max(0.0, min(1.0, tx))
        ty = max(0.0, min(1.0, ty))

        z00 = self.z_values[xi][yj]
        z10 = self.z_values[xi + 1][yj]
        z01 = self.z_values[xi][yj + 1]
        z11 = self.z_values[xi + 1][yj + 1]

        return (1 - tx) * (1 - ty) * z00 + tx * (1 - ty) * z10 + \
               (1 - tx) * ty * z01 + tx * ty * z11


@dataclass
class ConvexHull:
    """CHP 电-热可行域凸多边形约束。

    可行域在 (P_e, P_h) 平面内为凸多边形，用 A·[P_e; P_h] ≤ b 表示。

    Usage:
        hull = ConvexHull(
            A=[[-1.0, 0.5], [1.0, 0.3]],
            b=[0.0, 100.0],
        )
        is_feasible = hull.contains(40.0, 80.0)
    """

    A: list[list[float]]  # constraint matrix [m × 2]
    b: list[float]        # right-hand side [m]

    def contains(self, P_e: float, P_h: float, tol: float = 1e-9) -> bool:
        """Check if (P_e, P_h) satisfies all constraints A·[P_e; P_h] ≤ b."""
        for row, rhs in zip(self.A, self.b):
            if row[0] * P_e + row[1] * P_h > rhs + tol:
                return False
        return True


@dataclass
class SegmentedPipe:
    """分段管段热损模型。

    将管段拆为 n_seg 段串联，每段用线性热损近似指数衰减。

    Usage:
        pipe = SegmentedPipe(
            length_m=5000, diameter_m=0.6,
            heat_loss_coeff=0.8, ground_temp=8.0, n_segments=3,
        )
        T_out = pipe.outlet_temp(T_in=90.0)
    """

    length_m: float
    diameter_m: float
    heat_loss_coeff: float
    ground_temp: float
    n_segments: int = 3

    @property
    def segment_length(self) -> float:
        return self.length_m / self.n_segments

    def outlet_temp(self, T_in: float) -> float:
        """Compute outlet temperature by sequential linear decay.

        T[i+1] = T[i] - α·(T[i] - T_ground) per segment,
        where α is calibrated to match exponential decay at the segment level.
        """
        L_seg = self.segment_length
        k_eff = self.heat_loss_coeff * L_seg
        alpha = 1.0 - math.exp(-k_eff) if k_eff > 1e-6 else k_eff
        T = T_in
        for _ in range(self.n_segments):
            T = T - alpha * (T - self.ground_temp)
        return T


@dataclass
class TwoNodeStorage:
    """双节点储热温度分层模型。

    大型储热坑的顶部（高温节点）和底部（低温节点）存在温度梯度。

    Usage:
        storage = TwoNodeStorage(V_total=50000, T_hot=85.0, T_cold=40.0)
        E = storage.energy(V_hot=25000.0, V_cold=25000.0)
    """

    V_total: float
    T_hot: float
    T_cold: float

    @property
    def rho_cp(self) -> float:
        """Volumetric heat capacity of water [MJ/(m³·K)]."""
        return 4.18

    def energy(self, V_hot: float, V_cold: float) -> float:
        """Total stored energy [MJ]."""
        return self.rho_cp * (V_hot * self.T_hot + V_cold * self.T_cold)

    def avg_temperature(self, V_hot: float, V_cold: float) -> float:
        """Volume-weighted average temperature [°C]."""
        total = V_hot + V_cold
        if total == 0:
            return self.T_cold
        return (V_hot * self.T_hot + V_cold * self.T_cold) / total
```

- [ ] **Step 2: 检查 Pyomo 引用已清除**

Run: `uv run python -c "import ast; tree=ast.parse(open('thermanexus/physics/piecewise.py').read()); imports=[n.names[0].name for n in ast.walk(tree) if isinstance(n, ast.Import)]+[n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module]; pyomo_refs=[i for i in imports if 'pyomo' in str(i).lower()]; print('Pyomo refs:', pyomo_refs if pyomo_refs else 'NONE — clean')"`
Expected: `Pyomo refs: NONE — clean`

- [ ] **Step 3: 验证纯数据类可导入（无 Pyomo 依赖）**

Run: `uv run python -c "
from thermanexus.physics.piecewise import (
    PiecewiseLinear1D, PiecewiseLinear2D, ConvexHull, SegmentedPipe, TwoNodeStorage,
)
pwl = PiecewiseLinear1D([0, 10], [0, 20])
assert abs(pwl.evaluate(5) - 10.0) < 0.01
pipe = SegmentedPipe(1000, 0.5, 0.5, 10.0, 1)
assert pipe.outlet_temp(90.0) < 90.0
hull = ConvexHull([[1.0, 0.0], [0.0, 1.0]], [80.0, 50.0])
assert hull.contains(60.0, 30.0)
assert not hull.contains(90.0, 30.0)
storage = TwoNodeStorage(10000, 90.0, 30.0)
E = storage.energy(5000, 5000)
assert E > 0
print('All pure-data checks passed')
"`

- [ ] **Step 4: Commit**

```bash
git add thermanexus/physics/piecewise.py
git commit -m "refactor: remove build_constraints from piecewise.py — pure data classes only, zero Pyomo"
```

---

### Task 4: 更新 `tests/test_piecewise.py`——移除约束测试

**Files:**
- Modify: `tests/test_piecewise.py`

- [ ] **Step 1: 替换 test_piecewise.py——仅保留构造 + 纯数据测试**

```python
"""Tests for thermanexus.physics.piecewise — 5 piecewise linearisation classes.

Pure-data tests: verify construction, evaluate(), contains(), outlet_temp(),
energy(), avg_temperature().  No Pyomo dependency — physics/ is now
zero-Pyomo.

Constraint tests moved to ``tests/test_constraints/test_piecewise.py``.
"""

import math

import pytest
from thermanexus.physics.piecewise import (
    PiecewiseLinear1D,
    PiecewiseLinear2D,
    ConvexHull,
    SegmentedPipe,
    TwoNodeStorage,
)


# ===========================================================================
# PiecewiseLinear1D
# ===========================================================================


class TestPiecewiseLinear1D:
    def test_valid_construction(self):
        pwl = PiecewiseLinear1D(
            breakpoints=[-20.0, -10.0, 0.0, 10.0, 20.0],
            values=[2.0, 2.5, 3.2, 3.8, 4.5],
        )
        assert len(pwl.breakpoints) == 5
        assert pwl.values[2] == 3.2

    def test_breakpoints_values_length_mismatch_raises(self):
        with pytest.raises(ValueError, match="same length"):
            PiecewiseLinear1D(breakpoints=[0.0, 1.0], values=[1.0])

    def test_too_few_breakpoints_raises(self):
        with pytest.raises(ValueError, match="at least 2"):
            PiecewiseLinear1D(breakpoints=[0.0], values=[0.0])

    def test_two_breakpoints_allowed(self):
        pwl = PiecewiseLinear1D(breakpoints=[0.0, 10.0], values=[0.0, 1.0])
        assert len(pwl.breakpoints) == 2

    def test_evaluate_at_breakpoint(self):
        pwl = PiecewiseLinear1D(
            breakpoints=[0.0, 5.0, 10.0], values=[2.0, 12.0, 22.0],
        )
        assert pwl.evaluate(5.0) == pytest.approx(12.0)

    def test_evaluate_interpolate(self):
        pwl = PiecewiseLinear1D(
            breakpoints=[0.0, 10.0], values=[0.0, 20.0],
        )
        assert pwl.evaluate(7.5) == pytest.approx(15.0)

    def test_evaluate_below_range_clamps(self):
        pwl = PiecewiseLinear1D(
            breakpoints=[0.0, 10.0], values=[0.0, 5.0],
        )
        assert pwl.evaluate(-5.0) == pytest.approx(0.0)

    def test_evaluate_above_range_clamps(self):
        pwl = PiecewiseLinear1D(
            breakpoints=[0.0, 10.0], values=[0.0, 5.0],
        )
        assert pwl.evaluate(15.0) == pytest.approx(5.0)


# ===========================================================================
# PiecewiseLinear2D
# ===========================================================================


class TestPiecewiseLinear2D:
    @pytest.fixture
    def pwl2d(self):
        return PiecewiseLinear2D(
            x_breakpoints=[-20.0, -10.0, 0.0, 10.0, 20.0],
            y_breakpoints=[35.0, 45.0, 55.0, 65.0],
            z_values=[
                [1.8, 2.0, 2.2, 2.5],
                [2.3, 2.6, 2.9, 3.2],
                [2.9, 3.3, 3.6, 4.0],
                [3.4, 3.8, 4.2, 4.6],
                [3.8, 4.2, 4.6, 5.0],
            ],
        )

    def test_properties_nx_ny(self, pwl2d):
        assert pwl2d.nx == 5
        assert pwl2d.ny == 4

    def test_wrong_row_count_raises(self):
        with pytest.raises(ValueError, match="nx rows"):
            PiecewiseLinear2D(
                x_breakpoints=[0.0, 1.0, 2.0],
                y_breakpoints=[0.0, 1.0],
                z_values=[[0.0, 1.0]],
            )

    def test_wrong_column_count_raises(self):
        with pytest.raises(ValueError, match="ny columns"):
            PiecewiseLinear2D(
                x_breakpoints=[0.0, 1.0],
                y_breakpoints=[0.0, 1.0, 2.0],
                z_values=[[0.0, 0.0], [0.0, 0.0]],
            )

    def test_evaluate_at_grid_point(self, pwl2d):
        """At (x=-10=index1, y=55=index2) → z_values[1][2] = 2.9."""
        result = pwl2d.evaluate(-10.0, 55.0)
        assert result == pytest.approx(2.9)

    def test_evaluate_interpolate_cell_center(self, pwl2d):
        """Cell center (x=5, y=40) → average of 4 corners."""
        result = pwl2d.evaluate(5.0, 40.0)
        expected = 0.25 * (2.9 + 3.3 + 3.4 + 3.8)
        assert result == pytest.approx(expected)

    def test_evaluate_below_x_range_clamps(self, pwl2d):
        result = pwl2d.evaluate(-30.0, 50.0)
        assert result == pytest.approx(pwl2d.evaluate(-20.0, 50.0))

    def test_evaluate_above_y_range_clamps(self, pwl2d):
        result = pwl2d.evaluate(0.0, 70.0)
        assert result == pytest.approx(pwl2d.evaluate(0.0, 65.0))


# ===========================================================================
# ConvexHull
# ===========================================================================


class TestConvexHull:
    def test_contains_feasible_point(self):
        hull = ConvexHull(A=[[1.0, 0.0], [0.0, 1.0]], b=[80.0, 50.0])
        assert hull.contains(60.0, 30.0) is True

    def test_contains_infeasible_point(self):
        hull = ConvexHull(A=[[1.0, 0.0]], b=[80.0])
        assert hull.contains(90.0, 0.0) is False

    def test_binding_constraint(self):
        hull = ConvexHull(
            A=[[-1.0, 0.5], [1.0, 0.3]],
            b=[0.0, 100.0],
        )
        assert hull.contains(40.0, 80.0) is True
        # -40 + 0.5*80 = 0 ≤ 0 → feasible (binding)
        # 40 + 0.3*80 = 64 ≤ 100 → feasible

    def test_violates_chp_backpressure(self):
        hull = ConvexHull(A=[[-1.0, 0.5]], b=[0.0])
        assert hull.contains(80.0, 200.0) is False


# ===========================================================================
# SegmentedPipe
# ===========================================================================


class TestSegmentedPipe:
    def test_heat_loss_reduces_temperature(self):
        pipe = SegmentedPipe(
            length_m=1000.0, diameter_m=0.5,
            heat_loss_coeff=0.5, ground_temp=10.0, n_segments=1,
        )
        T_out = pipe.outlet_temp(90.0)
        assert T_out < 90.0

    def test_no_loss_when_at_ground_temp(self):
        pipe = SegmentedPipe(
            length_m=5000.0, diameter_m=0.4,
            heat_loss_coeff=0.6, ground_temp=8.0, n_segments=3,
        )
        T_out = pipe.outlet_temp(8.0)
        assert T_out == pytest.approx(8.0)

    def test_small_k_eff_uses_linear_approximation(self):
        pipe = SegmentedPipe(
            length_m=1e-5, diameter_m=0.5,
            heat_loss_coeff=0.01, ground_temp=10.0, n_segments=1,
        )
        T_out = pipe.outlet_temp(100.0)
        # Near-zero heat loss
        assert T_out == pytest.approx(100.0, rel=1e-5)

    def test_multi_segment_sequential_decay(self):
        pipe = SegmentedPipe(
            length_m=30.0, diameter_m=0.5,
            heat_loss_coeff=0.01, ground_temp=0.0, n_segments=3,
        )
        T_out = pipe.outlet_temp(100.0)
        assert T_out < 100.0
        assert T_out > 0.0

    def test_segment_length(self):
        pipe = SegmentedPipe(
            length_m=3000.0, diameter_m=0.6,
            heat_loss_coeff=0.5, ground_temp=8.0, n_segments=3,
        )
        assert pipe.segment_length == pytest.approx(1000.0)


# ===========================================================================
# TwoNodeStorage
# ===========================================================================


class TestTwoNodeStorage:
    def test_energy_fully_hot(self):
        storage = TwoNodeStorage(V_total=10000.0, T_hot=90.0, T_cold=30.0)
        E = storage.energy(10000.0, 0.0)
        expected = 4.18 * 10000.0 * 90.0
        assert E == pytest.approx(expected)

    def test_energy_fully_cold(self):
        storage = TwoNodeStorage(V_total=5000.0, T_hot=85.0, T_cold=35.0)
        E = storage.energy(0.0, 5000.0)
        expected = 4.18 * 5000.0 * 35.0
        assert E == pytest.approx(expected)

    def test_energy_mid_state(self):
        storage = TwoNodeStorage(V_total=6000.0, T_hot=80.0, T_cold=40.0)
        E = storage.energy(3000.0, 3000.0)
        expected = 4.18 * (3000.0 * 80.0 + 3000.0 * 40.0)
        assert E == pytest.approx(expected)

    def test_avg_temperature_mid(self):
        storage = TwoNodeStorage(V_total=6000.0, T_hot=80.0, T_cold=40.0)
        T_avg = storage.avg_temperature(3000.0, 3000.0)
        assert T_avg == pytest.approx(60.0)

    def test_avg_temperature_zero_volume(self):
        storage = TwoNodeStorage(V_total=6000.0, T_hot=80.0, T_cold=40.0)
        T_avg = storage.avg_temperature(0.0, 0.0)
        assert T_avg == pytest.approx(40.0)

    def test_rho_cp(self):
        storage = TwoNodeStorage(V_total=1000.0, T_hot=80.0, T_cold=30.0)
        assert storage.rho_cp == pytest.approx(4.18)
```

- [ ] **Step 2: 运行纯数据测试并确认全部通过**

Run: `uv run pytest tests/test_piecewise.py -v`
Expected: all ~25 tests PASS (纯数据，零 Pyomo 依赖)

- [ ] **Step 3: Commit**

```bash
git add tests/test_piecewise.py
git commit -m "test: migrate piecewise tests to pure-data — remove Pyomo constraint tests"
```

---

### Task 5: 新建 `tests/test_constraints/test_piecewise.py`

**Files:**
- Create: `tests/test_constraints/__init__.py`
- Create: `tests/test_constraints/test_piecewise.py`

- [ ] **Step 1: 创建 `tests/test_constraints/__init__.py`**（空文件）

- [ ] **Step 2: 写入 `tests/test_constraints/test_piecewise.py`**

```python
"""Tests for optimization constraint factories — piecewise.

Contract tests: verify constraint structure and expression evaluation
without Pyomo solve.  All Vars are model-attached; values are set via ``.value``.

These tests verify the 5 factory functions migrated from
``thermanexus.physics.piecewise.build_constraints()``.
"""

import math

import pytest
import pyomo.environ as pyo
from thermanexus.optimization.constraints._piecewise import (
    add_piecewise_1d_constraints,
    add_piecewise_2d_constraints,
    add_convex_hull_constraints,
    add_segmented_pipe_constraints,
    add_two_node_storage_constraints,
)
from thermanexus.physics.piecewise import (
    PiecewiseLinear1D,
    PiecewiseLinear2D,
    ConvexHull,
    SegmentedPipe,
    TwoNodeStorage,
)


# ── helpers ────────────────────────────────────────────────────────────────


def _make_var_list(model, prefix, n):
    """Create *n* model-attached scalar Vars and return as a list."""
    out = []
    for i in range(n):
        name = f"{prefix}_{i}"
        setattr(model, name, pyo.Var())
        out.append(getattr(model, name))
    return out


def _make_var_grid(model, prefix, nx, ny):
    """Create nx×ny model-attached scalar Vars as list-of-lists."""
    grid = []
    for i in range(nx):
        row = []
        for j in range(ny):
            name = f"{prefix}_{i}_{j}"
            setattr(model, name, pyo.Var())
            row.append(getattr(model, name))
        grid.append(row)
    return grid


# ===========================================================================
# PiecewiseLinear1D — constraints
# ===========================================================================


class TestPiecewiseLinear1DConstraints:
    def test_build_constraints_adds_expressions(self):
        pwl = PiecewiseLinear1D(
            breakpoints=[0.0, 5.0, 10.0], values=[1.0, 3.0, 5.0],
        )
        m = pyo.ConcreteModel()
        m.x = pyo.Var()
        m.y = pyo.Var()
        lam = _make_var_list(m, "lam", 3)

        m._pwl_1d_objects = [pwl]
        m._pwl_1d_x_vars = [m.x]
        m._pwl_1d_y_vars = [m.y]
        m._pwl_1d_lambdas = [lam]

        add_piecewise_1d_constraints(m, None, None)

        assert hasattr(m, "_pwl_1d_sum_0")
        assert hasattr(m, "_pwl_1d_x_0")
        assert hasattr(m, "_pwl_1d_y_0")

    def test_endpoint_values_are_exact(self):
        pwl = PiecewiseLinear1D(
            breakpoints=[0.0, 5.0, 10.0], values=[2.0, 12.0, 22.0],
        )
        m = pyo.ConcreteModel()
        m.x = pyo.Var()
        m.y = pyo.Var()
        lam = _make_var_list(m, "lam", 3)

        m._pwl_1d_objects = [pwl]
        m._pwl_1d_x_vars = [m.x]
        m._pwl_1d_y_vars = [m.y]
        m._pwl_1d_lambdas = [lam]

        add_piecewise_1d_constraints(m, None, None)

        m.x.value = 5.0
        lam[0].value = 0.0
        lam[1].value = 1.0
        lam[2].value = 0.0

        assert pyo.value(m._pwl_1d_sum_0) is True
        assert pyo.value(m._pwl_1d_x_0) is True
        m.y.value = 12.0
        assert pyo.value(m._pwl_1d_y_0) is True

    def test_interpolate_between_breakpoints(self):
        pwl = PiecewiseLinear1D(
            breakpoints=[0.0, 10.0], values=[0.0, 20.0],
        )
        m = pyo.ConcreteModel()
        m.x = pyo.Var()
        m.y = pyo.Var()
        lam = _make_var_list(m, "lam", 2)

        m._pwl_1d_objects = [pwl]
        m._pwl_1d_x_vars = [m.x]
        m._pwl_1d_y_vars = [m.y]
        m._pwl_1d_lambdas = [lam]

        add_piecewise_1d_constraints(m, None, None)

        m.x.value = 7.5
        lam[0].value = 0.25
        lam[1].value = 0.75
        m.y.value = 15.0

        assert pyo.value(m._pwl_1d_sum_0) is True
        assert pyo.value(m._pwl_1d_x_0) is True
        assert pyo.value(m._pwl_1d_y_0) is True

    def test_no_pwl_objects_skips(self):
        """No _pwl_1d_objects → factory is a no-op."""
        m = pyo.ConcreteModel()
        # No exception raised
        add_piecewise_1d_constraints(m, None, None)


# ===========================================================================
# PiecewiseLinear2D — constraints
# ===========================================================================


class TestPiecewiseLinear2DConstraints:
    @pytest.fixture
    def pwl2d(self):
        return PiecewiseLinear2D(
            x_breakpoints=[-20.0, -10.0, 0.0, 10.0, 20.0],
            y_breakpoints=[35.0, 45.0, 55.0, 65.0],
            z_values=[
                [1.8, 2.0, 2.2, 2.5],
                [2.3, 2.6, 2.9, 3.2],
                [2.9, 3.3, 3.6, 4.0],
                [3.4, 3.8, 4.2, 4.6],
                [3.8, 4.2, 4.6, 5.0],
            ],
        )

    def test_build_constraints_adds_four_expressions(self, pwl2d):
        m = pyo.ConcreteModel()
        m.x = pyo.Var()
        m.y = pyo.Var()
        m.z = pyo.Var()
        lam = _make_var_grid(m, "lam", pwl2d.nx, pwl2d.ny)

        m._pwl_2d_objects = [pwl2d]
        m._pwl_2d_x_vars = [m.x]
        m._pwl_2d_y_vars = [m.y]
        m._pwl_2d_z_vars = [m.z]
        m._pwl_2d_lambdas = [lam]

        add_piecewise_2d_constraints(m, None, None)

        assert hasattr(m, "_pwl_2d_sum_0")
        assert hasattr(m, "_pwl_2d_x_0")
        assert hasattr(m, "_pwl_2d_y_0")
        assert hasattr(m, "_pwl_2d_z_0")

    def test_grid_point_reproduces_z_value(self, pwl2d):
        m = pyo.ConcreteModel()
        m.x = pyo.Var()
        m.y = pyo.Var()
        m.z = pyo.Var()
        lam = _make_var_grid(m, "lam", pwl2d.nx, pwl2d.ny)

        m._pwl_2d_objects = [pwl2d]
        m._pwl_2d_x_vars = [m.x]
        m._pwl_2d_y_vars = [m.y]
        m._pwl_2d_z_vars = [m.z]
        m._pwl_2d_lambdas = [lam]

        add_piecewise_2d_constraints(m, None, None)

        for row in lam:
            for v in row:
                v.value = 0.0
        m.x.value = -10.0
        m.y.value = 55.0
        m.z.value = 2.9
        lam[1][2].value = 1.0

        assert pyo.value(m._pwl_2d_sum_0) is True
        assert pyo.value(m._pwl_2d_x_0) is True
        assert pyo.value(m._pwl_2d_y_0) is True
        assert pyo.value(m._pwl_2d_z_0) is True

    def test_no_pwl_objects_skips(self, pwl2d):
        m = pyo.ConcreteModel()
        add_piecewise_2d_constraints(m, None, None)


# ===========================================================================
# ConvexHull — constraints
# ===========================================================================


class TestConvexHullConstraints:
    def test_build_constraints_creates_one_per_row(self):
        hull = ConvexHull(
            A=[[1.0, 0.0], [0.0, 1.0], [-1.0, 0.5]],
            b=[80.0, 50.0, 0.0],
        )
        m = pyo.ConcreteModel()
        m.Pe = pyo.Var()
        m.Ph = pyo.Var()

        m._convex_hulls = [hull]
        m._chp_P_e = [m.Pe]
        m._chp_P_h = [m.Ph]

        add_convex_hull_constraints(m, None, None)

        assert hasattr(m, "_chp_hull_0_0")
        assert hasattr(m, "_chp_hull_0_1")
        assert hasattr(m, "_chp_hull_0_2")

    def test_constraint_evaluation(self):
        hull = ConvexHull(A=[[1.0, 0.0]], b=[80.0])
        m = pyo.ConcreteModel()
        m.Pe = pyo.Var()
        m.Ph = pyo.Var()

        m._convex_hulls = [hull]
        m._chp_P_e = [m.Pe]
        m._chp_P_h = [m.Ph]

        add_convex_hull_constraints(m, None, None)

        m.Pe.value = 60.0
        m.Ph.value = 30.0
        assert pyo.value(m._chp_hull_0_0) is True

        m.Pe.value = 90.0
        assert pyo.value(m._chp_hull_0_0) is False

    def test_no_hulls_skips(self):
        m = pyo.ConcreteModel()
        add_convex_hull_constraints(m, None, None)


# ===========================================================================
# SegmentedPipe — constraints
# ===========================================================================


class TestSegmentedPipeConstraints:
    def test_build_constraints_adds_segment_and_boundary_constraints(self):
        pipe = SegmentedPipe(
            length_m=3000.0, diameter_m=0.6,
            heat_loss_coeff=0.5, ground_temp=8.0, n_segments=3,
        )
        m = pyo.ConcreteModel()
        m.Tin = pyo.Var()
        m.Tout = pyo.Var()
        T_list = _make_var_list(m, "T", pipe.n_segments + 1)

        m._segmented_pipes = [pipe]
        m._pipe_T_in = [m.Tin]
        m._pipe_T_out = [m.Tout]
        m._pipe_T_segments = [T_list]

        add_segmented_pipe_constraints(m, None, None)

        assert hasattr(m, "_pipe_seg_0_0")
        assert hasattr(m, "_pipe_seg_0_1")
        assert hasattr(m, "_pipe_seg_0_2")
        assert hasattr(m, "_pipe_T_in_0")
        assert hasattr(m, "_pipe_T_out_0")

    def test_no_pipes_skips(self):
        m = pyo.ConcreteModel()
        add_segmented_pipe_constraints(m, None, None)


# ===========================================================================
# TwoNodeStorage — constraints
# ===========================================================================


class TestTwoNodeStorageConstraints:
    def test_build_constraints_adds_expressions(self):
        storage = TwoNodeStorage(V_total=50000.0, T_hot=85.0, T_cold=40.0)
        m = pyo.ConcreteModel()
        m.E = pyo.Var()
        m.Vh = pyo.Var()
        m.Vc = pyo.Var()

        m._two_node_storages = [storage]
        m._storage_E = [m.E]
        m._storage_V_hot = [m.Vh]
        m._storage_V_cold = [m.Vc]

        add_two_node_storage_constraints(m, None, None)

        assert hasattr(m, "_storage_energy_0")
        assert hasattr(m, "_storage_volume_0")

    def test_energy_fully_hot(self):
        storage = TwoNodeStorage(V_total=10000.0, T_hot=90.0, T_cold=30.0)
        m = pyo.ConcreteModel()
        m.E = pyo.Var()
        m.Vh = pyo.Var()
        m.Vc = pyo.Var()

        m._two_node_storages = [storage]
        m._storage_E = [m.E]
        m._storage_V_hot = [m.Vh]
        m._storage_V_cold = [m.Vc]

        add_two_node_storage_constraints(m, None, None)

        m.Vh.value = 10000.0
        m.Vc.value = 0.0
        expected_E = 4.18 * (10000.0 * 90.0 + 0.0 * 30.0)
        m.E.value = expected_E

        assert pyo.value(m._storage_energy_0) is True
        assert pyo.value(m._storage_volume_0) is True

    def test_volume_not_conserved_detected(self):
        storage = TwoNodeStorage(V_total=7500.0, T_hot=75.0, T_cold=25.0)
        m = pyo.ConcreteModel()
        m.E = pyo.Var()
        m.Vh = pyo.Var()
        m.Vc = pyo.Var()

        m._two_node_storages = [storage]
        m._storage_E = [m.E]
        m._storage_V_hot = [m.Vh]
        m._storage_V_cold = [m.Vc]

        add_two_node_storage_constraints(m, None, None)

        m.Vh.value = 2000.0
        m.Vc.value = 3000.0

        assert pyo.value(m._storage_volume_0) is False

    def test_no_storages_skips(self):
        m = pyo.ConcreteModel()
        add_two_node_storage_constraints(m, None, None)
```

- [ ] **Step 3: 运行约束测试并确认全部通过**

Run: `uv run pytest tests/test_constraints/test_piecewise.py -v`
Expected: all ~18 tests PASS

- [ ] **Step 4: Commit**

```bash
git add tests/test_constraints/__init__.py tests/test_constraints/test_piecewise.py
git commit -m "test: add piecewise constraint factory tests (migrated from test_piecewise.py)"
```

---

### Task 6: 整体验证

- [ ] **Step 1: 运行全部 piecewise 相关测试**

Run: `uv run pytest tests/test_piecewise.py tests/test_constraints/test_piecewise.py -v`
Expected: ~43 tests PASS (25 pure-data + 18 constraint)

- [ ] **Step 2: 运行完整测试套件 + 覆盖率**

Run: `uv run pytest --cov=thermanexus --cov-report=term-missing -v`
Expected: all existing tests pass; coverage ≥ 80%

- [ ] **Step 3: Lint 检查**

```bash
uv run ruff check thermanexus/physics/piecewise.py
uv run ruff check thermanexus/optimization/constraints/_piecewise.py
```

Expected: zero errors

- [ ] **Step 4: 确认 physics/piecewise.py 零 Pyomo 导入**

Run: `grep -i pyomo thermanexus/physics/piecewise.py; echo "Exit: $?"`
Expected: `Exit: 1`（no matches）

- [ ] **Step 5: Commit**

```bash
git add -A
git commit -m "refactor: complete piecewise.py migration — physics/ zero Pyomo, 5 constraint factories registered"
```
