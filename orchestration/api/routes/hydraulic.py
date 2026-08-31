"""POST /hydraulic — per-pipe hydraulic validation (one-shot, S1 T6).

Runs the investment LP, extracts the resulting pipe flows from the
explicit pipe-segment flow variables (``model.q_plus`` / ``model.q_minus``,
S1 D57), then calls the Hardy-Cross hydraulic post-check
(:func:`thermanexus.physics.network.check_hydraulic_feasibility`) to
verify velocity / pressure / return-temperature constraints on every
pipe.  Returns a structured :class:`HydraulicResult` (red/green per pipe
+ pressure-drop / pump-power / velocity report).

S1 T6（spec §3.5）：反馈环已降级——无迭代帧、无收敛动画；``/hydraulic``
与 ``/hydraulic/stream`` 均为**一次后验**。水力校核以**逐管索引 P** 为
key（``flows_mw: dict[int, float]``，与 ``model._pipe_defs`` 按序对齐——
同 from/to 多管可逐管校核，spec P1-3）。
"""

from __future__ import annotations

import logging
from collections.abc import Generator
from dataclasses import dataclass
from typing import Any, cast

import pyomo.environ as pyo
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from contracts import PipeDef
from orchestration.api.routes._paths import scenario_path
from orchestration.api.schemas import (
    HydraulicRequest,
    HydraulicResult,
    HydraulicStreamRequest,
    PipeFlowResult,
)
from thermanexus.physics.network import HydraulicCheckReport, PipeViolation

logger = logging.getLogger(__name__)

router = APIRouter(tags=["hydraulic"])

# 包络节点失衡警告阈值（审查 2026-08-08 §2.2）：最大节点失衡 > 5% 总吞吐
# 时在报告注记警告——逐管峰值不同时发生（包络混叠）的量化边界。
_ENVELOPE_IMBALANCE_TOL = 0.05


def _pyo_value(var: object) -> float:
    """Pyomo 变量取值——未初始化（手工构造模型/测试）按 0 处理。"""
    return pyo.value(var, exception=False) or 0.0


@dataclass
class _HydraulicOutcome:
    """一次后验的产物——结果 + 投资 LP 求解耗时（stream 帧上报用）。"""

    result: HydraulicResult
    solver_time_s: float


def _extract_pipe_flows(model: pyo.ConcreteModel) -> dict[int, float]:
    """Extract per-pipe design flows [MW] from the solved model.

    S1 T6 后验口径：取全时序 q⁺+q⁻ 的**峰值吞吐**（设计工况）——逐管索引
    P（与 ``model._pipe_defs`` 按序对齐）。流速可行性按设计流量校核
    （t0 快照无意义：投资 LP 跨区流峰值在极寒小时，见 T4 对向流正则后
    q⁺/q⁻ 互斥，总吞吐即净流量级）。``model._pipe_defs`` 与 ``model.P``
    按序对齐（_base_model 注入，非 zone 管段已过滤）。
    """
    pipe_defs: list[PipeDef] = getattr(model, "_pipe_defs", None) or []
    flows: dict[int, float] = {}
    for p in model.P:
        if p >= len(pipe_defs):
            continue
        if not hasattr(model, "q_plus") or len(model.T) == 0:
            flows[p] = 0.0
            continue
        flows[p] = max(
            (pyo.value(model.q_plus[t, p]) or 0.0)
            + (pyo.value(model.q_minus[t, p]) or 0.0)
            for t in model.T
        )
    return flows


def _extract_peak_hour_snapshot(model: pyo.ConcreteModel) -> dict[int, float]:
    """提取"最恶劣真实时刻"逐管流量快照 [MW]——压力/扬程校核输入。

    审查 2026-08-08 §2.2：包络（``_extract_pipe_flows``）为逐管独立峰值、
    不同时发生 → 节点层必然失衡，压力/扬程对虚构态校核无意义（54-zone
    负压 −90.5 bar 根因）。快照取峰值源出力小时（Σ 全管吞吐 q⁺+q⁻ 最大的
    t）该时刻逐管净流——真实时刻、节点层守恒。

    返回 ``dict[int, float]``（逐管索引 P，与 ``model._pipe_defs`` 按序
    对齐）——**带符号**：q⁺−q⁻（T4 对向流互斥后即净流；负值 = 反向输送，
    节点平衡语义保留）。吞吐并列峰值取最小 t（确定性）。
    """
    pipe_defs: list[PipeDef] = getattr(model, "_pipe_defs", None) or []
    if not hasattr(model, "q_plus") or len(model.T) == 0:
        return {}

    throughput = {
        t: sum(
            _pyo_value(model.q_plus[t, p]) + _pyo_value(model.q_minus[t, p])
            for p in model.P
            if p < len(pipe_defs)
        )
        for t in model.T
    }
    if not throughput:
        return {}
    t_star = max(throughput, key=lambda t: (throughput[t], -t))
    return {
        p: _pyo_value(model.q_plus[t_star, p]) - _pyo_value(model.q_minus[t_star, p])
        for p in model.P
        if p < len(pipe_defs)
    }


