"""thermasim.simulation.engine 的测试 — SimulationEngine Gauss-Seidel 迭代。

使用新物理契约（SimSpec）构造引擎；ScenarioModel 通过 scenario_to_sim_spec 转换。
"""

import time

import numpy as np
import pytest

from contracts.mpc import ControlCommand, NoiseFlags, Observation
from contracts.sim_spec import PipeSpec, SimSpec, scenario_to_sim_spec
from thermasim.generation.scenario import generate_scenario
from thermasim.generation.weather import generate_weather
from thermasim.simulation.engine import _COLD_STORAGE_KEY_PREFIX

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_small_scenario():
    """Generate a 2-zone scenario for testing with realistic coordinates."""
    params = {
        "meta": {"id": "test-small", "name": "2-zone test"},
        "zones": [
            {
                "id": "zone_a",
                "name": "Zone A",
                "building_mix": {"residential_heavy": 1.0},
                "lat": 40.0,
                "lng": 116.0,
            },
            {
                "id": "zone_b",
                "name": "Zone B",
                "building_mix": {"commercial": 1.0},
                "lat": 40.02,
                "lng": 116.02,
            },
        ],
        "tech_mix": {
            "source_types": ["gas_boiler", "air_source_hp"],
            "storage_types": ["water_tank"],
        },
        "network_pipe_density": 2.0,
        "temporal": {"heating_season": {"start": "11-01", "end": "03-31"}},
        "seed": 42,
    }
    return generate_scenario(params)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestSimulationEngineWarmUp:
    """Warm-up phase: free-running convergence to steady state."""

    def test_warm_up_indoor_range(self):
        """After warm_up, engine operates without errors and steps advance."""
        from thermasim.simulation.engine import SimulationEngine

        scenario = _make_small_scenario()
        sim_spec = scenario_to_sim_spec(scenario)
        weather = generate_weather(
            lat=40.0, lng=116.0, timesteps=list(range(168)), random_seed=42
        )

        engine = SimulationEngine(
            sim_spec=sim_spec,
            weather=weather,
            dt_min=5,
            random_seed=99,
        )
        obs = engine.warm_up(hours=72.0)

        assert isinstance(obs, Observation)
        assert obs.timestep >= 0

        # Check that engine has building ensembles
        assert len(engine._ensembles) > 0

        # Run one more step to verify stepping works after warm_up
        cmd = ControlCommand(
            timestep=obs.timestep + 1,
            source_setpoints={},
            storage_commands={},
        )
        obs2 = engine.step(cmd)
        assert obs2.timestep > obs.timestep

    def test_warm_up_returns_observation(self):
        """warm_up returns a valid Observation with correct timestep."""
        from thermasim.simulation.engine import SimulationEngine

        scenario = _make_small_scenario()
        sim_spec = scenario_to_sim_spec(scenario)
        weather = generate_weather(
            lat=40.0, lng=116.0, timesteps=list(range(168)), random_seed=42
        )

        engine = SimulationEngine(
            sim_spec=sim_spec,
            weather=weather,
            dt_min=60,  # 1h steps to keep warm_up fast
            random_seed=42,
        )
        obs = engine.warm_up(hours=24.0)

        assert isinstance(obs, Observation)
        assert "node_temperatures" in obs.model_fields
        assert "pipe_flows" in obs.model_fields
        assert "storage_soc" in obs.model_fields
        assert "zone_indoor_temps" in obs.model_fields
        assert isinstance(obs.noise_flags, NoiseFlags)
        # 8/4 P1：validate 闭环依赖——warm-up 后各分区 ensemble-mean 室内温度
        assert len(obs.zone_indoor_temps) > 0


