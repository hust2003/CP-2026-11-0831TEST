"""forge 与 contracts.pipe_physics 单源一致性测试（S2 T1 收敛）。

验证 forge/pipe_diameter.py、forge/pipe_cost.py 已收敛到
contracts.pipe_physics 单一权威源：

- DN 表：forge ``CHINESE_DN_MM`` 即 ``pp.DN_MM`` 的同对象引用（别名，
  而非第二份拷贝——防两处定义漂移）
- 双指标常量（3.5 / 300 / 400 分界）：forge 直接引用 pp 常量
- 三原语逐 DN：cost（造价函数）、R（specific_friction）、capacity
  （vel_cap 管容）与 pp 输出一致
- 固定场景集成对照：给定流量/DN 组合，forge 选径结果 == pp 原语独立推算

**不跨域断言**：physics/network.py 的 f=0.02 布莱修斯近似是验证层独立
模型（与 LP/forge 族阿里特苏里式 4-2/4-12 不同域），保留不收敛——
本文件不 import、不断言该模块。
"""

from __future__ import annotations

import inspect
import math

import pytest

from contracts import pipe_physics as pp
from thermanexus.forge import pipe_cost as pc
from thermanexus.forge import pipe_diameter as pd

# 固定场景集成对照锚点（ΔT=30）：已知段负荷 → 期望标准 DN
# （与 test_pipe_diameter.py 的锚点表一致，由独立数值计算给出）
_LOAD_DN_ANCHORS: tuple[tuple[float, float], ...] = (
    (0.5, 100.0),
    (1.0, 125.0),
    (10.0, 300.0),
    (40.0, 500.0),
    (100.0, 700.0),
    (200.0, 900.0),
)
_SUPPLY_TEMP_C = 75.0
_RETURN_TEMP_C = 45.0
_DELTA_T_K = _SUPPLY_TEMP_C - _RETURN_TEMP_C


@pytest.mark.parametrize("dn", pp.DN_MM)
def test_dn_tables_aligned(dn: float) -> None:
    """18 档 DN：forge CHINESE_DN_MM 与 pp.DN_MM 元素一致（无档位漂移）。"""
    assert dn in pd.CHINESE_DN_MM


def test_dn_table_is_pp_single_source_reference() -> None:
    """DN 表必须是 pp.DN_MM 的同对象引用——单源化而非第二份拷贝（防漂移）。"""
    assert pd.CHINESE_DN_MM is pp.DN_MM


def test_dual_index_constants_are_pp_single_source() -> None:
    """双指标常量（3.5 / 300 / 400 分界）直接引用 pp 常量（is 同对象）。"""
    assert pd.VELOCITY_LIMIT_M_PER_S is pp.VELOCITY_LIMIT_M_PER_S
    assert pd.FRICTION_LIMIT_PA_PER_M is pp.FRICTION_LIMIT_PA_PER_M
    assert pd._DN_VELOCITY_LIMIT_THRESHOLD_MM is pp.DN_VELOCITY_LIMIT_THRESHOLD_MM
    # 值本身由 pp 权威（钉值，防 pp 被误改）
    assert pd.VELOCITY_LIMIT_M_PER_S == 3.5
    assert pd.FRICTION_LIMIT_PA_PER_M == 300.0


def test_sizing_defaults_take_pp_constants() -> None:
    """size_pipe_diameter_mm 默认参数值取 pp 权威常量（ρ/γ/K/cp 单源）。"""
    params = inspect.signature(pd.size_pipe_diameter_mm).parameters
    assert params["rho_kg_per_m3"].default == pp.RHO_KG_PER_M3
    assert params["kinematic_viscosity_m2_per_s"].default == pp.GAMMA_M2_PER_S
    assert params["roughness_mm"].default == pp.K_MM
    assert params["cp_j_per_kgk"].default == pp.CP_J_PER_KG_K


@pytest.mark.parametrize("dn", pp.DN_MM)
def test_cost_formula_same_source(dn: float) -> None:
    """cost 原语：forge pipe_cost_CNY_per_m 与 pp.pipe_cost_cny_per_m 对同 DN 相等。"""
    assert pc.pipe_cost_CNY_per_m(dn) == pytest.approx(pp.pipe_cost_cny_per_m(dn))


def test_cost_default_constants_derive_from_pp_formula() -> None:
    """forge 造价默认常量与 pp 权威公式（cost = 1.9829·D^1.2）系数一致。

    即 DEFAULT_MATERIAL_COEF / DEFAULT_EXPONENT 是 pp.pipe_cost_cny_per_m
    幂律公式的系数反解（非第二份本地定义）。
    """
    assert pytest.approx(1.9829, rel=0.01) == pc.DEFAULT_MATERIAL_COEF
    assert pytest.approx(1.2, rel=0.01) == pc.DEFAULT_EXPONENT
    for dn in pp.DN_MM:
        derived = pc.DEFAULT_MATERIAL_COEF * dn ** pc.DEFAULT_EXPONENT
        assert derived == pytest.approx(pp.pipe_cost_cny_per_m(dn))


