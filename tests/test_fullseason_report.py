"""全季节统一后处理（B5）+ 全季节验证（B6）测试。

验证目标（design doc §7 + 任务 B6）：

* **能量守恒（定理 1 / C2 约束）**：LP 调度 ``total_supply ≈ total_demand``
  （imbalance_pct < 1e-6——数值残差量级）。
* **报告字段一致性**：``supply_gap`` 满足 ``over + under + balanced ==
  Σ_t max(s, d)``（小时级恒等式）；``source_load_matching.total_mwh ==
  Σ_source Σ_t dispatch[source][t]``。
* **过欠热统计**：``oversupply.zone_summary`` 的 ``in_band_ratio`` 与轨迹
  一致（合成轨迹全在带内 → ratio = 1.0）。
* **经济指标**：``lcoh = total_cost / total_heat``；缺输入时回退 None。
* **小规模场景（2 zone × 24 h）**：构造满足 C2 守恒的 LP 调度（2 源 ×
  2 区 × 24 h），验证完整 pipeline 后处理链。
"""

from __future__ import annotations

import numpy as np
import pytest

from thermanexus.analysis.full_season_report import build_full_season_report

# ---------------------------------------------------------------------------
# 夹具：2 zone × 24 h 满足 C2 守恒的 LP 调度
# ---------------------------------------------------------------------------


def _make_2zone_24h_dispatch(
    *,
    source_ids: list[str] = ("gas_boiler", "air_source_hp"),
    zone_ids: list[str] = ("zone_a", "zone_b"),
    n_t: int = 24,
    seed: int = 42,
) -> tuple[dict[str, list[float]], list[list[float]]]:
    """构造满足 C2 守恒（supply = demand 每小时）的 LP 调度。

    返回 ``(lp_dispatch, lp_demand)``：

    * ``lp_dispatch``：``{source: [T]}``（zone 聚合，MW）
    * ``lp_demand``：``[zone][t]``（MW）

    逐时 ``Σ_source dispatch = Σ_zone demand[t]``（严格相等 → imbalance = 0）。
    """
    rng = np.random.default_rng(seed)
    # 逐区逐时需求（正数）
    demand = np.abs(rng.normal(5.0, 2.0, size=(len(zone_ids), n_t))) + 0.5
    # 把逐时总需求拆到两个源（系数和 = 1）
    frac = rng.dirichlet(np.ones(len(source_ids)), size=n_t).T  # [source, t]
    dispatch = (demand.sum(axis=0, keepdims=True) * frac)  # [source, t]
    lp_dispatch = {src: dispatch[i].tolist() for i, src in enumerate(source_ids)}
    lp_demand = demand.tolist()
    return lp_dispatch, lp_demand


def _make_trajectory_2zone(
    *,
    zone_ids: list[str] = ("zone_a", "zone_b"),
    n_t: int = 24,
    in_band: bool = True,
) -> dict[str, dict[str, list[float]]]:
    """构造合成 thermasim 轨迹。

    ``in_band=True`` 时 T_indoor 全在 ``[18, 24]`` 带内（ratio = 1.0）。
    """
    rng = np.random.default_rng(7)
    t_indoor: dict[str, list[float]] = {}
    for z in zone_ids:
        # in-band [18, 24] vs. wider range with violations
        temps = (
            18.0 + 6.0 * rng.random(n_t)
            if in_band
            else 15.0 + 12.0 * rng.random(n_t)
        )
        t_indoor[z] = temps.tolist()
    return {"T_indoor": t_indoor}


