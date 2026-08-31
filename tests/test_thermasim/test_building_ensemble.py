"""tests for thermasim.simulation.building_ensemble — vectorized per-building 2R1C."""

import numpy as np
import pytest

from contracts.sim_spec import BuildingSpec
from thermasim.simulation.building_ensemble import BuildingEnsemble


def _cooled_building(cap_mwh=2.0, power_mw=0.5, rte=0.85, area=15_000.0) -> BuildingSpec:
    """制冷 + 蓄冷测试楼（commercial，面积 ≥ composer 蓄冷面积阈值 1 万 m²）。

    footprint/height 为 BuildingSpec 必填字段（任务书 helper 省略，补齐）。
    """
    return BuildingSpec(
        building_id="c1", building_type="commercial", floor_area_m2=area,
        footprint_area_m2=area / 4.0, height_m=12.0,
        zone_id="z1", is_heated=True,
        cold_storage_capacity_MWh=cap_mwh, cold_storage_power_MW=power_mw,
        cold_storage_rte=rte, cold_storage_cop=None,
    )


def _make_building(**overrides) -> BuildingSpec:
    base: dict[str, object] = {
        "building_id": "b1",
        "building_type": "residential",
        "era": "pre-1980",
        "floor_area_m2": 100.0,
        "footprint_area_m2": 30.0,
        "height_m": 3.0,
        "U_wall_W_per_m2K": 0.8,
        "U_roof_W_per_m2K": 0.5,
        "SHGC": 0.6,
        "ACH": 0.3,
    }
    base.update(overrides)
    return BuildingSpec(**base)


class TestBuildingEnsembleConstruction:
    def test_empty_buildings(self):
        ens = BuildingEnsemble([])
        assert ens.n_buildings == 0
        r = ens.step(T_supply=75, T_amb=-5, GHI=0, dt_h=5 / 60)
        assert r["Q_zone_mw"] == 0.0
        assert len(r["T_indoor"]) == 0

    def test_empty_ensemble_occupancy_and_dhw(self):
        """空集合 occupancy_at 返回空数组、dhw 返回 zeros(24)、不抛异常。

        全不采暖 zone 的 ensemble 是空集合，引擎仍会调用
        occupancy_at / dhw_hourly_load_mw——schedule 字段必须在空分支
        提前 return 之前初始化（review 修复：原实现 AttributeError）。
        """
        ens = BuildingEnsemble([])
        occ = ens.occupancy_at(hour=10, season="winter", weekday=True)
        assert occ.shape == (0,)
        dhw = ens.dhw_hourly_load_mw(weekday=True)
        assert dhw.shape == (24,) and np.all(dhw == 0.0)

    def test_unheated_non_cooling_excluded(self):
        """is_heated=False 且无制冷能力（residential）不计入 ensemble。"""
        b1 = _make_building(building_id="b1")
        b2 = _make_building(building_id="b2", is_heated=False)
        ens = BuildingEnsemble([b1, b2])
        assert ens.n_buildings == 1

    def test_count_matches(self):
        bs = [_make_building(building_id=f"b{i}") for i in range(5)]
        ens = BuildingEnsemble(bs)
        assert ens.n_buildings == 5

    def test_initial_cold_storage_soc_injection(self):
        """2026-08-14 制冷闭环：zone 级蓄冷初始 SOC 注入——按栋容量比例
        分配；None → 0（既有行为）。warm-up 零控制不改 SOC，闭环观测
        即初始值（否则 MPC pin 0 → 蓄冷永不使用 → 峰值小时缺口）。"""
        b1 = _cooled_building(cap_mwh=2.0)
        b2 = _cooled_building(cap_mwh=6.0)
        ens = BuildingEnsemble([b1, b2], initial_cold_storage_mwh=6.0)
        # 容量 2:6 → 初始 SOC 1.5 : 4.5（总量 6.0 = 注入值）
        assert ens.cold_storage_soc == pytest.approx([1.5, 4.5])
        # 无注入 → 0（既有行为）
        ens0 = BuildingEnsemble([b1, b2])
        assert ens0.cold_storage_soc == [0.0, 0.0]
        # 注入超过容量 → clip 到容量
        ens_clip = BuildingEnsemble([b1, b2], initial_cold_storage_mwh=99.0)
        assert ens_clip.cold_storage_soc == pytest.approx([2.0, 6.0])


