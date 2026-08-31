"""thermanexus.forge.pipe_sizing — 离散管径枚举的测试。"""

import numpy as np

from thermanexus.forge.pipe_sizing import enumerate_pipe_diameters


class FakeSolveResult:
    """Mock SolveResult — avoid importing from optimization/ (not yet implemented)."""

    def __init__(self, objective, status="optimal", solver_time_s=0.1):
        self.objective = objective
        self.status = status
        self.solver_time_s = solver_time_s


class FakePipeDef:
    """Mock PipeDef with the field names from PipeDef.model_fields."""

    def __init__(self, from_zone, to_zone, length_m, diameter_mm, is_existing=False):
        self.from_zone = from_zone
        self.to_zone = to_zone
        self.length_m = length_m
        self.diameter_mm = diameter_mm
        self.is_existing = is_existing


class FakeConfig:
    """Minimal mock Config for pipe_sizing tests."""

    pass


def _make_fake_model_input(zone_ids, demand_mw=1.0, n_t=24):
    """Create a minimal ModelInput-like object for tests."""
    from contracts import ModelInput

    return ModelInput(
        demand=np.full((n_t, len(zone_ids)), demand_mw, dtype=np.float64),
        T_ambient=np.zeros(n_t, dtype=np.float64),
        solar_irradiance=np.zeros(n_t, dtype=np.float64),
        electricity_price=np.ones(n_t, dtype=np.float64),
        zone_ids=zone_ids,
        source_ids=["source_a"],
        storage_ids=[],
        timesteps=list(range(n_t)),
    )


class TestEnumeratePipeDiameters:
    def test_returns_dict_keyed_by_zone_pair(self):
        pipes = [FakePipeDef("zone_a", "zone_b", 500.0, 300.0)]
        config = FakeConfig()
        model_input = _make_fake_model_input(["zone_a", "zone_b"])

        def fake_solve(model, objective):
            return FakeSolveResult(objective=1_000_000.0)

        result = enumerate_pipe_diameters(
            pipes=pipes,
            config=config,
            model_input=model_input,
            solve_fn=fake_solve,
            build_investment_fn=None,
            diameter_options=[200.0, 300.0, 400.0],
        )
        assert isinstance(result, dict)
        assert ("zone_a", "zone_b") in result

    def test_optimal_diameter_in_options(self):
        pipes = [FakePipeDef("zone_a", "zone_b", 500.0, 300.0)]
        config = FakeConfig()
        model_input = _make_fake_model_input(["zone_a", "zone_b"])

        call_count = [0]

        def fake_solve(model, objective):
            call_count[0] += 1
            costs = [1_200_000.0, 1_000_000.0, 950_000.0]
            idx = min(call_count[0] - 1, 2)
            return FakeSolveResult(objective=costs[idx])

        def fake_build(pipe, d_mm, all_pipes):
            # Return anything truthy; model is just a token passed to solve_fn
            return object()

        result = enumerate_pipe_diameters(
            pipes=pipes,
            config=config,
            model_input=model_input,
            solve_fn=fake_solve,
            build_investment_fn=fake_build,
            diameter_options=[200.0, 300.0, 400.0],
        )
        diam = result[("zone_a", "zone_b")]
        assert diam in {200.0, 300.0, 400.0}

    def test_empty_pipes_returns_empty_dict(self):
        config = FakeConfig()
        model_input = _make_fake_model_input([])

        def fake_solve(model, objective):
            return FakeSolveResult(objective=0.0)

        result = enumerate_pipe_diameters(
            pipes=[],
            config=config,
            model_input=model_input,
            solve_fn=fake_solve,
            build_investment_fn=None,
        )
        assert result == {}

    def test_default_diameter_options_is_chinese_standard(self):
        pipes = [FakePipeDef("zone_a", "zone_b", 500.0, 300.0)]
        config = FakeConfig()
        model_input = _make_fake_model_input(["zone_a", "zone_b"])

        def fake_solve(model, objective):
            return FakeSolveResult(objective=1_000_000.0)

        result = enumerate_pipe_diameters(
            pipes=pipes,
            config=config,
            model_input=model_input,
            solve_fn=fake_solve,
            build_investment_fn=None,
            diameter_options=None,
        )
        assert ("zone_a", "zone_b") in result
        diam = result[("zone_a", "zone_b")]
        assert 200.0 <= diam <= 1200.0

    def test_existing_pipe_skipped(self):
        pipes = [FakePipeDef("zone_a", "zone_b", 500.0, 350.0, is_existing=True)]
        config = FakeConfig()
        model_input = _make_fake_model_input(["zone_a", "zone_b"])

        def fake_solve(model, objective):
            return FakeSolveResult(objective=0.0)

        result = enumerate_pipe_diameters(
            pipes=pipes,
            config=config,
            model_input=model_input,
            solve_fn=fake_solve,
            build_investment_fn=None,
        )
        assert result[("zone_a", "zone_b")] == 350.0