def _envelope_node_imbalance(
    model: pyo.ConcreteModel,
) -> tuple[float, float]:
    """包络 vs 峰值小时快照的节点净流最大偏移 [MW] + 包络总吞吐 [MW]。

    逐管取各自峰值时刻的有符号流量（q⁺−q⁻ @ argmax t）得包络节点净流
    env_net(n)；峰值源出力小时（Σ q⁺+q⁻ 最大）快照得 snap_net(n)。节点
    净流（出−入）本身承载源/荷注入，任何时刻均非零——故"失衡"以**包络与
    快照的净流偏移**度量：真实时刻混叠程度，即"逐管峰值不同时发生"的
    量化（全部管同小时峰值 → 偏移 0）。返回 (最大偏移, Σ|包络有符号流|)。
    """
    pipe_defs: list[PipeDef] = getattr(model, "_pipe_defs", None) or []
    if not hasattr(model, "q_plus") or len(model.T) == 0:
        return 0.0, 0.0

    def _throughput(t: object, p: int) -> float:
        return _pyo_value(model.q_plus[t, p]) + _pyo_value(model.q_minus[t, p])

    throughput = {
        t: sum(
            _throughput(t, p)
            for p in model.P
            if p < len(pipe_defs)
        )
        for t in model.T
    }
    if not throughput:
        return 0.0, 0.0
    t_star = max(throughput, key=lambda t: (throughput[t], -t))

    def _signed_flow(p: int, t: object) -> float:
        return _pyo_value(model.q_plus[t, p]) - _pyo_value(model.q_minus[t, p])

    def _node_nets(hours: dict[int, object]) -> tuple[dict[str, float], float]:
        net: dict[str, float] = {}
        total = 0.0
        for p in model.P:
            if p >= len(pipe_defs):
                continue
            pd = pipe_defs[p]
            s = _signed_flow(p, hours[p])
            net[pd.from_zone] = net.get(pd.from_zone, 0.0) + s
            net[pd.to_zone] = net.get(pd.to_zone, 0.0) - s
            total += abs(s)
        return net, total

    snap_net, _ = _node_nets(dict.fromkeys(model.P, t_star))
    env_hours = {
        p: max(
            model.T,
            key=lambda t: (_throughput(t, p), -t),
        )
        for p in model.P
        if p < len(pipe_defs)
    }
    env_net, total = _node_nets(env_hours)
    nodes = set(snap_net) | set(env_net)
    max_shift = max(
        (abs(env_net.get(n, 0.0) - snap_net.get(n, 0.0)) for n in nodes),
        default=0.0,
    )
    return max_shift, total