class TestEnergyConservation:
    """B6：LP 能量守恒（定理 1 / C2 约束）——total_supply ≈ total_demand。"""

    def test_2zone_24h_imbalance_zero(self):
        """2 zone × 24 h 严格守恒：imbalance_pct == 0。"""
        dispatch, demand = _make_2zone_24h_dispatch()
        report = build_full_season_report(
            scenario_id="test-2zone-24h",
            status="ok",
            season_hours=24,
            lp_solver_time_s=1.2,
            sim_wall_time_s=3.4,
            lp_dispatch=dispatch,
            lp_demand=demand,
            zone_ids=["zone_a", "zone_b"],
            source_ids=["gas_boiler", "air_source_hp"],
            config=None,
            trajectory=_make_trajectory_2zone(),
            total_cost=1e6,
        )
        assert report.status == "ok"
        ec = report.lp_energy_conservation
        # C2 守恒：严格相等 → imbalance = 0
        assert abs(ec["imbalance_mwh"]) < 1e-9
        assert ec["imbalance_pct"] == 0.0
        assert ec["total_supply_mwh"] == pytest.approx(ec["total_demand_mwh"])

    def test_imbalance_reported_when_mismatched(self):
        """人为制造 supply > demand → imbalance_pct > 0 且方向正确。"""
        zone_ids = ["zone_a", "zone_b"]
        n_t = 24
        demand = np.ones((len(zone_ids), n_t)) * 2.0  # 总需求 = 4 MW 每时
        # supply = 5 MW 每时（gas_boiler 全拿）
        dispatch = {
            "gas_boiler": [5.0] * n_t,
            "air_source_hp": [0.0] * n_t,
        }
        report = build_full_season_report(
            scenario_id="test-over",
            status="ok",
            season_hours=n_t,
            lp_solver_time_s=0.0,
            sim_wall_time_s=0.0,
            lp_dispatch=dispatch,
            lp_demand=demand.tolist(),
            zone_ids=zone_ids,
            source_ids=["gas_boiler", "air_source_hp"],
            config=None,
        )
        ec = report.lp_energy_conservation
        # 每时 over = 1 MW × 24 h = 24 MWh
        assert ec["imbalance_mwh"] == pytest.approx(24.0)
        assert ec["imbalance_pct"] == pytest.approx(24.0 / (4.0 * 24))


class TestSupplyGapConsistency:
    """supply_gap 小时级恒等式：over + under + balanced == Σ max(s, d)。"""

    def test_hourly_identity(self):
        """over + under + balanced == Σ_t max(s_t, d_t)。"""
        rng = np.random.default_rng(1)
        n_t = 48
        supply = np.abs(rng.normal(5.0, 1.5, size=n_t)) + 0.5
        demand = np.abs(rng.normal(5.0, 1.5, size=n_t)) + 0.5
        # dispatch 构造：gas_boiler 全拿 supply
        dispatch = {"gas_boiler": supply.tolist()}
        demand_2d = demand.reshape(1, n_t).tolist()  # 1 zone
        report = build_full_season_report(
            scenario_id="test-gap",
            status="ok",
            season_hours=n_t,
            lp_solver_time_s=0.0,
            sim_wall_time_s=0.0,
            lp_dispatch=dispatch,
            lp_demand=demand_2d,
            zone_ids=["zone_a"],
            source_ids=["gas_boiler"],
            config=None,
        )
        sg = report.supply_gap
        expected_max_sum = float(np.maximum(supply, demand).sum())
        identity = sg["over_supply_mwh"] + sg["under_supply_mwh"] + sg["balanced_mwh"]
        assert identity == pytest.approx(expected_max_sum, rel=1e-9)
        # over + balanced == Σ supply
        assert sg["over_supply_mwh"] + sg["balanced_mwh"] == pytest.approx(
            float(supply.sum()), rel=1e-9
        )
        # under + balanced == Σ demand
        assert sg["under_supply_mwh"] + sg["balanced_mwh"] == pytest.approx(
            float(demand.sum()), rel=1e-9
        )


class TestSourceLoadMatchingConsistency:
    """source_load_matching.total_mwh == Σ_source Σ_t dispatch。"""

    def test_total_mwh_matches_dispatch_sum(self):
        """匹配矩阵总 MWh = 调度总量。"""
        dispatch, demand = _make_2zone_24h_dispatch(n_t=48, seed=5)
        report = build_full_season_report(
            scenario_id="test-match",
            status="ok",
            season_hours=48,
            lp_solver_time_s=0.0,
            sim_wall_time_s=0.0,
            lp_dispatch=dispatch,
            lp_demand=demand,
            zone_ids=["zone_a", "zone_b"],
            source_ids=["gas_boiler", "air_source_hp"],
            config=None,
        )
        matrix = report.source_load_matching
        matrix_total = sum(
            v for row in matrix["matrix"].values() for v in row.values()
        )
        dispatch_total = sum(sum(v) for v in dispatch.values())
        assert matrix_total == pytest.approx(dispatch_total, rel=1e-9)