class TestBuildingEnsembleStep:
    def test_initial_temperature_is_setpoint(self):
        """无供热无得热时，初始室内温度保持在设定温度（不漂移）。"""
        ens = BuildingEnsemble([_make_building()])
        # T_supply=0（无供热），T_amb=setpoint（无温差），GHI=0（无太阳）
        r = ens.step(T_supply=0, T_amb=20.0, GHI=0, dt_h=5 / 60)
        assert r["T_indoor"][0] == pytest.approx(20.0, abs=0.5)

    def test_supply_heat_raises_indoor_temp(self):
        """供热时室内温度应上升。"""
        ens = BuildingEnsemble([_make_building()])
        r0 = ens.step(T_supply=75, T_amb=-5, GHI=0, dt_h=5 / 60)
        t0 = r0["T_indoor"][0]
        for _ in range(20):
            r = ens.step(T_supply=75, T_amb=-5, GHI=0, dt_h=5 / 60)
        assert r["T_indoor"][0] > t0

    def test_no_cold_step(self):
        """向量化步进的数值不发散（半隐式稳定性）。"""
        ens = BuildingEnsemble([_make_building()])
        for _ in range(500):
            r = ens.step(T_supply=75, T_amb=-5, GHI=0, dt_h=5 / 60)
        assert np.isfinite(r["T_indoor"][0])
        assert -50 < r["T_indoor"][0] < 150  # 物理合理范围

    def test_demand_positive_when_cold(self):
        """室外寒冷时需热量为正。"""
        ens = BuildingEnsemble([_make_building()])
        r = ens.step(T_supply=75, T_amb=-10, GHI=0, dt_h=5 / 60)
        assert r["Q_zone_mw"] > 0

    def test_solar_gain_increases_indoor(self):
        """有太阳辐射时室内温度比无辐射高（相同供热）。"""
        b = _make_building()
        ens_no = BuildingEnsemble([b])
        ens_solar = BuildingEnsemble([b])
        for _ in range(50):
            r_no = ens_no.step(T_supply=0, T_amb=5, GHI=0, dt_h=5 / 60)
        for _ in range(50):
            r_solar = ens_solar.step(T_supply=0, T_amb=5, GHI=800, dt_h=5 / 60)
        assert r_solar["T_indoor"][0] > r_no["T_indoor"][0]

    def test_return_temperature_bounded(self):
        """回水温度夹在 [T_indoor, T_supply]。"""
        ens = BuildingEnsemble([_make_building()])
        for _ in range(10):
            r = ens.step(T_supply=75, T_amb=-5, GHI=0, dt_h=5 / 60)
        t_indoor = r["T_indoor"][0]
        assert t_indoor <= r["T_return"] <= 75.0

    def test_multiple_buildings_vectorized(self):
        """多栋楼返回等长数组。"""
        types = ["residential", "commercial", "industrial"]
        bs = [
            _make_building(building_id=f"b{i}", building_type=t)
            for i, t in enumerate(types)
        ]
        ens = BuildingEnsemble(bs)
        r = ens.step(T_supply=75, T_amb=-5, GHI=200, dt_h=5 / 60)
        assert len(r["T_indoor"]) == 3
        # industrial 设定温度更低（16°C），初始应更低
        assert r["T_indoor"][2] < r["T_indoor"][0]


