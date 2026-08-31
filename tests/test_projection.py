"""thermanexus.control.projection 的测试 — 投影 LP 可行性强制。"""

import numpy as np
import pytest


class TestProjectToFeasible:
    """project_to_feasible() — NN output → feasible dispatch via miniature LP."""

    @pytest.fixture
    def simple_state(self):
        """Minimal MPCState for a 2-zone, 3-source, 1-storage scenario."""
        from thermanexus.control.mpc import MPCState

        return MPCState(
            T_indoor=[20.0, 19.5],
            soc=[5.0],
            T_out_recent=[2.0] * 72,
        )

    @pytest.fixture
    def simple_input(self):
        """Minimal ModelInput: 48h, 2 zones, 3 sources, 1 storage."""
        from contracts import ModelInput

        return ModelInput(
            demand=np.full((48, 2), 50.0),
            T_ambient=np.full(48, 2.0),
            solar_irradiance=np.full(48, 100.0),
            electricity_price=np.full(48, 500.0),
            zone_ids=["zone_a", "zone_b"],
            source_ids=["coal_chp", "gas_boiler", "air_source_hp"],
            storage_ids=["ttes_1"],
            timesteps=list(range(48)),
        )

    @pytest.fixture
    def simple_config(self):
        """Minimal Config for testing."""
        from contracts import (
            ComfortConfig,
            Config,
            EconomicParams,
            FuelPrices,
            HeatingSeason,
            NetworkConfig,
            NetworkParams,
            OptimizationConfig,
            ScenarioMeta,
            SpatialConfig,
            TechnologyConfig,
            TechnologyOverride,
            TemporalConfig,
        )

        return Config(
            meta=ScenarioMeta(
                id="test-001",
                name="Test",
                description="Test config",
                base_preset="test",
                created="2026-06-19",
            ),
            spatial=SpatialConfig(
                zones=[],
                network=NetworkConfig(pipes=[]),
            ),
            temporal=TemporalConfig(
                heating_season=HeatingSeason(
                    start="11-15",
                    end="03-15",
                ),
                n_typical_days=12,
            ),
            comfort=ComfortConfig(T_min=18.0, T_max=22.0),
            economic=EconomicParams(
                discount_rate=0.05,
                fuel_prices=FuelPrices(
                    coal_CNY_per_MWh=100.0,
                    natural_gas_CNY_per_MWh=300.0,
                    biomass_CNY_per_MWh=200.0,
                ),
                electricity_price_CNY_per_MWh=500.0,
                grid_emission_factor_tCO2_per_MWh=0.6,
            ),
            network_params=NetworkParams(
                heat_loss_coefficient_W_per_mK_default=0.02,
                supply_temp_C=90.0,
                return_temp_C=50.0,
                ground_temp_C=10.0,
            ),
            technologies=TechnologyConfig(
                sources={
                    "coal_chp": TechnologyOverride(enabled=True),
                    "gas_boiler": TechnologyOverride(enabled=True),
                    "air_source_hp": TechnologyOverride(enabled=True),
                },
                storage={
                    "ttes_1": TechnologyOverride(enabled=True),
                },
            ),
            optimization=OptimizationConfig(
                pareto=False,
                solver_timeout_s=60,
            ),
        )

    def test_projection_preserves_band_feasible_raw_dispatch(
        self, simple_state, simple_input, simple_config
    ):
        """带内状态下可行（舒适代理不违约）的 raw dispatch 应被原样保留。

        2026-08-16 语义修正：投影不再强制 supply >= demand——LP 首小时在
        舒适带内靠热惯性滑行（欠供），NN 策略学到该行为；投影强制保供
        会把 cost 抬高数百 %。带内欠供由 comfort_lower 代理允许（
        supply >= demand + (t_min − t_current)/0.0036，t_current=20 时
        下限为 demand − 555）。
        """
        from thermanexus.control.projection import project_to_feasible

        rng = np.random.default_rng(42)
        dispatch_raw = {
            "coal_chp": {"zone_a": rng.uniform(1, 5), "zone_b": rng.uniform(1, 5)},
            "gas_boiler": {"zone_a": rng.uniform(0, 2), "zone_b": rng.uniform(0, 2)},
            "air_source_hp": {"zone_a": rng.uniform(0, 2), "zone_b": rng.uniform(0, 2)},
        }

        result = project_to_feasible(
            dispatch_raw, simple_state, simple_config, simple_input
        )

        # L1 目标下，可行 raw dispatch 应被保留（投影不抬高出力）
        total_raw = sum(
            dispatch_raw[src][z]
            for src in dispatch_raw
            for z in dispatch_raw[src]
        )
        total_proj = sum(
            result[src][z]
            for src in result
            for z in result[src]
        )
        assert total_proj <= total_raw + 1e-3, (
            f"Projection raised dispatch: {total_proj:.2f} > {total_raw:.2f}"
        )

    def test_projection_dispatch_nonnegative(
        self, simple_state, simple_input, simple_config
    ):
        """All dispatch values in the projected result must be non-negative."""
        from thermanexus.control.projection import project_to_feasible

        rng = np.random.default_rng(43)
        dispatch_raw = {
            "coal_chp": {"zone_a": rng.uniform(10, 30), "zone_b": rng.uniform(10, 30)},
            "gas_boiler": {"zone_a": rng.uniform(0, 10), "zone_b": rng.uniform(0, 10)},
            "air_source_hp": {"zone_a": rng.uniform(5, 15), "zone_b": rng.uniform(5, 15)},
        }

        result = project_to_feasible(
            dispatch_raw, simple_state, simple_config, simple_input
        )

        for src_key in result:
            for zone_id, val in result[src_key].items():
                assert val >= -1e-6, (
                    f"Source {src_key} zone {zone_id}: negative dispatch {val}"
                )

    def test_projection_dimensions_preserved(
        self, simple_state, simple_input, simple_config
    ):
        """Output dict preserves all source and zone keys from input."""
        from thermanexus.control.projection import project_to_feasible

        dispatch_raw = {
            "coal_chp": {"zone_a": 20.0, "zone_b": 20.0},
            "gas_boiler": {"zone_a": 5.0, "zone_b": 5.0},
            "air_source_hp": {"zone_a": 10.0, "zone_b": 10.0},
        }

        result = project_to_feasible(
            dispatch_raw, simple_state, simple_config, simple_input
        )

        assert set(result.keys()) == set(dispatch_raw.keys())
        for src in dispatch_raw:
            assert set(result[src].keys()) == set(dispatch_raw[src].keys())

    def test_projection_reduces_or_maintains_dispatch(
        self, simple_state, simple_input, simple_config
    ):
        """If dispatch_raw is infeasible (oversupply), projection should reduce it."""
        from thermanexus.control.projection import project_to_feasible

        # Gross oversupply — 1000 MW into a 50 MW demand zone
        dispatch_raw = {
            "coal_chp": {"zone_a": 500.0, "zone_b": 500.0},
            "gas_boiler": {"zone_a": 50.0, "zone_b": 50.0},
            "air_source_hp": {"zone_a": 50.0, "zone_b": 50.0},
        }

        result = project_to_feasible(
            dispatch_raw, simple_state, simple_config, simple_input
        )

        total_raw = sum(
            dispatch_raw[src][z] for src in dispatch_raw for z in dispatch_raw[src]
        )
        total_proj = sum(
            result[src][z] for src in result for z in result[src]
        )
        assert total_proj <= total_raw + 1e-6, (
            f"Projection increased total dispatch: {total_proj:.1f} > {total_raw:.1f}"
        )

    def test_projection_zero_dispatch_raw(
        self, simple_state, simple_input, simple_config
    ):
        """Zero dispatch_raw should be feasible (buildings stay cold temporarily)."""
        from thermanexus.control.projection import project_to_feasible

        dispatch_raw = {
            "coal_chp": {"zone_a": 0.0, "zone_b": 0.0},
            "gas_boiler": {"zone_a": 0.0, "zone_b": 0.0},
            "air_source_hp": {"zone_a": 0.0, "zone_b": 0.0},
        }

        result = project_to_feasible(
            dispatch_raw, simple_state, simple_config, simple_input
        )

        for src in result:
            for zone_id in result[src]:
                assert result[src][zone_id] >= -1e-6, (
                    f"Negative dispatch for {src}/{zone_id}: {result[src][zone_id]}"
                )

    def test_projection_output_is_dict_of_dicts(
        self, simple_state, simple_input, simple_config
    ):
        """Return type is dict[str, dict[str, float]]."""
        from thermanexus.control.projection import project_to_feasible

        dispatch_raw = {
            "coal_chp": {"zone_a": 25.0, "zone_b": 25.0},
        }

        result = project_to_feasible(
            dispatch_raw, simple_state, simple_config, simple_input
        )

        assert isinstance(result, dict)
        for src_key, zone_dict in result.items():
            assert isinstance(src_key, str)
            assert isinstance(zone_dict, dict)
            for zone_key, val in zone_dict.items():
                assert isinstance(zone_key, str)
                assert isinstance(val, float), (
                    f"Value for {src_key}/{zone_key} is {type(val)}"
                )

    def test_projection_respects_investment_capacities(
        self, simple_state, simple_input, simple_config
    ):
        """capacities 参数（投资解容量 {src: {zone: MW}}）→ 投影不超过容量。

        2026-08-16 实证：旧投影容量占位 1000 MW，NN 策略把煤电分派到
        未投资 site（容量 0）→ 成本口径按"幻影燃料"记账（LP 容量感知，
        NN 不感知）→ cost_diff 数百 %。修复：投影容量 = LP 同源
        ``_mpc_capacities``（未投资源钳 0）。
        """
        from thermanexus.control.projection import project_to_feasible

        dispatch_raw = {
            "coal_chp": {"zone_a": 500.0, "zone_b": 500.0},
            "gas_boiler": {"zone_a": 30.0, "zone_b": 30.0},
            "air_source_hp": {"zone_a": 10.0, "zone_b": 10.0},
        }
        # 投资解：coal 仅在 zone_a 有 5 MW；gas/ASHP 无容量（未投资）
        capacities = {"coal_chp": {"zone_a": 5.0, "zone_b": 0.0}}

        result = project_to_feasible(
            dispatch_raw, simple_state, simple_config, simple_input,
            capacities=capacities,
        )

        assert result["coal_chp"]["zone_a"] <= 5.0 + 1e-6, (
            f"coal zone_a 超容量：{result['coal_chp']['zone_a']}"
        )
        assert result["coal_chp"]["zone_b"] <= 1e-6, (
            f"coal zone_b 未投资仍分派：{result['coal_chp']['zone_b']}"
        )
        # 无 capacities 参数 → 维持占位宽松上界（现状行为）
        result2 = project_to_feasible(
            dispatch_raw, simple_state, simple_config, simple_input
        )
        assert result2["coal_chp"]["zone_a"] <= 1000.0 + 1e-6

    def test_projection_feasible_with_out_of_band_state(
        self, simple_state, simple_input, simple_config
    ):
        """带外观测（过热 T_indoor > T_max / 过冷 < T_min）下投影 LP 必须可行。

        2026-08-16 实证：闭环观测漂出舒适带后，旧 comfort_upper 代理
        （t_next <= t_max，等价 supply <= demand − Δt/0.0036）与旧
        thermal_balance（supply >= demand）矛盾 → LP infeasible →
        _step_nn 静默回退 _step_lp（每步）→ 负载下 5s 超时 → 闭环
        RuntimeError。修复后带外观测语义：
        - 过热：comfort_upper 封顶 supply <= demand（不恶化），允许欠供
          降温（comfort_lower 在 t_current > t_min 时放行）；
        - 过冷：comfort_lower 强制 supply >= demand（等价旧保供语义）。
        """
        from dataclasses import replace

        from thermanexus.control.projection import project_to_feasible

        dispatch_raw = {
            "coal_chp": {"zone_a": 25.0, "zone_b": 25.0},
            "gas_boiler": {"zone_a": 10.0, "zone_b": 10.0},
            "air_source_hp": {"zone_a": 5.0, "zone_b": 5.0},
        }

        # 过冷：必须保供（comfort_lower 等价旧 thermal_balance）
        state = replace(simple_state, T_indoor=[14.0, 15.0])
        result = project_to_feasible(dispatch_raw, state, simple_config, simple_input)
        for z_idx, zone_id in enumerate(simple_input.zone_ids):
            total_supply = sum(
                result[src][zone_id] for src in simple_input.source_ids
            )
            assert total_supply >= simple_input.demand[0, z_idx] - 1e-6, (
                f"过冷 state, zone {zone_id}: supply={total_supply:.2f}"
                f" < demand={simple_input.demand[0, z_idx]:.2f}"
            )

        # 过热：封顶不超供（comfort_upper t_next <= t_current）
        state = replace(simple_state, T_indoor=[25.0, 24.0])
        result = project_to_feasible(dispatch_raw, state, simple_config, simple_input)
        for z_idx, zone_id in enumerate(simple_input.zone_ids):
            total_supply = sum(
                result[src][zone_id] for src in simple_input.source_ids
            )
            assert total_supply <= simple_input.demand[0, z_idx] + 1e-3, (
                f"过热 state, zone {zone_id}: supply={total_supply:.2f}"
                f" > demand={simple_input.demand[0, z_idx]:.2f}（应封顶不恶化）"
            )

        # 恒非负
        for state in (
            replace(simple_state, T_indoor=[14.0, 15.0]),
            replace(simple_state, T_indoor=[25.0, 24.0]),
        ):
            result = project_to_feasible(dispatch_raw, state, simple_config, simple_input)
            for src in result:
                for zone_id, val in result[src].items():
                    assert val >= -1e-6, (
                        f"negative dispatch {src}/{zone_id}={val}"
                    )
