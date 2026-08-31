"""orchestration.core.flows.analysis —— 财务分析。

从 ``orchestration.core.planning`` 迁移的财务分析管线：
``_legacy_baseline_id``、``run_financial_analysis_pipeline``。
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

__all__ = [
    "_legacy_baseline_id",
    "run_financial_analysis_pipeline",
]


def _legacy_baseline_id(scenario_id: str) -> str | None:
    """改造场景的 do-nothing 基线 id 解析——``{city}-legacy-001`` 兄弟场景。

    约定（spec v2 §3.1）：改造场景（xian-001）的基线是 ``xian-legacy-001``
    （不动改造模型）；新建场景（wuhan/chengdu）无兄弟 legacy 场景 → None
    （全量 NPV 口径）。解析规则：``scenario_id.rsplit("-", 1)[0] +
    "-legacy-001"`` 后按派生目录存在性确认。

    Parameters
    ----------
    scenario_id : str
        场景 id（如 ``"xian-001"``）。

    Returns
    -------
    str | None
        基线场景 id（目录中存在才返回）；无 → None。
    """
    city = scenario_id.rsplit("-", 1)[0]
    candidate = f"{city}-legacy-001"
    try:
        # lazy import 避免循环依赖（planning → flows → analysis）；经 ``planning``
        # 模块 lookup 调用，保证 ``patch.object(planning_module, "scenario_path", ...)``
        # 生效（测试契约，test_financial_analysis.test_legacy_baseline_id_*）。
        from orchestration.core import planning

        return candidate if planning.scenario_path(candidate).exists() else None
    except Exception:
        return None


def run_financial_analysis_pipeline(
    scenario_id: str,
    baseline_scenario_id: str | None = None,
    discount_rate: float | None = None,
    horizon_years: int = 30,
) -> dict[str, Any]:
    """深度财务分析——改造增量 / 新建全量口径财务指标（S10 T3）。

    求解场景投资 LP（``run_full_optimize_pipeline``）；改造场景额外求解
    do-nothing 基线（``baseline_scenario_id`` 显式传入，或自动解析兄弟
    legacy 场景）——**增量现金流 = 改造方案 − do-nothing**（spec v2 §3.1）。
    无基线（新建场景）→ 全量 NPV 口径。

    每次调用跑 1–2 个投资 LP（xian ~250s/个 IPM，virtual-small ~30s/个）——
    深度分析端点，非高频路径。

    Parameters
    ----------
    scenario_id : str
        改造/新建场景 id。
    baseline_scenario_id : str | None
        do-nothing 基线 id；None 时自动解析 ``{city}-legacy-001``。
    discount_rate : float | None
        折现率覆盖（None → 场景 EconomicParams.discount_rate）。
    horizon_years : int
        多年期外推年限（默认 30——spec v2 P2：30 年重复 + 残值 0）。

    Returns
    -------
    dict[str, Any]
        ``{"scenario_id", "baseline_scenario_id", "caliber",
        "discount_rate", "horizon_years", "finance", "baseline_finance",
        "financials", "note"}``——financials 为
        ``analysis.economics.FinancialMetrics`` asdict；场景 LP 无解时挂
        ``diagnosis``（同 optimize 短路语义）。``note`` 仅在口径有瑕疵时
        非空：增量口径退化（基线不忠实，CF0 ≥ 0）或基线不可得降级全量口径
        ——前端以警示条展示，防止数字被当作回收期/IRR 证据。

    Raises
    ------
    FileNotFoundError
        场景 JSON 不存在（路由层映射 404）。
    """
    # lazy import 避免循环依赖；经 ``planning`` 模块 lookup 调用，保证
    # ``patch.object(planning_module, "run_full_optimize_pipeline", ...)``
    # 生效（测试契约，test_financial_analysis.test_pipeline_*）。
    from orchestration.core import planning

    result = planning.run_full_optimize_pipeline(scenario_id)
    diag = result.get("diagnosis")
    if diag:
        return {
            "scenario_id": scenario_id,
            "baseline_scenario_id": baseline_scenario_id,
            "caliber": "error",
            "discount_rate": discount_rate,
            "horizon_years": horizon_years,
            "finance": None,
            "baseline_finance": None,
            "financials": None,
            "diagnosis": diag,
        }
    if baseline_scenario_id is None:
        # lazy import 避免循环依赖；经 ``planning`` 模块 lookup 调用，保证
        # ``patch.object(planning_module, "_legacy_baseline_id", ...)``
        # 生效（测试契约）。
        from orchestration.core import planning

        baseline_scenario_id = planning._legacy_baseline_id(scenario_id)

    finance = {
        "capex_cny": result.get("capex_cny"),
        "opex_annual_cny": result.get("opex_annual_cny"),
    }
    if finance["capex_cny"] is None or finance["opex_annual_cny"] is None:
        return {
            "scenario_id": scenario_id,
            "baseline_scenario_id": baseline_scenario_id,
            "caliber": "unavailable",
            "discount_rate": discount_rate,
            "horizon_years": horizon_years,
            "finance": finance,
            "baseline_finance": None,
            "financials": None,
            "note": "财务字段缺失（无 techno_economic 目录或非投资 LP）",
        }

    baseline_finance: dict[str, Any] | None = None
    note: str | None = None
    if baseline_scenario_id is not None:
        base = planning.run_full_optimize_pipeline(baseline_scenario_id)
        if not base.get("diagnosis") and base.get("capex_cny") is not None:
            baseline_finance = {
                "capex_cny": base.get("capex_cny"),
                "opex_annual_cny": base.get("opex_annual_cny"),
            }
        else:
            # S10 审查：基线存在但无解 / 缺财务字段 → 不得静默降级全量
            # 口径——挂 note 告知调用方（前端警示条展示）
            note = (
                "基线不可得（无解或财务字段缺失），已降级为全量口径——"
                "增量 IRR/回收期不可用"
            )

    from thermanexus.analysis.economics import (
        full_financial_metrics,
        retrofit_financial_metrics,
    )

    # 折现率：显式覆盖 > 场景配置（spec v2：折现率来自场景）——需要时场景
    # JSON 再读一次（0.1s 量级，远小于 LP 求解；不改造
    # run_full_optimize_pipeline 的 dict 契约）
    if discount_rate is None:
        from thermanexus.data.pipeline import run_scenario_pipeline

        cfg = run_scenario_pipeline(scenario_id).config
        discount_rate = cfg.economic.discount_rate

    if baseline_finance is not None:
        metrics = retrofit_financial_metrics(
            finance, baseline_finance,
            discount_rate=discount_rate, horizon_years=horizon_years,
        )
        caliber = "incremental"
        # S10 审查：增量口径退化信号——do-nothing 基线不忠实时（如缺失既有
        # 源/聚合失真导致基线被迫从零建源），改造 CAPEX 不高于基线 → CF0 ≥ 0、
        # 增量现金流全正：回收期 0.0、IRR 无定义，数字不可作为回收期证据。
        # B2（2026-08-07）已重建 xian-legacy-001（13 区+既有源+existing_first）
        # 消除该退化；本守卫保留以捕获未来不忠实基线。
        if finance["capex_cny"] <= baseline_finance["capex_cny"]:
            note = (
                "增量口径退化：do-nothing 基线不忠实（基线被迫从零建源，"
                "改造 CAPEX 不高于基线）→ 增量现金流全正（CF0 ≥ 0）、回收期"
                " 0.0、IRR 无定义——数字不可作为回收期证据，需重建忠实基线"
                "（13 区 + 既有源 + existing_first 口径）后重算"
            )
    else:
        metrics = full_financial_metrics(
            finance, discount_rate=discount_rate, horizon_years=horizon_years,
        )
        caliber = "full"

    return {
        "scenario_id": scenario_id,
        "baseline_scenario_id": baseline_scenario_id,
        "caliber": caliber,
        "discount_rate": discount_rate,
        "horizon_years": horizon_years,
        "finance": finance,
        "baseline_finance": baseline_finance,
        "financials": asdict(metrics),
        "note": note,
    }
