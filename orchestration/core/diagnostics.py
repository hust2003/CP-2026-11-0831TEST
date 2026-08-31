"""orchestration.core.diagnostics — LP 无解诊断与可操作建议（spec §4 ⑥）。

从现有 optimize 路由的「投资 LP 无解诊断」提升为正式能力（commit 436056d
雏形），输出 shape 保持兼容：status + conflict + suggestion。
"""

from __future__ import annotations

from dataclasses import dataclass

_CONFLICT_HINTS = {
    "budget": "投资预算约束",
    "carbon_cap": "碳排上限约束",
    "source_capacity": "热源容量约束",
    "demand_peak": "峰值负荷约束",
    "pipe_flow": "管网输送能力约束",
}

_SUGGESTIONS = {
    "budget": "建议提高投资预算，或削减候选源规模/改用更经济的技术组合",
    "carbon_cap": "建议提高碳预算，或引入绿电/生物质等低碳源（成本上升）",
    "source_capacity": "建议引入更多热源候选，或考虑需求侧响应降低峰值负荷",
    "demand_peak": "建议降低设计热指标或增加热源总容量（峰值不足 70% 时优先加源）",
    "pipe_flow": "建议放大关键管段管径或增加并联管路",
}

# 合法 hint 键集合（T12 审查：routes/optimize.py 的 _SLACK_KEY_HINT_MAP 引用
# 本集合校验 hint 归属——避免路由层键词汇与 core 漂移）。
CONFLICT_HINT_KEYS: frozenset[str] = frozenset(_CONFLICT_HINTS)


@dataclass
class InfeasibleDiagnosis:
    """无解诊断结果。"""

    status: str = "infeasible"
    conflict: str = ""       # 冲突约束组描述
    suggestion: str = ""     # 可操作建议
    detail: str | None = None


def diagnose_infeasible(
    stage: str,
    conflict_hints: list[str],
    detail: str | None = None,
) -> InfeasibleDiagnosis:
    """从冲突线索生成诊断与建议。

    Parameters
    ----------
    stage : str
        失败阶段名（investment/operation/…）。拼进 conflict 前缀——
        多阶段编排时定位冲突所在 Pipeline 阶段。
    conflict_hints : list[str]
        冲突约束线索（求解器/路由层提取的约束组键）。
    detail : str or None
        原始求解器消息（透传展示）。

    Returns
    -------
    InfeasibleDiagnosis
        status 恒 "infeasible"；conflict 为 "[阶段] 约束组描述"；
        suggestion 为建议。
    """
    known = [h for h in conflict_hints if h in _CONFLICT_HINTS]
    labels = "、".join(_CONFLICT_HINTS[h] for h in known) or "未知约束组合"
    conflict = f"[{stage}] {labels}"
    if known:
        suggestion = "；".join(_SUGGESTIONS[h] for h in known)
    else:
        suggestion = "建议先检查边界条件：需求侧负荷与候选热源容量是否匹配，" \
                     "或逐条松弛硬约束定位冲突源"
    return InfeasibleDiagnosis(
        status="infeasible",
        conflict=conflict,
        suggestion=suggestion,
        detail=detail,
    )
