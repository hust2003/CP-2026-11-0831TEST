"""供热季系统能流聚合——S11 系统能流图数据契约（能流 Sankey 后端）。

纯函数：接受调用方（orchestration/core/planning.py，自求解后 LP 模型提取）
给出的供热季总能量（MWh）输入，输出分节汇总 + 守恒报告。零 Pyomo 依赖。

守恒公式（C2 节点流平衡的供热季总合，``optimization/constraints/_thermal_balance.py``
语义——管损单扣 src 端、换热站损到达端折 (1−sl_z)）：

    Σ源出力 = Σ需求送达 + Σ管损 + Σ换热站损 + Σ储净充

- 需求送达 = 需求参数总合 + C7 建筑热动态修正（UA + 热惯性；舒适约束激活时）。
- 储净充 = Σ充 − Σ放（正值 = 净充电，需源侧额外供给；负值 = 净放电）。
- 管损 = Σ_p loss_p × |T|（每管常数，季节总合）。
- 换热站损 = Σ_z sl_z × 毛到达_z（毛到达 = 到达端 q⁺/q⁻ 全额）。

单位：全部 [MWh]（LP 域为 MW，逐时求和即 MWh）。输出 dict 结构与
``orchestration/api/schemas.py EnergyFlowSummarySchema`` 手动同步。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

_TOLERANCE_MWH_DEFAULT = 1e-3


@dataclass
class EnergyFlowInput:
    """供热季总能量输入（MWh）——调用方从求解后模型提取。

    Attributes
    ----------
    source_output_mwh : dict[str, dict[str, float]]
        ``{source: {zone: MWh}}``——源逐区分季总出力（Σ_t x_out[t,i,z]）。
    demand_mwh : dict[str, float]
        ``{zone: MWh}``——需求参数总合（Σ_t demand[t,z]）。
    building_dynamics_mwh : dict[str, float] | None
        ``{zone: MWh}``——C7 建筑热动态修正净和（UA + 热惯性；无舒适约束时
        None）。并入需求送达。
    pipe_flow_mwh : dict[str, dict[str, float]] | None
        ``{pipe: {"plus": MWh, "minus": MWh, "pump_elec": MWh}}``——逐管
        正/反向流季节总合 + 泵耗电（电侧，不参与热守恒）。
    pipe_from_zone / pipe_to_zone : dict[str, str] | None
        ``{pipe: zone}``——管段端点（与 pipe_flow_mwh 键对齐）。
    pipe_loss_mwh : dict[str, float] | None
        ``{pipe: MWh}``——季节管损（loss_p × |T|）。
    substation_loss_factor : dict[str, float] | None
        ``{zone: sl ∈ [0,1]}``——换热站热损因子（到达端折减）。
    storage_charge_mwh / storage_discharge_mwh : dict[str, dict[str, float]] | None
        ``{storage: {zone: MWh}}``——储热充/放季节总合。
    """

    source_output_mwh: dict[str, dict[str, float]]
    demand_mwh: dict[str, float]
    building_dynamics_mwh: dict[str, float] | None = None
    pipe_flow_mwh: dict[str, dict[str, float]] | None = None
    pipe_from_zone: dict[str, str] | None = None
    pipe_to_zone: dict[str, str] | None = None
    pipe_loss_mwh: dict[str, float] | None = None
    substation_loss_factor: dict[str, float] | None = None
    storage_charge_mwh: dict[str, dict[str, float]] | None = None
    storage_discharge_mwh: dict[str, dict[str, float]] | None = None


@dataclass
class EnergyFlowTotals:
    """供热季总量汇总（MWh）。

    Attributes
    ----------
    source_mwh : float
        源出力总合。
    demand_mwh : float
        需求送达总合（含建筑热动态修正）。
    pipe_loss_mwh : float
        管损总合。
    substation_loss_mwh : float
        换热站损总合。
    storage_net_mwh : float
        储净放（Σ放 − Σ充；负 = 净充）。
    storage_charge_mwh / storage_discharge_mwh : float
        储充/放总合。
    pump_elec_mwh : float
        泵耗电总合（电侧，不参与热守恒）。
    residual_mwh : float
        守恒残差 = 源 − 需求 − 管损 − 换热站损 − 储净充（≈0）。
    """

    source_mwh: float = 0.0
    demand_mwh: float = 0.0
    pipe_loss_mwh: float = 0.0
    substation_loss_mwh: float = 0.0
    storage_net_mwh: float = 0.0
    storage_charge_mwh: float = 0.0
    storage_discharge_mwh: float = 0.0
    pump_elec_mwh: float = 0.0
    residual_mwh: float = 0.0


@dataclass
class EnergyFlowConservation:
    """守恒报告。

    Attributes
    ----------
    balanced : bool
        |残差| ≤ tolerance 时 True。
    residual_mwh : float
        守恒残差（MWh）。
    """

    balanced: bool = True
    residual_mwh: float = 0.0


@dataclass
class EnergyFlowSummary:
    """供热季系统能流汇总——分节数据契约。

    Attributes
    ----------
    sources : dict[str, dict[str, float]]
        ``{source: {zone: MWh}}``。
    demand : dict[str, float]
        ``{zone: MWh}``——需求送达（含建筑热动态修正）。
    pipes : dict[str, dict[str, Any]]
        ``{pipe: {"from_zone", "to_zone", "plus_mwh", "minus_mwh",
        "loss_mwh", "pump_elec_mwh"}}``。
    substation_loss : dict[str, float]
        ``{zone: MWh}``——仅 sl > 0 的 zone。
    storage : dict[str, dict[str, float]]
        ``{storage: {zone: 净放 MWh}}``——充放净。
    totals : EnergyFlowTotals
        总量汇总。
    conservation : EnergyFlowConservation
        守恒报告。
    """

    sources: dict[str, dict[str, float]] = field(default_factory=dict)
    demand: dict[str, float] = field(default_factory=dict)
    pipes: dict[str, dict[str, Any]] = field(default_factory=dict)
    substation_loss: dict[str, float] = field(default_factory=dict)
    storage: dict[str, dict[str, float]] = field(default_factory=dict)
    totals: EnergyFlowTotals = field(default_factory=EnergyFlowTotals)
    conservation: EnergyFlowConservation = field(
        default_factory=EnergyFlowConservation
    )


def _all_zones(data: EnergyFlowInput) -> list[str]:
    """zone 键并集（源/需求/管端/储/换热站损因子），保序去重。"""
    zones: list[str] = []
    seen: set[str] = set()
    for z in data.demand_mwh:
        if z not in seen:
            seen.add(z)
            zones.append(z)
    for zs in data.source_output_mwh.values():
        for z in zs:
            if z not in seen:
                seen.add(z)
                zones.append(z)
    for mapping in (data.pipe_from_zone, data.pipe_to_zone):
        if mapping:
            for z in mapping.values():
                if z not in seen:
                    seen.add(z)
                    zones.append(z)
    for sto_zs in (data.storage_charge_mwh, data.storage_discharge_mwh):
        if sto_zs:
            for inner in sto_zs.values():
                for z in inner:
                    if z not in seen:
                        seen.add(z)
                        zones.append(z)
    if data.substation_loss_factor:
        for z in data.substation_loss_factor:
            if z not in seen:
                seen.add(z)
                zones.append(z)
    return zones


def aggregate_energy_flow(
    data: EnergyFlowInput,
    tolerance_mwh: float = _TOLERANCE_MWH_DEFAULT,
) -> EnergyFlowSummary:
    """聚合供热季总能量——分节汇总 + 守恒报告。

    Parameters
    ----------
    data : EnergyFlowInput
        供热季总能量输入（MWh）。
    tolerance_mwh : float
        守恒判定阈值（默认 1e-3 MWh）。

    Returns
    -------
    EnergyFlowSummary
        分节汇总（源/需求/管段/换热站损/储 + 总量 + 守恒）。
    """
    zones = _all_zones(data)
    pipe_flow = data.pipe_flow_mwh or {}
    pipe_from = data.pipe_from_zone or {}
    pipe_to = data.pipe_to_zone or {}
    pipe_loss = data.pipe_loss_mwh or {}
    sl_factor = data.substation_loss_factor or {}
    charge = data.storage_charge_mwh or {}
    discharge = data.storage_discharge_mwh or {}
    dynamics = data.building_dynamics_mwh or {}

    # -- 分段 -------------------------------------------------------------
    sources = {
        src: {z: float(mwh) for z, mwh in zs.items()}
        for src, zs in data.source_output_mwh.items()
    }
    demand = {
        z: float(data.demand_mwh.get(z, 0.0)) + float(dynamics.get(z, 0.0))
        for z in zones
    }
    pipes: dict[str, dict[str, Any]] = {}
    for p, flow in pipe_flow.items():
        pipes[p] = {
            "from_zone": pipe_from.get(p, ""),
            "to_zone": pipe_to.get(p, ""),
            "plus_mwh": float(flow.get("plus", 0.0)),
            "minus_mwh": float(flow.get("minus", 0.0)),
            "loss_mwh": float(pipe_loss.get(p, 0.0)),
            "pump_elec_mwh": float(flow.get("pump_elec", 0.0)),
        }

    # 换热站损：sl_z × 毛到达_z（到达端 q⁺/q⁻ 全额，未折）
    gross_arrival: dict[str, float] = {}
    for p, flow in pipe_flow.items():
        to_z = pipe_to.get(p)
        if to_z:
            gross_arrival[to_z] = gross_arrival.get(to_z, 0.0) + float(
                flow.get("plus", 0.0)
            )
        from_z = pipe_from.get(p)
        if from_z:
            gross_arrival[from_z] = gross_arrival.get(from_z, 0.0) + float(
                flow.get("minus", 0.0)
            )
    substation_loss = {
        z: sl_factor.get(z, 0.0) * gross_arrival.get(z, 0.0)
        for z in zones
        if sl_factor.get(z, 0.0) > 0.0 and gross_arrival.get(z, 0.0) > 0.0
    }

    storage: dict[str, dict[str, float]] = {}
    for s in set(charge) | set(discharge):
        chg_z = charge.get(s, {})
        dis_z = discharge.get(s, {})
        net = {
            z: float(dis_z.get(z, 0.0)) - float(chg_z.get(z, 0.0))
            for z in set(chg_z) | set(dis_z)
        }
        storage[s] = {z: v for z, v in net.items() if abs(v) > 0.0}

    # -- 总量 -------------------------------------------------------------
    totals = EnergyFlowTotals(
        source_mwh=sum(
            v for zs in data.source_output_mwh.values() for v in zs.values()
        ),
        demand_mwh=sum(demand.values()),
        pipe_loss_mwh=sum(
            float(pipes[p]["loss_mwh"]) for p in pipes
        ),
        substation_loss_mwh=sum(substation_loss.values()),
        storage_charge_mwh=sum(
            v for zs in charge.values() for v in zs.values()
        ),
        storage_discharge_mwh=sum(
            v for zs in discharge.values() for v in zs.values()
        ),
        pump_elec_mwh=sum(
            float(pipes[p]["pump_elec_mwh"]) for p in pipes
        ),
    )
    totals.storage_net_mwh = (
        totals.storage_discharge_mwh - totals.storage_charge_mwh
    )
    # 守恒：源 = 需求 + 管损 + 换热站损 + 储净充（= −储净放）
    totals.residual_mwh = (
        totals.source_mwh
        - totals.demand_mwh
        - totals.pipe_loss_mwh
        - totals.substation_loss_mwh
        - totals.storage_charge_mwh
        + totals.storage_discharge_mwh
    )

    conservation = EnergyFlowConservation(
        balanced=abs(totals.residual_mwh) <= tolerance_mwh,
        residual_mwh=totals.residual_mwh,
    )

    return EnergyFlowSummary(
        sources=sources,
        demand=demand,
        pipes=pipes,
        substation_loss=substation_loss,
        storage=storage,
        totals=totals,
        conservation=conservation,
    )


def energy_flow_metrics(data: EnergyFlowInput) -> dict[str, float]:
    """能流效率指标——答辩/前端统计面板（内部先聚合）。

    Parameters
    ----------
    data : EnergyFlowInput
        供热季总能量输入（MWh）。

    Returns
    -------
    dict[str, float]
        - ``delivery_efficiency``：1 − (管损+换热站损)/源出力——源热到达
          zone 节点比例。
        - ``system_efficiency``：需求送达/源出力（储净放可使 >1）。
        - ``network_loss_rate``：管损/源出力。
        - ``substation_loss_rate``：换热站损/源出力。
        - ``pump_energy_rate``：泵耗电/源出力（电热比）。
        - ``storage_cycle_mwh``：储放总量（储循环能量）。
    """
    summary = aggregate_energy_flow(data)
    source = summary.totals.source_mwh
    if source <= 0.0:
        return {
            "delivery_efficiency": 0.0,
            "system_efficiency": 0.0,
            "network_loss_rate": 0.0,
            "substation_loss_rate": 0.0,
            "pump_energy_rate": 0.0,
            "storage_cycle_mwh": summary.totals.storage_discharge_mwh,
        }
    losses = summary.totals.pipe_loss_mwh + summary.totals.substation_loss_mwh
    return {
        "delivery_efficiency": max(0.0, (source - losses) / source),
        "system_efficiency": summary.totals.demand_mwh / source,
        "network_loss_rate": summary.totals.pipe_loss_mwh / source,
        "substation_loss_rate": summary.totals.substation_loss_mwh / source,
        "pump_energy_rate": summary.totals.pump_elec_mwh / source,
        "storage_cycle_mwh": summary.totals.storage_discharge_mwh,
    }
