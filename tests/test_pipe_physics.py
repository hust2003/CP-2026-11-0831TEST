"""contracts/pipe_physics.py 单源化基座锚点测试（S1 Task 1）。

锚点与 forge/pipe_diameter.py 的 backlog #4 验证锚点同源，但存在系统性域
偏差（详见各测试内注释记录）：
- 直径锚点：本模块 diameter_for_flow_mm 是 v_max=3.5 上限域的纯直径公式
  （d = sqrt(4·w·1e6/(π·ρ·v·cp·ΔT))）；forge 锚点（1→DN125、10→DN300、
  43.3→DN500、100→DN700）来自经济比摩阻选径（R≤70 Pa/m ⇔ v≈1.2–1.6 m/s，
  域更保守），对同负荷档位恰好大一号——期望值按本域实际取值并记录。
- 比摩阻量级：q=500 kg/s 时 DN300 已超经济域（v≈7.3 m/s，R≈1905 Pa/m），
  (30, 300) 量级校验需在经济流量域（q≈150 kg/s）进行。
"""

from collections.abc import Callable

import pytest

from contracts.pipe_physics import (
    CP_J_PER_KG_K,
    DN_MM,
    DN_VELOCITY_LIMIT_THRESHOLD_MM,
    FRICTION_LIMIT_PA_PER_M,
    GAMMA_M2_PER_S,
    K_MM,
    RHO_KG_PER_M3,
    VELOCITY_LIMIT_M_PER_S,
    diameter_for_flow_mm,
    pipe_cost_cny_per_m,
    specific_friction_pa_per_m,
    v_max_dual_index,
    vel_cap_mw,
)


def test_authoritative_constants() -> None:
    """权威物性锁定（模块 docstring：4186/975/0.4e-6/0.5mm 收敛三处分歧）。"""
    assert CP_J_PER_KG_K == 4186.0
    assert RHO_KG_PER_M3 == 975.0
    assert GAMMA_M2_PER_S == 0.4e-6
    assert K_MM == 0.5
    assert len(DN_MM) == 18
    assert DN_MM[0] == 100.0 and DN_MM[-1] == 1600.0


@pytest.mark.parametrize("w_mw,expected_dn", [
    (1.0, 100), (10.0, 200), (43.3, 400), (100.0, 600),
])
def test_diameter_for_flow_matches_forge_anchors(w_mw: float, expected_dn: int) -> None:
    """v_max=3.5 上限域的最小满足档位锚点。

    偏差记录：backlog #4 锚点为 1→DN125、10→DN300、43.3→DN500、100→DN700，
    来自 forge 经济比摩阻选径（R≤70 Pa/m ⇔ v≈1.2–1.6 m/s，域更保守）；
    本域（v_max=3.5 纯直径公式）对同负荷给出**恰好小一档**（1→100、
    10→200、43.3→400、100→600）——系统性偏移，非数值误差（w=1 时
    d=54.5mm < DN100，最小标准档取 DN100）。
    """
    d = diameter_for_flow_mm(w_mw, v_max=3.5)
    assert 0.0 < d <= DN_MM[-1]
    chosen = next(x for x in DN_MM if x >= d)
    assert chosen == expected_dn


def test_pipe_cost_linear_in_d() -> None:
    """造价线性：cost = 600 + 2.0·D（DN300≈1200、DN1000≈2600）。"""
    assert pipe_cost_cny_per_m(300.0) == 1200.0
    assert pipe_cost_cny_per_m(1000.0) == 2600.0


def test_specific_friction_positive_and_decreasing_with_d() -> None:
    """比摩阻随管径单调递减且为正；经济比摩阻域量级（30–300 Pa/m）。

    偏差记录：计划原 q=500 kg/s 时 R(0.3)≈1905 Pa/m——DN300 在 v≈7.3 m/s
    处已超经济域一个量级，(30, 300) 断言不成立。单调性保留 q=500（断言
    与流量域无关），量级校验改用经济流量 q=150 kg/s（v≈2.2 m/s，
    ~19 MW@ΔT30 的 DN300 经济负荷 → R(0.3)≈172 Pa/m）。
    """
    q = 500.0  # kg/s
    r300 = specific_friction_pa_per_m(q, 0.3)
    r600 = specific_friction_pa_per_m(q, 0.6)
    assert r300 > r600 > 0.0

    q_economic = 150.0  # kg/s——DN300 经济流量域（~19 MW@ΔT30）
    r300_econ = specific_friction_pa_per_m(q_economic, 0.3)
    assert 30.0 < r300_econ < 300.0


