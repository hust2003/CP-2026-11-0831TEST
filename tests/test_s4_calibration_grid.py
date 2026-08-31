"""S4 T1 — SLURM 标定网格定义与单格输出契约测试。

spec v2 §3.1：12 格网格（xian {13, 54, 100} × K {3,5,9} + virtual-small
{3,5,9}）。SOS2 分段数不可参数化（18 档固定表 + HiGHS 不支持 SOS2 MIP →
定径不动点 LP 路径）——N_seg 维度调整为典型日聚类 K（audit_aggregation
_error 先例同维度，实施前更新授权）。

每格输出契约（spec v2 §3.1）：求解时间逐阶段单列（投资/操作/MPC）、目标值、
成本构成（管径 CAPEX/泵耗单列）、w_p 管径分布、实际管段数 m、
Hardy-Cross 验证层红绿、JSON 落盘。
"""

from __future__ import annotations

import json

import pytest


@pytest.fixture()
def grid_module():
    from scripts.s1_calibration_grid import (
        GRID,
        main,
        run_cell,
    )

    return {"GRID": GRID, "main": main, "run_cell": run_cell}


# ---------------------------------------------------------------------------
# 网格定义（spec v2 §3.1，12 格）
# ---------------------------------------------------------------------------


def test_grid_definition_12_cells(grid_module) -> None:
    cells = grid_module["GRID"]
    assert len(cells) == 12

    labels = [c["label"] for c in cells]
    assert len(set(labels)) == 12, "cell labels must be unique"

    xian_labels = {c["label"] for c in cells if c["scenario_id"].startswith("xian")}
    virtual_labels = {
        c["label"] for c in cells if c["scenario_id"].startswith("virtual-small")
    }
    # xian {13, 54, 100} × K {3,5,9} = 9 格；virtual-small K {3,5,9} = 3 格
    assert len(xian_labels) == 9
    assert len(virtual_labels) == 3

    for c in cells:
        assert c["n_typical_days"] in (3, 5, 9), c
        assert c["scenario_id"]
        assert c["label"] == f'{c["scenario_id"]}-k{c["n_typical_days"]}'


def test_grid_zone_expectations(grid_module) -> None:
    cells = grid_module["GRID"]
    by_scenario = {c["scenario_id"] for c in cells}
    assert "xian-001" in by_scenario          # 13 zone 现状场景
    assert "xian-54-001" in by_scenario       # S3 实际 54 zone（≈ spec 50 档）
    assert "xian-100-001" in by_scenario      # 100 zone
    assert "virtual-small-001" in by_scenario

    for c in cells:
        if c["scenario_id"] == "xian-001":
            assert c["zone_expected"] == 13
        elif c["scenario_id"] == "xian-54-001":
            assert c["zone_expected"] == 54
        elif c["scenario_id"] == "xian-100-001":
            assert c["zone_expected"] == 100
        elif c["scenario_id"] == "virtual-small-001":
            assert c["zone_expected"] == 4


# ---------------------------------------------------------------------------
# 单格输出契约（spec v2 §3.1：JSON 落盘，逐阶段时间/目标/成本/分布/m/红绿）
# ---------------------------------------------------------------------------


def test_run_cell_output_schema(grid_module, tmp_path, monkeypatch) -> None:
    """Mock 各阶段后 run_cell 必须产出完整的规格键集（JSON 序列化）。"""
    run_cell = grid_module["run_cell"]

    def fake_invest(*args, **kwargs):
        return {
            "status": "optimal",
            "objective": 4.2861e10,
            "solver_time_s": 248.0,
            "wall_s": 250.0,
            "pipe_capex_cny": 1.2e8,
            "pump_cost_cny": 3.4e7,
            "n_pipes_m": 29,
            "zone_actual": 13,
            "dn_distribution": {100.0: 3, 150.0: 5, 300.0: 21},
        }

    def fake_operation(*args, **kwargs):
        return {
            "status": "optimal",
            "objective": 4.5e10,
            "solver_time_s": 229.0,
            "wall_s": 1700.0,
            "season_hours": 3648,
        }

    def fake_mpc(*args, **kwargs):
        return {"status": "ok", "n_steps": 24, "wall_s": 18.0}

    def fake_hc(*args, **kwargs):
        return {
            "is_feasible": True,
            "max_velocity_m_s": 2.1,
            "min_node_pressure_bar": 1.4,
            "iterations": 12,
            "residual": 1e-9,
            "n_violating_pipes": 0,
        }

    monkeypatch.setattr("scripts.s1_calibration_grid._invest_stage", fake_invest)
    monkeypatch.setattr("scripts.s1_calibration_grid._operation_stage", fake_operation)
    monkeypatch.setattr("scripts.s1_calibration_grid._mpc_stage", fake_mpc)
    monkeypatch.setattr("scripts.s1_calibration_grid._hydraulic_check", fake_hc)

    out = run_cell(
        {"scenario_id": "xian-001", "n_typical_days": 3, "zone_expected": 13},
        out_dir=tmp_path,
    )

    # 规格 §3.1 键全集
    assert out["cell"] == "xian-001-k3"
    assert out["scenario_id"] == "xian-001"
    assert out["n_typical_days"] == 3
    assert out["zone_actual"] == 13
    assert set(out["stage_times_s"]) >= {"invest", "operation", "mpc"}
    assert out["invest"]["objective"] == 4.2861e10
    assert out["invest"]["pipe_capex_cny"] == 1.2e8
    assert out["invest"]["pump_cost_cny"] == 3.4e7
    assert out["invest"]["n_pipes_m"] == 29
    assert out["invest"]["dn_distribution"] == {100.0: 3, 150.0: 5, 300.0: 21}
    assert out["hardy_cross"]["is_feasible"] is True

    # JSON 可序列化 + 落盘
    payload = json.dumps(out)
    assert '"cell": "xian-001-k3"' in payload
    assert (tmp_path / "xian-001-k3.json").exists()


def test_cli_list_cells(grid_module) -> None:
    """--list 打印 12 格（每行一个 cell label）。"""
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, "scripts/s1_calibration_grid.py", "--list"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    lines = [ln.strip() for ln in result.stdout.splitlines() if ln.strip()]
    assert len(lines) == 12
    assert "xian-001-k3" in lines
    assert "virtual-small-001-k9" in lines