@pytest.mark.parametrize(("load_mw", "expected_dn"), _LOAD_DN_ANCHORS)
def test_fixed_scenario_selection_matches_pp_primitives(
    load_mw: float, expected_dn: float,
) -> None:
    """固定场景集成对照：forge 选径结果 == pp 三原语（R/capacity/cost）独立推算。"""
    chosen = pd.size_pipe_diameter_mm(load_mw, _SUPPLY_TEMP_C, _RETURN_TEMP_C)
    assert chosen == expected_dn

    q_kg_s = load_mw * 1e6 / (pp.CP_J_PER_KG_K * _DELTA_T_K)

    # R 原语：选径 = pp.specific_friction 下第一个 R ≤ 70 Pa/m 的档位
    # （经济比摩阻上限——forge 选径已委托 pp 计算 R）
    for dn in pp.DN_MM:
        friction = pp.specific_friction_pa_per_m(q_kg_s, dn / 1000.0)
        if friction <= 70.0:
            assert dn == chosen, (
                f"load={load_mw}: pp R-primitive selects DN{dn:.0f}, "
                f"forge chose DN{chosen:.0f}"
            )
            break
    else:
        assert chosen == pp.DN_MM[-1]  # 全序列无解 → clamp 到最大标准档

    # capacity 原语：DN≥400 时 v≤3.5 ⟺ Q ≤ vel_cap(d, 3.5)（管容校核）
    d_m = chosen / 1000.0
    if chosen >= pp.DN_VELOCITY_LIMIT_THRESHOLD_MM:
        cap_mw = pp.vel_cap_mw(d_m, pp.VELOCITY_LIMIT_M_PER_S, delta_t=_DELTA_T_K)
        assert load_mw <= cap_mw, (
            f"load={load_mw}: forge DN{chosen:.0f} violates "
            f"pp vel_cap bound {cap_mw:.1f} MW"
        )

    # cost 原语：forge 造价函数与 pp 输出一致
    assert pc.pipe_cost_CNY_per_m(chosen) == pytest.approx(
        pp.pipe_cost_cny_per_m(chosen),
    )


def test_kinematic_viscosity_override_is_ignored_locks_s2_t1_semantics() -> None:
    """γ 覆盖已失效的 T1 语义契约锚点：选径结果不随 γ 覆盖值改变。

    S2 T1 后 R 计算委托 pp.specific_friction_pa_per_m（γ 固定取
    pp.GAMMA_M2_PER_S，无注入通道），`kinematic_viscosity_m2_per_s`
    仅因维持公共 API 签名而保留。本测试钉死"覆盖该参数不改变 DN 输出"，
    防未来实现漂移回去（如在 forge 内用覆盖值重算 Re）。
    """
    assert pd.size_pipe_diameter_mm(
        100.0, _SUPPLY_TEMP_C, _RETURN_TEMP_C,
        kinematic_viscosity_m2_per_s=1e-6,
    ) == pd.size_pipe_diameter_mm(100.0, _SUPPLY_TEMP_C, _RETURN_TEMP_C)


def test_velocity_rejection_branch_upgrades_dn1400_to_dn1600() -> None:
    """双指标校核真实拦截分支锚点：R≤70 已满足但 v>3.5 → 升档到 DN1600。

    审查者数值验证：Q≈680 MW、ΔT=30K 时 DN1400 R≈68.8≤70（经济比摩阻
    达标）但 v≈3.61>3.5（DN≥400 流速上限）——仅"第一个 R≤70 的档位"会
    错选 DN1400，必须由 DN≥400 流速校核拦截升档。680 MW 距触发边界
    （~655 MW）有裕度，双指标均未贴边界。锚点自校验（下方 pp 原语断言）
    确保测试落在"拦截升档"而非"clamp 无解"分支。
    """
    assert pd.size_pipe_diameter_mm(680.0, _SUPPLY_TEMP_C, _RETURN_TEMP_C) == 1600.0

    # 锚点自校验：DN1400 双指标状态 = (R≤70 达标, v>3.5 超标)——证明升档
    # 由流速校核触发，而非经济比摩阻未达标
    q_kg_s = 680.0 * 1e6 / (pp.CP_J_PER_KG_K * _DELTA_T_K)
    assert pp.specific_friction_pa_per_m(q_kg_s, 1.4) <= 70.0
    velocity_m_per_s = 4.0 * q_kg_s / (math.pi * pp.RHO_KG_PER_M3 * 1.4 * 1.4)
    assert velocity_m_per_s > pp.VELOCITY_LIMIT_M_PER_S
