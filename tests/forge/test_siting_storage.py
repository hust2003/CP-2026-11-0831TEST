"""thermanexus.forge.siting_storage — 储能选址 GIS 可行性的测试。"""

import pytest

from thermanexus.forge.siting_storage import (
    StorageFeasibilityReport,
    check_storage_feasibility,
)


class TestStorageFeasibilityReport:
    def test_report_creation_feasible(self):
        report = StorageFeasibilityReport(
            zone_id="zone_a",
            storage_type="ptes",
            feasible=True,
            reason="",
        )
        assert report.feasible is True
        assert report.zone_id == "zone_a"
        assert report.storage_type == "ptes"

    def test_report_creation_infeasible_with_reason(self):
        report = StorageFeasibilityReport(
            zone_id="zone_b",
            storage_type="ates",
            feasible=False,
            reason="No aquifer present within 500 m",
        )
        assert report.feasible is False
        assert "aquifer" in report.reason.lower()


class TestCheckStorageFeasibility:
    @pytest.fixture
    def flat_land_layers(self):
        """Minimal GIS layers: flat terrain, no aquifer, standard geology."""
        return {
            "slope_deg": 3.0,          # < 15° → PTES OK
            "flood_zone": False,       # not in flood zone → PTES OK
            "land_cover": "urban",
            "geology": "granite",       # not suitable for BTES
            "aquifer_transmissivity": 0.0,  # no aquifer → ATES infeasible
            "aquifer_thickness_m": 0.0,
        }

    @pytest.fixture
    def steep_land_layers(self):
        """Steep terrain — PTES should be infeasible."""
        return {
            "slope_deg": 18.0,         # > 15° → PTES infeasible
            "flood_zone": False,
            "land_cover": "urban",
            "geology": "granite",
            "aquifer_transmissivity": 0.0,
            "aquifer_thickness_m": 0.0,
        }

    @pytest.fixture
    def aquifer_layers(self):
        """Aquifer present — ATES should be feasible."""
        return {
            "slope_deg": 2.0,
            "flood_zone": False,
            "land_cover": "urban",
            "geology": "sandstone",
            "aquifer_transmissivity": 50.0,  # m²/day
            "aquifer_thickness_m": 15.0,
        }

    def test_ptes_feasible_on_flat_land(self, flat_land_layers):
        report = check_storage_feasibility("zone_a", "ptes", flat_land_layers)
        assert report.feasible is True

    def test_ptes_infeasible_on_steep_slope(self, steep_land_layers):
        report = check_storage_feasibility("zone_a", "ptes", steep_land_layers)
        assert report.feasible is False
        assert "slope" in report.reason.lower()

    def test_ates_infeasible_without_aquifer(self, flat_land_layers):
        report = check_storage_feasibility("zone_a", "ates", flat_land_layers)
        assert report.feasible is False

    def test_ates_feasible_with_aquifer(self, aquifer_layers):
        report = check_storage_feasibility("zone_a", "ates", aquifer_layers)
        assert report.feasible is True

    @pytest.fixture
    def flood_zone_layers(self):
        """Flood zone — PTES should be infeasible."""
        return {
            "slope_deg": 3.0,
            "flood_zone": True,
            "land_cover": "urban",
            "geology": "sandstone",
            "aquifer_transmissivity": 0.0,
            "aquifer_thickness_m": 0.0,
        }

    def test_ptes_infeasible_in_flood_zone(self, flood_zone_layers):
        report = check_storage_feasibility("zone_c", "ptes", flood_zone_layers)
        assert report.feasible is False
        assert "flood" in report.reason.lower()

    @pytest.fixture
    def suitable_geology_layers(self):
        """Sandstone geology — BTES should be feasible."""
        return {
            "slope_deg": 3.0,
            "flood_zone": False,
            "land_cover": "urban",
            "geology": "sandstone",
            "aquifer_transmissivity": 0.0,
            "aquifer_thickness_m": 0.0,
        }

    def test_btes_infeasible_on_granite(self, flat_land_layers):
        report = check_storage_feasibility("zone_a", "btes", flat_land_layers)
        assert report.feasible is False
        assert "granite" in report.reason.lower()

    def test_btes_feasible_on_sandstone(self, suitable_geology_layers):
        report = check_storage_feasibility("zone_a", "btes", suitable_geology_layers)
        assert report.feasible is True

    def test_unknown_storage_type_raises_valueerror(self, flat_land_layers):
        with pytest.raises(ValueError, match="Unknown storage type"):
            check_storage_feasibility("zone_a", "caes", flat_land_layers)  # type: ignore[arg-type]