class TestBuildingEnsembleOccupancy:
    def test_step_occupancy_scales_internal_gains(self):
        """occupancy 数组缩放 Q_int：低占用 → 室温下降更明显。"""
        b = BuildingSpec(
            building_id="b1", floor_area_m2=1000.0, footprint_area_m2=250.0,
            height_m=12.0, internal_gains_W_per_m2=10.0,
            U_wall_W_per_m2K=0.5, U_roof_W_per_m2K=0.4, ACH=0.5,
        )
        ens = BuildingEnsemble([b])

        # 室外 0°C、无太阳、无供热（T_supply 与初始室温相等 → Q_supply≈0）
        high = ens.step(T_supply=20.0, T_amb=0.0, GHI=0.0, dt_h=0.5,
                        occupancy=np.array([1.0]))
        low = ens.step(T_supply=20.0, T_amb=0.0, GHI=0.0, dt_h=0.5,
                       occupancy=np.array([0.2]))
        assert low["T_indoor"][0] < high["T_indoor"][0]

    def test_ensemble_occupancy_at(self):
        """__init__ 依据 schedule_type+seed 预计算 occupancy（winter/workday）。"""
        b1 = BuildingSpec(building_id="b1", floor_area_m2=1000.0,
                          footprint_area_m2=250.0, height_m=12.0,
                          schedule_type="office", schedule_seed=1)
        b2 = BuildingSpec(building_id="b2", floor_area_m2=1000.0,
                          footprint_area_m2=250.0, height_m=12.0,
                          schedule_type="residential_24h", schedule_seed=2)
        ens = BuildingEnsemble([b1, b2])
        occ = ens.occupancy_at(hour=10, season="winter", weekday=True)
        assert occ.shape == (2,)
        assert 0.0 <= occ[0] <= 1.0 and 0.0 <= occ[1] <= 1.0
        # 办公建筑 10 点占用率 > 住宅 10 点占用率
        assert occ[0] > occ[1]


class TestBuildingEnsembleDHW:
    def test_ensemble_dhw_hourly_load(self):
        """DHW 日能量 = Σ hourly = 0.001163·persons·unit·55/24×24（Σ=24 尺标）。"""
        b = BuildingSpec(building_id="b1", floor_area_m2=1000.0,
                         footprint_area_m2=250.0, height_m=12.0,
                         has_dhw=True, persons=30, dhw_unit_L_per_person_day=60.0,
                         schedule_type="residential_24h", schedule_seed=3)
        ens = BuildingEnsemble([b])
        hourly = ens.dhw_hourly_load_mw(weekday=True)
        assert hourly.shape == (24,)
        daily_MW = float(hourly.sum())  # 24h 和（MW·h）
        expected = 0.001163 * 30 * 60 * 55 / 1e3  # MW·h（base_kW×Σfactor/1e3）
        assert daily_MW == pytest.approx(expected, rel=0.05)

    def test_ensemble_dhw_weekend_scaled_at_daily_level(self):
        """周末缩放作用在日总量层：office 周末日能量 = 工作日的 25%。"""
        b = BuildingSpec(building_id="b1", floor_area_m2=1000.0,
                         footprint_area_m2=250.0, height_m=12.0,
                         has_dhw=True, persons=100, dhw_unit_L_per_person_day=10.0,
                         schedule_type="office", schedule_seed=4)
        ens = BuildingEnsemble([b])
        wd = float(ens.dhw_hourly_load_mw(weekday=True).sum())
        we = float(ens.dhw_hourly_load_mw(weekday=False).sum())
        assert we == pytest.approx(wd * 0.25, rel=0.05)


