"""S4 T2 — SLURM 标定结果汇总器测试。

spec v2 §3.1/§3.3：JSON 收集 → 权衡曲线（时间 vs zone 数，每 K 一条；
目标值粒度敏感度；管径分布一致性）→ 可解释报告（docs/demo/）。
聚合误差口径 (a)：K 维度复用 ``audit_aggregation_error`` 先例（最大 K 为
参照、最小 K 偏差 <2% 推荐）；(b) 目标值随粒度漂移单列为"粒度敏感度"。
"""

from __future__ import annotations

import json


def _write_cell(tmp_path, label: str, **overrides) -> dict:
    cell = {
        "cell": label,
        "scenario_id": label.rsplit("-k", 1)[0],
        "zone_expected": 4 if "virtual" in label else 13,
        "zone_actual": 4 if "virtual" in label else 13,
        "n_typical_days": int(label.rsplit("-k", 1)[1]),
        "stage_times_s": {"invest": 3.5, "operation": 121.0, "mpc": 20.0},
        "invest": {
            "status": "optimal",
            "objective": 1.0e9,
            "solver_time_s": 3.4,
            "pipe_capex_cny": 1.2e6,
            "pump_cost_cny": 4.0e6,
            "n_pipes_m": 6,
            "dn_distribution": {"900": 1, "700": 2, "125": 3},
        },
        "operation": {"status": "optimal", "objective": 8.3e8, "solver_time_s": 77.0},
        "mpc": {"status": "ok", "n_steps": 24, "wall_s": 20.0},
        "hardy_cross": {"is_feasible": True},
        "notes": [],
    }
    for k, v in overrides.items():
        cell[k] = v
    path = tmp_path / f"{label}.json"
    path.write_text(json.dumps(cell), encoding="utf-8")
    return cell


def test_summary_table_rows(tmp_path) -> None:
    """3 格 JSON → 汇总表 3 行、关键字段齐（时间/目标/成本/m/红绿）。"""
    from scripts.s1_calibration_summary import summarize

    _write_cell(tmp_path, "virtual-small-001-k3")
    _write_cell(tmp_path, "virtual-small-001-k5", invest={"status": "optimal",
               "objective": 1.1e9, "solver_time_s": 4.0,
               "pipe_capex_cny": 1.3e6, "pump_cost_cny": 4.2e6,
               "n_pipes_m": 6, "dn_distribution": {"900": 1}})
    _write_cell(tmp_path, "virtual-small-001-k9")
    rows = summarize(tmp_path)
    assert len(rows) == 3

    row = rows[0]
    assert row["cell"] == "virtual-small-001-k3"
    assert row["zone"] == 4
    assert row["k"] == 3
    assert row["invest_s"] == 3.5
    assert row["objective"] == 1.0e9
    assert row["pipe_capex_cny"] == 1.2e6
    assert row["pump_cost_cny"] == 4.0e6
    assert row["m"] == 6
    assert row["hc_green"] is True


def test_k_aggregation_error_reference_largest_k(tmp_path) -> None:
    """K 维度聚合误差：参照 = 同场景最大 K（audit_aggregation_error 先例）。"""
    from scripts.s1_calibration_summary import k_aggregation_error

    cells = {
        "virtual-small-001-k3": 1.0e9,
        "virtual-small-001-k5": 1.1e9,
        "virtual-small-001-k9": 1.2e9,
    }
    dev = k_aggregation_error(cells)
    # 参照 k9=1.2e9：k3 dev=(1.0-1.2)/1.2*100=-16.67%；k5 dev≈-8.33%；k9=0
    assert dev["virtual-small-001-k3"] == round((1.0e9 - 1.2e9) / 1.2e9 * 100.0, 2)
    assert dev["virtual-small-001-k5"] == round((1.1e9 - 1.2e9) / 1.2e9 * 100.0, 2)
    assert dev["virtual-small-001-k9"] == 0.0
    # 推荐 K：偏差 <2% 的最小 K（本例均超 2% → 推荐参照 K=9）
    assert k_aggregation_error(cells, recommended=True) == 9


def test_zone_demand_aggregation_error_mock(tmp_path) -> None:
    """zone 维度需求聚合误差：13-zone 分组 vs 100-zone 聚合到同分组。"""
    from scripts.s1_calibration_summary import zone_demand_aggregation_error

    # 同一 building 集：zone_id 列（13-zone 分区 vs 100-zone 分区）
    zone_13 = [0, 0, 1, 1, 1]       # 5 栋 → 2 组
    zone_100 = [0, 0, 0, 1, 1]      # 同 5 栋 → 4 组
    floor_area = [100.0, 200.0, 50.0, 50.0, 100.0]
    report = zone_demand_aggregation_error(zone_13, zone_100, floor_area)
    # 13-zone 分组需求：[300, 200]；100-zone 聚合到 13-zone 分组：[350, 150]
    # 组 0：|300-350|/300 = 16.67%；组 1：|200-150|/200 = 25%
    assert report["n_groups"] == 2
    assert report["group_relative_error_pct"][0] == round(50.0 / 300.0 * 100.0, 2)
    assert report["mean_relative_error_pct"] == round(
        (50.0 / 300.0 + 50.0 / 200.0) / 2 * 100.0, 2,
    )


def test_report_md_and_curves_generated(tmp_path) -> None:
    """汇总器产出：md 报告（docs/demo 风格落点）+ 权衡曲线 png。"""
    from scripts.s1_calibration_summary import generate_report

    out = tmp_path / "docs" / "demo"
    out.mkdir(parents=True)
    _write_cell(tmp_path, "virtual-small-001-k3")
    _write_cell(tmp_path, "virtual-small-001-k9")
    _write_cell(tmp_path, "xian-001-k3", zone_expected=13, zone_actual=13)
    _write_cell(tmp_path, "xian-001-k9", zone_expected=13, zone_actual=13)

    report_path = generate_report(tmp_path, out_dir=out)
    assert report_path.exists()
    text = report_path.read_text(encoding="utf-8")
    assert "zone" in text.lower() and "k" in text.lower()
    assert "virtual-small-001" in text

    pngs = sorted(out.glob("*.png"))
    assert pngs, "至少一张权衡曲线图"
