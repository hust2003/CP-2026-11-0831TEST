"""orchestration.core.pipeline — 显式决策流程编排测试。"""

from __future__ import annotations

from unittest.mock import AsyncMock

from orchestration.core.pipeline import (
    PipelineStages,
    StageResult,
    run_pipeline,
    stage_closed_loop,
    stage_investment,
    stage_operation,
    stage_pareto,
    stage_sensitivity,
)


def test_stage_investment_ok(tmp_path, monkeypatch) -> None:
    """投资阶段：调 run_full_optimize_pipeline + 落盘 investment_{id}.json。"""
    monkeypatch.setenv("THERMANEXUS_CONFIG_DIR", str(tmp_path))
    called = {}

    def fake_pipeline(scenario_id, scenario_path):
        called["sid"] = scenario_id
        return {"status": "ok", "objective": 100.0}

    monkeypatch.setattr(
        "orchestration.core.pipeline.run_full_optimize_pipeline", fake_pipeline
    )
    (tmp_path / "scenario.json").write_text("{}", encoding="utf-8")

    result = stage_investment("s1", scenario_path=tmp_path / "scenario.json")
    assert called["sid"] == "s1"
    assert result.status == "ok"
    # _derived_dir("s1") = {env}/s1 → 产物在 tmp_path/s1/results/（与
    # test_backends_thermasim 同约定：THERMANEXUS_CONFIG_DIR=场景根）
    assert (tmp_path / "s1" / "results" / "investment_s1.json").is_file()


def test_stage_investment_infeasible(tmp_path, monkeypatch) -> None:
    """投资阶段无解 → status=infeasible，走诊断。"""
    monkeypatch.setattr(
        "orchestration.core.pipeline.run_full_optimize_pipeline",
        lambda sid, scenario_path: {"status": "infeasible", "conflict_hints": ["budget"]},
    )
    (tmp_path / "scenario.json").write_text("{}", encoding="utf-8")

    result = stage_investment("s1", scenario_path=tmp_path / "scenario.json")
    assert result.status == "infeasible"
    assert result.message  # 诊断建议非空
    # fallback 路径：diagnosis 缺失时以 conflict_hints 重新诊断，
    # budget hint 应映射为投资预算约束建议（而非通用降级建议）
    assert "投资预算约束" in result.message


def test_stage_investment_infeasible_passthrough_diagnosis(tmp_path, monkeypatch) -> None:
    """投资阶段无解 → 优先透传 planning 针对性诊断（T12 diagnosis），非 fallback。"""
    monkeypatch.setattr(
        "orchestration.core.pipeline.run_full_optimize_pipeline",
        lambda sid, scenario_path: {
            "status": "infeasible",
            "diagnosis": {
                "status": "infeasible",
                "conflict": "热源容量约束",
                "suggestion": "建议引入更多热源候选",
                "detail": None,
            },
        },
    )
    (tmp_path / "scenario.json").write_text("{}", encoding="utf-8")

    result = stage_investment("s1", scenario_path=tmp_path / "scenario.json")
    assert result.status == "infeasible"
    assert result.message
    # 透传 planning 已算好的 conflict/suggestion（通用降级建议不含这些文案）
    assert "热源容量约束" in result.message
    assert "建议引入更多热源候选" in result.message


def test_run_pipeline_stage_order_and_skip(monkeypatch) -> None:
    """默认阶段序列：investment→operation→materialize；closed_loop/sensitivity 关闭时 skipped。"""
    calls: list[str] = []

    def make_fake_stage(n: str):
        # 工厂闭包：参数 n 每次调用独立绑定，避免循环变量晚绑定
        # （*args 吸收 run_pipeline 传入的 positional 路径参数）
        def fake_stage(sid, *args, **kw):
            calls.append(n)
            return StageResult(n, "ok")

        return fake_stage

    for name in ("investment", "operation", "materialize"):
        monkeypatch.setattr(
            f"orchestration.core.pipeline.stage_{name}", make_fake_stage(name)
        )
    run = run_pipeline("s1", PipelineStages(closed_loop=False, sensitivity=False))
    assert run.status == "done"
    assert calls == ["investment", "operation", "materialize"]
    assert run.stages["closed_loop"].status == "skipped"
    assert run.stages["sensitivity"].status == "skipped"


