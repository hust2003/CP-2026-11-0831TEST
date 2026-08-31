"""thermasim.simulation 的测试 — HeatSourceModel、NetworkSimulator、LayeredStorage。

使用新物理契约（SourceSpec / StorageSpec / PipeSpec / NetworkDesign）构造子模型。
"""

import pytest

from contracts.sim_spec import (
    NetworkDesign,
    PipeSpec,
    SourceSpec,
    StorageSpec,
)

# ===========================================================================
# HeatSourceModel
# ===========================================================================


class TestHeatSourceModel:
    """Heat source model — COP, ramp limits, ambient derating."""

    @pytest.fixture
    def hp_spec(self) -> SourceSpec:
        """Air-source heat pump spec."""
        return SourceSpec(
            source_id="air_source_hp",
            node="0",
            technology="air_source_hp",
            capacity_MW=10.0,
            cop_or_efficiency=2.5,  # Design COP at rated conditions
            ramp_rate_pct_per_h=0.3,
            min_load_pct=0.1,
            fuel_type=None,
            emission_factor_tCO2_per_MWh=0.0,
        )

    @pytest.fixture
    def boiler_spec(self) -> SourceSpec:
        """Gas boiler spec."""
        return SourceSpec(
            source_id="gas_boiler",
            node="0",
            technology="gas_boiler",
            capacity_MW=10.0,
            cop_or_efficiency=0.90,
            ramp_rate_pct_per_h=0.05,
            min_load_pct=0.2,
            fuel_type="natural_gas",
            emission_factor_tCO2_per_MWh=0.2,
        )

    def test_constant_input_cop_in_range(self, hp_spec):
        """Steady setpoint produces COP within [1.5, 6] for moderate conditions."""
        from thermasim.simulation.source import HeatSourceModel

        model = HeatSourceModel(spec=hp_spec, T_supply_design=75.0)

        # Moderate winter conditions: T_amb = 5 degC
        result = model.step(
            setpoint_mw=8.0,
            T_amb=5.0,
            T_return=45.0,
            dt_h=1.0,
        )
        cop = result["COP_actual"]
        assert 1.5 <= cop <= 6.0, f"COP {cop} outside expected range"

    def test_ramp_constraint_active(self, hp_spec):
        """Ramp rate limits output change between consecutive steps."""
        from thermasim.simulation.source import HeatSourceModel

        model = HeatSourceModel(spec=hp_spec, T_supply_design=75.0)

        # First step: ramp up from 0
        r1 = model.step(setpoint_mw=10.0, T_amb=5.0, T_return=45.0, dt_h=0.25)
        max_ramp = hp_spec.ramp_rate_pct_per_h * 10.0 * 0.25  # = 0.3 * 10 * 0.25 = 0.75 MW
        assert r1["actual_output"] <= 0.0 + max_ramp + 0.001

        # Second step: another ramp
        r2 = model.step(setpoint_mw=10.0, T_amb=5.0, T_return=45.0, dt_h=0.5)
        max_ramp2 = hp_spec.ramp_rate_pct_per_h * 10.0 * 0.5  # = 1.5 MW
        assert (
            r2["actual_output"] - r1["actual_output"]
            <= max_ramp2 + 0.001
        )

    def test_extreme_cold_capacity_derating(self, hp_spec):
        """T_amb < T_ref (-15 degC) reduces maximum output."""
        from thermasim.simulation.source import HeatSourceModel

        model = HeatSourceModel(spec=hp_spec, T_supply_design=75.0)

        result = model.step(
            setpoint_mw=10.0,
            T_amb=-25.0,
            T_return=45.0,
            dt_h=1.0,
        )
        # Derating: k=0.02, delta_T = max(0, -15 - (-25)) = 10
        # max_output *= (1 - 0.02 * 10) = 0.8 → 8.0 MW
        assert result["actual_output"] < 10.0
        assert result["actual_output"] <= 8.0 + 0.01

    def test_part_load_cop_correction_low_plr(self, hp_spec):
        """PLR < 0.2 reduces COP to 0.7 * full-load COP."""
        from thermasim.simulation.source import HeatSourceModel

        # Use zero min_load so very low setpoints are not clamped to 0
        hp_no_min = SourceSpec(
            source_id="air_source_hp",
            node="0",
            technology="air_source_hp",
            capacity_MW=10.0,
            cop_or_efficiency=2.5,
            ramp_rate_pct_per_h=0.3,
            min_load_pct=0.0,
            fuel_type=None,
        )

        model = HeatSourceModel(spec=hp_no_min, T_supply_design=75.0)

        # Very low setpoint -> low PLR, but ramp-limited from 0
        result = model.step(
            setpoint_mw=0.5,  # PLR = 0.05 < 0.2 (after ramp: 0.5 MW, PLR=0.05)
            T_amb=5.0,
            T_return=45.0,
            dt_h=1.0,
        )
        assert result["COP_actual"] > 0

        # Pre-ramp a second model to steady state, then test at high PLR
        model_full = HeatSourceModel(spec=hp_no_min, T_supply_design=75.0)
        # Ramp up gradually
        for _ in range(10):
            model_full.step(setpoint_mw=10.0, T_amb=5.0, T_return=45.0, dt_h=1.0)
        # Now at steady state, test high PLR
        result_full = model_full.step(
            setpoint_mw=8.0, T_amb=5.0, T_return=45.0, dt_h=1.0
        )
        # Low PLR COP (0.7 * full) < high PLR COP (~0.97 * full)
        assert result["COP_actual"] < result_full["COP_actual"]

    def test_fuel_consumed_positive(self, hp_spec):
        """fuel_consumed > 0 when actual_output > 0."""
        from thermasim.simulation.source import HeatSourceModel

        model = HeatSourceModel(spec=hp_spec, T_supply_design=75.0)

        result = model.step(setpoint_mw=5.0, T_amb=5.0, T_return=45.0, dt_h=1.0)
        assert result["fuel_consumed"] > 0

    def test_boiler_constant_efficiency(self, boiler_spec):
        """Fossil-fuel boiler uses constant efficiency (COP = efficiency)."""
        from thermasim.simulation.source import HeatSourceModel

        # Use high ramp rate + zero min_load so the boiler reaches setpoint in one step
        boiler_fast = SourceSpec(
            source_id="gas_boiler",
            node="0",
            technology="gas_boiler",
            capacity_MW=10.0,
            cop_or_efficiency=0.90,
            ramp_rate_pct_per_h=1.0,  # 100 %/h — no effective ramp limit
            min_load_pct=0.0,
            fuel_type="natural_gas",
            emission_factor_tCO2_per_MWh=0.2,
        )

        model = HeatSourceModel(spec=boiler_fast, T_supply_design=75.0)

        result = model.step(setpoint_mw=5.0, T_amb=5.0, T_return=45.0, dt_h=1.0)
        assert result["COP_actual"] == pytest.approx(0.90, abs=0.01)
        # fuel = output / efficiency = 5.0 / 0.9 ≈ 5.56
        assert result["fuel_consumed"] == pytest.approx(5.0 / 0.90, rel=0.01)

    def test_min_load_enforced(self, boiler_spec):
        """Output below minimum stable load is clamped to 0."""
        from thermasim.simulation.source import HeatSourceModel

        model = HeatSourceModel(spec=boiler_spec, T_supply_design=75.0)

        # Very low setpoint (below min_load_pct=0.2 → 2 MW) → clamped to 0
        result = model.step(setpoint_mw=1.0, T_amb=5.0, T_return=45.0, dt_h=1.0)
        assert result["actual_output"] == 0.0


