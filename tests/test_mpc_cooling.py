"""MPC 制冷段闭环窗口装配测试（spec 2026-08-10-mpc-cooling-window-design）。"""

import numpy as np
import pytest

from contracts import ModelInput


def _make_model_input(
    T: int, demand: np.ndarray, mask: np.ndarray | None
) -> ModelInput:
    """构造最小 ModelInput（单区，demand [T,1]，可选 cooling_mask [T]）。"""
    return ModelInput(
        demand=demand,
        T_ambient=np.zeros(T),
        solar_irradiance=np.zeros(T),
        electricity_price=np.zeros(T),
        zone_ids=["z1"],
        source_ids=["s1"],
        storage_ids=[],
        timesteps=list(range(T)),
        cooling_mask=mask,
    )


class TestCoolingWindowStart:
    """峰值制冷周起点：制冷段内 max 168h 块需求（逐区之和）起点。"""

    def test_peak_week_start(self):
        from orchestration.core.assemble import _cooling_window_start

        # 制冷段 = 小时 100..328（mask=1），峰值块 160..328（168h，与窗口等长
        # ——含起点 160 的窗口和最大，且 s=160 是最大合法起点）
        demand = np.zeros((400, 1))
        demand[100:328, 0] = 10.0
        demand[160:328, 0] = 100.0          # 峰值块
        mask = np.zeros(400)
        mask[100:328] = 1.0
        start = _cooling_window_start(demand, mask, window_hours=168)
        assert start == 160                  # 块起点即峰值块首小时

    def test_peak_week_respects_segment_end(self):
        from orchestration.core.assemble import _cooling_window_start

        # 峰值区 100h < 窗口 168h：窗口必须完全落在段内（s+window-1 <= 段末 299）
        demand = np.zeros((300, 1))
        demand[100:200, 0] = 50.0
        mask = np.zeros(300)
        mask[100:300] = 1.0
        start = _cooling_window_start(demand, mask, window_hours=168)
        assert start is not None
        assert start + 168 - 1 <= 299        # 块末端 ≤ 段末
        assert start >= 100                  # 块起点 ≥ 段首
        assert start == 100                  # 和最大窗口自峰值区首小时起

    def test_no_cooling_segment_returns_none(self):
        from orchestration.core.assemble import _cooling_window_start

        demand = np.zeros((200, 1))
        mask = np.zeros(200)                  # 无制冷段
        assert _cooling_window_start(demand, mask, window_hours=168) is None

    def test_multi_zone_demand_summed(self):
        from orchestration.core.assemble import _cooling_window_start

        demand = np.zeros((300, 3))
        demand[100:200, 0] = 10.0
        demand[120:150, 1] = 60.0             # 峰值在 120..150（zone1）
        mask = np.zeros(300)
        mask[100:200] = 1.0
        start = _cooling_window_start(demand, mask, window_hours=24)
        assert start == 120


