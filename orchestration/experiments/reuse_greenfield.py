#!/usr/bin/env python3
"""绿色基线对比——利旧经济收益 = cost(greenfield) − cost(实际方案)。

离线报告工具（不进演示路径）：实验报告、论文、答辩材料——
"改造比全部新建省 X 亿元"。

改写规则（spec H4 裁决）：
- 热源：is_existing → new（CAPEX 用现有 capex_CNY_per_kW，无需新字段）
- 管网：全部管段标记为非既有（重建成本在 LP 外按
        pipe_replacement_cost_CNY_per_m × length 累计，并按 CRF 年化）
- 换热站：全部标记为非既有（LP 外按 replacement_value_CNY 累计，
  并按 CRF 年化）
- 扩展成本：pipe_unit_cost_CNY_per_MW_m 置 None（绿色基线无"扩展"概念，
  网络从零建，成本整体外计）

口径：LP 目标全部为年化值（源 CAPEX × CRF、扩展 CAPEX × CRF），故
off-LP 重建成本按同口径 CRF 年化——reuse_savings 是纯年化口径
（管网 pipe_lifetime_years，换热站 20 年）。

用法::

    uv run python -m orchestration.experiments.reuse_greenfield <scenario.json>
"""

from __future__ import annotations

import copy
import json
import sys
from dataclasses import replace
from pathlib import Path

from contracts import Config, ModelInput

# 换热站无寿命字段，年化取 20 年（与 SourceParams 默认 lifetime_years 一致）
_SUBSTATION_LIFETIME_YEARS = 20


def _annualise(value: float, discount_rate: float, lifetime: int) -> float:
    """将一次性总额年化为等额年金：value × CRF。

    CRF（capital recovery factor）= r(1+r)^n / ((1+r)^n − 1)，与
    ``thermanexus.optimization._base_model._crf`` 相同；r = 0 时退化为 1/n。
    LP 目标的所有 CAPEX 项均年化（源 CAPEX × CRF、扩展成本 ×
    CRF(pipe_lifetime_years)），off-LP 重建成本须同口径年化，否则
    reuse_savings 为年化/一次性混合口径。
    """
    if discount_rate == 0.0:
        return value / lifetime
    rate = 1.0 + discount_rate
    return value * discount_rate * rate ** lifetime / (rate ** lifetime - 1.0)


def build_greenfield_variant(config: Config) -> Config:
    """深拷贝场景并改写为绿色基线变体（见模块 docstring 改写规则）。

    注：源改写（existing → new）对 LP 成本无净效果——cost 目标对
    ``source_params`` 一律计年化 CAPEX（objectives._capex_annualised 不查
    ``source_type``）；改写目的是变体自洽与利旧评分输入，不是成本差异
    来源。绿色 vs 实际的 LP 差异来自扩展成本清零
    （``pipe_unit_cost_CNY_per_MW_m`` → None，_base_model 扩展 CAPEX 项消失）。
    """
    variant = copy.deepcopy(config)
    te = variant.techno_economic
    if te is not None:
        for sp in te.source_params.values():
            sp.source_type = "new"
            sp.distance_to_network_m = 0.0
    for p in variant.spatial.network.pipes:
        p.is_existing = False
    for st in variant.substations:
        st.is_existing = False
    lg = variant.legacy_network
    if lg is not None:
        lg.pipe_unit_cost_CNY_per_MW_m = None
        # 绿色基线无既有管网：清空剩余容量，否则 C17 按实际方案容量约束
        # 全部"新"源（管线注入 existing_pipe_capacity 的唯一数据源）。
        lg.per_zone_remaining_capacity_mw = None
    return variant


def build_greenfield_model_input(model_input: ModelInput) -> ModelInput:
    """绿色基线 ModelInput——剥离 existing_pipe_capacity。

    管线（``run_scenario_pipeline``）已按实际场景的 legacy_network 填充该
    字段；绿色变体必须用剥离后的副本求解，否则 C17 的 ``_legacy_capacity``
    Param 在 _base_model 注入，新源出力被既有管网剩余容量约束——全部新建
    世界里不存在既有管网。原输入不被改写（``dataclasses.replace`` 拷贝）。
    """
    return replace(model_input, existing_pipe_capacity=None)


def _off_lp_network_cost(config: Config) -> float:
    """LP 外管网重建成本（年化）：Σ length_m × pipe_replacement_cost × CRF。

    仅用于绿色变体（全部管段已标记非既有），故不查 is_existing；CRF
    寿命取 ``pipe_lifetime_years``（NetworkConfig 默认 30），与 _base_model
    扩展 CAPEX 年化项同口径。
    """
    net = config.spatial.network
    unit_cost = net.pipe_replacement_cost_CNY_per_m
    if unit_cost is None:
        return 0.0
    total = sum((p.length_m * unit_cost for p in net.pipes), 0.0)
    return _annualise(total, config.economic.discount_rate, net.pipe_lifetime_years)


def _off_lp_substation_cost(config: Config) -> float:
    """LP 外换热站重建成本（年化）：Σ replacement_value_CNY × CRF。

    换热站无寿命字段，CRF 寿命取 ``_SUBSTATION_LIFETIME_YEARS``（20 年）。
    仅用于绿色变体（is_existing 已全部置 False），故不查 is_existing。
    """
    total = sum((st.replacement_value_CNY for st in config.substations), 0.0)
    return _annualise(total, config.economic.discount_rate, _SUBSTATION_LIFETIME_YEARS)


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if len(argv) < 1:
        print("usage: reuse_greenfield.py <scenario.json>", file=sys.stderr)
        return 2
    path = Path(argv[0])

    from contracts import ScenarioModel
    from thermanexus.data.pipeline import run_scenario_pipeline
    from thermanexus.optimization.investment import build_investment_model
    from thermanexus.optimization.solver import solve

    scenario = ScenarioModel.model_validate(json.loads(path.read_text(encoding="utf-8")))

    # 实际方案：完整管线 → 投资 LP cost 目标。
    # 绿色基线与实际方案共用 ModelInput（改写只影响 Config——源/管网/
    # 换热站/扩展项，不改变需求、气象与典型日聚类，管线只需跑一次）。
    # legacy 场景下管线已按实际配置填充 existing_pipe_capacity（C17 激活）；
    # 绿色基线必须剥离该字段（build_greenfield_model_input），否则全部"新"
    # 源被实际方案的既有管网剩余容量约束——见该函数 docstring。
    result = run_scenario_pipeline(scenario.meta.id, scenario_path=path)
    actual_model = build_investment_model(result.config, result.model_input)
    actual_cost = solve(actual_model).objective
    if actual_cost is None:
        print("actual investment LP failed to solve", file=sys.stderr)
        return 1

    # 绿色基线变体
    variant = build_greenfield_variant(result.config)
    green_model = build_investment_model(
        variant, build_greenfield_model_input(result.model_input)
    )
    green_lp_cost = solve(green_model).objective
    if green_lp_cost is None:
        print("greenfield investment LP failed to solve", file=sys.stderr)
        return 1
    green_cost = (
        green_lp_cost + _off_lp_network_cost(variant) + _off_lp_substation_cost(variant)
    )

    savings = green_cost - actual_cost
    print(json.dumps({
        "scenario_id": scenario.meta.id,
        "basis": "annualised",
        "actual_cost_CNY": actual_cost,
        "greenfield_cost_CNY": green_cost,
        "reuse_savings_CNY": savings,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