class TestOversupplyStats:
    """oversupply.zone_summary 与合成轨迹一致。"""

    def test_in_band_trajectory_full_ratio(self):
        """全在带内 → in_band_ratio = 1.0，过欠热小时数 = 0。"""
        traj = _make_trajectory_2zone(in_band=True)
        dispatch, demand = _make_2zone_24h_dispatch()
        report = build_full_season_report(
            scenario_id="test-comfort",
            status="ok",
            season_hours=24,
            lp_solver_time_s=0.0,
            sim_wall_time_s=0.0,
            lp_dispatch=dispatch,
            lp_demand=demand,
            zone_ids=["zone_a", "zone_b"],
            source_ids=["gas_boiler", "air_source_hp"],
            config=None,
            trajectory=traj,
        )
        total = report.oversupply["total"]
        assert total["oversupply_hours"] == 0
        assert total["undersupply_hours"] == 0
        assert total["in_band_ratio"] == pytest.approx(1.0)

    def test_out_of_band_trajectory_flags_violations(self):
        """合成含越限的轨迹 → 过欠热小时数 > 0。"""
        traj = {
            "T_indoor": {
                "zone_a": [15.0] * 12 + [21.0] * 12,  # 前半欠热
                "zone_b": [25.0] * 12 + [21.0] * 12,  # 前半过供热
            }
        }
        dispatch, demand = _make_2zone_24h_dispatch()
        report = build_full_season_report(
            scenario_id="test-violation",
            status="ok",
            season_hours=24,
            lp_solver_time_s=0.0,
            sim_wall_time_s=0.0,
            lp_dispatch=dispatch,
            lp_demand=demand,
            zone_ids=["zone_a", "zone_b"],
            source_ids=["gas_boiler", "air_source_hp"],
            config=None,
            trajectory=traj,
        )
        total = report.oversupply["total"]
        assert total["undersupply_hours"] == 12  # zone_a 前半 12h < 18
        assert total["oversupply_hours"] == 12  # zone_b 前半 12h > 24
        assert total["in_band_ratio"] == pytest.approx(0.5)  # 48 半越限


class TestEconomics:
    """经济指标：lcoh = total_cost / total_heat。"""

    def test_lcoh_computed(self):
        """正常输入 → lcoh = total_cost / total_heat。"""
        dispatch, demand = _make_2zone_24h_dispatch()
        total_heat = sum(sum(v) for v in dispatch.values())
        total_cost = 12345.6
        report = build_full_season_report(
            scenario_id="test-lcoh",
            status="ok",
            season_hours=24,
            lp_solver_time_s=0.0,
            sim_wall_time_s=0.0,
            lp_dispatch=dispatch,
            lp_demand=demand,
            zone_ids=["zone_a", "zone_b"],
            source_ids=["gas_boiler", "air_source_hp"],
            config=None,
            total_cost=total_cost,
        )
        assert report.lcoh_cny_per_mwh == pytest.approx(total_cost / total_heat)

    def test_lcoh_none_when_no_cost(self):
        """total_cost = None → lcoh = None（不抛）。"""
        dispatch, demand = _make_2zone_24h_dispatch()
        report = build_full_season_report(
            scenario_id="test-lcoh-none",
            status="ok",
            season_hours=24,
            lp_solver_time_s=0.0,
            sim_wall_time_s=0.0,
            lp_dispatch=dispatch,
            lp_demand=demand,
            zone_ids=["zone_a", "zone_b"],
            source_ids=["gas_boiler", "air_source_hp"],
            config=None,
            total_cost=None,
        )
        assert report.lcoh_cny_per_mwh is None

    def test_cost_breakdown_none_when_no_inputs(self):
        """缺 cost_breakdown_inputs → cost_breakdown = None（不抛）。"""
        dispatch, demand = _make_2zone_24h_dispatch()
        report = build_full_season_report(
            scenario_id="test-cb-none",
            status="ok",
            season_hours=24,
            lp_solver_time_s=0.0,
            sim_wall_time_s=0.0,
            lp_dispatch=dispatch,
            lp_demand=demand,
            zone_ids=["zone_a", "zone_b"],
            source_ids=["gas_boiler", "air_source_hp"],
            config=None,
        )
        assert report.cost_breakdown is None

    def test_cost_breakdown_computed(self):
        """提供 cost_breakdown_inputs → 成本分解正确。"""
        dispatch, demand = _make_2zone_24h_dispatch()
        inputs = {
            "capex_annual": 400.0,
            "fuel_cost": 300.0,
            "electricity_cost": 200.0,
            "carbon_cost": 100.0,
        }
        report = build_full_season_report(
            scenario_id="test-cb",
            status="ok",
            season_hours=24,
            lp_solver_time_s=0.0,
            sim_wall_time_s=0.0,
            lp_dispatch=dispatch,
            lp_demand=demand,
            zone_ids=["zone_a", "zone_b"],
            source_ids=["gas_boiler", "air_source_hp"],
            config=None,
            cost_breakdown_inputs=inputs,
        )
        cb = report.cost_breakdown
        assert cb is not None
        assert cb.capex == 400.0
        assert cb.fuel == 300.0
        assert cb.electricity == 200.0
        assert cb.carbon == 100.0
        assert cb.total == pytest.approx(1000.0)


