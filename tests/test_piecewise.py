"""thermanexus.physics.piecewise 的测试 — 5 种分段线性化类。

纯数据测试：验证 construction、evaluate()、contains()、outlet_temp()、
energy()、avg_temperature()。无 Pyomo 依赖 — physics/ 现已零 Pyomo。

约束测试已迁移至 ``tests/test_constraints/test_piecewise.py``。
"""


import pytest

from thermanexus.physics.piecewise import (
    ConvexHull,
    PiecewiseLinear1D,
    PiecewiseLinear2D,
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
        assert pytest.approx(expected) == E

    def test_energy_fully_cold(self):
        storage = TwoNodeStorage(V_total=5000.0, T_hot=85.0, T_cold=35.0)
        E = storage.energy(0.0, 5000.0)
        expected = 4.18 * 5000.0 * 35.0
        assert pytest.approx(expected) == E

    def test_energy_mid_state(self):
        storage = TwoNodeStorage(V_total=6000.0, T_hot=80.0, T_cold=40.0)
        E = storage.energy(3000.0, 3000.0)
        expected = 4.18 * (3000.0 * 80.0 + 3000.0 * 40.0)
        assert pytest.approx(expected) == E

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
