"""route_compare.py 的测试——三路线对比 + Pareto 前沿。"""

from __future__ import annotations

import numpy as np
import pytest

# ---------------------------------------------------------------------------
# Lightweight stubs — 不依赖 contracts Pydantic，与 test_base_model.py 同风格
# ---------------------------------------------------------------------------


class _DummyZone:
    def __init__(self, zone_id: str) -> None:
        self.id = zone_id
        self.siting = _DummySiting()


class _DummySiting:
    solar_max_mw = 50.0
    water_source_available = True
    waste_heat_max_mw = 10.0
    aquifer_available = False
    borehole_available = False
    gas_available = True


class _DummyPipe:
    def __init__(self, from_z: str, to_z: str, length: float) -> None:
        self.from_zone = from_z
        self.to_zone = to_z
        self.length_m = length


class _DummyNetwork:
    pipes: list[_DummyPipe] = []


class _DummyComfort:
    T_min = 18
    T_max = 22


class _DummyNetworkParams:
    heat_loss_coefficient_W_per_mK_default = 0.6
    supply_temp_C = 110
    ground_temp_C = 10
    temp_drop_degC_per_km = 5.0
    return_temp_min_C = 30.0
    return_temp_max_C = 60.0
    emission_type = "radiator"
    heating_curve = None


class _DummyFuel:
    coal_CNY_per_MWh = 120
    natural_gas_CNY_per_MWh = 200
    biomass_CNY_per_MWh = 150


class _DummyEconomic:
    discount_rate = 0.05
    carbon_price_CNY_per_tCO2 = 0.0
    grid_emission_factor_tCO2_per_MWh = 0.5
    electricity_price_CNY_per_MWh = 650
    fuel_prices = _DummyFuel()


class _DummyTechOverride:
    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self.is_existing = False
        self.overrides: dict = {}
        self.overrides_enabled: list = []


class _DummyTech:
    def __init__(self, source_ids: list[str], storage_ids: list[str]) -> None:
        self.sources = {s: _DummyTechOverride() for s in source_ids}
        self.storage = {s: _DummyTechOverride() for s in storage_ids}


class _DummyConfig:
    """最小可求解配置——含 comfort 所需的 building 参数。"""

    def __init__(
        self,
        zone_ids: list[str],
        source_ids: list[str],
        storage_ids: list[str],
        n_t: int = 3,
    ) -> None:
        self.spatial = type(
            "Sp",
            (),
            {
                "zones": [_DummyZone(z) for z in zone_ids],
                "network": _DummyNetwork(),
                "heat_source_sites": [],
            },
        )()
        self.technologies = _DummyTech(source_ids, storage_ids)
        self.comfort = _DummyComfort()
        self.network_params = _DummyNetworkParams()
        self.economic = _DummyEconomic()
        self.techno_economic = None
        self.city_type = "medium"


def _make_model_input(
    zone_ids: list[str],
    source_ids: list[str],
    storage_ids: list[str],
    n_t: int = 3,
    include_building: bool = True,
):
    """构建最小 ModelInput。"""
    from contracts import ModelInput

    n_z = len(zone_ids)
    mi_kwargs = dict(
        demand=np.ones((n_t, n_z)) * 50.0,
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=storage_ids,
        timesteps=list(range(n_t)),
    )
    if include_building:
        mi_kwargs.update(
            building_C_MW_per_K_per_h=np.ones(n_z) * 3.0,
            building_UA_MW_per_K=np.ones(n_z) * 1.5,
            building_T_setpoint_C=np.ones(n_z) * 20.0,
        )
    return ModelInput(**mi_kwargs)


# ---------------------------------------------------------------------------
# _ROUTE_CONSTRAINTS 字典完整性
# ---------------------------------------------------------------------------