class TestReportStructure:
    """报告字段完整性 + status 透传。"""

    def test_status_propagated(self):
        """status 非 ok 时物理段为空但 lp_energy_conservation 仍计算。"""
        dispatch, demand = _make_2zone_24h_dispatch()
        report = build_full_season_report(
            scenario_id="test-infeasible",
            status="infeasible",
            season_hours=24,
            lp_solver_time_s=0.5,
            sim_wall_time_s=0.0,
            lp_dispatch=dispatch,
            lp_demand=demand,
            zone_ids=["zone_a", "zone_b"],
            source_ids=["gas_boiler", "air_source_hp"],
            config=None,
            trajectory=None,  # status 非 ok → 无轨迹
        )
        assert report.status == "infeasible"
        assert report.trajectory == {}
        assert report.oversupply == {}
        # LP 能量守恒与过欠热统计：LP 调度仍可计算
        assert report.lp_energy_conservation  # 非空
        assert report.supply_gap  # 非空
        assert report.source_load_matching  # 非空

    def test_season_hours_and_timing(self):
        """season_hours / 耗时字段透传。"""
        dispatch, demand = _make_2zone_24h_dispatch()
        report = build_full_season_report(
            scenario_id="test-timing",
            status="ok",
            season_hours=3648,
            lp_solver_time_s=45.0,
            sim_wall_time_s=120.0,
            lp_dispatch=dispatch,
            lp_demand=demand,
            zone_ids=["zone_a", "zone_b"],
            source_ids=["gas_boiler", "air_source_hp"],
            config=None,
        )
        assert report.season_hours == 3648
        assert report.lp_solver_time_s == pytest.approx(45.0)
        assert report.sim_wall_time_s == pytest.approx(120.0)
        assert report.scenario_id == "test-timing"


class TestEmptyInputRobustness:
    """空输入鲁棒性——零热源 / 零时不抛异常。"""

    def test_empty_sources(self):
        """零源 → hourly_supply 空数组，supply_gap 不抛。"""
        demand = [[1.0] * 4] * 2  # 2 zone × 4 t
        report = build_full_season_report(
            scenario_id="test-empty-src",
            status="ok",
            season_hours=4,
            lp_solver_time_s=0.0,
            sim_wall_time_s=0.0,
            lp_dispatch={},
            lp_demand=demand,
            zone_ids=["zone_a", "zone_b"],
            source_ids=[],
            config=None,
        )
        # supply = 0，demand > 0 → 全欠热
        assert report.supply_gap["over_supply_mwh"] == 0.0
        assert report.supply_gap["under_supply_mwh"] == pytest.approx(8.0)
