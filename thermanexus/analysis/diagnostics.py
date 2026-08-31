"""能效诊断——LP 结果的约束违反、热源利用率、异常检测。

纯函数：接受 SolveResult + Config + 可选的 source_output，返回
DiagnosticReport。零 Pyomo 依赖。消费方：API 层与前端 DiagnosticsPanel。

诊断内容
--------
1. 约束违反：从 ``solve_result.slack_report`` 提取非零松弛量。
2. 热源利用率：对比实际出力与设计容量，检测低/过利用。
3. 管网热损：placeholder（需管网物理模型参数，由调用层补充）。
4. 异常汇总：将上述信号聚合为 ``Anomaly`` 列表。

参考文献
--------
- 接口契约：``docs/superpowers/specs/2026-07-30-competition-differentiation-design.md``
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from thermanexus.optimization.solver import SolveResult

# Thresholds for anomaly detection
_UNDER_UTILIZED_THRESHOLD = 0.3  # < 30% → under-utilized
_OVER_UTILIZED_THRESHOLD = 0.95  # > 95% → over-utilized
_VIOLATION_EPS = 1e-6  # slack below this is considered zero


# ---------------------------------------------------------------------------
# Report dataclasses
# ---------------------------------------------------------------------------


@dataclass
class Violation:
    """Single constraint violation record.

    Attributes
    ----------
    constraint_name : str
        Name of the violated constraint (from slack_report key).
    timestep : int | None
        Timestep index if applicable, else ``None``.
    zone : str | None
        Zone identifier if applicable, else ``None``.
    severity : float
        Absolute magnitude of the violation (slack value).
    """

    constraint_name: str
    timestep: int | None
    zone: str | None
    severity: float


@dataclass
class Anomaly:
    """Detected anomaly in dispatch results.

    Attributes
    ----------
    device_type : str
        ``"source"``, ``"storage"``, or ``"pipe"``.
    device_id : str
        Device identifier.
    anomaly_type : str
        ``"under_utilized"``, ``"over_utilized"``, or ``"constraint_violation"``.
    description : str
        Human-readable description.
    severity : float
        Severity score in [0, 1] — higher is more severe.
    """

    device_type: str
    device_id: str
    anomaly_type: str
    description: str
    severity: float


@dataclass
class DiagnosticReport:
    """Complete diagnostic report for a solved dispatch.

    Attributes
    ----------
    constraint_violations : list[Violation]
        Non-zero slack constraints.
    source_utilization : dict[str, float]
        Mapping ``source_id → utilization [0, 1]``.
    network_efficiency : float
        Network delivery efficiency [0, 1].  Placeholder until pipe
        loss model is integrated.
    anomalies : list[Anomaly]
        Aggregated anomalies sorted by severity (descending).
    """

    constraint_violations: list[Violation]
    source_utilization: dict[str, float]
    network_efficiency: float
    anomalies: list[Anomaly]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def diagnose_dispatch(
    solve_result: SolveResult,
    scenario: object,
    source_output: dict[str, float] | None = None,
    lp_hours: int | None = None,
) -> DiagnosticReport:
    """能效诊断——约束违反、热源利用率、管网热损。

    纯函数：从 ``solve_result`` 提取对偶值/松弛量，从 ``scenario`` 提取
    设计参数，对比实际利用率。``source_output`` 由调用层从求解后的
    model 中提取（``{source_id: total_output_mwh}``）。

    Parameters
    ----------
    solve_result : SolveResult
        LP 求解结果，提供 ``slack_report`` 用于约束违反检测。
    scenario : Config
        顶层配置对象，用于提取热源设计容量。
    source_output : dict[str, float] | None, optional
        ``{source_id: total_output_mwh}`` — 各热源总供热量 [MWh]。
        若为 ``None``，则跳过利用率分析。
    lp_hours : int | None, optional
        实际 LP 时间步数。用于计算热源利用率分母（``cap_mw * lp_hours``）。
        若为 ``None``，则尝试从 ``scenario`` 推断 ``scenario.T``；
        其次从 ``scenario.temporal.heating_season`` 计算实际采暖季小时数；
        最终 fallback 为 2880（120 天典型采暖季）。

    Returns
    -------
    DiagnosticReport
    """
    # 计算实际 LP 时间范围
    if lp_hours is None:
        try:
            lp_hours = len(list(scenario.T))  # type: ignore[attr-defined]
        except Exception:
            lp_hours = _hours_from_season(scenario)
        if lp_hours is None:
            # 兜底：从 default_optimization.yaml 读取典型采暖季小时数
            from thermanexus.optimization._default_params import get_default_params
            _defaults = get_default_params()
            lp_hours = int(_defaults["diagnostics"]["default_lp_hours"])

    violations = _extract_violations(solve_result)
    utilization: dict[str, float] = {}
    anomalies: list[Anomaly] = []

    if source_output:
        utilization, anomalies = _analyze_utilization(scenario, source_output, lp_hours)

    return DiagnosticReport(
        constraint_violations=violations,
        source_utilization=utilization,
        network_efficiency=0.85,  # placeholder — pipe loss model TBD
        anomalies=anomalies,
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _hours_from_season(scenario: object) -> int | None:
    """从 ``scenario.temporal.heating_season`` 计算采暖季小时数。

    ``heating_season.start`` / ``end`` 为 ``"MM-DD"`` 格式日期字符串。
    若解析失败或 ``temporal`` 不存在，返回 ``None``。
    """
    temporal = getattr(scenario, "temporal", None)
    if temporal is None:
        return None
    season = getattr(temporal, "heating_season", None)
    if season is None:
        return None
    try:
        start = datetime.strptime(season.start, "%m-%d")
        end = datetime.strptime(season.end, "%m-%d")
    except (AttributeError, TypeError, ValueError):
        return None
    # 采暖季可能跨年（如 11-15 → 03-15），end <= start 时年份 +1。
    if end <= start:
        end = end.replace(year=start.year + 1)
    days = (end - start).days
    if days <= 0:
        return None
    return days * 24


def _extract_violations(solve_result: SolveResult) -> list[Violation]:
    """从 ``slack_report`` 提取非零松弛约束。"""
    violations: list[Violation] = []
    slack = solve_result.slack_report
    if not slack:
        return violations
    for key, value in slack.items():
        if abs(value) > _VIOLATION_EPS:
            violations.append(
                Violation(
                    constraint_name=key,
                    timestep=None,
                    zone=None,
                    severity=abs(value),
                )
            )
    return violations


def _analyze_utilization(
    scenario: object,
    source_output: dict[str, float],
    lp_hours: int = 2880,
) -> tuple[dict[str, float], list[Anomaly]]:
    """分析热源利用率，检测低/过利用异常。

    从 ``scenario.techno_economic.source_params`` 读取 ``max_load_mw``，
    使用实际 LP 时间范围（``lp_hours``）计算利用率::

        utilization = total_output_mwh / (max_load_mw * lp_hours)

    Parameters
    ----------
    lp_hours : int
        LP 时间步数，用作利用率计算的分母。默认 2880（120 天典型采暖季）。

    Returns
    -------
    (utilization, anomalies) : tuple
    """
    utilization: dict[str, float] = {}
    anomalies: list[Anomaly] = []

    te_hours = float(lp_hours)

    _te = getattr(scenario, "techno_economic", None)
    src_params = getattr(_te, "source_params", None) if _te is not None else None

    for src_id, output_mwh in source_output.items():
        # 兜底：从 default_optimization.yaml 读取默认热源容量
        from thermanexus.optimization._default_params import get_default_params
        _defaults = get_default_params()
        cap_mw = float(_defaults["diagnostics"]["default_source_capacity_mw"])
        if src_params is not None:
            sp = src_params.get(src_id) if isinstance(src_params, dict) else None
            if sp is not None:
                cap_mw = float(getattr(sp, "max_load_mw", 100.0))

        max_mwh = cap_mw * te_hours
        util = min(output_mwh / max_mwh, 1.0) if max_mwh > 0 else 0.0
        utilization[src_id] = util

        if util < _UNDER_UTILIZED_THRESHOLD:
            anomalies.append(
                Anomaly(
                    device_type="source",
                    device_id=src_id,
                    anomaly_type="under_utilized",
                    description=f"利用率 {util:.1%} 低于 30%",
                    severity=1.0 - util,
                )
            )
        elif util > _OVER_UTILIZED_THRESHOLD:
            anomalies.append(
                Anomaly(
                    device_type="source",
                    device_id=src_id,
                    anomaly_type="over_utilized",
                    description=f"利用率 {util:.1%} 超过 95%",
                    severity=util,
                )
            )

    return utilization, anomalies