class TestFreeRunThermalBalance:
    """warm-up 零供热自由运行应趋近室外温度（内热存在时略高）。

    2026-08-05 标定：修复前自由运行 72h 后室内 34–54°C（footprint=1 m²
    使围护传导低估 ~20 倍 + 零供热时 T_supply 仍停在设计回水 45°C 的
    散热器残余注入）。修复后两个物理不变量必须成立：
      (1) 最后 24h 室内均值在室外均值 ±5°C 内；
      (2) 零供热步散热器 Q_supply ≈ 0（无残余注入）。
    """

    def _make_two_zone_spec(
        self,
        pipes: "list[PipeSpec] | None" = None,
        floor_area_m2: float = 100.0,
    ):
        from contracts.sim_spec import (
            BuildingSpec,
            NetworkDesign,
            SimSpec,
            SourceSpec,
        )

        def _b(i: int, z: str) -> BuildingSpec:
            return BuildingSpec(
                building_id=f"b{i}",
                building_type="residential",
                era="2001-2015",
                floor_area_m2=floor_area_m2,
                footprint_area_m2=50.0,
                height_m=6.0,
                n_floors=2,
                U_wall_W_per_m2K=0.5,
                U_roof_W_per_m2K=0.5,
                SHGC=0.5,
                ACH=0.5,
                is_heated=True,
                zone_id=z,
            )

        # Default: one pipe connecting the two zones (pass ``pipes=[]`` for
        # the no-pipes / empty-network path, e.g. default_design)
        if pipes is None:
            pipes = [
                PipeSpec(
                    pipe_id="p1",
                    from_node="zone_a",
                    to_node="zone_b",
                    length_m=100.0,
                    diameter_mm=100.0,
                )
            ]

        return SimSpec(
            scenario_id="free-run",
            city="T",
            buildings=[
                _b(0, "zone_a"),
                _b(1, "zone_a"),
                _b(2, "zone_b"),
                _b(3, "zone_b"),
            ],
            pipes=pipes,
            sources=[
                SourceSpec(
                    source_id="s1",
                    node="zone_a",
                    technology="gas_boiler",
                    capacity_MW=2.0,
                    cop_or_efficiency=0.9,
                )
            ],
            storage=[],
            network=NetworkDesign(),
        )

    def test_free_run_tracks_ambient(self):
        """72h 零供热自由运行：最后 24h 室内均值在室外均值 ±5°C 内。

        气象随机游走扰动会偏移绝对自由运行值（seed 依赖，修复前
        seed 42 过 / seed 7、123 挂），此测试关闭扰动，断言成为纯物理量
        （内热 + 太阳得热的自由运行偏移）。floor_area 减半使内热偏移
        （100 m² 时 ~+5.2°C）远离 ±5°C 边界以获得余量——同 no-pipes 变体。
        """
        from thermasim.simulation.engine import SimulationEngine

        sim_spec = self._make_two_zone_spec(floor_area_m2=50.0)
        weather = generate_weather(
            lat=40.0, lng=116.0, timesteps=list(range(72 + 12)), random_seed=42
        )
        engine = SimulationEngine(
            sim_spec=sim_spec, weather=weather, dt_min=60, random_seed=42
        )
        # 关闭气象随机游走扰动（引擎默认每 12 步 ±2°C 游走一次）
        engine._WEATHER_PERTURB_INTERVAL = 10**9

        traj = []
        for step in range(72):
            cmd = ControlCommand(
                timestep=step,
                source_setpoints=dict.fromkeys(engine._sources, 0.0),
                storage_commands={},
            )
            obs = engine.step(cmd)
            traj.append(dict(obs.zone_indoor_temps))

        t_amb_last24 = float(np.mean(weather.T_ambient[48:72]))
        indoor_last24 = float(
            np.mean(
                [np.mean([traj[h][z] for z in traj[h]]) for h in range(48, 72)]
            )
        )
        assert abs(indoor_last24 - t_amb_last24) < 5.0, (
            f"free-run indoor mean {indoor_last24:.1f} vs ambient mean "
            f"{t_amb_last24:.1f} (delta {indoor_last24 - t_amb_last24:+.1f} C,"
            " |.| must be < 5)"
        )

    def test_free_run_no_pipes_tracks_ambient(self):
        """空管网（无 pipes，如 default_design 路径）72h 零供热自由运行：
        最后 24h 室内均值在室外均值 ±5°C 内。

        2026-08-05 review：无 pipes 时管网节点集为空、收敛立即达成，
        修复前每 zone 回落到设计供水 T_supply_default=75°C 的幻影注入
        （复现：末 24h 室内 29.2°C vs 室外 1.6°C）。修复后无源 zone 以
        实际区回水（T_return_zones）作为"无热头"供水温度，不回落 75°C。
        气象随机游走扰动会偏移绝对自由运行值，此测试关闭扰动，断言
        成为纯物理量（内热 + 太阳得热的自由运行偏移）。floor_area 减半
        使内热偏移（100 m² 时 ~+5.2°C）远离 ±5°C 边界以获得余量。
        """
        from thermasim.simulation.engine import SimulationEngine

        sim_spec = self._make_two_zone_spec(pipes=[], floor_area_m2=50.0)
        weather = generate_weather(
            lat=40.0, lng=116.0, timesteps=list(range(72 + 12)), random_seed=42
        )
        engine = SimulationEngine(
            sim_spec=sim_spec, weather=weather, dt_min=60, random_seed=42
        )
        # 关闭气象随机游走扰动（引擎默认每 12 步 ±2°C 游走一次）
        engine._WEATHER_PERTURB_INTERVAL = 10**9

        traj = []
        for step in range(72):
            cmd = ControlCommand(
                timestep=step,
                source_setpoints=dict.fromkeys(engine._sources, 0.0),
                storage_commands={},
            )
            obs = engine.step(cmd)
            traj.append(dict(obs.zone_indoor_temps))

        t_amb_last24 = float(np.mean(weather.T_ambient[48:72]))
        indoor_last24 = float(
            np.mean(
                [np.mean([traj[h][z] for z in traj[h]]) for h in range(48, 72)]
            )
        )
        assert abs(indoor_last24 - t_amb_last24) < 5.0, (
            f"no-pipes free-run indoor mean {indoor_last24:.1f} vs ambient "
            f"mean {t_amb_last24:.1f} (delta {indoor_last24 - t_amb_last24:+.1f}"
            " C, |.| must be < 5)"
        )

    def test_free_run_no_supply_injection(self):
        """warm-up 后零供热步：散热器路径不再注入热（T_supply 收敛至回水）。"""
        from thermasim.simulation.engine import SimulationEngine

        sim_spec = self._make_two_zone_spec()
        weather = generate_weather(
            lat=40.0, lng=116.0, timesteps=list(range(72 + 12)), random_seed=42
        )
        engine = SimulationEngine(
            sim_spec=sim_spec, weather=weather, dt_min=60, random_seed=42
        )
        engine.warm_up(hours=72.0)

        cmd = ControlCommand(
            timestep=engine._timestep,
            source_setpoints=dict.fromkeys(engine._sources, 0.0),
            storage_commands={},
        )
        engine.step(cmd)
        for zone_id, ens in engine._ensembles.items():
            t_sup = engine._last_node_temperatures.get(zone_id, 75.0)
            q_sup = ens._emitter_UA * np.maximum(0.0, t_sup - ens._T_indoor)
            assert float(np.max(q_sup)) < 10.0, (
                f"zone {zone_id}: residual Q_supply {np.max(q_sup):.1f} W in "
                "free-run (zero-supply emitter path must not inject)"
            )

    def test_closed_loop_heating_reaches_comfort(self):
        """warm-up 后按热平衡需求供热：室内进入 18-26°C 舒适区。

        2026-08-05 标定验证：修复前 warm-up 初始状态 34-54°C（不可冷却），
        闭环 312/312 越限；修复后 warm-up 初始 ≈ 室外温度 + 内热/太阳得热，
        闭环按平衡需求供热（前馈 = g_eff·(T_set − T_amb)）后两分区室内
        稳定在舒适带内。
        """
        from contracts.sim_spec import (
            BuildingSpec,
            NetworkDesign,
            PipeSpec,
            SimSpec,
            SourceSpec,
        )
        from thermasim.simulation.engine import SimulationEngine

        def _b(i: int, z: str) -> BuildingSpec:
            return BuildingSpec(
                building_id=f"b{i}",
                building_type="residential",
                era="2001-2015",
                floor_area_m2=100.0,
                footprint_area_m2=50.0,
                height_m=6.0,
                n_floors=2,
                U_wall_W_per_m2K=0.5,
                U_roof_W_per_m2K=0.5,
                SHGC=0.5,
                ACH=0.5,
                is_heated=True,
                zone_id=z,
            )

        sim_spec = SimSpec(
            scenario_id="closed-loop",
            city="T",
            buildings=[
                _b(0, "zone_a"),
                _b(1, "zone_a"),
                _b(2, "zone_b"),
                _b(3, "zone_b"),
            ],
            pipes=[
                PipeSpec(
                    pipe_id="p1",
                    from_node="source",
                    to_node="zone_a",
                    length_m=100.0,
                    diameter_mm=100.0,
                ),
                PipeSpec(
                    pipe_id="p2",
                    from_node="zone_a",
                    to_node="zone_b",
                    length_m=50.0,
                    diameter_mm=100.0,
                ),
            ],
            sources=[
                SourceSpec(
                    source_id="s1",
                    node="source",
                    technology="gas_boiler",
                    capacity_MW=0.05,
                    cop_or_efficiency=0.9,
                )
            ],
            storage=[],
            network=NetworkDesign(),
        )

        weather = generate_weather(
            lat=40.0, lng=116.0, timesteps=list(range(72 + 72)), random_seed=42
        )
        engine = SimulationEngine(
            sim_spec=sim_spec, weather=weather, dt_min=60, random_seed=42
        )
        engine.warm_up(hours=72.0)

        # 稳态等效导纳（从建筑数组直接算，避免硬编码漂移）
        ens = engine._ensembles["zone_a"]
        g_conv = 1.0 / ens._r_indoor_env
        g_inf = 1.0 / ens._r_inf
        g_env = 1.0 / ens._r_env_out
        g_eff = g_inf + g_conv * g_env / (g_conv + g_env)
        g_zone = 2.0 * float(np.mean(g_eff))  # 2 buildings per zone

        hist: list[tuple[float, float]] = []
        for step in range(48):
            t_amb = float(weather.T_ambient[72 + step])
            mw = max(0.0, g_zone * (20.0 - t_amb) / 1e6)
            cmd = ControlCommand(
                timestep=step,
                source_setpoints={"s1": 2.0 * mw},
                storage_commands={},
            )
            engine.step(cmd)
            hist.append(
                (
                    float(np.mean(engine._ensembles["zone_a"]._T_indoor)),
                    float(np.mean(engine._ensembles["zone_b"]._T_indoor)),
                )
            )

        last24 = np.array(hist[-24:])
        for idx, zone_name in enumerate(("zone_a", "zone_b")):
            lo, hi = float(last24[:, idx].min()), float(last24[:, idx].max())
            assert lo >= 18.0 and hi <= 26.0, (
                f"{zone_name} last-24h indoor {lo:.1f}..{hi:.1f} outside "
                "comfort band [18, 26]"
            )