class TestBuildingEnsembleCooling:
    """制冷负热注入 + 每栋蓄冷 SOC（spec §5.1，2026-08-12）。"""

    def test_direct_cooling_lowers_indoor_temp(self):
        """35°C 室外、无供热、直供 1 MW 制冷 → 室温低于无制冷对照。"""
        ens = BuildingEnsemble([_cooled_building()])
        r0 = ens.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                      cooling_direct_mw=0.0)
        r1 = ens.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                      cooling_direct_mw=1.0)
        assert r1["T_indoor"][0] < r0["T_indoor"][0]

    def test_cold_storage_charge_discharge_soc(self):
        """充冷 0.5 MW×1h×rte → SOC 0.425；放冷 0.3 MW → SOC 下降。"""
        ens = BuildingEnsemble([_cooled_building()])
        ens.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                 cooling_charge_mw=0.5)
        assert ens.cold_storage_soc[0] == pytest.approx(0.5 * 0.85, abs=1e-6)
        ens.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                 cooling_discharge_mw=0.3)
        assert ens.cold_storage_soc[0] == pytest.approx(0.425 - 0.3, abs=1e-6)

    def test_cold_storage_power_saturation(self):
        """充冷超功率 → SOC 增量 = 功率上限 × rte × dt；放冷超 SOC → 不越 0。"""
        ens = BuildingEnsemble([_cooled_building(power_mw=0.5)])
        ens.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                 cooling_charge_mw=2.0)
        assert ens.cold_storage_soc[0] == pytest.approx(0.5 * 0.85, abs=1e-6)
        ens.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                 cooling_discharge_mw=5.0)
        assert ens.cold_storage_soc[0] == 0.0

    def test_direct_cooling_saturates_at_power(self):
        """直供超功率按 _cs_power 逐栋饱和：2.0 MW 与 0.5 MW 直供效果相同。

        2026-08-13 自限钳制后：初始 T_in = 设定点 → 自限 0，先加热升温
        使冷却生效，再对比超功率/满功率——两者均被钳到 min(0.5 MW, 自限)
        （自限也钳时两者同值，断言不变）。
        """
        e_sat = BuildingEnsemble([_cooled_building(power_mw=0.5)])
        e_full = BuildingEnsemble([_cooled_building(power_mw=0.5)])
        for _ in range(2):  # 加热升温到设定点以上，使自限 > 0
            e_sat.step(T_supply=20.0, T_amb=35.0, GHI=500.0, dt_h=1.0)
            e_full.step(T_supply=20.0, T_amb=35.0, GHI=500.0, dt_h=1.0)
        r_sat = e_sat.step(T_supply=20.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                           cooling_direct_mw=2.0)
        r_full = e_full.step(T_supply=20.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                             cooling_direct_mw=0.5)
        assert r_sat["T_indoor"][0] == pytest.approx(r_full["T_indoor"][0],
                                                     abs=1e-9)

    def test_direct_cooling_self_limited_at_setpoint(self):
        """自限钳制（2026-08-13 修复）：巨量直供不把建筑降到设定点以下。

        100 m² 小楼 + 100 MW 直供（诊断实证 step-0 溴化锂分派 4,541.6 MW
        量级）：修复前无自限 → 室温崩坏至 -364°C；修复后冷却最多把建筑
        降到设定点（风扇盘管随 ΔT 自限）——T ≥ 设定点，且 T 高于设定点
        时冷却生效（低于无制冷对照）。修复前该测试：T ≈ -364 → 两断言全挂。
        """
        setpoint = 20.0
        b = _make_building(building_id="c1", building_type="commercial")
        e0 = BuildingEnsemble([b])  # 对照：不制冷
        e1 = BuildingEnsemble([b])
        # 先加热到设定点以上（室外 45°C + 太阳辐射）
        for _ in range(3):
            e0.step(T_supply=20.0, T_amb=45.0, GHI=800.0, dt_h=1.0)
            e1.step(T_supply=20.0, T_amb=45.0, GHI=800.0, dt_h=1.0)
        r0 = e0.step(T_supply=20.0, T_amb=45.0, GHI=800.0, dt_h=1.0,
                     cooling_direct_mw=0.0)
        r1 = e1.step(T_supply=20.0, T_amb=45.0, GHI=800.0, dt_h=1.0,
                     cooling_direct_mw=100.0)
        # 不崩坏：室温不低于设定点
        assert np.isfinite(r1["T_indoor"][0])
        assert r1["T_indoor"][0] >= setpoint - 1.0
        # 冷却生效：T 高于设定点时制冷低于无制冷对照
        assert r1["T_indoor"][0] < r0["T_indoor"][0]

    def test_cooling_self_limit_includes_steady_gain(self):
        """自限钳含稳态增益项（2026-08-13 二次修正）：高内热建筑巨量直供
        → 稳态室温 ≈ 设定点（±几度），且显著低于无制冷对照。

        诊断实测（168h 验收）：100 m² 建筑 30 W/m² 内热 = 3 kW 增益，
        40°C 时瞬态自限仅 ~2 kW → 冷却上限 < 增益 → 均衡温度 57.7°C
        （8503/9072 zone-steps 违例）。含增益后 limit = 瞬态 + 增益：
        设定点处瞬态 = 0、limit = 增益，冷却恰好抵消注入热流。实测
        收敛 ≈ 设定点−2.3°C（显式 gain 与隐式 2R1C 求解的离散偏移，
        2000 h 稳定不漂移；修复前该测试：r1 ≈ 无制冷对照 ≈ 70°C）。
        """
        setpoint = 26.0
        b = _make_building(
            building_id="h1", building_type="commercial", tn_C=setpoint,
            internal_gains_W_per_m2=30.0,  # 3 kW @ 100 m²
        )
        e0 = BuildingEnsemble([b])  # 对照：不制冷
        e1 = BuildingEnsemble([b])
        # 40°C 稳态（无供热：T_supply < 设定点 → Q_supply 恒 0；GHI=0
        # 无太阳——增益纯粹来自内热 3 kW + 渗透 + 围护对流）。
        for _ in range(72):  # 72 h 充分收敛（时间常数 ~17 min）
            e0.step(T_supply=20.0, T_amb=40.0, GHI=0.0, dt_h=1.0)
            e1.step(T_supply=20.0, T_amb=40.0, GHI=0.0, dt_h=1.0,
                    cooling_direct_mw=100.0)  # 巨量直供 ≫ 3 kW 增益
        r0 = e0.step(T_supply=20.0, T_amb=40.0, GHI=0.0, dt_h=1.0)
        r1 = e1.step(T_supply=20.0, T_amb=40.0, GHI=0.0, dt_h=1.0,
                     cooling_direct_mw=100.0)
        t0, t1 = float(r0["T_indoor"][0]), float(r1["T_indoor"][0])
        # 稳态室温 ≈ 设定点（±几度；修复前 ≈70°C 远离设定点）
        assert t1 <= setpoint + 2.0
        assert t1 >= setpoint - 3.0
        # 显著低于无制冷对照（对照均衡 ≈70°C）
        assert t1 <= t0 - 10.0

    def test_cooling_allocated_by_floor_area(self):
        """面积比例分配（2026-08-13 修复）：冷却按建筑面积分配。

        大商场 9 万 m² + 小店 1 千 m²（同高 12 m）直供 100 kW：面积比例下
        大店获 98.9% 冷量（drop_big ≈ 0.27°C）、小店 1.1%（drop_small ≈
        0.13°C）；均分下小店分得 50 kW ≫ 可吸收量 → drop ≈ 5.8°C（比
        大店高 40×）。断言小店降温不异常放大（drop_small ≤ 1.5×drop_big）
        + 不崩坏——均分实现下必失败。注：两栋 drop 不严格相等——隐式
        2R1C 中围护结构热沉比例不同（小楼围护/空气比高），冷却阻尼不同。
        """
        big = BuildingSpec(building_id="big", building_type="commercial",
                           floor_area_m2=90_000.0, footprint_area_m2=22_500.0,
                           height_m=12.0)
        small = BuildingSpec(building_id="small", building_type="commercial",
                             floor_area_m2=1_000.0, footprint_area_m2=250.0,
                             height_m=12.0)
        e0 = BuildingEnsemble([big, small])  # 对照：不制冷
        e1 = BuildingEnsemble([big, small])
        # 加热到设定点以上（室外 55°C，无太阳——降温幅度断言不受太阳干扰）
        for _ in range(12):
            e0.step(T_supply=20.0, T_amb=55.0, GHI=0.0, dt_h=1.0)
            e1.step(T_supply=20.0, T_amb=55.0, GHI=0.0, dt_h=1.0)
        t0 = e0.step(T_supply=20.0, T_amb=55.0, GHI=0.0, dt_h=1.0,
                     cooling_direct_mw=0.0)["T_indoor"]
        r1 = e1.step(T_supply=20.0, T_amb=55.0, GHI=0.0, dt_h=1.0,
                     cooling_direct_mw=0.1)
        t1 = r1["T_indoor"]
        drop_big = float(t0[0] - t1[0])
        drop_small = float(t0[1] - t1[1])
        # 小店不过冷崩坏（不低于设定点）
        assert t1[1] >= 20.0 - 1.0
        # 面积比例：小店降温不异常放大（均分下 drop_small ≈ 5.8 ≫ 1.5×drop_big）
        assert drop_small <= 1.5 * drop_big
        assert drop_big >= 0.1  # 大店确实获得冷量

    def test_no_storage_building_still_cooled_directly(self):
        """无蓄冷建筑（power=None→0，composer 小面积楼）仍可直供制冷。"""
        ens = BuildingEnsemble([_cooled_building(power_mw=None)])
        r0 = ens.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                      cooling_direct_mw=0.0)
        r1 = ens.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                      cooling_direct_mw=1.0)
        assert r1["T_indoor"][0] < r0["T_indoor"][0]

    def test_residential_not_affected_by_cooling(self):
        """住宅楼（无制冷能力）不受制冷指令影响——两集合同一步对比。"""
        b = _make_building(building_id="r1", building_type="residential")
        e0 = BuildingEnsemble([b])
        e1 = BuildingEnsemble([b])
        r0 = e0.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                     cooling_direct_mw=0.0)
        r1 = e1.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                     cooling_direct_mw=1.0)
        assert r1["T_indoor"][0] == pytest.approx(r0["T_indoor"][0], abs=1e-12)

    def test_soc_not_advanced_on_dry_run(self):
        """commit=False（GS 干跑）不推进蓄冷 SOC。"""
        ens = BuildingEnsemble([_cooled_building()])
        ens.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                 cooling_charge_mw=0.5, commit=False)
        assert ens.cold_storage_soc[0] == 0.0

    def test_empty_ensemble_cold_storage_attrs(self):
        """空集合：cold_storage_soc 空列表、制冷指令不抛异常。"""
        ens = BuildingEnsemble([])
        assert ens.cold_storage_soc == []
        r = ens.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                     cooling_direct_mw=1.0, cooling_charge_mw=0.5)
        assert len(r["T_indoor"]) == 0

    def test_cooling_subset_mean_not_dragged_by_unheated_residential(self):
        """方案 A（2026-08-13）：T_indoor_cooling_mean = 制冷能力子集均值。

        混合集合（冷却商业楼 26°C + 未制冷住宅 ~50°C）：制冷子集均值 ≈
        商业设定点（±2-3°C，同 test_cooling_self_limit 容差）——不被未
        制冷住宅拖出 [24,28] 带；整体均值（含 ~50°C 住宅）明显更高。
        """
        cool = _make_building(building_id="c1", building_type="commercial",
                              tn_C=26.0)
        hot = _make_building(building_id="r1", building_type="residential",
                             tn_C=50.0)
        ens = BuildingEnsemble([cool, hot])
        # 40°C 室外无太阳充分收敛：冷却楼被巨量直供压到设定点附近
        for _ in range(72):
            ens.step(T_supply=20.0, T_amb=40.0, GHI=0.0, dt_h=1.0,
                     cooling_direct_mw=100.0)
        r = ens.step(T_supply=20.0, T_amb=40.0, GHI=0.0, dt_h=1.0,
                     cooling_direct_mw=100.0)
        cooling_mean = r["T_indoor_cooling_mean"]
        # 精确定义：制冷子集均值（掩码口径，与 LP 观测同源）
        assert cooling_mean == pytest.approx(
            float(np.mean(r["T_indoor"][ens._cooling_mask])), abs=1e-9
        )
        # 语义：制冷子集 ≈ 商业设定点 26（±2-3°C）
        assert 26.0 - 3.0 <= cooling_mean <= 26.0 + 3.0
        # 不被未制冷住宅拖高：整体均值（含 ~50°C 住宅）显著更高
        assert float(np.mean(r["T_indoor"])) > cooling_mean + 10.0

    def test_cooling_subset_mean_falls_back_to_overall(self):
        """方案 A：无冷却成员的集合 → T_indoor_cooling_mean = 整体均值。

        纯采暖 zone 的观测语义逐位不变（zone 观测 = ensemble 整体均值）。
        """
        ens = BuildingEnsemble([_make_building(building_id="r1")])
        r = ens.step(T_supply=75.0, T_amb=-5.0, GHI=0.0, dt_h=1.0)
        assert r["T_indoor_cooling_mean"] == pytest.approx(
            float(np.mean(r["T_indoor"])), abs=1e-12
        )


