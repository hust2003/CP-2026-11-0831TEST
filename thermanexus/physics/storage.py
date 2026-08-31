"""储热物理模型——ABC + 5 个具体子类。

纯物理计算。零 Pyomo 依赖。提供
SOCRecurrenceCoeffs，供 optimization/constraints/_storage.py 消费。

参考文献
----------
D1——储热能量平衡（SOC 递推：SOC[t+1] = alpha*SOC[t] + beta*chg - gamma*dis）
D2——热化学储能（吸附焓，高品位充电）
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from typing import Literal
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from contracts import StorageParams


@dataclass
class SOCRecurrenceCoeffs:
    """Storage SOC recurrence formula coefficients.

    SOC[t+1] = alpha * SOC[t] + beta * charge[t] - gamma * discharge[t]

    Derived from round-trip efficiency (rte) and self-discharge rate (sigma):
      alpha = 1 - sigma * dt     (dt = 1 h)
      beta  = sqrt(rte)          (charge efficiency)
      gamma = 1 / sqrt(rte)      (discharge efficiency)
    """

    alpha: float
    beta: float
    gamma: float


class ThermalStorage(ABC):
    """Thermal storage physical model base class.

    Subclasses define rte, self_discharge_rate_per_h, and c_rate.
    All quantities in MW / MWh.  All temperatures in deg C.
    """

    @property
    @abstractmethod
    def rte(self) -> float: ...

    @property
    @abstractmethod
    def self_discharge_rate_per_h(self) -> float: ...

    c_rate: float | None

    def soc_recurrence_coeffs(self) -> SOCRecurrenceCoeffs:
        """SOC[t+1] = alpha*SOC[t] + beta*charge[t] - gamma*discharge[t]."""
        alpha = 1.0 - self.self_discharge_rate_per_h
        beta = math.sqrt(self.rte)
        gamma = 1.0 / math.sqrt(self.rte)
        return SOCRecurrenceCoeffs(alpha=alpha, beta=beta, gamma=gamma)

    def soc_bounds(self, capacity_mwh: float) -> tuple[float, float]:
        """SOC feasible range (min, max) [MWh].  Default: (0, capacity)."""
        return (0.0, capacity_mwh)

    def min_charge_source_temp_C(self) -> float | None:
        """Minimum source temperature required for charging [deg C].

        None = no restriction.  TCES returns 150.
        """
        return None

    def max_storage_capacity_mwh(self, params: StorageParams) -> float:
        """Maximum storage capacity given StorageParams [MWh].

        Default returns params.capacity_MWh.  Override for storage types
        with per-unit-area or per-borehole capacity limits.
        """
        return params.capacity_MWh

    # --- 电路理论：Thevenin 等效参数 ---

    def thevenin_resistance_K_per_MW(self) -> float:
        """Thevenin 热阻 [K/MW] = 热损失系数。

        热-电类比：热阻 R_th ↔ 电阻 R。
        简化：R_th ≈ 1 / (self_discharge_rate_per_h × 3600)。
        """
        return 1.0 / max(self.self_discharge_rate_per_h * 3600, 1e-6)

    def thevenin_capacitance_MWh_per_K(self) -> float:
        """Thevenin 热容 [MWh/K] = 能量容量 / 可用 ΔT。

        子类应覆盖为实际物理值。默认返回 0（抽象）。
        """
        return 0.0

    def thevenin_time_constant_h(self) -> float:
        """Thevenin 时间常数 [h] = R_th · C_th。"""
        return self.thevenin_resistance_K_per_MW() * self.thevenin_capacitance_MWh_per_K()

    def storage_regime(self) -> Literal["dynamic", "diurnal", "seasonal"]:
        """按时间常数分类储热 regime——决定 LP 建模方式。"""
        tau = self.thevenin_time_constant_h()
        if tau < 1.0:
            return "dynamic"
        elif tau < 168.0:  # 1 周
            return "diurnal"
        else:
            return "seasonal"

    @staticmethod
    def from_params(params: StorageParams) -> ThermalStorage:
        """Factory: construct the correct subclass from StorageParams."""
        stype = params.storage_type
        if stype == "water_tank":
            return TankStorage()
        if stype == "pit_storage":
            return PitStorage()
        if stype == "borehole":
            return BoreholeStorage()
        if stype == "aquifer":
            return AquiferStorage()
        if stype == "thermochemical":
            return ThermochemicalStorage()
        raise ValueError(f"Unknown storage type: {stype!r}")


# ---------------------------------------------------------------------------
# Tank Storage (TTES) — diurnal
# ---------------------------------------------------------------------------

class TankStorage(ThermalStorage):
    """Pressurized hot-water tank — diurnal storage.

    Typical: 88% RTE, 0.2%/h self-discharge, C-rate 0.3.
    Chinese deployment: SPIC ~100,000 m3 cumulative.
    """

    rte: float = 0.88  # pyright: ignore[reportIncompatibleMethodOverride]
    self_discharge_rate_per_h: float = 0.002  # pyright: ignore[reportIncompatibleMethodOverride]
    c_rate: float = 0.3  # pyright: ignore[reportIncompatibleVariableOverride]

    def thevenin_capacitance_MWh_per_K(self) -> float:
        """TTES: C_th = capacity / ΔT（ΔT ≈ 30K）。

        典型区级储热罐 ~300 MWh / 30K = 10 MWh/K。
        """
        return 10.0  # 典型值；实际 = capacity_MWh / ΔT_usable


# ---------------------------------------------------------------------------
# Pit Storage (PTES) — seasonal, default
# ---------------------------------------------------------------------------

class PitStorage(ThermalStorage):
    """Water-filled pit thermal energy storage — seasonal.

    Typical: 62-75% RTE, 0.03%/h self-discharge, no C-rate limit.
    Chinese deployment: Jinan Tangye 81,000 m3 (2024).
    """

    rte: float = 0.68  # pyright: ignore[reportIncompatibleMethodOverride]
    self_discharge_rate_per_h: float = 0.0003  # pyright: ignore[reportIncompatibleMethodOverride]
    c_rate: float | None = None

    def thevenin_capacitance_MWh_per_K(self) -> float:
        """PTES: 巨大热容（跨季，分布）。

        注意：Thevenin 等效对 PTES 失效（Bi >> 0.1）。
        此值仅用于分类；实际动态需 multi-RC 模型。
        """
        return 1000.0  # 巨大 → seasonal regime


# ---------------------------------------------------------------------------
# Borehole Storage (BTES) — seasonal, GIS-gated
# ---------------------------------------------------------------------------

class BoreholeStorage(ThermalStorage):
    """Borehole thermal energy storage — seasonal, requires suitable geology.

    Typical: ~70% RTE, 0.02%/h self-discharge, no C-rate limit.
    Chinese deployment: Chifeng 468 boreholes (2016).
    """

    rte: float = 0.70  # pyright: ignore[reportIncompatibleMethodOverride]
    self_discharge_rate_per_h: float = 0.0002  # pyright: ignore[reportIncompatibleMethodOverride]
    c_rate: float | None = None

    def thevenin_capacitance_MWh_per_K(self) -> float:
        """BTES: 大热容（跨季，分布）。

        注意：Thevenin 等效对 BTES 失效（Bi >> 0.1）。
        """
        return 500.0  # 大 → seasonal regime


# ---------------------------------------------------------------------------
# Aquifer Storage (ATES) — seasonal, GIS-gated
# ---------------------------------------------------------------------------

class AquiferStorage(ThermalStorage):
    """Aquifer thermal energy storage — seasonal, requires suitable aquifer.

    Typical: 60-80% RTE, 0.03%/h self-discharge, C-rate 0.2.
    Chinese deployment: Shanghai Flower Port (2015).
    """

    rte: float = 0.70  # pyright: ignore[reportIncompatibleMethodOverride]
    self_discharge_rate_per_h: float = 0.0003  # pyright: ignore[reportIncompatibleMethodOverride]
    c_rate: float | None = 0.2  # pyright: ignore[reportIncompatibleMethodOverride]

    def thevenin_capacitance_MWh_per_K(self) -> float:
        """ATES: 巨大热容（跨季，分布）。"""
        return 2000.0  # 巨大 → seasonal regime


# ---------------------------------------------------------------------------
# Thermochemical Storage (TCES) — future, high-grade charge only
# ---------------------------------------------------------------------------

class ThermochemicalStorage(ThermalStorage):
    """Thermochemical energy storage — sorption/chemical reaction.

    Typical: 75% RTE, ~0.01%/h self-discharge, high-grade charge only (>=150C).
    No operational DH deployment in China (ZJU/Tsinghua at pilot scale).
    """

    rte: float = 0.75  # pyright: ignore[reportIncompatibleMethodOverride]
    self_discharge_rate_per_h: float = 0.0001  # pyright: ignore[reportIncompatibleMethodOverride]
    c_rate: float | None = None

    def thevenin_capacitance_MWh_per_K(self) -> float:
        """TCES: Thevenin 等效不适用（化学势）。

        返回 0 表示 Thevenin 对 TCES 无效。
        """
        return 0.0

    def thevenin_time_constant_h(self) -> float:
        """TCES: 覆盖为无穷大（仅能量时移）。"""
        return float('inf')

    def storage_regime(self) -> Literal["dynamic", "diurnal", "seasonal"]:
        """TCES: 始终为 seasonal（仅能量时移）。"""
        return "seasonal"

    def min_charge_source_temp_C(self) -> float | None:
        return 150.0

    def soc_bounds(self, capacity_mwh: float) -> tuple[float, float]:
        """TCES: absorption enthalpy may slightly exceed nominal capacity."""
        return (0.0, capacity_mwh * 1.05)


# ---------------------------------------------------------------------------
# 桥接函数：ThermalStorage → NetworkNode
# ---------------------------------------------------------------------------


def storage_to_network_node(
    storage: ThermalStorage,
    node_id: str,
    station_id: str,
    capacity_MW: float,
    energy_capacity_mwh: float | None = None,
) -> "NetworkNode":
    """将 ThermalStorage 物理对象转换为 NetworkNode（LP 消费）。

    桥接物理层（ThermalStorage）→ 数据层（NetworkNode）。
    自动填充 Thevenin 参数 + 能量时移参数。

    Parameters
    ----------
    storage : ThermalStorage
        储热物理模型实例。
    node_id : str
        节点唯一标识。
    station_id : str
        所属 station 标识。
    capacity_MW : float
        额定功率 [MW]。
    energy_capacity_mwh : float or None
        能量容量 [MWh]。None → 从 storage 的 thevenin_capacitance 推导。

    Returns
    -------
    NetworkNode
        统一网络节点（供 LP 消费）。
    """
    from contracts.network_node import NetworkNode

    # 热容 C_th [MWh/K]：优先用 energy_capacity_mwh / ΔT_usable
    c_th = storage.thevenin_capacitance_MWh_per_K()
    if energy_capacity_mwh is not None and energy_capacity_mwh > 0:
        c_th = energy_capacity_mwh / 30.0  # ΔT ≈ 30K 典型

    # 时间常数 τ = R_th · C_th（物理公式）
    r_th = storage.thevenin_resistance_K_per_MW()
    tau_h = r_th * c_th

    return NetworkNode(
        node_id=node_id,
        node_type="storage",
        station_id=station_id,
        capacity_MW=capacity_MW,
        is_producer=True,
        is_consumer=True,
        is_storage=True,
        R_th_K_per_MW=r_th,
        C_th_MWh_per_K=c_th,
        alpha_self_discharge=1.0 - storage.self_discharge_rate_per_h,
        eta_charge=storage.rte,
        eta_discharge=storage.rte,
        c_rate=storage.c_rate or 0.25,
        tau_h=tau_h,
    )
