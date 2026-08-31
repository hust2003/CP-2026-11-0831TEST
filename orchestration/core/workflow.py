"""orchestration.core.workflow — YAML 配置驱动工作流 DSL。

允许用户/开发者通过 YAML 文件定义自定义工作流，无需改 Python 代码。
核心概念：

- ``WorkflowDef``：YAML 反序列化得到的工作流定义（元数据 + 阶段列表）。
- ``STAGE_REGISTRY``：阶段名 → builder 的映射（内置 6 个阶段 + 用户自定义）。
- ``load_workflow``：从 YAML 文件加载工作流定义。
- ``build_stages``：将 ``WorkflowDef`` 解析为 ``list[Stage]``（供 ``run_dag`` 消费）。
- ``register_stage``：注册自定义阶段 builder 的扩展 API。

用法::

    from orchestration.core.workflow import load_workflow, build_stages
    definition = load_workflow("orchestration/workflows/default-pipeline.yml")
    stages = build_stages(definition)
    # run_dag(stages, run, ...)
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from orchestration.core.pipeline import (
    Stage,
    StageContext,
    StageResult,
    stage_closed_loop,
    stage_investment,
    stage_materialize,
    stage_operation,
    stage_pareto,
    stage_sensitivity,
)

# ---------------------------------------------------------------------------
# 工作流定义 dataclass
# ---------------------------------------------------------------------------


@dataclass
class WorkflowStageSpec:
    """单阶段规格（YAML 中 ``stages[]`` 项解析结果）。"""

    id: str
    depends_on: list[str] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
    condition: str | None = None  # 保留（暂不实现条件表达式解析）
    retry: int = 0
    optional: bool = False


@dataclass
class WorkflowDef:
    """工作流定义（YAML 顶层解析结果）。"""

    name: str
    description: str = ""
    stages: list[WorkflowStageSpec] = field(default_factory=list)


# ---------------------------------------------------------------------------
# 阶段注册表
# ---------------------------------------------------------------------------

# builder 签名：(ctx: StageContext, **params) -> StageResult
# registry key = 阶段 id（与 STAGE_ORDER / stage_* 函数名对应）


def _build_investment_stage(ctx: StageContext, **params: Any) -> StageResult:
    """投资 LP 阶段 builder。"""
    return stage_investment(ctx.run.scenario_id, ctx.run.scenario_path)


def _build_operation_stage(ctx: StageContext, **params: Any) -> StageResult:
    """运行 LP 阶段 builder。"""
    return stage_operation(ctx.run.scenario_id)


def _build_materialize_stage(ctx: StageContext, **params: Any) -> StageResult:
    """derived 物化阶段 builder。"""
    return stage_materialize(ctx.run.scenario_id, ctx.run.derived_dir)


def _build_closed_loop_stage(ctx: StageContext, **params: Any) -> StageResult:
    """MPC 闭环阶段 builder——n_steps / mode 从 params 或 ctx.run.params 回退。"""
    n_steps = int(params.get("n_steps", ctx.run.params.get("n_steps", 24)))
    mode = params.get("mode", ctx.run.params.get("mode", "lp"))
    return stage_closed_loop(ctx.run.scenario_id, n_steps, mode)


def _build_sensitivity_stage(ctx: StageContext, **params: Any) -> StageResult:
    """敏感性扫描阶段 builder。"""
    return stage_sensitivity(ctx.run.scenario_id)


def _build_pareto_stage(ctx: StageContext, **params: Any) -> StageResult:
    """Pareto 阶段 builder——n_points 从 params 回退到默认 5。"""
    n_points = int(params.get("n_points", 5))
    return stage_pareto(ctx.run.scenario_id, n_points)


STAGE_REGISTRY: dict[str, Callable[..., StageResult]] = {
    "investment": _build_investment_stage,
    "operation": _build_operation_stage,
    "materialize": _build_materialize_stage,
    "closed_loop": _build_closed_loop_stage,
    "sensitivity": _build_sensitivity_stage,
    "pareto": _build_pareto_stage,
}


# ---------------------------------------------------------------------------
# 加载器 + 构建器
# ---------------------------------------------------------------------------


def load_workflow(path: str | Path) -> WorkflowDef:
    """从 YAML 文件加载工作流定义。

    顶层键：``name`` （必填）、``description`` （可选）、``stages`` （必填）。
    每个 stage 项：``id`` （必填），可选 ``depends_on`` / ``params`` / ``retry`` /
    ``optional`` / ``condition``。
    """
    text = Path(path).read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise ValueError(f"Workflow YAML 顶层应为 mapping，得到 {type(data).__name__}")

    name = data.get("name")
    if not name:
        raise ValueError("Workflow YAML 缺少必填字段 'name'")

    raw_stages = data.get("stages", [])
    if not isinstance(raw_stages, list):
        raise ValueError(f"'stages' 应为列表，得到 {type(raw_stages).__name__}")

    stages: list[WorkflowStageSpec] = []
    for i, item in enumerate(raw_stages):
        if not isinstance(item, dict):
            raise ValueError(f"stages[{i}] 应为 mapping，得到 {type(item).__name__}")
        stage_id = item.get("id")
        if not stage_id:
            raise ValueError(f"stages[{i}] 缺少必填字段 'id'")
        stages.append(
            WorkflowStageSpec(
                id=str(stage_id),
                depends_on=list(item.get("depends_on", [])),
                params=dict(item.get("params", {})),
                condition=item.get("condition"),
                retry=int(item.get("retry", 0)),
                optional=bool(item.get("optional", False)),
            )
        )

    return WorkflowDef(
        name=str(name),
        description=str(data.get("description", "")),
        stages=stages,
    )


def build_stages(definition: WorkflowDef) -> list[Stage]:
    """将 ``WorkflowDef`` 解析为 ``list[Stage]``（供 ``run_dag`` 消费）。

    校验：

    1. 每个 ``spec.id`` 必须存在于 ``STAGE_REGISTRY``；
    2. ``depends_on`` 引用的 id 必须存在于本工作流的 stages 中。

    失败时 ``raise ValueError``。
    """
    # 校验未知阶段 id
    known_ids = {spec.id for spec in definition.stages}
    for spec in definition.stages:
        if spec.id not in STAGE_REGISTRY:
            raise ValueError(
                f"Unknown stage '{spec.id}'; registered: {sorted(STAGE_REGISTRY)}"
            )

    # 校验 depends_on 引用
    for spec in definition.stages:
        for dep in spec.depends_on:
            if dep not in known_ids:
                raise ValueError(
                    f"Stage '{spec.id}' depends_on unknown stage '{dep}'; "
                    f"known stages: {sorted(known_ids)}"
                )

    # 构造 Stage 列表（闭包捕获 builder + params，避免 late-binding 陷阱）
    stages: list[Stage] = []
    for spec in definition.stages:
        builder = STAGE_REGISTRY[spec.id]
        params = spec.params
        stages.append(
            Stage(
                name=spec.id,
                fn=_make_stage_fn(builder, params),
                depends_on=tuple(spec.depends_on),
                retry=spec.retry,
                optional=spec.optional,
            )
        )
    return stages


def _make_stage_fn(
    builder: Callable[..., StageResult],
    params: dict[str, Any],
) -> Callable[[StageContext], StageResult]:
    """构造单阶段执行 fn（闭包捕获 builder + params，避免 late-binding）。"""

    def fn(ctx: StageContext) -> StageResult:
        return builder(ctx, **params)

    return fn


def register_stage(
    name: str,
    builder: Callable[..., StageResult],
) -> None:
    """注册自定义阶段 builder。

    注册后，YAML 工作流可通过 ``id: <name>`` 引用该阶段。
    若 name 已存在于 ``STAGE_REGISTRY``，将被覆盖（便于测试替换）。
    """
    STAGE_REGISTRY[name] = builder


# ---------------------------------------------------------------------------
# Data-preparation stages (procedural_city → compose → legacy → forge)
# ---------------------------------------------------------------------------
# Importing this submodule triggers its bottom-of-module auto-registration
# (register_data_preparation_stages()) so the four stages are present in
# STAGE_REGISTRY before any API route calls build_stages().  Safe to import
# here: workflow_stages only needs register_stage (defined above) and the
# registry is already populated.
from orchestration.core import workflow_stages  # noqa: F401,E402 — registers stages at import