class TestRouteConstraintsDict:
    def test_dict_has_three_routes(self) -> None:
        from thermanexus.optimization.route_compare import _ROUTE_CONSTRAINTS

        assert set(_ROUTE_CONSTRAINTS.keys()) == {
            "large_network",
            "district",
            "distributed",
        }

    def test_all_constraint_names_registered(self) -> None:
        """所有引用的约束名称必须在 CONSTRAINT_REGISTRY 中注册。"""
        from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY
        from thermanexus.optimization.route_compare import _ROUTE_CONSTRAINTS

        for route_type, names in _ROUTE_CONSTRAINTS.items():
            for name in names:
                assert name in CONSTRAINT_REGISTRY, (
                    f"Route {route_type!r} references unregistered constraint {name!r}"
                )

    def test_large_network_superset_of_district(self) -> None:
        """large_network 路线应包含 district 的所有约束。"""
        from thermanexus.optimization.route_compare import _ROUTE_CONSTRAINTS

        large = set(_ROUTE_CONSTRAINTS["large_network"])
        district = set(_ROUTE_CONSTRAINTS["district"])
        assert district.issubset(large)

    def test_district_superset_of_distributed(self) -> None:
        """district 路线应包含 distributed 的所有约束。"""
        from thermanexus.optimization.route_compare import _ROUTE_CONSTRAINTS

        district = set(_ROUTE_CONSTRAINTS["district"])
        distributed = set(_ROUTE_CONSTRAINTS["distributed"])
        assert distributed.issubset(district)

    def test_distributed_has_no_network_or_tree(self) -> None:
        """分布式路线不应包含 network / tree 约束。"""
        from thermanexus.optimization.route_compare import _ROUTE_CONSTRAINTS

        names = _ROUTE_CONSTRAINTS["distributed"]
        assert "network" not in names
        assert "tree" not in names
        assert "substation" not in names  # 户级热泵无换热站

    def test_large_network_has_legacy_constraints(self) -> None:
        """大热网路线应包含既存管网相关约束。"""
        from thermanexus.optimization.route_compare import _ROUTE_CONSTRAINTS

        names = _ROUTE_CONSTRAINTS["large_network"]
        assert "legacy_temp" in names
        assert "legacy_network" in names

    def test_networked_routes_have_substation_constraint(self) -> None:
        """有管网的路线含 C18a 换热站容量上限，与主管线
        INVESTMENT/OPERATION 双列表一致；分布式（户级热泵）不含。

        回归测试（最终集成审查）：_substation_loss Param 注入无条件生效，
        此前 route_compare 只应用热损折减、不应用 C18a 容量上限。
        """
        from thermanexus.optimization.route_compare import _ROUTE_CONSTRAINTS

        assert "substation" in _ROUTE_CONSTRAINTS["large_network"]
        assert "substation" in _ROUTE_CONSTRAINTS["district"]
        assert "substation" not in _ROUTE_CONSTRAINTS["distributed"]


# ---------------------------------------------------------------------------
# available_routes / get_route_constraints
# ---------------------------------------------------------------------------


class TestPublicAPI:
    def test_available_routes_returns_three(self) -> None:
        from thermanexus.optimization.route_compare import available_routes

        routes = available_routes()
        assert len(routes) == 3
        assert "large_network" in routes
        assert "district" in routes
        assert "distributed" in routes

    def test_get_route_constraints_returns_copy(self) -> None:
        """返回的列表应是副本，修改不影响原数据。"""
        from thermanexus.optimization.route_compare import get_route_constraints

        constraints = get_route_constraints("distributed")
        constraints.append("extra")
        # 再次获取应不含 "extra"
        assert "extra" not in get_route_constraints("distributed")

    def test_get_route_constraints_unknown_raises(self) -> None:
        from thermanexus.optimization.route_compare import get_route_constraints

        with pytest.raises(ValueError, match="Unknown route type"):
            get_route_constraints("nonexistent_route")


# ---------------------------------------------------------------------------
# _filter_pareto — 非支配解筛选
# ---------------------------------------------------------------------------


