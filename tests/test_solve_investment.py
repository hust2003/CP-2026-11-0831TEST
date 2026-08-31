"""solve_investment 统一入口——峰值日辅助 LP + w_p 下限重解（spec 2026-08-11）。

spec §2.1 四步机制：① 典型日投资 LP（现状）→ ② 峰值日辅助 LP（24h，
容量 fix 自 ①，剔除 pipe_flow/storage_dynamics）→ ③ 重解投资 LP
（w_p ≥ peak_flow_param 下限）→ ④ P_old 峰值日校验报告。

本测试的合成夹具以**逐 zone siting 不对称**（solar_thermal 仅源区可建）
强制管段流量（LP 的 x_out 只进入本 zone 节点平衡——跨 zone 需求必须经
管段输送，与 test_optimization/test_pipe_flow.py 的流量驱动同构）。
"""

import dataclasses
from typing import Any

import numpy as np
import pyomo.environ as pyo
import pytest

from contracts import (
    HeatingCurve,
    ModelInput,
    SourceParams,
    TechnoEconomicConfig,
    v_max_dual_index,
    vel_cap_mw,
)
from thermanexus.optimization._base_model import _build_base_model
from thermanexus.optimization.constraints import OPERATION_CONSTRAINTS
from thermanexus.optimization.investment import build_investment_model, solve_investment
from thermanexus.optimization.operation import fix_capacities
from thermanexus.optimization.solver import extract_dispatch, solve

# 辅助 LP 约束集 = op 语义剔除 pipe_flow / storage_dynamics（spec §2.1b）——
# 与 solve_investment 实现同口径。
_AUX_CONSTRAINTS = [
    n for n in OPERATION_CONSTRAINTS
    if n not in ("pipe_flow", "storage_dynamics")
]


class _Pipe:
    """最小 PipeDef 存根（与 contracts.PipeDef 字段对齐；test_pipe_flow 同款）。"""

    def __init__(
        self,
        from_zone: str,
        to_zone: str,
        length_m: float = 1000.0,
        diameter_mm: float = 500.0,
        is_existing: bool = False,
    ):
        self.from_zone = from_zone
        self.to_zone = to_zone
        self.length_m = length_m
        self.diameter_mm = diameter_mm
        self.is_existing = is_existing


class _DummySiting:
    """solar_max_mw 按 zone 不对称——容量只可在源区新建 → 强制管段流量。"""

    def __init__(self, solar_max_mw: float):
        self.solar_max_mw = solar_max_mw
        self.water_source_available = False
        self.waste_heat_max_mw = 0.0
        self.aquifer_available = False
        self.borehole_available = False
        self.gas_available = True


class _DummyZone:
    def __init__(self, zone_id: str, solar_max_mw: float):
        self.id = zone_id
        self.siting = _DummySiting(solar_max_mw)


class _DummyNetwork:
    def __init__(self, pipes: list[_Pipe]):
        self.pipes = pipes


class _DummyComfort:
    T_min = 18
    T_max = 22


class _DummyNetworkParams:
    # 管损系数 0（loss-free 夹具）——守恒下 q = 下游需求精确值，断言
    # 数字为整数；管损只是源端常量偏移，机制不变（_base_model 同式）。
    heat_loss_coefficient_W_per_mK_default = 0.0
    supply_temp_C = 110
    return_temp_C = 45
    ground_temp_C = 10
    return_temp_min_C = 45
    return_temp_max_C = 60
    temp_drop_degC_per_km = 0.0
    emission_type = "radiator"
    # 扁平 55°C 供暖曲线——solar_thermal（low 级 55°C）全时段可行
    heating_curve = HeatingCurve(
        T_sup_high=55.0, T_amb_high=20.0, T_sup_low=55.0, T_amb_low=-20.0
    )


class _DummyFuel:
    coal_CNY_per_MWh = 120
    natural_gas_CNY_per_MWh = 200
    biomass_CNY_per_MWh = 150


class _DummyEconomic:
    discount_rate = 0.05
    carbon_price_CNY_per_tCO2 = 0.0
    grid_emission_factor_tCO2_per_MWh = 0.5
    electricity_price_CNY_per_MWh = 650
    fuel_prices = _DummyFuel()


