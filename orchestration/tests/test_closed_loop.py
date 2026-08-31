"""orchestration.mpc_closed_loop — 闭环循环测试（fake backend，零 HTTP）。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import numpy as np
import pytest

from contracts import ControlCommand, ModelInput, Observation, WeatherProfile
from orchestration.core.closed_loop import run_mpc_closed_loop
from thermanexus.control.mpc import MPCState, MPCStepResult


class FakeBackend:
    """内存仿真器：warm-up 返回给定观测，step 按命令返回观测。"""

    def __init__(
        self,
        init_obs: Observation,
        *,
        step_storage_soc: dict[str, float] | None = None,
        step_indoor_temps: dict[str, float] | None = None,
    ) -> None:
        self._init_obs = init_obs
        # 每步回放的 storage 观测（评审 I1：自增步号逐项递减 0.1）；None →
        # 默认 tes_0 回放（既有用例行为不变）
        self._step_storage_soc = (
            {"tes_0": 0.7} if step_storage_soc is None else step_storage_soc
        )
        # 每步回放的 indoor 观测（需求反馈测试：固定过冷/过热序列）；
        # None → 默认 20+ti/19+ti 递增（既有用例行为不变）
        self._step_indoor_temps = step_indoor_temps
        self.commands: list[ControlCommand] = []
        self.init_calls: list[tuple[str, str]] = []
        self._step_index = 0

    async def init(self, *, city: str, scenario_id: str,
                   weather_profile: WeatherProfile,
                   initial_cold_storage_soc: dict[str, float] | None = None,
                   pin_t_indoor_setpoint: float | None = None,
                   observation_subset: str = "cooling") -> Observation:
        self.init_calls.append((city, scenario_id))
        self._init_cs_soc = initial_cold_storage_soc
        self._pin_t = pin_t_indoor_setpoint
        self._observation_subset = observation_subset
        return self._init_obs

    async def step(self, command: ControlCommand) -> Observation:
        self.commands.append(command)
        ti = self._step_index
        self._step_index += 1
        zone_temps = (
            self._step_indoor_temps
            if self._step_indoor_temps is not None
            else {"0": 20.0 + ti, "1": 19.0 + ti}
        )
        return Observation(
            timestep=command.timestep,
            zone_indoor_temps=zone_temps,
            # 评审 I1：storage 观测用自增后的 _step_index（步 0→0.6、步 1→0.5）
            storage_soc={
                k: v - 0.1 * self._step_index for k, v in self._step_storage_soc.items()
            },
        )


def _inputs(model_inputs=None, n_capped=2):
    """ClosedLoopInputs stand-in（闭环只消费这些字段）。"""
    horizon = 48
    if model_inputs is None:
        model_inputs = [
            SimpleNamespace(
                source_ids=["coal_chp"],
                zone_ids=["0", "1"],
                T_ambient=[0.0] * horizon,
                solar_irradiance=[0.0] * horizon,
                demand=[[1000.0, 800.0]] * horizon,
            )
            for _ in range(n_capped)
        ]
    return SimpleNamespace(
        config=None,
        model_inputs=model_inputs,
        zone_ids=["0", "1"],
        storage_ids=[],
        weather_profile=None,
        n_steps_capped=n_capped,
        horizon=horizon,
        t_min=18.0,
        t_max=22.0,
        weather=None,
        window_start=0,
    )


def _controller(dispatch_mw: float = 1000.0, status: str = "optimal"):
    class _Controller:
        def __init__(self) -> None:
            # 评审 I1：记录每步收到的 MPCState，验证观测回喂
            self.states: list[MPCState] = []

        def step(self, state, t, model_input=None, weather=None):
            self.states.append(state)
            return MPCStepResult(
                dispatch={"coal_chp": {"0": dispatch_mw, "1": 0.0}},
                T_indoor_pred=[999.0, 999.0],   # 不应出现在结果里（P0-2）
                soc_pred=[0.0],
                status=status,
            )

    return _Controller()


def _inputs_with_storage(n_capped=2):
    """storage 非空 inputs（评审 I1）：zone 1 个 + tes_0 一个。"""
    horizon = 48
    model_inputs = [
        SimpleNamespace(
            source_ids=["coal_chp"],
            zone_ids=["0"],
            T_ambient=[0.0] * horizon,
            solar_irradiance=[0.0] * horizon,
            demand=[[1000.0]] * horizon,
        )
        for _ in range(n_capped)
    ]
    return SimpleNamespace(
        config=None,
        model_inputs=model_inputs,
        zone_ids=["0"],
        storage_ids=["tes_0"],
        weather_profile=None,
        n_steps_capped=n_capped,
        horizon=horizon,
        t_min=18.0,
        t_max=22.0,
        weather=None,
        window_start=0,
    )


def test_closed_loop_sends_per_site_setpoints():
    """ControlCommand.source_setpoints 用 site_id 键（site_{zone}_{tech}，P1 接线修复）。

    契约 contracts/mpc.py source_setpoints = "source_id → setpoint"；
    thermasim engine 按 site_id（site_{zone}_{tech}）逐站匹配——
    旧实现用 tech 名做 key，engine 每站收 0 → 闭环实际零供热。
    """
    backend = FakeBackend(Observation(timestep=0, zone_indoor_temps={"0": 20.0, "1": 19.0}))
    asyncio.run(
        run_mpc_closed_loop(
            _controller(dispatch_mw=1000.0),
            backend,
            city="西安",
            scenario_id="xian-001",
            initial_state=MPCState(
                T_indoor=[20.0, 20.0], soc=[], T_out_recent=[0.0] * 72
            ),
            inputs=_inputs(),
        )
    )
    assert len(backend.commands) == 2
    # dispatch zone0=1000 + zone1=0 → 逐站下发（MW→MW 无换算；2026-08-05 实证 LP 域 MW）
    assert backend.commands[0].source_setpoints == {
        "site_0_coal_chp": 1000.0,
        "site_1_coal_chp": 0.0,
    }
    assert backend.init_calls == [("西安", "xian-001")]


def test_closed_loop_uses_observations_not_1r1c_prediction():
    """indoor_observed 来自观测；T_indoor_pred=999 必须被忽略（评审 P0-2）。"""
    backend = FakeBackend(Observation(timestep=0, zone_indoor_temps={"0": 20.0, "1": 19.0}))
    result = asyncio.run(
        run_mpc_closed_loop(
            _controller(),
            backend,
            city="西安",
            scenario_id="xian-001",
            initial_state=MPCState(
                T_indoor=[20.0, 20.0], soc=[], T_out_recent=[0.0] * 72
            ),
            inputs=_inputs(),
        )
    )
    assert result.indoor_observed[0] == {"0": 20.0, "1": 19.0}
    assert result.indoor_observed[1] == {"0": 21.0, "1": 20.0}
    # 初始状态来自 warm-up Observation
    assert result.indoor_observed[0]["0"] == 20.0


def test_closed_loop_raises_on_fallback_status():
    """LP 非 optimal（fallback）→ 显式报错，不静默（评审 P0-3）。"""
    backend = FakeBackend(Observation(timestep=0, zone_indoor_temps={"0": 20.0, "1": 19.0}))
    with pytest.raises(RuntimeError, match="非 optimal"):
        asyncio.run(
            run_mpc_closed_loop(
                _controller(status="fallback"),
                backend,
                city="西安",
                scenario_id="xian-001",
                initial_state=MPCState(
                    T_indoor=[20.0, 20.0], soc=[], T_out_recent=[0.0] * 72
                ),
                inputs=_inputs(),
            )
        )


def test_closed_loop_caps_steps_to_model_inputs():
    """n_steps_capped 封顶：model_inputs 1 个 → 只跑 1 步（评审 P1-4）。"""
    backend = FakeBackend(Observation(timestep=0, zone_indoor_temps={"0": 20.0, "1": 19.0}))
    result = asyncio.run(
        run_mpc_closed_loop(
            _controller(),
            backend,
            city="西安",
            scenario_id="xian-001",
            initial_state=MPCState(
                T_indoor=[20.0, 20.0], soc=[], T_out_recent=[0.0] * 72
            ),
            inputs=_inputs(n_capped=1),
        )
    )
    assert len(backend.commands) == 1
    assert len(result.trajectory) == 1


def test_closed_loop_storage_feedback():
    """storage 非空：soc_observed 来自观测、回喂状态含观测 soc（评审 I1）。"""
    backend = FakeBackend(
        Observation(timestep=0, zone_indoor_temps={"0": 20.0}, storage_soc={"tes_0": 0.7})
    )
    controller = _controller()
    result = asyncio.run(
        run_mpc_closed_loop(
            controller,
            backend,
            city="西安",
            scenario_id="xian-001",
            initial_state=MPCState(T_indoor=[20.0], soc=[0.5], T_out_recent=[0.0] * 72),
            inputs=_inputs_with_storage(),
        )
    )
    # FakeBackend.step：0.7 - 0.1*自增后索引 → 步 0→0.6、步 1→0.5（approx：浮点表示）
    assert result.soc_observed == [pytest.approx({"tes_0": 0.6}), pytest.approx({"tes_0": 0.5})]
    # init 观测 soc=0.7 覆盖 initial 0.5 → 步 0 状态 soc=0.7
    assert controller.states[0].soc == pytest.approx([0.7])
    # 观测回喂：步 1 状态 soc=0.6（来自上步观测，非 1R1C 预测）
    assert controller.states[1].soc == pytest.approx([0.6])


def test_closed_loop_init_observation_missing_zone_falls_back():
    """warm-up 观测缺 zone → 保持 initial_state.T_indoor（评审 I1 fallback）。"""
    backend = FakeBackend(
        Observation(timestep=0, zone_indoor_temps={"0": 20.0})  # 缺 "1"
    )
    controller = _controller()
    result = asyncio.run(
        run_mpc_closed_loop(
            controller,
            backend,
            city="西安",
            scenario_id="xian-001",
            initial_state=MPCState(
                T_indoor=[20.0, 19.0], soc=[], T_out_recent=[0.0] * 72
            ),
            inputs=_inputs(),
        )
    )
    # 回喂起始 T_indoor[1] 保持 initial_state 的 19.0（观测缺 "1" → fallback）
    assert controller.states[0].T_indoor == [20.0, 19.0]
    # 循环内 step 观测恒含 "1"（FakeBackend 恒返回两 zone）
    assert result.indoor_observed[0]["1"] == 19.0


def _inputs_with_cold_storage(n_capped=2):
    """蓄冷 inputs（spec §4.4）：zone "z1" + model_inputs.storage_ids 含 cold_storage。

    仿真实装配：ClosedLoopInputs.storage_ids 来自 config.technologies.storage
    （TES 平面列表，无 cold_storage）；"cold_storage" 由 pipeline.py 追加进
    ModelInput.storage_ids（zone 聚合数组非全 0 时，T2）——闭环须查
    model_inputs 切片判定蓄冷接线。
    """
    horizon = 48
    model_inputs = [
        SimpleNamespace(
            source_ids=["absorption_chiller"],
            zone_ids=["z1"],
            storage_ids=["cold_storage"],
            T_ambient=[0.0] * horizon,
            solar_irradiance=[0.0] * horizon,
            demand=[[1000.0]] * horizon,
        )
        for _ in range(n_capped)
    ]
    return SimpleNamespace(
        config=None,
        model_inputs=model_inputs,
        zone_ids=["z1"],
        storage_ids=[],
        weather_profile=None,
        n_steps_capped=n_capped,
        horizon=horizon,
        t_min=18.0,
        t_max=22.0,
        weather=None,
        window_start=0,
    )


def _controller_with_cold_storage(net_mw: float = 2.5):
    """同 _controller，但 dispatch 带 cold_storage 净充放（T12 输出形态）。

    dispatch["cold_storage"][zone] = 净充放（net = x_charge[0] −
    x_discharge[0]，正 = 充冷）——storage_commands "+充/−放" 语义对齐。
    """

    class _Controller:
        def __init__(self) -> None:
            self.states: list[MPCState] = []

        def step(self, state, t, model_input=None, weather=None):
            self.states.append(state)
            return MPCStepResult(
                dispatch={
                    "absorption_chiller": {"z1": 30.0},
                    "cold_storage": {"z1": net_mw},
                },
                T_indoor_pred=[26.0],
                soc_pred=[],
                status="optimal",
            )

    return _Controller()


def test_closed_loop_cold_storage_wiring():
    """蓄冷下发 + SOC 回喂（spec §4.4）。

    storage_commands 下发 dispatch["cold_storage"][zone] 净充放；观测键
    cold_storage_{zone}（MWh 冷）进 soc_observed 并回喂
    MPCState.cold_storage_soc（T8 消费）。
    """
    backend = FakeBackend(
        Observation(
            timestep=0,
            zone_indoor_temps={"z1": 26.0},
            storage_soc={"cold_storage_z1": 8.0},
        ),
        step_storage_soc={"cold_storage_z1": 9.0},
    )
    controller = _controller_with_cold_storage(net_mw=2.5)
    result = asyncio.run(
        run_mpc_closed_loop(
            controller,
            backend,
            city="wuhan",
            scenario_id="wuhan-001",
            initial_state=MPCState(
                T_indoor=[26.0], soc=[], cold_storage_soc=[0.0],
                T_out_recent=[0.0] * 72,
            ),
            inputs=_inputs_with_cold_storage(),
        )
    )
    # storage_commands 下发：dispatch["cold_storage"]["z1"] 净充放（+充/−放）
    assert backend.commands[0].storage_commands == {"cold_storage_z1": 2.5}
    # 观测键进 soc_observed（MWh 冷绝对值）：步 0 → 9.0 - 0.1 = 8.9
    assert result.soc_observed[0]["cold_storage_z1"] == pytest.approx(8.9)
    # init 观测 8.0 覆盖 initial 0.0 → 步 0 状态 cold_storage_soc=8.0
    assert controller.states[0].cold_storage_soc == pytest.approx([8.0])
    # 观测回喂：步 1 状态 cold_storage_soc=8.9（来自上步观测，非预测）
    assert controller.states[1].cold_storage_soc == pytest.approx([8.9])


def test_closed_loop_cold_storage_absent_is_noop():
    """无蓄冷场景：storage_commands 空 dict、cold_storage_soc 空列表（spec
    §4.4 兼容——_step_lp 空列表 = 不 pin soc_init，LP 口径不变）。"""
    backend = FakeBackend(Observation(timestep=0, zone_indoor_temps={"0": 20.0}))
    controller = _controller()
    asyncio.run(
        run_mpc_closed_loop(
            controller,
            backend,
            city="西安",
            scenario_id="xian-001",
            initial_state=MPCState(
                T_indoor=[20.0, 20.0], soc=[], T_out_recent=[0.0] * 72
            ),
            inputs=_inputs(n_capped=1),
        )
    )
    assert backend.commands[0].storage_commands == {}
    assert controller.states[0].cold_storage_soc == []


class _FakeProvider:
    """注入用气象预报 fake：返回固定 T_ambient 序列。"""

    def __init__(self, temps: list[float]) -> None:
        self._temps = temps

    async def fetch(self, *, city: str, scenario_id: str, t: int, horizon: int):
        from contracts import WeatherForecast

        return WeatherForecast(horizon_start=t, TAmbient=self._temps[:horizon])


def _controller_with_weather_capture(dispatch_mw=1000.0):
    """同 _controller，但记录每步收到的 weather 参数。"""

    class _Controller:
        def __init__(self) -> None:
            self.weathers: list[list[float] | None] = []

        def step(self, state, t, model_input=None, weather=None):
            self.weathers.append(weather)
            return MPCStepResult(
                dispatch={"coal_chp": {"0": dispatch_mw, "1": 0.0}},
                T_indoor_pred=[999.0, 999.0],
                soc_pred=[0.0],
                status="optimal",
            )

    return _Controller()


def test_closed_loop_uses_injected_weather_forecaster():
    """注入 FakeProvider 时 NN 模式 weather = provider 返回值（async await 先行）。"""
    backend = FakeBackend(
        Observation(timestep=0, zone_indoor_temps={"0": 20.0, "1": 19.0}, storage_soc={})
    )
    controller = _controller_with_weather_capture()
    provider = _FakeProvider([-3.5, -2.5, -1.5] * 48)
    inputs = _inputs(n_capped=2)
    asyncio.run(
        run_mpc_closed_loop(
            controller,
            backend,
            city="xian",
            scenario_id="xian-001",
            initial_state=MPCState(T_indoor=[20.0, 19.0], soc=[], T_out_recent=[2.0] * 72),
            inputs=inputs,
            weather_forecaster=provider,
        )
    )
    # fetch 截取 horizon=48：每步收到 [-3.5,-2.5,-1.5] 循环 16 次（48 元素）
    assert controller.weathers == [[-3.5, -2.5, -1.5] * 16] * 2


def test_closed_loop_default_oracle_when_weather_present():
    """weather_forecaster=None 且 inputs.weather 存在 → Oracle 切片（同源同值）。"""
    backend = FakeBackend(
        Observation(timestep=0, zone_indoor_temps={"0": 20.0, "1": 19.0}, storage_soc={})
    )
    controller = _controller_with_weather_capture()
    inputs = _inputs(n_capped=2)
    inputs.weather = SimpleNamespace(T_out=[float(i) for i in range(200)])
    inputs.window_start = 5
    asyncio.run(
        run_mpc_closed_loop(
            controller,
            backend,
            city="xian",
            scenario_id="xian-001",
            initial_state=MPCState(T_indoor=[20.0, 19.0], soc=[], T_out_recent=[2.0] * 72),
            inputs=inputs,
        )
    )
    # 步 t 传绝对小时 = window_start + t：weather = T_out[5:5+48]、T_out[6:6+48]
    assert controller.weathers[0] == [float(i) for i in range(5, 5 + 48)]
    assert controller.weathers[1] == [float(i) for i in range(6, 6 + 48)]


# ── 需求反馈修正（offset-free，2026-08-16）──────────────────────────

def _feedback_model_inputs(n_capped=2, *, demand_mw=1000.0, c_per_zone=10.0):
    """真实 ModelInput dataclass 实例（反馈路径需 dataclasses.replace——
    SimpleNamespace 非 dataclass，replace 会抛 TypeError）。"""
    horizon = 48
    return [
        ModelInput(
            demand=np.full((horizon, 2), demand_mw),  # [T, Z] 两 zone
            T_ambient=np.zeros(horizon),
            solar_irradiance=np.zeros(horizon),
            electricity_price=np.zeros(horizon),
            zone_ids=["0", "1"],
            source_ids=["coal_chp"],
            storage_ids=[],
            timesteps=list(range(horizon)),
            building_C_MW_per_K_per_h=np.array([c_per_zone, c_per_zone]),
        )
        for _ in range(n_capped)
    ]


def _feedback_inputs(n_capped=2, *, demand_mw=1000.0, c_per_zone=10.0):
    """同 _inputs，但 model_inputs 为真实 ModelInput（含 zone 级热容 C）。"""
    return _inputs(
        model_inputs=_feedback_model_inputs(
            n_capped, demand_mw=demand_mw, c_per_zone=c_per_zone
        ),
        n_capped=n_capped,
    )


def _controller_with_demand_capture(dispatch_mw=1000.0):
    """同 _controller，但记录每步收到的 model_input.demand（副本）+
    暴露 config.optimization.cooling_setpoint_c（反馈修正取设定点）。"""

    class _Controller:
        def __init__(self) -> None:
            self.demands: list[np.ndarray] = []
            self.config = SimpleNamespace(
                optimization=SimpleNamespace(cooling_setpoint_c=26.0)
            )

        def step(self, state, t, model_input=None, weather=None):
            self.demands.append(np.array(model_input.demand, dtype=float))
            return MPCStepResult(
                dispatch={"coal_chp": {"0": dispatch_mw, "1": 0.0}},
                T_indoor_pred=[999.0, 999.0],
                soc_pred=[0.0],
                status="optimal",
            )

    return _Controller()


def _run_feedback(
    controller,
    backend,
    inputs,
    *,
    alpha: float | None = 0.5,
) -> None:
    """反馈用例统一 runner（其余参数与既有用例一致）。"""
    asyncio.run(
        run_mpc_closed_loop(
            controller,
            backend,
            city="西安",
            scenario_id="xian-001",
            initial_state=MPCState(
                T_indoor=[20.0, 20.0], soc=[], T_out_recent=[0.0] * 72
            ),
            inputs=inputs,
            demand_feedback_alpha=alpha,
        )
    )


def test_demand_feedback_reduces_demand_on_cold_observation():
    """过冷观测（20°C < 设定点 26）→ 负修正：步 1 需求比原始低。

    corr_z = α × C_z × (T_obs − T_sp) = 0.5 × 10 × (−6) = −30 MW；
    cap = 0.5 × |demand|.mean = 500 → 不钳制。t=0 无上一步观测 → 不修正。
    """
    backend = FakeBackend(
        Observation(timestep=0, zone_indoor_temps={"0": 20.0, "1": 20.0}),
        step_indoor_temps={"0": 20.0, "1": 20.0},  # 每步固定过冷
    )
    controller = _controller_with_demand_capture()
    _run_feedback(controller, backend, _feedback_inputs(), alpha=0.5)

    assert len(controller.demands) == 2
    # t=0：无上一步观测 → 原始需求逐字节不变
    assert np.array_equal(controller.demands[0], np.full((48, 2), 1000.0))
    # t=1：过冷 → 每 zone 减 30 MW（全窗口修正）
    assert controller.demands[1][0, 0] == pytest.approx(970.0)
    assert controller.demands[1][0, 1] == pytest.approx(970.0)
    assert np.allclose(controller.demands[1], 970.0)


def test_demand_feedback_increases_demand_on_hot_observation():
    """过热观测（30°C > 设定点 26）→ 正修正：需求比原始高（正偏差=加需求）。"""
    backend = FakeBackend(
        Observation(timestep=0, zone_indoor_temps={"0": 30.0, "1": 30.0}),
        step_indoor_temps={"0": 30.0, "1": 30.0},  # 每步固定过热
    )
    controller = _controller_with_demand_capture()
    _run_feedback(controller, backend, _feedback_inputs(), alpha=0.5)

    # corr = 0.5 × 10 × (+4) = +20 → 1020
    assert np.allclose(controller.demands[1], 1020.0)


def test_demand_feedback_none_is_legacy():
    """demand_feedback_alpha=None → 纯前馈：需求逐字节不变（向后兼容）。"""
    backend = FakeBackend(
        Observation(timestep=0, zone_indoor_temps={"0": 20.0, "1": 20.0}),
        step_indoor_temps={"0": 20.0, "1": 20.0},
    )
    controller = _controller_with_demand_capture()
    inputs = _feedback_inputs()
    _run_feedback(controller, backend, inputs, alpha=None)

    assert len(controller.demands) == 2
    assert np.array_equal(controller.demands[0], inputs.model_inputs[0].demand)
    assert np.array_equal(controller.demands[1], inputs.model_inputs[1].demand)


def test_demand_feedback_missing_c_skips():
    """building_C_MW_per_K_per_h=None（无热容数组）→ 跳过修正（原需求不变）。"""
    backend = FakeBackend(
        Observation(timestep=0, zone_indoor_temps={"0": 20.0, "1": 20.0}),
        step_indoor_temps={"0": 20.0, "1": 20.0},
    )
    controller = _controller_with_demand_capture()
    inputs = _inputs(
        model_inputs=_feedback_model_inputs(2, c_per_zone=10.0), n_capped=2
    )
    for mi in inputs.model_inputs:
        mi.building_C_MW_per_K_per_h = None
    _run_feedback(controller, backend, inputs, alpha=0.5)

    assert len(controller.demands) == 2
    assert np.array_equal(controller.demands[1], np.full((48, 2), 1000.0))


def test_demand_feedback_clamps_to_mean_demand():
    """钳制生效：raw corr = 0.5×100×(−6) = −300 > cap = 0.95×100 → −95。"""
    backend = FakeBackend(
        Observation(timestep=0, zone_indoor_temps={"0": 20.0, "1": 20.0}),
        step_indoor_temps={"0": 20.0, "1": 20.0},
    )
    controller = _controller_with_demand_capture()
    inputs = _feedback_inputs(demand_mw=100.0, c_per_zone=100.0)
    _run_feedback(controller, backend, inputs, alpha=0.5)

    # 钳制到 −cap = −95 → demand 100 − 95 = 5（保留 5% 下限；非 −200）
    assert np.allclose(controller.demands[1], 5.0)


def _pin_inputs(n_capped: int = 2, window: str = "heating"):
    """run_mpc_closed_loop_pipeline 消费的 ClosedLoopInputs stand-in。

    _inputs() 基础上补 t_out_recent（past_window=72 判定）、config
    （cooling 分支读 optimization.cooling_setpoint_c）与 window
    （闭环 pin 分支判定；真实装配由 assemble_closed_loop_inputs 设置）。
    """
    base = _inputs(n_capped=n_capped)
    base.t_out_recent = [5.0] * 72
    base.config = SimpleNamespace(
        optimization=SimpleNamespace(cooling_setpoint_c=26.0)
    )
    base.window = window
    return base


def test_pipeline_pins_warmup_to_band_midpoint_for_heating(monkeypatch, tmp_path):
    """供热窗口 warm-up 钉舒适带中点（2026-08-16 批次 3 实测修复）。

    根因：warm-up 72h 零控制自由运行使建筑漂到室外温（虚拟档 ~5.9°C），
    C7 带 [18,22] 从 t1 起约束（B1 语义：带外冷态 LP 补热恢复），但 1h
    拉回 12K 受热容/供热能力限制物理不可行 → step-0 LP 无解（fallback 显式
    报错）。修复：供热窗口与制冷窗口同构——warm-up 后钉回运营状态
    （reset_indoor_to_setpoint 带中点 0.5×(t_min+t_max)=20，制冷钉
    cooling_setpoint_c=26 既有行为），step-0 从带内状态起步。
    """
    import json

    from orchestration.core import planning

    sid = "pin-midpoint"
    derived = tmp_path / sid
    derived.mkdir(parents=True)
    (derived / "scenario.json").write_text(
        json.dumps(
            {
                "meta": {"id": sid, "name": sid, "version": "1.0"},
                "spatial": {
                    "zones": [
                        {
                            "id": "0",
                            "name": "0",
                            "building_archetypes": [
                                {"type": "residential_light", "count": 100,
                                 "total_floor_area_m2": 50000.0}
                            ],
                            "siting": {"solar_max_mw": 0.0,
                                       "water_source_available": False,
                                       "waste_heat_max_mw": 0.0,
                                       "aquifer_available": False,
                                       "borehole_available": False},
                            "existing_sources": {},
                            "high_temp_demand_fraction": 0.2,
                        }
                    ],
                    "network": {
                        "pipes": [],
                        "pump_max_head_m": 50.0,
                        "pump_efficiency": 0.72,
                        "pipe_replacement_cost_CNY_per_m": None,
                        "pipe_lifetime_years": 30,
                        "pipe_pump_equivalent_hours": 3504.0,
                    },
                    "heat_source_sites": [],
                },
                "temporal": {
                    "heating_season": {"start": "01-01", "end": "01-03"},
                    "time_resolution_h": 1,
                    "n_typical_days": 1,
                },
                "comfort": {"T_min": 18.0, "T_max": 22.0},
                "economic": {
                    "discount_rate": 0.05,
                    "fuel_prices": {"natural_gas_CNY_per_MWh": 356.0,
                                    "biomass_CNY_per_MWh": 200.0,
                                    "coal_CNY_per_MWh": 138.0},
                    "electricity_price_CNY_per_MWh": 650.0,
                    "grid_emission_factor_tCO2_per_MWh": 0.5817,
                    "electricity_price_profile": None,
                },
                "network_params": {},
                "technologies": {"sources": {}, "storage": {}},
                "optimization": {"pareto": False, "pareto_points": 10,
                                 "solver_timeout_s": 60,
                                 "dispatch_variation_penalty": 0.0,
                                 "uptime_slack_penalty_CNY_per_MWh": 1000.0,
                                 "hydraulic_penalty_base_CNY": 1000000.0,
                                 "existing_first": False,
                                 "include_summer_periods": False,
                                 "absorption_cop": 1.0,
                                 "cooling_setpoint_c": 26.0},
                "demand_source": "physics",
                "city_type": "northern_large",
                "legacy_network": None,
                "substations": [],
                "reuse_scoring": {},
            }
        )
    )
    monkeypatch.setenv("THERMANEXUS_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(
        planning, "_ensure_derived_with_solve", lambda scenario, path: None
    )
    monkeypatch.setattr(
        "orchestration.core.assemble.assemble_closed_loop_inputs",
        lambda *a, **k: _pin_inputs(),
    )
    monkeypatch.setattr(
        "orchestration.core.assemble._load_investment_capacities",
        lambda *a, **k: None,
    )

    class _FakeMPCController:
        def __init__(self, **kwargs):
            pass

        def step(self, state, t, model_input=None, weather=None):
            return MPCStepResult(
                dispatch={"coal_chp": {"0": 1000.0, "1": 0.0}},
                T_indoor_pred=[20.0, 20.0],
                soc_pred=[0.0],
                status="optimal",
            )

    monkeypatch.setattr(
        "thermanexus.control.mpc.MPCController", _FakeMPCController
    )

    backend = FakeBackend(
        Observation(timestep=0, zone_indoor_temps={"0": 20.0, "1": 20.0})
    )
    asyncio.run(
        planning.run_mpc_closed_loop_pipeline(
            sid, n_steps=2, backend=backend, window="heating"
        )
    )
    # 供热窗口：钉带中点 0.5×(t_min+t_max)=20（自由运行终态可带外 ~12K）
    assert backend._pin_t == 20.0


def test_pipeline_pins_warmup_to_cooling_setpoint_for_cooling(monkeypatch, tmp_path):
    """制冷窗口既有行为回归：warm-up 钉 cooling_setpoint_c（26 缺省）。"""
    import json

    from orchestration.core import planning

    sid = "pin-cooling"
    derived = tmp_path / sid
    derived.mkdir(parents=True)
    (derived / "scenario.json").write_text(
        json.dumps(
            {
                "meta": {"id": sid, "name": sid, "version": "1.0"},
                "spatial": {
                    "zones": [
                        {
                            "id": "0",
                            "name": "0",
                            "building_archetypes": [
                                {"type": "residential_light", "count": 100,
                                 "total_floor_area_m2": 50000.0}
                            ],
                            "siting": {"solar_max_mw": 0.0,
                                       "water_source_available": False,
                                       "waste_heat_max_mw": 0.0,
                                       "aquifer_available": False,
                                       "borehole_available": False},
                            "existing_sources": {},
                            "high_temp_demand_fraction": 0.2,
                        }
                    ],
                    "network": {
                        "pipes": [],
                        "pump_max_head_m": 50.0,
                        "pump_efficiency": 0.72,
                        "pipe_replacement_cost_CNY_per_m": None,
                        "pipe_lifetime_years": 30,
                        "pipe_pump_equivalent_hours": 3504.0,
                    },
                    "heat_source_sites": [],
                },
                "temporal": {
                    "heating_season": {"start": "01-01", "end": "01-03"},
                    "time_resolution_h": 1,
                    "n_typical_days": 1,
                },
                "comfort": {"T_min": 18.0, "T_max": 22.0},
                "economic": {
                    "discount_rate": 0.05,
                    "fuel_prices": {"natural_gas_CNY_per_MWh": 356.0,
                                    "biomass_CNY_per_MWh": 200.0,
                                    "coal_CNY_per_MWh": 138.0},
                    "electricity_price_CNY_per_MWh": 650.0,
                    "grid_emission_factor_tCO2_per_MWh": 0.5817,
                    "electricity_price_profile": None,
                },
                "network_params": {},
                "technologies": {"sources": {}, "storage": {}},
                "optimization": {"pareto": False, "pareto_points": 10,
                                 "solver_timeout_s": 60,
                                 "dispatch_variation_penalty": 0.0,
                                 "uptime_slack_penalty_CNY_per_MWh": 1000.0,
                                 "hydraulic_penalty_base_CNY": 1000000.0,
                                 "existing_first": False,
                                 "include_summer_periods": False,
                                 "absorption_cop": 1.0,
                                 "cooling_setpoint_c": 26.0},
                "demand_source": "physics",
                "city_type": "northern_large",
                "legacy_network": None,
                "substations": [],
                "reuse_scoring": {},
            }
        )
    )
    monkeypatch.setenv("THERMANEXUS_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(
        planning, "_ensure_derived_with_solve", lambda scenario, path: None
    )
    monkeypatch.setattr(
        "orchestration.core.assemble.assemble_closed_loop_inputs",
        lambda *a, **k: _pin_inputs(window="cooling"),
    )
    monkeypatch.setattr(
        "orchestration.core.assemble._load_investment_capacities",
        lambda *a, **k: None,
    )

    class _FakeMPCController:
        def __init__(self, **kwargs):
            pass

        def step(self, state, t, model_input=None, weather=None):
            return MPCStepResult(
                dispatch={"coal_chp": {"0": 1000.0, "1": 0.0}},
                T_indoor_pred=[26.0, 26.0],
                soc_pred=[0.0],
                status="optimal",
            )

    monkeypatch.setattr(
        "thermanexus.control.mpc.MPCController", _FakeMPCController
    )

    backend = FakeBackend(
        Observation(timestep=0, zone_indoor_temps={"0": 26.0, "1": 26.0})
    )
    asyncio.run(
        planning.run_mpc_closed_loop_pipeline(
            sid, n_steps=2, backend=backend, window="cooling"
        )
    )
    assert backend._pin_t == 26.0
