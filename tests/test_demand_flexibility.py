"""demand_flexibility.py 测试。"""

import pytest

from thermanexus.analysis.demand_flexibility import (
    flexibility_utilization,
    implicit_demand_response_potential,
)


class TestFlexibilityUtilization:
    def test_no_preheat(self):
        """无预加热时指标为零。"""
        result = flexibility_utilization(
            t_indoor=[20.0, 20.0, 20.0], t_setpoint=20.0
        )
        assert result["preheat_hours"] == 0
        assert result["preheat_ratio"] == 0.0
        assert result["max_preheat_delta"] == 0.0

    def test_preheat_detected(self):
        """预加热被正确检测。"""
        result = flexibility_utilization(
            t_indoor=[20.0, 21.0, 22.0, 20.5], t_setpoint=20.0
        )
        # 21.0 > 20.5, 22.0 > 20.5, 20.5 not > 20.5
        assert result["preheat_hours"] == 2
        assert result["preheat_ratio"] == pytest.approx(50.0)
        assert result["max_preheat_delta"] == pytest.approx(2.0)

    def test_empty_input(self):
        """空输入返回零值。"""
        result = flexibility_utilization(t_indoor=[])
        assert result["preheat_hours"] == 0
        assert result["preheat_ratio"] == 0.0


class TestImplicitDemandResponsePotential:
    def test_basic_potential(self):
        """基本潜力计算：100 kWh/K × 2 K = 200 kWh。"""
        assert implicit_demand_response_potential(100.0, 2.0) == pytest.approx(200.0)

    def test_zero_mass(self):
        assert implicit_demand_response_potential(0.0, 2.0) == 0.0
