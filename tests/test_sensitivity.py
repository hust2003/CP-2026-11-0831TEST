"""thermanexus.analysis.sensitivity 的测试 — 参数扫描。"""

import pytest

from thermanexus.analysis.sensitivity import parametric_sweep


def _fake_solve(param_value: float, config=None):
    """A fake solve_fn that returns a result dict with objective = param^2."""
    return {
        "total_cost": param_value**2,
        "total_emission_tco2": 100.0 - param_value,
    }


class TestParametricSweep:
    def test_output_length_matches_input(self):
        values = [1.0, 2.0, 3.0, 4.0, 5.0]
        results = parametric_sweep("carbon_price", values, config=None, solve_fn=_fake_solve)
        assert len(results) == len(values)

    def test_param_value_preserved(self):
        values = [1.0, 2.0, 3.0]
        results = parametric_sweep("carbon_price", values, config=None, solve_fn=_fake_solve)
        for r, v in zip(results, values, strict=True):
            assert r["_param_value"] == v

    def test_param_name_preserved(self):
        results = parametric_sweep("carbon_price", [1.0, 2.0], config=None, solve_fn=_fake_solve)
        for r in results:
            assert r["_param_name"] == "carbon_price"

    def test_empty_values(self):
        results = parametric_sweep("x", [], config=None, solve_fn=_fake_solve)
        assert results == []

    def test_result_contains_solve_output(self):
        values = [3.0]
        results = parametric_sweep("x", values, config=None, solve_fn=_fake_solve)
        assert results[0]["total_cost"] == pytest.approx(9.0)
        assert results[0]["total_emission_tco2"] == pytest.approx(97.0)

    def test_solve_fn_receives_param(self):
        captured = []

        def capture_solve(v, cfg):
            captured.append(v)
            return {"total_cost": v}

        parametric_sweep("p", [10.0, 20.0], config=None, solve_fn=capture_solve)
        assert captured == [10.0, 20.0]