def test_run_pipeline_fails_fast_on_infeasible(monkeypatch) -> None:
    """任一阶段 infeasible → 整体 failed 中止，不再执行后续阶段。"""
    calls: list[str] = []

    def fake_investment(sid, *args, **kw):
        calls.append("investment")
        return StageResult("investment", "infeasible", message="诊断建议")

    def fake_operation(sid, *args, **kw):
        calls.append("operation")
        return StageResult("operation", "ok")

    monkeypatch.setattr(
        "orchestration.core.pipeline.stage_investment", fake_investment
    )
    monkeypatch.setattr(
        "orchestration.core.pipeline.stage_operation", fake_operation
    )
    run = run_pipeline("s1", PipelineStages())
    assert run.status == "failed"
    assert calls == ["investment"]
    assert run.error and "investment" in run.error


# ---------------------------------------------------------------------------
# T16：stage_operation / stage_closed_loop / stage_sensitivity / stage_pareto
# ---------------------------------------------------------------------------


def test_stage_operation_ok(tmp_path, monkeypatch) -> None:
    """运行阶段：调 run_operation_pipeline + 落盘 operation_{id}.json。"""
    monkeypatch.setenv("THERMANEXUS_CONFIG_DIR", str(tmp_path))
    called: list[str] = []

    def fake_operation(sid: str) -> dict[str, object]:
        called.append(sid)
        return {"status": "ok", "objective": 200.0}

    monkeypatch.setattr(
        "orchestration.core.planning.run_operation_pipeline", fake_operation
    )

    result = stage_operation("s1")
    assert called == ["s1"]
    assert result.status == "ok"
    assert (tmp_path / "s1" / "results" / "operation_s1.json").is_file()


def test_stage_operation_infeasible(tmp_path, monkeypatch) -> None:
    """运行阶段无解 → status=infeasible，优先透传 planning diagnosis。"""
    monkeypatch.setattr(
        "orchestration.core.planning.run_operation_pipeline",
        lambda sid: {
            "status": "infeasible",
            "diagnosis": {
                "status": "infeasible",
                "conflict": "[operation] 峰值负荷约束",
                "suggestion": "建议降低设计热指标或增加热源总容量",
                "detail": None,
            },
        },
    )

    result = stage_operation("s1")
    assert result.status == "infeasible"
    assert result.message
    # 透传 planning 针对性诊断（同 stage_investment 模式）
    assert "峰值负荷约束" in result.message
    assert "建议降低设计热指标" in result.message


def test_stage_operation_infeasible_fallback(tmp_path, monkeypatch) -> None:
    """运行阶段无解且无 diagnosis → conflict_hints fallback 诊断。"""
    monkeypatch.setattr(
        "orchestration.core.planning.run_operation_pipeline",
        lambda sid: {"status": "infeasible", "conflict_hints": ["pipe_flow"]},
    )

    result = stage_operation("s1")
    assert result.status == "infeasible"
    assert result.message
    assert "管网输送能力约束" in result.message


def test_stage_closed_loop_ok(tmp_path, monkeypatch) -> None:
    """闭环阶段：调 run_mpc_closed_loop_pipeline（异步）+ 落盘 closed_loop_{id}.json。"""
    monkeypatch.setenv("THERMANEXUS_CONFIG_DIR", str(tmp_path))
    called: list[str] = []
    fake = AsyncMock(return_value={"scenario_id": "s1", "mode": "lp"})
    monkeypatch.setattr(
        "orchestration.core.planning.run_mpc_closed_loop_pipeline",
        _record_call(fake, called),
    )

    result = stage_closed_loop("s1", n_steps=24)
    assert called == ["s1"]
    assert result.status == "ok"
    assert (tmp_path / "s1" / "results" / "closed_loop_s1.json").is_file()


def test_stage_closed_loop_failed(tmp_path, monkeypatch) -> None:
    """闭环失败（如投资 LP 无解 RuntimeError）→ failed 带消息。"""
    fake = AsyncMock(side_effect=RuntimeError("投资 LP 无解"))
    monkeypatch.setattr(
        "orchestration.core.planning.run_mpc_closed_loop_pipeline",
        _record_call(fake, []),
    )

    result = stage_closed_loop("s1", n_steps=24)
    assert result.status == "failed"
    assert "投资 LP 无解" in (result.message or "")