def test_vel_cap_mw_formula() -> None:
    """vel_cap = ρ·A·v·cp·ΔT/1e6，与 _network.py 同结构（常量取本模块）。

    精确锚点：DN700@v=3.0/ΔT=30 → 141.3619... MW ≈ 141.4 MW
    （防公式抄写漂移；量级为 ~141 MW 而非数百 MW）。
    """
    cap = vel_cap_mw(0.7, v=3.0, delta_t=30.0)  # DN700
    assert cap == pytest.approx(141.4, rel=1e-3)


def test_dual_index_velocity_limits() -> None:
    """流速上限双指标（S1 T3 审阅 I1 收敛的权威源，T4 管容表消费）。

    - DN≥400 → VELOCITY_LIMIT_M_PER_S = 3.5（精确值，非反解）
    - DN<400 → FRICTION_LIMIT_PA_PER_M = 300 Pa/m 反解（式 4-2/4-12 根）：
      @DN150 ≈ 1.86 m/s（spec 教材锚点"≈2.5"为量级近似——偏差记录见
      v_max_dual_index docstring；plan 允许锚点偏离调整）
    - 反解 v 随 DN 单调递增（大管允许更高流速才到 300 Pa/m）
    - 双指标语义：DN150 反解值显著低于统一 3.5
    - 缓存生效：重复调用返回同一对象（lru_cache）
    """
    assert VELOCITY_LIMIT_M_PER_S == 3.5
    assert FRICTION_LIMIT_PA_PER_M == 300.0
    assert DN_VELOCITY_LIMIT_THRESHOLD_MM == 400.0

    assert v_max_dual_index(0.5) == 3.5  # DN500 ≥ 400 分支
    v150 = v_max_dual_index(0.15)
    assert 1.7 < v150 < 2.0
    assert v150 < VELOCITY_LIMIT_M_PER_S - 1.0  # 不统一 3.5

    v100, v200 = v_max_dual_index(0.1), v_max_dual_index(0.2)
    assert v100 < v200
    assert v_max_dual_index(0.15) is v150  # lru_cache 命中



@pytest.mark.parametrize("bad_call", [
    # pipe_cost_cny_per_m：非正 / 负 / NaN
    lambda: pipe_cost_cny_per_m(0.0),
    lambda: pipe_cost_cny_per_m(-1.0),
    lambda: pipe_cost_cny_per_m(float("nan")),
    # specific_friction_pa_per_m：q / d 非正、rho / cp 非正或 NaN、k_mm 负
    lambda: specific_friction_pa_per_m(0.0, 0.3),
    lambda: specific_friction_pa_per_m(500.0, 0.0),
    lambda: specific_friction_pa_per_m(500.0, 0.3, rho=0.0),
    lambda: specific_friction_pa_per_m(500.0, 0.3, cp=float("nan")),
    lambda: specific_friction_pa_per_m(500.0, 0.3, k_mm=-1.0),
    # diameter_for_flow_mm：w=0 / v_max 负 / ΔT 非正 / NaN
    lambda: diameter_for_flow_mm(0.0, 3.5),
    lambda: diameter_for_flow_mm(10.0, -1.0),
    lambda: diameter_for_flow_mm(10.0, 3.5, delta_t=0.0),
    lambda: diameter_for_flow_mm(float("nan"), 3.5),
    # vel_cap_mw：d 非正 / v 非正 / ΔT NaN
    lambda: vel_cap_mw(0.0, 3.0),
    lambda: vel_cap_mw(0.7, 0.0),
    lambda: vel_cap_mw(0.7, 3.0, delta_t=float("nan")),
    # v_max_dual_index：d 非正 / NaN
    lambda: v_max_dual_index(0.0),
    lambda: v_max_dual_index(float("nan")),
])
def test_guards_raise_value_error(bad_call: Callable[[], float]) -> None:
    """守卫路径（NaN/非正/k_mm<0）全部显式 ValueError——模块"review 教训"锁死。

    NaN 比较恒为 False，`not (x > 0)` 守卫必须显式捕获而非静默传播。
    """
    with pytest.raises(ValueError):
        bad_call()