def _merge_hydraulic_reports(
    env_report: HydraulicCheckReport,
    snap_report: HydraulicCheckReport,
    *,
    max_imbalance_mw: float = 0.0,
    total_flow_mw: float = 0.0,
) -> HydraulicCheckReport:
    """包络/快照两次后验合并——压力/扬程取快照，流速/温度/热损取包络。

    审查 2026-08-08 §2.2：流速校核保留包络（定径语义——投资按全时序
    峰值定径），压力/扬程改用峰值源出力小时快照（真实时刻、节点守恒）——
    包络态压力对虚构流场无意义，负压 −90.5 bar 即此口径问题。

    违规并集：包络的 velocity_high/velocity_low/return_temp_low + 快照的
    pressure_low/head_exceeded。``max_imbalance_mw``/``total_flow_mw`` 为
    包络节点失衡量（``_envelope_node_imbalance`` 输出）——> 5% 时注记
    失衡警告。
    """
    env_keep = [
        v for v in env_report.violating_pipes
        if v.violation_type in ("velocity_high", "velocity_low", "return_temp_low")
    ]
    snap_keep = [
        v for v in snap_report.violating_pipes
        if v.violation_type in ("pressure_low", "head_exceeded")
    ]
    violations = env_keep + snap_keep

    notes = list(env_report.notes) + list(snap_report.notes)
    notes.append(
        "口径注记：流速/温度/热损按全时序逐管峰值包络校核（定径语义、"
        "保守）——包络峰值不同时发生，逐管峰值不可直接求和；压力/扬程按"
        "峰值源出力小时快照校核（真实时刻、节点层守恒）。",
    )
    if total_flow_mw > 0 and max_imbalance_mw / total_flow_mw > _ENVELOPE_IMBALANCE_TOL:
        notes.append(
            f"包络节点失衡警告：逐管峰值与峰值小时快照的节点净流最大偏移"
            f" {max_imbalance_mw:.1f} MW（包络总吞吐 {total_flow_mw:.1f} MW，"
            f"{max_imbalance_mw / total_flow_mw * 100:.1f}%）——逐管峰值"
            "不同时发生所致，压力/扬程以快照为准。",
        )

    return HydraulicCheckReport(
        is_feasible=len(violations) == 0,
        max_velocity_m_s=env_report.max_velocity_m_s,
        min_node_pressure_bar=snap_report.min_node_pressure_bar,
        critical_path=snap_report.critical_path,
        required_pump_head_bar=snap_report.required_pump_head_bar,
        pump_power_kw=env_report.pump_power_kw,
        violating_pipes=violations,
        node_pressures_bar=snap_report.node_pressures_bar,
        pipe_velocities_m_s=env_report.pipe_velocities_m_s,
        pipe_flows_kg_s=env_report.pipe_flows_kg_s,
        iterations=snap_report.iterations,
        residual=snap_report.residual,
        residual_kg_s=snap_report.residual_kg_s,
        flow_scale_kg_s=snap_report.flow_scale_kg_s,
        pipe_outlet_temps_c=env_report.pipe_outlet_temps_c,
        node_temps_c=env_report.node_temps_c,
        pipe_heat_loss_kw=env_report.pipe_heat_loss_kw,
        total_heat_loss_kw=env_report.total_heat_loss_kw,
        min_return_temp_c=env_report.min_return_temp_c,
        notes=notes,
    )


def _report_to_pipe_results(
    report: HydraulicCheckReport,
    pipes: list[PipeDef],
    flows_mw: dict[int, float],
) -> list[PipeFlowResult]:
    """Map a HydraulicCheckReport + flows to per-pipe ``PipeFlowResult`` rows.

    S1 T6：报告与 flows 均以**管段索引**为 key——``pipes`` 列表（与
    ``model._pipe_defs`` 对齐）逐行映射，同 from/to 多管各占一行。
    """
    violation_by_pipe: dict[int, PipeViolation] = {}
    for v in report.violating_pipes:
        if v.pipe is not None:
            violation_by_pipe[v.pipe] = v

    pipe_results: list[PipeFlowResult] = []
    for p, pd in enumerate(pipes):
        vel = report.pipe_velocities_m_s.get(p, 0.0)
        outlet_t = report.pipe_outlet_temps_c.get(p, 0.0)
        loss_kw = report.pipe_heat_loss_kw.get(p, 0.0)
        diam_mm = pd.diameter_mm

        # Pressure drop = node pressure difference across the pipe [bar].
        p_from = report.node_pressures_bar.get(pd.from_zone, 0.0)
        p_to = report.node_pressures_bar.get(pd.to_zone, 0.0)
        dp_bar = abs(p_from - p_to)

        viol = violation_by_pipe.get(p)
        is_violating = viol is not None

        pipe_results.append(PipeFlowResult(
            from_zone=pd.from_zone,
            to_zone=pd.to_zone,
            flow_mw=flows_mw.get(p, 0.0),
            velocity_m_s=vel,
            pressure_drop_bar=dp_bar,
            outlet_temp_c=outlet_t,
            heat_loss_kw=loss_kw,
            diameter_mm=diam_mm,
            is_violating=is_violating,
            violation_type=viol.violation_type if viol else None,
            suggestion=viol.suggestion if viol else "",
        ))
    return pipe_results


