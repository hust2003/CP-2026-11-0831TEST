"""经济后处理——LCOH、成本分解、财务指标（回收期/IRR/NPV）。

纯函数：接受 result dict[str, Any] + Config，返回数值或 dataclass。
零 Pyomo 依赖。消费方：API 层与前端 CostChart。

财务指标（S10 T2）口径（spec v2 钉死）
------------------------------------
- **改造场景（xian）**：基准 = do-nothing（不动改造）模型——`xian-legacy-001`
  可作现成基线；**增量现金流 = 改造方案 − do-nothing**（改造经济学语义，
  ``retrofit_financial_metrics``）。
- **新建场景（武汉/成都）**：无改造基线 → **全量 NPV 口径**（不作增量，
  ``full_financial_metrics``）。
- **多年期外推假设**：单供暖季 LP 结果 → IRR/NPV 需逐年外推——按 **30 年
  重复 + 残值 0 + 场景折现率**（``EconomicParams.discount_rate``，spec v2
  P2 声明）。CAPEX 视为第 0 期一次性投入，年 OPEX 逐年重复。
- 现金流符号约定：投入为负、收益为正（增量口径的"收益"= 年省费用）。

参考文献
--------
- LCOH 方法：``docs/derivations/algorithm/12-lcoh.md``（计划中）
- 接口契约：``docs/design/interface-contracts.md`` §6
- S10 spec：``docs/superpowers/specs/2026-08-05-s10-economic-depth-spec.md``
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

_FINANCE_KEYS = ("capex_cny", "opex_annual_cny")
"""财务输入 dict 契约键——与 SolveResult 的 capex_CNY / opex_annual_CNY 直通。

