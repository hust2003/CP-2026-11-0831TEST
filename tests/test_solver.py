"""求解器封装的测试。"""

from typing import Any

import pyomo.environ as pyo
import pytest


def test_solver_result_dataclass():
    """SolveResult can be constructed with minimal fields."""
    from thermanexus.optimization.solver import SolveResult

    r = SolveResult(status="optimal", objective=42.0, solver_time_s=0.5)
    assert r.status == "optimal"
    assert r.objective == 42.0
    assert r.solver_time_s == 0.5
    assert r.slack_report is None
    assert r.dual_values is None


def test_solve_tiny_feasible_model():
    """solve() returns optimal on a trivial LP.

    Model has the Sets/Vars that build_cost_objective() expects
    (T, I, Z, x_out), making this a minimal end-to-end solver test.
    """
    from thermanexus.optimization.solver import solve

    m = pyo.ConcreteModel("solver_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["gas_boiler"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)

    m.fuel_cost = pyo.Param(m.I, initialize={"gas_boiler": 50})
    m.efficiency = pyo.Param(m.I, initialize={"gas_boiler": 0.90})
    m.electricity_price = pyo.Param(m.T, initialize={0: 500})

    # Attach a dummy _config for the objective builder
    class Econ:
        discount_rate = 0.05
        carbon_price_CNY_per_tCO2 = 0.0
        grid_emission_factor_tCO2_per_MWh = 0.5

    m._config = type("Cfg", (), {
        "economic": Econ(),
        "techno_economic": None,
    })()

    result = solve(m, objective="cost", solver_timeout_s=10)
    assert result.status == "optimal"
    assert result.objective is not None and result.objective >= 0
    assert result.solver_time_s > 0


def test_solve_reports_thermal_balance_duals():
    """dual IMPORT Suffix 求解前挂载——thermal_balance 对偶非空且等于边际成本。

    回归（2026-08-16 生产 bug）：``model.dual``（IMPORT 方向）在 solve()
    之后才创建 → HiGHS/appsi 回写对偶时 suffix 尚不存在 → dual_values 恒空
    （实证全库三档 duals.json min=max=0）。修复后：min 可行 LP 的
    thermal_balance 等式约束对偶 = 边际供热成本 |fuel_cost/η| = 50/0.9
    （容量 100 不紧，需求 10 全部由 gas_boiler 供给）。
    """
    from thermanexus.optimization.solver import solve

    m = pyo.ConcreteModel("solver_dual_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["gas_boiler"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)

    m.fuel_cost = pyo.Param(m.I, initialize={"gas_boiler": 50.0})
    m.efficiency = pyo.Param(m.I, initialize={"gas_boiler": 0.90})
    m.electricity_price = pyo.Param(m.T, initialize={0: 0.0})
    m.demand = pyo.Param(m.T, m.Z, initialize={(0, "z1"): 10.0})  # MW

    def _cap_rule(m_: pyo.ConcreteModel, t: object, i: object, z: object) -> object:
        return m_.x_out[t, i, z] <= 100.0  # 容量不紧 → 平衡对偶 = 边际成本

    m.capacity_limit = pyo.Constraint(m.T, m.I, m.Z, rule=_cap_rule)

    def _balance_rule(m_: pyo.ConcreteModel, t: object, z: object) -> object:
        return sum(m_.x_out[t, i, z] for i in m_.I) == m_.demand[t, z]

    m.thermal_balance = pyo.Constraint(m.T, m.Z, rule=_balance_rule)

    class Econ:
        discount_rate = 0.05
        carbon_price_CNY_per_tCO2 = 0.0
        grid_emission_factor_tCO2_per_MWh = 0.5

    m._config = type("Cfg", (), {
        "economic": Econ(),
        "techno_economic": None,
    })()

    result = solve(m, objective="cost", solver_timeout_s=30)
    assert result.status == "optimal"
    # 修复前 dual_values 恒 None（suffix 后挂）；修复后非空
    assert result.dual_values is not None and len(result.dual_values) > 0
    # 等式约束对偶绝对值 = 边际供热成本（符号随求解器约定，不断言方向）。
    # key 格式为提取循环的 ``f"{c.name}[{idx}]"``（idx 为原始索引 repr），
    # 只按前缀匹配，不依赖具体索引串。
    dual = next(
        (v for k, v in result.dual_values.items() if k.startswith("thermal_balance[")),
        None,
    )
    assert dual is not None
    assert abs(dual) == pytest.approx(50.0 / 0.9, rel=1e-6)


def test_solve_infeasible_model_reports_slacks():
    """solve() 对 infeasible 模型返回非空 slack_report（含候选名单兜底）。"""
    from thermanexus.optimization.solver import solve

    m = pyo.ConcreteModel("solver_infeasible")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["gas_boiler"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)

    # demand=100 但容量=50 → capacity_limit 必然违例，LP 不可行
    m.x_capacity = pyo.Param(m.I, m.Z, initialize={(("gas_boiler", "z1")): 50.0})
    m.demand = pyo.Param(m.T, m.Z, initialize={(0, "z1"): 100.0})

    def _cap_rule(m_: pyo.ConcreteModel, t: object, i: object, z: object) -> object:
        return m_.x_out[t, i, z] <= m_.x_capacity[i, z]

    m.capacity_limit = pyo.Constraint(m.T, m.I, m.Z, rule=_cap_rule)

    def _balance_rule(m_: pyo.ConcreteModel, t: object, z: object) -> object:
        return sum(m_.x_out[t, i, z] for i in m_.I) == m_.demand[t, z]

    m.thermal_balance = pyo.Constraint(m.T, m.Z, rule=_balance_rule)

    class Econ:
        discount_rate = 0.05
        carbon_price_CNY_per_tCO2 = 0.0
        grid_emission_factor_tCO2_per_MWh = 0.5

    m._config = type("Cfg", (), {
        "economic": Econ(),
        "techno_economic": None,
    })()

    result = solve(m, objective="cost", solver_timeout_s=10)
    assert result.status == "infeasible"
    # 无原始解 → 兜底候选名单必须非空，key 为组件名格式
    assert result.slack_report is not None and len(result.slack_report) > 0
    assert any("capacity_limit" in k or "thermal_balance" in k
               for k in result.slack_report)


def test_solve_defaults_to_highs_ipm(monkeypatch):
    """solve() 创建的 appsi_highs 必须注入 HiGHS IPM 选项（内点法默认）。

    HiGHS dual simplex 对投资 LP 家族退化病态（容量默认 1e9 + SOS2 造价表
    1e8 → 矩阵范围 ~2e10，~27k 持续不可行性循环）；IPM 收敛后 HiGHS 自动
    simplex cleanup 得基解（脚本层实证 xian 1420s→248s、chengdu 超时→512s，
    目标值与 simplex 一致）。此处断言选项而非求解路径——不改动点逻辑。
    """
    from thermanexus.optimization.solver import solve

    captured: list[Any] = []
    orig_factory = pyo.SolverFactory

    def _factory(name: str, *args: Any, **kwargs: Any) -> Any:
        solver = orig_factory(name, *args, **kwargs)
        if name == "appsi_highs":
            captured.append(solver)
        return solver

    monkeypatch.setattr(pyo, "SolverFactory", _factory)

    m = pyo.ConcreteModel("solver_ipm_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["gas_boiler"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)

    m.fuel_cost = pyo.Param(m.I, initialize={"gas_boiler": 50})
    m.efficiency = pyo.Param(m.I, initialize={"gas_boiler": 0.90})
    m.electricity_price = pyo.Param(m.T, initialize={0: 500})

    class Econ:
        discount_rate = 0.05
        carbon_price_CNY_per_tCO2 = 0.0
        grid_emission_factor_tCO2_per_MWh = 0.5

    m._config = type("Cfg", (), {
        "economic": Econ(),
        "techno_economic": None,
    })()

    result = solve(m, objective="cost", solver_timeout_s=10)
    assert result.status == "optimal"
    assert captured, "solve() 应通过 pyo.SolverFactory 创建 appsi_highs"
    assert captured[0].options.get("solver") == "ipm"
    # IPM 多核（54/100-zone 大规模城市 10min 目标杠杆；simplex 不设）
    assert captured[0].options.get("threads") == 8


# ---------------------------------------------------------------------------
# S10 T1: 未年化 CAPEX / 分年 OPEX 现金流字段（财务指标数据源契约）
# ---------------------------------------------------------------------------


def _finance_config() -> Any:
    """S10 T1 测试用配置存根——真实 SourceParams/StorageParams + 经济参数。

    手算锚点（折扣率 5%）：
    - ``_crf(0.05, 20)`` ≈ 0.0802426（gas_boiler，寿命 20 年）
    - ``_crf(0.05, 25)`` ≈ 0.0709525（water_tank，寿命 25 年）
    - ``_crf(0.05, 30)`` ≈ 0.0650514（管网，寿命 30 年——network 默认）
    """
    from contracts import SourceParams, StorageParams

    class Econ:
        discount_rate = 0.05
        carbon_price_CNY_per_tCO2 = 0.0
        grid_emission_factor_tCO2_per_MWh = 0.0

    class Network:
        pump_efficiency = 0.72
        pipe_lifetime_years = 30

    class Spatial:
        network = Network()

    te = type("TE", (), {
        "source_params": {
            "gas_boiler": SourceParams(
                name="gas_boiler", capex_CNY_per_kW=1000.0, lifetime_years=20,
            ),
            "air_source_hp": SourceParams(
                name="air_source_hp", capex_CNY_per_kW=2000.0, lifetime_years=15,
            ),
        },
        "storage_params": {
            "water_tank": StorageParams(
                name="water_tank", capex_CNY_per_kWh=50.0, lifetime_years=25,
            ),
        },
    })()
    return type("Cfg", (), {
        "economic": Econ(),
        "techno_economic": te,
        "spatial": Spatial(),
        "optimization": None,
    })()


def test_solve_result_finance_fields_default_none():
    """S10 T1: 财务字段默认 None——operation LP / 最小模型不破坏既有消费者。"""
    from thermanexus.optimization.solver import SolveResult

    r = SolveResult(status="optimal", objective=42.0, solver_time_s=0.5)
    assert r.capex_source_CNY is None
    assert r.capex_pipe_CNY is None
    assert r.capex_storage_CNY is None
    assert r.capex_CNY is None
    assert r.opex_annual_CNY is None
    assert r.crf_source is None
    assert r.crf_pipe is None
    assert r.crf_storage is None


def test_finance_columns_hand_computed():
    """S10 T1: 手算未年化 CAPEX 三桶 + CRF 反算年化一致（源/储热/管径）。

    手算锚点（折扣率 5%）：crf(0.05,20) ≈ 0.0802426、crf(0.05,25) ≈ 0.0709525、
    crf(0.05,30) ≈ 0.0650514（管网默认寿命 30 年）。年化源 CAPEX =
    1000 CNY/kW × 0.0802426 × 100 MW × 1000 ≈ 8.024e6 CNY。
    """
    from thermanexus.optimization._base_model import _crf
    from thermanexus.optimization.solver import _finance_columns

    m = pyo.ConcreteModel("finance_hand")
    m.I = pyo.Set(initialize=["gas_boiler", "air_source_hp"])
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["water_tank"])
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new["gas_boiler", "z1"].fix(100.0)   # 100 MW
    m.x_new["air_source_hp", "z1"].fix(0.0)  # 不投资
    m.storage_cap = pyo.Param(
        m.S, m.Z, initialize={(("water_tank", "z1")): 500.0},  # 500 MWh
    )

    cfg = _finance_config()
    # 手算：capex = 1000 CNY/kW × 100 MW × 1000 = 1e8 CNY；年化 = 1e8 × crf20
    crf20 = _crf(0.05, 20)
    ann_source = 1.0e8 * crf20
    fc = _finance_columns(m, cfg, objective=ann_source, pipe_capex_annualized=802_426.0)
    assert fc is not None
    assert fc.capex_source_CNY == pytest.approx(1.0e8, rel=1e-9)
    # CRF 反算：crf_source × capex_source == 年化源 CAPEX
    assert fc.crf_source == pytest.approx(crf20, rel=1e-9)
    assert fc.capex_source_CNY * fc.crf_source == pytest.approx(ann_source, rel=1e-9)
    # 储热：500 MWh × 50 CNY/kWh × 1000 = 2.5e7 CNY
    assert fc.capex_storage_CNY == pytest.approx(2.5e7, rel=1e-9)
    assert fc.crf_storage == pytest.approx(_crf(0.05, 25), rel=1e-9)
    assert fc.capex_storage_CNY * fc.crf_storage == pytest.approx(
        2.5e7 * _crf(0.05, 25), rel=1e-9,
    )
    # 管径：年化 802426 / crf(0.05, 30) → 未年化
    assert fc.crf_pipe == pytest.approx(_crf(0.05, 30), rel=1e-9)
    assert fc.capex_pipe_CNY == pytest.approx(802_426.0 / _crf(0.05, 30), rel=1e-9)
    # OPEX：objective − 年化 CAPEX 项（本模型无 SOS2 变量/管网扩展 → 0）
    assert fc.opex_annual_CNY == pytest.approx(0.0, abs=1e-6)
    # 不投资的源（air_source_hp）不计入
    assert fc.capex_source_CNY == pytest.approx(1.0e8, rel=1e-9)


def test_finance_columns_no_x_new_returns_none():
    """S10 T1: 无 x_new（运行 LP/MPC）→ 财务字段 None（回退不破坏消费者）。"""
    from thermanexus.optimization.solver import _finance_columns

    m = pyo.ConcreteModel("finance_no_inv")
    m.I = pyo.Set(initialize=["gas_boiler"])
    m.Z = pyo.Set(initialize=["z1"])
    m.x_out = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)

    assert _finance_columns(m, _finance_config(), objective=1.0, pipe_capex_annualized=None) is None


def test_solve_finance_fields_reconcile_with_objective():
    """S10 T1: 真实求解后——objective = opex_annual + crf_source × capex_source（反算一致）。

    手算：x_new 固定 100 MW → 年化源 CAPEX = 1000 × crf(0.05,20) × 100000
    ≈ 8.024e6 CNY；demand 10 MW → 燃料 OPEX = 50/0.9 × 10 = 555.56 CNY。
    objective = 年化源 CAPEX + 555.56；opex_annual = 555.56。
    """
    from thermanexus.optimization._base_model import _crf
    from thermanexus.optimization.solver import solve

    m = pyo.ConcreteModel("solver_finance_reconcile")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["gas_boiler"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new["gas_boiler", "z1"].fix(100.0)  # MW

    m.fuel_cost = pyo.Param(m.I, initialize={"gas_boiler": 50.0})
    m.efficiency = pyo.Param(m.I, initialize={"gas_boiler": 0.90})
    m.electricity_price = pyo.Param(m.T, initialize={0: 0.0})
    m.demand = pyo.Param(m.T, m.Z, initialize={(0, "z1"): 10.0})  # MW

    def _cap_rule(m_: pyo.ConcreteModel, t: object, i: object, z: object) -> object:
        return m_.x_out[t, i, z] <= m_.x_new[i, z]

    m.capacity_limit = pyo.Constraint(m.T, m.I, m.Z, rule=_cap_rule)

    def _balance_rule(m_: pyo.ConcreteModel, t: object, z: object) -> object:
        return sum(m_.x_out[t, i, z] for i in m_.I) == m_.demand[t, z]

    m.thermal_balance = pyo.Constraint(m.T, m.Z, rule=_balance_rule)

    m._config = _finance_config()

    result = solve(m, objective="cost", solver_timeout_s=30)
    assert result.status == "optimal"
    assert result.capex_source_CNY == pytest.approx(1.0e8, rel=1e-9)
    assert result.capex_CNY == pytest.approx(1.0e8, rel=1e-9)
    assert result.capex_storage_CNY is None  # 无 storage_cap → 不报储热
    assert result.capex_source_CNY * result.crf_source == pytest.approx(
        1.0e8 * _crf(0.05, 20), rel=1e-9,
    )
    assert result.opex_annual_CNY == pytest.approx(50.0 / 0.9 * 10.0, rel=1e-9)
    assert result.objective == pytest.approx(
        result.opex_annual_CNY + result.capex_source_CNY * result.crf_source,
        rel=1e-9,
    )


def test_solve_solver_method_simplex_overrides_default(monkeypatch):
    """solve(solver_method="simplex") 注入 HiGHS simplex 选项（MPC 小 LP 路径）。

    默认是 IPM（投资/运行大 LP 快 5-10 倍）；MPC 每步小 LP 在 IPM 下
    0.502-0.566s 贴线 0.5s 指标，simplex 0.484s 更快且留余量——故 MPC
    调用处显式传 "simplex"。此处断言选项而非求解路径——不改动点逻辑。
    """
    from thermanexus.optimization.solver import solve

    captured: list[Any] = []
    orig_factory = pyo.SolverFactory

    def _factory(name: str, *args: Any, **kwargs: Any) -> Any:
        solver = orig_factory(name, *args, **kwargs)
        if name == "appsi_highs":
            captured.append(solver)
        return solver

    monkeypatch.setattr(pyo, "SolverFactory", _factory)

    m = pyo.ConcreteModel("solver_method_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z1"])
    m.I = pyo.Set(initialize=["gas_boiler"])
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)

    m.fuel_cost = pyo.Param(m.I, initialize={"gas_boiler": 50})
    m.efficiency = pyo.Param(m.I, initialize={"gas_boiler": 0.90})
    m.electricity_price = pyo.Param(m.T, initialize={0: 500})

    class Econ:
        discount_rate = 0.05
        carbon_price_CNY_per_tCO2 = 0.0
        grid_emission_factor_tCO2_per_MWh = 0.5

    m._config = type("Cfg", (), {
        "economic": Econ(),
        "techno_economic": None,
    })()

    result = solve(m, objective="cost", solver_timeout_s=10, solver_method="simplex")
    assert result.status == "optimal"
    assert captured, "solve() 应通过 pyo.SolverFactory 创建 appsi_highs"
    assert captured[0].options.get("solver") == "simplex"
    # 统一 threads=8：HiGHS 全局调度器尺寸一致性硬约束（simplex 设线程实测
    # median 7.7ms vs 不设 9.6ms，2026-08-11）
    assert captured[0].options.get("threads") == 8