class TestResolveCoolingWindow:
    """``_resolve_cooling_window`` 守卫（review 反馈 2026-08-10）：

    mask 缺失/全 0 → "掩码缺失"；制冷段短于窗口 → 长度信息；正常 → 起点；
    峰值周越出总时序 → 尾部收缩（或"不可用"报错）。
    """

    def test_mask_missing_raises(self):
        from orchestration.core.assemble import _resolve_cooling_window

        mi = _make_model_input(T=300, demand=np.zeros((300, 1)), mask=None)
        with pytest.raises(ValueError, match="制冷段掩码缺失"):
            _resolve_cooling_window(mi, n_steps=200, total_horizon=300, horizon=48)

    def test_mask_all_zero_raises(self):
        from orchestration.core.assemble import _resolve_cooling_window

        mi = _make_model_input(
            T=300, demand=np.zeros((300, 1)), mask=np.zeros(300)
        )
        with pytest.raises(ValueError, match="制冷段掩码缺失"):
            _resolve_cooling_window(mi, n_steps=200, total_horizon=300, horizon=48)

    def test_short_segment_raises_lengths(self):
        from orchestration.core.assemble import _resolve_cooling_window

        # 制冷段 100h（100..199）< 窗口 200（n_capped）——不是掩码缺失
        demand = np.zeros((300, 1))
        demand[100:200, 0] = 10.0
        mask = np.zeros(300)
        mask[100:200] = 1.0
        mi = _make_model_input(T=300, demand=demand, mask=mask)
        with pytest.raises(ValueError, match=r"制冷段长度 100 < 窗口 200"):
            _resolve_cooling_window(mi, n_steps=200, total_horizon=300, horizon=48)

    def test_returns_start_no_shrink(self):
        from orchestration.core.assemble import _resolve_cooling_window

        # 峰值区段靠前（100..160）→ 起点 100；尾部余量充足，窗口不收缩
        demand = np.zeros((400, 1))
        demand[100:328, 0] = 10.0
        demand[100:160, 0] = 100.0
        mask = np.zeros(400)
        mask[100:328] = 1.0
        mi = _make_model_input(T=400, demand=demand, mask=mask)
        ws, n_window = _resolve_cooling_window(
            mi, n_steps=200, total_horizon=400, horizon=48
        )
        assert ws == 100
        assert n_window == 200               # 400-100-48 = 252 ≥ 200，无收缩

    def test_tail_shrink(self):
        from orchestration.core.assemble import _resolve_cooling_window

        # 制冷段 250h（150..399）恰等于窗口 250h——唯一合法起点 150；
        # 偏移后 150+250-1+48 越出 T=400 → 收缩至 400-150-48 = 202
        demand = np.zeros((400, 1))
        demand[150:400, 0] = 10.0
        mask = np.zeros(400)
        mask[150:400] = 1.0
        mi = _make_model_input(T=400, demand=demand, mask=mask)
        ws, n_window = _resolve_cooling_window(
            mi, n_steps=250, total_horizon=400, horizon=48
        )
        assert ws == 150
        assert n_window == 202

    def test_tail_out_of_range_raises(self):
        from orchestration.core.assemble import _resolve_cooling_window

        # horizon 250 > T=200：收缩后 n_window = 200-0-250 < 0 → 峰值周不可用
        demand = np.full((200, 1), 10.0)
        mi = _make_model_input(T=200, demand=demand, mask=np.ones(200))
        with pytest.raises(ValueError, match="峰值制冷周不可用"):
            _resolve_cooling_window(mi, n_steps=200, total_horizon=200, horizon=250)


