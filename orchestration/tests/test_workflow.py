"""orchestration.core.workflow — YAML 工作流 DSL 引擎测试。

覆盖：load_workflow 解析、build_stages 内置/自定义/异常路径、
register_stage 扩展、API 端点（列出/运行/404）。
run_dag 用 mock（不需要真实 LP）。
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from orchestration.api.main import app
from orchestration.core.pipeline import Stage, StageContext, StageResult
from orchestration.core.workflow import (
    WorkflowDef,
    WorkflowStageSpec,
    build_stages,
    load_workflow,
    register_stage,
)

# ---------------------------------------------------------------------------
# 共享 helper
# ---------------------------------------------------------------------------


def _write_yaml(tmp_path: Path, name: str, content: str) -> Path:
    """写临时 YAML 文件并返回路径。"""
    p = tmp_path / name
    p.write_text(content, encoding="utf-8")
    return p


WORKFLOW_SIMPLE = """\
name: test-simple
description: 简单测试工作流
stages:
  - id: investment
  - id: operation
    depends_on: [investment]
  - id: closed_loop
    depends_on: [operation]
    params:
      n_steps: 48
      mode: lp
"""

WORKFLOW_WITH_CUSTOM = """\
name: test-custom
description: 含自定义阶段
stages:
  - id: investment
  - id: my_stage
    depends_on: [investment]
    params:
      foo: bar
