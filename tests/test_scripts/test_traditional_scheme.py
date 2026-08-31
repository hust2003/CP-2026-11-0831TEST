"""P1-5 传统定容纯函数单测（不跑 LP，纯计算）。"""
from pathlib import Path
from typing import Any

import pytest

from contracts import (
    BuildingStats,
    ComfortConfig,
    EconomicParams,
    FuelPrices,
    HeatingSeason,
    NetworkConfig,
    NetworkParams,
    OptimizationConfig,
    ScenarioMeta,
    ScenarioModel,
    SitingConstraints,
    SpatialConfig,
    TechnologyConfig,
    TechnologyOverride,
    TemporalConfig,
    ZoneConfig,
    scenario_to_config,
)
from orchestration.experiments.traditional_scheme import (
    allocate_zone,
    attribution,
    base_shares,
    iso_compare,
    read_d_cells,
    run_b,
    traditional_capacities,
    zone_eligible,
)


def test_base_shares_full_set():
    """全源集：CHP 0.6 / 锅炉 0.3 / 其余 2 源均分 0.1（各 0.05）。"""
    shares = base_shares(["coal_chp", "gas_boiler", "air_source_hp", "biomass_boiler"])
    assert shares["coal_chp"] == pytest.approx(0.6)
    assert shares["gas_boiler"] == pytest.approx(0.3)
    assert shares["air_source_hp"] == pytest.approx(0.05)
    assert shares["biomass_boiler"] == pytest.approx(0.05)
    assert sum(shares.values()) == pytest.approx(1.0)


def test_base_shares_missing_gas_boiler():
    """无燃气锅炉：CHP 份额归一化到 0.9，其余均分 0.1，Σ=1。"""
    shares = base_shares(["coal_chp", "air_source_hp", "biomass_boiler"])
    assert shares["coal_chp"] == pytest.approx(0.9)
    assert sum(shares.values()) == pytest.approx(1.0)


def test_base_shares_no_chp_no_boiler():
    """无基荷/调峰源：全部均分，Σ=1。"""
    shares = base_shares(["air_source_hp", "biomass_boiler", "solar_thermal"])
    assert shares["air_source_hp"] == pytest.approx(1 / 3)
    assert sum(shares.values()) == pytest.approx(1.0)


class _Siting:
    def __init__(self, solar=0.0, water=True, waste=0.0):
        self.solar_max_mw = solar
        self.water_source_available = water
        self.waste_heat_max_mw = waste
        self.aquifer_available = False
        self.borehole_available = False
    gas_available = True


def test_zone_eligible_filters_siting():
    """solar_max=0 → 排除 solar_thermal；water 可用 → 保留；无字段源恒可用。"""
    st = _Siting(solar=0.0, water=True, waste=0.0)
    got = zone_eligible(
        st,
        [
            "coal_chp",
            "gas_boiler",
            "air_source_hp",
            "solar_thermal",
            "water_source_hp",
            "industrial_waste_heat",
        ],
    )
    assert got == ["coal_chp", "gas_boiler", "air_source_hp", "water_source_hp"]


def test_zone_eligible_solar_positive():
    st = _Siting(solar=50.0, water=False, waste=10.0)
    got = zone_eligible(st, ["solar_thermal", "water_source_hp", "industrial_waste_heat"])
    assert got == ["solar_thermal", "industrial_waste_heat"]


def test_allocate_no_existing():
    """无既有：容量 = zone 总量 × 归一化份额。"""
    shares = {"a": 0.6, "b": 0.3, "c": 0.1}
    cap = allocate_zone(100.0, {}, ["a", "b", "c"], shares)
    assert cap == {"a": 60.0, "b": 30.0, "c": 10.0}


def test_allocate_existing_below_target():
    """既有低于目标：新增 = 目标 − 既有，最终装机 = 目标。"""
    shares = {"a": 0.6, "b": 0.3, "c": 0.1}
    cap = allocate_zone(100.0, {"a": 20.0}, ["a", "b", "c"], shares)
    assert cap["a"] == 60.0
    assert cap["b"] == 30.0
    assert cap["c"] == 10.0