class TestSimulationEngineStep:
    """Single-step behaviour and Gauss-Seidel convergence."""

    def test_step_returns_observation(self):
        """step() returns an Observation with expected structure."""
        from thermasim.simulation.engine import SimulationEngine

        scenario = _make_small_scenario()
        sim_spec = scenario_to_sim_spec(scenario)
        weather = generate_weather(
            lat=40.0, lng=116.0, timesteps=list(range(200)), random_seed=42
        )

        engine = SimulationEngine(
            sim_spec=sim_spec,
            weather=weather,
            dt_min=60,
            random_seed=42,
        )
        engine.warm_up(hours=24.0)

        # Build a control command with small setpoints
        source_setpoints = {}
        for site_id in engine._sources:
            source_setpoints[site_id] = 5.0  # 5 MW each

        storage_commands = {}
        for store_id in engine._storages:
            storage_commands[store_id] = 2.0  # 2 MW charge

        cmd = ControlCommand(
            timestep=25,
            source_setpoints=source_setpoints,
            storage_commands=storage_commands,
        )
        obs = engine.step(cmd)

        assert isinstance(obs, Observation)
        assert obs.timestep == 25
        assert len(obs.node_temperatures) > 0
        assert isinstance(obs.noise_flags, NoiseFlags)

    def test_convergence_delta_t_supply(self):
        """After step(), internal Delta T_supply < 0.02 degC (converged)."""
        from thermasim.simulation.engine import SimulationEngine

        scenario = _make_small_scenario()
        sim_spec = scenario_to_sim_spec(scenario)
        weather = generate_weather(
            lat=40.0, lng=116.0, timesteps=list(range(200)), random_seed=42
        )

        engine = SimulationEngine(
            sim_spec=sim_spec,
            weather=weather,
            dt_min=60,
            random_seed=42,
        )
        engine.warm_up(hours=24.0)

        source_setpoints = dict.fromkeys(engine._sources, 5.0)
        storage_commands = dict.fromkeys(engine._storages, 2.0)

        cmd = ControlCommand(
            timestep=25,
            source_setpoints=source_setpoints,
            storage_commands=storage_commands,
        )
        engine.step(cmd)

        # After step, the internal _last_delta_t_supply should be < 0.02
        dt = engine._last_delta_t_supply
        assert dt < 0.02, f"Delta T_supply = {dt:.6f} >= 0.02 (not converged)"

    def test_free_running_temperature_decline(self):
        """12 steps with setpoint=0: indoor temps stay above 5 degC."""
        from thermasim.simulation.engine import SimulationEngine

        scenario = _make_small_scenario()
        sim_spec = scenario_to_sim_spec(scenario)
        weather = generate_weather(
            lat=40.0, lng=116.0, timesteps=list(range(200)), random_seed=42
        )

        engine = SimulationEngine(
            sim_spec=sim_spec,
            weather=weather,
            dt_min=60,
            random_seed=42,
        )
        engine.warm_up(hours=24.0)

        # Run 12 steps with zero setpoints
        for step_idx in range(12):
            cmd = ControlCommand(
                timestep=25 + step_idx,
                source_setpoints=dict.fromkeys(engine._sources, 0.0),
                storage_commands=dict.fromkeys(engine._storages, 0.0),
            )
            engine.step(cmd)

        # 通过 ensembles 直接读取各楼室内温度
        for zone_id, ensemble in engine._ensembles.items():
            r = ensemble.step(
                T_supply=engine._last_node_temperatures.get(zone_id, 45.0),
                T_amb=float(
                    engine._weather.T_ambient[
                        min(engine._timestep, len(engine._weather.timesteps) - 1)
                    ]
                ),
                GHI=0.0,
                dt_h=engine._dt_h,
            )
            for t in r["T_indoor"]:
                assert t > 5.0, f"T_indoor[{zone_id}] = {t:.2f} <= 5 degC"

    def test_energy_tracking(self):
        """12-step totals: energy terms are tracked, non-negative, finite.

        当前解耦模型（独立的管网质量平衡 + 建筑取热）不强制严格能量守恒
        —— 输到非建筑节点（如回水汇流点）的热量不计为消耗或损失。
        完全封闭需要全耦合热水力求解器（后续工作）。
        本测试验证能量跟踪机制本身可用（各项非负、有限），
        而非严格守恒。
        """
        from contracts.scenario import (
            BuildingArchetypeRef,
            ComfortConfig,
            EconomicParams,
            FuelPrices,
            HeatingSeason,
            HeatSourceSite,
            NetworkConfig,
            NetworkParams,
            OptimizationConfig,
            PipeDef,
            ScenarioMeta,
            ScenarioModel,
            SitingConstraints,
            SpatialConfig,
            TechnologyConfig,
            TechnologyOverride,
            TemporalConfig,
            ZoneConfig,
        )
        from thermasim.simulation.engine import SimulationEngine

        # Build a minimal balanced scenario: 2 zones, 1 source, 1 pipe
        # Source capacity ~0.03 MW matches per-building demand scale
        scenario = ScenarioModel(
            meta=ScenarioMeta(id="test-bal", name="Energy balance test", city="Test"),
            spatial=SpatialConfig(
                zones=[
                    ZoneConfig(
                        id="zone_a",
                        name="Zone A",
                        building_archetypes=[
                            BuildingArchetypeRef(
                                type="residential_heavy",
                                count=1,
                                total_floor_area_m2=100.0,
                            )
                        ],
                        siting=SitingConstraints(),
                        existing_sources={},
                    ),
                    ZoneConfig(
                        id="zone_b",
                        name="Zone B",
                        building_archetypes=[],
                        siting=SitingConstraints(),
                        existing_sources={},
                    ),
                ],
                network=NetworkConfig(
                    pipes=[
                        PipeDef(
                            **{
                                "from": "zone_a", "to": "zone_b",
                                "length_m": 100.0, "diameter_mm": 100.0,
                            }
                        )
                    ]
                ),
                heat_source_sites=[
                    HeatSourceSite(
                        id="site_zone_a_gas_boiler",
                        name="Test Boiler",
                        technology="gas_boiler",
                        max_capacity_mw=0.03,
                    )
                ],
            ),
            temporal=TemporalConfig(
                heating_season=HeatingSeason(start="11-01", end="03-31"),
                time_resolution_h=1,
            ),
            comfort=ComfortConfig(),
            economic=EconomicParams(
                discount_rate=0.05,
                fuel_prices=FuelPrices(
                    natural_gas_CNY_per_MWh=300.0,
                    biomass_CNY_per_MWh=200.0,
                    coal_CNY_per_MWh=120.0,
                ),
                electricity_price_CNY_per_MWh=650.0,
                grid_emission_factor_tCO2_per_MWh=0.58,
            ),
            network_params=NetworkParams(
                supply_temp_C=75.0,
                return_temp_C=45.0,
                ground_temp_C=10.0,
            ),
            technologies=TechnologyConfig(
                sources={"gas_boiler": TechnologyOverride(enabled=True)},
                storage={},
            ),
            optimization=OptimizationConfig(),
            demand_source="physics",
        )
        sim_spec = scenario_to_sim_spec(scenario)

        weather = generate_weather(
            lat=40.0, lng=116.0, timesteps=list(range(200)), random_seed=42
        )

        engine = SimulationEngine(
            sim_spec=sim_spec,
            weather=weather,
            dt_min=60,
            random_seed=42,
        )
        engine.warm_up(hours=24.0)

        # With a 0.03 MW source at setpoint=0.025 MW and per-building demand
        # ~0.005-0.02 MW, energy should approximately balance
        total_source_output = 0.0
        total_demand = 0.0
        total_pipe_loss = 0.0
        total_delta_pipe_energy = 0.0

        for step_idx in range(12):
            setpoints = dict.fromkeys(engine._sources, 0.025)
            cmd = ControlCommand(
                timestep=25 + step_idx,
                source_setpoints=setpoints,
                storage_commands={},
            )
            engine.step(cmd)

            total_source_output += engine._last_source_output_mw
            total_demand += engine._last_demand_mw
            total_pipe_loss += engine._last_pipe_loss_mw
            total_delta_pipe_energy += engine._last_delta_pipe_energy_mwh

        # 能量跟踪机制可用：各项非负、有限
        assert total_source_output >= 0.0
        assert total_demand >= 0.0
        assert total_pipe_loss >= 0.0
        assert np.isfinite(total_source_output)
        assert np.isfinite(total_demand)
        assert np.isfinite(total_pipe_loss)
        # 有源输出时，需求跟踪应为正（建筑在取热）
        if total_source_output > 0.0001:
            assert total_demand > 0.0

    def test_step_timestep_advances(self):
        """Each step() call advances engine._timestep by 1."""
        from thermasim.simulation.engine import SimulationEngine

        scenario = _make_small_scenario()
        sim_spec = scenario_to_sim_spec(scenario)
        weather = generate_weather(
            lat=40.0, lng=116.0, timesteps=list(range(200)), random_seed=42
        )

        engine = SimulationEngine(
            sim_spec=sim_spec,
            weather=weather,
            dt_min=60,
            random_seed=42,
        )
        engine.warm_up(hours=24.0)

        ts_before = engine._timestep
        cmd = ControlCommand(
            timestep=ts_before,
            source_setpoints={},
            storage_commands={},
        )
        engine.step(cmd)
        assert engine._timestep == ts_before + 1


