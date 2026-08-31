"""thermanexus.analysis.quality 的测试 — 耦合强度。"""

import numpy as np
import pytest

from thermanexus.analysis.quality import coupling_strength


class TestCouplingStrength:
    def test_positive_correlation(self):
        """When grade shadow price and electricity price move together."""
        lambda_grade = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
        electricity_price = np.array([10.0, 20.0, 30.0, 40.0, 50.0])
        report = coupling_strength(lambda_grade, electricity_price)
        assert report["pearson_r"] == pytest.approx(1.0, abs=0.01)

    def test_negative_correlation(self):
        lambda_grade = np.array([5.0, 4.0, 3.0, 2.0, 1.0])
        electricity_price = np.array([10.0, 20.0, 30.0, 40.0, 50.0])
        report = coupling_strength(lambda_grade, electricity_price)
        assert report["pearson_r"] == pytest.approx(-1.0, abs=0.01)

    def test_no_correlation(self):
        np.random.seed(42)
        x = np.random.randn(100)
        y = np.random.randn(100)
        report = coupling_strength(x, y)
        assert -0.3 < report["pearson_r"] < 0.3

    def test_coefficient_in_range(self):
        lambda_grade = np.array([1.0, 2.0, 1.5, 3.0, 2.5])
        electricity_price = np.array([0.5, 0.6, 0.4, 0.8, 0.7])
        report = coupling_strength(lambda_grade, electricity_price)
        assert -1.0 <= report["pearson_r"] <= 1.0
        assert -1.0 <= report["spearman_r"] <= 1.0

    def test_constant_input(self):
        x = np.array([1.0] * 10)
        y = np.array([2.0] * 10)
        report = coupling_strength(x, y)
        # Constant arrays produce NaN correlation → reported as 0.0
        assert report["pearson_r"] == 0.0

    def test_returns_dict_with_expected_keys(self):
        x = np.array([1.0, 2.0, 3.0])
        y = np.array([2.0, 4.0, 6.0])
        report = coupling_strength(x, y)
        assert "pearson_r" in report
        assert "spearman_r" in report
        assert "p_value" in report

    def test_length_mismatch_raises(self):
        x = np.array([1.0, 2.0, 3.0])
        y = np.array([1.0, 2.0])
        with pytest.raises(ValueError, match="same length"):
            coupling_strength(x, y)

    def test_too_few_points(self):
        x = np.array([1.0])
        y = np.array([2.0])
        report = coupling_strength(x, y)
        assert report["pearson_r"] == 0.0
