"""管网管道物理——单源化权威常量与公式基座（供热工程 04 章）。

S1 网络表示重构（D57）的单源化基座：优化层（SOS2 管容表、泵耗）与 forge 层
（经济比摩阻选径）共用同一套物性常量与水力公式。本模块取
forge/pipe_diameter.py 的取值（4186/975/0.4e-6/0.5 mm）为权威，收敛现状
三处分歧：

- forge/pipe_diameter.py：cp=4186、ρ=975、γ=0.4e-6、K=0.5 mm（本模块来源）
- optimization/constraints/_network.py:72-73：ρ=980、cp=4184
- physics/network.py:256-257：ρ=980、cp=4184

分歧量级：cp 差 0.05%（4186 vs 4184）、ρ 差 0.5%（975 vs 980）——对压降/管容
的影响远小于工况不确定度，取 4186/975 为全站权威。

公式（书 04 章，式号同 forge/pipe_diameter.py 引注）：
- 质量流量 G [kg/s] = Q[MW]×1e6 / (c·ΔT)
- 流速 v = 4G/(πρd²)
- Re = vd/γ
- R = λ/d · ρv²/2（式 4-2 达西-魏斯巴赫）
- λ = 0.11·(K/d + 68/Re)^0.25（式 4-12 阿里特苏里）
- 输送能力 w = ρ·A·v·c·ΔT（A = πd²/4）
- 流速上限双指标（§9.6《热网标准》）：DN≥400 → v≤3.5 m/s；DN<400 →
  R≤300 Pa/m 反解 v 上限（``v_max_dual_index``——S1 管容表/泵耗/硬约束
  共用，本模块为权威源，forge/pipe_diameter.py 的历史常量待 S2 收敛）

依赖：纯 stdlib math + functools，零项目内 import（contracts 规则：零内部
依赖 + 外部仅 Pydantic/NumPy/标准库）。
"""

from __future__ import annotations

import functools
import math

# Chinese standard nominal diameters [mm], 供热工程附录 9-1（100–1600，18 档）。
# 用 tuple 而非 list：SOS2 管容表断点的权威源，防下游误改（类型同 forge 的
# CHINESE_DN_MM）。
DN_MM: tuple[float, ...] = (
    100.0, 125.0, 150.0, 200.0, 250.0, 300.0, 350.0, 400.0, 450.0,
    500.0, 600.0, 700.0, 800.0, 900.0, 1000.0, 1200.0, 1400.0, 1600.0,
)
"""标准公称直径序列 [mm]（供热工程附录 9-1，100–1600，18 档）。"""

CP_J_PER_KG_K = 4186.0
"""水比热容 [J/(kg·K)]（~75–80°C 供水；书 4.186 kJ）。权威取值，见模块 docstring。"""

RHO_KG_PER_M3 = 975.0
"""水密度 [kg/m³]（75°C 饱和水 974.9，近似 975）。"""

GAMMA_M2_PER_S = 0.4e-6
"""水运动粘度 [m²/s]（~75°C 时 ~0.38e-6 量级）。"""

K_MM = 0.5
"""室外热水网路当量绝对粗糙度 [mm]（供热工程，K = 0.5 mm）。"""

# -- 流速上限双指标（供热工程 §9.6《热网标准》）------------------------------
# 权威值（S1 T3 审阅 I1 收敛）：forge/pipe_diameter.py:48-54 与
# optimization/constraints/_pipe_flow.py 曾各自重复一份，统一收口于此——
# S1 管容表（T4 每档容量 = v_max_dual_index(d_k)）、P_old 硬约束（T3）、
# forge 选径共用同一套语义。

VELOCITY_LIMIT_M_PER_S = 3.5
"""DN≥400 流速上限 [m/s]（§9.6 双指标之一）。"""

FRICTION_LIMIT_PA_PER_M = 300.0
"""DN<400 比摩阻上限 [Pa/m]（§9.6《热网标准》双指标之二）。"""

DN_VELOCITY_LIMIT_THRESHOLD_MM = 400.0
"""双指标分界：DN≥400 走流速上限，DN<400 走比摩阻上限（同 forge/pipe_diameter.py）。"""

_V_BISECT_BRACKET = (0.05, 12.0)
"""R≤300 反解二分搜索区间 [m/s]——R(v) 随 v 严格单调递增（湍流域 R∝v^1.75）。"""


