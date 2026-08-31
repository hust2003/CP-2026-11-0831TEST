"""orchestration.api.routes.pipeline — 一键决策流程端点。

/pipeline/run 启动 asyncio 后台任务（LP 段 to_thread 由 core 内部处理），
/pipeline/status/{run_id} 轮询每阶段状态与产物路径。

持久化：``_RUNS`` 是内存缓存层——未命中时从磁盘加载（``load_run``）。
后台任务完成后保留最终状态到磁盘，服务重启后可恢复。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse

from orchestration.core.persistence import (
    load_run,
    load_runs,
    save_run,
)
from orchestration.core.pipeline import (
    PipelineRun,
    PipelineStages,
    RunContext,
    empty_stages,
    request_cancel,
    run_dag,
    run_pipeline,
)
from orchestration.core.resource_pool import (
    enqueue_task,
    lp_slots_available,
    lp_slots_max,
    pending_runs,
    queue_size,
)

router = APIRouter()
logger = logging.getLogger(__name__)

# 内存运行记录缓存（进程内；未命中时从磁盘 load_run）
_RUNS: dict[str, PipelineRun] = {}


def _get_run(run_id: str, scenario_id: str | None = None) -> PipelineRun | None:
    """从缓存或磁盘查找运行记录。

    优先查 ``_RUNS`` 缓存；未命中时从磁盘 ``load_run``（需 scenario_id）。
    """
    run = _RUNS.get(run_id)
    if run is not None:
        return run
    if scenario_id is not None:
        return load_run(run_id, scenario_id)
    return None


@router.post("/pipeline/run", status_code=202)
async def pipeline_run(body: dict[str, Any]) -> dict[str, Any]:
    """启动一键决策流程，返回 run_id。

    两种运行模式：

    - ``queue=False``（默认）：直接启动后台任务（现状行为），返回
      ``{"run_id", "status": "running"}``。
    - ``queue=True``：入队，由 daemon 消费者线程调度。返回
      ``{"run_id", "status": "queued", "queue_position": N}``。入队的任务
      仍创建 PipelineRun 并注册到 ``_RUNS``（状态 ``queued``）；消费者
      取出后更新为 ``running``。
    """
    scenario_id = str(body["scenario_id"])
    stages = PipelineStages(**body.get("stages", {}))
    run_id = f"pipe-{uuid.uuid4().hex[:12]}"
    run = PipelineRun(run_id=run_id, scenario_id=scenario_id, stages=empty_stages())
    _RUNS[run_id] = run
    # 初始状态落盘（服务重启后可恢复）
    save_run(run)

    # 运行模式选择
    if body.get("queue", False):
        # 入队模式：消费者线程取出后执行
        run.status = "queued"
        save_run(run)
        enqueue_task(
            run_id=run_id,
            scenario_id=scenario_id,
            stages=stages,
            params={"n_steps": int(body.get("n_steps", 24))},
            priority=int(body.get("priority", 1)),
        )
        return {
            "run_id": run_id,
            "status": "queued",
            "queue_position": queue_size(),
        }

    # 直接启动模式（现状行为）
    async def _execute() -> None:
        result = await asyncio.to_thread(
            run_pipeline, scenario_id, stages, n_steps=int(body.get("n_steps", 24))
        )
        run.status = result.status
        run.stages = result.stages
        run.error = result.error
        # 终态持久化到磁盘（覆盖中间态）
        save_run(run)

    asyncio.create_task(_execute())
    return {"run_id": run_id, "status": "running"}


@router.get("/pipeline/queue")
async def pipeline_queue() -> dict[str, Any]:
    """返回队列状态：队列长度、待处理 run_id 列表、LP 槽位信息。"""
    return {
        "queue_size": queue_size(),
        "pending_runs": pending_runs(),
        "lp_slots": {
            "max": lp_slots_max(),
            "available": lp_slots_available(),
        },
    }


@router.get("/pipeline/status/{run_id}")
async def pipeline_status(run_id: str, scenario_id: str | None = None) -> PipelineRun:
    """轮询运行状态：每阶段 status + 产物路径。

    先查内存缓存，未命中时从磁盘加载（需 ``scenario_id`` 查询参数）；
    两者都不存在 → 404。
    """
    run = _get_run(run_id, scenario_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Unknown run_id: {run_id}")
    return run


@router.post("/pipeline/cancel/{run_id}", status_code=202)
async def pipeline_cancel(run_id: str) -> dict[str, str]:
    """请求取消运行（协作式）。

    设置取消事件后，run_dag 在每轮并行阶段开始前检查——已设置时不再启动
    新阶段（LP 求解在 ``asyncio.to_thread`` 中无法安全中断，不保证立即终止
    正在进行的求解）。返回 ``status: "cancelling"``。
    """
    ok = request_cancel(run_id)
    if not ok:
        # 未知 run_id 仍返回 202（幂等语义：已取消 → 仍 cancelling）
        raise HTTPException(status_code=404, detail=f"Unknown run_id: {run_id}")
    # 更新内存缓存中的状态（若存在）
    run = _RUNS.get(run_id)
    if run is not None and run.status == "running":
        run.status = "cancelling"
        save_run(run)
    return {"run_id": run_id, "status": "cancelling"}


@router.get("/pipeline/history/{scenario_id}")
async def pipeline_history(
    scenario_id: str,
    limit: int | None = Query(default=None, ge=1, description="返回条数上限"),
) -> list[dict[str, Any]]:
    """返回某场景的运行历史摘要（按 mtime 倒序）。

    每项包含 run_id / status / error / 阶段数 / 各阶段 status。
    """
    runs = load_runs(scenario_id)
    if limit is not None:
        runs = runs[:limit]
    return [
        {
            "run_id": r.run_id,
            "scenario_id": r.scenario_id,
            "status": r.status,
            "error": r.error,
            "n_stages": len(r.stages),
            "stages": {name: stage.status for name, stage in r.stages.items()},
        }
        for r in runs
    ]


# ---------------------------------------------------------------------------
# SSE 实时推送
# ---------------------------------------------------------------------------

# SSE 终态集合：到达后 generator 发出最后一帧并 return
_TERMINAL_STATUSES = ("done", "failed", "cancelled")
# 无变化心跳间隔（秒）：超过此时间未推送事件 → emit SSE 注释心跳
_KEEPALIVE_INTERVAL = 15


def _sse_encode(event: str, data: dict[str, Any]) -> str:
    """将事件 + 载荷编码为 SSE 帧（``event:`` + ``data:`` + 双换行）。"""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _run_to_dict(run: PipelineRun) -> dict[str, Any]:
    """PipelineRun → SSE 事件载荷（含每阶段 status + message）。"""
    return {
        "run_id": run.run_id,
        "status": run.status,
        "stages": {
            name: {"status": stage.status, "message": stage.message}
            for name, stage in run.stages.items()
        },
        "error": run.error,
    }


@router.get("/pipeline/stream/{run_id}")
async def pipeline_stream(run_id: str) -> StreamingResponse:
    """SSE 实时推送 pipeline 运行事件。

    通过 ``EventSource`` 一次连接、持续接收阶段更新；避免前端轮询
    ``GET /pipeline/status/{run_id}``。帧格式::

        event: stage_update
        data: {"run_id", "status", "stages": {name: {status, message}}, "error"}

        event: run_finished
        data: {...完整状态...}

        : keepalive

    终态（done / failed / cancelled）到达后推送 ``run_finished`` 并关闭连接。
    """

    async def _gen() -> Any:
        # 1. 验证 run_id 存在（缓存或磁盘）——确定 scenario_id 供后续磁盘回退
        run = _RUNS.get(run_id)
        if run is None:
            yield _sse_encode("error", {"message": "Unknown run_id"})
            return
        scenario_id = run.scenario_id

        last_status: str | None = None
        last_stage_states: dict[str, str] = {}
        unchanged_ticks = 0

        # 2. 循环（每 1s）读取最新状态，有变化则推送
        while True:
            run = _RUNS.get(run_id)
            if run is None:
                run = load_run(run_id, scenario_id)
            if run is None:
                yield _sse_encode("error", {"message": "run disappeared"})
                return

            current_status = run.status
            current_stage_states = {name: s.status for name, s in run.stages.items()}
            changed = (
                current_status != last_status
                or current_stage_states != last_stage_states
            )

            if changed:
                unchanged_ticks = 0
                yield _sse_encode("stage_update", _run_to_dict(run))
                last_status = current_status
                last_stage_states = current_stage_states
            else:
                unchanged_ticks += 1
                # 每 15s 无变化 → SSE 注释心跳（防代理超时断连）
                if unchanged_ticks >= _KEEPALIVE_INTERVAL:
                    unchanged_ticks = 0
                    yield ": keepalive\n\n"

            # 3. 终态 → 推送 run_finished 后关闭连接
            if current_status in _TERMINAL_STATUSES:
                yield _sse_encode("run_finished", _run_to_dict(run))
                return

            await asyncio.sleep(1)

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


# ---------------------------------------------------------------------------
# YAML 工作流 DSL 端点
# ---------------------------------------------------------------------------


def _workflows_dir() -> Path:
    """返回工作流 YAML 目录（env ``THERMANEXUS_WORKFLOWS_DIR`` 可覆盖）。"""
    return Path(os.environ.get("THERMANEXUS_WORKFLOWS_DIR", "orchestration/workflows"))


@router.get("/pipeline/workflows")
async def pipeline_list_workflows() -> list[dict[str, Any]]:
    """列出可用工作流（扫描 ``orchestration/workflows/*.yml``）。

    每项返回 ``{name, description, stage_count}``。
    """
    from orchestration.core.workflow import load_workflow

    directory = _workflows_dir()
    if not directory.is_dir():
        return []
    summaries: list[dict[str, Any]] = []
    for yml_path in sorted(directory.glob("*.yml")):
        try:
            definition = load_workflow(yml_path)
        except Exception as exc:  # noqa: BLE001 —— 解析失败的工作流跳过并记录
            logger.warning("skip malformed workflow %s: %s", yml_path.name, exc)
            continue
        summaries.append(
            {
                "name": definition.name,
                "description": definition.description,
                "stage_count": len(definition.stages),
            }
        )
    return summaries


@router.post("/pipeline/run-workflow/{workflow_name}", status_code=202)
async def pipeline_run_workflow(
    workflow_name: str, body: dict[str, Any]
) -> dict[str, str]:
    """运行命名工作流（加载 YAML → build_stages → run_dag）。

    请求体：``{scenario_id, params?: {n_steps, mode, ...}}``。
    工作流文件不存在 → 404。
    """
    from orchestration.core.workflow import build_stages, load_workflow

    yaml_path = _workflows_dir() / f"{workflow_name}.yml"
    if not yaml_path.is_file():
        raise HTTPException(
            status_code=404, detail=f"Workflow '{workflow_name}' not found"
        )

    definition = load_workflow(yaml_path)
    stages = build_stages(definition)

    scenario_id = str(body["scenario_id"])
    params = dict(body.get("params", {}))
    run_id = f"pipe-{uuid.uuid4().hex[:12]}"

    # 构造 RunContext + PipelineRun（复用 run_pipeline 的基础设施）
    root = os.environ.get("THERMANEXUS_CONFIG_DIR", "data/derived")
    derived_dir = Path(root) / scenario_id
    run_ctx = RunContext(
        scenario_id=scenario_id,
        scenario_path=derived_dir / "scenario.json",
        derived_dir=derived_dir,
        params=params,
    )
    run = PipelineRun(
        run_id=run_id, scenario_id=scenario_id, status="running", stages=empty_stages()
    )
    _RUNS[run_id] = run
    save_run(run)

    async def _execute() -> None:
        result = await asyncio.to_thread(run_dag, stages, run_ctx)
        run.status = result.status
        run.stages = result.stages
        run.error = result.error
        save_run(run)

    asyncio.create_task(_execute())
    return {"run_id": run_id, "status": "running"}
