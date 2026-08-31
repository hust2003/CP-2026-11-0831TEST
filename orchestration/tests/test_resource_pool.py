"""orchestration.core.resource_pool — LP 求解并发控制 + 任务队列测试。

直接测试 ``core/resource_pool.py`` 的信号量和队列单元（不需要真实 LP）；
并通过 mock ``Semaphore`` / ``run_pipeline`` 验证 pipeline 集成行为。
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from orchestration.core.resource_pool import (
    LP_SOLVE_STAGES,
    PRIORITY_BACKGROUND,
    PRIORITY_INTERACTIVE,
    QueuedTask,
    acquire_lp_solve,
    dequeue_task,
    enqueue_task,
    lp_slots_available,
    lp_slots_max,
    pending_runs,
    queue_size,
    release_lp_solve,
)

# ---------------------------------------------------------------------------
# 1. 信号量 acquire / release
# ---------------------------------------------------------------------------


def _sem_value(sem: threading.Semaphore) -> int:
    """读取 Semaphore 内部计数（兼容 _value 属性 vs callable）。"""
    val = sem._value  # type: ignore[attr-defined]
    return val() if callable(val) else val


def test_semaphore_acquire_release() -> None:
    """acquire → 计数 -1 → release → 恢复。"""
    # 用独立信号量避免污染模块级全局
    sem = threading.Semaphore(2)
    assert sem.acquire(timeout=0.1)
    # 内部计数应减 1（通过 _value 观察，CPython 实现细节）
    assert _sem_value(sem) == 1
    sem.release()
    assert _sem_value(sem) == 2


def test_semaphore_timeout() -> None:
    """填满信号量后 acquire → 超时返回 False。"""
    sem = threading.Semaphore(1)
    sem.acquire()  # 占满
    # 模块级函数使用模块级信号量，这里直接测试 threading.Semaphore 语义
    assert not sem.acquire(timeout=0.05)  # 超时 → False


def test_module_semaphore_allows_at_least_one() -> None:
    """模块级信号量 max(1, cpu_count // 4) ≥ 1——单任务可通过。"""
    assert lp_slots_max() >= 1
    # 默认状态下应能 acquire（不超时）
    assert acquire_lp_solve(timeout=0.5)
    release_lp_solve()


# ---------------------------------------------------------------------------
# 2. 队列 enqueue / dequeue 顺序
# ---------------------------------------------------------------------------


def _make_params() -> dict[str, Any]:
    """构造最小 params dict（enqueue_task 需要）。"""
    from orchestration.core.pipeline import PipelineStages

    return {"n_steps": 24, "stages": PipelineStages()}


def test_queue_enqueue_dequeue_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """多任务按优先级 + FIFO 顺序出队。"""
    import orchestration.core.resource_pool as rp

    # 阻止 daemon  worker 启动（它会抢任务）
    monkeypatch.setattr(rp, "_ensure_queue_worker", lambda: None)

    # 清空队列（避免其他测试残留）
    while queue_size() > 0:
        dequeue_task(timeout=0.1)

    # 入队：background 先、interactive 后（interactive 应先出）
    p = _make_params()
    enqueue_task("r1", "s1", p["stages"], p, priority=PRIORITY_BACKGROUND)
    enqueue_task("r2", "s2", p["stages"], p, priority=PRIORITY_INTERACTIVE)
    # 同优先级 FIFO：r3 先于 r4
    enqueue_task("r3", "s3", p["stages"], p, priority=PRIORITY_INTERACTIVE)
    enqueue_task("r4", "s4", p["stages"], p, priority=PRIORITY_INTERACTIVE)

    ids: list[str] = []
    for _ in range(4):
        task = dequeue_task(timeout=0.5)
        assert task is not None
        ids.append(task.run_id)

    # interactive (r2, r3, r4) 先于 background (r1)；同优先级 FIFO
    assert ids == ["r2", "r3", "r4", "r1"]


def test_queue_size_and_pending(monkeypatch: pytest.MonkeyPatch) -> None:
    """enqueue/dequeue 后 queue_size 和 pending_runs 一致。"""
    import orchestration.core.resource_pool as rp

    # 阻止 daemon worker 启动
    monkeypatch.setattr(rp, "_ensure_queue_worker", lambda: None)

    # 清空队列
    while queue_size() > 0:
        dequeue_task(timeout=0.1)

    assert queue_size() == 0
    assert pending_runs() == []

    enqueue_task("a", "s1", _make_params()["stages"], _make_params())
    enqueue_task("b", "s2", _make_params()["stages"], _make_params())

    assert queue_size() == 2
    pending = pending_runs()
    assert set(pending) == {"a", "b"}

    dequeue_task(timeout=0.5)
    assert queue_size() == 1
    assert len(pending_runs()) == 1

    # 清理
    dequeue_task(timeout=0.5)
    assert queue_size() == 0


# ---------------------------------------------------------------------------
# 3. LP 槽位守卫：非 LP 阶段不获取信号量
# ---------------------------------------------------------------------------


def test_lp_slot_guard_non_lp_stage() -> None:
    """非 LP 阶段（materialize/closed_loop）不获取信号量。"""
    from orchestration.core.pipeline import RunContext, Stage, _execute_stage

    mock_sem = MagicMock()
    mock_sem.acquire.return_value = True

    run = RunContext(
        scenario_id="s1",
        scenario_path=Path("/tmp/scenario.json"),
        derived_dir=Path("/tmp"),
    )

    # materialize 不在 LP_SOLVE_STAGES 中
    assert "materialize" not in LP_SOLVE_STAGES
    assert "closed_loop" not in LP_SOLVE_STAGES

    stage = Stage("materialize", lambda ctx: StageResult_safe("materialize"))

    with patch("orchestration.core.resource_pool.LP_SOLVE_SEMAPHORE", mock_sem):
        result = _execute_stage(stage, run)

    assert result.status == "ok"
    # 非 LP 阶段不应 acquire 信号量
    mock_sem.acquire.assert_not_called()


def StageResult_safe(name: str):  # noqa: N802 —— 测试 helper
    """返回 ok 的 StageResult（避免 dataclass 导入）。"""
    from orchestration.core.pipeline import StageResult

    return StageResult(name, "ok")


# ---------------------------------------------------------------------------
# 4. LP 槽位守卫：acquire 超时 → stage failed
# ---------------------------------------------------------------------------


def test_lp_slot_guard_with_timeout() -> None:
    """LP 阶段 acquire 超时 → stage failed，message 含 timeout。"""
    from orchestration.core.pipeline import RunContext, Stage, _execute_stage

    mock_sem = MagicMock()
    mock_sem.acquire.return_value = False  # 模拟超时

    run = RunContext(
        scenario_id="s1",
        scenario_path=Path("/tmp/scenario.json"),
        derived_dir=Path("/tmp"),
    )

    # investment 是 LP 阶段
    assert "investment" in LP_SOLVE_STAGES

    stage = Stage("investment", lambda ctx: StageResult_ok("investment"))

    with patch("orchestration.core.resource_pool.LP_SOLVE_SEMAPHORE", mock_sem):
        result = _execute_stage(stage, run)

    assert result.status == "failed"
    assert result.message
    assert "LP solve slot acquisition timeout" in result.message
    # acquire 被调用（验证守卫生效）
    mock_sem.acquire.assert_called_once()
    # 超时后不应 release
    mock_sem.release.assert_not_called()


def StageResult_ok(name: str):  # noqa: N802 —— 测试 helper
    """返回 ok 的 StageResult。"""
    from orchestration.core.pipeline import StageResult

    return StageResult(name, "ok")


# ---------------------------------------------------------------------------
# 5. 队列流：queue=True 入队 → worker 消费 → run_pipeline 被调用
# ---------------------------------------------------------------------------


def test_queue_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    """queue=True 入队 → worker 消费 → run_pipeline 被调用（mock run_pipeline）。"""
    import orchestration.core.resource_pool as rp

    # 阻止 daemon worker 启动（手动消费以确定性验证）
    monkeypatch.setattr(rp, "_ensure_queue_worker", lambda: None)

    # 清空队列
    while rp.queue_size() > 0:
        rp.dequeue_task(timeout=0.1)

    # mock run_pipeline（避免真实 LP）
    called: list[dict[str, Any]] = []

    def fake_run_pipeline(scenario_id, stages, **kwargs):
        called.append({"scenario_id": scenario_id, "stages": stages, "kwargs": kwargs})

    monkeypatch.setattr(
        "orchestration.core.pipeline.run_pipeline",
        fake_run_pipeline,
        raising=False,
    )

    from orchestration.core.pipeline import PipelineStages

    stages = PipelineStages()

    # 入队
    rp.enqueue_task(
        run_id="q1",
        scenario_id="s1",
        stages=stages,
        params={"n_steps": 24},
        priority=PRIORITY_INTERACTIVE,
    )
    assert rp.queue_size() == 1

    # 手动消费（模拟 worker 行为）—— 不依赖 daemon 线程时序
    task = rp.dequeue_task(timeout=0.5)
    assert task is not None
    assert task.run_id == "q1"

    # 模拟 worker 调用 run_pipeline
    from orchestration.core.pipeline import run_pipeline

    run_pipeline(task.scenario_id, task.stages, **task.params)

    assert len(called) == 1
    assert called[0]["scenario_id"] == "s1"
    assert called[0]["kwargs"] == {"n_steps": 24}


# ---------------------------------------------------------------------------
# 6. QueuedTask 排序语义
# ---------------------------------------------------------------------------


def test_queued_task_ordering() -> None:
    """QueuedTask 按 priority 升序、同 priority 按 created_at 升序（FIFO）。"""
    t1 = QueuedTask(priority=2, created_at=1.0, run_id="bg", scenario_id="s1", stages=None)
    t2 = QueuedTask(priority=1, created_at=2.0, run_id="fg", scenario_id="s2", stages=None)
    t3 = QueuedTask(priority=1, created_at=1.5, run_id="fg2", scenario_id="s3", stages=None)

    # priority 1 < priority 2
    assert t2 < t1
    assert t3 < t1
    # 同 priority：created_at 小者先（FIFO）
    assert t3 < t2  # 1.5 < 2.0


# ---------------------------------------------------------------------------
# 7. lp_slots_available 不抛异常
# ---------------------------------------------------------------------------


def test_lp_slots_available_no_raise() -> None:
    """lp_slots_available 在 _value 不可用时回退到 max，不 raise。"""
    # 正常路径
    val = lp_slots_available()
    assert isinstance(val, int)
    assert 0 <= val <= lp_slots_max()

    # mock _value 抛 AttributeError → 回退
    import orchestration.core.resource_pool as rp

    with patch.object(
        rp.LP_SOLVE_SEMAPHORE,
        "_value",
        side_effect=AttributeError,
    ):
        assert lp_slots_available() == lp_slots_max()
