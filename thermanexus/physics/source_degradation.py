"""热源衰减模型——设备寿命期内能力衰减 + 剩余寿命经济评估。

纯物理计算。零 Pyomo 依赖。提供热源龄期 → 衰减后容量映射，
为利旧热源出力上界（C17 / C1 capacity limit）与设备更新决策
提供依据。

衰减模型（半寿命参数化）
-----------------------
以半寿命 ``h``（容量降至 50% 的龄期）为锚点，幂律衰减::

    f(age) = 1 − 0.5 · (age / h)^p

- ``f(0) = 1``（新设备），``f(h) = 0.5``（半寿命）。
- 形状指数 ``p`` 控制曲率（默认 1.5，凸衰减——前期慢后期加速），
  与管道老化同形。
- 寿命终止（``f = 0``）对应龄期 ``T_end = h · 2^(1/p)``。

燃气轮机按规格锚定 ``h = 5yr``（5 年 → 50%）。

剩余寿命
--------
降至阈值 ``θ`` 的剩余寿命（反解）::

    t(θ) = h · (2·(1 − θ))^(1/p) − age

- ``θ = 0.5`` → ``t = h − age``（距半寿命剩余）；
- ``θ = 0`` → ``t = h·2^(1/p) − age``（距完全失效剩余）。

材料参数
--------
- gas_chp / gas_turbine     燃气轮机/燃气CHP   h=5yr  （规格锚定）
- coal_chp                燃煤机/燃煤CHP       h=8yr
- gas_boiler             燃气锅炉            h=10yr
- biomass_boiler          生物质锅炉          h=8yr
- heat_pump              热泵              h=12yr
- electric_boiler         电锅炉            h=15yr
- solar_thermal           太阳能集热         h=20yr
- waste_heat              工业余热          h=10yr

参考文献
----------
B4——燃烧热源（燃煤/燃气/生物质锅炉效率）
B5——余热 + 电锅炉
C2——热源寿命期模型（本模块）
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np

# ---------------------------------------------------------------------------
# Source degradation parameters (half-life calibrated)
# ---------------------------------------------------------------------------

SourceDegradationType = Literal[
    "gas_chp",
    "gas_turbine",
    "coal_chp",
    "gas_boiler",
    "biomass_boiler",
    "heat_pump",
    "electric_boiler",
    "solar_thermal",
    "waste_heat",
]


@dataclass(frozen=True)
class SourceDegradationParams:
    """单类热源设备的衰减参数。

    Attributes
    ----------
    half_life_years : float
        半寿命 h [yr]——容量降至额定值 50% 的龄期。
    shape_exponent : float
        形状指数 p（默认 1.5，凸衰减）。
    description : str
        设备描述（中文）。
    """

    half_life_years: float
    shape_exponent: float
    description: str


# 热源衰减参数表（h = 半寿命）
_SOURCE_DEGRADATION: dict[str, SourceDegradationParams] = {
    "gas_chp": SourceDegradationParams(
        half_life_years=5.0,
        shape_exponent=1.5,
        description="燃气轮机/燃气CHP（规格锚定：5yr → 50%）",
    ),
    "gas_turbine": SourceDegradationParams(
        half_life_years=5.0,
        shape_exponent=1.5,
        description="燃气轮机（规格锚定：5yr → 50%）",
    ),
    "coal_chp": SourceDegradationParams(
        half_life_years=8.0,
        shape_exponent=1.5,
        description="燃煤机/燃煤CHP",
    ),
    "gas_boiler": SourceDegradationParams(
        half_life_years=10.0,
        shape_exponent=1.5,
        description="燃气锅炉",
    ),
    "biomass_boiler": SourceDegradationParams(
        half_life_years=8.0,
        shape_exponent=1.5,
        description="生物质锅炉",
    ),
    "heat_pump": SourceDegradationParams(
        half_life_years=12.0,
        shape_exponent=1.5,
        description="热泵",
    ),
    "electric_boiler": SourceDegradationParams(
        half_life_years=15.0,
        shape_exponent=1.5,
        description="电锅炉",
    ),
    "solar_thermal": SourceDegradationParams(
        half_life_years=20.0,
        shape_exponent=1.5,
        description="太阳能集热",
    ),
    "waste_heat": SourceDegradationParams(
        half_life_years=10.0,
        shape_exponent=1.5,
        description="工业余热",
    ),
}


def _lookup_source(degradation_type: str) -> SourceDegradationParams:
    """查询热源衰减参数；未知类型抛出 ValueError。"""
    try:
        return _SOURCE_DEGRADATION[degradation_type]
    except KeyError:
        supported = ", ".join(sorted(_SOURCE_DEGRADATION.keys()))
        raise ValueError(
            f"未知热源类型 '{degradation_type}'。支持的类型: {supported}"
        ) from None


# ---------------------------------------------------------------------------
# Core degradation functions
# ---------------------------------------------------------------------------

def capacity_factor(age: float | np.ndarray, degradation_type: str) -> float | np.ndarray:
    """容量衰减系数 [0, 1]——给定龄期与热源类型。

    幂律衰减 ``f = 1 − 0.5·(age/h)^p``，以半寿命 ``h`` 锚定。
    新设备（age=0）返回 1，半寿命时返回 0.5。支持标量与数组。

    Parameters
    ----------
    age : float or np.ndarray
        设备龄期 [yr]。负值按 0 处理（新设备）。
    degradation_type : str
        热源类型标识符（见 ``_SOURCE_DEGRADATION``）。

    Returns
    -------
    float or np.ndarray
        容量衰减系数 [0, 1]。
    """
    params = _lookup_source(degradation_type)
    age_arr = np.asarray(age, dtype=float)
    age_clamped = np.where(age_arr < 0.0, 0.0, age_arr)
    ratio = age_clamped / params.half_life_years
    factor = 1.0 - 0.5 * np.power(ratio, params.shape_exponent)
    factor = np.where(factor < 0.0, 0.0, factor)
    if isinstance(age, (int, float)):
        return float(factor)
    return factor


def degraded_capacity(
    nominal_capacity_mw: float | np.ndarray,
    age: float | np.ndarray,
    degradation_type: str,
) -> float | np.ndarray:
    """衰减后剩余容量 [MW] = 额定容量 × 容量衰减系数。

    Parameters
    ----------
    nominal_capacity_mw : float or np.ndarray
        设备额定容量 [MW]（新设备时）。
    age : float or np.ndarray
        设备龄期 [yr]。
    degradation_type : str
        热源类型标识符。

    Returns
    -------
    float or np.ndarray
        衰减后剩余容量 [MW]。
    """
    return nominal_capacity_mw * capacity_factor(age, degradation_type)


def end_of_life_age(degradation_type: str) -> float:
    """寿命终止龄期 [yr]——容量衰减至 0 对应的龄期 ``T_end = h·2^(1/p)``。

    Parameters
    ----------
    degradation_type : str
        热源类型标识符。

    Returns
    -------
    float
        寿命终止龄期 [yr]。
    """
    params = _lookup_source(degradation_type)
    return float(params.half_life_years * 2.0 ** (1.0 / params.shape_exponent))


def remaining_life_years(
    age: float,
    degradation_type: str,
    threshold: float = 0.5,
) -> float:
    """距容量衰减至阈值的剩余寿命 [yr]。

    反解幂律 ``θ = 1 − 0.5·((age + t)/h)^p``::

        t = h · (2·(1 − θ))^(1/p) − age

    当前龄期已超过阈值对应龄期时返回 0。

    Parameters
    ----------
    age : float
        当前设备龄期 [yr]。
    degradation_type : str
        热源类型标识符。
    threshold : float
        容量阈值 [0, 1]（默认 0.5 = 半寿命）。

    Returns
    -------
    float
        剩余寿命 [yr]（≥ 0）。
    """
    params = _lookup_source(degradation_type)
    if not 0.0 <= threshold <= 1.0:
        raise ValueError(f"threshold ∈ [0, 1]，得到 {threshold}")
    # 阈值对应的临界龄期
    critical_age = params.half_life_years * (2.0 * (1.0 - threshold)) ** (
        1.0 / params.shape_exponent
    )
    return float(max(0.0, critical_age - age))


# ---------------------------------------------------------------------------
# Economic assessment & report
# ---------------------------------------------------------------------------

@dataclass
class SourceDegradationReport:
    """单台设备衰减评估报告。

    Attributes
    ----------
    degradation_type : str
        热源类型标识符。
    age_years : float
        当前设备龄期 [yr]。
    capacity_factor : float
        容量衰减系数 [0, 1]。
    degraded_capacity_mw : float
        衰减后剩余容量 [MW]。
    nominal_capacity_mw : float
        额定容量 [MW]。
    remaining_life_years : float
        距阈值的剩余寿命 [yr]（默认 threshold=0.5）。
    end_of_life_age : float
        寿命终止龄期 [yr]（容量衰减至 0）。
    recommendation : str
        运维/更新建议（中文）。
    """

    degradation_type: str
    age_years: float
    capacity_factor: float
    degraded_capacity_mw: float
    nominal_capacity_mw: float
    remaining_life_years: float
    end_of_life_age: float
    recommendation: str


def _recommend(factor: float, remaining: float) -> str:
    """基于容量系数与剩余寿命给出建议。

    Returns
    -------
    str
        运维/更新建议。
    """
    if factor >= 0.8:
        return "运行状态良好，按计划维护"
    if factor >= 0.5:
        return "性能下降，加强监测与预防性维护"
    if remaining > 0:
        return "显著衰减，建议规划设备更新"
    return "已达寿命终止，建议立即更换"


def assess_source(
    age: float,
    degradation_type: str,
    nominal_capacity_mw: float,
    threshold: float = 0.5,
) -> SourceDegradationReport:
    """单台设备衰减综合评估——龄期 + 类型 + 额定容量 → 报告。

    Parameters
    ----------
    age : float
        当前设备龄期 [yr]。
    degradation_type : str
        热源类型标识符。
    nominal_capacity_mw : float
        设备额定容量 [MW]（新设备时）。
    threshold : float
        剩余寿命容量阈值（默认 0.5 = 半寿命）。

    Returns
    -------
    SourceDegradationReport
        衰减评估报告。
    """
    factor = float(capacity_factor(age, degradation_type))
    remaining = remaining_life_years(age, degradation_type, threshold)
    return SourceDegradationReport(
        degradation_type=degradation_type,
        age_years=age,
        capacity_factor=factor,
        degraded_capacity_mw=nominal_capacity_mw * factor,
        nominal_capacity_mw=nominal_capacity_mw,
        remaining_life_years=remaining,
        end_of_life_age=end_of_life_age(degradation_type),
        recommendation=_recommend(factor, remaining),
    )