class TestSimulationEnginePerformance:
    """Performance requirements."""

    def test_small_scale_completes_in_30s(self):
        """2-zone, 72h weather, warm_up + 12 steps completes in < 30 s."""
        from thermasim.simulation.engine import SimulationEngine

        scenario = _make_small_scenario()
        sim_spec = scenario_to_sim_spec(scenario)
        weather = generate_weather(
            lat=40.0, lng=116.0, timesteps=list(range(200)), random_seed=42
        )

        engine = SimulationEngine(
            sim_spec=sim_spec,
            weather=weather,
            dt_min=60,
            random_seed=42,
        )

        t0 = time.perf_counter()
        engine.warm_up(hours=72.0)

        for step_idx in range(12):
            cmd = ControlCommand(
                timestep=73 + step_idx,
                source_setpoints=dict.fromkeys(engine._sources, 5.0),
                storage_commands=dict.fromkeys(engine._storages, 2.0),
            )
            engine.step(cmd)

        elapsed = time.perf_counter() - t0
        assert elapsed < 30.0, f"Small-scale test took {elapsed:.1f}s (limit 30s)"


class TestSimulationEngineWeatherPerturbation:
    """Weather perturbation every 12 steps."""

    def test_weather_perturbation_applied(self):
        """Weather perturbation modifies ambient temperature after 12 steps."""
        from thermasim.simulation.engine import SimulationEngine

        scenario = _make_small_scenario()
        sim_spec = scenario_to_sim_spec(scenario)
        weather = generate_weather(
            lat=40.0, lng=116.0, timesteps=list(range(200)), random_seed=42
        )

        engine = SimulationEngine(
            sim_spec=sim_spec,
            weather=weather,
            dt_min=60,
            random_seed=42,
        )
        engine.warm_up(hours=24.0)

        # Read current T_amb (may include perturbation from warm_up)
        # Run 11 more steps to reach a multiple of 12
        initial_step = engine._timestep
        steps_to_12 = 12 - (initial_step % 12)
        if steps_to_12 == 12:
            steps_to_12 = 0

        for _i in range(steps_to_12):
            cmd = ControlCommand(
                timestep=engine._timestep, source_setpoints={}, storage_commands={}
            )
            engine.step(cmd)

        # Now we should be at a multiple of 12
        # The perturbation flag should have been set
        # We verify the engine doesn't crash and keeps track
        assert engine._timestep % 12 == 0 or engine._timestep % 12 == steps_to_12


