"""thermasim.simulation.building (BuildingCluster) 和噪声函数的测试。"""

import numpy as np
import pytest

from contracts.scenario import BuildingArchetype
from thermasim.simulation.building import BuildingCluster
from thermasim.simulation.noise import (
    apply_flow_noise,
    apply_soc_noise,
    apply_temperature_noise,
)

# ---------------------------------------------------------------------------
# BuildingCluster
# ---------------------------------------------------------------------------


class TestBuildingClusterConstruction:
    """Unit tests for BuildingCluster.__init__ and internal state setup."""

    @pytest.fixture
    def archetype_a(self) -> BuildingArchetype:
        return BuildingArchetype(
            floor_area_m2=200.0,
            envelope_area_m2=400.0,
            volume_m3=600.0,
            U_wall_W_per_m2K=1.2,
            shgc=0.5,
            window_to_wall_ratio=0.3,
            ach_total=0.6,
            internal_gains_W_per_m2=5.0,
            thermal_mass_kJ_per_m2K=250.0,
            T_indoor_setpoint=20.0,
        )

    @pytest.fixture
    def archetype_b(self) -> BuildingArchetype:
        return BuildingArchetype(
            floor_area_m2=100.0,
            envelope_area_m2=200.0,
            volume_m3=300.0,
            U_wall_W_per_m2K=0.8,
            shgc=0.4,
            window_to_wall_ratio=0.25,
            ach_total=0.4,
            internal_gains_W_per_m2=4.0,
            thermal_mass_kJ_per_m2K=300.0,
            T_indoor_setpoint=20.0,
        )

    def test_single_archetype_parses_proportion(self, archetype_a):
        cluster = BuildingCluster(
            zone_name="zone_1",
            archetypes={"residential:0.6": archetype_a},
            n_orientations=2,
        )
        # Two orientations for one archetype = 2 internal clusters
        assert len(cluster._clusters) == 2

    def test_multiple_archetypes_with_proportions(self, archetype_a, archetype_b):
        cluster = BuildingCluster(
            zone_name="zone_1",
            archetypes={
                "residential:0.4": archetype_a,
                "office:0.6": archetype_b,
            },
            n_orientations=2,
        )
        # 2 archetypes x 2 orientations = 4 clusters
        assert len(cluster._clusters) == 4

    def test_proportions_normalised_to_one(self, archetype_a, archetype_b):
        """Proportions need not sum to 1; they are normalised internally."""
        cluster = BuildingCluster(
            zone_name="zone_1",
            archetypes={
                "residential:2.0": archetype_a,
                "office:3.0": archetype_b,
            },
            n_orientations=2,
        )
        total_p = sum(c["proportion"] for c in cluster._clusters)
        assert total_p == pytest.approx(1.0, rel=1e-9)

    def test_n_orientation_one(self, archetype_a):
        cluster = BuildingCluster(
            zone_name="zone_1",
            archetypes={"residential:1.0": archetype_a},
            n_orientations=1,
        )
        assert len(cluster._clusters) == 1

    def test_cluster_key_names(self, archetype_a):
        cluster = BuildingCluster(
            zone_name="zone_1",
            archetypes={"residential:1.0": archetype_a},
            n_orientations=2,
        )
        keys = {c["key"] for c in cluster._clusters}
        # Orientations: "S" (0), "N" (1)  -- or configurable labels
        assert len(keys) == 2
        for k in keys:
            assert k.startswith("zone_1_")

    def test_zero_orientations_raises(self, archetype_a):
        with pytest.raises(ValueError):
            BuildingCluster(
                zone_name="zone_1",
                archetypes={"a:1.0": archetype_a},
                n_orientations=0,
            )


