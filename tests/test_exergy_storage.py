"""thermanexus.analysis.exergy 的测试 — TCES 品位-时间分析。"""

import numpy as np

from thermanexus.analysis.exergy import (
    GradeTimeMatrix,
    grade_time_map,
    high_grade_utilization,
    tces_charging_penalty,
)


def _make_dispatch_tces():
    return {
        "tces_charge_mw": [0.0] * 8 + [20.0] * 8 + [0.0] * 8,
        "tces_discharge_mw": [10.0] * 8 + [0.0] * 8 + [15.0] * 8,
    }


def _make_dispatch_ptes():
    return {
        "ptes_charge_mw": [0.0] * 12 + [15.0] * 6 + [0.0] * 6,
        "ptes_discharge_mw": [20.0] * 6 + [0.0] * 12 + [10.0] * 6,
    }


class TestGradeTimeMap:
    def test_returns_grade_time_matrix(self):
        dispatch = {
            "high_grade_output": [50.0] * 24,
            "medium_grade_output": [30.0] * 24,
            "low_grade_output": [20.0] * 24,
        }
        result = grade_time_map(dispatch)
        assert isinstance(result, GradeTimeMatrix)
        assert result.high_band.shape == (24,)
        assert result.medium_band.shape == (24,)
        assert result.low_band.shape == (24,)
        assert result.tces_charge.shape == (24,)

    def test_bands_sum_to_total(self):
        dispatch = {
            "high_grade_output": [50.0] * 24,
            "medium_grade_output": [30.0] * 24,
            "low_grade_output": [20.0] * 24,
        }
        result = grade_time_map(dispatch)
        total = result.high_band + result.medium_band + result.low_band
        np.testing.assert_allclose(total, np.full(24, 100.0))

    def test_all_bands_same_length(self):
        dispatch = {
            "high_grade_output": [10.0] * 12,
            "medium_grade_output": [5.0] * 12,
            "low_grade_output": [2.0] * 12,
        }
        result = grade_time_map(dispatch)
        n = len(dispatch["high_grade_output"])
        assert len(result.high_band) == n
        assert len(result.medium_band) == n
        assert len(result.low_band) == n


class TestTcesChargingPenalty:
    def test_returns_dict(self):
        result = tces_charging_penalty(_make_dispatch_tces(), _make_dispatch_ptes())
        assert isinstance(result, dict)
        assert "tces_charging_loss_mwh" in result
        assert "ptes_charging_loss_mwh" in result

    def test_penalty_nonnegative(self):
        result = tces_charging_penalty(_make_dispatch_tces(), _make_dispatch_ptes())
        assert result["tces_charging_loss_mwh"] >= 0
        assert result["ptes_charging_loss_mwh"] >= 0


class TestHighGradeUtilization:
    def test_utilization_in_range(self):
        dispatch = {"coal_chp": [100.0] * 24, "gas_boiler": [50.0] * 24}
        result = high_grade_utilization(dispatch, high_grade_ids=["coal_chp", "gas_boiler"])
        assert 0.0 <= result <= 1.0

    def test_no_high_grade(self):
        dispatch = {"solar_thermal": [10.0] * 24}
        result = high_grade_utilization(dispatch, high_grade_ids=["coal_chp"])
        assert result == 0.0
