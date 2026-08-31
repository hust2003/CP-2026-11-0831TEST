"""ModelInput — pure data injection interface for optimization/ consumers.

零 Pyomo/Pydantic 依赖，仅 NumPy + dataclass。被 thermanexus 的
data/、forge/、optimization/、control/ 及 thermasim 共同消费。
定义在 contracts/ 以保持单向依赖拓扑——所有包可 import contracts/。
"""

from dataclasses import dataclass, field

import numpy as np


@dataclass
class ModelInput:
    """优化模型的纯数据注入接口。

    上游（data/pipeline.py）组装此对象，下游（optimization/、control/）
    从中读取 Pyomo Param。零优化逻辑——仅数据承载。

    Attributes
    ----------
    demand : np.ndarray, shape [T, Z]
        逐时逐区热需求 [MW]。
    T_ambient : np.ndarray, shape [T]
        逐时室外温度 [°C]。
    solar_irradiance : np.ndarray, shape [T]
        逐时水平面太阳辐照度 [W/m²]。
    wind_capacity_factor : np.ndarray or None, shape [T]
        逐时风机容量因子 [0, 1]——ERA5 逐时风速经功率曲线参数化
        （切入 3 / 额定 12 / 切出 25 m/s + 幂律指数，见
        ``thermanexus.data.weather.wind_capacity_factor``）。
        LP 侧对风电供热源施加逐时上界
        ``x_out[wind,i,z,t] <= wind_capacity_factor[t] * x_cap[wind,i,z]``
        （天然允许隐式弃风）。None = 场景未启用风电（S7 新机制）。
    electricity_price : np.ndarray, shape [T]
        逐时电价 [CNY/MWh]。若无 TOU profile 则为全时段常数。
    zone_ids : list[str]
        Z 个 zone 标识符（planning unit）。
    source_ids : list[str]
        I 个热源技术标识符。
    storage_ids : list[str]
        S 个储热技术标识符。
    timesteps : list[int]
        T 个时间步索引。
    station_ids : list[str]
        原子单元（station）标识符列表 [N_stations]。1 station ≈ 200 栋建筑
        = 1 座换热站 + 1 张二次网。空列表 = 未启用 station 级分解（向后兼容）。
    super_zone_ids : list[str]
        LP 单元（super-zone）标识符列表 [N_super_zones]。1 super-zone ≈
        10000 栋建筑 ≈ 10 zones。空列表 = 未启用 super-zone 分组（向后兼容）。
    station_to_zone : dict[str, str]
        station → zone 映射（原子单元归属哪个 planning unit）。
    zone_to_super_zone : dict[str, str]
        zone → super-zone 映射（planning unit 归属哪个 LP 单元）。
    I_solar_ori : dict[str, np.ndarray] or None
        朝向分解辐照度，key 为朝向标识符。None = 朝向分解未启用。
    cluster_weights : list[float] or None
        |K| 个典型日权重数组。仅投资 LP 模式非空（C13 跨日 SOC 递推依赖）。
        运行 LP 和 MPC 模式为 None。
    building_C_MW_per_K_per_h : np.ndarray or None
        [Z] 逐区建筑热容，单位 MW per K per hour。
        None 表示投资 LP 模式（不激活室内温度约束）。
    building_UA_MW_per_K : np.ndarray or None
        [Z] 逐区建筑总热损系数，单位 MW/K。
    building_T_setpoint_C : np.ndarray or None
        [Z] 逐区建筑面积加权平均室内设定温度 [°C]。
    building_C_cooling_MW_per_K_per_h : np.ndarray or None
        [Z] 逐区**制冷能力子集**建筑热容，单位 MW per K per hour
        （方案 A 2026-08-13：zone 观测 = 制冷能力子集均值——LP C2 动力学
        制冷步须同口径）。数据源 = ``zone.cooling_building_archetypes``
        （commercial/public/industrial 全量，无论采暖）；zone 无制冷集回退
        加热集参数；全场景无制冷集 → None（供热步/旧场景行为逐位不变）。
    building_UA_cooling_MW_per_K : np.ndarray or None
        [Z] 逐区**制冷能力子集**建筑总热损系数，单位 MW/K。
    building_T_setpoint_cooling_C : np.ndarray or None
        [Z] 逐区**制冷能力子集**建筑面积加权平均室内设定温度 [°C]。
    demand_high_grade : np.ndarray or None
        [T, Z] 逐时逐区高温需求（供水温度 >= 90 °C）[MW]。
        None 表示未启用温度梯级利用（C14 约束自动跳过）。
    demand_low_grade : np.ndarray or None
        [T, Z] 逐时逐区低温需求（供水温度 <= 60 °C）[MW]。
        None 表示未启用温度梯级利用（C14 约束自动跳过）。
    peak_demand_mw : np.ndarray or None
        [Z] 全采暖季逐区峰值热需求 [MW]（``max_t demand[t,z]``）。
        仅投资 LP 模式非空（C1 峰值容量约束依赖，DECISIONS 2026-06-15 方案 A）；
        MPC / 运行 LP 模式为 None，峰值约束自动跳过。
    peak_demand_high_mw : np.ndarray or None
        [Z] 全采暖季逐区**高温级**峰值热需求 [MW]——C14 cascade 品位分级
        （``max_t demand[t,z] × high_temp_demand_fraction[z]``，与
        ``demand_high_grade`` 同源）。2026-08-09 54-zone capacity 族修复：
        投资 LP 容量约束按品位分级（高品位源容量 >= 高温级峰值 × margin），
        否则总容量够但高品位源不足 → 运行 LP 全季 infeasible。
        None = 未启用分级约束（向后兼容）。
    t_req_peak : float or None
        全季最冷日所需供水温度 [°C]——温度分级容量约束的数据源（spec
        2026-08-11）：投资 LP 据此保证极端冷日可行源容量 >= 全季峰值
        × margin。与 _base_model 的 C6 feasible 同源（HeatingCurve 口径）。
        None = 未装配（向后兼容，约束 no-op）。
    cooling_mask : np.ndarray or None
        [T] 制冷段时间步掩码（1 = 制冷段，0 = 供热段）——溴化锂吸收制冷
        机组（``absorption_chiller``）时段门控（批次 0.1.41）：机组只在
        制冷段出力（供热季不出力——fuel_cost=0 的余热驱动简化需门控，
        否则 LP 当免费锅炉在供热季出力）。投资典型日链 = 供热段 0 +
        夏季代表日 1；运行 LP 全时序 = 供热季段 0 + 制冷段 1。
        None = 未启用制冷门控（向后兼容——旧场景/调用方零影响）。
    zone_cold_storage_MWh : np.ndarray or None
        [Z] zone 聚合蓄冷容量 [MWh 冷]；None/全 0 = 无蓄冷（约束跳过）。
    zone_cold_storage_power_MW : np.ndarray or None
        [Z] zone 聚合蓄冷充放功率 [MW]。
    waste_heat_factor : np.ndarray or None
        [T] 溴化锂逐时余热可用因子 [0, 1]；None = 无约束（向后兼容）。
    """

    # 核心时序数据 — NumPy 数组
    demand: np.ndarray  # [T, Z]
    T_ambient: np.ndarray  # [T]
    solar_irradiance: np.ndarray  # [T]
    electricity_price: np.ndarray  # [T]

    # 索引映射 — Python 原生类型
    zone_ids: list[str]
    source_ids: list[str]
    storage_ids: list[str]
    timesteps: list[int]

    # 可选扩展字段
    I_solar_ori: dict[str, np.ndarray] | None = None
    cluster_weights: list[float] | None = None
    building_C_MW_per_K_per_h: np.ndarray | None = None  # [Z]
    building_UA_MW_per_K: np.ndarray | None = None  # [Z]
    building_T_setpoint_C: np.ndarray | None = None  # [Z]
    # 方案 A（2026-08-13）：制冷能力子集热参数 [Z]——LP C2 制冷步切换
    # （观测 = 制冷子集均值，LP 动力学须同口径）；None = 无制冷集（供热
    # 步/旧场景行为逐位不变）
    building_C_cooling_MW_per_K_per_h: np.ndarray | None = None  # [Z]
    building_UA_cooling_MW_per_K: np.ndarray | None = None  # [Z]
    building_T_setpoint_cooling_C: np.ndarray | None = None  # [Z]
    demand_high_grade: np.ndarray | None = None  # [T, Z]
    demand_low_grade: np.ndarray | None = None  # [T, Z]
    existing_pipe_capacity: np.ndarray | None = None  # [Z] 既有管网剩余输送能力 [MW]
    pipe_aging_factor: np.ndarray | None = None
    """[Z] 老化管道剩余能力系数 [0,1]（C4 投资 LP 联动）——既有管网输送能力
    经 C1 管道老化模型衰减后的可用品额系数；``effective_capacity[z] =
    existing_pipe_capacity[z] × pipe_aging_factor[z]``。None = 未激活老化折算
    （向后兼容，等价全 1.0）。上游由 composer 逐管按 CJJ/T 185 衰减曲线
    聚合到 zone 级；``effective_capacity`` 作为投资 LP 新源容量上限。"""
    peak_demand_mw: np.ndarray | None = None  # [Z] 全季逐区峰值热需求 [MW]
    peak_demand_cooling_mw: np.ndarray | None = None  # [Z] 制冷段逐区峰值热需求 [MW]
    peak_demand_high_mw: np.ndarray | None = None  # [Z] 全季逐区高温级峰值 [MW]
    t_req_peak: float | None = None  # [°C] 全季最冷日所需供水温度（spec 2026-08-11 温度分级兜底）
    wind_capacity_factor: np.ndarray | None = None  # [T] 逐时风机容量因子 [0,1] (S7)
    cooling_mask: np.ndarray | None = None  # [T] 制冷段时间步掩码 1=制冷段 (0.1.41)
    zone_cold_storage_MWh: np.ndarray | None = None
    """[Z] zone 聚合蓄冷容量 [MWh 冷]；None/全 0 = 无蓄冷（约束跳过）。"""
    zone_cold_storage_power_MW: np.ndarray | None = None
    """[Z] zone 聚合蓄冷充放功率 [MW]。"""
    waste_heat_factor: np.ndarray | None = None
    """[T] 溴化锂逐时余热可用因子 [0,1]；None = 无约束（向后兼容）。"""
    prosumer_potential: np.ndarray | None = None
    """[T, Z] 产消者注入上界 [MW]（algorithm/22 式 3 ``P_prosumer``）——data pipeline
    预计算（无 clamp 1R1C 净需求负部聚合）。None = 未启用产消者（C19b 约束跳过）。"""
    low_temp_demand: np.ndarray | None = None
    """[T, Z] 低温二次网需求 [MW]（algorithm/22 式 2 ``D_low``）——
    ``demand[t,z] × (1 − high_temp_demand_fraction[z])`` 预计算。
    None = 未启用低温网（C19a 约束跳过）。"""
    pipe_tau_rc_h: np.ndarray | None = None
    """[P] 管壁热惯性 RC 时间常数 [h]（C5）——由 ``physics.pipe_dynamics``
    逐管计算。τ_RC ≪ 1h 的管段在 1h 步长下热惯性可忽略（城市级 DN200-500
    典型值 0.2–0.4h，接近阈值；DN800+ 长输管道 >0.5h 需启用动态模型）。
    None = 未启用管道热惯性（向后兼容，约束工厂 no-op）。"""
    pipe_delay_steps: np.ndarray | None = None
    """[P] 传输时滞延迟阶数 d_p = ceil(τ/Δt)（C6）——由
    ``physics.pipe_dynamics`` 逐管计算（τ 为柱塞流输送时间）。
    d_p = 0 的管段无时滞（城市级 <5km 典型值 0–1 步）。
    None = 未启用传输时滞（向后兼容，约束工厂 no-op）。"""
    station_ids: list[str] | None = None
    """S 个 station 标识符（Phase 5 三级递阶：Station = 原子单元
    ≈ 200 栋 = 1 换热站 + 1 二次网）。None = 未启用三级递阶
    （向后兼容，LP 在 zone 层运作）。"""
    super_zone_ids: list[str] | None = None
    """SZ 个超区标识符（Phase 5 三级递阶：Super-Zone = LP 单元
    ≈ 10000 栋 ≈ 10 zones）。None = 未启用三级递阶（向后兼容）。"""
    station_to_zone: dict[str, str] | None = None
    """Station → Zone 映射 {station_id: zone_id}（Phase 5）。
    LP 约束工厂据此将 station 级容量 / 出力聚合到 zone 级。
    None = 未启用（向后兼容）。"""
    zone_to_super_zone: dict[str, str] | None = None
    """Zone → Super-Zone 映射 {zone_id: super_zone_id}（Phase 5）。
    LP 据此在超区层聚合 zone 级决策。None = 未启用（向后兼容）。"""

    # 三级层次映射（Phase 4）——composer 填充，下游（optimization/、thermasim）
    # 消费。全部可选 + 空默认，旧场景（无 station/super-zone 分解）逐位兼容。
    station_ids: list[str] = field(default_factory=list)
    """原子单元标识符 [N_stations]——``StationDef.id`` 列表。"""
    super_zone_ids: list[str] = field(default_factory=list)
    """LP 单元标识符 [N_super_zones]——``SuperZoneConfig.id`` 列表。"""
    station_to_zone: dict[str, str] = field(default_factory=dict)
    """station → zone 映射（``StationDef.id`` → ``ZoneConfig.id``）。"""
    zone_to_super_zone: dict[str, str] = field(default_factory=dict)
    """zone → super-zone 映射（``ZoneConfig.id`` → ``SuperZoneConfig.id``）。"""

    def validate_shapes(self) -> list[str]:
        """运行时检查所有 ndarray shape 一致性。

        Returns
        -------
        list[str]
            发现的问题列表，空列表表示全部通过。
        """
        issues: list[str] = []
        n_t = self.n_timesteps
        n_z = self.n_zones

        checks: list[tuple[np.ndarray, tuple[int, ...], str]] = [
            (self.demand, (n_t, n_z), "demand [T, Z]"),
            (self.T_ambient, (n_t,), "T_ambient [T]"),
            (self.solar_irradiance, (n_t,), "solar_irradiance [T]"),
            (self.electricity_price, (n_t,), "electricity_price [T]"),
        ]
        for arr, expected_shape, label in checks:
            if arr.shape != expected_shape:
                issues.append(
                    f"{label}: expected {expected_shape}, got {arr.shape}"
                )

        if self.I_solar_ori is not None:
            for ori, arr in self.I_solar_ori.items():
                # isinstance 为运行时防御（类型注解保证 arr 必为 ndarray）
                if isinstance(arr, np.ndarray) and arr.shape != (n_t,):  # type: ignore[redundant-expr]
                    issues.append(
                        f"I_solar_ori[{ori!r}]: expected ({n_t},), got {arr.shape}"
                    )

        if (
            self.building_C_MW_per_K_per_h is not None
            and self.building_C_MW_per_K_per_h.shape != (n_z,)
        ):
            issues.append(
                f"building_C_MW_per_K_per_h: expected ({n_z},), "
                f"got {self.building_C_MW_per_K_per_h.shape}"
            )

        if (
            self.building_UA_MW_per_K is not None
            and self.building_UA_MW_per_K.shape != (n_z,)
        ):
            issues.append(
                f"building_UA_MW_per_K: expected ({n_z},), "
                f"got {self.building_UA_MW_per_K.shape}"
            )

        if (
            self.building_T_setpoint_C is not None
            and self.building_T_setpoint_C.shape != (n_z,)
        ):
            issues.append(
                f"building_T_setpoint_C: expected ({n_z},), "
                f"got {self.building_T_setpoint_C.shape}"
            )

        # 方案 A（2026-08-13）：制冷能力子集热参数 [Z]——照 building_C 模式
        # 校验（None = 无制冷集，跳过）
        if (
            self.building_C_cooling_MW_per_K_per_h is not None
            and self.building_C_cooling_MW_per_K_per_h.shape != (n_z,)
        ):
            issues.append(
                f"building_C_cooling_MW_per_K_per_h: expected ({n_z},), "
                f"got {self.building_C_cooling_MW_per_K_per_h.shape}"
            )

        if (
            self.building_UA_cooling_MW_per_K is not None
            and self.building_UA_cooling_MW_per_K.shape != (n_z,)
        ):
            issues.append(
                f"building_UA_cooling_MW_per_K: expected ({n_z},), "
                f"got {self.building_UA_cooling_MW_per_K.shape}"
            )

        if (
            self.building_T_setpoint_cooling_C is not None
            and self.building_T_setpoint_cooling_C.shape != (n_z,)
        ):
            issues.append(
                f"building_T_setpoint_cooling_C: expected ({n_z},), "
                f"got {self.building_T_setpoint_cooling_C.shape}"
            )

        if (
            self.demand_high_grade is not None
            and self.demand_high_grade.shape != (n_t, n_z)
        ):
            issues.append(
                f"demand_high_grade: expected {(n_t, n_z)}, "
                f"got {self.demand_high_grade.shape}"
            )

        if (
            self.demand_low_grade is not None
            and self.demand_low_grade.shape != (n_t, n_z)
        ):
            issues.append(
                f"demand_low_grade: expected {(n_t, n_z)}, "
                f"got {self.demand_low_grade.shape}"
            )

        if (
            self.existing_pipe_capacity is not None
            and self.existing_pipe_capacity.shape != (n_z,)
        ):
            issues.append(
                f"existing_pipe_capacity: expected ({n_z},), "
                f"got {self.existing_pipe_capacity.shape}"
            )

        if (
            self.pipe_aging_factor is not None
            and self.pipe_aging_factor.shape != (n_z,)
        ):
            issues.append(
                f"pipe_aging_factor: expected ({n_z},), "
                f"got {self.pipe_aging_factor.shape}"
            )

        if (
            self.peak_demand_mw is not None
            and self.peak_demand_mw.shape != (n_z,)
        ):
            issues.append(
                f"peak_demand_mw: expected ({n_z},), "
                f"got {self.peak_demand_mw.shape}"
            )

        if (
            self.peak_demand_cooling_mw is not None
            and self.peak_demand_cooling_mw.shape != (n_z,)
        ):
            issues.append(
                f"peak_demand_cooling_mw: expected ({n_z},), "
                f"got {self.peak_demand_cooling_mw.shape}"
            )

        if (
            self.peak_demand_high_mw is not None
            and self.peak_demand_high_mw.shape != (n_z,)
        ):
            issues.append(
                f"peak_demand_high_mw: expected ({n_z},), "
                f"got {self.peak_demand_high_mw.shape}"
            )

        if (
            self.wind_capacity_factor is not None
            and self.wind_capacity_factor.shape != (n_t,)
        ):
            issues.append(
                f"wind_capacity_factor: expected ({n_t},), "
                f"got {self.wind_capacity_factor.shape}"
            )

        if (
            self.zone_cold_storage_MWh is not None
            and self.zone_cold_storage_MWh.shape != (n_z,)
        ):
            issues.append(
                f"zone_cold_storage_MWh: expected ({n_z},), "
                f"got {self.zone_cold_storage_MWh.shape}"
            )

        if (
            self.zone_cold_storage_power_MW is not None
            and self.zone_cold_storage_power_MW.shape != (n_z,)
        ):
            issues.append(
                f"zone_cold_storage_power_MW: expected ({n_z},), "
                f"got {self.zone_cold_storage_power_MW.shape}"
            )

        if (
            self.waste_heat_factor is not None
            and self.waste_heat_factor.shape != (n_t,)
        ):
            issues.append(
                f"waste_heat_factor: expected ({n_t},), "
                f"got {self.waste_heat_factor.shape}"
            )

        if (
            self.prosumer_potential is not None
            and self.prosumer_potential.shape != (n_t, n_z)
        ):
            issues.append(
                f"prosumer_potential: expected {(n_t, n_z)}, "
                f"got {self.prosumer_potential.shape}"
            )

        if (
            self.low_temp_demand is not None
            and self.low_temp_demand.shape != (n_t, n_z)
        ):
            issues.append(
                f"low_temp_demand: expected {(n_t, n_z)}, "
                f"got {self.low_temp_demand.shape}"
            )

        # [P] 逐管动态数组——与 pipe 索引对齐（长度 = 管段数）；None = 未启用
        # 管道动态（向后兼容，约束工厂 no-op）
        if self.pipe_tau_rc_h is not None and self.pipe_tau_rc_h.shape != (self.n_pipes,):
            issues.append(
                f"pipe_tau_rc_h: expected ({self.n_pipes},), "
                f"got {self.pipe_tau_rc_h.shape}"
            )
        if (
            self.pipe_delay_steps is not None
            and self.pipe_delay_steps.shape != (self.n_pipes,)
        ):
            issues.append(
                f"pipe_delay_steps: expected ({self.n_pipes},), "
                f"got {self.pipe_delay_steps.shape}"
            )

        return issues

    @property
    def n_timesteps(self) -> int:
        return len(self.timesteps)

    @property
    def n_zones(self) -> int:
        return len(self.zone_ids)

    @property
    def n_sources(self) -> int:
        return len(self.source_ids)

    @property
    def n_storages(self) -> int:
        return len(self.storage_ids)

    @property
    def n_pipes(self) -> int:
        """管段数量 [P]——逐管动态数组的长度。

        ``pipe_tau_rc_h`` / ``pipe_delay_steps`` 均为 [P] 数组；两者之一
        非 None 时返回其长度，两者皆 None 时返回 0。
        """
        if self.pipe_tau_rc_h is not None:
            return self.pipe_tau_rc_h.shape[0]
        if self.pipe_delay_steps is not None:
            return self.pipe_delay_steps.shape[0]
        return 0

    def slice_time(self, start: int, end: int) -> "ModelInput":
        """MPC 48h 子切片。

        将 cluster_weights 设为 None——子切片不参与跨典型日递推。
        """
        return ModelInput(
            demand=self.demand[start:end, :],
            T_ambient=self.T_ambient[start:end],
            solar_irradiance=self.solar_irradiance[start:end],
            electricity_price=self.electricity_price[start:end],
            zone_ids=self.zone_ids,
            source_ids=self.source_ids,
            storage_ids=self.storage_ids,
            timesteps=self.timesteps[start:end],
            I_solar_ori={
                # isinstance 为运行时防御（类型注解保证 v 必为 ndarray）
                k: v[start:end] if isinstance(v, np.ndarray) else v  # type: ignore[redundant-expr]
                for k, v in (self.I_solar_ori or {}).items()
            }
            if self.I_solar_ori
            else None,
            cluster_weights=None,
            building_C_MW_per_K_per_h=self.building_C_MW_per_K_per_h,
            building_UA_MW_per_K=self.building_UA_MW_per_K,
            building_T_setpoint_C=self.building_T_setpoint_C,
            # 方案 A：制冷子集热参数 [Z]——与 zone_ids 对齐，不随时间切片
            building_C_cooling_MW_per_K_per_h=(
                self.building_C_cooling_MW_per_K_per_h
            ),
            building_UA_cooling_MW_per_K=self.building_UA_cooling_MW_per_K,
            building_T_setpoint_cooling_C=self.building_T_setpoint_cooling_C,
            demand_high_grade=(
                self.demand_high_grade[start:end, :]
                if self.demand_high_grade is not None
                else None
            ),
            demand_low_grade=(
                self.demand_low_grade[start:end, :]
                if self.demand_low_grade is not None
                else None
            ),
            existing_pipe_capacity=self.existing_pipe_capacity,
            # [Z] 数组与 zone_ids 对齐，不随时间切片——原样保留
            pipe_aging_factor=self.pipe_aging_factor,
            peak_demand_mw=self.peak_demand_mw,
            peak_demand_high_mw=self.peak_demand_high_mw,
            t_req_peak=self.t_req_peak,
            wind_capacity_factor=(
                self.wind_capacity_factor[start:end]
                if self.wind_capacity_factor is not None
                else None
            ),
            cooling_mask=(
                self.cooling_mask[start:end]
                if self.cooling_mask is not None
                else None
            ),
            # [Z] 数组与 zone_ids 对齐，不随时间切片——原样保留
            zone_cold_storage_MWh=self.zone_cold_storage_MWh,
            zone_cold_storage_power_MW=self.zone_cold_storage_power_MW,
            waste_heat_factor=(
                self.waste_heat_factor[start:end]
                if self.waste_heat_factor is not None
                else None
            ),
            prosumer_potential=(
                self.prosumer_potential[start:end, :]
                if self.prosumer_potential is not None
                else None
            ),
            low_temp_demand=(
                self.low_temp_demand[start:end, :]
                if self.low_temp_demand is not None
                else None
            ),
            # [P] 逐管热惯性/时滞数组与 pipe 索引对齐，不随时间切片——原样保留
            pipe_tau_rc_h=self.pipe_tau_rc_h,
            pipe_delay_steps=self.pipe_delay_steps,
            # 三级递阶标识（Phase 5）——与 zone_ids 对齐，不随时间切片
            station_ids=self.station_ids,
            super_zone_ids=self.super_zone_ids,
            station_to_zone=self.station_to_zone,
            zone_to_super_zone=self.zone_to_super_zone,
        )