def test_allocate_existing_above_target_redistributes():
    """既有超份额：该源不新增，缺额按其余源剩余空间比例转移。"""
    shares = {"a": 0.6, "b": 0.3, "c": 0.1}
    # a 目标 60 但既有 80 → 缺额 20 转移给 b(30)/c(10) 空间，比例 3:1
    cap = allocate_zone(100.0, {"a": 80.0}, ["a", "b", "c"], shares)
    assert cap["a"] == 80.0
    assert cap["b"] == 45.0  # 30 + 20×0.75
    assert cap["c"] == 15.0  # 10 + 20×0.25
    assert sum(cap.values()) == pytest.approx(140.0)


def test_allocate_renormalizes_eligible_shares():
    """eligible 仅含 b/c（a 被 siting 排除）：份额重归一化（0.3+0.1 → 比例放大）。"""
    shares = {"a": 0.6, "b": 0.3, "c": 0.1}
    cap = allocate_zone(100.0, {}, ["b", "c"], shares)
    assert cap["b"] == pytest.approx(75.0)
    assert cap["c"] == pytest.approx(25.0)


def test_base_shares_fixed_only_sums_to_one():
    """仅固定源（无其余源）：0.1 剩余份额并入固定源，Σ=1。"""
    shares = base_shares(["coal_chp", "gas_boiler"])
    assert sum(shares.values()) == pytest.approx(1.0)
    assert shares["coal_chp"] == pytest.approx(0.6 / 0.9)
    assert shares["gas_boiler"] == pytest.approx(0.3 / 0.9)


def test_base_shares_empty_raises():
    with pytest.raises(ValueError):
        base_shares([])


# ---------------------------------------------------------------------------
# traditional_capacities —— 真实 Config（scenario_to_config 最小场景）
# ---------------------------------------------------------------------------

_SITING_OK = SitingConstraints(
    solar_max_mw=0.0, water_source_available=True, waste_heat_max_mw=0.0
)
_SOURCE_IDS = ["coal_chp", "gas_boiler", "air_source_hp"]


def _make_config(zone_ids: list[str], design_loads: dict[str, float]):
    """最小 ScenarioModel → Config：zone 0 带既有 coal_chp 20 MW，其余无既有。"""
    zones = [
        ZoneConfig(
            id=zid,
            name=f"zone-{zid}",
            siting=_SITING_OK,
            existing_sources={"coal_chp": 20.0} if zid == "0" else {},
        )
        for zid in zone_ids
    ]
    scenario = ScenarioModel(
        meta=ScenarioMeta(id="p15-min", name="p15-min"),
        spatial=SpatialConfig(zones=zones, network=NetworkConfig(pipes=[])),
        temporal=TemporalConfig(heating_season=HeatingSeason(start="11-15", end="03-01")),
        comfort=ComfortConfig(),
        economic=EconomicParams(
            discount_rate=0.05,
            fuel_prices=FuelPrices(
                natural_gas_CNY_per_MWh=200.0,
                biomass_CNY_per_MWh=180.0,
                coal_CNY_per_MWh=120.0,
            ),
            electricity_price_CNY_per_MWh=600.0,
            grid_emission_factor_tCO2_per_MWh=0.6,
        ),
        network_params=NetworkParams(),
        technologies=TechnologyConfig(
            sources={s: TechnologyOverride(enabled=True) for s in _SOURCE_IDS},
            storage={},
        ),
        optimization=OptimizationConfig(),
        building_stats=BuildingStats(design_heat_load_kW=design_loads),
    )
    return scenario_to_config(scenario)


def test_traditional_capacities_stale_key_filtered():
    """陈旧 building_stats 键（zone_STALE）不得放大定容——只认 zone_<id>。

    zone 0 = 100000 kW → 115.0 MW，zone 1 = 50000 kW → 57.5 MW；
    zone_STALE = 999999 kW 若被误读会把总量推到 ~1265 MW。Σ 必须 = 172.5。
    """
    config = _make_config(
        ["0", "1"],
        {"zone_0": 100000.0, "zone_1": 50000.0, "zone_STALE": 999999.0},
    )
    capacities, capex_cny = traditional_capacities(config, _SOURCE_IDS)
    total = sum(v for zone_map in capacities.values() for v in zone_map.values())
    assert total == pytest.approx(172.5)  # (100000+50000)/1000 × 1.15
    # zone 0：coal_chp 目标 115×0.6=69.0，既有 20 MW 低于目标 → 补到 69.0
    assert capacities["coal_chp"]["0"] == pytest.approx(69.0)
    assert capacities["coal_chp"]["1"] == pytest.approx(34.5)
    assert capacities["gas_boiler"]["0"] == pytest.approx(34.5)
    assert capacities["gas_boiler"]["1"] == pytest.approx(17.25)
    assert capacities["air_source_hp"]["0"] == pytest.approx(11.5)
    # techno_economic=None → 年化 CAPEX 空 → 新增装机不产生费用
    assert capex_cny == 0.0