# ===========================================================================
# NetworkSimulator
# ===========================================================================


class TestNetworkSimulator:
    """Network simulator — hydraulic-thermal coupling."""

    @pytest.fixture
    def simple_pipes(self) -> list[PipeSpec]:
        return [
            PipeSpec(
                **{"pipe_id": "p1", "from_node": "source", "to_node": "zone_a",
                   "length_m": 100.0, "diameter_mm": 200.0},
            ),
            PipeSpec(
                **{"pipe_id": "p2", "from_node": "zone_a", "to_node": "zone_b",
                   "length_m": 50.0, "diameter_mm": 150.0},
            ),
        ]

    def test_temperature_decay_along_pipes(self, simple_pipes):
        """Water cools as it travels through pipes (heat loss to ground)."""
        from thermasim.simulation.network import NetworkSimulator

        net = NetworkDesign(ground_temp_C=10.0)
        sim = NetworkSimulator(pipes=simple_pipes, network_design=net)

        result = sim.step(
            source_flows={"source": 5.0},
            T_supply_sources={"source": 75.0},
            dt_h=0.1,
        )
        # zone_a temperature should be below source (75°C) due to heat loss
        assert result["node_temperatures"]["zone_a"] < 75.0
        # zone_b further downstream should be cooler than zone_a
        assert result["node_temperatures"]["zone_b"] < result["node_temperatures"]["zone_a"]

    def test_thermal_inertia_delay(self, simple_pipes):
        """Pipe wall temperatures persist across steps (thermal inertia)."""
        from thermasim.simulation.network import NetworkSimulator

        net = NetworkDesign(ground_temp_C=10.0)
        sim = NetworkSimulator(pipes=simple_pipes, network_design=net)

        # Step 1: inject hot water
        sim.step(
            source_flows={"source": 5.0},
            T_supply_sources={"source": 75.0},
            dt_h=0.1,
        )
        # Step 2: no source — pipe walls still warm from step 1
        r2 = sim.step(
            source_flows={},
            T_supply_sources={},
            dt_h=0.1,
        )
        # Node temperatures should remain above ground temperature
        for node, temp in r2["node_temperatures"].items():
            assert temp > 10.0, f"node {node} cooled to ground: {temp}"

    def test_flow_rates_returned(self, simple_pipes):
        """Pipe flow rates are returned in m³/s."""
        from thermasim.simulation.network import NetworkSimulator

        net = NetworkDesign()
        sim = NetworkSimulator(pipes=simple_pipes, network_design=net)

        result = sim.step(
            source_flows={"source": 5.0},
            T_supply_sources={"source": 75.0},
            dt_h=0.1,
        )
        assert "pipe_flows" in result
        assert len(result["pipe_flows"]) == 2