class _DummyTechOverride:
    def __init__(self, enabled=True, overrides: dict | None = None):
        self.enabled = enabled
        self.is_existing = False
        self.overrides = overrides or {}
        self.overrides_enabled = []


class _DummyTech:
    def __init__(self, source_ids: list[str], overrides: dict[str, dict] | None = None):
        overrides = overrides or {}
        self.sources = {
            s: _DummyTechOverride(overrides=overrides.get(s)) for s in source_ids
        }
        self.storage = {}


class _DummyConfig:
    """含管段 + 逐 zone siting 不对称的极小 Config（solar_thermal 驱动流量）。"""

    def __init__(
        self,
        zone_ids: list[str],
        source_ids: list[str],
        pipes: list[_Pipe],
        solar_max_mw: dict[str, float],
        overrides: dict[str, dict] | None = None,
        capex_cny_per_kw: dict[str, float] | None = None,
    ):
        self.spatial = type(
            "Sp",
            (),
            {
                "zones": [
                    _DummyZone(z, solar_max_mw.get(z, 0.0)) for z in zone_ids
                ],
                "network": _DummyNetwork(pipes),
                "heat_source_sites": [],
            },
        )()
        self.technologies = _DummyTech(source_ids, overrides)
        self.comfort = _DummyComfort()
        self.network_params = _DummyNetworkParams()
        self.economic = _DummyEconomic()
        # CAPEX 目录必须非 None——否则 x_new 零目标系数（无 capex 项），
        # LP 对容量无下压动机 → 解退化（x_new 可升到 siting 上限 1e9）。
        capex = capex_cny_per_kw or {}
        self.techno_economic = TechnoEconomicConfig(
            source_params={
                i: SourceParams(name=i, capex_CNY_per_kW=capex.get(i, 3000.0))
                for i in source_ids
            }
        )


def _make_mi(
    zone_ids: list[str],
    source_ids: list[str],
    demand_mw: dict[str, float],
    n_t: int = 24,
    peak_demand_mw: np.ndarray | None = None,
    t_req_peak: float | None = None,
) -> ModelInput:
    """恒定需求的 24h ModelInput——按 zone 常量需求 [MW]。

    ``peak_demand_mw`` / ``t_req_peak``：峰值容量兜底（C1b）与温度分级
    容量兜底（peak_temp_capacity，spec 2026-08-11）的注入参数——None →
    对应约束 no-op（与 pipeline 未装配时同语义）。
    """
    return ModelInput(
        demand=np.array(
            [[demand_mw.get(z, 0.0) for z in zone_ids] for _ in range(n_t)],
            dtype=float,
        ),
        T_ambient=np.full(n_t, -5.0),
        solar_irradiance=np.zeros(n_t),
        electricity_price=np.full(n_t, 650.0),
        zone_ids=zone_ids,
        source_ids=source_ids,
        storage_ids=[],
        timesteps=list(range(n_t)),
        peak_demand_mw=peak_demand_mw,
        t_req_peak=t_req_peak,
    )