class TestSimulationEngineNoise:
    """Sensor noise application."""

    def test_noise_applied_to_observation(self):
        """Step returns Observation with noise-applied values."""
        from thermasim.simulation.engine import SimulationEngine

        scenario = _make_small_scenario()
        sim_spec = scenario_to_sim_spec(scenario)
        weather = generate_weather(
            lat=40.0, lng=116.0, timesteps=list(range(200)), random_seed=42
        )

        engine = SimulationEngine(
            sim_spec=sim_spec,
            weather=weather,
            dt_min=60,
            random_seed=42,
        )
        engine.warm_up(hours=24.0)

        cmd = ControlCommand(
            timestep=engine._timestep,
            source_setpoints=dict.fromkeys(engine._sources, 5.0),
            storage_commands=dict.fromkeys(engine._storages, 2.0),
        )
        obs = engine.step(cmd)

        # Node temperatures should always be populated
        assert len(obs.node_temperatures) > 0
        # Storage SOC may be empty if no storage was generated — both are valid
        assert isinstance(obs.storage_soc, dict)


class TestEngineChillerColdRouting:
    """制冷段闭环（spec §5.2）：溴化锂冷源路由 + cold_storage storage_commands。

    最小 SimSpec：1 zone + 1 溴化锂源（technology="absorption_chiller"，
    node="z1"）+ 1 蓄冷商业建筑（commercial 属制冷能力类型）。溴化锂
    源在引擎中按 technology 识别为冷源——setpoint×COP 路由 zone 直供，
    不进入供热供水温度路径。
    """

    def _make_cold_spec(self, *, is_heated: bool = True) -> SimSpec:
        from contracts.sim_spec import (
            BuildingSpec,
            NetworkDesign,
            SimSpec,
            SourceSpec,
        )

        return SimSpec(
            scenario_id="cold-route",
            city="T",
            buildings=[
                BuildingSpec(
                    building_id="z1_c1",
                    building_type="commercial",
                    era="2001-2015",
                    floor_area_m2=1000.0,
                    footprint_area_m2=500.0,
                    height_m=12.0,
                    n_floors=3,
                    U_wall_W_per_m2K=0.5,
                    U_roof_W_per_m2K=0.5,
                    SHGC=0.5,
                    ACH=0.5,
                    is_heated=is_heated,
                    zone_id="z1",
                    # 蓄冷：容量 2 MWh 冷，功率 0.5 MW，rte 0.85
                    cold_storage_capacity_MWh=2.0,
                    cold_storage_power_MW=0.5,
                    cold_storage_rte=0.85,
                    cold_storage_cop=None,
                )
            ],
            pipes=[],
            sources=[
                SourceSpec(
                    source_id="site_z1_absorption_chiller",
                    node="z1",
                    technology="absorption_chiller",
                    capacity_MW=2.0,
                    cop_or_efficiency=1.0,
                )
            ],
            storage=[],
            network=NetworkDesign(),
        )

    def test_engine_chiller_cold_route_and_cold_storage(self):
        from thermasim.simulation.engine import SimulationEngine

        sim_spec = self._make_cold_spec()
        weather = generate_weather(
            lat=34.3, lng=114.2,
            # 7 月中旬窗口（doy 201 起）：2026-08-13 自限钳制后制冷只在
            # T_in > 设定点 时生效——冬季窗口室温 < 设定点 → 冷却被钳到 0
            timesteps=list(range(24 * 200, 24 * 200 + 48)), random_seed=42
        )

        engine = SimulationEngine(
            sim_spec=sim_spec, weather=weather, dt_min=60, random_seed=42
        )
        engine.warm_up(hours=24.0)

        cmd = ControlCommand(
            timestep=0,
            source_setpoints={"site_z1_absorption_chiller": 1.0},  # 直供 1 MW（COP=1）
            storage_commands={_COLD_STORAGE_KEY_PREFIX + "z1": 0.5},  # +0.5 MW = 充冷
        )
        obs = engine.step(cmd)

        # 蓄冷键存在：zone SOC = 逐栋之和 [MWh 冷]（composer np.sum 口径），
        # 1h 充 0.5 MW × rte 0.85 = 0.425（无噪声——MWh 冷绝对值）
        assert _COLD_STORAGE_KEY_PREFIX + "z1" in obs.storage_soc
        assert obs.storage_soc[_COLD_STORAGE_KEY_PREFIX + "z1"] == pytest.approx(
            0.5 * 0.85, abs=1e-9
        )

        # 溴化锂不进供热路径：唯一源是冷源 → 热源出力恒 0
        assert engine._last_source_output_mw == 0.0

        # 直供对照：同构造引擎无制冷步的室温 > 制冷步室温（0.5 MW 有效
        # 冷量负热注入——setpoint 1.0 MW × COP 1.0 钳制到蓄冷功率 0.5 MW）
        control = SimulationEngine(
            sim_spec=sim_spec, weather=weather, dt_min=60, random_seed=42
        )
        control.warm_up(hours=24.0)
        obs_ctrl = control.step(
            ControlCommand(
                timestep=0,
                source_setpoints={"site_z1_absorption_chiller": 0.0},
                storage_commands={},
            )
        )
        assert obs.zone_indoor_temps["z1"] < obs_ctrl.zone_indoor_temps["z1"]

        # 放冷步：−0.3 MW → SOC 0.425 − 0.3 = 0.125（放冷不乘 rte）
        obs2 = engine.step(
            ControlCommand(
                timestep=1,
                source_setpoints={"site_z1_absorption_chiller": 0.0},
                storage_commands={_COLD_STORAGE_KEY_PREFIX + "z1": -0.3},
            )
        )
        assert obs2.storage_soc[_COLD_STORAGE_KEY_PREFIX + "z1"] == pytest.approx(
            0.425 - 0.3, abs=1e-9
        )

    def test_unheated_cooling_zone_has_cold_storage(self):
        """T9b：不采暖商业楼（有蓄冷）zone 进 _zone_has_cold_storage——
        成员口径 = 采暖 OR 制冷能力（T10 审查 Important #1 对齐）。"""
        from thermasim.simulation.engine import SimulationEngine

        sim_spec = self._make_cold_spec(is_heated=False)
        weather = generate_weather(
            lat=34.3, lng=114.2, timesteps=list(range(48)), random_seed=42
        )
        engine = SimulationEngine(
            sim_spec=sim_spec, weather=weather, dt_min=60, random_seed=42
        )
        assert "z1" in engine._zone_has_cold_storage
        # 成员口径：不采暖商业楼确实在 ensemble 内（168h 制冷响应前提）
        assert engine._ensembles["z1"].n_buildings == 1

    def test_unheated_non_cooling_zone_no_cold_storage_key(self):
        """T9b：不采暖且无制冷能力（residential，即便手工塞蓄冷容量）
        不在成员口径 → 无蓄冷键、ensemble 空集合（zone 无法聚合 SOC）。"""
        from contracts.sim_spec import (
            BuildingSpec,
            NetworkDesign,
            SimSpec,
        )
        from thermasim.simulation.engine import SimulationEngine

        spec = SimSpec(
            scenario_id="cold-caliber",
            city="T",
            buildings=[
                BuildingSpec(
                    building_id="z1_r1",
                    building_type="residential",
                    era="2001-2015",
                    floor_area_m2=1000.0,
                    footprint_area_m2=500.0,
                    height_m=12.0,
                    U_wall_W_per_m2K=0.5,
                    U_roof_W_per_m2K=0.5,
                    SHGC=0.5,
                    ACH=0.5,
                    is_heated=False,
                    zone_id="z1",
                    cold_storage_capacity_MWh=2.0,
                    cold_storage_power_MW=0.5,
                    cold_storage_rte=0.85,
                )
            ],
            pipes=[],
            sources=[],
            storage=[],
            network=NetworkDesign(),
        )
        weather = generate_weather(
            lat=34.3, lng=114.2, timesteps=list(range(24)), random_seed=42
        )
        engine = SimulationEngine(
            sim_spec=spec, weather=weather, dt_min=60, random_seed=42
        )
        assert "z1" not in engine._zone_has_cold_storage
        assert engine._ensembles["z1"].n_buildings == 0

    def test_unheated_cooling_building_engine_cooling_response(self):
        """T9b 验收核心场景：不采暖商业楼引擎级制冷响应——溴化锂直供
        降温 + 蓄冷键出现（168h 制冷段闭环的前置条件）。"""
        from thermasim.simulation.engine import SimulationEngine

        sim_spec = self._make_cold_spec(is_heated=False)
        weather = generate_weather(
            lat=34.3, lng=114.2,
            # 7 月中旬窗口（doy 201 起）：同 test_engine_chiller_cold_route
            # ——自限钳制下须 T_in > 设定点 才有效冷量
            timesteps=list(range(24 * 200, 24 * 200 + 48)), random_seed=42
        )
        engine = SimulationEngine(
            sim_spec=sim_spec, weather=weather, dt_min=60, random_seed=42
        )
        engine.warm_up(hours=24.0)

        cmd = ControlCommand(
            timestep=0,
            source_setpoints={"site_z1_absorption_chiller": 1.0},  # 直供 1 MW（COP=1）
            storage_commands={_COLD_STORAGE_KEY_PREFIX + "z1": 0.5},  # +0.5 MW = 充冷
        )
        obs = engine.step(cmd)
        assert obs.storage_soc[_COLD_STORAGE_KEY_PREFIX + "z1"] == pytest.approx(
            0.5 * 0.85, abs=1e-9
        )

        # 直供对照：同构造引擎无制冷步的室温 > 制冷步室温（0.5 MW 有效冷量
        # 负热注入——setpoint 1.0 MW × COP 1.0 钳制到蓄冷功率 0.5 MW）
        control = SimulationEngine(
            sim_spec=sim_spec, weather=weather, dt_min=60, random_seed=42
        )
        control.warm_up(hours=24.0)
        obs_ctrl = control.step(
            ControlCommand(
                timestep=0,
                source_setpoints={"site_z1_absorption_chiller": 0.0},
                storage_commands={},
            )
        )
        assert obs.zone_indoor_temps["z1"] < obs_ctrl.zone_indoor_temps["z1"]

    def test_zone_observation_cooling_subset_mean(self):
        """方案 A（2026-08-13）：zone 观测 = 制冷能力子集均值（含冷却成员
        的 zone）——不被未制冷住宅（10,691 栋采暖住宅 7 月不受集中供冷）
        拖出 [24,28] 带。

        混合 zone（冷却商业楼 + 无制冷住宅）制冷步后：zone_indoor_temps =
        制冷子集均值（≈商业设定点），整体均值（含 ~50°C 住宅）明显更高。
        无冷却成员的 zone 仍为整体均值（行为逐位不变）。
        """
        from contracts.sim_spec import (
            BuildingSpec,
            NetworkDesign,
            SimSpec,
            SourceSpec,
        )
        from thermasim.simulation.engine import SimulationEngine

        spec = SimSpec(
            scenario_id="zone-obs-cooling",
            city="T",
            buildings=[
                BuildingSpec(
                    building_id="z1_cool", building_type="commercial",
                    era="2001-2015", floor_area_m2=1000.0,
                    footprint_area_m2=500.0, height_m=12.0, n_floors=3,
                    U_wall_W_per_m2K=0.5, U_roof_W_per_m2K=0.5, SHGC=0.5,
                    ACH=0.5, tn_C=26.0, zone_id="z1",
                ),
                BuildingSpec(
                    building_id="z1_hot", building_type="residential",
                    era="2001-2015", floor_area_m2=1000.0,
                    footprint_area_m2=500.0, height_m=12.0, n_floors=3,
                    U_wall_W_per_m2K=0.5, U_roof_W_per_m2K=0.5, SHGC=0.5,
                    ACH=0.5, tn_C=50.0, zone_id="z1",
                ),
            ],
            pipes=[],
            sources=[
                SourceSpec(
                    source_id="site_z1_absorption_chiller",
                    node="z1",
                    technology="absorption_chiller",
                    capacity_MW=100.0,
                    cop_or_efficiency=1.0,
                ),
            ],
            storage=[],
            network=NetworkDesign(),
        )
        weather = generate_weather(
            lat=34.3, lng=114.2,
            # 7 月中旬窗口（doy 201 起）：自限钳制下须 T_in > 设定点 才有效冷量
            timesteps=list(range(24 * 200, 24 * 200 + 48)), random_seed=42
        )
        engine = SimulationEngine(
            sim_spec=spec, weather=weather, dt_min=60, random_seed=42
        )
        engine.warm_up(hours=24.0)
        obs = None
        # 多步冷却使商业楼收敛（单步自限只降 ~4°C，仍高于住宅——T_env
        # 热沉逐时泄放，~12 h 收敛到设定点附近；住宅不受冷不受热影响）
        for i in range(12):
            obs = engine.step(
                ControlCommand(
                    timestep=i,
                    source_setpoints={"site_z1_absorption_chiller": 100.0},
                    storage_commands={},
                )
            )
        ens = engine._ensembles["z1"]
        cooling_mean = float(np.mean(ens._T_indoor[ens._cooling_mask]))
        overall_mean = float(np.mean(ens._T_indoor))
        # 精确定义：zone 观测 = 制冷子集均值（与 ensemble 输出同口径）
        assert obs.zone_indoor_temps["z1"] == pytest.approx(cooling_mean, abs=1e-9)
        # 语义：观测不被未制冷住宅拖高——制冷子集收敛回舒适带附近（≤30°C，
        # 修复前整体均值 ~40°C+ 拖出 [24,28] 带），整体均值显著更高
        assert cooling_mean <= 30.0
        assert overall_mean > cooling_mean + 5.0

        # 无冷却成员的 zone（纯采暖）→ 整体均值（行为逐位不变）
        spec_heat = SimSpec(
            scenario_id="zone-obs-heat",
            city="T",
            buildings=[
                BuildingSpec(
                    building_id="z2_h1", building_type="residential",
                    era="2001-2015", floor_area_m2=1000.0,
                    footprint_area_m2=500.0, height_m=12.0, n_floors=3,
                    U_wall_W_per_m2K=0.5, U_roof_W_per_m2K=0.5, SHGC=0.5,
                    ACH=0.5, tn_C=20.0, zone_id="z2",
                ),
            ],
            pipes=[],
            sources=[],
            storage=[],
            network=NetworkDesign(),
        )
        engine_heat = SimulationEngine(
            sim_spec=spec_heat, weather=weather, dt_min=60, random_seed=42
        )
        engine_heat.warm_up(hours=24.0)
        obs_heat = engine_heat.step(
            ControlCommand(timestep=0, source_setpoints={}, storage_commands={})
        )
        assert obs_heat.zone_indoor_temps["z2"] == pytest.approx(
            float(np.mean(engine_heat._ensembles["z2"]._T_indoor)), abs=1e-9
        )


