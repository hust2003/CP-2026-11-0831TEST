"""orchestration.mpc_closed_loop — MPC ↔ 外部仿真器闭环（零 HTTP）。

职责（spec §3/§6）：滚动时域闭环——MPC 出 dispatch，ControlCommand 下发
仿真器，Observation 回喂 MPCState（替换 control/ 内部 1R1C 推进）。

评审修复（修正版，2026-08-05 实证 LP 域 = MW）：
- P0-1：ControlCommand.source_setpoints 做 zone 聚合，MW→MW **无换算**
- P0-2：indoor 观测来自 Observation（不信任损坏的 1R1C 预测）
- P0-3：MPC step LP 非 optimal（fallback）→ 显式报错，不静默
- Important-1（2026-08-05 质量评审）：每步 LP 求解（Pyomo 重建 + HiGHS）
  经 ``asyncio.to_thread`` 执行——不阻塞事件循环（orchestration 零 HTTP、
  零 starlette，仅标准库 asyncio）
- T11（2026-08-12 spec §4.4）：蓄冷接线——dispatch 净充放下发
  ``storage_commands["cold_storage_{zone}"]``（+充/−放 MW），观测键
  ``storage_soc["cold_storage_{zone}"]``（MWh 冷）收集进 soc_observed 并
  回喂 ``MPCState.cold_storage_soc``（T8 消费）。无蓄冷场景空 dict/空列表，
  现有行为逐字节等价。
- 需求反馈修正（2026-08-16）：``demand_feedback_alpha`` 非 None 时，每步用
  上一步观测 T 偏差修正本步预测窗口需求（offset-free——观测→修正→重优化，
  MPC 本为反馈控制）。None = 纯前馈，现有行为逐字节等价。
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, replace
from typing import Any, Protocol

import numpy as np

from contracts import ControlCommand, Observation, WeatherProfile
from orchestration.backends.weather import OracleForecastProvider
from orchestration.core.assemble import ClosedLoopInputs
from orchestration.core.weather import WeatherForecastProvider
from thermanexus.control.mpc import MPCState, MPCStepResult

logger = logging.getLogger(__name__)


class SimulatorBackend(Protocol):
    """仿真器 HTTP 适配器接口（api/ 实现，orchestration 只依赖协议）。"""

    async def init(
        self,
        *,
        city: str,
        scenario_id: str,
        weather_profile: WeatherProfile,
        initial_cold_storage_soc: dict[str, float] | None = None,
        pin_t_indoor_setpoint: float | None = None,
        observation_subset: str = "cooling",
    ) -> Observation: ...

    async def step(self, command: ControlCommand) -> Observation: ...


@dataclass
class ClosedLoopResult:
    """闭环结果：MPC 轨迹 + 每步物理观测。"""

    trajectory: list[MPCStepResult]            # MPC 轨迹
    indoor_observed: list[dict[str, float]]    # 每步 zone → 室内温度（2R1C 观测）
    soc_observed: list[dict[str, float]]       # 每步 storage → soc（观测）


async def run_mpc_closed_loop(
    controller: Any,  # step 接口 duck-typed（MPCController 或测试 fake）
    backend: SimulatorBackend,
    *,
    city: str,
    scenario_id: str,
    initial_state: MPCState,
    inputs: ClosedLoopInputs,  # orchestration.assemble（同包，无循环 import）
    weather_forecaster: WeatherForecastProvider | None = None,
    demand_feedback_alpha: float | None = None,
) -> ClosedLoopResult:
    """滚动时域 MPC 闭环（观测回喂替换 1R1C 推进）。

    Parameters
    ----------
    controller : MPCController
        出 dispatch 的控制器（step 接口 duck-typed）。
    backend : SimulatorBackend
        仿真器（api/ ThermasimBackend 或测试 fake）。
    city : str
        城市名（thermasim 新主路径 composer 产出）。
    scenario_id : str
        场景 id（derived 子目录名）。
    initial_state : MPCState
        初始状态（T_indoor 会被 warm-up Observation 覆盖）。
    inputs : ClosedLoopInputs
        orchestration.assemble 装配输入（同源气象、model_inputs 切片、zone/storage
        ids、封顶步数）。
    weather_forecaster : WeatherForecastProvider or None
        气象预报源（NN 模式 weather 参数来源）。None 时：inputs.weather 存在 →
        内部 OracleForecastProvider（同源同值）；否则回退旧路径
        model_inputs[t].T_ambient[:horizon]（测试 stand-in 兼容，逐字节等价）。
    demand_feedback_alpha : float or None
        需求反馈修正系数（offset-free，2026-08-16）。非 None 时每步（t>0，
        有上一步观测）用上一步观测 T 偏差修正本步预测窗口需求：
        ``corr_z = α × C_z × (T_obs_z − T_sp)``——C_z =
        ``model_input.building_C_MW_per_K_per_h``（[Z] MW/K/h，None → 跳过），
        T_sp = ``controller.config.optimization.cooling_setpoint_c``（缺失回退
        26.0）。正偏差 = 过热 → 正修正 = 加需求；钳制
        ``|corr| <= 0.5 × mean_t |demand|``（逐 zone，防负需求/过冲）。
        稳态残差 ~ r/(αC)（r = LP-sim 口径残差 MW）——α=0.5 半补偿，低热容
        zone 残差被反馈吸收。None = 纯前馈（默认，与旧版行为逐字节等价）。

    Returns
    -------
    ClosedLoopResult
        MPC 轨迹 + 每步观测。

    Raises
    ------
    RuntimeError
        任一步 MPC LP 非 optimal（fallback）——不静默（评审 P0-3）。
    """
    zone_ids = inputs.zone_ids
    storage_ids = inputs.storage_ids
    n_steps = inputs.n_steps_capped
    horizon = inputs.horizon

    # 蓄冷接线判定（spec §4.4）：ModelInput.storage_ids 含 "cold_storage"
    # 才有蓄冷下发/回喂（T2：zone 聚合数组非全 0 时 pipeline.py 追加）。
    # 注意 ClosedLoopInputs.storage_ids 来自 config.technologies.storage
    # （TES 平面列表，无 cold_storage）——须查 model_inputs 切片；切片间
    # storage_ids 不变（slice_time 透传），任一含即全部含。无蓄冷场景保持
    # 空 dict/空列表——现有行为逐字节等价。
    has_cold_storage = any(
        "cold_storage" in getattr(mi, "storage_ids", ()) for mi in inputs.model_inputs
    )

    # 初始状态：warm-up（72h）Observation 回喂真实热惯性（spec §6 决策 1）
    # 2026-08-14：蓄冷初始 SOC 注入 sim 引擎（initial_state.cold_storage_soc
    # ——投资解夏季段起点，运营稳态非冷启动）——warm_up 零控制不改 SOC，
    # warm-up 观测即初始值；缺蓄冷场景 None → 既有行为（SOC 0）。
    _init_cs_soc: dict[str, float] | None = None
    if has_cold_storage and initial_state.cold_storage_soc:
        _init_cs_soc = {
            z: float(initial_state.cold_storage_soc[i])
            for i, z in enumerate(zone_ids)
            if i < len(initial_state.cold_storage_soc)
        }
    logger.info("MPC closed loop: initializing sim backend (warm-up 72h)")
    # 初始 T 钉运营状态（2026-08-16 批次 3 实测修复）：warm_up 零控制自由
    # 运行使建筑漂到停机平衡（供热 → 室外温 ~5.9°C 带外 12K；制冷 → ~33°C），
    # C7 带从 t1 起约束 → 1h 拉回物理不可行 → step-0 LP 无解。钉回带内 =
    # 验收从舒适带内起步（handoff P1）：制冷 = cooling_setpoint_c（既有
    # 行为），供热 = 舒适带中点 0.5×(t_min+t_max)（与 planning 初值种子
    # _t_indoor_init 同口径）。
    _window = getattr(inputs, "window", "heating")
    if _window == "cooling":
        _pin_t = float(
            getattr(
                getattr(inputs.config, "optimization", None),
                "cooling_setpoint_c",
                26.0,
            )
        )
    else:
        _pin_t = 0.5 * (inputs.t_min + inputs.t_max)
    init_obs = await backend.init(
        city=city, scenario_id=scenario_id, weather_profile=inputs.weather_profile,
        initial_cold_storage_soc=_init_cs_soc,
        pin_t_indoor_setpoint=_pin_t,
        # 2026-08-16 P1-1：zone 观测子集按窗口选择——供热 = 采暖子集均值
        # （LP 供热模型同源同集；旧实现恒用制冷子集均值，混合 zone 混入
        # 未采暖制冷能力建筑的自由漂移 → 供热闭环观测过热/不可行）；制冷
        # = 制冷能力子集均值（方案 A 既有行为）。
        observation_subset="heated" if _window == "heating" else "cooling",
    )
    current = MPCState(
        T_indoor=[
            float(init_obs.zone_indoor_temps.get(z, initial_state.T_indoor[i]))
            for i, z in enumerate(zone_ids)
        ],
        soc=[
            float(init_obs.storage_soc.get(s, v))
            for s, v in zip(storage_ids, initial_state.soc, strict=True)
        ],
        T_out_recent=initial_state.T_out_recent,
        # 蓄冷初始 SOC（spec §4.4）：warm-up 观测键 cold_storage_{zone}
        # （MWh 冷），缺键 zone 默认 0.0；无蓄冷场景空列表（_step_lp 空
        # 列表 = 不 pin soc_init，LP 口径不变）
        cold_storage_soc=(
            [
                float(init_obs.storage_soc.get(f"cold_storage_{z}", 0.0))
                for z in zone_ids
            ]
            if has_cold_storage
            else []
        ),
    )

    trajectory: list[MPCStepResult] = []
    indoor_observed: list[dict[str, float]] = []
    soc_observed: list[dict[str, float]] = []
    t_loop = time.perf_counter()
    logger.info(
        "MPC closed loop: %d steps, %dh horizon (city=%s, scenario=%s)",
        n_steps, horizon, city, scenario_id,
    )
    for t in range(n_steps):
        # 气象预报来源：注入 provider → await fetch（绝对小时 = 窗口起点 + 步）；
        # 默认 None → inputs.weather 存在时 Oracle 切片（同源同值），否则旧路径
        # model_inputs[t].T_ambient[:horizon]（测试 stand-in，逐字节等价）。
        # （2026-08-12：hour-0 错位已修 c22e1d9，_step_nn 内部取 weather[0]）
        if weather_forecaster is None and inputs.weather is not None:
            weather_forecaster = OracleForecastProvider(inputs.weather)
        if weather_forecaster is not None:
            wf = await weather_forecaster.fetch(
                city=city, scenario_id=scenario_id,
                t=inputs.window_start + t, horizon=horizon,
            )
            weather_arg = list(wf.T_ambient)
        else:
            weather_arg = list(inputs.model_inputs[t].T_ambient[:horizon])
        mi = inputs.model_inputs[t]
        # 需求反馈修正（offset-free，2026-08-16）：t>0 且有上一步观测时，
        # 用上一步观测 T 偏差修正本步预测窗口需求——过冷（T_obs < T_sp）→
        # 负修正（减少制冷分派）；过热 → 正修正。全窗口修正（偏差持续假设，
        # 滚动时域每步重算）。热容数组缺省（None）→ 跳过（无动力学信息）。
        if (
            demand_feedback_alpha is not None
            and t > 0
            and indoor_observed
        ):
            c_arr = getattr(mi, "building_C_MW_per_K_per_h", None)
            if c_arr is not None:
                sp = float(
                    getattr(
                        getattr(controller.config, "optimization", None),
                        "cooling_setpoint_c",
                        26.0,
                    )
                )
                e_z = np.array(
                    [indoor_observed[t - 1].get(z, sp) - sp for z in zone_ids],
                    dtype=float,
                )
                corr = demand_feedback_alpha * np.asarray(c_arr, dtype=float) * e_z
                # 钳制：cap = 0.95 × 逐区 |demand| 均值——保留 5% 需求下限
                # （防负需求/过冲）。2026-08-16 实证：0.5 太紧——zone 2/4
                # 需求残差 > 半需求 → 修正饱和 → 每步仍过冷一点 → 单调
                # 漂移（zone 4：26→0.85°C/15 步）；0.95 允许全量修正。
                cap = 0.95 * np.abs(mi.demand).mean(axis=0)
                corr = np.clip(corr, -cap, cap)
                mi = replace(mi, demand=mi.demand + corr[None, :])
        # 评审 Important-1：LP 求解同步段 → 线程池，await 后事件循环释放
        # （与下方 await backend.step 交替，HTTP 请求不被串行阻塞）
        result = await asyncio.to_thread(
            controller.step,
            current,
            t,
            model_input=mi,
            weather=weather_arg,
        )

        # 评审 P0-3：LP 非 optimal 显式报错，不静默 fallback。
        # 注：_step_lp 内部已 raise RuntimeError（不返回非 optimal），
        # 此处检查为防御性兜底——理论上不可达，保留以防未来回退。
        if result.status != "optimal":
            raise RuntimeError(
                f"MPC step {t} LP 非 optimal（status={result.status}）——"
                "不静默 fallback；请检查容量/可行性（评审 P0-3）"
            )
        logger.info(
            "MPC closed loop step %d/%d (%.1fs elapsed)", t + 1, n_steps,
            time.perf_counter() - t_loop,
        )

        # 评审 P0-1 修正版 + P1 接线修复（2026-08-06）：
        # dispatch 键 = tech 名（model_input.source_ids），但契约
        # contracts/mpc.py 要求 source_id（site_{zone}_{tech}）——thermasim
        # engine 按 site_id 逐站匹配，旧实现每站收 0 → 闭环零供热。
        # MW→MW 无换算；dispatch[src] 为 {zone: MW}，逐站映射。
        # 蓄冷充放指令（spec §4.4）：dispatch["cold_storage"][zone] 为 MPC
        # _step_lp 输出的净充放（net = x_charge[0] − x_discharge[0]，正 =
        # 充冷，T12 定义）——与 storage_commands "+充/−放" 语义对齐（MW）。
        # 无蓄冷场景 storage_commands={}（空 dict，逐字节等价）。
        command = ControlCommand(
            timestep=t,
            source_setpoints={
                f"site_{zone}_{src}": float(
                    result.dispatch.get(src, {}).get(zone, 0.0)
                )
                for src in inputs.model_inputs[t].source_ids
                for zone in zone_ids
            },
            storage_commands=(
                {
                    f"cold_storage_{zone}": float(
                        result.dispatch.get("cold_storage", {}).get(zone, 0.0)
                    )
                    for zone in zone_ids
                }
                if has_cold_storage
                else {}
            ),
        )
        obs = await backend.step(command)

        indoor = {
            z: float(obs.zone_indoor_temps[z])
            for z in zone_ids
            if z in obs.zone_indoor_temps
        }
        indoor_observed.append(indoor)
        soc = {
            s: float(obs.storage_soc[s])
            for s in storage_ids
            if s in obs.storage_soc
        }
        # 蓄冷 SOC 观测并入收集（spec §4.4）：键 cold_storage_{zone}（MWh
        # 冷绝对值）；引擎仅对有蓄冷 zone 发射键——无蓄冷场景无键 → 零影响
        soc.update(
            {
                f"cold_storage_{z}": float(obs.storage_soc[f"cold_storage_{z}"])
                for z in zone_ids
                if f"cold_storage_{z}" in obs.storage_soc
            }
        )
        soc_observed.append(soc)
        trajectory.append(result)

        # 观测回喂 MPCState（替换 1R1C _update_building_state 推进）
        current = MPCState(
            T_indoor=[
                indoor.get(z, current.T_indoor[i])
                for i, z in enumerate(zone_ids)
            ],
            soc=[
                soc.get(s, v)
                for s, v in zip(storage_ids, current.soc, strict=True)
            ],
            T_out_recent=current.T_out_recent,
            # 蓄冷 SOC 回喂（spec §4.4）：观测缺键（无蓄冷 zone）→ 保持
            # 当前值；无蓄冷场景空列表
            cold_storage_soc=(
                [
                    float(
                        obs.storage_soc.get(
                            f"cold_storage_{z}",
                            current.cold_storage_soc[i]
                            if i < len(current.cold_storage_soc)
                            else 0.0,
                        )
                    )
                    for i, z in enumerate(zone_ids)
                ]
                if has_cold_storage
                else []
            ),
        )

    logger.info(
        "MPC closed loop done: %d steps in %.1fs", n_steps,
        time.perf_counter() - t_loop,
    )
    return ClosedLoopResult(
        trajectory=trajectory,
        indoor_observed=indoor_observed,
        soc_observed=soc_observed,
    )
