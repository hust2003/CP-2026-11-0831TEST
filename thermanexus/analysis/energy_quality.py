"""能质系数 ε = Ex/Q 模型——定量比较不同载能体的品质。

基于 Lin et al. (2026) Energy 349, 140645 的定义。能质系数
将各能流的㶲/能量比标准化，使电力、热能、生物质能在同一尺度上比较。

电力 ε_e = 1（最高品位，完全可转换为功）。
热负荷 ε_h 由供回水温度和环境温度决定（Eq. 4）。
设备能质系数——热泵、太阳能、生物质 CHP、工业余热——体现各技术
将一次能源转换为可用热能时的㶲效率特征。

所有函数均为纯数学计算，零依赖（仅 Python 标准库 math）。

参考文献
--------
- Lin et al. (2026) §2.1.2–2.1.4
- 推导：``docs/derivations/physics/G1-exergy-efficiency.md``（计划中）
"""

from __future__ import annotations

import math

# =============================================================================
# 热负荷能质系数
# =============================================================================


def heating_load_quality_coeff(
    t_supply_c: float,
    t_return_c: float,
    t_ambient_c: float,
) -> float:
    """ε_h——热负荷能质系数（Eq. 4）。

    衡量末端用户接收的热能品质。供回水温差越小、环境温度越高，
    则 ε_h 越低（热能品位接近环境，做功用潜力小）。

    参数
    ----------
    t_supply_c : float
        一次管网供水温度 [°C]。
    t_return_c : float
        一次管网回水温度 [°C]。
    t_ambient_c : float
        室外环境温度 [°C]。

    返回
    -------
    float
        热负荷能质系数 ε_h，无量纲。

    注
    ----
    内部使用开尔文温度计算 ln(T_sup/T_re) 项。
    (T_sup - T_re) 温差在 °C 和 K 下数值相同。
    """
    ts = t_supply_c + 273.15
    tr = t_return_c + 273.15
    ta = t_ambient_c + 273.15
    delta_t = t_supply_c - t_return_c  # same in K

    if delta_t <= 0.0:
        return 0.0

    ln_ratio = math.log(ts / tr)
    epsilon = 1.0 - ta * ln_ratio / delta_t
    return float(max(0.0, min(1.0, epsilon)))


# =============================================================================
# 设备能质系数
# =============================================================================


def heat_pump_quality_coeff(
    cop: float | None = None,
    t_condenser_c: float | None = None,
    t_evaporator_c: float | None = None,
) -> float:
    """ε_EHP——电热泵能质系数（Eq. 9）。

    热泵以电力驱动，消耗最高品位能源（ε_e=1）。ε_EHP 定义为 1/COP，
    即每单位热能输出所消耗的电力当量。COP 越高，ε_EHP 越低。

    参数
    ----------
    cop : float or None
        实际能效比（含非理想循环损失）。若提供，直接取 1/cop。
    t_condenser_c : float or None
        冷凝温度 [°C]（供热侧）。用于 Carnot 理论值计算。
    t_evaporator_c : float or None
        蒸发温度 [°C]（取热侧）。用于 Carnot 理论值计算。

    返回
    -------
    float
        电热泵能质系数 ε_EHP，无量纲。

    注
    ----
    - cop 优先：若提供 cop 则直接计算，否则以 Carnot 公式估算。
    - Carnot 公式：ε_EHP = 1 - T_evaporator / T_condenser（开尔文）。
    - 对应 Lin 论文中式 (9)：ε_EHP = 1/COP = 1 - T_low/T_high。
    """
    if cop is not None and cop > 0.0:
        eps = 1.0 / cop
        return float(max(0.0, min(1.0, eps)))

    if t_condenser_c is not None and t_evaporator_c is not None:
        th = t_condenser_c + 273.15
        tl = t_evaporator_c + 273.15
        if th <= 0.0:
            return 1.0
        eps = 1.0 - tl / th
        return float(max(0.0, min(1.0, eps)))

    raise ValueError(
        "Provide either cop, or t_condenser_c + t_evaporator_c"
    )


def solar_thermal_quality_coeff(
    epsilon_h: float,
    eta_shs: float,
) -> float:
    """ε_SHS——太阳能集热系统能质系数（Eq. 12b）。

    太阳能本质为辐射热，实际温度极高（≈5780 K），理论 ε 接近 1。
    但若太阳能未被利用即浪费，工程上采用"末端匹配"定义：
    其等效品质取决于实际利用时的热损失。Eq. 12b 针对实际工程场景。

    参数
    ----------
    epsilon_h : float
        末端热负荷能质系数 ε_h。
    eta_shs : float
        太阳能集热系统总热效率（含光热转换与热损），无量纲。

    返回
    -------
    float
        太阳能集热能质系数 ε_SHS，无量纲。

    注
    ----
    对应 Lin 论文中式 (12b)。理论值 ε_SHS_theoretical ≈ 1（Eq. 12a）。
    """
    eps = epsilon_h * eta_shs
    return float(max(0.0, min(1.0, eps)))


