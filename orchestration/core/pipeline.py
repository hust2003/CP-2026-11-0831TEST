"""orchestration.core.pipeline — 显式决策流程编排（spec §4）。

阶段序列：investment → operation → materialize → closed_loop（可选）→
sensitivity/pareto（可选）。任一阶段无解 → 诊断（core/diagnostics）。
产物落盘 data/derived/{scenario_id}/results/。
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from orchestration.core.diagnostics import diagnose_infeasible
from orchestration.core.flows.optimize import run_full_optimize_pipeline
from orchestration.core.resource_pool import (
    LP_SOLVE_STAGES,
    acquire_lp_solve,
    release_lp_solve,
)

logger = logging.getLogger(__name__)

STAGE_ORDER = (
    "investment", "operation", "materialize", "closed_loop", "sensitivity", "pareto",
)


@dataclass
class PipelineStages:
    """阶段开关（/pipeline/run 请求体）。"""

    closed_loop: bool = False
    sensitivity: bool = False
    pareto: bool = False


@dataclass
class StageResult:
    """单阶段结果。"""

    stage: str
    status: str = "pending"  # pending | running | ok | skipped | infeasible | failed
    artifacts: dict[str, str] = field(default_factory=dict)
    message: str | None = None


@dataclass
class PipelineRun:
    """一次 pipeline 运行记录（内存态，/pipeline/status 轮询）。"""

    run_id: str
    scenario_id: str
    status: str = "running"  # running | done | failed
    stages: dict[str, StageResult] = field(default_factory=dict)
    error: str | None = None


# ---------------------------------------------------------------------------
# DAG 阶段引擎（增量新增——保留上述所有符号不变）
# ---------------------------------------------------------------------------


@dataclass
class RunContext:
    """一次运行的全局上下文（阶段间共享）。"""

    scenario_id: str
    scenario_path: Path
    derived_dir: Path
    params: dict[str, Any] = field(default_factory=dict)
    artifacts: dict[str, Any] = field(default_factory=dict)


@dataclass
class Stage:
    """可组合的 pipeline 阶段。"""

    name: str
    fn: Callable[[StageContext], StageResult]
    depends_on: tuple[str, ...] = ()
    condition: Callable[[RunContext], bool] | None = None
    retry: int = 0
    optional: bool = False


@dataclass
class StageContext:
    """单阶段执行上下文（传入 stage.fn）。"""

    run: RunContext
    stage: Stage

    def artifact(self, stage_name: str) -> Any:
        """读取依赖阶段的产物。"""
        return self.run.artifacts.get(stage_name)


# ---------------------------------------------------------------------------
# 取消机制（协作式：run_dag 在每轮并行阶段开始前检查 cancel_event）
# ---------------------------------------------------------------------------

CANCEL_EVENTS: dict[str, threading.Event] = {}


def request_cancel(run_id: str) -> bool:
    """设置取消事件。run_id 不存在（未在运行）→ False。"""
    event = CANCEL_EVENTS.get(run_id)
    if event is None:
        return False
    event.set()
    return True


def _stage_order_index(name: str) -> int:
    """STAGE_ORDER 中的索引（用于并行轮次内按确定顺序派发）。"""
    try:
        return STAGE_ORDER.index(name)
    except ValueError:
        return len(STAGE_ORDER)


def _execute_stage(stage: Stage, run: RunContext) -> StageResult:
    """执行单个阶段：先判 condition，再按 retry 重试 fn（异常时）。

    LP 求解阶段（investment / operation / sensitivity / pareto）执行前
    acquire 信号量（``LP_SOLVE_SEMAPHORE``），完成后 finally release——
    控制并发 LP 求解数，避免打满 CPU。acquire 超时 → 阶段标记 failed，
    message 含 "LP solve slot acquisition timeout"。
    """
    if stage.condition is not None and not stage.condition(run):
        return StageResult(stage.name, "skipped")

    # LP 求解阶段：获取信号量槽位（超时 → failed，不执行 fn）
    if stage.name in LP_SOLVE_STAGES and not acquire_lp_solve():
        logger.warning(
            "LP solve slot acquisition timeout",
            extra={"run_id": f"pipe_{run.scenario_id}", "stage": stage.name},
        )
        return StageResult(
            stage.name,
            "failed",
            message="LP solve slot acquisition timeout (queue full)",
        )

    try:
        ctx = StageContext(run=run, stage=stage)
        last_message: str | None = None
        for _attempt in range(1 + stage.retry):
            try:
                return stage.fn(ctx)
            except Exception as exc:  # noqa: BLE001 —— 异常按 retry 重试
                last_message = str(exc)
        return StageResult(stage.name, "failed", message=last_message)
    finally:
        # LP 求解阶段：释放信号量槽位（无论成功/失败）
        if stage.name in LP_SOLVE_STAGES:
            release_lp_solve()


def run_dag(
    stages: list[Stage],
    run: RunContext,
    *,
    cancel_event: threading.Event | None = None,
) -> PipelineRun:
    """拓扑执行 DAG：Kahn 拓扑序 + 并行就绪阶段。

    算法：
    1. 构建邻接表（依赖 → 被依赖）+ 入度表；
    2. 循环取「就绪」阶段（入度 0 且未执行）→ 用 ThreadPoolExecutor 并行执行；
    3. 每阶段：先判 condition（False → skipped）；执行 fn(ctx)；异常时按 retry 重试；
    4. 结果写入 run.artifacts[stage.name]、StageResult 更新到 run.stages；
    5. 失败处理：optional → 标记 failed 继续；否则中止整体；
    6. 返回 PipelineRun（复用现有 dataclass）。

    ``cancel_event`` 可选：在每轮并行阶段开始前检查——已设置时，将所有
    pending（未执行）阶段标记为 ``cancelled``，``run.status = "cancelled"``，
    中止调度。取消是协作式的（LP 求解在 ``asyncio.to_thread`` 中无法安全中断），
    仅保证不再启动新阶段。
    """
    pipe_run = PipelineRun(run_id=f"pipe_{run.scenario_id}", scenario_id=run.scenario_id)
    pipe_run.stages = empty_stages()

    # STAGE_ORDER 中但不在 DAG 内的阶段 → skipped（保持向后兼容：可选阶段关闭时显示 skipped）
    dag_names = {s.name for s in stages}
    for name in STAGE_ORDER:
        if name not in dag_names:
            pipe_run.stages[name].status = "skipped"

    # 自定义 DAG 阶段（不在 STAGE_ORDER 中）→ 补 pending 条目，避免后续写 status 时 KeyError
    for s in stages:
        if s.name not in pipe_run.stages:
            pipe_run.stages[s.name] = StageResult(s.name)

    # 邻接表：stage_name → 依赖它的阶段列表；入度表：stage_name → 未完成依赖数
    dependents: dict[str, list[str]] = {s.name: [] for s in stages}
    in_degree: dict[str, int] = {}
    for s in stages:
        # 只统计同样在 DAG 内的依赖（外部依赖视为已满足）
        internal_deps = [d for d in s.depends_on if d in dependents]
        in_degree[s.name] = len(internal_deps)
        for d in internal_deps:
            dependents[d].append(s.name)

    done: set[str] = set()
    aborted = False

    while len(done) < len(stages) and not aborted:
        # 协作式取消检查点：每轮并行阶段开始前检查 cancel_event
        if cancel_event is not None and cancel_event.is_set():
            # 将所有未执行（pending/running）的 DAG 阶段标记为 cancelled
            for s in stages:
                if s.name not in done:
                    pipe_run.stages[s.name].status = "cancelled"
            pipe_run.status = "cancelled"
            logger.info("pipeline run cancelled", extra={"run_id": pipe_run.run_id})
            aborted = True
            break

        # 收集所有入度为 0 且未执行的就绪阶段
        ready = [s for s in stages if s.name not in done and in_degree[s.name] == 0]
        if not ready:
            # 存在环（或全部完成）→ 退出
            break

        # 按 STAGE_ORDER 确定派发顺序（并行阶段提交顺序确定性）
        ready.sort(key=lambda s: _stage_order_index(s.name))

        # 标记 running + 记录每阶段起始时间（用于耗时测量）
        stage_start: dict[str, float] = {}
        for s in ready:
            pipe_run.stages[s.name].status = "running"
            stage_start[s.name] = time.perf_counter()
            logger.info(
                "pipeline stage starting",
                extra={"run_id": pipe_run.run_id, "stage": s.name, "status": "running"},
            )

        # 并行执行本轮就绪阶段
        results: dict[str, StageResult] = {}
        workers = min(4, len(ready))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            future_map = {executor.submit(_execute_stage, s, run): s for s in ready}
            for future in as_completed(future_map):
                s = future_map[future]
                results[s.name] = future.result()

        # 主线程收集结果（线程安全），按 STAGE_ORDER 处理
        for s in ready:
            result = results[s.name]
            duration_s = round(time.perf_counter() - stage_start[s.name], 3)
            pipe_run.stages[s.name] = result
            done.add(s.name)
            run.artifacts[s.name] = result.artifacts

            # 阶段完成日志：含状态 + 耗时；失败/重试额外记 warning
            log_extra: dict[str, Any] = {
                "run_id": pipe_run.run_id,
                "stage": s.name,
                "status": result.status,
                "duration_s": duration_s,
            }
            # 可用信息：从 result message 提取 solver_time 提示（如有）
            if result.message and "solver_time_s" in result.message:
                log_extra["message"] = result.message
            if result.status in ("infeasible", "failed"):
                log_extra["attempt"] = 1 + s.retry
                log_extra["retry"] = s.retry
                logger.warning("pipeline stage failed", extra=log_extra)
            else:
                logger.info("pipeline stage completed", extra=log_extra)

            # 失败处理：optional → 继续；否则中止
            if result.status in ("infeasible", "failed") and not s.optional:
                pipe_run.status = "failed"
                pipe_run.error = f"{s.name}: {result.message}"
                aborted = True
                break
            # 释放下游入度
            for dep_name in dependents[s.name]:
                in_degree[dep_name] -= 1

        # 每轮阶段完成后持久化（lazy import 避免循环依赖）
        from orchestration.core.persistence import save_run

        save_run(pipe_run)

    if not aborted:
        # 检查是否全部完成（有环时 done < len(stages) 但不 aborted）
        pipe_run.status = "done" if len(done) == len(stages) else "failed"
        if pipe_run.status == "failed" and pipe_run.error is None:
            pipe_run.error = "DAG 存在环路或部分阶段无法调度"

    logger.info(
        "pipeline run completed",
        extra={"run_id": pipe_run.run_id, "status": pipe_run.status, "total_stages": len(stages)},
    )
    return pipe_run


def _build_default_dag(stages: PipelineStages) -> list[Stage]:
    """从现有 PipelineStages 开关构建 DAG（保持当前语义）。

    默认拓扑为线性链（保持向后兼容的执行顺序）：
    ```
    investment → operation → materialize → closed_loop → sensitivity → pareto
    ```
    closed_loop / sensitivity / pareto 由 PipelineStages 开关控制，关闭时不加入
    DAG（run_dag 会将其标为 skipped）。DAG 引擎本身支持并行分支——
    自定义 DAG 可通过 run_dag() 直接构建。
    """
    dag: list[Stage] = [
        Stage(
            "investment",
            lambda ctx: stage_investment(ctx.run.scenario_id, ctx.run.scenario_path),
        ),
        Stage(
            "operation",
            lambda ctx: stage_operation(ctx.run.scenario_id),
            depends_on=("investment",),
        ),
        Stage(
            "materialize",
            lambda ctx: stage_materialize(ctx.run.scenario_id, ctx.run.derived_dir),
            depends_on=("operation",),
        ),
    ]
    if stages.closed_loop:
        dag.append(
            Stage(
                "closed_loop",
                lambda ctx: stage_closed_loop(
                    ctx.run.scenario_id,
                    int(ctx.run.params.get("n_steps", 24)),
                    ctx.run.params.get("mode", "lp"),
                ),
                depends_on=("materialize",),
            )
        )
    if stages.sensitivity:
        last = "closed_loop" if stages.closed_loop else "materialize"
        dag.append(
            Stage(
                "sensitivity",
                lambda ctx: stage_sensitivity(ctx.run.scenario_id),
                depends_on=(last,),
            )
        )
    if stages.pareto:
        if stages.sensitivity:
            last = "sensitivity"
        elif stages.closed_loop:
            last = "closed_loop"
        else:
            last = "materialize"
        dag.append(
            Stage(
                "pareto",
                lambda ctx: stage_pareto(ctx.run.scenario_id),
                depends_on=(last,),
            )
        )
    return dag


def _derived_dir(scenario_id: str) -> Path:
    root = os.environ.get("THERMANEXUS_CONFIG_DIR", "data/derived")
    return Path(root) / scenario_id


def _results_dir(scenario_id: str) -> Path:
    d = _derived_dir(scenario_id)
    (d / "results").mkdir(parents=True, exist_ok=True)
    return d / "results"


def _write_artifact(scenario_id: str, name: str, payload: dict[str, Any]) -> str:
    path = _results_dir(scenario_id) / name
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(path)


def empty_stages() -> dict[str, StageResult]:
    """构造 STAGE_ORDER 的 pending 阶段表（端点与 run_pipeline 共用）。"""
    return {name: StageResult(name) for name in STAGE_ORDER}


def stage_investment(scenario_id: str, scenario_path: Path) -> StageResult:
    """阶段①投资 LP：run_full_optimize_pipeline + 落盘。"""
    result = run_full_optimize_pipeline(scenario_id, scenario_path=scenario_path)
    # TypedDict → 通用 dict：diagnosis/conflict_hints 键以动态值读取
    payload = cast(dict[str, Any], result)
    status = payload.get("status")
    if status not in ("ok", "optimal"):
        # T14 审查修复：planning（T12）无解分支已算好针对性诊断
        # （InfeasibleDiagnosis asdict：conflict/suggestion），优先透传，
        # 避免以空 conflict_hints 重新诊断退化为通用建议；diagnosis 缺失时
        # 才 fallback 旧路径（conflict_hints → diagnose_infeasible）。
        diagnosis = payload.get("diagnosis")
        if diagnosis and diagnosis.get("suggestion"):
            message = f"{diagnosis.get('conflict', '')}：{diagnosis['suggestion']}"
        else:
            diag = diagnose_infeasible(
                "investment", conflict_hints=payload.get("conflict_hints", [])
            )
            message = f"{diag.conflict}：{diag.suggestion}"
        return StageResult("investment", "infeasible", message=message)
    artifact = _write_artifact(
        scenario_id, f"investment_{scenario_id}.json", payload
    )
    return StageResult("investment", "ok", artifacts={"investment": artifact})


def stage_operation(scenario_id: str) -> StageResult:
    """阶段②运行 LP（consumes 投资解）：core/planning.run_operation_pipeline + 落盘。

    流程函数已下沉 core/planning（T16）；无解 → 诊断——同 stage_investment
    透传模式（优先 result 里的 diagnosis，缺失时 conflict_hints fallback）。
    """
    from orchestration.core.planning import run_operation_pipeline

    # run_operation_pipeline 已返回 dict[str, Any]——无需 cast
    payload = run_operation_pipeline(scenario_id)
    status = payload.get("status")
    if status not in ("ok", "optimal"):
        diagnosis = payload.get("diagnosis")
        if diagnosis and diagnosis.get("suggestion"):
            message = f"{diagnosis.get('conflict', '')}：{diagnosis['suggestion']}"
        else:
            diag = diagnose_infeasible(
                "operation", conflict_hints=payload.get("conflict_hints", [])
            )
            message = f"{diag.conflict}：{diag.suggestion}"
        return StageResult("operation", "infeasible", message=message)
    artifact = _write_artifact(
        scenario_id, f"operation_{scenario_id}.json", payload
    )
    return StageResult("operation", "ok", artifacts={"operation": artifact})


def stage_materialize(scenario_id: str, derived_dir: Path) -> StageResult:
    """阶段③derived 物化：懒物化（缺失→投资解+scenario 写盘）。"""
    from contracts import ScenarioModel
    from orchestration.core.assemble import ensure_derived

    try:
        scenario_file = derived_dir / "scenario.json"
        scenario = ScenarioModel.model_validate(
            json.loads(scenario_file.read_text(encoding="utf-8"))
        )
        ensure_derived(scenario, derived_dir)
    except FileNotFoundError as exc:
        return StageResult("materialize", "failed", message=str(exc))
    return StageResult("materialize", "ok", artifacts={"derived": str(derived_dir)})


def stage_closed_loop(scenario_id: str, n_steps: int, mode: str = "lp") -> StageResult:
    """阶段④MPC 闭环仿真（可选）：core/planning.run_mpc_closed_loop_pipeline + 落盘。

    异步流程经 ``asyncio.run`` 执行——run_pipeline 由端点经 ``asyncio.to_thread``
    承载（/pipeline/run），本阶段运行于无事件循环的工作线程，闭环内部 LP 求解
    的 ``asyncio.to_thread`` 在独立事件循环中工作。失败（缺场景/投资 LP 无解/
    MPC 步 LP 非 optimal）→ ``failed`` 带消息。
    """
    import asyncio

    from orchestration.core.planning import run_mpc_closed_loop_pipeline

    try:
        result = asyncio.run(run_mpc_closed_loop_pipeline(scenario_id, n_steps, mode))
    except Exception as exc:  # noqa: BLE001 —— 闭环失败 → failed（带消息）
        return StageResult("closed_loop", "failed", message=str(exc))
    artifact = _write_artifact(
        scenario_id, f"closed_loop_{scenario_id}.json", result
    )
    return StageResult("closed_loop", "ok", artifacts={"closed_loop": artifact})


def run_pipeline(
    scenario_id: str,
    stages: PipelineStages,
    *,
    n_steps: int = 24,
    mode: str = "lp",
) -> PipelineRun:
    """按 STAGE_ORDER 执行启用的阶段；任一 infeasible/failed 中止。

    内部改用 DAG 引擎（run_dag）：investment → operation → materialize →
    closed_loop，sensitivity/pareto 可选分支。签名与返回值不变（向后兼容）。

    取消机制：创建 ``threading.Event`` 注册到 ``CANCEL_EVENTS``，
    ``request_cancel`` 可通过 run_id 触发。运行结束后（无论成败）清理注册。
    关键节点（开始 / 阶段完成 / 终态）通过 ``save_run`` 持久化到磁盘，
    服务重启后可恢复（lazy import 避免循环依赖）。
    """
    from orchestration.core.persistence import save_run

    derived_dir = _derived_dir(scenario_id)
    run = RunContext(
        scenario_id=scenario_id,
        scenario_path=derived_dir / "scenario.json",
        derived_dir=derived_dir,
        params={
            "n_steps": n_steps,
            "mode": mode,
            "sensitivity": stages.sensitivity,
            "pareto": stages.pareto,
            "closed_loop": stages.closed_loop,
        },
    )
    dag = _build_default_dag(stages)

    # 创建取消事件并注册（run_dag 在每轮阶段前检查；finally 清理）
    event = threading.Event()
    # run_id 由 run_dag 内部构造（f"pipe_{scenario_id}"）——此处预构造以注册
    run_id = f"pipe_{scenario_id}"
    CANCEL_EVENTS[run_id] = event
    try:
        # 运行开始前持久化（status="running"）
        pre_run = PipelineRun(
            run_id=run_id,
            scenario_id=scenario_id,
            status="running",
            stages=empty_stages(),
        )
        save_run(pre_run)
        result = run_dag(dag, run, cancel_event=event)
        # 终态持久化（覆盖 run_dag 中轮间保存的中间态）
        save_run(result)
        return result
    finally:
        CANCEL_EVENTS.pop(run_id, None)


def stage_sensitivity(scenario_id: str) -> StageResult:
    """阶段⑤敏感性（可选）：core/planning.run_sensitivity_sweep + 落盘。

    默认扫描贴现率 ±2pp（discount_rate 是投资 LP 的主要经济杠杆，与
    /sensitivity 端点测试同参）。失败由 run_pipeline 外层捕获 → failed。
    """
    from orchestration.core.planning import run_sensitivity_sweep

    result = run_sensitivity_sweep(
        scenario_id,
        param_path="economic.discount_rate",
        values=[0.03, 0.05, 0.07],
    )
    artifact = _write_artifact(
        scenario_id, f"sensitivity_{scenario_id}.json", result
    )
    return StageResult("sensitivity", "ok", artifacts={"sensitivity": artifact})


def stage_pareto(scenario_id: str, n_points: int = 5) -> StageResult:
    """阶段⑥Pareto（可选）：core/planning.run_pareto_pipeline + 落盘。"""
    from orchestration.core.planning import run_pareto_pipeline

    result = run_pareto_pipeline(scenario_id, n_points)
    artifact = _write_artifact(
        scenario_id, f"pareto_{scenario_id}.json", result
    )
    return StageResult("pareto", "ok", artifacts={"pareto": artifact})
