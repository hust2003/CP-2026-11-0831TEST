"""thermanexus.analysis.exergy 的测试 — 㶲效率指标。"""

import pytest

from thermanexus.analysis.exergy import (
    exergy_efficiency_by_grade,
    exergy_efficiency_by_period,
    exergy_efficiency_by_tech,
)


def _make_result():
    return {
        "exergy_input_high": 500.0,
        "exergy_input_medium": 300.0,
        "exergy_input_low": 200.0,
        "exergy_output_high": 400.0,
        "exergy_output_medium": 240.0,
        "exergy_output_low": 160.0,
        "exergy_input_by_tech": {
            "coal_chp": 500.0,
            "air_source_hp": 300.0,
            "solar_thermal": 200.0,
        },
        "exergy_output_by_tech": {
            "coal_chp": 400.0,
            "air_source_hp": 240.0,
            "solar_thermal": 160.0,
        },
        "exergy_by_period": {
            "Jan": {"input": 400.0, "output": 320.0},
            "Feb": {"input": 350.0, "output": 280.0},
            "Mar": {"input": 250.0, "output": 200.0},
        },
    }


class TestExergyEfficiencyByGrade:
    def test_high_grade_efficiency(self):
        eff = exergy_efficiency_by_grade(_make_result())
        assert eff["high"] == pytest.approx(400.0 / 500.0)

    def test_all_efficiencies_in_range(self):
        eff = exergy_efficiency_by_grade(_make_result())
        for v in eff.values():
            assert 0.0 <= v <= 1.0

    def test_keys(self):
        eff = exergy_efficiency_by_grade(_make_result())
        assert set(eff.keys()) == {"high", "medium", "low"}

    def test_zero_input(self):
        result = {
            "exergy_input_high": 0.0,
            "exergy_input_medium": 100.0,
            "exergy_input_low": 100.0,
            "exergy_output_high": 10.0,
            "exergy_output_medium": 80.0,
            "exergy_output_low": 90.0,
        }
        eff = exergy_efficiency_by_grade(result)
        assert eff["high"] == 0.0


class TestExergyEfficiencyByTech:
    def test_chp_efficiency(self):
        eff = exergy_efficiency_by_tech(_make_result())
        assert eff["coal_chp"] == pytest.approx(400.0 / 500.0)

    def test_keys_match_input(self):
        eff = exergy_efficiency_by_tech(_make_result())
        assert set(eff.keys()) == {"coal_chp", "air_source_hp", "solar_thermal"}


class TestExergyEfficiencyByPeriod:
    def test_january(self):
        eff = exergy_efficiency_by_period(_make_result())
        assert eff["Jan"] == pytest.approx(320.0 / 400.0)

    def test_all_periods(self):
        eff = exergy_efficiency_by_period(_make_result())
        assert set(eff.keys()) == {"Jan", "Feb", "Mar"}
