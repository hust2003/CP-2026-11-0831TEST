"""orchestration.core.resource_pool — LP 求解并发控制 + 任务队列。

资源管理两层：

1. **LP 求解信号量**（``LP_SOLVE_SEMAPHORE``）：模块级 ``threading.Semaphore``，
   控制同时进行的 LP 求解数量。默认 ``max(1, cpu_count // 4)``——留核心给
   OS/其他进程；可在 ``run_pipeline`` 中覆盖。``_execute_stage`` 在执行
   调用 LP 求解的阶段（investment / operation / sensitivity / pareto）前
   acquire，完成后 finally release。
2. **任务队列**（``_task_queue``）：轻量进程内 ``PriorityQueue``，可选增强。
   ``run_pipeline`` 可直接调用（绕过队列），也可经队列调度。队列消费者是
   一个 daemon 后台线程（首次 ``enqueue_task`` 时懒启动），循环 dequeue →
   run_pipeline。

纯 stdlib（threading + queue），零外部依赖。
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field
from queue import PriorityQueue
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# LP 求解信号量
# ---------------------------------------------------------------------------

# 默认同时进行的 LP 求解数：max(1, cpu_count // 4)。
# 模块级——全进程共享；测试可通过 monkeypatch 覆盖。
LP_SOLVE_MAX: int = max(1, (os.cpu_count() or 4) // 4)
LP_SOLVE_SEMAPHORE = threading.Semaphore(LP_SOLVE_MAX)

# 涉及 LP 求解的阶段名（这些阶段执行前 acquire 信号量）。
LP_SOLVE_STAGES: frozenset[str] = frozenset(
    {"investment", "operation", "sensitivity", "pareto"}
)

# acquire 默认超时（秒）：5min 等待槽位；超时 → 阶段 failed。
LP_SOLVE_ACQUIRE_TIMEOUT: float = 300.0


def acquire_lp_solve(timeout: float = LP_SOLVE_ACQUIRE_TIMEOUT) -> bool:
    """获取 LP 求解槽位。

    超时（默认 300s = 5min 等待）→ 返回 False（调用方应标记阶段 failed）。
    """
    return LP_SOLVE_SEMAPHORE.acquire(timeout=timeout)


def release_lp_solve() -> None:
    """释放 LP 求解槽位。"""
    LP_SOLVE_SEMAPHORE.release()


def lp_slots_max() -> int:
    """信号量最大槽位数（用于 ``GET /pipeline/queue`` 状态端点）。"""
    # Semaphore 不暴露内部计数；我们维护一个镜像值（模块加载时固化）。
    return LP_SOLVE_MAX


def lp_slots_available() -> int:
    """当前可用 LP 槽位估计值（近似——仅用于状态展示，不用于同步控制）。

    ``threading.Semaphore`` 不暴露内部计数，这里通过 ``_value`` 获取
    （CPython 实现细节，非公开 API，但广泛依赖）；失败时回退到 ``max``。
    Python 3.14 中 ``_value`` 是 int 属性（早期版本是 callable）。
    """
    try:
        raw = LP_SOLVE_SEMAPHORE._value
        val: int = raw() if callable(raw) else raw
        return val
    except AttributeError:
        return LP_SOLVE_MAX


# ---------------------------------------------------------------------------
# 任务队列（可选增强）
# ---------------------------------------------------------------------------


# 优先级常量
PRIORITY_INTERACTIVE = 1  # 前端用户触发
PRIORITY_BACKGROUND = 2  # 后台实验/batch


@dataclass(order=True)
class QueuedTask:
    """队列中的任务。priority 越小越优先（交互式 < 后台）。

    ``PriorityQueue`` 按 ``__lt__`` 排序：先比 priority，再比 created_at
    （同优先级 FIFO）。``run_id`` / ``scenario_id`` / ``stages`` /
    ``params`` 不参与排序（``compare=False``）。
    """

    priority: int
    created_at: float
    run_id: str = field(compare=False)
    scenario_id: str = field(compare=False)
    stages: Any = field(compare=False)  # PipelineStages
    params: dict[str, Any] = field(compare=False, default_factory=dict)


_task_queue: PriorityQueue[QueuedTask] = PriorityQueue()
_queue_event = threading.Event()  # 有新任务时唤醒消费者
_queue_lock = threading.Lock()
_queue_worker_thread: threading.Thread | None = None


def enqueue_task(
    run_id: str,
    scenario_id: str,
    stages: Any,
    params: dict[str, Any],
    *,
    priority: int = PRIORITY_INTERACTIVE,
) -> None:
    """将任务加入队列。

    首次调用时懒启动 daemon 后台线程 ``_queue_worker``（循环 dequeue →
    run_pipeline）。
    """
    task = QueuedTask(
        priority=priority,
        created_at=time.monotonic(),
        run_id=run_id,
        scenario_id=scenario_id,
        stages=stages,
        params=params,
    )
    _task_queue.put(task)
    _queue_event.set()  # 唤醒消费者
    _ensure_queue_worker()
    logger.info(
        "task enqueued",
        extra={"run_id": run_id, "scenario_id": scenario_id, "priority": priority},
    )


def dequeue_task(timeout: float = 1.0) -> QueuedTask | None:
    """取下一个任务。队列空 → block ``timeout`` 秒 → None。"""
    try:
        return _task_queue.get(timeout=timeout)
    except Exception:  # noqa: BLE001 —— queue.Empty 或中断
        return None


def queue_size() -> int:
    """当前队列长度。"""
    return _task_queue.qsize()


def pending_runs() -> list[str]:
    """返回队列中 run_id 列表（按优先级排序的副本）。

    注意：``PriorityQueue`` 内部是 heap，直接遍历不保证顺序；这里取出
    副本排序后放回（代价 O(n log n)，队列通常很小）。
    """
    with _queue_lock:
        items: list[QueuedTask] = []
        while not _task_queue.empty():
            items.append(_task_queue.get())
        items.sort()  # 按 (priority, created_at) 排序
        for it in items:
            _task_queue.put(it)
        return [it.run_id for it in items]


def _ensure_queue_worker() -> None:
    """懒启动 daemon 消费者线程（幂等：已启动则不重复创建）。"""
    global _queue_worker_thread
    with _queue_lock:
        if _queue_worker_thread is not None and _queue_worker_thread.is_alive():
            return
        _queue_worker_thread = threading.Thread(
            target=_queue_worker,
            name="queue-worker",
            daemon=True,
        )
        _queue_worker_thread.start()


def _queue_worker() -> None:
    """消费者主循环：dequeue → run_pipeline。

    daemon 线程——不阻止进程退出。队列空时 block 2s 后重试。
    """
    from orchestration.core.pipeline import run_pipeline

    logger.info("queue worker started")
    while True:
        task = dequeue_task(timeout=2.0)
        if task is None:
            continue
        logger.info(
            "queue worker dispatching task",
            extra={"run_id": task.run_id, "scenario_id": task.scenario_id},
        )
        try:
            run_pipeline(task.scenario_id, task.stages, **task.params)
        except Exception as exc:  # noqa: BLE001 —— 消费者不因单任务失败退出
            logger.warning(
                "queue worker task failed",
                extra={"run_id": task.run_id, "error": str(exc)},
            )
