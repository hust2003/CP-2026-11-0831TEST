"""统一网络节点抽象——热源/储热/产消者的共同物理接口。

物理事实：每个换热站（station）内，热源、储热、建筑（产消者）连接到
同一张二次网。三者可以在物理层聚合为一个等效 NetworkNode，
表示该站对二次网的净能量注入/抽取。

架构分层：
- NetworkNode（本模块）：物理层统一抽象，纯 Pydantic，零 LP 依赖
- StationNode：station 级聚合（热源 + 储热 + 建筑 → 等效节点）
- LP 层：仍消费 zone 级聚合容量（聚合层在 LP 外，零 LP 影响）

References
----------
algorithm/22 —— 4GDH 低温二次网 + 产消者注入
algorithm/24 —— 超区聚合：OPTICS 密度聚类 + 跨区末端管处理
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator


class NetworkNode(BaseModel):
    """统一网络节点——热源/储热/产消者的共同物理接口。

    物理语义：节点连接到二次网，可以向网络注入能量（发电/放热）
    或从网络抽取能量（用电/充热）。

    Attributes
    ----------
    node_id : str
        节点唯一标识。
    node_type : Literal["heat_source", "storage", "prosumer"]
        节点类型——决定能力标志和物理约束。
    station_id : str
        所属 station 标识（station = 1 换热站 + 1 二次网）。
    capacity_MW : float
        最大注入/抽取功率 [MW]。
    is_producer : bool
        能否向网络注入能量（发电/放热）。
    is_consumer : bool
        能否从网络抽取能量（用电/充热）。
    is_storage : bool
        是否具备储热能力（可充可放）。
    """

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    node_id: str
    node_type: Literal["heat_source", "storage", "prosumer"]
    station_id: str
    capacity_MW: float = 0.0
    is_producer: bool = True
    is_consumer: bool = True
    is_storage: bool = False

    # --- 统一参数：Thevenin + 能量时移 ---

    R_th_K_per_MW: float = Field(default=0.0, description="Thevenin 热阻 [K/MW]")
    C_th_MWh_per_K: float = Field(default=0.0, description="Thevenin 热容 [MWh/K]")
    alpha_self_discharge: float = Field(default=1.0, description="逐时 SOC 保留率 (1=无损失)")
    eta_charge: float = Field(default=0.95, description="充电效率")
    eta_discharge: float = Field(default=0.95, description="放电效率")
    c_rate: float = Field(default=0.25, description="最大充/放功率 = c_rate × capacity_MW")

    # --- 电路理论：Thevenin 等效阻抗 ---

    tau_h: float = Field(default=0.0, description="等效时间常数 [h] = R_th · C_th")

    @computed_field
    def dominant_regime(self) -> Literal["dynamic", "diurnal", "seasonal"]:
        """按时间常数分类储热 regime——决定 LP 建模方式。"""
        tau = self.tau_h
        if tau < 1.0:
            return "dynamic"      # Thevenin 主导（快动态）
        elif tau < 168.0:   # 1 周
            return "diurnal"      # 两者耦合
        else:
            return "seasonal"     # 能量时移主导

    @computed_field
    def thevenin_valid(self) -> bool:
        """Thevenin 等效是否有效（Bi < 0.1, 集总电容）。"""
        return self.dominant_regime in ("dynamic", "diurnal")

    @computed_field
    def energy_shifting_valid(self) -> bool:
        """能量时移是否为合适的 LP 建模方式。"""
        return self.dominant_regime in ("diurnal", "seasonal")

    @model_validator(mode="after")
    def _validate_storage_flags(self) -> "NetworkNode":
        """is_storage=True → 必须能充能（producer + consumer）。"""
        if self.is_storage:
            self.is_producer = True
            self.is_consumer = True
        return self

    @computed_field
    def can_inject(self) -> bool:
        """能否向网络注入能量。"""
        return self.is_producer

    @computed_field
    def can_withdraw(self) -> bool:
        """能否从网络抽取能量。"""
        return self.is_consumer

    @computed_field
    def can_store(self) -> bool:
        """是否具备储热能力（可充可放）。"""
        return self.is_storage


class StationNode(BaseModel):
    """Station 级聚合节点——热源 + 储热 + 建筑的等效网络节点。

    物理语义：每个 station 内，热源（CHP/锅炉）、储热（水箱/水池）、
    建筑（产消者）连接到同一张二次网。三者在物理层聚合为一个
    StationNode，表示该站对二次网的净能量注入/抽取。

    LP 在 zone 级消费聚合后的净容量（聚合层在 LP 外）。

    Attributes
    ----------
    station_id : str
        Station 标识。
    zone_id : str
        所属 zone 标识。
    heat_source_capacity_MW : float
        站内热源总容量 [MW]（Σ 各热源 max_load）。
    storage_capacity_MW : float
        站内储热总功率 [MW]（Σ 各储热 power_MW）。
    storage_energy_MWh : float
        站内储热总能量 [MWh]（Σ 各储热 capacity_MWh）。
    net_demand_MW : float
        站内净需求 [MW]（建筑需求 - 热源出力 - 储热放热）。
    network_nodes : list[NetworkNode]
        站内所有网络节点列表。
    """

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    station_id: str
    zone_id: str
    heat_source_capacity_MW: float = 0.0
    storage_capacity_MW: float = 0.0
    storage_energy_MWh: float = 0.0
    net_demand_MW: float = 0.0
    network_nodes: list[NetworkNode] = Field(default_factory=list)

    @computed_field
    def total_injection_capacity_MW(self) -> float:
        """站内总注入能力 = 热源 + 储热放电 + 产消者注入。"""
        return self.heat_source_capacity_MW + self.storage_capacity_MW

    @computed_field
    def total_withdrawal_capacity_MW(self) -> float:
        """站内总抽取能力 = 建筑需求 + 储热充电。"""
        return abs(self.net_demand_MW) + self.storage_capacity_MW

    # --- 电路理论：Thevenin 等效阻抗 ---

    @computed_field
    def R_th_K_per_MW(self) -> float:
        """等效 Thevenin 热阻 [K/MW] = R_source + R_network || R_building。

        热-电类比：热阻 R_th ↔ 电阻 R。
        R_source = 1/Q_gen（热源内阻），R_building = 1/Q_load（负荷热阻）。
        串联：R_th = R_source + R_network + R_building。
        """
        r_source = 1.0 / max(self.heat_source_capacity_MW, 1e-6)
        r_building = 1.0 / max(abs(self.net_demand_MW), 1e-6)
        return r_source + r_building

    @computed_field
    def C_th_MWh_per_K(self) -> float:
        """等效热容 [MWh/K] = C_storage + C_building。

        热-电类比：热容 C_th ↔ 电容 C。
        C_storage = storage_energy_MWh / ΔT（ΔT ≈ 30K 典型）。
        """
        return self.storage_energy_MWh / 30.0  # ΔT ≈ 30K 典型

    @computed_field
    def tau_h(self) -> float:
        """等效时间常数 [h] = R_th · C_th。

        热-电类比：τ = RC（与电路时间常数同构）。
        τ < 1h → 准稳态（LP 可忽略动态）。
        τ ≥ 1h → 需动态仿真（therasim）。
        """
        return self.R_th_K_per_MW * self.C_th_MWh_per_K

    # --- Station 级聚合（从 network_nodes 列表聚合） ---

    @computed_field
    def equivalent_R_th_K_per_MW(self) -> float:
        """Station 级等效 Thevenin 热阻（并联所有节点热阻）。"""
        if not self.network_nodes:
            return 0.0
        conductances = []
        for node in self.network_nodes:
            if node.R_th_K_per_MW > 0:
                conductances.append(1.0 / node.R_th_K_per_MW)
        if not conductances:
            return 0.0
        return 1.0 / sum(conductances)

    @computed_field
    def equivalent_C_th_MWh_per_K(self) -> float:
        """Station 级等效热容（所有节点热容之和）。"""
        return sum(node.C_th_MWh_per_K for node in self.network_nodes)

    @computed_field
    def equivalent_tau_h(self) -> float:
        """Station 级等效时间常数。"""
        return self.equivalent_R_th_K_per_MW * self.equivalent_C_th_MWh_per_K

    @computed_field
    def has_seasonal_storage(self) -> bool:
        """是否有跨季节储热节点。"""
        return any(
            node.dominant_regime == "seasonal"
            for node in self.network_nodes
            if node.is_storage
        )

    @computed_field
    def has_diurnal_storage(self) -> bool:
        """是否有日内储热节点。"""
        return any(
            node.dominant_regime == "diurnal"
            for node in self.network_nodes
            if node.is_storage
        )

    @computed_field
    def total_storage_energy_MWh(self) -> float:
        """储热总能量 [MWh]（仅储热节点）。"""
        return sum(
            node.capacity_MW * node.tau_h
            for node in self.network_nodes
            if node.is_storage and node.tau_h > 0
        )
