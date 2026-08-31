"""orchestration.api.routes.pipeline — SSE stream 端点（/pipeline/stream/{run_id}）测试。

验证 SSE generator 的 lifecycle、未知 run_id 处理、keepalive 心跳、终态帧。
不使用 pytest-asyncio：通过直接消费 ``StreamingResponse.body_iterator`` +
patch ``asyncio.sleep`` 驱动状态转换（确定性、无需真实 LP/等待）。
"""

from __future__ import annotations

import asyncio
import json
from typing import Any
from unittest.mock import patch

from orchestration.api.routes.pipeline import pipeline_stream
from orchestration.core.pipeline import PipelineRun, StageResult, empty_stages


def _parse_sse_frames(text: str) -> list[tuple[str, dict[str, Any]]]:
    """解析 SSE 文本为 (event, data) 列表。

    遇到 ``: comment`` 行（keepalive）时，以 event=": comment" 收录
    （data 为空 dict），便于断言心跳存在。
    """
    frames: list[tuple[str, dict[str, Any]]] = []
    event_type = "message"
    data_lines: list[str] = []
    for line in text.splitlines():
        if line == "":
            # 空行 = 帧结束
            if data_lines:
                frames.append((event_type, json.loads("".join(data_lines))))
            event_type = "message"
            data_lines = []
        elif line.startswith("event:"):
            event_type = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].strip())
        elif line.startswith(":"):
            # SSE 注释（keepalive）——立即作为独立帧收录
            frames.append((line, {}))
    return frames


def _consume_stream(run_id: str) -> str:
    """同步消费 SSE stream：调用端点函数 + 迭代 body_iterator。

    需在 ``_RUNS`` / ``asyncio.sleep`` 已被 patch 的上下文中调用。
    """

    async def _drive() -> str:
        resp = await pipeline_stream(run_id)
        parts: list[str] = []
        async for chunk in resp.body_iterator:
            parts.append(chunk)
        return "".join(parts)

    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(_drive())
    finally:
        loop.close()


def _make_run(
    run_id: str = "r1",
    scenario_id: str = "s1",
    status: str = "running",
    investment_status: str = "pending",
) -> PipelineRun:
    """构造测试用 PipelineRun（investment 阶段状态可定制）。"""
    run = PipelineRun(
        run_id=run_id,
        scenario_id=scenario_id,
        status=status,
        stages=empty_stages(),
    )
    run.stages["investment"] = StageResult("investment", investment_status)
    return run


# ---------------------------------------------------------------------------
# 1. lifecycle：stage_update → run_finished
# ---------------------------------------------------------------------------


def test_sse_stream_lifecycle() -> None:
    """Mock run 状态变化 → SSE 流按顺序产出 stage_update → run_finished。"""
    run = _make_run(status="running", investment_status="running")
    runs = {run.run_id: run}

    call_count = 0

    async def fake_sleep(_delay: float) -> None:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            run.stages["investment"].status = "ok"
        elif call_count == 2:
            run.stages["operation"] = StageResult("operation", "ok")
            run.status = "done"

    with (
        patch("orchestration.api.routes.pipeline._RUNS", runs),
        patch(
            "orchestration.api.routes.pipeline.asyncio.sleep", side_effect=fake_sleep
        ),
    ):
        text = _consume_stream(run.run_id)

    assert "text/event-stream" in _content_type(run.run_id)
    frames = _parse_sse_frames(text)
    event_types = [f[0] for f in frames]

    # 首帧是 stage_update（初始状态变化），末帧是 run_finished
    assert event_types[0] == "stage_update"
    assert event_types[-1] == "run_finished"
    # 终态帧包含完整 stages 状态
    final_payload = frames[-1][1]
    assert final_payload["status"] == "done"
    assert final_payload["run_id"] == run.run_id
    assert "investment" in final_payload["stages"]
    assert final_payload["stages"]["investment"]["status"] == "ok"
    assert final_payload["stages"]["operation"]["status"] == "ok"


# ---------------------------------------------------------------------------
# 2. 未知 run_id → error 事件后结束
# ---------------------------------------------------------------------------


def test_sse_stream_unknown_run() -> None:
    """未知 run_id → error 事件后结束。"""
    with patch("orchestration.api.routes.pipeline._RUNS", {}):
        text = _consume_stream("nonexistent-run")

    frames = _parse_sse_frames(text)
    assert len(frames) == 1
    event, payload = frames[0]
    assert event == "error"
    assert "Unknown run_id" in payload["message"]


# ---------------------------------------------------------------------------
# 3. keepalive：15s 无变化时产出心跳
# ---------------------------------------------------------------------------


def test_sse_stream_keepalive() -> None:
    """15s 无变化 → 产出 keepalive 注释帧。"""
    run = _make_run(status="running")
    runs = {run.run_id: run}

    call_count = 0

    async def fake_sleep(_delay: float) -> None:
        nonlocal call_count
        call_count += 1
        # 第 16 次 sleep 前已产出 keepalive；此时设置终态结束流
        if call_count == 16:
            run.status = "done"

    with (
        patch("orchestration.api.routes.pipeline._RUNS", runs),
        patch(
            "orchestration.api.routes.pipeline.asyncio.sleep", side_effect=fake_sleep
        ),
    ):
        text = _consume_stream(run.run_id)

    frames = _parse_sse_frames(text)
    # 存在 keepalive 注释帧
    assert any(event.startswith(": keepalive") for event, _ in frames)
    # 流最终正常终止于 run_finished
    assert frames[-1][0] == "run_finished"


# ---------------------------------------------------------------------------
# 4. 终态帧包含完整 stages 状态
# ---------------------------------------------------------------------------


def test_sse_stream_final_state_included() -> None:
    """终态帧（run_finished）包含完整 stages 状态（含 message）。"""
    run = _make_run(status="running", investment_status="running")
    runs = {run.run_id: run}

    async def fake_sleep(_delay: float) -> None:
        run.stages["investment"].status = "ok"
        run.stages["operation"] = StageResult(
            "operation", "failed", message="LP infeasible"
        )
        run.status = "failed"
        run.error = "operation: LP infeasible"

    with (
        patch("orchestration.api.routes.pipeline._RUNS", runs),
        patch(
            "orchestration.api.routes.pipeline.asyncio.sleep", side_effect=fake_sleep
        ),
    ):
        text = _consume_stream(run.run_id)

    frames = _parse_sse_frames(text)
    assert frames[-1][0] == "run_finished"
    payload = frames[-1][1]
    assert payload["status"] == "failed"
    assert payload["error"] == "operation: LP infeasible"
    # 每阶段 status + message 齐全
    assert payload["stages"]["investment"]["status"] == "ok"
    assert payload["stages"]["operation"]["status"] == "failed"
    assert payload["stages"]["operation"]["message"] == "LP infeasible"


def _content_type(run_id: str) -> str:
    """辅助：调用端点函数获取响应头中的 content-type。"""

    async def _probe() -> str:
        resp = await pipeline_stream(run_id)
        return str(resp.headers.get("content-type", ""))

    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(_probe())
    finally:
        loop.close()
