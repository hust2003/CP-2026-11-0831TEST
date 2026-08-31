"""orchestration.core.persistence — 运行状态持久化（JSON 事件溯源）。

将 ``PipelineRun`` 序列化到 ``data/derived/{scenario_id}/runs/{run_id}.json``，
服务重启后可恢复。纯 stdlib IO（json + pathlib），零外部依赖；不引入
HTTP/web 依赖（持久化层在 core/，路由层在 api/）。
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from orchestration.core.pipeline import PipelineRun, StageResult

logger = logging.getLogger(__name__)


def _runs_dir(scenario_id: str) -> Path:
    """返回某场景的运行目录 ``data/derived/{scenario_id}/runs/``。"""
    root = os.environ.get("THERMANEXUS_CONFIG_DIR", "data/derived")
    return Path(root) / scenario_id / "runs"


def _run_path(run_id: str, scenario_id: str) -> Path:
    """返回某次运行的 JSON 文件路径。"""
    return _runs_dir(scenario_id) / f"{run_id}.json"


def _run_to_dict(run: PipelineRun) -> dict[str, Any]:
    """PipelineRun → dict（``asdict`` 风格：StageResult 用 ``__dict__``）。"""
    return {
        "run_id": run.run_id,
        "scenario_id": run.scenario_id,
        "status": run.status,
        "error": run.error,
        "stages": {name: stage.__dict__ for name, stage in run.stages.items()},
    }


def _dict_to_run(d: dict[str, Any]) -> PipelineRun:
    """dict → PipelineRun（StageResult 由 ``**s`` 解包构造）。"""
    stages = {name: StageResult(**s) for name, s in d.get("stages", {}).items()}
    return PipelineRun(
        run_id=d["run_id"],
        scenario_id=d["scenario_id"],
        status=d["status"],
        error=d.get("error"),
        stages=stages,
    )


def save_run(run: PipelineRun) -> None:
    """序列化 PipelineRun 到 JSON。

    写盘失败不阻塞运行（try/except + log warning，不 raise）——持久化是
    best-effort：LP 求解结果不因磁盘问题丢失。
    """
    path = _run_path(run.run_id, run.scenario_id)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(_run_to_dict(run), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception as exc:  # noqa: BLE001 —— 持久化层不抛异常阻塞主流程
        logger.warning("save_run 失败 run_id=%s: %s", run.run_id, exc)


def load_run(run_id: str, scenario_id: str) -> PipelineRun | None:
    """从 JSON 反序列化。文件不存在 / 损坏 → None（损坏时 log warning）。"""
    path = _run_path(run_id, scenario_id)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return _dict_to_run(data)
    except FileNotFoundError:
        return None
    except Exception as exc:  # noqa: BLE001 —— 损坏文件 → None + warning
        logger.warning("load_run 解析失败 run_id=%s: %s", run_id, exc)
        return None


def load_runs(scenario_id: str) -> list[PipelineRun]:
    """加载某场景全部运行（按文件 mtime 倒序）。

    用于历史查询。损坏文件被跳过（log warning）并继续加载其余。
    """
    runs_dir = _runs_dir(scenario_id)
    if not runs_dir.is_dir():
        return []
    runs: list[PipelineRun] = []
    for p in runs_dir.glob("*.json"):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            runs.append(_dict_to_run(data))
        except Exception as exc:  # noqa: BLE001 —— 损坏文件跳过
            logger.warning("load_runs 跳过损坏文件 %s: %s", p, exc)
    runs.sort(key=lambda r: _run_path(r.run_id, r.scenario_id).stat().st_mtime, reverse=True)
    return runs


def load_incomplete_runs() -> list[PipelineRun]:
    """扫描全部 ``data/derived/*/runs/``，加载未完成的运行。

    服务重启恢复用：加载 ``status in ("running", "cancelled")`` 的运行
    （这些运行在重启时实际已中断，调用方应将其标记为 failed）。
    """
    root = os.environ.get("THERMANEXUS_CONFIG_DIR", "data/derived")
    root_path = Path(root)
    if not root_path.is_dir():
        return []
    incomplete: list[PipelineRun] = []
    for runs_dir in root_path.glob("*/runs"):
        for p in runs_dir.glob("*.json"):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if data.get("status") in ("running", "cancelled"):
                    incomplete.append(_dict_to_run(data))
            except Exception as exc:  # noqa: BLE001 —— 损坏文件跳过
                logger.warning("load_incomplete_runs 跳过损坏文件 %s: %s", p, exc)
    return incomplete


def delete_run(run_id: str, scenario_id: str) -> bool:
    """删除运行记录文件。返回 True 表示文件已删除；False 表示文件不存在。"""
    path = _run_path(run_id, scenario_id)
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False
    except Exception as exc:  # noqa: BLE001 —— 其他 IO 异常 → False + warning
        logger.warning("delete_run 失败 run_id=%s: %s", run_id, exc)
        return False


def __getattr__(name: str) -> Any:
    """Lazy re-export ``request_cancel``（避免循环导入）。

    ``request_cancel`` / ``CANCEL_EVENTS`` 定义在 ``pipeline.py``（它们操作
    DAG 执行器），但验证脚本从 ``persistence`` 导入——此处提供惰性转发。
    """
    if name == "request_cancel":
        from orchestration.core.pipeline import request_cancel

        return request_cancel
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