def test_finance_columns_existing_first_offsets_sunk_capex():
    """B2: existing_first 下既有容量沉没——报告 CAPEX 抵扣 existing（x_new −
    existing），OPEX 仍按 objective 全额口径（ann_full 提取，不受沉没抵扣
    影响）。手算：150 MW = 既有 100 + 补缺 50 → capex 只计 50 MW。"""
    from thermanexus.optimization._base_model import _crf
    from thermanexus.optimization.solver import _finance_columns

    m = pyo.ConcreteModel("finance_existing_first")
    m.I = pyo.Set(initialize=["gas_boiler"])
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["water_tank"])
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new["gas_boiler", "z1"].fix(150.0)  # MW
    m.storage_cap = pyo.Param(m.S, m.Z, initialize={("water_tank", "z1"): 0.0})

    class Zone:
        id = "z1"
        existing_sources = {"gas_boiler": 100.0}

    class Spatial:
        zones = [Zone()]

    class Opt:
        existing_first = True

    cfg = _finance_config()
    cfg.spatial = Spatial()
    cfg.optimization = Opt()

    crf20 = _crf(0.05, 20)
    ann_full = 1000.0 * crf20 * 150.0 * 1000.0  # objective 同口径（全额年化）
    fc = _finance_columns(m, cfg, objective=ann_full, pipe_capex_annualized=None)
    assert fc is not None
    # 报告 CAPEX 只含补缺 50 MW：1000 CNY/kW × 50 MW × 1000 = 5e7 CNY
    assert fc.capex_source_CNY == pytest.approx(5.0e7, rel=1e-9)
    # OPEX = objective − ann_full（全额） = 0——沉没抵扣不污染 OPEX
    assert fc.opex_annual_CNY == pytest.approx(0.0, abs=1e-6)