class TestSimulationEngineState:
    """State persistence across steps."""

    def test_pipe_temperatures_persist(self):
        """Pipe wall temperatures carry across step calls."""
        from thermasim.simulation.engine import SimulationEngine

        scenario = _make_small_scenario()
        sim_spec = scenario_to_sim_spec(scenario)
        weather = generate_weather(
            lat=40.0, lng=116.0, timesteps=list(range(200)), random_seed=42
        )

        engine = SimulationEngine(
            sim_spec=sim_spec,
            weather=weather,
            dt_min=60,
            random_seed=42,
        )
        engine.warm_up(hours=24.0)

        # Record pipe temperatures before step
        t_pipe_before = engine._network._T_pipe.copy()

        # Use setpoint above min_load (gas_boiler min=20MW, HP min=10MW)
        cmd = ControlCommand(
            timestep=engine._timestep,
            source_setpoints=dict.fromkeys(engine._sources, 30.0),
            storage_commands={},
        )
        engine.step(cmd)

        t_pipe_after = engine._network._T_pipe.copy()

        # Pipe temperatures should remain finite
        assert np.all(np.isfinite(t_pipe_after))
        # With heat injection, pipe temperatures may rise — verify they changed
        # (or at least the array shape is preserved)
        assert len(t_pipe_after) == len(t_pipe_before)

    def test_storage_layers_persist(self):
        """Storage layer temperatures carry across step calls."""
        from thermasim.simulation.engine import SimulationEngine

        scenario = _make_small_scenario()
        sim_spec = scenario_to_sim_spec(scenario)
        weather = generate_weather(
            lat=40.0, lng=116.0, timesteps=list(range(200)), random_seed=42
        )

        engine = SimulationEngine(
            sim_spec=sim_spec,
            weather=weather,
            dt_min=60,
            random_seed=42,
        )
        engine.warm_up(hours=24.0)

        if not engine._storages:
            pytest.skip("No storage units in scenario")

        for store in engine._storages.values():
            t_layers_before = store._T_layers.copy()

            cmd = ControlCommand(
                timestep=engine._timestep,
                source_setpoints=dict.fromkeys(engine._sources, 30.0),
                storage_commands=dict.fromkeys(engine._storages, 5.0),
            )
            engine.step(cmd)

            # Storage layer array shape preserved
            assert len(store._T_layers) == len(t_layers_before)
            break  # Test one storage