@functools.lru_cache(maxsize=128)
def v_max_dual_index(d_m: float) -> float:
    """管道流速上限 [m/s]——双指标（§9.6《热网标准》，供热工程）。

    DN≥400（``DN_VELOCITY_LIMIT_THRESHOLD_MM``）→ 3.5 m/s
    （``VELOCITY_LIMIT_M_PER_S``）；DN<400 → 反解 R(v) = 300 Pa/m
    （``FRICTION_LIMIT_PA_PER_M``）的 v——式 4-2/4-12 二分求根（R(v) 在 v 上
    严格单调，湍流域 R∝v^1.75，根唯一）。

    偏差记录（S1 审阅 P2-14）：spec 教材锚点"≈2.5 @DN150"为量级近似（对应
    更小粗糙度）；本实现按 K=0.5 mm 精确反解 @DN150 ≈ 1.86 m/s——以公式根
    为准（plan 允许锚点偏离调整并记录）。

    Parameters
    ----------
    d_m : float
        管道内径 [m]（>0）。

    Returns
    -------
    float
        流速上限 [m/s]（>0）。

    Raises
    ------
    ValueError
        ``d_m`` ≤ 0 或 NaN（无物理意义，显式而非静默）。
    """
    if not (d_m > 0.0):
        raise ValueError(f"d_m must be > 0, got {d_m:g}")
    if d_m * 1000.0 >= DN_VELOCITY_LIMIT_THRESHOLD_MM:
        return VELOCITY_LIMIT_M_PER_S
    area_m2 = math.pi * d_m * d_m / 4.0

    def _r_at(v: float) -> float:
        q_kg_s = RHO_KG_PER_M3 * area_m2 * v
        return specific_friction_pa_per_m(q_kg_s, d_m)

    lo, hi = _V_BISECT_BRACKET
    for _ in range(60):
        mid = (lo + hi) / 2.0
        if _r_at(mid) > FRICTION_LIMIT_PA_PER_M:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2.0


def pipe_cost_cny_per_m(diameter_mm: float) -> float:
    """直埋热力管道全包造价 [CNY/m]（幂律模型，行业基准校准）。

    cost = 1.9829 · D^1.2。基于 2024 年行业基准数据（CDHA + 各省造价站
    定额）非线性回归拟合（R²=0.997, MAPE=6.8%），捕捉大管径规模效应
    （材料厚度↑、焊接↑、安装↑）。较旧线性模型（600+2.0·D）投资估算
    精度提升约 2-3 倍（DN1000: 2600→7894 CNY/m，接近行业 6000-10000
    范围）。典型值：DN100≈498 / DN300≈1861 / DN500≈3436 / DN1000≈7894。

    校准实验：``orchestration/experiments/pipe_cost_calibration.py``
    （4 模型 × 3 场景 + 敏感性扫描，2026-08-22）。

    Parameters
    ----------
    diameter_mm : float
        公称直径 [mm]（>0，不限于标准 DN）。

    Returns
    -------
    float
        全包造价 [CNY/m]。

    Raises
    ------
    ValueError
        ``diameter_mm`` ≤ 0 或 NaN（无物理意义，显式而非静默）。
    """
    if not (diameter_mm > 0.0):
        raise ValueError(f"diameter_mm must be > 0, got {diameter_mm:g}")
    return 1.9829 * diameter_mm ** 1.2


def specific_friction_pa_per_m(
    q_kg_s: float,
    d_m: float,
    *,
    rho: float = RHO_KG_PER_M3,
    cp: float = CP_J_PER_KG_K,
    k_mm: float = K_MM,
) -> float:
    """单位长度管道比摩阻 [Pa/m]（式 4-2 达西-魏斯巴赫 + 式 4-12 阿里特苏里）。

    v = q/(ρ·πd²/4)；Re = v·d/γ；
    λ = 0.11·(K/d + 68/Re)^0.25（式 4-12，K、d 同单位）；
    R = λ/d · ρv²/2（式 4-2）。

    Parameters
    ----------
    q_kg_s : float
        质量流量 [kg/s]（>0）。
    d_m : float
        管道内径 [m]（>0）。
    rho : float, optional
        水密度 [kg/m³]，默认 RHO_KG_PER_M3。
    cp : float, optional
        水比热容 [J/(kg·K)]，默认 CP_J_PER_KG_K。仅为与其他函数签名一致
        （spec 要求），不参与本公式——R 与温度制度无关。
    k_mm : float, optional
        当量绝对粗糙度 [mm]，默认 K_MM（光滑管可取 0）。

    Returns
    -------
    float
        比摩阻 [Pa/m]。

    Raises
    ------
    ValueError
        ``q_kg_s``、``d_m``、``rho``、``cp`` ≤ 0 或 NaN，或 ``k_mm`` < 0 / NaN。
    """
    # `not (x > 0.0)` 而非 `x <= 0.0`——NaN 比较恒为 False，会绕过守卫后静默
    # 传播 NaN（pipe_diameter.py 的 review 教训）。
    if not (q_kg_s > 0.0):
        raise ValueError(f"q_kg_s must be > 0, got {q_kg_s:g}")
    if not (d_m > 0.0):
        raise ValueError(f"d_m must be > 0, got {d_m:g}")
    if not (rho > 0.0 and cp > 0.0):
        raise ValueError(f"rho/cp must be > 0, got {rho:g} / {cp:g}")
    if not (k_mm >= 0.0):
        raise ValueError(f"k_mm must be >= 0, got {k_mm:g}")

    velocity_m_per_s = q_kg_s / (rho * math.pi * d_m * d_m / 4.0)
    re = velocity_m_per_s * d_m / GAMMA_M2_PER_S
    # math.pow 而非 `** 0.25`：typeshed 将 float ** float 标为 Any（负数底
    # 分数次幂可为复数），Any 会污染 -> float 返回值（mypy --strict）。
    lam = 0.11 * math.pow(k_mm / 1000.0 / d_m + 68.0 / re, 0.25)  # 式 4-12
    return lam / d_m * rho * velocity_m_per_s * velocity_m_per_s / 2.0  # 式 4-2