def test_finance_columns_existing_first_without_flag_full_capex():
    """B2 回归：无 existing_first 标志 → 既有源不抵扣（全额 CAPEX，现行为）。"""
    from thermanexus.optimization._base_model import _crf
    from thermanexus.optimization.solver import _finance_columns

    m = pyo.ConcreteModel("finance_no_flag")
    m.I = pyo.Set(initialize=["gas_boiler"])
    m.Z = pyo.Set(initialize=["z1"])
    m.S = pyo.Set(initialize=["water_tank"])
    m.x_new = pyo.Var(m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_new["gas_boiler", "z1"].fix(150.0)
    m.storage_cap = pyo.Param(m.S, m.Z, initialize={("water_tank", "z1"): 0.0})

    cfg = _finance_config()  # 无 optimization 属性 → existing_first False
    crf20 = _crf(0.05, 20)
    ann_full = 1000.0 * crf20 * 150.0 * 1000.0
    fc = _finance_columns(m, cfg, objective=ann_full, pipe_capex_annualized=None)
    assert fc is not None
    assert fc.capex_source_CNY == pytest.approx(1.5e8, rel=1e-9)


def test_solve_accepts_threads_override(monkeypatch) -> None:
    """threads 参数向后兼容：默认 None → _IPM_THREADS，显式传入则覆盖。

    注（环境实证）：HiGHS 全局线程池在进程内切换 IPM threads 值后，后续
    求解以 termination=unknown 失败——故端到端 optimal 断言只用与前置测试
    一致的 threads=8（不切换）；覆盖/默认回退经 solver 选项断言（选项在
    求解前写入，穿透逻辑确定性，与 test_solve_defaults_to_highs_ipm 同款
    捕获模式）。profiling runner 每进程固定一个 threads 值（sbatch 数组），
    不受此切换限制影响。
    """
    import thermanexus.optimization.solver as solver_mod
    from thermanexus.optimization.solver import solve

    captured: list[Any] = []
    orig_factory = pyo.SolverFactory

    def _factory(name: str, *args: Any, **kwargs: Any) -> Any:
        solver = orig_factory(name, *args, **kwargs)
        if name == "appsi_highs":
            captured.append(solver)
        return solver

    monkeypatch.setattr(pyo, "SolverFactory", _factory)

    original = solver_mod._IPM_THREADS
    try:
        solver_mod._IPM_THREADS = 1  # 默认路径（无 threads 参数）应落到 1
        m = pyo.ConcreteModel("solver_threads_test")
        m.T = pyo.Set(initialize=[0])
        m.Z = pyo.Set(initialize=["z1"])
        m.I = pyo.Set(initialize=["gas_boiler"])
        m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)

        m.fuel_cost = pyo.Param(m.I, initialize={"gas_boiler": 50})
        m.efficiency = pyo.Param(m.I, initialize={"gas_boiler": 0.90})
        m.electricity_price = pyo.Param(m.T, initialize={0: 500})

        class Econ:
            discount_rate = 0.05
            carbon_price_CNY_per_tCO2 = 0.0
            grid_emission_factor_tCO2_per_MWh = 0.5

        m._config = type("Cfg", (), {
            "economic": Econ(),
            "techno_economic": None,
        })()

        # 显式覆盖：threads=8（与进程内既有 IPM 状态一致）→ 端到端 optimal
        r = solve(m, objective="cost", solver_timeout_s=60, threads=8)
        assert r.status == "optimal"
        assert captured, "solve() 应通过 pyo.SolverFactory 创建 appsi_highs"
        assert captured[-1].options.get("threads") == 8  # 显式覆盖 _IPM_THREADS
        # 默认回退：无 threads 参数 → _IPM_THREADS（1）——选项层断言
        solve(m, objective="cost", solver_timeout_s=60)
        assert captured[-1].options.get("threads") == 1
    finally:
        solver_mod._IPM_THREADS = original


