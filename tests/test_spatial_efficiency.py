"""spatial_efficiency.py 测试。"""

import pytest

from thermanexus.analysis.spatial_efficiency import (
    compute_zone_area_estimate,
    spatial_coverage_efficiency,
)


class TestSpatialCoverageEfficiency:
    def test_basic_metrics(self):
        """基本指标计算正确。"""
        result = spatial_coverage_efficiency(
            pipe_lengths_m={("z1", "z2"): 1000.0, ("z2", "z3"): 2000.0},
            zone_areas_km2={"z1": 1.0, "z2": 2.0, "z3": 1.5},
            source_capacities_mw={"src1": 50.0, "src2": 30.0},
            source_zones={"src1": "z1", "src2": "z2"},
            total_heat_supplied_mwh=1000.0,
            total_heat_loss_mwh=50.0,
        )
        # network_density = (3 km) / (4.5 km²) = 0.667 m/km²
        assert result["network_density"] == pytest.approx(3.0 / 4.5, rel=1e-3)
        # distribution_loss_ratio = 50/1000 * 100 = 5%
        assert result["distribution_loss_ratio"] == pytest.approx(5.0)
        assert result["weighted_delivery_radius"] > 0

    def test_zero_area_returns_zero_density(self):
        """面积为零时 density = 0。"""
        result = spatial_coverage_efficiency(
            pipe_lengths_m={("z1", "z2"): 1000.0},
            zone_areas_km2={},
            source_capacities_mw={"src1": 50.0},
            source_zones={"src1": "z1"},
            total_heat_supplied_mwh=100.0,
            total_heat_loss_mwh=5.0,
        )
        assert result["network_density"] == 0.0

    def test_zero_loss_returns_zero_ratio(self):
        """零热损时 loss ratio = 0。"""
        result = spatial_coverage_efficiency(
            pipe_lengths_m={("z1", "z2"): 1000.0},
            zone_areas_km2={"z1": 1.0},
            source_capacities_mw={"src1": 50.0},
            source_zones={"src1": "z1"},
            total_heat_supplied_mwh=100.0,
            total_heat_loss_mwh=0.0,
        )
        assert result["distribution_loss_ratio"] == 0.0

    def test_zero_supply_returns_zero_ratio(self):
        """零供热量时 loss ratio = 0（避免除零）。"""
        result = spatial_coverage_efficiency(
            pipe_lengths_m={},
            zone_areas_km2={"z1": 1.0},
            source_capacities_mw={},
            source_zones={},
            total_heat_supplied_mwh=0.0,
            total_heat_loss_mwh=0.0,
        )
        assert result["distribution_loss_ratio"] == 0.0


class TestComputeZoneAreaEstimate:
    def test_basic_area(self):
        """峰值 10 MW / 5000 kW/km² = 2 km²。"""
        area = compute_zone_area_estimate("z1", demand_peak_mw=10.0)
        assert area == pytest.approx(2.0)

    def test_zero_density_returns_zero(self):
        assert compute_zone_area_estimate("z1", 10.0, heat_density_kw_per_km2=0.0) == 0.0
