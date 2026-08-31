"""仿真引擎 —— Gauss-Seidel 迭代与状态管理。

提供 ``SimulationEngine``，在每个时间步通过 Gauss-Seidel 不动点迭代
耦合热源、管网、储热和建筑集群。状态（管壁温度、储热层温度、
建筑 RC 状态）跨时间步持续传递。

入参直接接受 ``contracts.sim_spec.SimSpec``（物理契约），不再依赖
``contracts.scenario.ScenarioModel``（优化契约）。建筑按 ``station_id``
分组（原子单元 = 1 换热站 + 1 二次网，~200 栋），``station_id`` 缺省时
回退 ``zone_id``（向后兼容）；每组一个 ``BuildingEnsemble``（每栋楼独立
2R1C、向量化推进）。观测按三级递阶聚合：station → zone → super-zone
（面积加权）。热源 / 储热 / 管网分别从 ``SimSpec`` 的 ``sources`` /
``storage`` / ``pipes`` 构建。

收敛性通过供给节点温度的最大变化量判断；若迭代在 ``max_iter`` 内未收敛，
则返回最后一次结果并附带正常噪声标记（不抛异常），以保证演示不被阻塞。
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Sequence
from typing import Any, cast

import numpy as np

from contracts.boundary import WeatherProfile
from contracts.mpc import ControlCommand, NoiseFlags, Observation
from contracts.sim_spec import NetworkDesign, SimSpec
from thermasim.simulation.building_ensemble import (
    _COOLING_TYPES,
    BuildingEnsemble,
)
from thermasim.simulation.network import NetworkSimulator
from thermasim.simulation.noise import (
    apply_flow_noise,
    apply_soc_noise,
    apply_temperature_noise,
)
from thermasim.simulation.source import HeatSourceModel
from thermasim.simulation.storage import LayeredStorage

logger = logging.getLogger(__name__)

# 供暖季判定阈值 [°C]：室外温度低于该值视为供暖季（season="winter"）。
# 依据：供暖期室外温度阈值（GB 50736 / 常规运行约定，≤10°C 进入采暖期）。
# 注意：这是肩部翻转点——T_amb 在阈值附近振荡会导致 season 逐时翻转，
# 每次翻转触发 occupancy 曲线按新键重建一次（惰性缓存已按键摊销，重建
# 每 (season, weekday) 键至多一次，成本可忽略）。
_HEATING_SEASON_T_AMB_C: float = 10.0

# 蓄冷观测键前缀（spec §5.2）：storage_soc["cold_storage_{zone}"] = zone
# 蓄冷 SOC 绝对值 [MWh 冷]。解包（do_step）、噪声跳过（spec §4.4——MWh
# 冷绝对值，apply_soc_noise 的 [0,1] 钳制会截断）、测试均引用此前缀。
_COLD_STORAGE_KEY_PREFIX: str = "cold_storage_"

# ---------------------------------------------------------------------------
# Default technology parameters (for HeatSourceModel and LayeredStorage)
# ---------------------------------------------------------------------------
#
# 保留作为兜底：当 SimSpec 中某技术缺少详细参数时使用。
# 正常路径下参数由 thermanexus 通过 derived 传入，不再依赖此表。
#


def _default_source_params(tech: str) -> dict[str, Any]:
    """Return sensible default source parameters for a technology key."""
    defaults: dict[str, dict[str, Any]] = {
        "gas_boiler": {
            "name": "gas_boiler",
            "efficiency": 0.90,
            "ramp_rate_pct_per_h": 0.5,
            "min_load_pct": 0.2,
            "fuel_type": "natural_gas",
            "emission_factor_tCO2_per_MWh": 0.2,
        },
        "coal_chp": {
            "name": "coal_chp",
            "efficiency": 0.85,
            "ramp_rate_pct_per_h": 0.03,
            "min_load_pct": 0.4,
            "fuel_type": "coal",
            "emission_factor_tCO2_per_MWh": 0.35,
        },
        "biomass_boiler": {
            "name": "biomass_boiler",
            "efficiency": 0.85,
            "ramp_rate_pct_per_h": 0.05,
            "min_load_pct": 0.3,
            "fuel_type": "biomass",
            "emission_factor_tCO2_per_MWh": 0.0,
        },
        "air_source_hp": {
            "name": "air_source_hp",
            "efficiency": 2.5,
            "ramp_rate_pct_per_h": 0.3,
            "min_load_pct": 0.1,
            "fuel_type": None,
            "emission_factor_tCO2_per_MWh": 0.0,
        },
        "water_source_hp": {
            "name": "water_source_hp",
            "efficiency": 3.5,
            "ramp_rate_pct_per_h": 0.2,
            "min_load_pct": 0.15,
            "fuel_type": None,
            "emission_factor_tCO2_per_MWh": 0.0,
        },
        "electric_boiler": {
            "name": "electric_boiler",
            "efficiency": 0.99,
            "ramp_rate_pct_per_h": 1.0,
            "min_load_pct": 0.0,
            "fuel_type": None,
            "emission_factor_tCO2_per_MWh": 0.0,
        },
        "geothermal": {
            "name": "geothermal",
            "efficiency": 4.0,
            "ramp_rate_pct_per_h": 0.1,
            "min_load_pct": 0.2,
            "fuel_type": None,
            "emission_factor_tCO2_per_MWh": 0.0,
        },
        "industrial_waste_heat": {
            "name": "industrial_waste_heat",
            "efficiency": 0.95,
            "ramp_rate_pct_per_h": 0.05,
            "min_load_pct": 0.5,
            "fuel_type": None,
            "emission_factor_tCO2_per_MWh": 0.0,
        },
        "solar_thermal": {
            "name": "solar_thermal",
            "efficiency": 0.7,
            "ramp_rate_pct_per_h": 1.0,
            "min_load_pct": 0.0,
            "fuel_type": None,
            "emission_factor_tCO2_per_MWh": 0.0,
        },
    }
    return defaults.get(tech, defaults["gas_boiler"])


def _default_storage_params(tech: str) -> dict[str, Any]:
    """Return sensible default storage parameters for a technology key."""
    defaults: dict[str, dict[str, Any]] = {
        "water_tank": {
            "name": "water_tank",
            "storage_type": "water_tank",
            "capacity_MWh": 50.0,
            "power_MW": 10.0,
            "rte": 0.85,
            "self_discharge_rate_per_h": 0.001,
            "c_rate": 0.3,
        },
        "pit_storage": {
            "name": "pit_storage",
            "storage_type": "pit_storage",
            "capacity_MWh": 200.0,
            "power_MW": 30.0,
            "rte": 0.75,
            "self_discharge_rate_per_h": 0.002,
            "c_rate": 0.15,
        },
        "borehole": {
            "name": "borehole",
            "storage_type": "borehole",
            "capacity_MWh": 500.0,
            "power_MW": 20.0,
            "rte": 0.5,
            "self_discharge_rate_per_h": 0.0005,
            "c_rate": 0.04,
        },
        "aquifer": {
            "name": "aquifer",
            "storage_type": "aquifer",
            "capacity_MWh": 1000.0,
            "power_MW": 50.0,
            "rte": 0.7,
            "self_discharge_rate_per_h": 0.0003,
            "c_rate": 0.05,
        },
        "thermochemical": {
            "name": "thermochemical",
            "storage_type": "thermochemical",
            "capacity_MWh": 100.0,
            "power_MW": 20.0,
            "rte": 0.5,
            "self_discharge_rate_per_h": 0.0001,
            "c_rate": 0.2,
            "charge_temp_threshold_C": 150.0,
        },
    }
    return defaults.get(tech, defaults["water_tank"])


# ---------------------------------------------------------------------------
# SimulationEngine
# ---------------------------------------------------------------------------


class SimulationEngine:
    """Transient district heating simulation engine with Gauss-Seidel coupling.

    Couples four sub-models at each time step:

    1. ``BuildingEnsemble`` — per-building 2R1C, vectorized, grouped by zone_id
    2. ``LayeredStorage`` — stratified thermal storage
    3. ``HeatSourceModel`` — nonlinear heat source with COP/ramp limits
    4. ``NetworkSimulator`` — hydraulic-thermal pipe network

    The four models are iterated to convergence (Gauss-Seidel fixed-point)
    at each time step.  State (pipe wall temperatures, storage layers,
    building RC states) persists across steps.

    Parameters
    ----------
    sim_spec : SimSpec
        Physical simulation specification (buildings, pipes, sources, storage).
    weather : WeatherProfile
        Hourly weather data for the simulation period.
    dt_min : int
        Time step length in minutes.  Default 5.
    random_seed : int or None
        Seed for the random number generator (noise, weather perturbation).
    """

    _MAX_ITER: int = 10
    _CONV_TOL: float = 0.01  # degC
    _WEATHER_PERTURB_INTERVAL: int = 12  # steps (1 h at 5-min timestep)

    # 溴化锂冷源 sim 侧 COP（spec §4.3 四端声明）：setpoint MW（网络侧热
    # 出力口径）→ 制冷出力 = setpoint × COP。spec §4.3 定义 absorption_cop
    # 从场景配置读取（optimization.absorption_cop，默认 1.0 向后兼容）；
    # 引擎侧未接配置传递（接线扩展点，T10 注记）——常量默认 1.0（wuhan
    # 现状 absorption_cop=1.0，数值等价直供，四端一致性成立）。
    _ABSORPTION_COP: float = 1.0

    def __init__(
        self,
        sim_spec: SimSpec,
        weather: WeatherProfile,
        dt_min: int = 5,
        random_seed: int | None = None,
        initial_cold_storage_soc: dict[str, float] | None = None,
        observation_subset: str = "cooling",
    ) -> None:
        if dt_min <= 0:
            raise ValueError("dt_min must be positive.")
        if observation_subset not in ("heated", "cooling"):
            raise ValueError(
                f"observation_subset 必须为 'heated' 或 'cooling'，got {observation_subset!r}"
            )
        self._dt_h: float = dt_min / 60.0
        self._sim_spec = sim_spec
        self._weather = weather
        self._rng = np.random.default_rng(random_seed)
        # 观测子集（2026-08-16 P1-1）："cooling"（默认，制冷窗口/旧行为）
        # = 制冷能力子集均值；"heated"（供热窗口）= 采暖子集均值——LP 供
        # 热模型同源同集（见 step() 观测段注释）。
        self._observation_subset: str = observation_subset

        # ---- Build building ensembles (one per station_id) ----------------
        # 三级递阶（Phase 2）：按 station_id 分组（原子单元 = 1 换热站 +
        # 1 二次网，~200 栋）；station_id 缺省（"0"）时回退到 zone_id 分组
        # （向后兼容：无 station_id 列的旧 gpkg/场景行为逐字节不变）。
        self._station_ids: list[str] = []
        station_buildings: dict[str, list[Any]] = {}
        for b in sim_spec.buildings:
            sid = b.station_id if b.station_id != "0" else b.zone_id
            if sid not in station_buildings:
                station_buildings[sid] = []
                self._station_ids.append(sid)
            station_buildings[sid].append(b)

        self._ensembles: dict[str, BuildingEnsemble] = {}
        for sid, blist in station_buildings.items():
            if blist:
                # 2026-08-14：蓄冷初始 SOC 注入（闭环验收口径——station 级
                # 投资解夏季段起点；warm_up 零控制不改变 SOC，观测即初始值）
                self._ensembles[sid] = BuildingEnsemble(
                    blist,
                    initial_cold_storage_mwh=(
                        initial_cold_storage_soc.get(sid)
                        if initial_cold_storage_soc
                        else None
                    ),
                )

        # 蓄冷 station 识别（spec §5.2 观测）：station 内任一**成员**建筑
        # （采暖 OR 制冷能力——T9b 成员语义，与 BuildingEnsemble 同口径）
        # 蓄冷容量 > 0 → 观测键 "cold_storage_{station}"（MWh 冷绝对值）。
        # 无蓄冷场景不出现键——与"无蓄冷场景现有行为逐字节等价"兼容
        # （spec §4.4）。T10 审查 Important #1：口径与 ensemble 成员一致
        # ——非成员建筑（不采暖无制冷能力）的蓄冷容量不产出空聚合 0 值键。
        self._zone_has_cold_storage: set[str] = {
            (b.station_id if b.station_id != "0" else b.zone_id)
            for b in sim_spec.buildings
            if (b.is_heated or b.building_type in _COOLING_TYPES)
            and (b.cold_storage_capacity_MWh or 0.0) > 0.0
        }

        # 层级映射（station → zone → super-zone）。station_id 缺省回退
        # zone_id 时，station 键即 zone 自身（向后兼容：映射为恒等）。
        self._station_to_zone: dict[str, str] = {}
        self._zone_to_super_zone: dict[str, str] = {}
        for b in sim_spec.buildings:
            sid = b.station_id if b.station_id != "0" else b.zone_id
            if sid not in self._station_to_zone:
                self._station_to_zone[sid] = b.zone_id
            if b.zone_id not in self._zone_to_super_zone:
                self._zone_to_super_zone[b.zone_id] = b.super_zone_id

        # ---- Build heat source models ---------------------------------------
        self._sources: dict[str, HeatSourceModel] = {}
        self._source_node: dict[str, str] = {}  # source_id → node
        for spec in sim_spec.sources:
            self._sources[spec.source_id] = HeatSourceModel(
                spec=spec,
                T_supply_design=sim_spec.network.supply_temp_C,
            )
            self._source_node[spec.source_id] = spec.node

        # ---- Build storage models -------------------------------------------
        self._storages: dict[str, LayeredStorage] = {}
        self._storage_node: dict[str, str] = {}  # storage_id → node
        for store_spec in sim_spec.storage:
            self._storages[store_spec.storage_id] = LayeredStorage(
                spec=store_spec,
                n_layers=3,
                T_min=sim_spec.network.return_temp_C,
                T_max=sim_spec.network.supply_temp_C,
            )
            self._storage_node[store_spec.storage_id] = store_spec.node

        # ---- Build network simulator ----------------------------------------
        self._network = NetworkSimulator(
            pipes=list(sim_spec.pipes),
            network_design=sim_spec.network,
        )

        # ---- State ----------------------------------------------------------
        self._timestep: int = 0

        # Gauss-Seidel convergence tracking
        self._last_delta_t_supply: float = 0.0

        # Energy tracking (reset each step)
        self._last_source_output_mw: float = 0.0
        self._last_demand_mw: float = 0.0
        self._last_storage_charge_mw: float = 0.0
        self._last_storage_loss_mw: float = 0.0
        self._last_pipe_loss_mw: float = 0.0
        self._last_delta_pipe_energy_mwh: float = 0.0

        # Cached last-step results for observation assembly
        self._last_node_temperatures: dict[str, float] = {}
        self._last_pipe_flows: dict[str, float] = {}
        self._last_storage_soc: dict[str, float] = {}
        self._last_zone_indoor: dict[str, float] = {}

        # 三级递阶需求聚合（Phase 2）：zone / super-zone 需求 = 下属 station
        # 需求之和（station 需求即 _last_zone_indoor 同口径的 zone_demands）。
        self._last_zone_demands: dict[str, float] = {}
        self._last_super_zone_demands: dict[str, float] = {}

        # Frozen-last values for flow noise (persistent across steps)
        self._flow_frozen: dict[str, float] = {}

        # Cloud Markov state for weather perturbation
        self._cloud_state: int = 0

        # Accumulated weather perturbation offsets (updated every
        # _WEATHER_PERTURB_INTERVAL steps by _apply_weather_perturbation).
        self._T_amb_offset: float = 0.0  # degC, Gaussian random-walk step
        self._GHI_factor: float = 1.0  # multiplicative cloud-state factor

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def warm_up(self, hours: float = 72.0) -> Observation:
        """Free-run the simulation to steady state with zero control.

        All heat source setpoints and storage commands are zero.  The
        buildings cool toward outdoor temperature under the influence of
        internal gains and solar radiation only.

        Parameters
        ----------
        hours : float
            Duration of the warm-up period [h].  Default 72.0.

        Returns
        -------
        Observation
            System state after the warm-up period.
        """
        n_steps = max(1, int(hours / self._dt_h))
        obs = Observation(timestep=0)

        logger.info("sim warm-up: %d steps", n_steps)
        for _ in range(n_steps):
            cmd = ControlCommand(
                timestep=self._timestep,
                source_setpoints=dict.fromkeys(self._sources, 0.0),
                storage_commands=dict.fromkeys(self._storages, 0.0),
            )
            obs = self.step(cmd)

        logger.info("sim warm-up complete")
        return obs

    def reset_indoor_to_setpoint(self, setpoint_c: float | None = None) -> None:
        """室内/围护温度钉回设定值（2026-08-14 制冷闭环验收口径）。

        warm_up 72h 零控制自由运行后制冷季建筑漂到 ~33°C（停机平衡）；
        制冷验收初始条件 = 运营状态（舒适带内）——warm_up 后重置
        （``ThermasimBackend.init(pin_t_indoor_setpoint=...)`` 调用）。
        ``setpoint_c`` 非 None → 统一钉冷却设定点（如 26）；None → 建筑
        采暖设定点。
        """
        for ens in self._ensembles.values():
            ens.reset_to_setpoint(setpoint_c)

    # ---- Backward-compat aliases (Phase 2 三级递阶) ----------------------
    @property
    def _zone_ids(self) -> list[str]:
        """向后兼容别名：ensemble 分组键列表（Phase 2 按 station_id 分组，
        station_id 缺省时回退 zone_id——与旧行为逐字节等价）。"""
        return self._station_ids

    def _aggregate_indoor_temps(
        self,
    ) -> tuple[dict[str, float], dict[str, float], dict[str, float]]:
        """三级递阶室内温度聚合（Phase 2）：station → zone → super-zone。

        以 station 级 ensemble 均值室内温度（``self._last_zone_indoor``，
        键 = station_id）为原子值，按建筑面积加权聚合至 zone 与 super-zone。

        Returns
        -------
        tuple
            ``(station_temps, zone_temps_agg, super_zone_temps)``：

            * ``station_temps`` — station_id → ensemble 均值室内温度 [°C]
              （与 ``self._last_zone_indoor`` 同内容，显式返回供观测组装）。
            * ``zone_temps_agg`` — zone_id → 面积加权均值 [°C]（下属
              station 按总建筑面积加权）。
            * ``super_zone_temps`` — super_zone_id → 面积加权均值 [°C]
              （下属 zone 按总建筑面积加权）。
        """
        station_temps: dict[str, float] = {}
        station_floor: dict[str, float] = {}
        for sid, ens in self._ensembles.items():
            if ens.n_buildings == 0:
                continue
            t = self._last_zone_indoor.get(sid)
            if t is None:
                t = float(np.mean(ens._T_indoor))
            station_temps[sid] = t
            station_floor[sid] = float(np.sum(ens._floor_area))

        # station → zone（面积加权）
        zone_weighted: dict[str, float] = {}
        zone_floor: dict[str, float] = {}
        for sid, t in station_temps.items():
            zid = self._station_to_zone.get(sid, sid)
            a = station_floor.get(sid, 0.0)
            zone_weighted[zid] = zone_weighted.get(zid, 0.0) + t * a
            zone_floor[zid] = zone_floor.get(zid, 0.0) + a
        zone_temps_agg: dict[str, float] = {
            zid: zone_weighted[zid] / zone_floor[zid]
            for zid in zone_weighted
            if zone_floor.get(zid, 0.0) > 0.0
        }

        # zone → super-zone（面积加权）
        sz_weighted: dict[str, float] = {}
        sz_floor: dict[str, float] = {}
        for zid, t in zone_temps_agg.items():
            szid = self._zone_to_super_zone.get(zid, zid)
            a = zone_floor.get(zid, 0.0)
            sz_weighted[szid] = sz_weighted.get(szid, 0.0) + t * a
            sz_floor[szid] = sz_floor.get(szid, 0.0) + a
        super_zone_temps: dict[str, float] = {
            szid: sz_weighted[szid] / sz_floor[szid]
            for szid in sz_weighted
            if sz_floor.get(szid, 0.0) > 0.0
        }

        return station_temps, zone_temps_agg, super_zone_temps

    def observation_from_state(self) -> Observation:
        """从当前引擎状态直接生成观测（不推进时间步）——2026-08-14 制冷
        验收：``reset_indoor_to_setpoint`` 后使用。零命令 step 会 1h 漂移
        回高温（热天 T_amb 34.8 下 26→34，2R1C 大热容漂移快），破坏
        "运营状态起步"语义——运营中是有制冷的，T 应保持在设定点附近。
        """
        zone_temps: dict[str, float] = {}
        for zone_id, ensemble in self._ensembles.items():
            if ensemble.n_buildings == 0:
                continue
            # 与 step 观测同口径（self._observation_subset——供热窗口 = 采
            # 暖子集均值，制冷窗口 = 制冷能力子集均值；无对应成员 → 整体
            # 均值）
            if self._observation_subset == "heated":
                heated = ensemble._emitter_UA > 0.0
                if np.any(heated):
                    t = float(np.average(
                        ensemble._T_indoor[heated],
                        weights=ensemble._floor_area[heated],
                    ))
                else:
                    t = float(np.mean(ensemble._T_indoor))
            else:
                cool = ensemble._cooling_mask
                if bool(cool.sum()):
                    t = float(np.mean(ensemble._T_indoor[cool]))
                else:
                    t = float(np.mean(ensemble._T_indoor))
            zone_temps[zone_id] = t
        soc = {
            f"{_COLD_STORAGE_KEY_PREFIX}{z}": float(np.sum(ens.cold_storage_soc))
            for z, ens in self._ensembles.items()
            if float(np.sum(getattr(ens, "_cs_capacity", np.array([])))) > 0.0
        }
        self._last_zone_indoor = dict(zone_temps)
        self._last_storage_soc = dict(soc)
        # 三级递阶聚合（Phase 2）：station → zone → super-zone。zone_temps
        # 的键实际是 station_id（ensembles 按 station_id 分组）；聚合函数
        # 内部按建筑面积加权汇总至 zone / super-zone。
        station_temps, zone_temps_agg, super_zone_temps = (
            self._aggregate_indoor_temps()
        )
        return Observation(
            timestep=self._timestep,
            zone_indoor_temps=zone_temps,
            station_indoor_temps=station_temps,
            zone_indoor_temps_agg=zone_temps_agg,
            super_zone_indoor_temps=super_zone_temps,
            storage_soc=soc,
            noise_flags=NoiseFlags(),
        )

    def step(self, command: ControlCommand) -> Observation:
        """Advance the simulation by one time step.

        Performs Gauss-Seidel iteration to couple building, storage, source,
        and network models at the current timestep.  Applies sensor noise
        before returning the observation.

        Parameters
        ----------
        command : ControlCommand
            MPC control action containing source setpoints and storage
            commands for this timestep.

        Returns
        -------
        Observation
            System state observation (with sensor noise applied).
        """
        dt_h = self._dt_h
        net: NetworkDesign = self._sim_spec.network

        # ---- Read weather ---------------------------------------------------
        idx = min(self._timestep, len(self._weather.timesteps) - 1)
        T_amb_raw = float(self._weather.T_ambient[idx])
        GHI_raw = float(self._weather.GHI[idx])

        # Apply accumulated weather perturbation offsets
        T_amb = T_amb_raw + self._T_amb_offset
        GHI = GHI_raw * self._GHI_factor
        if self._timestep % 24 == 0:
            logger.info("sim step %d (T_amb=%.1f°C)", self._timestep, T_amb)

        # ---- 2026-08-10 spec：occupancy 时变内热 + DHW 小时负荷 ------------
        # 引擎无日历状态 → weekday 固定 True（第一版）；season 由室外温度
        # 判定（<_HEATING_SEASON_T_AMB_C 视为供暖季）。weather timesteps
        # 为小时粒度，idx 即仿真小时；occupancy/DHW 每引擎步求值一次
        # （Gauss-Seidel 迭代内复用同一曲线——曲线本身不依赖收敛状态；
        # BuildingEnsemble 按 (season, weekday) 惰性缓存，逐时访问只付
        # 一次列切片的代价）。
        hour = idx % 24
        season = "winter" if T_amb < _HEATING_SEASON_T_AMB_C else "summer"
        occupancy_by_zone: dict[str, np.ndarray] = {
            zid: ens.occupancy_at(hour=hour, season=season, weekday=True)
            for zid, ens in self._ensembles.items()
        }
        dhw_mw_by_zone: dict[str, float] = {
            zid: float(ens.dhw_hourly_load_mw(weekday=True)[hour])
            for zid, ens in self._ensembles.items()
        }

        # ---- Extract control commands ---------------------------------------
        source_setpoints = dict(command.source_setpoints)
        storage_commands = dict(command.storage_commands)

        # ---- Initialise Gauss-Seidel ----------------------------------------
        # Use previous step's node temperatures as initial guess
        T_supply_nodes: dict[str, float] = dict(self._last_node_temperatures)
        T_return_default = float(net.return_temp_C)
        T_supply_default = float(net.supply_temp_C)

        # If no previous state (first step), use design temperatures
        if not T_supply_nodes:
            for node_name in self._network._node_names:
                T_supply_nodes[node_name] = T_supply_default

        T_return_zones: dict[str, float] = dict.fromkeys(self._station_ids, T_return_default)

        # Track energy flows for diagnostics
        total_source_output: float = 0.0
        total_demand: float = 0.0
        total_storage_charge: float = 0.0
        total_storage_loss: float = 0.0
        total_pipe_loss: float = 0.0

        # ---- Gauss-Seidel iteration -----------------------------------------
        source_outputs: dict[str, float] = {}
        storage_soc_dict: dict[str, float] = {}
        zone_demands: dict[str, float] = {}
        source_T_supply_raw: dict[str, float] = {}
        net_result: dict[str, object] = {}

        # 物理时间语义（2026-08-05 标定）：Gauss-Seidel 迭代只做"干跑"评估
        # （commit=False，不推进状态）；收敛后（或迭代耗尽后）用收敛的供水
        # 温度统一提交一次（commit=True）——每个引擎步恰好积分 dt 的真实
        # 物理时间。旧代码每次迭代都推进 building/source/storage 状态，且
        # 迭代几乎从不提前收敛，引擎步实际积分 ~_MAX_ITER·dt（10×）——
        # 闭环 1h 调度被放大成 10h 注入，控制不可控（warm-up 自由运行 /
        # MPC 闭环均受影响）。

        def do_step(commit: bool) -> float:
            """Run one full coupling pass; return the supply-temp delta."""
            nonlocal T_supply_nodes, T_return_zones, zone_demands
            nonlocal storage_soc_dict, source_outputs, source_T_supply_raw
            nonlocal total_storage_charge, total_storage_loss, net_result

            T_supply_nodes_prev = dict(T_supply_nodes)

            # 制冷段聚合（spec §5.2）：溴化锂源按 technology 识别为冷源——
            # setpoint MW（网络侧热出力口径）× COP = 制冷出力，路由到 zone
            # 楼宇直供（不进入供热供水温度路径，见 ③④ 冷源排除）。聚合与
            # GS 迭代无关（setpoint 固定），每次迭代重算仅因实现简单。
            chiller_cooling_by_zone: dict[str, float] = {}
            for src_id, source in self._sources.items():
                if source._spec.technology != "absorption_chiller":
                    continue
                node = self._source_node.get(src_id, "")
                setpoint_mw = float(source_setpoints.get(src_id, 0.0))
                chiller_cooling_by_zone[node] = (
                    chiller_cooling_by_zone.get(node, 0.0)
                    + setpoint_mw * SimulationEngine._ABSORPTION_COP
                )
            # storage_commands 解包（带符号：+充 −放 → 正幅值两参数）：
            # "cold_storage_{zone}" → zone 净充放冷 [MW]（spec §4.4）。
            # 衔接（T9 移交）：混合 zone（有/无蓄冷楼）放冷时无蓄冷楼也获
            # 等额放冷（T9 按制冷能力楼数均分、无蓄冷楼无功率上限不钳制）
            # ——已知行为，验收方向保守；按 SOC>0 楼路由 = 扩展点。
            cold_cmd_by_zone: dict[str, float] = {}
            for key, val in storage_commands.items():
                if key.startswith(_COLD_STORAGE_KEY_PREFIX):
                    zone = key.removeprefix(_COLD_STORAGE_KEY_PREFIX)
                    cold_cmd_by_zone[zone] = float(val)

            # ① BuildingEnsemble.step（替代原 BuildingCluster.step）
            for zone_id, ensemble in self._ensembles.items():
                T_supply_zone = T_supply_nodes.get(zone_id, T_supply_default)
                q_direct = chiller_cooling_by_zone.get(zone_id, 0.0)
                net = cold_cmd_by_zone.get(zone_id, 0.0)
                result = ensemble.step(
                    T_supply=T_supply_zone,
                    T_amb=T_amb,
                    GHI=GHI,
                    dt_h=dt_h,
                    commit=commit,
                    occupancy=occupancy_by_zone[zone_id],
                    cooling_direct_mw=q_direct,
                    cooling_charge_mw=max(net, 0.0),
                    cooling_discharge_mw=max(-net, 0.0),
                )
                T_return_zones[zone_id] = float(result["T_return"])  # type: ignore[arg-type]
                zone_demands[zone_id] = float(result["Q_zone_mw"])  # type: ignore[arg-type]
                indoor_arr = cast("np.ndarray", result["T_indoor"])
                if len(indoor_arr) > 0:
                    # 观测子集按窗口选择（self._observation_subset，2026-08-16
                    # P1-1）：供热窗口 = **采暖子集均值**（T_indoor_heated_mean
                    # ——LP 供热模型同源同集；旧实现恒取制冷子集均值，混合
                    # zone 混入未采暖制冷能力建筑的自由漂移 → 供热闭环观测
                    # 过热/不可行）；制冷窗口 = 制冷能力子集均值（方案 A
                    # 2026-08-13——168h 闭环实证：10,691 栋采暖住宅 7 月不
                    # 受集中供冷 → 整体均值被拖出 [24,28] 带，舒适违例
                    # 7,958/9,072）。无对应成员的 zone 中 ensemble 已回退
                    # 整体均值——纯采暖/纯制冷 zone 观测行为不变。
                    if self._observation_subset == "heated":
                        self._last_zone_indoor[zone_id] = cast(
                            "float", result["T_indoor_heated_mean"]
                        )
                    else:
                        self._last_zone_indoor[zone_id] = cast(
                            "float", result["T_indoor_cooling_mean"]
                        )
                # 蓄冷 SOC 聚合（spec §5.2）：zone SOC = 逐栋之和 [MWh 冷]
                # ——与 composer zone_cold_storage_MWh 同口径（np.sum，LP
                # 容量上限与观测对齐）。仅 commit 推进（ensemble 的 SOC 与
                # 2R1C 状态同为 commit 语义）；无蓄冷 zone 不出现键（spec
                # §4.4 兼容：无蓄冷场景现有行为逐字节等价）。
                if commit and zone_id in self._zone_has_cold_storage:
                    storage_soc_dict[
                        f"{_COLD_STORAGE_KEY_PREFIX}{zone_id}"
                    ] = float(np.sum(ensemble.cold_storage_soc))

            # ② LayeredStorage.step
            for store_id, storage in self._storages.items():
                charge_mw = float(storage_commands.get(store_id, 0.0))
                node_id = self._storage_node.get(store_id, self._station_ids[0])
                T_supply_store = T_supply_nodes.get(node_id, T_supply_default)
                T_return_store = T_return_zones.get(node_id, T_return_default)

                s_result = storage.step(
                    charge_mw=charge_mw,
                    T_supply=T_supply_store,
                    T_return=T_return_store,
                    T_amb=T_amb,
                    dt_h=dt_h,
                    commit=commit,
                )
                storage_soc_dict[store_id] = float(s_result["SOC"])  # type: ignore[arg-type]
                if commit:
                    total_storage_charge += max(0.0, charge_mw) * dt_h
                    total_storage_loss += float(s_result["Q_loss"]) * dt_h  # type: ignore[arg-type]

            # ③ HeatSourceModel.step
            for src_id, source in self._sources.items():
                # 溴化锂冷源排除（spec §5.2）：制冷出力已在建筑段以
                # cooling_direct_mw 注入，此处跳过 → 不进 source_outputs /
                # source_T_supply_raw，④ 的 source_flows_by_node 与
                # T_supply_by_node 自然无冷源分量（与 _cooling_gate 语义一致
                # ——冷源不向供热网注入）。热源模型无供热状态需要推进。
                if source._spec.technology == "absorption_chiller":
                    continue
                setpoint_mw = float(source_setpoints.get(src_id, 0.0))
                node_id = self._source_node.get(src_id, self._station_ids[0])
                T_return_src = T_return_zones.get(node_id, T_return_default)

                src_result = source.step(
                    setpoint_mw=setpoint_mw,
                    T_amb=T_amb,
                    T_return=T_return_src,
                    dt_h=dt_h,
                    commit=commit,
                )
                source_outputs[src_id] = float(src_result["actual_output"])
                source_T_supply_raw[src_id] = float(src_result["T_supply"])

            # ④ NetworkSimulator.step
            # Aggregate source outputs per node.
            # When a source produces near-zero output, its effective supply
            # temperature is the return temperature — no heat is being added.
            source_flows_by_node: dict[str, float] = {}
            T_supply_by_node: dict[str, float] = {}
            for src_id, output_mw in source_outputs.items():
                node_id = self._source_node.get(src_id, self._station_ids[0])
                source_flows_by_node[node_id] = (
                    source_flows_by_node.get(node_id, 0.0) + output_mw
                )
                # Effective supply temperature: use T_return when output ≈ 0
                if output_mw < 0.001:
                    t_eff = T_return_zones.get(node_id, T_return_default)
                else:
                    t_eff = source_T_supply_raw.get(src_id, T_supply_default)
                if node_id not in T_supply_by_node or t_eff > T_supply_by_node[node_id]:
                    T_supply_by_node[node_id] = t_eff

            # Fill nodes with no sources.  "No thermal head" = the node's
            # actual return temperature (≈ indoor when the emitters are not
            # extracting heat), NOT the design return temperature — the
            # latter would keep the emitter path injecting in free-run
            # (2026-08-05 标定：零供热 warm-up 残余注入根因之一).
            # Zones without a pipe node (empty pipe network, e.g.
            # ``assemble_sim_spec(city, None)`` default design with no
            # pipes) are backfilled the same way — their actual return
            # temperature, never the design supply default (review: 无 pipes
            # 时 zone 回落 T_supply_default=75°C 的幻影注入复现).
            for node_name in (*self._network._node_names, *self._station_ids):
                if node_name not in source_flows_by_node:
                    source_flows_by_node[node_name] = 0.0
                if node_name not in T_supply_by_node:
                    T_supply_by_node[node_name] = T_return_zones.get(
                        node_name, T_return_default
                    )

            net_result = self._network.step(
                source_flows=source_flows_by_node,
                T_supply_sources=T_supply_by_node,
                dt_h=dt_h,
                T_return_nodes=T_return_zones,
                commit=commit,
            )
            T_supply_nodes = net_result["node_temperatures"]  # type: ignore[assignment]

            # Empty pipe network (``_empty``): the simulator returns no node
            # temperatures, yet every zone still needs a supply temperature
            # for the building step — its *actual* return temperature ("no
            # thermal head"), never the design supply default, which would
            # keep the emitter path injecting in free-run (review: 无 pipes
            # 时每 zone 回落 T_supply_default=75°C 的幻影注入复现，末 24h
            # 室内 29.2°C vs 室外 1.6°C).
            for zone_id in self._station_ids:
                if zone_id not in T_supply_nodes:
                    T_supply_nodes[zone_id] = T_return_zones.get(
                        zone_id, T_return_default
                    )

            # ---- Convergence check ------------------------------------------
            max_dt = 0.0
            for node_name in T_supply_nodes:
                t_prev = T_supply_nodes_prev.get(node_name, T_supply_nodes[node_name])
                dt_node = abs(T_supply_nodes[node_name] - t_prev)
                if dt_node > max_dt:
                    max_dt = dt_node
            return max_dt

        max_dt = 0.0
        committed = False
        for _iteration in range(self._MAX_ITER):
            max_dt = do_step(commit=False)
            if max_dt < self._CONV_TOL:
                # 收敛：以收敛的供水温度提交一次（恰好 dt）
                do_step(commit=True)
                committed = True
                break
        if not committed:
            # 迭代耗尽（未达容差）：最后一次迭代即提交
            logger.warning(
                "sim step %d: hydraulic iteration did not converge within "
                "%d iterations (max_dt=%.3f)",
                self._timestep, self._MAX_ITER, max_dt,
            )
            do_step(commit=True)

        self._last_delta_t_supply = max_dt

        # ---- Extract network results ----------------------------------------
        net_pipe_flows: dict[str, float] = net_result["pipe_flows"]  # type: ignore[assignment]
        pipe_flows_dict: dict[str, float] = {
            k: float(v) for k, v in net_pipe_flows.items()
        }

        # ---- Accumulate energy flows ----------------------------------------
        for _src_id, output_mw in source_outputs.items():
            total_source_output += output_mw * dt_h

        # 三级递阶需求聚合（Phase 2）：station → zone → super-zone。
        # station 需求 = 该 station 供热需求 + DHW（诊断口径）；zone /
        # super-zone 需求 = 下属 station 需求之和（供未来 LP 消费）。
        zone_demands_agg: dict[str, float] = {}
        super_zone_demands: dict[str, float] = {}
        for sid in self._station_ids:
            # DHW 并入该 station 总需求（2026-08-10 spec：小时 DHW 负荷，
            # weekday 固定 True 第一版）。DHW 仅诊断口径（total_demand），
            # 不参与源侧出力与 Gauss-Seidel 迭代——v1 范围裁剪
            # （spec §6.1 第一版），二期需补物理通道（回水混合/换热器）。
            station_q = (
                zone_demands.get(sid, 0.0) + dhw_mw_by_zone.get(sid, 0.0)
            ) * dt_h
            total_demand += station_q
            zid = self._station_to_zone.get(sid, sid)
            zone_demands_agg[zid] = zone_demands_agg.get(zid, 0.0) + station_q
            szid = self._zone_to_super_zone.get(zid, zid)
            super_zone_demands[szid] = (
                super_zone_demands.get(szid, 0.0) + station_q
            )

        self._last_zone_demands = zone_demands_agg
        self._last_super_zone_demands = super_zone_demands

        # Estimate pipe heat loss from pipe wall temperatures and track
        # internal energy change (pipe wall ΔE)
        pipe_energy_before = self._pipe_internal_energy_mwh()
        for p_idx in range(self._network._n_pipes):
            t_pipe = self._network._T_pipe[p_idx]
            t_ground = self._network._T_ground
            r_insul = self._network._R_insul_arr[p_idx]
            if 0 < r_insul < 1e6:
                loss_w = (t_pipe - t_ground) / r_insul
                total_pipe_loss += max(0.0, loss_w) * dt_h / 1e6  # W -> MW * h
        pipe_energy_after = self._pipe_internal_energy_mwh()
        delta_pipe_energy = pipe_energy_after - pipe_energy_before

        self._last_source_output_mw = total_source_output
        self._last_demand_mw = total_demand
        self._last_storage_charge_mw = total_storage_charge
        self._last_storage_loss_mw = total_storage_loss
        self._last_pipe_loss_mw = total_pipe_loss
        self._last_delta_pipe_energy_mwh = delta_pipe_energy

        # ---- Apply sensor noise (rng 注入，保证 random_seed 可复现) -----------
        noisy_temps: dict[str, float] = {}
        for node_name, temp in T_supply_nodes.items():
            noisy_temps[node_name] = apply_temperature_noise(
                temp, fault=False, sigma=0.3, rng=self._rng
            )

        noisy_flows: dict[str, float] = {}
        for pipe_key, flow_rate in pipe_flows_dict.items():
            noisy_val, frozen = apply_flow_noise(
                float(flow_rate),
                fault=False,
                frozen_last=self._flow_frozen.get(pipe_key),
                fs_pct=0.02,
                rng=self._rng,
            )
            noisy_flows[pipe_key] = noisy_val
            self._flow_frozen[pipe_key] = frozen

        noisy_soc: dict[str, float] = {}
        for store_id, soc in storage_soc_dict.items():
            if store_id.startswith(_COLD_STORAGE_KEY_PREFIX):
                # 蓄冷键 = MWh 冷绝对值——apply_soc_noise 的 [0,1] 钳制会
                # 截断 >1 MWh 的值（语义损坏），跳过噪声（spec §4.4）
                noisy_soc[store_id] = soc
            else:
                noisy_soc[store_id] = apply_soc_noise(
                    soc, fault=False, sigma=0.01, rng=self._rng
                )

        self._last_node_temperatures = dict(T_supply_nodes)
        self._last_pipe_flows = dict(noisy_flows)
        self._last_storage_soc = dict(noisy_soc)

        # ---- Assemble observation -------------------------------------------
        # 三级递阶聚合（Phase 2）：station → zone → super-zone（面积加权）。
        station_temps, zone_temps_agg, super_zone_temps = (
            self._aggregate_indoor_temps()
        )
        obs = Observation(
            timestep=command.timestep,
            node_temperatures=dict(noisy_temps),
            pipe_flows=dict(noisy_flows),
            storage_soc=dict(noisy_soc),
            zone_indoor_temps=dict(self._last_zone_indoor),
            station_indoor_temps=station_temps,
            zone_indoor_temps_agg=zone_temps_agg,
            super_zone_indoor_temps=super_zone_temps,
            noise_flags=NoiseFlags(),
        )

        # ---- Advance timestep -----------------------------------------------
        self._timestep += 1

        # ---- Weather perturbation (every 12 steps) --------------------------
        if self._timestep > 0 and self._timestep % self._WEATHER_PERTURB_INTERVAL == 0:
            self._apply_weather_perturbation()

        return obs

    def run_batch(
        self,
        commands: Sequence[ControlCommand],
    ) -> list[Observation]:
        """Advance the simulation across multiple timesteps.

        Pure wrapper around :meth:`step` — engine state (pipe wall
        temperatures, storage layers, building RC) persists across steps,
        which is the key to full-season continuous operation: the state
        is **never reset** between steps.

        This is the driver for the full-season pipeline (design doc §4.1
        ES-2): a pre-generated LP dispatch sequence is mapped to
        ``ControlCommand`` s and fed to the engine in one call, producing
        a 3648 h continuous trajectory.

        Parameters
        ----------
        commands : Sequence[ControlCommand]
            Ordered control-action sequence (index = LP timestep).  Length
            determines the number of steps (e.g. 3648 for a full season).

        Returns
        -------
        list[Observation]
            Observation sequence (one per input command).  Timestep indices
            are contiguous and monotonically increasing.
        """
        observations: list[Observation] = []
        for cmd in commands:
            obs = self.step(cmd)
            observations.append(obs)
        return observations

    def trajectory_arrays(
        self,
        observations: Sequence[Observation],
    ) -> dict[str, dict[str, list[float]]]:
        """Extract trajectory matrices from an Observation sequence.

        Converts a flat observation list (as returned by :meth:`run_batch`
        or the orchestration loop) into a ``{quantity: {id: [T]}}``
        structure suitable for post-processing (design doc §5.1).

        Extracted quantities (all sourced from fields available on
        :class:`~contracts.mpc.Observation`):

        * ``T_indoor`` — ``zone_indoor_temps[zone]`` [°C]
        * ``T_supply`` — ``node_temperatures[node]`` [°C]
        * ``pipe_flow`` — ``pipe_flows[pipe]`` [kg/s]
        * ``storage_soc`` — ``storage_soc[storage]`` [MWh or 0–1]

        Parameters
        ----------
        observations : Sequence[Observation]
            Observation sequence (e.g. from :meth:`run_batch`).

        Returns
        -------
        dict[str, dict[str, list[float]]]
            ``{quantity: {id: [T]}}`` trajectory matrices.
        """
        if not observations:
            return {}
        quantities: dict[str, dict[str, list[float]]] = {
            "T_indoor": defaultdict(list),
            "T_supply": defaultdict(list),
            "pipe_flow": defaultdict(list),
            "storage_soc": defaultdict(list),
        }
        for obs in observations:
            for z, v in obs.zone_indoor_temps.items():
                quantities["T_indoor"][z].append(float(v))
            for n, v in obs.node_temperatures.items():
                quantities["T_supply"][n].append(float(v))
            for p, v in obs.pipe_flows.items():
                quantities["pipe_flow"][p].append(float(v))
            for s, v in obs.storage_soc.items():
                quantities["storage_soc"][s].append(float(v))
        return quantities

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    # Cloud-state Markov transition matrix (persistent across steps).
    # States: 0 = clear, 1 = partly cloudy, 2 = overcast.
    _CLOUD_TRANSITION: np.ndarray = np.array(
        [
            [0.85, 0.12, 0.03],  # clear → clear / partly / overcast
            [0.30, 0.50, 0.20],  # partly → clear / partly / overcast
            [0.15, 0.35, 0.50],  # overcast → clear / partly / overcast
        ]
    )
    _GHI_FACTOR_BY_STATE: tuple[float, float, float] = (1.0, 0.6, 0.2)
    _T_AMB_PERTURB_SIGMA: float = 2.0  # degC, per-interval Gaussian step

    def _apply_weather_perturbation(self) -> None:
        """Apply stochastic perturbation to weather data.

        Updates the accumulated offsets that ``step()`` applies to the
        ambient temperature and global irradiance:

        * ``T_amb`` — Gaussian random walk, ``N(0, σ=2.0 °C)`` per interval,
          clipped to ±6 °C to avoid drift.
        * ``GHI`` — multiplicative factor driven by a 3-state Markov chain
          (clear / partly cloudy / overcast).
        """
        # --- Ambient temperature: Gaussian random walk with clipping ---------
        dT = self._rng.normal(0.0, self._T_AMB_PERTURB_SIGMA)
        self._T_amb_offset = float(
            np.clip(self._T_amb_offset + dT, -6.0, 6.0)
        )

        # --- GHI: Markov cloud-state transition -----------------------------
        probs = self._CLOUD_TRANSITION[self._cloud_state]
        self._cloud_state = int(self._rng.choice(3, p=probs))
        self._GHI_factor = self._GHI_FACTOR_BY_STATE[self._cloud_state]

    def _pipe_internal_energy_mwh(self) -> float:
        """Return the total internal energy stored in pipe walls [MWh].

        E = sum(C_pipe[i] * (T_pipe[i] - T_ref)) / 3.6e9,  where
        T_ref = 0 degC for convenience.
        """
        total_joules = 0.0
        for p_idx in range(self._network._n_pipes):
            total_joules += (
                self._network._C_pipe[p_idx] * self._network._T_pipe[p_idx]
            )
        return total_joules / 3.6e9  # J -> MWh
