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
    convex: bool = False
    """True 表示函数已验证为凸（断点弦位于函数上方）。

    凸函数可用 λ-方法（lam[i] >= 0, Σlam = 1, x = Σlam·bp, y = Σlam·val）
    精确建模——零二进制变量（纯 LP）；非凸函数仍需 SOS2 邻接语义
    （排序二进制，见 ``optimization/constraints/_piecewise.py``）。
    """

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
        return all(
            row[0] * P_e + row[1] * P_h <= rhs + tol
            for row, rhs in zip(self.A, self.b, strict=False)
        )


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