# ---------------------------------------------------------------------------
# 定径不动点 × 管容硬限交互（2026-08-08）：迭代 0 infeasible 直出
# ---------------------------------------------------------------------------


class _Pipe:
    """最小 PipeDef 存根（与 test_optimization/test_pipe_flow.py 同款）。"""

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


def _make_investment_sos2_model() -> pyo.ConcreteModel:
    """最小投资 LP 模型：P_new 硬管容（pipe_flow 工厂）+ SOS2 定径组件。

    构造模式复用 test_optimization/test_pipe_flow.py 的
    test_investment_p_new_hard_capacity_dn1600——``_active_constraints`` 含
    "peak_demand" → ``_pipe_flow`` 判定为投资 LP，P_new 走 DN1600 最大档
    硬限（Task 1 根治）。SOS2 组件只取 ``_solve_pipe_cost_fixed_point``
    消费面（路由判定 + 目标项），迭代 0 即 infeasible → 定径/收敛不可达。
    """
    from thermanexus.optimization.constraints._registry import CONSTRAINT_REGISTRY
    from thermanexus.physics.piecewise import PiecewiseLinear1D

    m = pyo.ConcreteModel("sos2_pipe_cap_test")
    m.T = pyo.Set(initialize=[0])
    m.Z = pyo.Set(initialize=["z_a", "z_b"])
    m.I = pyo.Set(initialize=["src"])
    m.S = pyo.Set(initialize=[])
    m.P = pyo.Set(initialize=[0])
    m._pipe_defs = [_Pipe("z_a", "z_b")]  # P_new（is_existing=False）
    m.x_out = pyo.Var(m.T, m.I, m.Z, domain=pyo.NonNegativeReals)
    m.x_charge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.x_discharge = pyo.Var(m.T, m.S, m.Z, domain=pyo.NonNegativeReals)
    m.q_plus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    m.q_minus = pyo.Var(m.T, m.P, domain=pyo.NonNegativeReals)
    m.w_p = pyo.Var(m.P, domain=pyo.NonNegativeReals)
    m.demand = pyo.Param(
        m.T, m.Z, initialize={(0, "z_a"): 0.0, (0, "z_b"): 0.0}
    )
    m._active_constraints = ["peak_demand"]  # 投资 LP 标记 → P_new 硬管容
    import thermanexus.optimization.constraints._pipe_flow  # noqa: F401

    CONSTRAINT_REGISTRY["pipe_flow"](m, None, None)  # config=None → ΔT=30 fallback
    assert hasattr(m, "pipe_capacity")  # Task 1 根治：P_new 在硬约束集合内

    # SOS2 定径组件（_solve_pipe_cost_fixed_point 消费面）——3 断点 2 段，
    # z 仅需非空索引（迭代 0 即 infeasible，回退链/定径逻辑不可达）
    n_pts = 3
    w_pts = [0.0, 500.0, 1000.0]
    m.add_component(
        "_pipe_sos2_segment_0",
        pyo.Var(range(n_pts - 2), domain=pyo.Binary),
    )
    m._pipe_sos2_capex = pyo.Var([0], domain=pyo.NonNegativeReals)
    m._pipe_sos2_pump = pyo.Var([0], domain=pyo.NonNegativeReals)
    m._pipe_sos2_table = {
        0: (
            PiecewiseLinear1D(breakpoints=w_pts, values=[0.0, 1e6, 2e6]),
            PiecewiseLinear1D(breakpoints=w_pts, values=[0.0, 1e3, 2e3]),
        )
    }

    # 目标构建所需的最小 _config（同 test_solve_tiny_feasible_model；
    # electricity_price 供 pipe_pump_coefs 泵耗项——本模型含 q_plus/_pipe_defs）
    class Econ:
        discount_rate = 0.05
        carbon_price_CNY_per_tCO2 = 0.0
        grid_emission_factor_tCO2_per_MWh = 0.5
        electricity_price_CNY_per_MWh = 500.0

    m._config = type("Cfg", (), {
        "economic": Econ(),
        "techno_economic": None,
    })()
    return m