def test_stage_sensitivity_ok(tmp_path, monkeypatch) -> None:
    """敏感性阶段：调 run_sensitivity_sweep（默认贴现率 ±2pp）+ 落盘。"""
    monkeypatch.setenv("THERMANEXUS_CONFIG_DIR", str(tmp_path))
    captured: dict[str, object] = {}

    def fake_sweep(
        sid: str, param_path: str, values: list[float]
    ) -> dict[str, object]:
        captured.update(sid=sid, param=param_path, values=values)
        return {"param": param_path, "values": values, "results": []}

    monkeypatch.setattr(
        "orchestration.core.planning.run_sensitivity_sweep", fake_sweep
    )

    result = stage_sensitivity("s1")
    assert result.status == "ok"
    assert captured["param"] == "economic.discount_rate"
    assert captured["values"] == [0.03, 0.05, 0.07]
    assert (tmp_path / "s1" / "results" / "sensitivity_s1.json").is_file()


def test_stage_pareto_ok(tmp_path, monkeypatch) -> None:
    """Pareto 阶段：调 run_pareto_pipeline + 落盘 pareto_{id}.json。"""
    monkeypatch.setenv("THERMANEXUS_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(
        "orchestration.core.planning.run_pareto_pipeline",
        lambda sid, n_points: {"scenario_id": sid, "points": [], "n_filtered": 0},
    )

    result = stage_pareto("s1", n_points=5)
    assert result.status == "ok"
    assert (tmp_path / "s1" / "results" / "pareto_s1.json").is_file()


def test_run_pipeline_closed_loop_enabled_artifacts(monkeypatch) -> None:
    """开关测试：closed_loop=True 时执行闭环阶段，产物路径挂在 artifacts。"""
    calls: list[str] = []
    for name in ("investment", "operation", "materialize"):
        monkeypatch.setattr(
            f"orchestration.core.pipeline.stage_{name}",
            _make_fake_stage(name, calls),
        )

    def fake_closed_loop(sid, n_steps, mode="lp"):
        calls.append("closed_loop")
        return StageResult(
            "closed_loop",
            "ok",
            artifacts={"closed_loop": f"/tmp/closed_loop_{sid}.json"},
        )

    monkeypatch.setattr(
        "orchestration.core.pipeline.stage_closed_loop", fake_closed_loop
    )
    run = run_pipeline("s1", PipelineStages(closed_loop=True), n_steps=24)
    assert run.status == "done"
    assert calls == ["investment", "operation", "materialize", "closed_loop"]
    assert run.stages["closed_loop"].status == "ok"
    assert "closed_loop" in run.stages["closed_loop"].artifacts
    assert run.stages["closed_loop"].artifacts["closed_loop"] == "/tmp/closed_loop_s1.json"


def test_run_pipeline_all_stages_done(monkeypatch) -> None:
    """全链路：六个阶段全开（mock 全部）→ done，产物路径齐全。"""
    calls: list[str] = []
    for name in ("investment", "operation", "materialize"):
        monkeypatch.setattr(
            f"orchestration.core.pipeline.stage_{name}",
            _make_fake_stage(name, calls),
        )
    monkeypatch.setattr(
        "orchestration.core.pipeline.stage_closed_loop",
        _make_fake_stage("closed_loop", calls),
    )
    monkeypatch.setattr(
        "orchestration.core.pipeline.stage_sensitivity",
        _make_fake_stage("sensitivity", calls),
    )
    monkeypatch.setattr(
        "orchestration.core.pipeline.stage_pareto",
        _make_fake_stage("pareto", calls),
    )

    run = run_pipeline(
        "s1",
        PipelineStages(closed_loop=True, sensitivity=True, pareto=True),
        n_steps=24,
    )
    assert run.status == "done"
    assert calls == [
        "investment", "operation", "materialize", "closed_loop", "sensitivity", "pareto",
    ]
    for name in calls:
        assert run.stages[name].status == "ok"


def _make_fake_stage(n: str, calls: list[str]):
    """工厂闭包：记录调用顺序 + 返回 ok 的 StageResult（*args 吸收路径参数）。"""
    def fake_stage(sid, *args, **kw):
        calls.append(n)
        return StageResult(n, "ok", artifacts={n: f"/tmp/{n}_{sid}.json"})

    return fake_stage


def _record_call(fake, calls: list[str]):
    """包装 AsyncMock——记录首个实参（scenario_id）后原样调用。"""
    async def wrapped(scenario_id, *args, **kw):
        calls.append(scenario_id)
        return await fake(scenario_id, *args, **kw)

    return wrapped
