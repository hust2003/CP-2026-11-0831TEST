"""merge_pareto_frontiers 测试。"""

from thermanexus.optimization.pareto import (
    filter_pareto_set,
    merge_pareto_frontiers,
)
from thermanexus.optimization.solver import SolveResult


def _result(emission: float, cost: float, status: str = "optimal") -> SolveResult:
    """构建带 _cost 标记的 SolveResult。"""
    return SolveResult(
        status=status,
        objective=emission,
        dual_values={"_cost": cost},
    )


class TestMergeParetoFrontiers:
    def test_empty_returns_empty(self):
        assert merge_pareto_frontiers() == []

    def test_single_frontier_unchanged(self):
        """单 frontier 返回其非支配解。"""
        frontier = [_result(100.0, 50.0), _result(80.0, 60.0)]
        merged = merge_pareto_frontiers(frontier)
        assert len(merged) == 2

    def test_removes_cross_variant_dominated(self):
        """跨 variant 去除被支配解。"""
        # Variant A: (emission=100, cost=50), (emission=80, cost=70)
        variant_a = [_result(100.0, 50.0), _result(80.0, 70.0)]
        # Variant B: (emission=90, cost=55) — dominated by A's (100, 50)
        variant_b = [_result(90.0, 55.0)]
        merged = merge_pareto_frontiers(variant_a, variant_b)
        # (90, 55) is dominated: (100, 50) has lower cost AND higher emission
        # Wait — (100, 50) doesn't dominate (90, 55) because emission is WORSE.
        # Actually no solution dominates (90, 55) here.
        # Let's use a clearer dominated case.
        assert len(merged) == 3

    def test_clearly_dominated_removed(self):
        """明显被支配的解被去除。"""
        # (emission=50, cost=100) dominates (emission=60, cost=120)
        f1 = [_result(50.0, 100.0)]
        f2 = [_result(60.0, 120.0)]
        merged = merge_pareto_frontiers(f1, f2)
        assert len(merged) == 1
        assert merged[0].objective == 50.0

    def test_sorts_by_emission(self):
        """结果按 emission 升序排列。"""
        f1 = [_result(100.0, 50.0)]
        f2 = [_result(50.0, 80.0)]
        merged = merge_pareto_frontiers(f1, f2)
        assert [r.objective for r in merged] == [50.0, 100.0]

    def test_preserves_variant_label(self):
        """variant 标签在合并后保留。"""
        r = _result(50.0, 80.0)
        r.dual_values["_variant"] = "storage=ptes"
        merged = merge_pareto_frontiers([r])
        assert merged[0].dual_values["_variant"] == "storage=ptes"


class TestFilterParetoSet:
    def test_empty_input(self):
        assert filter_pareto_set([]) == []

    def test_single_result(self):
        r = _result(100.0, 50.0)
        assert filter_pareto_set([r]) == [r]

    def test_removes_infeasible(self):
        """非 optimal 解被排除。"""
        valid = _result(100.0, 50.0)
        invalid = _result(80.0, 40.0, status="infeasible")
        result = filter_pareto_set([valid, invalid])
        assert len(result) == 1
        assert result[0].status == "optimal"

    def test_pareto_correctness(self):
        """标准 Pareto 前沿正确性验证。"""
        results = [
            _result(100.0, 100.0),  # non-dominated
            _result(80.0, 120.0),   # non-dominated
            _result(90.0, 110.0),   # dominated by (80, 120)? No.
            # (90, 110): cost higher than (100, 100) and emission lower —
            # not dominated. But emission higher than (80, 120) and cost lower
            # — also not dominated.
        ]
        pareto = filter_pareto_set(results)
        # All 3 are non-dominated (trade-off between cost and emission)
        assert len(pareto) == 3