def test_clamp_degenerate_capacities_clamps_1e9_to_peak() -> None:
    """clamp_degenerate_capacities() 将退化容量（1e9）钳位到实际峰值。

    当 scenario 缺 techno_economic 时，投资 LP 无 CAPEX 项 → x_new 停在默认
    上界 1e9 MW（无意义报告值）。钳位后用 max_t(x_out) 替代——最小可行容量。
    """
    from thermanexus.optimization.solver import clamp_degenerate_capacities

    capacities = {
        "gas_chp": {"z1": 1e9, "z2": 50.0},  # z1 退化、z2 有限
        "coal_boiler": {"z1": 1e9},  # 全退化
    }
    dispatch = {
        "gas_chp": {"z1": [10.0, 20.0, 15.0], "z2": [30.0, 25.0]},
        "coal_boiler": {"z1": [5.0, 8.0, 12.0]},
    }

    clamped = clamp_degenerate_capacities(capacities, dispatch)

    # gas_chp/z1: 1e9 > 1e8 且有 dispatch → 钳位到峰值 20.0
    assert clamped["gas_chp"]["z1"] == 20.0
    # gas_chp/z2: 50.0 < 1e8 → 保持原值
    assert clamped["gas_chp"]["z2"] == 50.0
    # coal_boiler/z1: 1e9 > 1e8 且有 dispatch → 钳位到峰值 12.0
    assert clamped["coal_boiler"]["z1"] == 12.0


