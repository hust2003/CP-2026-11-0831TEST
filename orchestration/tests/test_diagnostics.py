"""orchestration.core.diagnostics — 无解诊断测试。"""

from __future__ import annotations

from orchestration.core.diagnostics import InfeasibleDiagnosis, diagnose_infeasible


def test_diagnose_infeasible_budget_carbon_conflict() -> None:
    """碳排上限 + 投资预算冲突 → 冲突描述与可操作建议。"""
    diag = diagnose_infeasible(
        stage="investment",
        conflict_hints=["budget", "carbon_cap"],
    )
    assert isinstance(diag, InfeasibleDiagnosis)
    assert diag.status == "infeasible"
    assert diag.conflict
    assert "预算" in diag.suggestion or "碳" in diag.suggestion
    assert diag.suggestion  # 非空建议


def test_diagnose_infeasible_source_capacity() -> None:
    """热源容量不足 → 针对性建议。"""
    diag = diagnose_infeasible(
        stage="investment",
        conflict_hints=["source_capacity"],
    )
    assert "热源" in diag.conflict
    assert diag.suggestion


def test_diagnose_infeasible_unknown_hints() -> None:
    """未知冲突线索 → 通用降级建议，不崩溃。"""
    diag = diagnose_infeasible(stage="investment", conflict_hints=[])
    assert diag.status == "infeasible"
    assert diag.suggestion


def test_diagnose_infeasible_stage_in_conflict_prefix() -> None:
    """T12 审查：stage 参数拼进 conflict 前缀（多阶段编排定位用）。"""
    diag = diagnose_infeasible(stage="operation", conflict_hints=["pipe_flow"])
    assert diag.conflict.startswith("[operation]")
    assert "管网" in diag.conflict
    diag2 = diagnose_infeasible(stage="investment", conflict_hints=[])
    assert diag2.conflict.startswith("[investment]")


def test_diagnose_infeasible_conflict_hint_keys_exported() -> None:
    """T12 审查：合法 hint 键集合导出——路由层 map 引用防漂移。"""
    from orchestration.core.diagnostics import CONFLICT_HINT_KEYS

    assert frozenset(
        {"budget", "carbon_cap", "source_capacity", "demand_peak", "pipe_flow"}
    ) == CONFLICT_HINT_KEYS