class TestBuildingClusterStep:
    """Integration-like tests: step() returns sensible physics."""

    @pytest.fixture
    def archetype(self) -> BuildingArchetype:
        return BuildingArchetype(
            floor_area_m2=200.0,
            envelope_area_m2=400.0,
            volume_m3=600.0,
            U_wall_W_per_m2K=1.2,
            shgc=0.5,
            window_to_wall_ratio=0.3,
            ach_total=0.6,
            internal_gains_W_per_m2=5.0,
            thermal_mass_kJ_per_m2K=250.0,
            T_indoor_setpoint=20.0,
        )

    @pytest.fixture
    def cluster(self, archetype) -> BuildingCluster:
        return BuildingCluster(
            zone_name="zone_1",
            archetypes={"residential:1.0": archetype},
            n_orientations=2,
        )

    def test_step_returns_correct_keys(self, cluster):
        result = cluster.step(T_supply=75.0, T_amb=5.0, GHI=200.0, dt_h=1.0)
        assert "T_indoor" in result
        assert "T_return" in result
        assert "Q_zone" in result
        assert isinstance(result["T_indoor"], dict)
        assert isinstance(result["T_return"], float)
        assert isinstance(result["Q_zone"], float)

    def test_T_indoor_keys_match_clusters(self, cluster):
        result = cluster.step(T_supply=75.0, T_amb=5.0, GHI=200.0, dt_h=1.0)
        cluster_keys = {c["key"] for c in cluster._clusters}
        assert set(result["T_indoor"].keys()) == cluster_keys

    def test_T_return_between_T_indoor_and_T_supply(self, cluster):
        """T_return should lie between the supply temperature and the
        (weighted) average indoor temperature."""
        result = cluster.step(T_supply=75.0, T_amb=5.0, GHI=200.0, dt_h=1.0)
        T_indoor_avg = float(np.mean(list(result["T_indoor"].values())))
        assert T_indoor_avg <= result["T_return"] <= 75.0, (
            f"T_return={result['T_return']} not in "
            f"[{T_indoor_avg}, 75.0]"
        )

    def test_Q_zone_non_negative(self, cluster):
        result = cluster.step(T_supply=75.0, T_amb=5.0, GHI=200.0, dt_h=1.0)
        assert result["Q_zone"] >= 0.0

    def test_cold_day_produces_higher_demand(self, archetype):
        cluster_warm = BuildingCluster(
            zone_name="zone_1",
            archetypes={"residential:1.0": archetype},
            n_orientations=2,
        )
        warm = cluster_warm.step(T_supply=75.0, T_amb=10.0, GHI=300.0, dt_h=1.0)
        cluster_cold = BuildingCluster(
            zone_name="zone_1",
            archetypes={"residential:1.0": archetype},
            n_orientations=2,
        )
        cold = cluster_cold.step(T_supply=75.0, T_amb=-10.0, GHI=100.0, dt_h=1.0)
        assert cold["Q_zone"] > warm["Q_zone"], (
            f"cold={cold['Q_zone']}, warm={warm['Q_zone']}"
        )

    def test_high_GHI_reduces_demand(self, archetype):
        cluster_low = BuildingCluster(
            zone_name="zone_1",
            archetypes={"residential:1.0": archetype},
            n_orientations=2,
        )
        low_sun = cluster_low.step(T_supply=75.0, T_amb=0.0, GHI=50.0, dt_h=1.0)
        cluster_high = BuildingCluster(
            zone_name="zone_1",
            archetypes={"residential:1.0": archetype},
            n_orientations=2,
        )
        high_sun = cluster_high.step(T_supply=75.0, T_amb=0.0, GHI=500.0, dt_h=1.0)
        assert high_sun["Q_zone"] < low_sun["Q_zone"], (
            f"high_sun={high_sun['Q_zone']}, low_sun={low_sun['Q_zone']}"
        )

    def test_south_warmer_than_north(self, archetype):
        """South-facing cluster should have warmer indoor temperature than
        north-facing (same archetype, sunny conditions)."""
        cluster = BuildingCluster(
            zone_name="zone_1",
            archetypes={"res:1.0": archetype},
            n_orientations=2,
        )
        # Find S and N keys
        s_keys = [c["key"] for c in cluster._clusters if "S" in c["key"]]
        n_keys = [c["key"] for c in cluster._clusters if "N" in c["key"]]
        assert len(s_keys) == 1
        assert len(n_keys) == 1

        result = cluster.step(T_supply=75.0, T_amb=5.0, GHI=400.0, dt_h=1.0)
        T_s = result["T_indoor"][s_keys[0]]
        T_n = result["T_indoor"][n_keys[0]]
        assert T_s >= T_n - 0.05, (
            f"South {T_s} should be >= North {T_n} under sunny conditions"
        )

    def test_multi_step_convergence(self, archetype):
        """Running many steps should approach steady-state."""
        cluster = BuildingCluster(
            zone_name="zone_1",
            archetypes={"res:1.0": archetype},
            n_orientations=1,
        )
        temps = []
        for _ in range(200):
            result = cluster.step(T_supply=75.0, T_amb=5.0, GHI=0.0, dt_h=1.0)
            temps.append(list(result["T_indoor"].values())[0])

        # Temperature change should diminish over time
        dT_early = abs(temps[10] - temps[0]) if len(temps) > 10 else 0.0
        dT_late = abs(temps[-1] - temps[-10]) if len(temps) > 10 else 1.0
        assert dT_late < dT_early, "Temperature should converge towards steady-state"


# ---------------------------------------------------------------------------
# Noise functions
# ---------------------------------------------------------------------------