class TestFilterPareto:
    def test_removes_dominated_solution(self) -> None:
        """成本更高且排放更高的解被移除。"""
        from thermanexus.optimization.route_compare import (
            RouteResult,
            _filter_pareto,
        )

        r1 = RouteResult("a", "optimal", total_cost_CNY=1000, total_emission_tCO2=100, solve_time_s=1.0)
        r2 = RouteResult("b", "optimal", total_cost_CNY=900, total_emission_tCO2=80, solve_time_s=1.0)
        # r3 被 r2 支配：成本更高 + 排放更高
        r3 = RouteResult("c", "optimal", total_cost_CNY=1100, total_emission_tCO2=120, solve_time_s=1.0)

        pareto = _filter_pareto([r1, r2, r3])
        route_types = [r.route_type for r in pareto]
        assert "c" not in route_types

    def test_keeps_non_dominated_solutions(self) -> None:
        """互不支配的解全部保留。"""
        from thermanexus.optimization.route_compare import (
            RouteResult,
            _filter_pareto,
        )

        # r1: 高成本低排放, r2: 低成本高排放 — 互不支配
        r1 = RouteResult("a", "optimal", total_cost_CNY=800, total_emission_tCO2=150, solve_time_s=1.0)
        r2 = RouteResult("b", "optimal", total_cost_CNY=1200, total_emission_tCO2=50, solve_time_s=1.0)

        pareto = _filter_pareto([r1, r2])
        assert len(pareto) == 2

    def test_excludes_non_optimal(self) -> None:
        """非 optimal 状态的结果被排除。"""
        from thermanexus.optimization.route_compare import (
            RouteResult,
            _filter_pareto,
        )

        r1 = RouteResult("a", "optimal", total_cost_CNY=1000, total_emission_tCO2=100, solve_time_s=1.0)
        r2 = RouteResult("b", "infeasible", total_cost_CNY=float("inf"), total_emission_tCO2=float("inf"), solve_time_s=0.0)

        pareto = _filter_pareto([r1, r2])
        assert len(pareto) == 1
        assert pareto[0].route_type == "a"

    def test_sorts_by_cost_ascending(self) -> None:
        """Pareto 前沿按成本升序排列。"""
        from thermanexus.optimization.route_compare import (
            RouteResult,
            _filter_pareto,
        )

        r1 = RouteResult("a", "optimal", total_cost_CNY=1500, total_emission_tCO2=50, solve_time_s=1.0)
        r2 = RouteResult("b", "optimal", total_cost_CNY=800, total_emission_tCO2=200, solve_time_s=1.0)
        r3 = RouteResult("c", "optimal", total_cost_CNY=1000, total_emission_tCO2=120, solve_time_s=1.0)

        pareto = _filter_pareto([r1, r2, r3])
        costs = [r.total_cost_CNY for r in pareto]
        assert costs == sorted(costs)

    def test_empty_list_returns_empty(self) -> None:
        from thermanexus.optimization.route_compare import _filter_pareto

        assert _filter_pareto([]) == []

    def test_single_element_returns_single(self) -> None:
        from thermanexus.optimization.route_compare import RouteResult, _filter_pareto

        r = RouteResult("a", "optimal", total_cost_CNY=100, total_emission_tCO2=50, solve_time_s=1.0)
        pareto = _filter_pareto([r])
        assert len(pareto) == 1


# ---------------------------------------------------------------------------
# compare_routes — 端到端求解
# ---------------------------------------------------------------------------