class TestSolveInvestment:
    """①典型日 → ②辅助 LP 提流 → ③重解；None → 现状行为。

    主夹具（4 zone 链式管网，loss-free）：z_src 为唯一可建区（siting），
    三管段 A: z_src→z_mid（P_new）、B: z_mid→z_end（P_new）、
    C: z_end→z_tail（P_old DN300）。典型日需求 (z_mid=60, z_end=30,
    z_tail=10)；峰值日需求 (0, 40, 60)——**日总量相同（100 MW）**：容量
    自 ① 恰好覆盖峰值日（辅助 LP 可行），但 B/C 的**分布**不同 → B 峰值
    流量 40→100 MW（P_new 定径放大）、C 60 MW 超既有管 DN300 容量
    （P_old 超限报告）。守恒强制（loss=0）：q_A = 下游总需求 = 100、
    q_B = demand_end+demand_tail、q_C = demand_tail。
    """

    @staticmethod
    def _zones() -> list[str]:
        return ["z_src", "z_mid", "z_end", "z_tail"]

    @staticmethod
    def _pipes() -> list[_Pipe]:
        return [
            _Pipe("z_src", "z_mid", is_existing=False),  # p0 P_new
            _Pipe("z_mid", "z_end", is_existing=False),  # p1 P_new
            _Pipe("z_end", "z_tail", diameter_mm=300.0, is_existing=True),  # p2 P_old
        ]

    def _config(self) -> _DummyConfig:
        return _DummyConfig(
            self._zones(),
            ["solar_thermal"],
            self._pipes(),
            solar_max_mw={"z_src": 1e9},
        )

    def _typical_mi(self) -> ModelInput:
        return _make_mi(
            self._zones(),
            ["solar_thermal"],
            {"z_mid": 60.0, "z_end": 30.0, "z_tail": 10.0},
        )

    def _peak_mi(self) -> ModelInput:
        return _make_mi(
            self._zones(),
            ["solar_thermal"],
            {"z_mid": 0.0, "z_end": 40.0, "z_tail": 60.0},
        )

    # ------------------------------------------------------------------

    def test_none_backward_compat(self):
        """None → 与直接 build_investment_model + solve 路径结果位级一致。

        对照基线：同一 config/mi 下的直接求解（现状调用路径）。
        """
        config = self._config()
        mi = self._typical_mi()

        result = solve_investment(config, mi, peak_day_model_input=None)
        direct_model = build_investment_model(config, mi)
        direct = solve(direct_model, objective="cost", solver_timeout_s=60)

        assert result.status == "optimal" == direct.status
        assert result.pipe_peak_flow_report is None  # 未启用 → None
        # 同一构建 + 求解路径 → 目标位级一致（HiGHS IPM 确定性）
        assert result.objective == direct.objective
        assert result.solver_time_s == pytest.approx(direct.solver_time_s, abs=1.0)

    def test_floor_raises_objective(self):
        """带 peak_day_model_input：w_p 下限使管径 ≥ 无下限解。

        以 w_p 实际被绑定为判据（读模型 w_p 对比）：pipe1（z_mid→z_end）
        峰值日流量 100.08 MW > 典型日 40.08 MW → 下限绑定 → 定径档位上升
        → 投资 objective（含管 CAPEX）严格大于无下限解。
        """
        config = self._config()
        mi = self._typical_mi()
        peak_mi = self._peak_mi()

        base = solve_investment(config, mi, peak_day_model_input=None)
        floored = solve_investment(config, mi, peak_day_model_input=peak_mi)
        assert base.status == "optimal" and floored.status == "optimal"
        assert floored.objective > base.objective
        # 管径 CAPEX 单列随下限上升（P2-19 报告载体同源）
        assert floored.pipe_capex_CNY is not None and base.pipe_capex_CNY is not None
        assert floored.pipe_capex_CNY > base.pipe_capex_CNY

        # -- w_p 绑定判据：读模型值 --------------------------------------
        # 基线模型（无下限）
        base_model = build_investment_model(config, mi)
        assert solve(base_model, objective="cost", solver_timeout_s=60).status == "optimal"
        # 重解模型（③ 路径：attach peak_flow_param + re-dispatch 一次）
        report = floored.pipe_peak_flow_report
        assert report is not None
        floor_model = build_investment_model(config, mi)
        floor_model.peak_flow_param = pyo.Param(
            floor_model.P,
            initialize={p: report["w_p_peak_mw"][str(p)] for p in floor_model.P},
        )
        from thermanexus.optimization.constraints import CONSTRAINT_REGISTRY

        CONSTRAINT_REGISTRY["peak_flow_floor"](floor_model, config, mi)
        assert hasattr(floor_model, "peak_flow_floor_constr")
        assert solve(floor_model, objective="cost", solver_timeout_s=60).status == "optimal"

        # 典型日流量（守恒强制）：q_B = demand_end+demand_tail = 40
        assert pyo.value(base_model.w_p[1]) == pytest.approx(40.0, abs=1e-6)
        # 下限绑定：q_B 峰值日 = 100 —— w_p 恰在下限
        assert pyo.value(floor_model.w_p[1]) == pytest.approx(100.0, abs=1e-6)
        assert pyo.value(floor_model.w_p[1]) > pyo.value(base_model.w_p[1])
        # 未超限管段不受影响：pipe0 两日流量相同（下游总需求 100）→ w_p 不变
        assert pyo.value(floor_model.w_p[0]) == pyo.value(base_model.w_p[0])

    def test_peak_flow_report(self):
        """SolveResult.pipe_peak_flow_report：逐管 w_p^peak + P_old 超限标记。

        主夹具预期：pipe2（P_old DN300，容量 ~49.9 MW @ΔT65）被峰值日
        60.04 MW 流量超限；P_new 管无既有固定容量 → 不报告。
        """
        config = self._config()
        result = solve_investment(config, self._typical_mi(), self._peak_mi())
        assert result.status == "optimal"

        report = result.pipe_peak_flow_report
        assert report is not None
        assert set(report["w_p_peak_mw"]) == {"0", "1", "2"}
        # 逐管 w_p^peak = 峰值日 q⁺+q⁻ 峰值（守恒强制，loss=0）
        assert report["w_p_peak_mw"]["0"] == pytest.approx(100.0, abs=1e-6)
        assert report["w_p_peak_mw"]["1"] == pytest.approx(100.0, abs=1e-6)
        assert report["w_p_peak_mw"]["2"] == pytest.approx(60.0, abs=1e-6)
        # P_old 超限：pipe2 峰值流 60 > DN300 vel_cap（~49.9 @ΔT65）
        exceeded = report["p_old_exceeded"]
        assert "2" in exceeded
        assert exceeded["2"]["flow_mw"] == pytest.approx(60.0, abs=1e-6)
        # 容量口径与 _pipe_flow.py 的 P_old 分支一致（场景管径 × v_max 双指标）
        d_m = 300.0 / 1000.0
        expected_cap = vel_cap_mw(d_m, v_max_dual_index(d_m), delta_t=65.0)
        assert exceeded["2"]["capacity_mw"] == pytest.approx(expected_cap)
        assert exceeded["2"]["flow_mw"] > exceeded["2"]["capacity_mw"]
        # P_new 无既有固定容量 → 不进超限报告
        assert "0" not in exceeded and "1" not in exceeded

    def test_chiller_gated_on_peak_day(self):
        """溴化锂门控义务（Task 2 质量审查）：峰值日辅助 LP 不调度溴化锂。

        峰值日恒在供热季域——solve_investment 注入全 0 cooling_mask →
        溴化锂 x_out 归零 → 流量保守（100 MW 全经管段）。反事实（无 mask）
        直接构建辅助 LP：溴化锂免费锅炉出力 40 MW → 流量降至 60 MW
        （下限非保守——正是门控要防的欠定径）。断言两路径流量差。

        夹具：典型日 z_end=180 MW（① 容量 = 180；溴化锂按每 zone 上限
        40 建满 z_src+z_end 共 80——capex 便宜优先，solar 补足 100）；
        峰值日 z_end=100 MW ≤ 非门控容量（solar 100）→ 门控后辅助 LP
        恰好可行（C1b peak_demand 的真实角色，此处以容量数字显式等价）。
        """
        zones = ["z_src", "z_end"]
        pipes = [_Pipe("z_src", "z_end", is_existing=False)]
        config = _DummyConfig(
            zones,
            ["solar_thermal", "absorption_chiller"],
            pipes,
            solar_max_mw={"z_src": 1e9},
            # 溴化锂容量上限 40 MW/zone（经济上优先——capex 便宜）
            overrides={"absorption_chiller": {"max_capacity_mw": 40.0}},
            capex_cny_per_kw={"solar_thermal": 5000.0, "absorption_chiller": 100.0},
        )
        typical_mi = _make_mi(zones, ["solar_thermal", "absorption_chiller"], {"z_end": 180.0})
        peak_mi = _make_mi(zones, ["solar_thermal", "absorption_chiller"], {"z_end": 100.0})

        # ① 直接求解：溴化锂（便宜）按 zone 上限建满 40×2 + solar 补齐 100
        inv = build_investment_model(config, typical_mi)
        assert solve(inv, objective="cost", solver_timeout_s=60).status == "optimal"
        caps = extract_dispatch(inv).capacities
        assert caps["absorption_chiller"]["z_end"] == pytest.approx(40.0, abs=1e-6)
        assert caps["solar_thermal"]["z_src"] == pytest.approx(100.0, abs=1e-6)

        def _aux_flows(peak_mi_arg: ModelInput) -> tuple[float, float]:
            """直接构建峰值日辅助 LP（与 solve_investment ② 同配方）→
            (溴化锂出力峰值, 管段流量峰值)。"""
            aux = _build_base_model(config, peak_mi_arg, _AUX_CONSTRAINTS)
            fix_capacities(aux, caps)
            res = solve(aux, objective="cost", solver_timeout_s=60, solver_method="simplex")
            assert res.status == "optimal"
            chiller_out = max(
                float(
                    pyo.value(
                        aux.x_out[t, "absorption_chiller", "z_end"],
                        exception=False,
                    )
                    or 0.0
                )
                for t in aux.T
            )
            flow = max(
                float(pyo.value(aux.q_plus[t, 0], exception=False) or 0.0)
                + float(pyo.value(aux.q_minus[t, 0], exception=False) or 0.0)
                for t in aux.T
            )
            return chiller_out, flow

        # 反事实：无 mask（Task 2 装配的峰值日 MI 即此形态）→ 溴化锂出力
        no_mask_peak = dataclasses.replace(peak_mi, storage_ids=[], cluster_weights=None)
        chiller_plain, flow_plain = _aux_flows(no_mask_peak)
        assert chiller_plain == pytest.approx(40.0, abs=1e-6)  # 免费锅炉全额出力
        assert flow_plain == pytest.approx(60.0, abs=1e-6)  # 40 MW 被本地置换

        # mask 注入（solve_investment 内部）→ 溴化锂归零、流量保守
        masked_peak = dataclasses.replace(
            no_mask_peak, cooling_mask=np.zeros(peak_mi.n_timesteps, dtype=float)
        )
        chiller_masked, flow_masked = _aux_flows(masked_peak)
        assert chiller_masked == 0.0
        assert flow_masked == pytest.approx(100.0, abs=1e-6)
        assert flow_masked > flow_plain  # 门控使下限更保守（治本方向）

        # 集成：solve_investment 全链路（①→②→③）在冷却场景上跑通，
        # 报告 w_p^peak = 门控流量（100 MW）——未注入 mask 会是 60 MW
        result = solve_investment(config, typical_mi, peak_mi)
        assert result.status == "optimal"
        assert result.pipe_peak_flow_report is not None
        assert result.pipe_peak_flow_report["w_p_peak_mw"]["0"] == pytest.approx(
            100.0, abs=1e-6
        )