def test_traditional_capacities_missing_design_raises():
    """zone 无 design_heat_load_kW 键 → ValueError（传统定容不可行）。"""
    config = _make_config(["0", "2"], {"zone_0": 100000.0})
    with pytest.raises(ValueError):
        traditional_capacities(config, _SOURCE_IDS)


# ---------------------------------------------------------------------------
# 四格归因合成 + C/D 格读取（运行侧）
# ---------------------------------------------------------------------------


def test_attribution_positive_gaps():
    """四格归因：B−A 调度价值、C−A 定容价值、D−A 总价值（正值 = 改善）。"""
    a = {"cost_cny": 200.0, "emission_tco2": 100.0}
    b = {"cost_cny": 160.0, "emission_tco2": 80.0}
    c = {"cost_cny": 150.0, "emission_tco2": 90.0}
    d = {"cost_cny": 120.0, "emission_tco2": 60.0}
    at = attribution(a, b, c, d)
    assert at["dispatch_value_cost_pct"] == pytest.approx(20.0)   # (200−160)/200
    assert at["sizing_value_cost_pct"] == pytest.approx(25.0)     # (200−150)/200
    assert at["total_value_cost_pct"] == pytest.approx(40.0)      # (200−120)/200
    assert at["dispatch_value_emission_pct"] == pytest.approx(20.0)
    assert at["total_value_emission_pct"] == pytest.approx(40.0)


def test_attribution_negative_gap():
    """负值 = 劣化（如 A 比 D 更便宜时为负），如实输出。"""
    a = {"cost_cny": 100.0, "emission_tco2": 50.0}
    d = {"cost_cny": 120.0, "emission_tco2": 40.0}
    at = attribution(a, a, a, d)
    assert at["total_value_cost_pct"] == pytest.approx(-20.0)
    assert at["total_value_emission_pct"] == pytest.approx(20.0)


def _write_baseline(tmp_path: Path, tier: str) -> None:
    """写 P1-3 baseline 产物 + 空投资产物（两格读取的依赖文件）。"""
    import json
    exp = tmp_path / "experiments" / f"baseline_{tier}"
    exp.mkdir(parents=True)
    (exp / "result.json").write_text(json.dumps({
        "lp": {"cost_cny": 4.87e8, "emission_tco2": 445.0},
        "baseline": {"total_cost": 4.82e8, "total_emission": 459.8,
                     "violation_count": 0},
    }))
    inv = tmp_path / tier / "results"
    inv.mkdir(parents=True)
    (inv / f"investment_{tier}.json").write_text(
        json.dumps({"status": "optimal", "capacities": {}})
    )


def test_read_d_cells_from_baseline(tmp_path):
    """C/D 格从 baseline_{tier}/result.json 读取（P1-3 产物契约）。

    空年化 CAPEX 表 → capex=0，cost 退化为 OPEX；字段为 opex/capex/cost
    三元组。
    """
    _write_baseline(tmp_path, "virtual-north-001")
    c, d = read_d_cells(tmp_path / "experiments", "virtual-north-001")
    assert c["opex_cny"] == 4.82e8
    assert c["capex_cny"] == 0.0
    assert c["cost_cny"] == 4.82e8
    assert d["opex_cny"] == 4.87e8
    assert d["capex_cny"] == 0.0
    assert d["cost_cny"] == 4.87e8
    assert d["emission_tco2"] == 445.0


