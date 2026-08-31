"""profiling runner 测试——monkeypatch 不跑真 LP。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from orchestration.core.profiling.runner import _collect_mpc_elapsed, run_profile
from thermanexus.profiling import profiling


class FakeSolveResult:
    status = "optimal"
    objective = 1.0
    solver_time_s = 0.5


class FakeInfeasibleSolveResult:
    status = "infeasible"
    objective = None
    solver_time_s = 0.5


async def _fake_mpc_pipeline(
    scenario: str, n_steps: int, mode: str = "lp"
) -> dict[str, Any]:
    """记录真实 production 嵌套结构（depth-3）：stage.mpc → mpc.total →
    mpc.step_lp → mpc.fallback——_fallback_dispatch 在 _step_lp 内部调用，
    mpc.fallback 是 mpc.step_lp 的 child，不是 mpc.total 的。"""
    with profiling.timed("mpc.total"):  # noqa: SIM117 —— 嵌套 with 即嵌套 profile 树
        with profiling.timed("mpc.step_lp"):  # noqa: SIM117
            with profiling.timed("mpc.fallback"):  # noqa: SIM117
                await asyncio.sleep(0.001)
        with profiling.timed("mpc.step_nn"):  # noqa: SIM117
            await asyncio.sleep(0.001)
    return {"scenario_id": scenario, "status": "ok"}


def test_run_profile_writes_json(tmp_path: Path) -> None:
    out = tmp_path / "profile.json"
    with patch("orchestration.core.profiling.runner.run_scenario_pipeline") as mock_pipeline, \
         patch("orchestration.core.profiling.runner.build_investment_model") as mock_build, \
         patch("orchestration.core.profiling.runner.solve") as mock_solve:
        mock_solve.return_value = FakeSolveResult()
        run_profile("virtual-small-001", threads=1, timeout=60, out=out)
    mock_pipeline.assert_called_once()
    mock_build.assert_called_once()
    mock_solve.assert_called_once()
    assert out.exists()
    data = json.loads(out.read_text())
    assert data["scenario"] == "virtual-small-001"
    assert data["threads"] == 1
    assert isinstance(data["tree"], dict)
    assert data["status"] == "ok"


def test_run_profile_records_stage_timing(tmp_path: Path) -> None:
    out = tmp_path / "profile.json"
    with patch("orchestration.core.profiling.runner.run_scenario_pipeline") as mock_pipeline, \
         patch("orchestration.core.profiling.runner.build_investment_model") as mock_build, \
         patch("orchestration.core.profiling.runner.solve") as mock_solve:
        mock_solve.return_value = FakeSolveResult()
        run_profile("virtual-small-001", threads=1, timeout=60, out=out)
    mock_pipeline.assert_called_once()
    mock_build.assert_called_once()
    mock_solve.assert_called_once()
    data = json.loads(out.read_text())
    assert "stage.pipeline" in data["tree"]
    assert "stage.build" in data["tree"]
    assert "stage.solve" in data["tree"]


def test_run_profile_with_mpc_records_p50(tmp_path: Path) -> None:
    out = tmp_path / "profile.json"
    mpc_calls: list[str] = []

    async def fake_mpc(scenario: str, n_steps: int, mode: str = "lp") -> dict[str, Any]:
        mpc_calls.append(scenario)
        return await _fake_mpc_pipeline(scenario, n_steps, mode)

    with patch("orchestration.core.profiling.runner.run_scenario_pipeline"), \
         patch("orchestration.core.profiling.runner.build_investment_model"), \
         patch("orchestration.core.profiling.runner.solve") as mock_solve, \
         patch(
             "orchestration.core.profiling.runner.run_mpc_closed_loop_pipeline",
             new=fake_mpc,
         ):
        mock_solve.return_value = FakeSolveResult()
        run_profile(
            "virtual-small-001",
            threads=1,
            timeout=60,
            with_mpc=True,
            repeat=3,
            out=out,
        )
    assert mpc_calls == ["virtual-small-001"] * 3
    data = json.loads(out.read_text())
    tree = data["tree"]
    # Issue 2：主运行 stage 树在 mpc 循环的 reset 后仍保留
    assert "stage.pipeline" in tree
    assert tree["stage.pipeline"]["count"] == 1
    # Issue 1：递归收集全树 mpc.* 节点（depth-3：mpc.fallback 嵌套在
    # mpc.step_lp 下，一级查找会漏）
    p50 = tree["mpc.p50"]
    assert set(p50) == {"mpc.total", "mpc.step_lp", "mpc.step_nn", "mpc.fallback"}
    assert all(v > 0 for v in p50.values())
    p95 = tree["mpc.p95"]
    assert set(p95) == set(p50)
    assert all(v > 0 for v in p95.values())
    assert data["meta"]["repeat"] == 3


def test_collect_mpc_elapsed_depth3() -> None:
    """递归收集器必须抓到 depth-3 嵌套的所有 mpc.* 节点（含 mpc.fallback）。

    真实 production 树：stage.mpc → mpc.total → mpc.step_lp → mpc.fallback。
    """
    tree: dict[str, Any] = {
        "stage.pipeline": {
            "count": 1,
            "elapsed_s": 0.1,
            "children": {"pipeline.assemble": {"count": 1, "elapsed_s": 0.05, "children": {}}},
        },
        "stage.mpc": {
            "count": 1,
            "elapsed_s": 0.3,
            "children": {
                "mpc.total": {
                    "count": 1,
                    "elapsed_s": 0.3,
                    "children": {
                        "mpc.step_lp": {
                            "count": 1,
                            "elapsed_s": 0.2,
                            "children": {
                                "mpc.fallback": {
                                    "count": 1,
                                    "elapsed_s": 0.05,
                                    "children": {},
                                }
                            },
                        },
                        "mpc.step_nn": {
                            "count": 0,
                            "elapsed_s": 0.0,
                            "children": {},
                        },
                    },
                }
            },
        },
    }
    collected = _collect_mpc_elapsed(tree)
    assert set(collected) == {"mpc.total", "mpc.step_lp", "mpc.step_nn", "mpc.fallback"}
    assert collected["mpc.total"] == [0.3]
    assert collected["mpc.step_lp"] == [0.2]
    assert collected["mpc.fallback"] == [0.05]
    assert collected["mpc.step_nn"] == [0.0]
    # 非 mpc.* 节点不采集
    assert "stage.mpc" not in collected
    assert "pipeline.assemble" not in collected
    # 多轮 repeat：同一 key 多条 elapsed 合并（extend）
    tree["stage.mpc"]["children"]["mpc.total"]["elapsed_s"] = 0.4
    tree["stage.mpc"]["children"]["mpc.total"]["count"] = 2
    collected2 = _collect_mpc_elapsed(tree)
    assert collected2["mpc.total"] == [0.4]


def test_run_profile_failure_still_writes_json(tmp_path: Path) -> None:
    out = tmp_path / "profile.json"
    with patch("orchestration.core.profiling.runner.run_scenario_pipeline") as mock_pipeline, \
         patch("orchestration.core.profiling.runner.build_investment_model") as mock_build, \
         patch("orchestration.core.profiling.runner.solve") as mock_solve, \
         patch(
             "orchestration.core.profiling.runner._extract_investment_outputs"
         ) as mock_extract, \
         patch(
             "orchestration.core.profiling.runner.run_operation_pipeline"
         ) as mock_op:
        mock_solve.return_value = FakeInfeasibleSolveResult()
        # with_operation=True：若未按 status 守卫，_extract_investment_outputs
        # 会在未加载解的模型上被调用而抛异常（T12 教训）
        run_profile(
            "virtual-small-001",
            threads=1,
            timeout=60,
            with_operation=True,
            with_mpc=True,
            out=out,
        )
    mock_pipeline.assert_called_once()
    mock_build.assert_called_once()
    mock_solve.assert_called_once()
    mock_extract.assert_not_called()
    mock_op.assert_not_called()
    assert out.exists()
    data = json.loads(out.read_text())
    assert data["status"] == "infeasible"
    # Issue 3：失败求解仍落盘已采集的 stage 树
    assert "stage.pipeline" in data["tree"]
    assert "stage.solve" in data["tree"]
    assert "mpc.p50" not in data["tree"]


def test_sweep_runs_combo_grid(tmp_path: Path) -> None:
    from orchestration.core.profiling.sweep import run_sweep

    lp_file = tmp_path / "tiny.lp"
    lp_file.write_text(
        "Minimize\n obj: x\nSubject To\n c: x >= 1\nEnd\n",
        encoding="utf-8",
    )
    out = tmp_path / "sweep.json"
    run_sweep(
        lp_file=str(lp_file),
        presolve="on,off",
        threads="1,8",
        timeout=30,
        out=out,
    )
    data = json.loads(out.read_text())
    assert len(data["runs"]) == 4  # 2 presolve × 2 threads
    for run in data["runs"]:
        assert "params" in run and "elapsed_s" in run and "status" in run
    # 回归断言：threads 切换不得致 kNotset。HiGHS 进程级全局 scheduler 单例在
    # 首个 combo（threads=1）初始化后，threads=8 报 "global scheduler has already
    # been initialized to use 1 threads" → kNotset、obj=None。实测修复前
    # on/8、off/8 均 kNotset（仅 2/4 有 obj）——本断言（≥3）修复前失败。
    objs = [run["obj"] for run in data["runs"]]
    assert sum(o is not None for o in objs) >= 3
    # tiny.lp: Minimize x, x >= 1 → obj = 1.0，所有 combo 都应 optimal
    optimal = [run for run in data["runs"] if "Optimal" in run["status"]]
    assert len(optimal) >= 1
    for run in optimal:
        assert run["obj"] is not None
        assert run["obj"] == pytest.approx(1.0)


def test_report_generates_markdown(tmp_path: Path) -> None:
    from orchestration.core.profiling.report import render_report

    payload = {
        "scenario": "virtual-small-001",
        "threads": 8,
        "status": "ok",
        "tree": {
            "pipeline.total": {"count": 1, "elapsed_s": 2.5, "children": {
                "pipeline.weather": {"count": 1, "elapsed_s": 1.0, "children": {}},
            }},
            "solve.total": {"count": 1, "elapsed_s": 30.0, "children": {
                "solve.lp.0": {"count": 1, "elapsed_s": 20.0, "children": {}},
                "solve.lp.1": {"count": 1, "elapsed_s": 10.0, "children": {}},
            }},
            "mpc.total": {"count": 3, "elapsed_s": 0.42, "children": {}},
            # runner 写的 mpc.p50/p95 是扁平 dict（非标准计时节点形状），
            # 报告必须跳过，不得渲染成 0.00s / count=0 污染耗时表与 TOP5
            "mpc.p50": {"mpc.total": 0.42, "mpc.step_lp": 0.38},
        },
    }
    md = render_report(payload)
    assert "# Profiling" in md
    assert "virtual-small-001" in md
    assert "pipeline.total" in md
    assert "solve.lp.0" in md
    assert "最慢" in md
    # (a) 非计时节点 mpc.p50（扁平 dict）被跳过，不渲染成 0.00s 行
    assert "mpc.p50" not in md
    # (b) 真实计时节点 mpc.total 仍渲染（含 count 3）
    assert "| `mpc.total` | 3 |" in md
