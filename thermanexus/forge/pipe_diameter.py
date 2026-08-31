"""按经济比摩阻选径（供热工程 §9.6，backlog #4）。

将 composer/legacy_generator.py 的 ``_required_diameter_mm``（v=2.0 m/s、
ΔT=25°C 假设、DN 序列至 1000）迁移升级为场景装配层的标准选径：

- DN 序列扩展至 1600（附录 9-1）
- 选径按经济比摩阻上限 70 Pa/m（主干线设计平均比摩阻 30–70 Pa/m，§9.6）
- 校核双指标（§9.6《热网标准》）：DN≥400 → v≤3.5 m/s；DN<400 → R≤300 Pa/m
- 供回水温度由调用方传入（场景温度制度），不硬编码 ΔT

水力公式（书 04 章）：
- G [kg/s] = Q[MW]×1e6 / (c·ΔT)，c = 4186 J/(kg·K)（书 4.186 kJ）
- v [m/s] = 4G/(πρd²)，d [m]
- Re = vd/γ
- R = λ/d · ρv²/2（式 4-2，Pa/m）
- λ = 0.11·(K/d + 68/Re)^0.25（式 4-12 阿里特苏里，K、d 同单位）
- 室外热水网路当量绝对粗糙度 K = 0.5 mm

物性取值（ρ/γ/K/cp）的权威源已收敛于 contracts.pipe_physics（S2 T1
单源化）——本模块直接引用 pp 常量，不再本地重复定义：ρ≈975 kg/m³
（75°C 饱和水密度 974.9 kg/m³）、γ≈0.4e-6 m²/s（75°C 运动粘度
~0.38e-6 m²/s 量级）、K=0.5 mm、c=4186 J/(kg·K)。式 4-2/4-12 的
实现委托 pp.specific_friction_pa_per_m（单源），本模块只保留选径
循环结构（经济比摩阻 70 Pa/m 上限 + 双指标校核——与 pp 的纯原语
函数组合方式不同，见 pp 模块 docstring）。ρ/γ/K/cp 权威值均在 pp：
γ 固定取 pp.GAMMA_M2_PER_S、**不可覆盖**（R 计算统一由 pp 原语完成，
本模块的 kinematic_viscosity_m2_per_s 参数仅保留签名、不再重算 Re）；
ρ/K/cp 默认值引用 pp 常量，仍可覆盖。

设计负荷口径（迁移 legacy）：段负荷取两端 zone 设计负荷的平均
(Qa+Qb)/2。局限：环状网 Hardy-Cross 再分流可能使实际流量超过该口径
（8/5 实证 0→3 需 578 MW 而 LP 原始 401.6 MW）——属水力反馈环调参
范畴，forge 通用口径保持平均。
"""

from __future__ import annotations

import logging
import math

from contracts import pipe_physics as pp

# Chinese standard nominal diameters [mm], 供热工程附录 9-1（100–1600）。
# S2 T1 单源化：即 contracts.pipe_physics.DN_MM 的同对象引用（原本地 18
# 档定义与 pp 完全一致，删除防漂移）。注意：与 pipe_sizing.py 的
# `_CHINESE_DN_TABLE`（200–1200，LP 枚举用）有意不同——本表是选径专用
# （设计定径覆盖 100–1600 全档）；若两表需要统一（选径/枚举共用一套
# DN），届时合并。
CHINESE_DN_MM: tuple[float, ...] = pp.DN_MM
"""标准公称直径序列 [mm]（供热工程附录 9-1，100–1600，18 档）——pp.DN_MM 引用。"""

ECONOMIC_FRICTION_LIMIT_PA_PER_M = 70.0
"""经济比摩阻上限 [Pa/m]（§9.6：主干线设计平均比摩阻 30–70 Pa/m，取上限选径）。

选径特有语义——pp 仅定义标准限值 ``FRICTION_LIMIT_PA_PER_M=300``（§9.6
《热网标准》双指标），70 Pa/m 为经济选径尺度，保留为本模块局部常量。
"""

VELOCITY_LIMIT_M_PER_S = pp.VELOCITY_LIMIT_M_PER_S
"""DN≥400 流速上限 [m/s]（§9.6《热网标准》双指标之一）——引用 pp 单源。"""

FRICTION_LIMIT_PA_PER_M = pp.FRICTION_LIMIT_PA_PER_M
"""DN<400 比摩阻上限 [Pa/m]（§9.6《热网标准》双指标之二）——引用 pp 单源。"""

_DN_VELOCITY_LIMIT_THRESHOLD_MM = pp.DN_VELOCITY_LIMIT_THRESHOLD_MM
"""双指标分界：DN≥400 走流速校核，DN<400 走比摩阻校核——引用 pp 单源。"""

logger = logging.getLogger(__name__)