class TestPeakTempCapacityIntegration:
    """solve_investment 全链——温度缺口场景下高温源容量 ≥ 峰值×margin。

    spec 2026-08-11 温度分级兜底（I-1 根因治本）：``t_req_peak``（全季
    最冷日所需供水温度）注入 → 投资 LP 追加::

        Σ_{i: t_max[i] ≥ t_req_peak, i∉制冷门控} x_cap[i,z]
            ≥ peak_demand_mw[z] × margin    ∀z

    夹具（复用本文件 _DummyConfig/_make_mi）：2 zone 无管段（容量结构与
    管径正交）；三源温度级由命名推断（coal→high 120 / biomass→medium 75
    / electric→low 55，_base_model._source_grade）；capex 拉开（coal 贵、
    electric 便宜）→ 无约束基线低温源主导。扁平 55°C 供暖曲线 → 典型日
    （T_out=−5）全源可行（t_req=55）——温度分级约束是唯一迫使高温源的
    因素，与 54-zone 根因同构（典型日温和低温源可行、极端冷日 t_req=
    82.7 仅 high 级可行 → 有效容量缺口 55,701 < 峰值 83,309）。
    """

    _ZONES = ["z1", "z2"]
    _SOURCES = ["coal_chp", "biomass_boiler", "electric_boiler"]
    # capex [CNY/kW]：coal 贵、biomass 中、electric 便宜——无约束基线
    # 必然低温源主导（成本下压动机，同 _DummyConfig 注释语义）。
    _CAPEX = {
        "coal_chp": 5000.0,
        "biomass_boiler": 800.0,
        "electric_boiler": 300.0,
    }
    # 每 zone 峰值需求 100 MW × 默认 margin 1.05 → 容量下限 105 MW/zone
    _TARGET = 105.0

    def _config(self) -> _DummyConfig:
        return _DummyConfig(
            self._ZONES,
            self._SOURCES,
            [],
            solar_max_mw={},
            capex_cny_per_kw=self._CAPEX,
        )

    def _mi(self, t_req_peak: float | None) -> ModelInput:
        return _make_mi(
            self._ZONES,
            self._SOURCES,
            dict.fromkeys(self._ZONES, 100.0),
            peak_demand_mw=np.array([100.0, 100.0]),
            t_req_peak=t_req_peak,
        )

    def _solve(
        self, t_req_peak: float | None
    ) -> tuple[Any, dict[str, dict[str, float]]]:
        """solve_investment 全链（① 典型日投资 LP；无峰值日下限）→
        (SolveResult, 逐源逐 zone 容量 {source: {zone: MW}})。"""
        result, model = solve_investment(
            self._config(),
            self._mi(t_req_peak),
            peak_day_model_input=None,
            solver_timeout_s=120,
            return_model=True,
        )
        assert result.status == "optimal", f"status={result.status}"
        return result, extract_dispatch(model).capacities

    @staticmethod
    def _cap(
        caps: dict[str, dict[str, float]], source: str, zone: str
    ) -> float:
        return caps.get(source, {}).get(zone, 0.0)

    def test_cold_peak_forces_high_temp_capacity(self) -> None:
        """极端冷日（t_req_peak=82.7 > medium 75）→ 高温源容量 ≥ 峰值×margin。

        基线（t_req_peak=None）electric 主导、coal≈0——**测试敏感度**：
        约束若惰性（1e9 x_capacity 陷阱 / t_req_peak 未透传 no-op），冷
        场景会 baseline 式解（coal=0）→ 本断言捕获而非假绿。
        """
        base_result, base_caps = self._solve(None)
        assert self._cap(base_caps, "coal_chp", "z1") < 1e-6, (
            "基线不应建 coal——否则场景对约束不敏感"
        )
        assert self._cap(base_caps, "electric_boiler", "z1") >= self._TARGET - 1e-6

        result, caps = self._solve(82.7)
        for z in self._ZONES:
            assert self._cap(caps, "coal_chp", z) >= self._TARGET - 1e-6, (
                f"zone {z}: 极端冷日高温源容量 < 峰值×margin——约束未绑定"
            )
        # 高温源 capex 更贵 → objective 严格大于无约束基线（绑定实证）
        assert result.objective > base_result.objective

    def test_warm_scenario_unchanged(self) -> None:
        """温和气候（t_req_peak=50 ≤ 全部源 t_max）→ 约束与 C1b 同界不绑定。

        可行集 = 全源 → 约束与 C1b 总量兜底逐字同界（同 peak×margin）→
        解不变：objective 与无约束基线一致、容量结构相同——向后兼容实证
        （约束存在但零影响）。
        """
        base_result, base_caps = self._solve(None)
        warm_result, warm_caps = self._solve(50.0)
        assert warm_result.objective == pytest.approx(
            base_result.objective, rel=1e-9
        )
        for z in self._ZONES:
            assert self._cap(warm_caps, "electric_boiler", z) == pytest.approx(
                self._cap(base_caps, "electric_boiler", z), abs=1e-6
            )
            assert self._cap(warm_caps, "coal_chp", z) < 1e-6

    def test_medium_threshold_gates_low_grade(self) -> None:
        """t_req_peak=60（medium 可行 / low 不可行）→ electric 出局、biomass 兜底。

        温度分级语义按阈值渐变（逐源排除，非全有全无）：55 < t_req_peak
        ≤ 75 → 可行 = coal+biomass；75 < t_req_peak ≤ 120 → 可行 = coal 仅。
        """
        _, caps = self._solve(60.0)
        for z in self._ZONES:
            assert self._cap(caps, "electric_boiler", z) < 1e-6, (
                f"zone {z}: low 级（55°C < t_req_peak=60）不应建容量"
            )
            assert self._cap(caps, "biomass_boiler", z) >= self._TARGET - 1e-6