def biomass_chp_quality_coeff(
    t_combustion_c: float,
    t_ambient_std_c: float = 25.0,
) -> float:
    """ε_CHP——生物质 CHP 能质系数（Eq. 13b）。

    基于实际燃烧温度计算的燃料能质系数。生物质燃料的理论化学㶲
    （Eq. 13a）通常因设备耐温限制而无法完全实现，工程上采用
    等效燃烧温度计算。

    参数
    ----------
    t_combustion_c : float
        实际燃烧温度 [°C]。
    t_ambient_std_c : float
        标准环境温度 [°C]，默认 25°C（298.15 K）。

    返回
    -------
    float
        生物质 CHP 能质系数 ε_CHP，无量纲。

    注
    ----
    对应 Lin 论文中式 (13b)。例：T_comb=1300°C, T_a=20°C
    → ε_CHP = 0.62（论文 Table 3-1 计算值）。
    """
    tc = t_combustion_c + 273.15
    ta = t_ambient_std_c + 273.15
    delta_t = t_combustion_c - t_ambient_std_c  # same in K

    if delta_t <= 0.0:
        return 0.0

    ln_ratio = math.log(tc / ta)
    eps = 1.0 - ta * ln_ratio / delta_t
    return float(max(0.0, min(1.0, eps)))


def waste_heat_quality_coeff(
    epsilon_h: float,
    eta_wh: float,
) -> float:
    """ε_WH——工业余热能质系数（Eq. 15a）。

    工业余热若不利用即浪费，与太阳能类似。定义方式参考太阳能集热
    （Eq. 12b），以热效率修正末端匹配品质。余热利用的㶲效率恒为 1
    （Eq. 15b：η_ex,WH = 1），意味着㶲损为零——这是工业余热
    在㶲框架中优先级最高的理论基础。

    参数
    ----------
    epsilon_h : float
        末端热负荷能质系数 ε_h。
    eta_wh : float
        工业余热利用总效率（含热损失与换热器效率），无量纲。

    返回
    -------
    float
        工业余热能质系数 ε_WH，无量纲。

    注
    ----
    对应 Lin 论文中式 (15a)。η_ex,WH = 1（Eq. 15b）表明
    余热利用过程无㶲损，应优先于其他热源使用。
    """
    eps = epsilon_h * eta_wh
    return float(max(0.0, min(1.0, eps)))


# =============================================================================
# 系统㶲效率
# =============================================================================


def system_exergy_efficiency(
    output_energy_mwh: dict[str, float],
    output_epsilon: dict[str, float],
    input_energy_mwh: dict[str, float],
    input_epsilon: dict[str, float],
) -> float:
    """η_ex——系统㶲效率（Eq. 16）。

    η_ex = Σ E_out,i · ε_out,i / Σ E_in,i · ε_in,i

    分子为收入㶲（用户接收的可利用㶲），分母为消耗㶲（系统输入的各能流
    按品质加权后的㶲总量）。

    参数
    ----------
    output_energy_mwh : dict[str, float]
        各输出能流的能量值 [MWh]。键为能流标识符。
    output_epsilon : dict[str, float]
        各输出能流对应的能质系数 ε_out。
    input_energy_mwh : dict[str, float]
        各输入能流的能量值 [MWh]。键为能流标识符。
    input_epsilon : dict[str, float]
        各输入能流对应的能质系数 ε_in。

    返回
    -------
    float
        系统㶲效率 η_ex，在 [0, 1] 范围内。

    注
    ----
    对应 Lin 论文中式 (16)。分母为零时返回 0.0。
    """
    ex_out = sum(
        output_energy_mwh.get(k, 0.0) * output_epsilon.get(k, 0.0)
        for k in set(output_energy_mwh) | set(output_epsilon)
    )
    ex_in = sum(
        input_energy_mwh.get(k, 0.0) * input_epsilon.get(k, 0.0)
        for k in set(input_energy_mwh) | set(input_epsilon)
    )

    if ex_in <= 0.0:
        return 0.0
    return float(max(0.0, min(1.0, ex_out / ex_in)))


# =============================================================================
# 常用能质系数常数
# =============================================================================

ELECTRICITY_QUALITY_COEFF: float = 1.0
"""电力能质系数 ε_e = 1（最高品位，完全可转换为功）。
对应 Lin 论文中 "Electrical energy, regarded as the highest quality
of energy, has ε_e = 1"（§2.1.3.2）。"""