class TestBuildingEnsembleMemberSemantics:
    """T9b：成员语义 = 采暖 OR 制冷能力（spec §1.3 资格集）。

    2026-08-12 数据实证：wuhan 39,465 栋 commercial/public/industrial
    仅 420 栋采暖（~2%）——原"仅采暖"过滤使制冷能力建筑几乎全部不在
    sim 集合，168h 制冷段闭环无响应。修复：不采暖但属制冷能力类型
    （commercial/public/industrial）的建筑入成员，供热路径归零。
    """

    def test_unheated_cooling_building_is_member(self):
        """不采暖商业楼在成员内（is_heated=False + commercial）。"""
        b = _make_building(building_id="c1", building_type="commercial",
                           is_heated=False)
        ens = BuildingEnsemble([b])
        assert ens.n_buildings == 1

    def test_unheated_cooling_building_direct_cooling_response(self):
        """不采暖商业楼直供制冷响应：35°C 室外 + 1 MW 直供 → 室温下降。

        2026-08-13 自限钳制后 100 m² 小楼 1 MW 被钳到自限（风扇盘管随
        ΔT 自限，~kW 级）——须预热使自限 > 0 后同步对照（不制冷 vs
        1 MW），顺序步在瞬态升温下的"先热后冷"对比不可用。
        """
        b = _make_building(building_id="c1", building_type="commercial",
                           is_heated=False)
        e0 = BuildingEnsemble([b])  # 对照：不制冷
        e1 = BuildingEnsemble([b])
        for _ in range(3):
            e0.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0)
            e1.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0)
        r0 = e0.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                     cooling_direct_mw=0.0)
        r1 = e1.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                     cooling_direct_mw=1.0)
        assert r1["T_indoor"][0] < r0["T_indoor"][0]

    def test_unheated_cooling_building_zero_heating_path(self):
        """不采暖商业楼供热路径恒零：emitter_UA=0 → Q_zone=0、T_return
        回退 T_indoor（无散热器出流，has_flow = Q_supply>0 自动排除）。"""
        b = _make_building(building_id="c1", building_type="commercial",
                           is_heated=False)
        ens = BuildingEnsemble([b])
        assert ens._emitter_UA[0] == 0.0
        r = ens.step(T_supply=75.0, T_amb=-5.0, GHI=0.0, dt_h=1.0)
        assert r["Q_zone_mw"] == 0.0
        assert r["T_return"] == pytest.approx(float(r["T_indoor"][0]), abs=1e-9)

    def test_heated_member_emitter_unchanged(self):
        """采暖成员 emitter_UA 不受归零影响（与同参数纯采暖集合一致）。"""
        heated = _make_building(building_id="c1", building_type="commercial",
                                is_heated=True)
        unheated = _make_building(building_id="c2", building_type="commercial",
                                  is_heated=False)
        e_mixed = BuildingEnsemble([heated, unheated])
        e_pure = BuildingEnsemble([heated])
        assert e_mixed._emitter_UA[0] == pytest.approx(e_pure._emitter_UA[0])

    def test_mixed_ensemble_paths(self):
        """混合集合（采暖住宅 + 不采暖商业 + 采暖商业）：

        - Q_zone 只计采暖楼（与仅含两采暖楼的参考集合同值）
        - 制冷只作用冷却楼：同状态同步对照（冷却 0 vs 0.01 MW，逐栋
          5 kW——100 m² 级楼宇空气热容小，1h 室温下降可断言）下住宅
          不受影响、两商业楼均降温（不采暖商业楼在成员内才有制冷响应）

        注：不用顺序 r0→r1 对照——T_supply=75 供热下采暖楼仍在瞬态
        升温，顺序步的起始状态不同（先验缺陷）。
        """
        r_heated = _make_building(building_id="r1", building_type="residential",
                                  is_heated=True)
        c_unheated = _make_building(building_id="c1", building_type="commercial",
                                    is_heated=False)
        c_heated = _make_building(building_id="c2", building_type="commercial",
                                  is_heated=True)
        ens = BuildingEnsemble([r_heated, c_unheated, c_heated])
        assert ens.n_buildings == 3
        assert list(ens._cooling_mask) == [False, True, True]

        # Q_zone 只计采暖楼：与仅含两采暖楼的参考集合同值
        ref = BuildingEnsemble([r_heated, c_heated])
        r_mix = ens.step(T_supply=75.0, T_amb=-5.0, GHI=0.0, dt_h=1.0)
        r_ref = ref.step(T_supply=75.0, T_amb=-5.0, GHI=0.0, dt_h=1.0)
        assert r_mix["Q_zone_mw"] == pytest.approx(r_ref["Q_zone_mw"])

        # 制冷只作用冷却楼：同步对照（同起始状态，冷却 0 vs 0.01 MW）。
        # 2026-08-13 自限钳制后初始 T_in = 设定点 → 冷却被钳到 0，先同步
        # 加热升温（不制冷）使自限 > 0 再对比。
        e0 = BuildingEnsemble([r_heated, c_unheated, c_heated])
        e1 = BuildingEnsemble([r_heated, c_unheated, c_heated])
        for _ in range(2):
            e0.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0)
            e1.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0)
        r0 = e0.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                     cooling_direct_mw=0.0)
        r1 = e1.step(T_supply=75.0, T_amb=35.0, GHI=500.0, dt_h=1.0,
                     cooling_direct_mw=0.01)
        assert r1["T_indoor"][0] == pytest.approx(r0["T_indoor"][0], abs=1e-12)
        assert r1["T_indoor"][1] < r0["T_indoor"][1]
        assert r1["T_indoor"][2] < r0["T_indoor"][2]

    def test_unheated_non_cooling_still_empty(self):
        """既有无采暖无冷却集合（residential + is_heated=False）→ 空集合
        零回归：初始化路径与空集合语义不变。"""
        b = _make_building(building_id="r1", building_type="residential",
                           is_heated=False)
        ens = BuildingEnsemble([b])
        assert ens.n_buildings == 0
        r = ens.step(T_supply=75.0, T_amb=-5.0, GHI=0.0, dt_h=5 / 60)
        assert r["Q_zone_mw"] == 0.0
        assert len(r["T_indoor"]) == 0
        assert ens.cold_storage_soc == []


