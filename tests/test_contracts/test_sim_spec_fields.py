"""BuildingSpec 新字段 + envelope_to_rc 逐栋优先测试。"""
import pytest

from contracts.sim_spec import (
    BUILDING_TYPE_DEFAULTS,
    THERMAL_MASS_BY_ERA,
    BuildingSpec,
    envelope_to_rc,
)


def _spec(**kw) -> BuildingSpec:
    base = {
        "building_id": "b1",
        "floor_area_m2": 1000.0,
        "footprint_area_m2": 250.0,
        "height_m": 12.0,
    }
    base.update(kw)
    return BuildingSpec(**base)


def test_new_fields_defaults():
    """21 个新增字段的默认值全量断言（2026-08-10 spec）。"""
    s = _spec()
    # 末端
    assert s.terminal_type == "radiator"
    assert s.design_supply_return_C == "95/70"
    assert s.radiator_exp_b == 0.3
    assert s.system_layout == "double_pipe"
    assert s.radiant_reduction == 1.0
    # 热工
    assert s.tn_C is None  # None 语义：不设值时回退类型默认
    assert s.tn_range_C == 2.0
    assert s.thermal_mass_kJ_per_m2K is None
    assert s.internal_gains_W_per_m2 is None
    assert s.ventilation_ratio == 0.0
    # 时段/DHW
    assert s.has_dhw is True
    assert s.persons is None
    assert s.dhw_unit_L_per_person_day is None
    assert s.dhw_storage is False
    assert s.schedule_type == "residential_24h"
    assert s.schedule_seed is None
    # 水力学
    assert s.connection_type == "direct"
    assert s.indoor_pressure_drop_kPa == 15.0
    assert s.design_flow_t_per_h is None
    assert s.existing_or_planned == "existing"
    assert s.metering_and_thermostat is False


def test_envelope_to_rc_uses_per_building_thermal_mass():
    # 逐栋 thermal_mass 优先于 THERMAL_MASS_BY_ERA 查表
    s = _spec(era="pre-1980", thermal_mass_kJ_per_m2K=50.0)
    p = envelope_to_rc(s)
    assert p.c_envelope == pytest.approx(50.0 * 1000.0 * 1000.0)  # kJ/m2K * m2 * 1000


def test_envelope_to_rc_uses_per_building_internal_gains():
    s = _spec(building_type="commercial", internal_gains_W_per_m2=8.0)
    p = envelope_to_rc(s)
    assert p.Q_int == pytest.approx(8.0 * 1000.0)


def test_envelope_to_rc_uses_per_building_setpoint():
    s = _spec(tn_C=22.0)
    p = envelope_to_rc(s)
    assert p.setpoint == pytest.approx(22.0)


def test_envelope_to_rc_industrial_explicit_tn_20():
    """industrial 显式 tn_C=20.0 必须生效（None 回退不吞 20.0）。"""
    s = _spec(building_type="industrial", tn_C=20.0)
    p = envelope_to_rc(s)
    assert p.setpoint == pytest.approx(20.0)


def test_envelope_to_rc_tn_none_fallback():
    """tn_C=None 回退类型默认（residential→20.0）。"""
    s = _spec(building_type="residential")
    p = envelope_to_rc(s)
    assert p.setpoint == pytest.approx(
        BUILDING_TYPE_DEFAULTS["residential"].setpoint_C
    )


def test_envelope_to_rc_thermal_mass_none_fallback():
    """thermal_mass=None 回退 THERMAL_MASS_BY_ERA[era]（pre-1980→300 kJ/m2K）。"""
    s = _spec(era="pre-1980")
    p = envelope_to_rc(s)
    expected = THERMAL_MASS_BY_ERA["pre-1980"] * s.floor_area_m2 * 1000.0
    assert p.c_envelope == pytest.approx(expected)


def test_envelope_to_rc_internal_gains_none_fallback():
    """internal_gains=None 回退 BUILDING_TYPE_DEFAULTS[type]（commercial→15 W/m2）。"""
    s = _spec(building_type="commercial")
    p = envelope_to_rc(s)
    expected = (
        BUILDING_TYPE_DEFAULTS["commercial"].internal_gains_W_per_m2
        * s.floor_area_m2
    )
    assert p.Q_int == pytest.approx(expected)


def test_envelope_to_rc_fallback_to_tables():
    # 无新字段时回退既有查表行为（不回归）
    s = _spec(building_type="residential", era="2001-2015")
    p = envelope_to_rc(s)
    assert p.setpoint == pytest.approx(BUILDING_TYPE_DEFAULTS["residential"].setpoint_C)