class TestCompareRoutes:
    def test_all_three_routes_solve(self) -> None:
        """三条路线都能成功求解。"""
        from thermanexus.optimization.route_compare import compare_routes

        zone_ids = ["z1"]
        source_ids = ["gas_boiler"]
        storage_ids = []
        n_t = 3

        config = _DummyConfig(zone_ids, source_ids, storage_ids, n_t)
        model_input = _make_model_input(zone_ids, source_ids, storage_ids, n_t)

        report = compare_routes(config, model_input)

        assert len(report.routes) == 3
        for route_result in report.routes:
            assert route_result.status == "optimal", (
                f"Route {route_result.route_type} failed: {route_result.status}"
            )
            assert route_result.total_cost_CNY >= 0
            assert route_result.total_emission_tCO2 >= 0
            assert route_result.solve_time_s > 0

    def test_route_types_match(self) -> None:
        """返回的路线类型与请求一致。"""
        from thermanexus.optimization.route_compare import compare_routes

        zone_ids = ["z1"]
        source_ids = ["gas_boiler"]
        storage_ids = []
        n_t = 3

        config = _DummyConfig(zone_ids, source_ids, storage_ids, n_t)
        model_input = _make_model_input(zone_ids, source_ids, storage_ids, n_t)

        report = compare_routes(config, model_input)
        route_types = [r.route_type for r in report.routes]
        assert "large_network" in route_types
        assert "district" in route_types
        assert "distributed" in route_types

    def test_pareto_front_subset_of_routes(self) -> None:
        """Pareto 前沿是 routes 的子集。"""
        from thermanexus.optimization.route_compare import compare_routes

        zone_ids = ["z1"]
        source_ids = ["gas_boiler"]
        storage_ids = []
        n_t = 3

        config = _DummyConfig(zone_ids, source_ids, storage_ids, n_t)
        model_input = _make_model_input(zone_ids, source_ids, storage_ids, n_t)

        report = compare_routes(config, model_input)

        route_set = {(r.route_type, r.total_cost_CNY, r.total_emission_tCO2) for r in report.routes}
        for pareto_route in report.pareto_front:
            key = (pareto_route.route_type, pareto_route.total_cost_CNY, pareto_route.total_emission_tCO2)
            assert key in route_set

    def test_custom_routes_list(self) -> None:
        """可指定只对比部分路线。"""
        from thermanexus.optimization.route_compare import compare_routes

        zone_ids = ["z1"]
        source_ids = ["gas_boiler"]
        storage_ids = []
        n_t = 3

        config = _DummyConfig(zone_ids, source_ids, storage_ids, n_t)
        model_input = _make_model_input(zone_ids, source_ids, storage_ids, n_t)

        report = compare_routes(
            config, model_input, routes=["distributed"]
        )
        assert len(report.routes) == 1
        assert report.routes[0].route_type == "distributed"

    def test_unknown_route_raises(self) -> None:
        """未知路线名称应抛出 ValueError。"""
        from thermanexus.optimization.route_compare import compare_routes

        zone_ids = ["z1"]
        source_ids = ["gas_boiler"]
        storage_ids = []
        n_t = 3

        config = _DummyConfig(zone_ids, source_ids, storage_ids, n_t)
        model_input = _make_model_input(zone_ids, source_ids, storage_ids, n_t)

        with pytest.raises(ValueError, match="Unknown route type"):
            compare_routes(config, model_input, routes=["nonexistent"])

    def test_report_dataclass_fields(self) -> None:
        """RouteComparisonReport 包含 routes 和 pareto_front 字段。"""
        from thermanexus.optimization.route_compare import compare_routes

        zone_ids = ["z1"]
        source_ids = ["gas_boiler"]
        storage_ids = []
        n_t = 3

        config = _DummyConfig(zone_ids, source_ids, storage_ids, n_t)
        model_input = _make_model_input(zone_ids, source_ids, storage_ids, n_t)

        report = compare_routes(config, model_input)

        assert hasattr(report, "routes")
        assert hasattr(report, "pareto_front")
        assert isinstance(report.routes, list)
        assert isinstance(report.pareto_front, list)

    def test_infeasible_stage1_returns_gracefully(self) -> None:
        """阶段 1 不可行时优雅返回：不抛异常，status 非 optimal。

        回归测试（评审 Critical 1）：全部源禁用 → 投资 LP 无容量可建，
        thermal_balance 不可行；此前 x_new 未初始化导致 pyo.value 抛
        ValueError、compare_routes 整体中止。

        注：实证显示 appsi_highs 对不可行 LP 抛 RuntimeError，solve()
        捕获后报 "error"（其 "infeasible" 分支在该接口路径上不可达）——
        本测试断言优雅返回契约（非 optimal + 无穷坐标），不绑定具体
        status 字符串。
        """
        from thermanexus.optimization.route_compare import compare_routes

        zone_ids = ["z1"]
        source_ids = ["gas_boiler"]
        storage_ids = []
        n_t = 3

        config = _DummyConfig(zone_ids, source_ids, storage_ids, n_t)
        config.technologies.sources["gas_boiler"].enabled = False

        model_input = _make_model_input(zone_ids, source_ids, storage_ids, n_t)

        report = compare_routes(config, model_input)
        assert len(report.routes) == 3
        for route_result in report.routes:
            assert route_result.status != "optimal"
            assert route_result.total_cost_CNY == float("inf")
            assert route_result.total_emission_tCO2 == float("inf")


