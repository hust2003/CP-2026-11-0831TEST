"""利旧匹配评分——四维分项（空间/时间/温度/经济）+ 加权综合。

纯函数：输入为容量计划与调度的纯数值数组（调用层从求解后的模型提取），
零 Pyomo 依赖。消费方：route_compare.py 与 API 层。

四维定义（spec 2026-07-31，含储热项澄清）：
- spatial     1 − 扩展CAPEX / 新源总CAPEX
- temporal    1 − σ(净负荷) / σ(不可调度供给)
              净负荷[t] = Σ_z 需求 − Σ_z Σ_N 不可调度出力 − Σ_z Σ_S 储热净放电
- temperature Σ min(1, T_maxⁱ/supply_T)·x_outⁱ / Σ x_outⁱ
- economic    保留资产置换价值 / (保留 + 新建)置换价值

综合分 = Σ w_d × s_d，默认等权 0.25（归一化 Σw = 1）；显式设置某维度后
按相对比例归一化（未设置维度按默认 0.25 参与）。

缺数据维度返回中性 1.0（无法度量 → 不惩罚）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np

_GRADE_TEMP_DEFAULTS = {"high": 120.0, "medium": 75.0, "low": 55.0}
_DEFAULT_WEIGHTS = {
    "spatial": 0.25,
    "temporal": 0.25,
    "temperature": 0.25,
    "economic": 0.25,
}
_EPS = 1e-9


def _crf(r: float, n: float) -> float:
    """资本恢复因子（Capital Recovery Factor）——等额年化。

    ``CRF = r(1+r)^n / ((1+r)^n − 1)``；``r = 0`` 时退化为 ``1/n``。

    Parameters
    ----------
    r : float
        折现率。
    n : float
        经济寿命 [yr]。

    Returns
    -------
    float
        等额年化系数 [1/yr]。
    """
    if r == 0.0:
        return 1.0 / n
    growth: float = (1.0 + r) ** n
    return r * growth / (growth - 1.0)


@dataclass
class ReuseReport:
    """四维利旧评分报告。

    Attributes
    ----------
    scores : dict[str, float]
        四维分项：spatial / temporal / temperature / economic。
    composite : float
        加权综合分 [0,1]。
    asset_reuse : dict[str, float]
        资产类别利旧率：source / primary_pipe / substation（有数据时）。
    delta_T_upscale_MW : float
        大温差升级带来的输送能力提升量 [MW]。
    """

    scores: dict[str, float]
    composite: float
    asset_reuse: dict[str, float] = field(default_factory=dict)
    delta_T_upscale_MW: float = 0.0


def _resolve_weights(config: Any) -> dict[str, float]:
    """四维权重——相对归一化。

    默认等权 0.25（归一化 Σw = 1）；显式设置某维度后按相对比例归一化，
    未设置维度按默认 0.25 参与（与 forge 构建器行为一致）；负权重 clamp
    到 0；全部显式设置为 0 时回退等权 0.25。
    """
    cfg = getattr(config, "reuse_scoring", None)
    raw: dict[str, float | None] = {
        "spatial": getattr(cfg, "spatial_weight", None),
        "temporal": getattr(cfg, "temporal_weight", None),
        "temperature": getattr(cfg, "temperature_weight", None),
        "economic": getattr(cfg, "economic_weight", None),
    }
    if all(w is None for w in raw.values()):
        return dict(_DEFAULT_WEIGHTS)
    resolved = {
        k: (max(0.0, v) if v is not None else _DEFAULT_WEIGHTS[k])
        for k, v in raw.items()
    }
    total = sum(resolved.values())
    if total == 0.0:
        return dict(_DEFAULT_WEIGHTS)
    return {k: v / total for k, v in resolved.items()}


def _spatial_score(config: Any, capacities: dict[str, dict[str, float]]) -> float:
    """空间匹配度 = 1 − 扩展CAPEX / 新源总CAPEX。缺数据 → 1.0。

    Parameters
    ----------
    config : Any
        场景配置（techno_economic / legacy_network）。
    capacities : dict[str, dict[str, float]]
        新源容量计划 {source_id: {zone_id: MW}}。

    Returns
    -------
    float
        空间匹配度 [0,1]。
    """
    te = getattr(config, "techno_economic", None)
    lg = getattr(config, "legacy_network", None)
    if te is None or lg is None or lg.pipe_unit_cost_CNY_per_MW_m is None:
        return 1.0
    ext_capex = 0.0
    new_capex = 0.0
    for i, per_zone in capacities.items():
        sp = te.source_params.get(i)
        if sp is None:
            continue
        for cap in per_zone.values():
            ext_capex += cap * sp.distance_to_network_m * lg.pipe_unit_cost_CNY_per_MW_m
            new_capex += cap * sp.capex_CNY_per_kW * 1000.0
    if new_capex <= _EPS:
        return 1.0
    return float(np.clip(1.0 - ext_capex / new_capex, 0.0, 1.0))


def _temporal_score(
    dispatch: dict[str, np.ndarray],
    demand: np.ndarray,
    source_params: dict[str, Any],
    storage_net: np.ndarray | None = None,
) -> float:
    """时间匹配度 = 1 − σ(净负荷)/σ(不可调度供给)。

    dispatch[i] 为 (T, Z) 数组；净负荷 = 需求 − 不可调度出力 − 储热净放电
    （放电为正）。跨 zone 求和后对时间求 σ。

    Parameters
    ----------
    dispatch : dict[str, np.ndarray]
        各源出力 {source_id: ndarray (T, Z) [MW]}。
    demand : np.ndarray
        需求 (T, Z) [MW]。
    source_params : dict[str, Any]
        源参数目录（source_type / intermittent 识别不可调度集）。
    storage_net : np.ndarray or None
        储热净放电 (T, Z) [MW]（放电为正），无储热时为 None。

    Returns
    -------
    float
        时间匹配度 [0,1]。
    """
    non_dispatchable = [
        i
        for i, sp in source_params.items()
        if getattr(sp, "source_type", "new") == "must_run"
        or getattr(sp, "intermittent", False)
    ]
    nondisp: np.ndarray | None = None
    for i in non_dispatchable:
        if i in dispatch:
            arr = dispatch[i]
            nondisp = arr if nondisp is None else nondisp + arr
    if nondisp is None:
        return 1.0
    nondisp_sum = nondisp.sum(axis=1)  # (T,)
    denom = float(np.std(nondisp_sum))
    if denom < _EPS:
        return 1.0
    net = demand.sum(axis=1) - nondisp_sum  # (T,)
    if storage_net is not None:
        net = net - storage_net.sum(axis=1)
    return float(np.clip(1.0 - float(np.std(net)) / denom, 0.0, 1.0))


def _temperature_score(
    dispatch: dict[str, np.ndarray],
    source_params: dict[str, Any],
    supply_temp_C: float,
    grade_temp_map: dict[str, float] | None = None,
) -> float:
    """温度匹配度 = Σ min(1, T_maxⁱ/supply_T)·x_outⁱ / Σ x_outⁱ。

    ``grade_temp_map`` 为品位 → 最高供温映射（与 _base_model 的
    ``config.network_params.grade_temp_map`` 一致）；缺省用默认映射。

    Parameters
    ----------
    dispatch : dict[str, np.ndarray]
        各源出力 {source_id: ndarray (T, Z) [MW]}。
    source_params : dict[str, Any]
        源参数目录（grade）。
    supply_temp_C : float
        管网供水温度 [°C]。
    grade_temp_map : dict[str, float] or None
        品位 → 最高供温映射，None 用默认（high 120 / medium 75 / low 55）。

    Returns
    -------
    float
        温度匹配度 [0,1]。
    """
    grade_map = grade_temp_map or _GRADE_TEMP_DEFAULTS
    num = 0.0
    den = 0.0
    for i, arr in dispatch.items():
        sp = source_params.get(i)
        if sp is None:
            continue
        t_max = grade_map.get(getattr(sp, "grade", "medium"), 90.0)
        ratio = min(1.0, t_max / supply_temp_C)
        total_out = float(arr.sum())
        num += ratio * total_out
        den += total_out
    if den <= _EPS:
        return 1.0
    return float(np.clip(num / den, 0.0, 1.0))


def _economic_score(config: Any, capacities: dict[str, dict[str, float]]) -> float:
    """经济利旧率 = 保留资产置换价值 / (保留 + 新建)置换价值。

    ``capacities`` 为新源容量计划（x_new 值）；保留热源容量从
    ``config.spatial.zones[*].existing_sources`` 读取（置换价值 = 容量 ×
    capex × 1000）。一次管网（保留管段长度 × 置换单价）与换热站
    （replacement_value_CNY）按既有/新建计入；纯新建 → 0。
    一次管网优先读 ``config.legacy_network.pipes``（存量资产，全部视为
    既有保留），无 legacy 管段时回退 ``spatial.network.pipes`` 的
    ``is_existing`` 区分既有/新建。
    """
    te = getattr(config, "techno_economic", None)
    if te is None:
        return 1.0
    zones = getattr(getattr(config, "spatial", None), "zones", None) or []
    retained = 0.0
    new = 0.0
    # 新建源：x_new 容量计划
    for i, per_zone in capacities.items():
        sp = te.source_params.get(i)
        if sp is None:
            continue
        value = sum(cap for cap in per_zone.values()) * sp.capex_CNY_per_kW * 1000.0
        new += value
    # 保留源：既有容量（existing_sources）按置换价值
    for z in zones:
        for i, cap in (getattr(z, "existing_sources", None) or {}).items():
            sp = te.source_params.get(i)
            if sp is None:
                continue
            retained += cap * sp.capex_CNY_per_kW * 1000.0
    # 一次管网：优先 legacy_network.pipes（存量资产），否则 spatial.network.pipes
    legacy_net = getattr(config, "legacy_network", None)
    legacy_pipes = getattr(legacy_net, "pipes", None) if legacy_net is not None else None
    net_cfg = getattr(getattr(config, "spatial", None), "network", None)
    pipe_unit = getattr(net_cfg, "pipe_replacement_cost_CNY_per_m", None)
    if net_cfg is not None and pipe_unit is not None:
        if legacy_pipes:
            pipes_total = sum(p.length_m for p in legacy_pipes) * pipe_unit
            retained += pipes_total
        else:
            pipes = getattr(net_cfg, "pipes", []) or []
            for p in pipes:
                value = p.length_m * pipe_unit
                if getattr(p, "is_existing", False):
                    retained += value
                else:
                    new += value
    # 换热站：既有保留 / 新建按置换价值
    for st in getattr(config, "substations", None) or []:
        st_value = getattr(st, "replacement_value_CNY", 0.0)
        if getattr(st, "is_existing", False):
            retained += st_value
        else:
            new += st_value
    if retained + new <= _EPS:
        return 1.0
    return float(retained / (retained + new))


def _asset_reuse(config: Any, capacities: dict[str, dict[str, float]]) -> dict[str, float]:
    """资产类别利旧率：source / primary_pipe / substation。

    ``capacities`` 为新源容量计划（x_new 值）；保留热源容量从
    ``config.spatial.zones[*].existing_sources`` 读取。一次管网优先读
    ``config.legacy_network.pipes``（存量资产，全部视为既有保留），无 legacy
    管段时回退 ``spatial.network.pipes`` 的 ``is_existing`` 区分既有/新建。
    """
    te = getattr(config, "techno_economic", None)
    zones = getattr(getattr(config, "spatial", None), "zones", None) or []
    result: dict[str, float] = {}
    if te is not None:
        retained = 0.0
        total = 0.0
        for i, per_zone in capacities.items():
            sp = te.source_params.get(i)
            if sp is None:
                continue
            value = sum(cap for cap in per_zone.values()) * sp.capex_CNY_per_kW * 1000.0
            total += value
        for z in zones:
            for i, cap in (getattr(z, "existing_sources", None) or {}).items():
                sp = te.source_params.get(i)
                if sp is None:
                    continue
                value = cap * sp.capex_CNY_per_kW * 1000.0
                retained += value
                total += value
        result["source"] = retained / total if total > _EPS else 1.0
    net_cfg = getattr(getattr(config, "spatial", None), "network", None)
    pipe_unit = getattr(net_cfg, "pipe_replacement_cost_CNY_per_m", None)
    if net_cfg is not None and pipe_unit is not None:
        legacy_net = getattr(config, "legacy_network", None)
        legacy_pipes = getattr(legacy_net, "pipes", None) if legacy_net is not None else None
        if legacy_pipes:
            # 存量资产：legacy 管段全部视为既有（保留价值）
            retained = sum(p.length_m for p in legacy_pipes) * pipe_unit
            total = retained
        else:
            pipes = getattr(net_cfg, "pipes", []) or []
            retained = sum(
                p.length_m * pipe_unit
                for p in pipes
                if getattr(p, "is_existing", False)
            )
            total = sum(p.length_m * pipe_unit for p in pipes)
        result["primary_pipe"] = retained / total if total > _EPS else 1.0
    substations = getattr(config, "substations", None) or []
    if substations:
        retained = sum(
            getattr(st, "replacement_value_CNY", 0.0)
            for st in substations
            if getattr(st, "is_existing", False)
        )
        total = sum(
            getattr(st, "replacement_value_CNY", 0.0) for st in substations
        )
        result["substation"] = retained / total if total > _EPS else 1.0
    # 二级管网：场景 JSON 尚无二级网管段数据源（M6 裁决）——数据出现后接入
    return result


def _delta_t_upscale_mw(config: Any) -> float:
    """大温差升级输送能力提升量 = Σ capacity × (delta_T_ratio − 1)。

    缺字段时中性处理：capacity 缺省 0、delta_T_ratio 缺省 1.0（提升量为 0）。
    """
    return float(
        sum(
            getattr(st, "capacity_MW", 0.0)
            * max(0.0, getattr(st, "delta_T_ratio", 1.0) - 1.0)
            for st in getattr(config, "substations", None) or []
        )
    )


def compute_reuse_report(
    config: Any,
    capacities: dict[str, dict[str, float]],
    dispatch: dict[str, np.ndarray],
    demand: np.ndarray,
    storage_net: np.ndarray | None = None,
) -> ReuseReport:
    """四维利旧评分——纯函数。

    Parameters
    ----------
    config : Any
        场景配置（techno_economic / legacy_network / spatial.network /
        substations / reuse_scoring / network_params）。
    capacities : dict[str, dict[str, float]]
        新源容量计划 {source_id: {zone_id: MW}}（投资 LP 的 x_new 值）。
    dispatch : dict[str, np.ndarray]
        各源出力 {source_id: ndarray (T, Z) [MW]}。
    demand : np.ndarray
        需求 (T, Z) [MW]。
    storage_net : np.ndarray or None
        储热净放电 (T, Z) [MW]（放电为正），无储热时为 None。

    Returns
    -------
    ReuseReport
        四维分项 + 综合分 + 资产类别利旧率 + 大温差提升量。
    """
    te = getattr(config, "techno_economic", None)
    source_params = getattr(te, "source_params", None) or {}
    supply_temp = getattr(
        getattr(config, "network_params", None), "supply_temp_C", 75.0
    )
    grade_map = getattr(
        getattr(config, "network_params", None), "grade_temp_map", None
    )
    scores = {
        "spatial": _spatial_score(config, capacities),
        "temporal": _temporal_score(dispatch, demand, source_params, storage_net),
        "temperature": _temperature_score(
            dispatch, source_params, supply_temp, grade_map
        ),
        "economic": _economic_score(config, capacities),
    }
    weights = _resolve_weights(config)
    composite = sum(weights[d] * scores[d] for d in scores)
    return ReuseReport(
        scores=scores,
        composite=float(composite),
        asset_reuse=_asset_reuse(config, capacities),
        delta_T_upscale_MW=_delta_t_upscale_mw(config),
    )


# ---------------------------------------------------------------------------
# C3 — 利旧决策扩展：更换 / 延寿 / 降额运行 三选项经济比较
# ---------------------------------------------------------------------------

# 延寿改造成本占新造成本比例（工程经验：大修 ≈ 30% 新建）
_LIFE_EXTENSION_COST_FRACTION = 0.30
# 延寿后容量恢复系数（延寿无法完全恢复至额定，约 85%）
_LIFE_EXTENSION_RECOVERY = 0.85
# 延寿后剩余寿命 [yr]（延寿重置剩余寿命至特征寿命的一部分）
_LIFE_EXTENSION_LIFE_YEARS = 10.0


@dataclass
class ReuseOptionCost:
    """单选项经济比较结果。

    Attributes
    ----------
    option : str
        选项标识 ``replace`` / ``life_extension`` / ``derating``。
    upfront_cost_CNY : float
        一次性投入 [CNY]。
    restored_capacity_mw : float
        本选项可恢复的容量 [MW]。
    annualized_cost_CNY : float
        年化成本 [CNY/yr] = 一次性投入 × CRF + 年运行惩罚。
    net_present_cost_CNY : float
        重置期净现值成本 [CNY]（含一次性投入 + 年惩罚折现）。
    """

    option: str
    upfront_cost_CNY: float
    restored_capacity_mw: float
    annualized_cost_CNY: float
    net_present_cost_CNY: float


@dataclass
class ReuseDecisionReport:
    """单资产利旧决策报告。

    Attributes
    ----------
    asset_type : str
        资产类别 ``source`` / ``pipe``。
    nominal_capacity_mw : float
        额定容量 [MW]。
    degraded_capacity_mw : float
        衰减后容量 [MW]（C1/C2 模型输出）。
    aging_factor : float
        剩余能力系数 [0,1]。
    remaining_life_years : float
        距剩余能力阈值的剩余寿命 [yr]。
    options : dict[str, ReuseOptionCost]
        三选项经济比较结果。
    recommendation : str
        推荐选项 ``replace`` / ``life_extension`` / ``derating``。
    rationale : str
        推荐依据（中文）。
    """

    asset_type: str
    nominal_capacity_mw: float
    degraded_capacity_mw: float
    aging_factor: float
    remaining_life_years: float
    options: dict[str, ReuseOptionCost]
    recommendation: str
    rationale: str


def _option_label(option: str) -> str:
    """选项标识 → 中文标签。"""
    return {
        "replace": "更换",
        "life_extension": "延寿",
        "derating": "降额运行",
    }.get(option, option)


def evaluate_reuse_decision(
    asset_type: Literal["source", "pipe"],
    nominal_capacity_mw: float,
    age_years: float,
    material_or_degradation_type: str,
    new_capex_CNY_per_MW: float,
    discount_rate: float = 0.05,
    new_lifetime_years: float = 20.0,
    life_extension_cost_fraction: float = _LIFE_EXTENSION_COST_FRACTION,
    life_extension_recovery: float = _LIFE_EXTENSION_RECOVERY,
    life_extension_life_years: float = _LIFE_EXTENSION_LIFE_YEARS,
    threshold: float = 0.5,
) -> ReuseDecisionReport:
    """利旧三选项（更换/延寿/降额运行）经济比较——纯函数。

    基于 C1（管道老化 ``pipe_aging``）/ C2（热源衰减
    ``source_degradation``）的衰减后容量，对既有资产做三选项经济比较：

    - **replace**（更换）：拆除旧资产、新建额定容量；投入 = 新容量 × 单位造价。
    - **life_extension**（延寿）：大修恢复至 ``recovery`` 倍额定容量；
      投入 = 新容量 × 单位造价 × ``cost_fraction``（≈30%）。
    - **derating**（降额运行）：不投入、按衰减后容量运行；机会成本
      = 损失的出力能力对应的替代容量投入（按新建年化）。

    经济口径：等额年化成本（``upfront × CRF``）最低者推荐；缺数据时
    （``new_capex_CNY_per_MW ≤ 0``）退化为比较剩余寿命。

    Parameters
    ----------
    asset_type : {'source', 'pipe'}
        资产类别——决定调用 C1（pipe）或 C2（source）衰减模型。
    nominal_capacity_mw : float
        资产额定容量 [MW]。
    age_years : float
        当前龄期 [yr]。
    material_or_degradation_type : str
        管材 pipe_aging 的 material 或 source_degradation 的
        degradation_type。
    new_capex_CNY_per_MW : float
        新建单位容量造价 [CNY/MW]。
    discount_rate : float
        折现率（默认 0.05）。
    new_lifetime_years : float
        新建资产经济寿命 [yr]（默认 20）。
    life_extension_cost_fraction : float
        延寿成本占新建造价比例（默认 0.30）。
    life_extension_recovery : float
        延寿后容量恢复系数（默认 0.85）。
    life_extension_life_years : float
        延寿后剩余寿命 [yr]（默认 10）。
    threshold : float
        C1/C2 剩余寿命阈值（默认 0.5 = 半寿命）。

    Returns
    -------
    ReuseDecisionReport
        三选项经济比较 + 推荐。
    """
    from thermanexus.physics.pipe_aging import aging_factor as pipe_aging_factor
    from thermanexus.physics.pipe_aging import (
        remaining_life_years as pipe_remaining_life,
    )
    from thermanexus.physics.source_degradation import capacity_factor
    from thermanexus.physics.source_degradation import (
        remaining_life_years as source_remaining_life,
    )

    # C1/C2 衰减后容量 + 剩余寿命
    if asset_type == "pipe":
        factor = float(pipe_aging_factor(age_years, material_or_degradation_type))
        remaining = float(
            pipe_remaining_life(age_years, material_or_degradation_type, threshold)
        )
    elif asset_type == "source":
        factor = float(capacity_factor(age_years, material_or_degradation_type))
        remaining = float(
            source_remaining_life(age_years, material_or_degradation_type, threshold)
        )
    else:
        raise ValueError(
            f"asset_type 必须为 'source' 或 'pipe'，得到 {asset_type!r}"
        )

    nominal = float(nominal_capacity_mw)
    degraded = nominal * factor

    crf_new = _crf(discount_rate, new_lifetime_years)
    crf_ext = _crf(discount_rate, life_extension_life_years)

    # --- replace：新建额定容量 ---
    replace_upfront = new_capex_CNY_per_MW * nominal
    replace_annualized = replace_upfront * crf_new

    # --- life_extension：大修恢复至 recovery × 额定 ---
    ext_capacity = nominal * life_extension_recovery
    life_ext_upfront = new_capex_CNY_per_MW * nominal * life_extension_cost_fraction
    life_ext_annualized = life_ext_upfront * crf_ext

    # --- derating：不投入，机会成本 = 损失容量的替代新建年化 ---
    lost_capacity = max(0.0, nominal - degraded)
    derating_upfront = 0.0
    derating_annualized = new_capex_CNY_per_MW * lost_capacity * crf_new

    options: dict[str, ReuseOptionCost] = {
        "replace": ReuseOptionCost(
            option="replace",
            upfront_cost_CNY=replace_upfront,
            restored_capacity_mw=nominal,
            annualized_cost_CNY=replace_annualized,
            net_present_cost_CNY=replace_upfront,
        ),
        "life_extension": ReuseOptionCost(
            option="life_extension",
            upfront_cost_CNY=life_ext_upfront,
            restored_capacity_mw=ext_capacity,
            annualized_cost_CNY=life_ext_annualized,
            net_present_cost_CNY=life_ext_upfront,
        ),
        "derating": ReuseOptionCost(
            option="derating",
            upfront_cost_CNY=derating_upfront,
            restored_capacity_mw=degraded,
            annualized_cost_CNY=derating_annualized,
            net_present_cost_CNY=derating_upfront,
        ),
    }

    # 推荐：等额年化成本最低者
    recommendation = min(options, key=lambda k: options[k].annualized_cost_CNY)
    rec = options[recommendation]

    if new_capex_CNY_per_MW <= 0.0:
        # 缺造价数据 → 退化为剩余寿命比较
        recommendation = "life_extension" if remaining > 0 else "replace"
        rationale = (
            f"缺新建造价数据（new_capex_CNY_per_MW ≤ 0）；"
            f"按剩余寿命判断：{remaining:.1f} yr → "
            f"{_option_label(recommendation)}"
        )
    else:
        # 三选项成本排序
        ranked = sorted(options.values(), key=lambda o: o.annualized_cost_CNY)
        cost_summary = " < ".join(
            f"{_option_label(o.option)} {o.annualized_cost_CNY:,.0f}"
            for o in ranked
        )
        rationale = (
            f"等额年化成本最低：{_option_label(recommendation)}"
            f"（{rec.annualized_cost_CNY:,.0f} CNY/yr）；"
            f"排序 {cost_summary} CNY/yr"
        )

    return ReuseDecisionReport(
        asset_type=asset_type,
        nominal_capacity_mw=nominal,
        degraded_capacity_mw=degraded,
        aging_factor=factor,
        remaining_life_years=remaining,
        options=options,
        recommendation=recommendation,
        rationale=rationale,
    )
