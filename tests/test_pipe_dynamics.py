"""thermanexus.physics.pipe_dynamics 的测试——管道动态特性纯物性计算。

纯函数测试：验证热惯性时间常数、传输时滞、城市级管网统计表。
零 Pyomo 依赖。

物理依据（论文审稿）：城市级 DN200-500 / <5km 场景 τ_RC 与 τ 均 ≪ 1h
步长 → C5/C6 可忽略；DN800+ 或 >10km 长输管道需启用动态模型。
"""

import pytest

from thermanexus.physics.pipe_dynamics import (
    PipeDynamicStats,
    city_scale_dynamic_impact,
    compute_thermal_inertia_time_constant,
    compute_transport_delay,
)


# ===========================================================================
# compute_thermal_inertia_time_constant (C5)
# ===========================================================================


class TestThermalInertiaTimeConstant:
    def test_city_scale_dn300_short_is_small(self):
        """城市级 DN300/1km → τ_RC ≪ 1h（可忽略）。"""
        tau = compute_thermal_inertia_time_constant(
            diameter_mm=300.0, length_m=1000.0,
        )
        # 典型值 ~0.24h (853s) < 0.5h 阈值
        assert tau < 0.5

    def test_larger_pipe_increases_tau(self):
        """管径增大 → 热容增大 → τ_RC 增大（单调性）。"""
        tau_small = compute_thermal_inertia_time_constant(
            diameter_mm=200.0, length_m=1000.0,
        )
        tau_large = compute_thermal_inertia_time_constant(
            diameter_mm=800.0, length_m=1000.0,
        )
        assert tau_large > tau_small

    def test_longer_pipe_does_not_change_tau(self):
        """τ_RC 与管长 L 无关（R_conv·c_water 中 L 抵消）——关键物性。"""
        tau_short = compute_thermal_inertia_time_constant(
            diameter_mm=400.0, length_m=1000.0,
        )
        tau_long = compute_thermal_inertia_time_constant(
            diameter_mm=400.0, length_m=10000.0,
        )
        # τ_RC ∝ D 与 L 无关——两值近似相等
        assert tau_short == pytest.approx(tau_long, rel=1e-6)

    def test_dn800_marginal_significant(self):
        """DN800 → τ_RC ≈ 0.6h（接近 1h 步长，边际不可忽略）。"""
        tau = compute_thermal_inertia_time_constant(
            diameter_mm=800.0, length_m=1000.0,
        )
        # DN800: τ_RC ≈ 0.6h（接近 1h 步长）
        assert 0.5 < tau < 0.7

    def test_invalid_diameter_raises(self):
        with pytest.raises(ValueError, match="diameter_mm must be > 0"):
            compute_thermal_inertia_time_constant(
                diameter_mm=0.0, length_m=1000.0,
            )

    def test_invalid_length_raises(self):
        with pytest.raises(ValueError, match="length_m must be > 0"):
            compute_thermal_inertia_time_constant(
                diameter_mm=300.0, length_m=-1.0,
            )

    def test_invalid_coeff_raises(self):
        with pytest.raises(ValueError, match="heat_loss_coeff_w_per_mk must be > 0"):
            compute_thermal_inertia_time_constant(
                diameter_mm=300.0, length_m=1000.0,
                heat_loss_coeff_w_per_mk=0.0,
            )


# ===========================================================================
# compute_transport_delay (C6)
# ===========================================================================