# ---------------------------------------------------------------------------
# 回归：无 storage_dynamics/network 时热平衡不得引用自由变量
# ---------------------------------------------------------------------------


class TestNoFreeHeatInDistributed:
    def test_distributed_cost_positive_with_storage(self) -> None:
        """含储热配置时 distributed 路线成本必须 > 0。

        回归 (2026-07-31)：C2 thermal_balance 无条件引用 x_discharge - x_charge
        与 x_transfer 项，而 distributed 路线不激活 storage_dynamics/network
        约束——LP 用"凭空放电/免费传送"满足全部需求 → cost=0, status=optimal。
        修复后储热/管道项按 ``model._active_constraints`` 门控，仅在对应约束
        激活时参与热平衡。
        """
        from thermanexus.optimization.route_compare import compare_routes

        zone_ids = ["z1"]
        source_ids = ["gas_boiler"]
        storage_ids = ["water_tank"]  # 无 storage_dynamics 时曾是免费热源
        n_t = 3

        config = _DummyConfig(zone_ids, source_ids, storage_ids, n_t)
        model_input = _make_model_input(zone_ids, source_ids, storage_ids, n_t)

        report = compare_routes(config, model_input)

        by_type = {r.route_type: r for r in report.routes}
        dist = by_type["distributed"]
        assert dist.status == "optimal"
        # 修复前为 0.0——免费储热凭空满足全部需求
        assert dist.total_cost_CNY > 0
        # 分布式与集中式同量级（燃料成本主导，热平衡必须真实供能）
        large = by_type["large_network"]
        assert dist.total_cost_CNY > large.total_cost_CNY * 0.5


# ---------------------------------------------------------------------------
# 三维 Pareto（利旧度第三轴）+ 两阶段路线求解
# ---------------------------------------------------------------------------


class TestThreeDimPareto:
    def test_reuse_maximised_dominance(self) -> None:
        """利旧度最大化：reuse 更高者支配。"""
        from thermanexus.optimization.route_compare import (
            RouteResult,
            _filter_pareto,
        )

        # r1: 成本排放相同但利旧度更高 → 支配 r2
        r1 = RouteResult("a", "optimal", 1000.0, 100.0, 1.0, reuse_score=0.8)
        r2 = RouteResult("b", "optimal", 1000.0, 100.0, 1.0, reuse_score=0.5)
        pareto = _filter_pareto([r1, r2])
        assert [r.route_type for r in pareto] == ["a"]

    def test_reuse_tie_keeps_both(self) -> None:
        from thermanexus.optimization.route_compare import (
            RouteResult,
            _filter_pareto,
        )

        r1 = RouteResult("a", "optimal", 1000.0, 100.0, 1.0, reuse_score=0.5)
        r2 = RouteResult("b", "optimal", 1000.0, 100.0, 1.0, reuse_score=0.5)
        assert len(_filter_pareto([r1, r2])) == 2


class TestTwoStageRoutes:
    def test_route_results_include_reuse_fields(self) -> None:
        """两阶段求解后 RouteResult 含 reuse_score 与 reuse_breakdown。"""
        from thermanexus.optimization.route_compare import compare_routes

        zone_ids = ["z1"]
        source_ids = ["gas_boiler"]
        storage_ids = []
        n_t = 3

        config = _DummyConfig(zone_ids, source_ids, storage_ids, n_t)
        model_input = _make_model_input(zone_ids, source_ids, storage_ids, n_t)

        report = compare_routes(config, model_input)
        for route_result in report.routes:
            assert 0.0 <= route_result.reuse_score <= 1.0
            assert route_result.reuse_breakdown is not None
            assert set(route_result.reuse_breakdown) == {
                "spatial",
                "temporal",
                "temperature",
                "economic",
            }
