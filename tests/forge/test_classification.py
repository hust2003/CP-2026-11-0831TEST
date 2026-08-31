"""thermanexus.forge.classification — 范式规则引擎的测试。"""

from thermanexus.forge.classification import (
    ParadigmLabel,
    classify_all_zones,
    classify_zone,
)


class TestParadigmLabel:
    def test_label_creation_centralized(self):
        label = ParadigmLabel(
            zone_id="zone_a",
            paradigm="centralized_loop",
            heat_density_W_per_m2=80.0,
            confidence=0.85,
        )
        assert label.paradigm == "centralized_loop"
        assert 0.0 <= label.confidence <= 1.0

    def test_label_creation_standalone(self):
        label = ParadigmLabel(
            zone_id="zone_b",
            paradigm="standalone_hp",
            heat_density_W_per_m2=12.0,
            confidence=0.90,
        )
        assert label.paradigm == "standalone_hp"


class TestClassifyZone:
    def test_high_density_centralized(self):
        result = classify_zone("zone_a", heat_density_W_per_m2=80.0)
        assert result.paradigm == "centralized_loop"
        assert result.confidence > 0.5

    def test_medium_density_microgrid(self):
        result = classify_zone("zone_b", heat_density_W_per_m2=35.0)
        assert result.paradigm == "microgrid"

    def test_low_density_standalone(self):
        result = classify_zone("zone_c", heat_density_W_per_m2=10.0)
        assert result.paradigm == "standalone_hp"

    def test_density_coeff_downgrades_microgrid_to_standalone(self):
        """Low density coefficient (< 0.3) should downgrade one tier."""
        result = classify_zone(
            "zone_d", heat_density_W_per_m2=35.0, density_coeff=0.2
        )
        # microgrid (35 → microgrid) + low density → standalone_hp
        assert result.paradigm == "standalone_hp"

    def test_density_coeff_downgrades_centralized_to_microgrid(self):
        result = classify_zone(
            "zone_e", heat_density_W_per_m2=60.0, density_coeff=0.25
        )
        # centralized (60 → loop) + low density → microgrid
        assert result.paradigm == "microgrid"

    def test_density_coeff_none_no_crash(self):
        """density_coeff=None should fall back to heat-density-only classification."""
        result = classify_zone("zone_f", heat_density_W_per_m2=35.0, density_coeff=None)
        assert result.paradigm == "microgrid"

    def test_existing_pipes_force_centralized(self):
        """Existing pipes → always centralized_loop (retrofit scenario)."""
        result = classify_zone(
            "zone_g", heat_density_W_per_m2=15.0, has_existing_pipes=True
        )
        assert result.paradigm == "centralized_loop"

    def test_boundary_exactly_50(self):
        """Heat density = 50 exactly → centralized_loop (upper tier)."""
        result = classify_zone("zone_h", heat_density_W_per_m2=50.0)
        assert result.paradigm == "centralized_loop"

    def test_boundary_exactly_20(self):
        """Heat density = 20 exactly → microgrid (upper tier)."""
        result = classify_zone("zone_i", heat_density_W_per_m2=20.0)
        assert result.paradigm == "microgrid"


class TestClassifyAllZones:
    def test_returns_correct_count(self):
        """Minimal integration: classify_all_zones calls classify_zone per zone."""
        # We test with mock ZoneConfig-like objects that have .id
        class FakeZone:
            def __init__(self, zid):
                self.id = zid

        zones = [FakeZone("a"), FakeZone("b"), FakeZone("c")]
        heat_densities = {"a": 80.0, "b": 35.0, "c": 10.0}
        results = classify_all_zones(zones, heat_densities)
        assert len(results) == 3
        paradigms = {r.zone_id: r.paradigm for r in results}
        assert paradigms["a"] == "centralized_loop"
        assert paradigms["b"] == "microgrid"
        assert paradigms["c"] == "standalone_hp"
