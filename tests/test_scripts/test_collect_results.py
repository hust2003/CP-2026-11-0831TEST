"""实验汇总层——章节表格渲染与摘要合并纯函数测试。"""
from __future__ import annotations

import json

from orchestration.experiments.collect_results import (
    chapter_tables,
    collect_experiment_results,
    load_legacy_outputs,
    merge_summary,
)


def _sample_summary() -> dict:
    return {
        "experiments": [
            {
                "experiment": "P0-3", "scenario_id": "virtual-south-001",
                "result": {"n_frontier": 9, "knee": {"cost": 1.2e8, "emission": 4000.0}},
            },
            {
                "experiment": "P1-3", "scenario_id": "virtual-south-001",
                "result": {"cost_gap_pct": 12.3, "emission_gap_pct": 25.0,
                           "baseline_violations": 0},
            },
        ]
    }


def test_merge_summary_deduplicates_and_keys() -> None:
    """合并扫描结果：experiment+scenario 为键；同键重复记录去重；缺 meta 的记录标注。"""
    summary = _sample_summary()
    # 重复记录（同 experiment + scenario）→ 去重，n_experiments 不变
    summary["experiments"].append({
        "experiment": "P0-3", "scenario_id": "virtual-south-001",
        "result": {"n_frontier": 9, "knee": {"cost": 1.2e8, "emission": 4000.0}},
    })
    merged = merge_summary(summary["experiments"])
    assert merged["n_experiments"] == 2
    assert len(merged["experiments"]) == 2
    assert merged["experiments"][0]["experiment"] == "P0-3"


def test_chapter_tables_knee_none_safe() -> None:
    """P0-3 记录 knee=None（前沿 <2 点，生产者合法形状）→ 不崩，膝点列留空。"""
    summary = {
        "experiments": [
            {"experiment": "P0-3", "scenario_id": "virtual-south-001",
             "result": {"n_frontier": 1, "knee": None}},
        ]
    }
    md = chapter_tables(summary)["P0-3-定容方法.md"]
    assert "| virtual-south-001 | 1 |  |  |" in md


def test_collect_experiment_results_prefers_result_experiment(tmp_path) -> None:
    """result.experiment 优先于目录前缀（前缀 'baseline' ≠ id 'P1-3'）。"""
    exp_dir = tmp_path / "experiments"
    d = exp_dir / "baseline_virtual-south-001"
    d.mkdir(parents=True)
    (d / "result.json").write_text(
        json.dumps({"experiment": "P1-3", "scenario_id": "virtual-south-001",
                    "cost_gap_pct": 1.0}),
        encoding="utf-8",
    )
    recs = collect_experiment_results(exp_dir)
    assert len(recs) == 1
    assert recs[0]["experiment"] == "P1-3"
    assert recs[0]["scenario_id"] == "virtual-south-001"
    assert recs[0]["meta"] is None


def test_load_legacy_outputs_s2_file_names(tmp_path) -> None:
    """S2 契约文件名（operation_result.json 等）正确加载；无生产者的 pareto.json 不载。"""
    tier_dir = tmp_path / "virtual-south-001"
    tier_dir.mkdir()
    (tier_dir / "operation_result.json").write_text('{"objective": 1.0}', encoding="utf-8")
    (tier_dir / "pareto_front.json").write_text('[{"cost": 1.0}]', encoding="utf-8")
    (tier_dir / "pareto.json").write_text('{}', encoding="utf-8")
    out = load_legacy_outputs(tmp_path, ["virtual-south-001"])
    assert "operation_result_virtual-south-001" in out
    assert "pareto_front_virtual-south-001" in out
    assert "pareto_virtual-south-001" not in out
    assert "operation_virtual-south-001" not in out


def test_chapter_tables_p0_3_contains_knee() -> None:
    """P0-3 → 定容方法章节表格：膝点 cost/emission 列。"""
    tables = chapter_tables(_sample_summary())
    assert "P0-3-定容方法.md" in tables
    md = tables["P0-3-定容方法.md"]
    assert "| scenario | n_frontier | knee_cost_cny | knee_emission_tco2 |" in md
    assert "| virtual-south-001 | 9 | 120000000.0 | 4000.0 |" in md


def test_chapter_tables_p1_3_contains_gaps() -> None:
    """P1-3 → 调度基准章节表格：差% + 缺额次数。"""
    tables = chapter_tables(_sample_summary())
    md = tables["P1-3-调度基准.md"]
    assert "| virtual-south-001 | 12.3% | 25.0% | 0 |" in md


def test_chapter_tables_empty_summary_safe() -> None:
    """无实验 → 每章节返回空表头（不崩）。"""
    tables = chapter_tables({"experiments": []})
    assert tables == {}
