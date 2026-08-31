"""超图三层分解模型——城市级/区域级/用户级多尺度耦合优化。

将全局供热系统分解为三层网络：

- **城市级（City Layer）**：热源选址、主干管网拓扑、跨区能量调度
- **区域级（Zone Layer）**：换热站选址、二次管网、区域储热
- **用户级（Building Layer）**：建筑级热泵、末端调控、需求响应

层间耦合约束（consensus 形式）：

- 城市→区域：能量平衡（热源出力 = 区域需求 + 管网损失）
- 区域→用户：流量平衡（换热站出力 = 建筑需求 + 二次网损失）

使用 Pyomo 构建分层模型，每层维护局部决策变量，
层间通过 consensus 变量与耦合约束对齐。

References
----------
algorithm/12 —— 超图三层分解 + 多尺度耦合
algorithm/21 —— 块坐标下降（coupling.py）
algorithm/24 —— 超区聚合：OPTICS 密度聚类 + 跨区末端管处理
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pyomo.environ as pyo

from contracts import Config, ModelInput, v_max_dual_index, vel_cap_mw
from thermanexus.profiling import profiling

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class LayerConfig:
    """单层网络的配置参数。

    Attributes
    ----------
    layer_id : str
        层标识符（"city" / "zone" / "building"）。
    source_ids : list[str]
        该层热源技术标识符。
    storage_ids : list[str]
        该层储热技术标识符。
    zone_ids : list[str]
        该层涉及的 zone 标识符。
    demand : np.ndarray
        该层需求向量 [T, Z]，MW。
    t_ambient : np.ndarray
        逐时室外温度 [T]，°C。
    electricity_price : np.ndarray
        逐时电价 [T]，CNY/MWh。
    """
    layer_id: str
    source_ids: list[str]
    storage_ids: list[str]
    zone_ids: list[str]
    demand: np.ndarray
    t_ambient: np.ndarray
    electricity_price: np.ndarray


@dataclass
class CouplingVariable:
    """层间耦合变量——consensus 对齐的桥梁。

    Attributes
    ----------
    upstream_layer : str
        上游层标识符。
    downstream_layer : str
        下游层标识符。
    zone_id : str
        关联的 zone 标识符。
    target_mw : float
        上游层承诺的能量/流量目标 [MW]。
    actual_mw : float
        下游层实际接收/消耗的能量/流量 [MW]。
    dual : float
        对偶变量（ADMM 拉格朗日乘子）。
    """
    upstream_layer: str
    downstream_layer: str
    zone_id: str
    target_mw: float = 0.0
    actual_mw: float = 0.0
    dual: float = 0.0


@dataclass
class AggregationConfig:
    """超区聚合配置。

    Attributes
    ----------
    max_eps_m : float
        OPTICS 最大邻域半径 [m]。
    min_samples : int
        OPTICS min_samples 参数（核心点最少邻居数）。
    min_zones_per_super_zone : int
        每超区最少区数；小于此数的聚类合并到最近邻。
    load_correlation_threshold : float
        负荷相关性阈值——仅当两 zone 需求 Pearson r ≥ 此值时
        才可归入同一超区（负相关 zone 强制拆分）。
    """
    max_eps_m: float = 5000.0
    min_samples: int = 2
    min_zones_per_super_zone: int = 2
    load_correlation_threshold: float = 0.7


@dataclass
class SuperZone:
    """超区——空间相邻、负荷特性相似的区聚合。

    超区是三层分解与区级 LP 之间的中间聚合层：每个超区
    内部联合优化所有 zone + 内部管段（含跨 zone 末端管），
    超区之间通过 cross_pipe_ids 标识的骨干管段耦合。

    Attributes
    ----------
    super_zone_id : str
        超区标识符。
    zone_ids : list[str]
        包含的区 ID 列表。
    centroid : tuple[float, float]
        聚合质心 (lon, lat)。
    peak_demand_mw : float
        聚合峰值热需求 [MW]。
    internal_pipe_ids : list[int]
        超区内部管段 ID（含跨区末端管）。
    cross_pipe_ids : list[int]
        跨超区骨干管段 ID。
    """
    super_zone_id: str
    zone_ids: list[str]
    centroid: tuple[float, float]
    peak_demand_mw: float
    internal_pipe_ids: list[int] = field(default_factory=list)
    cross_pipe_ids: list[int] = field(default_factory=list)


@dataclass
class HypergraphModel:
    """三层超图分解模型的容器。

    Attributes
    ----------
    city_model : pyo.ConcreteModel | None
        城市级 Pyomo 模型。
    zone_model : pyo.ConcreteModel | None
        区域级 Pyomo 模型。
    building_model : pyo.ConcreteModel | None
        用户级 Pyomo 模型。
    city_to_zone : list[CouplingVariable]
        城市→区域耦合变量（每 zone 一个）。
    zone_to_building : list[CouplingVariable]
        区域→用户耦合变量（每 zone 一个）。
    config : Config
        场景配置。
    super_zones : list[SuperZone]
        超区聚合结果（OPTICS 聚类生成）。
    super_zone_count : int
        超区数量（= len(super_zones)）。
    """
    city_model: pyo.ConcreteModel | None = None
    zone_model: pyo.ConcreteModel | None = None
    building_model: pyo.ConcreteModel | None = None
    city_to_zone: list[CouplingVariable] = field(default_factory=list)
    zone_to_building: list[CouplingVariable] = field(default_factory=list)
    config: Any = None
    super_zones: list[SuperZone] = field(default_factory=list)
    super_zone_count: int = 0


# ---------------------------------------------------------------------------
# Layer demand allocation
# ---------------------------------------------------------------------------

def _allocate_city_demand(
    model_input: ModelInput,
    config: Config,
) -> np.ndarray:
    """城市级需求 = 全系统总需求 + 主干管网损失估算。

    主干管网损失按需求的固定比例估算（默认 5%，与 building_stats
    同口径——附录 6-1 已含 5% 管网损失）。
    """
    demand = model_input.demand.copy()
    loss_factor = getattr(
        getattr(config, "hypergraph", None), "primary_network_loss_pct", 0.05
    ) or 0.05
    return demand * (1.0 + loss_factor)


def _allocate_zone_demand(
    model_input: ModelInput,
    config: Config,
) -> np.ndarray:
    """区域级需求 = 各 zone 需求（不含二次损失——城市层已含主干损失）。"""
    return model_input.demand.copy()


def _allocate_building_demand(
    model_input: ModelInput,
    config: Config,
) -> np.ndarray:
    """用户级需求 = 建筑本体需求（不含管网损失——末端直接消费）。"""
    return model_input.demand.copy()


# ---------------------------------------------------------------------------
# Pipe capacity helper
# ---------------------------------------------------------------------------

def _compute_zone_pair_capacity(
    config: Config,
    zone_ids: list[str],
    model_input: ModelInput,
) -> dict[tuple[str, str], float]:
    """计算每对 zone 之间的总管输能力 [MW]。

    遍历场景管网中的所有管段，按 from_zone/to_zone 汇总输送能力
    （``vel_cap_mw``）。无直接管段连接的 zone 对返回 0（禁止
    跨区调度）。

    delta_t 取设计供回温差（与 ``_pipe_flow.py`` 管容计算一致）；
    设计温差缺失时回退到 30 K（``vel_cap_mw`` 默认值）。

    Parameters
    ----------
    config : Config
        场景配置（含 spatial.network.pipes）。
    zone_ids : list[str]
        城市层覆盖的 zone 列表。
    model_input : ModelInput
        系统数据注入（用于设计温差回退）。

    Returns
    -------
    dict[tuple[str, str], float]
        {(z_src, z_dst): capacity_mw}。对角线（z_src == z_dst）为 0。
    """
    # 初始化所有 zone 对为 0
    cap: dict[tuple[str, str], float] = {}
    for zs in zone_ids:
        for zd in zone_ids:
            cap[(zs, zd)] = 0.0

    # 设计供回温差（与 _pipe_flow.py 一致）
    delta_t = 30.0
    spatial = getattr(config, "spatial", None)
    network = getattr(spatial, "network", None) if spatial is not None else None
    if network is not None:
        params = getattr(network, "params", None)
        if params is not None:
            dt = getattr(params, "supply_return_delta_t_K", None)
            if dt is not None and dt > 0.0:
                delta_t = float(dt)

    # 汇总每根管段的输送能力到对应 zone 对
    pipes = getattr(network, "pipes", []) if network is not None else []
    for pipe in pipes:
        z_src = pipe.from_zone
        z_dst = pipe.to_zone
        if z_src not in cap or z_dst not in cap:
            continue
        d_m = pipe.diameter_mm / 1000.0 if pipe.diameter_mm is not None else 0.0
        if d_m <= 0.0:
            continue
        try:
            pipe_cap = vel_cap_mw(d_m, v_max_dual_index(d_m), delta_t=delta_t)
        except (ValueError, ArithmeticError):
            continue
        # 双向均可输送 → 累加到两个方向
        cap[(z_src, z_dst)] = cap.get((z_src, z_dst), 0.0) + pipe_cap
        cap[(z_dst, z_src)] = cap.get((z_dst, z_src), 0.0) + pipe_cap

    return cap


# ---------------------------------------------------------------------------
# Layer model builders
# ---------------------------------------------------------------------------

def _build_city_layer(
    config: Config,
    model_input: ModelInput,
    layer_config: LayerConfig,
) -> pyo.ConcreteModel:
    """构建城市级 LP 子模型。

    决策变量：
    - x_city_supply[t, i, z]：热源 i 在 zone z 的出力 [MW]
    - x_city_cross_zone[t, z_src, z_dst]：跨区调度流量 [MW]

    约束：
    - 热源出力 ≤ 装机容量
    - 节点流平衡（Kirchhoff）
    """
    m = pyo.ConcreteModel()
    m._config = config
    m._layer_id = "city"

    T = list(model_input.timesteps)
    Z = list(layer_config.zone_ids)
    I = list(layer_config.source_ids)
    S = list(layer_config.storage_ids)

    m.T = pyo.Set(initialize=T)
    m.Z = pyo.Set(initialize=Z)
    m.I = pyo.Set(initialize=I)
    m.S = pyo.Set(initialize=S)

    # -- Params --
    t_idx = {t: ti for ti, t in enumerate(model_input.timesteps)}
    z_idx = {z: zi for zi, z in enumerate(model_input.zone_ids)}

    m.demand = pyo.Param(
        m.T, m.Z,
        initialize={
            (t, z): float(layer_config.demand[t_idx[t], z_idx[z]])
            for t in T for z in Z
        },
    )
    m.T_ambient = pyo.Param(
        m.T,
        initialize={t: float(layer_config.t_ambient[t_idx[t]]) for t in T},
    )
    m.electricity_price = pyo.Param(
        m.T,
        initialize={t: float(layer_config.electricity_price[t_idx[t]]) for t in T},
    )

    # -- Decision variables --
    # 注意：HiGHS 需要有限上界——用 peak_demand 作为 ub（sitting 热源不会超过峰值需求）
    _city_ub = float(np.max(model_input.peak_demand_mw)) * 2.0 if model_input.peak_demand_mw is not None else 1e6
    m.x_city_supply = pyo.Var(
        m.T, m.I, m.Z,
        domain=pyo.NonNegativeReals,
        bounds=(0.0, _city_ub),
        doc="City-layer source output [MW]",
    )
    m.x_city_cross_zone = pyo.Var(
        m.T, m.Z, m.Z,
        domain=pyo.NonNegativeReals,
        bounds=(0.0, _city_ub),
        doc="Cross-zone dispatch flow [MW] (z_src -> z_dst)",
    )

    # -- Constraints --
    m.x_capacity_city = pyo.Param(
        m.I, m.Z,
        initialize={
            (i, z): float(
                model_input.peak_demand_mw[z_idx[z]]
                if model_input.peak_demand_mw is not None
                else 1e9
            )
            for i in I for z in Z
        },
        mutable=True,
    )

    def _supply_cap_rule(mod, t, i, z):
        return mod.x_city_supply[t, i, z] <= mod.x_capacity_city[i, z]

    m.supply_cap = pyo.Constraint(
        m.T, m.I, m.Z, rule=_supply_cap_rule,
        doc="City supply capacity limit",
    )

    # 节点流平衡：Σ source + Σ cross_zone_in = demand + Σ cross_zone_out
    def _node_balance_rule(mod, t, z):
        src_sum = sum(mod.x_city_supply[t, i, z] for i in mod.I)
        cross_in = sum(
            mod.x_city_cross_zone[t, z_src, z]
            for z_src in mod.Z if z_src != z
        )
        cross_out = sum(
            mod.x_city_cross_zone[t, z, z_dst]
            for z_dst in mod.Z if z_dst != z
        )
        return src_sum + cross_in >= mod.demand[t, z] + cross_out

    m.node_balance = pyo.Constraint(
        m.T, m.Z, rule=_node_balance_rule,
        doc="City-layer node flow balance (Kirchhoff I)",
    )

    # 跨区流量上限：基于场景管网的真实管容（而非 1e9 无约束）。
    # 对每对 zone，汇总所有连接它们的管段的输送能力。
    # 无直接管段连接的 zone 对 → 0（不允许跨区调度）。
    zone_pair_cap = _compute_zone_pair_capacity(config, Z, model_input)

    m.cross_zone_cap = pyo.Param(
        m.Z, m.Z,
        initialize=zone_pair_cap,
        mutable=True,
    )

    def _cross_zone_cap_rule(mod, t, z_src, z_dst):
        if z_src == z_dst:
            return pyo.Constraint.Skip
        return mod.x_city_cross_zone[t, z_src, z_dst] <= mod.cross_zone_cap[z_src, z_dst]

    m.cross_zone_limit = pyo.Constraint(
        m.T, m.Z, m.Z, rule=_cross_zone_cap_rule,
        doc="Cross-zone flow capacity limit",
    )

    logger.info(
        "City layer built: %d timesteps, %d sources, %d zones",
        len(T), len(I), len(Z),
    )
    return m


def _build_zone_layer(
    config: Config,
    model_input: ModelInput,
    layer_config: LayerConfig,
) -> pyo.ConcreteModel:
    """构建区域级 LP 子模型。

    决策变量：
    - x_zone_exchange[t, z]：换热站 z 的换热功率 [MW]
    - x_zone_storage_charge/discharge[t, s, z]：区域储热充/放电 [MW]

    约束：
    - 换热站容量限制
    - 储热 SOC 递推
    - 区域能量平衡
    """
    m = pyo.ConcreteModel()
    m._config = config
    m._layer_id = "zone"

    T = list(model_input.timesteps)
    Z = list(layer_config.zone_ids)
    S = list(layer_config.storage_ids)

    m.T = pyo.Set(initialize=T)
    m.Z = pyo.Set(initialize=Z)
    m.S = pyo.Set(initialize=S)

    # -- Params --
    t_idx = {t: ti for ti, t in enumerate(model_input.timesteps)}
    z_idx = {z: zi for zi, z in enumerate(model_input.zone_ids)}

    m.demand = pyo.Param(
        m.T, m.Z,
        initialize={
            (t, z): float(layer_config.demand[t_idx[t], z_idx[z]])
            for t in T for z in Z
        },
    )
    m.T_ambient = pyo.Param(
        m.T,
        initialize={t: float(layer_config.t_ambient[t_idx[t]]) for t in T},
    )

    # -- Decision variables --
    # 注意：HiGHS 需要有限上界——用 peak_demand 作为 ub
    _zone_ub = float(np.max(model_input.peak_demand_mw)) * 2.0 if model_input.peak_demand_mw is not None else 1e6
    _stor_ub = float(np.max(model_input.peak_demand_mw)) * 10.0 if model_input.peak_demand_mw is not None else 1e6
    m.x_zone_exchange = pyo.Var(
        m.T, m.Z,
        domain=pyo.NonNegativeReals,
        bounds=(0.0, _zone_ub),
        doc="Heat exchange station output [MW]",
    )
    m.x_zone_storage_charge = pyo.Var(
        m.T, m.S, m.Z,
        domain=pyo.NonNegativeReals,
        bounds=(0.0, _zone_ub),
        doc="Zone storage charge [MW]",
    )
    m.x_zone_storage_discharge = pyo.Var(
        m.T, m.S, m.Z,
        domain=pyo.NonNegativeReals,
        bounds=(0.0, _zone_ub),
        doc="Zone storage discharge [MW]",
    )
    m.x_zone_soc = pyo.Var(
        m.T, m.S, m.Z,
        domain=pyo.NonNegativeReals,
        bounds=(0.0, _stor_ub),
        doc="Zone storage state of charge [MWh]",
    )

    # -- Constraints --
    m.exchange_capacity = pyo.Param(
        m.Z,
        initialize={
            z: float(
                model_input.peak_demand_mw[z_idx[z]]
                if model_input.peak_demand_mw is not None
                else 1e9
            )
            for z in Z
        },
        mutable=True,
    )

    def _exchange_cap_rule(mod, t, z):
        return mod.x_zone_exchange[t, z] <= mod.exchange_capacity[z]

    m.exchange_cap = pyo.Constraint(
        m.T, m.Z, rule=_exchange_cap_rule,
        doc="Heat exchange station capacity limit",
    )

    # 区域能量平衡（不含二次损耗——城市层已在 city_demand 中含 5% 主干损失）
    def _zone_balance_rule(mod, t, z):
        storage_net = sum(
            mod.x_zone_storage_discharge[t, s, z]
            - mod.x_zone_storage_charge[t, s, z]
            for s in mod.S
        )
        return (
            mod.x_zone_exchange[t, z] + storage_net
            >= mod.demand[t, z]
        )

    m.zone_balance = pyo.Constraint(
        m.T, m.Z, rule=_zone_balance_rule,
        doc="Zone-layer energy balance",
    )

    # 储热 SOC 递推
    m.storage_rte = pyo.Param(
        m.S, initialize=dict.fromkeys(S, 0.88), mutable=True,
    )
    m.storage_self_discharge = pyo.Param(
        m.S, initialize=dict.fromkeys(S, 0.002),
    )
    m.storage_cap_zone = pyo.Param(
        m.S, m.Z,
        initialize={(s, z): 100.0 for s in S for z in Z},
        mutable=True,
    )

    def _soc_evolution_rule(mod, t, s, z):
        ti = T.index(t)
        if ti == 0:
            return pyo.Constraint.Skip
        t_prev = T[ti - 1]
        rte = mod.storage_rte[s]
        sigma = mod.storage_self_discharge[s]
        return mod.x_zone_soc[t, s, z] == (
            rte * mod.x_zone_soc[t_prev, s, z]
            + rte * mod.x_zone_storage_charge[t, s, z]
            - mod.x_zone_storage_discharge[t, s, z] / rte
        ) * (1.0 - sigma)

    m.soc_evolution = pyo.Constraint(
        m.T, m.S, m.Z, rule=_soc_evolution_rule,
        doc="Zone storage SOC recurrence",
    )

    def _soc_upper_rule(mod, t, s, z):
        return mod.x_zone_soc[t, s, z] <= mod.storage_cap_zone[s, z]

    m.soc_upper = pyo.Constraint(
        m.T, m.S, m.Z, rule=_soc_upper_rule,
        doc="Zone storage SOC upper bound",
    )

    logger.info(
        "Zone layer built: %d timesteps, %d zones, %d storage",
        len(T), len(Z), len(S),
    )
    return m


def _build_building_layer(
    config: Config,
    model_input: ModelInput,
    layer_config: LayerConfig,
) -> pyo.ConcreteModel:
    """构建用户级 LP 子模型。

    决策变量：
    - x_building_heat_pump[t, z]：建筑热泵出力 [MW]
    - x_building_demand_response[t, z]：需求响应削减量 [MW]
    - x_building_indoor_temp[t, z]：室内温度 [°C]

    约束：
    - 热泵容量限制
    - 室内温度舒适带
    - 需求响应上限
    - 建筑热动态（1R1C 简化）
    """
    m = pyo.ConcreteModel()
    m._config = config
    m._layer_id = "building"

    T = list(model_input.timesteps)
    Z = list(layer_config.zone_ids)

    m.T = pyo.Set(initialize=T)
    m.Z = pyo.Set(initialize=Z)

    # -- Params --
    t_idx = {t: ti for ti, t in enumerate(model_input.timesteps)}
    z_idx = {z: zi for zi, z in enumerate(model_input.zone_ids)}

    m.demand = pyo.Param(
        m.T, m.Z,
        initialize={
            (t, z): float(layer_config.demand[t_idx[t], z_idx[z]])
            for t in T for z in Z
        },
    )
    m.T_ambient = pyo.Param(
        m.T,
        initialize={t: float(layer_config.t_ambient[t_idx[t]]) for t in T},
    )
    m.electricity_price = pyo.Param(
        m.T,
        initialize={t: float(layer_config.electricity_price[t_idx[t]]) for t in T},
    )

    # -- Decision variables --
    # 注意：HiGHS 需要有限上界——用 peak_demand 作为 ub
    _bld_ub = float(np.max(model_input.peak_demand_mw)) * 2.0 if model_input.peak_demand_mw is not None else 1e6
    m.x_building_heat_pump = pyo.Var(
        m.T, m.Z,
        domain=pyo.NonNegativeReals,
        bounds=(0.0, _bld_ub),
        doc="Building heat pump output [MW]",
    )
    m.x_building_demand_response = pyo.Var(
        m.T, m.Z,
        domain=pyo.NonNegativeReals,
        bounds=(0.0, _bld_ub),
        doc="Demand response reduction [MW]",
    )
    m.x_building_indoor_temp = pyo.Var(
        m.T, m.Z,
        domain=pyo.NonNegativeReals,
        bounds=(15.0, 30.0),
        doc="Indoor temperature [°C]",
    )

    # -- Constraints --
    m.heat_pump_capacity = pyo.Param(
        m.Z,
        initialize={
            z: float(
                model_input.peak_demand_mw[z_idx[z]]
                if model_input.peak_demand_mw is not None
                else 1e9
            )
            for z in Z
        },
        mutable=True,
    )

    def _heat_pump_cap_rule(mod, t, z):
        return mod.x_building_heat_pump[t, z] <= mod.heat_pump_capacity[z]

    m.heat_pump_cap = pyo.Constraint(
        m.T, m.Z, rule=_heat_pump_cap_rule,
        doc="Heat pump capacity limit",
    )

    # 需求响应上限（不超过需求的 20%）
    def _dr_limit_rule(mod, t, z):
        return mod.x_building_demand_response[t, z] <= 0.2 * mod.demand[t, z]

    m.dr_limit = pyo.Constraint(
        m.T, m.Z, rule=_dr_limit_rule,
        doc="Demand response upper bound (20% of demand)",
    )

    # 建筑热动态参数
    m.building_UA = pyo.Param(
        m.Z,
        initialize={
            z: float(model_input.building_UA_MW_per_K[z_idx[z]])
            if model_input.building_UA_MW_per_K is not None
            else 0.5
            for z in Z
        },
    )
    m.building_C = pyo.Param(
        m.Z,
        initialize={
            z: float(model_input.building_C_MW_per_K_per_h[z_idx[z]])
            if model_input.building_C_MW_per_K_per_h is not None
            else 10.0
            for z in Z
        },
    )
    m.T_setpoint = pyo.Param(
        m.Z,
        initialize={
            z: float(model_input.building_T_setpoint_C[z_idx[z]])
            if model_input.building_T_setpoint_C is not None
            else 20.0
            for z in Z
        },
    )

    # 舒适带约束
    m.comfort_T_min = pyo.Param(initialize=config.comfort.T_min)
    m.comfort_T_max = pyo.Param(initialize=config.comfort.T_max)

    def _comfort_lower_rule(mod, t, z):
        return mod.x_building_indoor_temp[t, z] >= mod.comfort_T_min

    def _comfort_upper_rule(mod, t, z):
        return mod.x_building_indoor_temp[t, z] <= mod.comfort_T_max

    m.comfort_lower = pyo.Constraint(
        m.T, m.Z, rule=_comfort_lower_rule,
        doc="Comfort band lower bound",
    )
    m.comfort_upper = pyo.Constraint(
        m.T, m.Z, rule=_comfort_upper_rule,
        doc="Comfort band upper bound",
    )

    # 建筑热动态：C·(T[t+1]-T[t]) = Q_heat - UA·(T[t]-T_amb[t])
    def _thermal_dynamics_rule(mod, t, z):
        ti = T.index(t)
        if ti + 1 >= len(T):
            return pyo.Constraint.Skip
        t_next = T[ti + 1]
        Q_heat = (
            mod.x_building_heat_pump[t, z]
            - mod.x_building_demand_response[t, z]
        )
        return (
            mod.building_C[z] * (
                mod.x_building_indoor_temp[t_next, z]
                - mod.x_building_indoor_temp[t, z]
            )
            == Q_heat
            - mod.building_UA[z] * (
                mod.x_building_indoor_temp[t, z]
                - mod.T_ambient[t]
            )
        )

    m.thermal_dynamics = pyo.Constraint(
        m.T, m.Z, rule=_thermal_dynamics_rule,
        doc="Building 1R1C thermal dynamics",
    )

    # 用户级能量平衡
    def _building_balance_rule(mod, t, z):
        return (
            mod.x_building_heat_pump[t, z]
            >= mod.demand[t, z] - mod.x_building_demand_response[t, z]
        )

    m.building_balance = pyo.Constraint(
        m.T, m.Z, rule=_building_balance_rule,
        doc="Building-layer energy balance",
    )

    logger.info(
        "Building layer built: %d timesteps, %d zones",
        len(T), len(Z),
    )
    return m


# ---------------------------------------------------------------------------
# Coupling variable initialization
# ---------------------------------------------------------------------------

def _init_coupling_variables(
    config: Config,
    model_input: ModelInput,
) -> tuple[list[CouplingVariable], list[CouplingVariable]]:
    """初始化层间耦合变量。

    Returns
    -------
    tuple[list[CouplingVariable], list[CouplingVariable]]
        (city_to_zone, zone_to_building) 耦合变量列表。
    """
    zone_ids = list(model_input.zone_ids)
    z_idx = {z: zi for zi, z in enumerate(model_input.zone_ids)}

    city_to_zone = []
    zone_to_building = []

    for z in zone_ids:
        zi = z_idx[z]
        avg_demand = float(np.mean(model_input.demand[:, zi]))
        city_to_zone.append(CouplingVariable(
            upstream_layer="city",
            downstream_layer="zone",
            zone_id=z,
            target_mw=avg_demand,
            actual_mw=avg_demand,
            dual=0.0,
        ))
        zone_to_building.append(CouplingVariable(
            upstream_layer="zone",
            downstream_layer="building",
            zone_id=z,
            target_mw=avg_demand,
            actual_mw=avg_demand,
            dual=0.0,
        ))

    return city_to_zone, zone_to_building


# ---------------------------------------------------------------------------
# Zone aggregation via OPTICS density clustering
# ---------------------------------------------------------------------------

def _compute_load_correlation(demand: np.ndarray) -> np.ndarray:
    """计算 zone 间需求 Pearson 相关系数矩阵。

    Parameters
    ----------
    demand : np.ndarray, shape [T, Z]
        逐时逐区热需求。

    Returns
    -------
    np.ndarray, shape [Z, Z]
        Pearson 相关系数矩阵（对角线 = 1.0）。
    """
    # np.corrcoef 行为变量间相关 → 转置为 [Z, T]
    if demand.shape[1] <= 1:
        return np.ones((demand.shape[1], demand.shape[1]))
    return np.corrcoef(demand.T)


def _build_optics_features(
    zone_coords: np.ndarray,
    load_corr: np.ndarray,
) -> np.ndarray:
    """构建 OPTICS 输入特征——空间坐标 + 负荷主成分。

    空间坐标（lon, lat）直接用于距离计算；负荷相关矩阵的
    特征向量作为附加维度，使空间近但负荷特性差异大的 zone
    不被聚到同一超区。

    为避免 PCA 维度主导距离度量，特征做 L2 归一化：空间
    坐标保持原始度单位（max_eps 按度解释），PCA 维度按
    其标准差缩放到与空间坐标可比的量级。

    Parameters
    ----------
    zone_coords : np.ndarray, shape [Z, 2]
        zone 质心坐标 (lon, lat)。
    load_corr : np.ndarray, shape [Z, Z]
        负荷相关系数矩阵。

    Returns
    -------
    np.ndarray, shape [Z, 2 + k]
        堆叠特征矩阵（k = min(Z-1, 3) 个主特征）。
    """
    n_z = zone_coords.shape[0]
    if n_z <= 2:
        return zone_coords.copy()

    # 取相关矩阵的前 k 个特征向量（绝对值最大的 k 个特征值）
    k = min(n_z - 1, 3)
    try:
        eigvals, eigvecs = np.linalg.eigh(load_corr)
        # 取绝对值最大的 k 个
        top_idx = np.argsort(np.abs(eigvals))[::-1][:k]
        pc_features = eigvecs[:, top_idx]
        # 缩放 PCA 维度：使其标准差与空间坐标标准差中位数相当
        coord_std = np.median(np.std(zone_coords, axis=0))
        pc_std = np.std(pc_features, axis=0)
        pc_std[pc_std < 1e-10] = 1.0  # 避免除零
        scale = coord_std / pc_std
        pc_features = pc_features * scale
    except np.linalg.LinAlgError:
        # 退化情形：回退到仅空间坐标
        return zone_coords.copy()

    return np.hstack([zone_coords, pc_features])


def _merge_small_clusters(
    labels: np.ndarray,
    min_size: int,
    zone_coords: np.ndarray,
    load_corr: np.ndarray | None = None,
    load_corr_threshold: float = 0.0,
) -> np.ndarray:
    """将小于 min_size 的聚类合并到最近邻聚类。

    当 ``load_corr`` 与 ``load_corr_threshold`` 给出时，仅当候选
    聚类的**平均负荷相关** ≥ threshold 时才合并；无合格候选时
    保留原小聚区（不强制合并负相关 zone）。

    Parameters
    ----------
    labels : np.ndarray, shape [Z]
        原始聚类标签（-1 = 噪声）。
    min_size : int
        最小聚类大小。
    zone_coords : np.ndarray, shape [Z, 2]
        zone 质心坐标。
    load_corr : np.ndarray, shape [Z, Z] or None
        负荷 Pearson 相关系数矩阵。None = 不考虑负荷相关性。
    load_corr_threshold : float
        负荷相关性阈值。仅当候选聚类与小聚类的平均相关 ≥ 此值时
        才合并。≤ 0 表示不筛选。

    Returns
    -------
    np.ndarray, shape [Z]
        合并后的聚类标签（所有 zone 都有有效标签）。
    """
    labels = labels.copy()
    unique, counts = np.unique(labels[labels >= 0], return_counts=True)

    # 先处理噪声点（标签 -1）：独立分配到最近邻
    noise_mask = labels < 0
    if noise_mask.any() and (~noise_mask).any():
        clean_coords = zone_coords[~noise_mask]
        clean_labels = labels[~noise_mask]
        for i in np.where(noise_mask)[0]:
            dists = np.linalg.norm(clean_coords - zone_coords[i], axis=1)
            nearest = np.argmin(dists)
            labels[i] = clean_labels[nearest]

    # 再处理小聚类
    while True:
        unique, counts = np.unique(labels, return_counts=True)
        small = unique[counts < min_size]
        if len(small) == 0 or len(unique) <= 1:
            break

        for sc in small:
            sc_mask = labels == sc
            sc_indices = np.where(sc_mask)[0]
            # 计算小聚类质心到其他聚类质心的距离
            sc_center = zone_coords[sc_mask].mean(axis=0)
            other_centers = {}
            for oc in unique:
                if oc == sc:
                    continue
                oc_center = zone_coords[labels == oc].mean(axis=0)
                other_centers[oc] = oc_center
            if not other_centers:
                break

            # 负荷相关性筛选（可选）
            if (
                load_corr is not None
                and load_corr_threshold > 0.0
                and sc_indices.shape[0] < load_corr.shape[0]
            ):
                correlated = {}
                for oc, oc_center in other_centers.items():
                    oc_indices = np.where(labels == oc)[0]
                    # 两聚类间所有 zone 对的平均相关
                    sub_corr = load_corr[np.ix_(sc_indices, oc_indices)]
                    avg_corr = float(np.mean(sub_corr))
                    if avg_corr >= load_corr_threshold:
                        correlated[oc] = oc_center
                if correlated:
                    # 有合格候选：选空间最近的
                    nearest_oc = min(
                        correlated,
                        key=lambda oc: np.linalg.norm(correlated[oc] - sc_center),
                    )
                    labels[sc_indices] = nearest_oc
                # 否则：无合格候选，保留原小聚类
                continue

            nearest_oc = min(
                other_centers,
                key=lambda oc: np.linalg.norm(other_centers[oc] - sc_center),
            )
            labels[sc_indices] = nearest_oc

    return labels


def _build_super_zones_from_hierarchy(
    model_input: ModelInput,
    zone_coords: np.ndarray,
    pipes: list[tuple[int, int]] | None = None,
) -> list[SuperZone]:
    """按 composer 预计算的三级递阶构建 SuperZone 列表。

    当 ModelInput 注入 ``super_zone_ids`` + ``zone_to_super_zone`` 时，
    超区划分已由 composer（Phase 1）确定，无需再跑 OPTICS 聚类。
    管段分配仍按 zone → 超区映射判定（internal / cross）。

    Parameters
    ----------
    model_input : ModelInput
        系统数据注入（含 super_zone_ids、zone_to_super_zone、peak_demand_mw）。
    zone_coords : np.ndarray, shape [Z, 2]
        zone 质心坐标 (lon, lat)，顺序与 model_input.zone_ids 对齐。
    pipes : list[tuple[int, int]] | None
        管段列表，每项为 (zone_idx_a, zone_idx_b) 的 zone 索引对。
        None = 跳过管段分配。

    Returns
    -------
    list[SuperZone]
        超区列表（composer 预计算）。
    """
    zone_ids = list(model_input.zone_ids)
    z_idx_map = {z: i for i, z in enumerate(zone_ids)}
    zone_to_sz = model_input.zone_to_super_zone or {}

    # 按超区分组 zone
    sz_members: dict[str, list[str]] = {}
    for z in zone_ids:
        sz_id = zone_to_sz.get(z, z)  # 缺省映射 → 自映射（单 zone 超区）
        sz_members.setdefault(sz_id, []).append(z)

    super_zones: list[SuperZone] = []
    for sz_id in model_input.super_zone_ids:
        member_zones = sz_members.get(sz_id, [])
        if not member_zones:
            continue
        member_indices = [z_idx_map[z] for z in member_zones]
        member_coords = zone_coords[member_indices]
        centroid = (
            float(np.mean(member_coords[:, 0])),
            float(np.mean(member_coords[:, 1])),
        )
        # 峰值需求 = 成员 zone 峰值之和
        if model_input.peak_demand_mw is not None:
            peak = float(sum(model_input.peak_demand_mw[i] for i in member_indices))
        else:
            peak = float(sum(model_input.demand[:, i].max() for i in member_indices))

        super_zones.append(SuperZone(
            super_zone_id=sz_id,
            zone_ids=member_zones,
            centroid=centroid,
            peak_demand_mw=peak,
        ))

    # 分配管段（internal / cross）
    if pipes:
        zone_to_sz_id = {
            z: zone_to_sz.get(z, z) for z in zone_ids
        }
        for p_idx, (za, zb) in enumerate(pipes):
            za_id = zone_ids[za]
            zb_id = zone_ids[zb]
            if zone_to_sz_id[za_id] == zone_to_sz_id[zb_id]:
                sz_id = zone_to_sz_id[za_id]
                for sz in super_zones:
                    if sz.super_zone_id == sz_id:
                        sz.internal_pipe_ids.append(p_idx)
                        break
            else:
                for sz in super_zones:
                    sz_id = sz.super_zone_id
                    if sz_id in (zone_to_sz_id[za_id], zone_to_sz_id[zb_id]):
                        sz.cross_pipe_ids.append(p_idx)

    logger.info(
        "Zone aggregation: %d zones → %d super-zones (composer hierarchy)",
        len(zone_ids), len(super_zones),
    )
    return super_zones


@profiling.profile("hypergraph.aggregate_zones")
def aggregate_zones_to_super_zones(
    model_input: ModelInput,
    *,
    zone_coords: np.ndarray,
    pipes: list[tuple[int, int]] | None = None,
    config: AggregationConfig | None = None,
) -> list[SuperZone]:
    """基于 OPTICS 密度聚类将 zone 聚合为超区。

    算法：
    1. 计算 zone 质心（外部传入）与负荷相关矩阵
    2. OPTICS 聚类：min_samples=2, xi=0.05, max_eps=5000m
    3. 合并小聚类（< min_zones_per_super_zone）到最近邻
    4. 分配管段：internal（两端同超区）/ cross（两端不同超区）

    Parameters
    ----------
    model_input : ModelInput
        系统数据注入（含 demand [T, Z]、zone_ids、peak_demand_mw）。
    zone_coords : np.ndarray, shape [Z, 2]
        zone 质心坐标 (lon, lat)，顺序与 model_input.zone_ids 对齐。
    pipes : list[tuple[int, int]] | None
        管段列表，每项为 (zone_idx_a, zone_idx_b) 的 zone 索引对。
        None = 跳过管段分配。
    config : AggregationConfig | None
        聚合配置；None 使用默认值。

    Returns
    -------
    list[SuperZone]
        聚合后的超区列表，S ≈ √Z。
    """
    from sklearn.cluster import OPTICS

    if config is None:
        config = AggregationConfig()

    zone_ids = list(model_input.zone_ids)
    n_z = len(zone_ids)

    if n_z == 0:
        return []

    # -- Phase 5 三级递阶：composer 已预计算超区划分，直接读取 -------------
    # 跳过 OPTICS 聚类，按 zone_to_super_zone 映射构建 SuperZone。
    if model_input.super_zone_ids and model_input.zone_to_super_zone:
        return _build_super_zones_from_hierarchy(
            model_input, zone_coords, pipes=pipes,
        )

    # Z=1 直接返回单超区
    if n_z == 1:
        if model_input.peak_demand_mw is not None:
            peak = float(model_input.peak_demand_mw[0])
        else:
            peak = float(model_input.demand[:, 0].max())
        sz = SuperZone(
            super_zone_id="sz_0",
            zone_ids=[zone_ids[0]],
            centroid=(float(zone_coords[0, 0]), float(zone_coords[0, 1])),
            peak_demand_mw=peak,
        )
        if pipes:
            sz.internal_pipe_ids = list(range(len(pipes)))
        return [sz]

    # 1. 负荷相关矩阵
    load_corr = _compute_load_correlation(model_input.demand)

    # 2. 构建 OPTICS 特征
    features = _build_optics_features(zone_coords, load_corr)

    # 3. OPTICS 聚类
    # max_eps 以坐标为单位（度）——5000m ≈ 0.045°（中纬度）
    max_eps_deg = config.max_eps_m / 111000.0  # 粗略转换 m → 度
    cluster = OPTICS(
        min_samples=config.min_samples,
        xi=0.05,
        max_eps=max_eps_deg,
        metric="euclidean",
    )
    cluster.fit(features)
    labels = cluster.labels_.copy()

    # 4. 合并小聚类（考虑负荷相关性——负相关 zone 不强制合并）
    labels = _merge_small_clusters(
        labels,
        config.min_zones_per_super_zone,
        zone_coords,
        load_corr=load_corr,
        load_corr_threshold=config.load_correlation_threshold,
    )

    # Z ≤ min_zones_per_super_zone → 强制单超区
    if n_z <= config.min_zones_per_super_zone:
        labels = np.zeros(n_z, dtype=int)

    # 5. 构建 SuperZone 列表
    unique_labels = sorted(set(labels))
    super_zones: list[SuperZone] = []
    for idx, lab in enumerate(unique_labels):
        mask = labels == lab
        member_indices = np.where(mask)[0]
        member_zone_ids = [zone_ids[i] for i in member_indices]
        member_coords = zone_coords[mask]
        centroid = (
            float(np.mean(member_coords[:, 0])),
            float(np.mean(member_coords[:, 1])),
        )
        # 峰值需求 = 成员 zone 峰值之和
        if model_input.peak_demand_mw is not None:
            peak = float(sum(model_input.peak_demand_mw[i] for i in member_indices))
        else:
            # 回退：从 demand 计算
            peak = float(sum(model_input.demand[:, i].max() for i in member_indices))

        sz = SuperZone(
            super_zone_id=f"sz_{idx}",
            zone_ids=member_zone_ids,
            centroid=centroid,
            peak_demand_mw=peak,
        )
        super_zones.append(sz)

    # 6. 分配管段
    if pipes:
        zone_to_sz = {}
        for sz in super_zones:
            for z in sz.zone_ids:
                zone_to_sz[z] = sz.super_zone_id

        for p_idx, (za, zb) in enumerate(pipes):
            za_id = zone_ids[za]
            zb_id = zone_ids[zb]
            if zone_to_sz[za_id] == zone_to_sz[zb_id]:
                # 找到对应超区
                for sz in super_zones:
                    if sz.super_zone_id == zone_to_sz[za_id]:
                        sz.internal_pipe_ids.append(p_idx)
                        break
            else:
                for sz in super_zones:
                    sz_id = sz.super_zone_id
                    if sz_id in (zone_to_sz[za_id], zone_to_sz[zb_id]):
                        sz.cross_pipe_ids.append(p_idx)

    logger.info(
        "Zone aggregation: %d zones → %d super-zones (OPTICS, max_eps=%.0fm)",
        n_z, len(super_zones), config.max_eps_m,
    )
    return super_zones


# ---------------------------------------------------------------------------
# Top-level builder
# ---------------------------------------------------------------------------

@profiling.profile("hypergraph.build_model")
def build_hypergraph_model(
    config: Config,
    model_input: ModelInput,
    *,
    zone_coords: np.ndarray | None = None,
    pipes: list[tuple[int, int]] | None = None,
) -> HypergraphModel:
    """构建三层超图分解模型。

    主入口：将全局问题分解为城市级、区域级、用户级三个子模型，
    并建立层间耦合变量。

    Parameters
    ----------
    config : Config
        场景配置。
    model_input : ModelInput
        全系统数据注入。

    Returns
    -------
    HypergraphModel
        三层超图模型容器（含三个子模型 + 耦合变量）。
    """
    city_demand = _allocate_city_demand(model_input, config)
    zone_demand = _allocate_zone_demand(model_input, config)
    building_demand = _allocate_building_demand(model_input, config)

    city_layer_config = LayerConfig(
        layer_id="city",
        source_ids=list(model_input.source_ids),
        storage_ids=[],
        zone_ids=list(model_input.zone_ids),
        demand=city_demand,
        t_ambient=model_input.T_ambient,
        electricity_price=model_input.electricity_price,
    )
    zone_layer_config = LayerConfig(
        layer_id="zone",
        source_ids=[],
        storage_ids=list(model_input.storage_ids),
        zone_ids=list(model_input.zone_ids),
        demand=zone_demand,
        t_ambient=model_input.T_ambient,
        electricity_price=model_input.electricity_price,
    )
    building_layer_config = LayerConfig(
        layer_id="building",
        source_ids=[],
        storage_ids=[],
        zone_ids=list(model_input.zone_ids),
        demand=building_demand,
        t_ambient=model_input.T_ambient,
        electricity_price=model_input.electricity_price,
    )

    with profiling.timed("hypergraph.build_city_layer"):
        city_model = _build_city_layer(config, model_input, city_layer_config)
    with profiling.timed("hypergraph.build_zone_layer"):
        zone_model = _build_zone_layer(config, model_input, zone_layer_config)
    with profiling.timed("hypergraph.build_building_layer"):
        building_model = _build_building_layer(config, model_input, building_layer_config)

    city_to_zone, zone_to_building = _init_coupling_variables(config, model_input)

    # -- Zone aggregation (optional, requires zone_coords) --
    super_zones: list[SuperZone] = []
    if zone_coords is not None:
        agg_config = getattr(
            getattr(config, "hypergraph", None), "aggregation", None
        )
        super_zones = aggregate_zones_to_super_zones(
            model_input,
            zone_coords=zone_coords,
            pipes=pipes,
            config=agg_config,
        )

    hg = HypergraphModel(
        city_model=city_model,
        zone_model=zone_model,
        building_model=building_model,
        city_to_zone=city_to_zone,
        zone_to_building=zone_to_building,
        config=config,
        super_zones=super_zones,
        super_zone_count=len(super_zones),
    )

    logger.info(
        "Hypergraph model built: city(%dI,%dZ) + zone(%dS,%dZ) "
        "+ building(%dZ) + %d coupling vars + %d super-zones",
        len(city_layer_config.source_ids),
        len(city_layer_config.zone_ids),
        len(zone_layer_config.storage_ids),
        len(zone_layer_config.zone_ids),
        len(building_layer_config.zone_ids),
        len(city_to_zone) + len(zone_to_building),
        len(super_zones),
    )
    return hg


# ---------------------------------------------------------------------------
# Coupling constraint evaluation
# ---------------------------------------------------------------------------

def compute_coupling_violation(
    hg: HypergraphModel,
) -> dict[str, float]:
    """计算层间耦合约束违反量。

    Returns
    -------
    dict[str, float]
        各层间耦合违反量的最大值与均值 [MW]。
    """
    city_to_zone_max = 0.0
    city_to_zone_sum = 0.0
    for cv in hg.city_to_zone:
        violation = abs(cv.target_mw - cv.actual_mw)
        city_to_zone_max = max(city_to_zone_max, violation)
        city_to_zone_sum += violation

    zone_to_building_max = 0.0
    zone_to_building_sum = 0.0
    for cv in hg.zone_to_building:
        violation = abs(cv.target_mw - cv.actual_mw)
        zone_to_building_max = max(zone_to_building_max, violation)
        zone_to_building_sum += violation

    n_cz = max(len(hg.city_to_zone), 1)
    n_zb = max(len(hg.zone_to_building), 1)

    return {
        "city_to_zone_max": city_to_zone_max,
        "city_to_zone_mean": city_to_zone_sum / n_cz,
        "zone_to_building_max": zone_to_building_max,
        "zone_to_building_mean": zone_to_building_sum / n_zb,
    }
