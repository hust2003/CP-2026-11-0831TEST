"""目标函数构建器——成本和排放。

在求解器调用前由 ``solve()`` 调用。每个构建器将
任何现有的 ``model.objective`` 替换为新的 Pyomo Objective。

成本目标包含：

1. 年化 CAPEX：对所有投资决策热源求和 ``crf * capex * x_new[i,z]``
   （仅在存在 ``x_new`` 的投资 LP 中生效）。

2. 燃料 OPEX：对所有时间步、热源和 zone 求和
   ``fuel_cost[i] / efficiency[i] * x_out[t,i,z]``。

3. 电力 OPEX：含分时电价的总电网净购电成本。

4. 碳税：当碳价生效时，对总排放量（直接燃料排放加上
   电网购电排放）按碳价计征，依据 ``emission_factor`` 和 ``x_out``
   内联计算。

5. 调度波动惩罚：``penalty * |x_out[t,i,z] - x_out[t-1,i,z]|^2``
   （二次型），用于抑制频繁爬坡。从
   ``config.optimization.dispatch_variation_penalty`` 读取；0.0 则禁用。
   如需纯 LP 求解器，L1 分段线性化推迟至 Sprint 4。

6. 管网（S1 T4，spec §3.3）：
   - **对向流互补正则**：``w_reg · Σ_p,t L_p·(q⁺_p,t + q⁻_p,t)``，
     w_reg = 1e-3 CNY/(m·MW·h)，**不乘 _operating_scale**（P2-10）；
   - **管径 CAPEX + 泵耗年成本（SOS2 双列表，仅投资 LP P_new）**：
     ``Σ_{p∈P_new} (_pipe_sos2_capex[p] + _pipe_sos2_pump[p])``——
     λ 邻接的断点插值（capex 年化 CRF + pump 年化 H_equiv），由
     ``constraints/_pipe_cost.py`` 工厂构造；
   - **泵耗运行口径（闭式，P0-2）**：``Σ_t s·price_elec_avg·Σ_p
     (q⁺+q⁻)_p,t·coef_p``，``coef_p = ΔP_p/(ρ·cp·ΔT·η_pump)`` 为场景管径
     常数——投资 LP 仅 P_old（P2-16：存量管也含），运行 LP 全管。

排放目标将直接燃料排放和电网购电排放汇总为单一 tCO2 总量——
管网相关项（正则/造价/泵耗）只进 cost 目标（§3.3，Pareto 下 q± 无正则
的退化解可接受，P2-20 注记）。

参考文献
----------
- ``docs/superpowers/plans/2026-06-19-optimization-plan.md`` Task 14
- ``docs/design/interface-contracts.md`` 第 3 节
- ``thermanexus/optimization/CLAUDE.md`` D31（模型构建 / 目标分离）
- ``docs/superpowers/specs/2026-08-05-s1-pipe-flow-optimization-spec.md`` §3.3
"""

import contextlib
from datetime import date

import pyomo.environ as pyo

from contracts import Config, HeatingSeason
from thermanexus.optimization._base_model import _crf, _is_grid_electric
from thermanexus.optimization.constraints._pipe_cost import (
    _W_REG_CNY_PER_M_MWH,
    pipe_pump_coefs_mw_per_mw,
)


def _season_days(heating_season: HeatingSeason | None) -> int | None:
    """Length of the heating season in days (inclusive).

    Parses ``HeatingSeason(start='MM-DD', end='MM-DD')`` using the
    non-leap anchor year 2001; a season spanning the year boundary (e.g.
    11-01 → 03-31) counts days across it.  Returns ``None`` when the
    season cannot be parsed (minimal test configs).
    """
    if heating_season is None:
        return None
    start = getattr(heating_season, "start", None)
    end = getattr(heating_season, "end", None)
    if not start or not end:
        return None
    try:
        sm, sd = (int(p) for p in start.split("-"))
        em, ed = (int(p) for p in end.split("-"))
    except ValueError:
        return None
    d0 = date(2001, sm, sd)
    d1 = date(2001, em, ed)
    if d1 < d0:
        d1 = date(2002, em, ed)
    return (d1 - d0).days + 1