def test_read_d_cells_capex_from_investment(tmp_path):
    """C/D 格年化 CAPEX 自投资产物折算：源 Σ cap_mw × capex_ann × 1000
    + 储热 Σ mwh × storage_ann（LP 同公式，cold_storage 免 capex）。

    capacities 形如 {tech: {zone: MW}}，storage_capacities 形如
    {storage: {zone: MWh}}；无年化表的技术记 0（同 traditional_capacities
    语义）；C/D 共用同一 LP 投资解 → CAPEX 相同。
    """
    import json
    tier = "virtual-north-001"
    _write_baseline(tmp_path, tier)
    inv = tmp_path / tier / "results"
    (inv / f"investment_{tier}.json").write_text(json.dumps({
        "status": "optimal",
        "capacities": {
            "coal_chp": {"0": 38.99, "1": 57.76},
            "gas_boiler": {"0": 100.0},
            "biomass_boiler": {"0": 50.0},  # 无年化表 → 记 0
        },
        "storage_capacities": {
            "water_tank": {"0": 154.6, "1": 371.7},
            "pit_storage": {"0": 490.9},
            "cold_storage": {"0": 999.0},  # 固定输入 → 免 capex（同 LP）
        },
    }))
    capex_annual = {"coal_chp": 120.0, "gas_boiler": 80.0}
    storage_capex_annual = {"water_tank": 50.0, "pit_storage": 30.0}
    c, d = read_d_cells(
        tmp_path / "experiments", tier, capex_annual, storage_capex_annual
    )
    capex_source = (38.99 + 57.76) * 120.0 * 1000.0 + 100.0 * 80.0 * 1000.0
    capex_storage = (154.6 + 371.7) * 50.0 + 490.9 * 30.0
    assert capex_source == pytest.approx(1.961e7)
    capex = capex_source + capex_storage
    assert c["capex_cny"] == pytest.approx(capex)
    assert d["capex_cny"] == pytest.approx(capex)
    assert c["cost_cny"] == pytest.approx(4.82e8 + capex)
    assert d["cost_cny"] == pytest.approx(4.87e8 + capex)


def test_read_d_cells_storage_rate_default_zero(tmp_path):
    """storage_capex_annual 缺省 None → 储热不计 CAPEX（同源语义）。"""
    import json
    tier = "virtual-north-001"
    _write_baseline(tmp_path, tier)
    inv = tmp_path / tier / "results"
    (inv / f"investment_{tier}.json").write_text(json.dumps({
        "status": "optimal",
        "capacities": {"coal_chp": {"0": 10.0}},
        "storage_capacities": {"water_tank": {"0": 100.0}},
    }))
    c, d = read_d_cells(tmp_path / "experiments", tier, {"coal_chp": 50.0})
    capex = 10.0 * 50.0 * 1000.0  # 储热 rate 缺省 → 0
    assert c["capex_cny"] == pytest.approx(capex)
    assert d["capex_cny"] == pytest.approx(capex)


def test_read_d_cells_investment_status_guard(tmp_path):
    """投资产物 status 非 optimal/ok → RuntimeError（容量可能残缺）。"""
    import json
    tier = "virtual-north-001"
    _write_baseline(tmp_path, tier)
    inv = tmp_path / tier / "results"
    (inv / f"investment_{tier}.json").write_text(json.dumps({
        "status": "infeasible",
        "capacities": {"coal_chp": {"0": 10.0}},
    }))
    with pytest.raises(RuntimeError, match="状态"):
        read_d_cells(tmp_path / "experiments", tier, {"coal_chp": 1.0})


def test_read_d_cells_missing_emission_raises(tmp_path):
    """lp 块缺 emission_tco2 → RuntimeError（P1-3 前置提示，不静默 KeyError）。"""
    import json
    tier = "virtual-north-001"
    _write_baseline(tmp_path, tier)
    exp = tmp_path / "experiments" / f"baseline_{tier}"
    (exp / "result.json").write_text(json.dumps({
        "lp": {"cost_cny": 4.87e8},
        "baseline": {"total_cost": 4.82e8, "total_emission": 459.8,
                     "violation_count": 0},
    }))
    with pytest.raises(RuntimeError, match="emission_tco2"):
        read_d_cells(tmp_path / "experiments", tier)


# ---------------------------------------------------------------------------
# run_b —— 关键分支（monkeypatch 桩，不跑真实 LP）
# ---------------------------------------------------------------------------


