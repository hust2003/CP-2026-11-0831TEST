"""contracts.ModelInput 的纯契约测试 — t_req_peak 字段（spec 2026-08-11 Task 1）。"""

import numpy as np

from contracts import ModelInput


def _mi(**overrides) -> ModelInput:
    """构造一个 48 步 1 区 1 源的迷你 ModelInput，支持字段覆盖。"""
    base: dict = {
        "demand": np.zeros((48, 1)),
        "T_ambient": np.zeros(48),
        "solar_irradiance": np.zeros(48),
        "electricity_price": np.zeros(48),
        "zone_ids": ["z1"],
        "source_ids": ["s1"],
        "storage_ids": [],
        "timesteps": list(range(48)),
    }
    base.update(overrides)
    return ModelInput(**base)


class TestTReqPeak:
    """ModelInput.t_req_peak——全季最冷日所需供水温度 [°C]（spec 2026-08-11）。"""

    def test_t_req_peak_default_none(self) -> None:
        """默认 None——未装配时温度分级容量约束 no-op（向后兼容）。"""
        assert _mi().t_req_peak is None

    def test_t_req_peak_constructor_preserves(self) -> None:
        """构造时传入的值原样保留。"""
        assert _mi(t_req_peak=82.7).t_req_peak == 82.7

    def test_t_req_peak_slice_time_passthrough(self) -> None:
        """slice_time 切片后 t_req_peak 不变（非 None）——切片路径不丢字段。"""
        mi = _mi(t_req_peak=82.7)
        sub = mi.slice_time(12, 36)
        assert sub.t_req_peak == 82.7

    def test_t_req_peak_slice_time_none(self) -> None:
        """None 语义经 slice_time 保持 None。"""
        assert _mi().slice_time(0, 24).t_req_peak is None


def test_model_input_cold_storage_and_waste_heat_fields():
    from contracts import ModelInput
    mi = ModelInput(
        demand=np.zeros((3, 1)), T_ambient=np.zeros(3),
        solar_irradiance=np.zeros(3), electricity_price=np.zeros(3),
        zone_ids=["z1"], source_ids=["absorption_chiller"],
        storage_ids=["cold_storage"], timesteps=[0, 1, 2],
        zone_cold_storage_MWh=np.array([5.0]),
        zone_cold_storage_power_MW=np.array([1.0]),
        waste_heat_factor=np.array([1.0, 0.2, 0.2]),
    )
    assert mi.zone_cold_storage_MWh is not None
    assert mi.zone_cold_storage_power_MW is not None and mi.zone_cold_storage_power_MW[0] == 1.0
    assert mi.waste_heat_factor[1] == 0.2


def test_slice_time_propagates_waste_heat_factor():
    from contracts import ModelInput
    mi = ModelInput(
        demand=np.zeros((4, 1)), T_ambient=np.zeros(4),
        solar_irradiance=np.zeros(4), electricity_price=np.zeros(4),
        zone_ids=["z1"], source_ids=["absorption_chiller"],
        storage_ids=["cold_storage"], timesteps=[0, 1, 2, 3],
        zone_cold_storage_MWh=np.array([5.0]),
        waste_heat_factor=np.array([1.0, 0.5, 0.5, 0.2]),
    )
    sub = mi.slice_time(1, 3)  # t=1..2
    assert sub.waste_heat_factor is not None
    np.testing.assert_allclose(sub.waste_heat_factor, [0.5, 0.5])
    # [Z] 数组与 zone_ids 对齐，不随时间切片——原样保留
    assert sub.zone_cold_storage_MWh is not None
    assert sub.zone_cold_storage_MWh[0] == 5.0


def test_validate_shapes_cold_storage_arrays():
    """validate_shapes 校验蓄冷 zone 数组 [Z]——错误 shape 报 issue，None 跳过。"""
    # 1 个 zone，给 2 元素数组 → 两数组都应报 shape 不一致
    mi = _mi(
        zone_cold_storage_MWh=np.array([5.0, 6.0]),
        zone_cold_storage_power_MW=np.array([1.0, 2.0]),
    )
    issues = mi.validate_shapes()
    assert any(i.startswith("zone_cold_storage_MWh") for i in issues)
    assert any(i.startswith("zone_cold_storage_power_MW") for i in issues)
    # None = 未启用蓄冷，跳过校验
    assert _mi().validate_shapes() == []


def test_validate_shapes_waste_heat_factor():
    """validate_shapes 校验 waste_heat_factor [T]——错误 shape 报 issue，None 跳过。"""
    mi = _mi(waste_heat_factor=np.array([1.0, 0.2]))  # 48 步，给 2 元素
    issues = mi.validate_shapes()
    assert any(i.startswith("waste_heat_factor") for i in issues)
    # None = 无余热约束，跳过校验
    assert _mi().validate_shapes() == []


def test_cooling_params_roundtrip_and_slice_time():
    """方案 A（2026-08-13）：3 个制冷 zone 数组 [Z]——roundtrip + slice_time
    原样保留（[Z] 数组与 zone_ids 对齐，不随时间切片）+ None 语义保持。"""
    mi = _mi(
        building_C_cooling_MW_per_K_per_h=np.array([4.0]),
        building_UA_cooling_MW_per_K=np.array([1.5]),
        building_T_setpoint_cooling_C=np.array([26.0]),
    )
    assert mi.building_C_cooling_MW_per_K_per_h is not None
    assert mi.building_C_cooling_MW_per_K_per_h[0] == 4.0
    assert mi.building_UA_cooling_MW_per_K[0] == 1.5
    assert mi.building_T_setpoint_cooling_C[0] == 26.0
    sub = mi.slice_time(0, 24)
    assert sub.building_C_cooling_MW_per_K_per_h is not None
    assert sub.building_C_cooling_MW_per_K_per_h[0] == 4.0
    assert sub.building_UA_cooling_MW_per_K[0] == 1.5
    assert sub.building_T_setpoint_cooling_C[0] == 26.0
    # None 语义经 slice_time 保持 None（默认向后兼容）
    assert _mi().slice_time(0, 24).building_C_cooling_MW_per_K_per_h is None
    assert _mi().building_C_cooling_MW_per_K_per_h is None
    assert _mi().building_UA_cooling_MW_per_K is None
    assert _mi().building_T_setpoint_cooling_C is None


def test_validate_shapes_cooling_params():
    """validate_shapes 校验 3 个制冷 zone 数组 [Z]——错误 shape 报 issue，None 跳过。"""
    # 1 个 zone，给 2 元素数组 → 三数组都应报 shape 不一致
    mi = _mi(
        building_C_cooling_MW_per_K_per_h=np.array([4.0, 5.0]),
        building_UA_cooling_MW_per_K=np.array([1.0, 2.0]),
        building_T_setpoint_cooling_C=np.array([26.0, 27.0]),
    )
    issues = mi.validate_shapes()
    assert any(i.startswith("building_C_cooling_MW_per_K_per_h") for i in issues)
    assert any(i.startswith("building_UA_cooling_MW_per_K") for i in issues)
    assert any(i.startswith("building_T_setpoint_cooling_C") for i in issues)
    # None = 无制冷集，跳过校验
    assert _mi().validate_shapes() == []