class TestMPCCoolingStep:
    """MPC 48h LP 冷却语义：C7 制冷带 + 溴化锂门控 + 容量注入。

    C2 符号约定（已核实，_thermal_balance.py:88）：平衡式为
    ``lhs == m.demand[t, z]``，lhs = Σ x_out + ...（x_out 域
    NonNegativeReals，_base_model.py:713）——**制冷需求以正值幅值进入
    demand 数组**（溴化锂吸收制冷折算的网络侧热需求 = cooling_load /
    absorption_cop，demand.py:323；投资测试实证：夏季段 x_out[chiller] > 0
    平衡正 demand，负 demand 在 x_out ≥ 0 下不可行）。制冷语义由三件套
    实现：``_cooling_gate`` 时段门控（供热段 x_out[chiller] ≤ 0·cap）+
    C7 冷却舒适带（mask 时段 T_in ∈ [24,28]，_comfort.py）+ 投资解容量
    注入（_mpc_capacities / fix_capacities，缺省 1e9）。

    MPC 只执行窗口 hour-0 调度（_step_lp vals[0]）——制冷段起点在窗口内
    时小时 24 之后，因此冷却测试对双段 48h 窗口取 ``slice_time(24, 48)``
    （与 orchestration 闭环先 slice_time(t, t+48) 再 step 的驱动链一致），
    顺带覆盖偏移时间步（timesteps 24..47）下冷却掩码按位置对齐的回归面
    （2026-08-10 修复）。
    """

    @pytest.fixture
    def cooling_config(self):
        """完整 Config：1 zone z1；供热季 2025-11-15..2026-03-15；
        comfort 18-22°C；sources = absorption_chiller + gas_boiler（
        techno_economic 目录：grade=high、ramp_rate 1.5/h——容量 30 MW 的
        机组 0→30 MW 阶跃不超过爬坡界）；storage {}；optimization =
        cooling_demand=True, cooling_setpoint_c=26.0, absorption_cop=1.0。
        以 tests/test_mpc.py 模块级 minimal_config 为模板补齐全部必选字段。
        """
        from contracts import (
            ComfortConfig,
            Config,
            EconomicParams,
            FuelPrices,
            HeatingSeason,
            NetworkConfig,
            NetworkParams,
            OptimizationConfig,
            ScenarioMeta,
            SourceParams,
            SpatialConfig,
            TechnoEconomicConfig,
            TechnologyConfig,
            TechnologyOverride,
            TemporalConfig,
            ZoneConfig,
        )
        return Config(
            meta=ScenarioMeta(
                id="mpc-cool", name="MPC Cooling Test", description="",
                base_preset="test", created="2026-08-10",
            ),
            spatial=SpatialConfig(
                zones=[ZoneConfig(id="z1", name="z1")],
                network=NetworkConfig(pipes=[]),
            ),
            temporal=TemporalConfig(
                heating_season=HeatingSeason(
                    start="2025-11-15", end="2026-03-15"
                ),
                n_typical_days=12,
            ),
            comfort=ComfortConfig(T_min=18.0, T_max=22.0),
            economic=EconomicParams(
                discount_rate=0.05,
                fuel_prices=FuelPrices(
                    coal_CNY_per_MWh=100.0,
                    natural_gas_CNY_per_MWh=300.0,
                    biomass_CNY_per_MWh=200.0,
                ),
                electricity_price_CNY_per_MWh=500.0,
                grid_emission_factor_tCO2_per_MWh=0.6,
            ),
            network_params=NetworkParams(
                heat_loss_coefficient_W_per_mK_default=0.02,
                supply_temp_C=90.0,
                return_temp_C=50.0,
                ground_temp_C=10.0,
            ),
            technologies=TechnologyConfig(
                sources={
                    "absorption_chiller": TechnologyOverride(enabled=True),
                    "gas_boiler": TechnologyOverride(enabled=True),
                },
                storage={},
            ),
            optimization=OptimizationConfig(
                pareto=False,
                # 惰性字段：MPC _step_lp 硬编码 solver_timeout_s=5
                # （thermanexus/control/mpc.py:425），本值不传至求解器——
                # 实测 48h LP 求解 ~1-2s，对 5s 上限留 3-5x 余量。
                solver_timeout_s=60,
                cooling_demand=True,
                cooling_setpoint_c=26.0,
                absorption_cop=1.0,
            ),
            techno_economic=TechnoEconomicConfig(
                source_params={
                    "absorption_chiller": SourceParams(
                        name="absorption_chiller",
                        grade="high",
                        capex_CNY_per_kW=800000.0,
                        opex_fixed_CNY_per_kW_year=20000.0,
                        opex_variable_CNY_per_MWh=5.0,
                        fuel_type=None,
                        efficiency=1.0,
                        lifetime_years=20,
                        emission_factor_tCO2_per_MWh=0.0,
                        ramp_rate_pct_per_h=1.5,
                    ),
                    "gas_boiler": SourceParams(
                        name="gas_boiler",
                        grade="high",
                        capex_CNY_per_kW=500000.0,
                        opex_fixed_CNY_per_kW_year=15000.0,
                        opex_variable_CNY_per_MWh=120.0,
                        fuel_type="natural_gas",
                        efficiency=0.9,
                        lifetime_years=20,
                        emission_factor_tCO2_per_MWh=0.202,
                        ramp_rate_pct_per_h=1.5,
                    ),
                },
                storage_params={},
            ),
        )

    @pytest.fixture
    def cooling_model_input(self):
        """48h 双段窗口（timesteps 0..47，冷却掩码 [0]*24+[1]*24）。

        - 供热段（0..23）：demand 20 MW（正值，燃气锅炉满足——供热段
          溴化锂门控为 0）；T_ambient 2 °C。
        - 制冷段（24..47）：demand **35 MW**（正值——网络侧制冷热需求
          幅值，> 注入容量 30 MW，使容量注入真正绑定：机组封顶 30、
          锅炉补差 ~5，而非 LP 自由调度）；T_ambient 30 °C。
        - building_C/UA/T_setpoint 注入（x_T_indoor/C7 需要）；T_setpoint
          = 26 °C = cooling_setpoint_c——制冷段 T_in ∈ [24,28] 时 UA 修正
          ≈ 0，机组出力 1:1 满足需求（COP 已含需求侧折算）。
        """
        T = 48
        demand = np.zeros((T, 1))
        demand[:24, 0] = 20.0
        demand[24:, 0] = 35.0
        T_ambient = np.concatenate(
            [np.full(24, 2.0), np.full(24, 30.0)]
        )
        mask = np.zeros(T)
        mask[24:] = 1.0
        return ModelInput(
            demand=demand,
            T_ambient=T_ambient,
            solar_irradiance=np.zeros(T),
            electricity_price=np.full(T, 500.0),
            zone_ids=["z1"],
            source_ids=["absorption_chiller", "gas_boiler"],
            storage_ids=[],
            timesteps=list(range(T)),
            building_C_MW_per_K_per_h=np.array([0.5]),
            building_UA_MW_per_K=np.array([0.5]),
            building_T_setpoint_C=np.array([26.0]),
            cooling_mask=mask,
        )

    def test_chiller_dispatched_in_cooling_segment(
        self, cooling_config, cooling_model_input
    ):
        """制冷段 48h 窗口：溴化锂被调度（>0）且不超注入容量 35 MW。

        2026-08-15 语义（8ef8d93 C2 恢复等式 + 86c64ea 对称门控 +
        _comfort 恢复期界收窄）：制冷段 C2 等式含建筑动态修正项
        （UA·ΔT + C·ΔT）——供给 = demand − 修正项，T 由 C7 带内约束
        （T ∈ [24,28]，恢复期界 = min/max(带界, t0 初值)——堵 T→0/50
        的巨额虚假修正）。非溴化锂源制冷段出力 0（锅炉门控）。
        """
        from thermanexus.control.mpc import MPCController, MPCState

        # 制冷段子窗口（全局小时 24..47，偏移时间步）——hour-0 为制冷小时
        mi = cooling_model_input.slice_time(24, 48)
        ctrl = MPCController(
            config=cooling_config,
            capacities={
                "absorption_chiller": {"z1": 35.0},
                "gas_boiler": {"z1": 100.0},
            },
        )
        state = MPCState(
            T_indoor=[26.0], soc=[], T_out_recent=[30.0] * 72
        )
        result = ctrl.step(state, 0, model_input=mi)
        assert result.status == "optimal", (
            "48h LP 应可行（35 MW 需求 ≤ 溴化锂容量 35——等式 + 动态修正）"
        )
        ch = result.dispatch["absorption_chiller"]["z1"]
        assert ch > 0.0                       # 制冷段溴化锂被调度
        assert ch <= 35.0 + 1e-6              # 不超注入容量
        # 等式语义：供给 ≤ demand（动态修正项非负时供给更少；锅炉门控 0）。
        total = ch + result.dispatch["gas_boiler"]["z1"]
        assert total <= 35.0 + 1e-6
        assert result.dispatch["gas_boiler"]["z1"] == pytest.approx(0.0, abs=1e-6)

    def test_chiller_gated_out_in_heating_segment(
        self, cooling_config, cooling_model_input
    ):
        """供热段（掩码全 0）：溴化锂门控为 0，需求由燃气锅炉满足。"""
        from dataclasses import replace

        from thermanexus.control.mpc import MPCController, MPCState

        mi_h = replace(
            cooling_model_input,
            cooling_mask=cooling_model_input.cooling_mask * 0.0,
        )
        ctrl = MPCController(
            config=cooling_config,
            capacities={
                "absorption_chiller": {"z1": 30.0},
                "gas_boiler": {"z1": 100.0},
            },
        )
        state = MPCState(
            T_indoor=[20.0], soc=[], T_out_recent=[2.0] * 72
        )
        result = ctrl.step(state, 0, model_input=mi_h)
        assert result.status == "optimal"
        assert result.dispatch["absorption_chiller"]["z1"] == pytest.approx(
            0.0, abs=1e-6
        )
        assert result.dispatch["gas_boiler"]["z1"] > 0.0