class TestFuelCostResolution:
    """燃料成本解析回归测试——gas_chp / coal_boiler 不再免费（2026-08-20 修复）。

    beijing-north-001 的基准热源 ``gas_chp`` 此前因不在 ``_fuel_defaults``
    中而解析为 fuel_cost=0.0（免费燃料），导致运行 LP 目标值=0.0。
    同步发现 ``coal_boiler``（northern-small-001 启用）有相同问题。
    """

    def test_gas_chp_has_natural_gas_fuel_cost(self) -> None:
        """gas_chp 应解析为天然气成本（同 gas_boiler），非零。"""
        from thermanexus.optimization._base_model import (
            _is_grid_electric,
            _resolve_fuel_cost,
        )

        fuel_prices = {"coal": 120.0, "natural_gas": 300.0, "biomass": 200.0}
        fuel_defaults = {
            "coal_chp": fuel_prices["coal"],
            "coal_boiler": fuel_prices["coal"],
            "gas_chp": fuel_prices["natural_gas"],
            "gas_boiler": fuel_prices["natural_gas"],
            "biomass_boiler": fuel_prices["biomass"],
        }
        elec_price = 650.0
        # gas_chp 解析为天然气（非零、非电网）
        assert _resolve_fuel_cost("gas_chp", fuel_defaults, elec_price) == 300.0
        assert not _is_grid_electric("gas_chp")
        # coal_boiler 解析为煤（非零、非电网）
        assert _resolve_fuel_cost("coal_boiler", fuel_defaults, elec_price) == 120.0
        assert not _is_grid_electric("coal_boiler")
        # 克隆源继承父源燃料
        assert _resolve_fuel_cost("gas_chp_c0", fuel_defaults, elec_price) == 300.0

    def test_gas_chp_investment_objective_nonzero(self) -> None:
        """含 gas_chp 场景的投资 LP 目标值必须非零（燃料成本正确计入）。"""
        from thermanexus.optimization.investment import build_investment_model
        from thermanexus.optimization.solver import solve

        cfg = _DummyConfig(
            ["z1"],
            ["gas_chp", "gas_boiler"],
            [],
            solar_max_mw={"z1": 0.0},
        )
        mi = _make_mi(
            ["z1"],
            ["gas_chp", "gas_boiler"],
            {"z1": 50.0},
            peak_demand_mw=np.array([50.0]),
        )
        model = build_investment_model(cfg, mi)
        result = solve(model, objective="cost", solver_timeout_s=60)
        assert result.status == "optimal"
        assert result.objective > 0.0, (
            "gas_chp 燃料成本=0 → 目标值=0.0（免费燃料 bug）"
        )