def _report_to_result(
    scenario_id: str,
    report: HydraulicCheckReport,
    pipes: list[PipeDef],
    flows_mw: dict[int, float],
) -> HydraulicResult:
    """Map a HydraulicCheckReport to the API HydraulicResult schema."""
    return HydraulicResult(
        scenario_id=scenario_id,
        pipes=_report_to_pipe_results(report, pipes, flows_mw),
        critical_path=report.critical_path,
        total_pump_power_kw=report.pump_power_kw,
        is_feasible=report.is_feasible,
        required_pump_head_bar=report.required_pump_head_bar,
        max_velocity_m_s=report.max_velocity_m_s,
        min_node_pressure_observed_bar=report.min_node_pressure_bar,
        total_heat_loss_kw=report.total_heat_loss_kw,
        min_return_temp_c=report.min_return_temp_c,
        iterations=report.iterations,
        residual=report.residual,
        residual_kg_s=report.residual_kg_s,
        notes=report.notes,
    )


def _run_hydraulic_pipeline(
    scenario_id: str,
    solver_timeout_s: int = 600,
    velocity_limit_m_s: float | None = None,
) -> _HydraulicOutcome:
    """Run investment LP -> extract flows -> hydraulic check (one-shot).

    S1 T6：一次后验——无迭代帧。返回 :class:`_HydraulicOutcome`
    （HydraulicResult 红绿 + 报告 + 求解耗时）。

    ``velocity_limit_m_s``：``None``（默认）→ 逐管按
    ``contracts.pipe_physics.v_max_dual_index`` 判定——与 LP vel_cap
    同源（审查 F9，2026-08-08）；显式 float → 全局覆盖（向后兼容）。
    """
    from thermanexus.data.pipeline import run_scenario_pipeline
    from thermanexus.optimization.investment import solve_investment
    from thermanexus.physics.network import (
        HydraulicInput,
        check_hydraulic_feasibility,
    )

    path = scenario_path(scenario_id)
    if not path.exists():
        raise FileNotFoundError(f"Scenario '{scenario_id}' not found")

    # 1. Load scenario -> build investment LP -> solve
    # Task 4 评审修复：统一入口 solve_investment（峰值流量下限全端点同口径）。
    # 超时透传原 solver_timeout_s（默认 600）；return_model=True 取回已求解
    # 模型供 _pipe_defs / _extract_pipe_flows 提取。
    pipeline_result = run_scenario_pipeline(
        scenario_id=scenario_id,
        scenario_path=path,
    )
    config = pipeline_result.config

    inv_result, inv_model = cast(
        tuple[Any, Any],
        solve_investment(
            config,
            pipeline_result.model_input,
            peak_day_model_input=pipeline_result.peak_day_model_input,
            solver_timeout_s=solver_timeout_s,
            threads=None,
            return_model=True,
        ),
    )

    if inv_result.status != "optimal":
        raise HTTPException(
            status_code=500,
            detail=(
                f"Investment LP status '{inv_result.status}' — "
                "cannot extract pipe flows for hydraulic check.",
            ),
        )

    # 2. Extract per-pipe design flows (index-aligned with _pipe_defs)
    pipes: list[PipeDef] = getattr(inv_model, "_pipe_defs", None) or []
    flows_mw = _extract_pipe_flows(inv_model)

    # 3. Build HydraulicInput from config + flows (逐管索引 P)
    supply_temp = config.network_params.supply_temp_C
    return_temp = config.network_params.return_temp_C
    heat_loss_coef = (
        config.network_params.heat_loss_coefficient_W_per_mK_default
    )

    def _make_input(flows: dict[int, float]) -> HydraulicInput:
        return HydraulicInput(
            pipes=pipes,
            flows_mw=flows,
            supply_temp_c=supply_temp,
            return_temp_c=return_temp,
            pump_max_head_m=config.spatial.network.pump_max_head_m,
            pump_efficiency=config.spatial.network.pump_efficiency,
            heat_loss_coeff_w_per_mk=heat_loss_coef,
            max_velocity_m_s=velocity_limit_m_s,
        )

    # 4. 两次后验（审查 2026-08-08 §2.2 口径修复）：流速/温度/热损按包络
    #    （定径语义）；压力/扬程按峰值源出力小时快照（真实时刻、节点守恒）。
    snapshot_mw = _extract_peak_hour_snapshot(inv_model) or flows_mw
    env_report = check_hydraulic_feasibility(_make_input(flows_mw))
    snap_report = check_hydraulic_feasibility(_make_input(snapshot_mw))
    max_imb_mw, total_flow_mw = _envelope_node_imbalance(inv_model)
    report = _merge_hydraulic_reports(
        env_report,
        snap_report,
        max_imbalance_mw=max_imb_mw,
        total_flow_mw=total_flow_mw,
    )

    # 5. Map HydraulicCheckReport -> HydraulicResult
    result = _report_to_result(scenario_id, report, pipes, flows_mw)
    return _HydraulicOutcome(result=result, solver_time_s=inv_result.solver_time_s)