def _operating_scale(
    model: pyo.ConcreteModel, config: Config | None
) -> list[float] | None:
    """Per-timestep season-scaling factor for typical-day models.

    The investment LP runs on clustered typical days (``T`` = 12 × 24h)
    while CAPEX is annualised, so operating costs must be scaled to the
    full season: ``cluster_weights[day] × season_days`` per hour.

    Returns ``None`` (no scaling) for full-chronology models and minimal
    test configs — the caller then uses 1.0 per timestep.  This is the
    mirror of the seasonal-storage SOC linking in ``_seasonal_storage.py``,
    which advances ``w_k × 24h`` between typical days.
    """
    if not hasattr(model, "cluster_weights"):
        return None
    n_weights = len(model.cluster_weights)
    if n_weights == 0 or len(model.T) % n_weights != 0:
        return None
    steps_per_day = len(model.T) // n_weights
    if steps_per_day != 24:
        return None
    temporal = getattr(config, "temporal", None)
    season = getattr(temporal, "heating_season", None) if temporal is not None else None
    days = _season_days(season)
    if days is None:
        return None
    w = [pyo.value(model.cluster_weights[k]) for k in model.cluster_weights]
    return [w[t // steps_per_day] * days for t in model.T]


def _capex_annualised(config: Config | None) -> dict[str, float]:
    """Pre-compute annualised CAPEX per source technology [CNY/(kW*year)].

    Returns an empty dict when ``config.techno_economic`` is ``None``
    (e.g. in minimal tests that do not load the technology catalogue).
    """
    if config is None or config.techno_economic is None:
        return {}
    r = config.economic.discount_rate
    result: dict[str, float] = {}
    for tech_id, params in config.techno_economic.source_params.items():
        ann = params.capex_CNY_per_kW * _crf(r, params.lifetime_years)
        result[tech_id] = ann
    return result


def _storage_capex_annualised(config: Config | None) -> dict[str, float]:
    """Pre-compute annualised CAPEX per storage technology [CNY/(MWh*year)].

    Conversion pinned (S6 spec P2-1): the catalogue stores CAPEX in
    CNY/kWh while ``x_new_storage`` is in MWh — multiply by 1000.  The
    capital recovery factor comes from the shared ``_crf`` with the
    scenario discount rate.

    Returns an empty dict when ``config.techno_economic`` is ``None``
    (e.g. in minimal tests that do not load the technology catalogue).
    """
    if config is None or config.techno_economic is None:
        return {}
    r = config.economic.discount_rate
    result: dict[str, float] = {}
    # getattr 守卫：最小测试夹具可能只有 source_params（无 storage_params）。
    storage_params = getattr(config.techno_economic, "storage_params", {})
    for tech_id, params in storage_params.items():
        ann = params.capex_CNY_per_kWh * 1000.0 * _crf(r, params.lifetime_years)
        result[tech_id] = ann
    return result


def build_cost_objective(
    model: pyo.ConcreteModel, config: Config | None
) -> None:
    """Set ``model.objective`` to total annualised cost [CNY].

    Terms::

        CAPEX      sum_i ann(i) * x_new[i,z]
        OPEX_fuel  sum_{t,i,z} fuel_cost[i] / eff[i] * x_out[t,i,z]
        OPEX_elec  sum_t price[t] * (x_grid_import[t] - x_grid_export[t])
        Carbon     carbon_price * emission_total

    The CAPEX term is only active in the investment LP (when ``x_new``
    exists).  Electricity and carbon terms are only active when the
    corresponding grid and emission variables exist on the model.

    Parameters
    ----------
    model : pyo.ConcreteModel
        Pyomo model with Sets ``T``, ``I``, ``Z``, Var ``x_out``, and
        Params ``fuel_cost``, ``efficiency``, ``electricity_price``.
    config : Config
        Scenario configuration providing ``economic`` and (optionally)
        ``techno_economic`` sub-configs.
    """
    capex_ann = _capex_annualised(config)
    storage_capex_ann = _storage_capex_annualised(config)
    if config is None:
        carbon_price = 0.0
        grid_ef = 0.0
    else:
        carbon_price = config.economic.carbon_price_CNY_per_tCO2
        grid_ef = config.economic.grid_emission_factor_tCO2_per_MWh

    # -- Dispatch variation penalty (Sprint 3) -------------------------------
    # Quadratic penalty on |x_out[t] - x_out[t-1]|^2 to discourage rapid
    # cycling in LP dispatch.  HiGHS handles the QP natively.  L1 piecewise
    # linearisation deferred to Sprint 4 if an LP-only solver is needed.
    opt_cfg = getattr(config, "optimization", None)
    disp_penalty = (
        getattr(opt_cfg, "dispatch_variation_penalty", 0.0)
        if opt_cfg is not None
        else 0.0
    )
    # 以电定热调峰补偿单价（2026-08-09，批次 0.1.40）：供热系统作为电力
    # 系统柔性资源——高峰窗口储热放电按此单价计收益（负成本项）。
    comp = (
        getattr(config.economic, "peak_shaving_compensation_CNY_per_MWh", 0.0)
        if config is not None
        else 0.0
    )

    def _cost_rule(m: pyo.ConcreteModel) -> object:
        total = 0.0
        scale = _operating_scale(m, config)

        # -- 管网（S1 T4，spec §3.3）------------------------------------
        # 管径 CAPEX + 泵耗年成本（SOS2 双列表，投资 LP P_new）：
        # capex_k 已含 CRF 年化、pump_k 已含 H_equiv 年化——直接加表输出变量。
        if hasattr(m, "_pipe_sos2_capex"):
            for p in m._pipe_sos2_capex:
                total += m._pipe_sos2_capex[p] + m._pipe_sos2_pump[p]
        # 泵耗运行口径（P0-2 闭式，作用域见 _pipe_cost.pipe_pump_coefs_mw_per_mw）：
        #   投资 LP 仅 P_old（P2-16 存量管也含）；运行 LP 全管。
        pump_coefs = pipe_pump_coefs_mw_per_mw(m, config)
        if pump_coefs is not None and config is not None:
            price_elec_avg = config.economic.electricity_price_CNY_per_MWh  # P2-11
            for t in m.T:
                s = scale[t] if scale is not None else 1.0
                for p, coef in pump_coefs.items():
                    total += s * price_elec_avg * coef * (
                        m.q_plus[t, p] + m.q_minus[t, p]
                    )
        # 对向流互补正则（P2-10）：不乘 _operating_scale——纯排序/失真控制
        # 参数（量级 ~0.03% 目标），缩放会扭曲其相对权重。
        if hasattr(m, "q_plus") and hasattr(m, "_pipe_defs"):
            for t in m.T:
                for p in m.P:
                    total += _W_REG_CNY_PER_M_MWH * m._pipe_defs[p].length_m * (
                        m.q_plus[t, p] + m.q_minus[t, p]
                    )

        # -- CAPEX --------------------------------------------------------
        # ``ann`` is in CNY/(kW·yr) but ``x_new`` is in MW, so multiply by
        # 1000 to convert MW → kW.  Without this factor CAPEX would be
        # undercounted 1000× and the investment decision would collapse
        # to pure OPEX minimisation (see HANDOFF 2026-07-29).
        if hasattr(m, "x_new"):
            for i in m.I:
                ann = capex_ann.get(i, 0.0)
                if ann == 0.0:
                    continue
                for z in m.Z:
                    total += ann * m.x_new[i, z] * 1000.0

            # 网络扩展 CAPEX（利旧空间维度）——年化 [CNY/(MW·yr)]，
            # 由 _base_model.py 注入为 Param。仅 cost 目标含成本项
            # （emission 目标无成本项，见 spec H3 裁决）。
            if hasattr(m, "_network_extension_cost"):
                for i in m.I:
                    ext = pyo.value(m._network_extension_cost[i])
                    if ext == 0.0:
                        continue
                    for z in m.Z:
                        total += ext * m.x_new[i, z]

        # -- 储热 CAPEX（S6 T2，spec §3.1）--------------------------------
        # ann 单位 CNY/(MWh·yr) = capex_CNY_per_kWh × 1000 × CRF（P2-1 换算
        # 钉死：目录字段 CNY/kWh → x_new_storage 的 MWh 需 ×1000）。x_new_storage
        # 已是 MWh，无需再乘 1000（区别于热源的 kW 口径）。仅投资 LP 生效。
        if hasattr(m, "x_new_storage"):
            for s in m.S:
                # T7b（spec §4.2）：蓄冷容量是固定输入（建筑属性），非投资
                # 决策——蓄冷削峰影响的是溴化锂装机，蓄冷本身不参与投资
                # 优化（x_new_storage["cold_storage", z] 已在投资 LP 钉死到
                # zone 数组；免 capex 保证目标不含固定输入的常数偏移）。
                if s == "cold_storage":
                    continue
                ann = storage_capex_ann.get(s, 0.0)
                if ann == 0.0:
                    continue
                for z in m.Z:
                    total += ann * m.x_new_storage[s, z]

        # -- OPEX (fuel + carbon tax) per timestep ------------------------
        for t in m.T:
            s = scale[t] if scale is not None else 1.0
            for i in m.I:
                fuel = pyo.value(m.fuel_cost[i]) if hasattr(m, "fuel_cost") else 0.0
                eta = pyo.value(m.efficiency[i]) if hasattr(m, "efficiency") else 1.0
                ef = (
                    pyo.value(m.emission_factor[i])
                    if hasattr(m, "emission_factor")
                    else 0.0
                )
                # Grid-electricity carbon for electric boilers / heat pumps.
                # The investment LP has no ``x_grid_import`` variable (it only
                # exists with CHP / carbon capture), so we charge the implied
                # grid draw inline: x_out/eta MWh elec * grid_ef tCO2/MWh.
                grid_elec_carbon = (
                    carbon_price * grid_ef * (1.0 / eta)
                    if carbon_price > 0.0 and grid_ef > 0.0 and _is_grid_electric(i)
                    else 0.0
                )
                for z in m.Z:
                    x = m.x_out[t, i, z]
                    total += s * (fuel / eta) * x
                    if carbon_price > 0.0 and ef > 0.0:
                        total += s * carbon_price * (ef / eta) * x
                    if grid_elec_carbon > 0.0:
                        total += s * grid_elec_carbon * x

            # -- OPEX electricity -----------------------------------------
            price = (
                pyo.value(m.electricity_price[t])
                if hasattr(m, "electricity_price")
                else 0.0
            )
            if hasattr(m, "x_grid_import") and hasattr(m, "x_grid_export"):
                total += s * price * (m.x_grid_import[t] - m.x_grid_export[t])

            # -- Carbon tax on grid electricity ---------------------------
            if carbon_price > 0.0 and grid_ef > 0.0 and hasattr(m, "x_grid_import"):
                total += s * carbon_price * grid_ef * m.x_grid_import[t]

        # -- Dispatch variation penalty (Sprint 3) -----------------------
        if disp_penalty > 0.0:
            for t in m.T:
                if t == 0:
                    continue
                s = scale[t] if scale is not None else 1.0
                for i in m.I:
                    for z in m.Z:
                        delta = m.x_out[t, i, z] - m.x_out[t - 1, i, z]
                        total += s * disp_penalty * delta * delta

        # -- 以电定热调峰收益（2026-08-09，批次 0.1.40）---------------------
        # 高峰窗口 × 储热放电 × 补偿单价（减成本）。高峰窗口 = TOU 高价
        # 时段（electricity_price 高于均值）——TOU 高价即电力高峰。审查
        # F12（幻影削峰）：补偿只对电驱动储热（电锅炉充电）的放电计收益，
        # CHP 热驱动储热不计——模型无充电源区分标记（x_charge 单一变量，
        # 无电/热来源属性），本批简化对全部储热放电计收益，注记近似。
        if (
            comp > 0.0
            and hasattr(m, "x_discharge")
            and hasattr(m, "S")
            and hasattr(m, "electricity_price")
        ):
            prices = [pyo.value(m.electricity_price[t]) for t in m.T]
            mean_price = sum(prices) / len(prices)
            for t in m.T:
                if pyo.value(m.electricity_price[t]) <= mean_price:
                    continue
                s_scale = scale[t] if scale is not None else 1.0
                for s_name in m.S:
                    for z in m.Z:
                        total -= s_scale * comp * m.x_discharge[t, s_name, z]

        # -- 电价响应目标（E2，以电定热调峰）----------------------------
        # 低谷窗口 × 蓄热充电 × 补偿单价（减成本）——鼓励低电价时段蓄热。
        # 低谷窗口 = TOU 低于均值时段（electricity_price < 均值）。与调峰
        # 收益项对称（同一 comp 系数）——机会成本对称性：低谷充电收益 =
        # 高峰放电收益（同单价）。不乘 _operating_scale（与调峰收益项一致
        # ——按小时计，典型日模型近似）。
        if (
            comp > 0.0
            and hasattr(m, "x_charge")
            and hasattr(m, "S")
            and hasattr(m, "electricity_price")
        ):
            prices = [pyo.value(m.electricity_price[t]) for t in m.T]
            mean_price = sum(prices) / len(prices)
            for t in m.T:
                if pyo.value(m.electricity_price[t]) >= mean_price:
                    continue
                s_scale = scale[t] if scale is not None else 1.0
                for s_name in m.S:
                    for z in m.Z:
                        total -= s_scale * comp * m.x_charge[t, s_name, z]

        # -- 储热充电避峰软约束（Task 3，_storage.py 表达式）--------------
        # 惩罚权重 = 调峰补偿单价（充电避峰的机会成本对称性——审查 F12
        # 权重来源注记）；弃电豁免随层 2。不乘 _operating_scale（与
        # uptime_slack 惩罚一致——软约束惩罚量级近似，见 _storage.py 注记）。
        if hasattr(m, "storage_peak_charge_penalty"):
            total += m.storage_peak_charge_penalty

        # -- Uptime slack penalty (C14) -----------------------------------
        # Penalise minimum-uptime violations so the soft constraint is not
        # a silent no-op.  Penalty coefficient comes from the scenario
        # (OptimizationConfig.uptime_slack_penalty_CNY_per_MWh, default
        # 1000 CNY/MWh — high enough to discourage unnecessary cycling but
        # allow true infeasibility).
        if hasattr(m, "uptime_slack"):
            _opt_cfg = getattr(config, "optimization", None)
            _slack_penalty = (
                getattr(_opt_cfg, "uptime_slack_penalty_CNY_per_MWh", 1000.0)
                if _opt_cfg is not None
                else 1000.0
            )
            for i in m.I:
                for z in m.Z:
                    for t in m.T:
                        total += _slack_penalty * m.uptime_slack[i, z, t]

        return total

    # Idempotent: remove any existing objective before re-adding.
    if hasattr(model, "objective"):
        with contextlib.suppress(Exception):
            model.del_component("objective")
    # Attach cost expression for post-solve extraction (Pareto enrichment
    # evaluates cost at the emission-minimum point).
    if hasattr(model, "cost_expr"):
        with contextlib.suppress(Exception):
            model.del_component("cost_expr")
    model.cost_expr = pyo.Expression(rule=_cost_rule)
    model.objective = pyo.Objective(rule=_cost_rule, sense=pyo.minimize)


def build_emission_objective(
    model: pyo.ConcreteModel, config: Config | None
) -> None:
    """Set ``model.objective`` to total CO2 emission [tCO2].

    Terms::

        Direct   sum_{t,i,z} emission_factor[i] / eff[i] * x_out[t,i,z]
        Grid     sum_t grid_ef * x_grid_import[t]

    Parameters
    ----------
    model : pyo.ConcreteModel
        Pyomo model with Sets ``T``, ``I``, ``Z``, Var ``x_out``, and
        Params ``emission_factor``, ``efficiency``.
    config : Config
        Scenario configuration providing ``economic`` sub-config.
    """
    # 与 build_cost_objective 相同的 None 守卫约定：config 缺失时网格排放因子取 0
    grid_ef = (
        0.0 if config is None else config.economic.grid_emission_factor_tCO2_per_MWh
    )

    def _emission_rule(m: pyo.ConcreteModel) -> object:
        total = 0.0
        scale = _operating_scale(m, config)
        for t in m.T:
            s = scale[t] if scale is not None else 1.0
            for i in m.I:
                ef = (
                    pyo.value(m.emission_factor[i])
                    if hasattr(m, "emission_factor")
                    else 0.0
                )
                eta = (
                    pyo.value(m.efficiency[i])
                    if hasattr(m, "efficiency")
                    else 1.0
                )
                for z in m.Z:
                    total += s * (ef / eta) * m.x_out[t, i, z]
            if grid_ef > 0.0 and hasattr(m, "x_grid_import"):
                total += s * grid_ef * m.x_grid_import[t]
        return total

    # Idempotent: remove any existing objective before re-adding.
    if hasattr(model, "objective"):
        with contextlib.suppress(Exception):
            model.del_component("objective")
    # Attach emission expression for post-solve extraction (Pareto
    # ε-constraint and enrichment read it at the cost-optimal point).
    if hasattr(model, "emission_expr"):
        with contextlib.suppress(Exception):
            model.del_component("emission_expr")
    model.emission_expr = pyo.Expression(rule=_emission_rule)
    model.objective = pyo.Objective(rule=_emission_rule, sense=pyo.minimize)
