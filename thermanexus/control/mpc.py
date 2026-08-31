"""MPC 控制器 — 滚动时域闭环控制。

引用：algorithm/09 — MPC 递归可行性。
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

import numpy as np

from thermanexus.optimization.constraints._cooling_gate import (
    _COOLING_GATE_SOURCES,
)
from thermanexus.physics.building import Building1R1C, BuildingParams
from thermanexus.profiling import profiling

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from contracts import Config, ModelInput
    from thermanexus.control.forecast import LoadForecasterTFT
    from thermanexus.control.train import MPCPolicy


def _mpc_capacities(
    config: Config,
    model_input: ModelInput,
    capacities: dict[str, dict[str, float]] | None = None,
) -> dict[str, dict[str, float]]:
    """固定容量字典 {source: {zone: MW}}——投资解容量注入。

    ``capacities`` 为投资 LP 结果（``export_investment_result`` JSON 的
    ``capacities`` 字段，{source: {zone: MW}}）。

    - ``capacities`` 非空（投资解路径）：``model_input.source_ids`` 中不在
      capacities 的源 → 容量 0（未投资 = 未建成 = 不可调度）。
    - ``capacities`` 为 None（无投资解路径）→ 全源 1e9 无界（向后兼容——
      现状 API/脚本路径）。
    - ``capacities`` 里有但 zone 缺失 → 该 zone 保持 1e9（zone-id 再生
      失配场景，按现有逻辑不变）。注意：此语义允许 LP 分派"幻影容量"
      （sim 无对应 site），NN 侧投影 LP 用**原始投资解**（缺失 → 0）
      钳制——NN 不记幻影燃料（2026-08-16，project_to_feasible 容量参数）。
    """
    # 2026-08-14 修复（P0，诊断实证）：capacities 注入时未投资源（不在
    # capacities 内）钳容量 0——1e9 无界让免费源（solar_thermal 燃料价 0）
    # 满足制冷平衡、溴化锂零分派 → sim 收不到冷（16 zone 自由运行 54.7°C）。
    # 无投资解路径（capacities=None）保持 1e9 向后兼容。
    # 2026-08-16 P1-1 供热窗口：cooling_mask 缺失 = 供热窗口——溴化锂吸收
    # 式机组容量钳 0（制冷设备不可供热；sim 供热段排除冷源——LP 若把免费
    # 冷源当锅炉分派 → sim 收不到热 → 闭环零供热漂移，wuhan 48h cost=0
    # 根因之一）。制冷窗口的供热季步骤由 cooling_gate 时段门控处理。
    heating_window = getattr(model_input, "cooling_mask", None) is None
    result: dict[str, dict[str, float]] = {}
    for i in model_input.source_ids:
        if capacities is not None and i not in capacities:
            result[i] = dict.fromkeys(model_input.zone_ids, 0.0)
            continue
        result[i] = dict.fromkeys(model_input.zone_ids, 1e9)
    if capacities:
        matched = 0
        unmatched: list[str] = []
        for src, zones in capacities.items():
            if src not in result:
                unmatched.append(src)
                continue
            matched += 1
            for z, cap in zones.items():
                if z in result[src]:
                    result[src][z] = float(cap)
        if unmatched:
            # 静默全跳过 = LP 回退无界 1e9 且无任何信号——场景重生成（zone id
            # 变更）后典型失配，必须显式告警（评审 Important）
            logger.warning(
                "投资解容量源名与 ModelInput 不匹配——%d/%d 源注入，"
                "未匹配源保持 1e9: %s",
                matched, len(capacities), unmatched,
            )
    # 供热窗口冷源钳 0（注入后执行——注入循环会覆盖前面的钳 0）
    if heating_window:
        for i in _COOLING_GATE_SOURCES:
            if i in result:
                result[i] = dict.fromkeys(model_input.zone_ids, 0.0)
    return result


@dataclass
class MPCState:
    """MPC controller state vector.

    Attributes
    ----------
    T_indoor : list[float]
        Current indoor temperature per zone [deg C]. Length = n_zones.
    soc : list[float]
        Current storage state-of-charge per storage unit [MWh]. Length = n_storages.
    T_out_recent : list[float]
        Past 72h outdoor temperature [deg C]. Used as TFT input.
    cold_storage_soc : list[float]
        每 zone 蓄冷 SOC [MWh 冷]（2026-08-12 spec §4.4）。空列表 =
        无蓄冷场景——``_step_lp`` 不注入 ``soc_init``，LP 口径不变。
    """

    T_indoor: list[float]
    soc: list[float]
    T_out_recent: list[float]
    cold_storage_soc: list[float] = field(default_factory=list)


@dataclass
class MPCStepResult:
    """Single-step MPC control output.

    Attributes
    ----------
    dispatch : dict[str, dict[str, float]]
        Dispatch schedule: {source_id: {zone_id: MW}} for the first control hour.
    T_indoor_pred : list[float]
        Predicted indoor temperature after 1h [deg C]. Length = n_zones.
    soc_pred : list[float]
        Predicted SOC after 1h [MWh]. Length = n_storages.
    status : str
        LP 可行性状态："optimal"（LP 求解成功）。非 optimal 时 step() 直接
        raise RuntimeError，不会返回 fallback 状态——评审 P0-3，不静默降级。
    timing_ms : dict[str, float] or None
        Per-stage NN inference timing breakdown (keys: ``preprocess_ms``,
        ``tft_ms``, ``resmlp_ms``, ``proj_ms``). ``None`` for LP mode or
        when timing is unavailable. Always-on, low-overhead (``perf_counter``
        per step; no per-step logging). Used by ``mpc_mode_compare`` for
        NN inference time decomposition (P5 reviewer request).
    """

    dispatch: dict[str, dict[str, float]]
    T_indoor_pred: list[float]
    soc_pred: list[float]
    status: str = "optimal"
    timing_ms: dict[str, float] | None = None


def _update_building_state(
    T_indoor_before: float,
    dispatch_mw: float,
    T_outdoor: float,
    I_solar: float = 0.0,
    floor_area_m2: float = 5000.0,
    thermal_mass_kJ_per_m2K: float = 200.0,
    U_wall_W_per_m2K: float = 1.0,
    envelope_ratio: float = 2.5,
    *,
    building_C_MW_per_K_per_h: float | None = None,
    building_UA_MW_per_K: float | None = None,
    T_setpoint_C: float | None = None,
    demand_mw: float | None = None,
    cooling_mode: bool = False,
) -> float:
    """Update indoor temperature via 1R1C dynamics for a single time step.

    Two parameter paths:

    **Zone-level path** (recommended — used by MPCController). When
    ``building_C_MW_per_K_per_h`` and ``building_UA_MW_per_K`` are both
    provided, the update inverts the LP C2 thermal-balance constraint
    (``optimization/constraints/_thermal_balance.py``) exactly:

        Heating: C_z * dT_in/dt = Q_supply - demand(t,z)
                                  - UA_z * (T_in - T_setpoint_z)
        Cooling (``cooling_mode=True``): C_z * dT_in/dt =
            demand(t,z) - UA_z * (T_in - T_setpoint_z) - Q_cooling

    with forward Euler over 1 h.  All terms are [MW]; ``C_z`` is
    [MW/K/h] and ``UA_z`` [MW/K], i.e. the same per-zone parameters the
    LP layer consumes (``ModelInput.building_C_MW_per_K_per_h`` /
    ``building_UA_MW_per_K`` / ``building_T_setpoint_C``, filled by
    ``data/pipeline._compute_zone_thermal_dynamics_params``).  ``demand_mw``
    is the zone net heating demand at setpoint for this hour
    (``ModelInput.demand[0, z]`` — the 48h MPC slice's hour-0 row, i.e. the
    current control hour; both MPC drivers ``slice_time(t, t+48)`` first, so
    row 0 = clock hour t) — solar/internal gains are already
    embedded in it, so ``T_outdoor``/``I_solar`` are unused in this path.

    ``cooling_mode=True`` selects the cooling 1R1C (2026-08-13 二次修正):
    cooling power is a negative heat injection (C·ΔT = heat gain − cooling
    output — same caliber as thermasim ``building_ensemble`` rhs_indoor),
    so the UA correction and the C·dT term both have opposite signs to the
    heating form; the heating form would predict the building *cools* when
    the chiller is off on a hot day.

    **Legacy per-m2 path** (backward compatible).  When either zone
    parameter is missing, uses Building1R1C for net heat demand
    (transmission + ventilation -- solar -- internal gains), then
    forward-Euler discretisation on the thermal mass:

        C * dT_in/dt = Q_supply - Q_net_demand

    where C = thermal_mass_kJ_per_m2K [kJ/(m2*K)] per unit floor area,
    and Q_net_demand is computed by Building1R1C in kW (building total),
    then normalised to kJ/m2.  Note that ``floor_area_m2`` must reflect
    the true zone area — the default 5000 m2 inflates per-m2 supply
    roughly 100x for real zones (hundreds of thousands of m2) and drives
    indoor temperature to thousands of degrees (internal-mode 6574 C bug).

    Parameters
    ----------
    T_indoor_before : float
        Indoor temperature at start of time step [deg C].
    dispatch_mw : float
        Heat supplied during the time step [MW] (zone total).
    T_outdoor : float
        Outdoor temperature [deg C].  Only used by the legacy path.
    I_solar : float
        Solar irradiance [W/m2].  Only used by the legacy path.
    floor_area_m2 : float
        Zone floor area [m2]. Used to convert absolute MW dispatch to per-m2.
    thermal_mass_kJ_per_m2K : float
        Effective thermal capacitance per unit floor area [kJ/(m2*K)].
    U_wall_W_per_m2K : float
        Wall U-value [W/(m2*K)].
    envelope_ratio : float
        Ratio of envelope area to floor area.
    building_C_MW_per_K_per_h : float or None
        Zone thermal capacitance [MW/K/h].  Zone-level path when both
        this and ``building_UA_MW_per_K`` are provided.
    building_UA_MW_per_K : float or None
        Zone total heat-loss coefficient [MW/K].  Zone-level path when
        both this and ``building_C_MW_per_K_per_h`` are provided.
    T_setpoint_C : float or None
        Zone indoor setpoint [deg C] used by the UA correction term.
        Defaults to 20.0.
    demand_mw : float or None
        Zone net heating demand at setpoint for this hour [MW]
        (``ModelInput.demand[0, z]`` — 48h slice hour-0 row).  Required in
        the zone-level path.
    cooling_mode : bool
        ``True`` → cooling 1R1C (negative heat injection): dT =
        (demand − UA·(T_in − T_set) − dispatch) / C.  Default ``False``
        = heating form (existing behavior unchanged).

    Returns
    -------
    float
        Indoor temperature at end of time step [deg C].

    Raises
    ------
    ValueError
        If zone-level parameters are provided without ``demand_mw``.
    """
    # -- Zone-level path: invert the LP C2 thermal balance (1 h step) --------
    #   C_z * (T_next - T_in) = dispatch - demand - UA_z * (T_in - T_setpoint)
    # Units: [MW] = [MW/K/h] * [K]  ->  consistent with the LP layer
    # (optimization/constraints/_thermal_balance.py), same-source params.
    # C > 0 守卫（NaN 安全，同 forge `not (x > 0.0)` 模式：`x <= 0.0` 对
    # NaN 恒为 False，会绕过守卫进入除零/NaN 路径）。C≤0（含 NaN）→ 不进入
    # zone 级路径，回退下方 legacy per-m² 路径——典型触发：zone 无
    # building_archetypes 时 pipeline._compute_zone_thermal_dynamics_params
    # 返回 np.zeros，旧代码除零 → /mpc/run 500（评审 2026-08-05 终审）。
    # UA 无需同守卫：UA 只乘不除，UA=0 数学上无害（热损项归零，demand 项
    # 仍在；且无 archetypes 时 UA 与 C 同为 0，已由本守卫一并覆盖）。
    if (
        building_C_MW_per_K_per_h is not None
        and building_UA_MW_per_K is not None
        and building_C_MW_per_K_per_h > 0.0
    ):
        if demand_mw is None:
            raise ValueError(
                "demand_mw is required when building_C_MW_per_K_per_h and "
                "building_UA_MW_per_K are provided (zone-level path)"
            )
        t_setpoint = 20.0 if T_setpoint_C is None else T_setpoint_C
        if cooling_mode:
            # 制冷 1R1C（2026-08-13 二次修正，C2 制冷步的精确逆）：
            # C·ΔT = 得热 − 制冷出力；得热 = demand − UA·(T−T_set)（制冷
            # 需求含围护得热，设定点偏移修正符号与供热相反）。停机
            # （dispatch=0）建筑升温；供热式方向相反（dispatch 越大 T 越
            # 高）——不可用于制冷步前向推进。
            dT = (
                demand_mw
                - building_UA_MW_per_K * (T_indoor_before - t_setpoint)
                - dispatch_mw
            ) / building_C_MW_per_K_per_h
        else:
            dT = (
                dispatch_mw
                - demand_mw
                - building_UA_MW_per_K * (T_indoor_before - t_setpoint)
            ) / building_C_MW_per_K_per_h
        return T_indoor_before + dT

    # -- Legacy per-m2 path (backward compatible) -----------------------------
    dt_s = 3600.0  # 1 hour in seconds

    # Build 1R1C model — scale envelope area and volume from floor area
    # to preserve correct heat loss coefficient at zone scale.
    params = BuildingParams(
        floor_area_m2=floor_area_m2,
        envelope_area_m2=floor_area_m2 * envelope_ratio,
        volume_m3=floor_area_m2 * 3.0,
        U_wall_W_per_m2K=U_wall_W_per_m2K,
        thermal_mass_kJ_per_m2K=thermal_mass_kJ_per_m2K,
    )
    building = Building1R1C(params)

    # Q_supply: MW -> kJ, then normalise to per-m2
    Q_supply_kJ_per_m2 = dispatch_mw * 3600.0 * 1000.0 / floor_area_m2

    # Net heat demand from Building1R1C [kW total] -> kJ/m2 over dt
    net_demand_kW = building.net_heat_demand(T_outdoor, I_solar)
    Q_net_kJ_per_m2 = net_demand_kW * dt_s / floor_area_m2

    # Thermal mass: C [kJ/(m2*K)]
    C_kJ_per_m2K = thermal_mass_kJ_per_m2K

    # Forward Euler: C * deltaT = Q_supply - Q_net_demand
    delta_T = (Q_supply_kJ_per_m2 - Q_net_kJ_per_m2) / C_kJ_per_m2K

    return T_indoor_before + delta_T


class MPCController:
    """MPC rolling-horizon controller.

    Two operating modes:

    - **LP mode** (default): Rebuilds a 48h Pyomo LP at each control step
      using ``_build_base_model()`` from optimization/. Falls back to a
      rule-based equal-distribution dispatch when optimization/ is unavailable.

    - **NN mode**: TFT -> ResMLP -> Projection LP inference chain (~15ms).
      Requires pre-trained ONNX models. Falls back to LP mode if any
      model file is missing or inference fails.

    Parameters
    ----------
    config : Config
        Top-level configuration.
    mode : {'lp', 'nn'}
        Operating mode. Default ``'lp'``.
    forecast_model_path : str or None
        Path to ``load_forecast.onnx``. Required for NN mode.
    policy_model_path : str or None
        Path to ``mpc_policy.onnx``. Required for NN mode.
    capacities : dict[str, dict[str, float]] or None
        投资解固定容量 {source: {zone: MW}}——注入 48h 操作 LP
        （``_mpc_capacities`` 缺省无界 1e9，无投资解时向后兼容）。
    aggregate_occupancy : np.ndarray or None
        全季节面积加权聚合 occupancy [T]（[0,1]）。每步从该数组切片
        [t:t+72]（过去）与 [t+72:t+72+48]（未来）传入 TFT encoder/
        decoder 的 occupancy known real。None → 回退到零填充（旧行为，
        模型无法学习 occupancy 驱动的需求模式）。由闭环调用方从
        config.spatial.zones 计算传入。
    """

    def __init__(
        self,
        config: Config,
        mode: Literal["lp", "nn"] = "lp",
        forecast_model_path: str | None = None,
        policy_model_path: str | None = None,
        capacities: dict[str, dict[str, float]] | None = None,
        aggregate_occupancy: np.ndarray | None = None,
    ) -> None:
        self.config = config
        self._requested_mode = mode
        self._forecast_model_path = forecast_model_path
        self._policy_model_path = policy_model_path
        self._capacities = capacities
        # 全季节聚合 occupancy（[T]）——每步切片传入 TFT。None → 零填充。
        self._aggregate_occupancy: np.ndarray | None = (
            np.asarray(aggregate_occupancy, dtype=np.float64)
            if aggregate_occupancy is not None
            else None
        )

        # _forecast_session / _policy_session 预构建（cold start 5–50ms），在
        # _step_nn 中经 LoadForecasterTFT/MPCPolicy 复用，避免每步重建会话
        # （旧实现每步新建 → 单步 758–1664ms；复用后 <15ms）。
        self._forecast_session: object | None = None
        self._policy_session: object | None = None
        # 复用会话的 forecaster/policy 对象缓存（_lazy，首次 _step_nn 构建）
        self._forecaster: LoadForecasterTFT | None = None
        self._policy: MPCPolicy | None = None
        # 实测需求滚动窗口（长度 72 → 与 TFT encoder_cont 对齐）。每步
        # _step_nn 记录当步 dispatch 总量（C2 热平衡强制 supply ≈ demand），
        # _estimate_past_load 优先用此真实历史替代 est_load 启发式——使
        # encoder 输入分布与 demand 训练目标一致（消除域漂移导致的 ~2× 高估）。
        self._HISTORY_LEN = 72
        self._measured_load_history: list[float] = []
        # Resolve actual mode
        if mode == "nn":
            if forecast_model_path is None or policy_model_path is None:
                self.mode: Literal["lp", "nn"] = "lp"
            else:
                try:
                    import onnxruntime as ort

                    self._forecast_session = ort.InferenceSession(
                        forecast_model_path
                    )
                    self._policy_session = ort.InferenceSession(
                        policy_model_path
                    )
                    self.mode = "nn"
                except Exception:
                    self.mode = "lp"
        else:
            self.mode = "lp"

    @profiling.profile("mpc.total")
    def step(
        self,
        state: MPCState,
        t: int,
        model_input: ModelInput | None = None,
        weather: list[float] | None = None,
    ) -> MPCStepResult:
        """Execute a single MPC control step.

        Parameters
        ----------
        state : MPCState
            Current system state.
        t : int
            Current time step index (0-based).
        model_input : ModelInput or None
            48h data slice for the MPC horizon. Required for LP mode.
        weather : list[float] or None
            Forecast outdoor temperatures. Used in NN mode.

        Returns
        -------
        MPCStepResult
            Dispatch for hour t, and predicted state after 1h.
        """
        if self.mode == "nn":
            return self._step_nn(state, t, weather, model_input)
        else:
            return self._step_lp(state, t, model_input)

    def run_simulation(
        self,
        initial_state: MPCState,
        n_steps: int,
        model_inputs: list[ModelInput],
    ) -> list[MPCStepResult]:
        """Run a full closed-loop MPC simulation.

        Parameters
        ----------
        initial_state : MPCState
            State at simulation start.
        n_steps : int
            Number of control steps to simulate.
        model_inputs : list[ModelInput]
            48h ModelInput slices for each step.

        Returns
        -------
        list[MPCStepResult]
            Trajectory of step results.
        """
        trajectory: list[MPCStepResult] = []
        current_state = initial_state
        steps = min(n_steps, len(model_inputs))

        # mpc.rolling 包裹整个滚动循环；每 24 步一个 mpc.horizon.{t} 块
        # （聚合统计一个日内 / 多日窗口的 step 耗时；step 内部 mpc.total 仍独立
        # 计时——嵌套结构让 snapshot 可按 horizon 下钻到单步分解）。
        with profiling.timed("mpc.rolling"):
            for t in range(steps):
                with profiling.timed(f"mpc.horizon.{t - t % 24}"):
                    result = self.step(
                        current_state, t, model_input=model_inputs[t]
                    )
                    trajectory.append(result)
                    current_state = MPCState(
                        T_indoor=result.T_indoor_pred,
                        soc=result.soc_pred,
                        T_out_recent=current_state.T_out_recent,
                    )

        return trajectory

    @profiling.profile("mpc.step_lp")
    def _step_lp(
        self,
        state: MPCState,
        t: int,
        model_input: ModelInput | None = None,
    ) -> MPCStepResult:
        """LP mode: rebuild 48h LP model and solve.

        Tries to use ``_build_base_model()`` from optimization/.
        Falls back to a rule-based dispatch if optimization/ is not available.
        """
        if model_input is None:
            raise ValueError("model_input is required for LP mode step()")

        dispatch_dict: dict[str, dict[str, float]] = {}
        step_status = "optimal"
        try:
            from thermanexus.optimization._base_model import _build_base_model
            from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS
            from thermanexus.optimization.operation import fix_capacities
            from thermanexus.optimization.solver import extract_dispatch, solve

            # B1（2026-08-07）：C7 初始条件注入当前室内状态（state.T_indoor）
            # ——LP 预测从实测状态起步而非设定值（xian 欠热主修复；带外冷态
            # 下 LP 补热恢复，舒适带只约束 t>t0）。缺省路径（投资/运行 LP）
            # 仍用设定值。
            # T8（2026-08-12 spec §4.4）：蓄冷 SOC 回喂——每步把
            # state.cold_storage_soc 钉入 48h 操作 LP 首步（soc_init_pin
            # 等式约束，T5 挂载）。仿 t_indoor_init 的 None 语义：空列表 =
            # 无蓄冷场景，soc_init=None → 不 pin（投资/运行 LP 口径不变）。
            # 值按 zone_ids 位置对齐；长于 zone 数截断，短于 zone 数由 pin
            # 规则 .get(str(z), 0.0) 兜底。
            soc_init = None
            # 供热窗口（cooling_mask 缺失）：蓄冷容量已清零（见下）——
            # SOC pin 同步跳过（pin 3.0 > cap 0 会 infeasible；容量 0 下
            # 自由 SOC ≤ 0 恒等 0，无放冷空间）。
            if state.cold_storage_soc and getattr(
                model_input, "cooling_mask", None
            ) is not None:
                soc_init = {
                    "cold_storage": {
                        z: float(state.cold_storage_soc[i])
                        for i, z in enumerate(model_input.zone_ids)
                        if i < len(state.cold_storage_soc)
                    }
                }
            # 2026-08-16 P1-1：常规储能（水罐/蓄热池）SOC 钉初值——旧实现只
            # pin cold_storage，常规储能首步 SOC 自由（LP 从满 SOC 起步免费
            # 放热 → 供热闭环零分派：smallcity step-30 存储净放 53.7 MW 撑起
            # 全部 zone 平衡、源零出力、sim 观测持续漂移的根因之一）。观测
            # SOC 为 fraction [0,1]（sim LayeredStorage 口径）→ × 容量 MWh
            # 换算；未提供 zone 缺省 0（与 cold_storage pin 同语义）。
            if state.soc:
                _te = getattr(self.config, "techno_economic", None)
                _sp = getattr(_te, "storage_params", None)
                if soc_init is None:
                    soc_init = {}
                for i, s in enumerate(model_input.storage_ids):
                    if i >= len(state.soc):
                        break
                    cap_mwh = 100.0
                    if _sp is not None:
                        stp = _sp.get(s)
                        if stp is not None and getattr(stp, "capacity_MWh", None):
                            cap_mwh = float(stp.capacity_MWh)
                    frac = float(state.soc[i])
                    soc_init[str(s)] = dict.fromkeys(model_input.zone_ids, frac * cap_mwh)
            # 2026-08-16 P1-1 供热窗口：蓄冷惰性化——cooling_mask 缺失 =
            # 供热窗口，蓄冷（冰）是制冷资源不可供热。旧实现供热窗口蓄冷
            # 容量照常（composer zone 聚合），LP 把蓄冷当免费冷源"放冷"给
            # 供热建筑（wuhan 48h dispatch 60 MW 蓄冷 → sim 冷却建筑 →
            # 观测漂移 cost=0 根因之一）；sim 供热段仍执行 cold_storage
            # 指令（引擎不区分窗口）。容量/功率清零 → LP 充放恒 0。
            _mi = model_input
            if (
                getattr(model_input, "cooling_mask", None) is None
                and model_input.zone_cold_storage_MWh is not None
            ):
                from dataclasses import replace as _dc_replace

                import numpy as _np

                _mi = _dc_replace(
                    model_input,
                    zone_cold_storage_MWh=_np.zeros_like(
                        model_input.zone_cold_storage_MWh
                    ),
                    zone_cold_storage_power_MW=(
                        _np.zeros_like(model_input.zone_cold_storage_power_MW)
                        if model_input.zone_cold_storage_power_MW is not None
                        else None
                    ),
                )
            model = _build_base_model(
                self.config,
                _mi,
                OPERATION_CONSTRAINTS,
                t_indoor_init=list(state.T_indoor),
                soc_init=soc_init,
            )
            # Fix installed capacities：投资解 results 容量注入
            # （_mpc_capacities）；无投资解路径仍无界 1e9（向后兼容）。
            fix_capacities(
                model,
                _mpc_capacities(self.config, model_input, self._capacities),
            )
            # MPC 每步小 LP 用 simplex：IPM 下 0.502-0.566s 贴线 0.5s 指标，
            # simplex 0.484s 更快且留余量（实测 2026-08-06）。投资/运行大 LP
            # 走 solve() 默认 IPM（快 5-10 倍）——仅此调用点传 simplex。
            # 2026-08-13：54-zone 大模型每步超 5s（制冷闭环实测 step-98 超时）
            # ——超时经 config.optimization.mpc_solver_timeout_s 可调（None
            # → 5s 向后兼容）。
            _mpc_timeout = int(
                float(
                    getattr(
                        getattr(self.config, "optimization", None),
                        "mpc_solver_timeout_s",
                        None,
                    )
                    or 5.0
                )
            )
            solved = solve(
                model, "cost",
                solver_timeout_s=_mpc_timeout,
                solver_method="simplex",
            )
            if solved.status not in ("ok", "optimal"):
                # 评审 P0-3：LP 非 optimal 不静默 fallback——显式报错，
                # 让 closed_loop.py 捕获并终止闭环（不可行/超时需排查
                # 容量与约束，不等分需求兜底）。
                raise RuntimeError(
                    f"MPC _step_lp: LP 非 optimal（status={solved.status}）——"
                    "不静默 fallback；请检查容量/可行性"
                )
            dr = extract_dispatch(model)
            # Extract first-hour dispatch from solution (MPC executes only
            # the first control timestep; the 48h horizon is for feasibility).
            for src_id in model_input.source_ids:
                dispatch_dict[src_id] = {}
                for z_id in model_input.zone_ids:
                    vals = dr.dispatch.get(src_id, {}).get(z_id, None)
                    dispatch_dict[src_id][z_id] = vals[0] if vals else 0.0

            # 蓄冷净充放（spec §4.4/T12）：dispatch["cold_storage"][zone] =
            # x_charge[0] − x_discharge[0]（正 = 充冷）——closed_loop 直接
            # 下发 storage_commands["cold_storage_{zone}"]（+充 −放 语义
            # 对齐）。供热季步由 C3 时段门控（cooling_mask=0 → 充放归零
            # → net=0 自然正确）；制冷段由 LP 经济性决定充放。`.value`
            # 可为 None（未激活/未提供）——or 0.0 防御（照 solver
            # extract_dispatch 既有提取的防御模式）。
            for s_id in model_input.storage_ids:
                if s_id != "cold_storage":
                    continue
                dispatch_dict[s_id] = {}
                for z_id in model_input.zone_ids:
                    ch = (model.x_charge[model.T.first(), s_id, z_id].value or 0.0)
                    ds = (
                        model.x_discharge[model.T.first(), s_id, z_id].value
                        or 0.0
                    )
                    dispatch_dict[s_id][z_id] = ch - ds

        except ImportError:
            # 缺少 optimization/ 依赖——不可恢复，显式报错。
            raise
        except RuntimeError:
            # 上方 LP 非 optimal 的显式报错——继续传播。
            raise
        except Exception as exc:
            # 其它异常（求解器数值问题等）——显式报错，不静默 fallback。
            raise RuntimeError(
                f"MPC _step_lp: 求解异常（{type(exc).__name__}）——"
                "不静默 fallback"
            ) from exc

        # Predict next state via 1R1C update.
        # Zone-level path: reuse ModelInput.building_C/UA (the same zone
        # parameters the LP C2 constraint consumes) so the state update
        # inverts the LP's thermal balance exactly.  Fixes the internal-mode
        # 6574 C bug: the legacy per-m2 path defaulted floor_area_m2 to
        # 5000 while real zones span hundreds of thousands of m2, inflating
        # per-m2 dispatch ~100x.  Falls back to the legacy path when the
        # zone arrays are absent.
        zone_C = model_input.building_C_MW_per_K_per_h
        zone_UA = model_input.building_UA_MW_per_K
        zone_T_set = model_input.building_T_setpoint_C
        # 方案 A（2026-08-13）：制冷步（当前控制小时 cooling_mask[0]==1 且
        # 制冷数组存在）→ 前向推进用制冷能力子集参数——观测 = 制冷子集均值
        # （sim 侧 zone_indoor_temps），与 LP C2 制冷步切换同口径。供热步/
        # 无制冷数组 → 加热参数（既有行为不变）。mask[0] = slice_time 切片
        # 后 row 0（当前时钟小时，与 demand[0]/dispatch vals[0] 同索引口径）。
        # 2026-08-13 二次修正：制冷步还传 cooling_mode=True（制冷 1R1C 是
        # C2 制冷式的精确逆——供热式方向相反，预测停机降温）。
        cooling_step = (
            model_input.cooling_mask is not None
            and len(model_input.cooling_mask) > 0
            and model_input.cooling_mask[0] == 1
            and model_input.building_C_cooling_MW_per_K_per_h is not None
            and model_input.building_UA_cooling_MW_per_K is not None
        )
        if cooling_step:
            zone_C = model_input.building_C_cooling_MW_per_K_per_h
            zone_UA = model_input.building_UA_cooling_MW_per_K
            zone_T_set = model_input.building_T_setpoint_cooling_C
        T_indoor_pred = []
        for z_idx, T_in in enumerate(state.T_indoor):
            # 气象/需求行 = 切片 row 0（horizon hour-0 = 当前时钟小时）：调用方
            # 先 slice_time(t, t+48) 再循环 t=0..47，state 推进与 hour-0 dispatch
            # （vals[0]）配对——与 NN 模式 demand[0] 口径一致（评审 CONFIRMED
            # 2026-08-05：旧 t % n 在 t≥1 时错位，t=1 用 hour-2 数据配 hour-1
            # dispatch，t 越大漂移越多）。
            T_out = model_input.T_ambient[0]
            I_sol = model_input.solar_irradiance[0]
            total_dispatch = sum(
                dispatch_dict.get(src, {}).get(
                    model_input.zone_ids[z_idx], 0.0
                )
                for src in model_input.source_ids
            )
            if zone_C is not None and zone_UA is not None:
                c_arg = float(zone_C[z_idx])
                ua_arg = float(zone_UA[z_idx])
                t_set_arg = (
                    float(zone_T_set[z_idx])
                    if zone_T_set is not None
                    else None
                )
                demand_arg = float(model_input.demand[0, z_idx])
            else:
                c_arg = None
                ua_arg = None
                t_set_arg = None
                demand_arg = None
            T_next = _update_building_state(
                T_indoor_before=T_in,
                dispatch_mw=total_dispatch,
                T_outdoor=float(T_out),
                I_solar=float(I_sol),
                building_C_MW_per_K_per_h=c_arg,
                building_UA_MW_per_K=ua_arg,
                T_setpoint_C=t_set_arg,
                demand_mw=demand_arg,
                cooling_mode=cooling_step,
            )
            T_indoor_pred.append(T_next)

        # Predict SOC (simplified: maintain current SOC)
        soc_pred = list(state.soc)

        return MPCStepResult(
            dispatch=dispatch_dict,
            T_indoor_pred=T_indoor_pred,
            soc_pred=soc_pred,
            status=step_status,
        )

    @profiling.profile("mpc.step_nn")
    def _step_nn(
        self,
        state: MPCState,
        t: int,
        weather: list[float] | None = None,
        model_input: ModelInput | None = None,
    ) -> MPCStepResult:
        """NN mode: TFT -> ResMLP -> Projection LP.

        Inference chain (every 1h control cycle, server-side):
          1. TFT: past 72h -> 48h demand forecast (P10/P50/P90)
          2. ResMLP: state + forecast -> 1h dispatch
          3. Projection LP: enforce thermal balance, SOC bounds, comfort

        Falls back to LP mode if any NN component fails.
        """
        if self._forecast_model_path is None or self._policy_model_path is None:
            # mode == "nn" 必须提供双模型路径（见 __init__）——缺路径是
            # 调用方错误，显式报错而非静默回退 LP（实验对比会掩盖 NN 不可用）。
            raise RuntimeError(
                "MPC _step_nn: 缺 ONNX 模型路径（forecast/policy）——"
                "NN 模式不可用"
            )
        try:
            from thermanexus.control.forecast import LoadForecasterTFT
            from thermanexus.control.projection import project_to_feasible
            from thermanexus.control.train import MPCPolicy

            # Per-stage timing (always-on, low-overhead perf_counter — no
            # per-step logging). Accumulated into the returned
            # ``MPCStepResult.timing_ms`` for experiment reporting
            # (P5 reviewer request: NN inference time decomposition).
            timing: dict[str, float] = {}

            # Preprocessing: build past-load estimate + feature vectors
            # (sin/cos encoding, hour/weekday/holiday assembly).
            t_preprocess = time.perf_counter()
            # 复用 __init__ 预构建的 ONNX 会话（避免每步 cold start 5–50ms）：
            # 首次调用时惰性构建 forecaster/policy 对象并缓存，后续步复用。
            if self._forecaster is None:
                self._forecaster = LoadForecasterTFT(
                    self._forecast_model_path, session=self._forecast_session
                )
            forecaster = self._forecaster
            past_load = self._estimate_past_load(state, t)
            past_temp = state.T_out_recent

            features = {
                "hour": np.array([(t + h) % 24 for h in range(72)]),
                "weekday": np.zeros(72, dtype=np.int64),
                "holiday": np.zeros(72, dtype=np.int64),
            }

            # 聚合 occupancy 切片（[t:t+72] 过去，[t+72:t+72+48] 未来）。
            # occupancy 是确定性函数（建筑组合 + 小时），decoder 训练即见
            # 未来真值。越界步（t+72 > T）填充 1.0（中性值）——通常不触发，
            # 全季节闭环 t <= T - horizon。
            past_occ = self._slice_occupancy(t, 72, len(past_load))
            future_occ = self._slice_occupancy(t + 72, 48, len(past_load))

            timing["preprocess_ms"] = (time.perf_counter() - t_preprocess) * 1000.0

            # Step 1: TFT forecast (encoder_cont[1,72,8] → output[1,48,3])。
            # occupancy 是需求的主要驱动因子（内热项 × occupancy）——模型
            # 当前看不到 → 退化为常数预测（虚拟场景 ~2× 高估）。
            t_tft = time.perf_counter()
            _forecast = forecaster.predict(
                np.array(past_load, dtype=np.float32),
                np.array(past_temp, dtype=np.float32),
                features,
                # spec §6.2：decoder 填未来气温预报（weather = 预报/切片列表）；
                # None → 填零（旧行为）。长度与 forecast_horizon 不符时 predict
                # 内部 np.stack 报错 → 下方 except → LP 回退（不静默降级新语义）。
                future_temp=(
                    np.array(weather, dtype=np.float32) if weather else None
                ),
                past_occupancy=past_occ,
                future_occupancy=future_occ,
            )
            timing["tft_ms"] = (time.perf_counter() - t_tft) * 1000.0

            # Step 2: ResMLP dispatch (input[1,80] → output[1,35]).
            t_resmlp = time.perf_counter()
            if self._policy is None:
                self._policy = MPCPolicy(
                    self._policy_model_path, session=self._policy_session
                )
            policy = self._policy
            nn_state = {
                "T_indoor": state.T_indoor,
                "soc": state.soc,
                "T_out_recent": state.T_out_recent,
            }
            dispatch_raw = policy.predict(nn_state)
            timing["resmlp_ms"] = (time.perf_counter() - t_resmlp) * 1000.0

            # Step 3: Projection LP (~200 var, <5ms).
            t_proj = time.perf_counter()
            if model_input is not None:
                # 2026-08-16：投影容量 = 投资解容量（**原始** dict，
                # 缺 (source, zone) → 0——投影只允许分派到已建成 site）。
                # 不用 ``_mpc_capacities``：其 zone 缺失回退 1e9 是 LP
                # 模型兼容语义，投影层沿用会让未投资 zone 保持无界 →
                # NN 策略把煤电分派到不存在 site（sim 收不到、成本口径
                # 记幻影燃料，cost_diff 数百 %）。
                dispatch_proj = project_to_feasible(
                    dispatch_raw,
                    state,
                    self.config,
                    model_input,
                    capacities=self._capacities,
                )
            else:
                dispatch_proj = dispatch_raw
            timing["proj_ms"] = (time.perf_counter() - t_proj) * 1000.0

            # Predict next state — zone-level C/UA path (same caliber as the
            # LP C2 balance) when ModelInput zone params are available;
            # legacy per-m2 path otherwise.
            zone_C = (
                model_input.building_C_MW_per_K_per_h
                if model_input is not None
                else None
            )
            zone_UA = (
                model_input.building_UA_MW_per_K
                if model_input is not None
                else None
            )
            zone_T_set = (
                model_input.building_T_setpoint_C
                if model_input is not None
                else None
            )
            # 方案 A + 二次修正（2026-08-13）：NN 分支制冷步与 _step_lp 同
            # 口径——mask[0]==1 且制冷数组存在 → 制冷参数 + cooling_mode
            # （制冷 1R1C 镜像；供热式方向相反，不可用于制冷步前向推进）。
            nn_cooling = False
            mi_cool = model_input  # mypy 收窄别名（_step_lp 靠参数必选收窄）
            if (
                mi_cool is not None
                and mi_cool.cooling_mask is not None
                and len(mi_cool.cooling_mask) > 0
                and mi_cool.cooling_mask[0] == 1
                and mi_cool.building_C_cooling_MW_per_K_per_h is not None
                and mi_cool.building_UA_cooling_MW_per_K is not None
            ):
                zone_C = mi_cool.building_C_cooling_MW_per_K_per_h
                zone_UA = mi_cool.building_UA_cooling_MW_per_K
                zone_T_set = mi_cool.building_T_setpoint_cooling_C
                nn_cooling = True
            T_indoor_pred = []
            n_zones = (
                len(model_input.zone_ids)
                if model_input is not None
                else len(state.T_indoor)
            )
            for z_idx in range(n_zones):
                # 当前控制小时 = 预报/切片起点 weather[0]（closed_loop 传
                # model_inputs[t].T_ambient[:horizon]，起点已是 t；旧
                # `weather[t % len]` t≥1 错位——2026-08-11 修复，评审注释见
                # closed_loop.py:118-123）。
                T_out = (
                    weather[0]
                    if weather
                    else state.T_out_recent[-1]
                )
                zone_id = (
                    model_input.zone_ids[z_idx]
                    if model_input is not None
                    else str(z_idx)
                )
                total_dispatch = sum(
                    dispatch_proj.get(src, {}).get(zone_id, 0.0)
                    for src in dispatch_proj
                )
                # solar_irradiance 1D [T]（weather.GHI[:T]）——与 LP 分支同为
                # `[0]` 当前小时索引（2026-08-11 修复：旧 `[0, z_idx]` 2D 索引
                # IndexError → except 吞掉 → 静默回退 LP，评审注释见原
                # TODO 2026-08-05）。
                I_sol = (
                    float(model_input.solar_irradiance[0])
                    if model_input is not None
                    else 0.0
                )
                if (
                    model_input is not None
                    and zone_C is not None
                    and zone_UA is not None
                ):
                    c_arg = float(zone_C[z_idx])
                    ua_arg = float(zone_UA[z_idx])
                    t_set_arg = (
                        float(zone_T_set[z_idx])
                        if zone_T_set is not None
                        else None
                    )
                    demand_arg = float(model_input.demand[0, z_idx])
                else:
                    c_arg = None
                    ua_arg = None
                    t_set_arg = None
                    demand_arg = None
                T_next = _update_building_state(
                    T_indoor_before=state.T_indoor[z_idx],
                    dispatch_mw=total_dispatch,
                    T_outdoor=float(T_out),
                    I_solar=I_sol,
                    building_C_MW_per_K_per_h=c_arg,
                    building_UA_MW_per_K=ua_arg,
                    T_setpoint_C=t_set_arg,
                    demand_mw=demand_arg,
                    cooling_mode=nn_cooling,
                )
                T_indoor_pred.append(T_next)

            if len(T_indoor_pred) == 0:
                T_indoor_pred = list(state.T_indoor)

            soc_pred = list(state.soc)

            # 记录当步 dispatch 总量 → 实测需求滚动窗口（供
            # _estimate_past_load 在下步作为 encoder真实历史输入）。
            self._record_measured_load(dispatch_proj)

            return MPCStepResult(
                dispatch=dispatch_proj,
                T_indoor_pred=T_indoor_pred,
                soc_pred=soc_pred,
                timing_ms=timing,
            )

        except RuntimeError:
            # 上方显式报错（LP 非最优/缺路径）——继续传播。
            raise
        except Exception as exc:
            # NN 推理/投影失败——显式报错，不静默回退 LP（实验对比
            # 会掩盖 NN 失败，生产环境应显式降级而非静默）。
            raise RuntimeError(
                f"MPC _step_nn: NN 推理异常（{type(exc).__name__}）——"
                "不静默回退 LP"
            ) from exc

    def _slice_occupancy(
        self, start: int, length: int, window_hint: int
    ) -> np.ndarray | None:
        """Slice the aggregate-occupancy array for one TFT input window.

        Returns an array of shape ``(length,)`` drawn from
        ``self._aggregate_occupancy[start:start+length]``.  When the
        controller was constructed without occupancy (``None``), or the
        window runs past the end of the season, the out-of-bounds region
        is padded with ``1.0`` (neutral — same as the unmodulated
        baseline the fallback path assumes).

        Parameters
        ----------
        start : int
            Start index into the full-season occupancy array.
        length : int
            Required window length (72 for encoder, 48 for decoder).
        window_hint : int
            Length of the sibling window (used only as a reference to keep
            the encoder/decoder padding aligned — not used for slicing).
        """
        del window_hint  # unused — kept for signature symmetry with callers
        if self._aggregate_occupancy is None:
            return None
        occ = self._aggregate_occupancy
        T = len(occ)
        if start >= T:
            return np.ones(length, dtype=np.float32)
        end = start + length
        if end <= T:
            return occ[start:end].astype(np.float32)
        # Straddles the season tail — fill available + pad neutral.
        out = np.ones(length, dtype=np.float32)
        out[: T - start] = occ[start:T]
        return out

    def _estimate_past_load(self, state: MPCState, t: int) -> list[float]:
        """Return past 72h load series for TFT encoder input.

        Priority order:
        1. Measured dispatch history (``_measured_load_history``) — real
           zone-sum demand proxy collected from prior steps (C2 thermal
           balance forces supply ≈ demand).  Distribution matches the
           ``demand``-trained TFT target → eliminates the ~2× over-estimate
           that the est_load heuristic produces on virtual scenarios.
        2. est_load heuristic (fallback when history is still filling the
           72-step window — first ``_HISTORY_LEN`` steps of a run, or when
           the controller runs without measured feedback).
        """
        history = self._measured_load_history
        if len(history) >= self._HISTORY_LEN:
            return list(history[-self._HISTORY_LEN:])

        # History still filling — pad the leading gap with est_load heuristic
        # so the encoder always receives a full 72-step window.
        T_in_avg = sum(state.T_indoor) / max(len(state.T_indoor), 1)
        est_load = [
            max(T_in_avg - T_out, 0.0) * 10.0
            for T_out in state.T_out_recent
        ]
        if not history:
            return est_load
        pad = self._HISTORY_LEN - len(history)
        return est_load[:pad] + list(history)

    def _record_measured_load(self, dispatch: dict[str, dict[str, float]]) -> None:
        """Append this step's total dispatched load to the rolling history.

        Called after each NN step.  The sum over (source, zone) is the
        zone-sum heat supplied, which C2 thermal balance forces to equal the
        actual demand — a demand-trained TFT's encoder expects this scale.
        """
        total = sum(
            float(zone_mw)
            for zone_dict in dispatch.values()
            for zone_mw in zone_dict.values()
        )
        self._measured_load_history.append(total)
        # Keep the buffer bounded (defensive; a single run rarely exceeds
        # a few thousand steps, but bounded memory is a cheap safety net).
        if len(self._measured_load_history) > 2 * self._HISTORY_LEN:
            self._measured_load_history = self._measured_load_history[
                -self._HISTORY_LEN:
            ]