@router.post("", response_model=HydraulicResult)
async def hydraulic(req: HydraulicRequest) -> HydraulicResult:
    """Run investment LP then per-pipe hydraulic feasibility check.

    Returns flow, velocity, pressure drop, outlet temperature, heat
    loss, and violation status for every pipe in the network, plus the
    hydraulic report summary (required pump head / max velocity / min
    node pressure / heat loss).
    """
    try:
        return _run_hydraulic_pipeline(req.scenario_id).result
    except HTTPException:
        raise
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Hydraulic check failed: {str(e)}",
        ) from e


@router.post("/stream")
def stream_hydraulic(req: HydraulicStreamRequest) -> StreamingResponse:
    """Stream the one-shot hydraulic validation as NDJSON (single frame).

    S1 T6（spec P1-2 钉死）：反馈环已降级——**单帧 NDJSON，无迭代帧**::

        {"type":"start", "scenarioId", "pipeCount", "elapsedS"}
        {"type":"iteration", "iteration": 0, "solveTimeS", "pipes": [PipeFlowResult...],
         "isFeasible", "elapsedS"}
        {"type":"done", "isFeasible", "totalPumpPowerKw", "criticalPath",
         "iterations": 1, "elapsedS"}
        {"type":"error", "message"}

    迭代 0 即最终帧：一次投资 LP 求解 + 一次 Hardy-Cross 后验。
    """
    def _gen() -> Generator[str, None, None]:
        import json
        import time

        t0 = time.perf_counter()

        def _line(obj: dict[str, Any]) -> str:
            return json.dumps(obj, ensure_ascii=False) + "\n"

        try:
            path = scenario_path(req.scenario_id)
            if not path.exists():
                yield _line({
                    "type": "error",
                    "message": f"Scenario '{req.scenario_id}' not found",
                })
                return

            outcome = _run_hydraulic_pipeline(
                req.scenario_id,
                solver_timeout_s=req.solver_timeout_s,
                velocity_limit_m_s=req.velocity_limit_m_s,
            )
            result = outcome.result

            # 注：``start`` 事件在投资 LP 求解完成后才发射——语义名不副实
            # （真正的 start 在 _run_hydraulic_pipeline 内部，含 solve）。
            # 前端仅用 pipeCount 初始化渲染，忽略 start 的顺序无害；移前需
            # 额外先读 config 预取管段数（重复解析），不值得——保持现状。
            yield _line({
                "type": "start",
                "scenarioId": req.scenario_id,
                "pipeCount": len(result.pipes),
                "elapsedS": round(time.perf_counter() - t0, 2),
            })

            yield _line({
                "type": "iteration",
                "iteration": 0,
                "solveTimeS": round(outcome.solver_time_s, 2),
                "pipes": [p.model_dump(by_alias=True) for p in result.pipes],
                "isFeasible": result.is_feasible,
                "elapsedS": round(time.perf_counter() - t0, 2),
            })

            yield _line({
                "type": "done",
                "isFeasible": result.is_feasible,
                "totalPumpPowerKw": round(result.total_pump_power_kw, 2),
                "criticalPath": list(result.critical_path),
                "iterations": 1,
                "requiredPumpHeadBar": result.required_pump_head_bar,
                "maxVelocityMS": result.max_velocity_m_s,
                "minNodePressureObservedBar": result.min_node_pressure_observed_bar,
                "totalHeatLossKw": result.total_heat_loss_kw,
                "minReturnTempC": result.min_return_temp_c,
                "residual": result.residual,
                "residualKgS": result.residual_kg_s,
                "notes": result.notes,
                "elapsedS": round(time.perf_counter() - t0, 2),
            })
        except Exception as exc:  # never hang the client
            logger.exception("hydraulic stream failed")
            yield _line({"type": "error", "message": str(exc)})

    return StreamingResponse(
        _gen(), media_type="application/x-ndjson",
    )