def test_clamp_degenerate_capacities_empty_dispatch_preserves_cap() -> None:
    """dispatch 为空列表时保持原容量（避免 max() 空序列报错）。"""
    from thermanexus.optimization.solver import clamp_degenerate_capacities

    capacities = {"gas_chp": {"z1": 1e9}}
    dispatch = {"gas_chp": {"z1": []}}  # 空时序

    clamped = clamp_degenerate_capacities(capacities, dispatch)
    # 空 dispatch → peak 不存在 → 保持原值 1e9
    assert clamped["gas_chp"]["z1"] == 1e9


def test_fixed_point_iter0_infeasible_returns_directly() -> None:
    """管容硬限下迭代 0（松弛）即 infeasible → 直出 infeasible，M1 链不误判。

    投资 LP 的 P_new 管容硬约束（最大档 DN1600，_pipe_flow.py）使超限模型
    在**迭代 0（松弛）即 infeasible**——M1 回退链（z 固定后 infeasible 才
    触发）对其无效也不应触发；``_solve_pipe_cost_fixed_point`` 的
    ``if prev is None: return result`` 分支直出 infeasible（2026-08-08
    spec F6）。断言 status 与 termination_condition 双口径。
    """
    from contracts import v_max_dual_index, vel_cap_mw
    from thermanexus.optimization.solver import solve

    m = _make_investment_sos2_model()
    dn1600_cap = vel_cap_mw(1.6, v_max_dual_index(1.6), delta_t=30.0)
    m.q_plus[0, 0].fix(dn1600_cap + 50.0)  # 超 DN1600 最大档 → 硬约束违例

    result = solve(m, objective="cost", solver_timeout_s=30)
    assert result.status == "infeasible"
    assert result.termination_condition == "infeasible"