def diameter_for_flow_mm(
    w_mw: float,
    v_max: float,
    *,
    rho: float = RHO_KG_PER_M3,
    cp: float = CP_J_PER_KG_K,
    delta_t: float = 30.0,
) -> float:
    """按设计热负荷与流速上限反解所需最小直径 [mm]（连续值，非标准档）。

    d = sqrt(4·w·1e6 / (π·ρ·v_max·cp·ΔT))——由 w = ρ·A·v·cp·ΔT/1e6 反解。
    返回连续直径；标准档位选择（DN_MM 中最小满足者）由调用方完成
    （如 S1 管容表断点构造）。

    Parameters
    ----------
    w_mw : float
        设计热负荷 [MW]（>0）。
    v_max : float
        流速上限 [m/s]（>0；§9.6 双指标：DN≥400 → 3.5 m/s）。
    rho : float, optional
        水密度 [kg/m³]，默认 RHO_KG_PER_M3。
    cp : float, optional
        水比热容 [J/(kg·K)]，默认 CP_J_PER_KG_K。
    delta_t : float, optional
        供回水温差 [K]，默认 30.0。

    Returns
    -------
    float
        所需最小直径 [mm]（>0）。

    Raises
    ------
    ValueError
        ``w_mw``、``v_max``、``delta_t``、``rho``、``cp`` ≤ 0 或 NaN。
    """
    if not (w_mw > 0.0):
        raise ValueError(f"w_mw must be > 0, got {w_mw:g}")
    if not (v_max > 0.0):
        raise ValueError(f"v_max must be > 0, got {v_max:g}")
    if not (rho > 0.0 and cp > 0.0 and delta_t > 0.0):
        raise ValueError(
            f"rho/cp/delta_t must be > 0, got {rho:g} / {cp:g} / {delta_t:g}",
        )

    d_m = math.sqrt(4.0 * w_mw * 1e6 / (math.pi * rho * v_max * cp * delta_t))
    return d_m * 1000.0


def vel_cap_mw(
    d_m: float,
    v: float,
    *,
    rho: float = RHO_KG_PER_M3,
    cp: float = CP_J_PER_KG_K,
    delta_t: float = 30.0,
) -> float:
    """管道输送热能力 [MW]：ρ·A·v·cp·ΔT/1e6（A = πd²/4）。

    Parameters
    ----------
    d_m : float
        管道内径 [m]（>0）。
    v : float
        流速 [m/s]（>0）。
    rho : float, optional
        水密度 [kg/m³]，默认 RHO_KG_PER_M3。
    cp : float, optional
        水比热容 [J/(kg·K)]，默认 CP_J_PER_KG_K。
    delta_t : float, optional
        供回水温差 [K]，默认 30.0。

    Returns
    -------
    float
        输送热能力 [MW]（>0）。

    Raises
    ------
    ValueError
        ``d_m``、``v``、``delta_t``、``rho``、``cp`` ≤ 0 或 NaN。
    """
    if not (d_m > 0.0):
        raise ValueError(f"d_m must be > 0, got {d_m:g}")
    if not (v > 0.0):
        raise ValueError(f"v must be > 0, got {v:g}")
    if not (rho > 0.0 and cp > 0.0 and delta_t > 0.0):
        raise ValueError(
            f"rho/cp/delta_t must be > 0, got {rho:g} / {cp:g} / {delta_t:g}",
        )

    area_m2 = math.pi * d_m * d_m / 4.0
    return rho * area_m2 * v * cp * delta_t / 1e6
