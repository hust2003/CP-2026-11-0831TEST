"""管径 CAPEX + 泵耗年成本 SOS2 双列表 + 泵耗闭式系数（S1 T4）。

spec v2 §3.3 目标新增的实现层：

1. **纯函数造价表**（``pipe_cost_table``——spec 的 ``_pipe_cost_table(p)``
   以 (length_m, params) 纯函数实现：管段只贡献 L_p，参数与物性解耦，便于
   单测与 S2 单源化复用）：每新建管 18 档 DN（``contracts.DN_MM``），断点
   双列：:

       w_k    = vel_cap_mw(d_k, v_max_dual_index(d_k))   （双指标，P2-14）
       capex_k = pipe_cost_cny_per_m(DN_k) × L_p × CRF    （年化，P2-12）
       pump_k = w_k/(cp·ΔT) · ΔP_k/ρ · H_equiv/η_pump · price_elec_avg
                ΔP_k = specific_friction_pa_per_m(q_k, d_k) × L_p     （P0-2 含 /ρ）

2. **SOS2 构造**（P1-1，注册工厂 ``pipe_cost``，仅投资 LP）：单变量分段
   (w_p) 双列输出（``_pipe_sos2_capex[p]`` / ``_pipe_sos2_pump[p]``）。
   **求解器路径（2026-08-06 实测，Pyomo 6.10.1）**：
   ``pyo.SOSConstraint`` + appsi_highs 抛 ``NotImplementedError``
   （``Highs interface does not support SOS constraints``），legacy ``highs``
   同错——按任务回退条款采用 **PiecewiseLinear1D 语义等价的增量 δ 公式**
   （incremental，教科书 SOS2 等价）：段增量 δ_k ∈ [0,1] + 排序二进制
   z_k ∈ {0,1}、``δ_{k+1} ≤ z_k ≤ δ_k``（前缀填充，见工厂 docstring）。
   断点插值精确（自由 λ 凸组合对凹成本——capex∝√w、pump∝w·d^−1.25——
   给出下松弛，容量绑定与管径权衡会失效）。模型由纯 LP 变为 **MIP（每管
   17 个排序二进制 + 18 段增量，无 SOS 结构——HiGHS 原生 MILP）**。

3. **越界策略（P1-6）**：末档线性外延以**第 19 断点**实现——在 18 档 DN
   后追加 ``w = _EXTENSION_ANCHOR_MW``（1e6 MW，物理不可达的"准无穷"），
   值沿末段斜率线性外延，SOS2 邻接自然覆盖 ``[w_17, 1e6]``（"不加硬上界"
   的工程等价：真实需求永不被此界限制，保持可行）。**不用 big-M 射线门控
   （ρ ≤ M·z_last）**——实测（Pyomo 6.10.1 + HiGHS）大 M 下二进制变量可在
   积分容差（~1e-7）内部分开启自由射线（M=1e9 时 ρ≈29 MW 被利用，capex
   下松弛 5.4%），断点方案无此容差漏洞。w_p < 首档 → ``w_p.setlb(w_0)``
   取首档断点（最小管径 DN100 的容量）。

4. **泵耗闭式系数**（``pipe_pump_power_coef_mw_per_mw``——P0-2 运行口径：
   ``pump[t] = Σ_p (q⁺+q⁻)·ΔP_p/(ρ·cp·ΔT·η_pump)``，1e6 相消）。ΔP_p 常数
   回退链（``pipe_pump_coefs_mw_per_mw``，S2 T2 spec §3.2）：模型携带
   ``_pipe_diameter_mm``（投资定径内存回填，P2-15）→ 场景字段
   ``PipeDef.delta_p_pa``（落盘回填，>0 时闭式直接使用）→ 初始管径
   设计工况（``v_max_dual_index``，现状行为保持）。作用域（P2-16）：
   投资 LP（x_new 存在）仅 P_old 进逐时项（P_new 泵耗已年化在 SOS2 表，
   双计避免）；运行 LP 全管。

5. **对向流正则系数**（``_W_REG_CNY_PER_M_MWH``）：w_reg·Σ L_p·(q⁺+q⁻)
   只进 cost 目标（objectives.py 消费），**不乘 _operating_scale**（P2-10）。

6. **求解性能（2026-08-06 实测驱动选型，virtual-small-001 投资 LP）**：
   初版为 λ 凸组合 + 段选择二进制（λ_i ≤ z_{i−1}+z_i、Σz=1），MILP 无法
   在 600s 内收敛——实测根松弛 LP ~28s/节点（自由 λ 链的单纯形退化，
   z 固定后同 LP 仅 6.3s）、结构 gap 13.6%（HiGHS 口径
   (BestSol−BestBound)/BestSol：BestBound 1.299e9 / BestSol 1.503e9——
   凹成本端点弦，割无法收紧；相对下界为 ~15.7%，同一对数值分母不同），
   B&B 无望。改增量 δ 公式：排序链约束矩阵为阶梯稀疏结构（节点 LP 接近
   z 固定速度）+ 排序分支（z_k 固定即截断前缀/后缀，SOS2 式剪枝）。
   spec P2-8 已声明 "SOS2（MIP）后预期上涨——S4 SLURM 标定"。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pyomo.environ as pyo

from contracts import (
    CP_J_PER_KG_K,
    DN_MM,
    RHO_KG_PER_M3,
    Config,
    ModelInput,
    pipe_cost_cny_per_m,
    specific_friction_pa_per_m,
    v_max_dual_index,
    vel_cap_mw,
)
from thermanexus.optimization.constraints._pipe_flow import _design_delta_t
from thermanexus.optimization.constraints._registry import register
from thermanexus.physics.piecewise import PiecewiseLinear1D

# 对向流互补正则系数 [CNY/(m·MW·h)]——spec P2-10，量级 ~0.03% 目标失真控制
_W_REG_CNY_PER_M_MWH: float = 1e-3

# 末档线性外延锚点 [MW]（P1-6）：第 19 断点 = DN1600 容量的 ~870×，
# 物理不可达的"准无穷"——外延经 SOS2 邻接自然覆盖，无 big-M 容差漏洞
_EXTENSION_ANCHOR_MW: float = 1e6

# 默认年等效满负荷小时 [h]（8760×0.4；"量级合理、S4 标定"，P2-18）——
# NetworkConfig.pipe_pump_equivalent_hours 参数化（P2-12 同款 getattr）
_DEFAULT_PUMP_EQUIVALENT_HOURS: float = 8760.0 * 0.4


@dataclass(frozen=True)
class PipeCostTableParams:
    """SOS2 造价表生成参数（模型层从 config 提取；测试直接构造）。

    Attributes
    ----------
    delta_t_k : float
        设计供回水温差 [K]（network_params 的 supply−return）。
    price_elec_cny_per_mwh : float
        平均电价 [CNY/MWh]（economic.electricity_price_CNY_per_MWh，P2-11）。
    pump_eta : float
        泵效率（spatial.network.pump_efficiency，缺省 0.72——与 spec 锚点一致）。
    h_equiv_h : float
        年等效满负荷小时 [h]（缺省 8760×0.4=3504）。
    crf : float
        CRF 年化因子（discount_rate × 管寿命 30 年参数化，P2-12）。
    """

    delta_t_k: float
    price_elec_cny_per_mwh: float
    pump_eta: float
    h_equiv_h: float
    crf: float


def pipe_cost_table(
    length_m: float,
    params: PipeCostTableParams,
) -> list[tuple[float, float, float]]:
    """18 档 (w_k, capex_k, pump_k) 双列断点（spec §3.3 造价表）。

    ``w_k`` 按双指标容量（``v_max_dual_index``——DN≥400 → v=3.5；DN<400 →
    R≤300 Pa/m 反解，P2-14），``capex_k`` 为年化（含 CRF），``pump_k`` 为
    年泵耗成本（含 /ρ，P0-2）。

    Parameters
    ----------
    length_m : float
        管段长度 [m]（>0）。
    params : PipeCostTableParams
        表生成参数（ΔT/电价/泵效率/年小时/CRF）。

    Returns
    -------
    list[tuple[float, float, float]]
        ``[(w_k, capex_k, pump_k), ...]``——与 ``DN_MM`` 逐档对齐（18 档）。

    Raises
    ------
    ValueError
        ``length_m`` ≤ 0 或 ``params`` 物性非法（ΔT/η ≤ 0）。
    """
    if not (length_m > 0.0):
        raise ValueError(f"length_m must be > 0, got {length_m:g}")
    if not (params.delta_t_k > 0.0 and params.pump_eta > 0.0):
        raise ValueError(
            f"delta_t/pump_eta must be > 0, got "
            f"{params.delta_t_k:g} / {params.pump_eta:g}",
        )
    rows: list[tuple[float, float, float]] = []
    for d_mm in DN_MM:
        d_m = d_mm / 1000.0
        w_k = vel_cap_mw(d_m, v_max_dual_index(d_m), delta_t=params.delta_t_k)
        capex_k = pipe_cost_cny_per_m(d_mm) * length_m * params.crf
        # 泵耗闭式（1e6 相消）：ṁ = w·1e6/(cp·ΔT)，P = ṁ·ΔP/ρ/η_pump
        q_kg_s = w_k * 1e6 / (CP_J_PER_KG_K * params.delta_t_k)
        d_p_pa = specific_friction_pa_per_m(q_kg_s, d_m) * length_m
        pump_k = (
            w_k
            / (CP_J_PER_KG_K * params.delta_t_k)
            * d_p_pa
            / RHO_KG_PER_M3
            * params.h_equiv_h
            / params.pump_eta
            * params.price_elec_cny_per_mwh
        )
        rows.append((w_k, capex_k, pump_k))
    return rows


def pipe_pump_power_coef_mw_per_mw(
    d_m: float,
    length_m: float,
    *,
    delta_t: float,
    pump_eta: float,
) -> float:
    """运行口径泵耗闭式系数 [MW pump / MW heat]（P0-2）。

    ``coef = ΔP_p/(ρ·cp·ΔT·η_pump)``，ΔP_p = R(设计工况)·L 为每管常数
    （R 按 ``v_max_dual_index`` 流速下的质量流量取 ``specific_friction``）——
    逐时泵耗 = (q⁺+q⁻)[MW] × coef，闭式线性（1e6 相消）。

    Parameters
    ----------
    d_m : float
        管道内径 [m]（>0；场景管径，投资解回填前）。
    length_m : float
        管段长度 [m]（>0）。
    delta_t : float
        设计供回水温差 [K]（>0）。
    pump_eta : float
        泵效率（>0）。

    Returns
    -------
    float
        泵耗系数 [MW/MW]（量级 ~1.6e-3 @DN600/ΔT40——泵功 ≈ 0.16% 输送热）。

    Raises
    ------
    ValueError
        任一参数 ≤ 0 或 NaN（无物理意义，显式而非静默——contracts 同款守卫）。
    """
    if not (d_m > 0.0):
        raise ValueError(f"d_m must be > 0, got {d_m:g}")
    if not (length_m > 0.0):
        raise ValueError(f"length_m must be > 0, got {length_m:g}")
    if not (delta_t > 0.0 and pump_eta > 0.0):
        raise ValueError(
            f"delta_t/pump_eta must be > 0, got {delta_t:g} / {pump_eta:g}",
        )
    q_kg_s = RHO_KG_PER_M3 * math.pi * d_m * d_m / 4.0 * v_max_dual_index(d_m)
    d_p_pa = specific_friction_pa_per_m(q_kg_s, d_m) * length_m
    return d_p_pa / (RHO_KG_PER_M3 * CP_J_PER_KG_K * delta_t * pump_eta)


def _params_from_config(config: Config) -> PipeCostTableParams | None:
    """从 config 提取表参数；物性非法（ΔT/η ≤ 0、缺 economic/network）→ None。

    config 为手工存根（缺字段）时保守返回 None——工厂跳过（最小测试模型
    兼容，与其他约束工厂的 None 守卫约定一致）。

    **M4 守卫（2026-08-06 审阅加固）**：h_equiv ≤ 0 / lifetime ≤ 0（_crf
    除零）/ 电价 < 0（泵耗成本为负无物理意义）→ None（工厂跳过）。电价
    == 0 接受（泵列归零、capex 列仍有效——免费电力场景合法）。
    """
    economic = getattr(config, "economic", None)
    network_cfg = getattr(getattr(config, "spatial", None), "network", None)
    if economic is None or network_cfg is None:
        return None
    delta_t = _design_delta_t(config)
    pump_eta = getattr(network_cfg, "pump_efficiency", None)
    pump_eta = 0.72 if pump_eta is None else float(pump_eta)
    if not (delta_t > 0.0 and pump_eta > 0.0):
        return None
    h_equiv = float(
        getattr(
            network_cfg,
            "pipe_pump_equivalent_hours",
            _DEFAULT_PUMP_EQUIVALENT_HOURS,
        )
    )
    lifetime = int(getattr(network_cfg, "pipe_lifetime_years", 30))
    price_elec = float(economic.electricity_price_CNY_per_MWh)
    if not (h_equiv > 0.0 and lifetime > 0):
        return None  # M4：年化除零/无意义（_crf 除以 n）
    if price_elec < 0.0:
        return None  # M4：负电价 → 泵耗成本为负（无物理意义）
    # 延迟 import：_base_model 顶层 import constraints 包（本模块在内），
    # 顶层循环引用会在 _crf 定义前失败——工厂执行期 _base_model 已完整加载
    # （solver.py 同款延迟 import 模式）。
    from thermanexus.optimization._base_model import _crf

    return PipeCostTableParams(
        delta_t_k=delta_t,
        price_elec_cny_per_mwh=price_elec,
        pump_eta=pump_eta,
        h_equiv_h=h_equiv,
        crf=_crf(economic.discount_rate, lifetime),
    )


def pipe_pump_coefs_mw_per_mw(
    model: pyo.ConcreteModel,
    config: Config | None,
) -> dict[int, float] | None:
    """运行口径每管泵耗系数 [MW/MW]（P0-2/P2-16 作用域）。

    投资 LP（``x_new`` 存在）**仅 P_old**（``is_existing=True``）进逐时项——
    P_new 泵耗已年化在 SOS2 表（本模块工厂）；运行 LP 全管。ΔP_p 常数
    **回退链**（S2 T2，spec §3.2）：① 模型携带 ``_pipe_diameter_mm``
    （投资定径内存回填，P2-15）优先；② 场景字段 ``pipe_def.delta_p_pa``
    （forge 落盘回填，>0 时闭式直接使用——不再重算 R）；③ 初始管径设计
    工况（``v_max_dual_index``，现状行为保持——旧 JSON 无字段天然走此
    路径）。

    config 缺失或物性非法 → ``None``（objectives 跳过泵耗项——最小测试
    模型兼容）。管径 ≤ 0 的管段跳过（不阻断目标构建）。
    """
    if config is None:
        return None
    if not (hasattr(model, "_pipe_defs") and hasattr(model, "P")):
        return None
    network_cfg = getattr(getattr(config, "spatial", None), "network", None)
    pump_eta = (
        getattr(network_cfg, "pump_efficiency", None)
        if network_cfg is not None
        else None
    )
    pump_eta = 0.72 if pump_eta is None else float(pump_eta)
    delta_t = _design_delta_t(config)
    if not (delta_t > 0.0 and pump_eta > 0.0):
        return None
    is_investment = hasattr(model, "x_new")
    diams_mm = getattr(model, "_pipe_diameter_mm", None)
    coefs: dict[int, float] = {}
    for p in model.P:
        pipe_def = model._pipe_defs[p]
        if is_investment and not pipe_def.is_existing:
            continue  # P_new：泵耗年化在 SOS2 表（避免双计）
        # 回退链（S2 T2，spec §3.2）：
        #   1. 投资定径回填（P2-15 内存传递）优先
        #   2. 场景字段 pipe_def.delta_p_pa（落盘回填，>0 时直接闭式）
        #   3. 初始管径计算（现状行为保持——旧 JSON 无字段天然走此路径）
        d_mm = diams_mm.get(p) if diams_mm is not None else None
        if d_mm is not None and d_mm > 0.0:
            coefs[p] = pipe_pump_power_coef_mw_per_mw(
                d_mm / 1000.0,
                pipe_def.length_m,
                delta_t=delta_t,
                pump_eta=pump_eta,
            )
            continue
        delta_p_pa: float | None = getattr(pipe_def, "delta_p_pa", None)
        if delta_p_pa is not None and delta_p_pa > 0.0 and pipe_def.length_m > 0.0:
            # ΔP_p 落盘常数直接闭式：coef = ΔP/(ρ·cp·ΔT·η_pump)
            coefs[p] = delta_p_pa / (
                RHO_KG_PER_M3 * CP_J_PER_KG_K * delta_t * pump_eta
            )
            continue
        d_m = pipe_def.diameter_mm / 1000.0 if pipe_def.diameter_mm is not None else 0.0
        if not (d_m > 0.0):
            continue
        coefs[p] = pipe_pump_power_coef_mw_per_mw(
            d_m,
            pipe_def.length_m,
            delta_t=delta_t,
            pump_eta=pump_eta,
        )
    return coefs


@register("pipe_cost")
def add_pipe_cost_constraints(
    model: pyo.ConcreteModel,
    config: Config | None,
    model_input: ModelInput,
) -> None:
    """SOS2 双列表构造（投资 LP P_new 专用，spec §3.3 P1-1/P1-6）。

    **增量（incremental δ）公式**——PiecewiseLinear1D 语义等价的 SOS2
    实现（2026-08-06 性能实测驱动选型，见模块 docstring §6）：

    对每新建管 p（18 档 DN + 1 个外延锚点 = 19 断点 / 18 段增量）：

    - δ_k ∈ [0,1]（k = 1..18 段增量）、z_k ∈ {0,1}（k = 1..17 排序二进制）
    - 排序链：``δ_{k+1} ≤ z_k ≤ δ_k``——δ 前缀填充（fill-in-order），
      断点插值精确（z 为二进制，非前缀模式被排序链排除）
    - w_p = w_0 + Σδ_k·Δw_k；capex_var = capex_0 + Σδ_k·Δcapex_k；
      pump_var = pump_0 + Σδ_k·Δpump_k——双列共享同一 δ 链
    - 末档外延：δ_18 覆盖 [w_17, _EXTENSION_ANCHOR_MW]（P1-6，无 big-M
      容差漏洞）
    - ``w_p.setlb(w_0)``（首档断点——w_p < 首档取首档成本）

    模型属性：``_pipe_sos2_capex`` / ``_pipe_sos2_pump``（P_new 索引 Var，
    objectives 与报告消费）、``_pipe_sos2_table[p]``（capex/pump 两个
    ``PiecewiseLinear1D``——测试/报告 evaluate() 用）。

    P 空或 P_new 空 → no-op（单 zone 退化路径保通）。config 缺失/物性非法
    → no-op。
    """
    if config is None:
        return
    if not (
        hasattr(model, "P")
        and hasattr(model, "w_p")
        and hasattr(model, "_pipe_defs")
    ):
        return
    # CG 模式：列生成变量 y_cg 已由 column_generation._solve_rmp 处理管段
    # 凸组合——SOS2 双列表在此冗余且会冲突（w_p 定径语义被 CG 覆盖）。
    # 检测 y_cg 即跳过 SOS2 注册（与 investment.py CG 模式过滤同源）。
    if hasattr(model, "y_cg"):
        return
    new_pipes = [
        p for p in model.P if not model._pipe_defs[p].is_existing
    ]
    if not new_pipes:
        return
    params = _params_from_config(config)
    if params is None:
        return
    n_tiers = len(DN_MM)

    model._pipe_sos2_capex = pyo.Var(
        new_pipes, domain=pyo.NonNegativeReals
    )
    model._pipe_sos2_pump = pyo.Var(
        new_pipes, domain=pyo.NonNegativeReals
    )
    model._pipe_sos2_table = {}

    for p in new_pipes:
        rows = pipe_cost_table(model._pipe_defs[p].length_m, params)
        w_pts = [r[0] for r in rows]
        capex_pts = [r[1] for r in rows]
        pump_pts = [r[2] for r in rows]
        s_capex = (capex_pts[-1] - capex_pts[-2]) / (
            w_pts[-1] - w_pts[-2]
        )
        s_pump = (pump_pts[-1] - pump_pts[-2]) / (
            w_pts[-1] - w_pts[-2]
        )
        # 末档线性外延（P1-6）：第 19 断点 = 外延锚点（值沿末段斜率外延）
        w_pts_ext = w_pts + [_EXTENSION_ANCHOR_MW]
        capex_pts_ext = capex_pts + [
            capex_pts[-1] + s_capex * (_EXTENSION_ANCHOR_MW - w_pts[-1])
        ]
        pump_pts_ext = pump_pts + [
            pump_pts[-1] + s_pump * (_EXTENSION_ANCHOR_MW - w_pts[-1])
        ]
        n_pts = n_tiers + 1   # 19 断点
        n_seg = n_pts - 1     # 18 段增量

        # 段增量（双列共享同一 δ 链——断点插值精确）
        dw = [w_pts_ext[k] - w_pts_ext[k - 1] for k in range(1, n_pts)]
        dc = [capex_pts_ext[k] - capex_pts_ext[k - 1] for k in range(1, n_pts)]
        dp = [pump_pts_ext[k] - pump_pts_ext[k - 1] for k in range(1, n_pts)]

        delta = pyo.Var(
            range(n_seg), domain=pyo.NonNegativeReals, bounds=(0.0, 1.0)
        )
        z = pyo.Var(range(n_seg - 1), domain=pyo.Binary)
        model.add_component(f"_pipe_sos2_delta_{p}", delta)
        model.add_component(f"_pipe_sos2_segment_{p}", z)

        # 排序链 δ_{k+1} ≤ z_k ≤ δ_k（k = 0..n_seg-2；最后一对覆盖外延段）。
        # 先挂到模型再填充：未构造的 ConstraintList 其内部索引集是
        # AbstractOrderedScalarSet，.add() 取 len() 会抛 RuntimeError。
        ordering = pyo.ConstraintList()
        model.add_component(f"_pipe_sos2_ordering_{p}", ordering)
        for k in range(n_seg - 1):
            ordering.add(delta[k + 1] <= z[k])
            ordering.add(z[k] <= delta[k])

        model.add_component(
            f"_pipe_sos2_link_w_{p}",
            pyo.Constraint(
                expr=model.w_p[p]
                == w_pts_ext[0]
                + sum(delta[k] * dw[k] for k in range(n_seg))
            ),
        )
        model.add_component(
            f"_pipe_sos2_link_capex_{p}",
            pyo.Constraint(
                expr=model._pipe_sos2_capex[p]
                == capex_pts_ext[0]
                + sum(delta[k] * dc[k] for k in range(n_seg))
            ),
        )
        model.add_component(
            f"_pipe_sos2_link_pump_{p}",
            pyo.Constraint(
                expr=model._pipe_sos2_pump[p]
                == pump_pts_ext[0]
                + sum(delta[k] * dp[k] for k in range(n_seg))
            ),
        )
        # P1-6 下界：w_p < 首档 → 首档断点（最小管径 DN100 容量）
        model.w_p[p].setlb(w_pts[0])
        # 存储 18 档表（不含外延锚点——报告/测试消费 DN 档位语义）；
        # 外延是构造细节，由链接约束隐含。
        model._pipe_sos2_table[p] = (
            PiecewiseLinear1D(breakpoints=w_pts, values=capex_pts),
            PiecewiseLinear1D(breakpoints=w_pts, values=pump_pts),
        )