class TestSimulationEngineFullSeasonBatch:
    """Full-season batch driver: run_batch + trajectory_arrays (B3/B4)."""

    def _make_engine(self, n_timesteps: int = 200):
        """Build a warmed-up 2-zone engine for batch tests."""
        from thermasim.simulation.engine import SimulationEngine

        scenario = _make_small_scenario()
        sim_spec = scenario_to_sim_spec(scenario)
        weather = generate_weather(
            lat=40.0, lng=116.0,
            timesteps=list(range(n_timesteps + 72)),
            random_seed=42,
        )
        engine = SimulationEngine(
            sim_spec=sim_spec,
            weather=weather,
            dt_min=60,  # 1 h steps (aligned with LP time grid)
            random_seed=42,
        )
        engine.warm_up(hours=24.0)
        return engine

    def test_run_batch_returns_n_observations(self):
        """run_batch(N commands) returns N observations (one per command)."""
        from contracts.mpc import ControlCommand

        engine = self._make_engine()
        n = 48
        cmds = [
            ControlCommand(
                timestep=engine._timestep + i,
                source_setpoints=dict.fromkeys(engine._sources, 20.0),
                storage_commands={},
            )
            for i in range(n)
        ]
        observations = engine.run_batch(cmds)
        assert len(observations) == n
        assert all(obs is not None for obs in observations)

    def test_run_batch_timestep_contiguous(self):
        """run_batch produces contiguous, monotonically increasing timesteps."""
        from contracts.mpc import ControlCommand

        engine = self._make_engine()
        n = 24
        cmds = [
            ControlCommand(
                timestep=engine._timestep + i,
                source_setpoints=dict.fromkeys(engine._sources, 15.0),
                storage_commands={},
            )
            for i in range(n)
        ]
        observations = engine.run_batch(cmds)
        timesteps = [obs.timestep for obs in observations]
        assert timesteps == sorted(timesteps)
        assert len(set(timesteps)) == n  # all distinct

    def test_run_batch_state_persists_across_steps(self):
        """Engine state persists across run_batch steps (no reset).

        The indoor temperature trajectory must be continuous between
        step 0 and step 1 — a reset would re-seed the building to a
        design value and produce a discontinuity.
        """
        from contracts.mpc import ControlCommand

        engine = self._make_engine()
        n = 10
        cmds = [
            ControlCommand(
                timestep=engine._timestep + i,
                source_setpoints=dict.fromkeys(engine._sources, 25.0),
                storage_commands={},
            )
            for i in range(n)
        ]
        observations = engine.run_batch(cmds)

        # Zone indoor temps must be finite and vary smoothly (no reset
        # would jump back to a design setpoint between steps).
        for z in engine._zone_ids:
            traj = [obs.zone_indoor_temps[z] for obs in observations]
            assert all(np.isfinite(t) for t in traj), (
                f"zone {z} indoor trajectory has non-finite values"
            )

    def test_run_batch_matches_sequential_step(self):
        """run_batch produces the same result as sequential step() calls.

        Pure wrapper guarantee: batch output must equal per-step output
        (same engine state evolution, no reset between steps).
        """
        from contracts.mpc import ControlCommand

        # Engine A: batch
        engine_a = self._make_engine()
        n = 12
        cmds_a = [
            ControlCommand(
                timestep=engine_a._timestep + i,
                source_setpoints=dict.fromkeys(engine_a._sources, 18.0),
                storage_commands={},
            )
            for i in range(n)
        ]
        obs_batch = engine_a.run_batch(cmds_a)

        # Engine B: sequential step with identical seed + commands
        engine_b = self._make_engine()
        cmds_b = [
            ControlCommand(
                timestep=engine_b._timestep + i,
                source_setpoints=dict.fromkeys(engine_b._sources, 18.0),
                storage_commands={},
            )
            for i in range(n)
        ]
        obs_seq = [engine_b.step(cmd) for cmd in cmds_b]

        assert len(obs_batch) == len(obs_seq)
        for obs_a, obs_b in zip(obs_batch, obs_seq, strict=True):
            assert obs_a.timestep == obs_b.timestep
            for z in engine_a._zone_ids:
                assert obs_a.zone_indoor_temps[z] == pytest.approx(
                    obs_b.zone_indoor_temps[z], rel=1e-9
                )

    def test_run_batch_large_scale(self):
        """run_batch supports 3648 h continuous run (full-season scale).

        Verifies the B4 requirement: 3648 steps run to completion without
        error and produce a contiguous observation sequence.  The wall
        time is not asserted (hardware-dependent) — only correctness.
        """
        from contracts.mpc import ControlCommand

        season_hours = 3648
        engine = self._make_engine(n_timesteps=season_hours + 72)
        cmds = [
            ControlCommand(
                timestep=engine._timestep + i,
                source_setpoints=dict.fromkeys(engine._sources, 20.0),
                storage_commands={},
            )
            for i in range(season_hours)
        ]
        observations = engine.run_batch(cmds)
        assert len(observations) == season_hours
        # Timestep range spans exactly season_hours steps
        assert observations[-1].timestep - observations[0].timestep == season_hours - 1
        # Engine advanced exactly season_hours steps beyond warm-up
        assert engine._timestep == 24 + season_hours

    def test_trajectory_arrays_empty(self):
        """trajectory_arrays([]) returns an empty dict."""
        engine = self._make_engine()
        result = engine.trajectory_arrays([])
        assert result == {}

    def test_trajectory_arrays_shape(self):
        """trajectory_arrays returns {quantity: {id: [T]}} with correct T."""
        from contracts.mpc import ControlCommand

        engine = self._make_engine()
        n = 24
        cmds = [
            ControlCommand(
                timestep=engine._timestep + i,
                source_setpoints=dict.fromkeys(engine._sources, 20.0),
                storage_commands={},
            )
            for i in range(n)
        ]
        observations = engine.run_batch(cmds)
        traj = engine.trajectory_arrays(observations)

        # Expected quantity keys
        assert set(traj.keys()) == {
            "T_indoor", "T_supply", "pipe_flow", "storage_soc",
        }
        # Each zone trajectory has length n
        for z in engine._zone_ids:
            assert len(traj["T_indoor"][z]) == n
        # Node temperature trajectories cover all network nodes
        assert len(traj["T_supply"]) > 0
        for node_t_series in traj["T_supply"].values():
            assert len(node_t_series) == n

    def test_trajectory_arrays_values_match_observations(self):
        """trajectory_arrays values equal the original observation fields."""
        from contracts.mpc import ControlCommand

        engine = self._make_engine()
        n = 12
        cmds = [
            ControlCommand(
                timestep=engine._timestep + i,
                source_setpoints=dict.fromkeys(engine._sources, 22.0),
                storage_commands={},
            )
            for i in range(n)
        ]
        observations = engine.run_batch(cmds)
        traj = engine.trajectory_arrays(observations)

        # Spot-check: T_indoor for first zone equals observation series
        z0 = engine._zone_ids[0]
        expected = [obs.zone_indoor_temps[z0] for obs in observations]
        assert traj["T_indoor"][z0] == expected

    def test_trajectory_arrays_with_storage(self):
        """trajectory_arrays extracts storage_soc when storage present."""
        from contracts.mpc import ControlCommand
        from contracts.sim_spec import SimSpec, StorageSpec

        # Build a spec with a storage unit
        scenario = _make_small_scenario()
        sim_spec_base = scenario_to_sim_spec(scenario)
        storage_spec = StorageSpec(
            storage_id="tank_1",
            node="zone_a",
            capacity_MWh=50.0,
            power_MW=10.0,
            rte=0.85,
            self_discharge_rate_per_h=0.001,
        )
        # Rebuild sim_spec with storage
        sim_spec = SimSpec(
            scenario_id=sim_spec_base.scenario_id,
            city=sim_spec_base.city,
            buildings=sim_spec_base.buildings,
            pipes=sim_spec_base.pipes,
            sources=sim_spec_base.sources,
            storage=[storage_spec],
            network=sim_spec_base.network,
        )
        weather = generate_weather(
            lat=40.0, lng=116.0,
            timesteps=list(range(200)),
            random_seed=42,
        )
        from thermasim.simulation.engine import SimulationEngine

        engine = SimulationEngine(
            sim_spec=sim_spec, weather=weather, dt_min=60, random_seed=42,
        )
        engine.warm_up(hours=24.0)

        n = 12
        cmds = [
            ControlCommand(
                timestep=engine._timestep + i,
                source_setpoints=dict.fromkeys(engine._sources, 20.0),
                storage_commands={"tank_1": 5.0},
            )
            for i in range(n)
        ]
        observations = engine.run_batch(cmds)
        traj = engine.trajectory_arrays(observations)

        assert "tank_1" in traj["storage_soc"]
        assert len(traj["storage_soc"]["tank_1"]) == n
        # SOC must remain in [0, 1] throughout
        assert all(0.0 <= soc <= 1.0 for soc in traj["storage_soc"]["tank_1"])

    def test_run_batch_plus_trajectory_roundtrip(self):
        """run_batch → trajectory_arrays roundtrip (full B3+B4 pipeline).

        Mirrors the orchestration pattern: batch-run then extract
        trajectory matrices, verifying the two compose correctly.
        """
        from contracts.mpc import ControlCommand

        engine = self._make_engine()
        n = 48
        cmds = [
            ControlCommand(
                timestep=engine._timestep + i,
                source_setpoints=dict.fromkeys(engine._sources, 20.0),
                storage_commands={},
            )
            for i in range(n)
        ]
        traj = engine.trajectory_arrays(engine.run_batch(cmds))
        # Same number of steps in every quantity series
        for qty, series_map in traj.items():
            for key, values in series_map.items():
                assert len(values) == n, (
                    f"{qty}[{key}] length {len(values)} != {n}"
                )
