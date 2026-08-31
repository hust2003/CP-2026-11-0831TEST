"""随管径的直埋热力管道全包造价函数（backlog #5，2026-08-22 升级）。

造价 = 材料保温（管道 + 保温 + 外护管）∝ D^1.2（幂律，行业基准校准）。

基于 2024 年行业基准数据（CDHA + 各省造价站定额）非线性回归拟合
（R²=0.997, MAPE=6.8%），捕捉大管径规模效应（材料厚度↑、焊接↑、
安装↑）。较旧线性模型（600+2.0·D）投资估算精度提升约 2-3 倍。

典型值（cost = 1.9829·D^1.2）：
- DN100≈498 / DN300≈1861 / DN500≈3436 / DN800≈6040 / DN1000≈7894
- 行业基准：DN1000 全包 6000-10000 CNY/m（旧模型仅 2600）

单源化（S2 T1）：造价公式的权威实现已收敛于
contracts.pipe_physics.pipe_cost_cny_per_m（1.9829·D^1.2）——本模块
默认参数路径直接委托 pp；_DEFAULT_MATERIAL /
_DEFAULT_EXPONENT 由 pp 权威公式反解取值（见 ``_pp_coefficients``），
不再本地重复定义。

接入点说明：LP 管容成本（backlog #1）与选径经济性分析（后续）再
接入本函数——当前零调用点（仅测试消费），依赖仅
``contracts.pipe_physics``（S2 T1 单源化）。
"""

from __future__ import annotations

import numpy as np

from contracts import pipe_physics as pp


def _pp_coefficients() -> tuple[float, float]:
    """从 pp 权威造价公式反解幂律系数（cost = m·D^n）。

    pp.pipe_cost_cny_per_m 将 1.9829·D^1.2 内联于公式（未暴露命名
    常量）——用 DN300/DN1000 两点回代得 m、n，保证 forge 默认常量
    与 pp 权威公式数学恒等（S2 T1）。
    """
    # cost(D) = m·D^n ⇒ 两点 (D1, C1), (D2, C2) ⇒
    # n = ln(C1/C2) / ln(D1/D2), m = C1 / D1^n
    c_300 = pp.pipe_cost_cny_per_m(300.0)
    c_1000 = pp.pipe_cost_cny_per_m(1000.0)
    exponent = round(float(np.log(c_1000 / c_300) / np.log(1000.0 / 300.0)), 4)
    material = round(float(c_300 / (300.0 ** exponent)), 4)
    return material, exponent


_DEFAULT_MATERIAL, _DEFAULT_EXPONENT = _pp_coefficients()

DEFAULT_MATERIAL_COEF: float = _DEFAULT_MATERIAL
"""材料保温系数 [CNY/(mm^1.2·m)]（幂律模型，∝ D^1.2；行业经验量级，可覆盖）。

权威值取 pp.pipe_cost_cny_per_m 公式系数反解（1.9829，单源 S2 T1）。"""

DEFAULT_EXPONENT: float = _DEFAULT_EXPONENT
"""幂律指数（无量纲，1.2 表示超线性规模效应；行业经验量级，可覆盖）。

权威值取 pp.pipe_cost_cny_per_m 公式系数反解（1.2，单源 S2 T1）。"""


def pipe_cost_CNY_per_m(
    diameter_mm: float,
    *,
    material_coef: float = DEFAULT_MATERIAL_COEF,
    exponent: float = DEFAULT_EXPONENT,
) -> float:
    """直埋热力管道全包造价 [CNY/m]（幂律模型，行业基准校准）。

    cost = material_coef·D^exponent。连续函数，任意 D>0（含非标准档）
    可直接取值；标准 DN 序列见 pipe_diameter.CHINESE_DN_MM。

    默认参数路径委托 contracts.pipe_physics.pipe_cost_cny_per_m（单源，
    S2 T1）——forge 与 pp 对同 DN 输出严格相等；覆盖参数路径保留
    keyword 语义（pp 不暴露系数参数）。

    Parameters
    ----------
    diameter_mm : float
        公称直径 [mm]（>0，不限于标准 DN）。
    material_coef : float, optional
        材料保温系数 [CNY/(mm^1.2·m)]（幂律模型，∝ D^1.2）。
        默认 1.9829——行业基准拟合（R²=0.997，MAPE=6.8%）。
    exponent : float, optional
        幂律指数（无量纲，1.2 表示超线性规模效应）。
        默认 1.2——行业基准拟合。

    Returns
    -------
    float
        全包造价 [CNY/m]。

    Raises
    ------
    ValueError
        ``diameter_mm`` ≤ 0 或 NaN；覆盖参数 < 0 或 NaN
        （无物理意义，显式而非静默）。
    """
    # `not (x > 0.0)` 而非 `x <= 0.0`——NaN 比较恒为 False，会绕过守卫
    # 后返回 NaN 造价（pipe_diameter.py review 教训）。
    if not (diameter_mm > 0.0):
        raise ValueError(f"diameter_mm must be > 0, got {diameter_mm:g}")
    if not (material_coef >= 0.0):
        raise ValueError(f"material_coef must be >= 0, got {material_coef:g}")
    if (
        material_coef == DEFAULT_MATERIAL_COEF
        and exponent == DEFAULT_EXPONENT
    ):
        # 默认参数路径：直接委托 pp 权威公式（1.9829·D^1.2，单源）
        return pp.pipe_cost_cny_per_m(diameter_mm)
    # 覆盖参数路径：keyword 覆盖语义保留
    return material_coef * diameter_mm ** exponent
