"""P2-B 测试：decompose_marginal_price + thermal_homogeneity_index。"""

import pytest

from thermanexus.analysis.economics import decompose_marginal_price
from thermanexus.analysis.metrics import thermal_homogeneity_index


class TestDecomposeMarginalPrice:
    def test_basic_decomposition(self):
        result = decompose_marginal_price(
            energy_price_cny_per_mwh=100.0,
            congestion_component=20.0,
            loss_component=5.0,
        )
        assert result["energy"] == pytest.approx(100.0)
        assert result["congestion"] == pytest.approx(20.0)
        assert result["loss"] == pytest.approx(5.0)
        assert result["total"] == pytest.approx(125.0)

    def test_zero_components(self):
        result = decompose_marginal_price(energy_price_cny_per_mwh=80.0)
        assert result["total"] == pytest.approx(80.0)
        assert result["congestion"] == 0.0


class TestThermalHomogeneityIndex:
    def test_empty_input(self):
        assert thermal_homogeneity_index({}) == {}

    def test_single_zone(self):
        """单 zone 返回 0.5（无配对 = 不相关基线）。"""
        result = thermal_homogeneity_index({"z1": [1.0, 2.0, 3.0]})
        assert result["z1"] == pytest.approx(0.5)

    def test_perfectly_correlated(self):
        """完全正相关的 zone 对 HI ≈ 0（同步 = 无互补效益）。"""
        result = thermal_homogeneity_index({
            "z1": [1.0, 2.0, 3.0, 4.0],
            "z2": [2.0, 4.0, 6.0, 8.0],
        })
        assert result["z1"] == pytest.approx(0.0, abs=1e-6)
        assert result["z2"] == pytest.approx(0.0, abs=1e-6)

    def test_anti_correlated(self):
        """完全负相关的 zone 对 HI ≈ 1（最大互补效益）。"""
        result = thermal_homogeneity_index({
            "z1": [1.0, 2.0, 3.0, 4.0],
            "z2": [4.0, 3.0, 2.0, 1.0],
        })
        assert result["z1"] == pytest.approx(1.0, abs=1e-6)

    def test_range(self):
        """HI 值在 [0, 1] 范围内。"""
        result = thermal_homogeneity_index({
            "z1": [1.0, 2.0, 3.0],
            "z2": [3.0, 1.0, 2.0],
            "z3": [2.0, 3.0, 1.0],
        })
        for hi in result.values():
            assert 0.0 <= hi <= 1.0