def size_pipe_diameter_mm(
    design_load_mw: float,
    supply_temp_c: float,
    return_temp_c: float,
    *,
    rho_kg_per_m3: float = pp.RHO_KG_PER_M3,
    kinematic_viscosity_m2_per_s: float = pp.GAMMA_M2_PER_S,
    roughness_mm: float = pp.K_MM,
    cp_j_per_kgk: float = pp.CP_J_PER_KG_K,
) -> float:
    """按段设计负荷选择标准公称直径 [mm]（经济比摩阻 + 双指标校核）。

    Algorithm:
    1. 质量流量 G = Q×1e6 / (c·ΔT) [kg/s]。
    2. 对 DN 序列**从小到大**计算 R(d)（式 4-2/4-12，委托
       pp.specific_friction_pa_per_m 单源实现）。
    3. 选第一个 R(d) ≤ 70 Pa/m 的 DN（经济比摩阻上限选径，与 legacy
       "最小满足"精神一致；小负荷时最小 DN 即满足，比摩阻下限 30
       不必硬约束）。
    4. 双指标校核：DN≥400 且 v>3.5 m/s → 继续向上取更大 DN 直至满足；
       DN<400 且 R>300 Pa/m → 向上取更大 DN（正常情况下由步骤 3 自动
       满足——v=3.5 m/s 对应比摩阻 ~190–310 Pa/m，R≤70 蕴含 v<3.5，
       校核是冗余保护）。
    5. 全序列无解（超出 DN1600 输送能力）→ logger.warning 显式告警 +
       clamp 到 DN1600。

    Parameters
    ----------
    design_load_mw : float
        管段设计热负荷 [MW]（>0）。
    supply_temp_c : float
        设计供水温度 [°C]（场景温度制度，如 NetworkParams.supply_temp_c）。
    return_temp_c : float
        设计回水温度 [°C]。ΔT = supply − return 必须 > 0。
    rho_kg_per_m3 : float, optional
        水密度 [kg/m³]，默认 pp.RHO_KG_PER_M3（975，单源）。
    kinematic_viscosity_m2_per_s : float, optional
        水运动粘度 [m²/s]，默认 pp.GAMMA_M2_PER_S。S2 T1 单源化后保留
        以维持公共 API 签名——比摩阻计算委托 pp.specific_friction_pa_per_m
        （γ 固定取 pp.GAMMA_M2_PER_S），本参数不再改变 R。
    roughness_mm : float, optional
        当量绝对粗糙度 [mm]，默认 pp.K_MM（室外热水网路 0.5，单源）。
    cp_j_per_kgk : float, optional
        水比热容 [J/(kg·K)]，默认 pp.CP_J_PER_KG_K（4186，单源）。

    Returns
    -------
    float
        标准公称直径 [mm]（CHINESE_DN_MM 之一）。

    Raises
    ------
    ValueError
        ``design_load_mw`` ≤ 0 或 ΔT ≤ 0（无物理意义，显式而非静默）；
        或传入的 ``rho_kg_per_m3`` / ``roughness_mm`` 非法（由 pp 原语
        守卫抛出）。
    """
    delta_t = supply_temp_c - return_temp_c
    # `not (x > 0.0)` 而非 `x <= 0.0`——NaN 比较恒为 False，会绕过守卫后
    # 静默 clamp 到 1600（review 意见）。
    if not (delta_t > 0.0):
        raise ValueError(
            f"supply/return temperature delta must be > 0, got "
            f"{supply_temp_c:.1f} / {return_temp_c:.1f}",
        )
    if not (design_load_mw > 0.0):
        raise ValueError(f"design_load_mw must be > 0, got {design_load_mw:g}")

    mass_flow_kg_per_s = design_load_mw * 1e6 / (cp_j_per_kgk * delta_t)
    for d_mm in CHINESE_DN_MM:
        d_m = d_mm / 1000.0
        # 式 4-2/4-12（达西-魏斯巴赫 + 阿里特苏里）——委托 pp 原语单源
        # 计算（S2 T1），不再内联第二份实现
        friction_pa_per_m = pp.specific_friction_pa_per_m(
            mass_flow_kg_per_s,
            d_m,
            rho=rho_kg_per_m3,
            k_mm=roughness_mm,
        )

        if friction_pa_per_m <= ECONOMIC_FRICTION_LIMIT_PA_PER_M:
            if d_mm < _DN_VELOCITY_LIMIT_THRESHOLD_MM:
                return d_mm  # R≤70<300 且无流速约束
            # DN≥400 双指标校核：v = 4G/(πρd²)（流速定义式，非 4-2/4-12）
            velocity_m_per_s = 4.0 * mass_flow_kg_per_s / (
                math.pi * rho_kg_per_m3 * d_m * d_m
            )
            if velocity_m_per_s <= VELOCITY_LIMIT_M_PER_S:
                return d_mm
            # DN≥400 且 v>3.5 → 继续向上取更大 DN（v 随 DN 递减）

    logger.warning(
        "pipe sizing: design load %.1f MW at ΔT %.1f K exceeds DN%.0f "
        "transport capacity — clamping to the largest standard DN %.0f mm",
        design_load_mw, delta_t, CHINESE_DN_MM[-1], CHINESE_DN_MM[-1],
    )
    return CHINESE_DN_MM[-1]
