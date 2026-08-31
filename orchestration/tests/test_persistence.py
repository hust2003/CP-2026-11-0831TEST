"""orchestration.core.persistence — 运行状态持久化 + 取消机制测试。"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path

import pytest

from orchestration.core.persistence import (
    delete_run,
    load_incomplete_runs,
    load_run,
    load_runs,
    save_run,
)
from orchestration.core.pipeline import (
    CANCEL_EVENTS,
    PipelineRun,
    PipelineStages,
    RunContext,
    Stage,
    StageResult,
    request_cancel,
    run_dag,
    run_pipeline,
)


@pytest.fixture
def temp_config_dir(tmp_path, monkeypatch):
    """隔离持久化目录到 tmp_path（避免污染 data/derived）。"""
    old_cfg = os.environ.get("THERMANEXUS_CONFIG_DIR")
    os.environ["THERMANEXUS_CONFIG_DIR"] = str(tmp_path)
    yield tmp_path
    if old_cfg is not None:
        os.environ["THERMANEXUS_CONFIG_DIR"] = old_cfg
    else:
        os.environ.pop("THERMANEXUS_CONFIG_DIR", None)


def _make_run(run_id: str = "r1", scenario_id: str = "s1") -> PipelineRun:
    """构造一个包含两个阶段的 PipelineRound（用于 roundtrip 测试）。"""
    return PipelineRun(
        run_id=run_id,
        scenario_id=scenario_id,
        status="done",
        stages={
            "investment": StageResult("investment", "ok", {"investment": "/tmp/inv.json"}),
            "operation": StageResult("operation", "ok"),
        },
        error=None,
    )


# ---------------------------------------------------------------------------
# save / load roundtrip
# ---------------------------------------------------------------------------


def test_save_load_roundtrip(temp_config_dir) -> None:
    """构造 PipelineRun → save_run → load_run → 字段一致。"""
    run = _make_run()
    save_run(run)
    loaded = load_run(run.run_id, run.scenario_id)
    assert loaded is not None
    assert loaded.run_id == run.run_id
    assert loaded.scenario_id == run.scenario_id
    assert loaded.status == run.status
    assert loaded.error == run.error
    assert set(loaded.stages) == set(run.stages)
    assert loaded.stages["investment"].status == "ok"
    assert loaded.stages["investment"].artifacts == {"investment": "/tmp/inv.json"}


def test_load_run_missing_file(temp_config_dir) -> None:
    """文件不存在 → None。"""
    assert load_run("nonexistent", "s1") is None


def test_load_run_corrupt_json(temp_config_dir, caplog) -> None:
    """JSON 损坏 → None + warning log。"""
    runs_dir = temp_config_dir / "s1" / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    corrupt = runs_dir / "corrupt.json"
    corrupt.write_text("{not valid json", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="orchestration.core.persistence"):
        result = load_run("corrupt", "s1")
    assert result is None
    assert any("corrupt" in m for m in caplog.messages)


def test_load_runs_ordered_by_mtime(temp_config_dir, monkeypatch) -> None:
    """多个运行按 mtime 倒序。"""
    # 构造三个运行文件，手动控制 mtime 顺序
    runs_dir = temp_config_dir / "s1" / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)
    for i, rid in enumerate(["a", "b", "c"]):
        run = PipelineRun(run_id=rid, scenario_id="s1", status="done")
        save_run(run)
        # 调整 mtime：a 最早、c 最晚
        path = runs_dir / f"{rid}.json"
        # 设置 mtime 为基准 + i × 100（确保 c 最新）
        new_mtime = 1_000_000 + i * 100
        os.utime(path, (new_mtime, new_mtime))

    runs = load_runs("s1")
    assert [r.run_id for r in runs] == ["c", "b", "a"]


def test_delete_run(temp_config_dir) -> None:
    """删除运行记录：存在 → True；不存在 → False。"""
    run = _make_run()
    save_run(run)
    assert delete_run(run.run_id, run.scenario_id) is True
    assert load_run(run.run_id, run.scenario_id) is None
    # 再次删除 → False
    assert delete_run(run.run_id, run.scenario_id) is False


# ---------------------------------------------------------------------------
# cancel mechanism
# ---------------------------------------------------------------------------


def test_cancel_stops_new_stages(temp_config_dir) -> None:
    """mock run_dag 中的阶段 fn，设置 cancel_event 后新阶段不执行。"""
    executed: list[str] = []
    lock = threading.Lock()

    def make_fn(name: str):
        def fn(ctx) -> StageResult:
            with lock:
                executed.append(name)
            return StageResult(name, "ok")

        return fn

    stages = [
        Stage("A", make_fn("A")),
        Stage("B", make_fn("B")),
        Stage("C", make_fn("C")),
    ]
    run = RunContext(
        scenario_id="s1",
        scenario_path=Path("/tmp/scenario.json"),
        derived_dir=Path("/tmp"),
    )
    # 创建已设置的 cancel_event → 第一轮检查即中止
    event = threading.Event()
    event.set()
    result = run_dag(stages, run, cancel_event=event)

    assert result.status == "cancelled"
    # 所有阶段标记为 cancelled（未执行任何 fn）
    assert executed == []
    for name in ("A", "B", "C"):
        assert result.stages[name].status == "cancelled"


def test_cancel_idempotent(temp_config_dir) -> None:
    """重复 request_cancel 不报错——第二次 set 是幂等的。"""
    event = threading.Event()
    CANCEL_EVENTS["dup"] = event
    try:
        assert request_cancel("dup") is True
        assert event.is_set()
        # 再次取消——仍返回 True（事件已设置，set 是幂等操作）
        assert request_cancel("dup") is True
    finally:
        CANCEL_EVENTS.pop("dup", None)


def test_request_cancel_unknown_run() -> None:
    """未知 run_id → False。"""
    assert request_cancel("never-existed-run") is False


def test_run_pipeline_registers_cancels_and_cleans(temp_config_dir, monkeypatch) -> None:
    """run_pipeline 注册 CANCEL_EVENTS + finally 清理。"""
    # mock stage 函数避免真实 LP
    monkeypatch.setattr(
        "orchestration.core.pipeline.stage_investment",
        lambda sid, *a, **kw: StageResult("investment", "ok"),
    )
    monkeypatch.setattr(
        "orchestration.core.pipeline.stage_operation",
        lambda sid, *a, **kw: StageResult("operation", "ok"),
    )
    monkeypatch.setattr(
        "orchestration.core.pipeline.stage_materialize",
        lambda sid, *a, **kw: StageResult("materialize", "ok"),
    )
    run = run_pipeline("s1", PipelineStages())
    assert run.status == "done"
    # 运行结束后 CANCEL_EVENTS 应已清理
    assert "pipe_s1" not in CANCEL_EVENTS


def test_run_pipeline_cancel_via_request_cancel(temp_config_dir, monkeypatch) -> None:
    """通过 request_cancel 取消正在运行的 pipeline。"""
    gate = threading.Event()  # 控制 fn 执行时机
    started = threading.Event()

    def slow_fn(sid, *a, **kw):
        started.set()
        gate.wait(timeout=5)
        return StageResult("investment", "ok")

    monkeypatch.setattr("orchestration.core.pipeline.stage_investment", slow_fn)
    monkeypatch.setattr(
        "orchestration.core.pipeline.stage_operation",
        lambda sid, *a, **kw: StageResult("operation", "ok"),
    )
    monkeypatch.setattr(
        "orchestration.core.pipeline.stage_materialize",
        lambda sid, *a, **kw: StageResult("materialize", "ok"),
    )

    # 在后台线程跑 run_pipeline（阻塞在 slow_fn 中）
    result_holder: dict[str, PipelineRun] = {}

    def runner():
        result_holder["run"] = run_pipeline("s1", PipelineStages())

    t = threading.Thread(target=runner)
    t.start()
    started.wait(timeout=5)
    # 此时 investment 正在执行（gate 未放开）——取消应阻止后续阶段
    assert request_cancel("pipe_s1") is True
    gate.set()  # 放行 investment
    t.join(timeout=10)

    run = result_holder.get("run")
    assert run is not None
    # investment 已完成，后续阶段应 cancelled
    assert run.stages["investment"].status == "ok"
    assert run.stages["operation"].status == "cancelled"
    assert run.stages["materialize"].status == "cancelled"
    assert run.status == "cancelled"


# ---------------------------------------------------------------------------
# load_incomplete_runs
# ---------------------------------------------------------------------------


def test_load_incomplete_runs(temp_config_dir) -> None:
    """只加载 status in ("running", "cancelled") 的运行。"""
    scenarios = {
        "s1": [("r1", "running"), ("r2", "done")],
        "s2": [("r3", "cancelled"), ("r4", "failed")],
    }
    for sid, runs in scenarios.items():
        for rid, st in runs:
            save_run(PipelineRun(run_id=rid, scenario_id=sid, status=st))

    incomplete = load_incomplete_runs()
    ids = {r.run_id for r in incomplete}
    assert ids == {"r1", "r3"}


# ---------------------------------------------------------------------------
# save_run 不阻塞（异常安全）
# ---------------------------------------------------------------------------


def test_save_run_does_not_raise_on_error(monkeypatch, caplog) -> None:
    """save_run 写盘失败不阻塞运行（try/except + log warning，不 raise）。"""

    def bad_write(*a, **kw):
        raise OSError("disk full")

    monkeypatch.setattr("pathlib.Path.write_text", bad_write)
    run = _make_run()
    with caplog.at_level(logging.WARNING, logger="orchestration.core.persistence"):
        # 不应 raise
        save_run(run)
    assert any("disk full" in m for m in caplog.messages)


# ---------------------------------------------------------------------------
# API 端点集成测试（cancel / history / status 磁盘回退）
# ---------------------------------------------------------------------------


def test_api_cancel_unknown_run_returns_404(temp_config_dir) -> None:
    """POST /pipeline/cancel/unknown → 404。"""
    from fastapi.testclient import TestClient

    from orchestration.api.main import app

    with TestClient(app) as client:
        resp = client.post("/pipeline/cancel/nonexistent-run")
        assert resp.status_code == 404


def test_api_history_returns_saved_runs(temp_config_dir) -> None:
    """GET /pipeline/history/{scenario_id} 返回已保存的运行摘要。"""
    from fastapi.testclient import TestClient

    from orchestration.api.main import app

    # 预写入两条运行记录
    save_run(PipelineRun(run_id="h1", scenario_id="s1", status="done"))
    save_run(PipelineRun(run_id="h2", scenario_id="s1", status="failed"))
    # 不同场景的运行不应出现在 s1 历史中
    save_run(PipelineRun(run_id="h3", scenario_id="s2", status="done"))

    with TestClient(app) as client:
        resp = client.get("/pipeline/history/s1")
        assert resp.status_code == 200
        body = resp.json()
        assert len(body) == 2
        ids = {r["run_id"] for r in body}
        assert ids == {"h1", "h2"}
        # 摘要字段齐全
        for entry in body:
            assert "status" in entry
            assert "n_stages" in entry
            assert "stages" in entry


def test_api_history_limit_param(temp_config_dir) -> None:
    """GET /pipeline/history/{scenario_id}?limit=N 限制返回条数。"""
    from fastapi.testclient import TestClient

    from orchestration.api.main import app

    for i in range(5):
        save_run(PipelineRun(run_id=f"r{i}", scenario_id="s1", status="done"))

    with TestClient(app) as client:
        resp = client.get("/pipeline/history/s1?limit=2")
        assert resp.status_code == 200
        assert len(resp.json()) == 2


def test_api_status_falls_back_to_disk(temp_config_dir) -> None:
    """GET /pipeline/status/{run_id} 缓存未命中时从磁盘加载。"""
    from fastapi.testclient import TestClient

    from orchestration.api.main import app

    # 直接落盘（不经过 /pipeline/run）——模拟服务重启后缓存已失效
    save_run(PipelineRun(run_id="disk-only", scenario_id="s1", status="done"))

    with TestClient(app) as client:
        resp = client.get("/pipeline/status/disk-only?scenario_id=s1")
        # 注意：scenario_id 通过查询参数传入（路由签名允许）
        assert resp.status_code == 200
        body = resp.json()
        assert body["run_id"] == "disk-only"
        assert body["status"] == "done"