"""


# 1. load_workflow 解析


def test_load_workflow_parse(tmp_path: Path) -> None:
    """写临时 YAML → load_workflow → 验证 WorkflowDef 字段。"""
    path = _write_yaml(tmp_path, "wf.yml", WORKFLOW_SIMPLE)
    definition = load_workflow(path)

    assert definition.name == "test-simple"
    assert definition.description == "简单测试工作流"
    assert len(definition.stages) == 3

    inv, op, cl = definition.stages
    assert inv.id == "investment"
    assert inv.depends_on == []
    assert inv.params == {}

    assert op.id == "operation"
    assert op.depends_on == ["investment"]

    assert cl.id == "closed_loop"
    assert cl.depends_on == ["operation"]
    assert cl.params == {"n_steps": 48, "mode": "lp"}


def test_load_workflow_missing_name(tmp_path: Path) -> None:
    """YAML 缺少 name → ValueError。"""
    path = _write_yaml(tmp_path, "bad.yml", "stages:\n  - id: investment\n")
    with pytest.raises(ValueError, match="name"):
        load_workflow(path)


# 2. build_stages 内置阶段


def test_build_stages_builtin(tmp_path: Path) -> None:
    """用内置阶段构建 → 验证 Stage 数量、depends_on。"""
    path = _write_yaml(tmp_path, "wf.yml", WORKFLOW_SIMPLE)
    definition = load_workflow(path)
    stages = build_stages(definition)

    assert len(stages) == 3
    names = [s.name for s in stages]
    assert names == ["investment", "operation", "closed_loop"]

    depends_map = {s.name: s.depends_on for s in stages}
    assert depends_map["investment"] == ()
    assert depends_map["operation"] == ("investment",)
    assert depends_map["closed_loop"] == ("operation",)


def test_build_stages_unknown_id() -> None:
    """未知阶段 id → ValueError。"""
    definition = WorkflowDef(
        name="bad",
        stages=[WorkflowStageSpec(id="does_not_exist")],
    )
    with pytest.raises(ValueError, match="Unknown stage 'does_not_exist'"):
        build_stages(definition)


def test_build_stages_missing_dependency() -> None:
    """depends_on 引用不存在的 id → ValueError。"""
    definition = WorkflowDef(
        name="bad",
        stages=[
            WorkflowStageSpec(id="investment"),
            WorkflowStageSpec(id="operation", depends_on=["not_exist"]),
        ],
    )
    with pytest.raises(ValueError, match="depends_on unknown stage 'not_exist'"):
        build_stages(definition)


def test_build_stages_custom() -> None:
    """register_stage('my_stage', builder) → build 成功。"""
    calls: list[dict[str, Any]] = []

    def my_builder(ctx: StageContext, **params: Any) -> StageResult:
        calls.append({"scenario_id": ctx.run.scenario_id, "params": params})
        return StageResult("my_stage", "ok", artifacts={"my": "result"})

    register_stage("my_stage", my_builder)
    try:
        definition = WorkflowDef(
            name="custom",
            stages=[
                WorkflowStageSpec(id="investment"),
                WorkflowStageSpec(id="my_stage", depends_on=["investment"], params={"foo": "bar"}),
            ],
        )
        stages = build_stages(definition)
        assert len(stages) == 2
        assert stages[1].name == "my_stage"
        assert stages[1].depends_on == ("investment",)

        # 执行自定义 builder 验证调用
        from orchestration.core.pipeline import RunContext

        run = RunContext(
            scenario_id="s1",
            scenario_path=Path("/tmp/scenario.json"),
            derived_dir=Path("/tmp"),
        )
        ctx = StageContext(run=run, stage=stages[1])
        result = stages[1].fn(ctx)
        assert result.status == "ok"
        assert result.artifacts == {"my": "result"}
        assert calls == [{"scenario_id": "s1", "params": {"foo": "bar"}}]
    finally:
        # 清理注册表，避免污染其他测试
        from orchestration.core.workflow import STAGE_REGISTRY

        STAGE_REGISTRY.pop("my_stage", None)


# 3. API 端点


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    """持久 portal 的测试客户端——保活后台任务（asyncio.create_task）。"""
    with TestClient(app) as c:
        yield c


def test_run_workflow_endpoint(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """mock run_dag，验证 POST /pipeline/run-workflow/{name} 加载 + 构建 + 启动。"""
    import orchestration.api.routes.pipeline as pipeline_module

    called: dict[str, Any] = {}

    def fake_run_dag(stages: list[Stage], run: Any) -> Any:
        called["stage_names"] = [s.name for s in stages]
        called["scenario_id"] = run.scenario_id
        # 构造最小 PipelineRun 返回
        from orchestration.core.pipeline import PipelineRun

        return PipelineRun(
            run_id="pipe_fake",
            scenario_id=run.scenario_id,
            status="done",
        )

    monkeypatch.setattr(pipeline_module, "run_dag", fake_run_dag, raising=False)

    # 将工作流目录指向 tmp_path（含测试 YAML）
    _write_yaml(tmp_path, "demo.yml", WORKFLOW_SIMPLE)
    monkeypatch.setenv("THERMANEXUS_WORKFLOWS_DIR", str(tmp_path))

    resp = client.post(
        "/pipeline/run-workflow/demo",
        json={"scenario_id": "s1", "params": {"n_steps": 12}},
    )
    assert resp.status_code == 202
    body = resp.json()
    assert "run_id" in body
    assert body["status"] == "running"

    # 等待后台任务完成（run_dag mock 瞬间完成，但 to_thread 仍需调度）
    run_id = body["run_id"]
    for _ in range(50):
        if "stage_names" in called:
            break
        time.sleep(0.05)

    # 验证 run_dag 被调用且传入正确阶段
    assert called["stage_names"] == ["investment", "operation", "closed_loop"]
    assert called["scenario_id"] == "s1"
    # 验证 run_id 格式
    assert run_id.startswith("pipe-")


def test_run_workflow_not_found(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """未知工作流 → 404。"""
    monkeypatch.setenv("THERMANEXUS_WORKFLOWS_DIR", str(tmp_path))
    resp = client.post(
        "/pipeline/run-workflow/does-not-exist",
        json={"scenario_id": "s1"},
    )
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"]


def test_list_workflows(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """扫描工作流目录返回列表。"""
    _write_yaml(tmp_path, "alpha.yml", WORKFLOW_SIMPLE)
    _write_yaml(tmp_path, "beta.yml", WORKFLOW_WITH_CUSTOM)
    monkeypatch.setenv("THERMANEXUS_WORKFLOWS_DIR", str(tmp_path))

    resp = client.get("/pipeline/workflows")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 2
    names = {item["name"] for item in body}
    assert names == {"test-simple", "test-custom"}

    # 验证字段完整性
    for item in body:
        assert "name" in item
        assert "description" in item
        assert "stage_count" in item
    # test-simple 有 3 个阶段
    simple = next(i for i in body if i["name"] == "test-simple")
    assert simple["stage_count"] == 3


def test_list_workflows_empty_dir(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """空工作流目录 → 返回空列表。"""
    monkeypatch.setenv("THERMANEXUS_WORKFLOWS_DIR", str(tmp_path))
    resp = client.get("/pipeline/workflows")
    assert resp.status_code == 200
    assert resp.json() == []
