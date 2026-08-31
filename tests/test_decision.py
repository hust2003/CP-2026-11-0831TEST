"""thermanexus.analysis.decision 的测试 — 膝点检测。"""

import numpy as np

from thermanexus.analysis.decision import knee_point

# ---------------------------------------------------------------------------
# Helper — build a synthetic convex Pareto front
# ---------------------------------------------------------------------------


def _make_front(n: int = 20) -> list[dict]:
    """Generate *n* points along y = 1/x (convex, clear knee near origin)."""
    xs = np.linspace(1.0, 10.0, n)
    ys = 10.0 / xs  # cost-emission trade-off
    return [{"cost": float(x), "emission": float(y)} for x, y in zip(xs, ys, strict=True)]


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestKneePoint:
    def test_returns_dict_with_knee_angle(self):
        front = _make_front(20)
        result = knee_point(front)
        assert isinstance(result, dict)
        assert "cost" in result
        assert "emission" in result
        assert "knee_angle_deg" in result
        assert result["knee_angle_deg"] >= 0.0

    def test_knee_is_an_interior_point_not_endpoint(self):
        front = _make_front(20)
        result = knee_point(front)
        costs = [p["cost"] for p in front]
        # knee should not be at the extremes
        assert result["cost"] > costs[0]
        assert result["cost"] < costs[-1]

    def test_convex_front_knee_near_bend(self):
        # For y = 10/x, the sharpest bend is near small x where curve drops fast
        front = _make_front(20)
        result = knee_point(front)
        # knee should be in the first third of the cost range
        costs = [p["cost"] for p in front]
        assert result["cost"] < costs[len(costs) // 2]

    def test_custom_keys(self):
        front = [
            {"capex": 100.0, "opex": 50.0},
            {"capex": 120.0, "opex": 40.0},
            {"capex": 150.0, "opex": 30.0},
            {"capex": 200.0, "opex": 25.0},
            {"capex": 300.0, "opex": 22.0},
        ]
        result = knee_point(front, x_key="capex", y_key="opex")
        assert "knee_angle_deg" in result

    def test_two_points_returns_median(self):
        front = [
            {"cost": 100.0, "emission": 80.0},
            {"cost": 200.0, "emission": 20.0},
        ]
        result = knee_point(front)
        # Returns first of two (len//2 = 1 → index 1 → second point)
        assert result["knee_angle_deg"] == 0.0

    def test_single_point(self):
        front = [{"cost": 100.0, "emission": 50.0}]
        result = knee_point(front)
        assert result["cost"] == 100.0
        assert result["knee_angle_deg"] == 0.0

    def test_three_points(self):
        front = [
            {"cost": 100.0, "emission": 80.0},
            {"cost": 200.0, "emission": 20.0},
            {"cost": 300.0, "emission": 10.0},
        ]
        result = knee_point(front)
        # middle point should have the largest angle (only interior point)
        assert result["knee_angle_deg"] >= 0.0

    def test_flat_front_returns_some_point(self):
        # Nearly flat: cost varies, emission nearly constant
        front = [{"cost": float(i), "emission": 50.0} for i in range(10)]
        result = knee_point(front)
        assert "knee_angle_deg" in result

    def test_result_augments_original_not_mutates(self):
        front = _make_front(10)
        original_keys = set(front[5].keys())
        result = knee_point(front)
        # original dict is unchanged
        assert set(front[5].keys()) == original_keys
        # result has extra key
        assert "knee_angle_deg" in result