class TestClampDegenerateCapacities:
    """clamp_degenerate_capacities 回归测试——CAPEX=0 时 x_new 退化的报告修复。"""

    def test_clamps_1e9_to_peak_dispatch(self) -> None:
        """退化值（1e9）被 clamp 到实际峰值调度。"""
        from thermanexus.optimization.solver import clamp_degenerate_capacities

        capacities = {
            "gas_chp": {"z1": 1e9, "z2": 1e9},
            "gas_boiler": {"z1": 5000.0},
        }
        dispatch = {
            "gas_chp": {"z1": [100.0, 3551.0, 200.0], "z2": [0.0, 50.0]},
            "gas_boiler": {"z1": [1000.0, 5000.0]},
        }
        clamped = clamp_degenerate_capacities(capacities, dispatch)
        # gas_chp 退化（1e9 >> peak 3551）→ clamp 到峰值
        assert clamped["gas_chp"]["z1"] == 3551.0
        assert clamped["gas_chp"]["z2"] == 50.0
        # gas_boiler 非退化（5000 < 1e8）→ 保持原值
        assert clamped["gas_boiler"]["z1"] == 5000.0

    def test_non_degenerate_unchanged(self) -> None:
        """非退化值（CAPEX 钉死的有穷值）不受影响。"""
        from thermanexus.optimization.solver import clamp_degenerate_capacities

        capacities = {"coal_chp": {"z1": 1234.5}}
        dispatch = {"coal_chp": {"z1": [100.0, 500.0]}}
        clamped = clamp_degenerate_capacities(capacities, dispatch)
        assert clamped["coal_chp"]["z1"] == 1234.5