def test_run_b_infeasible_honest(monkeypatch):
    """B 格运行 LP infeasible → status 如实记录，cost/emission None，capex 保留。"""
    from thermanexus.optimization.solver import SolveResult

    monkeypatch.setattr(
        "thermanexus.optimization.operation.build_operation_model",
        lambda *a, **k: object(),
    )
    monkeypatch.setattr(
        "thermanexus.optimization.solver.solve",
        lambda *a, **k: SolveResult(status="infeasible"),
    )
    cell = run_b(None, None, {}, 123.0)
    assert cell["status"] == "infeasible"
    assert cell["opex_cny"] is None
    assert cell["cost_cny"] is None
    assert cell["emission_tco2"] is None
    assert cell["capex_cny"] == 123.0  # capex 如实保留


def test_run_b_zeroes_storage(monkeypatch):
    """B 格储热显式置零：build_operation_model 收到 storage_capacities={}。"""
    from thermanexus.optimization.solver import SolveResult

    captured: dict[str, Any] = {}

    def fake_build(config, model_input, capacities, **kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(
        "thermanexus.optimization.operation.build_operation_model", fake_build
    )
    monkeypatch.setattr(
        "thermanexus.optimization.solver.solve",
        lambda *a, **k: SolveResult(status="infeasible"),
    )
    run_b(None, None, {}, 0.0)
    assert captured["storage_capacities"] == {}


# ---------------------------------------------------------------------------
# overlay —— 统一口径 Pareto 叠加（纯函数，不跑 LP）
# ---------------------------------------------------------------------------


def test_full_season_op_cell_passes_storage(monkeypatch):
    """全季运行 LP 透传投资储热容量（south 档位前沿关键路径：ε 富化存储
    → op LP）；opex = solve objective，emission = emission_expr 解后估值。"""
    from types import SimpleNamespace

    from orchestration.experiments.traditional_scheme import _full_season_op_cell
    from thermanexus.optimization.solver import SolveResult

    captured: dict[str, Any] = {}

    def fake_build(config, model_input, capacities, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(emission_expr=None)

    monkeypatch.setattr(
        "thermanexus.optimization.operation.build_operation_model", fake_build
    )
    monkeypatch.setattr(
        "thermanexus.optimization.solver.solve",
        lambda *a, **k: SolveResult(status="optimal", objective=42.0),
    )
    monkeypatch.setattr(
        "thermanexus.optimization.objectives.build_emission_objective",
        lambda *a, **k: None,
    )
    monkeypatch.setattr("pyomo.environ.value", lambda v: 7.0)

    op = _full_season_op_cell(
        None, None, {"coal_chp": {"0": 5.0}}, {"water_tank": {"0": 100.0}}
    )
    assert captured["storage_capacities"] == {"water_tank": {"0": 100.0}}
    assert op["status"] == "optimal"
    assert op["opex_cny"] == 42.0
    assert op["emission_tco2"] == 7.0


def test_full_season_op_cell_infeasible_honest(monkeypatch):
    """运行 LP 非 optimal → {status, opex_cny=None, emission_tco2=None}
    （overlay 逐点跳过不可行点，与 run_b 同语义）。"""
    from orchestration.experiments.traditional_scheme import _full_season_op_cell
    from thermanexus.optimization.solver import SolveResult

    monkeypatch.setattr(
        "thermanexus.optimization.operation.build_operation_model",
        lambda *a, **k: object(),
    )
    monkeypatch.setattr(
        "thermanexus.optimization.solver.solve",
        lambda *a, **k: SolveResult(status="timeout"),
    )
    op = _full_season_op_cell(None, None, {}, {})
    assert op["status"] == "timeout"
    assert op["opex_cny"] is None
    assert op["emission_tco2"] is None


def test_iso_compare_a_dominated():
    """前沿点 (cost ≤, emission ≤) A → a_dominated True，等成本/等排放行存在。

    front (250,150) 同时满足 cost ≤ 300 与 emission ≤ 200（严格）→ A 被支配；
    iso_cost 取 cost ≤ 300 中排放最小（250,150）；iso_emission 取
    emission ≤ 200 中成本最小（250,150）。
    """
    a = {"cost_cny": 300.0, "emission_tco2": 200.0}
    front = [
        {"cost_cny": 250.0, "emission_tco2": 150.0},
        {"cost_cny": 350.0, "emission_tco2": 100.0},
        {"cost_cny": 400.0, "emission_tco2": 80.0},
    ]
    cmp = iso_compare(a, front)
    assert cmp["a_dominated"] is True
    row = cmp["iso_cost_at_a_cost"]
    assert row["exists"] is True
    assert row["cost_cny"] == 250.0
    assert row["emission_tco2"] == 150.0
    row = cmp["iso_emission_at_a_emission"]
    assert row["exists"] is True
    assert row["cost_cny"] == 250.0
    assert row["emission_tco2"] == 150.0


def test_iso_compare_no_point_at_a_cost():
    """前沿成本下限高于 A → iso_cost_at_a_cost.exists False + 诚实 note
    （A 比我们最便宜点还便宜——不编造等成本点）。"""
    a = {"cost_cny": 200.0, "emission_tco2": 1000.0}
    front = [
        {"cost_cny": 250.0, "emission_tco2": 900.0},
        {"cost_cny": 300.0, "emission_tco2": 700.0},
    ]
    cmp = iso_compare(a, front)
    row = cmp["iso_cost_at_a_cost"]
    assert row["exists"] is False
    assert row["cost_cny"] is None
    assert row["emission_tco2"] is None
    assert "成本下限" in row["note"]
    # 等排放仍存在：emission ≤ 1000 的点中成本最小 = (250,900)
    row = cmp["iso_emission_at_a_emission"]
    assert row["exists"] is True
    assert row["cost_cny"] == 250.0
    assert row["emission_tco2"] == 900.0
    assert cmp["a_dominated"] is False  # (250,900): cost 250 > 200 不满足


def test_iso_compare_no_point_at_a_emission():
    """A 极清洁（排放低于前沿排放下限）→ iso_emission.exists False + 诚实
    note（无前沿点排放下探到 A——可行域排放下限高于 A）。"""
    a = {"cost_cny": 300.0, "emission_tco2": 50.0}
    front = [
        {"cost_cny": 250.0, "emission_tco2": 100.0},
        {"cost_cny": 200.0, "emission_tco2": 150.0},
    ]
    cmp = iso_compare(a, front)
    row = cmp["iso_emission_at_a_emission"]
    assert row["exists"] is False
    assert row["cost_cny"] is None
    assert row["emission_tco2"] is None
    assert "排放" in row["note"]
    # 等成本仍存在：cost ≤ 300 的点中排放最小 = (250,100)
    row = cmp["iso_cost_at_a_cost"]
    assert row["exists"] is True
    assert row["cost_cny"] == 250.0
    assert row["emission_tco2"] == 100.0
    assert cmp["a_dominated"] is False  # (250,100): emission 100 > 50 不满足


def test_iso_compare_front_endpoints():
    """前沿端点：front_min_cost_point（左上，最便宜）/ front_min_emission_point
    （右下，最清洁），统一 {exists, cost_cny, emission_tco2, note} 形状。"""
    a = {"cost_cny": 500.0, "emission_tco2": 500.0}
    front = [
        {"cost_cny": 300.0, "emission_tco2": 180.0},
        {"cost_cny": 360.0, "emission_tco2": 120.0},
        {"cost_cny": 450.0, "emission_tco2": 90.0},
    ]
    cmp = iso_compare(a, front)
    p = cmp["front_min_cost_point"]
    assert p["exists"] is True
    assert p["cost_cny"] == 300.0
    assert p["emission_tco2"] == 180.0
    p = cmp["front_min_emission_point"]
    assert p["exists"] is True
    assert p["cost_cny"] == 450.0
    assert p["emission_tco2"] == 90.0
    # 端点行 note 非空
    assert cmp["front_min_cost_point"]["note"]


def test_iso_compare_empty_front():
    """空前沿：全部对照行 exists=False + note='前沿为空'，a_dominated False。"""
    a = {"cost_cny": 300.0, "emission_tco2": 200.0}
    cmp = iso_compare(a, {})
    assert cmp["a_dominated"] is False
    for key in (
        "iso_cost_at_a_cost",
        "iso_emission_at_a_emission",
        "front_min_cost_point",
        "front_min_emission_point",
    ):
        assert cmp[key]["exists"] is False
        assert cmp[key]["cost_cny"] is None
        assert cmp[key]["note"] == "前沿为空"


def _stub_front_pipeline(monkeypatch) -> dict[str, Any]:
    """run_unified_front 管线桩：scenario/管线/目标表全替身，ε 扫描结果与
    全季重评结果经返回 dict 注入（不跑真实 LP）。"""
    from types import SimpleNamespace

    state: dict[str, Any] = {"epsilon": [], "op": None}

    monkeypatch.setattr(
        "thermanexus.data.paths.scenario_path",
        lambda tier: Path(__file__),  # 存在即可——管线被整体桩掉
    )
    monkeypatch.setattr(
        "thermanexus.data.pipeline.run_scenario_pipeline",
        lambda tier, scenario_path=None: SimpleNamespace(
            config=None, model_input=None, peak_day_model_input=None,
            weather=None, demand_dict=None,
        ),
    )
    monkeypatch.setattr(
        "thermanexus.data.pipeline.assemble_model_input",
        lambda *a, **k: object(),
    )
    monkeypatch.setattr(
        "thermanexus.optimization.objectives._capex_annualised",
        lambda config: {},
    )
    monkeypatch.setattr(
        "thermanexus.optimization.objectives._storage_capex_annualised",
        lambda config: {},
    )
    monkeypatch.setattr(
        "orchestration.experiments.traditional_scheme.run_epsilon_constraint",
        lambda *a, **k: state["epsilon"],
    )
    monkeypatch.setattr(
        "orchestration.experiments.traditional_scheme._full_season_op_cell",
        lambda *a, **k: state["op"](*a, **k),
    )
    return state


def test_run_unified_front_skips_nonoptimal(monkeypatch):
    """投资 LP 非 optimal 点（phase failure，dual_values=None）显式跳过——
    不进全季重评（省 7200s 空转）、计 n_dropped=1（skipped）；optimal 点
    照常重评进前沿。summary 逐点计数与状态轨迹核对。"""
    from orchestration.experiments.traditional_scheme import run_unified_front
    from thermanexus.optimization.solver import SolveResult

    state = _stub_front_pipeline(monkeypatch)
    state["epsilon"] = [
        SolveResult(status="infeasible"),  # 投资 LP 阶段失败 → skipped
        SolveResult(
            status="optimal",
            objective=1.0,
            dual_values={"_capacities": {}, "_storage_capacities": {}},
        ),
    ]
    state["op"] = lambda *a, **k: {
        "status": "optimal", "opex_cny": 10.0, "emission_tco2": 5.0,
    }
    front, summary = run_unified_front("virtual-north-001", n_points=2)
    assert len(front) == 1
    p = front[0]
    assert p["status"] == "optimal"
    assert p["capex_cny"] == 0.0
    assert p["opex_cny"] == 10.0
    assert p["cost_cny"] == 10.0
    assert p["emission_tco2"] == 5.0
    assert summary["n_points_scan"] == 2
    assert summary["n_optimal"] == 1
    assert summary["n_dropped"] == 1
    assert [s["status"] for s in summary["points"]] == ["skipped", "optimal"]


def test_run_unified_front_records_infeasible_op(monkeypatch):
    """全季运行 LP 不可行的 ε 点如实记 infeasible（不进前沿、计 n_dropped），
    不再静默丢弃——场景默认管径硬约束导致的不可行在输出可见。"""
    from orchestration.experiments.traditional_scheme import run_unified_front
    from thermanexus.optimization.solver import SolveResult

    state = _stub_front_pipeline(monkeypatch)
    state["epsilon"] = [
        SolveResult(
            status="optimal",
            objective=1.0,
            dual_values={"_capacities": {}, "_storage_capacities": {}},
        )
    ]
    state["op"] = lambda *a, **k: {
        "status": "infeasible", "opex_cny": None, "emission_tco2": None,
    }
    front, summary = run_unified_front("virtual-north-001")
    assert front == []
    assert summary["n_points_scan"] == 1
    assert summary["n_optimal"] == 0
    assert summary["n_dropped"] == 1
    assert summary["points"][0]["status"] == "infeasible"


def test_run_overlay_writes_files(tmp_path, monkeypatch):
    """overlay 落盘：pareto_overlay.json 含 front/front_summary/iso_compare，
    pareto_overlay_meta.json 含 git/wall_clock_s/command（复用 _git_meta）。"""
    import json

    from orchestration.experiments.traditional_scheme import run_overlay

    tier = "virtual-north-001"
    exp_dir = tmp_path / "experiments" / f"traditional_{tier}"
    exp_dir.mkdir(parents=True)
    (exp_dir / "result.json").write_text(json.dumps({
        "cell_a_merit_order": {"cost_cny": 300.0, "emission_tco2": 200.0},
    }))
    monkeypatch.setattr(
        "orchestration.experiments.traditional_scheme._DERIVED", tmp_path
    )
    front = [{
        "status": "optimal", "capex_cny": 1.0, "opex_cny": 2.0,
        "cost_cny": 3.0, "emission_tco2": 4.0,
    }]
    summary = {
        "n_points_scan": 2, "n_optimal": 1, "n_dropped": 1,
        "points": front + [{
            "status": "skipped", "capex_cny": None, "opex_cny": None,
            "cost_cny": None, "emission_tco2": None,
        }],
    }
    monkeypatch.setattr(
        "orchestration.experiments.traditional_scheme.run_unified_front",
        lambda tier, n_points=15: (front, summary),
    )
    overlay = run_overlay(tier, n_points=2)
    assert overlay["front"] == front
    assert overlay["front_summary"] == summary
    assert overlay["a_point"] == {"cost_cny": 300.0, "emission_tco2": 200.0}
    assert overlay["iso_compare"]["a_dominated"] is True  # (3.0,4.0) 严格支配 A
    data = json.loads((exp_dir / "pareto_overlay.json").read_text(encoding="utf-8"))
    assert data["front_summary"]["n_dropped"] == 1
    meta = json.loads(
        (exp_dir / "pareto_overlay_meta.json").read_text(encoding="utf-8")
    )
    assert meta["experiment"] == "P1-5-overlay"
    assert meta["scenario_id"] == tier
    assert meta["command"] == f"traditional_scheme.py --tier {tier} --mode overlay"
    assert "git" in meta
    assert "wall_clock_s" in meta


def test_run_overlay_missing_result_hint(tmp_path, monkeypatch):
    """result.json 缺失 → FileNotFoundError 提示先跑 cells 模式。"""
    from orchestration.experiments.traditional_scheme import run_overlay

    monkeypatch.setattr(
        "orchestration.experiments.traditional_scheme._DERIVED", tmp_path
    )
    with pytest.raises(FileNotFoundError, match="先跑 cells"):
        run_overlay("virtual-north-001")


def test_run_unified_front_dominance_filter():
    """统一口径支配过滤（纯函数，不跑 LP）：与 filter_pareto_set 同判据，
    非 optimal 排除，返回按 emission 升序。

    非支配链 (200,200)→(250,120)→(300,95)；(270,130)/(220,210)/(310,110)
    各被链上一点支配；infeasible 点即使坐标更好也不进前沿。
    """
    from orchestration.experiments.traditional_scheme import _filter_dominated

    points = [
        {"cost_cny": 200.0, "emission_tco2": 200.0, "status": "optimal"},
        {"cost_cny": 250.0, "emission_tco2": 120.0, "status": "optimal"},
        {"cost_cny": 300.0, "emission_tco2": 95.0, "status": "optimal"},
        {"cost_cny": 270.0, "emission_tco2": 130.0, "status": "optimal"},  # 被 (250,120) 支配
        {"cost_cny": 220.0, "emission_tco2": 210.0, "status": "optimal"},  # 被 (200,200) 支配
        {"cost_cny": 310.0, "emission_tco2": 110.0, "status": "optimal"},  # 被 (300,95) 支配
        {"cost_cny": 180.0, "emission_tco2": 90.0, "status": "infeasible"},  # 排除
        {"cost_cny": None, "emission_tco2": 10.0, "status": "optimal"},     # 坐标缺失 → 排除
    ]
    kept = _filter_dominated(points)
    assert [(p["cost_cny"], p["emission_tco2"]) for p in kept] == [
        (300.0, 95.0),
        (250.0, 120.0),
        (200.0, 200.0),
    ]