``planning.py`` 结果 dict 以 camelCase 兼容键透传（``capex_cny`` /
``opex_annual_cny``），本模块按此读取。
"""


@dataclass
class CostBreakdown:
    """Annualised cost decomposition.

    Attributes
    ----------
    capex : float
        Annualised capital expenditure [CNY].
    fuel : float
        Annual fuel cost [CNY].
    electricity : float
        Annual grid electricity purchase cost [CNY].
    carbon : float
        Annual carbon emission cost [CNY].
    total : float
        Sum of the four components [CNY].
    """

    capex: float
    fuel: float
    electricity: float
    carbon: float

    @property
    def total(self) -> float:
        return self.capex + self.fuel + self.electricity + self.carbon


def levelized_cost_of_heat(result: dict[str, Any], config: Any = None) -> float:
    """Compute levelised cost of heat.

    Parameters
    ----------
    result : dict[str, Any]
        Must contain ``"total_cost"`` (float, CNY) and
        ``"total_heat_delivered_mwh"`` (float, MWh).
    config : Any, optional
        Reserved for future use (e.g. currency conversion).  Ignored.

    Returns
    -------
    float
        LCOH [CNY/MWh].

    Raises
    ------
    ValueError
        If ``total_heat_delivered_mwh`` is zero or missing.
    """
    total_cost = float(result["total_cost"])
    heat = float(result["total_heat_delivered_mwh"])
    if heat <= 0:
        raise ValueError("total_heat_delivered_mwh must be positive; got zero")
    return total_cost / heat


def cost_breakdown(result: dict[str, Any], config: Any = None) -> CostBreakdown:
    """Decompose annual cost into CAPEX, fuel, electricity, and carbon.

    Parameters
    ----------
    result : dict[str, Any]
        Must contain ``"capex_annual"``, ``"fuel_cost"``,
        ``"electricity_cost"``, ``"carbon_cost"`` (all float, CNY).
    config : Any, optional
        Reserved for future use.

    Returns
    -------
    CostBreakdown
    """
    return CostBreakdown(
        capex=float(result["capex_annual"]),
        fuel=float(result["fuel_cost"]),
        electricity=float(result["electricity_cost"]),
        carbon=float(result["carbon_cost"]),
    )


def decompose_marginal_price(
    energy_price_cny_per_mwh: float,
    congestion_component: float = 0.0,
    loss_component: float = 0.0,
) -> dict[str, float]:
    """Decompose LMP into three components (Schweppe 1988).

    Locational Marginal Price = energy + congestion + loss::

        LMP = λ_energy + λ_congestion + λ_loss

    Parameters
    ----------
    energy_price_cny_per_mwh : float
        Energy component (system marginal price) [CNY/MWh].
    congestion_component : float
        Congestion component (transmission bottleneck premium) [CNY/MWh].
    loss_component : float
        Loss component (network heat loss premium) [CNY/MWh].

    Returns
    -------
    dict[str, float]
        ``energy``, ``congestion``, ``loss``, ``total`` [CNY/MWh].
    """
    return {
        "energy": energy_price_cny_per_mwh,
        "congestion": congestion_component,
        "loss": loss_component,
        "total": energy_price_cny_per_mwh + congestion_component + loss_component,
    }


# ---------------------------------------------------------------------------
# S10 T2: 财务指标——静态/动态回收期、IRR、NPV（spec v2 §3.1）
# ---------------------------------------------------------------------------


@dataclass
class FinancialMetrics:
    """财务指标汇总（口径：改造增量 / 新建全量）。

    Attributes
    ----------
    caliber : str
        ``"incremental"``（改造增量——年省费用为正收益）或 ``"full"``
        （新建全量——无收益侧，NPV 为负成本口径）。
    total_investment_cny : float
        第 0 期净投入 [CNY]（增量口径 = 改造方案 − do-nothing 的 CAPEX 差）。
    annual_net_cny : float
        年净现金流 [CNY/年]（增量口径 = do-nothing − 改造方案的 OPEX 差，
        即年省费用；全量口径 = −年 OPEX）。
    npv_cny : float
        净现值 [CNY]（30 年外推 + 残值 + 场景折现率）。
    irr : float | None
        内部收益率（年化）；纯成本流（无符号变化）→ None。
    payback_years : float | None
        静态回收期 [年]（累计净现金流转正时刻，线性插值）；永不回收 → None。
    discounted_payback_years : float | None
        动态回收期 [年]（累计折现净现金流转正时刻）；永不回收 → None。
    horizon_years : int
        外推年限（默认 30 年重复 + 残值 0，spec v2 P2 声明）。
    """

    caliber: str
    total_investment_cny: float
    annual_net_cny: float
    npv_cny: float
    irr: float | None
    payback_years: float | None
    discounted_payback_years: float | None
    horizon_years: int


def _as_float(value: Any, name: str) -> float:
    """Convert a finance-dict value to float with an explicit error. """
    if value is None:
        raise ValueError(f"finance dict must contain non-null '{name}'")
    return float(value)


def _finance_values(finance: Mapping[str, Any]) -> tuple[float, float]:
    """读取财务输入 dict 的 (capex_cny, opex_annual_cny) 两键。"""
    missing = [k for k in _FINANCE_KEYS if k not in finance]
    if missing:
        raise ValueError(f"finance dict missing keys: {', '.join(missing)}")
    return (
        _as_float(finance["capex_cny"], "capex_cny"),
        _as_float(finance["opex_annual_cny"], "opex_annual_cny"),
    )


def npv(cashflows: Sequence[float], discount_rate: float) -> float:
    """净现值 [CNY]：``Σ CF_k / (1 + r)^k``。

    ``cashflows[0]`` 为第 0 期（通常为负的投资额），``cashflows[k]`` 为第
    k 年年末净现金流。

    Parameters
    ----------
    cashflows : Sequence[float]
        现金流序列（投入为负、收益为正）。
    discount_rate : float
        年折现率（> −1；0.05 = 5%）。

    Returns
    -------
    float
        净现值 [CNY]。

    Raises
    ------
    ValueError
        空序列或 ``discount_rate <= -1``（折现因子无意义）。
    """
    if not cashflows:
        raise ValueError("cashflows must be non-empty")
    if discount_rate <= -1.0:
        raise ValueError(f"discount_rate must be > -1, got {discount_rate:g}")
    return sum(
        float(c) / (1.0 + discount_rate) ** k for k, c in enumerate(cashflows)
    )


def irr(
    cashflows: Sequence[float],
    *,
    guess: float = 0.10,
    max_iter: int = 100,
    tol: float = 1e-9,
) -> float:
    """内部收益率（年化）——使 NPV 为零的折现率。

    实现：牛顿迭代（对 r 的解析导数），不收敛时回退二分（在
    ``(-1, hi]`` 区间内找变号点）。numpy-financial 不可用时自实现
    （2026-08-07 实证：numpy_financial 不在依赖集——牛顿+二分即够）。

    Parameters
    ----------
    cashflows : Sequence[float]
        现金流序列（至少一个正值与一个负值）。
    guess : float, optional
        牛顿迭代初值（默认 0.10）。
    max_iter : int, optional
        牛顿与二分各自的最大迭代次数。
    tol : float, optional
        收敛容差（|NPV| ≤ tol）。

    Returns
    -------
    float
        IRR（年化，如 0.10 = 10%）。

    Raises
    ------
    ValueError
        现金流无符号变化（无实根，如纯成本流）或未在区间内找到变号点。
    """
    cf = [float(c) for c in cashflows]
    if len(cf) < 2 or not any(c < 0.0 for c in cf) or not any(c > 0.0 for c in cf):
        raise ValueError(
            "IRR undefined: cash flows must contain both signs "
            "(no sign change -> no real root)",
        )

    def _f(r: float) -> float:
        return sum(c / (1.0 + r) ** k for k, c in enumerate(cf))

    # -- 牛顿迭代 -----------------------------------------------------------
    r = guess
    for _ in range(max_iter):
        f = _f(r)
        if abs(f) <= tol:
            return r
        df = sum(-k * c / (1.0 + r) ** (k + 1) for k, c in enumerate(cf))
        if df == 0.0 or not math.isfinite(df):
            break
        r_new = r - f / df
        if r_new <= -1.0 or not math.isfinite(r_new):
            break
        if abs(r_new - r) <= 1e-12:
            r = r_new
            break
        r = r_new
        if abs(_f(r)) <= tol:
            return r

    # -- 二分兜底：r → -1⁺ 时 f 由最后非零现金流主导趋向 ±∞；r → ∞ 时 f → CF0
    lo = -0.999999
    hi = 1.0
    f_lo = _f(lo)
    f_hi = _f(hi)
    while f_lo * f_hi > 0.0 and hi < 1e9:
        hi *= 2.0
        f_hi = _f(hi)
    if f_lo * f_hi > 0.0:
        raise ValueError("IRR not found: no sign change in bracketing range")
    for _ in range(max_iter):
        mid = 0.5 * (lo + hi)
        f_mid = _f(mid)
        if abs(f_mid) <= tol or (hi - lo) < 1e-12:
            return mid
        if f_mid * f_lo < 0.0:
            hi = mid
            f_hi = f_mid
        else:
            lo = mid
            f_lo = f_mid
    return 0.5 * (lo + hi)


def payback_period(cashflows: Sequence[float]) -> float | None:
    """静态回收期 [年]——累计净现金流首次转正的时刻（年内线性插值）。

    Parameters
    ----------
    cashflows : Sequence[float]
        现金流序列（CF[0] 为第 0 期投入）。

    Returns
    -------
    float | None
        回收期 [年]；永不回收（累计终值 < 0）→ None；首期即非负 → 0.0。
    """
    cf = [float(c) for c in cashflows]
    if not cf:
        raise ValueError("cashflows must be non-empty")
    cum = cf[0]
    if cum >= 0.0:
        return 0.0
    for k in range(1, len(cf)):
        nxt = cum + cf[k]
        # 相对容差越过浮点残差（如 550/1.1 + 605/1.21 = -1.1e-13 ≈ 0）——
        # 量级 1e-9 相对，对工程口径不可见
        eps = 1e-9 * max(1.0, abs(cum), abs(cf[k]))
        if cf[k] == 0.0:
            # 零流量期无插值分母——跳期守卫（nxt == cum，此期累计不变化；
            # 曾在此处对 cf[k]==0 且 |cum| 在容差内时除零崩溃）
            cum = nxt
            continue
        if nxt >= -eps:
            return (k - 1) + (-cum) / cf[k]
        cum = nxt
    return None


def discounted_payback_period(
    cashflows: Sequence[float], discount_rate: float
) -> float | None:
    """动态回收期 [年]——累计折现净现金流首次转正的时刻（线性插值）。

    口径与 ``payback_period`` 一致，仅把每期现金流折现到第 0 期。

    Parameters
    ----------
    cashflows : Sequence[float]
        现金流序列。
    discount_rate : float
        年折现率（> −1）。

    Returns
    -------
    float | None
        回收期 [年]；永不回收 → None。

    Raises
    ------
    ValueError
        ``discount_rate <= -1``。
    """
    if discount_rate <= -1.0:
        raise ValueError(f"discount_rate must be > -1, got {discount_rate:g}")
    discounted = [
        float(c) / (1.0 + discount_rate) ** k for k, c in enumerate(cashflows)
    ]
    return payback_period(discounted)


def build_cashflow_stream(
    capex_cny: float,
    opex_annual_cny: float,
    *,
    horizon_years: int = 30,
    salvage_cny: float = 0.0,
) -> list[float]:
    """新建全量口径现金流序列（spec v2 多年期外推假设）。

    ``CF[0] = -capex_cny``（第 0 期一次性投入），``CF[1..horizon] = -opex``
    （逐年重复），期末加残值（默认 0）。

    Parameters
    ----------
    capex_cny : float
        未年化 CAPEX 总投入 [CNY]（SolveResult.capex_CNY）。
    opex_annual_cny : float
        分年 OPEX [CNY/年]（SolveResult.opex_annual_CNY）。
    horizon_years : int, optional
        外推年限（默认 30——spec v2 P2 声明"30 年重复 + 残值 0"）。
    salvage_cny : float, optional
        期末残值 [CNY]（默认 0）。

    Returns
    -------
    list[float]
        ``len == horizon_years + 1`` 的现金流序列。
    """
    if horizon_years <= 0:
        raise ValueError(f"horizon_years must be positive, got {horizon_years}")
    stream = [-float(capex_cny)]
    for k in range(1, horizon_years + 1):
        flow = -float(opex_annual_cny)
        if k == horizon_years:
            flow += float(salvage_cny)
        stream.append(flow)
    return stream


def incremental_cashflow_stream(
    retrofit_finance: Mapping[str, Any],
    baseline_finance: Mapping[str, Any],
    *,
    horizon_years: int = 30,
    salvage_cny: float = 0.0,
) -> list[float]:
    """改造增量口径现金流序列——改造方案 − do-nothing 基线（spec v2 §3.1）。

    ``CF[0] = -(capex_retrofit - capex_baseline)``（增量投资），
    ``CF[1..horizon] = opex_baseline - opex_retrofit``（年省费用，正值）。

    Parameters
    ----------
    retrofit_finance : Mapping[str, Any]
        改造方案财务 dict——含 ``capex_cny`` 与 ``opex_annual_cny``。
    baseline_finance : Mapping[str, Any]
        do-nothing 基线财务 dict（如 xian-legacy-001 求解结果）。
    horizon_years : int, optional
        外推年限（默认 30）。
    salvage_cny : float, optional
        期末残值 [CNY]（默认 0）。

    Returns
    -------
    list[float]
        ``len == horizon_years + 1`` 的增量现金流序列。

    Raises
    ------
    ValueError
        任一财务 dict 缺契约键（capex_cny / opex_annual_cny）。
    """
    r_capex, r_opex = _finance_values(retrofit_finance)
    b_capex, b_opex = _finance_values(baseline_finance)
    stream = [-(r_capex - b_capex)]
    for k in range(1, horizon_years + 1):
        flow = b_opex - r_opex
        if k == horizon_years:
            flow += float(salvage_cny)
        stream.append(flow)
    return stream


def financial_metrics(
    cashflows: Sequence[float],
    discount_rate: float,
    *,
    caliber: str,
    horizon_years: int,
) -> FinancialMetrics:
    """从现金流序列计算全部财务指标（NPV/IRR/静态/动态回收期）。

    纯成本流（无符号变化）时 IRR 报 ``None``（不抛异常——新建全量口径
    的常态）；回收期永不回收时报 ``None``。

    Parameters
    ----------
    cashflows : Sequence[float]
        现金流序列（任一口径函数产出）。
    discount_rate : float
        年折现率（场景 EconomicParams.discount_rate）。
    caliber : str
        ``"incremental"`` 或 ``"full"``。
    horizon_years : int
        外推年限（透传给 FinancialMetrics.horizon_years）。

    Returns
    -------
    FinancialMetrics
    """
    cf = [float(c) for c in cashflows]
    npv_cny = npv(cf, discount_rate)
    try:
        irr_value: float | None = irr(cf)
    except ValueError:
        irr_value = None
    payback = payback_period(cf)
    try:
        dpayback = discounted_payback_period(cf, discount_rate)
    except ValueError:
        dpayback = None
    return FinancialMetrics(
        caliber=caliber,
        total_investment_cny=-cf[0] if cf else 0.0,
        annual_net_cny=cf[1] if len(cf) > 1 else 0.0,
        npv_cny=npv_cny,
        irr=irr_value,
        payback_years=payback,
        discounted_payback_years=dpayback,
        horizon_years=horizon_years,
    )


def full_financial_metrics(
    finance: Mapping[str, Any],
    discount_rate: float,
    *,
    horizon_years: int = 30,
    salvage_cny: float = 0.0,
) -> FinancialMetrics:
    """新建场景全量口径财务指标（武汉/成都——无改造基线，不作增量）。

    现金流 = ``build_cashflow_stream``（CF0 = −CAPEX，年 −OPEX × 30 年）——
    无收益侧，NPV 为负成本口径，IRR 报 None（纯成本流）。

    Parameters
    ----------
    finance : Mapping[str, Any]
        财务 dict——含 ``capex_cny`` 与 ``opex_annual_cny``。
    discount_rate : float
        年折现率（场景 EconomicParams.discount_rate）。
    horizon_years : int, optional
        外推年限（默认 30）。
    salvage_cny : float, optional
        期末残值 [CNY]（默认 0）。

    Returns
    -------
    FinancialMetrics
        ``caliber == "full"``。
    """
    capex, opex = _finance_values(finance)
    stream = build_cashflow_stream(
        capex, opex, horizon_years=horizon_years, salvage_cny=salvage_cny
    )
    return financial_metrics(
        stream, discount_rate, caliber="full", horizon_years=horizon_years
    )


def retrofit_financial_metrics(
    retrofit_finance: Mapping[str, Any],
    baseline_finance: Mapping[str, Any],
    discount_rate: float,
    *,
    horizon_years: int = 30,
    salvage_cny: float = 0.0,
) -> FinancialMetrics:
    """改造场景增量口径财务指标（xian——增量现金流 = 改造方案 − do-nothing）。

    现金流 = ``incremental_cashflow_stream``（CF0 = −增量投资，
    年省费用 × 30 年）——改造经济学语义：回收期/IRR 衡量"省下的费用多久
    收回改造投入"。

    Parameters
    ----------
    retrofit_finance : Mapping[str, Any]
        改造方案财务 dict（含 ``capex_cny`` / ``opex_annual_cny``）。
    baseline_finance : Mapping[str, Any]
        do-nothing 基线财务 dict（xian-legacy-001 求解结果）。
    discount_rate : float
        年折现率（场景 EconomicParams.discount_rate）。
    horizon_years : int, optional
        外推年限（默认 30）。
    salvage_cny : float, optional
        期末残值 [CNY]（默认 0）。

    Returns
    -------
    FinancialMetrics
        ``caliber == "incremental"``。
    """
    stream = incremental_cashflow_stream(
        retrofit_finance, baseline_finance,
        horizon_years=horizon_years, salvage_cny=salvage_cny,
    )
    return financial_metrics(
        stream, discount_rate, caliber="incremental", horizon_years=horizon_years
    )