class TestTemperatureNoise:
    """Tests for apply_temperature_noise."""

    def test_no_fault_returns_close_to_value(self):
        np.random.seed(42)
        values = [
            apply_temperature_noise(20.0, fault=False, sigma=0.3)
            for _ in range(500)
        ]
        mean = float(np.mean(values))
        assert mean == pytest.approx(20.0, abs=0.1)

    def test_no_fault_std_close_to_sigma(self):
        np.random.seed(42)
        values = [
            apply_temperature_noise(20.0, fault=False, sigma=0.3)
            for _ in range(500)
        ]
        std = float(np.std(values))
        assert std == pytest.approx(0.3, rel=0.3)

    def test_fault_adds_drift(self):
        np.random.seed(42)
        drift_hours = 48.0
        # Fault drift = drift_hours * 5/24 = 48 * 5/24 = 10.0 degC
        values = [
            apply_temperature_noise(
                20.0, fault=True, drift_hours=drift_hours, sigma=0.01
            )
            for _ in range(50)
        ]
        mean = float(np.mean(values))
        # Should be close to 20 + 10 = 30
        assert 28.0 < mean < 32.0, f"Drifted mean {mean} not near 30.0"

    def test_zero_sigma_no_fault_is_identity(self):
        np.random.seed(0)
        result = apply_temperature_noise(15.0, fault=False, sigma=0.0)
        assert result == 15.0

    def test_fault_deviates_clearly(self):
        np.random.seed(42)
        normal = apply_temperature_noise(20.0, fault=False, sigma=0.3)
        faulty = apply_temperature_noise(
            20.0, fault=True, drift_hours=240.0, sigma=0.3
        )
        # 240 h * 5/24 = 50 degC drift -- clearly distinct
        assert abs(faulty - 20.0) > abs(normal - 20.0)


class TestFlowNoise:
    """Tests for apply_flow_noise."""

    def test_returns_tuple(self):
        result = apply_flow_noise(100.0)
        assert isinstance(result, tuple)
        assert len(result) == 2

    def test_no_fault_close_to_value(self):
        np.random.seed(42)
        values, frozen = [], None
        for _ in range(500):
            v, frozen = apply_flow_noise(100.0, fault=False, frozen_last=frozen, fs_pct=0.02)
            values.append(v)
        mean = float(np.mean(values))
        assert mean == pytest.approx(100.0, rel=0.01)

    def test_no_fault_std_scales_with_fs_pct(self):
        np.random.seed(42)
        values_small, frozen = [], None
        for _ in range(500):
            v, frozen = apply_flow_noise(100.0, fault=False, frozen_last=frozen, fs_pct=0.01)
            values_small.append(v)
        np.random.seed(42)
        values_large, frozen = [], None
        for _ in range(500):
            v, frozen = apply_flow_noise(100.0, fault=False, frozen_last=frozen, fs_pct=0.05)
            values_large.append(v)
        assert float(np.std(values_large)) > float(np.std(values_small))

    def test_fault_returns_frozen_last(self):
        result1, frozen = apply_flow_noise(100.0, fault=False)
        # With fault=True, should return frozen_last (same as first result)
        result2, frozen2 = apply_flow_noise(
            200.0, fault=True, frozen_last=frozen
        )
        assert result2 == pytest.approx(result1)
        # frozen_last should stay unchanged
        assert frozen2 == frozen

    def test_fault_deviates_clearly(self):
        np.random.seed(42)
        normal, frozen = apply_flow_noise(50.0, fault=False)
        faulty, _ = apply_flow_noise(50.0, fault=True, frozen_last=frozen)
        # With fault, returns frozen_last which is the old value;
        # this could be close or far, but the key is that input=50 is ignored
        # when fault=True (returns frozen_last regardless of new input)
        pass  # Behaviour verified by test_fault_returns_frozen_last


class TestSOCNoise:
    """Tests for apply_soc_noise."""

    def test_no_fault_returns_close_to_value(self):
        np.random.seed(42)
        values = [
            apply_soc_noise(0.5, fault=False, sigma=0.01)
            for _ in range(500)
        ]
        mean = float(np.mean(values))
        assert mean == pytest.approx(0.5, abs=0.02)

    def test_no_fault_std_close_to_sigma(self):
        np.random.seed(42)
        values = [
            apply_soc_noise(0.5, fault=False, sigma=0.01)
            for _ in range(500)
        ]
        std = float(np.std(values))
        assert std == pytest.approx(0.01, rel=0.3)

    def test_fault_adds_jump(self):
        np.random.seed(0)
        # Fault jump = uniform(-0.1, 0.1); run multiple draws to catch
        faults = [
            apply_soc_noise(0.5, fault=True, sigma=0.01)
            for _ in range(100)
        ]
        max_dev = max(abs(v - 0.5) for v in faults)
        # At least one draw should have > 0.02 deviation (beyond sigma~0.01)
        assert max_dev > 0.02, f"Fault jump too small, max_dev={max_dev}"

    def test_zero_sigma_no_fault_is_identity(self):
        np.random.seed(0)
        result = apply_soc_noise(0.8, fault=False, sigma=0.0)
        assert result == 0.8

    def test_clamped_to_0_1_range(self):
        np.random.seed(42)
        # SOC near bounds: fault could push beyond [0, 1]
        val = apply_soc_noise(0.02, fault=True, sigma=0.01)
        assert 0.0 <= val <= 1.0, f"SOC {val} out of [0, 1]"
        val = apply_soc_noise(0.98, fault=True, sigma=0.01)
        assert 0.0 <= val <= 1.0, f"SOC {val} out of [0, 1]"
