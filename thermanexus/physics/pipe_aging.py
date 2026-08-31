"""管道老化模型——剩余能力衰减曲线（基于 CJJ/T 185 规范）。

纯物理计算。零 Pyomo 依赖。提供管材龄期 → 剩余能力系数映射，
供利旧管网输送能力折算（C17 ``existing_pipe_capacity``）与
管网更换决策消费。

衰减模型（幂律）
-----------------
剩余能力系数::

    f(age) = max(0, 1 − (age / L)^p)

其中 ``L`` 为材料特征寿命（年），``p`` 为形状指数：
- ``p > 1``：凸衰减（前期慢、后期加速）——腐蚀主导的老化典型形；
- ``p = 1``：线性衰减。

``f(0) = 1``（新管），``f(L) = 0``（完全失效）。材料参数依
CJJ/T 185-2018《城镇供热管网老化评估技术规程》与工程经验取值。

材料参数
--------
- steel          钢管（带阴极保护）  L=30yr, p=1.5
- cast_iron      铸铁                L=20yr, p=1.3
- pre_insulated  预制保温钢管         L=30yr, p=1.5
- copper         铜管                L=25yr, p=1.4
- pe             塑料管（PE/PE-RT）   L=25yr, p=1.6

参考文献
----------
C1——管段热损（指数衰减 → 分段线性）
CJJ/T 185-2018——城镇供热管网老化评估技术规程
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np

# ---------------------------------------------------------------------------
# Material aging parameters (CJJ/T 185-2018)
# ---------------------------------------------------------------------------

Material = Literal[
    "steel", "cast_iron", "pre_insulated", "copper", "pe",
]


@dataclass(frozen=True)
class PipeAgingParams:
    """单种管材的老化参数。

    Attributes
    ----------
    characteristic_life_years : float
        特征寿命 L [yr]——f(L) = 0 的龄期。
    shape_exponent : float
        形状指数 p——控制衰减曲率（p>1 凸衰减，腐蚀主导型）。
    description : str
        材料描述（中文）。
    """

    characteristic_life_years: float
    shape_exponent: float
    description: str


# CJJ/T 185-2018 材料参数表
_PIPE_MATERIAL_AGING: dict[str, PipeAgingParams] = {
    "steel": PipeAgingParams(
        characteristic_life_years=30.0,
        shape_exponent=1.5,
        description="钢管（带阴极保护）",
    ),
    "cast_iron": PipeAgingParams(
        characteristic_life_years=20.0,
        shape_exponent=1.3,
        description="铸铁",
    ),
    "pre_insulated": PipeAgingParams(
        characteristic_life_years=30.0,
        shape_exponent=1.5,
        description="预制保温钢管",
    ),
    "copper": PipeAgingParams(
        characteristic_life_years=25.0,
        shape_exponent=1.4,
        description="铜管",
    ),
    "pe": PipeAgingParams(
        characteristic_life_years=25.0,
        shape_exponent=1.6,
        description="塑料管（PE/PE-RT）",
    ),
}


def _lookup_material(material: str) -> PipeAgingParams:
    """查询管材参数；未知材料抛出 ValueError（列出支持材料）。"""
    try:
        return _PIPE_MATERIAL_AGING[material]
    except KeyError:
        supported = ", ".join(sorted(_PIPE_MATERIAL_AGING.keys()))
        raise ValueError(
            f"未知管材 '{material}'。支持的材料: {supported}"
        ) from None


# ---------------------------------------------------------------------------
# Core aging functions
# ---------------------------------------------------------------------------

def aging_factor(age: float | np.ndarray, material: str) -> float | np.ndarray:
    """剩余能力系数 [0, 1]——给定龄期与材料。

    幂律衰减 ``f = max(0, 1 − (age/L)^p)``。新管（age=0）返回 1，
    龄期 ≥ 特征寿命返回 0。支持标量与 NumPy 数组（向量化）。

    Parameters
    ----------
    age : float or np.ndarray
        管龄 [yr]。负值按 0 处理（新管）。
    material : str
        材料标识符（见 ``_PIPE_MATERIAL_AGING``）。

    Returns
    -------
    float or np.ndarray
        剩余能力系数 [0, 1]（1 = 新管，0 = 完全失效）。
    """
    params = _lookup_material(material)
    age_arr = np.asarray(age, dtype=float)
    # 负龄期 clamp 到新管
    age_clamped = np.where(age_arr < 0.0, 0.0, age_arr)
    ratio = age_clamped / params.characteristic_life_years
    factor = 1.0 - np.power(ratio, params.shape_exponent)
    factor = np.where(factor < 0.0, 0.0, factor)
    # 保持标量返回类型
    if isinstance(age, (int, float)):
        return float(factor)
    return factor


def degraded_capacity(
    capacity_mw: float | np.ndarray,
    age: float | np.ndarray,
    material: str,
) -> float | np.ndarray:
    """衰减后剩余输送能力 [MW] = 原能力 × 剩余能力系数。

    Parameters
    ----------
    capacity_mw : float or np.ndarray
        管道（新管时）额定输送能力 [MW]。
    age : float or np.ndarray
        管龄 [yr]。
    material : str
        材料标识符。

    Returns
    -------
    float or np.ndarray
        衰减后剩余输送能力 [MW]。
    """
    return capacity_mw * aging_factor(age, material)


def remaining_life_years(
    age: float,
    material: str,
    threshold: float = 0.5,
) -> float:
    """距剩余能力系数降至阈值的剩余寿命 [yr]。

    反解幂律 ``threshold = 1 − ((age + t)/L)^p``::

        t = L · (1 − threshold)^(1/p) − age

    当前龄期已超过阈值对应龄期时返回 0。

    Parameters
    ----------
    age : float
        当前管龄 [yr]。
    material : str
        材料标识符。
    threshold : float
        剩余能力阈值 [0, 1]（默认 0.5 = 半寿命）。

    Returns
    -------
    float
        剩余寿命 [yr]（≥ 0）。
    """
    params = _lookup_material(material)
    if not 0.0 < threshold <= 1.0:
        raise ValueError(f"threshold ∈ (0, 1]，得到 {threshold}")
    # 阈值对应的临界龄期
    critical_age = params.characteristic_life_years * (1.0 - threshold) ** (
        1.0 / params.shape_exponent
    )
    return float(max(0.0, critical_age - age))


# ---------------------------------------------------------------------------
# Condition grading & report
# ---------------------------------------------------------------------------

# CJJ/T 185 老化评估分级（剩余能力系数 → 状态）
_CONDITION_GRADES: list[tuple[float, str, str]] = [
    (0.8, "good", "良好——正常运行"),
    (0.5, "fair", "一般——加强监测"),
    (0.3, "poor", "较差——规划更换"),
    (0.0, "critical", "失效——建议更换"),
]


def _grade(factor: float) -> tuple[str, str]:
    """返回 (grade, recommendation)。"""
    for lo, grade, rec in _CONDITION_GRADES:
        if factor >= lo:
            return grade, rec
    return _CONDITION_GRADES[-1][1], _CONDITION_GRADES[-1][2]


@dataclass
class PipeAgingReport:
    """单管段老化评估报告。

    Attributes
    ----------
    material : str
        材料标识符。
    age_years : float
        当前管龄 [yr]。
    aging_factor : float
        剩余能力系数 [0, 1]。
    degraded_capacity_mw : float
        衰减后剩余输送能力 [MW]。
    original_capacity_mw : float
        新管额定输送能力 [MW]。
    remaining_life_years : float
        距半寿命（factor=0.5）的剩余寿命 [yr]。
    grade : str
        老化分级（good / fair / poor / critical）。
    recommendation : str
        运维建议（中文）。
    """

    material: str
    age_years: float
    aging_factor: float
    degraded_capacity_mw: float
    original_capacity_mw: float
    remaining_life_years: float
    grade: str
    recommendation: str


def assess_pipe(
    age: float,
    material: str,
    original_capacity_mw: float,
    threshold: float = 0.5,
) -> PipeAgingReport:
    """单管段老化综合评估——龄期 + 材料 + 额定能力 → 报告。

    Parameters
    ----------
    age : float
        当前管龄 [yr]。
    material : str
        材料标识符。
    original_capacity_mw : float
        新管额定输送能力 [MW]。
    threshold : float
        剩余寿命阈值（默认 0.5 = 半寿命）。

    Returns
    -------
    PipeAgingReport
        老化评估报告。
    """
    factor = float(aging_factor(age, material))
    grade, recommendation = _grade(factor)
    return PipeAgingReport(
        material=material,
        age_years=age,
        aging_factor=factor,
        degraded_capacity_mw=original_capacity_mw * factor,
        original_capacity_mw=original_capacity_mw,
        remaining_life_years=remaining_life_years(age, material, threshold),
        grade=grade,
        recommendation=recommendation,
    )