class TestTransportDelay:
    def test_city_scale_short_pipe_is_small(self):
        """城市级 DN400/2km/50MW/ΔT30 → τ ≪ 1h（可忽略）。"""
        tau = compute_transport_delay(
            length_m=2000.0, diameter_mm=400.0,
            heat_load_mw=50.0, delta_t=30.0,
        )
        # 典型值 ~0.14h (520s) < 0.5h
        assert tau < 0.5

    def test_long_transit_pipe_delay_is_large(self):
        """长输 10km → τ 接近/超过 0.1h（不可忽略）。"""
        tau = compute_transport_delay(
            length_m=10000.0, diameter_mm=500.0,
            heat_load_mw=50.0, delta_t=30.0,
        )
        assert tau > 0.05

    def test_higher_load_reduces_delay(self):
        """热负荷增大 → 流速增大 → 时滞减小。"""
        tau_low = compute_transport_delay(
            length_m=5000.0, diameter_mm=400.0,
            heat_load_mw=20.0, delta_t=30.0,
        )
        tau_high = compute_transport_delay(
            length_m=5000.0, diameter_mm=400.0,
            heat_load_mw=100.0, delta_t=30.0,
        )
        assert tau_high < tau_low

    def test_longer_pipe_increases_delay(self):
        """长度增大 → 时滞线性增大。"""
        tau_short = compute_transport_delay(
            length_m=1000.0, diameter_mm=400.0,
            heat_load_mw=50.0, delta_t=30.0,
        )
        tau_long = compute_transport_delay(
            length_m=5000.0, diameter_mm=400.0,
            heat_load_mw=50.0, delta_t=30.0,
        )
        ratio = tau_long / tau_short
        assert ratio == pytest.approx(5.0, rel=1e-6)

    def test_invalid_inputs_raise(self):
        with pytest.raises(ValueError):
            compute_transport_delay(
                length_m=0.0, diameter_mm=400.0,
                heat_load_mw=50.0, delta_t=30.0,
            )
        with pytest.raises(ValueError):
            compute_transport_delay(
                length_m=1000.0, diameter_mm=400.0,
                heat_load_mw=0.0, delta_t=30.0,
            )
        with pytest.raises(ValueError):
            compute_transport_delay(
                length_m=1000.0, diameter_mm=400.0,
                heat_load_mw=50.0, delta_t=-1.0,
            )


# ===========================================================================
# city_scale_dynamic_impact
# ===========================================================================


class TestCityScaleDynamicImpact:
    def test_city_scale_all_negligible(self):
        """典型城市管网（DN200-500, <3km）→ 全部可忽略。"""
        pipes = [
            ("zone_a", "zone_b", 1500.0, 300.0),   # τ_RC=0.24h, τ=0.09h
            ("zone_b", "zone_c", 2000.0, 400.0),   # τ_RC=0.24h, τ=0.14h
            ("source", "zone_a", 2500.0, 500.0),   # τ_RC=0.38h, τ=0.21h
        ]
        loads = {0: 40.0, 1: 60.0, 2: 80.0}
        stats = city_scale_dynamic_impact(pipes, loads, delta_t=30.0, negligibility_threshold_h=0.5)
        assert len(stats) == 3
        for s in stats:
            assert s.inertia_negligible is True
            assert s.delay_negligible is True

    def test_long_transit_pipe_flagged_not_negligible(self):
        """长输管段（>10km）→ 时滞不可忽略。"""
        pipes = [
            ("source", "zone_a", 500.0, 400.0),       # 城市级短管
            ("source", "remote_zone", 15000.0, 600.0),  # 长输 15km
        ]
        loads = {0: 50.0, 1: 80.0}
        stats = city_scale_dynamic_impact(pipes, loads, delta_t=30.0)
        assert stats[0].delay_negligible is True
        assert stats[1].delay_negligible is False
        assert stats[1].tau_delay_h > stats[0].tau_delay_h

    def test_missing_load_key_uses_default(self):
        """缺键管段回退到默认负荷 50 MW（不报错）。"""
        pipes = [("a", "b", 1000.0, 300.0)]
        stats = city_scale_dynamic_impact(pipes, {}, delta_t=30.0)
        assert len(stats) == 1
        assert stats[0].tau_rc_h > 0.0
        assert stats[0].tau_delay_h > 0.0

    def test_output_structure(self):
        """输出字段完整性。"""
        pipes = [("zone_a", "zone_b", 2000.0, 400.0)]
        stats = city_scale_dynamic_impact(pipes, {0: 50.0}, delta_t=30.0)
        s = stats[0]
        assert isinstance(s, PipeDynamicStats)
        assert s.pipe_id == 0
        assert s.from_node == "zone_a"
        assert s.to_node == "zone_b"
        assert s.diameter_mm == pytest.approx(400.0)
        assert s.length_m == pytest.approx(2000.0)
        assert isinstance(s.inertia_negligible, bool)
        assert isinstance(s.delay_negligible, bool)
