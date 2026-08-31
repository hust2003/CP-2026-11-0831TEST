"""优化约束工厂 — 分段线性的测试。

契约测试：验证约束结构和表达式求值，无需 Pyomo 求解。所有变量均挂载于模型；值通过 ``.value`` 设置。

这些测试验证从 ``thermanexus.physics.piecewise.build_constraints()``
迁移而来的 5 个工厂函数。
"""


import pyomo.environ as pyo
import pytest

from thermanexus.optimization.constraints._piecewise import (
    add_convex_hull_constraints,
    add_piecewise_1d_constraints,
    add_piecewise_2d_constraints,
    add_segmented_pipe_constraints,
    add_two_node_storage_constraints,
)
from thermanexus.physics.piecewise import (
    ConvexHull,
    PiecewiseLinear1D,
    PiecewiseLinear2D,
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

        # S1 T4（M3）：约束为显式 pyo.Constraint（求解器可见）——等号约束
        # 的 slack（upper − body）为 0 表示满足
        assert m._pwl_1d_sum_0.uslack() == pytest.approx(0.0)
        assert m._pwl_1d_x_0.uslack() == pytest.approx(0.0)
        m.y.value = 12.0
        assert m._pwl_1d_y_0.uslack() == pytest.approx(0.0)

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

        assert m._pwl_1d_sum_0.uslack() == pytest.approx(0.0)
        assert m._pwl_1d_x_0.uslack() == pytest.approx(0.0)
        assert m._pwl_1d_y_0.uslack() == pytest.approx(0.0)

    def test_no_pwl_objects_skips(self):
        """No _pwl_1d_objects → factory is a no-op."""
        m = pyo.ConcreteModel()
        add_piecewise_1d_constraints(m, None, None)

    def test_convex_flag_uses_lambda_method_no_binary(self):
        """凸 PWL 走 λ-方法——零二进制变量（纯 LP），无 SOS2 邻接。"""
        # 凸函数：断点弦位于函数上方（二次函数的采样 y = x²/10）
        pwl = PiecewiseLinear1D(
            breakpoints=[0.0, 5.0, 10.0],
            values=[0.0, 2.5, 10.0],
            convex=True,
        )
        m = pyo.ConcreteModel()
        m.x = pyo.Var(domain=pyo.NonNegativeReals)
        m.y = pyo.Var(domain=pyo.NonNegativeReals)
        lam = _make_var_list(m, "lam", 3)
        for v in lam:
            v.domain = pyo.NonNegativeReals

        m._pwl_1d_objects = [pwl]
        m._pwl_1d_x_vars = [m.x]
        m._pwl_1d_y_vars = [m.y]
        m._pwl_1d_lambdas = [lam]

        add_piecewise_1d_constraints(m, None, None)

        # λ-方法：sum / x / y 链接存在
        assert hasattr(m, "_pwl_1d_sum_0")
        assert hasattr(m, "_pwl_1d_x_0")
        assert hasattr(m, "_pwl_1d_y_0")
        # 凸路径不创建二进制段选择变量
        assert not hasattr(m, "_pwl_1d_segment_0")
        assert not hasattr(m, "_pwl_1d_adjacency_0")

        # 求解验证：凸函数自由凸组合精确（min y @ x=5 → y=2.5）
        m.x.fix(5.0)
        m.obj = pyo.Objective(expr=m.y, sense=pyo.minimize)
        result = pyo.SolverFactory("appsi_highs").solve(m)
        assert result.solver.termination_condition in (
            "optimal", "globallyOptimal",
        )
        assert pyo.value(m.y) == pytest.approx(2.5, abs=1e-4)

    def test_nonconvex_flag_keeps_sos2_binary(self):
        """非凸（默认）PWL 仍走 SOS2 邻接——二进制段选择存在。"""
        pwl = PiecewiseLinear1D(
            breakpoints=[0.0, 5.0, 10.0],
            values=[0.0, 4.0, 5.0],  # 凹形
        )
        assert pwl.convex is False
        m = pyo.ConcreteModel()
        m.x = pyo.Var(domain=pyo.NonNegativeReals)
        m.y = pyo.Var(domain=pyo.NonNegativeReals)
        lam = _make_var_list(m, "lam", 3)
        for v in lam:
            v.domain = pyo.NonNegativeReals

        m._pwl_1d_objects = [pwl]
        m._pwl_1d_x_vars = [m.x]
        m._pwl_1d_y_vars = [m.y]
        m._pwl_1d_lambdas = [lam]

        add_piecewise_1d_constraints(m, None, None)
        # 非凸路径创建二进制段选择变量
        assert hasattr(m, "_pwl_1d_segment_0")
        assert len(m._pwl_1d_segment_0) == 2

    def test_sos2_adjacency_exact_for_concave_values(self):
        """S1 T4（M3 参考实现）：λ 邻接（二进制段选择）保证凹成本精确插值。

        自由 λ 凸组合对凹成本给出端点弦下松弛（spec P1-1——容量绑定与
        管径权衡失效）；本测试以求解验证 ``piecewise_1d`` 工厂的 SOS2
        语义：x 固定于段内、min y → PWL 断点插值（严格高于端点弦）。
        当前零消费者（_pipe_cost 自研增量 δ）——此测试作为共享工厂的
        参考实现，防未来消费者误用自由 λ 松弛。
        """
        pwl = PiecewiseLinear1D(
            breakpoints=[0.0, 10.0, 25.0, 45.0, 70.0],
            values=[0.0, 2.0, 4.0, 5.0, 5.4],
        )
        m = pyo.ConcreteModel()
        m.x = pyo.Var(domain=pyo.NonNegativeReals)
        m.y = pyo.Var(domain=pyo.NonNegativeReals)
        lam = _make_var_list(m, "lam", 5)
        for v in lam:
            v.domain = pyo.NonNegativeReals

        m._pwl_1d_objects = [pwl]
        m._pwl_1d_x_vars = [m.x]
        m._pwl_1d_y_vars = [m.y]
        m._pwl_1d_lambdas = [lam]

        add_piecewise_1d_constraints(m, None, None)

        # 二进制段选择已挂载（S1 T4 邻接语义；n 断点 → n−1 段）
        assert hasattr(m, "_pwl_1d_segment_0")
        assert len(m._pwl_1d_segment_0) == 4

        m.x.fix(12.0)  # 段 [10, 25] 内——PWL 插值 2.2667
        m.obj = pyo.Objective(expr=m.y, sense=pyo.minimize)
        result = pyo.SolverFactory("appsi_highs").solve(m)
        assert result.solver.termination_condition in (
            "optimal", "globallyOptimal",
        )
        assert pyo.value(m.y) == pytest.approx(2.2667, abs=1e-4)
        # 端点弦（自由 λ 会给出）≈ 0.926——严格低于 PWL 插值
        chord = (12.0 - 0.0) / (70.0 - 0.0) * 5.4
        assert pyo.value(m.y) > chord + 0.5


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
