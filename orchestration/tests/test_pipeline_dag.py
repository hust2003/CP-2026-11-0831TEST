"""orchestration.core.pipeline — DAG 引擎（run_dag / Stage / RunContext）调度行为测试。

每个测试构造一个迷你 DAG（mock stage fn，不跑真实 LP/求解器），
验证 run_dag 的拓扑序、并行、condition、retry、optional、产物传递等语义。
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from orchestration.core.pipeline import (
    PipelineRun,
    PipelineStages,
    RunContext,
    Stage,
    StageContext,
    StageResult,
    run_dag,
    run_pipeline,
)

# ---------------------------------------------------------------------------
# 共享 helper
# ---------------------------------------------------------------------------


def _make_run(scenario_id: str = "s1") -> RunContext:
    """构造最小 RunContext（路径用 /tmp 占位，不实际落盘）。"""
    return RunContext(
        scenario_id=scenario_id,
        scenario_path=Path("/tmp/scenario.json"),
        derived_dir=Path("/tmp"),
    )


def _ok_fn(
    name: str, artifacts: dict[str, Any] | None = None,
) -> Callable[[StageContext], StageResult]:
    """返回一个总是成功的 stage fn（可选挂 artifacts）。"""

    def fn(ctx: StageContext) -> StageResult:
        return StageResult(name, "ok", artifacts=artifacts or {name: f"{name}_out"})

    return fn


# ---------------------------------------------------------------------------
# 1. 拓扑序
# ---------------------------------------------------------------------------


def test_topological_order() -> None:
    """A 无依赖，B/C depends_on A → A 在 B、C 之前执行。"""
    order: list[str] = []
    lock = threading.Lock()

    def timed_fn(
        name: str, deps: tuple[str, ...] = (),
    ) -> Callable[[StageContext], StageResult]:
        def fn(ctx: StageContext) -> StageResult:
            with lock:
                order.append(name)
            return StageResult(name, "ok")

        return fn

    stages = [
        Stage("A", timed_fn("A")),
        Stage("B", timed_fn("B", ("A",)), depends_on=("A",)),
        Stage("C", timed_fn("C", ("A",)), depends_on=("A",)),
    ]
    run = _make_run()
    result = run_dag(stages, run)

    assert result.status == "done"
    assert order[0] == "A"
    assert set(order[1:]) == {"B", "C"}
    for name in ("A", "B", "C"):
        assert result.stages[name].status == "ok"


# ---------------------------------------------------------------------------
# 2. 独立阶段并行
# ---------------------------------------------------------------------------


def test_parallel_independent_stages() -> None:
    """A/B/C 都无依赖 → 真正并发执行（Barrier 同步验证）。

    若阶段串行执行，第一个任务会在 barrier 上永远等待（超时 →
    BrokenBarrierError → 阶段 failed）；status == "done" 即证明并行。
    """
    barrier = threading.Barrier(3, timeout=5)
    reached: list[str] = []
    lock = threading.Lock()

    def make_fn(name: str) -> Callable[[StageContext], StageResult]:
        def fn(ctx: StageContext) -> StageResult:
            barrier.wait()  # 三者都到齐才继续
            with lock:
                reached.append(name)
            return StageResult(name, "ok")

        return fn

    stages = [
        Stage("A", make_fn("A")),
        Stage("B", make_fn("B")),
        Stage("C", make_fn("C")),
    ]
    run = _make_run()
    result = run_dag(stages, run)

    assert result.status == "done", "阶段未并发执行（barrier 超时 → 阶段失败）"
    assert set(reached) == {"A", "B", "C"}


# ---------------------------------------------------------------------------
# 3. condition=False → skipped
# ---------------------------------------------------------------------------


def test_condition_skips_stage() -> None:
    """stage B 的 condition 返回 False → B skipped，下游 C 仍执行。"""
    stages = [
        Stage("A", _ok_fn("A")),
        Stage("B", _ok_fn("B"), condition=lambda run: False),
        Stage("C", _ok_fn("C"), depends_on=("B",)),
    ]
    run = _make_run()
    result = run_dag(stages, run)

    assert result.status == "done"
    assert result.stages["B"].status == "skipped"
    assert result.stages["A"].status == "ok"
    assert result.stages["C"].status == "ok"  # skipped 仍释放下游入度


# ---------------------------------------------------------------------------
# 4. retry=N，第 N+1 次成功
# ---------------------------------------------------------------------------


def test_retry_recover() -> None:
    """stage fn 前 2 次抛异常，第 3 次成功；retry=2 → 最终 ok。"""
    counter = {"n": 0}
    lock = threading.Lock()

    def flaky_fn(ctx: StageContext) -> StageResult:
        with lock:
            counter["n"] += 1
            n = counter["n"]
        if n <= 2:
            raise RuntimeError(f"第 {n} 次失败")
        return StageResult("A", "ok")

    stages = [Stage("A", flaky_fn, retry=2)]
    run = _make_run()
    result = run_dag(stages, run)

    assert result.status == "done"
    assert result.stages["A"].status == "ok"
    assert counter["n"] == 3  # 2 次失败 + 1 次成功


# ---------------------------------------------------------------------------
# 5. retry 耗尽 → failed + abort
# ---------------------------------------------------------------------------


def test_retry_exhausted() -> None:
    """stage fn 永远抛异常，retry=1 → 最终 failed，整体 abort。"""

    def always_fail(ctx: StageContext) -> StageResult:
        raise RuntimeError("boom")

    stages = [
        Stage("A", _ok_fn("A")),
        Stage("B", always_fail, retry=1),
        Stage("C", _ok_fn("C")),  # 不应执行（B 失败中止）
    ]
    run = _make_run()
    result = run_dag(stages, run)

    assert result.status == "failed"
    assert result.stages["B"].status == "failed"
    assert result.error and "B" in result.error
    assert "boom" in (result.stages["B"].message or "")


# ---------------------------------------------------------------------------
# 6. optional=True 失败不中止
# ---------------------------------------------------------------------------


def test_optional_failure_continues() -> None:
    """stage B optional=True 且失败 → B.failed，但 A、C 仍执行，整体非 failed。"""

    def fail_fn(ctx: StageContext) -> StageResult:
        raise RuntimeError("optional fail")

    stages = [
        Stage("A", _ok_fn("A")),
        Stage("B", fail_fn, optional=True),
        Stage("C", _ok_fn("C")),
    ]
    run = _make_run()
    result = run_dag(stages, run)

    assert result.status == "done"
    assert result.stages["B"].status == "failed"
    assert result.stages["A"].status == "ok"
    assert result.stages["C"].status == "ok"


# ---------------------------------------------------------------------------
# 7. 必要失败中止整体
# ---------------------------------------------------------------------------


def test_required_failure_aborts() -> None:
    """stage B 失败（非 optional）→ 整体 failed，error 含 B 名。"""

    def fail_fn(ctx: StageContext) -> StageResult:
        raise RuntimeError("fatal")

    stages = [
        Stage("A", _ok_fn("A")),
        Stage("B", fail_fn),
        Stage("C", _ok_fn("C")),  # 不应执行
    ]
    run = _make_run()
    result = run_dag(stages, run)

    assert result.status == "failed"
    assert result.stages["B"].status == "failed"
    assert result.error and "B" in result.error
    # C 未执行（pending 或 running，但绝不是 ok）
    assert result.stages["C"].status != "ok"


# ---------------------------------------------------------------------------
# 8. 产物传递
# ---------------------------------------------------------------------------


def test_artifact_passing() -> None:
    """stage A 写入 artifacts；stage B 通过 ctx.artifact("A") 读取。"""
    received: dict[str, Any] = {}

    def producer(ctx: StageContext) -> StageResult:
        return StageResult("A", "ok", artifacts={"result_a": "value_from_A"})

    def consumer(ctx: StageContext) -> StageResult:
        a_result = ctx.artifact("A")
        received["A"] = a_result
        return StageResult("B", "ok")

    stages = [
        Stage("A", producer),
        Stage("B", consumer, depends_on=("A",)),
    ]
    run = _make_run()
    result = run_dag(stages, run)

    assert result.status == "done"
    # run.artifacts["A"] = StageResult.artifacts = {"result_a": "value_from_A"}
    assert received["A"] == {"result_a": "value_from_A"}


# ---------------------------------------------------------------------------
# 9. 外部依赖视为已满足
# ---------------------------------------------------------------------------


def test_external_deps_always_satisfied() -> None:
    """stage B depends_on=("nonexistent_X",) → X 不在 DAG 中，B 正常执行。"""
    stages = [
        Stage("B", _ok_fn("B"), depends_on=("nonexistent_X",)),
    ]
    run = _make_run()
    result = run_dag(stages, run)

    assert result.status == "done"
    assert result.stages["B"].status == "ok"


# ---------------------------------------------------------------------------
# 10. run_pipeline 向后兼容
# ---------------------------------------------------------------------------


def test_run_pipeline_backward_compat(monkeypatch: pytest.MonkeyPatch) -> None:
    """构造真实 PipelineStages，mock stage_* 函数，验证 run_pipeline 仍返回 PipelineRun。"""
    calls: list[str] = []

    def make_fake(name: str) -> Callable[..., StageResult]:
        def fake(sid: str, *args: Any, **kw: Any) -> StageResult:
            calls.append(name)
            return StageResult(name, "ok", artifacts={name: f"/tmp/{name}.json"})

        return fake

    for name in ("investment", "operation", "materialize"):
        monkeypatch.setattr(
            f"orchestration.core.pipeline.stage_{name}", make_fake(name)
        )

    run = run_pipeline("s1", PipelineStages(closed_loop=False, sensitivity=False))

    assert isinstance(run, PipelineRun)
    assert run.status == "done"
    assert run.scenario_id == "s1"
    assert calls == ["investment", "operation", "materialize"]
    for name in calls:
        assert run.stages[name].status == "ok"
    # 关闭的可选阶段显示 skipped
    assert run.stages["closed_loop"].status == "skipped"
    assert run.stages["sensitivity"].status == "skipped"


# ---------------------------------------------------------------------------
# 11. 空 DAG
# ---------------------------------------------------------------------------


def test_empty_dag() -> None:
    """空 DAG → PipelineRun status "done"，无阶段。"""
    run = _make_run()
    result = run_dag([], run)

    assert isinstance(result, PipelineRun)
    assert result.status == "done"
    # STAGE_ORDER 阶段全部 skipped（不在 DAG 中）
    assert all(r.status == "skipped" for r in result.stages.values())


# ---------------------------------------------------------------------------
# 12. 单阶段 DAG
# ---------------------------------------------------------------------------


def test_single_stage() -> None:
    """单阶段 DAG → 正常执行返回。"""
    stages = [Stage("only", _ok_fn("only"))]
    run = _make_run()
    result = run_dag(stages, run)

    assert result.status == "done"
    assert result.stages["only"].status == "ok"
    assert run.artifacts["only"] == {"only": "only_out"}