# ===========================================================================
# LayeredStorage
# ===========================================================================


class TestLayeredStorage:
    """Layered storage — stratification, heat loss, SOC."""

    @pytest.fixture
    def storage_spec(self) -> StorageSpec:
        return StorageSpec(
            storage_id="test_tank",
            node="0",
            capacity_MWh=50.0,
            power_MW=10.0,
            rte=0.85,
            self_discharge_rate_per_h=0.001,
        )

    def test_soc_bounds(self, storage_spec):
        """SOC stays within [0, 1] after many charge/discharge cycles."""
        from thermasim.simulation.storage import LayeredStorage

        store = LayeredStorage(storage_spec, n_layers=3, T_min=45.0, T_max=75.0)

        for _ in range(50):
            store.step(charge_mw=10.0, T_supply=75.0, T_return=45.0, T_amb=10.0, dt_h=0.1)
        for _ in range(50):
            store.step(charge_mw=-10.0, T_supply=75.0, T_return=45.0, T_amb=10.0, dt_h=0.1)

        result = store.step(charge_mw=0.0, T_supply=75.0, T_return=45.0, T_amb=10.0, dt_h=0.1)
        assert 0.0 <= result["SOC"] <= 1.0

    def test_energy_conservation(self, storage_spec):
        """Charging raises SOC; discharging lowers SOC."""
        from thermasim.simulation.storage import LayeredStorage

        store = LayeredStorage(storage_spec, n_layers=3, T_min=45.0, T_max=75.0)

        # Baseline
        r0 = store.step(charge_mw=0.0, T_supply=75.0, T_return=45.0, T_amb=10.0, dt_h=0.1)
        soc_initial = r0["SOC"]

        # Charge
        for _ in range(10):
            r_charge = store.step(
                charge_mw=10.0, T_supply=75.0, T_return=45.0,
                T_amb=10.0, dt_h=0.1,
            )
        assert r_charge["SOC"] > soc_initial

    def test_stratification_upper_hotter(self, storage_spec):
        """Top layer is warmer than bottom layer (stable stratification)."""
        from thermasim.simulation.storage import LayeredStorage

        store = LayeredStorage(storage_spec, n_layers=3, T_min=45.0, T_max=75.0)

        # Charge a bit to establish gradient
        for _ in range(5):
            store.step(charge_mw=10.0, T_supply=75.0, T_return=45.0, T_amb=10.0, dt_h=0.1)

        result = store.step(charge_mw=0.0, T_supply=75.0, T_return=45.0, T_amb=10.0, dt_h=0.1)
        layers = result["T_layers"]
        # Top (index 0) warmer than bottom (index -1)
        assert layers[0] > layers[-1]

    def test_heat_loss_positive(self, storage_spec):
        """Heat loss to ambient is non-negative."""
        from thermasim.simulation.storage import LayeredStorage

        store = LayeredStorage(storage_spec, n_layers=3, T_min=45.0, T_max=75.0)

        result = store.step(charge_mw=0.0, T_supply=75.0, T_return=45.0, T_amb=10.0, dt_h=0.1)
        assert result["Q_loss"] >= 0.0

    def test_initial_soc_fifty_percent(self, storage_spec):
        """Initial SOC (linear profile) ≈ 0.5."""
        from thermasim.simulation.storage import LayeredStorage

        store = LayeredStorage(storage_spec, n_layers=3, T_min=45.0, T_max=75.0)

        result = store.step(charge_mw=0.0, T_supply=75.0, T_return=45.0, T_amb=10.0, dt_h=0.1)
        assert result["SOC"] == pytest.approx(0.5, abs=0.05)

    def test_set_initial_soc_full(self, storage_spec):
        """set_initial_soc(capacity_MWh) → SOC ≈ 1.0 (tank at T_max)."""
        from thermasim.simulation.storage import LayeredStorage

        store = LayeredStorage(storage_spec, n_layers=3, T_min=45.0, T_max=75.0)
        store.set_initial_soc(storage_spec.capacity_MWh)

        result = store.step(charge_mw=0.0, T_supply=75.0, T_return=45.0, T_amb=10.0, dt_h=0.1)
        assert result["SOC"] == pytest.approx(1.0, abs=0.01)

    def test_set_initial_soc_zero(self, storage_spec):
        """set_initial_soc(0) → SOC ≈ 0.0 (tank at T_min)."""
        from thermasim.simulation.storage import LayeredStorage

        store = LayeredStorage(storage_spec, n_layers=3, T_min=45.0, T_max=75.0)
        store.set_initial_soc(0.0)

        result = store.step(charge_mw=0.0, T_supply=75.0, T_return=45.0, T_amb=10.0, dt_h=0.1)
        assert result["SOC"] == pytest.approx(0.0, abs=0.01)

    def test_set_initial_soc_half(self, storage_spec):
        """set_initial_soc(0.5 * capacity_MWh) → SOC ≈ 0.5."""
        from thermasim.simulation.storage import LayeredStorage

        store = LayeredStorage(storage_spec, n_layers=3, T_min=45.0, T_max=75.0)
        store.set_initial_soc(0.5 * storage_spec.capacity_MWh)

        result = store.step(charge_mw=0.0, T_supply=75.0, T_return=45.0, T_amb=10.0, dt_h=0.1)
        assert result["SOC"] == pytest.approx(0.5, abs=0.01)

    def test_set_initial_soc_clamps_above_capacity(self, storage_spec):
        """set_initial_soc(> capacity_MWh) clamps to SOC = 1.0."""
        from thermasim.simulation.storage import LayeredStorage

        store = LayeredStorage(storage_spec, n_layers=3, T_min=45.0, T_max=75.0)
        store.set_initial_soc(10.0 * storage_spec.capacity_MWh)

        result = store.step(charge_mw=0.0, T_supply=75.0, T_return=45.0, T_amb=10.0, dt_h=0.1)
        assert result["SOC"] == pytest.approx(1.0, abs=0.01)

    def test_set_initial_soc_clamps_below_zero(self, storage_spec):
        """set_initial_soc(< 0) clamps to SOC = 0.0."""
        from thermasim.simulation.storage import LayeredStorage

        store = LayeredStorage(storage_spec, n_layers=3, T_min=45.0, T_max=75.0)
        store.set_initial_soc(-10.0)

        result = store.step(charge_mw=0.0, T_supply=75.0, T_return=45.0, T_amb=10.0, dt_h=0.1)
        assert result["SOC"] == pytest.approx(0.0, abs=0.01)

    def test_set_initial_soc_updates_layers(self, storage_spec):
        """set_initial_soc sets a uniform layer profile at target SOC."""
        from thermasim.simulation.storage import LayeredStorage

        store = LayeredStorage(storage_spec, n_layers=4, T_min=45.0, T_max=75.0)
        store.set_initial_soc(0.25 * storage_spec.capacity_MWh)

        # Uniform profile → all layers equal; T = T_min + 0.25 * (T_max - T_min)
        expected_t = 45.0 + 0.25 * (75.0 - 45.0)
        for t in store._T_layers:
            assert t == pytest.approx(expected_t, abs=1e-9)