def test_step_reports_heated_mean():
    """step 返回 T_indoor_heated_mean（采暖子集面积加权均值，2026-08-16 P1-1）。"""
    from contracts.sim_spec import BuildingSpec, envelope_to_rc
    from thermasim.simulation.building_ensemble import BuildingEnsemble

    b1 = BuildingSpec(
        building_id="b1", building_type="residential", floor_area_m2=100.0,
        footprint_area_m2=50.0, height_m=3.0, is_heated=True, zone_id="0",
        internal_gains_W_per_m2=4.0, thermal_mass_kJ_per_m2K=100.0,
    )
    b2 = BuildingSpec(
        building_id="b2", building_type="commercial", floor_area_m2=900.0,
        footprint_area_m2=300.0, height_m=3.0, is_heated=False, zone_id="0",
        internal_gains_W_per_m2=15.0, thermal_mass_kJ_per_m2K=100.0,
    )
    ens = BuildingEnsemble([b1, b2])
    res = ens.step(T_supply=0.0, T_amb=5.0, GHI=0.0, dt_h=1.0, occupancy=np.ones(2))
    assert "T_indoor_heated_mean" in res
    # 未采暖成员（emitter_UA=0）不参与采暖子集均值
    assert res["T_indoor_heated_mean"] == float(ens._T_indoor[0])
