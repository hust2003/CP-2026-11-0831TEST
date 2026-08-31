"""thermanexus.analysis.export 的测试 — 仿真结果数据表导出。

fixture dict 为手构，形状与真实管线返回一致：
- investment: ``run_full_optimize_pipeline()``（orchestration/core/planning.py）
- operation:  ``run_operation_pipeline()``（orchestration/core/planning.py）
- pareto:     ``run_pareto_pipeline()["points"]``（orchestration/core/planning.py）
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from thermanexus.analysis.export import (
    export_all,
    export_investment_result,
    export_operation_result,
    export_pareto,
)
from thermanexus.optimization.solver import SolveResult

# ---------------------------------------------------------------------------
# Fixtures — 手构 dict，形状与真实管线返回一致
# ---------------------------------------------------------------------------


def _investment_result() -> dict:
    return {
        "scenario_id": "xian-001",
        "status": "optimal",
        "objective": 12345.6,
        "solver_time_s": 12.3,
        "capacities": {
            "gas_boiler": {"z1": 120.0, "z2": 80.5},
            "air_source_hp": {"z1": 30.25},
        },
        "storage_capacities": {"ptes": {"z1": 500.0}},
        "dispatch": {"gas_boiler": {"z1": [10.0, 11.0]}},
        "storage_soc": {},
        "cost_breakdown": {
            "capex_cny": 1.0e7,
            "fuel_cny": 2.0e7,
            "electricity_cny": 3.0e6,
            "carbon_cny": 4.0e5,
            "total_cny": 1.234e7,
        },
        "total_emission_tco2": 1234.5,
        "lcoh_cny_per_mwh": 210.5,
        "renewable_share": 0.15,
        "dual_values": {"_cost": 1.0},
        "slack_report": {},
        "demand": [[10.0, 11.0], [5.0, 6.0]],
        "zone_ids": ["z1", "z2"],
        "timestep_labels": ["0", "1"],
        "flows": [{"source": "gas_boiler", "target": "z1", "value": 21.0}],
    }


def _operation_result() -> dict:
    """全季结果：supply_by_source 为逐时序列（完整形状）。"""
    return {
        "scenario_id": "xian-001",
        "status": "optimal",
        "objective": 1000.0,
        "solver_time_s": 200.0,
        "season_hours": 3,
        "total_supply_mwh": 40.0,
        "total_demand_mwh": 38.0,
        "max_hourly_balance_mwh": 1.0,
        "supply_by_source": {
            "gas_boiler": [10.0, 11.0, 12.0],
            "air_source_hp": [1.0, 1.5, 2.0],
        },
        "demand_by_zone": {"z1": 27.0, "z2": 11.0},
        "hourly_balance": [1.0, 0.5, 0.5],
        "demand": [[8.0, 9.0, 10.0], [3.0, 4.0, 4.0]],  # [zone][t] MW
        "zone_ids": ["z1", "z2"],
        "timestep_labels": ["0", "1", "2"],
        "flows": [],
        "comfort_violation_hours": 0,
        "slack_report": {},
    }


def _pareto_points() -> list[dict]:
    return [
        {
            "cost_cny": 1.0e8,
            "emission_tco2": 5000.0,
            "capacities": {"gas_boiler": {"z1": 100.0}},
            "renewable_share": 0.1,
            "lcoh_cny_per_mwh": 250.0,
        },
        {
            "cost_cny": 1.2e8,
            "emission_tco2": 4000.0,
            "capacities": {"gas_boiler": {"z1": 110.0}},
            "renewable_share": 0.2,
            "lcoh_cny_per_mwh": 260.0,
        },
        {
            "cost_cny": 1.5e8,
            "emission_tco2": 3000.0,
            "capacities": {"air_source_hp": {"z1": 40.0}},
            "renewable_share": 0.35,
            "lcoh_cny_per_mwh": 270.0,
        },
    ]


def _read_csv(path: Path) -> list[list[str]]:
    with path.open(encoding="utf-8") as f:
        return list(csv.reader(f))


# ---------------------------------------------------------------------------
# export_investment_result
# ---------------------------------------------------------------------------


def test_export_investment_result_files_and_rows(tmp_path: Path) -> None:
    path = export_investment_result("xian-001", _investment_result(), tmp_path)

    assert path == tmp_path / "investment_xian-001.csv"
    assert path.exists()
    assert (tmp_path / "investment_xian-001.json").exists()

    rows = _read_csv(path)
    assert rows[0] == ["source", "zone", "capacity_mw"]
    assert len(rows) == 4  # 表头 + 3 行容量
    assert rows[1] == ["gas_boiler", "z1", "120.0"]
    assert rows[3] == ["air_source_hp", "z1", "30.25"]


def test_export_investment_result_json_roundtrip(tmp_path: Path) -> None:
    export_investment_result("xian-001", _investment_result(), tmp_path)

    with (tmp_path / "investment_xian-001.json").open(encoding="utf-8") as f:
        payload = json.load(f)

    assert payload["scenario_id"] == "xian-001"
    assert payload["objective"] == pytest.approx(12345.6)
    assert payload["total_emission_tco2"] == pytest.approx(1234.5)
    assert payload["capacities"]["gas_boiler"]["z2"] == pytest.approx(80.5)

    # CSV 数值与 JSON 一致
    rows = _read_csv(tmp_path / "investment_xian-001.csv")
    assert float(rows[2][2]) == pytest.approx(payload["capacities"]["gas_boiler"]["z2"])


def test_export_investment_result_empty_capacities(tmp_path: Path) -> None:
    result = _investment_result()
    result["capacities"] = {}

    path = export_investment_result("xian-001", result, tmp_path)

    rows = _read_csv(path)
    assert rows == [["source", "zone", "capacity_mw"]]
    assert (tmp_path / "investment_xian-001.json").exists()


# ---------------------------------------------------------------------------
# export_operation_result
# ---------------------------------------------------------------------------


def test_export_operation_result_hourly_source_columns(tmp_path: Path) -> None:
    path = export_operation_result("xian-001", _operation_result(), tmp_path)

    assert path == tmp_path / "operation_xian-001.csv"
    rows = _read_csv(path)
    assert rows[0] == ["t", "gas_boiler", "air_source_hp", "supply_mw", "demand_mw", "balance_mw"]
    assert len(rows) == 4  # 表头 + season_hours=3 行

    # t=1: demand = 9 + 4 = 13, balance = 0.5, supply = 13.5
    row = [float(v) for v in rows[2]]
    assert row == pytest.approx([1.0, 11.0, 1.5, 13.5, 13.0, 0.5])


def test_export_operation_result_json_roundtrip(tmp_path: Path) -> None:
    export_operation_result("xian-001", _operation_result(), tmp_path)

    with (tmp_path / "operation_xian-001.json").open(encoding="utf-8") as f:
        payload = json.load(f)

    assert payload["season_hours"] == 3
    assert payload["hourly_balance"] == [1.0, 0.5, 0.5]
    assert payload["supply_by_source"]["gas_boiler"] == [10.0, 11.0, 12.0]


def test_export_operation_result_scalar_supply_by_source(tmp_path: Path) -> None:
    """真实管线返回：supply_by_source 为全季合计标量 → 无源列，总供热量用恒等式。"""
    op_result = _operation_result()
    op_result["supply_by_source"] = {"gas_boiler": 33.0, "air_source_hp": 4.5}

    path = export_operation_result("xian-001", op_result, tmp_path)

    rows = _read_csv(path)
    assert rows[0] == ["t", "supply_mw", "demand_mw", "balance_mw"]
    assert len(rows) == 4
    # t=0: demand = 8 + 3 = 11, balance = 1.0, supply = 12.0
    assert [float(v) for v in rows[1]] == pytest.approx([0.0, 12.0, 11.0, 1.0])


def test_export_operation_result_single_row(tmp_path: Path) -> None:
    op_result = _operation_result()
    op_result["season_hours"] = 1
    op_result["hourly_balance"] = [0.0]
    op_result["demand"] = [[10.0], [5.0]]
    op_result["supply_by_source"] = {"gas_boiler": [15.0]}

    path = export_operation_result("xian-001", op_result, tmp_path)

    rows = _read_csv(path)
    assert len(rows) == 2  # 表头 + 1 行
    assert [float(v) for v in rows[1]] == pytest.approx([0.0, 15.0, 15.0, 15.0, 0.0])


def test_export_operation_result_empty(tmp_path: Path) -> None:
    op_result = _operation_result()
    op_result["season_hours"] = 0
    op_result["hourly_balance"] = []
    op_result["demand"] = []
    op_result["supply_by_source"] = {}

    path = export_operation_result("xian-001", op_result, tmp_path)

    rows = _read_csv(path)
    assert rows == [["t", "supply_mw", "demand_mw", "balance_mw"]]


# ---------------------------------------------------------------------------
# export_pareto
# ---------------------------------------------------------------------------


def test_export_pareto_rows_and_json(tmp_path: Path) -> None:
    path = export_pareto("xian-001", _pareto_points(), tmp_path)

    assert path == tmp_path / "pareto_xian-001.csv"
    rows = _read_csv(path)
    assert rows[0] == ["cost_cny", "emission_tco2"]
    assert len(rows) == 4  # 表头 + 3 点
    assert [float(v) for v in rows[2]] == pytest.approx([1.2e8, 4000.0])

    with (tmp_path / "pareto_xian-001.json").open(encoding="utf-8") as f:
        payload = json.load(f)
    assert payload["scenario_id"] == "xian-001"
    assert len(payload["points"]) == 3
    assert payload["points"][0]["cost_cny"] == pytest.approx(1.0e8)
    assert payload["points"][0]["emission_tco2"] == pytest.approx(5000.0)
    assert payload["points"][0]["capacities"] == {"gas_boiler": {"z1": 100.0}}


def test_export_pareto_accepts_solve_result(tmp_path: Path) -> None:
    points = [
        SolveResult(
            status="optimal",
            objective=1.0e8,
            dual_values={
                "_cost": 1.0e8,
                "_emission": 5000.0,
                "_capacities": {"gas_boiler": {"z1": 100.0}},
                "_renewable_share": 0.1,
                "_lcoh": 250.0,
            },
        ),
        SolveResult(
            status="optimal",
            objective=1.5e8,
            dual_values={"_cost": 1.5e8, "_emission": 3000.0},
        ),
    ]
    path = export_pareto("xian-001", points, tmp_path)

    rows = _read_csv(path)
    assert len(rows) == 3
    assert [float(v) for v in rows[2]] == pytest.approx([1.5e8, 3000.0])

    with (tmp_path / "pareto_xian-001.json").open(encoding="utf-8") as f:
        payload = json.load(f)
    assert payload["points"][1]["renewable_share"] == 0.0  # 未富集键回落 0.0


def test_export_pareto_empty(tmp_path: Path) -> None:
    path = export_pareto("xian-001", [], tmp_path)

    rows = _read_csv(path)
    assert rows == [["cost_cny", "emission_tco2"]]

    with (tmp_path / "pareto_xian-001.json").open(encoding="utf-8") as f:
        payload = json.load(f)
    assert payload["points"] == []


def test_export_pareto_single_point(tmp_path: Path) -> None:
    path = export_pareto("xian-001", _pareto_points()[:1], tmp_path)

    rows = _read_csv(path)
    assert len(rows) == 2
    assert [float(v) for v in rows[1]] == pytest.approx([1.0e8, 5000.0])


# ---------------------------------------------------------------------------
# export_all
# ---------------------------------------------------------------------------


def test_export_all(tmp_path: Path) -> None:
    results = {
        "investment": _investment_result(),
        "operation": _operation_result(),
        "pareto": _pareto_points(),
    }
    paths = export_all("xian-001", results, tmp_path)

    assert len(paths) == 3
    assert all(p.exists() for p in paths)
    assert {p.name for p in paths} == {
        "investment_xian-001.csv",
        "operation_xian-001.csv",
        "pareto_xian-001.csv",
    }


def test_export_all_skips_missing_keys(tmp_path: Path) -> None:
    paths = export_all("xian-001", {"operation": _operation_result()}, tmp_path)

    assert paths == [tmp_path / "operation_xian-001.csv"]
    assert not (tmp_path / "investment_xian-001.csv").exists()
    assert not (tmp_path / "pareto_xian-001.csv").exists()
